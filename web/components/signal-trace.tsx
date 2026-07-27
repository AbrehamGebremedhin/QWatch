"use client";

import { cn } from "@/lib/utils";

/**
 * §2.4 — THE signature element. A hairline that is flat when idle and sweeps like an oscilloscope
 * trace when something is being watched or running. Never decorative; never more than one per view.
 * Reduced motion → a static dashed rule (the meaning survives, the motion doesn't).
 */
export function SignalTrace({
  live,
  className,
  label,
}: {
  live: boolean;
  className?: string;
  /** accessible description — the trace itself carries no text */
  label?: string;
}) {
  return (
    <div
      role="presentation"
      aria-label={label}
      // 2px, not 1: at a hairline the sweep is indistinguishable from the border it sits on
      className={cn("relative h-0.5 w-full overflow-hidden", className)}
    >
      {live ? (
        <>
          {/* the resting rule the sweep travels along */}
          <div className="absolute inset-0 bg-hairline" />
          <div
            className="absolute inset-y-0 w-1/4 animate-[qw-sweep_2s_linear_infinite] motion-reduce:hidden"
            style={{
              background:
                "linear-gradient(90deg, transparent, var(--signal) 55%, transparent)",
            }}
          />
          {/* reduced motion: a static dashed rule in signal, so "live" is still legible */}
          <div
            className="absolute inset-0 hidden motion-reduce:block"
            style={{
              backgroundImage:
                "repeating-linear-gradient(90deg, var(--signal) 0 6px, transparent 6px 12px)",
            }}
          />
        </>
      ) : (
        <div className="absolute inset-0 bg-hairline" />
      )}
    </div>
  );
}
