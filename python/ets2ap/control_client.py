"""Fail-closed Windows client for the Control.v1 pipe.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_freshness_review
Edited by: OpenAI-Codex_Source_Code
"""

from __future__ import annotations

import ctypes
import os
import struct
import sys
import threading
import time
from contextlib import contextmanager
from ctypes import wintypes
from typing import Callable

from .control_protocol import (
    COMMAND_SIZE,
    MAX_PACKET_SIZE,
    MAX_STATUS_AGE_NS,
    STATUS_MAGIC,
    STATUS_PREFIX_SIZE,
    STATUS_V11_SIZE,
    ControlCapabilities,
    ControlStatus,
    REQUIRED_ENGAGE_FLAGS,
    SafetyFlags,
    encode_command,
    parse_status,
)

PIPE_NAME = r"\\.\pipe\ETS2AP_Control_v1"
ERROR_PIPE_BUSY = 231
ERROR_IO_PENDING = 997
ERROR_FILE_NOT_FOUND = 2
ERROR_SEM_TIMEOUT = 121
OPEN_EXISTING = 3
FILE_SHARE_READ = 0x1
FILE_SHARE_WRITE = 0x2
FILE_SHARE_DELETE = 0x4
GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_FLAG_OVERLAPPED = 0x40000000
SECURITY_SQOS_PRESENT = 0x00100000
SECURITY_IDENTIFICATION = 0x00010000
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258
STATUS_FRAME_TIMEOUT_NS = 100_000_000
STATUS_FRAME_TIMEOUT_S = STATUS_FRAME_TIMEOUT_NS / 1_000_000_000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_USER_CLASS = 1


class _OverlappedOffset(ctypes.Structure):
    _fields_ = [("offset", wintypes.DWORD), ("offset_high", wintypes.DWORD)]


class _OverlappedUnion(ctypes.Union):
    _fields_ = [("offset", _OverlappedOffset), ("pointer", ctypes.c_void_p)]


class _Overlapped(ctypes.Structure):
    _fields_ = [("internal", ctypes.c_size_t), ("internal_high", ctypes.c_size_t),
                ("position", _OverlappedUnion), ("event", ctypes.c_void_p)]


class ControlClientError(RuntimeError):
    """The control pipe is unavailable, untrusted, or protocol-invalid."""


class _PipeTransport:
    def connect(self, timeout_ms: int) -> None:
        raise NotImplementedError

    def verify_server(self) -> bool:
        raise NotImplementedError

    def write(self, packet: bytes) -> None:
        raise NotImplementedError

    def read(self, size: int, timeout_ms: int = 100) -> bytes:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError


