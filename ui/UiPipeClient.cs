// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_traffic_display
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
internal readonly record struct PendingEngage(long Revision, ulong RequestedNs, ulong DeadlineNs, long Invalidation);

internal sealed class UiPipeClient
{
    private const string PipeName = "ETS2AP_UI_v1";
    private readonly string _trustedPythonImage;

    private long _serviceEpoch = 1, _connectionGeneration, _sequence;
    private long _liveEpoch, _liveGeneration, _engageInvalidation;
    private int _tokenFaulted, _faultNotified;
    internal event Action<PipeEvent>? StatusChanged;
    internal long CurrentEpoch => Volatile.Read(ref _serviceEpoch);
    internal bool IsTokenFaulted => Volatile.Read(ref _tokenFaulted) != 0;
    internal bool IsLive(long epoch, long generation) => IsCurrentEpoch(epoch) && generation > 0 &&
        Volatile.Read(ref _liveEpoch) == epoch && Volatile.Read(ref _liveGeneration) == generation;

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

    internal static UiStatus BindStatusToEvent(UiStatus status, long epoch, long generation, long sequence) =>
        status with { EventIdentity = new UiStatusEventIdentity(epoch, generation, sequence) };

    private bool Publish(long epoch, long generation, PipeEventKind kind, UiStatus? status)
    {
        if (!IsCurrentEpoch(epoch)) return false;
        if (!TryNext(ref _sequence, out long sequence)) return false;
        if (!IsCurrentEpoch(epoch)) return false;
        if (kind == PipeEventKind.Status && status is not null)
            status = BindStatusToEvent(status, epoch, generation, sequence);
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
    private TaskCompletionSource<PendingEngage>? _engageSignal;
    internal bool RequestEngage(long epoch, long generation, long revision, ulong nowNs, ulong deadlineNs)
    {
        var signal = Volatile.Read(ref _engageSignal);
        long invalidation = Volatile.Read(ref _engageInvalidation);
        return revision >= 0 && nowNs != 0 && deadlineNs >= nowNs && IsLive(epoch, generation) &&
            signal is not null && signal.TrySetResult(new PendingEngage(revision, nowNs, deadlineNs, invalidation));
    }

    internal void CancelPendingEngage() => _ = TryNext(ref _engageInvalidation, out _);

    internal void RequestDisengage(long epoch, long generation)
    {
        var signal = Volatile.Read(ref _disengageSignal);
        if (generation > 0 && IsCurrentEpoch(epoch) &&
            Volatile.Read(ref _connectionGeneration) == generation)
        {
            CancelPendingEngage();
            signal?.TrySetResult(true);
        }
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
                bool signalCaution = false;
                var pendingIds = new HashSet<string>(StringComparer.Ordinal);
                var signal = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
                var engageSignal = new TaskCompletionSource<PendingEngage>(TaskCreationOptions.RunContinuationsAsynchronously);
                Volatile.Write(ref _disengageSignal, signal);
                Volatile.Write(ref _engageSignal, engageSignal);
                Volatile.Write(ref _liveGeneration, generation);
                Volatile.Write(ref _liveEpoch, epoch);
                Task<byte[]>? pendingRead = null;
                try
                {
                    while (!cancellation.IsCancellationRequested)
                    {
                        pendingRead ??= ReadAsync(pipe, cancellation);
                        await Task.WhenAny(pendingRead, signal.Task, engageSignal.Task);
                        if (!IsCurrentEpoch(epoch) || cancellation.IsCancellationRequested) break;
                        if (signal.Task.IsCompleted && !pendingRead.IsFaulted && !pendingRead.IsCanceled)
                        {
                            signal = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
                            Volatile.Write(ref _disengageSignal, signal);
                            engageSignal = new TaskCompletionSource<PendingEngage>(TaskCreationOptions.RunContinuationsAsynchronously);
                            Volatile.Write(ref _engageSignal, engageSignal);
                            string id = FormattableString.Invariant($"u-{checked(++requestNumber)}");
                            if (pendingIds.Count >= 8) throw new InvalidDataException("Too many pending UI requests.");
                            pendingIds.Add(id);
                            await SendAsync(pipe, new { type = "disengage", version = selectedVersion, id,
                                timestamp = QpcNanoseconds(), payload = new { } }, cancellation);
                            if (!pendingRead.IsCompleted) continue;
                        }
                        if (!pendingRead.IsCompleted && engageSignal.Task.IsCompletedSuccessfully)
                        {
                            PendingEngage request = engageSignal.Task.Result;
                            engageSignal = new TaskCompletionSource<PendingEngage>(TaskCreationOptions.RunContinuationsAsynchronously);
                            Volatile.Write(ref _engageSignal, engageSignal);
                            ulong nowNs = QpcNanosecondsValue();
                            if (!signalCaution && selectedVersion == "1.3" && IsLive(epoch, generation) &&
                                Volatile.Read(ref _engageInvalidation) == request.Invalidation &&
                                request.RequestedNs <= nowNs && nowNs <= request.DeadlineNs)
                            {
                                string id = FormattableString.Invariant($"u-{checked(++requestNumber)}");
                                if (pendingIds.Count >= 8) throw new InvalidDataException("Too many pending UI requests.");
                                pendingIds.Add(id);
                                await SendAsync(pipe, new { type = "engage", version = selectedVersion, id,
                                    timestamp = QpcNanoseconds(), payload = new { state_revision = request.Revision } }, cancellation);
                            }
                            continue;
                        }
                        if (!pendingRead.IsCompleted) continue;
                        byte[] data = await pendingRead;
                        pendingRead = null;
                        if (!IsCurrentEpoch(epoch)) break;
                        string type = UiStatusProtocol.ReadType(data, out string messageVersion, out string messageId);
                        if (!messageVersion.StartsWith("1.", StringComparison.Ordinal))
                            throw new InvalidDataException("Unsupported UI protocol major version.");
                        if (type == "status")
                        {
                            bool response = messageId.StartsWith("u-", StringComparison.Ordinal);
                            if (response && !pendingIds.Remove(messageId))
                                throw new InvalidDataException("Unmatched UI status response.");
                            UiStatus status = UiStatusProtocol.ParseStatus(data, selectedVersion,
                                response ? messageId : null);
                            if (status.HasAgreedVersion)
                            {
                                signalCaution = status.Perception?.SignalCaution is not null;
                                if (signalCaution) CancelPendingEngage();
                            }
                            if (!Publish(epoch, generation, PipeEventKind.Status, status)) break;
                        }
                        else if (type == "config") continue;
                        else if (type == "error") throw new InvalidDataException("UI service error.");
                    }
                }
                finally
                {
                    Volatile.Write(ref _liveEpoch, 0);
                    Volatile.Write(ref _liveGeneration, 0);
                    Volatile.Write(ref _disengageSignal, null);
                    Volatile.Write(ref _engageSignal, null);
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
