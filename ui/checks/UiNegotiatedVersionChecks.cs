// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_traffic_display
// Edited by: OpenAI-Codex_desktop_review
using System.IO;
using System.Text;
using System.Text.Json;
using ETS2AP.Ui;

internal static class UiNegotiatedVersionChecks
{
    internal static void Run()
    {
        var (total, failures) = Evaluate();
        if (failures.Length != 0)
            throw new InvalidOperationException(
                $"{failures.Length} of {total} negotiated version checks failed: {string.Join(", ", failures)}");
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

        const string statusTemplate = """{"type":"status","version":"VERSION","id":"p-1","timestamp":"1100000000","payload":{"state":"fault","error_code":"CONTROL_UNAVAILABLE","state_revision":7,"telemetry":{"speed_mps":10,"speed_limit_mps":20,"navigation_distance_m":1250,"telemetry_age_s":0.1}EXTRA}}""";
        const string ackTemplate = """{"type":"hello_ack","version":"VERSION","id":"u-1","timestamp":"1","payload":{"selected_version":"SELECTED"}}""";
        const string validPerception = ""","perception":{"frame_valid":true,"frame_age_s":0.04,"game_focused":true,"input_monitor_healthy":true,"manual_input_active":false,"lane_confidence":0.8,"front_clear":true}""";
        const string validControl = ""","control":{"connection":"connected","state":"engaged","reason":"none"}""";
        string Message(string version, string extra = "") =>
            statusTemplate.Replace("VERSION", version).Replace("EXTRA", extra);
        string Ack(string version, string selected) =>
            ackTemplate.Replace("VERSION", version).Replace("SELECTED", selected);
        UiStatus Receive(string message, string? selected)
        {
            byte[] data = Encoding.UTF8.GetBytes(message);
            if (UiStatusProtocol.ReadType(data) != "status")
                throw new InvalidDataException("Expected a status envelope.");
            return UiStatusProtocol.ParseStatus(data, selected);
        }
        bool Rejected(Action action)
        {
            try { action(); return false; }
            catch (Exception error) when (error is InvalidDataException or JsonException or
                InvalidOperationException or KeyNotFoundException or FormatException or OverflowException)
            {
                return true;
            }
        }

        foreach (string version in new[] { "1.0", "1.1", "1.2", "1.3" })
        {
            string selected = UiStatusProtocol.ValidateHelloAck(
                Encoding.UTF8.GetBytes(Ack(version, version)), "u-1");
            Check(selected == version, "hello selected version " + version);
            UiStatus matched = Receive(Message(version), selected);
            Check(matched.MessageVersion == version && matched.NegotiatedVersion == version &&
                matched.HasAgreedVersion, "matched metadata " + version);
            string other = version == "1.2" ? "1.3" : "1.2";
            UiStatus mismatched = Receive(Message(version), other);
            Check(mismatched.MessageVersion == version && mismatched.NegotiatedVersion == other &&
                !mismatched.HasAgreedVersion, "mismatched metadata " + version);
            Check(mismatched.State == "fault" && mismatched.ErrorCode == "CONTROL_UNAVAILABLE" &&
                mismatched.Revision == 7, "mismatch retains basic report " + version);
        }

        UiStatus missingMetadata = Receive(Message("1.3"), null);
        byte[] response = Encoding.UTF8.GetBytes(Message("1.3").Replace("\"id\":\"p-1\"", "\"id\":\"u-9\""));
        Check(UiStatusProtocol.ReadType(response, out string responseVersion, out string responseId) == "status" &&
            responseVersion == "1.3" && responseId == "u-9", "status response envelope retains request id");
        Check(UiStatusProtocol.ParseStatus(response, "1.3", "u-9").Revision == 7,
            "matching response id may be parsed");
        Check(Rejected(() => UiStatusProtocol.ParseStatus(response, "1.3")),
            "an unmatched response is not an unsolicited event");
        Check(Rejected(() => UiStatusProtocol.ParseStatus(response, "1.3", "u-8")),
            "a different outstanding id cannot authorize a status response");
        Check(missingMetadata.NegotiatedVersion is null && !missingMetadata.HasAgreedVersion,
            "missing negotiation is untrusted");
        var direct = new UiStatus("fault", null, 0, null, null, null, null,
            null, null, 1, null, null);
        Check(!direct.HasAgreedVersion, "direct status without metadata is untrusted");
        Check(!Receive(Message("1.4"), "1.3").HasAgreedVersion, "future message version is untrusted");
        Check(Rejected(() => Receive(Message("2.0"), "1.3")), "unsupported major version is rejected");

        UiStatus validOptional = Receive(Message("1.3", validPerception + validControl), "1.3");
        Check(validOptional.Perception is { FrameValid: true } &&
            validOptional.Control is { Connection: "connected", State: "engaged" },
            "matched optional reports remain parsed");
        UiStatus skippedOptional = Receive(Message("1.3", validPerception + validControl), "1.2");
        Check(skippedOptional.Perception is null && skippedOptional.Control is null,
            "mismatched optional reports are not interpreted");

        string WithTraffic(string front, string caution = "true") =>
            validPerception.Replace("\"front_clear\":true",
                "\"front_clear\":" + front + ",\"game_traffic_caution\":" + caution);
        Check(validOptional.Perception is { GameTrafficCaution: false, FrontClear: true },
            "an older v1.3 service can omit the optional traffic warning");
        foreach (string front in new[] { "true", "false", "null" })
        {
            PerceptionStatus? hazard = Receive(Message("1.3", WithTraffic(front)), "1.3").Perception;
            Check(hazard is { GameTrafficCaution: true } && hazard.FrontClear == (front == "false" ? false : (bool?)null),
                "a traffic warning preserves an image obstruction and cannot agree to a clear road: " + front);
        }
        foreach (string invalid in new[] { "false", "null", "\"true\"", "1" })
            Check(Rejected(() => Receive(Message("1.3", WithTraffic("true", invalid)), "1.3")),
                "a negotiated traffic warning must be literal true: " + invalid);
        Check(Receive(Message("1.2", WithTraffic("true")), "1.2").Perception is { GameTrafficCaution: false } &&
            Receive(Message("1.3", WithTraffic("true")), null).Perception is { GameTrafficCaution: false } &&
            Receive(Message("1.3", WithTraffic("true")), "1.2").Perception is null,
            "a traffic warning is interpreted only on a matching v1.3 connection");

        string WithSignal(string source, string front = "true") =>
            validPerception.Replace("\"front_clear\":true", "\"front_clear\":" + front + ",\"signal_caution\":" + source);
        foreach (string source in new[] { "image", "game", "both" })
        {
            string quoted = JsonSerializer.Serialize(source);
            Check(Receive(Message("1.3", WithSignal(quoted)), "1.3").Perception is { FrontClear: null } signal &&
                signal.SignalCaution == source, "a signal warning overrides a clear report: " + source);
            Check(Receive(Message("1.3", WithSignal(quoted, "false")), "1.3").Perception?.FrontClear is false,
                "a signal warning preserves a camera obstruction: " + source);
        }
        foreach (string invalid in new[] { "null", "false", "4", "[]", "\"red\"", "\"Image\"" })
            Check(Rejected(() => Receive(Message("1.3", WithSignal(invalid)), "1.3")),
                "invalid signal source cannot authorize driving: " + invalid);
        Check(validOptional.Perception is { SignalCaution: null, FrontClear: true } &&
            Receive(Message("1.3", WithSignal("\"game\"")), null).Perception is { SignalCaution: null } &&
            Receive(Message("1.2", WithSignal("\"game\"")), "1.2").Perception is { SignalCaution: null } &&
            Receive(Message("1.3", WithSignal("\"game\"")), "1.2").Perception is null,
            "signal information is optional and requires a matching v1.3 connection");

        const string badPerception = ""","perception":{"frame_valid":"bad"}""";
        const string badControl = ""","control":42""";
        Check(Receive(Message("1.3", badPerception + badControl), "1.2").State == "fault",
            "mismatch skips malformed optional reports");
        Check(Rejected(() => Receive(Message("1.3", badPerception), "1.3")),
            "matched malformed perception is rejected");
        Check(Rejected(() => Receive(Message("1.3", badControl), "1.3")),
            "matched malformed control is rejected");
        Check(Rejected(() => Receive(Message("1.3", badControl), null)),
            "missing negotiation keeps legacy parser validation");
        Check(Rejected(() => Receive(Message("1.3", ""","perception":{"x":1,"x":2}"""), "1.2")),
            "duplicate inside skipped optional report is rejected");
        string deep = new string('[', 20) + "0" + new string(']', 20);
        Check(Rejected(() => Receive(Message("1.3", ""","perception":""" + deep), "1.2")),
            "overly deep skipped optional report is rejected");
        Check(Rejected(() => Receive(Message("1.3").Replace("\"state\":\"fault\"",
            "\"state\":\"invalid\""), "1.2")), "invalid basic state is rejected on mismatch");
        Check(Rejected(() => Receive(Message("1.3").Replace("\"speed_mps\":10",
            "\"speed_mps\":\"bad\""), "1.2")), "invalid required telemetry is rejected on mismatch");
        Check(Rejected(() => Receive(Message("1.3").Replace("\"id\":\"p-1\"",
            "\"id\":\"invalid\""), "1.2")), "invalid envelope is rejected on mismatch");
        string oversized = Message("1.3").Replace("\"id\":\"p-1\"",
            "\"padding\":\"" + new string('x', UiStatusProtocol.MaxFrameBytes) + "\",\"id\":\"p-1\"");
        Check(Rejected(() => Receive(oversized, "1.2")), "oversized frame is rejected on mismatch");
        Check(Rejected(() => UiStatusProtocol.ValidateHelloAck(
            Encoding.UTF8.GetBytes(Ack("1.2", "1.3")), "u-1")), "contradictory hello is rejected");
        Check(Rejected(() => UiStatusProtocol.ValidateHelloAck(
            Encoding.UTF8.GetBytes(Ack("1.3", "1.3")), "u-wrong")), "wrong hello id is rejected");
        Check(Rejected(() => UiStatusProtocol.ValidateHelloAck(
            Encoding.UTF8.GetBytes(Ack("1.4", "1.4")), "u-1")), "unsupported selected version is rejected");

        foreach (string timestamp in new[] { "0", "1", "18446744073709551615" })
        {
            string validAck = Ack("1.3", "1.3").Replace("\"timestamp\":\"1\"", "\"timestamp\":\"" + timestamp + "\"");
            Check(UiStatusProtocol.ValidateHelloAck(Encoding.UTF8.GetBytes(validAck), "u-1") == "1.3",
                "hello valid timestamp " + timestamp);
        }
        foreach ((string name, string field) in new[]
        {
            ("non_string", "\"timestamp\":123"),
            ("null", "\"timestamp\":null"),
            ("nondigit", "\"timestamp\":\"abc\""),
            ("leading_zero", "\"timestamp\":\"01\""),
            ("overflow", "\"timestamp\":\"18446744073709551616\"")
        })
        {
            string badAck = Ack("1.3", "1.3").Replace("\"timestamp\":\"1\"", field);
            Check(Rejected(() => UiStatusProtocol.ValidateHelloAck(Encoding.UTF8.GetBytes(badAck), "u-1")),
                "hello rejects " + name + " timestamp");
        }
        string missingTimestamp = Ack("1.3", "1.3").Replace("\"timestamp\":\"1\",", "");
        Check(Rejected(() => UiStatusProtocol.ValidateHelloAck(Encoding.UTF8.GetBytes(missingTimestamp), "u-1")),
            "hello rejects missing timestamp");

        foreach (string version in new[] { "1.4", "1.02", "1.03", "1.999", "1." + new string('0', 14) })
        {
            UiStatus live = Receive(Message(version), "1.3");
            Check(!live.HasAgreedVersion && live.State == "fault", "legal unknown live version " + version);
            UiStatus directStatus = UiStatusProtocol.ParseStatus(Encoding.UTF8.GetBytes(Message(version)));
            Check(!directStatus.HasAgreedVersion && directStatus.State == "fault", "legal unknown direct version " + version);
        }
        foreach (string version in new[] { "1.x", "1.2.3", "1.0.1", "1.", "1..2", "1.\u0661", "1." + new string('0', 15) })
        {
            Check(Rejected(() => UiStatusProtocol.ReadType(Encoding.UTF8.GetBytes(Message(version)))),
                "invalid generic envelope version " + version);
            Check(Rejected(() => Receive(Message(version), "1.3")), "invalid live version " + version);
            Check(Rejected(() => UiStatusProtocol.ParseStatus(Encoding.UTF8.GetBytes(Message(version)))),
                "invalid direct version " + version);
        }

        return (total, failures.ToArray());
    }
}
