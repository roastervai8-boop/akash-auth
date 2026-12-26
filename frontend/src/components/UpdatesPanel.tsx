"use client";

/**
 * Workspace -> Updates: online file auto-update.
 *
 * Upload an EXE / DLL / any loader file for the active application; every
 * upload appears in the file list with a one-click "Copy link" button.
 * Loaders download the file straight from that link — no version numbers,
 * no manifest to configure.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Copy,
  FileUp,
  Loader2,
  RefreshCw,
  Trash2,
  UploadCloud,
} from "lucide-react";
import {
  deleteRelease,
  listApplications,
  listReleases,
  uploadRelease,
  type Application,
  type ReleaseRecord,
} from "@/lib/api";
import { cn, copyToClipboard, formatDate } from "@/lib/utils";
import { useToast } from "@/components/Toast";

const MAX_UPLOAD_BYTES = 200 * 1024 * 1024;
const ALLOWED_EXT = [".exe", ".dll", ".bin", ".dat", ".zip", ".pak", ".resources", ".pyd", ".so"];

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(unit === 0 ? 0 : 1)} ${units[unit]}`;
}

export function UpdatesPanel({ activeApplicationId }: { activeApplicationId?: string | null }) {
  const { success, error: toastError } = useToast();
  const [apps, setApps] = useState<Application[]>([]);
  const [selectedAppId, setSelectedAppId] = useState<string | null>(activeApplicationId ?? null);
  const [releases, setReleases] = useState<ReleaseRecord[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (activeApplicationId) setSelectedAppId(activeApplicationId);
  }, [activeApplicationId]);

  const loadApps = useCallback(async () => {
    try {
      const data = await listApplications();
      setApps(data);
      setSelectedAppId((current) => {
        if (current && data.some((app) => app.app_id === current)) return current;
        return data[0]?.app_id ?? null;
      });
    } catch (err) {
      toastError((err as Error).message || "Could not load applications");
    }
  }, [toastError]);

  useEffect(() => {
    void loadApps();
  }, [loadApps]);

  const loadReleases = useCallback(async () => {
    if (!selectedAppId) {
      setReleases([]);
      setLoading(false);
      return;
    }
    try {
      setReleases(await listReleases(selectedAppId));
    } catch (err) {
      toastError((err as Error).message || "Could not load files");
    } finally {
      setLoading(false);
    }
  }, [selectedAppId, toastError]);

  useEffect(() => {
    setLoading(true);
    setReleases([]);
    void loadReleases();
  }, [loadReleases]);

  const refreshAll = useCallback(async () => {
    setRefreshing(true);
    try {
      await Promise.all([loadApps(), loadReleases()]);
    } finally {
      setRefreshing(false);
    }
  }, [loadApps, loadReleases]);

  const pickFile = useCallback(
    (candidate: File | null) => {
      if (!candidate) return;
      const lowered = candidate.name.toLowerCase();
      if (!ALLOWED_EXT.some((ext) => lowered.endsWith(ext))) {
        toastError(`Unsupported file type. Allowed: ${ALLOWED_EXT.join(", ")}`);
        return;
      }
      if (candidate.size > MAX_UPLOAD_BYTES) {
        toastError(`File is too large (max ${formatBytes(MAX_UPLOAD_BYTES)})`);
        return;
      }
      if (candidate.size === 0) {
        toastError("File is empty");
        return;
      }
      setFile(candidate);
    },
    [toastError],
  );

  const handleUpload = useCallback(async () => {
    if (!selectedAppId || !file || uploading) return;
    setUploading(true);
    try {
      const created = await uploadRelease(selectedAppId, { file });
      success(`${created.file_name} uploaded (${formatBytes(created.size_bytes)})`);
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      await loadReleases();
    } catch (err) {
      toastError((err as Error).message || "Upload failed");
    } finally {
      setUploading(false);
    }
  }, [selectedAppId, file, uploading, success, toastError, loadReleases]);

  const handleDelete = useCallback(
    async (release: ReleaseRecord) => {
      setBusyId(release.id);
      try {
        await deleteRelease(release.id);
        success(`${release.file_name} deleted`);
        await loadReleases();
      } catch (err) {
        toastError((err as Error).message || "Could not delete file");
      } finally {
        setBusyId(null);
      }
    },
    [loadReleases, success, toastError],
  );

  const handleCopy = useCallback(
    async (release: ReleaseRecord) => {
      if (!release.download_url) return;
      const ok = await copyToClipboard(release.download_url);
      if (ok) {
        setCopiedId(release.id);
        success(`${release.file_name} link copied`);
        window.setTimeout(() => setCopiedId((current) => (current === release.id ? null : current)), 1800);
      } else {
        toastError("Could not copy — select and copy manually");
      }
    },
    [success, toastError],
  );

  return (
    <section className="flex flex-col gap-5">
      {/* header */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-brand-2/30 bg-brand-2/12">
              <UploadCloud className="h-4.5 w-4.5 text-brand-fg" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-ink-strong">Updates</h2>
              <p className="mt-0.5 text-xs text-ink-3">
                Upload an EXE / DLL — copy the link and paste it into your loader.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <label className="sr-only" htmlFor="updates-app-select">
              Application
            </label>
            <select
              id="updates-app-select"
              value={selectedAppId ?? ""}
              onChange={(event) => setSelectedAppId(event.target.value || null)}
              className="rounded-lg border border-line-strong bg-wash px-3 py-1.5 text-xs text-ink-strong outline-none focus:border-brand-2/50"
            >
              {apps.length === 0 && <option value="">No applications</option>}
              {apps.map((app) => (
                <option key={app.app_id} value={app.app_id}>
                  {app.name}
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={() => void refreshAll()}
              disabled={refreshing}
              className="inline-flex items-center gap-1.5 rounded-full border border-line bg-wash px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.16em] text-ink-3 transition hover:border-brand-2/40 hover:text-brand-fg disabled:opacity-60"
            >
              <RefreshCw className={cn("h-3 w-3", refreshing && "animate-spin")} />
              {refreshing ? "Refreshing" : "Refresh"}
            </button>
          </div>
        </div>
      </div>

      {/* upload */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setDragOver(true);
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragOver(false);
            pickFile(event.dataTransfer.files?.[0] ?? null);
          }}
          onClick={() => fileInputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(event) => {
            if (event.key === "Enter" || event.key === " ") fileInputRef.current?.click();
          }}
          className={cn(
            "flex cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border border-dashed px-4 py-7 text-center transition",
            dragOver ? "border-brand-2/70 bg-brand-2/10" : "border-line-strong bg-wash hover:border-brand-2/40",
          )}
        >
          <input
            ref={fileInputRef}
            type="file"
            className="hidden"
            accept={ALLOWED_EXT.join(",")}
            onChange={(event) => pickFile(event.target.files?.[0] ?? null)}
          />
          <FileUp className="h-6 w-6 text-ink-3" />
          {file ? (
            <div className="text-xs text-ink-strong">
              <span className="font-semibold">{file.name}</span>{" "}
              <span className="text-ink-4">· {formatBytes(file.size)}</span>
            </div>
          ) : (
            <>
              <div className="text-xs font-medium text-ink-strong">
                Drag &amp; drop an EXE / DLL here, or click to choose
              </div>
              <div className="text-[10px] text-ink-4">
                {ALLOWED_EXT.join("  ")} · max {formatBytes(MAX_UPLOAD_BYTES)}
              </div>
            </>
          )}
        </div>

        <div className="mt-4 flex justify-end">
          <button
            type="button"
            onClick={() => void handleUpload()}
            disabled={!selectedAppId || !file || uploading}
            className="inline-flex items-center justify-center gap-2 rounded-lg border border-brand-2/40 bg-brand-2/15 px-4 py-2 text-xs font-semibold text-brand-fg transition hover:bg-brand-2/25 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {uploading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <UploadCloud className="h-3.5 w-3.5" />}
            {uploading ? "Uploading…" : "Upload"}
          </button>
        </div>
      </div>

      {/* file list */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div className="mb-3 flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-ink-strong">Files</h3>
          <span className="text-[10px] uppercase tracking-[0.16em] text-ink-4">
            {releases.length} file{releases.length === 1 ? "" : "s"}
          </span>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 text-xs text-ink-4">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading files…
          </div>
        ) : releases.length === 0 ? (
          <p className="text-xs text-ink-4">No files uploaded yet. Upload an EXE or DLL above.</p>
        ) : (
          <div className="flex flex-col gap-2">
            {releases.map((release) => {
              const busy = busyId === release.id;
              const copied = copiedId === release.id;
              return (
                <div
                  key={release.id}
                  className="flex flex-col gap-2 rounded-xl border border-line bg-wash px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-xs font-semibold text-ink-strong">{release.file_name}</div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-ink-4">
                      <span>{formatBytes(release.size_bytes)}</span>
                      <span>{release.created_at ? formatDate(release.created_at) : ""}</span>
                      <span>
                        {release.download_count} download{release.download_count === 1 ? "" : "s"}
                      </span>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => void handleCopy(release)}
                      title={release.download_url ?? ""}
                      className={cn(
                        "inline-flex items-center gap-1 rounded-md border px-2.5 py-1 text-[10px] font-semibold transition",
                        copied
                          ? "border-emerald-2/40 bg-emerald-2/10 text-emerald-fg"
                          : "border-brand-2/40 bg-brand-2/15 text-brand-fg hover:bg-brand-2/25",
                      )}
                    >
                      <Copy className="h-3 w-3" />
                      {copied ? "Copied" : "Copy link"}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDelete(release)}
                      title="Delete file"
                      className="inline-flex items-center gap-1 rounded-md border border-line-strong bg-wash px-2 py-1 text-[10px] font-semibold text-ink-3 transition hover:border-red-400/50 hover:text-red-fg disabled:opacity-50"
                    >
                      {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Trash2 className="h-3 w-3" />}
                      Delete
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
}
