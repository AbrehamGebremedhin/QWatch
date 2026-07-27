"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowDownToLine } from "lucide-react";
import { Button } from "@/components/ui/button";
import { SignalTrace } from "@/components/signal-trace";
import { cn } from "@/lib/utils";

const VIEW_LINES = 2000; // §7: capped so memory stays flat on a long run

/**
 * §6 / §9 — the live log tail. Deliberately NOT an aria-live region: a tail that never stops
 * talking cannot be used with a screen reader, so this is `role="log"` with `aria-live="off"` and
 * a real "jump to end" control — a screen-reader user *inspects* it rather than hears it. The one
 * announcing region per run panel is the throttled verdict summary instead.
 *
 * ponytail: overflow scrolling over the last VIEW_LINES lines, not a windowing library. At 2k
 * lines of monospace text the DOM cost is unmeasurable; swap in a virtualizer if a run ever needs
 * a 100k-line view.
 */
export function LogTail({
  text,
  live,
  gap,
  className,
}: {
  text: string;
  live: boolean;
  /** the cursor could not be honoured — draw the break instead of splicing silently (§8.2) */
  gap?: boolean;
  className?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [pinned, setPinned] = useState(true);

  const lines = text ? text.split("\n") : [];
  const shown = lines.length > VIEW_LINES ? lines.slice(-VIEW_LINES) : lines;
  const dropped = lines.length - shown.length;

  // follow the tail only while the reader is already at the bottom; scrolling up must stick
  useLayoutEffect(() => {
    if (pinned && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text, pinned]);

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const onScroll = () =>
      setPinned(el.scrollHeight - el.scrollTop - el.clientHeight < 24);
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <section className={cn("flex min-h-0 flex-col border-t border-hairline", className)}>
      <div className="flex items-center gap-3 px-3 py-2">
        <h2 className="eyebrow">Log</h2>
        <div className="flex-1">
          <SignalTrace live={live} label={live ? "Log is streaming" : undefined} />
        </div>
        {!pinned ? (
          <Button
            size="xs"
            variant="outline"
            onClick={() => {
              setPinned(true);
              if (box.current) box.current.scrollTop = box.current.scrollHeight;
            }}
          >
            <ArrowDownToLine />
            Jump to end
          </Button>
        ) : null}
      </div>
      <div
        ref={box}
        role="log"
        aria-live="off"
        aria-label="Engine output"
        tabIndex={0}
        className="min-h-40 flex-1 overflow-auto bg-ink-sunken px-3 py-2 font-mono text-[12px] leading-[1.55] whitespace-pre-wrap"
      >
        {gap || dropped > 0 ? (
          <div className="my-1 flex items-center gap-2 text-[11px] text-flaky">
            <span className="h-px flex-1 bg-flaky/40" />
            {dropped > 0 ? `${dropped.toLocaleString()} earlier lines not shown` : "log gap"}
            <span className="h-px flex-1 bg-flaky/40" />
          </div>
        ) : null}
        {shown.length ? shown.join("\n") : <span className="text-bone-dim">No output yet.</span>}
      </div>
    </section>
  );
}
