"use client";

import { useEffect, useState } from "react";
import { Check, Code2, Copy, Loader2, ShieldCheck } from "lucide-react";
import {
  BASE_URL,
  getCredentials,
  listApplications,
  type ApiError,
  type Application,
  type Credentials,
} from "@/lib/api";
import { cn, copyToClipboard } from "@/lib/utils";
import { useToast } from "@/components/Toast";

type Lang = "cpp" | "csharp" | "python";

function buildSnippet(lang: Lang, app: Application, creds: Credentials | null): string {
  const apiUrl = creds?.api_url || BASE_URL;
  const pubKey = creds?.signing_public_key || "<SIGNING_PUBLIC_KEY>";
  const ver = creds?.version || app.version;

  if (lang === "cpp") {
    return `// C++ (.exe) — Main-Page Anti-Crack + Version Lock Integration
#include "akash_auth_client.h"

int main() {
    akash::Client auth(
        "${apiUrl}",
        "${app.app_id}",
        "${ver}",                   // Must match website version!
        "${pubKey}"                 // Ed25519 public key (blocks fake servers)
    );

    auth.verifyApplication();
    auto session = auth.authenticate(userKey, username, getHardwareId(), "windows");

    // Server-gated variables: main page cannot run without real login
    auto secretConfig = session.variables.at("MAIN_CONFIG");

    // Continuous main-page scan: kills exe if version changes or key banned
    auth.startMainPageScanner(session, [](const std::string& reason) {
        MessageBoxA(nullptr, ("Access closed: " + reason).c_str(), "AKASH AUTH", MB_ICONERROR);
    });

    openMainWindow(secretConfig);
    return 0;
}`;
  }

  if (lang === "csharp") {
    return `// C# (.NET WinForms/WPF) — Main-Page Continuous Scan + Version Lock
using Akash.Auth;

var auth = new AkashAuthClient(
    apiUrl: "${apiUrl}",
    appId: "${app.app_id}",
    appVersion: "${ver}",           // Changing this on website blocks old .exe immediately
    signingPublicKeyHex: "${pubKey}" // Ed25519 public key — blocks fake servers
);

await auth.VerifyApplicationAsync();
var session = await auth.AuthenticateAsync(licenseKey, username, hardwareId);

// Start continuous background scan inside MainForm.Load
using var scanner = auth.StartMainPageScanner(session, reason =>
{
    MessageBox.Show($"Session terminated: {reason}", "AKASH AUTH");
});`;
  }

  return `# Python — Ed25519 Signed Auth + Main-Page Continuous Scanner
import os
from akash_auth_client import AkashAuthClient

client = AkashAuthClient(
    api_url="${apiUrl}",
    app_id="${app.app_id}",
    app_version="${ver}",
    signing_public_key="${pubKey}",
)

client.verify_application()
session = client.authenticate(license_key, "user", device_id)

# Continuous scan while main window is open
stop_scan = client.start_main_page_scanner(
    session,
    on_failure=lambda reason: os._exit(1),
)`;
}

