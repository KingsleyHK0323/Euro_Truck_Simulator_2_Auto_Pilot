"""In-memory AST patch candidate for ControlClient connection generations.

This file does not modify control_client.py. It replaces actual
_WindowsPipeTransport and ControlClient connection, close, read-frame, and
write-frame methods in a compiled in-memory module and probes them with fakes.
It serializes all ControlClient generations within this one module namespace,
retains frame-call tokens through provider cleanup, and quarantines unresolved
native I/O. A transport close requested during connect may return before the
late handle is closed; the connect call retains responsibility for closing it.
It does not coordinate other modules/services or prove real Windows handle,
provider-alias, interpreter, or game behavior.

Edited by: OpenAI-Codex_Responsible: Source_Code
"""
from __future__ import annotations

import ast
import copy
import ctypes
import contextvars
import hashlib
import struct
import sys
import threading
import types
from pathlib import Path


SOURCE_SHA256 = "4CB97B57CDBB92CB711E67E6AC4B1095E7C651B2013B7E5E1E0FD56A95A9AA38"
SOURCE_PATH = Path(__file__).resolve().parents[1] / "ets2ap" / "control_client.py"


_SUPPORT_SOURCE = '''
WAIT_FAILED = 0xFFFFFFFF

class _CandidateRetirementPending(OSError):
    """Known retryable retirement delay; it is not a terminal result."""


class _CandidateClientGeneration:
    def __init__(self, owner, pipe):
        self.owner = owner
        self.pipe = pipe
        self.phase = "CONNECTING"
        self.calls = {}
        self.provider_calls = set()
        self.retire_event = threading.Event()
        self.cleanup_state = "OPEN"
        self.cleanup_error = None


_candidate_client_lock = threading.RLock()
_candidate_client_condition = threading.Condition(_candidate_client_lock)
_candidate_active_generation = None
_candidate_call_context = contextvars.ContextVar("candidate_control_call", default=None)
_candidate_provider_context = contextvars.ContextVar("candidate_provider_call", default=None)
_candidate_native_submit_context = contextvars.ContextVar(
    "candidate_native_submit_call", default=None)


class _CandidateProviderGate:
    """Bind each synchronous provider call to its immutable client call token."""
    def __init__(self, owner, provider):
        self.owner = owner
        self.provider = provider
        self.before_invoke = None

    def _invoke(self, name, *args):
        context = _candidate_call_context.get()
        if context is None or context[0] is not self.owner:
            raise ControlClientError("provider call has no client generation token")
        generation, call_token = context[1], context[2]
        provider_token = object()
        with _candidate_client_condition:
            if call_token not in generation.calls:
                raise ControlClientError("provider call token has been retired")
            kind = generation.calls[call_token]
            allowed = (kind == "connect" and generation.phase == "CONNECTING") or (
                kind != "connect" and generation.phase == "ACTIVE")
            if not allowed or generation.retire_event.is_set():
                raise ControlClientError("provider call rejected after retirement")
            generation.provider_calls.add(provider_token)
        provider_context = _candidate_provider_context.set(
            (self.owner, generation, provider_token))
        try:
            if self.before_invoke is not None:
                self.before_invoke(name)
            return getattr(self.provider, name)(*args)
        finally:
            _candidate_provider_context.reset(provider_context)
            with _candidate_client_condition:
                generation.provider_calls.discard(provider_token)
                _candidate_client_condition.notify_all()
                should_finalize = (
                    generation.phase == "RETIRING" and
                    not generation.provider_calls and
                    generation.cleanup_state in ("OPEN", "PENDING"))
            if should_finalize:
                try:
                    self.owner._candidate_finalize_generation(generation)
                except BaseException:
                    pass

    def connect(self, timeout_ms):
        return self._invoke("connect", timeout_ms)

    def verify_server(self):
        return self._invoke("verify_server")

    def read(self, size, timeout_ms=100):
        return self._invoke("read", size, timeout_ms)

    def write(self, packet):
        return self._invoke("write", packet)

class _CandidateNativeIoRecord:
    def __init__(self, identifier, direction, handle, buffer, size):
        self.identifier = identifier
        self.direction = direction
        self.handle = handle
        self.buffer = buffer
        self.size = size
        self.overlapped = None
        self.event = None
        self.transferred = None
        self.submitted = False
        self.state = "CREATING"
        self.event_close_unknown = False
        self.event_close_state = "OPEN"
        self.active_api_calls = 0
        self.api_tokens = set()
        self.lock = threading.RLock()
        self.call_active = True
        self.consumer_done = False
        self.event_closed = False
        self.reaper_claimed = False


def _candidate_api(record, function, *args):
    token = object()
    with record.lock:
        record.api_tokens.add(token)
        record.active_api_calls += 1
    try:
        return function(*args)
    finally:
        with record.lock:
            if token not in record.api_tokens:
                raise RuntimeError("native API reference token was already released")
            record.api_tokens.remove(token)
            record.active_api_calls -= 1
'''


_CLIENT_METHOD_SOURCE = '''
class _CandidateClientMethods:
    def __init__(self, trusted_server_image, *, authorize_engage=None, pipe=None,
                 pipe_name=PIPE_NAME, now_ns=time.perf_counter_ns):
        self._candidate_original_init(
            trusted_server_image, authorize_engage=authorize_engage,
            pipe=pipe, pipe_name=pipe_name, now_ns=now_ns)
        self._candidate_raw_now_ns = self._now_ns
        self._now_ns = self._candidate_checked_now_ns
        self._candidate_generation = None
        self._candidate_raw_pipe = self._pipe
        self._candidate_provider_gate = _CandidateProviderGate(
            self, self._candidate_raw_pipe)
        self._pipe = self._candidate_provider_gate

    def _candidate_checked_now_ns(self):
        try:
            value = self._candidate_raw_now_ns()
        except Exception as error:
            self._close_transport()
            raise ControlClientError("monotonic clock callback failed") from error
        if type(value) is not int or not 0 < value <= (1 << 64) - 1:
            self._close_transport()
            raise ControlClientError("monotonic clock returned an invalid timestamp")
        return value

    def _candidate_begin_call(self, *, connecting=False):
        token = object()
        with _candidate_client_lock:
            generation = self._candidate_generation
            allowed = ("ACTIVE", "CONNECTING") if connecting else ("ACTIVE",)
            if generation is None or generation.phase not in allowed:
                raise ControlClientError("control connection generation is unavailable")
            generation.calls[token] = "handshake" if connecting else "frame"
            return generation, token

    def _candidate_end_call(self, generation, token):
        with _candidate_client_condition:
            if generation.calls.pop(token, None) is None:
                raise RuntimeError("control generation call token was already released")
            should_finalize = (generation.phase == "RETIRING" and
                               not generation.calls and
                               not generation.provider_calls and
                               generation.cleanup_state in ("OPEN", "PENDING"))
            _candidate_client_condition.notify_all()
        if should_finalize:
            try:
                self._candidate_finalize_generation(generation)
            except BaseException:
                # Preserve the operation's result; the generation stays quarantined.
                pass

    def _candidate_finalize_generation(self, generation):
        global _candidate_active_generation
        with _candidate_client_condition:
            if (generation.phase != "RETIRING" or generation.calls or
                    generation.provider_calls or
                    generation.cleanup_state not in ("OPEN", "PENDING")):
                return False
            generation.cleanup_state = "CLOSING"
            pipe = generation.pipe
        try:
            pipe.close()
        except _CandidateRetirementPending as error:
            with _candidate_client_condition:
                generation.cleanup_state = "PENDING"
                generation.cleanup_error = error
                _candidate_client_condition.notify_all()
            return False
        except BaseException as error:
            with _candidate_client_condition:
                generation.cleanup_state = "UNKNOWN"
                generation.cleanup_error = error
                _candidate_client_condition.notify_all()
            if not isinstance(error, Exception):
                raise
            return False
        with _candidate_client_condition:
            generation.cleanup_state = "CLOSED"
            generation.phase = "DRAINED"
            generation.cleanup_error = None
            if _candidate_active_generation is generation:
                _candidate_active_generation = None
            _candidate_client_condition.notify_all()
        return True

    def _candidate_mark_retiring(self):
        with _candidate_client_condition:
            generation = self._candidate_generation
            if generation is None or generation.owner is not self:
                return None
            if generation.phase == "DRAINED":
                return generation
            generation.retire_event.set()
            generation.phase = "RETIRING"
            with self._sequence_lock:
                self._connected = False
                self._status_snapshot = None
                self._status_capabilities = ControlCapabilities(0)
                self._last_status_timestamp_ns = 0
            _candidate_client_condition.notify_all()
            return generation

    def connect(self, timeout_ms=1000):
        global _candidate_active_generation
        with _candidate_client_lock:
            existing = self._candidate_generation
            if existing is not None:
                if existing.phase == "ACTIVE":
                    return
                if existing.phase != "DRAINED":
                    raise ControlClientError("previous connection generation has not retired")
                self._candidate_generation = None
            if _candidate_active_generation is not None:
                raise ControlClientError("another control connection generation owns the broker")
            generation = _CandidateClientGeneration(self, self._candidate_raw_pipe)
            token = object()
            generation.calls[token] = "connect"
            self._candidate_generation = generation
            _candidate_active_generation = generation
            with self._sequence_lock:
                self._connected = False
                self._status_snapshot = None
                self._sequence = 0
                self._last_command_timestamp_ns = 0
                self._last_status_timestamp_ns = 0
                self._status_capabilities = ControlCapabilities(0)
        call_context = _candidate_call_context.set((self, generation, token))
        try:
            self._pipe.connect(timeout_ms)
            with _candidate_client_lock:
                if generation.phase != "CONNECTING":
                    raise ControlClientError("connection retired before identity verification")
            if not self._pipe.verify_server():
                raise ControlClientError("control server identity check failed")
            with _candidate_client_lock:
                if generation.phase != "CONNECTING":
                    raise ControlClientError("connection retired before neutral handshake")
            with self._send_lock:
                self._send_locked(0.0, 0.0, 0.0, False)
            with _candidate_client_lock:
                if generation.phase != "CONNECTING":
                    raise ControlClientError("connection retired during neutral handshake")
                generation.phase = "ACTIVE"
                with self._sequence_lock:
                    self._connected = True
        except BaseException as error:
            self._close_transport()
            if isinstance(error, ControlClientError):
                raise
            if isinstance(error, Exception):
                raise ControlClientError("control pipe connection failed") from error
            raise
        finally:
            _candidate_call_context.reset(call_context)
            self._candidate_end_call(generation, token)

    def send_command(self, steering, throttle, brake, engage=False, safety_flags=0):
        generation, token = self._candidate_begin_call()
        call_context = _candidate_call_context.set((self, generation, token))
        try:
            return self._candidate_original_send_command(
                steering, throttle, brake, engage, safety_flags)
        except BaseException as error:
            if not isinstance(error, Exception):
                self._close_transport()
            raise
        finally:
            _candidate_call_context.reset(call_context)
            self._candidate_end_call(generation, token)

    def read_status(self):
        generation, token = self._candidate_begin_call()
        call_context = _candidate_call_context.set((self, generation, token))
        try:
            status = self._candidate_original_read_status()
            with _candidate_client_lock:
                if generation.phase != "ACTIVE":
                    with self._sequence_lock:
                        self._status_snapshot = None
                        self._status_capabilities = ControlCapabilities(0)
                        self._last_status_timestamp_ns = 0
                    raise ControlClientError(
                        "status read completed after its generation retired")
            return status
        except BaseException as error:
            if not isinstance(error, Exception):
                self._close_transport()
            raise
        finally:
            _candidate_call_context.reset(call_context)
            self._candidate_end_call(generation, token)

    def close(self):
        self._close_transport()

    def _close_transport(self):
        with self._close_lock:
            generation = self._candidate_mark_retiring()
        if generation is None:
            return
        current = _candidate_call_context.get()
        if current is not None and current[0] is self and current[1] is generation:
            return
        with _candidate_client_condition:
            while generation.calls or generation.provider_calls:
                _candidate_client_condition.wait()
            while generation.cleanup_state == "CLOSING":
                _candidate_client_condition.wait()
            should_finalize = generation.cleanup_state in ("OPEN", "PENDING")
        if should_finalize:
            self._candidate_finalize_generation(generation)
        with _candidate_client_condition:
            while generation.cleanup_state == "CLOSING":
                _candidate_client_condition.wait()
'''


