# QWatch Frontend Plan

A design + build plan for the QWatch dashboard, now **in build** under [`web/`](../web).
Stack: **Next.js (App Router) + TypeScript + Tailwind + shadcn/ui + Framer Motion**, talking to
the Phase 6 FastAPI backend ([docs/platform.md](platform.md)).

> **Build log.** All six of §11's phases are built and committed one at a time; §12's open
> decisions are resolved in §13 at the bottom, alongside what building each phase actually taught.

> Tooling note — "Framer": read as the React animation library, which is now the independent
> **`motion`** package (motion.dev). `framer-motion` still installs as a legacy alias; new work
> imports from `motion/react`. Framer‑the‑builder is optional for the public marketing site only;
> the authenticated product is coded (it needs auth'd, live, stateful views a page builder can't own).

---

## 1. The brief, grounded

**Subject.** QWatch is an *AI QA analyst that watches your app*: it reads a repo, writes a test
plan, drives a real browser, and returns **verdicts** (pass / fail / flaky) with **evidence**
(screenshots, console + network, repro steps) — per commit, on the branches you choose.

**Audience.** Developers and small eng teams — the Render/Vercel crowd. They live in dark tools,
read logs, and distrust anything that looks like marketing fluff bolted onto a dev product.

**The page's one job.** Make the state of your QA legible at a glance — *what is being watched,
what's running now, what passed/failed and why* — and let you arm it per commit.

**Vernacular to design from** (this is where distinctive choices come from, not a moodboard):
the browser viewport the agent drives, the **verdict stream**, the accessibility tree it "sees,"
evidence readouts, the run timeline, the commit/branch, and the word in the name — **watch**:
monitoring, observation, an instrument left running.

---

## 2. Design direction (two passes)

### Pass 1 — first instinct, and why it's rejected

The obvious build: near‑black canvas, Inter, a bright green "run" accent, rounded cards in a grid.
That's almost exactly what a generic prompt produces — and the frontend-design calibration names
it directly: **AI‑design cliché #2 is "a near‑black background with a single bright acid‑green or
vermilion accent."** The ui-ux-pro-max auto-recommendation (slate `#0F172A` + `#22C55E` green +
Inter) *is* that cliché. Worse, in a QA product green already means **pass** — spending it as the
brand color collides with the one place color must stay unambiguous.

### Pass 2 — the chosen direction: **"Instrument left running"**

Design QWatch as a **precision monitoring instrument** — a control‑room readout, not a marketing
dashboard. Three decisions carry it, each a deliberate divergence from the default:

1. **Quarantine status color.** Green / amber / red appear **only** in verdict and evidence
   contexts (a chip, a diff, a count) — never as brand, nav, or button color. This is both a
   correctness rule (`color-not-only`, semantic clarity) *and* what frees the palette from cliché #2.
2. **A non-status "signal" accent.** The brand accent is a single **teal‑aqua** — the color of an
   oscilloscope trace / phosphor sweep — reserved for *"this is being watched / this is live."*
   It is not green, and not the indigo‑violet of every AI SaaS.
3. **Warm on cool.** Text is a **warm bone**, not the cold `#F8FAFC` every dev tool ships. On a
   **desaturated teal‑ink** canvas (not flat black, not slate), it reads as a lit instrument at
   night — designed, not defaulted.

**The one risk, justified:** the whole identity rides on **warm bone on cool teal‑ink + a single
reserved cyan signal + one live "signal" motif** (§2.4) — no drop shadows, no second accent, no
decoration. Boldness is spent there. Mono is grounded but *disciplined* to machine‑authored
strings (§2.2), not spent as chrome — a daily tool has to scan fast, and novelty‑as‑chrome wears
badly.

### 2.1 Color tokens

Dark is primary (status legibility + audience). A daylight variant ships as the theme pair,
designed together (`dark-mode-pairing`), never a naive inversion.

```
/* Dark — "night instrument" (primary) */
--ink:          #0C1418   /* canvas — desaturated teal‑charcoal, not black, not slate  */
--ink-raised:   #111C21   /* cards, sidebar, popovers — one step up                    */
--ink-sunken:   #080F12   /* wells: log tail, code, inputs                             */
--bone:         #ECE7DD   /* primary text — warm off‑white (the anti‑cliché move)      */
--bone-dim:     #8A9BA0   /* secondary text / muted — desaturated teal‑grey            */
--hairline:     #22333A   /* borders, dividers, grid rules — low contrast              */
--signal:       #29C6E6   /* brand accent — "watching / live"; cyan‑leaning, reserved   */
--signal-deep:  #1490AD   /* signal pressed / on light                                 */

/* Status — verdict + evidence ONLY, always paired with an icon or label */
--pass:  #4ADE80   --fail:  #FB7185   --flaky: #FBBF24   --skip: #7C7F98
```

`--skip` is a dim slate‑violet, pulled off the teal‑grey `--bone-dim` on purpose: cost‑cap skips are
routine on the free tier (§9.5), so "skipped" is a frequent verdict, not an edge case — it must not
read as disabled body text. It also carries a distinct **treatment**: skipped is the only verdict with
a *hollow, dashed* chip and a `–` glyph (never a fill), so it reads as "not run" without leaning on
color.

```
/* Light — "daylight bench" (theme pair) */
--ink:#F4F2EC  --ink-raised:#FFFFFF  --ink-sunken:#ECE9E0  --bone:#14201F
--bone-dim:#5A6B6A  --hairline:#DAD6CB  --signal:#0E8FA7  --signal-deep:#0B6E80
--pass:#15803D  --fail:#BE123C  --flaky:#B45309  --skip:#64748B
```

Contrast: bone/ink ≈ 15:1; bone‑dim/ink ≈ 7:1. `--signal` is for large text, icons, strokes,
focus — **not** small body text. **The signal is deliberately cyan, not teal‑green:** `--pass`
green and a teal accent converge under deuteranopia, and the whole premise is that green means
*pass* and the brand must not compete with it — so the accent sits well clear on the hue wheel
(and the armed‑signal dot never carries meaning by color alone). Verify every pair, and run
signal‑vs‑pass through a CVD simulator, before build (`color-accessible-pairs`, `color-not-only`).

### 2.2 Typography — the boundary is *who authored the string*

