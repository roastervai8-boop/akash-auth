"use client";

import { useEffect, useRef, useState } from "react";
import {
  ChevronDown,
  CloudUpload,
  Code2,
  History,
  KeyRound,
  LayoutGrid,
  LogIn,
  LogOut,
  Monitor,
  Rocket,
  ShieldCheck,
  Users,
  X,
  type LucideIcon,
} from "lucide-react";
import type { Application } from "@/lib/api";
import { SITE_VERSION_LABEL } from "@/lib/site-version";
import { cn } from "@/lib/utils";
import { StatusBadge } from "@/components/StatusBadge";
import { ThemeToggle } from "@/components/ThemeToggle";

export type SidebarTab =
  | "applications"
  | "keys"
  | "resellers"
  | "sdk"
  | "runs"
  | "logins"
  | "audit"
  | "deploy"
  | "updates";

export interface SidebarGroup {
  label: string;
  items: Array<{ id: SidebarTab; label: string; icon: LucideIcon }>;
}

/**
 * The left rail, laid out like the reference: brand, ACTIVE APPLICATION
 * selector, grouped navigation, and the Seller Access card pinned to the
 * bottom. Group order is fixed — WORKSPACE first, security next, org last.
 */
export const SIDEBAR_GROUPS: SidebarGroup[] = [
  {
    label: "Workspace",
    items: [
      { id: "applications", label: "Applications", icon: LayoutGrid },
      { id: "keys", label: "License Keys", icon: KeyRound },
      { id: "runs", label: "Run Details", icon: Monitor },
      { id: "logins", label: "Login Details", icon: LogIn },
      { id: "updates", label: "Updates", icon: CloudUpload },
      { id: "deploy", label: "Deploy Status", icon: Rocket },
      { id: "audit", label: "Audit Logs", icon: History },
    ],
  },
  {
    label: "Cloud & Security",
    items: [{ id: "sdk", label: "SDK & Anti-Crack", icon: Code2 }],
  },
  {
    label: "Organization",
    items: [{ id: "resellers", label: "Resellers", icon: Users }],
  },
];

interface AppSwitcherProps {
  applications: Application[];
  activeAppId: string | null;
  onChange: (appId: string) => void;
}

