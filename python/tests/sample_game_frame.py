"""Save one fresh, focused ETS2 perception frame for offline evaluation.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
"""

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ets2ap.driver_control import MAX_TELEMETRY_AGE_S
from ets2ap.game_traffic import GameTrafficReader
from ets2ap.perception import PerceptionReader
from ets2ap.perception_protocol import (
    HEIGHT, MAX_FRAME_AGE_NS, MAX_FRAME_TELEMETRY_SKEW_NS, PIXEL_BYTES, WIDTH, PerceptionFrame,
)
from ets2ap.telemetry import TelemetryReader, TelemetrySummary


MAX_SCENE_SKEW_NS = MAX_FRAME_TELEMETRY_SKEW_NS
_TRAFFIC_RETRY_S = 0.025


def _scene_metadata(frame: PerceptionFrame, telemetry: TelemetrySummary | None, now_ns: int) -> dict | None:
    if (not frame.frame_valid or not frame.game_focused or len(frame.rgb) != PIXEL_BYTES or
            telemetry is None or telemetry.paused is not False or telemetry.world_placement is None):
        return None
    frame_ns, snapshot_ns = frame.timestamp_ns, telemetry.snapshot_timestamp_ns
    if (not 0 < frame_ns <= now_ns or now_ns - frame_ns > MAX_FRAME_AGE_NS or
            snapshot_ns is None or not 0 < snapshot_ns <= now_ns or
            now_ns - snapshot_ns > int(MAX_TELEMETRY_AGE_S * 1_000_000_000) or
            telemetry.telemetry_age_s is None or not 0 <= telemetry.telemetry_age_s <= MAX_TELEMETRY_AGE_S or
            abs(frame_ns - snapshot_ns) > MAX_SCENE_SKEW_NS):
        return None
    return {
        "format": "ets2ap-scene-v1",
        "clock": "same-boot QPC nanoseconds",
        "same_game_process_verified": False,
        "frame": {"width": WIDTH, "height": HEIGHT, "pixel_format": "RGB24", "sequence": frame.sequence,
                  "perception_timestamp_ns": str(frame_ns), "reported_game_focused": True},
        "telemetry": {"snapshot_timestamp_ns": str(snapshot_ns), "placement_observed_ns": None, "paused": False,
                      "world_placement": asdict(telemetry.world_placement)},
    }


def _save_scene(target: Path, rgb: bytes, metadata: dict) -> None:
    # Publish the closed archive on the same filesystem without replacing another capture.
    with TemporaryDirectory(dir=target.parent, prefix=".ets2ap-scene-") as staging:
        archive = Path(staging) / "scene.zip"
        with ZipFile(archive, "x") as output:
            output.writestr("frame.rgb", rgb)
            output.writestr("metadata.json", json.dumps(metadata, allow_nan=False, indent=2))
        if os.name == "nt":
            archive.rename(target)  # Windows rename rejects an existing destination.
        else:
            os.link(archive, target)


def _traffic_observation(reader: GameTrafficReader, frame_ns: int, telemetry: TelemetrySummary,
                         deadline: float) -> tuple[bool | None, int | None]:
    if telemetry.moving_backward is not False:
        return None, None
    # A local read can only be paired while both original timestamps remain close.
    latest = min(frame_ns, telemetry.snapshot_timestamp_ns) + MAX_SCENE_SKEW_NS
    earliest = max(frame_ns, telemetry.snapshot_timestamp_ns)
    finished = None
    for attempt in range(2):
        started = time.perf_counter_ns()
        if not earliest <= started <= latest or time.monotonic() >= deadline:
            break
        warning = reader.possible_vehicle_ahead(telemetry.world_placement)
        finished = time.perf_counter_ns()
        if not started <= finished <= latest:
            break
        if warning is True:
            return True, finished
        if (attempt == 0 and time.monotonic() + _TRAFFIC_RETRY_S < deadline and
                finished + int(_TRAFFIC_RETRY_S * 1e9) <= latest):
            time.sleep(_TRAFFIC_RETRY_S)
        else:
            break
    return None, finished


def capture(reader, target, timeout_s=10, *, telemetry_reader=None, traffic_reader=None):
    if traffic_reader is not None and telemetry_reader is None:
        raise ValueError("traffic observations require scene capture")
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        frame = reader.read()
        if frame is not None and frame.frame_valid and frame.game_focused:
            if telemetry_reader is None:
                with target.open("xb") as output:
                    output.write(frame.rgb)
                return frame.sequence
            telemetry = telemetry_reader.read()
            metadata = _scene_metadata(frame, telemetry, time.perf_counter_ns())
            if metadata is not None and traffic_reader is not None:
                warning, finished = _traffic_observation(traffic_reader, frame.timestamp_ns, telemetry, deadline)
                checked = time.perf_counter_ns()
                metadata = _scene_metadata(frame, telemetry, checked)
                if metadata is not None:
                    metadata["telemetry"]["moving_backward"] = telemetry.moving_backward
                    metadata["traffic"] = {
                        "possible_vehicle_ahead": warning if finished is not None and finished <= checked else None,
                        "local_read_finished_ns": str(finished) if finished is not None else None,
                        "provider_timestamp_ns": None,
                        "same_game_process_verified": False,
                    }
            if metadata is not None:
                if time.monotonic() >= deadline:
                    break
                _save_scene(target, frame.rgb, metadata)
                return frame.sequence
        time.sleep(0.05)
    if telemetry_reader is not None:
        raise TimeoutError("no fresh, focused frame paired with nearby unpaused world placement")
    raise TimeoutError("no fresh, valid, focused game frame received")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scene", action="store_true",
                        help="save a new ZIP with RGB and time-adjacent world placement for offline comparison")
    parser.add_argument("--with-traffic", action="store_true",
                        help="include an optional forward-traffic warning in a scene ZIP")
    args = parser.parse_args()
    if args.with_traffic and not args.scene:
        parser.error("--with-traffic requires --scene")
    try:
        sequence = capture(PerceptionReader(), args.output,
                           telemetry_reader=TelemetryReader() if args.scene else None,
                           traffic_reader=GameTrafficReader() if args.with_traffic else None)
    except OSError as error:
        parser.exit(1, f"{error}\n")
    print(f"Saved perception frame {sequence} to {args.output}")
