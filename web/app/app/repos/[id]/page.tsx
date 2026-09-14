"use client";

import { useParams, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { KeyRound, Loader2, Trash2, Upload } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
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
  useDeleteRepoAuth,
  usePlan,
  usePutRepoAuth,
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

      {/* A CI repository has nothing to choose: the Action runs the engine in its own workflow and
          reports here. The hosted | local switch survives only for repositories connected before
          that was the default (hold B.2) — it is not offered to new ones, and there is no way back
          into it from CI. */}
      {repo.execution === "ci" ? (
        <div className="rounded-[3px] border border-hairline bg-ink-raised p-4">
          <div className="eyebrow mb-1 text-bone-dim">Where it runs</div>
          <p className="text-[13px]">
            This repository&apos;s own GitHub Actions workflow, against the{" "}
            <code className="font-mono">.qwatch/</code> directory it commits. Results are ingested
            here after each run.
          </p>
        </div>
      ) : (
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
      )}

      <div className="overflow-hidden rounded-[3px] border border-hairline bg-ink-raised">
        <div className="flex items-center gap-4 p-4">
          <Switch
            checked={!!repo.auto_file_issues}
            onCheckedChange={(v) => save({ auto_file_issues: v ? 1 : 0 }, "Auto-file issues")}
            aria-label="Auto-file issues"
          />
          <div className="min-w-0">
            <div className="font-display text-[13px] font-medium">Auto-file issues</div>
            <p className="mt-0.5 text-[13px] text-bone-dim">
              File a GitHub issue for each new failure ingested from CI — deduped against ones
              already open. Applies to runs the lens ingests, independent of whatever your own
              CI workflow&apos;s <code className="font-mono">qwatch.toml</code> does.
            </p>
          </div>
        </div>
      </div>

      <AuthSection repo={repo} />
      <InitScriptSection repo={repo} />
    </div>
  );
}

// -- authentication (§IMPL-2 2B.1) --------------------------------------------

function AuthSection({ repo }: { repo: Repo }) {
  const putAuth = usePutRepoAuth(repo.id);
  const deleteAuth = useDeleteRepoAuth(repo.id);
  const fileRef = useRef<HTMLInputElement>(null);

  const onFile = async (file: File) => {
    const text = await file.text();
    try {
      JSON.parse(text); // a quick sanity check; the API does the real structural validation
    } catch {
      toast.error(`${file.name} isn't valid JSON`);
      return;
    }
    try {
      await putAuth.mutateAsync(text);
      toast.success("Session uploaded");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "could not upload the session");
    }
  };

  return (
    <div>
      <div className="eyebrow mb-2 flex items-center gap-1.5">
        <KeyRound className="size-3.5" />
        Authentication
      </div>
      <div className="rounded-[3px] border border-hairline bg-ink-raised p-4">
        <div className="flex items-start justify-between gap-3">
          <p className="text-[13px] text-bone-dim">
            {repo.has_auth ? (
              <>
                Configured
                {repo.auth_state_updated ? ` — updated ${timeAgo(repo.auth_state_updated)}` : ""}.
                Cases past a login wall run signed in.
              </>
            ) : (
              "Not configured — cases past a login wall run logged out."
            )}
          </p>
          {repo.has_auth ? (
            <Button
              size="sm"
              variant="outline"
              disabled={deleteAuth.isPending}
              onClick={async () => {
                try {
                  await deleteAuth.mutateAsync();
                  toast.success("Session removed");
                } catch (err) {
                  toast.error(err instanceof Error ? err.message : "could not remove the session");
                }
              }}
            >
              {deleteAuth.isPending ? <Loader2 className="animate-spin" /> : <Trash2 />}
              Remove
            </Button>
          ) : null}
        </div>
        <p className="mt-3 text-[12px] text-bone-dim">
          Run <code className="font-mono">qwatch auth</code> against this target from a machine
          that can reach it, then upload the <code className="font-mono">.qwatch/auth.json</code>{" "}
          it saves. It&apos;s a live session — encrypted at rest, and never shown again once
          uploaded.
        </p>
        <input
          ref={fileRef}
          type="file"
          accept="application/json,.json"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) onFile(file);
            e.target.value = "";
          }}
        />
        <Button
          size="sm"
          variant="outline"
          className="mt-3"
          disabled={putAuth.isPending}
          onClick={() => fileRef.current?.click()}
        >
          {putAuth.isPending ? <Loader2 className="animate-spin" /> : <Upload />}
          Upload session file
        </Button>
      </div>
    </div>
  );
}

function InitScriptSection({ repo }: { repo: Repo }) {
  const update = useUpdateRepo(repo.id);
  const [script, setScript] = useState("");

  return (
    <div>
      <Label htmlFor="init-script" className="eyebrow mb-2 block">
        Init script <span className="normal-case text-bone-dim">(optional)</span>
      </Label>
      <Textarea
        id="init-script"
        rows={3}
        placeholder="localStorage.setItem('token', '...')"
        value={script}
        onChange={(e) => setScript(e.target.value)}
        onBlur={async () => {
          if (!script) return;
          try {
            await update.mutateAsync({ init_script: script });
            toast.success("Init script saved");
            setScript("");
          } catch (err) {
            toast.error(err instanceof Error ? err.message : "could not save the init script");
          }
        }}
        className="font-mono text-[13px]"
      />
      <p className="mt-2 text-[13px] text-bone-dim">
        JavaScript run before app code on every page load — for apps where a token in{" "}
        <code className="font-mono">localStorage</code> is all it takes. Write-only: it never
        appears here again once saved, since it can carry a secret. Leave blank to keep the
        current value.
      </p>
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
