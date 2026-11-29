"""Focused control-client status freshness checks with a synthetic clock.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_freshness_review
"""

from __future__ import annotations

import struct
import threading
import unittest

from ets2ap.control_client import ControlClient, ControlClientError
from ets2ap.control_protocol import (
    STATUS_MAGIC,
    ControlReason,
    ControlState,
    SafetyFlags,
)


_READY = (SafetyFlags.UI_AUTHORIZED | SafetyFlags.PERCEPTION_READY |
          SafetyFlags.INPUT_MONITOR_HEALTHY | SafetyFlags.GAME_FOCUSED |
          SafetyFlags.FRONT_CLEAR)


class _FakePipe:
    def __init__(self, status_timestamp_ns: int) -> None:
        self.closed = False
        self.writes: list[bytes] = []
        self._cursor = 0
        self._status = struct.pack(
            "<IHHIIQQII3dI", STATUS_MAGIC, 1, 1, 68, 0, 1,
            status_timestamp_ns, ControlState.DISENGAGED,
            ControlReason.NONE, 0.0, 0.0, 0.0, 1,
        )

    def connect(self, timeout_ms: int) -> None:
        pass

    def verify_server(self) -> bool:
        return True

    def write(self, packet: bytes) -> None:
        self.writes.append(packet)

    def read(self, size: int, timeout_ms: int = 100) -> bytes:
        result = self._status[self._cursor:self._cursor + size]
        self._cursor += len(result)
        return result

    def close(self) -> None:
        self.closed = True


def _connected(times: tuple[int, ...], status_timestamp_ns: int = 2_000_000_000):
    clock = iter(times)
    pipe = _FakePipe(status_timestamp_ns)
    client = ControlClient("trusted-server.exe", pipe=pipe,
                           authorize_engage=lambda: True,
                           now_ns=lambda: next(clock))
    client.connect()
    client.read_status()
    return client, pipe


