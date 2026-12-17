"use client";

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Copy,
  KeyRound,
  Loader2,
  Plus,
  Power,
  RefreshCw,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import {
  createReseller,
  deleteReseller,
  listApplications,
  listKeysByReseller,
  listResellers,
  updateReseller,
  type ApiError,
  type Application,
  type KeyRecord,
  type ResellerRecord,
} from "@/lib/api";
import { cn, copyToClipboard, formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";
import { KeyChips } from "@/components/KeyChips";

/**
 * Global Resellers overview — one place in the admin nav to:
 *
 *   * create a reseller username and pick which application it sells for,
 *   * see every reseller across every application with how many keys each
 *     has minted,
 *   * drill into a reseller's exact keys, reset passwords, disable or
 *     delete accounts.
 *
 * The per-application "Resellers" sub-tab inside an app's detail view
 * stays as the scoped drill-down; this panel is the fleet-wide view.
 */
export function ResellersOverview({
  onChanged,
  applicationId,
}: {
  onChanged?: () => void;
  /** Public app id selected in the sidebar's ACTIVE APPLICATION switcher. */
  applicationId?: string | null;
}) {
  const { success, error: toastError } = useToast();
  const [resellers, setResellers] = useState<ResellerRecord[]>([]);
  const [applications, setApplications] = useState<Application[]>([]);
  const [loading, setLoading] = useState(true);
  const [username, setUsername] = useState("");
  const [appId, setAppId] = useState("");
  const [creating, setCreating] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [freshPassword, setFreshPassword] = useState<{
    username: string;
    password: string;
  } | null>(null);
  /** Expanded row: the reseller's own minted keys. */
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [expandedKeys, setExpandedKeys] = useState<KeyRecord[]>([]);
  const [keysLoading, setKeysLoading] = useState(false);

  const load = useCallback(async () => {
    try {
      const [rows, apps] = await Promise.all([listResellers(), listApplications()]);
      setResellers(rows);
      setApplications(apps);
      setAppId((current) => current || apps[0]?.app_id || "");
    } catch (err) {
      toastError((err as ApiError).message || "Could not load resellers");
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const totalKeysMinted = resellers.reduce((sum, row) => sum + row.key_count, 0);
  const activeCount = resellers.filter((row) => row.is_active).length;

  // The rail's ACTIVE APPLICATION switcher scopes the fleet table; the create
  // form defaults to the same application.
  const visibleResellers = useMemo(
    () =>
      applicationId
        ? resellers.filter((row) => row.application_app_id === applicationId)
        : resellers,
    [resellers, applicationId],
  );

  useEffect(() => {
    if (!applicationId) return;
    setAppId(applicationId);
  }, [applicationId]);

  const handleCreate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = username.trim().toLowerCase();
    if (!name || !appId) return;
    setCreating(true);
    try {
      const created = await createReseller({ application_id: appId, username: name });
      if (created.password) {
        setFreshPassword({ username: created.username, password: created.password });
      }
      setUsername("");
      success(`Reseller "${created.username}" created for ${created.application_name}`);
      await load();
      onChanged?.();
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
      onChanged?.();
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

  const toggleKeys = async (row: ResellerRecord) => {
    if (expandedId === row.id) {
      setExpandedId(null);
      setExpandedKeys([]);
      return;
    }
    setExpandedId(row.id);
    setKeysLoading(true);
    try {
      setExpandedKeys(await listKeysByReseller(row.id));
    } catch (err) {
      toastError((err as ApiError).message || "Could not load this reseller's keys");
      setExpandedId(null);
    } finally {
      setKeysLoading(false);
    }
  };

  const copy = async (value: string, label: string) => {
    const ok = await copyToClipboard(value);
    if (ok) success(label);
    else toastError("Clipboard blocked by the browser");
  };

  const panelUrl =
    typeof window !== "undefined" ? `${window.location.origin}/reseller` : "/reseller";

  return (
    <div className="space-y-5">
      {/* ── Summary ─────────────────────────────────────────── */}
      <div className="glass rounded-2xl p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="logo-tile flex h-11 w-11 items-center justify-center rounded-xl">
              <Users className="h-5 w-5 text-white" />
            </div>
            <div>
              <h2 className="text-lg font-bold text-white">Resellers</h2>
              <p className="text-xs text-slate-400">
                Usernames that sell keys for one application each.
              </p>
            </div>
          </div>
          <div className="grid grid-cols-3 gap-2 rounded-xl border border-white/5 bg-black/25 px-4 py-2.5 text-center">
            <div className="px-2">
              <div className="text-sm font-semibold text-white">{resellers.length}</div>
              <div className="text-[10px] text-slate-500">Resellers</div>
            </div>
            <div className="px-2">
              <div className="text-sm font-semibold text-emerald-300">{activeCount}</div>
              <div className="text-[10px] text-slate-500">Active</div>
            </div>
            <div className="px-2">
              <div className="text-sm font-semibold text-violet-200">{totalKeysMinted}</div>
              <div className="text-[10px] text-slate-500">Keys minted</div>
            </div>
          </div>
        </div>

        {/* ── Create ────────────────────────────────────────── */}
        <form onSubmit={handleCreate} className="mt-5 flex flex-col gap-3 md:flex-row">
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
          <select
            className="input-field md:w-64 text-xs"
            value={appId}
            onChange={(event) => setAppId(event.target.value)}
            required
            aria-label="Application for this reseller"
          >
            {applications.length === 0 && <option value="">No applications yet</option>}
            {applications.map((app) => (
              <option key={app.id} value={app.app_id}>
                {app.name} ({app.key_count} keys)
              </option>
            ))}
          </select>
          <button
            type="submit"
            disabled={creating || !appId}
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
        <p className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
          <span>Reseller panel:</span>
          <code className="font-mono text-violet-200">{panelUrl}</code>
          <button
            type="button"
            onClick={() => void copy(panelUrl, "Panel link copied")}
            className="inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[11px] text-slate-300 transition hover:border-violet-500/40 hover:text-violet-200"
          >
            <Copy className="h-3 w-3" /> Copy link
          </button>
        </p>

        {freshPassword && (
          <div className="mt-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4">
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
                    onClick={() => void copy(freshPassword.password, "Password copied")}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.03] px-2.5 py-1.5 text-[11px] text-slate-300 transition hover:border-violet-500/40 hover:text-violet-200"
                  >
                    <Copy className="h-3.5 w-3.5" /> Copy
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
      </div>

      {/* ── Fleet table ─────────────────────────────────────── */}
      <div className="glass rounded-2xl p-6">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-violet-300" />
            <h3 className="text-sm font-semibold text-white">All resellers</h3>
            <span className="text-[11px] text-slate-500">({visibleResellers.length})</span>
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
          <div className="flex items-center gap-2 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading resellers...
          </div>
        ) : visibleResellers.length === 0 ? (
          <div className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center text-xs text-slate-500">
            No resellers yet. Create a username above — pick the application it sells for.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-white/8 bg-black/25">
            <table className="w-full min-w-[820px] text-left text-xs">
              <thead>
                <tr className="border-b border-white/8 text-[10px] uppercase tracking-widest text-slate-400">
                  <th className="w-8 px-3 py-3" />
                  <th className="px-4 py-3">Username</th>
                  <th className="px-4 py-3">Application</th>
                  <th className="px-4 py-3">Keys minted</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Last login</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleResellers.map((row) => (
                  <Fragment key={row.id}>
                    <tr className="border-b border-white/5">
                      <td className="px-3 py-3 text-slate-500">
                        <button
                          type="button"
                          onClick={() => void toggleKeys(row)}
                          className="rounded p-1 transition hover:bg-white/5 hover:text-violet-300"
                          title="Show keys this reseller minted"
                          aria-expanded={expandedId === row.id}
                        >
                          {expandedId === row.id ? (
                            <ChevronDown className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" />
                          )}
                        </button>
                      </td>
                      <td className="px-4 py-3 font-mono text-violet-200">{row.username}</td>
                      <td className="px-4 py-3">
                        <span className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[11px] text-slate-300">
                          {row.application_name ?? "—"}
                        </span>
                        <div className="mt-0.5 font-mono text-[10px] text-slate-600">
                          {row.application_app_id}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <span className="font-semibold text-white">{row.key_count}</span>
                      </td>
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
                    {expandedId === row.id && (
                      <tr className="border-b border-white/5">
                        <td />
                        <td colSpan={6} className="px-4 py-3">
                          {keysLoading ? (
                            <div className="flex items-center gap-2 text-xs text-slate-400">
                              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading keys...
                            </div>
                          ) : expandedKeys.length === 0 ? (
                            <div className="text-xs text-slate-500">
                              This reseller has not minted any keys yet.
                            </div>
                          ) : (
                            <div className="space-y-1.5">
                              {expandedKeys.map((key) => (
                                <div
                                  key={key.id}
                                  className="flex flex-wrap items-center gap-3 rounded-lg border border-white/5 bg-black/30 px-3 py-2"
                                >
                                  <KeyChips value={key.key_string} compact />
                                  {key.label && (
                                    <span className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[10px] text-slate-400">
                                      {key.label}
                                    </span>
                                  )}
                                  <span
                                    className={cn(
                                      "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase",
                                      key.status === "active"
                                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                                        : "border-red-500/30 bg-red-500/10 text-red-300",
                                    )}
                                  >
                                    {key.status}
                                  </span>
                                  <span className="text-[11px] text-slate-500">
                                    {key.device_limit === 0 ? "∞ devices" : `${key.device_limit} device`}
                                    {key.expires_at
                                      ? ` · till ${formatDate(key.expires_at)}`
                                      : " · lifetime"}
                                  </span>
                                  <span className="text-[11px] text-slate-600">
                                    minted {formatDate(key.created_at)}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() => void copy(key.key_string, "Key copied")}
                                    className="ml-auto inline-flex items-center gap-1 rounded-lg border border-white/10 bg-white/[0.03] px-2 py-1 text-[11px] text-slate-300 transition hover:border-violet-500/40 hover:text-violet-200"
                                  >
                                    <Copy className="h-3 w-3" /> Copy
                                  </button>
                                </div>
                              ))}
                            </div>
                          )}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
