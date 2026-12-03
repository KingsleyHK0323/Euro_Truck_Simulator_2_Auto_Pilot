"""Compare the shipped perception functions with independently labelled ETS2 RGB frames.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_traffic_reader
"""

import argparse
from collections.abc import Iterator
import csv
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ets2ap.lane_perception import detect_front_clear, detect_lane
from ets2ap.perception_protocol import HEIGHT, PIXEL_BYTES, WIDTH
from ets2ap.signal_perception import detect_red_signal


def _frames(manifest: Path, labels: tuple[str, str]) -> Iterator[tuple[str, str, bytes]]:
    seen_paths: dict[Path, int] = {}
    first_observations: dict[bytes, tuple[int, str]] = {}
    observed_labels: set[str] = set()
    root = manifest.resolve().parent
    with manifest.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != ["frame", "expected"]:
            raise ValueError("expected CSV columns frame,expected")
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
            try:
                with path.open("rb") as frame:
                    rgb = frame.read(PIXEL_BYTES + 1)
            except OSError as error:
                raise OSError(error.errno, f"unreadable frame at line {rows.line_num}", row["frame"]) from error
            if len(rgb) != PIXEL_BYTES:
                raise ValueError(f"expected {PIXEL_BYTES} RGB24 bytes at line {rows.line_num}: {row['frame']}")
            fingerprint = hashlib.sha256(rgb).digest()
            if fingerprint in first_observations:
                first_line, first_label = first_observations[fingerprint]
                issue = "conflicting labels for identical pixels" if first_label != label else "duplicate frame content"
                raise ValueError(f"{issue} at lines {first_line} and {rows.line_num}")
            first_observations[fingerprint] = (rows.line_num, label)
            observed_labels.add(label)
            yield row["frame"], label, rgb
    if observed_labels != set(labels):
        raise ValueError(f"include both {labels[0]} and {labels[1]} scenes")


def evaluate(manifest: Path) -> dict:
    labels = ("clear", "blocked")
    counts = {label: dict(clear=0, blocked=0, unknown=0) for label in labels}
    false_clear = []
    frame_count = 0
    for name, label, rgb in _frames(manifest, labels):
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


def evaluate_red_signals(manifest: Path) -> dict:
    """Compare possible image warnings with visible-red labels from an independent observer."""
    labels = ("red_visible", "no_visible_red")
    counts = {label: dict(warn=0, unknown=0) for label in labels}
    missed = []
    false_warnings = []
    frame_count = 0
    for name, label, rgb in _frames(manifest, labels):
        warned = detect_red_signal(rgb, width=WIDTH, height=HEIGHT) is True
        counts[label]["warn" if warned else "unknown"] += 1
        frame_count += 1
        if label == "red_visible" and not warned:
            missed.append(name)
        elif label == "no_visible_red" and warned:
            false_warnings.append(name)
    return {"frames": frame_count, "counts": counts, "missed_red_frames": missed,
            "false_warning_frames": false_warnings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--red-signals", action="store_true",
                        help="evaluate image warnings against red_visible and no_visible_red labels")
    args = parser.parse_args(argv)
    try:
        report = evaluate_red_signals(args.manifest) if args.red_signals else evaluate(args.manifest)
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
