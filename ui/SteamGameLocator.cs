// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_desktop_review
// Edited by: OpenAI-Codex
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using Microsoft.Win32;

namespace ETS2AP.Ui;

internal static class SteamGameLocator
{
    private const int MaximumVdfBytes = 1_048_576;
    private static readonly Regex LibraryPath = new(
        "(?m)^\\s*\\\"(?:path|[0-9]+)\\\"\\s*\\\"(?<value>(?:\\\\.|[^\\\"\\\\])*)\\\"",
        RegexOptions.CultureInvariant | RegexOptions.IgnoreCase, TimeSpan.FromMilliseconds(250));
    private static readonly Regex InstallDirectory = new(
        "(?m)^\\s*\\\"installdir\\\"\\s*\\\"(?<value>(?:\\\\.|[^\\\"\\\\])*)\\\"",
        RegexOptions.CultureInvariant | RegexOptions.IgnoreCase, TimeSpan.FromMilliseconds(250));
    private static readonly Regex AppId = new(
        "(?m)^\\s*\\\"appid\\\"\\s*\\\"227300\\\"",
        RegexOptions.CultureInvariant | RegexOptions.IgnoreCase, TimeSpan.FromMilliseconds(250));

    internal static bool IsGameFolder(string? folder)
    {
        try
        {
            return !string.IsNullOrWhiteSpace(folder) &&
                File.Exists(Path.Combine(folder, "bin", "win_x64", "eurotrucks2.exe"));
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return false;
        }
    }

    internal static string? ResolveGameFolder(string? savedFolder, Func<IReadOnlyList<string>> findInstallations)
    {
        if (IsGameFolder(savedFolder)) return savedFolder;
        var installations = findInstallations();
        return installations is [var folder] && IsGameFolder(folder) ? folder : null;
    }

    internal static IReadOnlyList<string> FindInstallations()
    {
        var roots = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        try
        {
            using RegistryKey? steam = Registry.CurrentUser.OpenSubKey(@"Software\Valve\Steam");
            if (steam?.GetValue("SteamPath") is string configured) AddAbsolute(roots, configured);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or
            System.Security.SecurityException or ArgumentException) { }
        string programFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86);
        if (!string.IsNullOrEmpty(programFiles)) AddAbsolute(roots, Path.Combine(programFiles, "Steam"));
        return FindInstallationsFromRoots(roots);
    }

    internal static IReadOnlyList<string> FindInstallationsFromRoots(IEnumerable<string> configuredRoots)
    {
        var roots = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string root in configuredRoots) AddAbsolute(roots, root);
        var libraries = new HashSet<string>(roots, StringComparer.OrdinalIgnoreCase);
        foreach (string root in roots)
        {
            string? vdf = ReadBounded(Path.Combine(root, "steamapps", "libraryfolders.vdf"));
            if (vdf is null) continue;
            try
            {
                foreach (Match match in LibraryPath.Matches(vdf))
                    AddAbsolute(libraries, DecodeValue(match.Groups["value"].Value));
            }
            catch (RegexMatchTimeoutException) { }
        }

        var games = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (string library in libraries)
        {
            string steamApps = Path.Combine(library, "steamapps");
            string? manifest = ReadBounded(Path.Combine(steamApps, "appmanifest_227300.acf"));
            if (manifest is null) continue;
            try
            {
                if (!AppId.IsMatch(manifest)) continue;
                MatchCollection entries = InstallDirectory.Matches(manifest);
                if (entries.Count != 1) continue;
                string directory = DecodeValue(entries[0].Groups["value"].Value);
                if (string.IsNullOrWhiteSpace(directory) || directory is "." or ".." ||
                    directory.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0 ||
                    directory.Contains(Path.DirectorySeparatorChar) || directory.Contains(Path.AltDirectorySeparatorChar))
                    continue;
                string gameRoot = Path.GetFullPath(Path.Combine(steamApps, "common", directory));
                if (IsGameFolder(gameRoot))
                    games.Add(gameRoot);
            }
            catch (Exception error) when (error is ArgumentException or NotSupportedException or
                PathTooLongException or RegexMatchTimeoutException) { }
        }
        return games.OrderBy(path => path, StringComparer.OrdinalIgnoreCase).ToArray();
    }

    private static void AddAbsolute(HashSet<string> paths, string value)
    {
        try
        {
            if (!Path.IsPathFullyQualified(value)) return;
            string full = Path.TrimEndingDirectorySeparator(Path.GetFullPath(value));
            string? root = Path.GetPathRoot(full);
            if (root is { Length: 3 } && char.IsAsciiLetter(root[0]) && root[1] == ':') paths.Add(full);
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException or PathTooLongException) { }
    }

    private static string? ReadBounded(string path)
    {
        try
        {
            using var input = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            if (input.Length > MaximumVdfBytes) return null;
            byte[] bytes = new byte[MaximumVdfBytes + 1];
            int total = 0, count;
            while (total < bytes.Length && (count = input.Read(bytes, total, bytes.Length - total)) != 0)
                total += count;
            if (total > MaximumVdfBytes) return null;
            return new UTF8Encoding(false, true).GetString(bytes, 0, total);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or
            ArgumentException or NotSupportedException or DecoderFallbackException) { return null; }
    }

    private static string DecodeValue(string value)
    {
        var output = new StringBuilder(value.Length);
        for (int index = 0; index < value.Length; index++)
        {
            char current = value[index];
            if (current == '\\' && index + 1 < value.Length && value[index + 1] is '\\' or '"')
                current = value[++index];
            output.Append(current);
        }
        return output.ToString();
    }
}
