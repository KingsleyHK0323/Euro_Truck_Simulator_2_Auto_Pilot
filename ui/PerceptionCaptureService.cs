// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_capture_resolution
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex_traffic_display
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_driver_authorization
// Edited by: OpenAI-Codex
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Threading;

namespace ETS2AP.Ui;

internal sealed class PerceptionCaptureService : IDisposable
{
    private const int WmInput = 0x00FF;
    private const int WmInputDeviceChange = 0x00FE;
    private const int WmKeyDown = 0x0100;
    private const int WmKeyUp = 0x0101;
    private const int WmSysKeyDown = 0x0104;
    private const int WmSysKeyUp = 0x0105;
    private const uint RidInput = 0x10000003;
    private const uint RidevInputSink = 0x00000100;
    private const uint RidevDeviceNotify = 0x00002000;
    private const nint GidcRemoval = 2;
    private const uint HidReportType = 2;
    private const bool PhysicalDeviceCoverageValidated = false;
    private const int Rgb24Bytes = PerceptionFramePublisher.PixelBytes;
    private const int DetailCanvasWidth = 1280, DetailCanvasHeight = 720;
    private const int MinDetailSourceWidth = DetailCanvasWidth * 3 / 4;
    private const int MinDetailSourceHeight = DetailCanvasHeight * 3 / 4;
    private const int DetailLeft = 256, DetailTop = 32;
    private readonly byte[] _detailRgb = new byte[SignalDetailFrame.PixelBytes];
    private byte[] _gdiBgra = Array.Empty<byte>();
    private readonly Window _window;
    private readonly DispatcherTimer _timer;
    private readonly PerceptionFramePublisher _publisher;
    private readonly PhysicalInputPipeClient _inputPipe;
    private readonly DriverAssistSession _driverAssist = new();
    private readonly GameFrameReader _gameFrameReader = new();
    private readonly RawKeyboardState _pressedKeys = new();
    private readonly RawMouseButtonState _mouseButtons = new();
    private readonly Dictionary<nint, byte[]> _hidBaselines = new();
    private HwndSource? _source;
    private ulong _manualUntilNs;
    private bool _rawInputHealthy;
    private bool _lastXInputPollFailed;
    private bool _rawInputRegistered;
    internal LocalInputObservation LocalInputs { get; } = new();
    internal int VerifiedGameProcessId => _inputPipe.VerifiedGameProcessId;
    private bool _unclassifiedHidObserved;
    private bool _disposed;

    internal PerceptionCaptureService(Window window, string? trustedControlServerImage)
    {
        _window = window;
        _publisher = new PerceptionFramePublisher();
        _inputPipe = new PhysicalInputPipeClient(trustedControlServerImage, _driverAssist);
        _timer = new DispatcherTimer(DispatcherPriority.Background, window.Dispatcher)
        {
            Interval = TimeSpan.FromMilliseconds(50)
        };
        _timer.Tick += Tick;
    }

    internal void Start()
    {
        if (_disposed) throw new ObjectDisposedException(nameof(PerceptionCaptureService));
        _inputPipe.Start();
        _source = HwndSource.FromHwnd(new WindowInteropHelper(_window).Handle);
        if (_source is null) return;
        _source.AddHook(WindowHook);
        RawInputDevice[] devices =
        [
            new() { UsagePage = 1, Usage = 2, Flags = RidevInputSink | RidevDeviceNotify, Target = _source.Handle },
            new() { UsagePage = 1, Usage = 4, Flags = RidevInputSink | RidevDeviceNotify, Target = _source.Handle },
            new() { UsagePage = 1, Usage = 5, Flags = RidevInputSink | RidevDeviceNotify, Target = _source.Handle },
            new() { UsagePage = 1, Usage = 6, Flags = RidevInputSink | RidevDeviceNotify, Target = _source.Handle },
            new() { UsagePage = 1, Usage = 8, Flags = RidevInputSink | RidevDeviceNotify, Target = _source.Handle }
        ];
        _rawInputRegistered = _rawInputHealthy = RegisterRawInputDevices(devices, (uint)devices.Length,
            (uint)Marshal.SizeOf<RawInputDevice>());
        _timer.Start();
    }

