"use client";

import { useEffect, useState } from "react";
import { Loader2, ShieldCheck } from "lucide-react";
import {
  listApplications,
  type ApiError,
  type Application,
} from "@/lib/api";
import { PageBuilderPanel } from "@/components/PageBuilderPanel";
import { useToast } from "@/components/Toast";

/**
 * SDK & Anti-Crack tab.
 *
 * IMPORTANT: this file contains NO integration code and NO AI prompt text.
 * The protected pack (prompt + client files) is fetched from the AKASH AUTH
 * API at runtime by PageBuilderPanel, so dumping the website (or letting an
 * AI scraper crawl it) never exposes the protected content.
 */
export function SdkQuickstartPanel() {
  const { error: toastError } = useToast();
  const [apps, setApps] = useState<Application[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let mounted = true;
    const loadApps = async () => {
      setLoading(true);
      try {
        const list = await listApplications();
        if (!mounted) return;
        setApps(list);
      } catch (err) {
        toastError((err as ApiError).message || "Could not load applications");
      } finally {
        if (mounted) setLoading(false);
      }
    };
    void loadApps();
    return () => {
      mounted = false;
    };
  }, [toastError]);

  return (
    <div className="space-y-5">
      <section className="glass rounded-2xl p-6">
        <div className="mb-5 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-2/15 text-indigo-fg ring-1 ring-indigo-2/25">
            <ShieldCheck className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-ink-strong">SDK & Anti-Crack Integration</h2>
            <p className="text-xs text-ink-3">
              Ed25519 verification, version lock, and main-page continuous scan — served from the server, never from the bundle.
            </p>
          </div>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 py-6 text-sm text-ink-3">
            <Loader2 className="h-4 w-4 animate-spin" /> Loading applications...
          </div>
        ) : (
          <div className="space-y-4">
            <div className="grid gap-3 md:grid-cols-3">
              <div className="rounded-xl border border-line bg-well-2 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold text-emerald-fg">
                  <ShieldCheck className="h-4 w-4" /> 1. Version Kill-Switch
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-ink-3">
                  Change version on the website anytime — old <code>.exe</code> builds stop logging in
                  and exit on the next heartbeat scan.
                </p>
              </div>
              <div className="rounded-xl border border-line bg-well-2 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold text-brand-fg">
                  <ShieldCheck className="h-4 w-4" /> 2. Ed25519 Proof + Nonce
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-ink-3">
                  Client verifies server responses with <code>SIGNING_PUBLIC_KEY</code>, blocking fake
                  local servers and forged keys.
                </p>
              </div>
              <div className="rounded-xl border border-line bg-well-2 p-4">
                <div className="flex items-center gap-2 text-xs font-semibold text-cyan-fg">
                  <ShieldCheck className="h-4 w-4" /> 3. Unlimited or HWID Keys
                </div>
                <p className="mt-1.5 text-xs leading-relaxed text-ink-3">
                  Set <code>device_limit = 0</code> for unlimited multi-PC logins with one key, or lock
                  to 1 PC HWID.
                </p>
              </div>
            </div>

            {/* Anti-Crack Shield strip: live server-side guard status */}
            <div className="flex animate-fade-in-up flex-wrap items-center gap-2 rounded-xl border border-brand-2/25 bg-brand-2/[0.06] px-4 py-3" style={{ animationDelay: "120ms" }}>
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-brand-fg">
                <ShieldCheck className="h-4 w-4" /> Anti-Crack Shield
              </span>
              {[
                { label: "Single-use nonces", detail: "replay → 409" },
                { label: "Login lockout", detail: "5 fails → 60s+" },
                { label: "Instant token revoke", detail: "logout → 401" },
                { label: "Ed25519 signed", detail: "fake server blocked" },
                { label: "Signed decisions", detail: "unsigned valid=true → reject" },
                { label: "Binary self-seal", detail: "patched .exe → exit" },
                { label: "XOR string encryption", detail: "no plaintext in .rdata" },
                { label: "Anti-debug battery", detail: "debugger → terminate" },
              ].map((item) => (
                <span
                  key={item.label}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line-strong bg-well-3 px-2.5 py-1 text-[11px] text-ink-2"
                >
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald" aria-hidden="true" />
                  {item.label} <span className="text-ink-4">· {item.detail}</span>
                </span>
              ))}
            </div>

            {apps.length === 0 && (
              <div className="rounded-xl border border-dashed border-line-strong px-4 py-8 text-center text-sm text-ink-4">
                Create an application first to generate pre-configured integration code.
              </div>
            )}
          </div>
        )}
      </section>

      <PageBuilderPanel />
    </div>
  );
}
