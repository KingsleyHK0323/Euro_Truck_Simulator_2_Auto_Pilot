"""Checks for independent observations in front-clear and red-signal evaluation manifests.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex
Edited by: OpenAI-Codex_traffic_reader
Edited by: OpenAI-Codex_road_reference
Edited by: OpenAI-Codex_capture_resolution
"""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from evaluate_front_clear import evaluate, evaluate_red_signals, main
from ets2ap.perception_protocol import FrameFlags, PIXEL_BYTES, SIGNAL_DETAIL_BYTES, PerceptionFrame
from ets2ap.telemetry import TelemetrySummary, WorldPlacement
from compare_scene_road import main as compare_main, read_scene
import sample_game_frame
from test_signal_perception import detail_red_fixture, signal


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

    def write_manifest(self, *rows, header="frame,expected"):
        self.manifest.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")

    def capture_scene(self, name, rgb, detail, *, stamp=2_000_000_000, request_detail=True):
        image = PerceptionFrame(2, stamp, FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED, rgb,
                                signal_detail=detail)
        telemetry = TelemetrySummary(4, 20, None, 0.0, False, snapshot_timestamp_ns=stamp, moving_backward=False,
                                     world_placement=WorldPlacement(2, 0, -1, 0, 0, 0))
        target = self.root / name
        args = ["--scene", str(target)] + (["--with-signal-detail"] if request_detail else [])
        with (patch.object(sample_game_frame, "PerceptionReader", return_value=Mock(read=lambda: image)),
              patch.object(sample_game_frame, "TelemetryReader", return_value=Mock(read=lambda: telemetry)),
              patch.object(sample_game_frame.time, "perf_counter_ns", return_value=stamp),
              redirect_stdout(io.StringIO())):
            sample_game_frame.main(args)
        return target

    def test_detail_capture_falls_back_to_a_legacy_scene_when_unavailable_or_unrequested(self):
        good = bytes(SIGNAL_DETAIL_BYTES)
        for index, (detail, request) in enumerate(((None, True), (b"short", True), (good, False))):
            target = self.capture_scene(f"scene{index}.zip", bytes(PIXEL_BYTES), detail, request_detail=request)
            with ZipFile(target) as archive:
                self.assertEqual(archive.namelist(), ["frame.rgb", "metadata.json"])
            self.assertIsNone(read_scene(target).signal_detail)
        with self.assertRaises(SystemExit) as failure, redirect_stderr(io.StringIO()):
            sample_game_frame.main(["--with-signal-detail", str(self.root / "out.rgb")])
        self.assertEqual(failure.exception.code, 2)

    def test_scene_capture_through_comparison_and_unified_red_evaluation(self):
        pixels = detail_red_fixture()
        self.assertEqual(len(pixels), SIGNAL_DETAIL_BYTES)
        target = self.capture_scene("detail.zip", bytes(PIXEL_BYTES), pixels)
        self.capture_scene("base-scene.zip", bytes([1]) * PIXEL_BYTES, None, stamp=2_020_000_000)
        self.assertEqual(read_scene(target).signal_detail, pixels)
        with ZipFile(target) as archive:
            self.assertEqual(archive.namelist(), ["frame.rgb", "metadata.json", "signal-detail.rgb"])
        comparison = io.StringIO()
        with redirect_stdout(comparison):
            compare_main([str(target)])
        lights = json.loads(comparison.getvalue())["signals"]
        self.assertIsNone(lights["base_image_possible_red"])
        self.assertIs(lights["detail_image_available"], True)
        self.assertIs(lights["detail_image_possible_red"], True)
        self.assertIs(lights["image_possible_red"], True)
        self.assertIsNone(lights["unverified_game_red_ahead"])
        self.write_manifest("detail.zip,red_visible", "base-scene.zip,no_visible_red", "lamp.rgb,red_visible")
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--red-signals", str(self.manifest)]), 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["frames"], 3)
        self.assertEqual(report["counts"]["red_visible"], {"warn": 2, "unknown": 0})
        self.assertEqual(report["image_sources"]["base"]["missed_red_frames"], ["detail.zip"])
        only_detail = report["image_sources"]["detail"]
        self.assertEqual(only_detail["frames"], 1)
        self.assertEqual(only_detail["counts"]["red_visible"], {"warn": 1, "unknown": 0})
        self.assertEqual(only_detail["counts"]["no_visible_red"], {"warn": 0, "unknown": 0})
        self.assertEqual(only_detail["missing_frames"], ["base-scene.zip", "lamp.rgb"])

    def test_raw_detail_manifest_scores_one_observation_and_only_requested_views(self):
        folder = self.root / "photos"
        folder.mkdir()
        (folder / "red.rgb").write_bytes(bytes([3]) * PIXEL_BYTES)
        (folder / "red.detail.rgb").write_bytes(detail_red_fixture())
        # A blank cell still means this row supplies only the base photo.
        (self.root / "unresolved.detail.rgb").write_bytes(detail_red_fixture())
        self.write_manifest("photos/red.rgb,photos/red.detail.rgb,red_visible", "unresolved.rgb,,no_visible_red",
                            header="frame,detail,expected")
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["--red-signals", str(self.manifest)]), 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report["frames"], 2)
        self.assertEqual(report["image_sources"]["base"]["missed_red_frames"], ["photos/red.rgb"])
        self.assertEqual(report["image_sources"]["detail"]["frames"], 1)
        self.assertEqual(report["image_sources"]["detail"]["missing_frames"], ["unresolved.rgb"])
        self.assertEqual(report["counts"]["red_visible"], {"warn": 1, "unknown": 0})

    def test_invalid_raw_detail_pairs_are_rejected(self):
        other_dir = self.root / "elsewhere"
        other_dir.mkdir()
        (other_dir / "unresolved.detail.rgb").write_bytes(bytes(SIGNAL_DETAIL_BYTES))
        (self.root / "other.detail.rgb").write_bytes(bytes(SIGNAL_DETAIL_BYTES))
        self.capture_scene("embedded.zip", bytes(PIXEL_BYTES), None)
        for row, reason in (("unresolved.rgb,other.detail.rgb,red_visible", "beside its raw .rgb frame"),
                            ("unresolved.rgb,elsewhere/unresolved.detail.rgb,red_visible", "beside its raw .rgb frame"),
                            ("unresolved.rgb,../unresolved.detail.rgb,red_visible", "external detail"),
                            ("unresolved.rgb,unresolved.detail.rgb,red_visible", "unreadable frame"),
                            ("embedded.zip,embedded.detail.rgb,red_visible", "beside its raw .rgb frame")):
            with self.subTest(row=row):
                self.write_manifest(row, "lamp.rgb,,no_visible_red", header="frame,detail,expected")
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as failure:
                    main(["--red-signals", str(self.manifest)])
                self.assertEqual(failure.exception.code, 2)
                self.assertIn(reason, stderr.getvalue())
                self.assertIn("line 2", stderr.getvalue())
        for size in (SIGNAL_DETAIL_BYTES - 1, SIGNAL_DETAIL_BYTES + 1):
            (self.root / "unresolved.detail.rgb").write_bytes(bytes(size))
            self.write_manifest("unresolved.rgb,unresolved.detail.rgb,red_visible", "lamp.rgb,,no_visible_red",
                                header="frame,detail,expected")
            with self.assertRaisesRegex(ValueError, f"expected {SIGNAL_DETAIL_BYTES} RGB24 bytes at line 2"):
                evaluate_red_signals(self.manifest)
        with self.assertRaisesRegex(ValueError, "expected CSV columns frame,expected"):
            evaluate(self.manifest)

    def test_raw_detail_duplicate_across_pairs_and_a_zip(self):
        repeated = detail_red_fixture()
        (self.root / "unresolved.detail.rgb").write_bytes(repeated)
        (self.root / "lamp.detail.rgb").write_bytes(repeated)
        self.capture_scene("embedded.zip", bytes([2]) * PIXEL_BYTES, repeated)
        for row, reason in (("lamp.rgb,lamp.detail.rgb,red_visible", "duplicate frame content"),
                            ("lamp.rgb,lamp.detail.rgb,no_visible_red", "conflicting labels"),
                            ("embedded.zip,,no_visible_red", "conflicting labels"),
                            ("unresolved.rgb,,red_visible", "duplicate frame path")):
            with self.subTest(row=row):
                self.write_manifest("unresolved.rgb,unresolved.detail.rgb,red_visible", row,
                                    header="frame,detail,expected")
                with self.assertRaisesRegex(ValueError, reason):
                    evaluate_red_signals(self.manifest)

    def test_copied_observation_and_repeated_pixels_across_views_or_containers_are_rejected(self):
        self.capture_scene("first.zip", bytes(PIXEL_BYTES), bytes([7]) * SIGNAL_DETAIL_BYTES)
        self.capture_scene("changed.zip", bytes([2]) * PIXEL_BYTES, bytes([8]) * SIGNAL_DETAIL_BYTES)
        self.capture_scene("reused-detail.zip", bytes([3]) * PIXEL_BYTES, bytes([7]) * SIGNAL_DETAIL_BYTES,
                           stamp=2_010_000_000)
        for row, reason in (("changed.zip,red_visible", "duplicate scene"),
                            ("changed.zip,no_visible_red", "conflicting labels for the same scene"),
                            ("reused-detail.zip,red_visible", "duplicate frame content"),
                            ("unresolved.rgb,no_visible_red", "conflicting labels for identical pixels")):
            with self.subTest(row=row):
                self.write_manifest("first.zip,red_visible", row)
                with self.assertRaisesRegex(ValueError, reason):
                    evaluate_red_signals(self.manifest)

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
                sources = report.pop("image_sources")
                self.assertEqual(sources["base"], {**report, "missing_frames": []})
                self.assertEqual(sources["detail"]["frames"], 0)
                self.assertEqual(sources["detail"]["missing_frames"], [r.split(",")[0] for r in rows])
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