    internal bool CanArmDriverAssist(ulong nowNs) => _driverAssist.CanArm(nowNs);
    internal bool ArmDriverAssist(ulong nowNs, long epoch, long generation) =>
        _driverAssist.TryArm(nowNs, epoch, generation);
    internal DriverAssistStage DriverAssistStage(ulong nowNs, long epoch, long generation) =>
        _driverAssist.Stage(nowNs, epoch, generation);
    internal bool TakeDriverAssistRequest(ulong nowNs, long epoch, long generation, out ulong deadline) =>
        _driverAssist.TryTakeEngage(nowNs, epoch, generation, out deadline);
    internal bool ConfirmDriverAssist(ulong nowNs, long epoch, long generation) =>
        _driverAssist.Confirm(nowNs, epoch, generation);
    internal void CancelDriverAssist() => _driverAssist.Cancel();
    internal void DriverAssistClockFault() => _driverAssist.ClockFault();

    private void Tick(object? sender, EventArgs e)
    {
        if (_disposed) return;
        ulong now;
        try { now = NowNanoseconds(); }
        catch (Exception error) when (error is OverflowException or InvalidOperationException or DivideByZeroException)
        {
            _driverAssist.ClockFault();
            LocalInputs.Reset();
            return;
        }
        var (gameWindow, gamePid, focused) = FindGameWindow();
        byte[] rgb = new byte[Rgb24Bytes];
        bool detailValid = false;
        bool frameValid = focused && gameWindow != 0 &&
            (_gameFrameReader.TryRead(rgb, now, gamePid, _detailRgb, out detailValid) ||
                TryCapture(gameWindow, rgb, _detailRgb, out detailValid));
        // A failed read clears this value; an unfocused tick must not reuse an earlier one.
        ulong? nativeSourceTimestamp = focused && gameWindow != 0 && frameValid
            ? _gameFrameReader.LastSourceTimestampNs : null;
        focused = focused && GetForegroundWindow() == gameWindow;
        bool pollSkippedForFocus = !focused && gameWindow != 0 && !_lastXInputPollFailed &&
            InputMonitorSafety.AllowsBackgroundWait(_rawInputHealthy, PhysicalDeviceCoverageValidated,
                _unclassifiedHidObserved);
        XInputPoll poll = focused ? PollXInput() : default;
        if (focused) _lastXInputPollFailed = !poll.Succeeded;
        if (focused && GetForegroundWindow() == gameWindow)
            LocalInputs.RecordPoll(gameWindow, now, _rawInputRegistered, poll);
        else
        {
            focused = false;
            frameValid = false;
            nativeSourceTimestamp = null;
            LocalInputs.Reset();
        }
        if (focused && poll.Active) _manualUntilNs = now + 250_000_000UL;
        bool manual = focused && (_pressedKeys.IsActive || _mouseButtons.IsActive ||
                      now < _manualUntilNs || poll.Active);

        PerceptionFrameFlags flags = PerceptionFrameFlags.None;
        if (focused) flags |= PerceptionFrameFlags.GameFocused;
        bool monitorHealthy = focused && InputMonitorSafety.IsHealthy(_rawInputHealthy, poll.Succeeded,
            PhysicalDeviceCoverageValidated, _unclassifiedHidObserved);
        if (monitorHealthy)
            flags |= PerceptionFrameFlags.InputMonitorHealthy;
        if (manual) flags |= PerceptionFrameFlags.ManualInputActive;
        if (frameValid) flags |= PerceptionFrameFlags.FrameValid;
        bool verifiedWindow = _inputPipe.OwnsGameWindow(gameWindow);
        _inputPipe.Publish(_rawInputHealthy, manual, now, focused && verifiedWindow,
            frameValid && verifiedWindow, monitorHealthy && verifiedWindow, pollSkippedForFocus && verifiedWindow);
        if (nativeSourceTimestamp is ulong sourceTimestamp) now = sourceTimestamp;
        try { _publisher.Publish(rgb, now, flags, focused && frameValid && detailValid ? _detailRgb : null); }
        catch (Exception error) when (error is IOException or ObjectDisposedException or
            UnauthorizedAccessException or ArgumentException or OverflowException)
        {
            _rawInputHealthy = false;
        }
    }

