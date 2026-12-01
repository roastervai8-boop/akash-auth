"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Code2,
  Cpu,
  ExternalLink,
  History,
  Infinity as InfinityIcon,
  KeyRound,
  LayoutGrid,
  Link2,
  Lock,
  ShieldCheck,
  Terminal,
} from "lucide-react";
import { BASE_URL, listApplications, listKeys, type Application, type KeyRecord } from "@/lib/api";
import { ToastProvider } from "@/components/Toast";
import { LoginGate } from "@/components/LoginGate";
import { ApplicationsPanel } from "@/components/ApplicationsPanel";
import { KeysPanel } from "@/components/KeysPanel";
import { SdkQuickstartPanel } from "@/components/SdkQuickstartPanel";
import { AuditLogsPanel } from "@/components/AuditLogsPanel";
import { cn } from "@/lib/utils";

type Tab = "applications" | "keys" | "sdk" | "audit";

const TABS: Array<{ id: Tab; label: string; icon: typeof LayoutGrid }> = [
  { id: "applications", label: "Applications", icon: LayoutGrid },
  { id: "keys", label: "License Keys", icon: KeyRound },
  { id: "sdk", label: "SDK & Anti-Crack", icon: Code2 },
  { id: "audit", label: "Audit Logs", icon: History },
];

