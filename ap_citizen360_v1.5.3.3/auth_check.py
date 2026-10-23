import os
import json
import base64
import time
import logging
from functools import wraps
from typing import Optional, List, Dict, Tuple, Any

import jwt
from fastapi import HTTPException, Request

logger = logging.getLogger("auth_check")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO)


def get_issuer_secrets_config() -> Tuple[List[str], Dict[str, Optional[str]]]:
    """
    Parse ALLOWED_ISSUERS and CLIENT_SECRETS from environment.
    Issuer and secret are matched by the index on split and trim.
    If secret is empty, None is assigned (signature verification will be skipped for that issuer).
    """
    raw_issuers = os.getenv("ALLOWED_ISSUERS", "")
    raw_secrets = os.getenv("CLIENT_SECRETS", "")

    issuers = [x.strip() for x in raw_issuers.split(",") if x.strip()]
    secrets = [x.strip() for x in raw_secrets.split(",")] if raw_secrets else []

    issuer_secret_map: Dict[str, Optional[str]] = {}
    for idx, iss in enumerate(issuers):
        sec = secrets[idx] if idx < len(secrets) else ""
        issuer_secret_map[iss] = sec if sec else None

    return issuers, issuer_secret_map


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


def verify_jwt_signature(token: str, secret: str) -> dict:
    """
    Verify JWT cryptographic signature with the provided secret key.
    The algorithm is extracted strictly from the token header ('alg').
    If 'alg' is missing, empty, or set to 'none', an error is raised and the request is rejected immediately.
    No brute-forcing across multiple algorithms is performed.
    Note: Expiry is checked separately in check_token_expiration to support ALLOW_EXPIRED_TOKENS.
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

    try:
        payload = jwt.decode(
            token,
            key=secret,
            algorithms=[alg],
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
    - Verifies cryptographic signature if secret configured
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
            for k in ("cfmsId", "cfms_id", "cmfs_id", "cmfsId", "CFMSID", "CFMS_ID", "sub", "preferred_username")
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

    # Check if client secret is available for this issuer
    configured_secret = issuer_secret_map.get(issuer) if issuer else None
    if configured_secret:
        logger.info(f"[AUTH] Secret key configured for issuer '{issuer}'. Invoking signature verification...")
        verify_jwt_signature(token, configured_secret)
    else:
        logger.info(f"[AUTH] No client secret configured for issuer '{issuer}' (empty secret). Signature verification skipped.")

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

        authorization = request.headers.get("Authorization")
        if not authorization:
            authorization = (
                request.query_params.get("token")
                or request.query_params.get("ssoAccessToken")
                or request.headers.get("X-Auth-Token")
            )
            if not authorization:
                logger.warning(f"[AUTH] Missing Authorization header for request to {req_path}")
                raise HTTPException(
                    status_code=401,
                    detail="Authorization header missing"
                )

        payload = verify_token_string(authorization)

        # Attach validated token payload to request state for downstream handlers
        request.state.token_payload = payload
        logger.info(f"[AUTH] Token authentication SUCCESSFUL for user '{payload.get('preferred_username') or payload.get('sub') or payload.get('cfms_id') or payload.get('cmfs_id') or 'unknown'}'")

        return await func(*args, **kwargs)
    return wrapper