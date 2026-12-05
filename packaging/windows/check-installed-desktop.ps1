# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_Source_Code
# Edited by: OpenAI-Codex_desktop_review
# Edited by: OpenAI-Codex
param([int]$WindowPid, [long]$WindowStartTicks)

$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:RUNNER_OS -ne 'Windows' -or [string]::IsNullOrWhiteSpace($env:RUNNER_TEMP) -or
    [string]::IsNullOrWhiteSpace($env:ETS2AP_SMOKE_GAME)) {
    throw 'This check requires the isolated GitHub-hosted Windows package job.'
}
if ($PSBoundParameters.ContainsKey('WindowPid') -and $PSVersionTable.PSEdition -eq 'Desktop') {
    # Load inbox cmdlets from the observer's Windows PowerShell installation.
    $env:PSModulePath = [IO.Path]::Combine($PSHOME, 'Modules')
}
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'The desktop connector check requires an already elevated runner.'
}

function Assert-RegularPath([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    while ($null -ne $item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected reparse point: $item" }
        if ($item -is [IO.FileInfo]) { $item = $item.Directory } else { $item = $item.Parent }
    }
}

$tempRoot = [IO.Path]::GetFullPath($env:RUNNER_TEMP).TrimEnd([char[]]@('\', '/'))
$game = [IO.Path]::GetFullPath($env:ETS2AP_SMOKE_GAME).TrimEnd([char[]]@('\', '/'))
$gameName = [IO.Path]::GetFileName($game)
if ([IO.Path]::GetDirectoryName($game) -ine $tempRoot -or
    $gameName -cnotmatch '\AETS2AP-connector-[0-9a-f]{32}\z') {
    throw 'The synthetic game must be the direct runner-temp child from the connector check.'
}
$marker = Join-Path $game '.ets2ap-ci-owned'
$win64 = Join-Path $game 'bin\win_x64'
$plugins = Join-Path $win64 'plugins'
$gameExe = Join-Path $win64 'eurotrucks2.exe'
$active = Join-Path $plugins 'ets2ap_plugin.dll'
$sentinel = Join-Path $plugins 'other-plugin.dll'
$builtDll = Join-Path $PSScriptRoot '..\..\build\native\plugin\Release\ets2ap_plugin.dll'
foreach ($path in @($game, $marker, $win64, $plugins, $gameExe, $sentinel, $builtDll)) {
    Assert-RegularPath $path
}
if ([IO.File]::ReadAllText($marker) -cne $gameName -or
    [BitConverter]::ToString([IO.File]::ReadAllBytes($gameExe)) -cne '4D-5A' -or
    [IO.File]::ReadAllText($sentinel) -cne 'Leave this unrelated plugin alone.' -or
    (Test-Path -LiteralPath $active)) {
    throw 'The synthetic game fixture differs from the expected connector-check state.'
}
$dllHash = (Get-FileHash -LiteralPath $builtDll -Algorithm SHA256).Hash
$sentinelHash = (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash
$disabledBefore = @(Get-ChildItem -LiteralPath $plugins -File -Force -Filter '*-ets2ap_plugin.dll.disabled')
if ($disabledBefore.Count -ne 1 -or
    (Get-FileHash -LiteralPath $disabledBefore[0].FullName -Algorithm SHA256).Hash -ne $dllHash) {
    throw 'The connector-check removal fixture is missing or changed.'
}
Assert-RegularPath $disabledBefore[0].FullName

$root = Join-Path $env:ProgramFiles 'ETS2 Auto Pilot'
$exe = Join-Path $root 'ETS2AP.Ui.exe'
$python = Join-Path $root 'runtime\python.exe'

# Run UI Automation out of process so an unresponsive provider cannot block cleanup.
if ($PSBoundParameters.ContainsKey('WindowPid')) {
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
    $uiaClient = [Windows.Automation.AutomationElement].Assembly.Location
    $uiaTypes = ([Windows.Automation.AutomationElement]::AutomationIdProperty).GetType().Assembly.Location
    Add-Type -ReferencedAssemblies @($uiaClient, $uiaTypes) -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading.Tasks;
using System.Windows.Automation;
public static class ETS2APDesktopAutomation
{
    private delegate bool EnumWindow(IntPtr hwnd, IntPtr state);
    [DllImport("user32.dll")] private static extern bool EnumThreadWindows(uint thread, EnumWindow visit, IntPtr state);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] private static extern IntPtr GetWindow(IntPtr hwnd, uint command);
    [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] private static extern bool IsWindowEnabled(IntPtr hwnd);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetClassName(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int size);
    [DllImport("user32.dll", EntryPoint = "GetWindowLongW")] private static extern int GetWindowLong(IntPtr hwnd, int index);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern IntPtr FindWindowEx(IntPtr parent, IntPtr after, string cls, string title);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, UIntPtr capacity, [Out] StringBuilder text, uint flags, uint timeout, out UIntPtr result);
    [DllImport("user32.dll")] private static extern IntPtr GetDlgItem(IntPtr dialog, int id);
    [DllImport("user32.dll")] private static extern int GetDlgCtrlID(IntPtr child);
    [DllImport("user32.dll")] private static extern bool IsChild(IntPtr parent, IntPtr child);
    [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr parent, EnumWindow visit, IntPtr state);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hwnd);
    [DllImport("user32.dll", EntryPoint = "PostMessageW", SetLastError = true)]
    private static extern bool PostMessage(IntPtr hwnd, uint message, IntPtr wParam, IntPtr lParam);

    public static IntPtr FindConfirmation(IntPtr owner, uint expectedPid, out string stage)
    {
        uint ownerPid;
        uint thread = GetWindowThreadProcessId(owner, out ownerPid);
        if (thread == 0 || ownerPid != expectedPid) throw new InvalidOperationException("Main window identity changed.");
        IntPtr match = IntPtr.Zero;
        string observed = "no visible owned dialog";
        bool ambiguous = false;
        EnumThreadWindows(thread, delegate(IntPtr hwnd, IntPtr unused) {
            uint pid;
            GetWindowThreadProcessId(hwnd, out pid);
            const uint GW_OWNER = 4;
            if (pid != expectedPid || GetWindow(hwnd, GW_OWNER) != owner || !IsWindowVisible(hwnd)) return true;
            observed = "owned window present; dialog class or title unmatched";
            var text = new StringBuilder(256);
            GetClassName(hwnd, text, text.Capacity);
            if (text.ToString() != "#32770") return true;
            GetWindowText(hwnd, text, text.Capacity);
            if (text.ToString() != "Game connector") return true;
            if (match != IntPtr.Zero) ambiguous = true;
            match = hwnd;
            return true;
        }, IntPtr.Zero);
        if (ambiguous) throw new InvalidOperationException("Multiple matching connector dialogs.");
        if (match != IntPtr.Zero && IsWindowEnabled(owner)) {
            stage = "matching dialog present; main window still enabled";
            return IntPtr.Zero;
        }
        stage = match == IntPtr.Zero ? observed : "owned dialog and title verified";
        return match;
    }

    public static string ReadStaticBody(IntPtr dialog)
    {
        var parts = new List<string>();
        IntPtr child = IntPtr.Zero;
        for (int i = 0; i < 8; i++) {
            child = FindWindowEx(dialog, child, "Static", null);
            if (child == IntPtr.Zero) return String.Join(" ", parts);
            if (!IsWindowVisible(child)) continue;
            // Restrict WM_GETTEXT to text styles; an icon Static can return binary data.
            int style = GetWindowLong(child, -16) & 0x1f;
            if (style != 0 && style != 1 && style != 2 && style != 11 && style != 12) continue;
            var text = new StringBuilder(1024);
            UIntPtr copied;
            if (SendMessageTimeout(child, 0x000D, (UIntPtr)text.Capacity, text, 2, 150, out copied) == IntPtr.Zero ||
                copied.ToUInt64() >= (ulong)(text.Capacity - 1)) return null;
            parts.Add(text.ToString());
        }
        return null;
    }
    public static Task Invoke(AutomationElement element)
    {
        return Task.Run(new Action(() => ((InvokePattern)element.GetCurrentPattern(InvokePattern.Pattern)).Invoke()));
    }

    private static int VirtualChoiceId(string id, string name)
    {
        int byId = id == "6" ? 6 : id == "7" ? 7 : 0;
        name = (name ?? "").TrimStart('&');
        int byName = name == "Yes" ? 6 : name == "No" ? 7 : 0;
        int numeric;
        if (byId == 0 && Int32.TryParse(id, out numeric)) return 0;
        if (byId != 0 && byName != 0 && byId != byName)
            throw new InvalidOperationException("Conflicting confirmation button ID and name.");
        return byId != 0 ? byId : byName;
    }

    private static IntPtr ChoiceHandle(IntPtr dialog, int id)
    {
        IntPtr found = GetDlgItem(dialog, id);
        if (found != IntPtr.Zero) return found;
        bool duplicate = false;
        EnumChildWindows(dialog, delegate(IntPtr hwnd, IntPtr unused) {
            if (GetDlgCtrlID(hwnd) == id) {
                duplicate = found != IntPtr.Zero;
                found = hwnd;
            }
            return !duplicate;
        }, IntPtr.Zero);
        if (duplicate) throw new InvalidOperationException("Duplicate nested confirmation ID=" + id);
        return found;
    }

    public static Task ClickConfirmation(IntPtr owner, IntPtr dialog, uint pid, bool yes, out string method)
    {
        int id = yes ? 6 : 7; // Standard MessageBox IDYES and IDNO.
        string stage = "no dialog handle";
        if (dialog == IntPtr.Zero || FindConfirmation(owner, pid, out stage) != dialog)
            throw new InvalidOperationException("Confirmation identity changed: " + stage);
        IntPtr child = ChoiceHandle(dialog, id);
        if (child != IntPtr.Zero) {
            var cls = new StringBuilder(128);
            GetClassName(child, cls, cls.Capacity);
            uint childPid;
            GetWindowThreadProcessId(child, out childPid);
            int actualId = GetDlgCtrlID(child);
            bool enabled = IsWindowEnabled(child), visible = IsWindowVisible(child);
            bool parentMatches = IsChild(dialog, child);
            method = String.Format("native ID={0}, class={1}, enabled={2}, visible={3}, inDialog={4}, PID={5}",
                actualId, cls, enabled, visible, parentMatches, childPid);
            if (actualId != id || !String.Equals(cls.ToString(), "Button", StringComparison.OrdinalIgnoreCase) ||
                !enabled || !visible || !parentMatches || childPid != pid ||
                FindConfirmation(owner, pid, out stage) != dialog || ChoiceHandle(dialog, id) != child)
                throw new InvalidOperationException("Rejected native confirmation button; expected ID=" + id + "; " + method);
            const uint BM_CLICK = 0x00F5;
            if (!PostMessage(child, BM_CLICK, IntPtr.Zero, IntPtr.Zero))
                throw new InvalidOperationException("BM_CLICK failed; Win32 error=" + Marshal.GetLastWin32Error() + "; " + method);
            return Task.FromResult(true);
        }
        if (ChoiceHandle(dialog, yes ? 7 : 6) != IntPtr.Zero)
            throw new InvalidOperationException("Native confirmation button missing; expected ID=" + id + ", opposite button exists.");

        // Some providers expose both buttons as virtual descendants without individual HWNDs.
        var buttons = AutomationElement.FromHandle(dialog).FindAll(TreeScope.Descendants,
            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button));
        var choices = new Dictionary<int, AutomationElement>();
        var details = new List<string>();
        foreach (AutomationElement button in buttons) {
            var info = button.Current;
            if (details.Count < 4 && info.ProcessId == pid) {
                string label = (info.Name ?? "").Replace('\r', ' ').Replace('\n', ' ');
                details.Add(String.Format("id={0}, name={1}, enabled={2}, offscreen={3}, virtual={4}",
                    info.AutomationId, label.Substring(0, Math.Min(40, label.Length)), info.IsEnabled, info.IsOffscreen, info.NativeWindowHandle == 0));
            }
            if (info.ProcessId != pid || info.NativeWindowHandle != 0 || info.IsOffscreen || !info.IsEnabled) continue;
            int key = VirtualChoiceId(info.AutomationId, info.Name);
            if (key == 0) continue;
            if (choices.ContainsKey(key)) throw new InvalidOperationException("Duplicate virtual confirmation ID=" + key);
            choices.Add(key, button);
        }
        if (choices.Count != 2 || FindConfirmation(owner, pid, out stage) != dialog)
            throw new InvalidOperationException(String.Format("Expected native ID={0} missing; scoped UIA buttons={1}, distinct choices={2}: {3}",
                id, buttons.Count, choices.Count, String.Join("; ", details)));
        method = "verified virtual UI Automation button ID=" + id;
        return Invoke(choices[id]);
    }
}
'@
    $ui = [Diagnostics.Process]::GetProcessById($WindowPid)
    if ($ui.StartTime.ToUniversalTime().Ticks -ne $WindowStartTicks -or $ui.MainModule.FileName -ine $exe) {
        throw 'Window process identity changed.'
    }
    $name = [Windows.Automation.AutomationElement]::NameProperty
    function Find-ById($Parent, [string]$Id) {
        $condition = [Windows.Automation.PropertyCondition]::new(
            [Windows.Automation.AutomationElement]::AutomationIdProperty, $Id)
        return $Parent.FindFirst([Windows.Automation.TreeScope]::Descendants, $condition)
    }
    # RecordStatus adds these activity messages only for the negotiated service error code.
    $reported = [Windows.Automation.OrCondition]::new([Windows.Automation.Condition[]]@(
        [Windows.Automation.PropertyCondition]::new($name, 'Service reported: Telemetry is unavailable.')
        [Windows.Automation.PropertyCondition]::new($name, 'Service reported: Game is not running.')
    ))
    $scope = [Windows.Automation.TreeScope]::Descendants
    $stage = 'no main window handle was observed'
    $observed = $false
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 35) {
        $ui.Refresh()
        if ($ui.HasExited) { throw 'Desktop exited before a service response was observed.' }
        if ($ui.MainWindowHandle -ne [IntPtr]::Zero) {
            $stage = 'the main window exists but its UI Automation tree was not available'
            try {
                $window = [Windows.Automation.AutomationElement]::FromHandle($ui.MainWindowHandle)
                if ($window.Current.ProcessId -ne $ui.Id) { throw 'Window belongs to a different process.' }
                $connection = Find-ById $window 'ConnectionTitle'
                $stage = 'the window did not expose the connected status title'
                if ($connection -and $connection.Current.Name -ceq 'Service connected') {
                    $stage = 'the service connected but no explicit no-game or telemetry error was observed'
                    $issue = $window.FindFirst($scope, $reported)
                    $detail = Find-ById $window 'ConnectionDetail'
                    $control = Find-ById $window 'ControlCheck'
                    $overviewTitle = $connection.Current.Name
                    $overviewDetail = if ($detail) { $detail.Current.Name }
                    $overviewControl = if ($control) { $control.Current.Name }
                    if ($issue) { $stage = 'waiting for current Overview service and game control values without a game' }
                    if ($issue -and $overviewTitle -ceq 'Service connected' -and
                        $overviewDetail -cin @('Game is not running.', 'Telemetry is unavailable.') -and
                        $overviewControl -cin @('Native control channel is disconnected.', 'Game executable is not configured.')) {
                        Write-Output "Installed window PID $WindowPid displayed: $($issue.Current.Name)"
                        $observed = $true
                        break
                    }
                }
            } catch [Windows.Automation.ElementNotAvailableException] {
                $stage = 'the UI Automation element became unavailable'
            }
        }
        Start-Sleep -Milliseconds 250
    }
    if (-not $observed) {
        throw "Installed desktop status unverified: $stage (session $($ui.SessionId), interactive=$([Environment]::UserInteractive))."
    }

    function Wait-ById($Parent, [string]$Id) {
        $wait = [Diagnostics.Stopwatch]::StartNew()
        do {
            $element = Find-ById $Parent $Id
            if ($element) { return $element }
            Start-Sleep -Milliseconds 100
        } while ($wait.Elapsed.TotalSeconds -lt 15)
        throw "The installed window did not expose $Id."
    }
    function Wait-EnabledById($Parent, [string]$Id) {
        $wait = [Diagnostics.Stopwatch]::StartNew()
        do {
            $element = Find-ById $Parent $Id
            if ($element -and $element.Current.IsEnabled) { return $element }
            Start-Sleep -Milliseconds 100
        } while ($wait.Elapsed.TotalSeconds -lt 15)
        throw "The installed window did not enable $Id."
    }
    function Invoke-Button($Button) {
        if (-not $Button -or -not $Button.Current.IsEnabled -or $Button.Current.ProcessId -ne $WindowPid) {
            throw 'The expected UI button is unavailable or belongs to another process.'
        }
        return [ETS2APDesktopAutomation]::Invoke($Button)
    }
    function Wait-Invocation($Task, [string]$Stage) {
        $wait = [Diagnostics.Stopwatch]::StartNew()
        do {
            if ($Task.IsCompleted) { $Task.GetAwaiter().GetResult(); return }
            Start-Sleep -Milliseconds 100
        } while ($wait.Elapsed.TotalSeconds -lt 20)
        throw "UI Automation invocation did not complete: $Stage."
    }
    function Wait-Status([string]$Expected) {
        $wait = [Diagnostics.Stopwatch]::StartNew()
        $last = '(not present)'
        do {
            $ui.Refresh()
            if ($ui.HasExited) { throw 'Desktop exited during connector setup.' }
            $element = Find-ById $window 'InstallStatus'
            if ($element) {
                $last = $element.Current.Name
                if ($last -ceq $Expected) { return }
            }
            Start-Sleep -Milliseconds 100
        } while ($wait.Elapsed.TotalSeconds -lt 25)
        throw "Connector UI did not report the expected result; last status: $last"
    }
    function Test-ConfirmationBody([string]$Observed, [string]$Expected) {
        return (($Observed -replace '\s+', ' ').Trim() -ceq $Expected)
    }
    function Wait-ConfirmationDialog($Dispatch, [IntPtr]$Owner) {
        $wait = [Diagnostics.Stopwatch]::StartNew()
        $expected = 'Remove the connector for this app version? Matching official DLLs are moved to disabled backups in the plugins folder. Unrecognized or changed files are left untouched. Windows will request permission to verify and remove the connector.'
        $texts = [Windows.Automation.PropertyCondition]::new(
            [Windows.Automation.AutomationElement]::ControlTypeProperty, [Windows.Automation.ControlType]::Text)
        $stage = 'waiting for dialog'
        $seen = $false
        do {
            $ui.Refresh()
            if ($ui.HasExited) { throw 'Desktop exited before the confirmation was handled.' }
            if ($Dispatch.IsFaulted -or $Dispatch.IsCanceled) {
                throw "Remove button dispatch ended with $($Dispatch.Status): $($Dispatch.Exception)"
            }
            $hwnd = [ETS2APDesktopAutomation]::FindConfirmation($owner, $WindowPid, [ref]$stage)
            if ($hwnd -ne [IntPtr]::Zero) {
                $seen = $true
                try {
                    $dialog = [Windows.Automation.AutomationElement]::FromHandle($hwnd)
                    if ($dialog.Current.ProcessId -ne $WindowPid) { throw 'Confirmation process identity changed.' }
                    $parts = foreach ($part in $dialog.FindAll($scope, $texts)) { $part.Current.Name }
                    $body = $parts -join ' '
                    $source = 'UI Automation Text'
                    if (-not (Test-ConfirmationBody $body $expected)) {
                        $body = [ETS2APDesktopAutomation]::ReadStaticBody($hwnd)
                        $source = 'native Static text'
                    }
                    $stage = "owned dialog and title matched; full body unmatched ($source)"
                    if (Test-ConfirmationBody $body $expected) {
                        Write-Host "Verified owned connector confirmation and full body ($source)."
                        return $hwnd
                    }
                } catch [Windows.Automation.ElementNotAvailableException] {
                    $stage = 'owned dialog or control became unavailable'
                }
            }
            Start-Sleep -Milliseconds 100
        } while ($wait.Elapsed.TotalSeconds -lt 15)
        throw "Connector confirmation timed out: $stage; matching dialog seen=$seen; remove dispatch=$($Dispatch.Status)."
    }
    function Confirm-Removal([bool]$Yes) {
        $owner = [IntPtr]$window.Current.NativeWindowHandle
        $remove = Wait-EnabledById $window 'UninstallConnectorButton'
        $invoke = Invoke-Button $remove
        Write-Host 'Dispatched the installed Remove button; waiting for its owned confirmation.'
        $dialog = Wait-ConfirmationDialog $invoke $owner
        $buttonName = if ($Yes) { 'Yes' } else { 'No' }
        $method = ''
        $confirm = [ETS2APDesktopAutomation]::ClickConfirmation($owner, $dialog, $WindowPid, $Yes, [ref]$method)
        Write-Host "Dispatched $buttonName confirmation using $method."
        $null = Wait-Invocation $confirm "confirmation $buttonName"
        $wait = [Diagnostics.Stopwatch]::StartNew()
        while ([ETS2APDesktopAutomation]::IsWindow($dialog)) {
            if ($ui.HasExited) { throw 'Desktop exited during connector confirmation.' }
            if ($wait.Elapsed.TotalSeconds -ge 15) { throw "Confirmation remained open after $buttonName ($method)." }
            Start-Sleep -Milliseconds 100
        }
        if ($ui.HasExited) { throw 'Desktop exited with the connector confirmation.' }
        Write-Host "Observed $buttonName confirmation close."
        Wait-Invocation $invoke 'remove connector'
    }
    function Assert-InstalledPlugin {
        if (-not (Test-Path -LiteralPath $active -PathType Leaf) -or
            (Get-FileHash -LiteralPath $active -Algorithm SHA256).Hash -ne $dllHash -or
            (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -ne $sentinelHash) {
            throw 'The connector DLL or the unrelated plugin did not match the expected bytes.'
        }
    }
    function Assert-DisabledPlugins([int]$ExpectedCount) {
        $disabled = @(Get-ChildItem -LiteralPath $plugins -File -Force -Filter '*-ets2ap_plugin.dll.disabled')
        if ((Test-Path -LiteralPath $active) -or $disabled.Count -ne $ExpectedCount -or
            (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -ne $sentinelHash) {
            throw 'Desktop removal changed an unrelated plugin or did not disable the connector.'
        }
        foreach ($file in $disabled) {
            Assert-RegularPath $file.FullName
            if ((Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ne $dllHash) {
                throw 'A disabled connector differs from the native build.'
            }
        }
        return $disabled
    }

    $signalValue = Wait-EnabledById $window 'SignalCautionValue'
    $signalLabel = $signalValue.GetCurrentPropertyValue([Windows.Automation.AutomationElement]::LabeledByProperty)
    if ($signalValue.Current.Name -cne 'Not provided' -or
        $signalLabel -isnot [Windows.Automation.AutomationElement] -or $signalLabel.Current.Name -cne 'Traffic light') {
        throw 'The installed dashboard did not expose the traffic-light label and its unknown value.'
    }
    Write-Output 'Installed traffic-light field exposes its label and unknown value without a game.'
    $setup = Wait-EnabledById $window 'SetupNav'
    $navigate = Invoke-Button $setup
    Wait-Invocation $navigate 'open Setup'
    $folder = Wait-ById $window 'GameFolderText'
    $value = $folder.GetCurrentPattern([Windows.Automation.ValuePattern]::Pattern)
    if ($value.Current.Value -ine $game) { throw 'Setup did not load the isolated synthetic game folder.' }
    $setupTitle = Wait-ById $window 'SetupConnectionTitle'
    $setupDetail = Wait-ById $window 'SetupConnectionDetail'
    $setupControl = Wait-ById $window 'SetupControlCheck'
    $matchWait = [Diagnostics.Stopwatch]::StartNew()
    do {
        $actualTitle = $setupTitle.Current.Name
        $actualDetail = $setupDetail.Current.Name
        $actualControl = $setupControl.Current.Name
        if ($actualTitle -ceq $overviewTitle -and $actualDetail -ceq $overviewDetail -and
            $actualControl -ceq $overviewControl) { break }
        if ($matchWait.Elapsed.TotalSeconds -ge 5) {
            throw "Setup connection values [$actualTitle | $actualDetail | $actualControl] differ from Overview [$overviewTitle | $overviewDetail | $overviewControl]."
        }
        Start-Sleep -Milliseconds 100
    } while ($true)
    Write-Output "Installed Setup and Overview agree: $actualTitle | $actualDetail | $actualControl"
    $install = Wait-EnabledById $window 'InstallConnectorButton'
    $installAction = Invoke-Button $install
    Wait-Status 'Connector installed. Your control bindings were not changed.'
    Wait-Invocation $installAction 'install connector'
    Assert-InstalledPlugin

    Confirm-Removal $false
    Assert-InstalledPlugin
    $disabledOnCancel = @(Get-ChildItem -LiteralPath $plugins -File -Force -Filter '*-ets2ap_plugin.dll.disabled')
    if ($disabledOnCancel.Count -ne 1 -or -not (Test-Path -LiteralPath $disabledBefore[0].FullName -PathType Leaf) -or
        (Get-FileHash -LiteralPath $disabledBefore[0].FullName -Algorithm SHA256).Hash -ne $dllHash) {
        throw 'Cancelling removal changed a pre-existing disabled connector.'
    }
    Confirm-Removal $true
    Wait-Status 'Verified connector files were moved to disabled backups in the plugins folder.'
    $firstRemoval = @(Assert-DisabledPlugins 2)
    if (-not (Test-Path -LiteralPath $disabledBefore[0].FullName -PathType Leaf)) {
        throw 'The original disabled connector was not preserved.'
    }

    # The preceding removal message differs from installation success, so the next success cannot be stale.
    $beforeUpdate = Find-ById $window 'InstallStatus'
    if (-not $beforeUpdate -or $beforeUpdate.Current.Name -cne
        'Verified connector files were moved to disabled backups in the plugins folder.') {
        throw 'The update did not begin from the observed removal status.'
    }
    $backupsBeforeUpdate = @(Get-ChildItem -LiteralPath $win64 -Directory -Force -Filter 'ETS2AP_Backups_*')
    if ($backupsBeforeUpdate.Count -ne 1) { throw 'The existing replacement backup was not found.' }
    $oldBytes = [Text.Encoding]::ASCII.GetBytes('MZ-synthetic-ui-update')
    $oldFile = [IO.File]::Open($active, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $oldFile.Write($oldBytes, 0, $oldBytes.Length) } finally { $oldFile.Dispose() }
    $updateAction = Invoke-Button (Wait-EnabledById $window 'InstallConnectorButton')
    Wait-Status 'Connector installed. Your control bindings were not changed.'
    Wait-Invocation $updateAction 'update connector'
    Assert-InstalledPlugin
    $backupsAfterUpdate = @(Get-ChildItem -LiteralPath $win64 -Directory -Force -Filter 'ETS2AP_Backups_*')
    $newBackups = @($backupsAfterUpdate | Where-Object { $_.FullName -ine $backupsBeforeUpdate[0].FullName })
    if ($backupsAfterUpdate.Count -ne 2 -or $newBackups.Count -ne 1) {
        throw 'The Setup update did not create exactly one new replacement backup.'
    }
    $updateBackup = Join-Path $newBackups[0].FullName 'ets2ap_plugin.dll'
    Assert-RegularPath $updateBackup
    if ([BitConverter]::ToString([IO.File]::ReadAllBytes($updateBackup)) -cne [BitConverter]::ToString($oldBytes)) {
        throw 'The Setup update backup differs from the injected synthetic DLL.'
    }

    Confirm-Removal $true
    Wait-Status 'Verified connector files were moved to disabled backups in the plugins folder.'
    $finalRemoval = @(Assert-DisabledPlugins 3)
    foreach ($file in $firstRemoval) {
        if (-not (Test-Path -LiteralPath $file.FullName -PathType Leaf)) {
            throw 'A previous disabled connector was not preserved by the second removal.'
        }
    }
    Write-Output 'Installed Setup buttons installed, updated and removed the matching connector; backups, confirmation and unrelated plugin checks passed.'
    exit 0
}

function Get-BundledChildren([Diagnostics.Process]$Desktop) {
    $filter = "ParentProcessId=$($Desktop.Id) AND Name='python.exe'"
    foreach ($row in (Get-CimInstance Win32_Process -Filter $filter -OperationTimeoutSec 5)) {
        if ($row.ExecutablePath -ine $python) { continue }
        try { $child = [Diagnostics.Process]::GetProcessById($row.ProcessId) }
        catch [ArgumentException] { continue }
        $owned = $false
        try {
            $null = $child.Handle
            if ($child.HasExited) { continue }
            $started = $child.StartTime.ToUniversalTime()
            # Recheck parentage after pinning the handle, including on the orphan cleanup path.
            $confirmed = Get-CimInstance Win32_Process -Filter "$filter AND ProcessId=$($child.Id)" -OperationTimeoutSec 5
            $owned = $null -ne $confirmed -and $confirmed.ExecutablePath -ieq $python -and -not $child.HasExited -and
                $child.MainModule.FileName -ieq $python -and $started -ge $Desktop.StartTime.ToUniversalTime() -and
                (-not $Desktop.HasExited -or $started -le $Desktop.ExitTime.ToUniversalTime())
            if ($owned) { $child }
        } finally {
            if (-not $owned) { $child.Dispose() }
        }
    }
}

function Stop-OwnedProcess([Diagnostics.Process]$Process) {
    if ($Process -and -not $Process.HasExited) {
        try { $Process.Kill() } catch [InvalidOperationException] {
            if (-not $Process.HasExited) { throw }
        }
        if (-not $Process.WaitForExit(5000)) { throw "Cleanup timed out for PID $($Process.Id)." }
    }
}

function Assert-ChildNames([string]$Directory, [string[]]$Expected) {
    Assert-RegularPath $Directory
    $entries = @(Get-ChildItem -LiteralPath $Directory -Force)
    if ($entries.Count -ne $Expected.Count) { throw "Unexpected fixture contents: $Directory" }
    foreach ($entry in $entries) {
        Assert-RegularPath $entry.FullName
        if ($entry.Name -notin $Expected) { throw "Unexpected fixture entry: $($entry.FullName)" }
    }
}

function Remove-VerifiedGameFixture {
    # Recheck the absolute direct-child target and every entry before deleting test-owned files.
    Assert-RegularPath $game
    Assert-RegularPath $marker
    if ([IO.Path]::GetDirectoryName($game) -ine $tempRoot -or
        $gameName -cnotmatch '\AETS2AP-connector-[0-9a-f]{32}\z' -or
        [IO.File]::ReadAllText($marker) -cne $gameName) { throw 'Fixture ownership changed.' }
    $backups = @(Get-ChildItem -LiteralPath $win64 -Directory -Force -Filter 'ETS2AP_Backups_*')
    $disabled = @(Get-ChildItem -LiteralPath $plugins -File -Force -Filter '*-ets2ap_plugin.dll.disabled')
    if ($backups.Count -ne 2 -or $disabled.Count -ne 3) {
        throw 'Fixture backup count or name changed.'
    }
    foreach ($backup in $backups) {
        if ($backup.Name -cnotmatch '\AETS2AP_Backups_[0-9]{8}T[0-9]{9}Z_[0-9a-f]{32}\z') {
            throw 'Fixture backup count or name changed.'
        }
        Assert-ChildNames $backup.FullName @('ets2ap_plugin.dll')
    }
    $backupDlls = @($backups | ForEach-Object { Join-Path $_.FullName 'ets2ap_plugin.dll' })
    Assert-ChildNames $game @('.ets2ap-ci-owned', 'bin')
    Assert-ChildNames (Join-Path $game 'bin') @('win_x64')
    Assert-ChildNames $win64 @('eurotrucks2.exe', 'plugins', $backups[0].Name, $backups[1].Name)
    Assert-ChildNames $plugins @('other-plugin.dll', $disabled[0].Name, $disabled[1].Name, $disabled[2].Name)
    if ([BitConverter]::ToString([IO.File]::ReadAllBytes($gameExe)) -cne '4D-5A' -or
        (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -ne $sentinelHash) {
        throw 'Fixture bytes changed before cleanup.'
    }
    $backupContents = @($backupDlls | ForEach-Object { [IO.File]::ReadAllText($_) })
    if ($backupContents -cnotcontains 'MZ-synthetic-old-connector' -or
        $backupContents -cnotcontains 'MZ-synthetic-ui-update') { throw 'Fixture backup bytes changed before cleanup.' }
    foreach ($file in $disabled) {
        if ($file.Name -cnotmatch '\A\.ets2ap-removed-[0-9a-f]{32}-ets2ap_plugin\.dll\.disabled\z' -or
            (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ne $dllHash) {
            throw 'A disabled fixture connector changed before cleanup.'
        }
    }
    foreach ($file in @($marker, $gameExe, $sentinel) + $backupDlls + @($disabled | ForEach-Object FullName)) {
        [IO.File]::Delete($file)
    }
    foreach ($directory in @($plugins, $backups[0].FullName, $backups[1].FullName, $win64, (Join-Path $game 'bin'), $game)) {
        [IO.Directory]::Delete($directory, $false)
    }
}

$desktop = $null
$service = $null
$observer = $null
$cleanupSafe = $true
$settingsCreated = $false
$settingsHash = $null
$fixtureVerified = $false
$localAppData = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
if ([string]::IsNullOrWhiteSpace($localAppData) -or -not [IO.Path]::IsPathRooted($localAppData)) {
    throw 'Local application data is unavailable.'
}
Assert-RegularPath $localAppData
$settingsDirectory = Join-Path $localAppData 'ETS2AP'
$settingsFile = Join-Path $settingsDirectory 'ui-settings.json'
$failures = [Collections.Generic.List[string]]::new()
try {
    if (Test-Path -LiteralPath $settingsDirectory) {
        throw 'A pre-existing ETS2AP settings directory is not a test fixture; it will not be changed.'
    }
    $null = New-Item -ItemType Directory -Path $settingsDirectory -ErrorAction Stop
    $settingsCreated = $true
    Assert-RegularPath $settingsDirectory
    $json = @{ Theme = 0; GameFolder = $game } | ConvertTo-Json -Compress
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes($json)
    $file = [IO.File]::Open($settingsFile, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $file.Write($bytes, 0, $bytes.Length) } finally { $file.Dispose() }
    $settingsHash = (Get-FileHash -LiteralPath $settingsFile -Algorithm SHA256).Hash

    $desktop = Start-Process -FilePath $exe -WorkingDirectory $root -PassThru
    $null = $desktop.Handle
    Write-Output "Launched $exe (PID $($desktop.Id), session $($desktop.SessionId), interactive=$([Environment]::UserInteractive))."
    $timer = [Diagnostics.Stopwatch]::StartNew()
    do {
        if ($desktop.HasExited) { throw "Installed desktop exited during startup ($($desktop.ExitCode))." }
        $children = @(Get-BundledChildren $desktop)
        if ($children.Count -gt 1) {
            foreach ($child in $children) { $child.Dispose() }
            throw 'Multiple bundled Python children were observed.'
        }
        if ($children.Count -eq 1) { $service = $children[0]; break }
        Start-Sleep -Milliseconds 250
    } while ($timer.Elapsed.TotalSeconds -lt 30)
    if (-not $service) { throw "Desktop PID $($desktop.Id) did not launch its installed runtime: $python" }
    Write-Output "Installed desktop PID $($desktop.Id) launched PID $($service.Id): $python"

    $powershell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $arguments = "-NoProfile -NonInteractive -Mta -File `"$PSCommandPath`" -WindowPid $($desktop.Id) -WindowStartTicks $($desktop.StartTime.ToUniversalTime().Ticks)"
    $observer = Start-Process -FilePath $powershell -ArgumentList $arguments -NoNewWindow -PassThru
    $null = $observer.Handle
    if (-not $observer.WaitForExit(180000)) { throw 'UI Automation observer timed out; installed UI status unverified.' }
    if ($observer.ExitCode -ne 0) { throw "Installed UI status check failed (observer exit $($observer.ExitCode))." }
    $fixtureVerified = $true
    if ($service.HasExited -or $desktop.HasExited) { throw 'Desktop or captured Python exited before shutdown.' }
    $desktop.Refresh()
    if (-not $desktop.CloseMainWindow() -or -not $desktop.WaitForExit(15000)) {
        throw 'Installed desktop did not close normally.'
    }
    if ($desktop.ExitCode -ne 0 -or -not $service.WaitForExit(5000)) {
        throw 'Desktop exit code or bundled Python shutdown check failed.'
    }
    Write-Output "Desktop exited normally and its bundled Python PID $($service.Id) exited."
} catch {
    $failures.Add($_.Exception.Message)
} finally {
    foreach ($process in @($observer, $desktop, $service)) {
        try { Stop-OwnedProcess $process } catch { $cleanupSafe = $false; $failures.Add($_.Exception.Message) }
    }
    if ($desktop) {
        try {
            foreach ($orphan in (Get-BundledChildren $desktop)) {
                $failures.Add("Bundled Python PID $($orphan.Id) survived desktop shutdown.")
                try { Stop-OwnedProcess $orphan } catch { $cleanupSafe = $false; $failures.Add($_.Exception.Message) }
                finally { $orphan.Dispose() }
            }
        } catch { $cleanupSafe = $false; $failures.Add($_.Exception.Message) }
    }
    if ($settingsCreated) {
        try {
            if (-not $cleanupSafe) { throw 'A test process could not be retired; preserving test settings.' }
            Assert-RegularPath $settingsDirectory
            if (Test-Path -LiteralPath $settingsFile) {
                Assert-RegularPath $settingsFile
                if (-not $settingsHash -or (Get-FileHash -LiteralPath $settingsFile -Algorithm SHA256).Hash -ne $settingsHash) {
                    throw 'Test settings changed; preserving them for inspection.'
                }
                [IO.File]::Delete($settingsFile)
            }
            [IO.Directory]::Delete($settingsDirectory, $false)
        } catch { $failures.Add($_.Exception.Message) }
    }
    if ($fixtureVerified) {
        try {
            if (-not $cleanupSafe -or -not $desktop.HasExited -or -not $service.HasExited -or -not $observer.HasExited) {
                throw 'A test process is still running; preserving the synthetic game fixture.'
            }
            Remove-VerifiedGameFixture
        } catch { $failures.Add($_.Exception.Message) }
    }
    foreach ($process in @($observer, $desktop, $service)) {
        if ($process) { $process.Dispose() }
    }
}
if ($failures.Count) { throw ($failures -join ' | ') }
