import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { githubLoginUrl } from "@/lib/api";
import { safeNext } from "@/lib/safe-next";

export const metadata = { title: "Sign in — QWatch" };

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string; error?: string }>;
}) {
  const { next, error } = await searchParams;
  const dest = safeNext(next);

  return (
    <div className="grid min-h-dvh place-items-center px-6">
      <div className="w-full max-w-sm">
        <div className="flex items-center gap-2">
          <span className="h-2.5 w-2.5 rounded-[1px] border border-signal" />
          <span className="font-display text-sm font-semibold tracking-[0.18em] uppercase">
            QWatch
          </span>
        </div>

        <h1 className="mt-8 font-display text-[28px] leading-tight font-medium tracking-[-0.02em]">
          Sign in to your console
        </h1>
        <p className="mt-3 text-bone-dim">
          QWatch connects through a GitHub App, so it can read the repos you pick and nothing else.
        </p>

        {error ? (
          // §9.5 — errors speak plainly and offer the next step
          <div className="mt-6 rounded-[3px] border border-fail/40 bg-fail/5 p-3 text-sm text-fail">
            {error} — try connecting again.
          </div>
        ) : null}

        <a
          href={githubLoginUrl(dest)}
          className="mt-8 inline-flex h-10 w-full items-center justify-center gap-2 rounded-[3px] bg-bone px-4 font-display text-sm font-medium text-ink transition-colors hover:bg-bone/90"
        >
          Connect GitHub
          <ArrowRight className="size-4" />
        </a>

        <p className="mt-6 text-[13px] text-bone-dim">
          New here?{" "}
          <Link href="/" className="text-signal underline-offset-4 hover:underline">
            See what QWatch does
          </Link>
          .
        </p>
      </div>
    </div>
  );
}