class _WindowsPipeTransport(_PipeTransport):
    # Reserve space before submission so unresolved kernel operations stay alive.
    _io_slots = threading.BoundedSemaphore(64)
    _pending = {}
    _pending_lock = threading.Lock()

    def __new__(cls, *args, **kwargs):
        transport = super().__new__(cls)
        transport._handle_lock = threading.Lock()
        transport._in_flight = 0
        transport._closing = False
        return transport

    def __init__(self, trusted_server_image: str, pipe_name: str = PIPE_NAME) -> None:
        if sys.platform != "win32":
            raise OSError("Control.v1 named pipes require Windows")
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        self._configure()
        self.trusted_server_image = self._canonical_image(trusted_server_image)
        self.user_sid = self._process_sid(self.kernel.GetCurrentProcess())
        self.pipe_name = pipe_name
        self.handle: int | None = None

    def _configure(self) -> None:
        k, a = self.kernel, self.advapi
        for name, args, result in (
            ("WaitNamedPipeW", [wintypes.LPCWSTR, wintypes.DWORD], wintypes.BOOL),
            ("CreateFileW", [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                              ctypes.c_void_p], ctypes.c_void_p),
            ("GetNamedPipeServerProcessId", [ctypes.c_void_p,
                                              ctypes.POINTER(wintypes.ULONG)], wintypes.BOOL),
            ("OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], ctypes.c_void_p),
            ("QueryFullProcessImageNameW", [ctypes.c_void_p, wintypes.DWORD,
                                             wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
            ("GetFinalPathNameByHandleW", [ctypes.c_void_p, wintypes.LPWSTR,
                                             wintypes.DWORD, wintypes.DWORD], wintypes.DWORD),
            ("CloseHandle", [ctypes.c_void_p], wintypes.BOOL),
            ("GetCurrentProcess", [], ctypes.c_void_p),
            ("CreateEventW", [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL,
                                wintypes.LPCWSTR], ctypes.c_void_p),
            ("WaitForSingleObject", [ctypes.c_void_p, wintypes.DWORD], wintypes.DWORD),
            ("GetOverlappedResult", [ctypes.c_void_p, ctypes.POINTER(_Overlapped),
                                      ctypes.POINTER(wintypes.DWORD), wintypes.BOOL],
             wintypes.BOOL),
            ("CancelIoEx", [ctypes.c_void_p, ctypes.POINTER(_Overlapped)], wintypes.BOOL),
            ("ReadFile", [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                           ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p], wintypes.BOOL),
            ("WriteFile", [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD,
                            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p], wintypes.BOOL),
        ):
            function = getattr(k, name)
            function.argtypes, function.restype = args, result
        a.OpenProcessToken.argtypes = [ctypes.c_void_p, wintypes.DWORD,
                                       ctypes.POINTER(ctypes.c_void_p)]
        a.OpenProcessToken.restype = wintypes.BOOL
        a.GetTokenInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p,
                                          wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        a.GetTokenInformation.restype = wintypes.BOOL
        a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p,
                                             ctypes.POINTER(ctypes.c_void_p)]
        a.ConvertSidToStringSidW.restype = wintypes.BOOL
        k.LocalFree.argtypes = [ctypes.c_void_p]
        k.LocalFree.restype = ctypes.c_void_p

    def _canonical_image(self, path: str) -> str:
        if not path or not os.path.isfile(path):
            raise ValueError("trusted server executable does not exist")
        handle = self.kernel.CreateFileW(
            os.path.abspath(path), 0, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            None, OPEN_EXISTING, 0, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            length = self.kernel.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
            if not length or length >= len(buffer):
                raise ctypes.WinError(ctypes.get_last_error())
            return buffer.value.upper()
        finally:
            self.kernel.CloseHandle(handle)

    def _process_sid(self, process: int) -> str:
        token = ctypes.c_void_p()
        if not self.advapi.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            needed = wintypes.DWORD()
            self.advapi.GetTokenInformation(token, TOKEN_USER_CLASS, None, 0,
                                            ctypes.byref(needed))
            if not needed.value:
                raise ctypes.WinError(ctypes.get_last_error())
            data = ctypes.create_string_buffer(needed.value)
            if not self.advapi.GetTokenInformation(token, TOKEN_USER_CLASS, data, needed,
                                                   ctypes.byref(needed)):
                raise ctypes.WinError(ctypes.get_last_error())
            sid_pointer = ctypes.cast(data, ctypes.POINTER(ctypes.c_void_p))[0]
            text = ctypes.c_void_p()
            if not self.advapi.ConvertSidToStringSidW(sid_pointer, ctypes.byref(text)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                return ctypes.wstring_at(text)
            finally:
                self.kernel.LocalFree(text)
        finally:
            self.kernel.CloseHandle(token)

    def connect(self, timeout_ms: int) -> None:
        with self._handle_lock:
            if self.handle is not None or self._in_flight:
                raise OSError("control transport has an outstanding handle")
            self._closing = False
            self._open(timeout_ms)

    def _open(self, timeout_ms: int) -> None:
        if timeout_ms < 1:
            raise ValueError("control pipe connection timeout must be positive")
        deadline = time.monotonic() + timeout_ms / 1000
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("control pipe did not become available")
            wait_ms = max(1, int(remaining * 1000 + 0.999))
            if not self.kernel.WaitNamedPipeW(self.pipe_name, wait_ms):
                error = ctypes.get_last_error()
                if error not in (ERROR_FILE_NOT_FOUND, ERROR_PIPE_BUSY, ERROR_SEM_TIMEOUT):
                    raise ctypes.WinError(error)
                if error == ERROR_FILE_NOT_FOUND:
                    time.sleep(min(0.01, max(0.0, deadline - time.monotonic())))
                continue
            handle = self.kernel.CreateFileW(
                self.pipe_name, GENERIC_READ | GENERIC_WRITE, 0, None, OPEN_EXISTING,
                FILE_FLAG_OVERLAPPED | SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION, None)
            if handle != ctypes.c_void_p(-1).value:
                self.handle = handle
                return
            error = ctypes.get_last_error()
            if error not in (ERROR_FILE_NOT_FOUND, ERROR_PIPE_BUSY):
                raise ctypes.WinError(error)

    def verify_server(self) -> bool:
        if self.handle is None:
            return False
        pid = wintypes.ULONG()
        if not self.kernel.GetNamedPipeServerProcessId(self.handle, ctypes.byref(pid)) or not pid.value:
            return False
        process = self.kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not process:
            return False
        try:
            image = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(image))
            if not self.kernel.QueryFullProcessImageNameW(process, 0, image, ctypes.byref(size)):
                return False
            return (self._canonical_image(image.value) == self.trusted_server_image
                    and self._process_sid(process) == self.user_sid)
        except (OSError, ValueError):
            return False
        finally:
            self.kernel.CloseHandle(process)

    def write(self, packet: bytes) -> None:
        if self.handle is None:
            raise OSError("control pipe is not connected")
        offset = 0
        while offset < len(packet):
            chunk = packet[offset:]
            buffer = ctypes.create_string_buffer(chunk)
            written = self._overlapped_io(self.kernel.WriteFile, buffer, len(chunk), 100)
            if written == 0:
                raise EOFError("control pipe closed during write")
            offset += written

    def read(self, size: int, timeout_ms: int = 100) -> bytes:
        if self.handle is None:
            raise OSError("control pipe is not connected")
        buffer = ctypes.create_string_buffer(size)
        received = self._overlapped_io(self.kernel.ReadFile, buffer, size, timeout_ms)
        return buffer.raw[:received]

    def _overlapped_io(self, operation, buffer, size: int, timeout_ms: int) -> int:
        overlapped = _Overlapped()
        transferred = wintypes.DWORD()
        with self._handle_lock:
            handle = self.handle
            if handle is None or self._closing:
                raise OSError("control pipe is not connected")
            if not self._io_slots.acquire(blocking=False):
                raise OSError("native control I/O capacity exhausted")
            self._in_flight += 1
        event = None
        unresolved = False
        try:
            event = self.kernel.CreateEventW(None, True, False, None)
            if not event:
                raise ctypes.WinError(ctypes.get_last_error())
            overlapped.event = event
            unresolved = True
            if operation(handle, buffer, size, ctypes.byref(transferred),
                         ctypes.byref(overlapped)):
                unresolved = False
                return transferred.value
            error = ctypes.get_last_error()
            if error != ERROR_IO_PENDING:
                unresolved = False
                raise ctypes.WinError(error)
            result = self.kernel.WaitForSingleObject(event, max(1, timeout_ms))
            if result != WAIT_OBJECT_0:
                wait_error = ctypes.get_last_error()
                self.kernel.CancelIoEx(handle, ctypes.byref(overlapped))
                completed = self.kernel.GetOverlappedResult(
                    handle, ctypes.byref(overlapped), ctypes.byref(transferred), False)
                unresolved = not completed and ctypes.get_last_error() != 995
                if result == WAIT_TIMEOUT:
                    raise TimeoutError("control pipe I/O exceeded its deadline")
                raise ctypes.WinError(wait_error)
            if not self.kernel.GetOverlappedResult(handle, ctypes.byref(overlapped),
                                                   ctypes.byref(transferred), False):
                error = ctypes.get_last_error()
                unresolved = error != 995
                raise ctypes.WinError(error)
            unresolved = False
            return transferred.value
        finally:
            if unresolved:
                with self._pending_lock:
                    self._pending[id(overlapped)] = (self, handle, buffer, overlapped, transferred)
                with self._handle_lock:
                    self._closing = True
            else:
                if event:
                    self.kernel.CloseHandle(event)
                with self._handle_lock:
                    self._in_flight -= 1
                    if self._closing and self._in_flight == 0:
                        self._close_handle()
                self._io_slots.release()

    def close(self) -> None:
        with self._handle_lock:
            self._closing = True
            if not self._in_flight:
                self._close_handle()

    def _close_handle(self) -> None:
        if self.handle is not None:
            if not self.kernel.CloseHandle(self.handle):
                raise ctypes.WinError(ctypes.get_last_error())
            self.handle = None


class ControlClient:
    """Synchronous pipe client; callers must schedule sends independently of status reads."""

    # A lease spans a whole frame, including its error cleanup. Edited by: OpenAI-Codex
    _owners_lock = threading.Lock()
    _owners = {}
    _failed_closes = {}

    def __init__(self, trusted_server_image: str, *,
                 authorize_engage: Callable[[], bool] | None = None,
                 pipe: _PipeTransport | None = None,
                 pipe_name: str = PIPE_NAME,
                 now_ns: Callable[[], int] = time.perf_counter_ns) -> None:
        self._pipe = (pipe if pipe is not None else
                      _WindowsPipeTransport(trusted_server_image, pipe_name))
        self._authorize_engage = authorize_engage or (lambda: False)
        self._now_ns = now_ns
        self._connected = False
        self._sequence = 0
        self._last_command_timestamp_ns = 0
        self._last_status_timestamp_ns = 0
        self._last_accepted_sequence = 0
        self._status_capabilities = ControlCapabilities(0)
        self._status_snapshot: tuple[int, ControlCapabilities] | None = None
        self._send_lock = threading.Lock()
        self._sequence_lock = threading.Lock()
        self._read_lock = threading.Lock()
        self._calls = 0
        self._retiring = False

    @contextmanager
    def _operation(self, *, connecting=False):
        key = id(self._pipe)
        with self._owners_lock:
            owner = self._owners.get(key)
            if connecting and owner is self and self._connected:
                active = False
            else:
                if connecting:
                    if owner is not None or key in self._failed_closes:
                        raise ControlClientError("control transport is busy")
                    self._owners[key] = self
                    self._retiring = False
                elif owner is not self or not self._connected:
                    raise ControlClientError("control pipe is not connected")
                self._calls += 1
                active = True
        try:
            yield active
        finally:
            if active:
                with self._owners_lock:
                    self._calls -= 1
                    close = self._retiring and self._calls == 0
                if close:
                    self._finish_close()

    def connect(self, timeout_ms: int = 1000) -> None:
        with self._operation(connecting=True) as start:
            if start:
                self._connect(timeout_ms)

    def _connect(self, timeout_ms: int) -> None:
        with self._sequence_lock:
            self._status_snapshot = None
        self._sequence = 0
        self._last_command_timestamp_ns = 0
        self._last_status_timestamp_ns = 0
        self._last_accepted_sequence = 0
        self._status_capabilities = ControlCapabilities(0)
        try:
            self._pipe.connect(timeout_ms)
            with self._owners_lock:
                if self._retiring:
                    raise ControlClientError("control connection was closed")
            if not self._pipe.verify_server():
                raise ControlClientError("control server identity check failed")
            with self._send_lock:
                with self._owners_lock:
                    if self._retiring:
                        raise ControlClientError("control connection was closed")
                self._send_locked(0.0, 0.0, 0.0, False)
                with self._owners_lock:
                    if self._retiring:
                        raise ControlClientError("control connection was closed")
                    self._connected = True
        except BaseException as error:
            self._close_transport()
            if not isinstance(error, Exception) or isinstance(error, ControlClientError):
                raise
            raise ControlClientError("control pipe connection failed") from error

    def send_command(self, steering: float, throttle: float, brake: float,
                     engage: bool = False,
                     safety_flags: SafetyFlags | int = 0) -> int:
        with self._operation(), self._send_lock:
            if not self._connected:
                raise ControlClientError("control pipe is not connected")
            if engage:
                if not self._authorize_engage():
                    raise ControlClientError("engagement has not been explicitly authorized")
                if not self._status_capabilities & ControlCapabilities.SAFETY_FLAGS_V11:
                    raise ControlClientError("server does not advertise v1.1 safety-flag support")
                if self._command_time() - self._last_status_timestamp_ns > MAX_STATUS_AGE_NS:
                    raise ControlClientError("server safety status is not fresh")
                if (int(safety_flags) & REQUIRED_ENGAGE_FLAGS) != REQUIRED_ENGAGE_FLAGS:
                    raise ControlClientError("engagement is missing required safety claims")
                if int(safety_flags) & (1 << 5):
                    raise ControlClientError("manual input is active")
            return self._send_locked(steering, throttle, brake, engage, safety_flags)

    def _command_time(self) -> int:
        try:
            timestamp = self._now_ns()
            if type(timestamp) is not int or not 0 < timestamp < (1 << 64):
                raise ValueError("invalid timestamp")
            return timestamp
        except Exception as error:
            self._close_transport()
            raise ControlClientError("command clock is unavailable") from error

    def _send_locked(self, steering: float, throttle: float, brake: float,
                     engage: bool, safety_flags: SafetyFlags | int = 0) -> int:
        sequence = self._sequence + 1
        timestamp_ns = self._command_time()
        # A status can expire or become future-dated after the earlier check.
        # Neutral commands must remain available even when status is untrusted.
        if engage:
            status_timestamp_ns = self._last_status_timestamp_ns
            if (type(timestamp_ns) is not int or type(status_timestamp_ns) is not int or
                    not 0 < status_timestamp_ns <= timestamp_ns <= (1 << 64) - 1 or
                    timestamp_ns - status_timestamp_ns > MAX_STATUS_AGE_NS):
                self._close_transport()
                raise ControlClientError("server safety status is not fresh at send")
            # Copy one completed status while holding the lock only briefly.
            with self._sequence_lock:
                status_snapshot = self._status_snapshot
            if (status_snapshot is None or
                    not isinstance(status_snapshot[1], ControlCapabilities) or
                    not status_snapshot[1] & ControlCapabilities.SAFETY_FLAGS_V11 or
                    type(status_snapshot[0]) is not int or
                    not 0 < status_snapshot[0] <= timestamp_ns or
                    timestamp_ns - status_snapshot[0] > MAX_STATUS_AGE_NS):
                self._close_transport()
                raise ControlClientError("coherent server safety status is unavailable")
        if timestamp_ns <= self._last_command_timestamp_ns:
            self._close_transport()
            raise ControlClientError("monotonic clock did not advance")
        try:
            packet = encode_command(sequence, timestamp_ns, steering, throttle, brake,
                                    engage, safety_flags=safety_flags)
            if not COMMAND_SIZE <= len(packet) <= MAX_PACKET_SIZE:
                raise ControlClientError("encoder returned an invalid command frame")
            with self._sequence_lock:
                self._sequence = sequence
                self._last_command_timestamp_ns = timestamp_ns
            # Edited by: OpenAI-Codex_driver_authorization
            if engage and not self._authorize_engage():
                raise ControlClientError("authorization expired before command write")
            self._pipe.write(packet)
        except Exception as error:
            self._close_transport()
            if isinstance(error, ControlClientError):
                raise
            raise ControlClientError("control pipe write failed") from error
        return sequence

    def read_status(self) -> ControlStatus:
        with self._operation(), self._read_lock:
            return self._read_status_locked()

    def _read_status_locked(self) -> ControlStatus:
        if not self._connected:
            raise ControlClientError("control pipe is not connected")
        try:
            first_byte = self._pipe.read(1, 100)
            if not first_byte:
                raise EOFError("control pipe closed during frame")
            frame_deadline_ns = time.monotonic_ns() + STATUS_FRAME_TIMEOUT_NS
            header = first_byte + self._read_exact(15, deadline_ns=frame_deadline_ns)
            magic, major, minor, packet_size, reserved = struct.unpack("<IHHII", header)
            if magic != STATUS_MAGIC or major != 1 or reserved != 0:
                raise ControlClientError("invalid status header")
            if not STATUS_PREFIX_SIZE <= packet_size <= MAX_PACKET_SIZE:
                raise ControlClientError("status packet size is outside the supported range")
            if minor == 0 and packet_size != STATUS_PREFIX_SIZE:
                raise ControlClientError("v1.0 status packet must be exactly 64 bytes")
            if minor > 0 and packet_size < STATUS_V11_SIZE:
                raise ControlClientError("v1.1 status packet is missing its capability field")
            packet = header + self._read_exact(packet_size - len(header),
                                               deadline_ns=frame_deadline_ns)
            status = parse_status(
                packet,
                now_ns=self._now_ns(),
                previous_timestamp_ns=self._last_status_timestamp_ns,
            )
            with self._sequence_lock:
                sent_sequence = self._sequence
            if status.last_accepted_sequence > sent_sequence:
                raise ControlClientError("status acknowledges an unsent command")
            if status.last_accepted_sequence < self._last_accepted_sequence:
                raise ControlClientError("status command acknowledgement moved backwards")
            self._last_accepted_sequence = status.last_accepted_sequence
            self._last_status_timestamp_ns = status.timestamp_ns
            self._status_capabilities = status.capabilities
            # Publish time and capabilities from one validated packet together.
            with self._sequence_lock:
                if self._connected:
                    self._status_snapshot = (status.timestamp_ns, status.capabilities)
            return status
        except Exception as error:
            self._close_transport()
            if isinstance(error, ControlClientError):
                raise
            raise ControlClientError("control status read failed") from error

    def _read_exact(self, size: int, *, deadline_ns: int) -> bytes:
        result = bytearray()
        while len(result) < size:
            remaining_ns = deadline_ns - time.monotonic_ns()
            if remaining_ns <= 0:
                raise TimeoutError("control status frame exceeded its deadline")
            timeout_ms = (remaining_ns + 999_999) // 1_000_000
            chunk = self._pipe.read(size - len(result), timeout_ms)
            if not chunk:
                raise EOFError("control pipe closed during frame")
            result.extend(chunk)
        if time.monotonic_ns() > deadline_ns:
            raise TimeoutError("control status frame exceeded its deadline")
        return bytes(result)

    def close(self) -> None:
        self._close_transport()

    def _close_transport(self) -> None:
        with self._owners_lock:
            if self._owners.get(id(self._pipe)) is not self or self._retiring:
                return
            self._retiring = True
            # Prevent a concurrent reader from publishing while disconnected.
            with self._sequence_lock:
                self._connected = False
                self._status_snapshot = None
            close = self._calls == 0
        if close:
            self._finish_close()

    def _finish_close(self) -> None:
        key = id(self._pipe)
        try:
            self._pipe.close()
        except BaseException as error:
            with self._owners_lock:
                self._failed_closes[key] = self._pipe
            if not isinstance(error, Exception):
                raise
        finally:
            with self._owners_lock:
                del self._owners[key]
