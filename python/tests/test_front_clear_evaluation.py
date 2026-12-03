"""Checks for independent observations in a front-clear evaluation manifest.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
"""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evaluate_front_clear import evaluate


class FrontClearEvaluationTests(unittest.TestCase):
    def test_identical_pixels_under_different_names_are_one_observation(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            frame = bytes(160 * 90 * 3)
            (root / "scene.rgb").write_bytes(frame)
            (root / "other.rgb").write_bytes(bytes([1]) * len(frame))
            (root / "renamed.rgb").write_bytes(frame)
            manifest = root / "scenes.csv"
            distinct = "frame,expected\nscene.rgb,clear\nother.rgb,blocked\n"
            manifest.write_text(distinct, encoding="utf-8")
            self.assertEqual(evaluate(manifest)["frames"], 2)

            for filename, label, issue in (
                ("renamed.rgb", "clear", "duplicate frame content"),
                ("renamed.rgb", "blocked", "conflicting labels for identical pixels"),
                ("scene.rgb", "clear", "duplicate frame path"),
            ):
                with self.subTest(filename=filename, label=label):
                    manifest.write_text(distinct + f"{filename},{label}\n", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, f"{issue} at lines 2 and 4"):
                        evaluate(manifest)