Not Inter/Geist. The rule is one sentence and enforceable in review: **mono renders
machine‑authored content; the product's own voice is set in the display and prose faces.** This
keeps the "instrument" reading exactly where it's grounded (the machine's output) without taxing
scan speed on the surfaces users hit most. Mono is ~15–20% wider per glyph than a proportional
sans, and nav/headers in wide uppercase mono eat the horizontal budget a dense table needs — so
nav labels and eyebrows are *not* mono.

| Role | Face | Renders | |
|------|------|---------|---|
| **Machine** (mono) | **JetBrains Mono** | ids, selectors, commit SHAs, timestamps, log lines, **all numeric figures** (`tabular-nums`), verdict chips | strings the *system* authored |
| **Product** (grotesk) | **Space Grotesk** | nav labels, section eyebrows, page titles, hero, big counts, button text | the product's voice |
| **Prose** (humanist sans) | **IBM Plex Sans** | report bodies, descriptions, empty states, marketing paragraphs | anything a human reads at length |

```ts
// tailwind fontFamily
mono:    ['"JetBrains Mono"', 'ui-monospace', 'monospace'],   // machine-authored only
display: ['"Space Grotesk"', 'system-ui', 'sans-serif'],      // product voice
sans:    ['"IBM Plex Sans"', 'system-ui', 'sans-serif'],      // prose
```

Scale (tabular figures on all data): 12 / 13 / 14 / 16 / 20 / 28 / 40. Body 16, line-height 1.5,
measure 65–75ch in reports. Eyebrows/labels: **display**, 12px, `tracking‑[0.12em]`, uppercase.
Display headings: `tracking‑[-0.02em]`, weight 500–600, sparingly. `font-display: swap` +
metric‑adjusted fallbacks to avoid CLS.

**Font budget** (a decision, not a default): three families is a lot before a row renders. Cap it at
**~5 weight files** — JetBrains Mono 400/500, Space Grotesk 500/600, IBM Plex Sans 400 (add 500 only
if measurably needed) — subset to `latin` with `unicode-range`, `next/font` self‑hosting (no
render‑blocking Google fetch), preload the two above‑the‑fold faces only. On an all‑day dashboard the
weight is forgivable, but it's chosen, not inherited.

> **Settle this empirically, not by taste.** Build §5.3's runs table first, with real repo names
> and 7‑char commit SHAs, at 1024px. If mono column *headers* (now display) and mono *data* fit
> without truncation or horizontal scroll, the boundary holds; if the data itself is tight, that's
> a column‑set problem, not a font problem. This is the highest‑density surface — it decides the
> type system.

### 2.3 Form & texture (how shadcn stops looking like shadcn)

Default shadcn "new‑york" (slate + Inter + `radius: 0.5rem` + soft drop shadows) is a recognizable
template. Overrides that make it QWatch:

- **Radius near‑sharp:** `--radius: 3px`. Instruments have tight corners, not pill softness.
- **No drop shadows.** Depth = 1px `--hairline` borders + a faint **inner signal glow** on live/
  focused elements (`box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--signal) 30%, transparent)`).
- **Density:** compact — dev-tool row heights (36–40px), 4/8px spacing rhythm, generous but not airy.
- **Rules over cards:** dashboards use hairline‑ruled rows and a strict 12‑col grid (Swiss/instrument),
  not a sea of rounded cards. Cards appear only for genuinely modular content (evidence, plan areas).
- **Tabular nums globally on data; mono per §2.2's authorship rule** (machine output only, not labels).
  SVG icons only (Lucide), 1.5px stroke, one family.

### 2.4 Signature element — **the signal**

The one thing QWatch is remembered by: a thin **signal trace** — a horizontal line that is a flat
hairline when idle and animates a slow oscilloscope **sweep** when something is *being watched or
running*. It appears in exactly the places that mean "live":

- under the **run detail** header while a run is in progress,
- the **log tail** header,
- the sidebar **dot** next to a repo with a running job,
- the **"QA on commit" toggle** when *armed* (a repo watching its branches).

It ties the product's name (*watch*) to a single, functional, reused motif — never decorative,
never in more than one place per view. Reduced‑motion → a static dashed rule (meaning preserved,
motion dropped). This is the boldness; everything around it stays disciplined.

### 2.5 Sanity check (a check, not the rationale)

The rationale is §2.2–§2.4; this is just the pre‑flight against the three known AI‑design defaults.
Not cream+serif+terracotta. Escapes near‑black+acid‑green (teal‑ink not black, warm bone not cold
white, a reserved cyan signal, status quarantined to verdicts). Borrows *rules and density* from the
broadsheet look **on purpose** — they're right for an instrument — while the 3px radius, cyan signal,
and mono‑readout data keep it a control panel, not a newspaper. That last one isn't a concession; the
density is the point.

---

## 3. Motion language (`motion` / Framer Motion)

Deliberate, meaning-bearing, interruptible, `prefers-reduced-motion`‑aware. Global tokens so every
animation shares one rhythm (`motion-consistency`): enter 220ms ease‑out, exit 140ms ease‑in
(`exit-faster-than-enter`), springs for interactive (toggles, chips).

| Moment | Motion | Rule |
|--------|--------|------|
| **Signal** (live) | slow horizontal sweep, ~2s loop, `--signal` | the signature; reduced‑motion → static dashed |
| **Verdict resolves** | row crossfade + chip `scale 0.95→1`, staggered 30–50ms as results stream | `stagger-sequence`, `scale-feedback` |
| **Run row → run detail** | shared‑element: run id + status chip morph from table row into the detail header | `shared-element-transition`, `continuity` |
| **Route change** | forward = subtle up/left slide + crossfade; back = reverse | `navigation-direction` |
| **Dashboard load** | list rows stagger in once (30–50ms) | not on every re-render |
| **Toggles / chips** | spring press feedback | `spring-physics`, interruptible |
| **Loading > 300ms** | skeletons in the row/panel shape (never a blank frame or spinner-only) | `loading-states`, `progressive-loading` |

Restraint: **1–2 animated elements per view.** The signal is the only ambient motion; everything
else is discrete cause→effect. No input is ever blocked by animation.

