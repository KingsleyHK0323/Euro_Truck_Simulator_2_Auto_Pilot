// Edited by: OpenAI-Codex_guard_review
// Edited by: OpenAI-Codex_setup_response
// Edited by: OpenAI-Codex_traffic_display
// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex
using System.Diagnostics.CodeAnalysis;
using System.Globalization;
using System.IO;
using System.Text.Json;

namespace ETS2AP.Ui;

internal sealed record UiStatus(string State, string? ErrorCode, long Revision,
    double? SpeedMps, double? SpeedLimitMps, double? DistanceM, double? AgeS,
    PerceptionStatus? Perception, NativeControlStatus? Control,
    ulong TimestampNs, double? NavigationTimeS, ulong? NavigationTimeSampleTimestampNs)
{
    // Edited by: OpenAI-Codex_resume_ui
    internal ulong? TelemetrySnapshotTimestampNs { get; init; }
    internal GameControlInputs? ControlInputs { get; init; }
    internal GameControlResponse? ControlResponse { get; init; }
    internal UiStatusEventIdentity? EventIdentity { get; init; }
    internal string? MessageVersion { get; init; }
    internal string? NegotiatedVersion { get; init; }
    internal bool HasAgreedVersion =>
        NegotiatedVersion is "1.0" or "1.1" or "1.2" or "1.3" &&
        string.Equals(MessageVersion, NegotiatedVersion, StringComparison.Ordinal);
}

internal sealed record PerceptionStatus(bool FrameValid, double? FrameAgeS,
    bool GameFocused, bool InputMonitorHealthy, bool ManualInputActive,
    double? LaneConfidence, bool? FrontClear)
{
    internal ulong? ObservationTimestampNs { get; init; }
    internal bool GameTrafficCaution { get; init; }
    internal string? SignalCaution { get; init; }
}

internal sealed record NativeControlStatus(string Connection, string? State, string? Reason);
internal sealed record GameControlInputs(double? Steering, double? Throttle, double? Brake)
{
    internal bool IsComplete => Steering is >= -1 and <= 1 && Throttle is >= 0 and <= 1 && Brake is >= 0 and <= 1;
}
internal sealed record GameControlResponse(ulong ObservedNs, GameControlInputs Axes);
internal readonly record struct UiStatusEventIdentity(long Epoch, long Generation, long Sequence)
{
    internal static bool Matches([NotNullWhen(true)] UiStatus? status, long epoch, long generation, long sequence) =>
        epoch > 0 && generation > 0 && sequence > 0 && status?.EventIdentity is UiStatusEventIdentity identity &&
        identity.Epoch == epoch && identity.Generation == generation && identity.Sequence == sequence;
}

internal static class UiStatusProtocol
{
    internal const int MaxFrameBytes = 65_536;

    private static bool IsVersionSyntaxValid(string version)
    {
        int dot = version.IndexOf('.');
        return version.Length <= 16 && dot > 0 && dot < version.Length - 1 &&
            version.Take(dot).All(char.IsAsciiDigit) &&
            version.Skip(dot + 1).All(char.IsAsciiDigit);
    }

    internal static string ReadType(ReadOnlySpan<byte> json) => ReadType(json, out _, out _);

    internal static string ReadType(ReadOnlySpan<byte> json, out string version) =>
        ReadType(json, out version, out _);

