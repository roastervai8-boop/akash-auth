"use client";

/**
 * Workspace -> Updates: online file auto-update.
 *
 * Upload an EXE / DLL / any loader file for the active application; every
 * upload appears in the file list with a one-click "Copy link" button.
 * Loaders download the file straight from that link — no version numbers,
 * no manifest to configure.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Copy,
  FileUp,
  Link2,
  Loader2,
  RefreshCw,
  Save,
  ShieldCheck,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import {
  deleteRelease,
  getLoaderLink,
  listApplications,
  listReleases,
  setLoaderLink as saveLoaderLink,
  uploadRelease,
  type Application,
  type LoaderLinkRecord,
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

  // Global loader link — the one file every application starts through.
  const [loader, setLoader] = useState<LoaderLinkRecord | null>(null);
  const [loaderInput, setLoaderInput] = useState("");
  const [loaderLoading, setLoaderLoading] = useState(true);
  const [loaderSaving, setLoaderSaving] = useState(false);
  const [loaderError, setLoaderError] = useState<string | null>(null);
  const [loaderCopied, setLoaderCopied] = useState(false);

  useEffect(() => {
    if (activeApplicationId) setSelectedAppId(activeApplicationId);
  }, [activeApplicationId]);

  const loadLoaderLink = useCallback(async () => {
    try {
      const data = await getLoaderLink();
      setLoader(data);
      setLoaderInput(data.link ?? "");
    } catch (err) {
      toastError((err as Error).message || "Could not load the global loader link");
    } finally {
      setLoaderLoading(false);
    }
  }, [toastError]);

  useEffect(() => {
    void loadLoaderLink();
  }, [loadLoaderLink]);

  const handleSaveLoader = useCallback(async () => {
    const trimmed = loaderInput.trim();
    if (loaderSaving) return;
    if (trimmed && !/^https?:\/\//i.test(trimmed)) {
      setLoaderError("Link must start with http:// or https://");
      return;
    }
    setLoaderSaving(true);
    setLoaderError(null);
    try {
      const saved = await saveLoaderLink(trimmed || null);
      setLoader(saved);
      setLoaderInput(saved.link ?? "");
      success(saved.link ? "Global loader link saved" : "Global loader link cleared");
    } catch (err) {
      const message = (err as Error).message || "Could not save the global loader link";
      setLoaderError(message);
      toastError(message);
    } finally {
      setLoaderSaving(false);
    }
  }, [loaderInput, loaderSaving, success, toastError]);

  const handleClearLoader = useCallback(async () => {
    if (loaderSaving) return;
    setLoaderSaving(true);
    setLoaderError(null);
    try {
      const saved = await saveLoaderLink(null);
      setLoader(saved);
      setLoaderInput("");
      success("Global loader link cleared");
    } catch (err) {
      const message = (err as Error).message || "Could not clear the global loader link";
      setLoaderError(message);
      toastError(message);
    } finally {
      setLoaderSaving(false);
    }
  }, [loaderSaving, success, toastError]);

  const handleCopyLoader = useCallback(async () => {
    const link = loader?.link;
    if (!link) return;
    const ok = await copyToClipboard(link);
    if (ok) {
      setLoaderCopied(true);
      success("Global loader link copied");
      window.setTimeout(() => setLoaderCopied(false), 1800);
    } else {
      toastError("Could not copy — select and copy manually");
    }
  }, [loader?.link, success, toastError]);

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
      await Promise.all([loadApps(), loadReleases(), loadLoaderLink()]);
    } finally {
      setRefreshing(false);
    }
  }, [loadApps, loadReleases, loadLoaderLink]);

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
      await Promise.all([loadReleases(), loadLoaderLink()]);
    } catch (err) {
      toastError((err as Error).message || "Upload failed");
    } finally {
      setUploading(false);
    }
  }, [selectedAppId, file, uploading, success, toastError, loadReleases, loadLoaderLink]);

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
      {/* global loader link */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex items-start gap-3.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-brand-2/30 bg-brand-2/12">
              <Link2 className="h-4.5 w-4.5 text-brand-fg" />
            </div>
            <div>
              <h3 className="flex flex-wrap items-center gap-2 text-sm font-semibold text-ink-strong">
                Global loader link
                {loader?.link && (
                  <span
                    className={cn(
                      "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold",
                      loader.is_published === false
                        ? "border-amber-400/40 bg-amber-400/10 text-amber-600"
                        : "border-emerald-2/40 bg-emerald-2/10 text-emerald-fg",
                    )}
                  >
                    <ShieldCheck className="h-3 w-3" />
                    {loader.is_published === false ? "Unpublished" : "Active"}
                  </span>
                )}
              </h3>
              <p className="mt-1 max-w-2xl text-xs leading-relaxed text-ink-3">
                Every application — existing and future — starts through this one file. After the license check the
                loader shows a loading screen, downloads this file (SHA-256 verified) and then runs the real app.
                Uploading a new file automatically becomes the global link.
              </p>
            </div>
          </div>

          {loader?.app_count != null && (
            <div className="shrink-0 rounded-xl border border-line bg-wash px-3.5 py-2 text-center">
              <div className="text-base font-semibold text-ink-strong">{loader.app_count}</div>
              <div className="text-[10px] uppercase tracking-[0.14em] text-ink-4">
                app{loader.app_count === 1 ? "" : "s"}
              </div>
            </div>
          )}
        </div>

        {loaderLoading ? (
          <div className="mt-4 flex items-center gap-2 text-xs text-ink-4">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading loader link…
          </div>
        ) : (
          <>
            <div className="mt-4 flex flex-col gap-2.5 sm:flex-row sm:items-center">
              <label className="sr-only" htmlFor="updates-loader-link">
                Global loader link
              </label>
              <input
                id="updates-loader-link"
                type="url"
                value={loaderInput}
                onChange={(event) => {
                  setLoaderInput(event.target.value);
                  if (loaderError) setLoaderError(null);
                }}
                placeholder="https://your-api.onrender.com/api/sdk/updates/…/download"
                spellCheck={false}
                className="w-full flex-1 rounded-lg border border-line-strong bg-wash px-3 py-2 text-xs text-ink-strong outline-none placeholder:text-ink-4 focus:border-brand-2/50"
              />
              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() => void handleSaveLoader()}
                  disabled={loaderSaving || loaderInput.trim() === (loader?.link ?? "")}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-brand-2/40 bg-brand-2/15 px-3.5 py-2 text-xs font-semibold text-brand-fg transition hover:bg-brand-2/25 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {loaderSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => void handleCopyLoader()}
                  disabled={!loader?.link}
                  title={loader?.link ?? ""}
                  className={cn(
                    "inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition disabled:cursor-not-allowed disabled:opacity-50",
                    loaderCopied
                      ? "border-emerald-2/40 bg-emerald-2/10 text-emerald-fg"
                      : "border-line-strong bg-wash text-ink-3 hover:border-brand-2/40 hover:text-brand-fg",
                  )}
                >
                  <Copy className="h-3.5 w-3.5" />
                  {loaderCopied ? "Copied" : "Copy"}
                </button>
                <button
                  type="button"
                  onClick={() => void handleClearLoader()}
                  disabled={loaderSaving || !loader?.link}
                  title="Clear the global loader link"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line-strong bg-wash px-3 py-2 text-xs font-semibold text-ink-3 transition hover:border-red-400/50 hover:text-red-fg disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <X className="h-3.5 w-3.5" />
                  Clear
                </button>
              </div>
            </div>

            {loaderError && (
              <p className="mt-2 text-[11px] font-medium text-red-fg">{loaderError}</p>
            )}

            {loader?.link ? (
              <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-xl border border-line bg-wash px-3.5 py-2.5 text-[10px] text-ink-4">
                <span className="inline-flex items-center gap-1 font-semibold text-ink-3">
                  <Link2 className="h-3 w-3" />
                  {loader.file_name ?? "Loader file"}
                </span>
                {loader.version && <span>v{loader.version}</span>}
                {loader.size_bytes != null && <span>{formatBytes(loader.size_bytes)}</span>}
                {loader.sha256 && (
                  <span className="font-mono" title={loader.sha256}>
                    sha256 {loader.sha256.slice(0, 12)}…
                  </span>
                )}
                {loader.updated_at && <span>updated {formatDate(loader.updated_at)}</span>}
                <code className="w-full break-all font-mono text-[10px] text-ink-3">{loader.link}</code>
              </div>
            ) : (
              <p className="mt-3 text-[11px] text-ink-4">
                No global loader link set yet. Paste a download link above, or upload the loader file under a
                workspace — it is remembered automatically.
              </p>
            )}
          </>
        )}
      </div>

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
