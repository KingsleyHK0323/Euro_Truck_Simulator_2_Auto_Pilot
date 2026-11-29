// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_lock_review
// Research candidate only: not wired to the WPF window or registered in the checks runner.
using System;
using System.Collections.Generic;

namespace ETS2AP.Ui.Checks.Research;

internal enum FrameEventKind { Starting, Status, Disconnected, Refresh }
// Expired means a connected report is unavailable; it does not prove the peer is alive.
internal enum FrameKind { Offline, Current, ReportedOnly, Expired, Faulted, Closed }
internal enum FrameFault { None, Clock, QueueOverflow, RevisionExhausted, InvalidInput, Token }
internal enum FrameOffer { Queued, Rejected, Faulted, Closed }

internal sealed record FrameControl(string Connection, string? State, string? Reason);
internal sealed record FramePerception(bool FrameValid, double? FrameAgeS, bool GameFocused,
    bool InputMonitorHealthy, bool ManualInputActive, double? LaneConfidence, bool? FrontClear);
internal sealed record FramePerceptionView(bool FrameValid, bool GameFocused,
    bool InputMonitorHealthy, bool? ManualInputActive, double? LaneConfidence, bool? FrontClear);

// Input is expected to have passed the existing UI protocol parser. The candidate does not
// parse messages, prove peer identity, or establish freshness of individual channels.
// It does not format km/h or navigation time; existing overflow and display-length guards
// are still required before displaying its numeric fields.
internal sealed record FrameReport(string MessageVersion, string? NegotiatedVersion,
    string State, string? ErrorCode, ulong StatusTimestampNs, ulong? SnapshotTimestampNs,
    ulong? NavigationTimestampNs, double? AgeS, double? SpeedMps, double? SpeedLimitMps,
    double? DistanceM, double? NavigationTimeS, FramePerception? Perception, FrameControl? Control);

internal sealed record FrameEvent(FrameEventKind Kind, long Epoch, long Generation,
    long Sequence, FrameReport? Report = null);

// Unknown checklist values use null. State/error strings must still be mapped through the
// existing localized presentation; a ReportedOnly state is explicitly unverified.
internal sealed record PresentationFrame(FrameKind Kind, long Epoch, long Generation, long Sequence,
    string? ReportedState, string? ReportedError, string? EffectiveError,
    bool? GameAvailable, bool? ConnectorAvailable, double? SpeedMps, double? SpeedLimitMps,
    double? DistanceM, double? CopyAgeS, double? NavigationTimeS,
    FramePerceptionView? Perception, FrameControl? Control);

// A lease belongs to exactly one coordinator instance as well as one revision.
internal readonly record struct FrameLease(object? Owner, long Revision);

// Single-owner data model: every method must be called on the same UI owner thread.
// No method reads a clock, raises an event, writes the UI, or accesses the clipboard.
// Callers provide QPC samples in observation order; null denotes an observation failure.
// Offer time is the time of the caller's observation, not the pipe receive time. Offer
// and TryCopy consume their clock sample even when an event is rejected or a copy
// is deferred. TryBegin consumes a sample only when idle and queued work exists.
// Consumed null, zero, or decreasing readings latch a fault until a new instance is created.
// Equal readings are accepted. Disconnect and epoch changes do not reset clock history.
//
// Offer queues events with a finite item bound. Overflow permanently fails closed. An
// accepted reentrant event invalidates an outstanding lease immediately. TryBegin drains
// queued events in order and returns one immutable candidate. The caller must stop applying
// it when IsLive becomes false, and only Complete can publish it for TryCopy. TryCopy also
// samples the caller's clock; it requests a refresh and returns false while busy, pending,
// or when the committed frame has changed with time. A false result must not be copied.
// Close, token fault, or epoch advance invalidate old leases immediately. A lease cannot
// retract a WPF setter or clipboard operation already in progress; integration and actual
// WPF/UI Automation atomicity remain unproven. A caller must apply its own unavailable
// display on fault or close. The item bound is not a hard RSS bound.
internal sealed class UiAtomicFrameQueueResearch
{
    private const ulong MaximumStatusAgeNs = 1_000_000_000UL;
    private const ulong MaximumSnapshotAgeNs = 250_000_000UL;
    private const int MaximumCapacity = 128;
    private const int MaximumStringLength = 65_536;

