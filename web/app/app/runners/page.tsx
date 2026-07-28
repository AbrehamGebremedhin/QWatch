"use client";

import Link from "next/link";
import { useState } from "react";
import { Check, Copy, KeyRound, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, PageFrame, SectionHead } from "@/components/page-frame";
import { API_URL } from "@/lib/api";
import { useMintAgentToken, useRepos } from "@/lib/queries";

// §5.7 — for local projects. End-user framing: this exists so QWatch can reach localhost, not
// because "you need an agent".
export default function RunnersPage() {
  const repos = useRepos();
  const mint = useMintAgentToken();
  const [token, setToken] = useState<string | null>(null);

  const local = repos.data?.filter((r) => r.execution === "local") ?? [];
  const command = `qwatch agent --server ${API_URL} --token ${token ?? "qw_…"} --path /path/to/repo`;

  return (
    <PageFrame
      eyebrow="Local execution"
      title="Runners"
      action={
        <p className="max-w-[46ch] text-[13px] text-bone-dim">
          A runner executes tests on your machine, so QWatch can drive an app that only exists on
          localhost.
        </p>
      }
    >
      <section className="mb-10 max-w-2xl">
        <SectionHead>1 · Mint a token</SectionHead>
        <div className="rounded-[3px] border border-hairline bg-ink-raised p-4">
          {token ? (
            <>
              <p className="text-[13px]">
                Copy it now — it is shown once and stored only as a hash.
              </p>
              <CopyField value={token} className="mt-3" label="Runner token" />
            </>
          ) : (
            <>
              <p className="text-[13px] text-bone-dim">
                Minting replaces any existing token for this account, so a runner using the old one
                stops working.
              </p>
              <Button
                className="mt-3"
                disabled={mint.isPending}
                onClick={async () => {
                  try {
                    setToken((await mint.mutateAsync()).token);
                  } catch (err) {
                    toast.error(err instanceof Error ? err.message : "could not mint a token");
                  }
                }}
              >
                {mint.isPending ? <Loader2 className="animate-spin" /> : <KeyRound />}
                Mint a runner token
              </Button>
            </>
          )}
        </div>
      </section>

      <section className="mb-10 max-w-2xl">
        <SectionHead>2 · Start it in your repo</SectionHead>
        <CopyField value={command} label="Runner command" />
        <p className="mt-2 text-[13px] text-bone-dim">
          Leave it running while you work. It picks up queued runs for this account&apos;s local
          repositories and reports results as they happen.
        </p>
      </section>

      <section>
        <SectionHead>Repositories set to run locally</SectionHead>
        {repos.isLoading ? (
          <Skeleton className="h-11 w-full" />
        ) : !local.length ? (
          <EmptyState
            title="No local repositories yet."
            body="A repository set to Hosted is driven by us against a URL we can reach. Switch one to Local when its app only runs on your machine."
          />
        ) : (
          <div className="divide-y divide-hairline border-y border-hairline">
            {local.map((r) => (
              <div key={r.id} className="flex min-h-10 items-center gap-4 px-2">
                <Link
                  href={`/app/repos/${r.id}`}
                  className="min-w-0 flex-1 truncate font-mono text-[13px] hover:text-signal"
                >
                  {r.full_name}
                </Link>
                <span className="font-mono text-[12px] text-bone-dim">{r.target_url}</span>
              </div>
            ))}
          </div>
        )}
      </section>
    </PageFrame>
  );
}

function CopyField({
  value,
  label,
  className,
}: {
  value: string;
  label: string;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);
  return (
    <div className={className}>
      <div className="flex items-stretch gap-2">
        <code className="min-w-0 flex-1 overflow-x-auto rounded-[3px] border border-hairline bg-ink-sunken px-3 py-2 font-mono text-[12px] whitespace-pre">
          {value}
        </code>
        <Button
          variant="outline"
          aria-label={`Copy ${label}`}
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(value);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            } catch {
              // clipboard is blocked outside a secure context — the text is selectable anyway
              toast.error("Couldn't copy — select the text and copy it by hand.");
            }
          }}
        >
          {copied ? <Check /> : <Copy />}
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
    </div>
  );
}