_METHOD_SOURCE = '''
class _CandidateMethods:
    def connect(self, timeout_ms: int) -> None:
        with self._candidate_native_lock:
            if (self._candidate_close_state == "CLOSED" and self.handle is None and
                    not self._candidate_native_records):
                self._candidate_retiring = False
                self._candidate_native_fault = False
                self._candidate_close_state = "OPEN"
            elif (self._candidate_close_state == "OPEN" and self.handle is None and
                  self._candidate_retiring and not self._candidate_native_records):
                self._candidate_retiring = False
                self._candidate_native_fault = False
            if (self._candidate_retiring or self._candidate_close_state != "OPEN" or
                    self._candidate_connecting or self.handle is not None):
                raise OSError("transport generation cannot start another connect")
            self._candidate_connecting = True
        try:
            self._candidate_original_connect(timeout_ms)
        except BaseException:
            with self._candidate_native_lock:
                self._candidate_connecting = False
                self._candidate_retiring = True
                self._candidate_native_fault = True
                if self.handle is None:
                    self._candidate_close_state = "UNKNOWN"
            raise

        with self._candidate_native_lock:
            self._candidate_connecting = False
            retiring = self._candidate_retiring
            handle = self.handle
            if not retiring:
                return
            if handle is None:
                self._candidate_close_state = "CLOSED"
                raise OSError("connect completed without a handle after retirement")
            self._candidate_close_state = "CLOSING"
        try:
            closed = self.kernel.CloseHandle(handle)
        except BaseException:
            with self._candidate_native_lock:
                self._candidate_close_state = "UNKNOWN"
                self._candidate_native_fault = True
            raise
        if not closed:
            with self._candidate_native_lock:
                self._candidate_close_state = "UNKNOWN"
                self._candidate_native_fault = True
            raise OSError(ctypes.get_last_error(), "late connect handle close is unknown")
        with self._candidate_native_lock:
            if self.handle != handle:
                self._candidate_close_state = "UNKNOWN"
                self._candidate_native_fault = True
                raise OSError("late connect handle changed before retirement")
            self.handle = None
            self._candidate_close_state = "CLOSED"
        raise OSError("connect completed after transport retirement began")

    def verify_server(self) -> bool:
        with self._candidate_native_lock:
            if self._candidate_retiring or self.handle is None:
                return False
            self._candidate_peer_calls += 1
        try:
            return self._candidate_original_verify_server()
        finally:
            retire_after_verify = False
            with self._candidate_native_lock:
                self._candidate_peer_calls -= 1
                retire_after_verify = bool(
                    self._candidate_retiring and not self._candidate_peer_calls)
            if retire_after_verify:
                self.close()

    def close(self) -> None:
        with self._candidate_native_condition:
            self._candidate_retiring = True
            self._candidate_native_condition.notify_all()
        submit_context = _candidate_native_submit_context.get()
        if submit_context is not None and submit_context[0] is self:
            raise _CandidateRetirementPending(
                "close was requested from inside a native submit callback")
        with self._candidate_native_condition:
            while self._candidate_submit_tokens:
                self._candidate_native_condition.wait()
            if self._candidate_connecting or self._candidate_peer_calls:
                return
            if self.handle is None:
                if self._candidate_close_state == "UNKNOWN":
                    raise OSError("connect or handle retirement outcome is unknown")
                return
            if self._candidate_close_state in ("CLOSED", "UNKNOWN", "CLOSING"):
                raise OSError("file-handle close was already attempted or is unknown")
            records_exist = bool(self._candidate_native_records)

        if records_exist:
            self._reap_native_io_candidate()
        with self._candidate_native_lock:
            if self._candidate_native_records:
                raise _CandidateRetirementPending(
                    "native operation resources remain; pipe handle retained")
            if self.handle is None:
                return
            if self._candidate_close_state != "OPEN":
                raise OSError("file-handle close is not retryable")
            handle = self.handle
            self._candidate_close_state = "CLOSING"
        try:
            closed = self.kernel.CloseHandle(handle)
        except BaseException:
            with self._candidate_native_lock:
                self._candidate_close_state = "UNKNOWN"
                self._candidate_native_fault = True
            raise
        if not closed:
            with self._candidate_native_lock:
                self._candidate_close_state = "UNKNOWN"
                self._candidate_native_fault = True
            raise OSError(ctypes.get_last_error(), "file-handle close is unknown")
        with self._candidate_native_lock:
            if self.handle != handle:
                self._candidate_close_state = "UNKNOWN"
                self._candidate_native_fault = True
                raise OSError("file handle changed during close")
            self.handle = None
            self._candidate_close_state = "CLOSED"

    def _candidate_close_event_once(self, record) -> bool:
        with record.lock:
            if record.event_close_state == "CLOSED":
                return True
            if record.event_close_state != "OPEN":
                return False
            # CLOSING is irreversible until this call reports a known result.
            # If Python loses the return handoff, no numeric retry is safe.
            record.event_close_state = "CLOSING"
        try:
            closed = _candidate_api(
                record, self.kernel.CloseHandle, record.event)
        except BaseException:
            with record.lock:
                record.event_close_state = "UNKNOWN"
                record.event_close_unknown = True
                record.state = "UNKNOWN_EVENT_CLOSE"
            self._candidate_mark_native_fault()
            raise
        with record.lock:
            if record.event_close_state != "CLOSING":
                record.event_close_state = "UNKNOWN"
                record.event_close_unknown = True
                record.state = "UNKNOWN_EVENT_CLOSE"
                closed = False
            elif closed:
                record.event_close_state = "CLOSED"
                record.event_closed = True
            else:
                record.event_close_state = "UNKNOWN"
                record.event_close_unknown = True
                record.state = "UNKNOWN_EVENT_CLOSE"
        if not closed:
            self._candidate_mark_native_fault()
        return bool(closed)

    def _overlapped_io(self, operation, buffer, size: int, timeout_ms: int,
                       *, captured_handle=None, direction=None) -> int:
        state_lock = self._candidate_native_lock
        if direction is None:
            direction = {"ReadFile": "read", "WriteFile": "write"}.get(
                getattr(operation, "__name__", None))
        if type(direction) is not str or direction not in ("read", "write"):
            raise ValueError("native operation direction must be read or write")
        with state_lock:
            handle = self.handle if captured_handle is None else captured_handle
            if (handle is None or self._candidate_native_fault or
                    self._candidate_retiring):
                raise OSError("control transport is unavailable or quarantined")
            if handle != self.handle:
                raise OSError("captured handle is no longer the active transport handle")
            if len(self._candidate_native_records) >= 2:
                raise OSError("native operation slots are exhausted")
            if any(item.direction == direction
                   for item in self._candidate_native_records.values()):
                raise OSError("native direction already owns its reserved slot")
            allocation = ctypes.sizeof(buffer)
            tracked = sum(item.size for item in self._candidate_native_records.values())
            if tracked + allocation > 513:
                raise OSError("native buffer-byte reservation is exhausted")
            identifier = self._candidate_native_next_id
            self._candidate_native_next_id += 1
            record = _CandidateNativeIoRecord(
                identifier, direction, handle, buffer, allocation)
            self._candidate_native_records[identifier] = record

        try:
            event = _candidate_api(
                record, self.kernel.CreateEventW, None, True, False, None)
            if not event:
                with state_lock:
                    self._candidate_native_records.pop(identifier, None)
                raise OSError(ctypes.get_last_error(), "CreateEventW failed")
            record.event = event
            record.overlapped = _Overlapped()
            record.overlapped.event = event
            record.transferred = wintypes.DWORD()

            rejected_before_submit = False
            submit_token = object()
            submit_reserved = False
            try:
                # Register a submit lease atomically with the retirement check.
                # The native call runs outside the lock so read and write remain
                # concurrent; close waits for all admitted submit calls to return.
                with self._candidate_native_condition:
                    if (self._candidate_retiring or handle != self.handle or
                            self._candidate_close_state != "OPEN"):
                        rejected_before_submit = True
                    else:
                        self._candidate_submit_tokens.add(submit_token)
                        submit_reserved = True
                if not rejected_before_submit:
                    submit_context = _candidate_native_submit_context.set(
                        (self, submit_token))
                    try:
                        submitted = _candidate_api(
                            record, operation, handle, buffer, size,
                            ctypes.byref(record.transferred),
                            ctypes.byref(record.overlapped))
                    finally:
                        _candidate_native_submit_context.reset(submit_context)
            except BaseException:
                record.state = "UNKNOWN_SUBMIT"
                self._candidate_mark_native_fault()
                raise
            finally:
                if submit_reserved:
                    with self._candidate_native_condition:
                        self._candidate_submit_tokens.discard(submit_token)
                        self._candidate_native_condition.notify_all()
            if rejected_before_submit:
                record.state = "TERMINAL_NOT_SUBMITTED"
                if not self._candidate_close_event_once(record):
                    raise OSError(ctypes.get_last_error(),
                                  "event close is unknown after pre-submit rejection")
                raise OSError("transport retired before native I/O submission")

            timed_out = False
            wait_failed = False
            wait_error = 0
            if submitted:
                record.state = "TERMINAL_SUCCESS"
            else:
                error = ctypes.get_last_error()
                if error != ERROR_IO_PENDING:
                    record.state = "UNKNOWN_SUBMIT"
                    self._candidate_mark_native_fault()
                    raise OSError(error, "overlapped submission result is unknown")
                record.submitted = True
                record.state = "PENDING"
                wait_result = _candidate_api(
                    record, self.kernel.WaitForSingleObject,
                    event, max(1, timeout_ms))
                timed_out = wait_result == WAIT_TIMEOUT
                wait_failed = wait_result == WAIT_FAILED

                if wait_result == WAIT_OBJECT_0:
                    completed = _candidate_api(
                        record, self.kernel.GetOverlappedResult, handle,
                        ctypes.byref(record.overlapped),
                        ctypes.byref(record.transferred), False)
                    if completed:
                        record.state = "TERMINAL_SUCCESS"
                    else:
                        result_error = ctypes.get_last_error()
                        if result_error == 995:
                            record.state = "TERMINAL_CANCELLED"
                        else:
                            record.state = "UNKNOWN_RESULT"
                            self._candidate_mark_native_fault()
                            raise OSError(result_error, "completion result is not terminal")
                else:
                    wait_error = ctypes.get_last_error()
                    if wait_result not in (WAIT_TIMEOUT, WAIT_FAILED):
                        record.state = "UNKNOWN_WAIT"
                        self._candidate_mark_native_fault()
                        raise OSError(wait_error, "wait result is unknown")
                    _candidate_api(
                        record, self.kernel.CancelIoEx, handle,
                        ctypes.byref(record.overlapped))
                    completed = _candidate_api(
                        record, self.kernel.GetOverlappedResult, handle,
                        ctypes.byref(record.overlapped),
                        ctypes.byref(record.transferred), False)
                    if completed:
                        record.state = "TERMINAL_SUCCESS"
                    else:
                        result_error = ctypes.get_last_error()
                        if result_error == 995:
                            record.state = "TERMINAL_CANCELLED"
                        else:
                            record.state = "UNKNOWN_RESULT"
                            self._candidate_mark_native_fault()
                            raise OSError(result_error, "cancel did not prove completion")
                    if timed_out or wait_failed:
                        pass

            if not self._candidate_close_event_once(record):
                raise OSError(ctypes.get_last_error(), "CloseHandle(event) failed")
            if record.state == "TERMINAL_CANCELLED":
                raise OSError(995, "overlapped operation was cancelled")
            if timed_out:
                raise TimeoutError("control pipe I/O exceeded its deadline")
            if wait_failed:
                raise OSError(wait_error, "WaitForSingleObject failed")
            with record.lock:
                record.call_active = False
            return record.transferred.value
        except BaseException:
            with record.lock:
                record.call_active = False
            if record.state not in ("TERMINAL_SUCCESS", "TERMINAL_CANCELLED"):
                self._candidate_mark_native_fault()
            self._candidate_release_native_record(record)
            raise

    def _candidate_release_native_record(self, record):
        with record.lock:
            releasable = bool(
                record.state in ("TERMINAL_SUCCESS", "TERMINAL_CANCELLED",
                                 "TERMINAL_NOT_SUBMITTED") and
                record.event_closed and record.consumer_done and
                not record.call_active and record.active_api_calls == 0 and
                not record.reaper_claimed
            )
        if not releasable:
            return False
        with self._candidate_native_lock:
            if self._candidate_native_records.get(record.identifier) is record:
                self._candidate_native_records.pop(record.identifier)
                return True
        return False

    def _candidate_consume_buffer(self, buffer):
        with self._candidate_native_lock:
            records = tuple(self._candidate_native_records.values())
        for record in records:
            if record.buffer is buffer:
                with record.lock:
                    record.consumer_done = True
                self._candidate_release_native_record(record)
                return

    def read(self, size: int, timeout_ms: int = 100) -> bytes:
        handle = self.handle
        if handle is None:
            raise OSError("control pipe is not connected")
        buffer = ctypes.create_string_buffer(size)
        try:
            received = self._overlapped_io(
                self.kernel.ReadFile, buffer, size, timeout_ms,
                captured_handle=handle, direction="read")
            return buffer.raw[:received]
        finally:
            self._candidate_consume_buffer(buffer)

    def write(self, packet: bytes) -> None:
        handle = self.handle
        if handle is None:
            raise OSError("control pipe is not connected")
        offset = 0
        while offset < len(packet):
            chunk = packet[offset:]
            buffer = ctypes.create_string_buffer(chunk)
            try:
                written = self._overlapped_io(
                    self.kernel.WriteFile, buffer, len(chunk), 100,
                    captured_handle=handle, direction="write")
                if written == 0:
                    raise EOFError("control pipe closed during write")
                offset += written
            finally:
                self._candidate_consume_buffer(buffer)

    def _candidate_mark_native_fault(self):
        with self._candidate_native_lock:
            self._candidate_native_fault = True

    def _reap_native_io_candidate(self) -> int:
        """Recheck only submitted unknown operations on their captured handle."""
        reaped = 0
        with self._candidate_native_lock:
            records = tuple(self._candidate_native_records.values())
        for record in records:
            with record.lock:
                if (not record.submitted or record.event_close_unknown or
                        record.event_close_state != "OPEN" or record.event_closed or
                        record.call_active or
                        record.active_api_calls or not record.consumer_done or
                        record.reaper_claimed):
                    continue
                record.reaper_claimed = True
            try:
                result = _candidate_api(
                    record, self.kernel.GetOverlappedResult, record.handle,
                    ctypes.byref(record.overlapped),
                    ctypes.byref(record.transferred), False)
                if result:
                    record.state = "TERMINAL_SUCCESS"
                else:
                    error = ctypes.get_last_error()
                    if error == 996:
                        continue
                    if error != 995:
                        continue
                    record.state = "TERMINAL_CANCELLED"
                if not self._candidate_close_event_once(record):
                    continue
                with record.lock:
                    record.reaper_claimed = False
                if self._candidate_release_native_record(record):
                    reaped += 1
            finally:
                with record.lock:
                    record.reaper_claimed = False
        return reaped
'''


