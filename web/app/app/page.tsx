"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { PlugZap, Plus } from "lucide-react";
import { LinkButton } from "@/components/link-button";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusTable, type Column } from "@/components/status-table";
import { RepoStatusDot, VerdictChip } from "@/components/verdict-chip";
import { RunNowButton } from "@/components/run-now-button";
import { EmptyState, ErrorState, PageFrame, SectionHead } from "@/components/page-frame";
import { useRepos, useRunningRuns, useRuns } from "@/lib/queries";
import { cost, runDuration, shortId, shortSha, timeAgo } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { Repo, Run } from "@/lib/types";

export default function DashboardPage() {
  const router = useRouter();
  const repos = useRepos();
  const runs = useRuns();
  // §7 — ONE aggregate poll for the whole dashboard's liveness, mapped onto rows below
  const running = useRunningRuns();
  const liveRepoIds = new Set((running.data ?? []).map((r) => r.repo_id).filter(Boolean));

  const runColumns: Column<Run>[] = [
    {
      key: "id",
      header: "Run",
      className: "font-mono text-[13px]",
      cell: (r) => shortId(r.id),
    },
    {
      key: "repo",
      // §2.2 boundary case: a repo name is a GitHub identifier, so mono — and the widest column.
      // §11.1's empirical finding: at 1024px a 38-char owner/name plus six data columns does not
      // fit. That is a column-set limit, not a font one, so this column absorbs the slack and
      // truncates last, with the full identifier on hover and in the accessible name.
      header: "Repository",
      className: "font-mono text-[13px] w-full max-w-0",
      sort: (a, b) => a.repo.localeCompare(b.repo),
      cell: (r) => (
        <span className="block truncate" title={r.repo}>
          {r.repo}
        </span>
      ),
    },
    {
      key: "commit",
      header: "Commit",
      className: "font-mono text-[13px] text-bone-dim",
      cell: (r) => shortSha(r.commit_sha),
    },
    {
      key: "status",
      header: "Status",
      sort: (a, b) => a.status.localeCompare(b.status),
      cell: (r) => <VerdictChip status={r.status} />,
    },
    {
      key: "cost",
      header: "Cost",
      className: "font-mono text-[13px] text-right",
      headerClassName: "text-right",
      sort: (a, b) => a.cost - b.cost,
      cell: (r) => cost(r.cost),
    },
    {
      key: "duration",
      header: "Duration",
      className: "font-mono text-[13px] text-right",
      headerClassName: "text-right",
      sort: (a, b) => (a.finished ?? 0) - a.created - ((b.finished ?? 0) - b.created),
      cell: (r) => runDuration(r),
    },
    {
      key: "created",
      header: "Started",
      className: "font-mono text-[13px] text-bone-dim text-right",
      headerClassName: "text-right",
      sort: (a, b) => a.created - b.created,
      cell: (r) => timeAgo(r.created),
    },
  ];

  return (
    <PageFrame
      eyebrow="Console"
      title="Dashboard"
      action={
        <LinkButton href="/app/connect">
          <Plus />
          Connect a repository
        </LinkButton>
      }
    >
      <section className="mb-10">
        <SectionHead>Repositories</SectionHead>
        {repos.isError ? (
          <ErrorState message={repos.error.message} retry={() => repos.refetch()} />
        ) : repos.isLoading ? (
          <div className="divide-y divide-hairline border-y border-hairline">
            {[0, 1, 2].map((i) => (
              <div key={i} className="flex h-10 items-center gap-4 px-2">
                <Skeleton className="h-3 w-48" />
                <Skeleton className="ml-auto h-3 w-24" />
              </div>
            ))}
          </div>
        ) : !repos.data?.length ? (
          <EmptyState
            title="Connect a repository to start watching it."
            body="QWatch reads the repo, writes a test plan, then drives a real browser against your app on every commit you arm."
            action={<LinkButton href="/app/connect">Connect a repository</LinkButton>}
          />
        ) : (
          <div className="divide-y divide-hairline border-y border-hairline">
            {repos.data.map((repo) => (
              <RepoRow
                key={repo.id}
                repo={repo}
                runs={runs.data}
                live={liveRepoIds.has(repo.id)}
              />
            ))}
          </div>
        )}
      </section>

      <section>
        <SectionHead>Recent runs</SectionHead>
        {runs.isError ? (
          <ErrorState message={runs.error.message} retry={() => runs.refetch()} />
        ) : (
          <div className="border-y border-hairline">
            <StatusTable
              columns={runColumns}
              rows={runs.data}
              rowKey={(r) => r.id}
              loading={runs.isLoading}
              defaultSort={{ key: "created", dir: "desc" }}
              onRowClick={(r) => router.push(`/app/runs/${r.id}`)}
              empty={
                <EmptyState
                  title="No runs yet."
                  body="Arm a repository for QA on commit, or trigger a run by hand from its page."
                />
              }
            />
          </div>
        )}
      </section>
    </PageFrame>
  );
}

function RepoRow({
  repo,
  runs,
  live,
}: {
  repo: Repo;
  runs: Run[] | undefined;
  live: boolean;
}) {
  const last = runs?.find((r) => r.repo_id === repo.id);
  return (
    <div className="flex min-h-10 flex-wrap items-center gap-x-4 gap-y-1 px-2 py-1.5">
      {/* §2.4 — this view's signal is the live dot; "armed" reads as text so the two don't
          compete for the same meaning in one view */}
      <RepoStatusDot
        live={live}
        title={live ? "A run is in progress" : repo.qa_on_commit ? "Armed, idle" : "Not armed"}
      />
      <Link
        href={`/app/repos/${repo.id}`}
        // below sm the identifier gets its own line rather than being squeezed to 8 characters
        className="w-full min-w-0 truncate font-mono text-[13px] hover:text-signal sm:w-auto sm:flex-1"
      >
        {repo.full_name}
      </Link>
      {/* §9.5 — an uninstalled GitHub App shows here rather than surfacing as a mystery run
          failure later. Past runs stay readable either way. */}
      {repo.connected === 0 ? (
        <span className="inline-flex items-center gap-2 font-display text-[11px] tracking-[0.06em] uppercase text-flaky">
          <PlugZap className="size-3.5" />
          disconnected
          <Link
            href="/app/settings"
            className="text-signal normal-case tracking-normal hover:underline"
          >
            Reconnect
          </Link>
        </span>
      ) : null}
      <span className="rounded-[3px] border border-hairline px-1.5 py-0.5 font-display text-[11px] tracking-[0.06em] uppercase text-bone-dim">
        {repo.execution}
      </span>
      <span className="font-mono text-[12px] text-bone-dim">
        {repo.branches === "all" ? "all branches" : repo.branches}
      </span>
      <span
        className={cn(
          "font-display text-[11px] tracking-[0.06em] uppercase",
          repo.qa_on_commit ? "text-signal" : "text-bone-dim",
        )}
      >
        {repo.qa_on_commit ? "armed" : "idle"}
      </span>
      <span className="w-[13ch] text-right">
        {live ? (
          <VerdictChip status="running" />
        ) : last ? (
          <VerdictChip status={last.status} />
        ) : (
          <span className="text-bone-dim">—</span>
        )}
      </span>
      <RunNowButton repoId={repo.id} size="sm" />
    </div>
  );
}
