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
  resellerLogin,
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
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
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
      await resellerLogin(username.trim().toLowerCase(), password, challenge);
      const me = await resellerSessionCheck();
      setSession(me);
      setPassword("");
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
    setUsername("");
    setPassword("");
    setError(null);
  };

  const handleMint = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setMinting(true);
    try {
      const result = await resellerCreateKeys({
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
        <Loader2 className="h-6 w-6 animate-spin text-violet-400" />
      </div>
    );
  }

  // ── Login screen ─────────────────────────────────────────────────────
  if (!session) {
    return (
      <div className="relative mx-auto flex min-h-[calc(100vh-11rem)] max-w-5xl items-center justify-center overflow-hidden px-4 py-12 sm:px-6">
        <div className="orb left-[6%] top-[14%] h-56 w-56 bg-violet-600/40" aria-hidden="true" />
        <div
          className="orb bottom-[12%] right-[8%] h-64 w-64 bg-blue-600/30"
          style={{ animationDelay: "3s" }}
          aria-hidden="true"
        />

        <div className="glass animate-fade-in-up relative w-full max-w-md overflow-hidden rounded-2xl p-8">
          <div className="orb -right-16 -top-16 h-44 w-44 bg-violet-600/30" aria-hidden="true" />

          <div className="relative mb-6 grid grid-cols-2 gap-1.5 rounded-xl border border-white/10 bg-white/[0.03] p-1">
            <Link
              href="/"
              className="flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium text-slate-400 transition hover:bg-white/[0.05] hover:text-white"
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              Admin Login
            </Link>
            <span className="flex items-center justify-center gap-1.5 rounded-lg bg-violet-600/90 px-3 py-2 text-xs font-semibold text-white shadow-sm">
              <KeyRound className="h-3.5 w-3.5" />
              Reseller Login
            </span>
          </div>

          <div className="relative mb-7 text-center">
            <div className="logo-tile relative mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl">
              <KeyRound className="h-7 w-7 text-white" />
            </div>
            <h1 className="text-2xl font-bold tracking-tight text-white">Reseller Sign In</h1>
            <p className="mt-1.5 text-sm text-slate-400">
              Sell keys for your assigned application.{" "}
              <span className="font-mono text-[11px] text-slate-500">
                {SITE_VERSION_LABEL}
              </span>
            </p>
          </div>

          <form onSubmit={handleLogin} className="relative space-y-4">
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Username</label>
              <div className="relative">
                <User className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                <input
                  className="input-field pl-9"
                  value={username}
                  onChange={(event) => setUsername(event.target.value)}
                  placeholder="seller01"
                  autoComplete="username"
                  required
                />
              </div>
            </div>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-slate-300">Password</label>
              <div className="relative">
                <ShieldCheck className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                <input
                  type="password"
                  className="input-field pl-9"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="••••••••"
                  autoComplete="current-password"
                  required
                />
              </div>
            </div>

            {error && (
              <div className="rounded-lg border border-red-500/25 bg-red-500/10 px-3 py-2 text-sm text-red-300">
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
              {loading ? "Verifying…" : "Sign in"}
            </button>

            <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-slate-600">
              <ShieldCheck className="h-3 w-3" />
              Signed challenge · scoped to one application · zero client-side secrets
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
                <h1 className="text-lg font-bold text-white">
                  {session.application.name}
                </h1>
                <p className="font-mono text-xs text-slate-400">
                  {session.username} · v{session.application.version}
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

        <div className="mt-4 grid grid-cols-3 gap-2 rounded-xl border border-white/5 bg-black/25 px-3 py-2.5 text-center">
          <div>
            <div className="text-sm font-semibold text-white">{session.total_keys}</div>
            <div className="text-[10px] text-slate-500">Keys minted</div>
          </div>
          <div>
            <div className="text-sm font-semibold text-emerald-300">{session.active_keys}</div>
            <div className="text-[10px] text-slate-500">Active</div>
          </div>
          <div>
            <div className="text-sm font-semibold text-violet-200">
              {session.unlimited_keys}
            </div>
            <div className="text-[10px] text-slate-500">Unlimited</div>
          </div>
        </div>
      </div>

      {/* Mint form */}
      <form onSubmit={handleMint} className="glass mb-5 rounded-2xl p-6">
        <div className="mb-4 flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-violet-300" />
          <h2 className="text-sm font-semibold text-white">Generate keys</h2>
          <span className="text-[11px] text-slate-500">
            — for {session.application.name} only
          </span>
        </div>

        <div className="grid gap-3 sm:grid-cols-4">
          <div>
            <label className="mb-1.5 block text-[11px] font-medium text-slate-400">Count</label>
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
            <label className="mb-1.5 block text-[11px] font-medium text-slate-400">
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
            <label className="mb-1.5 block text-[11px] font-medium text-slate-400">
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
            <label className="mb-1.5 block text-[11px] font-medium text-slate-400">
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
        <p className="mt-2 text-[11px] text-slate-500">
          0 = unlimited devices (multi-PC). Every key is signed server-side; you cannot mint for
          another application.
        </p>
      </form>

      {/* Key list */}
      <div className="glass rounded-2xl p-6">
        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            <Package className="h-4 w-4 text-violet-300" />
            <h2 className="text-sm font-semibold text-white">Your keys</h2>
            <span className="text-[11px] text-slate-500">({keys.length})</span>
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
          <div className="flex items-center gap-2 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading keys...
          </div>
        ) : keys.length === 0 ? (
          <div className="rounded-xl border border-dashed border-white/10 px-4 py-8 text-center text-xs text-slate-500">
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
                      ? "border-emerald-500/40 bg-emerald-500/8"
                      : "border-white/8 bg-black/25",
                  )}
                >
                  <div className="flex flex-wrap items-center gap-3">
                    <KeyChips value={key.key_string} />
                    {key.label && (
                      <span className="rounded-full border border-white/10 bg-white/[0.03] px-2 py-0.5 text-[10px] text-slate-400">
                        {key.label}
                      </span>
                    )}
                    <span
                      className={cn(
                        "rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase",
                        key.status === "active"
                          ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                          : "border-red-500/30 bg-red-500/10 text-red-300",
                      )}
                    >
                      {key.status}
                    </span>
                    <span className="text-[11px] text-slate-500">
                      {key.device_limit === 0 ? "∞ devices" : `${key.device_limit} device`}
                      {key.expires_at ? ` · till ${formatDate(key.expires_at)}` : " · lifetime"}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => void copy(key.key_string, key.id)}
                    className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.03] px-3 py-1.5 text-[11px] text-slate-300 transition hover:border-violet-500/40 hover:text-violet-200"
                  >
                    {copiedId === key.id ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-300" /> Copied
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
