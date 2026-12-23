"use client";

/**
 * Deploy Status — the one place that answers "are all three services on the
 * same version, and when did each one last deploy?".
 *
 * Two sources, merged: `GET /api/status` for the live Render build and the live
 * GitHub HEAD, plus the snapshot `scripts\build-panel.ps1` baked into this
 * bundle (Netlify publish time, and the fallback when the API is cold). No
 * deploy token ever reaches the browser.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, Cloud, Github, RefreshCw, Server, TriangleAlert } from "lucide-react";
import {
  DEPLOY_STATUS,
  SERVICES,
  formatDeployTime,
  mergeLiveStatus,
  relativeDeployTime,
  schemaIsStale,
  schemaStatusLabel,
  statusSourceLabel,
  versionsInSync,
  type LiveDeployStatus,
  type ServiceKey,
  type ServiceStatus,
} from "@/lib/deploy-status";
import { getLiveDeployStatus } from "@/lib/api";
import { SITE_VERSION_LABEL } from "@/lib/site-version";
import { cn } from "@/lib/utils";

/** The API answers within seconds when awake; poll politely. */
const LIVE_REFRESH_MS = 60_000;

const SERVICE_ICON: Record<ServiceKey, typeof Cloud> = {
  github: Github,
  netlify: Cloud,
  render: Server,
};

const SERVICE_TONE: Record<ServiceKey, { tile: string; icon: string; accent: string }> = {
  github: {
    tile: "border-line bg-wash",
    icon: "text-ink-strong",
    accent: "from-slate-500/25",
  },
  netlify: {
    tile: "border-cyan-2/25 bg-cyan-2/8",
    icon: "text-cyan-fg",
    accent: "from-cyan-2/25",
  },
  render: {
    tile: "border-brand-2/25 bg-brand-2/8",
    icon: "text-brand-fg",
    accent: "from-brand-2/25",
  },
};

function statusText(service: ServiceKey, status: ServiceStatus): { label: string; tone: string } {
  if (service === "render" && status.online === false) {
    return { label: "asleep / unreachable", tone: "text-amber-fg" };
  }
  if (service !== "render" && !status.deployed_at) {
    return { label: "no timestamp baked", tone: "text-ink-4" };
  }
  return { label: "live", tone: "text-emerald-fg" };
}

