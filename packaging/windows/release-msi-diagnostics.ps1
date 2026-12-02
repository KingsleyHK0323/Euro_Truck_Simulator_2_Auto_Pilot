# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_Source_Code
[CmdletBinding()]
param([Parameter(Mandatory)][ValidateSet('Prepare', 'Report')][string]$Phase)

$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:RUNNER_OS -ne 'Windows' -or [string]::IsNullOrWhiteSpace($env:RUNNER_TEMP)) {
    throw 'MSI diagnostics require the hosted Windows package job.'
}
$folder = Join-Path $env:RUNNER_TEMP 'ets2ap-msi-logs'
if ($Phase -eq 'Prepare') {
    if (Test-Path -LiteralPath $folder) { throw 'Private MSI log directory already exists.' }
    $acl = [Security.AccessControl.DirectorySecurity]::new()
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($sid in 'S-1-5-32-544', 'S-1-5-18') {
        $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
            [Security.Principal.SecurityIdentifier]::new($sid), 'FullControl',
            'ContainerInherit, ObjectInherit', 'None', 'Allow'))
    }
    [IO.FileSystemAclExtensions]::Create([IO.DirectoryInfo]::new($folder), $acl)
    return
}

$expected = Join-Path $env:ProgramFiles 'ETS2 Auto Pilot'
function Get-LocationLabel([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path)) { return 'missing' }
    if ($Path.TrimEnd('\') -ieq $expected) { return 'ProgramFiles64/ETS2 Auto Pilot' }
    return 'other (path withheld)'
}
$registered = Get-ItemPropertyValue 'HKLM:\SOFTWARE\Kingsley\ETS2 Auto Pilot' InstallLocation -ErrorAction SilentlyContinue
Write-Host "HKLM InstallLocation=$(Get-LocationLabel $registered)"
foreach ($relative in 'ETS2AP.Ui.exe', 'ETS2AP.Ui.dll', 'runtime\python.exe', 'connector.zip') {
    $path = Join-Path $expected $relative
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { Write-Host "$relative missing"; continue }
    $item = Get-Item -LiteralPath $path
    Write-Host "$relative present, $($item.Length) bytes, SHA-256=$((Get-FileHash -LiteralPath $path).Hash)"
}

# Reconstruct messages from known fields. Never copy a log line, environment or property dump.
$states = 'Absent|Advertise|Local|Source|Default|Null|Unknown|Reinstall|FileAbsent'
$stateLine = "(Feature|Component): (Main|ApplicationExecutable|TrustedPythonRuntimeLocation|BundledConnectorArchive);\s+Installed: ($states);\s+Request: ($states);\s+Action: ($states)\s*$"
$actions = 'CostFinalize|InstallValidate|RemoveExistingProducts|InstallInitialize|InstallFiles|InstallFinalize'
$installer = New-Object -ComObject WindowsInstaller.Installer
foreach ($name in 'baseline', 'candidate') {
    $path = Join-Path $folder "$name.log"
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { continue }
    $seen = [Collections.Generic.HashSet[string]]::new()
    $blocked = [Collections.Generic.HashSet[string]]::new()
    foreach ($line in [IO.File]::ReadLines($path)) {
        if ($line -match 'Disallowing installation of component: (\{[0-9a-fA-F-]{36}\}) since the same component with higher versioned keyfile exists') {
            if ($blocked.Add($Matches[1]) -and $blocked.Count -le 8) {
                Write-Host "$name MSI: component $($Matches[1]) has a higher installed key-file version"
            }
            continue
        } elseif ($line -match $stateLine) {
            $message = "$($Matches[1]) $($Matches[2]) installed=$($Matches[3]) requested=$($Matches[4]) action=$($Matches[5])"
        } elseif ($line -match "Action ended \d+:\d+:\d+: ($actions)\. Return value ([0-9]+)\.\s*$") {
            $message = "$($Matches[1]) result=$($Matches[2])"
        } elseif ($line -match '^Property\(S\): INSTALLFOLDER = (.+)$') {
            $message = "INSTALLFOLDER=$(Get-LocationLabel $Matches[1])"
        } elseif ($line -match '^Property\(S\): ProductCode = (\{[0-9a-fA-F-]{36}\})\s*$') {
            $code = $Matches[1]
            $state = $installer.GetType().InvokeMember('ProductState', [Reflection.BindingFlags]::GetProperty,
                $null, $installer, @($code))
            $message = "ProductCode=$code current state=$([int]$state)"
        } else { continue }
        if ($seen.Add($message)) { Write-Host "$name MSI: $message" }
    }
    Write-Host "$name MSI: observed higher-version key-file exclusions=$($blocked.Count)"
}
