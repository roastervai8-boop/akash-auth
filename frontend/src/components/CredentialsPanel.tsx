"use client";

import { useEffect, useState } from "react";
import { Check, Copy, Eye, EyeOff, Loader2, ShieldCheck, Terminal } from "lucide-react";
import { getCredentials, type ApiError, type Credentials } from "@/lib/api";
import { cn, copyToClipboard } from "@/lib/utils";
import { useToast } from "@/components/Toast";

interface Props {
  applicationId: string;
}

const FIELDS: Array<{ key: keyof Credentials; label: string; hint: string; secret?: boolean }> = [
  { key: "app_id", label: "APP_ID", hint: "Safe to embed in client .exe" },
  { key: "signing_public_key", label: "SIGNING_PUBLIC_KEY", hint: "Ed25519 key to verify server responses" },
  { key: "api_url", label: "API_URL", hint: "Server endpoint base URL" },
  { key: "version", label: "REQUIRED_VERSION", hint: "Current enforced application version" },
  { key: "heartbeat_interval_sec", label: "HEARTBEAT_INTERVAL_SEC", hint: "Main-page continuous scan interval" },
  { key: "hard_kill_on_version_bump", label: "HARD_KILL_ON_VERSION_BUMP", hint: "true = an older .exe is refused at login and killed while running" },
  { key: "cmd_window_seconds", label: "CMD_WINDOW_SECONDS", hint: "How long the refused .exe keeps its CMD notice open before it closes itself" },
  { key: "product_id", label: "PRODUCT_ID", hint: "Public product identifier" },
  { key: "public_key", label: "PUBLIC_KEY", hint: "Application correlation key" },
  { key: "app_secret", label: "APP_SECRET", hint: "Server-side only — never embed in .exe", secret: true },
];

function maskValue(value: string): string {
  if (value.length <= 8) return "•".repeat(Math.max(8, value.length));
  return `${value.slice(0, 4)}${"•".repeat(12)}${value.slice(-4)}`;
}

export function CredentialsPanel({ applicationId }: Props) {
  const { success, error: toastError } = useToast();
  const [credentials, setCredentials] = useState<Credentials | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [revealed, setRevealed] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let mounted = true;
    setLoading(true);
    setError(null);
    setCredentials(null);
    setRevealed({});

    const load = async () => {
      try {
        const data = await getCredentials(applicationId);
        if (mounted) setCredentials(data);
      } catch (err) {
        if (mounted) setError((err as ApiError).message || "Failed to load credentials");
      } finally {
        if (mounted) setLoading(false);
      }
    };

    void load();
    return () => {
      mounted = false;
    };
  }, [applicationId]);

  const handleCopyAll = async () => {
    if (!credentials) return;
    const text = FIELDS.map((field) => `${field.label}=${String(credentials[field.key] ?? "")}`).join("\n");
    if (await copyToClipboard(text)) {
      setCopied(true);
      success("Application credentials copied");
      window.setTimeout(() => setCopied(false), 1600);
    } else {
      toastError("Could not copy credentials");
    }
  };

  const handleCopySingle = async (label: string, value: string) => {
    if (await copyToClipboard(value)) {
      success(`${label} copied`);
    } else {
      toastError("Could not copy value");
    }
  };

  if (loading) {
    return (
      <div className="glass spotlight rounded-2xl p-6">
        <div className="flex items-center gap-2 text-sm text-ink-3">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading credentials...
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="glass spotlight rounded-2xl p-6">
        <div className="rounded-lg border border-red-2/25 bg-red-2/10 px-3 py-2 text-sm text-red-fg">
          {error}
        </div>
      </div>
    );
  }

  if (!credentials) return null;

  return (
    <div className="glass animate-fade-in rounded-2xl p-6">
      <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="flex items-center gap-2 text-base font-semibold text-ink-strong">
            <ShieldCheck className="h-4 w-4 text-emerald" />
            Application Credentials & Anti-Bypass Keys
          </h3>
          <p className="mt-1 text-xs text-ink-3">
            Embed <code className="text-brand-fg">APP_ID</code>,{" "}
            <code className="text-brand-fg">SIGNING_PUBLIC_KEY</code>, and{" "}
            <code className="text-brand-fg">REQUIRED_VERSION</code> in your client. Keep{" "}
            <code className="text-amber-fg">APP_SECRET</code> private on servers only.
          </p>
        </div>
        <button
          type="button"
          onClick={handleCopyAll}
          className="btn-primary inline-flex shrink-0 items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-medium"
        >
          {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
          {copied ? "Copied" : "Copy All Credentials"}
        </button>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {FIELDS.map((field) => {
          const raw = String(credentials[field.key] ?? "");
          const isSecret = Boolean(field.secret);
          const visible = Boolean(revealed[field.key]);
          const display = isSecret && !visible ? maskValue(raw) : raw || "—";
          return (
            <div key={field.key} className="rounded-xl border border-line bg-well p-4">
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold tracking-wider text-ink-2">
                  {field.label}
                </span>
                <div className="flex items-center gap-2">
                  {isSecret && (
                    <button
                      type="button"
                      onClick={() => setRevealed((current) => ({ ...current, [field.key]: !visible }))}
                      className="inline-flex items-center gap-1 text-[11px] text-ink-3 transition hover:text-ink"
                    >
                      {visible ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                      {visible ? "Hide" : "Show"}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => void handleCopySingle(field.label, raw)}
                    className="rounded p-1 text-ink-4 transition hover:bg-wash-3 hover:text-brand-fg"
                    title={`Copy ${field.label}`}
                  >
                    <Copy className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
              <div className="break-all font-mono text-xs leading-relaxed text-ink">{display}</div>
              <div className="mt-2 text-[10px] text-ink-4">{field.hint}</div>
            </div>
          );
        })}
      </div>

      {/* The refused .exe still has to explain itself: a CMD notice that closes itself. */}
      <div className="mt-4 rounded-xl border border-line bg-well p-4">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <h4 className="flex items-center gap-2 text-sm font-semibold text-ink-strong">
            <Terminal className="h-4 w-4 text-brand-fg" />
            CMD Notice Window on Version Change
          </h4>
          <span
            className={cn(
              "inline-flex w-fit items-center rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider",
              credentials.hard_kill_on_version_bump
                ? "border-emerald-2/30 bg-emerald-2/10 text-emerald-fg"
                : "border-amber-2/30 bg-amber-2/10 text-amber-fg",
            )}
          >
            {credentials.hard_kill_on_version_bump
              ? "Version bump blocks the EXE"
              : "Grace mode — older EXE still runs"}
          </span>
        </div>

        <p className="mt-2 text-xs leading-relaxed text-ink-3">
          Change <code className="text-brand-fg">REQUIRED_VERSION</code> and an older client cannot
          start: the gate runs before any window opens, the process exits, and it pops one CMD window
          that holds for <code className="text-brand-fg">{credentials.cmd_window_seconds} seconds</code>{" "}
          and then closes itself. Only the two operator lines ever reach a console.
          {credentials.hard_kill_on_version_bump
            ? " A copy that is already running dies on its next heartbeat scan."
            : " Grace mode is on — turn it off under Application settings to make the bump a hard block."}
        </p>

        {credentials.cmd_window_text && (
          <pre className="mt-3 overflow-x-auto rounded-lg border border-line bg-black/35 p-3 font-mono text-[11px] leading-relaxed text-emerald-fg">
            {credentials.cmd_window_text}
          </pre>
        )}
      </div>
    </div>
  );
}
