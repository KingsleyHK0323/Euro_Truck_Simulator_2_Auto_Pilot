"""Read a possible forward-traffic warning from an existing ETS2LA traffic mapping.

The optional feed has no producer timestamp, PID, sequence or version in its
traffic payload. A matching pair of copies and a recent change in the observed
bytes provide limited evidence of activity. Even a stationary object in a
changing list has no independent observation time. Only True (possible
vehicle) and None (unknown) are returned.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_traffic_reader
Edited by: OpenAI-Codex_traffic_footprint
Edited by: OpenAI-Codex
"""

from __future__ import annotations

import ctypes
import math
import struct
import sys
from collections.abc import Iterable
from threading import Lock
from time import perf_counter_ns
from typing import Literal, NamedTuple

from .perception_protocol import MAX_FRAME_AGE_NS
from .telemetry import FILE_MAP_READ, WorldPlacement


_MAPPING_NAME = r"Local\ETS2LATraffic"
# Public exchange format in ETS2LA/plugin src/core.hpp at 31f1cf1406d03f0d647a10c72887eaab5c2a748e.
_BODY = struct.Struct("<10f")  # world center, quaternion (w,x,y,z), dimensions (w,h,l)
_TRAFFIC = struct.Struct("<ffhhBB")  # speed, acceleration, trailer count, id, two flags
_VEHICLE_BYTES = _BODY.size + _TRAFFIC.size
_RECORD_BYTES = _VEHICLE_BYTES + 3 * _BODY.size
_MAPPING_BYTES = 40 * _RECORD_BYTES
_EMPTY = bytes(_RECORD_BYTES)

# Diagnostic straight strip around the current truck heading, in simulator metres.
_LOOKAHEAD_M = 40.0
_HALF_WIDTH_M = 1.5
_MAX_HEIGHT_DIFFERENCE_M = 3.0
_STRIP_HALF_SIZE = (_HALF_WIDTH_M, _MAX_HEIGHT_DIFFERENCE_M, _LOOKAHEAD_M / 2)
_STRIP_RADIUS = math.hypot(*_STRIP_HALF_SIZE)

_Vector = tuple[float, float, float]
_Quaternion = tuple[float, float, float, float]


class _TrafficBody(NamedTuple):
    center: _Vector
    rotation: _Quaternion
    size: _Vector


def _traffic_bodies(data: bytes) -> list[_TrafficBody] | None:
    if len(data) != _MAPPING_BYTES:
        return None
    bodies = []
    for start in range(0, _MAPPING_BYTES, _RECORD_BYTES):
        if data.startswith(_EMPTY, start):
            continue
        speed, acceleration, trailers, actor_id, multiplayer, is_trailer = _TRAFFIC.unpack_from(
            data, start + _BODY.size)
        if (not math.isfinite(speed) or not math.isfinite(acceleration) or
                not 0 <= trailers <= 3 or actor_id in (-1, 0) or
                multiplayer > 1 or is_trailer > 1):
            return None
        offsets = [start]
        offsets.extend(start + _VEHICLE_BYTES + i * _BODY.size for i in range(trailers))
        for offset in offsets:
            body = _BODY.unpack_from(data, offset)
            if (not all(map(math.isfinite, body)) or min(body[7:]) <= 0 or
                    not math.isclose(sum(q * q for q in body[3:7]), 1.0, rel_tol=0.01)):
                return None
            bodies.append(_TrafficBody(body[:3], body[3:7], body[7:]))
    return bodies


def _valid_pose(pose: WorldPlacement | None) -> bool:
    if not isinstance(pose, WorldPlacement):
        return False
    values = (pose.world_x_m, pose.world_y_m, pose.world_z_m,
              pose.heading_rad, pose.pitch_rad, pose.roll_rad)
    try:
        return (all(type(v) in (float, int) and math.isfinite(v) for v in values) and
                0 <= pose.heading_rad < math.tau and abs(pose.pitch_rad) <= math.pi / 2 and
                abs(pose.roll_rad) <= math.pi)
    except OverflowError:
        return False


def _center_ahead(centers: Iterable[tuple[float, float, float]], pose: WorldPlacement, *,
                  half_width_m: float = _HALF_WIDTH_M,
                  min_height_m: float = -_MAX_HEIGHT_DIFFERENCE_M,
                  max_height_m: float = _MAX_HEIGHT_DIFFERENCE_M) -> bool:
    # +X east, +Z south. Heading turns counterclockwise from north.
    sine = math.sin(pose.heading_rad)
    cosine = math.cos(pose.heading_rad)
    for x, y, z in centers:
        dx, dz = x - pose.world_x_m, z - pose.world_z_m
        forward = -dx * sine - dz * cosine
        lateral = dx * cosine - dz * sine
        if (0 < forward <= _LOOKAHEAD_M and abs(lateral) <= half_width_m and
                min_height_m <= y - pose.world_y_m <= max_height_m):
            return True
    return False


