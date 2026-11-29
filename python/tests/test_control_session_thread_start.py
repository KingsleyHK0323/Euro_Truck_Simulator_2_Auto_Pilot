"""Regression checks for ControlSession worker startup.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_resume_ui
Edited by: OpenAI-Codex_Source_Code
"""

import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from ets2ap import ui_server


_REAL_THREAD = threading.Thread
_WAIT_SECONDS = 3.0


class ControlSessionThreadStartTests(unittest.TestCase):
    def test_close_does_not_join_unstarted_worker(self):
        entered = threading.Event()
        release = threading.Event()
        close_done = threading.Event()
        start_errors = []
        close_errors = []

        class PausedWorker(_REAL_THREAD):
            def start(self):
                entered.set()
                if not release.wait(_WAIT_SECONDS):
                    raise TimeoutError("worker start was not released")
                super().start()

        session = ui_server.ControlSession("fake-server")
        facade = SimpleNamespace(
            Thread=PausedWorker,
            Event=threading.Event,
            Lock=threading.Lock,
            current_thread=threading.current_thread,
        )

        def call_start():
            try:
                session.start()
            except BaseException as error:
                start_errors.append(error)

        def call_close():
            try:
                session.close()
            except BaseException as error:
                close_errors.append(error)
            finally:
                close_done.set()

        starter = _REAL_THREAD(target=call_start, daemon=True)
        closer = _REAL_THREAD(target=call_close, daemon=True)
        with mock.patch.object(ui_server, "threading", facade):
            try:
                starter.start()
                self.assertTrue(entered.wait(_WAIT_SECONDS), "worker start did not pause")
                closer.start()
                self.assertTrue(close_done.wait(_WAIT_SECONDS), "close blocked during worker start")
                if close_errors:
                    error = close_errors[0]
                    if isinstance(error, RuntimeError):
                        self.fail(f"close attempted to join an unstarted worker: {error}")
                    self.fail(f"close failed unexpectedly: {type(error).__name__}: {error}")
            finally:
                session._stop.set()
                release.set()
                for caller in (starter, closer):
                    if caller.ident is not None:
                        caller.join(_WAIT_SECONDS)
                    self.assertFalse(caller.is_alive(), "caller did not terminate")
                worker = session._thread
                if worker is not None and worker.ident is not None:
                    worker.join(_WAIT_SECONDS)
                    self.assertFalse(worker.is_alive(), "worker did not terminate")
                if start_errors:
                    self.fail(f"start caller failed: {start_errors!r}")

    def test_concurrent_start_launches_only_one_worker(self):
        barrier = threading.Barrier(2)
        collection_lock = threading.Lock()
        created = []
        launched = []
        errors = []

        class PausedWorker:
            def __init__(self, *args, **kwargs):
                with collection_lock:
                    created.append(self)
                barrier.wait(_WAIT_SECONDS)

            def start(self):
                with collection_lock:
                    launched.append(self)

        session = ui_server.ControlSession("fake-server")
        facade = SimpleNamespace(
            Thread=PausedWorker,
            Event=threading.Event,
            Lock=threading.Lock,
            current_thread=threading.current_thread,
        )

        def call_start():
            try:
                session.start()
            except BaseException as error:
                with collection_lock:
                    errors.append(error)

        callers = [_REAL_THREAD(target=call_start, daemon=True) for _ in range(2)]
        with mock.patch.object(ui_server, "threading", facade):
            try:
                for caller in callers:
                    caller.start()
                for caller in callers:
                    caller.join(_WAIT_SECONDS)
                self.assertFalse(any(caller.is_alive() for caller in callers), "callers did not terminate")
                self.assertEqual(errors, [], f"start callers failed: {errors!r}")
                self.assertEqual(len(created), 2, "both callers must reach worker construction")
                self.assertEqual(len(launched), 1, "concurrent start must launch exactly one worker")
            finally:
                session._stop.set()
                barrier.abort()
                for caller in callers:
                    if caller.ident is not None:
                        caller.join(_WAIT_SECONDS)
                    self.assertFalse(caller.is_alive(), "caller did not terminate")

    def test_run_does_not_start_heartbeat_after_close_during_connect(self):
        connect_entered = threading.Event()
        release_connect = threading.Event()
        heartbeat_created = threading.Event()
        heartbeat_started = threading.Event()
        client_closed = threading.Event()
        client_published = threading.Event()
        worker_errors = []
        sends = []

        class BlockingClient:
            def connect(self, timeout_ms):
                connect_entered.set()
                if not release_connect.wait(_WAIT_SECONDS):
                    raise TimeoutError("client connect was not released")

            def send_command(self, *args, **kwargs):
                sends.append((args, kwargs))

            def close(self):
                client_closed.set()

        class HeartbeatWorker:
            def __init__(self, *args, **kwargs):
                heartbeat_created.set()

            def start(self):
                heartbeat_started.set()

            def join(self, timeout):
                pass

        client = BlockingClient()

        class ObservedSession(ui_server.ControlSession):
            def __setattr__(self, name, value):
                super().__setattr__(name, value)
                if name == "_client" and value is client:
                    client_published.set()

        session = ObservedSession("fake-server")

        def run_session():
            try:
                session._run()
            except BaseException as error:
                worker_errors.append(error)
        worker = _REAL_THREAD(target=run_session, daemon=True)
        session._thread = worker
        facade = SimpleNamespace(
            Thread=HeartbeatWorker,
            Event=threading.Event,
            Lock=threading.Lock,
            current_thread=threading.current_thread,
        )
        with mock.patch.object(ui_server, "ControlClient", return_value=client), \
             mock.patch.object(ui_server, "threading", facade):
            try:
                worker.start()
                self.assertTrue(connect_entered.wait(_WAIT_SECONDS), "connect did not block")
                session.close()
                self.assertTrue(worker.is_alive(), "connect did not outlive close join timeout")
                self.assertFalse(client_closed.is_set(), "client closed before connect returned")
                release_connect.set()
                worker.join(_WAIT_SECONDS)
                self.assertFalse(worker.is_alive(), "session worker did not terminate")
                self.assertTrue(client_closed.is_set(), "late client was not closed")
                self.assertEqual(worker_errors, [], f"session worker failed: {worker_errors!r}")
                self.assertFalse(client_published.is_set(), "late client was published")
                self.assertFalse(heartbeat_created.is_set(), "heartbeat worker was created")
                self.assertFalse(heartbeat_started.is_set(), "late heartbeat was started")
                self.assertEqual(sends, [])
            finally:
                session._stop.set()
                release_connect.set()
                if worker.ident is not None:
                    worker.join(_WAIT_SECONDS)
                self.assertFalse(worker.is_alive(), "session worker did not terminate in cleanup")
                self.assertEqual(worker_errors, [], f"session worker failed during cleanup: {worker_errors!r}")

