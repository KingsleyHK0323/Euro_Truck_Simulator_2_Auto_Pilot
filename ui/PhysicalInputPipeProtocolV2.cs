// Edited by: OpenAI-Codex_service_app
// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System;
using System.Buffers.Binary;

namespace ETS2AP.Ui;

internal static class PhysicalInputPipeProtocolV2
{
    internal const string PipeName = "ETS2AP_PhysicalInput_v2";
    internal const int FrameSize = 32;
    private const ushort Version = 2;
    private const ushort RawInputAvailableFlag = 0x0001;
    private const ushort ManualInputActiveFlag = 0x0002;
    private const ushort UiAuthorizedFlag = 0x0004;

    // The caller supplies the QPC nanoseconds observed with the input state.
    // The Dispatcher must capture this timestamp when it observes that state.
    // This encoder cannot verify the timestamp's source or freshness.
    internal static byte[] CreateFrame(ulong sequence, bool rawInputAvailable,
        bool manualInputActive, ulong sourceObservedTimestampNs, bool uiAuthorized = false)
    {
        if (sequence == 0) throw new ArgumentOutOfRangeException(nameof(sequence));
        if (sourceObservedTimestampNs == 0)
            throw new ArgumentOutOfRangeException(nameof(sourceObservedTimestampNs));
        if (uiAuthorized && (sequence == 1 || !rawInputAvailable || manualInputActive))
            throw new ArgumentException("Authorization requires a prior baseline and available, idle input.", nameof(uiAuthorized));
        if (!rawInputAvailable) manualInputActive = true;

        byte[] frame = new byte[FrameSize];
        "E2PI"u8.CopyTo(frame);
        BinaryPrimitives.WriteUInt16LittleEndian(frame.AsSpan(4), Version);
        ushort flags = (ushort)((rawInputAvailable ? RawInputAvailableFlag : 0) |
            (manualInputActive ? ManualInputActiveFlag : 0) |
            (uiAuthorized ? UiAuthorizedFlag : 0));
        BinaryPrimitives.WriteUInt16LittleEndian(frame.AsSpan(6), flags);
        BinaryPrimitives.WriteUInt32LittleEndian(frame.AsSpan(8), FrameSize);
        BinaryPrimitives.WriteUInt64LittleEndian(frame.AsSpan(12), sequence);
        BinaryPrimitives.WriteUInt64LittleEndian(frame.AsSpan(20), sourceObservedTimestampNs);
        BinaryPrimitives.WriteUInt32LittleEndian(frame.AsSpan(28), 0);
        return frame;
    }
}
