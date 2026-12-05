"""Save one fresh, focused ETS2 perception frame for offline evaluation.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
Edited by: OpenAI-Codex_road_reference
Edited by: OpenAI-Codex
"""

import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ets2ap.driver_control import MAX_TELEMETRY_AGE_S
from ets2ap.game_signals import GameSignalReader
from ets2ap.game_traffic import GameTrafficReader
from ets2ap.perception import PerceptionReader
from ets2ap.perception_protocol import (
    HEIGHT, MAX_FRAME_AGE_NS, MAX_FRAME_TELEMETRY_SKEW_NS, PIXEL_BYTES, SIGNAL_DETAIL_BYTES, WIDTH, PerceptionFrame,
    placement_pairing_deadline,
)
from ets2ap.telemetry import TelemetryReader, TelemetrySummary


MAX_SCENE_SKEW_NS = MAX_FRAME_TELEMETRY_SKEW_NS
_WARNING_RETRY_S = 0.025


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
    observed = telemetry.placement_observed_ns
    if observed is not None and placement_pairing_deadline(frame_ns, snapshot_ns, observed) is None:
        return None
    return {
        "format": "ets2ap-scene-v1",
        "clock": "same-boot QPC nanoseconds",
        "same_game_process_verified": False,
        "frame": {"width": WIDTH, "height": HEIGHT, "pixel_format": "RGB24", "sequence": frame.sequence,
                  "perception_timestamp_ns": str(frame_ns), "reported_game_focused": True},
        "telemetry": {"snapshot_timestamp_ns": str(snapshot_ns), "placement_observed_ns": str(observed) if observed is not None else None,
                      "paused": False,
                      "world_placement": asdict(telemetry.world_placement)},
    }


def _save_scene(target: Path, rgb: bytes, metadata: dict, *, signal_detail: bytes | None = None) -> None:
    # Publish the closed archive on the same filesystem without replacing another capture.
    with TemporaryDirectory(dir=target.parent, prefix=".ets2ap-scene-") as staging:
        archive = Path(staging) / "scene.zip"
        with ZipFile(archive, "x") as output:
            output.writestr("frame.rgb", rgb)
            output.writestr("metadata.json", json.dumps(metadata, allow_nan=False, indent=2))
            if signal_detail is not None:
                output.writestr("signal-detail.rgb", signal_detail)
        if os.name == "nt":
            archive.rename(target)  # Windows rename rejects an existing destination.
        else:
            os.link(archive, target)


def _read_warning(read, pose, earliest, latest, expires, stop, results) -> None:
    for attempt in range(2):
        if stop.is_set() or time.monotonic_ns() > expires:
            return
        started = time.perf_counter_ns()
        if not earliest <= started <= latest:
            return
        try:
            warning = read(pose)
        except OSError:
            warning = None
        finished = time.perf_counter_ns()
        if not started <= finished <= latest or stop.is_set() or time.monotonic_ns() > expires:
            return
        results.append((True if warning is True else None, str(finished)))
        retry_ns = int(_WARNING_RETRY_S * 1e9)
        if warning is True or attempt or finished + retry_ns > latest or time.monotonic_ns() + retry_ns > expires:
            return
        time.sleep(_WARNING_RETRY_S)


def _game_observations(sources, frame_ns: int, telemetry: TelemetrySummary, now_ns: int, deadline: float,
                       outstanding: dict[str, Thread]) -> dict:
    observations = {key: {field: None, "local_read_finished_ns": None, "provider_timestamp_ns": None,
                          "same_game_process_verified": False} for key, field, _ in sources}
    latest = placement_pairing_deadline(frame_ns, telemetry.snapshot_timestamp_ns, telemetry.placement_observed_ns)
    if telemetry.moving_backward is not False or latest is None:
        return observations
    earliest = max(frame_ns, telemetry.snapshot_timestamp_ns)
    budget = min((latest - now_ns) / 1e9, deadline - time.monotonic())
    if budget <= 0:
        return observations
    # A delayed mapping cannot hold up another mapping or a valid RGB/pose pair.
    # Only fully returned reads can publish into this scene. Cap outstanding reads
    # at one per source across frame retries, including a provider still blocked.
    expires = time.monotonic_ns() + int(budget * 1e9)
    stop = Event()
    jobs = []
    try:
        for key, field, read in sources:
            if key in outstanding and outstanding[key].is_alive():
                continue
            results = []
            worker = Thread(target=_read_warning, daemon=True,
                            args=(read, telemetry.world_placement, earliest, latest, expires, stop, results),
                            name=f"ETS2AP-Scene-{key}")
            try:
                worker.start()
            except RuntimeError:
                continue
            outstanding[key] = worker
            jobs.append((key, field, worker, results))
        for key, field, worker, results in jobs:
            worker.join(max(0, expires - time.monotonic_ns()) / 1e9)
            if not worker.is_alive() and results:
                observations[key][field], observations[key]["local_read_finished_ns"] = results[-1]
    finally:
        stop.set()
    return observations


