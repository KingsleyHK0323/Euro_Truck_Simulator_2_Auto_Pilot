"""Direct synthetic checks for the non-production generation model.

Call run_candidate_checks() directly. This module is not a test-runner entry
point and never calls Win32 APIs.

Edited by: OpenAI-Codex_Responsible: Source_Code
"""
from __future__ import annotations

import threading
import sys
from pathlib import Path

_PYTHON_ROOT = str(Path(__file__).resolve().parents[1])
if _PYTHON_ROOT not in sys.path:
    sys.path.insert(0, _PYTHON_ROOT)

from ets2ap.control_protocol import encode_command

from transport_generation_candidate_v3 import (
    ApplicationService,
    ApplicationServiceBroker,
    ApiKind,
    ApiOutcome,
    ClientConnectCall,
    ConnectOutcome,
    EventCloseOutcome,
    EventCloseCall,
    EventCreateOutcome,
    EventCookie,
    GenerationCoordinator,
    GenerationState,
    HandleCloseOutcome,
    InvalidTransitionError,
    LifecycleError,
    OperationState,
    OwnershipBusyError,
    PeerVerificationOutcome,
    ProviderIdentity,
    ResourceLimitError,
    RetirementResult,
    ServiceLeaseState,
    TerminalEvidence,
    TerminalKind,
)


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def _expect(error_type, action, message: str) -> None:
    try:
        action()
    except error_type:
        return
    raise AssertionError(message)


def _connect(coordinator, key, identity, handle):
    generation = coordinator.reserve_generation(key, identity)
    call = coordinator.begin_client_connect(generation)
    _check(coordinator.bind_connect_handle(call, handle),
           "live connect did not capture its own handle")
    _check(coordinator.record_peer_verification(
        call, PeerVerificationOutcome.VERIFIED),
        "live connect peer verification was not accepted")
    packet = encode_command(1, 1, 0.0, 0.0, 0.0, False)
    handshake = coordinator.begin_frame(
        generation, "write", handshake=True, handshake_packet=packet)
    handshake_call = coordinator.begin_frame_call(handshake)
    neutral = coordinator.reserve_operation(
        handshake_call, len(packet) + 1, payload_bytes=packet)
    _create_event(coordinator, neutral)
    submit = coordinator.begin_api(neutral, ApiKind.SUBMIT)
    coordinator.finish_api(submit, ApiOutcome.PENDING)
    result = coordinator.begin_api(neutral, ApiKind.RESULT)
    coordinator.finish_api(
        result, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(result, neutral))
    coordinator.record_neutral_handshake(call, neutral)
    event_close = coordinator.begin_event_close(neutral)
    coordinator.finish_event_close(
        event_close, outcome=EventCloseOutcome.CLOSED)
    coordinator.end_frame_call(handshake_call)
    coordinator.release_frame(handshake)
    _check(coordinator.finish_client_connect(call, ConnectOutcome.SUCCESS),
           "successful connect result was rejected")
    _check(coordinator.generation_state(generation) is GenerationState.CONNECTING,
           "generation became ACTIVE before connect cleanup lease ended")
    _check(coordinator.end_client_connect(call),
           "connect cleanup lease did not atomically publish ACTIVE")
    return generation


def _create_event(coordinator, operation):
    call = coordinator.begin_event_create(operation)
    coordinator.finish_event_create(
        call, outcome=EventCreateOutcome.CREATED,
        event_cookie=operation.event_cookie)


def _terminal_evidence(call, operation, result=TerminalKind.SUCCESS,
                       transferred_bytes=None):
    if transferred_bytes is None:
        transferred_bytes = (
            operation.requested_bytes if result is TerminalKind.SUCCESS else 0)
    return TerminalEvidence(
        api_call=call,
        handle_cookie=operation.handle_cookie,
        event_cookie=operation.event_cookie,
        overlapped_cookie=operation.overlapped_cookie,
        result=result,
        win32_error=(995 if result is TerminalKind.CANCELLED else 0),
        transferred_bytes=transferred_bytes,
    )


def _complete_write(coordinator, operation):
    _create_event(coordinator, operation)
    submit = coordinator.begin_api(operation, ApiKind.SUBMIT)
    coordinator.finish_api(submit, ApiOutcome.PENDING)
    result = coordinator.begin_api(operation, ApiKind.RESULT)
    coordinator.finish_api(
        result, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(result, operation))
    close = coordinator.begin_event_close(operation)
    coordinator.finish_event_close(close, outcome=EventCloseOutcome.CLOSED)


def _release_generation(coordinator, generation):
    coordinator.begin_retirement(generation)
    close = coordinator.begin_handle_close(generation)
    _check(coordinator.finish_handle_close(
        close, outcome=HandleCloseOutcome.CLOSED
    ) is RetirementResult.DRAINED, "known handle close did not drain")