def build_candidate_module() -> types.ModuleType:
    source = SOURCE_PATH.read_bytes()
    if hashlib.sha256(source).hexdigest().upper() != SOURCE_SHA256:
        raise RuntimeError("ControlClient baseline changed; candidate not assembled")
    tree = ast.parse(source.decode("utf-8"), filename=str(SOURCE_PATH))
    support_nodes = ast.parse(_SUPPORT_SOURCE).body
    method_class = ast.parse(_METHOD_SOURCE).body[0]
    class_node = next(
        item for item in tree.body
        if isinstance(item, ast.ClassDef) and item.name == "_WindowsPipeTransport"
    )
    client_node = next(
        item for item in tree.body
        if isinstance(item, ast.ClassDef) and item.name == "ControlClient"
    )
    candidate_methods = {
        item.name: item for item in method_class.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    replaced = {
        "connect", "verify_server", "close", "_overlapped_io",
        "_candidate_close_event_once",
        "_candidate_mark_native_fault",
        "_candidate_release_native_record", "_candidate_consume_buffer",
        "read", "write", "_reap_native_io_candidate",
    }
    existing = {item.name: item for item in class_node.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if set(candidate_methods) != replaced or "_overlapped_io" not in existing:
        raise RuntimeError("candidate AST target methods are missing or duplicated")
    connect_alias = copy.deepcopy(existing["connect"])
    connect_alias.name = "_candidate_original_connect"
    verify_alias = copy.deepcopy(existing["verify_server"])
    verify_alias.name = "_candidate_original_verify_server"
    class_node.body = [
        item for item in class_node.body
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) or
        item.name not in replaced
    ]
    class_node.body.extend((connect_alias, verify_alias))
    class_node.body.extend(candidate_methods.values())

    client_method_class = ast.parse(_CLIENT_METHOD_SOURCE).body[0]
    candidate_client_methods = {
        item.name: item for item in client_method_class.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    replaced_client = {
        "__init__", "connect", "send_command", "read_status", "close",
        "_close_transport",
    }
    existing_client = {
        item.name: item for item in client_node.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    if (not replaced_client.issubset(candidate_client_methods) or
            not replaced_client.issubset(existing_client)):
        raise RuntimeError("candidate ControlClient AST targets are missing or duplicated")
    client_aliases = []
    for name, alias_name in (
        ("__init__", "_candidate_original_init"),
        ("send_command", "_candidate_original_send_command"),
        ("read_status", "_candidate_original_read_status"),
    ):
        alias = copy.deepcopy(existing_client[name])
        alias.name = alias_name
        client_aliases.append(alias)
    client_node.body = [
        item for item in client_node.body
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) or
        item.name not in replaced_client
    ]
    client_node.body.extend(client_aliases)
    client_node.body.extend(candidate_client_methods.values())
    init_method = existing.get("__init__")
    if init_method is None:
        raise RuntimeError("transport constructor is missing")
    init_index = next(
        (index for index, statement in enumerate(init_method.body)
         if ((isinstance(statement, ast.Assign) and any(
             isinstance(target, ast.Attribute) and target.attr == "handle"
             for target in statement.targets)) or
             (isinstance(statement, ast.AnnAssign) and
              isinstance(statement.target, ast.Attribute) and
              statement.target.attr == "handle"))),
        None,
    )
    if init_index is None:
        raise RuntimeError("transport handle initialization anchor is missing")
    init_method.body[init_index + 1:init_index + 1] = ast.parse(
        "self._candidate_native_lock = threading.RLock()\n"
        "self._candidate_native_condition = threading.Condition(self._candidate_native_lock)\n"
        "self._candidate_native_records = {}\n"
        "self._candidate_submit_tokens = set()\n"
        "self._candidate_native_next_id = 1\n"
        "self._candidate_native_fault = False\n"
        "self._candidate_retiring = False\n"
        "self._candidate_connecting = False\n"
        "self._candidate_peer_calls = 0\n"
        "self._candidate_close_state = 'OPEN'"
    ).body
    tree.body[tree.body.index(class_node):tree.body.index(class_node)] = support_nodes
    tree.body.insert(tree.body.index(client_node), client_method_class)
    ast.fix_missing_locations(tree)
    module = types.ModuleType("ets2ap.control_client_adapter_candidate")
    module.__file__ = str(SOURCE_PATH)
    module.__package__ = "ets2ap"
    module.WAIT_FAILED = 0xFFFFFFFF
    module.contextvars = contextvars
    source_root = str(SOURCE_PATH.parents[1])
    if source_root not in sys.path:
        sys.path.insert(0, source_root)
    exec(compile(tree, str(SOURCE_PATH), "exec"), module.__dict__)
    return module


class _FakeKernel:
    def __init__(self):
        self.calls = []
        self.wait_result = None
        self.gor_results = []
        self.event_close_results = [True]
        self.file_close_results = [True]
        self.events = {}
        self.next_event_handle = 501
        self.mutate_transport = None
        self.raise_on_wait = False
        self.read_payload = b"DATA"
        self.pipe_wait_entered = threading.Event()
        self.create_file_entered = threading.Event()
        self.create_file_release = threading.Event()
        self.connect_handle = 202
        self.block_create_file = False

    @staticmethod
    def _write_dword(pointer, value):
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_ulong))[0] = value

    def CreateEventW(self, *_args):
        handle = self.next_event_handle
        self.next_event_handle += 1
        self.events[handle] = True
        self.calls.append(("CreateEventW", handle))
        return handle

    def WriteFile(self, handle, _buffer, size, transferred, _overlapped):
        self.calls.append(("WriteFile", handle))
        ctypes.set_last_error(997)
        return False

    def ReadFile(self, handle, buffer, size, transferred, _overlapped):
        self.calls.append(("ReadFile", handle))
        payload = self.read_payload[:size]
        ctypes.memmove(buffer, payload, len(payload))
        self._write_dword(transferred, len(payload))
        return True

    def WaitForSingleObject(self, event, _timeout):
        self.calls.append(("WaitForSingleObject", event))
        if self.mutate_transport is not None:
            self.mutate_transport.handle = 202
        if self.raise_on_wait:
            raise KeyboardInterrupt("synthetic interruption")
        if self.wait_result is not None:
            return self.wait_result
        return 0xFFFFFFFF

    def CancelIoEx(self, handle, _overlapped):
        self.calls.append(("CancelIoEx", handle))
        ctypes.set_last_error(1168)
        return False

    def GetOverlappedResult(self, handle, _overlapped, transferred, _wait):
        self.calls.append(("GetOverlappedResult", handle))
        result, error, count = self.gor_results.pop(0)
        self._write_dword(transferred, count)
        ctypes.set_last_error(error)
        return result

    def CloseHandle(self, handle):
        self.calls.append(("CloseHandle", handle))
        if handle in self.events:
            result = self.event_close_results.pop(0)
            if result:
                self.events[handle] = False
            return result
        return self.file_close_results.pop(0)

    def WaitNamedPipeW(self, _name, _timeout):
        self.calls.append(("WaitNamedPipeW",))
        self.pipe_wait_entered.set()
        return True

    def CreateFileW(self, *_args):
        self.calls.append(("CreateFileW",))
        self.create_file_entered.set()
        if self.block_create_file and not self.create_file_release.wait(3.0):
            raise TimeoutError("synthetic CreateFileW was not released")
        return self.connect_handle


