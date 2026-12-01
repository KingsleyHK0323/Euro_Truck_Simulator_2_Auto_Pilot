// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
using System.IO;
using ETS2AP.Ui;

internal static class SteamGameLocatorChecks
{
    internal static void Run()
    {
        string root = Path.Combine(Path.GetTempPath(), "ETS2AP-Steam-" + Guid.NewGuid().ToString("N"));
        string steam = Path.Combine(root, "steam");
        string library = Path.Combine(root, "library");
        string steamApps = Path.Combine(steam, "steamapps");
        string libraryApps = Path.Combine(library, "steamapps");
        string game = Path.Combine(libraryApps, "common", "ETS2 custom");
        Directory.CreateDirectory(steamApps);
        Directory.CreateDirectory(Path.Combine(game, "bin", "win_x64"));
        try
        {
            File.WriteAllText(Path.Combine(steamApps, "libraryfolders.vdf"),
                "\"libraryfolders\"\n{\n\"1\"\n{\n\"path\" \"" +
                library.Replace("\\", "\\\\") + "\"\n}\n}\n");
            string manifest = Path.Combine(libraryApps, "appmanifest_227300.acf");
            File.WriteAllText(manifest, "\"AppState\"\n{\n\"appid\" \"227300\"\n\"installdir\" \"ETS2 custom\"\n}\n");
            File.WriteAllBytes(Path.Combine(game, "bin", "win_x64", "eurotrucks2.exe"), [0x4d, 0x5a]);
            IReadOnlyList<string> found = SteamGameLocator.FindInstallationsFromRoots([steam]);
            Require(found.Count == 1 && string.Equals(found[0], game, StringComparison.OrdinalIgnoreCase),
                "A Steam library with a matching app manifest and executable should be detected.");
            File.WriteAllText(manifest, "\"AppState\"\n{\n\"appid\" \"227300\"\n\"installdir\" \"..\\\\outside\"\n}\n");
            Require(SteamGameLocator.FindInstallationsFromRoots([steam]).Count == 0,
                "A manifest path traversal must be ignored.");
            File.WriteAllText(manifest, "\"AppState\"\n{\n\"appid\" \"1\"\n\"installdir\" \"ETS2 custom\"\n}\n");
            Require(SteamGameLocator.FindInstallationsFromRoots([steam]).Count == 0,
                "A different Steam app id must be ignored.");
        }
        finally
        {
            if (Directory.Exists(root)) Directory.Delete(root, recursive: true);
        }
    }

    private static void Require(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
