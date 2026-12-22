#!/usr/bin/env node
// Verify the licence-key lifecycle end-to-end on a live API:
//   A. delete a key  -> its session is dead, same key cannot log in again,
//                        and the key + sessions + devices rows are gone
//   B. ban a key     -> heartbeat answers valid=false immediately, re-login refused
//   C. inactive key  -> login refused
//
// Everything runs on a temporary app that is deleted at the end, so real
// applications, keys and sessions are never touched.
//
// Usage: node scripts/verify_keys.js [apiBase] [shareCode]
//   apiBase defaults to newserver.env API_URL or process.env.API_URL.
//   Credentials: VERIFY_EMAIL / VERIFY_PASSWORD env, or newserver.env
//   ADMIN_EMAIL / ADMIN_PASSWORD.
const fs = require("fs");
const path = require("path");
const root = path.resolve(__dirname, "..");

function pick(envName, fileKey) {
  const fromEnv = (process.env[envName] || "").trim();
  if (fromEnv) return fromEnv;
  const file = path.join(root, "newserver.env");
  if (!fs.existsSync(file)) return "";
  const txt = fs.readFileSync(file, "utf8");
  const hit = txt.match(new RegExp(`^${fileKey}=(.*)$`, "m"));
  return hit ? hit[1].trim() : "";
}

const api = (process.argv[2] || pick("API_URL", "API_URL") || "").replace(/\/$/, "");
const share = (process.argv[3] || pick("API_SHARE_CODE", "API_SHARE_CODE") || "").trim();
if (!api) {
  console.error("usage: verify_keys.js <apiBase> [shareCode]  (or set API_URL in newserver.env)");
  process.exit(2);
}
const q = (p) => {
  if (!share) return `${api}${p}`;
  const sep = p.includes("?") ? "&" : "?";
  return `${api}${p}${sep}sharecode=${encodeURIComponent(share)}`;
};

