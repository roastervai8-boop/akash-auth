"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Code2,
  Cpu,
  ExternalLink,
  History,
  Infinity as InfinityIcon,
  LayoutGrid,
  Link2,
  Lock,
  LogIn,
  Menu,
  Monitor,
  ShieldCheck,
  Sparkles,
  Terminal,
} from "lucide-react";
import { BASE_URL, listApplications, listKeys, sessionCheck, type Application, type KeyRecord } from "@/lib/api";
import { ApplicationsPanel } from "@/components/ApplicationsPanel";
import { DashboardSidebar, type SidebarTab } from "@/components/DashboardSidebar";
import { KeysPanel } from "@/components/KeysPanel";
import { ResellersOverview } from "@/components/ResellersOverview";
import { SdkQuickstartPanel } from "@/components/SdkQuickstartPanel";
import { AuditLogsPanel } from "@/components/AuditLogsPanel";
import { ActivityPanel } from "@/components/ActivityPanel";
import { CountUp } from "@/components/CountUp";
import { ThemeToggle } from "@/components/ThemeToggle";
import { SITE_VERSION_LABEL } from "@/lib/site-version";
import { cn } from "@/lib/utils";

export interface DashboardProps {
  adminEmail?: string | null;
  onOpenSecurity?: () => void;
  onLogout?: () => void;
}

const ACTIVE_APP_STORAGE_KEY = "akash_active_app";

const STAT_TILES = [
  { key: "apps", label: "Apps", valueClass: "text-ink-strong", glow: "rgba(139, 92, 246, 0.3)" },
  { key: "keys", label: "Total Keys", valueClass: "text-ink-strong", glow: "rgba(99, 102, 241, 0.3)" },
  { key: "unlimited", label: "Unlimited", valueClass: "text-cyan-fg", glow: "rgba(34, 211, 238, 0.28)" },
  { key: "online", label: "Online", valueClass: "text-emerald-fg", glow: "rgba(52, 211, 153, 0.28)" },
  { key: "lock", label: "Version Lock", valueClass: "text-brand-fg", glow: "rgba(139, 92, 246, 0.3)" },
] as const;

/**
 * The dashboard. This component is dynamically imported by LoginGate only
 * AFTER the server vouches for the session (verifySessionLive), so before a
 * real login there is no runtime path that reaches it — and every API call it
 * makes still requires a live bearer token server-side.
 */
