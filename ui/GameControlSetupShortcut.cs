// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Threading;
using ETS2AP.Ui.Resources;

namespace ETS2AP.Ui;

internal enum GameControlSetupPhase { Ready, Checking, Failed, Succeeded, Hidden }
internal enum GameControlSetupTransition { None, Connected, TimedOut }

// The prompt is informational and never requests a driving session.
internal sealed class GameControlSetupPrompt
{
    private long _gameInstance;
    private long _phaseStarted;
    internal GameControlSetupPhase Phase { get; private set; } = GameControlSetupPhase.Ready;

    internal void ObserveGame(long instance)
    {
        if (instance <= 0 || instance == _gameInstance) return;
        _gameInstance = instance;
        Phase = GameControlSetupPhase.Ready;
    }

    internal bool TryStart(long instance, long now)
    {
        if (instance <= 0 || instance != _gameInstance || Phase == GameControlSetupPhase.Checking)
            return false;
        Phase = GameControlSetupPhase.Checking;
        _phaseStarted = now;
        return true;
    }

    internal GameControlSetupTransition Advance(long now, bool connected)
    {
        if (Phase == GameControlSetupPhase.Checking && connected)
        {
            Phase = GameControlSetupPhase.Succeeded;
            _phaseStarted = now;
            return GameControlSetupTransition.Connected;
        }
        if (Phase == GameControlSetupPhase.Checking && Elapsed(now, 6000))
        {
            Phase = GameControlSetupPhase.Failed;
            _phaseStarted = now;
            return GameControlSetupTransition.TimedOut;
        }
        if (Phase == GameControlSetupPhase.Failed && Elapsed(now, 4500))
            Phase = GameControlSetupPhase.Ready;
        else if (Phase == GameControlSetupPhase.Succeeded && Elapsed(now, 3500))
            Phase = GameControlSetupPhase.Hidden;
        return GameControlSetupTransition.None;
    }

    internal bool IsVisible(bool verifiedGameForeground) =>
        verifiedGameForeground && _gameInstance > 0 && Phase != GameControlSetupPhase.Hidden;

    private bool Elapsed(long now, long duration) => now >= _phaseStarted && now - _phaseStarted >= duration;
}

public partial class MainWindow
{
    private void InitializeGameControlSetup()
    {
        var action = new Button { Content = Strings.GameSetupAction, Padding = new Thickness(12, 6, 12, 6) };
        var panel = new Window
        {
            Content = action, ShowActivated = false, ShowInTaskbar = false, Topmost = true,
            SizeToContent = SizeToContent.WidthAndHeight, ResizeMode = ResizeMode.NoResize,
            WindowStyle = WindowStyle.None, Focusable = false
        };
        panel.SourceInitialized += (_, _) =>
            HwndSource.FromHwnd(new WindowInteropHelper(panel).Handle)?.AddHook(KeepGameFocus);
        var prompt = new GameControlSetupPrompt();
        bool shortcutHeld = false;
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(150) };

        void StartCheck()
        {
            if (_isClosing || _installingConnector || !TryGetSetupGame(out _, out long instance) ||
                !prompt.TryStart(instance, Environment.TickCount64)) return;
            action.Content = Strings.GameSetupChecking;
            if (!HasCurrentGameControlConnection())
                RestartPythonService();
        }

        action.Click += (_, _) => StartCheck();
        timer.Tick += (_, _) =>
        {
            if (_isClosing || !TryGetSetupGame(out nint hwnd, out long instance))
            {
                if (panel.IsVisible) panel.Hide();
                shortcutHeld = false;
                return;
            }
            long now = Environment.TickCount64;
            prompt.ObserveGame(instance);
            bool shortcut = (GetAsyncKeyState(0x11) & GetAsyncKeyState(0x10) &
                             GetAsyncKeyState(0x78) & 0x8000) != 0;
            if (shortcut && !shortcutHeld) StartCheck();
            shortcutHeld = shortcut;
            GameControlSetupTransition transition = prompt.Advance(now,
                prompt.Phase == GameControlSetupPhase.Checking && HasCurrentGameControlConnection());
            if (transition == GameControlSetupTransition.Connected) AddActivity(Strings.GameSetupRegistered);
            else if (transition == GameControlSetupTransition.TimedOut) AddActivity(Strings.GameSetupMissing);
            action.Content = prompt.Phase switch
            {
                GameControlSetupPhase.Checking => Strings.GameSetupChecking,
                GameControlSetupPhase.Failed => Strings.GameSetupMissing,
                GameControlSetupPhase.Succeeded => Strings.GameSetupRegistered,
                _ => Strings.GameSetupAction
            };
            if (!prompt.IsVisible(true) || !GetWindowRect(hwnd, out SetupRect rect))
            {
                if (panel.IsVisible) panel.Hide();
                return;
            }
            if (!panel.IsVisible) panel.Show();
            SetWindowPos(new WindowInteropHelper(panel).Handle, 0, rect.Left + 20, rect.Top + 48,
                         0, 0, 0x0015); // Preserve size, z-order and foreground activation.
        };
        SourceInitialized += (_, _) => timer.Start();
        Closed += (_, _) => { timer.Stop(); panel.Close(); };
    }

    private bool HasCurrentGameControlConnection() =>
        !_generationClosed && !_tokenFault && !_statusExpired &&
        _latestStatus is { HasAgreedVersion: true, Control.Connection: "connected" } status &&
        IsStatusFresh(status);

    private static nint KeepGameFocus(nint hwnd, int message, nint wParam, nint lParam, ref bool handled)
    {
        if (message != 0x0021) return 0; // WM_MOUSEACTIVATE
        handled = true;
        return 3; // MA_NOACTIVATE: deliver the click without activating the panel.
    }

    private bool TryGetSetupGame(out nint hwnd, out long instance)
    {
        hwnd = GetForegroundWindow();
        instance = 0;
        if (hwnd == 0 || string.IsNullOrWhiteSpace(_preferences.GameFolder) ||
            GetWindowThreadProcessId(hwnd, out uint pid) == 0 || pid == 0 || pid > int.MaxValue)
            return false;
        try
        {
            using var process = Process.GetProcessById((int)pid);
            if (!string.Equals(process.ProcessName, "eurotrucks2", StringComparison.OrdinalIgnoreCase))
                return false;
            string expected = Path.GetFullPath(Path.Combine(_preferences.GameFolder, "bin", "win_x64", "eurotrucks2.exe"));
            if (!string.Equals(process.MainModule?.FileName, expected, StringComparison.OrdinalIgnoreCase))
                return false;
            instance = process.StartTime.ToUniversalTime().Ticks;
            return true;
        }
        catch (Exception error) when (error is ArgumentException or Win32Exception or
            InvalidOperationException or IOException or UnauthorizedAccessException or NotSupportedException)
        {
            return false;
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct SetupRect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(nint hwnd, out uint pid);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(nint hwnd, out SetupRect rect);
    [DllImport("user32.dll")] private static extern bool SetWindowPos(nint hwnd, nint after, int x, int y, int w, int h, uint flags);
}
