"""Direct, isolated synthetic probes for adapter V4 handoff interruption.

Use only a short-lived interpreter and fake kernels.  This module does not call
Win32, a test runner, a workflow, a build, a network, or a game.  Trace-injected
exceptions are synthetic and do not establish behavior under process termination,
interpreter shutdown, repeated exceptions, or native API interruption.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

import inspect
import sys
import threading

from ets2ap.ui_protocol import frame
from ui_server_adapter_research_v3 import ReviewAdapter as V3Adapter
from ui_server_adapter_research_v3_probe import FakeKernel, _message
from ui_server_adapter_research_v4 import CloseNotAdmitted, ReviewAdapter, StopGate
from ui_server_lifecycle_research_v4 import BrokerOwner, LifecycleError


class InjectedInterrupt(BaseException):
    pass


def _reject(action, expected=LifecycleError):
    try:
        action()
    except expected:
        return
    raise AssertionError("unsafe transition unexpectedly succeeded")


def _fresh(cls=ReviewAdapter):
    owner, kernel = BrokerOwner(), FakeKernel()
    return cls(kernel, owner=owner, gate=StopGate()), kernel, owner


def _connected(cls=ReviewAdapter):
    adapter, kernel, owner = _fresh(cls)
    adapter.open_server()
    connect = adapter.begin_connect()
    assert adapter.finish_connect(connect)
    return adapter, kernel, owner, connect.session


def _interrupt(action, method, *, after_close=False, exact_line=None):
    source, first = inspect.getsourcelines(getattr(V3Adapter, method))
    if after_close:
        index = next(i for i, text in enumerate(source) if "self._close_ticket_event(" in text)
        target = next(first + i for i in range(index + 1, len(source))
                      if source[i].strip() == "with self._lock:")
    else:
        target = next(first + i for i, text in enumerate(source) if text.strip() == exact_line)
    code = getattr(V3Adapter, method).__code__
    observed = []

    def trace(current, event, argument):
        if event == "line" and current.f_code is code and current.f_lineno == target:
            observed.append(target)
            raise InjectedInterrupt("synthetic handoff interruption")
        return trace

    previous = sys.gettrace()
    sys.settrace(trace)
    try:
        _reject(action, InjectedInterrupt)
    finally:
        sys.settrace(previous)
    assert observed == [target]


def _write_ticket(adapter, session):
    job = adapter.begin_write(session, frame(_message()))
    ticket = adapter.issue_write(job, 5)
    return job, ticket


def _is_quarantined(adapter, owner):
    assert adapter.state == "quarantined" and adapter._broker.state == "quarantined"
    assert not owner.shutdown_ready()
    _reject(lambda: adapter.close_stopped())
    _reject(lambda: ReviewAdapter(FakeKernel(), owner=owner, gate=StopGate()))


def direct_checks():
    checks = []

    baseline, kernel, owner, session = _connected(V3Adapter)
    job, ticket = _write_ticket(baseline, session)
    _interrupt(lambda: baseline.finish_write_chunk(job, ticket), "finish_write_chunk", after_close=True)
    assert baseline.state == "active" and baseline._broker.state == "active"
    kernel.input.extend(b"x")
    reader = baseline.begin_read(session)
    baseline.issue_read(reader, 1)
    checks.append("V3 reproduction: a different-direction read is admitted after the post-close gap")

    for line in (None, "state.offset += ticket_state.count", "state.busy = False"):
        adapter, kernel, owner, session = _connected()
        job, ticket = _write_ticket(adapter, session)
        _interrupt(lambda: adapter.finish_write_chunk(job, ticket), "finish_write_chunk",
                   after_close=line is None, exact_line=line)
        _is_quarantined(adapter, owner)
        _reject(lambda: adapter.begin_read(session))
        _reject(lambda: adapter.end_write(job))
    checks.append("write close, ticket removal, and offset-commit interruptions quarantine the broker")

    adapter, kernel, owner = _fresh()
    adapter.open_server()
    ticket = adapter.begin_connect()
    _interrupt(lambda: adapter.finish_connect(ticket), "finish_connect", after_close=True)
    _is_quarantined(adapter, owner)
    _reject(lambda: adapter.disconnect(ticket.session))
    checks.append("connect close-to-session-commit interruption retains the owner")

    adapter, kernel, owner, session = _connected()
    kernel.input.extend(frame(_message()))
    read = adapter.begin_read(session)
    ticket = adapter.issue_read(read, 2)
    _interrupt(lambda: adapter.consume_read(read, ticket), "consume_read", after_close=True)
    _is_quarantined(adapter, owner)
    _reject(lambda: adapter.begin_write(session, frame(_message())))
    checks.append("read close-to-consumer-commit interruption prevents another direction")

    adapter, kernel, owner, session = _connected()
    kernel.input.extend(frame(_message()))
    read = adapter.begin_read(session)
    ticket = adapter.issue_read(read, 2)
    _interrupt(lambda: adapter.discard(ticket), "discard", after_close=True)
    _is_quarantined(adapter, owner)
    checks.append("discard close-to-ticket-commit interruption retains quarantine")

    class SpoofCloseAdapter(ReviewAdapter):
        def __init__(self, kernel, **options):
            super().__init__(kernel, **options)
            self.target = None

        def _close_ticket_event(self, ticket, state, *, read_consumed=False):
            super()._close_ticket_event(ticket, state, read_consumed=read_consumed)
            if ticket.operation is self.target:
                raise CloseNotAdmitted("synthetic wrapper lied after close")

    adapter, kernel, owner, session = _connected(SpoofCloseAdapter)
    job, ticket = _write_ticket(adapter, session)
    adapter.target = ticket.operation
    _reject(lambda: adapter.finish_write_chunk(job, ticket), CloseNotAdmitted)
    _is_quarantined(adapter, owner)
    checks.append("exception class alone cannot prove close was not admitted")

    adapter, kernel, owner, session = _connected()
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
    checks.append("proven pre-admission rejection during cancel remains retryable")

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
    job, ticket = _write_ticket(adapter, session)
    adapter.target = ticket.operation
    errors = []

    def commit():
        try:
            adapter.finish_write_chunk(job, ticket)
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=commit)
    worker.start()
    try:
        assert adapter.closed.wait(2)
        _reject(lambda: adapter.begin_read(session))
        _reject(lambda: adapter.issue_write(job, 1))
    finally:
        adapter.release.set()
        worker.join(3)
    assert not worker.is_alive() and not errors
    assert adapter.write_progress(job)[0] == 5 and adapter.state == "active"
    checks.append("barrier blocks new work without holding the metadata lock over a fake call")

    adapter, kernel, owner, session = _connected()
    wrong, _, _, wrong_session = _connected()
    wrong_job, wrong_ticket = _write_ticket(wrong, wrong_session)
    _reject(lambda: adapter.finish_write_chunk(wrong_job, wrong_ticket))
    assert adapter.state == "active" and not adapter._fatal
    checks.append("foreign ticket rejection does not quarantine another broker")
    return tuple(checks)
