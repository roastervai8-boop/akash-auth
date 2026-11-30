"use client";

import { useEffect, useState } from "react";
import { Check, Copy, Eye, EyeOff, Loader2 } from "lucide-react";
import { getCredentials, type ApiError, type Credentials } from "@/lib/api";
import { copyToClipboard } from "@/lib/utils";
import { useToast } from "@/components/Toast";

interface Props {
  applicationId: string;
}

const FIELDS: Array<{ key: keyof Credentials; label: string; secret?: boolean }> = [
  { key: "app_id", label: "APP_ID" },
  { key: "app_secret", label: "APP_SECRET", secret: true },
  { key: "api_url", label: "API_URL" },
  { key: "public_key", label: "PUBLIC_KEY" },
  { key: "product_id", label: "PRODUCT_ID" },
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

  if (loading) {
    return (
      <div className="glass rounded-2xl p-6">
        <div className="flex items-center gap-2 text-sm text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading credentials...
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="glass rounded-2xl p-6">
        <div className="rounded-lg border border-red-500/20 bg-red-500/10 px-3 py-2 text-sm text-red-300">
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
          <h3 className="text-base font-semibold text-white">Application Credentials</h3>
          <p className="mt-1 text-xs text-slate-400">
            Give these to your AI coding agent to integrate AKASH AUTH. Keep APP_SECRET private.
          </p>
        </div>
        <button
          type="button"
          onClick={handleCopyAll}
          className="btn-primary inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-medium"
        >
          {copied ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}
          {copied ? "Copied" : "Copy Application Credentials"}
        </button>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {FIELDS.map((field) => {
          const raw = String(credentials[field.key] ?? "");
          const isSecret = Boolean(field.secret);
          const visible = Boolean(revealed[field.key]);
          const display = isSecret && !visible ? maskValue(raw) : raw || "—";
          return (
            <div key={field.key} className="rounded-xl border border-white/8 bg-black/20 p-4">
              <div className="mb-2 flex items-center justify-between gap-2">
                <span className="text-[11px] font-semibold tracking-wider text-slate-400">
                  {field.label}
                </span>
                {isSecret && (
                  <button
                    type="button"
                    onClick={() => setRevealed((current) => ({ ...current, [field.key]: !visible }))}
                    className="inline-flex items-center gap-1 text-[11px] text-slate-400 transition hover:text-slate-200"
                  >
                    {visible ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                    {visible ? "Hide" : "Show"}
                  </button>
                )}
              </div>
              <div className="break-all font-mono text-xs leading-relaxed text-slate-200">{display}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
