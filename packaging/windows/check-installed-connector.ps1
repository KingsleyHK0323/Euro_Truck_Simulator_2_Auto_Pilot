# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_Source_Code
# Edited by: OpenAI-Codex_desktop_review
# Edited by: OpenAI-Codex
[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:RUNNER_OS -ne 'Windows' -or ![Environment]::Is64BitProcess -or
    [string]::IsNullOrWhiteSpace($env:RUNNER_TEMP) -or [string]::IsNullOrWhiteSpace($env:GITHUB_OUTPUT) -or
    $env:RELEASE_VERSION -notmatch '\A[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?\z') {
    throw 'This check requires the GitHub-hosted Windows package job.'
}
$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'The installed helpers require an elevated runner.'
}

function Assert-RegularPath([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    while ($null -ne $item) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Unexpected reparse point: $item" }
        if ($item -is [IO.FileInfo]) { $item = $item.Directory } else { $item = $item.Parent }
    }
}

$appRoot = Join-Path $env:ProgramFiles 'ETS2 Auto Pilot'
$exe = Join-Path $appRoot 'ETS2AP.Ui.exe'
$bundle = Join-Path $appRoot 'connector.zip'
$registration = 'HKLM:\SOFTWARE\Kingsley\ETS2 Auto Pilot'
$registered = Get-ItemProperty -LiteralPath $registration
$version = $env:RELEASE_VERSION
$releaseRoot = Join-Path $PSScriptRoot '..\..\build'
$releaseZip = Join-Path $releaseRoot "release-assets\ETS2AP_DLL_V$version.zip"
$builtDll = Join-Path $releaseRoot 'native\plugin\Release\ets2ap_plugin.dll'
$archiveHash = (Get-FileHash -LiteralPath $releaseZip).Hash
$dllHash = (Get-FileHash -LiteralPath $builtDll).Hash
Assert-RegularPath $exe
Assert-RegularPath $bundle
Assert-RegularPath $env:RUNNER_TEMP
if ([IO.Path]::TrimEndingDirectorySeparator($registered.InstallLocation) -ine $appRoot -or
    $registered.ConnectorVersion -cne $version -or $registered.ConnectorSha256 -ine $archiveHash -or
    (Get-FileHash -LiteralPath $bundle).Hash -ine $archiveHash) {
    throw 'The installed registration or ZIP differs from this package job.'
}

