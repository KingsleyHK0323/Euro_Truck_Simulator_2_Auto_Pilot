// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using ETS2AP.Ui;

internal static class GameControlMovementProgressChecks
{
    private static readonly GameControlInputs Neutral = new(0, 0, 0);
    private static readonly GameControlInputs Left = new(0.25, 0, 0);
    private static readonly GameControlInputs Right = new(-0.25, 0, 0);

    internal static void Run()
    {
        var normal = new Scenario();
        normal.Next(new GameControlInputs(0.10, 0.10, 0.10));
        Require(normal.Progress.NeutralCaptured && !normal.Progress.SteeringLeft, "All axes need a neutral start.");
        normal.Next(Left);
        Require(normal.Progress.SteeringLeft && !normal.Progress.SteeringLeftReturned, "Positive steering observes left.");
        normal.Next(Neutral);
        normal.Next(Right);
        normal.Next(Neutral);
        normal.Next(new GameControlInputs(0, 0.30, 0));
        Require(normal.Progress.SteeringRightReturned && normal.Progress.ThrottlePressed && !normal.Progress.ThrottleReleased,
            "Steering returns and throttle press are tracked separately.");
        normal.Next(Neutral);
        normal.Next(new GameControlInputs(0, 0, 0.30));
        Require(normal.Progress.ThrottleReleased && normal.Progress.BrakePressed && !normal.Progress.Complete,
            "Brake press must also be released.");
        normal.Next(Neutral);
        Require(normal.Progress.Complete, "All reported movements complete at the inclusive thresholds.");

        var simultaneous = new Scenario();
        simultaneous.Next(Neutral);
        simultaneous.Next(new GameControlInputs(0, 0.50, 0.50));
        simultaneous.Next(new GameControlInputs(0, 0.50, 0));
        Require(!simultaneous.Progress.ThrottlePressed && !simultaneous.Progress.BrakePressed,
            "Simultaneous pedals cannot establish an individual press.");
        simultaneous.Next(Neutral);
        simultaneous.Next(new GameControlInputs(0, 0.30, 0));
        simultaneous.Next(Neutral);
        Require(simultaneous.Progress.ThrottleReleased && !simultaneous.Progress.BrakePressed,
            "Both pedals neutral re-arms an individual press and release.");

        var overlap = new Scenario();
        overlap.Next(Neutral);
        overlap.Next(new GameControlInputs(0, 0.30, 0));
        overlap.Next(new GameControlInputs(0, 0, 0.30));
        overlap.Next(Neutral);
        Require(!overlap.Progress.ThrottleReleased && overlap.Progress.BrakeReleased,
            "Switching directly to the other pedal cannot certify the first pedal's release.");

        var duplicate = new Scenario();
        UiStatus initial = duplicate.Next(Neutral);
        duplicate.Deliver(initial, duplicate.Now);
        Require(duplicate.Progress.NeutralCaptured && !duplicate.Progress.SteeringLeft,
            "The same event cannot advance progress.");
        UiStatus changedSameSource = duplicate.Report(duplicate.Source, ++duplicate.Sequence, Left);
        duplicate.Deliver(changedSameSource, duplicate.Now);
        Require(!duplicate.Progress.NeutralCaptured && !duplicate.Progress.SteeringLeft,
            "Changed axes under an unchanged source timestamp invalidate progress.");
        duplicate.Next(Neutral);
        duplicate.Next(Left);
        Require(duplicate.Progress.SteeringLeft, "A later neutral sample and later movement allow retry.");

        var reordered = new Scenario();
        reordered.Next(Neutral);
        UiStatus newerSequence = reordered.Report(reordered.Source + 10_000_000UL, 3, Left);
        reordered.Deliver(newerSequence, reordered.Source + 10_000_000UL);
        UiStatus olderSequence = reordered.Report(reordered.Source + 10_000_000UL, 2, Neutral);
        reordered.Deliver(olderSequence, reordered.Source + 10_000_000UL);
        Require(!reordered.Progress.NeutralCaptured, "An older event sequence cannot continue a newer event's progress.");
        reordered.Next(Neutral);
        Require(reordered.Progress.NeutralCaptured && !reordered.Progress.SteeringLeft,
            "A later event starts again from neutral after an ordering failure.");

        var rejected = new Scenario();
        rejected.Next(Neutral);
        rejected.Next(Left);
        ulong rejectedSource = rejected.Source + 10_000_000UL;
        UiStatus unavailable = rejected.Report(rejectedSource, 4, Neutral) with { ErrorCode = "TELEMETRY_STALE" };
        rejected.Deliver(unavailable, rejectedSource);
        Require(!rejected.Progress.NeutralCaptured, "A telemetry veto clears progress.");
        UiStatus delayed = rejected.Report(rejectedSource + 10_000_000UL, 3, Neutral);
        rejected.Deliver(delayed, rejectedSource + 10_000_000UL);
        Require(!rejected.Progress.NeutralCaptured, "A rejected newer event cannot make an older event current.");
        rejected.Next(Neutral);
        Require(rejected.Progress.NeutralCaptured && !rejected.Progress.SteeringLeft, "A fresh later event can restart.");

        var missing = new Scenario();
        missing.Next(Neutral);
        missing.Next(Left);
        missing.Next(new GameControlInputs(null, 0, 0));
        Require(!missing.Progress.NeutralCaptured && !missing.Progress.SteeringLeft, "A missing axis clears all progress.");
        missing.Next(Neutral);
        missing.Next(new GameControlInputs(double.NaN, 0, 0));
        Require(!missing.Progress.NeutralCaptured, "A nonfinite axis cannot provide progress.");

        var stale = new Scenario();
        UiStatus staleSample = stale.Next(Neutral);
        stale.Deliver(staleSample, stale.Source + 250_000_001UL);
        Require(!stale.Progress.NeutralCaptured, "An expired sample clears progress.");
        UiStatus freshAfterStale = stale.Report(stale.Now + 1, ++stale.Sequence, Neutral);
        stale.Deliver(freshAfterStale, stale.Now + 1);
        Require(stale.Progress.NeutralCaptured && !stale.Progress.SteeringLeft, "Fresh later data can restart after expiry.");

        var boundary = new Scenario();
        UiStatus edge = boundary.Report(boundary.Source, 1, Neutral);
        boundary.Deliver(edge, boundary.Source + 250_000_000UL);
        Require(boundary.Progress.NeutralCaptured, "A snapshot exactly 250 ms old remains eligible.");
        boundary.Deliver(edge, boundary.Source + 250_000_001UL);
        Require(!boundary.Progress.NeutralCaptured, "The same snapshot expires one nanosecond later.");

        var gap = new Scenario();
        gap.Next(Neutral);
        gap.Next(Left);
        UiStatus afterGap = gap.Report(gap.Source + 250_000_001UL, ++gap.Sequence, Neutral);
        gap.Deliver(afterGap, gap.Source + 250_000_001UL);
        Require(gap.Progress.NeutralCaptured && !gap.Progress.SteeringLeft,
            "A gap greater than 250 ms cannot join two movement sequences.");

        var session = new Scenario();
        session.Next(Neutral);
        UiStatus old = session.Next(Left);
        session.Progress.Invalidate();
        session.Deliver(old, session.Now);
        Require(!session.Progress.NeutralCaptured, "After an observed focus or panel loss the previous event cannot restart progress.");
        session.Session = session.Session with { Generation = 2 };
        UiStatus previousGeneration = session.Report(session.Source + 10_000_000UL, ++session.Sequence, Neutral,
            generation: 1);
        session.Deliver(previousGeneration, session.Source + 10_000_000UL);
        Require(!session.Progress.NeutralCaptured, "A status bound to the old connection cannot start the new connection.");
        session.Next(Neutral);
        Require(session.Progress.NeutralCaptured && !session.Progress.SteeringLeft, "New connection requires a fresh neutral observation.");
        session.Next(Left);
        session.Session = session.Session with { GamePid = 222, GameStartTicks = 200 };
        session.Next(Left);
        Require(!session.Progress.NeutralCaptured && !session.Progress.SteeringLeft, "A new game instance cannot inherit progress.");
        session.Next(Neutral);
        Require(session.Progress.NeutralCaptured, "A new game can restart from its neutral observation.");

        var clock = new Scenario();
        clock.Next(Neutral);
        UiStatus same = clock.Report(clock.Source + 1, ++clock.Sequence, Left);
        clock.Deliver(same, clock.Now - 1);
        clock.Deliver(same, clock.Source + 2);
        Require(!clock.Progress.NeutralCaptured && !clock.Progress.SteeringLeft, "A clock rollback remains unavailable.");

        UiStatus unbound = Scenario.Raw(1_000_000_000UL, Neutral);
        UiStatus first = UiPipeClient.BindStatusToEvent(unbound, 1, 1, 1);
        UiStatus second = UiPipeClient.BindStatusToEvent(unbound, 1, 2, 2);
        Require(unbound.EventIdentity is null && first.EventIdentity == new UiStatusEventIdentity(1, 1, 1) &&
            second.EventIdentity == new UiStatusEventIdentity(1, 2, 2),
            "Each status keeps its original connection and sequence without mutating another status.");
        Require(UiStatusEventIdentity.Matches(first, 1, 1, 1) &&
            !UiStatusEventIdentity.Matches(null, 1, 1, 1) &&
            !UiStatusEventIdentity.Matches(first, 1, 1, 2) &&
            !UiStatusEventIdentity.Matches(first, 1, 2, 1) &&
            !UiStatusEventIdentity.Matches(unbound, 1, 1, 1),
            "The status must match the current epoch, generation and event sequence exactly.");
    }

