"""Exercise camera and game observations through the driver and status entry points.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
"""

from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

from ets2ap import ui_server
from ets2ap.control_protocol import SafetyFlags
from ets2ap.driver_runtime import DriverAssistRuntime
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame
from ets2ap.telemetry import TelemetrySummary, WorldPlacement
from test_driver_assist import _frame


BASE = 1_000_000_000
MS = 1_000_000
POSE = WorldPlacement(100, 12, -50, 0.0, 0.0, 0.0)
FLAGS = FrameFlags.GAME_FOCUSED | FrameFlags.FRAME_VALID | FrameFlags.INPUT_MONITOR_HEALTHY


class RoadEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.clock = BASE
        self.traffic = Mock()
        self.traffic.possible_vehicle_ahead.return_value = None
        self.telemetry = TelemetrySummary(8.0, 18.0, 300.0, 0.0, False, snapshot_timestamp_ns=BASE,
                                          world_placement=POSE, moving_backward=False)
        self.frame = PerceptionFrame(2, BASE, FLAGS, _frame())

    def runtime(self, validated):
        runtime = DriverAssistRuntime(front_detector_validated=validated, traffic_reader=self.traffic)
        runtime._clock_ns = lambda: self.clock
        runtime.authorize(True)
        return runtime

    def test_camera_and_game_evidence_do_not_cancel_warnings(self):
        scenes = ((self.frame.rgb, True), (_frame(obstacle=True), False), (bytes(len(self.frame.rgb)), None))
        for validated in (False, True):
            for pixels, image in scenes:
                for warning in (None, True):
                    with self.subTest(validated=validated, image=image, warning=warning):
                        self.traffic.possible_vehicle_ahead.return_value = warning
                        tick = self.runtime(validated).evaluate(self.telemetry, replace(self.frame, rgb=pixels), BASE)
                        clear = image
                        if clear is True and (not validated or warning):
                            clear = None
                        self.assertIs(tick.front_clear, clear)
                        self.assertEqual(tick.game_traffic_caution, warning is True)
                        self.assertEqual(bool(tick.safety_flags & SafetyFlags.FRONT_CLEAR), clear is True)
                        self.assertEqual(tick.command.engage, clear is True)
                        if clear is not True:
                            self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake), (0, 0, 0))

    def test_warning_cannot_be_withdrawn_by_reusing_either_original_observation(self):
        runtime = self.runtime(True)
        self.traffic.possible_vehicle_ahead.return_value = True
        self.assertTrue(runtime.evaluate(self.telemetry, self.frame, BASE).game_traffic_caution)
        self.traffic.possible_vehicle_ahead.return_value = None
        self.clock += MS
        newer_frame = replace(self.frame, timestamp_ns=self.clock, sequence=4)
        newer_telemetry = replace(self.telemetry, snapshot_timestamp_ns=self.clock)
        for summary, frame in ((self.telemetry, newer_frame), (newer_telemetry, self.frame)):
            tick = runtime.evaluate(summary, frame, self.clock)
            self.assertTrue(tick.game_traffic_caution)
            self.assertIsNone(tick.front_clear)
            self.assertFalse(tick.command.engage)
        tick = runtime.evaluate(newer_telemetry, newer_frame, self.clock)
        self.assertFalse(tick.game_traffic_caution)
        self.assertIs(tick.front_clear, True)

    def test_unpaired_pose_is_not_used_to_locate_traffic(self):
        self.traffic.possible_vehicle_ahead.return_value = True
        for summary, frame in (
            (replace(self.telemetry, world_placement=None), self.frame),
            (replace(self.telemetry, paused=True), self.frame),
            (replace(self.telemetry, moving_backward=None), self.frame),
            (replace(self.telemetry, snapshot_timestamp_ns=BASE - 50 * MS - 1), self.frame),
            (self.telemetry, replace(self.frame, flags=FLAGS & ~FrameFlags.GAME_FOCUSED)),
        ):
            self.assertFalse(self.runtime(False).evaluate(summary, frame, BASE).game_traffic_caution)
        self.traffic.possible_vehicle_ahead.assert_not_called()
        boundary = replace(self.telemetry, snapshot_timestamp_ns=BASE - 50 * MS)
        self.assertTrue(self.runtime(False).evaluate(boundary, self.frame, BASE).game_traffic_caution)

    def test_forward_camera_cannot_authorize_reverse_motion(self):
        backing = replace(self.telemetry, moving_backward=True)
        runtime = self.runtime(True)
        tick = runtime.evaluate(backing, self.frame, BASE)
        self.assertIsNone(tick.front_clear)
        self.assertFalse(tick.command.engage)
        self.traffic.possible_vehicle_ahead.assert_not_called()
        forward_tick = runtime.evaluate(self.telemetry, self.frame, BASE)
        self.assertTrue(forward_tick.command.engage)
        self.assertFalse(ui_server._candidate_ready(forward_tick, backing, self.frame, BASE))

    def test_late_traffic_read_vetoes_reuse_without_attributing_a_vehicle_to_the_frame(self):
        runtime = self.runtime(True)

        def slow_warning(_pose):
            self.clock = BASE + 50 * MS + 1
            return True

        self.traffic.possible_vehicle_ahead.side_effect = slow_warning
        tick = runtime.evaluate(self.telemetry, self.frame, BASE)
        self.assertFalse(tick.game_traffic_caution)
        self.assertIsNone(tick.front_clear)
        self.assertFalse(tick.command.engage)
        self.traffic.possible_vehicle_ahead.side_effect = None
        repeated = runtime.evaluate(self.telemetry, self.frame, self.clock)
        self.assertIsNone(repeated.front_clear)
        self.assertFalse(repeated.game_traffic_caution)

    def test_status_warning_expires_and_legacy_peers_cannot_see_false_clearance(self):
        source = ui_server._StatusPerception({}, self.frame, 0.95, True, True)
        for version in ("1.1", "1.2", "1.3"):
            perception = ui_server.status_payload(self.telemetry, 0, source, version=version, now_ns=BASE)["perception"]
            self.assertIsNone(perception["front_clear"])
            self.assertIs(perception.get("game_traffic_caution"), True if version == "1.3" else None)
        for summary, now in ((self.telemetry, BASE + 150 * MS + 1),
                             (replace(self.telemetry, telemetry_age_s=0.251), BASE),
                             (replace(self.telemetry, moving_backward=True), BASE),
                             (replace(self.telemetry, snapshot_timestamp_ns=BASE - 50 * MS - 1), BASE)):
            payload = ui_server.status_payload(summary, 1, source, version="1.3", now_ns=now)
            self.assertNotIn("game_traffic_caution", payload["perception"])
        tick = self.runtime(True).evaluate(self.telemetry, self.frame, BASE)
        self.assertFalse(ui_server._candidate_ready(replace(tick, game_traffic_caution=True),
                                                    self.telemetry, self.frame, BASE))

    def test_service_combines_the_sources_for_events_and_requested_status(self):
        class EndSession(Exception):
            pass

        for version in ("1.2", "1.3"):
            for blocked in (True, False):
                with self.subTest(version=version, blocked=blocked):
                    pipe = Mock()
                    pipe.verify_client.return_value = True
                    pipe.read_frame.side_effect = [
                        ui_server.message("hello", "u-1", {"supported_versions": [version]}, version=version),
                        ui_server.message("get_status", "u-2", {}, version=version),
                        EndSession(),
                    ]
                    telemetry_reader = Mock()
                    telemetry_reader.read.return_value = self.telemetry
                    frame_reader = Mock()
                    frame_reader.read.return_value = replace(self.frame, rgb=_frame(obstacle=blocked))
                    self.traffic.possible_vehicle_ahead.return_value = True
                    with (patch.object(ui_server, "WinPipe", return_value=pipe),
                          patch.object(ui_server, "TelemetryReader", return_value=telemetry_reader),
                          patch.object(ui_server, "PerceptionReader", return_value=frame_reader),
                          patch.object(ui_server, "GameTrafficReader", return_value=self.traffic),
                          patch.object(ui_server.time, "perf_counter_ns", return_value=BASE),
                          self.assertRaises(EndSession)):
                        ui_server.serve("synthetic-ui")
                    messages = [entry.args[0] for entry in pipe.send.call_args_list]
                    statuses = {item["id"]: item["payload"] for item in messages if item["type"] == "status"}
                    self.assertIn("u-2", statuses)
                    self.assertTrue(any(key.startswith("p-") for key in statuses))
                    for status in statuses.values():
                        self.assertEqual(status["state"], "fault")
                        self.assertIs(status["perception"]["front_clear"], False if blocked else None)
                        self.assertIs(status["perception"].get("game_traffic_caution"), True if version == "1.3" else None)
                    pipe.close.assert_called_once_with()
