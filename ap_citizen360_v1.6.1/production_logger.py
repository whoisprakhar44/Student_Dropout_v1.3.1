"""
production_logger.py
Enterprise-grade Unified Production Logging & Network Routing Audit Subsystem.

Features:
- Best-practice Time-Based File Naming:
    * Active log file: logs/app_YYYY-MM-DD.log (e.g. logs/app_2026-09-28.log)
    * Length-based rollover files: logs/app_YYYY-MM-DD_HHMMSS.log (timestamped chunks when maxBytes is reached)
    * Symlink alias: logs/app_latest.log -> active log file
- Best-practice Time-Based Request Correlation IDs:
    * req_YYYYMMDD_HHMMSS_0001 for HTTP requests
    * ws_YYYYMMDD_HHMMSS_0001 for WebSocket connections
- Single Unified Module Tag: [app] across all log statements
- Standardized 5-character aligned log level tags: [INFO ], [WARN ], [ERROR], [DEBUG], [CRIT ]
- High-precision timestamps with millisecond accuracy (YYYY-MM-DD HH:MM:SS.mmm)
- ANSI colorized console formatter for terminal and container outputs
- Full network routing interception (ASGI Middleware):
    * Real client IP:Port resolution (detecting X-Forwarded-For proxy chains, X-Real-IP)
    * Destination server host:port resolution
    * Inbound request routing: [CLIENT:PORT -> SERVER:PORT]
    * Outbound response routing: [SERVER:PORT -> CLIENT:PORT] with status, latency (ms), and size
    * Severity mapping: 2xx/3xx -> INFO, 4xx -> WARN, 5xx -> ERROR
    * WebSocket connection, frames, and disconnection routing
- Outbound external HTTP request tracking (requests library hook)
- Seamless integration with real-time web UI log streaming (log_streamer.py)
"""

import os
import re
import sys
import time
import json
import logging
import urllib.parse
from logging.handlers import RotatingFileHandler
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from http import HTTPStatus

# ── Color Palette & Constants ──────────────────────────────────────────────────
ANSI_RESET = "\033[0m"
ANSI_DIM = "\033[2m"
ANSI_BOLD = "\033[1m"
ANSI_CYAN = "\033[36m"
ANSI_BLUE = "\033[34m"
ANSI_GREEN = "\033[32m"
ANSI_YELLOW = "\033[33m"
ANSI_RED = "\033[31m"
ANSI_MAGENTA = "\033[35m"
ANSI_BOLD_RED_BG = "\033[1;37;41m"
ANSI_BOLD_YELLOW = "\033[1;33m"
ANSI_BOLD_GREEN = "\033[1;32m"
ANSI_BOLD_CYAN = "\033[1;36m"

LEVEL_TAGS = {
    logging.DEBUG: "DEBUG",
    logging.INFO: "INFO ",
    logging.WARNING: "WARN ",
    logging.ERROR: "ERROR",
    logging.CRITICAL: "CRIT ",
}

LEVEL_COLORS = {
    logging.DEBUG: "\033[90m",          # Muted Gray
    logging.INFO: ANSI_CYAN,            # Cyan
    logging.WARNING: ANSI_BOLD_YELLOW,  # Bright Yellow / Amber
    logging.ERROR: ANSI_RED,            # Bright Red
    logging.CRITICAL: ANSI_BOLD_RED_BG, # Bold White on Red Background
}


# ── Sensitive Data Redaction ────────────────────────────────────────────────────

# Query-parameter keys whose values must never appear in logs.
_SENSITIVE_PARAMS: frozenset = frozenset(
    {
        "jwt",
        "token",
        "authtoken",
        "auth_token",
        "access_token",
        "refresh_token",
        "ssoaccesstoken",
        "code",
        "totp",
        "otp",
        "password",
        "secret",
        "key",
        "access_key",
        "cfms_id",
        "cfmsid",
        "cmfs_id",
        "user_id",
        "userid",
        "username",
    }
)

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-_\.]+", re.IGNORECASE)
_JWT_RE = re.compile(
    r"eyJ[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]+\.[A-Za-z0-9\-_]*"
)


