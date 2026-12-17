"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Copy,
  KeyRound,
  Loader2,
  Plus,
  Power,
  RefreshCw,
  Trash2,
  UserPlus,
} from "lucide-react";
import {
  createReseller,
  deleteReseller,
  listResellers,
  updateReseller,
  type ApiError,
  type ResellerRecord,
} from "@/lib/api";
import { cn, copyToClipboard, formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";

/**
 * Per-application reseller management — a sub-tab of the selected
 * application, NOT a seventh dashboard tab.
 *
 * The admin picks this application, mints a reseller username, and hands
 * the reseller the panel link + credentials. From that moment the reseller
 * signs in on their own page and mints keys for this application only.
 */
export function ResellersPanel({ applicationId }: { applicationId: string }) {
  const { success, error: toastError } = useToast();
  const [resellers, setResellers] = useState<ResellerRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [username, setUsername] = useState("");
  const [creating, setCreating] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  /** The one-time password from create/reset — shown until dismissed. */
  const [freshPassword, setFreshPassword] = useState<{
    username: string;
    password: string;
  } | null>(null);

  const load = useCallback(async () => {
    try {
      const rows = await listResellers(applicationId);
      setResellers(rows);
    } catch (err) {
      toastError((err as ApiError).message || "Could not load resellers");
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [applicationId]);

  useEffect(() => {
    setLoading(true);
    setFreshPassword(null);
    void load();
  }, [load]);

  const panelUrl =
    typeof window !== "undefined" ? `${window.location.origin}/reseller` : "/reseller";

  const handleCreate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = username.trim().toLowerCase();
    if (!name) return;
    setCreating(true);
    try {
      const created = await createReseller({ application_id: applicationId, username: name });
      if (created.password) {
        setFreshPassword({ username: created.username, password: created.password });
      }
      setUsername("");
      success(`Reseller "${created.username}" created`);
      await load();
    } catch (err) {
      toastError((err as ApiError).message || "Could not create reseller");
    } finally {
      setCreating(false);
    }
  };

  const run = async (id: string, action: () => Promise<void>, failMessage: string) => {
    setBusyId(id);
    try {
      await action();
      await load();
    } catch (err) {
      toastError((err as ApiError).message || failMessage);
    } finally {
      setBusyId(null);
    }
  };

  const handleToggle = (row: ResellerRecord) =>
    run(
      row.id,
      async () => {
        await updateReseller(row.id, { is_active: !row.is_active });
        success(row.is_active ? `Disabled ${row.username}` : `Enabled ${row.username}`);
      },
      "Could not update reseller",
    );

  const handleResetPassword = (row: ResellerRecord) =>
    run(
      row.id,
      async () => {
        // Server mints a fresh password when reset_password is set.
        const updated = await updateReseller(row.id, { reset_password: true });
        if (updated.password) {
          setFreshPassword({ username: updated.username, password: updated.password });
        }
        success(`Password reset for ${row.username}`);
      },
      "Could not reset password",
    );

  const handleDelete = (row: ResellerRecord) =>
    run(
      row.id,
      async () => {
        await deleteReseller(row.id);
        success(`Reseller ${row.username} deleted — their keys keep working`);
      },
      "Could not delete reseller",
    );

  const copy = async (value: string, label: string) => {
    const ok = await copyToClipboard(value);
    if (ok) success(label);
    else toastError("Clipboard blocked by the browser");
  };

  return (
    <div className="mt-5 space-y-5">
      <div className="rounded-xl border border-violet-500/20 bg-violet-500/5 p-4 text-xs text-slate-300">
        <div className="flex items-start gap-2.5">
          <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-violet-300" />
          <div>
            <strong className="text-white">Resellers sell keys for this application only.</strong>{" "}
            Create a username, send the reseller the panel link below, and they sign in with
            their own password. They can mint and read keys for{" "}
            <strong className="text-violet-200">{applicationId}</strong> — nothing else, and they
            never see the admin dashboard.
          </div>
        </div>
      </div>

      {freshPassword && (
        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="space-y-2">
              <p className="text-xs font-semibold text-amber-200">
                Password for {freshPassword.username} — shown once, copy it now.
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <code className="rounded-lg border border-amber-500/30 bg-black/40 px-2.5 py-1.5 font-mono text-sm text-amber-100">
                  {freshPassword.password}
                </code>
                <button
                  type="button"
                  onClick={() =>
                    void copy(freshPassword.password, "Password copied")
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.03] px-2.5 py-1.5 text-[11px] text-slate-300 transition hover:border-violet-500/40 hover:text-violet-200"
                >
                  <Copy className="h-3.5 w-3.5" /> Copy
                </button>
              </div>
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                <span>Panel link:</span>
                <code className="font-mono text-violet-200">{panelUrl}</code>
                <button
                  type="button"
                  onClick={() => void copy(panelUrl, "Panel link copied")}
                  className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.03] px-2 py-1 text-[11px] text-slate-300 transition hover:border-violet-500/40 hover:text-violet-200"
                >
                  <Copy className="h-3 w-3" /> Copy link
                </button>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setFreshPassword(null)}
              className="text-slate-400 hover:text-white"
              aria-label="Dismiss"
            >
              ✕
            </button>
          </div>
        </div>
      )}

      <form onSubmit={handleCreate} className="flex flex-col gap-3 sm:flex-row">
        <div className="relative flex-1">
          <UserPlus className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
          <input
            className="input-field pl-9 text-xs"
            placeholder="reseller username (e.g. seller01)"
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            minLength={3}
            maxLength={50}
            pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]{2,49}"
            title="3-50 chars: letters, numbers, dot, dash, underscore"
            required
          />
        </div>
        <button
          type="submit"
          disabled={creating}
          className="btn-primary inline-flex items-center justify-center gap-1.5 rounded-xl px-4 py-2.5 text-xs font-medium"
        >
          {creating ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Plus className="h-3.5 w-3.5" />
          )}
          Create reseller
        </button>
      </form>

      <div className="flex items-center justify-between">
        <p className="text-xs text-slate-400">
          {resellers.length} reseller{resellers.length === 1 ? "" : "s"} on this application.
        </p>
        <button
          type="button"
          onClick={() => void load()}
          className="btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Refresh
        </button>
      </div>

      {loading ? (
        <div className="flex items-center gap-2 text-sm text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading resellers...
        </div>
      ) : resellers.length === 0 ? (
        <div className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center text-xs text-slate-500">
          No resellers yet. Create a username above to start selling keys for this application.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-white/8 bg-black/25">
          <table className="w-full min-w-[680px] text-left text-xs">
            <thead>
              <tr className="border-b border-white/8 text-[10px] uppercase tracking-widest text-slate-400">
                <th className="px-4 py-3">Username</th>
                <th className="px-4 py-3">Keys</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Last Login</th>
                <th className="px-4 py-3">Created</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {resellers.map((row) => (
                <tr key={row.id} className="border-b border-white/5 last:border-0">
                  <td className="px-4 py-3 font-mono text-violet-200">{row.username}</td>
                  <td className="px-4 py-3 text-slate-300">{row.key_count}</td>
                  <td className="px-4 py-3">
                    <span
                      className={cn(
                        "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase",
                        row.is_active
                          ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                          : "border-red-500/30 bg-red-500/10 text-red-300",
                      )}
                    >
                      {row.is_active ? "active" : "disabled"}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-slate-400">
                    {row.last_login_at ? formatDate(row.last_login_at) : "never"}
                  </td>
                  <td className="px-4 py-3 text-slate-400">{formatDate(row.created_at)}</td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleResetPassword(row)}
                        disabled={busyId === row.id}
                        className="rounded-lg border border-white/10 bg-white/[0.03] px-2 py-1 text-[11px] text-slate-300 transition hover:border-violet-500/40 hover:text-violet-200 disabled:opacity-50"
                        title="Reset password"
                      >
                        Reset PW
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleToggle(row)}
                        disabled={busyId === row.id}
                        className="rounded-lg p-1.5 text-slate-400 transition hover:bg-white/5 hover:text-white disabled:opacity-50"
                        title={row.is_active ? "Disable reseller" : "Enable reseller"}
                      >
                        <Power className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDelete(row)}
                        disabled={busyId === row.id}
                        className="rounded-lg p-1.5 text-slate-400 transition hover:bg-red-500/10 hover:text-red-300 disabled:opacity-50"
                        title="Delete reseller (keys keep working)"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
