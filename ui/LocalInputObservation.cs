// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_Source_Code
using ETS2AP.Ui.Resources;

namespace ETS2AP.Ui;

internal enum RawInputNotice { KeyDown, KeyUp, UnclassifiedHid, Removed, ReadError }

internal struct XInputPoll
{
    internal int Connected { get; private set; }
    internal int Absent { get; private set; }
    internal bool Active { get; private set; }
    internal readonly bool Succeeded => (Connected | Absent) == 0b1111;

    internal void Record(int slot, uint result, bool active)
    {
        if (result == 0)
        {
            Connected |= 1 << slot;
            Active |= active;
        }
        else if (result == 1167) // ERROR_DEVICE_NOT_CONNECTED
            Absent |= 1 << slot;
    }
}

// Written and read on the WPF dispatcher. Raw notices describe events, not axis bindings.
internal sealed class LocalInputObservation
{
    private ulong _sampleNs, _keyNs, _hidNs, _removedNs, _readErrorNs;
    private nint _window;
    private bool _keyDown, _registered;
    private int _lastKnownConnected;
    private XInputPoll _poll;

    internal void Reset()
    {
        _window = 0;
        _sampleNs = _keyNs = _hidNs = _removedNs = _readErrorNs = 0;
        _lastKnownConnected = 0;
    }

    private void SelectWindow(nint window)
    {
        if (window == _window) return;
        Reset();
        _window = window;
    }

    internal void RecordRaw(nint window, ulong now, RawInputNotice notice)
    {
        if (window == 0) return;
        SelectWindow(window);
        switch (notice)
        {
            case RawInputNotice.KeyDown:
            case RawInputNotice.KeyUp:
                _keyNs = now;
                _keyDown = notice == RawInputNotice.KeyDown;
                break;
            case RawInputNotice.UnclassifiedHid: _hidNs = now; break;
            case RawInputNotice.Removed: _removedNs = now; break;
            case RawInputNotice.ReadError: _readErrorNs = now; break;
        }
    }

    internal void RecordPoll(nint window, ulong now, bool registered, XInputPoll poll)
    {
        SelectWindow(window);
        _sampleNs = now;
        _registered = registered;
        _poll = poll;
        if ((_lastKnownConnected & poll.Absent) != 0) _removedNs = now;
        _lastKnownConnected = (_lastKnownConnected | poll.Connected) & ~poll.Absent;
    }

    private static bool Recent(ulong timestamp, ulong now, ulong limit) =>
        timestamp != 0 && timestamp <= now && now - timestamp <= limit;

    internal string Describe(nint window, ulong now)
    {
        if (window == 0 || window != _window || !Recent(_sampleNs, now, 250_000_000))
            return Strings.LocalInputsNoData;
        var parts = new List<string>();
        if (!_registered || Recent(_readErrorNs, now, 1_000_000_000)) parts.Add(Strings.LocalRawError);
        if (Recent(_keyNs, now, 1_000_000_000)) parts.Add(_keyDown ? Strings.LocalKeyDown : Strings.LocalKeyUp);
        if (Recent(_hidNs, now, 1_000_000_000)) parts.Add(Strings.LocalHidReport);
        if (Recent(_removedNs, now, 1_000_000_000)) parts.Add(Strings.LocalDeviceRemoved);
        if (parts.Count == 0) parts.Add(Strings.LocalRawNoReport);
        if (_poll.Connected != 0) parts.Add(_poll.Active ? Strings.LocalPadActive : Strings.LocalPadIdle);
        else if (_poll.Succeeded) parts.Add(Strings.LocalPadAbsent);
        if (!_poll.Succeeded) parts.Add(Strings.LocalPadError);
        return string.Format(System.Globalization.CultureInfo.CurrentCulture,
            Strings.LocalInputsFormat, string.Join(" · ", parts));
    }
}
