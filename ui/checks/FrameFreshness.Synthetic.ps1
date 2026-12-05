# Edited by: OpenAI-Codex_Source_Code (OpenAI-Codex_Responsible: Source_Code)
# Edited by: OpenAI-Codex_capture_resolution
# Edited by: OpenAI-Codex_desktop_review
# Edited by: OpenAI-Codex
# Edited by: OpenAI-Codex_driver_authorization
# Edited by: OpenAI-Codex_traffic_display
# Runs the production reader and the unmodified Tick body with synthetic inputs.
$ErrorActionPreference = 'Stop'

$readerSource = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../GameFrameReader.cs')
$readerSource = "#nullable enable`n" + $readerSource
$publisher = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../PerceptionFramePublisher.cs')
$publisher = $publisher.Substring($publisher.IndexOf('[Flags]'))
$serviceSource = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../PerceptionCaptureService.cs')
$signature = [regex]::Match($serviceSource, '(?m)^    private void Tick\(object\? sender, EventArgs e\)\s*\{')
if (-not $signature.Success) { throw 'Cannot locate the production capture Tick method.' }
$opening = $signature.Index + $signature.Length - 1
$depth = 0
$closing = -1
for ($i = $opening; $i -lt $serviceSource.Length; $i++) {
    if ($serviceSource[$i] -eq '{') { $depth++ }
    if ($serviceSource[$i] -eq '}') {
        $depth--
        if ($depth -eq 0) { $closing = $i; break }
    }
}
if ($closing -lt 0) { throw 'Cannot determine the production Tick method boundary.' }
$tickSource = $serviceSource.Substring($signature.Index, $closing - $signature.Index + 1)
$safetySource = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../InputMonitorSafety.cs')
$safetyClass = $safetySource.IndexOf('internal static class InputMonitorSafety')
$sessionSource = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../DriverAssistSession.cs')
$sessionTypes = $sessionSource.IndexOf('internal enum DriverAssistStage')
if ($sessionTypes -lt 0) { throw 'Cannot locate production assist session.' }
if ($safetyClass -lt 0) { throw 'Cannot locate production input monitor policy.' }
$coverage = [regex]::Match($serviceSource, 'private const bool PhysicalDeviceCoverageValidated = (true|false);')
if (!$coverage.Success) { throw 'Cannot locate production coverage setting.' }

$syntheticSource = @'

__ACTUAL_PUBLISHER__

public sealed class PythonReaderFrames : IDisposable
{
    private readonly PerceptionFramePublisher _publisher;
    public string Name { get; } = "Local\\ETS2AP_CrossLanguage_" + Guid.NewGuid().ToString("N");

    public PythonReaderFrames() => _publisher = new PerceptionFramePublisher(Name, Name + ".lock");

    public void Write(bool withDetail)
    {
        byte[] rgb = new byte[PerceptionFramePublisher.PixelBytes];
        for (int i = 0; i < rgb.Length; ++i)
            rgb[i] = (byte)((i + (withDetail ? 17 : 89)) % 251);
        const PerceptionFrameFlags flags = PerceptionFrameFlags.GameFocused | PerceptionFrameFlags.FrameValid;
        if (withDetail)
        {
            byte[] detail = new byte[SignalDetailFrame.PixelBytes];
            for (int i = 0; i < detail.Length; ++i) detail[i] = (byte)((i + 71) % 251);
            _publisher.Publish(rgb, 1_000_000_000, flags, detail);
        }
        else
        {
            _publisher.Publish(rgb, 1_010_000_000, flags);
        }
    }

    public void Dispose() => _publisher.Dispose();
}

__ACTUAL_MONITOR_POLICY__

