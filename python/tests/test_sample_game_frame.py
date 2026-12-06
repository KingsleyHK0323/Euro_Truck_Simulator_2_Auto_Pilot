"""Offline checks for telemetry placement and single-file scene capture.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_Source_Code
Edited by: OpenAI-Codex_road_reference
Edited by: OpenAI-Codex
"""

from contextlib import redirect_stderr
from dataclasses import asdict, replace
import io
import json
import math
import mmap
from pathlib import Path
import struct
import sys
import uuid
from tempfile import TemporaryDirectory
from threading import Barrier, Event, current_thread
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from ets2ap import game_traffic, telemetry as wire
from ets2ap.perception_protocol import FrameFlags, PIXEL_BYTES, decode_frame, encode_frame
from ets2ap.telemetry import parse_snapshot
import sample_game_frame as sample


NOW = 2_000_000_000
PLACEMENT = (-17.5, 0.0, 27.0, math.pi / 2, -math.pi / 2, math.pi)


def snapshot_bytes(stamp=NOW, components=PLACEMENT, flags=0x83, *, minor=1, observed=None):
    size = (240, 248, 256)[min(minor, 2)]
    data = bytearray(size)
    struct.pack_into("<4sHHIIQQ", data, 0, b"E2AP", 1, minor, size, flags, 2, stamp)
    if minor:
        struct.pack_into("<Q", data, 240, stamp if observed is None else observed)
    struct.pack_into("<d", data, 48, 8.0)
    struct.pack_into("<6d", data, 112, *components)
    return data


def snapshot(stamp=NOW, components=PLACEMENT, flags=0x83):
    return parse_snapshot(snapshot_bytes(stamp, components, flags), NOW)