# Edited by: OpenAI-Codex_guard_review
class _PublicationCase:
    def __init__(self, testcase, mode):
        self.testcase = testcase
        self.mode = mode
        self.read_entered = threading.Event()
        self.read_release = threading.Event()
        self.second_entered = threading.Event()
        self.second_release = threading.Event()
        self.shared_closed = threading.Event()
        self.shared_pipe = SimpleNamespace(open=True)
        self.join_entered = threading.Event()
        self.join_release = threading.Event()
        self.old_closed = threading.Event()
        self.retry_entered = threading.Event()
        self.retry_release = threading.Event()
        self.published = threading.Event()
        self.late_after_stop = threading.Event()
        self.late_published = threading.Event()
        self.heartbeat_failed = threading.Event()
        self.heartbeat_worker = None
        self.revoked = threading.Event()
        self.old_status = object()
        self.late_status = object()
        self.errors = []
        self.sent = []
        self.join_observations = []
        case = self

        class ObservedSession(ui_server.ControlSession):
            def __setattr__(self, name, value):
                super().__setattr__(name, value)
                if name == "_status" and value is case.old_status:
                    case.published.set()
                    if self._stop.is_set():
                        case.late_after_stop.set()
                if name == "_status" and value is case.late_status:
                    case.late_published.set()

            def _revoke_status(self, client):
                super()._revoke_status(client)
                case.revoked.set()

        self.session = ObservedSession("fake-server")
        original_stop_wait = self.session._stop.wait

        def wait_before_retry(timeout=None):
            if timeout == 0.5 and not self.session._stop.is_set():
                self.retry_entered.set()
                self.retry_release.wait()
                return self.session._stop.is_set()
            return original_stop_wait(timeout)

        self.session._stop.wait = wait_before_retry

        class Client:
            def __init__(self):
                self.reads = 0
                self.closes = 0
                self.pipe = case.shared_pipe

            def connect(self, timeout_ms):
                if case.mode == "shared" and not self.pipe.open:
                    raise ui_server.ControlClientError("synthetic shared pipe closed")

            def read_status(self):
                self.reads += 1
                if case.mode in ("held", "shared") and self.reads == 1:
                    case.read_entered.set()
                    if not case.read_release.wait(_WAIT_SECONDS):
                        raise TimeoutError("held read was not released")
                    return case.old_status
                if case.mode == "shared" and self.reads == 2:
                    if not self.pipe.open:
                        raise ui_server.ControlClientError("synthetic shared pipe closed")
                    case.second_entered.set()
                    if not case.second_release.wait(_WAIT_SECONDS):
                        raise TimeoutError("second read was not released")
                    raise ui_server.ControlClientError("synthetic read retired")
                if case.mode == "normal" and self.reads == 1:
                    return case.old_status
                if case.mode == "normal" and self.reads == 2:
                    case.read_entered.set()
                    if not case.read_release.wait(_WAIT_SECONDS):
                        raise TimeoutError("failure gate was not released")
                if case.mode == "heartbeat-failure" and self.reads == 1:
                    return case.old_status
                if case.mode == "heartbeat-failure" and self.reads == 2:
                    case.read_entered.set()
                    if not case.read_release.wait(_WAIT_SECONDS):
                        raise TimeoutError("heartbeat-failure read was not released")
                    return case.late_status
                raise ui_server.ControlClientError("synthetic read failure")

            def send_command(self, *args, **kwargs):
                if case.mode == "heartbeat-failure":
                    case.heartbeat_failed.set()
                    raise ui_server.ControlClientError(
                        "synthetic heartbeat send failure")
                case.sent.append((args, kwargs))

            def close(self):
                self.closes += 1
                if case.mode == "shared":
                    self.pipe.open = False
                    case.shared_closed.set()
                case.old_closed.set()

        self.client = Client()

        class HeldHeartbeat:
            def __init__(self, *args, **kwargs):
                self.stop_event = kwargs["args"][1]
                self.worker = None
                if case.mode == "heartbeat-failure":
                    self.worker = _REAL_THREAD(
                        target=kwargs["target"], args=kwargs["args"],
                        name=kwargs.get("name"), daemon=True)
                    case.heartbeat_worker = self.worker

            def start(self):
                if self.worker is not None:
                    self.worker.start()

            def join(self, timeout):
                case.join_observations.append(
                    (self.stop_event.is_set(), case.session.status))
                case.join_entered.set()
                if case.mode != "shared" and not case.join_release.wait(_WAIT_SECONDS):
                    raise TimeoutError("heartbeat join was not released")
                if self.worker is not None:
                    self.worker.join(timeout)

        self.facade = SimpleNamespace(
            Thread=HeldHeartbeat, Event=threading.Event, Lock=threading.Lock,
            current_thread=threading.current_thread,
        )
        self.client_patch = mock.patch.object(
            ui_server, "ControlClient", return_value=self.client)
        self.threading_patch = mock.patch.object(ui_server, "threading", self.facade)

        def run():
            try:
                self.session._run()
            except BaseException as error:
                self.errors.append(error)

        self.worker = _REAL_THREAD(target=run, daemon=True)
        self.session._thread = self.worker

    def __enter__(self):
        self.client_patch.start()
        try:
            self.threading_patch.start()
            self.worker.start()
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.session._stop.set()
        self.retry_release.set()
        self.read_release.set()
        self.second_release.set()
        self.join_release.set()
        if self.worker.ident is not None:
            self.worker.join(_WAIT_SECONDS)
        self.threading_patch.stop()
        self.client_patch.stop()
        if self.heartbeat_worker is not None and self.heartbeat_worker.ident is not None:
            self.heartbeat_worker.join(_WAIT_SECONDS)
        if self.heartbeat_worker is not None:
            self.testcase.assertFalse(self.heartbeat_worker.is_alive(),
                                      "heartbeat worker did not terminate")
        self.testcase.assertFalse(self.worker.is_alive(), "status worker did not terminate")
        self.testcase.assertEqual(self.errors, [], f"status worker failed: {self.errors!r}")
        return False


