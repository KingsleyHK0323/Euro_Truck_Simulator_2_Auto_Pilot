"""Compare the shipped perception functions with independently labelled ETS2 RGB frames.

Edited by: OpenAI-Codex_Responsible: Source_Code
"""

import argparse
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ets2ap.lane_perception import detect_front_clear, detect_lane


def evaluate(manifest: Path) -> dict:
    counts = {label: dict(clear=0, blocked=0, unknown=0) for label in ("clear", "blocked")}
    false_clear = []
    seen = set()
    root = manifest.resolve().parent
    with manifest.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if rows.fieldnames != ["frame", "expected"]:
            raise ValueError("expected CSV columns frame,expected")
        for row in rows:
            label = row["expected"]
            if None in row or not row["frame"] or label not in counts:
                raise ValueError(f"invalid record at line {rows.line_num}")
            path = (root / row["frame"]).resolve()
            if not path.is_relative_to(root) or path in seen:
                raise ValueError(f"duplicate or external frame at line {rows.line_num}")
            seen.add(path)
            with path.open("rb") as frame:
                rgb = frame.read(160 * 90 * 3 + 1)
            lane = detect_lane(rgb, width=160, height=90)
            result = detect_front_clear(rgb, width=160, height=90, lane_confidence=lane.confidence,
                                        lane_center_x=lane.center_x, lane=lane)
            prediction = "unknown" if result is None else "clear" if result else "blocked"
            counts[label][prediction] += 1
            if label == "blocked" and result is True:
                false_clear.append(row["frame"])
    if not all(sum(predictions.values()) for predictions in counts.values()):
        raise ValueError("include both clear and blocked scenes")
    missing = [label for label, predictions in counts.items() if predictions[label] == 0]
    return {"frames": len(seen), "counts": counts, "false_clear_frames": false_clear,
            "labels_without_correct_prediction": missing}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        report = evaluate(args.manifest)
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(report, indent=2))
    if report["false_clear_frames"]:
        sys.exit(1)
    sys.exit(3 if report["labels_without_correct_prediction"] else 0)
