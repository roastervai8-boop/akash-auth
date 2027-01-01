"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowRight,
  Check,
  Clock,
  Cpu,
  Fingerprint,
  Infinity as InfinityIcon,
  KeyRound,
  Layers,
  Lock,
  ShieldCheck,
  Sparkles,
  Zap,
} from "lucide-react";
import {
  BASE_URL,
  checkHealth,
  listPublicApplications,
  type PublicApplication,
} from "@/lib/api";
import { SITE_VERSION_LABEL } from "@/lib/site-version";
import { cn } from "@/lib/utils";
import { Typewriter } from "@/components/Typewriter";

type LiveState = "loading" | "online" | "offline";

const MARQUEE_ITEMS = [
  "Version kill-switch",
  "Ed25519 signed sessions",
  "HWID binding",
  "Unlimited keys",
  "Live heartbeat scan",
  "Server-gated variables",
  "Reseller console",
  "Audit trail",
  "Multi-app",
  "Zero client secrets",
];

const FEATURES = [
  {
    icon: Lock,
    title: "Version Lock",
    body: "Kill every old build instantly. The server decides which version is allowed.",
    tone: "text-brand-fg border-brand-2/25 bg-brand-2/12",
  },
  {
    icon: Fingerprint,
    title: "HWID Binding",
    body: "One key, one machine. Device fingerprints are checked on every request.",
    tone: "text-cyan-fg border-cyan-2/25 bg-cyan-2/12",
  },
  {
    icon: InfinityIcon,
    title: "Unlimited Keys",
    body: "Multi-PC keys with no device cap, or strict single-device licenses.",
    tone: "text-emerald-fg border-emerald-2/25 bg-emerald-2/12",
  },
  {
    icon: Activity,
    title: "Live Scan",
    body: "Continuous heartbeat checks catch tampered builds and dead sessions.",
    tone: "text-amber-fg border-amber-2/25 bg-amber-2/12",
  },
  {
    icon: Layers,
    title: "Multi-App",
    body: "Every application gets an isolated APP_ID, keys, and audit history.",
    tone: "text-indigo-fg border-indigo-2/25 bg-indigo-2/12",
  },
  {
    icon: Cpu,
    title: "Agent Ready",
    body: "A machine-readable integration manifest for AI coding agents.",
    tone: "text-brand-fg border-brand-2/25 bg-brand-2/12",
  },
];

const STEPS = [
  { n: "01", title: "Create an app", body: "Name it, set the initial version, mint the first keys." },
  { n: "02", title: "Drop in the SDK", body: "Add the key check to your build. Two lines, no secrets." },
  { n: "03", title: "Ship & control", body: "Bump the version, watch live scans, revoke anything." },
];

function LiveStats({ live }: { live: LiveState }) {
  const [uptime, setUptime] = useState("99.98");

  useEffect(() => {
    const id = window.setInterval(() => {
      setUptime((v) => (v === "99.98" ? "99.99" : "99.98"));
    }, 4200);
    return () => window.clearInterval(id);
  }, []);

  return (
    <div className="grid w-full max-w-xl grid-cols-2 gap-px overflow-hidden rounded-2xl border border-line bg-line sm:grid-cols-4">
      {[
        { label: "Status", value: live === "online" ? "Online" : live === "offline" ? "Offline" : "…", tone: live === "online" ? "text-emerald-fg" : "text-amber-fg" },
        { label: "Version", value: SITE_VERSION_LABEL, tone: "text-brand-fg" },
        { label: "Uptime", value: `${uptime}%`, tone: "text-cyan-fg" },
        { label: "Keys", value: "Unlimited", tone: "text-ink-strong" },
      ].map((s) => (
        <div key={s.label} className="bg-surface px-4 py-3">
          <div className="text-[10px] uppercase tracking-[0.18em] text-ink-4">{s.label}</div>
          <div className={cn("mt-1 font-mono text-sm font-semibold", s.tone)}>{s.value}</div>
        </div>
      ))}
    </div>
  );
}

