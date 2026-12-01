"use client";

import { useEffect, useState } from "react";
import { Activity, Infinity as InfinityIcon, Loader2, Lock, LogOut, ShieldCheck } from "lucide-react";
import { clearToken, getToken, login, type ApiError } from "@/lib/api";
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
    setAuthenticated(Boolean(getToken()));
    setReady(true);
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
    clearToken();
    setAuthenticated(false);
    setEmail("");
    setPassword("");
    setError(null);
  };

  if (!ready) {
    return (
      <div className="flex min-h-[60vh] items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin text-violet-400" />
      </div>
    );
  }

  if (!authenticated) {
    return (
      <div className="mx-auto flex min-h-[calc(100vh-11rem)] max-w-6xl items-center justify-center px-4 py-12 sm:px-6 lg:px-8">
        <div className="grid w-full items-center gap-8 lg:grid-cols-2">
          <div className="hidden space-y-6 lg:block">
            <div className="inline-flex items-center gap-2 rounded-full border border-violet-500/30 bg-violet-500/12 px-3 py-1 text-xs font-medium text-violet-200">
              <ShieldCheck className="h-3.5 w-3.5" /> AKASH AUTH · VPS Security Console
            </div>
            <h1 className="text-4xl font-semibold leading-tight tracking-tight text-white">
              Server-authoritative licensing built to stop tampering.
            </h1>
            <p className="text-sm leading-relaxed text-slate-400">
              Control every desktop &amp; mobile build from one command center — instant version
              kill-switches, Ed25519 challenge proofs, server-gated variables, and unlimited or
              HWID-locked keys.
            </p>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="glass-subtle rounded-xl p-3.5">
                <Lock className="h-4 w-4 text-violet-300" />
                <div className="mt-2 text-xs font-semibold text-white">Version Lock</div>
                <div className="mt-0.5 text-[11px] text-slate-400">Block old builds instantly</div>
              </div>
              <div className="glass-subtle rounded-xl p-3.5">
                <Activity className="h-4 w-4 text-emerald-300" />
                <div className="mt-2 text-xs font-semibold text-white">Live Scan</div>
                <div className="mt-0.5 text-[11px] text-slate-400">Continuous heartbeat guard</div>
              </div>
              <div className="glass-subtle rounded-xl p-3.5">
                <InfinityIcon className="h-4 w-4 text-cyan-300" />
                <div className="mt-2 text-xs font-semibold text-white">Unlimited Keys</div>
                <div className="mt-0.5 text-[11px] text-slate-400">Multi-PC or HWID bound</div>
              </div>
            </div>
          </div>

          <div className="glass animate-fade-in-up mx-auto w-full max-w-md rounded-2xl p-8 shadow-2xl">
            <div className="mb-7 text-center">
              <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500 via-indigo-500 to-blue-500 shadow-lg shadow-violet-500/30">
                <ShieldCheck className="h-7 w-7 text-white" />
              </div>
              <h2 className="text-2xl font-semibold text-white">Admin Sign In</h2>
              <p className="mt-1.5 text-sm text-slate-400">
                Access your applications, version locks, and license keys.
              </p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4">
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-300">Email</label>
                <input
                  type="email"
                  className="input-field"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  placeholder="admin@example.com"
                  autoComplete="email"
                  required
                />
              </div>
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-300">Password</label>
                <input
                  type="password"
                  className="input-field"
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  placeholder="••••••••"
                  autoComplete="current-password"
                  required
                />
              </div>

              {error && (
                <div className="rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-300">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={loading}
                className="btn-primary flex w-full items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-sm font-medium"
              >
                {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : null}
                {loading ? "Signing in..." : "Sign in to Dashboard"}
              </button>
            </form>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div>
      <div className="border-b border-white/5 bg-white/[0.015]">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-2 sm:px-6 lg:px-8">
          <span className="text-[11px] text-slate-500">
            Authenticated Admin Session · Ed25519 &amp; Version Enforcement Active
          </span>
          <button
            type="button"
            onClick={handleLogout}
            className="inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs text-slate-400 transition hover:bg-white/5 hover:text-slate-200"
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
