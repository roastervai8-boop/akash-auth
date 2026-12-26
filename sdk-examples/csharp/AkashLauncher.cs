// AKASH AUTH - loader manager (sdk-examples/csharp/AkashLauncher.cs)
// Drops into any C# project: netstandard2.0, .NET Framework 4.8, .NET 6+.
// Needs AkashUpdater.cs in the same project.
//
// Two entry points:
//   AkashLoader.StartAsync(link, loaderApiUrl)
//       Call AFTER the license gate passed. First run: installs the embedded
//       loader (AkashLoader.exe), asks [link]/meta, downloads the file behind
//       the link when its SHA-256 changed (first run = always), verifies the
//       hash, starts AkashLoader.exe and exits this process. The loader then
//       runs the real EXE and keeps it in sync.
//   AkashLoader.ExecLoaderAsync(args)
//       What AkashLoader.exe does: reads the link's meta, keeps the real EXE
//       on disk up to date (checking every N minutes while it runs), and
//       starts it. A new upload is picked up on the next start.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Net.Http;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Akash.Auth;

public static class AkashLoader
{
    public const string EnvironmentFlag = "AKASH_LOADER";
    public const string PayloadResource = "AkashLoaderPayload.gz";
    public const string LoaderFileName = "AkashLoader.exe";
    public const string RealFileName = "AkashReal.exe";

    public sealed class StartResult
    {
        public bool Started { get; set; }
        public string? Error { get; set; }
        public string? Link { get; set; }
    }

    public static bool IsRunningInLoader =>
        string.Equals(Environment.GetEnvironmentVariable(EnvironmentFlag), "1", StringComparison.Ordinal);

