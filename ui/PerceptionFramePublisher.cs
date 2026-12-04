// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_traffic_display
using System.Buffers.Binary;
using System.IO;
using System.IO.MemoryMappedFiles;

namespace ETS2AP.Ui;

[Flags]
internal enum PerceptionFrameFlags : uint
{
    None = 0,
    GameFocused = 1 << 0,
    InputMonitorHealthy = 1 << 1,
    ManualInputActive = 1 << 2,
    FrameValid = 1 << 3
}

// Both v1 mappings retain the same legacy pixel prefix and optional detail trailer.
internal static class SignalDetailFrame
{
    internal const int Offset = PerceptionFramePublisher.PacketSize;
    internal const int HeaderSize = 32;
    internal const int Width = 768;
    internal const int Height = 320;
    internal const int PixelBytes = Width * Height * 3;
    internal const int MappingSize = Offset + HeaderSize + PixelBytes;

    internal static MemoryMappedViewAccessor OpenView(MemoryMappedFile file, MemoryMappedFileAccess access)
    {
        try { return file.CreateViewAccessor(0, MappingSize, access); }
        catch (Exception error) when (error is IOException or ArgumentException or UnauthorizedAccessException)
        {
            return file.CreateViewAccessor(0, Offset, access);
        }
    }

    internal static bool Matches(ReadOnlySpan<byte> header, ulong sequence, ulong timestamp) =>
        header[..4].SequenceEqual("E2SD"u8) &&
        BinaryPrimitives.ReadUInt16LittleEndian(header[4..]) == 1 &&
        BinaryPrimitives.ReadUInt16LittleEndian(header[6..]) == 0 &&
        BinaryPrimitives.ReadUInt64LittleEndian(header[8..]) == sequence &&
        BinaryPrimitives.ReadUInt64LittleEndian(header[16..]) == timestamp &&
        BinaryPrimitives.ReadUInt16LittleEndian(header[24..]) == Width &&
        BinaryPrimitives.ReadUInt16LittleEndian(header[26..]) == Height &&
        BinaryPrimitives.ReadUInt32LittleEndian(header[28..]) == PixelBytes;

    internal static void WriteHeader(Span<byte> header, ulong sequence, ulong timestamp)
    {
        "E2SD"u8.CopyTo(header);
        BinaryPrimitives.WriteUInt16LittleEndian(header[4..], 1);
        BinaryPrimitives.WriteUInt16LittleEndian(header[6..], 0);
        BinaryPrimitives.WriteUInt64LittleEndian(header[8..], sequence);
        BinaryPrimitives.WriteUInt64LittleEndian(header[16..], timestamp);
        BinaryPrimitives.WriteUInt16LittleEndian(header[24..], Width);
        BinaryPrimitives.WriteUInt16LittleEndian(header[26..], Height);
        BinaryPrimitives.WriteUInt32LittleEndian(header[28..], PixelBytes);
    }
}

internal sealed class PerceptionFramePublisher : IDisposable
{
    internal const string MappingName = "Local\\ETS2AP_Perception_v1";
    internal const int Width = 160;
    internal const int Height = 90;
    internal const int HeaderSize = 64;
    internal const int PixelBytes = Width * Height * 3;
    internal const int PacketSize = HeaderSize + PixelBytes;
    private const string MutexName = "Local\\ETS2AP_Perception_v1.lock";
    private const uint PixelFormatRgb24 = 1;
    private readonly MemoryMappedFile _mapping;
    private readonly MemoryMappedViewAccessor _view;
    private readonly Mutex _writerMutex;
    private readonly byte[] _detailHeader = new byte[SignalDetailFrame.HeaderSize];
    private bool _disposed;

    internal PerceptionFramePublisher() : this(MappingName, MutexName) { }

