#Requires -Version 7.3
# Direct capture checks use synthetic fragments and a new temporary directory.
# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_traffic_reader
. (Join-Path $PSScriptRoot 'capture_map_stream.ps1')

function Get-EmptyMapFixture {
    return '{"add":{"nodes":{},"roads":[],"prefabs":[],"models":[]},"remove":{"nodes":[],"roads":[],"prefabs":[],"models":[]}}'
}

function New-MapSocketFixture {
    $socket = [pscustomobject]@{
        Messages = [Collections.Generic.Queue[byte[]]]::new()
        Offset = 0; FragmentSize = 65536; Endpoint = $null; OnConnect = $null; CloseOnContinuation = $false
        MessageType = [Net.WebSockets.WebSocketMessageType]::Text
    }
    $socket | Add-Member ScriptMethod ConnectAsync {
        param($endpoint, $http, $token)
        if ($null -ne $this.Endpoint) { throw 'Unexpected reconnect.' }
        $this.Endpoint = $endpoint.AbsoluteUri
        if ($this.OnConnect) { & $this.OnConnect }
        return [Threading.Tasks.Task]::CompletedTask
    }
    $socket | Add-Member ScriptMethod ReceiveAsync {
        param($segment, $token)
        $token.ThrowIfCancellationRequested()
        if ($this.Messages.Count -and -not ($this.CloseOnContinuation -and $this.Offset -gt 0)) {
            $payload = $this.Messages.Peek()
            $count = [Math]::Min($segment.Count, [Math]::Min($this.FragmentSize, $payload.Length - $this.Offset))
            [Array]::Copy($payload, $this.Offset, $segment.Array, $segment.Offset, $count)
            $this.Offset += $count
            $end = $this.Offset -eq $payload.Length
            if ($end) { [void]$this.Messages.Dequeue(); $this.Offset = 0 }
            $result = [Net.WebSockets.WebSocketReceiveResult]::new($count, $this.MessageType, $end)
        } else {
            $result = [Net.WebSockets.WebSocketReceiveResult]::new(0, [Net.WebSockets.WebSocketMessageType]::Close, $true)
        }
        return [Threading.Tasks.Task]::FromResult($result)
    }
    return $socket
}

function Assert-MapCaptureFailure([scriptblock]$Action, [string]$ExpectedMessage) {
    try { & $Action } catch {
        if ($_.Exception.Message -like "*$ExpectedMessage*") { return }
        throw
    }
    throw "Expected capture failure containing '$ExpectedMessage'."
}

function Test-MapMessageValidation {
    $encoding = [Text.Encoding]::UTF8
    $token = [Threading.CancellationToken]::None
    foreach ($invalid in @('', '[]', '{}{}', '{"key":1,}', '{"n":01}', "$([char]0xfeff){}")) {
        $socket = New-MapSocketFixture
        $socket.Messages.Enqueue($encoding.GetBytes($invalid))
        $out = [IO.MemoryStream]::new()
        try { Assert-MapCaptureFailure { Receive-MapMessages $socket $out 1 $token } 'Invalid UTF-8 JSON object' }
        finally { $out.Dispose() }
    }
    $empty = Get-EmptyMapFixture
    foreach ($invalid in @('{"timestamp":1234}', $empty.Replace('"nodes":{}', '"nodes":[]'),
                           $empty.Replace(',"models":[]', ''), $empty.Replace('"roads":[]', '"roads":{}'))) {
        $socket = New-MapSocketFixture
        $socket.Messages.Enqueue($encoding.GetBytes($invalid))
        $out = [IO.MemoryStream]::new()
        try { Assert-MapCaptureFailure { Receive-MapMessages $socket $out 1 $token } 'Expected a JSON' }
        finally { $out.Dispose() }
    }
    $socket = New-MapSocketFixture
    $socket.Messages.Enqueue([byte[]](123, 34, 255, 34, 58, 49, 125))
    $out = [IO.MemoryStream]::new()
    try {
        Assert-MapCaptureFailure { Receive-MapMessages $socket $out 1 $token } 'Invalid UTF-8 JSON object'
        $socket.MessageType = [Net.WebSockets.WebSocketMessageType]::Binary
        $socket.Messages.Enqueue($encoding.GetBytes('{}'))
        Assert-MapCaptureFailure { Receive-MapMessages $socket $out 1 $token } 'Received Binary'
    } finally { $out.Dispose() }
}

