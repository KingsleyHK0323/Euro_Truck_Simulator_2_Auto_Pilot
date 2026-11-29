"""Synthetic checks for telemetry freshness in UI status responses.

Edited by: OpenAI-Codex_service_app
"""

import math
import unittest
from unittest import mock

from ets2ap import ui_server
from ets2ap.telemetry import TelemetrySummary
from ets2ap.ui_protocol import frame, message


class StatusTelemetryFreshnessTests(unittest.TestCase):
    @staticmethod
    def summary(*, age=0.1, sample=1_000_000_000, navigation_time=0.0):
        return TelemetrySummary(
            speed_mps=10.0,
            speed_limit_mps=20.0,
            navigation_distance_m=1250.0,
            telemetry_age_s=age,
            paused=False,
            navigation_time_s=navigation_time,
            snapshot_timestamp_ns=sample,
        )

    def test_age_and_exact_boundary_across_versions(self):
        summary = self.summary()
        for version in ("1.0", "1.1", "1.2", "1.3"):
            with self.subTest(version=version):
                fresh = ui_server.status_payload(summary, 4, version=version,
                                                 now_ns=1_250_000_000)
                stale = ui_server.status_payload(summary, 4, version=version,
                                                 now_ns=1_250_000_001)
                self.assertEqual(fresh["error_code"], "CONTROL_UNAVAILABLE")
                self.assertEqual(fresh["telemetry"]["telemetry_age_s"], 0.25)
                self.assertEqual(stale["error_code"], "TELEMETRY_STALE")
                self.assertAlmostEqual(stale["telemetry"]["telemetry_age_s"], 0.250000001)
                self.assertEqual(stale["telemetry"]["speed_mps"], 10.0)
        self.assertEqual(summary.telemetry_age_s, 0.1)

    def test_recorded_age_cannot_be_made_younger(self):
        summary = self.summary(age=0.4)
        payload = ui_server.status_payload(summary, 0, version="1.0", now_ns=1_100_000_000)
        self.assertEqual(payload["telemetry"]["telemetry_age_s"], 0.4)
        self.assertEqual(payload["error_code"], "TELEMETRY_STALE")

    def test_invalid_recorded_age_is_unavailable(self):
        values = (None, -0.1, True, "0.1", math.nan, math.inf, -math.inf, 10**1000)
        for age in values:
            with self.subTest(age=age):
                payload = ui_server.status_payload(self.summary(age=age), 0,
                                                   version="1.3", now_ns=1_100_000_000)
                self.assertIsNone(payload["telemetry"]["telemetry_age_s"])
                self.assertEqual(payload["error_code"], "TELEMETRY_STALE")
                self.assertTrue(frame(message("status", "p-1", payload)))

    def test_invalid_sample_or_clock_is_unavailable(self):
        invalid_samples = (None, 0, -1, True, 1.0, "1000000000", math.nan, math.inf,
                           1_100_000_001, 1 << 64)
        for sample in invalid_samples:
            with self.subTest(sample=sample):
                payload = ui_server.status_payload(self.summary(sample=sample), 0,
                                                   version="1.0", now_ns=1_100_000_000)
                self.assertIsNone(payload["telemetry"]["telemetry_age_s"])
                self.assertEqual(payload["error_code"], "TELEMETRY_STALE")
        invalid_clocks = (0, -1, True, 1.0, "1100000000", math.nan, math.inf, 1 << 64)
        for now in invalid_clocks:
            with self.subTest(now=now):
                payload = ui_server.status_payload(self.summary(), 0,
                                                   version="1.0", now_ns=now)
                self.assertIsNone(payload["telemetry"]["telemetry_age_s"])
                self.assertEqual(payload["error_code"], "TELEMETRY_STALE")

    def test_default_clock_and_version_fields(self):
        perception = {"frame_valid": False}
        control = {"connection": "not_configured"}
        with mock.patch.object(ui_server.time, "perf_counter_ns", return_value=1_250_000_000):
            for version in ("1.0", "1.1", "1.2", "1.3"):
                with self.subTest(version=version):
                    payload = ui_server.status_payload(self.summary(), 7, perception, control,
                                                       version=version)
                    self.assertEqual(payload["telemetry"]["telemetry_age_s"], 0.25)
                    self.assertEqual("perception" in payload, version != "1.0")
                    self.assertEqual("control" in payload, version in ("1.2", "1.3"))
                    if version == "1.3":
                        self.assertEqual(payload["telemetry"]["navigation_time_s"], 0.0)
                        self.assertEqual(payload["telemetry"]["navigation_time_sample_timestamp_ns"],
                                         "1000000000")
                    else:
                        self.assertNotIn("navigation_time_s", payload["telemetry"])
        with mock.patch.object(ui_server.time, "perf_counter_ns", return_value=1_300_000_000):
            stale = ui_server.status_payload(self.summary(), 0, version="1.0")
            self.assertEqual(stale["error_code"], "TELEMETRY_STALE")
            self.assertAlmostEqual(stale["telemetry"]["telemetry_age_s"], 0.3)
        absent = ui_server.status_payload(None, 0, version="1.0", now_ns=1_100_000_000)
        self.assertEqual(absent["error_code"], "TELEMETRY_UNAVAILABLE")
        self.assertIsNone(absent["telemetry"]["telemetry_age_s"])

    def test_delayed_direct_responses_keep_revision_consistent(self):
        class EndSession(Exception):
            pass

        for version in ("1.0", "1.1", "1.2", "1.3"):
            for kinds in (("get_status", "disengage"), ("disengage", "get_status")):
                with self.subTest(version=version, kinds=kinds):
                    clock = [1_100_000_000]
                    original = self.summary(navigation_time=10.0)
                    renewed = self.summary(age=0.0, sample=1_400_000_000,
                                           navigation_time=10.0)

                    class FakeTelemetryReader:
                        def read(self):
                            return renewed if clock[0] >= 1_400_000_000 else original

                    class FakePipe:
                        def __init__(self):
                            self.kernel = self
                            self.handle = 0
                            self.read_count = 0
                            self.sent = []

                        def connect(self):
                            pass

                        def verify_client(self):
                            return True

                        def read_frame(self, timeout):
                            self.read_count += 1
                            if self.read_count == 1:
                                return {"type": "hello", "version": version, "id": "u-1",
                                        "payload": {"supported_versions": [version]}}
                            if self.read_count == 2:
                                clock[0] = 1_300_000_001
                                return {"type": kinds[0], "version": version, "id": "u-2",
                                        "payload": {}}
                            if self.read_count == 3:
                                return {"type": kinds[1], "version": version, "id": "u-3",
                                        "payload": {}}
                            return {"type": "get_status", "version": version, "id": "u-4",
                                    "payload": {}}

                        def send(self, value):
                            self.sent.append(value)
                            if value["type"] == "status" and value["id"] == "u-3":
                                clock[0] = 1_400_000_000
                            if value["type"] == "status" and value["id"] == "u-4":
                                raise EndSession()

                        def DisconnectNamedPipe(self, handle):
                            pass

                        def close(self):
                            pass

                    pipe = FakePipe()
                    reader = mock.Mock()
                    reader.read.return_value = None
                    driver = mock.Mock()
                    driver.evaluate.return_value.lane_confidence = 0.0
                    driver.evaluate.return_value.front_clear = None
                    with mock.patch.object(ui_server, "WinPipe", return_value=pipe), \
                         mock.patch.object(ui_server, "TelemetryReader", FakeTelemetryReader), \
                         mock.patch.object(ui_server, "PerceptionReader", return_value=reader), \
                         mock.patch.object(ui_server, "DriverAssistRuntime", return_value=driver), \
                         mock.patch.object(ui_server.time, "perf_counter_ns", side_effect=lambda: clock[0]):
                        with self.assertRaises(EndSession):
                            ui_server.serve("trusted-ui")

                    statuses = [item for item in pipe.sent if item["type"] == "status"]
                    self.assertEqual(len(statuses), 6)
                    self.assertEqual([item["payload"]["error_code"] for item in statuses],
                                     ["CONTROL_UNAVAILABLE", "TELEMETRY_STALE", "TELEMETRY_STALE",
                                      "TELEMETRY_STALE", "CONTROL_UNAVAILABLE", "CONTROL_UNAVAILABLE"])
                    self.assertEqual([item["payload"]["state_revision"] for item in statuses],
                                     [0, 1, 1, 1, 2, 2])
                    self.assertAlmostEqual(statuses[1]["payload"]["telemetry"]["telemetry_age_s"],
                                           0.300000001)
