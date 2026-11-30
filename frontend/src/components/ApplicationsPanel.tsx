"use client";

import { useCallback, useEffect, useState } from "react";
import { LayoutGrid, Loader2, Plus, Trash2 } from "lucide-react";
import {
  createApplication,
  deleteApplication,
  listApplications,
  listKeys,
  type ApiError,
  type Application,
  type KeyRecord,
} from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";
import { CredentialsPanel } from "@/components/CredentialsPanel";
import { KeysTable } from "@/components/KeysTable";

export function ApplicationsPanel() {
  const { success, error: toastError } = useToast();
  const [applications, setApplications] = useState<Application[]>([]);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedKeys, setSelectedKeys] = useState<KeyRecord[]>([]);
  const [keysLoading, setKeysLoading] = useState(false);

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

  const loadSelectedKeys = useCallback(async (appId: string | null) => {
    if (!appId) {
      setSelectedKeys([]);
      return;
    }
    setKeysLoading(true);
    try {
      setSelectedKeys(await listKeys(appId));
    } catch (err) {
      toastError((err as ApiError).message || "Could not load keys");
    } finally {
      setKeysLoading(false);
    }
  }, [toastError]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void loadSelectedKeys(selectedId);
  }, [selectedId, loadSelectedKeys]);

  const handleCreate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!name.trim()) return;
    setCreating(true);
    try {
      const created = await createApplication(name.trim());
      success("Application created");
      setName("");
      await load();
      setSelectedId(created.app_id);
    } catch (err) {
      toastError((err as ApiError).message || "Could not create application");
    } finally {
      setCreating(false);
    }
  };

  const handleDelete = async (app: Application) => {
    if (!window.confirm(`Delete application "${app.name}" and all of its keys?`)) return;
    try {
      await deleteApplication(app.app_id);
      success("Application deleted");
      if (selectedId === app.app_id) setSelectedId(null);
      await load();
    } catch (err) {
      toastError((err as ApiError).message || "Could not delete application");
    }
  };

  const selected = applications.find((app) => app.app_id === selectedId) ?? null;

  return (
    <section className="space-y-6">
      <div className="glass rounded-2xl p-6">
        <div className="mb-4 flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-500/12 text-violet-300">
            <Plus className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">Create Application</h2>
            <p className="text-xs text-slate-400">A unique APP_ID is generated automatically.</p>
          </div>
        </div>
        <form onSubmit={handleCreate} className="flex flex-col gap-3 sm:flex-row">
          <input
            className="input-field sm:max-w-md"
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder="Application name"
            maxLength={100}
            required
          />
          <button
            type="submit"
            disabled={creating}
            className="btn-primary inline-flex items-center justify-center gap-2 rounded-xl px-5 py-2.5 text-sm font-medium"
          >
            {creating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
            {creating ? "Creating..." : "Create Application"}
          </button>
        </form>
      </div>

      <div>
        <div className="mb-3 flex items-center gap-2 text-sm font-medium text-slate-300">
          <LayoutGrid className="h-4 w-4 text-slate-500" />
          Application List
          <span className="rounded-full bg-white/5 px-2 py-0.5 text-[11px] text-slate-400">
            {applications.length}
          </span>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 rounded-2xl border border-white/8 p-6 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading applications...
          </div>
        ) : applications.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-white/10 px-4 py-10 text-center text-sm text-slate-500">
            No applications yet. Create your first one above.
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {applications.map((app) => (
              <button
                key={app.id}
                type="button"
                onClick={() => setSelectedId(app.app_id)}
                className={`glass group rounded-2xl p-5 text-left transition ${
                  selectedId === app.app_id
                    ? "border-violet-500/50 shadow-violet-500/10"
                    : "hover:border-white/20"
                }`}
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-semibold text-white">{app.name}</div>
                    <div className="mt-1 truncate font-mono text-[11px] text-slate-500">{app.app_id}</div>
                  </div>
                  <span className="rounded-full border border-white/10 px-2 py-0.5 text-[10px] text-slate-400">
                    {app.key_count} {app.key_count === 1 ? "key" : "keys"}
                  </span>
                </div>
                <div className="mt-5 flex items-center justify-between text-[11px] text-slate-500">
                  <span>Created {formatDate(app.created_at)}</span>
                  <div className="flex items-center gap-2">
                    <span className="text-violet-300 opacity-0 transition group-hover:opacity-100">Open</span>
                    <span
                      role="button"
                      tabIndex={0}
                      onClick={(event) => {
                        event.stopPropagation();
                        void handleDelete(app);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.stopPropagation();
                          void handleDelete(app);
                        }
                      }}
                      className="rounded-lg p-1 text-slate-500 transition hover:bg-red-500/10 hover:text-red-300"
                      title="Delete application"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </span>
                  </div>
                </div>
              </button>
            ))}
          </div>
        )}
      </div>

      {selected && (
        <div className="space-y-4">
          <CredentialsPanel applicationId={selected.app_id} />
          <div className="glass rounded-2xl p-6">
            <div className="mb-4">
              <h3 className="text-base font-semibold text-white">Keys for {selected.name}</h3>
              <p className="mt-1 text-xs text-slate-400">
                Each key belongs only to this application.
              </p>
            </div>
            {keysLoading ? (
              <div className="flex items-center gap-2 text-sm text-slate-400">
                <Loader2 className="h-4 w-4 animate-spin" /> Loading keys...
              </div>
            ) : (
              <KeysTable
                records={selectedKeys}
                compact
                onChanged={() => void loadSelectedKeys(selected.app_id)}
              />
            )}
          </div>
        </div>
      )}
    </section>
  );
}
