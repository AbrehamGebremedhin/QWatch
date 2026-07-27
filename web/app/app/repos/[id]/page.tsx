"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AreaChannelToggle } from "@/components/area-channel-toggle";
import { EmptyState, ErrorState, PageFrame } from "@/components/page-frame";
import { RadioCards } from "@/components/radio-cards";
import { RunNowButton } from "@/components/run-now-button";
import { SignalTrace } from "@/components/signal-trace";
import { StatusTable, type Column } from "@/components/status-table";
import { VerdictChip } from "@/components/verdict-chip";
import {
  areaSet,
  encodeAreas,
  usePlan,
  useRepo,
  useRunningRuns,
  useRuns,
  useUpdateRepo,
} from "@/lib/queries";
import { cost, runDuration, shortId, shortSha, timeAgo } from "@/lib/format";
import type { Execution, Repo, Run } from "@/lib/types";

export default function RepoPage() {
  const { id } = useParams<{ id: string }>();
  const repo = useRepo(id);
  const running = useRunningRuns();
  const isRunning = !!running.data?.some((r) => r.repo_id === id);

  if (repo.isError) {
    return (
      <PageFrame eyebrow="Repository" title="Not found">
        <ErrorState message={repo.error.message} />
      </PageFrame>
    );
  }

  return (
    <PageFrame
      eyebrow="Repository"
      title={
        repo.data ? (
          <span className="font-mono text-[18px]">{repo.data.full_name}</span>
        ) : (
          <Skeleton className="h-5 w-64" />
        )
      }
      action={repo.data ? <RunNowButton repoId={id} /> : null}
    >
      <Tabs defaultValue="settings">
        {/* underline tabs on a hairline rule — a control panel's section selector, and it keeps
            --signal reserved for "live" rather than spending it on chrome */}
        <TabsList
          variant="line"
          className="w-full justify-start gap-4 rounded-none border-b border-hairline px-0 font-display"
        >
          <TabsTrigger value="settings" className="flex-none px-0">
            Settings
          </TabsTrigger>
          <TabsTrigger value="plan" className="flex-none px-0">
            Plan &amp; areas
          </TabsTrigger>
          <TabsTrigger value="runs" className="flex-none px-0">
            Runs
          </TabsTrigger>
        </TabsList>

        <TabsContent value="settings" className="pt-6">
          {repo.data ? <SettingsTab repo={repo.data} armedIsLive={isRunning} /> : <TabSkeleton />}
        </TabsContent>
        <TabsContent value="plan" className="pt-6">
          {repo.data ? <PlanTab repo={repo.data} /> : <TabSkeleton />}
        </TabsContent>
        <TabsContent value="runs" className="pt-6">
          <RunsTab repoId={id} />
        </TabsContent>
      </Tabs>
    </PageFrame>
  );
}

function TabSkeleton() {
  return (
    <div className="max-w-2xl space-y-4">
      {[0, 1, 2].map((i) => (
        <Skeleton key={i} className="h-10 w-full" />
      ))}
    </div>
  );
}

// -- settings ----------------------------------------------------------------

function SettingsTab({ repo, armedIsLive }: { repo: Repo; armedIsLive: boolean }) {
  const update = useUpdateRepo(repo.id);
  const [url, setUrl] = useState(repo.target_url);
  const [branches, setBranches] = useState(repo.branches);
  const [urlError, setUrlError] = useState("");

  // a poll or another tab can change these under us; the fields follow the server, not the mount
  useEffect(() => setUrl(repo.target_url), [repo.target_url]);
  useEffect(() => setBranches(repo.branches), [repo.branches]);

  const save = async (body: Partial<Repo>, label: string) => {
    try {
      await update.mutateAsync(body);
      toast.success(`${label} saved`);
      setUrlError("");
    } catch (err) {
      const message = err instanceof Error ? err.message : "could not save";
      if ("target_url" in body) setUrlError(message);
      else toast.error(message);
    }
  };

  return (
    <div className="max-w-2xl space-y-8">
      {/* §2.4 — the armed toggle is this view's ONE signal: a live sweep while it is watching */}
      <div className="overflow-hidden rounded-[3px] border border-hairline bg-ink-raised">
        <div className="flex items-center gap-4 p-4">
          <Switch
            checked={!!repo.qa_on_commit}
            onCheckedChange={(v) => save({ qa_on_commit: v ? 1 : 0 }, "QA on commit")}
            aria-label="QA on commit"
          />
          <div className="min-w-0">
            <div className="font-display text-[13px] font-medium">QA on commit</div>
            <p className="mt-0.5 text-[13px] text-bone-dim">
              {repo.qa_on_commit
                ? `Armed — every push to ${repo.branches === "all" ? "any branch" : repo.branches} runs QA.`
                : "Idle — pushes are ignored until you arm this."}
            </p>
          </div>
          <span className="ml-auto shrink-0 font-mono text-[11px] tracking-[0.08em] uppercase">
            {repo.qa_on_commit ? (
              <span className="text-signal">armed</span>
            ) : (
              <span className="text-bone-dim">idle</span>
            )}
          </span>
        </div>
        <SignalTrace
          live={!!repo.qa_on_commit}
          label={armedIsLive ? "A run is in progress" : "Watching for commits"}
        />
      </div>

      <div>
        <Label htmlFor="url" className="eyebrow mb-2 block">
          Target URL
        </Label>
        <div className="flex gap-2">
          <Input
            id="url"
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            // §9 inline-validation: on blur, not on every keystroke
            onBlur={() => url !== repo.target_url && save({ target_url: url }, "Target URL")}
            aria-invalid={!!urlError}
            aria-describedby={urlError ? "url-error" : undefined}
            className="font-mono"
          />
        </div>
        {urlError ? (
          <p id="url-error" className="mt-2 text-[13px] text-fail">
            {urlError}
          </p>
        ) : null}
      </div>

      <div>
        <Label htmlFor="branches" className="eyebrow mb-2 block">
          Branches
        </Label>
        <Input
          id="branches"
          value={branches}
          onChange={(e) => setBranches(e.target.value)}
          onBlur={() => branches !== repo.branches && save({ branches }, "Branches")}
          placeholder="all"
          className="font-mono"
        />
        <p className="mt-2 text-[13px] text-bone-dim">
          <code className="font-mono">all</code>, or a comma-separated list.
        </p>
      </div>

      <RadioCards
        name="execution"
        legend="Where it runs"
        value={repo.execution}
        onChange={(v: Execution) => save({ execution: v }, "Execution")}
        options={[
          { value: "hosted", label: "Hosted", hint: "We reach the target URL and drive it." },
          { value: "local", label: "Local", hint: "A runner on your machine drives localhost." },
        ]}
      />
    </div>
  );
}

