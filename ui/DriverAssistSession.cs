// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_driver_authorization
namespace ETS2AP.Ui;

internal enum DriverAssistStage
{
    Idle, WaitingForGame, WaitingForReady, WaitingForConfirmation, Engaged
}

// A pending choice and its physical-input connection never survive a reconnect.
internal sealed class DriverAssistSession
{
    private const ulong RequestWindowNs = 5_000_000_000UL;
    private const ulong MaximumObservationAgeNs = 150_000_000UL;
    private readonly object _sync = new();
    private long _connection;
    private long _uiEpoch, _uiGeneration;
    private ulong _connectedAt, _lastClock, _observedAt, _deadline, _armedAt, _grantSentAt;
    private bool _connected, _baselineSent, _healthy, _focused, _frameValid, _manual;
    private bool _clockFaulted, _desktopWaitingSample;
    private DriverAssistStage _stage;

    internal long Connect(ulong nowNs)
    {
        lock (_sync)
        {
            Reset();
            _connected = false;
            _baselineSent = false;
            _observedAt = 0;
            if (_clockFaulted || nowNs == 0 || _connection == long.MaxValue) return 0;
            _connection++;
            _connectedAt = nowNs;
            _connected = true;
            return _connection;
        }
    }

    internal void BaselineSent(long connection)
    {
        lock (_sync)
            if (_connected && connection == _connection) _baselineSent = true;
    }

    internal void Disconnect(long connection)
    {
        lock (_sync)
        {
            if (!_connected || connection != _connection) return;
            Reset();
            _connected = false;
            _baselineSent = false;
            _observedAt = 0;
        }
    }

    internal (long Connection, bool Authorized) ObserveInput(ulong observedNs,
        bool focused, bool frameValid, bool healthy, bool manual, bool pollSkippedForFocus = false)
    {
        lock (_sync)
        {
            if (!ObserveClock(observedNs) || !_connected || observedNs <= _connectedAt)
                return (_connection, false);
            _observedAt = observedNs;
            _focused = focused;
            _frameValid = frameValid;
            _healthy = healthy;
            _manual = manual;
            _desktopWaitingSample = pollSkippedForFocus && !focused && !frameValid && !healthy && !manual;
            if (Expired(observedNs)) Reset();
            if (_stage == DriverAssistStage.WaitingForGame)
            {
                if (manual || (!healthy && !_desktopWaitingSample) || (focused && !frameValid)) Reset();
                else if (focused && observedNs > _armedAt) _stage = DriverAssistStage.WaitingForReady;
            }
            else if (_stage != DriverAssistStage.Idle &&
                (!focused || !frameValid || !healthy || manual)) Reset();
            return (_connection, _baselineSent && _stage is (DriverAssistStage.WaitingForReady or
                DriverAssistStage.WaitingForConfirmation or DriverAssistStage.Engaged));
        }
    }

    internal bool CanArm(ulong nowNs)
    {
        lock (_sync)
            return ObserveClock(nowNs) && _connected && _baselineSent &&
                _stage == DriverAssistStage.Idle && CanStartWaiting(nowNs);
    }

    internal bool IsAuthorized(long connection, ulong observedNs, ulong nowNs)
    {
        lock (_sync)
            return _connected && _baselineSent && connection == _connection &&
                observedNs == _observedAt && ObservationFresh(nowNs) && !Expired(nowNs) &&
                _focused && _frameValid && _healthy && !_manual &&
                _stage is (DriverAssistStage.WaitingForReady or
                    DriverAssistStage.WaitingForConfirmation or DriverAssistStage.Engaged);
    }

    // This confirms a write completed, not that the native peer accepted it.
    internal void GrantSent(long connection, ulong observedNs)
    {
        lock (_sync)
            if (_connected && _baselineSent && connection == _connection &&
                observedNs > _armedAt && observedNs <= _observedAt &&
                _focused && _frameValid && _healthy && !_manual &&
                _stage is (DriverAssistStage.WaitingForReady or
                    DriverAssistStage.WaitingForConfirmation or DriverAssistStage.Engaged))
                _grantSentAt = observedNs;
    }

