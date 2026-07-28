"use client";

import { Check, Loader2, Minus } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { ErrorState, PageFrame, SectionHead } from "@/components/page-frame";
import { useAccount, useCheckout, useTiers } from "@/lib/queries";
import { cn } from "@/lib/utils";
import type { TierInfo } from "@/lib/types";

const ORDER = ["free", "pro", "max"];
const unlimited = (n: number) => (n ? n.toLocaleString() : "unlimited");

const ROWS: { label: string; value: (t: TierInfo) => React.ReactNode }[] = [
  { label: "Runs per month", value: (t) => unlimited(t.monthly_runs) },
  { label: "Test cases per plan", value: (t) => unlimited(t.max_cases) },
  { label: "Areas planned", value: (t) => unlimited(t.max_areas) },
  { label: "Cost cap per run", value: (t) => (t.cost_cap ? `$${t.cost_cap.toFixed(2)}` : "metered") },
  { label: "Browsers", value: (t) => t.browsers.join(", ") },
  { label: "Viewports", value: (t) => t.viewports.join(", ") },
  { label: "Notification channels", value: (t) => (t.channels.length ? t.channels.join(", ") : "—") },
  { label: "Release sign-off memo", value: (t) => <Flag on={t.signoff} /> },
  { label: "Accessibility checks", value: (t) => <Flag on={t.a11y} /> },
  { label: "Private repositories", value: (t) => <Flag on={t.secrets} /> },
];

// §2.1 — deliberately NOT --pass green: status colours are quarantined to verdicts, and
// "this plan includes a11y checks" is a feature, not a result. Icon + label carries it.
function Flag({ on }: { on: boolean }) {
  return on ? (
    <span className="inline-flex items-center gap-1 text-bone">
      <Check className="size-3.5" /> yes
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-bone-dim">
      <Minus className="size-3.5" /> no
    </span>
  );
}

export default function BillingPage() {
  const account = useAccount();
  const tiers = useTiers();
  const checkout = useCheckout();

  const current = account.data?.tier;
  const sorted = (tiers.data ?? []).slice().sort((a, b) => ORDER.indexOf(a.id) - ORDER.indexOf(b.id));

  const upgrade = async (tier: string) => {
    try {
      const { url } = await checkout.mutateAsync(tier);
      window.location.href = url;
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "could not start checkout");
    }
  };

  return (
    <PageFrame eyebrow="Account" title="Billing">
      {account.isError ? (
        <ErrorState message={account.error.message} retry={() => account.refetch()} />
      ) : null}

      <section className="mb-10 max-w-md rounded-[3px] border border-hairline bg-ink-raised p-4">
        <div className="eyebrow">Current plan</div>
        {account.data ? (
          <>
            <div className="mt-1 font-display text-[20px] font-medium capitalize">
              {account.data.tier}
            </div>
            <UsageBar
              used={account.data.runs_this_month}
              limit={account.data.limits.monthly_runs}
            />
            {account.data.subscribed ? (
              <p className="mt-3 text-[12px] text-bone-dim">
                Billed through Stripe. Cancelling keeps your runs and reports — the account simply
                returns to the free plan at the end of the period.
              </p>
            ) : null}
          </>
        ) : (
          <Skeleton className="mt-2 h-10 w-40" />
        )}
      </section>

      <section>
        <SectionHead>Plans</SectionHead>
        {tiers.isLoading ? (
          <Skeleton className="h-72 w-full" />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[36rem] border-collapse text-[13px]">
              <thead>
                <tr className="border-y border-hairline">
                  <th className="eyebrow py-2 text-left font-normal">Limit</th>
                  {sorted.map((t) => (
                    <th key={t.id} className="px-3 py-2 text-left">
                      <span
                        className={cn(
                          "font-display text-[14px] font-medium capitalize",
                          t.id === current && "text-signal",
                        )}
                      >
                        {t.id}
                      </span>
                      {t.id === current ? (
                        <span className="ml-2 font-mono text-[10px] tracking-[0.08em] uppercase text-bone-dim">
                          current
                        </span>
                      ) : null}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ROWS.map((row) => (
                  <tr key={row.label} className="border-b border-hairline">
                    <th scope="row" className="py-2 pr-3 text-left font-normal text-bone-dim">
                      {row.label}
                    </th>
                    {sorted.map((t) => (
                      <td key={t.id} className="px-3 py-2 font-mono text-[12px]">
                        {row.value(t)}
                      </td>
                    ))}
                  </tr>
                ))}
                <tr>
                  <td />
                  {sorted.map((t) => (
                    <td key={t.id} className="px-3 pt-4">
                      {t.id === current ? (
                        <span className="text-[12px] text-bone-dim">Your plan</span>
                      ) : t.id === "free" ? (
                        <span className="text-[12px] text-bone-dim">
                          Cancel to return here
                        </span>
                      ) : (
                        <Button
                          size="sm"
                          disabled={checkout.isPending}
                          onClick={() => upgrade(t.id)}
                        >
                          {checkout.isPending ? <Loader2 className="animate-spin" /> : null}
                          Upgrade
                        </Button>
                      )}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        )}
      </section>
    </PageFrame>
  );
}

function UsageBar({ used, limit }: { used: number; limit: number }) {
  if (!limit) {
    return (
      <p className="mt-2 font-mono text-[13px] text-bone-dim">
        {used.toLocaleString()} runs in the last 30 days · unlimited
      </p>
    );
  }
  const pct = Math.min(100, (used / limit) * 100);
  return (
    <div className="mt-3">
      <div className="flex items-baseline justify-between font-mono text-[13px]">
        <span className={cn(used >= limit && "text-flaky")}>
          {used} of {limit} runs
        </span>
        <span className="text-[11px] text-bone-dim">last 30 days</span>
      </div>
      <Progress
        value={pct}
        aria-label={`${used} of ${limit} monthly runs used`}
        className="mt-1 h-1 rounded-none bg-hairline"
      />
    </div>
  );
}
