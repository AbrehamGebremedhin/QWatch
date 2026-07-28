import Link from "next/link";
import { ArrowRight, Ban, GitCommitHorizontal, ListChecks, MonitorPlay, ScrollText } from "lucide-react";
import { Pricing } from "@/components/marketing/pricing";
import { VerdictDemo } from "@/components/marketing/verdict-demo";
import { githubLoginUrl } from "@/lib/api";

export const metadata = {
  title: "QWatch — QA that watches every commit",
  description:
    "An AI QA analyst that reads your repo, writes a test plan, drives a real browser, and returns verdicts with evidence — per commit, on the branches you choose.",
};

// §5.1, coded in Next (§12). Static apart from the two client islands: the looping hero stream
// and the pricing table, which reads the same GET /tiers the console does.

const STEPS = [
  {
    Icon: ScrollText,
    title: "Reads the repo",
    body: "It works out what your app actually does and where the risk is — routes, flows, rate limits, the things a new engineer would have to discover.",
  },
  {
    Icon: ListChecks,
    title: "Writes a test plan",
    body: "Areas and cases in plain language, stored per repository. You narrow it area by area; it doesn't get regenerated behind your back.",
  },
  {
    Icon: MonitorPlay,
    title: "Drives a real browser",
    body: "Not a DOM snapshot diff. It navigates, types, submits, and reads the page the way a person does — watching the console and the network while it goes.",
  },
  {
    Icon: GitCommitHorizontal,
    title: "Returns a verdict",
    body: "Pass, fail or flaky, per case, per commit, with the evidence attached and a suspected cause diffed against the last green run.",
  },
];

