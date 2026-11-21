import os
import sys
import json
import base64
import time
import logging
from pathlib import Path
from functools import wraps
from typing import Optional, List, Dict, Tuple, Any

import jwt
from jwt.algorithms import RSAAlgorithm
from fastapi import HTTPException, Request

logger = logging.getLogger("auth_check")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)

# Register R256 / RSA256 aliases in PyJWT so tokens with alg 'R256', 'r256', 'RSA256' are supported natively
for _alg_alias, _sha_type in [
    ("R256", RSAAlgorithm.SHA256),
    ("r256", RSAAlgorithm.SHA256),
    ("RSA256", RSAAlgorithm.SHA256),
    ("R384", RSAAlgorithm.SHA384),
    ("R512", RSAAlgorithm.SHA512),
]:
    try:
        jwt.register_algorithm(_alg_alias, RSAAlgorithm(_sha_type))
    except (ValueError, Exception):
        pass

APP_DIR = Path(__file__).resolve().parent
KEYS_DIR = Path(os.getenv("KEYS_DIR", str(APP_DIR / ".keys")))
KEYS_DIR.mkdir(parents=True, exist_ok=True)


def resolve_key_file_path(key_filename_or_path: str) -> Path:
    """Resolve key file path relative to .keys directory or as absolute path."""
    trimmed = (key_filename_or_path or "").strip()
    p = Path(trimmed)
    if p.is_absolute():
        return p
    clean_name = os.path.basename(trimmed)
    return KEYS_DIR / clean_name


def load_pem_key(key_source: Any) -> Any:
    """
    Load and parse a PEM public key or X.509 certificate.
    Supports file Path, string filename/path, or raw PEM string/bytes.
    Returns a cryptography public key object compatible with PyJWT.
    """
    if isinstance(key_source, Path) or (isinstance(key_source, str) and (key_source.strip().lower().endswith(".pem") or os.path.sep in key_source)):
        path = key_source if isinstance(key_source, Path) else resolve_key_file_path(key_source)
        if not path.exists():
            raise FileNotFoundError(f"Key file not found: {path}")
        pem_bytes = path.read_bytes()
    elif isinstance(key_source, str):
        pem_bytes = key_source.strip().encode("utf-8")
    elif isinstance(key_source, bytes):
        pem_bytes = key_source
    else:
        return key_source

    if b"CERTIFICATE" in pem_bytes:
        from cryptography import x509
        cert_obj = x509.load_pem_x509_certificate(pem_bytes)
        return cert_obj.public_key()

    from cryptography.hazmat.primitives import serialization
    return serialization.load_pem_public_key(pem_bytes)


def get_issuer_secrets_config() -> Tuple[List[str], Dict[str, Optional[Any]]]:
    """
    Parse ALLOWED_ISSUERS and CLIENT_SECRETS from environment.
    Issuer and secret are matched by the respective index on split and trim.
    If the respective secret ends with '.pem':
      - Checks for the key file in .keys/<filename>.pem
      - If found and readable, loads the PEM public key / certificate
      - If missing, sets None (handled according to ALLOW_SKIP_MISSING_KEYS)
    If secret is empty, None is assigned (signature verification skipped for that issuer).
    """
    raw_issuers = os.getenv("ALLOWED_ISSUERS", "")
    raw_secrets = os.getenv("CLIENT_SECRETS", "")

    issuers = [x.strip() for x in raw_issuers.split(",") if x.strip()]
    secrets = [x.strip() for x in raw_secrets.split(",")] if raw_secrets else []

    issuer_secret_map: Dict[str, Optional[Any]] = {}
    for idx, iss in enumerate(issuers):
        sec = secrets[idx] if idx < len(secrets) else ""
        sec_trimmed = sec.strip() if sec else ""
        if not sec_trimmed:
            issuer_secret_map[iss] = None
        elif sec_trimmed.lower().endswith(".pem"):
            key_path = resolve_key_file_path(sec_trimmed)
            if key_path.exists() and key_path.is_file():
                try:
                    loaded_key = load_pem_key(key_path)
                    issuer_secret_map[iss] = loaded_key
                    logger.debug(f"[AUTH] Successfully loaded PEM key for issuer '{iss}' from {key_path}")
                except Exception as ex:
                    logger.error(f"[AUTH] Failed to parse PEM key file '{key_path}' for issuer '{iss}': {ex}")
                    issuer_secret_map[iss] = None
            else:
                issuer_secret_map[iss] = None
        else:
            issuer_secret_map[iss] = sec_trimmed

    return issuers, issuer_secret_map


