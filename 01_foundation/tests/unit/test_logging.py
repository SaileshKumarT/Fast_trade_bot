"""Redacting, non-blocking logging (§3: never log the secret, api-key or signature).

The secret is planted in every place a record can carry it, and every sink is grepped: the rotating file,
the console stream, an extra stream handler and a raw-record capture handler.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from deltabot.foundation.logging_setup import (
    RedactionFilter,
    configure_logging,
    key_fingerprint,
    redact_text,
    register_secret,
    shutdown_logging,
)

pytestmark = pytest.mark.unit

SECRET = "fakeSecretQ7w9E3r5T1y8U2i4O6p0"
KEY = "fakeKeyAbc123XYZ"
SIGNATURE = hashlib.sha256(b"GET1764000000/v2/orders").hexdigest()  # HMAC-SHA256 hex is 64 hex chars
HEX64 = "ab" * 32
HEADER_TOKEN = "tok3nNotRegistered99"  # only the api-key header pattern can catch this one
FORBIDDEN = (SECRET, KEY, SIGNATURE, HEX64, HEADER_TOKEN)


class Capture(logging.Handler):
    """Keeps every raw record attribute plus a JSON-ish rendering of it."""

    def __init__(self) -> None:
        super().__init__()
        self.dumps: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.dumps.append(repr(record.__dict__))
        self.dumps.append(self.format(record))


@pytest.fixture
def clean_logging() -> Iterator[None]:
    yield
    shutdown_logging()


def _all_text(log_dir: Path, *extra: str) -> str:
    files = sorted(log_dir.glob("*.log*"))
    assert files, "no log file written"
    return "\n".join([*(f.read_text(encoding="utf-8") for f in files), *extra])


@pytest.mark.usefixtures("clean_logging")
@pytest.mark.parametrize("as_json", [True, False])
def test_secret_never_reaches_any_handler(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], as_json: bool
) -> None:
    cap = Capture()
    stream = io.StringIO()
    configure_logging(
        "DEBUG",
        as_json,
        tmp_path,
        secrets=(SECRET, KEY),
        extra_handlers=(cap, logging.StreamHandler(stream)),
    )
    log = logging.getLogger("deltabot.test.redaction")

    log.info(f"inline secret {SECRET} key {KEY}")  # in msg
    log.info("args secret %s key %s sig %s", SECRET, KEY, SIGNATURE)  # in args
    log.info("dict arg %s", {"api-key": HEADER_TOKEN, "signature": SIGNATURE, "x": [SECRET]})
    log.info({"msg_is_dict": SECRET, "api-key": HEADER_TOKEN})  # non-str msg
    log.info(
        "extra",
        extra={
            "headers": {
                "api-key": HEADER_TOKEN,
                "signature": SIGNATURE,
                "nested": {"deep": [SECRET, (KEY,)]},
            },
            "body": f"payload with {HEX64}",
            "obj": RuntimeError(SECRET),
        },
    )
    log.info("raw header line: api-key: %s, signature=%s", HEADER_TOKEN, "short")
    log.warning("64-hex in text %s", HEX64)
    try:
        try:
            raise ValueError(f"inner {KEY}")
        except ValueError as inner:
            raise RuntimeError(f"boom {SECRET} {HEX64}") from inner
    except RuntimeError:
        log.exception("request failed sig=%s", SIGNATURE)
    log.error("stack", stack_info=True, extra={"api_secret": SECRET})
    logging.getLogger("httpx").info("third-party %s", SECRET)  # other loggers go through the same queue

    shutdown_logging()
    out, err = capsys.readouterr()
    text = _all_text(tmp_path, stream.getvalue(), out, err, *cap.dumps)
    for bad in FORBIDDEN:
        assert bad not in text, f"leaked {bad[:6]}..."
    # not vacuous: every record arrived, with redaction markers and the surrounding text intact
    assert len(cap.dumps) == 2 * 10
    assert "request failed" in text
    assert "RuntimeError: boom" in text and "inner" in text  # chained traceback kept, minus the secret
    assert "***" in text
    assert "third-party" in text


def test_redact_text_rules() -> None:
    register_secret(SECRET)
    register_secret("abc")  # too short to redact safely: ignored
    assert SECRET not in redact_text(f"x{SECRET}y")
    assert redact_text("abc") == "abc"
    assert HEX64 not in redact_text(f"h={HEX64}.")
    assert redact_text("a" * 63) == "a" * 63  # not 64 hex
    assert redact_text("g" * 64) == "g" * 64  # not hex
    for line in (
        f"api-key: {HEADER_TOKEN}",
        f'"api-key": "{HEADER_TOKEN}"',
        f"'API_KEY': '{HEADER_TOKEN}'",
        f"signature={HEADER_TOKEN}",
        f"apikey={HEADER_TOKEN}",
    ):
        red = redact_text(line)
        assert HEADER_TOKEN not in red
        assert "***" in red


def test_filter_handles_unformattable_record() -> None:
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "%s %s", (SECRET,), None)  # too few args
    assert RedactionFilter().filter(rec) is True
    assert SECRET not in str(rec.msg)
    assert rec.args is None


def test_key_fingerprint_is_sha256_prefix_8() -> None:
    # hand-computed: sha256(b"abc") = ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
    assert key_fingerprint("abc") == "ba7816bf"
    assert key_fingerprint("") == "e3b0c442"
    assert len(key_fingerprint(KEY)) == 8
    assert key_fingerprint(KEY) == hashlib.sha256(KEY.encode()).hexdigest()[:8]


class _Blocking(logging.Handler):
    """A handler slower than any real one: it blocks until the test releases it."""

    def __init__(self, gate: threading.Event) -> None:
        super().__init__()
        self.gate = gate
        self.count = 0

    def emit(self, record: logging.LogRecord) -> None:
        self.gate.wait()
        self.count += 1


@pytest.mark.usefixtures("clean_logging")
def test_logging_nonblocking_with_slow_handler(tmp_path: Path) -> None:
    gate = threading.Event()
    slow = _Blocking(gate)
    configure_logging("INFO", True, tmp_path, extra_handlers=(slow,), console=False)
    log = logging.getLogger("deltabot.test.perf")
    n = 2000
    durations: list[int] = []
    try:
        for i in range(n):
            t0 = time.perf_counter_ns()
            log.info("tick %d", i, extra={"k": i})
            durations.append(time.perf_counter_ns() - t0)
    finally:
        gate.set()
    durations.sort()
    p99_ms = durations[int(n * 0.99)] / 1e6
    assert p99_ms < 1.0, f"caller p99 {p99_ms:.3f} ms"
    shutdown_logging()  # drains the queue
    assert slow.count == n


@pytest.mark.usefixtures("clean_logging")
def test_configure_logging_json_lines_and_reconfigure(tmp_path: Path) -> None:
    configure_logging("WARNING", True, tmp_path, console=False)
    log = logging.getLogger("deltabot.test.json")
    log.info("dropped by level")
    log.warning("kept %s", "x", extra={"symbol": "BTCUSD", "qty": 1})
    configure_logging("INFO", True, tmp_path, console=False)  # reconfigure: no duplicate handlers
    log.info("second")
    shutdown_logging()
    lines = (tmp_path / "deltabot.log").read_text(encoding="utf-8").splitlines()
    recs = [json.loads(line) for line in lines]
    assert [r["msg"] for r in recs] == ["kept x", "second"]
    assert recs[0]["level"] == "WARNING"
    assert recs[0]["logger"] == "deltabot.test.json"
    assert recs[0]["symbol"] == "BTCUSD" and recs[0]["qty"] == 1
    assert recs[0]["ts"].endswith("Z")
    root = logging.getLogger()
    assert len(root.handlers) == 0  # shutdown removed the queue handler
    with pytest.raises(ValueError):
        configure_logging("LOUD", True, tmp_path)
    shutdown_logging()
    shutdown_logging()  # idempotent
