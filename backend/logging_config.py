"""
Structured logging (TD#28).

Installs a JSON-lines formatter on the root logger so every log line from
every `amphive.*` logger (amphive.api, amphive.mqtt, amphive.db, ...) is one
parseable JSON object, carrying a request correlation id so an HTTP request
can be traced through to the MQTT command / session it triggered.

Usage (backend/main.py):
    from backend.logging_config import configure_logging
    configure_logging()   # replaces logging.basicConfig(level=logging.INFO)

The HTTP middleware in main.py calls set_correlation_id() per request (from
the incoming X-Request-ID header, or a generated one) before invoking the
route handler. Because it's a contextvars.ContextVar, the value is visible to
everything awaited within that request's asyncio task — including a
synchronous MQTT publish made directly from a route handler — without having
to thread an id through every function signature. Code running outside that
task (paho-mqtt's own callback thread, background services like the session
reaper) sees the default "-" unless it sets its own id.

Deliberately dependency-free: a ~30-line custom logging.Formatter covers the
one JSON shape we need, so this doesn't pull in python-json-logger or
structlog for it.
"""
import json
import logging
import os
import re
import sys
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Optional

# Default correlation id for log records emitted with none set (background
# tasks, startup/shutdown code, the paho-mqtt callback thread, etc.).
UNSET_CORRELATION_ID = "-"

# Attributes present on every stdlib LogRecord (logging/__init__.py's
# `makeRecord`), used to tell a caller's `extra={...}` fields apart from the
# record's own bookkeeping when flattening a record to JSON. Includes
# `message`/`asctime`, which stdlib Formatter.format() lazily adds to the
# record in place — relevant if some other handler's formatter (e.g. a test
# framework's log capture) touches the same record before ours does.
_STANDARD_LOG_RECORD_FIELDS = {
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process", "taskName", "correlation_id",
    "message", "asctime",
}

_correlation_id_var: ContextVar[str] = ContextVar(
    "amphive_correlation_id", default=UNSET_CORRELATION_ID
)


def set_correlation_id(correlation_id: Optional[str]) -> None:
    """Bind a correlation id to the current context (asyncio task / thread).
    Falls back to UNSET_CORRELATION_ID for None/empty so a blank header can't
    disable correlation for the rest of the request."""
    _correlation_id_var.set(correlation_id or UNSET_CORRELATION_ID)


def get_correlation_id() -> str:
    """Read the correlation id bound to the current context ("-" if unset)."""
    return _correlation_id_var.get()


# --- PII redaction ---------------------------------------------------------
# Any email-shaped token in a rendered log message or in a structured extra
# field is masked to `f***t@domain` before it ever reaches a formatter.
# The lengths are the limits for real addresses. Without them the search is
# quadratic, and one long logged value could block the event loop for minutes.
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,253}\.[A-Za-z]{2,63}")

# Structured `extra={...}` keys that carry an address. Masked by name so a
# value that isn't email-shaped (e.g. a truncated or malformed address) is
# still redacted rather than passing the regex by accident.
_PII_EXTRA_KEYS = ("email", "to", "driver_email", "actor_email", "recipient")


def mask_email(address: str) -> str:
    """`sarthak@example.com` -> `s***k@example.com`.

    Keeps the domain (useful for ops: which provider bounced, which tenant's
    vanity domain) and the first/last character of the local part (enough to
    eyeball-match against a known account) while removing the address itself.
    Locals shorter than 3 characters keep only the first character, so a short
    address isn't effectively published by the mask.
    """
    local, sep, domain = address.partition("@")
    if not sep:
        return address
    if len(local) >= 3:
        masked_local = f"{local[0]}***{local[-1]}"
    elif local:
        masked_local = f"{local[0]}***"
    else:
        masked_local = "***"
    return f"{masked_local}@{domain}"


# Characters that let a logged value break or rewrite a plain-format line:
# control characters other than tab and newline, the Unicode line separators,
# and lone surrogates (they fail to encode, so the record would be dropped).
_UNSAFE_PLAIN_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")


def _mask_emails_in(text: str) -> str:
    return _EMAIL_RE.sub(lambda m: mask_email(m.group(0)), text)


