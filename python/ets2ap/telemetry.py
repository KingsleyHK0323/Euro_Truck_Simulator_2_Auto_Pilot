"""Read the v1 native telemetry mapping without creating a missing mapping.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
Edited by: OpenAI-Codex
"""

from __future__ import annotations

import ctypes
import math
import struct
import sys
import time
from dataclasses import dataclass

MAPPING_NAME = "Local\\ETS2AP_Telemetry_v1"
MAPPING_SIZE = 4096
PREFIX_SIZE = 240
PLACEMENT_TIMESTAMP_SIZE = PREFIX_SIZE + 8
CONTROL_AXES_TIMESTAMP_SIZE = PLACEMENT_TIMESTAMP_SIZE + 8
FILE_MAP_READ = 0x0004
MAGIC = b"E2AP"


@dataclass(frozen=True)
class WorldPlacement:
    world_x_m: float
    world_y_m: float
    world_z_m: float
    heading_rad: float
    pitch_rad: float
    roll_rad: float


@dataclass(frozen=True)
class ControlResponse:
    observed_ns: int
    steering: float
    throttle: float
    brake: float


@dataclass(frozen=True)
class TelemetrySummary:
    speed_mps: float | None
    speed_limit_mps: float | None
    navigation_distance_m: float | None
    telemetry_age_s: float | None
    paused: bool | None
    navigation_time_s: float | None = None
    snapshot_timestamp_ns: int | None = None
    steering_input: float | None = None
    throttle_input: float | None = None
    brake_input: float | None = None
    world_placement: WorldPlacement | None = None
    moving_backward: bool | None = None
    placement_observed_ns: int | None = None
    control_response: ControlResponse | None = None


def input_ratio(value: float | None, minimum: float) -> float | None:
    return value if type(value) in (int, float) and minimum <= value <= 1.0 else None


def _known_size(minor: int) -> int:
    return (PREFIX_SIZE, PLACEMENT_TIMESTAMP_SIZE, CONTROL_AXES_TIMESTAMP_SIZE)[min(minor, 2)]


def parse_snapshot(data: bytes, now_ns: int) -> TelemetrySummary:
    """Validate the stable known prefix; caller performs the seqlock copy."""
    if len(data) < PREFIX_SIZE or data[:4] != MAGIC:
        raise ValueError("invalid telemetry header")
    major, minor, size, flags = struct.unpack_from("<HHII", data, 4)
    if major != 1 or not PREFIX_SIZE <= size <= MAPPING_SIZE:
        raise ValueError("unsupported telemetry layout")
    if min(size, len(data)) < _known_size(minor):
        raise ValueError("incomplete telemetry extension")
    timestamp = struct.unpack_from("<Q", data, 24)[0]
    if not timestamp or timestamp > now_ns:
        raise ValueError("invalid telemetry timestamp")

    def value(bit: int, offset: int) -> float | None:
        if not flags & (1 << bit):
            return None
        number = struct.unpack_from("<d", data, offset)[0]
        if not math.isfinite(number) or number < 0:
            raise ValueError("invalid telemetry value")
        return number

    def input_axis(bit: int, offset: int, minimum: float) -> tuple[float | None, float | None]:
        if not flags & (1 << bit):
            return None, None
        raw, effective = struct.unpack_from("<dd", data, offset)
        if input_ratio(raw, minimum) is None or input_ratio(effective, minimum) is None:
            return None, None
        return raw, effective

    paused_byte = data[32]
    if flags & 1 and paused_byte not in (0, 1):
        raise ValueError("invalid paused flag")
    navigation_time_s = None
    if flags & (1 << 11):
        candidate = struct.unpack_from("<d", data, 216)[0]
        if math.isfinite(candidate) and candidate >= 0:
            navigation_time_s = candidate

    placement = None
    if flags & (1 << 7):
        components = struct.unpack_from("<6d", data, 112)
        heading, pitch, roll = components[3:]
        if (all(map(math.isfinite, components)) and 0 <= heading < math.tau and
                -math.pi / 2 <= pitch <= math.pi / 2 and -math.pi <= roll <= math.pi):
            placement = WorldPlacement(*components)

    placement_observed_ns = None
    if placement is not None and minor >= 1 and not (flags & 1 and paused_byte):
        observed = struct.unpack_from("<Q", data, PREFIX_SIZE)[0]
        if 0 < observed <= timestamp:
            placement_observed_ns = observed

    # Speed magnitude and direction are one validity group in telemetry.v1.
    direction = data[33]
    speed_mps = value(1, 48) if direction in (0, 1) else None
    steering, effective_steering = input_axis(4, 64, -1.0)
    throttle, effective_throttle = input_axis(5, 80, 0.0)
    brake, effective_brake = input_axis(6, 96, 0.0)
    paused = bool(paused_byte) if flags & 1 else None
    response = None
    if (minor >= 2 and paused is False and effective_steering is not None and
            effective_throttle is not None and effective_brake is not None):
        observed_ns = struct.unpack_from("<Q", data, PLACEMENT_TIMESTAMP_SIZE)[0]
        if 0 < observed_ns <= timestamp:
            response = ControlResponse(observed_ns, effective_steering, effective_throttle, effective_brake)

    return TelemetrySummary(
        speed_mps=speed_mps,
        speed_limit_mps=value(12, 224),
        navigation_distance_m=value(10, 208),
        telemetry_age_s=(now_ns - timestamp) / 1_000_000_000,
        paused=paused,
        navigation_time_s=navigation_time_s,
        snapshot_timestamp_ns=timestamp,
        steering_input=steering,
        throttle_input=throttle,
        brake_input=brake,
        control_response=response,
        world_placement=placement,
        placement_observed_ns=placement_observed_ns,
        moving_backward=bool(direction) if speed_mps is not None else None,
    )


class TelemetryReader:
    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("Windows is required")
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
        self._kernel32.OpenFileMappingW.restype = ctypes.c_void_p
        self._kernel32.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t]
        self._kernel32.MapViewOfFile.restype = ctypes.c_void_p
        self._kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        self._kernel32.CloseHandle.argtypes = [ctypes.c_void_p]

    def read(self) -> TelemetrySummary | None:
        handle = self._kernel32.OpenFileMappingW(FILE_MAP_READ, False, MAPPING_NAME)
        if not handle:
            return None
        try:
            view = self._kernel32.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, MAPPING_SIZE)
            if not view:
                return None
            try:
                deadline = time.perf_counter_ns() + 10_000_000
                while time.perf_counter_ns() < deadline:
                    first = ctypes.c_uint64.from_address(view + 16).value
                    if first & 1:
                        continue
                    data = ctypes.string_at(view, PREFIX_SIZE)
                    major, minor, size = struct.unpack_from("<HHI", data, 4)
                    known = _known_size(minor)
                    if major == 1 and PREFIX_SIZE < known <= size <= MAPPING_SIZE:
                        data += ctypes.string_at(view + PREFIX_SIZE, known - PREFIX_SIZE)
                    second = ctypes.c_uint64.from_address(view + 16).value
                    if first != second or second & 1:
                        continue
                    try:
                        return parse_snapshot(data, time.perf_counter_ns())
                    except ValueError:
                        return None
                return None
            finally:
                self._kernel32.UnmapViewOfFile(view)
        finally:
            self._kernel32.CloseHandle(handle)
