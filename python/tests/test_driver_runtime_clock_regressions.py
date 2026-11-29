# Edited by: OpenAI-Codex_Source_Code
import unittest
import threading
from unittest import mock

from ets2ap import driver_runtime
from ets2ap.control_protocol import SafetyFlags
from ets2ap.lane_perception import LaneEstimate
from ets2ap.perception_protocol import FrameFlags, PerceptionFrame, PIXEL_BYTES
from ets2ap.telemetry import TelemetrySummary

BASE = 1_000_000_000
MS = 1_000_000


class _Clock:
    def __init__(self, now):
        self.now = now
        self.samples = []

    def __call__(self):
        self.samples.append(self.now)
        return self.now


class DriverRuntimeClockRegressionTests(unittest.TestCase):
    def evaluate_synthetic(self, frame_ns, sample_ns, caller, observed, *,
                           age=0.1, detector_delay=0, control_delay=0,
                           manual=False, pixels_valid=True):
        clock = _Clock(observed)
        flags = FrameFlags.GAME_FOCUSED | FrameFlags.INPUT_MONITOR_HEALTHY
        if pixels_valid:
            flags |= FrameFlags.FRAME_VALID
        if manual:
            flags |= FrameFlags.MANUAL_INPUT_ACTIVE
        frame = PerceptionFrame(2, frame_ns, flags, bytes(PIXEL_BYTES))
        telemetry = TelemetrySummary(10.0, 20.0, 1000.0, age, False,
                                     snapshot_timestamp_ns=sample_ns)
        runtime = driver_runtime.DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        runtime._clock_ns = clock
        original_compute = driver_runtime.compute_driver_command
        computed = []

        def lane(*args, **kwargs):
            if detector_delay:
                clock.now += detector_delay
            return LaneEstimate(0.0, 0.0, 0.9)

        def control(inputs):
            if control_delay:
                clock.now += control_delay
            command = original_compute(inputs)
            computed.append(command)
            return command

        with mock.patch.object(driver_runtime, "detect_lane", side_effect=lane) as detector, \
             mock.patch.object(driver_runtime, "detect_front_clear", return_value=True), \
             mock.patch.object(driver_runtime, "compute_driver_command", side_effect=control) as compute:
            tick = runtime.evaluate(telemetry, frame, caller)
        return tick, clock.samples, detector.call_count, compute.call_count, computed

    def assert_neutral(self, tick, manual=False):
        self.assertFalse(tick.command.engage)
        self.assertEqual((tick.command.steering, tick.command.throttle, tick.command.brake),
                         (0.0, 0.0, 0.0))
        expected = SafetyFlags.MANUAL_INPUT_ACTIVE if manual else SafetyFlags(0)
        self.assertEqual(tick.safety_flags, expected)
        if manual:
            self.assertEqual(tick.command.reason, "MANUAL_OVERRIDE")

    def test_pre_entry_expiry(self):
        cases = ((BASE, BASE, BASE + 100 * MS, BASE + 150 * MS + 1),
                 (BASE + 200 * MS, BASE, BASE + 200 * MS, BASE + 250 * MS + 1))
        for frame_ns, sample_ns, caller, observed in cases:
            with self.subTest(frame_ns=frame_ns):
                tick, samples, lane, control, _ = self.evaluate_synthetic(
                    frame_ns, sample_ns, caller, observed, manual=True)
                self.assert_neutral(tick, manual=True)
                self.assertEqual(samples, [observed])
                self.assertEqual((lane, control), (0, 0))

    def test_detector_expiry(self):
        cases = ((BASE, BASE, BASE + 100 * MS),
                 (BASE + 200 * MS, BASE, BASE + 200 * MS))
        for frame_ns, sample_ns, start in cases:
            with self.subTest(frame_ns=frame_ns):
                tick, samples, lane, control, _ = self.evaluate_synthetic(
                    frame_ns, sample_ns, start, start, detector_delay=51 * MS, manual=True)
                self.assert_neutral(tick, manual=True)
                self.assertEqual(samples, [start, start + 51 * MS])
                self.assertEqual((lane, control), (1, 0))

    def test_control_expiry(self):
        cases = ((BASE, BASE, BASE + 149 * MS),
                 (BASE + 200 * MS, BASE, BASE + 249 * MS))
        for frame_ns, sample_ns, start in cases:
            for manual in (False, True):
                with self.subTest(frame_ns=frame_ns, manual=manual):
                    tick, samples, lane, control, commands = self.evaluate_synthetic(
                        frame_ns, sample_ns, start, start, control_delay=MS + 1, manual=manual)
                    self.assert_neutral(tick, manual=manual)
                    self.assertEqual(samples, [start, start, start + MS + 1])
                    self.assertEqual((lane, control), (1, 1))
                    self.assertEqual(commands[0].engage, not manual)

    def test_inclusive_boundaries_after_control(self):
        start = BASE + 248 * MS
        for extra, expected in ((0, True), (1, False)):
            with self.subTest(extra=extra):
                tick, samples, lane, control, commands = self.evaluate_synthetic(
                    BASE + 100 * MS, BASE, start, start, age=0.248,
                    control_delay=2 * MS + extra)
                self.assertEqual(tick.command.engage, expected)
                self.assertTrue(commands[0].engage)
                self.assertEqual(samples, [start, start, BASE + 250 * MS + extra])
                self.assertEqual((lane, control), (1, 1))
                if not expected:
                    self.assert_neutral(tick)

    def test_invalid_clock_and_source(self):
        caller = BASE + 100 * MS
        for bad in (None, True, 0, -1, 1 << 64):
            with self.subTest(clock=bad):
                tick, samples, lane, control, _ = self.evaluate_synthetic(
                    BASE, BASE, caller, bad, manual=True)
                self.assert_neutral(tick, manual=True)
                self.assertEqual(samples, [bad])
                self.assertEqual((lane, control), (0, 0))
        for bad in (None, True, 0, caller + 1, 1 << 64):
            for field in ("frame", "telemetry"):
                with self.subTest(field=field, value=bad):
                    frame_ns = bad if field == "frame" else BASE
                    sample_ns = bad if field == "telemetry" else BASE
                    tick, samples, lane, control, _ = self.evaluate_synthetic(
                        frame_ns, sample_ns, caller, caller, manual=True)
                    self.assert_neutral(tick, manual=True)
                    self.assertEqual(samples, [caller])
                    self.assertEqual((lane, control), (0, 0))
        for bad in (None, True, float("nan"), float("inf"), -0.1, 0.251, 10**1000):
            with self.subTest(age=bad):
                tick, samples, lane, control, _ = self.evaluate_synthetic(
                    BASE, BASE, caller, caller, age=bad, manual=True)
                self.assert_neutral(tick, manual=True)
                self.assertEqual(samples, [caller])
                self.assertEqual((lane, control), (0, 0))

    def test_rollback_after_detector_or_control(self):
        start = BASE + 100 * MS
        for after in ("detector", "control"):
            with self.subTest(after=after):
                tick, samples, lane, control, _ = self.evaluate_synthetic(
                    BASE, BASE, start, start, manual=True,
                    detector_delay=-1 if after == "detector" else 0,
                    control_delay=-1 if after == "control" else 0)
                self.assert_neutral(tick, manual=True)
                expected = [start, start - 1] if after == "detector" else [start, start, start - 1]
                self.assertEqual(samples, expected)
                self.assertEqual((lane, control), (1, 0) if after == "detector" else (1, 1))

    def test_fresh_invalid_pixels_preserve_independent_observations(self):
        start = BASE + 100 * MS
        tick, samples, lane, control, _ = self.evaluate_synthetic(
            BASE, BASE, start, start, pixels_valid=False, manual=True)
        self.assertTrue(tick.safety_flags & SafetyFlags.GAME_FOCUSED)
        self.assertTrue(tick.safety_flags & SafetyFlags.INPUT_MONITOR_HEALTHY)
        self.assertTrue(tick.safety_flags & SafetyFlags.MANUAL_INPUT_ACTIVE)
        self.assertFalse(tick.safety_flags & SafetyFlags.PERCEPTION_READY)
        self.assertFalse(tick.command.engage)
        self.assertEqual(samples, [start, start, start])
        self.assertEqual((lane, control), (0, 1))

    def test_invalid_caller_preserves_value_error(self):
        runtime = driver_runtime.DriverAssistRuntime()
        for bad in (None, True, 0, -1, 1.5):
            with self.subTest(caller=bad):
                with self.assertRaises(ValueError):
                    runtime.evaluate(None, None, bad)


    @staticmethod
    def _shared_observations(manual=False):
        flags = (FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED |
                 FrameFlags.INPUT_MONITOR_HEALTHY)
        if manual:
            flags |= FrameFlags.MANUAL_INPUT_ACTIVE
        frame = PerceptionFrame(2, BASE, flags, bytes(PIXEL_BYTES))
        telemetry = TelemetrySummary(10.0, 20.0, 1000.0, 0.1, False,
                                     snapshot_timestamp_ns=BASE)
        return telemetry, frame

    def test_cross_evaluate_clock_rollback_latches_and_preserves_manual(self):
        runtime = driver_runtime.DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        telemetry, frame = self._shared_observations()
        _, manual_frame = self._shared_observations(manual=True)
        values = iter((BASE + 150 * MS + 1, BASE + 100 * MS,
                       BASE + 100 * MS, BASE + 100 * MS))
        calls = []

        def clock():
            value = next(values)
            calls.append(value)
            return value

        runtime._clock_ns = clock
        with mock.patch.object(driver_runtime, "detect_lane",
                               return_value=LaneEstimate(0.0, 0.0, 0.9)), \
             mock.patch.object(driver_runtime, "detect_front_clear", return_value=True):
            stale = runtime.evaluate(telemetry, frame, BASE + 150 * MS + 1)
            self.assert_neutral(stale)
            rollback = runtime.evaluate(telemetry, frame, BASE + 100 * MS)
            self.assert_neutral(rollback)
            manual = runtime.evaluate(telemetry, manual_frame, BASE + 100 * MS)
            self.assert_neutral(manual, manual=True)
        self.assertEqual(calls, [BASE + 150 * MS + 1, BASE + 100 * MS])
        self.assertTrue(runtime._clock_faulted)

    def test_clock_exception_or_invalid_sample_latches_without_retry(self):
        bad_values = (OSError("synthetic clock error"), None, True, 0, -1,
                      1 << 64, float("nan"))
        for bad in bad_values:
            with self.subTest(bad=bad):
                runtime = driver_runtime.DriverAssistRuntime(front_detector_validated=True)
                runtime.authorize(True)
                telemetry, frame = self._shared_observations()
                _, manual_frame = self._shared_observations(manual=True)
                calls = []

                def clock():
                    calls.append(None)
                    if len(calls) == 4:
                        if isinstance(bad, BaseException):
                            raise bad
                        return bad
                    return BASE + 100 * MS

                runtime._clock_ns = clock
                with mock.patch.object(driver_runtime, "detect_lane",
                                       return_value=LaneEstimate(0.0, 0.0, 0.9)), \
                     mock.patch.object(driver_runtime, "detect_front_clear", return_value=True):
                    initial = runtime.evaluate(telemetry, frame, BASE + 100 * MS)
                    self.assertTrue(initial.command.engage)
                    failed = runtime.evaluate(telemetry, manual_frame, BASE + 100 * MS)
                    self.assert_neutral(failed, manual=True)
                    recovered = runtime.evaluate(telemetry, manual_frame, BASE + 100 * MS)
                    self.assert_neutral(recovered, manual=True)
                self.assertEqual(len(calls), 4)
                self.assertTrue(runtime._clock_faulted)

    def test_overlapping_clock_samples_do_not_block_and_latch_old_return(self):
        runtime = driver_runtime.DriverAssistRuntime(front_detector_validated=True)
        runtime.authorize(True)
        sample = BASE + 100 * MS
        telemetry = TelemetrySummary(10.0, 20.0, 1000.0, 0.0, False,
                                     snapshot_timestamp_ns=sample)
        flags = (FrameFlags.FRAME_VALID | FrameFlags.GAME_FOCUSED |
                 FrameFlags.INPUT_MONITOR_HEALTHY)
        fast_frame = PerceptionFrame(2, sample, flags, bytes(PIXEL_BYTES))
        slow_frame = PerceptionFrame(
            2, sample, flags | FrameFlags.MANUAL_INPUT_ACTIVE, bytes(PIXEL_BYTES))
        slow_entered = threading.Event()
        release_slow = threading.Event()
        fast_done = threading.Event()
        calls_lock = threading.Lock()
        calls = []
        results = {}
        errors = []

        def clock():
            name = threading.current_thread().name
            with calls_lock:
                calls.append(name)
            if name == "synthetic-slow-clock":
                slow_entered.set()
                if not release_slow.wait(5):
                    raise TimeoutError("synthetic delayed clock timed out")
                return sample
            return sample + 100 * MS

        def worker(label, frame):
            try:
                results[label] = runtime.evaluate(telemetry, frame, sample)
            except BaseException as error:
                errors.append((label, error))
            finally:
                if label == "fast":
                    fast_done.set()

        runtime._clock_ns = clock
        slow = threading.Thread(target=worker, args=("slow", slow_frame),
                                name="synthetic-slow-clock", daemon=True)
        fast = threading.Thread(target=worker, args=("fast", fast_frame),
                                name="synthetic-fast-clock", daemon=True)
        started = []
        with mock.patch.object(driver_runtime, "detect_lane",
                               return_value=LaneEstimate(0.0, 0.0, 0.9)), \
             mock.patch.object(driver_runtime, "detect_front_clear", return_value=True):
            try:
                slow.start()
                started.append(slow)
                self.assertTrue(slow_entered.wait(3), "slow clock did not start")
                fast.start()
                started.append(fast)
                self.assertTrue(fast_done.wait(3), "external clock blocked another reader")
            finally:
                release_slow.set()
                for worker_thread in started:
                    worker_thread.join(timeout=5)
                if any(worker_thread.is_alive() for worker_thread in started):
                    raise AssertionError("synthetic worker did not stop")
            self.assertEqual(errors, [])
            self.assertTrue(results["fast"].command.engage)
            self.assert_neutral(results["slow"], manual=True)
            self.assertTrue(runtime._clock_faulted)
            with calls_lock:
                count_before = len(calls)
            later = runtime.evaluate(telemetry, fast_frame, sample + 100 * MS)
            self.assert_neutral(later)
            with calls_lock:
                self.assertEqual(len(calls), count_before)
