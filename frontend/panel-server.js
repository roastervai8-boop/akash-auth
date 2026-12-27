#!/usr/bin/env node
/**
 * AKASH AUTH — panel server (Render / Railway / any container host).
 *
 * Why this exists: the panel used to be served as a static bundle by Netlify
 * and talked to the API cross-origin. When the panel runs next to its API on
 * a plain container host there is no CDN in front, so the simplest, most
 * portable setup is one origin:
 *
 *   browser -> https://<panel-host>/           -> Next.js standalone server
 *   browser -> https://<panel-host>/api/*      -> proxied to AKASH_AUTH_API_ORIGIN
 *
 * The frontend is built with NEXT_PUBLIC_API_URL="" so every API call is
 * same-origin ("/api/..."). That removes CORS from the equation entirely and
 * means the panel works on any hostname without rebuilding when the domain
 * changes. Set AKASH_AUTH_API_ORIGIN to point the proxy at the API service.
 */

const http = require("node:http");
const https = require("node:https");
const net = require("node:net");
const path = require("node:path");
const { spawn } = require("node:child_process");

/** Upstream API origin (scheme + host + optional base path), no trailing slash. */
function readApiOrigin() {
  const raw =
    process.env.AKASH_AUTH_API_ORIGIN ||
    process.env.API_ORIGIN ||
    process.env.PUBLIC_API_URL ||
    "https://akash-auth-api.onrender.com";
  return raw.replace(/\/+$/, "");
}

const API_ORIGIN = readApiOrigin();
const upstream = new URL(API_ORIGIN);
const UPSTREAM_PROTOCOL = upstream.protocol === "https:" ? https : http;
const UPSTREAM_HOST = upstream.hostname;
const UPSTREAM_PORT = upstream.port || (upstream.protocol === "https:" ? "443" : "80");
const UPSTREAM_PREFIX = upstream.pathname.replace(/\/+$/, ""); // usually ""

/** Headers that are hop-by-hop or rewritten for the new origin. */
const DROP_REQUEST_HEADERS = new Set([
  "host",
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "content-length",
  "accept-encoding",
]);

function proxyToApi(req, res) {
  const incoming = req.url || "/";
  const targetPath = UPSTREAM_PREFIX + incoming;

  const headers = {};
  for (const [key, value] of Object.entries(req.headers)) {
    if (value === undefined) continue;
    if (DROP_REQUEST_HEADERS.has(key.toLowerCase())) continue;
    headers[key] = value;
  }
  headers.host = upstream.host;
  headers["x-forwarded-host"] = req.headers.host || "";
  headers["x-forwarded-proto"] = "https";
  headers["x-forwarded-for"] = req.socket.remoteAddress || "";
  // Let the API serve plain bytes: fetch() in the browser decompresses
  // transparently, and the body can be large (release uploads).
  headers["accept-encoding"] = "identity";

  const upstreamReq = UPSTREAM_PROTOCOL.request(
    {
      hostname: UPSTREAM_HOST,
      port: UPSTREAM_PORT,
      method: req.method,
      path: targetPath,
      headers,
      timeout: 120_000,
    },
    (upstreamRes) => {
      res.writeHead(upstreamRes.statusCode || 502, upstreamRes.headers);
      upstreamRes.pipe(res);
    },
  );

  upstreamReq.on("timeout", () => {
    upstreamReq.destroy(new Error("upstream timeout"));
  });
  upstreamReq.on("error", (err) => {
    console.error("[panel-proxy] upstream error:", err.message);
    if (!res.headersSent) {
      res.writeHead(502, { "content-type": "application/json" });
    }
    res.end(JSON.stringify({ detail: "AKASH AUTH API is unreachable" }));
  });

  // Stream the request body straight through (multipart uploads included).
  req.pipe(upstreamReq);
}

function main() {
  // Render tells the container which port to bind (PORT=10000). Fall back to
  // 3000 locally. ALWAYS bind the public port on 0.0.0.0: Render's env has
  // HOSTNAME=<container-name> which is not a bindable interface and must not
  // be used here (that is what produced the 502 from Render's proxy). The
  // Next server only listens on loopback, so nothing bypasses the proxy.
  const port = Number(process.env.PORT) || 3000;
  const host = "0.0.0.0";
  const nextHost = "127.0.0.1";

  // The Next standalone server listens on NEXT_PORT; the proxy owns PORT.
  const nextPort = Number(process.env.NEXT_PORT) || port + 1;

  // In the Docker image the Next standalone server lives in ./next; in a
  // local checkout it is ./.next/standalone. Either way, run its server.js.
  const serverDir = process.env.NEXT_APP_DIR
    ? path.resolve(process.env.NEXT_APP_DIR)
    : path.join(__dirname, "next");
  const next = spawn(process.execPath, [path.join(serverDir, "server.js")], {
    cwd: serverDir,
    env: {
      ...process.env,
      PORT: String(nextPort),
      HOSTNAME: "127.0.0.1",
      NODE_ENV: "production",
    },
    stdio: "inherit",
  });

  next.on("exit", (code) => {
    console.error(`[panel] next server exited with code ${code}`);
    process.exit(code ?? 1);
  });

  const server = http.createServer((req, res) => {
    const url = req.url || "/";
    // Everything under /api is the AKASH AUTH API. The panel itself has no
    // server-side /api routes (it is an SPA hitting the backend), so there is
    // no ambiguity.
    if (url === "/api" || url.startsWith("/api/") || url.startsWith("/api?")) {
      proxyToApi(req, res);
      return;
    }

    // Everything else -> the Next.js standalone server.
    const headers = { ...req.headers };
    headers.host = `127.0.0.1:${nextPort}`;
    const proxyReq = http.request(
      {
        hostname: nextHost,
        port: nextPort,
        method: req.method,
        path: url,
        headers,
      },
      (proxyRes) => {
        res.writeHead(proxyRes.statusCode || 500, proxyRes.headers);
        proxyRes.pipe(res);
      },
    );
    proxyReq.on("error", (err) => {
      console.error("[panel] next request error:", err.message);
      if (!res.headersSent) res.writeHead(502, { "content-type": "text/plain" });
      res.end("Bad gateway");
    });
    req.pipe(proxyReq);
  });

  server.listen(port, host, () => {
    console.log(`[panel] listening on http://${host}:${port}  (api -> ${API_ORIGIN})`);
  });
}

// SIGTERM (Render redeploy) -> take the child down with us.
for (const signal of ["SIGTERM", "SIGINT"]) {
  process.on(signal, () => {
    try {
      process.kill(-process.pid, signal);
    } catch {
      /* ignore */
    }
    process.exit(0);
  });
}

main();
