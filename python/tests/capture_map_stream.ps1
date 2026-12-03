#Requires -Version 7.3
# Edited by: OpenAI-Codex_Responsible: Source_Code
# Edited by: OpenAI-Codex_traffic_reader

<#
.SYNOPSIS
    Capture ordered ETS2LA static map updates for compare_scene_road.py --map-stream.
.EXAMPLE
    pwsh -File python/tests/capture_map_stream.ps1 -OutputPath map.jsonl -MessageCount 1
.DESCRIPTION
    Enable Visualization Sockets in ETS2LA first. A new client resets the plugin's
    sent-item list. Further messages require map changes. The fixed 15-second
    network deadline covers the connection and all requested messages together.
    The output path must be new. Use the capture only with the same map build.
.LINK
    https://github.com/ETS2LA/official-plugins/blob/a05484a65451b7e8b872e5f337b630e344b105a7/Plugins/VisualizationSockets/VisualizationSockets.cs#L55-L65
#>
[CmdletBinding()]
param(
    [string]$OutputPath,
    [ValidateRange(1, 16)][int]$MessageCount = 1
)

function Assert-StaticMapEnvelope([Text.Json.JsonElement]$Root) {
    if ($Root.ValueKind -ne [Text.Json.JsonValueKind]::Object) { throw 'Expected a JSON object.' }
    foreach ($groupName in 'add', 'remove') {
        $group = [Text.Json.JsonElement]::new()
        if (-not $Root.TryGetProperty($groupName, [ref]$group) -or $group.ValueKind -ne [Text.Json.JsonValueKind]::Object) {
            throw "Expected a JSON object for '$groupName'."
        }
        foreach ($name in 'nodes', 'roads', 'prefabs', 'models') {
            $expected = [Text.Json.JsonValueKind]::Array
            if ($groupName -eq 'add' -and $name -eq 'nodes') { $expected = [Text.Json.JsonValueKind]::Object }
            $field = [Text.Json.JsonElement]::new()
            if (-not $group.TryGetProperty($name, [ref]$field) -or $field.ValueKind -ne $expected) {
                throw "Expected a JSON $expected for '$groupName.$name'."
            }
        }
    }
}

function Receive-MapMessages {
    param($Socket, [IO.Stream]$Capture, [int]$Count, [Threading.CancellationToken]$Token)

    $utf8 = [Text.UTF8Encoding]::new($false, $true)
    $buffer = [byte[]]::new(64KB)
    $segment = [ArraySegment[byte]]::new($buffer)
    $message = [IO.MemoryStream]::new()
    try {
        for ($index = 1; $index -le $Count; $index++) {
            $message.SetLength(0)
            do {
                $Token.ThrowIfCancellationRequested()
                $part = $Socket.ReceiveAsync($segment, $Token).GetAwaiter().GetResult()
                if ($part.MessageType -ne [Net.WebSockets.WebSocketMessageType]::Text) {
                    throw "Expected text for map message $index of $Count. Received $($part.MessageType)."
                }
                $length = $message.Length + $part.Count
                if ($length -gt 4MB -or $Capture.Length + $length + 1 -gt 16MB) {
                    throw "Map capture exceeds the 4 MiB message or 16 MiB JSONL limit at message $index."
                }
                $message.Write($buffer, 0, $part.Count)
            } until ($part.EndOfMessage)

            try {
                $text = $utf8.GetString($message.GetBuffer(), 0, [int]$message.Length)
                $document = [Text.Json.JsonDocument]::Parse($text)
                try {
                    Assert-StaticMapEnvelope $document.RootElement
                } finally {
                    $document.Dispose()
                }
            } catch {
                throw "Invalid UTF-8 JSON object in map message ${index}: $($_.Exception.GetBaseException().Message)"
            }
            # Raw CR/LF in valid JSON are whitespace outside strings. Preserve every number lexeme.
            $line = $utf8.GetBytes($text.Replace("`r", ' ').Replace("`n", ' '))
            $Capture.Write($line, 0, $line.Length)
            $Capture.WriteByte(10)
        }
    } finally {
        $message.Dispose()
    }
}

function Save-MapCapture {
    param([string]$Path, [ValidateRange(1, 16)][int]$Count, $Socket, [Net.Http.HttpMessageInvoker]$Http,
          [Threading.CancellationToken]$Token)

    if ([string]::IsNullOrWhiteSpace($Path)) {
        throw 'Specify -OutputPath with a new file name, for example -OutputPath map.jsonl.'
    }
    $provider = $null
    $drive = $null
    $destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path, [ref]$provider, [ref]$drive)
    $directory = [IO.Path]::GetDirectoryName($destination)
    if ($provider.Name -ne 'FileSystem' -or -not [IO.Directory]::Exists($directory)) {
        throw 'The output file needs an existing filesystem directory.'
    }
    if ([IO.File]::Exists($destination) -or [IO.Directory]::Exists($destination)) {
        throw "The output path already exists: $destination"
    }

    $endpoint = [uri]'ws://localhost:37526/'
    $capture = [IO.MemoryStream]::new()
    try {
        try {
            [void]$Socket.ConnectAsync($endpoint, $Http, $Token).GetAwaiter().GetResult()
        } catch {
            throw "Cannot connect to $endpoint. Enable Visualization Sockets in ETS2LA. $($_.Exception.GetBaseException().Message)"
        }
        try {
            Receive-MapMessages $Socket $capture $Count $Token
            $Token.ThrowIfCancellationRequested()
        } catch {
            if ($Token.IsCancellationRequested) {
                throw 'Map capture timed out. Fewer than the requested messages may have been sent.'
            }
            throw
        }

        # The final name becomes visible only after every requested message has been written.
        $partial = [IO.Path]::Combine($directory, ".ets2ap-$([guid]::NewGuid()).partial")
        $stage = [IO.File]::Open($partial, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try {
            try {
                $capture.WriteTo($stage)
                $stage.Flush($true)
            } finally {
                $stage.Dispose()
            }
            [IO.File]::Move($partial, $destination)
        } catch {
            [IO.File]::Delete($partial)
            throw
        }
    } finally {
        $capture.Dispose()
    }
}

if ($MyInvocation.InvocationName -ne '.') {
    $socket = [Net.WebSockets.ClientWebSocket]::new()
    $handler = [Net.Http.SocketsHttpHandler]::new()
    $handler.AllowAutoRedirect = $false
    $handler.UseProxy = $false
    $handler.UseCookies = $false
    $http = [Net.Http.HttpMessageInvoker]::new($handler)
    $deadline = [Threading.CancellationTokenSource]::new([TimeSpan]::FromSeconds(15))
    try {
        Save-MapCapture $OutputPath $MessageCount $socket $http $deadline.Token
        Write-Output "Saved $MessageCount static map message(s) to $OutputPath."
    } finally {
        $socket.Dispose()
        $http.Dispose()
        $deadline.Dispose()
    }
}
