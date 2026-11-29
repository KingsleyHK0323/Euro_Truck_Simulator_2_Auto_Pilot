"""Review-only UI.v1 server adapter over an injected fake kernel.

Not production code: this module never loads a Windows DLL or calls Win32.
It sketches replacement boundaries for WinPipe.connect/_io/read_frame/send,
serve's disconnect, and close, without changing those functions.

The supplied kernel and completion evidence are synthetic. A real bridge must
own real ctypes buffers, OVERLAPPED, count cells, and event handles; capture
LastError on the issuing thread; resolve interrupted acquisition handoff; and
prove OS completion, peer identity, lifetime, and shutdown behavior separately.
An admitted CreateNamedPipe call may start after stop returns PENDING. The
module-level owner and stop gate are not cross-interpreter or shutdown guards.

A callback that entered before retirement may start an external side effect
after retirement returns. Its lease prevents session reuse until wrapper return;
it cannot retract or prevent such an already-admitted side effect.
Idle cancelled reads retire the session; this is not current idle behavior.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from threading import RLock

from ets2ap.ui_protocol import MAX_FRAME, parse
from ui_server_lifecycle_research_v4 import (
    ApiCall, BrokerOwner, CaptureEvidence, CapturedCall, Completion,
    LifecycleError, ServerBroker, Token,
)


class AdapterError(RuntimeError):
    """A fake kernel result or adapter transition was not usable."""


class AcquisitionInterrupted(BaseException):
    """Fake-only indication that an acquisition cookie was captured before interruption."""

    def __init__(self, cookie: int | None):
        self.cookie = cookie


class StopGate:
    """Synthetic shared admission gate; custom gates are for isolated probes only."""

    def __init__(self) -> None:
        self.lock = RLock()
        self.stopped = False


PROCESS_STOP_GATE = StopGate()


@dataclass(frozen=True, slots=True, eq=False)
class KernelReply:
    call: ApiCall
    handle: int
    event_cookie: int
    event: object
    overlapped: object
    result: str
    error: int
    count: int | None


@dataclass(slots=True, eq=False)
class Ticket:
    session: Token
    frame: Token
    operation: Token
    kind: str
    requested: int
    submit: ApiCall
    state: str = "submitting"
    result: str | None = None
    count: int | None = None
    cancel_active: bool = False


@dataclass(slots=True, eq=False)
class ReadJob:
    session: Token
    frame: Token
    data: bytearray = field(default_factory=bytearray)
    payload_length: int | None = None
    message: dict | None = None


@dataclass(slots=True, eq=False)
class WriteJob:
    session: Token
    frame: Token
    data: bytes
    offset: int = 0


class ReviewAdapter:
    """Framing and lifetime sketch over fake methods supplied by the caller."""

    def __init__(self, kernel, *, owner: BrokerOwner | None = None,
                 gate: StopGate | None = None) -> None:
        if gate is not None and type(gate) is not StopGate:
            raise ValueError("gate must be an exact synthetic gate")
        self._kernel = kernel
        self._gate = PROCESS_STOP_GATE if gate is None else gate
        self._broker = ServerBroker(owner)
        self._lock = RLock()
        self._stopping = False
        self._create_inflight = False
        self._tickets: dict[Token, Ticket] = {}
        self._captures: dict[CapturedCall, CapturedCall] = {}

    @property
    def state(self) -> str:
        return self._broker.state

    def usage(self) -> tuple[int, int, int]:
        return self._broker.usage()

    def captured_handles(self):
        return self._broker.captured_handles()

    def open_server(self) -> None:
        # Gate and broker admission are atomic with stop, not with the OS call.
        with self._gate.lock:
            with self._lock:
                if self._gate.stopped or self._stopping:
                    self._stopping = True
                    self._broker.request_stop()
                    raise AdapterError("shared stop gate is closed")
                create = self._broker.begin_create()
                self._create_inflight = True
        try:
            handle = self._kernel.create_server()
        except AcquisitionInterrupted as error:
            with self._lock:
                self._broker.abort_create(create)
                if type(error.cookie) is int:
                    self._broker.finish_create(create, error.cookie)
                self._create_inflight = False
            raise
        except BaseException:
            with self._lock:
                self._broker.abort_create(create)
                self._create_inflight = False
            raise
        with self._lock:
            self._broker.finish_create(create, handle)
            self._create_inflight = False
            if self._broker.state == "quarantined":
                raise AdapterError("server handle acquisition is unknown")

    def _create_event(self, operation: Token) -> None:
        with self._lock:
            call = self._broker.begin_event_create(operation)
        try:
            cookie = self._kernel.create_event(call)
        except AcquisitionInterrupted as error:
            with self._lock:
                self._broker.finish_event_create(call, None)
                if type(error.cookie) is int:
                    self._broker.finish_event_create(call, error.cookie)
            raise
        except BaseException:
            with self._lock:
                self._broker.finish_event_create(call, None)
            raise
        with self._lock:
            self._broker.finish_event_create(call, cookie)
            if self._broker.state == "quarantined":
                raise AdapterError("event acquisition is unknown")

    def _track_capture(self, call: CapturedCall) -> CapturedCall:
        if type(call) is not CapturedCall or call in self._captures:
            raise LifecycleError("invalid captured call")
        self._captures[call] = call
        return call

    @staticmethod
    def _unknown_capture(call: CapturedCall) -> CaptureEvidence:
        return CaptureEvidence(call, call.handle, call.session,
                               call.operation, call.event_cookie, None)

    def _route_capture(self, call: CapturedCall, evidence: CaptureEvidence):
        if call.kind == "verify":
            return self._broker.finish_verify(call, evidence)
        if call.kind == "event-close":
            return self._broker.finish_event_close(call, evidence)
        if call.kind == "disconnect":
            return self._broker.finish_disconnect(call, evidence)
        if call.kind == "handle-close":
            return self._broker.finish_handle_close(call, evidence)
        raise LifecycleError("unknown captured call kind")

    def _finish_capture(self, call: CapturedCall, expected: str,
                        evidence: CaptureEvidence):
        # Only calls produced and retained by this adapter may cause quarantine.
        with self._lock:
            if type(call) is not CapturedCall or self._captures.get(call) is not call:
                raise LifecycleError("stale or foreign captured call")
            if call.kind != expected:
                self._route_capture(call, self._unknown_capture(call))
                raise LifecycleError("owned captured call reached wrong handler")
            result = self._route_capture(call, evidence)
            if self._broker.state != "quarantined":
                del self._captures[call]
            return result

    def _perform_capture(self, call: CapturedCall):
        with self._lock:
            self._track_capture(call)
        try:
            evidence = self._kernel.capture(call)
        except BaseException:
            self._finish_capture(call, call.kind, self._unknown_capture(call))
            raise
        return self._finish_capture(call, call.kind, evidence)

    def _close_event(self, operation: Token) -> None:
        with self._lock:
            call = self._broker.begin_event_close(operation)
        self._perform_capture(call)
        if self._broker.state == "quarantined":
            raise AdapterError("event close is unknown")

    def _checked_reply(self, call: ApiCall, reply: KernelReply) -> KernelReply:
        if (type(reply) is not KernelReply or reply.call is not call or
                type(reply.handle) is not int or reply.handle != call.handle or
                type(reply.event_cookie) is not int or reply.event_cookie != call.event_cookie or
                reply.event is not call.resources.event or
                reply.overlapped is not call.resources.overlapped or
                type(reply.result) is not str or type(reply.error) is not int):
            self._broker.abort_api(call)
            raise AdapterError("foreign fake kernel reply")
        return reply

    def _issue(self, session: Token, frame: Token, kind: str, size: int,
               data: bytes | None = None) -> Ticket:
        with self._lock:
            operation = (self._broker.reserve_connect(session, frame) if kind == "connect"
                         else self._broker.reserve_io(session, frame, kind, size))
        try:
            self._create_event(operation)
        except LifecycleError:
            # A stop can arrive after reservation but before event creation starts.
            # The broker allows release only when no event or I/O was started.
            with self._lock:
                if kind != "connect" and self._broker.state == "retiring":
                    self._broker.abandon(operation)
                    self._broker.release_unallocated(operation)
            raise
        with self._lock:
            try:
                call = self._broker.begin_api(operation, "submit")
            except LifecycleError:
                # An event created after stop is unsubmitted but must be closed.
                if self._broker.state == "retiring":
                    self._broker.abandon(operation)
                else:
                    raise
                abandoned = True
            else:
                abandoned = False
                if kind == "write":
                    if type(data) is not bytes or len(data) != size:
                        self._broker.abort_api(call)
                        raise AdapterError("invalid immutable write chunk")
                    call.resources.buffer[:size] = data
                ticket = Ticket(session, frame, operation, kind, size, call)
                self._tickets[operation] = ticket
        if abandoned:
            self._close_event(operation)
            raise AdapterError("submission was stopped before admission")
        try:
            reply = self._kernel.submit(call, kind, size)
        except BaseException:
            with self._lock:
                self._broker.abort_api(call)
            raise
        with self._lock:
            reply = self._checked_reply(call, reply)
            if ((reply.result == "pending" and reply.error != 997) or
                    (reply.result == "success" and reply.error != 0) or
                    (reply.result == "pipe_connected" and reply.error != 535)):
                self._broker.abort_api(call)
                raise AdapterError("invalid submit status")
            needs_cancel = self._broker.finish_submit(call, reply.result, reply.count)
            ticket.state = "pending" if reply.result == "pending" else "terminal"
            ticket.result = reply.result
            ticket.count = reply.count
            stop_now = self._stopping or needs_cancel
        if ticket.state == "pending" and stop_now:
            self.cancel(ticket)
        return ticket

    def begin_connect(self) -> Ticket:
        with self._lock:
            session, connect_call = self._broker.begin_session()
        return self._issue(session, connect_call, "connect", 0)

    def query(self, ticket: Ticket) -> None:
        with self._lock:
            if self._tickets.get(ticket.operation) is not ticket or ticket.state != "pending":
                raise LifecycleError("ticket is not pending")
            call = self._broker.begin_api(ticket.operation, "query")
        try:
            reply = self._kernel.query(call)
        except BaseException:
            with self._lock:
                self._broker.abort_api(call)
            raise
        with self._lock:
            reply = self._checked_reply(call, reply)
            if reply.result == "pending" and reply.error == 996:
                self._broker.finish_followup(call, "pending")
                return
            if reply.result in ("success", "cancelled"):
                expected_error = 0 if reply.result == "success" else 995
                if reply.error != expected_error:
                    self._broker.abort_api(call)
                    raise AdapterError("invalid query completion")
                evidence = Completion(call, reply.handle, reply.event_cookie,
                                      reply.event, reply.overlapped, reply.result,
                                      reply.error, reply.count)
                self._broker.finish_followup(call, reply.result, evidence)
                ticket.state = "terminal"
                ticket.result = reply.result
                ticket.count = reply.count
                return
            self._broker.finish_followup(call, "unknown")
            raise AdapterError("query completion is unknown")

    def cancel(self, ticket: Ticket) -> None:
        with self._lock:
            if (self._tickets.get(ticket.operation) is not ticket or
                    ticket.state != "pending" or ticket.cancel_active):
                return
            call = self._broker.begin_api(ticket.operation, "cancel")
            ticket.cancel_active = True
        try:
            reply = self._kernel.cancel(call)
        except BaseException:
            with self._lock:
                self._broker.abort_api(call)
            raise
        with self._lock:
            reply = self._checked_reply(call, reply)
            if ((reply.result == "requested" and reply.error == 0) or
                    (reply.result == "no_match" and reply.error == 1168)):
                self._broker.finish_followup(call, reply.result)
                ticket.cancel_active = False
                return
            self._broker.finish_followup(call, "unknown")
            raise AdapterError("cancel request is unknown")

    def finish_connect(self, ticket: Ticket) -> bool:
        with self._lock:
            if (self._tickets.get(ticket.operation) is not ticket or ticket.kind != "connect" or
                    ticket.state != "terminal" or ticket.result not in ("success", "pipe_connected")):
                raise LifecycleError("connect is not complete")
        self._close_event(ticket.operation)
        with self._lock:
            self._tickets.pop(ticket.operation)
            self._broker.end_connect(ticket.session, ticket.frame)
            if self._broker.state != "verifying":
                return False
            verify = self._broker.begin_verify(ticket.session)
        return bool(self._perform_capture(verify))

    def begin_read(self, session: Token) -> ReadJob:
        with self._lock:
            return ReadJob(session, self._broker.begin_frame(session, "read"))

    def issue_read(self, job: ReadJob, size: int) -> Ticket:
        return self._issue(job.session, job.frame, "read", size)

    def consume_read(self, job: ReadJob, ticket: Ticket) -> None:
        with self._lock:
            if (self._tickets.get(ticket.operation) is not ticket or ticket.frame is not job.frame or
                    ticket.kind != "read" or ticket.state != "terminal" or
                    ticket.result != "success" or type(ticket.count) is not int or ticket.count <= 0):
                raise LifecycleError("read ticket is not consumable")
            consumer = self._broker.begin_consumer(ticket.operation)
            try:
                data = bytes(ticket.submit.resources.buffer[:ticket.count])
            except BaseException:
                self._broker.abort_consumer(ticket.operation, consumer)
                raise
            if not self._broker.end_consumer(ticket.operation, consumer):
                raise AdapterError("read retired before delivery")
        self._close_event(ticket.operation)
        with self._lock:
            self._tickets.pop(ticket.operation)
            job.data.extend(data)
            if job.payload_length is None and len(job.data) == 4:
                length = struct.unpack("<I", job.data)[0]
                try:
                    self._broker.declare_read_payload(job.session, job.frame, length)
                except BaseException:
                    self._broker.retire(job.session)
                    raise
                job.payload_length = length

    def prepare_publication(self, job: ReadJob) -> tuple[Token, dict]:
        with self._lock:
            if job.payload_length is None or len(job.data) != 4 + job.payload_length:
                raise LifecycleError("frame is incomplete")
            payload = bytes(job.data[4:])
        try:
            message = parse(payload)
        except BaseException:
            with self._lock:
                self._broker.retire(job.session)
            raise
        with self._lock:
            token = self._broker.begin_publication(job.session, job.frame)
            job.message = message
            return token, message

    def deliver(self, job: ReadJob, publication: Token, callback) -> bool:
        with self._lock:
            entered = self._broker.enter_publication(job.session, publication)
            message = job.message
        try:
            if entered:
                callback(message)
        except BaseException:
            with self._lock:
                self._broker.finish_publication(job.session, publication, False)
            raise
        with self._lock:
            self._broker.finish_publication(job.session, publication, True)
        return entered

    def end_read(self, job: ReadJob) -> None:
        with self._lock:
            self._broker.end_frame(job.session, job.frame, "read")

    def discard(self, ticket: Ticket) -> None:
        with self._lock:
            if self._tickets.get(ticket.operation) is not ticket or ticket.state != "terminal":
                raise LifecycleError("ticket is not terminal")
            if ticket.kind == "read":
                self._broker.discard_read(ticket.operation)
        self._close_event(ticket.operation)
        with self._lock:
            self._tickets.pop(ticket.operation)

    def begin_write(self, session: Token, encoded: bytes) -> WriteJob:
        if (type(encoded) is not bytes or not 5 <= len(encoded) <= MAX_FRAME + 4 or
                struct.unpack("<I", encoded[:4])[0] != len(encoded) - 4):
            raise ValueError("invalid framed output")
        parse(encoded[4:])
        with self._lock:
            frame = self._broker.begin_frame(session, "write", len(encoded))
            return WriteJob(session, frame, encoded)

    def issue_write(self, job: WriteJob, size: int) -> Ticket:
        if type(size) is not int or not 1 <= size <= len(job.data) - job.offset:
            raise ValueError("invalid write chunk")
        return self._issue(job.session, job.frame, "write", size,
                           job.data[job.offset:job.offset + size])

    def finish_write_chunk(self, job: WriteJob, ticket: Ticket) -> None:
        with self._lock:
            if (self._tickets.get(ticket.operation) is not ticket or ticket.frame is not job.frame or
                    ticket.kind != "write" or ticket.state != "terminal" or
                    ticket.result != "success" or type(ticket.count) is not int or ticket.count <= 0):
                raise LifecycleError("write ticket is not complete")
        self._close_event(ticket.operation)
        with self._lock:
            self._tickets.pop(ticket.operation)
            job.offset += ticket.count

    def end_write(self, job: WriteJob) -> None:
        with self._lock:
            if job.offset != len(job.data):
                raise LifecycleError("write frame is incomplete")
            self._broker.end_frame(job.session, job.frame, "write")

    def request_stop(self) -> str:
        with self._gate.lock:
            self._gate.stopped = True
            with self._lock:
                self._stopping = True
                self._broker.request_stop()
                pending = [ticket for ticket in self._tickets.values()
                           if ticket.state == "pending" and not ticket.cancel_active]
        for ticket in pending:
            self.cancel(ticket)
        with self._lock:
            return "closed" if self._broker.state == "closed" else "pending"

    def disconnect(self, session: Token) -> None:
        with self._lock:
            self._broker.retire(session)
            call = self._broker.begin_disconnect(session)
        self._perform_capture(call)
        if self._broker.state == "quarantined":
            raise AdapterError("disconnect outcome is unknown")

    def close_stopped(self) -> bool:
        with self._lock:
            if self._broker.state == "closed":
                return True
            if self._broker.state != "idle" or self._create_inflight:
                return False
            call = self._broker.begin_handle_close()
        self._perform_capture(call)
        return self._broker.state == "closed"