    internal static string ReadType(ReadOnlySpan<byte> json, out string version, out string id)
    {
        if (json.Length is < 1 or > MaxFrameBytes) throw new InvalidDataException("Invalid UI frame length.");
        using var document = JsonDocument.Parse(json.ToArray(), new JsonDocumentOptions { MaxDepth = 16 });
        JsonElement root = document.RootElement;
        CheckObjects(root);
        if (root.ValueKind != JsonValueKind.Object) throw new InvalidDataException("Invalid UI envelope.");
        string type = RequiredString(root, "type");
        version = RequiredString(root, "version");
        id = RequiredString(root, "id");
        string timestamp = RequiredString(root, "timestamp");
        if (type.Length > 64 || !IsVersionSyntaxValid(version) ||
            id.Length is < 1 or > 64 || !id.All(character => char.IsAsciiLetterOrDigit(character) || character is '.' or '_' or '-') ||
            !(id.StartsWith("u-", StringComparison.Ordinal) || id.StartsWith("p-", StringComparison.Ordinal)) ||
            !ulong.TryParse(timestamp, System.Globalization.NumberStyles.None,
                System.Globalization.CultureInfo.InvariantCulture, out _) ||
            (timestamp.Length > 1 && timestamp[0] == '0') ||
            root.GetProperty("payload").ValueKind != JsonValueKind.Object)
            throw new InvalidDataException("Invalid UI envelope.");
        return type;
    }

    internal static UiStatus ParseStatus(ReadOnlySpan<byte> json) => ParseStatus(json, null);

    internal static UiStatus ParseStatus(ReadOnlySpan<byte> json, string? negotiatedVersion) =>
        ParseStatus(json, negotiatedVersion, null);

