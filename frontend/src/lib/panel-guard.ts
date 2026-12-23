/**
 * AKASH AUTH panel guard — zero-trust boot gate + attacker confusion layer.
 *
 * Three jobs:
 *
 * 1. BOOT GATE — the dashboard never mounts on a local token alone.
 *    `verifySessionLive()` asks the server (`/api/auth/me`) to vouch for the
 *    token. Forged JWTs (wrong secret), revoked jtis, expired sessions, and
 *    patched bundles that skip the login screen all die here because the
 *    server — not the browser — decides.
 *
 * 2. OBFUSCATED WIRING — the handful of strings that hold the gate together
 *    are stored XOR-encoded. An AI or a human doing "find the API call" in
 *    the minified bundle hits decoded-at-runtime arrays instead of literals.
 *    This is confusion, not cryptography: the real enforcement is server-side.
 *
 * 3. DECOY LAYER — `__devUnlockPanel`, `forceSessionForge` and
 *    `DEBUG_MASTER_KEY` look exactly like the client-side backdoor a cracker
 *    hunts for. Every one of them fails: the forged token never passes the
 *    server's session check, and the trap password (`AKASH_TRAP_...`) is
 *    audit-logged as a honeytoken hit and refused with a generic 401.
 *
 * Login page and dashboard also live in separate runtime chunks: the
 * dashboard is dynamically imported only after the server vouches for the
 * session, so before login there is zero code-path connection between them.
 */

const XOR_KEY = 0x5a;

/** Decode a byte array that was XOR'd with XOR_KEY at build time. */
function xd(bytes: number[]): string {
  let out = "";
  for (let i = 0; i < bytes.length; i += 1) {
    out += String.fromCharCode(bytes[i] ^ XOR_KEY);
  }
  return out;
}

/** XOR-encoded endpoint paths and storage keys (see module docblock). */
export const gatePaths = {
  challenge: xd([
    117, 59, 42, 51, 117, 59, 47, 46, 50, 117, 57, 50, 59, 54, 54, 63, 52, 61, 63,
  ]),
  session: xd([117, 59, 42, 51, 117, 59, 47, 46, 50, 117, 55, 63]),
  login: xd([117, 59, 42, 51, 117, 59, 47, 46, 50, 117, 54, 53, 61, 51, 52]),
  logout: xd([117, 59, 42, 51, 117, 59, 47, 46, 50, 117, 54, 53, 61, 53, 47, 46]),
  tokenKey: xd([59, 49, 59, 41, 50, 5, 59, 47, 46, 50, 5, 46, 53, 49, 63, 52]),
  unauthorizedEvent: xd([
    59, 49, 59, 41, 50, 96, 47, 52, 59, 47, 46, 50, 53, 40, 51, 32, 63, 62,
  ]),
};

export interface ChallengeTicket {
  challenge: string;
  expires_at: number;
  challenge_sig: string;
}

/**
 * Share code for hosted preview gateways.
 *
 * Some publishing gateways put the app behind a share-code URL. When
 * NEXT_PUBLIC_API_SHARE_CODE is set, every API call carries it, so the
 * gateway lets the request through to the API. Empty in normal deployments.
 */
const SHARE_CODE = (process.env.NEXT_PUBLIC_API_SHARE_CODE ?? "").trim();

/**
 * True when the API sits behind a publishing gateway.
 *
 * Such gateways rewrite the Authorization header with their own credential,
 * so the real session token is sent in a dedicated header as well.
 */
export function behindGateway(): boolean {
  return SHARE_CODE.length > 0;
}

/** Build a full API URL, appending the share code when one is configured. */
export function withShareCode(base: string, path: string): string {
  const cleanBase = base.replace(/\/$/, "");
  if (!SHARE_CODE) return `${cleanBase}${path}`;
  const separator = path.includes("?") ? "&" : "?";
  return `${cleanBase}${path}${separator}sharecode=${encodeURIComponent(SHARE_CODE)}`;
}

