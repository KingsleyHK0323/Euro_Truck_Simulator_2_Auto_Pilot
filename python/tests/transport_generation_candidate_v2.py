"""Fail-closed ownership model for Control.v1 generation retirement.

This is a pure Python candidate. It does not call Win32 APIs, own real handles,
or prove native OVERLAPPED completion. Synthetic handle cookies are identity
markers only.

Edited by: OpenAI-Codex_Responsible: Source_Code
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from threading import RLock
from typing import Hashable


class LifecycleError(RuntimeError):
    """Base error for rejected lifecycle operations."""


class OwnershipBusyError(LifecycleError):
    """An unresolved client or provider generation already owns the slot."""


class ResourceLimitError(LifecycleError):
    """A bounded operation, event, frame, or buffer credit is unavailable."""


class InvalidTransitionError(LifecycleError):
    """The requested operation is unsafe in the current state."""


class GenerationState(Enum):
    CONNECTING = "connecting"
    ACTIVE = "active"
    RETIRING = "retiring"
    UNKNOWN = "unknown"


class OperationState(Enum):
    RESERVED = "reserved"
    SUBMITTING = "submitting"
    PENDING = "pending"
    UNKNOWN = "unknown"
    TERMINAL = "terminal"
    ABANDONED = "abandoned"


class EventState(Enum):
    CREATING = "creating"
    OPEN = "open"
    CLOSING = "closing"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class ApiKind(Enum):
    SUBMIT = "submit"
    CANCEL = "cancel"
    WAIT = "wait"
    RESULT = "result"


class ApiOutcome(Enum):
    PENDING = "pending"
    TERMINAL = "terminal"
    CANCEL_REQUESTED = "cancel_requested"
    CANCEL_NO_MATCH = "cancel_no_match"
    WAIT_SIGNALED = "wait_signaled"
    WAIT_TIMEOUT = "wait_timeout"
    WAIT_FAILED = "wait_failed"
    UNKNOWN = "unknown"


class CompletionEvidence(Enum):
    SUCCESS = "success"
    # This means a later result query confirmed terminal cancellation (for
    # example, GetOverlappedResult reported ERROR_OPERATION_ABORTED).
    CANCELLED_TERMINAL = "cancelled_terminal"
    TERMINAL_ERROR = "terminal_error"


class RetirementResult(Enum):
    DRAINED = "drained"
    PENDING = "pending"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ProviderIdentity:
    namespace: str
    endpoint: str

    def __post_init__(self) -> None:
        if type(self.namespace) is not str or not self.namespace.strip():
            raise ValueError("provider namespace must be a nonempty string")
        if type(self.endpoint) is not str or not self.endpoint.strip():
            raise ValueError("provider endpoint must be a nonempty string")


@dataclass(frozen=True, slots=True)
class GenerationToken:
    identifier: int
    client_key: str
    provider_identity: ProviderIdentity | None


@dataclass(frozen=True, slots=True)
class FrameToken:
    identifier: int
    generation_id: int
    direction: str
    handle_cookie: Hashable
    handshake: bool


@dataclass(frozen=True, slots=True)
class OperationToken:
    identifier: int
    frame_id: int
    generation_id: int
    direction: str
    handle_cookie: Hashable
    buffer_bytes: int


@dataclass(frozen=True, slots=True)
class EventCreateCall:
    identifier: int
    operation_id: int


@dataclass(frozen=True, slots=True)
class ApiCall:
    identifier: int
    operation_id: int
    kind: ApiKind
    handle_cookie: Hashable


@dataclass(frozen=True, slots=True)
class ConsumerCall:
    identifier: int
    operation_id: int


@dataclass(frozen=True, slots=True)
class EventCloseCall:
    identifier: int
    operation_id: int


@dataclass(frozen=True, slots=True)
class HandleCloseCall:
    identifier: int
    generation_id: int
    handle_cookie: Hashable


@dataclass(frozen=True, slots=True)
class ResourceUsage:
    generation_records: int
    frame_records: int
    operation_records: int
    tracked_buffer_bytes: int
    event_slots: int
    quarantined_events: int


@dataclass(slots=True)
class _Generation:
    token: GenerationToken
    state: GenerationState = GenerationState.CONNECTING
    handle_cookie: Hashable | None = None
    connect_call: bool = False
    connect_no_handle: bool = False
    connect_result_unknown: bool = False
    frame_ids: set[int] = field(default_factory=set)
    operation_ids: set[int] = field(default_factory=set)
    handle_close_claimed: bool = False
    handle_close_call: HandleCloseCall | None = None


@dataclass(slots=True)
class _Frame:
    token: FrameToken
    operation_ids: set[int] = field(default_factory=set)


@dataclass(slots=True)
class _Operation:
    token: OperationToken
    state: OperationState = OperationState.RESERVED
    event_state: EventState = EventState.CREATING
    event_create_call: EventCreateCall | None = None
    api_call: ApiCall | None = None
    consumer_call: ConsumerCall | None = None
    consumer_done: bool = False
    was_submitted: bool = False
    cancel_attempted: bool = False


class GenerationCoordinator:
    """Single-interpreter model with bounded, fail-closed ownership credits."""

    READ_BUFFER_BYTES = 256
    WRITE_BUFFER_BYTES = 257

    def __init__(self, *, max_live_generations: int = 1,
                 max_operations: int = 2,
                 max_buffer_bytes: int = 513,
                 max_event_slots: int = 2) -> None:
        limits = (max_live_generations, max_operations, max_buffer_bytes,
                  max_event_slots)
        if any(type(value) is not int or value < 1 for value in limits):
            raise ValueError("resource limits must be positive integers")
        self._max_live_generations = max_live_generations
        self._max_operations = max_operations
        self._max_buffer_bytes = max_buffer_bytes
        self._max_event_slots = max_event_slots
        self._lock = RLock()
        self._next_generation = 1
        self._next_frame = 1
        self._next_operation = 1
        self._next_call = 1
        self._generations: dict[int, _Generation] = {}
        self._frames: dict[int, _Frame] = {}
        self._operations: dict[int, _Operation] = {}
        self._owners: dict[ProviderIdentity | None, int] = {}
        self._client_owners: dict[str, int] = {}
        self._quarantined_events: dict[int, str] = {}

    def reserve_generation(self, client_key: str,
                           identity: ProviderIdentity | None) -> GenerationToken:
        if type(client_key) is not str or not client_key:
            raise ValueError("client_key must be a nonempty string")
        if identity is not None and not isinstance(identity, ProviderIdentity):
            raise ValueError("identity must be canonical ProviderIdentity or None")
        with self._lock:
            if len(self._generations) >= self._max_live_generations:
                raise OwnershipBusyError("interpreter generation slot is occupied")
            existing_client = self._client_owners.get(client_key)
            if existing_client is not None:
                raise OwnershipBusyError("client has an unresolved generation")
            existing_owner = self._owners.get(identity)
            if existing_owner is not None:
                raise OwnershipBusyError("provider identity has an unresolved owner")
            token = GenerationToken(self._next_generation, client_key, identity)
            self._next_generation += 1
            self._generations[token.identifier] = _Generation(token)
            self._owners[identity] = token.identifier
            self._client_owners[client_key] = token.identifier
            return token

    def begin_connect_call(self, token: GenerationToken) -> None:
        with self._lock:
            record = self._generation(token)
            if (record.state is not GenerationState.CONNECTING or
                    record.connect_call or record.handle_cookie is not None):
                raise InvalidTransitionError("only one connect call may start")
            record.connect_call = True

    def finish_connect_call(self, token: GenerationToken, *,
                            handle_cookie: Hashable | None,
                            result_known: bool = True) -> bool:
        if type(result_known) is not bool:
            raise ValueError("result_known must be bool")
        if handle_cookie is not None:
            try:
                hash(handle_cookie)
            except TypeError as error:
                raise ValueError("handle_cookie must be immutable and hashable") from error
        with self._lock:
            record = self._generation(token)
            if not record.connect_call:
                raise InvalidTransitionError("connect call is not in flight")
            record.connect_call = False
            if not result_known:
                record.connect_result_unknown = True
                record.state = GenerationState.UNKNOWN
                return False
            if handle_cookie is None:
                record.connect_no_handle = True
                return False
            if record.handle_cookie is not None:
                record.state = GenerationState.UNKNOWN
                record.connect_result_unknown = True
                return False
            record.handle_cookie = handle_cookie
            # A handle returned after retirement belongs to the old generation
            # and must be closed there; it is never published to a new owner.
            return record.state is GenerationState.CONNECTING

    def activate(self, token: GenerationToken) -> None:
        with self._lock:
            record = self._generation(token)
            if (record.state is not GenerationState.CONNECTING or
                    record.handle_cookie is None or record.connect_call or
                    record.connect_no_handle or record.connect_result_unknown):
                raise InvalidTransitionError("generation is not ready to activate")
            if record.frame_ids or record.operation_ids:
                raise InvalidTransitionError("handshake work must retire before activation")
            record.state = GenerationState.ACTIVE

    def begin_frame(self, token: GenerationToken, direction: str, *,
                    handshake: bool = False) -> FrameToken:
        if direction not in ("read", "write"):
            raise ValueError("direction must be read or write")
        if type(handshake) is not bool:
            raise ValueError("handshake must be bool")
        with self._lock:
            generation = self._generation(token)
            allowed = generation.state is GenerationState.ACTIVE
            allowed = allowed or (
                handshake and generation.state is GenerationState.CONNECTING
            )
            if not allowed or generation.handle_cookie is None:
                raise InvalidTransitionError("frame requires a usable generation")
            for frame_id in generation.frame_ids:
                if self._frames[frame_id].token.direction == direction:
                    raise ResourceLimitError("one frame per direction may be active")
            frame_token = FrameToken(
                self._next_frame, token.identifier, direction,
                generation.handle_cookie, handshake)
            self._next_frame += 1
            self._frames[frame_token.identifier] = _Frame(frame_token)
            generation.frame_ids.add(frame_token.identifier)
            return frame_token

    def reserve_operation(self, frame_token: FrameToken,
                          buffer_bytes: int) -> OperationToken:
        if type(buffer_bytes) is not int or buffer_bytes < 0:
            raise ValueError("buffer_bytes must be a nonnegative integer")
        with self._lock:
            frame = self._frame(frame_token)
            generation = self._generations[frame_token.generation_id]
            if frame.operation_ids:
                raise ResourceLimitError("a frame may have only one active chunk")
            allowed = generation.state is GenerationState.ACTIVE
            allowed = allowed or (
                frame_token.handshake and
                generation.state is GenerationState.CONNECTING
            )
            if not allowed:
                raise InvalidTransitionError("retiring generations cannot reserve I/O")
            limit = (self.READ_BUFFER_BYTES if frame_token.direction == "read"
                     else self.WRITE_BUFFER_BYTES)
            if buffer_bytes > limit:
                raise ResourceLimitError("buffer exceeds its direction limit")
            if len(self._operations) >= self._max_operations:
                raise ResourceLimitError("operation-record limit reached")
            if self._direction_is_occupied(frame_token.direction):
                raise ResourceLimitError("direction slot is pending or quarantined")
            if self._event_slots() >= self._max_event_slots:
                raise ResourceLimitError("event-slot limit reached")
            used = sum(item.token.buffer_bytes for item in self._operations.values())
            if used + buffer_bytes > self._max_buffer_bytes:
                raise ResourceLimitError("tracked buffer-byte limit reached")
            token = OperationToken(
                self._next_operation, frame_token.identifier,
                frame_token.generation_id, frame_token.direction,
                frame_token.handle_cookie, buffer_bytes)
            self._next_operation += 1
            operation = _Operation(
                token, consumer_done=(frame_token.direction == "write"))
            self._operations[token.identifier] = operation
            frame.operation_ids.add(token.identifier)
            generation.operation_ids.add(token.identifier)
            return token

    def begin_event_create(self, token: OperationToken) -> EventCreateCall:
        with self._lock:
            operation = self._operation(token)
            if operation.event_state is not EventState.CREATING or operation.event_create_call:
                raise InvalidTransitionError("event creation is not available")
            call = EventCreateCall(self._take_call_id(), token.identifier)
            operation.event_create_call = call
            return call

    def finish_event_create(self, call: EventCreateCall, *,
                            succeeded: bool | None) -> None:
        if succeeded is not None and type(succeeded) is not bool:
            raise ValueError("succeeded must be bool or None")
        with self._lock:
            operation = self._event_create_operation(call)
            operation.event_create_call = None
            operation.event_state = (
                EventState.OPEN if succeeded is True else
                EventState.CLOSED if succeeded is False else EventState.UNKNOWN
            )

    def begin_api(self, token: OperationToken, kind: ApiKind) -> ApiCall:
        if not isinstance(kind, ApiKind):
            raise ValueError("kind must be ApiKind")
        with self._lock:
            operation = self._operation(token)
            if operation.api_call is not None or operation.event_create_call is not None:
                raise InvalidTransitionError("another operation API call is active")
            generation = self._generations[token.generation_id]
            if kind is ApiKind.SUBMIT:
                allowed = operation.state is OperationState.RESERVED
                allowed = allowed and operation.event_state is EventState.OPEN
                allowed = allowed and (
                    generation.state is GenerationState.ACTIVE or
                    (token.frame_id in generation.frame_ids and
                     self._frames[token.frame_id].token.handshake and
                     generation.state is GenerationState.CONNECTING)
                )
                if not allowed:
                    raise InvalidTransitionError("submission is no longer permitted")
                operation.state = OperationState.SUBMITTING
                operation.was_submitted = True
            elif kind in (ApiKind.CANCEL, ApiKind.WAIT, ApiKind.RESULT):
                if (not operation.was_submitted or operation.state not in
                        (OperationState.PENDING, OperationState.UNKNOWN)):
                    raise InvalidTransitionError("operation has no pending native request")
            call = ApiCall(
                self._take_call_id(), token.identifier, kind, token.handle_cookie)
            operation.api_call = call
            return call

    def finish_api(self, call: ApiCall, outcome: ApiOutcome, *,
                   evidence: CompletionEvidence | None = None) -> None:
        if not isinstance(outcome, ApiOutcome):
            raise ValueError("outcome must be ApiOutcome")
        if evidence is not None and not isinstance(evidence, CompletionEvidence):
            raise ValueError("evidence must be CompletionEvidence or None")
        with self._lock:
            operation = self._api_operation(call)
            kind = call.kind
            if outcome is ApiOutcome.UNKNOWN:
                operation.state = OperationState.UNKNOWN
            elif kind is ApiKind.SUBMIT:
                if outcome is ApiOutcome.PENDING:
                    self._require_no_evidence(evidence)
                    operation.state = OperationState.PENDING
                elif outcome is ApiOutcome.TERMINAL:
                    operation.state = self._terminal_state(evidence)
                else:
                    raise InvalidTransitionError("submit returned an invalid outcome")
            elif kind is ApiKind.CANCEL:
                self._require_no_evidence(evidence)
                if outcome not in (ApiOutcome.CANCEL_REQUESTED,
                                   ApiOutcome.CANCEL_NO_MATCH):
                    raise InvalidTransitionError("cancel result is not completion evidence")
                operation.cancel_attempted = True
                # CancelIoEx success and ERROR_NOT_FOUND are both requests/results,
                # never proof that the OVERLAPPED operation has terminated.
                if operation.state is OperationState.UNKNOWN:
                    operation.state = OperationState.UNKNOWN
            elif kind is ApiKind.WAIT:
                self._require_no_evidence(evidence)
                if outcome in (ApiOutcome.WAIT_SIGNALED, ApiOutcome.WAIT_TIMEOUT):
                    if operation.state is OperationState.UNKNOWN:
                        operation.state = OperationState.UNKNOWN
                elif outcome is ApiOutcome.WAIT_FAILED:
                    operation.state = OperationState.UNKNOWN
                else:
                    raise InvalidTransitionError("wait result is not completion evidence")
            else:
                if outcome is ApiOutcome.PENDING:
                    self._require_no_evidence(evidence)
                    operation.state = OperationState.PENDING
                elif outcome is ApiOutcome.TERMINAL:
                    operation.state = self._terminal_state(evidence)
                else:
                    raise InvalidTransitionError("result query returned an invalid outcome")
            operation.api_call = None
            self._maybe_release(operation)

    def abort_api(self, call: ApiCall) -> None:
        """Record a Python/FFI exception as UNKNOWN after the call unwinds."""
        with self._lock:
            operation = self._api_operation(call)
            operation.state = OperationState.UNKNOWN
            operation.api_call = None

    def begin_consumer(self, token: OperationToken) -> ConsumerCall:
        with self._lock:
            operation = self._operation(token)
            if (token.direction != "read" or
                    operation.state is not OperationState.TERMINAL or
                    operation.api_call is not None or operation.consumer_done or
                    operation.consumer_call is not None):
                raise InvalidTransitionError("read buffer is not ready for copying")
            call = ConsumerCall(self._take_call_id(), token.identifier)
            operation.consumer_call = call
            return call

    def finish_consumer(self, call: ConsumerCall) -> None:
        with self._lock:
            operation = self._consumer_operation(call)
            operation.consumer_call = None
            operation.consumer_done = True
            self._maybe_release(operation)

    def abort_consumer(self, call: ConsumerCall) -> None:
        """Keep the buffer and quota when a Python consumer exits unexpectedly."""
        with self._lock:
            operation = self._consumer_operation(call)
            operation.consumer_call = None

    def abandon_unsubmitted(self, token: OperationToken) -> None:
        with self._lock:
            operation = self._operation(token)
            if (operation.state is not OperationState.RESERVED or
                    operation.was_submitted or operation.api_call is not None or
                    operation.event_create_call is not None or
                    operation.event_state in (EventState.CREATING, EventState.CLOSING)):
                raise InvalidTransitionError("only an unsubmitted operation can be abandoned")
            operation.state = OperationState.ABANDONED
            operation.consumer_done = True
            self._maybe_release(operation)

    def begin_event_close(self, token: OperationToken) -> EventCloseCall:
        with self._lock:
            operation = self._operation(token)
            eligible = operation.state in (
                OperationState.TERMINAL, OperationState.ABANDONED
            )
            if (not eligible or not operation.consumer_done or
                    operation.api_call is not None or
                    operation.consumer_call is not None or
                    operation.event_state is not EventState.OPEN):
                raise InvalidTransitionError("event close is not safe or was already attempted")
            call = EventCloseCall(self._take_call_id(), token.identifier)
            operation.event_state = EventState.CLOSING
            # This reference keeps operation and event quota until the close call returns.
            operation.api_call = ApiCall(
                call.identifier, token.identifier, ApiKind.RESULT,
                token.handle_cookie)
            return call

    def finish_event_close(self, call: EventCloseCall, *,
                           succeeded: bool | None) -> None:
        if succeeded is not None and type(succeeded) is not bool:
            raise ValueError("succeeded must be bool or None")
        with self._lock:
            operation = self._event_close_operation(call)
            operation.api_call = None
            operation.event_state = (
                EventState.CLOSED if succeeded is True else EventState.UNKNOWN
            )
            self._maybe_release(operation)

    def begin_retirement(self, token: GenerationToken) -> RetirementResult:
        with self._lock:
            generation = self._generation(token)
            if generation.state in (GenerationState.CONNECTING, GenerationState.ACTIVE):
                generation.state = GenerationState.RETIRING
            return self._retirement_result(generation)

    def finish_no_handle_retirement(self, token: GenerationToken) -> RetirementResult:
        with self._lock:
            generation = self._generation(token)
            if (generation.state is not GenerationState.RETIRING or
                    not generation.connect_no_handle or generation.connect_call or
                    generation.frame_ids or generation.operation_ids):
                raise InvalidTransitionError("no-handle retirement is not established")
            self._remove_generation(generation)
            return RetirementResult.DRAINED

    def begin_handle_close(self, token: GenerationToken) -> HandleCloseCall:
        with self._lock:
            generation = self._generation(token)
            if (generation.state is not GenerationState.RETIRING or
                    generation.handle_cookie is None or generation.connect_call or
                    generation.frame_ids or generation.operation_ids or
                    generation.handle_close_claimed):
                raise InvalidTransitionError("handle is still owned or close was attempted")
            call = HandleCloseCall(
                self._take_call_id(), token.identifier, generation.handle_cookie)
            generation.handle_close_claimed = True
            generation.handle_close_call = call
            return call

    def finish_handle_close(self, call: HandleCloseCall, *,
                            succeeded: bool | None) -> RetirementResult:
        if succeeded is not None and type(succeeded) is not bool:
            raise ValueError("succeeded must be bool or None")
        with self._lock:
            generation = self._handle_close_generation(call)
            generation.handle_close_call = None
            if succeeded is True:
                self._remove_generation(generation)
                return RetirementResult.DRAINED
            generation.state = GenerationState.UNKNOWN
            return RetirementResult.UNKNOWN

    def release_frame(self, token: FrameToken) -> None:
        with self._lock:
            frame = self._frame(token)
            if frame.operation_ids:
                raise InvalidTransitionError("frame still owns an operation")
            del self._frames[token.identifier]
            self._generations[token.generation_id].frame_ids.remove(token.identifier)

    def generation_state(self, token: GenerationToken) -> GenerationState:
        with self._lock:
            return self._generation(token).state

    def operation_state(self, token: OperationToken) -> OperationState:
        with self._lock:
            return self._operation(token).state

    def retirement_result(self, token: GenerationToken) -> RetirementResult:
        with self._lock:
            return self._retirement_result(self._generation(token))

    def usage(self) -> ResourceUsage:
        with self._lock:
            return ResourceUsage(
                generation_records=len(self._generations),
                frame_records=len(self._frames),
                operation_records=len(self._operations),
                tracked_buffer_bytes=sum(
                    operation.token.buffer_bytes
                    for operation in self._operations.values()
                ),
                event_slots=self._event_slots(),
                quarantined_events=len(self._quarantined_events),
            )

    def _direction_is_occupied(self, direction: str) -> bool:
        if direction in self._quarantined_events.values():
            return True
        return any(
            operation.token.direction == direction
            for operation in self._operations.values()
        )

    def _event_slots(self) -> int:
        active = sum(
            operation.event_state is not EventState.CLOSED
            for operation in self._operations.values()
        )
        return active + len(self._quarantined_events)

    def _maybe_release(self, operation: _Operation) -> None:
        releasable_state = operation.state in (
            OperationState.TERMINAL, OperationState.ABANDONED
        )
        if (not releasable_state or operation.api_call is not None or
                operation.event_create_call is not None or
                operation.consumer_call is not None or not operation.consumer_done or
                operation.event_state not in (EventState.CLOSED, EventState.UNKNOWN)):
            return
        token = operation.token
        if operation.event_state is EventState.UNKNOWN:
            self._quarantined_events[token.identifier] = token.direction
        del self._operations[token.identifier]
        self._frames[token.frame_id].operation_ids.remove(token.identifier)
        self._generations[token.generation_id].operation_ids.remove(token.identifier)

    def _retirement_result(self, generation: _Generation) -> RetirementResult:
        if generation.state is GenerationState.UNKNOWN or generation.connect_result_unknown:
            return RetirementResult.UNKNOWN
        if any(self._operations[item].state is OperationState.UNKNOWN
               for item in generation.operation_ids):
            return RetirementResult.UNKNOWN
        if (generation.state is not GenerationState.RETIRING or
                generation.connect_call or generation.frame_ids or
                generation.operation_ids or generation.handle_close_call is not None):
            return RetirementResult.PENDING
        return RetirementResult.PENDING

    def _remove_generation(self, generation: _Generation) -> None:
        token = generation.token
        if generation.frame_ids or generation.operation_ids or generation.connect_call:
            raise InvalidTransitionError("generation still owns work")
        if self._owners.get(token.provider_identity) == token.identifier:
            self._owners.pop(token.provider_identity)
        if self._client_owners.get(token.client_key) == token.identifier:
            self._client_owners.pop(token.client_key)
        self._generations.pop(token.identifier)

    def _terminal_state(self, evidence: CompletionEvidence | None) -> OperationState:
        if evidence is None:
            raise InvalidTransitionError("terminal result requires explicit evidence")
        return OperationState.TERMINAL

    @staticmethod
    def _require_no_evidence(evidence: CompletionEvidence | None) -> None:
        if evidence is not None:
            raise InvalidTransitionError("nonterminal result cannot carry terminal evidence")

    def _generation(self, token: GenerationToken) -> _Generation:
        record = self._generations.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("generation token is stale or foreign")
        return record

    def _frame(self, token: FrameToken) -> _Frame:
        record = self._frames.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("frame token is stale or foreign")
        return record

    def _operation(self, token: OperationToken) -> _Operation:
        record = self._operations.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("operation token is retired or foreign")
        return record

    def _event_create_operation(self, call: EventCreateCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if operation is None or operation.event_create_call is not call:
            raise InvalidTransitionError("event-create call is stale or foreign")
        return operation

    def _api_operation(self, call: ApiCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if operation is None or operation.api_call is not call:
            raise InvalidTransitionError("operation API call is stale or foreign")
        return operation

    def _consumer_operation(self, call: ConsumerCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if operation is None or operation.consumer_call is not call:
            raise InvalidTransitionError("consumer call is stale or foreign")
        return operation

    def _event_close_operation(self, call: EventCloseCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if (operation is None or operation.api_call is None or
                operation.api_call.identifier != call.identifier or
                operation.event_state is not EventState.CLOSING):
            raise InvalidTransitionError("event-close call is stale or foreign")
        return operation

    def _handle_close_generation(self, call: HandleCloseCall) -> _Generation:
        generation = self._generations.get(call.generation_id)
        if (generation is None or generation.handle_close_call is not call or
                generation.handle_cookie != call.handle_cookie):
            raise InvalidTransitionError("handle-close call is stale or foreign")
        return generation

    def _take_call_id(self) -> int:
        identifier = self._next_call
        self._next_call += 1
        return identifier
