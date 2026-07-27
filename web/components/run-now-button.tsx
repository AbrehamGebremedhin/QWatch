"use client";

import Link from "next/link";
import { useState } from "react";
import { Loader2, Play } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";
import { useRunNow } from "@/lib/queries";

/**
 * §9.5 — the monthly-run limit is a first-week state, not an edge case: a 429 reports inline on
 * the button with an upgrade path, never a toast that vanishes or a dead disabled control.
 */
export function RunNowButton({
  repoId,
  size,
  onStarted,
}: {
  repoId: string;
  size?: "sm" | "default";
  onStarted?: (runId: string) => void;
}) {
  const run = useRunNow();
  const [limited, setLimited] = useState(false);

  if (limited) {
    return (
      <span className="inline-flex items-center gap-2 text-[13px] text-flaky">
        Plan limit reached
        <Link href="/app/billing" className="text-signal underline-offset-4 hover:underline">
          Upgrade
        </Link>
      </span>
    );
  }

  return (
    <Button
      size={size}
      variant="outline"
      disabled={run.isPending}
      onClick={async () => {
        try {
          const { id } = await run.mutateAsync(repoId);
          toast.success("Run queued");
          onStarted?.(id);
        } catch (err) {
          if (err instanceof ApiError && err.status === 429) setLimited(true);
          else toast.error(err instanceof Error ? err.message : "could not start the run");
        }
      }}
    >
      {run.isPending ? <Loader2 className="animate-spin" /> : <Play />}
      Run now
    </Button>
  );
}
