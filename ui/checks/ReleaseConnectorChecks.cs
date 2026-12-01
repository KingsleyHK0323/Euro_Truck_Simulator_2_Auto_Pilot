// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_Source_Code
using System.IO;
using System.Security.Cryptography;
using ETS2AP.Ui;

internal static class ReleaseConnectorChecks
{
    internal static void Run(string version, string archivePath, string builtPluginPath)
    {
        byte[] archive = File.ReadAllBytes(archivePath);
        var package = new DownloadedConnectorPackage(version, Convert.ToHexString(SHA256.HashData(archive)), archive);
        byte[] builtPlugin = File.ReadAllBytes(builtPluginPath);
        DirectoryInfo game = Directory.CreateTempSubdirectory("ETS2AP-ReleaseConnector-");
        try
        {
            string win64 = Path.Combine(game.FullName, "bin", "win_x64");
            string plugins = Directory.CreateDirectory(Path.Combine(win64, "plugins")).FullName;
            File.WriteAllBytes(Path.Combine(win64, "eurotrucks2.exe"), [0x4d, 0x5a]);
            string unrelated = Path.Combine(plugins, "other-plugin.dll");
            byte[] sentinel = [0x4d, 0x5a, 0x73, 0x42];
            File.WriteAllBytes(unrelated, sentinel);
            string installed = Path.Combine(plugins, "ets2ap_plugin.dll");

            for (int attempt = 1; attempt <= 2; attempt++)
            {
                ConnectorInstaller.InstallPackageForChecks(game.FullName, package, () => false);
                if (!File.ReadAllBytes(installed).SequenceEqual(builtPlugin))
                    throw new InvalidDataException($"Install {attempt} did not match the DLL from this build.");
                if (!File.ReadAllBytes(unrelated).SequenceEqual(sentinel))
                    throw new InvalidDataException($"Install {attempt} changed an unrelated plugin.");
            }

            if (ConnectorUninstaller.RemoveVerifiedPackage(game.FullName, package, () => false) != 0 ||
                File.Exists(installed))
                throw new InvalidDataException("Verified removal left the connector active or reported an error.");
            string backup = Directory.GetFiles(plugins, "*-ets2ap_plugin.dll.disabled").Single();
            if (!File.ReadAllBytes(backup).SequenceEqual(builtPlugin))
                throw new InvalidDataException("The disabled backup does not match the built DLL.");
            if (!File.ReadAllBytes(unrelated).SequenceEqual(sentinel))
                throw new InvalidDataException("Verified removal changed an unrelated plugin.");
            if (ConnectorUninstaller.RemoveVerifiedPackage(game.FullName, package, () => false) !=
                ConnectorUninstaller.NothingInstalledExitCode)
                throw new InvalidDataException("Repeated removal did not report that the connector was already removed.");
            if (!File.ReadAllBytes(unrelated).SequenceEqual(sentinel))
                throw new InvalidDataException("Repeated removal changed an unrelated plugin.");
        }
        finally
        {
            game.Delete(recursive: true);
        }
    }
}
