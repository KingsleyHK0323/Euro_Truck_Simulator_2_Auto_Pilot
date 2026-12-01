# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_Source_Code
param([int]$WindowPid, [long]$WindowStartTicks)

$ErrorActionPreference = 'Stop'
$root = Join-Path $env:ProgramFiles 'ETS2 Auto Pilot'
$exe = Join-Path $root 'ETS2AP.Ui.exe'
$python = Join-Path $root 'runtime\python.exe'

# Run UI Automation out of process so an unresponsive provider cannot block cleanup.
if ($PSBoundParameters.ContainsKey('WindowPid')) {
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
    $ui = [Diagnostics.Process]::GetProcessById($WindowPid)
    if ($ui.StartTime.ToUniversalTime().Ticks -ne $WindowStartTicks -or $ui.MainModule.FileName -ine $exe) {
        throw 'Window process identity changed.'
    }
    $name = [Windows.Automation.AutomationElement]::NameProperty
    $title = [Windows.Automation.PropertyCondition]::new(
        [Windows.Automation.AutomationElement]::AutomationIdProperty, 'ConnectionTitle')
    # RecordStatus adds these activity messages only for the negotiated service error code.
    $reported = [Windows.Automation.OrCondition]::new([Windows.Automation.Condition[]]@(
        [Windows.Automation.PropertyCondition]::new($name, 'Service reported: Telemetry is unavailable.')
        [Windows.Automation.PropertyCondition]::new($name, 'Service reported: Game is not running.')
    ))
    $scope = [Windows.Automation.TreeScope]::Descendants
    $stage = 'no main window handle was observed'
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt 35) {
        $ui.Refresh()
        if ($ui.HasExited) { throw 'Desktop exited before a service response was observed.' }
        if ($ui.MainWindowHandle -ne [IntPtr]::Zero) {
            $stage = 'the main window exists but its UI Automation tree was not available'
            try {
                $window = [Windows.Automation.AutomationElement]::FromHandle($ui.MainWindowHandle)
                if ($window.Current.ProcessId -ne $ui.Id) { throw 'Window belongs to a different process.' }
                $connection = $window.FindFirst($scope, $title)
                $stage = 'the window did not expose the connected status title'
                if ($connection -and $connection.Current.Name -ceq 'Service connected') {
                    $stage = 'the service connected but no explicit no-game or telemetry error was observed'
                    $issue = $window.FindFirst($scope, $reported)
                    if ($issue) {
                        Write-Output "Installed window PID $WindowPid displayed: $($issue.Current.Name)"
                        exit 0
                    }
                }
            } catch [Windows.Automation.ElementNotAvailableException] {
                $stage = 'the UI Automation element became unavailable'
            }
        }
        Start-Sleep -Milliseconds 250
    }
    throw "Installed desktop status unverified: $stage (session $($ui.SessionId), interactive=$([Environment]::UserInteractive))."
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

$desktop = $null
$service = $null
$observer = $null
$failures = [Collections.Generic.List[string]]::new()
try {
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
    if (-not $observer.WaitForExit(45000)) { throw 'UI Automation observer timed out; installed UI status unverified.' }
    if ($observer.ExitCode -ne 0) { throw "Installed UI status check failed (observer exit $($observer.ExitCode))." }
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
        try { Stop-OwnedProcess $process } catch { $failures.Add($_.Exception.Message) }
    }
    if ($desktop) {
        try {
            foreach ($orphan in (Get-BundledChildren $desktop)) {
                $failures.Add("Bundled Python PID $($orphan.Id) survived desktop shutdown.")
                try { Stop-OwnedProcess $orphan } catch { $failures.Add($_.Exception.Message) }
                finally { $orphan.Dispose() }
            }
        } catch { $failures.Add($_.Exception.Message) }
    }
    foreach ($process in @($observer, $desktop, $service)) {
        if ($process) { $process.Dispose() }
    }
}
if ($failures.Count) { throw ($failures -join ' | ') }