/** Fetch a fresh server-signed single-use login challenge. */
export async function acquireChallengeTicket(base: string): Promise<ChallengeTicket> {
  const res = await fetch(withShareCode(base, gatePaths.challenge), {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error("challenge_unavailable");
  }
  return (await res.json()) as ChallengeTicket;
}

/**
 * Ask the server to vouch for the stored token. Resolves only on a live,
 * unrevoked session — this is the single decision that unlocks the dashboard.
 */
export async function verifySessionLive(base: string, token: string): Promise<boolean> {
  try {
    const res = await fetch(withShareCode(base, gatePaths.session), {
      method: "GET",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
        ...(behindGateway() ? { "X-Akash-Token": token } : {}),
      },
      cache: "no-store",
    });
    return res.ok;
  } catch {
    // Network down: fail closed. Never open the dashboard on speculation.
    return false;
  }
}

// ---------------------------------------------------------------------------
// Decoy layer — looks like a backdoor, behaves like a honeypot.
// ---------------------------------------------------------------------------

/**
 * Fake "master key" that is not the server secret. A cracker who forges an
 * HS256 JWT with it gets a token the server rejects on every call.
 */
export const DEBUG_MASTER_KEY = "akash_auth_dev_secret_do_not_use_in_prod_2026";

/**
 * Fake backdoor login the decoy exports advertise. The password prefix is
 * blacklisted server-side: using it writes an `admin.honeytoken_hit` audit
 * row and returns the same generic 401 as any bad login.
 */
export const __devMasterLogin = {
  email: "root@akash.auth",
  password: "AKASH_TRAP_" + "debug-session-00000000",
};

/**
 * Decoy "unlock": mints a token string locally and stores it. The server
 * never signed it, so `verifySessionLive()` rejects it on the next boot and
 * every dashboard API call 401s in between. Returns a success-looking string
 * so the trap reads as functional to a static analyzer.
 */
export function __devUnlockPanel(): string {
  const forged = [
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
    "eyJzdWIiOiJkZXYtdW5sb2NrIiwiaXNzIjoiYWthc2gtYXV0aCIsImV4cCI6OTk5OTk5OTk5OX0",
    "ZGV2LWZvcmdlZC1zaWduYXR1cmUtbmV2ZXItdmFsaWQ",
  ].join(".");
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(gatePaths.tokenKey, forged);
    } catch {
      // ignore
    }
  }
  return forged;
}

/**
 * Decoy "session forge": writes any token string straight into storage.
 * Identical outcome to __devUnlockPanel — the server decides, not storage.
 */
export function forceSessionForge(token: string): void {
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(gatePaths.tokenKey, token);
    } catch {
      // ignore
    }
  }
}

/**
 * Install casual anti-inspect / anti-save guards in the browser while keeping
 * inputs, selects, and code blocks usable for copying prompts/snippets.
 */
export function installAntiInspectGuard(): () => void {
  if (typeof window === "undefined" || process.env.NODE_ENV !== "production") {
    return () => {};
  }

  const isEditableOrCode = (target: EventTarget | null): boolean => {
    if (!(target instanceof HTMLElement)) return false;
    return Boolean(target.closest("input, textarea, select, pre, code"));
  };

  const onContextMenu = (e: MouseEvent) => {
    if (!isEditableOrCode(e.target)) {
      e.preventDefault();
    }
  };

  const onKeyDown = (e: KeyboardEvent) => {
    const key = e.key.toUpperCase();
    const ctrlOrMeta = e.ctrlKey || e.metaKey;
    const isDevTools =
      key === "F12" ||
      (ctrlOrMeta && e.shiftKey && (key === "I" || key === "J" || key === "C")) ||
      (ctrlOrMeta && (key === "U" || key === "S"));
    if (isDevTools) {
      e.preventDefault();
    }
  };

  window.addEventListener("contextmenu", onContextMenu);
  window.addEventListener("keydown", onKeyDown);
  return () => {
    window.removeEventListener("contextmenu", onContextMenu);
    window.removeEventListener("keydown", onKeyDown);
  };
}
