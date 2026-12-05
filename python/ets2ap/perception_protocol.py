"""Bounded binary frame protocol for the local UI-to-Python perception stream.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_traffic_reader
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntFlag

MAGIC = b"E2PF"
VERSION_MAJOR = 1
VERSION_MINOR = 0
HEADER = struct.Struct("<4sHHIIQQHHII20s")
HEADER_SIZE = HEADER.size
WIDTH = 160
HEIGHT = 90
PIXEL_BYTES = WIDTH * HEIGHT * 3
MAX_PACKET_SIZE = HEADER_SIZE + PIXEL_BYTES
SIGNAL_DETAIL_WIDTH = 768
SIGNAL_DETAIL_HEIGHT = 320
SIGNAL_DETAIL_BYTES = SIGNAL_DETAIL_WIDTH * SIGNAL_DETAIL_HEIGHT * 3
SIGNAL_DETAIL_HEADER = struct.Struct("<4sHHQQHHI")
SIGNAL_DETAIL_OFFSET = MAX_PACKET_SIZE + SIGNAL_DETAIL_HEADER.size
EXTENDED_PACKET_SIZE = SIGNAL_DETAIL_OFFSET + SIGNAL_DETAIL_BYTES
MAX_FRAME_AGE_NS = 150_000_000
# Comparison window for a camera frame and telemetry snapshot on the same boot clock.
MAX_FRAME_TELEMETRY_SKEW_NS = 50_000_000
PIXEL_FORMAT_RGB24 = 1
_KNOWN_FLAGS = 0xF


def placement_pairing_deadline(frame_ns: int, snapshot_ns: int | None,
                              placement_ns: int | None) -> int | None:
    """Last local read time within 50 ms of the frame, publication and SDK pose callback."""
    if (type(frame_ns) is not int or type(snapshot_ns) is not int or type(placement_ns) is not int or
            not 0 < frame_ns < (1 << 64) or not 0 < placement_ns <= snapshot_ns < (1 << 64)):
        return None
    deadline = min(frame_ns, placement_ns) + MAX_FRAME_TELEMETRY_SKEW_NS
    return deadline if max(frame_ns, snapshot_ns) <= deadline else None


class FrameFlags(IntFlag):
    GAME_FOCUSED = 1 << 0
    INPUT_MONITOR_HEALTHY = 1 << 1
    MANUAL_INPUT_ACTIVE = 1 << 2
    FRAME_VALID = 1 << 3


_SIGNAL_DETAIL_FLAGS = int(FrameFlags.GAME_FOCUSED | FrameFlags.FRAME_VALID)


@dataclass(frozen=True)
class PerceptionFrame:
    sequence: int
    timestamp_ns: int
    flags: FrameFlags
    rgb: bytes
    signal_detail: bytes | None = None

    @property
    def game_focused(self) -> bool:
        return bool(self.flags & FrameFlags.GAME_FOCUSED)

    @property
    def input_monitor_healthy(self) -> bool:
        return bool(self.flags & FrameFlags.INPUT_MONITOR_HEALTHY)

    @property
    def manual_input_active(self) -> bool:
        return bool(self.flags & FrameFlags.MANUAL_INPUT_ACTIVE)

    @property
    def frame_valid(self) -> bool:
        return bool(self.flags & FrameFlags.FRAME_VALID)


def encode_frame(sequence: int, timestamp_ns: int, rgb: bytes,
                 *, flags: FrameFlags) -> bytes:
    if type(sequence) is not int or not 1 <= sequence < (1 << 64) - 1:
        raise ValueError("sequence is outside the perception v1 range")
    if type(timestamp_ns) is not int or not 1 <= timestamp_ns < (1 << 64):
        raise ValueError("timestamp_ns is outside the uint64 range")
    if type(flags) is not FrameFlags or int(flags) & ~_KNOWN_FLAGS:
        raise ValueError("unsupported perception frame flags")
    if not isinstance(rgb, bytes) or len(rgb) != PIXEL_BYTES:
        raise ValueError("perception frame must be tightly packed RGB24 at 160x90")
    return HEADER.pack(MAGIC, VERSION_MAJOR, VERSION_MINOR, HEADER_SIZE,
                       int(flags), sequence, timestamp_ns, WIDTH, HEIGHT,
                       PIXEL_FORMAT_RGB24, len(rgb), bytes(20)) + rgb


def signal_detail_header_matches(header: bytes, sequence: int, timestamp_ns: int, flags: int) -> bool:
    return (flags & _SIGNAL_DETAIL_FLAGS == _SIGNAL_DETAIL_FLAGS and not flags & ~_KNOWN_FLAGS
            and len(header) == SIGNAL_DETAIL_HEADER.size and sequence > 0 and sequence % 2 == 0
            and SIGNAL_DETAIL_HEADER.unpack(header) == (
                b"E2SD", 1, 0, sequence, timestamp_ns, SIGNAL_DETAIL_WIDTH, SIGNAL_DETAIL_HEIGHT, SIGNAL_DETAIL_BYTES))


def decode_frame(packet: bytes, *, now_ns: int, previous_sequence: int = 0,
                 max_age_ns: int = MAX_FRAME_AGE_NS) -> PerceptionFrame:
    if not isinstance(packet, bytes) or len(packet) < MAX_PACKET_SIZE:
        raise ValueError("perception packet size is invalid")
    if type(now_ns) is not int or now_ns < 1:
        raise ValueError("now_ns must be a positive integer")
    if type(previous_sequence) is not int or previous_sequence < 0:
        raise ValueError("previous_sequence must be a nonnegative integer")
    if type(max_age_ns) is not int or max_age_ns < 1:
        raise ValueError("max_age_ns must be positive")
    (magic, major, minor, header_size, raw_flags, sequence, timestamp_ns,
     width, height, pixel_format, payload_size, reserved) = HEADER.unpack_from(packet)
    if magic != MAGIC or major != VERSION_MAJOR or minor != VERSION_MINOR:
        raise ValueError("perception protocol version mismatch")
    if (header_size != HEADER_SIZE or width != WIDTH or height != HEIGHT or
            pixel_format != PIXEL_FORMAT_RGB24 or payload_size != PIXEL_BYTES or
            reserved != bytes(20)):
        raise ValueError("perception frame layout is invalid")
    if raw_flags & ~_KNOWN_FLAGS:
        raise ValueError("perception frame contains unsupported flags")
    if sequence <= previous_sequence or sequence >= (1 << 64) - 1:
        raise ValueError("perception sequence did not strictly increase")
    if timestamp_ns < 1 or timestamp_ns > now_ns or now_ns - timestamp_ns > max_age_ns:
        raise ValueError("perception frame timestamp is invalid or stale")
    detail = None
    if (len(packet) == EXTENDED_PACKET_SIZE and
            signal_detail_header_matches(packet[MAX_PACKET_SIZE:SIGNAL_DETAIL_OFFSET], sequence, timestamp_ns, raw_flags)):
        detail = packet[SIGNAL_DETAIL_OFFSET:]
    return PerceptionFrame(sequence, timestamp_ns, FrameFlags(raw_flags), packet[HEADER_SIZE:MAX_PACKET_SIZE], detail)