def _scrub_url(url: str) -> str:
    """Replace token/JWT values in URL query strings with [REDACTED]."""
    if "?" not in url:
        return url
    path, _, qs = url.partition("?")
    try:
        parts = urllib.parse.parse_qs(qs, keep_blank_values=True)
        scrubbed = {
            k: (["[REDACTED]"] if k.lower() in _SENSITIVE_PARAMS else v)
            for k, v in parts.items()
        }
        new_qs = urllib.parse.urlencode(scrubbed, doseq=True)
        return f"{path}?{new_qs}" if new_qs else path
    except Exception:
        return path


class SensitiveDataFilter(logging.Filter):
    """Redact Bearer tokens and raw JWT strings from any log record."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        try:
            msg = record.getMessage()
            msg = _BEARER_RE.sub(r"\1[REDACTED]", msg)
            msg = _JWT_RE.sub("[REDACTED-JWT]", msg)
            record.msg = msg
            record.args = ()  # args already interpolated into msg above
        except Exception:
            pass
        return True


# ── User & Client IP Context (Correlates logs per user & request) ─────────────
import contextvars

current_user_var: contextvars.ContextVar[str] = contextvars.ContextVar("current_user", default="")
current_client_ip_var: contextvars.ContextVar[str] = contextvars.ContextVar("current_client_ip", default="")


def get_current_user() -> str:
    """Retrieve the current context username or empty string."""
    return current_user_var.get()


def set_current_user(username: Optional[str]) -> None:
    """Set the current context username for logging correlation."""
    current_user_var.set(username or "")


def get_current_client_ip() -> str:
    """Retrieve the current context client IP or empty string."""
    return current_client_ip_var.get()


def set_current_client_ip(client_ip: Optional[str]) -> None:
    """Set the current context client IP for logging correlation."""
    current_client_ip_var.set(client_ip or "")


def extract_client_ip(conn_or_scope: Any) -> str:
    """
    Extract sanitized real client IP from Request, WebSocket, or ASGI scope,
    resolving reverse proxy chains: X-Forwarded-For, X-Real-IP, CF-Connecting-IP.
    """
    if conn_or_scope is None:
        return "127.0.0.1"

    # 1. FastAPI Request or WebSocket object
    headers = getattr(conn_or_scope, "headers", None)
    if headers is not None:
        forwarded = headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
        real_ip = headers.get("x-real-ip") or headers.get("cf-connecting-ip")
        if real_ip:
            return real_ip.strip()

    # 2. Connection client property (host, port)
    client = getattr(conn_or_scope, "client", None)
    if client:
        if hasattr(client, "host") and client.host:
            return str(client.host)
        if isinstance(client, (list, tuple)) and len(client) > 0 and client[0]:
            return str(client[0])

    # 3. Raw ASGI scope dictionary
    if isinstance(conn_or_scope, dict):
        raw_headers = conn_or_scope.get("headers", [])
        header_map: Dict[str, str] = {}
        for k, v in raw_headers:
            try:
                header_map[k.decode("latin-1").lower()] = v.decode("latin-1")
            except Exception:
                pass
        forwarded = header_map.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
        real_ip = header_map.get("x-real-ip") or header_map.get("cf-connecting-ip")
        if real_ip:
            return real_ip.strip()
        c = conn_or_scope.get("client")
        if c and len(c) > 0 and c[0]:
            return str(c[0])

    return "127.0.0.1"


def _should_skip_user_suffix(msg: str) -> bool:
    """Determine if user suffix should be skipped to prevent redundant formatting."""
    stripped = msg.strip()
    if not stripped:
        return True
    # Divider/border lines (e.g. "============", "------------")
    if len(stripped) >= 3 and set(stripped).issubset({"=", "-", "*", "#", "_"}):
        return True
    # Check if user/username is already in the message
    stripped_lower = stripped.lower()
    if "user=" in stripped_lower or "username=" in stripped_lower:
        return True
    # Dedicated query received / completed banners that already have dedicated User field
    if any(b in stripped for b in ("📥 [NEW QUERY RECEIVED]", "⚡ [WS QUERY RECEIVED]", "📤 [QUERY COMPLETED]", "📤 [WS QUERY COMPLETED]")):
        return True
    if any(
        stripped.startswith(prefix)
        for prefix in (
            "User:",
            "Client IP:",
            "Session:",
            "Question:",
            "Request ID:",
            "SQL:",
            "Results:",
            "Timings:",
        )
    ):
        return True
    return False


# ── Time-Based Request ID Generator ────────────────────────────────────────────
_request_counter = 0


def generate_time_based_id(prefix: str = "req") -> str:
    """Generate human-readable, chronological, time-based tracking ID: req_YYYYMMDD_HHMMSS_0001."""
    global _request_counter
    _request_counter += 1
    now_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{now_str}_{_request_counter:04d}"


# ── Formatters ─────────────────────────────────────────────────────────────────
class ProductionFileFormatter(logging.Formatter):
    """
    Standardized plain-text production formatter for file logs.
    Includes millisecond timestamps, uniformly aligned tags [INFO ], [WARN ], [ERROR], [DEBUG],
    unified [app] module tag, and appends user identifier (| user=<username>) for tracking.
    """
    def formatTime(self, record: logging.LogRecord, datefmt: Optional[str] = None) -> str:
        dt = datetime.fromtimestamp(record.created)
        base_time = dt.strftime(datefmt or "%Y-%m-%d %H:%M:%S")
        return f"{base_time}.{int(record.msecs):03d}"

    def format(self, record: logging.LogRecord) -> str:
        tag = LEVEL_TAGS.get(record.levelno, record.levelname[:5].ljust(5))
        record.level_tag = tag
        asctime = self.formatTime(record)
        msg = record.getMessage()

        exc_text = ""
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self.formatException(record.exc_info)
            if record.exc_text:
                exc_text = f"\n{record.exc_text}"

        username = (
            getattr(record, "username", None)
            or getattr(record, "user", None)
            or current_user_var.get()
        )
        if username and not _should_skip_user_suffix(msg):
            msg = f"{msg} | user={username}"

        # Single unified module tag: [app]
        return f"{asctime} [{tag}] [app] {msg}{exc_text}"


class ColoredConsoleFormatter(logging.Formatter):
    """
    High-contrast ANSI colorized console formatter for terminal and container outputs.
    Enhances readability of log tags, network routing arrows, status codes, and user context.
    """
    def __init__(self, use_colors: bool = True):
        super().__init__()
        self.use_colors = use_colors

    def formatTime(self, record: logging.LogRecord, datefmt: Optional[str] = None) -> str:
        dt = datetime.fromtimestamp(record.created)
        base_time = dt.strftime(datefmt or "%Y-%m-%d %H:%M:%S")
        return f"{base_time}.{int(record.msecs):03d}"

    def format(self, record: logging.LogRecord) -> str:
        tag = LEVEL_TAGS.get(record.levelno, record.levelname[:5].ljust(5))
        asctime = self.formatTime(record)
        msg = record.getMessage()

        exc_text = ""
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = self.formatException(record.exc_info)
            if record.exc_text:
                exc_text = f"\n{record.exc_text}"

        username = (
            getattr(record, "username", None)
            or getattr(record, "user", None)
            or current_user_var.get()
        )
        user_suffix = ""
        if username and not _should_skip_user_suffix(msg):
            if self.use_colors:
                user_suffix = f" {ANSI_DIM}|{ANSI_RESET} {ANSI_BLUE}user={ANSI_RESET}{ANSI_BOLD_CYAN}{username}{ANSI_RESET}"
            else:
                user_suffix = f" | user={username}"

        if not self.use_colors:
            return f"{asctime} [{tag}] [app] {msg}{user_suffix}{exc_text}"

        level_color = LEVEL_COLORS.get(record.levelno, ANSI_RESET)
        
        # Colorize routing symbols in message if present
        colored_msg = msg
        if "->" in colored_msg:
            colored_msg = colored_msg.replace("->", f"{ANSI_BOLD_GREEN}->{ANSI_RESET}")
        if "<-" in colored_msg:
            colored_msg = colored_msg.replace("<-", f"{ANSI_MAGENTA}<-{ANSI_RESET}")
        if "X" in colored_msg:
            colored_msg = colored_msg.replace("X", f"{ANSI_RED}X{ANSI_RESET}")
        if "🔌" in colored_msg:
            colored_msg = colored_msg.replace("🔌", f"{ANSI_BOLD_CYAN}🔌{ANSI_RESET}")

        formatted = (
            f"{ANSI_DIM}{asctime}{ANSI_RESET} "
            f"{level_color}[{tag}]{ANSI_RESET} "
            f"{ANSI_BLUE}[app]{ANSI_RESET} "
            f"{colored_msg}{user_suffix}{exc_text}"
        )
        return formatted


# ── Time-Based Rotating File Handler ───────────────────────────────────────────
class TimestampedRotatingFileHandler(RotatingFileHandler):
    """
    Production file handler following industry time-based naming conventions:
    - Active file: app_YYYY-MM-DD.log (e.g. app_2026-09-28.log)
    - Length rollover files: app_YYYY-MM-DD_HHMMSS.log (timestamped when length threshold is exceeded)
    - Day rollover: automatically switches to the new date's file at midnight
    - Symlink: app_latest.log -> points to the current active file
    """
    def __init__(
        self,
        directory: Path,
        prefix: str = "app",
        max_bytes: int = 10 * 1024 * 1024,
        backup_count: int = 10,
        encoding: str = "utf-8",
        delay: bool = True,
    ):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.prefix = prefix
        self.current_date = datetime.now().strftime("%Y-%m-%d")
        
        filepath = self.directory / f"{self.prefix}_{self.current_date}.log"
        super().__init__(
            str(filepath),
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding=encoding,
            delay=delay,
        )
        self._update_latest_symlink()

    def _update_latest_symlink(self) -> None:
        """Create or update app_latest.log symlink pointing to active log file."""
        latest_path = self.directory / f"{self.prefix}_latest.log"
        active_target = Path(self.baseFilename).name
        try:
            if latest_path.is_symlink() or latest_path.exists():
                latest_path.unlink()
            os.symlink(active_target, latest_path)
        except Exception:
            pass

    def emit(self, record: logging.LogRecord) -> None:
        # Check if date rolled over to next day
        now_date = datetime.now().strftime("%Y-%m-%d")
        if now_date != self.current_date:
            self._rollover_to_new_date(now_date)
        super().emit(record)

    def _rollover_to_new_date(self, new_date: str) -> None:
        """Switch to new date's log file when calendar day rolls over."""
        if self.stream:
            self.stream.close()
            self.stream = None
        self.current_date = new_date
        self.baseFilename = os.path.abspath(self.directory / f"{self.prefix}_{self.current_date}.log")
        self._update_latest_symlink()

    def doRollover(self) -> None:
        """
        Rollover when file length threshold (maxBytes) is exceeded.
        Archives the chunk with an exact time-based filename: app_YYYY-MM-DD_HHMMSS.log
        """
        if self.stream:
            self.stream.close()
            self.stream = None

        time_str = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        rotated_path = self.directory / f"{self.prefix}_{time_str}.log"
        
        counter = 1
        while rotated_path.exists():
            rotated_path = self.directory / f"{self.prefix}_{time_str}_{counter:02d}.log"
            counter += 1

        if os.path.exists(self.baseFilename):
            try:
                os.rename(self.baseFilename, rotated_path)
            except OSError:
                pass

        self._prune_old_backups()
        self._update_latest_symlink()

        if not self.delay:
            self.stream = self._open()

    def _prune_old_backups(self) -> None:
        """Remove oldest archives if exceeding backupCount."""
        if self.backupCount <= 0:
            return
        pattern = f"{self.prefix}_*.log"
        active_name = Path(self.baseFilename).name
        files = [
            f for f in self.directory.glob(pattern)
            if f.name != active_name and not f.name.endswith("_latest.log")
        ]
        files.sort(key=lambda p: p.stat().st_mtime)
        while len(files) > self.backupCount:
            oldest = files.pop(0)
            try:
                oldest.unlink()
            except Exception:
                pass