export function Dashboard({ adminEmail, onOpenSecurity, onLogout }: DashboardProps = {}) {
  const [tab, setTab] = useState<SidebarTab>("applications");
  const [protocolOpen, setProtocolOpen] = useState(false);
  const [apps, setApps] = useState<Application[]>([]);
  const [keys, setKeys] = useState<KeyRecord[]>([]);
  const [activeAppId, setActiveAppId] = useState<string | null>(null);
  const [railOpen, setRailOpen] = useState(false);
  const [admin, setAdmin] = useState<string | null>(adminEmail ?? null);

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

  // The rail replaces the old top bar while the panel is mounted.
  useEffect(() => {
    document.body.classList.add("panel-mode");
    return () => document.body.classList.remove("panel-mode");
  }, []);

  // After a refresh the typed email is gone — ask the server who the admin is
  // so the rail can show the signed-in identity.
  useEffect(() => {
    if (adminEmail) {
      setAdmin(adminEmail);
      return;
    }
    let cancelled = false;
    void sessionCheck()
      .then((session) => {
        if (!cancelled) setAdmin(session.email);
      })
      .catch(() => {
        // The panel's own requests surface the real failure.
      });
    return () => {
      cancelled = true;
    };
  }, [adminEmail]);

  // Restore the last active application, then keep the selection valid.
  useEffect(() => {
    if (typeof window === "undefined") return;
    const stored = window.localStorage.getItem(ACTIVE_APP_STORAGE_KEY);
    if (stored) setActiveAppId(stored);
  }, []);

  useEffect(() => {
    if (apps.length === 0) return;
    setActiveAppId((current) => {
      if (current && apps.some((app) => app.app_id === current)) return current;
      return apps[0].app_id;
    });
  }, [apps]);

  useEffect(() => {
    if (typeof window === "undefined" || !activeAppId) return;
    window.localStorage.setItem(ACTIVE_APP_STORAGE_KEY, activeAppId);
  }, [activeAppId]);

  const handleActiveAppChange = useCallback((appId: string) => {
    setActiveAppId(appId);
  }, []);

  const activeApp = useMemo(
    () => apps.find((app) => app.app_id === activeAppId) ?? null,
    [apps, activeAppId],
  );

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
    <div className="flex min-h-screen">
      <DashboardSidebar
        tab={tab}
        onTabChange={setTab}
        applications={apps}
        activeAppId={activeAppId}
        onActiveAppChange={handleActiveAppChange}
        adminEmail={admin}
        onOpenSecurity={onOpenSecurity}
        onLogout={onLogout}
        mobileOpen={railOpen}
        onCloseMobile={() => setRailOpen(false)}
      />

      <div className="min-w-0 flex-1">
        {/* ── Mobile bar ──────────────────────────────────────── */}
        <div className="sticky top-0 z-30 flex items-center gap-3 border-b border-line bg-[var(--c-header-solid)] px-4 py-3 backdrop-blur-2xl lg:hidden">
          <button
            type="button"
            onClick={() => setRailOpen(true)}
            aria-label="Open navigation"
            className="rounded-lg border border-line-strong bg-wash-2 p-2 text-ink-2 transition hover:border-brand-2/40 hover:text-ink-strong"
          >
            <Menu className="h-4 w-4" />
          </button>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-bold tracking-wide text-ink-strong">CHEAT 777</div>
            <div className="truncate text-[10px] uppercase tracking-[0.2em] text-ink-4">
              {activeApp ? `${activeApp.name} · v${activeApp.version}` : SITE_VERSION_LABEL}
            </div>
          </div>
          <ThemeToggle variant="icon" className="shrink-0" />
          <span className="shrink-0 rounded-md border border-brand-2/30 bg-brand-2/10 px-1.5 py-px text-[9px] font-semibold uppercase tracking-widest text-brand-fg">
            {SITE_VERSION_LABEL}
          </span>
        </div>

        <main className="mx-auto max-w-7xl px-4 pb-16 pt-7 sm:px-6 lg:px-8">
          <div className="animate-fade-in-up space-y-6">
            {/* ── Active application context ───────────────────── */}
            {activeApp && (
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className="text-[10px] font-semibold uppercase tracking-[0.2em] text-ink-4">
                  Active
                </span>
                <span className="inline-flex items-center gap-2 rounded-lg border border-line-strong bg-wash px-2.5 py-1 text-ink">
                  <span
                    className={cn(
                      "h-1.5 w-1.5 rounded-full",
                      activeApp.is_active ? "bg-emerald" : "bg-amber",
                    )}
                    aria-hidden="true"
                  />
                  {activeApp.name}
                  <span className="font-mono text-[10px] text-ink-4">v{activeApp.version}</span>
                </span>
                <span className="text-ink-5">·</span>
                <span className="text-ink-4">
                  Keys, runs, logins, resellers, and audit events below are scoped to this
                  application.
                </span>
              </div>
            )}

            {/* ── Hero ─────────────────────────────────────────── */}
            <div className="flex flex-col gap-6 lg:flex-row lg:items-center lg:justify-between">
              <div>
                <div className="flex flex-wrap items-center gap-3.5">
                  <div className="logo-tile relative flex h-12 w-12 items-center justify-center overflow-hidden rounded-2xl">
                    <img src="/logo.webp" alt="CHEAT 777" className="h-full w-full object-cover" />
                  </div>
                  <div>
                    <div className="flex flex-wrap items-center gap-2.5">
                      <h1 className="text-gradient text-2xl font-extrabold tracking-tight sm:text-3xl">
                        CHEAT 777
                      </h1>
                      <span className="badge-pulse rounded-full border border-emerald-2/35 bg-emerald-2/10 py-0.5 pl-6 pr-2.5 text-[10px] font-semibold uppercase tracking-wider text-emerald-fg">
                        VPS Security {SITE_VERSION_LABEL}
                      </span>
                    </div>
                    <p className="mt-1.5 max-w-xl text-sm text-ink-3">
                      Server-authoritative licensing, live version kill-switches, and unlimited
                      multi-device keys.
                    </p>
                  </div>
                </div>

                <div className="mt-5 flex flex-wrap gap-x-5 gap-y-2.5 text-xs text-ink-3">
                  <span className="inline-flex items-center gap-1.5">
                    <Lock className="h-3.5 w-3.5 text-brand" /> Ed25519 signed proofs
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <Activity className="h-3.5 w-3.5 text-emerald" /> Continuous main-page scan
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <InfinityIcon className="h-3.5 w-3.5 text-cyan" /> Unlimited key support
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <Link2 className="h-3.5 w-3.5 text-blue" /> HWID binding
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <Cpu className="h-3.5 w-3.5 text-indigo" /> AI-readable protocol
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
                      <div className="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-ink-4">
                        <Sparkles
                          className={cn(
                            "h-3 w-3",
                            index === 0 && "text-brand",
                            index === 1 && "text-indigo",
                            index === 2 && "text-cyan",
                            index === 3 && "text-emerald",
                            index === 4 && "text-brand",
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

          <div key={tab} className="mt-7 animate-fade-in-up">
            {tab === "applications" && (
              <ApplicationsPanel
                onStatsChanged={() => void refreshStats()}
                focusApplicationId={activeAppId}
              />
            )}
            {tab === "keys" && (
              <KeysPanel
                onStatsChanged={() => void refreshStats()}
                activeApplicationId={activeAppId}
              />
            )}
            {tab === "resellers" && (
              <ResellersOverview
                onChanged={() => void refreshStats()}
                applicationId={activeAppId}
              />
            )}
            {tab === "runs" && <ActivityPanel kind="runs" applicationId={activeAppId} />}
            {tab === "logins" && <ActivityPanel kind="logins" applicationId={activeAppId} />}
            {tab === "sdk" && <SdkQuickstartPanel />}
            {tab === "audit" && <AuditLogsPanel applicationId={activeAppId} />}
          </div>

          {/* ── Protocol manifest ────────────────────────────────── */}
          <div className="glass card-hover mt-10 animate-fade-in-up overflow-hidden rounded-2xl" style={{ animationDelay: "420ms" }}>
            <button
              type="button"
              onClick={() => setProtocolOpen((current) => !current)}
              className="flex w-full items-center justify-between gap-4 px-6 py-5 text-left"
            >
              <div className="flex items-center gap-3.5">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-brand-2/30 bg-brand-2/12">
                  <Terminal className="h-4 w-4 text-brand-fg" />
                </div>
                <div>
                  <div className="text-sm font-semibold text-ink-strong">
                    Protocol Manifest for AI Agents
                  </div>
                  <div className="mt-0.5 font-mono text-xs text-ink-3">
                    {BASE_URL}/api/integration/manifest
                  </div>
                </div>
              </div>
              <span className="tab-pill inline-flex items-center gap-1.5 border border-line-strong px-3 py-1.5 text-xs font-medium text-ink-2">
                {protocolOpen ? "Hide" : "Read"}
              </span>
            </button>
            {protocolOpen && (
              <div className="animate-fade-in border-t border-line px-6 py-5 text-sm leading-relaxed text-ink-3">
                <p>
                  Point your AI agent to{" "}
                  <code className="rounded bg-well-3 px-1.5 py-0.5 font-mono text-xs text-brand-fg">
                    {BASE_URL}/api/integration/manifest
                  </code>{" "}
                  with your application&apos;s <code className="text-brand-fg">APP_ID</code> and{" "}
                  <code className="text-brand-fg">SIGNING_PUBLIC_KEY</code>.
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
      </div>
    </div>
  );
}
