/**
 * Live deploy status for the three services that carry AKASH AUTH.
 *
 * Two sources, merged in the panel:
 *
 * 1. `deploy-status.json` - written by scripts\build-panel.ps1 at build time and
 *    baked into the bundle. Always available, no login, no token in the browser,
 *    but it is a snapshot taken *before* the push, so GitHub and Render can read
 *    one version behind.
 * 2. `GET /api/status` - answered by the running API: the live build marker of
 *    the deployed container and the live HEAD commit on GitHub. The panel merges
 *    it over the snapshot for those two services.
 *
 * Netlify has no token-free read, and it does not need one: the bundle the
 * browser is running *is* the published build, so its baked value is exact.
 */
import deployStatus from "@/lib/deploy-status.json";

export interface ServiceStatus {
  version: string;
  deployed_at: string | null;
  sha?: string | null;
  message?: string | null;
  deploy_id?: string | null;
  online?: boolean;
  url?: string;
  /** "live" = measured by the API now, "baked" = snapshot from this build. */
  source?: "live" | "build" | "boot" | "baked";
}

export interface DeployStatus {
  generated_at: string;
  github: ServiceStatus;
  netlify: ServiceStatus;
  render: ServiceStatus;
}

/** One service exactly as `GET /api/status` reports it. */
export interface LiveServiceStatus {
  version: string | null;
  deployed_at: string | null;
  sha?: string | null;
  message?: string | null;
  online?: boolean;
  source?: "live" | "build" | "boot" | "panel";
}

export interface LiveDeployStatus {
  version: string;
  generated_at: string;
  github: LiveServiceStatus;
  netlify: LiveServiceStatus;
  render: LiveServiceStatus;
  migrations?: LiveMigrationStatus;
}

/**
 * Alembic state of the API's database. A migration that failed on the server
 * leaves the old schema in place, so the panel has to say so out loud.
 */
export interface LiveMigrationStatus {
  applied: string | null;
  expected: string | null;
  up_to_date: boolean;
}

export const DEPLOY_STATUS = deployStatus as DeployStatus;

export type ServiceKey = "github" | "netlify" | "render";

/**
 * Overlay the live API reading on the baked snapshot.
 *
 * - `render` is always trusted: the running process answers with its own build
 *   marker, so the version is live even when the timestamp falls back to
 *   container start (`source: "boot"`, common after a free-tier cold start).
 * - `github` is only taken when the API actually read the HEAD commit; a
 *   `source: "build"` entry just echoes the API's own marker and is never better
 *   than the snapshot this panel was built from.
 * - `netlify` is left to the snapshot (see the header note).
 */
export function mergeLiveStatus(
  baked: DeployStatus = DEPLOY_STATUS,
  live: LiveDeployStatus | null,
): DeployStatus {
  if (!live) return baked;
  const accepted: Record<"github" | "render", readonly string[]> = {
    github: ["live"],
    render: ["live", "boot"],
  };
  const fromSnapshot = (key: ServiceKey): ServiceStatus => ({
    ...baked[key],
    source: baked[key]?.version ? "baked" : undefined,
  });
  const merged: DeployStatus = {
    generated_at: baked.generated_at,
    github: fromSnapshot("github"),
    netlify: fromSnapshot("netlify"),
    render: fromSnapshot("render"),
  };
  for (const key of ["github", "render"] as const) {
    const entry = live[key];
    if (!entry?.version) continue;
    if (!accepted[key].includes(entry.source ?? "")) continue;
    merged[key] = {
      ...merged[key],
      version: entry.version,
      deployed_at: entry.deployed_at ?? baked[key]?.deployed_at ?? null,
      sha: entry.sha ?? baked[key]?.sha ?? null,
      message: entry.message ?? baked[key]?.message ?? null,
      online: entry.online !== false,
      // Only "live" and "boot" pass the filter above; "build"/"panel" stay out.
      source: entry.source === "boot" ? "boot" : "live",
    };
  }
  return merged;
}

/** Short provenance label for one service tile. */
export function statusSourceLabel(service: ServiceStatus | undefined): string {
  switch (service?.source) {
    case "live":
      return "live api";
    case "boot":
      return "live api · container start";
    case "baked":
      return "baked snapshot";
    default:
      return "unknown";
  }
}

/** True when the live database schema is not the one this build expects. */
export function schemaIsStale(migrations: LiveMigrationStatus | undefined): boolean {
  return !!migrations && !migrations.up_to_date;
}

/** One-line schema state for the API row of the panel. */
export function schemaStatusLabel(migrations: LiveMigrationStatus | undefined): string {
  if (!migrations) return "schema unknown";
  const { applied, expected } = migrations;
  if (migrations.up_to_date && applied) return `schema ${applied}`;
  if (applied && expected && applied !== expected) return `schema behind: ${applied} → ${expected}`;
  return expected ? `schema unconfirmed (expects ${expected})` : "schema unconfirmed";
}

export interface ServiceMeta {
  key: ServiceKey;
  name: string;
  detail: string;
}

export const SERVICES: ServiceMeta[] = [
  { key: "github", name: "GitHub", detail: "Source + push" },
  { key: "netlify", name: "Netlify", detail: "Panel host" },
  { key: "render", name: "Render", detail: "API + database" },
];

/** True when every service reports the same version string. */
export function versionsInSync(status: DeployStatus = DEPLOY_STATUS): boolean {
  const values = SERVICES.map((service) => status[service.key]?.version).filter(Boolean);
  return values.length > 0 && new Set(values).size === 1;
}

/** Human-readable local time, or "—" when the timestamp is unknown. */
export function formatDeployTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString(undefined, {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

/** "3 min ago" style relative label. */
export function relativeDeployTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const seconds = Math.round((Date.now() - date.getTime()) / 1000);
  if (seconds < 0) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return `${days} d ago`;
}
