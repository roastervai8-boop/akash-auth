"use client";

import { useRef } from "react";
import { Check, Copy } from "lucide-react";
import { cn, copyToClipboard } from "@/lib/utils";

const COMPACT_KEY = /^[0-9a-f]{8}$/i;

/**
 * A license key rendered as small chips - one box per character.
 *
 * Compact keys (8 hex chars, e.g. "ea8dab6a") become 8 small squares.
 * Legacy dashed keys stay readable as grouped mono text so a long key never
 * explodes into 23 boxes.
 */
export function KeyChips({
  value,
  className,
  compact = false,
}: {
  value: string;
  className?: string;
  compact?: boolean;
}) {
  if (!value) return null;

  if (!COMPACT_KEY.test(value)) {
    return (
      <span className={cn("font-mono tracking-wide text-slate-200", className)}>{value}</span>
    );
  }

  return (
    <span className={cn("inline-flex items-center gap-1", className)}>
      {value.split("").map((char, index) => (
        <span
          key={`${char}-${index}`}
          className={cn(
            "inline-flex h-6 w-6 items-center justify-center rounded-md border font-mono text-[11px] font-semibold uppercase",
            compact
              ? "border-white/10 bg-black/40 text-slate-300"
              : "border-violet-500/30 bg-violet-500/10 text-violet-200",
          )}
        >
          {char}
        </span>
      ))}
    </span>
  );
}

/** A license key rendered as chips with a copy button next to it. */
export function KeyChipsCopy({
  value,
  copied,
  onCopied,
  className,
}: {
  value: string;
  copied?: boolean;
  onCopied?: () => void;
  className?: string;
}) {
  const handleCopy = async () => {
    const ok = await copyToClipboard(value);
    if (ok) onCopied?.();
  };

  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <KeyChips value={value} />
      <button
        type="button"
        onClick={() => void handleCopy()}
        className="rounded-lg border border-white/10 bg-white/[0.03] p-1.5 text-slate-400 transition hover:border-violet-500/40 hover:text-violet-300"
        title="Copy key"
      >
        {copied ? <Check className="h-3.5 w-3.5 text-emerald-300" /> : <Copy className="h-3.5 w-3.5" />}
      </button>
    </span>
  );
}

/**
 * Small single-character inputs - one chip per position - used to type a
 * custom license key. Only hex characters are accepted, focus jumps forward
 * while typing and a pasted key fills every box at once.
 */
export function KeyChipInput({
  value,
  onChange,
  length = 8,
  disabled = false,
  className,
}: {
  value: string;
  onChange: (value: string) => void;
  length?: number;
  disabled?: boolean;
  className?: string;
}) {
  const refs = useRef<Array<HTMLInputElement | null>>([]);
  // The parent value can lag behind when several input events land in the
  // same tick, so the latest value is mirrored in a ref and updated
  // synchronously on every commit. That keeps fast typing from losing a
  // character.
  const valueRef = useRef(value);
  valueRef.current = value;

  const commit = (next: string) => {
    const cleaned = next.toLowerCase().replace(/[^0-9a-f]/g, "").slice(0, length);
    valueRef.current = cleaned;
    onChange(cleaned);
  };

  const handleChange = (index: number, raw: string) => {
    const char = raw.replace(/[^0-9a-f]/gi, "").toLowerCase().slice(-1);
    // An empty input means the browser cleared the box. Deletion is handled
    // in the key handler, so there is nothing to commit here.
    if (!char) return;
    const current = valueRef.current;
    // Replace the character at this position, or append when typing past the
    // end. The value stays contiguous so it is always a valid key.
    commit(current.slice(0, index) + char + current.slice(index + 1));
    if (index < length - 1) {
      refs.current[index + 1]?.focus();
    }
  };

  const handleKeyDown = (index: number, event: React.KeyboardEvent<HTMLInputElement>) => {
    const current = valueRef.current;
    if (event.key === "Backspace") {
      event.preventDefault();
      if (current[index]) {
        commit(current.slice(0, index) + current.slice(index + 1));
      }
      if (index > 0) refs.current[index - 1]?.focus();
      return;
    }
    if (event.key === "Delete") {
      event.preventDefault();
      commit(current.slice(0, index) + current.slice(index + 1));
      return;
    }
    if (event.key === "ArrowLeft" && index > 0) refs.current[index - 1]?.focus();
    if (event.key === "ArrowRight" && index < length - 1) refs.current[index + 1]?.focus();
  };

  const handlePaste = (event: React.ClipboardEvent<HTMLInputElement>) => {
    event.preventDefault();
    const pasted = event.clipboardData.getData("text").toLowerCase().replace(/[^0-9a-f]/g, "");
    if (!pasted) return;
    commit(pasted);
    const focusIndex = Math.min(pasted.length, length - 1);
    refs.current[focusIndex]?.focus();
  };

  return (
    <span className={cn("inline-flex items-center gap-1.5", className)}>
      {Array.from({ length }, (_, index) => {
        const char = value[index] ?? "";
        return (
          <input
            key={index}
            ref={(element) => {
              refs.current[index] = element;
            }}
            value={char}
            disabled={disabled}
            inputMode="text"
            autoComplete="off"
            spellCheck={false}
            maxLength={1}
            onChange={(event) => handleChange(index, event.target.value)}
            onKeyDown={(event) => handleKeyDown(index, event)}
            onPaste={handlePaste}
            onFocus={(event) => event.currentTarget.select()}
            className="h-8 w-8 rounded-lg border border-white/10 bg-black/40 text-center font-mono text-sm font-semibold uppercase text-violet-200 outline-none transition focus:border-violet-500/60 focus:ring-1 focus:ring-violet-500/40 disabled:opacity-50"
            aria-label={`Key character ${index + 1}`}
          />
        );
      })}
    </span>
  );
}
