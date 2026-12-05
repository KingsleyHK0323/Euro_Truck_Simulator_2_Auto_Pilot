"""Join telemetry and perception inputs into one fail-closed driver tick.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_perception
Edited by: OpenAI-Codex_Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_traffic_reader
Edited by: OpenAI-Codex_game_signal
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
import time
import threading
from typing import Literal

from .driver_control import (DriverCommand, DriverInputs, MAX_TELEMETRY_AGE_S,
                             MIN_LANE_CONFIDENCE, compute_driver_command)
from .lane_perception import detect_front_clear, detect_lane
from .perception_protocol import FrameFlags, PerceptionFrame, SIGNAL_DETAIL_BYTES
from .perception_protocol import MAX_FRAME_AGE_NS, placement_pairing_deadline
from .game_traffic import GameTrafficReader
from .game_signals import GameSignalReader
from .signal_perception import detect_detail_red, detect_red_signal
from .telemetry import TelemetrySummary
from .control_protocol import SafetyFlags


SignalCaution = Literal["image", "game", "both"]


def red_signal_sources(image: bool, game: bool) -> SignalCaution | None:
    if image and game:
        return "both"
    if game:
        return "game"
    return "image" if image else None


@dataclass(frozen=True)
class DriverTick:
    command: DriverCommand
    safety_flags: SafetyFlags
    lane_confidence: float
    front_clear: bool | None
    game_traffic_caution: bool = False
    signal_caution: SignalCaution | None = None


class DriverAssistRuntime:
    """Combine road observations. Positive visual clearance requires validation."""

    def __init__(self, *, front_detector_validated: bool = False,
                 traffic_reader: GameTrafficReader | None = None,
                 signal_reader: GameSignalReader | None = None) -> None:
        self._ui_authorized = False
        self._front_detector_validated = front_detector_validated
        self._traffic_reader = traffic_reader
        self._signal_reader = signal_reader
        self._last_road_veto_ns = 0
        self._last_traffic_caution_ns = 0
        self._clock_ns = lambda: time.perf_counter_ns()
        self._clock_lock = threading.Lock()
        self._clock_highwater = 0
        self._clock_faulted = False

    def authorize(self, authorized: bool) -> None:
        if type(authorized) is not bool:
            raise ValueError("authorization must be bool")
        self._ui_authorized = authorized

    @staticmethod
    def _untrusted_tick(frame: PerceptionFrame | None, reason: str, *, image_red: bool = False) -> DriverTick:
        manual = bool(frame and frame.manual_input_active)
        flags = SafetyFlags.MANUAL_INPUT_ACTIVE if manual else SafetyFlags(0)
        return DriverTick(DriverCommand(reason="MANUAL_OVERRIDE" if manual else reason), flags, 0.0, None,
                          signal_caution="image" if image_red and reason == "TELEMETRY_STALE" else None)

    def _clock_at_or_after(self, minimum_ns: int) -> int | None:
        with self._clock_lock:
            if self._clock_faulted:
                return None
        try:
            sample_ns = self._clock_ns()
        except Exception:
            with self._clock_lock:
                self._clock_faulted = True
            return None
        if type(sample_ns) is not int or not minimum_ns <= sample_ns <= (1 << 64) - 1:
            with self._clock_lock:
                self._clock_faulted = True
            return None
        with self._clock_lock:
            if self._clock_faulted:
                return None
            if sample_ns < self._clock_highwater:
                self._clock_faulted = True
                return None
            self._clock_highwater = sample_ns
        return sample_ns

    @staticmethod
    def _timing_failure(telemetry: TelemetrySummary | None, frame: PerceptionFrame | None,
                        caller_ns: int, observed_ns: int) -> str | None:
        if (frame is None or type(frame.timestamp_ns) is not int or
                not 0 < frame.timestamp_ns <= caller_ns <= observed_ns or
                observed_ns - frame.timestamp_ns > MAX_FRAME_AGE_NS):
            return "PERCEPTION_UNAVAILABLE"
        if telemetry is None:
            return "TELEMETRY_STALE"
        sample_ns = telemetry.snapshot_timestamp_ns
        age = telemetry.telemetry_age_s
        try:
            age_valid = (type(age) in (int, float) and math.isfinite(age) and
                         0 <= age <= MAX_TELEMETRY_AGE_S)
        except OverflowError:
            age_valid = False
        if (type(sample_ns) is not int or not 0 < sample_ns <= caller_ns or
                observed_ns - sample_ns > int(MAX_TELEMETRY_AGE_S * 1_000_000_000) or
                not age_valid):
            return "TELEMETRY_STALE"
        return None

    def evaluate(self, telemetry: TelemetrySummary | None,
                 frame: PerceptionFrame | None, now_ns: int) -> DriverTick:
        if type(now_ns) is not int or now_ns < 1:
            raise ValueError("now_ns must be a positive integer")

        caller_now_ns = now_ns
        entry_now_ns = self._clock_at_or_after(caller_now_ns)
        if entry_now_ns is None:
            return self._untrusted_tick(frame, "PERCEPTION_UNAVAILABLE")
        timing_failure = self._timing_failure(telemetry, frame, caller_now_ns, entry_now_ns)
        pairing_deadline_ns = None
        if (timing_failure is None and frame.frame_valid and frame.game_focused and
                telemetry.paused is False and telemetry.moving_backward is False and
                telemetry.world_placement is not None):
            pairing_deadline_ns = placement_pairing_deadline(
                frame.timestamp_ns, telemetry.snapshot_timestamp_ns, telemetry.placement_observed_ns)
        signal_read_ns = None
        traffic_read_ns = None
        if pairing_deadline_ns is not None:
            # Pair each game warning with the original observations at read completion.
            # Camera inference can use up the remaining pairing window.
            placement = telemetry.world_placement
            if self._signal_reader is not None:
                red_warning = self._signal_reader.possible_red_ahead(placement)
                finished = self._clock_at_or_after(entry_now_ns)
                if finished is None:
                    return self._untrusted_tick(frame, "PERCEPTION_UNAVAILABLE")
                if finished > pairing_deadline_ns:
                    self._signal_reader.reset()
                if red_warning is True:
                    signal_read_ns = finished
            if self._traffic_reader is not None:
                vehicle_warning = self._traffic_reader.possible_vehicle_ahead(placement)
                finished = self._clock_at_or_after(entry_now_ns)
                if finished is None:
                    return self._untrusted_tick(frame, "PERCEPTION_UNAVAILABLE")
                if finished > pairing_deadline_ns:
                    self._traffic_reader.reset()
                if vehicle_warning is True:
                    traffic_read_ns = finished
        else:
            if self._signal_reader is not None:
                self._signal_reader.reset()
            if self._traffic_reader is not None:
                self._traffic_reader.reset()
            with self._clock_lock:
                self._last_traffic_caution_ns = 0
        image_red = False
        if timing_failure != "PERCEPTION_UNAVAILABLE" and frame.frame_valid and frame.game_focused:
            image_red = detect_red_signal(frame.rgb, width=160, height=90) is True
            detail = frame.signal_detail
            if not image_red and isinstance(detail, bytes) and len(detail) == SIGNAL_DETAIL_BYTES:
                image_red = detect_detail_red(detail) is True
        if timing_failure is not None:
            neutral = self._untrusted_tick(frame, timing_failure)
            if image_red:
                finished_ns = self._clock_at_or_after(entry_now_ns)
                if finished_ns is not None and finished_ns - frame.timestamp_ns <= MAX_FRAME_AGE_NS:
                    with self._clock_lock:
                        self._last_road_veto_ns = max(self._last_road_veto_ns, finished_ns)
                    return replace(neutral, signal_caution="image")
            return neutral
        now_ns = entry_now_ns

        # Frame metadata cannot support positive safety claims once its timestamp
        # is missing, invalid, in the future, or older than the protocol limit.
        # Preserve a previously observed manual-input assertion conservatively.
        if frame is not None and (
                type(frame.timestamp_ns) is not int or
                not 0 < frame.timestamp_ns <= now_ns or
                now_ns - frame.timestamp_ns > MAX_FRAME_AGE_NS):
            flags = SafetyFlags.UI_AUTHORIZED if self._ui_authorized else SafetyFlags(0)
            manual_input_active = frame.manual_input_active
            if manual_input_active:
                flags |= SafetyFlags.MANUAL_INPUT_ACTIVE
            reason = "MANUAL_OVERRIDE" if manual_input_active else "PERCEPTION_UNAVAILABLE"
            return DriverTick(DriverCommand(reason=reason), flags, 0.0, None)

        lane_offset = None
        lane_heading = None
        lane_confidence = 0.0
        capture_age = None
        front_clear: bool | None = None
        if frame is not None:
            capture_age = ((now_ns - frame.timestamp_ns) / 1_000_000_000
                           if frame.timestamp_ns <= now_ns else None)
            if frame.frame_valid and capture_age is not None and capture_age <= 0.15:
                lane = detect_lane(frame.rgb, width=160, height=90)
                lane_offset = lane.offset
                lane_heading = lane.heading_rad
                lane_confidence = lane.confidence
                visual_clear = detect_front_clear(
                    frame.rgb, width=160, height=90,
                    lane_confidence=lane.confidence, lane_center_x=lane.center_x, lane=lane,
                )
                if visual_clear is False or self._front_detector_validated:
                    front_clear = visual_clear

        post_now_ns = self._clock_at_or_after(entry_now_ns)
        if post_now_ns is None:
            return self._untrusted_tick(frame, "PERCEPTION_UNAVAILABLE")
        # A warning vetoes reuse of either input. Only evidence from this evaluation
        # identifies the source of a possible red light in the current scene.
        oldest_input_ns = min(frame.timestamp_ns, telemetry.snapshot_timestamp_ns)
        with self._clock_lock:
            if traffic_read_ns is not None or signal_read_ns is not None or image_red:
                self._last_road_veto_ns = max(self._last_road_veto_ns, post_now_ns)
            if (pairing_deadline_ns is not None and traffic_read_ns is not None and
                    traffic_read_ns <= pairing_deadline_ns):
                self._last_traffic_caution_ns = max(self._last_traffic_caution_ns, traffic_read_ns)
            veto = oldest_input_ns <= self._last_road_veto_ns
            # Retain only a reading overlapping the original frame or publication.
            game_traffic_caution = (pairing_deadline_ns is not None and
                                    oldest_input_ns <= self._last_traffic_caution_ns <= pairing_deadline_ns)
        game_red = (signal_read_ns is not None and pairing_deadline_ns is not None and
                    signal_read_ns <= pairing_deadline_ns)
        signal_caution = red_signal_sources(image_red, game_red)
        timing_failure = self._timing_failure(telemetry, frame, caller_now_ns, post_now_ns)
        if timing_failure is not None:
            return self._untrusted_tick(frame, timing_failure, image_red=image_red)
        if (veto or telemetry.moving_backward is True) and front_clear is True:
            front_clear = None
        capture_age = (post_now_ns - frame.timestamp_ns) / 1_000_000_000
        telemetry = replace(telemetry, telemetry_age_s=max(
            telemetry.telemetry_age_s,
            (post_now_ns - telemetry.snapshot_timestamp_ns) / 1_000_000_000))

        flags = SafetyFlags(0)
        if self._ui_authorized:
            flags |= SafetyFlags.UI_AUTHORIZED
        if frame is not None and frame.input_monitor_healthy:
            flags |= SafetyFlags.INPUT_MONITOR_HEALTHY
        if frame is not None and frame.game_focused:
            flags |= SafetyFlags.GAME_FOCUSED
        if frame is not None and frame.manual_input_active:
            flags |= SafetyFlags.MANUAL_INPUT_ACTIVE
        if lane_confidence >= MIN_LANE_CONFIDENCE and lane_offset is not None and lane_heading is not None:
            flags |= SafetyFlags.PERCEPTION_READY
        if front_clear is True:
            flags |= SafetyFlags.FRONT_CLEAR

        inputs = DriverInputs(
            speed_mps=telemetry.speed_mps if telemetry else None,
            speed_limit_mps=telemetry.speed_limit_mps if telemetry else None,
            telemetry_age_s=telemetry.telemetry_age_s if telemetry else None,
            paused=telemetry.paused if telemetry else None,
            capture_age_s=capture_age,
            game_focused=bool(frame and frame.game_focused),
            input_monitor_healthy=bool(frame and frame.input_monitor_healthy),
            manual_input_active=bool(frame and frame.manual_input_active),
            ui_authorized=self._ui_authorized,
            lane_confidence=lane_confidence,
            lane_offset=lane_offset,
            lane_heading_rad=lane_heading,
            front_clear=front_clear,
        )
        command = compute_driver_command(inputs)
        result_now_ns = self._clock_at_or_after(post_now_ns)
        if result_now_ns is None:
            return self._untrusted_tick(frame, "PERCEPTION_UNAVAILABLE")
        timing_failure = self._timing_failure(telemetry, frame, caller_now_ns, result_now_ns)
        if timing_failure is not None:
            return self._untrusted_tick(frame, timing_failure, image_red=image_red)

        return DriverTick(command, flags, lane_confidence, front_clear, game_traffic_caution, signal_caution)
