"""Regression checks for offline image and reference-track comparison.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_road_reference
"""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
import math
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from compare_scene_road import MAX_ARCHIVE_BYTES, Scene, compare, main, reference_direction
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame, PIXEL_BYTES
from ets2ap.telemetry import TelemetrySummary, WorldPlacement
import sample_game_frame
from test_driver_assist import _frame


def scene(x, z, seconds, *, y=0, heading=0, pixels=None):
    ns = seconds * 1_000_000_000
    return Scene(pixels or bytes(PIXEL_BYTES), seconds, ns, ns, WorldPlacement(x, y, z, heading, 0, 0))


def archive_bytes(sample, *, update=None, traffic=False):
    frame = PerceptionFrame(sample.sequence, sample.frame_ns, FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED,
                            sample.rgb)
    telemetry = TelemetrySummary(10, 20, None, 0.0, False, snapshot_timestamp_ns=sample.snapshot_ns,
                                 world_placement=sample.pose, moving_backward=False)
    if traffic:
        traffic_reader = Mock(possible_vehicle_ahead=Mock(return_value=True))
    else:
        traffic_reader = None
    with patch.object(sample_game_frame.time, "perf_counter_ns", return_value=max(sample.frame_ns, sample.snapshot_ns)), \
            patch.object(sample_game_frame, "_save_scene") as saved:
        sample_game_frame.capture(Mock(read=Mock(return_value=frame)), Path("in-memory.zip"),
                                  telemetry_reader=Mock(read=Mock(return_value=telemetry)), traffic_reader=traffic_reader)
    _, rgb, data = saved.call_args.args
    if update:
        update(data)
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("frame.rgb", rgb)
        archive.writestr("metadata.json", json.dumps(data))
    return stream.getvalue()


def target_report(sample, update=None, *, traffic=False):
    payload = archive_bytes(sample, update=update, traffic=traffic)
    out = io.StringIO()
    with patch.object(Path, "open", lambda *args: io.BytesIO(payload)), redirect_stdout(out):
        main(["target.zip"])
    return json.loads(out.getvalue())


