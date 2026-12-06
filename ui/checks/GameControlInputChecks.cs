// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_setup_response
// Edited by: OpenAI-Codex_desktop_review
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.Json.Nodes;
using ETS2AP.Ui;
using ETS2AP.Ui.Resources;

internal static class GameControlInputChecks
{
    private const string Message = """{"type":"status","version":"1.3","id":"p-1","timestamp":"1100000000","payload":{"state":"fault","error_code":"CONTROL_UNAVAILABLE","state_revision":7,"telemetry":{"speed_mps":10,"speed_limit_mps":20,"navigation_distance_m":100,"telemetry_age_s":0.1,"telemetry_snapshot_timestamp_ns":"1000000000","control_inputs":{"steering":-0.5,"throttle":0.25,"brake":0}}}}""";

    internal static void Run()
    {
        CheckAppliedResponse();
        UiStatus status = Parse(Message, "1.3");
        Require(status.ControlInputs is { Steering: -0.5, Throttle: 0.25, Brake: 0 },
            "Matched v1.3 parses all game inputs, including zero and negative steering.");
        UiStatus partial = Parse(Message.Replace("\"steering\":-0.5", "\"steering\":null")
            .Replace("\"throttle\":0.25", "\"throttle\":1.1"), "1.3");
        Require(partial.ControlInputs is { Steering: null, Throttle: null, Brake: 0 },
            "Each null or out-of-range axis is withheld independently.");
        UiStatus malformed = Parse(Message.Replace("\"steering\":-0.5", "\"steering\":\"bad\""), "1.3");
        Require(malformed.ControlInputs is { Steering: null, Throttle: 0.25, Brake: 0 },
            "A malformed axis must not manufacture a value for that axis.");
        Require(Parse(Message.Replace("\"control_inputs\":{\"steering\":-0.5,\"throttle\":0.25,\"brake\":0}",
                "\"control_inputs\":null"), "1.3").ControlInputs is null,
            "A null input object is unknown.");
        Require(Parse(Message.Replace(",\"control_inputs\":{\"steering\":-0.5,\"throttle\":0.25,\"brake\":0}", ""),
                "1.3").ControlInputs is null,
            "An older v1.3 producer can omit the input object.");
        Require(Parse(Message, "1.2").ControlInputs is null && Parse(Message, null).ControlInputs is null,
            "Mismatched or missing negotiation cannot provide inputs.");
        Require(Parse(Message.Replace("\"version\":\"1.3\"", "\"version\":\"1.2\""), "1.2")
            .ControlInputs is null, "A legacy message cannot provide the v1.3 inputs.");

        const ulong now = 1_200_000_000UL;
        Require(Project(status, now) is { Steering: -0.5, Throttle: 0.25, Brake: 0 },
            "A fresh matching status with a control-unavailable error still carries independent telemetry.");
        Require(Project(status, 1_250_000_000UL) is not null &&
            Project(status, 1_250_000_001UL) is null, "The whole-source 250 ms limit is inclusive.");
        Require(Project(status with { TimestampNs = 1_250_000_000UL, AgeS = 0.25 }, 1_250_000_000UL) is not null &&
            Project(status with { TimestampNs = 1_250_000_000UL, AgeS = 0.250000001 }, 1_250_000_000UL) is null,
            "The service-reported 250 ms limit is inclusive.");
        Require(Project(status with { AgeS = 0.15 }, now) is not null &&
            Project(status with { AgeS = 0.150000001 }, now) is null &&
            Project(status with { AgeS = 0.24 }, now) is null,
            "Conservative reported age remains valid only within 250 ms after envelope transport.");
        UiStatus conservative = status with { TimestampNs = 1_050_000_000UL,
            TelemetrySnapshotTimestampNs = 1_010_000_000UL, AgeS = 0.05 };
        Require(Project(conservative, 1_250_000_000UL) is not null &&
            Project(conservative, 1_250_000_001UL) is null,
            "A conservative 50 ms age plus 200 ms transport accepts the boundary but rejects one nanosecond more.");
        foreach (string error in new[] { "TELEMETRY_UNAVAILABLE", "TELEMETRY_STALE", "GAME_NOT_RUNNING" })
            Require(Project(status with { ErrorCode = error }, now) is null,
                "A telemetry-unavailable error must withhold all axes.");
        Require(Project(status with { TelemetrySnapshotTimestampNs = null }, now) is null &&
            Project(status with { TelemetrySnapshotTimestampNs = 1_150_000_000UL }, now) is null &&
            Project(status with { NavigationTimeSampleTimestampNs = 1_000_000_001UL }, now) is null,
            "Missing, later-than-envelope, or inconsistent source times are unknown.");
        Require(Project(status with { TimestampNs = 1_200_000_001UL }, now) is null &&
            Project(status with { AgeS = null }, now) is null,
            "A future status or missing reported age is unknown.");
        var bounds = status with { ControlInputs = new GameControlInputs(double.NaN, -0.1, 1.1) };
        Require(Project(bounds, now) is { Steering: null, Throttle: null, Brake: null },
            "Directly constructed nonfinite or out-of-range ratios remain unknown.");
        Require(new GameControlInputDisplay().Project(status, now, false, true, true) is null &&
            new GameControlInputDisplay().Project(status, now, true, false, true) is null,
            "Unfocused or disconnected presentation must withhold the axes.");

        var ordering = new GameControlInputDisplay();
        UiStatus newer = status with { TimestampNs = 1_200_000_000UL,
            TelemetrySnapshotTimestampNs = 1_150_000_000UL, AgeS = 0.05 };
        Require(ordering.Project(newer, 1_210_000_000UL, true, true, true) is not null,
            "A newer trusted source is accepted.");
        Require(ordering.Project(newer, 1_220_000_000UL, true, true, true) is not null,
            "A repeated equal source remains accepted while fresh.");
        Require(ordering.Project(null, 1_221_000_000UL, true, false, true) is null &&
            ordering.Project(status, 1_222_000_000UL, true, true, true) is null,
            "Disconnect and reconnect cannot restore an older source.");
        UiStatus recovered = newer with { TelemetrySnapshotTimestampNs = 1_160_000_000UL, AgeS = 0.04 };
        Require(ordering.Project(recovered, 1_230_000_000UL, true, true, true) is not null,
            "A later trusted source can recover after reconnect.");
        var untrusted = new GameControlInputDisplay();
        Require(untrusted.Project(newer with { NegotiatedVersion = "1.2" }, 1_210_000_000UL, true, true, true) is null &&
            untrusted.Project(status, 1_220_000_000UL, true, true, true) is not null,
            "A version mismatch cannot advance the source watermark.");
        var future = new GameControlInputDisplay();
        Require(future.Project(status with { TelemetrySnapshotTimestampNs = 1_150_000_000UL }, now,
                true, true, true) is null &&
            future.Project(status, now + 1, true, true, true) is not null,
            "A source later than its envelope cannot advance the source watermark.");
        var invalidAxes = new GameControlInputDisplay();
        Require(invalidAxes.Project(newer with { ControlInputs = new GameControlInputs(null, null, null) },
                1_210_000_000UL, true, true, true) is { Steering: null, Throttle: null, Brake: null } &&
            invalidAxes.Project(status, 1_220_000_000UL, true, true, true) is not null,
            "An all-unknown input object cannot advance the source watermark.");
        var rollback = new GameControlInputDisplay();
        Require(rollback.Project(status, now, true, true, true) is not null &&
            rollback.Project(status, now - 1, true, true, true) is null &&
            rollback.Project(status, now + 1, true, true, true) is null,
            "A clock rollback stays unknown for the lifetime of the display.");
        var failedClock = new GameControlInputDisplay();
        Require(failedClock.Project(status, now, true, true, false) is null &&
            failedClock.Project(status, now + 1, true, true, true) is null,
            "A shared clock fault remains latched.");
        var zeroClock = new GameControlInputDisplay();
        Require(zeroClock.Project(status, 0, true, true, true) is null &&
            zeroClock.Project(status, now, true, true, true) is null,
            "A zero clock observation remains unknown.");
        string rendered = GameControlInputDisplay.Format(new GameControlInputs(0.5, null, 0),
            "Steering (+ left) {0} | throttle {1} | brake {2}", CultureInfo.InvariantCulture);
        Require(rendered.Contains("+ left", StringComparison.Ordinal) && rendered.Contains("50", StringComparison.Ordinal) &&
            rendered.Contains("--", StringComparison.Ordinal) && rendered.Contains("0", StringComparison.Ordinal),
            "The localized line distinguishes positive-left, measured zero, and unknown axes.");
    }