internal sealed class SyntheticButtons { internal bool IsActive => false; }
internal readonly record struct XInputPoll(bool Active, bool Succeeded);
internal sealed class SyntheticLocalInputs
{
    internal nint Window { get; private set; }
    internal void RecordPoll(nint window, ulong now, bool registered, XInputPoll poll) => Window = window;
    internal void Reset() => Window = 0;
}
__ACTUAL_ASSIST_SESSION__
internal sealed class SyntheticPipe {
    internal DriverAssistSession Session = new();
    internal bool Authorized;
    internal bool Verified = true;
    internal (bool Focused, bool Valid, bool Healthy, bool Skipped)? Observation;
    internal bool OwnsGameWindow(nint window) => Verified && window != 0;
    internal void Publish(bool raw, bool manual, ulong observed, bool focused, bool valid, bool healthy,
        bool pollSkippedForFocus)
    {
        Observation = (focused, valid, healthy, pollSkippedForFocus);
        Authorized = Session.ObserveInput(observed, focused, valid, healthy, manual, pollSkippedForFocus).Authorized;
    }
}
internal sealed class SyntheticPublisher
{
    internal ulong Timestamp;
    internal PerceptionFrameFlags Flags;
    internal byte Pixel;
    internal byte? DetailPixel;
    internal void Publish(byte[] rgb, ulong timestamp, PerceptionFrameFlags flags, byte[]? detail)
    {
        Timestamp = timestamp;
        Flags = flags;
        Pixel = rgb[0];
        DetailPixel = detail?[0];
    }
}

internal sealed class SyntheticCapture
{
    internal const int GameProcessId = 42;
    private const int Rgb24Bytes = 160 * 90 * 3;
    private readonly byte[] _detailRgb = new byte[SignalDetailFrame.PixelBytes];
    internal bool PhysicalDeviceCoverageValidated = __SHIPPING_COVERAGE__;
    private readonly GameFrameReader _gameFrameReader;
    private readonly SyntheticButtons _pressedKeys = new();
    private readonly SyntheticButtons _mouseButtons = new();
    private readonly SyntheticPipe _inputPipe = new();
    private DriverAssistSession _driverAssist => _inputPipe.Session;
    private readonly SyntheticPublisher _publisher = new();
    internal SyntheticLocalInputs LocalInputs { get; } = new();
    private bool _disposed = false;
    internal bool _rawInputHealthy = false;
    private bool _lastXInputPollFailed;
    private bool _rawInputRegistered = false;
    private bool _unclassifiedHidObserved = false;
    private ulong _manualUntilNs = 0;
    private ulong _clock;
    private bool _focused;
    private bool _gdiSucceeds;
    private bool _loseFocusDuringPoll;
    internal bool PollSucceeded = true;
    internal bool PollActive;
    internal bool GdiHasDetail;
    internal SyntheticPipe Pipe => _inputPipe;

    internal SyntheticCapture(GameFrameReader reader) { _gameFrameReader = reader; }
    private ulong NowNanoseconds() => _clock;
    private (nint Window, int ProcessId, bool Focused) FindGameWindow() => ((nint)1, GameProcessId, _focused);
    private nint GetForegroundWindow() => _focused ? (nint)1 : 0;
    private XInputPoll PollXInput()
    {
        if (_loseFocusDuringPoll) _focused = false;
        return new XInputPoll(PollActive, PollSucceeded);
    }
    private bool TryCapture(nint window, byte[] rgb, byte[] detail, out bool detailValid)
    {
        detailValid = GdiHasDetail && _gdiSucceeds;
        if (!_gdiSucceeds) return false;
        Array.Fill(rgb, (byte)0xA5);
        if (detailValid) Array.Fill(detail, (byte)0xA6);
        return true;
    }

__ACTUAL_TICK__

    internal void Fire(ulong now, bool focused, bool gdiSucceeds, bool loseFocusDuringPoll = false)
    {
        _clock = now;
        _focused = focused;
        _gdiSucceeds = gdiSucceeds;
        _loseFocusDuringPoll = loseFocusDuringPoll;
        Tick(null, EventArgs.Empty);
    }
    internal ulong Timestamp => _publisher.Timestamp;
    internal bool FrameValid => (_publisher.Flags & PerceptionFrameFlags.FrameValid) != 0;
    internal byte Pixel => _publisher.Pixel;
    internal byte? DetailPixel => _publisher.DetailPixel;
    internal bool Manual => (_publisher.Flags & PerceptionFrameFlags.ManualInputActive) != 0;
}

public static class FrameFreshnessSynthetic
{
    private const int GameProcessId = SyntheticCapture.GameProcessId;
    private const int HeaderSize = 64;
    private const int PixelBytes = 160 * 90 * 3;
    private const int PacketSize = HeaderSize + PixelBytes;
    private const ulong SourceTime = 1_000_000_000;
    private const ulong Ms = 1_000_000;
    private static int _passed;
    private static int _failed;

