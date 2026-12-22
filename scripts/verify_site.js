// Verify the published site serves the expected version and points at the
// live API rather than a stale host. Fails closed on any mismatch.
const site = process.argv[2];
const version = process.argv[3];
const apiHost = process.argv[4];

(async () => {
  const html = await (await fetch(site + "/")).text();
  if (!html.includes(version)) throw new Error("version not live: " + version);
  const scripts = [...html.matchAll(/src="(\/_next\/static\/[^"]+\.js)"/g)].map((m) => m[1]);
  let api = "none";
  for (const src of scripts) {
    const code = await (await fetch(site + src)).text();
    if (code.includes(apiHost)) api = "ok";
    if (code.includes("akash-auth-api-production")) throw new Error("stale Railway API in bundle");
  }
  if (api !== "ok") throw new Error("live bundle does not reference the live API");
  console.log(`site: v${version}, API ok`);
})().catch((e) => {
  console.error(e.message);
  process.exit(1);
});
