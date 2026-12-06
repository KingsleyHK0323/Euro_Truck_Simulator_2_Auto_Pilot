// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_setup_response
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex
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
internal enum GameControlSetupDismissal { Skip, Done }

// The prompt is informational and never requests a driving session.
internal sealed class GameControlSetupPrompt
{
    private readonly Func<nint>? _foregroundWindow;
    private nint _checkedWindow;
    private long _gameInstance;
    private long _phaseStarted;
    private long _attemptStartedMs;
    private GameControlMovementSession? _registered;
    private bool _needsNewReading;
    private ulong _attemptNs;
    internal bool TimedOutWaitingForAxes { get; private set; }
    internal GameControlSetupPhase Phase { get; private set; } = GameControlSetupPhase.Ready;

    internal GameControlSetupPrompt(Func<nint>? foregroundWindow = null) => _foregroundWindow = foregroundWindow;

    internal void ObserveGame(long instance)
    {
        if (instance <= 0 || instance == _gameInstance) return;
        _needsNewReading = _gameInstance != 0;
        _gameInstance = instance;
        _registered = null;
        Phase = GameControlSetupPhase.Ready;
    }

    internal bool TryStart(long instance, long now, ulong attemptNs, nint checkedWindow = 0)
    {
        if (instance <= 0 || instance != _gameInstance || Phase == GameControlSetupPhase.Checking)
            return false;
        Phase = GameControlSetupPhase.Checking;
        _phaseStarted = now;
        _attemptStartedMs = now;
        _attemptNs = attemptNs;
        _checkedWindow = checkedWindow;
        return true;
    }

    internal void CheckRegistration(GameControlMovementSession? current)
    {
        if (_registered is null || _registered == current) return;
        _registered = null;
        _needsNewReading = true;
        if (Phase == GameControlSetupPhase.Succeeded) Phase = GameControlSetupPhase.Ready;
    }

    internal void LoseForeground()
    {
        CheckRegistration(null);
        if (Phase == GameControlSetupPhase.Checking)
        {
            _needsNewReading = true;
            Phase = GameControlSetupPhase.Ready;
        }
    }

    internal bool ObserveForegroundChange(nint foreground, uint eventTime, long now)
    {
        // WinEvent supplies the low 32 bits of tick count and may arrive after a new attempt starts.
        long occurred = now - unchecked((uint)now - eventTime);
        if (_checkedWindow == 0 || _checkedWindow == foreground || occurred < _attemptStartedMs ||
            Phase is not (GameControlSetupPhase.Checking or GameControlSetupPhase.Succeeded)) return false;
        LoseForeground();
        return true;
    }

    internal void ObserveStatus(UiStatus? status, Func<ulong> nowNs)
    {
        if (status is not { HasAgreedVersion: true, Control.Connection: "connected", EventIdentity: { } origin })
        {
            CheckRegistration(null);
            if (Phase == GameControlSetupPhase.Checking)
            {
                // A retry can span the service restart it requested. Ignore samples buffered before this boundary.
                try { _attemptNs = Math.Max(_attemptNs, nowNs()); }
                catch (Exception error) when (error is OverflowException or InvalidOperationException)
                {
                    _attemptNs = ulong.MaxValue;
                }
            }
        }
        else if (_registered is { } session && (origin.Epoch != session.Epoch || origin.Generation != session.Generation))
            CheckRegistration(null);
        else if (Phase is GameControlSetupPhase.Checking or GameControlSetupPhase.Succeeded &&
            status.Perception is { GameFocused: false, ObservationTimestampNs: ulong source } &&
            IsNewReading(source) && _checkedWindow != 0 && _foregroundWindow is not null)
        {
            // Capture also reports false when it could not identify a game window.
            ulong now;
            try { now = nowNs(); }
            catch (Exception error) when (error is OverflowException or InvalidOperationException) { return; }
            if (!UiStatusFreshness.HasFreshObservation(status, now)) return;
            nint foreground = _foregroundWindow();
            if (foreground != 0 && foreground != _checkedWindow) LoseForeground();
        }
    }

    internal bool IsNewReading(ulong? source) => _attemptNs != 0 && source > _attemptNs;

    internal bool HasPostStartMovementReadings(UiStatus? status, ulong? completeReading) =>
        IsNewReading(completeReading) && IsNewReading(status?.ControlResponse?.ObservedNs) &&
        IsNewReading(status?.Perception?.ObservationTimestampNs);

