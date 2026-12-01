"use client";

import { useEffect, useState } from "react";
import { Activity, Infinity as InfinityIcon, Loader2, Lock, LogOut, Mail, ShieldCheck } from "lucide-react";
import { clearToken, getToken, login, logoutSession, tokenExpiresAt, UNAUTHORIZED_EVENT, type ApiError } from "@/lib/api";
import { SITE_VERSION_LABEL } from "@/lib/site-version";
import { useToast } from "@/components/Toast";

export function LoginGate({ children }: { children: React.ReactNode }) {
  const { success, error: toastError } = useToast();
  const [ready, setReady] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    // A past-expiry JWT is dead weight: never open a session with it.
    const expiresAt = tokenExpiresAt();
    if (expiresAt !== null && expiresAt <= Date.now()) {
      clearToken();
    }
    setAuthenticated(Boolean(getToken()));
    setReady(true);
    // Server-side revocation (logout elsewhere, revoked jti, expiry) closes
    // the panel live instead of leaving a dead session on screen.
    const onUnauthorized = () => {
      setAuthenticated(false);
      setEmail("");
      setPassword("");
      setError(null);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setLoading(true);
    try {
      await login(email.trim(), password);
      setAuthenticated(true);
      setPassword("");
      success("Signed in to AKASH AUTH");
    } catch (err) {
      const apiError = err as ApiError;
      const message = apiError.message || "Login failed";
      setError(message);
      toastError(message);
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = () => {
    void logoutSession(); // revoke this token's jti on the server first
    clearToken();
    setAuthenticated(false);
    setEmail("");
    setPassword("");
    setError(null);
  };

  if (!ready) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center">
        <div className="flex flex-col items-center gap-3">
          <div className="logo-tile relative flex h-11 w-11 animate-pulse items-center justify-center rounded-xl">
            <ShieldCheck className="h-5 w-5 text-white" />
          </div>
          <Loader2 className="h-5 w-5 animate-spin text-violet-400" />
        </div>
      </div>
    );
  }

  if (!authenticated) {
    return (
      <div className="relative mx-auto flex min-h-[calc(100vh-11rem)] max-w-6xl items-center justify-center overflow-hidden px-4 py-12 sm:px-6 lg:px-8">
        {/* decorative orbs */}
        <div className="orb left-[4%] top-[12%] h-56 w-56 bg-violet-600/40" aria-hidden="true" />
        <div className="orb bottom-[10%] right-[6%] h-64 w-64 bg-blue-600/30" style={{ animationDelay: "3s" }} aria-hidden="true" />

        <div className="grid w-full items-center gap-10 lg:grid-cols-2">
          <div className="hidden space-y-7 lg:block">
            <div className="badge-pulse animate-fade-in-up inline-flex items-center gap-2 rounded-full border border-violet-500/35 bg-violet-500/10 py-1 pl-7 pr-3.5 text-xs font-medium text-violet-200">
              <ShieldCheck className="h-3.5 w-3.5" /> AKASH AUTH · VPS Security Console · {SITE_VERSION_LABEL}
            </div>
            <h1
              className="animate-fade-in-up text-4xl font-bold leading-[1.12] tracking-tight text-white xl:text-5xl"
              style={{ animationDelay: "90ms" }}
            >
              Server-authoritative licensing
              <br />
              <span className="text-gradient">built to stop tampering.</span>
            </h1>
            <p
              className="max-w-md animate-fade-in-up text-sm leading-relaxed text-slate-400"
              style={{ animationDelay: "180ms" }}
            >
              Control every desktop &amp; mobile build from one command center — instant version
              kill-switches, Ed25519 challenge proofs, server-gated variables, and unlimited or
              HWID-locked keys.
            </p>
            <div className="grid gap-3 sm:grid-cols-3">
              <div
                className="glass-subtle stat-card animate-fade-in-up rounded-xl p-4"
                style={{ "--stat-glow": "rgba(139, 92, 246, 0.3)", animationDelay: "260ms" } as React.CSSProperties}
              >
                <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-violet-500/25 bg-violet-500/15">
                  <Lock className="h-4 w-4 text-violet-300" />
                </div>
                <div className="mt-2.5 text-xs font-semibold text-white">Version Lock</div>
                <div className="mt-0.5 text-[11px] text-slate-400">Block old builds instantly</div>
              </div>
              <div
                className="glass-subtle stat-card animate-fade-in-up rounded-xl p-4"
                style={{ "--stat-glow": "rgba(52, 211, 153, 0.28)", animationDelay: "330ms" } as React.CSSProperties}
              >
                <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-emerald-500/25 bg-emerald-500/15">
                  <Activity className="h-4 w-4 text-emerald-300" />
                </div>
                <div className="mt-2.5 text-xs font-semibold text-white">Live Scan</div>
                <div className="mt-0.5 text-[11px] text-slate-400">Continuous heartbeat guard</div>
              </div>
              <div
                className="glass-subtle stat-card animate-fade-in-up rounded-xl p-4"
                style={{ "--stat-glow": "rgba(34, 211, 238, 0.28)", animationDelay: "400ms" } as React.CSSProperties}
              >
                <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-cyan-500/25 bg-cyan-500/15">
                  <InfinityIcon className="h-4 w-4 text-cyan-300" />
                </div>
                <div className="mt-2.5 text-xs font-semibold text-white">Unlimited Keys</div>
                <div className="mt-0.5 text-[11px] text-slate-400">Multi-PC or HWID bound</div>
              </div>
            </div>
          </div>

          <div className="glass animate-fade-in-up relative mx-auto w-full max-w-md overflow-hidden rounded-2xl p-8">
            <div className="orb -right-16 -top-16 h-44 w-44 bg-violet-600/30" aria-hidden="true" />

            <div className="relative mb-7 text-center">
              <div className="logo-tile relative mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl">
                <ShieldCheck className="h-7 w-7 text-white" />
              </div>
              <h2 className="text-2xl font-bold tracking-tight text-white">Admin Sign In</h2>
              <p className="mt-1.5 text-sm text-slate-400">
                Access your applications, version locks, and license keys.
              </p>
            </div>

            <form onSubmit={handleSubmit} className="relative space-y-4">
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-300">Email</label>
                <div className="relative">
                  <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
                  <input
                    type="email"
                    className="input-field pl-9"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    placeholder="admin@example.com"
                    autoComplete="email"
                    required
                  />
                </div>
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-300">Password</label>
                <div className="relative">
                  <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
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
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
                {loading ? "Signing in..." : "Sign in to Dashboard"}
              </button>

              <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-slate-600">
                <Lock className="h-3 w-3" />
                Ed25519 signed session · zero client-side secrets
              </div>
            </form>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div>
      <div className="border-b border-white/6 bg-white/[0.02] backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-2 sm:px-6 lg:px-8">
          <span className="badge-pulse inline-flex items-center pl-6 text-[11px] font-medium tracking-wide text-emerald-400/90">
            Authenticated Admin Session · Ed25519 &amp; Version Enforcement Active
          </span>
          <button
            type="button"
            onClick={handleLogout}
            className="btn-secondary inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs"
          >
            <LogOut className="h-3.5 w-3.5" />
            Logout
          </button>
        </div>
      </div>
      {children}
    </div>
  );
}
