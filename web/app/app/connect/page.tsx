"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PageFrame } from "@/components/page-frame";
import { RadioCards } from "@/components/radio-cards";
import { useConnectRepo, useGithubRepos } from "@/lib/queries";

// Connecting a repository means adding the Action to it: the engine runs in the customer's own CI
// against artifacts in their own repository, and this control plane is a lens over results it does
// not own (docs/ASSESSMENT.md §7). The hosted | local execution split this page used to offer is
// retired from the UI (docs/IMPL-1-CUTS-AND-HOLDS.md hold B.2, docs/IMPL-3-PHASED-PLAN.md stage 2
// item 7) — both remain valid values on the API and on repositories already using them, but a new
// repository is a CI one. Hosted execution returns as a deliberate convenience tier at stage 6.
export default function ConnectPage() {
  const router = useRouter();
  const installed = useGithubRepos();
  const connect = useConnectRepo();

  const [fullName, setFullName] = useState("");
  const [targetUrl, setTargetUrl] = useState("");
  const [branchMode, setBranchMode] = useState<"all" | "list">("all");
  const [branchList, setBranchList] = useState("main");
  const [urlError, setUrlError] = useState("");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setUrlError("");
    try {
      const repo = await connect.mutateAsync({
        full_name: fullName,
        target_url: targetUrl,
        execution: "ci",
        branches: branchMode === "all" ? "all" : branchList,
      });
      toast.success(`Watching ${repo.full_name}`);
      router.push(`/app/repos/${repo.id}`);
    } catch (err) {
      const message = err instanceof Error ? err.message : "could not connect the repository";
      // the SSRF check is server-side and reports on the URL — put it next to the field
      if (/url|address|resolve|blocked|http/i.test(message)) setUrlError(message);
      else toast.error(message);
    }
  }

  return (
    <PageFrame eyebrow="Connect" title="Watch a repository">
      <form onSubmit={submit} className="max-w-2xl space-y-8">
        <div>
          <Label htmlFor="repo" className="eyebrow mb-2 block">
            Repository
          </Label>
          {installed.isError ? (
            <>
              <p className="mb-2 text-[13px] text-flaky" title={installed.error.message}>
                We couldn&apos;t reach GitHub for your installed repositories. Type the name
                below, or{" "}
                <Link href="/app/settings" className="text-signal hover:underline">
                  check the GitHub connection
                </Link>
                .
              </p>
              <Input
                id="repo"
                required
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="owner/name"
                pattern="[^/\s]+/[^/\s]+"
                className="font-mono"
              />
            </>
          ) : (
            <select
              id="repo"
              required
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              disabled={installed.isLoading}
              className="h-9 w-full rounded-[3px] border border-hairline bg-ink-sunken px-2 font-mono text-[13px] text-bone disabled:opacity-50"
            >
              <option value="">
                {installed.isLoading ? "Loading your repositories…" : "Choose a repository"}
              </option>
              {installed.data?.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          )}
        </div>

        <div>
          <Label htmlFor="url" className="eyebrow mb-2 block">
            Target URL
          </Label>
          <Input
            id="url"
            type="url"
            required
            value={targetUrl}
            onChange={(e) => setTargetUrl(e.target.value)}
            onBlur={() => setUrlError("")}
            placeholder="https://staging.example.com"
            aria-invalid={!!urlError}
            aria-describedby={urlError ? "url-error" : "url-hint"}
            className="font-mono"
          />
          {urlError ? (
            <p id="url-error" className="mt-2 text-[13px] text-fail">
              {urlError}
            </p>
          ) : (
            <p id="url-hint" className="mt-2 text-[13px] text-bone-dim">
              The deployed app this repository&apos;s runs report against. A pull request tests its
              own preview URL instead, resolved by the Action.
            </p>
          )}
        </div>

        <div>
          <RadioCards
            name="branches"
            legend="Branches to watch"
            value={branchMode}
            onChange={setBranchMode}
            options={[
              { value: "all", label: "All branches", hint: "Every push runs QA." },
              { value: "list", label: "Specific branches", hint: "Only the ones you name." },
            ]}
          />
          {branchMode === "list" ? (
            <div className="mt-3">
              <Label htmlFor="branch-list" className="mb-2 block text-[13px] text-bone-dim">
                Comma-separated branch names
              </Label>
              <Input
                id="branch-list"
                required
                value={branchList}
                onChange={(e) => setBranchList(e.target.value)}
                placeholder="main, release"
                className="font-mono"
              />
            </div>
          ) : null}
        </div>

        <p className="rounded-[3px] border border-hairline bg-ink-raised p-3 text-[13px] text-bone-dim">
          Runs execute in this repository&apos;s own GitHub Actions workflow, against a{" "}
          <code className="font-mono">.qwatch/</code> directory you commit and keep. After
          connecting, mint an ingest token on{" "}
          <Link href="/app/tokens" className="text-signal hover:underline">
            Tokens
          </Link>{" "}
          and add the Action to the repository — results appear here once it runs.
        </p>

        <div className="flex items-center gap-3 border-t border-hairline pt-6">
          <Button type="submit" disabled={connect.isPending}>
            {connect.isPending ? <Loader2 className="animate-spin" /> : null}
            {connect.isPending ? "Connecting…" : "Connect repository"}
          </Button>
          <Button variant="ghost" render={<button type="button" />} onClick={() => router.back()}>
            Cancel
          </Button>
        </div>
      </form>
    </PageFrame>
  );
}
