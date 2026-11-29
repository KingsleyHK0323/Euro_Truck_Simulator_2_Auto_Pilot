"""Synthetic ownership checks for a shared Control.v1 transport.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_Source_Code
"""

import sys
import threading
import unittest

from ets2ap.control_client import ControlClient, ControlClientError


class _SharedPipe:
    def __init__(self):
        self.is_open = False
        self.writes = []
        self.close_calls = 0

    def connect(self, timeout_ms):
        if self.is_open:
            raise OSError("synthetic pipe is busy")
        self.is_open = True

    def verify_server(self):
        return True

    def write(self, packet):
        if not self.is_open:
            raise OSError("synthetic pipe is closed")
        self.writes.append(packet)

    def close(self):
        self.close_calls += 1
        self.is_open = False


class ControlClientTransportOwnershipTests(unittest.TestCase):
    def test_close_during_identity_verification_skips_handshake(self):
        pipe = _SharedPipe()
        client = ControlClient("synthetic-server", pipe=pipe, now_ns=lambda: 1)

        def verify_then_close():
            client.close()
            return True

        pipe.verify_server = verify_then_close
        with self.assertRaises(ControlClientError):
            client.connect()
        self.assertEqual(pipe.writes, [])
        self.assertEqual(pipe.close_calls, 1)
        self.assertFalse(pipe.is_open)

    def test_shared_pipe_stays_reserved_until_old_read_cleanup_returns(self):
        entered = threading.Event()
        release = threading.Event()
        errors = []

        class BlockedReader(_SharedPipe):
            def read(self, size, timeout_ms):
                entered.set()
                if not release.wait(3):
                    raise TimeoutError("test read was not released")
                return b""

        pipe = BlockedReader()
        owner = ControlClient("synthetic-server", pipe=pipe, now_ns=lambda: 1)
        other = ControlClient("synthetic-server", pipe=pipe, now_ns=lambda: 2)
        owner.connect()

        def read():
            try:
                owner.read_status()
            except ControlClientError as error:
                errors.append(error)

        worker = threading.Thread(target=read)
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            owner.close()
            with self.assertRaises(ControlClientError):
                other.connect()
        finally:
            release.set()
            worker.join(3)
            owner.close()
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertEqual(pipe.close_calls, 1)
        other.connect()
        try:
            self.assertTrue(pipe.is_open)
        finally:
            other.close()

    def test_unconnected_client_close_does_not_close_other_owner(self):
        pipe = _SharedPipe()
        ticks = iter((1, 2))
        owner = ControlClient("synthetic-server", pipe=pipe, now_ns=lambda: next(ticks))
        other = ControlClient("synthetic-server", pipe=pipe, now_ns=lambda: 1)
        owner.connect()
        try:
            other.close()
            self.assertTrue(pipe.is_open, "unconnected client closed another client's pipe")
            self.assertEqual(pipe.close_calls, 0)
            self.assertEqual(owner.send_command(0.0, 0.0, 0.0, False), 2)
        finally:
            owner.close()

    def test_rejected_second_connect_does_not_close_first_owner(self):
        pipe = _SharedPipe()
        ticks = iter((1, 2))
        owner = ControlClient("synthetic-server", pipe=pipe, now_ns=lambda: next(ticks))
        other = ControlClient("synthetic-server", pipe=pipe, now_ns=lambda: 1)
        owner.connect()
        try:
            with self.assertRaises(ControlClientError):
                other.connect()
            self.assertTrue(pipe.is_open, "rejected client closed another client's pipe")
            self.assertEqual(pipe.close_calls, 0)
            self.assertEqual(owner.send_command(0.0, 0.0, 0.0, False), 2)
        finally:
            owner.close()

    def test_concurrent_close_closes_owner_transport_once(self):
        entered = threading.Event()
        release = threading.Event()
        second_started = threading.Event()
        errors = []

        class BlockingClosePipe(_SharedPipe):
            def close(self):
                self.close_calls += 1
                if self.close_calls == 1:
                    entered.set()
                    if not release.wait(2.0):
                        raise TimeoutError("synthetic close was not released")
                self.is_open = False

        pipe = BlockingClosePipe()
        owner = ControlClient("synthetic-server", pipe=pipe, now_ns=lambda: 1)
        owner.connect()

        def close(started=None):
            if started is not None:
                close_code = type(owner).close.__code__

                def trace(frame, event, arg):
                    if event == "call" and frame.f_code is close_code:
                        started.set()
                    return trace

                sys.settrace(trace)
            try:
                owner.close()
            except BaseException as error:
                errors.append(error)
            finally:
                if started is not None:
                    sys.settrace(None)

        first = threading.Thread(target=close)
        second = threading.Thread(target=close, args=(second_started,))
        try:
            first.start()
            self.assertTrue(entered.wait(2.0), "first close did not enter")
            second.start()
            self.assertTrue(second_started.wait(2.0), "second close did not start")
        finally:
            release.set()
            if first.ident is not None:
                first.join(3.0)
            if second.ident is not None:
                second.join(3.0)
        self.assertFalse(first.is_alive(), "first close caller did not terminate")
        self.assertFalse(second.is_alive(), "second close caller did not terminate")
        self.assertEqual(errors, [])
        self.assertEqual(pipe.close_calls, 1, "one owner must close its transport once")
        self.assertFalse(pipe.is_open)