    private nint WindowHook(nint hwnd, int message, nint wParam, nint lParam, ref bool handled)
    {
        if (message == WmInput) ObserveRawInput(lParam);
        else if (message == WmInputDeviceChange && wParam == GidcRemoval)
        {
            _pressedKeys.RemoveDevice(lParam);
            _mouseButtons.RemoveDevice(lParam);
            _hidBaselines.Remove(lParam);
            nint window = GetForegroundWindow();
            if (IsGameWindow(window)) LocalInputs.RecordRaw(window, NowNanoseconds(), RawInputNotice.Removed);
        }
        return nint.Zero;
    }

    private void ObserveRawInput(nint rawInput)
    {
        nint window = GetForegroundWindow();
        bool gameForeground = IsGameWindow(window);
        uint size = 0;
        uint headerSize = (uint)Marshal.SizeOf<RawInputHeader>();
        void RejectReport()
        {
            _rawInputHealthy = false;
            if (gameForeground) LocalInputs.RecordRaw(window, NowNanoseconds(), RawInputNotice.ReadError);
        }
        if (GetRawInputData(rawInput, RidInput, nint.Zero, ref size, headerSize) != 0 ||
            size < headerSize || size > 64 * 1024) { RejectReport(); return; }
        uint capacity = size;
        nint storage = Marshal.AllocHGlobal((int)size);
        try
        {
            uint bytes = GetRawInputData(rawInput, RidInput, storage, ref size, headerSize);
            if (bytes != capacity)
            {
                RejectReport();
                return;
            }
            if (unchecked((uint)Marshal.ReadInt32(storage, 4)) != bytes)
            {
                RejectReport();
                return;
            }
            uint type = unchecked((uint)Marshal.ReadInt32(storage));
            nint device = Marshal.ReadIntPtr(storage, 8);
            ulong now = NowNanoseconds();
            if (type == 1)
            {
                if (bytes - headerSize < 16) { RejectReport(); return; }
                int message = Marshal.ReadInt32(storage, (int)headerSize + 8);
                int key = Marshal.ReadInt16(storage, (int)headerSize + 6);
                bool keyDown = message is WmKeyDown or WmSysKeyDown;
                bool keyUp = message is WmKeyUp or WmSysKeyUp;
                if (keyDown || keyUp) _pressedKeys.SetKey(device, key, keyDown);
                if (gameForeground && (keyDown || keyUp) && key is > 0 and < 255 &&
                    Marshal.ReadInt16(storage, (int)headerSize) != 0xff)
                    LocalInputs.RecordRaw(window, now, keyDown ? RawInputNotice.KeyDown : RawInputNotice.KeyUp);
                if (gameForeground && keyDown) _manualUntilNs = now + 250_000_000UL;
            }
            else if (type == 0)
            {
                if (bytes - headerSize < 24) { RejectReport(); return; }
                uint buttonFlags = unchecked((uint)Marshal.ReadInt16(storage, (int)headerSize + 4));
                int deltaX = Marshal.ReadInt32(storage, (int)headerSize + 12);
                int deltaY = Marshal.ReadInt32(storage, (int)headerSize + 16);
                UpdateMouseButtons(device, buttonFlags);
                if (gameForeground && (buttonFlags != 0 || deltaX != 0 || deltaY != 0))
                    _manualUntilNs = now + 250_000_000UL;
            }
            else if (gameForeground && type == HidReportType)
            {
                _unclassifiedHidObserved = true;
                if (bytes - headerSize < 8) { RejectReport(); return; }
                uint reportSize = unchecked((uint)Marshal.ReadInt32(storage, (int)headerSize));
                uint reportCount = unchecked((uint)Marshal.ReadInt32(storage, (int)headerSize + 4));
                ulong reportBytes = (ulong)reportSize * reportCount;
                if (reportBytes == 0 || reportBytes > bytes - headerSize - 8 || reportBytes > 16 * 1024)
                { RejectReport(); return; }
                byte[] report = new byte[(int)reportBytes];
                Marshal.Copy(storage + (int)headerSize + 8, report, 0, report.Length);
                LocalInputs.RecordRaw(window, now, RawInputNotice.UnclassifiedHid);
                if (_hidBaselines.TryGetValue(device, out byte[]? baseline))
                {
                    if (!report.AsSpan().SequenceEqual(baseline)) _manualUntilNs = now + 250_000_000UL;
                }
                else if (_hidBaselines.Count < 64)
                {
                    _hidBaselines[device] = report;
                }
            }
        }
        finally { Marshal.FreeHGlobal(storage); }
    }

