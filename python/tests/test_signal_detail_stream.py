"""Checks for the optional same-frame traffic-light crop and its Windows mapping.

Edited by: OpenAI-Codex_Responsible: Source_Code
Edited by: OpenAI-Codex_traffic_reader
"""

import ctypes
import itertools
import mmap
import struct
import sys
import unittest
import uuid
from dataclasses import replace
from unittest.mock import Mock, patch

from ets2ap import perception
from ets2ap.perception_protocol import (
    EXTENDED_PACKET_SIZE, FrameFlags, MAX_PACKET_SIZE, PIXEL_BYTES, SIGNAL_DETAIL_BYTES,
    SIGNAL_DETAIL_HEIGHT, SIGNAL_DETAIL_WIDTH, decode_frame, encode_frame,
)


STAMP = 1_000_000_000
FLAGS = FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED
BASE_RGB = bytes(PIXEL_BYTES)
DETAIL = bytes(737279) + b"\xff"
TAIL = struct.Struct("<4sHHQQHHI")


def base(sequence=2, stamp=STAMP):
    return encode_frame(sequence, stamp, BASE_RGB, flags=FLAGS)


def header(sequence=2, stamp=STAMP):
    return TAIL.pack(b"E2SD", 1, 0, sequence, stamp, 768, 320, 737280)


class SignalDetailProtocolTests(unittest.TestCase):
    def test_short_or_unreadable_region_is_rejected_before_reading_even_the_sequence(self):
        reader = perception.PerceptionReader.__new__(perception.PerceptionReader)
        api = reader._kernel32 = Mock()
        api.OpenFileMappingW.return_value = 1
        backing = ctypes.create_string_buffer(base())
        view = ctypes.addressof(backing)
        for fallback in (False, True):
            for extent, state, protection, query_ok in (
                    (0, perception.MEM_COMMIT, 2, True),
                    (MAX_PACKET_SIZE - 1, perception.MEM_COMMIT, 2, True),
                    (MAX_PACKET_SIZE, 0x2000, 2, True),
                    (MAX_PACKET_SIZE, perception.MEM_COMMIT, 1, True),
                    (MAX_PACKET_SIZE, perception.MEM_COMMIT, 2 | perception.PAGE_GUARD, True),
                    (MAX_PACKET_SIZE, perception.MEM_COMMIT, 2, False)):
                with self.subTest(fallback=fallback, extent=extent, state=state, protection=protection, query_ok=query_ok):
                    def query(address, target, size):
                        info = ctypes.cast(target, ctypes.POINTER(perception._MemoryRegion)).contents
                        info.base, info.size, info.state = address, extent, state
                        info.type, info.protect = perception.MEM_MAPPED, protection
                        return size if query_ok else 0

                    api.reset_mock()
                    api.MapViewOfFile.side_effect = (None, view) if fallback else (view,)
                    api.VirtualQuery.side_effect = query
                    with (patch.object(perception.ctypes, "c_uint64") as sequence,
                          patch.object(perception.ctypes, "string_at") as copy):
                        self.assertIsNone(reader.read())
                    sequence.from_address.assert_not_called()
                    copy.assert_not_called()
                    api.VirtualQuery.assert_called_once()
                    api.UnmapViewOfFile.assert_called_once_with(view)
                    api.CloseHandle.assert_called_once_with(1)

    def test_extensions_are_optional_and_bound_to_the_unmodified_base(self):
        parent = base()
        self.assertEqual((len(parent), MAX_PACKET_SIZE, TAIL.size), (43264, 43264, 32))
        self.assertEqual((SIGNAL_DETAIL_WIDTH, SIGNAL_DETAIL_HEIGHT, SIGNAL_DETAIL_BYTES), (768, 320, 737280))
        self.assertEqual(EXTENDED_PACKET_SIZE, 780576)
        frame = decode_frame(parent, now_ns=STAMP)
        self.assertIsNone(frame.signal_detail)
        self.assertEqual(decode_frame(parent + header() + DETAIL, now_ns=STAMP), replace(frame, signal_detail=DETAIL))
        for tail in (b"\x00", bytes(32 + len(DETAIL)), header()[:-1], header() + DETAIL[:-1],
                     header() + DETAIL + b"\x00", header(4) + DETAIL, header(stamp=STAMP - 1) + DETAIL):
            with self.subTest(length=len(tail)):
                self.assertEqual(decode_frame(parent + tail, now_ns=STAMP), frame)
        for offset in (0, 4, 6, 24, 26, 28):
            changed = bytearray(header())
            changed[offset] ^= 1
            with self.subTest(field_offset=offset):
                self.assertEqual(decode_frame(parent + changed + DETAIL, now_ns=STAMP), frame)
        odd = decode_frame(base(1) + header(1) + DETAIL, now_ns=STAMP)
        self.assertIsNone(odd.signal_detail)
        for flags in (FrameFlags.FRAME_VALID, FrameFlags.GAME_FOCUSED):
            parent = encode_frame(2, STAMP, BASE_RGB, flags=flags)
            self.assertEqual(decode_frame(parent + header() + DETAIL, now_ns=STAMP), decode_frame(parent, now_ns=STAMP))
        parent = base()
        with self.assertRaises(ValueError):
            decode_frame(parent[:-1], now_ns=STAMP)
        with self.assertRaises(ValueError):
            decode_frame(b"NOPE" + parent[4:] + header() + DETAIL, now_ns=STAMP)
        with self.assertRaises(ValueError):
            decode_frame(parent + header() + DETAIL, now_ns=STAMP + 150_000_001)