export default function Home() {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b border-hairline">
        <div className="mx-auto flex w-full max-w-[1100px] items-center gap-4 px-6 py-4">
          <span className="flex items-center gap-2">
            <span className="h-2.5 w-2.5 rounded-[1px] border border-signal" />
            <span className="font-display text-sm font-semibold tracking-[0.18em] uppercase">
              QWatch
            </span>
          </span>
          <nav className="ml-auto flex items-center gap-5 text-[13px]">
            <Link href="#how" className="text-bone-dim hover:text-bone">
              How it works
            </Link>
            <Link href="#pricing" className="text-bone-dim hover:text-bone">
              Pricing
            </Link>
            <Link href="/login" className="text-bone-dim hover:text-bone">
              Sign in
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-[1100px] px-6">
        {/* hero */}
        <section className="grid items-center gap-10 py-16 md:grid-cols-2 md:py-24">
          <div>
            <p className="eyebrow">Continuous QA</p>
            <h1 className="mt-3 font-display text-[40px] leading-[1.05] font-medium tracking-[-0.02em]">
              QA that watches every commit.
            </h1>
            <p className="mt-5 max-w-[52ch] text-bone-dim">
              QWatch reads your repository, writes a test plan, then drives a real browser against
              your app on the branches you choose — and hands back verdicts with the evidence
              behind them.
            </p>
            {/* §5.1 — one primary action per view */}
            <a
              href={githubLoginUrl()}
              className="mt-8 inline-flex h-10 items-center gap-2 rounded-[3px] bg-bone px-4 font-display text-sm font-medium text-ink transition-colors hover:bg-bone/90"
            >
              Connect GitHub
              <ArrowRight className="size-4" />
            </a>
            <p className="mt-3 font-mono text-[12px] text-bone-dim">
              Read-only on the repositories you pick. Five runs a month, free.
            </p>
          </div>
          <div className="flex justify-center md:justify-end">
            <VerdictDemo />
          </div>
        </section>

        {/* how it works */}
        <section id="how" className="scroll-mt-8 border-t border-hairline py-16">
          <p className="eyebrow">How it works</p>
          <h2 className="mt-2 max-w-[24ch] font-display text-[28px] leading-tight font-medium tracking-[-0.02em]">
            Four steps, on every commit you arm.
          </h2>
          <div className="mt-10 grid gap-px border border-hairline bg-hairline sm:grid-cols-2">
            {STEPS.map(({ Icon, title, body }, i) => (
              <div key={title} className="bg-ink p-5">
                <div className="flex items-center gap-2.5">
                  <Icon className="size-4 text-bone-dim" strokeWidth={1.5} />
                  <span className="font-mono text-[11px] text-bone-dim">
                    {String(i + 1).padStart(2, "0")}
                  </span>
                  <h3 className="font-display text-[15px] font-medium">{title}</h3>
                </div>
                <p className="mt-2 text-[13px] leading-relaxed text-bone-dim">{body}</p>
              </div>
            ))}
          </div>
        </section>

        {/* the evidence */}
        <section className="border-t border-hairline py-16">
          <p className="eyebrow">What a failure looks like</p>
          <h2 className="mt-2 max-w-[28ch] font-display text-[28px] leading-tight font-medium tracking-[-0.02em]">
            A verdict you can act on, not a red X.
          </h2>
          <div className="mt-10 grid gap-8 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <div className="rounded-[3px] border border-hairline bg-ink-raised">
              <div className="border-b border-hairline px-4 py-2">
                <span className="eyebrow">Evidence / scope</span>
              </div>
              <div className="space-y-4 p-4">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="inline-flex h-5 items-center gap-1.5 rounded-[3px] border border-fail/25 bg-fail/10 px-1.5 font-mono text-[11px] text-fail">
                      ✕ fail
                    </span>
                    <span className="font-mono text-[11px] text-bone-dim">severity: major</span>
                  </div>
                  <h3 className="mt-2 font-display text-[14px] font-medium">
                    A valid coupon reduces the order total
                  </h3>
                  <p className="mt-0.5 font-mono text-[11px] text-bone-dim">checkout</p>
                </div>
                <p className="text-[13px] leading-relaxed">
                  The coupon field reported &ldquo;applied&rdquo; but the order total did not
                  change.
                </p>
                <div>
                  <div className="eyebrow mb-1.5">Detected while running</div>
                  <div className="flex gap-4 font-mono text-[12px] text-fail">
                    <span>console ×1</span>
                    <span>network ×1</span>
                  </div>
                  <p className="mt-2 font-mono text-[11px] text-bone-dim">
                    HTTP 500: POST /api/cart/coupon
                  </p>
                </div>
                <div>
                  <div className="eyebrow mb-1.5">Repro</div>
                  <ol className="list-inside list-decimal space-y-1 text-[13px]">
                    <li>Sign in as a new user</li>
                    <li>Add any item to the cart</li>
                    <li>Enter a valid coupon and submit</li>
                    <li>Read the order total</li>
                  </ol>
                </div>
              </div>
            </div>
            <div className="space-y-6">
              <Point title="Repro steps that work on a fresh account">
                No session ids, no generated URLs from the run that found it — steps that describe
                how to create the state, so the bug reproduces on your machine.
              </Point>
              <Point title="Console and network, captured as it happened">
                The failing request behind a page that looked fine is usually the actual bug.
                QWatch weighs those in the verdict and cites them in the reason.
              </Point>
              <Point title="Flaky is a verdict, not a re-run">
                A test that flips between pass and fail across recent runs is reported as flaky
                rather than quietly retried until it goes green.
              </Point>
              <Point title="A suspected cause, diffed against last green">
                For a newly failing test, QWatch reads the code changed since it last passed and
                names the most likely reason.
              </Point>
            </div>
          </div>
        </section>

        {/* honest limits */}
        <section className="border-t border-hairline py-16">
          <div className="flex max-w-[70ch] gap-3">
            <Ban className="mt-0.5 size-4 shrink-0 text-bone-dim" strokeWidth={1.5} />
            <p className="text-[13px] leading-relaxed text-bone-dim">
              <span className="text-bone">What it is not.</span> QWatch does not replace unit tests
              or a human exploring a new feature for the first time. It is the pass over your
              critical paths that nobody has time to do on every commit — and it costs real money
              per run, which is why every plan has a cap and every run shows what it spent.
            </p>
          </div>
        </section>

        {/* pricing */}
        <section id="pricing" className="scroll-mt-8 border-t border-hairline py-16">
          <p className="eyebrow">Pricing</p>
          <h2 className="mt-2 font-display text-[28px] leading-tight font-medium tracking-[-0.02em]">
            Plans are limits, not feature flags.
          </h2>
          <p className="mt-3 max-w-[60ch] text-[13px] text-bone-dim">
            Every plan runs the same engine. What changes is how deep it plans, how much a run may
            spend, and where results get sent.
          </p>
          <div className="mt-10">
            <Pricing />
          </div>
        </section>

        <section className="border-t border-hairline py-16 text-center">
          <h2 className="font-display text-[28px] leading-tight font-medium tracking-[-0.02em]">
            Point it at a repository and watch.
          </h2>
          <a
            href={githubLoginUrl()}
            className="mt-6 inline-flex h-10 items-center gap-2 rounded-[3px] bg-bone px-4 font-display text-sm font-medium text-ink transition-colors hover:bg-bone/90"
          >
            Connect GitHub
            <ArrowRight className="size-4" />
          </a>
        </section>
      </main>

      <footer className="border-t border-hairline">
        <div className="mx-auto flex w-full max-w-[1100px] flex-wrap items-center gap-4 px-6 py-6 font-mono text-[12px] text-bone-dim">
          <span>QWatch</span>
          <Link href="/login" className="ml-auto hover:text-bone">
            Sign in
          </Link>
        </div>
      </footer>
    </div>
  );
}

function Point({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="border-l border-hairline pl-4">
      <h3 className="font-display text-[14px] font-medium">{title}</h3>
      <p className="mt-1.5 max-w-[56ch] text-[13px] leading-relaxed text-bone-dim">{children}</p>
    </div>
  );
}
