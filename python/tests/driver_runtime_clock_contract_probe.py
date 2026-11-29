"""Direct-call clock contract probes; intentionally excluded from test discovery.

These probes document unresolved behavior and must be invoked explicitly.
They use synthetic observations and never connect to a control client.

Edited by: OpenAI-Codex_Source_Code
"""

from __future__ import annotations

from unittest import mock

from ets2ap import driver_runtime
from ets2ap.control_protocol import SafetyFlags
from ets2ap.driver_control import DriverCommand
from ets2ap.driver_runtime import DriverAssistRuntime
from ets2ap.lane_perception import LaneEstimate
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame, PIXEL_BYTES
from ets2ap.telemetry import TelemetrySummary


BASE = 1_000_000_000
MS = 1_000_000
POSITIVE = (SafetyFlags.GAME_FOCUSED | SafetyFlags.INPUT_MONITOR_HEALTHY |
            SafetyFlags.PERCEPTION_READY | SafetyFlags.FRONT_CLEAR)


def _frame(timestamp: int, *, manual: bool = False) -> PerceptionFrame:
    flags = FrameFlags.GAME_FOCUSED | FrameFlags.INPUT_MONITOR_HEALTHY | FrameFlags.FRAME_VALID
    if manual:
        flags |= FrameFlags.MANUAL_INPUT_ACTIVE
    return PerceptionFrame(2, timestamp, flags, bytes(PIXEL_BYTES))


def _telemetry(timestamp: int, age: float) -> TelemetrySummary:
    return TelemetrySummary(10.0, 20.0, 1000.0, age, False,
                            snapshot_timestamp_ns=timestamp)


def _evaluate(frame, telemetry, caller_now, clock, *, detector_delay=0):
    observed_inputs = []

    def lane(*args, **kwargs):
        clock[0] += detector_delay
        return LaneEstimate(0.0, 0.0, 0.9)

    def command(inputs):
        observed_inputs.append(inputs)
        return DriverCommand()

    with mock.patch.object(driver_runtime, "detect_lane", side_effect=lane), \
         mock.patch.object(driver_runtime, "compute_driver_command", side_effect=command), \
         mock.patch("time.perf_counter_ns", side_effect=lambda: clock[0]):
        tick = DriverAssistRuntime().evaluate(telemetry, frame, caller_now)
    return tick, observed_inputs


def _assert_no_positive_frame_claims(tick, *, manual=False):
    assert tick.safety_flags & POSITIVE == SafetyFlags(0), tick.safety_flags
    assert not tick.command.engage
    assert (tick.command.steering, tick.command.throttle, tick.command.brake) == (0.0, 0.0, 0.0)
    if manual:
        assert tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE


def pre_entry_frame_delay():
    clock = [BASE + 151 * MS]
    tick, _ = _evaluate(_frame(BASE, manual=True), _telemetry(BASE, 0.1),
                        BASE + 100 * MS, clock)
    _assert_no_positive_frame_claims(tick, manual=True)


def slow_inference_frame_expiry():
    clock = [BASE + 100 * MS]
    tick, _ = _evaluate(_frame(BASE, manual=True), _telemetry(BASE, 0.1),
                        BASE + 100 * MS, clock, detector_delay=51 * MS)
    _assert_no_positive_frame_claims(tick, manual=True)


def pre_entry_telemetry_delay():
    clock = [BASE + 251 * MS]
    tick, observed = _evaluate(_frame(BASE + 200 * MS), _telemetry(BASE, 0.2),
                               BASE + 200 * MS, clock)
    if observed:
        assert observed[0].telemetry_age_s is None or observed[0].telemetry_age_s > 0.25
    else:
        assert not tick.command.engage


def slow_inference_telemetry_expiry():
    clock = [BASE + 200 * MS]
    tick, observed = _evaluate(_frame(BASE + 200 * MS), _telemetry(BASE, 0.2),
                               BASE + 200 * MS, clock, detector_delay=51 * MS)
    if observed:
        assert observed[0].telemetry_age_s is None or observed[0].telemetry_age_s > 0.25
    else:
        assert not tick.command.engage


def exact_frame_and_telemetry_boundaries():
    clock = [BASE + 250 * MS]
    tick, observed = _evaluate(_frame(BASE + 100 * MS), _telemetry(BASE, 0.25),
                               BASE + 250 * MS, clock)
    assert tick.safety_flags & SafetyFlags.GAME_FOCUSED
    assert tick.safety_flags & SafetyFlags.INPUT_MONITOR_HEALTHY
    assert tick.safety_flags & SafetyFlags.PERCEPTION_READY
    assert observed and observed[0].telemetry_age_s == 0.25


def clock_rollback_is_untrusted():
    clock = [BASE + 99 * MS]
    tick, _ = _evaluate(_frame(BASE, manual=True), _telemetry(BASE, 0.1),
                        BASE + 100 * MS, clock)
    _assert_no_positive_frame_claims(tick, manual=True)


def _post_compute_expiry(frame_timestamp: int, start_ns: int, *, manual: bool):
    clock = [start_ns]
    original_compute = driver_runtime.compute_driver_command

    def slow_compute(inputs):
        clock[0] += 2 * MS
        return original_compute(inputs)

    with mock.patch.object(driver_runtime, "detect_lane",
                           return_value=LaneEstimate(0.0, 0.0, 0.9)), \
         mock.patch.object(driver_runtime, "detect_front_clear", return_value=True), \
         mock.patch.object(driver_runtime, "compute_driver_command", side_effect=slow_compute), \
         mock.patch("time.perf_counter_ns", side_effect=lambda: clock[0]):
        runtime = DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        telemetry = _telemetry(BASE, (start_ns - BASE) / 1_000_000_000)
        tick = runtime.evaluate(telemetry, _frame(frame_timestamp, manual=manual), start_ns)
    assert clock[0] == start_ns + 2 * MS
    _assert_no_positive_frame_claims(tick, manual=manual)


def post_compute_frame_expiry():
    _post_compute_expiry(BASE, BASE + 149 * MS, manual=False)


def post_compute_frame_expiry_with_manual():
    _post_compute_expiry(BASE, BASE + 149 * MS, manual=True)


def post_compute_telemetry_expiry():
    _post_compute_expiry(BASE + 200 * MS, BASE + 249 * MS, manual=False)


def post_compute_telemetry_expiry_with_manual():
    _post_compute_expiry(BASE + 200 * MS, BASE + 249 * MS, manual=True)
