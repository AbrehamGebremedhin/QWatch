"use client";

import { Check, Minus } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { githubLoginUrl } from "@/lib/api";
import { useTiers } from "@/lib/queries";
import { cn } from "@/lib/utils";
import type { TierInfo } from "@/lib/types";

// The same GET /tiers the billing page reads, which is the same table that enforces the limits
// when a run is configured — so the public page cannot promise something a run won't do.

const ORDER = ["free", "pro", "max"];
const BLURB: Record<string, string> = {
  free: "Watch one project's critical path and see what QWatch finds.",
  pro: "What a team runs day to day: deeper plans, mobile, chat notifications.",
  max: "Every browser, no depth limits, metered usage instead of a cap.",
};

const line = (n: number) => (n ? n.toLocaleString() : "Unlimited");

function facts(t: TierInfo) {
  return [
    `${line(t.monthly_runs)} runs per month`,
    `${line(t.max_cases)} test cases per plan`,
    t.cost_cap ? `$${t.cost_cap.toFixed(2)} cost cap per run` : "Metered usage, no cap",
    `${t.browsers.join(", ")} · ${t.viewports.join(", ")}`,
    t.channels.length ? `Notifications: ${t.channels.join(", ")}` : "Markdown and HTML reports",
  ];
}

export function Pricing() {
  const tiers = useTiers();
  const sorted = (tiers.data ?? []).slice().sort((a, b) => ORDER.indexOf(a.id) - ORDER.indexOf(b.id));

  if (tiers.isLoading) {
    return (
      <div className="grid gap-4 md:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-64 w-full" />
        ))}
      </div>
    );
  }

  return (
    <div className="grid gap-4 md:grid-cols-3">
      {sorted.map((t) => (
        <div
          key={t.id}
          className={cn(
            "flex flex-col rounded-[3px] border border-hairline bg-ink-raised p-5",
            // achromatic emphasis: --signal means watching/live, not "we'd like you to pick this"
            t.id === "pro" && "border-bone/40",
          )}
        >
          <h3 className="font-display text-[20px] font-medium capitalize">{t.id}</h3>
          <p className="mt-2 min-h-12 text-[13px] text-bone-dim">{BLURB[t.id]}</p>
          <ul className="mt-4 flex-1 space-y-2">
            {facts(t).map((f) => (
              <li key={f} className="flex gap-2 font-mono text-[12px]">
                <Check className="mt-px size-3.5 shrink-0 text-bone-dim" />
                {f}
              </li>
            ))}
            <li className="flex gap-2 font-mono text-[12px] text-bone-dim">
              {t.secrets ? (
                <Check className="mt-px size-3.5 shrink-0" />
              ) : (
                <Minus className="mt-px size-3.5 shrink-0" />
              )}
              {t.secrets ? "Private repositories" : "Public repositories only"}
            </li>
          </ul>
          <a
            href={githubLoginUrl()}
            className="mt-6 inline-flex h-9 items-center justify-center rounded-[3px] bg-bone px-4 font-display text-[13px] font-medium text-ink transition-colors hover:bg-bone/90"
          >
            {t.id === "free" ? "Start free" : `Start on ${t.id}`}
          </a>
        </div>
      ))}
    </div>
  );
}
