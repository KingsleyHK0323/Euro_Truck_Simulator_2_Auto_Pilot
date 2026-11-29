// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text.Json;

namespace ETS2AP.Ui;

internal enum PipeEventKind { Starting, Status, Disconnected, TokenFault }
internal sealed record PipeEvent(long Epoch, long Generation, long Sequence, PipeEventKind Kind, UiStatus? Status);

internal sealed class UiPipeClient
{
    private const string PipeName = "ETS2AP_UI_v1";
    private readonly string _trustedPythonImage;

    private long _serviceEpoch = 1, _connectionGeneration, _sequence;
    private int _tokenFaulted, _faultNotified;
    internal event Action<PipeEvent>? StatusChanged;
    internal long CurrentEpoch => Volatile.Read(ref _serviceEpoch);
    internal bool IsTokenFaulted => Volatile.Read(ref _tokenFaulted) != 0;

    private void Fault(bool notify)
    {
        Interlocked.Exchange(ref _tokenFaulted, 1);
        if (notify && Interlocked.Exchange(ref _faultNotified, 1) == 0)
        {
            try { StatusChanged?.Invoke(new PipeEvent(0, 0, 0, PipeEventKind.TokenFault, null)); }
            catch (Exception error) { LastNotificationFailure = error.GetType().Name; }
        }
    }

    private bool TryNext(ref long counter, out long value, bool notifyFault = true)
    {
        value = 0;
        while (!IsTokenFaulted)
        {
            long current = Volatile.Read(ref counter);
            if (current < 0 || current == long.MaxValue) { Fault(notifyFault); return false; }
            long next = current + 1;
            if (Interlocked.CompareExchange(ref counter, next, current) == current)
            {
                if (IsTokenFaulted) return false;
                value = next;
                return true;
            }
        }
        return false;
    }

    internal bool TryAdvanceEpoch(out long next) => TryNext(ref _serviceEpoch, out next, false);
    private bool IsCurrentEpoch(long epoch) => !IsTokenFaulted && CurrentEpoch == epoch;

    private bool Publish(long epoch, long generation, PipeEventKind kind, UiStatus? status)
    {
        if (!IsCurrentEpoch(epoch)) return false;
        if (!TryNext(ref _sequence, out long sequence)) return false;
        if (!IsCurrentEpoch(epoch)) return false;
        try { StatusChanged?.Invoke(new PipeEvent(epoch, generation, sequence, kind, status)); }
        catch (Exception error)
        {
            LastNotificationFailure = error.GetType().Name;
            Fault(false);
            return false;
        }
        return true;
    }
    internal string? LastFailure { get; private set; }
    internal string? LastNotificationFailure { get; private set; }

    // The session loop owns all writes; clicks wake it even during a pending read.
    private TaskCompletionSource<bool>? _disengageSignal;
    internal void RequestDisengage(long epoch, long generation)
    {
        var signal = Volatile.Read(ref _disengageSignal);
        if (generation > 0 && IsCurrentEpoch(epoch) &&
            Volatile.Read(ref _connectionGeneration) == generation)
            signal?.TrySetResult(true);
    }

    internal UiPipeClient(string trustedPythonImage)
    {
        _trustedPythonImage = CanonicalPath(trustedPythonImage);
    }

    internal async Task RunAsync(CancellationToken cancellation)
    {
        while (!cancellation.IsCancellationRequested)
        {
            long epoch = CurrentEpoch;
            if (!TryNext(ref _connectionGeneration, out long generation)) break;
            if (!Publish(epoch, generation, PipeEventKind.Starting, null))
            {
                if (IsTokenFaulted) break;
                continue;
            }
            try
            {
                using var pipe = new NamedPipeClientStream(".", PipeName, PipeDirection.InOut,
                    PipeOptions.Asynchronous);
                await pipe.ConnectAsync(1000, cancellation);
                if (!IsCurrentEpoch(epoch)) continue;
                if (!VerifyServer(pipe)) throw new UnauthorizedAccessException("Untrusted UI pipe server.");
                string helloId = "u-1";
                await SendAsync(pipe, new { type = "hello", version = "1.3", id = helloId,
                    timestamp = QpcNanoseconds(), payload = new { supported_versions = new[] { "1.3", "1.2", "1.1", "1.0" } } }, cancellation);
                byte[] ack = await ReadAsync(pipe, cancellation);
                if (!IsCurrentEpoch(epoch)) continue;
                string selectedVersion = UiStatusProtocol.ValidateHelloAck(ack, helloId);
                long requestNumber = 1;
                var signal = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
                Volatile.Write(ref _disengageSignal, signal);
                Task<byte[]>? pendingRead = null;
                try
                {
                    while (!cancellation.IsCancellationRequested)
                    {
                        pendingRead ??= ReadAsync(pipe, cancellation);
                        await Task.WhenAny(pendingRead, signal.Task);
                        if (!IsCurrentEpoch(epoch) || cancellation.IsCancellationRequested) break;
                        if (signal.Task.IsCompleted && !pendingRead.IsFaulted && !pendingRead.IsCanceled)
                        {
                            signal = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
                            Volatile.Write(ref _disengageSignal, signal);
                            string id = FormattableString.Invariant($"u-{checked(++requestNumber)}");
                            await SendAsync(pipe, new { type = "disengage", version = selectedVersion, id,
                                timestamp = QpcNanoseconds(), payload = new { } }, cancellation);
                            if (!pendingRead.IsCompleted) continue;
                        }
                        byte[] data = await pendingRead;
                        pendingRead = null;
                        if (!IsCurrentEpoch(epoch)) break;
                        string type = UiStatusProtocol.ReadType(data, out string messageVersion);
                        if (!messageVersion.StartsWith("1.", StringComparison.Ordinal))
                            throw new InvalidDataException("Unsupported UI protocol major version.");
                        if (type == "status")
                        {
                            UiStatus status = UiStatusProtocol.ParseStatus(data, selectedVersion);
                            if (!Publish(epoch, generation, PipeEventKind.Status, status)) break;
                        }
                        else if (type == "config") continue;
                        else if (type == "error") throw new InvalidDataException("UI service error.");
                    }
                }
                finally
                {
                    Volatile.Write(ref _disengageSignal, null);
                    if (pendingRead is not null)
                        _ = pendingRead.ContinueWith(t => { _ = t.Exception; },
                            CancellationToken.None, TaskContinuationOptions.OnlyOnFaulted, TaskScheduler.Default);
                }
            }
            catch (Exception error) when (error is IOException or TimeoutException or UnauthorizedAccessException or
                InvalidDataException or JsonException or OperationCanceledException or InvalidOperationException or
                KeyNotFoundException or FormatException or OverflowException)
            {
                LastFailure = error.GetType().Name;
                if (cancellation.IsCancellationRequested)
                {
                    Publish(epoch, generation, PipeEventKind.Disconnected, null);
                    break;
                }
            }
            if (!Publish(epoch, generation, PipeEventKind.Disconnected, null) && IsTokenFaulted) break;
            try { await Task.Delay(1000, cancellation); }
            catch (OperationCanceledException) { break; }
        }

    }

