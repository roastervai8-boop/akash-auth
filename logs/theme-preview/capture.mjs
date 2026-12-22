import { spawn } from "child_process";
import fs from "fs";
import http from "http";

const CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe";
const OUT = "C:/Users/AKASH/Desktop/keyauth by akash/logs/theme-preview";

function get(url) {
  return new Promise((res, rej) => {
    http.get(url, (r) => { let d = ""; r.on("data", c => d += c); r.on("end", () => res(d)); }).on("error", rej);
  });
}
async function waitFor(fn, tries = 40) {
  for (let i = 0; i < tries; i++) {
    try { return await fn(); } catch { await new Promise(r => setTimeout(r, 250)); }
  }
  throw new Error("timeout");
}

const shots = [
  { file: "login2-light.png", path: "/", theme: "light" },
  { file: "login2-dark.png", path: "/", theme: "dark" },
  { file: "reseller2-light.png", path: "/reseller.html", theme: "light" },
  { file: "reseller2-dark.png", path: "/reseller.html", theme: "dark" },
];

for (const s of shots) {
  const port = 9222 + Math.floor(Math.random() * 500);
  const profile = `C:/Users/AKASH/AppData/Local/Temp/ctp-${s.file.replace(/\W/g, "")}`;
  fs.rmSync(profile, { recursive: true, force: true });
  const proc = spawn(CHROME, [
    "--headless=new", "--disable-gpu", "--hide-scrollbars", "--window-size=1440,1100",
    `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
    "--no-first-run", "--no-default-browser-check", "about:blank",
  ], { stdio: "ignore" });

  const targets = await waitFor(async () => {
    const list = JSON.parse(await get(`http://127.0.0.1:${port}/json/list`));
    const t = list.find(x => x.type === "page");
    if (!t) throw new Error("no page");
    return t;
  });

  const ws = new WebSocket(targets.webSocketDebuggerUrl);
  let id = 0;
  const pending = new Map();
  ws.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  };
  await new Promise(r => ws.onopen = r);
  const send = (method, params = {}) => new Promise(res => { const i = ++id; pending.set(i, res); ws.send(JSON.stringify({ id: i, method, params })); });

  await send("Page.enable");
  await send("Runtime.enable");
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  await send("Page.navigate", { url: `http://127.0.0.1:4173${s.path}` });
  await new Promise(r => setTimeout(r, 3500));
  await send("Runtime.evaluate", { expression: `localStorage.setItem("akash_theme", "${s.theme}"); location.reload();` });
  await new Promise(r => setTimeout(r, 6000));
  const themeAttr = await send("Runtime.evaluate", { expression: "document.documentElement.getAttribute('data-theme')", returnByValue: true });
  const shot = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true });
  fs.writeFileSync(`${OUT}/${s.file}`, Buffer.from(shot.result.data, "base64"));
  console.log("ok", s.file, "theme=", themeAttr.result.result.value);
  const toggle = await send("Runtime.evaluate", { expression: `[...document.querySelectorAll('button[title="Night mode"],button[title="Day mode"]')].map(b=>b.title+"|pressed="+b.getAttribute('aria-pressed')+"|cls="+b.className).join(" ;; ")`, returnByValue: true });
  console.log("   toggle:", toggle.result.result.value);
  ws.close();
  proc.kill();
  await new Promise(r => setTimeout(r, 400));
}
