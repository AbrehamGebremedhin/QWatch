import { Ban, Check, Clock, KeyRound, Minus, TriangleAlert, X } from "lucide-react";
import { cn } from "@/lib/utils";

// §2.1 / §9 — status is never carried by color alone: every chip is icon + label. `skip` is the
// only hollow, dashed one (cost-cap skips are routine, so "not run" must not read as disabled text).

type Kind = {
  label: string;
  tone: string;
  Icon: React.ComponentType<{ className?: string }>;
  hollow?: boolean;
  live?: boolean;
};

const KINDS: Record<string, Kind> = {
  pass: { label: "pass", tone: "text-pass", Icon: Check },
  fail: { label: "fail", tone: "text-fail", Icon: X },
  flaky: { label: "flaky", tone: "text-flaky", Icon: TriangleAlert },
  skip: { label: "skipped", tone: "text-skip", Icon: Minus, hollow: true },
  queued: { label: "queued", tone: "text-bone-dim", Icon: Clock, hollow: true },
  running: { label: "running", tone: "text-signal", Icon: RunningGlyph, live: true },
  // run-level statuses share the vocabulary so one component covers both (§6)
  done: { label: "done", tone: "text-pass", Icon: Check },
  failed: { label: "failed", tone: "text-fail", Icon: X },
  cancelling: { label: "cancelling", tone: "text-skip", Icon: Ban, hollow: true, live: true },
  cancelled: { label: "cancelled", tone: "text-skip", Icon: Ban, hollow: true },
  // an environment condition, not a failure — the saved session expired mid-run (§IMPL-2 2B.2)
  auth_expired: { label: "auth expired", tone: "text-flaky", Icon: KeyRound },
};

function RunningGlyph({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "inline-block size-2 rounded-[1px] bg-current animate-[qw-pulse_1.6s_ease-in-out_infinite]",
        className,
      )}
    />
  );
}

export function VerdictChip({
  status,
  label,
  className,
  size = "sm",
}: {
  status: string;
  /** override the label text; the icon and tone still come from `status` */
  label?: string;
  className?: string;
  size?: "sm" | "md";
}) {
  const kind = KINDS[status] ?? {
    label: status,
    tone: "text-bone-dim",
    Icon: Minus,
    hollow: true,
  };
  const { Icon } = kind;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-[3px] border font-mono leading-none",
        size === "sm" ? "h-5 px-1.5 text-[11px]" : "h-6 px-2 text-xs",
        kind.tone,
        kind.hollow
          ? "border-dashed border-current/50 bg-transparent"
          : "border-current/25 bg-current/10",
        className,
      )}
    >
      <Icon className="size-3" />
      {label ?? kind.label}
    </span>
  );
}

/** §2.4 — the sidebar dot next to a repo with a running job. Meaning is in the title, not the hue. */
export function RepoStatusDot({ live, title }: { live: boolean; title: string }) {
  return (
    <span
      title={title}
      aria-label={title}
      className={cn(
        "inline-block size-1.5 rounded-full",
        live
          ? "bg-signal animate-[qw-pulse_2s_ease-in-out_infinite]"
          : "bg-hairline",
      )}
    />
  );
}
