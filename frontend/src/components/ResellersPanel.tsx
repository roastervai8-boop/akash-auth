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
  const [maxKeysInput, setMaxKeysInput] = useState("");
  const [creating, setCreating] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  /** The one-time login key from create/reset — shown until dismissed. */
  const [freshKey, setFreshKey] = useState<{
    username: string;
    loginKey: string;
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
    setFreshKey(null);
    void load();
  }, [load]);

  const handleCreate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const name = username.trim().toLowerCase();
    const parsedMax = maxKeysInput.trim() ? Number.parseInt(maxKeysInput.trim(), 10) : null;
    setCreating(true);
    try {
      const created = await createReseller({
        application_id: applicationId,
        ...(name ? { username: name } : {}),
        ...(parsedMax && parsedMax > 0 ? { max_keys: parsedMax } : {}),
      });
      if (created.login_key) {
        setFreshKey({ username: created.username, loginKey: created.login_key });
      }
      setUsername("");
      setMaxKeysInput("");
      success(`Reseller key created (${created.username})`);
      await load();
    } catch (err) {
      toastError((err as ApiError).message || "Could not create reseller key");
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

  const handleResetKey = (row: ResellerRecord) =>
    run(
      row.id,
      async () => {
        const updated = await updateReseller(row.id, { reset_key: true });
        if (updated.login_key) {
          setFreshKey({ username: updated.username, loginKey: updated.login_key });
        }
        success(`Login key reset for ${row.username}`);
      },
      "Could not reset login key",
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
      <div className="rounded-xl border border-brand-2/20 bg-brand-2/5 p-4 text-xs text-ink-2">
        <div className="flex items-start gap-2.5">
          <KeyRound className="mt-0.5 h-4 w-4 shrink-0 text-brand-fg" />
          <div>
            <strong className="text-ink-strong">Resellers sell keys for this application only.</strong>{" "}
            Create a username, send the reseller the panel link below, and they sign in with
            their own password. They can mint and read keys for{" "}
            <strong className="text-brand-fg">{applicationId}</strong> — nothing else, and they
            never see the admin dashboard.
          </div>
        </div>
      </div>

      {freshKey && (
        <div className="rounded-xl border border-amber-2/30 bg-amber-2/10 p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="space-y-2">
              <p className="text-xs font-semibold text-amber-fg">
                Login Key for {freshKey.username} — shown once, copy it now (locks to 1st PC on login).
              </p>
              <div className="flex flex-wrap items-center gap-2">
                <code className="rounded-lg border border-amber-2/30 bg-well-3 px-2.5 py-1.5 font-mono text-sm text-amber-fg-strong">
                  {freshKey.loginKey}
                </code>
                <button
                  type="button"
                  onClick={() =>
                    void copy(freshKey.loginKey, "Login key copied")
                  }
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-wash px-2.5 py-1.5 text-[11px] text-ink-2 transition hover:border-brand-2/40 hover:text-brand-fg"
                >
                  <Copy className="h-3.5 w-3.5" /> Copy
                </button>
              </div>
            </div>
            <button
              type="button"
              onClick={() => setFreshKey(null)}
              className="text-ink-3 hover:text-ink-strong"
              aria-label="Dismiss"
            >
              ✕
            </button>
          </div>
        </div>
      )}

      <form onSubmit={handleCreate} className="flex flex-col gap-3 sm:flex-row">
        <div className="relative flex-1">
          <UserPlus className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-4" />
          <input
            className="input-field pl-9 text-xs"
            placeholder="reseller label (optional, auto-generated if blank)"
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            maxLength={50}
            pattern="[a-zA-Z0-9][a-zA-Z0-9._\-]{2,49}"
            title="3-50 chars: letters, numbers, dot, dash, underscore"
          />
        </div>
        <input
          type="number"
          min={0}
          max={100000}
          className="input-field sm:w-36 text-xs"
          placeholder="Key limit (∞)"
          value={maxKeysInput}
          onChange={(event) => setMaxKeysInput(event.target.value)}
          aria-label="Maximum keys"
        />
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
          Create key
        </button>
      </form>

      <div className="flex items-center justify-between">
        <p className="text-xs text-ink-3">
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
        <div className="flex items-center gap-2 text-sm text-ink-3">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading resellers...
        </div>
      ) : resellers.length === 0 ? (
        <div className="rounded-xl border border-dashed border-line-strong px-4 py-8 text-center text-xs text-ink-4">
          No resellers yet. Create a username above to start selling keys for this application.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-line bg-well">
          <table className="w-full min-w-[680px] text-left text-xs">
            <thead>
              <tr className="border-b border-line text-[10px] uppercase tracking-widest text-ink-3">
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
                <tr key={row.id} className="border-b border-line-soft last:border-0">
                  <td className="px-4 py-3 font-mono text-brand-fg">{row.username}</td>
                  <td className="px-4 py-3 text-ink-2">{row.key_count}</td>
                  <td className="px-4 py-3">
                    <span
                      className={cn(
                        "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase",
                        row.is_active
                          ? "border-emerald-2/30 bg-emerald-2/10 text-emerald-fg"
                          : "border-red-2/30 bg-red-2/10 text-red-fg",
                      )}
                    >
                      {row.is_active ? "active" : "disabled"}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-ink-3">
                    {row.last_login_at ? formatDate(row.last_login_at) : "never"}
                  </td>
                  <td className="px-4 py-3 text-ink-3">{formatDate(row.created_at)}</td>
                  <td className="px-4 py-3 text-right">
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => void handleResetKey(row)}
                        disabled={busyId === row.id}
                        className="rounded-lg border border-line bg-wash px-2 py-1 text-[11px] text-ink-2 transition hover:border-brand-2/40 hover:text-brand-fg disabled:opacity-50"
                        title="Reset login key"
                      >
                        Reset Key
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleToggle(row)}
                        disabled={busyId === row.id}
                        className="rounded-lg p-1.5 text-ink-3 transition hover:bg-wash-3 hover:text-ink-strong disabled:opacity-50"
                        title={row.is_active ? "Disable reseller" : "Enable reseller"}
                      >
                        <Power className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDelete(row)}
                        disabled={busyId === row.id}
                        className="rounded-lg p-1.5 text-ink-3 transition hover:bg-red-2/10 hover:text-red-fg disabled:opacity-50"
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
