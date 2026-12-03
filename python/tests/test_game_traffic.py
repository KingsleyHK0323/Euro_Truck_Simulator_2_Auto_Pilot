"""Check optional simulator traffic observations and their uncertainty.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_traffic_reader
"""

import ctypes
import math
import mmap
import struct
import sys
import unittest
import uuid
from unittest.mock import Mock, patch

from ets2ap import game_traffic
from ets2ap.telemetry import WorldPlacement


_POSE = WorldPlacement(10.0, 5.0, -20.0, 0.0, 0.0, 0.0)
_AHEAD = (10.0, 6.0, -30.0)
_RECORD_SIZE = 174
_EMPTY = bytes(39 * _RECORD_SIZE)


def _body(center):
    return struct.pack("<10f", *center, 1, 0, 0, 0, 2.2, 2.5, 6)


def _sample(center, *, trailers=(), speed=4.0, index=0):
    packet = bytearray(_EMPTY)
    offset = index * _RECORD_SIZE
    record = _body(center) + struct.pack("<ffhhBB", speed, 0, len(trailers), 1, 0, 0)
    record += b"".join(_body(trailer) for trailer in trailers)
    packet[offset:offset + len(record)] = record
    return bytes(packet)


class GameTrafficChecks(unittest.TestCase):
    def setUp(self):
        self.reader = game_traffic.GameTrafficReader()

    def observe(self, data, stamp, pose=_POSE):
        with (patch.object(self.reader, "_read_stable", return_value=data),
              patch.object(game_traffic, "perf_counter_ns", return_value=stamp)):
            return self.reader.possible_vehicle_ahead(pose)

    def test_single_snapshot_and_stationary_mapping_are_unknown(self):
        occupied = _sample(_AHEAD)
        self.assertIsNone(self.observe(occupied, 10))
        self.assertIsNone(self.observe(occupied, 20))
        self.assertIs(self.observe(_sample(_AHEAD, speed=0), 30), True)
        self.assertIs(self.observe(_sample(_AHEAD, speed=0), 150_000_030), True)
        self.assertIsNone(self.observe(_sample(_AHEAD, speed=0), 150_000_031))

    def test_other_actor_can_change_while_front_actor_remains_stationary(self):
        first = bytearray(_sample(_AHEAD, speed=0))
        second = _sample((40, 5, -60), index=1)
        first[_RECORD_SIZE:2 * _RECORD_SIZE] = second[_RECORD_SIZE:2 * _RECORD_SIZE]
        self.assertIsNone(self.observe(bytes(first), 10))
        struct.pack_into("<f", first, _RECORD_SIZE + 8, -61)
        self.assertIs(self.observe(bytes(first), 20), True)
        self.assertIsNone(self.observe(_EMPTY, 30))

    def test_missing_unstable_malformed_or_reopened_source_requires_a_new_change(self):
        occupied = _sample(_AHEAD)
        for lost in (None, _EMPTY[:-1], _EMPTY + b"\0", _sample((math.nan, 5, -30))):
            with self.subTest(lost_length=None if lost is None else len(lost)):
                self.reader = game_traffic.GameTrafficReader()
                self.assertIsNone(self.observe(_EMPTY, 100))
                self.assertIs(self.observe(occupied, 110), True)
                self.assertIsNone(self.observe(lost, 120))
                self.assertIsNone(self.observe(occupied, 130))
                self.assertIsNone(self.observe(occupied, 140))
        self.assertIsNone(self.observe(_sample(_AHEAD, speed=1), 150_000_141))
        self.assertIsNone(self.observe(_sample(_AHEAD, speed=2), 90))

    def test_truck_axes_and_spatial_boundaries(self):
        cases = (
            (0, (10, 6, -60), True),            # North, end of the warning strip
            (math.pi / 2, (0, 5, -20), True),  # West
            (math.pi, (10, 5, -10), True),      # South
            (3 * math.pi / 2, (20, 5, -20), True),  # East
            (0, (13.5, 5, -30), None),         # Adjacent lane
            (0, (10, 5, -19), None),           # Behind
            (0, (10, 12, -30), None),          # Overpass
            (0, (10, 5, -61), None),           # Beyond the observed strip
            (0, (10, 5, -20), None),           # Own position
        )
        for heading, center, expected in cases:
            with self.subTest(heading=heading, center=center):
                self.reader = game_traffic.GameTrafficReader()
                pose = WorldPlacement(10, 5, -20, heading, 0, 0)
                self.assertIsNone(self.observe(_EMPTY, 10, pose))
                self.assertIs(self.observe(_sample(center), 20, pose), expected)

    def test_counted_trailer_and_last_supported_record(self):
        other = (20, 6, -40)
        trailers = (other, other, _AHEAD)
        packet = bytearray(_sample(other, trailers=trailers, index=38))
        self.assertIsNone(self.observe(_EMPTY, 10))
        self.assertIs(self.observe(bytes(packet), 20), True)
        struct.pack_into("<h", packet, 38 * _RECORD_SIZE + 48, 2)
        self.assertIsNone(self.observe(bytes(packet), 30))
        struct.pack_into("<h", packet, 38 * _RECORD_SIZE + 48, 4)
        self.assertIsNone(self.observe(bytes(packet), 40))

    def test_malformed_body_or_flag_rejects_a_mixed_sample(self):
        for offset, encoding, value in ((0, "<f", math.inf), (12, "<f", 0),
                                        (28, "<f", -1), (40, "<f", math.nan),
                                        (50, "<h", -1), (52, "<B", 9)):
            with self.subTest(offset=offset):
                packet = bytearray(_sample(_AHEAD))
                packet[_RECORD_SIZE:2 * _RECORD_SIZE] = packet[:_RECORD_SIZE]
                struct.pack_into(encoding, packet, _RECORD_SIZE + offset, value)
                self.assertIsNone(self.observe(_EMPTY, 10))
                self.assertIsNone(self.observe(bytes(packet), 20))

    def test_invalid_pose_clears_the_baseline(self):
        for pose in (None, WorldPlacement(10**1000, 0, 0, 0, 0, 0),
                     WorldPlacement(0, 0, 0, math.tau, 0, 0),
                     WorldPlacement(0, 0, 0, math.nan, 0, 0)):
            self.assertIsNone(self.observe(_EMPTY, 10))
            self.assertIsNone(self.observe(_sample(_AHEAD), 20, pose))
            self.assertIsNone(self.observe(_sample(_AHEAD), 30))

    def test_win32_unmaps_and_closes_on_read_failure_or_different_copies(self):
        api = Mock()
        self.reader._kernel = api
        api.OpenFileMappingW.return_value = 90
        api.MapViewOfFile.return_value = 100
        for reads in ([b"x", b"y"], OSError("unavailable")):
            with self.subTest(reads=reads):
                api.reset_mock()
                with (patch.object(game_traffic.sys, "platform", "win32"),
                      patch.object(ctypes, "string_at", side_effect=reads)):
                    self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))
                api.OpenFileMappingW.assert_called_once_with(4, False, r"Local\ETS2LATraffic")
                api.MapViewOfFile.assert_called_once_with(90, 4, 0, 0, 6960)
                api.UnmapViewOfFile.assert_called_once_with(100)
                api.CloseHandle.assert_called_once_with(90)

    def test_failure_to_open_or_map(self):
        api = Mock()
        self.reader._kernel = api
        with patch.object(game_traffic.sys, "platform", "win32"):
            api.OpenFileMappingW.return_value = None
            self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))
            api.MapViewOfFile.assert_not_called()
            api.CloseHandle.assert_not_called()
            api.OpenFileMappingW.return_value = 90
            api.MapViewOfFile.return_value = None
            self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))
            api.UnmapViewOfFile.assert_not_called()
            api.CloseHandle.assert_called_once_with(90)

    @unittest.skipUnless(sys.platform == "win32", "Windows named memory sections")
    def test_existing_private_test_mapping_disappears_with_its_producer(self):
        name = "Local\\ETS2AP_test_traffic_" + uuid.uuid4().hex
        with (patch.object(game_traffic, "_MAPPING_NAME", name),
              patch.object(game_traffic, "perf_counter_ns", side_effect=(10, 20))):
            self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))
            with mmap.mmap(-1, 6960, tagname=name) as producer:
                self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))
                producer.write(_sample(_AHEAD))
                self.assertIs(self.reader.possible_vehicle_ahead(_POSE), True)
            self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))
