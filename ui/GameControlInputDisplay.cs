// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_Source_Code
using System.Globalization;

namespace ETS2AP.Ui;

// Informational game telemetry only; these values never authorize control.
internal sealed class GameControlInputDisplay
{
    private const ulong MaximumAgeNs = 250_000_000UL;
    private ulong _lastNowNs, _lastSourceNs;
    private bool _clockFaulted;

    internal GameControlInputs? Project(UiStatus? status, ulong nowNs, bool gameForeground,
        bool connectionLive, bool sharedClockHealthy)
    {
        if (_clockFaulted || !sharedClockHealthy || nowNs == 0 ||
            (_lastNowNs != 0 && nowNs < _lastNowNs))
        {
            _clockFaulted = true;
            return null;
        }
        _lastNowNs = nowNs;
        if (!gameForeground || !connectionLive || status is null ||
            status.MessageVersion != "1.3" || status.NegotiatedVersion != "1.3" ||
            !status.HasAgreedVersion || !UiStatusFreshness.IsFresh(status, nowNs) ||
            status.ErrorCode is "TELEMETRY_UNAVAILABLE" or "TELEMETRY_STALE" or "GAME_NOT_RUNNING" ||
            status.TelemetrySnapshotTimestampNs is not ulong source || source == 0 ||
            source > status.TimestampNs || !HasCurrentAxisTiming(status, nowNs) ||
            (status.NavigationTimeSampleTimestampNs is ulong navigation && navigation != source) ||
            status.ControlInputs is not GameControlInputs inputs || source < _lastSourceNs)
            return null;

        var filtered = new GameControlInputs(ValidRatio(inputs.Steering, -1),
            ValidRatio(inputs.Throttle, 0), ValidRatio(inputs.Brake, 0));
        if (filtered.Steering is not null || filtered.Throttle is not null || filtered.Brake is not null)
            _lastSourceNs = source;
        return filtered;
    }

    internal static bool HasCurrentAxisTiming(UiStatus status, ulong nowNs)
    {
        if (status.TelemetrySnapshotTimestampNs is not ulong source || source > nowNs || nowNs - source > MaximumAgeNs ||
            status.TimestampNs > nowNs || status.AgeS is not double age || !double.IsFinite(age) || age < 0)
            return false;
        // The service samples its reported age before producing the envelope.
        ulong elapsedNs = nowNs - status.TimestampNs;
        return elapsedNs <= MaximumAgeNs && age <= (MaximumAgeNs - elapsedNs) / 1_000_000_000.0;
    }

    internal static string Format(GameControlInputs? inputs, string format, CultureInfo culture) =>
        string.Format(culture, format, FormatAxis(inputs?.Steering, culture),
            FormatAxis(inputs?.Throttle, culture), FormatAxis(inputs?.Brake, culture));

    private static string FormatAxis(double? ratio, CultureInfo culture) =>
        ratio is double value ? value.ToString("P0", culture) : "--";

    private static double? ValidRatio(double? value, double minimum) =>
        value is double ratio && double.IsFinite(ratio) && ratio >= minimum && ratio <= 1
            ? ratio == 0 ? 0 : ratio : null;
}
