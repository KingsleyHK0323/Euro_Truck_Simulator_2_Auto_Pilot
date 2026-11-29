"""Direct synthetic checks for UI.v1 server lifecycle research V4.

No Windows API, runner, workflow, build, network, or game is used.
Call run_synthetic_checks() explicitly; there is no automatic entry point.
V2's probe permanently quarantines its module-global owner: only run V2 in a
disposable short-lived interpreter. V4's normal checks use isolated owners and
can be repeated. run_disposable_global_owner_check() intentionally quarantines
the V4 module-global owner and MUST only run in a disposable process; never call
it in a persistent REPL or production service.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_csp_review
"""
from __future__ import annotations

import gc
import weakref

from ui_server_lifecycle_research_v4 import (
    BrokerOwner, CapacityError, CaptureEvidence, Completion, LifecycleError,
    PROCESS_OWNER, ServerBroker, Token,
)


def _reject(action, error=LifecycleError):
    try:
        action()
    except error:
        return
    raise AssertionError("unsafe transition unexpectedly succeeded")


def _capture(call, success=True, *, handle=None, session="same",
             operation="same", event="same"):
    return CaptureEvidence(
        call, call.handle if handle is None else handle,
        call.session if session == "same" else session,
        call.operation if operation == "same" else operation,
        call.event_cookie if event == "same" else event, success)


def _completion(call, result="success", count=None, error=0, *, event=None):
    return Completion(
        call, call.handle, call.event_cookie if event is None else event,
        call.resources.event, call.resources.overlapped, result, error, count)


def _new_server(handle=101, owner=None):
    broker = ServerBroker(BrokerOwner() if owner is None else owner)
    create = broker.begin_create()
    broker.finish_create(create, handle)
    assert broker.state == "idle"
    return broker


def _open_event(broker, operation):
    call = broker.begin_event_create(operation)
    broker.finish_event_create(call, 10_000 + call.serial)
    assert broker.state != "quarantined"


def _close_event(broker, operation):
    call = broker.begin_event_close(operation)
    broker.finish_event_close(call, _capture(call))


def _connect_unverified(broker, *, pending=False):
    session, connect = broker.begin_session()
    operation = broker.reserve_connect(session, connect)
    _open_event(broker, operation)
    submit = broker.begin_api(operation, "submit")
    if pending:
        assert not broker.finish_submit(submit, "pending")
        query = broker.begin_api(operation, "query")
        broker.finish_followup(query, "success", _completion(query))
    else:
        assert not broker.finish_submit(submit, "pipe_connected")
    _close_event(broker, operation)
    broker.end_connect(session, connect)
    return session


def _connect(broker, *, pending=False):
    session = _connect_unverified(broker, pending=pending)
    verify = broker.begin_verify(session)
    assert broker.finish_verify(verify, _capture(verify))
    return session


def _disconnect(broker, session):
    broker.retire(session)
    call = broker.begin_disconnect(session)
    broker.finish_disconnect(call, _capture(call))
    assert broker.state == "idle"


def _consume(broker, session, frame, size):
    operation = broker.reserve_io(session, frame, "read", size)
    _open_event(broker, operation)
    submit = broker.begin_api(operation, "submit")
    broker.finish_submit(submit, "success", size)
    consumer = broker.begin_consumer(operation)
    assert broker.end_consumer(operation, consumer)
    _close_event(broker, operation)


def _complete_read(broker, session, payload_size=1):
    frame = broker.begin_frame(session, "read")
    _consume(broker, session, frame, 4)
    broker.declare_read_payload(session, frame, payload_size)
    _consume(broker, session, frame, payload_size)
    return frame


def _active_pair(handle):
    broker = _new_server(handle)
    session = _connect(broker)
    read_frame = broker.begin_frame(session, "read")
    write_frame = broker.begin_frame(session, "write", 5)
    read = broker.reserve_io(session, read_frame, "read", 4)
    write = broker.reserve_io(session, write_frame, "write", 5)
    _open_event(broker, read)
    _open_event(broker, write)
    submit = broker.begin_api(read, "submit")
    return broker, session, read, write, submit


