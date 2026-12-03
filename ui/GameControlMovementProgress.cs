// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex
namespace ETS2AP.Ui;

internal readonly record struct GameControlMovementSession(long Epoch, long Generation, uint GamePid, long GameStartTicks);

// Only game-reported values are counted; this is not physical-device validation.
internal sealed class GameControlMovementProgress
{
    private const ulong MaximumGapNs = 250_000_000UL;
    private const double Neutral = 0.10, SteeringMoved = 0.25, PedalPressed = 0.30;
    private GameControlMovementSession? _activeSession, _sequenceSession;
    private GameControlInputs? _lastSample;
    private UiStatus? _lastStatus;
    private ulong _lastNowNs, _lastSourceNs;
    private long _lastSequence;
    private int _steeringStage, _throttleStage, _brakeStage;
    private bool _clockFaulted;

    internal bool NeutralCaptured { get; private set; }
    internal bool SteeringLeft => _steeringStage >= 1;
    internal bool SteeringLeftReturned => _steeringStage >= 2;
    internal bool SteeringRight => _steeringStage >= 3;
    internal bool SteeringRightReturned => _steeringStage >= 4;
    internal bool ThrottlePressed => _throttleStage >= 1;
    internal bool ThrottleReleased => _throttleStage == 2;
    internal bool BrakePressed => _brakeStage >= 1;
    internal bool BrakeReleased => _brakeStage == 2;
    internal bool Complete => SteeringRightReturned && ThrottleReleased && BrakeReleased;
    internal GameControlSetupDismissal Dismissal => Complete ? GameControlSetupDismissal.Done : GameControlSetupDismissal.Skip;

    internal void Invalidate()
    {
        _activeSession = null;
        _lastStatus = null;
        ClearProgress();
    }

    internal void Observe(GameControlMovementSession session, UiStatus? status,
        GameControlInputs? inputs, ulong nowNs)
    {
        if (_clockFaulted || nowNs == 0 || (_lastNowNs != 0 && nowNs < _lastNowNs))
        {
            _clockFaulted = true;
            Invalidate();
            return;
        }
        _lastNowNs = nowNs;
        if (session.Epoch <= 0 || session.Generation <= 0 || session.GamePid == 0 || session.GameStartTicks <= 0 ||
            status?.EventIdentity is not UiStatusEventIdentity identity || identity.Epoch != session.Epoch ||
            identity.Generation != session.Generation || identity.Sequence <= 0)
        {
            Invalidate();
            return;
        }
        if (_sequenceSession != session)
        {
            _sequenceSession = session;
            _lastSequence = 0;
        }
        if (identity.Sequence < _lastSequence)
        {
            Invalidate();
            return;
        }
        bool repeatedEvent = identity.Sequence == _lastSequence;
        _lastSequence = identity.Sequence;
        if (status.Control is not { Connection: "connected" } || !UiStatusFreshness.HasFreshFocusedFrame(status, nowNs) ||
            status.TelemetrySnapshotTimestampNs is not ulong source || source == 0 ||
            source > nowNs || nowNs - source > MaximumGapNs ||
            inputs is not { Steering: double steering, Throttle: double throttle, Brake: double brake } ||
            !double.IsFinite(steering) || steering < -1 || steering > 1 ||
            !double.IsFinite(throttle) || throttle < 0 || throttle > 1 ||
            !double.IsFinite(brake) || brake < 0 || brake > 1 || inputs != status.ControlInputs)
        {
            Invalidate();
            return;
        }
        if (_activeSession != session)
        {
            ClearProgress();
            _activeSession = session;
        }
        if (source < _lastSourceNs)
        {
            Invalidate();
            return;
        }
        if (_lastStatus is { } previous && (!UiStatusFreshness.HasFreshTelemetrySample(previous, nowNs) ||
            !UiStatusFreshness.HasFreshFocusedFrame(previous, nowNs)))
            ClearProgress();
        _lastStatus = status;
        if (repeatedEvent)
        {
            if (source != _lastSourceNs || inputs != _lastSample) Invalidate();
            return;
        }
        if (source == _lastSourceNs)
        {
            if (inputs != _lastSample) Invalidate();
            return;
        }
        bool gap = _lastSourceNs != 0 && source - _lastSourceNs > MaximumGapNs;
        _lastSourceNs = source;
        _lastSample = inputs;
        if (gap) ClearProgress();

        bool steeringNeutral = Math.Abs(steering) <= Neutral;
        bool throttleNeutral = throttle <= Neutral;
        bool brakeNeutral = brake <= Neutral;
        if (!NeutralCaptured)
        {
            NeutralCaptured = steeringNeutral && throttleNeutral && brakeNeutral;
            return;
        }

        if (_steeringStage == 0 && steering >= SteeringMoved) _steeringStage = 1;
        else if (_steeringStage == 1 && steeringNeutral) _steeringStage = 2;
        else if (_steeringStage == 2 && steering <= -SteeringMoved) _steeringStage = 3;
        else if (_steeringStage == 3 && steeringNeutral) _steeringStage = 4;

        if (!throttleNeutral && !brakeNeutral)
        {
            if (_throttleStage != 2) _throttleStage = -1;
            if (_brakeStage != 2) _brakeStage = -1;
        }
        else if (throttleNeutral && brakeNeutral)
        {
            if (_throttleStage == 1) _throttleStage = 2;
            else if (_throttleStage == -1) _throttleStage = 0;
            if (_brakeStage == 1) _brakeStage = 2;
            else if (_brakeStage == -1) _brakeStage = 0;
        }
        else if (!throttleNeutral)
        {
            if (_brakeStage == 1) _brakeStage = -1;
            if (_throttleStage == 0 && throttle >= PedalPressed) _throttleStage = 1;
        }
        else
        {
            if (_throttleStage == 1) _throttleStage = -1;
            if (_brakeStage == 0 && brake >= PedalPressed) _brakeStage = 1;
        }
    }

    private void ClearProgress()
    {
        NeutralCaptured = false;
        _steeringStage = _throttleStage = _brakeStage = 0;
    }
}
