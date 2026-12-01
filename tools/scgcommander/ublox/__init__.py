"""u-blox serial message reader.

The decoder accepts NMEA sentences (ASCII lines beginning with '$' or '!') and
UBX binary frames (sync bytes 0xB5 0x62). It returns readable strings suitable
for displaying in the Commander DataTable.

Dependency:
    pip install pyserial

Usage:
    decoder = UBXDecoder("/dev/ttyACM0", baudrate=9600)
    message = decoder.get(timeout=0.2)
    decoder.close()
"""

from __future__ import annotations

import time

import serial


# Common UBX message names. Unknown messages are still reported by class/id.
_UBX_CLASS_NAMES = {
    0x01: "NAV",
    0x02: "RXM",
    0x04: "INF",
    0x05: "ACK",
    0x06: "CFG",
    0x0A: "MON",
    0x0D: "TIM",
    0x10: "ESF",
    0x13: "MGA",
    0x21: "LOG",
    0x27: "SEC",
    0x28: "HNR",
}

_UBX_MESSAGE_NAMES = {
    (0x01, 0x07): "PVT",
    (0x01, 0x02): "POSLLH",
    (0x01, 0x03): "STATUS",
    (0x01, 0x04): "DOP",
    (0x01, 0x06): "SOL",
    (0x01, 0x12): "VELNED",
    (0x01, 0x20): "TIMEGPS",
    (0x01, 0x21): "TIMEUTC",
    (0x05, 0x00): "NAK",
    (0x05, 0x01): "ACK",
}


class UBXDecoder:
    """Read and frame NMEA/UBX messages from a serial port.

    ``get(timeout=...)`` returns one complete message as a string, or ``None``
    if no complete message arrives before the timeout.
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        *,
        timeout: float = 0.05,
        **serial_kwargs,
    ):
        if not port:
            raise ValueError("A serial port name is required")
        if baudrate <= 0:
            raise ValueError("baudrate must be a positive integer")
        if timeout <= 0:
            raise ValueError("serial timeout must be positive")

        self.port = port
        self.baudrate = baudrate
        self._closed = False
        self._serial = serial.Serial(
            port=port,
            baudrate=baudrate,
            timeout=timeout,
            **serial_kwargs,
        )
        self._buffer = bytearray()

    @property
    def is_open(self) -> bool:
        """Whether the underlying serial port is open."""
        return not self._closed and self._serial.is_open

    def get(self, timeout: float | None = 0.2) -> str | None:
        """Return the next complete NMEA sentence or UBX frame summary.

        ``timeout`` is the maximum time to wait for a complete message.
        A value of ``None`` waits indefinitely.
        """
        if self._closed:
            return None
        if timeout is not None and timeout < 0:
            raise ValueError("timeout must be non-negative or None")

        deadline = None if timeout is None else time.monotonic() + timeout

        while not self._closed:
            message = self._extract_message()
            if message is not None:
                return message

            if deadline is not None and time.monotonic() >= deadline:
                return None

            try:
                chunk = self._serial.read(1)
            except (serial.SerialException, OSError):
                if self._closed:
                    return None
                raise

            if chunk:
                self._buffer.extend(chunk)
                # Prevent unbounded growth if the input is not valid NMEA/UBX.
                if len(self._buffer) > 4096:
                    del self._buffer[:-2]

        return None

    def _extract_message(self) -> str | None:
        """Extract one complete message from the internal byte buffer."""
        while self._buffer:
            # NMEA sentence: ASCII line beginning with '$' or '!'.
            nmea_start = self._find_nmea_start()
            ubx_start = self._buffer.find(b"\xB5\x62")

            candidates = [
                pos for pos in (nmea_start, ubx_start)
                if pos >= 0
            ]

            if not candidates:
                # Keep a trailing 0xB5 in case the next byte is 0x62.
                keep = 1 if self._buffer[-1:] == b"\xB5" else 0
                if keep:
                    self._buffer[:] = self._buffer[-1:]
                else:
                    self._buffer.clear()
                return None

            start = min(candidates)
            if start:
                del self._buffer[:start]

            if self._buffer.startswith((b"$", b"!")):
                newline = self._buffer.find(b"\n")
                if newline < 0:
                    if len(self._buffer) > 1024:
                        del self._buffer[0]
                        continue
                    return None

                raw = bytes(self._buffer[: newline + 1])
                del self._buffer[: newline + 1]
                return raw.decode("ascii", errors="replace").strip()

            if self._buffer.startswith(b"\xB5\x62"):
                # UBX header: sync(2), class(1), id(1), payload length(2).
                if len(self._buffer) < 6:
                    return None

                payload_length = int.from_bytes(self._buffer[4:6], "little")
                frame_length = 6 + payload_length + 2
                if frame_length > 4096:
                    del self._buffer[0]
                    continue
                if len(self._buffer) < frame_length:
                    return None

                frame = bytes(self._buffer[:frame_length])
                del self._buffer[:frame_length]
                return self._describe_ubx(frame)

        return None

    def _find_nmea_start(self) -> int:
        dollar = self._buffer.find(b"$")
        bang = self._buffer.find(b"!")
        positions = [pos for pos in (dollar, bang) if pos >= 0]
        return min(positions) if positions else -1

    @staticmethod
    def _describe_ubx(frame: bytes) -> str:
        """Create a compact description and report whether its checksum is valid."""
        msg_class = frame[2]
        msg_id = frame[3]
        payload_length = int.from_bytes(frame[4:6], "little")

        # UBX checksum covers class, id, length and payload (not sync/checksum).
        ck_a = 0
        ck_b = 0
        for byte in frame[2:-2]:
            ck_a = (ck_a + byte) & 0xFF
            ck_b = (ck_b + ck_a) & 0xFF

        checksum_ok = frame[-2] == ck_a and frame[-1] == ck_b

        class_name = _UBX_CLASS_NAMES.get(msg_class, f"CLASS_{msg_class:02X}")
        message_name = _UBX_MESSAGE_NAMES.get(
            (msg_class, msg_id),
            f"MSG_{msg_id:02X}",
        )
        status = "checksum OK" if checksum_ok else "BAD CHECKSUM"

        return (
            f"UBX {class_name}-{message_name} "
            f"(class=0x{msg_class:02X}, id=0x{msg_id:02X}, "
            f"payload={payload_length} bytes, {status})"
        )

    def close(self) -> None:
        """Close the serial port. Safe to call more than once."""
        if self._closed:
            return
        self._closed = True
        try:
            if self._serial.is_open:
                self._serial.close()
        except (serial.SerialException, OSError):
            # The port may already have been closed by the operating system.
            pass

    def __enter__(self) -> "UBXDecoder":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()
