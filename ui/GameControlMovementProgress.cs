// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_setup_response
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex
namespace ETS2AP.Ui;

internal readonly record struct GameControlMovementSession(long Epoch, long Generation, uint GamePid, long GameStartTicks);

// Only game-reported values are counted; this is not physical-device validation.
internal sealed class GameControlMovementProgress
{
    private const double Neutral = 0.10, SteeringMoved = 0.25, PedalPressed = 0.30;
    private GameControlMovementSession? _activeSession, _sequenceSession;
    private GameControlInputs? _lastSample;
    private GameControlResponse? _lastResponse;
    private UiStatus? _lastStatus;
    private ulong _lastNowNs, _lastSourceNs, _lastMessageNs, _responseValidThroughNs;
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
    internal GameControlInputs? AppliedAxes => _lastStatus?.ControlResponse?.Axes;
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
        if (status.Control is not { Connection: "connected" } ||
            status.ErrorCode is "TELEMETRY_UNAVAILABLE" or "TELEMETRY_STALE" or "GAME_NOT_RUNNING" ||
            !UiStatusFreshness.HasFreshFocusedFrame(status, nowNs) ||
            !UiStatusFreshness.TryGetControlResponseExpiry(status, nowNs, out ulong expiresNs) ||
            status.TelemetrySnapshotTimestampNs is not ulong source || status.ControlResponse is not { } response ||
            inputs is not { IsComplete: true } || inputs != status.ControlInputs)
        {
            Invalidate();
            return;
        }
        if (source < _lastSourceNs || status.TimestampNs < _lastMessageNs || (_lastResponse is { } previousResponse &&
            (response.ObservedNs < previousResponse.ObservedNs ||
             (source == _lastSourceNs && response.ObservedNs != previousResponse.ObservedNs))) ||
            (repeatedEvent && (status.TimestampNs != _lastMessageNs || source != _lastSourceNs ||
                               inputs != _lastSample || response != _lastResponse)))
        {
            Invalidate();
            return;
        }
        if (_activeSession != session || nowNs > _responseValidThroughNs ||
            _lastStatus is { } previous && !UiStatusFreshness.HasFreshFocusedFrame(previous, nowNs))
            Invalidate();
        _lastSourceNs = source;
        _lastMessageNs = status.TimestampNs;
        if (_lastResponse?.ObservedNs == response.ObservedNs)
        {
            if (inputs != _lastSample || response != _lastResponse) Invalidate();
            else if (_activeSession == session)
            {
                _lastStatus = status;
                _responseValidThroughNs = Math.Min(_responseValidThroughNs, expiresNs);
            }
            return;
        }
        _activeSession = session;
        _lastStatus = status;
        _lastResponse = response;
        _responseValidThroughNs = expiresNs;
        _lastSample = inputs;

        var applied = response.Axes;
        bool steeringNeutral = inputs.Steering is >= -Neutral and <= Neutral && applied.Steering is >= -Neutral and <= Neutral;
        bool throttleNeutral = inputs.Throttle <= Neutral && applied.Throttle <= Neutral;
        bool brakeNeutral = inputs.Brake <= Neutral && applied.Brake <= Neutral;
        if (!NeutralCaptured)
        {
            NeutralCaptured = steeringNeutral && throttleNeutral && brakeNeutral;
            return;
        }

        if (_steeringStage == 0 && inputs.Steering >= SteeringMoved && applied.Steering >= SteeringMoved) _steeringStage = 1;
        else if (_steeringStage == 1 && steeringNeutral) _steeringStage = 2;
        else if (_steeringStage == 2 && inputs.Steering <= -SteeringMoved && applied.Steering <= -SteeringMoved) _steeringStage = 3;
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
            if (_throttleStage == 0 && inputs.Throttle >= PedalPressed && applied.Throttle >= PedalPressed) _throttleStage = 1;
        }
        else
        {
            if (_throttleStage == 1) _throttleStage = -1;
            if (_brakeStage == 0 && inputs.Brake >= PedalPressed && applied.Brake >= PedalPressed) _brakeStage = 1;
        }
    }

    private void ClearProgress()
    {
        NeutralCaptured = false;
        _steeringStage = _throttleStage = _brakeStage = 0;
    }
}
