// Edited by: OpenAI-Codex_guard_review
// Edited by: OpenAI-Codex_resume_ui
// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System.Globalization;
using System.Reflection;
using System.Text.Json;
using ETS2AP.Ui;

internal static class TelemetrySnapshotTimestampChecks
{
    internal static void Run()
    {
        var (total, failures) = Evaluate();
        if (failures.Length != 0)
            throw new InvalidOperationException(
                $"{failures.Length} of {total} telemetry timestamp checks failed: {string.Join(", ", failures)}");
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

        var property = typeof(UiStatus).GetProperty("TelemetrySnapshotTimestampNs",
            BindingFlags.Instance | BindingFlags.Public | BindingFlags.NonPublic);
        ulong? Timestamp(UiStatus status) =>
            property?.GetValue(status) is ulong value ? value : null;
        UiStatus Parse(object? sample = null, bool includeSample = true,
            string version = "1.3", string envelope = "1100000000",
            bool includeNavigation = false, object? navigationSample = null,
            double? age = 0.1, double? speed = 12.5)
        {
            var telemetry = new Dictionary<string, object?>
            {
                ["speed_mps"] = speed,
                ["speed_limit_mps"] = 30.0,
                ["navigation_distance_m"] = 1500.0,
                ["telemetry_age_s"] = age
            };
            if (includeSample) telemetry["telemetry_snapshot_timestamp_ns"] = sample;
            if (includeNavigation)
            {
                telemetry["navigation_time_s"] = 3723.9;
                telemetry["navigation_time_sample_timestamp_ns"] = navigationSample;
            }
            var payload = new Dictionary<string, object?>
            {
                ["state"] = "ready",
                ["error_code"] = null,
                ["state_revision"] = 7,
                ["telemetry"] = telemetry
            };
            var message = new Dictionary<string, object?>
            {
                ["type"] = "status",
                ["version"] = version,
                ["id"] = "p-1",
                ["timestamp"] = envelope,
                ["payload"] = payload
            };
            return UiStatusProtocol.ParseStatus(JsonSerializer.SerializeToUtf8Bytes(message));
        }

        Check(property is not null, "snapshot property exists");
        Check(Timestamp(Parse("1000000000")) == 1_000_000_000UL, "valid v1.3");
        Check(Timestamp(Parse("1")) == 1UL, "nonzero minimum");
        Check(Timestamp(Parse("18446744073709551615", envelope: "18446744073709551615")) ==
            ulong.MaxValue, "uint64 maximum");
        Check(Timestamp(Parse("18446744073709551614", envelope: "18446744073709551615")) ==
            ulong.MaxValue - 1, "uint64 below maximum");
        Check(Timestamp(Parse("1100000000")) == 1_100_000_000UL, "source equals envelope");
        Check(Timestamp(Parse("1100000001")) is null, "source after envelope");
        Check(Timestamp(Parse("1", envelope: "0")) is null, "zero envelope");
        Check(Timestamp(Parse(includeSample: false)) is null, "missing field");
        Check(Timestamp(Parse()) is null, "null field");
        Check(Timestamp(Parse(1)) is null, "number field");
        Check(Timestamp(Parse(1.5)) is null, "fractional number field");
        Check(Timestamp(Parse(true)) is null, "boolean field");
        Check(Timestamp(Parse(new[] { 1, 2 })) is null, "array field");
        Check(Timestamp(Parse(new Dictionary<string, object?> { ["value"] = 1 })) is null,
            "object field");
        foreach (string invalid in new[]
        {
            "", "0", "00", "01", "-1", "+1", " 1", "1 ", "1.0", "1e9",
            "١", "18446744073709551616", "184467440737095516150", "\t1"
        })
            Check(Timestamp(Parse(invalid)) is null, "invalid decimal " + invalid);
        foreach (string version in new[] { "1.0", "1.1", "1.2", "1.4" })
            Check(Timestamp(Parse("1000000000", version: version)) is null,
                "version ignores new field " + version);

        Check(Timestamp(Parse(new[] { 1, 2 }, version: "1.2")) is null,
            "legacy version ignores a wrong-typed added field");
        UiStatus legacy = Parse("1000000000", version: "1.2");
        Check(legacy.SpeedMps == 12.5 && legacy.SpeedLimitMps == 30.0 &&
            legacy.DistanceM == 1500.0 && legacy.AgeS == 0.1 && legacy.Revision == 7,
            "legacy values remain unchanged");
        UiStatus matching = Parse("1000000000", includeNavigation: true,
            navigationSample: "1000000000");
        Check(Timestamp(matching) == 1_000_000_000UL &&
            matching.NavigationTimeSampleTimestampNs == 1_000_000_000UL,
            "matching source timestamps");
        UiStatus previousNavigation = Parse(includeSample: false, includeNavigation: true,
            navigationSample: "1000000000");
        Check(previousNavigation.NavigationTimeSampleTimestampNs == 1_000_000_000UL &&
            previousNavigation.NavigationTimeS == 3723.9, "legacy navigation retained");
        var display = new NavigationTimeDisplay();
        display.SetStatus(previousNavigation);
        Check(display.Render(1_200_000_000UL, "{0:0}:{1:00}:{2:00}",
            CultureInfo.InvariantCulture) is null, "legacy navigation requires a whole-snapshot source");
        UiStatus mismatch = Parse("1000000000", includeNavigation: true,
            navigationSample: "1000000001");
        Check(Timestamp(mismatch) is null && mismatch.NavigationTimeSampleTimestampNs is null,
            "contradictory timestamps are unknown");
        Check(mismatch.NavigationTimeS == 3723.9, "contradiction retains reported duration");
        display.SetStatus(mismatch);
        Check(display.Render(1_200_000_000UL, "{0:0}:{1:00}:{2:00}",
            CultureInfo.InvariantCulture) is null, "contradictory navigation is not rendered");
        UiStatus syntheticMismatch = matching with
        {
            TelemetrySnapshotTimestampNs = 1_000_000_001UL
        };
        display.SetStatus(syntheticMismatch);
        Check(display.Render(1_200_000_000UL, "{0:0}:{1:00}:{2:00}",
            CultureInfo.InvariantCulture) is null, "mismatched synthetic sources stay hidden");
        UiStatus syntheticAfterEnvelope = matching with
        {
            TelemetrySnapshotTimestampNs = 1_200_000_000UL,
            NavigationTimeSampleTimestampNs = 1_200_000_000UL
        };
        display.SetStatus(syntheticAfterEnvelope);
        Check(display.Render(1_300_000_000UL, "{0:0}:{1:00}:{2:00}",
            CultureInfo.InvariantCulture) is null, "equal synthetic sources newer than envelope stay hidden");
        UiStatus invalidNavigation = Parse("1000000000", includeNavigation: true,
            navigationSample: "01");
        Check(Timestamp(invalidNavigation) == 1_000_000_000UL &&
            invalidNavigation.NavigationTimeSampleTimestampNs is null,
            "invalid navigation timestamp does not erase valid telemetry source");
        UiStatus futureBoth = Parse("1100000001", includeNavigation: true,
            navigationSample: "1100000001");
        Check(Timestamp(futureBoth) is null, "future matching source is unknown");
        display.SetStatus(futureBoth);
        Check(display.Render(1_300_000_000UL, "{0:0}:{1:00}:{2:00}",
            CultureInfo.InvariantCulture) is null, "future navigation cannot render");
        UiStatus staleSource = Parse("1000000000", envelope: "1200000000");
        Check(Timestamp(staleSource) == 1_000_000_000UL &&
            UiStatusFreshness.IsFresh(staleSource, 1_300_000_000UL),
            "parsing does not establish sample freshness");
        Check(Timestamp(Parse("1000000000", age: null)) == 1_000_000_000UL,
            "parsing does not infer age validity");
        UiStatus partial = Parse("1000000000", speed: null);
        Check(Timestamp(partial) == 1_000_000_000UL && partial.SpeedMps is null &&
            partial.SpeedLimitMps == 30.0, "partial telemetry remains independent");
        string? RenderClock(NavigationTimeDisplay item, ulong now) =>
            item.Render(now, "{0:0}:{1:00}:{2:00}", CultureInfo.InvariantCulture);

        var clockDisplay = new NavigationTimeDisplay();
        clockDisplay.SetStatus(matching);
        Check(RenderClock(clockDisplay, 1_200_000_000UL) == "1:02:03", "known fresh source displays");
        Check(RenderClock(clockDisplay, 1_250_000_000UL) == "1:02:03", "250ms boundary displays");
        Check(RenderClock(clockDisplay, 1_250_000_001UL) is null, "250ms plus one nanosecond expires");
        Check(RenderClock(clockDisplay, 1_240_000_000UL) is null, "rollback cannot revive expired source");
        Check(RenderClock(clockDisplay, 1_245_000_000UL) is null, "observed rollback remains latched");
        UiStatus newerAfterFault = matching with
        {
            TelemetrySnapshotTimestampNs = 1_250_000_000UL,
            NavigationTimeSampleTimestampNs = 1_250_000_000UL,
            TimestampNs = 1_260_000_000UL,
            AgeS = 0.01,
            NavigationTimeS = 75
        };
        clockDisplay.SetStatus(null);
        Check(RenderClock(clockDisplay, 1_246_000_000UL) is null, "clock fault remains hidden while disconnected");
        clockDisplay.SetStatus(newerAfterFault);
        Check(RenderClock(clockDisplay, 1_270_000_000UL) is null,
            "newer source remains hidden after clock fault across disconnect");

        clockDisplay = new NavigationTimeDisplay();
        clockDisplay.SetStatus(matching);
        Check(RenderClock(clockDisplay, 1_200_000_000UL) == "1:02:03" &&
            RenderClock(clockDisplay, 1_200_000_000UL) == "1:02:03", "equal clock values remain valid");

        clockDisplay = new NavigationTimeDisplay();
        clockDisplay.SetStatus(matching);
        RenderClock(clockDisplay, 1_200_000_000UL);
        RenderClock(clockDisplay, 0);
        Check(RenderClock(clockDisplay, 1_210_000_000UL) is null, "observed zero clock remains latched");

        clockDisplay = new NavigationTimeDisplay();
        RenderClock(clockDisplay, 1_200_000_000UL);
        RenderClock(clockDisplay, 1_190_000_000UL);
        clockDisplay.SetStatus(matching);
        Check(RenderClock(clockDisplay, 1_210_000_000UL) is null, "rollback with no report remains latched");

        clockDisplay = new NavigationTimeDisplay();
        clockDisplay.SetStatus(matching);
        RenderClock(clockDisplay, 1_200_000_000UL);
        clockDisplay.SetStatus(null);
        RenderClock(clockDisplay, 1_210_000_000UL);
        clockDisplay.SetStatus(matching);
        Check(RenderClock(clockDisplay, 1_190_000_000UL) is null, "disconnect does not reset clock history");

        clockDisplay = new NavigationTimeDisplay();
        clockDisplay.SetStatus(previousNavigation);
        Check(RenderClock(clockDisplay, 1_200_000_000UL) is null, "missing whole source stays hidden");

        clockDisplay = new NavigationTimeDisplay();
        clockDisplay.SetStatus(matching);
        RenderClock(clockDisplay, 1_500_000_000UL);
        UiStatus newerAfterExpiry = matching with
        {
            TelemetrySnapshotTimestampNs = 1_550_000_000UL,
            NavigationTimeSampleTimestampNs = 1_550_000_000UL,
            TimestampNs = 1_560_000_000UL,
            AgeS = 0.01,
            NavigationTimeS = 75
        };
        clockDisplay.SetStatus(newerAfterExpiry);
        Check(RenderClock(clockDisplay, 1_570_000_000UL) == "0:01:15",
            "newer source after expiry works under monotonic clock");

        var noDisconnectRender = new NavigationTimeDisplay();
        noDisconnectRender.SetStatus(matching);
        Check(RenderClock(noDisconnectRender, 1_200_000_000UL) == "1:02:03",
            "healthy control before disconnect without an intermediate render");
        noDisconnectRender.SetStatus(null);
        noDisconnectRender.SetStatus(matching);
        Check(RenderClock(noDisconnectRender, 1_190_000_000UL) is null,
            "disconnect without a render preserves the last observed clock");

        var latchedAcrossDisconnect = new NavigationTimeDisplay();
        latchedAcrossDisconnect.SetStatus(matching);
        Check(RenderClock(latchedAcrossDisconnect, 1_200_000_000UL) == "1:02:03",
            "healthy control before fault and disconnect");
        RenderClock(latchedAcrossDisconnect, 1_190_000_000UL);
        latchedAcrossDisconnect.SetStatus(null);
        RenderClock(latchedAcrossDisconnect, 1_210_000_000UL);
        latchedAcrossDisconnect.SetStatus(matching);
        Check(RenderClock(latchedAcrossDisconnect, 1_220_000_000UL) is null,
            "disconnect cannot clear an observed clock fault");

        // Edited by: OpenAI-Codex_desktop_review
        var observedClock = new NavigationTimeDisplay();
        observedClock.SetStatus(matching);
        Check(observedClock.ObserveClock(1_200_000_000UL),
            "external clock observation accepts a healthy sample");
        Check(RenderClock(observedClock, 1_200_000_000UL) == "1:02:03",
            "render permits a repeated observed clock value");
        Check(observedClock.ObserveClock(1_220_000_000UL),
            "external clock observation records a later sample");
        Check(RenderClock(observedClock, 1_210_000_000UL) is null,
            "render hides a rollback after an external clock observation");
        Check(RenderClock(observedClock, 1_230_000_000UL) is null,
            "externally observed clock rollback remains latched");

        var explicitlyFaulted = new NavigationTimeDisplay();
        explicitlyFaulted.SetStatus(matching);
        Check(RenderClock(explicitlyFaulted, 1_200_000_000UL) == "1:02:03",
            "healthy control before an explicit clock fault");
        explicitlyFaulted.LatchClockFault();
        Check(RenderClock(explicitlyFaulted, 1_210_000_000UL) is null,
            "explicit clock fault hides navigation");
        explicitlyFaulted.SetStatus(null);
        explicitlyFaulted.SetStatus(matching);
        Check(RenderClock(explicitlyFaulted, 1_220_000_000UL) is null,
            "explicit clock fault survives status clearing");

        var observedZero = new NavigationTimeDisplay();
        Check(!observedZero.ObserveClock(0), "zero external clock sample faults without a report");
        observedZero.SetStatus(matching);
        Check(RenderClock(observedZero, 1_200_000_000UL) is null,
            "zero external clock sample remains latched");

        var observedWhileIdle = new NavigationTimeDisplay();
        Check(observedWhileIdle.ObserveClock(1_220_000_000UL),
            "idle external clock observation records a sample");
        observedWhileIdle.SetStatus(matching);
        Check(RenderClock(observedWhileIdle, 1_210_000_000UL) is null,
            "idle external clock observation detects a later rollback");

        // Edited by: OpenAI-Codex_ownership_review
        Check(MainWindow.PassesSourceAndStatusGuard(matching),
            "source guard permits matching sources");
        Check(MainWindow.PassesSourceAndStatusGuard(matching with { NavigationTimeSampleTimestampNs = null }),
            "source guard permits whole source without navigation");
        Check(!MainWindow.PassesSourceAndStatusGuard(matching with { TelemetrySnapshotTimestampNs = null }),
            "source guard rejects absent whole source");
        Check(!MainWindow.PassesSourceAndStatusGuard(matching with { TelemetrySnapshotTimestampNs = 0 }),
            "source guard rejects zero whole source");
        Check(!MainWindow.PassesSourceAndStatusGuard(matching with { TelemetrySnapshotTimestampNs = 1_100_000_001UL }),
            "source guard rejects whole source after envelope");
        Check(!MainWindow.PassesSourceAndStatusGuard(matching with { TimestampNs = 0 }),
            "source guard rejects zero envelope");
        Check(!MainWindow.PassesSourceAndStatusGuard(matching with { NavigationTimeSampleTimestampNs = 1_000_000_001UL }),
            "source guard rejects conflicting direct sources");
        Check(!MainWindow.PassesSourceAndStatusGuard(matching with { NavigationTimeSampleTimestampNs = 0 }),
            "source guard rejects zero direct navigation sample");
        foreach (string oldVersion in new[] { "1.0", "1.1", "1.2" })
            Check(!MainWindow.PassesSourceAndStatusGuard(Parse("1000000000", version: oldVersion)),
                "source guard hides legacy values " + oldVersion);
        foreach (string fault in new[] { "TELEMETRY_UNAVAILABLE", "TELEMETRY_STALE", "GAME_NOT_RUNNING" })
            Check(!MainWindow.PassesSourceAndStatusGuard(matching with { ErrorCode = fault }),
                "source guard rejects telemetry or game fault " + fault);
        foreach (string fault in new[] { "CONTROL_UNAVAILABLE", "COMMAND_TIMEOUT", "MANUAL_OVERRIDE" })
            Check(MainWindow.PassesSourceAndStatusGuard(matching with { ErrorCode = fault }),
                "source guard preserves unrelated error " + fault);
        Check(MainWindow.PassesSourceAndStatusGuard(matching with
        {
            TelemetrySnapshotTimestampNs = ulong.MaxValue,
            NavigationTimeSampleTimestampNs = null,
            TimestampNs = ulong.MaxValue
        }), "source guard accepts equal uint64 maximum source and envelope");


        var scopedClock = new NavigationTimeDisplay();
        Check(!scopedClock.ClockFaulted, "clock accessor begins healthy");
        Check(!scopedClock.TryGetObservedNow(out ulong absentNow) && absentNow == 0,
            "clock accessor has no value without status");
        scopedClock.ObserveClock(1_100_000_000UL);
        Check(!scopedClock.TryGetObservedNow(out ulong idleNow) && idleNow == 0,
            "clock accessor hides idle observations");
        scopedClock.SetStatus(matching);
        Check(!scopedClock.TryGetObservedNow(out ulong priorNow) && priorNow == 0,
            "new status requires a new observation");
        Check(scopedClock.ObserveClock(1_200_000_000UL) &&
              scopedClock.TryGetObservedNow(out ulong currentNow) && currentNow == 1_200_000_000UL,
            "status-scoped observation is available");
        scopedClock.SetStatus(null);
        Check(!scopedClock.TryGetObservedNow(out ulong disconnectedNow) && disconnectedNow == 0,
            "disconnect hides prior observation");
        scopedClock.SetStatus(matching);
        Check(!scopedClock.TryGetObservedNow(out ulong reconnectedNow) && reconnectedNow == 0,
            "reconnect requires a new observation");
        scopedClock.ObserveClock(1_200_000_000UL);
        scopedClock.LatchClockFault();
        Check(scopedClock.ClockFaulted, "clock accessor reports explicit latch");
        Check(!scopedClock.TryGetObservedNow(out ulong faultedNow) && faultedNow == 0,
            "latched fault hides prior observation");

        var localAgeMethod = typeof(MainWindow).GetMethod("IsWithinLocalSourceAge",
            BindingFlags.Static | BindingFlags.NonPublic);
        var localFreshMethod = typeof(MainWindow).GetMethod("HasFreshTelemetry",
            BindingFlags.Static | BindingFlags.NonPublic);
        Check(localAgeMethod is not null && localFreshMethod is not null, "local source helpers exist");
        bool LocalAge(UiStatus item, ulong now) =>
            localAgeMethod?.Invoke(null, new object[] { item, now }) is true;
        bool LocalFresh(UiStatus item, ulong now) =>
            localFreshMethod?.Invoke(null, new object[] { item, now }) is true;
        Check(!LocalAge(matching, 1_200_000_000UL), "local source age rejects missing negotiated version");
        Check(!LocalFresh(matching, 1_200_000_000UL), "local telemetry rejects missing negotiated version");
        UiStatus versionMismatch = matching with { NegotiatedVersion = "1.2" };
        Check(!LocalAge(versionMismatch, 1_200_000_000UL), "local source age rejects version mismatch");
        Check(!LocalFresh(versionMismatch, 1_200_000_000UL), "local telemetry rejects version mismatch");
        matching = matching with { NegotiatedVersion = "1.3" };
        Check(LocalAge(matching, 1_250_000_000UL), "local source age accepts exactly 250ms");
        Check(!LocalAge(matching, 1_250_000_001UL), "local source age rejects 250ms plus one");
        Check(!LocalAge(matching, 1_099_999_999UL), "local source age rejects future envelope");
        Check(!LocalAge(matching, 0UL), "local source age rejects zero clock");
        Check(!LocalAge(matching with { ErrorCode = "TELEMETRY_STALE" }, 1_200_000_000UL),
            "local source age preserves stale veto");
        Check(LocalAge(matching with { ErrorCode = "CONTROL_UNAVAILABLE" }, 1_200_000_000UL),
            "local source age preserves unrelated error");
        Check(LocalFresh(matching, 1_250_000_000UL), "local telemetry accepts exactly 250ms");
        Check(!LocalFresh(matching, 1_250_000_001UL), "local telemetry expires after 250ms");
        Check(!LocalFresh(matching with { AgeS = null }, 1_200_000_000UL), "local telemetry requires reported age");
        Check(!LocalFresh(matching with { SpeedMps = null }, 1_200_000_000UL), "local telemetry preserves speed gate");
        Check(!LocalFresh(matching with { AgeS = 0.250_000_001 }, 1_200_000_000UL),
            "local telemetry preserves reported-age gate");
        var zeroFaultClock = new NavigationTimeDisplay();
        zeroFaultClock.SetStatus(matching);
        zeroFaultClock.ObserveClock(1_100_000_000UL);
        zeroFaultClock.ObserveClock(0UL);
        Check(zeroFaultClock.ClockFaulted &&
              !zeroFaultClock.TryGetObservedNow(out ulong zeroFaultNow) && zeroFaultNow == 0,
            "zero sample latches the clock accessor");
        var rollbackFaultClock = new NavigationTimeDisplay();
        rollbackFaultClock.SetStatus(matching);
        rollbackFaultClock.ObserveClock(1_200_000_000UL);
        rollbackFaultClock.ObserveClock(1_100_000_000UL);
        Check(rollbackFaultClock.ClockFaulted &&
              !rollbackFaultClock.TryGetObservedNow(out ulong rollbackFaultNow) && rollbackFaultNow == 0,
            "rollback latches the clock accessor");
        // Edited by: OpenAI-Codex_ownership_review
        const string vetoTemplate = """{"type":"status","version":"1.3","id":"p-3","timestamp":"1100000000","payload":{"state":"fault","error_code":"__ERROR__","state_revision":0,"telemetry":{"speed_mps":10,"speed_limit_mps":20,"navigation_distance_m":1250,"telemetry_age_s":0.1,"telemetry_snapshot_timestamp_ns":"1000000000","navigation_time_s":3723.9,"navigation_time_sample_timestamp_ns":"1000000000"}}}""";
        foreach (string code in new[] { "TELEMETRY_UNAVAILABLE", "TELEMETRY_STALE", "GAME_NOT_RUNNING" })
        {
            UiStatus reported = UiStatusProtocol.ParseStatus(
                System.Text.Encoding.UTF8.GetBytes(vetoTemplate.Replace("__ERROR__", code)), "1.3");
            Check(reported.HasAgreedVersion && reported.ErrorCode == code &&
                  reported.TelemetrySnapshotTimestampNs == 1_000_000_000UL &&
                  reported.NavigationTimeSampleTimestampNs == 1_000_000_000UL && reported.AgeS == 0.1,
                "parsed veto report retains valid matching timing " + code);
            var vetoDisplay = new NavigationTimeDisplay();
            vetoDisplay.SetStatus(reported);
            Check(RenderClock(vetoDisplay, 1_200_000_000UL) is null,
                "telemetry or game fault hides navigation " + code);
            Check(!vetoDisplay.ClockFaulted &&
                  vetoDisplay.TryGetObservedNow(out ulong observedVetoNow) && observedVetoNow == 1_200_000_000UL,
                "navigation veto still observes a healthy clock " + code);
        }
        foreach (string? code in new string?[] { null, "CONTROL_UNAVAILABLE", "COMMAND_TIMEOUT", "UNKNOWN_CODE" })
        {
            var allowedDisplay = new NavigationTimeDisplay();
            allowedDisplay.SetStatus(matching with { ErrorCode = code });
            Check(RenderClock(allowedDisplay, 1_200_000_000UL) == "1:02:03",
                "unrelated error preserves fresh navigation " + code);
        }
        var vetoClockDisplay = new NavigationTimeDisplay();
        vetoClockDisplay.SetStatus(matching with { ErrorCode = "TELEMETRY_STALE" });
        Check(RenderClock(vetoClockDisplay, 1_220_000_000UL) is null,
            "vetoed navigation remains unavailable");
        vetoClockDisplay.SetStatus(matching with { ErrorCode = null });
        Check(RenderClock(vetoClockDisplay, 1_210_000_000UL) is null && vetoClockDisplay.ClockFaulted,
            "vetoed navigation does not bypass clock rollback observation");

        return (total, failures.ToArray());
    }
}

