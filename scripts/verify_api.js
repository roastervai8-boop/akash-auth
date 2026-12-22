#!/usr/bin/env node
// Verify a live API: health version, then admin login using the challenge
// ticket and confirm the admin surface answers.
//
// Usage: node scripts/verify_api.js [apiBase] [expectedVersion] [shareCode]
//   apiBase defaults to newserver.env API_URL / process.env.API_URL.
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
const expected = (process.argv[3] || "").trim();
const share = (process.argv[4] || pick("API_SHARE_CODE", "API_SHARE_CODE") || "").trim();
if (!api) {
  console.error("usage: verify_api.js <apiBase> [expectedVersion] [shareCode]");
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

(async () => {
  const health = await json(await fetch(q("/api/health")));
  console.log("health: " + JSON.stringify(health).slice(0, 200));
  if (health.status !== "ok") throw new Error("health not ok");
  if (expected && health.version !== expected) {
    throw new Error(`API version mismatch: live=${health.version} expected=${expected}`);
  }

  const email = pick("VERIFY_EMAIL", "ADMIN_EMAIL");
  const password = pick("VERIFY_PASSWORD", "ADMIN_PASSWORD");
  if (!email || !password) {
    console.log("admin login: skipped (no ADMIN_EMAIL / ADMIN_PASSWORD)");
    console.log("API VERIFY: OK");
    return;
  }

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
  const auth = { Authorization: `Bearer ${body.access_token}`, "X-Akash-Token": body.access_token };
  const me = await json(await fetch(q("/api/auth/me"), { headers: auth }));
  if (!me.email) throw new Error("me failed: " + JSON.stringify(me).slice(0, 200));
  console.log(`admin login: ok (${me.email})`);

  for (const name of ["applications", "keys", "resellers"]) {
    const list = await json(await fetch(q(`/api/admin/${name}`), { headers: auth }));
    if (!Array.isArray(list)) throw new Error(`${name} list failed: ${JSON.stringify(list).slice(0, 200)}`);
    console.log(`${name}: ${list.length}`);
  }
  console.log("API VERIFY: OK");
})().catch((e) => {
  console.error("API VERIFY FAILED: " + e.message);
  process.exit(1);
});
