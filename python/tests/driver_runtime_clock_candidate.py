"""Build an insertion-only driver clock candidate in memory for direct checks.

This module does not change or replace the production source file.

Edited by: OpenAI-Codex_Source_Code
"""

from __future__ import annotations

import sys
import hashlib
import types
from pathlib import Path

from ets2ap import driver_runtime


_IMPORTS = """\
import math
import time
from dataclasses import replace
from .driver_control import MAX_TELEMETRY_AGE_S
"""

_INSTANCE_CLOCK = """\
        self._clock_ns = lambda: time.perf_counter_ns()
"""

_HELPERS = """\
    @staticmethod
    def _untrusted_tick(frame: PerceptionFrame | None, reason: str) -> DriverTick:
        manual = bool(frame and frame.manual_input_active)
        flags = SafetyFlags.MANUAL_INPUT_ACTIVE if manual else SafetyFlags(0)
        return DriverTick(DriverCommand(reason="MANUAL_OVERRIDE" if manual else reason),
                          flags, 0.0, None)

    def _clock_at_or_after(self, minimum_ns: int) -> int | None:
        try:
            sample_ns = self._clock_ns()
        except Exception:
            return None
        if type(sample_ns) is not int or not minimum_ns <= sample_ns <= (1 << 64) - 1:
            return None
        return sample_ns

    @staticmethod
    def _timing_failure(telemetry: TelemetrySummary | None, frame: PerceptionFrame | None,
                        caller_ns: int, observed_ns: int) -> str | None:
        if (frame is None or type(frame.timestamp_ns) is not int or
                not 0 < frame.timestamp_ns <= caller_ns <= observed_ns or
                observed_ns - frame.timestamp_ns > MAX_FRAME_AGE_NS):
            return "PERCEPTION_UNAVAILABLE"
        if telemetry is None:
            return "TELEMETRY_STALE"
        sample_ns = telemetry.snapshot_timestamp_ns
        age = telemetry.telemetry_age_s
        try:
            age_valid = (type(age) in (int, float) and math.isfinite(age) and
                         0 <= age <= MAX_TELEMETRY_AGE_S)
        except OverflowError:
            age_valid = False
        if (type(sample_ns) is not int or not 0 < sample_ns <= caller_ns or
                observed_ns - sample_ns > int(MAX_TELEMETRY_AGE_S * 1_000_000_000) or
                not age_valid):
            return "TELEMETRY_STALE"
        return None

"""

_ENTRY_CHECK = """\
        caller_now_ns = now_ns
        entry_now_ns = self._clock_at_or_after(caller_now_ns)
        if entry_now_ns is None:
            return self._untrusted_tick(frame, "PERCEPTION_UNAVAILABLE")
        timing_failure = self._timing_failure(telemetry, frame, caller_now_ns, entry_now_ns)
        if timing_failure is not None:
            return self._untrusted_tick(frame, timing_failure)
        now_ns = entry_now_ns

"""

_POST_INFERENCE_CHECK = """\
        post_now_ns = self._clock_at_or_after(entry_now_ns)
        if post_now_ns is None:
            return self._untrusted_tick(frame, "PERCEPTION_UNAVAILABLE")
        timing_failure = self._timing_failure(telemetry, frame, caller_now_ns, post_now_ns)
        if timing_failure is not None:
            return self._untrusted_tick(frame, timing_failure)
        capture_age = (post_now_ns - frame.timestamp_ns) / 1_000_000_000
        telemetry = replace(telemetry, telemetry_age_s=max(
            telemetry.telemetry_age_s,
            (post_now_ns - telemetry.snapshot_timestamp_ns) / 1_000_000_000))

"""

_INSERTIONS = (
    ("from dataclasses import dataclass\n", _IMPORTS, True),
    ("        self._front_detector_validated = front_detector_validated\n", _INSTANCE_CLOCK, True),
    ("    def evaluate(self, telemetry: TelemetrySummary | None,\n", _HELPERS, False),
    ("        # Frame metadata cannot support positive safety claims once its timestamp\n",
     _ENTRY_CHECK, False),
    ("        flags = SafetyFlags(0)\n", _POST_INFERENCE_CHECK, False),
    ("        return DriverTick(command, flags, lane_confidence, front_clear)\n", """\
        result_now_ns = self._clock_at_or_after(post_now_ns)
        if result_now_ns is None:
            return self._untrusted_tick(frame, "PERCEPTION_UNAVAILABLE")
        timing_failure = self._timing_failure(telemetry, frame, caller_now_ns, result_now_ns)
        if timing_failure is not None:
            return self._untrusted_tick(frame, timing_failure)

""", False),
)


def build_candidate():
    """Compile the current source plus the proposed insertions without writing it."""
    source_path = Path(driver_runtime.__file__)
    source_bytes = source_path.read_bytes()
    if hashlib.sha256(source_bytes).hexdigest().upper() != "A11FF5F1236F1DD8B6A0A93C0A71393642605E81CA0D2ED9D0BF017BB76DE6A5":
        raise RuntimeError("Clock candidate requires the exact pre-fix runtime baseline.")
    source = source_bytes.decode("utf-8").replace("\r\n", "\n")
    for anchor, addition, insert_after in _INSERTIONS:
        if source.count(anchor) != 1:
            raise RuntimeError("candidate anchor is missing or ambiguous: " + anchor)
        position = source.index(anchor) + (len(anchor) if insert_after else 0)
        source = source[:position] + addition + source[position:]
    name = "ets2ap._driver_runtime_clock_candidate"
    module = types.ModuleType(name)
    module.__package__ = "ets2ap"
    sys.modules[name] = module
    exec(compile(source, str(source_path) + " [in-memory candidate]", "exec"), module.__dict__)
    if source_path.read_bytes() != source_bytes:
        raise RuntimeError("production source changed during candidate construction")
    return module
