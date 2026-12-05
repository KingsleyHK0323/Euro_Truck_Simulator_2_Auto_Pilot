"""Inspect a scene's image and optional game traffic and red-light warnings.

To also compare road direction, supply reference scene ZIPs in capture order from a
separate manual pass of the same lane and map build. Scene v1 does not identify
the map, boot or game process, or record camera calibration.
Use --map-stream to inspect recorded ETS2LA static road geometry beside the image.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_road_reference
Edited by: OpenAI-Codex_capture_resolution
Edited by: OpenAI-Codex
"""

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys
from zipfile import BadZipFile, ZIP_STORED, ZipFile

_TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(_TOOLS.parent), str(_TOOLS)]
from ets2ap.lane_perception import detect_front_clear, detect_lane
from ets2ap.perception_protocol import HEIGHT, MAX_FRAME_TELEMETRY_SKEW_NS, PIXEL_BYTES, SIGNAL_DETAIL_BYTES, WIDTH
from ets2ap.perception_protocol import placement_pairing_deadline
from ets2ap.signal_perception import detect_detail_red, detect_red_signal
from ets2ap.telemetry import WorldPlacement
from scene_map_road import map_road


# Limits for comparing offline samples, in metres and radians.
MAX_CROSS_TRACK_M = 1.5
MAX_ELEVATION_ERROR_M = 1.5
MAX_HEADING_ERROR = math.radians(30)
MAX_ARCHIVE_BYTES = 64 * 1024 + SIGNAL_DETAIL_BYTES
MAX_REFERENCE_SCENES = 128


@dataclass(frozen=True)
class Scene:
    rgb: bytes
    sequence: int
    frame_ns: int
    snapshot_ns: int
    pose: WorldPlacement
    traffic_warning: bool | None = None
    signal_warning: bool | None = None
    signal_detail: bytes | None = None
    signal_read_finished_ns: int | None = None
    placement_observed_ns: int | None = None


def _timestamp(value: str) -> int:
    if not isinstance(value, str) or not 1 <= len(value) <= 20 or not value.isascii() or not value.isdecimal():
        raise ValueError("invalid scene timestamp")
    number = int(value)
    if not 0 < number < 1 << 64:
        raise ValueError("invalid scene timestamp")
    return number


def _game_observation(record, field: str, moving_backward, earliest: int,
                      deadline: int | None) -> tuple[bool | None, int | None]:
    # Only the local read time is available. A matching clock window cannot identify the producer.
    fields = {field, "local_read_finished_ns", "provider_timestamp_ns", "same_game_process_verified"}
    if (moving_backward is not False or deadline is None or not isinstance(record, dict) or record.keys() != fields or
            (record[field] is not True and record[field] is not None) or
            record["same_game_process_verified"] is not False or record["provider_timestamp_ns"] is not None):
        return None, None
    try:
        finished = _timestamp(record["local_read_finished_ns"])
    except ValueError:
        return None, None
    if earliest <= finished <= deadline:
        return record[field], finished
    return None, None


def _image_member(archive, name, keep):
    with archive.open(name) as source:
        if keep:
            return source.read()
        # ZipExtFile verifies the CRC at EOF. Reference passes only retain poses.
        while source.read(32 * 1024):
            pass
    return None