def capture(reader, target, timeout_s=10, *, telemetry_reader=None, traffic_reader=None, signal_reader=None,
            with_signal_detail=False):
    sources = []
    if traffic_reader is not None:
        sources.append(("traffic", "possible_vehicle_ahead", traffic_reader.possible_vehicle_ahead))
    if signal_reader is not None:
        sources.append(("signals", "possible_red_ahead", signal_reader.possible_red_ahead))
    if (sources or with_signal_detail) and telemetry_reader is None:
        raise ValueError("optional scene observations require scene capture")
    deadline = time.monotonic() + timeout_s
    outstanding = {}
    while time.monotonic() < deadline:
        frame = reader.read()
        if frame is not None and frame.frame_valid and frame.game_focused:
            if telemetry_reader is None:
                with target.open("xb") as output:
                    output.write(frame.rgb)
                return frame.sequence
            telemetry = telemetry_reader.read()
            now_ns = time.perf_counter_ns()
            metadata = _scene_metadata(frame, telemetry, now_ns)
            if metadata is not None and sources:
                records = _game_observations(sources, frame.timestamp_ns, telemetry, now_ns, deadline, outstanding)
                checked = time.perf_counter_ns()
                metadata = _scene_metadata(frame, telemetry, checked)
                if metadata is not None:
                    metadata["telemetry"]["moving_backward"] = telemetry.moving_backward
                    for key, field, _ in sources:
                        record = records[key]
                        finished = record["local_read_finished_ns"]
                        if finished is not None and int(finished) > checked:
                            record[field] = None
                            record["local_read_finished_ns"] = None
                        metadata[key] = record
            if metadata is not None:
                if time.monotonic() >= deadline:
                    break
                detail = frame.signal_detail if with_signal_detail else None
                _save_scene(target, frame.rgb, metadata, signal_detail=(
                    detail if type(detail) is bytes and len(detail) == SIGNAL_DETAIL_BYTES else None))
                return frame.sequence
        time.sleep(0.05)
    if telemetry_reader is not None:
        raise TimeoutError("no fresh, focused frame paired with nearby unpaused world placement")
    raise TimeoutError("no fresh, valid, focused game frame received")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.partition("Edited by:")[0].strip())
    parser.add_argument("output", type=Path)
    parser.add_argument("--scene", action="store_true",
                        help="save a new ZIP with RGB and time-adjacent world placement for offline comparison")
    parser.add_argument("--with-traffic", action="store_true",
                        help="include an optional forward-traffic warning in a scene ZIP")
    parser.add_argument("--with-signals", action="store_true",
                        help="include an optional game red-light warning in a scene ZIP")
    parser.add_argument("--with-signal-detail", action="store_true",
                        help="include the same frame's 768x320 RGB24 signal crop when available")
    args = parser.parse_args(argv)
    if (args.with_traffic or args.with_signals or args.with_signal_detail) and not args.scene:
        parser.error("scene options require --scene")
    try:
        sequence = capture(PerceptionReader(), args.output,
                           telemetry_reader=TelemetryReader() if args.scene else None,
                           traffic_reader=GameTrafficReader() if args.with_traffic else None,
                           signal_reader=GameSignalReader() if args.with_signals else None,
                           with_signal_detail=args.with_signal_detail)
    except OSError as error:
        parser.exit(1, f"{error}\n")
    print(f"Saved perception frame {sequence} to {args.output}")


if __name__ == "__main__":
    main()
