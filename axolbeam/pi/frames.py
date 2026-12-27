"""LWP/1 frames: 1 byte type + 4 byte length (big endian) + content.

Type J = JSON message (UTF-8, at most 64 KB, must be an object),
type B = binary piece (job upload, at most 256 KB).
A frame that breaks these rules raises FrameError; the server then ends only that session.
"""
from __future__ import annotations

import json
import struct

T_JSON = b"J"
T_BIN = b"B"
MAX_JSON = 64 * 1024
MAX_BIN = 256 * 1024
HEADER = struct.Struct(">cI")


class FrameError(Exception):
    pass


def split_lines(text: str) -> list[str]:
    """Job lines exactly as the PC joined them ("\n".join): split only at \n. str.splitlines()
    also splits at \r, U+2028, NEL and \x0b-\x1e, so the Pi would check other lines than the PC."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def encode_json(obj: dict) -> bytes:
    data = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_JSON:
        raise FrameError(f"JSON-Nachricht zu groß ({len(data)} Bytes, höchstens {MAX_JSON})")
    return HEADER.pack(T_JSON, len(data)) + data


def encode_bin(data: bytes) -> bytes:
    if len(data) > MAX_BIN:
        raise FrameError(f"Binärstück zu groß ({len(data)} Bytes, höchstens {MAX_BIN})")
    return HEADER.pack(T_BIN, len(data)) + bytes(data)


def check_header(head: bytes) -> tuple[bytes, int]:
    kind, length = HEADER.unpack(head)
    if kind == T_JSON:
        if length > MAX_JSON:
            raise FrameError(f"JSON-Rahmen zu groß ({length} Bytes)")
    elif kind == T_BIN:
        if length > MAX_BIN:
            raise FrameError(f"Binärrahmen zu groß ({length} Bytes)")
    else:
        raise FrameError(f"Unbekannter Rahmentyp {kind!r}")
    return kind, length


def decode_body(kind: bytes, body: bytes):
    if kind == T_BIN:
        return body
    try:
        obj = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise FrameError(f"Kaputte JSON-Nachricht: {e}") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("type"), str):
        raise FrameError("JSON-Nachricht ohne Typ")
    return obj


async def read_frame(reader):
    """Next frame from an asyncio StreamReader: (kind, dict or bytes)."""
    head = await reader.readexactly(HEADER.size)
    kind, length = check_header(head)
    body = await reader.readexactly(length) if length else b""
    return kind, decode_body(kind, body)
