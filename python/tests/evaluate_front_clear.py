"""Compare the shipped perception functions with independently labelled ETS2 RGB frames.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_traffic_reader
Edited by: OpenAI-Codex_road_reference
Edited by: OpenAI-Codex_capture_resolution
"""

import argparse
from collections.abc import Iterator
import csv
import hashlib
import json
from pathlib import Path
import sys
from zipfile import BadZipFile

_TOOLS = Path(__file__).resolve().parent
sys.path[:0] = [str(_TOOLS.parent), str(_TOOLS)]
from compare_scene_road import Scene, read_scene
from ets2ap.lane_perception import detect_front_clear, detect_lane
from ets2ap.perception_protocol import HEIGHT, PIXEL_BYTES, SIGNAL_DETAIL_BYTES, WIDTH
from ets2ap.signal_perception import detect_detail_red, detect_red_signal


def _raw_rgb(path: Path, size: int, line: int) -> bytes:
    with path.open("rb") as stream:
        pixels = stream.read(size + 1)
    if len(pixels) != size:
        raise ValueError(f"expected {size} RGB24 bytes at line {line}: {path.name}")
    return pixels


def _frames(
    manifest: Path, labels: tuple[str, str], *, allow_scenes=False
) -> Iterator[tuple[str, str, bytes, bytes | None, Scene | None]]:
    seen_paths: dict[Path, int] = {}
    first_observations: dict[bytes, tuple[int, str]] = {}
    scene_ids = {}
    observed_labels: set[str] = set()
    root = manifest.resolve().parent
    with manifest.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        with_detail = allow_scenes and rows.fieldnames == ["frame", "detail", "expected"]
        if rows.fieldnames != ["frame", "expected"] and not with_detail:
            options = " or frame,detail,expected" if allow_scenes else ""
            raise ValueError("expected CSV columns frame,expected" + options)
        for row in rows:
            label = row["expected"]
            if None in row or not row["frame"] or label not in labels:
                raise ValueError(f"invalid record at line {rows.line_num}, expected a frame and one of {labels}")
            path = (root / row["frame"]).resolve()
            if not path.is_relative_to(root):
                raise ValueError(f"external frame at line {rows.line_num}")
            if path in seen_paths:
                raise ValueError(f"duplicate frame path at lines {seen_paths[path]} and {rows.line_num}")
            seen_paths[path] = rows.line_num
            detail = None
            scene = None
            try:
                detail_name = row.get("detail")
                if detail_name:
                    detail_path = (root / detail_name).resolve()
                    if not detail_path.is_relative_to(root):
                        raise ValueError(f"external detail at line {rows.line_num}")
                    expected_detail = path.with_name(path.stem + ".detail.rgb")
                    if path.suffix.lower() != ".rgb" or detail_path != expected_detail:
                        raise ValueError(f"expected {expected_detail.name} beside its raw .rgb frame")
                    if detail_path in seen_paths:
                        raise ValueError(f"duplicate frame path at lines {seen_paths[detail_path]} and {rows.line_num}")
                    seen_paths[detail_path] = rows.line_num
                    detail = _raw_rgb(detail_path, SIGNAL_DETAIL_BYTES, rows.line_num)
                if allow_scenes and path.suffix.lower() == ".zip":
                    scene = read_scene(path)
                    key = (scene.sequence, scene.frame_ns)
                    if key in scene_ids:
                        first_line, first_label = scene_ids[key]
                        issue = "conflicting labels for the same scene" if first_label != label else "duplicate scene"
                        raise ValueError(f"{issue} at lines {first_line} and {rows.line_num}")
                    scene_ids[key] = (rows.line_num, label)
                    rgb, detail = scene.rgb, scene.signal_detail
                else:
                    if with_detail and path.suffix.lower() != ".rgb":
                        raise ValueError("expected a raw .rgb frame or a scene .zip")
                    rgb = _raw_rgb(path, PIXEL_BYTES, rows.line_num)
            except OSError as error:
                filename = Path(error.filename).name if error.filename else row["frame"]
                raise OSError(error.errno, f"unreadable frame at line {rows.line_num}", filename) from error
            except (BadZipFile, ValueError, KeyError, TypeError, RecursionError, OverflowError) as error:
                raise ValueError(f"invalid frame at line {rows.line_num}: {row['frame']}: {error}") from error
            for pixels in (rgb, detail):
                if pixels is None:
                    continue
                fingerprint = hashlib.sha256(pixels).digest()
                if fingerprint in first_observations:
                    first_line, first_label = first_observations[fingerprint]
                    issue = "conflicting labels for identical pixels" if first_label != label else "duplicate frame content"
                    raise ValueError(f"{issue} at lines {first_line} and {rows.line_num}")
                first_observations[fingerprint] = (rows.line_num, label)
            observed_labels.add(label)
            yield row["frame"], label, rgb, detail, scene
    if observed_labels != set(labels):
        raise ValueError(f"include both {labels[0]} and {labels[1]} scenes")


