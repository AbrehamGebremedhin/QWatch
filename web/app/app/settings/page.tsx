"use client";

import { useRouter } from "next/navigation";
import { ExternalLink, Loader2, LogOut } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PageFrame, SectionHead } from "@/components/page-frame";
import { githubLoginUrl } from "@/lib/api";
import { useAccount, useLogout, useRepos } from "@/lib/queries";

export default function SettingsPage() {
  const router = useRouter();
  const account = useAccount();
  const repos = useRepos();
  const logout = useLogout();

  const disconnected = repos.data?.filter((r) => r.connected === 0) ?? [];

  return (
    <PageFrame eyebrow="Account" title="Settings">
      <div className="max-w-2xl space-y-10">
        <section>
          <SectionHead>Account</SectionHead>
          <dl className="divide-y divide-hairline border-y border-hairline">
            <Row label="GitHub account">
              {account.data ? (
                <span className="font-mono text-[13px]">{account.data.github_login ?? "—"}</span>
              ) : (
                <Skeleton className="h-3 w-32" />
              )}
            </Row>
            <Row label="Plan">
              <span className="font-display text-[13px] capitalize">
                {account.data?.tier ?? "…"}
              </span>
            </Row>
            <Row label="Runs, last 30 days">
              <span className="font-mono text-[13px]">
                {account.data?.runs_this_month ?? "—"}
              </span>
            </Row>
          </dl>
        </section>

        <section>
          <SectionHead>GitHub connection</SectionHead>
          {/* §9.5 — an uninstalled app is reported here, not discovered when the next run fails */}
          {disconnected.length ? (
            <div className="mb-3 rounded-[3px] border border-flaky/40 bg-flaky/5 p-3 text-[13px] text-flaky">
              {disconnected.length} repositor{disconnected.length === 1 ? "y is" : "ies are"} no
              longer reachable — the GitHub App was uninstalled or suspended. Their past runs stay
              readable; reconnect to start watching again.
            </div>
          ) : null}
          <p className="text-[13px] text-bone-dim">
            QWatch reads the repositories you granted through its GitHub App and nothing else.
            Change which repositories are shared, or reconnect after uninstalling, from GitHub.
          </p>
          <a
            href={githubLoginUrl("/app/settings")}
            className="mt-3 inline-flex items-center gap-1.5 text-[13px] text-signal underline-offset-4 hover:underline"
          >
            Manage the GitHub App installation
            <ExternalLink className="size-3.5" />
          </a>
        </section>

        <section>
          <SectionHead>Session</SectionHead>
          <Button
            variant="outline"
            disabled={logout.isPending}
            onClick={async () => {
              try {
                await logout.mutateAsync();
              } catch {
                // the cookie is the session; a failed call still shouldn't strand the user here
              }
              toast.success("Signed out");
              router.push("/login");
            }}
          >
            {logout.isPending ? <Loader2 className="animate-spin" /> : <LogOut />}
            Sign out
          </Button>
        </section>
      </div>
    </PageFrame>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-10 items-center gap-4 px-2">
      <dt className="flex-1 text-[13px] text-bone-dim">{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}
