"use client";

import { useEffect, useState } from "react";
import { checkHealth } from "@/lib/api";
import { cn } from "@/lib/utils";

export function StatusBadge() {
  const [online, setOnline] = useState<boolean | null>(null);

  useEffect(() => {
    let mounted = true;
    const poll = async () => {
      const result = await checkHealth();
      if (mounted) setOnline(result);
    };
    void poll();
    const interval = window.setInterval(poll, 15000);
    return () => {
      mounted = false;
      window.clearInterval(interval);
    };
  }, []);

  const label = online === null ? "CONNECTING" : online ? "API ONLINE" : "API OFFLINE";

  return (
    <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-1000 px-3 py-1.5">
      <span
        className={cn(
          "h-1.5 w-1.5 rounded-full",
          online === null
            ? "animate-pulse bg-amber-500"
            : online
              ? "bg-emerald-500 shadow-[0_0_8px_rgba(16,185,129,0.7)]"
              : "bg-red-500",
        )}
      />
      <span className="text-[10px] font-semibold tracking-[0.18em] text-slate-500">{label}</span>
    </div>
  );
}
