"use client";

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  Copy,
  KeyRound,
  Loader2,
  Pause,
  Play,
  Plus,
  Power,
  RefreshCw,
  Trash2,
  Unlock,
  UserPlus,
  Users,
  LayoutGrid,
  Check,
} from "lucide-react";
import {
  createReseller,
  deleteKey,
  deleteReseller,
  listApplications,
  listKeysByReseller,
  listResellers,
  setResellerApplications,
  updateKeyStatus,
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
  const [maxKeysInput, setMaxKeysInput] = useState("");
  const [appId, setAppId] = useState("");
  const [creating, setCreating] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [busyKeyId, setBusyKeyId] = useState<string | null>(null);
  const [freshSecret, setFreshSecret] = useState<{
    username: string;
    loginKey: string;
  } | null>(null);
  /** Expanded row: the reseller's own minted keys. */
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [expandedKeys, setExpandedKeys] = useState<KeyRecord[]>([]);
  const [keysLoading, setKeysLoading] = useState(false);
  /** Reseller whose app permissions are being edited. */
  const [appsFor, setAppsFor] = useState<ResellerRecord | null>(null);
  const [selectedApps, setSelectedApps] = useState<string[]>([]);
  const [savingApps, setSavingApps] = useState(false);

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
    if (!appId) return;
    const parsedMax = maxKeysInput.trim() ? Number.parseInt(maxKeysInput.trim(), 10) : null;
    setCreating(true);
    try {
      const created = await createReseller({
        application_id: appId,
        ...(name ? { username: name } : {}),
        ...(parsedMax && parsedMax > 0 ? { max_keys: parsedMax } : {}),
      });
      if (created.login_key) {
        setFreshSecret({ username: created.username, loginKey: created.login_key });
      }
      setUsername("");
      setMaxKeysInput("");
      success(`Reseller key created for ${created.application_name}`);
      await load();
      onChanged?.();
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

  const handleResetKey = (row: ResellerRecord) =>
    run(
      row.id,
      async () => {
        const updated = await updateReseller(row.id, { reset_key: true });
        if (updated.login_key) {
          setFreshSecret({ username: updated.username, loginKey: updated.login_key });
        }
        success(`Login key reset for ${row.username}`);
      },
      "Could not reset login key",
    );

  const handleUnlockDevice = (row: ResellerRecord) =>
    run(
      row.id,
      async () => {
        await updateReseller(row.id, { reset_device: true });
        success(`PC lock cleared for ${row.username}`);
      },
      "Could not clear PC lock",
    );

  const handleKeyToggle = async (resellerRow: ResellerRecord, key: KeyRecord) => {
    setBusyKeyId(key.id);
    const nextStatus = key.status === "active" ? "inactive" : "active";
    try {
      await updateKeyStatus(key.id, nextStatus);
      setExpandedKeys(await listKeysByReseller(resellerRow.id));
      success(nextStatus === "inactive" ? "Key paused" : "Key resumed");
    } catch (err) {
      toastError((err as ApiError).message || "Could not update key status");
    } finally {
      setBusyKeyId(null);
    }
  };

  const handleKeyDelete = async (resellerRow: ResellerRecord, key: KeyRecord) => {
    setBusyKeyId(key.id);
    try {
      await deleteKey(key.id);
      setExpandedKeys(await listKeysByReseller(resellerRow.id));
      await load();
      onChanged?.();
      success("Key deleted");
    } catch (err) {
      toastError((err as ApiError).message || "Could not delete key");
    } finally {
      setBusyKeyId(null);
    }
  };

  const openApps = (row: ResellerRecord) => {
    setAppsFor(row);
    setSelectedApps(row.applications?.map((app) => app.app_id) ?? []);
  };

  const handleSaveApps = async () => {
    if (!appsFor) return;
    if (selectedApps.length === 0) {
      toastError("Keep at least one application");
      return;
    }
    setSavingApps(true);
    try {
      const grants = await setResellerApplications(appsFor.id, selectedApps);
      success(
        `Permissions updated for ${appsFor.username} (${grants.length} app${grants.length === 1 ? "" : "s"})`,
      );
      setAppsFor(null);
      await load();
      onChanged?.();
    } catch (err) {
      toastError((err as ApiError).message || "Could not update permissions");
    } finally {
      setSavingApps(false);
    }
  };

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
              <h2 className="text-lg font-bold text-ink-strong">Resellers</h2>
              <p className="text-xs text-ink-3">
                1-PC locked login keys for resellers — track, pause, or delete their minted keys.
              </p>
            </div>
          </div>
          <div className="grid grid-cols-3 gap-2 rounded-xl border border-line-soft bg-well px-4 py-2.5 text-center">
            <div className="px-2">
              <div className="text-sm font-semibold text-ink-strong">{resellers.length}</div>
              <div className="text-[10px] text-ink-4">Resellers</div>
            </div>
            <div className="px-2">
              <div className="text-sm font-semibold text-emerald-fg">{activeCount}</div>
              <div className="text-[10px] text-ink-4">Active</div>
            </div>
            <div className="px-2">
              <div className="text-sm font-semibold text-brand-fg">{totalKeysMinted}</div>
              <div className="text-[10px] text-ink-4">Keys minted</div>
            </div>
          </div>
        </div>

        {/* ── Create ────────────────────────────────────────── */}
        <form onSubmit={handleCreate} className="mt-5 flex flex-col gap-3 md:flex-row">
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
            className="input-field md:w-36 text-xs"
            placeholder="Key limit (∞)"
            value={maxKeysInput}
            onChange={(event) => setMaxKeysInput(event.target.value)}
            aria-label="Maximum keys this reseller can mint"
          />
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
            Create reseller key
          </button>
        </form>

        {freshSecret && (
          <div className="mt-4 rounded-xl border border-amber-2/30 bg-amber-2/10 p-4">
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-2">
                <p className="text-xs font-semibold text-amber-fg">
                  Login Key for {freshSecret.username} — shown once, copy it now (locks to 1st PC on login).
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <code className="rounded-lg border border-amber-2/30 bg-well-3 px-2.5 py-1.5 font-mono text-sm text-amber-fg-strong">
                    {freshSecret.loginKey}
                  </code>
                  <button
                    type="button"
                    onClick={() => void copy(freshSecret.loginKey, "Login key copied")}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-wash px-2.5 py-1.5 text-[11px] text-ink-2 transition hover:border-brand-2/40 hover:text-brand-fg"
                  >
                    <Copy className="h-3.5 w-3.5" /> Copy key
                  </button>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setFreshSecret(null)}
                className="text-ink-3 hover:text-ink-strong"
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
            <KeyRound className="h-4 w-4 text-brand-fg" />
            <h3 className="text-sm font-semibold text-ink-strong">All resellers</h3>
            <span className="text-[11px] text-ink-4">({visibleResellers.length})</span>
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
          <div className="flex items-center gap-2 text-sm text-ink-3">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading resellers...
          </div>
        ) : visibleResellers.length === 0 ? (
          <div className="rounded-xl border border-dashed border-line-strong px-4 py-8 text-center text-xs text-ink-4">
            No resellers yet. Create a username above — pick the application it sells for.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-line bg-well">
            <table className="w-full min-w-[820px] text-left text-xs">
              <thead>
                <tr className="border-b border-line text-[10px] uppercase tracking-widest text-ink-3">
                  <th className="w-8 px-3 py-3" />
                  <th className="px-4 py-3">Reseller / Key</th>
                  <th className="px-4 py-3">Application</th>
                  <th className="px-4 py-3">Keys / Limit</th>
                  <th className="px-4 py-3">PC Lock</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Last login</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleResellers.map((row) => (
                  <Fragment key={row.id}>
                    <tr className="border-b border-line-soft">
                      <td className="px-3 py-3 text-ink-4">
                        <button
                          type="button"
                          onClick={() => void toggleKeys(row)}
                          className="rounded p-1 transition hover:bg-wash-3 hover:text-brand-fg"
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
                      <td className="px-4 py-3">
                        <div className="font-mono text-brand-fg">{row.username}</div>
                        {row.key_preview && (
                          <div className="mt-0.5 font-mono text-[10px] text-ink-4">
                            {row.key_preview}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <span className="rounded-full border border-line-strong bg-wash px-2 py-0.5 text-[11px] text-ink-2">
                          {row.application_name ?? "—"}
                        </span>
                        <div className="mt-0.5 font-mono text-[10px] text-ink-5">
                          {row.application_app_id}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <span className="font-semibold text-ink-strong">{row.key_count}</span>
                        <span className="text-ink-4">
                          {" "}
                          / {row.max_keys !== null ? row.max_keys : "∞"}
                        </span>
                      </td>
                      <td className="px-4 py-3">
                        {row.device_locked ? (
                          <span className="rounded-full border border-cyan-2/30 bg-cyan-2/10 px-2 py-0.5 font-mono text-[10px] text-cyan-fg">
                            Locked{row.bound_ip ? ` · ${row.bound_ip}` : ""}
                          </span>
                        ) : (
                          <span className="text-[11px] text-ink-4">Unbound</span>
                        )}
                      </td>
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
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            onClick={() => openApps(row)}
                            className="inline-flex items-center gap-1 rounded-lg border border-brand-2/30 bg-brand-2/10 px-2 py-1 text-[11px] text-brand-fg transition hover:bg-brand-2/20"
                            title="Grant or revoke applications"
                          >
                            <LayoutGrid className="h-3 w-3" /> Apps
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleResetKey(row)}
                            disabled={busyId === row.id}
                            className="rounded-lg border border-line bg-wash px-2 py-1 text-[11px] text-ink-2 transition hover:border-brand-2/40 hover:text-brand-fg disabled:opacity-50"
                            title="Generate a new login key"
                          >
                            Reset Key
                          </button>
                          {row.device_locked && (
                            <button
                              type="button"
                              onClick={() => void handleUnlockDevice(row)}
                              disabled={busyId === row.id}
                              className="rounded-lg border border-cyan-2/30 bg-cyan-2/10 p-1.5 text-cyan-fg transition hover:bg-cyan-2/20 disabled:opacity-50"
                              title="Unlock PC / IP binding"
                            >
                              <Unlock className="h-3.5 w-3.5" />
                            </button>
                          )}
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
                    {expandedId === row.id && (
                      <tr className="border-b border-line-soft">
                        <td />
                        <td colSpan={7} className="px-4 py-3">
                          {keysLoading ? (
                            <div className="flex items-center gap-2 text-xs text-ink-3">
                              <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading keys...
                            </div>
                          ) : expandedKeys.length === 0 ? (
                            <div className="text-xs text-ink-4">
                              This reseller has not minted any keys yet.
                            </div>
                          ) : (
                            <div className="space-y-1.5">
                              {expandedKeys.map((key) => (
                                <div
                                  key={key.id}
                                  className="flex flex-wrap items-center gap-3 rounded-lg border border-line-soft bg-well-2 px-3 py-2"
                                >
                                  <KeyChips value={key.key_string} compact />
                                  {key.label && (
                                    <span className="rounded-full border border-line-strong bg-wash px-2 py-0.5 text-[10px] text-ink-3">
                                      {key.label}
                                    </span>
                                  )}
                                  <span
                                    className={cn(
                                      "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase",
                                      key.status === "active"
                                        ? "border-emerald-2/30 bg-emerald-2/10 text-emerald-fg"
                                        : "border-red-2/30 bg-red-2/10 text-red-fg",
                                    )}
                                  >
                                    {key.status}
                                  </span>
                                  <span className="text-[11px] text-ink-4">
                                    {key.device_limit === 0 ? "∞ devices" : `${key.device_limit} device`}
                                    {key.expires_at
                                      ? ` · till ${formatDate(key.expires_at)}`
                                      : " · lifetime"}
                                  </span>
                                  <span className="text-[11px] text-ink-5">
                                    minted {formatDate(key.created_at)}
                                  </span>
                                  <div className="ml-auto inline-flex items-center gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => void copy(key.key_string, "Key copied")}
                                      className="inline-flex items-center gap-1 rounded-lg border border-line bg-wash px-2 py-1 text-[11px] text-ink-2 transition hover:border-brand-2/40 hover:text-brand-fg"
                                    >
                                      <Copy className="h-3 w-3" /> Copy
                                    </button>
                                    <button
                                      type="button"
                                      disabled={busyKeyId === key.id}
                                      onClick={() => void handleKeyToggle(row, key)}
                                      className="inline-flex items-center gap-1 rounded-lg border border-line bg-wash px-2 py-1 text-[11px] text-amber-fg transition hover:border-amber-2/40 hover:bg-amber-2/10 disabled:opacity-50"
                                      title={key.status === "active" ? "Pause key" : "Resume key"}
                                    >
                                      {key.status === "active" ? (
                                        <><Pause className="h-3 w-3" /> Pause</>
                                      ) : (
                                        <><Play className="h-3 w-3" /> Resume</>
                                      )}
                                    </button>
                                    <button
                                      type="button"
                                      disabled={busyKeyId === key.id}
                                      onClick={() => void handleKeyDelete(row, key)}
                                      className="inline-flex items-center gap-1 rounded-lg border border-line bg-wash px-2 py-1 text-[11px] text-red-fg transition hover:border-red-2/40 hover:bg-red-2/10 disabled:opacity-50"
                                      title="Delete key"
                                    >
                                      <Trash2 className="h-3 w-3" /> Delete
                                    </button>
                                  </div>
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

      {/* ── Application permissions ─────────────────────────── */}
      {appsFor && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--c-overlay-strong)] p-4">
          <div className="glass w-full max-w-lg rounded-2xl p-6">
            <div className="mb-1 flex items-center gap-2">
              <LayoutGrid className="h-4 w-4 text-brand-fg" />
              <h3 className="text-sm font-semibold text-ink-strong">Application access</h3>
            </div>
            <p className="mb-4 text-xs text-ink-3">
              Choose which applications <span className="font-mono text-brand-fg">{appsFor.username}</span> may
              open and mint keys for. Works for apps created later too — come back and tick them here.
            </p>
            <div className="max-h-72 space-y-1.5 overflow-y-auto rounded-xl border border-line bg-well p-2">
              {applications.map((app) => {
                const primary = appsFor.application_app_id === app.app_id;
                const checked = selectedApps.includes(app.app_id);
                return (
                  <label
                    key={app.id}
                    className={cn(
                      "flex cursor-pointer items-center gap-3 rounded-lg px-3 py-2 text-xs transition",
                      checked ? "bg-brand-2/10 text-ink-strong" : "text-ink-2 hover:bg-wash-3",
                    )}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={primary}
                      onChange={(event) =>
                        setSelectedApps((current) =>
                          event.target.checked
                            ? [...current, app.app_id]
                            : current.filter((id) => id !== app.app_id),
                        )
                      }
                      className="h-3.5 w-3.5 accent-[var(--c-brand)]"
                    />
                    <span className="flex-1">{app.name}</span>
                    <span className="font-mono text-[10px] text-ink-4">{app.app_id}</span>
                    {primary && (
                      <span className="rounded-full border border-brand-2/30 bg-brand-2/10 px-2 py-0.5 text-[9px] font-semibold uppercase text-brand-fg">
                        primary
                      </span>
                    )}
                  </label>
                );
              })}
            </div>
            <div className="mt-5 flex items-center justify-end gap-2">
              <button
                type="button"
                onClick={() => setAppsFor(null)}
                className="btn-secondary rounded-xl px-3 py-2 text-xs"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={() => void handleSaveApps()}
                disabled={savingApps}
                className="btn-primary inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-medium"
              >
                {savingApps ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Check className="h-3.5 w-3.5" />}
                Save permissions
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
