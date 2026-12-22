"use client";

import { useEffect } from "react";

/**
 * Interaction enhancers — mounted once by the root layout.
 *
 * 1. Spotlight: any element with the `spotlight` class receives --mx / --my
 *    CSS variables tracking the cursor, so the radial glow follows the mouse.
 * 2. Reveal: elements with the `reveal` class fade/lift into view when they
 *    scroll into the viewport (IntersectionObserver), then stop being
 *    observed. A MutationObserver re-scans for nodes added later (tab
 *    switches, panels, modals).
 *
 * Both are progressive: if JS never runs, `.reveal` content stays hidden by
 * the stylesheet only until `.is-visible`; we add that class immediately on
 * mount for any node already in view.
 */
export function SpotlightEffects() {
  useEffect(() => {
    if (typeof window === "undefined") return;

    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    // ── Spotlight tracking ─────────────────────────────────────
    const onMove = (event: PointerEvent) => {
      const target = event.target as Element | null;
      if (!target || typeof target.closest !== "function") return;
      const host = target.closest<HTMLElement>(".spotlight");
      if (!host) return;
      const rect = host.getBoundingClientRect();
      host.style.setProperty("--mx", `${event.clientX - rect.left}px`);
      host.style.setProperty("--my", `${event.clientY - rect.top}px`);
    };
    window.addEventListener("pointermove", onMove, { passive: true });

    // ── Reveal on scroll ───────────────────────────────────────
    // Elements are visible by default in the stylesheet; the `.reveal-pending`
    // class (added here, only when IO is available) is what hides them until
    // they intersect. That way a JS failure can never leave content invisible.
    const revealAll = () => {
      document.querySelectorAll<HTMLElement>(".reveal").forEach((el) => {
        el.classList.remove("reveal-pending");
        el.classList.add("is-visible");
      });
    };

    if (reduced || typeof IntersectionObserver === "undefined") {
      revealAll();
      return () => window.removeEventListener("pointermove", onMove);
    }

    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const el = entry.target as HTMLElement;
            el.classList.remove("reveal-pending");
            el.classList.add("is-visible");
            io.unobserve(el);
          }
        }
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.06 },
    );

    const observeReveals = () => {
      document.querySelectorAll<HTMLElement>(".reveal:not(.is-visible):not(.reveal-pending)").forEach((el) => {
        el.classList.add("reveal-pending");
        io.observe(el);
      });
    };
    observeReveals();

    const mo = new MutationObserver(() => observeReveals());
    mo.observe(document.body, { childList: true, subtree: true });

    return () => {
      window.removeEventListener("pointermove", onMove);
      io.disconnect();
      mo.disconnect();
    };
  }, []);

  return null;
}