# ── Configuration & Setup ──────────────────────────────────────────────────────
_logging_initialized = False
network_logger = logging.getLogger("app")


def setup_production_logging(
    log_dir_path: Optional[str] = None,
    log_level: Optional[str] = None,
    max_bytes: int = 10 * 1024 * 1024,  # 10 MB per length-based split chunk
    backup_count: int = 10,
    enable_console_colors: Optional[bool] = None,
) -> None:
    """
    Initialize enterprise production logging with time-based file naming and length-based rollover.
    Active file: logs/app_YYYY-MM-DD.log (and logs/app_latest.log symlink).
    Rolled-over files: logs/app_YYYY-MM-DD_HHMMSS.log.
    """
    global _logging_initialized
    if _logging_initialized:
        return

    # Determine paths and settings
    base_dir = Path(__file__).resolve().parent
    env_dir = os.getenv("LOG_DIR", "logs")
    log_dir = Path(log_dir_path or (base_dir / env_dir)).resolve()
    log_dir.mkdir(parents=True, exist_ok=True)

    # Clean up legacy unformatted/multi-module files
    for old_file in (log_dir / "app.log", log_dir / "error.log", log_dir / "network.log"):
        try:
            if old_file.exists():
                old_file.unlink()
        except Exception:
            pass

    level_str = (log_level or os.getenv("LOG_LEVEL", "INFO")).upper().strip()
    root_level = getattr(logging, level_str, logging.INFO)

    env_max_bytes = os.getenv("LOG_MAX_BYTES")
    if env_max_bytes and env_max_bytes.isdigit():
        max_bytes = int(env_max_bytes)

    env_backup_count = os.getenv("LOG_BACKUP_COUNT")
    if env_backup_count and env_backup_count.isdigit():
        backup_count = int(env_backup_count)

    env_color = os.getenv("LOG_CONSOLE_COLOR", "").lower()
    if enable_console_colors is not None:
        use_colors = enable_console_colors
    elif env_color in ("false", "0", "no"):
        use_colors = False
    elif env_color in ("true", "1", "yes"):
        use_colors = True
    else:
        use_colors = sys.stdout.isatty()

    file_formatter = ProductionFileFormatter()
    console_formatter = ColoredConsoleFormatter(use_colors=use_colors)

    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)  # Root captures all, handlers filter
    root_logger.handlers.clear()

    # 1. Console Stream Handler
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(root_level)
    console_handler.setFormatter(console_formatter)
    root_logger.addHandler(console_handler)

    # 2. Time-Based Rotating File Handler (app_YYYY-MM-DD.log -> app_YYYY-MM-DD_HHMMSS.log on split)
    time_file_handler = TimestampedRotatingFileHandler(
        directory=log_dir,
        prefix="app",
        max_bytes=max_bytes,
        backup_count=backup_count,
        encoding="utf-8",
        delay=True,
    )
    time_file_handler.setLevel(root_level)
    time_file_handler.setFormatter(file_formatter)
    root_logger.addHandler(time_file_handler)

    # 3. Connect real-time log_streamer (for live web terminal & TOTP UI)
    try:
        from log_streamer import log_manager
        log_manager.setFormatter(file_formatter)
        if log_manager not in root_logger.handlers:
            root_logger.addHandler(log_manager)
    except ImportError:
        pass

    # Align uvicorn loggers with standard production formatters
    for uvicorn_logger_name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        u_logger = logging.getLogger(uvicorn_logger_name)
        u_logger.handlers.clear()
        u_logger.propagate = True

    # 4. Attach LiteLLM suppression filter to all handlers and loggers
    try:
        from log_streamer import LiteLLMLogFilter, install_litellm_log_filter
        _flt = LiteLLMLogFilter()
        console_handler.addFilter(_flt)
        time_file_handler.addFilter(_flt)
        root_logger.addFilter(_flt)
        install_litellm_log_filter()
    except Exception:
        pass

    # 4b. Attach sensitive-data redaction filter to all handlers
    _sensitive_filter = SensitiveDataFilter()
    console_handler.addFilter(_sensitive_filter)
    time_file_handler.addFilter(_sensitive_filter)
    try:
        from log_streamer import log_manager as _lm
        _lm.addFilter(_sensitive_filter)
    except Exception:
        pass

    # 5. Install outbound HTTP request logger for requests calls (Ollama, vLLM, APIs)
    install_outbound_network_logger()

    _logging_initialized = True
    active_path = time_file_handler.baseFilename
    split_size_mb = round(max_bytes / (1024 * 1024), 1)
    root_logger.info(
        f"Production logging initialized. Active log: {active_path} "
        f"(Time-based rollover at {split_size_mb}MB, keeping {backup_count} files, Level: {level_str})"
    )


