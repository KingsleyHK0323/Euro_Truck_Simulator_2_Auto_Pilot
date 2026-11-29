"""Synthetic freshness contracts for the observation-only driver runtime.

Edited by: OpenAI-Codex_perception
Edited by: OpenAI-Codex_Source_Code
"""

from __future__ import annotations

import unittest
import time
from dataclasses import replace
from unittest import mock
from ets2ap import driver_runtime

from ets2ap.control_protocol import SafetyFlags
from ets2ap.driver_runtime import DriverAssistRuntime
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame
from ets2ap.telemetry import TelemetrySummary


_NOW_NS = 2_000_000_000
_READY_FLAGS = (SafetyFlags.GAME_FOCUSED | SafetyFlags.INPUT_MONITOR_HEALTHY |
                SafetyFlags.PERCEPTION_READY | SafetyFlags.FRONT_CLEAR)
_FRAME_FLAGS = (FrameFlags.GAME_FOCUSED | FrameFlags.INPUT_MONITOR_HEALTHY |
                FrameFlags.FRAME_VALID)


class _LocalClockProxy:
    """Keep synthetic monotonic time local to the tested modules."""

    def __init__(self, sample):
        self._sample = sample

    def perf_counter_ns(self):
        return self._sample()

    def __getattr__(self, name):
        return getattr(time, name)


