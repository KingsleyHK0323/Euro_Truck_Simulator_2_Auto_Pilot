// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_Source_Code
using ETS2AP.Ui;
using ETS2AP.Ui.Resources;

internal static class LocalInputObservationChecks
{
    internal static void Run()
    {
        const ulong time = 2_000_000_000;
        var display = new LocalInputObservation();
        if (display.Describe(1, time) != Strings.LocalInputsNoData)
            throw new InvalidOperationException("An unsampled window must show no data.");

        XInputPoll absent = default;
        for (int slot = 0; slot < 4; slot++) absent.Record(slot, 1167, true);
        if (!absent.Succeeded || absent.Active || absent.Connected != 0)
            throw new InvalidOperationException("A disconnected slot cannot supply activity.");
        display.RecordPoll(1, time, true, absent);
        Expect(display.Describe(1, time), Strings.LocalRawNoReport, Strings.LocalPadAbsent);

        XInputPoll mixed = default;
        mixed.Record(0, 0, true);
        mixed.Record(1, 5, true);
        mixed.Record(2, 1167, false);
        mixed.Record(3, 1167, false);
        if (mixed.Succeeded || !mixed.Active || mixed.Connected != 1 || mixed.Absent != 12)
            throw new InvalidOperationException("A successful active slot cannot mask a failed slot.");
        display.RecordRaw(1, time, RawInputNotice.KeyDown);
        display.RecordRaw(1, time, RawInputNotice.UnclassifiedHid);
        display.RecordPoll(1, time, true, mixed);
        Expect(display.Describe(1, time), Strings.LocalKeyDown, Strings.LocalHidReport,
            Strings.LocalPadActive, Strings.LocalPadError);
        display.RecordRaw(1, time, RawInputNotice.KeyUp);
        display.RecordPoll(1, time, true, absent);
        Expect(display.Describe(1, time + 250_000_000), Strings.LocalKeyUp, Strings.LocalDeviceRemoved);
        if (display.Describe(1, time + 250_000_001) != Strings.LocalInputsNoData ||
            display.Describe(1, time - 1) != Strings.LocalInputsNoData ||
            display.Describe(2, time) != Strings.LocalInputsNoData)
            throw new InvalidOperationException("Expired, future or other-window observations must be hidden.");

        XInputPoll idle = default;
        idle.Record(0, 0, false);
        for (int slot = 1; slot < 4; slot++) idle.Record(slot, 1167, false);
        display.RecordPoll(1, time + 1_000_000_001, true, idle);
        Expect(display.Describe(1, time + 1_000_000_001), Strings.LocalRawNoReport, Strings.LocalPadIdle);
        display.RecordPoll(2, time, false, default);
        string failure = display.Describe(2, time);
        Expect(failure, Strings.LocalRawError, Strings.LocalPadError);
        if (failure.Contains(Strings.LocalPadAbsent) || failure.Contains(Strings.LocalKeyUp))
            throw new InvalidOperationException("Missing probes cannot establish absence or inherit old key events.");
        display.RecordPoll(2, time, true, idle);
        display.RecordRaw(2, time, RawInputNotice.ReadError);
        display.RecordRaw(2, time, RawInputNotice.Removed);
        Expect(display.Describe(2, time), Strings.LocalRawError, Strings.LocalDeviceRemoved);
        display.Reset();
        if (display.Describe(2, time) != Strings.LocalInputsNoData)
            throw new InvalidOperationException("Focus loss must invalidate the last observation.");
    }

    private static void Expect(string actual, params string[] messages)
    {
        foreach (string message in messages)
            if (!actual.Contains(message, StringComparison.Ordinal))
                throw new InvalidOperationException($"Missing input observation '{message}' in '{actual}'.");
    }
}