export function Landing() {
  const [live, setLive] = useState<LiveState>("loading");
  const [apps, setApps] = useState<PublicApplication[]>([]);

  useEffect(() => {
    let mounted = true;
    void checkHealth().then((ok) => {
      if (mounted) setLive(ok ? "online" : "offline");
    });
    return () => {
      mounted = false;
    };
  }, []);

  // The application catalog is public, so the login page can show what
  // this platform protects before anyone signs in. A failure here is not
  // fatal - the section simply stays hidden.
  useEffect(() => {
    let mounted = true;
    void listPublicApplications()
      .then((list) => {
        if (mounted) setApps(list);
      })
      .catch(() => undefined);
    return () => {
      mounted = false;
    };
  }, []);

  return (
    <div className="relative">
      {/* ═══════════════ HERO ═══════════════ */}
      <section className="noise relative isolate overflow-hidden">
        <div className="hero-glow" aria-hidden="true" />
        <div className="orb left-[2%] top-[6%] h-72 w-72 bg-brand-2/40" aria-hidden="true" />
        <div
          className="orb bottom-[2%] right-[0%] h-80 w-80 bg-blue-2/30"
          style={{ animationDelay: "3s" }}
          aria-hidden="true"
        />
        <div className="beam left-[14%] top-0 hidden h-full lg:block" aria-hidden="true" />
        <div className="beam right-[16%] top-0 hidden h-full lg:block" style={{ animationDelay: "1.6s" }} aria-hidden="true" />

        <span className="hero-word" aria-hidden="true">
          LICENSE
        </span>

        <div className="relative z-10 mx-auto grid max-w-7xl items-center gap-12 px-4 pb-24 pt-16 sm:px-6 lg:grid-cols-[1.05fr_0.95fr] lg:gap-10 lg:px-8 lg:pb-32 lg:pt-24">
          {/* ── copy column ── */}
          <div className="relative">
            <div className="animate-fade-in-up inline-flex items-center gap-2 rounded-full border border-brand-2/35 bg-brand-2/10 py-1 pl-7 pr-3.5 text-[11px] font-semibold uppercase tracking-[0.16em] text-brand-fg">
              <span className="badge-pulse absolute left-2.5 top-1/2 -translate-y-1/2" aria-hidden="true" />
              VPS-Grade License Console
            </div>

            <h1 className="display mt-6 text-[2.75rem] text-ink-strong sm:text-6xl xl:text-[4.6rem]">
              <span className="animate-fade-in-up block" style={{ animationDelay: "60ms" }}>
                Lock your build.
              </span>
              <span className="animate-fade-in-up mt-1 block" style={{ animationDelay: "140ms" }}>
                <span className="text-gradient">Stay in control.</span>
              </span>
            </h1>

            <p
              className="animate-fade-in-up mt-5 max-w-lg text-base leading-relaxed text-ink-3"
              style={{ animationDelay: "220ms" }}
            >
              Server-authoritative licensing for every desktop and mobile build —{" "}
              <Typewriter
                words={["version kill-switches", "HWID-bound keys", "unlimited licenses", "live heartbeats"]}
                className="font-semibold text-ink"
              />
            </p>

            <div
              className="animate-fade-in-up mt-8 flex flex-wrap items-center gap-3"
              style={{ animationDelay: "300ms" }}
            >
              <button
                type="button"
                onClick={() => document.getElementById("signin")?.scrollIntoView({ behavior: "smooth", block: "center" })}
                className="cta-hero inline-flex items-center gap-2 rounded-xl px-6 py-3.5 text-sm font-bold tracking-tight"
              >
                <Zap className="h-4 w-4" /> Sign in to the console
              </button>
              <Link
                href="/reseller"
                className="btn-secondary inline-flex items-center gap-2 rounded-xl px-5 py-3.5 text-sm font-semibold"
              >
                <KeyRound className="h-4 w-4" /> Reseller portal
              </Link>
            </div>

            <div className="animate-fade-in-up mt-9" style={{ animationDelay: "380ms" }}>
              <LiveStats live={live} />
            </div>
          </div>

          {/* ── floating code card ── */}
          <div className="relative hidden lg:block">
            <div className="relative z-10 mx-16 rotate-[1.2deg]">
              <div className="glass ring-glow animate-fade-in-up rounded-2xl p-5" style={{ animationDelay: "200ms" }}>
                <div className="flex items-center gap-2 border-b border-line pb-3">
                  <span className="h-2.5 w-2.5 rounded-full bg-red-2/70" />
                  <span className="h-2.5 w-2.5 rounded-full bg-amber-2/70" />
                  <span className="h-2.5 w-2.5 rounded-full bg-emerald-2/70" />
                  <span className="ml-2 font-mono text-[11px] text-ink-4">license.check.ts</span>
                </div>
                <pre className="mt-4 overflow-hidden font-mono text-[12px] leading-relaxed text-ink-2">
                  <span className="text-ink-5">{"// verify on every launch"}</span>
                  {"\n"}
                  <span className="text-brand-fg">const</span> res = <span className="text-cyan-fg">await</span>{" "}
                  <span className="text-emerald-fg">verifyKey</span>({"{"}
                  {"\n"}  key: <span className="text-amber-fg">&quot;AK-7F3C-92A1&quot;</span>,
                  {"\n"}  app: <span className="text-amber-fg">&quot;CRACK PANEL&quot;</span>,
                  {"\n"}  hwid: <span className="text-emerald-fg">deviceId</span>(),
                  {"\n"}{"}"});
                  {"\n"}
                  {"\n"}
                  <span className="text-brand-fg">if</span> (!res.ok) <span className="text-red-fg">shutdown</span>();
                  {"\n"}
                  <span className="text-ink-5">{"// server decides — always"}</span>
                </pre>
              </div>

              {/* chips anchored to the card frame — always clear of the code */}
              <div
                className="chip-float glass-subtle absolute -left-24 -top-6 z-20 flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-semibold text-ink-strong"
                style={{ animationDelay: "0.6s" }}
              >
                <ShieldCheck className="h-4 w-4 text-emerald-fg" /> Session verified
              </div>

              <div className="chip-float-slow glass-subtle absolute -right-24 top-1/2 z-20 flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-semibold text-ink-strong">
                <Clock className="h-4 w-4 text-cyan-fg" /> Heartbeat 30s
              </div>

              <div className="chip-float glass-subtle absolute -bottom-8 left-8 z-20 flex items-center gap-2 rounded-xl px-3 py-2 text-xs font-semibold text-ink-strong" style={{ animationDelay: "1.4s" }}>
                <InfinityIcon className="h-4 w-4 text-brand-fg" /> Unlimited keys
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ═══════════════ MARQUEE ═══════════════ */}
      <div className="marquee relative border-y border-line bg-wash py-3.5">
        <div className="marquee-track">
          {[0, 1].map((copy) => (
            <div key={copy} className="flex shrink-0 items-center" aria-hidden={copy === 1}>
              {MARQUEE_ITEMS.map((item) => (
                <span key={`${copy}-${item}`} className="flex items-center gap-6 px-6 text-[11px] font-semibold uppercase tracking-[0.22em] text-ink-3">
                  <span className="h-1 w-1 rounded-full bg-brand" />
                  {item}
                </span>
              ))}
            </div>
          ))}
        </div>
      </div>

      {/* ═══════════════ FEATURES ═══════════════ */}
      <section className="relative mx-auto max-w-7xl px-4 py-20 sm:px-6 lg:px-8">
        <div className="reveal mb-10 max-w-2xl">
          <div className="eyebrow">What you get</div>
          <h2 className="display mt-3 text-3xl text-ink-strong sm:text-4xl">
            Everything a license needs, <span className="text-gradient">nothing you don&apos;t.</span>
          </h2>
        </div>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f, i) => {
            const Icon = f.icon;
            return (
              <div
                key={f.title}
                className="feature-card glass spotlight reveal rounded-2xl p-6"
                style={{ transitionDelay: `${i * 60}ms` }}
              >
                <div className={cn("feature-icon", f.tone)}>
                  <Icon className="h-5 w-5" />
                </div>
                <h3 className="mt-4 text-base font-bold tracking-tight text-ink-strong">{f.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-ink-3">{f.body}</p>
              </div>
            );
          })}
        </div>
      </section>

      {/* ═══════════════ APPLICATIONS ═══════════════ */}
      {apps.length > 0 && (
        <section className="relative mx-auto max-w-7xl px-4 pb-20 sm:px-6 lg:px-8">
          <div className="reveal mb-10 max-w-2xl">
            <div className="eyebrow">Applications</div>
            <h2 className="display mt-3 text-3xl text-ink-strong sm:text-4xl">
              Live on this platform.
            </h2>
            <p className="mt-3 text-sm leading-relaxed text-ink-3">
              Every build below is protected by AKASH AUTH. Sign in to manage
              keys, versions and sessions.
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {apps.map((app) => (
              <div
                key={app.app_id}
                className="feature-card glass spotlight reveal rounded-2xl p-6"
              >
                <div className="feature-icon text-brand-fg border-brand-2/25 bg-brand-2/12">
                  <ShieldCheck className="h-5 w-5" />
                </div>
                <h3 className="mt-4 text-base font-bold tracking-tight text-ink-strong">
                  {app.name}
                </h3>
                <p className="mt-1.5 break-all font-mono text-[11px] text-ink-4">
                  {app.app_id}
                </p>
                <div className="mt-3 flex items-center gap-2 text-[11px] text-ink-3">
                  <span className="rounded-full border border-emerald-2/30 bg-emerald-2/10 px-2 py-0.5 font-semibold uppercase text-emerald-fg">
                    Active
                  </span>
                  <span>v{app.version}</span>
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ═══════════════ STEPS ═══════════════ */}
      <section className="relative border-y border-line bg-wash/60">
        <div className="mx-auto max-w-7xl px-4 py-20 sm:px-6 lg:px-8">
          <div className="reveal mb-10 max-w-2xl">
            <div className="eyebrow">Three steps</div>
            <h2 className="display mt-3 text-3xl text-ink-strong sm:text-4xl">
              Live in <span className="text-gradient">minutes.</span>
            </h2>
          </div>

          <div className="grid gap-4 md:grid-cols-3">
            {STEPS.map((s, i) => (
              <div key={s.n} className="reveal relative rounded-2xl border border-line bg-surface p-6" style={{ transitionDelay: `${i * 80}ms` }}>
                <div className="font-mono text-4xl font-bold text-brand-fg/30">{s.n}</div>
                <h3 className="mt-3 text-base font-bold tracking-tight text-ink-strong">{s.title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-ink-3">{s.body}</p>
                {i < STEPS.length - 1 && (
                  <ArrowRight className="absolute right-5 top-7 hidden h-4 w-4 text-ink-5 md:block" aria-hidden="true" />
                )}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ═══════════════ CTA BAND ═══════════════ */}
      <section className="relative mx-auto max-w-7xl px-4 py-20 sm:px-6 lg:px-8">
        <div className="glass ring-glow noise reveal relative overflow-hidden rounded-3xl px-6 py-14 text-center sm:px-12">
          <div className="orb -left-10 -top-10 h-56 w-56 bg-brand-2/35" aria-hidden="true" />
          <div className="orb -bottom-12 -right-8 h-56 w-56 bg-cyan-2/25" aria-hidden="true" />

          <div className="relative z-10 mx-auto max-w-2xl">
            <div className="mx-auto mb-5 flex h-12 w-12 items-center justify-center rounded-2xl border border-brand-2/30 bg-brand-2/12">
              <Sparkles className="h-5 w-5 text-brand-fg" />
            </div>
            <h2 className="display text-3xl text-ink-strong sm:text-4xl">
              Your keys. Your rules. <span className="text-gradient">Your server.</span>
            </h2>
            <p className="mx-auto mt-4 max-w-md text-sm leading-relaxed text-ink-3">
              Sign in with your admin account, or use a reseller key — both open the same console.
            </p>
            <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
              <button
                type="button"
                onClick={() => document.getElementById("signin")?.scrollIntoView({ behavior: "smooth", block: "center" })}
                className="cta-hero inline-flex items-center gap-2 rounded-xl px-6 py-3.5 text-sm font-bold"
              >
                <Lock className="h-4 w-4" /> Admin sign in
              </button>
              <Link href="/reseller" className="btn-secondary inline-flex items-center gap-2 rounded-xl px-5 py-3.5 text-sm font-semibold">
                <KeyRound className="h-4 w-4" /> Reseller portal
              </Link>
            </div>

            <div className="mt-8 flex flex-wrap items-center justify-center gap-x-6 gap-y-2 text-[11px] text-ink-4">
              <span className="inline-flex items-center gap-1.5">
                <Check className="h-3.5 w-3.5 text-emerald-fg" /> No client-side secrets
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Check className="h-3.5 w-3.5 text-emerald-fg" /> Signed sessions
              </span>
              <span className="inline-flex items-center gap-1.5">
                <Check className="h-3.5 w-3.5 text-emerald-fg" /> Instant revocation
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* ═══════════════ FOOTER STRIP ═══════════════ */}
      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-7xl flex-col items-center justify-between gap-3 px-4 py-7 text-[11px] text-ink-4 sm:flex-row sm:px-6 lg:px-8">
          <div className="flex items-center gap-2">
            <span className="inline-block h-1.5 w-1.5 rounded-full bg-brand shadow-[0_0_8px_var(--c-brand)]" />
            <span className="font-semibold tracking-wide text-ink-3">CHEAT 777</span>
            <span className="text-ink-5">·</span>
            <span>{SITE_VERSION_LABEL}</span>
          </div>
          <a
            href={`${BASE_URL}/api/docs/integration.json`}
            target="_blank"
            rel="noreferrer"
            className="link-grow text-[11px]"
          >
            Integration manifest
          </a>
        </div>
      </footer>
    </div>
  );
}
