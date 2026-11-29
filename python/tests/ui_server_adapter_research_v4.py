"""Synthetic UI.v1 server adapter V4: close-to-commit handoff research.

This is not production code and does not call Win32.  It extends the V3 fake
adapter with a short-lock admission barrier and an independently rooted broker
quarantine when an event-close-to-local-commit handoff is interrupted.  It uses
private V4 lifecycle-model internals deliberately: a real broker needs a public,
atomic quarantine operation and an independently verified ownership contract.

Cancellation and stop may continue while a handoff is active; starting another
operation or completing another handoff fails closed until the current one ends.
The barrier is never held as a metadata lock across the injected kernel call.
An admitted call can still have effects after stop; known external side effects
cannot be undone.  Probes inject a single exception at selected points after the
handoff guard starts; they do not cover every Python bytecode, interruption
before that guard, repeated interruption of the handler, process termination,
or interpreter exit.  All pre-existing V3 limitations, including idle-timeout
incompatibility, apply.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass

from ui_server_adapter_research_v3 import (
    AcquisitionInterrupted, AdapterError, CloseNotAdmitted, KernelReply, ReadJob,
    ReviewAdapter as _V3Adapter, StopGate, WriteJob,
)
from ui_server_lifecycle_research_v4 import LifecycleError


@dataclass(slots=True)
class _Handoff:
    ticket: object
    phase: str = "not_started"


class ReviewAdapter(_V3Adapter):
    """An isolated review model; externally supplied fakes are not trusted OS evidence."""

    def __init__(self, kernel, **options):
        super().__init__(kernel, **options)
        self._handoff = None
        self._admissions = 0

    @contextmanager
    def _admit(self):
        with self._lock:
            if self._fatal or self._broker.state == "quarantined" or self._handoff is not None:
                raise LifecycleError("another handoff owns adapter admission")
            self._admissions += 1
        try:
            yield
        finally:
            with self._lock:
                self._admissions -= 1

    def _quarantine_handoff(self):
        # A real lifecycle broker must expose this as a documented atomic API.
        # Its owner retains the broker and synthetic handle while quarantined.
        with self._lock:
            self._fatal = True
            with self._broker._lock:
                if self._broker._state != "closed":
                    self._broker._state = "quarantined"

    def _finish_handoff(self, ticket, action):
        with self._lock:
            self._ticket_state(ticket)  # Foreign/stale tokens cannot poison this broker.
            if (self._fatal or self._broker.state == "quarantined" or
                    self._handoff is not None or self._admissions):
                raise LifecycleError("handoff admission is unavailable")
            handoff = _Handoff(ticket)
            self._handoff = handoff
        try:
            result = action()
            with self._lock:
                handoff.phase = "committed"
            return result
        except BaseException:
            with self._lock:
                if handoff.phase not in ("not_started", "not_admitted", "committed"):
                    self._quarantine_handoff()
            raise
        finally:
            with self._lock:
                if self._handoff is handoff:
                    self._handoff = None

    def _close_ticket_event(self, ticket, state, *, read_consumed=False):
        with self._lock:
            handoff = self._handoff
            if handoff is None or handoff.ticket is not ticket:
                raise LifecycleError("ticket has no matching handoff")
            handoff.phase = "admission_unknown"
            try:
                call = self._broker.begin_event_close(ticket.operation)
            except LifecycleError as error:
                # Check broker-owned state, not an exception class from a wrapper.
                # This relies on the exact synthetic broker's lock and invariants.
                with self._broker._lock:
                    try:
                        operation = self._broker._operation_for(ticket.operation)
                    except LifecycleError:
                        operation = None
                    not_admitted = (self._broker._state != "quarantined" and
                                    operation is not None and operation.event_state == "open" and
                                    operation.event_close is None)
                if not not_admitted:
                    raise
                if read_consumed and self._broker.state == "active":
                    self._broker.retire(ticket.session)
                state.finalizing = False
                handoff.phase = "not_admitted"
                raise CloseNotAdmitted("event close was not admitted") from error
            handoff.phase = "admitted"
        self._perform_capture(call)
        if self._broker.state == "quarantined":
            raise AdapterError("event close is unknown")
        with self._lock:
            handoff.phase = "closed_uncommitted"
        self._after_ticket_event_closed(ticket)

    def _after_ticket_event_closed(self, ticket):
        """Injection point for synthetic scheduling probes, not a real OS hook."""

    def finish_connect(self, ticket):
        return self._finish_handoff(ticket, lambda: super(ReviewAdapter, self).finish_connect(ticket))

    def consume_read(self, job, ticket):
        return self._finish_handoff(ticket, lambda: super(ReviewAdapter, self).consume_read(job, ticket))

    def discard(self, ticket):
        return self._finish_handoff(ticket, lambda: super(ReviewAdapter, self).discard(ticket))

    def finish_write_chunk(self, job, ticket):
        return self._finish_handoff(ticket, lambda: super(ReviewAdapter, self).finish_write_chunk(job, ticket))

    def open_server(self):
        with self._admit():
            return super().open_server()

    def begin_connect(self):
        with self._admit():
            return super().begin_connect()

    def begin_read(self, session):
        with self._admit():
            return super().begin_read(session)

    def issue_read(self, job, size):
        with self._admit():
            return super().issue_read(job, size)

    def prepare_publication(self, job):
        with self._admit():
            return super().prepare_publication(job)

    def deliver(self, job, publication, callback):
        with self._admit():
            return super().deliver(job, publication, callback)

    def end_read(self, job):
        with self._admit():
            return super().end_read(job)

    def begin_write(self, session, encoded):
        with self._admit():
            return super().begin_write(session, encoded)

    def issue_write(self, job, size):
        with self._admit():
            return super().issue_write(job, size)

    def end_write(self, job):
        with self._admit():
            return super().end_write(job)

    def disconnect(self, session):
        with self._admit():
            return super().disconnect(session)

    def close_stopped(self):
        with self._admit():
            return super().close_stopped()