    private void UpdateMouseButtons(nint device, uint flags)
    {
        _mouseButtons.Apply(device, flags);
    }

    private static XInputPoll PollXInput()
    {
        XInputPoll poll = default;
        try
        {
            for (int index = 0; index < 4; index++)
            {
                uint result = XInputGetState((uint)index, out XInputState state);
                XInputGamepad pad = state.Gamepad;
                bool active = result == 0 && (pad.Buttons != 0 || pad.LeftTrigger > 20 || pad.RightTrigger > 20 ||
                    Math.Abs((int)pad.ThumbLX) > 6000 || Math.Abs((int)pad.ThumbLY) > 6000 ||
                    Math.Abs((int)pad.ThumbRX) > 6000 || Math.Abs((int)pad.ThumbRY) > 6000);
                poll.Record(index, result, active);
            }
        }
        catch (DllNotFoundException) { }
        catch (EntryPointNotFoundException) { }
        return poll;
    }

    private (nint Window, int ProcessId, bool Focused) FindGameWindow()
    {
        nint foreground = GetForegroundWindow();
        uint foregroundPid = 0;
        if (foreground != 0 && GetWindowThreadProcessId(foreground, out foregroundPid) == 0)
            foregroundPid = 0;
        return SelectGameWindow(VerifiedGameProcessId, foreground, foregroundPid, GetGameMainWindow);
    }

    internal static bool MatchesForegroundProcess(int verifiedPid, uint foregroundPid) =>
        foregroundPid is > 0 and <= int.MaxValue && (verifiedPid == 0 || foregroundPid == (uint)verifiedPid);

    internal static (nint Window, int ProcessId, bool Focused) SelectGameWindow(
        int verifiedPid, nint foreground, uint foregroundPid, Func<int, nint> getGameMainWindow)
    {
        int candidatePid = verifiedPid;
        if (candidatePid == 0 && foreground != 0 && foregroundPid <= int.MaxValue)
            candidatePid = (int)foregroundPid;
        if (candidatePid <= 0) return default;
        nint window = getGameMainWindow(candidatePid);
        if (window == 0) return default;
        bool focused = window == foreground && MatchesForegroundProcess(verifiedPid, foregroundPid);
        return verifiedPid > 0 || focused ? (window, candidatePid, focused) : default;
    }

    private static nint GetGameMainWindow(int processId)
    {
        try
        {
            using Process process = Process.GetProcessById(processId);
            return string.Equals(process.ProcessName, "eurotrucks2", StringComparison.OrdinalIgnoreCase)
                ? process.MainWindowHandle : 0;
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or
            System.ComponentModel.Win32Exception)
        {
            return 0;
        }
    }