    public static string RootDirectory =>
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "AkashLoader");

    public static string FilesDirectory => Path.Combine(RootDirectory, "files");
    public static string RealExePath => Path.Combine(FilesDirectory, RealFileName);

    /// <summary>Call after the license gate passed. Exits the stub on success.</summary>
    public static async Task<StartResult> StartAsync(
        string? link = null,
        string? loaderApiUrl = null,
        int intervalMinutes = 10,
        IProgress<string>? status = null,
        string? payloadResource = null)
    {
        try
        {
            if (IsRunningInLoader) return new StartResult { Started = true, Link = link };

            var baseUrl = (loaderApiUrl ?? "").Trim().TrimEnd('/');
            if (string.IsNullOrWhiteSpace(link) && baseUrl.Length > 0)
            {
                status?.Report("Looking up the loader...");
                link = await FetchLinkFromServerAsync(baseUrl).ConfigureAwait(false);
            }
            link = (link ?? "").Trim().TrimEnd('/');
            if (link.Length == 0)
            {
                return new StartResult
                {
                    Started = false,
                    Error = "No loader link is set. Add one in Workspace -> Updates.",
                };
            }

            EnsureLoaderInstalled(payloadResource);
            Directory.CreateDirectory(FilesDirectory);

            var meta = await AkashUpdater.GetLinkMetaAsync(link).ConfigureAwait(false);
            var real = RealExePath;
            if (!File.Exists(real) || !Same(await AkashUpdater.Sha256HexAsync(real).ConfigureAwait(false), meta.Sha256))
            {
                status?.Report("Downloading...");
                var temp = real + ".new";
                AkashUpdater.TryDelete(temp);
                await AkashUpdater.DownloadLinkAsync(link, temp, meta.SizeBytes, status).ConfigureAwait(false);
                if (!Same(await AkashUpdater.Sha256HexAsync(temp).ConfigureAwait(false), meta.Sha256))
                {
                    AkashUpdater.TryDelete(temp);
                    return new StartResult { Started = false, Error = "Download corrupted (SHA-256 mismatch). Please try again." };
                }
                if (!Swap(real, temp))
                {
                    AkashUpdater.TryDelete(temp);
                    return new StartResult { Started = false, Error = "The application file is in use. Close the app and try again." };
                }
            }

            var loaderExe = Path.Combine(RootDirectory, "loader", LoaderFileName);
            var args = "--link \\"" + link + "\\" --dir \\"" + FilesDirectory + "\\" --interval " + Math.Max(1, intervalMinutes);
            var psi = new ProcessStartInfo
            {
                FileName = loaderExe,
                Arguments = args,
                UseShellExecute = false,
                WorkingDirectory = Path.GetDirectoryName(loaderExe) ?? RootDirectory,
            };
            Process.Start(psi);
            Environment.Exit(0);
            return new StartResult { Started = true, Link = link };
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or HttpRequestException or TaskCanceledException or JsonException or InvalidOperationException)
        {
            return new StartResult { Started = false, Error = ex.GetType().Name + ": " + ex.Message };
        }
    }

    /// <summary>The AkashLoader.exe boot: real EXE on top, link kept in sync.</summary>
    public static async Task<int> ExecLoaderAsync(string[] args)
    {
        Environment.SetEnvironmentVariable(EnvironmentFlag, "1");
        var link = ArgValue(args, "--link") ?? "";
        var dir = ArgValue(args, "--dir") ?? FilesDirectory;
        var interval = int.TryParse(ArgValue(args, "--interval"), out var parsed) ? Math.Max(1, parsed) : 10;
        CleanupOld();
        try
        {
            await SyncAsync(link, dir, null).ConfigureAwait(false);
        }
        catch (Exception ex)
        {
            Tekst.Fail("Unable to reach the update server." + Environment.NewLine + ex.Message);
            return 1;
        }

        var real = Path.Combine(dir, RealFileName);
        // A verified copy left behind by a previous run (the EXE was busy then)
        // is promoted before the real EXE starts.
        PromoteNext(real, Path.Combine(dir, RealFileName + ".next"));
        if (!File.Exists(real))
        {
            Tekst.Fail("The application file is missing.");
            return 1;
        }

        // Keep the link in sync while the application runs. A new upload is
        // downloaded next to the real EXE; the next start picks it up (a
        // running EXE cannot be replaced on Windows).
        _ = Task.Run(async () =>
        {
            while (true)
            {
                await Task.Delay(TimeSpan.FromMinutes(interval)).ConfigureAwait(false);
                try { await SyncAsync(link, dir, null).ConfigureAwait(false); } catch { }
            }
        });

        var boot = new ProcessStartInfo
        {
            FileName = real,
            Arguments = ArgTail(args, "--link", true),
            UseShellExecute = false,
            WorkingDirectory = dir,
        };
        Process.Start(boot);
        return 0;
    }

    /// <summary>Make sure <paramref name="dir"/>/AkashReal.exe matches the link.</summary>
    public static async Task<bool> SyncAsync(string link, string dir, IProgress<string>? status)
    {
        if (string.IsNullOrWhiteSpace(link)) return false;
        var meta = await AkashUpdater.GetLinkMetaAsync(link.TrimEnd('/')).ConfigureAwait(false);
        Directory.CreateDirectory(dir);
        var real = Path.Combine(dir, RealFileName);
        var want = meta.Sha256.ToLowerInvariant();
        if (File.Exists(real) && Same(await AkashUpdater.Sha256HexAsync(real).ConfigureAwait(false), want))
            return false;

        // The real EXE may be running; download next to it and swap if free.
        var fresh = real + ".new";
        status?.Report("Downloading...");
        await AkashUpdater.DownloadLinkAsync(link, fresh, meta.SizeBytes, status).ConfigureAwait(false);
        if (!Same(await AkashUpdater.Sha256HexAsync(fresh).ConfigureAwait(false), want))
        {
            AkashUpdater.TryDelete(fresh);
            throw new InvalidDataException("Update corrupted (SHA-256 mismatch)");
        }

        if (!Same(await AkashUpdater.Sha256HexAsync(real).ConfigureAwait(false), want))
        {
            if (!Swap(real, fresh))
            {
                // Locked by the running EXE: keep the verified copy as .next;
                // the next start promotes it.
                var next = real + ".next";
                AkashUpdater.TryDelete(next);
                try { File.Move(fresh, next); } catch { /* next start retries */ }
                return true;
            }
        }
        else
        {
            AkashUpdater.TryDelete(fresh);
        }
        return true;
    }

    /// <summary>Promote a staged .next file when the target is free.</summary>
    private static void PromoteNext(string target, string next)
    {
        try
        {
            if (!File.Exists(next)) return;
            if (Swap(target, next)) AkashUpdater.TryDelete(next);
        }
        catch { /* try again next start */ }
    }

    /// <summary>Replace <paramref name="target"/> with <paramref name="fresh"/>.</summary>
    private static bool Swap(string target, string fresh)
    {
        try
        {
            if (File.Exists(target))
            {
                var old = target + ".old";
                AkashUpdater.TryDelete(old);
                try { File.Move(target, old); }
                catch (IOException)
                {
                    if (!AkashUpdater.MoveFileEx(target, old, AkashUpdater.MOVEFILE_REPLACE_EXISTING))
                        return false;
                }
                catch (UnauthorizedAccessException)
                {
                    if (!AkashUpdater.MoveFileEx(target, old, AkashUpdater.MOVEFILE_REPLACE_EXISTING))
                        return false;
                }
            }
            File.Move(fresh, target);
            return true;
        }
        catch
        {
            return false;
        }
    }

    private static bool Same(string a, string b) =>
        string.Equals(a, b, StringComparison.OrdinalIgnoreCase);

    private static string? ArgValue(string[] args, string name)
    {
        for (var i = 0; i + 1 < args.Length; i++)
            if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase)) return args[i + 1];
        return null;
    }

    /// <summary>All arguments after the loader flags, forwarded to the real EXE.</summary>
    private static string ArgTail(string[] args, string loaderFlag, bool keepOther)
    {
        var pass = new List<string>();
        for (var i = 0; i < args.Length; i++)
        {
            var a = args[i];
            if (string.Equals(a, "--link", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(a, "--dir", StringComparison.OrdinalIgnoreCase) ||
                string.Equals(a, "--interval", StringComparison.OrdinalIgnoreCase))
            {
                i++;
                continue;
            }
            if (string.Equals(a, loaderFlag, StringComparison.OrdinalIgnoreCase)) continue;
            pass.Add("\"" + a.Replace("\"", "\\\"") + "\"");
        }
        return keepOther ? string.Join(" ", pass) : "";
    }

    private static async Task<string?> FetchLinkFromServerAsync(string loaderApiUrl)
    {
        try
        {
            using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(20) };
            using var res = await http.GetAsync(loaderApiUrl + "/loader").ConfigureAwait(false);
            if (!res.IsSuccessStatusCode) return null;
            using var doc = JsonDocument.Parse(await res.Content.ReadAsStringAsync().ConfigureAwait(false));
            if (doc.RootElement.TryGetProperty("link", out var el)) return el.GetString();
        }
        catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or JsonException) { }
        return null;
    }

    /// <summary>Extract the embedded AkashLoader.exe payload next to the stub's data.</summary>
    public static void EnsureLoaderInstalled(string? payloadResource = null)
    {
        var resource = string.IsNullOrWhiteSpace(payloadResource) ? PayloadResource : payloadResource!;
        var loaderDir = Path.Combine(RootDirectory, "loader");
        var loaderExe = Path.Combine(loaderDir, LoaderFileName);
        if (File.Exists(loaderExe)) return;
        var asm = Assembly.GetExecutingAssembly();
        using var stream = asm.GetManifestResourceStream(resource);
        if (stream == null) throw new InvalidOperationException("loader payload missing: " + resource);
        Directory.CreateDirectory(loaderDir);
        var temp = loaderExe + ".new";
        using (var gz = new GZipStream(stream, CompressionMode.Decompress))
        using (var fs = new FileStream(temp, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            gz.CopyTo(fs);
        }
        if (File.Exists(loaderExe)) File.Delete(loaderExe);
        File.Move(temp, loaderExe);
    }

    public static void CleanupOld()
    {
        try
        {
            if (!Directory.Exists(RootDirectory)) return;
            foreach (var f in Directory.GetFiles(RootDirectory, "*.old"))
                TryDelete(f);
        }
        catch { }
    }

    private static void TryDelete(string path)
    {
        try { if (File.Exists(path)) File.Delete(path); } catch { }
    }
}

/// <summary>Tiny fail dialog for the loader boot.</summary>
internal static class Tekst
{
    public static void Fail(string message)
    {
        try
        {
            System.Windows.Forms.MessageBox.Show(message, "AKASH LOADER",
                System.Windows.Forms.MessageBoxButtons.OK, System.Windows.Forms.MessageBoxIcon.Error);
        }
        catch
        {
            // No WinForms in this host (console app): fall back to the console.
            try { Console.Error.WriteLine("AKASH LOADER: " + message); } catch { }
        }
    }
}
