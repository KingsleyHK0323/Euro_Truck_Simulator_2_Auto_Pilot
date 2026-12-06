"""Development UI status server for the Windows UI v1 named pipe.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_resume_ui
Edited by: OpenAI-Codex_Source_Code
Edited by: OpenAI-Codex_guard_review
"""

from __future__ import annotations

import argparse
import ctypes
import math
import msvcrt
import os
import struct
import sys
import threading
import time
from dataclasses import replace
from ctypes import wintypes

from .control_client import ControlClient, ControlClientError, MAX_STATUS_AGE_NS
from .control_protocol import ControlReason, ControlState, SafetyFlags, ControlStatus
from .control_protocol import ControlCapabilities, REQUIRED_ENGAGE_FLAGS
from .driver_control import DEFAULT_TARGET_SPEED_MPS, MIN_LANE_CONFIDENCE, DriverCommand, MAX_TELEMETRY_AGE_S
from .driver_runtime import DriverAssistRuntime, DriverTick, SignalCaution, red_signal_sources
from .game_signals import GameSignalReader
from .game_traffic import GameTrafficReader
from .telemetry import ControlResponse, TelemetryReader, TelemetrySummary, input_ratio
from .perception_protocol import MAX_FRAME_AGE_NS, PerceptionFrame, placement_pairing_deadline
from .perception import PerceptionReader
from .ui_protocol import MAX_FRAME, SUPPORTED_VERSIONS, VERSION, frame, message, parse

PIPE_NAME = r"\\.\pipe\ETS2AP_UI_v1"
ERROR_IO_PENDING = 997
ERROR_PIPE_CONNECTED = 535
ERROR_BROKEN_PIPE = 109
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258
PIPE_ACCESS_DUPLEX = 0x00000003
FILE_FLAG_OVERLAPPED = 0x40000000
FILE_FLAG_FIRST_PIPE_INSTANCE = 0x00080000
PIPE_TYPE_BYTE = 0
PIPE_READMODE_BYTE = 0
PIPE_WAIT = 0
PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
TOKEN_QUERY = 0x0008
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
CONTROL_NEUTRAL_HEARTBEAT_INTERVAL_S = 0.05
MAX_NAVIGATION_AGE_NS = 250_000_000
UI_V13_STATUS_INTERVAL_NS = 50_000_000


class OVERLAPPED(ctypes.Structure):
    _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
                ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                ("hEvent", ctypes.c_void_p)]


class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", wintypes.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p),
                ("bInheritHandle", wintypes.BOOL)]


class TOKEN_USER(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]


