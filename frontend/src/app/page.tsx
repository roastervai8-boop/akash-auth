"use client";

import { useState } from "react";
import { Cpu, ExternalLink, Globe, KeyRound, LayoutGrid, Link2, ShieldCheck, Terminal } from "lucide-react";
import { BASE_URL } from "@/lib/api";
import { ToastProvider } from "@/components/Toast";
import { LoginGate } from "@/components/LoginGate";
import { ApplicationsPanel } from "@/components/ApplicationsPanel";
import { KeysPanel } from "@/components/KeysPanel";
import { cn } from "@/lib/utils";

type Tab = "applications" | "keys";

const TABS: Array<{ id: Tab; label: string; icon: typeof LayoutGrid }> = [
  { id: "applications", label: "Applications", icon: LayoutGrid },
  { id: "keys", label: "Create Key", icon: KeyRound },
];

function Dashboard() {
  const [tab, setTab] = useState<Tab>("applications");
  const [protocolOpen, setProtocolOpen] = useState(false);

  return (
    <main className="mx-auto max-w-7xl px-4 pb-16 pt-10 sm:px-6 lg:px-8">
      <div className="animate-fade-in-up">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500 to-blue-500 shadow-lg shadow-violet-500/20">
            <ShieldCheck className="h-6 w-6 text-white" />
          </div>
          <div>
            <h1 className="text-3xl font-semibold tracking-tight text-white sm:text-4xl">AKASH AUTH</h1>
            <p className="mt-1 text-sm text-slate-400">
              Universal license authentication for every application.
            </p>
          </div>
        </div>

        <div className="mt-6 flex flex-wrap gap-x-6 gap-y-2 text-xs text-slate-500">
          <span className="inline-flex items-center gap-2">
            <Globe className="h-3.5 w-3.5 text-violet-400" /> Server-side validation
          </span>
          <span className="inline-flex items-center gap-2">
            <Link2 className="h-3.5 w-3.5 text-blue-400" /> Device binding
          </span>
          <span className="inline-flex items-center gap-2">
            <Cpu className="h-3.5 w-3.5 text-indigo-400" /> AI-readable protocol
          </span>
        </div>
      </div>

      <nav className="mt-8 flex gap-2 border-b border-white/8" aria-label="Main navigation">
        {TABS.map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id)}
              className={cn(
                "-mb-px inline-flex items-center gap-2 border-b-2 px-4 py-3 text-sm font-medium transition",
                active
                  ? "border-violet-500 text-white"
                  : "border-transparent text-slate-500 hover:text-slate-300",
              )}
            >
              <Icon className="h-4 w-4" />
              {item.label}
            </button>
          );
        })}
      </nav>

      <div className="mt-8">
        {tab === "applications" ? <ApplicationsPanel /> : <KeysPanel />}
      </div>

      <div className="glass mt-10 overflow-hidden rounded-2xl">
        <button
          type="button"
          onClick={() => setProtocolOpen((current) => !current)}
          className="flex w-full items-center justify-between gap-4 px-6 py-5 text-left"
        >
          <div className="flex items-center gap-3">
            <Terminal className="h-4 w-4 text-violet-300" />
            <div>
              <div className="text-sm font-semibold text-white">Protocol for AI agents</div>
              <div className="mt-0.5 text-xs text-slate-400">
                Machine-readable integration contract for C++, C#, Android, Python and more.
              </div>
            </div>
          </div>
          <span className="text-xs text-slate-500">{protocolOpen ? "Hide" : "Read"}</span>
        </button>
        {protocolOpen && (
          <div className="animate-fade-in border-t border-white/8 px-6 py-5 text-sm leading-relaxed text-slate-400">
            <p>
              Give your credentials to an AI coding agent and ask it to fetch{" "}
              <code className="rounded bg-black/40 px-1.5 py-0.5 font-mono text-xs text-violet-200">
                {BASE_URL}/api/integration/manifest
              </code>
              . The manifest defines initialization, license verification, user authentication,
              session and device validation, reason codes and per-language guidance.
            </p>
            <p className="mt-3">
              Credentials identify the application; they do not modify source code by themselves.
              The agent implements the REST calls in your project. APP_SECRET belongs on a trusted
              server only.
            </p>
            <a
              href={`${BASE_URL}/api/docs/integration.json`}
              target="_blank"
              rel="noreferrer"
              className="mt-4 inline-flex items-center gap-2 text-sm font-medium text-violet-300 hover:text-violet-200"
            >
              Open integration manifest <ExternalLink className="h-3.5 w-3.5" />
            </a>
          </div>
        )}
      </div>
    </main>
  );
}

export default function Page() {
  return (
    <ToastProvider>
      <LoginGate>
        <Dashboard />
      </LoginGate>
    </ToastProvider>
  );
}
