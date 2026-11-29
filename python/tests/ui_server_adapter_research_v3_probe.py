"""Direct fake-kernel checks for UI server adapter research V3.

No Windows API, runner, workflow, build, network, or game is used. The fake
only models scripted outcomes and is not evidence of actual Windows behavior.
All threads use bounded waits and are joined before this function returns.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

import struct
import threading
from collections import deque

from ets2ap.ui_protocol import frame
from ui_server_adapter_research_v3 import (
    AcquisitionInterrupted, AdapterError, KernelReply, ReadJob, ReviewAdapter, StopGate, WriteJob,
)
from ui_server_lifecycle_research_v4 import BrokerOwner, CaptureEvidence, LifecycleError


def _reject(action, error=LifecycleError):
    try:
        action()
    except error:
        return
    raise AssertionError("unsafe transition unexpectedly succeeded")


class FakeKernel:
    """Deterministic in-memory fake; references model objects, not OS handles."""

    def __init__(self, handle=501):
        self.handle = handle
        self.next_event = 10_000
        self.events = set()
        self.pending = {}
        self.input = bytearray()
        self.output = bytearray()
        self.submit_mode = {"connect": "pipe_connected", "read": "success", "write": "success"}
        self.query_results = deque()
        self.write_limit = 1 << 30
        self.cancel_calls = 0
        self.create_calls = 0
        self.create_completed = 0
        self.create_entered = None
        self.create_release = None
        self.submit_block_kind = None
        self.submit_entered = None
        self.submit_release = None
        self.cancel_entered = None
        self.cancel_release = None
        self.event_interrupted = None
        self.create_interrupted = None
        self.foreign_submit = False
        self.capture_unknown_kind = None
        self.lock = threading.RLock()

    @staticmethod
    def _wait(gate):
        if gate is not None and not gate.wait(3):
            raise TimeoutError("fake gate was not released")

    def create_server(self):
        with self.lock:
            self.create_calls += 1
        if self.create_entered is not None:
            self.create_entered.set()
        self._wait(self.create_release)
        if self.create_interrupted is not None:
            raise AcquisitionInterrupted(self.create_interrupted)
        with self.lock:
            self.create_completed += 1
        return self.handle

    def create_event(self, call):
        if self.event_interrupted is not None:
            raise AcquisitionInterrupted(self.event_interrupted)
        with self.lock:
            self.next_event += 1
            self.events.add(self.next_event)
            return self.next_event

    @staticmethod
    def _reply(call, result, error, count):
        return KernelReply(call, call.handle, call.event_cookie, call.resources.event,
                           call.resources.overlapped, result, error, count)

    def _complete(self, call, kind, size, result, count=None):
        if result == "cancelled":
            return self._reply(call, "cancelled", 995, 0 if kind != "connect" else None)
        if result == "pending":
            return self._reply(call, "pending", 996, None)
        if kind == "connect":
            return self._reply(call, "success", 0, None)
        if kind == "read":
            amount = min(size, len(self.input)) if count is None else count
            if amount > len(self.input):
                raise AssertionError("fake read script lacks bytes")
            call.resources.buffer[:amount] = self.input[:amount]
            del self.input[:amount]
        else:
            amount = min(size, self.write_limit) if count is None else count
            self.output.extend(call.resources.buffer[:amount])
        return self._reply(call, "success", 0, amount)

    def submit(self, call, kind, size):
        if self.submit_block_kind == kind:
            if self.submit_entered is not None:
                self.submit_entered.set()
            self._wait(self.submit_release)
        with self.lock:
            if self.foreign_submit:
                return KernelReply(call, call.handle + 1, call.event_cookie,
                                   call.resources.event, call.resources.overlapped,
                                   "pending", 997, None)
            mode = self.submit_mode[kind]
            if mode == "pending":
                self.pending[call.operation] = (kind, size, call)
                return self._reply(call, "pending", 997, None)
            if mode == "pipe_connected":
                return self._reply(call, "pipe_connected", 535, None)
            return self._complete(call, kind, size, "success")

    def query(self, call):
        with self.lock:
            kind, size, original = self.pending[call.operation]
            if (original.handle != call.handle or original.event_cookie != call.event_cookie or
                    original.resources is not call.resources):
                raise AssertionError("fake query used different captured resources")
            result, count = self.query_results.popleft() if self.query_results else ("pending", None)
            reply = self._complete(call, kind, size, result, count)
            if result != "pending":
                del self.pending[call.operation]
            return reply

    def cancel(self, call):
        if self.cancel_entered is not None:
            self.cancel_entered.set()
        self._wait(self.cancel_release)
        with self.lock:
            self.cancel_calls += 1
            pending = self.pending.get(call.operation)
            if pending is None:
                return self._reply(call, "no_match", 1168, None)
            _, _, original = pending
            if original.resources is not call.resources or original.handle != call.handle:
                raise AssertionError("fake cancel used a different captured operation")
            return self._reply(call, "requested", 0, None)

    def capture(self, call):
        with self.lock:
            if call.kind == "event-close":
                if call.event_cookie not in self.events:
                    raise AssertionError("fake event was not open")
                self.events.remove(call.event_cookie)
            return CaptureEvidence(call, call.handle, call.session,
                                   call.operation, call.event_cookie,
                                   None if call.kind == self.capture_unknown_kind else True)


def _adapter(handle=501, *, owner=None, gate=None, kernel=None):
    owner = BrokerOwner() if owner is None else owner
    gate = StopGate() if gate is None else gate
    kernel = FakeKernel(handle) if kernel is None else kernel
    return ReviewAdapter(kernel, owner=owner, gate=gate), kernel, owner, gate


def _connected(adapter):
    adapter.open_server()
    ticket = adapter.begin_connect()
    assert adapter.finish_connect(ticket)
    assert adapter.state == "active"
    return ticket.session


def _message():
    return {"type": "get_status", "version": "1.3", "id": "u-1",
            "timestamp": "1", "payload": {}}


def run_synthetic_checks():
    checks = []

    adapter, kernel, owner, gate = _adapter()
    session = _connected(adapter)
    encoded = frame(_message())
    kernel.input.extend(encoded)
    read = adapter.begin_read(session)
    for size in (1, 3, len(encoded) - 4):
        ticket = adapter.issue_read(read, size)
        adapter.consume_read(read, ticket)
    publication, message = adapter.prepare_publication(read)
    seen = []
    assert adapter.deliver(read, publication, seen.append)
    assert seen == [_message()] and message == _message()
    adapter.end_read(read)
    kernel.write_limit = 3
    write = adapter.begin_write(session, encoded)
    while adapter.write_progress(write)[0] < len(encoded):
        offset, _ = adapter.write_progress(write)
        ticket = adapter.issue_write(write, min(7, len(encoded) - offset))
        adapter.finish_write_chunk(write, ticket)
    adapter.end_write(write)
    assert bytes(kernel.output) == encoded
    adapter.disconnect(session)
    assert adapter.request_stop() == "pending" and adapter.close_stopped()
    assert owner.shutdown_ready()
    checks.append("partial read and write preserve complete validated frames")

    adapter, kernel, _, _ = _adapter(502)
    session = _connected(adapter)
    kernel.input.extend(struct.pack("<I", 65_537))
    read = adapter.begin_read(session)
    ticket = adapter.issue_read(read, 4)
    _reject(lambda: adapter.consume_read(read, ticket), ValueError)
    assert adapter.state == "retiring"
    adapter.end_read(read)
    adapter.disconnect(session)
    adapter.request_stop()
    assert adapter.close_stopped()
    checks.append("invalid frame prefix retires rather than reusing stream")

    adapter, kernel, _, _ = _adapter(503)
    session = _connected(adapter)
    kernel.submit_mode["read"] = "pending"
    read = adapter.begin_read(session)
    ticket = adapter.issue_read(read, 4)
    adapter.cancel(ticket)
    kernel.query_results.append(("cancelled", None))
    adapter.query(ticket)
    assert adapter.state == "retiring"
    adapter.discard(ticket)
    adapter.end_read(read)
    adapter.disconnect(session)
    adapter.request_stop()
    assert adapter.close_stopped()
    checks.append("cancelled idle read conservatively disconnects")

    adapter, kernel, _, _ = _adapter(513)
    session = _connected(adapter)
    encoded = frame(_message())
    kernel.input.extend(encoded)
    kernel.submit_mode["read"] = "pending"
    read = adapter.begin_read(session)
    ticket = adapter.issue_read(read, 4)
    adapter.cancel(ticket)
    kernel.query_results.append(("success", 4))
    adapter.query(ticket)
    adapter.consume_read(read, ticket)
    assert adapter.state == "active"
    kernel.submit_mode["read"] = "success"
    ticket = adapter.issue_read(read, len(encoded) - 4)
    adapter.consume_read(read, ticket)
    publication, _ = adapter.prepare_publication(read)
    seen = []
    assert adapter.deliver(read, publication, seen.append) and seen == [_message()]
    adapter.end_read(read)
    adapter.disconnect(session)
    adapter.request_stop()
    assert adapter.close_stopped()
    checks.append("cancel request followed by successful read preserves real bytes")

    adapter, kernel, _, _ = _adapter(504)
    session = _connected(adapter)
    kernel.foreign_submit = True
    read = adapter.begin_read(session)
    _reject(lambda: adapter.issue_read(read, 4), AdapterError)
    assert adapter.state == "quarantined" and adapter.usage()[1:] == (1, 4)
    checks.append("foreign submit evidence retains event and buffer")

    kernel = FakeKernel(505)
    kernel.create_entered = threading.Event()
    kernel.create_release = threading.Event()
    adapter, _, owner, gate = _adapter(owner=BrokerOwner(), gate=StopGate(), kernel=kernel)
    errors = []
    def open_server():
        try:
            adapter.open_server()
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=open_server)
    worker.start()
    try:
        assert kernel.create_entered.wait(2)
        assert adapter.request_stop() == "pending" and kernel.create_completed == 0
    finally:
        kernel.create_release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    assert adapter.state == "idle" and kernel.create_completed == 1
    _reject(lambda: adapter.begin_connect())
    assert adapter.close_stopped() and owner.shutdown_ready()
    successor_kernel = FakeKernel(506)
    successor, _, _, _ = _adapter(owner=owner, gate=gate, kernel=successor_kernel)
    _reject(lambda: successor.open_server(), AdapterError)
    assert successor.state == "closed" and successor_kernel.create_calls == 0
    assert owner.shutdown_ready()
    checks.append("stop gate blocks replacement while admitted create may finish later")

    adapter, kernel, owner, _ = _adapter(507)
    session = _connected(adapter)
    kernel.submit_mode["read"] = "pending"
    kernel.submit_block_kind = "read"
    kernel.submit_entered = threading.Event()
    kernel.submit_release = threading.Event()
    read = adapter.begin_read(session)
    results, errors = [], []
    def issue():
        try:
            results.append(adapter.issue_read(read, 4))
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=issue)
    worker.start()
    try:
        assert kernel.submit_entered.wait(2)
        assert adapter.request_stop() == "pending"
    finally:
        kernel.submit_release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors and len(results) == 1
    ticket = results[0]
    assert kernel.cancel_calls == 1 and adapter.state == "retiring"
    kernel.query_results.append(("cancelled", None))
    adapter.query(ticket)
    adapter.discard(ticket)
    adapter.end_read(read)
    adapter.disconnect(session)
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("late submit receives cancellation after stop")

    class PausedAdapter(ReviewAdapter):
        def __init__(self, kernel, **options):
            super().__init__(kernel, **options)
            self.pause_event = False
            self.event_entered = threading.Event()
            self.event_release = threading.Event()

        def _create_event(self, operation):
            if self.pause_event:
                self.event_entered.set()
                if not self.event_release.wait(3):
                    raise TimeoutError("fake event admission was not released")
            return super()._create_event(operation)

    kernel = FakeKernel(514)
    owner = BrokerOwner()
    adapter = PausedAdapter(kernel, owner=owner, gate=StopGate())
    session = _connected(adapter)
    read = adapter.begin_read(session)
    adapter.pause_event = True
    errors = []
    def issue_before_event():
        try:
            adapter.issue_read(read, 4)
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=issue_before_event)
    worker.start()
    try:
        assert adapter.event_entered.wait(2)
        assert adapter.request_stop() == "pending"
    finally:
        adapter.event_release.set()
        worker.join(3)
    assert not worker.is_alive() and len(errors) == 1 and isinstance(errors[0], LifecycleError)
    assert adapter.usage() == (1, 0, 0)
    adapter.end_read(read)
    adapter.disconnect(session)
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("stop before event creation safely abandons unsubmitted reservation")

    adapter, kernel, owner, _ = _adapter(508)
    session = _connected(adapter)
    kernel.submit_mode["read"] = "pending"
    read = adapter.begin_read(session)
    ticket = adapter.issue_read(read, 4)
    kernel.cancel_entered = threading.Event()
    kernel.cancel_release = threading.Event()
    errors = []
    def stop():
        try:
            adapter.request_stop()
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=stop)
    worker.start()
    try:
        assert kernel.cancel_entered.wait(2)
        kernel.input.extend(b"abcd")
        kernel.query_results.append(("success", 4))
        adapter.query(ticket)
        _reject(lambda: adapter.consume_read(read, ticket))
        _reject(lambda: adapter.discard(ticket))
    finally:
        kernel.cancel_release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    adapter.discard(ticket)
    adapter.end_read(read)
    adapter.disconnect(session)
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("terminal read cannot release while cancel API is in flight")

    first, first_kernel, _, _ = _adapter(509)
    first_session = _connected(first)
    second, _, _, _ = _adapter(510)
    _connected(second)
    encoded = frame(_message())
    write = first.begin_write(first_session, encoded)
    ticket = first.issue_write(write, len(encoded))
    with first._lock:
        close = first._track_capture(first._broker.begin_event_close(ticket.operation))
    evidence = CaptureEvidence(close, close.handle, close.session,
                               close.operation, close.event_cookie, True)
    _reject(lambda: second._finish_capture(close, "verify", evidence))
    assert second.state == "active" and first.state == "active"
    _reject(lambda: first._finish_capture(close, "verify", evidence))
    assert first.state == "quarantined" and first.usage()[1] == 1
    checks.append("owned wrong handler quarantines; foreign call does not")

    adapter, _, _, _ = _adapter(515)
    adapter.open_server()
    ticket = adapter.begin_connect()
    adapter._close_event(ticket.operation)
    with adapter._lock:
        adapter._tickets.pop(ticket.operation)
        adapter._broker.end_connect(ticket.session, ticket.frame)
        call = adapter._track_capture(adapter._broker.begin_verify(ticket.session))
    evidence = CaptureEvidence(call, call.handle, call.session,
                               call.operation, call.event_cookie, True)
    _reject(lambda: adapter._finish_capture(call, "disconnect", evidence))
    assert adapter.state == "quarantined"

    adapter, _, _, _ = _adapter(516)
    session = _connected(adapter)
    with adapter._lock:
        adapter._broker.retire(session)
        call = adapter._track_capture(adapter._broker.begin_disconnect(session))
    evidence = CaptureEvidence(call, call.handle, call.session,
                               call.operation, call.event_cookie, True)
    _reject(lambda: adapter._finish_capture(call, "verify", evidence))
    assert adapter.state == "quarantined"

    adapter, _, _, _ = _adapter(517)
    adapter.open_server()
    adapter.request_stop()
    with adapter._lock:
        call = adapter._track_capture(adapter._broker.begin_handle_close())
    evidence = CaptureEvidence(call, call.handle, call.session,
                               call.operation, call.event_cookie, True)
    _reject(lambda: adapter._finish_capture(call, "event-close", evidence))
    assert adapter.state == "quarantined"
    checks.append("verify, disconnect, and handle-close wrong handlers quarantine")

    adapter, kernel, _, _ = _adapter(518)
    session = _connected(adapter)
    kernel.capture_unknown_kind = "disconnect"
    _reject(lambda: adapter.disconnect(session), AdapterError)
    assert adapter.state == "quarantined"
    checks.append("unknown disconnect outcome cannot look successful")

    adapter, kernel, _, _ = _adapter(519)
    session = _connected(adapter)
    encoded = frame(_message())
    write = adapter.begin_write(session, encoded)
    ticket = adapter.issue_write(write, len(encoded))
    with adapter._lock:
        close = adapter._track_capture(adapter._broker.begin_event_close(ticket.operation))
    evidence = kernel.capture(close)
    adapter._finish_capture(close, "event-close", evidence)
    _reject(lambda: adapter._finish_capture(close, "verify", evidence))
    assert adapter.state == "active"
    checks.append("retired capture token cannot poison a live adapter")

    adapter, kernel, _, _ = _adapter(511)
    kernel.event_interrupted = 88_511
    adapter.open_server()
    try:
        adapter.begin_connect()
    except AcquisitionInterrupted:
        pass
    else:
        raise AssertionError("fake event interruption was not propagated")
    assert adapter.state == "quarantined"
    assert adapter.captured_handles() == (511, (88_511,))
    checks.append("captured late fake event remains recorded after interruption")

    adapter, kernel, _, _ = _adapter(512)
    kernel.create_interrupted = 512
    try:
        adapter.open_server()
    except AcquisitionInterrupted:
        pass
    else:
        raise AssertionError("fake server interruption was not propagated")
    assert adapter.state == "quarantined" and adapter.captured_handles() == (512, ())
    checks.append("captured late fake server handle stays quarantined")

    class DelayedCommitAdapter(ReviewAdapter):
        def __init__(self, kernel, **options):
            super().__init__(kernel, **options)
            self.target = None
            self.closed = threading.Event()
            self.release = threading.Event()

        def _close_event(self, operation):
            super()._close_event(operation)
            if operation is self.target:
                self.closed.set()
                if not self.release.wait(3):
                    raise TimeoutError("fake local commit was not released")

    kernel = FakeKernel(520)
    owner = BrokerOwner()
    adapter = DelayedCommitAdapter(kernel, owner=owner, gate=StopGate())
    session = _connected(adapter)
    encoded = frame(_message())
    kernel.input.extend(encoded)
    read_a = adapter.begin_read(session)
    first = adapter.issue_read(read_a, 2)
    adapter.target = first.operation
    errors = []
    def finish_first_read():
        try:
            adapter.consume_read(read_a, first)
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=finish_first_read)
    worker.start()
    try:
        assert adapter.closed.wait(2)
        _reject(lambda: adapter.issue_read(read_a, 2))
        assert bytes(kernel.input) == encoded[2:]
    finally:
        adapter.release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    adapter.target = None
    second = adapter.issue_read(read_a, 2)
    adapter.consume_read(read_a, second)
    body = adapter.issue_read(read_a, len(encoded) - 4)
    adapter.consume_read(read_a, body)
    pub_a, returned = adapter.prepare_publication(read_a)
    returned["type"] = "engage"
    returned["payload"]["mutated"] = True
    delivered = []
    assert adapter.deliver(read_a, pub_a, delivered.append)
    assert delivered == [_message()]
    adapter.end_read(read_a)
    checks.append("read handoff is ordered and mutable returned message is isolated")

    second_message = {"type": "disengage", "version": "1.3", "id": "u-2",
                      "timestamp": "2", "payload": {}}
    second_frame = frame(second_message)
    kernel.input.extend(second_frame)
    read_b = adapter.begin_read(session)
    prefix = adapter.issue_read(read_b, 4)
    adapter.consume_read(read_b, prefix)
    body = adapter.issue_read(read_b, len(second_frame) - 4)
    adapter.consume_read(read_b, body)
    pub_b, _ = adapter.prepare_publication(read_b)
    _reject(lambda: adapter.deliver(read_a, pub_b, delivered.append))
    assert adapter.deliver(read_b, pub_b, delivered.append)
    assert delivered[-1] == second_message
    adapter.end_read(read_b)
    adapter.disconnect(session)
    adapter.request_stop()
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("publication token cannot be delivered through a different job")

    kernel = FakeKernel(521)
    owner = BrokerOwner()
    adapter = DelayedCommitAdapter(kernel, owner=owner, gate=StopGate())
    session = _connected(adapter)
    encoded = frame(_message())
    write = adapter.begin_write(session, encoded)
    assert not hasattr(write, "data") and not hasattr(write, "offset")
    forged = WriteJob(write.session, write.frame)
    _reject(lambda: adapter.issue_write(forged, 1))
    first = adapter.issue_write(write, 5)
    assert not hasattr(first, "submit") and not hasattr(first, "count")
    adapter.target = first.operation
    errors = []
    def finish_first_write():
        try:
            adapter.finish_write_chunk(write, first)
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=finish_first_write)
    worker.start()
    try:
        assert adapter.closed.wait(2)
        _reject(lambda: adapter.issue_write(write, 5))
        assert bytes(kernel.output) == encoded[:5]
    finally:
        adapter.release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    adapter.target = None
    assert adapter.write_progress(write)[0] == 5
    remaining = len(encoded) - 5
    tail = adapter.issue_write(write, remaining)
    adapter.finish_write_chunk(write, tail)
    adapter.end_write(write)
    assert bytes(kernel.output) == encoded
    adapter.disconnect(session)
    adapter.request_stop()
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("write handoff serializes offset and rejects forged jobs")

    kernel = FakeKernel(522)
    owner = BrokerOwner()
    adapter = PausedAdapter(kernel, owner=owner, gate=StopGate())
    adapter.open_server()
    adapter.pause_event = True
    errors = []
    def connect_before_event():
        try:
            adapter.begin_connect()
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=connect_before_event)
    worker.start()
    try:
        assert adapter.event_entered.wait(2)
        assert adapter.request_stop() == "pending"
    finally:
        adapter.event_release.set()
        worker.join(3)
    assert not worker.is_alive() and len(errors) == 1 and isinstance(errors[0], LifecycleError)
    assert adapter.state == "quarantined" and adapter.usage()[0:2] == (1, 1)
    assert not owner.shutdown_ready()
    checks.append("stop after connect reservation quarantines ambiguous client attachment")

    kernel = FakeKernel(525)
    owner = BrokerOwner()
    adapter = PausedAdapter(kernel, owner=owner, gate=StopGate())
    adapter.open_server()
    adapter.pause_event = True
    session_entered = threading.Event()
    session_release = threading.Event()
    stop_entered = threading.Event()
    stop_done = threading.Event()
    errors = []
    original_begin_session = adapter._broker.begin_session
    def gated_begin_session():
        result = original_begin_session()
        session_entered.set()
        if not session_release.wait(3):
            raise TimeoutError("fake session admission was not released")
        return result
    adapter._broker.begin_session = gated_begin_session
    def connect_with_gate():
        try:
            adapter.begin_connect()
        except BaseException as error:
            errors.append(error)
    def stop_with_gate():
        stop_entered.set()
        try:
            adapter.request_stop()
        except BaseException as error:
            errors.append(error)
        finally:
            stop_done.set()
    connect_worker = threading.Thread(target=connect_with_gate)
    stop_worker = threading.Thread(target=stop_with_gate)
    connect_worker.start()
    try:
        assert session_entered.wait(2)
        stop_worker.start()
        assert stop_entered.wait(2) and not stop_done.wait(0.05)
        session_release.set()
        assert adapter.event_entered.wait(2) and stop_done.wait(2)
    finally:
        session_release.set()
        adapter.event_release.set()
        connect_worker.join(3)
        if stop_worker.ident is not None:
            stop_worker.join(3)
    assert not connect_worker.is_alive() and not stop_worker.is_alive()
    assert len(errors) == 1 and isinstance(errors[0], LifecycleError)
    assert adapter.state == "quarantined" and adapter.usage()[0:2] == (1, 1)
    checks.append("session creation and connect reservation are atomic with stop")

    adapter, kernel, owner, _ = _adapter(523)
    session = _connected(adapter)
    encoded = frame(_message())
    kernel.submit_mode["write"] = "pending"
    write = adapter.begin_write(session, encoded)
    ticket = adapter.issue_write(write, 5)
    assert adapter.request_stop() == "pending"
    kernel.query_results.append(("cancelled", None))
    adapter.query(ticket)
    adapter.discard(ticket)
    adapter.end_write(write)
    adapter.disconnect(session)
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("cancelled incomplete write frame can retire cleanly")

    adapter, kernel, owner, _ = _adapter(524)
    session = _connected(adapter)
    write = adapter.begin_write(session, encoded)
    ticket = adapter.issue_write(write, 5)
    adapter.discard(ticket)
    assert adapter.state == "retiring"
    _reject(lambda: adapter.issue_write(write, 5))
    adapter.end_write(write)
    adapter.disconnect(session)
    adapter.request_stop()
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("discarded successful write retires session before any resend")

    class PausedCancelAdapter(ReviewAdapter):
        def __init__(self, kernel, **options):
            super().__init__(kernel, **options)
            self.cancel_entered = threading.Event()
            self.cancel_release = threading.Event()

        def cancel(self, ticket):
            self.cancel_entered.set()
            if not self.cancel_release.wait(3):
                raise TimeoutError("fake cancellation admission was not released")
            return super().cancel(ticket)

    kernel = FakeKernel(526)
    owner = BrokerOwner()
    adapter = PausedCancelAdapter(kernel, owner=owner, gate=StopGate())
    session = _connected(adapter)
    kernel.submit_mode["read"] = "pending"
    read = adapter.begin_read(session)
    ticket = adapter.issue_read(read, 4)
    errors = []
    def stop_with_stale_snapshot():
        try:
            adapter.request_stop()
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=stop_with_stale_snapshot)
    worker.start()
    try:
        assert adapter.cancel_entered.wait(2)
        kernel.input.extend(b"abcd")
        kernel.query_results.append(("success", 4))
        adapter.query(ticket)
        adapter.discard(ticket)
        adapter.end_read(read)
        adapter.disconnect(session)
    finally:
        adapter.cancel_release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("stop tolerates a ticket retired before cancel admission")

    adapter, kernel, owner, _ = _adapter(527)
    session = _connected(adapter)
    encoded = frame(_message())
    kernel.submit_mode["write"] = "pending"
    write = adapter.begin_write(session, encoded)
    ticket = adapter.issue_write(write, 5)
    kernel.cancel_entered = threading.Event()
    kernel.cancel_release = threading.Event()
    errors = []
    def stop_for_write():
        try:
            adapter.request_stop()
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=stop_for_write)
    worker.start()
    try:
        assert kernel.cancel_entered.wait(2)
        kernel.query_results.append(("success", 5))
        adapter.query(ticket)
        _reject(lambda: adapter.finish_write_chunk(write, ticket))
    finally:
        kernel.cancel_release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    adapter.finish_write_chunk(write, ticket)
    assert adapter.write_progress(write)[0] == 5
    adapter.end_write(write)
    adapter.disconnect(session)
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("write close not admitted during cancel can be retried")

    adapter, kernel, owner, _ = _adapter(528)
    session = _connected(adapter)
    kernel.submit_mode["write"] = "pending"
    write = adapter.begin_write(session, encoded)
    ticket = adapter.issue_write(write, 5)
    kernel.cancel_entered = threading.Event()
    kernel.cancel_release = threading.Event()
    errors = []
    def stop_for_discard():
        try:
            adapter.request_stop()
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=stop_for_discard)
    worker.start()
    try:
        assert kernel.cancel_entered.wait(2)
        kernel.query_results.append(("success", 5))
        adapter.query(ticket)
        _reject(lambda: adapter.discard(ticket))
    finally:
        kernel.cancel_release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    adapter.discard(ticket)
    adapter.end_write(write)
    adapter.disconnect(session)
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("discard close not admitted during cancel can be retried")

    adapter, kernel, owner, _ = _adapter(529)
    adapter.open_server()
    kernel.submit_mode["connect"] = "pending"
    ticket = adapter.begin_connect()
    kernel.cancel_entered = threading.Event()
    kernel.cancel_release = threading.Event()
    errors = []
    def stop_for_connect():
        try:
            adapter.request_stop()
        except BaseException as error:
            errors.append(error)
    worker = threading.Thread(target=stop_for_connect)
    worker.start()
    try:
        assert kernel.cancel_entered.wait(2)
        kernel.query_results.append(("success", None))
        adapter.query(ticket)
        _reject(lambda: adapter.finish_connect(ticket))
    finally:
        kernel.cancel_release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    assert not adapter.finish_connect(ticket)
    adapter.disconnect(ticket.session)
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("connect close not admitted during cancel can be retried")

    for handle, pending in ((530, False), (531, True)):
        adapter, kernel, owner, _ = _adapter(handle)
        adapter.open_server()
        if pending:
            kernel.submit_mode["connect"] = "pending"
        ticket = adapter.begin_connect()
        if pending:
            kernel.query_results.append(("success", None))
            adapter.query(ticket)
        _reject(lambda: adapter.discard(ticket))
        assert adapter.finish_connect(ticket)
        adapter.disconnect(ticket.session)
        adapter.request_stop()
        assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("successful connect cannot use generic discard")

    class InterruptedCommitAdapter(ReviewAdapter):
        def __init__(self, kernel, **options):
            super().__init__(kernel, **options)
            self.target = None

        def _close_event(self, operation):
            super()._close_event(operation)
            if operation is self.target:
                raise OSError("fake interruption after event close")

    kernel = FakeKernel(532)
    owner = BrokerOwner()
    adapter = InterruptedCommitAdapter(kernel, owner=owner, gate=StopGate())
    session = _connected(adapter)
    write = adapter.begin_write(session, encoded)
    ticket = adapter.issue_write(write, 5)
    adapter.target = ticket.operation
    _reject(lambda: adapter.finish_write_chunk(write, ticket), OSError)
    assert adapter.state == "quarantined" and not owner.shutdown_ready()
    _reject(lambda: adapter.issue_write(write, 1))
    _reject(lambda: adapter.end_write(write))
    checks.append("ambiguous interruption after close quarantines adapter")

    return tuple(checks)