def validate_startup_keys(exit_on_failure: bool = True) -> bool:
    """
    Check if all configured .pem key files referenced in CLIENT_SECRETS exist in .keys/<>.pem.
    - If any key file is missing:
      - If skip is allowed (ALLOW_SKIP_MISSING_KEYS=true): logs a warning in application startup logs.
      - Else: strictly prints the missing files, keys and stops running the server (exit_on_failure).
    """
    raw_issuers = os.getenv("ALLOWED_ISSUERS", "")
    raw_secrets = os.getenv("CLIENT_SECRETS", "")
    allow_skip = os.getenv("ALLOW_SKIP_MISSING_KEYS", os.getenv("ALLOW_SKIP_KEYS", "false")).lower() in ("true", "1", "yes")

    issuers = [x.strip() for x in raw_issuers.split(",") if x.strip()]
    secrets = [x.strip() for x in raw_secrets.split(",")] if raw_secrets else []

    missing_keys: List[Dict[str, str]] = []
    loaded_keys: List[Dict[str, str]] = []

    for idx, iss in enumerate(issuers):
        sec = secrets[idx].strip() if idx < len(secrets) else ""
        if sec.lower().endswith(".pem"):
            key_path = resolve_key_file_path(sec)
            clean_name = os.path.basename(sec)
            if not key_path.exists() or not key_path.is_file():
                missing_keys.append({
                    "issuer": iss,
                    "filename": clean_name,
                    "expected_path": str(key_path),
                })
            else:
                try:
                    _ = load_pem_key(key_path)
                    loaded_keys.append({
                        "issuer": iss,
                        "filename": clean_name,
                        "path": str(key_path),
                    })
                except Exception as ex:
                    missing_keys.append({
                        "issuer": iss,
                        "filename": clean_name,
                        "expected_path": str(key_path),
                        "error": str(ex),
                    })

    if loaded_keys:
        for k in loaded_keys:
            logger.info(f"[AUTH] Key file verified: .keys/{k['filename']} for issuer '{k['issuer']}'")

    if missing_keys:
        if allow_skip:
            logger.warning("=" * 70)
            logger.warning("[AUTH] [!] STARTUP WARNING: MISSING KEY/PEM FILES (SKIP ALLOWED)")
            logger.warning("=" * 70)
            for m in missing_keys:
                err_msg = f" (Error: {m['error']})" if "error" in m else ""
                logger.warning(
                    f"  * Issuer: '{m['issuer']}' -> Missing key file: .keys/{m['filename']}{err_msg}\n"
                    f"    Path: {m['expected_path']}\n"
                    f"    Signature verification for issuer '{m['issuer']}' will be skipped (ALLOW_SKIP_MISSING_KEYS=true)."
                )
            logger.warning("=" * 70)
            return True
        else:
            print("\n" + "=" * 70, file=sys.stderr)
            print("[CRITICAL ERROR] REQUIRED AUTHENTICATION KEY/PEM FILES ARE MISSING!", file=sys.stderr)
            print("=" * 70, file=sys.stderr)
            print("The following .pem key files specified in CLIENT_SECRETS are missing or unreadable:", file=sys.stderr)
            for m in missing_keys:
                err_msg = f" [Error: {m['error']}]" if "error" in m else ""
                print(f"  * Issuer:         '{m['issuer']}'", file=sys.stderr)
                print(f"    Missing File:   .keys/{m['filename']}{err_msg}", file=sys.stderr)
                print(f"    Expected Path:  {m['expected_path']}", file=sys.stderr)
            print("\nApplication startup halted. Cannot run securely without required signing keys.", file=sys.stderr)
            print("To fix:", file=sys.stderr)
            print("  1. Place the required .pem file(s) into the '.keys/' directory.", file=sys.stderr)
            print("  2. Or set ALLOW_SKIP_MISSING_KEYS=true in .env to permit startup in dev/test mode.", file=sys.stderr)
            print("=" * 70 + "\n", file=sys.stderr)
            if exit_on_failure:
                sys.exit(1)
            return False

    return True


