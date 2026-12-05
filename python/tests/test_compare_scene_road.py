"""Regression checks for offline image and reference-track comparison.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_road_reference
Edited by: OpenAI-Codex_capture_resolution
Edited by: OpenAI-Codex
"""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
import math
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
import warnings
from zipfile import ZipFile

from compare_scene_road import MAX_ARCHIVE_BYTES, Scene, compare, main, read_scene, reference_direction
from ets2ap import game_signals
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame, PIXEL_BYTES, SIGNAL_DETAIL_BYTES
from ets2ap.telemetry import TelemetrySummary, WorldPlacement
import sample_game_frame
from test_driver_assist import _frame
from test_game_signals import _payload, _record
from test_signal_perception import background, signal


def scene(x, z, seconds, *, y=0, heading=0, pixels=None):
    ns = seconds * 1_000_000_000
    return Scene(pixels or bytes(PIXEL_BYTES), seconds, ns, ns, WorldPlacement(x, y, z, heading, 0, 0))


def archive_bytes(sample, *, update=None, traffic=False, signals=False):
    frame = PerceptionFrame(sample.sequence, sample.frame_ns, FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED,
                            sample.rgb)
    telemetry = TelemetrySummary(10, 20, None, 0.0, False, snapshot_timestamp_ns=sample.snapshot_ns,
                                 world_placement=sample.pose, moving_backward=False, placement_observed_ns=sample.snapshot_ns)
    traffic_reader = Mock(possible_vehicle_ahead=Mock(return_value=True)) if traffic else None
    signal_reader = Mock(possible_red_ahead=Mock(return_value=True)) if signals else None
    stamp = max(sample.frame_ns, sample.snapshot_ns)
    with (patch.object(sample_game_frame.time, "perf_counter_ns", return_value=stamp),
          patch.object(sample_game_frame, "_save_scene") as saved):
        sample_game_frame.capture(Mock(read=Mock(return_value=frame)), Path("in-memory.zip"),
                                  telemetry_reader=Mock(read=Mock(return_value=telemetry)),
                                  traffic_reader=traffic_reader, signal_reader=signal_reader)
    _, rgb, data = saved.call_args.args
    if update:
        update(data)
    return zip_bytes(rgb, data)


def zip_bytes(rgb, data):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("frame.rgb", rgb)
        archive.writestr("metadata.json", json.dumps(data))
    return stream.getvalue()


def target_report(sample, update=None, *, traffic=False, signals=False):
    payload = archive_bytes(sample, update=update, traffic=traffic, signals=signals)
    return read_cli_report(payload)


