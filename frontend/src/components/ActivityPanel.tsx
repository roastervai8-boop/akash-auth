"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Loader2, LogIn, Monitor, RefreshCw, Shield } from "lucide-react";
import { listActivity, type ActivityKind, type ApiError, type AuditLogRecord } from "@/lib/api";
import { cn, formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";

type Kind = ActivityKind;

const CONFIG = {
  logins: {
    title: "Login Details",
    description: "Every key login attempt — username, PC name, platform, key, IP, and outcome.",
    icon: LogIn,
    empty: "No key logins recorded yet. Log in from your app and entries will appear here.",
    iconTone: "bg-emerald-2/15 text-emerald-fg ring-emerald-2/25",
  },
  runs: {
    title: "Run Details",
    description: "EXE startup checks and live session scans — PC name, app version, and IP.",
    icon: Monitor,
    empty: "No app runs recorded yet. Launch your EXE and check-ins will appear here.",
    iconTone: "bg-cyan-2/15 text-cyan-fg ring-cyan-2/25",
  },
} as const;

interface Column {
  header: string;
  render: (row: AuditLogRecord) => React.ReactNode;
}

function detailString(row: AuditLogRecord, key: string): string | null {
  const value = (row.details ?? {})[key];
  return typeof value === "string" && value.length > 0 ? value : null;
}

function detailBool(row: AuditLogRecord, key: string): boolean | null {
  const value = (row.details ?? {})[key];
  return typeof value === "boolean" ? value : null;
}

function columnsFor(kind: Kind): Column[] {
  const time: Column = {
    header: "Time",
    render: (row) => <span className="whitespace-nowrap text-ink-3">{formatDate(row.created_at)}</span>,
  };
  const ip: Column = {
    header: "IP Address",
    render: (row) => <span className="font-mono text-ink-2">{row.ip_address ?? "—"}</span>,
  };
  const device: Column = {
    header: "PC / Device",
    render: (row) => {
      const ua = detailString(row, "user_agent");
      return (
        <div className="max-w-[210px]">
          <div className="truncate font-mono text-ink">{detailString(row, "device_id") ?? "—"}</div>
          {ua && (
            <div className="truncate text-[10px] text-ink-5" title={ua}>
              {ua}
            </div>
          )}
        </div>
      );
    },
  };
  const platform: Column = {
    header: "Platform",
    render: (row) => (
      <span className="capitalize text-ink-2">{detailString(row, "platform") ?? "—"}</span>
    ),
  };

  if (kind === "logins") {
    const status: Column = {
      header: "Status",
      render: (row) => {
        const ok = row.action === "sdk.login";
        const reason = detailString(row, "reason") ?? (ok ? "AUTH_OK" : "FAILED");
        return (
          <span
            className={cn(
              "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-medium",
              ok
                ? "border-emerald-2/30 bg-emerald-2/12 text-emerald-fg"
                : "border-red-2/30 bg-red-2/12 text-red-fg",
            )}
          >
            <Shield className="h-2.5 w-2.5" />
            {reason}
          </span>
        );
      },
    };
    const username: Column = {
      header: "Username",
      render: (row) => (
        <span className="font-medium text-ink">{detailString(row, "username") ?? "—"}</span>
      ),
    };
    const key: Column = {
      header: "License Key",
      render: (row) => {
        const label = detailString(row, "key_label");
        const masked = detailString(row, "key_masked");
        return (
          <div className="max-w-[190px]">
            {label && <div className="truncate text-ink-2">{label}</div>}
            <div className={cn("truncate font-mono text-[10px]", label ? "text-ink-4" : "text-ink-2")}>
              {masked ?? "—"}
            </div>
          </div>
        );
      },
    };
    const version: Column = {
      header: "Version",
      render: (row) => (
        <span className="font-mono text-ink-3">{detailString(row, "app_version") ?? "—"}</span>
      ),
    };
    return [time, status, username, device, platform, key, version, ip];
  }

  const source: Column = {
    header: "Signal",
    render: (row) => {
      const isHeartbeat = detailString(row, "source") === "heartbeat";
      return (
        <span
          className={cn(
            "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[10px] font-medium",
            isHeartbeat
              ? "border-brand-2/30 bg-brand-2/12 text-brand-fg"
              : "border-cyan-2/30 bg-cyan-2/12 text-cyan-fg",
          )}
        >
          {isHeartbeat ? "Live scan" : "Startup"}
        </span>
      );
    },
  };
  const app: Column = {
    header: "Application",
    render: (row) => {
      const name = detailString(row, "app_name") ?? detailString(row, "app_id");
      const version = detailString(row, "app_version");
      return (
        <div className="max-w-[190px]">
          <div className="truncate text-ink">{name ?? "—"}</div>
          {version && <div className="font-mono text-[10px] text-ink-4">v{version}</div>}
        </div>
      );
    },
  };
  const status: Column = {
    header: "Status",
    render: (row) => {
      const valid = detailBool(row, "valid");
      const reason = detailString(row, "reason");
      const ok = valid === true;
      return (
        <span
          className={cn(
            "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-medium",
            ok
              ? "border-emerald-2/30 bg-emerald-2/12 text-emerald-fg"
              : "border-red-2/30 bg-red-2/12 text-red-fg",
          )}
        >
          <Shield className="h-2.5 w-2.5" />
          {ok ? "Running" : (reason ?? "Invalid")}
        </span>
      );
    },
  };
  return [time, source, device, app, platform, status, ip];
}

export function ActivityPanel({
  kind,
  applicationId,
}: {
  kind: Kind;
  /** Public app id selected in the sidebar's ACTIVE APPLICATION switcher. */
  applicationId?: string | null;
}) {
  const { error: toastError } = useToast();
  const [rows, setRows] = useState<AuditLogRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const cfg = CONFIG[kind];
  const columns = useMemo(() => columnsFor(kind), [kind]);
  const Icon = cfg.icon;

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setRows(await listActivity(kind));
    } catch (err) {
      toastError((err as ApiError).message || "Could not load activity");
    } finally {
      setLoading(false);
    }
  }, [kind, toastError]);

  useEffect(() => {
    void load();
  }, [load]);

  // Scope the feed to the application picked in the rail. Rows carry the
  // public app_id in their details payload.
  const visibleRows = useMemo(() => {
    if (!applicationId) return rows;
    return rows.filter((row) => {
      const details = (row.details ?? {}) as Record<string, unknown>;
      const id = details.app_id;
      return typeof id === "string" && id === applicationId;
    });
  }, [rows, applicationId]);

  return (
    <section className="glass rounded-2xl p-6">
      <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <div className={cn("flex h-10 w-10 items-center justify-center rounded-xl ring-1", cfg.iconTone)}>
            <Icon className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-ink-strong">{cfg.title}</h2>
            <p className="text-xs text-ink-3">{cfg.description}</p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      {loading ? (
        <div className="flex items-center gap-2 py-10 text-sm text-ink-3">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading {cfg.title.toLowerCase()}...
        </div>
      ) : visibleRows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-line-strong px-4 py-10 text-center text-sm text-ink-4">
          {applicationId ? "No activity for the selected application yet." : cfg.empty}
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-line bg-well">
          <table className="w-full min-w-[980px] text-left text-xs">
            <thead>
              <tr className="border-b border-line bg-wash text-[10px] uppercase tracking-widest text-ink-3">
                {columns.map((column) => (
                  <th key={column.header} className="px-4 py-3">
                    {column.header}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visibleRows.map((row) => (
                <tr key={row.id} className="border-b border-line-soft last:border-0 hover:bg-wash">
                  {columns.map((column) => (
                    <td key={column.header} className="px-4 py-3 align-top">
                      {column.render(row)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
