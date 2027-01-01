import {
  acquireChallengeTicket,
  behindGateway,
  gatePaths,
  verifySessionLive,
  withShareCode,
  type ChallengeTicket,
} from "@/lib/panel-guard";
import type { LiveDeployStatus } from "@/lib/deploy-status";

// Empty base = same origin: the panel server proxies /api/* to the API
// service (Render panel host, any container host). Set NEXT_PUBLIC_API_URL
// to an absolute origin to talk to the API directly instead.
const BASE_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
export const TOKEN_KEY = "akash_auth_token";
/** Reseller sessions live in their own bucket — never the admin's. */
export const RESELLER_TOKEN_KEY = "akash_reseller_token";

export type { ChallengeTicket };

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export interface Application {
  id: string;
  app_id: string;
  name: string;
  version: string;
  enforce_version: boolean;
  /** Grace policy: bumping the version only blocks new logins; EXEs already running keep working. */
  old_version_allowed: boolean;
  update_url: string | null;
  heartbeat_interval_sec: number;
  is_active: boolean;
  created_at: string;
  key_count: number;
  active_key_count: number;
  active_session_count: number;
  device_count: number;
}

export interface CreateApplicationInput {
  name: string;
  version?: string;
  enforce_version?: boolean;
  old_version_allowed?: boolean;
  update_url?: string | null;
  heartbeat_interval_sec?: number;
  /** Optional admin-chosen first key (8 hex chars). */
  initial_key?: string | null;
  /** How many extra keys to mint with the application (0 = none). */
  initial_key_count?: number;
  initial_key_duration?: "1d" | "7d" | "30d" | "90d" | "365d" | "lifetime";
  initial_key_device_limit?: number;
}

export interface UpdateApplicationInput {
  name?: string;
  version?: string;
  enforce_version?: boolean;
  old_version_allowed?: boolean;
  is_active?: boolean;
  update_url?: string | null;
  heartbeat_interval_sec?: number;
}

export interface ReleaseRecord {
  id: string;
  application_id: string;
  app_id: string;
  file_name: string;
  version: string;
  size_bytes: number;
  sha256: string;
  notes: string | null;
  content_type: string;
  is_published: boolean;
  is_active: boolean;
  download_count: number;
  download_url: string | null;
  created_at: string | null;
  updated_at: string | null;
}

/** The one global loader link every application starts through. */
export interface LoaderLinkRecord {
  link: string | null;
  release_id: string | null;
  file_name: string | null;
  version: string | null;
  sha256: string | null;
  size_bytes: number | null;
  is_published: boolean | null;
  updated_at: string | null;
  api_url: string | null;
  app_count: number;
}

export interface UpdateManifestPreview {
  app_id: string;
  app_name: string | null;
  app_version: string;
  update_url: string | null;
  public_key: string | null;
  generated_at: string;
  files: Array<{
    file_name: string;
    version: string;
    sha256: string;
    size_bytes: number;
    notes: string | null;
    release_id: string;
    download_url: string;
    download_count: number;
    pinned: boolean;
  }>;
}

export interface KeyRecord {
  id: string;
  key_string: string;
  application_id: string;
  application_app_id: string | null;
  application_name: string | null;
  label: string | null;
  status: "active" | "paused" | "inactive" | "banned";
  expires_at: string | null;
  device_limit: number;
  created_at: string;
  activated_at: string | null;
  last_used_at: string | null;
  device_count: number;
}

export interface Credentials {
  app_id: string;
  app_secret: string;
  api_url: string;
  public_key: string;
  product_id: string;
  signing_public_key: string;
  version: string;
  enforce_version: boolean;
  heartbeat_interval_sec: number;
  /** Kill-switch notice policy, served by the API (never built in the bundle). */
  old_version_allowed: boolean;
  hard_kill_on_version_bump: boolean;
  cmd_window_seconds: number;
  cmd_window_text: string;
}

export interface AppVariable {
  id: string;
  key: string;
  value: string;
  is_secret: boolean;
  created_at: string;
  updated_at: string;
}

