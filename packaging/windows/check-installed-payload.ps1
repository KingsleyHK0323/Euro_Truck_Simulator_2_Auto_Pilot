# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_Source_Code
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$build = Join-Path $PSScriptRoot '..\..\build'
$installed = Join-Path $env:ProgramFiles 'ETS2 Auto Pilot'
$version = [version]('1.' + $env:RELEASE_VERSION.Split('-')[0])

function Compare-Payload([string]$Source, [string]$Destination, [switch]$ExcludePdb) {
    $sourceRoot = (Get-Item -LiteralPath $Source).FullName
    $count = 0
    foreach ($file in Get-ChildItem -LiteralPath $sourceRoot -Recurse -File -Force) {
        if ($ExcludePdb -and $file.Extension -ieq '.pdb') { continue }
        $relative = [IO.Path]::GetRelativePath($sourceRoot, $file.FullName)
        $target = Join-Path $Destination $relative
        if (!(Test-Path -LiteralPath $target -PathType Leaf)) { throw "Missing installed file: $relative" }
        $hash = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash
        if ($hash -ne (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash) {
            throw "Installed file differs from package input: $relative"
        }
        if ($relative -in 'ETS2AP.Ui.exe', 'ETS2AP.Ui.dll') {
            $info = [Diagnostics.FileVersionInfo]::GetVersionInfo($target)
            $actual = [version]::new($info.FileMajorPart, $info.FileMinorPart, $info.FileBuildPart, $info.FilePrivatePart)
            if ($actual -ne $version) { throw "$relative PE FileVersion=$actual, expected $version." }
            Write-Host "$relative PE FileVersion=$actual SHA-256=$hash matches publish."
        }
        $count++
    }
    if ($count -eq 0) { throw 'Empty package input.' }
    Write-Host "Verified $count installed files from $([IO.Path]::GetFileName($sourceRoot))."
}

Compare-Payload (Join-Path $build 'ui-publish') $installed -ExcludePdb
Compare-Payload (Join-Path $build 'release-assets\python-runtime-payload') (Join-Path $installed 'runtime')
Compare-Payload (Join-Path $build 'release-assets\python\ets2ap') (Join-Path $installed 'python\ets2ap')