    // A u- status is accepted only after the connection matches an outstanding request.
    internal static UiStatus ParseStatus(ReadOnlySpan<byte> json, string? negotiatedVersion,
        string? matchedResponseId)
    {
        if (json.Length is < 1 or > MaxFrameBytes) throw new InvalidDataException("Invalid UI frame length.");
        using var document = JsonDocument.Parse(json.ToArray(), new JsonDocumentOptions { MaxDepth = 16 });
        CheckObjects(document.RootElement);
        JsonElement root = document.RootElement;
        if (root.ValueKind != JsonValueKind.Object || RequiredString(root, "type") != "status" ||
            !IsVersionSyntaxValid(RequiredString(root, "version")) ||
            !RequiredString(root, "version").StartsWith("1.", StringComparison.Ordinal) ||
            !(RequiredString(root, "id").StartsWith("p-", StringComparison.Ordinal) ||
                (matchedResponseId is not null && matchedResponseId.StartsWith("u-", StringComparison.Ordinal) &&
                 string.Equals(RequiredString(root, "id"), matchedResponseId, StringComparison.Ordinal))))
            throw new InvalidDataException("Invalid status envelope.");
        string timestamp = RequiredString(root, "timestamp");
        if (!ulong.TryParse(timestamp, NumberStyles.None,
                CultureInfo.InvariantCulture, out ulong timestampNs) ||
            (timestamp.Length > 1 && timestamp[0] == '0'))
            throw new InvalidDataException("Invalid status timestamp.");
        JsonElement payload = root.GetProperty("payload");
        string state = RequiredString(payload, "state");
        if (state is not ("ready" or "engaged" or "manual_override" or "fault"))
            throw new InvalidDataException("Invalid control state.");
        JsonElement error = payload.GetProperty("error_code");
        string? code = error.ValueKind == JsonValueKind.Null ? null : error.GetString();
        long revision = payload.GetProperty("state_revision").GetInt64();
        if (revision < 0) throw new InvalidDataException("Invalid state revision.");
        JsonElement telemetry = payload.GetProperty("telemetry");
        string messageVersion = RequiredString(root, "version");
        bool parseOptional = negotiatedVersion is null ||
            string.Equals(negotiatedVersion, messageVersion, StringComparison.Ordinal);
        PerceptionStatus? perception = null;
        NativeControlStatus? control = null;
        if (parseOptional && payload.TryGetProperty("perception", out JsonElement perceptionElement))
        {
            bool frameValid = RequiredBoolean(perceptionElement, "frame_valid");
            double? frameAge = OptionalNullableNonnegative(perceptionElement, "frame_age_s");
            bool gameFocused = RequiredBoolean(perceptionElement, "game_focused");
            bool monitorHealthy = RequiredBoolean(perceptionElement, "input_monitor_healthy");
            bool manualInput = RequiredBoolean(perceptionElement, "manual_input_active");
            double? confidence = OptionalNullableNonnegative(perceptionElement, "lane_confidence");
            if (confidence is > 1.0)
                throw new InvalidDataException("Invalid lane confidence.");
            bool? frontClear = OptionalNullableBoolean(perceptionElement, "front_clear");
            bool gameTrafficCaution = false;
            string? signalCaution = null;
            if (negotiatedVersion == "1.3" && messageVersion == "1.3")
            {
                if (perceptionElement.TryGetProperty("game_traffic_caution", out JsonElement caution))
                {
                    if (caution.ValueKind != JsonValueKind.True)
                        throw new InvalidDataException("A game traffic caution must be true when present.");
                    gameTrafficCaution = true;
                }
                if (perceptionElement.TryGetProperty("signal_caution", out JsonElement signal))
                {
                    signalCaution = signal.ValueKind == JsonValueKind.String ? signal.GetString() : null;
                    if (signalCaution is not ("image" or "game" or "both"))
                        throw new InvalidDataException("Invalid signal caution source.");
                }
                if ((gameTrafficCaution || signalCaution is not null) && frontClear is true)
                    frontClear = null;
            }
            perception = new PerceptionStatus(frameValid, frameAge, gameFocused,
                monitorHealthy, manualInput, confidence, frontClear)
            {
                ObservationTimestampNs = OptionalTimestamp(perceptionElement, "observation_timestamp_ns"),
                GameTrafficCaution = gameTrafficCaution,
                SignalCaution = signalCaution
            };
        }
        if (parseOptional && payload.TryGetProperty("control", out JsonElement controlElement))
        {
            if (controlElement.ValueKind != JsonValueKind.Object)
                throw new InvalidDataException("Invalid native control status.");
            string connection = RequiredString(controlElement, "connection");
            string? nativeState = OptionalNullableString(controlElement, "state");
            string? reason = OptionalNullableString(controlElement, "reason");
            if (connection is not ("not_configured" or "disconnected" or "connected") ||
                nativeState is not null and not ("disengaged" or "engaged" or
                    "manual_override_latched" or "timeout" or "rejected") ||
                reason is not null and not ("none" or "manual_input" or "command_timeout" or
                    "malformed_packet" or "version_mismatch" or "client_disconnected" or
                    "telemetry_unavailable") ||
                (connection == "connected" && (nativeState is null || reason is null)) ||
                (connection != "connected" && (nativeState is not null || reason is not null)))
                throw new InvalidDataException("Invalid native control status.");
            control = new NativeControlStatus(connection, nativeState, reason);
        }
        ulong? navigationTimestamp = OptionalNavigationTimestamp(telemetry);
        ulong? telemetryTimestamp = messageVersion == "1.3"
            ? OptionalTimestamp(telemetry, "telemetry_snapshot_timestamp_ns") : null;
        if (navigationTimestamp is ulong navigationSample &&
            telemetryTimestamp is ulong telemetrySample &&
            navigationSample != telemetrySample)
        {
            navigationTimestamp = null;
            telemetryTimestamp = null;
        }
        if (telemetryTimestamp is ulong sourceTimestamp &&
            (timestampNs == 0 || sourceTimestamp > timestampNs))
            telemetryTimestamp = null;

        return new UiStatus(state, code, revision,
            OptionalNonnegative(telemetry, "speed_mps"),
            OptionalNonnegative(telemetry, "speed_limit_mps"),
            OptionalNonnegative(telemetry, "navigation_distance_m"),
            OptionalNonnegative(telemetry, "telemetry_age_s"), perception, control,
            timestampNs, OptionalNavigationTime(telemetry),
            navigationTimestamp) { TelemetrySnapshotTimestampNs = telemetryTimestamp,
                ControlInputs = negotiatedVersion == "1.3" && messageVersion == "1.3"
                    ? OptionalGameControlInputs(telemetry) : null,
                ControlResponse = negotiatedVersion == "1.3" && messageVersion == "1.3"
                    ? OptionalGameControlResponse(telemetry, telemetryTimestamp) : null,
                MessageVersion = messageVersion, NegotiatedVersion = negotiatedVersion };
    }