    private sealed class Fixture : IDisposable
    {
        internal readonly GameFrameReader Reader = new();
        private MemoryMappedFile _mapping = null!;
        private MemoryMappedViewAccessor _writer = null!;

        private readonly int _size;
        internal Fixture(int size = PacketSize) { _size = size; Attach(); }
        private void Attach()
        {
            _mapping = MemoryMappedFile.CreateNew(null, _size, MemoryMappedFileAccess.ReadWrite);
            _writer = _mapping.CreateViewAccessor(0, _size, MemoryMappedFileAccess.ReadWrite);
            MemoryMappedViewAccessor view = SignalDetailFrame.OpenView(_mapping, MemoryMappedFileAccess.Read);
            var field = typeof(GameFrameReader).GetField("_view",
                System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)
                ?? throw new InvalidOperationException("Reader view field not found.");
            field.SetValue(Reader, view);
        }
        internal void Write(ulong sequence, ulong timestamp, uint producerPid = GameProcessId, ushort minor = 1)
        {
            byte[] packet = new byte[PacketSize];
            packet[0] = (byte)'E'; packet[1] = (byte)'2'; packet[2] = (byte)'G'; packet[3] = (byte)'F';
            BinaryPrimitives.WriteUInt16LittleEndian(packet.AsSpan(4), 1);
            BinaryPrimitives.WriteUInt16LittleEndian(packet.AsSpan(6), minor);
            BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(8), HeaderSize);
            BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(12), 1);
            BinaryPrimitives.WriteUInt64LittleEndian(packet.AsSpan(16), sequence);
            BinaryPrimitives.WriteUInt64LittleEndian(packet.AsSpan(24), timestamp);
            BinaryPrimitives.WriteUInt16LittleEndian(packet.AsSpan(32), 160);
            BinaryPrimitives.WriteUInt16LittleEndian(packet.AsSpan(34), 90);
            BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(36), 1);
            BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(40), PixelBytes);
            BinaryPrimitives.WriteUInt32LittleEndian(packet.AsSpan(44), producerPid);
            packet[HeaderSize] = 0x3C;
            _writer.WriteArray(0, packet, 0, packet.Length);
        }
        internal void Reconnect()
        {
            Reader.Dispose();
            _writer.Dispose();
            _mapping.Dispose();
            Attach();
        }
        internal void Detail(ulong sequence, ulong timestamp)
        {
            byte[] header = new byte[32];
            "E2SD"u8.CopyTo(header);
            BinaryPrimitives.WriteUInt16LittleEndian(header.AsSpan(4), 1);
            BinaryPrimitives.WriteUInt64LittleEndian(header.AsSpan(8), sequence);
            BinaryPrimitives.WriteUInt64LittleEndian(header.AsSpan(16), timestamp);
            BinaryPrimitives.WriteUInt16LittleEndian(header.AsSpan(24), 768);
            BinaryPrimitives.WriteUInt16LittleEndian(header.AsSpan(26), 320);
            BinaryPrimitives.WriteUInt32LittleEndian(header.AsSpan(28), 737280);
            _writer.WriteArray(PacketSize, header, 0, header.Length);
            _writer.Write(PacketSize + 32, (byte)0x7B);
            _writer.Write(PacketSize + 32 + 737280 - 1, (byte)0xE9);
        }
        internal void FlipDetailByte(int offset)
        {
            _writer.Write(PacketSize + offset, (byte)(_writer.ReadByte(PacketSize + offset) ^ 1));
        }
        public void Dispose() { Reader.Dispose(); _writer.Dispose(); _mapping.Dispose(); }
    }

    private static ulong? LastSource(GameFrameReader reader)
    {
        var property = typeof(GameFrameReader).GetProperty("LastSourceTimestampNs",
            System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic);
        return property?.GetValue(reader) is ulong timestamp ? timestamp : null;
    }
    private static bool IsFresh(ulong timestamp, ulong now) =>
        timestamp != 0 && timestamp <= now && now - timestamp <= 150 * Ms;
    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
    private static void Check(string name, Action test)
    {
        try { test(); _passed++; Console.WriteLine("PASS " + name); }
        catch (Exception error) { _failed++; Console.WriteLine("FAIL " + name + ": " + error.Message); }
    }

    public static int Run()
    {
        Check("perception publisher preserves the base mapping and binds optional detail to its own sequence", () =>
        {
            byte[] rgb = new byte[PixelBytes], detail = new byte[737280], basic = new byte[PacketSize];
            rgb[0] = 0x11; detail[0] = 0x61; detail[^1] = 0x73;
            const PerceptionFrameFlags valid = PerceptionFrameFlags.FrameValid | PerceptionFrameFlags.GameFocused;
            foreach (bool legacy in new[]{false,true})
            {
                string name = "Local\\ETS2AP_UI_Check_" + Guid.NewGuid().ToString("N");
                using var prior = legacy ? MemoryMappedFile.CreateNew(name, PacketSize, MemoryMappedFileAccess.ReadWrite) : null;
                using var publisher = new PerceptionFramePublisher(name, name + ".lock");
                using var map = MemoryMappedFile.OpenExisting(name, MemoryMappedFileRights.Read);
                using var view = map.CreateViewAccessor(0, legacy ? PacketSize : SignalDetailFrame.MappingSize,
                    MemoryMappedFileAccess.Read);
                publisher.Publish(rgb, SourceTime, valid, detail);
                view.ReadArray(0, basic, 0, basic.Length);
                Require(basic.AsSpan().SequenceEqual(PerceptionFramePublisher.CreatePacket(rgb, SourceTime, valid, 2)),
                    "Legacy perception bytes changed.");
                if (legacy) continue;
                byte[] header = new byte[32];
                view.ReadArray(PacketSize, header, 0, header.Length);
                Require(header.AsSpan(0,4).SequenceEqual("E2SD"u8) &&
                    BinaryPrimitives.ReadUInt16LittleEndian(header.AsSpan(4)) == 1 &&
                    BinaryPrimitives.ReadUInt16LittleEndian(header.AsSpan(6)) == 0 &&
                    BinaryPrimitives.ReadUInt64LittleEndian(header.AsSpan(8)) == 2 &&
                    BinaryPrimitives.ReadUInt64LittleEndian(header.AsSpan(16)) == SourceTime &&
                    BinaryPrimitives.ReadUInt16LittleEndian(header.AsSpan(24)) == 768 &&
                    BinaryPrimitives.ReadUInt16LittleEndian(header.AsSpan(26)) == 320 &&
                    BinaryPrimitives.ReadUInt32LittleEndian(header.AsSpan(28)) == 737280 &&
                    view.ReadByte(43264+32) == 0x61 && view.ReadByte(43264+32+737280-1) == 0x73,
                    "Unexpected perception detail bytes or source binding.");
                foreach (var missing in new[]{PerceptionFrameFlags.FrameValid, PerceptionFrameFlags.GameFocused, valid})
                {
                    publisher.Publish(rgb, SourceTime+Ms, valid, detail);
                    publisher.Publish(rgb, SourceTime+2*Ms, missing, missing == valid ? null : detail);
                    view.ReadArray(PacketSize, header, 0, header.Length);
                    Require(header.AsSpan().IndexOfAnyExcept((byte)0) < 0, "An unavailable crop retained an old header.");
                }
            }
        });
        Check("detail requires an intact matching trailer and the same even parent frame", () =>
        {
            using var f = new Fixture(SignalDetailFrame.MappingSize);
            f.Write(2, SourceTime);
            f.Detail(2, SourceTime);
            byte[] rgb = new byte[PixelBytes], detail = new byte[737280];
            bool Read(out bool present) => f.Reader.TryRead(rgb, SourceTime + Ms, GameProcessId, detail, out present);
            Require(Read(out bool valid) && valid && detail[0] == 0x7B && detail[^1] == 0xE9,
                "The valid attached RGB frame was not read in full.");
            foreach (int at in new[] { 0, 4, 6, 8, 16, 24, 26, 28 })
            {
                f.FlipDetailByte(at);
                Require(Read(out valid) && !valid && rgb[0] == 0x3C, "A bad trailer affected the base frame.");
                f.FlipDetailByte(at);
            }
            f.Write(4, SourceTime + Ms);
            Require(Read(out valid) && !valid, "A new parent reused the old crop.");
            f.Detail(4, SourceTime + Ms);
            Require(Read(out valid) && valid, "A new matching trailer was rejected.");
            f.Write(5, SourceTime + Ms);
            Require(!Read(out valid) && !valid, "An odd parent exposed detail.");
            f.Write(6, SourceTime + Ms, GameProcessId + 1);
            f.Detail(6, SourceTime + Ms);
            Require(!Read(out valid) && !valid, "Another process exposed detail.");
        });
        Check("legacy and native/GDI/focus transitions never reuse an old crop", () =>
        {
            using var old = new Fixture();
            old.Write(2, SourceTime);
            var capture = new SyntheticCapture(old.Reader);
            capture.Fire(SourceTime, true, true);
            Require(capture.FrameValid && capture.DetailPixel is null, "Legacy base pixels require no trailer.");
            using var f = new Fixture(SignalDetailFrame.MappingSize);
            capture = new SyntheticCapture(f.Reader);
            f.Write(2, SourceTime); f.Detail(2, SourceTime);
            capture.Fire(SourceTime, true, true);
            Require(capture.Pixel == 0x3C && capture.DetailPixel == 0x7B && capture.Timestamp == SourceTime,
                "The native frame did not retain its paired crop and source time.");
            f.Write(4, SourceTime + Ms, GameProcessId + 1);
            capture.Fire(SourceTime + Ms, true, true);
            Require(capture.Pixel == 0xA5 && capture.DetailPixel is null, "GDI base reused a native crop.");
            capture.GdiHasDetail = true;
            capture.Fire(SourceTime + 2 * Ms, true, true);
            Require(capture.Pixel == 0xA5 && capture.DetailPixel == 0xA6 && capture.Timestamp == SourceTime + 2 * Ms,
                "GDI fallback did not publish its own pair.");
            capture.GdiHasDetail = false;
            capture.Fire(SourceTime + 3 * Ms, true, true);
            Require(capture.FrameValid && capture.Pixel == 0xA5 && capture.DetailPixel is null,
                "A smaller GDI frame published the previous crop.");
            capture.GdiHasDetail = true;
            capture.Fire(SourceTime + 4 * Ms, true, true, loseFocusDuringPoll: true);
            Require(!capture.FrameValid && capture.DetailPixel is null, "Focus loss published private crop pixels.");
            capture.Fire(SourceTime + 5 * Ms, false, true);
            Require(!capture.FrameValid && capture.DetailPixel is null, "An unfocused tick reused a previous crop.");
        });
        Check("capture supplies background and focused input evidence", () =>
        {
            using var f = new Fixture();
            var capture = new SyntheticCapture(f.Reader) { _rawInputHealthy = true };
            void Expect(bool focus, (bool, bool, bool, bool) expected)
            {
                capture.Pipe.Observation = null;
                capture.Fire(SourceTime, focus, true);
                Require(capture.Pipe.Observation == expected, "Unexpected physical input evidence.");
            }
            Expect(false, (false, false, false, false));
            capture.PhysicalDeviceCoverageValidated = true;
            Expect(false, (false, false, false, true));
            capture.Pipe.Verified = false;
            Expect(false, (false, false, false, false));
            Expect(true, (false, false, false, false));
            capture.Pipe.Verified = true;
            capture.PollSucceeded = false;
            Expect(true, (true, true, false, false));
            Expect(false, (false, false, false, false));
            capture.PollSucceeded = true;
            Expect(true, (true, true, true, false));
        });
        Check("active input sampled across focus loss cancels the pending desktop request", () =>
        {
            using var f = new Fixture();
            var capture = new SyntheticCapture(f.Reader) { _rawInputHealthy = true, PhysicalDeviceCoverageValidated = true };
            var session = capture.Pipe.Session;
            session.BaselineSent(session.Connect(SourceTime));
            capture.Fire(SourceTime + Ms, false, true);
            Require(session.TryArm(SourceTime + 2 * Ms, 1, 1), "Expected desktop request.");
            capture.PollActive = true;
            capture.Fire(SourceTime + 3 * Ms, true, true, loseFocusDuringPoll: true);
            Require(capture.Pipe.Observation == (false, false, false, false) && !capture.Manual &&
                !capture.Pipe.Authorized && session.Stage(SourceTime + 3 * Ms, 1, 1) == DriverAssistStage.Idle,
                "A focus transition preserved authorization or displayed background input.");
            capture.PollActive = false;
            capture.Fire(SourceTime + 4 * Ms, true, true);
            Require(capture.Pipe.Observation == (true, true, true, false) && !capture.Pipe.Authorized,
                "Refocus reused the request cancelled during polling.");
        });
        Check("focus lost during input polling clears the captured frame and local observation", () =>
        {
            using var f = new Fixture();
            f.Write(2, SourceTime);
            var capture = new SyntheticCapture(f.Reader);
            capture.Fire(SourceTime, true, false);
            Require(capture.FrameValid && capture.LocalInputs.Window == (nint)1, "Missing focused baseline.");
            capture.Fire(SourceTime + Ms, true, false, loseFocusDuringPoll: true);
            Require(!capture.FrameValid && capture.LocalInputs.Window == 0 &&
                capture.Timestamp == SourceTime + Ms, "Focus loss retained a frame or an input observation.");
        });
        Check("native timestamp and downstream age", () =>
        {
            using var f = new Fixture();
            f.Write(2, SourceTime);
            var capture = new SyntheticCapture(f.Reader);
            capture.Fire(SourceTime + 149 * Ms, true, false);
            Require(capture.FrameValid && capture.Pixel == 0x3C, "Fresh native frame was not selected.");
            Require(capture.Timestamp == SourceTime, "A 149 ms old native image was restamped at publication.");
            Require(IsFresh(capture.Timestamp, SourceTime + 149 * Ms), "149 ms must be fresh.");
            Require(IsFresh(capture.Timestamp, SourceTime + 150 * Ms), "150 ms must be fresh.");
            Require(!IsFresh(capture.Timestamp, SourceTime + 151 * Ms), "151 ms must be stale downstream.");
        });
        Check("capture selects pixels for the requested game process across connector versions", () =>
        {
            using var fixture = new Fixture();
            var capture = new SyntheticCapture(fixture.Reader);
            fixture.Write(2, SourceTime);
            capture.Fire(SourceTime + Ms, true, false);
            Require(capture.FrameValid && capture.Pixel == 0x3C && capture.Timestamp == SourceTime,
                "Matching native pixels must retain their source timestamp.");
            fixture.Write(4, SourceTime + 2 * Ms, producerPid: GameProcessId + 1);
            capture.Fire(SourceTime + 3 * Ms, true, true);
            Require(capture.FrameValid && capture.Pixel == 0xA5 && capture.Timestamp == SourceTime + 3 * Ms,
                "Another game's pending pixels must give way to capture of the selected window.");
            capture.Fire(SourceTime + 4 * Ms, true, false);
            Require(!capture.FrameValid && LastSource(fixture.Reader) is null,
                "Another game's pixels must stay unavailable if the selected window cannot be captured.");
            fixture.Write(6, SourceTime + 5 * Ms, producerPid: 0, minor: 0);
            capture.Fire(SourceTime + 6 * Ms, true, true);
            Require(capture.FrameValid && capture.Pixel == 0xA5 && LastSource(fixture.Reader) is null,
                "An older connector without a process ID must use the existing desktop fallback.");
            fixture.Write(8, SourceTime + 7 * Ms);
            capture.Fire(SourceTime + 8 * Ms, true, false);
            Require(capture.FrameValid && capture.Pixel == 0x3C && capture.Timestamp == SourceTime + 7 * Ms,
                "Matching native frames should resume as soon as they are available.");
        });
        Check("same sequence reread and 150/151 ms boundary", () =>
        {
            using var f = new Fixture();
            f.Write(2, SourceTime);
            var capture = new SyntheticCapture(f.Reader);
            capture.Fire(SourceTime + 149 * Ms, true, false);
            capture.Fire(SourceTime + 150 * Ms, true, false);
            Require(capture.FrameValid && capture.Timestamp == SourceTime,
                "A reread at exactly 150 ms must retain its original timestamp.");
            capture.Fire(SourceTime + 151 * Ms, true, false);
            Require(!capture.FrameValid && capture.Timestamp == SourceTime + 151 * Ms,
                "A 151 ms old source must fail without GDI fallback.");
        });
        Check("failure and close clear the latest source timestamp", () =>
        {
            using var f = new Fixture();
            f.Write(2, SourceTime);
            byte[] rgb = new byte[PixelBytes];
            Require(f.Reader.TryRead(rgb, SourceTime + Ms, GameProcessId), "A valid source frame was rejected.");
            Require(LastSource(f.Reader) == SourceTime, "A successful read did not expose its source timestamp.");
            Require(!f.Reader.TryRead(Array.Empty<byte>(), SourceTime + Ms, GameProcessId), "A bad output size was accepted.");
            Require(LastSource(f.Reader) is null, "A failed read left a source timestamp behind.");
            Require(f.Reader.TryRead(rgb, SourceTime + Ms, GameProcessId), "A repeated valid read failed.");
            f.Reader.Dispose();
            Require(LastSource(f.Reader) is null, "Closing the mapping left a source timestamp behind.");
        });
        Check("native, GDI and unfocused transitions", () =>
        {
            using var f = new Fixture();
            f.Write(2, SourceTime);
            var capture = new SyntheticCapture(f.Reader);
            capture.Fire(SourceTime + 10 * Ms, true, false);
            Require(capture.FrameValid && capture.Timestamp == SourceTime && capture.Pixel == 0x3C,
                "The first native image was not published with its source time.");
            capture.Fire(SourceTime + 20 * Ms, false, true);
            Require(!capture.FrameValid && capture.Timestamp == SourceTime + 20 * Ms,
                "An unfocused tick reused a previous native timestamp.");
            f.Write(4, SourceTime + 50 * Ms);
            capture.Fire(SourceTime + 30 * Ms, true, true);
            Require(capture.FrameValid && capture.Timestamp == SourceTime + 30 * Ms && capture.Pixel == 0xA5,
                "A future native frame did not fall back to the tick-timed GDI image.");
            Require(LastSource(f.Reader) is null, "Failed native capture kept the prior source timestamp.");
            capture.Fire(SourceTime + 60 * Ms, true, true);
            Require(capture.FrameValid && capture.Timestamp == SourceTime + 50 * Ms && capture.Pixel == 0x3C,
                "A later valid native frame was not selected after GDI.");
        });
        Check("future source fails closed without fallback", () =>
        {
            using var f = new Fixture();
            f.Write(2, SourceTime + Ms);
            var capture = new SyntheticCapture(f.Reader);
            capture.Fire(SourceTime, true, false);
            Require(!capture.FrameValid && capture.Timestamp == SourceTime,
                "A future source frame was accepted.");
        });
        Check("reconnect rejects timestamp rollback", () =>
        {
            using var f = new Fixture();
            byte[] rgb = new byte[PixelBytes];
            f.Write(10, SourceTime);
            Require(f.Reader.TryRead(rgb, SourceTime + 10 * Ms, GameProcessId), "Initial source was rejected.");
            f.Reconnect();
            f.Write(2, SourceTime - 10 * Ms);
            Require(!f.Reader.TryRead(rgb, SourceTime + 10 * Ms, GameProcessId),
                "A restarted sequence accepted an older source timestamp.");
            Require(LastSource(f.Reader) is null, "A regressed source timestamp was retained.");
        });
        Check("reconnect permits sequence restart with newer source time", () =>
        {
            using var f = new Fixture();
            byte[] rgb = new byte[PixelBytes];
            f.Write(10, SourceTime);
            Require(f.Reader.TryRead(rgb, SourceTime + Ms, GameProcessId), "Initial source was rejected.");
            f.Reconnect();
            f.Write(2, SourceTime + 2 * Ms);
            Require(f.Reader.TryRead(rgb, SourceTime + 3 * Ms, GameProcessId), "A new mapping could not restart its sequence.");
            Require(LastSource(f.Reader) == SourceTime + 2 * Ms, "The restarted source timestamp was not retained.");
        });
        Console.WriteLine($"Synthetic frame checks: {_passed} passed, {_failed} failed");
        return _failed == 0 ? 0 : 1;
    }
}
'@

