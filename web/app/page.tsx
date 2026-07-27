import Link from "next/link";

// Phase 5 builds the real landing (§5.1). This is the honest placeholder: one thesis line and
// the one primary CTA, so the route isn't a scaffold page while the console gets built.
export default function Home() {
  return (
    <div className="grid min-h-dvh place-items-center px-6">
      <div className="max-w-xl">
        <div className="flex items-center gap-2">
          <span className="h-2.5 w-2.5 rounded-[1px] border border-signal" />
          <span className="font-display text-sm font-semibold tracking-[0.18em] uppercase">
            QWatch
          </span>
        </div>
        <h1 className="mt-8 font-display text-[40px] leading-[1.05] font-medium tracking-[-0.02em]">
          QA that watches every commit.
        </h1>
        <p className="mt-4 text-bone-dim">
          QWatch reads your repo, writes a test plan, drives a real browser, and returns verdicts
          with evidence — screenshots, console and network, repro steps — on the branches you choose.
        </p>
        <Link
          href="/login"
          className="mt-8 inline-flex h-10 items-center rounded-[3px] bg-bone px-4 font-display text-sm font-medium text-ink transition-colors hover:bg-bone/90"
        >
          Connect GitHub
        </Link>
      </div>
    </div>
  );
}
