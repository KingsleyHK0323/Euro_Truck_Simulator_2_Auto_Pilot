"""Pure-data transport generation candidate; not integrated with ControlClient.

This model tracks ownership and retirement credits. It never calls Windows APIs
and cannot prove that a real OVERLAPPED operation has completed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from threading import RLock
from typing import Hashable


class GenerationError(RuntimeError):
    """Base error for invalid candidate lifecycle operations."""


class GenerationBusyError(GenerationError):
    """A client, interpreter, or provider identity already has an owner."""


class ResourceLimitError(GenerationError):
    """A tracked-resource limit would be exceeded before native submission."""


class InvalidTransitionError(GenerationError):
    """A requested transition is not safe from the current state."""


class GenerationState(Enum):
    CONNECTING = "connecting"
    ACTIVE = "active"
    CLOSING = "closing"
    UNKNOWN = "unknown"
    DRAINED = "drained"


class OperationState(Enum):
    RESERVED = "reserved"
    PENDING = "pending"
    UNKNOWN = "unknown"
    TERMINAL = "terminal"


class EventState(Enum):
    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class CompletionEvidence(Enum):
    SUCCESS = "success"
    CANCELLED = "cancelled"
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


@dataclass(frozen=True, slots=True)
class OperationToken:
    identifier: int
    frame_id: int
    generation_id: int
    direction: str
    handle_cookie: Hashable
    buffer_bytes: int


@dataclass(frozen=True, slots=True)
class ResourceUsage:
    operation_records: int
    tracked_buffer_bytes: int
    event_slots: int
    quarantined_events: int
    live_generations: int


@dataclass(slots=True)
class _GenerationRecord:
    token: GenerationToken
    state: GenerationState = GenerationState.CONNECTING
    handle_cookie: Hashable | None = None
    connect_calls: int = 0
    frame_ids: set[int] = field(default_factory=set)
    operation_ids: set[int] = field(default_factory=set)
    handle_close_attempted: bool = False
    handle_close_unknown: bool = False


@dataclass(slots=True)
class _FrameRecord:
    token: FrameToken
    handshake: bool


@dataclass(slots=True)
class _OperationRecord:
    token: OperationToken
    state: OperationState = OperationState.RESERVED
    event_state: EventState = EventState.OPEN
    api_calls: int = 0
    consumer_done: bool = False
    cancel_requested: bool = False


class GenerationCoordinator:
    """Thread-safe, in-memory model for generation and resource accounting."""

    def __init__(self, *, max_live_generations: int = 1,
                 max_operations: int = 2,
                 max_buffer_bytes: int = 513,
                 max_event_slots: int = 2,
                 max_operations_per_generation: int = 2) -> None:
        limits = (max_live_generations, max_operations, max_buffer_bytes,
                  max_event_slots, max_operations_per_generation)
        if any(type(value) is not int or value < 1 for value in limits):
            raise ValueError("all resource limits must be positive integers")
        self._max_live_generations = max_live_generations
        self._max_operations = max_operations
        self._max_buffer_bytes = max_buffer_bytes
        self._max_event_slots = max_event_slots
        self._max_operations_per_generation = max_operations_per_generation
        self._lock = RLock()
        self._next_generation = 1
        self._next_frame = 1
        self._next_operation = 1
        self._generations: dict[int, _GenerationRecord] = {}
        self._frames: dict[int, _FrameRecord] = {}
        self._operations: dict[int, _OperationRecord] = {}
        self._owners: dict[ProviderIdentity | None, int] = {}
        self._client_owners: dict[str, int] = {}
        self._quarantined_events: set[int] = set()

    def reserve_generation(self, client_key: str,
                           identity: ProviderIdentity | None) -> GenerationToken:
        if type(client_key) is not str or not client_key:
            raise ValueError("client_key must be a nonempty string")
        with self._lock:
            live = sum(record.state is not GenerationState.DRAINED
                       for record in self._generations.values())
            if live >= self._max_live_generations:
                raise GenerationBusyError("interpreter generation cap is occupied")
            client_id = self._client_owners.get(client_key)
            if client_id is not None and self._generations[client_id].state is not GenerationState.DRAINED:
                raise GenerationBusyError("client already has an unresolved generation")
            owner_id = self._owners.get(identity)
            if owner_id is not None and self._generations[owner_id].state is not GenerationState.DRAINED:
                raise GenerationBusyError("provider identity already has an unresolved owner")
            token = GenerationToken(self._next_generation, client_key, identity)
            self._next_generation += 1
            self._generations[token.identifier] = _GenerationRecord(token)
            self._owners[identity] = token.identifier
            self._client_owners[client_key] = token.identifier
            return token

    def begin_connect_call(self, token: GenerationToken) -> None:
        with self._lock:
            record = self._generation(token)
            if record.state is not GenerationState.CONNECTING:
                raise InvalidTransitionError("connect call requires CONNECTING state")
            record.connect_calls += 1

    def bind_handle(self, token: GenerationToken, handle_cookie: Hashable) -> bool:
        try:
            hash(handle_cookie)
        except TypeError as error:
            raise ValueError("handle_cookie must be immutable and hashable") from error
        if handle_cookie is None:
            raise ValueError("handle_cookie cannot be None")
        with self._lock:
            record = self._generation(token)
            if record.state not in (GenerationState.CONNECTING, GenerationState.CLOSING):
                raise InvalidTransitionError("handle can only bind to CONNECTING or CLOSING")
            if record.handle_cookie is not None:
                raise InvalidTransitionError("generation already owns a handle cookie")
            record.handle_cookie = handle_cookie
            return record.state is GenerationState.CONNECTING

    def end_connect_call(self, token: GenerationToken) -> None:
        with self._lock:
            record = self._generation(token)
            if record.connect_calls <= 0:
                raise InvalidTransitionError("no connect call is in flight")
            record.connect_calls -= 1

    def activate(self, token: GenerationToken) -> None:
        with self._lock:
            record = self._generation(token)
            if record.state is not GenerationState.CONNECTING:
                raise InvalidTransitionError("only CONNECTING can activate")
            if record.handle_cookie is None or record.connect_calls:
                raise InvalidTransitionError("handle binding and connect calls must retire first")
            if record.frame_ids or record.operation_ids:
                raise InvalidTransitionError("handshake frames must retire before activation")
            record.state = GenerationState.ACTIVE

    def begin_frame(self, token: GenerationToken, direction: str, *,
                    handshake: bool = False) -> FrameToken:
        if direction not in ("read", "write"):
            raise ValueError("frame direction must be read or write")
        with self._lock:
            generation = self._generation(token)
            allowed = generation.state is GenerationState.ACTIVE
            allowed = allowed or (handshake and generation.state is GenerationState.CONNECTING)
            if not allowed or generation.handle_cookie is None:
                raise InvalidTransitionError("frame requires a live generation and bound handle")
            frame = FrameToken(self._next_frame, token.identifier, direction,
                               generation.handle_cookie)
            self._next_frame += 1
            self._frames[frame.identifier] = _FrameRecord(frame, handshake)
            generation.frame_ids.add(frame.identifier)
            return frame

    def begin_operation(self, frame: FrameToken, buffer_bytes: int) -> OperationToken:
        if type(buffer_bytes) is not int or buffer_bytes < 0:
            raise ValueError("buffer_bytes must be a nonnegative integer")
        with self._lock:
            frame_record = self._frame(frame)
            generation = self._generations[frame.generation_id]
            allowed = generation.state is GenerationState.ACTIVE
            allowed = allowed or (
                frame_record.handshake and generation.state is GenerationState.CONNECTING
            )
            if not allowed:
                raise InvalidTransitionError("closing generation cannot submit another operation")
            if len(generation.operation_ids) >= self._max_operations_per_generation:
                raise ResourceLimitError("per-generation operation cap reached")
            for operation_id in generation.operation_ids:
                if self._operations[operation_id].token.direction == frame.direction:
                    raise ResourceLimitError("same-direction operation is already tracked")
            if len(self._operations) >= self._max_operations:
                raise ResourceLimitError("operation-record cap reached")
            tracked = sum(item.token.buffer_bytes for item in self._operations.values())
            if tracked + buffer_bytes > self._max_buffer_bytes:
                raise ResourceLimitError("tracked ctypes-buffer cap reached")
            if self._event_slots() >= self._max_event_slots:
                raise ResourceLimitError("event-slot cap reached")
            token = OperationToken(
                self._next_operation, frame.identifier, frame.generation_id,
                frame.direction, frame.handle_cookie, buffer_bytes)
            self._next_operation += 1
            self._operations[token.identifier] = _OperationRecord(
                token, consumer_done=(frame.direction == "write"))
            generation.operation_ids.add(token.identifier)
            return token

    def mark_submitted(self, token: OperationToken) -> None:
        with self._lock:
            record = self._operation(token)
            if record.state is not OperationState.RESERVED:
                raise InvalidTransitionError("only a reserved operation can be submitted")
            record.state = OperationState.PENDING

    def request_cancel(self, token: OperationToken) -> None:
        with self._lock:
            record = self._operation(token)
            if record.state not in (OperationState.PENDING, OperationState.UNKNOWN):
                raise InvalidTransitionError("cancel request requires submitted or unknown state")
            record.cancel_requested = True

    def mark_unknown(self, token: OperationToken) -> None:
        with self._lock:
            record = self._operation(token)
            if record.state is OperationState.TERMINAL:
                raise InvalidTransitionError("terminal operation cannot become unknown")
            record.state = OperationState.UNKNOWN

    def api_enter(self, token: OperationToken) -> None:
        with self._lock:
            record = self._operation(token)
            if record.state is OperationState.TERMINAL:
                raise InvalidTransitionError("terminal operation cannot start another API call")
            record.api_calls += 1

    def api_exit(self, token: OperationToken) -> None:
        with self._lock:
            record = self._operation(token)
            if record.api_calls <= 0:
                raise InvalidTransitionError("no operation API call is in flight")
            record.api_calls -= 1
            self._maybe_release(record)

    def confirm_terminal(self, token: OperationToken,
                         evidence: CompletionEvidence) -> None:
        if not isinstance(evidence, CompletionEvidence):
            raise ValueError("completion evidence must be explicitly classified")
        with self._lock:
            record = self._operation(token)
            if record.state not in (
                    OperationState.RESERVED,
                    OperationState.PENDING,
                    OperationState.UNKNOWN):
                raise InvalidTransitionError("operation is already terminal")
            record.state = OperationState.TERMINAL
            self._maybe_release(record)

    def consumer_complete(self, token: OperationToken) -> None:
        with self._lock:
            record = self._operation(token)
            if record.token.direction != "read":
                raise InvalidTransitionError("only a read operation has a copy consumer")
            if record.state is not OperationState.TERMINAL:
                raise InvalidTransitionError("read consumer cannot finish before terminal evidence")
            record.consumer_done = True
            self._maybe_release(record)

    def close_event(self, token: OperationToken, *, succeeded: bool) -> None:
        if type(succeeded) is not bool:
            raise ValueError("succeeded must be bool")
        with self._lock:
            record = self._operation(token)
            if record.event_state is not EventState.OPEN:
                raise InvalidTransitionError("event close is never retried")
            if succeeded:
                if record.state is not OperationState.TERMINAL or record.api_calls:
                    raise InvalidTransitionError("event close requires terminal I/O and no API call")
                record.event_state = EventState.CLOSED
            else:
                record.event_state = EventState.UNKNOWN
            self._maybe_release(record)

    def abandon_before_submission(self, token: OperationToken, *,
                                  event_close_succeeded: bool) -> None:
        if type(event_close_succeeded) is not bool:
            raise ValueError("event_close_succeeded must be bool")
        with self._lock:
            record = self._operation(token)
            if record.state is not OperationState.RESERVED or record.api_calls:
                raise InvalidTransitionError("only an unsubmitted operation can be abandoned")
            record.state = OperationState.TERMINAL
            record.consumer_done = True
            record.event_state = (
                EventState.CLOSED if event_close_succeeded else EventState.UNKNOWN
            )
            self._maybe_release(record)

    def release_frame(self, token: FrameToken) -> None:
        with self._lock:
            self._frame(token)
            del self._frames[token.identifier]
            self._generations[token.generation_id].frame_ids.remove(token.identifier)

    def begin_close(self, token: GenerationToken) -> RetirementResult:
        with self._lock:
            record = self._generation(token)
            if record.state in (GenerationState.CONNECTING, GenerationState.ACTIVE):
                record.state = GenerationState.CLOSING
            return self._retirement_result(record)

    def confirm_handle_close(self, token: GenerationToken, *,
                             succeeded: bool | None) -> RetirementResult:
        if succeeded is not None and type(succeeded) is not bool:
            raise ValueError("succeeded must be bool or None")
        with self._lock:
            record = self._generation(token)
            if record.state is not GenerationState.CLOSING:
                raise InvalidTransitionError("handle close requires CLOSING state")
            if record.handle_close_attempted:
                raise InvalidTransitionError("unknown handle close is never retried")
            if record.connect_calls or record.frame_ids or record.operation_ids:
                raise InvalidTransitionError("handle remains owned by an in-flight call or operation")
            record.handle_close_attempted = True
            if succeeded is True:
                record.state = GenerationState.DRAINED
                self._owners.pop(token.provider_identity, None)
                self._client_owners.pop(token.client_key, None)
                return RetirementResult.DRAINED
            record.handle_close_unknown = True
            record.state = GenerationState.UNKNOWN
            return RetirementResult.UNKNOWN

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
                operation_records=len(self._operations),
                tracked_buffer_bytes=sum(
                    record.token.buffer_bytes for record in self._operations.values()
                ),
                event_slots=self._event_slots(),
                quarantined_events=len(self._quarantined_events),
                live_generations=sum(
                    record.state is not GenerationState.DRAINED
                    for record in self._generations.values()
                ),
            )

    def _event_slots(self) -> int:
        return sum(
            record.event_state is not EventState.CLOSED
            for record in self._operations.values()
        ) + len(self._quarantined_events)

    def _maybe_release(self, operation: _OperationRecord) -> None:
        if (operation.state is not OperationState.TERMINAL or operation.api_calls or
                not operation.consumer_done or operation.event_state is EventState.OPEN):
            return
        token = operation.token
        if operation.event_state is EventState.UNKNOWN:
            self._quarantined_events.add(token.identifier)
        del self._operations[token.identifier]
        self._generations[token.generation_id].operation_ids.remove(token.identifier)

    def _retirement_result(self, record: _GenerationRecord) -> RetirementResult:
        if record.state is GenerationState.DRAINED:
            return RetirementResult.DRAINED
        if record.handle_close_unknown or record.state is GenerationState.UNKNOWN:
            return RetirementResult.UNKNOWN
        if any(self._operations[item].state is OperationState.UNKNOWN
               for item in record.operation_ids):
            return RetirementResult.UNKNOWN
        if (record.state is not GenerationState.CLOSING or record.connect_calls or
                record.frame_ids or record.operation_ids):
            return RetirementResult.PENDING
        return RetirementResult.PENDING

    def _generation(self, token: GenerationToken) -> _GenerationRecord:
        record = self._generations.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("generation token is stale or foreign")
        return record

    def _frame(self, token: FrameToken) -> _FrameRecord:
        record = self._frames.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("frame token is stale or foreign")
        return record

    def _operation(self, token: OperationToken) -> _OperationRecord:
        record = self._operations.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("operation token is retired or foreign")
        return record


# Superseded pre-review draft; do not integrate. See
# transport_generation_candidate_v3.py for the bounded token model.
# Edited by: OpenAI-Codex_Responsible: Source_Code
