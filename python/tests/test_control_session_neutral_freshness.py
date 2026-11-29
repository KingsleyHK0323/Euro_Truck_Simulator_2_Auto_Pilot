"""Direct synthetic checks for neutral ControlSession safety flags.

Edited by: OpenAI-Codex_Source_Code
"""

from __future__ import annotations

import unittest
from unittest import mock

from ets2ap import ui_server
from ets2ap.control_client import ControlClientError
from ets2ap.control_protocol import ControlReason, ControlState, ControlStatus, SafetyFlags
from ets2ap.control_protocol import SafetyFlags
from ets2ap.ui_server import ControlSession


POSITIVE = (SafetyFlags.UI_AUTHORIZED | SafetyFlags.PERCEPTION_READY |
            SafetyFlags.INPUT_MONITOR_HEALTHY | SafetyFlags.GAME_FOCUSED |
            SafetyFlags.FRONT_CLEAR)


class FakeLock:
    def __init__(self, clock):
        self.clock = clock

    def __enter__(self):
        self.clock[0] += 300_000_000
        return self

    def __exit__(self, *args):
        return False


class FakeClient:
    def __init__(self, clock):
        self.clock = clock
        self.sent = []

    def send_command(self, steering, throttle, brake, engage, *, safety_flags=0):
        self.sent.append((self.clock[0], steering, throttle, brake, engage, int(safety_flags)))

    def close(self):
        pass


class ControlSessionNeutralFreshnessTests(unittest.TestCase):
    def make_session(self):
        clock = [1_000_000_000]
        client = FakeClient(clock)
        session = ControlSession("synthetic-server")
        session._client = client
        session._lock = FakeLock(clock)
        return session, client, clock

    def test_neutral_after_lock_wait_drops_positive_flags(self):
        session, client, clock = self.make_session()
        session.disengage(POSITIVE)
        self.assertEqual(clock[0], 1_300_000_000)
        self.assertEqual(client.sent, [(clock[0], 0.0, 0.0, 0.0, False, 0)])

    def test_neutral_retains_only_observed_manual_input(self):
        session, client, clock = self.make_session()
        session.disengage(POSITIVE | SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertEqual(client.sent, [(clock[0], 0.0, 0.0, 0.0, False,
                                       int(SafetyFlags.MANUAL_INPUT_ACTIVE))])

    def test_neutral_heartbeat_remains_available(self):
        session, client, clock = self.make_session()

        class StopAfterOne:
            def __init__(self):
                self.calls = 0

            def wait(self, timeout):
                self.calls += 1
                return self.calls > 1

        session._send_neutral_heartbeats(client, StopAfterOne())
        self.assertEqual(client.sent, [(clock[0], 0.0, 0.0, 0.0, False, 0)])

    def test_read_failure_clears_status_before_heartbeat_join(self):
        session = ControlSession("synthetic-server")
        status = ControlStatus(1, 1_000_000_000, ControlState.DISENGAGED,
                               ControlReason.NONE, 0.0, 0.0, 0.0)
        observed_at_join = []

        class FailingClient:
            def __init__(self):
                self.reads = 0

            def connect(self, timeout_ms):
                pass

            def read_status(self):
                self.reads += 1
                if self.reads == 1:
                    return status
                raise ControlClientError("synthetic read failure")

            def close(self):
                pass

        class HeldHeartbeat:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                pass

            def join(self, timeout):
                observed_at_join.append(session.status)
                session._stop.set()

        client = FailingClient()
        with mock.patch.object(ui_server, "ControlClient", return_value=client), \
             mock.patch.object(ui_server.threading, "Thread", HeldHeartbeat):
            session._run()
        self.assertEqual(observed_at_join, [None])
        self.assertIsNone(session.status)

    def test_close_hides_status_before_a_blocked_neutral_send(self):
        session = ControlSession("synthetic-server")
        session._status = ControlStatus(1, 1_000_000_000, ControlState.DISENGAGED,
                                        ControlReason.NONE, 0.0, 0.0, 0.0)
        observed_during_send = []

        class InspectingClient(FakeClient):
            def send_command(self, *args, **kwargs):
                observed_during_send.append(session.status)

        session._client = InspectingClient([1_000_000_000])
        session.close()
        self.assertEqual(observed_during_send, [None])

    def test_status_hides_a_stop_observed_after_lock_acquisition(self):
        session = ControlSession("synthetic-server")
        session._status = ControlStatus(1, 1_000_000_000, ControlState.DISENGAGED,
                                        ControlReason.NONE, 0.0, 0.0, 0.0)

        class StopOnAcquire:
            def __enter__(self):
                session._stop.set()
                return self

            def __exit__(self, *args):
                return False

        session._lock = StopOnAcquire()
        self.assertIsNone(session.status)
