"""Check optional simulator traffic observations and their uncertainty.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_traffic_reader
Edited by: OpenAI-Codex_traffic_footprint
Edited by: OpenAI-Codex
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
_EMPTY = bytes(40 * _RECORD_SIZE)


def _body(center):
    return struct.pack("<10f", *center, 1, 0, 0, 0, 2.2, 2.5, 6)


def _sample(center, *, trailers=(), speed=4.0, index=0):
    packet = bytearray(_EMPTY)
    offset = index * _RECORD_SIZE
    record = _body(center) + struct.pack("<ffhhBB", speed, 0, len(trailers), 1, 0, 0)
    record += b"".join(_body(trailer) for trailer in trailers)
    packet[offset:offset + len(record)] = record
    return bytes(packet)


def _oriented(sample, rotation, size, *, body_offset=0):
    packet = bytearray(sample)
    struct.pack_into("<7f", packet, body_offset + 12, *rotation, *size)
    return bytes(packet)


class GameTrafficChecks(unittest.TestCase):
    def setUp(self):
        self.reader = game_traffic.GameTrafficReader()

    def observe(self, data, stamp, pose=_POSE):
        with (patch.object(self.reader, "_read_stable", return_value=data),
              patch.object(game_traffic, "perf_counter_ns", return_value=stamp)):
            return self.reader.possible_vehicle_ahead(pose)

    def assert_fresh_warning(self, sample, expected, pose=_POSE):
        self.reader = game_traffic.GameTrafficReader()
        self.assertIsNone(self.observe(_EMPTY, 10, pose))
        self.assertIs(self.observe(sample, 20, pose), expected)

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
            (0, (10, 5, -19), True),           # The center is behind, but the body extends ahead.
            (0, (10, 5, -16), None),           # Whole body behind
            (0, (10, 12, -30), None),          # Overpass
            (0, (10, 5, -61), True),           # Rear of this body enters the far end.
            (0, (10, 5, -64), None),           # Whole body past the far end
            (0, (10, 5, -20), True),           # Reported body straddles the beginning of the strip.
        )
        for heading, center, expected in cases:
            with self.subTest(heading=heading, center=center):
                pose = WorldPlacement(10, 5, -20, heading, 0, 0)
                self.assert_fresh_warning(_sample(center), expected, pose)

    def test_crossing_body_parallel_lane_and_quaternion_sign(self):
        q = math.sqrt(0.5)
        center = (16, 5, -35)
        size = (2, 3, 12)
        for rotation, expected in (((q, 0, q, 0), True), ((-q, 0, -q, 0), True),
                                   ((q * 0.999, 0, q * 0.999, 0), True),
                                   ((1, 0, 0, 0), None)):
            with self.subTest(rotation=rotation):
                self.assert_fresh_warning(_oriented(_sample(center), rotation, size), expected)
        west = WorldPlacement(10, 5, -20, math.pi / 2, 0, 0)
        self.assert_fresh_warning(_oriented(_sample((-5, 5, -26)), (1, 0, 0, 0), size), True, west)
        self.assert_fresh_warning(_oriented(_sample((-5, 5, -26)), (q, 0, q, 0), size), None, west)

    def test_touching_faces_and_corner_do_not_add_warnings(self):
        identity = (1, 0, 0, 0)
        size = (2, 2, 6)
        for center, expected in (((12.5, 5, -35), None), ((12.49, 5, -35), True),
                                 ((10, 5, -63), None), ((10, 5, -62.99), True),
                                 ((10, 5, -17), None), ((10, 5, -17.01), True),
                                 ((10, 9, -35), None), ((10, 8.99, -35), True),
                                 ((12.5, 9, -63), None)):
            with self.subTest(center=center):
                self.assert_fresh_warning(_oriented(_sample(center), identity, size), expected)

    def test_yaw_at_corner_and_pitched_body_above_strip(self):
        c, s = math.cos(math.pi / 8), math.sin(math.pi / 8)
        size = (2, 2, 12)
        # Both footprints reach the lateral and forward limits separately.
        # Only one points through their common corner.
        corner = _sample((14, 5, -62))
        self.assert_fresh_warning(_oriented(corner, (c, 0, s, 0), size), None)
        self.assert_fresh_warning(_oriented(corner, (c, 0, -s, 0), size), True)
        above = _sample((10, 10, -30))
        self.assert_fresh_warning(_oriented(above, (1, 0, 0, 0), size), None)
        self.assert_fresh_warning(_oriented(above, (c, s, 0, 0), size), True)
        # Roll brings a wide object's local width down into the same level strip.
        q = math.sqrt(0.5)
        self.assert_fresh_warning(_oriented(above, (q, 0, 0, q), (8, 2, 4)), True)

    def test_counted_and_standalone_trailers_use_their_own_orientation(self):
        q = math.sqrt(0.5)
        rotation, size = (q, 0, q, 0), (2, 3, 12)
        crossing, lead = (16, 5, -35), (30, 5, -40)
        with_trailer = _oriented(_sample(lead, trailers=(crossing,)), rotation, size, body_offset=54)
        self.assert_fresh_warning(with_trailer, True)
        uncounted = bytearray(with_trailer)
        struct.pack_into("<h", uncounted, 48, 0)
        self.assert_fresh_warning(bytes(uncounted), None)
        standalone = bytearray(_oriented(_sample(crossing), rotation, size))
        standalone[53] = 1
        self.assert_fresh_warning(bytes(standalone), True)

    def test_skew_edges_separate_boxes_even_when_all_six_face_intervals_overlap(self):
        k = 1 / math.sqrt(3)
        rotation, size = (k, k, k, 0), (2, 2, 12)
        # In the right + up direction the strip reaches 1.5 + 3 = 4.5 m.
        # The vehicle's long axis contributes zero along that diagonal; its two
        # short half-axes contribute one metre each, so its nearest point is at 5.
        self.assert_fresh_warning(_oriented(_sample((13, 9, -56)), rotation, size), None)
        self.assert_fresh_warning(_oriented(_sample((12, 9, -56)), rotation, size), True)

    def test_oversize_body_keeps_only_the_direct_center_warning(self):
        identity = (1, 0, 0, 0)
        self.assert_fresh_warning(_oriented(_sample((20, 5, -35)), identity, (40, 2, 6)), True)
        self.assert_fresh_warning(_oriented(_sample((20, 5, -35)), identity, (41, 2, 6)), None)
        self.assert_fresh_warning(_oriented(_sample(_AHEAD), identity, (41, 2, 6)), True)
        self.assert_fresh_warning(_oriented(_sample(_AHEAD), identity, (0, 2, 6)), None)

    def test_counted_trailer_and_last_supported_record(self):
        other = (20, 6, -40)
        trailers = (other, other, _AHEAD)
        packet = bytearray(_sample(other, trailers=trailers, index=39))
        self.assertIsNone(self.observe(_EMPTY, 10))
        self.assertIs(self.observe(bytes(packet), 20), True)
        struct.pack_into("<h", packet, 39 * _RECORD_SIZE + 48, 2)
        self.assertIsNone(self.observe(bytes(packet), 30))
        struct.pack_into("<h", packet, 39 * _RECORD_SIZE + 48, 4)
        self.assertIsNone(self.observe(bytes(packet), 40))

    @unittest.skipUnless(sys.platform == "win32", "Windows named memory sections")
    def test_last_published_vehicle_is_visible_when_the_first_39_do_not_change(self):
        prefix = bytearray()
        for slot in range(39):
            # All 39 vehicles are closer than the target and outside the forward strip.
            row = bytearray(_sample((21 + slot / 16, 6, -25), speed=0)[:_RECORD_SIZE])
            struct.pack_into("<h", row, 50, slot + 1)
            prefix.extend(row)
        lead = bytearray(_sample((10, 6, -52), speed=0)[:_RECORD_SIZE])
        struct.pack_into("<h", lead, 50, 40)
        name = "Local\\ETS2AP_last_traffic_" + uuid.uuid4().hex
        with (patch.object(game_traffic, "_MAPPING_NAME", name),
              patch.object(game_traffic, "perf_counter_ns", side_effect=(10, 20, 150_000_020, 150_000_021, 150_000_022)),
              mmap.mmap(-1, 6960, tagname=name) as publisher):
            publisher[:] = prefix + bytes(_RECORD_SIZE)
            self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))
            publisher[-_RECORD_SIZE:] = lead
            self.assertIs(self.reader.possible_vehicle_ahead(_POSE), True)
            self.assertIs(self.reader.possible_vehicle_ahead(_POSE), True)
            self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))
            publisher[-_RECORD_SIZE:] = bytes(_RECORD_SIZE)
            self.assertIsNone(self.reader.possible_vehicle_ahead(_POSE))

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
