"""Fail-closed ownership model for Control.v1 generation retirement.

This pure Python candidate does not call Win32 APIs, own real handles, or prove
native OVERLAPPED completion. Handle integers are synthetic cookies. A single
coordinator is not itself an interpreter-wide singleton.

Edited by: OpenAI-Codex_Responsible: Source_Code
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from enum import Enum
from threading import RLock


class LifecycleError(RuntimeError):
    """Base error for rejected lifecycle operations."""


class OwnershipBusyError(LifecycleError):
    """An unresolved client or provider generation already owns the slot."""


class ResourceLimitError(LifecycleError):
    """A bounded generation, frame, event, operation, or buffer credit is full."""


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


class ConnectOutcome(Enum):
    SUCCESS = "success"
    FAILED_NO_HANDLE = "failed_no_handle"
    FAILED_WITH_HANDLE = "failed_with_handle"
    UNKNOWN = "unknown"


class PeerVerificationOutcome(Enum):
    VERIFIED = "verified"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class EventCreateOutcome(Enum):
    CREATED = "created"
    NO_EVENT = "no_event"
    UNKNOWN = "unknown"


class EventCloseOutcome(Enum):
    CLOSED = "closed"
    UNKNOWN = "unknown"


class HandleCloseOutcome(Enum):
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


class TerminalKind(Enum):
    SUCCESS = "success"
    CANCELLED = "cancelled"


class RetirementResult(Enum):
    DRAINED = "drained"
    PENDING = "pending"
    UNKNOWN = "unknown"


_COMMAND_V1 = struct.Struct("<IHHIIQQdddB3sI")
_COMMAND_MAGIC = 0x50413243
_COMMAND_SIZE = 64
_UINT64_MAX = (1 << 64) - 1


def _is_neutral_command(packet: bytes | None) -> bool:
    if type(packet) is not bytes or len(packet) != _COMMAND_SIZE:
        return False
    try:
        (magic, major, minor, packet_size, reserved, sequence, timestamp_ns,
         steering, throttle, brake, engage, padding, trailing_reserved) = (
            _COMMAND_V1.unpack(packet))
    except struct.error:
        return False
    return bool(
        magic == _COMMAND_MAGIC and major == 1 and minor == 0 and
        packet_size == _COMMAND_SIZE and reserved == 0 and
        0 < sequence < _UINT64_MAX and 0 < timestamp_ns <= _UINT64_MAX and
        steering == 0.0 and throttle == 0.0 and brake == 0.0 and
        engage == 0 and padding == b"\0\0\0" and trailing_reserved == 0
    )


@dataclass(frozen=True, slots=True)
class ProviderIdentity:
    namespace: str
    endpoint: str

    def __post_init__(self) -> None:
        if type(self.namespace) is not str or not self.namespace:
            raise ValueError("provider namespace must be a nonempty exact string")
        if type(self.endpoint) is not str or not self.endpoint:
            raise ValueError("provider endpoint must be a nonempty exact string")
        if len(self.namespace.encode("utf-8")) > 128:
            raise ValueError("provider namespace exceeds 128 UTF-8 bytes")
        if len(self.endpoint.encode("utf-8")) > 256:
            raise ValueError("provider endpoint exceeds 256 UTF-8 bytes")


@dataclass(frozen=True, slots=True)
class GenerationToken:
    identifier: int
    client_key: str
    provider_identity: ProviderIdentity | None


@dataclass(frozen=True, slots=True)
class ClientConnectCall:
    identifier: int
    generation_id: int


@dataclass(frozen=True, slots=True)
class FrameToken:
    identifier: int
    generation_id: int
    direction: str
    handle_cookie: int
    handshake: bool


@dataclass(frozen=True, slots=True)
class EventCookie:
    identifier: int


@dataclass(frozen=True, slots=True)
class OverlappedCookie:
    identifier: int


@dataclass(frozen=True, slots=True)
class FrameCall:
    identifier: int
    frame_id: int


@dataclass(frozen=True, slots=True)
class OperationToken:
    identifier: int
    frame_id: int
    generation_id: int
    direction: str
    handle_cookie: int
    buffer_bytes: int
    requested_bytes: int
    frame_offset: int
    payload_bytes: bytes | None
    event_cookie: EventCookie
    overlapped_cookie: OverlappedCookie


@dataclass(frozen=True, slots=True)
class EventCreateCall:
    identifier: int
    operation_id: int
    event_cookie: EventCookie
    overlapped_cookie: OverlappedCookie


@dataclass(frozen=True, slots=True)
class ApiCall:
    identifier: int
    operation_id: int
    kind: ApiKind
    handle_cookie: int
    event_cookie: EventCookie
    overlapped_cookie: OverlappedCookie
    submit_returned_at_call: bool


@dataclass(frozen=True, slots=True)
class TerminalEvidence:
    """Evidence is tied to the exact API call, handle, and OVERLAPPED cookie."""

    api_call: ApiCall
    handle_cookie: int
    event_cookie: EventCookie
    overlapped_cookie: OverlappedCookie
    result: TerminalKind
    win32_error: int
    transferred_bytes: int


@dataclass(frozen=True, slots=True)
class ConsumerCall:
    identifier: int
    operation_id: int


@dataclass(frozen=True, slots=True)
class DiscardCall:
    identifier: int
    operation_id: int


@dataclass(frozen=True, slots=True)
class EventCloseCall:
    identifier: int
    operation_id: int
    event_cookie: EventCookie
    overlapped_cookie: OverlappedCookie


@dataclass(frozen=True, slots=True)
class HandleCloseCall:
    identifier: int
    generation_id: int
    handle_cookie: int
    connect_call: ClientConnectCall | None


@dataclass(frozen=True, slots=True)
class ResourceUsage:
    generation_records: int
    frame_records: int
    operation_records: int
    tracked_buffer_bytes: int
    event_slots: int
    quarantined_events: int
    read_slot_quarantined: bool
    write_slot_quarantined: bool


class ApplicationService(Enum):
    CONTROL_V1 = "control-v1"
    UI_V1 = "ui-v1"


class ServiceLeaseState(Enum):
    ACTIVE = "active"
    PENDING = "pending"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ServiceResourceBudget:
    operation_slots: int
    event_slots: int
    tracked_buffer_bytes: int
    pipe_handles: int


@dataclass(frozen=True, slots=True)
class ApplicationServiceLease:
    identifier: int
    service: ApplicationService
    identity_key: tuple[str, str] | None
    budget: ServiceResourceBudget


@dataclass(frozen=True, slots=True)
class ApplicationBudgetUsage:
    operation_slots: int
    event_slots: int
    tracked_buffer_bytes: int
    pipe_handles: int
    control_state: ServiceLeaseState | None
    ui_state: ServiceLeaseState | None


@dataclass(slots=True)
class _ServiceLeaseRecord:
    token: ApplicationServiceLease
    state: ServiceLeaseState = ServiceLeaseState.ACTIVE


class ApplicationServiceBroker:
    """Model one explicitly shared broker for the application's two named pipes.

    A production adapter must pass DRAINED only after its native-operation and
    pipe-handle leases have actually retired. This candidate does not enforce
    process-wide singleton identity or observe native resources.
    """

    CONTROL_BUDGET = ServiceResourceBudget(2, 2, 513, 1)
    UI_BUDGET = ServiceResourceBudget(1, 1, 65_541, 1)
    TOTAL_BUDGET = ServiceResourceBudget(3, 3, 66_054, 2)

    def __init__(self) -> None:
        self._lock = RLock()
        self._next_lease = 1
        self._leases: dict[int, _ServiceLeaseRecord] = {}
        self._service_owners: dict[ApplicationService, int] = {}

    def reserve(self, service: ApplicationService,
                identity: ProviderIdentity | None) -> ApplicationServiceLease:
        if type(service) is not ApplicationService:
            raise ValueError("service must be an exact ApplicationService")
        identity_key = self._identity_key(identity)
        budget = (self.CONTROL_BUDGET if service is ApplicationService.CONTROL_V1
                  else self.UI_BUDGET)
        with self._lock:
            if service in self._service_owners:
                raise OwnershipBusyError("service generation slot is occupied")
            if identity_key is None:
                if self._leases:
                    raise OwnershipBusyError(
                        "unknown provider identity requires exclusive broker ownership")
            else:
                for record in self._leases.values():
                    if (record.token.identity_key is None or
                            record.token.identity_key == identity_key):
                        raise OwnershipBusyError(
                            "provider identity may alias a live pipe generation")
            usage = self._usage_unlocked()
            if (usage.operation_slots + budget.operation_slots >
                    self.TOTAL_BUDGET.operation_slots or
                    usage.event_slots + budget.event_slots >
                    self.TOTAL_BUDGET.event_slots or
                    usage.tracked_buffer_bytes + budget.tracked_buffer_bytes >
                    self.TOTAL_BUDGET.tracked_buffer_bytes or
                    usage.pipe_handles + budget.pipe_handles >
                    self.TOTAL_BUDGET.pipe_handles):
                raise ResourceLimitError("combined application pipe budget is full")
            if self._next_lease > (1 << 64) - 1:
                raise ResourceLimitError("service lease identifier space is exhausted")
            token = ApplicationServiceLease(
                self._next_lease, service, identity_key, budget)
            self._next_lease += 1
            self._leases[token.identifier] = _ServiceLeaseRecord(token)
            self._service_owners[service] = token.identifier
            return token

    def retire(self, token: ApplicationServiceLease,
               result: RetirementResult) -> RetirementResult:
        if type(result) is not RetirementResult:
            raise ValueError("result must be an exact RetirementResult")
        with self._lock:
            record = self._lease(token)
            if result is RetirementResult.DRAINED:
                if record.state is ServiceLeaseState.ACTIVE:
                    raise InvalidTransitionError(
                        "service lease must begin retirement before it drains")
                self._leases.pop(token.identifier)
                self._service_owners.pop(token.service)
                return RetirementResult.DRAINED
            if result is RetirementResult.UNKNOWN:
                record.state = ServiceLeaseState.UNKNOWN
                return RetirementResult.UNKNOWN
            if record.state is ServiceLeaseState.UNKNOWN:
                return RetirementResult.UNKNOWN
            if record.state is ServiceLeaseState.ACTIVE:
                record.state = ServiceLeaseState.PENDING
            return RetirementResult.PENDING

    def state(self, token: ApplicationServiceLease) -> ServiceLeaseState:
        with self._lock:
            return self._lease(token).state

    def usage(self) -> ApplicationBudgetUsage:
        with self._lock:
            return self._usage_unlocked()

    def _usage_unlocked(self) -> ApplicationBudgetUsage:
        operation_slots = sum(
            item.token.budget.operation_slots for item in self._leases.values())
        event_slots = sum(
            item.token.budget.event_slots for item in self._leases.values())
        tracked_buffer_bytes = sum(
            item.token.budget.tracked_buffer_bytes for item in self._leases.values())
        pipe_handles = sum(
            item.token.budget.pipe_handles for item in self._leases.values())
        states = {item.token.service: item.state for item in self._leases.values()}
        return ApplicationBudgetUsage(
            operation_slots, event_slots, tracked_buffer_bytes, pipe_handles,
            states.get(ApplicationService.CONTROL_V1),
            states.get(ApplicationService.UI_V1))

    def _lease(self, token: ApplicationServiceLease) -> _ServiceLeaseRecord:
        record = self._leases.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("service lease is stale or foreign")
        return record

    @staticmethod
    def _identity_key(identity: ProviderIdentity | None
                       ) -> tuple[str, str] | None:
        if identity is None:
            return None
        if type(identity) is not ProviderIdentity:
            raise ValueError("identity must be exact ProviderIdentity or None")
        namespace = identity.namespace
        endpoint = identity.endpoint
        if (type(namespace) is not str or type(endpoint) is not str or
                not namespace or not endpoint or
                len(namespace.encode("utf-8")) > 128 or
                len(endpoint.encode("utf-8")) > 256):
            raise ValueError("provider identity is outside its bounded format")
        return (namespace, endpoint)


@dataclass(slots=True)
class _Generation:
    token: GenerationToken
    identity_key: tuple[str, str] | None
    state: GenerationState = GenerationState.CONNECTING
    handle_cookie: int | None = None
    connect_call: ClientConnectCall | None = None
    connect_started: bool = False
    connect_outcome: ConnectOutcome | None = None
    connect_no_handle: bool = False
    connect_result_unknown: bool = False
    peer_verified: bool = False
    neutral_handshake_sent: bool = False
    frame_ids: set[int] = field(default_factory=set)
    operation_ids: set[int] = field(default_factory=set)
    handle_close_claimed: bool = False
    handle_close_call: HandleCloseCall | None = None
    handle_closed: bool = False


@dataclass(slots=True)
class _Frame:
    token: FrameToken
    handshake_packet: bytes | None = None
    write_bytes_completed: int = 0
    call: FrameCall | None = None
    operation_ids: set[int] = field(default_factory=set)


@dataclass(slots=True)
class _Operation:
    token: OperationToken
    state: OperationState = OperationState.RESERVED
    event_state: EventState = EventState.CREATING
    event_create_call: EventCreateCall | None = None
    api_calls: dict[int, ApiCall] = field(default_factory=dict)
    consumer_call: ConsumerCall | None = None
    discard_call: DiscardCall | None = None
    event_close_call: EventCloseCall | None = None
    consumer_done: bool = False
    was_submitted: bool = False
    submit_returned: bool = False
    terminal_result: TerminalKind | None = None
    cancel_attempted: bool = False
    cancel_after_submit: bool = False


class GenerationCoordinator:
    """Bounded model; production must share exactly one trusted broker."""

    READ_BUFFER_BYTES = 256
    WRITE_BUFFER_BYTES = 257
    MAX_LIVE_GENERATIONS = 1
    MAX_OPERATIONS = 2
    MAX_BUFFER_BYTES = 513
    MAX_EVENT_SLOTS = 2
    MAX_COUNTER = (1 << 64) - 1

    def __init__(self) -> None:
        self._lock = RLock()
        self._next_generation = 1
        self._next_frame = 1
        self._next_operation = 1
        self._next_call = 1
        self._next_event_cookie = 1
        self._next_overlapped_cookie = 1
        self._generations: dict[int, _Generation] = {}
        self._frames: dict[int, _Frame] = {}
        self._operations: dict[int, _Operation] = {}
        self._owners: dict[tuple[str, str] | None, int] = {}
        self._client_owners: dict[str, int] = {}
        self._quarantined_events: dict[int, str] = {}

    def reserve_generation(self, client_key: str,
                           identity: ProviderIdentity | None) -> GenerationToken:
        # Validate and normalize before locking; map keys contain only built-in
        # exact strings, so no provider-defined hash/equality callback runs here.
        if type(client_key) is not str or not client_key:
            raise ValueError("client_key must be a nonempty exact string")
        if len(client_key.encode("utf-8")) > 128:
            raise ValueError("client_key exceeds 128 UTF-8 bytes")
        if identity is None:
            identity_key = None
        else:
            if type(identity) is not ProviderIdentity:
                raise ValueError("identity must be exact ProviderIdentity or None")
            namespace = identity.namespace
            endpoint = identity.endpoint
            if type(namespace) is not str or type(endpoint) is not str:
                raise ValueError("provider identity fields must be exact strings")
            if (not namespace or not endpoint or
                    len(namespace.encode("utf-8")) > 128 or
                    len(endpoint.encode("utf-8")) > 256):
                raise ValueError("provider identity is outside its bounded format")
            identity_key = (namespace, endpoint)
            hash(identity_key)
        with self._lock:
            if self._generations:
                raise OwnershipBusyError("single generation slot is occupied")
            if self._quarantined_events:
                # Admission requires both the read and write event/buffer slots.
                raise ResourceLimitError(
                    "quarantined event prevents reserving both directions")
            token = GenerationToken(
                self._take_counter("_next_generation"), client_key, identity)
            generation = _Generation(token, identity_key)
            self._generations[token.identifier] = generation
            self._owners[identity_key] = token.identifier
            self._client_owners[client_key] = token.identifier
            return token

    def begin_client_connect(self, token: GenerationToken) -> ClientConnectCall:
        """Lease the full ControlClient.connect path, including verify/handshake."""
        with self._lock:
            generation = self._generation(token)
            if (generation.state is not GenerationState.CONNECTING or
                    generation.connect_call is not None):
                raise InvalidTransitionError("connect call cannot start")
            call = ClientConnectCall(
                self._take_counter("_next_call"), token.identifier)
            generation.connect_call = call
            generation.connect_started = True
            return call

    def bind_connect_handle(self, call: ClientConnectCall,
                            handle_cookie: int) -> bool:
        self._require_handle_cookie(handle_cookie)
        with self._lock:
            generation = self._connect_generation(call)
            if generation.handle_cookie is not None:
                raise InvalidTransitionError("generation already captured a handle")
            generation.handle_cookie = handle_cookie
            return generation.state is GenerationState.CONNECTING

    def record_peer_verification(
            self, call: ClientConnectCall,
            outcome: PeerVerificationOutcome) -> bool:
        if not isinstance(outcome, PeerVerificationOutcome):
            raise ValueError("outcome must be PeerVerificationOutcome")
        with self._lock:
            generation = self._connect_generation(call)
            if (generation.handle_cookie is None or
                    generation.connect_outcome is not None or
                    generation.peer_verified or
                    generation.state not in (
                        GenerationState.CONNECTING, GenerationState.RETIRING)):
                raise InvalidTransitionError("peer verification is not available")
            if outcome is PeerVerificationOutcome.VERIFIED:
                generation.peer_verified = True
                return generation.state is GenerationState.CONNECTING
            if outcome is PeerVerificationOutcome.REJECTED:
                generation.state = GenerationState.RETIRING
                self._request_retirement_cancellation(generation)
                return False
            generation.connect_outcome = ConnectOutcome.UNKNOWN
            generation.state = GenerationState.UNKNOWN
            generation.connect_result_unknown = True
            self._request_retirement_cancellation(generation)
            return False

    def record_neutral_handshake(self, call: ClientConnectCall,
                                 token: OperationToken) -> None:
        with self._lock:
            generation = self._connect_generation(call)
            operation = self._operation(token)
            frame = self._frames.get(token.frame_id)
            if (generation.state is not GenerationState.CONNECTING or
                    generation.connect_outcome is not None or
                    not generation.peer_verified or
                    generation.neutral_handshake_sent or
                    operation.token.generation_id != call.generation_id or
                    frame is None or not frame.token.handshake or
                    token.direction != "write" or
                    frame.handshake_packet is None or
                    not _is_neutral_command(frame.handshake_packet) or
                    frame.write_bytes_completed != len(frame.handshake_packet) or
                    operation.state is not OperationState.TERMINAL or
                    operation.terminal_result is not TerminalKind.SUCCESS or
                    operation.api_calls):
                raise InvalidTransitionError(
                    "neutral handshake lacks verified, terminal write evidence")
            generation.neutral_handshake_sent = True

    def finish_client_connect(self, call: ClientConnectCall,
                              outcome: ConnectOutcome) -> bool:
        if not isinstance(outcome, ConnectOutcome):
            raise ValueError("outcome must be ConnectOutcome")
        with self._lock:
            generation = self._connect_generation(call)
            # Validate every outcome/handle pairing before consuming the lease.
            if generation.connect_outcome is not None:
                raise InvalidTransitionError("connect outcome was already recorded")
            if outcome is ConnectOutcome.SUCCESS:
                if generation.handle_cookie is None:
                    raise InvalidTransitionError("successful connect has no captured handle")
                if not generation.peer_verified or not generation.neutral_handshake_sent:
                    raise InvalidTransitionError(
                        "successful connect lacks peer verification or neutral handshake")
                if generation.frame_ids or generation.operation_ids:
                    raise InvalidTransitionError("connect handshake work is still active")
                if generation.state not in (
                        GenerationState.CONNECTING, GenerationState.RETIRING):
                    raise InvalidTransitionError("generation cannot finish connect")
                generation.connect_outcome = outcome
                return generation.state is GenerationState.CONNECTING
            if outcome is ConnectOutcome.FAILED_NO_HANDLE:
                if generation.handle_cookie is not None:
                    raise InvalidTransitionError("no-handle failure already owns a handle")
                if generation.state not in (
                        GenerationState.CONNECTING, GenerationState.RETIRING):
                    raise InvalidTransitionError("generation cannot report a connect failure")
                generation.connect_outcome = outcome
                generation.connect_no_handle = True
                generation.state = GenerationState.RETIRING
                self._request_retirement_cancellation(generation)
                return False
            if outcome is ConnectOutcome.FAILED_WITH_HANDLE:
                if generation.handle_cookie is None:
                    raise InvalidTransitionError("failed-with-handle has no captured handle")
                if generation.state not in (
                        GenerationState.CONNECTING, GenerationState.RETIRING):
                    raise InvalidTransitionError("generation cannot report a connect failure")
                generation.connect_outcome = outcome
                generation.state = GenerationState.RETIRING
                self._request_retirement_cancellation(generation)
                return False
            if generation.state not in (
                    GenerationState.CONNECTING, GenerationState.RETIRING):
                raise InvalidTransitionError("generation cannot report an unknown connect result")
            generation.connect_outcome = outcome
            generation.connect_result_unknown = True
            generation.state = GenerationState.UNKNOWN
            self._request_retirement_cancellation(generation)
            return False

    def end_client_connect(self, call: ClientConnectCall) -> bool:
        """Consume the lease only after all provider cleanup in connect() is done."""
        with self._lock:
            generation = self._connect_generation(call)
            outcome = generation.connect_outcome
            if outcome is None:
                raise InvalidTransitionError("connect outcome was not recorded")
            if generation.handle_close_call is not None:
                raise InvalidTransitionError("connect cleanup still owns handle-close API")
            for frame_id in generation.frame_ids:
                frame = self._frames[frame_id]
                if frame.call is not None:
                    raise InvalidTransitionError("connect cleanup still owns a frame call")
                for operation_id in frame.operation_ids:
                    operation = self._operations[operation_id]
                    if (operation.api_calls or operation.event_create_call is not None or
                            operation.event_close_call is not None or
                            operation.consumer_call is not None or
                            operation.discard_call is not None):
                        raise InvalidTransitionError(
                            "connect cleanup still owns an API or consumer call")
            if outcome is ConnectOutcome.FAILED_NO_HANDLE:
                if generation.handle_cookie is not None or generation.frame_ids or generation.operation_ids:
                    raise InvalidTransitionError("no-handle connect still owns resources")
                generation.connect_call = None
                self._remove_generation(generation)
                return False
            generation.connect_call = None
            if (outcome is ConnectOutcome.SUCCESS and
                    generation.state is GenerationState.CONNECTING):
                if generation.frame_ids or generation.operation_ids:
                    generation.connect_call = call
                    raise InvalidTransitionError("connect work did not retire before publication")
                generation.state = GenerationState.ACTIVE
                return True
            if (generation.state is GenerationState.RETIRING and
                    generation.handle_closed and not generation.frame_ids and
                    not generation.operation_ids):
                self._remove_generation(generation)
            return False

    def abort_client_connect(self, call: ClientConnectCall) -> None:
        """Record an interrupted connect path as UNKNOWN without releasing its lease."""
        with self._lock:
            generation = self._connect_generation(call)
            generation.connect_outcome = ConnectOutcome.UNKNOWN
            generation.connect_result_unknown = True
            generation.state = GenerationState.UNKNOWN
            self._request_retirement_cancellation(generation)

    def begin_frame(self, token: GenerationToken, direction: str, *,
                    handshake: bool = False,
                    handshake_packet: bytes | None = None) -> FrameToken:
        if type(direction) is not str or direction not in ("read", "write"):
            raise ValueError("direction must be read or write")
        if type(handshake) is not bool:
            raise ValueError("handshake must be bool")
        if (handshake and
                (direction != "write" or not _is_neutral_command(handshake_packet))):
            raise InvalidTransitionError(
                "connect handshake must capture one complete neutral Control.v1 packet")
        if not handshake and handshake_packet is not None:
            raise ValueError("handshake_packet is valid only for a connect handshake")
        with self._lock:
            generation = self._generation(token)
            allowed = generation.state is GenerationState.ACTIVE
            allowed = allowed or (
                handshake and generation.state is GenerationState.CONNECTING and
                generation.connect_call is not None and
                generation.connect_outcome is None and generation.peer_verified
            )
            if not allowed or generation.handle_cookie is None:
                raise InvalidTransitionError("frame requires a usable generation")
            for frame_id in generation.frame_ids:
                if self._frames[frame_id].token.direction == direction:
                    raise ResourceLimitError("one frame per direction may be active")
            frame_token = FrameToken(
                self._take_counter("_next_frame"), token.identifier,
                direction, generation.handle_cookie, handshake)
            self._frames[frame_token.identifier] = _Frame(
                frame_token, handshake_packet=handshake_packet)
            generation.frame_ids.add(frame_token.identifier)
            return frame_token

    def begin_frame_call(self, token: FrameToken) -> FrameCall:
        with self._lock:
            frame = self._frame(token)
            generation = self._generations[token.generation_id]
            allowed = generation.state is GenerationState.ACTIVE
            allowed = allowed or (
                token.handshake and generation.state is GenerationState.CONNECTING and
                generation.connect_call is not None and
                generation.connect_outcome is None and generation.peer_verified
            )
            if not allowed or frame.call is not None or frame.operation_ids:
                raise InvalidTransitionError("frame call cannot start")
            call = FrameCall(self._take_counter("_next_call"), token.identifier)
            frame.call = call
            return call

    def reserve_operation(self, call: FrameCall, buffer_bytes: int, *,
                          payload_bytes: bytes | None = None) -> OperationToken:
        if type(buffer_bytes) is not int or buffer_bytes < 1:
            raise ValueError("buffer_bytes must be a positive integer")
        if payload_bytes is not None and type(payload_bytes) is not bytes:
            raise ValueError("payload_bytes must be immutable bytes")
        with self._lock:
            frame = self._frame_call(call)
            token = frame.token
            generation = self._generations[token.generation_id]
            allowed = generation.state is GenerationState.ACTIVE
            allowed = allowed or (
                token.handshake and generation.state is GenerationState.CONNECTING and
                generation.connect_call is not None and
                generation.connect_outcome is None and generation.peer_verified
            )
            if not allowed:
                raise InvalidTransitionError("retiring generations cannot start new I/O")
            if frame.operation_ids:
                raise ResourceLimitError("frame must retire its current chunk first")
            direction_limit = (
                self.READ_BUFFER_BYTES if token.direction == "read"
                else self.WRITE_BUFFER_BYTES
            )
            if buffer_bytes > direction_limit:
                raise ResourceLimitError("buffer exceeds its direction allocation bound")
            if token.direction == "read":
                if payload_bytes is not None:
                    raise ValueError("read operations cannot reserve a write payload")
                requested_bytes = buffer_bytes
                frame_offset = 0
            elif payload_bytes is not None:
                if not payload_bytes or buffer_bytes != len(payload_bytes) + 1:
                    raise ValueError("write allocation must match its immutable payload")
                requested_bytes = len(payload_bytes)
                frame_offset = frame.write_bytes_completed
            else:
                if buffer_bytes < 2:
                    raise ValueError("bytes-based write allocation must include payload and NUL")
                requested_bytes = buffer_bytes - 1
                frame_offset = 0
            if token.handshake:
                expected = frame.handshake_packet
                if (expected is None or payload_bytes is None or
                        payload_bytes != expected[frame.write_bytes_completed:
                                                   frame.write_bytes_completed + requested_bytes] or
                        frame.write_bytes_completed + requested_bytes > len(expected)):
                    raise InvalidTransitionError(
                        "handshake write chunk does not match the captured neutral frame")
            if len(self._operations) >= self.MAX_OPERATIONS:
                raise ResourceLimitError("operation-record limit reached")
            if self._direction_is_occupied(token.direction):
                raise ResourceLimitError("read/write slot is pending or quarantined")
            if self._event_slots() >= self.MAX_EVENT_SLOTS:
                raise ResourceLimitError("event-slot limit reached")
            used = sum(item.token.buffer_bytes for item in self._operations.values())
            if used + buffer_bytes > self.MAX_BUFFER_BYTES:
                raise ResourceLimitError("tracked buffer-byte limit reached")
            operation_token = OperationToken(
                self._take_counter("_next_operation"), token.identifier,
                token.generation_id, token.direction, token.handle_cookie,
                buffer_bytes, requested_bytes, frame_offset, payload_bytes,
                EventCookie(self._take_counter("_next_event_cookie")),
                OverlappedCookie(self._take_counter("_next_overlapped_cookie")))
            operation = _Operation(
                operation_token, consumer_done=(token.direction == "write"))
            self._operations[operation_token.identifier] = operation
            frame.operation_ids.add(operation_token.identifier)
            generation.operation_ids.add(operation_token.identifier)
            return operation_token

    def begin_event_create(self, token: OperationToken) -> EventCreateCall:
        with self._lock:
            operation = self._operation(token)
            if (operation.event_state is not EventState.CREATING or
                    operation.event_create_call is not None):
                raise InvalidTransitionError("event creation is not available")
            call = EventCreateCall(
                self._take_counter("_next_call"), token.identifier,
                token.event_cookie, token.overlapped_cookie)
            operation.event_create_call = call
            return call

    def finish_event_create(self, call: EventCreateCall, *,
                            outcome: EventCreateOutcome,
                            event_cookie: EventCookie | None) -> None:
        if not isinstance(outcome, EventCreateOutcome):
            raise ValueError("outcome must be EventCreateOutcome")
        with self._lock:
            operation = self._event_create_operation(call)
            generation = self._generations[operation.token.generation_id]
            if operation.event_state is not EventState.CREATING:
                raise InvalidTransitionError("event creation result was already committed")
            if outcome is EventCreateOutcome.CREATED:
                if event_cookie is not operation.token.event_cookie:
                    operation.event_state = EventState.UNKNOWN
                    self._retire_generation_for_io_fault(generation)
                    operation.event_create_call = None
                    raise InvalidTransitionError("event cookie does not match its reservation")
                operation.event_state = EventState.OPEN
            elif outcome is EventCreateOutcome.NO_EVENT:
                if event_cookie is not None:
                    operation.event_state = EventState.UNKNOWN
                    self._retire_generation_for_io_fault(generation)
                    operation.event_create_call = None
                    raise InvalidTransitionError("known no-event result carried a cookie")
                operation.event_state = EventState.CLOSED
            else:
                # The native call may have created an event before control
                # returned. Keep the slot quarantined after safe abandonment.
                if event_cookie is not None and event_cookie is not operation.token.event_cookie:
                    operation.event_state = EventState.UNKNOWN
                    self._retire_generation_for_io_fault(generation)
                    operation.event_create_call = None
                    raise InvalidTransitionError("unknown event result mismatched its reservation")
                operation.event_state = EventState.UNKNOWN
                self._retire_generation_for_io_fault(generation)
            operation.event_create_call = None

    def abort_event_create(self, call: EventCreateCall) -> None:
        """A BaseException during result handoff quarantines the reserved event slot."""
        with self._lock:
            operation = self._event_create_operation(call)
            operation.event_state = EventState.UNKNOWN
            generation = self._generations[operation.token.generation_id]
            self._retire_generation_for_io_fault(generation)
            operation.event_create_call = None

    def begin_api(self, token: OperationToken, kind: ApiKind) -> ApiCall:
        if not isinstance(kind, ApiKind):
            raise ValueError("kind must be ApiKind")
        with self._lock:
            operation = self._operation(token)
            if (operation.event_create_call is not None or
                    operation.event_close_call is not None or
                    operation.event_state is not EventState.OPEN):
                raise InvalidTransitionError("event or operation API is not available")
            generation = self._generations[token.generation_id]
            frame = self._frames[token.frame_id]
            if (operation.token.generation_id != frame.token.generation_id or
                    operation.token.frame_id != frame.token.identifier or
                    operation.token.direction != frame.token.direction or
                    operation.token.handle_cookie != frame.token.handle_cookie):
                raise InvalidTransitionError("operation no longer matches its frame lease")
            active_kinds = {item.kind for item in operation.api_calls.values()}
            if kind is ApiKind.SUBMIT:
                allowed = operation.state is OperationState.RESERVED
                allowed = allowed and not active_kinds
                allowed = allowed and (
                    (generation.state is GenerationState.ACTIVE and
                     generation.connect_outcome is ConnectOutcome.SUCCESS and
                     not frame.token.handshake) or
                    (frame.token.handshake and
                     generation.state is GenerationState.CONNECTING and
                     generation.connect_call is not None and
                     generation.connect_outcome is None and
                     generation.peer_verified)
                )
                if not allowed:
                    raise InvalidTransitionError("submission is no longer permitted")
                operation.state = OperationState.SUBMITTING
                operation.was_submitted = True
            elif kind is ApiKind.CANCEL:
                if (not operation.was_submitted or operation.state not in
                        (OperationState.SUBMITTING, OperationState.PENDING,
                         OperationState.UNKNOWN) or ApiKind.CANCEL in active_kinds):
                    raise InvalidTransitionError("cancel call is not available")
            else:
                has_query = bool(active_kinds.intersection((ApiKind.WAIT, ApiKind.RESULT)))
                if (not operation.was_submitted or not operation.submit_returned or
                        operation.state not in
                        (OperationState.PENDING, OperationState.UNKNOWN) or has_query):
                    raise InvalidTransitionError("operation has no pending native request")
            api_call = ApiCall(
                self._take_counter("_next_call"), token.identifier, kind,
                token.handle_cookie, token.event_cookie, token.overlapped_cookie,
                operation.submit_returned)
            operation.api_calls[api_call.identifier] = api_call
            return api_call

    def finish_api(self, call: ApiCall, outcome: ApiOutcome, *,
                   evidence: TerminalEvidence | None = None) -> bool:
        if not isinstance(outcome, ApiOutcome):
            raise ValueError("outcome must be ApiOutcome")
        with self._lock:
            operation = self._api_operation(call)
            generation = self._generations[operation.token.generation_id]
            if operation.state is OperationState.TERMINAL:
                if call.kind is ApiKind.SUBMIT and outcome is not ApiOutcome.TERMINAL:
                    self._require_no_evidence(evidence)
                    operation.state = OperationState.UNKNOWN
                    operation.terminal_result = None
                    operation.cancel_after_submit = True
                    self._retire_generation_for_io_fault(generation)
                elif outcome is ApiOutcome.TERMINAL:
                    self._apply_terminal_evidence(operation, call, evidence)
                else:
                    self._require_no_evidence(evidence)
            elif outcome is ApiOutcome.UNKNOWN:
                if evidence is not None:
                    raise InvalidTransitionError("unknown result cannot carry terminal evidence")
                operation.state = OperationState.UNKNOWN
                if operation.was_submitted:
                    operation.cancel_after_submit = True
                self._retire_generation_for_io_fault(generation)
            elif (call.kind is ApiKind.SUBMIT and
                  operation.state is OperationState.UNKNOWN):
                # A concurrent cancel/query fault may mark the operation unknown
                # before the original submit call returns. A late PENDING result
                # must not erase that uncertainty or release its cancel obligation.
                if outcome is ApiOutcome.PENDING:
                    self._require_no_evidence(evidence)
                    operation.submit_returned = True
                    operation.cancel_after_submit = True
                    self._retire_generation_for_io_fault(generation)
                elif outcome is ApiOutcome.TERMINAL:
                    self._apply_terminal_evidence(operation, call, evidence)
                    operation.submit_returned = True
                else:
                    raise InvalidTransitionError("submit returned an invalid outcome")
            elif call.kind is ApiKind.SUBMIT:
                if outcome is ApiOutcome.PENDING:
                    self._require_no_evidence(evidence)
                    operation.state = OperationState.PENDING
                    operation.submit_returned = True
                elif outcome is ApiOutcome.TERMINAL:
                    self._apply_terminal_evidence(operation, call, evidence)
                    operation.submit_returned = True
                else:
                    raise InvalidTransitionError("submit returned an invalid outcome")
            elif call.kind is ApiKind.CANCEL:
                self._require_no_evidence(evidence)
                if outcome not in (ApiOutcome.CANCEL_REQUESTED,
                                   ApiOutcome.CANCEL_NO_MATCH):
                    raise InvalidTransitionError("cancel result is not completion evidence")
                operation.cancel_attempted = True
                # Cancel success and ERROR_NOT_FOUND never prove OVERLAPPED completion.
            elif call.kind is ApiKind.WAIT:
                self._require_no_evidence(evidence)
                if outcome is ApiOutcome.WAIT_FAILED:
                    operation.state = OperationState.UNKNOWN
                    self._retire_generation_for_io_fault(generation)
                elif outcome not in (ApiOutcome.WAIT_SIGNALED, ApiOutcome.WAIT_TIMEOUT):
                    raise InvalidTransitionError("wait result is not completion evidence")
            else:
                if outcome is ApiOutcome.PENDING:
                    self._require_no_evidence(evidence)
                    operation.state = OperationState.PENDING
                elif outcome is ApiOutcome.TERMINAL:
                    self._apply_terminal_evidence(operation, call, evidence)
                else:
                    raise InvalidTransitionError("result query returned an invalid outcome")
            if call.kind is ApiKind.SUBMIT:
                operation.submit_returned = True
            operation.api_calls.pop(call.identifier)
            if operation.state is OperationState.TERMINAL:
                operation.cancel_after_submit = False
            elif (call.kind is ApiKind.CANCEL and
                  call.submit_returned_at_call and
                  operation.state in (OperationState.PENDING, OperationState.UNKNOWN) and
                  operation.cancel_after_submit):
                operation.cancel_after_submit = False
            self._maybe_release(operation)
            return (
                operation.state in (OperationState.PENDING, OperationState.UNKNOWN) and
                operation.submit_returned and
                operation.cancel_after_submit
            )

    def abort_api(self, call: ApiCall) -> None:
        """A Python/FFI exception is unknown completion, never successful retirement."""
        with self._lock:
            operation = self._api_operation(call)
            operation.api_calls.pop(call.identifier)
            if call.kind is ApiKind.SUBMIT:
                operation.submit_returned = True
            if operation.state is not OperationState.TERMINAL:
                operation.state = OperationState.UNKNOWN
                if operation.was_submitted:
                    operation.cancel_after_submit = True
                generation = self._generations[operation.token.generation_id]
                self._retire_generation_for_io_fault(generation)

    def begin_consumer(self, token: OperationToken) -> ConsumerCall:
        with self._lock:
            operation = self._operation(token)
            if (token.direction != "read" or
                    operation.state is not OperationState.TERMINAL or
                    operation.terminal_result is not TerminalKind.SUCCESS or
                    operation.api_calls or operation.consumer_done or
                    operation.consumer_call is not None or
                    operation.discard_call is not None):
                raise InvalidTransitionError("read buffer is not ready for copying")
            call = ConsumerCall(self._take_counter("_next_call"), token.identifier)
            operation.consumer_call = call
            return call

    def begin_discard(self, token: OperationToken) -> DiscardCall:
        """Retire a cancelled read buffer without exposing bytes to the parser."""
        with self._lock:
            operation = self._operation(token)
            if (token.direction != "read" or
                    operation.state is not OperationState.TERMINAL or
                    operation.terminal_result is not TerminalKind.CANCELLED or
                    operation.api_calls or operation.consumer_done or
                    operation.consumer_call is not None or
                    operation.discard_call is not None):
                raise InvalidTransitionError("read buffer is not ready to be discarded")
            call = DiscardCall(self._take_counter("_next_call"), token.identifier)
            operation.discard_call = call
            return call

    def finish_discard(self, call: DiscardCall) -> None:
        with self._lock:
            operation = self._discard_operation(call)
            operation.discard_call = None
            operation.consumer_done = True
            self._maybe_release(operation)

    def abort_discard(self, call: DiscardCall) -> None:
        """Keep the buffer reserved if cleanup itself is interrupted."""
        with self._lock:
            operation = self._discard_operation(call)
            operation.discard_call = None

    def finish_consumer(self, call: ConsumerCall) -> None:
        with self._lock:
            operation = self._consumer_operation(call)
            operation.consumer_call = None
            operation.consumer_done = True
            self._maybe_release(operation)

    def abort_consumer(self, call: ConsumerCall) -> None:
        """Keep the read buffer if copying or parsing exits unexpectedly."""
        with self._lock:
            operation = self._consumer_operation(call)
            operation.consumer_call = None

    def abandon_unsubmitted(self, token: OperationToken) -> None:
        with self._lock:
            operation = self._operation(token)
            if (operation.state is not OperationState.RESERVED or
                    operation.was_submitted or operation.api_calls or
                    operation.event_create_call is not None or
                    operation.event_close_call is not None or
                    operation.event_state in (EventState.CREATING, EventState.CLOSING)):
                raise InvalidTransitionError("only an unsubmitted operation can be abandoned")
            operation.state = OperationState.ABANDONED
            operation.consumer_done = True
            self._maybe_release(operation)

    def begin_event_close(self, token: OperationToken) -> EventCloseCall:
        with self._lock:
            operation = self._operation(token)
            safe_state = operation.state in (
                OperationState.TERMINAL, OperationState.ABANDONED
            )
            if (not safe_state or not operation.consumer_done or
                    operation.api_calls or
                    operation.consumer_call is not None or
                    operation.discard_call is not None or
                    operation.event_create_call is not None or
                    operation.event_state is not EventState.OPEN):
                raise InvalidTransitionError("event close requires retired I/O and consumer")
            call = EventCloseCall(
                self._take_counter("_next_call"), token.identifier,
                token.event_cookie, token.overlapped_cookie)
            operation.event_state = EventState.CLOSING
            operation.event_close_call = call
            return call

    def finish_event_close(self, call: EventCloseCall, *,
                           outcome: EventCloseOutcome) -> None:
        if not isinstance(outcome, EventCloseOutcome):
            raise ValueError("outcome must be EventCloseOutcome")
        with self._lock:
            operation = self._event_close_operation(call)
            operation.event_state = (
                EventState.CLOSED if outcome is EventCloseOutcome.CLOSED
                else EventState.UNKNOWN
            )
            operation.event_close_call = None
            self._maybe_release(operation)

    def abort_event_close(self, call: EventCloseCall) -> None:
        """An interrupted close is unknown and is never retried by numeric handle."""
        with self._lock:
            operation = self._event_close_operation(call)
            operation.event_state = EventState.UNKNOWN
            generation = self._generations[operation.token.generation_id]
            self._retire_generation_for_io_fault(generation)
            operation.event_close_call = None
            self._maybe_release(operation)

    def begin_retirement(self, token: GenerationToken) -> RetirementResult:
        with self._lock:
            generation = self._generation(token)
            if generation.state in (GenerationState.CONNECTING, GenerationState.ACTIVE):
                generation.state = GenerationState.RETIRING
            self._request_retirement_cancellation(generation)
            return self._retirement_result(generation)

    def finish_no_handle_retirement(self,
                                    token: GenerationToken) -> RetirementResult:
        with self._lock:
            generation = self._generation(token)
            if (generation.state is not GenerationState.RETIRING or
                    not (generation.connect_no_handle or
                         not generation.connect_started) or
                    generation.connect_call is not None or
                    generation.handle_cookie is not None or generation.frame_ids or
                    generation.operation_ids):
                raise InvalidTransitionError("known no-handle retirement is not established")
            self._remove_generation(generation)
            return RetirementResult.DRAINED

    def begin_handle_close(self, token: GenerationToken, *,
                           during_connect: ClientConnectCall | None = None
                           ) -> HandleCloseCall:
        with self._lock:
            generation = self._generation(token)
            if (generation.state is not GenerationState.RETIRING or
                    generation.handle_cookie is None or
                    generation.frame_ids or
                    generation.operation_ids or generation.handle_close_claimed):
                raise InvalidTransitionError("handle is still owned or close was attempted")
            if generation.connect_call is not during_connect:
                raise InvalidTransitionError("handle close lacks the current connect cleanup token")
            if (during_connect is not None and
                    generation.connect_outcome not in
                    (ConnectOutcome.SUCCESS, ConnectOutcome.FAILED_WITH_HANDLE)):
                raise InvalidTransitionError("connect outcome does not permit handle cleanup")
            call = HandleCloseCall(
                self._take_counter("_next_call"), token.identifier,
                generation.handle_cookie, during_connect)
            generation.handle_close_claimed = True
            generation.handle_close_call = call
            return call

    def finish_handle_close(self, call: HandleCloseCall, *,
                            outcome: HandleCloseOutcome) -> RetirementResult:
        if not isinstance(outcome, HandleCloseOutcome):
            raise ValueError("outcome must be HandleCloseOutcome")
        with self._lock:
            generation = self._handle_close_generation(call)
            generation.handle_close_call = None
            if outcome is HandleCloseOutcome.CLOSED:
                generation.handle_closed = True
                if generation.connect_call is not None:
                    return RetirementResult.PENDING
                self._remove_generation(generation)
                return RetirementResult.DRAINED
            generation.state = GenerationState.UNKNOWN
            return RetirementResult.UNKNOWN

    def end_frame_call(self, call: FrameCall) -> None:
        with self._lock:
            frame = self._frame_call(call)
            for operation_id in frame.operation_ids:
                operation = self._operations[operation_id]
                if (operation.api_calls or operation.event_create_call is not None or
                        operation.event_close_call is not None or
                        operation.consumer_call is not None or
                        operation.discard_call is not None):
                    raise InvalidTransitionError(
                        "frame cleanup still has a provider, native, or consumer call")
                if operation.state in (
                        OperationState.RESERVED, OperationState.SUBMITTING):
                    raise InvalidTransitionError(
                        "unsubmitted or submitting operation cleanup is incomplete")
                if operation.cancel_after_submit:
                    raise InvalidTransitionError(
                        "retirement requires a cancel attempt after submission returned")
                if (operation.state in (OperationState.TERMINAL, OperationState.ABANDONED)
                        and (not operation.consumer_done or
                             operation.event_state not in (
                                 EventState.CLOSED, EventState.UNKNOWN))):
                    raise InvalidTransitionError(
                        "terminal operation cleanup has not retired consumer and event")
            frame.call = None

    def release_frame(self, token: FrameToken) -> None:
        with self._lock:
            frame = self._frame(token)
            if frame.call is not None or frame.operation_ids:
                raise InvalidTransitionError("frame call or operation is still in flight")
            del self._frames[token.identifier]
            self._generations[token.generation_id].frame_ids.remove(token.identifier)

    def generation_state(self, token: GenerationToken) -> GenerationState:
        with self._lock:
            return self._generation(token).state

    def operation_state(self, token: OperationToken) -> OperationState:
        with self._lock:
            return self._operation(token).state

    def handshake_progress(self, token: FrameToken) -> int:
        with self._lock:
            frame = self._frame(token)
            if not token.handshake:
                raise InvalidTransitionError("frame is not a connection handshake")
            return frame.write_bytes_completed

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
                read_slot_quarantined="read" in self._quarantined_events.values(),
                write_slot_quarantined="write" in self._quarantined_events.values(),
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

    def _request_retirement_cancellation(self, generation: _Generation) -> None:
        for operation_id in generation.operation_ids:
            operation = self._operations[operation_id]
            if (operation.was_submitted and operation.state in (
                    OperationState.SUBMITTING, OperationState.PENDING,
                    OperationState.UNKNOWN)):
                operation.cancel_after_submit = True

    def _retire_generation_for_io_fault(self, generation: _Generation) -> None:
        if generation.state in (GenerationState.CONNECTING, GenerationState.ACTIVE):
            generation.state = GenerationState.RETIRING
        self._request_retirement_cancellation(generation)

    def _maybe_release(self, operation: _Operation) -> None:
        releasable = operation.state in (
            OperationState.TERMINAL, OperationState.ABANDONED
        )
        if (not releasable or operation.api_calls or
                operation.event_create_call is not None or
                operation.event_close_call is not None or
                operation.consumer_call is not None or
                operation.discard_call is not None or not operation.consumer_done or
                operation.event_state not in (EventState.CLOSED, EventState.UNKNOWN)):
            return
        token = operation.token
        if operation.event_state is EventState.UNKNOWN:
            generation = self._generations[token.generation_id]
            self._retire_generation_for_io_fault(generation)
            self._quarantined_events[token.identifier] = token.direction
        del self._operations[token.identifier]
        self._frames[token.frame_id].operation_ids.remove(token.identifier)
        self._generations[token.generation_id].operation_ids.remove(token.identifier)

    def _retirement_result(self, generation: _Generation) -> RetirementResult:
        if (generation.state is GenerationState.UNKNOWN or
                generation.connect_result_unknown):
            return RetirementResult.UNKNOWN
        if any(self._operations[item].state is OperationState.UNKNOWN
               for item in generation.operation_ids):
            return RetirementResult.UNKNOWN
        if (generation.state is not GenerationState.RETIRING or
                generation.connect_call is not None or generation.frame_ids or
                generation.operation_ids or generation.handle_close_call is not None):
            return RetirementResult.PENDING
        return RetirementResult.PENDING

    def _remove_generation(self, generation: _Generation) -> None:
        token = generation.token
        if (generation.frame_ids or generation.operation_ids or
                generation.connect_call is not None):
            raise InvalidTransitionError("generation still owns work")
        if generation.handle_cookie is not None and not generation.handle_closed:
            raise InvalidTransitionError("captured handle has not been confirmed closed")
        if self._owners.get(generation.identity_key) == token.identifier:
            self._owners.pop(generation.identity_key)
        if self._client_owners.get(token.client_key) == token.identifier:
            self._client_owners.pop(token.client_key)
        self._generations.pop(token.identifier)

    def _apply_terminal_evidence(self, operation: _Operation, call: ApiCall,
                                 evidence: TerminalEvidence | None) -> None:
        if (evidence is None or evidence.api_call is not call or
                evidence.handle_cookie != call.handle_cookie or
                evidence.event_cookie is not call.event_cookie or
                evidence.event_cookie is not operation.token.event_cookie or
                evidence.overlapped_cookie is not call.overlapped_cookie or
                evidence.overlapped_cookie is not operation.token.overlapped_cookie or
                not isinstance(evidence.result, TerminalKind) or
                type(evidence.win32_error) is not int or
                type(evidence.transferred_bytes) is not int or
                not 0 <= evidence.transferred_bytes <= operation.token.requested_bytes or
                (evidence.result is TerminalKind.SUCCESS and
                 evidence.transferred_bytes == 0) or
                (evidence.result is TerminalKind.SUCCESS and evidence.win32_error != 0) or
                (evidence.result is TerminalKind.CANCELLED and
                 evidence.win32_error != 995) or
                call.kind not in (ApiKind.SUBMIT, ApiKind.RESULT)):
            raise InvalidTransitionError(
                "terminal evidence is not a vetted result for this operation")
        if evidence.result is TerminalKind.CANCELLED:
            generation = self._generations[operation.token.generation_id]
            self._retire_generation_for_io_fault(generation)
        if (operation.token.direction == "write" and
                evidence.result is TerminalKind.SUCCESS and
                evidence.transferred_bytes):
            frame = self._frames[operation.token.frame_id]
            if (frame.token.handshake and
                    operation.token.frame_offset != frame.write_bytes_completed):
                raise InvalidTransitionError(
                    "handshake write completion is out of frame order")
            if frame.token.handshake:
                frame.write_bytes_completed += evidence.transferred_bytes
        operation.state = OperationState.TERMINAL
        operation.terminal_result = evidence.result

    @staticmethod
    def _require_no_evidence(evidence: TerminalEvidence | None) -> None:
        if evidence is not None:
            raise InvalidTransitionError("nonterminal API result carried completion evidence")

    def _generation(self, token: GenerationToken) -> _Generation:
        record = self._generations.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("generation token is stale or foreign")
        return record

    def _connect_generation(self, call: ClientConnectCall) -> _Generation:
        generation = self._generations.get(call.generation_id)
        if generation is None or generation.connect_call is not call:
            raise InvalidTransitionError("connect call token is stale or foreign")
        return generation

    def _frame(self, token: FrameToken) -> _Frame:
        record = self._frames.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("frame token is stale or foreign")
        return record

    def _frame_call(self, call: FrameCall) -> _Frame:
        frame = self._frames.get(call.frame_id)
        if frame is None or frame.call is not call:
            raise InvalidTransitionError("frame call token is stale or foreign")
        return frame

    def _operation(self, token: OperationToken) -> _Operation:
        record = self._operations.get(token.identifier)
        if record is None or record.token is not token:
            raise InvalidTransitionError("operation token is stale or foreign")
        return record

    def _event_create_operation(self, call: EventCreateCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if (operation is None or operation.event_create_call is not call or
                call.event_cookie is not operation.token.event_cookie or
                call.overlapped_cookie is not operation.token.overlapped_cookie):
            raise InvalidTransitionError("event-create token is stale or foreign")
        return operation

    def _api_operation(self, call: ApiCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if (operation is None or
                operation.api_calls.get(call.identifier) is not call or
                call.handle_cookie != operation.token.handle_cookie or
                call.event_cookie is not operation.token.event_cookie or
                call.overlapped_cookie is not operation.token.overlapped_cookie):
            raise InvalidTransitionError("operation API token is stale or foreign")
        return operation

    def _consumer_operation(self, call: ConsumerCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if operation is None or operation.consumer_call is not call:
            raise InvalidTransitionError("consumer token is stale or foreign")
        return operation

    def _discard_operation(self, call: DiscardCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if operation is None or operation.discard_call is not call:
            raise InvalidTransitionError("discard token is stale or foreign")
        return operation

    def _event_close_operation(self, call: EventCloseCall) -> _Operation:
        operation = self._operations.get(call.operation_id)
        if (operation is None or operation.event_close_call is not call or
                call.event_cookie is not operation.token.event_cookie or
                call.overlapped_cookie is not operation.token.overlapped_cookie):
            raise InvalidTransitionError("event-close token is stale or foreign")
        return operation

    def _handle_close_generation(self, call: HandleCloseCall) -> _Generation:
        generation = self._generations.get(call.generation_id)
        if (generation is None or generation.handle_close_call is not call or
                generation.handle_cookie != call.handle_cookie):
            raise InvalidTransitionError("handle-close token is stale or foreign")
        return generation

    @classmethod
    def _require_handle_cookie(cls, cookie: int) -> None:
        if type(cookie) is not int or cookie <= 0 or cookie > cls.MAX_COUNTER:
            raise ValueError("handle_cookie must be an exact positive uint64 cookie")

    def _take_counter(self, attribute: str) -> int:
        value = getattr(self, attribute)
        if value > self.MAX_COUNTER:
            raise ResourceLimitError("monotonic token counter is exhausted")
        setattr(self, attribute, value + 1)
        return value
