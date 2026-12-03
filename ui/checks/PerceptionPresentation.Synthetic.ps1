# Edited by: OpenAI-Codex_resume_ui
# Edited by: OpenAI-Codex_traffic_display
# Edited by: OpenAI-Codex_Responsible: Source_Code
# In-memory checks use the actual presentation and copied-status method bodies.
$ErrorActionPreference = 'Stop'

$uiSource = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../MainWindow.xaml.cs')
$stringsSource = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../Resources/Strings.cs')
[xml]$markup = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../MainWindow.xaml')
[xml]$resources = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../Resources/Strings.resx')
$noticeNode = $resources.SelectSingleNode('/root/data[@name="PerceptionFreshnessUnknown"]/value')
$notice = if ($null -eq $noticeNode) { 'Last reported values; freshness unknown.' } else { $noticeNode.InnerText }

$namespaceManager = [System.Xml.XmlNamespaceManager]::new($markup.NameTable)
$namespaceManager.AddNamespace('p', 'http://schemas.microsoft.com/winfx/2006/xaml/presentation')
$namespaceManager.AddNamespace('x', 'http://schemas.microsoft.com/winfx/2006/xaml')
$frameNode = $markup.SelectSingleNode('//*[@x:Name="FrameCaptureValue"]', $namespaceManager)
$displayNotice = $markup.SelectSingleNode('//p:TextBlock[@Text="{x:Static res:Strings.PerceptionFreshnessUnknown}"]', $namespaceManager)

$apply = [regex]::Match($uiSource, '(?ms)^    private void ApplyPerception\(PerceptionStatus\? status\)\s*\{.*?^    \}')
$copy = [regex]::Match($uiSource, '(?ms)^    private string BuildStatusSnapshot\(\)\s*\{.*?^    \}')
if (-not $apply.Success -or -not $copy.Success) { throw 'Production presentation methods were not found.' }

