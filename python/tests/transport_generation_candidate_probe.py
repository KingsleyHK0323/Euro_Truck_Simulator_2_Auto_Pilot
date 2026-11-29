"""Direct non-runner synthetic checks for transport_generation_candidate."""
from __future__ import annotations

import threading

from transport_generation_candidate import (
    CompletionEvidence,
    GenerationBusyError,
    GenerationCoordinator,
    InvalidTransitionError,
    OperationState,
    ProviderIdentity,
    ResourceLimitError,
    RetirementResult,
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


def run_candidate_checks() -> int:
    checks = 0
    identity = ProviderIdentity("fake", "pipe-A")

    # Same-endpoint reservation is atomic and happens before provider I/O.
    coordinator = GenerationCoordinator()
    barrier = threading.Barrier(3)
    results = []

    def reserve(client_key: str) -> None:
        try:
            barrier.wait(timeout=2.0)
            results.append(coordinator.reserve_generation(client_key, identity))
        except BaseException as error:
            results.append(error)

    workers = [
        threading.Thread(target=reserve, args=("client-A",), daemon=True),
        threading.Thread(target=reserve, args=("client-B",), daemon=True),
    ]
    try:
        for worker in workers:
            worker.start()
        barrier.wait(timeout=2.0)
    finally:
        barrier.abort()
        for worker in workers:
            if worker.ident is not None:
                worker.join(3.0)
    _check(not any(worker.is_alive() for worker in workers),
           "reservation worker did not terminate")
    winners = [item for item in results if not isinstance(item, BaseException)]
    _check(len(winners) == 1, "same endpoint had more than one owner")
    _check(sum(isinstance(item, GenerationBusyError) for item in results) == 1,
           "losing reservation was not explicitly rejected")
    winner = winners[0]
    coordinator.begin_close(winner)
    _check(coordinator.confirm_handle_close(winner, succeeded=True)
           is RetirementResult.DRAINED, "empty generation did not drain")
    checks += 1

    # Unknown wrappers share an exclusive slot; a late connect cannot activate.
    late = coordinator.reserve_generation("late-client", None)
    coordinator.begin_connect_call(late)
    _check(coordinator.begin_close(late) is RetirementResult.PENDING,
           "close did not invalidate CONNECTING")
    _check(not coordinator.bind_handle(late, 101),
           "late handle was incorrectly publishable")
    coordinator.end_connect_call(late)
    _expect(InvalidTransitionError, lambda: coordinator.activate(late),
            "late connect activated after close")
    _expect(GenerationBusyError,
            lambda: coordinator.reserve_generation("alias-wrapper", None),
            "unknown provider alias bypassed exclusive slot")
    _check(coordinator.confirm_handle_close(late, succeeded=True)
           is RetirementResult.DRAINED, "late handle did not retire")
    replacement = coordinator.reserve_generation("alias-wrapper", None)
    _check(coordinator.bind_handle(replacement, 202),
           "new generation was not publishable")
    coordinator.activate(replacement)
    fresh_frame = coordinator.begin_frame(replacement, "read")
    _check(fresh_frame.handle_cookie == 202 and
           late.identifier != replacement.identifier,
           "new frame did not capture the new generation")
    coordinator.release_frame(fresh_frame)
    coordinator.begin_close(replacement)
    coordinator.confirm_handle_close(replacement, succeeded=True)
    checks += 1

    # A complete frame retains its captured handle; cancel does not retire I/O.
    frames = GenerationCoordinator()
    generation = frames.reserve_generation("reader", identity)
    frames.bind_handle(generation, 303)
    frames.activate(generation)
    frame = frames.begin_frame(generation, "read")
    read_op = frames.begin_operation(frame, 256)
    _check(read_op.handle_cookie == frame.handle_cookie == 303,
           "operation did not capture frame handle")
    frames.api_enter(read_op)
    frames.mark_submitted(read_op)
    frames.request_cancel(read_op)
    _check(frames.operation_state(read_op) is OperationState.PENDING and
           frames.usage().tracked_buffer_bytes == 256,
           "cancel request released pending resources")
    frames.confirm_terminal(read_op, CompletionEvidence.CANCELLED)
    _expect(InvalidTransitionError,
            lambda: frames.close_event(read_op, succeeded=True),
            "event closed while native API reference remained")
    frames.api_exit(read_op)
    _check(frames.usage().operation_records == 1,
           "buffer released before the read consumer finished")
    frames.consumer_complete(read_op)
    frames.close_event(read_op, succeeded=True)
    _check(frames.usage().operation_records == 0 and
           frames.usage().tracked_buffer_bytes == 0,
           "terminal copied read did not release its record")
    next_chunk = frames.begin_operation(frame, 1)
    _check(next_chunk.handle_cookie == 303 and next_chunk.frame_id == frame.identifier,
           "next chunk changed generation")
    frames.abandon_before_submission(next_chunk, event_close_succeeded=True)
    frames.release_frame(frame)
    frames.begin_close(generation)
    _check(frames.confirm_handle_close(generation, succeeded=True)
           is RetirementResult.DRAINED, "completed frame generation did not drain")
    checks += 1

    # A 257-byte write allocation is rejected by a 256-byte buffer budget.
    limited = GenerationCoordinator(max_buffer_bytes=256)
    limited_generation = limited.reserve_generation("limited", identity)
    limited.bind_handle(limited_generation, 404)
    limited.activate(limited_generation)
    limited_frame = limited.begin_frame(limited_generation, "write")
    before = limited.usage()
    _expect(ResourceLimitError,
            lambda: limited.begin_operation(limited_frame, 257),
            "write buffer allocation exceeded neither quota nor policy")
    _check(limited.usage() == before,
           "failed pre-submit reservation consumed resource credits")
    limited.release_frame(limited_frame)
    limited.begin_close(limited_generation)
    limited.confirm_handle_close(limited_generation, succeeded=True)
    checks += 1

    # UNKNOWN retains the operation; failed event close quarantines only its slot
    # after terminal evidence and consumer/API retirement.
    quarantine = GenerationCoordinator(max_operations=1, max_buffer_bytes=513,
                                       max_event_slots=2)
    q_generation = quarantine.reserve_generation("quarantine", identity)
    quarantine.bind_handle(q_generation, 505)
    quarantine.activate(q_generation)
    q_frame = quarantine.begin_frame(q_generation, "write")
    q_op = quarantine.begin_operation(q_frame, 257)
    quarantine.api_enter(q_op)
    quarantine.mark_submitted(q_op)
    quarantine.request_cancel(q_op)
    quarantine.mark_unknown(q_op)
    quarantine.api_exit(q_op)
    quarantine.begin_close(q_generation)
    quarantine.release_frame(q_frame)
    _check(quarantine.retirement_result(q_generation) is RetirementResult.UNKNOWN,
           "unknown native result did not hold generation open")
    _expect(InvalidTransitionError,
            lambda: quarantine.confirm_handle_close(q_generation, succeeded=True),
            "file handle closed while an operation was unknown")
    held = quarantine.usage()
    _check(held.operation_records == 1 and held.tracked_buffer_bytes == 257 and
           held.event_slots == 1, "unknown operation lost resource credits")
    quarantine.confirm_terminal(q_op, CompletionEvidence.CANCELLED)
    quarantine.close_event(q_op, succeeded=False)
    released = quarantine.usage()
    _check(released.operation_records == 0 and released.tracked_buffer_bytes == 0 and
           released.event_slots == 1 and released.quarantined_events == 1,
           "unknown event close did not retain only its event credit")
    quarantine.confirm_handle_close(q_generation, succeeded=True)
    q_next = quarantine.reserve_generation("next-owner", identity)
    quarantine.bind_handle(q_next, 606)
    quarantine.activate(q_next)
    q_next_frame = quarantine.begin_frame(q_next, "write")
    _expect(ResourceLimitError,
            lambda: quarantine.begin_operation(q_next_frame, 1),
            "quarantined event slot was reused")
    quarantine.release_frame(q_next_frame)
    quarantine.begin_close(q_next)
    quarantine.confirm_handle_close(q_next, succeeded=True)
    checks += 1

    # A failed file-handle close is never retried and keeps endpoint ownership.
    handle_fault = GenerationCoordinator()
    failed_close = handle_fault.reserve_generation("close-fault", identity)
    handle_fault.bind_handle(failed_close, 707)
    handle_fault.activate(failed_close)
    handle_fault.begin_close(failed_close)
    _check(handle_fault.confirm_handle_close(failed_close, succeeded=False)
           is RetirementResult.UNKNOWN, "failed handle close was reported drained")
    _expect(InvalidTransitionError,
            lambda: handle_fault.confirm_handle_close(failed_close, succeeded=True),
            "unknown numeric handle close was retried")
    _expect(GenerationBusyError,
            lambda: handle_fault.reserve_generation("new-owner", identity),
            "new owner reused a handle with unknown close result")
    checks += 1

    return checks


# Superseded pre-review probe; do not use as lifecycle validation.
# Edited by: OpenAI-Codex_Responsible: Source_Code
