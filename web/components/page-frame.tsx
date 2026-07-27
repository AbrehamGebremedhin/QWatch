import { cn } from "@/lib/utils";

/** Shared page chrome: an eyebrow + title bar over a hairline, then the content well. */
export function PageFrame({
  eyebrow,
  title,
  action,
  children,
  className,
}: {
  eyebrow?: string;
  title: React.ReactNode;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("mx-auto w-full max-w-[1440px] px-4 py-6 lg:px-8", className)}>
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-hairline pb-4">
        <div>
          {eyebrow ? <div className="eyebrow">{eyebrow}</div> : null}
          <h1 className="mt-1 font-display text-[20px] font-medium tracking-[-0.02em]">{title}</h1>
        </div>
        {action}
      </div>
      <div className="pt-6">{children}</div>
    </div>
  );
}

/** §9.5 / §5.2 — empty states name the next step; never an apology, never a dead end. */
export function EmptyState({
  title,
  body,
  action,
}: {
  title: string;
  body: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="rounded-[3px] border border-dashed border-hairline px-6 py-12 text-center">
      <div className="font-display text-sm font-medium">{title}</div>
      <p className="mx-auto mt-2 max-w-[52ch] text-[13px] text-bone-dim">{body}</p>
      {action ? <div className="mt-5 flex justify-center">{action}</div> : null}
    </div>
  );
}

export function SectionHead({
  children,
  action,
}: {
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="mb-2 flex items-center justify-between">
      <h2 className="eyebrow">{children}</h2>
      {action}
    </div>
  );
}

/** §9.5 — an error surface that offers a way forward instead of a stack trace. */
export function ErrorState({ message, retry }: { message: string; retry?: () => void }) {
  return (
    <div className="rounded-[3px] border border-fail/40 bg-fail/5 px-4 py-3 text-[13px] text-fail">
      {message}
      {retry ? (
        <button
          type="button"
          onClick={retry}
          className="ml-2 underline underline-offset-4 hover:no-underline"
        >
          Retry
        </button>
      ) : null}
    </div>
  );
}