export function SdkQuickstartPanel() {
  const { success, error: toastError } = useToast();
  const [apps, setApps] = useState<Application[]>([]);
  const [selectedAppId, setSelectedAppId] = useState<string>("");
  const [creds, setCreds] = useState<Credentials | null>(null);
  const [lang, setLang] = useState<Lang>("cpp");
  const [loading, setLoading] = useState(true);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let mounted = true;
    const loadApps = async () => {
      setLoading(true);
      try {
        const list = await listApplications();
        if (!mounted) return;
        setApps(list);
        if (list[0]) setSelectedAppId(list[0].app_id);
      } catch (err) {
        toastError((err as ApiError).message || "Could not load applications");
      } finally {
        if (mounted) setLoading(false);
      }
    };
    void loadApps();
    return () => {
      mounted = false;
    };
  }, [toastError]);

  useEffect(() => {
    if (!selectedAppId) return;
    let mounted = true;
    getCredentials(selectedAppId)
      .then((c) => {
        if (mounted) setCreds(c);
      })
      .catch(() => {
        if (mounted) setCreds(null);
      });
    return () => {
      mounted = false;
    };
  }, [selectedAppId]);

  const selectedApp = apps.find((a) => a.app_id === selectedAppId) ?? null;
  const snippet = selectedApp ? buildSnippet(lang, selectedApp, creds) : "";

  const handleCopy = async () => {
    if (!snippet) return;
    if (await copyToClipboard(snippet)) {
      setCopied(true);
      success("Integration code copied");
      window.setTimeout(() => setCopied(false), 1600);
    } else {
      toastError("Could not copy code");
    }
  };

  return (
    <section className="glass rounded-2xl p-6">
      <div className="mb-5 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-500/15 text-indigo-300 ring-1 ring-indigo-500/25">
            <Code2 className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">SDK &amp; Anti-Crack Integration</h2>
            <p className="text-xs text-slate-400">
              Ready-to-use client code with Ed25519 verification, version lock, and main-page continuous scan.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            className="input-field sm:w-56"
            value={selectedAppId}
            onChange={(e) => setSelectedAppId(e.target.value)}
            disabled={apps.length === 0}
          >
            {apps.length === 0 && <option value="">No applications</option>}
            {apps.map((app) => (
              <option key={app.id} value={app.app_id}>
                {app.name} (v{app.version})
              </option>
            ))}
          </select>
          <div className="flex rounded-xl border border-white/10 bg-black/30 p-0.5 text-xs">
            {(
              [
                { id: "cpp", label: "C++ (.exe)" },
                { id: "csharp", label: "C# (.NET)" },
                { id: "python", label: "Python" },
              ] as const
            ).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setLang(item.id)}
                className={cn(
                  "rounded-lg px-3 py-1.5 font-medium transition",
                  lang === item.id
                    ? "bg-violet-500/22 text-white"
                    : "text-slate-400 hover:text-slate-200",
                )}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {loading ? (
        <div className="flex items-center gap-2 py-8 text-sm text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading integration snippet...
        </div>
      ) : !selectedApp ? (
        <div className="rounded-xl border border-dashed border-white/10 px-4 py-10 text-center text-sm text-slate-500">
          Create an application first to generate pre-configured integration code.
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-3 md:grid-cols-3">
            <div className="rounded-xl border border-white/8 bg-black/30 p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-emerald-300">
                <ShieldCheck className="h-4 w-4" /> 1. Version Kill-Switch
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                Change version on the website anytime — old <code>.exe</code> builds stop logging in
                and exit on the next heartbeat scan.
              </p>
            </div>
            <div className="rounded-xl border border-white/8 bg-black/30 p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-violet-300">
                <ShieldCheck className="h-4 w-4" /> 2. Ed25519 Proof + Nonce
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                Client verifies server responses with <code>SIGNING_PUBLIC_KEY</code>, blocking fake
                local servers and forged keys.
              </p>
            </div>
            <div className="rounded-xl border border-white/8 bg-black/30 p-4">
              <div className="flex items-center gap-2 text-xs font-semibold text-cyan-300">
                <ShieldCheck className="h-4 w-4" /> 3. Unlimited or HWID Keys
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                Set <code>device_limit = 0</code> for unlimited multi-PC logins with one key, or lock
                to 1 PC HWID.
              </p>
            </div>
          </div>

          {/* Anti-Crack Shield strip: live server-side guard status */}
          <div className="flex animate-fade-in-up flex-wrap items-center gap-2 rounded-xl border border-violet-500/25 bg-violet-500/[0.06] px-4 py-3" style={{ animationDelay: "120ms" }}>
            <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-violet-200">
              <ShieldCheck className="h-4 w-4" /> Anti-Crack Shield
            </span>
            {[
              { label: "Single-use nonces", detail: "replay → 409" },
              { label: "Login lockout", detail: "5 fails → 60s+" },
              { label: "Instant token revoke", detail: "logout → 401" },
              { label: "Ed25519 signed", detail: "fake server blocked" },
              { label: "Signed decisions", detail: "unsigned valid=true → reject" },
              { label: "Binary self-seal", detail: "patched .exe → exit" },
              { label: "XOR string encryption", detail: "no plaintext in .rdata" },
              { label: "Anti-debug battery", detail: "debugger → terminate" },
            ].map((item) => (
              <span
                key={item.label}
                className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-black/40 px-2.5 py-1 text-[11px] text-slate-300"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" aria-hidden="true" />
                {item.label} <span className="text-slate-500">· {item.detail}</span>
              </span>
            ))}
          </div>

          <div className="relative overflow-hidden rounded-xl border border-white/10 bg-[#05070e]">
            <div className="flex items-center justify-between border-b border-white/8 bg-white/[0.02] px-4 py-2.5">
              <span className="font-mono text-[11px] text-slate-400">
                {selectedApp.name} · v{selectedApp.version} · {lang.toUpperCase()}
              </span>
              <button
                type="button"
                onClick={() => void handleCopy()}
                className="btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs"
              >
                {copied ? <Check className="h-3.5 w-3.5 text-emerald-300" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? "Copied" : "Copy Code"}
              </button>
            </div>
            <pre className="overflow-x-auto p-4 font-mono text-xs leading-relaxed text-slate-200">
              <code>{snippet}</code>
            </pre>
          </div>
        </div>
      )}
    </section>
  );
}
