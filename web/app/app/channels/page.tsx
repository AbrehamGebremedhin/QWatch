"use client";

import Link from "next/link";
import { useState } from "react";
import { Loader2, Lock, Plus, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState, ErrorState, PageFrame, SectionHead } from "@/components/page-frame";
import { useAccount, useAddChannel, useChannels, useDeleteChannel } from "@/lib/queries";
import { CHANNEL_KINDS, type ChannelKind } from "@/lib/types";
import { cn } from "@/lib/utils";

// §5.8 — "where results are sent", not "notification webhooks". Each kind asks for exactly the
// one secret it needs, and the secret is write-only: the API never returns it, so neither do we.
const KINDS: Record<
  ChannelKind,
  { label: string; blurb: string; secretLabel: string; fields: { key: string; label: string; placeholder: string }[] }
> = {
  telegram: {
    label: "Telegram",
    blurb: "A bot posts each run's result into a chat you choose.",
    secretLabel: "Bot token",
    fields: [{ key: "chat_id", label: "Chat ID", placeholder: "-1001234567890" }],
  },
  slack: {
    label: "Slack",
    blurb: "An incoming webhook posts into a channel.",
    secretLabel: "Webhook URL",
    fields: [],
  },
  discord: {
    label: "Discord",
    blurb: "A channel webhook posts each result.",
    secretLabel: "Webhook URL",
    fields: [],
  },
  email: {
    label: "Email",
    blurb: "Results are sent over your own SMTP server.",
    secretLabel: "SMTP password",
    fields: [
      { key: "host", label: "SMTP host", placeholder: "smtp.example.com" },
      { key: "port", label: "Port", placeholder: "587" },
      { key: "from", label: "From", placeholder: "qa@example.com" },
      { key: "to", label: "To", placeholder: "team@example.com" },
    ],
  },
};

export default function ChannelsPage() {
  const account = useAccount();
  const channels = useChannels();
  const [adding, setAdding] = useState<ChannelKind | null>(null);

  const allowed = new Set(account.data?.limits.channels ?? []);

  return (
    <PageFrame
      eyebrow="Notifications"
      title="Channels"
      action={
        <p className="max-w-[42ch] text-[13px] text-bone-dim">
          Where results are sent when a run finishes.
        </p>
      }
    >
      {channels.isError ? (
        <ErrorState message={channels.error.message} retry={() => channels.refetch()} />
      ) : null}

      <section className="mb-10">
        <SectionHead>Connected</SectionHead>
        {channels.isLoading ? (
          <div className="space-y-2">
            <Skeleton className="h-11 w-full" />
            <Skeleton className="h-11 w-full" />
          </div>
        ) : !channels.data?.length ? (
          <EmptyState
            title="Nothing connected yet."
            body="Runs still write a markdown and an HTML report. Connect a channel to have results pushed to you instead of pulled."
          />
        ) : (
          <div className="divide-y divide-hairline border-y border-hairline">
            {channels.data.map((c) => (
              <ConnectedRow key={c.id} id={c.id} kind={c.kind} config={c.config} />
            ))}
          </div>
        )}
      </section>

      <section>
        <SectionHead>Available</SectionHead>
        <div className="grid gap-2 sm:grid-cols-2">
          {CHANNEL_KINDS.map((kind) => {
            const locked = !account.isLoading && !allowed.has(kind);
            return (
              <div
                key={kind}
                className={cn(
                  "rounded-[3px] border border-hairline bg-ink-raised p-3",
                  locked && "opacity-70",
                )}
              >
                <div className="flex items-center gap-2">
                  {locked ? <Lock className="size-3.5 text-bone-dim" /> : null}
                  <span className="font-display text-[13px] font-medium">
                    {KINDS[kind].label}
                  </span>
                  <span className="ml-auto">
                    {locked ? (
                      // §5.8 — a tier gate is an upgrade link, never a dead end
                      <Link
                        href="/app/billing"
                        className="text-[12px] text-signal underline-offset-4 hover:underline"
                      >
                        Upgrade to enable
                      </Link>
                    ) : (
                      <Button
                        size="xs"
                        variant="outline"
                        onClick={() => setAdding(adding === kind ? null : kind)}
                      >
                        <Plus />
                        Connect
                      </Button>
                    )}
                  </span>
                </div>
                <p className="mt-1 text-[12px] text-bone-dim">{KINDS[kind].blurb}</p>
                {adding === kind ? (
                  <AddForm kind={kind} onDone={() => setAdding(null)} />
                ) : null}
              </div>
            );
          })}
        </div>
      </section>
    </PageFrame>
  );
}

function ConnectedRow({
  id,
  kind,
  config,
}: {
  id: string;
  kind: ChannelKind;
  config: Record<string, string>;
}) {
  const remove = useDeleteChannel();
  const detail = Object.entries(config)
    .map(([k, v]) => `${k}=${v}`)
    .join("  ");
  return (
    <div className="flex min-h-11 items-center gap-3 px-2">
      <span className="font-display text-[13px]">{KINDS[kind].label}</span>
      <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-bone-dim">
        {detail || "—"}
      </span>
      <span className="font-mono text-[11px] text-bone-dim">secret stored</span>
      <Button
        size="icon-sm"
        variant="ghost"
        aria-label={`Disconnect ${KINDS[kind].label}`}
        disabled={remove.isPending}
        onClick={async () => {
          try {
            await remove.mutateAsync(id);
            toast.success(`${KINDS[kind].label} disconnected`);
          } catch (err) {
            toast.error(err instanceof Error ? err.message : "could not disconnect");
          }
        }}
      >
        {remove.isPending ? <Loader2 className="animate-spin" /> : <Trash2 />}
      </Button>
    </div>
  );
}

function AddForm({ kind, onDone }: { kind: ChannelKind; onDone: () => void }) {
  const add = useAddChannel();
  const spec = KINDS[kind];
  const [secret, setSecret] = useState("");
  const [config, setConfig] = useState<Record<string, string>>({});

  return (
    <form
      className="mt-3 space-y-3 border-t border-hairline pt-3"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          await add.mutateAsync({ kind, config, secret });
          toast.success(`${spec.label} connected`);
          onDone();
        } catch (err) {
          toast.error(err instanceof Error ? err.message : "could not connect the channel");
        }
      }}
    >
      {spec.fields.map((f) => (
        <div key={f.key}>
          <Label htmlFor={`${kind}-${f.key}`} className="mb-1 block text-[12px] text-bone-dim">
            {f.label}
          </Label>
          <Input
            id={`${kind}-${f.key}`}
            required
            placeholder={f.placeholder}
            value={config[f.key] ?? ""}
            onChange={(e) => setConfig({ ...config, [f.key]: e.target.value })}
            className="h-8 font-mono text-[12px]"
          />
        </div>
      ))}
      <div>
        <Label htmlFor={`${kind}-secret`} className="mb-1 block text-[12px] text-bone-dim">
          {spec.secretLabel}
        </Label>
        <Input
          id={`${kind}-secret`}
          type="password"
          required
          autoComplete="off"
          value={secret}
          onChange={(e) => setSecret(e.target.value)}
          className="h-8 font-mono text-[12px]"
        />
        <p className="mt-1 text-[11px] text-bone-dim">
          Encrypted at rest and never shown again — replace the channel to change it.
        </p>
      </div>
      <div className="flex gap-2">
        <Button type="submit" size="sm" disabled={add.isPending}>
          {add.isPending ? <Loader2 className="animate-spin" /> : null}
          Connect
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
