"use client";

import { useState } from "react";
import { Ban, Check, Copy, Loader2, Trash2, X } from "lucide-react";
import {
  deleteKey,
  updateKeyStatus,
  type ApiError,
  type KeyRecord,
} from "@/lib/api";
import { copyToClipboard, cn, formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";

interface Props {
  records: KeyRecord[];
  onChanged?: () => void;
  compact?: boolean;
}

const STATUS_STYLES: Record<KeyRecord["status"], string> = {
  active: "border-emerald-500/25 bg-emerald-500/10 text-emerald-300",
  inactive: "border-amber-500/25 bg-amber-500/10 text-amber-300",
  banned: "border-red-500/25 bg-red-500/10 text-red-300",
};

export function KeysTable({ records, onChanged, compact = false }: Props) {
  const { success, error: toastError } = useToast();
  const [busyId, setBusyId] = useState<string | null>(null);

  const runAction = async (key: KeyRecord, action: () => Promise<unknown>, message: string) => {
    setBusyId(key.id);
    try {
      await action();
      success(message);
      onChanged?.();
    } catch (err) {
      toastError((err as ApiError).message || "Action failed");
    } finally {
      setBusyId(null);
    }
  };

  const handleStatus = (key: KeyRecord, status: KeyRecord["status"]) => {
    if (key.status === status) return;
    void runAction(key, () => updateKeyStatus(key.id, status), `Key marked ${status}`);
  };

  const handleDelete = (key: KeyRecord) => {
    if (!window.confirm(`Delete key ${key.key_string}? This cannot be undone.`)) return;
    void runAction(key, () => deleteKey(key.id), "Key deleted");
  };

  const handleCopy = async (key: KeyRecord) => {
    if (await copyToClipboard(key.key_string)) {
      success("Key copied");
    } else {
      toastError("Could not copy key");
    }
  };

  if (records.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center text-sm text-slate-500">
        No license keys yet. Generate one above.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-white/8 bg-black/20">
      <table className="w-full min-w-[820px] text-left text-sm">
        <thead>
          <tr className="border-b border-white/8 text-[10px] uppercase tracking-widest text-slate-500">
            <th className="px-4 py-3 font-semibold">Key</th>
            {!compact && <th className="px-4 py-3 font-semibold">App</th>}
            <th className="px-4 py-3 font-semibold">Status</th>
            <th className="px-4 py-3 font-semibold">Expires</th>
            <th className="px-4 py-3 font-semibold">Devices</th>
            <th className="px-4 py-3 font-semibold">Created</th>
            <th className="px-4 py-3 text-right font-semibold">Actions</th>
          </tr>
        </thead>
        <tbody>
          {records.map((key) => (
            <tr key={key.id} className="border-b border-white/5 last:border-0 hover:bg-white/[0.02]">
              <td className="px-4 py-3">
                <button
                  type="button"
                  onClick={() => void handleCopy(key)}
                  className="group inline-flex items-center gap-2 font-mono text-xs text-slate-200 transition hover:text-white"
                  title="Copy key"
                >
                  {key.key_string}
                  <Copy className="h-3 w-3 text-slate-600 group-hover:text-violet-300" />
                </button>
                {key.label && <div className="mt-1 text-[11px] text-slate-500">{key.label}</div>}
              </td>
              {!compact && (
                <td className="px-4 py-3 text-xs text-slate-300">{key.application_name ?? "—"}</td>
              )}
              <td className="px-4 py-3">
                <span
                  className={cn(
                    "inline-flex rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide",
                    STATUS_STYLES[key.status],
                  )}
                >
                  {key.status}
                </span>
              </td>
              <td className="px-4 py-3 text-xs text-slate-400">{formatDate(key.expires_at)}</td>
              <td className="px-4 py-3 text-xs text-slate-400">
                {key.device_count}/{key.device_limit}
              </td>
              <td className="px-4 py-3 text-xs text-slate-400">{formatDate(key.created_at)}</td>
              <td className="px-4 py-3">
                <div className="flex items-center justify-end gap-1">
                  {busyId === key.id ? (
                    <Loader2 className="h-4 w-4 animate-spin text-violet-400" />
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() => handleStatus(key, "active")}
                        disabled={key.status === "active"}
                        title="Activate"
                        className="rounded-lg p-1.5 text-slate-500 transition hover:bg-emerald-500/10 hover:text-emerald-300 disabled:opacity-25"
                      >
                        <Check className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleStatus(key, "inactive")}
                        disabled={key.status === "inactive"}
                        title="Deactivate"
                        className="rounded-lg p-1.5 text-slate-500 transition hover:bg-amber-500/10 hover:text-amber-300 disabled:opacity-25"
                      >
                        <X className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleStatus(key, "banned")}
                        disabled={key.status === "banned"}
                        title="Ban"
                        className="rounded-lg p-1.5 text-slate-500 transition hover:bg-red-500/10 hover:text-red-300 disabled:opacity-25"
                      >
                        <Ban className="h-4 w-4" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDelete(key)}
                        title="Delete"
                        className="rounded-lg p-1.5 text-slate-500 transition hover:bg-red-500/10 hover:text-red-300"
                      >
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </>
                  )}
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