def _dot(a: _Vector, b: _Vector) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: _Vector, b: _Vector) -> _Vector:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _body_axes(rotation: _Quaternion) -> tuple[_Vector, _Vector, _Vector]:
    # The producer rotates local X (width), Y (height) and Z (length) into world space.
    # Divide by the measured squared norm because the mapping carries rounded binary32.
    w, x, y, z = rotation
    k = 2 / (w * w + x * x + y * y + z * z)
    return ((1 - k * (y * y + z * z), k * (x * y + w * z), k * (x * z - w * y)),
            (k * (x * y - w * z), 1 - k * (x * x + z * z), k * (y * z + w * x)),
            (k * (x * z + w * y), k * (y * z - w * x), 1 - k * (x * x + y * y)))


def _overlaps_strip(body: _TrafficBody, strip_center: _Vector, strip_axes: tuple[_Vector, ...]) -> bool:
    # Limit inferred reach for unsupported sizes. The direct center check still applies.
    if max(body.size) > _LOOKAHEAD_M:
        return False
    delta = tuple(a - b for a, b in zip(body.center, strip_center))
    half_size = tuple(v / 2 for v in body.size)
    if math.hypot(*delta) >= _STRIP_RADIUS + math.hypot(*half_size):
        return False

    axes = _body_axes(body.rotation)
    # Separating-axis theorem for two boxes: six face normals and nine cross-edge axes.
    # Nearly parallel edges have no independent axis at the precision of this test.
    def separated(axis: _Vector) -> bool:
        norm = math.hypot(*axis)
        if norm <= 1e-12:
            return False
        strip_radius = sum(half * abs(_dot(axis, direction))
                           for half, direction in zip(_STRIP_HALF_SIZE, strip_axes))
        body_radius = sum(half * abs(_dot(axis, direction))
                           for half, direction in zip(half_size, axes))
        # Only positive overlap contributes a new warning. Round-off at a touch is ignored.
        return abs(_dot(delta, axis)) >= strip_radius + body_radius - 1e-8 * norm

    if any(separated(axis) for axis in (*strip_axes, *axes)):
        return False
    return not any(separated(_cross(a, b)) for a in strip_axes for b in axes)


def _vehicle_ahead(bodies: list[_TrafficBody], pose: WorldPlacement) -> bool:
    if _center_ahead((body.center for body in bodies), pose):
        return True
    sine, cosine = math.sin(pose.heading_rad), math.cos(pose.heading_rad)
    forward = (-sine, 0.0, -cosine)
    strip_axes = ((cosine, 0.0, -sine), (0.0, 1.0, 0.0), forward)
    center = (pose.world_x_m + forward[0] * _STRIP_HALF_SIZE[2],
              pose.world_y_m,
              pose.world_z_m + forward[2] * _STRIP_HALF_SIZE[2])
    return any(_overlaps_strip(body, center, strip_axes) for body in bodies)


class _ReadOnlyMapping:
    """Copy an existing Windows named section twice within one open view."""

    def __init__(self) -> None:
        self._kernel = None

    def _copy_mapping(self, name: str, extent: int) -> bytes | None:
        if sys.platform != "win32":
            return None
        if self._kernel is None:
            api = ctypes.WinDLL("kernel32", use_last_error=True)
            api.OpenFileMappingW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
            api.OpenFileMappingW.restype = ctypes.c_void_p
            api.MapViewOfFile.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                                         ctypes.c_uint32, ctypes.c_size_t]
            api.MapViewOfFile.restype = ctypes.c_void_p
            api.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
            api.CloseHandle.argtypes = [ctypes.c_void_p]
            self._kernel = api
        api = self._kernel
        handle = api.OpenFileMappingW(FILE_MAP_READ, False, name)
        if not handle:
            return None
        try:
            view = api.MapViewOfFile(handle, FILE_MAP_READ, 0, 0, extent)
            if not view:
                return None
            try:
                first = ctypes.string_at(view, extent)
                second = ctypes.string_at(view, extent)
                return first if first == second else None
            finally:
                api.UnmapViewOfFile(view)
        finally:
            api.CloseHandle(handle)


class GameTrafficReader(_ReadOnlyMapping):
    """Compare successive samples of the optional, read-only traffic feed."""

    def __init__(self) -> None:
        super().__init__()
        self._lock = Lock()
        self._previous: bytes | None = None
        self._last_sample_ns = 0
        self._last_change_ns: int | None = None

    def reset(self) -> None:
        """Drop the change history after losing the paired game observation."""
        with self._lock:
            self._previous = None
            self._last_sample_ns = 0
            self._last_change_ns = None

    def _read_stable(self) -> bytes | None:
        return self._copy_mapping(_MAPPING_NAME, _MAPPING_BYTES)

    def possible_vehicle_ahead(self, placement: WorldPlacement | None) -> Literal[True] | None:
        """Report a possible vehicle or trailer overlapping the straight, level warning strip."""
        with self._lock:
            data = None
            if _valid_pose(placement):
                try:
                    data = self._read_stable()
                except OSError:
                    pass
            bodies = _traffic_bodies(data) if data is not None else None
            if bodies is None:
                self._previous = None
                self._last_change_ns = None
                return None

            now = perf_counter_ns()
            if self._previous is None or not 0 < now - self._last_sample_ns <= MAX_FRAME_AGE_NS:
                self._last_change_ns = None
            elif data != self._previous:
                self._last_change_ns = now
            self._previous, self._last_sample_ns = data, now
            if self._last_change_ns is None or now - self._last_change_ns > MAX_FRAME_AGE_NS:
                return None
            return True if _vehicle_ahead(bodies, placement) else None
