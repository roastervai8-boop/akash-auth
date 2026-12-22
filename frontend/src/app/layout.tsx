import type { Metadata } from "next";
import "./globals.css";
import { StatusBadge } from "@/components/StatusBadge";
import { ThemeProvider } from "@/components/ThemeProvider";
import { ThemeToggle } from "@/components/ThemeToggle";
import { SITE_VERSION_LABEL } from "@/lib/site-version";

export const metadata: Metadata = {
  title: "CHEAT 777 — VPS-Grade License Authentication",
  description: "Server-authoritative license authentication, version lock, and Ed25519 session security.",
  icons: {
    icon: "/logo.webp",
  },
};

/* Runs before first paint so a saved "day" choice never flashes the dark UI. */
const THEME_BOOT_SCRIPT = `try{var t=localStorage.getItem("akash_theme");document.documentElement.setAttribute("data-theme",t==="light"?"light":"dark")}catch(e){document.documentElement.setAttribute("data-theme","dark")}`;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-theme="dark" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: THEME_BOOT_SCRIPT }} />
      </head>
      <body className="min-h-screen antialiased">
        <ThemeProvider>
          <header className="animate-slide-down sticky top-0 z-30 border-b border-line bg-[var(--c-header)] backdrop-blur-2xl">
            {/* gradient hairline under the header */}
            <div className="hairline absolute inset-x-0 bottom-0" aria-hidden="true" />
            <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3.5 sm:px-6 lg:px-8">
              <div className="flex min-w-0 items-center gap-3">
                <div className="logo-tile relative flex h-10 w-10 shrink-0 items-center justify-center overflow-hidden rounded-xl">
                  <img src="/logo.webp" alt="CHEAT 777" className="h-full w-full object-cover" />
                </div>
                <div className="min-w-0 leading-tight">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-bold tracking-wide text-ink-strong">CHEAT&nbsp;777</span>
                    <span className="rounded-md border border-brand-2/30 bg-brand-2/10 px-1.5 py-px text-[9px] font-semibold uppercase tracking-widest text-brand-fg">
                      {SITE_VERSION_LABEL}
                    </span>
                  </div>
                  <div className="text-[10px] uppercase tracking-[0.24em] text-ink-4">
                    Server-Gated Security
                  </div>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <ThemeToggle />
                <StatusBadge />
              </div>
            </div>
          </header>
          {children}
          <footer className="relative border-t border-line px-4 py-7 text-center">
            <div className="mx-auto flex max-w-7xl flex-col items-center gap-2">
              <div className="flex flex-wrap items-center justify-center gap-2 text-xs text-ink-4">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-brand shadow-[0_0_8px_var(--c-brand)]" />
                <span className="font-medium tracking-wide text-ink-3">CHEAT 777</span>
                <span className="rounded-md border border-brand-2/30 bg-brand-2/10 px-1.5 py-px text-[9px] font-semibold uppercase tracking-widest text-brand-fg">
                  {SITE_VERSION_LABEL}
                </span>
                <span className="text-ink-5">·</span>
                <span>Server-authoritative license &amp; version enforcement</span>
              </div>
              <div className="text-[10px] uppercase tracking-[0.2em] text-ink-5">
                Ed25519 · HWID Binding · Version Kill-Switch
              </div>
            </div>
          </footer>
        </ThemeProvider>
      </body>
    </html>
  );
}
