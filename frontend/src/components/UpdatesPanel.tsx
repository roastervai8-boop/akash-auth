"use client";

/**
 * Workspace -> Updates: online file auto-update.
 *
 * Upload an EXE / DLL / any loader file for the active application; the
 * backend stores it with a SHA-256 and serves it to loaders through
 * `GET /api/sdk/updates/manifest?app_id=...`. Loaders (see
 * sdk-examples/csharp/AkashUpdater.cs) poll the manifest, download when the
 * hash differs and replace themselves.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  CheckCircle2,
  CloudUpload,
  Copy,
  Download,
  FileUp,
  Link2,
  Loader2,
  Pin,
  PinOff,
  RefreshCw,
  Trash2,
  UploadCloud,
} from "lucide-react";
import {
  BASE_URL,
  deleteRelease,
  getUpdateManifestPreview,
  listApplications,
  listReleases,
  updateRelease,
  uploadRelease,
  type Application,
  type ReleaseRecord,
  type UpdateManifestPreview,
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

function shortSha(sha: string): string {
  return sha.length > 16 ? `${sha.slice(0, 10)}…${sha.slice(-6)}` : sha;
}

export function UpdatesPanel({ activeApplicationId }: { activeApplicationId?: string | null }) {
  const { success, error: toastError } = useToast();
  const [apps, setApps] = useState<Application[]>([]);
  const [selectedAppId, setSelectedAppId] = useState<string | null>(activeApplicationId ?? null);
  const [releases, setReleases] = useState<ReleaseRecord[]>([]);
  const [preview, setPreview] = useState<UpdateManifestPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);

  const [file, setFile] = useState<File | null>(null);
  const [version, setVersion] = useState("");
  const [notes, setNotes] = useState("");
  const [bumpVersion, setBumpVersion] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const selectedApp = useMemo(
    () => apps.find((app) => app.app_id === selectedAppId) ?? null,
    [apps, selectedAppId],
  );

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
      setPreview(null);
      setLoading(false);
      return;
    }
    try {
      const [list, manifest] = await Promise.all([
        listReleases(selectedAppId),
        getUpdateManifestPreview(selectedAppId),
      ]);
      setReleases(list);
      setPreview(manifest);
    } catch (err) {
      toastError((err as Error).message || "Could not load updates");
    } finally {
      setLoading(false);
    }
  }, [selectedAppId, toastError]);

  useEffect(() => {
    setLoading(true);
    setReleases([]);
    setPreview(null);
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

  const manifestUrl = selectedAppId
    ? `${BASE_URL}/api/sdk/updates/manifest?app_id=${encodeURIComponent(selectedAppId)}`
    : "";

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
      const created = await uploadRelease(selectedAppId, {
        file,
        version: version.trim(),
        notes: notes.trim(),
        bumpAppVersion: bumpVersion,
      });
      success(
        `${created.file_name} v${created.version} uploaded (${formatBytes(created.size_bytes)})` +
          (bumpVersion ? ` — app version is now ${created.version}` : ""),
      );
      setFile(null);
      setNotes("");
      setBumpVersion(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
      await Promise.all([loadReleases(), loadApps()]);
    } catch (err) {
      toastError((err as Error).message || "Upload failed");
    } finally {
      setUploading(false);
    }
  }, [selectedAppId, file, uploading, version, notes, bumpVersion, success, toastError, loadReleases, loadApps]);

  const handleToggle = useCallback(
    async (release: ReleaseRecord, patch: { is_published?: boolean; is_active?: boolean }) => {
      setBusyId(release.id);
      try {
        await updateRelease(release.id, patch);
        await loadReleases();
      } catch (err) {
        toastError((err as Error).message || "Could not update release");
      } finally {
        setBusyId(null);
      }
    },
    [loadReleases, toastError],
  );

  const handleDelete = useCallback(
    async (release: ReleaseRecord) => {
      setBusyId(release.id);
      try {
        await deleteRelease(release.id);
        success(`${release.file_name} v${release.version} deleted`);
        await loadReleases();
      } catch (err) {
        toastError((err as Error).message || "Could not delete release");
      } finally {
        setBusyId(null);
      }
    },
    [loadReleases, success, toastError],
  );

  const copyText = useCallback(
    async (text: string, label: string) => {
      const ok = await copyToClipboard(text);
      if (ok) success(`${label} copied`);
      else toastError("Could not copy — select and copy manually");
    },
    [success, toastError],
  );

  const publishedFiles = preview?.files ?? [];

  return (
    <section className="flex flex-col gap-5">
      {/* header */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3.5">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-brand-2/30 bg-brand-2/12">
              <CloudUpload className="h-4.5 w-4.5 text-brand-fg" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-ink-strong">Online Updates</h2>
              <p className="mt-0.5 text-xs text-ink-3">
                Upload an EXE / DLL — loaders auto-update from the manifest link. No GitHub needed.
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
                  {app.name} · v{app.version}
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

        {selectedApp && (
          <div className="mt-4 flex flex-wrap items-center gap-2 rounded-xl border border-line bg-wash px-3 py-2">
            <Link2 className="h-3.5 w-3.5 shrink-0 text-brand" />
            <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-ink-4">
              Manifest URL
            </span>
            <code className="min-w-0 flex-1 truncate font-mono text-[11px] text-ink-2">
              {manifestUrl}
            </code>
            <button
              type="button"
              onClick={() => void copyText(manifestUrl, "Manifest URL")}
              className="inline-flex shrink-0 items-center gap-1 rounded-md border border-line-strong bg-wash-2 px-2 py-1 text-[10px] font-semibold text-ink-3 transition hover:border-brand-2/40 hover:text-brand-fg"
            >
              <Copy className="h-3 w-3" /> Copy
            </button>
          </div>
        )}
      </div>

      {/* upload card */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div className="mb-3 flex items-center gap-2">
          <UploadCloud className="h-4 w-4 text-brand-fg" />
          <h3 className="text-sm font-semibold text-ink-strong">Upload new file</h3>
        </div>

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
            dragOver
              ? "border-brand-2/70 bg-brand-2/10"
              : "border-line-strong bg-wash hover:border-brand-2/40",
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

        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
          <div>
            <label
              htmlFor="release-version"
              className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.16em] text-ink-4"
            >
              Version
            </label>
            <input
              id="release-version"
              value={version}
              onChange={(event) => setVersion(event.target.value)}
              placeholder={selectedApp ? selectedApp.version : "1.0.0"}
              className="w-full rounded-lg border border-line-strong bg-wash px-3 py-2 font-mono text-xs text-ink-strong outline-none placeholder:text-ink-4 focus:border-brand-2/50"
            />
          </div>
          <div className="md:col-span-2">
            <label
              htmlFor="release-notes"
              className="mb-1 block text-[10px] font-semibold uppercase tracking-[0.16em] text-ink-4"
            >
              Update notes (optional)
            </label>
            <input
              id="release-notes"
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              placeholder="What changed in this build?"
              className="w-full rounded-lg border border-line-strong bg-wash px-3 py-2 text-xs text-ink-strong outline-none placeholder:text-ink-4 focus:border-brand-2/50"
            />
          </div>
        </div>

        <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <label className="inline-flex cursor-pointer items-start gap-2 text-xs text-ink-3">
            <input
              type="checkbox"
              checked={bumpVersion}
              onChange={(event) => setBumpVersion(event.target.checked)}
              className="mt-0.5 accent-[var(--c-brand, #8b5cf6)]"
            />
            <span>
              Also set the app&apos;s required version to this version
              <span className="block text-[10px] text-ink-4">
                Kill-switch bump: old loaders get &quot;new version updated&quot; on the next heartbeat.
              </span>
            </span>
          </label>

          <button
            type="button"
            onClick={() => void handleUpload()}
            disabled={!selectedAppId || !file || uploading}
            className="inline-flex items-center justify-center gap-2 rounded-lg border border-brand-2/40 bg-brand-2/15 px-4 py-2 text-xs font-semibold text-brand-fg transition hover:bg-brand-2/25 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {uploading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <UploadCloud className="h-3.5 w-3.5" />}
            {uploading ? "Uploading…" : "Upload & publish"}
          </button>
        </div>
      </div>

      {/* manifest preview (what loaders see) */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div className="mb-3 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald" />
            <h3 className="text-sm font-semibold text-ink-strong">Live manifest (what loaders see)</h3>
          </div>
          {selectedApp && (
            <span className="font-mono text-[10px] text-ink-4">
              app {selectedApp.app_id} · v{selectedApp.version}
            </span>
          )}
        </div>
        {publishedFiles.length === 0 ? (
          <p className="text-xs text-ink-4">Nothing published yet for this application.</p>
        ) : (
          <div className="flex flex-col gap-2">
            {publishedFiles.map((item) => (
              <div
                key={item.release_id}
                className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-line bg-wash px-3 py-2 text-[11px]"
              >
                <span className="font-semibold text-ink-strong">{item.file_name}</span>
                <span className="font-mono text-ink-4">v{item.version}</span>
                <span className="text-ink-4">· {formatBytes(item.size_bytes)}</span>
                <span className="font-mono text-ink-4">sha256 {shortSha(item.sha256)}</span>
                {item.pinned ? (
                  <span className="rounded-full border border-emerald-2/35 bg-emerald-2/10 px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-emerald-fg">
                    pinned
                  </span>
                ) : (
                  <span className="rounded-full border border-line-strong px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-ink-4">
                    optional
                  </span>
                )}
                <button
                  type="button"
                  onClick={() => void copyText(item.download_url, "Download URL")}
                  className="ml-auto inline-flex items-center gap-1 text-ink-3 transition hover:text-brand-fg"
                >
                  <Copy className="h-3 w-3" /> URL
                </button>
                <a
                  href={item.download_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-ink-3 transition hover:text-brand-fg"
                >
                  <Download className="h-3 w-3" /> Download
                </a>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* history */}
      <div className="glass card-hover reveal overflow-hidden rounded-2xl px-6 py-5">
        <div className="mb-3 flex items-center justify-between gap-3">
          <h3 className="text-sm font-semibold text-ink-strong">All uploads</h3>
          <span className="text-[10px] uppercase tracking-[0.16em] text-ink-4">
            {releases.length} file{releases.length === 1 ? "" : "s"}
          </span>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 text-xs text-ink-4">
            <Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading uploads…
          </div>
        ) : releases.length === 0 ? (
          <p className="text-xs text-ink-4">
            No files uploaded for this application yet. Upload an EXE or DLL above.
          </p>
        ) : (
          <div className="flex flex-col gap-2">
            {releases.map((release) => {
              const busy = busyId === release.id;
              return (
                <div
                  key={release.id}
                  className={cn(
                    "flex flex-col gap-2 rounded-xl border px-4 py-3 sm:flex-row sm:items-center sm:justify-between",
                    release.is_published ? "border-line bg-wash" : "border-line bg-wash opacity-70",
                  )}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                      <span className="truncate text-xs font-semibold text-ink-strong">
                        {release.file_name}
                      </span>
                      <span className="rounded-md border border-line-strong bg-wash-2 px-1.5 py-px font-mono text-[10px] font-semibold text-ink-3">
                        v{release.version}
                      </span>
                      {release.is_published ? (
                        <span className="rounded-full border border-emerald-2/35 bg-emerald-2/10 px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-emerald-fg">
                          published
                        </span>
                      ) : (
                        <span className="rounded-full border border-line-strong px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-ink-4">
                          hidden
                        </span>
                      )}
                      {release.is_active ? (
                        <span className="rounded-full border border-brand-2/35 bg-brand-2/10 px-2 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-brand-fg">
                          pinned
                        </span>
                      ) : null}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 font-mono text-[10px] text-ink-4">
                      <span>{formatBytes(release.size_bytes)}</span>
                      <span>sha256 {shortSha(release.sha256)}</span>
                      <span>{release.download_count} download{release.download_count === 1 ? "" : "s"}</span>
                      <span>{release.created_at ? formatDate(release.created_at) : ""}</span>
                    </div>
                    {release.notes ? (
                      <div className="mt-1 text-[11px] text-ink-3">{release.notes}</div>
                    ) : null}
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleToggle(release, { is_published: !release.is_published })}
                      className="rounded-md border border-line-strong bg-wash px-2 py-1 text-[10px] font-semibold text-ink-3 transition hover:border-brand-2/40 hover:text-brand-fg disabled:opacity-50"
                    >
                      {release.is_published ? "Hide" : "Publish"}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleToggle(release, { is_active: !release.is_active })}
                      title="Pinned files force every loader with a different hash to update"
                      className="inline-flex items-center gap-1 rounded-md border border-line-strong bg-wash px-2 py-1 text-[10px] font-semibold text-ink-3 transition hover:border-brand-2/40 hover:text-brand-fg disabled:opacity-50"
                    >
                      {release.is_active ? <PinOff className="h-3 w-3" /> : <Pin className="h-3 w-3" />}
                      {release.is_active ? "Unpin" : "Pin"}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDelete(release)}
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
