// Edited by: OpenAI-Codex_Responsible: Source_Code
// Edited by: OpenAI-Codex_Source_Code
using System.IO;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Reflection;
using Microsoft.Win32;

namespace ETS2AP.Ui;

internal sealed class InstalledConnectorRepairException(string message, Exception? cause = null)
    : IOException(message, cause)
{
    internal const int ExitCode = 14;
}

internal sealed record DownloadedConnectorPackage(string Version, string Sha256, byte[] Archive)
{
    internal bool FromMsi { get; init; }

    internal IReadOnlyDictionary<string, byte[]> ReadVerifiedFiles()
    {
        try
        {
            if (Sha256.Length != 64 || !Sha256.All(Uri.IsHexDigit) ||
                !CryptographicOperations.FixedTimeEquals(SHA256.HashData(Archive), Convert.FromHexString(Sha256)))
                throw new InvalidDataException("Connector package digest is invalid.");
            return ConnectorPackage.ReadValidated(Archive, Version);
        }
        catch (Exception error) when (FromMsi && error is (InvalidDataException or IOException or FormatException))
        {
            // This validation only touches package bytes, never files in the selected game folder.
            throw new InstalledConnectorRepairException("The installed connector package failed verification.", error);
        }
    }
}

internal sealed class ConnectorReleaseClient
{
    // Edited by: OpenAI-Codex_driver_authorization
    private const string ReleaseTagUrl = "https://api.github.com/repos/KingsleyHK0323/Euro_Truck_Simulator_2_Auto_Pilot/releases/tags/v";
    private const int MaximumMetadataBytes = 2 * 1024 * 1024;
    private static readonly HttpClient DefaultClient = CreateClient();
    private readonly HttpClient _client;
    private readonly string _version;

    internal static async Task<DownloadedConnectorPackage> GetMatchingForHelperAsync(CancellationToken cancellationToken)
    {
        Assembly app = typeof(ConnectorReleaseClient).Assembly;
        string version = app.GetCustomAttribute<AssemblyInformationalVersionAttribute>()
            ?.InformationalVersion.Split('+')[0] ?? string.Empty;
        var source = app.GetCustomAttributes<AssemblyMetadataAttribute>()
            .SingleOrDefault(attribute => attribute.Key == "ConnectorPackageSource");
        if (source is null)
            return await new ConnectorReleaseClient(DefaultClient, version).DownloadMatchingAsync(cancellationToken)
                .ConfigureAwait(false);
        if (source.Value != "msi-v1")
            throw new InstalledConnectorRepairException("Unsupported installed connector package source.");

        try
        {
            return await ReadInstalledPackageAsync(version, cancellationToken).ConfigureAwait(false);
        }
        catch (Exception error) when (error is InvalidDataException or FileNotFoundException or DirectoryNotFoundException)
        {
            throw new InstalledConnectorRepairException("The installed connector package or its registration is invalid.", error);
        }
    }

    private static async Task<DownloadedConnectorPackage> ReadInstalledPackageAsync(string version, CancellationToken cancellationToken)
    {
        using RegistryKey machine = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64);
        using RegistryKey key = machine.OpenSubKey(@"Software\Kingsley\ETS2 Auto Pilot")
            ?? throw new InvalidDataException("Installed connector registration is missing.");
        string RegisteredString(string name) =>
            key.GetValue(name, null, RegistryValueOptions.DoNotExpandEnvironmentNames) is string value &&
            key.GetValueKind(name) == RegistryValueKind.String
                ? value : throw new InvalidDataException($"Invalid installed connector registration: {name}.");

        string root = Path.TrimEndingDirectorySeparator(AppContext.BaseDirectory);
        if (!string.Equals(root, Path.TrimEndingDirectorySeparator(RegisteredString("InstallLocation")),
                StringComparison.OrdinalIgnoreCase) || RegisteredString("ConnectorVersion") != version)
            throw new InvalidDataException("Installed connector registration does not match this application.");
        string digest = RegisteredString("ConnectorSha256");
        if (digest.Length != 64 || !digest.All(Uri.IsHexDigit))
            throw new InvalidDataException("Invalid installed connector digest.");