def run_candidate_checks() -> int:
    checks = 0
    identity = ProviderIdentity("fake-provider", "control-v1")

    # A single coordinator admits only one canonical provider generation.
    coordinator = GenerationCoordinator()
    barrier = threading.Barrier(3)
    results = []

    def reserve(client_key):
        try:
            barrier.wait(timeout=2.0)
            results.append(("owner", coordinator.reserve_generation(
                client_key, identity)))
        except OwnershipBusyError as error:
            results.append(("busy", error))
        except BaseException as error:
            results.append(("unexpected", error))

    workers = [
        threading.Thread(target=reserve, args=("client-a",), daemon=True),
        threading.Thread(target=reserve, args=("client-b",), daemon=True),
    ]
    barrier_released = False
    started = []
    try:
        for worker in workers:
            worker.start()
            started.append(worker)
        barrier.wait(timeout=2.0)
        barrier_released = True
    finally:
        if not barrier_released:
            barrier.abort()
        for worker in started:
            worker.join(3.0)
    _check(all(not worker.is_alive() for worker in started),
           "reservation worker remained alive after bounded join")
    _check(len(results) == 2 and
           sum(kind == "owner" for kind, _ in results) == 1 and
           sum(kind == "busy" for kind, _ in results) == 1 and
           not any(kind == "unexpected" for kind, _ in results),
           f"reservation outcomes were not one owner and one rejection: {results!r}")
    winner = next(value for kind, value in results if kind == "owner")
    coordinator.begin_retirement(winner)
    _check(coordinator.finish_no_handle_retirement(winner)
           is RetirementResult.DRAINED, "unstarted connect did not retire without a handle")
    checks += 1

    # Close invalidates a late connect. Its returned handle remains on the old
    # token until that exact handle is closed; unknown connect outcome quarantines.
    late = coordinator.reserve_generation("late", None)
    connect = coordinator.begin_client_connect(late)
    _check(coordinator.begin_retirement(late) is RetirementResult.PENDING,
           "close did not wait for the client connect lease")
    _check(not coordinator.bind_connect_handle(connect, 101),
           "late handle was publishable after retirement")
    _check(not coordinator.finish_client_connect(
        connect, ConnectOutcome.FAILED_WITH_HANDLE),
        "late connect result was marked publishable")
    _expect(InvalidTransitionError, lambda: coordinator.begin_client_connect(late),
            "retiring generation allowed a second connect attempt")
    handle_close = coordinator.begin_handle_close(late, during_connect=connect)
    _check(handle_close.handle_cookie == 101,
           "late handle cleanup did not use its captured cookie")
    _check(coordinator.finish_handle_close(
        handle_close, outcome=HandleCloseOutcome.CLOSED
    ) is RetirementResult.PENDING,
           "handle close discarded the still-active connect cleanup lease")
    _check(not coordinator.end_client_connect(connect),
           "late connection published ACTIVE after its cleanup lease")
    _check(coordinator.usage().generation_records == 0,
           "late handle generation remained after cleanup completed")
    replacement = _connect(coordinator, "replacement", None, 202)
    frame = coordinator.begin_frame(replacement, "read")
    _check(frame.handle_cookie == 202,
           "replacement frame did not capture its own generation")
    coordinator.release_frame(frame)
    _release_generation(coordinator, replacement)
    unknown = coordinator.reserve_generation("unknown-connect", identity)
    unknown_call = coordinator.begin_client_connect(unknown)
    _check(not coordinator.finish_client_connect(
        unknown_call, ConnectOutcome.UNKNOWN
    ), "unknown connect outcome was published")
    _check(not coordinator.end_client_connect(unknown_call),
           "unknown connect outcome was published after cleanup")
    _check(coordinator.retirement_result(unknown) is RetirementResult.UNKNOWN,
           "unknown connect outcome did not retain the generation")
    _expect(OwnershipBusyError,
            lambda: coordinator.reserve_generation("blocked", identity),
            "unknown connect released provider ownership")
    checks += 1

    # Connect cannot publish success before the neutral handshake has retired.
    handshake_guard = GenerationCoordinator()
    generation = handshake_guard.reserve_generation("handshake-guard", identity)
    connect = handshake_guard.begin_client_connect(generation)
    _check(handshake_guard.bind_connect_handle(connect, 250),
           "handshake guard did not capture the connected handle")
    _check(handshake_guard.record_peer_verification(
        connect, PeerVerificationOutcome.VERIFIED),
        "verified peer was rejected during connect")
    _expect(InvalidTransitionError,
            lambda: handshake_guard.finish_client_connect(
                connect, ConnectOutcome.SUCCESS),
            "connect published success without a retired neutral handshake")
    _check(handshake_guard.generation_state(generation) is GenerationState.CONNECTING,
           "rejected connect publication consumed its cleanup lease")
    _check(not handshake_guard.finish_client_connect(
        connect, ConnectOutcome.FAILED_WITH_HANDLE),
        "failed handshake was published as a usable connection")
    close = handshake_guard.begin_handle_close(generation, during_connect=connect)
    _check(handshake_guard.finish_handle_close(
        close, outcome=HandleCloseOutcome.CLOSED
    ) is RetirementResult.PENDING,
           "connect lease was released before handle cleanup returned")
    _check(not handshake_guard.end_client_connect(connect) and
           handshake_guard.usage().generation_records == 0,
           "failed handshake cleanup did not retire its captured handle")
    checks += 1

    # A neutral handshake is a full 64-byte codec frame, and short successful
    # writes must accumulate against that immutable packet before publication.
    handshake_bytes = GenerationCoordinator()
    generation = handshake_bytes.reserve_generation("handshake-bytes", identity)
    connect = handshake_bytes.begin_client_connect(generation)
    _check(handshake_bytes.bind_connect_handle(connect, 251),
           "handshake byte check did not capture its handle")
    _check(handshake_bytes.record_peer_verification(
        connect, PeerVerificationOutcome.VERIFIED),
        "handshake byte check rejected its verified peer")
    packet = encode_command(1, 1, 0.0, 0.0, 0.0, False)
    nonneutral = encode_command(2, 2, 0.0, 0.1, 0.0, True)
    _expect(InvalidTransitionError,
            lambda: handshake_bytes.begin_frame(
                generation, "write", handshake=True, handshake_packet=b"\\0"),
            "short packet was accepted as a connect handshake")
    _expect(InvalidTransitionError,
            lambda: handshake_bytes.begin_frame(
                generation, "write", handshake=True,
                handshake_packet=nonneutral),
            "non-neutral packet was accepted as a connect handshake")
    frame = handshake_bytes.begin_frame(
        generation, "write", handshake=True, handshake_packet=packet)
    frame_call = handshake_bytes.begin_frame_call(frame)
    first_chunk = handshake_bytes.reserve_operation(
        frame_call, 2, payload_bytes=packet[:1])
    _create_event(handshake_bytes, first_chunk)
    submit = handshake_bytes.begin_api(first_chunk, ApiKind.SUBMIT)
    handshake_bytes.finish_api(
        submit, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(
            submit, first_chunk, transferred_bytes=1))
    _expect(InvalidTransitionError,
            lambda: handshake_bytes.record_neutral_handshake(
                connect, first_chunk),
            "one transmitted byte was accepted as a complete neutral handshake")
    close_event = handshake_bytes.begin_event_close(first_chunk)
    handshake_bytes.finish_event_close(
        close_event, outcome=EventCloseOutcome.CLOSED)
    last_chunk = handshake_bytes.reserve_operation(
        frame_call, len(packet), payload_bytes=packet[1:])
    _create_event(handshake_bytes, last_chunk)
    submit = handshake_bytes.begin_api(last_chunk, ApiKind.SUBMIT)
    handshake_bytes.finish_api(
        submit, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(
            submit, last_chunk, transferred_bytes=len(packet) - 1))
    handshake_bytes.record_neutral_handshake(connect, last_chunk)
    close_event = handshake_bytes.begin_event_close(last_chunk)
    handshake_bytes.finish_event_close(
        close_event, outcome=EventCloseOutcome.CLOSED)
    handshake_bytes.end_frame_call(frame_call)
    handshake_bytes.release_frame(frame)
    _check(handshake_bytes.finish_client_connect(
        connect, ConnectOutcome.SUCCESS),
        "complete neutral handshake did not permit connect completion")
    _check(handshake_bytes.end_client_connect(connect),
           "complete neutral handshake did not publish its generation")
    _release_generation(handshake_bytes, generation)

    # A terminal ERROR_OPERATION_ABORTED may carry an output byte count, but it
    # must not advance a handshake frame or publish an incomplete packet.
    cancelled_handshake = GenerationCoordinator()
    generation = cancelled_handshake.reserve_generation(
        "cancelled-handshake", identity)
    connect = cancelled_handshake.begin_client_connect(generation)
    _check(cancelled_handshake.bind_connect_handle(connect, 252),
           "cancelled handshake did not capture its handle")
    _check(cancelled_handshake.record_peer_verification(
        connect, PeerVerificationOutcome.VERIFIED),
        "cancelled handshake peer verification was rejected")
    frame = cancelled_handshake.begin_frame(
        generation, "write", handshake=True, handshake_packet=packet)
    frame_call = cancelled_handshake.begin_frame_call(frame)
    accepted = cancelled_handshake.reserve_operation(
        frame_call, 33, payload_bytes=packet[:32])
    _create_event(cancelled_handshake, accepted)
    submit = cancelled_handshake.begin_api(accepted, ApiKind.SUBMIT)
    cancelled_handshake.finish_api(
        submit, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(submit, accepted, transferred_bytes=32))
    _check(cancelled_handshake.handshake_progress(frame) == 32,
           "successful partial handshake count was not recorded")
    close_event = cancelled_handshake.begin_event_close(accepted)
    cancelled_handshake.finish_event_close(
        close_event, outcome=EventCloseOutcome.CLOSED)
    cancelled = cancelled_handshake.reserve_operation(
        frame_call, 33, payload_bytes=packet[32:])
    _create_event(cancelled_handshake, cancelled)
    submit = cancelled_handshake.begin_api(cancelled, ApiKind.SUBMIT)
    cancelled_handshake.finish_api(submit, ApiOutcome.PENDING)
    result = cancelled_handshake.begin_api(cancelled, ApiKind.RESULT)
    cancelled_handshake.finish_api(
        result, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(
            result, cancelled, TerminalKind.CANCELLED, transferred_bytes=32))
    _check(cancelled_handshake.handshake_progress(frame) == 32,
           "cancelled 995 byte count was counted as successful handshake data")
    _expect(InvalidTransitionError,
            lambda: cancelled_handshake.record_neutral_handshake(connect, cancelled),
            "cancelled partial handshake was accepted as complete")
    _expect(InvalidTransitionError,
            lambda: cancelled_handshake.reserve_operation(
                frame_call, 33, payload_bytes=packet[32:]),
            "retired handshake accepted another write chunk")
    close_event = cancelled_handshake.begin_event_close(cancelled)
    cancelled_handshake.finish_event_close(
        close_event, outcome=EventCloseOutcome.CLOSED)
    cancelled_handshake.end_frame_call(frame_call)
    cancelled_handshake.release_frame(frame)
    _check(not cancelled_handshake.finish_client_connect(
        connect, ConnectOutcome.FAILED_WITH_HANDLE),
        "cancelled handshake was published as connected")
    close_handle = cancelled_handshake.begin_handle_close(
        generation, during_connect=connect)
    _check(cancelled_handshake.finish_handle_close(
        close_handle, outcome=HandleCloseOutcome.CLOSED
    ) is RetirementResult.PENDING,
           "connect cleanup released its lease before ending")
    _check(not cancelled_handshake.end_client_connect(connect),
           "cancelled handshake cleanup published its generation")
    checks += 1

    # Frame calls span cleanup; each chunk keeps one generation, handle,
    # OVERLAPPED cookie, and event cookie. A second read frame cannot interleave.
    frames = GenerationCoordinator()
    generation = _connect(frames, "frame-client", identity, 303)
    frame = frames.begin_frame(generation, "read")
    frame_call = frames.begin_frame_call(frame)
    _expect(InvalidTransitionError,
            lambda: frames.release_frame(frame),
            "frame was released while its outer read call was active")
    _expect(ResourceLimitError,
            lambda: frames.begin_frame(generation, "read"),
            "a second same-direction frame interleaved")
    first = frames.reserve_operation(frame_call, 256)
    _create_event(frames, first)
    submit = frames.begin_api(first, ApiKind.SUBMIT)
    cancel = frames.begin_api(first, ApiKind.CANCEL)
    _check(cancel.handle_cookie == submit.handle_cookie == 303 and
           cancel.event_cookie is first.event_cookie and
           cancel.overlapped_cookie is first.overlapped_cookie,
           "concurrent cancel lost the operation's captured resources")
    frames.finish_api(cancel, ApiOutcome.CANCEL_NO_MATCH)
    _check(frames.operation_state(first) is OperationState.SUBMITTING,
           "CancelIoEx ERROR_NOT_FOUND was treated as completion")
    _expect(InvalidTransitionError,
            lambda: frames.begin_api(first, ApiKind.RESULT),
            "result query started before submit returned")
    frames.finish_api(submit, ApiOutcome.PENDING)
    pending = frames.begin_api(first, ApiKind.RESULT)
    frames.finish_api(pending, ApiOutcome.PENDING)
    terminal_call = frames.begin_api(first, ApiKind.RESULT)
    wrong = TerminalEvidence(
        api_call=terminal_call,
        handle_cookie=303,
        event_cookie=EventCookie(999),
        overlapped_cookie=first.overlapped_cookie,
        result=TerminalKind.SUCCESS,
        win32_error=0,
        transferred_bytes=first.requested_bytes,
    )
    _expect(InvalidTransitionError,
            lambda: frames.finish_api(
                terminal_call, ApiOutcome.TERMINAL, evidence=wrong),
            "foreign event evidence completed this operation")
    wrong_status = TerminalEvidence(
        api_call=terminal_call,
        handle_cookie=first.handle_cookie,
        event_cookie=first.event_cookie,
        overlapped_cookie=first.overlapped_cookie,
        result=TerminalKind.SUCCESS,
        win32_error=996,
        transferred_bytes=first.requested_bytes,
    )
    _expect(InvalidTransitionError,
            lambda: frames.finish_api(
                terminal_call, ApiOutcome.TERMINAL, evidence=wrong_status),
            "ERROR_IO_INCOMPLETE was accepted as terminal")
    invalid_handle = TerminalEvidence(
        api_call=terminal_call,
        handle_cookie=first.handle_cookie,
        event_cookie=first.event_cookie,
        overlapped_cookie=first.overlapped_cookie,
        result=TerminalKind.SUCCESS,
        win32_error=6,
        transferred_bytes=first.requested_bytes,
    )
    _expect(InvalidTransitionError,
            lambda: frames.finish_api(
                terminal_call, ApiOutcome.TERMINAL, evidence=invalid_handle),
            "invalid-handle result was accepted as terminal")
    correct = _terminal_evidence(terminal_call, first)
    frames.finish_api(terminal_call, ApiOutcome.TERMINAL, evidence=correct)
    consumer = frames.begin_consumer(first)
    _expect(InvalidTransitionError,
            lambda: frames.begin_event_close(first),
            "event close began before the Python consumer copied the buffer")
    frames.abort_consumer(consumer)
    _check(frames.usage().tracked_buffer_bytes == 256,
           "consumer exception released the read buffer")
    consumer = frames.begin_consumer(first)
    frames.finish_consumer(consumer)
    close_event = frames.begin_event_close(first)
    forged_close = EventCloseCall(
        close_event.identifier, close_event.operation_id,
        close_event.event_cookie, close_event.overlapped_cookie)
    _expect(InvalidTransitionError,
            lambda: frames.finish_event_close(
                forged_close, outcome=EventCloseOutcome.CLOSED),
            "forged event-close token consumed the original close")
    frames.finish_event_close(close_event, outcome=EventCloseOutcome.CLOSED)
    second = frames.reserve_operation(frame_call, 1)
    _check(second.frame_id == first.frame_id and
           second.handle_cookie == first.handle_cookie and
           second.event_cookie is not first.event_cookie and
           second.overlapped_cookie is not first.overlapped_cookie,
           "next frame chunk changed resource identity")
    _create_event(frames, second)
    frames.abandon_unsubmitted(second)
    close_event = frames.begin_event_close(second)
    frames.finish_event_close(close_event, outcome=EventCloseOutcome.CLOSED)
    frames.end_frame_call(frame_call)
    _expect(InvalidTransitionError,
            lambda: frames.end_frame_call(frame_call),
            "frame call token was consumed more than once")
    frames.release_frame(frame)
    _release_generation(frames, generation)
    checks += 1

    # Two slots and the 513-byte combined request budget preserve one maximum
    # read allocation (256) and one maximum bytes-based write allocation (257).
    budget = GenerationCoordinator()
    generation = _connect(budget, "budget", identity, 404)
    read_frame = budget.begin_frame(generation, "read")
    write_frame = budget.begin_frame(generation, "write")
    read_call = budget.begin_frame_call(read_frame)
    write_call = budget.begin_frame_call(write_frame)
    read_op = budget.reserve_operation(read_call, 256)
    write_op = budget.reserve_operation(write_call, 257)
    _create_event(budget, read_op)
    _create_event(budget, write_op)
    usage = budget.usage()
    _check((usage.operation_records, usage.tracked_buffer_bytes,
            usage.event_slots) == (2, 513, 2),
           f"full read/write reservation was not accounted: {usage!r}")
    read_submit = budget.begin_api(read_op, ApiKind.SUBMIT)
    write_submit = budget.begin_api(write_op, ApiKind.SUBMIT)
    budget.begin_retirement(generation)
    early_cancel = budget.begin_api(read_op, ApiKind.CANCEL)
    _check(budget.finish_api(read_submit, ApiOutcome.PENDING),
           "retirement did not request cancellation after late submit")
    _check(budget.finish_api(write_submit, ApiOutcome.PENDING),
           "write retirement did not request cancellation after late submit")
    _check(budget.finish_api(early_cancel, ApiOutcome.CANCEL_NO_MATCH),
           "pre-return cancellation incorrectly cleared cancel-after-submit")
    read_cancel = budget.begin_api(read_op, ApiKind.CANCEL)
    read_wait = budget.begin_api(read_op, ApiKind.WAIT)
    budget.finish_api(read_cancel, ApiOutcome.CANCEL_REQUESTED)
    budget.finish_api(read_wait, ApiOutcome.WAIT_SIGNALED)
    _check(budget.operation_state(read_op) is OperationState.PENDING,
           "wait signal or cancel request was treated as terminal")
    read_result = budget.begin_api(read_op, ApiKind.RESULT)
    budget.finish_api(
        read_result, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(read_result, read_op))
    write_cancel = budget.begin_api(write_op, ApiKind.CANCEL)
    budget.finish_api(write_cancel, ApiOutcome.CANCEL_REQUESTED)
    write_result = budget.begin_api(write_op, ApiKind.RESULT)
    budget.finish_api(
        write_result, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(write_result, write_op))
    consumer = budget.begin_consumer(read_op)
    budget.finish_consumer(consumer)
    close_event = budget.begin_event_close(read_op)
    budget.finish_event_close(close_event, outcome=EventCloseOutcome.CLOSED)
    close_event = budget.begin_event_close(write_op)
    budget.finish_event_close(close_event, outcome=EventCloseOutcome.CLOSED)
    budget.end_frame_call(read_call)
    budget.end_frame_call(write_call)
    budget.release_frame(read_frame)
    budget.release_frame(write_frame)
    _release_generation(budget, generation)
    checks += 1

    # Unknown CreateEvent handoff is quarantined before any submission. New
    # generations are rejected rather than consuming the remaining direction.
    create_fault = GenerationCoordinator()
    generation = _connect(create_fault, "create-fault", identity, 505)
    frame = create_fault.begin_frame(generation, "read")
    frame_call = create_fault.begin_frame_call(frame)
    operation = create_fault.reserve_operation(frame_call, 256)
    create = create_fault.begin_event_create(operation)
    create_fault.finish_event_create(
        create, outcome=EventCreateOutcome.UNKNOWN, event_cookie=None)
    _check(create_fault.generation_state(generation) is GenerationState.RETIRING,
           "unknown event creation did not retire the active generation")
    _expect(InvalidTransitionError,
            lambda: create_fault.begin_api(operation, ApiKind.SUBMIT),
            "operation submitted with an unknown event")
    create_fault.abandon_unsubmitted(operation)
    _check(create_fault.usage().quarantined_events == 1 and
           create_fault.usage().tracked_buffer_bytes == 0,
           "unknown event handoff lost its event credit or retained unused buffer")
    create_fault.end_frame_call(frame_call)
    create_fault.release_frame(frame)
    _release_generation(create_fault, generation)
    _expect(ResourceLimitError,
            lambda: create_fault.reserve_generation("new", identity),
            "new generation did not reserve both directional slots")

    # A mismatched CreateEvent handoff quarantines before the one-shot call
    # token is consumed; it cannot be retried or used for submission.
    event_mismatch = GenerationCoordinator()
    generation = _connect(event_mismatch, "event-mismatch", identity, 506)
    frame = event_mismatch.begin_frame(generation, "read")
    frame_call = event_mismatch.begin_frame_call(frame)
    operation = event_mismatch.reserve_operation(frame_call, 256)
    create = event_mismatch.begin_event_create(operation)
    _expect(InvalidTransitionError,
            lambda: event_mismatch.finish_event_create(
                create, outcome=EventCreateOutcome.CREATED,
                event_cookie=EventCookie(999)),
            "foreign event cookie was accepted")
    _check(event_mismatch.generation_state(generation) is GenerationState.RETIRING,
           "mismatched event handoff did not retire the generation")
    _expect(InvalidTransitionError,
            lambda: event_mismatch.begin_event_create(operation),
            "unknown event creation was retried")
    _expect(InvalidTransitionError,
            lambda: event_mismatch.begin_api(operation, ApiKind.SUBMIT),
            "operation with unknown event creation was submitted")
    event_mismatch.abandon_unsubmitted(operation)
    _check(event_mismatch.usage().quarantined_events == 1 and
           event_mismatch.usage().tracked_buffer_bytes == 0,
           "mismatched event handoff was not quarantined before release")
    event_mismatch.end_frame_call(frame_call)
    event_mismatch.release_frame(frame)
    _release_generation(event_mismatch, generation)
    _expect(ResourceLimitError,
            lambda: event_mismatch.reserve_generation("new", identity),
            "mismatched event handoff released its reserved slot")
    checks += 1

    # A pending operation remains owned after BaseException; confirmed terminal
    # completion permits buffer retirement, while unknown event close quarantines
    # that direction and blocks future full-capacity generation admission.
    retirement = GenerationCoordinator()
    generation = _connect(retirement, "retirement", identity, 606)
    frame = retirement.begin_frame(generation, "read")
    frame_call = retirement.begin_frame_call(frame)
    operation = retirement.reserve_operation(frame_call, 256)
    _create_event(retirement, operation)
    submit = retirement.begin_api(operation, ApiKind.SUBMIT)
    retirement.abort_api(submit)
    _check(retirement.operation_state(operation) is OperationState.UNKNOWN and
           retirement.usage().tracked_buffer_bytes == 256,
           "BaseException-like API abort released an unknown operation")
    _check(retirement.begin_retirement(generation) is RetirementResult.UNKNOWN,
           "unknown operation did not fail closed")
    failed_wait = retirement.begin_api(operation, ApiKind.WAIT)
    retirement.finish_api(failed_wait, ApiOutcome.WAIT_FAILED)
    _check(retirement.operation_state(operation) is OperationState.UNKNOWN and
           retirement.usage().tracked_buffer_bytes == 256,
           "WAIT_FAILED released an unknown operation")
    _expect(InvalidTransitionError,
            lambda: retirement.begin_handle_close(generation),
            "file handle closed before native terminal evidence")
    query = retirement.begin_api(operation, ApiKind.RESULT)
    retirement.finish_api(
        query, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(
            query, operation, TerminalKind.CANCELLED, transferred_bytes=12))
    _expect(InvalidTransitionError,
            lambda: retirement.begin_consumer(operation),
            "cancelled read buffer was exposed to the parser")
    discard = retirement.begin_discard(operation)
    retirement.abort_discard(discard)
    _check(retirement.usage().tracked_buffer_bytes == 256,
           "interrupted discard released the cancelled read buffer")
    discard = retirement.begin_discard(operation)
    retirement.finish_discard(discard)
    close_event = retirement.begin_event_close(operation)
    retirement.finish_event_close(
        close_event, outcome=EventCloseOutcome.UNKNOWN)
    _check(retirement.usage().operation_records == 0 and
           retirement.usage().tracked_buffer_bytes == 0 and
           retirement.usage().read_slot_quarantined,
           "terminal consumer or event quarantine accounting is wrong")
    _expect(InvalidTransitionError,
            lambda: retirement.begin_event_close(operation),
            "unknown event close was retried")
    retirement.end_frame_call(frame_call)
    retirement.release_frame(frame)
    _release_generation(retirement, generation)
    _expect(ResourceLimitError,
            lambda: retirement.reserve_generation("new-owner", identity),
            "quarantined read slot allowed a generation without read/write reserve")
    checks += 1

    # An untrusted/aborted status read retires the whole generation atomically;
    # a concurrent or later heartbeat write cannot start on that generation.
    for number, trigger in enumerate(("wait-failed", "api-abort"), start=0):
        status_fault = GenerationCoordinator()
        generation = _connect(
            status_fault, f"status-fault-{trigger}", identity, 650 + number)
        read_frame = status_fault.begin_frame(generation, "read")
        write_frame = status_fault.begin_frame(generation, "write")
        read_call = status_fault.begin_frame_call(read_frame)
        write_call = status_fault.begin_frame_call(write_frame)
        read_op = status_fault.reserve_operation(read_call, 256)
        write_op = status_fault.reserve_operation(write_call, 257)
        _create_event(status_fault, read_op)
        _create_event(status_fault, write_op)
        read_submit = status_fault.begin_api(read_op, ApiKind.SUBMIT)
        if trigger == "wait-failed":
            status_fault.finish_api(read_submit, ApiOutcome.PENDING)
            wait_call = status_fault.begin_api(read_op, ApiKind.WAIT)
            status_fault.finish_api(wait_call, ApiOutcome.WAIT_FAILED)
        else:
            status_fault.abort_api(read_submit)
        _check(status_fault.generation_state(generation) is GenerationState.RETIRING,
               f"{trigger} did not retire the generation under the broker lock")
        _expect(InvalidTransitionError,
                lambda: status_fault.begin_api(write_op, ApiKind.SUBMIT),
                f"{trigger} still permitted a heartbeat write on the retired generation")
        cancel = status_fault.begin_api(read_op, ApiKind.CANCEL)
        status_fault.finish_api(cancel, ApiOutcome.CANCEL_REQUESTED)
        result = status_fault.begin_api(read_op, ApiKind.RESULT)
        status_fault.finish_api(
            result, ApiOutcome.TERMINAL,
            evidence=_terminal_evidence(result, read_op, TerminalKind.CANCELLED))
        _expect(InvalidTransitionError,
                lambda: status_fault.begin_consumer(read_op),
                f"{trigger} exposed cancelled status bytes to the parser")
        discard = status_fault.begin_discard(read_op)
        status_fault.finish_discard(discard)
        close_event = status_fault.begin_event_close(read_op)
        status_fault.finish_event_close(
            close_event, outcome=EventCloseOutcome.CLOSED)
        status_fault.abandon_unsubmitted(write_op)
        close_event = status_fault.begin_event_close(write_op)
        status_fault.finish_event_close(
            close_event, outcome=EventCloseOutcome.CLOSED)
        status_fault.end_frame_call(read_call)
        status_fault.end_frame_call(write_call)
        status_fault.release_frame(read_frame)
        status_fault.release_frame(write_frame)
        _release_generation(status_fault, generation)
    checks += 1

    # Close-handle result is one-shot. Unknown numeric-handle ownership blocks
    # both retry and replacement.
    close_fault = GenerationCoordinator()
    generation = _connect(close_fault, "close-fault", identity, 707)
    close_fault.begin_retirement(generation)
    close_call = close_fault.begin_handle_close(generation)
    _check(close_call.handle_cookie == 707,
           "handle-close call lost its captured handle")
    _check(close_fault.finish_handle_close(
        close_call, outcome=HandleCloseOutcome.UNKNOWN
    ) is RetirementResult.UNKNOWN, "unknown handle close was reported drained")
    _expect(InvalidTransitionError,
            lambda: close_fault.begin_handle_close(generation),
            "unknown handle close was retried")
    _expect(OwnershipBusyError,
            lambda: close_fault.reserve_generation("new-owner", identity),
            "unknown handle close released endpoint ownership")
    checks += 1

    # Invalid connect result pairings keep the original one-shot lease available
    # for cleanup; a known no-handle failure can retire without closing None.
    pairing = GenerationCoordinator()
    generation = pairing.reserve_generation("pairing", identity)
    call = pairing.begin_client_connect(generation)
    _expect(InvalidTransitionError,
            lambda: pairing.finish_client_connect(call, ConnectOutcome.SUCCESS),
            "connect published success without a handle")
    _check(pairing.bind_connect_handle(call, 808),
           "invalid outcome consumed the connect lease")
    _expect(InvalidTransitionError,
            lambda: pairing.finish_client_connect(call, ConnectOutcome.FAILED_NO_HANDLE),
            "known no-handle result accepted an existing handle")
    _check(not pairing.finish_client_connect(
        call, ConnectOutcome.FAILED_WITH_HANDLE),
        "failed connect with a handle was published")
    close_fault = pairing.begin_handle_close(generation, during_connect=call)
    _check(pairing.finish_handle_close(
        close_fault, outcome=HandleCloseOutcome.CLOSED
    ) is RetirementResult.PENDING,
           "failed connect released its cleanup token before close returned")
    _check(not pairing.end_client_connect(call),
           "failed connect was published after cleanup")
    no_handle = GenerationCoordinator()
    generation = no_handle.reserve_generation("no-handle", identity)
    connect = no_handle.begin_client_connect(generation)
    _check(not no_handle.finish_client_connect(
        connect, ConnectOutcome.FAILED_NO_HANDLE),
        "known failure without a handle was published")
    _expect(InvalidTransitionError,
            lambda: no_handle.begin_client_connect(generation),
            "same generation retried connect after a known failure")
    _check(not no_handle.end_client_connect(connect) and
           no_handle.usage().generation_records == 0,
           "known no-handle connect failure did not release its lease")
    checks += 1

    # Coordinator records are removed after successful retirement; IDs are
    # bounded monotonic counters rather than an unbounded generation history.
    cycles = GenerationCoordinator()
    for number in range(24):
        generation = _connect(cycles, f"cycle-{number}", identity, 900 + number)
        _release_generation(cycles, generation)
        _check(cycles.usage().generation_records == 0,
               "drained generation record remained in the broker")
    checks += 1

    class ReentrantIdentity(ProviderIdentity):
        def __hash__(self):
            raise AssertionError("provider-defined hash must never run")

    malicious = ReentrantIdentity("provider", "endpoint")
    _expect(ValueError,
            lambda: GenerationCoordinator().reserve_generation("evil", malicious),
            "provider identity subclass bypassed exact-type validation")

    class BadDirection(str):
        def __eq__(self, other):
            raise AssertionError("custom direction equality must never run")

    direction_check = GenerationCoordinator()
    generation = _connect(direction_check, "direction", identity, 990)
    _expect(ValueError,
            lambda: direction_check.begin_frame(generation, BadDirection("read")),
            "custom direction string bypassed exact-type validation")
    _release_generation(direction_check, generation)
    checks += 1

    # Cancel UNKNOWN before SUBMIT returns must not allow an early result query
    # or let a late PENDING submission erase uncertainty/cancel-after-submit.
    submit_race = GenerationCoordinator()
    generation = _connect(submit_race, "submit-cancel-race", identity, 991)
    frame = submit_race.begin_frame(generation, "read")
    frame_call = submit_race.begin_frame_call(frame)
    operation = submit_race.reserve_operation(frame_call, 256)
    _create_event(submit_race, operation)
    submit = submit_race.begin_api(operation, ApiKind.SUBMIT)
    early_cancel = submit_race.begin_api(operation, ApiKind.CANCEL)
    submit_race.finish_api(early_cancel, ApiOutcome.UNKNOWN)
    _check(submit_race.operation_state(operation) is OperationState.UNKNOWN,
           "unknown early cancellation did not quarantine the operation")
    _expect(InvalidTransitionError,
            lambda: submit_race.begin_api(operation, ApiKind.WAIT),
            "WAIT began before the original submit returned")
    _expect(InvalidTransitionError,
            lambda: submit_race.begin_api(operation, ApiKind.RESULT),
            "RESULT began before the original submit returned")
    _check(submit_race.finish_api(submit, ApiOutcome.PENDING),
           "late pending submit lost its post-submit cancellation obligation")
    _check(submit_race.operation_state(operation) is OperationState.UNKNOWN,
           "late pending submit erased earlier uncertainty")
    cancel = submit_race.begin_api(operation, ApiKind.CANCEL)
    submit_race.finish_api(cancel, ApiOutcome.CANCEL_REQUESTED)
    result = submit_race.begin_api(operation, ApiKind.RESULT)
    submit_race.finish_api(
        result, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(result, operation, TerminalKind.CANCELLED))
    discard = submit_race.begin_discard(operation)
    submit_race.finish_discard(discard)
    close_event = submit_race.begin_event_close(operation)
    submit_race.finish_event_close(
        close_event, outcome=EventCloseOutcome.CLOSED)
    submit_race.end_frame_call(frame_call)
    submit_race.release_frame(frame)
    _release_generation(submit_race, generation)

    # Inject terminal bookkeeping that cannot be reached through the public
    # transition API while SUBMIT is outstanding. A later PENDING return must
    # invalidate that impossible evidence and retain native resource credits.
    late_pending = GenerationCoordinator()
    generation = _connect(late_pending, "late-pending-after-terminal", identity, 992)
    frame = late_pending.begin_frame(generation, "read")
    frame_call = late_pending.begin_frame_call(frame)
    operation = late_pending.reserve_operation(frame_call, 256)
    _create_event(late_pending, operation)
    submit = late_pending.begin_api(operation, ApiKind.SUBMIT)
    operation_record = late_pending._operations[operation.identifier]
    operation_record.state = OperationState.TERMINAL
    operation_record.terminal_result = TerminalKind.SUCCESS
    _check(late_pending.finish_api(submit, ApiOutcome.PENDING),
           "late pending submit did not request cancellation after premature terminal state")
    _check(late_pending.operation_state(operation) is OperationState.UNKNOWN and
           late_pending.generation_state(generation) is GenerationState.RETIRING and
           late_pending.usage().tracked_buffer_bytes == 256,
           "late pending submit released or trusted impossible early terminal state")
    cancel = late_pending.begin_api(operation, ApiKind.CANCEL)
    late_pending.finish_api(cancel, ApiOutcome.CANCEL_REQUESTED)
    result = late_pending.begin_api(operation, ApiKind.RESULT)
    late_pending.finish_api(
        result, ApiOutcome.TERMINAL,
        evidence=_terminal_evidence(result, operation, TerminalKind.CANCELLED))
    discard = late_pending.begin_discard(operation)
    late_pending.finish_discard(discard)
    close_event = late_pending.begin_event_close(operation)
    late_pending.finish_event_close(
        close_event, outcome=EventCloseOutcome.CLOSED)
    late_pending.end_frame_call(frame_call)
    late_pending.release_frame(frame)
    _release_generation(late_pending, generation)
    checks += 1

    # The combined service broker reserves independent Control.v1 and UI.v1
    # headroom, while unknown or aliased provider identities remain exclusive.
    app_broker = ApplicationServiceBroker()
    control_identity = ProviderIdentity("ets2ap", "control-v1")
    ui_identity = ProviderIdentity("ets2ap", "ui-v1")
    control_lease = app_broker.reserve(
        ApplicationService.CONTROL_V1, control_identity)
    _check(app_broker.retire(
        control_lease, RetirementResult.UNKNOWN) is RetirementResult.UNKNOWN,
        "Control.v1 quarantine was not retained")
    _expect(OwnershipBusyError,
            lambda: app_broker.reserve(
                ApplicationService.CONTROL_V1, control_identity),
            "Control.v1 quarantine allowed a replacement generation")
    ui_lease = app_broker.reserve(ApplicationService.UI_V1, ui_identity)
    _check(app_broker.state(ui_lease) is ServiceLeaseState.ACTIVE,
           "Control.v1 quarantine disabled new UI.v1 admission")
    usage = app_broker.usage()
    _check((usage.operation_slots, usage.event_slots,
            usage.tracked_buffer_bytes, usage.pipe_handles) ==
           (3, 3, 66_054, 2),
           f"combined service reservations exceeded or missed their budgets: {usage!r}")
    app_broker.retire(ui_lease, RetirementResult.PENDING)
    app_broker.retire(ui_lease, RetirementResult.DRAINED)
    usage = app_broker.usage()
    _check((usage.operation_slots, usage.event_slots,
            usage.tracked_buffer_bytes, usage.pipe_handles,
            usage.control_state, usage.ui_state) ==
           (2, 2, 513, 1, ServiceLeaseState.UNKNOWN, None),
           "draining UI.v1 released or changed Control.v1 quarantine credits")
    reverse = ApplicationServiceBroker()
    ui_fault = reverse.reserve(ApplicationService.UI_V1, ui_identity)
    reverse.retire(ui_fault, RetirementResult.UNKNOWN)
    control_after_ui_fault = reverse.reserve(
        ApplicationService.CONTROL_V1, control_identity)
    _check(reverse.state(control_after_ui_fault) is ServiceLeaseState.ACTIVE and
           reverse.usage().ui_state is ServiceLeaseState.UNKNOWN,
           "UI.v1 quarantine disabled the independent Control.v1 admission")
    reverse.retire(control_after_ui_fault, RetirementResult.PENDING)
    reverse.retire(control_after_ui_fault, RetirementResult.DRAINED)
    exclusive = ApplicationServiceBroker()
    opaque = exclusive.reserve(ApplicationService.CONTROL_V1, None)
    _expect(OwnershipBusyError,
            lambda: exclusive.reserve(ApplicationService.UI_V1, ui_identity),
            "unknown provider identity did not hold exclusive broker ownership")
    _expect(InvalidTransitionError,
            lambda: exclusive.retire(opaque, RetirementResult.DRAINED),
            "active service lease drained without entering retirement")
    exclusive.retire(opaque, RetirementResult.UNKNOWN)
    _check(exclusive.retire(
        opaque, RetirementResult.PENDING) is RetirementResult.UNKNOWN,
        "UNKNOWN provider retirement was downgraded to PENDING")
    _check(exclusive.retire(
        opaque, RetirementResult.DRAINED) is RetirementResult.DRAINED,
        "confirmed drained unknown lease did not release its reservation")
    opaque_ui = exclusive.reserve(ApplicationService.UI_V1, ui_identity)
    _expect(OwnershipBusyError,
            lambda: exclusive.reserve(
                ApplicationService.CONTROL_V1, ui_identity),
            "same canonical provider identity was allowed to alias two services")
    exclusive.retire(opaque_ui, RetirementResult.PENDING)
    exclusive.retire(opaque_ui, RetirementResult.DRAINED)
    checks += 1

    return checks
