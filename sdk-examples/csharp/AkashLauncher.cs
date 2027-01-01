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
using System.ComponentModel;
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
    // The real EXE can be embedded in the stub as well, so the first run needs
    // no download at all. Same name pattern, gzip compressed, added as an
    // embedded resource.
    public const string RealPayloadResource = "AkashRealPayload.gz";
    public const string LoaderFileName = "AkashLoader.exe";
    public const string RealFileName = "AkashReal.exe";

    /// <summary>
    /// File name the real EXE gets on disk. Leave it empty to take the name
    /// from the payload itself (the OriginalFilename of its version
    /// resource). Protected applications compare their own module name with
    /// the original one, so a renamed copy can be refused by them.
    /// </summary>
    public static string RealExeFileName { get; set; } = "";

    /// <summary>The file name that is really used on disk.</summary>
    public static string RealFileNameOnDisk =>
        string.IsNullOrWhiteSpace(RealExeFileName) ? RealFileName : RealExeFileName;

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

    /// <summary>Full path of the real EXE on disk.</summary>
    public static string RealExePath => Path.Combine(FilesDirectory, RealFileNameOnDisk);

    /// <summary>Call after the license gate passed. Exits the stub on success.</summary>
    public static async Task<StartResult> StartAsync(
        string? link = null,
        string? loaderApiUrl = null,
        int intervalMinutes = 10,
        IProgress<string>? status = null,
        string? payloadResource = null,
        string? realPayloadResource = null,
        string? realFileName = null)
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
            if (!string.IsNullOrWhiteSpace(realFileName)) RealExeFileName = realFileName.Trim();

            EnsureLoaderInstalled(payloadResource);
            Directory.CreateDirectory(FilesDirectory);

            // The payload can travel inside this EXE. Without a link the
            // embedded copy is the only source, so the stub starts offline.
            if (link.Length == 0)
            {
                if (!EnsureRealPayloadInstalled(realPayloadResource))
                {
                    return new StartResult
                    {
                        Started = false,
                        Error = "No loader link is set. Add one in Workspace -> Updates.",
                    };
                }
            }
            else if (!File.Exists(RealExePath))
            {
                EnsureRealPayloadInstalled(realPayloadResource);
            }

            var real = RealExePath;

            if (link.Length > 0)
            {
            var meta = await AkashUpdater.GetLinkMetaAsync(link).ConfigureAwait(false);
            // The update link knows the original file name of the app.
            if (!File.Exists(real) && string.IsNullOrWhiteSpace(RealExeFileName) &&
                !string.IsNullOrWhiteSpace(meta.FileName))
            {
                RealExeFileName = Path.GetFileName(meta.FileName);
                real = RealExePath;
            }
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
            }

            var loaderExe = Path.Combine(RootDirectory, "loader", LoaderFileName);
            var args = "--link \"" + link + "\" --dir \"" + FilesDirectory + "\" --real \"" + real + "\" --interval " + Math.Max(1, intervalMinutes);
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
        // The stub tells the loader which file is the real EXE. It keeps the
        // original name of the application: a renamed copy is refused by the
        // protection of some apps.
        var real = ArgValue(args, "--real") ?? Path.Combine(dir, RealFileNameOnDisk);
        CleanupOld();
        try
        {
            await SyncAsync(link, dir, null, real).ConfigureAwait(false);
        }
        catch (Exception ex)
        {
            // An update that is blocked (virus scanner) or unreachable is not
            // a reason to leave the customer with nothing: the build that is
            // already on disk is started instead.
            Console.WriteLine(
                "Update check failed (" + ex.Message + ") - starting the installed build.");
        }

        // A verified copy left behind by a previous run (the EXE was busy then)
        // is promoted before the real EXE starts.
        PromoteNext(real, real + ".next");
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
                try { await SyncAsync(link, dir, null, real).ConfigureAwait(false); } catch { }
            }
        });

        // The real EXE starts the same way the customer starts it by hand:
        // its own folder is the working directory and it gets no extra
        // arguments and no extra environment variables from the wrapper.
        var boot = new ProcessStartInfo
        {
            FileName = real,
            Arguments = ArgTail(args, "--link", true),
            UseShellExecute = false,
            WorkingDirectory = Path.GetDirectoryName(real) ?? dir,
        };
        boot.Environment.Remove(EnvironmentFlag);
        try
        {
            Process.Start(boot);
        }
        catch (Win32Exception ex) when (ex.NativeErrorCode == 740)
        {
            // The real EXE asks for administrator rights. Starting it through
            // the shell gives the customer the normal UAC prompt instead of
            // an "operation requires elevation" error.
            Process.Start(new ProcessStartInfo
            {
                FileName = real,
                Arguments = ArgTail(args, "--link", true),
                UseShellExecute = true,
                WorkingDirectory = Path.GetDirectoryName(real) ?? dir,
            });
        }
        return 0;
    }

    /// <summary>Make sure the real EXE on disk matches the link.</summary>
    public static async Task<bool> SyncAsync(string link, string dir, IProgress<string>? status, string? realPath = null)
    {
        if (string.IsNullOrWhiteSpace(link)) return false;
        var meta = await AkashUpdater.GetLinkMetaAsync(link.TrimEnd('/')).ConfigureAwait(false);
        Directory.CreateDirectory(dir);
        var real = string.IsNullOrWhiteSpace(realPath) ? Path.Combine(dir, RealFileNameOnDisk) : realPath!;
        // The link must deliver the program this wrapper starts. A link to
        // another file (a leftover upload of a different project) must never
        // replace the application on disk.
        var linkName = (meta.FileName ?? "").Trim();
        var realName = Path.GetFileName(real);
        if (linkName.Length > 0 && realName.Length > 0 && !Same(linkName, realName))
        {
            status?.Report("Skipped: the update link points to another file (" + linkName + ").");
            return false;
        }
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
                string.Equals(a, "--real", StringComparison.OrdinalIgnoreCase) ||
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

    /// <summary>
    /// Extract the embedded real EXE payload next to the stub's data.
    /// Returns false when the stub carries no embedded payload (the download
    /// path stays in charge then).
    /// </summary>
    public static bool EnsureRealPayloadInstalled(string? payloadResource = null)
    {
        var resource = string.IsNullOrWhiteSpace(payloadResource) ? RealPayloadResource : payloadResource!;
        var asm = Assembly.GetExecutingAssembly();
        using var probe = asm.GetManifestResourceStream(resource);
        if (probe == null) return false;
        Directory.CreateDirectory(FilesDirectory);
        var temp = Path.Combine(FilesDirectory, "payload.new");
        using (var gz = new GZipStream(probe, CompressionMode.Decompress))
        using (var fs = new FileStream(temp, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            gz.CopyTo(fs);
        }

        // Keep the original name of the application. Protected apps compare
        // their own module name with the OriginalFilename of their version
        // resource and refuse to run under a different one.
        if (string.IsNullOrWhiteSpace(RealExeFileName))
        {
            var original = OriginalFileName(temp);
            if (original.Length > 0) RealExeFileName = original;
        }

        var target = RealExePath;
        if (!Swap(target, temp))
        {
            AkashUpdater.TryDelete(temp);
            return false;
        }
        RemoveForeignCopies(target);
        // Leftovers of an earlier run (a copy under a second name) must not
        // stay next to the application: a protected app can read them as
        // tampering and refuse to start.
        CleanupOld();
        return true;
    }

    /// <summary>The OriginalFilename of the version resource of an EXE.</summary>
    private static string OriginalFileName(string path)
    {
        try
        {
            var name = (FileVersionInfo.GetVersionInfo(path).OriginalFilename ?? "").Trim();
            if (name.Length == 0) return "";
            name = Path.GetFileName(name);
            if (name.Length == 0 || !name.EndsWith(".exe", StringComparison.OrdinalIgnoreCase)) return "";
            foreach (var c in name)
                if (Array.IndexOf(Path.GetInvalidFileNameChars(), c) >= 0) return "";
            return name;
        }
        catch
        {
            return "";
        }
    }

    /// <summary>Delete copies of the app that kept an older file name.</summary>
    private static void RemoveForeignCopies(string keep)
    {
        try
        {
            if (!Directory.Exists(FilesDirectory)) return;
            foreach (var file in Directory.GetFiles(FilesDirectory, "*.exe"))
            {
                if (string.Equals(file, keep, StringComparison.OrdinalIgnoreCase)) continue;
                if (string.Equals(Path.GetFileName(file), RealFileName, StringComparison.OrdinalIgnoreCase))
                    TryDelete(file);
            }
            // A copy that was parked under a suffix (.old / .next) is the same
            // program under a second name - that is what the protection of
            // some applications rejects.
            foreach (var pattern in new[] { "*.old", "*.next", "*.new" })
            {
                foreach (var file in Directory.GetFiles(FilesDirectory, pattern))
                {
                    TryDelete(file);
                }
            }
        }
        catch { }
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
            // The folder of the real EXE keeps leftovers of an earlier run.
            // A second EXE with a different name in that folder can look like
            // tampering to the protection of the application.
            if (Directory.Exists(FilesDirectory))
            {
                foreach (var f in Directory.GetFiles(FilesDirectory, "*.old"))
                    TryDelete(f);
                foreach (var f in Directory.GetFiles(FilesDirectory, "*.new"))
                    TryDelete(f);
            }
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
