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
import type { Execution } from "@/lib/types";

// §5.4 — progressive disclosure: hosted and local reveal only what each actually needs.
export default function ConnectPage() {
  const router = useRouter();
  const installed = useGithubRepos();
  const connect = useConnectRepo();

  const [fullName, setFullName] = useState("");
  const [execution, setExecution] = useState<Execution>("hosted");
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
        execution,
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

        <RadioCards
          name="execution"
          legend="Where it runs"
          value={execution}
          onChange={(v) => {
            setExecution(v);
            setUrlError("");
          }}
          options={[
            {
              value: "hosted",
              label: "Hosted",
              hint: "We drive the browser against a URL we can reach — staging, preview, production.",
            },
            {
              value: "local",
              label: "Local",
              hint: "A runner on your machine drives the browser, so QWatch can reach localhost.",
            },
          ]}
        />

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
            placeholder={execution === "local" ? "http://localhost:3000" : "https://staging.example.com"}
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
              {execution === "local"
                ? "Your dev server, as you open it in a browser."
                : "The deployed app to test. Private and internal addresses are refused."}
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

        {execution === "local" ? (
          <p className="rounded-[3px] border border-hairline bg-ink-raised p-3 text-[13px] text-bone-dim">
            Local projects need a runner. After connecting, mint a token on{" "}
            <Link href="/app/runners" className="text-signal hover:underline">
              Runners
            </Link>{" "}
            and start the agent in your repo.
          </p>
        ) : null}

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