$syntheticSource = $syntheticSource.Replace('__ACTUAL_MONITOR_POLICY__', $safetySource.Substring($safetyClass)).Replace('__SHIPPING_COVERAGE__', $coverage.Groups[1].Value)
$syntheticSource = $syntheticSource.Replace('__ACTUAL_ASSIST_SESSION__', $sessionSource.Substring($sessionTypes)).Replace('__ACTUAL_PUBLISHER__', $publisher)
$source = "using System;`nusing System.Collections.Generic;`n" + $readerSource + "`n" + $syntheticSource.Replace('__ACTUAL_TICK__', $tickSource)
Add-Type -TypeDefinition $source -Language CSharp -IgnoreWarnings
$result = [ETS2AP.Ui.FrameFreshnessSynthetic]::Run()
if ($result -ne 0) { throw "Synthetic frame checks failed: $result" }

# The producer stays open and the same Python reader consumes both frames over a real Windows mapping.
if ($env:GITHUB_ACTIONS -eq 'true' -and $env:RUNNER_ENVIRONMENT -eq 'github-hosted' -and $env:RUNNER_OS -eq 'Windows') {
    $pythonRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../../python')).Path
    $pythonProbe = @'
import sys
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
from ets2ap import perception

perception.MAPPING_NAME = sys.argv[2]
reader = perception.PerceptionReader()
for phase, sequence, timestamp, shift in (("detail", 2, 1_000_000_000, 17), ("plain", 4, 1_010_000_000, 89)):
    # Only the process-local name and sampled time are test inputs. Windows mapping and decoding are real.
    perception.time = SimpleNamespace(perf_counter_ns=lambda: timestamp + 1_000_000)
    if input() != phase:
        raise RuntimeError("Unexpected publisher phase")
    frame = reader.read()
    if frame is None or (frame.sequence, frame.timestamp_ns, int(frame.flags)) != (sequence, timestamp, 9):
        raise RuntimeError(f"Wrong {phase} sequence, timestamp or flags")
    if frame.rgb != bytes((i + shift) % 251 for i in range(160 * 90 * 3)):
        raise RuntimeError(f"Wrong {phase} base RGB24 bytes")
    if phase == "detail":
        if frame.signal_detail != bytes((i + 71) % 251 for i in range(768 * 320 * 3)):
            raise RuntimeError("Wrong or missing attached detail pixels")
    elif frame.signal_detail is not None:
        raise RuntimeError("A plain frame retained the previous detail")
    print(phase, flush=True)
'@
    $frames = [ETS2AP.Ui.PythonReaderFrames]::new()
    $process = $null
    try {
        $start = [Diagnostics.ProcessStartInfo]::new()
        $start.FileName = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
        foreach ($argument in @('-I', '-S', '-B', '-u', '-c', $pythonProbe, $pythonRoot, $frames.Name)) {
            $start.ArgumentList.Add($argument)
        }
        $start.UseShellExecute = $false
        $start.RedirectStandardInput = $true
        $start.RedirectStandardOutput = $true
        $start.CreateNoWindow = $true
        $process = [Diagnostics.Process]::Start($start)
        foreach ($phase in @('detail', 'plain')) {
            $frames.Write($phase -eq 'detail')
            $process.StandardInput.WriteLine($phase)
            $process.StandardInput.Flush()
            $reply = $process.StandardOutput.ReadLineAsync()
            if (-not $reply.Wait(15000) -or $reply.Result -ne $phase) {
                throw "Python PerceptionReader failed to confirm the $phase frame."
            }
        }
        $process.StandardInput.Close()
        if (-not $process.WaitForExit(5000) -or $process.ExitCode -ne 0) {
            throw 'Python PerceptionReader did not exit successfully.'
        }
        Write-Output 'PASS C# publisher to Python PerceptionReader: detail and following plain frame'
    } finally {
        try {
            if ($null -ne $process -and -not $process.HasExited) {
                $process.Kill($true)
                if (-not $process.WaitForExit(5000)) { throw 'Python perception reader did not exit.' }
            }
        } finally {
            if ($null -ne $process) { $process.Dispose() }
            $frames.Dispose()
        }
    }
}
