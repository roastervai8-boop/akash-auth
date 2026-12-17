"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Activity, Loader2, RefreshCw, Shield } from "lucide-react";
import { listAuditLogs, type ApiError, type AuditLogRecord } from "@/lib/api";
import { cn, formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";

function actionTone(action: string): string {
  if (action.includes("delete") || action.includes("revoke")) {
    return "border-red-500/30 bg-red-500/12 text-red-300";
  }
  if (action.includes("create")) {
    return "border-emerald-500/30 bg-emerald-500/12 text-emerald-300";
  }
  if (action.includes("update") || action.includes("reset")) {
    return "border-amber-500/30 bg-amber-500/12 text-amber-300";
  }
  return "border-violet-500/30 bg-violet-500/12 text-violet-200";
}

export function AuditLogsPanel({
  applicationId,
}: {
  /** Public app id selected in the sidebar's ACTIVE APPLICATION switcher. */
  applicationId?: string | null;
}) {
  const { error: toastError } = useToast();
  const [logs, setLogs] = useState<AuditLogRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<"all" | "application" | "license_key" | "session">("all");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setLogs(await listAuditLogs());
    } catch (err) {
      toastError((err as ApiError).message || "Could not load audit logs");
    } finally {
      setLoading(false);
    }
  }, [toastError]);

  useEffect(() => {
    void load();
  }, [load]);

  const visible = useMemo(() => {
    const byType =
      filter === "all" ? logs : logs.filter((row) => row.target_type === filter);
    if (!applicationId) return byType;
    // Application actions carry the public app_id as the target; key and
    // session actions carry it inside the details payload.
    return byType.filter((row) => {
      const details = (row.details ?? {}) as Record<string, unknown>;
      const candidates = [details.application_id, details.app_id, details.application_app_id];
      if (candidates.some((value) => typeof value === "string" && value === applicationId)) {
        return true;
      }
      return row.target_id === applicationId;
    });
  }, [logs, filter, applicationId]);

  return (
    <section className="glass rounded-2xl p-6">
      <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/25">
            <Activity className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">Security &amp; Audit Trail</h2>
            <p className="text-xs text-slate-400">
              Latest 100 admin actions, version bumps, key updates, HWID resets, and session revocations.
            </p>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-xl border border-white/10 bg-black/30 p-0.5 text-xs">
            {(
              [
                { id: "all", label: "All" },
                { id: "application", label: "Apps" },
                { id: "license_key", label: "Keys" },
                { id: "session", label: "Sessions" },
              ] as const
            ).map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => setFilter(item.id)}
                className={cn(
                  "rounded-lg px-2.5 py-1 transition",
                  filter === item.id
                    ? "bg-violet-500/20 text-white"
                    : "text-slate-400 hover:text-slate-200",
                )}
              >
                {item.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => void load()}
            className="btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {loading ? (
        <div className="flex items-center gap-2 py-10 text-sm text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading audit trail...
        </div>
      ) : visible.length === 0 ? (
        <div className="rounded-xl border border-dashed border-white/10 px-4 py-10 text-center text-sm text-slate-500">
          No audit events recorded for this filter{applicationId ? " and application" : ""}.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-white/8 bg-black/25">
          <table className="w-full min-w-[760px] text-left text-xs">
            <thead>
              <tr className="border-b border-white/8 bg-white/[0.02] text-[10px] uppercase tracking-widest text-slate-400">
                <th className="px-4 py-3">Event</th>
                <th className="px-4 py-3">Target</th>
                <th className="px-4 py-3">Details</th>
                <th className="px-4 py-3">IP</th>
                <th className="px-4 py-3">Time</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((row) => (
                <tr key={row.id} className="border-b border-white/5 last:border-0 hover:bg-white/[0.02]">
                  <td className="px-4 py-3">
                    <span
                      className={cn(
                        "inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-medium",
                        actionTone(row.action),
                      )}
                    >
                      <Shield className="h-2.5 w-2.5" />
                      {row.action}
                    </span>
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-200">{row.target_id ?? "—"}</td>
                  <td className="px-4 py-3 font-mono text-[11px] text-slate-400">
                    {Object.keys(row.details || {}).length > 0
                      ? JSON.stringify(row.details)
                      : "—"}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-400">{row.ip_address ?? "—"}</td>
                  <td className="px-4 py-3 text-slate-400">{formatDate(row.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
