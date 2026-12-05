"""Exercise camera and game observations through the driver and status entry points.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_traffic_reader
Edited by: OpenAI-Codex_game_signal
Edited by: OpenAI-Codex_Source_Code
"""

from dataclasses import replace
import ctypes
import struct
import unittest
from unittest.mock import Mock, patch

from ets2ap import game_signals, game_traffic, ui_server
from ets2ap import driver_runtime
from ets2ap.control_protocol import SafetyFlags
from ets2ap.driver_runtime import DriverAssistRuntime
from ets2ap.perception import PerceptionReader
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame, SIGNAL_DETAIL_BYTES, decode_frame, encode_frame
from ets2ap.telemetry import TelemetrySummary, WorldPlacement
from test_driver_assist import _frame
from test_game_signals import _payload as signal_payload, _record as signal_record
from test_signal_perception import detail_red_fixture


BASE = 1_000_000_000
MS = 1_000_000
POSE = WorldPlacement(100, 12, -50, 0.0, 0.0, 0.0)
FLAGS = FrameFlags.GAME_FOCUSED | FrameFlags.FRAME_VALID | FrameFlags.INPUT_MONITOR_HEALTHY


class RoadEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.clock = BASE
        self.traffic = Mock()
        self.traffic.possible_vehicle_ahead.return_value = None
        self.signals = Mock()
        self.signals.possible_red_ahead.return_value = None
        self.telemetry = TelemetrySummary(8.0, 18.0, 300.0, 0.0, False, snapshot_timestamp_ns=BASE,
                                          world_placement=POSE, moving_backward=False, placement_observed_ns=BASE)
        self.frame = PerceptionFrame(2, BASE, FLAGS, _frame())

    def runtime(self, validated):
        runtime = DriverAssistRuntime(front_detector_validated=validated, traffic_reader=self.traffic,
                                      signal_reader=self.signals)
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

    def test_crossing_trailer_warns_with_an_uninformative_camera(self):
        empty = bytes(40 * 174)
        pixels = bytes(len(self.frame.rgb))
        q = 0.5 ** 0.5
        for rotation, crossing in (((q, 0, q, 0), True), ((1, 0, 0, 0), False)):
            with self.subTest(rotation=rotation):
                traffic = bytearray(empty)
                last_vehicle = len(traffic) - 174
                struct.pack_into("<10f", traffic, last_vehicle, 116, 12, -70, 1, 0, 0, 0, 2, 3, 6)
                struct.pack_into("<ffhhBB", traffic, last_vehicle + 40, 0, 0, 1, 1, 0, 0)
                struct.pack_into("<10f", traffic, last_vehicle + 54, 106, 12, -65, *rotation, 2, 3, 12)
                self.traffic = game_traffic.GameTrafficReader()
                runtime = self.runtime(False)
                self.clock = BASE
                with (patch.object(self.traffic, "_read_stable", side_effect=(empty, bytes(traffic))),
                      patch.object(game_traffic, "perf_counter_ns", side_effect=lambda: self.clock)):
                    first = runtime.evaluate(self.telemetry, replace(self.frame, rgb=pixels), self.clock)
                    self.assertFalse(first.game_traffic_caution)
                    self.clock += MS
                    tick = runtime.evaluate(replace(self.telemetry, snapshot_timestamp_ns=self.clock),
                                            replace(self.frame, rgb=pixels, sequence=4, timestamp_ns=self.clock),
                                            self.clock)
                self.assertIs(tick.game_traffic_caution, crossing)
                self.assertIsNone(tick.front_clear)
                self.assertFalse(tick.safety_flags & SafetyFlags.FRONT_CLEAR)
                self.assertFalse(tick.command.engage)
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

    def test_retained_traffic_warning_must_still_pair_with_both_sources(self):
        runtime = self.runtime(True)
        self.traffic.possible_vehicle_ahead.return_value = True
        self.assertTrue(runtime.evaluate(self.telemetry, self.frame, BASE).game_traffic_caution)
        self.traffic.possible_vehicle_ahead.return_value = None
        self.clock = BASE + MS
        # In each case the two sources are within 50 ms of one another.
        for age in (50 * MS, 50 * MS + 1):
            for frame_older in (True, False):
                older, newer = BASE - age, BASE - MS
                frame_ns, telemetry_ns = (older, newer) if frame_older else (newer, older)
                frame = replace(self.frame, sequence=4, timestamp_ns=frame_ns)
                summary = replace(self.telemetry, snapshot_timestamp_ns=telemetry_ns, placement_observed_ns=telemetry_ns)
                with self.subTest(age=age, frame_older=frame_older):
                    self.assert_traffic_replay(runtime, summary, frame, expected=age == 50 * MS)

    def test_retained_traffic_warning_requires_a_usable_scene(self):
        runtime = self.runtime(True)
        self.traffic.possible_vehicle_ahead.return_value = True
        self.assertTrue(runtime.evaluate(self.telemetry, self.frame, BASE).game_traffic_caution)
        self.traffic.possible_vehicle_ahead.reset_mock()
        for label, summary, frame in (
                ("paused", replace(self.telemetry, paused=True), self.frame),
                ("reversing", replace(self.telemetry, moving_backward=True), self.frame),
                ("unknown direction", replace(self.telemetry, moving_backward=None), self.frame),
                ("missing placement", replace(self.telemetry, world_placement=None), self.frame),
                ("unfocused", self.telemetry, replace(self.frame, flags=FLAGS & ~FrameFlags.GAME_FOCUSED)),
                ("invalid frame", self.telemetry, replace(self.frame, flags=FLAGS & ~FrameFlags.FRAME_VALID))):
            with self.subTest(scene=label):
                self.assert_traffic_replay(runtime, summary, frame, expected=False)
        self.traffic.possible_vehicle_ahead.assert_not_called()

    def assert_traffic_replay(self, runtime, summary, frame, *, expected):
        tick = runtime.evaluate(summary, frame, self.clock)
        self.assertIs(tick.game_traffic_caution, expected)
        road = ui_server._StatusPerception({}, frame, tick.lane_confidence, tick.front_clear,
                                           tick.game_traffic_caution, tick.signal_caution)
        perception = ui_server.status_payload(summary, 1, road, version="1.3", now_ns=self.clock)["perception"]
        if expected:
            self.assertIs(perception["game_traffic_caution"], True)
        else:
            self.assertNotIn("game_traffic_caution", perception)
        self.assertIsNone(tick.front_clear)
        self.assertFalse(tick.safety_flags & SafetyFlags.FRONT_CLEAR)
        self.assertFalse(tick.command.engage)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake), (0, 0, 0))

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
        boundary = replace(self.telemetry, snapshot_timestamp_ns=BASE - 50 * MS, placement_observed_ns=BASE - 50 * MS)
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

    def test_game_reads_must_pair_with_the_sdk_placement_callback(self):
        self.traffic.possible_vehicle_ahead.return_value = self.signals.possible_red_ahead.return_value = True
        for pose_ns, expected in ((BASE - 50 * MS, True), (BASE - 50 * MS - 1, False), (None, False),
                                  (BASE + 1, False), (True, False)):
            with self.subTest(pose_ns=pose_ns):
                telemetry = replace(self.telemetry, placement_observed_ns=pose_ns)
                self.signals.reset_mock()
                self.traffic.reset_mock()
                with patch.object(driver_runtime, "detect_red_signal", return_value=True):
                    tick = self.runtime(False).evaluate(telemetry, self.frame, BASE)
                self.assertEqual(tick.signal_caution, "both" if expected else "image")
                self.assertIs(tick.game_traffic_caution, expected)
                self.assertEqual(self.signals.possible_red_ahead.called, expected)
                self.assertEqual(self.traffic.possible_vehicle_ahead.called, expected)
                road = ui_server._StatusPerception({}, self.frame, 0.0, None, True, "both")
                output = ui_server.status_payload(telemetry, 1, road, version="1.3", now_ns=BASE)["perception"]
                self.assertEqual(output["signal_caution"], "both" if expected else "image")
                self.assertIs(output.get("game_traffic_caution"), True if expected else None)
                self.assertFalse(tick.command.engage)

        # All three observations are close when read starts. Only the callback is too old at completion.
        telemetry = replace(self.telemetry, placement_observed_ns=BASE - 50 * MS)

        def delayed(_pose):
            self.clock += 1
            return True

        self.signals.possible_red_ahead.side_effect = delayed
        tick = self.runtime(False).evaluate(telemetry, self.frame, BASE)
        self.assertIsNone(tick.signal_caution)
        self.assertFalse(tick.game_traffic_caution)
        self.assertIsNone(tick.front_clear)

    def test_unpaired_placement_clears_traffic_change_history(self):
        traffic = game_traffic.GameTrafficReader()
        self.traffic = traffic
        runtime = self.runtime(False)
        empty = bytes(40 * 174)
        lead = bytearray(empty)
        struct.pack_into("<10fffhhBB", lead, 0, 100, 12, -70, 1, 0, 0, 0, 2, 3, 6, 0, 0, 0, 1, 0, 0)
        reports = []
        with (patch.object(traffic, "_read_stable", side_effect=(empty, bytes(lead), bytes(lead))),
              patch.object(game_traffic, "perf_counter_ns", side_effect=lambda: self.clock)):
            for has_pose in (True, True, False, True):
                self.clock += MS
                telemetry = replace(self.telemetry, snapshot_timestamp_ns=self.clock,
                                    placement_observed_ns=self.clock if has_pose else None)
                frame = replace(self.frame, timestamp_ns=self.clock)
                reports.append(runtime.evaluate(telemetry, frame, self.clock).game_traffic_caution)
        self.assertEqual(reports, [False, True, False, False])

    def test_late_read_cannot_seed_or_refresh_game_warning_history(self):
        lead = bytearray(40 * 174)
        struct.pack_into("<10fffhhBB", lead, 0, 100, 12, -70, 1, 0, 0, 0, 2, 3, 6, 0, 0, 0, 1, 0, 0)
        # First scenario: a late empty/green baseline. Second: a late positive change.
        for warm_on_time in (False, True):
            with self.subTest(warm_on_time=warm_on_time):
                self.signals = game_signals.GameSignalReader()
                self.traffic = game_traffic.GameTrafficReader()
                runtime = self.runtime(False)
                phases = [(0, False), (51, True), (0, True), (0, True)] if warm_on_time else [
                    (51, False), (0, True), (0, True)]
                readings = []
                for index, (delay_ms, red) in enumerate(phases):
                    stamp = BASE + index * 60 * MS
                    self.clock = stamp
                    packet = signal_payload(signal_record(position=(100, 16, -70), sectors=(0, 0),
                                                          state=2 if red else 8, remaining=5 - index))
                    vehicles = bytearray(lead) if red else bytearray(len(lead))
                    if red:
                        struct.pack_into("<f", vehicles, 40, index)
                    def read_signal(*args):
                        self.clock += delay_ms * MS
                        return packet
                    with (patch.object(self.signals, "_copy_mapping", side_effect=read_signal),
                          patch.object(self.traffic, "_read_stable", return_value=bytes(vehicles)),
                          patch.object(game_signals, "perf_counter_ns", side_effect=lambda: self.clock),
                          patch.object(game_traffic, "perf_counter_ns", side_effect=lambda: self.clock)):
                        tick = runtime.evaluate(replace(self.telemetry, snapshot_timestamp_ns=stamp,
                                                        placement_observed_ns=stamp),
                                                replace(self.frame, timestamp_ns=stamp, sequence=2 * index + 2), stamp)
                    readings.append((tick.signal_caution, tick.game_traffic_caution))
                    self.assertFalse(tick.command.engage)
                self.assertEqual(readings, [(None, False)] * (len(phases) - 1) + [("game", True)])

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

    def test_game_warnings_are_timed_at_each_read_before_camera_inference(self):
        def delay(duration_ms, result):
            def read(*_args, **_kwargs):
                self.clock += duration_ms * MS
                return result
            return read

        cases = ((0, 0, 5, "game", True), (3, 0, 5, "game", True),
                 (3, 1, 5, "game", False), (4, 0, 0, None, False),
                 (1, 1, 103, None, False))
        for signal_ms, traffic_ms, image_ms, signal, vehicle in cases:
            with self.subTest(signal_ms=signal_ms, traffic_ms=traffic_ms, image_ms=image_ms):
                self.clock = BASE + 47 * MS
                telemetry = replace(self.telemetry, snapshot_timestamp_ns=self.clock)
                self.signals.possible_red_ahead.side_effect = delay(signal_ms, True)
                self.traffic.possible_vehicle_ahead.side_effect = delay(traffic_ms, True)
                with patch.object(driver_runtime, "detect_red_signal", side_effect=delay(image_ms, None)):
                    tick = self.runtime(True).evaluate(telemetry, self.frame, self.clock)
                self.assertEqual(tick.signal_caution, signal)
                self.assertIs(tick.game_traffic_caution, vehicle)
                self.assertIsNone(tick.front_clear)
                self.assertFalse(tick.command.engage)
                self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake), (0, 0, 0))

    def test_camera_processing_does_not_extend_the_reported_traffic_read_time(self):
        runtime = self.runtime(True)
        self.traffic.possible_vehicle_ahead.return_value = True

        def slow_image(*_args, **_kwargs):
            self.clock += 5 * MS
            return None

        with patch.object(driver_runtime, "detect_red_signal", side_effect=slow_image):
            first = runtime.evaluate(self.telemetry, self.frame, BASE)
        self.assertTrue(first.game_traffic_caution)
        self.traffic.possible_vehicle_ahead.return_value = None
        stamp = BASE + MS
        next_tick = runtime.evaluate(replace(self.telemetry, snapshot_timestamp_ns=stamp),
                                     replace(self.frame, timestamp_ns=stamp, sequence=4), self.clock)
        self.assertFalse(next_tick.game_traffic_caution)
        self.assertIsNone(next_tick.front_clear)
        self.assertFalse(next_tick.command.engage)

    def test_clock_fault_at_either_game_read_keeps_subsequent_ticks_neutral(self):
        self.signals.possible_red_ahead.return_value = True
        self.traffic.possible_vehicle_ahead.return_value = True
        for readings in ((BASE, None), (BASE, BASE, BASE - 1)):
            with self.subTest(readings=readings):
                runtime = self.runtime(True)
                runtime._clock_ns = iter(readings).__next__
                fault = runtime.evaluate(self.telemetry, self.frame, BASE)
                runtime._clock_ns = lambda: BASE
                retry = runtime.evaluate(self.telemetry, self.frame, BASE)
                for tick in (fault, retry):
                    self.assertIsNone(tick.signal_caution)
                    self.assertFalse(tick.game_traffic_caution)
                    self.assertFalse(tick.command.engage)
                    self.assertIsNone(tick.front_clear)

    def test_idle_v13_session_reports_game_transition_when_camera_processing_crosses_pairing_deadline(self):
        class EndSession(Exception):
            pass

        waits = []

        def read_request(timeout):
            waits.append(timeout)
            if len(waits) == 1:
                return ui_server.message("hello", "u-1", {"supported_versions": ["1.3"]}, version="1.3")
            if len(waits) == 3:
                raise EndSession()
            self.clock += timeout * MS
            return None

        pipe = Mock()
        pipe.verify_client.return_value = True
        pipe.read_frame.side_effect = read_request
        telemetry = Mock()
        telemetry.read.side_effect = lambda: replace(self.telemetry, snapshot_timestamp_ns=self.clock,
                                                     placement_observed_ns=self.clock)
        camera = Mock()
        camera.read.side_effect = lambda: replace(self.frame, timestamp_ns=self.clock - 47 * MS,
                                                  sequence=2 * len(waits))
        signals = game_signals.GameSignalReader()
        samples = [signal_payload(signal_record(position=(100, 16, -70), sectors=(0, 0), state=state))
                   for state in (8, 2)]

        def camera_check(*_args, **_kwargs):
            self.clock += 5 * MS
            return None

        with (patch.object(ui_server, "WinPipe", return_value=pipe),
              patch.object(ui_server, "TelemetryReader", return_value=telemetry),
              patch.object(ui_server, "PerceptionReader", return_value=camera),
              patch.object(ui_server, "GameTrafficReader", return_value=self.traffic),
              patch.object(ui_server, "GameSignalReader", return_value=signals),
              patch.object(signals, "_copy_mapping", side_effect=samples),
              patch.object(game_signals, "perf_counter_ns", side_effect=lambda: self.clock),
              patch.object(ui_server.time, "perf_counter_ns", side_effect=lambda: self.clock),
              patch.object(driver_runtime, "detect_red_signal", side_effect=camera_check),
              self.assertRaises(EndSession)):
            ui_server.serve("synthetic-ui")
        self.assertEqual(waits, [1000, 50, 50])
        statuses = [call.args[0]["payload"] for call in pipe.send.call_args_list if call.args[0]["type"] == "status"]
        self.assertEqual([s["perception"].get("signal_caution") for s in statuses], [None, "game"])
        self.assertTrue(all(s["state"] == "fault" and s["perception"]["front_clear"] is None for s in statuses))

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
                    self.signals.possible_red_ahead.return_value = True
                    with (patch.object(ui_server, "WinPipe", return_value=pipe),
                          patch.object(ui_server, "TelemetryReader", return_value=telemetry_reader),
                          patch.object(ui_server, "PerceptionReader", return_value=frame_reader),
                          patch.object(ui_server, "GameTrafficReader", return_value=self.traffic),
                          patch.object(ui_server, "GameSignalReader", return_value=self.signals),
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
                        self.assertEqual(status["perception"].get("signal_caution"), "game" if version == "1.3" else None)
                    pipe.close.assert_called_once_with()
                    self.signals.reset.assert_called()

    def test_red_light_sources_withhold_clearance_independently(self):
        cases = ((None, None, None), (True, None, "image"), (None, True, "game"), (True, True, "both"))
        for image, game, expected in cases:
            with self.subTest(image=image, game=game):
                self.signals.possible_red_ahead.return_value = game
                with patch.object(driver_runtime, "detect_red_signal", return_value=image):
                    tick = self.runtime(True).evaluate(self.telemetry, self.frame, BASE)
                self.assertEqual(tick.signal_caution, expected)
                self.assertFalse(tick.game_traffic_caution)
                self.assertEqual(tick.command.engage, expected is None)
                if expected:
                    self.assertIsNone(tick.front_clear)
                    self.assertFalse(tick.safety_flags & SafetyFlags.FRONT_CLEAR)
                    self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake), (0, 0, 0))

    def test_game_signal_reaches_status_when_the_camera_misses_and_another_lamp_is_invalid(self):
        self.signals = game_signals.GameSignalReader()
        runtime = self.runtime(False)
        frame = replace(self.frame, rgb=bytes(len(self.frame.rgb)))
        target = dict(position=(100, 15, -70), sectors=(0, 0))
        unrelated = signal_record(position=(107, 15, -70), sectors=(0, 0), remaining=float("nan"))
        phases = (signal_payload(signal_record(**target, state=8)),
                  signal_payload(unrelated, signal_record(**target, state=2, rotation=(-1, 0, 0, 0))),
                  None)
        with (patch.object(self.signals, "_copy_mapping", side_effect=phases),
              patch.object(game_signals, "perf_counter_ns", side_effect=lambda: self.clock)):
            for index, expected in enumerate((None, "game", None)):
                self.clock = BASE + index * MS
                image = replace(frame, sequence=2 + 2 * index, timestamp_ns=self.clock)
                summary = replace(self.telemetry, snapshot_timestamp_ns=self.clock, placement_observed_ns=self.clock)
                tick = runtime.evaluate(summary, image, self.clock)
                source = ui_server._StatusPerception({}, image, tick.lane_confidence, tick.front_clear,
                                                     tick.game_traffic_caution, tick.signal_caution)
                status = ui_server.status_payload(summary, index, source, version="1.3", now_ns=self.clock)
                self.assertEqual(status["perception"].get("signal_caution"), expected)
                self.assertIsNone(status["perception"]["front_clear"])
                self.assertFalse(tick.command.engage)
                self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake), (0, 0, 0))

    def test_detail_crop_warns_with_or_without_game_signal_and_preserves_manual_override(self):
        base = encode_frame(2, BASE, self.frame.rgb, flags=FLAGS)
        header = struct.pack("<4sHHQQHHI", b"E2SD", 1, 0, 2, BASE, 768, 320, SIGNAL_DETAIL_BYTES)
        frame = decode_frame(base + header + detail_red_fixture(), now_ns=BASE)
        for game, source in ((None, "image"), (True, "both")):
            with self.subTest(game=game):
                self.signals.possible_red_ahead.return_value = game
                tick = self.runtime(True).evaluate(self.telemetry, frame, BASE)
                self.assertEqual(tick.signal_caution, source)
                self.assertIsNone(tick.front_clear)
                self.assertFalse(tick.safety_flags & SafetyFlags.FRONT_CLEAR)
                self.assertFalse(tick.command.engage)
        manual = replace(frame, flags=FLAGS | FrameFlags.MANUAL_INPUT_ACTIVE)
        tick = self.runtime(True).evaluate(self.telemetry, manual, BASE)
        self.assertEqual(tick.command.reason, "MANUAL_OVERRIDE")
        self.assertTrue(tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake), (0, 0, 0))
        self.assertEqual(self.runtime(True).evaluate(None, frame, BASE).signal_caution, "image")

    def test_detail_inference_is_bounded_by_frame_validity_focus_and_post_inference_age(self):
        detail = bytes(SIGNAL_DETAIL_BYTES)
        detailed = replace(self.frame, signal_detail=detail)
        with patch.object(driver_runtime, "detect_detail_red", return_value=True) as detector:
            for sample in (self.frame, replace(self.frame, signal_detail=b"short"),
                           replace(detailed, flags=FLAGS & ~FrameFlags.FRAME_VALID),
                           replace(detailed, flags=FLAGS & ~FrameFlags.GAME_FOCUSED),
                           replace(detailed, timestamp_ns=BASE - 150 * MS - 1)):
                self.assertIsNone(self.runtime(False).evaluate(self.telemetry, sample, BASE).signal_caution)
            with patch.object(driver_runtime, "detect_red_signal", return_value=True):
                self.assertEqual(self.runtime(False).evaluate(self.telemetry, detailed, BASE).signal_caution, "image")
            detector.assert_not_called()

        def delayed(_detail):
            self.clock = BASE + 150 * MS + 1
            return True

        for summary in (self.telemetry, None):
            self.clock = BASE
            with patch.object(driver_runtime, "detect_detail_red", side_effect=delayed) as detector:
                tick = self.runtime(True).evaluate(summary, detailed, BASE)
            detector.assert_called_once_with(detail)
            self.assertIsNone(tick.signal_caution)
            self.assertFalse(tick.command.engage)
            self.assertIsNone(tick.front_clear)

    def test_red_light_is_not_misattributed_after_delay_focus_loss_or_replay(self):
        runtime = self.runtime(True)

        def slow_red(_pose):
            self.clock += 50 * MS + 1
            return True

        self.signals.possible_red_ahead.side_effect = slow_red
        tick = runtime.evaluate(self.telemetry, self.frame, BASE)
        self.assertIsNone(tick.signal_caution)
        self.assertIsNone(tick.front_clear)
        self.signals.possible_red_ahead.side_effect = None
        self.assertFalse(runtime.evaluate(self.telemetry, self.frame, self.clock).command.engage)
        advanced = self.clock + MS
        self.clock = advanced
        newer_frame = replace(self.frame, sequence=4, timestamp_ns=advanced)
        newer_summary = replace(self.telemetry, snapshot_timestamp_ns=advanced)
        self.assertFalse(runtime.evaluate(self.telemetry, newer_frame, advanced).command.engage)
        self.assertTrue(runtime.evaluate(newer_summary, newer_frame, advanced).command.engage)
        hidden = replace(newer_frame, flags=FLAGS & ~FrameFlags.GAME_FOCUSED)
        with patch.object(driver_runtime, "detect_red_signal", return_value=True) as detect:
            self.assertIsNone(runtime.evaluate(newer_summary, hidden, advanced).signal_caution)
            detect.assert_not_called()
        self.signals.reset.assert_called()

    def test_camera_signal_is_independent_of_world_placement_or_telemetry(self):
        runtime = self.runtime(True)
        with patch.object(driver_runtime, "detect_red_signal", return_value=True):
            for summary in (None, replace(self.telemetry, world_placement=None),
                            replace(self.telemetry, moving_backward=True), replace(self.telemetry, telemetry_age_s=1)):
                tick = runtime.evaluate(summary, self.frame, BASE)
                self.assertEqual(tick.signal_caution, "image")
                self.assertFalse(tick.command.engage)
        self.signals.possible_red_ahead.assert_not_called()
        def slow_image(*args, **kwargs):
            self.clock += 150 * MS + 1
            return True

        with patch.object(driver_runtime, "detect_red_signal", side_effect=slow_image):
            expired = runtime.evaluate(None, self.frame, BASE)
        self.assertIsNone(expired.signal_caution)

    def test_engage_can_reread_unchanged_pixels_but_rejects_same_sequence_with_changed_contents(self):
        reader = PerceptionReader.__new__(PerceptionReader)
        reader._previous_frame = None
        reader._kernel32 = Mock()
        reader._kernel32.OpenFileMappingW.return_value = 1
        reader._readable_view_size = lambda view: ctypes.sizeof(reader._kernel32.view_buffer)

        def expose(frame):
            packet = encode_frame(frame.sequence, frame.timestamp_ns, frame.rgb, flags=frame.flags)
            reader._kernel32.view_buffer = ctypes.create_string_buffer(packet)
            reader._kernel32.MapViewOfFile.return_value = ctypes.addressof(reader._kernel32.view_buffer)

        expose(self.frame)
        with patch("ets2ap.perception.time.perf_counter_ns", return_value=BASE):
            self.assertEqual(reader.read(), self.frame)
            self.assertIsNone(reader.read())
            self.assertEqual(reader.read(confirm=self.frame), self.frame)
            expose(replace(self.frame, rgb=_frame(obstacle=True)))
            self.assertIsNone(reader.read(confirm=self.frame))
            newer = replace(self.frame, sequence=4, flags=FLAGS & ~FrameFlags.GAME_FOCUSED)
            expose(newer)
            self.assertEqual(reader.read(confirm=self.frame), newer)
            expose(self.frame)
            self.assertIsNone(reader.read(confirm=newer))
        expose(newer)
        with patch("ets2ap.perception.time.perf_counter_ns", return_value=BASE + 150 * MS + 1):
            self.assertIsNone(reader.read(confirm=newer))

    def test_wire_withholds_invalid_signal_claims_and_expires_sources_separately(self):
        def report(label, summary, frame, timestamp, version="1.3"):
            road = ui_server._StatusPerception({}, frame, 0.95, True, signal_caution=label)
            return ui_server.status_payload(summary, 1, road, version=version, now_ns=timestamp)["perception"]

        for label in ("image", "game", "both"):
            current = report(label, self.telemetry, self.frame, BASE)
            self.assertEqual(current.get("signal_caution"), label)
            self.assertIsNone(current["front_clear"])
            old_peer = report(label, self.telemetry, self.frame, BASE, "1.2")
            self.assertNotIn("signal_caution", old_peer)
            self.assertIsNone(old_peer["front_clear"])
            self.assertNotIn("signal_caution", report(label, self.telemetry, self.frame, BASE + 150 * MS + 1))
            expected = "image" if label in ("image", "both") else None
            for unusable in (None, replace(self.telemetry, moving_backward=True),
                             replace(self.telemetry, snapshot_timestamp_ns=BASE - 50 * MS - 1)):
                self.assertEqual(report(label, unusable, self.frame, BASE).get("signal_caution"), expected)
            tick = self.runtime(True).evaluate(self.telemetry, self.frame, BASE)
            self.assertFalse(ui_server._candidate_ready(replace(tick, signal_caution=label),
                                                        self.telemetry, self.frame, BASE))
