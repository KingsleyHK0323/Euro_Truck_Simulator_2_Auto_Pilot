"""Synthetic checks for the v1.3 telemetry snapshot timestamp.

Edited by: OpenAI-Codex_resume_ui
Edited by: OpenAI-Codex_Responsible: Source_Code
"""

from __future__ import annotations

import math
import json
import pathlib
import re
import unittest
from unittest import mock

from ets2ap import ui_server
from ets2ap.telemetry import TelemetrySummary
from ets2ap.ui_protocol import frame, message, parse


BASE_NS = 1_000_000_000
SNAPSHOT_KEY = "telemetry_snapshot_timestamp_ns"
MAX_U64 = (1 << 64) - 1


class TelemetrySnapshotTimestampTests(unittest.TestCase):
    @staticmethod
    def summary(*, sample=BASE_NS, age=0.0, navigation_time=None,
                speed=10.0, speed_limit=20.0, distance=1250.0):
        return TelemetrySummary(
            speed_mps=speed,
            speed_limit_mps=speed_limit,
            navigation_distance_m=distance,
            telemetry_age_s=age,
            paused=False,
            navigation_time_s=navigation_time,
            snapshot_timestamp_ns=sample,
        )

    def test_only_v13_adds_snapshot_even_without_navigation(self):
        source = self.summary(navigation_time=None)
        for version in ("1.0", "1.1", "1.2", "1.3"):
            with self.subTest(version=version):
                payload = ui_server.status_payload(source, 3, version=version,
                                                   now_ns=BASE_NS + 100_000_000)
                telemetry = payload["telemetry"]
                self.assertEqual((telemetry["speed_mps"], telemetry["speed_limit_mps"],
                                  telemetry["navigation_distance_m"]), (10.0, 20.0, 1250.0))
                self.assertEqual(telemetry["telemetry_age_s"], 0.1)
                if version == "1.3":
                    self.assertEqual(telemetry[SNAPSHOT_KEY], str(BASE_NS))
                    self.assertIsNone(telemetry["navigation_time_s"])
                    self.assertIsNone(telemetry["navigation_time_sample_timestamp_ns"])
                else:
                    self.assertEqual(set(telemetry), {"speed_mps", "speed_limit_mps",
                                                     "navigation_distance_m", "telemetry_age_s"})
        self.assertEqual(source.telemetry_age_s, 0.0)

    def test_boundary_and_expired_snapshot_retain_original_timestamp(self):
        source = self.summary()
        for offset, expected_error in ((250_000_000, "CONTROL_UNAVAILABLE"),
                                       (250_000_001, "TELEMETRY_STALE")):
            with self.subTest(offset=offset):
                payload = ui_server.status_payload(source, 0, version="1.3",
                                                   now_ns=BASE_NS + offset)
                self.assertEqual(payload["telemetry"][SNAPSHOT_KEY], str(BASE_NS))
                self.assertEqual(payload["telemetry"]["telemetry_age_s"], offset / 1_000_000_000)
                self.assertEqual(payload["error_code"], expected_error)

    def test_invalid_or_future_sample_becomes_null(self):
        now_ns = BASE_NS + 100_000_000
        for sample in (None, 0, -1, True, False, 1.0, "1000000000",
                       math.nan, math.inf, now_ns + 1, 1 << 64):
            with self.subTest(sample=sample):
                payload = ui_server.status_payload(self.summary(sample=sample), 0,
                                                   version="1.3", now_ns=now_ns)
                self.assertIsNone(payload["telemetry"][SNAPSHOT_KEY])
                self.assertIsNone(payload["telemetry"]["telemetry_age_s"])

    def test_invalid_age_or_clock_becomes_null(self):
        for age in (None, -0.1, True, "0.1", math.nan, math.inf, -math.inf, 10**1000):
            with self.subTest(age=age):
                payload = ui_server.status_payload(self.summary(age=age), 0,
                                                   version="1.3", now_ns=BASE_NS)
                self.assertIsNone(payload["telemetry"][SNAPSHOT_KEY])
                self.assertIsNone(payload["telemetry"]["telemetry_age_s"])
        for now_ns in (0, -1, True, False, 1.0, "1000000000", math.nan, math.inf, 1 << 64):
            with self.subTest(now_ns=now_ns):
                payload = ui_server.status_payload(self.summary(), 0, version="1.3", now_ns=now_ns)
                self.assertIsNone(payload["telemetry"][SNAPSHOT_KEY])
                self.assertIsNone(payload["telemetry"]["telemetry_age_s"])

    def test_missing_summary_and_uint64_boundary(self):
        absent = ui_server.status_payload(None, 0, version="1.3", now_ns=BASE_NS)
        self.assertIsNone(absent["telemetry"][SNAPSHOT_KEY])
        source = self.summary(sample=MAX_U64 - 100)
        payload = ui_server.status_payload(source, 0, version="1.3", now_ns=MAX_U64)
        self.assertEqual(payload["telemetry"][SNAPSHOT_KEY], str(MAX_U64 - 100))
        self.assertEqual(payload["telemetry"]["telemetry_age_s"], 0.0000001)

    def test_report_does_not_refresh_source_time_or_mix_summary_values(self):
        first = self.summary(sample=BASE_NS, speed=10.0, speed_limit=20.0, distance=1250.0)
        second = self.summary(sample=BASE_NS + 200_000_000,
                              speed=5.0, speed_limit=15.0, distance=900.0)
        a = ui_server.status_payload(first, 1, version="1.3", now_ns=BASE_NS + 100_000_000)
        b = ui_server.status_payload(second, 1, version="1.3", now_ns=BASE_NS + 220_000_000)
        later_a = ui_server.status_payload(first, 2, version="1.3", now_ns=BASE_NS + 300_000_000)
        self.assertEqual((a["telemetry"][SNAPSHOT_KEY], a["telemetry"]["speed_mps"],
                          a["telemetry"]["speed_limit_mps"], a["telemetry"]["navigation_distance_m"]),
                         (str(BASE_NS), 10.0, 20.0, 1250.0))
        self.assertEqual((b["telemetry"][SNAPSHOT_KEY], b["telemetry"]["speed_mps"],
                          b["telemetry"]["speed_limit_mps"], b["telemetry"]["navigation_distance_m"]),
                         (str(BASE_NS + 200_000_000), 5.0, 15.0, 900.0))
        self.assertEqual(later_a["telemetry"][SNAPSHOT_KEY], str(BASE_NS))
        self.assertEqual(later_a["telemetry"]["telemetry_age_s"], 0.3)

    def test_status_lock_delay_is_counted_before_timestamp_decision(self):
        clock = [BASE_NS + 100_000_000]

        class DelayedSession:
            @property
            def status(self):
                clock[0] += 151_000_000
                return None

        control = ui_server._StatusControl({}, None, True)
        control.session = DelayedSession()
        with mock.patch.object(ui_server.time, "perf_counter_ns", side_effect=lambda: clock[0]):
            payload = ui_server.status_payload(self.summary(), 0, control=control,
                                               version="1.3", now_ns=BASE_NS + 100_000_000)
        self.assertEqual(payload["telemetry"][SNAPSHOT_KEY], str(BASE_NS))
        self.assertEqual(payload["telemetry"]["telemetry_age_s"], 0.251)
        self.assertEqual(payload["error_code"], "TELEMETRY_STALE")
        self.assertEqual(payload["control"]["connection"], "disconnected")

    def test_recorded_staleness_is_not_hidden_by_a_younger_timestamp(self):
        source = self.summary(age=0.4)
        payload = ui_server.status_payload(source, 0, version="1.3",
                                           now_ns=BASE_NS + 100_000_000)
        self.assertEqual(payload["telemetry"][SNAPSHOT_KEY], str(BASE_NS))
        self.assertEqual(payload["telemetry"]["telemetry_age_s"], 0.4)
        self.assertEqual(payload["error_code"], "TELEMETRY_STALE")

    def test_post_lock_clock_regression_makes_future_sample_null(self):
        clock = [BASE_NS + 100_000_000]

        class RegressingSession:
            @property
            def status(self):
                clock[0] = BASE_NS - 1
                return None

        control = ui_server._StatusControl({}, None, True)
        control.session = RegressingSession()
        with mock.patch.object(ui_server.time, "perf_counter_ns", side_effect=lambda: clock[0]):
            payload = ui_server.status_payload(self.summary(), 0, control=control,
                                               version="1.3", now_ns=BASE_NS + 100_000_000)
        self.assertIsNone(payload["telemetry"][SNAPSHOT_KEY])
        self.assertIsNone(payload["telemetry"]["telemetry_age_s"])

    def test_schema_declares_optional_timestamp_and_uint64_limit(self):
        source_root = pathlib.Path(__file__).resolve().parents[2]
        schema = json.loads((source_root / "shared" / "ipc" / "ui.v1.schema.json")
                            .read_text(encoding="utf-8-sig"))
        telemetry = schema["$defs"]["telemetrySummary"]
        field = telemetry["properties"][SNAPSHOT_KEY]
        self.assertNotIn(SNAPSHOT_KEY, telemetry["required"])
        self.assertTrue(telemetry["additionalProperties"])
        self.assertIn({"type": "null"}, field["anyOf"])
        nonzero = next(branch for branch in field["anyOf"] if "allOf" in branch)
        self.assertIn({"$ref": "#/$defs/uint64Decimal"}, nonzero["allOf"])
        self.assertIn({"not": {"const": "0"}}, nonzero["allOf"])
        self.assertIn("OpenAI-Codex_resume_ui", field["$comment"])
        decimal_type = schema["$defs"]["uint64Decimal"]
        decimal_pattern = re.compile(decimal_type["pattern"])

        def schema_accepts_nonzero(value):
            return (len(value) <= decimal_type["maxLength"] and
                    decimal_pattern.fullmatch(value) is not None and value != "0")

        for value in ("1", str(MAX_U64)):
            self.assertTrue(schema_accepts_nonzero(value), value)
        for value in ("", "0", "01", "+1", "-1", "1e2", "1.0", "9" * 21):
            self.assertFalse(schema_accepts_nonzero(value), value)
        # The shared schema restricts length, not the exact uint64 maximum.
        self.assertTrue(schema_accepts_nonzero(str(MAX_U64 + 1)))

    def test_real_json_framing_preserves_string_and_null(self):
        for source, expected in ((self.summary(), str(BASE_NS)), (None, None)):
            with self.subTest(source=source):
                payload = ui_server.status_payload(source, 0, version="1.3", now_ns=BASE_NS)
                packet = frame(message("status", "p-1", payload, version="1.3"))
                decoded = parse(packet[4:])
                self.assertEqual(decoded["payload"]["telemetry"][SNAPSHOT_KEY], expected)