export interface SessionRecord {
  id: string;
  application_id: string;
  license_key_id: string;
  key_string: string | null;
  device_id: string;
  app_version: string | null;
  status: "active" | "revoked" | "expired";
  created_at: string;
  expires_at: string;
  last_seen_at: string;
  last_heartbeat_at: string | null;
}

export interface AuditLogRecord {
  id: string;
  admin_id: string | null;
  action: string;
  target_type: string;
  target_id: string | null;
  details: Record<string, unknown>;
  ip_address: string | null;
  created_at: string;
}

export interface Manifest {
  protocol: string;
  name: string;
  version: string;
  description: string;
  critical_instructions_for_ai_agents: string[];
  endpoints: Array<{ name: string; method: string; path: string }>;
  reason_codes: Record<string, string>;
}

interface ApiErrorPayload {
  detail?: string | Array<{ msg?: string }>;
  message?: string;
}

/**
 * Session tokens are persisted in localStorage (not sessionStorage) so that a
 * browser restart does not wipe the login. The token still expires server-side
 * (JWT exp + revocable jti) and `verifySessionLive()` re-vouches it on every
 * boot, so persistence never bypasses the server's decision.
 */
export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // Storage blocked (private mode): the in-memory copy still works this tab.
  }
}

export function clearToken(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(TOKEN_KEY);
    window.sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    // ignore
  }
}

export function getResellerToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.localStorage.getItem(RESELLER_TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setResellerToken(token: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(RESELLER_TOKEN_KEY, token);
  } catch {
    // Storage blocked: ignore.
  }
}

export function clearResellerToken(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(RESELLER_TOKEN_KEY);
    window.sessionStorage.removeItem(RESELLER_TOKEN_KEY);
  } catch {
    // ignore
  }
}

/** Window event fired when the server rejects the current session (401). */
export const UNAUTHORIZED_EVENT = "akash:unauthorized";

/** Best-effort server-side logout: revokes this token's jti immediately. */
export async function logoutSession(): Promise<void> {
  try {
    await apiFetch<{ status: string }>("/api/auth/logout", { method: "POST" });
  } catch {
    // Server unreachable: the local token is cleared regardless.
  }
}

/** Epoch milliseconds when the stored JWT expires, or null if undecodable. */
export function tokenExpiresAt(): number | null {
  if (typeof window === "undefined") return null;
  const token = getToken();
  if (!token) return null;
  try {
    const payloadPart = token.split(".")[1] ?? "";
    const claims = JSON.parse(
      atob(payloadPart.replace(/-/g, "+").replace(/_/g, "/")),
    ) as { exp?: number };
    return typeof claims.exp === "number" ? claims.exp * 1000 : null;
  } catch {
    return null;
  }
}

/** Epoch milliseconds of the long "remember me" window (JWT `sexp` claim). */
export function sessionExpiresAt(token: string | null): number | null {
  if (!token) return null;
  try {
    const payloadPart = token.split(".")[1] ?? "";
    const claims = JSON.parse(
      atob(payloadPart.replace(/-/g, "+").replace(/_/g, "/")),
    ) as { sexp?: number };
    return typeof claims.sexp === "number" ? claims.sexp * 1000 : null;
  } catch {
    return null;
  }
}

/**
 * Silent session renewal. Called on boot when the stored access token has
 * expired: the server re-issues a fresh one as long as the signed-in account
 * is still active, the token was never revoked, and the long `sexp` window
 * (default 30 days) has not passed. No password is asked for.
 */
export async function refreshSession(token: string): Promise<string | null> {
  try {
    const response = await fetch(withShareCode(BASE_URL, "/api/auth/refresh"), {
      method: "POST",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
        ...(behindGateway() ? { "X-Akash-Token": token } : {}),
      },
      cache: "no-store",
    });
    if (!response.ok) return null;
    const data = (await response.json()) as { access_token?: string };
    return data.access_token ?? null;
  } catch {
    return null;
  }
}

