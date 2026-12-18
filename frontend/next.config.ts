import type { NextConfig } from "next";

/**
 * Site-wide security headers.
 *
 * These live here (not only in netlify.toml) because they are applied by the
 * Next.js runtime itself, so they survive any host or base-directory setup.
 * The Netlify root config was ignored when the site's base directory is
 * "frontend", which silently dropped the CSP from production.
 *
 * No 'unsafe-eval' in script-src: production Next.js does not need it, and
 * leaving it in would let any injected script run eval().
 */
/**
 * The API origin the browser is allowed to talk to.
 *
 * Derived from NEXT_PUBLIC_API_URL so a deployment that points at another
 * host (or a publishing gateway) is not silently blocked by the CSP.
 */
const apiOrigin = (() => {
  const raw = process.env.NEXT_PUBLIC_API_URL;
  if (!raw) return "";
  try {
    return new URL(raw).origin;
  } catch {
    return "";
  }
})();

const connectSrc = [
  "'self'",
  "https://*.up.railway.app",
  "https://*.railway.app",
  "http://localhost:8000",
  "http://localhost:8010",
  apiOrigin,
]
  .filter(Boolean)
  .join(" ");

const securityHeaders = [  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  {
    key: "Permissions-Policy",
    value:
      "camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=(), browsing-topics=()",
  },
  {
    key: "Strict-Transport-Security",
    value: "max-age=63072000; includeSubDomains; preload",
  },
  { key: "X-Permitted-Cross-Domain-Policies", value: "none" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  { key: "Cross-Origin-Resource-Policy", value: "same-origin" },
  { key: "X-DNS-Prefetch-Control", value: "off" },
  { key: "X-Download-Options", value: "noopen" },
  { key: "X-Robots-Tag", value: "noindex, nofollow, noarchive, nosnippet, noimageindex" },
  {
    key: "Content-Security-Policy",
    value: [
      "default-src 'self'",
      "script-src 'self' 'unsafe-inline'",
      "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
      "img-src 'self' data: blob:",
      "font-src 'self' data: https://fonts.gstatic.com",
      `connect-src ${connectSrc}`,
      "frame-ancestors 'none'",
      "base-uri 'self'",
      "form-action 'self'",
      "object-src 'none'",
      "upgrade-insecure-requests",
    ].join("; "),
  },
];

const OUTPUT_MODE = process.env.NEXT_OUTPUT_MODE ?? "standalone";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // "standalone" is what the Docker image and the Railway service run.
  // "server" is the plain Next build Netlify's plugin expects.
  // "export" produces the static bundle Netlify can serve as plain files
  // (the panel is client-side only, so a static export needs no server).
  output:
    OUTPUT_MODE === "export" ? "export" : OUTPUT_MODE === "server" ? undefined : "standalone",
  // Optional build-directory override, so a build can run next to another
  // build without one wiping the other.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  experimental: {
    // The build normally runs inside a jest-worker child process. In locked
    // down environments that IPC handshake can stall, so the build can be
    // forced to run in-process with NEXT_NO_BUILD_WORKER=1.
    webpackBuildWorker: process.env.NEXT_NO_BUILD_WORKER === "1" ? false : undefined,
  },
  // Do not advertise the framework: removes the X-Powered-By header.
  poweredByHeader: false,
  // Never ship browser source maps: they would hand the original TypeScript
  // to anyone who asks for a .map file.
  productionBrowserSourceMaps: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: securityHeaders,
      },
    ];
  },
};

export default nextConfig;