# ── Outbound Network Logger (Hooks requests calls) ──────────────────────────────
_requests_hooked = False


def install_outbound_network_logger() -> None:
    """
    Instruments requests.Session.send to log all outbound HTTP network requests
    and incoming responses with exact latency, destination, and status code.
    Completely skips any request targeting LiteLLM or /litellm.
    """
    global _requests_hooked
    if _requests_hooked:
        return

    try:
        import requests.sessions
        _orig_send = requests.sessions.Session.send

        def _instrumented_send(self: Any, request: Any, **kwargs: Any) -> Any:
            method = getattr(request, "method", "GET")
            url = getattr(request, "url", "unknown")
            url_str = str(url).lower()

            # Skip all outbound logging for LiteLLM endpoints or LiteLLM target backend
            litellm_target = os.getenv("LITELLM_URL", "").strip().rstrip("/").lower()
            if "litellm" in url_str or "/litellm" in url_str or (litellm_target and litellm_target in url_str):
                return _orig_send(self, request, **kwargs)

            start_time = time.perf_counter()

            network_logger.info(f"-> OUTBOUND HTTP [Local -> {url}] {method}")

            try:
                response = _orig_send(self, request, **kwargs)
                duration_ms = (time.perf_counter() - start_time) * 1000
                status_code = getattr(response, "status_code", 200)
                reason = getattr(response, "reason", "")

                size_bytes = 0
                if hasattr(response, "_content") and response._content is not None:
                    size_bytes = len(response._content)
                elif hasattr(response, "headers"):
                    cl = response.headers.get("Content-Length")
                    if cl and cl.isdigit():
                        size_bytes = int(cl)

                lvl = (
                    logging.ERROR if status_code >= 500
                    else logging.WARNING if status_code >= 400
                    else logging.INFO
                )
                network_logger.log(
                    lvl,
                    f"<- INBOUND HTTP [{url} -> Local] {status_code} {reason} | "
                    f"duration={duration_ms:.2f}ms | size={_format_bytes(size_bytes)}"
                )
                return response
            except Exception as exc:
                duration_ms = (time.perf_counter() - start_time) * 1000
                network_logger.error(
                    f"X OUTBOUND HTTP FAILED [Local -> {url}] {method} | "
                    f"duration={duration_ms:.2f}ms | error={type(exc).__name__}: {exc}"
                )
                raise

        requests.sessions.Session.send = _instrumented_send
        _requests_hooked = True
    except Exception:
        pass


