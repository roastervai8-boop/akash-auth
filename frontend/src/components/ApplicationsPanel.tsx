"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  Copy,
  Database,
  KeyRound,
  LayoutGrid,
  Loader2,
  Lock,
  Plus,
  RefreshCw,
  Save,
  Search,
  Settings2,
  Shield,
  ShieldAlert,
  Trash2,
  UserX,
  Users,
} from "lucide-react";
import {
  createApplication,
  deleteApplication,
  deleteAppVariable,
  listApplications,
  listAppSessions,
  listAppVariables,
  listKeys,
  revokeSession,
  updateApplication,
  upsertAppVariable,
  type ApiError,
  type Application,
  type AppVariable,
  type KeyRecord,
  type SessionRecord,
} from "@/lib/api";
import { cn, copyToClipboard, formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";
import { CredentialsPanel } from "@/components/CredentialsPanel";
import { KeyChipInput, KeyChips } from "@/components/KeyChips";
import { KeysTable } from "@/components/KeysTable";
import { ResellersPanel } from "@/components/ResellersPanel";

type AppSubTab = "settings" | "credentials" | "keys" | "variables" | "sessions" | "resellers";

export function ApplicationsPanel({
  onStatsChanged,
  focusApplicationId,
}: {
  onStatsChanged?: () => void;
  /** Public app id selected in the sidebar's ACTIVE APPLICATION switcher. */
  focusApplicationId?: string | null;
}) {
  const { success, error: toastError } = useToast();
  const [applications, setApplications] = useState<Application[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);

  // Create form
  const [name, setName] = useState("");
  const [version, setVersion] = useState("1.0.0");
  const [heartbeatSec, setHeartbeatSec] = useState(30);
  const [enforceVersion, setEnforceVersion] = useState(true);
  // Initial license keys minted together with the application
  const [initialKey, setInitialKey] = useState("");
  const [initialKeyCount, setInitialKeyCount] = useState(0);
  const [createdKeys, setCreatedKeys] = useState<KeyRecord[] | null>(null);

  // App list filter
  const [appSearch, setAppSearch] = useState("");
  const [appStatusFilter, setAppStatusFilter] = useState<"all" | "active" | "disabled">("all");

  // Selected app state
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [subTab, setSubTab] = useState<AppSubTab>("settings");

  // Edit settings state for selected app
  const [editName, setEditName] = useState("");
  const [editVersion, setEditVersion] = useState("1.0.0");
  const [editEnforceVersion, setEditEnforceVersion] = useState(true);
  const [editIsActive, setEditIsActive] = useState(true);
  const [editUpdateUrl, setEditUpdateUrl] = useState("");
  const [editHeartbeat, setEditHeartbeat] = useState(30);
  const [savingSettings, setSavingSettings] = useState(false);

  // Selected app keys, variables, sessions
  const [selectedKeys, setSelectedKeys] = useState<KeyRecord[]>([]);
  const [keysLoading, setKeysLoading] = useState(false);
  const [keySearch, setKeySearch] = useState("");

  const [variables, setVariables] = useState<AppVariable[]>([]);
  const [varsLoading, setVarsLoading] = useState(false);
  const [varKey, setVarKey] = useState("");
  const [varValue, setVarValue] = useState("");
  const [varSecret, setVarSecret] = useState(false);
  const [savingVar, setSavingVar] = useState(false);

  const [sessions, setSessions] = useState<SessionRecord[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listApplications();
      setApplications(data);
      setSelectedId((current) => {
        if (current && data.some((app) => app.app_id === current)) return current;
        return data[0]?.app_id ?? null;
      });
    } catch (err) {
      toastError((err as ApiError).message || "Could not load applications");
    } finally {
      setLoading(false);
    }
  }, [toastError]);

  const loadSelectedDetails = useCallback(
    async (appId: string | null) => {
      if (!appId) {
        setSelectedKeys([]);
        setVariables([]);
        setSessions([]);
        return;
      }
      setKeysLoading(true);
      setVarsLoading(true);
      setSessionsLoading(true);
      try {
        const [k, v, s] = await Promise.all([
          listKeys(appId),
          listAppVariables(appId),
          listAppSessions(appId),
        ]);
        setSelectedKeys(k);
        setVariables(v);
        setSessions(s);
      } catch (err) {
        toastError((err as ApiError).message || "Could not load application details");
      } finally {
        setKeysLoading(false);
        setVarsLoading(false);
        setSessionsLoading(false);
      }
    },
    [toastError],
  );

  useEffect(() => {
    void load();
  }, [load]);

  // Opening the panel lands on the application selected in the rail.
  useEffect(() => {
    if (!focusApplicationId) return;
    setSelectedId(focusApplicationId);
  }, [focusApplicationId]);

  const selected = useMemo(
    () => applications.find((app) => app.app_id === selectedId) ?? null,
    [applications, selectedId],
  );

  useEffect(() => {
    if (selected) {
      setEditName(selected.name);
      setEditVersion(selected.version);
      setEditEnforceVersion(selected.enforce_version);
      setEditIsActive(selected.is_active);
      setEditUpdateUrl(selected.update_url ?? "");
      setEditHeartbeat(selected.heartbeat_interval_sec);
    }
  }, [selected]);

  useEffect(() => {
    void loadSelectedDetails(selectedId);
  }, [selectedId, loadSelectedDetails]);

  const initialKeyTotal = (initialKey.length === 8 ? 1 : 0) + initialKeyCount;

  const handleCreate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!name.trim()) return;
    setCreating(true);
    try {
      const created = await createApplication({
        name: name.trim(),
        version: version.trim() || "1.0.0",
        enforce_version: enforceVersion,
        heartbeat_interval_sec: Number(heartbeatSec) || 30,
        initial_key: initialKey.length === 8 ? initialKey : null,
        initial_key_count: initialKeyCount,
      });
      const minted = await listKeys(created.app_id).catch(() => [] as KeyRecord[]);
      success(
        minted.length > 0
          ? `Application "${created.name}" created with ${minted.length} license key${minted.length === 1 ? "" : "s"}`
          : `Application "${created.name}" created (v${created.version})`,
      );
      setName("");
      setVersion("1.0.0");
      setInitialKey("");
      setInitialKeyCount(0);
      setCreatedKeys(minted.length > 0 ? minted : null);
      await load();
      setSelectedId(created.app_id);
      onStatsChanged?.();
    } catch (err) {
      toastError((err as ApiError).message || "Could not create application");
    } finally {
      setCreating(false);
    }
  };

  const handleSaveSettings = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selected) return;
    setSavingSettings(true);
    try {
      const updated = await updateApplication(selected.app_id, {
        name: editName.trim(),
        version: editVersion.trim(),
        enforce_version: editEnforceVersion,
        is_active: editIsActive,
        update_url: editUpdateUrl.trim() || "",
        heartbeat_interval_sec: Number(editHeartbeat) || 30,
      });
      success(
        updated.version !== selected.version
          ? `Version updated to v${updated.version} — old builds are now blocked`
          : "Application settings saved",
      );
      await load();
      onStatsChanged?.();
    } catch (err) {
      toastError((err as ApiError).message || "Could not update application");
    } finally {
      setSavingSettings(false);
    }
  };

  const handleDelete = async (app: Application) => {
    if (!window.confirm(`Delete application "${app.name}" and all of its keys and sessions?`)) return;
    try {
      await deleteApplication(app.app_id);
      success("Application deleted");
      if (selectedId === app.app_id) setSelectedId(null);
      await load();
      onStatsChanged?.();
    } catch (err) {
      toastError((err as ApiError).message || "Could not delete application");
    }
  };

  const handleSaveVariable = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!selected || !varKey.trim()) return;
    setSavingVar(true);
    try {
      await upsertAppVariable(selected.app_id, varKey.trim(), varValue, varSecret);
      success(`Variable "${varKey.trim()}" saved`);
      setVarKey("");
      setVarValue("");
      setVarSecret(false);
      await loadSelectedDetails(selected.app_id);
    } catch (err) {
      toastError((err as ApiError).message || "Could not save variable");
    } finally {
      setSavingVar(false);
    }
  };

  const handleDeleteVariable = async (key: string) => {
    if (!selected) return;
    try {
      await deleteAppVariable(selected.app_id, key);
      success(`Variable "${key}" deleted`);
      await loadSelectedDetails(selected.app_id);
    } catch (err) {
      toastError((err as ApiError).message || "Could not delete variable");
    }
  };

  const handleRevokeSession = async (sessionId: string) => {
    if (!selected) return;
    try {
      await revokeSession(sessionId);
      success("Session revoked — client will lock on next scan");
      await Promise.all([load(), loadSelectedDetails(selected.app_id)]);
      onStatsChanged?.();
    } catch (err) {
      toastError((err as ApiError).message || "Could not revoke session");
    }
  };

  const filteredApps = useMemo(() => {
    const query = appSearch.trim().toLowerCase();
    return applications.filter((app) => {
      if (appStatusFilter === "active" && !app.is_active) return false;
      if (appStatusFilter === "disabled" && app.is_active) return false;
      if (!query) return true;
      return (
        app.name.toLowerCase().includes(query) ||
        app.app_id.toLowerCase().includes(query) ||
        app.version.toLowerCase().includes(query)
      );
    });
  }, [applications, appSearch, appStatusFilter]);

  const filteredKeys = useMemo(() => {
    const query = keySearch.trim().toLowerCase();
    if (!query) return selectedKeys;
    return selectedKeys.filter(
      (k) =>
        k.key_string.toLowerCase().includes(query) ||
        (k.label ?? "").toLowerCase().includes(query),
    );
  }, [selectedKeys, keySearch]);

  return (
    <section className="space-y-6">
      <div className="glass rounded-2xl p-6">
        <div className="mb-5 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-500/15 text-violet-300 ring-1 ring-violet-500/25">
            <Plus className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">Create Application</h2>
            <p className="text-xs text-slate-400">
              Each application gets an isolated <code className="text-violet-300">APP_ID</code>, Ed25519 signing keys, and version lock.
            </p>
          </div>
        </div>
        <form onSubmit={handleCreate} className="grid gap-3 md:grid-cols-2 xl:grid-cols-6">
          <div className="xl:col-span-2">
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Application Name</label>
            <input
              className="input-field"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="e.g. Akash Pro Tool"
              maxLength={100}
              required
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Initial Version</label>
            <input
              className="input-field font-mono"
              value={version}
              onChange={(event) => setVersion(event.target.value)}
              placeholder="1.0.0"
              maxLength={64}
              required
            />
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Scan Interval (sec)</label>
            <input
              type="number"
              min={5}
              max={3600}
              className="input-field"
              value={heartbeatSec}
              onChange={(event) => setHeartbeatSec(Number(event.target.value))}
            />
          </div>
          <div className="flex items-end">
            <label className="flex h-[42px] w-full cursor-pointer items-center justify-between rounded-xl border border-white/10 bg-black/40 px-3.5 text-xs text-slate-300">
              <span>Enforce Version</span>
              <input
                type="checkbox"
                checked={enforceVersion}
                onChange={(e) => setEnforceVersion(e.target.checked)}
                className="h-4 w-4 accent-violet-500"
              />
            </label>
          </div>
          <div className="flex items-end">
            <button
              type="submit"
              disabled={creating}
              className="btn-primary inline-flex h-[42px] w-full items-center justify-center gap-2 rounded-xl px-5 text-sm font-medium"
            >
              {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
              {creating ? "Creating..." : "Create App"}
            </button>
          </div>
        </form>

        <div className="mt-4 grid gap-4 rounded-xl border border-white/8 bg-black/25 p-4 lg:grid-cols-[auto_auto_1fr] lg:items-center lg:gap-6">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              Custom First Key (optional)
            </label>
            <KeyChipInput value={initialKey} onChange={setInitialKey} />
            <p className="mt-1.5 text-[11px] text-slate-500">
              Type 8 hex characters, or leave it empty to let the server mint one.
            </p>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              Extra Keys to Mint
            </label>
            <input
              type="number"
              min={0}
              max={25}
              className="input-field font-mono"
              value={initialKeyCount}
              onChange={(event) =>
                setInitialKeyCount(Math.max(0, Math.min(25, Number(event.target.value) || 0)))
              }
            />
            <p className="mt-1.5 text-[11px] text-slate-500">0 - 25 generated keys.</p>
          </div>

          <div className="lg:text-right">
            <div className="text-xs text-slate-400">Key count on create</div>
            <div className="mt-0.5 text-2xl font-semibold text-white">{initialKeyTotal}</div>
            <div className="text-[11px] text-slate-500">
              {initialKey.length === 8 ? "custom + generated" : "generated"}
            </div>
          </div>
        </div>
      </div>

      {createdKeys && createdKeys.length > 0 && (
        <div className="glass animate-fade-in rounded-2xl border-emerald-500/35 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-emerald-200">
              {createdKeys.length} license key{createdKeys.length === 1 ? "" : "s"} created
            </h3>
            <button
              type="button"
              onClick={() => setCreatedKeys(null)}
              className="text-[11px] text-slate-500 transition hover:text-slate-300"
            >
              dismiss
            </button>
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {createdKeys.map((key) => (
              <div
                key={key.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-white/8 bg-black/30 px-3 py-2"
              >
                <KeyChips value={key.key_string} compact />
                <button
                  type="button"
                  onClick={() =>
                    void copyToClipboard(key.key_string).then((ok) =>
                      ok ? success("Key copied") : toastError("Copy failed"),
                    )
                  }
                  className="rounded p-1 text-slate-500 transition hover:text-violet-300"
                  title="Copy key"
                >
                  <Copy className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      <div>
        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-200">
            <LayoutGrid className="h-4 w-4 text-violet-400" />
            All Applications
            <span className="rounded-full bg-white/8 px-2 py-0.5 text-[11px] text-slate-300">
              {filteredApps.length}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-[200px] flex-1 sm:flex-initial">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
              <input
                className="input-field pl-9 text-xs"
                placeholder="Search app, ID, or version..."
                value={appSearch}
                onChange={(e) => setAppSearch(e.target.value)}
              />
            </div>
            <div className="flex rounded-xl border border-white/10 bg-black/30 p-0.5 text-xs">
              {(["all", "active", "disabled"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setAppStatusFilter(mode)}
                  className={cn(
                    "rounded-lg px-2.5 py-1 capitalize transition",
                    appStatusFilter === mode
                      ? "bg-violet-500/20 text-white"
                      : "text-slate-400 hover:text-slate-200",
                  )}
                >
                  {mode}
                </button>
              ))}
            </div>
          </div>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 rounded-2xl border border-white/8 p-6 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading applications...
          </div>
        ) : filteredApps.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-white/10 px-4 py-10 text-center text-sm text-slate-500">
            {applications.length === 0
              ? "No applications yet. Create your first one above."
              : "No applications match your filter."}
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {filteredApps.map((app) => {
              const isSelected = selectedId === app.app_id;
              return (
                <div
                  key={app.id}
                  role="button"
                  tabIndex={0}
                  onClick={() => setSelectedId(app.app_id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") setSelectedId(app.app_id);
                  }}
                  className={cn(
                    "glass group cursor-pointer rounded-2xl p-5 text-left transition",
                    isSelected
                      ? "border-violet-500/60 ring-1 ring-violet-500/30"
                      : "hover:border-white/20",
                  )}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          className={cn(
                            "h-2 w-2 shrink-0 rounded-full",
                            app.is_active
                              ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.7)]"
                              : "bg-red-400",
                          )}
                        />
                        <div className="truncate text-sm font-semibold text-white">{app.name}</div>
                      </div>
                      <div className="mt-1.5 flex items-center gap-1.5">
                        <span className="truncate font-mono text-[11px] text-slate-400">{app.app_id}</span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            void copyToClipboard(app.app_id).then((ok) =>
                              ok ? success("APP_ID copied") : toastError("Copy failed"),
                            );
                          }}
                          className="rounded p-0.5 text-slate-500 hover:text-violet-300"
                          title="Copy APP_ID"
                        >
                          <Copy className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      <span className="rounded-full border border-violet-500/30 bg-violet-500/12 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-violet-200">
                        v{app.version}
                      </span>
                      <span
                        className={cn(
                          "text-[10px] font-medium",
                          app.enforce_version ? "text-emerald-400" : "text-amber-400",
                        )}
                      >
                        {app.enforce_version ? "Version Lock ON" : "Lock OFF"}
                      </span>
                    </div>
                  </div>

                  <div className="mt-4 grid grid-cols-2 gap-2 rounded-xl border border-white/5 bg-black/25 px-3 py-2 text-center sm:grid-cols-4">
                    <div>
                      <div className="text-xs font-semibold text-white">{app.key_count}</div>
                      <div className="text-[10px] text-slate-500">Keys</div>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-violet-200">
                        {app.active_key_count}
                      </div>
                      <div className="text-[10px] text-slate-500">Active</div>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-white">{app.device_count}</div>
                      <div className="text-[10px] text-slate-500">Devices</div>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-emerald-300">
                        {app.active_session_count}
                      </div>
                      <div className="text-[10px] text-slate-500">Online</div>
                    </div>
                  </div>

                  <div className="mt-3.5 flex items-center justify-between text-[11px] text-slate-500">
                    <span>Created {formatDate(app.created_at)}</span>
                    <div className="flex items-center gap-2">
                      <span className="text-violet-300 opacity-0 transition group-hover:opacity-100">
                        Manage →
                      </span>
                      <button
                        type="button"
                        onClick={(event) => {
                          event.stopPropagation();
                          void handleDelete(app);
                        }}
                        className="rounded-lg p-1 text-slate-500 transition hover:bg-red-500/10 hover:text-red-300"
                        title="Delete application"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {selected && (
        <div className="space-y-4">
          <div className="glass rounded-2xl p-6">
            <div className="flex flex-col gap-4 border-b border-white/8 pb-4 lg:flex-row lg:items-center lg:justify-between">
              <div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <h3 className="text-lg font-semibold text-white">{selected.name}</h3>
                  <span className="rounded-full border border-violet-500/30 bg-violet-500/15 px-2.5 py-0.5 font-mono text-xs text-violet-200">
                    v{selected.version}
                  </span>
                  <span
                    className={cn(
                      "rounded-full border px-2.5 py-0.5 text-[11px] font-medium",
                      selected.is_active
                        ? "border-emerald-500/30 bg-emerald-500/12 text-emerald-300"
                        : "border-red-500/30 bg-red-500/12 text-red-300",
                    )}
                  >
                    {selected.is_active ? "Active" : "Paused / Kill-Switched"}
                  </span>
                </div>
                <p className="mt-1 font-mono text-xs text-slate-400">{selected.app_id}</p>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {(
                  [
                    { id: "settings", label: "Version & Control", icon: Settings2 },
                    { id: "credentials", label: "Credentials", icon: Shield },
                    { id: "keys", label: `Keys (${selectedKeys.length})`, icon: KeyRound },
                    { id: "variables", label: `Server Variables (${variables.length})`, icon: Database },
                    { id: "sessions", label: `Live Sessions (${sessions.length})`, icon: Activity },
                    { id: "resellers", label: "Resellers", icon: Users },
                  ] as const
                ).map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setSubTab(item.id)}
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-xl border px-3 py-2 text-xs font-medium transition",
                        subTab === item.id
                          ? "border-violet-500/45 bg-violet-500/18 text-white"
                          : "border-white/8 bg-white/[0.02] text-slate-400 hover:text-slate-200",
                      )}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {item.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {subTab === "settings" && (
              <form onSubmit={handleSaveSettings} className="mt-5 space-y-5">
                <div className="rounded-xl border border-violet-500/20 bg-violet-500/5 p-4 text-xs text-slate-300">
                  <div className="flex items-start gap-2.5">
                    <Lock className="mt-0.5 h-4 w-4 shrink-0 text-violet-300" />
                    <div>
                      <strong className="text-white">VPS-Style Version Kill Switch:</strong> When you
                      change the version below (for example <code className="text-violet-300">1.0.0</code> →{" "}
                      <code className="text-violet-300">1.0.1</code>) with{" "}
                      <strong>Enforce Version</strong> enabled, every older <code>.exe</code> fails
                      login AND terminates on its next main-page heartbeat scan (every{" "}
                      {editHeartbeat}s).
                    </div>
                  </div>
                </div>

                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-slate-300">
                      Application Name
                    </label>
                    <input
                      className="input-field"
                      value={editName}
                      onChange={(e) => setEditName(e.target.value)}
                      required
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-slate-300">
                      Active Version (Required by .exe)
                    </label>
                    <input
                      className="input-field font-mono"
                      value={editVersion}
                      onChange={(e) => setEditVersion(e.target.value)}
                      placeholder="1.0.0"
                      required
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-slate-300">
                      Main-Page Scan Interval (seconds)
                    </label>
                    <input
                      type="number"
                      min={5}
                      max={3600}
                      className="input-field"
                      value={editHeartbeat}
                      onChange={(e) => setEditHeartbeat(Number(e.target.value))}
                    />
                  </div>
                  <div className="md:col-span-2">
                    <label className="mb-1.5 block text-xs font-medium text-slate-300">
                      Update Download URL (optional — shown when outdated)
                    </label>
                    <input
                      className="input-field"
                      value={editUpdateUrl}
                      onChange={(e) => setEditUpdateUrl(e.target.value)}
                      placeholder="https://your-site.com/downloads/latest.exe"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3">
                    <label className="flex cursor-pointer items-center justify-between rounded-xl border border-white/10 bg-black/30 px-3.5 py-2.5 text-xs text-slate-200">
                      <span>Enforce Version</span>
                      <input
                        type="checkbox"
                        checked={editEnforceVersion}
                        onChange={(e) => setEditEnforceVersion(e.target.checked)}
                        className="h-4 w-4 accent-violet-500"
                      />
                    </label>
                    <label className="flex cursor-pointer items-center justify-between rounded-xl border border-white/10 bg-black/30 px-3.5 py-2.5 text-xs text-slate-200">
                      <span>App Active</span>
                      <input
                        type="checkbox"
                        checked={editIsActive}
                        onChange={(e) => setEditIsActive(e.target.checked)}
                        className="h-4 w-4 accent-emerald-500"
                      />
                    </label>
                  </div>
                </div>

                <div className="flex justify-end">
                  <button
                    type="submit"
                    disabled={savingSettings}
                    className="btn-primary inline-flex items-center gap-2 rounded-xl px-5 py-2.5 text-sm font-medium"
                  >
                    {savingSettings ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Save className="h-4 w-4" />
                    )}
                    {savingSettings ? "Saving..." : "Save Version & Security Settings"}
                  </button>
                </div>
              </form>
            )}

            {subTab === "keys" && (
              <div className="mt-5 space-y-4">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                  <p className="text-xs text-slate-400">
                    Keys scoped to <strong className="text-slate-200">{selected.name}</strong>. Use
                    the reset button to unbind HWID and kick old sessions.
                  </p>
                  <div className="relative w-full sm:w-64">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
                    <input
                      className="input-field pl-9 text-xs"
                      placeholder="Filter app keys..."
                      value={keySearch}
                      onChange={(e) => setKeySearch(e.target.value)}
                    />
                  </div>
                </div>
                {keysLoading ? (
                  <div className="flex items-center gap-2 text-sm text-slate-400">
                    <Loader2 className="h-4 w-4 animate-spin" /> Loading keys...
                  </div>
                ) : (
                  <KeysTable
                    records={filteredKeys}
                    compact
                    onChanged={() => void Promise.all([load(), loadSelectedDetails(selected.app_id)])}
                  />
                )}
              </div>
            )}

            {subTab === "variables" && (
              <div className="mt-5 space-y-5">
                <div className="rounded-xl border border-blue-500/20 bg-blue-500/5 p-4 text-xs text-slate-300">
                  <div className="flex items-start gap-2.5">
                    <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-blue-300" />
                    <div>
                      <strong className="text-white">Anti-Page-Removal Protection:</strong> Store
                      critical config, feature flags, or offsets here. They are sent{" "}
                      <strong>only</strong> after a valid server login and heartbeat. If someone
                      removes the login page and opens the main page directly, the main page has no
                      session token and receives none of these variables.
                    </div>
                  </div>
                </div>

                <form onSubmit={handleSaveVariable} className="grid gap-3 md:grid-cols-4">
                  <input
                    className="input-field font-mono text-xs"
                    placeholder="VARIABLE_KEY (e.g. MAIN_CONFIG)"
                    value={varKey}
                    onChange={(e) => setVarKey(e.target.value)}
                    maxLength={100}
                    required
                  />
                  <input
                    className="input-field md:col-span-2 text-xs"
                    placeholder="Value delivered to verified sessions"
                    value={varValue}
                    onChange={(e) => setVarValue(e.target.value)}
                    maxLength={2000}
                    required
                  />
                  <div className="flex gap-2">
                    <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-white/10 bg-black/30 px-3 text-xs text-slate-300">
                      <input
                        type="checkbox"
                        checked={varSecret}
                        onChange={(e) => setVarSecret(e.target.checked)}
                        className="h-3.5 w-3.5 accent-violet-500"
                      />
                      Secret
                    </label>
                    <button
                      type="submit"
                      disabled={savingVar}
                      className="btn-primary inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl px-4 py-2 text-xs font-medium"
                    >
                      {savingVar ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
                      Save
                    </button>
                  </div>
                </form>

                {varsLoading ? (
                  <div className="flex items-center gap-2 text-sm text-slate-400">
                    <Loader2 className="h-4 w-4 animate-spin" /> Loading variables...
                  </div>
                ) : variables.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center text-xs text-slate-500">
                    No server variables configured yet.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-white/8 bg-black/25">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-white/8 text-[10px] uppercase tracking-widest text-slate-400">
                          <th className="px-4 py-3">Key</th>
                          <th className="px-4 py-3">Value</th>
                          <th className="px-4 py-3">Updated</th>
                          <th className="px-4 py-3 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {variables.map((item) => (
                          <tr key={item.id} className="border-b border-white/5 last:border-0">
                            <td className="px-4 py-3 font-mono text-violet-200">{item.key}</td>
                            <td className="px-4 py-3 font-mono text-slate-300">
                              {item.is_secret ? "••••••••••••" : item.value}
                            </td>
                            <td className="px-4 py-3 text-slate-400">{formatDate(item.updated_at)}</td>
                            <td className="px-4 py-3 text-right">
                              <button
                                type="button"
                                onClick={() => void handleDeleteVariable(item.key)}
                                className="rounded-lg p-1.5 text-slate-400 hover:bg-red-500/10 hover:text-red-300"
                                title="Delete variable"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {subTab === "sessions" && (
              <div className="mt-5 space-y-4">
                <div className="flex items-center justify-between">
                  <p className="text-xs text-slate-400">
                    Monitor active client sessions and revoke access in real time.
                  </p>
                  <button
                    type="button"
                    onClick={() => void loadSelectedDetails(selected.app_id)}
                    className="btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
                  >
                    <RefreshCw className="h-3.5 w-3.5" /> Refresh
                  </button>
                </div>
                {sessionsLoading ? (
                  <div className="flex items-center gap-2 text-sm text-slate-400">
                    <Loader2 className="h-4 w-4 animate-spin" /> Loading sessions...
                  </div>
                ) : sessions.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center text-xs text-slate-500">
                    No client sessions recorded yet.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-white/8 bg-black/25">
                    <table className="w-full min-w-[760px] text-left text-xs">
                      <thead>
                        <tr className="border-b border-white/8 text-[10px] uppercase tracking-widest text-slate-400">
                          <th className="px-4 py-3">Key</th>
                          <th className="px-4 py-3">Device ID</th>
                          <th className="px-4 py-3">Client Version</th>
                          <th className="px-4 py-3">Status</th>
                          <th className="px-4 py-3">Last Heartbeat</th>
                          <th className="px-4 py-3 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {sessions.map((s) => (
                          <tr key={s.id} className="border-b border-white/5 last:border-0">
                            <td className="px-4 py-3 font-mono text-slate-200">{s.key_string ?? "—"}</td>
                            <td className="px-4 py-3 font-mono text-slate-300">{s.device_id}</td>
                            <td className="px-4 py-3 font-mono text-slate-300">
                              {s.app_version ? `v${s.app_version}` : "—"}
                            </td>
                            <td className="px-4 py-3">
                              <span
                                className={cn(
                                  "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase",
                                  s.status === "active"
                                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                                    : "border-red-500/30 bg-red-500/10 text-red-300",
                                )}
                              >
                                {s.status}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-slate-400">
                              {s.last_heartbeat_at
                                ? formatDate(s.last_heartbeat_at)
                                : formatDate(s.last_seen_at)}
                            </td>
                            <td className="px-4 py-3 text-right">
                              {s.status === "active" && (
                                <button
                                  type="button"
                                  onClick={() => void handleRevokeSession(s.id)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-red-500/20 bg-red-500/10 px-2.5 py-1 text-[11px] text-red-300 transition hover:bg-red-500/20"
                                >
                                  <UserX className="h-3 w-3" /> Kick
                                </button>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
            {subTab === "resellers" && <ResellersPanel applicationId={selected.app_id} />}
          </div>

          {subTab === "credentials" && <CredentialsPanel applicationId={selected.app_id} />}
        </div>
      )}
    </section>
  );
}
