// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System.Buffers.Binary;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace ETS2AP.Ui;

internal static class ConnectorUninstaller
{
    private const string HelperSwitch = "--uninstall-connector-elevated";
    internal const int UnverifiedFilesExitCode = 11;
    internal const int NothingInstalledExitCode = 12;
    internal const int IncompleteRollbackExitCode = 13;
    private static readonly string[] KnownNames = ["ets2ap_plugin.dll", "ets2ap_input.dll"];

    internal static bool IsHelperInvocation(string[] args) =>
        args.Length > 0 && string.Equals(args[0], HelperSwitch, StringComparison.Ordinal);

    internal static async Task<int> LaunchElevatedAsync(string gameFolder, CancellationToken cancellationToken)
    {
        string executable = Environment.ProcessPath ?? throw new InvalidOperationException("Application path is unavailable.");
        var start = new ProcessStartInfo(executable)
        {
            UseShellExecute = true, Verb = "runas",
            WorkingDirectory = Path.GetDirectoryName(executable) ?? Environment.CurrentDirectory
        };
        start.ArgumentList.Add(HelperSwitch);
        start.ArgumentList.Add(gameFolder);
        using Process process = Process.Start(start) ?? throw new InvalidOperationException("Uninstaller did not start.");
        await process.WaitForExitAsync(cancellationToken).ConfigureAwait(false);
        return process.ExitCode;
    }

    internal static int RunElevatedHelper(string[] args)
    {
        if (args.Length != 2 || !IsHelperInvocation(args)) return 2;
        try
        {
            using WindowsIdentity identity = WindowsIdentity.GetCurrent();
            if (!new WindowsPrincipal(identity).IsInRole(WindowsBuiltInRole.Administrator))
                throw new UnauthorizedAccessException("Administrator permission is required.");
            if (ConnectorInstaller.IsGameRunning()) return ConnectorInstaller.GameRunningExitCode;
            DownloadedConnectorPackage package = new ConnectorReleaseClient()
                .DownloadMatchingAsync(CancellationToken.None).GetAwaiter().GetResult();
            return RemoveVerifiedPackage(args[1], package, ConnectorInstaller.IsGameRunning);
        }
        catch (IncompleteRollbackException) { return IncompleteRollbackExitCode; }
        catch (Exception error) when (error is IOException or InvalidDataException or UnauthorizedAccessException or
            ArgumentException or CryptographicException or InvalidOperationException or Win32Exception or
            HttpRequestException or TaskCanceledException or AggregateException)
        {
            return 1;
        }
    }