> **The run‑row → run‑detail shared‑element is not free.** Across an App Router navigation the source
> row unmounts, so `layoutId` has nothing to interpolate against. It needs either Next **View
> Transitions** (verify it's out of experimental in the pinned Next version before committing) or an
> **intercepting route** that renders the detail as an overlay so the tree persists — which changes how
> `/app/runs/[id]` is structured (it must work as *both* a modal and a deep‑linkable full page, §4). **A
> phase‑1 routing decision (§12), not a phase‑3 surprise.** Fallback if neither is clean: a plain
> directional crossfade — the panel still lands, just without the morph.

---

## 4. Information architecture & routing

```
/(marketing)                     public landing + pricing
/login/callback                  GitHub App callback → session → /app
/app                             Dashboard (repos + recent runs)
/app/connect                     Connect a repo (pick installed repo, hosted/local, branches)
/app/repos/[id]                  Repo: settings · plan+areas · its runs
/app/runs/[id]                   Run detail — the signature instrument panel
/app/channels                    Notifications (telegram/slack/discord/email)
/app/runners                     Local runner agents (setup + token)
/app/billing                     Subscription / plan
/app/settings                    Account · GitHub connection · sign out
```

Nav: a persistent left **console rail** (shadcn `sidebar`) on ≥1024px → collapses to a top bar +
drawer on mobile (`adaptive-navigation`). Active location highlighted in `--signal`
(`nav-state-active`). Every run/repo is deep‑linkable (`deep-linking`); back restores scroll + filters
(`state-preservation`). A **⌘K command palette** (jump‑to‑repo/run) is a later addition (§11.6), not
foundational — it needs a data source the early phases don't have yet.

---

## 5. Page specs (mapped to Phase 6 endpoints)

### 5.1 Marketing / landing `(public)`
**Thesis hero** (not a big‑number‑and‑gradient): a **live verdict stream** — a compact, looping
demo of tests resolving ✓ ✓ ✕ ✓ under the signal trace, headline *"QA that watches every commit."*
Sections: hero → how it works (read repo → plan → drive browser → verdict+evidence) → the evidence a
report contains (real bug report, repro, severity) → pricing (tiers) → CTA. Primary CTA everywhere:
**Connect GitHub** → `GET /auth/github`. One primary CTA per view (`primary-action`).
*(Optional: build this surface in Framer‑the‑tool; keep the app coded.)*

### 5.2 Auth / onboarding
**Connect GitHub** → `GET /auth/github` (App install) → `…/callback` sets the session cookie →
`/app`. First-run empty state: *"Connect a repository to start watching it."* → `/app/connect`.
Errors speak plainly and offer the next step (`error-recovery`, `empty-nav-state`).

### 5.3 Dashboard `/app`  → `GET /repos`, `GET /runs`
- **Repositories**: hairline‑ruled rows — repo name (mono, *as a GitHub identifier* — this is §2.2's
  boundary case and the widest column, so it's the string the §11.1 type test actually stresses),
  execution badge (hosted/local), watched
  branch, `qa_on_commit` state (**armed** shows the signal), last verdict summary, **Run now**
  (`POST /repos/{id}/runs`). A running repo shows the live signal dot.
- **Recent runs** table: run id · repo · commit · status chip · cost · duration, tabular mono, sortable
  (`sortable-table`). Row → run detail via shared‑element transition.
- Empty: guided CTA. Loading: row skeletons. Live rows poll (§7).

### 5.4 Connect repo `/app/connect`  → `GET /github/repos`, `POST /repos`
Pick from installed repos (`GET /github/repos`). Choose **execution**: *Hosted* (we run it — target
URL is SSRF‑checked server‑side; show inline error) or **Local** (localhost dev server → routes to a
runner; reveals the runner setup, §5.7). Set **branches** (all / list) and target URL. Submit →
`POST /repos`. Progressive disclosure — local vs hosted reveals only what each needs.

### 5.5 Repo detail `/app/repos/[id]`  → `PATCH /repos/{id}`, `GET /repos/{id}/plan`
Three tabs (`Tabs`):
- **Settings**: target URL, branches, **QA on commit** switch (armed = signal), execution — inline
  `PATCH` on change with a saved toast; validate on blur (`inline-validation`).
- **Plan & areas**: `GET /repos/{id}/plan` → areas rendered as toggleable **channels** (instrument
  metaphor) with case counts; each area is a `Switch` writing `enabled_areas` via `PATCH`. Expand an
  area to read its cases (mono ids + titles). Empty (no plan yet): *"Run once to generate the plan."*
- **Runs**: this repo's runs (filtered list).

### 5.6 Run detail `/app/runs/[id]` — **the signature panel**  → `GET /runs/{id}`, `/log`, `/report`
```
┌──────────────────────────────────────────────────────────────┐
│ RUN a1b2  acme/web @ c0ffee   ▰▰▰ running   $0.04   2m11s     │
│ ╌╌╌╌╌╌╌╌╌╌╌╌ signal trace (live only) ╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌  │
├───────────────────────────────┬──────────────────────────────┤
│ VERDICT STREAM                 │  EVIDENCE / SCOPE            │
│ ✓ login-works        1.2s      │  [ screenshot / report.html ]│
│ ✓ checkout-empty     2.0s      │  console ✕2   network ✕1     │
│ ✕ coupon-applies     3.4s ◀    │  repro: 1. go /checkout …    │
│ ▰ profile-edit   running…      │  severity: major             │
│ · settings-save    queued      │                              │
├───────────────────────────────┴──────────────────────────────┤
│ LOG  ~~ [1/12] login-works: PASS … (live tail, role=log)      │
└──────────────────────────────────────────────────────────────┘
```
Left **verdict stream** is the spine — driven by `GET /runs/{id}`'s `cases[]` (§8.3), *which does not
exist yet*; without it this panel is a completed‑run viewer, not a live instrument. Selecting a test
docks its **evidence** on the right (like a scope readout). Header carries status + **cost meter**
(`Progress`). The engine's `report.html` (`GET /runs/{id}/report`) is **untrusted HTML built from the
user's app** — served from a **separate registrable domain via signed URL, no cookie** (§8.11) and
framed with `sandbox` (without `allow-same-origin`) as defense in depth. **Live log** tails via
`GET /runs/{id}/log?since=` polling into a `role="log"` region (`aria-live="off"` + jump‑to‑end; see
§9). Reduced‑motion: results appear without the stream animation; the signal is static.

**Local‑run state — needed only if §12 picks completion‑only agent upload.** The §8.3 progress file
is written by the same engine on the agent, so *if the agent uploads it incrementally* (cheap — §12),
a local run streams `cases[]`/log exactly like a hosted one and this state is unnecessary. **If** the
agent uploads only at completion, a local run has no live data — so render a **purposeful** state
rather than the hosted panel with empty regions: *"Running on your machine. Results appear when the
run finishes,"* with elapsed time, the live signal (honest — it *is* live), and **Cancel**, then a
transition to the full panel on completion. Local is likely the *majority early case* (localhost dev
server, before a deployed staging URL — §5.4 treats them as peers), which is the argument for the
incremental‑upload path.

### 5.7 Runners `/app/runners`  → `POST /agent/tokens`
For **local** projects. Mint a token (`POST /agent/tokens`, shown once, copy‑to‑clipboard) and show
the exact command:
```
qwatch agent --server https://app.qwatch.dev --token qw_… --path /path/to/repo
```
Explain in end‑user terms: *"Runs on your machine so QWatch can reach localhost."* List the account's
local repos. *(No runners‑list endpoint yet — §8.)*

### 5.8 Channels `/app/channels`  → `GET/POST/DELETE /channels`
Connect **telegram / slack / discord / email**. Each is a row with a write‑only secret field (never
displayed back). Tier‑gated: kinds above the plan render **locked** with an upgrade link (403 →
inline, not a dead end). Copy is user‑side: *"Where results are sent,"* not "notification webhooks."

### 5.9 Billing `/app/billing`  → `POST /billing/checkout`
Current plan + a tier comparison (from `tiers.py` limits: cases, matrix, cost cap, runs/mo, channels).
**Upgrade** → `POST /billing/checkout` → redirect to Stripe. Downgrade/cancel messaging is honest and
non‑punitive. Needs the current tier from `GET /account` (§8).

---

## 6. Component inventory

**From shadcn/ui (re‑themed via tokens, not used stock):** sidebar, button, card, table, badge,
tabs, dialog, sheet, dropdown‑menu, select, switch, input, label, form (react‑hook‑form + zod),
tooltip, skeleton, sonner (toasts, `aria-live`, not focus‑stealing), command (⌘K), progress,
scroll‑area, separator, avatar, alert, collapsible, hover‑card.

**Custom (the identity — not shadcn defaults):**
`SignalTrace` (the signature) · `VerdictChip` (mono, status‑tinted, icon+label) · `RunStreamRow` ·
`EvidencePanel` · `CostMeter` · `LogTail` (virtualized, `role=log` + jump‑to‑end, *not* `aria-live`) · `AreaChannelToggle` ·
`RepoStatusDot` · `StatusTable` (dense, sortable, tabular‑nums).

**Deferred (built late, §11.6 — not from this list early):** `CommandPalette` (⌘K).

---

## 7. Live data, state, and fetching (the contract)

**All `/app/*` routes are client components.** Cookie auth + poll‑driven live state + TanStack
Query means there is no server‑fetching win to chase here — don't build RSC data flows that get
`"use client"` bolted on later. The marketing routes can be server/static; the app is a client SPA
behind auth.

**TanStack Query** for server state. The polling is a product decision (perceived liveness vs. our
own infra bill), so the numbers are specced here, not left to build:

- **Dashboard liveness is a single aggregate poll, never per‑repo fan‑out.** Ten running repos must
  not become ten `GET /runs/{id}` calls per tick (~300 req/min from one idle tab). The dashboard
  polls **one** `GET /runs?status=running` (§8, new + blocking) and maps results onto rows.
- **Run detail** polls `GET /runs/{id}` (status/cost + `cases[]` per‑case progress, §8.3) with
  `If-None-Match` so unchanged ticks return `304`, and `GET /runs/{id}/log?since=` for incremental log
  (§8.2). It never re‑downloads the whole log or the whole case list. *Whether a local run streams
  these depends on the §12 upload choice; if not, see §5.6's local‑run state.*
- **304 handling (a five‑minute bug worth pre‑empting):** an *explicit* `If-None-Match` fetch that gets
  `304` resolves with `status === 304` and an **empty body** — calling `.json()` throws (unlike the
  browser's transparent HTTP‑cache revalidation, which hands back a cached `200`). So the `queryFn`
  must return the **previous** query data on `304`, counting the fetch as successful so the interval
  keeps ticking. Skip this and the run panel blanks every other poll.
- **Interval escalation** (a running run, `refetchInterval` as a function of elapsed): **2s** for the
  first 60s, **5s** to 5 min, **15s** after. Stop on any terminal status.
- **`refetchIntervalInBackground: false`** + pause when `document.visibilityState === "hidden"`;
  resume + immediate refetch on focus.
- **On repeated 5xx / network loss:** exponential backoff, and the UI shows a *"reconnecting…"*
  state on the run header (not a silent stall). A 401 mid‑poll → §9.5 (session‑expiry).
- **Log rendering** is virtualized (`LogTail`), capped to the last N lines in view; the cursor drives
  append‑only growth so memory stays flat.
- Auth = the backend's `qw_session` httpOnly cookie; all requests `credentials: "include"`.
- **Route‑level guard:** Next middleware checks cookie *presence* on `/app/*` and redirects to login —
  removes the "download the whole bundle, then 401" flash. Presence only (the cookie is httpOnly, so
  validity is still confirmed server‑side on the first data call); it's a ~10‑line UX guard, not the
  security boundary.
- Optimistic UI on toggles (area / qa‑on‑commit) with rollback + toast on error.
- Every mutation: disabled control + spinner while pending (`loading-buttons`), success/error toast
  with a recovery path (`error-recovery`).

---

## 8. Backend follow‑ups the frontend needs

Some of these **block** the core loop — the "flag, don't build" framing in the first draft was wrong.

**Blocking — the live dashboard doesn't work without them:**

1. **Aggregate running‑runs poll** — `GET /runs?status=running` (account‑scoped). Without it the
   dashboard fan‑outs to one poll per running repo (§7). Small: a `WHERE status='running'` variant of
   `list_jobs`.
2. **Full run log + line cursor** — `GET /runs/{id}/log?since=<line>` returning *only new* lines + the
   next cursor. `jobs.log` is currently a **truncated tail** (`LOG_TAIL=20000` in `worker.py`), which
   §7's visibility‑pause makes unsafe: background the tab 15 min and the cursor points at lines that
   scrolled out of the tail → silent gap or duplicates. **Resolved (§12): persist the full log to a
   file per run** (disk/object storage), cursor on byte/line offset; keep the DB column as the tail for
   list views only. (Fallback if not: the endpoint returns `{stale_cursor, reset_from, gap:true}` and
   `LogTail` renders a visible "— log gap —" rule — but full‑log‑to‑file is cheaper and kills the
   ambiguity.) **Hosted vs local:** the worker tails stdout for hosted runs. A local run's log streams
   **only if §12 picks incremental agent upload** — the agent POSTs log chunks alongside the progress
   file (§8.3), both of which it already has on disk; under completion‑only upload the log arrives whole
   at the end.
3. **Per‑case run progress — the verdict stream's data source.** §5.6's spine and §3's "results
   stream" need the **full planned case set with live statuses**: `{id, title, area, status,
   duration_ms}` per case — **queued, running, and resolved, with a denominator**. **No endpoint serves
   this today** — `GET /runs/{id}` is run‑level, `/report` is the completed artifact, `/log` is text.
   Add a `cases[]` array to `GET /runs/{id}`. **Traced one level down** ("the worker already knows
   this" is optimistic): the engine writes `results.json` only *at the end*, and knows per‑case state
   otherwise only via stdout — so the clean source is an **engine change**: **at run start write the
   full planned set** (already resolved — it's what `GET /repos/{id}/plan` serves) as `{…,
   status:"queued"}`, then **mutate each case's status in place** (queued → running → pass/fail/…) in a
   run‑dir **progress file — a single JSON document, rewritten atomically** (temp file + rename) on each
   transition; at 150 matrix cases it's a few KB, so a full rewrite is free and the reader never sees a
   partial state (*not* JSONL — append‑only newline JSON would rebuild the very completion log this
   rules out). The hosted worker reads that file into `cases[]`. **Append‑only completions
   would silently break three specced things** — §5.6's queued/running rows, the header `Progress`
   meter's total, and §9's "7 of 12" summary — so it must be the **full mutating list**, not a
   completion log. Because the engine
   is the **same binary on the agent**, that progress file exists local‑side too — which is what makes §12's
   local‑streaming call cheap, not a rearchitecture. **Never** parse verdicts from the log tail
   client‑side — that couples the panel's spine to `print()` formatting.
   - **`cases[]` is detail‑only.** It rides `GET /runs/{id}` and **must not** appear on §8.1's
     aggregate poll or §8.7's list — or the cheap dashboard poll becomes the heaviest request in the app.
   - **Don't re‑inherit the payload problem §8.2 just solved.** §7 polls this every 2s; a *matrix* run
     (cases × engines × viewports, a paid‑tier dimension — §5.9) is 50–150 case objects. Guard it with an
     **ETag / `If-None-Match`** (unchanged → `304`, no body; covers status + cost too, and most polls
     mid‑case *are* unchanged). The mutating list settles the choice: `?since_case=<n>` only handles
     *appends*, but statuses change **in place**, so ETag is the right one — a changed tick re‑sends the
     whole list (bounded: ~one change every few seconds, a few KB even at 150 matrix cases); unchanged
     ticks are `304`.
   **Until this exists, §11.3b can't be built** — the panel renders completed runs only (§11.3a).

**Session / hosting (the §12 hosting decision):**

4. **`SameSite` was conflated with origin in the first draft.** `SameSite` is scoped to the
   registrable domain (eTLD+1), *not* the origin. `app.qwatch.dev` → `api.qwatch.dev` is cross‑*origin*
   but **same‑site**, so a `SameSite=Lax` cookie is still sent. For a subdomain split you need:
   - cookie `Domain=.qwatch.dev; SameSite=Lax; Secure; HttpOnly`
   - CORS `allow_credentials=True` with an **explicit** origin allowlist (`*` is rejected with credentials)
   - `credentials: "include"` client‑side (already specced)

   `SameSite=None` is only needed on a *different* registrable domain (`qwatch.vercel.app` vs
   `qwatch.dev`) — fragile (Safari ITP blocks third‑party cookies regardless). **One apex, subdomain
   split. ~20 lines of CORS, not a blocker.**

5. **Return‑URL preservation (for §9.5 session‑expiry).** Landing back on `/app/runs/abc` after re‑auth
   means the path survives GitHub's OAuth round trip — the callback doesn't know where the user came
   from. Carry it in the OAuth `state` (already minted for CSRF) or a short‑lived pre‑redirect cookie.
   **Validate server‑side: relative same‑origin paths only — reject any scheme or leading `//`.** An
   unvalidated return‑URL on an OAuth callback is a textbook open redirect; don't let it ship as
   `redirect(request.query.next)`.

**Needed soon, not blocking:**

6. **`GET /account`** — current account (tier, `github_login`, stripe status) for header + billing.
7. **`GET /runs` filter + pagination** — `?repo_id=` + paging for the repo Runs tab / all‑runs view.

**For failure states (§9.5):**

8. **Cancel a run** — `POST /runs/{id}/cancel`. None exists today (only the watchdog timeout). Own
   terminal status **`cancelled`** (not `failed`, so intentional stops don't pollute failure counts),
   plus a transient **`cancelling`** while the stop propagates — a *local* run sits in `cancelling`
   until the agent's next poll notices (best‑effort; the agent's late upload is then ignored). §9.5
   needs that intermediate state, not a jump straight to `cancelled`.
9. **Stale‑run reaper + agent lease** — a local job whose agent dies stays `running` forever
   (`reset_stale_jobs` only runs on restart). Needs a reaper that fails leases past a TTL, so §9.5's
   "agent disconnected" state is real, not a guess. **Coupled to §12's upload choice — don't build two
   liveness mechanisms:** with *incremental* upload the progress POSTs **are** the heartbeat (TTL =
   time‑since‑last‑POST); only *completion‑only* upload needs a dedicated `last_heartbeat` ping, with a
   TTL generous enough not to reap a healthy long run mid‑case.
10. **`installation.deleted` webhook** — mark an account's repos when the GitHub App is uninstalled, so
    §5.3 shows them disconnected instead of silently failing on the next run.

**Backend hardening — its own ticket, NOT gated by the frontend schedule:**

11. **Isolate report content from the session origin (defense‑in‑depth).** `report.html` is untrusted
    user‑app HTML; embedding it from a cookie‑scoped origin is XSS→cookie access *in principle*. **But
    the vector is narrow, confirmed against the code:** `GET /runs/{id}/report` is account‑scoped
    (`get_job(jid, tenant["id"])`) and run ids are `uuid4` — a victim can't be induced to load an
    *attacker's* report, so it collapses to shared‑account members or an authz regression. So it's
    **defense‑in‑depth, not a live incident**: ship the fix (separate registrable domain + signed URLs,
    no cookie; `sandbox` without `allow-same-origin` + `CSP: sandbox` as backup) with §5.6 in **phase
    3**, and track it as a standalone backend ticket. *If* report access ever stops being account‑scoped
    or ids become guessable, it's an incident and jumps the queue. (I over‑priced this as
    phase‑1‑blocking last pass — corrected.)

**Later:** SSE log stream (upgrade over polling, 6.D "later"); runners‑list endpoint (§5.7).

---

## 9. Accessibility & quality floor (non‑negotiable)

- Contrast verified for every pair (§2.1); status **never color‑only** — always icon + label
  (`color-not-only`). Charts/counts get text alternatives.
- Focus visible everywhere: 2px `--signal` ring; full keyboard nav and skip‑link (⌘K palette lands in §11.6).
- `prefers-reduced-motion`: signal → static, streams resolve without motion, route transitions → plain
  crossfade.
- **Live regions (rewritten now that cases resolve one at a time in the same panel — not phase‑6
  polish, it changes what the components are):** exactly **one** `aria-live="polite"` region per run
  panel, announcing **throttled summary transitions** ("7 of 12 complete, 1 failed"), no more than
  every few seconds — never a second polite region competing with it. The **log is not announced**:
  keyboard‑reachable, with a "jump to end" control — a live‑tailing region that never stops talking
  can't be used, so a screen‑reader user *inspects* it, not hears it. Note `role="log"` carries an
  **implicit `aria-live="polite"`**; the explicit `aria-live="off"` override *should* win but **verify
  on a real screen reader** — if any AT ignores it you're back to the narrating log this exists to
  prevent, in which case use `role="region"` with an accessible name and no live semantics at all.
  Verdict‑stream rows are a plain list; each row's state is available **on focus**, not narrated.
  Toasts use `aria-live` but don't steal focus.
- Forms: visible labels (never placeholder‑only), inline validation on blur, error below field + a
  summary with anchors on multi‑error, auto‑focus first invalid.
- Tables: `aria-sort`, sortable, horizontal scroll wrapper on mobile.

## 9.5 Failure states (as non‑negotiable as §9)

A tool whose value is *reporting failures* cannot handle its own worse than it handles the user's
app. Every state below appears in week one; each names what the UI renders and the backend gap it
implies (see §8.5, §8.8–§8.11).

| Situation | UI behavior | Backend need |
|-----------|-------------|--------------|
| **Run exceeds cost cap mid‑flight** | resolves to **done (partial)** — "N cases skipped, cost cap" (a real verdict outcome; §2.1 skip treatment) | already exists engine‑side |
| **User cancels a running run** | **Cancel** → **cancelling** (transient) → **cancelled** — its own terminal state, not a failure; local runs linger in *cancelling* until the agent's next poll | **cancel endpoint + `cancelling`/`cancelled` status** (§8.8) |
| **Local runner disconnects mid‑run** | after the lease TTL the run flips to **failed — "runner disconnected"**, not a permanent *running* | **lease + reaper** (§8.9) — UI can't infer this alone |
| **GitHub App uninstalled / access revoked** | affected repo rows render **disconnected** with a *Reconnect* CTA; runs still readable | **`installation.deleted` webhook** (§8.10) |
| **Monthly‑run limit hit on "Run now"** | 429 → inline *"Plan limit reached"* on the button with an **Upgrade** link (mirrors §5.8's 403 pattern) | already returns 429 |
| **Session expires during a poll loop** | 401 → route to login **preserving the return URL**; on success land back on the exact run being watched | it 401s, but the return path needs the **round‑trip + validation** (§8.5) — *not* free |
| **Report not ready / missing** | evidence panel shows a skeleton then *"No report for this run"* with a link to the log, never a broken embed | already 404s |

Empty and error copy is interface‑voice and actionable (`error-recovery`), never an apology or a
dead end. These are wired in the same phase as the surfaces they belong to, not deferred to "polish."

## 10. Responsive

Desktop‑first instrument (the primary context) that degrades honestly: sidebar → top bar + drawer;
dense tables → horizontal scroll or stacked rows; run detail stacks (stream above evidence, log
below); `min-h-dvh`; breakpoints 375 / 768 / 1024 / 1440; no horizontal page scroll. Marketing fully
fluid.

---

## 11. Build phasing (frontend)

Lazy order — each step is usable and demoable:

1. **Foundation *that renders real data*** — Next + Tailwind + shadcn init; **token + font + radius
   overrides** (§2); `VerdictChip`; a **static** app shell (sidebar, nav); GitHub callback + session +
   the route guard (§7) — **and the read‑only dashboard repo/runs list** (`GET /repos`, `GET /runs`).
   The checkpoint renders real data, not a shell. **Build §5.3's runs table here at 1024px with real
   repo names + commit SHAs — it settles the type question (§2.2).** *No `SignalTrace` yet* (nothing is
   live to animate — building it blind means re‑tuning in phase 2/3); no ⌘K, no theme toggle.
   *(Backend: §8.4 cookie/CORS alongside. Also decide the run‑detail routing architecture now (§3
   shared‑element: View Transitions vs intercepting route) — it shapes `/app/runs/[id]`.)*
2. **Core loop** — Connect repo → Repo settings + **Plan & areas toggles** (the headline feature) →
   the aggregate running‑runs poll (§8.1) lighting up the dashboard. **`SignalTrace` lands here**,
   tuned against real run states.
3. **Run detail — split so the signature surface isn't blocked behind the slowest dependency:**
   - **3a (completed runs, needs only §8.2):** the panel layout, `RunStreamRow`, `EvidencePanel`,
     `CostMeter`, log tail with the cursor, the shared‑element transition (architecture from phase 1),
     and the §9.5 run failure states. Buildable the moment §8.2 lands — doesn't wait on the engine change.
   - **3b (live):** `cases[]` streaming (§8.3) into the verdict stream, `SignalTrace` in the run header,
     the §5.6 local‑run state (or local streaming), and report isolation (§8.11).
4. **Channels · Billing · Runners.**
5. **Marketing/landing** (coded or Framer).
6. **Polish + deferred chrome** — ⌘K palette, theme toggle, motion orchestration, empty/error states
   everywhere, responsive + a11y pass, reduced‑motion + light‑theme verification.

## 12. Open decisions for you

- **Marketing site:** coded in Next, or built in Framer‑the‑tool (app stays coded)?
- **Hosting:** the earlier "same‑origin vs separate‑origin" framing was wrong (§8.4). The real
  choice is **one apex with a subdomain split** (`app.` + `api.qwatch.dev` — recommended, cheap,
  `SameSite=Lax`) vs. a **different registrable domain** (`*.vercel.app` — avoid; needs `SameSite=None`
  and fights Safari ITP). Recommended: subdomain split. It also makes the **second registrable domain
  for report content** (§8.11) the eventual requirement — but that's defense‑in‑depth on a **phase‑3**
  schedule (§8.11's scoping check), not a day‑one purchase.
- **Report content isolation (§8.11):** separate registrable domain + signed URLs (recommended,
  correct‑under‑evolution) vs. sandboxed same‑domain iframe (cheaper, one attribute from wrong). A
  domain purchase + serving change; **phase 3** (defense‑in‑depth, per §8.11's scoping check).
- **Log storage (§8.2): recommended = full‑log‑file per run** (DB column kept as the tail for list
  views). Barely open — §7's visibility‑pause makes a cursor over the truncated tail unsafe; the only
  alternative is the explicit `gap` response, which is strictly more client code. Pick before §5.6.
- **Local‑run upload (§5.6, §8.3) — cheaper than it looks post‑§8.3.** The engine writes the progress
  file **and** the log on the agent's machine too (same binary), so this is **not** "build agent
  streaming from scratch." Once §8.3 ships (already blocking), the choice is just: does the agent **POST
  the progress file + log chunks incrementally** alongside its existing poll (small — local runs then
  stream like hosted, and §5.6's separate state disappears) or **only at completion** (smaller — but
  local runs stay blank mid‑run)? Fine to pick completion‑only for v1 — but choose it knowing the
  streaming path is *nearly paid for*, not "more work." Given local is likely the majority early case,
  lean incremental. (This also decides §8.9: incremental POSTs double as the agent heartbeat.)
- **Run‑detail routing (§3):** Next **View Transitions** vs an **intercepting‑route overlay** for the
  shared‑element morph — decided in **phase 1** because it dictates how `/app/runs/[id]` is built
  (modal *and* deep‑linkable page).

The type question (§2.2) is **not** an open preference — it's resolved by the "who authored the
string" rule and validated empirically by building §5.3's table first (§11.1).

---

## 13. Decisions taken (build log)

### Phase 1 — foundation that renders real data ✅

**The §2.2 type test, run for real.** §5.3's runs table was built first and screenshotted at
390 / 1024 / 1440 with seeded data: three-to-five-segment repo names up to 38 chars and 7-char
SHAs. Result at 1024px (224px rail → a 736px content well): **the boundary holds.** Mono data
fits, the table's `scrollWidth === clientWidth` (no horizontal scroll), and only the single
38-char `owner/name` clips. Per the plan's own rule that is a **column-set limit, not a font
one** — seven dense columns plus a 38-char identifier is one column too many at that width — so
the Repository column absorbs the table's slack and truncates last, with the full identifier in
`title` and the accessible name. Two real defects the screenshot caught: column headers were
inheriting their data column's `font-mono` (headers are display face, §2.2), and `text-transform`
was not reaching the sort `<button>`, so half the header row was mixed case.

**Run-detail routing (§3).** The pinned version is **Next 16.2**, where View Transitions are still
experimental — so, per §3's own instruction, the shared-element morph is **not** committed to.
`/app/runs/[id]` is a plain deep-linkable page and the transition is §3's stated fallback, a
directional crossfade. Revisit when `<ViewTransition>` is stable; an intercepting-route overlay
is not worth a route that has to work as both a modal and a page for one animation.

**Hosting / cookies (§8.4, §12).** One apex, subdomain split. Implemented backend-side:
`QWATCH_CLOUD_CORS_ORIGINS` (explicit allowlist, `allow_credentials=True`),
`QWATCH_CLOUD_COOKIE_DOMAIN` for the apex-scoped `SameSite=Lax` session cookie, and
`QWATCH_CLOUD_COOKIE_INSECURE` as the only escape hatch (real browsers treat `http://localhost`
as a secure context, so it exists for the test client, not for dev).

**Return-URL preservation (§8.5).** Done, both halves. `GET /auth/github?next=` carries the path
in a short-lived cookie across GitHub's install flow; `api.safe_next()` validates on the way in
*and* on the way out (relative same-origin paths only — no scheme, no `//host`, no control
characters), and `lib/safe-next.ts` applies the same rule client-side.

**Shipped alongside, because the dashboard could not render without them:** `GET /account` (§8.6),
`GET /runs?status=|repo_id=|limit=|offset=` (§8.1 aggregate poll + §8.7 filter/paging, one
handler), `repo_id` on the run payload so rows map without a name match, `POST /auth/logout`, and
a `PUBLIC_REPO_FIELDS` filter — `GET /repos` was returning `tenant_id` and `runner_id`.

### Phase 3 — the run panel ✅ (3a and 3b, in that order)

**Log storage (§8.2, §12).** Full log to a **file per run**, cursor on a byte offset; `jobs.log`
stays the truncated tail for list views, refreshed on a 2s timer instead of once per line. The
endpoint reports `gap: true` when a cursor can't be honoured — a stale cursor, or a first read
capped at 512 KB — and `LogTail` draws the break rather than splicing text that doesn't join up.
The file is opened `newline=""`: on Windows the default would rewrite `\n` and shift every offset
after it.

**Per-case progress (§8.3).** As specified: the engine writes the **full planned set** at run
start as `queued`, then mutates each case **in place**, as a single JSON document rewritten
atomically (temp file + `os.replace`) — `qwatch/progress.py`. The cloud reads it into `cases[]`;
a *finished* run reads `results.json` instead, which additionally carries reason, actual, repro
and evidence. `cases[]` is a **projection**, not the raw result: browser steps and token counts
would otherwise ride a 2s poll. It never appears on `GET /runs` or the aggregate poll.

**ETag, and why not `?since_case=`.** `GET /runs/{id}` is guarded by `If-None-Match`. The
mutating list settles it: `since_case` only handles appends, but statuses change in place, so a
changed tick re-sends the whole list (~2.3 KB measured on an 11-case run) and every unchanged tick
is a 304 with no body. Verified end to end against the running stack.

**Local-run upload (§12): incremental, as the plan leans.** The agent streams the engine's stdout
and posts the progress file plus new log lines to `POST /agent/jobs/{id}/progress` every 5s — it
is only moving bytes the engine already wrote on that machine. A local run therefore streams
exactly like a hosted one, and §5.6's separate blank-panel state now only appears before the first
post. Two consequences fell out of building it: a failed post keeps its lines for the next attempt
(a dropped post must not become a silent hole) with a bounded backlog past 256 KB, and the
response tells the agent when the run was cancelled so it stops rather than finishing discarded
work.

**Lease + reaper (§8.9).** Coupled to the above exactly as the plan requires: the progress posts
**are** the heartbeat, so there is no second liveness mechanism. A local job quiet past the TTL
(default 600s, deliberately generous — one case can legitimately take minutes) becomes
**failed — "runner disconnected"**; one that was mid-cancel becomes `cancelled`, never `failed`.
Hosted runs are untouched: they have the watchdog.

**Deviations worth naming.** No screenshot in the evidence panel: the engine already embeds every
shot in `report.html` as a data URI, so surfacing them separately would mean a whole
artifact-serving endpoint to duplicate what "Full report" already opens. `cases[]` carries at most
20 evidence lines per case.

### Phase 4 — Channels · Billing · Runners · Settings ✅

**Tier comparison reads the enforcing table.** New `GET /tiers` serves the public shape of
`tiers.py` — limits are not secret, and the pricing page needs the same data — so the billing
comparison can never drift from what a run actually gets. Prices stay out of it: they live as
Stripe price ids in the environment, and §5.9 asks for a *limits* comparison.

**§8.10 landed here rather than "later".** `installation.deleted` / `suspend` / `unsuspend` flip a
`connected` flag on the account's repos; the repos and their runs are kept, so history stays
readable and a reinstall (which sets the flag back) picks straight up. The dashboard row renders
**disconnected** with a *Reconnect* link, which is §9.5's row made real.

**A §2.1 violation the screenshot caught.** The billing comparison's yes/no flags were rendering
in `--pass` green. Status colour is quarantined to verdicts — "this plan includes a11y checks" is
a feature, not a result — so the flags are bone/bone-dim and the check/minus icon carries it.

**Deviation.** No runners *list*: there is no endpoint for connected agents (§8, "later"), so the
page shows what actually exists — the token, the exact command, and the repositories set to run
locally. Inventing a fake "1 runner online" from repo config would be worse than not showing one.

### Phase 5 — the landing page ✅

Coded in Next (§12), static apart from two client islands: the looping hero verdict stream and the
pricing table. The hero is built from the console's own `VerdictChip` and `SignalTrace`, so the
public page shows the actual product surface rather than an illustration of one; it is
`aria-hidden` because a five-row loop repeating forever has nothing to offer a screen reader, and
reduced motion gets the resolved state. Pricing reads `GET /tiers` — the enforcing table — so the
page cannot promise something a run won't do. One section the plan didn't ask for: an honest "what
it is not", because the audience §1 describes distrusts marketing bolted onto a dev product.

### Phase 6 — polish and deferred chrome ✅

**Contrast, measured rather than asserted.** §2.1 said "verify every pair before build" — so a
script reads the computed tokens out of a real browser and computes WCAG ratios in both themes.
Dark passed everywhere. **Light did not:** `--pass` 4.48, `--flaky` 4.49, `--skip` 4.25 and
`--signal` 3.41 against `--ink`. Verdict chips are 11px — small text, so 4.5:1 is the bar — so the
light palette's status colours and signal were darkened (`#166534`, `#92400e`, `#475569`,
`#0a7183`). Every pair now clears 4.5:1 in both themes; the sketched values in §2.1 were close but
not right, and only measuring showed it.

**Reduced motion, verified on real pixels** rather than assumed: with `prefers-reduced-motion:
reduce` the signal trace renders as a **static dashed rule** in `--signal` and the running chip
stops pulsing — "live" stays legible, the motion is gone.

**⌘K palette (§11.6), built last as planned** because it needed a data source the early phases
lacked. It searches what the console has already loaded, so opening it costs no request. Building
it surfaced a real defect: shadcn's generated `CommandDialog` is only the dialog shell and does
**not** open a cmdk context, so `CommandInput` crashed on `store.subscribe` — its children have to
be wrapped in `Command`. Its `rounded-xl!` also outranks the radius token, so the palette overrides
it back to 3px.

**Theme toggle** on `next-themes`, dark as the default rather than the system preference (§2.1:
dark is primary). **Skip link** verified as the first tab stop on `/app`.

**Route transitions** live in one `app/app/template.tsx` — a template re-mounts on every navigation
within `/app`, which is the hook a directional crossfade needs — instead of each page animating
itself. `motion` reads `prefers-reduced-motion` on its own.

### Phase 1 deviations from §11.1 worth naming `SignalTrace` is written but **not wired into any view**;
§11.1 is right that tuning it against nothing is wasted, so it lands in phase 2 against real run
states. React-hook-form + zod (§6) are **not installed**: the forms here are four fields wide and
native constraint validation plus a submit handler covers them — revisit if a form grows a
cross-field rule. `sidebar`, `command`, `avatar`, `hover-card` and `scroll-area` were not pulled
from shadcn: the rail is ~40 lines against a `sheet`, and ⌘K is §11.6 anyway.
