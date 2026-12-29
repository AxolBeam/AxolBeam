"""Framing and preview messages shared by WinUSB and the Pi for USB 2ce3:3828."""
from __future__ import annotations

START_CONTROL = bytes.fromhex("ff 55 ff 55 ee 10")
START_VIDEO = bytes.fromhex("bb aa 05 00 00")


class Frames:
    """A transfer has a 12-byte header. The LE length excludes the first 5 bytes.
    Byte 5 identifies the frame. Only complete JPEGs of the same frame are passed on.
    """
    def __init__(self):
        self.data = bytearray()
        self.index = None

    def add(self, packet: bytes) -> bytes | None:
        if (len(packet) <= 12 or not packet.startswith(b"\xaa\xbb\x07")
                or int.from_bytes(packet[3:5], "little") != len(packet) - 5):
            self.data.clear()
            return None
        payload = packet[12:]
        if payload.startswith(b"\xff\xd8"):
            self.index = packet[5]
            self.data.clear()
        elif not self.data or self.index != packet[5]:
            self.data.clear()
            return None
        self.data.extend(payload)
        if len(self.data) > 4 * 1024 * 1024:
            self.data.clear()
        elif self.data.endswith(b"\xff\xd9"):
            jpg = bytes(self.data)
            self.data.clear()
            return jpg
        return None