def _format_bytes(size: int) -> str:
    """Format bytes count into clean human-readable representation."""
    if size < 1024:
        return f"{size}B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f}KB"
    return f"{size / (1024 * 1024):.2f}MB"


# ── Full Network Routing Middleware (ASGI) ─────────────────────────────────────
class NetworkRoutingMiddleware:
    """
    Pure ASGI middleware that tracks and logs the complete routing lifecycle:
    - Real client IP:Port resolution (detecting proxy headers: X-Forwarded-For, X-Real-IP)
    - Destination server host:port resolution
    - Time-based request correlation IDs (req_YYYYMMDD_HHMMSS_0001)
    - Inbound request routing: [CLIENT_IP:PORT -> SERVER_HOST:PORT]
    - Outbound response routing: [SERVER_HOST:PORT -> CLIENT_IP:PORT]
    - Status code, millisecond latency, and payload size
    - Severity mapping: 2xx/3xx -> INFO, 4xx -> WARN, 5xx -> ERROR
    - WebSocket connection handshakes, incoming/outgoing frames, and disconnection
    """

    def __init__(self, app: Any):
        self.app = app
        self.logger = network_logger

    async def __call__(self, scope: Dict[str, Any], receive: Callable, send: Callable) -> None:
        if scope["type"] == "http":
            await self._handle_http(scope, receive, send)
        elif scope["type"] == "websocket":
            await self._handle_websocket(scope, receive, send)
        else:
            await self.app(scope, receive, send)

    def _extract_routing_endpoints(self, scope: Dict[str, Any]) -> tuple[str, str, Dict[str, str]]:
        """Extract sanitized (client_addr, server_addr, header_map) from ASGI scope."""
        header_map: Dict[str, str] = {}
        for k, v in scope.get("headers", []):
            try:
                header_map[k.decode("latin-1").lower()] = v.decode("latin-1")
            except Exception:
                pass

        # 1. Resolve Client IP & Port
        client_host = "127.0.0.1"
        client_port = "0"
        if scope.get("client"):
            c = scope["client"]
            if len(c) > 0 and c[0]:
                client_host = str(c[0])
            if len(c) > 1 and c[1] is not None:
                client_port = str(c[1])

        forwarded_for = header_map.get("x-forwarded-for")
        if forwarded_for:
            real_client_ip = forwarded_for.split(",")[0].strip()
        else:
            real_client_ip = (
                header_map.get("x-real-ip")
                or header_map.get("cf-connecting-ip")
                or client_host
            )

        forwarded_port = header_map.get("x-forwarded-port")
        if forwarded_port and forwarded_port.isdigit():
            real_client_port = forwarded_port
        else:
            real_client_port = client_port

        client_addr = f"{real_client_ip}:{real_client_port}"

        # 2. Resolve Server Host & Port
        server_host = "0.0.0.0"
        server_port = "80"
        if scope.get("server"):
            s = scope["server"]
            if len(s) > 0 and s[0]:
                server_host = str(s[0])
            if len(s) > 1 and s[1] is not None:
                server_port = str(s[1])

        host_header = header_map.get("host")
        if host_header:
            if ":" in host_header:
                h, p = host_header.split(":", 1)
                server_host = h
                if p.isdigit():
                    server_port = p
            else:
                server_host = host_header

        server_addr = f"{server_host}:{server_port}"
        return client_addr, server_addr, header_map

    async def _handle_http(self, scope: Dict[str, Any], receive: Callable, send: Callable) -> None:
        path = scope.get("path", "")
        raw_path = scope.get("raw_path", b"").decode("latin-1", "ignore")
        root_path = scope.get("root_path", "")
        full_req_path = f"{root_path}{path}".lower()
        if "/litellm" in path or "litellm" in path.lower() or "litellm" in raw_path.lower() or "litellm" in full_req_path:
            await self.app(scope, receive, send)
            return

        client_addr, server_addr, headers = self._extract_routing_endpoints(scope)
        client_ip = client_addr.split(":")[0] if ":" in client_addr else client_addr
        set_current_client_ip(client_ip)
        method = scope.get("method", "GET")
        query_bytes = scope.get("query_string", b"")
        query_str = f"?{query_bytes.decode('latin-1')}" if query_bytes else ""
        full_path = _scrub_url(f"{path}{query_str}")
        http_version = scope.get("http_version", "1.1")

        # Time-based Request Correlation ID (e.g. req_20260928_213500_0001)
        request_id = headers.get("x-request-id")
        if not request_id:
            request_id = generate_time_based_id("req")

        content_length = headers.get("content-length")
        content_type = headers.get("content-type")
        user_agent = headers.get("user-agent", "")
        if len(user_agent) > 50:
            user_agent = user_agent[:47] + "..."

        meta_parts = []
        if content_length:
            meta_parts.append(f"size={_format_bytes(int(content_length))}")
        if content_type:
            meta_parts.append(f"type={content_type.split(';')[0]}")
        if user_agent:
            meta_parts.append(f"ua={user_agent}")
        meta_str = f" | {' | '.join(meta_parts)}" if meta_parts else ""

        # Inbound Request Log
        self.logger.info(
            f"-> INCOMING HTTP [{client_addr} -> {server_addr}] {method} {full_path} | "
            f"req_id={request_id} | HTTP/{http_version}{meta_str}"
        )

        start_time = time.perf_counter()
        status_code = 500
        response_bytes = 0

        async def wrapped_send(message: Dict[str, Any]) -> None:
            nonlocal status_code, response_bytes
            msg_type = message.get("type")
            if msg_type == "http.response.start":
                status_code = message.get("status", 200)
                resp_headers = list(message.get("headers", []))
                resp_headers.append((b"x-request-id", request_id.encode("latin-1")))
                message = dict(message)
                message["headers"] = resp_headers
            elif msg_type == "http.response.body":
                body = message.get("body", b"")
                if body:
                    response_bytes += len(body)
            await send(message)

        try:
            await self.app(scope, receive, wrapped_send)
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            self.logger.error(
                f"X FAILED HTTP [{server_addr} -> {client_addr}] 500 Internal Server Error | "
                f"{method} {full_path} | req_id={request_id} | "
                f"duration={duration_ms:.2f}ms | error={type(exc).__name__}: {exc}"
            )
            raise
        else:
            duration_ms = (time.perf_counter() - start_time) * 1000
            try:
                status_phrase = HTTPStatus(status_code).phrase
            except Exception:
                status_phrase = ""
            status_display = f"{status_code} {status_phrase}".strip()

            if status_code >= 500:
                log_lvl = logging.ERROR
            elif status_code >= 400:
                log_lvl = logging.WARNING
            else:
                log_lvl = logging.INFO

            self.logger.log(
                log_lvl,
                f"<- OUTGOING HTTP [{server_addr} -> {client_addr}] {status_display} | "
                f"{method} {full_path} | req_id={request_id} | "
                f"duration={duration_ms:.2f}ms | size={_format_bytes(response_bytes)}"
            )

    async def _handle_websocket(self, scope: Dict[str, Any], receive: Callable, send: Callable) -> None:
        path = scope.get("path", "")
        raw_path = scope.get("raw_path", b"").decode("latin-1", "ignore")
        root_path = scope.get("root_path", "")
        full_req_path = f"{root_path}{path}".lower()
        if "/litellm" in path or "litellm" in path.lower() or "litellm" in raw_path.lower() or "litellm" in full_req_path:
            await self.app(scope, receive, send)
            return

        client_addr, server_addr, headers = self._extract_routing_endpoints(scope)
        client_ip = client_addr.split(":")[0] if ":" in client_addr else client_addr
        set_current_client_ip(client_ip)
        query_bytes = scope.get("query_string", b"")
        query_str = f"?{query_bytes.decode('latin-1')}" if query_bytes else ""
        full_path = _scrub_url(f"{path}{query_str}")
        request_id = headers.get("x-request-id") or generate_time_based_id("ws")

        self.logger.info(
            f"-> INCOMING WS CONNECT [{client_addr} -> {server_addr}] {full_path} | req_id={request_id}"
        )

        async def wrapped_receive() -> Dict[str, Any]:
            msg = await receive()
            msg_type = msg.get("type", "")
            if msg_type == "websocket.receive":
                text = msg.get("text", "")
                bytes_data = msg.get("bytes", b"")
                size = len(text.encode("utf-8")) if text else len(bytes_data) if bytes_data else 0
                action_info = ""
                if text:
                    try:
                        data = json.loads(text)
                        if isinstance(data, dict) and "action" in data:
                            action_info = f" | action={data['action']}"
                    except Exception:
                        pass
                self.logger.info(
                    f"-> INCOMING WS MSG [{client_addr} -> {server_addr}] {path} | "
                    f"size={_format_bytes(size)}{action_info}"
                )
            elif msg_type == "websocket.disconnect":
                code = msg.get("code", 1000)
                self.logger.info(
                    f"🔌 WS DISCONNECT [{client_addr} X {server_addr}] {path} | code={code}"
                )
            return msg

        async def wrapped_send(msg: Dict[str, Any]) -> None:
            msg_type = msg.get("type", "")
            if msg_type == "websocket.accept":
                self.logger.info(
                    f"<- OUTGOING WS ACCEPT [{server_addr} -> {client_addr}] {path} | 101 Switching Protocols"
                )
            elif msg_type == "websocket.send":
                text = msg.get("text", "")
                bytes_data = msg.get("bytes", b"")
                size = len(text.encode("utf-8")) if text else len(bytes_data) if bytes_data else 0
                type_info = ""
                if text:
                    try:
                        data = json.loads(text)
                        if isinstance(data, dict) and "type" in data:
                            type_info = f" | type={data['type']}"
                    except Exception:
                        pass
                self.logger.info(
                    f"<- OUTGOING WS MSG [{server_addr} -> {client_addr}] {path} | "
                    f"size={_format_bytes(size)}{type_info}"
                )
            elif msg_type == "websocket.close":
                code = msg.get("code", 1000)
                self.logger.info(
                    f"🔌 WS CLOSE [{server_addr} -> {client_addr}] {path} | code={code}"
                )
            await send(msg)

        try:
            await self.app(scope, wrapped_receive, wrapped_send)
        except Exception as exc:
            self.logger.error(
                f"X WS ERROR [{client_addr} X {server_addr}] {path} | error={type(exc).__name__}: {exc}"
            )
            raise
