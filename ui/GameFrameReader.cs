// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex_traffic_display
// Edited by: OpenAI-Codex
using System.Buffers.Binary;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Threading;

namespace ETS2AP.Ui;

internal sealed class GameFrameReader : IDisposable
{
    internal const string MappingName = "Local\\ETS2AP_GameFrame_v1";
    private const int Width = 160;
    private const int Height = 90;
    private const int HeaderSize = 64;
    private const int PixelBytes = Width * Height * 3;
    private const int PacketSize = HeaderSize + PixelBytes;
    private const ulong MaximumAgeNs = 150_000_000;
    private const ulong RetryIntervalNs = 1_000_000_000;
    private const uint FrameValid = 1;
    private readonly byte[] _snapshot = new byte[PacketSize];
    private readonly byte[] _detailHeader = new byte[SignalDetailFrame.HeaderSize];
    private MemoryMappedFile? _mapping;
    private MemoryMappedViewAccessor? _view;
    private ulong _retryAfterNs;
    private ulong _lastSequence;
    private ulong _lastTimestampNs;
    // A new mapping can restart the sequence, but not the source clock for this reader.
    private ulong _sourceTimestampHighWaterNs;

    internal ulong? LastSourceTimestampNs { get; private set; }

    internal bool TryRead(byte[] rgb, ulong nowNs, int gameProcessId) =>
        TryRead(rgb, nowNs, gameProcessId, null, out _);

    internal bool TryRead(byte[] rgb, ulong nowNs, int gameProcessId, byte[]? detail, out bool detailValid)
    {
        LastSourceTimestampNs = null;
        detailValid = false;
        if (rgb.Length != PixelBytes || nowNs == 0 || gameProcessId <= 0) return false;
        if (_view is null && !TryOpen(nowNs)) return false;

        try
        {
            MemoryMappedViewAccessor view = _view!;
            ulong firstSequence = view.ReadUInt64(16);
            if (firstSequence == 0 || (firstSequence & 1) != 0) return false;
            Thread.MemoryBarrier();
            if (view.ReadArray(0, _snapshot, 0, _snapshot.Length) != _snapshot.Length)
                return false;
            ReadOnlySpan<byte> packet = _snapshot;
            if (BinaryPrimitives.ReadUInt64LittleEndian(packet.Slice(16, 8)) != firstSequence ||
                !packet.Slice(0, 4).SequenceEqual("E2GF"u8) ||
                BinaryPrimitives.ReadUInt16LittleEndian(packet.Slice(4, 2)) != 1 ||
                BinaryPrimitives.ReadUInt16LittleEndian(packet.Slice(6, 2)) != 1 ||
                BinaryPrimitives.ReadUInt32LittleEndian(packet.Slice(8, 4)) != HeaderSize ||
                BinaryPrimitives.ReadUInt32LittleEndian(packet.Slice(12, 4)) != FrameValid ||
                BinaryPrimitives.ReadUInt16LittleEndian(packet.Slice(32, 2)) != Width ||
                BinaryPrimitives.ReadUInt16LittleEndian(packet.Slice(34, 2)) != Height ||
                BinaryPrimitives.ReadUInt32LittleEndian(packet.Slice(36, 4)) != 1 ||
                BinaryPrimitives.ReadUInt32LittleEndian(packet.Slice(40, 4)) != PixelBytes ||
                BinaryPrimitives.ReadUInt32LittleEndian(packet.Slice(44, 4)) != (uint)gameProcessId ||
                packet.Slice(48, 16).IndexOfAnyExcept((byte)0) >= 0)
                return false;

            ulong timestampNs = BinaryPrimitives.ReadUInt64LittleEndian(packet.Slice(24, 8));
            if (firstSequence < _lastSequence || timestampNs == 0 ||
                timestampNs < _lastTimestampNs || timestampNs > nowNs ||
                nowNs - timestampNs > MaximumAgeNs)
                return false;
            if (firstSequence == _lastSequence && timestampNs != _lastTimestampNs)
                return false;
            if (timestampNs < _sourceTimestampHighWaterNs) return false;
            bool hasDetail = detail?.Length == SignalDetailFrame.PixelBytes &&
                view.Capacity >= SignalDetailFrame.MappingSize &&
                view.ReadArray(SignalDetailFrame.Offset, _detailHeader, 0, _detailHeader.Length) == _detailHeader.Length &&
                SignalDetailFrame.Matches(_detailHeader, firstSequence, timestampNs) &&
                view.ReadArray(SignalDetailFrame.Offset + SignalDetailFrame.HeaderSize, detail, 0, detail.Length) == detail.Length;
            Thread.MemoryBarrier();
            if (view.ReadUInt64(16) != firstSequence) return false;
            packet.Slice(HeaderSize, PixelBytes).CopyTo(rgb);
            _lastSequence = firstSequence;
            _lastTimestampNs = timestampNs;
            _sourceTimestampHighWaterNs = timestampNs;
            LastSourceTimestampNs = timestampNs;
            detailValid = hasDetail;
            return true;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or
            ObjectDisposedException or ArgumentException or OverflowException)
        {
            CloseMapping();
            _retryAfterNs = nowNs + RetryIntervalNs;
            return false;
        }
    }

    private bool TryOpen(ulong nowNs)
    {
        if (nowNs < _retryAfterNs) return false;
        try
        {
            _mapping = MemoryMappedFile.OpenExisting(MappingName, MemoryMappedFileRights.Read);
            _view = SignalDetailFrame.OpenView(_mapping, MemoryMappedFileAccess.Read);
            _retryAfterNs = 0;
            return true;
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or
            ObjectDisposedException or ArgumentException)
        {
            CloseMapping();
            _retryAfterNs = nowNs + RetryIntervalNs;
            return false;
        }
    }

    private void CloseMapping()
    {
        LastSourceTimestampNs = null;
        _view?.Dispose();
        _view = null;
        _mapping?.Dispose();
        _mapping = null;
        _lastSequence = 0;
        _lastTimestampNs = 0;
    }

    public void Dispose() => CloseMapping();
}