function Test-MapCaptureLimits {
    $token = [Threading.CancellationToken]::None
    foreach ($count in 0, 17) {
        $rejected = $false
        try { Save-MapCapture '' $count (New-MapSocketFixture) $null $token }
        catch [System.Management.Automation.ParameterBindingException] { $rejected = $true }
        if (-not $rejected) { throw "Expected an invalid message count ($count) to be rejected." }
    }
    $socket = New-MapSocketFixture
    $empty = Get-EmptyMapFixture
    $largest = [Text.Encoding]::UTF8.GetBytes($empty + ' ' * (4MB - $empty.Length))
    $out = [IO.MemoryStream]::new()
    try {
        foreach ($n in 1..16) { $socket.Messages.Enqueue([Text.Encoding]::UTF8.GetBytes($empty)) }
        Receive-MapMessages $socket $out 16 $token
        if ($out.Length -ne 16 * ($empty.Length + 1)) { throw 'Expected all sixteen messages.' }
        $out.SetLength(12MB - 1)
        $out.Position = $out.Length
        $socket.Messages.Enqueue($largest)
        Receive-MapMessages $socket $out 1 $token
        if ($out.Length -ne 16MB) { throw 'Expected exactly 16 MiB including LF.' }
        $out.SetLength(12MB)
        $socket.Messages.Enqueue($largest)
        Assert-MapCaptureFailure { Receive-MapMessages $socket $out 1 $token } '16 MiB JSONL limit'
        $out.SetLength(0)
        $socket.Messages.Enqueue([byte[]]::new(4MB + 1))
        Assert-MapCaptureFailure { Receive-MapMessages $socket $out 1 $token } '4 MiB message'
    } finally { $out.Dispose() }
}

function Test-MapCapturePublication {
    $encoding = [Text.UTF8Encoding]::new($false, $true)
    $directory = [IO.Directory]::CreateTempSubdirectory('ets2ap-capture-')
    $path = [IO.Path]::Combine($directory.FullName, 'test.jsonl')
    $token = [Threading.CancellationToken]::None
    $empty = Get-EmptyMapFixture
    try {
        $idle = New-MapSocketFixture
        Assert-MapCaptureFailure { Save-MapCapture '' 1 $idle $null $token } 'Specify -OutputPath'
        if ($null -ne $idle.Endpoint) { throw 'Connected without an output path.' }
        $absent = New-MapSocketFixture
        $absent.OnConnect = { throw 'Fixture: unavailable' }
        Assert-MapCaptureFailure { Save-MapCapture $path 1 $absent $null $token } 'Enable Visualization Sockets'
        $incomplete = New-MapSocketFixture
        $incomplete.Messages.Enqueue($encoding.GetBytes($empty))
        Assert-MapCaptureFailure { Save-MapCapture $path 2 $incomplete $null $token } 'Received Close'
        $truncated = New-MapSocketFixture
        $truncated.FragmentSize = 2
        $truncated.CloseOnContinuation = $true
        $truncated.Messages.Enqueue($encoding.GetBytes($empty))
        Assert-MapCaptureFailure { Save-MapCapture $path 1 $truncated $null $token } 'Received Close'
        $invalid = New-MapSocketFixture
        $invalid.Messages.Enqueue($encoding.GetBytes($empty))
        $invalid.Messages.Enqueue($encoding.GetBytes('{"timestamp":1234}'))
        Assert-MapCaptureFailure { Save-MapCapture $path 2 $invalid $null $token } 'Expected a JSON object'
        $cancelled = [Threading.CancellationToken]::new($true)
        Assert-MapCaptureFailure { Save-MapCapture $path 1 (New-MapSocketFixture) $null $cancelled } 'timed out'
        if ($directory.GetFileSystemInfos().Count) { throw 'Unexpected output after failed capture.' }

        $socket = New-MapSocketFixture
        $socket.FragmentSize = 1
        $first = "{`r`n" + '"uid":18446744073709551615,"x":-1.200e+03,'
        $first += '"escaped":"line\n","text":"' + [char]0x00fc + '",' + $empty.Substring(1)
        $second = $empty
        $socket.Messages.Enqueue($encoding.GetBytes($first))
        $socket.Messages.Enqueue($encoding.GetBytes($second))
        Save-MapCapture $path 2 $socket $null $token
        $expected = $first.Replace("`r`n", '  ') + "`n" + $second + "`n"
        $actual = $encoding.GetString([IO.File]::ReadAllBytes($path))
        if ($actual -cne $expected -or $socket.Endpoint -cne 'ws://localhost:37526/') {
            throw 'Message order, content, UTF-8 encoding or endpoint differs.'
        }

        $busy = New-MapSocketFixture
        Assert-MapCaptureFailure { Save-MapCapture $path 1 $busy $null $token } 'already exists'
        if ($null -ne $busy.Endpoint) { throw 'Connected with an existing destination.' }

        [IO.File]::Delete($path)
        $racing = New-MapSocketFixture
        $racing.OnConnect = { [IO.File]::WriteAllText($path, 'other writer') }.GetNewClosure()
        $racing.Messages.Enqueue($encoding.GetBytes($empty))
        $failed = $false
        try { Save-MapCapture $path 1 $racing $null $token } catch [IO.IOException] { $failed = $true }
        if (-not $failed -or [IO.File]::ReadAllText($path) -cne 'other writer' -or $directory.GetFiles().Count -ne 1) {
            throw 'A destination collision did not preserve the other writer and remove the partial file.'
        }
    } finally {
        [IO.File]::Delete($path)
        $directory.Delete()
    }
}
