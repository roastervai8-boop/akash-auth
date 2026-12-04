"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Infinity as InfinityIcon,
  Loader2,
  Lock,
  LogOut,
  Mail,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import {
  BASE_URL,
  changePassword,
  clearToken,
  disableTwoFactor,
  enableTwoFactor,
  getLoginChallenge,
  getSecuritySettings,
  getToken,
  login,
  logoutSession,
  setupTwoFactor,
  tokenExpiresAt,
  UNAUTHORIZED_EVENT,
  type AdminSession,
  type ApiError,
  type TwoFactorSetup,
} from "@/lib/api";
import { installAntiInspectGuard, verifySessionLive } from "@/lib/panel-guard";
import { SITE_VERSION_LABEL } from "@/lib/site-version";
import { useToast } from "@/components/Toast";

/**
 * Zero-trust gate.
 *
 * Boot: a stored token is NOT trusted. The server is asked to vouch for it
 * (verifySessionLive → GET /api/auth/me). Only a live, unrevoked session
 * unlocks the panel; anything else — forged JWT, expired session, patched
 * bundle — falls back to the login screen with the token destroyed.
 *
 * Login: every submit first fetches a fresh HMAC-signed single-use challenge
 * from the server. Captured requests cannot be replayed and offline-forged
 * requests carry no valid signature.
 *
 * Separation: the dashboard is dynamically imported only after the server
 * vouches, so before a real login there is no runtime path to panel code,
 * and no panel data request can succeed without a live bearer token.
 */