    private sealed record Pending(FrameEvent Event, bool RejectedAtArrival);
    private readonly object _leaseOwner = new();
    private readonly Queue<Pending> _pending = new();
    private readonly int _capacity;
    private long _epoch, _generation, _sequence, _revision;
    private ulong _lastObservedNow;
    private bool _generationClosed, _closed, _inFlight, _rejectedAtArrival;
    private FrameFault _fault;
    private FrameReport? _report;
    private FrameLease _activeLease;
    private PresentationFrame _committed;
    private PresentationFrame? _prepared;

    internal UiAtomicFrameQueueResearch(int capacity, long initialEpoch = 1)
    {
        if (capacity is < 1 or > MaximumCapacity)
            throw new ArgumentOutOfRangeException(nameof(capacity));
        if (initialEpoch < 1) throw new ArgumentOutOfRangeException(nameof(initialEpoch));
        _capacity = capacity;
        _epoch = initialEpoch;
        _committed = Blank(FrameKind.Offline);
    }

    internal FrameFault Fault => _fault;
    internal int PendingCount => _pending.Count;

    internal FrameOffer Offer(FrameEvent input, ulong? observedNowNs)
    {
        if (_closed) return FrameOffer.Closed;
        if (_fault != FrameFault.None) return FrameOffer.Faulted;
        if (input is null || !IsWellFormed(input))
        {
            Trip(FrameFault.InvalidInput);
            return FrameOffer.Faulted;
        }
        if (!Observe(observedNowNs)) return FrameOffer.Faulted;
        if (input.Epoch != _epoch || (input.Kind != FrameEventKind.Refresh &&
            (input.Generation < _generation ||
             (input.Generation == _generation && input.Sequence <= _sequence) ||
             (input.Generation == _generation && _generationClosed && input.Kind == FrameEventKind.Status))))
            return FrameOffer.Rejected;
        bool rejected = input.Kind == FrameEventKind.Status && input.Report is FrameReport report &&
            !StatusFresh(report, observedNowNs!.Value);
        return Enqueue(new Pending(input, rejected));
    }

    // Returns a candidate only after all currently queued inputs are reduced. The input
    // freshness check is based on arrival time, then rechecked using this later sample.
    internal bool TryBegin(ulong? observedNowNs, out FrameLease lease, out PresentationFrame frame)
    {
        lease = default;
        frame = Blank(_closed ? FrameKind.Closed : FrameKind.Faulted);
        if (_closed || _fault != FrameFault.None || _inFlight || _pending.Count == 0) return false;
        if (!Observe(observedNowNs)) return false;
        while (_pending.Count != 0) Apply(_pending.Dequeue());
        _prepared = BuildFrame(observedNowNs!.Value);
        _activeLease = new FrameLease(_leaseOwner, _revision);
        _inFlight = true;
        lease = _activeLease;
        frame = _prepared;
        return true;
    }

    internal bool IsLive(FrameLease lease) => !_closed && _fault == FrameFault.None &&
        _inFlight && lease == _activeLease && lease.Revision == _revision && _pending.Count == 0;

    internal bool Complete(FrameLease lease)
    {
        if (!_inFlight || lease != _activeLease) return false;
        bool publish = IsLive(lease) && _prepared is not null;
        if (publish) _committed = _prepared!;
        _prepared = null;
        _inFlight = false;
        return publish;
    }

    // The caller may copy only the returned immutable frame, never a raw report or
    // individual UI controls. If false, it must defer and process the pending refresh.
    internal bool TryCopy(ulong? observedNowNs, out PresentationFrame frame)
    {
        frame = Blank(_closed ? FrameKind.Closed : FrameKind.Faulted);
        if (_closed || _fault != FrameFault.None || !Observe(observedNowNs)) return false;
        if (_inFlight || _pending.Count != 0 || BuildFrame(observedNowNs!.Value) != _committed)
        {
            Enqueue(new Pending(new FrameEvent(FrameEventKind.Refresh, _epoch, 0, 0), false));
            return false;
        }
        frame = _committed;
        return true;
    }