def evaluate(manifest: Path) -> dict:
    labels = ("clear", "blocked")
    counts = {label: dict(clear=0, blocked=0, unknown=0) for label in labels}
    false_clear = []
    frame_count = 0
    for name, label, rgb, _, _ in _frames(manifest, labels):
        lane = detect_lane(rgb, width=WIDTH, height=HEIGHT)
        result = detect_front_clear(rgb, width=WIDTH, height=HEIGHT, lane_confidence=lane.confidence,
                                    lane_center_x=lane.center_x, lane=lane)
        prediction = "unknown" if result is None else "clear" if result else "blocked"
        counts[label][prediction] += 1
        frame_count += 1
        if label == "blocked" and result is True:
            false_clear.append(name)
    missing = [label for label, predictions in counts.items() if predictions[label] == 0]
    return {"frames": frame_count, "counts": counts, "false_clear_frames": false_clear,
            "labels_without_correct_prediction": missing}


def _signal_counts(labels):
    return {"frames": 0, "counts": {label: {"warn": 0, "unknown": 0} for label in labels},
            "missed_red_frames": [], "false_warning_frames": []}


def _score(result, name, label, warned):
    result["frames"] += 1
    result["counts"][label]["warn" if warned else "unknown"] += 1
    if label == "red_visible" and not warned:
        result["missed_red_frames"].append(name)
    elif label == "no_visible_red" and warned:
        result["false_warning_frames"].append(name)


def evaluate_red_signals(manifest: Path, *, compare_game_signals: bool = False) -> dict:
    """Score the same independently labelled observation for each available view."""
    labels = ("red_visible", "no_visible_red")
    combined = _signal_counts(labels)
    sources = {key: {**_signal_counts(labels), "missing_frames": []} for key in ("base", "detail")}
    by_label = {label: dict(paired_frames=0, image_only=0, game_only=0, both=0, neither=0) for label in labels}
    unpaired = []
    game_only = []
    for name, label, rgb, detail, scene in _frames(manifest, labels, allow_scenes=True):
        base_warn = detect_red_signal(rgb, width=WIDTH, height=HEIGHT) is True
        detail_warn = False
        _score(sources["base"], name, label, base_warn)
        if detail is None:
            sources["detail"]["missing_frames"].append(name)
        else:
            detail_warn = detect_detail_red(detail) is True
            _score(sources["detail"], name, label, detail_warn)
        image_warn = base_warn or detail_warn
        _score(combined, name, label, image_warn)
        if compare_game_signals:
            if scene is None or scene.signal_read_finished_ns is None:
                unpaired.append(name)
                continue
            if scene.signal_warning is True:
                bucket = "both" if image_warn else "game_only"
            else:
                bucket = "image_only" if image_warn else "neither"
            by_label[label][bucket] += 1
            by_label[label]["paired_frames"] += 1
            if bucket == "game_only":
                game_only.append(name)
    report = {**combined, "image_sources": sources}
    if compare_game_signals:
        report["game_signal_comparison"] = {
            "paired_frames": sum(group["paired_frames"] for group in by_label.values()),
            "by_visual_label": by_label,
            "unpaired_frames": unpaired,
            "game_only_frames": game_only,
            "same_game_process_verified": False,
            "same_signal_and_lane_verified": False,
        }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.partition("Edited by:")[0].strip())
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--red-signals", action="store_true",
                        help="score frame,expected or frame,detail,expected rows from raw RGB pairs or scene ZIPs")
    parser.add_argument("--compare-game-signals", action="store_true",
                        help="with --red-signals, compare image warnings with paired local game reads by visual label. "
                             "A completed read can encounter an absent provider.")
    args = parser.parse_args(argv)
    if args.compare_game_signals and not args.red_signals:
        parser.error("--compare-game-signals requires --red-signals")
    try:
        if args.red_signals:
            report = evaluate_red_signals(args.manifest, compare_game_signals=args.compare_game_signals)
        else:
            report = evaluate(args.manifest)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, indent=2))
    if args.red_signals:
        if report["false_warning_frames"]:
            return 1
        return 3 if report["missed_red_frames"] else 0
    if report["false_clear_frames"]:
        return 1
    return 3 if report["labels_without_correct_prediction"] else 0


if __name__ == "__main__":
    sys.exit(main())