def read_scene(path: Path, *, reference=False) -> Scene:
    """Read bounded, stored members produced by sample_game_frame.py --scene."""
    with path.open("rb") as stream:
        if stream.seek(0, 2) > MAX_ARCHIVE_BYTES:
            raise ValueError("scene archive exceeds size limit")
        with ZipFile(stream) as archive:
            entries = archive.infolist()
            names = sorted(item.filename for item in entries)
            base = ["frame.rgb", "metadata.json"]
            if (names not in (base, base + ["signal-detail.rgb"])
                    or any(item.compress_type != ZIP_STORED or item.flag_bits & 1 or
                           item.compress_size != item.file_size for item in entries)
                    or archive.getinfo("frame.rgb").file_size != PIXEL_BYTES
                    or not 0 < archive.getinfo("metadata.json").file_size <= 8192):
                raise ValueError("invalid scene archive members")
            detail = None
            if "signal-detail.rgb" in names:
                if archive.getinfo("signal-detail.rgb").file_size != SIGNAL_DETAIL_BYTES:
                    raise ValueError("invalid signal-detail.rgb size")
                detail = _image_member(archive, "signal-detail.rgb", not reference)
            rgb = _image_member(archive, "frame.rgb", not reference)
            data = json.loads(archive.read("metadata.json"))
    frame, telemetry = data["frame"], data["telemetry"]
    if (data["format"] != "ets2ap-scene-v1" or data["clock"] != "same-boot QPC nanoseconds" or
            data["same_game_process_verified"] is not False or
            frame["reported_game_focused"] is not True or telemetry["paused"] is not False or
            (frame["width"], frame["height"], frame["pixel_format"]) != (WIDTH, HEIGHT, "RGB24") or
            type(frame["sequence"]) is not int or not 0 < frame["sequence"] < (1 << 64) - 1):
        raise ValueError("unsupported scene metadata")
    frame_ns = _timestamp(frame["perception_timestamp_ns"])
    snapshot_ns = _timestamp(telemetry["snapshot_timestamp_ns"])
    if abs(frame_ns - snapshot_ns) > MAX_FRAME_TELEMETRY_SKEW_NS:
        raise ValueError("frame and telemetry times do not match the scene capture window")
    raw_observed = telemetry["placement_observed_ns"]
    observed = _timestamp(raw_observed) if raw_observed is not None else None
    deadline = placement_pairing_deadline(frame_ns, snapshot_ns, observed)
    if observed is not None and deadline is None:
        raise ValueError("placement observation is outside the scene capture window")
    pose = WorldPlacement(**telemetry["world_placement"])
    if (not all(type(v) in (int, float) and math.isfinite(v) for v in vars(pose).values()) or
            not 0 <= pose.heading_rad < math.tau or not -math.pi / 2 <= pose.pitch_rad <= math.pi / 2 or
            not -math.pi <= pose.roll_rad <= math.pi):
        raise ValueError("invalid world placement")
    backward = telemetry.get("moving_backward")
    earliest = max(frame_ns, snapshot_ns)
    traffic, _ = _game_observation(data.get("traffic"), "possible_vehicle_ahead", backward, earliest, deadline)
    signal, finished = _game_observation(data.get("signals"), "possible_red_ahead", backward, earliest, deadline)
    return Scene(rgb or b"", frame["sequence"], frame_ns, snapshot_ns, pose, traffic, signal, detail, finished, observed)


def _unknown(reason: str) -> dict:
    return {"status": "unknown", "reason": reason}


def reference_direction(scene: Scene, references: list[Scene]) -> dict:
    if not references:
        return _unknown("no_reference")
    if not 2 <= len(references) <= MAX_REFERENCE_SCENES:
        raise ValueError(f"supply 2 to {MAX_REFERENCE_SCENES} reference scenes")
    query = scene.pose
    candidates = []
    for index, (first, second) in enumerate(zip(references, references[1:]), start=1):
        a, b = first.pose, second.pose
        dx, dy, dz = b.world_x_m - a.world_x_m, b.world_y_m - a.world_y_m, b.world_z_m - a.world_z_m
        length = math.hypot(dx, dz)
        deltas = (second.frame_ns - first.frame_ns, second.snapshot_ns - first.snapshot_ns)
        if (second.sequence <= first.sequence or min(deltas) <= 0 or max(deltas) > 5_000_000_000 or
                not 0.5 <= length <= 25 or length > 50 * min(deltas) / 1e9 or
                abs(dy) > 0.5 + 0.25 * length):
            return _unknown("discontinuous_reference")
        # SCS +X east, +Z south. The unit right vector of (ux, uz) is (-uz, ux).
        ux, uz = dx / length, dz / length
        east, south = query.world_x_m - a.world_x_m, query.world_z_m - a.world_z_m
        along = east * ux + south * uz
        if not math.isfinite(along):
            continue
        nearest = max(0.0, min(along, length))
        distance = math.hypot(east - ux * nearest, south - uz * nearest)
        elevation_error = query.world_y_m - (a.world_y_m + dy * nearest / length)
        if distance <= MAX_CROSS_TRACK_M and abs(elevation_error) <= MAX_ELEVATION_ERROR_M:
            heading = math.fmod(math.atan2(-ux, -uz) + math.tau, math.tau)
            candidates.append((index, along, length, -east * uz + south * ux, heading))

    if (references[0].frame_ns <= scene.frame_ns <= references[-1].frame_ns or
            references[0].snapshot_ns <= scene.snapshot_ns <= references[-1].snapshot_ns):
        return _unknown("overlapping_capture_times")
    if len(candidates) != 1:
        return _unknown("ambiguous_reference" if candidates else "outside_reference")
    index, along, length, cross_track, heading = candidates[0]
    if not 0 < along < length:
        return _unknown("reference_endpoint")
    # Reject branches before filtering heading, including perpendicular crossings.
    samples = (query, references[index - 1].pose, references[index].pose)
    if any(abs(math.remainder(heading - p.heading_rad, math.tau)) > MAX_HEADING_ERROR for p in samples):
        return _unknown("incompatible_headings")
    return {
        "status": "projected",
        "reference_samples": [index, index + 1],
        "truck_right_of_track_m": cross_track,
        "track_heading_ccw_from_north_rad": heading,
        "track_heading_left_of_truck_rad": math.remainder(heading - query.heading_rad, math.tau),
    }


