"""
Error Sanitizer Utility for AP Citizen 360.

This module maps raw technical database errors, parser exceptions, internal timeouts,
and service failures into polite, reasonable, user-friendly sentences suitable for
the frontend chat UI, while preserving raw errors for server logs and Excel audit trails.
"""

import re
from typing import Any, Optional


# User-friendly messages for different error categories
MSG_SCHEMA_MISMATCH = (
    "The requested information or attributes could not be located in the current database schema. "
    "Please try rephrasing your question or specifying different criteria."
)
MSG_SYNTAX_ERROR = (
    "We were unable to generate a valid database query for this request. "
    "Please try simplifying or rephrasing your question."
)
MSG_CONNECTION_TIMEOUT = (
    "The database service is temporarily unavailable or taking longer than expected. "
    "Please try again shortly."
)
MSG_MODEL_UNAVAILABLE = (
    "The AI query assistant service is temporarily unavailable. "
    "Please try again in a few moments."
)
MSG_NO_DATA = (
    "I do not have data present in the database to answer this question."
)
MSG_UNABLE_TO_RETRIEVE = (
    "I was unable to retrieve data for this query. Please try rephrasing your question."
)
MSG_CANCELLED = (
    "Query execution was cancelled."
)
MSG_GUARDRAIL_BLOCKED = (
    "I cannot process this query due to content safety policy. Please adjust your request."
)
MSG_ACCESS_DENIED = (
    "Access Denied: You do not have permission to access the requested data or feature. "
    "Please contact an administrator."
)
MSG_GENERIC_FALLBACK = (
    "An unexpected issue occurred while processing your request. "
    "Please try again or rephrase your question."
)


# Regex patterns for matching error categories
_RE_SCHEMA = re.compile(
    r"(could not resolve (table|column|field) reference|"
    r"no such (table|column)|"
    r"unknown column|"
    r"table .* doesn't exist|"
    r"column .* does not exist|"
    r"analysisexception)",
    re.IGNORECASE,
)

_RE_SYNTAX = re.compile(
    r"(parseexception|"
    r"syntax error|"
    r"mismatched input|"
    r"reserved keyword|"
    r"encountered: unknown last token|"
    r"unexpected token|"
    r"cannot interpret token|"
    r"operationalerror: near)",
    re.IGNORECASE,
)

_RE_CONNECTION = re.compile(
    r"(ttransportexception|"
    r"could not connect to impalad|"
    r"kerberos|"
    r"kinit|"
    r"connection refused|"
    r"connection reset|"
    r"broken pipe|"
    r"timeout|"
    r"timed out|"
    r"hive_mcp_enabled|"
    r"impala execution is disabled|"
    r"thrift|"
    r"socket\.timeout)",
    re.IGNORECASE,
)

_RE_MODEL = re.compile(
    r"(vllm model .* is not available|"
    r"vllm is running|"
    r"model not found|"
    r"ollama_status|"
    r"connection error.*8000|"
    r"litellm)",
    re.IGNORECASE,
)

_RE_CANCELLED = re.compile(
    r"(cancelled|canceled|task was destroyed|cancel action)",
    re.IGNORECASE,
)

_RE_GUARDRAIL = re.compile(
    r"(content policy violation|guardrail blocked|safety policy)",
    re.IGNORECASE,
)

_RE_ACCESS = re.compile(
    r"(access denied|privilege is not granted|deactivated|forbidden|privilege.*restricted)",
    re.IGNORECASE,
)

_RE_NO_DATA = re.compile(
    r"(do not have data present in the database|"
    r"no data found|"
    r"did not return an executed sql query|"
    r"no query result was returned)",
    re.IGNORECASE,
)

_RE_TECHNICAL_LEAK = re.compile(
    r"(traceback|"
    r"exception|"
    r"error|"
    r"failed|"
    r"caused by|"
    r"\.py\b|"
    r"line \d+|"
    r"select\s+|"
    r"from\s+|"
    r"where\s+|"
    r"group by\s+|"
    r"order by\s+|"
    r"call last)",
    re.IGNORECASE,
)


def is_user_friendly(text: str) -> bool:
    """
    Check if a text string is genuinely user-friendly natural language
    suitable for directly showing to users, rather than a technical error.
    """
    if not text or not isinstance(text, str):
        return False

    cleaned = text.strip()
    if not cleaned:
        return False

    # Multi-line strings with code or stack traces are not friendly
    if cleaned.count("\n") > 1:
        return False

    # If it contains clear technical markers or traces, it is not friendly
    if _RE_TECHNICAL_LEAK.search(cleaned):
        # Allow specific friendly messages that happen to contain words like 'policy' or 'access denied'
        if _RE_ACCESS.search(cleaned) or _RE_GUARDRAIL.search(cleaned) or _RE_CANCELLED.search(cleaned):
            return True
        return False

    # Friendly conversational openings
    friendly_starters = (
        "i ", "we ", "the requested", "please ", "here is", "there are", "no records", "sorry"
    )
    return cleaned.lower().startswith(friendly_starters)


def sanitize_user_error(error_input: Any, fallback: Optional[str] = None) -> str:
    """
    Sanitize an error object, exception, or string into a reasonable, user-friendly line.

    Args:
        error_input: The raw error message, Exception, or dictionary payload.
        fallback: Optional custom fallback message if error cannot be classified.

    Returns:
        A clean, polite sentence suitable for display on the frontend.
    """
    if error_input is None:
        return fallback or MSG_GENERIC_FALLBACK

    if isinstance(error_input, dict):
        raw_msg = (
            error_input.get("error_msg")
            or error_input.get("error")
            or error_input.get("detail")
            or str(error_input)
        )
    elif isinstance(error_input, Exception):
        raw_msg = str(error_input)
    else:
        raw_msg = str(error_input).strip()

    if not raw_msg:
        return fallback or MSG_GENERIC_FALLBACK

    # If already user-friendly natural language (and does NOT contain technical signatures)
    if is_user_friendly(raw_msg) and not (
        _RE_SCHEMA.search(raw_msg)
        or _RE_SYNTAX.search(raw_msg)
        or _RE_CONNECTION.search(raw_msg)
        or _RE_MODEL.search(raw_msg)
    ):
        return raw_msg

    # Categorize using regex patterns
    if _RE_CANCELLED.search(raw_msg):
        return MSG_CANCELLED

    if _RE_GUARDRAIL.search(raw_msg):
        return MSG_GUARDRAIL_BLOCKED

    if _RE_ACCESS.search(raw_msg):
        return MSG_ACCESS_DENIED

    if _RE_MODEL.search(raw_msg):
        return MSG_MODEL_UNAVAILABLE

    if _RE_CONNECTION.search(raw_msg):
        return MSG_CONNECTION_TIMEOUT

    if _RE_SCHEMA.search(raw_msg):
        return MSG_SCHEMA_MISMATCH

    if _RE_SYNTAX.search(raw_msg):
        return MSG_SYNTAX_ERROR

    if _RE_NO_DATA.search(raw_msg):
        return MSG_NO_DATA

    return fallback or MSG_GENERIC_FALLBACK
