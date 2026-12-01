"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Check, Copy, KeyRound, Loader2, Plus, Search } from "lucide-react";
import {
  createKey,
  listApplications,
  listKeys,
  type ApiError,
  type Application,
  type CreateKeyInput,
  type KeyRecord,
} from "@/lib/api";
import { cn, copyToClipboard } from "@/lib/utils";
import { useToast } from "@/components/Toast";
import { KeysTable } from "@/components/KeysTable";

const DURATIONS: Array<{ value: CreateKeyInput["duration"]; label: string }> = [
  { value: "1d", label: "1 day" },
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "90d", label: "90 days" },
  { value: "365d", label: "365 days" },
  { value: "lifetime", label: "Lifetime" },
];

type StatusFilter = "all" | KeyRecord["status"];

export function KeysPanel() {
  const { success, error: toastError } = useToast();
  const [applications, setApplications] = useState<Application[]>([]);
  const [keys, setKeys] = useState<KeyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [appFilter, setAppFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [newKey, setNewKey] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState(false);
  const [form, setForm] = useState({
    application_id: "",
    duration: "30d" as CreateKeyInput["duration"],
    label: "",
    device_limit: 1,
  });

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [appData, keyData] = await Promise.all([listApplications(), listKeys()]);
      setApplications(appData);
      setKeys(keyData);
      setForm((current) => ({
        ...current,
        application_id:
          current.application_id && appData.some((app) => app.app_id === current.application_id)
            ? current.application_id
            : (appData[0]?.app_id ?? ""),
      }));
    } catch (err) {
      toastError((err as ApiError).message || "Could not load data");
    } finally {
      setLoading(false);
    }
  }, [toastError]);

  useEffect(() => {
    void load();
  }, [load]);

  const handleGenerate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!form.application_id) {
      toastError("Create an application first");
      return;
    }
    setGenerating(true);
    try {
      const created = await createKey({
        application_id: form.application_id,
        duration: form.duration,
        label: form.label.trim() || null,
        device_limit: Number(form.device_limit),
      });
      setNewKey(created.key_string);
      success("License key generated");
      setForm((current) => ({ ...current, label: "" }));
      await load();
    } catch (err) {
      toastError((err as ApiError).message || "Could not generate key");
    } finally {
      setGenerating(false);
    }
  };

  const handleCopyNewKey = async () => {
    if (!newKey) return;
    if (await copyToClipboard(newKey)) {
      setCopiedKey(true);
      success("Key copied");
      window.setTimeout(() => setCopiedKey(false), 1600);
    } else {
      toastError("Could not copy key");
    }
  };

  const visibleKeys = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    return keys.filter((key) => {
      if (appFilter && key.application_id !== appFilter && key.application_app_id !== appFilter) {
        return false;
      }
      if (statusFilter !== "all" && key.status !== statusFilter) {
        return false;
      }
      if (!query) return true;
      return (
        key.key_string.toLowerCase().includes(query) ||
        (key.label ?? "").toLowerCase().includes(query) ||
        (key.application_name ?? "").toLowerCase().includes(query)
      );
    });
  }, [keys, appFilter, statusFilter, searchQuery]);

  return (
    <section className="space-y-6">
      <div className="glass rounded-2xl p-6">
        <div className="mb-5 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-500/15 text-blue-300 ring-1 ring-blue-500/20">
            <KeyRound className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">Generate License Key</h2>
            <p className="text-xs text-slate-400">
              Keys are stored server-side, scoped to a single application, and hardware-bound on first login.
            </p>
          </div>
        </div>

        <form onSubmit={handleGenerate} className="grid gap-3 md:grid-cols-2 xl:grid-cols-6">
          <div className="xl:col-span-2">
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Application</label>
            <select
              className="input-field"
              value={form.application_id}
              onChange={(event) => setForm((current) => ({ ...current, application_id: event.target.value }))}
              required
            >
              <option value="" disabled>
                Select an application
              </option>
              {applications.map((app) => (
                <option key={app.id} value={app.app_id}>
                  {app.name} (v{app.version})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Expiration</label>
            <select
              className="input-field"
              value={form.duration}
              onChange={(event) =>
                setForm((current) => ({
                  ...current,
                  duration: event.target.value as CreateKeyInput["duration"],
                }))
              }
            >
              {DURATIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Device limit</label>
            <input
              type="number"
              min={1}
              max={100}
              className="input-field"
              value={form.device_limit}
              onChange={(event) =>
                setForm((current) => ({ ...current, device_limit: Number(event.target.value) }))
              }
            />
          </div>
          <div className="xl:col-span-2">
            <label className="mb-1.5 block text-xs font-medium text-slate-300">Label & Action</label>
            <div className="flex gap-2">
              <input
                className="input-field"
                placeholder="Customer / label (optional)"
                maxLength={120}
                value={form.label}
                onChange={(event) => setForm((current) => ({ ...current, label: event.target.value }))}
              />
              <button
                type="submit"
                disabled={generating || applications.length === 0}
                className="btn-primary inline-flex shrink-0 items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium"
              >
                {generating ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
                {generating ? "Generating..." : "Generate"}
              </button>
            </div>
          </div>
        </form>
      </div>

      {newKey && (
        <div className="glass animate-fade-in flex flex-col gap-3 rounded-2xl border-emerald-500/30 p-5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="text-xs font-semibold uppercase tracking-widest text-emerald-300">
              New license key generated
            </div>
            <div className="mt-2 break-all font-mono text-base text-white">{newKey}</div>
          </div>
          <button
            type="button"
            onClick={() => void handleCopyNewKey()}
            className="btn-secondary inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm"
          >
            {copiedKey ? <Check className="h-4 w-4 text-emerald-300" /> : <Copy className="h-4 w-4" />}
            {copiedKey ? "Copied" : "Copy Key"}
          </button>
        </div>
      )}

      <div className="glass rounded-2xl p-6">
        <div className="mb-5 flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <h3 className="text-base font-semibold text-white">
              License Keys{" "}
              <span className="ml-1.5 rounded-full bg-white/8 px-2 py-0.5 text-xs font-normal text-slate-300">
                {visibleKeys.length}
              </span>
            </h3>
            <p className="mt-1 text-xs text-slate-400">
              Filter by application, reset HWID bindings, activate, deactivate, ban, or delete keys.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative min-w-[200px] flex-1 sm:flex-initial">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500" />
              <input
                className="input-field pl-9 text-xs"
                placeholder="Search key or label..."
                value={searchQuery}
                onChange={(event) => setSearchQuery(event.target.value)}
              />
            </div>
            <select
              className="input-field sm:w-56"
              value={appFilter}
              onChange={(event) => setAppFilter(event.target.value)}
            >
              <option value="">All applications ({keys.length})</option>
              {applications.map((app) => (
                <option key={app.id} value={app.id}>
                  {app.name} ({app.key_count})
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="mb-4 flex flex-wrap gap-1.5">
          {(["all", "active", "inactive", "banned"] as const).map((status) => (
            <button
              key={status}
              type="button"
              onClick={() => setStatusFilter(status)}
              className={cn(
                "rounded-lg border px-3 py-1.5 text-xs font-medium capitalize transition",
                statusFilter === status
                  ? "border-violet-500/40 bg-violet-500/15 text-white"
                  : "border-white/8 bg-white/[0.02] text-slate-400 hover:text-slate-200",
              )}
            >
              {status}
            </button>
          ))}
        </div>

        {loading ? (
          <div className="flex items-center gap-2 py-8 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading keys...
          </div>
        ) : (
          <KeysTable records={visibleKeys} onChanged={() => void load()} />
        )}
      </div>
    </section>
  );
}