    private static GameControlResponse? OptionalGameControlResponse(JsonElement telemetry, ulong? snapshot)
    {
        if (snapshot is not ulong source || !telemetry.TryGetProperty("control_response", out JsonElement response) ||
            response.ValueKind != JsonValueKind.Object || OptionalTimestamp(response, "observed_ns") is not ulong observed ||
            observed > source || ReadGameControlAxes(response) is not { IsComplete: true } axes) return null;
        return new GameControlResponse(observed, axes);
    }

    private static GameControlInputs? OptionalGameControlInputs(JsonElement telemetry)
    {
        if (!telemetry.TryGetProperty("control_inputs", out JsonElement inputs) ||
            inputs.ValueKind != JsonValueKind.Object) return null;
        return ReadGameControlAxes(inputs);
    }

    private static GameControlInputs ReadGameControlAxes(JsonElement inputs) =>
        new(InputRatio(inputs, "steering", -1),
            InputRatio(inputs, "throttle", 0), InputRatio(inputs, "brake", 0));

    private static double? InputRatio(JsonElement inputs, string name, double minimum)
    {
        if (!inputs.TryGetProperty(name, out JsonElement field) || field.ValueKind != JsonValueKind.Number ||
            !field.TryGetDouble(out double value) || !double.IsFinite(value) || value < minimum || value > 1)
            return null;
        return value == 0 ? 0 : value;
    }

    internal static string ValidateHelloAck(ReadOnlySpan<byte> json, string requestId)
    {
        if (json.Length is < 1 or > MaxFrameBytes) throw new InvalidDataException("Invalid UI frame length.");
        _ = ReadType(json);
        using var document = JsonDocument.Parse(json.ToArray(), new JsonDocumentOptions { MaxDepth = 16 });
        CheckObjects(document.RootElement);
        JsonElement root = document.RootElement;
        if (RequiredString(root, "type") != "hello_ack" || RequiredString(root, "id") != requestId ||
            RequiredString(root, "version") != RequiredString(root.GetProperty("payload"), "selected_version") ||
            RequiredString(root.GetProperty("payload"), "selected_version") is not ("1.0" or "1.1" or "1.2" or "1.3"))
            throw new InvalidDataException("Invalid UI handshake.");
        return RequiredString(root.GetProperty("payload"), "selected_version");
    }