export function DeployStatusPanel() {
  const [live, setLive] = useState<LiveDeployStatus | null>(null);
  const [checking, setChecking] = useState(false);
  const [pulse, setPulse] = useState(0);
  const status = useMemo(() => mergeLiveStatus(DEPLOY_STATUS, live), [live]);
  const inSync = useMemo(() => versionsInSync(status), [status]);
  const versions = useMemo(
    () => SERVICES.map((service) => status[service.key]?.version ?? "?"),
    [status],
  );

  const refresh = useCallback(() => {
    setChecking(true);
    // Re-render for the relative timestamps, then swap in the live reading.
    setPulse((value) => value + 1);
    void getLiveDeployStatus()
      .then((data) => data && setLive(data))
      .finally(() => setChecking(false));
  }, []);

  useEffect(() => {
    refresh();
    const timer = setInterval(refresh, LIVE_REFRESH_MS);
    return () => clearInterval(timer);
  }, [refresh]);

  return (
    <section key={pulse} className="flex flex-col gap-5">
      {/* header */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-brand-2/30 bg-brand-2/12">
              <RefreshCw className="h-4.5 w-4.5 text-brand-fg" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-ink-strong">Deploy Status</h2>
              <p className="mt-0.5 text-xs text-ink-3">
                Live from the API, with the snapshot baked into this build.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.16em]",
                inSync
                  ? "border-emerald-2/35 bg-emerald-2/10 text-emerald-fg"
                  : "border-amber-2/35 bg-amber-2/10 text-amber-fg",
              )}
            >
              {inSync ? (
                <CheckCircle2 className="h-3 w-3" />
              ) : (
                <TriangleAlert className="h-3 w-3" />
              )}
              {inSync ? "All in sync" : "Version drift"}
            </span>
            <button
              type="button"
              onClick={refresh}
              disabled={checking}
              className="inline-flex items-center gap-1.5 rounded-full border border-line bg-wash px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.16em] text-ink-3 transition hover:border-brand-2/40 hover:text-brand-fg disabled:opacity-60"
            >
              <RefreshCw className={cn("h-3 w-3", checking && "animate-spin")} />
              {checking ? "Checking" : "Refresh"}
            </button>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1.5 font-mono text-[11px] text-ink-4">
          <span>panel {SITE_VERSION_LABEL}</span>
          <span className="text-ink-4/50">·</span>
          <span>github {versions[0]}</span>
          <span className="text-ink-4/50">·</span>
          <span>netlify {versions[1]}</span>
          <span className="text-ink-4/50">·</span>
          <span>render {versions[2]}</span>
          <span className="text-ink-4/50">·</span>
          <span>snapshot {formatDeployTime(status.generated_at)}</span>
          <span className="text-ink-4/50">·</span>
          <span className={live ? "text-emerald-fg" : "text-ink-4"}>
            {live ? `api ${formatDeployTime(live.generated_at)}` : "api unreachable — baked values only"}
          </span>
          {live ? (
            <>
              <span className="text-ink-4/50">·</span>
              <span className={schemaIsStale(live.migrations) ? "text-amber-fg" : "text-ink-4"}>
                {schemaStatusLabel(live.migrations)}
              </span>
            </>
          ) : null}
        </div>
      </div>

      {/* per-service cards */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {SERVICES.map((service, index) => {
          const data = status[service.key];
          const Icon = SERVICE_ICON[service.key];
          const tone = SERVICE_TONE[service.key];
          const state = statusText(service.key, data);
          return (
            <article
              key={service.key}
              className={cn(
                "glass card-hover reveal relative overflow-hidden rounded-2xl px-5 py-5",
                tone.tile,
              )}
              style={{ animationDelay: `${index * 80}ms` }}
            >
              <div
                className={cn(
                  "pointer-events-none absolute -right-10 -top-10 h-28 w-28 rounded-full bg-gradient-to-br to-transparent blur-2xl",
                  tone.accent,
                )}
                aria-hidden="true"
              />
              <div className="relative flex items-start justify-between gap-3">
                <div className="flex items-center gap-3">
                  <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-line bg-wash">
                    <Icon className={cn("h-4 w-4", tone.icon)} />
                  </div>
                  <div>
                    <div className="text-sm font-semibold text-ink-strong">{service.name}</div>
                    <div className="text-[10px] uppercase tracking-[0.18em] text-ink-4">
                      {service.detail}
                    </div>
                  </div>
                </div>
                <span className="rounded-md border border-line bg-wash px-1.5 py-px font-mono text-[10px] font-semibold text-ink-3">
                  v{data.version}
                </span>
              </div>

              <dl className="relative mt-4 space-y-2.5 text-xs">
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="text-ink-4">Deployed</dt>
                  <dd className="text-right font-mono text-[11px] text-ink-2">
                    {formatDeployTime(data.deployed_at)}
                    {data.deployed_at && (
                      <span className="ml-1.5 text-ink-4">({relativeDeployTime(data.deployed_at)})</span>
                    )}
                  </dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="text-ink-4">State</dt>
                  <dd className={cn("font-mono text-[11px]", state.tone)}>{state.label}</dd>
                </div>
                <div className="flex items-baseline justify-between gap-3">
                  <dt className="text-ink-4">Source</dt>
                  <dd className="text-right font-mono text-[11px] text-ink-3">
                    {statusSourceLabel(data)}
                  </dd>
                </div>
                {service.key === "github" && data.sha && (
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-ink-4">Commit</dt>
                    <dd className="font-mono text-[11px] text-ink-2">{data.sha}</dd>
                  </div>
                )}
                {service.key === "netlify" && data.deploy_id && (
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-ink-4">Deploy</dt>
                    <dd className="truncate font-mono text-[11px] text-ink-2" title={data.deploy_id}>
                      {data.deploy_id.slice(0, 10)}…
                    </dd>
                  </div>
                )}
                {service.key === "render" && data.url && (
                  <div className="flex items-baseline justify-between gap-3">
                    <dt className="text-ink-4">Endpoint</dt>
                    <dd className="truncate font-mono text-[11px] text-ink-2" title={data.url}>
                      {data.url.replace(/^https?:\/\//, "")}
                    </dd>
                  </div>
                )}
                {service.key === "github" && data.message && (
                  <div className="pt-1">
                    <dt className="text-ink-4">Last message</dt>
                    <dd className="mt-1 line-clamp-2 text-[11px] text-ink-3">{data.message}</dd>
                  </div>
                )}
              </dl>
            </article>
          );
        })}
      </div>

      <p className="px-1 text-[11px] leading-relaxed text-ink-4">
        Render and GitHub are read live from <span className="font-mono">GET /api/status</span>;
        Netlify is the snapshot <span className="font-mono">scripts\build-panel.ps1</span> baked into
        this bundle, because the page you are looking at is the published build. No deploy token
        ever reaches the browser. Run <span className="font-mono">scripts\auto-update.ps1</span> to
        move all three at once.
      </p>
    </section>
  );
}
