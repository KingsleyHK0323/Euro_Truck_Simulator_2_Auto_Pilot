"""Direct synthetic probes for V5 consumer-to-commit handoff protection.

Use an isolated short-lived interpreter.  No runner, workflow, build, native
Windows call, network, or game is used.  Injected trace exceptions are limited
to listed Python line boundaries and do not model process or interpreter exit.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

import threading

from ets2ap.ui_protocol import frame
from ui_server_adapter_research_v4 import CloseNotAdmitted
from ui_server_adapter_research_v4_probe import (
    _connected, _fresh, _interrupt, _is_quarantined, _message, _reject, _write_ticket,
)
from ui_server_adapter_research_v5 import ReviewAdapter


def direct_checks():
    checks = []

    for target in ("ticket_state.finalizing = True",
                   "self._close_ticket_event(ticket, ticket_state, read_consumed=True)",
                   "state.data.extend(data)"):
        adapter, kernel, owner, session = _connected(ReviewAdapter)
        kernel.input.extend(frame(_message()))
        read = adapter.begin_read(session)
        ticket = adapter.issue_read(read, 2)
        _interrupt(lambda: adapter.consume_read(read, ticket), "consume_read", exact_line=target)
        _is_quarantined(adapter, owner)
        _reject(lambda: adapter.begin_write(session, frame(_message())))
    checks.append("read consumer admission, delivery, and local commit interruptions quarantine")

    adapter, kernel, owner, session = _connected(ReviewAdapter)
    kernel.input.extend(frame(_message()))
    read = adapter.begin_read(session)
    ticket = adapter.issue_read(read, 2)
    _interrupt(lambda: adapter.discard(ticket), "discard", exact_line="ticket_state.finalizing = True")
    _is_quarantined(adapter, owner)
    checks.append("discard interruption after a consumed stream cannot resume")

    for target in (None, "self._close_ticket_event(ticket, ticket_state)",
                   "state.offset += ticket_state.count", "state.busy = False"):
        adapter, kernel, owner, session = _connected(ReviewAdapter)
        job, ticket = _write_ticket(adapter, session)
        _interrupt(lambda: adapter.finish_write_chunk(job, ticket), "finish_write_chunk",
                   after_close=target is None, exact_line=target)
        _is_quarantined(adapter, owner)
    checks.append("write post-close interruption remains isolated")

    for before in (False, True):
        adapter, kernel, owner = _fresh(ReviewAdapter)
        adapter.open_server()
        ticket = adapter.begin_connect()
        _interrupt(lambda: adapter.finish_connect(ticket), "finish_connect", after_close=not before,
                   exact_line="self._close_ticket_event(ticket, state)" if before else None)
        _is_quarantined(adapter, owner)
    checks.append("connect interruptions before and after event close remain isolated")

    adapter, kernel, owner, session = _connected(ReviewAdapter)
    kernel.input.extend(frame(_message()))
    read = adapter.begin_read(session)
    read_ticket = adapter.issue_read(read, 2)
    write, write_ticket = _write_ticket(adapter, session)
    _reject(lambda: adapter.consume_read(read, write_ticket))
    _reject(lambda: adapter.finish_write_chunk(write, read_ticket))
    assert adapter.state == "active" and not adapter._fatal
    adapter.consume_read(read, read_ticket)
    adapter.finish_write_chunk(write, write_ticket)
    checks.append("owned but wrong job or ticket fails before admission without quarantine")

    adapter, kernel, owner, session = _connected(ReviewAdapter)
    other, _, _, other_session = _connected(ReviewAdapter)
    foreign_job, foreign_ticket = _write_ticket(other, other_session)
    _reject(lambda: adapter.finish_write_chunk(foreign_job, foreign_ticket))
    assert adapter.state == "active" and not adapter._fatal
    checks.append("foreign ticket cannot quarantine an unrelated broker")

    adapter, kernel, owner, session = _connected(ReviewAdapter)
    kernel.submit_mode["write"] = "pending"
    job = adapter.begin_write(session, frame(_message()))
    ticket = adapter.issue_write(job, 5)
    kernel.cancel_entered, kernel.cancel_release = threading.Event(), threading.Event()
    errors = []

    def cancel():
        try:
            adapter.cancel(ticket)
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=cancel)
    worker.start()
    try:
        assert kernel.cancel_entered.wait(2)
        kernel.query_results.append(("success", 5))
        adapter.query(ticket)
        _reject(lambda: adapter.finish_write_chunk(job, ticket), CloseNotAdmitted)
        assert adapter.state == "active" and not adapter._tickets[ticket.operation].finalizing
    finally:
        kernel.cancel_release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    adapter.finish_write_chunk(job, ticket)
    assert adapter.write_progress(job)[0] == 5
    checks.append("known close non-admission during cancel remains retryable")

    class PausedAdapter(ReviewAdapter):
        def __init__(self, kernel, **options):
            super().__init__(kernel, **options)
            self.target = None
            self.closed = threading.Event()
            self.release = threading.Event()

        def _after_ticket_event_closed(self, ticket):
            if ticket.operation is self.target:
                self.closed.set()
                if not self.release.wait(3):
                    raise TimeoutError("synthetic handoff gate did not open")

    adapter, kernel, owner, session = _connected(PausedAdapter)
    kernel.submit_mode["read"] = "pending"
    read = adapter.begin_read(session)
    pending = adapter.issue_read(read, 1)
    write, ticket = _write_ticket(adapter, session)
    adapter.target = ticket.operation
    errors = []

    def commit():
        try:
            adapter.finish_write_chunk(write, ticket)
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=commit)
    worker.start()
    try:
        assert adapter.closed.wait(2)
        _reject(lambda: adapter.query(pending))
        assert pending.operation in kernel.pending
    finally:
        adapter.release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    adapter.request_stop()
    kernel.query_results.append(("cancelled", 0))
    adapter.query(pending)
    adapter.discard(pending)
    adapter.end_read(read)
    adapter.end_write(write)
    adapter.disconnect(session)
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("query on another pending operation is rejected during a handoff")

    adapter, kernel, owner, session = _connected(ReviewAdapter)
    encoded = frame(_message())
    kernel.input.extend(encoded)
    read = adapter.begin_read(session)
    for size in (4, len(encoded) - 4):
        ticket = adapter.issue_read(read, size)
        adapter.consume_read(read, ticket)
    publication, _ = adapter.prepare_publication(read)
    delivered = []
    assert adapter.deliver(read, publication, delivered.append) and delivered == [_message()]
    adapter.end_read(read)
    write = adapter.begin_write(session, encoded)
    for size in (5, len(encoded) - 5):
        ticket = adapter.issue_write(write, size)
        adapter.finish_write_chunk(write, ticket)
    adapter.end_write(write)
    assert bytes(kernel.output) == encoded
    adapter.disconnect(session)
    adapter.request_stop()
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("normal synthetic read, publication, write, and close still complete")

    adapter, kernel, owner, session = _connected(ReviewAdapter)
    encoded = frame(_message())
    kernel.input.extend(encoded)
    read = adapter.begin_read(session)
    for size in (4, len(encoded) - 4):
        ticket = adapter.issue_read(read, size)
        adapter.consume_read(read, ticket)
    publication, _ = adapter.prepare_publication(read)

    def respond(message):
        response = frame(message)
        write = adapter.begin_write(session, response)
        ticket = adapter.issue_write(write, len(response))
        adapter.finish_write_chunk(write, ticket)
        adapter.end_write(write)

    assert adapter.deliver(read, publication, respond)
    assert bytes(kernel.output) == encoded and adapter.state == "active"
    adapter.end_read(read)
    adapter.disconnect(session)
    adapter.request_stop()
    assert adapter.close_stopped() and owner.shutdown_ready()
    checks.append("publication callback can synchronously complete one same-thread response")
    return tuple(checks)