    private bool VerifyServer(NamedPipeClientStream pipe)
    {
        if (!GetNamedPipeServerProcessId(pipe.SafePipeHandle.DangerousGetHandle(), out uint pid) || pid == 0)
            return false;
        try
        {
            using Process process = Process.GetProcessById((int)pid);
            string? image = process.MainModule?.FileName;
            if (image is null || CanonicalPath(image) != _trustedPythonImage) return false;
            if (!OpenProcessToken(process.Handle, 0x0008, out nint token)) return false;
            try
            {
                using var identity = new WindowsIdentity(token);
                SecurityIdentifier? currentUser = WindowsIdentity.GetCurrent().User;
                return currentUser is not null && identity.User?.Equals(currentUser) == true;
            }
            finally { CloseHandle(token); }
        }
        catch (Exception error) when (error is ArgumentException or InvalidOperationException or
            System.ComponentModel.Win32Exception or IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }

    internal static string CanonicalPath(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read,
            FileShare.ReadWrite | FileShare.Delete);
        var buffer = new char[32768];
        uint length = GetFinalPathNameByHandleW(stream.SafeFileHandle.DangerousGetHandle(), buffer,
            (uint)buffer.Length, 0x00000002);
        if (length == 0 || length >= buffer.Length) throw new IOException("Cannot resolve executable path.");
        return new string(buffer, 0, (int)length).ToUpperInvariant();
    }

    internal static ulong QpcNanosecondsValue()
    {
        long ticks = Stopwatch.GetTimestamp();
        long frequency = Stopwatch.Frequency;
        if (ticks < 0 || frequency <= 0) throw new InvalidOperationException("Invalid QPC clock.");
        return checked((ulong)(((UInt128)(ulong)ticks * 1_000_000_000UL) / (ulong)frequency));
    }

    private static string QpcNanoseconds() =>
        QpcNanosecondsValue().ToString(System.Globalization.CultureInfo.InvariantCulture);

    private static async Task SendAsync(Stream stream, object message, CancellationToken cancellation)
    {
        byte[] payload = JsonSerializer.SerializeToUtf8Bytes(message);
        byte[] prefix = BitConverter.GetBytes((uint)payload.Length);
        await stream.WriteAsync(prefix, cancellation);
        await stream.WriteAsync(payload, cancellation);
        await stream.FlushAsync(cancellation);
    }

    private static async Task<byte[]> ReadAsync(Stream stream, CancellationToken cancellation)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation);
        timeout.CancelAfter(TimeSpan.FromSeconds(1));
        byte[] prefix = new byte[4];
        await stream.ReadExactlyAsync(prefix, timeout.Token);
        uint length = BitConverter.ToUInt32(prefix);
        if (length is < 1 or > UiStatusProtocol.MaxFrameBytes)
            throw new InvalidDataException("Invalid UI frame length.");
        byte[] payload = new byte[length];
        await stream.ReadExactlyAsync(payload, timeout.Token);
        return payload;
    }

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetNamedPipeServerProcessId(nint pipe, out uint serverProcessId);

    [DllImport("advapi32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool OpenProcessToken(nint process, uint access, out nint token);

    [DllImport("kernel32.dll", SetLastError = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool CloseHandle(nint handle);

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern uint GetFinalPathNameByHandleW(nint file, [Out] char[] path, uint length, uint flags);
}