def frame(stamp=NOW):
    packet = encode_frame(2, stamp, bytes(range(3)) * (PIXEL_BYTES // 3),
                          flags=FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED)
    return decode_frame(packet, now_ns=NOW)


class SceneCaptureTests(unittest.TestCase):
    def test_native_placement_group_and_invalid_components(self):
        self.assertEqual(tuple(asdict(snapshot().world_placement).values()), PLACEMENT)
        self.assertIsNotNone(snapshot(components=(0.0,) * 6).world_placement)
        self.assertIsNotNone(snapshot(components=(0, 0, 0, math.nextafter(math.tau, 0),
                                                  math.pi / 2, -math.pi)).world_placement)
        self.assertIsNone(snapshot(flags=3).world_placement)
        for index, value in enumerate((math.nan, math.inf, -math.inf, math.tau,
                                       math.nextafter(math.pi / 2, math.inf),
                                       math.nextafter(-math.pi, -math.inf))):
            components = list(PLACEMENT)
            components[index] = value
            summary = snapshot(components=components)
            self.assertIsNone(summary.world_placement)
            self.assertEqual(summary.speed_mps, 8.0)
            self.assertIs(summary.paused, False)

    def test_placement_clock_respects_layout_and_preserves_other_telemetry(self):
        older = snapshot_bytes(minor=0)
        self.assertIsNone(parse_snapshot(older + struct.pack("<Q", NOW), NOW).placement_observed_ns)
        for minor in (1, 5):
            data = snapshot_bytes(minor=minor, observed=NOW - 25)
            self.assertEqual(parse_snapshot(data, NOW).placement_observed_ns, NOW - 25)
            struct.pack_into("<I", data, 8, 256)
            self.assertEqual(parse_snapshot(data + bytes(8), NOW).placement_observed_ns, NOW - 25)
        paused = snapshot_bytes()
        paused[32] = 1
        for data in (snapshot_bytes(observed=0), snapshot_bytes(observed=NOW + 1), snapshot_bytes(flags=3), paused):
            parsed = parse_snapshot(data, NOW)
            self.assertIsNone(parsed.placement_observed_ns)
            self.assertEqual(parsed.speed_mps, 8)
        data = snapshot_bytes()
        with self.assertRaises(ValueError):
            parse_snapshot(data[:247], NOW)
        struct.pack_into("<I", data, 8, 240)
        with self.assertRaises(ValueError):
            parse_snapshot(data, NOW)

    @unittest.skipUnless(sys.platform == "win32", "Windows named memory sections")
    def test_placement_extension_is_copied_inside_the_native_mapping_snapshot(self):
        name = r"Local\ETS2AP_pose_" + uuid.uuid4().hex
        reader = wire.TelemetryReader()
        with (mmap.mmap(-1, wire.MAPPING_SIZE, tagname=name) as mapping,
              patch.object(wire, "MAPPING_NAME", name)):
            for minor, stamp in ((1, NOW - 10), (0, None), (5, NOW - 20)):
                data = snapshot_bytes(minor=minor, observed=stamp)
                mapping[:len(data)] = data
                sample = reader.read()
                self.assertEqual(sample.placement_observed_ns, stamp)
                self.assertEqual(sample.world_placement.world_x_m, PLACEMENT[0])

    def test_axis_extension_respects_the_announced_layout_and_mapping_length(self):
        for minor in (2, 5):
            data = snapshot_bytes(minor=minor, flags=0xF3, observed=NOW - 20)
            struct.pack_into("<Q", data, 248, NOW - 40)
            sample = parse_snapshot(data, NOW)
            self.assertEqual(sample.placement_observed_ns, NOW - 20)
            self.assertEqual(sample.control_response.observed_ns, NOW - 40)
            for size in (248, 255):
                with self.assertRaises(ValueError):
                    parse_snapshot(data[:size], NOW)
                short = bytearray(data)
                struct.pack_into("<I", short, 8, size)
                with self.assertRaises(ValueError):
                    parse_snapshot(short, NOW)
        for minor in (0, 1):
            older = snapshot_bytes(minor=minor, flags=0xF3)
            older.extend(bytes(256 - len(older)))
            struct.pack_into("<Q", older, 248, NOW)
            self.assertIsNone(parse_snapshot(older, NOW).control_response)

    @unittest.skipUnless(sys.platform == "win32", "Windows named memory sections")
    def test_mapping_reader_copies_the_axis_timestamp_with_the_six_ratios(self):
        reader = wire.TelemetryReader()
        name = r"Local\ETS2AP_axes_" + uuid.uuid4().hex
        with (mmap.mmap(-1, wire.MAPPING_SIZE, tagname=name) as mapping,
              patch.object(wire, "MAPPING_NAME", name)):
            data = snapshot_bytes(minor=2, flags=0xF3, observed=NOW - 3)
            struct.pack_into("<6d", data, 64, 0.5, -0.25, 0.0, 0.5, 1.0, 0.75)
            struct.pack_into("<Q", data, 248, NOW - 35)
            mapping[:len(data)] = data
            result = reader.read()
            self.assertEqual(result.control_response, wire.ControlResponse(NOW - 35, -0.25, 0.5, 0.75))
            self.assertEqual(result.placement_observed_ns, NOW - 3)

    def test_pairing_uses_both_source_clocks_after_the_reads(self):
        image = frame(NOW - 150_000_000)
        pose = snapshot(NOW - 200_000_000)
        self.assertIsNotNone(sample._scene_metadata(image, pose, NOW))
        self.assertIsNone(sample._scene_metadata(image, pose, NOW + 1))
        self.assertIsNone(sample._scene_metadata(image, snapshot(NOW - 200_000_001), NOW))
        self.assertIsNotNone(sample._scene_metadata(frame(NOW - 50_000_000), snapshot(), NOW))
        self.assertIsNone(sample._scene_metadata(frame(NOW - 50_000_001), snapshot(), NOW))
        for invalid in (None, replace(pose, paused=True), replace(pose, paused=None),
                        replace(pose, world_placement=None), replace(pose, telemetry_age_s=0.251),
                        replace(pose, snapshot_timestamp_ns=NOW + 1)):
            self.assertIsNone(sample._scene_metadata(image, invalid, NOW))
        for invalid in (replace(image, flags=FrameFlags.FRAME_VALID),
                        replace(image, flags=FrameFlags.GAME_FOCUSED),
                        replace(image, timestamp_ns=NOW + 1), replace(image, rgb=b"short")):
            self.assertIsNone(sample._scene_metadata(invalid, pose, NOW))

    def test_pose_time_bounds_capture_and_legacy_scenes_keep_the_image(self):
        image = frame()
        pose = replace(snapshot(), placement_observed_ns=NOW - 50_000_000)
        self.assertEqual(sample._scene_metadata(image, pose, NOW)["telemetry"]["placement_observed_ns"],
                         str(NOW - 50_000_000))
        for stamp in (NOW + 1, NOW - 50_000_001):
            self.assertIsNone(sample._scene_metadata(image, replace(pose, placement_observed_ns=stamp), NOW))

        legacy = parse_snapshot(snapshot_bytes(minor=0), NOW)
        traffic, signals = Mock(), Mock()
        with (patch.object(sample.time, "perf_counter_ns", return_value=NOW),
              patch.object(sample, "_save_scene") as saved):
            sample.capture(Mock(read=lambda: image), Path("legacy.zip"), telemetry_reader=Mock(read=lambda: legacy),
                           traffic_reader=traffic, signal_reader=signals)
        _, rgb, metadata = saved.call_args.args
        self.assertEqual(rgb, image.rgb)
        self.assertIsNone(metadata["telemetry"]["placement_observed_ns"])
        self.assertIsNone(metadata["traffic"]["local_read_finished_ns"])
        self.assertIsNone(metadata["signals"]["local_read_finished_ns"])
        traffic.possible_vehicle_ahead.assert_not_called()
        signals.possible_red_ahead.assert_not_called()

    def test_archive_contents_raw_mode_and_no_overwrite(self):
        image, telemetry = frame(NOW - 40_000_000), snapshot()
        reader, poses = Mock(), Mock()
        reader.read.return_value, poses.read.return_value = image, telemetry
        with TemporaryDirectory() as directory, patch.object(sample.time, "perf_counter_ns", return_value=NOW):
            target = Path(directory) / "example.zip"
            self.assertEqual(sample.capture(reader, target, telemetry_reader=poses), image.sequence)
            with ZipFile(target) as archive:
                self.assertEqual(archive.namelist(), ["frame.rgb", "metadata.json"])
                self.assertEqual(archive.read("frame.rgb"), image.rgb)
                info = json.loads(archive.read("metadata.json"))
            self.assertEqual(info["telemetry"]["world_placement"], asdict(telemetry.world_placement))
            self.assertEqual(info["frame"]["perception_timestamp_ns"], str(image.timestamp_ns))
            self.assertEqual(info["telemetry"]["snapshot_timestamp_ns"], str(NOW))
            self.assertIs(info["same_game_process_verified"], False)
            self.assertNotIn("traffic", info)
            raw = Path(directory) / "example.rgb"
            self.assertEqual(sample.capture(reader, raw), image.sequence)
            for extra in ({}, {"telemetry_reader": poses}):
                with self.assertRaises(FileExistsError):
                    sample.capture(reader, raw, **extra)
            self.assertEqual(raw.read_bytes(), image.rgb)
            self.assertEqual(set(Path(directory).iterdir()), {raw, target})

    def test_invalid_pair_and_interrupted_archive_leave_no_output(self):
        reader, poses = Mock(), Mock()
        reader.read.return_value, poses.read.return_value = frame(), snapshot(flags=3)
        with TemporaryDirectory() as directory, patch.object(sample.time, "perf_counter_ns", return_value=NOW):
            target = Path(directory) / "example.zip"
            with patch.object(sample.time, "monotonic", side_effect=(0, 0, 11)), patch.object(sample.time, "sleep"):
                with self.assertRaises(TimeoutError):
                    sample.capture(reader, target, telemetry_reader=poses)
            poses.read.return_value = snapshot()
            original = ZipFile.writestr

            def interrupted(archive, name, content):
                if name == "metadata.json":
                    raise OSError("injected archive write failure")
                return original(archive, name, content)

            with patch.object(ZipFile, "writestr", interrupted), self.assertRaises(OSError):
                sample.capture(reader, target, telemetry_reader=poses)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_scene_records_a_warmed_warning_or_unknown_with_same_rgb(self):
        image = frame()
        telemetry = snapshot(components=(0.0,) * 6)
        empty = bytes(40 * 174)
        occupied = bytearray(empty)
        struct.pack_into("<10fffhhBB", occupied, 0, 0, 0, -10, 1, 0, 0, 0, 2, 2, 5, 4, 0, 0, 1, 0, 0)
        for name, direction, packets, expected, reads in (
            ("changed", False, [empty, bytes(occupied)], True, 2),
            ("empty", False, [empty, empty], None, 2),
            ("missing", False, [None, None], None, 2),
            ("reversing", True, [], None, 0),
            ("unknown-direction", None, [], None, 0),
        ):
            with self.subTest(name=name), TemporaryDirectory() as directory:
                target = Path(directory) / "scene.zip"
                traffic = game_traffic.GameTrafficReader()
                clock = [NOW]

                def advance(delay):
                    clock[0] += round(delay * 1e9)

                with (patch.object(traffic, "_read_stable", side_effect=packets) as mapping,
                      patch.object(game_traffic, "perf_counter_ns", side_effect=lambda: clock[0]),
                      patch.object(sample.time, "perf_counter_ns", side_effect=lambda: clock[0]),
                      patch.object(sample.time, "sleep", side_effect=advance)):
                    sample.capture(Mock(read=lambda: image), target,
                                   telemetry_reader=Mock(read=lambda: replace(telemetry, moving_backward=direction)),
                                   traffic_reader=traffic)
                self.assertEqual(mapping.call_count, reads)
                with ZipFile(target) as archive:
                    self.assertEqual(archive.read("frame.rgb"), image.rgb)
                    info = json.loads(archive.read("metadata.json"))
                self.assertIs(info["telemetry"]["moving_backward"], direction)
                evidence = info["traffic"]
                self.assertIs(evidence["possible_vehicle_ahead"], expected)
                self.assertEqual(evidence["local_read_finished_ns"], str(clock[0]) if reads else None)
                self.assertIsNone(evidence["provider_timestamp_ns"])
                self.assertIs(evidence["same_game_process_verified"], False)

    def test_slow_traffic_read_does_not_lend_a_warning_to_a_later_frame(self):
        clock = [NOW]
        images = [frame(), replace(frame(), timestamp_ns=NOW + 151_000_000, sequence=4)]
        poses = [snapshot(), replace(snapshot(), snapshot_timestamp_ns=images[1].timestamp_ns,
                                     placement_observed_ns=images[1].timestamp_ns)]

        def traffic_read(_pose):
            if clock[0] == NOW:
                clock[0] = images[1].timestamp_ns
                return True
            return None

        with (TemporaryDirectory() as directory, patch.object(sample.time, "sleep"),
              patch.object(sample.time, "perf_counter_ns", side_effect=lambda: clock[0])):
            target = Path(directory) / "scene.zip"
            result = sample.capture(Mock(read=Mock(side_effect=images)), target,
                                    telemetry_reader=Mock(read=Mock(side_effect=poses)),
                                    traffic_reader=Mock(possible_vehicle_ahead=traffic_read))
            self.assertEqual(result, 4)
            with ZipFile(target) as archive:
                info = json.loads(archive.read("metadata.json"))
            self.assertIsNone(info["traffic"]["possible_vehicle_ahead"])
            self.assertEqual(info["frame"]["perception_timestamp_ns"], str(images[1].timestamp_ns))

    def test_traffic_read_outside_pairing_window_or_deadline(self):
        traffic = Mock(possible_vehicle_ahead=Mock(return_value=True))
        with (TemporaryDirectory() as directory,
              patch.object(sample.time, "perf_counter_ns", side_effect=[NOW, NOW, NOW + 50_000_001, NOW + 50_000_001])):
            target = Path(directory) / "scene.zip"
            sample.capture(Mock(read=frame), target, telemetry_reader=Mock(read=snapshot), traffic_reader=traffic)
            with ZipFile(target) as archive:
                self.assertIsNone(json.loads(archive.read("metadata.json"))["traffic"]["possible_vehicle_ahead"])
            original = target.read_bytes()
            with patch.object(sample.time, "perf_counter_ns", return_value=NOW), self.assertRaises(FileExistsError):
                sample.capture(Mock(read=frame), target, telemetry_reader=Mock(read=snapshot), traffic_reader=traffic)
            self.assertEqual(original, target.read_bytes())
        with (TemporaryDirectory() as directory, patch.object(sample.time, "perf_counter_ns", return_value=NOW),
              patch.object(sample.time, "monotonic", side_effect=(0, 0, 0, 11))):
            target = Path(directory) / "scene.zip"
            with self.assertRaises(TimeoutError):
                sample.capture(Mock(read=frame), target, telemetry_reader=Mock(read=snapshot), traffic_reader=traffic)
            self.assertEqual(list(target.parent.iterdir()), [])

    def test_vehicle_and_signal_readers_warm_in_the_same_window(self):
        telemetry = snapshot()
        events = []
        first_reads = Barrier(2, timeout=1)

        def read(name):
            events.append(name)
            if events.count(name) == 1:
                first_reads.wait()
                return None
            return True

        with (patch.object(sample.time, "sleep") as sleep,
              patch.object(sample.time, "perf_counter_ns", return_value=NOW),
              patch.object(sample, "_save_scene") as saved):
            sample.capture(Mock(read=frame), Path("scene.zip"), telemetry_reader=Mock(read=lambda: telemetry),
                           traffic_reader=Mock(possible_vehicle_ahead=lambda p: read("vehicle")),
                           signal_reader=Mock(possible_red_ahead=lambda p: read("red")))
        self.assertCountEqual(events[:2], ["vehicle", "red"])
        self.assertCountEqual(events[2:], ["vehicle", "red"])
        self.assertEqual([call.args for call in sleep.call_args_list], [(0.025,), (0.025,)])
        metadata = saved.call_args.args[2]
        for key, flag in (("traffic", "possible_vehicle_ahead"), ("signals", "possible_red_ahead")):
            self.assertEqual(metadata[key], {flag: True, "local_read_finished_ns": str(NOW),
                                              "provider_timestamp_ns": None, "same_game_process_verified": False})

    def test_read_finishing_after_the_final_clock_check_is_unpaired(self):
        def observations(sources, *_args):
            return {
                key: {field: True, "local_read_finished_ns": str(NOW + offset),
                      "provider_timestamp_ns": None, "same_game_process_verified": False}
                for (key, field, _read), offset in zip(sources, (1, 3))
            }

        with (patch.object(sample, "_game_observations", side_effect=observations),
              patch.object(sample.time, "perf_counter_ns", side_effect=(NOW, NOW + 2)),
              patch.object(sample, "_save_scene") as saved):
            sample.capture(Mock(read=frame), Path("scene.zip"), telemetry_reader=Mock(read=snapshot),
                           traffic_reader=Mock(), signal_reader=Mock())
        metadata = saved.call_args.args[2]
        self.assertIs(metadata["traffic"]["possible_vehicle_ahead"], True)
        self.assertEqual(metadata["traffic"]["local_read_finished_ns"], str(NOW + 1))
        self.assertIsNone(metadata["signals"]["possible_red_ahead"])
        self.assertIsNone(metadata["signals"]["local_read_finished_ns"])

    def test_stalled_reader_cannot_block_the_scene_or_other_readers_retry(self):
        for stalled in ("signals", "traffic", "signals-only"):
            with self.subTest(stalled=stalled):
                release, timed_out = Event(), Event()
                workers = []
                healthy = Mock(side_effect=(None, True))

                def hold(pose):
                    workers.append(current_thread())
                    if not release.wait(1):
                        timed_out.set()
                    return True

                red = healthy if stalled == "traffic" else hold
                vehicle = None if stalled == "signals-only" else Mock(
                    possible_vehicle_ahead=hold if stalled == "traffic" else healthy)
                try:
                    with (patch.object(sample.time, "perf_counter_ns", return_value=NOW),
                          patch.object(sample, "_save_scene") as saved):
                        sample.capture(Mock(read=frame), Path("scene.zip"), telemetry_reader=Mock(read=snapshot),
                                       signal_reader=Mock(possible_red_ahead=red), traffic_reader=vehicle)
                finally:
                    release.set()
                    for worker in workers:
                        worker.join(1)
                self.assertEqual(len(workers), 1)
                self.assertFalse(workers[0].is_alive())
                self.assertFalse(timed_out.is_set())
                _, rgb, metadata = saved.call_args.args
                self.assertEqual(rgb, frame().rgb)
                self.assertIs(metadata["signals"]["possible_red_ahead"], True if stalled == "traffic" else None)
                if vehicle is not None:
                    self.assertIs(metadata["traffic"]["possible_vehicle_ahead"], True if stalled == "signals" else None)

    def test_signal_optional_failure_and_reverse_keep_valid_rgb_and_other_warning(self):
        for direction, failed in ((False, "traffic"), (False, "signals"), (True, ""), (None, "")):
            with self.subTest(direction=direction, failed=failed):
                vehicle = Mock(side_effect=OSError("missing traffic") if failed == "traffic" else None,
                               return_value=True)
                red = Mock(side_effect=OSError("missing signals") if failed == "signals" else None,
                           return_value=True)
                with (patch.object(sample.time, "sleep"), patch.object(sample.time, "perf_counter_ns", return_value=NOW),
                      patch.object(sample, "_save_scene") as saved):
                    sample.capture(Mock(read=frame), Path("scene.zip"),
                                   telemetry_reader=Mock(read=lambda: replace(snapshot(), moving_backward=direction)),
                                   traffic_reader=Mock(possible_vehicle_ahead=vehicle),
                                   signal_reader=Mock(possible_red_ahead=red))
                _, rgb, meta = saved.call_args.args
                self.assertEqual(rgb, frame().rgb)
                self.assertIs(meta["signals"]["possible_red_ahead"], True if direction is False and failed != "signals" else None)
                self.assertIs(meta["traffic"]["possible_vehicle_ahead"], True if direction is False and failed != "traffic" else None)
                if direction is not False:
                    vehicle.assert_not_called()
                    red.assert_not_called()

    def test_signal_only_respects_common_time_window_and_scene_option(self):
        for elapsed, expected in ((50_000_000, True), (50_000_001, None)):
            with self.subTest(elapsed=elapsed), patch.object(sample, "_save_scene") as saved, \
                    patch.object(sample.time, "perf_counter_ns", side_effect=[NOW, NOW, NOW + elapsed, NOW + elapsed]):
                sample.capture(Mock(read=frame), Path("scene.zip"), telemetry_reader=Mock(read=snapshot),
                               signal_reader=Mock(possible_red_ahead=Mock(return_value=True)))
                meta = saved.call_args.args[2]
                self.assertNotIn("traffic", meta)
                self.assertIs(meta["signals"]["possible_red_ahead"], expected)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as failure:
            sample.main(["target.zip", "--with-signals"])
        self.assertEqual(failure.exception.code, 2)
