"""In-memory AST patch candidate for ControlClient's Windows I/O helper.

This file does not modify control_client.py. It replaces the actual
_WindowsPipeTransport._overlapped_io method only in a compiled in-memory module
and directly probes that method with a fake kernel. It is not a complete
ControlClient generation adapter: close/connect arbitration, outer status-frame
leases, provider aliases, and shared service quota integration remain separate.

Edited by: OpenAI-Codex_Responsible: Source_Code
"""
from __future__ import annotations

import ast
import ctypes
import hashlib
import threading
import types
from pathlib import Path


SOURCE_SHA256 = "4CB97B57CDBB92CB711E67E6AC4B1095E7C651B2013B7E5E1E0FD56A95A9AA38"
SOURCE_PATH = Path(__file__).resolve().parents[1] / "ets2ap" / "control_client.py"


_SUPPORT_SOURCE = '''
class _CandidateNativeIoRecord:
    def __init__(self, identifier, handle, buffer, size):
        self.identifier = identifier
        self.handle = handle
        self.buffer = buffer
        self.size = size
        self.overlapped = None
        self.event = None
        self.transferred = None
        self.submitted = False
        self.state = "CREATING"
        self.event_close_unknown = False
        self.active_api_calls = 0


def _candidate_api(record, function, *args):
    record.active_api_calls += 1
    try:
        return function(*args)
    finally:
        record.active_api_calls -= 1
'''


_METHOD_SOURCE = '''
class _CandidateMethods:
    def _overlapped_io(self, operation, buffer, size: int, timeout_ms: int) -> int:
        state_lock = self._candidate_native_lock
        with state_lock:
            handle = self.handle
            if handle is None or self._candidate_native_fault:
                raise OSError("control transport is unavailable or quarantined")
            if len(self._candidate_native_records) >= 2:
                raise OSError("native operation slots are exhausted")
            allocation = ctypes.sizeof(buffer)
            tracked = sum(item.size for item in self._candidate_native_records.values())
            if tracked + allocation > 513:
                raise OSError("native buffer-byte reservation is exhausted")
            identifier = self._candidate_native_next_id
            self._candidate_native_next_id += 1
            record = _CandidateNativeIoRecord(identifier, handle, buffer, allocation)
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

            try:
                submitted = _candidate_api(
                    record, operation, handle, buffer, size,
                    ctypes.byref(record.transferred), ctypes.byref(record.overlapped))
            except BaseException:
                record.state = "UNKNOWN_SUBMIT"
                self._candidate_mark_native_fault()
                raise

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
                        record.consumer_done = True

            try:
                event_closed = _candidate_api(
                    record, self.kernel.CloseHandle, event)
            except BaseException:
                record.event_close_unknown = True
                record.state = "UNKNOWN_EVENT_CLOSE"
                self._candidate_mark_native_fault()
                raise
            if not event_closed:
                record.event_close_unknown = True
                record.state = "UNKNOWN_EVENT_CLOSE"
                self._candidate_mark_native_fault()
                raise OSError(ctypes.get_last_error(), "CloseHandle(event) failed")

            with state_lock:
                self._candidate_native_records.pop(identifier, None)
            if record.state == "TERMINAL_CANCELLED":
                raise OSError(995, "overlapped operation was cancelled")
            if timed_out:
                raise TimeoutError("control pipe I/O exceeded its deadline")
            if wait_failed:
                raise OSError(wait_error, "WaitForSingleObject failed")
            return record.transferred.value
        except BaseException:
            if record.state not in ("TERMINAL_SUCCESS", "TERMINAL_CANCELLED"):
                self._candidate_mark_native_fault()
            raise

    def _candidate_mark_native_fault(self):
        with self._candidate_native_lock:
            self._candidate_native_fault = True

    def _reap_native_io_candidate(self) -> int:
        """Recheck only submitted unknown operations on their captured handle."""
        reaped = 0
        with self._candidate_native_lock:
            records = tuple(self._candidate_native_records.values())
        for record in records:
            if (not record.submitted or record.event_close_unknown or
                    record.active_api_calls):
                continue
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
            if not self.kernel.CloseHandle(record.event):
                record.event_close_unknown = True
                record.state = "UNKNOWN_EVENT_CLOSE"
                continue
            with self._candidate_native_lock:
                if self._candidate_native_records.get(record.identifier) is record:
                    self._candidate_native_records.pop(record.identifier)
                    reaped += 1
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
    candidate_methods = {
        item.name: item for item in method_class.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    replaced = {"_overlapped_io", "_candidate_mark_native_fault", "_reap_native_io_candidate"}
    existing = {item.name: item for item in class_node.body
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if set(candidate_methods) != replaced or "_overlapped_io" not in existing:
        raise RuntimeError("candidate AST target methods are missing or duplicated")
    class_node.body = [
        item for item in class_node.body
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) or
        item.name not in replaced
    ]
    class_node.body.extend(candidate_methods.values())
    init_method = existing.get("__init__")
    if init_method is None:
        raise RuntimeError("transport constructor is missing")
    init_index = next(
        (index for index, statement in enumerate(init_method.body)
         if isinstance(statement, ast.Assign) and any(
             isinstance(target, ast.Attribute) and target.attr == "handle"
             for target in statement.targets)),
        None,
    )
    if init_index is None:
        raise RuntimeError("transport handle initialization anchor is missing")
    init_method.body.insert(init_index + 1, ast.parse(
        "self._candidate_native_lock = threading.RLock()\n"
        "self._candidate_native_records = {}\n"
        "self._candidate_native_next_id = 1\n"
        "self._candidate_native_fault = False"
    ))
    tree.body[tree.body.index(class_node):tree.body.index(class_node)] = support_nodes
    ast.fix_missing_locations(tree)
    module = types.ModuleType("ets2ap.control_client_adapter_candidate")
    module.__file__ = str(SOURCE_PATH)
    module.__package__ = "ets2ap"
    exec(compile(tree, str(SOURCE_PATH), "exec"), module.__dict__)
    return module


class _FakeKernel:
    def __init__(self):
        self.calls = []
        self.wait_result = None
        self.gor_results = []
        self.event_close_results = [True]
        self.mutate_transport = None
        self.raise_on_wait = False

    @staticmethod
    def _write_dword(pointer, value):
        ctypes.cast(pointer, ctypes.POINTER(ctypes.c_ulong))[0] = value

    def CreateEventW(self, *_args):
        self.calls.append(("CreateEventW",))
        return 501

    def WriteFile(self, handle, _buffer, size, transferred, _overlapped):
        self.calls.append(("WriteFile", handle))
        ctypes.set_last_error(997)
        return False

    def ReadFile(self, handle, _buffer, size, transferred, _overlapped):
        self.calls.append(("ReadFile", handle))
        self._write_dword(transferred, size)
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
        if handle == 501:
            return self.event_close_results.pop(0)
        return True


def _make_transport(module, kernel):
    transport = object.__new__(module._WindowsPipeTransport)
    transport.kernel = kernel
    transport.handle = 101
    transport._candidate_native_lock = threading.RLock()
    transport._candidate_native_records = {}
    transport._candidate_native_next_id = 1
    transport._candidate_native_fault = False
    return transport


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
            record.event == 501 and record.state == "UNKNOWN_SUBMIT",
            "BaseException lost pending operation references")
    _assert(not any(call == ("CloseHandle", 501) for call in kernel.calls),
            "BaseException path closed an event without terminal proof")
    checks += 1

    return checks


if __name__ == "__main__":
    print("adapter candidate checks:", run_candidate_checks())
