"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Check,
  Copy,
  FileCode2,
  Loader2,
  ShieldCheck,
  Sparkles,
  Wrench,
} from "lucide-react";
import {
  generatePageBuilder,
  listApplications,
  listBuilderTargets,
  type ApiError,
  type Application,
  type BuilderTarget,
  type PageBuilderResult,
} from "@/lib/api";
import { cn, copyToClipboard } from "@/lib/utils";
import { useToast } from "@/components/Toast";

type Mode = "prompt" | "manual";

/**
 * Main Page Builder.
 *
 * The prompt text and the integration snippets are NOT in this file and NOT
 * in the JavaScript bundle. They are fetched from the AKASH AUTH API at
 * runtime with the live admin session, so dumping the site (or letting an AI
 * scraper crawl it) yields no prompt, no snippet and no credential.
 */
export function PageBuilderPanel() {
  const { success, error: toastError } = useToast();

  const [apps, setApps] = useState<Application[]>([]);
  const [targets, setTargets] = useState<BuilderTarget[]>([]);
  const [appId, setAppId] = useState("");
  const [target, setTarget] = useState("cpp");
  const [mode, setMode] = useState<Mode>("prompt");
  const [feature, setFeature] = useState("");
  const [result, setResult] = useState<PageBuilderResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [booting, setBooting] = useState(true);
  const [copiedId, setCopiedId] = useState("");

  useEffect(() => {
    let mounted = true;
    const boot = async () => {
      try {
        const [appList, targetList] = await Promise.all([
          listApplications(),
          listBuilderTargets(),
        ]);
        if (!mounted) return;
        setApps(appList);
        setTargets(targetList);
        if (appList[0]) setAppId(appList[0].app_id);
      } catch (err) {
        if (mounted) toastError((err as ApiError).message || "Could not load builder");
      } finally {
        if (mounted) setBooting(false);
      }
    };
    void boot();
    return () => {
      mounted = false;
    };
  }, [toastError]);

  const generate = useCallback(async () => {
    if (!appId) return;
    setLoading(true);
    setResult(null);
    try {
      const pack = await generatePageBuilder({
        app_id: appId,
        target,
        mode: mode === "prompt" ? "prompt" : "manual",
        feature: feature.trim() || undefined,
      });
      setResult(pack);
    } catch (err) {
      toastError((err as ApiError).message || "Could not generate the pack");
    } finally {
      setLoading(false);
    }
  }, [appId, target, mode, feature, toastError]);

  const copy = async (id: string, text: string) => {
    if (await copyToClipboard(text)) {
      setCopiedId(id);
      success("Copied");
      window.setTimeout(() => setCopiedId(""), 1600);
    } else {
      toastError("Could not copy");
    }
  };

  const selectedApp = apps.find((a) => a.app_id === appId) ?? null;

  return (
    <section className="glass rounded-2xl p-6">
      <div className="mb-5 flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-fuchsia-500/15 text-fuchsia-300 ring-1 ring-fuchsia-500/25">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-white">Main Page Builder</h2>
            <p className="text-xs text-slate-400">
              Protected integration pack — fetched from the server after login.
              The prompt and the code never live in the website bundle.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            className="input-field sm:w-52"
            value={appId}
            onChange={(e) => setAppId(e.target.value)}
            disabled={apps.length === 0}
            aria-label="Application"
          >
            {apps.length === 0 && <option value="">No applications</option>}
            {apps.map((app) => (
              <option key={app.id} value={app.app_id}>
                {app.name} (v{app.version})
              </option>
            ))}
          </select>
          <select
            className="input-field sm:w-56"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            aria-label="Target platform"
          >
            {targets.map((item) => (
              <option key={item.id} value={item.id}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Mode selector */}
      <div className="grid gap-3 sm:grid-cols-2">
        <button
          type="button"
          onClick={() => setMode("prompt")}
          className={cn(
            "flex items-start gap-3 rounded-xl border p-4 text-left transition",
            mode === "prompt"
              ? "border-violet-500/50 bg-violet-500/12 ring-1 ring-violet-500/30"
              : "border-white/10 bg-black/25 hover:border-white/20",
          )}
        >
          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-violet-500/20 text-violet-300">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <div className="text-xs font-semibold text-white">AI Auto-Add Prompt</div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              Full prompt with credentials, hard rules and reference code. Paste
              it into any AI assistant and it integrates the main page itself.
            </p>
          </div>
        </button>

        <button
          type="button"
          onClick={() => setMode("manual")}
          className={cn(
            "flex items-start gap-3 rounded-xl border p-4 text-left transition",
            mode === "manual"
              ? "border-cyan-500/50 bg-cyan-500/12 ring-1 ring-cyan-500/30"
              : "border-white/10 bg-black/25 hover:border-white/20",
          )}
        >
          <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-cyan-500/20 text-cyan-300">
            <Wrench className="h-4 w-4" />
          </div>
          <div>
            <div className="text-xs font-semibold text-white">Manual Copy</div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
              Direct client files with per-file copy buttons. Paste them into your
              application&apos;s main page yourself.
            </p>
          </div>
        </button>
      </div>

      {/* Optional feature description */}
      <div className="mt-4">
        <label className="mb-1.5 block text-xs font-medium text-slate-300">
          What should the AI build? (optional)
        </label>
        <textarea
          className="input-field min-h-[74px] w-full resize-y text-xs"
          value={feature}
          onChange={(e) => setFeature(e.target.value)}
          maxLength={2000}
          placeholder="e.g. Add a license login screen with a gradient dark UI and a locked premium-features tab."
        />
      </div>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={() => void generate()}
          disabled={loading || !appId}
          className="btn-primary inline-flex items-center gap-2 rounded-lg px-4 py-2 text-xs font-semibold disabled:opacity-50"
        >
          {loading ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <ShieldCheck className="h-3.5 w-3.5" />
          )}
          {loading ? "Fetching protected pack..." : "Generate integration pack"}
        </button>
        {selectedApp && (
          <span className="text-[11px] text-slate-500">
            {selectedApp.name} · v{selectedApp.version} · {mode === "prompt" ? "AI prompt" : "Manual files"}
          </span>
        )}
      </div>

      {booting && (
        <div className="mt-6 flex items-center gap-2 text-sm text-slate-400">
          <Loader2 className="h-4 w-4 animate-spin" /> Loading builder...
        </div>
      )}

      {/* Output */}
      {result && mode === "prompt" && result.prompt && (
        <div className="mt-5 space-y-3">
          <div className="relative overflow-hidden rounded-xl border border-white/10 bg-[#05070e]">
            <div className="flex items-center justify-between border-b border-white/8 bg-white/[0.02] px-4 py-2.5">
              <span className="font-mono text-[11px] text-slate-400">
                {result.app_name} · {result.target_label} · AI PROMPT
              </span>
              <button
                type="button"
                onClick={() => void copy("prompt", result.prompt ?? "")}
                className="btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs"
              >
                {copiedId === "prompt" ? (
                  <Check className="h-3.5 w-3.5 text-emerald-300" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )}
                {copiedId === "prompt" ? "Copied" : "Copy AI Prompt"}
              </button>
            </div>
            <pre className="max-h-[480px] overflow-auto whitespace-pre-wrap p-4 font-mono text-xs leading-relaxed text-slate-200">
              <code>{result.prompt}</code>
            </pre>
          </div>
          <IntegrityLine result={result} />
        </div>
      )}

      {result && mode === "manual" && (
        <div className="mt-5 space-y-3">
          {result.snippets.map((snippet) => (
            <div
              key={snippet.id}
              className="relative overflow-hidden rounded-xl border border-white/10 bg-[#05070e]"
            >
              <div className="flex items-center justify-between border-b border-white/8 bg-white/[0.02] px-4 py-2.5">
                <span className="inline-flex items-center gap-2 font-mono text-[11px] text-slate-400">
                  <FileCode2 className="h-3.5 w-3.5" />
                  {snippet.filename} · {snippet.language}
                </span>
                <button
                  type="button"
                  onClick={() => void copy(snippet.id, snippet.content)}
                  className="btn-secondary inline-flex items-center gap-1.5 rounded-lg px-3 py-1 text-xs"
                >
                  {copiedId === snippet.id ? (
                    <Check className="h-3.5 w-3.5 text-emerald-300" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                  {copiedId === snippet.id ? "Copied" : "Copy"}
                </button>
              </div>
              <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap p-4 font-mono text-xs leading-relaxed text-slate-200">
                <code>{snippet.content}</code>
              </pre>
            </div>
          ))}
          <IntegrityLine result={result} />
        </div>
      )}
    </section>
  );
}

/** Proof that the pack came from the AKASH AUTH server and was not edited. */
function IntegrityLine({ result }: { result: PageBuilderResult }) {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl border border-emerald-500/20 bg-emerald-500/[0.05] px-4 py-2.5 font-mono text-[10px] text-slate-400">
      <span className="inline-flex items-center gap-1.5 text-emerald-300">
        <ShieldCheck className="h-3 w-3" /> server-signed
      </span>
      <span>server_time: {result.server_time}</span>
      <span>nonce: {result.nonce}</span>
      <span>sig: {result.signature.slice(0, 24)}...</span>
      <span>key: {result.signing_public_key.slice(0, 16)}...</span>
      <span>expires: {new Date(result.expires_at * 1000).toLocaleTimeString()}</span>
    </div>
  );
}