# Restrict the fresh synthetic game tree to Administrators and SYSTEM before using an elevated helper.
$acl = [Security.AccessControl.DirectorySecurity]::new()
$acl.SetAccessRuleProtection($true, $false)
foreach ($sid in 'S-1-5-32-544', 'S-1-5-18') {
    $acl.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new(
        [Security.Principal.SecurityIdentifier]::new($sid), 'FullControl',
        'ContainerInherit, ObjectInherit', 'None', 'Allow'))
}
$game = Join-Path $env:RUNNER_TEMP ("ETS2AP-connector-" + [Guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $game) { throw 'Synthetic game folder already exists.' }
[IO.FileSystemAclExtensions]::Create([IO.DirectoryInfo]::new($game), $acl)
$ownerMarker = Join-Path $game '.ets2ap-ci-owned'
$markerFile = [IO.File]::Open($ownerMarker, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
try {
    $markerBytes = [Text.Encoding]::UTF8.GetBytes([IO.Path]::GetFileName($game))
    $markerFile.Write($markerBytes, 0, $markerBytes.Length)
} finally { $markerFile.Dispose() }
$win64 = [IO.Directory]::CreateDirectory((Join-Path $game 'bin\win_x64')).FullName
Assert-RegularPath $win64
$plugins = Join-Path $win64 'plugins'
$sentinel = Join-Path $plugins 'other-plugin.dll'
$sentinelHash = $null
$active = Join-Path $plugins 'ets2ap_plugin.dll'

function Invoke-InstalledHelper([string]$Action, [int]$ExpectedExit) {
    $start = [Diagnostics.ProcessStartInfo]::new($exe)
    $start.UseShellExecute = $false
    $start.WorkingDirectory = $appRoot
    $start.ArgumentList.Add("--$Action-connector-elevated")
    $start.ArgumentList.Add($game)
    # Prevent the existing GitHub HTTP client from completing a release download.
    $start.Environment['HTTPS_PROXY'] = 'http://127.0.0.1:1'
    $start.Environment['NO_PROXY'] = ''
    $process = [Diagnostics.Process]::Start($start)
    try {
        if (!$process.WaitForExit(20000)) {
            $process.Kill($true)
            [void]$process.WaitForExit(5000)
            throw "Timed out waiting for $Action."
        }
        if ($process.ExitCode -ne $ExpectedExit) { throw "$Action returned $($process.ExitCode), expected $ExpectedExit." }
        if ($null -ne $sentinelHash -and (Get-FileHash -LiteralPath $sentinel).Hash -ne $sentinelHash) {
            throw "$Action modified an unrelated file."
        }
    } finally { $process.Dispose() }
}

Invoke-InstalledHelper install 1
Invoke-InstalledHelper uninstall 1
if (@(Get-ChildItem -LiteralPath $win64 -Force).Count -ne 0) { throw 'An invalid game folder was changed.' }
[IO.File]::WriteAllBytes((Join-Path $win64 'eurotrucks2.exe'), [byte[]](0x4d, 0x5a))
Invoke-InstalledHelper uninstall 12
if (Test-Path -LiteralPath $plugins) { throw 'Removal created a plugins directory.' }
$parkedSentinel = Join-Path $game 'other-plugin.dll'
[IO.File]::WriteAllText($plugins, 'Leave this unrelated plugin alone.')
$placeholderHash = (Get-FileHash -LiteralPath $plugins).Hash
Invoke-InstalledHelper install 1
Invoke-InstalledHelper uninstall 1
if ((Get-FileHash -LiteralPath $plugins).Hash -ne $placeholderHash) { throw 'A file named plugins was modified.' }
[IO.File]::Move($plugins, $parkedSentinel)
Invoke-InstalledHelper install 0
Assert-RegularPath $plugins
if ((Get-FileHash -LiteralPath $active).Hash -ne $dllHash) { throw 'First install DLL mismatch.' }
[IO.File]::Move($parkedSentinel, $sentinel)
$sentinelHash = $placeholderHash
Invoke-InstalledHelper install 0
if ((Get-FileHash -LiteralPath $active).Hash -ne $dllHash) { throw 'Reinstall DLL mismatch.' }
Write-Output 'Verified invalid-folder refusal, empty-game removal, preservation of a file named plugins and first installation into a new plugins directory.'
if (@(Get-ChildItem -LiteralPath $win64 -Directory -Filter 'ETS2AP_Backups_*').Count -ne 0) {
    throw 'First install or identical reinstall created an unexpected replacement backup.'
}
$oldBytes = [Text.Encoding]::ASCII.GetBytes('MZ-synthetic-old-connector')
[IO.File]::WriteAllBytes($active, $oldBytes)
if ((Get-FileHash -LiteralPath $active).Hash -eq $dllHash) { throw 'Replacement fixture matches the built DLL.' }
Invoke-InstalledHelper install 0
if ((Get-FileHash -LiteralPath $active).Hash -ne $dllHash) { throw 'Replacement did not install the built DLL.' }
$backups = @(Get-ChildItem -LiteralPath $win64 -Directory -Filter 'ETS2AP_Backups_*')
if ($backups.Count -ne 1) { throw 'Replacement must leave exactly one backup directory.' }
$oldBackup = Join-Path $backups[0].FullName 'ets2ap_plugin.dll'
function Assert-OriginalBackup {
    if ([Convert]::ToHexString([IO.File]::ReadAllBytes($oldBackup)) -cne [Convert]::ToHexString($oldBytes)) {
        throw 'Replacement backup differs from the original synthetic DLL.'
    }
}
Assert-OriginalBackup
function Assert-Rejected {
    Invoke-InstalledHelper install 14
    Invoke-InstalledHelper uninstall 14
    if ((Get-FileHash -LiteralPath $active).Hash -ne $dllHash) { throw 'Rejected input changed the installed DLL.' }
}
try {
    [IO.File]::WriteAllBytes($bundle, [byte[]](0x50, 0x4b))
    Assert-Rejected
} finally { [IO.File]::Copy($releaseZip, $bundle, $true) }

# Isolate the digest check with an intact, otherwise installable archive.
try {
    $wrongDigest = if ($archiveHash.StartsWith('0')) { '1' } else { '0' }
    Set-ItemProperty -LiteralPath $registration -Name ConnectorSha256 -Value ($wrongDigest + $archiveHash.Substring(1))
    Assert-Rejected
} finally { Set-ItemProperty -LiteralPath $registration -Name ConnectorSha256 -Value $archiveHash }

# Use an otherwise valid archive and digest. Changing only its manifest version must still fail.
try {
    $archive = [IO.Compression.ZipFile]::Open($bundle, [IO.Compression.ZipArchiveMode]::Update)
    try {
        $entry = $archive.GetEntry('manifest.json')
        $reader = [IO.StreamReader]::new($entry.Open())
        try { $manifest = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
        $manifest.version = if ($version -ceq '0.0.0-test') { '0.0.0-other' } else { '0.0.0-test' }
        $entry.Delete()
        $writer = [IO.StreamWriter]::new($archive.CreateEntry('manifest.json').Open())
        try { $writer.Write(($manifest | ConvertTo-Json -Depth 5)) } finally { $writer.Dispose() }
    } finally { $archive.Dispose() }
    Set-ItemProperty -LiteralPath $registration -Name ConnectorSha256 -Value (Get-FileHash -LiteralPath $bundle).Hash
    Assert-Rejected
} finally {
    Set-ItemProperty -LiteralPath $registration -Name ConnectorSha256 -Value $archiveHash
    [IO.File]::Copy($releaseZip, $bundle, $true)
}

Invoke-InstalledHelper uninstall 0
$disabled = @(Get-ChildItem -LiteralPath $plugins -File -Force -Filter '*-ets2ap_plugin.dll.disabled')
if ((Test-Path -LiteralPath $active) -or $disabled.Count -ne 1 -or
    (Get-FileHash -LiteralPath $disabled[0].FullName).Hash -ne $dllHash) {
    throw 'Verified removal did not preserve the expected DLL as a disabled backup.'
}
Invoke-InstalledHelper uninstall 12
Assert-OriginalBackup
if ($game -match '[\r\n]') { throw 'Synthetic game path cannot be exported.' }
[IO.File]::AppendAllText($env:GITHUB_OUTPUT, "game=$game`n", [Text.UTF8Encoding]::new($false))
Write-Output "Installed $version helpers passed offline install, reinstall, replacement with backup, digest/version rejection and removal."
