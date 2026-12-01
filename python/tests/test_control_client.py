"""Control.v1 client tests. Edited by: OpenAI-Codex_Responsible: Source_Code"""

from __future__ import annotations

import struct
import threading
import time
import unittest
from unittest.mock import patch

from ets2ap.control_client import ControlClient, ControlClientError
from ets2ap.control_protocol import (
    COMMAND_MAGIC, STATUS_MAGIC, ControlReason, ControlState, SafetyFlags,
)


class _FakePipe:
    def __init__(self, *, verified: bool = True, read_delay_s: float = 0.0,
                 read_chunk_size: int | None = None,
                 block_first_read: bool = False) -> None:
        self.verified = verified
        self.read_delay_s = read_delay_s
        self.read_chunk_size = read_chunk_size
        self.block_first_read = block_first_read
        self.read_started = threading.Event()
        self.release_read = threading.Event()
        self.connected = False
        self.closed = False
        self.writes: list[bytes] = []
        self.read_buffer = bytearray()

    def connect(self, timeout_ms: int) -> None:
        self.connected = True

    def verify_server(self) -> bool:
        return self.verified

    def write(self, packet: bytes) -> None:
        self.writes.append(packet)

    def read(self, size: int, timeout_ms: int = 100) -> bytes:
        if self.block_first_read:
            self.block_first_read = False
            self.read_started.set()
            if not self.release_read.wait(timeout_ms / 1000):
                raise TimeoutError("fake pipe read timed out")
        if self.read_delay_s * 1000 > timeout_ms:
            time.sleep(timeout_ms / 1000)
            raise TimeoutError("fake pipe read timed out")
        time.sleep(self.read_delay_s)
        count = min(size, self.read_chunk_size or size)
        chunk = bytes(self.read_buffer[:count])
        del self.read_buffer[:count]
        return chunk

    def close(self) -> None:
        self.closed = True


class _AckRacePipe(_FakePipe):
    def __init__(self) -> None:
        super().__init__(block_first_read=True)
        self.status_read_finished = threading.Event()

    def write(self, packet: bytes) -> None:
        self.writes.append(packet)
        sequence = struct.unpack("<IHHIIQQdddB3sI", packet)[5]
        if sequence == 2:
            self.read_buffer.extend(_status_packet(1_002_000_000, last_accepted_sequence=2))
            self.release_read.set()
            if not self.status_read_finished.wait(1.0):
                raise TimeoutError("status reader did not consume the acknowledgement")


def _status_packet(timestamp_ns: int = 1_000_000_000,
                   last_accepted_sequence: int = 1,
                   *, minor: int = 1, capabilities: int = 1) -> bytes:
    packet_size = 68 if minor > 0 else 64
    packet = bytearray(struct.pack("<IHHIIQQII3d", STATUS_MAGIC, 1, minor,
                                   packet_size, 0, last_accepted_sequence,
                                   timestamp_ns, ControlState.DISENGAGED,
                                   ControlReason.NONE, 0.0, 0.0, 0.0))
    if minor > 0:
        packet.extend(struct.pack("<I", capabilities))
    return bytes(packet)


