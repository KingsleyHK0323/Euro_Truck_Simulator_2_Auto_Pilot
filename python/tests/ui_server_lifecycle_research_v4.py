"""Synthetic UI.v1 named-pipe server lifetime research V4; not production code.

The model never calls Win32. One captured server handle can be reused only
after a connected session is fully retired and DisconnectNamedPipe succeeds.
Results and resource identities are synthetic claims from a trusted adapter.
The model does not prove actual Windows completion, peer identity, interpreter
shutdown, or that a late write had no effect on its old client.

Unknown outcomes quarantine the whole server rather than assume completion.
Quota accounts for represented buffers and records, not total process memory.
A blocked native call has no hard time limit and can hold resources forever.
The trusted adapter must hand back late acquired handles even after quarantine;
at most one server handle and two event cookies remain attached to the broker.
The default owner keeps one broker strongly reachable in this module instance.
Multiple interpreters/import aliases and interpreter finalization are not covered.
Shutdown readiness is advisory; this model cannot stop interpreter shutdown.
Publication leases must span queued dispatch through callback return; callback
code must atomically enter through the broker before making any side effect.
Already-started external side effects cannot be retracted.
The trusted adapter must decode the actual four-byte prefix and validate the
UI.v1 payload; this model only accounts for the declared byte lengths.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

from dataclasses import dataclass, field
from threading import RLock


class LifecycleError(RuntimeError):
    """A requested transition is not safe."""


class CapacityError(LifecycleError):
    """A finite credit or attempt budget is exhausted."""


class BrokerOwner:
    """One-slot strong owner; custom instances are for synthetic checks only."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._broker = None

    def _claim(self, broker) -> None:
        with self._lock:
            if self._broker is not None:
                raise CapacityError("owner already holds a broker")
            self._broker = broker

    def _release_closed(self, broker) -> None:
        with broker._lock:
            if broker._state != "closed":
                raise LifecycleError("owner retains every unclosed broker")
            with self._lock:
                if self._broker is not broker:
                    raise LifecycleError("foreign broker owner")
                self._broker = None

    def shutdown_ready(self) -> bool:
        with self._lock:
            return self._broker is None


PROCESS_OWNER = BrokerOwner()


@dataclass(frozen=True, slots=True, eq=False)
class Token:
    serial: int
    kind: str


@dataclass(frozen=True, slots=True, eq=False)
class Resources:
    event: object
    overlapped: object
    transferred: object
    buffer: bytearray | None


@dataclass(frozen=True, slots=True, eq=False)
class ApiCall:
    serial: int
    operation: Token
    kind: str
    handle: int
    event_cookie: int
    resources: Resources


@dataclass(frozen=True, slots=True, eq=False)
class EventCreateCall:
    serial: int
    operation: Token
    handle: int
    resources: Resources


@dataclass(frozen=True, slots=True, eq=False)
class Completion:
    call: ApiCall
    handle: int
    event_cookie: int
    event: object
    overlapped: object
    result: str
    error: int
    transferred: int | None


@dataclass(frozen=True, slots=True, eq=False)
class CapturedCall:
    serial: int
    kind: str
    session: Token | None
    handle: int
    operation: Token | None = None
    event_cookie: int | None = None


@dataclass(frozen=True, slots=True, eq=False)
class CaptureEvidence:
    call: CapturedCall
    handle: int
    session: Token | None
    operation: Token | None
    event_cookie: int | None
    success: bool | None


@dataclass(slots=True)
class Frame:
    token: Token
    kind: str
    total: int
    completed: int = 0
    payload_declared: bool = False
    publication_started: bool = False


@dataclass(slots=True)
class Publication:
    token: Token
    frame: Token
    entered: bool = False


@dataclass(slots=True)
class Session:
    token: Token
    connect_call: Token | None
    connected: bool = False
    verify_call: CapturedCall | None = None
    frames: dict[str, Frame] = field(default_factory=dict)
    publication: Publication | None = None


@dataclass(slots=True)
class Operation:
    token: Token
    session: Token
    frame: Token
    kind: str
    requested: int
    charged: int
    resources: Resources
    state: str = "reserved"
    event_state: str = "reserved"
    event_cookie: int | None = None
    event_create: EventCreateCall | None = None
    active: dict[str, ApiCall] = field(default_factory=dict)
    submit_returned: bool = False
    cancel_needed: bool = False
    attempts: dict[str, int] = field(default_factory=dict)
    result: str | None = None
    completed_bytes: int | None = None
    consumer: Token | None = None
    consumed: bool = False
    event_close: CapturedCall | None = None


