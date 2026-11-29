"""Synthetic Windows OVERLAPPED lifecycle regressions for Control.v1.

These checks use a fake kernel surface and never open a real named pipe.
Edited by: OpenAI-Codex

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
"""

import ctypes
import sys
import threading
import unittest
from unittest.mock import patch

from ets2ap import control_client as client_module
from ets2ap.control_client import ControlClient, ControlClientError


_WAIT_FAILED = 0xFFFFFFFF
_REJECTION_ERRORS = (ControlClientError, OSError, TimeoutError)


class _FakeKernel:
    def __init__(
        self,
        mode="pending",
        wait_result=None,
        connect_handle=None,
        block_connect=False,
    ):
        self.mode = mode
        self.wait_result = (
            _WAIT_FAILED if wait_result is None else wait_result
        )
        self.connect_handle = connect_handle
        self.block_connect = block_connect
        self.event_handle = 501
        self.events = {}
        self.closed_handles = []
        self.submitted = False
        self.pending = False
        self.pipe_wait_entered = threading.Event()
        self.create_entered = threading.Event()
        self.create_release = threading.Event()
        self.write_entered = threading.Event()
        self.write_release = threading.Event()

    def CreateEventW(self, *args):
        self.events[self.event_handle] = True
        return self.event_handle

    def CloseHandle(self, handle):
        value = handle.value if isinstance(handle, ctypes.c_void_p) else handle
        self.closed_handles.append(value)
        if value in self.events:
            self.events[value] = False
        return True

    def WaitForSingleObject(self, event, timeout_ms):
        if self.wait_result == _WAIT_FAILED:
            ctypes.set_last_error(6)
        return self.wait_result

    def CancelIoEx(self, handle, overlapped):
        return True

    def GetOverlappedResult(self, handle, overlapped, transferred, wait):
        ctypes.set_last_error(996)
        return False

    def WriteFile(self, handle, buffer, size, transferred, overlapped):
        if self.mode == "reject":
            ctypes.set_last_error(5)
            return False
        if self.mode == "silent_success":
            return True
        if self.mode == "blocked_failure":
            self.write_entered.set()
            if not self.write_release.wait(5.0):
                raise TimeoutError("synthetic write was not released")
            ctypes.set_last_error(5)
            return False
        if self.mode == "blocked_connect":
            return False

        self.submitted = True
        self.pending = True
        ctypes.set_last_error(client_module.ERROR_IO_PENDING)
        return False

    def WaitNamedPipeW(self, pipe_name, timeout_ms):
        self.pipe_wait_entered.set()
        return True

    def CreateFileW(self, *args):
        if self.connect_handle is not None:
            self.create_entered.set()
            if self.block_connect and not self.create_release.wait(5.0):
                raise TimeoutError("synthetic reconnect was not released")
            return self.connect_handle
        if self.mode != "blocked_connect":
            return ctypes.c_void_p(-1).value
        self.create_entered.set()
        if not self.create_release.wait(5.0):
            raise TimeoutError("synthetic connect was not released")
        return 200