def _evidence(image: bool, game: bool | None) -> str:
    if image:
        return "both_sources" if game is True else "image_only"
    return "game_warning_only" if game is True else "unknown"


def compare(scene: Scene, references: list[Scene]) -> dict:
    lane = detect_lane(scene.rgb, width=WIDTH, height=HEIGHT)
    visual_clear = detect_front_clear(scene.rgb, width=WIDTH, height=HEIGHT, lane_confidence=lane.confidence,
                                      lane_center_x=lane.center_x, lane=lane)
    base_red = detect_red_signal(scene.rgb, width=WIDTH, height=HEIGHT)
    detail_red = detect_detail_red(scene.signal_detail) if scene.signal_detail is not None else None
    image_red = True if base_red is True or detail_red is True else None
    track = reference_direction(scene, references)
    observations = []
    if lane.heading_rad is not None:
        observations.append("image_lane")
    if track["status"] == "projected":
        observations.append("reference_track")
    return {
        "available_directions": observations,
        "image_lane": {"far_center_right_of_near_rad": lane.heading_rad,
                       "center_offset_lane_half_widths": lane.offset, "confidence": lane.confidence},
        "obstacles": {"evidence": _evidence(visual_clear is False, scene.traffic_warning),
                      "image_obstacle": True if visual_clear is False else None,
                      "unverified_game_vehicle_ahead": scene.traffic_warning},
        "signals": {"evidence": _evidence(image_red is True, scene.signal_warning),
                    "image_possible_red": True if image_red is True else None,
                    "base_image_possible_red": base_red, "detail_image_possible_red": detail_red,
                    "detail_image_available": scene.signal_detail is not None,
                    "unverified_game_red_ahead": scene.signal_warning,
                    "same_signal_and_lane_verified": False},
        "reference_track": track,
        "comparison_basis": "Uncalibrated image direction and local world-track tangent in separate frames.",
        "reference_context": "Operator-selected independent pass on the same map, lane and direction." if references else None,
        "same_game_process_verified": False,
        "placement_observed_ns": str(scene.placement_observed_ns) if scene.placement_observed_ns is not None else None,
    }


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.partition("Edited by:")[0].strip())
    parser.add_argument("target", type=Path, help="scene ZIP to inspect")
    parser.add_argument("reference", nargs="*", type=Path, help="ordered scene ZIPs from a separate manual pass")
    parser.add_argument("--map-stream", type=Path, help="recorded VisualizationSockets static messages (UTF-8 JSONL)")
    args = parser.parse_intermixed_args(argv)
    if len(args.reference) == 1 or len(args.reference) > MAX_REFERENCE_SCENES:
        parser.error(f"omit the reference scenes or supply 2 to {MAX_REFERENCE_SCENES}")
    try:
        scene = read_scene(args.target)
        report = compare(scene, [read_scene(path, reference=True) for path in args.reference])
    except (OSError, ValueError, KeyError, TypeError, BadZipFile, OverflowError, RecursionError) as error:
        parser.exit(2, f"Invalid scene input: {error}\n")
    if args.map_stream is not None:
        road = map_road(scene.pose, args.map_stream)
        report["map_road"] = road
        if road["status"] == "projected":
            report["available_directions"].append("map_road")
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