    private sealed class Scenario
    {
        internal readonly GameControlMovementProgress Progress = new();
        private readonly GameControlInputDisplay _display = new();
        internal GameControlMovementSession Session = new(1, 1, 111, 100);
        internal ulong Source = 1_000_000_000UL, Now = 1_000_000_000UL;
        internal long Sequence;

        internal UiStatus Next(GameControlInputs inputs)
        {
            ulong source = Math.Max(Source + 10_000_000UL, Now + 1);
            UiStatus status = Report(source, ++Sequence, inputs);
            Deliver(status, source);
            return status;
        }

        internal UiStatus Report(ulong source, long sequence, GameControlInputs? inputs, long? generation = null) =>
            UiPipeClient.BindStatusToEvent(Raw(source, inputs), Session.Epoch, generation ?? Session.Generation, sequence);

        internal void Deliver(UiStatus status, ulong now)
        {
            if (status.TelemetrySnapshotTimestampNs is ulong source) Source = Math.Max(Source, source);
            if (status.EventIdentity is UiStatusEventIdentity identity) Sequence = Math.Max(Sequence, identity.Sequence);
            bool bound = status.EventIdentity is UiStatusEventIdentity origin && origin.Epoch == Session.Epoch &&
                origin.Generation == Session.Generation && origin.Sequence > 0;
            GameControlInputs? projected = _display.Project(bound ? status : null, now, true, true, true);
            Progress.Observe(Session, status, projected, now);
            Now = Math.Max(Now, now);
        }

        internal static UiStatus Raw(ulong source, GameControlInputs? inputs) =>
            new("ready", null, 1, 0, 0, 0, 0, null, new NativeControlStatus("connected", "disengaged", null),
                source, null, null)
            {
                MessageVersion = "1.3", NegotiatedVersion = "1.3",
                TelemetrySnapshotTimestampNs = source, ControlInputs = inputs
            };
    }

    private static void Require(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }
}
