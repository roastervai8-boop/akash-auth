"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Check,
  Copy,
  KeyRound,
  Loader2,
  LogOut,
  Package,
  ShieldCheck,
  Sparkles,
  User,
} from "lucide-react";
import {
  clearResellerToken,
  getLoginChallenge,
  getResellerToken,
  resellerCreateKeys,
  resellerListKeys,
  resellerLoginWithKey,
  resellerLogout,
  resellerSessionCheck,
  type ApiError,
  type KeyRecord,
  type ResellerSession,
} from "@/lib/api";
import { cn, copyToClipboard, formatDate } from "@/lib/utils";
import { KeyChips } from "@/components/KeyChips";
import { ToastProvider, useToast } from "@/components/Toast";
import { SITE_VERSION_LABEL } from "@/lib/site-version";

/**
 * Reseller console — a standalone route, NOT a dashboard tab.
 *
 * Zero-trust, same as the admin panel: a stored token is never trusted.
 * Boot asks the server (`GET /api/reseller/me`) to vouch for it; only a
 * live reseller session unlocks the minting UI. The token lives in its own
 * sessionStorage bucket, so an admin session and a reseller session can
 * never overwrite each other.
 */
function ResellerConsole() {
  const { success, error: toastError } = useToast();
  const [ready, setReady] = useState(false);
  const [session, setSession] = useState<ResellerSession | null>(null);
  const [activeAppId, setActiveAppId] = useState("");
  const [loginKey, setLoginKey] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [count, setCount] = useState(1);
  const [duration, setDuration] = useState<"1d" | "7d" | "30d" | "90d" | "365d" | "lifetime">(
    "30d",
  );
  const [deviceLimit, setDeviceLimit] = useState(1);
  const [labelPrefix, setLabelPrefix] = useState("");
  const [minting, setMinting] = useState(false);
  const [keys, setKeys] = useState<KeyRecord[]>([]);
  const [keysLoading, setKeysLoading] = useState(false);
  /** Just-minted keys, highlighted until the next refresh. */
  const [freshKeys, setFreshKeys] = useState<string[]>([]);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const loadKeys = useCallback(async () => {
    setKeysLoading(true);
    try {
      const rows = await resellerListKeys();
      setKeys(rows);
    } catch (err) {
      toastError((err as ApiError).message || "Could not load keys");
    } finally {
      setKeysLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Boot: server-side vouching. The browser never decides this alone.
  useEffect(() => {
    let alive = true;
    const boot = async () => {
      if (getResellerToken()) {
        try {
          const me = await resellerSessionCheck();
          if (!alive) return;
          setSession(me);
          setActiveAppId((current) => current || me.applications?.[0]?.app_id || me.application.app_id);
          await loadKeys();
        } catch {
          clearResellerToken();
        }
      }
      if (alive) setReady(true);
    };
    void boot();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleLogin = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const challenge = await getLoginChallenge();
      await resellerLoginWithKey(loginKey.trim(), challenge);
      const me = await resellerSessionCheck();
      setSession(me);
      setActiveAppId(me.applications?.[0]?.app_id || me.application.app_id);
      setLoginKey("");
      await loadKeys();
      success(`Welcome, ${me.username}`);
    } catch (err) {
      const message = (err as ApiError).message || "Login failed";
      setError(message);
      toastError(message);
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = async () => {
    await resellerLogout();
    setSession(null);
    setKeys([]);
    setFreshKeys([]);
    setLoginKey("");
    setError(null);
  };

  const handleMint = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setMinting(true);
    try {
      const result = await resellerCreateKeys({
        application_id: activeAppId || null,
        count,
        duration,
        device_limit: deviceLimit,
        label_prefix: labelPrefix.trim() || null,
      });
      setFreshKeys(result.keys.map((key) => key.key_string));
      success(`Minted ${result.count} key${result.count === 1 ? "" : "s"}`);
      await Promise.all([loadKeys(), refreshSession()]);
    } catch (err) {
      toastError((err as ApiError).message || "Could not mint keys");
    } finally {
      setMinting(false);
    }
  };

  const refreshSession = async () => {
    try {
      setSession(await resellerSessionCheck());
    } catch {
      // A dead session is handled by the 401 path; nothing to do here.
    }
  };

  const copy = async (value: string, id: string) => {
    const ok = await copyToClipboard(value);
    if (ok) {
      setCopiedId(id);
      success("Copied");
      window.setTimeout(() => setCopiedId(null), 1500);
    } else {
      toastError("Clipboard blocked by the browser");
    }
  };

  const copyAll = async () => {
    const ok = await copyToClipboard(keys.map((key) => key.key_string).join("\n"));
    if (ok) success(`Copied ${keys.length} keys`);
    else toastError("Clipboard blocked by the browser");
  };

  if (!ready) {
    return (
      <div className="flex min-h-[50vh] items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-brand" />
      </div>
    );
  }

  // ── Login screen ─────────────────────────────────────────────────────
  if (!session) {
    return (
      <div className="relative mx-auto flex min-h-[calc(100vh-11rem)] max-w-5xl items-center justify-center overflow-hidden px-4 py-12 sm:px-6">
        <div className="orb left-[6%] top-[14%] h-56 w-56 bg-brand-2/40" aria-hidden="true" />
        <div
          className="orb bottom-[12%] right-[8%] h-64 w-64 bg-blue-2/30"
          style={{ animationDelay: "3s" }}
          aria-hidden="true"
        />

        <div className="glass animate-fade-in-up relative w-full max-w-md overflow-hidden rounded-2xl p-8">
          <div className="orb -right-16 -top-16 h-44 w-44 bg-brand-2/30" aria-hidden="true" />

          <div className="relative mb-6 grid grid-cols-2 gap-1.5 rounded-xl border border-line-strong bg-wash p-1">
            <Link
              href="/"
              className="flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium text-ink-3 transition hover:bg-wash-3 hover:text-ink-strong"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Admin Login
            </Link>
            <span className="flex items-center justify-center gap-1.5 rounded-lg bg-brand-strong px-3 py-2 text-xs font-semibold text-white shadow-sm">
              <KeyRound className="h-3.5 w-3.5" />
              Reseller Login
            </span>
          </div>

          <div className="relative mb-7 text-center">
            <div className="logo-tile relative mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl">
              <KeyRound className="h-7 w-7 text-white" />
            </div>
            <h1 className="text-2xl font-bold tracking-tight text-ink-strong">Reseller Sign In</h1>
            <p className="mt-1.5 text-sm text-ink-3">
              Sell keys for your assigned application.{" "}
              <span className="font-mono text-[11px] text-ink-4">
                {SITE_VERSION_LABEL}
              </span>
            </p>
          </div>

          <form onSubmit={handleLogin} className="relative space-y-4">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-ink-2">
                Reseller Login Key
              </label>
              <div className="relative">
                <KeyRound className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-4" />
                <input
                  className="input-field pl-9 font-mono uppercase tracking-wider"
                  value={loginKey}
                  onChange={(event) => setLoginKey(event.target.value)}
                  placeholder="RSL-XXXXXX-XXXXXX-XXXXXX"
                  autoComplete="off"
                  spellCheck={false}
                  required
                />
              </div>
              <p className="mt-1.5 text-[11px] text-ink-4">
                Single-PC locked: your key binds to this PC on first sign in.
              </p>
            </div>

            {error && (
              <div className="rounded-lg border border-red-2/25 bg-red-2/10 px-3 py-2 text-sm text-red-fg">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="btn-primary flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-semibold"
            >
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <KeyRound className="h-4 w-4" />
              )}
              {loading ? "Verifying…" : "Sign in with Key"}
            </button>

            <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-ink-5">
              <ShieldCheck className="h-3 w-3" />
              Signed challenge · 1-PC locked · scoped to one application
            </div>
          </form>
        </div>
      </div>
    );
  }

  // ── Console ──────────────────────────────────────────────────────────
  return (
    <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6 lg:px-8">
      {/* Header */}
      <div className="glass mb-5 rounded-2xl p-6">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <div className="logo-tile flex h-10 w-10 items-center justify-center rounded-xl">
                <KeyRound className="h-5 w-5 text-white" />
              </div>
              <div>
                <h1 className="text-lg font-bold text-ink-strong">
                  {session.application.name}
                </h1>
                <p className="font-mono text-xs text-ink-3">
                  {session.username} · {(session.applications || []).map((a) => a.app_id).join(" · ") || session.application.app_id}
                </p>
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void handleLogout()}
            className="btn-secondary inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-xs"
          >
            <LogOut className="h-3.5 w-3.5" /> Sign out
          </button>
        </div>

        <div className="mt-4 grid grid-cols-4 gap-2 rounded-xl border border-line-soft bg-well px-3 py-2.5 text-center">
          <div>
            <div className="text-sm font-semibold text-ink-strong">{session.total_keys}</div>
            <div className="text-[10px] text-ink-4">Keys minted</div>
          </div>
          <div>
            <div className="text-sm font-semibold text-emerald-fg">{session.active_keys}</div>
            <div className="text-[10px] text-ink-4">Active</div>
          </div>
          <div>
            <div className="text-sm font-semibold text-brand-fg">
              {session.unlimited_keys}
            </div>
            <div className="text-[10px] text-ink-4">Unlimited</div>
          </div>
          <div>
            <div className="text-sm font-semibold text-cyan-fg">
              {session.max_keys !== null ? `${session.remaining_keys ?? 0}/${session.max_keys}` : "∞"}
            </div>
            <div className="text-[10px] text-ink-4">Key quota</div>
          </div>
        </div>
      </div>

      {/* Mint form */}
      <form onSubmit={handleMint} className="glass mb-5 rounded-2xl p-6">
        <div className="mb-4 flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-brand-fg" />
          <h2 className="text-sm font-semibold text-ink-strong">Generate keys</h2>
          <span className="text-[11px] text-ink-4">
            — {session.applications?.length || 1} permitted app
            {(session.applications?.length || 1) === 1 ? "" : "s"}
          </span>
        </div>

        {(session.applications?.length || 0) > 1 && (
          <div className="mb-4">
            <label className="mb-1.5 block text-[11px] font-medium text-ink-3">
              Application
            </label>
            <select
              className="input-field text-xs"
              value={activeAppId}
              onChange={(event) => setActiveAppId(event.target.value)}
            >
              {session.applications.map((app) => (
                <option key={app.app_id} value={app.app_id}>
                  {app.name} ({app.app_id})
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-4">
          <div>
            <label className="mb-1.5 block text-[11px] font-medium text-ink-3">Count</label>
            <input
              type="number"
              className="input-field text-xs"
              min={1}
              max={25}
              value={count}
              onChange={(event) => setCount(Math.max(1, Math.min(25, Number(event.target.value) || 1)))}
              required
            />
          </div>
          <div>
            <label className="mb-1.5 block text-[11px] font-medium text-ink-3">
              Duration
            </label>
            <select
              className="input-field text-xs"
              value={duration}
              onChange={(event) => setDuration(event.target.value as typeof duration)}
            >
              <option value="1d">1 day</option>
              <option value="7d">7 days</option>
              <option value="30d">30 days</option>
              <option value="90d">90 days</option>
              <option value="365d">365 days</option>
              <option value="lifetime">Lifetime</option>
            </select>
          </div>
          <div>
            <label className="mb-1.5 block text-[11px] font-medium text-ink-3">
              Device limit
            </label>
            <input
              type="number"
              className="input-field text-xs"
              min={0}
              max={10000}
              value={deviceLimit}
              onChange={(event) =>
                setDeviceLimit(Math.max(0, Math.min(10000, Number(event.target.value) || 0)))
              }
            />
          </div>
          <div>
            <label className="mb-1.5 block text-[11px] font-medium text-ink-3">
              Label prefix
            </label>
            <input
              className="input-field text-xs"
              placeholder="customer name"
              value={labelPrefix}
              onChange={(event) => setLabelPrefix(event.target.value)}
              maxLength={100}
            />
          </div>
        </div>

        <button
          type="submit"
          disabled={minting}
          className="btn-primary mt-4 inline-flex items-center gap-2 rounded-xl px-5 py-2.5 text-sm font-semibold"
        >
          {minting ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <KeyRound className="h-4 w-4" />
          )}
          {minting ? "Minting…" : `Generate ${count} key${count === 1 ? "" : "s"}`}
        </button>
        <p className="mt-2 text-[11px] text-ink-4">
          0 = unlimited devices (multi-PC). Every key is signed server-side; you cannot mint for
          another application.
        </p>
      </form>

      {/* Key list */}
      <div className="glass rounded-2xl p-6">
        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            <Package className="h-4 w-4 text-brand-fg" />
            <h2 className="text-sm font-semibold text-ink-strong">Your keys</h2>
            <span className="text-[11px] text-ink-4">({keys.length})</span>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void loadKeys()}
              className="btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
            >
              <Loader2
                className={cn("h-3.5 w-3.5", keysLoading && "animate-spin")}
              />
              Refresh
            </button>
            {keys.length > 0 && (
              <button
                type="button"
                onClick={() => void copyAll()}
                className="btn-secondary inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs"
              >
                <Copy className="h-3.5 w-3.5" /> Copy all
              </button>
            )}
          </div>
        </div>

        {keysLoading && keys.length === 0 ? (
          <div className="flex items-center gap-2 text-sm text-ink-3">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading keys...
          </div>
        ) : keys.length === 0 ? (
          <div className="rounded-xl border border-dashed border-line-strong px-4 py-8 text-center text-xs text-ink-4">
            No keys yet. Generate your first batch above.
          </div>
        ) : (
          <div className="space-y-2">
            {keys.map((key) => {
              const isFresh = freshKeys.includes(key.key_string);
              return (
                <div
                  key={key.id}
                  className={cn(
                    "flex flex-col gap-2 rounded-xl border px-4 py-3 sm:flex-row sm:items-center sm:justify-between",
                    isFresh
                      ? "border-emerald-2/40 bg-emerald-2/[0.08]"
                      : "border-line bg-well",
                  )}
                >
                  <div className="flex flex-wrap items-center gap-3">
                    <KeyChips value={key.key_string} />
                    {key.label && (
                      <span className="rounded-full border border-line-strong bg-wash px-2 py-0.5 text-[10px] text-ink-3">
                        {key.label}
                      </span>
                    )}
                    <span
                      className={cn(
                        "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase",
                        key.status === "active"
                          ? "border-emerald-2/30 bg-emerald-2/10 text-emerald-fg"
                          : "border-red-2/30 bg-red-2/10 text-red-fg",
                      )}
                    >
                      {key.status}
                    </span>
                    <span className="text-[11px] text-ink-4">
                      {key.device_limit === 0 ? "∞ devices" : `${key.device_limit} device`}
                      {key.expires_at ? ` · till ${formatDate(key.expires_at)}` : " · lifetime"}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => void copy(key.key_string, key.id)}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-line-strong bg-wash px-3 py-1.5 text-[11px] text-ink-2 transition hover:border-brand-2/40 hover:text-brand-fg"
                  >
                    {copiedId === key.id ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-fg" /> Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5" /> Copy
                      </>
                    )}
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

export default function ResellerPage() {
  return (
    <ToastProvider>
      <ResellerConsole />
    </ToastProvider>
  );
}