    internal static int RemoveVerifiedPackage(string gameFolder, DownloadedConnectorPackage package,
        Func<bool> isGameRunning)
    {
        if (package.Sha256.Length != 64 || package.Sha256.Any(character => !Uri.IsHexDigit(character)) ||
            !CryptographicOperations.FixedTimeEquals(SHA256.HashData(package.Archive), Convert.FromHexString(package.Sha256)))
            throw new InvalidDataException("Connector package digest is invalid.");
        IReadOnlyDictionary<string, byte[]> expected = ConnectorPackage.ReadValidated(package.Archive, package.Version);
        string gameRoot = Path.GetFullPath(gameFolder);
        string win64 = Path.Combine(gameRoot, "bin", "win_x64");
        string pluginDirectory = Path.Combine(win64, "plugins");
        if (isGameRunning()) return ConnectorInstaller.GameRunningExitCode;
        if (!Directory.Exists(pluginDirectory)) return NothingInstalledExitCode;
        using IDisposable lease = ConnectorInstaller.LockDirectoryTreeForUninstall(pluginDirectory);
        if (!File.Exists(Path.Combine(win64, "eurotrucks2.exe")))
            throw new InvalidDataException("Selected folder is not an ETS2 installation.");

        var open = new List<OwnedFile>();
        try
        {
            foreach (string name in KnownNames)
            {
                string target = Path.Combine(pluginDirectory, name);
                if (!File.Exists(target))
                {
                    if (Directory.Exists(target)) return UnverifiedFilesExitCode;
                    continue;
                }
                if (!expected.TryGetValue(name, out byte[]? expectedBytes)) return UnverifiedFilesExitCode;
                SafeFileHandle handle = CreateFileW(target, 0x80000000U | 0x00010000U, 0x00000001U,
                    IntPtr.Zero, 3, 0x00200000U, IntPtr.Zero);
                if (handle.IsInvalid)
                {
                    int error = Marshal.GetLastWin32Error();
                    handle.Dispose();
                    throw new Win32Exception(error, "Cannot lock a connector file.");
                }
                FileStream stream;
                try { stream = new FileStream(handle, FileAccess.Read); }
                catch { handle.Dispose(); throw; }
                var item = new OwnedFile(target, stream);
                open.Add(item);
                if (!GetFileInformationByHandle(handle, out FileInformation info) ||
                    (info.FileAttributes & (0x00000400U | 0x00000010U)) != 0 ||
                    stream.Length != expectedBytes.LongLength ||
                    !CryptographicOperations.FixedTimeEquals(SHA256.HashData(stream), SHA256.HashData(expectedBytes)))
                    return UnverifiedFilesExitCode;
            }
            if (open.Count == 0) return NothingInstalledExitCode;
            if (isGameRunning()) return ConnectorInstaller.GameRunningExitCode;

            var moved = new List<OwnedFile>();
            try
            {
                foreach (OwnedFile item in open)
                {
                    if (isGameRunning()) throw new IOException("The game started during connector removal.");
                    string disabled = Path.Combine(pluginDirectory,
                        $".ets2ap-removed-{Guid.NewGuid():N}-{Path.GetFileName(item.OriginalPath)}.disabled");
                    RenameByHandle(item.Stream.SafeFileHandle, disabled);
                    moved.Add(item);
                }
            }
            catch (Exception error) when (error is IOException or Win32Exception or UnauthorizedAccessException)
            {
                bool rollbackFailed = false;
                foreach (OwnedFile item in moved.AsEnumerable().Reverse())
                {
                    try { RenameByHandle(item.Stream.SafeFileHandle, item.OriginalPath); }
                    catch (Exception rollback) when (rollback is IOException or Win32Exception or UnauthorizedAccessException)
                    { rollbackFailed = true; }
                }
                if (rollbackFailed) throw new IncompleteRollbackException(error);
                throw;
            }
            return 0;
        }
        finally
        {
            foreach (OwnedFile item in open) item.Stream.Dispose();
        }
    }

    private static void RenameByHandle(SafeFileHandle file, string destination)
    {
        byte[] name = Encoding.Unicode.GetBytes(Path.GetFullPath(destination));
        int rootOffset = IntPtr.Size == 8 ? 8 : 4;
        int lengthOffset = rootOffset + IntPtr.Size;
        int nameOffset = lengthOffset + 4;
        byte[] info = new byte[checked(nameOffset + name.Length + 2)];
        BinaryPrimitives.WriteInt32LittleEndian(info.AsSpan(lengthOffset), name.Length);
        name.CopyTo(info, nameOffset);
        IntPtr buffer = Marshal.AllocHGlobal(info.Length);
        try
        {
            Marshal.Copy(info, 0, buffer, info.Length);
            if (!SetFileInformationByHandle(file, 3, buffer, (uint)info.Length))
                throw new Win32Exception(Marshal.GetLastWin32Error(), "Cannot move a verified connector file.");
        }
        finally { Marshal.FreeHGlobal(buffer); }
    }

    private sealed record OwnedFile(string OriginalPath, FileStream Stream);
    private sealed class IncompleteRollbackException(Exception inner) : IOException("Connector rollback is incomplete.", inner) { }

    [DllImport("kernel32.dll", EntryPoint = "CreateFileW", CharSet = CharSet.Unicode, SetLastError = true, ExactSpelling = true)]
    private static extern SafeFileHandle CreateFileW(string fileName, uint access, uint share, IntPtr security,
        uint creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", SetLastError = true, ExactSpelling = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetFileInformationByHandle(SafeFileHandle file, out FileInformation information);
    [DllImport("kernel32.dll", SetLastError = true, ExactSpelling = true)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool SetFileInformationByHandle(SafeFileHandle file, int infoClass, IntPtr info, uint size);

    [StructLayout(LayoutKind.Sequential)]
    private struct FileInformation
    {
        public uint FileAttributes;
        public System.Runtime.InteropServices.ComTypes.FILETIME CreationTime;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastAccessTime;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWriteTime;
        public uint VolumeSerialNumber, FileSizeHigh, FileSizeLow, NumberOfLinks, FileIndexHigh, FileIndexLow;
    }
}