# Module-level cached sets/maps (re-evaluated dynamically if env changes)
ALLOWED_ISSUERS_LIST, ISSUER_SECRET_MAP = get_issuer_secrets_config()
ALLOWED_ISSUERS = set(ALLOWED_ISSUERS_LIST)


def safe_decode_jwt(token: str) -> Optional[dict]:
    """Safely decode JWT payload without verification or raising exceptions."""
    if not token or not isinstance(token, str):
        return None
    try:
        raw = token.replace("Bearer ", "").strip()
        parts = raw.split(".")
        if len(parts) != 3:
            return None
        payload = parts[1]
        payload += "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(payload)
        return json.loads(decoded)
    except Exception as ex:
        logger.debug(f"[AUTH] safe_decode_jwt failed: {ex}")
        return None


def decode_jwt_without_verification(token: str) -> dict:
    """Decode JWT payload directly, raising HTTPException on format errors."""
    try:
        parts = token.split(".")
        if len(parts) != 3:
            raise ValueError("Invalid JWT format: expected 3 dot-separated segments")

        payload = parts[1]
        payload += "=" * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(payload)
        return json.loads(decoded)
    except Exception as ex:
        logger.warning(f"[AUTH] Failed to decode token payload: {ex}")
        raise HTTPException(
            status_code=401,
            detail=f"Invalid token: {str(ex)}"
        )


def verify_jwt_signature(token: str, secret_or_key: Any) -> dict:
    """
    Verify JWT cryptographic signature with the provided secret key or PEM public key.
    The algorithm is extracted strictly from the token header ('alg').
    If 'alg' is missing, empty, or set to 'none', an error is raised and the request is rejected immediately.
    If secret_or_key is a .pem filename or path, loads the PEM key automatically.
    """
    try:
        header = jwt.get_unverified_header(token)
    except Exception as ex:
        logger.error(f"[AUTH] Failed to parse JWT header: {ex}")
        raise HTTPException(
            status_code=401,
            detail="Invalid token header: unable to parse JWT header"
        )

    if not isinstance(header, dict):
        logger.error("[AUTH] JWT header is not a valid dictionary.")
        raise HTTPException(
            status_code=401,
            detail="Invalid token header format"
        )

    alg = header.get("alg")
    if not alg or not str(alg).strip():
        logger.error("[AUTH] JWT header is missing the 'alg' (algorithm) claim.")
        raise HTTPException(
            status_code=401,
            detail="Token header missing algorithm ('alg'). Request rejected."
        )

    alg = str(alg).strip()
    if alg.lower() == "none":
        logger.error("[AUTH] Insecure 'none' algorithm detected in token header. Request rejected.")
        raise HTTPException(
            status_code=401,
            detail="Insecure 'none' algorithm is not permitted. Request rejected."
        )

    logger.info(f"[AUTH] Extracted algorithm from token header: '{alg}' (verifying signature with this specific algorithm)")

    key_to_use = secret_or_key
    if isinstance(secret_or_key, str) and secret_or_key.strip().lower().endswith(".pem"):
        key_path = resolve_key_file_path(secret_or_key)
        key_to_use = load_pem_key(key_path)

    # Support R256 / r256 / RSA256 aliases interchangeably with RS256
    allowed_algs = [alg]
    alg_upper = alg.upper()
    if alg_upper in ("RS256", "R256", "RSA256"):
        allowed_algs = list(set([alg, "RS256", "R256", "r256", "RSA256"]))
    elif alg_upper in ("RS384", "R384"):
        allowed_algs = list(set([alg, "RS384", "R384"]))
    elif alg_upper in ("RS512", "R512"):
        allowed_algs = list(set([alg, "RS512", "R512"]))

    try:
        payload = jwt.decode(
            token,
            key=key_to_use,
            algorithms=allowed_algs,
            options={"verify_signature": True, "verify_exp": False}
        )
        logger.info(f"[AUTH] JWT signature verification SUCCESSFUL using algorithm '{alg}'.")
        return payload
    except jwt.InvalidSignatureError as ex:
        logger.error(f"[AUTH] JWT signature verification FAILED with alg '{alg}' (Invalid signature): {ex}")
        raise HTTPException(
            status_code=401,
            detail="Invalid token signature: cryptographic signature does not match secret key"
        )
    except jwt.InvalidAlgorithmError as ex:
        logger.error(f"[AUTH] JWT algorithm '{alg}' is unsupported or disallowed: {ex}")
        raise HTTPException(
            status_code=401,
            detail=f"Unsupported token algorithm '{alg}': {str(ex)}"
        )
    except Exception as ex:
        logger.error(f"[AUTH] JWT signature verification ERROR with alg '{alg}': {ex}")
        raise HTTPException(
            status_code=401,
            detail=f"Invalid token signature: {str(ex)}"
        )


