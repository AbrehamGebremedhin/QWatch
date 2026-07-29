"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { CreditCard, Gauge, Plus, Send, Settings, TerminalSquare } from "lucide-react";
import {
  Command,
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
  CommandSeparator,
} from "@/components/ui/command";
import { VerdictChip } from "@/components/verdict-chip";
import { useRepos, useRuns } from "@/lib/queries";
import { shortId, shortSha, timeAgo } from "@/lib/format";

// §11.6 — deferred to last on purpose: it needs a data source the early phases don't have. It
// searches what the console has already loaded, so opening it costs no request.

const PAGES = [
  { href: "/app", label: "Dashboard", Icon: Gauge },
  { href: "/app/connect", label: "Connect a repository", Icon: Plus },
  { href: "/app/channels", label: "Channels", Icon: Send },
  { href: "/app/runners", label: "Runners", Icon: TerminalSquare },
  { href: "/app/billing", label: "Billing", Icon: CreditCard },
  { href: "/app/settings", label: "Settings", Icon: Settings },
];

export function CommandPalette() {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const repos = useRepos();
  const runs = useRuns();

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen((v) => !v);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const go = (href: string) => {
    setOpen(false);
    router.push(href);
  };

  return (
    <CommandDialog
      open={open}
      onOpenChange={setOpen}
      title="Jump to"
      description="Search repositories, runs and pages"
      // the generated dialog ships rounded-xl!, which outranks the radius token (§2.3: 3px)
      className="rounded-[3px]! sm:max-w-2xl"
    >
      {/* CommandDialog is only the dialog shell — it does not open a cmdk context, so its
          children have to be wrapped or CommandInput has no store to subscribe to */}
      <Command className="rounded-[3px]!">
        <CommandInput placeholder="Jump to a repository, a run, or a page…" />
        <CommandList>
          <CommandEmpty>Nothing matches that.</CommandEmpty>

          {repos.data?.length ? (
            <CommandGroup heading="Repositories">
              {repos.data.map((r) => (
                <CommandItem
                  key={r.id}
                  value={`repo ${r.full_name}`}
                  onSelect={() => go(`/app/repos/${r.id}`)}
                >
                  <span className="min-w-0 flex-1 truncate font-mono text-[13px]">
                    {r.full_name}
                  </span>
                  <span className="shrink-0 font-mono text-[11px] whitespace-nowrap text-bone-dim">
                    {r.execution}
                  </span>
                </CommandItem>
              ))}
            </CommandGroup>
          ) : null}

          {runs.data?.length ? (
            <>
              <CommandSeparator />
              <CommandGroup heading="Recent runs">
                {runs.data.slice(0, 12).map((r) => (
                  <CommandItem
                    key={r.id}
                    value={`run ${shortId(r.id)} ${r.repo} ${r.commit_sha ?? ""}`}
                    onSelect={() => go(`/app/runs/${r.id}`)}
                  >
                    <span className="shrink-0 font-mono text-[13px]">{shortId(r.id)}</span>
                    <span className="min-w-0 flex-1 truncate font-mono text-[12px] text-bone-dim">
                      {r.repo}
                    </span>
                    <span className="shrink-0 font-mono text-[11px] text-bone-dim">
                      {shortSha(r.commit_sha)}
                    </span>
                    <VerdictChip status={r.status} className="shrink-0" />
                    <span className="shrink-0 font-mono text-[11px] whitespace-nowrap text-bone-dim">
                      {timeAgo(r.created)}
                    </span>
                  </CommandItem>
                ))}
              </CommandGroup>
            </>
          ) : null}

          <CommandSeparator />
          <CommandGroup heading="Pages">
            {PAGES.map(({ href, label, Icon }) => (
              <CommandItem key={href} value={`page ${label}`} onSelect={() => go(href)}>
                <Icon className="size-4" />
                {label}
              </CommandItem>
            ))}
          </CommandGroup>
        </CommandList>
      </Command>
    </CommandDialog>
  );
}