class SceneRoadTests(unittest.TestCase):
    def setUp(self):
        self.track = [scene(0, 0, 1), scene(0, -20, 2)]
        self.target = scene(0.8, -10, 20, pixels=_frame())

    def test_cli_reads_producer_format_and_reports_independent_directions(self):
        archives = dict(zip(("target.zip", "a.zip", "b.zip"),
                            map(archive_bytes, [self.target, *self.track])))
        stdout = io.StringIO()
        with patch.object(Path, "open", lambda p, *args: io.BytesIO(archives[p.name])), redirect_stdout(stdout):
            main(list(archives))
        report = json.loads(stdout.getvalue())
        self.assertEqual(report["available_directions"], ["image_lane", "reference_track"])
        self.assertFalse(report["same_game_process_verified"])
        self.assertIsNone(report["placement_observed_ns"])
        self.assertNotIn("front_clear", report)
        track = report["reference_track"]
        self.assertEqual(track["reference_samples"], [1, 2])
        self.assertAlmostEqual(track["truck_right_of_track_m"], 0.8)
        self.assertAlmostEqual(track["track_heading_ccw_from_north_rad"], 0)
        self.assertAlmostEqual(track["track_heading_left_of_truck_rad"], 0)

    def test_world_heading_wrap_and_grade_interpolation(self):
        west = math.pi / 2
        samples = [scene(0, 0, 1, heading=west), scene(-15, 0, 2, y=2, heading=west)]
        query = scene(-7.5, -1, 10, y=1, heading=west - 0.1)
        track = reference_direction(query, samples)
        self.assertAlmostEqual(track["truck_right_of_track_m"], 1)
        self.assertAlmostEqual(track["track_heading_left_of_truck_rad"], 0.1)
        query = scene(0, -10, 10, heading=math.tau - 0.1)
        self.assertAlmostEqual(reference_direction(query, self.track)["track_heading_left_of_truck_rad"], 0.1)

    def test_missing_or_conflicting_sources_remain_independent(self):
        self.assertEqual(compare(replace(self.target, rgb=bytes(PIXEL_BYTES)), self.track)["available_directions"],
                         ["reference_track"])
        for query, expected in ((scene(0, -10, 20, heading=math.pi), "incompatible_headings"),
                                (scene(0, -10, 20, y=7), "outside_reference"),
                                (scene(4, -10, 20), "outside_reference"),
                                (scene(0, 0, 20), "reference_endpoint"),
                                (scene(0.8, -10, 2), "overlapping_capture_times")):
            with self.subTest(reason=expected):
                report = compare(replace(query, rgb=self.target.rgb), self.track)
                self.assertEqual(report["available_directions"], ["image_lane"])
                self.assertEqual(report["reference_track"], {"status": "unknown", "reason": expected})

    def test_crossing_and_discontinuous_pass_remain_unknown(self):
        crossing = [scene(0, 8, 1), scene(0, -8, 2), scene(-8, -8, 3), scene(-8, 0, 4), scene(8, 0, 5)]
        self.assertEqual(reference_direction(scene(0, 0, 20), crossing)["reason"], "ambiguous_reference")
        first, second = self.track
        for end in (replace(second, sequence=first.sequence), replace(second, frame_ns=first.frame_ns),
                    scene(0, -20, 10), scene(0, -40, 2), scene(0, -1, 2, y=8),
                    replace(second, snapshot_ns=first.snapshot_ns + 1)):
            with self.subTest(end=end.pose):
                self.assertEqual(reference_direction(self.target, [first, end])["reason"], "discontinuous_reference")

    def test_malformed_and_oversized_archives_return_input_errors(self):
        bad_time = lambda d: d["frame"].update(perception_timestamp_ns="1")
        data = (bytes(MAX_ARCHIVE_BYTES + 1), archive_bytes(self.target, update=bad_time),
                archive_bytes(self.target, update=lambda d: d["telemetry"].pop("world_placement")),
                archive_bytes(self.target, update=lambda d: d["telemetry"]["world_placement"].update(heading_rad=9)),
                b"incomplete")
        for payload in data:
            with self.subTest(length=len(payload)), patch.object(Path, "open", lambda *args: io.BytesIO(payload)):
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failure:
                    main(["bad.zip", "one.zip", "two.zip"])
                self.assertEqual(failure.exception.code, 2)

    def test_requires_two_reference_files(self):
        with self.assertRaises(ValueError):
            reference_direction(self.target, [self.track[0]])
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failure:
            main(["target.zip", "alone.zip"])
        self.assertEqual(failure.exception.code, 2)

    def test_same_scene_can_report_both_sources_one_source_or_unknown_without_reference(self):
        for image, traffic, evidence in ((True, True, "both_sources"), (True, False, "image_only"),
                                         (False, True, "game_warning_only"), (False, False, "unknown")):
            with self.subTest(evidence=evidence):
                sample = replace(self.target, rgb=_frame(obstacle=image))
                report = target_report(sample, traffic=traffic)
                self.assertEqual(report["obstacles"], {"evidence": evidence, "image_obstacle": True if image else None,
                                                       "unverified_game_vehicle_ahead": True if traffic else None})
                self.assertEqual(report["reference_track"], {"status": "unknown", "reason": "no_reference"})
                self.assertIsNone(report["reference_context"])
                self.assertNotIn("front_clear", report)

    def test_traffic_extension_needs_forward_motion_and_a_paired_local_read(self):
        sample = replace(self.target, snapshot_ns=self.target.frame_ns + 10_000_000, rgb=_frame(obstacle=True))
        first_ns, last_ns = sample.frame_ns, sample.snapshot_ns
        changes = (
            lambda d: d["telemetry"].pop("moving_backward"),
            lambda d: d["telemetry"].update(moving_backward=True),
            lambda d: d["telemetry"].update(moving_backward=None),
            lambda d: d.update(traffic=True),
            lambda d: d.update(traffic={"possible_vehicle_ahead": True}),
            lambda d: d["traffic"].update(possible_vehicle_ahead=False),
            lambda d: d["traffic"].update(possible_vehicle_ahead=1),
            lambda d: d["traffic"].update(clock="wall time"),
            lambda d: d["traffic"].update(same_game_process_verified=True),
            lambda d: d["traffic"].update(provider_timestamp_ns="4"),
            lambda d: d["traffic"].update(local_read_finished_ns=None),
            lambda d: d["traffic"].update(local_read_finished_ns=str(last_ns - 1)),
            lambda d: d["traffic"].update(local_read_finished_ns=str(first_ns + 50_000_001)),
        )
        for edit in changes:
            with self.subTest(edit=edit):
                observations = target_report(sample, edit, traffic=True)["obstacles"]
                self.assertEqual(observations["evidence"], "image_only")
                self.assertIsNone(observations["unverified_game_vehicle_ahead"])

        def at_boundary(data):
            data["traffic"]["local_read_finished_ns"] = str(first_ns + 50_000_000)

        self.assertEqual(target_report(sample, at_boundary, traffic=True)["obstacles"]["evidence"], "both_sources")
