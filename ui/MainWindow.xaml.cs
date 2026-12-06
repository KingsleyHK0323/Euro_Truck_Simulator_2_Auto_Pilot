// Edited by: OpenAI-Codex_guard_review
// Edited by: OpenAI-Codex_setup_response
// Edited by: OpenAI-Codex_traffic_display
// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex
// Edited by: OpenAI-Codex_resume_ui
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_ownership_review
// Edited by: OpenAI-Codex_Source_Code
using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Threading;
using ETS2AP.Ui.Resources;
using Microsoft.Win32;

namespace ETS2AP.Ui;

public partial class MainWindow : Window
{
    private readonly UiPreferences _preferences = UiPreferences.Load();
    private readonly NavigationState _navigation = new();
    private readonly NavigationTimeDisplay _navigationTime = new();
    private readonly DispatcherTimer _navigationExpiryTimer = new() { Interval = TimeSpan.FromMilliseconds(50) };
    private readonly CancellationTokenSource _serviceCancellation = new();
    private readonly PythonServiceRestartPolicy _serviceRestartPolicy = new();
    private readonly ObservableCollection<ActivityItem> _activityEntries = new();
    private readonly ObservableCollection<ActivityItem> _recentActivityEntries = new();
    private UiPipeClient? _service;
    private PerceptionCaptureService? _perceptionCapture;
    private Process? _pythonServiceProcess;
    private string? _pythonInstallRoot;
    private string? _uiExecutable;
    private bool _isClosing;
    private bool _installingConnector;
    private bool _perceptionCaptureInitialized;
    private bool _hasObservedServiceConnection;
    private bool _serviceConnected;
    private bool? _lastTelemetryFresh;
    private string? _lastLoggedState;
    private string? _lastLoggedErrorCode;
    private UiStatus? _latestStatus;
    private bool _statusExpired;
    private bool _serviceLaunchReady, _restartInProgress, _startInProgress, _generationClosed, _tokenFault;
    private long _uiEpoch = 1, _uiGeneration, _uiSequence;

    public MainWindow()
    {
        InitializeComponent();
        InitializeGameControlSetup();
        _navigationExpiryTimer.Tick += NavigationExpiryTimer_Tick;
        _navigationExpiryTimer.Tick += StatusExpiryTimer_Tick;
        _navigationExpiryTimer.Tick += DriverAssistTimer_Tick;
        _navigationExpiryTimer.Start();
        ActivityList.ItemsSource = _activityEntries;
        RecentActivityList.ItemsSource = _recentActivityEntries;
        ThemePicker.SelectedIndex = (int)_preferences.Theme;
        GameFolderText.Text = _preferences.GameFolder ?? string.Empty;
        UpdateFolderStatus();
        ThemeManager.Apply(_preferences.Theme);
        ShowPage(UiPage.Overview);
        SystemParameters.StaticPropertyChanged += SystemParameters_StaticPropertyChanged;
        SystemEvents.UserPreferenceChanged += SystemEvents_UserPreferenceChanged;
        Closed += Window_Closed;
        SourceInitialized += Window_SourceInitialized;
        StartServiceConnection();
    }

    private void ShowPage(UiPage page)
    {
        _navigation.Navigate(page);
        OverviewPage.Visibility = _navigation.IsSelected(UiPage.Overview) ? Visibility.Visible : Visibility.Collapsed;
        SetupPage.Visibility = _navigation.IsSelected(UiPage.Setup) ? Visibility.Visible : Visibility.Collapsed;
        SettingsPage.Visibility = _navigation.IsSelected(UiPage.Settings) ? Visibility.Visible : Visibility.Collapsed;
        ActivityPage.Visibility = _navigation.IsSelected(UiPage.Activity) ? Visibility.Visible : Visibility.Collapsed;

        foreach (var (button, buttonPage) in new[]
        {
            (OverviewNav, UiPage.Overview), (SetupNav, UiPage.Setup),
            (SettingsNav, UiPage.Settings), (ActivityNav, UiPage.Activity)
        })
        {
            bool selected = _navigation.IsSelected(buttonPage);
            button.SetResourceReference(BackgroundProperty, selected ? "SelectedBrush" : "NavigationBrush");
            button.SetResourceReference(ForegroundProperty, selected ? "SelectedTextBrush" : "PrimaryTextBrush");
            AutomationProperties.SetItemStatus(button, selected ? Strings.CurrentPage : string.Empty);
        }
        if (!IsLoaded) return;
        PageScroll.ScrollToTop();
        (page switch
        {
            UiPage.Setup => SetupHeading,
            UiPage.Settings => SettingsHeading,
            UiPage.Activity => ActivityHeading,
            _ => OverviewHeading
        }).Focus();
    }

    private void Overview_Click(object sender, RoutedEventArgs e) => ShowPage(UiPage.Overview);
    private void Setup_Click(object sender, RoutedEventArgs e) => ShowPage(UiPage.Setup);
    private void Settings_Click(object sender, RoutedEventArgs e) => ShowPage(UiPage.Settings);
    private void Activity_Click(object sender, RoutedEventArgs e) => ShowPage(UiPage.Activity);

    private void Window_PreviewKeyDown(object sender, KeyEventArgs e)
    {
        UiPage? page = NavigationState.FromShortcut(e.Key, Keyboard.Modifiers);
        if (page is null) return;
        ShowPage(page.Value);
        e.Handled = true;
    }

    private void Window_Activated(object sender, EventArgs e)
    {
        ThemeManager.Apply(_preferences.Theme);
    }

    private void SystemParameters_StaticPropertyChanged(object? sender, PropertyChangedEventArgs e) => QueueThemeUpdate();
    private void SystemEvents_UserPreferenceChanged(object sender, UserPreferenceChangedEventArgs e) => QueueThemeUpdate();

    private void QueueThemeUpdate()
    {
        if (Dispatcher.HasShutdownStarted) return;
        _ = Dispatcher.BeginInvoke(new Action(() => ThemeManager.Apply(_preferences.Theme)));
    }

    private void Window_Closed(object? sender, EventArgs e)
    {
        _isClosing = true;
        _navigationExpiryTimer.Stop();
        _navigationExpiryTimer.Tick -= NavigationExpiryTimer_Tick;
        _navigationExpiryTimer.Tick -= StatusExpiryTimer_Tick;
        _perceptionCapture?.Dispose();
        _perceptionCapture = null;
        _serviceCancellation.Cancel();
        StopPythonService();
        _serviceCancellation.Dispose();
        SystemParameters.StaticPropertyChanged -= SystemParameters_StaticPropertyChanged;
        SystemEvents.UserPreferenceChanged -= SystemEvents_UserPreferenceChanged;
    }