def check_token_expiration(payload: dict) -> None:
    """
    Check the expiry ('exp') claim of a JWT payload.
    Supports ALLOW_EXPIRED_TOKENS boolean environment variable (useful for testing/sandbox).
    """
    exp = payload.get("exp")
    if exp is None:
        logger.info("[AUTH] Token has no 'exp' expiration claim; skipping expiration check.")
        return

    try:
        exp_ts = float(exp)
        now_ts = time.time()
        allow_expired = os.getenv("ALLOW_EXPIRED_TOKENS", "false").lower() in ("true", "1", "yes")

        if now_ts > exp_ts:
            expired_ago_seconds = int(now_ts - exp_ts)
            if allow_expired:
                logger.warning(
                    f"[AUTH] Token expired {expired_ago_seconds}s ago (exp={int(exp_ts)}, now={int(now_ts)}). "
                    f"ALLOW_EXPIRED_TOKENS is enabled -> Allowing request for testing."
                )
            else:
                logger.error(
                    f"[AUTH] Token expired {expired_ago_seconds}s ago (exp={int(exp_ts)}, now={int(now_ts)}). "
                    f"ALLOW_EXPIRED_TOKENS is disabled -> REJECTING token."
                )
                raise HTTPException(
                    status_code=401,
                    detail=f"Token has expired (expired at {int(exp_ts)}, current time {int(now_ts)})"
                )
        else:
            remaining_seconds = int(exp_ts - now_ts)
            logger.info(f"[AUTH] Token expiration valid (expires in {remaining_seconds}s, exp={int(exp_ts)}).")
    except HTTPException:
        raise
    except Exception as ex:
        logger.warning(f"[AUTH] Error parsing token 'exp' claim '{exp}': {ex}")


def verify_token_string(raw_token: str) -> dict:
    """
    Universally verify and validate a JWT Bearer token:
    - Strips 'Bearer ' prefixes cleanly (handles multiple 'Bearer Bearer' instances)
    - Decodes JWT payload
    - Checks issuer against ALLOWED_ISSUERS list
    - Verifies cryptographic signature if secret or PEM key configured
    - Validates token expiration ('exp'), honoring ALLOW_EXPIRED_TOKENS
    - Returns decoded payload or raises HTTPException(401/403)
    """
    if not raw_token or not isinstance(raw_token, str):
        raise HTTPException(
            status_code=401,
            detail="Authentication token missing"
        )

    import re
    token = re.sub(r'^(Bearer\s+)+', '', raw_token.strip(), flags=re.IGNORECASE).strip()
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Authentication token is empty"
        )

    logger.info(f"[AUTH] Verifying token (length={len(token)}, preview={token[:12]}...{token[-8:] if len(token) > 12 else ''})")

    # Decode payload without initial signature check to read issuer and claims
    payload = decode_jwt_without_verification(token)
    issuer = payload.get("iss")
    logger.info(f"[AUTH] Decoded token payload: iss='{issuer}', sub='{payload.get('sub')}', claims={list(payload.keys())}")

    # Refresh issuer config dynamically
    allowed_issuers_list, issuer_secret_map = get_issuer_secrets_config()
    allowed_issuers_set = set(allowed_issuers_list)

    allow_any = (
        "*" in allowed_issuers_set
        or os.getenv("ALLOW_ANY_ISSUER", "").lower() in ("true", "1", "yes")
    )

    if not issuer:
        # Fallback for SSO tokens omitting iss but providing valid user claims
        has_user_claim = any(
            k in payload
            for k in ("cfmsId", "cfms_id", "sub", "name")
        )
        if not has_user_claim and not allow_any:
            logger.error("[AUTH] Token issuer missing and no valid user claims identified.")
            raise HTTPException(
                status_code=401,
                detail="Token issuer missing"
            )
        logger.info("[AUTH] Token issuer missing but recognized valid user claims. Allowing issuer check.")
    elif not allow_any and issuer not in allowed_issuers_set:
        logger.error(f"[AUTH] Unauthorized issuer '{issuer}'. Allowed issuers: {allowed_issuers_list}")
        raise HTTPException(
            status_code=403,
            detail=f"Unauthorized issuer: {issuer}"
        )
    else:
        logger.info(f"[AUTH] Issuer '{issuer}' is authorized against ALLOWED_ISSUERS.")

    # Check if client secret or PEM key is available for this issuer
    configured_secret = issuer_secret_map.get(issuer) if issuer else None
    if configured_secret:
        logger.info(f"[AUTH] Key / secret configured for issuer '{issuer}'. Invoking signature verification...")
        verify_jwt_signature(token, configured_secret)
    else:
        logger.info(f"[AUTH] No client secret/PEM configured for issuer '{issuer}'. Signature verification skipped.")

    # Check token expiration
    check_token_expiration(payload)
    return payload