    private static bool IsGameWindow(nint foreground)
    {
        if (foreground == 0) return false;
        _ = GetWindowThreadProcessId(foreground, out uint processId);
        try
        {
            using Process process = Process.GetProcessById((int)processId);
            return string.Equals(process.ProcessName, "eurotrucks2", StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or
            System.ComponentModel.Win32Exception)
        {
            return false;
        }
    }

    private bool TryCapture(nint gameWindow, byte[] rgb, byte[] detail, out bool detailValid)
    {
        detailValid = false;
        if (!GetClientRect(gameWindow, out Rect client)) return false;
        Point topLeft = new() { X = client.Left, Y = client.Top };
        Point bottomRight = new() { X = client.Right, Y = client.Bottom };
        if (!ClientToScreen(gameWindow, ref topLeft) || !ClientToScreen(gameWindow, ref bottomRight))
            return false;
        int width = bottomRight.X - topLeft.X;
        int height = bottomRight.Y - topLeft.Y;
        if (width < 160 || height < 90) return false;

        bool captureDetail = SupportsGdiDetail(width, height);
        int bitmapWidth = captureDetail ? width : PerceptionFramePublisher.Width;
        int bitmapHeight = captureDetail ? height : PerceptionFramePublisher.Height;
        nint screen = GetDC(nint.Zero);
        if (screen == 0) return false;
        nint memory = CreateCompatibleDC(screen);
        nint bitmap = CreateCompatibleBitmap(screen, bitmapWidth, bitmapHeight);
        nint oldBitmap = 0;
        try
        {
            if (bitmap == 0 && captureDetail)
            {
                captureDetail = false;
                bitmapWidth = PerceptionFramePublisher.Width;
                bitmapHeight = PerceptionFramePublisher.Height;
                bitmap = CreateCompatibleBitmap(screen, bitmapWidth, bitmapHeight);
            }
            if (memory == 0 || bitmap == 0) return false;
            oldBitmap = SelectObject(memory, bitmap);
            if (oldBitmap == 0 || oldBitmap == new IntPtr(-1)) return false;
            _ = SetStretchBltMode(memory, 4);
            if (!StretchBlt(memory, 0, 0, bitmapWidth,
                    bitmapHeight, screen, topLeft.X, topLeft.Y, width, height,
                    0x00CC0020)) return false;
            _ = SelectObject(memory, oldBitmap);
            oldBitmap = 0;

            int bufferSize = bitmapWidth * bitmapHeight * 4;
            if (_gdiBgra.Length < bufferSize) _gdiBgra = new byte[bufferSize];
            BitmapInfo info = BitmapInfo.CreateTopDown(bitmapWidth, bitmapHeight);
            if (GetDIBits(screen, bitmap, 0, (uint)bitmapHeight, _gdiBgra, ref info, 0) != bitmapHeight)
                return false;
            CopyGdiPixels(_gdiBgra, bitmapWidth, bitmapHeight, rgb, captureDetail ? detail : null);
            detailValid = captureDetail;
            return true;
        }
        finally
        {
            if (oldBitmap != 0) _ = SelectObject(memory, oldBitmap);
            if (bitmap != 0) _ = DeleteObject(bitmap);
            if (memory != 0) _ = DeleteDC(memory);
            _ = ReleaseDC(nint.Zero, screen);
        }
    }

    internal static bool SupportsGdiDetail(int width, int height) =>
        width is >= MinDetailSourceWidth and <= 3840 && height is >= MinDetailSourceHeight and <= 2160;

    internal static void CopyGdiPixels(byte[] bgra, int width, int height, byte[] rgb, byte[]? detail)
    {
        SampleRgb(bgra, width, height, PerceptionFramePublisher.Width, PerceptionFramePublisher.Height,
            0, 0, PerceptionFramePublisher.Width, PerceptionFramePublisher.Height, rgb);
        if (detail is not null)
            SampleRgb(bgra, width, height, DetailCanvasWidth, DetailCanvasHeight,
                DetailLeft, DetailTop, SignalDetailFrame.Width, SignalDetailFrame.Height, detail);
    }

    private static void SampleRgb(byte[] bgra, int sourceWidth, int sourceHeight, int canvasWidth, int canvasHeight,
        int left, int top, int width, int height, byte[] rgb)
    {
        // Sample the center of each virtual pixel. Precompute X once for these bounded rows.
        Span<int> columns = stackalloc int[width];
        for (int x = 0; x < width; x++)
            columns[x] = (int)((2L * (left + x) + 1) * sourceWidth / (2L * canvasWidth)) * 4;
        for (int y = 0, target = 0; y < height; y++)
        {
            int row = (int)((2L * (top + y) + 1) * sourceHeight / (2L * canvasHeight)) * sourceWidth * 4;
            foreach (int column in columns)
            {
                int source = row + column;
                rgb[target++] = bgra[source + 2];
                rgb[target++] = bgra[source + 1];
                rgb[target++] = bgra[source];
            }
        }
    }

    private static ulong NowNanoseconds()
    {
        long ticks = Stopwatch.GetTimestamp();
        long frequency = Stopwatch.Frequency;
        ulong seconds = (ulong)(ticks / frequency);
        ulong remainder = (ulong)(ticks % frequency);
        return checked(seconds * 1_000_000_000UL + remainder * 1_000_000_000UL / (ulong)frequency);
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _driverAssist.Cancel();
        _timer.Stop();
        _timer.Tick -= Tick;
        if (_source is not null) _source.RemoveHook(WindowHook);
        _inputPipe.Dispose();
        _gameFrameReader.Dispose();
        _publisher.Dispose();
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct RawInputDevice { internal ushort UsagePage; internal ushort Usage; internal uint Flags; internal nint Target; }

    [StructLayout(LayoutKind.Sequential)]
    private struct RawInputHeader { internal uint Type; internal uint Size; internal nint Device; internal nuint WParam; }

    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { internal int Left; internal int Top; internal int Right; internal int Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    private struct Point { internal int X; internal int Y; }

    [StructLayout(LayoutKind.Sequential, Pack = 2)]
    private struct XInputGamepad
    {
        internal ushort Buttons;
        internal byte LeftTrigger;
        internal byte RightTrigger;
        internal short ThumbLX;
        internal short ThumbLY;
        internal short ThumbRX;
        internal short ThumbRY;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct XInputState { internal uint PacketNumber; internal XInputGamepad Gamepad; }

    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapInfoHeader
    {
        internal uint Size;
        internal int Width;
        internal int Height;
        internal ushort Planes;
        internal ushort BitCount;
        internal uint Compression;
        internal uint SizeImage;
        internal int XPelsPerMeter;
        internal int YPelsPerMeter;
        internal uint ClrUsed;
        internal uint ClrImportant;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct BitmapInfo
    {
        internal BitmapInfoHeader Header;
        internal uint Color;

        internal static BitmapInfo CreateTopDown(int width, int height) => new()
        {
            Header = new BitmapInfoHeader
            {
                Size = (uint)Marshal.SizeOf<BitmapInfoHeader>(), Width = width, Height = -height,
                Planes = 1, BitCount = 32, Compression = 0,
                SizeImage = (uint)(width * height * 4)
            }
        };
    }

    [DllImport("user32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool RegisterRawInputDevices([In] RawInputDevice[] devices, uint count, uint size);
    [DllImport("user32.dll", SetLastError = true)]
    private static extern uint GetRawInputData(nint rawInput, uint command, nint data, ref uint size, uint headerSize);
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll", SetLastError = true)] private static extern uint GetWindowThreadProcessId(nint window, out uint processId);
    [DllImport("user32.dll", SetLastError = true)] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool GetClientRect(nint window, out Rect rect);
    [DllImport("user32.dll", SetLastError = true)] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool ClientToScreen(nint window, ref Point point);
    [DllImport("user32.dll")] private static extern nint GetDC(nint window);
    [DllImport("user32.dll")] private static extern int ReleaseDC(nint window, nint dc);
    [DllImport("gdi32.dll", SetLastError = true)] private static extern nint CreateCompatibleDC(nint dc);
    [DllImport("gdi32.dll", SetLastError = true)] private static extern nint CreateCompatibleBitmap(nint dc, int width, int height);
    [DllImport("gdi32.dll", SetLastError = true)] private static extern nint SelectObject(nint dc, nint value);
    [DllImport("gdi32.dll", SetLastError = true)] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool DeleteObject(nint value);
    [DllImport("gdi32.dll", SetLastError = true)] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool DeleteDC(nint dc);
    [DllImport("gdi32.dll", SetLastError = true)] private static extern int SetStretchBltMode(nint dc, int mode);
    [DllImport("gdi32.dll", SetLastError = true)] [return: MarshalAs(UnmanagedType.Bool)] private static extern bool StretchBlt(nint dest, int x, int y, int width, int height, nint source, int sourceX, int sourceY, int sourceWidth, int sourceHeight, uint operation);
    [DllImport("gdi32.dll", SetLastError = true)] private static extern int GetDIBits(nint dc, nint bitmap, uint start, uint lines, [Out] byte[] bits, ref BitmapInfo info, uint usage);
    [DllImport("xinput1_4.dll", EntryPoint = "XInputGetState", ExactSpelling = true)] private static extern uint XInputGetState(uint index, out XInputState state);
}
