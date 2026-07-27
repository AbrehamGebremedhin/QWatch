"use client";

import { useState } from "react";
import { ChevronRight } from "lucide-react";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import type { PlanCase } from "@/lib/types";

/**
 * §5.5 — a plan area rendered as an instrument channel: a switch, a case count, and an expander
 * that reveals the cases the area actually contains (machine-authored ids and titles, so mono).
 */
export function AreaChannelToggle({
  area,
  cases,
  enabled,
  disabled,
  onToggle,
}: {
  area: string;
  cases: PlanCase[];
  enabled: boolean;
  disabled?: boolean;
  onToggle: (next: boolean) => void;
}) {
  const [open, setOpen] = useState(false);
  const panelId = `area-${area.replace(/\W+/g, "-")}`;

  return (
    <div className={cn("border-b border-hairline", !enabled && "opacity-60")}>
      <div className="flex h-11 items-center gap-3 px-2">
        <Switch
          checked={enabled}
          onCheckedChange={onToggle}
          disabled={disabled}
          aria-label={`Run the ${area} area`}
        />
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          aria-controls={panelId}
          className="flex min-w-0 flex-1 items-center gap-2 text-left"
        >
          <ChevronRight
            className={cn("size-3.5 shrink-0 text-bone-dim transition-transform", open && "rotate-90")}
          />
          <span className="truncate font-display text-[13px]">{area}</span>
          <span className="ml-auto shrink-0 font-mono text-[12px] text-bone-dim">
            {cases.length} {cases.length === 1 ? "case" : "cases"}
          </span>
        </button>
      </div>
      {open ? (
        <ul id={panelId} className="space-y-1 border-t border-hairline bg-ink-sunken px-9 py-2">
          {cases.map((c) => (
            <li key={c.id} className="flex gap-3 font-mono text-[12px]">
              <span className="w-[24ch] shrink-0 truncate text-bone" title={c.id}>
                {c.id}
              </span>
              <span className="min-w-0 truncate text-bone-dim" title={c.title}>
                {c.title}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