def run_synthetic_checks():
    checks = []

    for bits in (32, 64):
        owner = BrokerOwner()
        broker = ServerBroker(owner, pointer_bits=bits)
        call = broker.begin_create()
        broker.finish_create(call, (1 << bits) - 1)
        assert broker.state == "quarantined" and not owner.shutdown_ready()
        _reject(lambda: broker.begin_session())
    checks.append("INVALID_HANDLE_VALUE rejected for both pointer widths")

    owner = BrokerOwner()
    broker = ServerBroker(owner)
    broker.request_stop()
    assert broker.state == "closed" and owner.shutdown_ready()
    _reject(lambda: broker.begin_create())
    replacement = ServerBroker(owner)
    replacement.request_stop()
    assert replacement.state == "closed" and owner.shutdown_ready()
    checks.append("stop before create closes empty broker and releases owner")

    owner = BrokerOwner()
    broker = ServerBroker(owner)
    create = broker.begin_create()
    broker.request_stop()
    broker.finish_create(create, 99)
    assert broker.state == "idle" and not owner.shutdown_ready()
    _reject(lambda: broker.begin_session())
    close = broker.begin_handle_close()
    broker.finish_handle_close(close, _capture(close))
    assert broker.state == "closed" and owner.shutdown_ready()
    checks.append("stop during create retains late handle until confirmed close")

    broker = _new_server()
    session = _connect(broker, pending=True)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.retire(session)
    _reject(lambda: broker.begin_api(op, "cancel"))
    _reject(lambda: broker.begin_api(op, "query"))
    assert broker.finish_submit(submit, "pending")
    cancel = broker.begin_api(op, "cancel")
    assert cancel.handle == submit.handle
    assert cancel.event_cookie == submit.event_cookie
    broker.finish_followup(cancel, "requested")
    query = broker.begin_api(op, "query")
    broker.finish_followup(query, "pending")
    _reject(lambda: broker.begin_event_close(op))
    _reject(lambda: broker.begin_disconnect(session))
    query = broker.begin_api(op, "query")
    broker.finish_followup(query, "cancelled",
                           _completion(query, "cancelled", 0, 995))
    _reject(lambda: broker.begin_consumer(op))
    broker.discard_read(op)
    _close_event(broker, op)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    successor = _connect(broker)
    _reject(lambda: broker.retire(session))
    assert successor is not session
    checks.append("late submit retains resources until cancel and disconnect")

    broker = _new_server(102)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    _reject(lambda: broker.reserve_io(session, frame, "read", 5), CapacityError)
    _consume(broker, session, frame, 3)
    _reject(lambda: broker.declare_read_payload(session, frame, 1))
    _consume(broker, session, frame, 1)
    _reject(lambda: broker.declare_read_payload(session, frame, broker.MAX_FRAME + 1),
            ValueError)
    broker.declare_read_payload(session, frame, 2)
    _reject(lambda: broker.reserve_io(session, frame, "read", 3), CapacityError)
    _consume(broker, session, frame, 1)
    _reject(lambda: broker.end_frame(session, frame, "read"))
    _consume(broker, session, frame, 1)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("read prefix, payload, and total frame bounds")

    broker = _new_server(103)
    session = _connect(broker)
    _reject(lambda: broker.begin_frame(session, "write", broker.MAX_TRANSFER + 1),
            ValueError)
    frame = broker.begin_frame(session, "write", 6)
    _reject(lambda: broker.reserve_io(session, frame, "write", 7), CapacityError)
    op = broker.reserve_io(session, frame, "write", 6)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "success", 2)
    _close_event(broker, op)
    _reject(lambda: broker.reserve_io(session, frame, "write", 5), CapacityError)
    op = broker.reserve_io(session, frame, "write", 4)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "success", 4)
    _close_event(broker, op)
    broker.end_frame(session, frame, "write")
    _disconnect(broker, session)
    checks.append("partial writes consume only remaining bounded frame bytes")

    broker = _new_server(104)
    session = _connect(broker)
    frame = _complete_read(broker, session)
    assert broker.is_live_read_frame(session, frame)
    pub = broker.begin_publication(session, frame)
    broker.retire(session)
    _reject(lambda: broker.end_frame(session, frame, "read"))
    _reject(lambda: broker.begin_disconnect(session))
    assert not broker.enter_publication(session, pub)
    broker.finish_publication(session, pub, True)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    _connect(broker)
    checks.append("retire before callback entry denies body and blocks reuse")

    broker = _new_server(105)
    session = _connect(broker)
    frame = _complete_read(broker, session)
    pub = broker.begin_publication(session, frame)
    assert broker.enter_publication(session, pub)
    broker.retire(session)
    _reject(lambda: broker.begin_disconnect(session))
    _reject(lambda: broker.end_frame(session, frame, "read"))
    broker.finish_publication(session, pub, True)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("entered callback holds old session until wrapper returns")

    broker = _new_server(106)
    session = _connect(broker)
    frame = _complete_read(broker, session)
    pub = broker.begin_publication(session, frame)
    broker.abort_publication_handoff(session, pub)
    assert broker.state == "quarantined"
    _reject(lambda: broker.begin_disconnect(session))
    _reject(lambda: broker.begin_session())
    checks.append("unknown dispatch handoff retains publication and session")

    broker = _new_server(107)
    session = _connect_unverified(broker)
    verify = broker.begin_verify(session)
    foreign_session = Token(999, "session")
    _reject(lambda: broker.finish_verify(
        verify, _capture(verify, session=foreign_session)))
    assert broker.state == "quarantined"
    _reject(lambda: broker.begin_session())
    checks.append("foreign verification session cannot authorize a peer")

    broker = _new_server(108)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "success", 4)
    consumer = broker.begin_consumer(op)
    assert broker.end_consumer(op, consumer)
    close = broker.begin_event_close(op)
    _reject(lambda: broker.finish_event_close(
        close, _capture(close, event=close.event_cookie + 1)))
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 4)
    _reject(lambda: broker.begin_event_close(op))
    checks.append("foreign event-close cookie retains operation resources")

    broker = _new_server(109)
    session = _connect(broker)
    broker.retire(session)
    call = broker.begin_disconnect(session)
    _reject(lambda: broker.finish_disconnect(call, _capture(call, handle=110)))
    assert broker.state == "quarantined" and broker.usage()[0] == 1
    _reject(lambda: broker.begin_session())
    checks.append("foreign disconnect handle cannot release the session")

    owner = BrokerOwner()
    broker = _new_server(111, owner)
    broker.request_stop()
    close = broker.begin_handle_close()
    _reject(lambda: broker.finish_handle_close(close, _capture(close, handle=112)))
    assert broker.state == "quarantined" and not owner.shutdown_ready()
    _reject(lambda: broker.begin_handle_close())
    checks.append("foreign handle-close evidence retains global ownership")

    broker = _new_server(113)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    create = broker.begin_event_create(op)
    broker.finish_event_create(create, broker._invalid_handle)
    assert broker.state == "quarantined" and broker.usage() == (1, 1, 4)
    _reject(lambda: broker.begin_api(op, "submit"))
    checks.append("invalid event handle is quarantined before submission")

    broker = _new_server(114)
    session = _connect(broker)
    read_frame = broker.begin_frame(session, "read")
    write_frame = broker.begin_frame(session, "write", broker.MAX_TRANSFER)
    read = broker.reserve_io(session, read_frame, "read", 4)
    write = broker.reserve_io(session, write_frame, "write", broker.MAX_TRANSFER)
    read_create = broker.begin_event_create(read)
    broker.finish_event_create(read_create, 77_000)
    write_create = broker.begin_event_create(write)
    broker.finish_event_create(write_create, 77_000)
    assert broker.state == "quarantined"
    assert broker.usage()[1:] == (2, 4 + broker.MAX_TRANSFER + 1)
    _reject(lambda: broker.begin_api(write, "submit"))
    checks.append("two live operations cannot share an event handle")

    broker = _new_server(115)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "pending")
    query = broker.begin_api(op, "query")
    _reject(lambda: broker.finish_followup(
        query, "success", _completion(query, count=4, event=query.event_cookie + 1)))
    assert broker.usage() == (1, 1, 4)
    checks.append("foreign query event cookie is not completion evidence")

    broker = _new_server(116)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "pending")
    cancel = broker.begin_api(op, "cancel")
    query = broker.begin_api(op, "query")
    broker.finish_followup(query, "success", _completion(query, count=4))
    _reject(lambda: broker.begin_consumer(op))
    _reject(lambda: broker.begin_event_close(op))
    broker.finish_followup(cancel, "requested")
    consumer = broker.begin_consumer(op)
    assert broker.end_consumer(op, consumer)
    _close_event(broker, op)
    broker.retire(session)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("terminal query waits for concurrent cancel call return")

    broker = _new_server(117)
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
                           _completion(query, "cancelled", None, 995))
    assert broker.state == "quarantined"
    _reject(lambda: broker.begin_event_close(op))
    _reject(lambda: broker.begin_disconnect(session))
    checks.append("cancelled connect retains the ambiguous server instance")

    broker = _new_server(118)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    event = broker.begin_event_create(op)
    broker.retire(session)
    _reject(lambda: broker.abandon(op))
    broker.finish_event_create(event, 88_000)
    broker.abandon(op)
    _close_event(broker, op)
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("event-create handoff remains owned across retirement")

    broker, session, read, write, submit = _active_pair(120)
    _reject(lambda: broker.finish_submit(submit, None))
    assert broker.state == "quarantined" and broker.usage()[1] == 2
    _reject(lambda: broker.begin_api(write, "submit"))
    checks.append("unknown result type on owned submit quarantines opposite direction")

    for index, kind in enumerate(("cancel", "query", "wait"), start=121):
        broker, session, read, write, submit = _active_pair(index)
        broker.finish_submit(submit, "pending")
        followup = broker.begin_api(read, kind)
        _reject(lambda: broker.finish_followup(followup, None))
        assert broker.state == "quarantined" and broker.usage()[1] == 2
        _reject(lambda: broker.begin_api(write, "submit"))
    checks.append("unknown result type on each owned follow-up quarantines")

    broker, session, read, write, submit = _active_pair(124)
    _reject(lambda: broker.finish_followup(submit, "pending"))
    assert broker.state == "quarantined"
    _reject(lambda: broker.begin_api(write, "submit"))
    for index, kind in enumerate(("cancel", "query", "wait"), start=125):
        broker, session, read, write, submit = _active_pair(index)
        broker.finish_submit(submit, "pending")
        followup = broker.begin_api(read, kind)
        _reject(lambda: broker.finish_submit(followup, "pending"))
        assert broker.state == "quarantined"
        _reject(lambda: broker.begin_api(write, "submit"))
    checks.append("wrong handler for any owned native call quarantines")

    first, _, _, _, first_submit = _active_pair(128)
    second, _, second_read, _, second_submit = _active_pair(129)
    _reject(lambda: second.finish_submit(first_submit, None))
    assert first.state == second.state == "active"
    second.finish_submit(second_submit, "pending")
    query = second.begin_api(second_read, "query")
    second.finish_followup(query, "pending")
    _reject(lambda: second.finish_followup(query, None))
    assert second.state == "active"
    second.begin_api(second_read, "query")
    checks.append("foreign and completed call tokens do not quarantine another session")

    broker = _new_server(130)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    _open_event(broker, op)
    submit = broker.begin_api(op, "submit")
    broker.finish_submit(submit, "success", 4)
    broker.discard_read(op)
    assert broker.state == "retiring"
    _close_event(broker, op)
    _reject(lambda: broker.reserve_io(session, frame, "read", 4))
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("discarding successful uncounted bytes retires the stream")

    broker = _new_server(131)
    session = _connect(broker)
    frame = _complete_read(broker, session)
    pub = broker.begin_publication(session, frame)
    assert broker.enter_publication(session, pub)
    broker.finish_publication(session, pub, True)
    _reject(lambda: broker.begin_publication(session, frame))
    broker.end_frame(session, frame, "read")
    _disconnect(broker, session)
    checks.append("a completed frame can begin publication only once")

    for index, failed in enumerate((False, None), start=132):
        broker = _new_server(index)
        session = _connect(broker)
        frame = _complete_read(broker, session)
        pub = broker.begin_publication(session, frame)
        assert broker.enter_publication(session, pub)
        broker.finish_publication(session, pub, failed)
        assert broker.state == "quarantined"
        broker.finish_publication(session, pub, True)
        _reject(lambda: broker.end_frame(session, frame, "read"))
        _reject(lambda: broker.begin_session())
    checks.append("failed or unknown callback cannot release its publication lease")

    owner = BrokerOwner()
    broker = ServerBroker(owner)
    create = broker.begin_create()
    broker.abort_create(create)
    broker.finish_create(create, 134)
    assert broker.state == "quarantined" and broker.captured_handles() == (134, ())
    assert not owner.shutdown_ready()
    _reject(lambda: broker.finish_create(create, 135))
    _reject(lambda: broker.begin_session())
    checks.append("late server handle is recorded and never reused")

    broker = _new_server(135)
    session = _connect(broker)
    frame = broker.begin_frame(session, "read")
    op = broker.reserve_io(session, frame, "read", 4)
    event = broker.begin_event_create(op)
    broker.finish_event_create(event, None)
    assert broker.state == "quarantined"
    broker.finish_event_create(event, 88_135)
    assert broker.captured_handles() == (135, (88_135,))
    _reject(lambda: broker.begin_api(op, "submit"))
    _reject(lambda: broker.begin_event_close(op))
    checks.append("late event cookie is recorded and stays quarantined")

    owner = BrokerOwner()
    broker = _new_server(119, owner)
    _reject(lambda: owner._release_closed(broker))
    assert not owner.shutdown_ready()
    broker.request_stop()
    close = broker.begin_handle_close()
    broker.finish_handle_close(close, _capture(close))
    assert broker.state == "closed" and owner.shutdown_ready()
    checks.append("owner releases only after a confirmed handle close")

    owner = BrokerOwner()

    def hold_unknown_in_owner():
        broker = ServerBroker(owner)
        create = broker.begin_create()
        broker.abort_create(create)
        return weakref.ref(broker)

    ref = hold_unknown_in_owner()
    gc.collect()
    assert ref() is not None and not owner.shutdown_ready()
    _reject(lambda: ServerBroker(owner), CapacityError)
    checks.append("isolated bounded owner retains an unknown broker")

    return tuple(checks)


def run_disposable_global_owner_check():
    """Permanently quarantine PROCESS_OWNER; call only in a disposable process."""
    if not PROCESS_OWNER.shutdown_ready():
        raise LifecycleError("disposable process already owns a broker")

    def hold_unknown_globally():
        broker = ServerBroker()
        create = broker.begin_create()
        broker.abort_create(create)
        return weakref.ref(broker)

    ref = hold_unknown_globally()
    gc.collect()
    assert ref() is not None and not PROCESS_OWNER.shutdown_ready()
    _reject(lambda: ServerBroker(), CapacityError)
    return "module-global owner retains unknown broker in disposable process"