async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const token = getToken();
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
    // Behind a publishing gateway the Authorization header is rewritten, so
    // the session token is mirrored into a dedicated header.
    if (behindGateway()) headers.set("X-Akash-Token", token);
  }

  let response: Response;
  try {
    response = await fetch(withShareCode(BASE_URL, path), { ...init, headers });
  } catch {
    throw new ApiError("Cannot reach the AKASH AUTH API. Check that the backend is running.", 0);
  }

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (response.status === 401 && !path.startsWith("/api/auth/login")) {
    clearToken();
    if (typeof window !== "undefined") {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
  }

  if (!response.ok) {
    const errorPayload = payload as ApiErrorPayload | null;
    let message = `Request failed (${response.status})`;
    if (errorPayload?.detail) {
      message = typeof errorPayload.detail === "string"
        ? errorPayload.detail
        : errorPayload.detail.map((item) => item.msg ?? "Invalid input").join(", ");
    } else if (errorPayload?.message) {
      message = errorPayload.message;
    }
    throw new ApiError(message, response.status);
  }

  return payload as T;
}

/** Raw authenticated fetch (no JSON parsing) — used for multipart uploads. */
async function adminFetchRaw(path: string, init: RequestInit = {}): Promise<{ status: number; text: string }> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
    if (behindGateway()) headers.set("X-Akash-Token", token);
  }
  let response: Response;
  try {
    response = await fetch(withShareCode(BASE_URL, path), { ...init, headers });
  } catch {
    throw new ApiError("Cannot reach the AKASH AUTH API. Check that the backend is running.", 0);
  }
  const text = await response.text();
  if (!response.ok) {
    let message = `Upload failed (${response.status})`;
    try {
      const payload = JSON.parse(text) as { detail?: string };
      if (typeof payload.detail === "string") message = payload.detail;
    } catch {
      // keep generic message
    }
    throw new ApiError(message, response.status);
  }
  return { status: response.status, text };
}

/**
 * Same contract as `apiFetch`, but authenticates with the reseller bucket
 * and never touches the admin session: a 401 here kills only the reseller
 * token and fires its own event, so the two surfaces stay sealed.
 */
async function resellerFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const token = getResellerToken();
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
    if (behindGateway()) headers.set("X-Akash-Token", token);
  }

  let response: Response;
  try {
    response = await fetch(withShareCode(BASE_URL, path), { ...init, headers });
  } catch {
    throw new ApiError("Cannot reach the AKASH AUTH API. Check that the backend is running.", 0);
  }

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }

  if (response.status === 401) {
    clearResellerToken();
    if (typeof window !== "undefined") {
      window.dispatchEvent(new Event(RESELLER_UNAUTHORIZED_EVENT));
    }
  }

  if (!response.ok) {
    const errorPayload = payload as ApiErrorPayload | null;
    let message = `Request failed (${response.status})`;
    if (errorPayload?.detail) {
      message = typeof errorPayload.detail === "string"
        ? errorPayload.detail
        : errorPayload.detail.map((item) => item.msg ?? "Invalid input").join(", ");
    } else if (errorPayload?.message) {
      message = errorPayload.message;
    }
    throw new ApiError(message, response.status);
  }

  return payload as T;
}

/** Window event fired when the server rejects a reseller session (401). */
export const RESELLER_UNAUTHORIZED_EVENT = "akash:reseller-unauthorized";

export interface PasswordChangeInput {
  current_password: string;
  new_password: string;
}

export interface PasswordChangeOut {
  status: string;
  reauth_required: boolean;
}

export interface SecuritySettings {
  totp_enabled: boolean;
  last_login_at: string | null;
  last_login_ip: string | null;
  password_changed_at: string | null;
}

/** Payload of GET /api/auth/me — the server's session vouching response. */
export interface AdminSession {
  id: string;
  email: string;
  is_active: boolean;
  created_at: string;
  totp_enabled: boolean;
  last_login_at: string | null;
  last_login_ip: string | null;
  password_changed_at: string | null;
}

export interface TwoFactorSetup {
  secret: string;
  otpauth_uri: string;
  digits: number;
  period_sec: number;
}

export interface TwoFactorSetupOut {
  status: string;
}

