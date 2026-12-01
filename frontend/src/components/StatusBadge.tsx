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
    <div className="flex items-center gap-2 rounded-full border border-white/8 bg-white/[0.03] px-3 py-1.5">
      <span
        className={cn(
          "h-1.5 w-1.5 rounded-full",
          online === null
            ? "animate-pulse bg-amber-400"
            : online
              ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.8)]"
              : "bg-red-400",
        )}
      />
      <span className="text-[10px] font-semibold tracking-[0.18em] text-slate-400">{label}</span>
    </div>
  );
}
