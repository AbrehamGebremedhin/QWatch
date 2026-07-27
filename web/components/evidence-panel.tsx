"use client";

import { ExternalLink, FileText } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { VerdictChip } from "@/components/verdict-chip";
import { reportUrl } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { RunCase, RunStatus } from "@/lib/types";
import { isTerminal } from "@/lib/types";

/**
 * §5.6 — the scope readout: whatever the selected case left behind. With nothing selected it
 * shows the run's own report.
 *
 * §8.11 — `report.html` is untrusted HTML built from the USER'S app. It is framed with `sandbox`
 * and without `allow-same-origin`, so its scripts run in an opaque origin and cannot touch the
 * session cookie. That is defense in depth, not the whole fix: serving it from a second
 * registrable domain behind a signed URL is the correct-under-evolution answer and stays open as
 * a backend ticket (it needs a domain, not a frontend change).
 */
export function EvidencePanel({
  runId,
  runStatus,
  hasReport,
  selected,
  loading,
}: {
  runId: string;
  runStatus: RunStatus;
  hasReport: boolean;
  selected: RunCase | null;
  loading?: boolean;
}) {
  if (loading) {
    return (
      <div className="space-y-3 p-3">
        <Skeleton className="h-40 w-full" />
        <Skeleton className="h-3 w-2/3" />
        <Skeleton className="h-3 w-1/2" />
      </div>
    );
  }

  if (!selected)
    return <ReportEmbed runId={runId} runStatus={runStatus} hasReport={hasReport} />;

  const consoleIssues = (selected.evidence ?? []).filter((e) => /console|error/i.test(e));
  const networkIssues = (selected.evidence ?? []).filter((e) => /request|network|http/i.test(e));

  return (
    <div className="space-y-4 p-3">
      <div>
        <div className="flex items-start gap-2">
          <VerdictChip status={selected.status} />
          {selected.severity ? (
            <span className="font-mono text-[11px] text-bone-dim">
              severity: {selected.severity}
            </span>
          ) : null}
        </div>
        <h3 className="mt-2 font-display text-[14px] font-medium">{selected.title}</h3>
        <p className="mt-0.5 font-mono text-[11px] text-bone-dim">{selected.area}</p>
      </div>

      {selected.reason ? <p className="text-[13px] leading-relaxed">{selected.reason}</p> : null}

      {selected.actual ? (
        <Field label="Actual">
          <p className="text-[13px] leading-relaxed">{selected.actual}</p>
        </Field>
      ) : null}

      {selected.shots?.length ? (
        <Field label="Screenshot">
          {/* eslint-disable-next-line @next/next/no-img-element -- the engine's own artifact,
              served by the API; next/image would need a remote-pattern allowlist for nothing */}
          <img
            src={selected.shots[selected.shots.length - 1]}
            alt={`Final screenshot for ${selected.id}`}
            className="w-full rounded-[3px] border border-hairline"
          />
        </Field>
      ) : null}

      {consoleIssues.length || networkIssues.length ? (
        <Field label="Detected while running">
          <div className="flex gap-4 font-mono text-[12px]">
            <span className={consoleIssues.length ? "text-fail" : "text-bone-dim"}>
              console ×{consoleIssues.length}
            </span>
            <span className={networkIssues.length ? "text-fail" : "text-bone-dim"}>
              network ×{networkIssues.length}
            </span>
          </div>
          <ul className="mt-2 space-y-1">
            {(selected.evidence ?? []).slice(0, 8).map((e, i) => (
              <li key={i} className="font-mono text-[11px] wrap-break-word text-bone-dim">
                {e}
              </li>
            ))}
          </ul>
        </Field>
      ) : null}

      {selected.repro?.length ? (
        <Field label="Repro">
          <ol className="list-inside list-decimal space-y-1 text-[13px]">
            {selected.repro.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ol>
        </Field>
      ) : null}

      {hasReport ? (
        <a
          href={reportUrl(runId)}
          target="_blank"
          rel="noreferrer noopener"
          className="inline-flex items-center gap-1.5 text-[13px] text-signal underline-offset-4 hover:underline"
        >
          Full report
          <ExternalLink className="size-3.5" />
        </a>
      ) : null}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="eyebrow mb-1.5">{label}</div>
      {children}
    </div>
  );
}

function ReportEmbed({
  runId,
  runStatus,
  hasReport,
}: {
  runId: string;
  runStatus: RunStatus;
  hasReport: boolean;
}) {
  if (!isTerminal(runStatus)) {
    return (
      <div className="p-3 text-[13px] text-bone-dim">
        Select a case to dock its evidence here. The full report is written when the run finishes.
      </div>
    );
  }
  // §9.5 — never frame a 404: a run that died before writing artifacts says so and points at the log
  if (!hasReport) {
    return (
      <div className="p-3 text-[13px] text-bone-dim">
        No report for this run — it ended before the engine wrote one. The log below is what there is.
      </div>
    );
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex items-center gap-2 px-3 py-2">
        <FileText className="size-3.5 text-bone-dim" />
        <span className="eyebrow">Report</span>
        <a
          href={reportUrl(runId)}
          target="_blank"
          rel="noreferrer noopener"
          className="ml-auto text-[12px] text-signal underline-offset-4 hover:underline"
        >
          Open
        </a>
      </div>
      <iframe
        src={reportUrl(runId)}
        title="Run report"
        // untrusted, user-app-derived HTML: no allow-same-origin, so it gets an opaque origin
        sandbox="allow-popups allow-popups-to-escape-sandbox"
        referrerPolicy="no-referrer"
        className={cn("min-h-64 w-full flex-1 border-t border-hairline bg-white")}
      />
    </div>
  );
}
