"""Flik binary wire protocol (v1).

Matches docs/PROTOCOL.md and Android's FlikProtocol.kt byte-for-byte.
"""

from __future__ import annotations

import socket
import struct
from dataclasses import dataclass
from enum import IntEnum

MAGIC = b"FLIK"
PROTOCOL_VERSION = 1
DEFAULT_PORT = 27183
MAX_PAYLOAD_LEN = 16 * 1024 * 1024  # 16 MiB safety cap

HEADER_STRUCT = struct.Struct("!4sBBHII")
HEADER_SIZE = HEADER_STRUCT.size  # 16 bytes

FLAG_KEYFRAME = 0x0001

_VIDEO_CONFIG_STRUCT = struct.Struct("!HHHBB")
_VIDEO_FRAME_PREFIX_STRUCT = struct.Struct("!IQ")
_PING_STRUCT = struct.Struct("!Q")
_PONG_STRUCT = struct.Struct("!QQ")


class MsgType(IntEnum):
    HELLO = 0x01
    HELLO_ACK = 0x02
    VIDEO_CONFIG = 0x03
    VIDEO_FRAME = 0x04
    PING = 0x05
    PONG = 0x06
    # Reserved for Milestones 4-7:
    AUDIO_CONFIG = 0x10
    AUDIO_FRAME = 0x11
    INPUT_TOUCH = 0x20
    INPUT_KEY = 0x21
    INPUT_TEXT = 0x22
    PAIR_REQUEST = 0x30
    PAIR_RESPONSE = 0x31
    CONTROL_SETTINGS = 0x40
    ERROR = 0x7F


class ProtocolError(Exception):
    """Raised on malformed framing or unsupported protocol version."""


@dataclass(frozen=True)
class Packet:
    msg_type: int
    flags: int
    payload: bytes
    reserved: int = 0


def pack_packet(
    msg_type: int,
    payload: bytes = b"",
    flags: int = 0,
    reserved: int = 0,
) -> bytes:
    """Serialize a Flik protocol packet (16-byte header + payload)."""
    if len(payload) > MAX_PAYLOAD_LEN:
        raise ProtocolError(f"Payload too large: {len(payload)} bytes")
    header = HEADER_STRUCT.pack(
        MAGIC,
        PROTOCOL_VERSION,
        int(msg_type),
        flags & 0xFFFF,
        len(payload),
        reserved,
    )
    return header + payload


def read_exact(sock: socket.socket, size: int) -> bytes:
    """Read exactly `size` bytes from `sock`, raising EOFError on clean close."""
    chunks = bytearray()
    while len(chunks) < size:
        data = sock.recv(size - len(chunks))
        if not data:
            raise EOFError("Connection closed by peer")
        chunks.extend(data)
    return bytes(chunks)


def read_packet(sock: socket.socket) -> Packet:
    """Read and validate one complete Flik packet from `sock`."""
    header = read_exact(sock, HEADER_SIZE)
    magic, version, msg_type, flags, payload_len, reserved = HEADER_STRUCT.unpack(header)
    if magic != MAGIC:
        raise ProtocolError(f"Invalid magic: {magic!r}")
    if version != PROTOCOL_VERSION:
        raise ProtocolError(f"Unsupported protocol version: {version}")
    if payload_len > MAX_PAYLOAD_LEN:
        raise ProtocolError(f"Payload exceeds limit: {payload_len}")
    payload = read_exact(sock, payload_len) if payload_len else b""
    return Packet(msg_type=msg_type, flags=flags, payload=payload, reserved=reserved)


def decode_hello(payload: bytes) -> str:
    """Decode a HELLO payload into the client's device name."""
    if len(payload) < 2:
        raise ProtocolError("HELLO payload too short")
    (name_len,) = struct.unpack_from("!H", payload, 0)
    if len(payload) < 2 + name_len:
        raise ProtocolError("HELLO payload truncated")
    return payload[2 : 2 + name_len].decode("utf-8", errors="replace")


def encode_hello_ack(server_name: str, status: int = 0) -> bytes:
    """Build a HELLO_ACK packet."""
    name_bytes = server_name.encode("utf-8")[:255]
    payload = struct.pack("!BH", status, len(name_bytes)) + name_bytes
    return pack_packet(MsgType.HELLO_ACK, payload)


def encode_video_config(width: int, height: int, fps: int, codec: int = 1) -> bytes:
    """Build a VIDEO_CONFIG packet (codec=1 -> H.264 Annex-B)."""
    payload = _VIDEO_CONFIG_STRUCT.pack(width, height, fps, codec, 0)
    return pack_packet(MsgType.VIDEO_CONFIG, payload)


def encode_video_frame(
    seq: int,
    pts_us: int,
    annex_b_au: bytes,
    is_keyframe: bool,
) -> bytes:
    """Build a VIDEO_FRAME packet for one complete H.264 Annex-B Access Unit."""
    flags = FLAG_KEYFRAME if is_keyframe else 0
    payload = _VIDEO_FRAME_PREFIX_STRUCT.pack(seq & 0xFFFFFFFF, pts_us) + annex_b_au
    return pack_packet(MsgType.VIDEO_FRAME, payload, flags=flags)


def decode_ping(payload: bytes) -> int:
    """Decode a PING payload into client_ts_us."""
    if len(payload) != _PING_STRUCT.size:
        raise ProtocolError("Invalid PING payload size")
    (client_ts_us,) = _PING_STRUCT.unpack(payload)
    return client_ts_us


def encode_pong(client_ts_us: int, server_ts_us: int) -> bytes:
    """Build a PONG packet echoing client_ts_us and attaching server_ts_us."""
    payload = _PONG_STRUCT.pack(client_ts_us, server_ts_us)
    return pack_packet(MsgType.PONG, payload)


def encode_error(code: int, message: str) -> bytes:
    """Build an ERROR packet."""
    msg_bytes = message.encode("utf-8")[:1024]
    payload = struct.pack("!HH", code, len(msg_bytes)) + msg_bytes
    return pack_packet(MsgType.ERROR, payload)