class ControlClientTests(unittest.TestCase):
    def test_connect_verifies_server_and_sends_neutral_handshake(self) -> None:
        pipe = _FakePipe()
        client = ControlClient("trusted-server.exe", pipe=pipe,
                               now_ns=lambda: 1_000_000_000)

        client.connect()

        self.assertTrue(pipe.connected)
        self.assertEqual(len(pipe.writes), 1)
        fields = struct.unpack("<IHHIIQQdddB3sI", pipe.writes[0])
        self.assertEqual(fields[0], COMMAND_MAGIC)
        self.assertEqual(fields[5:7], (1, 1_000_000_000))
        self.assertEqual(fields[7:], (0.0, 0.0, 0.0, 0, b"\0\0\0", 0))

    def test_rejects_unverified_server_and_closes_pipe(self) -> None:
        pipe = _FakePipe(verified=False)
        client = ControlClient("trusted-server.exe", pipe=pipe,
                               now_ns=lambda: 1_000_000_000)

        with self.assertRaises(ControlClientError):
            client.connect()

        self.assertTrue(pipe.closed)
        self.assertEqual(pipe.writes, [])

    def test_commands_require_connection_and_sequence_increments(self) -> None:
        pipe = _FakePipe()
        timestamps = iter((1_000_000_000, 1_050_000_000, 1_100_000_000, 1_150_000_000))
        client = ControlClient("trusted-server.exe", pipe=pipe,
                               authorize_engage=lambda: True,
                               now_ns=lambda: next(timestamps))
        with self.assertRaises(ControlClientError):
            client.send_command(0.0, 0.0, 0.0, False)

        client.connect()
        pipe.read_buffer.extend(_status_packet())
        client.read_status()
        flags = (SafetyFlags.UI_AUTHORIZED | SafetyFlags.PERCEPTION_READY |
                 SafetyFlags.INPUT_MONITOR_HEALTHY | SafetyFlags.GAME_FOCUSED |
                 SafetyFlags.FRONT_CLEAR)
        client.send_command(0.25, 0.0, 0.0, True, safety_flags=flags)
        self.assertEqual(len(pipe.writes), 2)
        fields = struct.unpack_from("<IHHIIQQdddB3sI", pipe.writes[1])
        self.assertEqual(fields[5], 2)
        self.assertEqual(fields[7:11], (0.25, 0.0, 0.0, 1))

    def test_forwards_safety_flags_in_control_v11_extension(self) -> None:
        pipe = _FakePipe()
        timestamps = iter((1_000_000_000, 1_050_000_000, 1_100_000_000, 1_150_000_000))
        client = ControlClient("trusted-server.exe", pipe=pipe,
                               authorize_engage=lambda: True,
                               now_ns=lambda: next(timestamps))
        client.connect()
        pipe.read_buffer.extend(_status_packet())
        client.read_status()
        flags = (SafetyFlags.UI_AUTHORIZED | SafetyFlags.PERCEPTION_READY |
                 SafetyFlags.INPUT_MONITOR_HEALTHY | SafetyFlags.GAME_FOCUSED |
                 SafetyFlags.FRONT_CLEAR)

        client.send_command(0.25, 0.0, 0.0, True, safety_flags=flags)

        packet = pipe.writes[-1]
        self.assertEqual(struct.unpack_from("<HHI", packet, 4), (1, 1, 68))
        self.assertEqual(struct.unpack_from("<I", packet, 64)[0], int(flags))

    def test_reconnect_starts_a_fresh_sequence_domain(self) -> None:
        pipe = _FakePipe()
        timestamps = iter((1_000_000_000, 1_050_000_000, 1_100_000_000))
        client = ControlClient("trusted-server.exe", pipe=pipe,
                               now_ns=lambda: next(timestamps))

        client.connect()
        client.close()
        client.connect()

        self.assertEqual(len(pipe.writes), 2)
        self.assertEqual(struct.unpack("<IHHIIQQdddB3sI", pipe.writes[-1])[5], 1)

    def test_command_send_can_run_while_status_read_is_pending(self) -> None:
        pipe = _FakePipe(block_first_read=True)
        pipe.read_buffer.extend(_status_packet())
        clock_value = 1_000_000_000

        def now_ns() -> int:
            nonlocal clock_value
            clock_value += 1_000_000
            return clock_value

        client = ControlClient("trusted-server.exe", pipe=pipe,
                               authorize_engage=lambda: True, now_ns=now_ns)
        client.connect()
        status_results = []
        reader = threading.Thread(target=lambda: status_results.append(client.read_status()))
        reader.start()
        self.assertTrue(pipe.read_started.wait(0.5))

        self.assertEqual(client.send_command(0.0, 0.0, 0.0, False), 2)
        pipe.release_read.set()
        reader.join(0.5)

        self.assertFalse(reader.is_alive())
        self.assertEqual(status_results[0].state, ControlState.DISENGAGED)

    def test_ack_for_command_being_written_is_not_rejected_as_unsent(self) -> None:
        pipe = _AckRacePipe()
        from itertools import count

        timestamps = count(1_000_000_000, 1_000_000)
        client = ControlClient("trusted-server.exe", pipe=pipe,
                               authorize_engage=lambda: True,
                               now_ns=lambda: next(timestamps))
        client.connect()
        pipe.block_first_read = False
        pipe.read_buffer.extend(_status_packet(timestamp_ns=1_001_000_000))
        client.read_status()
        pipe.block_first_read = True
        status_results = []
        status_errors = []

        def read_status() -> None:
            try:
                status_results.append(client.read_status())
            except ControlClientError as error:
                status_errors.append(error)
            finally:
                pipe.status_read_finished.set()

        reader = threading.Thread(target=read_status)
        reader.start()
        self.assertTrue(pipe.read_started.wait(0.5))
        writer = threading.Thread(target=lambda: client.send_command(0.0, 0.0, 0.0, False))
        writer.start()
        writer.join(1.0)
        reader.join(1.0)

        self.assertFalse(writer.is_alive())
        self.assertFalse(reader.is_alive())
        self.assertEqual(status_errors, [])
        self.assertEqual(len(status_results), 1)
        self.assertEqual(status_results[0].last_accepted_sequence, 2)

    def test_engagement_is_denied_without_an_explicit_authorizer(self) -> None:
        pipe = _FakePipe()
        client = ControlClient("trusted-server.exe", pipe=pipe, now_ns=lambda: 1_000_000_000)
        client.connect()

        with self.assertRaises(ControlClientError):
            client.send_command(0.0, 0.0, 0.0, True)

        self.assertEqual(len(pipe.writes), 1)

    def test_v10_server_status_cannot_authorize_v11_engagement(self) -> None:
        pipe = _FakePipe()
        timestamps = iter((1_000_000_000, 1_050_000_000, 1_100_000_000))
        client = ControlClient("trusted-server.exe", pipe=pipe,
                               authorize_engage=lambda: True,
                               now_ns=lambda: next(timestamps))
        client.connect()
        pipe.read_buffer.extend(_status_packet(minor=0, capabilities=0))
        status = client.read_status()
        self.assertEqual(int(status.capabilities), 0)
        flags = (SafetyFlags.UI_AUTHORIZED | SafetyFlags.PERCEPTION_READY |
                 SafetyFlags.INPUT_MONITOR_HEALTHY | SafetyFlags.GAME_FOCUSED |
                 SafetyFlags.FRONT_CLEAR)
        with self.assertRaises(ControlClientError):
            client.send_command(0.0, 0.0, 0.0, True, safety_flags=flags)

    def test_reads_and_validates_status_frame(self) -> None:
        pipe = _FakePipe()
        pipe.read_buffer.extend(_status_packet())
        client = ControlClient("trusted-server.exe", pipe=pipe, now_ns=lambda: 1_000_000_000)
        client.connect()

        status = client.read_status()

        self.assertEqual(status.state, ControlState.DISENGAGED)
        self.assertEqual(status.last_accepted_sequence, 1)

    # Edited by: OpenAI-Codex_Source_Code
    def _check_status_arrival(self, start_ns: int, middle_delay_ns: int,
                              last_delay_ns: int, *, accepted: bool) -> None:
        packet = _status_packet(start_ns)
        now_ns = start_ns

        class TimedPipe(_FakePipe):
            def read(self, size: int, timeout_ms: int = 100) -> bytes:
                nonlocal now_ns
                if len(self.read_buffer) == len(packet):
                    ready_ns = start_ns
                elif len(self.read_buffer) == 1:
                    ready_ns = start_ns + last_delay_ns
                else:
                    ready_ns = start_ns + middle_delay_ns
                if ready_ns > now_ns + timeout_ms * 1_000_000:
                    raise TimeoutError("next status byte missed the provider timeout")
                now_ns = max(now_ns, ready_ns)
                return super().read(size, timeout_ms)

        pipe = TimedPipe(read_chunk_size=1)
        pipe.read_buffer.extend(packet)
        client = ControlClient("trusted-server.exe", pipe=pipe, now_ns=lambda: now_ns)
        try:
            client.connect()
            with patch("ets2ap.control_client.time") as clock:
                clock.monotonic.side_effect = lambda: now_ns / 1_000_000_000
                clock.monotonic_ns.side_effect = lambda: now_ns
                if accepted:
                    self.assertEqual(client.read_status().timestamp_ns, start_ns)
                    self.assertFalse(pipe.closed)
                else:
                    with self.assertRaises(ControlClientError) as rejected:
                        client.read_status()
                    self.assertIsInstance(rejected.exception.__cause__, TimeoutError)
                    self.assertTrue(pipe.closed)
                self.assertFalse(pipe.read_buffer, "the last byte never reached the client")
        finally:
            client.close()

    def test_final_status_chunk_must_arrive_within_frame_deadline(self) -> None:
        self._check_status_arrival(700_000_000, 0, 100_000_000, accepted=True)
        self._check_status_arrival(700_000_000, 99_500_000, 100_000_001, accepted=False)

    def test_status_read_preserves_fractional_millisecond_budget(self) -> None:
        # There are 1.0001 ms left for the final byte.
        self._check_status_arrival(1_000_000_000, 98_999_900, 100_000_000, accepted=True)

    def test_status_acknowledgements_cannot_go_backwards_until_reconnect(self) -> None:
        pipe = _FakePipe()
        ticks = iter(range(1, 100))
        client = ControlClient("trusted-server.exe", pipe=pipe, now_ns=ticks.__next__)

        def read_ack(ack: int) -> int:
            pipe.read_buffer.extend(_status_packet(next(ticks), ack))
            return client.read_status().last_accepted_sequence

        try:
            client.connect()
            client.send_command(0.0, 0.0, 0.0)
            for ack in (0, 0, 2, 2):
                self.assertEqual(read_ack(ack), ack)
            with self.assertRaises(ControlClientError):
                read_ack(1)
            self.assertTrue(pipe.closed)

            client.connect()
            self.assertEqual(read_ack(0), 0)
            self.assertEqual(read_ack(1), 1)
            with self.assertRaises(ControlClientError):
                read_ack(2)

            client.connect()
            self.assertEqual(read_ack(1), 1)
            client.close()
            client.connect()
            with self.assertRaisesRegex(ControlClientError, "unsent command"):
                read_ack(2)
        finally:
            client.close()

    def test_rejects_status_frame_not_completed_within_100ms(self) -> None:
        pipe = _FakePipe(read_delay_s=0.03, read_chunk_size=8)
        pipe.read_buffer.extend(_status_packet())
        client = ControlClient("trusted-server.exe", pipe=pipe, now_ns=lambda: 1_000_000_000)
        client.connect()

        started = time.monotonic()
        with self.assertRaises(ControlClientError):
            client.read_status()

        self.assertLess(time.monotonic() - started, 0.2)
        self.assertTrue(pipe.closed)


if __name__ == "__main__":
    unittest.main()
