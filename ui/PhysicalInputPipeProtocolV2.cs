// Edited by: OpenAI-Codex_service_app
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

    // The caller supplies the QPC nanoseconds observed with the input state.
    // The Dispatcher must capture this timestamp when it observes that state.
    // This encoder cannot verify the timestamp's source or freshness.
    internal static byte[] CreateFrame(ulong sequence, bool rawInputAvailable,
        bool manualInputActive, ulong sourceObservedTimestampNs)
    {
        if (sequence == 0) throw new ArgumentOutOfRangeException(nameof(sequence));
        if (sourceObservedTimestampNs == 0)
            throw new ArgumentOutOfRangeException(nameof(sourceObservedTimestampNs));
        if (!rawInputAvailable) manualInputActive = true;

        byte[] frame = new byte[FrameSize];
        "E2PI"u8.CopyTo(frame);
        BinaryPrimitives.WriteUInt16LittleEndian(frame.AsSpan(4), Version);
        ushort flags = (ushort)((rawInputAvailable ? RawInputAvailableFlag : 0) |
            (manualInputActive ? ManualInputActiveFlag : 0));
        BinaryPrimitives.WriteUInt16LittleEndian(frame.AsSpan(6), flags);
        BinaryPrimitives.WriteUInt32LittleEndian(frame.AsSpan(8), FrameSize);
        BinaryPrimitives.WriteUInt64LittleEndian(frame.AsSpan(12), sequence);
        BinaryPrimitives.WriteUInt64LittleEndian(frame.AsSpan(20), sourceObservedTimestampNs);
        BinaryPrimitives.WriteUInt32LittleEndian(frame.AsSpan(28), 0);
        return frame;
    }
}
