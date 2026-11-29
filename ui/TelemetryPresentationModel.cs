// Edited by: OpenAI-Codex_resume_ui
// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
namespace ETS2AP.Ui;

internal enum StatusEnvelopeTiming { NoReport, WithinLimit, Expired, Invalid, Future, ClockUnknown }
// WithinLimit describes the whole snapshot timestamp, not individual channel freshness.
internal enum SnapshotTiming { NoReport, ReportedOnly, WithinLimit, Expired }
internal enum SnapshotEvidence
{
    None,
    LocalSnapshotClock,
    ServiceReportedError,
    LocalReportedAgeThreshold,
    PreviouslyExpiredSource,
    ConflictingSources
}

// The caller must retain and serialize this state across events in the same QPC epoch.
// Resetting it starts a new, unproven epoch and loses rollback and replay evidence.
internal readonly record struct PresentationEpoch(
    ulong LastTrustedNowNs, bool ClockFaulted, ulong ExpiredSnapshotHighWaterNs);

internal sealed record TelemetryPresentationDecision(
    PresentationEpoch Epoch,
    UiStatus? ServiceReport,
    StatusEnvelopeTiming Envelope,
    SnapshotTiming Snapshot,
    SnapshotEvidence Evidence,
    bool NavigationSnapshotWithinLimit,
    double? SpeedMps,
    double? SpeedLimitMps,
    double? DistanceM)
{
    internal string? ServiceState => ServiceReport?.State;
    internal string? ServiceErrorCode => ServiceReport?.ErrorCode;
    internal bool HasVerifiedPerChannelFreshness => false;
    internal bool MayClaimCurrentControl => false;
    internal bool MayClaimCurrentPerception => false;
}

// Evaluation uses no clock, UI, transport, or other external side effect.
internal static class TelemetryPresentationModel
{
    private const ulong MaximumStatusAgeNs = 1_000_000_000;
    private const ulong MaximumSnapshotAgeNs = 250_000_000;

    internal static TelemetryPresentationDecision Evaluate(
        PresentationEpoch previous, UiStatus? report, ulong? observedNowNs)
    {
        ulong lastNow = previous.LastTrustedNowNs;
        bool clockFaulted = previous.ClockFaulted;
        ulong? trustedNow = null;
        if (!clockFaulted)
        {
            if (observedNowNs is not ulong now || now == 0 || (lastNow != 0 && now < lastNow))
                clockFaulted = true;
            else
            {
                lastNow = now;
                trustedNow = now;
            }
        }

        ulong previousExpired = previous.ExpiredSnapshotHighWaterNs;
        ulong expiredHighWater = previousExpired;
        if (report is null)
            return new(new PresentationEpoch(lastNow, clockFaulted, expiredHighWater), null,
                StatusEnvelopeTiming.NoReport, SnapshotTiming.NoReport, SnapshotEvidence.None,
                false, null, null, null);

        StatusEnvelopeTiming envelope = report.TimestampNs == 0 ? StatusEnvelopeTiming.Invalid
            : trustedNow is not ulong current ? StatusEnvelopeTiming.ClockUnknown
            : report.TimestampNs > current ? StatusEnvelopeTiming.Future
            : current - report.TimestampNs > MaximumStatusAgeNs ? StatusEnvelopeTiming.Expired
            : StatusEnvelopeTiming.WithinLimit;

        ulong? rawSnapshot = report.TelemetrySnapshotTimestampNs is ulong s && s != 0 ? s : null;
        ulong? rawNavigation = report.NavigationTimeSampleTimestampNs is ulong n && n != 0 ? n : null;
        bool conflict = rawSnapshot is ulong first && rawNavigation is ulong second && first != second;
        ulong? snapshot = !conflict && rawSnapshot is ulong sample && report.TimestampNs != 0 &&
            sample <= report.TimestampNs ? sample : null;
        ulong? navigation = !conflict && rawNavigation is ulong nav && report.TimestampNs != 0 &&
            nav <= report.TimestampNs ? nav : null;

        bool validAge = report.AgeS is double age && double.IsFinite(age) && age >= 0;
        bool reportedAgeExpired = validAge && report.AgeS!.Value > 0.25;
        bool serviceReportedStale = report.ErrorCode == "TELEMETRY_STALE";
        bool orderedSnapshot = snapshot is ulong ordered && trustedNow is ulong time &&
            report.TimestampNs <= time;
        bool expiredByClock = orderedSnapshot &&
            trustedNow!.Value - snapshot!.Value > MaximumSnapshotAgeNs;
        if (orderedSnapshot && (expiredByClock || reportedAgeExpired || serviceReportedStale) &&
            snapshot!.Value > expiredHighWater)
            expiredHighWater = snapshot.Value;
        bool validNavigationDuration = report.NavigationTimeS is double duration &&
            double.IsFinite(duration) && duration >= 0;
        if (validNavigationDuration && navigation is ulong expiredNavigation &&
            trustedNow is ulong navigationClock && report.TimestampNs <= navigationClock &&
            navigationClock - expiredNavigation > MaximumSnapshotAgeNs &&
            expiredNavigation > expiredHighWater)
            expiredHighWater = expiredNavigation;

        SnapshotTiming timing;
        SnapshotEvidence evidence;
        if (serviceReportedStale)
            (timing, evidence) = (SnapshotTiming.Expired, SnapshotEvidence.ServiceReportedError);
        else if (reportedAgeExpired)
            (timing, evidence) = (SnapshotTiming.Expired, SnapshotEvidence.LocalReportedAgeThreshold);
        else if (snapshot is ulong prior && prior <= previousExpired)
            (timing, evidence) = (SnapshotTiming.Expired, SnapshotEvidence.PreviouslyExpiredSource);
        else if (expiredByClock)
            (timing, evidence) = (SnapshotTiming.Expired, SnapshotEvidence.LocalSnapshotClock);
        else if (envelope == StatusEnvelopeTiming.WithinLimit && orderedSnapshot && validAge)
            (timing, evidence) = (SnapshotTiming.WithinLimit, SnapshotEvidence.LocalSnapshotClock);
        else
            (timing, evidence) = (SnapshotTiming.ReportedOnly,
                conflict ? SnapshotEvidence.ConflictingSources : SnapshotEvidence.None);

        bool allowValues = timing != SnapshotTiming.Expired &&
            envelope is not (StatusEnvelopeTiming.Expired or StatusEnvelopeTiming.Invalid or
                StatusEnvelopeTiming.Future);
        // A latched clock fault cannot distinguish a new source from an expired replay.
        if (clockFaulted) allowValues = false;
        // Unverified source timing must not produce displayable telemetry.
        if (timing != SnapshotTiming.WithinLimit) allowValues = false;
        bool navigationWithin = envelope == StatusEnvelopeTiming.WithinLimit &&
            timing == SnapshotTiming.WithinLimit && validAge && report.AgeS!.Value <= 0.25 &&
            validNavigationDuration && navigation is ulong navigationNs &&
            navigationNs > expiredHighWater && trustedNow is ulong nowNs &&
            nowNs - navigationNs <= MaximumSnapshotAgeNs;

        return new(new PresentationEpoch(lastNow, clockFaulted, expiredHighWater), report,
            envelope, timing, evidence, navigationWithin,
            allowValues ? ValidValue(report.SpeedMps) : null,
            allowValues ? ValidValue(report.SpeedLimitMps) : null,
            allowValues ? ValidValue(report.DistanceM) : null);
    }

    private static double? ValidValue(double? value) =>
        value is double number && double.IsFinite(number) && number >= 0 ? number : null;
}