class PiiRedactionFilter(logging.Filter):
    """Masks email addresses in the message body, the exception text and the
    known PII extras.

    A Filter (not a Formatter) so it runs once, before formatting, and applies
    to both JsonFormatter and PlainFormatter. Set `LOG_REDACT_PII=0` to turn
    it off — an incident-response escape hatch, not the default.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        for key in _PII_EXTRA_KEYS:
            value = getattr(record, key, None)
            if isinstance(value, str) and "@" in value:
                setattr(record, key, mask_email(value))

        # An exception message often quotes the address (SMTP, database
        # errors). Formatters reuse exc_text when it is already set.
        if record.exc_info:
            record.exc_text = _mask_emails_in(
                record.exc_text or logging.Formatter().formatException(record.exc_info)
            )

        # Render msg % args once and mask the result. Only replace the record's
        # msg/args when a mask actually applied, so unaffected records keep
        # stdlib's lazy interpolation.
        try:
            rendered = record.getMessage()
        except Exception:  # pragma: no cover — malformed args are the caller's bug
            return True
        if "@" in rendered:
            masked = _mask_emails_in(rendered)
            if masked != rendered:
                record.msg, record.args = masked, ()
        return True


class CorrelationIdFilter(logging.Filter):
    """Stamps `record.correlation_id` from the current context on every
    record that passes through a handler this filter is attached to."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = get_correlation_id()
        return True


def _json_safe(value):
    """Best-effort JSON coercion for an extra field's value. Most extras are
    already primitives (ids, strings, floats); anything json can't serialize
    natively (Decimal, datetime, enums, ...) is stringified rather than
    dropped or left to blow up json.dumps."""
    try:
        json.dumps(value)
        return value
    except TypeError:
        return str(value)


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts (ISO-8601 UTC), level, logger, msg,
    correlation_id, plus any structured `extra={...}` fields the call site
    attached (e.g. gateway_id, plug_id, session_id)."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "correlation_id": getattr(record, "correlation_id", UNSET_CORRELATION_ID),
        }

        for key, value in record.__dict__.items():
            if key in _STANDARD_LOG_RECORD_FIELDS or key in payload or key.startswith("_"):
                continue
            payload[key] = _json_safe(value)

        if record.exc_info:
            # exc_text is the copy PiiRedactionFilter masked.
            payload["exc_info"] = record.exc_text or self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)

        return json.dumps(payload, default=str)


class PlainFormatter(logging.Formatter):
    """Human-readable format for local dev (LOG_FORMAT=plain).

    A record starts at column 0; its further lines (a traceback, a multi-line
    message) are indented, so a logged value cannot pose as a new record.
    Other control characters are printed as escapes.
    """

    def __init__(self):
        super().__init__(
            fmt="%(asctime)s %(levelname)-8s %(name)s [%(correlation_id)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    def format(self, record: logging.LogRecord) -> str:
        text = _UNSAFE_PLAIN_RE.sub(lambda m: ascii(m.group())[1:-1], super().format(record))
        return text.replace("\n", "\n    ")


def configure_logging() -> None:
    """
    Install a structured formatter on the root logger, replacing the old
    `logging.basicConfig(level=logging.INFO)`. Every `amphive.*` module
    logger propagates here unchanged.

    Env:
      LOG_LEVEL  — default INFO (DEBUG/INFO/WARNING/ERROR/CRITICAL)
      LOG_FORMAT — "json" (default, one object per line) or "plain" (for
                   local console readability)
      LOG_REDACT_PII — "1" (default) masks email addresses in every record;
                   "0" disables the mask for incident response

    Idempotent: safe to call more than once (e.g. test setup) — clears any
    handlers a previous call (or basicConfig) installed on the root logger
    first, so lines aren't duplicated or double-formatted.
    """
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    fmt = os.getenv("LOG_FORMAT", "json").lower()

    handler = logging.StreamHandler(sys.stdout)
    if os.getenv("LOG_REDACT_PII", "1").strip().lower() not in ("0", "false", "no", "off"):
        handler.addFilter(PiiRedactionFilter())
    handler.addFilter(CorrelationIdFilter())
    handler.setFormatter(PlainFormatter() if fmt == "plain" else JsonFormatter())

    root = logging.getLogger()
    root.setLevel(level)
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(handler)
