// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using ETS2AP.Ui;

internal static class ConnectorUninstallChecks
{
    internal static void Run()
    {
        string root = Path.Combine(Path.GetTempPath(), "ETS2AP-Uninstall-" + Guid.NewGuid().ToString("N"));
        string win64 = Path.Combine(root, "bin", "win_x64");
        string plugins = Path.Combine(win64, "plugins");
        Directory.CreateDirectory(plugins);
        try
        {
            File.WriteAllBytes(Path.Combine(win64, "eurotrucks2.exe"), [0x4d, 0x5a]);
            byte[] plugin = [0x4d, 0x5a, 1, 2, 3];
            byte[] input = [0x4d, 0x5a, 4, 5, 6];
            byte[] foreign = [0x4d, 0x5a, 9, 9, 9];
            string pluginPath = Path.Combine(plugins, "ets2ap_plugin.dll");
            string inputPath = Path.Combine(plugins, "ets2ap_input.dll");
            File.WriteAllBytes(pluginPath, plugin);
            File.WriteAllBytes(inputPath, foreign);
            DownloadedConnectorPackage package = Package(plugin, input);

            Require(ConnectorUninstaller.RemoveVerifiedPackage(root, package, () => false) ==
                ConnectorUninstaller.UnverifiedFilesExitCode, "Unknown DLL must refuse the entire removal.");
            Require(File.ReadAllBytes(pluginPath).SequenceEqual(plugin) &&
                File.ReadAllBytes(inputPath).SequenceEqual(foreign) &&
                !Directory.EnumerateFiles(plugins, "*.disabled").Any(),
                "An unknown file and its verified sibling must remain unchanged.");

            File.WriteAllBytes(inputPath, input);
            Require(ConnectorUninstaller.RemoveVerifiedPackage(root, package, () => true) ==
                ConnectorInstaller.GameRunningExitCode, "A running game must block removal.");
            Require(File.Exists(pluginPath) && File.Exists(inputPath), "Game-running refusal must keep both files.");
            int polls = 0;
            bool interrupted = false;
            try { _ = ConnectorUninstaller.RemoveVerifiedPackage(root, package, () => ++polls >= 4); }
            catch (IOException) { interrupted = true; }
            Require(interrupted && polls >= 4 && File.ReadAllBytes(pluginPath).SequenceEqual(plugin) &&
                File.ReadAllBytes(inputPath).SequenceEqual(input) &&
                !Directory.EnumerateFiles(plugins, "*.disabled").Any(),
                "An interruption after the first move must restore the original names and bytes.");
            Require(ConnectorUninstaller.RemoveVerifiedPackage(root, package, () => false) == 0,
                "A matching verified package should be removed from active plugin names.");
            string[] disabled = Directory.GetFiles(plugins, "*.disabled");
            Require(!File.Exists(pluginPath) && !File.Exists(inputPath) && disabled.Length == 2,
                "Removal must retain both DLLs as disabled backups.");
            Require(disabled.Any(path => File.ReadAllBytes(path).SequenceEqual(plugin)) &&
                disabled.Any(path => File.ReadAllBytes(path).SequenceEqual(input)),
                "Disabled backups must preserve the verified bytes.");
            Require(ConnectorUninstaller.RemoveVerifiedPackage(root, package, () => false) ==
                ConnectorUninstaller.NothingInstalledExitCode, "A second removal must report no active files.");
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    private static DownloadedConnectorPackage Package(byte[] plugin, byte[] input)
    {
        var files = new[] { (Name: "ets2ap_plugin.dll", Bytes: plugin), (Name: "ets2ap_input.dll", Bytes: input) };
        using var memory = new MemoryStream();
        using (var zip = new ZipArchive(memory, ZipArchiveMode.Create, leaveOpen: true))
        {
            foreach (var file in files)
            {
                using Stream stream = zip.CreateEntry("plugins/" + file.Name).Open();
                stream.Write(file.Bytes);
            }
            byte[] manifest = JsonSerializer.SerializeToUtf8Bytes(new
            {
                format = 1, version = "1.2.3",
                files = files.Select(file => new { name = file.Name, sha256 = Convert.ToHexString(SHA256.HashData(file.Bytes)) })
            });
            using Stream entry = zip.CreateEntry("manifest.json").Open();
            entry.Write(manifest);
        }
        byte[] archive = memory.ToArray();
        return new DownloadedConnectorPackage("1.2.3", Convert.ToHexString(SHA256.HashData(archive)), archive);
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
