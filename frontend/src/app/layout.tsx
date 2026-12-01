import type { Metadata } from "next";
import "./globals.css";
import { StatusBadge } from "@/components/StatusBadge";

export const metadata: Metadata = {
  title: "AKASH AUTH — VPS-Grade License Authentication",
  description: "Server-authoritative license authentication, version lock, and Ed25519 session security.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <header className="sticky top-0 z-30 border-b border-white/6 bg-[#06080f]/80 backdrop-blur-xl">
          <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3.5 sm:px-6 lg:px-8">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 via-indigo-500 to-blue-500 shadow-lg shadow-violet-500/25">
                <span className="text-sm font-bold text-white">A</span>
              </div>
              <div className="leading-tight">
                <div className="text-sm font-semibold tracking-wide text-white">AKASH AUTH</div>
                <div className="text-[10px] uppercase tracking-[0.22em] text-slate-500">
                  Server-Gated Security
                </div>
              </div>
            </div>
            <StatusBadge />
          </div>
        </header>
        {children}
        <footer className="border-t border-white/6 px-4 py-6 text-center text-xs text-slate-600">
          AKASH AUTH · Server-authoritative license &amp; version enforcement
        </footer>
      </body>
    </html>
  );
}