    private void Window_SourceInitialized(object? sender, EventArgs e)
    {
        TrySelectKnownGameFolder();
        _perceptionCaptureInitialized = true;
        RestartPerceptionCapture();
    }

    private void RestartPerceptionCapture()
    {
        _perceptionCapture?.Dispose();
        _perceptionCapture = null;
        if (_isClosing || !_perceptionCaptureInitialized) return;
        try
        {
            _perceptionCapture = new PerceptionCaptureService(this, TrustedControlServerImage());
            _perceptionCapture.Start();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or
            InvalidOperationException or System.ComponentModel.Win32Exception or DllNotFoundException)
        {
            _perceptionCapture?.Dispose();
            _perceptionCapture = null;
        }
    }

    private void Browse_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFolderDialog { Title = Strings.GameFolder };
        if (dialog.ShowDialog(this) != true) return;
        if (!SteamGameLocator.IsGameFolder(dialog.FolderName)) { FolderStatus.Text = Strings.FolderInvalid; return; }
        SetSelectedGameFolder(dialog.FolderName);
    }

    private void SetSelectedGameFolder(string folder)
    {
        bool changed = !string.Equals(_preferences.GameFolder, folder, StringComparison.OrdinalIgnoreCase);
        GameFolderText.Text = folder;
        _preferences.GameFolder = folder;
        _preferences.Save();
        UpdateFolderStatus();
        if (changed)
        {
            RestartPerceptionCapture();
            RestartPythonService();
        }
    }

    private bool EnsureGameFolderSelected()
    {
        if (TrySelectKnownGameFolder()) return true;
        var dialog = new OpenFolderDialog { Title = Strings.GameFolder };
        if (dialog.ShowDialog(this) != true) { InstallStatus.Text = Strings.ConnectorInstallCancelled; return false; }
        if (!SteamGameLocator.IsGameFolder(dialog.FolderName))
        {
            FolderStatus.Text = Strings.FolderInvalid;
            InstallStatus.Text = Strings.FolderInvalid;
            return false;
        }
        SetSelectedGameFolder(dialog.FolderName);
        return true;
    }

    private bool TrySelectKnownGameFolder()
    {
        string? folder = SteamGameLocator.ResolveGameFolder(GameFolderText.Text, SteamGameLocator.FindInstallations);
        if (folder is null) return false;
        if (!string.Equals(GameFolderText.Text, folder, StringComparison.OrdinalIgnoreCase))
            SetSelectedGameFolder(folder);
        return true;
    }

    private async void InstallConnector_Click(object sender, RoutedEventArgs e)
    {
        if (!EnsureGameFolderSelected())
        {
            return;
        }
        string gameFolder = GameFolderText.Text;
        if (ConnectorInstaller.IsGameRunning())
        {
            InstallStatus.Text = Strings.ConnectorGameMustBeClosed;
            return;
        }

        _installingConnector = true;
        InstallConnectorButton.IsEnabled = false;
        UninstallConnectorButton.IsEnabled = false;
        BrowseGameFolderButton.IsEnabled = false;
        InstallProgress.Visibility = Visibility.Visible;
        try
        {
            InstallStatus.Text = Strings.ConnectorInstallElevationPrompt;
            int result = await ConnectorInstaller.LaunchElevatedAsync(gameFolder, _serviceCancellation.Token);
            InstallStatus.Text = result switch
            {
                0 => Strings.ConnectorInstallSuccess,
                InstalledConnectorRepairException.ExitCode => Strings.ConnectorRepairRequired,
                ConnectorInstaller.GameRunningExitCode => Strings.ConnectorGameMustBeClosed,
                _ => Strings.ConnectorInstallFailed
            };
        }
        catch (Win32Exception error) when (error.NativeErrorCode == 1223)
        {
            InstallStatus.Text = Strings.ConnectorInstallCancelled;
        }
        catch (OperationCanceledException)
        {
            InstallStatus.Text = Strings.ConnectorOperationMayContinue;
        }
        catch (Exception error) when (error is HttpRequestException or IOException or UnauthorizedAccessException or
            ArgumentException or CryptographicException or InvalidOperationException or Win32Exception)
        {
            InstallStatus.Text = Strings.ConnectorInstallFailed;
        }
        finally
        {
            _installingConnector = false;
            InstallProgress.Visibility = Visibility.Collapsed;
            UpdateFolderStatus();
        }
    }

    private async void UninstallConnector_Click(object sender, RoutedEventArgs e)
    {
        if (!EnsureGameFolderSelected())
        {
            return;
        }
        if (ConnectorInstaller.IsGameRunning())
        {
            InstallStatus.Text = Strings.ConnectorGameMustBeClosed;
            return;
        }
        if (MessageBox.Show(this, Strings.ConnectorUninstallConfirm, Strings.ConnectorInstallation,
                MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No) != MessageBoxResult.Yes)
            return;

        _installingConnector = true;
        InstallConnectorButton.IsEnabled = false;
        UninstallConnectorButton.IsEnabled = false;
        BrowseGameFolderButton.IsEnabled = false;
        InstallProgress.Visibility = Visibility.Visible;
        try
        {
            InstallStatus.Text = Strings.ConnectorUninstallWorking;
            int result = await ConnectorUninstaller.LaunchElevatedAsync(GameFolderText.Text, _serviceCancellation.Token);
            InstallStatus.Text = result switch
            {
                0 => Strings.ConnectorUninstallSuccess,
                InstalledConnectorRepairException.ExitCode => Strings.ConnectorRepairRequired,
                ConnectorInstaller.GameRunningExitCode => Strings.ConnectorGameMustBeClosed,
                ConnectorUninstaller.UnverifiedFilesExitCode => Strings.ConnectorUninstallUnverified,
                ConnectorUninstaller.NothingInstalledExitCode => Strings.ConnectorUninstallAbsent,
                ConnectorUninstaller.IncompleteRollbackExitCode => Strings.ConnectorUninstallPartial,
                _ => Strings.ConnectorUninstallFailed
            };
        }
        catch (Win32Exception error) when (error.NativeErrorCode == 1223)
        {
            InstallStatus.Text = Strings.ConnectorInstallCancelled;
        }
        catch (OperationCanceledException)
        {
            InstallStatus.Text = Strings.ConnectorOperationMayContinue;
        }
        catch (Exception error) when (error is HttpRequestException or IOException or UnauthorizedAccessException or
            ArgumentException or CryptographicException or InvalidOperationException or Win32Exception)
        {
            InstallStatus.Text = Strings.ConnectorUninstallFailed;
        }
        finally
        {
            _installingConnector = false;
            InstallProgress.Visibility = Visibility.Collapsed;
            UpdateFolderStatus();
        }
    }

    private void UpdateFolderStatus()
    {
        BrowseGameFolderButton.IsEnabled = !_installingConnector;
        if (string.IsNullOrWhiteSpace(GameFolderText.Text))
        {
            FolderStatus.Text = Strings.NoFolderSelected;
            InstallConnectorButton.IsEnabled = !_installingConnector;
            UninstallConnectorButton.IsEnabled = !_installingConnector;
            return;
        }
        FolderStatus.Text = SteamGameLocator.IsGameFolder(GameFolderText.Text) ? Strings.FolderAccepted : Strings.FolderInvalid;
        InstallConnectorButton.IsEnabled = !_installingConnector;
        UninstallConnectorButton.IsEnabled = !_installingConnector;
    }

    private void ThemePicker_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!IsLoaded || ThemePicker.SelectedIndex < 0) return;
        _preferences.Theme = (ThemeChoice)ThemePicker.SelectedIndex;
        ThemeManager.Apply(_preferences.Theme);
        _preferences.Save();
    }

    private void CopyStatus_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            Clipboard.SetText(BuildStatusSnapshot());
            CopyFeedback.Text = Strings.StatusCopied;
        }
        catch (ExternalException)
        {
            CopyFeedback.Text = Strings.StatusCopyFailed;
        }
    }

    private string BuildStatusSnapshot()
    {
        if (_latestStatus is UiStatus currentStatus && !_statusExpired)
        {
            if (!IsStatusFresh(currentStatus))
                ApplyExpiredStatus();
            else if (!_navigationTime.TryGetObservedNow(out ulong observedNowNs))
            {
                EtaValue.Text = Strings.Unavailable;
                WithholdStaleTelemetry();
            }
            else if (!HasFreshTelemetry(currentStatus, observedNowNs))
            {
                if (IsNavigationSourceOutsideLocalAge(currentStatus, observedNowNs))
                    EtaValue.Text = Strings.Unavailable;
                WithholdStaleTelemetry();
            }
            RefreshRoadCautions();
        }
        if (_statusExpired)
            return string.Join(Environment.NewLine, new[]
            {
                $"{Strings.Connection}: {ConnectionTitle.Text}",
                $"{Strings.Status}: {ConnectionDetail.Text}",
                $"{Strings.AutomationState}: {AutomationStateValue.Text}",
                $"{Strings.TelemetryAge}: {Strings.NotProvided}",
                $"{Strings.Speed}: {SpeedValue.Text} {Strings.Kmh}",
                $"{Strings.SpeedLimit}: {SpeedLimitValue.Text} {Strings.Kmh}",
                $"{Strings.DistanceRemaining}: {DistanceValue.Text}",
                Strings.PerceptionFreshnessUnknown,
                $"{Strings.FrameCaptureLabel}: {FrameCaptureValue.Text}",
                $"{Strings.GameFocusLabel}: {GameFocusValue.Text}",
                $"{Strings.InputMonitoringLabel}: {InputMonitoringValue.Text}",
                $"{Strings.ManualInputLabel}: {ManualInputValue.Text}",
                $"{Strings.LaneConfidenceLabel}: {LaneConfidenceValue.Text}",
                $"{Strings.FrontObstacleLabel}: {FrontObstacleValue.Text}",
                $"{Strings.SignalCautionLabel}: {Strings.NotProvided}"
            });
        UiStatus? status = _latestStatus;
        string age = status is not null && _navigationTime.TryGetObservedNow(out ulong copyNowNs) &&
            IsWithinLocalSourceAge(status, copyNowNs) && status.AgeS is double seconds
            ? string.Format(CultureInfo.CurrentCulture, Strings.TelemetryAgeFormat, seconds)
            : Strings.NotProvided;
        return string.Join(Environment.NewLine, new[]
        {
            $"{Strings.Connection}: {ConnectionTitle.Text}",
            $"{Strings.Status}: {ConnectionDetail.Text}",
            $"{Strings.AutomationState}: {AutomationStateValue.Text}",
            $"{Strings.TelemetryAge}: {age}",
            $"{Strings.Speed}: {SpeedValue.Text} {Strings.Kmh}",
            $"{Strings.SpeedLimit}: {SpeedLimitValue.Text} {Strings.Kmh}",
            $"{Strings.DistanceRemaining}: {DistanceValue.Text}",
            Strings.PerceptionFreshnessUnknown,
            $"{Strings.FrameCaptureLabel}: {FrameCaptureValue.Text}",
            $"{Strings.GameFocusLabel}: {GameFocusValue.Text}",
            $"{Strings.InputMonitoringLabel}: {InputMonitoringValue.Text}",
            $"{Strings.ManualInputLabel}: {ManualInputValue.Text}",
            $"{Strings.LaneConfidenceLabel}: {LaneConfidenceValue.Text}",
            $"{Strings.FrontObstacleLabel}: {FrontObstacleValue.Text}",
            $"{Strings.SignalCautionLabel}: {SignalCautionValue.Text}"
        });
    }

    private bool InvalidateServiceEpoch(bool clearDisplay = true)
    {
        if (_service is null) { if (clearDisplay) ApplyStatus(null); return false; }
        if (!_service.TryAdvanceEpoch(out long next))
        {
            _tokenFault = true;
            if (clearDisplay) ApplyStatus(null);
            return false;
        }
        _uiEpoch = next;
        _uiGeneration = 0;
        _uiSequence = 0;
        _generationClosed = false;
        if (clearDisplay) ApplyStatus(null);
        return true;
    }

    private void OnEvent(UiPipeClient sender, PipeEvent e)
    {
        if (_isClosing || !ReferenceEquals(sender, _service)) return;
        if (sender.IsTokenFaulted || e.Kind == PipeEventKind.TokenFault) { _tokenFault = true; ApplyStatus(null); return; }
        if (!_serviceLaunchReady) return;
        if (_tokenFault || e.Epoch != _uiEpoch || e.Generation <= 0 || e.Sequence <= 0) return;
        if (e.Generation < _uiGeneration || (e.Generation == _uiGeneration && e.Sequence <= _uiSequence)) return;
        bool next = e.Generation > _uiGeneration;
        if (next)
        {
            _uiGeneration = e.Generation;
            _uiSequence = 0;
            _generationClosed = false;
            ApplyStatus(null);
            if (_isClosing || !ReferenceEquals(sender, _service) || sender.IsTokenFaulted || _tokenFault ||
                !_serviceLaunchReady || e.Epoch != _uiEpoch || e.Generation != _uiGeneration ||
                e.Sequence <= _uiSequence || _generationClosed) return;
        }
        if (!next && e.Kind == PipeEventKind.Starting) { _uiSequence = e.Sequence; return; }
        if (_generationClosed && e.Kind == PipeEventKind.Status) return;
        _uiSequence = e.Sequence;
        if (e.Kind == PipeEventKind.Disconnected) { _generationClosed = true; ApplyStatus(null); }
        else if (e.Kind == PipeEventKind.Status)
        {
            if (e.Status is null) { _generationClosed = true; ApplyStatus(null); }
            else ApplyStatus(e.Status);
        }
    }

    private void StartServiceConnection()
    {
        if (_service is not null) return;
        string installRoot = Path.GetFullPath(AppContext.BaseDirectory);
        string? uiExecutable = Environment.ProcessPath;
        if (uiExecutable is null || !PythonServiceLauncher.IsAvailable(installRoot, uiExecutable))
        {
            ApplyStatus(null);
            return;
        }

        _pythonInstallRoot = installRoot;
        _uiExecutable = Path.GetFullPath(uiExecutable);
        try
        {
            UiPipeClient client = new(PythonServiceLauncher.RuntimePath(installRoot));
            _service = client;
            client.StatusChanged += e =>
            {
                if (!Dispatcher.HasShutdownStarted)
                    _ = Dispatcher.BeginInvoke(new Action(() => OnEvent(client, e)));
            };
            _ = client.RunAsync(_serviceCancellation.Token);
            StartPythonService();
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or ArgumentException or
            InvalidOperationException or System.ComponentModel.Win32Exception or System.Security.SecurityException)
        {
            StopPythonService();
            ApplyStatus(null);
        }
    }

    private void StartPythonService()
    {
        if (_isClosing || _pythonInstallRoot is null || _uiExecutable is null || _startInProgress ||
            _pythonServiceProcess is not null) return;
        _startInProgress = true;
        try
        {
            _serviceLaunchReady = false;
            if (!InvalidateServiceEpoch()) return;
            Process? process = null;
            try
            {
                process = new Process
                {
                    StartInfo = PythonServiceLauncher.CreateStartInfo(
                        _pythonInstallRoot, _uiExecutable, TrustedControlServerImage()),
                    EnableRaisingEvents = true
                };
                process.Exited += PythonServiceProcess_Exited;
                _pythonServiceProcess = process;
                if (process.Start())
                {
                    if (!ReferenceEquals(_pythonServiceProcess, process)) return;
                    if (!InvalidateServiceEpoch(clearDisplay: false)) { StopPythonService(); return; }
                    _serviceLaunchReady = true;
                    return;
                }
                _pythonServiceProcess = null;
                process.Exited -= PythonServiceProcess_Exited;
                process.Dispose();
                ApplyStatus(null);
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or ArgumentException or
                InvalidOperationException or System.ComponentModel.Win32Exception or System.Security.SecurityException)
            {
                if (process is not null)
                {
                    _pythonServiceProcess = null;
                    process.Exited -= PythonServiceProcess_Exited;
                    process.Dispose();
                }
                ApplyStatus(null);
            }
        }
        finally
        {
            _startInProgress = false;
        }
    }

    private void RestartPythonService()
    {
        if (_isClosing || _pythonInstallRoot is null || _uiExecutable is null || _restartInProgress) return;
        _restartInProgress = true;
        try
        {
            _serviceLaunchReady = false;
            bool usable = InvalidateServiceEpoch();
            StopPythonService();
            if (usable) StartPythonService();
        }
        finally { _restartInProgress = false; }
    }

    private string? TrustedControlServerImage()
    {
        string? gameFolder = _preferences.GameFolder;
        if (string.IsNullOrWhiteSpace(gameFolder)) return null;
        try
        {
            string image = Path.GetFullPath(Path.Combine(
                gameFolder, "bin", "win_x64", "eurotrucks2.exe"));
            return File.Exists(image) ? image : null;
        }
        catch (Exception error) when (error is ArgumentException or IOException or
            UnauthorizedAccessException or NotSupportedException)
        {
            return null;
        }
    }

    private void PythonServiceProcess_Exited(object? sender, EventArgs e)
    {
        if (sender is not Process process || Dispatcher.HasShutdownStarted) return;
        try
        {
            _ = Dispatcher.BeginInvoke(new Action(() => HandlePythonServiceExit(process)));
        }
        catch (InvalidOperationException)
        {
            process.Dispose();
        }
    }

    private void HandlePythonServiceExit(Process process)
    {
        if (!ReferenceEquals(_pythonServiceProcess, process))
        {
            process.Dispose();
            return;
        }

        _pythonServiceProcess = null;
        process.Exited -= PythonServiceProcess_Exited;
        process.Dispose();
        _serviceLaunchReady = false;
        if (!InvalidateServiceEpoch()) return;
        if (!_isClosing && _serviceRestartPolicy.TryConsumeRestart())
            StartPythonService();
    }

    private void StopPythonService()
    {
        Process? process = _pythonServiceProcess;
        _pythonServiceProcess = null;
        if (process is null) return;
        process.Exited -= PythonServiceProcess_Exited;
        try
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                _ = process.WaitForExit(2000);
            }
        }
        catch (Exception error) when (error is InvalidOperationException or System.ComponentModel.Win32Exception or
            NotSupportedException)
        {
        }
        finally
        {
            process.Dispose();
        }
    }

    private static bool IsWithinLocalSourceAge(UiStatus status, ulong nowNs) =>
        status.HasAgreedVersion &&
        PassesSourceAndStatusGuard(status) &&
        UiStatusFreshness.IsFresh(status, nowNs) &&
        status.TelemetrySnapshotTimestampNs is ulong source &&
        source <= nowNs && nowNs - source <= 250_000_000UL;
    private static bool HasFreshTelemetry(UiStatus status, ulong nowNs) =>
        IsWithinLocalSourceAge(status, nowNs) &&
        status.AgeS is <= 0.25 && status.SpeedMps is not null;
    private static bool IsNavigationSourceOutsideLocalAge(UiStatus status, ulong nowNs) =>
        status.TelemetrySnapshotTimestampNs is ulong source && source != 0 &&
        status.NavigationTimeSampleTimestampNs == source &&
        (source > nowNs || nowNs - source > 250_000_000UL);
    private void WithholdStaleTelemetry()
    {
        if (_statusExpired || _latestStatus is not UiStatus status) return;
        if (SpeedValue.Text != "--") SpeedValue.Text = "--";
        if (SpeedLimitValue.Text != "--") SpeedLimitValue.Text = "--";
        if (DistanceValue.Text != "--") DistanceValue.Text = "--";
        string game = status.HasAgreedVersion && status.ErrorCode == "GAME_NOT_RUNNING"
            ? Strings.Unavailable : Strings.Pending;
        string connector = status.HasAgreedVersion &&
            status.ErrorCode is ("TELEMETRY_UNAVAILABLE" or "TELEMETRY_STALE")
            ? Strings.Unavailable : Strings.Pending;
        if (GameCheck.Text != game) GameCheck.Text = game;
        if (ConnectorCheck.Text != connector) ConnectorCheck.Text = connector;
        if (_lastTelemetryFresh == true)
        {
            _lastTelemetryFresh = false;
            try
            {
                AddActivity(Strings.ActivityTelemetryUnavailable);
                AnnounceActivityUpdate();
            }
            catch (FormatException)
            {
            }
        }
    }

    // Edited by: OpenAI-Codex_ownership_review
    internal static bool PassesSourceAndStatusGuard(UiStatus status) =>
        status.TelemetrySnapshotTimestampNs is ulong source && source != 0 &&
        status.TimestampNs != 0 && source <= status.TimestampNs &&
        (status.NavigationTimeSampleTimestampNs is not ulong navigation || navigation == source) &&
        status.ErrorCode is not ("TELEMETRY_UNAVAILABLE" or "TELEMETRY_STALE" or "GAME_NOT_RUNNING");

    private void RequestDisengage(object sender, RoutedEventArgs args)
    {
        _perceptionCapture?.CancelDriverAssist();
        _service?.CancelPendingEngage();
        if (!_isClosing && !_generationClosed && !_tokenFault)
            _service?.RequestDisengage(_uiEpoch, _uiGeneration);
    }

    private void RequestDriverAssist(object sender, RoutedEventArgs args)
    {
        if (!TryDriverAssistClock(out ulong nowNs) || !DriverAssistServiceAvailable(nowNs)) return;
        _ = _perceptionCapture?.ArmDriverAssist(nowNs, _uiEpoch, _uiGeneration);
        UpdateDriverAssistDisplay(nowNs);
    }

    private void DriverAssistTimer_Tick(object? sender, EventArgs args)
    {
        if (_isClosing) return;
        if (!TryDriverAssistClock(out ulong nowNs))
        {
            _perceptionCapture?.DriverAssistClockFault();
            _service?.CancelPendingEngage();
            EngageButton.IsEnabled = false;
            DriverAssistStatus.Text = Strings.DriverAssistUnavailable;
            return;
        }
        if (!DriverAssistServiceAvailable(nowNs))
        {
            _perceptionCapture?.CancelDriverAssist();
            _service?.CancelPendingEngage();
            UpdateDriverAssistDisplay(nowNs);
            return;
        }

        PerceptionCaptureService? capture = _perceptionCapture;
        UiPipeClient? service = _service;
        UiStatus? status = _latestStatus;
        if (capture is null || service is null || status is null)
        {
            service?.CancelPendingEngage();
            EngageButton.IsEnabled = false;
            DriverAssistStatus.Text = Strings.DriverAssistUnavailable;
            return;
        }
        DriverAssistStage stage = capture.DriverAssistStage(nowNs, _uiEpoch, _uiGeneration);
        if (stage == DriverAssistStage.WaitingForReady && DriverAssistReportReady(status, nowNs, false) &&
            capture.TakeDriverAssistRequest(nowNs, _uiEpoch, _uiGeneration, out ulong deadline) &&
            !service.RequestEngage(_uiEpoch, _uiGeneration, status.Revision, nowNs, deadline))
            capture.CancelDriverAssist();
        else if (stage == DriverAssistStage.WaitingForConfirmation &&
            DriverAssistReportReady(status, nowNs, true))
            _ = capture.ConfirmDriverAssist(nowNs, _uiEpoch, _uiGeneration);
        else if (stage == DriverAssistStage.Engaged && !DriverAssistReportReady(status, nowNs, true))
            capture.CancelDriverAssist();

        stage = capture.DriverAssistStage(nowNs, _uiEpoch, _uiGeneration);
        if (stage == DriverAssistStage.Idle) service.CancelPendingEngage();
        UpdateDriverAssistDisplay(nowNs);
    }

    private bool TryDriverAssistClock(out ulong nowNs)
    {
        nowNs = 0;
        try { nowNs = UiPipeClient.QpcNanosecondsValue(); }
        catch (Exception error) when (error is OverflowException or InvalidOperationException)
        {
            _navigationTime.LatchClockFault();
            _perceptionCapture?.DriverAssistClockFault();
            _service?.CancelPendingEngage();
            return false;
        }
        if (_navigationTime.ObserveClock(nowNs)) return true;
        _perceptionCapture?.DriverAssistClockFault();
        _service?.CancelPendingEngage();
        return false;
    }

    private bool DriverAssistServiceAvailable(ulong nowNs) =>
        !_isClosing && !_tokenFault && !_generationClosed && !_statusExpired &&
        !_navigationTime.ClockFaulted && _serviceLaunchReady &&
        _service is not null && _service.IsLive(_uiEpoch, _uiGeneration) &&
        _latestStatus is UiStatus status && status.HasAgreedVersion && status.Perception?.SignalCaution is null &&
        status.MessageVersion == "1.3" && UiStatusFreshness.IsFresh(status, nowNs);

    internal static bool DriverAssistReportReady(UiStatus status, ulong nowNs, bool engaged)
    {
        if (!status.HasAgreedVersion || status.MessageVersion != "1.3" ||
            status.State != (engaged ? "engaged" : "ready") || status.ErrorCode is not null ||
            !PassesSourceAndStatusGuard(status) || !UiStatusFreshness.HasFreshTelemetrySample(status, nowNs) ||
            !UiStatusFreshness.HasFreshFocusedFrame(status, nowNs) ||
            status.SpeedMps is not double speed || !double.IsFinite(speed) || speed < 0 ||
            status.SpeedLimitMps is not double limit || !double.IsFinite(limit) || limit <= 0)
            return false;
        return status.Control is { Connection: "connected", Reason: "none" } control &&
            control.State == (engaged ? "engaged" : "disengaged") &&
            status.Perception is { InputMonitorHealthy: true, ManualInputActive: false,
                FrontClear: true, GameTrafficCaution: false, SignalCaution: null, LaneConfidence: >= 0.70 and <= 1.0 };
    }

    private void UpdateDriverAssistDisplay(ulong nowNs)
    {
        PerceptionCaptureService? capture = _perceptionCapture;
        bool serviceAvailable = DriverAssistServiceAvailable(nowNs);
        DriverAssistStage stage = capture?.DriverAssistStage(nowNs, _uiEpoch, _uiGeneration) ?? DriverAssistStage.Idle;
        bool canArm = serviceAvailable && capture is not null && capture.CanArmDriverAssist(nowNs);
        EngageButton.IsEnabled = canArm;
        DriverAssistStatus.Text = stage switch
        {
            DriverAssistStage.WaitingForGame => Strings.DriverAssistWaitingForGame,
            DriverAssistStage.WaitingForReady => Strings.DriverAssistWaitingForReady,
            DriverAssistStage.WaitingForConfirmation => Strings.DriverAssistWaitingForConfirmation,
            DriverAssistStage.Engaged => Strings.DriverAssistEngaged,
            _ when _latestStatus?.Perception?.SignalCaution is not null => Strings.DriverAssistSignalBlocked,
            _ => canArm ? Strings.DriverAssistReady : Strings.DriverAssistUnavailable
        };
    }

    private void ApplyStatus(UiStatus? status)
    {
        _setupPrompt.ObserveStatus(status, UiPipeClient.QpcNanosecondsValue);
        DisengageButton.IsEnabled = status is not null && !_isClosing && !_generationClosed && !_tokenFault;
        if (status is not null && !IsStatusFresh(status))
        {
            _latestStatus = status;
            _navigationTime.SetStatus(null);
            RefreshNavigationTime();
            ApplyExpiredStatus();
            return;
        }
        _statusExpired = false;
        _latestStatus = status;
        _navigationTime.SetStatus(status is { HasAgreedVersion: true } ? status : null);
        RefreshNavigationTime();
        if (status is not null && _navigationTime.ClockFaulted)
        {
            ApplyExpiredStatus();
            return;
        }
        _refreshVisibleGameSetup?.Invoke();
        if (status is null)
        {
            RecordStatus(null, telemetryFresh: false);
            ConnectionTitle.Text = Strings.NotConnected;
            UpdateConnectionDetail(Strings.NotConnectedDetail);
            SpeedValue.Text = SpeedLimitValue.Text = DistanceValue.Text = "--";
            ApplyPerception(null);
            GameCheck.Text = ConnectorCheck.Text = Strings.Pending;
            ControlCheck.Text = Strings.NotProvided;
            AutomationStateValue.Text = Strings.OfflineState;
            return;
        }

        if (!status.HasAgreedVersion)
        {
            RecordStatus(status, telemetryFresh: false);
            ConnectionTitle.Text = Strings.ServiceConnected;
            string reportedIssue = status.ErrorCode is null ? Strings.NotProvided : ErrorDescription(status.ErrorCode);
            UpdateConnectionDetail(string.Format(CultureInfo.CurrentCulture,
                Strings.ProtocolUnverifiedReportFormat, StateDescription(status.State), reportedIssue));
            SpeedValue.Text = SpeedLimitValue.Text = DistanceValue.Text = "--";
            ApplyPerception(null);
            GameCheck.Text = ConnectorCheck.Text = Strings.Pending;
            ControlCheck.Text = Strings.NotProvided;
            AutomationStateValue.Text = Strings.NotProvided;
            return;
        }
        ConnectionTitle.Text = Strings.ServiceConnected;
        bool signalWarning = status.Perception?.SignalCaution is not null;
        if (signalWarning)
        {
            _perceptionCapture?.CancelDriverAssist();
            _service?.CancelPendingEngage();
            EngageButton.IsEnabled = false;
            DriverAssistStatus.Text = Strings.DriverAssistSignalBlocked;
        }
        ApplyPerception(status.Perception);
        string automation = signalWarning && status.State is ("ready" or "engaged")
            ? Strings.Unavailable : StateDescription(status.State);
        AutomationStateValue.Text = automation;
        bool sourceAccepted = PassesSourceAndStatusGuard(status);
        bool clockKnown = _navigationTime.TryGetObservedNow(out ulong nowNs);
        bool fresh = clockKnown && HasFreshTelemetry(status, nowNs);
        RecordStatus(status, fresh);
        string? errorCode = status.ErrorCode;
        if (errorCode is null && !fresh)
            errorCode = !sourceAccepted || !clockKnown || status.AgeS is null || status.SpeedMps is null
                ? "TELEMETRY_UNAVAILABLE"
                : "TELEMETRY_STALE";
        UpdateConnectionDetail(errorCode is null
            ? automation
            : ErrorDescription(errorCode));
        SpeedValue.Text = fresh ? FormatKmh(status.SpeedMps) : "--";
        SpeedLimitValue.Text = fresh ? FormatKmh(status.SpeedLimitMps) : "--";
        DistanceValue.Text = fresh && status.DistanceM is double distance
            ? string.Format(CultureInfo.CurrentCulture, Strings.DistanceKmFormat, distance / 1000.0)
            : "--";
        GameCheck.Text = status.ErrorCode == "GAME_NOT_RUNNING"
            ? Strings.Unavailable
            : fresh ? Strings.Available : Strings.Pending;
        ConnectorCheck.Text = fresh
            ? Strings.Available
            : status.ErrorCode is "TELEMETRY_UNAVAILABLE" or "TELEMETRY_STALE"
                ? Strings.Unavailable
                : Strings.Pending;
        ControlCheck.Text = DescribeNativeControlStatus(status.Control);
    }

    private void NavigationExpiryTimer_Tick(object? sender, EventArgs e)
    {
        RefreshNavigationTime();
        RefreshRoadCautions();
    }

    private void StatusExpiryTimer_Tick(object? sender, EventArgs e)
    {
        if (_service is { IsTokenFaulted: true })
        {
            if (!_tokenFault) { _tokenFault = true; ApplyStatus(null); }
            return;
        }
        if (_latestStatus is UiStatus status && !_statusExpired && !IsStatusFresh(status))
            ApplyExpiredStatus();
    }

    private bool IsStatusFresh(UiStatus status)
    {
        ulong nowNs;
        try
        {
            nowNs = UiPipeClient.QpcNanosecondsValue();
        }
        catch (Exception error) when (error is OverflowException or InvalidOperationException)
        {
            _navigationTime.LatchClockFault();
            EtaValue.Text = Strings.Unavailable;
            return false;
        }
        if (!_navigationTime.ObserveClock(nowNs))
        {
            EtaValue.Text = Strings.Unavailable;
            return false;
        }
        return UiStatusFreshness.IsFresh(status, nowNs);
    }

    private void ApplyExpiredStatus()
    {
        _setupPrompt.ObserveStatus(null, UiPipeClient.QpcNanosecondsValue);
        ConnectionTitle.Text = Strings.ServiceConnected;
        if (_statusExpired)
        {
            if (_navigationTime.ClockFaulted)
                UpdateConnectionDetail(Strings.Unavailable);
            return;
        }
        _statusExpired = true;
        _refreshVisibleGameSetup?.Invoke();
        if (!_hasObservedServiceConnection || !_serviceConnected)
            AddActivity(Strings.ActivityServiceConnected);
        _hasObservedServiceConnection = true;
        _serviceConnected = true;
        if (_lastTelemetryFresh != false)
            AddActivity(Strings.ActivityTelemetryUnavailable);
        _lastTelemetryFresh = false;
        AnnounceActivityUpdate();
        UpdateConnectionDetail(_navigationTime.ClockFaulted ? Strings.Unavailable : Strings.ErrorStaleStatus);
        SpeedValue.Text = SpeedLimitValue.Text = DistanceValue.Text = "--";
        EtaValue.Text = Strings.Unavailable;
        ApplyPerception(null);
        GameCheck.Text = ConnectorCheck.Text = Strings.Pending;
        ControlCheck.Text = Strings.NotProvided;
        AutomationStateValue.Text = Strings.Unavailable;
    }

    private void RefreshNavigationTime()
    {
        ulong nowNs;
        try
        {
            nowNs = UiPipeClient.QpcNanosecondsValue();
        }
        catch (Exception error) when (error is OverflowException or InvalidOperationException)
        {
            _navigationTime.LatchClockFault();
            EtaValue.Text = Strings.Unavailable;
            if (_latestStatus is not null) UpdateConnectionDetail(Strings.Unavailable);
            WithholdStaleTelemetry();
            return;
        }
        if (!_navigationTime.ObserveClock(nowNs))
        {
            EtaValue.Text = Strings.Unavailable;
            if (_latestStatus is not null) UpdateConnectionDetail(Strings.Unavailable);
            WithholdStaleTelemetry();
            return;
        }
        if (_statusExpired)
        {
            EtaValue.Text = Strings.Unavailable;
            return;
        }
        if (_latestStatus is UiStatus current && !HasFreshTelemetry(current, nowNs))
            WithholdStaleTelemetry();
        try
        {
            EtaValue.Text = _navigationTime.Render(nowNs,
                Strings.NavigationTimeFormat, CultureInfo.CurrentCulture) ?? Strings.Unavailable;
        }
        catch (Exception error) when (error is OverflowException or InvalidOperationException or FormatException)
        {
            EtaValue.Text = Strings.Unavailable;
        }
    }

    private void RefreshRoadCautions()
    {
        if (_statusExpired || _latestStatus is not UiStatus status ||
            status.Perception is not { } perception ||
            (!perception.GameTrafficCaution && perception.SignalCaution is null))
            return;
        bool freshFrame = false;
        bool paired = false;
        if (status.HasAgreedVersion && status.MessageVersion == "1.3" &&
            status.ErrorCode != "GAME_NOT_RUNNING" && _navigationTime.TryGetObservedNow(out ulong nowNs) &&
            UiStatusFreshness.HasFreshFocusedFrame(status, nowNs))
        {
            freshFrame = true;
            paired = PassesSourceAndStatusGuard(status) && UiStatusFreshness.HasFreshTelemetrySample(status, nowNs) &&
                status.TelemetrySnapshotTimestampNs is ulong snapshot && perception.ObservationTimestampNs is ulong frame &&
                Math.Max(snapshot, frame) - Math.Min(snapshot, frame) <= 50_000_000UL;
        }
        if (perception.GameTrafficCaution)
        {
            string obstacle = perception.FrontClear switch
            {
                false when paired => Strings.GameAndImageObstacle,
                _ when paired => Strings.GameTrafficVehicle,
                false when freshFrame => Strings.StatusNotClear,
                _ => Strings.NotProvided
            };
            if (FrontObstacleValue.Text != obstacle) FrontObstacleValue.Text = obstacle;
        }
        string signal = perception.SignalCaution switch
        {
            "both" when paired => Strings.SignalCautionBoth,
            "game" when paired => Strings.SignalCautionGame,
            "image" or "both" when freshFrame => Strings.SignalCautionImage,
            _ => Strings.NotProvided
        };
        if (SignalCautionValue.Text != signal) SignalCautionValue.Text = signal;
    }

    private static string DescribeNativeControlStatus(NativeControlStatus? status)
    {
        if (status is null) return Strings.NotProvided;
        if (status.Connection == "not_configured") return Strings.ControlLinkNotConfigured;
        if (status.Connection == "disconnected") return Strings.ControlLinkDisconnected;

        string nativeState = status.State switch
        {
            "disengaged" => Strings.NativeControlDisengaged,
            "engaged" => Strings.NativeControlEngaged,
            "manual_override_latched" => Strings.NativeControlManualOverride,
            "timeout" => Strings.NativeControlTimeout,
            "rejected" => Strings.NativeControlRejected,
            _ => Strings.NotProvided
        };
        if (status.Reason == "none")
            return string.Format(CultureInfo.CurrentCulture,
                Strings.ControlLinkConnectedStateFormat, nativeState);

        string nativeReason = status.Reason switch
        {
            "manual_input" => Strings.NativeReasonManualInput,
            "command_timeout" => Strings.NativeReasonCommandTimeout,
            "malformed_packet" => Strings.NativeReasonMalformedPacket,
            "version_mismatch" => Strings.NativeReasonVersionMismatch,
            "client_disconnected" => Strings.NativeReasonClientDisconnected,
            "telemetry_unavailable" => Strings.NativeReasonTelemetryUnavailable,
            _ => Strings.NotProvided
        };
        return string.Format(CultureInfo.CurrentCulture,
            Strings.ControlLinkConnectedStateReasonFormat, nativeState, nativeReason);
    }

    private void ApplyPerception(PerceptionStatus? status)
    {
        // UI protocol v1 does not carry a source timestamp for these diagnostics.
        if (status is not null && (status.FrameAgeS is not double age ||
            !double.IsFinite(age) || age < 0 || age > 0.15))
            status = null;
        FrameCaptureValue.Text = status is null ? Strings.NotProvided
            : status.FrameValid ? Strings.Available : Strings.Unavailable;
        GameFocusValue.Text = status is null ? Strings.NotProvided
            : status.GameFocused ? Strings.Available : Strings.Unavailable;
        InputMonitoringValue.Text = status is null ? Strings.NotProvided
            : status.InputMonitorHealthy ? Strings.Available : Strings.Unavailable;
        ManualInputValue.Text = status is null ? Strings.NotProvided
            : status.ManualInputActive ? Strings.StatusActive : Strings.StatusInactive;
        LaneConfidenceValue.Text = status?.LaneConfidence is double confidence
            ? string.Format(CultureInfo.CurrentCulture, Strings.LaneConfidenceFormat,
                confidence * 100.0)
            : Strings.NotProvided;
        if (status?.GameTrafficCaution is not true)
            FrontObstacleValue.Text = status?.FrontClear switch
            {
                true when status.SignalCaution is null => Strings.StatusClear,
                false => Strings.StatusNotClear,
                _ => Strings.StatusNotValidated
            };
        if (status is { FrameValid: true } && (status.GameTrafficCaution || status.SignalCaution is not null))
            RefreshRoadCautions();
        else
            SignalCautionValue.Text = Strings.NotProvided;
        if (status is null || !status.FrameValid)
        {
            LaneConfidenceValue.Text = Strings.NotProvided;
            FrontObstacleValue.Text = Strings.NotProvided;
        }
        if (status is { InputMonitorHealthy: false, ManualInputActive: false })
            ManualInputValue.Text = Strings.NotProvided;
        if (status is { GameFocused: false, ManualInputActive: false })
            ManualInputValue.Text = Strings.NotProvided;
    }

    private void RecordStatus(UiStatus? status, bool telemetryFresh)
    {
        bool connected = status is not null;
        if (connected && (!_hasObservedServiceConnection || !_serviceConnected))
            AddActivity(Strings.ActivityServiceConnected);
        else if (!connected && _hasObservedServiceConnection && _serviceConnected)
            AddActivity(Strings.ActivityServiceDisconnected);
        _hasObservedServiceConnection = true;
        _serviceConnected = connected;

        if (status is null)
        {
            _lastTelemetryFresh = false;
            _lastLoggedState = null;
            _lastLoggedErrorCode = null;
            AnnounceActivityUpdate();
            return;
        }

        if (!status.HasAgreedVersion)
        {
            if (_lastTelemetryFresh != false)
                AddActivity(Strings.ActivityTelemetryUnavailable);
            _lastTelemetryFresh = false;
            _lastLoggedState = null;
            _lastLoggedErrorCode = null;
            AnnounceActivityUpdate();
            return;
        }
        if (_lastTelemetryFresh != telemetryFresh)
            AddActivity(telemetryFresh ? Strings.ActivityTelemetryAvailable : Strings.ActivityTelemetryUnavailable);
        _lastTelemetryFresh = telemetryFresh;

        if (!string.Equals(_lastLoggedState, status.State, StringComparison.Ordinal))
            AddActivity(string.Format(CultureInfo.CurrentCulture, Strings.ActivityStateChangedFormat,
                StateDescription(status.State)));
        _lastLoggedState = status.State;

        if (!string.IsNullOrEmpty(status.ErrorCode) &&
            !string.Equals(_lastLoggedErrorCode, status.ErrorCode, StringComparison.Ordinal))
            AddActivity(string.Format(CultureInfo.CurrentCulture, Strings.ActivityIssueFormat,
                ErrorDescription(status.ErrorCode)));
        _lastLoggedErrorCode = status.ErrorCode;
        AnnounceActivityUpdate();
    }

    private void AddActivity(string message)
    {
        var entry = new ActivityItem(DateTime.Now.ToString("t", CultureInfo.CurrentCulture), message);
        _activityEntries.Insert(0, entry);
        _recentActivityEntries.Insert(0, entry);
        while (_activityEntries.Count > 50) _activityEntries.RemoveAt(_activityEntries.Count - 1);
        while (_recentActivityEntries.Count > 3) _recentActivityEntries.RemoveAt(_recentActivityEntries.Count - 1);
        ActivityEmpty.Visibility = Visibility.Collapsed;
        RecentActivityEmpty.Visibility = Visibility.Collapsed;
    }

    private void AnnounceActivityUpdate()
    {
        ItemsControl? liveRegion = _navigation.IsSelected(UiPage.Activity)
            ? ActivityList
            : _navigation.IsSelected(UiPage.Overview) ? RecentActivityList : null;
        if (liveRegion is null) return;
        var peer = UIElementAutomationPeer.FromElement(liveRegion)
            ?? UIElementAutomationPeer.CreatePeerForElement(liveRegion);
        peer?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
    }

    private static string FormatKmh(double? speedMps) =>
        speedMps is double speed &&
        double.IsFinite(speed) && speed >= 0 &&
        double.IsFinite(speed * 3.6)
            ? Math.Round(speed * 3.6, MidpointRounding.AwayFromZero)
                .ToString("N0", CultureInfo.CurrentCulture)
            : "--";

    private void UpdateConnectionDetail(string detail)
    {
        if (ConnectionDetail.Text == detail) return;
        ConnectionDetail.Text = detail;
        var peer = UIElementAutomationPeer.FromElement(ConnectionDetail)
            ?? UIElementAutomationPeer.CreatePeerForElement(ConnectionDetail);
        peer?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);
    }

    private static string ErrorDescription(string? code) => code switch
    {
        "GAME_NOT_RUNNING" => Strings.ErrorGameNotRunning,
        "TELEMETRY_UNAVAILABLE" => Strings.ErrorTelemetryUnavailable,
        "TELEMETRY_STALE" => Strings.ErrorTelemetryStale,
        "CONTROL_UNAVAILABLE" => Strings.ErrorControlUnavailable,
        "MANUAL_OVERRIDE" => Strings.ErrorManualOverride,
        "COMMAND_TIMEOUT" => Strings.ErrorCommandTimeout,
        "INVALID_CONFIG" => Strings.ErrorInvalidConfig,
        "UNSUPPORTED_VERSION" => Strings.ErrorUnsupportedVersion,
        "MALFORMED_MESSAGE" => Strings.ErrorMalformedMessage,
        "STALE_STATUS" => Strings.ErrorStaleStatus,
        "INTERNAL_ERROR" => Strings.ErrorInternalError,
        _ => Strings.ServiceStatusUnknown
    };

    private static string StateDescription(string state) => state switch
    {
        "ready" => Strings.StateReady,
        "engaged" => Strings.StateEngaged,
        "manual_override" => Strings.StateManualOverride,
        "fault" => Strings.StateFault,
        _ => Strings.ServiceStatusUnknown
    };
}

// Edited by: OpenAI-Codex_Responsible: Source_Code
internal sealed record ActivityItem(string Time, string Message);
