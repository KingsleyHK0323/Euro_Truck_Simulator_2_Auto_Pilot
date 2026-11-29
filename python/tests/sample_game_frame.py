"""Save one fresh, focused ETS2 perception frame for offline evaluation.

Edited by: OpenAI-Codex_Responsible: Source_Code
"""

import argparse
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ets2ap.perception import PerceptionReader


def capture(reader, target, timeout_s=10):
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        frame = reader.read()
        if frame is not None and frame.frame_valid and frame.game_focused:
            with target.open("xb") as output:
                output.write(frame.rgb)
            return frame.sequence
        time.sleep(0.05)
    raise TimeoutError("no fresh, valid, focused game frame received")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        sequence = capture(PerceptionReader(), args.output)
    except OSError as error:
        parser.exit(1, f"{error}\n")
    print(f"Saved perception frame {sequence} to {args.output}")
