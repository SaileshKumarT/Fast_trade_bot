"""Non-blocking, redacting logging (§3: never log the secret, ``api-key`` or ``signature``).

``configure_logging`` replaces the root handlers with one ``QueueHandler``. Records are **redacted before they
are queued**, so every downstream handler (rotating file, console, anything passed in ``extra_handlers``) only
ever sees redacted data. A ``QueueListener`` thread does the slow I/O; the caller never waits on it.

Redaction covers the formatted message (``msg`` and ``args``), every ``extra`` field (nested dicts, lists,
arbitrary objects), exception tracebacks (chained ones too) and ``stack_info``. It removes:

* values of ``api-key`` / ``signature`` / ``api-secret``-like headers and dict keys;
* any 64-hex-digit string (HMAC-SHA256 signatures, raw secrets);
* the literal values registered with ``register_secret`` or ``configure_logging(secrets=...)``.
"""

from __future__ import annotations

import atexit
import copy
import hashlib
import json as _json
import logging
import logging.handlers
import queue
import re
import sys
import time
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

__all__ = [
    "JsonFormatter",
    "RedactionFilter",
    "configure_logging",
    "key_fingerprint",
    "redact_text",
    "register_secret",
    "shutdown_logging",
]

MASK = "***"
_MIN_SECRET_LEN = 4
_SENSITIVE = r"api[-_]?key|api[-_]?secret|signature|secret"
_HEADER_RE = re.compile(rf"""(?i)(["']?(?:{_SENSITIVE})["']?\s*[:=]\s*["']?)([^"'\s,;}}\]]+)""")
_SENSITIVE_KEY_RE = re.compile(rf"(?i)^(?:{_SENSITIVE})$")
_HEX64_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
_SECRETS: set[str] = set()
_STD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__) | {"message", "asctime"}
_FILE_NAME = "deltabot.log"
_MAX_BYTES = 20 * 1024 * 1024
_BACKUPS = 10

_state: dict[str, Any] = {"listener": None, "handler": None}


def key_fingerprint(key: str) -> str:
    """``sha256(key)[:8]``: the only form in which an API key may be logged."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]


def register_secret(value: str) -> None:
    """Redact this literal value everywhere from now on (values shorter than 4 chars are ignored)."""
    if len(value) >= _MIN_SECRET_LEN:
        _SECRETS.add(value)


def redact_text(text: str) -> str:
    for secret in sorted(_SECRETS, key=len, reverse=True):
        text = text.replace(secret, MASK)
    text = _HEADER_RE.sub(lambda m: m.group(1) + MASK, text)
    return _HEX64_RE.sub(MASK, text)


def _redact_value(value: object) -> object:
    if value is None or isinstance(value, bool | int | float | Decimal):
        return value
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            str(k): MASK if _SENSITIVE_KEY_RE.match(str(k)) else _redact_value(v) for k, v in value.items()
        }
    if isinstance(value, list | tuple | set | frozenset):
        return [_redact_value(v) for v in value]
    return redact_text(str(value))


class RedactionFilter(logging.Filter):
    """Rewrites a record in place so that nothing sensitive survives. Never drops a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # a bad format string must not hide or leak anything
            message = f"{record.msg!r} % {record.args!r}"
        record.msg = redact_text(message)
        record.args = None
        if record.exc_info:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_info = None
        if record.exc_text:
            record.exc_text = redact_text(record.exc_text)
        if record.stack_info:
            record.stack_info = redact_text(record.stack_info)
        for name in list(record.__dict__):
            if name not in _STD_ATTRS:
                record.__dict__[name] = (
                    MASK if _SENSITIVE_KEY_RE.match(name) else _redact_value(record.__dict__[name])
                )
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts (UTC, ISO with Z), level, logger, msg, exc, stack, then extras."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        out: dict[str, object] = {
            "ts": ts,
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_text:
            out["exc"] = record.exc_text
        if record.stack_info:
            out["stack"] = record.stack_info
        for name, value in record.__dict__.items():
            if name not in _STD_ATTRS and name not in out:
                out[name] = value
        return _json.dumps(out, default=str, ensure_ascii=False)


class _RedactingQueueHandler(logging.handlers.QueueHandler):
    """Redacts (via its filter) and enqueues a copy; keeps msg / exc_text / extras separate for formatters."""

    def prepare(self, record: logging.LogRecord) -> logging.LogRecord:
        return copy.copy(record)


def _text_formatter() -> logging.Formatter:
    fmt = logging.Formatter(
        "%(asctime)s.%(msecs)03dZ %(levelname)s %(name)s %(message)s", "%Y-%m-%dT%H:%M:%S"
    )
    fmt.converter = time.gmtime
    return fmt


def shutdown_logging() -> None:
    """Stop the listener (draining the queue), close handlers and detach from the root logger. Idempotent."""
    listener: logging.handlers.QueueListener | None = _state["listener"]
    handler: logging.Handler | None = _state["handler"]
    _state["listener"] = _state["handler"] = None
    if listener is not None:
        listener.stop()
        for h in listener.handlers:
            h.close()
    if handler is not None:
        logging.getLogger().removeHandler(handler)
        handler.close()


def configure_logging(
    level: str,
    json: bool,
    log_dir: Path,
    *,
    secrets: Iterable[str] = (),
    extra_handlers: Sequence[logging.Handler] = (),
    console: bool = True,
) -> None:
    """Install queue-based, redacting logging on the root logger (replacing earlier configuration).

    ``secrets`` are literal values to redact (the API key and secret). ``extra_handlers`` receive the same
    redacted records as the rotating file (``log_dir/deltabot.log``) and the console (stderr).
    """
    numeric = logging.getLevelNamesMapping().get(level.upper())
    if numeric is None:
        raise ValueError(f"unknown log level {level!r}")
    shutdown_logging()
    for value in secrets:
        register_secret(value)

    formatter: logging.Formatter = JsonFormatter() if json else _text_formatter()
    log_dir.mkdir(parents=True, exist_ok=True)
    sinks: list[logging.Handler] = [
        logging.handlers.RotatingFileHandler(
            log_dir / _FILE_NAME, maxBytes=_MAX_BYTES, backupCount=_BACKUPS, encoding="utf-8"
        )
    ]
    if console:
        sinks.append(logging.StreamHandler(sys.stderr))
    for sink in sinks:
        sink.setFormatter(formatter)
    sinks.extend(extra_handlers)
    for sink in sinks:
        sink.addFilter(RedactionFilter())  # defence in depth; records are already redacted upstream

    q: queue.SimpleQueue[logging.LogRecord] = queue.SimpleQueue()
    handler = _RedactingQueueHandler(q)
    handler.addFilter(RedactionFilter())
    listener = logging.handlers.QueueListener(q, *sinks, respect_handler_level=True)

    root = logging.getLogger()
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(numeric)
    _state["listener"], _state["handler"] = listener, handler
    listener.start()


atexit.register(shutdown_logging)
