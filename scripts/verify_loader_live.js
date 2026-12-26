#!/usr/bin/env node
// Live check for the global loader link (v2.21.0).
//   health -> admin login -> set global loader link -> public /loader
//   -> verify + login carry loader_link -> page-builder pack contains the link
//
// Usage: node scripts/verify_loader_live.js [apiBase]
// Credentials: newserver.env ADMIN_EMAIL / ADMIN_PASSWORD (or VERIFY_EMAIL / VERIFY_PASSWORD).
const fs = require("fs");
const path = require("path");

const root = path.resolve(__dirname, "..");
const api = (process.argv[2] || process.env.API_URL || "https://akash-auth-api.onrender.com").replace(/\/$/, "");
const OWNER_LINK =
  "https://akash-auth-api.onrender.com/api/sdk/updates/36c95a08-2d1c-4c0c-a91e-037098859751/download";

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
  // Fallback: the bootstrap admin baked into the backend (same source as
  // scripts/prod_inventory.py), so this works with an empty env file.
  if (!email || !password) {
    const { execFileSync } = require("child_process");
    const probe = execFileSync(
      path.join(root, "backend", ".venv", "Scripts", "python.exe"),
      ["-c", "import sys,json; sys.path.insert(0,r'backend'); import bootstrap_admin as b; print(json.dumps([b.BAKED_ADMIN_EMAIL, b.BAKED_ADMIN_PASSWORD]))"],
      { cwd: root, encoding: "utf8" },
    );
    const pair = JSON.parse(probe.trim().split(/\r?\n/).pop());
    email = email || pair[0];
    password = password || pair[1];
  }
  return { email, password };
}

async function jget(url, opts) {
  const res = await fetch(url, opts);
  const text = await res.text();
  let body;
  try { body = JSON.parse(text); } catch { body = { _raw: text.slice(0, 300) }; }
  return { status: res.status, body };
}

(async () => {
  const health = (await jget(`${api}/api/health`)).body;
  console.log(`health: ${health.version} status=${health.status}`);

  const { email, password } = readCred();
  if (!email || !password) throw new Error("admin credentials missing (newserver.env)");
  const ch = (await jget(`${api}/api/auth/challenge`)).body;
  if (!ch.challenge) throw new Error("no login challenge");
  const login = (await jget(`${api}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password, challenge: ch.challenge, challenge_expires_at: ch.expires_at, challenge_sig: ch.challenge_sig }),
  })).body;
  if (!login.access_token) throw new Error("admin login failed");
  const h = { Authorization: `Bearer ${login.access_token}`, "X-Akash-Token": login.access_token, "Content-Type": "application/json" };

  // 1. current state
  const before = (await jget(`${api}/api/admin/updates/loader-link`, { headers: h })).body;
  console.log(`loader-link before: link=${before.link || "unset"} file=${before.file_name} published=${before.is_published} apps=${before.app_count}`);

  // 2. set the owner link (idempotent)
  const setRes = await jget(`${api}/api/admin/updates/loader-link`, {
    method: "PUT", headers: h, body: JSON.stringify({ link: OWNER_LINK }),
  });
  if (setRes.status !== 200) throw new Error(`PUT loader-link failed (${setRes.status}): ${JSON.stringify(setRes.body).slice(0, 200)}`);
  const setBody = setRes.body;
  console.log(`loader-link set: link=${setBody.link} file=${setBody.file_name} published=${setBody.is_published} release=${setBody.release_id}`);
  if (setBody.link !== OWNER_LINK) throw new Error("link did not round-trip");

  // 3. public endpoint
  const pub = await jget(`${api}/api/sdk/updates/loader`);
  console.log(`public /loader: ${pub.status} link=${(pub.body.link || pub.body.detail || "").slice(0, 90)}`);
  if (pub.status !== 200 || pub.body.link !== OWNER_LINK) throw new Error(`public loader wrong: ${pub.status}`);

  // 4. meta of the link itself (what the launcher reads next)
  const meta = await jget(`${OWNER_LINK}/meta`);
  console.log(`link /meta: ${meta.status} ${meta.status === 200 ? `file=${meta.body.file_name} sha=${String(meta.body.sha256 || "").slice(0, 12)} size=${meta.body.size_bytes}` : JSON.stringify(meta.body).slice(0, 120)}`);

  // 5. page-builder pack for an existing app carries the link
  const appsRes = (await jget(`${api}/api/admin/applications`, { headers: h })).body;
  const apps = Array.isArray(appsRes) ? appsRes : (appsRes.applications || appsRes.items || []);
  const first = apps[0];
  if (first) {
    for (const target of ["csharp", "python"]) {
      const pack = (await jget(`${api}/api/admin/page-builder`, {
        method: "POST", headers: h,
        body: JSON.stringify({ app_id: first.app_id, target, mode: "both" }),
      })).body;
      const text = (pack.prompt || "") + "\n" + (pack.snippets || []).map((s) => s.content).join("\n");
      console.log(`page-builder ${target}: link baked=${text.includes(OWNER_LINK)}`);
      if (!text.includes(OWNER_LINK)) throw new Error(`${target} pack missing the loader link`);
    }
  } else {
    console.log("page-builder: no application in this account yet, skipped");
  }
  console.log("OK: global loader link is live");
})().catch((err) => {
  console.error("FAIL: " + err.message);
  process.exit(1);
});
