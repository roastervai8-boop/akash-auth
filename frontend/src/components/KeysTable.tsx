"use client";

import { useState } from "react";
import { Ban, Check, Copy, Infinity as InfinityIcon, Loader2, Pause, Play, RotateCcw, Trash2, X } from "lucide-react";
import {
  deleteKey,
  resetKeyHwid,
  updateKey,
  updateKeyStatus,
  type ApiError,
  type KeyRecord,
} from "@/lib/api";
import { copyToClipboard, cn, formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";
import { KeyChips } from "@/components/KeyChips";

interface Props {
  records: KeyRecord[];
  onChanged?: () => void;
  compact?: boolean;
}

const STATUS_STYLES: Record<KeyRecord["status"], string> = {
  active: "border-emerald-2/30 bg-emerald-2/12 text-emerald-fg",
  // Paused: resumable. The EXE shows "paused" and dies on its next heartbeat.
  paused: "border-sky-2/30 bg-sky-2/12 text-sky-fg",
  inactive: "border-amber-2/30 bg-amber-2/12 text-amber-fg",
  banned: "border-red-2/30 bg-red-2/12 text-red-fg",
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

  const handleToggleUnlimited = (key: KeyRecord) => {
    const nextLimit = key.device_limit === 0 ? 1 : 0;
    void runAction(
      key,
      () => updateKey(key.id, { device_limit: nextLimit }),
      nextLimit === 0
        ? "Key upgraded to Unlimited logins (∞)"
        : "Key set to 1 device HWID lock",
    );
  };

  const handleResetHwid = (key: KeyRecord) => {
    if (!window.confirm(`Reset HWID / bound devices and active sessions for ${key.key_string}?`)) return;
    void runAction(key, () => resetKeyHwid(key.id), "HWID & active sessions reset");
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
      <div className="rounded-xl border border-dashed border-line-strong px-4 py-10 text-center text-sm text-ink-4">
        No matching license keys found.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-xl border border-line bg-well">
      <table className="w-full min-w-[900px] text-left text-sm">
        <thead>
          <tr className="border-b border-line bg-wash text-[10px] uppercase tracking-widest text-ink-3">
            <th className="px-4 py-3 font-semibold">License Key</th>
            {!compact && <th className="px-4 py-3 font-semibold">Application</th>}
            <th className="px-4 py-3 font-semibold">Status</th>
            <th className="px-4 py-3 font-semibold">Expires</th>
            <th className="px-4 py-3 font-semibold">Devices / Logins</th>
            <th className="px-4 py-3 font-semibold">Last Used</th>
            <th className="px-4 py-3 font-semibold">Created</th>
            <th className="px-4 py-3 text-right font-semibold">Actions</th>
          </tr>
        </thead>
        <tbody>
          {records.map((key) => {
            const isUnlimited = key.device_limit === 0;
            return (
              <tr key={key.id} className="border-b border-line-soft last:border-0 hover:bg-wash">
                <td className="px-4 py-3">
                  <button
                    type="button"
                    onClick={() => void handleCopy(key)}
                    className="group inline-flex items-center gap-2 transition"
                    title="Copy key"
                  >
                    <KeyChips value={key.key_string} compact />
                    <Copy className="h-3 w-3 text-ink-5 transition group-hover:text-brand-fg" />
                  </button>
                  {key.label && <div className="mt-1 text-[11px] text-ink-3">{key.label}</div>}
                </td>
                {!compact && (
                  <td className="px-4 py-3">
                    <div className="text-xs font-medium text-ink">{key.application_name ?? "—"}</div>
                    {key.application_app_id && (
                      <div className="mt-0.5 font-mono text-[10px] text-ink-4">
                        {key.application_app_id}
                      </div>
                    )}
                  </td>
                )}
                <td className="px-4 py-3">
                  <span
                    className={cn(
                      "inline-flex rounded-full border px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide",
                      STATUS_STYLES[key.status],
                    )}
                  >
                    {key.status}
                  </span>
                </td>
                <td className="px-4 py-3 text-xs text-ink-2">
                  {key.expires_at ? formatDate(key.expires_at) : "Lifetime"}
                </td>
                <td className="px-4 py-3 text-xs">
                  {isUnlimited ? (
                    <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-2/30 bg-cyan-2/12 px-2.5 py-0.5 font-mono text-[11px] font-medium text-cyan-fg">
                      <InfinityIcon className="h-3.5 w-3.5" />
                      {key.device_count} / ∞ Unlimited
                    </span>
                  ) : (
                    <span className="font-mono text-ink-2">
                      {key.device_count}/{key.device_limit}
                    </span>
                  )}
                </td>
                <td className="px-4 py-3 text-xs text-ink-3">
                  {key.last_used_at ? formatDate(key.last_used_at) : "Never"}
                </td>
                <td className="px-4 py-3 text-xs text-ink-3">{formatDate(key.created_at)}</td>
                <td className="px-4 py-3">
                  <div className="flex items-center justify-end gap-1">
                    {busyId === key.id ? (
                      <Loader2 className="h-4 w-4 animate-spin text-brand" />
                    ) : (
                      <>
                        <button
                          type="button"
                          onClick={() => handleToggleUnlimited(key)}
                          title={isUnlimited ? "Switch to 1 Device lock" : "Make Unlimited logins (∞)"}
                          className={cn(
                            "rounded-lg p-1.5 transition",
                            isUnlimited
                              ? "bg-cyan-2/15 text-cyan-fg hover:bg-cyan-2/25"
                              : "text-ink-3 hover:bg-cyan-2/12 hover:text-cyan-fg",
                          )}
                        >
                          <InfinityIcon className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleResetHwid(key)}
                          title="Reset HWID / Unbind devices"
                          className="rounded-lg p-1.5 text-ink-3 transition hover:bg-blue-2/12 hover:text-blue-fg"
                        >
                          <RotateCcw className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleStatus(key, "active")}
                          disabled={key.status === "active"}
                          title="Activate"
                          className="rounded-lg p-1.5 text-ink-3 transition hover:bg-emerald-2/12 hover:text-emerald-fg disabled:opacity-25"
                        >
                          <Check className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            handleStatus(key, key.status === "paused" ? "active" : "paused")
                          }
                          title={key.status === "paused" ? "Resume (unpause)" : "Pause (resumable)"}
                          className={cn(
                            "rounded-lg p-1.5 transition",
                            key.status === "paused"
                              ? "bg-sky-2/15 text-sky-fg hover:bg-sky-2/25"
                              : "text-ink-3 hover:bg-sky-2/12 hover:text-sky-fg",
                          )}
                        >
                          {key.status === "paused" ? (
                            <Play className="h-4 w-4" />
                          ) : (
                            <Pause className="h-4 w-4" />
                          )}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleStatus(key, "inactive")}
                          disabled={key.status === "inactive"}
                          title="Deactivate"
                          className="rounded-lg p-1.5 text-ink-3 transition hover:bg-amber-2/12 hover:text-amber-fg disabled:opacity-25"
                        >
                          <X className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleStatus(key, "banned")}
                          disabled={key.status === "banned"}
                          title="Ban"
                          className="rounded-lg p-1.5 text-ink-3 transition hover:bg-red-2/12 hover:text-red-fg disabled:opacity-25"
                        >
                          <Ban className="h-4 w-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDelete(key)}
                          title="Delete"
                          className="rounded-lg p-1.5 text-ink-3 transition hover:bg-red-2/12 hover:text-red-fg"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </>
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