class ControlClientFreshnessTests(unittest.TestCase):
    # Edited by: OpenAI-Codex_driver_authorization
    def test_revocation_during_command_preparation_blocks_write(self):
        client, pipe = _connected((1_900_000_000, 2_000_000_000, 2_001_000_000, 2_002_000_000))
        client._authorize_engage = iter((True, False)).__next__
        try:
            with self.assertRaises(ControlClientError):
                client.send_command(0.2, 0.0, 0.0, True, safety_flags=_READY)
            self.assertEqual(len(pipe.writes), 1)
        finally:
            client.close()

    def test_engage_does_not_mix_capability_and_timestamp(self) -> None:
        pipe = _FakePipe(1_000_000_000)
        clock_entered = threading.Event()
        continue_send = threading.Event()
        main_clock = iter((900_000_000, 1_000_000_000, 1_310_000_000))
        sender_clock = iter((1_310_000_000, 1_320_000_000))
        results: list[Exception] = []

        def now_ns() -> int:
            if threading.current_thread().name == "synthetic-engage":
                value = next(sender_clock)
                if not clock_entered.is_set():
                    clock_entered.set()
                    if not continue_send.wait(2.0):
                        raise TimeoutError("synthetic sender was not released")
                return value
            return next(main_clock)

        client = ControlClient("trusted-server.exe", pipe=pipe,
                               authorize_engage=lambda: True, now_ns=now_ns)
        client.connect()
        client.read_status()
        pipe._status += struct.pack(
            "<IHHIIQQII3dI", STATUS_MAGIC, 1, 1, 68, 0, 1,
            1_300_000_000, ControlState.DISENGAGED,
            ControlReason.NONE, 0.0, 0.0, 0.0, 0,
        )

        def send() -> None:
            try:
                client.send_command(0.25, 0.0, 0.0, True, safety_flags=_READY)
            except Exception as error:
                results.append(error)

        sender = threading.Thread(target=send, name="synthetic-engage", daemon=True)
        sender.start()
        try:
            self.assertTrue(clock_entered.wait(2.0), "sender did not reach the clock check")
            new_status = client.read_status()
            self.assertEqual(int(new_status.capabilities), 0)
        finally:
            continue_send.set()
            sender.join(2.0)
        self.assertFalse(sender.is_alive(), "sender failed to complete")
        self.assertEqual(len(pipe.writes), 1, "mixed status values authorized engagement")
        self.assertEqual(len(results), 1)
        self.assertIsInstance(results[0], ControlClientError)

    def test_close_invalidates_status_while_a_reader_is_publishing(self) -> None:
        entered = threading.Event()
        release = threading.Event()
        errors: list[Exception] = []

        class PausedReaderClient(ControlClient):
            def __setattr__(self, name, value) -> None:
                object.__setattr__(self, name, value)
                if name == "_status_capabilities" and getattr(self, "pause_publish", False):
                    entered.set()
                    if not release.wait(2.0):
                        raise TimeoutError("synthetic status publication was not released")

        pipe = _FakePipe(2_000_000_000)
        clock = iter((1_900_000_000, 2_000_000_000))
        client = PausedReaderClient("trusted-server.exe", pipe=pipe,
                                    now_ns=lambda: next(clock))
        client.connect()
        client.pause_publish = True

        def read() -> None:
            try:
                client.read_status()
            except Exception as error:
                errors.append(error)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            self.assertTrue(entered.wait(2.0), "reader did not reach status publication")
            client.close()
        finally:
            release.set()
            reader.join(2.0)
        self.assertFalse(reader.is_alive(), "reader failed to complete")
        self.assertEqual(errors, [])
        self.assertTrue(pipe.closed)
        self.assertIsNone(client._status_snapshot)

    def test_reconnect_clears_old_snapshot_and_requires_new_status(self) -> None:
        client, pipe = _connected((1_900_000_000, 2_000_000_000, 2_100_000_000))
        pipe.connect = lambda timeout_ms: setattr(pipe, "closed", False)
        client.close()
        client.connect()
        self.assertFalse(pipe.closed)
        self.assertIsNone(client._status_snapshot)
        with self.assertRaises(ControlClientError):
            client.send_command(0.25, 0.0, 0.0, True, safety_flags=_READY)
        self.assertEqual(len(pipe.writes), 2, "reconnect must send only a neutral handshake")

    def test_status_read_failure_invalidates_existing_snapshot(self) -> None:
        client, pipe = _connected((1_900_000_000, 2_000_000_000))
        self.assertIsNotNone(client._status_snapshot)
        with self.assertRaises(ControlClientError):
            client.read_status()
        self.assertTrue(pipe.closed)
        self.assertIsNone(client._status_snapshot)

    def test_engage_does_not_hold_status_lock_during_pipe_write(self) -> None:
        write_started = threading.Event()
        status_finished = threading.Event()
        errors: list[Exception] = []
        statuses = []

        class AckPipe(_FakePipe):
            def write(self, packet: bytes) -> None:
                super().write(packet)
                if struct.unpack_from("<Q", packet, 16)[0] == 2:
                    self._status += struct.pack(
                        "<IHHIIQQII3dI", STATUS_MAGIC, 1, 1, 68, 0, 2,
                        1_110_000_000, ControlState.DISENGAGED,
                        ControlReason.NONE, 0.0, 0.0, 0.0, 1,
                    )
                    write_started.set()
                    if not status_finished.wait(2.0):
                        raise TimeoutError("synthetic acknowledgement did not complete")

        pipe = AckPipe(1_000_000_000)
        main_clock = iter((900_000_000, 1_000_000_000))
        send_clock = iter((1_100_000_000, 1_110_000_000))

        def now_ns() -> int:
            name = threading.current_thread().name
            if name == "synthetic-ack-reader":
                return 1_120_000_000
            if name == "synthetic-ack-sender":
                return next(send_clock)
            return next(main_clock)

        client = ControlClient("trusted-server.exe", pipe=pipe,
                               authorize_engage=lambda: True, now_ns=now_ns)
        client.connect()
        client.read_status()

        def read() -> None:
            try:
                if not write_started.wait(2.0):
                    raise TimeoutError("synthetic engage did not start")
                statuses.append(client.read_status())
            except Exception as error:
                errors.append(error)
            finally:
                status_finished.set()

        def send() -> None:
            try:
                client.send_command(0.25, 0.0, 0.0, True, safety_flags=_READY)
            except Exception as error:
                errors.append(error)

        reader = threading.Thread(target=read, name="synthetic-ack-reader", daemon=True)
        sender = threading.Thread(target=send, name="synthetic-ack-sender", daemon=True)
        reader.start()
        sender.start()
        sender.join(3.0)
        reader.join(3.0)
        self.assertFalse(sender.is_alive(), "engage sender did not complete")
        self.assertFalse(reader.is_alive(), "status reader did not complete")
        self.assertEqual(errors, [])
        self.assertEqual(len(pipe.writes), 2)
        self.assertEqual(len(statuses), 1)
        self.assertEqual(statuses[0].last_accepted_sequence, 2)

    def assert_engage_rejected_and_closed(self, client, pipe) -> None:
        with self.assertRaises(ControlClientError):
            client.send_command(0.25, 0.0, 0.0, True, safety_flags=_READY)
        self.assertEqual(len(pipe.writes), 1, "an unsafe engage frame was written")
        self.assertTrue(pipe.closed, "the failed final-time check must close the pipe")

    def test_status_from_future_at_both_checks_is_rejected(self) -> None:
        client, pipe = _connected((1_900_000_000, 2_000_000_000,
                                   1_999_000_000, 1_999_000_000))
        self.assert_engage_rejected_and_closed(client, pipe)

    def test_clock_regression_between_checks_is_rejected(self) -> None:
        # This covers a final time before the last status, not every clock regression.
        client, pipe = _connected((1_900_000_000, 2_000_000_000,
                                   2_000_000_000, 1_999_999_999))
        self.assert_engage_rejected_and_closed(client, pipe)

    def test_status_expiring_between_checks_is_rejected(self) -> None:
        client, pipe = _connected((1_900_000_000, 2_000_000_000,
                                   2_249_999_999, 2_250_000_001))
        self.assert_engage_rejected_and_closed(client, pipe)

    def test_zero_status_timestamp_fails_closed_even_near_boot(self) -> None:
        client, pipe = _connected((80_000_000, 90_000_000, 100_000_000,
                                   100_000_001), status_timestamp_ns=90_000_000)
        # Model an invalid internal snapshot after a valid capability-bearing status.
        client._last_status_timestamp_ns = 0
        self.assert_engage_rejected_and_closed(client, pipe)

    def test_exact_250ms_status_remains_accepted(self) -> None:
        client, pipe = _connected((1_900_000_000, 2_000_000_000,
                                   2_249_999_999, 2_250_000_000))
        client.send_command(0.25, 0.0, 0.0, True, safety_flags=_READY)
        self.assertEqual(len(pipe.writes), 2)
        self.assertFalse(pipe.closed)

    def test_neutral_command_does_not_require_fresh_status(self) -> None:
        client, pipe = _connected((1_900_000_000, 2_000_000_000,
                                   2_250_000_001))
        client.send_command(0.0, 0.0, 0.0, False)
        self.assertEqual(len(pipe.writes), 2)
        self.assertFalse(pipe.closed)

    def test_neutral_command_can_run_with_a_future_status(self) -> None:
        client, pipe = _connected((1_900_000_000, 2_000_000_000,
                                   1_999_999_999))
        client.send_command(0.0, 0.0, 0.0, False)
        self.assertEqual(len(pipe.writes), 2)
        self.assertFalse(pipe.closed)
