// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_traffic_display
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_driver_authorization
// Edited by: OpenAI-Codex
using ETS2AP.Ui;

internal static class DriverAssistSessionChecks
{
    private const ulong Second = 1_000_000_000UL;

    internal static void Run()
    {
        var desktop = NewConnected();
        Require(InputMonitorSafety.AllowsBackgroundWait(true, true, false) &&
            !InputMonitorSafety.AllowsBackgroundWait(true, false, false) &&
            !InputMonitorSafety.AllowsBackgroundWait(false, true, false) &&
            !InputMonitorSafety.AllowsBackgroundWait(true, true, true),
            "Background selection requires validated coverage, available raw input and recognized devices.");
        Require(!desktop.ObserveInput(Second + 15, false, false, false, false, true).Authorized &&
            desktop.CanArm(Second + 19) && desktop.TryArm(Second + 20, 1, 1),
            "An intentionally unpolled desktop sample can start waiting without granting input.");
        Require(!desktop.ObserveInput(Second + 30, false, false, false, false, true).Authorized &&
            desktop.Stage(Second + 35, 1, 1) == DriverAssistStage.WaitingForGame,
            "An unfocused desktop tick must preserve only the pending request.");
        Require(desktop.ObserveInput(Second + 40, true, true, true, false).Authorized &&
            !desktop.IsAuthorized(1, Second + 40, Second + 150_000_041),
            "A verified healthy refocus permits a grant only while the exact sample is fresh.");
        Require(!desktop.ObserveInput(Second + 150_000_042, false, false, false, false, true).Authorized &&
            desktop.Stage(Second + 150_000_043, 1, 1) == DriverAssistStage.Idle,
            "The desktop-only waiting exception must never survive a subsequent loss of focus.");
        desktop = NewConnected();
        _ = desktop.ObserveInput(Second + 15, false, false, false, false, true);
        Require(desktop.TryArm(Second + 20, 1, 1) &&
            !desktop.ObserveInput(Second + 30, true, true, false, false).Authorized &&
            desktop.Stage(Second + 35, 1, 1) == DriverAssistStage.Idle,
            "Failed monitoring or unvalidated device coverage on refocus must cancel the request.");
        var session = new DriverAssistSession();
        long first = session.Connect(Second);
        Require(first > 0, "A new physical-input connection must have a positive identity.");
        _ = session.ObserveInput(Second + 10, false, false, true, false);
        Require(!session.TryArm(Second + 20, 1, 1), "A sent neutral baseline is required before opt-in.");
        session.BaselineSent(first);
        Require(session.TryArm(Second + 20, 1, 1), "A healthy connection should accept one opt-in.");
        Require(!session.ObserveInput(Second + 30, false, false, true, false).Authorized,
            "An unfocused pending choice must not authorize control.");
        Require(session.ObserveInput(Second + 40, true, true, true, false).Authorized,
            "A focused, healthy observation should permit the separate authorization flag.");
        Require(!session.TryTakeEngage(Second + 45, 1, 1, out _) &&
            session.Stage(Second + 45, 1, 1) == DriverAssistStage.WaitingForReady,
            "Do not send engage until a fresh authorized report was written.");
        session.GrantSent(first, Second + 40);
        Require(session.TryTakeEngage(Second + 50, 1, 1, out ulong deadline) &&
            deadline == 6 * Second + 20, "The engage request must retain its original deadline.");
        Require(!session.TryTakeEngage(Second + 60, 1, 1, out _),
            "A pending request must never be sent twice.");

        session = ReadyToRequest(1, 1);
        Require(session.TryTakeEngage(Second + 50, 1, 1, out _), "Expected a request.");
        Require(session.Confirm(Second + 60, 1, 1), "A matching confirmation should complete the session.");
        Require(!session.ObserveInput(Second + 70, false, false, true, false).Authorized &&
            session.Stage(Second + 80, 1, 1) == DriverAssistStage.Idle,
            "Losing game focus must revoke an active session.");
        Require(!session.ObserveInput(Second + 90, true, true, true, false).Authorized,
            "Regaining focus must not re-arm a revoked session.");

        session = ReadyToRequest(1, 1);
        Require(!session.ObserveInput(Second + 50, true, true, true, true).Authorized &&
            session.Stage(Second + 60, 1, 1) == DriverAssistStage.Idle,
            "Manual input must revoke authorization.");
        Require(!session.ObserveInput(Second + 70, true, true, true, false).Authorized,
            "Releasing manual input must not re-arm a session.");

        session = ReadyToRequest(1, 1);
        Require(!session.ObserveInput(Second + 50, true, false, true, false).Authorized &&
            session.Stage(Second + 60, 1, 1) == DriverAssistStage.Idle,
            "An invalid game frame must revoke authorization.");
        session = NewConnected();
        _ = session.ObserveInput(Second + 15, false, false, false, false);
        Require(!session.TryArm(Second + 20, 1, 1),
            "Unvalidated physical-input coverage must block opt-in.");

        session = ReadyToRequest(1, 1);
        session.Cancel();
        Require(session.TryArm(Second + 50, 1, 1), "A fresh explicit request may start a new window.");
        _ = session.ObserveInput(Second + 60, true, true, true, false);
        session.GrantSent(1, Second + 40);
        Require(!session.TryTakeEngage(Second + 70, 1, 1, out _),
            "A completed write from a previous request must not satisfy the new one.");
        session.GrantSent(1, Second + 60);
        Require(session.TryTakeEngage(Second + 80, 1, 1, out _),
            "A new authorized write may satisfy the new request.");

        session = ReadyToRequest(1, 1);
        session.Disconnect(1);
        long second = session.Connect(2 * Second);
        session.BaselineSent(second);
        Require(second != 1 && !session.ObserveInput(2 * Second + 10, true, true, true, false).Authorized,
            "A reconnect must require a new explicit opt-in.");
        session.Disconnect(1);
        Require(session.CanArm(2 * Second + 20), "An old disconnect must not retire the new connection.");

        session = ReadyToRequest(1, 1);
        Require(session.Stage(Second + 50, 2, 1) == DriverAssistStage.Idle,
            "A new service epoch must revoke the old request.");
        session = ReadyToRequest(1, 1);
        Require(session.Stage(Second + 50, 1, 2) == DriverAssistStage.Idle,
            "A new service generation must revoke the old request.");
        session = ReadyToRequest(1, 1);
        session.Cancel();
        Require(!session.ObserveInput(Second + 50, true, true, true, false).Authorized,
            "Cancel must clear the grant.");

        session = NewConnected();
        Require(session.TryArm(Second + 20, 1, 1), "Expected a pending opt-in.");
        _ = session.ObserveInput(6 * Second + 20, false, false, true, false);
        Require(session.Stage(6 * Second + 20, 1, 1) == DriverAssistStage.WaitingForGame,
            "The five-second deadline is inclusive.");
        Require(!session.ObserveInput(6 * Second + 21, true, true, true, false).Authorized &&
            session.Stage(6 * Second + 21, 1, 1) == DriverAssistStage.Idle,
            "An expired opt-in must not become authorized after focus returns.");

        session = NewConnected();
        Require(session.TryArm(Second + 20, 1, 1), "Expected a pending opt-in.");
        Require(session.Stage(Second + 150_000_011, 1, 1) == DriverAssistStage.Idle,
            "A stale input observation must revoke the pending choice.");
        session = ReadyToRequest(1, 1);
        Require(!session.ObserveInput(Second + 30, true, true, true, false).Authorized &&
            !session.TryArm(Second + 80, 1, 1), "A clock rollback must stay fail-closed.");
        CheckReportedReadiness();
    }

