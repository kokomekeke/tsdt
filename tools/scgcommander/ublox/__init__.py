"""Incremental u-blox NMEA/UBX reader with optional lossless raw capture."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import serial


class UBXDecoder:
    """Read serial data, expose decoded frame descriptions, and optionally log raw bytes.

    Raw capture is performed immediately after each serial read and before parsing.
    Therefore the binary log contains all received bytes, including UBX/CFG frames,
    NMEA, unknown protocols, and bytes that the parser cannot interpret.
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
        self._raw_log_file = None
        self._raw_log_lock = threading.Lock()
        self._bytes_written = 0

    def start_raw_logging(self, path: str | Path):
        """Start a new binary capture. Must be called before the reader thread."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._raw_log_lock:
            if self._raw_log_file is not None:
                raise RuntimeError("raw logging is already active")
            self._raw_log_file = path.open("xb")
            self._bytes_written = 0
        return path

    def bytes_written(self):
        """Bytes written to the capture that is open now, for logging checks."""
        with self._raw_log_lock:
            return self._bytes_written

    def close_raw_log(self):
        """Flush and close the capture; safe to call more than once.

        Returns the number of bytes written to the capture, or None when none was open.
        """
        with self._raw_log_lock:
            if self._raw_log_file is None:
                return None
            written = self._bytes_written
            try:
                self._raw_log_file.flush()
            finally:
                self._raw_log_file.close()
                self._raw_log_file = None
            return written

    def restart_raw_logging(self, path: str | Path):
        """Close the current capture and start a fresh one without stopping serial reads.

        Returns (new path, bytes that went to the capture that was just closed), so the
        caller can confirm the previous run's raw data really reached the file.
        """
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._raw_log_lock:
            old_file = self._raw_log_file
            old_bytes = self._bytes_written
            self._raw_log_file = None
            if old_file is not None:
                try:
                    old_file.flush()
                finally:
                    old_file.close()
            # Open while holding the same lock used by get(), so no received
            # chunk can be written partly to the old file during rotation.
            self._raw_log_file = path.open("xb")
            self._bytes_written = 0
        return path, old_bytes

    def close(self):
        """Close the serial port. The reader thread closes the raw file in its finally."""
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
                with self._raw_log_lock:
                    if self._raw_log_file is not None:
                        self._raw_log_file.write(chunk)
                        self._bytes_written += len(chunk)
                self._buffer.extend(chunk)

    def _extract_message(self):
        while self._buffer:
            # NMEA: printable sentence beginning with '$' or '!' and ending in LF.
            nmea_positions = [
                p for p in (self._buffer.find(b"$"), self._buffer.find(b"!"))
                if p >= 0
            ]
            ubx_pos = self._buffer.find(b"\xb5\x62")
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
                return raw.decode("ascii", errors="replace").strip()

            if self._buffer.startswith(b"\xb5\x62"):
                if len(self._buffer) < 6:
                    return None
                payload_length = self._buffer[4] | (self._buffer[5] << 8)
                frame_length = payload_length + 8
                if len(self._buffer) < frame_length:
                    return None
                frame = bytes(self._buffer[:frame_length])
                del self._buffer[:frame_length]
                return self._describe_ubx(frame)

        return None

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
            0x0D: "TIM", 0x13: "MGA", 0x21: "ESF",
            0x27: "LOG", 0x28: "SEC",
        }
        message_names = {
            (0x01, 0x07): "PVT",
            (0x01, 0x03): "STATUS",
            (0x01, 0x35): "SAT",
            (0x05, 0x00): "NAK",
            (0x05, 0x01): "ACK",
            (0x06, 0x01): "MSG",
            (0x06, 0x08): "RATE",
            (0x06, 0x3E): "GNSS",
            (0x0A, 0x04): "VERSION",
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
