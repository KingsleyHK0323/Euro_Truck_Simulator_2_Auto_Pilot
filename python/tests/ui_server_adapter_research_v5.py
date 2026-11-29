"""Synthetic UI.v1 server adapter V5 with guarded consumer-to-commit handoff.

This subclass extends the V4 research adapter, not production.  It validates
an exact owned ticket and job before admitting a handoff; after admission, an
unexpected exception quarantines the synthetic broker even before event close.
Known event-close non-admission retains the V4 retry or retire behavior.

This is not a universal asynchronous-exception guarantee.  Exceptions before
the guarded try, during its handler, after process termination, or during
interpreter shutdown require separate treatment.  The inherited test-only
private broker quarantine is not a production API.  Idle behavior, actual Win32
completion and resource ownership, and all V3/V4 limitations remain open.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

from threading import local

from ui_server_adapter_research_v3 import ReviewAdapter as _V3Adapter
from ui_server_adapter_research_v4 import ReviewAdapter as _V4Adapter, _Handoff
from ui_server_lifecycle_research_v4 import LifecycleError


class ReviewAdapter(_V4Adapter):
    """Conservative synthetic wrapper around the V3 handoff implementation."""

    def __init__(self, kernel, **options):
        super().__init__(kernel, **options)
        self._publication_callback = local()

    def _protected(self, ticket, validate, action, *, callback_write=False):
        with self._lock:
            state = self._ticket_state(ticket)
            own_publication = (callback_write and
                               getattr(self._publication_callback, "active", False) and
                               self._admissions == 1)
            if (self._fatal or self._broker.state == "quarantined" or
                    self._handoff is not None or (self._admissions and not own_publication)):
                raise LifecycleError("handoff admission is unavailable")
            validate(state)
            handoff = _Handoff(ticket, "started")
            self._handoff = handoff
        try:
            result = action()
            with self._lock:
                handoff.phase = "committed"
            return result
        except BaseException:
            with self._lock:
                if handoff.phase not in ("not_admitted", "committed"):
                    self._quarantine_handoff()
            raise
        finally:
            with self._lock:
                if self._handoff is handoff:
                    self._handoff = None

    def finish_connect(self, ticket):
        def validate(state):
            if (ticket.kind != "connect" or state.state != "terminal" or
                    state.result not in ("success", "pipe_connected") or state.finalizing):
                raise LifecycleError("connect is not complete")
        return self._protected(ticket, validate, lambda: _V3Adapter.finish_connect(self, ticket))

    def consume_read(self, job, ticket):
        def validate(ticket_state):
            state = self._read_state(job)
            if (ticket_state.owner is not job or ticket.frame is not state.frame or not state.busy or
                    ticket_state.finalizing or ticket.kind != "read" or ticket_state.state != "terminal" or
                    ticket_state.result != "success" or type(ticket_state.count) is not int or
                    ticket_state.count <= 0):
                raise LifecycleError("read ticket is not consumable")
            # A currently active API cannot have entered a consumer.  Reject it
            # before the handoff, leaving an owned terminal ticket retryable.
            with self._broker._lock:
                operation = self._broker._operation_for(ticket.operation)
                if operation.active:
                    raise LifecycleError("read API is still in flight")
        return self._protected(ticket, validate, lambda: _V3Adapter.consume_read(self, job, ticket))

    def discard(self, ticket):
        def validate(state):
            if state.state != "terminal" or state.finalizing:
                raise LifecycleError("ticket is not terminal")
            if ticket.kind == "connect":
                raise LifecycleError("connect requires its dedicated cleanup path")
            if ticket.kind == "read":
                with self._broker._lock:
                    operation = self._broker._operation_for(ticket.operation)
                    if operation.active or operation.consumer is not None:
                        raise LifecycleError("read API is still in flight")
        return self._protected(ticket, validate, lambda: _V3Adapter.discard(self, ticket))

    def finish_write_chunk(self, job, ticket):
        def validate(ticket_state):
            state = self._write_state(job)
            if (ticket_state.owner is not job or ticket.frame is not state.frame or not state.busy or
                    ticket_state.finalizing or ticket_state.start_offset != state.offset or
                    ticket.kind != "write" or ticket_state.state != "terminal" or
                    ticket_state.result != "success" or type(ticket_state.count) is not int or
                    ticket_state.count <= 0):
                raise LifecycleError("write ticket is not complete")
        return self._protected(ticket, validate, lambda: _V3Adapter.finish_write_chunk(self, job, ticket),
                               callback_write=True)

    def deliver(self, job, publication, callback):
        def invoke(message):
            if getattr(self._publication_callback, "active", False):
                raise LifecycleError("nested publication callback is unavailable")
            self._publication_callback.active = True
            try:
                callback(message)
            finally:
                self._publication_callback.active = False
        return super().deliver(job, publication, invoke)

    def query(self, ticket):
        # Completion queries on another ticket may call the provider too.  Stop
        # and cancellation remain possible, but query waits for the handoff by
        # being rejected for an explicit later retry rather than blocking.
        with self._admit():
            return super().query(ticket)