    internal bool AdvanceEpoch(long nextEpoch)
    {
        if (_closed || _fault != FrameFault.None || nextEpoch <= _epoch) return false;
        if (!BumpRevision()) return false;
        _epoch = nextEpoch;
        _generation = _sequence = 0;
        _generationClosed = false;
        _report = null;
        _rejectedAtArrival = false;
        _pending.Clear();
        _committed = Blank(FrameKind.Offline);
        _pending.Enqueue(new Pending(new FrameEvent(FrameEventKind.Refresh, _epoch, 0, 0), false));
        return true;
    }

    internal void TokenFault() => Trip(FrameFault.Token);

    internal void Close()
    {
        _closed = true;
        _pending.Clear();
        _report = null;
        _prepared = null;
        _committed = Blank(FrameKind.Closed);
    }

    private FrameOffer Enqueue(Pending pending)
    {
        if (_pending.Count >= _capacity)
        {
            Trip(FrameFault.QueueOverflow);
            return FrameOffer.Faulted;
        }
        if (!BumpRevision()) return FrameOffer.Faulted;
        _pending.Enqueue(pending);
        return FrameOffer.Queued;
    }

    private bool Observe(ulong? now)
    {
        if (now is not ulong value || value == 0 || (_lastObservedNow != 0 && value < _lastObservedNow))
        {
            Trip(FrameFault.Clock);
            return false;
        }
        _lastObservedNow = value;
        return true;
    }

    private bool BumpRevision()
    {
        if (_revision == long.MaxValue)
        {
            Trip(FrameFault.RevisionExhausted);
            return false;
        }
        _revision++;
        return true;
    }

    private void Trip(FrameFault reason)
    {
        if (_closed || _fault != FrameFault.None) return;
        _fault = reason;
        _pending.Clear();
        _prepared = null;
        _committed = Blank(FrameKind.Faulted);
    }

    private void Apply(Pending pending)
    {
        FrameEvent input = pending.Event;
        if (input.Epoch != _epoch || input.Kind == FrameEventKind.Refresh) return;
        if (input.Generation < _generation ||
            (input.Generation == _generation && input.Sequence <= _sequence)) return;
        if (input.Generation > _generation)
        {
            _generation = input.Generation;
            _sequence = 0;
            _generationClosed = false;
            _report = null;
            _rejectedAtArrival = false;
        }
        if (_generationClosed && input.Kind == FrameEventKind.Status) return;
        _sequence = input.Sequence;
        if (input.Kind == FrameEventKind.Disconnected)
        {
            _generationClosed = true;
            _report = null;
            _rejectedAtArrival = false;
        }
        else if (input.Kind == FrameEventKind.Status)
        {
            _report = input.Report;
            _rejectedAtArrival = pending.RejectedAtArrival;
        }
    }

