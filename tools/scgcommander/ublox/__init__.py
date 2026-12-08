"""Incremental u-blox NMEA/UBX reader with optional lossless raw capture.

Raw capture can go to several streams at once: "combined" (every byte as received),
"nmea" (only the NMEA sentences) and "ubx" (only the UBX frames). The decoder can also
turn on UBX output on the receiver by sending CFG-MSG commands, since a u-blox emits only
NMEA by default and UBX/RXM frames only once enabled.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path

import serial

UBX_SYNC = b"\xb5\x62"

# (class, id) of the UBX messages the enable step turns on: position/fix/time, per-satellite
# signal, fix status, DOP, and the raw measurement frames.
DEFAULT_UBX_MESSAGES = [
    (0x01, 0x07),  # NAV-PVT
    (0x01, 0x35),  # NAV-SAT
    (0x01, 0x03),  # NAV-STATUS
    (0x01, 0x04),  # NAV-DOP
    (0x02, 0x15),  # RXM-RAWX
    (0x02, 0x13),  # RXM-SFRBX
]

# Receiver-status messages whose availability depends on the protocol version.
MON_VER = (0x0A, 0x04)   # firmware/protocol version (polled, not enabled)
MON_HW = (0x0A, 0x09)    # antenna/jamming status, all generations
MON_RF = (0x0A, 0x38)    # per-RF-block status, protocol 18+ (u-blox M8 and later)
SEC_SIG = (0x27, 0x09)   # signal security: jamming/spoofing flags, protocol 27+ (F9)

_MESSAGE_NAMES = {
    MON_VER: "MON-VER", MON_HW: "MON-HW", MON_RF: "MON-RF", SEC_SIG: "SEC-SIG",
}


def message_label(msg_class, msg_id):
    """A short 'MON-RF' style name for a (class, id), or hex when unknown."""
    return _MESSAGE_NAMES.get((msg_class, msg_id), f"0x{msg_class:02X}-0x{msg_id:02X}")


def version_messages(version):
    """The status messages to enable for a receiver's protocol version.

    MON-HW works across generations; MON-RF arrived with protocol 18 (u-blox M8), and
    SEC-SIG (jamming/spoofing flags) with protocol 27 (u-blox F9). When the version is
    unknown, all three are tried: the receiver NAKs the ones it does not support.
    """
    if version is None:
        return [MON_HW, MON_RF, SEC_SIG]
    messages = [MON_HW]
    if version >= 18:
        messages.append(MON_RF)
    if version >= 27:
        messages.append(SEC_SIG)
    return messages


def parse_mon_ver_protocol(payload: bytes):
    """Protocol version (float) from a MON-VER payload, or None.

    MON-VER is swVersion[30], hwVersion[10], then 30-byte extension strings; one reads
    'PROTVER=27.11' (older firmware writes 'PROTVER 18.00'). Returns e.g. 27.11.
    """
    text = payload.decode("latin-1", errors="ignore")
    match = re.search(r"PROTVER[=\s]*([0-9]+(?:\.[0-9]+)?)", text)
    return float(match.group(1)) if match else None


def _ubx_checksum(body: bytes):
    ck_a = 0
    ck_b = 0
    for byte in body:
        ck_a = (ck_a + byte) & 0xFF
        ck_b = (ck_b + ck_a) & 0xFF
    return bytes([ck_a, ck_b])


def build_ubx(msg_class: int, msg_id: int, payload: bytes = b"") -> bytes:
    """Assemble a full UBX frame: sync, class, id, length, payload, checksum."""
    body = bytes([msg_class, msg_id, len(payload) & 0xFF, (len(payload) >> 8) & 0xFF]) + payload
    return UBX_SYNC + body + _ubx_checksum(body)


def _as_log_paths(paths):
    """Accept a single path (legacy, 'combined') or a {name: path} mapping."""
    if paths is None:
        return {}
    if isinstance(paths, (str, Path)):
        return {"combined": Path(paths)}
    return {name: Path(p) for name, p in paths.items() if p is not None}


class UBXDecoder:
    """Read serial data, expose decoded frame descriptions, and optionally log raw bytes.

    Raw capture is split as it is read, before parsing, so the "combined" stream holds every
    received byte (UBX/CFG, NMEA, unknown protocols and undecodable bytes), while the "nmea"
    and "ubx" streams hold only the complete sentences and frames of each kind.
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        *,
        timeout: float = 0.05,
        **serial_kwargs,
    ):
        self._serial = serial.Serial(
            port=port,
            baudrate=baudrate,
            timeout=timeout,
            **serial_kwargs,
        )
        self._buffer = bytearray()
        self._closed = False
        self._logs = {}          # name -> open binary file
        self._log_bytes = {}     # name -> bytes written
        self._raw_log_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self.protocol_version = None  # float, filled from MON-VER once it arrives

    # Raw logging -------------------------------------------------------------

    def start_raw_logging(self, paths):
        """Start captures. paths is a {name: path} mapping, or a single path (combined)."""
        paths = _as_log_paths(paths)
        with self._raw_log_lock:
            if self._logs:
                raise RuntimeError("raw logging is already active")
            self._open_streams(paths)
        return paths

    def _open_streams(self, paths):
        """Open each stream's file; must be called under the lock."""
        opened = {}
        try:
            for name, path in paths.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                opened[name] = path.open("xb")
        except Exception:
            for f in opened.values():
                f.close()
            raise
        self._logs = opened
        self._log_bytes = {name: 0 for name in opened}

    def _close_streams(self):
        """Flush and close every open stream; return {name: bytes}. Under the lock."""
        written = dict(self._log_bytes)
        for f in self._logs.values():
            try:
                f.flush()
            finally:
                f.close()
        self._logs = {}
        self._log_bytes = {}
        return written

    def bytes_written(self):
        """Bytes written per open stream, for logging checks."""
        with self._raw_log_lock:
            return dict(self._log_bytes)

    def close_raw_log(self):
        """Flush and close all captures; safe to call more than once.

        Returns {name: bytes} for the captures that were open, or None when none was.
        """
        with self._raw_log_lock:
            if not self._logs:
                return None
            return self._close_streams()

    def restart_raw_logging(self, paths):
        """Close the current captures and start fresh ones without stopping serial reads.

        Returns {name: bytes} for the captures that were just closed, so the caller can
        confirm the previous run's raw data reached the files.
        """
        paths = _as_log_paths(paths)
        with self._raw_log_lock:
            old = self._close_streams() if self._logs else {}
            # Open while holding the same lock used by the writers, so no received chunk
            # can be split across the old and new files during rotation.
            self._open_streams(paths)
        return old

    def _write_log(self, name, data):
        with self._raw_log_lock:
            f = self._logs.get(name)
            if f is not None:
                f.write(data)
                self._log_bytes[name] += len(data)

    # Sending to the receiver -------------------------------------------------

    def write_ubx(self, msg_class: int, msg_id: int, payload: bytes = b""):
        """Send one UBX frame to the receiver."""
        frame = build_ubx(msg_class, msg_id, payload)
        with self._write_lock:
            self._serial.write(frame)
            self._serial.flush()

    def enable_messages(self, messages=DEFAULT_UBX_MESSAGES, rate: int = 1):
        """Turn on the given UBX messages on the current port via CFG-MSG (RAM only).

        CFG-MSG (0x06,0x01) with a 3-byte payload [class, id, rate] sets the output rate of
        that message on the port the command arrives on. Returns the number of frames sent.
        """
        sent = 0
        for msg_class, msg_id in messages:
            self.write_ubx(0x06, 0x01, bytes([msg_class, msg_id, rate & 0xFF]))
            sent += 1
        return sent

    def poll_version(self):
        """Ask the receiver for MON-VER; the reply fills self.protocol_version."""
        self.write_ubx(*MON_VER)

    # Reading -----------------------------------------------------------------

    def close(self):
        """Close the serial port. The reader thread closes the raw files in its finally."""
        if self._closed:
            return
        self._closed = True
        try:
            self._serial.close()
        except (serial.SerialException, OSError):
            pass

    def get(self, timeout: float = 0.2):
        """Return the next complete NMEA line or UBX frame description, or None."""
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            message = self._extract_message()
            if message is not None:
                return message
            if self._closed or time.monotonic() >= deadline:
                return None

            try:
                waiting = self._serial.in_waiting
                chunk = self._serial.read(waiting if waiting > 0 else 1)
            except (serial.SerialException, OSError):
                if self._closed:
                    return None
                raise

            if chunk:
                # Combined holds every received byte, before any parsing.
                self._write_log("combined", chunk)
                self._buffer.extend(chunk)

    def _extract_message(self):
        while self._buffer:
            # NMEA: printable sentence beginning with '$' or '!' and ending in LF.
            nmea_positions = [
                p for p in (self._buffer.find(b"$"), self._buffer.find(b"!"))
                if p >= 0
            ]
            ubx_pos = self._buffer.find(UBX_SYNC)
            candidates = nmea_positions + ([ubx_pos] if ubx_pos >= 0 else [])

            if not candidates:
                self._buffer.clear()
                return None

            start = min(candidates)
            if start:
                del self._buffer[:start]

            if self._buffer.startswith((b"$", b"!")):
                end = self._buffer.find(b"\n")
                if end < 0:
                    return None
                raw = bytes(self._buffer[:end + 1])
                del self._buffer[:end + 1]
                self._write_log("nmea", raw)
                return raw.decode("ascii", errors="replace").strip()

            if self._buffer.startswith(UBX_SYNC):
                if len(self._buffer) < 6:
                    return None
                payload_length = self._buffer[4] | (self._buffer[5] << 8)
                frame_length = payload_length + 8
                if len(self._buffer) < frame_length:
                    return None
                frame = bytes(self._buffer[:frame_length])
                del self._buffer[:frame_length]
                self._write_log("ubx", frame)
                self._capture_version(frame)
                return self._describe_ubx(frame)

        return None

    def _capture_version(self, frame: bytes):
        """Fill self.protocol_version when the frame is a MON-VER reply."""
        if len(frame) < 8 or (frame[2], frame[3]) != MON_VER:
            return
        payload_length = frame[4] | (frame[5] << 8)
        version = parse_mon_ver_protocol(frame[6:6 + payload_length])
        if version is not None:
            self.protocol_version = version

    @staticmethod
    def _describe_ubx(frame: bytes):
        if len(frame) < 8:
            return f"UBX incomplete frame ({len(frame)} bytes)"

        msg_class = frame[2]
        msg_id = frame[3]
        payload_length = frame[4] | (frame[5] << 8)
        payload = frame[6:6 + payload_length]
        ck_a = 0
        ck_b = 0
        for byte in frame[2:-2]:
            ck_a = (ck_a + byte) & 0xFF
            ck_b = (ck_b + ck_a) & 0xFF
        checksum_ok = frame[-2] == ck_a and frame[-1] == ck_b

        class_names = {
            0x01: "NAV", 0x02: "RXM", 0x04: "INF",
            0x05: "ACK", 0x06: "CFG", 0x0A: "MON",
            0x0D: "TIM", 0x10: "ESF", 0x13: "MGA",
            0x21: "LOG", 0x27: "SEC", 0x28: "HNR",
        }
        message_names = {
            (0x01, 0x07): "PVT",
            (0x01, 0x03): "STATUS",
            (0x01, 0x04): "DOP",
            (0x01, 0x35): "SAT",
            (0x02, 0x13): "SFRBX",
            (0x02, 0x15): "RAWX",
            (0x05, 0x00): "NAK",
            (0x05, 0x01): "ACK",
            (0x06, 0x01): "MSG",
            (0x06, 0x08): "RATE",
            (0x06, 0x3E): "GNSS",
            (0x0A, 0x04): "VER",
            (0x0A, 0x09): "HW",
            (0x0A, 0x38): "RF",
            (0x27, 0x09): "SIG",
        }
        class_name = class_names.get(msg_class, f"0x{msg_class:02X}")
        message_name = message_names.get(
            (msg_class, msg_id), f"0x{msg_id:02X}"
        )
        status = "OK" if checksum_ok else "BAD CHECKSUM"
        return (
            f"UBX {class_name}-{message_name} "
            f"len={payload_length} checksum={status}"
        )