@unittest.skipUnless(sys.platform == "win32", "Windows API surface only")
class ControlClientTransportLifecycleTests(unittest.TestCase):
    def _transport(self, kernel, handle=100):
        transport = client_module._WindowsPipeTransport.__new__(
            client_module._WindowsPipeTransport
        )
        transport.kernel = kernel
        transport.handle = handle
        transport.pipe_name = r"\\.\pipe\synthetic"
        return transport

    def _observed_transport(self, kernel, old_operation_finished):
        handle_published = threading.Event()
        published_before_retirement = threading.Event()
        published_after_retirement = threading.Event()
        publication_lock = threading.Lock()

        class ObservedTransport(client_module._WindowsPipeTransport):
            def __setattr__(self, name, value):
                if name == "handle" and value == 200:
                    with publication_lock:
                        super().__setattr__(name, value)
                        if old_operation_finished.is_set():
                            published_after_retirement.set()
                        else:
                            published_before_retirement.set()
                        handle_published.set()
                    return
                super().__setattr__(name, value)

        transport = ObservedTransport.__new__(ObservedTransport)
        transport.kernel = kernel
        transport.handle = 100
        transport.pipe_name = r"\\.\pipe\synthetic"
        return (
            transport,
            handle_published,
            published_before_retirement,
            published_after_retirement,
            publication_lock,
        )

    def _run_io(self, kernel):
        transport = self._transport(kernel)
        buffer = ctypes.create_string_buffer(b"x")
        try:
            return transport._overlapped_io(kernel.WriteFile, buffer, 1, 10)
        except BaseException as error:
            return error

    def _assert_pending_event_retained(self, kernel):
        outcome = self._run_io(kernel)
        if kernel.submitted and kernel.pending:
            self.assertTrue(
                kernel.events.get(kernel.event_handle, False),
                "event must remain open while submitted I/O is still pending",
            )
            return
        self.assertIsInstance(
            outcome,
            _REJECTION_ERRORS,
            "a pre-submit refusal must be reported instead of silently accepted",
        )
        self.assertFalse(kernel.pending)

    def _assert_pre_submit_refused(self, kernel):
        outcome = self._run_io(kernel)
        self.assertIsInstance(
            outcome,
            _REJECTION_ERRORS,
            "provider returned success without a submitted operation",
        )
        self.assertFalse(kernel.submitted)
        self.assertFalse(kernel.pending)

    def _release_and_join(self, kernel, *workers):
        kernel.write_release.set()
        kernel.create_release.set()
        for worker in workers:
            if worker.ident is not None:
                worker.join(3.0)

    def test_wait_failed_keeps_event_if_operation_remains_pending(self):
        kernel = _FakeKernel(wait_result=_WAIT_FAILED)
        self._assert_pending_event_retained(kernel)

    def test_timeout_retains_event_for_submitted_pending_operation(self):
        kernel = _FakeKernel(wait_result=client_module.WAIT_TIMEOUT)
        self._assert_pending_event_retained(kernel)

    def test_wait_failed_path_reports_pre_submit_refusal(self):
        kernel = _FakeKernel(
            mode="reject",
            wait_result=_WAIT_FAILED,
        )
        self._assert_pre_submit_refused(kernel)

    def test_timeout_path_reports_pre_submit_refusal(self):
        kernel = _FakeKernel(
            mode="reject",
            wait_result=client_module.WAIT_TIMEOUT,
        )
        self._assert_pre_submit_refused(kernel)

    def test_close_during_connect_does_not_publish_late_handle(self):
        kernel = _FakeKernel(mode="blocked_connect")
        transport = self._transport(kernel, handle=None)
        close_started = threading.Event()
        close_done = threading.Event()
        errors = []

        def connect():
            try:
                transport.connect(1000)
            except BaseException as error:
                errors.append(("connect", error))

        def close():
            close_started.set()
            try:
                transport.close()
            except BaseException as error:
                errors.append(("close", error))
            finally:
                close_done.set()

        connect_worker = threading.Thread(target=connect, daemon=True)
        close_worker = threading.Thread(target=close, daemon=True)
        close_returned_before_release = False
        try:
            try:
                connect_worker.start()
                self.assertTrue(
                    kernel.create_entered.wait(2.0),
                    "connect did not enter the blocked provider call",
                )
                close_worker.start()
                self.assertTrue(
                    close_started.wait(2.0),
                    "close worker did not start",
                )
                close_returned_before_release = close_done.wait(1.0)
            finally:
                kernel.create_release.set()
                if connect_worker.ident is not None:
                    connect_worker.join(3.0)
                if close_worker.ident is not None:
                    close_worker.join(3.0)

            self.assertFalse(
                connect_worker.is_alive(),
                "connect worker did not terminate",
            )
            self.assertFalse(
                close_worker.is_alive(),
                "close worker did not terminate",
            )
            self.assertTrue(close_done.is_set(), "close worker did not finish")
            self.assertTrue(
                all(
                    stage == "connect" and isinstance(error, _REJECTION_ERRORS)
                    for stage, error in errors
                ),
                "a worker raised an unexpected error",
            )
            self.assertIsNone(
                transport.handle,
                "late connect left a handle after close completed "
                f"(close returned before release={close_returned_before_release})",
            )
        finally:
            kernel.create_release.set()
            if connect_worker.ident is not None:
                connect_worker.join(3.0)
            if close_worker.ident is not None:
                close_worker.join(3.0)

    def test_stale_io_cleanup_does_not_close_reconnected_handle(self):
        kernel = _FakeKernel(
            mode="blocked_failure",
            connect_handle=200,
            block_connect=True,
        )
        old_operation_finished = threading.Event()
        (
            transport,
            handle_published,
            published_before_retirement,
            published_after_retirement,
            publication_lock,
        ) = self._observed_transport(kernel, old_operation_finished)
        client = ControlClient(
            "synthetic-server",
            pipe=transport,
            now_ns=iter((1, 2)).__next__,
        )
        # Establish ownership through the public handshake before injecting a write failure.
        with patch.object(transport, "connect"), patch.object(transport, "verify_server", return_value=True), patch.object(transport, "write"):
            client.connect()
        send_errors = []
        connect_errors = []
        connect_started = threading.Event()

        def send():
            try:
                client.send_command(0.0, 0.0, 0.0, False)
            except BaseException as error:
                send_errors.append(error)
            finally:
                with publication_lock:
                    old_operation_finished.set()

        def reconnect():
            connect_started.set()
            try:
                transport.connect(1000)
            except BaseException as error:
                connect_errors.append(error)

        send_worker = threading.Thread(target=send, daemon=True)
        connect_worker = threading.Thread(target=reconnect, daemon=True)
        try:
            try:
                send_worker.start()
                self.assertTrue(
                    kernel.write_entered.wait(2.0),
                    "write did not enter the blocked provider call",
                )
                connect_worker.start()
                self.assertTrue(
                    connect_started.wait(2.0),
                    "reconnect worker did not start",
                )
                if kernel.pipe_wait_entered.wait(1.0):
                    kernel.create_release.set()
                    handle_published.wait(1.0)
            finally:
                self._release_and_join(kernel, send_worker, connect_worker)

            self.assertFalse(send_worker.is_alive(), "send worker did not terminate")
            self.assertFalse(
                connect_worker.is_alive(),
                "reconnect worker did not terminate",
            )
            self.assertTrue(
                send_errors and all(
                    isinstance(error, _REJECTION_ERRORS) for error in send_errors
                ),
                "write failure was not captured as a transport rejection",
            )
            self.assertTrue(
                all(isinstance(error, _REJECTION_ERRORS) for error in connect_errors),
                "reconnect worker raised an unexpected error",
            )

            if published_before_retirement.is_set():
                self.reconnect_timing = "accepted before old send retired"
                self.assertNotIn(
                    200,
                    kernel.closed_handles,
                    "old I/O cleanup closed the reconnected handle",
                )
            elif published_after_retirement.is_set():
                self.reconnect_timing = "accepted after old send retired"
            else:
                self.reconnect_timing = "explicitly rejected"
                self.assertTrue(
                    connect_errors,
                    "reconnect neither published a handle nor reported rejection",
                )
        finally:
            self._release_and_join(kernel, send_worker, connect_worker)
            client.close()

    def test_old_send_retires_before_reconnect_publishes_handle(self):
        kernel = _FakeKernel(
            mode="blocked_failure",
            connect_handle=200,
            block_connect=True,
        )
        old_operation_finished = threading.Event()
        (
            transport,
            handle_published,
            published_before_retirement,
            published_after_retirement,
            publication_lock,
        ) = self._observed_transport(kernel, old_operation_finished)
        client = ControlClient(
            "synthetic-server",
            pipe=transport,
            now_ns=iter((1, 2)).__next__,
        )
        # Establish ownership through the public handshake before injecting a write failure.
        with patch.object(transport, "connect"), patch.object(transport, "verify_server", return_value=True), patch.object(transport, "write"):
            client.connect()
        send_errors = []
        connect_errors = []
        connect_started = threading.Event()

        def send():
            try:
                client.send_command(0.0, 0.0, 0.0, False)
            except BaseException as error:
                send_errors.append(error)
            finally:
                with publication_lock:
                    old_operation_finished.set()

        def reconnect():
            connect_started.set()
            try:
                transport.connect(1000)
            except BaseException as error:
                connect_errors.append(error)

        send_worker = threading.Thread(target=send, daemon=True)
        connect_worker = threading.Thread(target=reconnect, daemon=True)
        try:
            try:
                send_worker.start()
                self.assertTrue(
                    kernel.write_entered.wait(2.0),
                    "write did not enter the blocked provider call",
                )
                connect_worker.start()
                self.assertTrue(
                    connect_started.wait(2.0),
                    "reconnect worker did not start",
                )
                kernel.create_entered.wait(1.0)
                kernel.write_release.set()
                self.assertTrue(
                    old_operation_finished.wait(2.0),
                    "old send did not retire before reconnect was released",
                )
                kernel.create_release.set()
            finally:
                self._release_and_join(kernel, send_worker, connect_worker)

            self.assertFalse(send_worker.is_alive(), "send worker did not terminate")
            self.assertFalse(
                connect_worker.is_alive(),
                "reconnect worker did not terminate",
            )
            self.assertTrue(
                send_errors and all(
                    isinstance(error, _REJECTION_ERRORS) for error in send_errors
                ),
                "write failure was not captured as a transport rejection",
            )
            self.assertTrue(
                all(isinstance(error, _REJECTION_ERRORS) for error in connect_errors),
                "reconnect worker raised an unexpected error",
            )

            if published_after_retirement.is_set():
                self.assertFalse(published_before_retirement.is_set())
                self.assertNotIn(
                    200,
                    kernel.closed_handles,
                    "retired old I/O cleanup closed a later handle",
                )
            else:
                self.assertFalse(handle_published.is_set())
                self.assertTrue(
                    connect_errors,
                    "reconnect neither published a handle nor reported rejection",
                )
        finally:
            self._release_and_join(kernel, send_worker, connect_worker)
            client.close()
