"use client";

import { useEffect, useState } from "react";
import { useReducedMotion } from "motion/react";
import { SignalTrace } from "@/components/signal-trace";
import { VerdictChip } from "@/components/verdict-chip";
import type { Verdict } from "@/lib/types";

// §5.1 — the hero is the product's actual output, not a big number over a gradient: a compact
// verdict stream resolving on a loop, under the signal trace. Same components the console uses.

const DEMO: { id: string; verdict: Verdict; ms: number }[] = [
  { id: "login-works", verdict: "pass", ms: 1200 },
  { id: "checkout-empty-cart", verdict: "pass", ms: 2000 },
  { id: "coupon-applies", verdict: "fail", ms: 3400 },
  { id: "profile-edit", verdict: "pass", ms: 1800 },
  { id: "settings-save", verdict: "pass", ms: 900 },
];

const STEP_MS = 900;
const HOLD_MS = 2600;

export function VerdictDemo() {
  const reduced = useReducedMotion();
  // reduced motion gets the finished state: the meaning is "tests resolve", not the animation
  const [resolved, setResolved] = useState(reduced ? DEMO.length : 0);

  useEffect(() => {
    if (reduced) {
      setResolved(DEMO.length);
      return;
    }
    const done = resolved >= DEMO.length;
    const t = setTimeout(
      () => setResolved(done ? 0 : resolved + 1),
      done ? HOLD_MS : STEP_MS,
    );
    return () => clearTimeout(t);
  }, [resolved, reduced]);

  const running = resolved < DEMO.length;

  return (
    <div
      className="w-full max-w-md overflow-hidden rounded-[3px] border border-hairline bg-ink-raised"
      // decorative: the same information is in the prose beside it, and a screen reader has no
      // use for a five-row loop repeating forever
      aria-hidden
    >
      <div className="flex items-center gap-3 px-3 py-2">
        <span className="eyebrow">Verdict stream</span>
        <span className="ml-auto font-mono text-[11px] text-bone-dim">
          {Math.min(resolved, DEMO.length)} of {DEMO.length}
        </span>
      </div>
      <SignalTrace live={running} />
      <ul className="divide-y divide-hairline/60">
        {DEMO.map((c, i) => {
          const state: Verdict = i < resolved ? c.verdict : i === resolved ? "running" : "queued";
          return (
            <li key={c.id} className="flex items-center gap-3 px-3 py-2">
              <VerdictChip status={state} label="" className="w-6 justify-center px-0" />
              <span className="min-w-0 flex-1 truncate font-mono text-[13px]">{c.id}</span>
              <span className="font-mono text-[12px] text-bone-dim">
                {i < resolved ? `${(c.ms / 1000).toFixed(1)}s` : i === resolved ? "running…" : "queued"}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
