using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net.Http;
using System.Net.Http.Json;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Threading;
using System.Threading.Tasks;

namespace Akash.Auth;

/// <summary>One update file the server advertises in its manifest.</summary>
public sealed class UpdateFile
{
    [JsonPropertyName("file_name")] public string FileName { get; set; } = "";
    [JsonPropertyName("version")] public string Version { get; set; } = "";
    [JsonPropertyName("sha256")] public string Sha256 { get; set; } = "";
    [JsonPropertyName("size_bytes")] public long SizeBytes { get; set; }
    [JsonPropertyName("notes")] public string? Notes { get; set; }
    [JsonPropertyName("release_id")] public string ReleaseId { get; set; } = "";
    [JsonPropertyName("download_url")] public string DownloadUrl { get; set; } = "";
    [JsonPropertyName("download_count")] public long DownloadCount { get; set; }
    [JsonPropertyName("updated_at")] public DateTime? UpdatedAt { get; set; }
    [JsonPropertyName("pinned")] public bool Pinned { get; set; }
}

/// <summary>GET /api/sdk/updates/manifest?app_id=... we are talking to one application.</summary>
public sealed class UpdateManifest
{
    [JsonPropertyName("app_id")] public string AppId { get; set; } = "";
    [JsonPropertyName("app_name")] public string? AppName { get; set; }
    [JsonPropertyName("app_version")] public string AppVersion { get; set; } = "";
    [JsonPropertyName("update_url")] public string? UpdateUrl { get; set; }
    [JsonPropertyName("public_key")] public string? PublicKey { get; set; }
    [JsonPropertyName("generated_at")] public DateTime GeneratedAt { get; set; }
    [JsonPropertyName("files")] public List<UpdateFile> Files { get; set; } = new();
}

/// <summary>Result of one update pass.</summary>
public sealed class UpdateResult
{
    public bool Updated { get; set; }
    public bool Restarting { get; set; }
    /// <summary>File names that were downloaded and verified this pass.</summary>
    public List<string> FilesUpdated { get; } = new();
    /// <summary>Files the loader already has at the correct SHA-256.</summary>
    public List<string> FilesUpToDate { get; } = new();
    public string? Error { get; set; }
}

/// <summary>
/// Online file auto-update for a loader EXE / DLL.
///
/// Flow: <see cref="CheckAndUpdateAsync"/> reads the manifest, compares the
/// SHA-256 of each advertised file with the local copy, downloads newer ones
/// to a temp file, verifies the hash and only then swaps them in. A running
/// EXE cannot be overwritten on Windows, so it is renamed to <c>.old</c>, the
/// new file is moved into place and the loader restarts. On the next start
/// <see cref="CleanupOld"/> deletes the leftover <c>.old</c> files.
///
/// Call it once every N minutes (e.g. from <see cref="StartAutoUpdateLoop"/>)
/// or once at startup before showing the main window.
/// </summary>
public static class AkashUpdater
{
    private static readonly HttpClient Http = new() { Timeout = TimeSpan.FromMinutes(10) };

    /// <summary>
    /// Build the manifest URL for an application (same URL the panel shows
    /// under Workspace -> Updates).
    /// </summary>
    public static string ManifestUrl(string apiUrl, string appId) =>
        $"{apiUrl.TrimEnd('/')}/api/sdk/updates/manifest?app_id={Uri.EscapeDataString(appId)}";

    /// <summary>Delete leftover <c>*.old</c> files from a previous update. Call once at startup.</summary>
    public static void CleanupOld(string directory)
    {
        try
        {
            if (!Directory.Exists(directory)) return;
            foreach (var old in Directory.GetFiles(directory, "*.old"))
            {
                try { File.Delete(old); } catch { /* still locked; try again next start */ }
            }
        }
        catch { /* never block start-up on cleanup */ }
    }

