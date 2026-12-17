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
  LogIn,
  Monitor,
  ShieldCheck,
  Sparkles,
  Terminal,
  Users,
} from "lucide-react";
import { BASE_URL, listApplications, listKeys, type Application, type KeyRecord } from "@/lib/api";
import { ApplicationsPanel } from "@/components/ApplicationsPanel";
import { KeysPanel } from "@/components/KeysPanel";
import { ResellersOverview } from "@/components/ResellersOverview";
import { SdkQuickstartPanel } from "@/components/SdkQuickstartPanel";
import { AuditLogsPanel } from "@/components/AuditLogsPanel";
import { ActivityPanel } from "@/components/ActivityPanel";
import { CountUp } from "@/components/CountUp";
import { SITE_VERSION_LABEL } from "@/lib/site-version";
import { cn } from "@/lib/utils";

type Tab = "applications" | "keys" | "resellers" | "sdk" | "runs" | "logins" | "audit";

const TABS: Array<{ id: Tab; label: string; icon: typeof LayoutGrid }> = [
  { id: "applications", label: "Applications", icon: LayoutGrid },
  { id: "keys", label: "License Keys", icon: KeyRound },
  { id: "resellers", label: "Resellers", icon: Users },
  { id: "runs", label: "Run Details", icon: Monitor },
  { id: "logins", label: "Login Details", icon: LogIn },
  { id: "sdk", label: "SDK & Anti-Crack", icon: Code2 },
  { id: "audit", label: "Audit Logs", icon: History },
];

const STAT_TILES = [
  { key: "apps", label: "Apps", valueClass: "text-white", glow: "rgba(139, 92, 246, 0.3)" },
  { key: "keys", label: "Total Keys", valueClass: "text-white", glow: "rgba(99, 102, 241, 0.3)" },
  { key: "unlimited", label: "Unlimited", valueClass: "text-cyan-300", glow: "rgba(34, 211, 238, 0.28)" },
  { key: "online", label: "Online", valueClass: "text-emerald-300", glow: "rgba(52, 211, 153, 0.28)" },
  { key: "lock", label: "Version Lock", valueClass: "text-violet-300", glow: "rgba(139, 92, 246, 0.3)" },
] as const;

/**
 * The dashboard. This component is dynamically imported by LoginGate only
 * AFTER the server vouches for the session (verifySessionLive), so before a
 * real login there is no runtime path that reaches it — and every API call it
 * makes still requires a live bearer token server-side.
 */
export function Dashboard() {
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

  const statValues: Record<(typeof STAT_TILES)[number]["key"], React.ReactNode> = {
    apps: apps.length,
    keys: totalKeys,
    unlimited: unlimitedKeys,
    online: activeSessions,
    lock: `${versionLockedApps}/${apps.length}`,
  };

  return (
    <main className="mx-auto max-w-7xl px-4 pb-16 pt-9 sm:px-6 lg:px-8">
      <div className="animate-fade-in-up space-y-6">
        {/* ── Hero ─────────────────────────────────────────── */}
        <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-3.5">
              <div className="logo-tile relative flex h-12 w-12 items-center justify-center rounded-2xl">
                <ShieldCheck className="h-6 w-6 text-white" />
              </div>
              <div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <h1 className="text-gradient text-2xl font-extrabold tracking-tight sm:text-3xl">
                    AKASH AUTH
                  </h1>
                  <span className="badge-pulse rounded-full border border-emerald-500/35 bg-emerald-500/10 py-0.5 pl-6 pr-2.5 text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
                    VPS Security {SITE_VERSION_LABEL}
                  </span>
                </div>
                <p className="mt-1.5 max-w-xl text-sm text-slate-400">
                  Server-authoritative licensing, live version kill-switches, and unlimited
                  multi-device keys.
                </p>
              </div>
            </div>

            <div className="mt-5 flex flex-wrap gap-x-5 gap-y-2.5 text-xs text-slate-400">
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

          {/* ── Stat tiles ───────────────────────────────────── */}
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            {STAT_TILES.map((tile, index) => (
              <div
                key={tile.key}
                className={cn(
                  "glass-subtle stat-card animate-fade-in-up rounded-xl px-4 py-3",
                  tile.key === "lock" && "col-span-2 sm:col-span-1",
                )}
                style={
                  {
                    "--stat-glow": tile.glow,
                    animationDelay: `${index * 70}ms`,
                  } as React.CSSProperties
                }
              >
                <div className="relative z-10">
                  <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-slate-500">
                    <Sparkles
                      className={cn(
                        "h-3 w-3",
                        index === 0 && "text-violet-400",
                        index === 1 && "text-indigo-400",
                        index === 2 && "text-cyan-400",
                        index === 3 && "text-emerald-400",
                        index === 4 && "text-violet-400",
                      )}
                    />
                    {tile.label}
                  </div>
                  <div className={cn("mt-1 text-xl font-bold tracking-tight", tile.valueClass)}>
                    {typeof statValues[tile.key] === "number" ? (
                      <CountUp value={statValues[tile.key] as number} />
                    ) : (
                      statValues[tile.key]
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* ── Segmented tabs ───────────────────────────────────── */}
      <nav
        className="glass-subtle mt-9 inline-flex animate-fade-in-up flex-wrap gap-1 rounded-xl p-1.5"
        style={{ animationDelay: "340ms" }}
        aria-label="Main navigation"
      >
        {TABS.map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={cn(
                "tab-pill inline-flex items-center gap-2 px-4 py-2.5 text-sm font-medium",
                active ? "tab-pill-active" : "text-slate-400",
              )}
              aria-current={active ? "page" : undefined}
            >
              <Icon className={cn("h-4 w-4", active && "text-violet-200")} />
              {item.label}
            </button>
          );
        })}
      </nav>

      <div key={tab} className="mt-7 animate-fade-in-up">
        {tab === "applications" && (
          <ApplicationsPanel onStatsChanged={() => void refreshStats()} />
        )}
        {tab === "keys" && <KeysPanel onStatsChanged={() => void refreshStats()} />}
        {tab === "resellers" && <ResellersOverview onChanged={() => void refreshStats()} />}
        {tab === "runs" && <ActivityPanel kind="runs" />}
        {tab === "logins" && <ActivityPanel kind="logins" />}
        {tab === "sdk" && <SdkQuickstartPanel />}
        {tab === "audit" && <AuditLogsPanel />}
      </div>

      {/* ── Protocol manifest ────────────────────────────────── */}
      <div className="glass card-hover mt-10 animate-fade-in-up overflow-hidden rounded-2xl" style={{ animationDelay: "420ms" }}>
        <button
          type="button"
          onClick={() => setProtocolOpen((current) => !current)}
          className="flex w-full items-center justify-between gap-4 px-6 py-5 text-left"
        >
          <div className="flex items-center gap-3.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-violet-500/30 bg-violet-500/12">
              <Terminal className="h-4 w-4 text-violet-300" />
            </div>
            <div>
              <div className="text-sm font-semibold text-white">
                Protocol Manifest for AI Agents
              </div>
              <div className="mt-0.5 font-mono text-xs text-slate-400">
                {BASE_URL}/api/integration/manifest
              </div>
            </div>
          </div>
          <span className="tab-pill inline-flex items-center gap-1.5 border border-white/10 px-3 py-1.5 text-xs font-medium text-slate-300">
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
              className="btn-secondary mt-4 inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium"
            >
              Open integration manifest <ExternalLink className="h-3.5 w-3.5" />
            </a>
          </div>
        )}
      </div>
    </main>
  );
}