// -- plan & areas ------------------------------------------------------------

function PlanTab({ repo }: { repo: Repo }) {
  const plan = usePlan(repo.id);
  const update = useUpdateRepo(repo.id);

  if (plan.isError) return <ErrorState message={plan.error.message} retry={() => plan.refetch()} />;
  if (plan.isLoading) return <TabSkeleton />;
  if (!plan.data?.areas.length) {
    return (
      <EmptyState
        title="Run once to generate the plan."
        body="QWatch reads the repo on its first run and writes a test plan you can then narrow area by area."
        action={<RunNowButton repoId={repo.id} />}
      />
    );
  }

  const areas = plan.data.areas;
  const enabled = areaSet(repo.enabled_areas, areas);
  const allOn = enabled.size >= areas.length;

  const write = async (next: Set<string>) => {
    const enabled_areas = encodeAreas(next, areas);
    if (enabled_areas === null) {
      toast.error("At least one area has to stay enabled — a run needs something to execute.");
      return;
    }
    try {
      await update.mutateAsync({ enabled_areas });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "could not save the area selection");
    }
  };

  return (
    <div className="max-w-3xl">
      <div className="mb-3 flex items-baseline justify-between">
        <p className="text-[13px] text-bone-dim">
          {plan.data.cases.length} cases across {areas.length} areas
          {plan.data.generated ? ` · planned ${timeAgo(plan.data.generated)}` : ""}
        </p>
        {allOn ? null : (
          <Button
            variant="ghost"
            size="sm"
            onClick={() => write(new Set(areas))}
            disabled={update.isPending}
          >
            Enable all
          </Button>
        )}
      </div>
      <div className="border-t border-hairline">
        {areas.map((area) => (
          <AreaChannelToggle
            key={area}
            area={area}
            cases={plan.data.cases.filter((c) => c.area === area)}
            enabled={enabled.has(area)}
            // the last enabled area can't be switched off: '' already means ALL, so "none" has
            // no representation in enabled_areas (see lib/areas.ts)
            disabled={update.isPending || (enabled.has(area) && enabled.size === 1)}
            onToggle={(next) => {
              const set = new Set(enabled);
              if (next) set.add(area);
              else set.delete(area);
              write(set);
            }}
          />
        ))}
      </div>
      {enabled.size === 1 ? (
        <p className="mt-3 text-[13px] text-bone-dim">
          One area left — a repository always runs at least one.
        </p>
      ) : null}
    </div>
  );
}

// -- runs --------------------------------------------------------------------

function RunsTab({ repoId }: { repoId: string }) {
  const router = useRouter();
  const runs = useRuns(repoId);

  const columns: Column<Run>[] = [
    { key: "id", header: "Run", className: "font-mono text-[13px]", cell: (r) => shortId(r.id) },
    {
      key: "commit",
      header: "Commit",
      className: "font-mono text-[13px] text-bone-dim",
      cell: (r) => shortSha(r.commit_sha),
    },
    {
      key: "status",
      header: "Status",
      className: "w-full",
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

  if (runs.isError) return <ErrorState message={runs.error.message} retry={() => runs.refetch()} />;

  return (
    <div className="border-y border-hairline">
      <StatusTable
        columns={columns}
        rows={runs.data}
        rowKey={(r) => r.id}
        loading={runs.isLoading}
        defaultSort={{ key: "created", dir: "desc" }}
        onRowClick={(r) => router.push(`/app/runs/${r.id}`)}
        empty={
          <EmptyState
            title="This repository hasn't run yet."
            body="Trigger one by hand, or arm QA on commit and push."
          />
        }
      />
    </div>
  );
}
