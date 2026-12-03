"""Checks for independent observations in front-clear and red-signal evaluation manifests.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_traffic_reader
"""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evaluate_front_clear import evaluate, evaluate_red_signals, main
from ets2ap.perception_protocol import PIXEL_BYTES
from test_signal_perception import signal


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
            expected_report = {
                "frames": 2,
                "counts": {label: {"clear": 0, "blocked": 0, "unknown": 1}
                           for label in ("clear", "blocked")},
                "false_clear_frames": [],
                "labels_without_correct_prediction": ["clear", "blocked"],
            }
            self.assertEqual(evaluate(manifest), expected_report)
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                self.assertEqual(main([str(manifest)]), 3)
            self.assertEqual(json.loads(stdout.getvalue()), expected_report)

            for filename, label, issue in (
                ("renamed.rgb", "clear", "duplicate frame content"),
                ("renamed.rgb", "blocked", "conflicting labels for identical pixels"),
                ("scene.rgb", "clear", "duplicate frame path"),
            ):
                with self.subTest(filename=filename, label=label):
                    manifest.write_text(distinct + f"{filename},{label}\n", encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, f"{issue} at lines 2 and 4"):
                        evaluate(manifest)


class RedSignalEvaluationTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.manifest = self.root / "scenes.csv"
        (self.root / "lamp.rgb").write_bytes(signal())
        (self.root / "unresolved.rgb").write_bytes(bytes(PIXEL_BYTES))

    def write_manifest(self, *rows):
        self.manifest.write_text("frame,expected\n" + "\n".join(rows) + "\n", encoding="utf-8")

    def test_lists_misses_and_false_warnings_and_applies_cli_precedence(self):
        (self.root / "lookalike.rgb").write_bytes(signal(x=54))
        (self.root / "background.rgb").write_bytes(bytes([1]) * PIXEL_BYTES)
        correct = ("lamp.rgb,red_visible", "background.rgb,no_visible_red")
        missed = "unresolved.rgb,red_visible"
        false_warning = "lookalike.rgb,no_visible_red"
        for rows, code in ((correct, 0), (correct + (missed,), 3),
                           (correct + (false_warning,), 1), (correct + (missed, false_warning), 1)):
            with self.subTest(code=code, frames=len(rows)):
                self.write_manifest(*rows)
                stdout = io.StringIO()
                with redirect_stdout(stdout):
                    self.assertEqual(main(["--red-signals", str(self.manifest)]), code)
                report = json.loads(stdout.getvalue())
                self.assertEqual(report, {
                    "frames": len(rows),
                    "counts": {
                        "red_visible": {"warn": 1, "unknown": int(missed in rows)},
                        "no_visible_red": {"warn": int(false_warning in rows), "unknown": 1},
                    },
                    "missed_red_frames": ["unresolved.rgb"] if missed in rows else [],
                    "false_warning_frames": ["lookalike.rgb"] if false_warning in rows else [],
                })

    def test_missing_class_bad_label_and_external_path_are_invalid(self):
        for rows, message in (
            (("lamp.rgb,red_visible",), "include both red_visible and no_visible_red"),
            (("unresolved.rgb,no_visible_red",), "include both red_visible and no_visible_red"),
            (("lamp.rgb,clear",), "invalid record at line 2"),
            (("../outside.rgb,red_visible",), "external frame at line 2"),
        ):
            with self.subTest(rows=rows):
                self.write_manifest(*rows)
                with self.assertRaisesRegex(ValueError, message):
                    evaluate_red_signals(self.manifest)

    def test_invalid_image_size_and_missing_file_exit_with_code_two(self):
        for length in (None, PIXEL_BYTES - 1, PIXEL_BYTES + 1):
            with self.subTest(length=length):
                if length is not None:
                    (self.root / "damaged.rgb").write_bytes(bytes(length))
                self.write_manifest("lamp.rgb,red_visible", "damaged.rgb,no_visible_red")
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
                    main([str(self.manifest), "--red-signals"])
                self.assertEqual(error.exception.code, 2)
                self.assertIn("line 3", stderr.getvalue())
                self.assertIn("damaged.rgb", stderr.getvalue())

    def test_duplicate_filenames_and_conflicting_renamed_copies_are_rejected(self):
        (self.root / "other-name.rgb").write_bytes((self.root / "lamp.rgb").read_bytes())
        for extra, issue in (
            ("lamp.rgb,red_visible", "duplicate frame path"),
            ("other-name.rgb,red_visible", "duplicate frame content"),
            ("other-name.rgb,no_visible_red", "conflicting labels for identical pixels"),
        ):
            with self.subTest(extra=extra):
                self.write_manifest("lamp.rgb,red_visible", "unresolved.rgb,no_visible_red", extra)
                with self.assertRaisesRegex(ValueError, f"{issue} at lines 2 and 4"):
                    evaluate_red_signals(self.manifest)