def _make_transport(module, kernel, handle=101):
    transport = object.__new__(module._WindowsPipeTransport)
    transport.kernel = kernel
    transport.handle = handle
    transport.pipe_name = r"\\.\pipe\candidate"
    transport._candidate_native_lock = threading.RLock()
    transport._candidate_native_condition = threading.Condition(
        transport._candidate_native_lock)
    transport._candidate_native_records = {}
    transport._candidate_submit_tokens = set()
    transport._candidate_native_next_id = 1
    transport._candidate_native_fault = False
    transport._candidate_retiring = False
    transport._candidate_connecting = False
    transport._candidate_peer_calls = 0
    transport._candidate_close_state = "OPEN"
    return transport


class _FakeClientPipe:
    def __init__(self, *, block_connect=False, block_verify=False,
                 block_write=False, block_read=False, close_error=None):
        self.is_open = False
        self.connect_calls = 0
        self.verify_calls = 0
        self.writes = []
        self.close_calls = 0
        self.read_calls = 0
        self.close_error = close_error
        self.block_connect = block_connect
        self.block_verify = block_verify
        self.block_write = block_write
        self.block_read = block_read
        self.connect_entered = threading.Event()
        self.connect_release = threading.Event()
        self.verify_entered = threading.Event()
        self.verify_release = threading.Event()
        self.write_entered = threading.Event()
        self.write_release = threading.Event()
        self.read_entered = threading.Event()
        self.read_release = threading.Event()
        self.status = None
        self.cursor = 0

    def connect(self, _timeout_ms):
        self.connect_calls += 1
        self.connect_entered.set()
        if self.block_connect and not self.connect_release.wait(3.0):
            raise TimeoutError("synthetic provider connect was not released")
        if self.is_open:
            raise OSError("synthetic provider is already owned")
        self.is_open = True

    def verify_server(self):
        self.verify_calls += 1
        self.verify_entered.set()
        if self.block_verify and not self.verify_release.wait(3.0):
            raise TimeoutError("synthetic identity check was not released")
        return True

    def write(self, packet):
        if not self.is_open:
            raise OSError("synthetic provider is closed")
        self.write_entered.set()
        if self.block_write and not self.write_release.wait(3.0):
            raise TimeoutError("synthetic provider write was not released")
        self.writes.append(bytes(packet))

    def read(self, size, _timeout_ms=100):
        self.read_calls += 1
        self.read_entered.set()
        if self.block_read and not self.read_release.wait(3.0):
            raise TimeoutError("synthetic provider read was not released")
        if self.status is None:
            return b""
        data = self.status[self.cursor:self.cursor + size]
        self.cursor += len(data)
        return data

    def close(self):
        self.close_calls += 1
        if self.close_error is not None:
            raise self.close_error
        self.is_open = False


