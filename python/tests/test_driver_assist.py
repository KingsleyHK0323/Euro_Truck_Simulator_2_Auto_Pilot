"""Tests for conservative highway lane guidance and speed control.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
"""

from __future__ import annotations

import unittest
import time
from unittest import mock
from ets2ap import driver_runtime

from ets2ap.control_protocol import SafetyFlags
from ets2ap.driver_control import DriverInputs, compute_driver_command
from ets2ap.driver_runtime import DriverAssistRuntime
from ets2ap.lane_perception import detect_front_clear, detect_lane
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame, decode_frame, encode_frame
from ets2ap.telemetry import TelemetrySummary


class _LocalClockProxy:
    """Keep synthetic monotonic time local to the tested modules."""

    def __init__(self, sample):
        self._sample = sample

    def perf_counter_ns(self):
        return self._sample()

    def __getattr__(self, name):
        return getattr(time, name)


def _frame(*, lane_shift: int = 0, obstacle: bool = False) -> bytes:
    width, height = 160, 90
    pixels = bytearray([48, 48, 48] * width * height)
    for y in range(46, 88):
        progress = (y - 46) / 42
        half_width = round(8 + progress * 35)
        for x in (width // 2 - half_width + lane_shift,
                  width // 2 + half_width + lane_shift):
            if 0 <= x < width:
                for dx in (0, 1):
                    offset = (y * width + x + dx) * 3
                    pixels[offset:offset + 3] = b"\xe0\xe0\xe0"
    if obstacle:
        for y in range(52, 65):
            for x in range(76 + lane_shift, 84 + lane_shift):
                offset = (y * width + x) * 3
                pixels[offset:offset + 3] = b"\xa0\x90\x80"
    return bytes(pixels)


def _dashed_frame(*, dash_rows=(*range(52, 55), *range(64, 69)), mirror=False, parallel=False,
                  extra_mark=False) -> bytes:
    pixels = bytearray([48] * (160 * 90 * 3))
    for y in range(49, 79):
        half = 22 if parallel else round(10 + (y - 49) * 0.95)
        xs = [80 + half + 4]
        if y in dash_rows:
            xs.append(80 - half + 4)
        if extra_mark and y == 60:
            xs.append(xs[0] + 5)
        for x in xs:
            x = 159 - x if mirror else x
            at = (y * 160 + x) * 3
            pixels[at:at + 3] = bytes((240, 240, 240))
    return bytes(pixels)


def _safe_inputs(**changes: object) -> DriverInputs:
    values: dict[str, object] = {
        "speed_mps": 8.0,
        "speed_limit_mps": 18.0,
        "telemetry_age_s": 0.05,
        "paused": False,
        "capture_age_s": 0.03,
        "game_focused": True,
        "input_monitor_healthy": True,
        "manual_input_active": False,
        "ui_authorized": True,
        "lane_confidence": 0.95,
        "lane_offset": 0.0,
        "lane_heading_rad": 0.0,
        "front_clear": True,
    }
    values.update(changes)
    return DriverInputs(**values)  # type: ignore[arg-type]


class LanePerceptionTests(unittest.TestCase):
    def test_dashed_positions_use_both_measured_edges_and_cannot_confirm_clear(self):
        for mirror in (False, True):
            rgb = _dashed_frame(mirror=mirror)
            lane = detect_lane(rgb, width=160, height=90)
            self.assertAlmostEqual(lane.center_x, 75 if mirror else 84)
            self.assertAlmostEqual(lane.heading_rad, 0)
            self.assertGreater(lane.offset * (-1 if mirror else 1), 0)
            self.assertLess(lane.confidence, 0.70)
            self.assertIsNone(lane.far_corridor)
            self.assertIsNone(detect_front_clear(rgb, width=160, height=90, lane=lane,
                                                lane_confidence=lane.confidence))
            self.assertIsNone(detect_front_clear(rgb, width=160, height=90, lane_confidence=1.0))

    def test_dashed_position_rejects_insufficient_or_ambiguous_evidence(self):
        for case in (dict(dash_rows=()), dict(dash_rows=range(57, 63)),
                     dict(dash_rows=(*range(52, 57), *range(58, 63))),
                     dict(dash_rows=range(51, 76, 3)), dict(parallel=True), dict(extra_mark=True)):
            with self.subTest(case=case):
                lane = detect_lane(_dashed_frame(**case), width=160, height=90)
                self.assertIsNone(lane.offset)
                self.assertIsNone(lane.heading_rad)

    # Edited by: OpenAI-Codex_driver_authorization
    def test_far_corridor_checks_supported_lane_interior(self):
        for shift in (-6, 0, 4):
            for patch_offset, expected in ((0, False), (-30, True), (30, True)):
                with self.subTest(shift=shift, patch_offset=patch_offset):
                    pixels = bytearray(_frame(lane_shift=shift))
                    for y in range(52, 56):
                        for x in range(77 + shift + patch_offset, 83 + shift + patch_offset):
                            index = (y * 160 + x) * 3
                            pixels[index:index + 3] = bytes((161, 0, 0))
                    rgb = bytes(pixels)
                    lane = detect_lane(rgb, width=160, height=90)
                    self.assertIs(detect_front_clear(rgb, width=160, height=90, lane=lane,
                                                     lane_confidence=lane.confidence,
                                                     lane_center_x=lane.center_x), expected)

    def test_missing_far_pair_cannot_confirm_clear(self):
        pixels = bytearray(_frame())
        start = 50 * 160 * 3
        pixels[start:start + 160 * 3] = bytes([48]) * (160 * 3)
        rgb = bytes(pixels)
        lane = detect_lane(rgb, width=160, height=90)
        self.assertGreaterEqual(lane.confidence, 0.70)
        self.assertIsNone(detect_front_clear(rgb, width=160, height=90, lane_confidence=lane.confidence))

    def test_parallel_vertical_stripes_do_not_establish_lane_perspective(self):
        row = bytearray([48, 48, 48] * 160)
        for x in (54, 55, 104, 105):
            row[3*x:3*x+3] = bytes((224, 224, 224))
        lane = detect_lane(bytes(row) * 90, width=160, height=90)
        self.assertIsNone(lane.offset)
        self.assertLess(lane.confidence, 0.70)

    def test_obstacle_outside_center_corridor_in_shifted_lane(self):
        clear = _frame(lane_shift=-8)
        pixels = bytearray(clear)
        for y in range(63, 72):
            for x in range(62, 67):
                index = (y * 160 + x) * 3
                pixels[index:index + 3] = bytes((161, 0, 0))
        for frame, expected in ((clear, True), (bytes(pixels), False)):
            lane = detect_lane(frame, width=160, height=90)
            self.assertIs(detect_front_clear(frame, width=160, height=90,
                                             lane_confidence=lane.confidence,
                                             lane_center_x=lane.center_x), expected)

    def test_tracks_two_converging_lane_markings_and_rightward_offset(self) -> None:
        lane = detect_lane(_frame(lane_shift=8), width=160, height=90)
        self.assertGreaterEqual(lane.confidence, 0.70)
        self.assertGreater(lane.offset, 0.0)

    def test_rejects_frame_without_two_lane_boundaries(self) -> None:
        lane = detect_lane(bytes([48, 48, 48] * 160 * 90), width=160, height=90)
        self.assertLess(lane.confidence, 0.70)
        self.assertIsNone(lane.offset)

    def test_rejects_malformed_rgb_frame(self) -> None:
        with self.assertRaises(ValueError):
            detect_lane(b"short", width=160, height=90)

    def test_front_clear_gate_rejects_a_high_contrast_object_in_lane(self) -> None:
        estimate = detect_lane(_frame(obstacle=True), width=160, height=90)
        self.assertFalse(detect_front_clear(_frame(obstacle=True), width=160, height=90,
                                            lane_confidence=estimate.confidence))

    def test_front_clear_gate_accepts_uniform_visible_road_only(self) -> None:
        estimate = detect_lane(_frame(), width=160, height=90)
        self.assertTrue(detect_front_clear(_frame(), width=160, height=90,
                                           lane_confidence=estimate.confidence))

    def test_front_clear_rejects_obstacle_with_same_luma_as_road(self) -> None:
        pixels = bytearray(_frame())
        # Both the gray road and this red patch have integer luma 48.
        for y in range(57, 66):
            for x in range(76, 84):
                index = (y * 160 + x) * 3
                pixels[index:index + 3] = bytes((161, 0, 0))
        frame = bytes(pixels)
        lane = detect_lane(frame, width=160, height=90)
        self.assertGreaterEqual(lane.confidence, 0.70)
        self.assertIs(detect_front_clear(frame, width=160, height=90,
                                         lane_confidence=lane.confidence), False)

    def test_perception_frame_round_trip_preserves_monitor_flags(self) -> None:
        pixels = _frame()
        encoded = encode_frame(1, 1_000_000_000, pixels,
                               flags=FrameFlags.GAME_FOCUSED | FrameFlags.INPUT_MONITOR_HEALTHY |
                               FrameFlags.FRAME_VALID)
        frame = decode_frame(encoded, now_ns=1_050_000_000)
        self.assertEqual(frame.sequence, 1)
        self.assertEqual(frame.rgb, pixels)
        self.assertTrue(frame.game_focused)
        self.assertTrue(frame.input_monitor_healthy)
        self.assertFalse(frame.manual_input_active)
        self.assertTrue(frame.frame_valid)

    def test_perception_frame_rejects_stale_or_replayed_input(self) -> None:
        encoded = encode_frame(2, 1_000_000_000, _frame(), flags=FrameFlags(0))
        with self.assertRaises(ValueError):
            decode_frame(encoded, now_ns=1_200_000_001)
        with self.assertRaises(ValueError):
            decode_frame(encoded, now_ns=1_050_000_000, previous_sequence=2)

    def test_perception_header_uses_aligned_seqlock_fields_and_rejects_reserved_bytes(self) -> None:
        encoded = encode_frame(2, 1_000_000_000, _frame(), flags=FrameFlags(0))
        self.assertEqual(len(encoded), 64 + 160 * 90 * 3)
        self.assertEqual(int.from_bytes(encoded[16:24], "little"), 2)
        malformed = bytearray(encoded)
        malformed[44] = 1
        with self.assertRaises(ValueError):
            decode_frame(bytes(malformed), now_ns=1_050_000_000)


class DriverControlTests(unittest.TestCase):
    def test_malformed_input_always_yields_zero_output(self):
        for field, value in (("manual_input_active", None), ("game_focused", "false"),
                             ("input_monitor_healthy", 1), ("ui_authorized", "yes"),
                             ("speed_mps", True), ("speed_limit_mps", 10**500),
                             ("telemetry_age_s", "fresh"), ("capture_age_s", False),
                             ("lane_confidence", 1.01), ("lane_confidence", True),
                             ("lane_offset", "0"), ("lane_heading_rad", 10**500)):
            with self.subTest(field=field):
                cmd = compute_driver_command(_safe_inputs(**{field: value}))
                self.assertEqual((cmd.engage, cmd.steering, cmd.throttle, cmd.brake),
                                 (False, 0.0, 0.0, 0.0))
        for target in (True, "16", 10**500):
            self.assertEqual(compute_driver_command(_safe_inputs(), target).reason, "INVALID_CONFIG")

    def test_commands_are_neutral_until_all_safety_inputs_are_valid(self) -> None:
        for changed in (
            {"telemetry_age_s": 0.30},
            {"paused": True},
            {"capture_age_s": 0.20},
            {"game_focused": False},
            {"input_monitor_healthy": False},
            {"manual_input_active": True},
            {"ui_authorized": False},
            {"lane_confidence": 0.69},
            {"front_clear": None},
            {"front_clear": False},
            {"speed_limit_mps": None},
        ):
            with self.subTest(changed=changed):
                command = compute_driver_command(_safe_inputs(**changed))
                self.assertFalse(command.engage)
                self.assertEqual((command.steering, command.throttle, command.brake), (0, 0, 0))

    def test_steering_points_back_toward_lane_center(self) -> None:
        command = compute_driver_command(_safe_inputs(lane_offset=0.25))
        self.assertTrue(command.engage)
        self.assertLess(command.steering, 0.0)

    def test_steering_follows_near_to_far_direction_in_mirrored_frames(self):
        road = _frame()
        stride = 160 * 3
        for direction in (-1, 1):
            rows = []
            for y in range(90):
                shift = direction * round((64 - y) / 3) * 3
                row = road[y * stride:(y + 1) * stride]
                rows.append(row[-shift:] + row[:-shift] if shift else row)
            lane = detect_lane(b"".join(rows), width=160, height=90)
            command = compute_driver_command(_safe_inputs(lane_offset=lane.offset,
                lane_heading_rad=lane.heading_rad, lane_confidence=lane.confidence))
            self.assertTrue(command.engage)
            # A lane pointing right in the distance requires negative Control.v1 steering.
            self.assertLess(command.steering * direction, 0.0)

    def test_speed_control_respects_speed_limit_and_brake_priority(self) -> None:
        speeding = compute_driver_command(_safe_inputs(speed_mps=21.0, speed_limit_mps=20.0))
        self.assertEqual(speeding.throttle, 0.0)
        self.assertGreater(speeding.brake, 0.0)


class DriverRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        clock_patch = mock.patch.object(
            driver_runtime, "time",
            _LocalClockProxy(lambda: 1_050_000_000), create=True)
        clock_patch.start()
        self.addCleanup(clock_patch.stop)

        original_summary = TelemetrySummary

        def summary_with_snapshot(*args, **kwargs):
            if len(args) < 7:
                kwargs.setdefault("snapshot_timestamp_ns", 1_000_000_000)
            return original_summary(*args, **kwargs)

        fixture_patch = mock.patch(
            f"{__name__}.TelemetrySummary", side_effect=summary_with_snapshot)
        fixture_patch.start()
        self.addCleanup(fixture_patch.stop)

    def test_unvalidated_front_detector_keeps_command_neutral_even_with_clean_frame(self) -> None:
        runtime = DriverAssistRuntime()
        runtime.authorize(True)
        telemetry = TelemetrySummary(speed_mps=8.0, speed_limit_mps=18.0,
                                     navigation_distance_m=1000.0,
                                     telemetry_age_s=0.05, paused=False)
        frame = PerceptionFrame(2, 1_000_000_000,
            FrameFlags.GAME_FOCUSED | FrameFlags.INPUT_MONITOR_HEALTHY | FrameFlags.FRAME_VALID,
            _frame())

        tick = runtime.evaluate(telemetry, frame, 1_050_000_000)

        self.assertIsNone(tick.front_clear)
        self.assertFalse(tick.command.engage)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake), (0, 0, 0))
        self.assertFalse(tick.safety_flags & SafetyFlags.FRONT_CLEAR)

    def test_manual_input_is_forwarded_as_an_independent_native_gate(self) -> None:
        runtime = DriverAssistRuntime()
        runtime.authorize(True)
        frame = PerceptionFrame(2, 1_000_000_000,
            FrameFlags.GAME_FOCUSED | FrameFlags.INPUT_MONITOR_HEALTHY |
            FrameFlags.MANUAL_INPUT_ACTIVE | FrameFlags.FRAME_VALID, _frame())

        tick = runtime.evaluate(TelemetrySummary(speed_mps=8.0, speed_limit_mps=18.0,
                                                  navigation_distance_m=1000.0,
                                                  telemetry_age_s=0.05, paused=False),
                                frame, 1_050_000_000)

        self.assertFalse(tick.command.engage)
        self.assertEqual(tick.command.reason, "MANUAL_OVERRIDE")
        self.assertTrue(tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE)

    def test_dashed_position_keeps_all_outputs_neutral_with_front_check_enabled(self):
        runtime = DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        frame = PerceptionFrame(2, 1_000_000_000,
            FrameFlags.GAME_FOCUSED | FrameFlags.INPUT_MONITOR_HEALTHY | FrameFlags.FRAME_VALID,
            _dashed_frame())
        tick = runtime.evaluate(TelemetrySummary(8.0, 18.0, 1000.0, 0.05, False), frame, 1_050_000_000)
        self.assertIsNone(tick.front_clear)
        self.assertFalse(tick.safety_flags & (SafetyFlags.PERCEPTION_READY | SafetyFlags.FRONT_CLEAR))
        self.assertFalse(tick.command.engage)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake), (0, 0, 0))

    def test_future_capture_timestamp_is_not_treated_as_fresh(self) -> None:
        runtime = DriverAssistRuntime()
        frame = PerceptionFrame(2, 1_100_000_000,
            FrameFlags.GAME_FOCUSED | FrameFlags.INPUT_MONITOR_HEALTHY | FrameFlags.FRAME_VALID,
            _frame())
        tick = runtime.evaluate(TelemetrySummary(speed_mps=8.0, speed_limit_mps=18.0,
                                                  navigation_distance_m=1000.0,
                                                  telemetry_age_s=0.05, paused=False),
                                frame, 1_050_000_000)
        self.assertFalse(tick.safety_flags & SafetyFlags.PERCEPTION_READY)
        self.assertFalse(tick.command.engage)


if __name__ == "__main__":
    unittest.main()
