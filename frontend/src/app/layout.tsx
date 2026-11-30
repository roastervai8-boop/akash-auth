import type { Metadata } from "next";
import "./globals.css";
import { StatusBadge } from "@/components/StatusBadge";

export const metadata: Metadata = {
  title: "AKASH AUTH — Universal License Authentication",
  description: "Minimal, server-side license authentication for modern applications.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">
        <header className="border-b border-white/5 bg-black/20">
          <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-4 sm:px-6 lg:px-8">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-violet-500 to-blue-500 shadow-lg shadow-violet-500/20">
                <span className="text-sm font-bold text-white">A</span>
              </div>
              <div className="leading-tight">
                <div className="text-sm font-semibold tracking-wide text-white">AKASH AUTH</div>
                <div className="text-[10px] uppercase tracking-[0.2em] text-slate-500">Identity layer</div>
              </div>
            </div>
            <StatusBadge />
          </div>
        </header>
        {children}
        <footer className="border-t border-white/5 px-4 py-6 text-center text-xs text-slate-600">
          AKASH AUTH · Universal license authentication
        </footer>
      </body>
    </html>
  );
}
