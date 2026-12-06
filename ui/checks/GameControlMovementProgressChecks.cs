// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_setup_response
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_Source_Code
using ETS2AP.Ui;

internal static class GameControlMovementProgressChecks
{
    private static readonly GameControlInputs Neutral = new(0, 0, 0);
    private static readonly GameControlInputs Left = new(0.25, 0, 0);
    private static readonly GameControlInputs Right = new(-0.25, 0, 0);

    internal static void Run()
    {
        CheckAppliedMovements();
        var normal = new Scenario();
        Require(normal.Progress.Dismissal == GameControlSetupDismissal.Skip,
            "A connected player without a movement sample can skip.");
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
        Require(normal.Progress.ThrottleReleased && normal.Progress.BrakePressed && !normal.Progress.Complete &&
            normal.Progress.Dismissal == GameControlSetupDismissal.Skip,
            "Brake press must also be released.");
        normal.Next(Neutral);
        Require(normal.Progress.Complete && normal.Progress.Dismissal == GameControlSetupDismissal.Done,
            "Done requires all reported movements, including the last release.");
        GameControlSetupPrompt RegisteredPrompt()
        {
            var prompt = new GameControlSetupPrompt();
            prompt.ObserveGame(normal.Session.GameStartTicks);
            Require(prompt.TryStart(normal.Session.GameStartTicks, 1, 1) &&
                prompt.Advance(2, normal.Session, null) == GameControlSetupTransition.Connected,
                "The dismissal check requires a registered session.");
            return prompt;
        }
        var valid = RegisteredPrompt();
        Require(valid.TryDismiss(GameControlSetupDismissal.Done, () => normal.Progress.Complete) &&
            !valid.IsVisible(true), "A current Done click must dismiss the panel.");
        var expired = RegisteredPrompt();
        UiStatus lastSample = normal.Report(normal.Source, normal.Sequence, Neutral);
        Require(!expired.TryDismiss(normal.Progress.Dismissal, () =>
        {
            normal.Deliver(lastSample, normal.Source + 250_000_001);
            return normal.Progress.Complete;
        }) && expired.IsVisible(true) && normal.Progress.Dismissal == GameControlSetupDismissal.Skip,
            "A Done click that discovers expiry must show Skip and keep the panel open.");
        Require(expired.TryDismiss(GameControlSetupDismissal.Skip, () => normal.Progress.Complete) &&
            !expired.IsVisible(true), "Only a separate Skip click may dismiss the expired check.");
        void VerifyDoneRevoked(Action<Scenario, UiStatus> interrupt)
        {
            var check = new Scenario();
            check.Next(Neutral);
            check.Next(new GameControlInputs(0.5, 0.5, 0));
            check.Next(Neutral);
            check.Next(new GameControlInputs(-0.5, 0, 0.5));
            UiStatus last = check.Next(Neutral);
            Require(check.Progress.Dismissal == GameControlSetupDismissal.Done, "Expected a completed check.");
            interrupt(check, last);
            check.Next(Neutral);
            Require(check.Progress.Dismissal == GameControlSetupDismissal.Skip, "Old completion survived interruption.");
        }
        VerifyDoneRevoked((s, last) => s.Deliver(last, s.Now + 250_000_001));
        VerifyDoneRevoked((s, _) => s.Next(new GameControlInputs(0, null, 0)));
        VerifyDoneRevoked((s, last) => s.Deliver(last with { Control = new("disconnected", null, null) }, s.Now));
        VerifyDoneRevoked((s, last) => s.Deliver(last with { Perception = null }, s.Now));
        VerifyDoneRevoked((s, last) => s.Deliver(last with { ControlResponse = null }, s.Now));
        VerifyDoneRevoked((s, last) => s.Deliver(last with { NegotiatedVersion = "1.2" }, s.Now));
        VerifyDoneRevoked((s, last) => s.Deliver(last with {
            Perception = last.Perception! with { FrameValid = false, GameFocused = false } }, s.Now));
        VerifyDoneRevoked((s, last) =>
        {
            ulong later = s.Now + 150_000_001UL;
            UiStatus replacement = s.Report(later, ++s.Sequence, Neutral) with { Perception = last.Perception };
            s.Deliver(replacement, later);
            Require(!s.Progress.NeutralCaptured && !s.Progress.Complete,
                "A new envelope and fresh axes cannot renew the old frame.");
        });
        VerifyDoneRevoked((s, _) => s.Session = s.Session with { Generation = 2 });
        VerifyDoneRevoked((s, _) => s.Progress.Invalidate());

        var expiredBetween = new Scenario();
        expiredBetween.Next(Neutral);
        UiStatus lastLeft = expiredBetween.Next(Left);
        expiredBetween.Deliver(lastLeft with { AgeS = 0.25 }, expiredBetween.Now);
        expiredBetween.Next(Neutral);
        Require(expiredBetween.Progress.NeutralCaptured && !expiredBetween.Progress.SteeringLeft,
            "Fresh replacement data cannot bridge expiry of the previous reading's reported age.");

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
        ulong received = boundary.Source + 250_000_000UL;
        UiStatus edge = boundary.Report(boundary.Source, 1, Neutral) with {
            TimestampNs = received, Perception = new(true, 0, true, false, false, null, null)
                { ObservationTimestampNs = received } };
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

    private static void CheckAppliedMovements()
    {
        var stuck = new Scenario();
        var reversed = new Scenario();
        var gas = new GameControlInputs(0, 0.6, 0);
        var brake = new GameControlInputs(0, 0, 0.6);
        foreach (var raw in new[] { Neutral, Left, Neutral, Right, Neutral, gas, Neutral, brake, Neutral })
        {
            stuck.Next(raw, Neutral);
            reversed.Next(raw, new GameControlInputs(-raw.Steering, raw.Brake, raw.Throttle));
        }
        foreach (var check in new[] { stuck, reversed })
            Require(check.Progress.NeutralCaptured && !check.Progress.SteeringLeft &&
                !check.Progress.ThrottlePressed && !check.Progress.BrakePressed &&
                check.Progress.Dismissal == GameControlSetupDismissal.Skip,
                "A complete raw script cannot certify a stationary or reversed response.");

        var lag = new Scenario();
        lag.Next(Left, Right);
        Require(!lag.Progress.NeutralCaptured, "Opposite steering does not average to neutral.");
        lag.Next(Neutral);
        lag.Next(Left, Neutral);
        Require(!lag.Progress.SteeringLeft, "Steering waits for both readings in the requested direction.");
        lag.Next(Left);
        lag.Next(Neutral, Left);
        Require(lag.Progress.SteeringLeft && !lag.Progress.SteeringLeftReturned,
            "A delayed steering return cannot use the raw center alone.");
        lag.Next(Neutral);
        lag.Next(gas, Neutral);
        Require(lag.Progress.SteeringLeftReturned && !lag.Progress.ThrottlePressed,
            "A delayed throttle must reach the press threshold.");
        lag.Next(gas);
        lag.Next(Neutral, gas);
        Require(!lag.Progress.ThrottleReleased, "A held applied throttle cannot count as released.");
        lag.Next(Neutral);
        Require(lag.Progress.ThrottleReleased, "Releasing both readings completes the throttle check.");

        var replay = new Scenario();
        UiStatus baseline = replay.Next(Neutral);
        ulong observed = baseline.ControlResponse!.ObservedNs;
        ulong later = replay.Source + 10_000_000;
        UiStatus sameObservation = replay.Report(later, ++replay.Sequence, Left) with {
            ControlResponse = new(observed, Left) };
        replay.Deliver(sameObservation, later);
        Require(replay.Progress.AppliedAxes is null && !replay.Progress.SteeringLeft,
            "Refreshing the snapshot cannot legitimize different axes at the same observation time.");
        replay.Deliver(replay.Report(later + 1, ++replay.Sequence, Neutral) with {
            ControlResponse = new(observed, Neutral) }, later + 1);
        Require(!replay.Progress.NeutralCaptured, "A replay cannot restart an invalidated movement check.");
        replay.Next(Neutral);
        replay.Deliver(replay.Report(later + 30_000_000, ++replay.Sequence, Left) with {
            ControlResponse = new(observed - 1, Left) }, later + 30_000_000);
        Require(replay.Progress.AppliedAxes is null, "A regressing observation time clears the applied line.");

        var freshness = new Scenario();
        ulong snapshot = freshness.Now + 250_000_000;
        UiStatus boundary = freshness.Report(snapshot, 1, Neutral) with {
            ControlResponse = new(freshness.Now, Neutral) };
        freshness.Deliver(boundary, snapshot);
        Require(freshness.Progress.NeutralCaptured, "An observation exactly 250 ms old qualifies.");
        freshness.Deliver(boundary, snapshot + 1);
        Require(freshness.Progress.AppliedAxes is null, "A new overall snapshot cannot extend the observed axes' lifetime.");

        var ageChange = new Scenario();
        ulong original = ageChange.Now;
        ageChange.Deliver(ageChange.Report(original, 1, Neutral) with { AgeS = 0.24 }, original);
        UiStatus optimistic = ageChange.Report(original + 5_000_000, 2, Neutral) with {
            ControlResponse = new(original, Neutral) };
        ageChange.Deliver(optimistic, original + 10_000_000);
        Require(ageChange.Progress.NeutralCaptured, "The first response's conservative deadline is inclusive.");
        ageChange.Deliver(optimistic, original + 10_000_001);
        Require(ageChange.Progress.AppliedAxes is null, "A later lower age cannot extend the same observation.");

        var timeOrder = new Scenario();
        ulong start = timeOrder.Now;
        timeOrder.Deliver(timeOrder.Report(start, 1, Neutral) with { TimestampNs = start + 40_000_000 }, start + 40_000_000);
        timeOrder.Deliver(timeOrder.Report(start + 10_000_000, 2, Left) with { TimestampNs = start + 20_000_000 }, start + 40_000_000);
        Require(!timeOrder.Progress.SteeringLeft && timeOrder.Progress.AppliedAxes is null,
            "An older message timestamp cannot advance newer event and observation counters.");

        var prompt = new GameControlSetupPrompt();
        prompt.ObserveGame(100);
        Require(prompt.TryStart(100, 1, observed) && !prompt.HasPostStartMovementReadings(sameObservation, later),
            "A pre-existing axis observation cannot count even when the snapshot and image arrived after setup began.");
        Require(prompt.HasPostStartMovementReadings(sameObservation with { ControlResponse = new(observed + 1, Left) }, later),
            "A strictly post-start response, snapshot and image can supply movement evidence.");
    }

    private sealed class Scenario
    {
        internal readonly GameControlMovementProgress Progress = new();
        private readonly GameControlInputDisplay _display = new();
        internal GameControlMovementSession Session = new(1, 1, 111, 100);
        internal ulong Source = 1_000_000_000UL, Now = 1_000_000_000UL;
        internal long Sequence;

        internal UiStatus Next(GameControlInputs inputs, GameControlInputs? applied = null)
        {
            ulong source = Math.Max(Source + 10_000_000UL, Now + 1);
            UiStatus status = Report(source, ++Sequence, inputs, applied: applied);
            Deliver(status, source);
            return status;
        }

        internal UiStatus Report(ulong source, long sequence, GameControlInputs? inputs, long? generation = null,
            GameControlInputs? applied = null) =>
            UiPipeClient.BindStatusToEvent(Raw(source, inputs, applied), Session.Epoch, generation ?? Session.Generation, sequence);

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

        internal static UiStatus Raw(ulong source, GameControlInputs? inputs, GameControlInputs? applied = null) =>
            new("ready", null, 1, 0, 0, 0, 0,
                new PerceptionStatus(true, 0, true, false, false, null, null) { ObservationTimestampNs = source },
                new NativeControlStatus("connected", "disengaged", null),
                source, null, null)
            {
                MessageVersion = "1.3", NegotiatedVersion = "1.3",
                TelemetrySnapshotTimestampNs = source, ControlInputs = inputs,
                ControlResponse = (applied ?? inputs) is { } axes ? new(source, axes) : null
            };
    }

    private static void Require(bool value, string message)
    {
        if (!value) throw new InvalidOperationException(message);
    }
}