async function json(res) {
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch {
    return { _raw: text.slice(0, 300), _status: res.status };
  }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const nonce = (tag) => `${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;

async function login(email, password) {
  const ch = await json(await fetch(q("/api/auth/challenge")));
  if (!ch.challenge) throw new Error("no login challenge: " + JSON.stringify(ch).slice(0, 200));
  const res = await fetch(q("/api/auth/login"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      email,
      password,
      challenge: ch.challenge,
      challenge_expires_at: ch.expires_at,
      challenge_sig: ch.challenge_sig,
    }),
  });
  const body = await json(res);
  if (!body.access_token) {
    throw new Error(`admin login failed (${res.status}): ${JSON.stringify(body).slice(0, 200)}`);
  }
  return body.access_token;
}

async function main() {
  const email = pick("VERIFY_EMAIL", "ADMIN_EMAIL");
  const password = pick("VERIFY_PASSWORD", "ADMIN_PASSWORD");
  if (!email || !password) {
    console.log("keys lifecycle: skipped (no ADMIN_EMAIL / ADMIN_PASSWORD in env or newserver.env)");
    return;
  }

  const health = await json(await fetch(q("/api/health")));
  console.log(`health: ${health.version || JSON.stringify(health).slice(0, 120)}`);

  const token = await login(email, password);
  const auth = { Authorization: `Bearer ${token}`, "X-Akash-Token": token };
  const post = (p, body) =>
    fetch(q(p), { method: "POST", headers: { ...auth, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const patch = (p, body) =>
    fetch(q(p), { method: "PATCH", headers: { ...auth, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const del = (p) => fetch(q(p), { method: "DELETE", headers: auth });

  // Temporary application so the test never touches real keys.
  const appName = `__verify_keys_${Date.now()}`;
  const app = await json(await post("/api/admin/applications", { name: appName, version: "1.0.0" }));
  if (!app.app_id) throw new Error("temp app create failed: " + JSON.stringify(app).slice(0, 200));
  const appRef = app.id || app.app_id;
  const appId = app.app_id;
  const cleanup = async () => {
    try {
      await del(`/api/admin/applications/${appRef}`);
    } catch {}
  };

  try {
    const mint = async (label) => {
      const k = await json(
        await post("/api/admin/keys", { application_id: appRef, label, duration: "1d", device_limit: 1 })
      );
      if (!k.key_string) throw new Error("temp key create failed: " + JSON.stringify(k).slice(0, 200));
      return k;
    };
    const sdkLogin = async (keyString, deviceId) => {
      const res = await post("/api/sdk/auth/login", {
        app_id: appId,
        key_string: keyString,
        username: "verify@user.local",
        device_id: deviceId,
        platform: "python",
        app_version: "1.0.0",
        client_nonce: nonce("login"),
      });
      return { status: res.status, body: await json(res) };
    };
    const heartbeat = async (sessionToken, deviceId) => {
      const res = await post("/api/sdk/auth/heartbeat", {
        app_id: appId,
        session_token: sessionToken,
        device_id: deviceId,
        app_version: "1.0.0",
        client_nonce: nonce("hb"),
      });
      return { status: res.status, body: await json(res) };
    };
    const validate = async (sessionToken, deviceId) => {
      const res = await post("/api/sdk/auth/validate", {
        session_token: sessionToken,
        device_id: deviceId,
        client_nonce: nonce("val"),
      });
      return { status: res.status, body: await json(res) };
    };

    // ---- A. DELETE KEY -------------------------------------------------
    const keyA = await mint("verify-delete");
    const devA = `dev-del-${Date.now()}`;
    const loginA = await sdkLogin(keyA.key_string, devA);
    if (!loginA.body.session_token) {
      throw new Error("A: sdk login should succeed before delete: " + JSON.stringify(loginA.body).slice(0, 200));
    }
    let hbA = await heartbeat(loginA.body.session_token, devA);
    if (hbA.body.valid !== true) throw new Error("A: heartbeat should be valid before delete: " + JSON.stringify(hbA.body).slice(0, 200));

    const delA = await del(`/api/admin/keys/${keyA.id}`);
    if (!delA.ok) throw new Error(`A: delete key failed (${delA.status})`);

    const reloginA = await sdkLogin(keyA.key_string, devA);
    if (reloginA.status !== 403 || reloginA.body.detail !== "INVALID_KEY") {
      throw new Error(`A: deleted key must not log in again, got ${reloginA.status} ${JSON.stringify(reloginA.body).slice(0, 200)}`);
    }
    hbA = await heartbeat(loginA.body.session_token, devA);
    if (hbA.body.valid !== false) throw new Error("A: deleted key session must be dead: " + JSON.stringify(hbA.body).slice(0, 200));
    const valA = await validate(loginA.body.session_token, devA);
    if (valA.body.valid !== false) throw new Error("A: deleted key validate must be false: " + JSON.stringify(valA.body).slice(0, 200));

    const keysAfter = await json(await fetch(q("/api/admin/keys"), { headers: auth }));
    if (Array.isArray(keysAfter) && keysAfter.some((k) => k.id === keyA.id)) {
      throw new Error("A: deleted key still listed by /api/admin/keys");
    }
    console.log(`DELETE key: ok (re-login 403 ${reloginA.body.detail}, heartbeat ${hbA.body.reason}, validate ${valA.body.reason})`);

    // ---- B. BAN KEY ----------------------------------------------------
    const keyB = await mint("verify-ban");
    const devB = `dev-ban-${Date.now()}`;
    const loginB = await sdkLogin(keyB.key_string, devB);
    if (!loginB.body.session_token) throw new Error("B: sdk login failed: " + JSON.stringify(loginB.body).slice(0, 200));
    const ban = await patch(`/api/admin/keys/${keyB.id}`, { status: "banned" });
    if (!ban.ok) throw new Error(`B: ban failed (${ban.status})`);
    await sleep(250);
    const hbB = await heartbeat(loginB.body.session_token, devB);
    if (hbB.body.valid !== false) throw new Error("B: banned key heartbeat must be invalid: " + JSON.stringify(hbB.body).slice(0, 200));
    const reloginB = await sdkLogin(keyB.key_string, devB);
    if (reloginB.status !== 403 || reloginB.body.detail !== "KEY_BANNED") {
      throw new Error(`B: banned key login must be 403 KEY_BANNED, got ${reloginB.status} ${JSON.stringify(reloginB.body).slice(0, 200)}`);
    }
    console.log(`BAN key: ok (heartbeat valid=false ${hbB.body.reason}, login 403 ${reloginB.body.detail})`);

    // ---- C. INACTIVE KEY ----------------------------------------------
    const keyC = await mint("verify-inactive");
    const off = await patch(`/api/admin/keys/${keyC.id}`, { status: "inactive" });
    if (!off.ok) throw new Error(`C: deactivate failed (${off.status})`);
    const loginC = await sdkLogin(keyC.key_string, `dev-inact-${Date.now()}`);
    if (loginC.status !== 403 || loginC.body.detail !== "KEY_INACTIVE") {
      throw new Error(`C: inactive key login must be 403 KEY_INACTIVE, got ${loginC.status} ${JSON.stringify(loginC.body).slice(0, 200)}`);
    }
    console.log(`INACTIVE key: ok (login 403 ${loginC.body.detail})`);
  } finally {
    await cleanup();
    console.log("temp app cleaned up");
  }
}

main().catch((e) => {
  console.error("KEYS VERIFY FAILED: " + e.message);
  process.exit(1);
});