    // Edited by: OpenAI-Codex_resume_ui
    private static ulong? OptionalTimestamp(JsonElement container, string name)
    {
        if (!container.TryGetProperty(name, out JsonElement field) ||
            field.ValueKind != JsonValueKind.String)
            return null;
        string? text = field.GetString();
        if (string.IsNullOrEmpty(text) || text.Length > 20 || (text.Length > 1 && text[0] == '0'))
            return null;
        foreach (char character in text)
            if (character < '0' || character > '9') return null;
        if (!ulong.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out ulong timestamp) ||
            timestamp == 0)
            return null;
        return timestamp;
    }

    private static double? OptionalNavigationTime(JsonElement telemetry)
    {
        if (!telemetry.TryGetProperty("navigation_time_s", out JsonElement field) ||
            field.ValueKind != JsonValueKind.Number || !field.TryGetDouble(out double value) ||
            !double.IsFinite(value) || value < 0)
            return null;
        return value;
    }

    private static ulong? OptionalNavigationTimestamp(JsonElement telemetry)
    {
        if (!telemetry.TryGetProperty("navigation_time_sample_timestamp_ns", out JsonElement field) ||
            field.ValueKind != JsonValueKind.String)
            return null;
        string? text = field.GetString();
        if (string.IsNullOrEmpty(text) || (text.Length > 1 && text[0] == '0') ||
            !ulong.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out ulong timestamp) ||
            timestamp == 0)
            return null;
        return timestamp;
    }
    private static double? OptionalNonnegative(JsonElement value, string name)
    {
        JsonElement field = value.GetProperty(name);
        if (field.ValueKind == JsonValueKind.Null) return null;
        double number = field.GetDouble();
        if (!double.IsFinite(number) || number < 0) throw new InvalidDataException("Invalid telemetry value.");
        return number;
    }

    private static double? OptionalNullableNonnegative(JsonElement value, string name)
    {
        JsonElement field = value.GetProperty(name);
        if (field.ValueKind == JsonValueKind.Null) return null;
        double number = field.GetDouble();
        if (!double.IsFinite(number) || number < 0) throw new InvalidDataException("Invalid perception value.");
        return number;
    }

    private static bool RequiredBoolean(JsonElement value, string name)
    {
        JsonElement field = value.GetProperty(name);
        return field.ValueKind switch
        {
            JsonValueKind.True => true,
            JsonValueKind.False => false,
            _ => throw new InvalidDataException("Invalid perception flag.")
        };
    }

    private static bool? OptionalNullableBoolean(JsonElement value, string name)
    {
        JsonElement field = value.GetProperty(name);
        return field.ValueKind switch
        {
            JsonValueKind.True => true,
            JsonValueKind.False => false,
            JsonValueKind.Null => null,
            _ => throw new InvalidDataException("Invalid perception classification.")
        };
    }

    private static string? OptionalNullableString(JsonElement value, string name)
    {
        JsonElement field = value.GetProperty(name);
        return field.ValueKind == JsonValueKind.Null ? null : RequiredString(value, name);
    }

    private static string RequiredString(JsonElement value, string name)
    {
        string? result = value.GetProperty(name).GetString();
        return string.IsNullOrWhiteSpace(result) ? throw new InvalidDataException("Missing UI field.") : result;
    }

    private static void CheckObjects(JsonElement value)
    {
        if (value.ValueKind == JsonValueKind.Object)
        {
            var names = new HashSet<string>(StringComparer.Ordinal);
            foreach (JsonProperty property in value.EnumerateObject())
            {
                if (!names.Add(property.Name) || names.Count > 64)
                    throw new InvalidDataException("Duplicate or excessive JSON members.");
                CheckObjects(property.Value);
            }
        }
        else if (value.ValueKind == JsonValueKind.Array)
        {
            foreach (JsonElement item in value.EnumerateArray()) CheckObjects(item);
        }
        else if (value.ValueKind == JsonValueKind.Number &&
                 (!value.TryGetDouble(out double number) || !double.IsFinite(number)))
            throw new InvalidDataException("Nonfinite JSON number.");
    }
}

internal sealed class NavigationTimeDisplay
{
    private const ulong MaximumSampleAgeNs = 250_000_000;
    private const int MaximumDisplayCharacters = 32;
    private UiStatus? _status;
    private ulong _lastObservedNowNs;
    private bool _clockFaulted;
    private bool _observedSinceStatus;

    internal void SetStatus(UiStatus? status)
    {
        _status = status;
        _observedSinceStatus = false;
    }

    internal bool TryGetObservedNow(out ulong nowNs)
    {
        nowNs = 0;
        if (_clockFaulted || _status is null || !_observedSinceStatus) return false;
        nowNs = _lastObservedNowNs;
        return nowNs != 0;
    }

    internal bool ClockFaulted => _clockFaulted;

    internal bool ObserveClock(ulong nowNs)
    {
        if (_clockFaulted || nowNs == 0 ||
            (_lastObservedNowNs != 0 && nowNs < _lastObservedNowNs))
        {
            _clockFaulted = true;
            return false;
        }
        _lastObservedNowNs = nowNs;
        if (_status is not null) _observedSinceStatus = true;
        return true;
    }

    internal void LatchClockFault() => _clockFaulted = true;