export interface TwoFactorCodeInput {
  code: string;
}

export interface TwoFactorDisableInput {
  code: string;
  current_password: string;
}

export async function getLoginChallenge(): Promise<ChallengeTicket> {
  return acquireChallengeTicket(BASE_URL);
}

/** One entry of the public application catalog shown on the login page. */
export interface PublicApplication {
  app_id: string;
  name: string;
  version: string;
}

/**
 * The applications this platform licenses. Public on purpose: the
 * login page shows what is protected before anyone signs in.
 */
export async function listPublicApplications(): Promise<PublicApplication[]> {
  return apiFetch<PublicApplication[]>("/api/public/applications");
}

/**
 * Server-side session proof. The dashboard mounts only when this resolves —
 * a local token, a forged JWT, or a skipped login screen all fail here.
 */
export async function sessionCheck(): Promise<AdminSession> {
  return apiFetch<AdminSession>(gatePaths.session);
}

export async function login(
  email: string,
  password: string,
  totpCode?: string,
  challenge?: ChallengeTicket,
): Promise<void> {
  const body: Record<string, unknown> = { email, password };
  if (totpCode) body.totp_code = totpCode;
  if (challenge) {
    body.challenge = challenge.challenge;
    body.challenge_expires_at = challenge.expires_at;
    body.challenge_sig = challenge.challenge_sig;
  }
  const result = await apiFetch<{ access_token: string; token_type: string }>(gatePaths.login, {
    method: "POST",
    body: JSON.stringify(body),
  });
  setToken(result.access_token);
}

export async function setupTwoFactor(): Promise<TwoFactorSetup> {
  return apiFetch<TwoFactorSetup>("/api/auth/2fa/setup", { method: "POST" });
}

