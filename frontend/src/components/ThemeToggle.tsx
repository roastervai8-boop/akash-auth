"use client";

import { Moon, Sun } from "lucide-react";
import { useTheme } from "@/components/ThemeProvider";
import { cn } from "@/lib/utils";

/**
 * Day / Night switch.
 *
 * A compact pill with two segments — Night (moon) and Day (sun). The active
 * segment is filled with the brand gradient; the whole control switches the
 * app between the dark design and the white day design.
 *
 * `variant="icon"` renders a single button that toggles the theme, used in
 * tight spaces such as the mobile dashboard bar.
 */
export function ThemeToggle({
  variant = "pill",
  className,
}: {
  variant?: "pill" | "icon";
  className?: string;
}) {
  const { theme, setTheme, toggleTheme } = useTheme();
  const isDark = theme === "dark";

  if (variant === "icon") {
    return (
      <button
        type="button"
        onClick={toggleTheme}
        aria-label={isDark ? "Switch to day mode" : "Switch to night mode"}
        title={isDark ? "Day mode" : "Night mode"}
        className={cn(
          "inline-flex h-9 w-9 items-center justify-center rounded-lg border border-line-strong bg-wash text-ink-2 transition hover:border-brand/45 hover:text-ink-strong",
          className,
        )}
      >
        {isDark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
      </button>
    );
  }

  return (
    <div
      role="group"
      aria-label="Color theme"
      className={cn(
        "relative inline-flex items-center gap-0.5 rounded-full border border-line-strong bg-wash p-0.5",
        className,
      )}
    >
      {/* sliding thumb */}
      <span
        aria-hidden="true"
        className={cn(
          "pointer-events-none absolute inset-y-0.5 left-0.5 w-[calc(50%-2px)] rounded-full bg-brand-strong shadow-[0_4px_14px_rgba(124,58,237,0.4)] transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]",
          isDark ? "translate-x-0" : "translate-x-full",
        )}
      />
      <button
        type="button"
        onClick={() => setTheme("dark")}
        aria-pressed={isDark}
        title="Night mode"
        className={cn(
          "relative z-10 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold transition-colors",
          isDark ? "text-white" : "text-ink-3 hover:text-ink-strong",
        )}
      >
        <Moon className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">Night</span>
      </button>
      <button
        type="button"
        onClick={() => setTheme("light")}
        aria-pressed={!isDark}
        title="Day mode"
        className={cn(
          "relative z-10 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold transition-colors",
          !isDark ? "text-white" : "text-ink-3 hover:text-ink-strong",
        )}
      >
        <Sun className="h-3.5 w-3.5" />
        <span className="hidden sm:inline">Day</span>
      </button>
    </div>
  );
}