    private PresentationFrame BuildFrame(ulong now)
    {
        FrameReport? report = _report;
        if (report is null) return Blank(FrameKind.Offline);
        if (_rejectedAtArrival || !StatusFresh(report, now)) return Blank(FrameKind.Expired);
        bool agreed = report.NegotiatedVersion is "1.0" or "1.1" or "1.2" or "1.3" &&
            string.Equals(report.MessageVersion, report.NegotiatedVersion, StringComparison.Ordinal);
        if (!agreed)
            return Blank(FrameKind.ReportedOnly) with
            { ReportedState = report.State, ReportedError = report.ErrorCode };

        bool sourceAccepted = report.SnapshotTimestampNs is ulong source && source != 0 &&
            source <= report.StatusTimestampNs &&
            (report.NavigationTimestampNs is not ulong nav || nav == source) &&
            report.ErrorCode is not ("TELEMETRY_UNAVAILABLE" or "TELEMETRY_STALE" or "GAME_NOT_RUNNING");
        bool sourceFresh = sourceAccepted && report.SnapshotTimestampNs is ulong timestamp &&
            timestamp <= now && now - timestamp <= MaximumSnapshotAgeNs;
        bool ageValid = Nonnegative(report.AgeS);
        bool fresh = sourceFresh && ageValid && report.AgeS <= 0.25 && Nonnegative(report.SpeedMps);
        bool navFresh = sourceFresh && ageValid && report.AgeS <= 0.25 &&
            report.NavigationTimestampNs == report.SnapshotTimestampNs && Nonnegative(report.NavigationTimeS);
        string? effective = report.ErrorCode ?? (fresh ? null :
            !sourceAccepted || !ageValid || report.SpeedMps is null ? "TELEMETRY_UNAVAILABLE" : "TELEMETRY_STALE");
        bool? game = report.ErrorCode == "GAME_NOT_RUNNING" ? false : fresh ? true : (bool?)null;
        bool? connector = fresh ? true : report.ErrorCode is "TELEMETRY_UNAVAILABLE" or "TELEMETRY_STALE" ? false : (bool?)null;
        return new PresentationFrame(FrameKind.Current, _epoch, _generation, _sequence,
            report.State, report.ErrorCode, effective, game, connector,
            fresh ? report.SpeedMps : null, fresh ? report.SpeedLimitMps : null,
            fresh ? report.DistanceM : null, sourceFresh && ageValid ? report.AgeS : null,
            navFresh ? report.NavigationTimeS : null, FilterPerception(report.Perception), report.Control);
    }

    private PresentationFrame Blank(FrameKind kind) => new(kind, _epoch, _generation, _sequence,
        null, null, null, null, null, null, null, null, null, null, null, null);

    private static FramePerceptionView? FilterPerception(FramePerception? value)
    {
        if (value is null || !Nonnegative(value.FrameAgeS) || value.FrameAgeS > 0.15) return null;
        bool? manual = !value.ManualInputActive && (!value.InputMonitorHealthy || !value.GameFocused)
            ? (bool?)null : value.ManualInputActive;
        return new FramePerceptionView(value.FrameValid, value.GameFocused, value.InputMonitorHealthy,
            manual, value.FrameValid ? value.LaneConfidence : null, value.FrameValid ? value.FrontClear : null);
    }

    private static bool StatusFresh(FrameReport report, ulong now) => report.StatusTimestampNs != 0 &&
        report.StatusTimestampNs <= now && now - report.StatusTimestampNs <= MaximumStatusAgeNs;
    private static bool Nonnegative(double? value) => value is double number && double.IsFinite(number) && number >= 0;
    private static bool OptionalNonnegative(double? value) => value is null || Nonnegative(value);
    private static bool Bounded(string? value) => value is null || value.Length <= MaximumStringLength;

    private static bool IsWellFormed(FrameEvent input)
    {
        if (input.Epoch < 1) return false;
        if (input.Kind == FrameEventKind.Refresh)
            return input.Generation == 0 && input.Sequence == 0 && input.Report is null;
        if (input.Kind is not (FrameEventKind.Starting or FrameEventKind.Status or FrameEventKind.Disconnected) ||
            input.Generation < 1 || input.Sequence < 1) return false;
        if (input.Kind != FrameEventKind.Status) return input.Report is null;
        FrameReport? value = input.Report;
        if (value is null || string.IsNullOrWhiteSpace(value.MessageVersion) || value.MessageVersion.Length > 16 ||
            value.NegotiatedVersion is { Length: > 16 } || string.IsNullOrWhiteSpace(value.State) ||
            !Bounded(value.State) || !Bounded(value.ErrorCode) || !OptionalNonnegative(value.AgeS) ||
            !OptionalNonnegative(value.SpeedMps) || !OptionalNonnegative(value.SpeedLimitMps) ||
            !OptionalNonnegative(value.DistanceM) || !OptionalNonnegative(value.NavigationTimeS)) return false;
        if (value.Control is FrameControl control &&
            (!Bounded(control.Connection) || !Bounded(control.State) || !Bounded(control.Reason))) return false;
        return value.Perception is not FramePerception p ||
            (OptionalNonnegative(p.FrameAgeS) && OptionalNonnegative(p.LaneConfidence) && p.LaneConfidence is not > 1.0);
    }
}