    internal GameControlSetupTransition Advance(long now, GameControlMovementSession? connected,
        ulong? completeReadingNs)
    {
        CheckRegistration(connected);
        if (Phase == GameControlSetupPhase.Checking && connected is { } session &&
            MatchesGame(session.GameStartTicks) && (!_needsNewReading || IsNewReading(completeReadingNs)))
        {
            _registered = session;
            _needsNewReading = false;
            Phase = GameControlSetupPhase.Succeeded;
            _phaseStarted = now;
            return GameControlSetupTransition.Connected;
        }
        if (Phase == GameControlSetupPhase.Checking && Elapsed(now, 6000))
        {
            TimedOutWaitingForAxes = connected.HasValue && _needsNewReading;
            Phase = GameControlSetupPhase.Failed;
            _phaseStarted = now;
            return GameControlSetupTransition.TimedOut;
        }
        if (Phase == GameControlSetupPhase.Failed && Elapsed(now, 4500))
            Phase = GameControlSetupPhase.Ready;
        return GameControlSetupTransition.None;
    }

    internal bool TryDismiss(GameControlSetupDismissal selected, Func<bool> refreshCompletion)
    {
        if (Phase != GameControlSetupPhase.Succeeded || _registered is not { } session) return false;
        ulong attempt = _attemptNs;
        bool complete = refreshCompletion();
        if (Phase != GameControlSetupPhase.Succeeded || _registered != session || _attemptNs != attempt ||
            (selected == GameControlSetupDismissal.Done && !complete)) return false;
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
    private readonly GameControlSetupPrompt _setupPrompt = new(GetForegroundWindow);
    private Action? _refreshVisibleGameSetup;

    private void InitializeGameControlSetup()
    {
        var action = new Button { Content = Strings.GameSetupAction, Padding = new Thickness(12, 6, 12, 6) };
        var skip = new Button { Content = Strings.GameSetupSkip, Padding = action.Padding, Visibility = Visibility.Collapsed };
        var done = new Button { Content = Strings.GameSetupFinish, Padding = action.Padding, Visibility = Visibility.Collapsed };
        var confirmation = new TextBlock { Text = Strings.GameSetupRegistered,
            Margin = new Thickness(12, 4, 12, 0), Visibility = Visibility.Collapsed };
        var inputLine = new TextBlock { Text = Strings.GameSetupInputsUnavailable,
            Margin = new Thickness(12, 4, 12, 8) };
        var responseLine = new TextBlock { Margin = new Thickness(12, 0, 12, 8), Visibility = Visibility.Collapsed };
        var progressLine = new TextBlock { Text = Strings.GameSetupMovementUnavailable, MaxWidth = 580,
            TextWrapping = TextWrapping.Wrap, Margin = new Thickness(12, 0, 12, 8), Visibility = Visibility.Collapsed };
        var localLine = new TextBlock { Text = Strings.LocalInputsNoData, MaxWidth = 420,
            TextWrapping = TextWrapping.Wrap, Margin = new Thickness(12, 0, 12, 8) };
        var content = new StackPanel();
        content.Children.Add(action);
        content.Children.Add(skip);
        content.Children.Add(done);
        content.Children.Add(confirmation);
        content.Children.Add(inputLine);
        content.Children.Add(responseLine);
        content.Children.Add(progressLine);
        content.Children.Add(localLine);
        var panel = new Window
        {
            Content = content, ShowActivated = false, ShowInTaskbar = false, Topmost = true,
            SizeToContent = SizeToContent.WidthAndHeight, ResizeMode = ResizeMode.NoResize,
            WindowStyle = WindowStyle.None, Focusable = false
        };
        panel.SourceInitialized += (_, _) =>
            HwndSource.FromHwnd(new WindowInteropHelper(panel).Handle)?.AddHook(KeepGameFocus);
        var prompt = _setupPrompt;
        var inputs = new GameControlInputDisplay();
        var progress = new GameControlMovementProgress();
        nint foregroundHook = 0;
        bool shortcutHeld = false;
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(150) };
        var inputTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(50) };

