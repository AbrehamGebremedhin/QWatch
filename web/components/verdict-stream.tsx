"use client";

import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { cn } from "@/lib/utils";
import { VerdictChip } from "@/components/verdict-chip";
import type { RunCase } from "@/lib/types";

// §5.6 — the left spine of the run panel: the planned case set with live statuses, queued and
// running rows included so the denominator is visible ("7 of 12"), not just what has finished.

const DUR = (ms: number | null | undefined) =>
  ms === null || ms === undefined ? "" : `${(ms / 1000).toFixed(1)}s`;

export function RunStreamRow({
  runCase,
  selected,
  onSelect,
}: {
  runCase: RunCase;
  selected: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-current={selected ? "true" : undefined}
      className={cn(
        "flex w-full items-center gap-3 border-l-2 px-3 py-1.5 text-left transition-colors",
        selected
          ? "border-l-bone bg-ink-raised"
          : "border-l-transparent hover:bg-ink-raised/60",
      )}
    >
      <VerdictChip status={runCase.status} label="" className="w-6 justify-center px-0" />
      <span className="min-w-0 flex-1 truncate font-mono text-[13px]" title={runCase.id}>
        {runCase.id}
      </span>
      <span className="shrink-0 font-mono text-[12px] text-bone-dim">
        {/* a skipped case has no duration, and an empty cell reads as a rendering bug rather
            than as an outcome — cost-cap skips are routine on the free tier (§2.1) */}
        {runCase.status === "running"
          ? "running…"
          : runCase.status === "queued"
            ? "queued"
            : runCase.status === "skip"
              ? "not run"
              : DUR(runCase.duration_ms)}
      </span>
    </button>
  );
}

export function VerdictStream({
  cases,
  selectedId,
  onSelect,
  emptyNote,
}: {
  cases: RunCase[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  emptyNote: React.ReactNode;
}) {
  if (!cases.length) {
    return (
      <div className="px-3 py-6 text-[13px] text-bone-dim">{emptyNote}</div>
    );
  }
  return (
    <div className="divide-y divide-hairline/60">
      <AnimatePresence initial={false}>
        {cases.map((c, i) => (
          <motion.div
            key={c.id}
            // §3 — a resolving row crossfades in; the stagger is capped so a 150-case matrix
            // doesn't spend four seconds arriving
            initial={{ opacity: 0, y: -2 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.22, ease: "easeOut", delay: Math.min(i * 0.03, 0.5) }}
          >
            <RunStreamRow
              runCase={c}
              selected={c.id === selectedId}
              onSelect={() => onSelect(c.id)}
            />
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

/**
 * §9 — the ONE aria-live region in the run panel. It announces a throttled summary, never each
 * row: a per-case announcement plus a tailing log would make the panel unusable with a screen
 * reader. The log carries `aria-live="off"` for the same reason.
 */
const ANNOUNCE_EVERY = 5_000;

export function VerdictSummary({ cases }: { cases: RunCase[] }) {
  const done = cases.filter((c) => !["queued", "running"].includes(c.status)).length;
  const failed = cases.filter((c) => c.status === "fail").length;
  const summary = cases.length
    ? `${done} of ${cases.length} complete${failed ? `, ${failed} failed` : ""}`
    : "";

  // the visible text tracks every tick; the announced text is rate-limited, because four workers
  // resolving at once must not become four interruptions
  const [announced, setAnnounced] = useState("");
  const lastAt = useRef(0);
  useEffect(() => {
    if (!summary || summary === announced) return;
    const wait = Math.max(0, ANNOUNCE_EVERY - (Date.now() - lastAt.current));
    const t = setTimeout(() => {
      lastAt.current = Date.now();
      setAnnounced(summary);
    }, wait);
    return () => clearTimeout(t);
  }, [summary, announced]);

  return (
    <>
      <p className="font-mono text-[12px] text-bone-dim">{summary}</p>
      <div aria-live="polite" aria-atomic="true" className="sr-only">
        {announced}
      </div>
    </>
  );
}