export async function enableTwoFactor(code: string): Promise<{ status: string; totp_enabled: boolean }> {
  return apiFetch<{ status: string; totp_enabled: boolean }>("/api/auth/2fa/enable", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function disableTwoFactor(code: string, currentPassword: string): Promise<{ status: string; totp_enabled: boolean }> {
  return apiFetch<{ status: string; totp_enabled: boolean }>("/api/auth/2fa/disable", {
    method: "POST",
    body: JSON.stringify({ code, current_password: currentPassword }),
  });
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<{ status: string; reauth_required: boolean }> {
  return apiFetch<{ status: string; reauth_required: boolean }>("/api/auth/change-password", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
}

export async function getSecuritySettings(): Promise<AdminSession> {
  return apiFetch<AdminSession>("/api/auth/me");
}

/** State of the "any username / any password" panel login switch. */
export interface OpenLoginState {
  enabled: boolean;
  source: string;
}

export async function getOpenLoginState(): Promise<OpenLoginState> {
  return apiFetch<OpenLoginState>("/api/auth/open-login");
}

export async function setOpenLoginState(enabled: boolean): Promise<OpenLoginState> {
  return apiFetch<OpenLoginState>("/api/auth/open-login", {
    method: "POST",
    body: JSON.stringify({ enabled }),
  });
}

export async function listApplications(): Promise<Application[]> {
  return apiFetch<Application[]>("/api/admin/applications");
}

export async function createApplication(input: CreateApplicationInput): Promise<Application> {
  return apiFetch<Application>("/api/admin/applications", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function updateApplication(
  appId: string,
  input: UpdateApplicationInput,
): Promise<Application> {
  return apiFetch<Application>(`/api/admin/applications/${encodeURIComponent(appId)}`, {
    method: "PATCH",
    body: JSON.stringify(input),
  });
}

export async function getApplication(appId: string): Promise<Application> {
  return apiFetch<Application>(`/api/admin/applications/${encodeURIComponent(appId)}`);
}

export async function getCredentials(appId: string): Promise<Credentials> {
  return apiFetch<Credentials>(`/api/admin/applications/${encodeURIComponent(appId)}/credentials`);
}

export async function listReleases(appId: string): Promise<ReleaseRecord[]> {
  return apiFetch<ReleaseRecord[]>(`/api/admin/applications/${encodeURIComponent(appId)}/releases`);
}

export async function uploadRelease(
  appId: string,
  input: { file: File },
): Promise<ReleaseRecord> {
  const form = new FormData();
  form.append("file", input.file, input.file.name);
  const { text } = await adminFetchRaw(
    `/api/admin/applications/${encodeURIComponent(appId)}/releases`,
    { method: "POST", body: form },
  );
  return JSON.parse(text) as ReleaseRecord;
}

export async function updateRelease(
  releaseId: string,
  patch: { is_published?: boolean; is_active?: boolean; version?: string; notes?: string },
): Promise<ReleaseRecord> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(patch)) {
    if (value !== undefined) params.set(key, String(value));
  }
  const qs = params.toString();
  return apiFetch<ReleaseRecord>(
    `/api/admin/releases/${encodeURIComponent(releaseId)}${qs ? `?${qs}` : ""}`,
    { method: "PATCH" },
  );
}

export async function deleteRelease(releaseId: string): Promise<void> {
  await apiFetch<{ message: string }>(`/api/admin/releases/${encodeURIComponent(releaseId)}`, {
    method: "DELETE",
  });
}

export async function getUpdateManifestPreview(appId: string): Promise<UpdateManifestPreview> {
  return apiFetch<UpdateManifestPreview>(
    `/api/admin/applications/${encodeURIComponent(appId)}/update-manifest`,
  );
}

/** Global loader link: the one EXE every application starts through. */
export async function getLoaderLink(): Promise<LoaderLinkRecord> {
  return apiFetch<LoaderLinkRecord>("/api/admin/updates/loader-link");
}

export async function setLoaderLink(link: string | null): Promise<LoaderLinkRecord> {
  return apiFetch<LoaderLinkRecord>("/api/admin/updates/loader-link", {
    method: "PUT",
    body: JSON.stringify({ link }),
  });
}

export async function deleteApplication(appId: string): Promise<void> {
  await apiFetch<{ message: string }>(`/api/admin/applications/${encodeURIComponent(appId)}`, {
    method: "DELETE",
  });
}

export async function listAppVariables(appId: string): Promise<AppVariable[]> {
  return apiFetch<AppVariable[]>(`/api/admin/applications/${encodeURIComponent(appId)}/variables`);
}

export async function upsertAppVariable(
  appId: string,
  key: string,
  value: string,
  isSecret: boolean,
): Promise<AppVariable> {
  return apiFetch<AppVariable>(
    `/api/admin/applications/${encodeURIComponent(appId)}/variables/${encodeURIComponent(key)}`,
    {
      method: "PUT",
      body: JSON.stringify({ value, is_secret: isSecret }),
    },
  );
}

export async function deleteAppVariable(appId: string, key: string): Promise<void> {
  await apiFetch<{ message: string }>(
    `/api/admin/applications/${encodeURIComponent(appId)}/variables/${encodeURIComponent(key)}`,
    { method: "DELETE" },
  );
}

export async function listAppSessions(appId: string): Promise<SessionRecord[]> {
  return apiFetch<SessionRecord[]>(`/api/admin/applications/${encodeURIComponent(appId)}/sessions`);
}

export async function revokeSession(sessionId: string): Promise<void> {
  await apiFetch<{ message: string }>(`/api/admin/sessions/${encodeURIComponent(sessionId)}`, {
    method: "DELETE",
  });
}

export async function listKeys(applicationId?: string): Promise<KeyRecord[]> {
  const query = applicationId ? `?application_id=${encodeURIComponent(applicationId)}` : "";
  return apiFetch<KeyRecord[]>(`/api/admin/keys${query}`);
}

export interface CreateKeyInput {
  application_id: string;
  label: string | null;
  duration: "1d" | "7d" | "30d" | "90d" | "365d" | "lifetime";
  device_limit: number;
  /** Optional admin-chosen key (8 hex chars). Omitted = server mints one. */
  key_string?: string | null;
}

export async function createKey(input: CreateKeyInput): Promise<KeyRecord> {
  return apiFetch<KeyRecord>("/api/admin/keys", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export interface BulkKeyInput {
  application_id: string;
  count: number;
  duration: "1d" | "7d" | "30d" | "90d" | "365d" | "lifetime";
  device_limit: number;
  label_prefix?: string | null;
  /** Optional admin-chosen key used for the first slot of the batch. */
  key_string?: string | null;
}

export interface BulkKeyResult {
  count: number;
  keys: KeyRecord[];
}

/** Mint several keys in one request and get the exact count back. */
export async function createKeysBulk(input: BulkKeyInput): Promise<BulkKeyResult> {
  return apiFetch<BulkKeyResult>("/api/admin/keys/bulk", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

/** Rewrite legacy AKSH-XXXX-XXXX-XXXX-XXXX keys to the compact 8-hex format. */
export async function convertLegacyKeys(applicationId?: string): Promise<BulkKeyResult> {
  return apiFetch<BulkKeyResult>("/api/admin/keys/convert-legacy", {
    method: "POST",
    body: JSON.stringify(applicationId ? { application_id: applicationId } : {}),
  });
}

export async function updateKey(
  keyId: string,
  patch: { status?: "active" | "paused" | "inactive" | "banned"; device_limit?: number },
): Promise<KeyRecord> {
  return apiFetch<KeyRecord>(`/api/admin/keys/${encodeURIComponent(keyId)}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export async function updateKeyStatus(
  keyId: string,
  status: "active" | "paused" | "inactive" | "banned",
): Promise<KeyRecord> {
  return updateKey(keyId, { status });
}

export async function listAuditLogs(): Promise<AuditLogRecord[]> {
  return apiFetch<AuditLogRecord[]>("/api/admin/audit-logs");
}

export type ActivityKind = "logins" | "runs";

/** Login Details (key login attempts) or Run Details (EXE check-ins). */
export async function listActivity(kind: ActivityKind): Promise<AuditLogRecord[]> {
  return apiFetch<AuditLogRecord[]>(`/api/admin/activity/${kind}`);
}

export async function resetKeyHwid(keyId: string): Promise<KeyRecord> {
  return apiFetch<KeyRecord>(`/api/admin/keys/${encodeURIComponent(keyId)}/reset-hwid`, {
    method: "POST",
  });
}

export async function deleteKey(keyId: string): Promise<void> {
  await apiFetch<{ message: string }>(`/api/admin/keys/${encodeURIComponent(keyId)}`, {
    method: "DELETE",
  });
}

export async function getManifest(): Promise<Manifest> {
  return apiFetch<Manifest>("/api/integration/manifest");
}

// ---------------------------------------------------------------------------
// Main Page Builder — protected content fetched from the server at runtime.
// The prompt and the snippets are NOT part of the frontend bundle.
// ---------------------------------------------------------------------------

export interface BuilderTarget {
  id: string;
  label: string;
  filename: string;
}

export interface PageBuilderSnippet {
  id: string;
  title: string;
  language: string;
  filename: string;
  content: string;
}

export interface PageBuilderResult {
  app_id: string;
  app_name: string;
  target: string;
  target_label: string;
  mode: "prompt" | "manual" | "both";
  prompt: string | null;
  snippets: PageBuilderSnippet[];
  server_time: number;
  nonce: string;
  signature: string;
  signing_public_key: string;
  expires_at: number;
}

export interface PageBuilderInput {
  app_id: string;
  target: string;
  mode: "prompt" | "manual" | "both";
  feature?: string;
}

export async function listBuilderTargets(): Promise<BuilderTarget[]> {
  return apiFetch<BuilderTarget[]>("/api/admin/page-builder/targets");
}

export async function generatePageBuilder(
  input: PageBuilderInput,
): Promise<PageBuilderResult> {
  return apiFetch<PageBuilderResult>("/api/admin/page-builder", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function checkHealth(): Promise<boolean> {
  try {
    await apiFetch<{ status: string }>("/api/health");
    return true;
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------------------
// Resellers — admin management (admin token) + the reseller's own surface
// (reseller token). The two never share a fetch path.
// ---------------------------------------------------------------------------

export interface ResellerAppGrant {
  app_id: string;
  name: string;
  is_primary: boolean;
}

export interface ResellerRecord {
  id: string;
  username: string;
  application_app_id: string | null;
  application_name: string | null;
  applications: ResellerAppGrant[];
  key_preview: string | null;
  max_keys: number | null;
  is_active: boolean;
  device_locked: boolean;
  bound_ip: string | null;
  created_at: string;
  last_login_at: string | null;
  key_count: number;
}

export interface ResellerCreated extends ResellerRecord {
  /** Present only on create/reset — the one time the key/password is visible. */
  password: string | null;
  login_key: string | null;
}

export interface CreateResellerInput {
  application_id: string;
  username?: string;
  /** Omitted = server mints a strong password and returns it once. */
  password?: string;
  max_keys?: number | null;
}

export async function listResellers(applicationId?: string): Promise<ResellerRecord[]> {
  const query = applicationId ? `?application_id=${encodeURIComponent(applicationId)}` : "";
  return apiFetch<ResellerRecord[]>(`/api/admin/resellers${query}`);
}

/** Drill-down: exactly the keys one reseller minted. */
export async function listKeysByReseller(resellerId: string): Promise<KeyRecord[]> {
  return apiFetch<KeyRecord[]>(`/api/admin/keys?reseller_id=${encodeURIComponent(resellerId)}`);
}

export async function createReseller(input: CreateResellerInput): Promise<ResellerCreated> {
  return apiFetch<ResellerCreated>("/api/admin/resellers", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function updateReseller(
  resellerId: string,
  patch: {
    is_active?: boolean;
    password?: string;
    reset_password?: boolean;
    reset_key?: boolean;
    reset_device?: boolean;
    max_keys?: number | null;
    application_ids?: string[];
    primary_application_id?: string;
  },
): Promise<ResellerCreated> {
  return apiFetch<ResellerCreated>(`/api/admin/resellers/${encodeURIComponent(resellerId)}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
  });
}

export async function deleteReseller(resellerId: string): Promise<void> {
  await apiFetch<{ message: string }>(`/api/admin/resellers/${encodeURIComponent(resellerId)}`, {
    method: "DELETE",
  });
}

/** Full replacement of a reseller's permitted applications. */
export async function setResellerApplications(
  resellerId: string,
  applicationIds: string[],
): Promise<ResellerAppGrant[]> {
  return apiFetch<ResellerAppGrant[]>(
    `/api/admin/resellers/${encodeURIComponent(resellerId)}/applications`,
    { method: "PUT", body: JSON.stringify(applicationIds) },
  );
}

/** Grant one more app without touching existing permissions. */
export async function grantResellerApplication(
  resellerId: string,
  applicationId: string,
): Promise<ResellerAppGrant[]> {
  return apiFetch<ResellerAppGrant[]>(
    `/api/admin/resellers/${encodeURIComponent(resellerId)}/applications/${encodeURIComponent(applicationId)}`,
    { method: "POST" },
  );
}

/** Revoke one app. Primary app and the last remaining grant are protected. */
export async function revokeResellerApplication(
  resellerId: string,
  applicationId: string,
): Promise<ResellerAppGrant[]> {
  return apiFetch<ResellerAppGrant[]>(
    `/api/admin/resellers/${encodeURIComponent(resellerId)}/applications/${encodeURIComponent(applicationId)}`,
    { method: "DELETE" },
  );
}

export interface ResellerAppInfo {
  app_id: string;
  name: string;
  version: string;
  enforce_version: boolean;
  heartbeat_interval_sec: number;
}

export interface ResellerSession {
  id: string;
  username: string;
  application: ResellerAppInfo;
  applications: ResellerAppInfo[];
  total_keys: number;
  active_keys: number;
  unlimited_keys: number;
  max_keys: number | null;
  remaining_keys: number | null;
}

export interface ResellerKeyInput {
  application_id?: string | null;
  count: number;
  duration: "1d" | "7d" | "30d" | "90d" | "365d" | "lifetime";
  device_limit: number;
  label_prefix?: string | null;
}

const RESELLER_DEVICE_ID_KEY = "akash_reseller_device_id";

/** Stable per-PC/browser identifier for single-PC reseller key locking. */
export function getOrCreateResellerDeviceId(): string {
  if (typeof window === "undefined") return "ssr-device";
  let id = window.localStorage.getItem(RESELLER_DEVICE_ID_KEY);
  if (!id || id.length < 8) {
    id =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? `pc-${crypto.randomUUID()}`
        : `pc-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
    window.localStorage.setItem(RESELLER_DEVICE_ID_KEY, id);
  }
  return id;
}

/** Reseller sign-in with Login Key + single-PC device lock. */
export async function resellerLoginWithKey(
  key: string,
  challenge?: ChallengeTicket,
): Promise<void> {
  const body: Record<string, unknown> = {
    key: key.trim(),
    device_id: getOrCreateResellerDeviceId(),
  };
  if (challenge) {
    body.challenge = challenge.challenge;
    body.challenge_expires_at = challenge.expires_at;
    body.challenge_sig = challenge.challenge_sig;
  }
  const result = await resellerFetch<{ access_token: string; token_type: string }>(
    "/api/reseller/login",
    { method: "POST", body: JSON.stringify(body) },
  );
  setResellerToken(result.access_token);
}

/** Reseller sign-in: fresh signed challenge, token into the reseller bucket. */
export async function resellerLogin(
  username: string,
  password: string,
  challenge?: ChallengeTicket,
): Promise<void> {
  const body: Record<string, unknown> = {
    username,
    password,
    device_id: getOrCreateResellerDeviceId(),
  };
  if (challenge) {
    body.challenge = challenge.challenge;
    body.challenge_expires_at = challenge.expires_at;
    body.challenge_sig = challenge.challenge_sig;
  }
  const result = await resellerFetch<{ access_token: string; token_type: string }>(
    "/api/reseller/login",
    { method: "POST", body: JSON.stringify(body) },
  );
  setResellerToken(result.access_token);
}

/** Server vouching for the stored reseller token — the boot gate. */
export async function resellerSessionCheck(): Promise<ResellerSession> {
  return resellerFetch<ResellerSession>("/api/reseller/me");
}

/** Epoch ms when the stored reseller JWT expires, or null if undecodable. */
export function resellerTokenExpiresAt(): number | null {
  if (typeof window === "undefined") return null;
  const token = getResellerToken();
  if (!token) return null;
  try {
    const payloadPart = token.split(".")[1] ?? "";
    const claims = JSON.parse(
      atob(payloadPart.replace(/-/g, "+").replace(/_/g, "/")),
    ) as { exp?: number };
    return typeof claims.exp === "number" ? claims.exp * 1000 : null;
  } catch {
    return null;
  }
}

export async function resellerLogout(): Promise<void> {
  try {
    await resellerFetch<{ status: string }>("/api/reseller/logout", { method: "POST" });
  } catch {
    // Server unreachable: the local token is cleared regardless.
  }
  clearResellerToken();
}

/** Keys this reseller minted — never the owner's wider stock. */
export async function resellerListKeys(): Promise<KeyRecord[]> {
  return resellerFetch<KeyRecord[]>("/api/reseller/keys");
}

/** Mint keys for the reseller's own application only (server-enforced). */
export async function resellerCreateKeys(input: ResellerKeyInput): Promise<BulkKeyResult> {
  return resellerFetch<BulkKeyResult>("/api/reseller/keys", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

/**
 * Live per-service version + deploy time (`GET /api/status`).
 *
 * Public and token-free. Any failure returns null instead of throwing, because
 * the panel always has the snapshot baked at build time to fall back on.
 */
export async function getLiveDeployStatus(): Promise<LiveDeployStatus | null> {
  try {
    const response = await fetch(withShareCode(BASE_URL, "/api/status"), {
      method: "GET",
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    if (!response.ok) return null;
    const data = (await response.json()) as LiveDeployStatus;
    return data && typeof data.version === "string" ? data : null;
  } catch {
    return null;
  }
}

export { BASE_URL };