def _make_client(module, pipe, now_ns=None):
    if now_ns is None:
        clock = iter(range(1, 1000))
        now_ns = lambda: next(clock)
    return module.ControlClient("synthetic-server", pipe=pipe, now_ns=now_ns)


def _assert(condition, message):
    if not condition:
        raise AssertionError(message)


def run_candidate_checks() -> int:
    module = build_candidate_module()
    checks = 0

    # Handle mutation while waiting must not redirect cancel/result to a new value.
    kernel = _FakeKernel()
    kernel.gor_results = [(False, 996, 0)]
    transport = _make_transport(module, kernel)
    kernel.mutate_transport = transport
    buffer = ctypes.create_string_buffer(b"command")
    try:
        transport._overlapped_io(kernel.WriteFile, buffer, 7, 10)
    except OSError:
        pass
    else:
        raise AssertionError("pending operation was not reported as unresolved")
    _assert([call[1] for call in kernel.calls
             if call[0] in ("WriteFile", "CancelIoEx", "GetOverlappedResult")] ==
            [101, 101, 101], "one operation switched away from its captured handle")
    record = next(iter(transport._candidate_native_records.values()))
    _assert(record.buffer is buffer and record.handle == 101 and record.event == 501 and
            record.overlapped is not None and record.state == "UNKNOWN_RESULT",
            "unknown completion did not retain operation resources")
    _assert(not any(call == ("CloseHandle", 501) for call in kernel.calls),
            "pending operation closed its event")
    transport._candidate_consume_buffer(buffer)
    kernel.gor_results = [(False, 995, 0)]
    _assert(transport._reap_native_io_candidate() == 1,
            "same-handle terminal cancellation did not retire the record")
    _assert(not transport._candidate_native_records and
            kernel.calls.count(("CloseHandle", 501)) == 1,
            "terminal reaping did not close the event exactly once")
    checks += 1

    # Unknown event close is a one-shot quarantine, never a numeric retry.
    kernel = _FakeKernel()
    kernel.wait_result = 0
    kernel.gor_results = [(True, 0, 7)]
    kernel.event_close_results = [False]
    transport = _make_transport(module, kernel)
    buffer = ctypes.create_string_buffer(b"command")
    try:
        transport._overlapped_io(kernel.WriteFile, buffer, 7, 10)
    except OSError:
        pass
    else:
        raise AssertionError("failed event close was reported as success")
    record = next(iter(transport._candidate_native_records.values()))
    _assert(record.event_close_unknown and record.buffer is buffer and
            record.overlapped is not None,
            "ambiguous event close did not quarantine its resources")
    transport._candidate_consume_buffer(buffer)
    _assert(transport._reap_native_io_candidate() == 0 and
            kernel.calls.count(("CloseHandle", 501)) == 1,
            "unknown numeric event close was retried")
    checks += 1

    # BaseException after submit keeps the event, OVERLAPPED and buffer alive.
    kernel = _FakeKernel()
    kernel.raise_on_wait = True
    transport = _make_transport(module, kernel)
    buffer = ctypes.create_string_buffer(b"command")
    try:
        transport._overlapped_io(kernel.WriteFile, buffer, 7, 10)
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError("synthetic BaseException was not re-raised")
    record = next(iter(transport._candidate_native_records.values()))
    _assert(record.buffer is buffer and record.overlapped is not None and
            record.event == 501 and record.state == "PENDING",
            "BaseException lost pending operation references")
    _assert(not any(call == ("CloseHandle", 501) for call in kernel.calls),
            "BaseException path closed an event without terminal proof")
    transport._candidate_consume_buffer(buffer)
    kernel.gor_results = [(False, 995, 0)]
    _assert(transport._reap_native_io_candidate() == 1 and
            not transport._candidate_native_records and
            kernel.calls.count(("CloseHandle", 501)) == 1,
            "terminal reaper did not retire an interrupted operation")
    checks += 1

    # A terminal read keeps its buffer slot until the Python consumer copies it.
    kernel = _FakeKernel()
    transport = _make_transport(module, kernel)
    buffer = ctypes.create_string_buffer(4)
    received = transport._overlapped_io(kernel.ReadFile, buffer, 4, 10)
    record = next(iter(transport._candidate_native_records.values()))
    _assert(received == 4 and record.buffer is buffer and record.event_closed and
            not record.consumer_done,
            "terminal read released the buffer before consumer copy")
    transport._candidate_consume_buffer(buffer)
    _assert(not transport._candidate_native_records,
            "consumer completion did not release a terminal read slot")
    checks += 1

    kernel = _FakeKernel()
    transport = _make_transport(module, kernel)
    _assert(transport.read(4) == b"DATA" and not transport._candidate_native_records,
            "read adapter did not copy data before releasing its slot")
    checks += 1

    # A Python exception after native event creation keeps the whole slot charged.
    class EventHandoffKernel(_FakeKernel):
        def CreateEventW(self, *_args):
            self.events[501] = True
            self.calls.append(("CreateEventW", 501))
            raise KeyboardInterrupt("synthetic event handoff interruption")

    kernel = EventHandoffKernel()
    transport = _make_transport(module, kernel)
    buffer = ctypes.create_string_buffer(b"command")
    try:
        transport._overlapped_io(kernel.WriteFile, buffer, 7, 10)
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError("event handoff interruption was not propagated")
    record = next(iter(transport._candidate_native_records.values()))
    _assert(record.buffer is buffer and record.event is None and
            record.state == "CREATING" and kernel.events[501] and
            not any(call[0] == "CloseHandle" for call in kernel.calls),
            "unknown event handoff was released or numerically closed")
    try:
        transport.close()
    except module._CandidateRetirementPending:
        pass
    else:
        raise AssertionError("unknown event handoff released its pipe handle")
    _assert(transport.handle == 101 and transport._candidate_native_fault,
            "unknown event handoff did not quarantine the transport")
    checks += 1

    # FALSE with no error code is not accepted as a completed operation.
    class ZeroErrorKernel(_FakeKernel):
        def WriteFile(self, handle, _buffer, _size, _transferred, _overlapped):
            self.calls.append(("WriteFile", handle))
            ctypes.set_last_error(0)
            return False

    kernel = ZeroErrorKernel()
    transport = _make_transport(module, kernel)
    buffer = ctypes.create_string_buffer(b"command")
    try:
        transport._overlapped_io(kernel.WriteFile, buffer, 7, 10)
    except OSError:
        pass
    else:
        raise AssertionError("ambiguous FALSE/zero-error submission was accepted")
    record = next(iter(transport._candidate_native_records.values()))
    _assert(record.state == "UNKNOWN_SUBMIT" and record.buffer is buffer and
            record.event == 501 and
            not any(call[0] == "CloseHandle" for call in kernel.calls),
            "ambiguous submit did not retain its native resources")
    checks += 1

    return checks