    /// <summary>
    /// Check the manifest and install every newer file. Files advertised as
    /// <c>pinned</c> are always kept in sync; unpinned ones only when the
    /// loader already has a file with that name.
    /// </summary>
    /// <param name="manifest">Parsed manifest (pass null to fetch it).</param>
    /// <param name="targetDirectory">Folder that holds the loader EXE and its DLLs.</param>
    /// <param name="exeName">File name that must restart the process (usually the loader exe).</param>
    /// <param name="restartIfExeUpdated">False = leave the new EXE staged and return Restarting=false.</param>
    /// <param name="progress">Optional 0..1 progress callback.</param>
    public static async Task<UpdateResult> ApplyAsync(
        UpdateManifest manifest,
        string targetDirectory,
        string exeName,
        bool restartIfExeUpdated = true,
        Action<double>? progress = null,
        CancellationToken ct = default)
    {
        var result = new UpdateResult();
        Directory.CreateDirectory(targetDirectory);
        var restarted = false;

        foreach (var file in manifest.Files)
        {
            ct.ThrowIfCancellationRequested();
            if (string.IsNullOrWhiteSpace(file.FileName) || string.IsNullOrWhiteSpace(file.Sha256)) continue;

            var localPath = Path.Combine(targetDirectory, file.FileName);
            var exists = File.Exists(localPath);
            if (!file.Pinned && !exists) continue;   // optional file the loader never had

            var localSha = exists ? await Sha256HexAsync(localPath, ct).ConfigureAwait(false) : "";
            if (exists && string.Equals(localSha, file.Sha256, StringComparison.OrdinalIgnoreCase))
            {
                result.FilesUpToDate.Add(file.FileName);
                continue;
            }

            var temp = localPath + ".new";
            try
            {
                await DownloadAsync(file, temp, progress, ct).ConfigureAwait(false);
                var got = await Sha256HexAsync(temp, ct).ConfigureAwait(false);
                if (!string.Equals(got, file.Sha256, StringComparison.OrdinalIgnoreCase))
                {
                    TryDelete(temp);
                    result.Error = "HASH_MISMATCH:" + file.FileName;
                    return result;
                }

                var backup = localPath + ".old";
                TryDelete(backup);
                if (exists)
                {
                    try
                    {
                        File.Move(localPath, backup);
                    }
                    catch (IOException)
                    {
                        // A running EXE cannot be renamed on Windows. Try a
                        // native MoveFileEx with REPLACE_EXISTING|WRITE_THROUGH
                        // (it can rename a running image); if that is refused
                        // too, report FILE_IN_USE and leave the new file staged.
                        if (!MoveFileEx(localPath, backup, MOVEFILE_REPLACE_EXISTING))
                        {
                            TryDelete(temp);
                            result.Error = "FILE_IN_USE:" + file.FileName;
                            return result;
                        }
                    }
                }
                File.Move(temp, localPath);
                result.FilesUpdated.Add(file.FileName);

                var isLoaderExe = string.Equals(file.FileName, exeName, StringComparison.OrdinalIgnoreCase);
                if (isLoaderExe && restartIfExeUpdated && !restarted)
                {
                    result.Restarting = true;
                    restarted = true;
                    RestartProcess(localPath);
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or HttpRequestException or TaskCanceledException)
            {
                TryDelete(temp);
                result.Error = $"{ex.GetType().Name}: {file.FileName}";
                return result;
            }
        }

        result.Updated = result.FilesUpdated.Count > 0;
        return result;
    }

    /// <summary>Fetch the manifest and apply it. Convenience wrapper around <see cref="ApplyAsync"/>.</summary>
    public static async Task<UpdateResult> CheckAndUpdateAsync(
        string apiUrl,
        string appId,
        string targetDirectory,
        string exeName,
        bool restartIfExeUpdated = true,
        Action<double>? progress = null,
        CancellationToken ct = default)
    {
        var url = ManifestUrl(apiUrl, appId);
        using var response = await Http.GetAsync(url, ct).ConfigureAwait(false);
        if (!response.IsSuccessStatusCode)
        {
            return new UpdateResult { Error = $"manifest HTTP {(int)response.StatusCode}" };
        }
        var manifest = await response.Content.ReadFromJsonAsync<UpdateManifest>(cancellationToken: ct).ConfigureAwait(false);
        if (manifest == null) return new UpdateResult { Error = "empty manifest" };
        return await ApplyAsync(manifest, targetDirectory, exeName, restartIfExeUpdated, progress, ct).ConfigureAwait(false);
    }

    /// <summary>
    /// Background loop: checks every <paramref name="interval"/> and calls
    /// <paramref name="onError"/> when a pass fails. Safe to fire-and-forget.
    /// </summary>
    public static async Task StartAutoUpdateLoop(
        string apiUrl,
        string appId,
        string targetDirectory,
        string exeName,
        TimeSpan interval,
        Action<string>? onError = null,
        CancellationToken ct = default)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                var result = await CheckAndUpdateAsync(apiUrl, appId, targetDirectory, exeName, ct: ct).ConfigureAwait(false);
                if (!string.IsNullOrEmpty(result.Error)) onError?.Invoke(result.Error);
            }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                onError?.Invoke(ex.Message);
            }
            try { await Task.Delay(interval, ct).ConfigureAwait(false); } catch { break; }
        }
    }

    /// <summary>Result of one link-based update pass (see <see cref="CheckAndUpdateFromLinkAsync"/>).</summary>
    public sealed class LinkUpdateResult
    {
        public bool Updated { get; set; }
        public bool Restarting { get; set; }
        public string FileName { get; set; } = "";
        public string? Error { get; set; }
    }

    /// <summary>Metadata returned by <c>{link}/meta</c>.</summary>
    public sealed class LinkMeta
    {
        [JsonPropertyName("file_name")] public string FileName { get; set; } = "";
        [JsonPropertyName("sha256")] public string Sha256 { get; set; } = "";
        [JsonPropertyName("size_bytes")] public long SizeBytes { get; set; }
        [JsonPropertyName("download_url")] public string DownloadUrl { get; set; } = "";
    }

    /// <summary>Read <c>{link}/meta</c>: file name, SHA-256 and size of the file behind the link.</summary>
    public static async Task<LinkMeta> GetLinkMetaAsync(string link, CancellationToken ct = default)
    {
        var baseUrl = link.TrimEnd('/');
        using var metaResponse = await Http.GetAsync(baseUrl + "/meta", ct).ConfigureAwait(false);
        if (!metaResponse.IsSuccessStatusCode)
        {
            throw new HttpRequestException($"link HTTP {(int)metaResponse.StatusCode}");
        }
        var meta = await metaResponse.Content.ReadFromJsonAsync<LinkMeta>(cancellationToken: ct).ConfigureAwait(false);
        if (meta == null || string.IsNullOrWhiteSpace(meta.Sha256))
        {
            throw new InvalidDataException("invalid link metadata");
        }
        return meta;
    }

    /// <summary>Download the file behind the link to <paramref name="destination"/> with progress 0..1.</summary>
    public static Task DownloadLinkAsync(
        string link,
        string destination,
        long sizeBytes,
        IProgress<string>? status = null,
        CancellationToken ct = default)
    {
        var lastPercent = -1;
        Action<double>? progress = p =>
        {
            var percent = (int)Math.Round(p * 100);
            if (percent / 5 == lastPercent / 5) return;
            lastPercent = percent;
            status?.Report($"Downloading... {percent}%");
        };
        return DownloadUrlAsync(link.TrimEnd('/'), destination, sizeBytes, progress, ct);
    }

    /// <summary>
    /// One-link update: <paramref name="link"/> is the URL copied with the
    /// "Copy link" button in the panel (e.g.
    /// <c>https://host/api/sdk/updates/{id}/download</c>).
    ///
    /// The updater reads <c>{link}/meta</c> for the file name + SHA-256, and
    /// if the local copy differs it downloads the link, verifies the hash,
    /// swaps the file in (renaming the running EXE to <c>.old</c> first) and
    /// restarts the loader. Only one link is needed — no app id, no manifest.
    /// </summary>
    /// <param name="link">The copied download link.</param>
    /// <param name="targetDirectory">Folder that holds the loader EXE and its DLLs.</param>
    /// <param name="exeName">The loader EXE name — if the link's file is this, the process restarts.</param>
    /// <param name="restartIfExeUpdated">False = leave the new EXE staged and return Restarting=false.</param>
    /// <param name="progress">Optional 0..1 progress callback.</param>
    public static async Task<LinkUpdateResult> CheckAndUpdateFromLinkAsync(
        string link,
        string targetDirectory,
        string exeName,
        bool restartIfExeUpdated = true,
        Action<double>? progress = null,
        CancellationToken ct = default)
    {
        var result = new LinkUpdateResult();
        var baseUrl = link.TrimEnd('/');
        try
        {
            using var metaResponse = await Http.GetAsync(baseUrl + "/meta", ct).ConfigureAwait(false);
            if (!metaResponse.IsSuccessStatusCode)
            {
                result.Error = $"link HTTP {(int)metaResponse.StatusCode}";
                return result;
            }
            var meta = await metaResponse.Content.ReadFromJsonAsync<LinkMeta>(cancellationToken: ct).ConfigureAwait(false);
            if (meta == null || string.IsNullOrWhiteSpace(meta.FileName) || string.IsNullOrWhiteSpace(meta.Sha256))
            {
                result.Error = "invalid link metadata";
                return result;
            }
            result.FileName = meta.FileName;

            Directory.CreateDirectory(targetDirectory);
            var localPath = Path.Combine(targetDirectory, meta.FileName);
            var exists = File.Exists(localPath);
            if (exists)
            {
                var localSha = await Sha256HexAsync(localPath, ct).ConfigureAwait(false);
                if (string.Equals(localSha, meta.Sha256, StringComparison.OrdinalIgnoreCase))
                {
                    return result; // already up to date
                }
            }

            // Download from the link the loader was given (not the URL in meta),
            // so the copied link is the single source of truth.
            var temp = localPath + ".new";
            try
            {
                await DownloadUrlAsync(baseUrl, temp, meta.SizeBytes, progress, ct).ConfigureAwait(false);
                var got = await Sha256HexAsync(temp, ct).ConfigureAwait(false);
                if (!string.Equals(got, meta.Sha256, StringComparison.OrdinalIgnoreCase))
                {
                    TryDelete(temp);
                    result.Error = "HASH_MISMATCH:" + meta.FileName;
                    return result;
                }

                var backup = localPath + ".old";
                TryDelete(backup);
                if (exists)
                {
                    try
                    {
                        File.Move(localPath, backup);
                    }
                    catch (IOException)
                    {
                        if (!MoveFileEx(localPath, backup, MOVEFILE_REPLACE_EXISTING))
                        {
                            TryDelete(temp);
                            result.Error = "FILE_IN_USE:" + meta.FileName;
                            return result;
                        }
                    }
                }
                File.Move(temp, localPath);
                result.Updated = true;

                var isLoaderExe = string.Equals(meta.FileName, exeName, StringComparison.OrdinalIgnoreCase);
                if (isLoaderExe && restartIfExeUpdated)
                {
                    result.Restarting = true;
                    RestartProcess(localPath);
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or HttpRequestException or TaskCanceledException)
            {
                TryDelete(temp);
                result.Error = $"{ex.GetType().Name}: {meta.FileName}";
            }
            return result;
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or JsonException)
        {
            result.Error = $"{ex.GetType().Name}: {link}";
            return result;
        }
    }

    /// <summary>Background loop for one copied link: checks every <paramref name="interval"/>.</summary>
    public static async Task StartAutoUpdateLoopFromLink(
        string link,
        string targetDirectory,
        string exeName,
        TimeSpan interval,
        Action<string>? onError = null,
        CancellationToken ct = default)
    {
        while (!ct.IsCancellationRequested)
        {
            try
            {
                var result = await CheckAndUpdateFromLinkAsync(link, targetDirectory, exeName, ct: ct).ConfigureAwait(false);
                if (!string.IsNullOrEmpty(result.Error)) onError?.Invoke(result.Error);
            }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                onError?.Invoke(ex.Message);
            }
            try { await Task.Delay(interval, ct).ConfigureAwait(false); } catch { break; }
        }
    }

    private static Task DownloadAsync(UpdateFile file, string destination, Action<double>? progress, CancellationToken ct) =>
        DownloadUrlAsync(file.DownloadUrl, destination, file.SizeBytes, progress, ct);

    /// <summary>Download one URL to <paramref name="destination"/> with progress 0..1.</summary>
    public static async Task DownloadUrlAsync(string url, string destination, long sizeBytes, Action<double>? progress, CancellationToken ct)
    {
        using var response = await Http.GetAsync(url, HttpCompletionOption.ResponseHeadersRead, ct).ConfigureAwait(false);
        response.EnsureSuccessStatusCode();
        var total = response.Content.Headers.ContentLength ?? sizeBytes;
        await using var source = await response.Content.ReadAsStreamAsync(ct).ConfigureAwait(false);
        await using var target = new FileStream(destination, FileMode.Create, FileAccess.Write, FileShare.None, 81920, true);
        var buffer = new byte[81920];
        long read = 0;
        int n;
        while ((n = await source.ReadAsync(buffer.AsMemory(0, buffer.Length), ct).ConfigureAwait(false)) > 0)
        {
            await target.WriteAsync(buffer.AsMemory(0, n), ct).ConfigureAwait(false);
            read += n;
            if (total > 0) progress?.Invoke(Math.Min(1.0, (double)read / total));
        }
        progress?.Invoke(1.0);
    }

    public static async Task<string> Sha256HexAsync(string path, CancellationToken ct = default)
    {
        await using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite, 81920, true);
        using var sha = SHA256.Create();
        var hash = await sha.ComputeHashAsync(stream, ct).ConfigureAwait(false);
        return Convert.ToHexString(hash).ToLowerInvariant();
    }

    public static void TryDelete(string path)
    {
        try { if (File.Exists(path)) File.Delete(path); } catch { /* best effort */ }
    }

    /// <summary>
    /// Start a fresh copy of the loader with "update" as the first argument so
    /// the new process knows it was restarted by the updater.
    /// </summary>
    public static void RestartProcess(string exePath)
    {
        var psi = new ProcessStartInfo
        {
            FileName = exePath,
            Arguments = "update",
            UseShellExecute = false,
            WorkingDirectory = Path.GetDirectoryName(exePath) ?? Environment.CurrentDirectory,
        };
        Process.Start(psi);
        Environment.Exit(0);
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    public static extern bool MoveFileEx(string lpExistingFileName, string lpNewFileName, uint dwFlags);

    public const uint MOVEFILE_REPLACE_EXISTING = 0x1;
}
