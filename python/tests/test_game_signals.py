"""Public signal-exchange and per-light warning checks for the ETS2 simulator.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_traffic_reader
Edited by: OpenAI-Codex_game_signal
Edited by: OpenAI-Codex
"""

import math
import mmap
import struct
import sys
import unittest
import uuid
from unittest.mock import patch

from ets2ap import game_signals
from ets2ap.telemetry import WorldPlacement


_POSE = WorldPlacement(522, 5, -1034, 0, 0, 0)


def _record(*, position=(10, 9, -30), sectors=(1, -2), rotation=(1, 0, 0, 0),
            kind=1, remaining=10, state=2, lamp_id=0):
    data = bytearray(48)
    struct.pack_into("<fff", data, 0, *position)
    struct.pack_into("<hh", data, 12, *sectors)
    struct.pack_into("<ffff", data, 16, *rotation)
    struct.pack_into("<ifii", data, 32, kind, remaining, state, lamp_id)
    return bytes(data)


def _payload(*records):
    return b"".join(records).ljust(1920, b"\x00")


class GameSignalChecks(unittest.TestCase):
    def setUp(self):
        self.reader = game_signals.GameSignalReader()

    def observe(self, data, now, pose=_POSE):
        with (patch.object(self.reader, "_copy_mapping", return_value=data) as read,
              patch.object(game_signals, "perf_counter_ns", return_value=now)):
            result = self.reader.possible_red_ahead(pose)
            if pose is _POSE:
                read.assert_called_once_with(r"Local\ETS2LASemaphore", 1920)
            return result

    def test_only_a_known_state_transition_or_same_red_countdown_produces_a_warning(self):
        for previous, current, expected in ((8, 2, True), (1, 2, True), (4, 2, True),
                                             (17, 2, None), (2, 1, None), (2, 4, None),
                                             (2, 8, None), (2, 0, None), (2, 32, None)):
            with self.subTest(previous=previous, current=current):
                self.reader.reset()
                self.assertIsNone(self.observe(_payload(_record(state=previous)), 100))
                self.assertIs(self.observe(_payload(_record(state=current)), 110), expected)
        self.reader.reset()
        self.assertIsNone(self.observe(_payload(_record()), 200))
        self.assertIsNone(self.observe(_payload(_record()), 210))
        self.assertIs(self.observe(_payload(_record(remaining=9)), 220), True)
        self.assertIsNone(self.observe(_payload(_record(remaining=12)), 230))
        self.assertIsNone(self.observe(_payload(_record(remaining=12)), 240))

    def test_other_lights_reordering_or_duplicates_do_not_renew_target_red(self):
        target = _record(remaining=8)
        other = _record(position=(-100, 5, -30), state=2, remaining=5)
        self.assertIsNone(self.observe(_payload(other, _record(state=8)), 100))
        self.assertIs(self.observe(_payload(target, other), 110), True)
        other = _record(position=(-100, 5, -30), state=2, remaining=4)
        self.assertIs(self.observe(_payload(other, target), 150_000_110), True)
        self.assertIsNone(self.observe(_payload(other, target), 150_000_111))
        self.assertIsNone(self.observe(_payload(target, _record(remaining=7), other), 150_000_112))
        self.assertIsNone(self.observe(_payload(_record(remaining=6), other), 150_000_113))
        self.assertIs(self.observe(_payload(_record(remaining=5), other), 150_000_114), True)

    def test_agreeing_copies_track_their_shared_phase_and_countdown(self):
        green = _record(state=8)
        red = _record()
        tick = _record(remaining=9)
        other = _record(position=(-100, 5, -30))
        self.assertIsNone(self.observe(_payload(green, other, green), 100))
        self.assertIs(self.observe(_payload(red, red, other), 110), True)
        self.assertIs(self.observe(_payload(other, tick, tick), 120), True)
        self.assertIs(self.observe(_payload(tick, other, tick), 150_000_120), True)
        self.assertIsNone(self.observe(_payload(tick, other, tick), 150_000_121))

    def test_changed_copy_count_or_any_disagreement_requires_new_evidence(self):
        green = _record(state=8)
        red = _record()
        tick = _record(remaining=9)
        self.assertIsNone(self.observe(_payload(green), 10))
        self.assertIsNone(self.observe(_payload(red, red), 20))
        self.assertIsNone(self.observe(_payload(red, red), 30))
        self.assertIs(self.observe(_payload(tick, tick), 40), True)
        self.assertIsNone(self.observe(_payload(_record(remaining=8)), 50))
        for difference in (dict(state=8), dict(remaining=8), dict(lamp_id=1),
                           dict(rotation=(0, 0, 1, 0)), dict(remaining=math.nan)):
            for records in ((red, red, _record(**difference)), (_record(**difference), red, red)):
                with self.subTest(difference=difference, records=records):
                    self.reader.reset()
                    self.assertIsNone(self.observe(_payload(green, green, green), 10))
                    self.assertIsNone(self.observe(_payload(*records), 20))
                    self.assertIsNone(self.observe(_payload(red, red, red), 30))

    def test_replacement_identity_orientation_or_location_requires_warmup(self):
        for changes in (dict(lamp_id=1), dict(position=(10.5, 9, -30)),
                        dict(rotation=(0, 0, 1, 0))):
            with self.subTest(changes=changes):
                self.reader.reset()
                self.assertIsNone(self.observe(_payload(_record(state=8)), 10))
                self.assertIs(self.observe(_payload(_record(state=2)), 20), True)
                self.assertIsNone(self.observe(_payload(_record(remaining=3, **changes)), 30))
                self.assertIs(self.observe(_payload(_record(remaining=2, **changes)), 40), True)

    def test_actual_sector_coordinates_heading_and_straight_warning_boundaries(self):
        for x, y, z, heading, expected in (
            (16, 13, -50, 0, True), (4, 4, -11, 0, True),  # 40 m ahead, +6 m, +8 m
            (16.01, 9, -30, 0, None), (10, 13.01, -30, 0, None),
            (10, 3.99, -30, 0, None), (10, 9, -50.01, 0, None),
            (10, 9, -10, 0, None), (10, 9, -5, 0, None),
            (-10, 9, -10, math.pi / 2, True), (10, 9, 10, math.pi, True),
            (30, 9, -10, math.pi * 1.5, True),
        ):
            with self.subTest(x=x, y=y, z=z, heading=heading):
                self.reader.reset()
                pose = WorldPlacement(522, 5, -1034, heading, 0, 0)
                position = (x, y, z)
                self.assertIsNone(self.observe(_payload(_record(position=position)), 10, pose))
                self.assertIs(self.observe(_payload(_record(position=position, remaining=7)), 20, pose), expected)

    def test_equivalent_quaternion_sign_preserves_identity_without_refreshing_red(self):
        for rotation in ((0.5, 0.5, -0.5, 0.5), (0, 0, 1, 0)):
            with self.subTest(rotation=rotation):
                opposite = tuple(-value for value in rotation)
                self.reader.reset()
                self.assertIsNone(self.observe(_payload(_record(state=8, rotation=rotation)), 10))
                self.assertIs(self.observe(_payload(_record(rotation=opposite)), 20), True)
                self.assertIs(self.observe(_payload(_record(rotation=rotation, remaining=9)), 30), True)
                self.assertIs(self.observe(_payload(_record(rotation=opposite, remaining=9)), 150_000_030), True)
                self.assertIsNone(self.observe(_payload(_record(rotation=rotation, remaining=9)), 150_000_031))
                self.reader.reset()
                self.assertIsNone(self.observe(_payload(_record(rotation=rotation)), 10))
                self.assertIsNone(self.observe(_payload(_record(rotation=opposite)), 20))

    def test_malformed_lamp_at_known_position_only_invalidates_its_own_history(self):
        remote = (30, 9, -30)
        for bad in (dict(remaining=math.nan), dict(remaining=-1), dict(rotation=(math.inf, 0, 0, 0)),
                    dict(rotation=(0, 0, 0, 0))):
            with self.subTest(bad=bad):
                self.reader.reset()
                self.assertIsNone(self.observe(_payload(_record(state=8), _record(position=remote)), 10))
                self.assertIs(self.observe(_payload(_record(position=remote, **bad), _record()), 20), True)
                self.assertIsNone(self.observe(_payload(_record(remaining=8), _record(**bad)), 30))
                self.assertIsNone(self.observe(_payload(_record(remaining=7)), 40))
                self.assertIs(self.observe(_payload(_record(remaining=6)), 50), True)
                self.assertIsNone(self.observe(_payload(_record(**bad), _record(remaining=5)), 60))
                self.assertIsNone(self.observe(_payload(_record(remaining=4)), 70))

    def test_unlocatable_signal_record_invalidates_the_whole_snapshot(self):
        self.assertIsNone(self.observe(_payload(_record(state=8)), 10))
        self.assertIs(self.observe(_payload(_record()), 20), True)
        unknown_position = _record(position=(math.nan, 9, -30))
        self.assertIsNone(self.observe(_payload(_record(remaining=9), unknown_position), 30))
        self.assertIsNone(self.observe(_payload(_record(remaining=8)), 40))
        self.assertIs(self.observe(_payload(_record(remaining=7)), 50), True)

    def test_invalid_missing_or_empty_source_and_gate_never_assert_red(self):
        for lost in (None, bytes(1919), bytes(1921), bytes(1920),
                     _payload(_record(position=(math.nan, 9, -30))),
                     _payload(_record(remaining=math.inf)), _payload(_record(remaining=-1)),
                     _payload(_record(rotation=(0, 0, 0, 0))),
                     _payload(_record(kind=2, state=2)), _payload(_record(kind=9, state=2))):
            with self.subTest(size=None if lost is None else len(lost)):
                self.reader.reset()
                self.assertIsNone(self.observe(_payload(_record(state=8)), 10))
                self.assertIs(self.observe(_payload(_record()), 20), True)
                self.assertIsNone(self.observe(lost, 30))
                self.assertIsNone(self.observe(_payload(_record(remaining=2)), 40))

    def test_loss_of_pose_clock_regression_and_long_sample_gap_restart_tracking(self):
        self.assertIsNone(self.observe(_payload(_record()), 100))
        self.assertIs(self.observe(_payload(_record(remaining=9)), 120), True)
        self.assertIsNone(self.observe(_payload(_record(remaining=8)), 110))
        self.assertIsNone(self.observe(_payload(_record(remaining=7)), 150_000_111))
        self.assertIsNone(self.observe(_payload(_record(remaining=6)), 150_000_112, None))
        self.assertIsNone(self.observe(_payload(_record(remaining=5)), 150_000_113))
        self.assertIs(self.observe(_payload(_record(remaining=4)), 150_000_114), True)
        with patch.object(self.reader, "_copy_mapping", side_effect=AssertionError("unexpected read")):
            self.reader.reset()
        self.assertIsNone(self.observe(_payload(_record(remaining=3)), 150_000_115))

    @unittest.skipUnless(sys.platform == "win32", "Windows named memory sections")
    def test_windows_private_mapping_reopens_and_last_slot_is_read(self):
        name = "Local\\ETS2AP_test_signals_" + uuid.uuid4().hex
        with (patch.object(game_signals, "_MAPPING_NAME", name),
              patch.object(game_signals, "perf_counter_ns", side_effect=(10, 20, 30))):
            self.assertIsNone(self.reader.possible_red_ahead(_POSE))
            with mmap.mmap(-1, 1920, tagname=name) as producer:
                producer[-48:] = _record(state=8)
                self.assertIsNone(self.reader.possible_red_ahead(_POSE))
                producer[-48:] = _record()
                self.assertIs(self.reader.possible_red_ahead(_POSE), True)
            self.assertIsNone(self.reader.possible_red_ahead(_POSE))
            with mmap.mmap(-1, 1920, tagname=name) as replacement:
                replacement[-48:] = _record(remaining=3)
                self.assertIsNone(self.reader.possible_red_ahead(_POSE))
