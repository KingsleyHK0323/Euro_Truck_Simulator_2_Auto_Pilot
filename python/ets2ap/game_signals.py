"""Observe nearby red lights in the optional ETS2LA simulator signal feed.

The public mapping has no producer identity, sequence, or timestamp. Only
changes to the same light can establish a possible red warning. It expires
against the local clock. Lane assignment and the active game process are
unverified. A restart entirely between observations can be indistinguishable
from another update.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_traffic_reader
Edited by: OpenAI-Codex_game_signal
Edited by: OpenAI-Codex
"""

from __future__ import annotations

import math
import struct
from threading import Lock
from time import perf_counter_ns
from typing import Literal, NamedTuple

from .game_traffic import _ReadOnlyMapping, _center_ahead, _valid_pose
from .perception_protocol import MAX_FRAME_AGE_NS
from .telemetry import WorldPlacement


_MAPPING_NAME = r"Local\ETS2LASemaphore"
# ETS2LA/plugin 31f1cf1 src/core.hpp, with the state meanings from C# v2026.11.5309.
_RECORD = struct.Struct("<3f2h4fifii")
_MAPPING_BYTES = 40 * _RECORD.size
_TRAFFIC_LIGHT = 1
_RED = 2
_KNOWN_STATES = {0, 1, _RED, 4, 8, 32}

_Position = tuple[float, float, float]


class _Light(NamedTuple):
    identity: tuple[int, float, float, float, float]
    state: int
    remaining: float
    copies: int = 1


def _lights(data: bytes) -> dict[_Position, _Light] | None:
    if len(data) != _MAPPING_BYTES:
        return None
    lights: dict[_Position, _Light | None] = {}
    for record in _RECORD.iter_unpack(data):
        x, y, z, sector_x, sector_z, qw, qx, qy, qz, kind, remaining, state, light_id = record
        if kind != _TRAFFIC_LIGHT:
            continue
        if not all(map(math.isfinite, (x, y, z))):
            # A record with no usable position could conflict with any other lamp.
            return None
        position = (x + sector_x * 512, y, z + sector_z * 512)
        rotation = (qw, qx, qy, qz)
        if (not math.isfinite(remaining) or remaining < 0 or
                not math.isclose(sum(q * q for q in rotation), 1.0, rel_tol=0.01)):
            lights[position] = None
            continue
        # The producer's w,x,y,z rotation and its exact negation describe the same pose.
        rotation = max(rotation, (-qw, -qx, -qy, -qz))
        light = _Light((light_id, *rotation), state, remaining)
        if position not in lights:
            lights[position] = light
            continue
        # The provider gathers two lists. Keep repeated records only if every copy agrees.
        prior = lights[position]
        if prior is not None and prior._replace(copies=1) == light:
            lights[position] = light._replace(copies=prior.copies + 1)
        else:
            lights[position] = None
    return {position: light for position, light in lights.items() if light is not None}


class GameSignalReader(_ReadOnlyMapping):
    """Track each light's own updates and return True (possible red) or None (unknown)."""

    def __init__(self) -> None:
        super().__init__()
        self._lock = Lock()
        self._previous: dict[_Position, _Light] = {}
        self._red_change_ns: dict[_Position, int] = {}
        self._last_sample_ns = 0

    def _reset_locked(self) -> None:
        self._previous.clear()
        self._red_change_ns.clear()
        self._last_sample_ns = 0

    def reset(self) -> None:
        """Discard observations when a source or control connection changes."""
        with self._lock:
            self._reset_locked()

    def possible_red_ahead(self, placement: WorldPlacement | None) -> Literal[True] | None:
        with self._lock:
            sample = None
            if _valid_pose(placement):
                try:
                    data = self._copy_mapping(_MAPPING_NAME, _MAPPING_BYTES)
                    if data is not None:
                        sample = _lights(data)
                except OSError:
                    pass
            if sample is None:
                self._reset_locked()
                return None

            now = perf_counter_ns()
            recent = {}
            if 0 < now - self._last_sample_ns <= MAX_FRAME_AGE_NS:
                for position, light in sample.items():
                    previous = self._previous.get(position)
                    if (light.state != _RED or previous is None or previous.identity != light.identity or
                            previous.copies != light.copies or previous.state not in _KNOWN_STATES):
                        continue
                    if previous.state != _RED or light.remaining < previous.remaining:
                        recent[position] = now
                    elif light.remaining == previous.remaining:
                        last_change = self._red_change_ns.get(position)
                        if last_change is not None and now - last_change <= MAX_FRAME_AGE_NS:
                            recent[position] = last_change
            self._last_sample_ns = now
            self._previous = sample
            self._red_change_ns = recent

            # Roadside and suspended lamps may sit several metres to either side of the truck.
            if _center_ahead(recent, placement, half_width_m=6.0, min_height_m=-1.0, max_height_m=8.0):
                return True
            return None