def _status_frame(module, timestamp_ns=1, sequence=1):
    return struct.pack(
        "<IHHIIQQII3d",
        module.STATUS_MAGIC, 1, 0, module.STATUS_PREFIX_SIZE, 0,
        sequence, timestamp_ns, 0, 0, 0.0, 0.0, 0.0)


def run_transport_close_checks() -> int:
    """Check transport close arbitration around connect and unknown close."""
    module = build_candidate_module()
    checks = 0

    kernel = _FakeKernel()
    kernel.block_create_file = True
    transport = _make_transport(module, kernel, handle=None)
    failures = []

    def connect_worker():
        try:
            transport.connect(1000)
        except BaseException as error:
            failures.append(error)

    worker = threading.Thread(target=connect_worker, daemon=True)
    try:
        worker.start()
        _assert(kernel.create_file_entered.wait(2.0),
                "connect did not enter fake CreateFileW")
        transport.close()
        _assert(transport._candidate_retiring and transport.handle is None and
                kernel.calls.count(("CloseHandle", 202)) == 0,
                "close did not defer an in-flight late handle")
    finally:
        kernel.create_file_release.set()
        worker.join(3.0)
    _assert(not worker.is_alive(), "late-connect worker did not exit")
    _assert(len(failures) == 1 and isinstance(failures[0], OSError),
            "late connect was not rejected with its cleanup result")
    _assert(transport.handle is None and
            kernel.calls.count(("CloseHandle", 202)) == 1 and
            not any(call[0] == "GetNamedPipeServerProcessId" for call in kernel.calls),
            "late handle was published or not closed exactly once")
    checks += 1

    kernel = _FakeKernel()
    kernel.file_close_results = [False]
    transport = _make_transport(module, kernel)
    try:
        transport.close()
    except OSError:
        pass
    else:
        raise AssertionError("failed file CloseHandle was reported as success")
    try:
        transport.close()
    except OSError:
        pass
    else:
        raise AssertionError("unknown file CloseHandle was retried as success")
    _assert(transport.handle == 101 and
            kernel.calls.count(("CloseHandle", 101)) == 1,
            "failed file-handle close lost or retried the captured handle")
    checks += 1

    kernel = _FakeKernel()
    kernel.file_close_results = [True, True]
    transport = _make_transport(module, kernel, handle=None)
    transport.connect(1000)
    connected_handle = transport.handle
    transport.close()
    transport.connect(1000)
    _assert(transport.handle == connected_handle and
            kernel.calls.count(("CreateFileW",)) == 2,
            "cleanly retired transport could not start a later generation")
    transport.close()
    _assert(kernel.calls.count(("CloseHandle", connected_handle)) == 2,
            "reconnected transport did not close both clean generations")
    checks += 1
    return checks


def run_direction_slot_check() -> int:
    """A live read and write keep distinct native slots and events."""
    module = build_candidate_module()
    entered = {"read": threading.Event(), "write": threading.Event()}
    release = {"read": threading.Event(), "write": threading.Event()}
    failures = []

    class BlockingKernel(_FakeKernel):
        def ReadFile(self, handle, buffer, size, transferred, overlapped):
            self.calls.append(("ReadFile", handle))
            entered["read"].set()
            if not release["read"].wait(2.0):
                raise TimeoutError("synthetic read API was not released")
            ctypes.memmove(buffer, b"DATA", min(size, 4))
            self._write_dword(transferred, min(size, 4))
            return True

        def WriteFile(self, handle, buffer, size, transferred, overlapped):
            self.calls.append(("WriteFile", handle))
            entered["write"].set()
            if not release["write"].wait(2.0):
                raise TimeoutError("synthetic write API was not released")
            self._write_dword(transferred, size)
            return True

    kernel = BlockingKernel()
    kernel.event_close_results = [True, True]
    transport = _make_transport(module, kernel)
    close_started = threading.Event()
    close_done = threading.Event()
    close_errors = []

    def read_worker():
        try:
            transport.read(4)
        except BaseException as error:
            failures.append(error)

    def write_worker():
        try:
            transport.write(b"x")
        except BaseException as error:
            failures.append(error)

    def close_worker():
        close_started.set()
        try:
            transport.close()
        except BaseException as error:
            close_errors.append(error)
        finally:
            close_done.set()

    readers = threading.Thread(target=read_worker, daemon=True)
    writers = threading.Thread(target=write_worker, daemon=True)
    closer = threading.Thread(target=close_worker, daemon=True)
    try:
        readers.start()
        writers.start()
        _assert(entered["read"].wait(2.0) and entered["write"].wait(2.0),
                "read and write did not hold their native API calls concurrently")
        records = tuple(transport._candidate_native_records.values())
        _assert({record.direction for record in records} == {"read", "write"} and
                len({record.event for record in records}) == 2,
                "read and write did not own separate reserved event slots")
        read_calls = sum(call[0] == "ReadFile" for call in kernel.calls)
        duplicate = ctypes.create_string_buffer(1)
        try:
            transport._overlapped_io(kernel.ReadFile, duplicate, 1, 10,
                                     direction="read")
        except OSError:
            pass
        else:
            raise AssertionError("a second read occupied the reserved read slot")
        _assert(sum(call[0] == "ReadFile" for call in kernel.calls) == read_calls,
                "same-direction refusal reached the fake native API")
        closer.start()
        _assert(close_started.wait(2.0), "close worker did not start")
        with transport._candidate_native_condition:
            _assert(transport._candidate_native_condition.wait_for(
                lambda: transport._candidate_retiring, timeout=2.0),
                "close did not mark the transport retiring")
        _assert(not close_done.is_set(),
                "close returned while admitted native submit calls were active")
        _assert(transport.handle == 101,
                "transport handle closed while two native calls were active")
    finally:
        release["read"].set()
        release["write"].set()
        if readers.ident is not None:
            readers.join(3.0)
        if writers.ident is not None:
            writers.join(3.0)
        if closer.ident is not None:
            closer.join(3.0)
    _assert(not readers.is_alive() and not writers.is_alive() and
            not closer.is_alive() and not failures,
            "native direction worker failed or did not exit")
    _assert(close_done.is_set() and
            (not close_errors or
             (len(close_errors) == 1 and
              isinstance(close_errors[0], module._CandidateRetirementPending))),
            f"close did not report retained terminal work safely: {close_errors!r}")
    if close_errors:
        _assert(transport.handle == 101,
                "pending close released the handle before records drained")
    else:
        _assert(transport.handle is None,
                "successful close returned with the file handle still open")
    _assert(not transport._candidate_native_records,
            "terminal read/write records were not consumer-retired")
    transport.close()
    _assert(transport.handle is None and kernel.calls.count(("CloseHandle", 101)) == 1,
            "handle did not retire after both directions finished")
    return 1


