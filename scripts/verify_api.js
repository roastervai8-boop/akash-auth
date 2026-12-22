// Verify the live API: login with the stored admin credentials and confirm
// recovered applications and license keys are still present. No secrets are
// written to disk; credentials are read from the deploy .env only if present,
// otherwise the known rotated credentials are used.
const base = process.argv[2];
const share = process.argv[3];
const fs = require("fs");
const path = require("path");

function credentials() {
  const envPath = path.join(__dirname, "..", "..", "AppData", "Local", "Temp", "akash-deploy", "backend", ".env");
  let user = "akash123456789";
  let pass = "AkashVault7842TigerRiver936";
  try {
    const text = fs.readFileSync(envPath, "utf8");
    const u = text.match(/^ADMIN_USERNAME=(.+)$/m) || text.match(/^ADMIN_EMAIL=(.+)$/m);
    const p = text.match(/^ADMIN_PASSWORD=(.+)$/m);
    if (u) user = u[1].trim();
    if (p) pass = p[1].trim();
  } catch {}
  return { user, pass };
}

(async () => {
  const { user, pass } = credentials();
  const ch = await (await fetch(`${base}/api/auth/challenge?sharecode=${share}`)).json();
  const body = {
    email: user,
    password: pass,
    challenge: ch.challenge,
    challenge_expires_at: ch.expires_at,
    challenge_sig: ch.challenge_sig,
  };
  const login = await (
    await fetch(`${base}/api/auth/login?sharecode=${share}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
  ).json();
  if (!login.access_token) throw new Error("login failed: " + JSON.stringify(login));
  const headers = {
    Authorization: `Bearer ${login.access_token}`,
    "X-Akash-Token": login.access_token,
  };
  for (const [name, min] of [["applications", 1], ["keys", 1]]) {
    const res = await fetch(`${base}/api/admin/${name}?sharecode=${share}`, { headers });
    const data = await res.json();
    if (!Array.isArray(data) || data.length < min) {
      throw new Error(`${name} verification failed (${res.status}): ${JSON.stringify(data).slice(0, 120)}`);
    }
    console.log(`${name}: ${data.length}`);
  }
  console.log("API login + data: ok");
})().catch((e) => {
  console.error(e.message);
  process.exit(1);
});