def read_cli_report(payload):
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
        self.assertEqual(report["placement_observed_ns"], str(self.target.snapshot_ns))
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

    def test_signal_read_time_requires_a_complete_forward_record_in_both_source_windows(self):
        stamp = self.target.frame_ns
        skew = 10_000_000
        for sample in (replace(self.target, snapshot_ns=stamp + skew), replace(self.target, frame_ns=stamp + skew)):
            first, latest = stamp + skew, stamp + 50_000_000
            for backward, fields, expected_ns in (
                (False, dict(local_read_finished_ns=str(first)), first),
                (False, dict(possible_red_ahead=True, local_read_finished_ns=str(latest)), latest),
                (False, dict(local_read_finished_ns=str(first - 1)), None),
                (False, dict(local_read_finished_ns=str(latest + 1)), None),
                (False, dict(local_read_finished_ns=None), None),
                (False, dict(local_read_finished_ns=first), None),
                (False, dict(local_read_finished_ns=str(1 << 64)), None),
                (False, dict(possible_red_ahead=False), None),
                (False, dict(possible_red_ahead=1), None),
                (False, dict(same_game_process_verified=True), None),
                (False, dict(provider_timestamp_ns=str(first)), None),
                (False, dict(extra=True), None),
                (None, {}, None), (True, {}, None), (0, {}, None),
            ):
                def change(data):
                    data["telemetry"]["moving_backward"] = backward
                    data["signals"] = {"possible_red_ahead": None, "local_read_finished_ns": str(first),
                                       "provider_timestamp_ns": None, "same_game_process_verified": False, **fields}

                payload = archive_bytes(sample, update=change)
                with (self.subTest(frame=sample.frame_ns, direction=backward, fields=fields),
                      patch.object(Path, "open", lambda *args: io.BytesIO(payload))):
                    observed = read_scene(Path("scene.zip"))
                    self.assertEqual(observed.signal_read_finished_ns, expected_ns)
                    expected_warning = True if expected_ns is not None and fields.get("possible_red_ahead") is True else None
                    self.assertIs(observed.signal_warning, expected_warning)

    def test_replayed_game_warning_requires_the_original_placement_time(self):
        first = self.target.frame_ns
        for age, read_ns, expected in ((50_000_000, first, True), (50_000_000, first + 1, None),
                                       (None, first, None)):
            def edit(data):
                data["telemetry"]["placement_observed_ns"] = str(first - age) if age is not None else None
                for key in ("traffic", "signals"):
                    data[key]["local_read_finished_ns"] = str(read_ns)
            with self.subTest(age=age, finished=read_ns):
                output = target_report(self.target, edit, traffic=True, signals=True)
                self.assertIs(output["signals"]["unverified_game_red_ahead"], expected)
                self.assertIs(output["obstacles"]["unverified_game_vehicle_ahead"], expected)
                self.assertEqual(output["placement_observed_ns"], str(first - age) if age is not None else None)

    def test_image_and_game_red_evidence_do_not_identify_a_shared_signal_or_lane(self):
        for image, game, expected in ((True, True, "both_sources"), (True, False, "image_only"),
                                      (None, True, "game_warning_only"), (None, False, "unknown")):
            with self.subTest(expected=expected):
                target = replace(self.target, rgb=bytes(signal() if image else background()))
                report = target_report(target, traffic=True, signals=game)
                self.assertEqual(report["signals"], {
                    "evidence": expected, "image_possible_red": image,
                    "base_image_possible_red": image, "detail_image_possible_red": None, "detail_image_available": False,
                    "unverified_game_red_ahead": True if game else None, "same_signal_and_lane_verified": False,
                })
                self.assertIs(report["obstacles"]["unverified_game_vehicle_ahead"], True)

    def test_signals_only_capture_cli_and_analysis_use_real_signal_reader_and_pixels(self):
        stamp = self.target.frame_ns
        now = [stamp]
        frame = PerceptionFrame(2, stamp, FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED, bytes(signal()))
        info = TelemetrySummary(10, 20, None, 0.0, False, snapshot_timestamp_ns=stamp, moving_backward=False,
                                world_placement=WorldPlacement(522, 5, -1034, 0, 0, 0), placement_observed_ns=stamp)
        packets = (_payload(_record(state=8)), _payload(_record(state=2)))

        def advance(delay):
            now[0] += round(delay * 1e9)

        with (patch.object(sample_game_frame, "PerceptionReader", return_value=Mock(read=lambda: frame)),
              patch.object(sample_game_frame, "TelemetryReader", return_value=Mock(read=lambda: info)),
              patch.object(game_signals.GameSignalReader, "_copy_mapping", side_effect=packets) as mapping,
              patch.object(game_signals, "perf_counter_ns", side_effect=lambda: now[0]),
              patch.object(sample_game_frame.time, "perf_counter_ns", side_effect=lambda: now[0]),
              patch.object(sample_game_frame.time, "sleep", side_effect=advance),
              patch.object(sample_game_frame, "_save_scene") as saved, redirect_stdout(io.StringIO())):
            sample_game_frame.main(["--scene", "--with-signals", "target.zip"])
        _, rgb, metadata = saved.call_args.args
        self.assertEqual(mapping.call_count, 2)
        self.assertNotIn("traffic", metadata)
        self.assertEqual(metadata["signals"]["local_read_finished_ns"], str(stamp + 25_000_000))
        report = read_cli_report(zip_bytes(rgb, metadata))
        self.assertEqual(report["signals"], {"evidence": "both_sources", "image_possible_red": True,
                                             "base_image_possible_red": True, "detail_image_possible_red": None,
                                             "detail_image_available": False,
                                             "unverified_game_red_ahead": True, "same_signal_and_lane_verified": False})

    def test_detail_members_are_bounded_and_crc_checked_even_for_references(self):
        marker = b"unmistakable-pixel-marker"
        pixels = marker + bytes(SIGNAL_DETAIL_BYTES - len(marker))
        base = archive_bytes(self.target)

        def extended(names):
            out = io.BytesIO(base)
            with warnings.catch_warnings(), ZipFile(out, "a") as bundle:
                warnings.simplefilter("ignore", UserWarning)
                for name, data in names:
                    bundle.writestr(name, data)
            return out.getvalue()

        name = "signal-detail.rgb"
        good = extended([(name, pixels)])
        with patch.object(Path, "open", lambda *args: io.BytesIO(good)):
            reference = read_scene(Path("reference.zip"), reference=True)
            self.assertEqual(reference.rgb, b"")
            self.assertIsNone(reference.signal_detail)
            with redirect_stdout(io.StringIO()), patch("compare_scene_road.compare", return_value={}) as inspected:
                main(["target.zip", *(f"reference{i}.zip" for i in range(128))])
            target, references = inspected.call_args.args
            self.assertEqual(len(target.signal_detail), SIGNAL_DETAIL_BYTES)
            self.assertEqual(len(references), 128)
            self.assertTrue(all(ref.rgb == b"" and ref.signal_detail is None for ref in references))
        bad_data = (good.replace(marker, b"X" * len(marker)), extended([(name, b"short")]),
                    extended([(name, pixels), (name, b"")]), extended([("other.rgb", b"")]))
        for invalid in bad_data:
            for is_reference in (True, False):
                def open_archive(path, *args):
                    return io.BytesIO(invalid if path.name == "bad.zip" else base)

                args = ["target.zip", "bad.zip", "valid.zip"] if is_reference else ["bad.zip"]
                with (self.subTest(is_reference=is_reference, size=len(invalid)),
                      patch.object(Path, "open", open_archive), redirect_stderr(io.StringIO()),
                      self.assertRaises(SystemExit) as failure):
                    main(args)
                self.assertEqual(failure.exception.code, 2)

    def test_invalid_signal_or_vehicle_extension_does_not_invalidate_the_other(self):
        stamp = self.target.frame_ns
        for change in (
            lambda d: d.update(signals=True),
            lambda d: d["signals"].pop("same_game_process_verified"),
            lambda d: d["signals"].update(possible_red_ahead=1),
            lambda d: d["signals"].update(provider_timestamp_ns=str(stamp)),
            lambda d: d["signals"].update(local_read_finished_ns=str(stamp + 50_000_001)),
        ):
            with self.subTest(change=change):
                report = target_report(self.target, change, traffic=True, signals=True)
                self.assertIsNone(report["signals"]["unverified_game_red_ahead"])
                self.assertIs(report["obstacles"]["unverified_game_vehicle_ahead"], True)
        report = target_report(self.target, lambda d: d.update(traffic=True), traffic=True, signals=True)
        self.assertIsNone(report["obstacles"]["unverified_game_vehicle_ahead"])
        self.assertIs(report["signals"]["unverified_game_red_ahead"], True)
