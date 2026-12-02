// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_Source_Code
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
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
        return GameControlSetupTransition.None;
    }

    internal bool Finish()
    {
        if (Phase != GameControlSetupPhase.Succeeded) return false;
        Phase = GameControlSetupPhase.Hidden;
        return true;
    }

    internal bool MatchesGame(long instance) => instance > 0 && instance == _gameInstance;

    internal bool IsVisible(bool verifiedGameForeground) =>
        verifiedGameForeground && _gameInstance > 0 && Phase != GameControlSetupPhase.Hidden;

    private bool Elapsed(long now, long duration) => now >= _phaseStarted && now - _phaseStarted >= duration;
}

public partial class MainWindow
{
    private void InitializeGameControlSetup()
    {
        var action = new Button { Content = Strings.GameSetupAction, Padding = new Thickness(12, 6, 12, 6) };
        var confirmation = new TextBlock { Text = Strings.GameSetupRegistered,
            Margin = new Thickness(12, 4, 12, 0), Visibility = Visibility.Collapsed };
        var inputLine = new TextBlock { Text = Strings.GameSetupInputsUnavailable,
            Margin = new Thickness(12, 4, 12, 8) };
        var localLine = new TextBlock { Text = Strings.LocalInputsNoData, MaxWidth = 420,
            TextWrapping = TextWrapping.Wrap, Margin = new Thickness(12, 0, 12, 8) };
        var content = new StackPanel();
        content.Children.Add(action);
        content.Children.Add(confirmation);
        content.Children.Add(inputLine);
        content.Children.Add(localLine);
        var panel = new Window
        {
            Content = content, ShowActivated = false, ShowInTaskbar = false, Topmost = true,
            SizeToContent = SizeToContent.WidthAndHeight, ResizeMode = ResizeMode.NoResize,
            WindowStyle = WindowStyle.None, Focusable = false
        };
        panel.SourceInitialized += (_, _) =>
            HwndSource.FromHwnd(new WindowInteropHelper(panel).Handle)?.AddHook(KeepGameFocus);
        var prompt = new GameControlSetupPrompt();
        var inputs = new GameControlInputDisplay();
        bool shortcutHeld = false;
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(150) };
        var inputTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(50) };

        void HidePanel()
        {
            inputLine.Text = Strings.GameSetupInputsUnavailable;
            localLine.Text = Strings.LocalInputsNoData;
            if (panel.IsVisible) panel.Hide();
        }

        void RefreshGameInputs()
        {
            if (_isClosing || !panel.IsVisible || !prompt.IsVisible(true) ||
                !TryGetSetupGame(out nint gameWindow, out long instance) || !prompt.MatchesGame(instance))
            {
                HidePanel();
                return;
            }
            ulong nowNs;
            bool clockHealthy;
            try
            {
                nowNs = UiPipeClient.QpcNanosecondsValue();
                clockHealthy = _navigationTime.ObserveClock(nowNs);
            }
            catch (Exception error) when (error is OverflowException or InvalidOperationException)
            {
                _navigationTime.LatchClockFault();
                nowNs = 0;
                clockHealthy = false;
            }
            UiStatus? status = _latestStatus;
            bool live = !_tokenFault && !_generationClosed && !_statusExpired && _serviceLaunchReady &&
                _service is not null && _service.IsLive(_uiEpoch, _uiGeneration);
            GameControlInputs? projected = inputs.Project(status, nowNs, true, live, clockHealthy);
            if (GetForegroundWindow() != gameWindow)
            {
                HidePanel();
                return;
            }
            localLine.Text = clockHealthy
                ? _perceptionCapture?.LocalInputs.Describe(gameWindow, nowNs) ?? Strings.LocalInputsNoData
                : Strings.LocalInputsNoData;
            if (!ReferenceEquals(status, _latestStatus) ||
                _service is null || !_service.IsLive(_uiEpoch, _uiGeneration) || _navigationTime.ClockFaulted)
            {
                inputLine.Text = Strings.GameSetupInputsUnavailable;
                return;
            }
            try { inputLine.Text = GameControlInputDisplay.Format(projected, Strings.GameSetupInputsFormat,
                CultureInfo.CurrentCulture); }
            catch (FormatException) { inputLine.Text = Strings.GameSetupInputsUnavailable; }
        }

        void StartCheck()
        {
            if (_isClosing || _installingConnector || !TryGetSetupGame(out _, out long instance) ||
                !prompt.TryStart(instance, Environment.TickCount64)) return;
            action.Content = Strings.GameSetupChecking;
            if (!HasCurrentGameControlConnection())
                RestartPythonService();
        }

        action.Click += (_, _) =>
        {
            if (prompt.Finish()) HidePanel();
            else StartCheck();
        };
        timer.Tick += (_, _) =>
        {
            if (_isClosing || !TryGetSetupGame(out nint hwnd, out long instance))
            {
                HidePanel();
                shortcutHeld = false;
                return;
            }
            long now = Environment.TickCount64;
            if (!prompt.MatchesGame(instance)) _perceptionCapture?.LocalInputs.Reset();
            prompt.ObserveGame(instance);
            bool shortcut = (GetAsyncKeyState(0x11) & GetAsyncKeyState(0x10) &
                             GetAsyncKeyState(0x78) & 0x8000) != 0;
            if (shortcut && !shortcutHeld) StartCheck();
            shortcutHeld = shortcut;
            bool connectionCurrent = prompt.Phase is (GameControlSetupPhase.Checking or GameControlSetupPhase.Succeeded) &&
                HasCurrentGameControlConnection();
            GameControlSetupTransition transition = prompt.Advance(now, connectionCurrent);
            if (transition == GameControlSetupTransition.Connected) AddActivity(Strings.GameSetupRegistered);
            else if (transition == GameControlSetupTransition.TimedOut) AddActivity(Strings.GameSetupMissing);
            action.Content = prompt.Phase switch
            {
                GameControlSetupPhase.Checking => Strings.GameSetupChecking,
                GameControlSetupPhase.Failed => Strings.GameSetupMissing,
                GameControlSetupPhase.Succeeded => Strings.GameSetupFinish,
                _ => Strings.GameSetupAction
            };
            confirmation.Visibility = prompt.Phase == GameControlSetupPhase.Succeeded
                ? Visibility.Visible : Visibility.Collapsed;
            confirmation.Text = connectionCurrent ? Strings.GameSetupRegistered : Strings.GameSetupMissing;
            if (!prompt.IsVisible(true) || !GetWindowRect(hwnd, out SetupRect rect))
            {
                HidePanel();
                return;
            }
            if (!panel.IsVisible) panel.Show();
            SetWindowPos(new WindowInteropHelper(panel).Handle, 0, rect.Left + 20, rect.Top + 48,
                         0, 0, 0x0015); // Preserve size, z-order and foreground activation.
            RefreshGameInputs();
        };
        inputTimer.Tick += (_, _) => { if (panel.IsVisible) RefreshGameInputs(); };
        SourceInitialized += (_, _) => { timer.Start(); inputTimer.Start(); };
        Closed += (_, _) => { timer.Stop(); inputTimer.Stop(); panel.Close(); };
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