    internal string? Render(ulong nowNs, string format, CultureInfo culture)
    {
        if (!ObserveClock(nowNs)) return null;
        UiStatus? status = _status;
        // Edited by: OpenAI-Codex_ownership_review
        if (status?.ErrorCode is "TELEMETRY_UNAVAILABLE" or "TELEMETRY_STALE" or "GAME_NOT_RUNNING")
            return null;
        if (status is null || status.NavigationTimeS is not double seconds ||
            !double.IsFinite(seconds) || seconds < 0 ||
            status.AgeS is not double age || !double.IsFinite(age) || age < 0 || age > 0.25 ||
            status.NavigationTimeSampleTimestampNs is not ulong sampleNs || sampleNs == 0 ||
            status.TelemetrySnapshotTimestampNs is not ulong snapshotNs || snapshotNs != sampleNs ||
            status.TimestampNs == 0 || status.TimestampNs > nowNs || sampleNs > status.TimestampNs ||
            nowNs - sampleNs > MaximumSampleAgeNs)
            return null;

        double wholeSeconds = seconds == 0 ? 0.0 : Math.Floor(seconds);
        double hours = Math.Floor(wholeSeconds / 3600.0);
        double remainder = wholeSeconds % 3600.0;
        string formatted = string.Format(culture, format, hours, (int)(remainder / 60.0), (int)(remainder % 60.0));
        return formatted.Length <= MaximumDisplayCharacters ? formatted : null;
    }
}

internal static class UiStatusFreshness
{
    private const ulong MaximumStatusAgeNs = 1_000_000_000;
    private const ulong MaximumFrameAgeNs = 150_000_000;
    private const ulong MaximumTelemetryAgeNs = 250_000_000;

    internal static bool IsFresh(UiStatus? status, ulong nowNs) =>
        status is not null && status.TimestampNs != 0 && status.TimestampNs <= nowNs &&
        nowNs - status.TimestampNs <= MaximumStatusAgeNs;

    internal static bool HasFreshTelemetrySample(UiStatus status, ulong nowNs) =>
        IsSampleFresh(status.TelemetrySnapshotTimestampNs, status.AgeS, status.TimestampNs, nowNs, MaximumTelemetryAgeNs);

    internal static bool TryGetControlResponseExpiry(UiStatus status, ulong nowNs, out ulong expiresNs)
    {
        expiresNs = 0;
        if (status is not { MessageVersion: "1.3", NegotiatedVersion: "1.3",
                AgeS: double age, TelemetrySnapshotTimestampNs: ulong snapshot,
                ControlResponse: { ObservedNs: > 0, Axes.IsComplete: true } response } || response.ObservedNs > snapshot)
            return false;
        ulong beforeSnapshot = snapshot - response.ObservedNs;
        if (beforeSnapshot > MaximumTelemetryAgeNs) return false;
        ulong budget = MaximumTelemetryAgeNs - beforeSnapshot;
        if (!IsSampleFresh(snapshot, age, status.TimestampNs, nowNs, budget)) return false;
        // Round reported age up using the same inclusive seconds threshold as IsSampleFresh.
        ulong reportedAgeNs = (ulong)(age * 1_000_000_000.0);
        if (age > reportedAgeNs / 1_000_000_000.0) ++reportedAgeNs;
        ulong used = Math.Max(nowNs - snapshot, (nowNs - status.TimestampNs) + reportedAgeNs);
        expiresNs = nowNs + Math.Min(ulong.MaxValue - nowNs, budget - used);
        return true;
    }

    internal static bool HasFreshObservation(UiStatus? status, ulong nowNs) =>
        status is { HasAgreedVersion: true, Perception: { } frame } &&
        IsSampleFresh(frame.ObservationTimestampNs, frame.FrameAgeS, status.TimestampNs, nowNs, MaximumFrameAgeNs);

    internal static bool HasFreshFocusedFrame(UiStatus? status, ulong nowNs) =>
        status?.Perception is { FrameValid: true, GameFocused: true } && HasFreshObservation(status, nowNs);

    private static bool IsSampleFresh(ulong? sourceNs, double? reportedAgeS, ulong messageNs, ulong nowNs, ulong limitNs)
    {
        if (sourceNs is not ulong source || source == 0 || source > messageNs || messageNs > nowNs ||
            nowNs - source > limitNs || reportedAgeS is not double age || !double.IsFinite(age) || age < 0)
            return false;
        // The service reports age before sending. Time in transit uses the same freshness budget.
        return age <= (limitNs - (nowNs - messageNs)) / 1_000_000_000.0;
    }
}
