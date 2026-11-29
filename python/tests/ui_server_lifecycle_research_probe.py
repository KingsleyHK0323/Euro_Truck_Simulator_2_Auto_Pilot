"""Direct synthetic checks for the isolated UI server lifecycle model.

No Windows API, test runner, workflow, build, network, or game is used.
Call run_synthetic_checks() explicitly; this file has no automatic entry point.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

from ui_server_lifecycle_research import (
    CapacityError,
    Completion,
    LifecycleError,
    ServerBroker,
)


def _reject(action, error=LifecycleError):
    try:
        action()
    except error:
        return
    raise AssertionError("unsafe transition unexpectedly succeeded")


def _evidence(call, result="success", count=None, error=0):
    return Completion(call, call.handle, call.resources.event,
                      call.resources.overlapped, result, error, count)


def _new_server(handle=101):
    broker = ServerBroker()
    create = broker.begin_create()
    broker.finish_create(create, handle)
    assert broker.state == "idle"
    return broker


def _open_event(broker, operation):
    call = broker.begin_event_create(operation)
    broker.finish_event_create(call, True)


def _connect(broker, pending=False):
    session, connect = broker.begin_session()
    operation = broker.reserve_connect(session, connect)
    _open_event(broker, operation)
    submit = broker.begin_api(operation, "submit")
    if pending:
        assert not broker.finish_submit(submit, "pending")
        query = broker.begin_api(operation, "query")
        broker.finish_followup(query, "success", _evidence(query))
    else:
        assert not broker.finish_submit(submit, "pipe_connected")
    event_close = broker.begin_event_close(operation)
    broker.finish_event_close(operation, event_close, True)
    broker.end_connect(session, connect)
    verify = broker.begin_verify(session)
    assert broker.finish_verify(session, verify, True)
    assert broker.state == "active"
    return session


def _close_event(broker, operation):
    close = broker.begin_event_close(operation)
    broker.finish_event_close(operation, close, True)


def _disconnect(broker, session):
    broker.retire(session)
    disconnect = broker.begin_disconnect(session)
    broker.finish_disconnect(disconnect, True)
    assert broker.state == "idle"


def run_synthetic_checks():
    """Run bounded, in-process assertions and return section names."""
    checks = []

    broker = _new_server()
    old_session = _connect(broker)
    frame = broker.begin_frame(old_session, "read")
    operation = broker.reserve_io(old_session, frame, "read", 4)
    _open_event(broker, operation)
    submit = broker.begin_api(operation, "submit")
    broker.retire(old_session)
    assert not broker.is_live_read_frame(old_session, frame)
    _reject(lambda: broker.begin_api(operation, "query"))
    _reject(lambda: broker.begin_api(operation, "cancel"))
    _reject(lambda: broker.begin_disconnect(old_session))
    assert broker.finish_submit(submit, "pending")
    cancel = broker.begin_api(operation, "cancel")
    assert cancel.handle == submit.handle == 101
    assert cancel.resources is submit.resources
    broker.finish_followup(cancel, "requested")
    wait = broker.begin_api(operation, "wait")
    broker.finish_followup(wait, "timeout")
    query = broker.begin_api(operation, "query")
    broker.finish_followup(query, "pending")
    _reject(lambda: broker.begin_event_close(operation))
    _reject(lambda: broker.begin_disconnect(old_session))
    query = broker.begin_api(operation, "query")
    broker.finish_followup(query, "success", _evidence(query, count=4))
    _reject(lambda: broker.begin_consumer(operation))
    broker.discard_read(operation)
    _close_event(broker, operation)
    broker.end_frame(old_session, frame, "read")
    disconnect = broker.begin_disconnect(old_session)
    _reject(lambda: broker.begin_session())
    broker.finish_disconnect(disconnect, True)
    next_session, next_connect = broker.begin_session()
    next_op = broker.reserve_connect(next_session, next_connect)
    _open_event(broker, next_op)
    next_submit = broker.begin_api(next_op, "submit")
    assert next_submit.handle == 101
    _reject(lambda: broker.retire(old_session))
    checks.append("late submit, cancellation, disconnect, reused handle")

    broker = _new_server(102)
    session = _connect(broker, pending=True)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "success", 2)
    consumer = broker.begin_consumer(op)
    assert broker.is_live_read_frame(session, frame)
    _reject(lambda: broker.begin_event_close(op))
    broker.retire(session)
    assert not broker.is_live_read_frame(session, frame)
    _reject(lambda: broker.begin_disconnect(session))
    assert not broker.end_consumer(op, consumer)
    _close_event(broker, op)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("late read cannot publish after retirement")

    broker = _new_server(103)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    first = broker.reserve_io(session, frame, "read", 4)
    _open_event(broker, first)
    submit = broker.begin_api(first, "submit")
    broker.finish_submit(submit, "success", 3)
    consumer = broker.begin_consumer(first)
    assert broker.end_consumer(first, consumer)
    _close_event(broker, first)
    second = broker.reserve_io(session, frame, "read", 1)
    _open_event(broker, second)
    submit2 = broker.begin_api(second, "submit")
    assert submit2.handle == submit.handle == 103
    assert submit2.resources.event is not submit.resources.event
    assert submit2.resources.overlapped is not submit.resources.overlapped
    broker.finish_submit(submit2, "success", 1)
    consumer = broker.begin_consumer(second)
    assert broker.end_consumer(second, consumer)
    _close_event(broker, second)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("partial frame keeps session and handle identity")

    broker = _new_server(104)
    session = _connect(broker)
    read_frame = broker.begin_frame(session, "read")
    write_frame = broker.begin_frame(session, "write")
    read = broker.reserve_io(session, read_frame, "read", broker.MAX_TRANSFER)
    _open_event(broker, read)
    write = broker.reserve_io(session, write_frame, "write", broker.MAX_TRANSFER)
    _open_event(broker, write)
    assert broker.usage() == (1, 2, broker.MAX_BUFFER_BYTES)
    read_submit = broker.begin_api(read, "submit")
    write_submit = broker.begin_api(write, "submit")
    assert read_submit.resources is not write_submit.resources
    assert read_submit.resources.event is not write_submit.resources.event
    assert read_submit.resources.overlapped is not write_submit.resources.overlapped
    broker.finish_submit(read_submit, "pending")
    broker.finish_submit(write_submit, "pending")
    broker.retire(session)
    _reject(lambda: broker.begin_disconnect(session))
    assert broker.usage() == (1, 2, broker.MAX_BUFFER_BYTES)
    checks.append("bounded concurrent read and write retain resources")

    broker = _new_server(105)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 1)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "pending")
    query = broker.begin_api(op, "query")
    foreign = Completion(query, query.handle, object(),
                         query.resources.overlapped, "success", 0, 1)
    _reject(lambda: broker.finish_followup(query, "success", foreign))
    assert broker.usage() == (1, 1, 1)
    broker.finish_followup(query, "success", _evidence(query, count=1))
    consumer = broker.begin_consumer(op)
    assert broker.end_consumer(op, consumer)
    _close_event(broker, op)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("foreign terminal evidence cannot release resources")

    broker = _new_server(106)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 8)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "pending")
    cancel = broker.begin_api(op, "cancel")
    broker.finish_followup(cancel, "requested")
    query = broker.begin_api(op, "query")
    bad = _evidence(query, "cancelled", 1, 995)
    _reject(lambda: broker.finish_followup(query, "cancelled", bad))
    broker.finish_followup(query, "cancelled",
                           _evidence(query, "cancelled", 0, 995))
    assert broker.state == "retiring"
    _reject(lambda: broker.begin_consumer(op))
    broker.discard_read(op)
    _close_event(broker, op)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("cancelled read is discarded rather than published")

    broker = _new_server(107)
    session = _connect(broker)
    read_frame = broker.begin_frame(session, "read")
    write_frame = broker.begin_frame(session, "write")
    read = broker.reserve_io(session, read_frame, "read", 1)
    _open_event(broker, read)
    write = broker.reserve_io(session, write_frame, "write", 1)
    _open_event(broker, write)
    submit = broker.begin_api(read, "submit")
    broker.finish_submit(submit, "pending")
    query = broker.begin_api(read, "query")
    broker.finish_followup(query, "cancelled",
                           _evidence(query, "cancelled", 0, 995))
    _reject(lambda: broker.begin_api(write, "submit"))
    broker.abandon(write)
    _close_event(broker, write)
    broker.discard_read(read)
    _close_event(broker, read)
    broker.end_frame(session, read_frame, "read")
    broker.end_frame(session, write_frame, "write")
    _disconnect(broker, session)
    checks.append("failed read stops later opposite-direction submission")

    broker = _new_server(108)
    session, connect = broker.begin_session()
    op = broker.reserve_connect(session, connect)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "pending")
    broker.retire(session)
    cancel = broker.begin_api(op, "cancel")
    broker.finish_followup(cancel, "requested")
    query = broker.begin_api(op, "query")
    broker.finish_followup(query, "cancelled",
                           _evidence(query, "cancelled", None, 995))
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 0)
    _reject(lambda: broker.begin_event_close(op))
    _reject(lambda: broker.begin_session())
    checks.append("cancelled connect cannot imply a disconnected instance")

    broker = _new_server(109)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.abort_api(submit)
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 4)
    _reject(lambda: broker.begin_api(op, "query"))
    _reject(lambda: broker.begin_event_close(op))
    _reject(lambda: broker.begin_disconnect(session))
    checks.append("interrupted submission remains quarantined")

    broker = _new_server(110)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 1)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "pending")
    wait = broker.begin_api(op, "wait")
    broker.finish_followup(wait, "unknown")
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 1)
    _reject(lambda: broker.begin_api(op, "query"))
    _reject(lambda: broker.begin_event_close(op))
    checks.append("unknown wait retains all operation resources")

    broker = _new_server(111)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 1)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "pending")
    for _ in range(broker.MAX_ATTEMPTS["query"]):
        query = broker.begin_api(op, "query")
        broker.finish_followup(query, "pending")
    _reject(lambda: broker.begin_api(op, "query"), CapacityError)
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 1)
    checks.append("bounded pending queries quarantine on exhaustion")

    broker = _new_server(112)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 1)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "success", 1)
    consumer = broker.begin_consumer(op)
    assert broker.end_consumer(op, consumer)
    close = broker.begin_event_close(op)
    broker.finish_event_close(op, close, None)
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 1)
    _reject(lambda: broker.begin_event_close(op))
    _reject(lambda: broker.begin_session())
    checks.append("unknown event close is never retried")

    broker = _new_server(113)
    session, connect = broker.begin_session()
    op = broker.reserve_connect(session, connect)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "pipe_connected")
    _close_event(broker, op)
    broker.end_connect(session, connect)
    verify = broker.begin_verify(session)
    broker.retire(session)
    _reject(lambda: broker.begin_disconnect(session))
    assert not broker.finish_verify(session, verify, True)
    disconnect = broker.begin_disconnect(session)
    broker.finish_disconnect(disconnect, None)
    assert broker.state == "quarantined" and broker.usage()[0] == 1
    _reject(lambda: broker.begin_session())
    _reject(lambda: broker.begin_handle_close())
    checks.append("late verification and unknown disconnect retain session")

    broker = _new_server(114)
    broker.request_stop()
    close = broker.begin_handle_close()
    broker.finish_handle_close(close, None)
    assert broker.state == "quarantined"
    _reject(lambda: broker.begin_handle_close())
    _reject(lambda: broker.begin_session())
    checks.append("unknown handle close cannot be retried")

    broker = ServerBroker()
    create = broker.begin_create()
    broker.abort_create(create)
    assert broker.state == "quarantined"
    _reject(lambda: broker.begin_create())
    checks.append("unknown handle acquisition is quarantined")

    broker = _new_server(115)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    event_create = broker.begin_event_create(op)
    broker.retire(session)
    _reject(lambda: broker.abandon(op))
    _reject(lambda: broker.begin_disconnect(session))
    broker.finish_event_create(event_create, True)
    broker.abandon(op)
    _close_event(broker, op)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("event creation must return before abandoned work retires")

    broker = _new_server(116)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    event_create = broker.begin_event_create(op)
    broker.finish_event_create(event_create, None)
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 4)
    _reject(lambda: broker.abandon(op))
    _reject(lambda: broker.begin_event_create(op))
    _reject(lambda: broker.begin_api(op, "submit"))
    checks.append("unknown event creation retains its reservation")

    broker = _new_server(117)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 1)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "success", 1)
    consumer = broker.begin_consumer(op)
    broker.abort_consumer(op, consumer)
    assert broker.state == "retiring"
    _reject(lambda: broker.end_consumer(op, consumer))
    _reject(lambda: broker.begin_event_close(op))
    broker.discard_read(op)
    _close_event(broker, op)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("failed consumer cannot publish partial copied data")

    broker = _new_server(118)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 1)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    _reject(lambda: broker.begin_api(op, "cancel"))
    _reject(lambda: broker.begin_api(op, "query"))
    broker.finish_submit(submit, "pending")
    cancel = broker.begin_api(op, "cancel")
    broker.finish_followup(cancel, "unknown")
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 1)
    _reject(lambda: broker.begin_api(op, "query"))
    checks.append("unknown cancellation cannot create early completion evidence")

    return tuple(checks)