$syntheticSource = @'
#nullable enable
using System;
using System.Globalization;
public sealed class TextValue { public string Text = ""; }
public sealed class PerceptionStatus {
    public bool FrameValid;
    public double? FrameAgeS;
    public bool GameFocused;
    public bool InputMonitorHealthy;
    public bool ManualInputActive;
    public double? LaneConfidence;
    public bool? FrontClear;
    public bool GameTrafficCaution;
    public string? SignalCaution;
}
public sealed class UiStatus { public double? AgeS; public string State = "fault"; }
public sealed class SyntheticNavigationClock {
    public bool TryGetObservedNow(out ulong nowNs) =>
        throw new InvalidOperationException("Perception fixture must not call the telemetry clock.");
}
public static class Strings {
    public const string NotProvided = "Not provided";
    public const string Available = "Available";
    public const string Unavailable = "Unavailable";
    public const string StatusActive = "Active";
    public const string StatusInactive = "Inactive";
    public const string LaneConfidenceFormat = "{0:F1}%";
    public const string StatusClear = "Clear";
    public const string StatusNotClear = "Not clear";
    public const string StatusNotValidated = "Not validated";
    public const string PerceptionFreshnessUnknown = "Last reported values; freshness unknown.";
    public const string Connection = "Connection", Status = "Status", AutomationState = "Automation state";
    public const string TelemetryAge = "Telemetry age", Speed = "Speed", Kmh = "km/h";
    public const string SpeedLimit = "Speed limit", DistanceRemaining = "Distance remaining";
    public const string FrameCaptureLabel = "Game frame capture", GameFocusLabel = "Game in foreground";
    public const string InputMonitoringLabel = "Physical-input monitoring", ManualInputLabel = "Recent manual input";
    public const string LaneConfidenceLabel = "Prototype lane confidence", FrontObstacleLabel = "Front-obstacle check";
    public const string SignalCautionLabel = "Traffic light";
    public const string TelemetryAgeFormat = "{0:N2} s", OfflineState = "Offline";
}
public sealed class SyntheticWindow {
    private readonly TextValue FrameCaptureValue = new(), GameFocusValue = new();
    private readonly TextValue InputMonitoringValue = new(), ManualInputValue = new();
    private readonly TextValue LaneConfidenceValue = new(), FrontObstacleValue = new(), SignalCautionValue = new();
    private readonly TextValue ConnectionTitle = new(), ConnectionDetail = new(), AutomationStateValue = new();
    private readonly TextValue SpeedValue = new(), SpeedLimitValue = new(), DistanceValue = new();
    private readonly TextValue EtaValue = new();
    private readonly SyntheticNavigationClock _navigationTime = new();
    private bool _statusExpired;
    private UiStatus? _latestStatus;
    public SyntheticWindow() { _latestStatus = null; }
    private static bool IsStatusFresh(UiStatus status) => true;
    // Edited by: OpenAI-Codex_ownership_review
    private static bool HasFreshTelemetry(UiStatus status, ulong nowNs) =>
        throw new InvalidOperationException("Perception fixture must not call telemetry freshness.");
    private static bool IsNavigationSourceOutsideLocalAge(UiStatus status, ulong nowNs) =>
        throw new InvalidOperationException("Perception fixture must not call navigation freshness.");
    private static bool IsWithinLocalSourceAge(UiStatus status, ulong nowNs) =>
        throw new InvalidOperationException("Perception fixture must not call source freshness.");
    private void WithholdStaleTelemetry() =>
        throw new InvalidOperationException("Perception fixture must not modify telemetry.");
    private void ApplyExpiredStatus() { _statusExpired = true; }
    private void RefreshRoadCautions() =>
        throw new InvalidOperationException("Legacy perception fixtures do not carry road warnings.");
    private static string StateDescription(string state) => state;
__APPLY__
__COPY__
    public string[] Show(PerceptionStatus? status) {
        ApplyPerception(status);
        return new[] { FrameCaptureValue.Text, GameFocusValue.Text, InputMonitoringValue.Text,
                       ManualInputValue.Text, LaneConfidenceValue.Text, FrontObstacleValue.Text, SignalCautionValue.Text };
    }
    public string Copy(bool expired) { _statusExpired = expired; return BuildStatusSnapshot(); }
}
public static class SyntheticUiPerceptionCheck {
    private static int passed;
    private static int failed;
    private static void Check(bool value, string message) {
        if (value) { passed++; } else { failed++; Console.WriteLine("FAIL: " + message); }
    }
    public static string Run() {
        var window = new SyntheticWindow();
        var unhealthy = window.Show(new PerceptionStatus {
            FrameValid = true, FrameAgeS = .05, GameFocused = true,
            InputMonitorHealthy = false, ManualInputActive = false });
        Check(unhealthy[3] == Strings.NotProvided, "unhealthy monitor must not report confirmed inactive");
        var unhealthyActive = window.Show(new PerceptionStatus {
            FrameValid = true, FrameAgeS = .05, GameFocused = true,
            InputMonitorHealthy = false, ManualInputActive = true });
        Check(unhealthyActive[3] == Strings.StatusActive,
              "an asserted manual observation remains visible when monitoring is incomplete");
        var background = window.Show(new PerceptionStatus {
            FrameValid = true, FrameAgeS = .05, GameFocused = false,
            InputMonitorHealthy = true, ManualInputActive = false });
        Check(background[3] == Strings.NotProvided,
              "a background window must not report confirmed inactive input");
        var missingAge = window.Show(new PerceptionStatus {
            FrameValid = true, FrameAgeS = null, GameFocused = true,
            InputMonitorHealthy = true, ManualInputActive = false, LaneConfidence = .8, FrontClear = true });
        Check(Array.TrueForAll(missingAge, value => value == Strings.NotProvided),
              "unknown source age must make every perception field unavailable");
        var futureAge = window.Show(new PerceptionStatus {
            FrameValid = true, FrameAgeS = double.NaN, GameFocused = true,
            InputMonitorHealthy = true, ManualInputActive = true });
        Check(Array.TrueForAll(futureAge, value => value == Strings.NotProvided),
              "invalid source age must not present an observed active state");
        foreach (double invalidAge in new[] { -1.0, double.NegativeInfinity, double.PositiveInfinity }) {
            var invalid = window.Show(new PerceptionStatus {
                FrameValid = true, FrameAgeS = invalidAge, GameFocused = true,
                InputMonitorHealthy = true, ManualInputActive = false });
            Check(Array.TrueForAll(invalid, value => value == Strings.NotProvided),
                  "negative or infinite ages must make perception unavailable");
        }
        Check(Array.TrueForAll(window.Show(null), value => value == Strings.NotProvided),
              "a missing perception report must not claim a result");
        var stale = window.Show(new PerceptionStatus {
            FrameValid = true, FrameAgeS = .150000001, GameFocused = true,
            InputMonitorHealthy = true, ManualInputActive = true, FrontClear = true });
        Check(Array.TrueForAll(stale, value => value == Strings.NotProvided),
              "a known stale source must not present old observations");
        var invalidFrame = window.Show(new PerceptionStatus {
            FrameValid = false, FrameAgeS = .05, LaneConfidence = .8, FrontClear = true });
        Check(invalidFrame[4] == Strings.NotProvided && invalidFrame[5] == Strings.NotProvided,
              "an invalid image must not show a lane or clear-road result");
        var exactLimit = window.Show(new PerceptionStatus {
            FrameValid = true, FrameAgeS = .15, GameFocused = true,
            InputMonitorHealthy = true, ManualInputActive = true });
        Check(exactLimit[0] == Strings.Available && exactLimit[3] == Strings.StatusActive,
              "the protocol age boundary remains a historical report");
        var reported = window.Show(new PerceptionStatus {
            FrameValid = true, FrameAgeS = .05, GameFocused = true,
            InputMonitorHealthy = true, ManualInputActive = true, LaneConfidence = .8, FrontClear = true });
        Check(reported[0] == Strings.Available && reported[3] == Strings.StatusActive,
              "known last report should retain its historical values");
        Check(window.Copy(false).Contains(Strings.PerceptionFreshnessUnknown, StringComparison.Ordinal),
              "copied active status must include freshness disclosure");
        Check(window.Copy(true).Contains(Strings.PerceptionFreshnessUnknown, StringComparison.Ordinal),
              "copied expired status must include freshness disclosure");
        if (failed != 0) throw new InvalidOperationException($"{passed} passed, {failed} failed");
        return $"{passed} presentation checks passed";
    }
}
'@
$syntheticSource = $syntheticSource.Replace('__APPLY__', $apply.Value).Replace('__COPY__', $copy.Value)
Add-Type -TypeDefinition $syntheticSource -ErrorAction Stop

$staticFailures = 0
if ($null -eq $noticeNode -or [string]::IsNullOrWhiteSpace($notice)) {
    Write-Output 'FAIL: localized freshness disclosure is missing.'
    $staticFailures++
}
if ($notice -ne 'Last reported values; freshness unknown.') {
    Write-Output 'FAIL: the copied notice differs from the localized disclosure.'
    $staticFailures++
}
if (-not $stringsSource.Contains('PerceptionFreshnessUnknown')) {
    Write-Output 'FAIL: strongly typed freshness resource is missing.'
    $staticFailures++
}
if ($null -eq $displayNotice -or $null -eq $frameNode -or
    -not [object]::ReferenceEquals($displayNotice.ParentNode, $frameNode.ParentNode.ParentNode)) {
    Write-Output 'FAIL: freshness disclosure is not grouped with the visible perception fields.'
    $staticFailures++
}
try { [SyntheticUiPerceptionCheck]::Run() } catch { Write-Output $_.Exception.Message; $staticFailures++ }
if ($staticFailures -ne 0) { throw "Perception presentation checks failed: $staticFailures groups." }