// Direct-call research probes; not invoked automatically and not registered in a runner.
internal static class UiAtomicFrameQueueResearchProbes
{
    private const ulong Now = 1_200_000_000UL;

    internal static void Verify()
    {
        FrameReport report = new("1.3", "1.3", "ready", null, 1_100_000_000UL,
            1_000_000_000UL, 1_000_000_000UL, 0.1, 10, 20, 5000, 300,
            new FramePerception(true, 0.05, true, true, false, 0.8, true),
            new FrameControl("connected", "disengaged", "none"));

        var current = new UiAtomicFrameQueueResearch(4);
        PresentationFrame first = Publish(current, Status(1, 1, 1, report), Now);
        Check(first.Kind == FrameKind.Current && first.SpeedMps == 10 &&
            first.NavigationTimeS == 300 && first.GameAvailable == true, "fresh frame");
        Check(current.TryCopy(Now, out PresentationFrame copied) && copied == first, "copy uses committed frame");

        var reentry = new UiAtomicFrameQueueResearch(4);
        Check(reentry.Offer(Status(1, 1, 1, report), Now) == FrameOffer.Queued, "queue first");
        Check(reentry.TryBegin(Now, out FrameLease stale, out _), "begin first");
        Check(reentry.Offer(Status(1, 2, 2, report with { SpeedMps = 20 }), Now) == FrameOffer.Queued,
            "queue newer generation");
        Check(!reentry.IsLive(stale) && !reentry.TryCopy(Now, out _) && !reentry.Complete(stale),
            "reentry revokes lease and defers copy");
        Check(reentry.TryBegin(Now, out FrameLease latest, out PresentationFrame newer) &&
            newer.Generation == 2 && newer.SpeedMps == 20 && reentry.Complete(latest), "publish newer generation");
        Check(reentry.TryCopy(Now, out PresentationFrame latestCopy) && latestCopy == newer, "copy newest frame");

        var mismatch = new UiAtomicFrameQueueResearch(2);
        PresentationFrame unverified = Publish(mismatch,
            Status(1, 1, 1, report with { NegotiatedVersion = "1.2" }), Now);
        Check(unverified.Kind == FrameKind.ReportedOnly && unverified.ReportedState == "ready" &&
            unverified.SpeedMps is null && unverified.Control is null && unverified.Perception is null,
            "version mismatch withholds observations");

        foreach (string code in new[] { "TELEMETRY_UNAVAILABLE", "TELEMETRY_STALE", "GAME_NOT_RUNNING" })
        {
            var veto = new UiAtomicFrameQueueResearch(2);
            PresentationFrame unavailable = Publish(veto, Status(1, 1, 1, report with { ErrorCode = code }), Now);
            Check(unavailable.ReportedError == code && unavailable.SpeedMps is null &&
                unavailable.NavigationTimeS is null, "reported telemetry veto " + code);
        }
        var otherError = new UiAtomicFrameQueueResearch(2);
        PresentationFrame controlIssue = Publish(otherError,
            Status(1, 1, 1, report with { ErrorCode = "CONTROL_UNAVAILABLE" }), Now);
        Check(controlIssue.SpeedMps == 10 && controlIssue.NavigationTimeS == 300,
            "control unavailability alone does not veto telemetry");

        var future = new UiAtomicFrameQueueResearch(2);
        FrameReport ahead = report with { StatusTimestampNs = 1_230_000_000UL };
        Check(future.Offer(Status(1, 1, 1, ahead), Now) == FrameOffer.Queued, "queue future report");
        Check(future.TryBegin(1_240_000_000UL, out FrameLease futureLease, out PresentationFrame rejected) &&
            rejected.Kind == FrameKind.Expired && rejected.SpeedMps is null && future.Complete(futureLease),
            "future report does not revive when clock catches up");

        var boundary = new UiAtomicFrameQueueResearch(4);
        _ = Publish(boundary, Status(1, 1, 1, report), 1_250_000_000UL);
        Check(boundary.TryCopy(1_250_000_000UL, out PresentationFrame exact) && exact.SpeedMps == 10,
            "250 ms inclusive");
        Check(!boundary.TryCopy(1_250_000_001UL, out _) &&
            boundary.TryBegin(1_250_000_001UL, out FrameLease expiredLease, out PresentationFrame expired) &&
            expired.SpeedMps is null && expired.NavigationTimeS is null && boundary.Complete(expiredLease),
            "copy defers and refreshes after 250 ms");

        var overflow = new UiAtomicFrameQueueResearch(2);
        var refresh = new FrameEvent(FrameEventKind.Refresh, 1, 0, 0);
        Check(overflow.Offer(refresh, Now) == FrameOffer.Queued && overflow.Offer(refresh, Now) == FrameOffer.Queued &&
            overflow.Offer(refresh, Now) == FrameOffer.Faulted && overflow.Fault == FrameFault.QueueOverflow &&
            !overflow.TryCopy(Now, out _), "queue overflow fails closed");

        var clock = new UiAtomicFrameQueueResearch(2);
        _ = Publish(clock, Status(1, 1, 1, report), Now);
        Check(!clock.TryCopy(Now - 1, out _) && clock.Fault == FrameFault.Clock && !clock.AdvanceEpoch(2),
            "decreasing clock stays latched");

        var lifecycle = new UiAtomicFrameQueueResearch(4);
        _ = Publish(lifecycle, Status(1, 1, 1, report), Now);
        PresentationFrame disconnected = Publish(lifecycle,
            new FrameEvent(FrameEventKind.Disconnected, 1, 1, 2), Now);
        Check(disconnected.Kind == FrameKind.Offline &&
            lifecycle.Offer(Status(1, 1, 3, report), Now) == FrameOffer.Rejected,
            "disconnected generation cannot revive");
        Check(lifecycle.AdvanceEpoch(2) && lifecycle.TryBegin(Now, out FrameLease epochLease,
            out PresentationFrame epochFrame) && epochFrame.Kind == FrameKind.Offline &&
            lifecycle.Complete(epochLease) &&
            lifecycle.Offer(Status(1, 2, 4, report), Now) == FrameOffer.Rejected,
            "epoch change clears display and rejects old events");

        var staleClock = new UiAtomicFrameQueueResearch(2);
        _ = Publish(staleClock, Status(1, 1, 1, report), Now);
        Check(staleClock.Offer(Status(1, 1, 1, report), 0) == FrameOffer.Faulted &&
            staleClock.Fault == FrameFault.Clock, "clock fault is observed before stale token rejection");

        var ownerA = new UiAtomicFrameQueueResearch(2);
        var ownerB = new UiAtomicFrameQueueResearch(2);
        Check(ownerA.Offer(refresh, Now) == FrameOffer.Queued && ownerB.Offer(refresh, Now) == FrameOffer.Queued,
            "queue leases on two coordinators");
        Check(ownerA.TryBegin(Now, out FrameLease leaseA, out _), "begin first coordinator");
        Check(ownerB.TryBegin(Now, out FrameLease leaseB, out _), "begin second coordinator");
        Check(!ownerA.Complete(leaseB) && ownerA.IsLive(leaseA), "lease cannot cross coordinator instances");
        ownerA.Close();
        Check(!ownerA.IsLive(leaseA) && !ownerA.Complete(leaseA) && !ownerA.TryCopy(Now, out _),
            "close revokes in-flight lease");
        ownerB.Close();
    }

    private static FrameEvent Status(long epoch, long generation, long sequence, FrameReport report) =>
        new(FrameEventKind.Status, epoch, generation, sequence, report);

    private static PresentationFrame Publish(UiAtomicFrameQueueResearch model, FrameEvent input, ulong now)
    {
        Check(model.Offer(input, now) == FrameOffer.Queued, "offer");
        Check(model.TryBegin(now, out FrameLease lease, out PresentationFrame frame), "begin");
        Check(model.Complete(lease), "complete");
        return frame;
    }

    private static void Check(bool condition, string name)
    {
        if (!condition) throw new InvalidOperationException("Research probe failed: " + name);
    }
}
