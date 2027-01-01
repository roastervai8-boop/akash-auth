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
  const [editOldVersionAllowed, setEditOldVersionAllowed] = useState(false);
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
  const [settingOpenLogin, setSettingOpenLogin] = useState(false);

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
      setEditOldVersionAllowed(selected.old_version_allowed ?? false);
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
        old_version_allowed: editOldVersionAllowed,
        is_active: editIsActive,
        update_url: editUpdateUrl.trim() || "",
        heartbeat_interval_sec: Number(editHeartbeat) || 30,
      });
      const versionChanged = updated.version !== selected.version;
      success(
        versionChanged
          ? updated.enforce_version && !updated.old_version_allowed
            ? `Version updated to v${updated.version} — old builds are now killed (running EXEs stop, login blocked)`
            : `Version updated to v${updated.version} — new logins need v${updated.version}, running EXEs keep working`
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

  // Open login (any key): the server variable "open_login" turns the SDK
  // login screen of this application into "any key works".
  const openLoginEnabled = useMemo(
    () =>
      variables.some(
        (item) =>
          item.key === "open_login" &&
          ["1", "true", "yes", "on", "enabled", "open"].includes(
            (item.value || "").trim().toLowerCase(),
          ),
      ),
    [variables],
  );

  const handleOpenLogin = async (enabled: boolean) => {
    if (!selected) return;
    setSettingOpenLogin(true);
    try {
      await upsertAppVariable(selected.app_id, "open_login", enabled ? "1" : "0", false);
      success(
        enabled
          ? "Open login ON - any key logs in on this application"
          : "Open login OFF - a real key is required again",
      );
      await loadSelectedDetails(selected.app_id);
    } catch (err) {
      toastError((err as ApiError).message || "Could not change the open-login switch");
    } finally {
      setSettingOpenLogin(false);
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
      <div className="glass spotlight rounded-2xl p-6">
        <div className="mb-5 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand-2/15 text-brand-fg ring-1 ring-brand-2/25">
            <Plus className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-ink-strong">Create Application</h2>
            <p className="text-xs text-ink-3">Each app gets its own APP_ID, keys, and version lock.</p>
          </div>
        </div>
        <form onSubmit={handleCreate} className="grid gap-3 md:grid-cols-2 xl:grid-cols-6">
          <div className="xl:col-span-2">
            <label className="mb-1.5 block text-xs font-medium text-ink-2">Application Name</label>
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
            <label className="mb-1.5 block text-xs font-medium text-ink-2">Initial Version</label>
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
            <label className="mb-1.5 block text-xs font-medium text-ink-2">Scan Interval (sec)</label>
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
            <label className="flex h-[42px] w-full cursor-pointer items-center justify-between rounded-xl border border-line-strong bg-well-2 px-3.5 text-xs text-ink-2">
              <span>Enforce Version</span>
              <input
                type="checkbox"
                checked={enforceVersion}
                onChange={(e) => setEnforceVersion(e.target.checked)}
                className="h-4 w-4 accent-[var(--c-brand)]"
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

        <div className="mt-4 grid gap-4 rounded-xl border border-line bg-well p-4 lg:grid-cols-[auto_auto_1fr] lg:items-center lg:gap-6">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-ink-2">
              Custom First Key (optional)
            </label>
            <KeyChipInput value={initialKey} onChange={setInitialKey} />
            <p className="mt-1.5 text-[11px] text-ink-4">8 hex chars, or leave empty to auto-generate.</p>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-ink-2">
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
            <p className="mt-1.5 text-[11px] text-ink-4">0 – 25 keys.</p>
          </div>

          <div className="lg:text-right">
            <div className="text-xs text-ink-3">Keys to create</div>
            <div className="mt-0.5 text-2xl font-semibold text-ink-strong">{initialKeyTotal}</div>
            <div className="text-[11px] text-ink-4">
              {initialKey.length === 8 ? "custom + generated" : "generated"}
            </div>
          </div>
        </div>
      </div>

      {createdKeys && createdKeys.length > 0 && (
        <div className="glass animate-fade-in rounded-2xl border-emerald-2/35 p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-emerald-fg">
              {createdKeys.length} license key{createdKeys.length === 1 ? "" : "s"} created
            </h3>
            <button
              type="button"
              onClick={() => setCreatedKeys(null)}
              className="text-[11px] text-ink-4 transition hover:text-ink-2"
            >
              Dismiss
            </button>
          </div>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
            {createdKeys.map((key) => (
              <div
                key={key.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-line bg-well-2 px-3 py-2"
              >
                <KeyChips value={key.key_string} compact />
                <button
                  type="button"
                  onClick={() =>
                    void copyToClipboard(key.key_string).then((ok) =>
                      ok ? success("Key copied") : toastError("Copy failed"),
                    )
                  }
                  className="rounded p-1 text-ink-4 transition hover:text-brand-fg"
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
          <div className="flex items-center gap-2 text-sm font-medium text-ink">
            <LayoutGrid className="h-4 w-4 text-brand" />
            All Applications
            <span className="rounded-full bg-wash-4 px-2 py-0.5 text-[11px] text-ink-2">
              {filteredApps.length}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative min-w-[200px] flex-1 sm:flex-initial">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-4" />
              <input
                className="input-field pl-9 text-xs"
                placeholder="Search app, ID, or version..."
                value={appSearch}
                onChange={(e) => setAppSearch(e.target.value)}
              />
            </div>
            <div className="flex rounded-xl border border-line-strong bg-well-2 p-0.5 text-xs">
              {(["all", "active", "disabled"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setAppStatusFilter(mode)}
                  className={cn(
                    "rounded-lg px-2.5 py-1 capitalize transition",
                    appStatusFilter === mode
                      ? "bg-brand-2/20 text-ink-strong"
                      : "text-ink-3 hover:text-ink",
                  )}
                >
                  {mode}
                </button>
              ))}
            </div>
          </div>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 rounded-2xl border border-line p-6 text-sm text-ink-3">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading applications...
          </div>
        ) : filteredApps.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-line-strong px-4 py-10 text-center text-sm text-ink-4">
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
                    "glass spotlight group cursor-pointer rounded-2xl p-5 text-left transition",
                    isSelected
                      ? "border-brand-2/60 ring-1 ring-brand-2/30"
                      : "hover:border-line-hover",
                  )}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <span
                          className={cn(
                            "h-2 w-2 shrink-0 rounded-full",
                            app.is_active
                              ? "bg-emerald shadow-[0_0_8px_var(--c-emerald)]"
                              : "bg-red",
                          )}
                        />
                        <div className="truncate text-sm font-semibold text-ink-strong">{app.name}</div>
                      </div>
                      <div className="mt-1.5 flex items-center gap-1.5">
                        <span className="truncate font-mono text-[11px] text-ink-3">{app.app_id}</span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            void copyToClipboard(app.app_id).then((ok) =>
                              ok ? success("APP_ID copied") : toastError("Copy failed"),
                            );
                          }}
                          className="rounded p-0.5 text-ink-4 hover:text-brand-fg"
                          title="Copy APP_ID"
                        >
                          <Copy className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                    <div className="flex shrink-0 flex-col items-end gap-1">
                      <span className="rounded-full border border-brand-2/30 bg-brand-2/12 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-brand-fg">
                        v{app.version}
                      </span>
                      <span
                        className={cn(
                          "text-[10px] font-medium",
                          app.enforce_version ? "text-emerald-fg" : "text-amber-fg",
                        )}
                      >
                        {app.enforce_version ? "Version Lock ON" : "Lock OFF"}
                      </span>
                      {app.enforce_version && (
                        <span
                          className={cn(
                            "text-[10px] font-medium",
                            (app.old_version_allowed ?? false) ? "text-emerald-fg" : "text-amber-fg",
                          )}
                        >
                          {(app.old_version_allowed ?? false) ? "Old EXEs stay alive" : "Old EXEs kicked"}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="mt-4 grid grid-cols-2 gap-2 rounded-xl border border-line-soft bg-well px-3 py-2 text-center sm:grid-cols-4">
                    <div>
                      <div className="text-xs font-semibold text-ink-strong">{app.key_count}</div>
                      <div className="text-[10px] text-ink-4">Keys</div>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-brand-fg">
                        {app.active_key_count}
                      </div>
                      <div className="text-[10px] text-ink-4">Active</div>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-ink-strong">{app.device_count}</div>
                      <div className="text-[10px] text-ink-4">Devices</div>
                    </div>
                    <div>
                      <div className="text-xs font-semibold text-emerald-fg">
                        {app.active_session_count}
                      </div>
                      <div className="text-[10px] text-ink-4">Online</div>
                    </div>
                  </div>

                  <div className="mt-3.5 flex items-center justify-between text-[11px] text-ink-4">
                    <span>Created {formatDate(app.created_at)}</span>
                    <div className="flex items-center gap-2">
                      <span className="text-brand-fg opacity-0 transition group-hover:opacity-100">
                        Manage →
                      </span>
                      <button
                        type="button"
                        onClick={(event) => {
                          event.stopPropagation();
                          void handleDelete(app);
                        }}
                        className="rounded-lg p-1 text-ink-4 transition hover:bg-red-2/10 hover:text-red-fg"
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
          <div className="glass spotlight rounded-2xl p-6">
            <div className="flex flex-col gap-4 border-b border-line pb-4 lg:flex-row lg:items-center lg:justify-between">
              <div>
                <div className="flex flex-wrap items-center gap-2.5">
                  <h3 className="text-lg font-semibold text-ink-strong">{selected.name}</h3>
                  <span className="rounded-full border border-brand-2/30 bg-brand-2/15 px-2.5 py-0.5 font-mono text-xs text-brand-fg">
                    v{selected.version}
                  </span>
                  <span
                    className={cn(
                      "rounded-full border px-2.5 py-0.5 text-[11px] font-medium",
                      selected.is_active
                        ? "border-emerald-2/30 bg-emerald-2/12 text-emerald-fg"
                        : "border-red-2/30 bg-red-2/12 text-red-fg",
                    )}
                  >
                    {selected.is_active ? "Active" : "Paused / Kill-Switched"}
                  </span>
                </div>
                <p className="mt-1 font-mono text-xs text-ink-3">{selected.app_id}</p>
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
                          ? "border-brand-2/45 bg-brand-2/18 text-ink-strong"
                          : "border-line bg-wash text-ink-3 hover:text-ink",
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
                <div className="rounded-xl border border-brand-2/20 bg-brand-2/5 p-4 text-xs text-ink-2">
                  <div className="flex items-start gap-2.5">
                    <Lock className="mt-0.5 h-4 w-4 shrink-0 text-brand-fg" />
                    <div>
                      <strong className="text-ink-strong">Version Switch:</strong> When you change the
                      version below (for example <code className="text-brand-fg">1.0.0</code> →{" "}
                      <code className="text-brand-fg">1.0.1</code>) with{" "}
                      <strong>Enforce Version</strong> enabled, <strong>every older build is killed
                      immediately</strong>: new logins get <code>OUTDATED_VERSION</code> and running{" "}
                      <code>.exe</code> builds fail their next heartbeat scan (every{" "}
                      {editHeartbeat}s), so the app closes and never reaches the login page.{" "}
                      {editOldVersionAllowed ? (
                        <>
                          <strong className="text-emerald-fg">Grace mode is ON</strong> — new logins
                          still need v{editVersion || "the new version"}, but EXEs already running keep
                          their session until they close.
                        </>
                      ) : (
                        <>
                          <strong>Running EXEs are terminated</strong> on their next heartbeat scan —
                          hard kill-switch (default).
                        </>
                      )}{" "}
                      A refused build opens exactly one CMD window that prints{" "}
                      <code className="text-brand-fg">new version updated</code> with both version
                      numbers, says the panel is updating, and closes itself after 4 seconds.
                    </div>
                  </div>
                </div>

                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-ink-2">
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
                    <label className="mb-1.5 block text-xs font-medium text-ink-2">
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
                    <label className="mb-1.5 block text-xs font-medium text-ink-2">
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
                    <label className="mb-1.5 block text-xs font-medium text-ink-2">
                      Update Download URL (optional — shown when outdated)
                    </label>
                    <input
                      className="input-field"
                      value={editUpdateUrl}
                      onChange={(e) => setEditUpdateUrl(e.target.value)}
                      placeholder="https://your-site.com/downloads/latest.exe"
                    />
                  </div>
                  <div className="grid grid-cols-2 gap-3 md:col-span-2">
                    <label className="flex cursor-pointer items-center justify-between rounded-xl border border-line-strong bg-well-2 px-3.5 py-2.5 text-xs text-ink-2">
                      <span>Enforce Version</span>
                      <input
                        type="checkbox"
                        checked={editEnforceVersion}
                        onChange={(e) => setEditEnforceVersion(e.target.checked)}
                        className="h-4 w-4 accent-[var(--c-brand)]"
                      />
                    </label>
                    <label className="flex cursor-pointer items-center justify-between rounded-xl border border-line-strong bg-well-2 px-3.5 py-2.5 text-xs text-ink-2">
                      <span>Grace mode (keep running EXEs alive)</span>
                      <input
                        type="checkbox"
                        checked={editOldVersionAllowed}
                        onChange={(e) => setEditOldVersionAllowed(e.target.checked)}
                        className="h-4 w-4 accent-[var(--c-brand)]"
                      />
                    </label>
                    <label className="flex cursor-pointer items-center justify-between rounded-xl border border-line-strong bg-well-2 px-3.5 py-2.5 text-xs text-ink-2">
                      <span>App Active</span>
                      <input
                        type="checkbox"
                        checked={editIsActive}
                        onChange={(e) => setEditIsActive(e.target.checked)}
                        className="h-4 w-4 accent-[var(--c-emerald)]"
                      />
                    </label>
                  </div>
                  <p className="text-[11px] leading-relaxed text-ink-3 md:col-span-2">
                    <strong className="text-ink-2">Grace mode</strong> (OFF by default): leave it OFF
                    and a version bump kills every old build — running EXEs stop on their next
                    heartbeat and cannot log in again. Turn it ON only if you want running EXEs to
                    keep working until they close.
                  </p>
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
                  <p className="text-xs text-ink-3">
                    Keys scoped to <strong className="text-ink">{selected.name}</strong>. Use
                    the reset button to unbind HWID and kick old sessions.
                  </p>
                  <div className="relative w-full sm:w-64">
                    <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-4" />
                    <input
                      className="input-field pl-9 text-xs"
                      placeholder="Filter app keys..."
                      value={keySearch}
                      onChange={(e) => setKeySearch(e.target.value)}
                    />
                  </div>
                </div>
                {keysLoading ? (
                  <div className="flex items-center gap-2 text-sm text-ink-3">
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
                <div className="rounded-xl border border-amber-2/25 bg-amber-2/10 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="flex items-start gap-2.5">
                      <Lock className="mt-0.5 h-4 w-4 shrink-0 text-amber-fg" />
                      <div>
                        <strong className="text-ink-strong">Open login (any key):</strong>
                        <p className="mt-1 text-xs text-ink-2">
                          When this is on, the login screen of this application accepts ANY key
                          string. The typed key becomes a real key row, so sessions, devices and
                          the heartbeat keep working. The application can still be disabled, the
                          version is still enforced and a banned key is still refused.
                        </p>
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={settingOpenLogin}
                      onClick={() => void handleOpenLogin(!openLoginEnabled)}
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-xl px-4 py-2 text-xs font-medium",
                        openLoginEnabled
                          ? "border border-emerald-2/30 bg-emerald-2/10 text-emerald-fg"
                          : "btn-primary",
                      )}
                    >
                      {settingOpenLogin ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Lock className="h-3.5 w-3.5" />
                      )}
                      {openLoginEnabled ? "Turn off" : "Turn on"}
                    </button>
                  </div>
                </div>
                <div className="rounded-xl border border-blue-2/20 bg-blue-2/5 p-4 text-xs text-ink-2">
                  <div className="flex items-start gap-2.5">
                    <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-blue-fg" />
                    <div>
                      <strong className="text-ink-strong">Anti-Page-Removal Protection:</strong> Store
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
                    <label className="flex cursor-pointer items-center gap-2 rounded-xl border border-line-strong bg-well-2 px-3 text-xs text-ink-2">
                      <input
                        type="checkbox"
                        checked={varSecret}
                        onChange={(e) => setVarSecret(e.target.checked)}
                        className="h-3.5 w-3.5 accent-[var(--c-brand)]"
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
                  <div className="flex items-center gap-2 text-sm text-ink-3">
                    <Loader2 className="h-4 w-4 animate-spin" /> Loading variables...
                  </div>
                ) : variables.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-line-strong px-4 py-8 text-center text-xs text-ink-4">
                    No server variables configured yet.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-line bg-well">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-line text-[10px] uppercase tracking-widest text-ink-3">
                          <th className="px-4 py-3">Key</th>
                          <th className="px-4 py-3">Value</th>
                          <th className="px-4 py-3">Updated</th>
                          <th className="px-4 py-3 text-right">Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {variables.map((item) => (
                          <tr key={item.id} className="border-b border-line-soft last:border-0">
                            <td className="px-4 py-3 font-mono text-brand-fg">{item.key}</td>
                            <td className="px-4 py-3 font-mono text-ink-2">
                              {item.is_secret ? "••••••••••••" : item.value}
                            </td>
                            <td className="px-4 py-3 text-ink-3">{formatDate(item.updated_at)}</td>
                            <td className="px-4 py-3 text-right">
                              <button
                                type="button"
                                onClick={() => void handleDeleteVariable(item.key)}
                                className="rounded-lg p-1.5 text-ink-3 hover:bg-red-2/10 hover:text-red-fg"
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
                  <p className="text-xs text-ink-3">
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
                  <div className="flex items-center gap-2 text-sm text-ink-3">
                    <Loader2 className="h-4 w-4 animate-spin" /> Loading sessions...
                  </div>
                ) : sessions.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-line-strong px-4 py-8 text-center text-xs text-ink-4">
                    No client sessions recorded yet.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-line bg-well">
                    <table className="w-full min-w-[760px] text-left text-xs">
                      <thead>
                        <tr className="border-b border-line text-[10px] uppercase tracking-widest text-ink-3">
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
                          <tr key={s.id} className="border-b border-line-soft last:border-0">
                            <td className="px-4 py-3 font-mono text-ink">{s.key_string ?? "—"}</td>
                            <td className="px-4 py-3 font-mono text-ink-2">{s.device_id}</td>
                            <td className="px-4 py-3 font-mono text-ink-2">
                              {s.app_version ? `v${s.app_version}` : "—"}
                            </td>
                            <td className="px-4 py-3">
                              <span
                                className={cn(
                                  "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase",
                                  s.status === "active"
                                    ? "border-emerald-2/30 bg-emerald-2/10 text-emerald-fg"
                                    : "border-red-2/30 bg-red-2/10 text-red-fg",
                                )}
                              >
                                {s.status}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-ink-3">
                              {s.last_heartbeat_at
                                ? formatDate(s.last_heartbeat_at)
                                : formatDate(s.last_seen_at)}
                            </td>
                            <td className="px-4 py-3 text-right">
                              {s.status === "active" && (
                                <button
                                  type="button"
                                  onClick={() => void handleRevokeSession(s.id)}
                                  className="inline-flex items-center gap-1 rounded-lg border border-red-2/20 bg-red-2/10 px-2.5 py-1 text-[11px] text-red-fg transition hover:bg-red-2/20"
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