    private static DriverAssistSession NewConnected()
    {
        var session = new DriverAssistSession();
        long connection = session.Connect(Second);
        _ = session.ObserveInput(Second + 10, false, false, true, false);
        session.BaselineSent(connection);
        return session;
    }

    private static DriverAssistSession ReadyToRequest(long epoch, long generation)
    {
        DriverAssistSession session = NewConnected();
        Require(session.TryArm(Second + 20, epoch, generation), "Expected an opt-in.");
        Require(session.ObserveInput(Second + 40, true, true, true, false).Authorized,
            "Expected a focused observation.");
        session.GrantSent(1, Second + 40);
        return session;
    }

    private static void CheckReportedReadiness()
    {
        var perception = new PerceptionStatus(true, 0.04, true, true, false, 0.70, true)
        {
            ObservationTimestampNs = 1_060_000_000UL
        };
        var control = new NativeControlStatus("connected", "disengaged", "none");
        var status = new UiStatus("ready", null, 7, 10, 20, 100, 0.10,
            perception, control, 1_100_000_000UL, null, null)
        {
            MessageVersion = "1.3", NegotiatedVersion = "1.3",
            TelemetrySnapshotTimestampNs = Second
        };
        const ulong now = 1_200_000_000UL;
        Require(MainWindow.DriverAssistReportReady(status, now, false), "Expected a fully gated ready report.");
        Require(!MainWindow.DriverAssistReportReady(status with { NegotiatedVersion = "1.2" }, now, false),
            "Mismatched versions must not authorize a request.");
        Require(!MainWindow.DriverAssistReportReady(status with { TelemetrySnapshotTimestampNs = null }, now, false),
            "Missing source time must not authorize a request.");
        Require(!MainWindow.DriverAssistReportReady(status with { AgeS = 0.251 }, now, false),
            "Expired service telemetry must not authorize a request.");
        Require(!MainWindow.DriverAssistReportReady(status with { ErrorCode = "CONTROL_UNAVAILABLE" }, now, false),
            "A reported error must not authorize a request.");
        foreach (PerceptionStatus rejected in new[]
        {
            perception with { FrameValid = false }, perception with { GameFocused = false },
            perception with { InputMonitorHealthy = false }, perception with { ManualInputActive = true },
            perception with { FrontClear = null }, perception with { FrontClear = false },
            perception with { LaneConfidence = 0.69 }, perception with { FrameAgeS = 0.051 }
        })
            Require(!MainWindow.DriverAssistReportReady(status with { Perception = rejected }, now, false),
                "Each independent perception gate must be satisfied.");
        Require(!MainWindow.DriverAssistReportReady(status with
        {
            Control = control with { Connection = "disconnected", State = null, Reason = null }
        }, now, false), "A disconnected native control channel must block a request.");
        var engaged = status with
        {
            State = "engaged", Control = control with { State = "engaged" }
        };
        Require(MainWindow.DriverAssistReportReady(engaged, now, true),
            "An engaged report requires a matching native engaged state.");
        foreach (var report in new[] { status, engaged })
        {
            bool confirming = report.State == "engaged";
            Require(!MainWindow.DriverAssistReportReady(report with
            {
                Perception = perception with { GameTrafficCaution = true, FrontClear = true }
            }, now, confirming), "A traffic warning overrides a conflicting clear observation at both driving gates.");
            foreach (string source in new[] { "image", "game", "both" })
                Require(!MainWindow.DriverAssistReportReady(report with
                {
                    Perception = perception with { SignalCaution = source, FrontClear = true }
                }, now, confirming), "A possible red light must veto a request or confirmation from " + source);
            foreach (ulong? source in new ulong?[] { null, 0, now - 150_000_001, report.TimestampNs + 1 })
                Require(!MainWindow.DriverAssistReportReady(report with
                {
                    Perception = perception with { ObservationTimestampNs = source }
                }, now, confirming), "A recent status cannot refresh missing, expired or future pixels.");

            var boundaries = report with
            {
                TelemetrySnapshotTimestampNs = now - 250_000_000,
                AgeS = 0.15,
                Perception = perception with { ObservationTimestampNs = now - 150_000_000, FrameAgeS = 0.05 }
            };
            Require(MainWindow.DriverAssistReportReady(boundaries, now, confirming),
                "The source and reported ages are inclusive at both limits.");
            Require(!MainWindow.DriverAssistReportReady(boundaries with { AgeS = 0.150000001 }, now, confirming),
                "Telemetry age includes time spent in transit even with a fresh source timestamp.");
            Require(!MainWindow.DriverAssistReportReady(boundaries with
            {
                Perception = boundaries.Perception! with { FrameAgeS = 0.050000001 }
            }, now, confirming), "Perception age includes time spent in transit independently of telemetry.");
            Require(!MainWindow.DriverAssistReportReady(report with { TelemetrySnapshotTimestampNs = now - 250_000_001 },
                now, confirming), "The source telemetry clock expires even when the reported age is recent.");
        }
        Require(!MainWindow.DriverAssistReportReady(status with { State = "engaged" }, now, true),
            "A service claim alone must not confirm native engagement.");
    }

    private static void Require(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }
}