def _lane_image() -> bytes:
    width, height = 160, 90
    rgb = bytearray([48, 48, 48] * width * height)
    for y in range(46, 88):
        half_width = round(8 + (y - 46) / 42 * 35)
        for x in (width // 2 - half_width, width // 2 + half_width):
            for dx in (0, 1):
                offset = (y * width + x + dx) * 3
                rgb[offset:offset + 3] = b"\xe0\xe0\xe0"
    return bytes(rgb)


def _frame(timestamp_ns: int | None, *, manual: bool = False,
           image_valid: bool = True) -> PerceptionFrame:
    flags = _FRAME_FLAGS
    if manual:
        flags |= FrameFlags.MANUAL_INPUT_ACTIVE
    if not image_valid:
        flags &= ~FrameFlags.FRAME_VALID
    return PerceptionFrame(2, timestamp_ns, flags, _lane_image())  # type: ignore[arg-type]


def _telemetry() -> TelemetrySummary:
    return TelemetrySummary(speed_mps=8.0, speed_limit_mps=18.0,
                            navigation_distance_m=1000.0,
                            telemetry_age_s=0.05, paused=False)


class DriverRuntimeFreshnessTests(unittest.TestCase):
    def setUp(self) -> None:
        self._clock_ns = _NOW_NS
        clock_patch = mock.patch.object(
            driver_runtime, "time",
            _LocalClockProxy(lambda: self._clock_ns), create=True)
        clock_patch.start()
        self.addCleanup(clock_patch.stop)

        original_telemetry = _telemetry
        fixture_patch = mock.patch(
            f"{__name__}._telemetry",
            side_effect=lambda: replace(
                original_telemetry(),
                snapshot_timestamp_ns=self._clock_ns - 50_000_000))
        fixture_patch.start()
        self.addCleanup(fixture_patch.stop)

    def _assert_neutral_without_fresh_claims(self, timestamp_ns: int | None,
                                             now_ns: int = _NOW_NS) -> None:
        self._clock_ns = now_ns
        runtime = DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        tick = runtime.evaluate(_telemetry(), _frame(timestamp_ns), now_ns)
        self.assertEqual(tick.safety_flags & _READY_FLAGS, SafetyFlags(0),
                         "invalid frame time must not assert fresh safety evidence")
        self.assertFalse(tick.command.engage)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake),
                         (0.0, 0.0, 0.0))
        self.assertIsNone(tick.front_clear)

    def test_expired_frame_does_not_assert_fresh_safety(self) -> None:
        self._assert_neutral_without_fresh_claims(1_849_999_999)

    def test_151ms_frame_does_not_assert_fresh_safety(self) -> None:
        self._assert_neutral_without_fresh_claims(1_849_000_000)

    def test_future_frame_does_not_assert_fresh_safety(self) -> None:
        self._assert_neutral_without_fresh_claims(2_000_000_001)

    def test_zero_timestamp_is_invalid_even_near_boot(self) -> None:
        self._assert_neutral_without_fresh_claims(0, now_ns=100_000_000)

    def test_missing_timestamp_fails_closed(self) -> None:
        self._assert_neutral_without_fresh_claims(None)

    def test_boolean_timestamp_is_not_a_valid_integer_time(self) -> None:
        self._assert_neutral_without_fresh_claims(True, now_ns=100_000_000)

    def test_missing_frame_does_not_assert_fresh_safety(self) -> None:
        runtime = DriverAssistRuntime()
        runtime.authorize(True)
        tick = runtime.evaluate(_telemetry(), None, _NOW_NS)
        self.assertEqual(tick.safety_flags & _READY_FLAGS, SafetyFlags(0))
        self.assertFalse(tick.command.engage)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake),
                         (0.0, 0.0, 0.0))
        self.assertIsNone(tick.front_clear)

    def test_stale_manual_activity_remains_asserted(self) -> None:
        runtime = DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        tick = runtime.evaluate(_telemetry(), _frame(1_849_999_999, manual=True), _NOW_NS)
        self.assertEqual(tick.safety_flags & _READY_FLAGS, SafetyFlags(0))
        self.assertTrue(tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertFalse(tick.command.engage)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake),
                         (0.0, 0.0, 0.0))
        self.assertEqual(tick.command.reason, "MANUAL_OVERRIDE")

    def test_exact_150ms_frame_keeps_current_observations(self) -> None:
        runtime = DriverAssistRuntime()
        runtime.authorize(True)
        tick = runtime.evaluate(_telemetry(), _frame(1_850_000_000), _NOW_NS)
        self.assertTrue(tick.safety_flags & SafetyFlags.GAME_FOCUSED)
        self.assertTrue(tick.safety_flags & SafetyFlags.INPUT_MONITOR_HEALTHY)
        self.assertTrue(tick.safety_flags & SafetyFlags.PERCEPTION_READY)
        self.assertFalse(tick.safety_flags & SafetyFlags.FRONT_CLEAR)
        self.assertIsNone(tick.front_clear)
        self.assertFalse(tick.command.engage)

    def test_future_manual_activity_remains_asserted(self) -> None:
        runtime = DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        tick = runtime.evaluate(_telemetry(), _frame(2_000_000_001, manual=True), _NOW_NS)
        self.assertEqual(tick.safety_flags & _READY_FLAGS, SafetyFlags(0))
        self.assertTrue(tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertFalse(tick.command.engage)
        self.assertEqual(tick.command.reason, "MANUAL_OVERRIDE")

    def test_exact_boundary_keeps_synthetic_validated_candidate_available(self) -> None:
        # This candidate is synthetic and is never sent to a vehicle.
        runtime = DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        tick = runtime.evaluate(_telemetry(), _frame(1_850_000_000), _NOW_NS)
        self.assertTrue(tick.safety_flags & SafetyFlags.PERCEPTION_READY)
        self.assertTrue(tick.safety_flags & SafetyFlags.FRONT_CLEAR)
        self.assertTrue(tick.command.engage)

    def test_fresh_frame_recovers_after_stale_frame(self) -> None:
        runtime = DriverAssistRuntime()
        runtime.authorize(True)
        stale = runtime.evaluate(_telemetry(), _frame(1_849_999_999), _NOW_NS)
        self.assertEqual(stale.safety_flags & _READY_FLAGS, SafetyFlags(0))
        fresh = runtime.evaluate(_telemetry(), _frame(1_999_999_999), _NOW_NS)
        self.assertTrue(fresh.safety_flags & SafetyFlags.GAME_FOCUSED)
        self.assertTrue(fresh.safety_flags & SafetyFlags.INPUT_MONITOR_HEALTHY)
        self.assertTrue(fresh.safety_flags & SafetyFlags.PERCEPTION_READY)
        self.assertFalse(fresh.safety_flags & SafetyFlags.FRONT_CLEAR)
        self.assertIsNone(fresh.front_clear)
        self.assertFalse(fresh.command.engage)

    def test_fresh_invalid_image_keeps_independent_input_observations(self) -> None:
        runtime = DriverAssistRuntime()
        tick = runtime.evaluate(_telemetry(), _frame(1_999_999_999, image_valid=False), _NOW_NS)
        self.assertTrue(tick.safety_flags & SafetyFlags.GAME_FOCUSED)
        self.assertTrue(tick.safety_flags & SafetyFlags.INPUT_MONITOR_HEALTHY)
        self.assertFalse(tick.safety_flags & SafetyFlags.PERCEPTION_READY)
        self.assertFalse(tick.safety_flags & SafetyFlags.FRONT_CLEAR)
        self.assertFalse(tick.command.engage)