class WinPipe:
    def __init__(self, trusted_ui_image: str):
        if sys.platform != "win32":
            raise OSError("Windows is required")
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        self._configure()
        self.trusted_ui_image = self._canonical_image(trusted_ui_image)
        self.user_sid = self._process_sid(self.kernel.GetCurrentProcess())
        descriptor = ctypes.c_void_p()
        sddl = f"D:P(A;;GA;;;{self.user_sid})"
        if not self.advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            security = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), descriptor, False)
            self.handle = self.kernel.CreateNamedPipeW(
                PIPE_NAME, PIPE_ACCESS_DUPLEX | FILE_FLAG_OVERLAPPED | FILE_FLAG_FIRST_PIPE_INSTANCE,
                PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT | PIPE_REJECT_REMOTE_CLIENTS,
                1, MAX_FRAME + 4, MAX_FRAME + 4, 0, ctypes.byref(security))
            if self.handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.kernel.LocalFree(descriptor)

    def _configure(self) -> None:
        k, a = self.kernel, self.advapi
        for name, args, result in (
            ("CreateNamedPipeW", [ctypes.c_wchar_p, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p], ctypes.c_void_p),
            ("CreateEventW", [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, ctypes.c_wchar_p], ctypes.c_void_p),
            ("ConnectNamedPipe", [ctypes.c_void_p, ctypes.POINTER(OVERLAPPED)], wintypes.BOOL),
            ("ReadFile", [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                          ctypes.POINTER(OVERLAPPED)], wintypes.BOOL),
            ("WriteFile", [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                           ctypes.POINTER(OVERLAPPED)], wintypes.BOOL),
            ("GetOverlappedResult", [ctypes.c_void_p, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(wintypes.DWORD),
                                     wintypes.BOOL], wintypes.BOOL),
            ("CancelIoEx", [ctypes.c_void_p, ctypes.POINTER(OVERLAPPED)], wintypes.BOOL),
            ("GetNamedPipeClientProcessId", [ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG)], wintypes.BOOL),
            ("OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], ctypes.c_void_p),
            ("GetCurrentProcess", [], ctypes.c_void_p),
            ("QueryFullProcessImageNameW", [ctypes.c_void_p, wintypes.DWORD, ctypes.c_wchar_p,
                                             ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
            ("GetFinalPathNameByHandleW", [ctypes.c_void_p, ctypes.c_wchar_p, wintypes.DWORD,
                                             wintypes.DWORD], wintypes.DWORD),
            ("CloseHandle", [ctypes.c_void_p], wintypes.BOOL),
            ("DisconnectNamedPipe", [ctypes.c_void_p], wintypes.BOOL),
            ("WaitForSingleObject", [ctypes.c_void_p, wintypes.DWORD], wintypes.DWORD),
        ):
            function = getattr(k, name)
            function.argtypes, function.restype = args, result
        a.GetTokenInformation.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
                                         wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
        a.GetTokenInformation.restype = wintypes.BOOL
        a.OpenProcessToken.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        a.OpenProcessToken.restype = wintypes.BOOL
        a.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        a.ConvertSidToStringSidW.restype = wintypes.BOOL
        a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [ctypes.c_wchar_p, wintypes.DWORD,
                                                                            ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
        a.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
        k.LocalFree.argtypes = [ctypes.c_void_p]

    def _canonical_image(self, path: str) -> str:
        if not os.path.isfile(path):
            raise ValueError("trusted executable does not exist")
        with open(path, "rb") as source:
            buffer = ctypes.create_unicode_buffer(32768)
            handle = msvcrt.get_osfhandle(source.fileno())
            length = self.kernel.GetFinalPathNameByHandleW(handle, buffer, len(buffer), 0)
            if not length or length >= len(buffer):
                raise ctypes.WinError(ctypes.get_last_error())
            return buffer.value.upper()

    def _process_sid(self, process: int) -> str:
        token = ctypes.c_void_p()
        if not self.advapi.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            needed = wintypes.DWORD()
            self.advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
            buffer = ctypes.create_string_buffer(needed.value)
            if not self.advapi.GetTokenInformation(token, 1, buffer, needed, ctypes.byref(needed)):
                raise ctypes.WinError(ctypes.get_last_error())
            sid = TOKEN_USER.from_buffer(buffer).Sid
            text = ctypes.c_void_p()
            if not self.advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                return ctypes.wstring_at(text)
            finally:
                self.kernel.LocalFree(text)
        finally:
            self.kernel.CloseHandle(token)

    def connect(self) -> None:
        event = self.kernel.CreateEventW(None, True, False, None)
        if not event:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            operation = OVERLAPPED(hEvent=event)
            if not self.kernel.ConnectNamedPipe(self.handle, ctypes.byref(operation)):
                error = ctypes.get_last_error()
                if error == ERROR_PIPE_CONNECTED:
                    return
                if error != ERROR_IO_PENDING:
                    raise ctypes.WinError(error)
                self._finish(operation, 0xFFFFFFFF)
        finally:
            self.kernel.CloseHandle(event)

    def verify_client(self) -> bool:
        pid = wintypes.ULONG()
        if not self.kernel.GetNamedPipeClientProcessId(self.handle, ctypes.byref(pid)) or not pid.value:
            return False
        process = self.kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not process:
            return False
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buffer))
            if not self.kernel.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
                return False
            path = self._canonical_image(buffer.value)
            return path == self.trusted_ui_image and self._process_sid(process) == self.user_sid
        except (OSError, ValueError):
            return False
        finally:
            self.kernel.CloseHandle(process)

    def _finish(self, operation: OVERLAPPED, timeout_ms: int) -> int:
        result = self.kernel.WaitForSingleObject(operation.hEvent, timeout_ms)
        if result != WAIT_OBJECT_0:
            self.kernel.CancelIoEx(self.handle, ctypes.byref(operation))
            transferred = wintypes.DWORD()
            completed = self.kernel.GetOverlappedResult(
                self.handle, ctypes.byref(operation), ctypes.byref(transferred), True)
            if completed:
                return transferred.value
            if result == WAIT_TIMEOUT:
                raise TimeoutError("pipe I/O timeout")
            raise ctypes.WinError(ctypes.get_last_error())
        transferred = wintypes.DWORD()
        if not self.kernel.GetOverlappedResult(self.handle, ctypes.byref(operation), ctypes.byref(transferred), False):
            raise ctypes.WinError(ctypes.get_last_error())
        return transferred.value

    def _io(self, data: bytes | int, *, write: bool, timeout_ms: int) -> bytes | int:
        event = self.kernel.CreateEventW(None, True, False, None)
        if not event:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            operation = OVERLAPPED(hEvent=event)
            buffer = ctypes.create_string_buffer(data if isinstance(data, bytes) else data)
            length = len(data) if isinstance(data, bytes) else data
            action = self.kernel.WriteFile if write else self.kernel.ReadFile
            immediate = wintypes.DWORD()
            if action(self.handle, buffer, length, ctypes.byref(immediate), ctypes.byref(operation)):
                count = immediate.value
            elif ctypes.get_last_error() == ERROR_IO_PENDING:
                count = self._finish(operation, timeout_ms)
            else:
                raise ctypes.WinError(ctypes.get_last_error())
            return count if write else buffer.raw[:count]
        finally:
            self.kernel.CloseHandle(event)

    def read_frame(self, idle_ms: int = 500) -> dict | None:
        try:
            first = self._io(4, write=False, timeout_ms=idle_ms)
        except TimeoutError:
            return None
        if not first:
            raise EOFError
        started = time.monotonic()
        prefix = bytearray(first)
        while len(prefix) < 4:
            remaining = int(1000 - (time.monotonic() - started) * 1000)
            if remaining <= 0:
                raise TimeoutError("frame timeout")
            chunk = self._io(4 - len(prefix), write=False, timeout_ms=remaining)
            if not chunk:
                raise EOFError
            prefix.extend(chunk)
        length = struct.unpack("<I", prefix)[0]
        if not 1 <= length <= MAX_FRAME:
            raise ValueError("invalid frame length")
        payload = bytearray()
        while len(payload) < length:
            remaining = max(1, int(1000 - (time.monotonic() - started) * 1000))
            if time.monotonic() - started >= 1:
                raise TimeoutError("frame timeout")
            chunk = self._io(length - len(payload), write=False, timeout_ms=remaining)
            if not chunk:
                raise EOFError
            payload.extend(chunk)
        return parse(bytes(payload))

    def send(self, value: dict) -> None:
        encoded = frame(value)
        offset = 0
        while offset < len(encoded):
            count = self._io(encoded[offset:], write=True, timeout_ms=1000)
            if not count:
                raise EOFError
            offset += count

    def close(self) -> None:
        self.kernel.CloseHandle(self.handle)


class ControlSession:
    """Own one native connection and its short-lived desktop command authorization."""

    def __init__(self, trusted_server_image: str) -> None:
        self._trusted_server_image = trusted_server_image
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._client: ControlClient | None = None
        self._status: ControlStatus | None = None
        self._status_revoked = False
        self._authorized_client = None
        self._deadline_ns = 0
        self._command_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        # Edited by: OpenAI-Codex_resume_ui
        self._thread_start_lock = threading.Lock()

    @property
    def status(self) -> ControlStatus | None:
        if self._stop.is_set():
            return None
        with self._lock:
            if self._stop.is_set():
                return None
            return self._status

    def start(self) -> None:
        if self._thread is not None:
            return
        thread = threading.Thread(target=self._run, name="ETS2AP-Control-Status", daemon=True)
        with self._thread_start_lock:
            if self._thread is not None:
                return
            self._thread = thread
        thread.start()

    def disengage(self, safety_flags: SafetyFlags | int = 0) -> None:
        # Neutral commands must not carry positive claims delayed by a lock or send.
        safety_flags = int(safety_flags) & int(SafetyFlags.MANUAL_INPUT_ACTIVE)
        with self._lock:
            self._authorized_client = None
            self._deadline_ns = 0
            client = self._client
        if client is None:
            return
        try:
            with self._command_lock:
                client.send_command(0.0, 0.0, 0.0, False, safety_flags=safety_flags)
        except ControlClientError:
            self._revoke_status(client)
            pass

    def _may_send(self, client) -> bool:
        with self._lock:
            now = time.perf_counter_ns()
            status = self._status
            return (self._client is client and self._authorized_client is client and
                    not self._stop.is_set() and not self._status_revoked and
                    0 < now <= self._deadline_ns and _native_ready(status, now))

    @property
    def authorized(self) -> bool:
        with self._lock:
            return self._authorized_client is not None and self._authorized_client is self._client

    @property
    def generation(self):
        with self._lock:
            return self._client

    def forward(self, tick, summary, frame, *, opt_in=False, expected_generation=None):
        with self._command_lock:
            with self._lock:
                now = time.perf_counter_ns()
                client = self._client
                status = self._status
                if (client is None or self._stop.is_set() or self._status_revoked or
                        not _native_ready(status, now) or
                        (opt_in and (expected_generation is not client or status.state != ControlState.DISENGAGED)) or
                        (not opt_in and (self._authorized_client is not client or now > self._deadline_ns)) or
                        not _candidate_ready(tick, summary, frame, now) or not tick.command.engage or
                        int(tick.safety_flags) != REQUIRED_ENGAGE_FLAGS):
                    return False
                self._deadline_ns = min(frame.timestamp_ns + MAX_FRAME_AGE_NS,
                                        summary.snapshot_timestamp_ns + int(MAX_TELEMETRY_AGE_S * 1e9),
                                        now + int(CONTROL_NEUTRAL_HEARTBEAT_INTERVAL_S * 1e9) * 2)
                self._authorized_client = client
            command = tick.command
            try:
                client.send_command(command.steering, command.throttle, command.brake,
                                    True, safety_flags=tick.safety_flags)
            except (ControlClientError, OSError, ValueError):
                self._revoke_status(client)
                return False
            return True

    # Edited by: OpenAI-Codex
    def _revoke_status(self, client: ControlClient) -> None:
        with self._lock:
            if self._client is client:
                self._authorized_client = None
                self._status_revoked = True
                self._status = None

    def close(self) -> None:
        self._stop.set()
        try:
            self.disengage()
        finally:
            self._close_worker_and_client()

    # Edited by: OpenAI-Codex
    def _close_worker_and_client(self) -> None:
        with self._thread_start_lock:
            thread = self._thread
        if thread is not None and thread is not threading.current_thread() and thread.is_alive():
            thread.join(timeout=1.0)
        with self._lock:
            client = self._client
            self._client = None
            self._status = None
        if client is not None:
            client.close()

    def _new_client(self):
        client = ControlClient(self._trusted_server_image,
                               authorize_engage=lambda: self._may_send(client))
        return client

    def _run(self) -> None:
        while not self._stop.is_set():
            client: ControlClient | None = None
            heartbeat_stop: threading.Event | None = None
            heartbeat_thread: threading.Thread | None = None
            try:
                client = self._new_client()
                client.connect(timeout_ms=250)
                with self._lock:
                    if self._stop.is_set():
                        break
                    self._client = client
                    self._authorized_client = None
                    self._status_revoked = False
                    self._status = None
                heartbeat_stop = threading.Event()
                heartbeat_thread = threading.Thread(
                    target=self._send_neutral_heartbeats,
                    args=(client, heartbeat_stop),
                    name="ETS2AP-Control-Neutral-Heartbeat",
                    daemon=True,
                )
                heartbeat_thread.start()
                while not self._stop.is_set():
                    status = client.read_status()
                    with self._lock:
                        if not self._stop.is_set() and self._client is client:
                            if self._status_revoked:
                                break
                            self._status = status
                            if self._authorized_client is client and not _native_ready(status, time.perf_counter_ns()):
                                self._authorized_client = None
            except (ControlClientError, OSError, ValueError):
                pass
            finally:
                with self._lock:
                    if self._client is client:
                        self._authorized_client = None
                        self._client = None
                        self._status = None
                if heartbeat_stop is not None:
                    heartbeat_stop.set()
                if heartbeat_thread is not None:
                    heartbeat_thread.join(timeout=1.0)
                with self._lock:
                    if self._client is client:
                        self._client = None
                        self._status = None
                if client is not None:
                    client.close()
            self._stop.wait(0.5)

    def _send_neutral_heartbeats(self, client: ControlClient,
                                 stop: threading.Event) -> None:
        while not self._stop.is_set() and not stop.wait(CONTROL_NEUTRAL_HEARTBEAT_INTERVAL_S):
            try:
                # Keep the 100 ms native watchdog alive independently of status updates.
                with self._command_lock:
                    if self._may_send(client):
                        continue
                    with self._lock:
                        if self._authorized_client is client:
                            self._authorized_client = None
                    client.send_command(0.0, 0.0, 0.0, False)
            except (ControlClientError, OSError, ValueError):
                self._revoke_status(client)
                return


# Edited by: OpenAI-Codex_Source_Code
def _native_ready(status, now_ns):
    return (status is not None and status.last_accepted_sequence > 0 and status.reason == ControlReason.NONE and
            status.state in (ControlState.ENGAGED, ControlState.DISENGAGED) and
            bool(status.capabilities & ControlCapabilities.SAFETY_FLAGS_V11) and
            0 < status.timestamp_ns <= now_ns <= status.timestamp_ns + MAX_STATUS_AGE_NS)


def _candidate_ready(tick, summary, frame, now_ns):
    gates = REQUIRED_ENGAGE_FLAGS & ~int(SafetyFlags.UI_AUTHORIZED)
    return (_frame_time_is_fresh(frame, now_ns) and frame.frame_valid and
            frame.game_focused and frame.input_monitor_healthy and not frame.manual_input_active and
            _telemetry_time_is_fresh(summary, now_ns) and summary.paused is False and
            summary.moving_backward is not True and
            summary.speed_mps is not None and math.isfinite(summary.speed_mps) and summary.speed_mps >= 0 and
            summary.speed_limit_mps is not None and math.isfinite(summary.speed_limit_mps) and summary.speed_limit_mps > 0 and
            tick.front_clear is True and tick.game_traffic_caution is not True and tick.signal_caution is None and
            MIN_LANE_CONFIDENCE <= tick.lane_confidence <= 1 and
            int(tick.safety_flags) & ~int(SafetyFlags.UI_AUTHORIZED) == gates)


def _frame_time_is_fresh(frame: PerceptionFrame | None, now_ns: int) -> bool:
    if frame is None or type(frame.timestamp_ns) is not int or type(now_ns) is not int:
        return False
    return (0 < frame.timestamp_ns <= now_ns <= (1 << 64) - 1 and
            now_ns - frame.timestamp_ns <= MAX_FRAME_AGE_NS)


def _telemetry_time_is_fresh(summary: TelemetrySummary | None, now_ns: int) -> bool:
    if summary is None or type(now_ns) is not int:
        return False
    sample_ns = summary.snapshot_timestamp_ns
    recorded_age = summary.telemetry_age_s
    try:
        valid_age = (type(recorded_age) in (int, float) and
                     math.isfinite(recorded_age) and recorded_age >= 0)
    except OverflowError:
        valid_age = False
    valid_clock = (type(sample_ns) is int and 0 < sample_ns <= now_ns <= (1 << 64) - 1)
    return bool(valid_age and valid_clock and
                max(recorded_age, (now_ns - sample_ns) / 1_000_000_000) <= MAX_TELEMETRY_AGE_S)


def _revalidate_driver_tick(tick: DriverTick, summary: TelemetrySummary | None,
                            frame: PerceptionFrame | None, now_ns: int) -> DriverTick:
    manual = bool(frame and frame.manual_input_active)
    if not _frame_time_is_fresh(frame, now_ns):
        flags = SafetyFlags.MANUAL_INPUT_ACTIVE if manual else SafetyFlags(0)
        reason = "MANUAL_OVERRIDE" if manual else "PERCEPTION_UNAVAILABLE"
        return DriverTick(DriverCommand(reason=reason), flags, 0.0, None)
    if not frame.frame_valid:
        flags = tick.safety_flags & ~(SafetyFlags.PERCEPTION_READY | SafetyFlags.FRONT_CLEAR)
        reason = "MANUAL_OVERRIDE" if manual else "PERCEPTION_UNAVAILABLE"
        return DriverTick(DriverCommand(reason=reason), flags, 0.0, None)
    if not _telemetry_time_is_fresh(summary, now_ns):
        reason = "MANUAL_OVERRIDE" if manual else "TELEMETRY_STALE"
        image_red = frame.game_focused and tick.signal_caution in ("image", "both")
        return DriverTick(DriverCommand(reason=reason), tick.safety_flags,
                          tick.lane_confidence, tick.front_clear,
                          signal_caution="image" if image_red else None)
    return tick


def _control_response_payload(summary: TelemetrySummary, age_checked_ns: int, now_ns: int) -> dict | None:
    response = summary.control_response
    if not isinstance(response, ControlResponse) or type(response.observed_ns) is not int:
        return None
    stamp = response.observed_ns
    snapshot = summary.snapshot_timestamp_ns
    limit_ns = int(MAX_TELEMETRY_AGE_S * 1_000_000_000)
    if not 0 < stamp <= snapshot <= now_ns or now_ns - stamp > limit_ns:
        return None
    # Include time spent waiting after the service checked the reported snapshot age.
    other_age_ns = (snapshot - stamp) + (now_ns - age_checked_ns)
    if summary.telemetry_age_s > (limit_ns - other_age_ns) / 1_000_000_000:
        return None
    if (input_ratio(response.steering, -1.0) is None or input_ratio(response.throttle, 0.0) is None or
            input_ratio(response.brake, 0.0) is None):
        return None
    return {"observed_ns": str(stamp), "steering": response.steering,
            "throttle": response.throttle, "brake": response.brake}


def perception_payload(frame: PerceptionFrame | None, now_ns: int,
                       lane_confidence: float | None = None,
                       front_clear: bool | None = None) -> dict:
    if not _frame_time_is_fresh(frame, now_ns):
        timestamp_ns = frame.timestamp_ns if frame is not None else None
        valid_age = (type(timestamp_ns) is int and type(now_ns) is int and
                     0 < timestamp_ns <= now_ns <= (1 << 64) - 1)
        return {
            "frame_valid": False,
            "frame_age_s": (now_ns - timestamp_ns) / 1_000_000_000 if valid_age else None,
            "game_focused": False,
            "input_monitor_healthy": False,
            "manual_input_active": bool(frame and frame.manual_input_active),
            "lane_confidence": None,
            "front_clear": None,
        }
    if not frame.frame_valid:
        front_clear = None
    age_ns = None if frame is None or frame.timestamp_ns > now_ns else now_ns - frame.timestamp_ns
    age_s = age_ns / 1_000_000_000 if age_ns is not None else None
    fresh = age_ns is not None and age_ns <= MAX_FRAME_AGE_NS
    valid = bool(frame and frame.frame_valid and fresh)
    if not valid:
        lane_confidence = None
    return {
        "frame_valid": valid,
        "observation_timestamp_ns": str(frame.timestamp_ns),
        "frame_age_s": age_s,
        "game_focused": bool(frame and frame.game_focused),
        "input_monitor_healthy": bool(frame and frame.input_monitor_healthy),
        "manual_input_active": bool(frame and frame.manual_input_active),
        "lane_confidence": lane_confidence,
        "front_clear": front_clear,
    }


def control_payload(status: ControlStatus | None, *, configured: bool, now_ns: int) -> dict:
    if not configured:
        return {"connection": "not_configured", "state": None, "reason": None}
    if status is not None and (type(status.timestamp_ns) is not int or type(now_ns) is not int or
            not 0 < status.timestamp_ns <= now_ns <= (1 << 64) - 1):
        return {"connection": "disconnected", "state": None, "reason": None}
    if (status is None or not isinstance(status.state, ControlState) or
            not isinstance(status.reason, ControlReason) or
            status.timestamp_ns > now_ns or now_ns - status.timestamp_ns > MAX_STATUS_AGE_NS):
        return {"connection": "disconnected", "state": None, "reason": None}
    return {
        "connection": "connected",
        "state": status.state.name.lower(),
        "reason": status.reason.name.lower(),
    }


class _StatusPerception(dict):
    def __init__(self, initial: dict, frame: PerceptionFrame | None,
                 lane_confidence: float | None, front_clear: bool | None,
                 game_traffic_caution: bool = False, signal_caution: SignalCaution | None = None) -> None:
        super().__init__(initial)
        self.frame = frame
        self.lane_confidence = lane_confidence
        self.signal_caution = signal_caution
        self.front_clear = front_clear
        if front_clear is True and (game_traffic_caution is True or signal_caution is not None):
            self.front_clear = None
        self.game_traffic_caution = game_traffic_caution is True


class _StatusControl(dict):
    def __init__(self, initial: dict, status: ControlStatus | None, configured: bool) -> None:
        super().__init__(initial)
        self.status = status
        self.configured = configured


def status_payload(summary: TelemetrySummary | None, revision: int,
                   perception: dict | None = None,
                   control: dict | None = None, *,
                   version: str = VERSION, now_ns: int | None = None) -> dict:
    driving_state = None
    road = perception if isinstance(perception, _StatusPerception) else None
    live_status = isinstance(control, _StatusControl) and hasattr(control, "session")
    if live_status:
        control.status = control.session.status if control.session is not None else None
        # The status property can wait for a lock; sample the clock afterward.
        now_ns = time.perf_counter_ns()
        if (version == "1.3" and control.session is not None and
                getattr(control, "tick", None) is not None and
                control.generation is control.session.generation and
                _native_ready(control.status, now_ns) and
                _candidate_ready(control.tick, summary, perception.frame, now_ns)):
            authorized = control.session.authorized is True
            if control.status.state == ControlState.DISENGAGED and not authorized:
                driving_state = "ready"
            elif control.status.state == ControlState.ENGAGED and authorized:
                driving_state = "engaged"
    if isinstance(perception, _StatusPerception) or isinstance(control, _StatusControl):
        if now_ns is None:
            now_ns = time.perf_counter_ns()
        if isinstance(perception, _StatusPerception):
            perception = perception_payload(perception.frame, now_ns,
                                            perception.lane_confidence, perception.front_clear)
        if isinstance(control, _StatusControl):
            control = control_payload(control.status, configured=control.configured, now_ns=now_ns)
    # Edited by: OpenAI-Codex_service_app
    if summary is not None:
        if now_ns is None:
            now_ns = time.perf_counter_ns()
        sample_ns = summary.snapshot_timestamp_ns
        recorded_age = summary.telemetry_age_s
        try:
            valid_age = (type(recorded_age) in (int, float) and
                         math.isfinite(recorded_age) and recorded_age >= 0)
        except OverflowError:
            valid_age = False
        valid_clock = (type(sample_ns) is int and type(now_ns) is int and
                       0 < sample_ns <= now_ns <= (1 << 64) - 1)
        age = (max(recorded_age, (now_ns - sample_ns) / 1_000_000_000)
               if valid_age and valid_clock else None)
        summary = replace(summary, telemetry_age_s=age)
    if summary is None or summary.speed_mps is None or summary.paused is None:
        error = "TELEMETRY_UNAVAILABLE"
    elif summary.telemetry_age_s is None or summary.telemetry_age_s > 0.25:
        error = "TELEMETRY_STALE"
    else:
        error = "CONTROL_UNAVAILABLE"
    payload = {"state": "fault", "error_code": error, "state_revision": revision,
            "telemetry": {"speed_mps": summary.speed_mps if summary else None,
                          "speed_limit_mps": summary.speed_limit_mps if summary else None,
                          "navigation_distance_m": summary.navigation_distance_m if summary else None,
                          "telemetry_age_s": summary.telemetry_age_s if summary else None}}
    if driving_state is not None and error == "CONTROL_UNAVAILABLE":
        payload.update(state=driving_state, error_code=None)
    if perception is not None and version in ("1.1", "1.2", "1.3"):
        payload["perception"] = perception
    if control is not None and version in ("1.2", "1.3"):
        payload["control"] = control
    if version == "1.3":
        navigation_time = summary.navigation_time_s if summary else None
        sample_ns = summary.snapshot_timestamp_ns if summary else None
        current_ns = time.perf_counter_ns() if now_ns is None else now_ns
        snapshot_clock_valid = (
            summary is not None and summary.telemetry_age_s is not None and
            type(sample_ns) is int and type(current_ns) is int and
            0 < sample_ns <= current_ns <= (1 << 64) - 1
        )
        payload["telemetry"]["telemetry_snapshot_timestamp_ns"] = (
            str(sample_ns) if snapshot_clock_valid else None
        )
        try:
            valid_time = (isinstance(navigation_time, (int, float)) and
                          not isinstance(navigation_time, bool) and
                          math.isfinite(navigation_time) and navigation_time >= 0)
        except OverflowError:
            valid_time = False
        valid_sample = (isinstance(sample_ns, int) and not isinstance(sample_ns, bool) and
                        isinstance(current_ns, int) and not isinstance(current_ns, bool) and
                        0 < sample_ns <= current_ns <= (1 << 64) - 1 and
                        current_ns - sample_ns <= MAX_NAVIGATION_AGE_NS)
        fresh = valid_time and valid_sample
        payload["telemetry"]["navigation_time_s"] = navigation_time if fresh else None
        payload["telemetry"]["navigation_time_sample_timestamp_ns"] = str(sample_ns) if fresh else None
        if road is not None and (road.game_traffic_caution or road.signal_caution is not None):
            observed_ns = time.perf_counter_ns() if live_status else current_ns
            if (type(current_ns) is int and type(observed_ns) is int and observed_ns >= current_ns and
                    _frame_time_is_fresh(road.frame, observed_ns) and road.frame.frame_valid and road.frame.game_focused):
                paired = (_telemetry_time_is_fresh(summary, observed_ns) and summary.paused is False and
                          summary.moving_backward is False and summary.world_placement is not None and
                          placement_pairing_deadline(road.frame.timestamp_ns, sample_ns,
                                                     summary.placement_observed_ns) is not None)
                if road.game_traffic_caution and paired:
                    payload["perception"]["game_traffic_caution"] = True
                signal = red_signal_sources(road.signal_caution in ("image", "both"),
                                            paired and road.signal_caution in ("game", "both"))
                if signal is not None:
                    payload["perception"]["signal_caution"] = signal
        if (snapshot_clock_valid and summary.paused is False and
                type(summary.speed_mps) in (int, float) and 0 <= summary.speed_mps < math.inf):
            axes = {"steering": input_ratio(summary.steering_input, -1.0),
                    "throttle": input_ratio(summary.throttle_input, 0.0),
                    "brake": input_ratio(summary.brake_input, 0.0)}
            if any(value is not None for value in axes.values()):
                # Live session property reads can block after the first clock sample.
                observed_ns = time.perf_counter_ns() if live_status else current_ns
                if (type(observed_ns) is int and observed_ns >= current_ns and
                        _telemetry_time_is_fresh(summary, observed_ns)):
                    payload["telemetry"]["control_inputs"] = axes
                    if all(value is not None for value in axes.values()):
                        response = _control_response_payload(summary, current_ns, observed_ns)
                        if response is not None:
                            payload["telemetry"]["control_response"] = response
    return payload

def serve(trusted_ui_image: str, trusted_control_server_image: str | None = None) -> None:
    pipe = WinPipe(trusted_ui_image)
    # Edited by: OpenAI-Codex
    control_session = None
    try:
        reader = TelemetryReader()
        perception_reader = PerceptionReader()
        signal_reader = GameSignalReader()
        driver_runtime = DriverAssistRuntime(front_detector_validated=False, traffic_reader=GameTrafficReader(),
                                            signal_reader=signal_reader)
        control_session = (ControlSession(trusted_control_server_image)
                           if trusted_control_server_image else None)
        if control_session is not None:
            control_session.start()
        while True:
            pipe.connect()
            negotiated = False
            try:
                if not pipe.verify_client():
                    continue
                hello = pipe.read_frame(1000)
                if (hello is None or hello["type"] != "hello" or
                        hello["version"].split(".")[0] != "1" or
                        not hello["id"].startswith("u-")):
                    continue
                versions = hello["payload"].get("supported_versions")
                if (not isinstance(versions, list) or not versions or
                        any(not isinstance(version, str) for version in versions) or
                        not any(version in SUPPORTED_VERSIONS for version in versions)):
                    pipe.send(message("error", hello["id"], {"code": "UNSUPPORTED_VERSION"}))
                    continue
                selected_version = next(version for version in SUPPORTED_VERSIONS
                                        if version in versions)
                negotiated = True
                pipe.send(message("hello_ack", hello["id"],
                                  {"selected_version": selected_version},
                                  version=selected_version))
                counter = 0
                pipe.send(message("config", "p-1", {"config": {"target_speed_mps": DEFAULT_TARGET_SPEED_MPS}},
                                  version=selected_version))
                last_state = None
                revision = 0
                latest_frame = None
                last_status_event_ns = None
                seen_requests = {hello["id"]}
                advertised_generation = None
                advertised_revision = None
                advertised_ns = None
                opted_in = False
                while True:
                    summary = reader.read()
                    fresh_frame = perception_reader.read()
                    if fresh_frame is not None:
                        latest_frame = fresh_frame
                    now_ns = time.perf_counter_ns()
                    driver_tick = driver_runtime.evaluate(summary, latest_frame, now_ns)
                    native_status = control_session.status if control_session is not None else None
                    driver_tick = _revalidate_driver_tick(
                        driver_tick, summary, latest_frame, time.perf_counter_ns())
                    if opted_in:
                        if not control_session.forward(driver_tick, summary, latest_frame):
                            opted_in = False
                            driver_runtime.authorize(False)
                            control_session.disengage(driver_tick.safety_flags)
                    elif native_status is not None and native_status.state is ControlState.ENGAGED:
                        control_session.disengage(driver_tick.safety_flags)
                    driver_tick = _revalidate_driver_tick(
                        driver_tick, summary, latest_frame, time.perf_counter_ns())
                    perception = (perception_payload(
                        latest_frame, now_ns, driver_tick.lane_confidence, driver_tick.front_clear)
                        if selected_version in ("1.1", "1.2", "1.3") else None)
                    control = control_payload(
                        native_status,
                        configured=control_session is not None,
                        now_ns=now_ns,
                    ) if selected_version in ("1.2", "1.3") else None
                    if perception is not None:
                        perception = _StatusPerception(perception, latest_frame, driver_tick.lane_confidence,
                                                       driver_tick.front_clear, driver_tick.game_traffic_caution,
                                                       driver_tick.signal_caution)
                    if control is not None:
                        control = _StatusControl(control, native_status, control_session is not None)
                        control.session = control_session
                        control.generation = control_session.generation if control_session is not None else None
                        control.tick = driver_tick
                    candidate_now_ns = time.perf_counter_ns()
                    candidate = status_payload(summary, revision, perception, control,
                                               version=selected_version, now_ns=candidate_now_ns)
                    # Status construction can wait on the native-status lock.
                    candidate_now_ns = time.perf_counter_ns()
                    state_key = (candidate["state"], candidate["error_code"],
                                 control.generation if candidate["state"] == "ready" else None)
                    if last_state is not None and state_key != last_state:
                        revision += 1
                    candidate["state_revision"] = revision
                    last_state = state_key
                    if (selected_version != "1.3" or last_status_event_ns is None or
                            candidate_now_ns < last_status_event_ns or
                            candidate_now_ns - last_status_event_ns >= UI_V13_STATUS_INTERVAL_NS):
                        counter += 1
                        pipe.send(message("status", f"p-{counter + 1}", candidate,
                                          version=selected_version))
                        last_status_event_ns = time.perf_counter_ns()
                        advertised_generation = state_key[2]
                        advertised_revision, advertised_ns = revision, candidate_now_ns
                    request = pipe.read_frame(50 if selected_version == "1.3" else 250)
                    if request is None:
                        continue
                    if not request["id"].startswith("u-") or request["id"] in seen_requests:
                        raise ValueError("invalid request envelope")
                    seen_requests.add(request["id"])
                    if request["version"].split(".")[0] != "1":
                        pipe.send(message("error", request["id"], {"code": "UNSUPPORTED_VERSION"}, version=selected_version))
                        raise ValueError("unsupported version")
                    kind = request["type"]
                    if kind == "get_status" and request["payload"] == {}:
                        response = status_payload(summary, revision, perception, control,
                                                  version=selected_version, now_ns=time.perf_counter_ns())
                        response_state = (response["state"], response["error_code"],
                                          control.generation if response["state"] == "ready" else None)
                        advertised_generation = response_state[2]
                        if last_state is not None and response_state != last_state:
                            revision += 1
                        response["state_revision"] = revision
                        advertised_revision, advertised_ns = revision, candidate_now_ns
                        last_state = response_state
                        pipe.send(message("status", request["id"], response,
                                          version=selected_version))
                    elif kind == "disengage" and request["payload"] == {}:
                        opted_in = False
                        driver_runtime.authorize(False)
                        if control_session is not None:
                            control_session.disengage()
                        response = status_payload(summary, revision, perception, control,
                                                  version=selected_version, now_ns=time.perf_counter_ns())
                        response_state = (response["state"], response["error_code"],
                                          control.generation if response["state"] == "ready" else None)
                        advertised_generation = response_state[2]
                        if last_state is not None and response_state != last_state:
                            revision += 1
                        response["state_revision"] = revision
                        advertised_revision, advertised_ns = revision, candidate_now_ns
                        last_state = response_state
                        pipe.send(message("status", request["id"], response,
                                          version=selected_version))
                    elif kind == "engage":
                        requested_revision = request["payload"].get("state_revision")
                        valid_request = (set(request["payload"]) == {"state_revision"} and
                                         type(requested_revision) is int and requested_revision >= 0)
                        accepted = False
                        request_ns = time.perf_counter_ns()
                        stale = (valid_request and selected_version == request["version"] == "1.3" and
                                 (requested_revision != revision or requested_revision != advertised_revision or
                                  advertised_ns is None or not 0 <= request_ns - advertised_ns <= 500_000_000 or
                                  (advertised_generation is not None and
                                   (advertised_generation is not control_session.generation or
                                    not _frame_time_is_fresh(latest_frame, request_ns) or
                                    not _telemetry_time_is_fresh(summary, request_ns)))))
                        if (valid_request and selected_version == request["version"] == "1.3" and
                                not stale and candidate["state"] == "ready" and
                                advertised_generation is not None and control_session is not None):
                            # The request can arrive after a light changes or the capture source disappears.
                            summary = reader.read()
                            latest_frame = perception_reader.read(confirm=latest_frame)
                            driver_runtime.authorize(True)
                            tick = driver_runtime.evaluate(summary, latest_frame, time.perf_counter_ns())
                            accepted = control_session.forward(tick, summary, latest_frame, opt_in=True,
                                                               expected_generation=advertised_generation)
                            if accepted:
                                perception = _StatusPerception({}, latest_frame, tick.lane_confidence, tick.front_clear,
                                                               tick.game_traffic_caution, tick.signal_caution)
                                control.tick = tick
                        opted_in = accepted
                        if accepted:
                            advertised_generation = None
                            response = status_payload(summary, revision, perception, control,
                                                      version=selected_version, now_ns=time.perf_counter_ns())
                            response_state = (response["state"], response["error_code"],
                                              control.generation if response["state"] == "ready" else None)
                            if response_state != last_state:
                                revision += 1
                            last_state = response_state
                            response["state_revision"] = revision
                            advertised_generation = response_state[2]
                            advertised_revision, advertised_ns = revision, request_ns
                            pipe.send(message("status", request["id"], response, version=selected_version))
                        else:
                            driver_runtime.authorize(False)
                            if control_session is not None:
                                control_session.disengage()
                            code = "STALE_STATUS" if stale else ("CONTROL_UNAVAILABLE" if valid_request else "MALFORMED_MESSAGE")
                            pipe.send(message("error", request["id"], {"code": code}, version=selected_version))
                    else:
                        pipe.send(message("error", request["id"], {"code": "MALFORMED_MESSAGE"}, version=selected_version))
            except (EOFError, OSError, ValueError, TimeoutError):
                pass
            finally:
                # Edited by: OpenAI-Codex_driver_authorization
                try:
                    if negotiated:
                        driver_runtime.authorize(False)
                        signal_reader.reset()
                        if control_session is not None:
                            control_session.disengage()
                finally:
                    pipe.kernel.DisconnectNamedPipe(pipe.handle)
    finally:
        try:
            if control_session is not None:
                control_session.close()
        finally:
            pipe.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="ETS2AP UI status service")
    parser.add_argument("--trusted-ui-image", required=True, help="canonical path of the trusted UI executable")
    parser.add_argument("--trusted-control-server-image",
                        help="canonical path of the selected ETS2 executable")
    args = parser.parse_args()
    serve(args.trusted_ui_image, args.trusted_control_server_image)


if __name__ == "__main__":
    main()