def run_client_generation_checks() -> int:
    """Direct fake-provider checks for client lease and frame lifetimes."""
    module = build_candidate_module()
    checks = 0

    # An unconnected client cannot close a pipe owned by another client.
    shared = _FakeClientPipe()
    owner = _make_client(module, shared)
    other = _make_client(module, shared)
    owner.connect()
    other.close()
    _assert(shared.is_open and shared.close_calls == 0,
            "unconnected client closed another generation's provider")
    try:
        other.connect()
    except module.ControlClientError:
        pass
    else:
        raise AssertionError("second client acquired the exclusive generation broker")
    _assert(shared.connect_calls == 1 and len(shared.writes) == 1,
            "rejected second client touched the active provider")
    owner.close()
    _assert(shared.close_calls == 1 and not shared.is_open,
            "owner generation was not closed exactly once")
    owner.connect()
    _assert(shared.connect_calls == 2 and len(shared.writes) == 2 and shared.is_open,
            "successfully drained client could not start a later generation")
    owner.close()
    _assert(shared.close_calls == 2 and not shared.is_open,
            "reconnected generation was not closed exactly once")
    checks += 1

    # A same-client concurrent connect is rejected before a second provider call.
    pipe = _FakeClientPipe(block_connect=True)
    client = _make_client(module, pipe)
    connect_errors = []

    def first_connect():
        try:
            client.connect()
        except BaseException as error:
            connect_errors.append(error)

    worker = threading.Thread(target=first_connect, daemon=True)
    try:
        worker.start()
        _assert(pipe.connect_entered.wait(2.0), "first connect did not reach provider")
        try:
            client.connect()
        except module.ControlClientError:
            pass
        else:
            raise AssertionError("same-client parallel connect was not rejected")
        _assert(pipe.connect_calls == 1, "parallel connect reached provider twice")
    finally:
        pipe.connect_release.set()
        worker.join(3.0)
    _assert(not worker.is_alive() and not connect_errors and
            len(pipe.writes) == 1 and pipe.is_open,
            "serialized connect did not finish its single neutral handshake")
    client.close()
    checks += 1

    # Close observed during a blocked connect prevents verify and neutral write.
    pipe = _FakeClientPipe(block_connect=True)
    client = _make_client(module, pipe)
    errors = []

    def connect_client():
        try:
            client.connect()
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=connect_client, daemon=True)
    try:
        worker.start()
        _assert(pipe.connect_entered.wait(2.0), "client connect did not enter fake provider")
        client.close()
        _assert(pipe.close_calls == 0,
                "close touched provider while its connect call was still active")
    finally:
        pipe.connect_release.set()
        worker.join(3.0)
    _assert(not worker.is_alive(), "blocked-connect worker did not exit")
    _assert(len(errors) == 1 and isinstance(errors[0], module.ControlClientError),
            "late client connect did not report retirement")
    _assert(pipe.verify_calls == 0 and not pipe.writes and
            pipe.close_calls == 1 and not pipe.is_open,
            "late client connect verified, handshook, or escaped cleanup")
    checks += 1

    # Close during identity verification prevents the later neutral handshake.
    pipe = _FakeClientPipe(block_verify=True)
    client = _make_client(module, pipe)
    errors = []
    def verify_connect():
        try:
            client.connect()
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=verify_connect, daemon=True)
    try:
        worker.start()
        _assert(pipe.verify_entered.wait(2.0), "identity check did not enter fake provider")
        client.close()
        _assert(pipe.close_calls == 0,
                "close touched provider during peer verification")
    finally:
        pipe.verify_release.set()
        worker.join(3.0)
    _assert(not worker.is_alive() and len(errors) == 1 and
            isinstance(errors[0], module.ControlClientError) and
            not pipe.writes and pipe.close_calls == 1,
            "late identity check allowed a neutral handshake or lost cleanup")
    checks += 1

    # A handshake already inside provider.write may finish, but close defers cleanup.
    pipe = _FakeClientPipe(block_write=True)
    client = _make_client(module, pipe)
    errors = []
    def handshake_connect():
        try:
            client.connect()
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=handshake_connect, daemon=True)
    try:
        worker.start()
        _assert(pipe.write_entered.wait(2.0), "neutral handshake did not enter provider")
        client.close()
        _assert(pipe.close_calls == 0,
                "close retired provider during an admitted neutral handshake")
    finally:
        pipe.write_release.set()
        worker.join(3.0)
    _assert(not worker.is_alive() and len(errors) == 1 and
            isinstance(errors[0], module.ControlClientError) and
            len(pipe.writes) == 1 and pipe.close_calls == 1,
            "in-flight neutral handshake was not retired after its admitted write")
    checks += 1

    # A whole status frame holds its generation until parsing and publication end.
    pipe = _FakeClientPipe(block_read=True)
    pipe.status = _status_frame(module)
    client = _make_client(module, pipe)
    client.connect()
    results = []
    errors = []

    def read_status():
        try:
            results.append(client.read_status())
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=read_status, daemon=True)
    try:
        worker.start()
        _assert(pipe.read_entered.wait(2.0), "status reader did not enter fake provider")
        client.close()
        _assert(pipe.close_calls == 0,
                "close retired the provider before its full status frame returned")
        new_pipe = _FakeClientPipe()
        new_owner = _make_client(module, new_pipe)
        try:
            new_owner.connect()
        except module.ControlClientError:
            pass
        else:
            raise AssertionError("new owner entered before old frame retirement")
        _assert(new_pipe.connect_calls == 0,
                "new owner touched provider before old frame retirement")
    finally:
        pipe.read_release.set()
        worker.join(3.0)
    _assert(not worker.is_alive(), "status-frame worker did not exit")
    _assert(not errors and len(results) == 1 and results[0].timestamp_ns == 1,
            "in-flight old status frame did not complete consistently")
    _assert(pipe.close_calls == 1 and client._status_snapshot is None and
            client._last_status_timestamp_ns == 0,
            "retired frame published state or missed provider cleanup")
    new_owner.connect()
    _assert(new_pipe.connect_calls == 1 and new_pipe.is_open,
            "drained generation did not release the broker for its successor")
    new_owner.close()
    checks += 1

    # Invalid or raising handshake clocks retire the generation and close once.
    for bad_clock in (lambda: None, lambda: (_ for _ in ()).throw(RuntimeError("clock"))):
        pipe = _FakeClientPipe()
        client = _make_client(module, pipe, now_ns=bad_clock)
        try:
            client.connect()
        except module.ControlClientError:
            pass
        else:
            raise AssertionError("invalid handshake clock was accepted")
        _assert(pipe.close_calls == 1 and not pipe.is_open,
                "clock failure skipped or duplicated provider cleanup")
        checks += 1

    # A clock failure during an active neutral send also retires after its frame.
    pipe = _FakeClientPipe()
    ticks = iter((1,))

    def active_clock():
        try:
            return next(ticks)
        except StopIteration:
            return None

    client = _make_client(module, pipe, now_ns=active_clock)
    client.connect()
    try:
        client.send_command(0.0, 0.0, 0.0, False)
    except module.ControlClientError:
        pass
    else:
        raise AssertionError("invalid active-send clock was accepted")
    _assert(pipe.close_calls == 1 and not pipe.is_open and
            client._candidate_generation.phase == "DRAINED",
            "active-send clock failure did not retire exactly once")
    checks += 1

    # Unknown provider close retains the broker and is never retried blindly.
    pipe = _FakeClientPipe()
    client = _make_client(module, pipe)
    client.connect()
    pipe.close_error = OSError("synthetic close outcome unknown")
    client.close()
    client.close()
    _assert(pipe.close_calls == 1 and client._candidate_generation.phase == "RETIRING" and
            client._candidate_generation.cleanup_state == "UNKNOWN",
            "unknown provider close released or retried its generation")
    rejected = _make_client(module, _FakeClientPipe())
    try:
        rejected.connect()
    except module.ControlClientError:
        pass
    else:
        raise AssertionError("new generation entered while an old close was unknown")
    checks += 1
    return checks


def run_native_client_quarantine_check() -> int:
    """Check client lease retention while a fake native operation is pending."""
    module = build_candidate_module()
    kernel = _FakeKernel()
    kernel.wait_result = 0
    kernel.gor_results = [(True, 0, 64)]
    transport = _make_transport(module, kernel, handle=None)
    kernel.connect_handle = 101
    transport.verify_server = lambda: True
    client = _make_client(module, transport)
    client.connect()

    kernel.event_close_results = [True]
    kernel.gor_results = [(False, 996, 0), (False, 996, 0)]
    pending_buffer = ctypes.create_string_buffer(b"pending")
    try:
        transport._overlapped_io(kernel.WriteFile, pending_buffer, 7, 10)
    except OSError:
        pass
    else:
        raise AssertionError("fake pending operation was reported as terminal")
    transport._candidate_consume_buffer(pending_buffer)
    client.close()
    _assert(client._candidate_generation.cleanup_state == "PENDING" and
            transport.handle == 101 and transport._candidate_native_records,
            "client generation released a native operation still pending")
    kernel.gor_results = [(False, 995, 0)]
    client.close()
    _assert(client._candidate_generation.phase == "DRAINED" and
            transport.handle is None and not transport._candidate_native_records and
            kernel.calls.count(("CloseHandle", 101)) == 1,
            ("terminal native proof did not complete generation retirement: "
             f"phase={client._candidate_generation.phase}, handle={transport.handle}, "
             f"records={len(transport._candidate_native_records)}, "
             f"calls={kernel.calls}"))
    return 1