    internal PerceptionFramePublisher(string mappingName, string mutexName)
    {
        _mapping = MemoryMappedFile.CreateOrOpen(mappingName, SignalDetailFrame.MappingSize,
            MemoryMappedFileAccess.ReadWrite);
        _view = SignalDetailFrame.OpenView(_mapping, MemoryMappedFileAccess.ReadWrite);
        _writerMutex = new Mutex(false, mutexName);
    }

    internal void Publish(ReadOnlySpan<byte> rgb, ulong timestampNs, PerceptionFrameFlags flags) =>
        Publish(rgb, timestampNs, flags, null);

    internal void Publish(ReadOnlySpan<byte> rgb, ulong timestampNs, PerceptionFrameFlags flags, byte[]? detail)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        if (rgb.Length != PixelBytes || timestampNs == 0 ||
            ((uint)flags & ~0xFU) != 0)
            throw new ArgumentException("Invalid perception frame.");

        bool ownsMutex = false;
        try
        {
            try { ownsMutex = _writerMutex.WaitOne(10); }
            catch (AbandonedMutexException) { ownsMutex = true; }
            if (!ownsMutex) return;

            ulong current = _view.ReadUInt64(16);
            ulong evenSequence = checked((current & ~1UL) + 2UL);
            ulong oddSequence = evenSequence - 1UL;
            byte[] packet = CreatePacket(rgb, timestampNs, flags, evenSequence);
            _view.Write(16, oddSequence);
            Thread.MemoryBarrier();
            _view.WriteArray(0, packet, 0, 16);
            _view.WriteArray(24, packet, 24, PacketSize - 24);
            if (_view.Capacity >= SignalDetailFrame.MappingSize)
            {
                const PerceptionFrameFlags validImage = PerceptionFrameFlags.GameFocused | PerceptionFrameFlags.FrameValid;
                if (detail?.Length == SignalDetailFrame.PixelBytes && (flags & validImage) == validImage)
                {
                    SignalDetailFrame.WriteHeader(_detailHeader, evenSequence, timestampNs);
                    _view.WriteArray(SignalDetailFrame.Offset + SignalDetailFrame.HeaderSize, detail, 0, detail.Length);
                }
                else
                {
                    Array.Clear(_detailHeader);
                }
                _view.WriteArray(SignalDetailFrame.Offset, _detailHeader, 0, _detailHeader.Length);
            }
            Thread.MemoryBarrier();
            _view.Write(16, evenSequence);
        }
        finally
        {
            if (ownsMutex) _writerMutex.ReleaseMutex();
        }
    }

    internal static byte[] CreatePacket(ReadOnlySpan<byte> rgb, ulong timestampNs,
        PerceptionFrameFlags flags, ulong sequence)
    {
        if (rgb.Length != PixelBytes || timestampNs == 0 || sequence == 0 ||
            (sequence & 1UL) != 0 || ((uint)flags & ~0xFU) != 0)
            throw new ArgumentException("Invalid perception frame.");

        byte[] packet = new byte[PacketSize];
        "E2PF"u8.CopyTo(packet);
        BinaryPrimitives.WriteUInt16LittleEndian(packet.AsSpan(4), 1);
        BinaryPrimitives.WriteUInt16LittleEndian(packet.AsSpan(6), 0);
        BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(8), HeaderSize);
        BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(12), (uint)flags);
        BinaryPrimitives.WriteUInt64LittleEndian(packet.AsSpan(16), sequence);
        BinaryPrimitives.WriteUInt64LittleEndian(packet.AsSpan(24), timestampNs);
        BinaryPrimitives.WriteUInt16LittleEndian(packet.AsSpan(32), Width);
        BinaryPrimitives.WriteUInt16LittleEndian(packet.AsSpan(34), Height);
        BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(36), PixelFormatRgb24);
        BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(40), PixelBytes);
        rgb.CopyTo(packet.AsSpan(HeaderSize));
        return packet;
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _writerMutex.Dispose();
        _view.Dispose();
        _mapping.Dispose();
    }
}