def validate_issuer(func):
    """
    Decorator to authenticate and authorize JWT Bearer tokens:
    1. Validates Authorization header format ('Bearer <token>') or query token.
    2. Decodes token and extracts 'iss' (issuer) claim.
    3. Validates issuer against ALLOWED_ISSUERS list.
    4. Looks up matching client secret by index and performs verification.
    5. Validates token expiration ('exp'), honoring ALLOW_EXPIRED_TOKENS setting.
    6. Attaches validated payload to request.state.token_payload.
    """
    @wraps(func)
    async def wrapper(*args, **kwargs):
        request: Request = kwargs.get("request")
        if request is None:
            logger.error("[AUTH] Request object not found in endpoint kwargs.")
            raise HTTPException(
                status_code=500,
                detail="Request object not found"
            )

        client_host = getattr(getattr(request, "client", None), "host", "unknown")
        req_path = request.url.path
        logger.info(f"[AUTH] Inspecting request from {client_host} to {request.method} {req_path}")

        # Strict CWE-598 remediation: do not accept auth tokens from URL query parameters.
        # Tokens must be provided via Authorization (Bearer), X-Auth-Token headers, or request payload body.
        authorization = request.headers.get("Authorization") or request.headers.get("X-Auth-Token")
        if not authorization:
            payload_obj = kwargs.get("payload")
            if payload_obj:
                if hasattr(payload_obj, "token") and payload_obj.token:
                    authorization = payload_obj.token
                elif hasattr(payload_obj, "ssoAccessToken") and getattr(payload_obj, "ssoAccessToken", None):
                    authorization = getattr(payload_obj, "ssoAccessToken")
                elif isinstance(payload_obj, dict):
                    authorization = payload_obj.get("token") or payload_obj.get("ssoAccessToken")

        if not authorization:
            if request.query_params.get("token") or request.query_params.get("ssoAccessToken"):
                logger.warning(
                    f"[AUTH] Insecure token detected in URL query parameter on {req_path}. "
                    "Passing tokens in URLs is disallowed (CWE-598). Use Authorization header or POST body."
                )
            logger.warning(f"[AUTH] Missing Authorization header for request to {req_path}")
            raise HTTPException(
                status_code=401,
                detail="Authorization header missing"
            )

        payload = verify_token_string(authorization)

        # Attach validated token payload to request state for downstream handlers
        request.state.token_payload = payload
        logger.info(f"[AUTH] Token authentication SUCCESSFUL for user '{payload.get('cfmsId') or payload.get('cfms_id') or payload.get('name') or payload.get('sub') or 'unknown'}'")

        return await func(*args, **kwargs)
    return wrapper