        void HidePanel()
        {
            progress.Invalidate();
            action.Content = Strings.GameSetupAction;
            action.Visibility = Visibility.Visible;
            skip.Visibility = done.Visibility = Visibility.Collapsed;
            confirmation.Visibility = Visibility.Collapsed;
            inputLine.Text = Strings.GameSetupInputsUnavailable;
            responseLine.Visibility = Visibility.Collapsed;
            progressLine.Text = Strings.GameSetupMovementUnavailable;
            localLine.Text = Strings.LocalInputsNoData;
            if (panel.IsVisible) panel.Hide();
        }

        void LoseGameFocus()
        {
            prompt.LoseForeground();
            HidePanel();
        }

        string TimeoutMessage() => prompt.TimedOutWaitingForAxes ? Strings.GameSetupNoFreshInputs : Strings.GameSetupMissing;

        void ShowProgress(bool available)
        {
            action.Content = prompt.Phase switch
            {
                GameControlSetupPhase.Checking => Strings.GameSetupChecking,
                GameControlSetupPhase.Failed => TimeoutMessage(),
                _ => Strings.GameSetupAction
            };
            bool registered = prompt.Phase == GameControlSetupPhase.Succeeded;
            bool complete = registered && available && progress.Dismissal == GameControlSetupDismissal.Done;
            action.Visibility = registered ? Visibility.Collapsed : Visibility.Visible;
            skip.Visibility = registered && !complete ? Visibility.Visible : Visibility.Collapsed;
            done.Visibility = complete ? Visibility.Visible : Visibility.Collapsed;
            confirmation.Visibility = registered ? Visibility.Visible : Visibility.Collapsed;
            responseLine.Visibility = confirmation.Visibility;
            if (prompt.Phase != GameControlSetupPhase.Succeeded)
            {
                progressLine.Visibility = Visibility.Collapsed;
                return;
            }
            progressLine.Visibility = Visibility.Visible;
            try { responseLine.Text = GameControlInputDisplay.Format(available ? progress.AppliedAxes : null,
                Strings.GameSetupResponseFormat, CultureInfo.CurrentCulture); }
            catch (FormatException) { responseLine.Text = Strings.GameSetupMovementUnavailable; }
            if (!available) { progressLine.Text = Strings.GameSetupMovementUnavailable; return; }
            if (!progress.NeutralCaptured) { progressLine.Text = Strings.GameSetupMovementNeutral; return; }
            string Mark(bool observed) => observed ? Strings.GameSetupMovementObserved : Strings.GameSetupMovementPending;
            try
            {
                string steering = string.Format(CultureInfo.CurrentCulture, Strings.GameSetupMovementSteering,
                    Mark(progress.SteeringLeft), Mark(progress.SteeringLeftReturned),
                    Mark(progress.SteeringRight), Mark(progress.SteeringRightReturned));
                string pedals = string.Format(CultureInfo.CurrentCulture, Strings.GameSetupMovementPedals,
                    Mark(progress.ThrottlePressed), Mark(progress.ThrottleReleased),
                    Mark(progress.BrakePressed), Mark(progress.BrakeReleased));
                progressLine.Text = Strings.GameSetupMovementInstructions + Environment.NewLine + steering +
                    Environment.NewLine + pedals + (progress.Complete ? Environment.NewLine + Strings.GameSetupMovementComplete : "");
            }
            catch (FormatException) { progressLine.Text = Strings.GameSetupMovementUnavailable; }
        }