class ServerBroker:
    """One broker, one server handle, and at most one session at a time."""

    MAX_FRAME = 65_536
    MAX_TRANSFER = MAX_FRAME + 4
    MAX_BUFFER_BYTES = MAX_TRANSFER + MAX_TRANSFER + 1
    MAX_OPERATIONS = 2
    MAX_ATTEMPTS = {"cancel": 2, "query": 8, "wait": 8}
    MAX_COUNTER = (1 << 64) - 1

    def __init__(self, owner: BrokerOwner | None = None, pointer_bits: int = 64) -> None:
        if owner is not None and type(owner) is not BrokerOwner:
            raise ValueError("owner must be an exact synthetic owner")
        if type(pointer_bits) is not int or pointer_bits not in (32, 64):
            raise ValueError("pointer width must be 32 or 64")
        self._lock = RLock()
        self._owner = PROCESS_OWNER if owner is None else owner
        self._invalid_handle = (1 << pointer_bits) - 1
        self._counter = 0
        self._state = "empty"
        self._handle: int | None = None
        self._create: Token | None = None
        self._close: CapturedCall | None = None
        self._disconnect: CapturedCall | None = None
        self._session: Session | None = None
        self._operations: dict[int, Operation] = {}
        self._stop = False
        self._owner._claim(self)

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def usage(self) -> tuple[int, int, int]:
        """Session count, operation count, and represented buffer allocation."""
        with self._lock:
            return (int(self._session is not None), len(self._operations),
                    sum(op.charged for op in self._operations.values()))

    def captured_handles(self) -> tuple[int | None, tuple[int, ...]]:
        """Return bounded synthetic cookies held for audit, including quarantine."""
        with self._lock:
            return (self._handle, tuple(op.event_cookie for op in self._operations.values()
                                        if op.event_cookie is not None))

    def _token(self, kind: str) -> Token:
        if self._counter >= self.MAX_COUNTER:
            self._state = "quarantined"
            raise CapacityError("token counter exhausted")
        self._counter += 1
        return Token(self._counter, kind)

    def _session_for(self, token: Token) -> Session:
        if self._session is None or self._session.token is not token:
            raise LifecycleError("stale or foreign session")
        return self._session

    def _operation_for(self, token: Token) -> Operation:
        if type(token) is not Token:
            raise LifecycleError("invalid operation token")
        op = self._operations.get(token.serial)
        if op is None or op.token is not token:
            raise LifecycleError("stale or foreign operation")
        return op

    def _api_for(self, call: ApiCall, kind: str) -> Operation:
        if type(call) is not ApiCall or call.kind != kind:
            raise LifecycleError("invalid API token")
        op = self._operation_for(call.operation)
        if (op.active.get(kind) is not call or call.handle != self._handle or
                call.event_cookie != op.event_cookie or
                call.resources is not op.resources):
            raise LifecycleError("stale or foreign API call")
        return op

    def _owned_api(self, call: ApiCall) -> Operation:
        """Identify a current call before treating its handoff as unknown."""
        if (type(call) is not ApiCall or type(call.kind) is not str or
                call.kind not in ("submit", "cancel", "query", "wait")):
            raise LifecycleError("invalid API token")
        return self._api_for(call, call.kind)

    def _capture(self, kind: str, session: Token | None,
                 operation: Token | None = None,
                 event_cookie: int | None = None) -> CapturedCall:
        if type(self._handle) is not int:
            self._state = "quarantined"
            raise LifecycleError("server handle is unavailable")
        return CapturedCall(self._token(kind).serial, kind, session,
                            self._handle, operation, event_cookie)

    def _verify_capture(self, call: CapturedCall, evidence: CaptureEvidence) -> bool | None:
        if (type(evidence) is not CaptureEvidence or evidence.call is not call or
                type(evidence.handle) is not int or evidence.handle != call.handle or
                evidence.session is not call.session or
                evidence.operation is not call.operation or
                (evidence.event_cookie is not None and type(evidence.event_cookie) is not int) or
                evidence.event_cookie != call.event_cookie or
                (type(evidence.success) is not bool and evidence.success is not None)):
            self._state = "quarantined"
            raise LifecycleError("foreign or ambiguous captured-call evidence")
        return evidence.success

    def _quarantine_error(self, message: str) -> None:
        self._state = "quarantined"
        raise LifecycleError(message)

    def _retire(self) -> None:
        if self._state in ("connecting", "verifying", "active"):
            self._state = "retiring"
        for op in self._operations.values():
            if op.state in ("submitting", "pending"):
                op.cancel_needed = True

    def begin_create(self) -> Token:
        with self._lock:
            if self._state != "empty" or self._stop:
                raise LifecycleError("server creation is unavailable")
            self._create = self._token("create")
            self._state = "creating"
            return self._create

    def finish_create(self, call: Token, handle: int | None) -> None:
        with self._lock:
            if self._state not in ("creating", "quarantined") or self._create is not call:
                raise LifecycleError("invalid create call")
            if type(handle) is not int or not 0 < handle < self._invalid_handle:
                self._state = "quarantined"
                return
            was_quarantined = self._state == "quarantined"
            self._handle = handle
            self._create = None
            if not was_quarantined:
                self._state = "idle"

    def abort_create(self, call: Token) -> None:
        with self._lock:
            if self._create is not call:
                raise LifecycleError("invalid create call")
            self._state = "quarantined"

    def begin_session(self) -> tuple[Token, Token]:
        with self._lock:
            if self._state != "idle" or self._stop or self._handle is None:
                raise LifecycleError("server cannot accept another session")
            session = self._token("session")
            connect = self._token("connect-call")
            self._session = Session(session, connect)
            self._state = "connecting"
            return session, connect

    def reserve_connect(self, session: Token, connect: Token) -> Token:
        with self._lock:
            current = self._session_for(session)
            if (self._state != "connecting" or
                    current.connect_call is not connect or self._operations):
                raise LifecycleError("connect reservation is unavailable")
            return self._reserve(session, connect, "connect", 0)

    def begin_frame(self, session: Token, kind: str, total: int | None = None) -> Token:
        if type(kind) is not str or kind not in ("read", "write"):
            raise ValueError("frame must be read or write")
        if kind == "read":
            if total is not None:
                raise ValueError("read begins with a four-byte prefix")
            total = 4
        elif type(total) is not int or not 5 <= total <= self.MAX_TRANSFER:
            raise ValueError("write frame must include a bounded payload and prefix")
        with self._lock:
            current = self._session_for(session)
            if self._state != "active" or kind in current.frames:
                raise LifecycleError("frame is unavailable")
            frame = self._token(kind + "-frame")
            current.frames[kind] = Frame(frame, kind, total,
                                         payload_declared=(kind == "write"))
            return frame

    def reserve_io(self, session: Token, frame: Token, kind: str, size: int) -> Token:
        if type(kind) is not str or kind not in ("read", "write"):
            raise ValueError("I/O must be read or write")
        if type(size) is not int or not 1 <= size <= self.MAX_TRANSFER:
            raise ValueError("transfer exceeds bounded frame size")
        with self._lock:
            current = self._session_for(session)
            record = current.frames.get(kind)
            if self._state != "active" or record is None or record.token is not frame:
                raise LifecycleError("frame does not own this direction")
            if size > record.total - record.completed:
                raise CapacityError("chunk exceeds remaining frame bytes")
            return self._reserve(session, frame, kind, size)

    def declare_read_payload(self, session: Token, frame: Token, size: int) -> None:
        if type(size) is not int or not 1 <= size <= self.MAX_FRAME:
            raise ValueError("invalid UI.v1 payload size")
        with self._lock:
            current = self._session_for(session)
            record = current.frames.get("read")
            if (self._state != "active" or record is None or record.token is not frame or
                    record.payload_declared or record.completed != 4 or
                    any(op.frame is frame for op in self._operations.values())):
                raise LifecycleError("read prefix has not been fully retired")
            record.total = 4 + size
            record.payload_declared = True

    def _reserve(self, session: Token, frame: Token, kind: str, size: int) -> Token:
        if len(self._operations) >= self.MAX_OPERATIONS:
            raise CapacityError("operation slots exhausted")
        if any(op.kind == kind for op in self._operations.values()):
            raise CapacityError("direction slot remains occupied")
        charge = 0 if kind == "connect" else size + int(kind == "write")
        if sum(op.charged for op in self._operations.values()) + charge > self.MAX_BUFFER_BYTES:
            raise CapacityError("buffer budget exhausted")
        resources = Resources(object(), object(), object(),
                              bytearray(charge) if charge else None)
        token = self._token("operation")
        self._operations[token.serial] = Operation(
            token, session, frame, kind, size, charge, resources,
            consumed=(kind != "read"))
        return token

    def begin_event_create(self, token: Token) -> EventCreateCall:
        with self._lock:
            op = self._operation_for(token)
            if (self._state not in ("connecting", "active") or
                    op.state != "reserved" or op.event_state != "reserved" or
                    op.event_create is not None):
                raise LifecycleError("event creation is unavailable")
            call = EventCreateCall(self._token("event-create").serial, token,
                                   self._handle, op.resources)
            op.event_create = call
            return call

    def finish_event_create(self, call: EventCreateCall, event_cookie: int | None) -> None:
        with self._lock:
            if type(call) is not EventCreateCall:
                raise LifecycleError("invalid event creation token")
            op = self._operation_for(call.operation)
            if (op.event_create is not call or call.handle != self._handle or
                    call.resources is not op.resources):
                raise LifecycleError("foreign event creation call")
            if type(event_cookie) is not int or not 0 < event_cookie < self._invalid_handle:
                self._state = "quarantined"
                return
            op.event_cookie = event_cookie
            if (event_cookie == self._handle or
                    any(other is not op and other.event_cookie == event_cookie
                        for other in self._operations.values()) or
                    self._state == "quarantined"):
                op.event_state = "unknown"
                op.event_create = None
                self._state = "quarantined"
                return
            op.event_state = "open"
            op.event_create = None

    def begin_api(self, token: Token, kind: str) -> ApiCall:
        if type(kind) is not str or kind not in ("submit", "cancel", "query", "wait"):
            raise ValueError("invalid API kind")
        with self._lock:
            op = self._operation_for(token)
            self._session_for(op.session)
            if self._state == "quarantined":
                raise LifecycleError("quarantined work cannot start another native call")
            if (op.event_state != "open" or op.event_create is not None or
                    op.event_close is not None or kind in op.active):
                raise LifecycleError("API call is already active")
            if kind == "submit":
                expected = "connecting" if op.kind == "connect" else "active"
                if self._state != expected or op.state != "reserved":
                    raise LifecycleError("submission is no longer permitted")
            else:
                if (not op.submit_returned or "submit" in op.active or
                        op.state != "pending"):
                    raise LifecycleError("submit must return pending first")
                if kind in ("query", "wait") and ("query" in op.active or "wait" in op.active):
                    raise LifecycleError("query or wait is already active")
                count = op.attempts.get(kind, 0)
                if count >= self.MAX_ATTEMPTS[kind]:
                    self._state = "quarantined"
                    raise CapacityError("API attempt budget exhausted")
                op.attempts[kind] = count + 1
            call = ApiCall(self._token("api").serial, token, kind,
                           self._handle, op.event_cookie, op.resources)
            op.active[kind] = call
            if kind == "submit":
                op.state = "submitting"
            return call

    def _terminal(self, op: Operation, result: str, count: int | None) -> None:
        op.state = "terminal"
        op.result = result
        op.completed_bytes = count
        op.cancel_needed = False
        current = self._session_for(op.session)
        if op.kind == "connect":
            if result != "success":
                # A client can attach while ConnectNamedPipe is cancelled.
                self._state = "quarantined"
            else:
                current.connected = True
        elif op.kind == "write" and result == "success" and count:
            frame = current.frames.get("write")
            if frame is None or frame.token is not op.frame or count > frame.total - frame.completed:
                self._state = "quarantined"
                raise LifecycleError("write completion exceeds its captured frame")
            frame.completed += count
        elif result != "success" or count == 0:
            self._retire()

    def finish_submit(self, call: ApiCall, result: str,
                      count: int | None = None) -> bool:
        """A true result requests cancellation after a pending submission."""
        with self._lock:
            op = self._owned_api(call)
            if call.kind != "submit":
                self._quarantine_error("active call sent to wrong submit handler")
            if type(result) is not str:
                self._quarantine_error("invalid submission result type")
            if op.state != "submitting":
                raise LifecycleError("submission result is no longer expected")
            if result == "pending":
                if count is not None:
                    self._quarantine_error("pending submission has no byte count")
                op.state = "pending"
            elif result in ("success", "pipe_connected"):
                if op.kind == "connect":
                    if count is not None:
                        self._quarantine_error("connect transfer count is undefined")
                elif (result == "pipe_connected" or type(count) is not int or
                      not 0 <= count <= op.requested):
                    self._quarantine_error("invalid immediate byte count")
                self._terminal(op, "success", count)
            elif result == "unknown" and count is None:
                self._state = "quarantined"
            else:
                self._quarantine_error("invalid submission outcome")
            op.submit_returned = True
            del op.active["submit"]
            return op.state == "pending" and op.cancel_needed

    def finish_followup(self, call: ApiCall, result: str,
                        evidence: Completion | None = None) -> None:
        with self._lock:
            op = self._owned_api(call)
            if call.kind == "submit":
                self._quarantine_error("active submit sent to wrong follow-up handler")
            if type(result) is not str:
                self._quarantine_error("invalid follow-up result type")
            if result == "unknown" and evidence is None:
                self._state = "quarantined"
            elif call.kind == "cancel":
                if evidence is not None or result not in ("requested", "no_match"):
                    self._quarantine_error("cancellation is not completion")
                op.cancel_needed = False
            elif call.kind == "wait":
                if evidence is not None or result not in ("signaled", "timeout"):
                    self._quarantine_error("wait is not completion")
            elif result == "pending":
                if evidence is not None:
                    self._quarantine_error("pending query has no terminal evidence")
            elif result in ("success", "cancelled"):
                if (type(evidence) is not Completion or evidence.call is not call or
                        type(evidence.handle) is not int or evidence.handle != call.handle or
                        type(evidence.event_cookie) is not int or
                        evidence.event_cookie != call.event_cookie or
                        evidence.event is not call.resources.event or
                        evidence.overlapped is not call.resources.overlapped or
                        evidence.result != result or type(evidence.error) is not int):
                    self._quarantine_error("completion evidence has a foreign identity")
                if result == "cancelled":
                    if evidence.error != 995 or evidence.transferred not in (None, 0):
                        self._quarantine_error("cancelled bytes are not publishable")
                elif evidence.error != 0:
                    self._quarantine_error("success cannot carry an error")
                elif op.kind == "connect":
                    if evidence.transferred is not None:
                        self._quarantine_error("connect transfer count is undefined")
                elif (type(evidence.transferred) is not int or
                      not 0 <= evidence.transferred <= op.requested):
                    self._quarantine_error("invalid completed byte count")
                self._terminal(op, result, evidence.transferred)
            else:
                self._quarantine_error("invalid query outcome")
            del op.active[call.kind]

    def abort_api(self, call: ApiCall) -> None:
        """Interrupted handoff never proves native completion."""
        with self._lock:
            op = self._api_for(call, call.kind)
            del op.active[call.kind]
            self._state = "quarantined"

    def abandon(self, token: Token) -> None:
        with self._lock:
            op = self._operation_for(token)
            if op.state != "reserved" or op.active or op.event_create is not None:
                raise LifecycleError("only unsubmitted work can be abandoned")
            op.state = "abandoned"
            op.consumed = True
            if op.kind == "connect":
                # A client can attach before the connect call is submitted.
                self._state = "quarantined"

    def begin_consumer(self, token: Token) -> Token:
        with self._lock:
            op = self._operation_for(token)
            self._session_for(op.session)
            if (self._state != "active" or op.kind != "read" or
                    op.state != "terminal" or op.result != "success" or
                    not op.completed_bytes or op.active or op.consumed or
                    op.consumer is not None):
                raise LifecycleError("read data is not publishable")
            op.consumer = self._token("consumer")
            return op.consumer

    def end_consumer(self, token: Token, consumer: Token) -> bool:
        with self._lock:
            op = self._operation_for(token)
            if op.consumer is not consumer:
                raise LifecycleError("invalid consumer token")
            live = (self._state == "active" and self._session is not None and
                    self._session.token is op.session)
            if live:
                frame = self._session.frames.get("read")
                if (frame is None or frame.token is not op.frame or
                        op.completed_bytes is None or
                        op.completed_bytes > frame.total - frame.completed):
                    self._state = "quarantined"
                    raise LifecycleError("read completion exceeds its captured frame")
                frame.completed += op.completed_bytes
            op.consumer = None
            op.consumed = True
            return live

    def abort_consumer(self, token: Token, consumer: Token) -> None:
        """Failed copy is never publishable and must be discarded explicitly."""
        with self._lock:
            op = self._operation_for(token)
            if op.consumer is not consumer:
                raise LifecycleError("invalid consumer token")
            op.consumer = None
            self._retire()

    def discard_read(self, token: Token) -> None:
        with self._lock:
            op = self._operation_for(token)
            if (op.kind != "read" or op.state not in ("terminal", "abandoned") or
                    op.active or op.consumer is not None):
                raise LifecycleError("read cannot be discarded yet")
            # Discarded bytes still advanced the stream; never parse a new prefix
            # on this session when successful bytes were not counted in the frame.
            if (not op.consumed and op.state == "terminal" and op.result == "success" and
                    op.completed_bytes and self._state == "active"):
                self._retire()
            op.consumed = True

    def is_live_read_frame(self, session: Token, frame: Token) -> bool:
        """Observation only; a queued callback additionally needs a publication lease."""
        with self._lock:
            record = self._session.frames.get("read") if self._session is not None else None
            return (self._state == "active" and self._session is not None and
                    self._session.token is session and record is not None and
                    record.token is frame)

    def begin_publication(self, session: Token, frame: Token) -> Token:
        """Reserve before scheduling; keep the lease until the callback returns."""
        with self._lock:
            current = self._session_for(session)
            record = current.frames.get("read")
            if (self._state != "active" or record is None or record.token is not frame or
                    not record.payload_declared or record.completed != record.total or
                    any(op.frame is frame for op in self._operations.values()) or
                    record.publication_started or current.publication is not None):
                raise LifecycleError("complete read frame is unavailable for publication")
            token = self._token("publication")
            record.publication_started = True
            current.publication = Publication(token, frame)
            return token

    def enter_publication(self, session: Token, token: Token) -> bool:
        """Atomically decide whether a queued callback may start its side effect."""
        with self._lock:
            current = self._session_for(session)
            pub = current.publication
            if pub is None or pub.token is not token or pub.entered:
                raise LifecycleError("stale or repeated publication callback")
            pub.entered = True
            return self._state == "active"

    def finish_publication(self, session: Token, token: Token,
                           completed: bool | None) -> None:
        """Complete only after callback return; an unknown outcome quarantines."""
        with self._lock:
            current = self._session_for(session)
            pub = current.publication
            if pub is None or pub.token is not token or not pub.entered:
                raise LifecycleError("publication callback has not entered")
            if completed is not True or self._state == "quarantined":
                self._state = "quarantined"
                return
            current.publication = None

    def abort_publication_handoff(self, session: Token, token: Token) -> None:
        """Unknown scheduling outcome keeps the session owned indefinitely."""
        with self._lock:
            current = self._session_for(session)
            if current.publication is None or current.publication.token is not token:
                raise LifecycleError("invalid publication handoff")
            self._state = "quarantined"

    def begin_event_close(self, token: Token) -> CapturedCall:
        with self._lock:
            op = self._operation_for(token)
            if (self._state == "quarantined" or op.state not in ("terminal", "abandoned") or
                    op.event_state != "open" or op.event_create is not None or
                    op.active or op.consumer is not None or not op.consumed or
                    op.event_close is not None):
                raise LifecycleError("event or buffer is still owned")
            op.event_close = self._capture("event-close", op.session, token, op.event_cookie)
            return op.event_close

    def finish_event_close(self, call: CapturedCall, evidence: CaptureEvidence) -> None:
        with self._lock:
            if type(call) is not CapturedCall or call.kind != "event-close":
                raise LifecycleError("invalid event close token")
            op = self._operation_for(call.operation)
            if (op.event_close is not call or call.handle != self._handle or
                    call.session is not op.session or call.event_cookie != op.event_cookie):
                raise LifecycleError("invalid event close token")
            closed = self._verify_capture(call, evidence)
            if closed is not True or self._state == "quarantined":
                self._state = "quarantined"
                return
            del self._operations[op.token.serial]

    def release_unallocated(self, token: Token) -> None:
        """Release only if event creation was never started and no I/O submitted."""
        with self._lock:
            op = self._operation_for(token)
            if (self._state == "quarantined" or op.state != "abandoned" or
                    op.event_state != "reserved" or op.event_create is not None or op.active):
                raise LifecycleError("event allocation cannot be ruled out")
            del self._operations[token.serial]

    def end_connect(self, session: Token, call: Token) -> None:
        with self._lock:
            current = self._session_for(session)
            if (current.connect_call is not call or
                    any(op.frame is call for op in self._operations.values())):
                raise LifecycleError("connect cleanup is still active")
            if not current.connected:
                self._state = "quarantined"
                return
            current.connect_call = None
            if self._state == "connecting":
                self._state = "verifying"

    def begin_verify(self, session: Token) -> CapturedCall:
        with self._lock:
            current = self._session_for(session)
            if self._state != "verifying" or current.verify_call is not None:
                raise LifecycleError("verification is unavailable")
            current.verify_call = self._capture("verify", session)
            return current.verify_call

    def finish_verify(self, call: CapturedCall, evidence: CaptureEvidence) -> bool:
        with self._lock:
            if type(call) is not CapturedCall or call.kind != "verify":
                raise LifecycleError("invalid verification token")
            current = self._session_for(call.session)
            if current.verify_call is not call or call.handle != self._handle:
                raise LifecycleError("invalid verification token")
            verified = self._verify_capture(call, evidence)
            current.verify_call = None
            if verified is None:
                self._state = "quarantined"
                return False
            if verified is not True:
                self._retire()
                return False
            if self._state == "verifying":
                self._state = "active"
                return True
            return False

    def end_frame(self, session: Token, frame: Token, kind: str) -> None:
        with self._lock:
            current = self._session_for(session)
            record = current.frames.get(kind)
            if (record is None or record.token is not frame or
                    any(op.frame is frame for op in self._operations.values())):
                raise LifecycleError("frame cleanup is still active")
            if current.publication is not None and current.publication.frame is frame:
                raise LifecycleError("publication callback still owns this frame")
            if self._state == "active" and (
                    not record.payload_declared or record.completed != record.total):
                raise LifecycleError("active frame is not complete")
            del current.frames[kind]

    def retire(self, session: Token) -> None:
        with self._lock:
            self._session_for(session)
            self._retire()

    def request_stop(self) -> None:
        with self._lock:
            self._stop = True
            if self._state == "empty":
                # No native acquisition has begun, so there is no handle to lose.
                self._state = "closed"
                self._owner._release_closed(self)
                return
            self._retire()

    def begin_disconnect(self, session: Token) -> CapturedCall:
        with self._lock:
            current = self._session_for(session)
            if (self._state != "retiring" or not current.connected or
                    current.connect_call is not None or current.verify_call is not None or
                    current.frames or current.publication is not None or self._operations or
                    self._disconnect is not None):
                raise LifecycleError("session or native I/O is still owned")
            self._disconnect = self._capture("disconnect", session)
            self._state = "disconnecting"
            return self._disconnect

    def finish_disconnect(self, call: CapturedCall, evidence: CaptureEvidence) -> None:
        with self._lock:
            if (type(call) is not CapturedCall or call.kind != "disconnect" or
                    self._state != "disconnecting" or self._disconnect is not call or
                    call.handle != self._handle or self._session is None or
                    call.session is not self._session.token):
                raise LifecycleError("invalid disconnect token")
            success = self._verify_capture(call, evidence)
            if success is not True:
                self._state = "quarantined"
                return
            self._disconnect = None
            self._session = None
            self._state = "idle"

    def begin_handle_close(self) -> CapturedCall:
        with self._lock:
            if (self._state != "idle" or not self._stop or self._handle is None or
                    self._session is not None or self._operations):
                raise LifecycleError("server handle cannot be closed")
            self._close = self._capture("handle-close", None)
            self._state = "closing"
            return self._close

    def finish_handle_close(self, call: CapturedCall, evidence: CaptureEvidence) -> None:
        with self._lock:
            if (type(call) is not CapturedCall or call.kind != "handle-close" or
                    self._state != "closing" or self._close is not call or
                    call.handle != self._handle):
                raise LifecycleError("invalid handle close token")
            success = self._verify_capture(call, evidence)
            if success is not True:
                self._state = "quarantined"
                return
            self._close = None
            self._handle = None
            self._state = "closed"
            self._owner._release_closed(self)
