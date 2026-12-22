"use client";

import { useEffect, useState } from "react";

/**
 * Typewriter — cycles through words with a blinking caret.
 * Respects prefers-reduced-motion: it simply shows the first word.
 */
export function Typewriter({
  words,
  speed = 62,
  pause = 1500,
  className,
}: {
  words: string[];
  speed?: number;
  pause?: number;
  className?: string;
}) {
  const [index, setIndex] = useState(0);
  const [text, setText] = useState(words[0] ?? "");
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    if (words.length === 0) return;
    if (typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setText(words[0]);
      return;
    }

    const current = words[index % words.length];
    let timeout: number;

    if (!deleting && text === current) {
      timeout = window.setTimeout(() => setDeleting(true), pause);
    } else if (deleting && text === "") {
      setDeleting(false);
      setIndex((i) => (i + 1) % words.length);
      return;
    } else {
      timeout = window.setTimeout(
        () => {
          setText(deleting ? current.slice(0, text.length - 1) : current.slice(0, text.length + 1));
        },
        deleting ? speed / 2 : speed,
      );
    }

    return () => window.clearTimeout(timeout);
  }, [text, deleting, index, words, speed, pause]);

  return (
    <span className={className} aria-live="polite">
      {text}
      <span className="caret" aria-hidden="true" />
    </span>
  );
}
