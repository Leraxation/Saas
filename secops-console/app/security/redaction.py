"""Removes secrets from anything that is about to be logged."""

import logging
import re

REDACTED = "[REDACTED]"

_SENSITIVE_KEYS = (
    r"[\w-]*(?:password|passwd|pwd|secret|token|cookie|authorization|session|otp|totp"
    r"|api[_-]?key|mfa[_-]?code)[\w-]*"
)
_HEADER = re.compile(r"(?i)\b(authorization|(?:set-)?cookie)(\s*[:=]\s*)[^\r\n]+")
_QUOTED_PAIR = re.compile(rf"(?i)({_SENSITIVE_KEYS}['\"]?\s*[:=]\s*)(\"[^\"]*\"|'[^']*')")
_BARE_PAIR = re.compile(rf"(?i)({_SENSITIVE_KEYS}\s*[:=]\s*)(?!\[REDACTED\])[^\s,;&'\"}}]+")
_KNOWN_SHAPES = re.compile(r"\$argon2\w*\$[^\s'\"]+|\bso[st]_[A-Za-z0-9_-]{16,}")


def redact(text: str) -> str:
    """Replace secret values, app tokens, and password hashes with a marker."""
    text = _KNOWN_SHAPES.sub(REDACTED, text)
    text = _HEADER.sub(rf"\1\2{REDACTED}", text)
    text = _QUOTED_PAIR.sub(rf"\1{REDACTED}", text)
    return _BARE_PAIR.sub(rf"\1{REDACTED}", text)


class RedactionFilter(logging.Filter):
    """Redacts the final message and any traceback of every record it sees."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Rewrite the record in place and always keep it."""
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        return True


def configure_logging() -> None:
    """Send application logs through the redaction filter."""
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(RedactionFilter())
    root = logging.getLogger("secops")
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    for server_handler in logging.getLogger("uvicorn").handlers:
        server_handler.addFilter(RedactionFilter())