class ControlSessionPublicationTests(unittest.TestCase):
    def test_normal_read_publishes_and_failure_stops_heartbeat_before_join(self):
        with _PublicationCase(self, "normal") as case:
            self.assertTrue(case.published.wait(_WAIT_SECONDS))
            self.assertIs(case.session.status, case.old_status)
            self.assertTrue(case.read_entered.wait(_WAIT_SECONDS))
            case.read_release.set()
            self.assertTrue(case.join_entered.wait(_WAIT_SECONDS))
            self.assertEqual(case.join_observations, [(True, None)])
            self.assertIsNone(case.session.status)
            case.join_release.set()
            self.assertTrue(case.old_closed.wait(_WAIT_SECONDS))
            self.assertTrue(case.retry_entered.wait(_WAIT_SECONDS))
            self.assertEqual(case.client.closes, 1)

    def test_read_does_not_publish_when_stop_was_already_observed(self):
        with _PublicationCase(self, "held") as case:
            self.assertTrue(case.read_entered.wait(_WAIT_SECONDS))
            case.session._revoke_status(case.client)
            self.assertIs(case.session._client, case.client,
                          "status revocation must retain client ownership for close")
            self.assertIsNone(case.session.status)
            case.session.close()
            self.assertTrue(case.worker.is_alive())
            self.assertTrue(case.old_closed.is_set(),
                            "close could not retrieve the revoked client's owner reference")
            self.assertIsNone(case.session.status)
            case.read_release.set()
            self.assertTrue(case.join_entered.wait(_WAIT_SECONDS))
            case.join_release.set()
            case.worker.join(_WAIT_SECONDS)
            self.assertFalse(case.worker.is_alive())
            self.assertFalse(case.late_after_stop.is_set())
            self.assertEqual(len(case.sent), 1)
            self.assertEqual(case.sent[0][0][:4], (0.0, 0.0, 0.0, False))

    def test_heartbeat_failure_revokes_a_blocked_read_before_publication(self):
        with _PublicationCase(self, "heartbeat-failure") as case:
            self.assertTrue(case.published.wait(_WAIT_SECONDS))
            self.assertTrue(case.read_entered.wait(_WAIT_SECONDS))
            self.assertTrue(case.heartbeat_failed.wait(_WAIT_SECONDS))
            self.assertTrue(case.revoked.wait(_WAIT_SECONDS),
                            "heartbeat failure did not revoke current status")
            self.assertIs(case.session._client, case.client,
                          "revocation must retain client ownership until cleanup")
            self.assertIsNone(case.session.status)

            case.read_release.set()
            self.assertTrue(case.join_entered.wait(_WAIT_SECONDS))
            self.assertEqual(case.join_observations, [(True, None)])
            self.assertFalse(case.late_published.is_set(),
                             "a blocked read published after heartbeat revocation")
            self.assertIsNone(case.session.status)
            case.join_release.set()
            self.assertTrue(case.old_closed.wait(_WAIT_SECONDS))
            self.assertTrue(case.retry_entered.wait(_WAIT_SECONDS))
            case.retry_release.set()

    def test_old_heartbeat_failure_does_not_revoke_replacement_status(self):
        session = ui_server.ControlSession("fake-server")
        new_client, new_status = object(), object()
        with session._lock:
            session._client = new_client
            session._status = new_status

        class FailingOldClient:
            def __init__(self):
                self.sends = 0

            def send_command(self, *args, **kwargs):
                self.sends += 1
                raise ui_server.ControlClientError("synthetic old heartbeat failure")

        class StopAfterOne:
            def wait(self, timeout):
                return False

        old_client = FailingOldClient()
        session._send_neutral_heartbeats(old_client, StopAfterOne())
        self.assertEqual(old_client.sends, 1)
        self.assertIs(session._client, new_client)
        self.assertIs(session.status, new_status)

    def test_disengage_failure_revokes_status_but_retains_client(self):
        session = ui_server.ControlSession("fake-server")

        class FailingClient:
            def __init__(self):
                self.calls = []

            def send_command(self, *args, **kwargs):
                self.calls.append((args, kwargs))
                raise ui_server.ControlClientError("synthetic disengage failure")

        client = FailingClient()
        status = object()
        with session._lock:
            session._client = client
            session._status = status

        session.disengage()

        self.assertEqual(len(client.calls), 1)
        self.assertEqual(client.calls[0][0], (0.0, 0.0, 0.0, False))
        self.assertIs(session._client, client,
                      "disengage revocation must preserve client ownership for close")
        self.assertIsNone(session.status)
        self.assertTrue(session._status_revoked)

    def test_old_read_does_not_replace_different_client_status(self):
        with _PublicationCase(self, "held") as case:
            self.assertTrue(case.read_entered.wait(_WAIT_SECONDS))
            new_client, new_status = object(), object()
            with case.session._lock:
                case.session._client = new_client
                case.session._status = new_status
            case.read_release.set()
            self.assertTrue(case.join_entered.wait(_WAIT_SECONDS))
            self.assertIs(case.session.status, new_status)
            case.join_release.set()
            self.assertTrue(case.old_closed.wait(_WAIT_SECONDS))
            self.assertTrue(case.retry_entered.wait(_WAIT_SECONDS))
            self.assertIs(case.session._client, new_client)
            self.assertIs(case.session.status, new_status)

    def test_old_finally_does_not_clear_different_client_status(self):
        with _PublicationCase(self, "failure") as case:
            self.assertTrue(case.join_entered.wait(_WAIT_SECONDS))
            new_client, new_status = object(), object()
            with case.session._lock:
                case.session._client = new_client
                case.session._status = new_status
            case.join_release.set()
            self.assertTrue(case.old_closed.wait(_WAIT_SECONDS))
            self.assertTrue(case.retry_entered.wait(_WAIT_SECONDS))
            self.assertIs(case.session._client, new_client)
            self.assertIs(case.session.status, new_status)

    def test_foreign_client_does_not_cause_early_shared_pipe_close(self):
        with _PublicationCase(self, "shared") as case:
            self.assertTrue(case.read_entered.wait(_WAIT_SECONDS))
            new_client = SimpleNamespace(pipe=case.shared_pipe)
            new_status = object()
            with case.session._lock:
                case.session._client = new_client
                case.session._status = new_status
            case.read_release.set()
            self.assertTrue(case.second_entered.wait(_WAIT_SECONDS))
            self.assertIs(new_client.pipe, case.client.pipe)
            self.assertFalse(case.shared_closed.is_set())
            self.assertTrue(case.shared_pipe.open)
            self.assertIs(case.session.status, new_status)