        bool RefreshGameInputs()
        {
            if (_isClosing || !panel.IsVisible || !prompt.IsVisible(true) ||
                !TryGetSetupGame(out nint gameWindow, out long instance, out uint gamePid) || !prompt.MatchesGame(instance))
            {
                LoseGameFocus();
                return false;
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
            UiPipeClient? service = _service;
            long epoch = _uiEpoch, generation = _uiGeneration, sequence = _uiSequence;
            GameControlSetupPhase phase = prompt.Phase;
            bool StillCurrent() => !_isClosing && panel.IsVisible && prompt.IsVisible(true) &&
                prompt.Phase == phase && prompt.MatchesGame(instance) && GetForegroundWindow() == gameWindow &&
                MatchesSetupProcess(gamePid) &&
                ReferenceEquals(status, _latestStatus) && ReferenceEquals(service, _service) &&
                _uiEpoch == epoch && _uiGeneration == generation && _uiSequence == sequence && !_tokenFault && !_generationClosed &&
                !_statusExpired && _serviceLaunchReady && service is not null && service.IsLive(epoch, generation) &&
                !_navigationTime.ClockFaulted;
            bool live = !_tokenFault && !_generationClosed && !_statusExpired && _serviceLaunchReady &&
                service is not null && service.IsLive(epoch, generation);
            bool bound = UiStatusEventIdentity.Matches(status, epoch, generation, sequence);
            GameControlInputs? projected = inputs.Project(bound ? status : null, nowNs, true, live, clockHealthy);
            if (GetForegroundWindow() != gameWindow)
            {
                LoseGameFocus();
                return false;
            }
            localLine.Text = clockHealthy
                ? _perceptionCapture?.LocalInputs.Describe(gameWindow, nowNs) ?? Strings.LocalInputsNoData
                : Strings.LocalInputsNoData;
            if (!ReferenceEquals(status, _latestStatus) || !ReferenceEquals(service, _service) ||
                _uiEpoch != epoch || _uiGeneration != generation || _uiSequence != sequence || phase != prompt.Phase)
                return false;
            var session = new GameControlMovementSession(epoch, generation, gamePid, instance);
            bool connection = StillCurrent() && bound && status is { HasAgreedVersion: true, Control.Connection: "connected" } &&
                UiStatusFreshness.IsFresh(status, nowNs);
            ulong? completeReading = projected is { Steering: not null, Throttle: not null, Brake: not null }
                ? status?.TelemetrySnapshotTimestampNs : null;
            var transition = prompt.Advance(Environment.TickCount64, connection ? session : null, completeReading);
            phase = prompt.Phase;
            if (transition == GameControlSetupTransition.Connected) AddActivity(Strings.GameSetupRegistered);
            else if (transition == GameControlSetupTransition.TimedOut) AddActivity(TimeoutMessage());
            if (!StillCurrent())
            {
                if (GetForegroundWindow() != gameWindow) { LoseGameFocus(); return false; }
                progress.Invalidate();
                inputLine.Text = Strings.GameSetupInputsUnavailable;
                ShowProgress(false);
                return false;
            }
            try { inputLine.Text = GameControlInputDisplay.Format(projected, Strings.GameSetupInputsFormat,
                CultureInfo.CurrentCulture); }
            catch (FormatException) { inputLine.Text = Strings.GameSetupInputsUnavailable; }
            bool progressAvailable = foregroundHook != 0 && prompt.Phase == GameControlSetupPhase.Succeeded &&
                connection && prompt.HasPostStartMovementReadings(status, completeReading) &&
                UiStatusFreshness.HasFreshFocusedFrame(status, nowNs);
            if (progressAvailable)
                progress.Observe(session, status, projected, nowNs);
            else
                progress.Invalidate();
            progressAvailable = progressAvailable && progress.AppliedAxes is not null;
            ShowProgress(progressAvailable);
            if (!StillCurrent())
            {
                if (GetForegroundWindow() != gameWindow) { LoseGameFocus(); return false; }
                progress.Invalidate();
                inputLine.Text = Strings.GameSetupInputsUnavailable;
                ShowProgress(false);
                return false;
            }
            return progressAvailable && progress.Complete;
        }

        void StartCheck()
        {
            if (_isClosing || _installingConnector || !TryGetSetupGame(out nint hwnd, out long instance, out _)) return;
            ulong attemptNs;
            try { attemptNs = UiPipeClient.QpcNanosecondsValue(); }
            catch (Exception error) when (error is OverflowException or InvalidOperationException)
            {
                _navigationTime.LatchClockFault();
                return;
            }
            if (!prompt.TryStart(instance, Environment.TickCount64, attemptNs, hwnd)) return;
            progress.Invalidate();
            ShowProgress(false);
            if (!HasCurrentGameControlConnection())
                RestartPythonService();
        }

        bool RefreshDismissal()
        {
            if (!TryGetSetupGame(out _, out long instance, out uint pid)) { LoseGameFocus(); return false; }
            var session = new GameControlMovementSession(_uiEpoch, _uiGeneration, pid, instance);
            prompt.CheckRegistration(HasCurrentGameControlConnection() ? session : null);
            return RefreshGameInputs();
        }
        void Dismiss(GameControlSetupDismissal selected)
        {
            if (prompt.TryDismiss(selected, RefreshDismissal)) HidePanel();
        }
        action.Click += (_, _) => StartCheck();
        skip.Click += (_, _) => Dismiss(GameControlSetupDismissal.Skip);
        done.Click += (_, _) => Dismiss(GameControlSetupDismissal.Done);
        timer.Tick += (_, _) =>
        {
            if (_isClosing || !TryGetSetupGame(out nint hwnd, out long instance, out _))
            {
                LoseGameFocus();
                shortcutHeld = false;
                return;
            }
            if (!prompt.MatchesGame(instance)) _perceptionCapture?.LocalInputs.Reset();
            prompt.ObserveGame(instance);
            bool shortcut = (GetAsyncKeyState(0x11) & GetAsyncKeyState(0x10) &
                             GetAsyncKeyState(0x78) & 0x8000) != 0;
            if (shortcut && !shortcutHeld) StartCheck();
            shortcutHeld = shortcut;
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
        _refreshVisibleGameSetup = () => { if (panel.IsVisible) RefreshGameInputs(); };
        inputTimer.Tick += (_, _) => _refreshVisibleGameSetup?.Invoke();
        ForegroundEvent foregroundChanged = (_, _, hwnd, _, _, _, time) =>
        {
            if (!_isClosing && prompt.ObserveForegroundChange(hwnd, time, Environment.TickCount64))
                HidePanel();
        };
        SourceInitialized += (_, _) =>
        {
            const uint EventSystemForeground = 3;
            foregroundHook = SetWinEventHook(EventSystemForeground, EventSystemForeground, 0, foregroundChanged, 0, 0, 0);
            timer.Start();
            inputTimer.Start();
        };
        Closed += (_, _) =>
        {
            timer.Stop();
            inputTimer.Stop();
            _refreshVisibleGameSetup = null;
            if (foregroundHook != 0) UnhookWinEvent(foregroundHook);
            GC.KeepAlive(foregroundChanged);
            panel.Close();
        };
    }

    private bool HasCurrentGameControlConnection()
    {
        UiStatus? status = _latestStatus;
        UiPipeClient? service = _service;
        long epoch = _uiEpoch, generation = _uiGeneration, sequence = _uiSequence;
        if (!UiStatusEventIdentity.Matches(status, epoch, generation, sequence))
            return false;
        bool StillCurrent() => !_isClosing && !_generationClosed && !_tokenFault && !_statusExpired &&
            _serviceLaunchReady && ReferenceEquals(status, _latestStatus) && ReferenceEquals(service, _service) &&
            _uiEpoch == epoch && _uiGeneration == generation && _uiSequence == sequence &&
            service is not null && service.IsLive(epoch, generation) &&
            status is { HasAgreedVersion: true, Control.Connection: "connected" };
        return StillCurrent() && IsStatusFresh(status) && StillCurrent();
    }

    private static nint KeepGameFocus(nint hwnd, int message, nint wParam, nint lParam, ref bool handled)
    {
        if (message != 0x0021) return 0; // WM_MOUSEACTIVATE
        handled = true;
        return 3; // MA_NOACTIVATE: deliver the click without activating the panel.
    }

    private bool MatchesSetupProcess(uint pid) =>
        PerceptionCaptureService.MatchesForegroundProcess(_perceptionCapture?.VerifiedGameProcessId ?? 0, pid);

    private bool TryGetSetupGame(out nint hwnd, out long instance, out uint pid)
    {
        hwnd = GetForegroundWindow();
        instance = 0;
        pid = 0;
        if (hwnd == 0 || string.IsNullOrWhiteSpace(_preferences.GameFolder) ||
            GetWindowThreadProcessId(hwnd, out pid) == 0 || !MatchesSetupProcess(pid))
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
    private delegate void ForegroundEvent(nint hook, uint eventType, nint hwnd, int objectId, int childId, uint thread, uint time);
    [DllImport("user32.dll")] private static extern nint SetWinEventHook(uint first, uint last, nint module,
        ForegroundEvent callback, uint process, uint thread, uint flags);
    [DllImport("user32.dll")] private static extern bool UnhookWinEvent(nint hook);
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(nint hwnd, out uint pid);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] private static extern bool GetWindowRect(nint hwnd, out SetupRect rect);
    [DllImport("user32.dll")] private static extern bool SetWindowPos(nint hwnd, nint after, int x, int y, int w, int h, uint flags);
}
