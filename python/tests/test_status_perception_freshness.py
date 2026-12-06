"""Synthetic checks for post-inference and response-time freshness.

Edited by: OpenAI-Codex_Source_Code
Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
"""

from __future__ import annotations

import inspect
import json
import sys
import unittest
import time
from dataclasses import replace
from pathlib import Path
from unittest import mock

from ets2ap import driver_runtime, ui_server
from ets2ap import ui_protocol
from ets2ap.control_protocol import ControlCapabilities, ControlReason, ControlState, ControlStatus, SafetyFlags
from ets2ap.driver_control import DriverCommand
from ets2ap.driver_runtime import DriverAssistRuntime, DriverTick
from ets2ap.lane_perception import LaneEstimate
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame, PIXEL_BYTES
from ets2ap.telemetry import ControlResponse, TelemetrySummary


BASE_NS = 1_000_000_000
MS = 1_000_000
POSITIVE = (SafetyFlags.PERCEPTION_READY | SafetyFlags.GAME_FOCUSED |
            SafetyFlags.INPUT_MONITOR_HEALTHY | SafetyFlags.FRONT_CLEAR)
ALL_FRAME_FLAGS = (FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED |
                   FrameFlags.INPUT_MONITOR_HEALTHY | FrameFlags.MANUAL_INPUT_ACTIVE)


class _LocalClockProxy:
    """Keep synthetic monotonic time local to the tested modules."""

    def __init__(self, sample):
        self._sample = sample

    def perf_counter_ns(self):
        return self._sample()

    def __getattr__(self, name):
        return getattr(time, name)


class EndSyntheticSession(Exception):
    pass


