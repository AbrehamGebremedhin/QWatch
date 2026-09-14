"use client";

import { useState } from "react";
import { Check, Copy, KeyRound, Loader2, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, PageFrame, SectionHead } from "@/components/page-frame";
import { RadioCards } from "@/components/radio-cards";
import { API_URL } from "@/lib/api";
import { useMintToken, useRevokeToken, useTokens } from "@/lib/queries";
import type { TokenScope } from "@/lib/types";

// §IMPL-4 divergence 1 — replaces the Runners page, which minted by *rotating* the account key:
// onboarding a laptop silently broke whatever bearer token CI was already using. These are
// additive and named, so the page is a list you manage rather than a button you dread pressing.
const SCOPES: { value: TokenScope; label: string; hint: string }[] = [
  {
    value: "ingest",
    label: "Ingest",
    hint: "Posts run results and nothing else. This is the one that goes in a repository secret for the GitHub Action.",
  },
  {
    value: "admin",
    label: "Admin",
    hint: "Everything this account can do, including billing and deleting repositories. Only for a local runner on a machine you control.",
  },
];

export default function TokensPage() {
  const tokens = useTokens();
  const mint = useMintToken();
  const revoke = useRevokeToken();
  const [name, setName] = useState("");
  const [scope, setScope] = useState<TokenScope>("ingest");
  const [minted, setMinted] = useState<{ name: string; scope: TokenScope; token: string } | null>(
    null,
  );

  const live = tokens.data?.filter((t) => !t.revoked) ?? [];

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    try {
      const res = await mint.mutateAsync({ name: name.trim() || "untitled", scope });
      setMinted({ name: name.trim() || "untitled", scope, token: res.token });
      setName("");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "could not mint a token");
    }
  }

  return (
    <PageFrame
      eyebrow="Credentials"
      title="Tokens"
      action={
        <p className="max-w-[46ch] text-[13px] text-bone-dim">
          Named tokens for anything that talks to QWatch without a browser session. Minting one
          never affects another — revoke a token to retire it.
        </p>
      }
    >
      <section className="mb-10 max-w-2xl">
        <SectionHead>Mint a token</SectionHead>
        {minted ? (
          <div className="rounded-[3px] border border-hairline bg-ink-raised p-4">
            <p className="text-[13px]">
              <span className="font-mono">{minted.name}</span> · {minted.scope}. Copy it now — it
              is shown once and stored only as a hash.
            </p>
            <CopyField value={minted.token} className="mt-3" label="Token" />
            {minted.scope === "ingest" ? (
              <p className="mt-3 text-[13px] text-bone-dim">
                Add it to the repository as a secret named <code className="font-mono">QWATCH_LENS_TOKEN</code>,
                and set the Action&apos;s <code className="font-mono">lens-url</code> to{" "}
                <code className="font-mono">{API_URL}</code>.
              </p>
            ) : (
              <CopyField
                className="mt-3"
                label="Runner command"
                value={`qwatch agent --server ${API_URL} --token ${minted.token} --path /path/to/repo`}
              />
            )}
            <Button variant="outline" className="mt-4" onClick={() => setMinted(null)}>
              Done
            </Button>
          </div>
        ) : (
          <form onSubmit={submit} className="space-y-6">
            <div>
              <Label htmlFor="token-name" className="eyebrow mb-2 block">
                Name
              </Label>
              <Input
                id="token-name"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="ci — owner/repo"
                className="font-mono"
              />
              <p className="mt-2 text-[13px] text-bone-dim">
                Where you are about to put it, so a stale one is recognisable later.
              </p>
            </div>
            <RadioCards
              name="scope"
              legend="What it may do"
              value={scope}
              onChange={setScope}
              options={SCOPES}
            />
            <Button type="submit" disabled={mint.isPending}>
              {mint.isPending ? <Loader2 className="animate-spin" /> : <KeyRound />}
              Mint token
            </Button>
          </form>
        )}
      </section>

      <section>
        <SectionHead>Active tokens</SectionHead>
        {tokens.isLoading ? (
          <Skeleton className="h-11 w-full" />
        ) : !live.length ? (
          <EmptyState
            title="No tokens yet."
            body="Mint an ingest token to let the GitHub Action report its runs here, or an admin token for a runner on your own machine."
          />
        ) : (
          <div className="divide-y divide-hairline border-y border-hairline">
            {live.map((t) => (
              <div key={t.id} className="flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1 px-2 py-2">
                <span className="min-w-0 flex-1 truncate font-mono text-[13px]">{t.name}</span>
                <span className="eyebrow text-bone-dim">{t.scope}</span>
                <span className="font-mono text-[12px] text-bone-dim">
                  {t.last_used ? `used ${new Date(t.last_used * 1000).toLocaleDateString()}` : "never used"}
                </span>
                <Button
                  variant="ghost"
                  aria-label={`Revoke ${t.name}`}
                  disabled={revoke.isPending}
                  onClick={async () => {
                    try {
                      await revoke.mutateAsync(t.id);
                      toast.success(`Revoked ${t.name}`);
                    } catch (err) {
                      toast.error(err instanceof Error ? err.message : "could not revoke it");
                    }
                  }}
                >
                  <Trash2 />
                  Revoke
                </Button>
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
