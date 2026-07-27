import { Progress } from "@/components/ui/progress";
import { cost as fmtCost } from "@/lib/format";
import { cn } from "@/lib/utils";

/**
 * §5.6 — the header's cost meter. The tier's `cost_cap` is a hard per-run budget, and hitting it
 * skips the remaining cases (§9.5), so the number needs its ceiling next to it, not on its own.
 * An uncapped plan has no bar to draw — the figure alone is the honest rendering.
 */
export function CostMeter({
  spent,
  cap,
  className,
}: {
  spent: number;
  cap: number | undefined;
  className?: string;
}) {
  const pct = cap ? Math.min(100, (spent / cap) * 100) : 0;
  const near = cap ? spent >= cap * 0.8 : false;

  return (
    <div className={cn("min-w-[9rem]", className)}>
      <div className="flex items-baseline justify-between gap-2 font-mono text-[13px]">
        <span className={cn(near && "text-flaky")}>{fmtCost(spent)}</span>
        <span className="text-[11px] text-bone-dim">
          {cap ? `of ${fmtCost(cap)} cap` : "metered"}
        </span>
      </div>
      {cap ? (
        <Progress
          value={pct}
          aria-label={`Run cost: ${fmtCost(spent)} of a ${fmtCost(cap)} cap`}
          className="mt-1 h-1 rounded-none bg-hairline"
        />
      ) : null}
    </div>
  );
}
