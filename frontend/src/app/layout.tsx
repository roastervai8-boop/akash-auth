import type { Metadata } from "next";
import "./globals.css";
import { StatusBadge } from "@/components/StatusBadge";
import { SITE_VERSION_LABEL } from "@/lib/site-version";

export const metadata: Metadata = {
  title: "CHEAT 777 — VPS-Grade License Authentication",
  description: "Server-authoritative license authentication, version lock, and Ed25519 session security.",
  icons: {
    icon: "/logo.webp",
  },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <header className="animate-slide-down sticky top-0 z-30 border-b border-white/8 bg-[#05060d]/75 backdrop-blur-2xl">
          {/* gradient hairline under the header */}
          <div className="hairline absolute inset-x-0 bottom-0" aria-hidden="true" />
          <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3.5 sm:px-6 lg:px-8">
            <div className="flex items-center gap-3">
              <div className="logo-tile relative flex h-10 w-10 items-center justify-center overflow-hidden rounded-xl">
                <img src="/logo.webp" alt="CHEAT 777" className="h-full w-full object-cover" />
              </div>
              <div className="leading-tight">
                <div className="flex items-center gap-2">
                  <span className="text-sm font-bold tracking-wide text-white">CHEAT&nbsp;777</span>
                  <span className="rounded-md border border-violet-500/30 bg-violet-500/10 px-1.5 py-px text-[9px] font-semibold uppercase tracking-widest text-violet-300">
                    {SITE_VERSION_LABEL}
                  </span>
                </div>
                <div className="text-[10px] uppercase tracking-[0.24em] text-slate-500">
                  Server-Gated Security
                </div>
              </div>
            </div>
            <StatusBadge />
          </div>
        </header>
        {children}
        <footer className="relative border-t border-white/8 px-4 py-7 text-center">
          <div className="mx-auto flex max-w-7xl flex-col items-center gap-2">
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <span className="inline-block h-1.5 w-1.5 rounded-full bg-violet-400 shadow-[0_0_8px_rgba(139,92,246,0.8)]" />
              <span className="font-medium tracking-wide text-slate-400">CHEAT 777</span>
              <span className="rounded-md border border-violet-500/30 bg-violet-500/10 px-1.5 py-px text-[9px] font-semibold uppercase tracking-widest text-violet-300">
                {SITE_VERSION_LABEL}
              </span>
              <span className="text-slate-700">·</span>
              <span>Server-authoritative license &amp; version enforcement</span>
            </div>
            <div className="text-[10px] uppercase tracking-[0.2em] text-slate-700">
              Ed25519 · HWID Binding · Version Kill-Switch
            </div>
          </div>
        </footer>
      </body>
    </html>
  );
}