class GameSignalComparisonTests(unittest.TestCase):
    @staticmethod
    def _archive(index, rgb, game_warning=None, *, include_record=True, include_pose_time=True, detail=None):
        stamp = index * 1_000_000_000
        frame = PerceptionFrame(index * 2, stamp, FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED, rgb)
        telemetry = TelemetrySummary(4, 20, None, 0.0, False, snapshot_timestamp_ns=stamp,
                                     world_placement=WorldPlacement(2, 0, -1, 0, 0, 0), moving_backward=False,
                                     placement_observed_ns=stamp if include_pose_time else None)
        data = sample_game_frame._scene_metadata(frame, telemetry, stamp)
        if include_record:
            data["telemetry"]["moving_backward"] = False
            data["signals"] = {"possible_red_ahead": game_warning, "local_read_finished_ns": str(stamp),
                               "provider_timestamp_ns": None, "same_game_process_verified": False}
        stream = io.BytesIO()
        with ZipFile(stream, "w") as archive:
            archive.writestr("frame.rgb", rgb)
            archive.writestr("metadata.json", json.dumps(data))
            if detail is not None:
                archive.writestr("signal-detail.rgb", detail)
        return stream.getvalue()

    @staticmethod
    def _inputs(files, rows):
        manifest = "frame,expected\n" + "\n".join(rows) + "\n"

        def open_input(path, *args, **kwargs):
            return io.StringIO(manifest) if path.name == "scenes.csv" else io.BytesIO(files[path.name])

        return patch.object(Path, "open", open_input)

    def test_both_visual_labels_have_four_warning_combinations_and_only_paired_reads_count(self):
        files, rows = {}, []
        labels = ("red_visible", "no_visible_red")
        for label in labels:
            for bucket, image, game in (("image", True, None), ("game", False, True),
                                        ("both", True, True), ("neither", False, None)):
                name = f"{label}-{bucket}.zip"
                index = len(files) + 1
                detail = detail_red_fixture() if index == 1 else None
                pixels = signal() if image and detail is None else bytearray(PIXEL_BYTES)
                pixels[0] = index
                files[name] = self._archive(index, bytes(pixels), game, detail=detail)
                rows.append(f"{name},{label}")
        files["legacy.zip"] = self._archive(9, bytes(PIXEL_BYTES), include_record=False)
        files["raw.rgb"] = bytes([10]) * PIXEL_BYTES
        files["invalid.zip"] = self._archive(11, bytes([11]) * PIXEL_BYTES, False)
        files["legacy-with-read.zip"] = self._archive(12, bytes([12]) * PIXEL_BYTES, True, include_pose_time=False)
        rows.extend(["legacy.zip,red_visible", "raw.rgb,no_visible_red", "invalid.zip,no_visible_red",
                     "legacy-with-read.zip,red_visible"])
        with self._inputs(files, rows):
            baseline = evaluate_red_signals(Path("scenes.csv"))
            report = evaluate_red_signals(Path("scenes.csv"), compare_game_signals=True)
        comparison = report.pop("game_signal_comparison")
        self.assertEqual(report, baseline)
        self.assertIn("red_visible-image.zip", report["image_sources"]["base"]["missed_red_frames"])
        self.assertEqual(comparison, {
            "paired_frames": 8,
            "by_visual_label": {label: dict(paired_frames=4, image_only=1, game_only=1, both=1, neither=1)
                                for label in labels},
            "unpaired_frames": ["legacy.zip", "raw.rgb", "invalid.zip", "legacy-with-read.zip"],
            "game_only_frames": ["red_visible-game.zip", "no_visible_red-game.zip"],
            "same_game_process_verified": False, "same_signal_and_lane_verified": False,
        })

    def test_game_only_warning_preserves_visual_cli_exit_codes_and_requires_red_option(self):
        files = {"game.zip": self._archive(1, bytes(PIXEL_BYTES), True),
                 "lamp.rgb": bytes(signal()), "plain.rgb": bytes([1]) * PIXEL_BYTES}
        for rows, code in ((["lamp.rgb,red_visible", "game.zip,no_visible_red"], 0),
                           (["game.zip,red_visible", "plain.rgb,no_visible_red"], 3),
                           (["game.zip,red_visible", "lamp.rgb,no_visible_red"], 1)):
            with self.subTest(rows=rows), self._inputs(files, rows):
                for flags in ([], ["--compare-game-signals"]):
                    out = io.StringIO()
                    with redirect_stdout(out):
                        self.assertEqual(main(["scenes.csv", "--red-signals", *flags]), code)
                    self.assertEqual("game_signal_comparison" in json.loads(out.getvalue()), bool(flags))
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            main(["scenes.csv", "--compare-game-signals"])
        self.assertEqual(error.exception.code, 2)
