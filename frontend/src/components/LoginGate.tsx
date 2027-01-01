"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  Infinity as InfinityIcon,
  KeyRound,
  Loader2,
  Lock,
  RefreshCw,
  User,
  ShieldCheck,
} from "lucide-react";
import {
  BASE_URL,
  changePassword,
  clearToken,
  disableTwoFactor,
  enableTwoFactor,
  getLoginChallenge,
  getOpenLoginState,
  getSecuritySettings,
  getToken,
  login,
  logoutSession,
  refreshSession,
  setOpenLoginState,
  setToken,
  setupTwoFactor,
  tokenExpiresAt,
  UNAUTHORIZED_EVENT,
  type AdminSession,
  type ApiError,
  type OpenLoginState,
  type TwoFactorSetup,
} from "@/lib/api";
import { installAntiInspectGuard, verifySessionLive } from "@/lib/panel-guard";
import { SITE_VERSION_LABEL } from "@/lib/site-version";
import { useToast } from "@/components/Toast";
import { Landing } from "@/components/Landing";
import { cn } from "@/lib/utils";
// Type-only: erased at build time, so the panel bundle still loads only
// after the server vouches for the session.
import type { DashboardProps } from "@/components/Dashboard";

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
  const [Dashboard, setDashboard] = useState<React.ComponentType<DashboardProps> | null>(null);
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
      // An expired access token is not a dead session: the server can re-issue
      // one silently while the long `sexp` window is still open, so a browser
      // restart or a 60-minute nap never asks for the password again.
      let token = getToken();
      const expiresAt = tokenExpiresAt();
      const expired = expiresAt !== null && expiresAt <= Date.now();
      if (token && expired) {
        const renewed = await refreshSession(token);
        if (!alive) return;
        if (renewed) {
          setToken(renewed);
          token = renewed;
        } else {
          clearToken();
          token = null;
        }
      }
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
          <div className="logo-tile relative flex h-11 w-11 animate-glow-pulse items-center justify-center overflow-hidden rounded-xl">
            <img src="/logo.webp" alt="CHEAT 777" className="h-full w-full object-cover" />
          </div>
          <Loader2 className="h-5 w-5 animate-spin text-brand" />
        </div>
      </div>
    );
  }

  if (authenticated) {
    const DashboardComponent = Dashboard;
    return (
      <div>
        {DashboardComponent ? (
          <DashboardComponent
            adminEmail={email}
            onOpenSecurity={() => setSecurityOpen(true)}
            onLogout={handleLogout}
          />
        ) : (
          <div className="flex min-h-[50vh] items-center justify-center">
            <div className="flex flex-col items-center gap-3">
              <Loader2 className="h-6 w-6 animate-spin text-brand" />
              <span className="text-xs text-ink-4">Verifying session…</span>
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
    <div>
      <Landing />

      {/* ═══════════ SIGN IN ═══════════ */}
      <section className="relative overflow-hidden border-t border-line">
        <div className="orb left-[6%] top-[10%] h-56 w-56 bg-brand-2/35" aria-hidden="true" />
        <div
          className="orb bottom-[6%] right-[4%] h-64 w-64 bg-blue-2/25"
          style={{ animationDelay: "2.4s" }}
          aria-hidden="true"
        />
        <div className="relative z-10 mx-auto grid max-w-6xl items-center gap-12 px-4 py-20 sm:px-6 lg:grid-cols-[1fr_auto] lg:px-8">
          <div className="reveal max-w-lg">
            <div className="eyebrow">Console access</div>
            <h2 className="display mt-3 text-3xl text-ink-strong sm:text-4xl">
              Sign in and take <span className="text-gradient">control.</span>
            </h2>
            <p className="mt-4 text-sm leading-relaxed text-ink-3">
              Admin or reseller — both open the same console. Your session is remembered on this
              device for 30 days; nothing unlocks until the server vouches for it.
            </p>
            <div className="mt-6 flex flex-wrap gap-x-5 gap-y-2 text-[11px] text-ink-4">
              <span className="inline-flex items-center gap-1.5">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-fg" /> Signed session
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Lock className="h-3.5 w-3.5 text-brand-fg" /> 2FA ready
              </span>
              <span className="inline-flex items-center gap-1.5">
                <KeyRound className="h-3.5 w-3.5 text-cyan-fg" /> Reseller keys
              </span>
            </div>
          </div>

          <div className="reveal w-full max-w-md lg:w-[420px]">
                <div id="signin" className="glass ring-glow spotlight animate-fade-in-up relative mx-auto w-full max-w-md scroll-mt-28 overflow-hidden rounded-2xl p-8">
                  <div className="orb -right-16 -top-16 h-44 w-44 bg-brand-2/30" aria-hidden="true" />
            
                  <div className="relative mb-6 grid grid-cols-2 gap-1.5 rounded-xl border border-line-strong bg-wash p-1">
                    <span className="flex items-center justify-center gap-1.5 rounded-lg bg-brand-strong px-3 py-2 text-xs font-semibold text-white shadow-sm">
                      <ShieldCheck className="h-3.5 w-3.5" />
                      Admin
                    </span>
                    <Link
                      href="/reseller"
                      className="flex items-center justify-center gap-1.5 rounded-lg px-3 py-2 text-xs font-medium text-ink-3 transition hover:bg-wash-2 hover:text-ink-strong"
                    >
                      <KeyRound className="h-3.5 w-3.5" />
                      Reseller
                    </Link>
                  </div>
            
                  <div className="relative mb-7 text-center">
                    <div className="logo-tile animate-float relative mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl">
                      <ShieldCheck className="h-7 w-7 text-white" />
                    </div>
                    <h2 className="text-2xl font-bold tracking-tight text-ink-strong">Welcome back</h2>
                    <p className="mt-1.5 text-sm text-ink-3">Sign in to your console.</p>
                  </div>
            
                  <form onSubmit={handleSubmit} className="relative space-y-4">
                    <div>
                      <label className="mb-1.5 block text-xs font-medium text-ink-2">Username</label>
                      <div className="relative">
                        <User className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-4" />
                        <input
                          type="text"
                          className="input-field pl-9"
                          value={email}
                          onChange={(event) => setEmail(event.target.value)}
                          placeholder="akash123456789"
                          autoComplete="username"
                          required
                        />
                      </div>
                    </div>
                    <div>
                      <label className="mb-1.5 block text-xs font-medium text-ink-2">Password</label>
                      <div className="relative">
                        <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-4" />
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
                        <label className="mb-1.5 block text-xs font-medium text-ink-2">Authenticator Code</label>
                        <div className="relative">
                          <RefreshCw className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-4 animate-spin" />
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
                      <div className="animate-shake rounded-lg border border-red-2/25 bg-red-2/10 px-3 py-2 text-sm text-red-fg">
                        {error}
                      </div>
                    )}
            
                    <button
                      type="submit"
                      disabled={loading}
                      className="btn-primary flex w-full items-center justify-center gap-2 rounded-xl px-4 py-3 text-sm font-semibold"
                    >
                      {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <ShieldCheck className="h-4 w-4" />}
                      {loading ? "Signing in…" : needs2FA ? "Verify code" : "Sign in"}
                    </button>
                  </form>
                </div>
          </div>
        </div>
      </section>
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
  const [openLogin, setOpenLogin] = useState<OpenLoginState | null>(null);
  const [code, setCode] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    void getSecuritySettings()
      .then(setSettings)
      .catch(() => toastError("Couldn't load security settings"));
    void getOpenLoginState()
      .then(setOpenLogin)
      .catch(() => toastError("Couldn't load the open-login switch"));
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
      toastSuccess("2FA enabled");
      setSettings(await getSecuritySettings());
    });

  const handleDisable = () =>
    run(async () => {
      await disableTwoFactor(code.trim(), currentPassword);
      setCode("");
      setCurrentPassword("");
      toastSuccess("2FA disabled");
      setSettings(await getSecuritySettings());
    });

  const handleChangePassword = () =>
    run(async () => {
      await changePassword(currentPassword, newPassword);
      toastSuccess("Password changed — please sign in again");
      // Server killed this token; fall back to the login screen.
      onSignedOut();
    });

  const handleOpenLogin = (enabled: boolean) =>
    run(async () => {
      const next = await setOpenLoginState(enabled);
      setOpenLogin(next);
      toastSuccess(
        next.enabled
          ? "Open login ON - any username and any password work now"
          : "Open login OFF - the real password is required again",
      );
    });

  const totpOn = Boolean(settings?.totp_enabled);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[var(--c-overlay)] px-4 backdrop-blur-sm">
      <div className="glass animate-fade-in w-full max-w-md overflow-hidden rounded-2xl p-6">
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <ShieldCheck className="h-5 w-5 text-brand-fg" />
            <h3 className="text-lg font-bold text-ink-strong">Security</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="text-ink-3 hover:text-ink-strong"
            aria-label="Close"
          >
            ✕
          </button>
        </div>

        {!settings ? (
          <div className="flex justify-center py-8">
            <Loader2 className="h-5 w-5 animate-spin text-brand" />
          </div>
        ) : (
          <div className="space-y-5">
            {/* ── 2FA ─────────────────────────────── */}
            <div className="rounded-xl border border-line bg-wash p-4">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-ink-strong">
                  Two-factor auth
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                    totpOn
                      ? "bg-emerald-2/15 text-emerald-fg"
                      : "bg-wash-3 text-ink-3"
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
                  Set up 2FA
                </button>
              )}

              {setup && (
                <div className="mt-3 space-y-3">
                  <p className="text-xs text-ink-3">Scan with an authenticator app, then enter the 6-digit code.</p>
                  <code className="block break-all rounded-lg border border-brand-2/30 bg-brand-2/10 p-2.5 font-mono text-xs text-brand-fg">
                    {setup.secret}
                  </code>
                  <a
                    href={setup.otpauth_uri}
                    target="_blank"
                    rel="noreferrer"
                    className="text-xs text-brand-fg underline"
                  >
                    Open in app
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
                    {busy ? "Activating…" : "Activate"}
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
                    className="w-full rounded-lg border border-red-2/40 bg-red-2/10 py-2 text-sm font-medium text-red-fg hover:bg-red-2/20"
                  >
                    {busy ? "Working…" : "Disable 2FA"}
                  </button>
                </div>
              )}
            </div>

            {/* ── Open login ───────────────────────── */}
            <div className="rounded-xl border border-line bg-wash p-4">
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-ink-strong">
                  Open login (any username)
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase ${
                    openLogin?.enabled
                      ? "bg-amber-2/12 text-amber-fg"
                      : "bg-wash-3 text-ink-3"
                  }`}
                >
                  {openLogin?.enabled ? "On" : "Off"}
                </span>
              </div>
              <p className="mt-1 text-[11px] text-ink-4">
                When this is on, ANY username with ANY password signs in to this
                panel. Unknown usernames are created on the fly. Turn it off to
                get the real password and 2FA gate back.
              </p>
              <div className="mt-3 flex gap-2">
                <button
                  type="button"
                  onClick={() => handleOpenLogin(true)}
                  disabled={busy || openLogin?.enabled}
                  className="btn-primary flex-1 rounded-lg py-2 text-sm"
                >
                  Turn on
                </button>
                <button
                  type="button"
                  onClick={() => handleOpenLogin(false)}
                  disabled={busy || !openLogin?.enabled}
                  className="w-full rounded-lg border border-line-strong bg-wash-2 py-2 text-sm font-medium text-ink-2 hover:text-ink-strong"
                >
                  Turn off
                </button>
              </div>
            </div>

            {/* ── Password ────────────────────────── */}
            <div className="rounded-xl border border-line bg-wash p-4">
              <span className="text-sm font-semibold text-ink-strong">Change password</span>
              <p className="mt-1 text-[11px] text-ink-4">12+ characters, mixed case, number &amp; symbol.</p>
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
                  {busy ? "Saving…" : "Update password"}
                </button>
              </div>
            </div>

            {settings.last_login_at && (
              <p className="text-[11px] text-ink-5">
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
