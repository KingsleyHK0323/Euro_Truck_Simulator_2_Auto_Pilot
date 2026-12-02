# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_Source_Code
[CmdletBinding()]
param([Parameter(Mandatory)][ValidateSet('InstallBaseline', 'VerifyUpgrade')][string]$Phase)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$candidate = $env:RELEASE_VERSION
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:GITHUB_EVENT_NAME -ne 'workflow_dispatch' -or
    $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or $env:RUNNER_OS -ne 'Windows' -or
    [string]::IsNullOrWhiteSpace($env:RUNNER_TEMP) -or ![Environment]::Is64BitProcess -or
    $candidate -notmatch '\A[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,5}\z' -or [version]$candidate -le [version]'0.0.3') {
    throw 'This check requires a numeric upgrade preview on a disposable GitHub-hosted Windows runner.'
}

$baseline = Join-Path $env:RUNNER_TEMP 'ETS2AP_V0.0.3_x64_en-US.msi'
$newMsi = Join-Path $PSScriptRoot "..\..\build\release-assets\ETS2AP_V${candidate}_x64_en-US.msi"
$pinnedHash = '43454d885019cd47f74447b4d96a4b61b5a1fd84d1ca00fba27c0914f96f60fa'
$actualHash = (Get-FileHash -LiteralPath $baseline -Algorithm SHA256).Hash
if ($actualHash -ine $pinnedHash) { throw "Rejected v0.0.3 MSI SHA-256 $actualHash." }

$installer = New-Object -ComObject WindowsInstaller.Installer
function Read-ProductCode([string]$Path, [string]$Version) {
    $db = $installer.OpenDatabase((Get-Item -LiteralPath $Path).FullName, 0)
    $view = $db.OpenView('SELECT `Property`, `Value` FROM `Property`')
    $properties = @{}
    try {
        [void]$view.Execute()
        while ($record = $view.Fetch()) { $properties[$record.StringData(1)] = $record.StringData(2) }
    } finally { [void]$view.Close() }
    if ($properties.ProductVersion -cne $Version -or
        [guid]$properties.UpgradeCode -ne [guid]'aff75188-0501-4fa8-95f7-26e5d019a3ae') {
        throw "Unexpected MSI version or upgrade family in $Path."
    }
    return [guid]::ParseExact($properties.ProductCode, 'B').ToString('B').ToUpperInvariant()
}
$oldCode = Read-ProductCode $baseline '0.0.3'
$newCode = Read-ProductCode $newMsi $candidate
if ($oldCode -eq $newCode) { throw 'A major upgrade requires a distinct ProductCode.' }

function Assert-ProductState([string]$Code, [int]$Expected) {
    $state = $installer.GetType().InvokeMember('ProductState', [Reflection.BindingFlags]::GetProperty,
        $null, $installer, @($Code))
    Write-Host "Windows Installer ProductCode=$Code state=$state (expected $Expected)"
    if ($state -ne $Expected) { throw "Unexpected Windows Installer state for $Code." }
}

# Windows Installer reports -1 for an unknown product and 5 for an installed product.
if ($Phase -eq 'InstallBaseline') {
    Assert-ProductState $oldCode -1
    Assert-ProductState $newCode -1
    Write-Host "Installing ETS2AP_V0.0.3_x64_en-US.msi SHA-256 $actualHash"
    $install = Start-Process msiexec.exe -ArgumentList "/i `"$baseline`" /qn /norestart" -Wait -PassThru
    if ($install.ExitCode -notin @(0, 3010)) { throw "Baseline install returned $($install.ExitCode)." }
    Assert-ProductState $oldCode 5
    Assert-ProductState $newCode -1
} else {
    Assert-ProductState $oldCode -1
    Assert-ProductState $newCode 5
    Write-Host "Confirmed major upgrade from 0.0.3 ($oldCode) to $candidate ($newCode)."
}
