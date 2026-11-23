"""The json of the mqtt messages, as docs/readme/mqtt-protocol.md describes them.

The server reads these with src/SCG/Json/Rid.cpp. Nothing checks that the two agree, a
change of the format has to be made on both sides.
"""

import datetime
import json
import re
from dataclasses import dataclass

COMMAND_QOS = 2

# the commands and the fields of their extras, in the order the editor shows them
COMMANDS = {
    "TEST_SETUP": ("scenario_url", "start_time", "test_id"),
    "TEST_START": ("test_id",),
    "TEST_CANCEL": ("test_id",),
    "INT_STOP": (),
    "INT_START": (),
    "TEST_UPDATE": (),
    "TEST_END": (),
}

TEST_STATUSES = (
    "TEST_INIT",
    "TEST_PREPARE",
    "TEST_READY",
    "TEST_RUNNING",
    "TEST_COMPLETED",
    "TEST_FAILED",
)

# a test in one of these has no start ahead of it
FINAL_TEST_STATUSES = ("TEST_RUNNING", "TEST_COMPLETED", "TEST_FAILED")

SIGNAL_TYPES = ("none", "jamming", "spoofing")


def command_payload(command, extras):
    return json.dumps({"command": command, "extras": extras})


@dataclass
class TestStatus:
    timestamp: str
    test_id: str
    test_status: str


@dataclass
class SignalStatus:
    timestamp: str
    type: str


@dataclass
class SessionLog:
    timestamp: str
    session_id: str | None
    subsystem: str
    severity: str
    message: str


class MessageError(Exception):
    pass


def _object(payload):
    try:
        doc = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise MessageError(f"not json: {e}") from e
    if not isinstance(doc, dict):
        raise MessageError("not a json object")
    return doc


def _field(doc, key, choices=None):
    value = doc.get(key)
    if not isinstance(value, str):
        raise MessageError(f"{key} is missing or not a string")
    if choices is not None and value not in choices:
        raise MessageError(f"unknown {key}: {value}")
    return value


def parse_test_status(payload):
    doc = _object(payload)
    return TestStatus(
        timestamp=_field(doc, "timestamp"),
        test_id=_field(doc, "test_id"),
        test_status=_field(doc, "test_status", TEST_STATUSES),
    )


def parse_signal_status(payload):
    doc = _object(payload)
    return SignalStatus(
        timestamp=_field(doc, "timestamp"),
        type=_field(doc, "type", SIGNAL_TYPES),
    )


def parse_session_log(payload):
    doc = _object(payload)
    session_id = doc.get("session_id")
    return SessionLog(
        timestamp=_field(doc, "timestamp"),
        session_id=session_id if isinstance(session_id, str) else None,
        subsystem=_field(doc, "subsystem"),
        severity=_field(doc, "severity"),
        message=_field(doc, "message"),
    )


_RELATIVE = re.compile(r"^\+\s*(\d+(?:\.\d+)?)\s*([smh]?)$")
_UNIT_S = {"": 1, "s": 1, "m": 60, "h": 3600}


def parse_start_time(text, now=None):
    """Reads a start time typed into the editor and returns it as an aware datetime.

    ISO 8601 with an offset or a Z is taken as it is. +90, +90s, +5m and +1h are that far
    from now, rounded down to a whole second. A time without an offset is refused, the
    server needs one
    """
    text = text.strip()
    if now is None:
        now = datetime.datetime.now(datetime.timezone.utc)

    m = _RELATIVE.match(text)
    if m:
        seconds = float(m.group(1)) * _UNIT_S[m.group(2)]
        return (now + datetime.timedelta(seconds=seconds)).replace(microsecond=0)

    try:
        t = datetime.datetime.fromisoformat(text)
    except ValueError as e:
        raise MessageError(f"not a time: {text}") from e
    if t.tzinfo is None:
        raise MessageError(f"the time has no offset: {text}")
    return t


def format_start_time(t):
    """The form the server reads, local time with its offset and whole seconds."""
    return t.astimezone().replace(microsecond=0).isoformat()