        using var file = File.OpenRead(Path.Combine(root, "connector.zip"));
        long length = file.Length;
        if (length is <= 0 or > ConnectorPackage.MaximumArchiveBytes)
            throw new InvalidDataException("Installed connector ZIP exceeds its size limit or is empty.");
        byte[] archive = await ReadBoundedAsync(file, checked((int)length), cancellationToken)
            .ConfigureAwait(false);
        if (!CryptographicOperations.FixedTimeEquals(SHA256.HashData(archive), Convert.FromHexString(digest)))
            throw new InvalidDataException("Installed connector ZIP does not match its registered SHA-256.");
        return new DownloadedConnectorPackage(version, digest, archive) { FromMsi = true };
    }

    internal ConnectorReleaseClient(HttpClient client, string version)
    {
        if (!ConnectorReleaseAssetSelector.IsStableVersion(version))
            throw new InvalidDataException("This app has no stable connector release version.");
        _client = client;
        _version = version;
    }

    public async Task<DownloadedConnectorPackage> DownloadMatchingAsync(CancellationToken cancellationToken)
    {
        using var metadataRequest = new HttpRequestMessage(HttpMethod.Get, ReleaseTagUrl + _version);
        metadataRequest.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));
        metadataRequest.Headers.TryAddWithoutValidation("X-GitHub-Api-Version", "2022-11-28");
        using HttpResponseMessage metadataResponse = await _client.SendAsync(metadataRequest,
            HttpCompletionOption.ResponseHeadersRead, cancellationToken).ConfigureAwait(false);
        metadataResponse.EnsureSuccessStatusCode();
        string releasesJson = Encoding.UTF8.GetString(await ReadBoundedAsync(
            await metadataResponse.Content.ReadAsStreamAsync(cancellationToken).ConfigureAwait(false),
            MaximumMetadataBytes, cancellationToken).ConfigureAwait(false));
        ConnectorReleaseAsset asset = ConnectorReleaseAssetSelector.SelectMatching(releasesJson, _version);

        using HttpResponseMessage packageResponse = await _client.GetAsync(asset.DownloadUri,
            HttpCompletionOption.ResponseHeadersRead, cancellationToken).ConfigureAwait(false);
        packageResponse.EnsureSuccessStatusCode();
        if (packageResponse.Content.Headers.ContentLength is long contentLength && contentLength != asset.Size)
            throw new InvalidDataException("Connector ZIP length does not match GitHub release metadata.");

        byte[] archive = await ReadBoundedAsync(
            await packageResponse.Content.ReadAsStreamAsync(cancellationToken).ConfigureAwait(false),
            checked((int)asset.Size), cancellationToken).ConfigureAwait(false);
        if (archive.LongLength != asset.Size)
            throw new InvalidDataException("Connector ZIP length does not match GitHub release metadata.");

        string actualDigest = Convert.ToHexString(SHA256.HashData(archive)).ToLowerInvariant();
        if (!CryptographicOperations.FixedTimeEquals(
            Convert.FromHexString(actualDigest), Convert.FromHexString(asset.Sha256)))
            throw new InvalidDataException("Connector ZIP does not match the GitHub SHA-256 digest.");

        return new DownloadedConnectorPackage(asset.Version, actualDigest, archive);
    }

    private static HttpClient CreateClient()
    {
        var client = new HttpClient { Timeout = TimeSpan.FromSeconds(45) };
        client.DefaultRequestHeaders.UserAgent.ParseAdd("ETS2AP-Desktop/0.1");
        return client;
    }

    private static async Task<byte[]> ReadBoundedAsync(Stream input, int maximumBytes, CancellationToken cancellationToken)
    {
        using var output = new MemoryStream();
        byte[] buffer = new byte[81920];
        int read;
        while ((read = await input.ReadAsync(buffer, cancellationToken).ConfigureAwait(false)) > 0)
        {
            if (output.Length + read > maximumBytes)
                throw new InvalidDataException("Connector data exceeds its size limit.");
            output.Write(buffer, 0, read);
        }
        return output.ToArray();
    }
}