    private static void CheckAppliedResponse()
    {
        var wire = JsonNode.Parse(Message)!.AsObject();
        var payload = wire["payload"]!.AsObject();
        payload["control"] = JsonNode.Parse("""{"connection":"connected","state":"disengaged","reason":"none"}""");
        payload["perception"] = JsonNode.Parse("""{"frame_valid":true,"frame_age_s":0,"observation_timestamp_ns":"1100000000","game_focused":true,"input_monitor_healthy":false,"manual_input_active":false,"lane_confidence":null,"front_clear":null}""");
        var telemetry = payload["telemetry"]!.AsObject();
        const string valid = """{"observed_ns":"990000000","steering":-0.75,"throttle":0.5,"brake":0}""";
        const ulong now = 1_100_000_000;
        UiStatus Read(string? response, string? negotiated = "1.3", string version = "1.3")
        {
            wire["version"] = version;
            if (response is null) telemetry.Remove("control_response");
            else telemetry["control_response"] = JsonNode.Parse(response);
            return UiPipeClient.BindStatusToEvent(Parse(wire.ToJsonString(), negotiated), 1, 1, 1);
        }
        var status = Read(valid);
        var movement = new GameControlMovementProgress();
        var session = new GameControlMovementSession(1, 1, 10, 42);
        movement.Observe(session, status, Project(status, now), now);
        Require(movement.AppliedAxes == new GameControlInputs(-0.75, 0.5, 0) && !movement.NeutralCaptured,
            "The connected setup uses the complete applied values decoded from the wire, independently of raw values.");
        string displayed = GameControlInputDisplay.Format(movement.AppliedAxes, Strings.GameSetupResponseFormat,
            CultureInfo.InvariantCulture);
        Require(displayed.Contains("-75", StringComparison.Ordinal) && displayed.Contains("50", StringComparison.Ordinal) &&
            !displayed.Contains("--", StringComparison.Ordinal), "The actual setup format renders the decoded applied axes.");
        var conservative = status with { AgeS = 0.24 };
        Require(UiStatusFreshness.TryGetControlResponseExpiry(conservative, now, out ulong expires) && expires == now &&
            !UiStatusFreshness.TryGetControlResponseExpiry(conservative, now + 1, out _),
            "Snapshot age, the extra 10 ms before the snapshot, and transport share one 250 ms allowance.");
        Require(UiStatusFreshness.TryGetControlResponseExpiry(status with { AgeS = 0.23999999975 }, now, out expires) &&
            expires == now, "A fraction of a remaining nanosecond cannot extend an observation to the next tick.");
        var endOfClock = status with { TimestampNs = ulong.MaxValue, TelemetrySnapshotTimestampNs = ulong.MaxValue,
            ControlResponse = new(ulong.MaxValue, status.ControlResponse!.Axes), AgeS = 0 };
        Require(UiStatusFreshness.TryGetControlResponseExpiry(endOfClock, ulong.MaxValue, out expires) &&
            expires == ulong.MaxValue, "An inclusive expiry cannot wrap the unsigned clock.");
        foreach (var missing in new string?[] { null, "null", "{}", valid.Replace(",\"brake\":0", ""),
            valid.Replace("-0.75", "1.01"), valid.Replace("0.5", "-0.1"), valid.Replace("\"brake\":0", "\"brake\":null"),
            valid.Replace("\"990000000\"", "990000000"), valid.Replace("990000000", "0"),
            valid.Replace("990000000", "0990000000"), valid.Replace("990000000", "18446744073709551616"),
            valid.Replace("990000000", "1000000001") })
        {
            var legacy = Read(missing);
            GameControlInputs? raw = Project(legacy, now);
            movement.Observe(session, legacy, raw, now);
            Require(legacy.ControlResponse is null && raw == status.ControlInputs && movement.AppliedAxes is null &&
                movement.Dismissal == GameControlSetupDismissal.Skip,
                "An omitted or invalid applied observation preserves raw display and cannot qualify movement.");
        }
        foreach (string overflow in new[] { "1e999", "-1e999" })
        {
            try { Read(valid.Replace("\"brake\":0", "\"brake\":" + overflow)); }
            catch (InvalidDataException) { continue; }
            throw new InvalidOperationException("A nonfinite JSON number must reject the entire status envelope.");
        }
        Require(Read(valid, null).ControlResponse is null && Read(valid, "1.2").ControlResponse is null &&
            Read(valid, "1.3", "1.2").ControlResponse is null,
            "Both the handshake and the received message must support the applied response.");
        foreach (string legacy in new[] { "1.0", "1.1", "1.2" })
            Require(Read(valid, legacy, legacy) is { ControlResponse: null, SpeedMps: 10 },
                "Legacy negotiation preserves basic status and cannot report applied axes.");
        telemetry["telemetry_snapshot_timestamp_ns"] = "1100000001";
        Require(Read(valid).ControlResponse is null, "A snapshot later than its envelope cannot authenticate applied axes.");
    }

    private static UiStatus Parse(string message, string? version) =>
        UiStatusProtocol.ParseStatus(Encoding.UTF8.GetBytes(message), version);
    private static GameControlInputs? Project(UiStatus status, ulong now) =>
        new GameControlInputDisplay().Project(status, now, true, true, true);
    private static void Require(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }
}