function AppSwitcher({ applications, activeAppId, onChange }: AppSwitcherProps) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  const active =
    applications.find((app) => app.app_id === activeAppId) ?? applications[0] ?? null;

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div className="relative" ref={rootRef}>
      <button
        type="button"
        onClick={() => setOpen((current) => !current)}
        aria-haspopup="listbox"
        aria-expanded={open}
        className="rail-app-trigger flex w-full items-center gap-2.5 rounded-xl px-3 py-2.5 text-left"
      >
        <span
          className={cn(
            "h-2 w-2 shrink-0 rounded-full",
            active
              ? active.is_active
                ? "bg-emerald shadow-[0_0_8px_var(--c-emerald)]"
                : "bg-amber shadow-[0_0_8px_var(--c-amber)]"
              : "bg-ink-5",
          )}
          aria-hidden="true"
        />
        <span className="min-w-0 flex-1 truncate text-[13px] font-semibold text-ink-strong">
          {active ? active.name : "No application"}
        </span>
        {active && (
          <span className="shrink-0 rounded-md border border-line-strong bg-wash-2 px-1.5 py-px font-mono text-[10px] text-ink-3">
            v{active.version}
          </span>
        )}
        <ChevronDown
          className={cn(
            "h-4 w-4 shrink-0 text-ink-4 transition-transform duration-200",
            open && "rotate-180",
          )}
          aria-hidden="true"
        />
      </button>

      {open && (
        <div
          role="listbox"
          aria-label="Active application"
          className="animate-scale-in absolute left-0 right-0 top-[calc(100%+6px)] z-40 max-h-72 origin-top overflow-y-auto rounded-xl border border-line-strong bg-[var(--c-menu)] p-1 shadow-[0_24px_60px_rgba(0,0,0,0.45)]"
        >
          {applications.length === 0 && (
            <div className="px-3 py-2.5 text-xs text-ink-4">
              No applications yet.
            </div>
          )}
          {applications.map((app) => {
            const selected = app.app_id === active?.app_id;
            return (
              <button
                key={app.id}
                type="button"
                role="option"
                aria-selected={selected}
                onClick={() => {
                  onChange(app.app_id);
                  setOpen(false);
                }}
                className={cn(
                  "flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left transition",
                  selected ? "bg-wash-3" : "hover:bg-wash-2",
                )}
              >
                <span
                  className={cn(
                    "h-1.5 w-1.5 shrink-0 rounded-full",
                    app.is_active ? "bg-emerald" : "bg-amber",
                  )}
                  aria-hidden="true"
                />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-medium text-ink-strong">
                    {app.name}
                  </span>
                  <span className="block truncate font-mono text-[10px] text-ink-4">
                    {app.app_id} · v{app.version} · {app.key_count} keys
                  </span>
                </span>
                {selected && <ShieldCheck className="h-3.5 w-3.5 text-emerald-fg" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export interface DashboardSidebarProps {
  tab: SidebarTab;
  onTabChange: (tab: SidebarTab) => void;
  applications: Application[];
  activeAppId: string | null;
  onActiveAppChange: (appId: string) => void;
  adminEmail: string | null;
  onOpenSecurity?: () => void;
  onLogout?: () => void;
  mobileOpen: boolean;
  onCloseMobile: () => void;
}

export function DashboardSidebar({
  tab,
  onTabChange,
  applications,
  activeAppId,
  onActiveAppChange,
  adminEmail,
  onOpenSecurity,
  onLogout,
  mobileOpen,
  onCloseMobile,
}: DashboardSidebarProps) {
  return (
    <>
      {/* Mobile drawer backdrop */}
      {mobileOpen && (
        <button
          type="button"
          aria-label="Close navigation"
          onClick={onCloseMobile}
          className="fixed inset-0 z-40 bg-[var(--c-overlay-strong)] backdrop-blur-sm lg:hidden"
        />
      )}

      <aside
        className={cn(
          "dashboard-rail fixed inset-y-0 left-0 z-50 flex w-[272px] flex-col border-r border-line bg-[var(--c-rail)] transition-transform duration-300 lg:sticky lg:top-0 lg:z-20 lg:h-screen lg:translate-x-0",
          mobileOpen ? "translate-x-0" : "-translate-x-full",
        )}
      >
        {/* ── Brand ─────────────────────────────────────────── */}
        <div className="flex items-center gap-3 border-b border-line px-5 py-4">
          <div className="logo-tile relative flex h-9 w-9 items-center justify-center overflow-hidden rounded-xl">
            <img src="/logo.webp" alt="CHEAT 777" className="h-full w-full object-cover" />
          </div>
          <div className="min-w-0 flex-1 leading-tight">
            <div className="flex items-center gap-2">
              <span className="truncate text-sm font-bold tracking-wide text-ink-strong">CHEAT 777</span>
              <span className="shrink-0 rounded-md border border-brand-2/30 bg-brand-2/10 px-1.5 py-px text-[9px] font-semibold uppercase tracking-widest text-brand-fg">
                {SITE_VERSION_LABEL}
              </span>
            </div>
            <div className="mt-0.5 text-[10px] uppercase tracking-[0.22em] text-ink-4">
              Console
            </div>
          </div>
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close navigation"
            className="rounded-lg p-1.5 text-ink-4 transition hover:bg-wash-3 hover:text-ink-strong lg:hidden"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* ── Active application ─────────────────────────────── */}
        <div className="px-4 pb-2 pt-5">
          <div className="mb-2.5 px-1 text-[10px] font-semibold uppercase tracking-[0.2em] text-ink-4">
            Application
          </div>
          <AppSwitcher
            applications={applications}
            activeAppId={activeAppId}
            onChange={onActiveAppChange}
          />
        </div>

        {/* ── Navigation ─────────────────────────────────────── */}
        <nav
          aria-label="Main navigation"
          className="flex-1 overflow-y-auto px-3 pb-4 pt-2"
        >
          {SIDEBAR_GROUPS.map((group) => (
            <div key={group.label} className="mb-5">
              <div className="mb-1.5 px-3 text-[10px] font-semibold uppercase tracking-[0.2em] text-ink-4">
                {group.label}
              </div>
              <div className="space-y-0.5">
                {group.items.map((item) => {
                  const Icon = item.icon;
                  const active = tab === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => {
                        onTabChange(item.id);
                        onCloseMobile();
                      }}
                      aria-current={active ? "page" : undefined}
                      className={cn("rail-item w-full", active && "rail-item-active")}
                    >
                      <Icon
                        className={cn("h-4 w-4 shrink-0", active ? "text-brand-fg" : "text-ink-4")}
                        aria-hidden="true"
                      />
                      <span className="truncate">{item.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {/* ── Session + seller card ──────────────────────────── */}
        <div className="border-t border-line px-4 pb-4 pt-3">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <StatusBadge />
            {adminEmail && (
              <span className="truncate font-mono text-[10px] text-ink-4" title={adminEmail}>
                {adminEmail}
              </span>
            )}
          </div>

          <div className="mb-3 flex items-center justify-between gap-2">
            <span className="text-[10px] font-semibold uppercase tracking-[0.2em] text-ink-4">
              Theme
            </span>
            <ThemeToggle />
          </div>

          <div className="mb-3 flex items-center gap-2">
            {onOpenSecurity && (
              <button
                type="button"
                onClick={onOpenSecurity}
                className="btn-secondary inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px]"
              >
                <ShieldCheck className="h-3.5 w-3.5" /> Security
              </button>
            )}
            {onLogout && (
              <button
                type="button"
                onClick={onLogout}
                className="btn-secondary inline-flex flex-1 items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[11px]"
              >
                <LogOut className="h-3.5 w-3.5" /> Logout
              </button>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}