function Dashboard() {
  const [tab, setTab] = useState<Tab>("applications");
  const [protocolOpen, setProtocolOpen] = useState(false);
  const [apps, setApps] = useState<Application[]>([]);
  const [keys, setKeys] = useState<KeyRecord[]>([]);

  const refreshStats = useCallback(async () => {
    try {
      const [appData, keyData] = await Promise.all([listApplications(), listKeys()]);
      setApps(appData);
      setKeys(keyData);
    } catch {
      // Panels surface API errors directly.
    }
  }, []);

  useEffect(() => {
    void refreshStats();
  }, [refreshStats]);

  const totalKeys = keys.length || apps.reduce((sum, app) => sum + app.key_count, 0);
  const unlimitedKeys = keys.filter((k) => k.device_limit === 0).length;
  const activeSessions = apps.reduce((sum, app) => sum + app.active_session_count, 0);
  const versionLockedApps = apps.filter((app) => app.enforce_version).length;

  return (
    <main className="mx-auto max-w-7xl px-4 pb-16 pt-8 sm:px-6 lg:px-8">
      <div className="animate-fade-in-up space-y-6">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500 via-indigo-500 to-blue-500 shadow-lg shadow-violet-500/25">
                <ShieldCheck className="h-6 w-6 text-white" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <h1 className="text-2xl font-semibold tracking-tight text-white sm:text-3xl">
                    AKASH AUTH
                  </h1>
                  <span className="rounded-full border border-emerald-500/30 bg-emerald-500/12 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
                    VPS Security v2
                  </span>
                </div>
                <p className="mt-1 text-sm text-slate-400">
                  Server-authoritative licensing, live version kill-switches, and unlimited multi-device keys.
                </p>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-xs text-slate-400">
              <span className="inline-flex items-center gap-1.5">
                <Lock className="h-3.5 w-3.5 text-violet-400" /> Ed25519 signed proofs
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Activity className="h-3.5 w-3.5 text-emerald-400" /> Continuous main-page scan
              </span>
              <span className="inline-flex items-center gap-1.5">
                <InfinityIcon className="h-3.5 w-3.5 text-cyan-400" /> Unlimited key support
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Link2 className="h-3.5 w-3.5 text-blue-400" /> HWID binding
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Cpu className="h-3.5 w-3.5 text-indigo-400" /> AI-readable protocol
              </span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            <div className="glass-subtle rounded-xl px-4 py-3 transition hover:border-white/15">
              <div className="text-[10px] uppercase tracking-wider text-slate-500">Apps</div>
              <div className="mt-1 text-xl font-semibold text-white">{apps.length}</div>
            </div>
            <div className="glass-subtle rounded-xl px-4 py-3 transition hover:border-white/15">
              <div className="text-[10px] uppercase tracking-wider text-slate-500">Total Keys</div>
              <div className="mt-1 text-xl font-semibold text-white">{totalKeys}</div>
            </div>
            <div className="glass-subtle rounded-xl px-4 py-3 transition hover:border-cyan-500/30">
              <div className="text-[10px] uppercase tracking-wider text-slate-500">Unlimited</div>
              <div className="mt-1 text-xl font-semibold text-cyan-300">{unlimitedKeys}</div>
            </div>
            <div className="glass-subtle rounded-xl px-4 py-3 transition hover:border-emerald-500/30">
              <div className="text-[10px] uppercase tracking-wider text-slate-500">Online</div>
              <div className="mt-1 text-xl font-semibold text-emerald-300">{activeSessions}</div>
            </div>
            <div className="glass-subtle col-span-2 rounded-xl px-4 py-3 transition hover:border-violet-500/30 sm:col-span-1">
              <div className="text-[10px] uppercase tracking-wider text-slate-500">Version Lock</div>
              <div className="mt-1 text-xl font-semibold text-violet-300">
                {versionLockedApps}/{apps.length}
              </div>
            </div>
          </div>
        </div>
      </div>

      <nav className="mt-8 flex flex-wrap gap-1.5 border-b border-white/8" aria-label="Main navigation">
        {TABS.map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={cn(
                "-mb-px inline-flex items-center gap-2 border-b-2 px-4 py-3 text-sm font-medium transition",
                active
                  ? "border-violet-500 text-white"
                  : "border-transparent text-slate-400 hover:text-slate-200",
              )}
            >
              <Icon className="h-4 w-4" />
              {item.label}
            </button>
          );
        })}
      </nav>

      <div className="mt-7">
        {tab === "applications" && (
          <ApplicationsPanel onStatsChanged={() => void refreshStats()} />
        )}
        {tab === "keys" && <KeysPanel onStatsChanged={() => void refreshStats()} />}
        {tab === "sdk" && <SdkQuickstartPanel />}
        {tab === "audit" && <AuditLogsPanel />}
      </div>

      <div className="glass mt-10 overflow-hidden rounded-2xl">
        <button
          type="button"
          onClick={() => setProtocolOpen((current) => !current)}
          className="flex w-full items-center justify-between gap-4 px-6 py-5 text-left"
        >
          <div className="flex items-center gap-3">
            <Terminal className="h-4 w-4 text-violet-300" />
            <div>
              <div className="text-sm font-semibold text-white">
                Protocol Manifest for AI Agents
              </div>
              <div className="mt-0.5 text-xs text-slate-400">
                Machine-readable endpoint spec at {BASE_URL}/api/integration/manifest
              </div>
            </div>
          </div>
          <span className="rounded-lg border border-white/10 px-2.5 py-1 text-xs text-slate-300">
            {protocolOpen ? "Hide" : "Read"}
          </span>
        </button>
        {protocolOpen && (
          <div className="animate-fade-in border-t border-white/8 px-6 py-5 text-sm leading-relaxed text-slate-400">
            <p>
              Point your AI agent to{" "}
              <code className="rounded bg-black/40 px-1.5 py-0.5 font-mono text-xs text-violet-200">
                {BASE_URL}/api/integration/manifest
              </code>{" "}
              with your application&apos;s <code className="text-violet-200">APP_ID</code> and{" "}
              <code className="text-violet-200">SIGNING_PUBLIC_KEY</code>.
            </p>
            <a
              href={`${BASE_URL}/api/docs/integration.json`}
              target="_blank"
              rel="noreferrer"
              className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-violet-300 hover:text-violet-200"
            >
              Open integration manifest <ExternalLink className="h-3.5 w-3.5" />
            </a>
          </div>
        )}
      </div>
    </main>
  );
}

export default function Page() {
  return (
    <ToastProvider>
      <LoginGate>
        <Dashboard />
      </LoginGate>
    </ToastProvider>
  );
}
