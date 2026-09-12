"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { CircleSlash, Loader2, RadioTower } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { CostMeter } from "@/components/cost-meter";
import { EvidencePanel } from "@/components/evidence-panel";
import { LogTail } from "@/components/log-tail";
import { ErrorState } from "@/components/page-frame";
import { SignalTrace } from "@/components/signal-trace";
import { VerdictChip } from "@/components/verdict-chip";
import { VerdictStream, VerdictSummary } from "@/components/verdict-stream";
import { useAccount, useCancelRun, useRun, useRunLog } from "@/lib/queries";
import { runDuration, shortId, shortSha, timeAgo } from "@/lib/format";
import { isTerminal } from "@/lib/types";

export default function RunPage() {
  const { id } = useParams<{ id: string }>();
  const account = useAccount();
  const run = useRun(id);
  const live = !!run.data && !isTerminal(run.data.status);
  const log = useRunLog(id, live, run.data?.created);
  const cancel = useCancelRun(id);
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const cases = run.data?.cases ?? [];
  const selected = cases.find((c) => c.id === selectedId) ?? null;
  // §7 — a stalled poll says so on the header instead of silently freezing
  const reconnecting = run.isError || (run.failureCount > 0 && run.isFetching);

  if (run.isError && !run.data) {
    return (
      <div className="p-6">
        <ErrorState message={run.error.message} retry={() => run.refetch()} />
      </div>
    );
  }

  return (
    // desktop is a fixed instrument panel: each region scrolls itself, the page never does.
    // Below lg it stacks and the page scrolls normally (§10). The route crossfade lives in
    // app/app/template.tsx, so it isn't re-declared per page.
    <div className="flex min-h-dvh flex-col lg:h-dvh lg:min-h-0 lg:overflow-hidden">
      <header className="shrink-0">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 px-4 py-3 lg:px-6">
          <div className="flex items-baseline gap-2">
            <span className="eyebrow">Run</span>
            <span className="font-mono text-[16px]">{shortId(id)}</span>
          </div>
          {run.data ? (
            <>
              <Link
                href={run.data.repo_id ? `/app/repos/${run.data.repo_id}` : "/app"}
                className="font-mono text-[13px] hover:text-signal"
              >
                {run.data.repo}
              </Link>
              <span className="font-mono text-[13px] text-bone-dim">
                @ {shortSha(run.data.commit_sha)}
              </span>
              <VerdictChip status={run.data.status} size="md" />
              <span className="font-mono text-[13px] text-bone-dim">
                {runDuration(run.data)}
              </span>
              <CostMeter
                spent={run.data.cost}
                cap={account.data?.limits.cost_cap || undefined}
                className="ml-auto"
              />
              {live ? (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={cancel.isPending || run.data.status === "cancelling"}
                  onClick={async () => {
                    try {
                      await cancel.mutateAsync();
                    } catch (err) {
                      toast.error(err instanceof Error ? err.message : "could not cancel the run");
                    }
                  }}
                >
                  {cancel.isPending ? <Loader2 className="animate-spin" /> : <CircleSlash />}
                  Cancel
                </Button>
              ) : null}
            </>
          ) : (
            <Skeleton className="h-4 w-72" />
          )}
        </div>

        {/* §2.4 — this view's one signal: the run header trace, live only */}
        <SignalTrace live={live} label={live ? "Run in progress" : undefined} />

        {reconnecting ? (
          <p className="flex items-center gap-2 border-b border-hairline bg-flaky/5 px-4 py-1.5 text-[12px] text-flaky lg:px-6">
            <RadioTower className="size-3.5" />
            Reconnecting… the last update was {timeAgo(run.dataUpdatedAt / 1000)}.
          </p>
        ) : null}

        {run.data?.error && run.data.status === "auth_expired" ? (
          <p className="border-b border-hairline bg-flaky/5 px-4 py-2 font-mono text-[12px] text-flaky lg:px-6">
            {run.data.error}
            {run.data.repo_id ? (
              <>
                {" "}
                <Link
                  href={`/app/repos/${run.data.repo_id}`}
                  className="underline underline-offset-2 hover:text-signal"
                >
                  Upload a fresh session
                </Link>
                .
              </>
            ) : null}
          </p>
        ) : run.data?.error ? (
          <p className="border-b border-hairline bg-fail/5 px-4 py-2 font-mono text-[12px] text-fail lg:px-6">
            {run.data.error}
          </p>
        ) : null}
      </header>

      {run.data?.execution === "local" && live && cases.length === 0 ? (
        <LocalRunPending status={run.data.status} />
      ) : null}

      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <section className="flex min-w-0 flex-col border-hairline lg:min-h-0 lg:border-r">
          <div className="flex shrink-0 items-center justify-between border-b border-hairline px-3 py-2">
            <h2 className="eyebrow">Verdict stream</h2>
            <VerdictSummary cases={cases} />
          </div>
          <div className="min-h-0 flex-1 lg:overflow-auto">
            {run.isLoading ? (
              <div className="space-y-2 p-3">
                {[0, 1, 2, 3, 4].map((i) => (
                  <Skeleton key={i} className="h-6 w-full" />
                ))}
              </div>
            ) : (
              <VerdictStream
                cases={cases}
                selectedId={selectedId}
                onSelect={setSelectedId}
                emptyNote={
                  live
                    ? "Waiting for the first case to start."
                    : "Per-case results weren't recorded for this run — the report and the log below have the detail."
                }
              />
            )}
          </div>
        </section>

        <section className="flex min-w-0 flex-col border-t border-hairline lg:min-h-0 lg:border-t-0">
          <div className="shrink-0 border-b border-hairline px-3 py-2">
            <h2 className="eyebrow">Evidence / scope</h2>
          </div>
          <div className="flex min-h-0 flex-1 flex-col lg:overflow-auto">
            {run.data ? (
              <EvidencePanel
                runId={id}
                runStatus={run.data.status}
                hasReport={!!run.data.has_report}
                selected={selected}
                loading={run.isLoading}
              />
            ) : null}
          </div>
        </section>
      </div>

      <LogTail
        text={log.data?.text ?? ""}
        live={live}
        gap={log.data?.gap}
        className="shrink-0 lg:h-[30%] lg:min-h-44"
      />
    </div>
  );
}

/**
 * §5.6 — a local run whose agent hasn't reported yet has no live data, so the panel would be all
 * empty regions. Say what is actually happening instead. Once the agent uploads incrementally,
 * `cases[]` arrives mid-run and this stops rendering on its own.
 */
function LocalRunPending({ status }: { status: string }) {
  return (
    <p className="shrink-0 border-b border-hairline px-4 py-3 text-[13px] text-bone-dim lg:px-6">
      {status === "queued"
        ? "Queued — waiting for a runner on your machine to pick this up."
        : "Running on your machine. Results appear as the runner reports them."}
    </p>
  );
}
