// Edited by: OpenAI-Codex_resume_ui
// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System.Text.Json;
using ETS2AP.Ui;

internal static class TelemetryPresentationModelChecks
{
    internal static void Run()
    {
        var (total, failures) = Evaluate();
        if (failures.Length != 0)
            throw new InvalidOperationException(
                $"{failures.Length} of {total} presentation model checks failed: {string.Join(", ", failures)}");
    }

    internal static (int Total, string[] Failures) Evaluate()
    {
        int total = 0;
        var failures = new List<string>();
        void Check(bool condition, string name)
        {
            total++;
            if (!condition) failures.Add(name);
        }
        UiStatus Report(ulong? sample = 1_000_000_000UL, ulong envelope = 1_100_000_000UL,
            double? age = 0.1, string? error = null, double? speed = 10.0,
            double? limit = 20.0, double? distance = 5000.0,
            double? navigation = 3723.9, ulong? navigationSample = 1_000_000_000UL) =>
            new("ready", error, 7, speed, limit, distance, age,
                new PerceptionStatus(true, 0.05, true, true, false, 0.8, true),
                new NativeControlStatus("connected", "disengaged", "none"),
                envelope, navigation, navigationSample) { TelemetrySnapshotTimestampNs = sample };
        TelemetryPresentationDecision Step(PresentationEpoch state, UiStatus? report, ulong? now) =>
            TelemetryPresentationModel.Evaluate(state, report, now);
        PresentationEpoch start = default;

        UiStatus initial = Report();
        var exact = Step(start, initial, 1_250_000_000UL);
        Check(ReferenceEquals(exact.ServiceReport, initial) && exact.ServiceState == "ready" &&
            exact.ServiceErrorCode is null, "retain original service report and null error");
        Check(exact.Envelope == StatusEnvelopeTiming.WithinLimit, "one-second envelope within limit");
        Check(exact.Snapshot == SnapshotTiming.WithinLimit &&
            exact.Evidence == SnapshotEvidence.LocalSnapshotClock, "snapshot exactly 250ms");
        Check(exact.SpeedMps == 10.0 && exact.SpeedLimitMps == 20.0 && exact.DistanceM == 5000.0,
            "independent reported values at boundary");
        Check(exact.NavigationSnapshotWithinLimit, "navigation snapshot exactly 250ms");
        Check(!exact.HasVerifiedPerChannelFreshness && !exact.MayClaimCurrentControl &&
            !exact.MayClaimCurrentPerception, "snapshot cannot prove channel control or perception freshness");

        var past = Step(exact.Epoch, initial, 1_250_000_001UL);
        Check(past.Snapshot == SnapshotTiming.Expired &&
            past.Evidence == SnapshotEvidence.LocalSnapshotClock, "snapshot expires at 250ms plus 1ns");
        Check(past.ServiceErrorCode is null && past.ServiceState == "ready",
            "local expiry never synthesizes a service error");
        Check(past.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "expired source enters high water");
        Check(past.SpeedMps is null && past.SpeedLimitMps is null && past.DistanceM is null &&
            !past.NavigationSnapshotWithinLimit, "expired values and navigation withheld");

        var rollback = Step(past.Epoch, initial, 1_240_000_000UL);
        Check(rollback.Epoch.ClockFaulted && rollback.Envelope == StatusEnvelopeTiming.ClockUnknown,
            "rollback latches unknown clock even after envelope");
        Check(rollback.Snapshot == SnapshotTiming.Expired &&
            rollback.Evidence == SnapshotEvidence.PreviouslyExpiredSource && rollback.SpeedMps is null,
            "known expired source cannot revive on rollback");
        Check(!rollback.NavigationSnapshotWithinLimit && !rollback.MayClaimCurrentControl &&
            !rollback.MayClaimCurrentPerception, "fault never claims current observations");
        var replay = Step(rollback.Epoch, Report(), 1_260_000_000UL);
        Check(replay.Epoch.ClockFaulted && replay.Snapshot == SnapshotTiming.Expired &&
            replay.SpeedMps is null, "same source replay remains expired");
        var newer = Step(replay.Epoch, Report(1_200_000_000UL, 1_220_000_000UL,
            navigationSample: 1_200_000_000UL), 1_270_000_000UL);
        Check(newer.Epoch.ClockFaulted && newer.Snapshot == SnapshotTiming.ReportedOnly &&
            newer.SpeedMps is null && !newer.NavigationSnapshotWithinLimit,
            "newer source under latched fault is reported only");

        var oldEnvelope = Step(start, initial, 2_100_000_001UL);
        Check(oldEnvelope.Envelope == StatusEnvelopeTiming.Expired &&
            oldEnvelope.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "status expiry first records source high water");
        var oldRollback = Step(oldEnvelope.Epoch, Report(), 2_000_000_000UL);
        Check(oldRollback.Epoch.ClockFaulted && oldRollback.Snapshot == SnapshotTiming.Expired &&
            oldRollback.SpeedMps is null, "status expiry then rollback cannot revive source");

        var missing = Step(start, Report(sample: null), 1_200_000_000UL);
        Check(missing.Snapshot == SnapshotTiming.ReportedOnly && missing.SpeedMps is null,
            "absent source is a historical service report");
        Check(!missing.HasVerifiedPerChannelFreshness, "unknown source is never channel fresh");
        Check(!missing.NavigationSnapshotWithinLimit, "legacy navigation without whole snapshot is withheld");
        Check(missing.ServiceReport?.NavigationTimeS == 3723.9 &&
            missing.ServiceReport?.NavigationTimeSampleTimestampNs == 1_000_000_000UL,
            "legacy navigation report remains intact while withheld");
        var missingAge = Step(start, Report(age: null), 1_200_000_000UL);
        Check(missingAge.Snapshot == SnapshotTiming.ReportedOnly && missingAge.SpeedMps is null,
            "missing age does not become unavailable or fresh");
        var noClock = Step(start, initial, null);
        Check(noClock.Epoch.ClockFaulted && noClock.Envelope == StatusEnvelopeTiming.ClockUnknown &&
            noClock.Snapshot == SnapshotTiming.ReportedOnly, "clock exception produces unknown");
        Check(!noClock.NavigationSnapshotWithinLimit && !noClock.MayClaimCurrentControl &&
            !noClock.MayClaimCurrentPerception, "clock exception masks present-time claims");
        Check(Step(noClock.Epoch, initial, 1_200_000_000UL).Epoch.ClockFaulted,
            "clock failure cannot clear on a later sample");
        Check(Step(start, initial, 0UL).Epoch.ClockFaulted, "zero clock is fault");
        var equalClock = Step(Step(start, initial, 1_200_000_000UL).Epoch, initial, 1_200_000_000UL);
        Check(!equalClock.Epoch.ClockFaulted, "equal QPC readings do not indicate rollback");

        var invalidEnvelope = Step(start, Report(sample: 1, envelope: 0, navigationSample: null), 10);
        Check(invalidEnvelope.Envelope == StatusEnvelopeTiming.Invalid &&
            invalidEnvelope.Epoch.ExpiredSnapshotHighWaterNs == 0 && invalidEnvelope.SpeedMps is null,
            "zero envelope cannot update high water or expose values");
        var futureEnvelope = Step(start, Report(sample: 1_000_000_000UL, envelope: 1_100_000_000UL),
            1_050_000_000UL);
        Check(futureEnvelope.Envelope == StatusEnvelopeTiming.Future &&
            futureEnvelope.Epoch.ExpiredSnapshotHighWaterNs == 0 && futureEnvelope.SpeedMps is null,
            "future envelope cannot authenticate timing");
        var exactEnvelope = Step(start, Report(sample: null, navigationSample: null),
            2_100_000_000UL);
        Check(exactEnvelope.Envelope == StatusEnvelopeTiming.WithinLimit,
            "status envelope exactly one second");
        var expiredEnvelope = Step(start, Report(sample: null, navigationSample: null),
            2_100_000_001UL);
        Check(expiredEnvelope.Envelope == StatusEnvelopeTiming.Expired &&
            expiredEnvelope.SpeedMps is null, "status envelope one second plus one ns");

        var conflict = Step(start, Report(navigation: null, navigationSample: 1_000_000_001UL),
            1_200_000_000UL);
        Check(conflict.Snapshot == SnapshotTiming.ReportedOnly &&
            conflict.Evidence == SnapshotEvidence.ConflictingSources &&
            !conflict.NavigationSnapshotWithinLimit && conflict.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "orphan conflicting navigation timestamp is conservatively unknown");
        Check(conflict.ServiceReport?.TelemetrySnapshotTimestampNs == 1_000_000_000UL &&
            conflict.ServiceReport?.NavigationTimeSampleTimestampNs == 1_000_000_001UL,
            "conflicting service report remains unmodified");
        var noNavigation = Step(start, Report(navigationSample: null), 1_200_000_000UL);
        Check(noNavigation.Snapshot == SnapshotTiming.WithinLimit &&
            !noNavigation.NavigationSnapshotWithinLimit, "absent navigation does not erase telemetry source");
        var orphanSame = Step(start, Report(navigation: null), 1_200_000_000UL);
        Check(orphanSame.Snapshot == SnapshotTiming.WithinLimit &&
            !orphanSame.NavigationSnapshotWithinLimit, "orphan equal timestamp is not a navigation value");

        var serviceStale = Step(start, Report(error: "TELEMETRY_STALE"), 1_200_000_000UL);
        Check(serviceStale.Snapshot == SnapshotTiming.Expired &&
            serviceStale.Evidence == SnapshotEvidence.ServiceReportedError &&
            serviceStale.ServiceErrorCode == "TELEMETRY_STALE", "retain service stale provenance");
        var ageStale = Step(start, Report(age: 0.250000001), 1_200_000_000UL);
        Check(ageStale.Snapshot == SnapshotTiming.Expired &&
            ageStale.Evidence == SnapshotEvidence.LocalReportedAgeThreshold &&
            ageStale.ServiceErrorCode is null, "reported age threshold is local not service error");
        var inconsistentAge = Step(start, Report(sample: 1_100_000_000UL, age: 0.25,
            navigationSample: null), 1_100_000_001UL);
        Check(inconsistentAge.Snapshot == SnapshotTiming.WithinLimit &&
            !inconsistentAge.HasVerifiedPerChannelFreshness,
            "age plus transport is not a universal expiry assertion");
        var invalidAge = Step(start, Report(age: double.NaN), 1_200_000_000UL);
        Check(invalidAge.Snapshot == SnapshotTiming.ReportedOnly, "nonfinite age is unknown");
        var negativeAge = Step(start, Report(age: -0.1), 1_200_000_000UL);
        Check(negativeAge.Snapshot == SnapshotTiming.ReportedOnly, "negative age is unknown");

        var partial = Step(start, Report(speed: null), 1_200_000_000UL);
        Check(partial.SpeedMps is null && partial.SpeedLimitMps == 20.0 && partial.DistanceM == 5000.0,
            "missing speed does not suppress independent values");
        var invalidValues = Step(start, Report(speed: -1, limit: double.NaN), 1_200_000_000UL);
        Check(invalidValues.SpeedMps is null && invalidValues.SpeedLimitMps is null &&
            invalidValues.DistanceM == 5000.0 && invalidValues.ServiceReport?.SpeedMps == -1,
            "invalid individual values are not displayed and raw report is retained");
        var unavailable = Step(start, Report(error: "TELEMETRY_UNAVAILABLE"), 1_200_000_000UL);
        Check(unavailable.ServiceErrorCode == "TELEMETRY_UNAVAILABLE" &&
            unavailable.Snapshot == SnapshotTiming.WithinLimit && !unavailable.HasVerifiedPerChannelFreshness,
            "service error is retained separately from whole snapshot timing");
        var badSource = Step(start, Report(sample: 1_100_000_001UL, navigationSample: null),
            1_200_000_000UL);
        Check(badSource.Snapshot == SnapshotTiming.ReportedOnly &&
            badSource.Epoch.ExpiredSnapshotHighWaterNs == 0, "source after envelope is unknown");

        var noReport = Step(past.Epoch, null, 1_300_000_000UL);
        Check(noReport.Envelope == StatusEnvelopeTiming.NoReport &&
            noReport.Snapshot == SnapshotTiming.NoReport &&
            noReport.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "disconnect keeps source high water");
        Check(Step(rollback.Epoch, null, 1_300_000_000UL).Epoch.ClockFaulted,
            "disconnect cannot clear a clock fault");
        Check(!Step(default, initial, 1_200_000_000UL).Epoch.ClockFaulted,
            "a newly constructed epoch is distinct from the old fault");
        var max = Step(default, Report(sample: ulong.MaxValue, envelope: ulong.MaxValue,
            navigationSample: ulong.MaxValue), ulong.MaxValue);
        Check(max.Snapshot == SnapshotTiming.WithinLimit &&
            max.NavigationSnapshotWithinLimit, "uint64 maximum does not overflow");

        foreach (string version in new[] { "1.0", "1.1", "1.2", "1.4" })
        {
            var telemetry = new Dictionary<string, object?>
            {
                ["speed_mps"] = 10.0, ["speed_limit_mps"] = 20.0,
                ["navigation_distance_m"] = 5000.0, ["telemetry_age_s"] = 0.1,
                ["telemetry_snapshot_timestamp_ns"] = "1000000000"
            };
            var payload = new Dictionary<string, object?>
            {
                ["state"] = "ready", ["error_code"] = null, ["state_revision"] = 7,
                ["telemetry"] = telemetry
            };
            var message = new Dictionary<string, object?>
            {
                ["type"] = "status", ["version"] = version, ["id"] = "p-1",
                ["timestamp"] = "1100000000", ["payload"] = payload
            };
            UiStatus decoded = UiStatusProtocol.ParseStatus(JsonSerializer.SerializeToUtf8Bytes(message));
            Check(Step(default, decoded, 1_200_000_000UL).Snapshot == SnapshotTiming.ReportedOnly,
                "legacy or future version has no v1.3 evidence " + version);
        }


        var disconnectedFault = Step(rollback.Epoch, null, 1_260_000_000UL);
        Check(disconnectedFault.Epoch.ClockFaulted &&
            disconnectedFault.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "empty status preserves both latched clock fault and expired watermark");
        var reconnectedReplay = Step(disconnectedFault.Epoch, Report(), 1_270_000_000UL);
        Check(reconnectedReplay.Snapshot == SnapshotTiming.Expired && reconnectedReplay.SpeedMps is null,
            "disconnect and reconnect cannot make old source visible");
        var olderReplay = Step(rollback.Epoch, Report(sample: 999_999_999UL,
            navigationSample: 999_999_999UL), 1_260_000_000UL);
        Check(olderReplay.Snapshot == SnapshotTiming.Expired &&
            olderReplay.Evidence == SnapshotEvidence.PreviouslyExpiredSource && olderReplay.SpeedMps is null,
            "out-of-order older source stays expired while clock is faulted");
        UiStatus laterReport = Report(1_200_000_000UL, 1_220_000_000UL,
            navigationSample: 1_200_000_000UL);
        var carriedEpoch = Step(rollback.Epoch, laterReport, 1_270_000_000UL);
        var resetEpoch = Step(default, laterReport, 1_270_000_000UL);
        Check(carriedEpoch.Snapshot == SnapshotTiming.ReportedOnly && carriedEpoch.Epoch.ClockFaulted &&
            resetEpoch.Snapshot == SnapshotTiming.WithinLimit && !resetEpoch.Epoch.ClockFaulted,
            "caller reset discards epoch evidence and must be an explicit new epoch");
        var maxBoundary = Step(default, Report(sample: ulong.MaxValue - 250_000_000UL,
            envelope: ulong.MaxValue, navigationSample: ulong.MaxValue - 250_000_000UL), ulong.MaxValue);
        Check(maxBoundary.Snapshot == SnapshotTiming.WithinLimit,
            "uint64 boundary exactly 250ms without overflow");
        var maxExpired = Step(default, Report(sample: ulong.MaxValue - 250_000_001UL,
            envelope: ulong.MaxValue, navigationSample: ulong.MaxValue - 250_000_001UL), ulong.MaxValue);
        Check(maxExpired.Snapshot == SnapshotTiming.Expired &&
            maxExpired.Epoch.ExpiredSnapshotHighWaterNs == ulong.MaxValue - 250_000_001UL,
            "uint64 boundary 250ms plus 1ns without overflow");
        var farSource = Step(default, Report(sample: 1, envelope: ulong.MaxValue,
            navigationSample: 1), ulong.MaxValue);
        Check(farSource.Snapshot == SnapshotTiming.Expired &&
            farSource.Epoch.ExpiredSnapshotHighWaterNs == 1,
            "large uint64 subtraction does not wrap");
        var localWithServiceError = Step(default, Report(error: "CONTROL_UNAVAILABLE"), 1_250_000_001UL);
        Check(localWithServiceError.Snapshot == SnapshotTiming.Expired &&
            localWithServiceError.Evidence == SnapshotEvidence.LocalSnapshotClock &&
            localWithServiceError.ServiceErrorCode == "CONTROL_UNAVAILABLE" &&
            localWithServiceError.ServiceState == "ready",
            "local stale preserves a distinct service error");
        var serviceStaleNoClock = Step(default, Report(error: "TELEMETRY_STALE"), null);
        Check(serviceStaleNoClock.Evidence == SnapshotEvidence.ServiceReportedError &&
            serviceStaleNoClock.ServiceErrorCode == "TELEMETRY_STALE" &&
            serviceStaleNoClock.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "service-stale report with bad clock keeps origin without inventing a watermark");


        var staleThenNavigation = Step(serviceStale.Epoch,
            Report(sample: null, navigationSample: 1_000_000_000UL), 1_210_000_000UL);
        Check(!staleThenNavigation.NavigationSnapshotWithinLimit &&
            staleThenNavigation.ServiceReport?.NavigationTimeSampleTimestampNs == 1_000_000_000UL,
            "expired snapshot watermark also prevents navigation timestamp revival");


        var olderNavigation = Step(serviceStale.Epoch,
            Report(sample: null, navigationSample: 999_999_999UL), 1_210_000_000UL);
        Check(!olderNavigation.NavigationSnapshotWithinLimit,
            "older navigation snapshot cannot bypass expired watermark");
        var newerNavigation = Step(serviceStale.Epoch,
            Report(sample: null, navigationSample: 1_000_000_001UL), 1_210_000_000UL);
        Check(!newerNavigation.NavigationSnapshotWithinLimit && !newerNavigation.HasVerifiedPerChannelFreshness,
            "newer navigation without whole snapshot is withheld");
        var verifiedNewerNavigation = Step(serviceStale.Epoch,
            Report(sample: 1_000_000_001UL, age: 0.09, navigationSample: 1_000_000_001UL), 1_210_000_000UL);
        Check(verifiedNewerNavigation.NavigationSnapshotWithinLimit &&
            !verifiedNewerNavigation.HasVerifiedPerChannelFreshness,
            "newer navigation with matching whole snapshot is eligible without channel freshness");
        var missingNavigation = Step(serviceStale.Epoch,
            Report(sample: null, navigationSample: null), 1_210_000_000UL);
        Check(!missingNavigation.NavigationSnapshotWithinLimit,
            "missing navigation snapshot cannot be eligible");
        var navigationWithClockFault = Step(rollback.Epoch,
            Report(sample: null, navigationSample: 1_000_000_001UL), 1_270_000_000UL);
        Check(!navigationWithClockFault.NavigationSnapshotWithinLimit &&
            navigationWithClockFault.Envelope == StatusEnvelopeTiming.ClockUnknown,
            "newer navigation snapshot cannot be eligible with latched clock fault");


        var navigationOnlyExpired = Step(default,
            Report(sample: null, navigationSample: 1_000_000_000UL), 1_250_000_001UL);
        Check(navigationOnlyExpired.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL &&
            !navigationOnlyExpired.NavigationSnapshotWithinLimit &&
            navigationOnlyExpired.Snapshot == SnapshotTiming.ReportedOnly,
            "valid navigation-only source records expiry without proving telemetry source");
        var navigationThenSameAtLaterClock = Step(navigationOnlyExpired.Epoch, Report(), 1_260_000_000UL);
        Check(!navigationThenSameAtLaterClock.Epoch.ClockFaulted &&
            navigationThenSameAtLaterClock.Snapshot == SnapshotTiming.Expired &&
            navigationThenSameAtLaterClock.Evidence == SnapshotEvidence.PreviouslyExpiredSource &&
            navigationThenSameAtLaterClock.SpeedMps is null,
            "navigation-only watermark contributes to same older telemetry expiry at a monotonic clock");
        var navigationThenFreshSource = Step(navigationOnlyExpired.Epoch,
            Report(sample: 1_010_000_001UL, age: 0.08, navigationSample: null), 1_260_000_000UL);
        Check(navigationThenFreshSource.Snapshot == SnapshotTiming.WithinLimit &&
            navigationThenFreshSource.SpeedMps == 10.0,
            "navigation-only watermark does not hide a later fresh source");
        var navigationThenSame = Step(navigationOnlyExpired.Epoch, Report(), 1_240_000_000UL);
        Check(navigationThenSame.Epoch.ClockFaulted && navigationThenSame.Snapshot == SnapshotTiming.Expired &&
            navigationThenSame.Evidence == SnapshotEvidence.PreviouslyExpiredSource && navigationThenSame.SpeedMps is null,
            "navigation expiry blocks same telemetry source after clock fault");
        var navigationThenOlder = Step(navigationOnlyExpired.Epoch,
            Report(sample: 999_999_999UL, navigationSample: 999_999_999UL), 1_240_000_000UL);
        Check(navigationThenOlder.Snapshot == SnapshotTiming.Expired && navigationThenOlder.SpeedMps is null,
            "navigation expiry blocks older telemetry source after clock fault");
        var navigationThenNewer = Step(navigationOnlyExpired.Epoch,
            Report(sample: 1_200_000_000UL, envelope: 1_220_000_000UL,
                navigationSample: 1_200_000_000UL), 1_240_000_000UL);
        Check(navigationThenNewer.Epoch.ClockFaulted &&
            navigationThenNewer.Snapshot == SnapshotTiming.ReportedOnly && navigationThenNewer.SpeedMps is null,
            "newer telemetry source after navigation expiry and clock fault is unknown");
        var noNavigationSource = Step(default,
            Report(sample: null, navigationSample: null), 1_250_000_001UL);
        Check(noNavigationSource.Epoch.ExpiredSnapshotHighWaterNs == 0 &&
            !noNavigationSource.NavigationSnapshotWithinLimit,
            "missing navigation timestamp cannot create expired evidence");
        var orphanNavigationSource = Step(default,
            Report(sample: null, navigation: null, navigationSample: 1_000_000_000UL), 1_250_000_001UL);
        Check(orphanNavigationSource.Epoch.ExpiredSnapshotHighWaterNs == 0 &&
            !orphanNavigationSource.NavigationSnapshotWithinLimit,
            "orphan navigation timestamp cannot create expired evidence");
        var negativeNavigation = Step(default,
            Report(sample: null, navigation: -1, navigationSample: 1_000_000_000UL), 1_250_000_001UL);
        Check(negativeNavigation.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "negative navigation duration cannot create expired evidence");
        var nanNavigation = Step(default,
            Report(sample: null, navigation: double.NaN, navigationSample: 1_000_000_000UL), 1_250_000_001UL);
        Check(nanNavigation.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "nonfinite navigation duration cannot create expired evidence");
        var zeroNavigation = Step(default,
            Report(sample: null, navigation: 0, navigationSample: 1_000_000_000UL), 1_250_000_001UL);
        Check(zeroNavigation.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "zero navigation duration is valid expired evidence");
        var navWithoutAge = Step(default,
            Report(sample: null, age: null, navigationSample: 1_000_000_000UL), 1_250_000_001UL);
        Check(navWithoutAge.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL &&
            navWithoutAge.Snapshot == SnapshotTiming.ReportedOnly,
            "valid navigation time can prove its source expired despite missing reported age");
        var navZeroEnvelope = Step(default,
            Report(sample: null, envelope: 0, navigationSample: 1_000_000_000UL), 1_250_000_001UL);
        Check(navZeroEnvelope.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "zero envelope cannot authenticate navigation expiry");
        var navFutureEnvelope = Step(default,
            Report(sample: null, envelope: 1_100_000_000UL, navigationSample: 1_000_000_000UL), 1_050_000_000UL);
        Check(navFutureEnvelope.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "future envelope cannot authenticate navigation expiry");
        var navAfterEnvelope = Step(default,
            Report(sample: null, envelope: 1_100_000_000UL, navigationSample: 1_100_000_001UL), 1_350_000_002UL);
        Check(navAfterEnvelope.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "navigation timestamp after envelope cannot create expired evidence");
        var navNoClock = Step(default,
            Report(sample: null, navigationSample: 1_000_000_000UL), null);
        Check(navNoClock.Epoch.ClockFaulted && navNoClock.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "untrusted clock cannot authenticate navigation expiry");
        var navFaultPrior = Step(rollback.Epoch,
            Report(sample: null, navigationSample: 1_200_000_000UL), 1_500_000_000UL);
        Check(navFaultPrior.Epoch.ClockFaulted &&
            navFaultPrior.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "latched clock fault cannot advance navigation watermark");


        var navFutureEnvelopeOldSample = Step(default,
            Report(sample: null, envelope: 2_000_000_000UL, navigationSample: 1_000_000_000UL),
            1_500_000_000UL);
        Check(navFutureEnvelopeOldSample.Envelope == StatusEnvelopeTiming.Future &&
            navFutureEnvelopeOldSample.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "future envelope blocks otherwise old navigation timestamp");
        var navZeroSource = Step(default,
            Report(sample: null, navigationSample: 0), 1_350_000_001UL);
        Check(navZeroSource.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "zero navigation source cannot advance expired watermark");
        var navOnlyBoundary = Step(default,
            Report(sample: null, navigationSample: 1_000_000_000UL), 1_250_000_000UL);
        Check(navOnlyBoundary.Epoch.ExpiredSnapshotHighWaterNs == 0 &&
            !navOnlyBoundary.NavigationSnapshotWithinLimit,
            "navigation without whole snapshot is withheld at exactly 250ms");
        var navExactBoundary = Step(default,
            Report(sample: 1_000_000_000UL, navigationSample: 1_000_000_000UL), 1_250_000_000UL);
        Check(navExactBoundary.Epoch.ExpiredSnapshotHighWaterNs == 0 &&
            navExactBoundary.NavigationSnapshotWithinLimit,
            "navigation snapshot exactly 250ms is not expired");
        var navMaxExpired = Step(default,
            Report(sample: null, envelope: ulong.MaxValue,
                navigationSample: ulong.MaxValue - 250_000_001UL), ulong.MaxValue);
        Check(navMaxExpired.Epoch.ExpiredSnapshotHighWaterNs == ulong.MaxValue - 250_000_001UL,
            "navigation uint64 expiry subtraction cannot wrap");


        var navOnlyMaxCurrent = Step(default,
            Report(sample: null, envelope: ulong.MaxValue, age: 0.0,
                navigationSample: ulong.MaxValue), ulong.MaxValue);
        Check(!navOnlyMaxCurrent.NavigationSnapshotWithinLimit &&
            navOnlyMaxCurrent.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "navigation without whole snapshot stays hidden at uint64 maximum");
        var navMaxCurrent = Step(default,
            Report(sample: ulong.MaxValue, envelope: ulong.MaxValue, age: 0.0,
                navigationSample: ulong.MaxValue), ulong.MaxValue);
        Check(navMaxCurrent.NavigationSnapshotWithinLimit &&
            navMaxCurrent.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "navigation uint64 maximum current sample does not overflow");


        var telemetryOnlyExpiry = Step(default,
            Report(navigationSample: null), 1_250_000_001UL);
        Check(telemetryOnlyExpiry.Snapshot == SnapshotTiming.Expired &&
            telemetryOnlyExpiry.Evidence == SnapshotEvidence.LocalSnapshotClock &&
            telemetryOnlyExpiry.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "telemetry-only snapshot expiry advances watermark");
        var telemetryOnlyOldEnvelope = Step(default,
            Report(navigationSample: null), 2_100_000_001UL);
        Check(telemetryOnlyOldEnvelope.Envelope == StatusEnvelopeTiming.Expired &&
            telemetryOnlyOldEnvelope.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "telemetry-only expired envelope advances watermark before return");

        var faultPolicyService = Step(default, Report(error: "TELEMETRY_STALE"), null);
        var faultPolicyServiceReplay = Step(faultPolicyService.Epoch, Report(), 1_200_000_000UL);
        Check(faultPolicyService.Snapshot == SnapshotTiming.Expired &&
            faultPolicyServiceReplay.Snapshot == SnapshotTiming.ReportedOnly &&
            faultPolicyServiceReplay.SpeedMps is null && faultPolicyServiceReplay.SpeedLimitMps is null &&
            faultPolicyServiceReplay.DistanceM is null && faultPolicyServiceReplay.ServiceErrorCode is null,
            "service-stale source cannot reappear when clock is faulted");
        var faultPolicyAge = Step(default, Report(age: 0.250000001), null);
        var faultPolicyAgeReplay = Step(faultPolicyAge.Epoch, Report(), 1_200_000_000UL);
        Check(faultPolicyAge.Snapshot == SnapshotTiming.Expired &&
            faultPolicyAge.Evidence == SnapshotEvidence.LocalReportedAgeThreshold &&
            faultPolicyAgeReplay.Snapshot == SnapshotTiming.ReportedOnly && faultPolicyAgeReplay.SpeedMps is null,
            "age-stale source cannot reappear when clock is faulted");
        var faultPolicyHealthy = Step(default, Report(), 1_150_000_000UL);
        var faultPolicyRollback = Step(faultPolicyHealthy.Epoch,
            Report(error: "TELEMETRY_STALE"), 1_140_000_000UL);
        var faultPolicyRollbackReplay = Step(faultPolicyRollback.Epoch, Report(), 1_160_000_000UL);
        Check(faultPolicyRollback.Epoch.ClockFaulted &&
            faultPolicyRollbackReplay.Snapshot == SnapshotTiming.ReportedOnly &&
            faultPolicyRollbackReplay.SpeedMps is null,
            "stale source cannot reappear after observed clock rollback");
        var faultPolicyClean = Step(default, Report(), null);
        Check(faultPolicyClean.Snapshot == SnapshotTiming.ReportedOnly &&
            faultPolicyClean.Envelope == StatusEnvelopeTiming.ClockUnknown &&
            faultPolicyClean.SpeedMps is null && faultPolicyClean.SpeedLimitMps is null &&
            faultPolicyClean.DistanceM is null,
            "faulted clock hides unknown values without calling them unavailable");
        var faultPolicySpoof = Step(default,
            Report(sample: ulong.MaxValue, envelope: ulong.MaxValue,
                error: "TELEMETRY_STALE", navigationSample: null), null);
        var faultPolicyAfterSpoof = Step(faultPolicySpoof.Epoch, Report(), 1_200_000_000UL);
        Check(faultPolicySpoof.Epoch.ExpiredSnapshotHighWaterNs == 0 &&
            faultPolicyAfterSpoof.Epoch.ExpiredSnapshotHighWaterNs == 0 &&
            faultPolicyAfterSpoof.Snapshot == SnapshotTiming.ReportedOnly && faultPolicyAfterSpoof.SpeedMps is null,
            "untrusted maximum cannot poison trusted high-water");
        var faultPolicyNoSource = Step(default,
            Report(sample: null, error: "TELEMETRY_STALE", navigationSample: null), null);
        var faultPolicyNoSourceReplay = Step(faultPolicyNoSource.Epoch, Report(), 1_200_000_000UL);
        Check(faultPolicyNoSourceReplay.Snapshot == SnapshotTiming.ReportedOnly &&
            faultPolicyNoSourceReplay.SpeedMps is null &&
            faultPolicyNoSourceReplay.Epoch.ExpiredSnapshotHighWaterNs == 0,
            "unidentifiable stale source stays hidden during fault");
        var faultPolicyLegacy = Step(default, Report(sample: null), 1_200_000_000UL);
        Check(faultPolicyLegacy.Snapshot == SnapshotTiming.ReportedOnly &&
            faultPolicyLegacy.SpeedMps is null && !faultPolicyLegacy.HasVerifiedPerChannelFreshness,
            "trusted clock preserves legacy report without displaying unverified values");
        Check(faultPolicyClean.ServiceReport?.SpeedMps == 10.0 &&
            faultPolicyClean.SpeedMps is null && faultPolicyClean.ServiceState == "ready" &&
            faultPolicyClean.ServiceErrorCode is null,
            "raw service report remains intact while display value is hidden");
        Check(!faultPolicyClean.NavigationSnapshotWithinLimit &&
            !faultPolicyClean.MayClaimCurrentControl && !faultPolicyClean.MayClaimCurrentPerception,
            "clock fault cannot authorize navigation control or perception");
        var faultPolicyPriorExpired = Step(default, Report(), 1_250_000_001UL);
        var faultPolicySpoofAfterTrust = Step(faultPolicyPriorExpired.Epoch,
            Report(sample: ulong.MaxValue, envelope: ulong.MaxValue,
                error: "TELEMETRY_STALE", navigationSample: null), null);
        Check(faultPolicySpoofAfterTrust.Epoch.ClockFaulted &&
            faultPolicySpoofAfterTrust.Epoch.ExpiredSnapshotHighWaterNs == 1_000_000_000UL,
            "untrusted maximum cannot change an existing trusted high-water");

        UiStatus ParseVisibilityPolicy(string version, object? source, bool includeSource,
            bool includeNavigation = false, object? navigationSample = null, double? reportAge = 0.1)
        {
            var telemetry = new Dictionary<string, object?>
            {
                ["speed_mps"] = 10.0, ["speed_limit_mps"] = 20.0,
                ["navigation_distance_m"] = 5000.0, ["telemetry_age_s"] = reportAge
            };
            if (includeSource) telemetry["telemetry_snapshot_timestamp_ns"] = source;
            if (includeNavigation)
            {
                telemetry["navigation_time_s"] = 3723.9;
                telemetry["navigation_time_sample_timestamp_ns"] = navigationSample;
            }
            var payload = new Dictionary<string, object?>
            {
                ["state"] = "ready", ["error_code"] = null, ["state_revision"] = 7,
                ["telemetry"] = telemetry
            };
            var message = new Dictionary<string, object?>
            {
                ["type"] = "status", ["version"] = version, ["id"] = "p-1",
                ["timestamp"] = "1100000000", ["payload"] = payload
            };
            return UiStatusProtocol.ParseStatus(JsonSerializer.SerializeToUtf8Bytes(message));
        }
        bool HiddenTelemetry(TelemetryPresentationDecision decision) =>
            decision.SpeedMps is null && decision.SpeedLimitMps is null && decision.DistanceM is null;

        foreach (string version in new[] { "1.0", "1.1", "1.2", "1.4" })
        {
            UiStatus parsed = ParseVisibilityPolicy(version, "1000000000", true);
            var presentation = Step(default, parsed, 1_200_000_000UL);
            Check(parsed.TelemetrySnapshotTimestampNs is null &&
                presentation.Snapshot == SnapshotTiming.ReportedOnly && HiddenTelemetry(presentation) &&
                presentation.ServiceReport?.SpeedMps == 10.0,
                "unverified source stays hidden for version " + version);
        }

        UiStatus oldV13 = ParseVisibilityPolicy("1.3", null, false,
            includeNavigation: true, navigationSample: "1000000000");
        var navOnlyPolicy = Step(default, oldV13, 1_200_000_000UL);
        Check(navOnlyPolicy.Snapshot == SnapshotTiming.ReportedOnly && HiddenTelemetry(navOnlyPolicy) &&
            !navOnlyPolicy.NavigationSnapshotWithinLimit && navOnlyPolicy.ServiceReport?.SpeedMps == 10.0 &&
            navOnlyPolicy.ServiceReport?.NavigationTimeS == 3723.9 &&
            navOnlyPolicy.ServiceReport?.NavigationTimeSampleTimestampNs == 1_000_000_000UL,
            "navigation-only timing withholds display while preserving the raw service report");

        UiStatus nullSource = ParseVisibilityPolicy("1.3", null, true,
            includeNavigation: true, navigationSample: "1000000000");
        var nullSourcePolicy = Step(default, nullSource, 1_200_000_000UL);
        Check(nullSourcePolicy.Snapshot == SnapshotTiming.ReportedOnly && HiddenTelemetry(nullSourcePolicy) &&
            nullSourcePolicy.ServiceReport?.SpeedMps == 10.0,
            "explicit null source hides telemetry without mutating report");

        foreach (object invalidSource in new object[]
        {
            "0", "01", "not-a-number", 42, "18446744073709551616", "1100000001"
        })
        {
            UiStatus parsed = ParseVisibilityPolicy("1.3", invalidSource, true,
                includeNavigation: true, navigationSample: "1000000000");
            var presentation = Step(default, parsed, 1_200_000_000UL);
            Check(parsed.TelemetrySnapshotTimestampNs is null &&
                presentation.Snapshot == SnapshotTiming.ReportedOnly && HiddenTelemetry(presentation) &&
                presentation.ServiceReport?.SpeedMps == 10.0,
                "invalid source hides telemetry: " + invalidSource);
        }

        UiStatus futureSourceOnly = ParseVisibilityPolicy("1.3", "1100000001", true);
        var futureSourceOnlyDecision = Step(default, futureSourceOnly, 1_200_000_000UL);
        Check(futureSourceOnly.TelemetrySnapshotTimestampNs is null &&
            futureSourceOnly.NavigationTimeSampleTimestampNs is null &&
            futureSourceOnlyDecision.Snapshot == SnapshotTiming.ReportedOnly &&
            HiddenTelemetry(futureSourceOnlyDecision) &&
            futureSourceOnlyDecision.ServiceReport?.SpeedMps == 10.0 &&
            futureSourceOnlyDecision.ServiceReport?.SpeedLimitMps == 20.0 &&
            futureSourceOnlyDecision.ServiceReport?.DistanceM == 5000.0,
            "future source without navigation is rejected and values are hidden");

        UiStatus mismatched = ParseVisibilityPolicy("1.3", "1000000000", true,
            includeNavigation: true, navigationSample: "1000000001");
        var mismatchPolicy = Step(default, mismatched, 1_200_000_000UL);
        Check(mismatched.TelemetrySnapshotTimestampNs is null &&
            mismatched.NavigationTimeSampleTimestampNs is null &&
            mismatchPolicy.Snapshot == SnapshotTiming.ReportedOnly && HiddenTelemetry(mismatchPolicy) &&
            !mismatchPolicy.NavigationSnapshotWithinLimit && mismatchPolicy.ServiceReport?.SpeedMps == 10.0,
            "conflicting source timestamps hide telemetry");

        UiStatus ageMissing = ParseVisibilityPolicy("1.3", "1000000000", true,
            includeNavigation: true, navigationSample: "1000000000", reportAge: null);
        var ageMissingPolicy = Step(default, ageMissing, 1_200_000_000UL);
        Check(ageMissingPolicy.Snapshot == SnapshotTiming.ReportedOnly &&
            HiddenTelemetry(ageMissingPolicy) && !ageMissingPolicy.NavigationSnapshotWithinLimit &&
            ageMissingPolicy.ServiceReport?.SpeedMps == 10.0,
            "missing age hides telemetry despite a source timestamp");

        var nonfiniteAgePolicy = Step(default, Report(age: double.NaN), 1_200_000_000UL);
        Check(nonfiniteAgePolicy.Snapshot == SnapshotTiming.ReportedOnly &&
            HiddenTelemetry(nonfiniteAgePolicy) && nonfiniteAgePolicy.ServiceReport?.SpeedMps == 10.0,
            "nonfinite reported age hides telemetry");
        var negativeAgePolicy = Step(default, Report(age: -0.1), 1_200_000_000UL);
        Check(negativeAgePolicy.Snapshot == SnapshotTiming.ReportedOnly &&
            HiddenTelemetry(negativeAgePolicy) && negativeAgePolicy.ServiceReport?.SpeedMps == 10.0,
            "negative reported age hides telemetry");

        var faultPolicyUnknown = Step(default, Report(), null);
        Check(faultPolicyUnknown.Epoch.ClockFaulted &&
            faultPolicyUnknown.Snapshot == SnapshotTiming.ReportedOnly &&
            HiddenTelemetry(faultPolicyUnknown) && faultPolicyUnknown.ServiceReport?.SpeedMps == 10.0 &&
            !faultPolicyUnknown.NavigationSnapshotWithinLimit && !faultPolicyUnknown.MayClaimCurrentControl &&
            !faultPolicyUnknown.MayClaimCurrentPerception,
            "untrusted clock hides telemetry and current observation claims");

        var beyondPolicy = Step(default, Report(), 1_250_000_001UL);
        Check(beyondPolicy.Snapshot == SnapshotTiming.Expired && HiddenTelemetry(beyondPolicy) &&
            beyondPolicy.ServiceReport?.SpeedMps == 10.0,
            "source past 250ms stays hidden");
        var boundaryPolicy = Step(default, Report(), 1_250_000_000UL);
        Check(boundaryPolicy.Snapshot == SnapshotTiming.WithinLimit &&
            boundaryPolicy.SpeedMps == 10.0 && boundaryPolicy.SpeedLimitMps == 20.0 &&
            boundaryPolicy.DistanceM == 5000.0 && !boundaryPolicy.HasVerifiedPerChannelFreshness,
            "source exactly 250ms permits values but not per-channel freshness");

        var missingSpeedPolicy = Step(default, Report(speed: null), 1_200_000_000UL);
        Check(missingSpeedPolicy.Snapshot == SnapshotTiming.WithinLimit &&
            missingSpeedPolicy.SpeedMps is null && missingSpeedPolicy.SpeedLimitMps == 20.0 &&
            missingSpeedPolicy.DistanceM == 5000.0, "valid limit and distance are independent of speed");
        var missingLimitPolicy = Step(default, Report(limit: null), 1_200_000_000UL);
        Check(missingLimitPolicy.Snapshot == SnapshotTiming.WithinLimit &&
            missingLimitPolicy.SpeedMps == 10.0 && missingLimitPolicy.SpeedLimitMps is null &&
            missingLimitPolicy.DistanceM == 5000.0, "valid speed and distance are independent of limit");
        var missingDistancePolicy = Step(default, Report(distance: null), 1_200_000_000UL);
        Check(missingDistancePolicy.Snapshot == SnapshotTiming.WithinLimit &&
            missingDistancePolicy.SpeedMps == 10.0 && missingDistancePolicy.SpeedLimitMps == 20.0 &&
            missingDistancePolicy.DistanceM is null, "valid speed and limit are independent of distance");

        return (total, failures.ToArray());
    }
}

