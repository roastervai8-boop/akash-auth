#!/usr/bin/env node
// Verify the live NEW backend end-to-end without a share code:
//   health version -> admin challenge+login -> me -> applications/keys counts
//   -> create a temp app -> SDK login -> heartbeat -> bump version -> assert
//   old EXE is KILLED by default (valid=false, reason=OUTDATED_VERSION) -> cleanup.
// Usage: node scripts/verify_live.js <apiBase> [expectedVersion] [shareCode]
//   credentials come from env VERIFY_EMAIL / VERIFY_PASSWORD or
//   newserver.env ADMIN_EMAIL / ADMIN_PASSWORD, or existing args.
const fs = require("fs");
const path = require("path");
const root = path.resolve(__dirname, "..");

const api = (process.argv[2] || process.env.API_URL || "").replace(/\/$/, "");
const expected = process.argv[3] || "";
const share = (process.argv[4] || process.env.API_SHARE_CODE || "").trim();
if (!api) {
  console.error("usage: verify_live.js <apiBase> [expectedVersion] [shareCode]");
  process.exit(2);
}
const q = (p) => (share ? `${api}${p}${p.includes("?") ? "&" : "?"}sharecode=${encodeURIComponent(share)}` : `${api}${p}`);

function readCred() {
  let email = process.env.VERIFY_EMAIL || process.env.ADMIN_EMAIL || "";
  let password = process.env.VERIFY_PASSWORD || process.env.ADMIN_PASSWORD || "";
  const file = path.join(root, "newserver.env");
  if ((!email || !password) && fs.existsSync(file)) {
    const txt = fs.readFileSync(file, "utf8");
    const pick = (k) => (txt.match(new RegExp(`^${k}=(.*)$`, "m")) || [])[1];
    email = email || (pick("ADMIN_EMAIL") || "").trim();
    password = password || (pick("ADMIN_PASSWORD") || "").trim();
  }
  return { email, password };
}

async function json(res) {
  const text = await res.text();
  try { return JSON.parse(text); } catch { return { _raw: text.slice(0, 300), _status: res.status }; }
}

(async () => {
  // 1. health
  const health = await json(await fetch(q("/api/health")));
  console.log(`health: ${JSON.stringify(health)}`);
  if (health.status !== "ok") throw new Error("health not ok");
  if (expected && health.version !== expected) {
    throw new Error(`API version mismatch: live=${health.version} expected=${expected}`);
  }

  // 2. admin login (challenge ticket)
  const { email, password } = readCred();
  if (email && password) {
    const ch = await json(await fetch(q("/api/auth/challenge")));
    if (!ch.challenge) throw new Error("no login challenge: " + JSON.stringify(ch));
    const loginRes = await fetch(q("/api/auth/login"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, challenge: ch.challenge, challenge_expires_at: ch.expires_at, challenge_sig: ch.challenge_sig }),
    });
    const login = await json(loginRes);
    if (!login.access_token) throw new Error(`admin login failed (${loginRes.status}): ${JSON.stringify(login).slice(0, 200)}`);
    const h = { Authorization: `Bearer ${login.access_token}`, "X-Akash-Token": login.access_token };
    const me = await json(await fetch(q("/api/auth/me"), { headers: h }));
    if (!me.email) throw new Error("me failed: " + JSON.stringify(me).slice(0, 200));
    console.log(`admin login: ok (${me.email})`);
    for (const name of ["applications", "keys"]) {
      const res = await fetch(q(`/api/admin/${name}`), { headers: h });
      const data = await json(res);
      if (!res.ok || !Array.isArray(data)) throw new Error(`${name} list failed (${res.status})`);
      console.log(`${name}: ${data.length}`);
    }

    // 3. version kill-switch probe with a temporary app + key
    const appName = `__verify_${Date.now()}`;
    const created = await json(await fetch(q("/api/admin/applications"), {
      method: "POST", headers: { ...h, "Content-Type": "application/json" },
      body: JSON.stringify({ name: appName, version: "1.0.0" }),
    }));
    if (!created.app_id) throw new Error("temp app create failed: " + JSON.stringify(created).slice(0, 200));
    const appId = created.app_id;
    const key = await json(await fetch(q("/api/admin/keys"), {
      method: "POST", headers: { ...h, "Content-Type": "application/json" },
      body: JSON.stringify({ application_id: appId, label: "verify", duration: "1d", device_limit: 1 }),
    }));
    if (!key.key_string) throw new Error("temp key create failed: " + JSON.stringify(key).slice(0, 200));

    const device = "verify-device-" + Date.now();
    const sdkLogin = await json(await fetch(q("/api/sdk/auth/login"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ app_id: appId, key_string: key.key_string, username: "verify@user.local", device_id: device, platform: "python", app_version: "1.0.0", client_nonce: "n" + Date.now() }),
    }));
    if (!sdkLogin.session_token) throw new Error("sdk login failed: " + JSON.stringify(sdkLogin).slice(0, 200));

    const hb = await json(await fetch(q("/api/sdk/auth/heartbeat"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ app_id: appId, session_token: sdkLogin.session_token, device_id: device, app_version: "1.0.0", client_nonce: "hb" + Date.now() }),
    }));
    if (hb.valid !== true) throw new Error("heartbeat should be valid before bump: " + JSON.stringify(hb).slice(0, 200));

    // bump version -> default hard kill-switch must kill the running EXE
    const bump = await json(await fetch(q(`/api/admin/applications/${created.id || appId}`), {
      method: "PATCH", headers: { ...h, "Content-Type": "application/json" },
      body: JSON.stringify({ version: "1.0.1" }),
    }));
    if (bump.version !== "1.0.1") throw new Error("version bump failed: " + JSON.stringify(bump).slice(0, 200));
    if (bump.old_version_allowed !== false) throw new Error("old_version_allowed must default to false");
    const hbAfter = await json(await fetch(q("/api/sdk/auth/heartbeat"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ app_id: appId, session_token: sdkLogin.session_token, device_id: device, app_version: "1.0.0", client_nonce: "hb2" + Date.now() }),
    }));
    if (hbAfter.valid !== false || hbAfter.reason !== "OUTDATED_VERSION") {
      throw new Error("version bump did NOT kill old EXE: " + JSON.stringify(hbAfter).slice(0, 200));
    }
    console.log(`kill-switch: ok (old EXE invalid after bump: ${hbAfter.reason}, required=${hbAfter.required_version})`);

    // cleanup temp app (cascades key/sessions/devices)
    const del = await fetch(q(`/api/admin/applications/${created.id || appId}`), { method: "DELETE", headers: h });
    if (!del.ok) throw new Error("temp app cleanup failed: " + del.status);
    console.log("temp app cleaned up");
  } else {
    console.log("admin login: skipped (no ADMIN_EMAIL / ADMIN_PASSWORD provided)");
  }

  console.log("LIVE VERIFY: OK");
})().catch((e) => {
  console.error("LIVE VERIFY FAILED: " + e.message);
  process.exit(1);
});