def run_v4_interleaving_checks() -> int:
    """Exercise close/provider and native event handoff interleavings."""
    module = build_candidate_module()
    checks = 0

    # A connect provider call admitted before close keeps close from returning
    # until the whole connect call has stopped issuing provider operations.
    pipe = _FakeClientPipe()
    client = _make_client(module, pipe)
    admitted = threading.Event()
    release = threading.Event()
    close_started = threading.Event()
    close_done = threading.Event()
    connect_errors = []
    close_errors = []

    def before_connect(name):
        if name == "connect":
            admitted.set()
            if not release.wait(2.0):
                raise TimeoutError("synthetic provider admission was not released")

    client._candidate_provider_gate.before_invoke = before_connect

    def connect_worker():
        try:
            client.connect()
        except BaseException as error:
            connect_errors.append(error)

    def close_worker():
        close_started.set()
        try:
            client.close()
        except BaseException as error:
            close_errors.append(error)
        finally:
            close_done.set()

    connect_thread = threading.Thread(target=connect_worker, daemon=True)
    close_thread = threading.Thread(target=close_worker, daemon=True)
    try:
        connect_thread.start()
        _assert(admitted.wait(2.0), "connect provider admission was not reached")
        close_thread.start()
        _assert(close_started.wait(2.0), "close worker did not start")
        generation = client._candidate_generation
        _assert(generation.retire_event.wait(2.0),
                "close did not publish retirement to the admitted connect")
        _assert(not close_done.is_set(),
                "close returned while an admitted connect could still reach provider")
    finally:
        release.set()
        if connect_thread.ident is not None:
            connect_thread.join(3.0)
        if close_thread.ident is not None:
            close_thread.join(3.0)
    _assert(not connect_thread.is_alive() and not close_thread.is_alive(),
            "connect/close interleaving left a worker alive")
    _assert(len(connect_errors) == 1 and
            isinstance(connect_errors[0], module.ControlClientError),
            f"retired connect did not stop before handshake: {connect_errors!r}")
    _assert(close_errors == [] and close_done.is_set() and
            pipe.verify_calls == 0 and pipe.writes == [] and
            pipe.close_calls == 1 and not pipe.is_open,
            "close returned before connect retirement and provider cleanup")
    checks += 1

    # A send admitted before close may finish, but close is a drain barrier and
    # cannot return while that command can still touch the provider.
    pipe = _FakeClientPipe()
    client = _make_client(module, pipe)
    client.connect()
    admitted = threading.Event()
    release = threading.Event()
    close_started = threading.Event()
    close_done = threading.Event()
    send_errors = []
    close_errors = []

    def before_write(name):
        if name == "write":
            admitted.set()
            if not release.wait(2.0):
                raise TimeoutError("synthetic provider write was not released")

    client._candidate_provider_gate.before_invoke = before_write

    def send_worker():
        try:
            client.send_command(0.0, 0.0, 0.0, False)
        except BaseException as error:
            send_errors.append(error)

    def close_send_worker():
        close_started.set()
        try:
            client.close()
        except BaseException as error:
            close_errors.append(error)
        finally:
            close_done.set()

    send_thread = threading.Thread(target=send_worker, daemon=True)
    close_thread = threading.Thread(target=close_send_worker, daemon=True)
    try:
        send_thread.start()
        _assert(admitted.wait(2.0), "send provider admission was not reached")
        close_thread.start()
        _assert(close_started.wait(2.0), "send close worker did not start")
        generation = client._candidate_generation
        _assert(generation.retire_event.wait(2.0),
                "close did not publish retirement to the admitted send")
        _assert(not close_done.is_set(),
                "close returned while an admitted command could still write")
    finally:
        release.set()
        if send_thread.ident is not None:
            send_thread.join(3.0)
        if close_thread.ident is not None:
            close_thread.join(3.0)
    _assert(not send_thread.is_alive() and not close_thread.is_alive(),
            "send/close interleaving left a worker alive")
    _assert(send_errors == [] and close_errors == [] and close_done.is_set() and
            len(pipe.writes) == 2 and pipe.close_calls == 1 and not pipe.is_open,
            "close did not wait for an admitted send before provider close")
    checks += 1

    # A CreateEvent handoff that resumes after retirement must not submit I/O.
    class BlockingCreateEventKernel(_FakeKernel):
        def __init__(self):
            super().__init__()
            self.create_event_entered = threading.Event()
            self.create_event_release = threading.Event()

        def CreateEventW(self, *args):
            self.create_event_entered.set()
            if not self.create_event_release.wait(2.0):
                raise TimeoutError("synthetic CreateEventW was not released")
            return super().CreateEventW(*args)

    kernel = BlockingCreateEventKernel()
    transport = _make_transport(module, kernel)
    io_errors = []

    def read_worker():
        try:
            transport.read(4)
        except BaseException as error:
            io_errors.append(error)

    io_thread = threading.Thread(target=read_worker, daemon=True)
    try:
        io_thread.start()
        _assert(kernel.create_event_entered.wait(2.0),
                "read did not enter fake CreateEventW")
        try:
            transport.close()
        except module._CandidateRetirementPending:
            pass
        else:
            raise AssertionError("close did not retain a record in CreateEventW")
        _assert(transport._candidate_retiring and transport.handle == 101,
                "close did not retire while preserving the captured handle")
    finally:
        kernel.create_event_release.set()
        if io_thread.ident is not None:
            io_thread.join(3.0)
    _assert(not io_thread.is_alive(), "CreateEvent interleaving left a worker alive")
    _assert(len(io_errors) == 1 and isinstance(io_errors[0], OSError) and
            not any(call[0] == "ReadFile" for call in kernel.calls) and
            not any(call[0] == "WriteFile" for call in kernel.calls),
            "retired native operation was submitted after CreateEventW returned")
    _assert(not transport._candidate_native_records and
            kernel.calls.count(("CloseHandle", 501)) == 1,
            "pre-submit rejection did not close its event and release its record")
    transport.close()
    _assert(transport.handle is None and kernel.calls.count(("CloseHandle", 101)) == 1,
            "retry after pre-submit retirement did not close the pipe handle")
    checks += 1

    class CloseThenReuseEventKernel(_FakeKernel):
        def __init__(self):
            super().__init__()
            self.interrupt_close = True

        def CloseHandle(self, handle):
            if handle in self.events and self.interrupt_close:
                self.calls.append(("CloseHandle", handle))
                self.interrupt_close = False
                self.events[handle] = "replacement-event"
                raise KeyboardInterrupt("synthetic close result handoff loss")
            return super().CloseHandle(handle)

    # Both the normal completion path and reaper must quarantine a close whose
    # native side effect happened but whose Python result became unknown.
    for close_in_reaper in (False, True):
        kernel = CloseThenReuseEventKernel()
        transport = _make_transport(module, kernel)
        if close_in_reaper:
            kernel.wait_result = module.WAIT_FAILED
            kernel.gor_results = [(False, 996, 0)]
            buffer = b"command"
            try:
                transport.write(buffer)
            except OSError:
                pass
            else:
                raise AssertionError("pending fake write was reported as complete")
            record = next(iter(transport._candidate_native_records.values()))
            _assert(record.consumer_done and not record.call_active,
                    "reaper fixture did not finish its Python consumer")
            kernel.gor_results = [(True, 0, len(buffer))]
            try:
                transport._reap_native_io_candidate()
            except KeyboardInterrupt:
                pass
            else:
                raise AssertionError("reaper close handoff interruption was hidden")
        else:
            kernel.wait_result = module.WAIT_OBJECT_0
            kernel.gor_results = [(True, 0, 7)]
            try:
                transport.write(b"command")
            except KeyboardInterrupt:
                pass
            else:
                raise AssertionError("operation close handoff interruption was hidden")
            record = next(iter(transport._candidate_native_records.values()))

        _assert(record.event_close_state == "UNKNOWN" and
                record.event_close_unknown and record.event_closed is False and
                kernel.events[501] == "replacement-event",
                "unknown event close was not quarantined after numeric reuse")
        _assert(transport._reap_native_io_candidate() == 0 and
                kernel.calls.count(("CloseHandle", 501)) == 1 and
                kernel.events[501] == "replacement-event",
                "reaper retried an event handle with an unknown close result")
        _assert(record in transport._candidate_native_records.values(),
                "unknown event-close record was released")
        checks += 1

    remaining = [thread for thread in threading.enumerate()
                 if thread.name.startswith("Thread-") and thread.is_alive()]
    _assert(not remaining, f"synthetic workers remain alive: {remaining!r}")
    return checks


if __name__ == "__main__":
    print("adapter candidate checks:", run_candidate_checks())
    print("transport close checks:", run_transport_close_checks())
    print("native direction slots:", run_direction_slot_check())
    print("client generation checks:", run_client_generation_checks())
    print("native/client quarantine check:", run_native_client_quarantine_check())
    print("v4 interleaving checks:", run_v4_interleaving_checks())