    internal bool TryArm(ulong nowNs, long uiEpoch, long uiGeneration)
    {
        lock (_sync)
        {
            if (!ObserveClock(nowNs) || !_connected || !_baselineSent ||
                _stage != DriverAssistStage.Idle || !CanStartWaiting(nowNs) ||
                uiEpoch <= 0 || uiGeneration <= 0 || nowNs > ulong.MaxValue - RequestWindowNs)
                return false;
            _uiEpoch = uiEpoch;
            _uiGeneration = uiGeneration;
            _armedAt = nowNs;
            _deadline = nowNs + RequestWindowNs;
            _stage = DriverAssistStage.WaitingForGame;
            return true;
        }
    }

    internal DriverAssistStage Stage(ulong nowNs, long uiEpoch, long uiGeneration)
    {
        lock (_sync)
        {
            if (!ObserveClock(nowNs) || Expired(nowNs) ||
                (_stage != DriverAssistStage.Idle &&
                    (uiEpoch != _uiEpoch || uiGeneration != _uiGeneration || !ObservationFresh(nowNs))))
                Reset();
            return _stage;
        }
    }

    internal bool TryTakeEngage(ulong nowNs, long uiEpoch, long uiGeneration, out ulong deadline)
    {
        lock (_sync)
        {
            deadline = 0;
            if (!ObserveClock(nowNs) || Expired(nowNs) || !_connected || !_baselineSent ||
                _stage != DriverAssistStage.WaitingForReady || uiEpoch != _uiEpoch ||
                uiGeneration != _uiGeneration || !ObservationFresh(nowNs) ||
                !_focused || !_frameValid || !_healthy || _manual)
            {
                Reset();
                return false;
            }
            if (_grantSentAt == 0 || _grantSentAt > nowNs ||
                nowNs - _grantSentAt > MaximumObservationAgeNs) return false;
            deadline = _deadline;
            _stage = DriverAssistStage.WaitingForConfirmation;
            return true;
        }
    }

    internal bool Confirm(ulong nowNs, long uiEpoch, long uiGeneration)
    {
        lock (_sync)
        {
            if (!ObserveClock(nowNs) || Expired(nowNs) || !_connected || !_baselineSent ||
                _stage != DriverAssistStage.WaitingForConfirmation || uiEpoch != _uiEpoch ||
                uiGeneration != _uiGeneration || !ObservationFresh(nowNs) ||
                !_focused || !_frameValid || !_healthy || _manual)
            {
                Reset();
                return false;
            }
            _stage = DriverAssistStage.Engaged;
            return true;
        }
    }

    internal void Cancel()
    {
        lock (_sync) Reset();
    }

    internal void ClockFault()
    {
        lock (_sync) { _clockFaulted = true; Reset(); }
    }

    private bool ObserveClock(ulong nowNs)
    {
        if (_clockFaulted || nowNs == 0 || (_lastClock != 0 && nowNs < _lastClock))
        {
            _clockFaulted = true;
            Reset();
            return false;
        }
        _lastClock = nowNs;
        return true;
    }

    private bool CanStartWaiting(ulong nowNs) => ObservationFresh(nowNs) && !_manual &&
        (_desktopWaitingSample || (_healthy && (!_focused || _frameValid)));

    private bool ObservationFresh(ulong nowNs) => _observedAt != 0 &&
        _observedAt <= nowNs && nowNs - _observedAt <= MaximumObservationAgeNs;

    private bool Expired(ulong nowNs) => _stage is not (DriverAssistStage.Idle or DriverAssistStage.Engaged) &&
        (_deadline == 0 || nowNs > _deadline);

    private void Reset()
    {
        _stage = DriverAssistStage.Idle;
        _uiEpoch = _uiGeneration = 0;
        _deadline = 0;
        _armedAt = 0;
        _grantSentAt = 0;
    }
}
