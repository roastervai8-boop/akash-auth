"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Check, Copy, Infinity as InfinityIcon, KeyRound, Loader2, Plus, RefreshCw, Search } from "lucide-react";
import {
  convertLegacyKeys,
  createKeysBulk,
  listApplications,
  listKeys,
  type ApiError,
  type Application,
  type CreateKeyInput,
  type KeyRecord,
} from "@/lib/api";
import { cn, copyToClipboard } from "@/lib/utils";
import { useToast } from "@/components/Toast";
import { KeyChipInput, KeyChips } from "@/components/KeyChips";
import { KeysTable } from "@/components/KeysTable";

const DURATIONS: Array<{ value: CreateKeyInput["duration"]; label: string }> = [
  { value: "1d", label: "1 Day" },
  { value: "7d", label: "7 Days" },
  { value: "30d", label: "30 Days" },
  { value: "90d", label: "90 Days" },
  { value: "365d", label: "365 Days" },
  { value: "lifetime", label: "Lifetime" },
];

type StatusFilter = "all" | KeyRecord["status"] | "unlimited";

export function KeysPanel({
  onStatsChanged,
  activeApplicationId,
}: {
  onStatsChanged?: () => void;
  /** Public app id selected in the sidebar's ACTIVE APPLICATION switcher. */
  activeApplicationId?: string | null;
}) {
  const { success, error: toastError } = useToast();
  const [applications, setApplications] = useState<Application[]>([]);
  const [keys, setKeys] = useState<KeyRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [appFilter, setAppFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [searchQuery, setSearchQuery] = useState("");
  const [newKey, setNewKey] = useState<{ key: string; unlimited: boolean } | null>(null);
  const [newKeys, setNewKeys] = useState<KeyRecord[]>([]);
  const [convertedKeys, setConvertedKeys] = useState<KeyRecord[]>([]);
  const [converting, setConverting] = useState(false);
  const [copiedKey, setCopiedKey] = useState(false);
  const [form, setForm] = useState({
    application_id: "",
    duration: "30d" as CreateKeyInput["duration"],
    label: "",
    device_limit: 0,
    quantity: 1,
    custom_key: "",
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

  // The rail's ACTIVE APPLICATION switcher drives the table filter and the
  // application that new keys are minted for.
  useEffect(() => {
    if (!activeApplicationId) return;
    setAppFilter((current) => {
      const match = applications.find((app) => app.app_id === activeApplicationId);
      if (!match) return current;
      return match.id;
    });
    setForm((current) =>
      current.application_id === activeApplicationId
        ? current
        : { ...current, application_id: activeApplicationId },
    );
  }, [activeApplicationId, applications]);

  const handleGenerate = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!form.application_id) {
      toastError("Create an application first");
      return;
    }
    const count = Math.max(1, Math.min(25, Number(form.quantity) || 1));
    setGenerating(true);
    try {
      const result = await createKeysBulk({
        application_id: form.application_id,
        count,
        duration: form.duration,
        device_limit: Number(form.device_limit),
        label_prefix: form.label.trim() || null,
        key_string: form.custom_key.length === 8 ? form.custom_key : null,
      });
      const first = result.keys[0];
      setNewKey(first ? { key: first.key_string, unlimited: first.device_limit === 0 } : null);
      setNewKeys(result.keys);
      success(
        result.count === 1
          ? first?.device_limit === 0
            ? "Unlimited login license key generated"
            : "License key generated"
          : `${result.count} license keys generated`,
      );
      setForm((current) => ({ ...current, label: "", custom_key: "" }));
      await load();
      onStatsChanged?.();
    } catch (err) {
      toastError((err as ApiError).message || "Could not generate key");
    } finally {
      setGenerating(false);
    }
  };

  const handleCopyNewKey = async () => {
    if (!newKey) return;
    if (await copyToClipboard(newKey.key)) {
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
      if (statusFilter === "unlimited" && key.device_limit !== 0) {
        return false;
      }
      if (
        statusFilter !== "all" &&
        statusFilter !== "unlimited" &&
        key.status !== statusFilter
      ) {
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

  const selectedAppKeyCount = useMemo(
    () => keys.filter((key) => key.application_app_id === form.application_id).length,
    [keys, form.application_id],
  );

  const legacyKeys = useMemo(
    () => keys.filter((key) => key.key_string.toUpperCase().startsWith("AKSH-")),
    [keys],
  );

  const handleConvertLegacy = async () => {
    setConverting(true);
    try {
      const result = await convertLegacyKeys();
      if (result.count === 0) {
        success("No old AKSH keys left to convert");
      } else {
        setConvertedKeys(result.keys);
        success(`${result.count} old AKSH key${result.count === 1 ? "" : "s"} converted to short keys`);
      }
      await load();
      onStatsChanged?.();
    } catch (err) {
      toastError((err as ApiError).message || "Could not convert keys");
    } finally {
      setConverting(false);
    }
  };

  const handleCopyConverted = async () => {
    const joined = convertedKeys.map((key) => key.key_string).join("\n");
    if (await copyToClipboard(joined)) {
      success("All new keys copied");
    } else {
      toastError("Could not copy");
    }
  };

  return (
    <section className="space-y-6">
      <div className="glass rounded-2xl p-6">
        <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-500/25 to-cyan-500/20 text-cyan-300 ring-1 ring-cyan-500/25">
              <KeyRound className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-white">Generate License Key</h2>
              <p className="text-xs text-slate-400">
                Create single-device HWID keys or <strong className="text-cyan-300">∞ Unlimited</strong>{" "}
                multi-login keys usable across any number of PCs.
              </p>
              <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                <span className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-slate-300">
                  Total keys · {keys.length}
                </span>
                <span className="rounded-full border border-violet-500/25 bg-violet-500/10 px-2 py-0.5 text-violet-200">
                  This app · {selectedAppKeyCount}
                </span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {[
              { label: "∞ Unlimited", value: 0 },
              { label: "1 Device", value: 1 },
              { label: "5 Devices", value: 5 },
              { label: "25 Devices", value: 25 },
            ].map((preset) => (
              <button
                key={preset.value}
                type="button"
                onClick={() => setForm((current) => ({ ...current, device_limit: preset.value }))}
                className={cn(
                  "inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition",
                  form.device_limit === preset.value
                    ? preset.value === 0
                      ? "border-cyan-500/50 bg-cyan-500/18 text-cyan-200"
                      : "border-violet-500/50 bg-violet-500/18 text-white"
                    : "border-white/10 bg-white/[0.02] text-slate-400 hover:text-slate-200",
                )}
              >
                {preset.value === 0 && <InfinityIcon className="h-3.5 w-3.5" />}
                {preset.label}
              </button>
            ))}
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
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              Device Limit (0 = ∞)
            </label>
            <input
              type="number"
              min={0}
              max={10000}
              className="input-field font-mono"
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

        <div className="mt-4 grid gap-4 rounded-xl border border-white/8 bg-black/25 p-4 lg:grid-cols-[auto_auto_1fr] lg:items-center lg:gap-6">
          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">
              Custom Key (optional)
            </label>
            <KeyChipInput
              value={form.custom_key}
              onChange={(value) => setForm((current) => ({ ...current, custom_key: value }))}
            />
            <p className="mt-1.5 text-[11px] text-slate-500">
              Type your own 8 hex characters, or leave it empty for a generated key.
            </p>
          </div>

          <div>
            <label className="mb-1.5 block text-xs font-medium text-slate-300">How Many Keys</label>
            <input
              type="number"
              min={1}
              max={25}
              className="input-field font-mono"
              value={form.quantity}
              onChange={(event) =>
                setForm((current) => ({
                  ...current,
                  quantity: Math.max(1, Math.min(25, Number(event.target.value) || 1)),
                }))
              }
            />
            <p className="mt-1.5 text-[11px] text-slate-500">1 - 25 keys per click.</p>
          </div>

          <div className="lg:text-right">
            <div className="text-xs text-slate-400">Keys created next</div>
            <div className="mt-0.5 text-2xl font-semibold text-white">
              {Math.max(1, Math.min(25, Number(form.quantity) || 1))}
            </div>
            <div className="text-[11px] text-slate-500">
              {form.custom_key.length === 8 ? "custom + generated" : "generated"}
            </div>
          </div>
        </div>
      </div>

      {newKey && (
        <div className="glass animate-fade-in flex flex-col gap-3 rounded-2xl border-emerald-500/35 p-5">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-widest text-emerald-300">
                {newKeys.length > 1
                  ? `${newKeys.length} license keys generated`
                  : "New license key generated"}
                {newKey.unlimited && (
                  <span className="inline-flex items-center gap-1 rounded-full border border-cyan-500/35 bg-cyan-500/15 px-2 py-0.5 text-[10px] text-cyan-200">
                    <InfinityIcon className="h-3 w-3" /> Unlimited Logins
                  </span>
                )}
              </div>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <KeyChips value={newKey.key} />
              </div>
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

          {newKeys.length > 1 && (
            <div className="grid gap-2 border-t border-white/8 pt-3 sm:grid-cols-2 xl:grid-cols-3">
              {newKeys.map((key) => (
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
                    className="rounded p-1 text-slate-500 transition hover:text-cyan-300"
                    title="Copy key"
                  >
                    <Copy className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {convertedKeys.length > 0 && (
        <div className="glass animate-fade-in flex flex-col gap-3 rounded-2xl border-amber-500/35 p-5">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <div className="text-xs font-semibold uppercase tracking-widest text-amber-300">
                {convertedKeys.length} old AKSH key{convertedKeys.length === 1 ? "" : "s"} converted —
                share these new keys
              </div>
              <p className="mt-1.5 text-[11px] text-slate-400">
                The old AKSH-XXXX-XXXX-XXXX-XXXX strings no longer work. Send each user their new
                key.
              </p>
            </div>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => void handleCopyConverted()}
                className="btn-secondary inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm"
              >
                <Copy className="h-4 w-4" /> Copy All
              </button>
              <button
                type="button"
                onClick={() => setConvertedKeys([])}
                className="btn-secondary inline-flex items-center justify-center rounded-xl px-4 py-2 text-sm"
              >
                Dismiss
              </button>
            </div>
          </div>
          <div className="grid gap-2 border-t border-white/8 pt-3 sm:grid-cols-2 xl:grid-cols-3">
            {convertedKeys.map((key) => (
              <div
                key={key.id}
                className="flex items-center justify-between gap-2 rounded-lg border border-white/8 bg-black/30 px-3 py-2"
              >
                <div className="min-w-0">
                  <KeyChips value={key.key_string} compact />
                  <div className="mt-1 truncate text-[10px] text-slate-500">
                    {key.application_name ?? key.label ?? ""}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    void copyToClipboard(key.key_string).then((ok) =>
                      ok ? success("Key copied") : toastError("Copy failed"),
                    )
                  }
                  className="rounded p-1 text-slate-500 transition hover:text-cyan-300"
                  title="Copy key"
                >
                  <Copy className="h-3.5 w-3.5" />
                </button>
              </div>
            ))}
          </div>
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
              Click the <InfinityIcon className="inline h-3.5 w-3.5 text-cyan-300" /> button on any
              key to toggle unlimited multi-device logins.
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
          {(
            [
              { id: "all", label: "All" },
              { id: "active", label: "Active" },
              { id: "unlimited", label: "∞ Unlimited" },
              { id: "inactive", label: "Inactive" },
              { id: "banned", label: "Banned" },
            ] as const
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setStatusFilter(item.id)}
              className={cn(
                "rounded-lg border px-3 py-1.5 text-xs font-medium transition",
                statusFilter === item.id
                  ? item.id === "unlimited"
                    ? "border-cyan-500/45 bg-cyan-500/15 text-cyan-200"
                    : "border-violet-500/40 bg-violet-500/15 text-white"
                  : "border-white/8 bg-white/[0.02] text-slate-400 hover:text-slate-200",
              )}
            >
              {item.label}
            </button>
          ))}
        </div>

        {legacyKeys.length > 0 && (
          <div className="mb-4 flex flex-col gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="text-xs leading-relaxed text-amber-200/90">
              <strong className="text-amber-100">
                {legacyKeys.length} old AKSH key{legacyKeys.length === 1 ? "" : "s"}
              </strong>{" "}
              still use the long format. Convert to short 8-char keys — the old string stops
              working after conversion, so give each user their new key.
            </div>
            <button
              type="button"
              onClick={() => void handleConvertLegacy()}
              disabled={converting}
              className="btn-primary inline-flex shrink-0 items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium disabled:opacity-60"
            >
              {converting ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <RefreshCw className="h-4 w-4" />
              )}
              {converting
                ? "Converting..."
                : `Convert ${legacyKeys.length} key${legacyKeys.length === 1 ? "" : "s"}`}
            </button>
          </div>
        )}

        {loading ? (
          <div className="flex items-center gap-2 py-8 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading keys...
          </div>
        ) : (
          <KeysTable
            records={visibleKeys}
            onChanged={() => {
              void load();
              onStatsChanged?.();
            }}
          />
        )}
      </div>
    </section>
  );
}
