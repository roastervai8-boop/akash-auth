// AKASH AUTH - the loader executable (sdk-examples/csharp/AkashLoaderApp.cs)
//
// This is the small AkashLoader.exe that every application starts through.
// Build it once as a WinForms/console exe together with AkashUpdater.cs and
// AkashLauncher.cs; then embed the built EXE (gzip) into every application as
// the resource `AkashLoaderPayload.gz` (or place AkashLoader.exe next to the
// app EXE for the C++ integration).
//
// How it runs:
//   akash stub (license gate passed) -> AkashLoader.exe --link <link> --dir <dir> --interval N
//   AkashLoader.exe -> reads <link>/meta, downloads the file behind the link
//                      into <dir>/AkashReal.exe when its SHA-256 changed,
//                      starts it and keeps checking every N minutes.
//
// Because it keeps running while the real EXE runs, a new upload replaces the
// file and the next start picks it up (a running EXE cannot be replaced on
// Windows).
using System;
using System.Threading.Tasks;

namespace Akash.Auth.LoaderApp;

public static class Program
{
    [STAThread]
    public static int Main(string[] args)
    {
        return AkashLoader.ExecLoaderAsync(args).GetAwaiter().GetResult();
    }
}
