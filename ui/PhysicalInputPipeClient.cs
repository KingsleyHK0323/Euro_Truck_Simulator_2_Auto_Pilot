// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex_driver_authorization
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.Principal;

namespace ETS2AP.Ui;

internal sealed class PhysicalInputPipeClient : IDisposable
{
    private const string PipeName = "ETS2AP_PhysicalInput_v1";
    private readonly string? _trustedServerImage;
    private readonly CancellationTokenSource _cancellation = new();
    private readonly SemaphoreSlim _publishSignal = new(0, 1);
    private readonly object _stateLock = new();
    private readonly DriverAssistSession _session;
    private Task? _worker;
    private bool _rawInputAvailable;
    private bool _manualInputActive = true;
    private bool _uiAuthorized;
    private ulong _observedNs;
    private long _observedConnection;
    private int _verifiedGamePid;
    private bool _disposed;
    internal bool OwnsGameWindow(nint window)
    {
        int verified = Volatile.Read(ref _verifiedGamePid);
        return verified > 0 && window != 0 && GetWindowThreadProcessId(window, out uint pid) != 0 &&
            pid == (uint)verified;
    }

    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(nint window, out uint pid);

    internal PhysicalInputPipeClient(string? trustedServerImage, DriverAssistSession session)
    {
        _trustedServerImage = CanonicalPathOrNull(trustedServerImage);
        _session = session;
    }

    internal void Start()
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        _worker ??= Task.Run(() => RunAsync(_cancellation.Token));
    }

    internal void Publish(bool rawInputAvailable, bool manualInputActive, ulong observedNs,
        bool focused, bool frameValid, bool monitorHealthy, bool pollSkippedForFocus = false)
    {
        (long connection, bool authorized) = _session.ObserveInput(observedNs, focused,
            frameValid, monitorHealthy, manualInputActive, pollSkippedForFocus);
        lock (_stateLock)
        {
            _rawInputAvailable = rawInputAvailable;
            _manualInputActive = !rawInputAvailable || manualInputActive;
            _observedNs = observedNs;
            _observedConnection = connection;
            _uiAuthorized = authorized && rawInputAvailable && !manualInputActive;
        }
        try { _publishSignal.Release(); }
        catch (SemaphoreFullException) { }
    }

    private async Task RunAsync(CancellationToken cancellation)
    {
        while (!cancellation.IsCancellationRequested)
        {
            long connection = 0;
            try
            {
                if (_trustedServerImage is null)
                    throw new UnauthorizedAccessException("No trusted control server image is configured.");

                using var pipe = new NamedPipeClientStream(".", PipeName, PipeDirection.Out,
                    PipeOptions.Asynchronous);
                await pipe.ConnectAsync(1000, cancellation);
                if (!VerifyServer(pipe, out uint gamePid))
                    throw new UnauthorizedAccessException("Untrusted physical-input pipe server.");

                ulong connectedAtNs = ClockNow();
                connection = _session.Connect(connectedAtNs);
                if (connection == 0) break;
                Volatile.Write(ref _verifiedGamePid, checked((int)gamePid));
                ulong sequence = 0;
                ulong lastObservationNs = 0;
                while (!cancellation.IsCancellationRequested)
                {
                    await _publishSignal.WaitAsync(cancellation);
                    bool available;
                    bool manual;
                    bool authorized;
                    ulong observedNs;
                    long observedConnection;
                    lock (_stateLock)
                    {
                        available = _rawInputAvailable;
                        manual = _manualInputActive;
                        authorized = _uiAuthorized;
                        observedNs = _observedNs;
                        observedConnection = _observedConnection;
                    }

                    if (observedConnection != connection || observedNs <= connectedAtNs ||
                        observedNs <= lastObservationNs) continue;
                    ulong nowNs = ClockNow();
                    if (nowNs == 0 || observedNs > nowNs)
                    {
                        _session.ClockFault();
                        throw new InvalidOperationException("Invalid physical-input observation clock.");
                    }
                    if (nowNs - observedNs >= 250_000_000UL)
                    {
                        _session.Cancel();
                        continue;
                    }
                    authorized = sequence != 0 && authorized &&
                        _session.IsAuthorized(connection, observedNs, nowNs);
                    byte[] frame = PhysicalInputPipeProtocolV2.CreateFrame(
                        checked(++sequence), available, manual, observedNs, authorized);
                    await pipe.WriteAsync(frame, cancellation);
                    await pipe.FlushAsync(cancellation);
                    lastObservationNs = observedNs;
                    if (sequence == 1) _session.BaselineSent(connection);
                    if (authorized) _session.GrantSent(connection, observedNs);
                }
            }
            catch (Exception error) when (error is IOException or TimeoutException or
                UnauthorizedAccessException or InvalidOperationException or
                OperationCanceledException or OverflowException)
            {
                if (connection != 0)
                {
                    _session.Disconnect(connection);
                    connection = 0;
                }
                if (cancellation.IsCancellationRequested) break;
                try { await Task.Delay(500, cancellation); }
                catch (OperationCanceledException) { break; }
            }
            finally
            {
                Volatile.Write(ref _verifiedGamePid, 0);
                if (connection != 0) _session.Disconnect(connection);
            }
        }
    }

    private ulong ClockNow()
    {
        try { return UiPipeClient.QpcNanosecondsValue(); }
        catch (Exception error) when (error is OverflowException or InvalidOperationException)
        {
            _session.ClockFault();
            throw;
        }
    }

    private bool VerifyServer(NamedPipeClientStream pipe, out uint pid)
    {
        if (!GetNamedPipeServerProcessId(pipe.SafePipeHandle.DangerousGetHandle(), out pid) || pid == 0)
            return false;
        try
        {
            using Process process = Process.GetProcessById((int)pid);
            string? image = process.MainModule?.FileName;
            if (image is null || CanonicalPathOrNull(image) != _trustedServerImage) return false;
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

    internal static string? CanonicalPathOrNull(string? path)
    {
        if (string.IsNullOrWhiteSpace(path)) return null;
        try
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read,
                FileShare.ReadWrite | FileShare.Delete);
            var buffer = new char[32768];
            uint length = GetFinalPathNameByHandleW(stream.SafeFileHandle.DangerousGetHandle(),
                buffer, (uint)buffer.Length, 0x00000002);
            if (length == 0 || length >= buffer.Length) return null;
            return new string(buffer, 0, (int)length).ToUpperInvariant();
        }
        catch (Exception error) when (error is ArgumentException or IOException or
            UnauthorizedAccessException or NotSupportedException)
        {
            return null;
        }
    }

    public void Dispose()
    {
        if (_disposed) return;
        _disposed = true;
        _cancellation.Cancel();
        try { _worker?.GetAwaiter().GetResult(); }
        catch (OperationCanceledException) { }
        _publishSignal.Dispose();
        _cancellation.Dispose();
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
    private static extern uint GetFinalPathNameByHandleW(nint file, [Out] char[] path,
        uint length, uint flags);
}
