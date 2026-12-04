"""Read the UI-owned ETS2 perception shared mapping using a seqlock snapshot.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_traffic_reader
"""

from __future__ import annotations

import ctypes
from dataclasses import replace
import sys
import time

from .perception_protocol import (
    EXTENDED_PACKET_SIZE, MAX_PACKET_SIZE, SIGNAL_DETAIL_BYTES, SIGNAL_DETAIL_HEADER, SIGNAL_DETAIL_OFFSET,
    PerceptionFrame, decode_frame, signal_detail_header_matches,
)

MAPPING_NAME = "Local\\ETS2AP_Perception_v1"
FILE_MAP_READ = 0x0004
MEM_COMMIT = 0x1000
MEM_MAPPED = 0x40000
PAGE_GUARD = 0x100
_READABLE_PROTECTIONS = (0x02, 0x04, 0x08, 0x20, 0x40, 0x80)
SEQUENCE_OFFSET = 16
TIMESTAMP_OFFSET = 24
FLAGS_OFFSET = 12


class _MemoryRegion(ctypes.Structure):
    _fields_ = [
        ("base", ctypes.c_void_p), ("allocation_base", ctypes.c_void_p), ("allocation_protect", ctypes.c_uint32),
        ("partition_id", ctypes.c_uint16), ("size", ctypes.c_size_t), ("state", ctypes.c_uint32),
        ("protect", ctypes.c_uint32), ("type", ctypes.c_uint32),
    ]


class PerceptionReader:
    """Read-only consumer; it never creates a missing shared mapping."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("Windows is required")
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        self._kernel32.OpenFileMappingW.restype = ctypes.c_void_p
        self._kernel32.MapViewOfFile.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t,
        ]
        self._kernel32.MapViewOfFile.restype = ctypes.c_void_p
        self._kernel32.VirtualQuery.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MemoryRegion), ctypes.c_size_t]
        self._kernel32.VirtualQuery.restype = ctypes.c_size_t
        self._kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        self._kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._previous_frame: PerceptionFrame | None = None

    def _readable_view_size(self, view: int) -> int:
        # Stay in the same committed, readable mapped region for both prefix and crop.
        region = _MemoryRegion()
        if (self._kernel32.VirtualQuery(view, ctypes.byref(region), ctypes.sizeof(region)) != ctypes.sizeof(region)
                or region.base != view or region.state != MEM_COMMIT or region.type != MEM_MAPPED
                or region.protect & PAGE_GUARD or (region.protect & 0xFF) not in _READABLE_PROTECTIONS):
            return 0
        return region.size

    def read(self, *, confirm: PerceptionFrame | None = None) -> PerceptionFrame | None:
        """Read a new frame or recheck the exact previous frame during an engage request."""
        handle = self._kernel32.OpenFileMappingW(FILE_MAP_READ, False, MAPPING_NAME)
        if not handle:
            return None
        try:
            view = self._kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, EXTENDED_PACKET_SIZE)
            requested_detail = bool(view)
            if not view:
                view = self._kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, MAX_PACKET_SIZE)
                if not view:
                    return None
            try:
                readable = self._readable_view_size(view)
                if readable < MAX_PACKET_SIZE:
                    return None
                has_detail = requested_detail and readable >= EXTENDED_PACKET_SIZE
                deadline = time.perf_counter_ns() + 10_000_000
                while time.perf_counter_ns() < deadline:
                    first = ctypes.c_uint64.from_address(view + SEQUENCE_OFFSET).value
                    if first == 0 or first & 1:
                        continue
                    previous = self._previous_frame
                    minimum = previous.sequence if previous is not None else 0
                    same_sequence = first == minimum
                    if same_sequence and confirm is not None and confirm == previous:
                        minimum -= 1
                    packet = ctypes.string_at(view, MAX_PACKET_SIZE)
                    detail = None
                    if has_detail and first > minimum:
                        header = ctypes.string_at(view + MAX_PACKET_SIZE, SIGNAL_DETAIL_HEADER.size)
                        timestamp_ns = int.from_bytes(packet[TIMESTAMP_OFFSET:TIMESTAMP_OFFSET + 8], "little")
                        raw_flags = int.from_bytes(packet[FLAGS_OFFSET:SEQUENCE_OFFSET], "little")
                        if signal_detail_header_matches(header, first, timestamp_ns, raw_flags):
                            detail = ctypes.string_at(view + SIGNAL_DETAIL_OFFSET, SIGNAL_DETAIL_BYTES)
                    second = ctypes.c_uint64.from_address(view + SEQUENCE_OFFSET).value
                    if first != second or second & 1:
                        continue
                    try:
                        frame = decode_frame(
                            packet,
                            now_ns=time.perf_counter_ns(),
                            previous_sequence=minimum,
                        )
                    except ValueError:
                        return None
                    if detail is not None:
                        frame = replace(frame, signal_detail=detail)
                    if frame.sequence != second or (same_sequence and frame != previous):
                        return None
                    self._previous_frame = frame
                    return frame
                return None
            finally:
                self._kernel32.UnmapViewOfFile(view)
        finally:
            self._kernel32.CloseHandle(handle)