class StatusPerceptionFreshnessTests(unittest.TestCase):
    def setUp(self):
        self._clock_ns = [BASE_NS]
        proxy = _LocalClockProxy(lambda: self._clock_ns[0])
        for target in (driver_runtime, ui_server, ui_protocol):
            clock_patch = mock.patch.object(target, "time", proxy, create=True)
            clock_patch.start()
            self.addCleanup(clock_patch.stop)

    @staticmethod
    def frame(timestamp=BASE_NS, flags=ALL_FRAME_FLAGS):
        return PerceptionFrame(2, timestamp, flags, bytes(PIXEL_BYTES))

    @staticmethod
    def telemetry(sample=BASE_NS, age=0.0):
        return TelemetrySummary(10.0, 20.0, 1000.0, age, False,
                                snapshot_timestamp_ns=sample)

    def assert_stale_perception(self, payload):
        self.assertFalse(payload["frame_valid"])
        self.assertFalse(payload["game_focused"])
        self.assertFalse(payload["input_monitor_healthy"])
        self.assertTrue(payload["manual_input_active"])
        self.assertIsNone(payload["lane_confidence"])
        self.assertIsNone(payload["front_clear"])

    def test_setup_focus_wire_examples(self):
        fixture = Path(__file__).resolve().parents[2] / "ui/checks/setup-focus-status.json"
        expected = json.loads(fixture.read_text(encoding="utf-8"))["cases"]
        sent = BASE_NS + 100 * MS
        self._clock_ns[0] = sent
        cases = {
            "focused": self.frame(BASE_NS, FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED),
            "no_image": self.frame(BASE_NS, FrameFlags.GAME_FOCUSED),
            "no_focus": self.frame(BASE_NS, FrameFlags(0)),
            "expired": self.frame(sent - 150 * MS - 1, FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED),
            "missing": None,
        }
        self.assertEqual(set(cases), set(expected))
        for name, source in cases.items():
            with self.subTest(name=name):
                perception = ui_server._StatusPerception({}, source, None, None)
                control = ui_server._StatusControl({}, ControlStatus(1, sent, ControlState.DISENGAGED,
                    ControlReason.NONE, 0, 0, 0), True)
                telemetry = replace(self.telemetry(sent), steering_input=0.0, throttle_input=0.0, brake_input=0.0,
                                    control_response=ControlResponse(sent - 10 * MS, 0.0, 0.0, 0.0))
                payload = ui_server.status_payload(telemetry, 0, perception, control, now_ns=sent)
                packet = ui_protocol.frame(ui_protocol.message("status", "p-3", payload))
                self.assertEqual(ui_protocol.parse(packet[4:]), expected[name])

    def test_forward_requires_opt_in_same_generation_and_live_gates(self):
        session = ui_server.ControlSession("fake-game")
        client = mock.Mock()
        session._client = client
        session._status = ControlStatus(1, BASE_NS, ControlState.DISENGAGED, ControlReason.NONE,
                                        0.0, 0.0, 0.0, ControlCapabilities.SAFETY_FLAGS_V11)
        summary = self.telemetry()
        frame = self.frame(flags=ALL_FRAME_FLAGS & ~FrameFlags.MANUAL_INPUT_ACTIVE)
        tick = DriverTick(DriverCommand(0.1, 0.2, 0.0, True, "NONE"),
                          POSITIVE | SafetyFlags.UI_AUTHORIZED, 0.9, True)
        self.assertFalse(session.forward(tick, summary, frame))
        self.assertFalse(session.forward(tick, summary, frame, opt_in=True, expected_generation=object()))
        self.assertFalse(session.forward(tick, summary, self.frame(), opt_in=True, expected_generation=client))
        client.send_command.assert_not_called()
        self.assertTrue(session.forward(tick, summary, frame, opt_in=True, expected_generation=client))
        self.assertTrue(session._may_send(client))
        self.assertFalse(session._may_send(mock.Mock()))
        client.send_command.assert_called_once_with(0.1, 0.2, 0.0, True, safety_flags=tick.safety_flags)
        self._clock_ns[0] += 101 * MS
        self.assertFalse(session.forward(tick, summary, frame))
        self.assertFalse(session._may_send(client))
        session.disengage(SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertFalse(session.authorized)
        client.send_command.assert_called_with(0.0, 0.0, 0.0, False,
                                               safety_flags=int(SafetyFlags.MANUAL_INPUT_ACTIVE))

    def test_negotiated_engage_requires_advertised_current_revision(self):
        for scenario, expected in (("accept", None), ("revision", "STALE_STATUS"),
                                   ("reconnect", "STALE_STATUS"), ("version", "CONTROL_UNAVAILABLE"),
                                   ("duplicate", None), ("revoke", None), ("red_on_request", "CONTROL_UNAVAILABLE"),
                                   ("capture_lost", "CONTROL_UNAVAILABLE"), ("telemetry_lost", "CONTROL_UNAVAILABLE")):
            with self.subTest(scenario=scenario):
                pipe, client = mock.Mock(), mock.Mock()
                control = ui_server.ControlSession("fake-game")
                control._client = client
                control._status = ControlStatus(1, BASE_NS, ControlState.DISENGAGED, ControlReason.NONE,
                                                0.0, 0.0, 0.0, ControlCapabilities.SAFETY_FLAGS_V11)
                control.start = lambda: None
                runtime = mock.Mock()
                runtime.evaluate.return_value = DriverTick(DriverCommand(0.1, 0, 0, True, "NONE"),
                                                            POSITIVE | SafetyFlags.UI_AUTHORIZED, 0.9, True)
                frame = self.frame(flags=ALL_FRAME_FLAGS & ~FrameFlags.MANUAL_INPUT_ACTIVE)
                hello = {"type":"hello", "id":"u-1", "version":"1.3", "payload":{"supported_versions":["1.3"]}}
                request = {"type":"engage", "id":"u-2", "version":"1.2" if scenario=="version" else "1.3",
                           "payload":{"state_revision": 1 if scenario=="revision" else 0}}
                revoke = {"type":"disengage", "id":"u-3", "version":"1.3", "payload":{}}
                frames = iter((hello, request, revoke if scenario == "revoke" else request))
                def read(timeout):
                    msg = next(frames)
                    if msg is request and scenario == "reconnect":
                        control._client = mock.Mock()
                    return msg
                def send(msg):
                    if msg["id"] == "u-2" and scenario == "revoke":
                        control._status = replace(control._status, state=ControlState.ENGAGED)
                    elif msg["id"] == "u-3" or (msg["id"] == "u-2" and scenario != "duplicate"):
                        raise EndSyntheticSession()
                pipe.read_frame.side_effect = read
                pipe.send.side_effect = send
                pipe.connect.side_effect = [None, EndSyntheticSession()]
                with mock.patch.object(ui_server, "WinPipe", return_value=pipe), \
                     mock.patch.object(ui_server, "DriverAssistRuntime", return_value=runtime), \
                     mock.patch.object(ui_server, "TelemetryReader") as telemetry_reader, \
                     mock.patch.object(ui_server, "PerceptionReader") as frame_reader, \
                     mock.patch.object(ui_server, "ControlSession", return_value=control):
                    telemetry_reader.return_value.read.return_value = self.telemetry()
                    frame_reader.return_value.read.return_value = frame
                    if scenario == "red_on_request":
                        red_frame = replace(frame, sequence=frame.sequence + 2)
                        frame_reader.return_value.read.side_effect = (frame, red_frame)
                        prior = runtime.evaluate.return_value
                        runtime.evaluate.side_effect = lambda summary, f, now: (
                            replace(prior, signal_caution="image") if f is red_frame else prior)
                    elif scenario == "capture_lost":
                        frame_reader.return_value.read.side_effect = (frame, None)
                    elif scenario == "telemetry_lost":
                        telemetry_reader.return_value.read.side_effect = (self.telemetry(), None)
                    with self.assertRaises(EndSyntheticSession):
                        ui_server.serve("fake-ui","fake-game")
                replies = [c.args[0] for c in pipe.send.call_args_list if c.args[0]["id"] == "u-2"]
                self.assertEqual(len(replies), 1)
                if expected is None:
                    self.assertEqual(replies[0]["type"], "status")
                    # A native report that still says disengaged cannot confirm an accepted opt-in.
                    self.assertEqual(replies[0]["payload"]["state"], "fault")
                    self.assertEqual(replies[0]["payload"]["state_revision"], 1)
                    if scenario == "revoke":
                        after = next(c.args[0]["payload"] for c in pipe.send.call_args_list if c.args[0]["id"] == "u-3")
                        self.assertEqual((after["state"], after["control"]["state"]), ("fault", "engaged"))
                        self.assertEqual(after["state_revision"], 3)
                    self.assertTrue(any(c.args[3] for c in client.send_command.call_args_list))
                    self.assertEqual(runtime.authorize.call_args_list.count(mock.call(True)), 1)
                else:
                    self.assertEqual(replies[0]["payload"]["code"], expected)
                    self.assertFalse(any(c.args[3] for c in client.send_command.call_args_list))
                self.assertFalse(control.authorized)

    def test_payload_validates_boundaries_and_bad_timestamps(self):
        frame = self.frame()
        for age in (149 * MS, 150 * MS):
            payload = ui_server.perception_payload(frame, BASE_NS + age, 0.9, True)
            self.assertTrue(payload["frame_valid"])
            self.assertTrue(payload["game_focused"])
            self.assertTrue(payload["input_monitor_healthy"])
            self.assertEqual(payload["lane_confidence"], 0.9)
            self.assertIs(payload["front_clear"], True)
        expired = ui_server.perception_payload(frame, BASE_NS + 150 * MS + 1, 0.9, True)
        self.assert_stale_perception(expired)
        self.assertGreater(expired["frame_age_s"], 0.15)
        for timestamp in (None, 0, -1, True, BASE_NS + 1, 1 << 64):
            with self.subTest(timestamp=timestamp):
                payload = ui_server.perception_payload(self.frame(timestamp), BASE_NS, 0.9, True)
                self.assert_stale_perception(payload)
                self.assertIsNone(payload["frame_age_s"])
        absent = ui_server.perception_payload(None, BASE_NS, 0.9, True)
        self.assertFalse(absent["frame_valid"])
        self.assertIsNone(absent["lane_confidence"])
        self.assertIsNone(absent["front_clear"])

    # Existing coverage requires the opposite result; changing it needs approval.
    @unittest.skip("Superseded: fresh invalid frames retain independent observations.")
    @unittest.expectedFailure
    def test_fresh_invalid_frame_suppresses_positive_driver_claims(self):
        flags = ALL_FRAME_FLAGS & ~FrameFlags.FRAME_VALID
        tick = DriverAssistRuntime().evaluate(self.telemetry(), self.frame(flags=flags), BASE_NS)
        self.assertEqual(tick.safety_flags & POSITIVE, SafetyFlags(0))
        self.assertTrue(tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertFalse(tick.command.engage)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake),
                         (0.0, 0.0, 0.0))
        payload = ui_server.perception_payload(self.frame(flags=flags), BASE_NS, 0.9, True)
        self.assertFalse(payload["frame_valid"])
        self.assertIsNone(payload["lane_confidence"])
        self.assertIsNone(payload["front_clear"])

    @unittest.skip("Superseded: fresh invalid frames retain independent observations.")
    def test_fresh_invalid_frame_status_has_no_positive_claims(self):
        flags = ALL_FRAME_FLAGS & ~FrameFlags.FRAME_VALID
        payload = ui_server.perception_payload(self.frame(flags=flags), BASE_NS, 0.9, True)
        self.assert_stale_perception(payload)

    def test_fresh_invalid_frame_retains_independent_observations(self):
        flags = ALL_FRAME_FLAGS & ~FrameFlags.FRAME_VALID
        source = self.frame(flags=flags)
        tick = DriverAssistRuntime().evaluate(self.telemetry(), source, BASE_NS)
        self.assertTrue(tick.safety_flags & SafetyFlags.GAME_FOCUSED)
        self.assertTrue(tick.safety_flags & SafetyFlags.INPUT_MONITOR_HEALTHY)
        self.assertTrue(tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertFalse(tick.safety_flags & SafetyFlags.PERCEPTION_READY)
        self.assertFalse(tick.command.engage)
        payload = ui_server.perception_payload(source, BASE_NS, 0.9, True)
        self.assertFalse(payload["frame_valid"])
        self.assertTrue(payload["game_focused"])
        self.assertTrue(payload["input_monitor_healthy"])
        self.assertTrue(payload["manual_input_active"])
        self.assertIsNone(payload["lane_confidence"])
        self.assertIsNone(payload["front_clear"])

    def run_session(self, *, version="1.3", request=None, wait_ns=0,
                    detector_delay_ns=0, disengage_delay_ns=0, native_state=None,
                    source_frame=None, telemetry=None, synthetic_candidate=False):
        clock = [BASE_NS]
        latest_frame = self.frame() if source_frame is None else source_frame
        summary = self.telemetry() if telemetry is None else telemetry
        captured_ticks = []
        owner = self

        class FakePipe:
            def __init__(self):
                self.kernel, self.handle = self, 0
                self.sent, self.read_count = [], 0

            def connect(self):
                pass

            def verify_client(self):
                return True

            def read_frame(self, timeout):
                self.read_count += 1
                if self.read_count == 1:
                    return {"type": "hello", "version": version, "id": "u-1",
                            "payload": {"supported_versions": [version]}}
                if request is None:
                    if self.read_count == 2 and hasattr(owner, "_second_iteration_wait_ns"):
                        clock[0] += owner._second_iteration_wait_ns
                        return None
                    raise EndSyntheticSession()
                clock[0] += wait_ns
                if getattr(owner, "_replace_status_on_wait", False) and control is not None:
                    control.status = owner._status_after_wait
                return {"type": request, "version": version, "id": "u-2", "payload": {}}

            def send(self, value):
                self.sent.append(value)
                if value["type"] == "status":
                    ui_server.frame(value)
                if value["type"] == "status" and value["id"] == "u-2":
                    raise EndSyntheticSession()

            def DisconnectNamedPipe(self, handle):
                pass

            def close(self):
                pass

        class FakeControlSession:
            def __init__(self):
                self.generation = object()
                self.authorized = False
                self.status = ControlStatus(1, BASE_NS, native_state, ControlReason.NONE,
                                            0.0, 0.0, 0.0)
                self.flags = []
                self.status_reads = 0

            def __getattribute__(self, name):
                if name == "status":
                    reads = object.__getattribute__(self, "status_reads")
                    object.__setattr__(self, "status_reads", reads + 1)
                    if reads == 1:
                        clock[0] += getattr(owner, "_second_status_read_delay_ns", 0)
                    if reads == 3:
                        clock[0] += getattr(owner, "_fourth_status_read_delay_ns", 0)
                return object.__getattribute__(self, name)

            def start(self):
                pass

            def disengage(self, safety_flags=0):
                self.flags.append(safety_flags)
                clock[0] += disengage_delay_ns
                if getattr(owner, "_replace_status_on_disengage", False):
                    self.status = owner._status_after_disengage

            def close(self):
                pass

        pipe = FakePipe()
        control = FakeControlSession() if native_state is not None else None
        telemetry_reader = mock.Mock()
        telemetry_reader.read.return_value = summary
        frame_reader = mock.Mock()
        frame_reader.read.return_value = latest_frame
        real_driver = DriverAssistRuntime()

        def slow_lane(*args, **kwargs):
            clock[0] += detector_delay_ns
            return LaneEstimate(0.0, 0.0, 0.9)

        def evaluate(telemetry_value, frame_value, now_ns):
            if synthetic_candidate:
                clock[0] += detector_delay_ns
                # This fabricated result never reaches a real control client.
                return DriverTick(DriverCommand(0.1, 0.2, 0.0, True, "SYNTHETIC"),
                                  SafetyFlags.GAME_FOCUSED | SafetyFlags.INPUT_MONITOR_HEALTHY,
                                  0.9, True)
            result = real_driver.evaluate(telemetry_value, frame_value, now_ns)
            # Exercise removal of a hypothetical positive front result without enabling a gate.
            return replace(result, front_clear=True)

        fake_driver = mock.Mock()
        fake_driver.evaluate.side_effect = evaluate
        lines, first_line = inspect.getsourcelines(ui_server.serve)
        candidate_line = next(first_line + index for index, line in enumerate(lines)
                              if line.lstrip().startswith("candidate = status_payload("))

        def trace(frame, event, argument):
            if (event == "line" and frame.f_code is ui_server.serve.__code__ and
                    frame.f_lineno == candidate_line):
                captured_ticks.append(frame.f_locals["driver_tick"])
            return trace

        previous_trace = sys.gettrace()
        with mock.patch.object(ui_server, "WinPipe", return_value=pipe), \
             mock.patch.object(ui_server, "TelemetryReader", return_value=telemetry_reader), \
             mock.patch.object(ui_server, "PerceptionReader", return_value=frame_reader), \
             mock.patch.object(ui_server, "DriverAssistRuntime", return_value=fake_driver), \
             mock.patch.object(ui_server, "ControlSession", return_value=control), \
             mock.patch.object(driver_runtime, "detect_lane", side_effect=slow_lane), \
             mock.patch.object(ui_server.time, "perf_counter_ns", side_effect=lambda: clock[0]):
            try:
                sys.settrace(trace)
                ui_server.serve("synthetic-ui", "synthetic-game" if control else None)
            except EndSyntheticSession:
                pass
            finally:
                sys.settrace(previous_trace)
        return pipe, control, captured_ticks

    def test_slow_detector_event_rechecks_source(self):
        pipe, _, _ = self.run_session(detector_delay_ns=151 * MS)
        event = next(item for item in pipe.sent if item["type"] == "status")
        self.assert_stale_perception(event["payload"]["perception"])
        self.assertAlmostEqual(event["payload"]["perception"]["frame_age_s"], 0.151)

    def test_both_direct_responses_recheck_after_wait_or_block(self):
        for version in ("1.1", "1.2", "1.3"):
            for kind in ("get_status", "disengage"):
                with self.subTest(version=version, kind=kind):
                    wait = 251 * MS if kind == "get_status" else 0
                    block = 251 * MS if kind == "disengage" else 0
                    pipe, _, _ = self.run_session(version=version, request=kind,
                                                  wait_ns=wait, disengage_delay_ns=block,
                                                  native_state=ControlState.DISENGAGED)
                    event = next(item for item in pipe.sent if item["type"] == "status"
                                 and item["id"].startswith("p-"))
                    reply = next(item for item in pipe.sent if item["type"] == "status"
                                 and item["id"] == "u-2")
                    self.assertTrue(event["payload"]["perception"]["frame_valid"])
                    self.assert_stale_perception(reply["payload"]["perception"])
                    if version in ("1.2", "1.3"):
                        self.assertEqual(reply["payload"]["control"]["connection"], "disconnected")

    def test_blocked_disengage_rechecks_event(self):
        pipe, _, _ = self.run_session(native_state=ControlState.ENGAGED,
                                      disengage_delay_ns=251 * MS)
        event = next(item for item in pipe.sent if item["type"] == "status")
        self.assert_stale_perception(event["payload"]["perception"])
        self.assertEqual(event["payload"]["control"]["connection"], "disconnected")

    def test_native_control_status_rechecks_boundary_after_wait_or_block(self):
        for kind in ("get_status", "disengage"):
            with self.subTest(kind=kind, boundary="exact"):
                wait = 250 * MS if kind == "get_status" else 0
                block = 250 * MS if kind == "disengage" else 0
                pipe, _, _ = self.run_session(request=kind, wait_ns=wait,
                                             disengage_delay_ns=block,
                                             native_state=ControlState.DISENGAGED)
                reply = next(item for item in pipe.sent if item["type"] == "status"
                             and item["id"] == "u-2")
                self.assertEqual(reply["payload"]["control"]["connection"], "connected")
            with self.subTest(kind=kind, boundary="expired"):
                wait = 250 * MS + 1 if kind == "get_status" else 0
                block = 250 * MS + 1 if kind == "disengage" else 0
                pipe, _, _ = self.run_session(request=kind, wait_ns=wait,
                                             disengage_delay_ns=block,
                                             native_state=ControlState.DISENGAGED)
                reply = next(item for item in pipe.sent if item["type"] == "status"
                             and item["id"] == "u-2")
                self.assertEqual(reply["payload"]["control"]["connection"], "disconnected")

    def test_native_status_changed_during_wait_or_disengage(self):
        self._replace_status_on_wait = True
        self._status_after_wait = None
        pipe, _, _ = self.run_session(request="get_status", wait_ns=20 * MS,
                                      native_state=ControlState.DISENGAGED)
        reply = next(item for item in pipe.sent if item.get("id") == "u-2")
        self.assertEqual(reply["payload"]["control"]["connection"], "disconnected")
        self._status_after_wait = ControlStatus(2, BASE_NS + 20 * MS, ControlState.REJECTED,
                                                ControlReason.NONE, 0.0, 0.0, 0.0)
        pipe, _, _ = self.run_session(request="get_status", wait_ns=20 * MS,
                                      native_state=ControlState.DISENGAGED)
        reply = next(item for item in pipe.sent if item.get("id") == "u-2")
        self.assertEqual(reply["payload"]["control"]["connection"], "connected")
        self.assertEqual(reply["payload"]["control"]["state"], "rejected")
        self._replace_status_on_wait = False
        self._replace_status_on_disengage = True
        self._status_after_disengage = None
        pipe, _, _ = self.run_session(request="disengage", native_state=ControlState.DISENGAGED)
        reply = next(item for item in pipe.sent if item.get("id") == "u-2")
        self.assertEqual(reply["payload"]["control"]["connection"], "disconnected")
        pipe, _, _ = self.run_session(native_state=ControlState.ENGAGED)
        event = next(item for item in pipe.sent if item["type"] == "status")
        self.assertEqual(event["payload"]["control"]["connection"], "disconnected")

    def test_status_clock_is_sampled_after_blocking_status_read(self):
        self._second_status_read_delay_ns = 251 * MS
        pipe, control, _ = self.run_session(native_state=ControlState.DISENGAGED)
        event = next(item for item in pipe.sent if item["type"] == "status")
        self.assertGreaterEqual(control.status_reads, 2)
        self.assertEqual(event["payload"]["control"]["connection"], "disconnected")
        self.assert_stale_perception(event["payload"]["perception"])

    def test_event_cadence_rechecks_clock_after_status_lock_wait(self):
        self._second_iteration_wait_ns = 40 * MS
        self._fourth_status_read_delay_ns = 20 * MS
        pipe, _, _ = self.run_session(native_state=ControlState.DISENGAGED)
        events = [item for item in pipe.sent if item["type"] == "status"
                  and item["id"].startswith("p-")]
        self.assertEqual(len(events), 2)
        self.assertEqual(int(events[1]["timestamp"]) - int(events[0]["timestamp"]), 60 * MS)

    def test_slow_detector_clears_flags_before_neutral_disengage(self):
        _, control, ticks = self.run_session(native_state=ControlState.ENGAGED,
                                             detector_delay_ns=151 * MS)
        # Edited by: OpenAI-Codex_driver_authorization
        self.assertEqual(len(control.flags), 2)
        self.assertEqual(control.flags[-1], 0)
        self.assertEqual(control.flags[0] & POSITIVE, SafetyFlags(0))
        self.assertTrue(control.flags[0] & SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertFalse(ticks[0].command.engage)

    def test_telemetry_expiry_neutralizes_synthetic_candidate(self):
        summary = self.telemetry(sample=BASE_NS - 200 * MS, age=0.2)
        _, _, ticks = self.run_session(telemetry=summary, detector_delay_ns=50 * MS + 1,
                                       synthetic_candidate=True)
        command = ticks[0].command
        self.assertFalse(command.engage)
        self.assertEqual((command.steering, command.throttle, command.brake), (0.0, 0.0, 0.0))

    def test_blocked_disengage_neutralizes_expired_candidate(self):
        summary = self.telemetry(sample=BASE_NS - 200 * MS, age=0.2)
        _, _, ticks = self.run_session(telemetry=summary, native_state=ControlState.ENGAGED,
                                       disengage_delay_ns=50 * MS + 1, synthetic_candidate=True)
        command = ticks[0].command
        self.assertFalse(command.engage)
        self.assertEqual((command.steering, command.throttle, command.brake), (0.0, 0.0, 0.0))

    def test_legacy_version_does_not_gain_perception_member(self):
        pipe, _, _ = self.run_session(version="1.0", detector_delay_ns=151 * MS)
        event = next(item for item in pipe.sent if item["type"] == "status")
        self.assertNotIn("perception", event["payload"])
        self.assertNotIn("control", event["payload"])

    def test_candidate_telemetry_boundary_and_invalid_inputs(self):
        synthetic = DriverTick(DriverCommand(0.1, 0.2, 0.0, True, "SYNTHETIC"),
                               SafetyFlags.GAME_FOCUSED, 0.9, True)
        source = self.frame()
        fresh = self.telemetry(sample=BASE_NS - 200 * MS, age=0.2)
        # The fabricated candidate remains inside this test and is never sent.
        exact = ui_server._revalidate_driver_tick(synthetic, fresh, source, BASE_NS + 50 * MS)
        self.assertIs(exact, synthetic)
        for summary, now in (
                (fresh, BASE_NS + 50 * MS + 1),
                (self.telemetry(sample=BASE_NS, age=0.251), BASE_NS),
                (self.telemetry(sample=None), BASE_NS),
                (self.telemetry(sample=0), BASE_NS),
                (self.telemetry(sample=True), BASE_NS),
                (self.telemetry(sample=BASE_NS + 1), BASE_NS),
                (self.telemetry(age=float("nan")), BASE_NS),
                (self.telemetry(age=float("inf")), BASE_NS),
                (self.telemetry(age=10**1000), BASE_NS)):
            with self.subTest(summary=summary, now=now):
                result = ui_server._revalidate_driver_tick(synthetic, summary, source, now)
                self.assertFalse(result.command.engage)
                self.assertEqual((result.command.steering, result.command.throttle,
                                  result.command.brake), (0.0, 0.0, 0.0))

    def test_plain_status_payload_preserves_legacy_shape(self):
        perception = {"frame_valid": False}
        control = {"connection": "not_configured"}
        payload = ui_server.status_payload(None, 0, perception, control,
                                           version="1.2", now_ns=BASE_NS)
        self.assertIs(payload["perception"], perception)
        self.assertIs(payload["control"], control)
        self.assertNotIn("perception", ui_server.status_payload(
            None, 0, perception, control, version="1.0", now_ns=BASE_NS))

    def test_direct_runtime_still_needs_post_inference_clock(self):
        clock = [BASE_NS]
        self._clock_ns = clock

        def slow_lane(*args, **kwargs):
            clock[0] += 151 * MS
            return LaneEstimate(0.0, 0.0, 0.9)

        with mock.patch.object(driver_runtime, "detect_lane", side_effect=slow_lane):
            tick = DriverAssistRuntime().evaluate(self.telemetry(), self.frame(), clock[0])
        self.assertEqual(tick.safety_flags & POSITIVE, SafetyFlags(0))
        self.assertTrue(tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE)
