"""Synthetic UI.v1 named-pipe server lifetime research; not production code.

The model never calls Win32. One captured server handle can be reused only
after a connected session is fully retired and DisconnectNamedPipe succeeds.
Results and resource identities are synthetic claims from a trusted adapter.
The model does not prove actual Windows completion, peer identity, interpreter
shutdown, or that a late write had no effect on its old client.

Unknown outcomes quarantine the whole server rather than assume completion.
Quota accounts for represented buffers and records, not total process memory.
A blocked native call has no hard time limit and can hold resources forever.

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
    event: object
    overlapped: object
    result: str
    error: int
    transferred: int | None


@dataclass(slots=True)
class Session:
    token: Token
    connect_call: Token | None
    connected: bool = False
    verify_call: Token | None = None
    frames: dict[str, Token] = field(default_factory=dict)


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
    event_create: EventCreateCall | None = None
    active: dict[str, ApiCall] = field(default_factory=dict)
    submit_returned: bool = False
    cancel_needed: bool = False
    attempts: dict[str, int] = field(default_factory=dict)
    result: str | None = None
    completed_bytes: int | None = None
    consumer: Token | None = None
    consumed: bool = False
    event_close: Token | None = None


class ServerBroker:
    """One broker, one server handle, and at most one session at a time."""

    MAX_FRAME = 65_536
    MAX_TRANSFER = MAX_FRAME + 4
    MAX_BUFFER_BYTES = MAX_TRANSFER + MAX_TRANSFER + 1
    MAX_OPERATIONS = 2
    MAX_ATTEMPTS = {"cancel": 2, "query": 8, "wait": 8}
    MAX_COUNTER = (1 << 64) - 1

    def __init__(self) -> None:
        self._lock = RLock()
        self._counter = 0
        self._state = "empty"
        self._handle: int | None = None
        self._create: Token | None = None
        self._close: Token | None = None
        self._disconnect: Token | None = None
        self._session: Session | None = None
        self._operations: dict[int, Operation] = {}
        self._stop = False

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def usage(self) -> tuple[int, int, int]:
        """Session count, operation count, and represented buffer allocation."""
        with self._lock:
            return (int(self._session is not None), len(self._operations),
                    sum(op.charged for op in self._operations.values()))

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
                call.resources is not op.resources):
            raise LifecycleError("stale or foreign API call")
        return op

    def _retire(self) -> None:
        if self._state in ("connecting", "verifying", "active"):
            self._state = "retiring"
        for op in self._operations.values():
            if op.state in ("submitting", "pending"):
                op.cancel_needed = True

    def begin_create(self) -> Token:
        with self._lock:
            if self._state != "empty":
                raise LifecycleError("server creation is unavailable")
            self._create = self._token("create")
            self._state = "creating"
            return self._create

    def finish_create(self, call: Token, handle: int | None) -> None:
        with self._lock:
            if self._state != "creating" or self._create is not call:
                raise LifecycleError("invalid create call")
            if type(handle) is not int or not 0 < handle <= self.MAX_COUNTER:
                self._state = "quarantined"
                return
            self._handle = handle
            self._create = None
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

    def begin_frame(self, session: Token, kind: str) -> Token:
        if type(kind) is not str or kind not in ("read", "write"):
            raise ValueError("frame must be read or write")
        with self._lock:
            current = self._session_for(session)
            if self._state != "active" or kind in current.frames:
                raise LifecycleError("frame is unavailable")
            frame = self._token(kind + "-frame")
            current.frames[kind] = frame
            return frame

    def reserve_io(self, session: Token, frame: Token, kind: str, size: int) -> Token:
        if type(kind) is not str or kind not in ("read", "write"):
            raise ValueError("I/O must be read or write")
        if type(size) is not int or not 1 <= size <= self.MAX_TRANSFER:
            raise ValueError("transfer exceeds bounded frame size")
        with self._lock:
            current = self._session_for(session)
            if self._state != "active" or current.frames.get(kind) is not frame:
                raise LifecycleError("frame does not own this direction")
            return self._reserve(session, frame, kind, size)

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

    def finish_event_create(self, call: EventCreateCall, created: bool | None) -> None:
        with self._lock:
            if type(call) is not EventCreateCall:
                raise LifecycleError("invalid event creation token")
            op = self._operation_for(call.operation)
            if (op.event_create is not call or call.handle != self._handle or
                    call.resources is not op.resources):
                raise LifecycleError("foreign event creation call")
            if created is not True or self._state == "quarantined":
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
                           self._handle, op.resources)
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
        elif result != "success" or count == 0:
            self._retire()

    def finish_submit(self, call: ApiCall, result: str,
                      count: int | None = None) -> bool:
        """A true result requests cancellation after a pending submission."""
        if type(result) is not str:
            raise ValueError("invalid submission result")
        with self._lock:
            op = self._api_for(call, "submit")
            if op.state != "submitting":
                raise LifecycleError("submission result is no longer expected")
            if result == "pending":
                if count is not None:
                    raise LifecycleError("pending submission has no byte count")
                op.state = "pending"
            elif result in ("success", "pipe_connected"):
                if op.kind == "connect":
                    if count is not None:
                        raise LifecycleError("connect transfer count is undefined")
                elif (result == "pipe_connected" or type(count) is not int or
                      not 0 <= count <= op.requested):
                    raise LifecycleError("invalid immediate byte count")
                self._terminal(op, "success", count)
            elif result == "unknown" and count is None:
                self._state = "quarantined"
            else:
                raise LifecycleError("invalid submission outcome")
            op.submit_returned = True
            del op.active["submit"]
            return op.state == "pending" and op.cancel_needed

    def finish_followup(self, call: ApiCall, result: str,
                        evidence: Completion | None = None) -> None:
        if type(call) is not ApiCall or type(result) is not str:
            raise ValueError("invalid follow-up result")
        with self._lock:
            op = self._api_for(call, call.kind)
            if call.kind == "submit":
                raise LifecycleError("use finish_submit")
            if result == "unknown" and evidence is None:
                self._state = "quarantined"
            elif call.kind == "cancel":
                if evidence is not None or result not in ("requested", "no_match"):
                    raise LifecycleError("cancellation is not completion")
                op.cancel_needed = False
            elif call.kind == "wait":
                if evidence is not None or result not in ("signaled", "timeout"):
                    raise LifecycleError("wait is not completion")
            elif result == "pending":
                if evidence is not None:
                    raise LifecycleError("pending query has no terminal evidence")
            elif result in ("success", "cancelled"):
                if (type(evidence) is not Completion or evidence.call is not call or
                        evidence.handle != call.handle or
                        evidence.event is not call.resources.event or
                        evidence.overlapped is not call.resources.overlapped or
                        evidence.result != result or type(evidence.error) is not int):
                    raise LifecycleError("completion evidence has a foreign identity")
                if result == "cancelled":
                    if evidence.error != 995 or evidence.transferred not in (None, 0):
                        raise LifecycleError("cancelled bytes are not publishable")
                elif evidence.error != 0:
                    raise LifecycleError("success cannot carry an error")
                elif op.kind == "connect":
                    if evidence.transferred is not None:
                        raise LifecycleError("connect transfer count is undefined")
                elif (type(evidence.transferred) is not int or
                      not 0 <= evidence.transferred <= op.requested):
                    raise LifecycleError("invalid completed byte count")
                self._terminal(op, result, evidence.transferred)
            else:
                raise LifecycleError("invalid query outcome")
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
            op.consumer = None
            op.consumed = True
            return (self._state == "active" and self._session is not None and
                    self._session.token is op.session)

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
            op.consumed = True

    def is_live_read_frame(self, session: Token, frame: Token) -> bool:
        """Check immediately before publication; it cannot retract an active callback."""
        with self._lock:
            return (self._state == "active" and self._session is not None and
                    self._session.token is session and
                    self._session.frames.get("read") is frame)

    def begin_event_close(self, token: Token) -> Token:
        with self._lock:
            op = self._operation_for(token)
            if (self._state == "quarantined" or op.state not in ("terminal", "abandoned") or
                    op.event_state != "open" or op.event_create is not None or
                    op.active or op.consumer is not None or not op.consumed or
                    op.event_close is not None):
                raise LifecycleError("event or buffer is still owned")
            op.event_close = self._token("event-close")
            return op.event_close

    def finish_event_close(self, token: Token, call: Token, closed: bool | None) -> None:
        with self._lock:
            op = self._operation_for(token)
            if op.event_close is not call:
                raise LifecycleError("invalid event close token")
            if closed is not True or self._state == "quarantined":
                self._state = "quarantined"
                return
            del self._operations[token.serial]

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

    def begin_verify(self, session: Token) -> Token:
        with self._lock:
            current = self._session_for(session)
            if self._state != "verifying" or current.verify_call is not None:
                raise LifecycleError("verification is unavailable")
            current.verify_call = self._token("verify")
            return current.verify_call

    def finish_verify(self, session: Token, call: Token, verified: bool | None) -> bool:
        with self._lock:
            current = self._session_for(session)
            if current.verify_call is not call:
                raise LifecycleError("invalid verification token")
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
            if (current.frames.get(kind) is not frame or
                    any(op.frame is frame for op in self._operations.values())):
                raise LifecycleError("frame cleanup is still active")
            del current.frames[kind]

    def retire(self, session: Token) -> None:
        with self._lock:
            self._session_for(session)
            self._retire()

    def request_stop(self) -> None:
        with self._lock:
            self._stop = True
            self._retire()

    def begin_disconnect(self, session: Token) -> Token:
        with self._lock:
            current = self._session_for(session)
            if (self._state != "retiring" or not current.connected or
                    current.connect_call is not None or current.verify_call is not None or
                    current.frames or self._operations or self._disconnect is not None):
                raise LifecycleError("session or native I/O is still owned")
            self._disconnect = self._token("disconnect")
            self._state = "disconnecting"
            return self._disconnect

    def finish_disconnect(self, call: Token, success: bool | None) -> None:
        with self._lock:
            if self._state != "disconnecting" or self._disconnect is not call:
                raise LifecycleError("invalid disconnect token")
            if success is not True:
                self._state = "quarantined"
                return
            self._disconnect = None
            self._session = None
            self._state = "idle"

    def begin_handle_close(self) -> Token:
        with self._lock:
            if (self._state != "idle" or not self._stop or self._handle is None or
                    self._session is not None or self._operations):
                raise LifecycleError("server handle cannot be closed")
            self._close = self._token("handle-close")
            self._state = "closing"
            return self._close

    def finish_handle_close(self, call: Token, success: bool | None) -> None:
        with self._lock:
            if self._state != "closing" or self._close is not call:
                raise LifecycleError("invalid handle close token")
            if success is not True:
                self._state = "quarantined"
                return
            self._close = None
            self._handle = None
            self._state = "closed"