export function LoginGate() {
  const { success, error: toastError } = useToast();
  const [ready, setReady] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);
  const [Dashboard, setDashboard] = useState<React.ComponentType | null>(null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [totpCode, setTotpCode] = useState("");
  const [needs2FA, setNeeds2FA] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [securityOpen, setSecurityOpen] = useState(false);

  const openDashboard = useCallback(async () => {
    const mod = await import("@/components/Dashboard");
    setDashboard(() => mod.Dashboard);
  }, []);

  useEffect(() => {
    let alive = true;
    const boot = async () => {
      // A past-expiry JWT is dead weight: never open a session with it.
      const expiresAt = tokenExpiresAt();
      if (expiresAt !== null && expiresAt <= Date.now()) {
        clearToken();
      }
      const token = getToken();
      if (token) {
        // Server-side vouching: the browser never decides this alone.
        const live = await verifySessionLive(BASE_URL, token);
        if (!alive) return;
        if (live) {
          setAuthenticated(true);
          await openDashboard();
        } else {
          clearToken();
        }
      }
      if (alive) setReady(true);
    };
    void boot();

    // Server-side revocation (logout elsewhere, revoked jti, expiry) closes
    // the panel live instead of leaving a dead session on screen.
    const onUnauthorized = () => {
      setAuthenticated(false);
      setDashboard(null);
      setEmail("");
      setPassword("");
      setTotpCode("");
      setNeeds2FA(false);
      setError(null);
      setSecurityOpen(false);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    const removeInspectGuard = installAntiInspectGuard();
    return () => {
      alive = false;
      removeInspectGuard();
      window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    };
  }, [openDashboard]);

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setLoading(true);
    try {
      // Fresh server-signed challenge per attempt: replay-proof and
      // unforgeable without the master key.
      const challenge = await getLoginChallenge();
      await login(
        email.trim(),
        password,
        needs2FA ? totpCode.trim() : undefined,
        challenge,
      );
      setAuthenticated(true);
      setPassword("");
      setTotpCode("");
      setNeeds2FA(false);
      await openDashboard();
      success("Signed in to AKASH AUTH");
    } catch (err) {
      const apiError = err as ApiError;
      if (apiError.message === "TOTP_REQUIRED") {
        setNeeds2FA(true);
        setError(null);
      } else {
        const message = apiError.message || "Login failed";
        setError(message);
        toastError(message);
      }
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = () => {
    void logoutSession(); // revoke this token's jti on the server first
    clearToken();
    setAuthenticated(false);
    setDashboard(null);
    setEmail("");
    setPassword("");
    setTotpCode("");
    setNeeds2FA(false);
    setError(null);
    setSecurityOpen(false);
  };

  // -------------------------------------------------------------------
  // Render
  // -------------------------------------------------------------------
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

  if (authenticated) {
    const DashboardComponent = Dashboard;
    return (
      <div>
        <div className="border-b border-white/6 bg-white/[0.02] backdrop-blur-xl">
          <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-2 sm:px-6 lg:px-8">
            <span className="badge-pulse inline-flex items-center pl-6 text-[11px] font-medium tracking-wide text-emerald-400/90">
              Authenticated Admin Session · Ed25519 &amp; Version Enforcement Active
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setSecurityOpen(true)}
                className="btn-secondary inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                Security
              </button>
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
        </div>
        {DashboardComponent ? (
          <DashboardComponent />
        ) : (
          <div className="flex min-h-[50vh] items-center justify-center">
            <div className="flex flex-col items-center gap-3">
              <Loader2 className="h-6 w-6 animate-spin text-violet-400" />
              <span className="text-xs text-slate-500">Verifying session with server…</span>
            </div>
          </div>
        )}
        {securityOpen && (
          <SecurityModal
            onClose={() => setSecurityOpen(false)}
            onSignedOut={handleLogout}
            toastError={toastError}
            toastSuccess={success}
          />
        )}
      </div>
    );
  }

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

            {needs2FA && (
              <div>
                <label className="mb-1.5 block text-xs font-medium text-slate-300">Authenticator Code</label>
                <div className="relative">
                  <RefreshCw className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500 animate-spin" />
                  <input
                    type="number"
                    className="input-field pl-9"
                    value={totpCode}
                    onChange={(event) => setTotpCode(event.target.value)}
                    placeholder="123456"
                    minLength={6}
                    maxLength={6}
                    required
                  />
                </div>
              </div>
            )}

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
              {loading
                ? "Verifying…"
                : needs2FA
                  ? "Verify code & sign in"
                  : "Sign in to Dashboard"}
            </button>

            <div className="flex items-center justify-center gap-1.5 pt-1 text-[11px] text-slate-600">
              <Lock className="h-3 w-3" />
              Signed challenge · Ed25519 session · zero client-side secrets
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}

/**
 * Authenticated-only security center (modal, not a 7th tab): TOTP 2FA
 * setup/enable/disable and password rotation. Password change revokes the
 * current token server-side, so the caller is signed out through
 * onSignedOut after a successful rotation.
 */
function SecurityModal({
  onClose,
  onSignedOut,
  toastError,
  toastSuccess,
}: {
  onClose: () => void;
  onSignedOut: () => void;
  toastError: (message: string) => void;
  toastSuccess: (message: string) => void;
}) {
  const [settings, setSettings] = useState<AdminSession | null>(null);
  const [setup, setSetup] = useState<TwoFactorSetup | null>(null);
  const [code, setCode] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void getSecuritySettings()
      .then(setSettings)
      .catch(() => toastError("Could not load security settings"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    try {
      await action();
    } catch (err) {
      toastError((err as ApiError).message || "Action failed");
    } finally {
      setBusy(false);
    }
  };

  const handleSetup = () =>
    run(async () => {
      const resp = await setupTwoFactor();
      setSetup(resp);
    });

  const handleEnable = () =>
    run(async () => {
      await enableTwoFactor(code.trim());
      setSetup(null);
      setCode("");
      toastSuccess("Two-factor authentication enabled");
      setSettings(await getSecuritySettings());
    });

  const handleDisable = () =>
    run(async () => {
      await disableTwoFactor(code.trim(), currentPassword);
      setCode("");
      setCurrentPassword("");
      toastSuccess("Two-factor authentication disabled");
      setSettings(await getSecuritySettings());
    });

  const handleChangePassword = () =>
    run(async () => {
      await changePassword(currentPassword, newPassword);
      toastSuccess("Password changed — session revoked, signing in again");
      // Server killed this token; fall back to the login screen.
      onSignedOut();
    });

  const totpOn = Boolean(settings?.totp_enabled);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 px-4 backdrop-blur-sm">
      <div className="glass animate-fade-in w-full max-w-md overflow-hidden rounded-2xl p-6">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="h-5 w-5 text-violet-300" />
            <h3 className="text-lg font-bold text-white">Security Center</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-slate-400 hover:text-white"
            aria-label="Close"
          >
            ✕
          </button>
        </div>

        {!settings ? (
          <div className="flex justify-center py-8">
            <Loader2 className="h-5 w-5 animate-spin text-violet-400" />
          </div>
        ) : (
          <div className="space-y-5">
            {/* ── 2FA ─────────────────────────────── */}
            <div className="rounded-xl border border-white/8 bg-white/[0.02] p-4">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-white">
                  Two-factor authentication
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                    totpOn
                      ? "bg-emerald-500/15 text-emerald-300"
                      : "bg-slate-500/15 text-slate-400"
                  }`}
                >
                  {totpOn ? "Enabled" : "Off"}
                </span>
              </div>

              {!totpOn && !setup && (
                <button
                  type="button"
                  onClick={handleSetup}
                  disabled={busy}
                  className="btn-primary mt-3 w-full rounded-lg py-2 text-sm"
                >
                  Set up authenticator app
                </button>
              )}

              {setup && (
                <div className="mt-3 space-y-3">
                  <p className="text-xs text-slate-400">
                    Scan this secret with Google Authenticator / Authy / 2FAS, then enter the
                    6-digit code to activate.
                  </p>
                  <code className="block break-all rounded-lg border border-violet-500/30 bg-violet-500/10 p-2.5 font-mono text-xs text-violet-200">
                    {setup.secret}
                  </code>
                  <a
                    href={setup.otpauth_uri}
                    target="_blank"
                    rel="noreferrer"
                    className="text-xs text-violet-300 underline"
                  >
                    Open in authenticator app
                  </a>
                  <input
                    type="number"
                    className="input-field w-full"
                    placeholder="6-digit code"
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                    minLength={6}
                    maxLength={6}
                  />
                  <button
                    type="button"
                    onClick={handleEnable}
                    disabled={busy || code.trim().length !== 6}
                    className="btn-primary w-full rounded-lg py-2 text-sm"
                  >
                    {busy ? "Activating…" : "Activate 2FA"}
                  </button>
                </div>
              )}

              {totpOn && (
                <div className="mt-3 space-y-3">
                  <input
                    type="password"
                    className="input-field w-full"
                    placeholder="Current password"
                    value={currentPassword}
                    onChange={(event) => setCurrentPassword(event.target.value)}
                    autoComplete="current-password"
                  />
                  <input
                    type="number"
                    className="input-field w-full"
                    placeholder="6-digit code"
                    value={code}
                    onChange={(event) => setCode(event.target.value)}
                    minLength={6}
                    maxLength={6}
                  />
                  <button
                    type="button"
                    onClick={handleDisable}
                    disabled={busy || !currentPassword || code.trim().length !== 6}
                    className="w-full rounded-lg border border-red-500/40 bg-red-500/10 py-2 text-sm font-medium text-red-300 hover:bg-red-500/20"
                  >
                    {busy ? "Working…" : "Disable 2FA"}
                  </button>
                </div>
              )}
            </div>

            {/* ── Password ────────────────────────── */}
            <div className="rounded-xl border border-white/8 bg-white/[0.02] p-4">
              <span className="text-sm font-semibold text-white">Change password</span>
              <p className="mt-1 text-[11px] text-slate-500">
                12+ characters, three character classes. Changing it revokes this session.
              </p>
              <div className="mt-3 space-y-2.5">
                <input
                  type="password"
                  className="input-field w-full"
                  placeholder="Current password"
                  value={currentPassword}
                  onChange={(event) => setCurrentPassword(event.target.value)}
                  autoComplete="current-password"
                />
                <input
                  type="password"
                  className="input-field w-full"
                  placeholder="New password"
                  value={newPassword}
                  onChange={(event) => setNewPassword(event.target.value)}
                  autoComplete="new-password"
                />
                <button
                  type="button"
                  onClick={handleChangePassword}
                  disabled={busy || !currentPassword || newPassword.length < 12}
                  className="btn-primary w-full rounded-lg py-2 text-sm"
                >
                  {busy ? "Rotating…" : "Update password"}
                </button>
              </div>
            </div>

            {settings.last_login_at && (
              <p className="text-[11px] text-slate-600">
                Last login: {new Date(settings.last_login_at).toLocaleString()}
                {settings.last_login_ip ? ` · ${settings.last_login_ip}` : ""}
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