@unittest.skipUnless(sys.platform == "win32", "Windows named mappings")
class SignalDetailMappingTests(unittest.TestCase):
    def setUp(self):
        self.name = "Local\\ETS2AP_Test_" + uuid.uuid4().hex
        self.reader = perception.PerceptionReader()
        self.enterContext(patch.object(perception, "MAPPING_NAME", self.name))
        self.enterContext(patch.object(perception.time, "perf_counter_ns", side_effect=itertools.count(STAMP, 100_000)))

    def expose(self, packet):
        writer = self.enterContext(mmap.mmap(-1, len(packet), tagname=self.name))
        writer[:] = packet
        return writer

    def test_legacy_mapping_and_a_short_extended_view_only_copy_the_base(self):
        for size in (MAX_PACKET_SIZE, EXTENDED_PACKET_SIZE - 4096):
            with self.subTest(size=size):
                packet = base() + header() + DETAIL
                with mmap.mmap(-1, size, tagname=self.name) as writer:
                    writer[:] = packet[:size]
                    with patch.object(perception.ctypes, "string_at", wraps=ctypes.string_at) as copy:
                        frame = perception.PerceptionReader().read()
                    self.assertEqual(frame, decode_frame(base(), now_ns=STAMP))
                    self.assertEqual([call.args[1] for call in copy.call_args_list], [MAX_PACKET_SIZE])
        self.assertIsNone(self.reader.read())

    def test_confirm_rechecks_the_accepted_detail_and_never_reuses_it(self):
        valid = base() + header() + DETAIL
        writer = self.expose(valid)
        frame = self.reader.read()
        self.assertEqual(frame.signal_detail, DETAIL)
        self.assertEqual(self.reader.read(confirm=frame), frame)
        self.assertIsNone(self.reader.read())
        changed = bytes(len(DETAIL))
        writer[MAX_PACKET_SIZE + 32:] = changed
        self.assertIsNone(self.reader.read(confirm=frame))
        self.assertIsNone(self.reader.read(confirm=replace(frame, signal_detail=changed)))
        writer[MAX_PACKET_SIZE:MAX_PACKET_SIZE + 32] = bytes(32)
        self.assertIsNone(self.reader.read(confirm=frame))
        writer[:MAX_PACKET_SIZE] = base(4)
        with patch.object(perception.ctypes, "string_at", wraps=ctypes.string_at) as copy:
            newer = self.reader.read(confirm=frame)
        self.assertEqual(newer, decode_frame(base(4), now_ns=STAMP))
        self.assertNotIn(SIGNAL_DETAIL_BYTES, [call.args[1] for call in copy.call_args_list])
        writer[MAX_PACKET_SIZE:MAX_PACKET_SIZE + 32] = header(4)
        self.assertIsNone(self.reader.read(confirm=newer))

    def test_unfocused_or_invalid_parent_never_copies_even_a_matching_detail_payload(self):
        writer = self.expose(base() + header() + DETAIL)
        for sequence, flags in ((2, FrameFlags.FRAME_VALID), (4, FrameFlags.GAME_FOCUSED)):
            parent = encode_frame(sequence, STAMP, BASE_RGB, flags=flags)
            writer[:MAX_PACKET_SIZE + 32] = parent + header(sequence)
            with patch.object(perception.ctypes, "string_at", wraps=ctypes.string_at) as copy:
                frame = self.reader.read()
            self.assertNotIn(SIGNAL_DETAIL_BYTES, [call.args[1] for call in copy.call_args_list])
            self.assertEqual(frame, decode_frame(parent, now_ns=STAMP))

    def test_writer_replacing_the_frame_while_copying_the_crop_cannot_mix_generations(self):
        writer = self.expose(base() + header() + DETAIL)
        actual_copy = ctypes.string_at
        copied = []
        replacement = bytes([15]) * SIGNAL_DETAIL_BYTES

        def copy(address, size):
            value = actual_copy(address, size)
            if size == SIGNAL_DETAIL_BYTES:
                copied.append(size)
                if len(copied) == 1:
                    writer[:] = base(4, STAMP + 1) + header(4, STAMP + 1) + replacement
            return value

        with patch.object(perception.ctypes, "string_at", side_effect=copy):
            frame = self.reader.read()
        self.assertEqual(frame.sequence, 4)
        self.assertEqual(frame.timestamp_ns, STAMP + 1)
        self.assertEqual(frame.signal_detail, replacement)
        self.assertEqual(len(copied), 2)
