# QWatch Frontend Plan

A design + build plan for the QWatch dashboard. **Plan only — no frontend code is written yet.**
Stack: **Next.js (App Router) + TypeScript + Tailwind + shadcn/ui + Framer Motion**, talking to
the Phase 6 FastAPI backend ([docs/platform.md](platform.md)).

> Tooling note — "Framer": read as **Framer Motion** (the React animation library) for the app.
> Framer‑the‑builder is optional for the public marketing site only; the authenticated product is
> coded (it needs auth'd, live, stateful views a page builder can't own). Flagged where it matters.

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

**The one risk, justified:** using **monospace as a primary UI voice** — labels, nav, chips,
metrics, timestamps are all mono "readouts," not just code blocks. QWatch's native material *is*
structured text (test ids, selectors, logs), so a mono‑forward interface is grounded in the
subject, and no template does it. Boldness is spent here and on the signature (§2.4); everything
else stays quiet.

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
--signal:       #2DE1D2   /* brand accent — "watching / live"; reserved, never status  */
--signal-deep:  #12A99C   /* signal pressed / on light                                 */

/* Status — verdict + evidence ONLY, always paired with an icon or label */
--pass:  #4ADE80   --fail:  #FB7185   --flaky: #FBBF24   --skip: #64748B
```

```
/* Light — "daylight bench" (theme pair) */
--ink:#F4F2EC  --ink-raised:#FFFFFF  --ink-sunken:#ECE9E0  --bone:#14201F
--bone-dim:#5A6B6A  --hairline:#DAD6CB  --signal:#0EA79B  --signal-deep:#0B7E75
--pass:#15803D  --fail:#BE123C  --flaky:#B45309  --skip:#64748B
```

Contrast: bone/ink ≈ 15:1; bone‑dim/ink ≈ 7:1. `--signal` is for large text, icons, strokes,
focus — **not** small body text. Verify every pair with a checker before build (`color-accessible-pairs`).

### 2.2 Typography — three roles, grounded

Not Inter/Geist. Roles encode *who is speaking*: the machine, the product, or prose.

| Role | Face | Used for | Why |
|------|------|----------|-----|
| **Readout** (mono) | **JetBrains Mono** | nav labels, verdict chips, ids, metrics, timestamps, logs, table figures | the instrument's own voice; legible for logs; `number-tabular` everywhere |
| **Display** (grotesk, restraint) | **Space Grotesk** | hero, page titles, big counts, section eyebrows | technical character without Inter's neutrality |
| **Prose** (humanist sans) | **IBM Plex Sans** | report bodies, descriptions, empty states, marketing paragraphs | warm, readable, IBM‑instrument heritage |

```ts
// tailwind fontFamily
mono:    ['"JetBrains Mono"', 'ui-monospace', 'monospace'],   // "readout"
display: ['"Space Grotesk"', 'system-ui', 'sans-serif'],
sans:    ['"IBM Plex Sans"', 'system-ui', 'sans-serif'],
```

Scale (tabular figures on all data): 12 / 13 / 14 / 16 / 20 / 28 / 40. Body 16, line-height 1.5,
measure 65–75ch in reports. Labels: mono, 12px, `tracking‑[0.14em]`, uppercase — the "instrument
label" texture. Display: `tracking‑[-0.02em]`, weight 500–600, used sparingly.
`font-display: swap` + metric-adjusted fallbacks to avoid CLS.

### 2.3 Form & texture (how shadcn stops looking like shadcn)

Default shadcn "new‑york" (slate + Inter + `radius: 0.5rem` + soft drop shadows) is a recognizable
template. Overrides that make it QWatch:

- **Radius near‑sharp:** `--radius: 3px`. Instruments have tight corners, not pill softness.
- **No drop shadows.** Depth = 1px `--hairline` borders + a faint **inner signal glow** on live/
  focused elements (`box-shadow: inset 0 0 0 1px color-mix(in oklab, var(--signal) 30%, transparent)`).
- **Density:** compact — dev-tool row heights (36–40px), 4/8px spacing rhythm, generous but not airy.
- **Rules over cards:** dashboards use hairline‑ruled rows and a strict 12‑col grid (Swiss/instrument),
  not a sea of rounded cards. Cards appear only for genuinely modular content (evidence, plan areas).
- **Mono labels + tabular nums** globally on data. SVG icons only (Lucide), 1.5px stroke, one family.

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

### 2.5 Critique pass (divergence from the three AI clichés)

- **Cliché #1** (cream + high‑contrast serif + terracotta): not used — no serif display, no cream.
- **Cliché #2** (near‑black + acid green/vermilion): **actively escaped** — teal‑*ink* not black/slate,
  **warm bone** not cold white, a **teal‑aqua signal** (not green/vermilion) used *with restraint*,
  and status color **quarantined to verdicts**. The accent is grounded in "oscilloscope/watch," not
  chosen for pop.
- **Cliché #3** (broadsheet, hairline rules, zero‑radius, dense columns): we borrow *rules and
  density* (they're right for an instrument) but avoid the newspaper look via the mono‑readout voice,
  the 3px radius (not 0), and the signal motif — it reads as a control panel, not a newspaper.

---

## 3. Motion language (Framer Motion)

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
(`nav-state-active`). A **⌘K command palette** (shadcn `command`) for jump‑to‑repo/run and actions —
fits the mono/instrument voice and rewards keyboard users. Every run/repo is deep‑linkable
(`deep-linking`); back restores scroll + filters (`state-preservation`).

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
- **Repositories**: hairline‑ruled rows — repo name (mono), execution badge (hosted/local), watched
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
│ LOG  ~~ [1/12] login-works: PASS … (live tail, aria-live)     │
└──────────────────────────────────────────────────────────────┘
```
Left **verdict stream** is the spine; selecting a test docks its **evidence** on the right (like a
scope readout). Header carries status + **cost meter** (`Progress`). The engine's `report.html`
(`GET /runs/{id}/report`) embeds in the evidence panel (framed) or opens full. **Live log** tails via
`GET /runs/{id}/log` polling, announced with `aria-live="polite"`. Reduced‑motion: results appear
without the stream animation; the signal is static.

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
`EvidencePanel` · `CostMeter` · `LogTail` (virtualized, `aria-live`) · `AreaChannelToggle` ·
`RepoStatusDot` · `CommandPalette` · `StatusTable` (dense, sortable, tabular‑nums).

---

## 7. Live data, state, and fetching

- **TanStack Query** for server state. Live surfaces (a running run's status + log, dashboard's
  running rows) **poll** `GET /runs/{id}` + `/log` on a short interval while `status === "running"`,
  stop on terminal. This matches the backend's current polling contract (SSE is the later upgrade,
  6.D notes).
- Auth = the backend's `qw_session` httpOnly cookie; all requests `credentials: "include"`.
- Optimistic UI on toggles (area/qa‑on‑commit) with rollback on error + toast.
- Every mutation: disabled control + spinner while pending (`loading-buttons`), success/error toast
  with a recovery path (`error-recovery`).

---

## 8. Backend follow‑ups the frontend needs (small — flag, don't build here)

1. **`GET /account`** — current account (tier, `github_login`, stripe status) for the header + billing.
   No "me" endpoint exists yet; tiny addition.
2. **Cross‑origin session** — if the dashboard is a separate origin, the session cookie needs
   `SameSite=None; Secure` + CORS `allow_credentials`. Simplest alternative: **serve the frontend
   same‑origin** behind the API (a `/app` mount or a reverse proxy) and keep `SameSite=Lax`.
3. **`GET /runs` filter + pagination** — currently returns 50 recent; add `?repo_id=` and paging for
   the repo Runs tab and an all‑runs view.
4. **Runners list endpoint** — for §5.7 (there's no `runners` table yet; deferred in 6.F).
5. **SSE log stream** — optional upgrade over polling for the live log (6.D "later").

None block the frontend build; #1 and #2 are the only ones the core loop wants early.

---

## 9. Accessibility & quality floor (non‑negotiable)

- Contrast verified for every pair (§2.1); status **never color‑only** — always icon + label
  (`color-not-only`). Charts/counts get text alternatives.
- Focus visible everywhere: 2px `--signal` ring; full keyboard nav; ⌘K and skip‑link.
- `prefers-reduced-motion`: signal → static, streams resolve without motion, route transitions → plain
  crossfade.
- Live regions: run status + log use `aria-live="polite"`; toasts don't steal focus.
- Forms: visible labels (never placeholder‑only), inline validation on blur, error below field + a
  summary with anchors on multi‑error, auto‑focus first invalid.
- Tables: `aria-sort`, sortable, horizontal scroll wrapper on mobile.

## 10. Responsive

Desktop‑first instrument (the primary context) that degrades honestly: sidebar → top bar + drawer;
dense tables → horizontal scroll or stacked rows; run detail stacks (stream above evidence, log
below); `min-h-dvh`; breakpoints 375 / 768 / 1024 / 1440; no horizontal page scroll. Marketing fully
fluid.

---

## 11. Build phasing (frontend)

Lazy order — each step is usable and demoable:

1. **Foundation** — Next + Tailwind + shadcn init; **token + font + radius overrides** (§2); the
   `SignalTrace` + `VerdictChip` primitives; app shell (sidebar, ⌘K, theme toggle); GitHub callback +
   session wiring. *(Do #8.1/#8.2 backend bits alongside.)*
2. **Core loop** — Dashboard → Connect repo → Repo settings + **Plan & areas toggles** (the headline
   feature). This alone demonstrates the product.
3. **Run detail** — the signature instrument panel + live log polling + shared‑element transition.
4. **Channels · Billing · Runners.**
5. **Marketing/landing** (coded or Framer).
6. **Polish** — motion orchestration, empty/error states everywhere, responsive + a11y pass, reduced‑
   motion + light‑theme verification.

## 12. Open decisions for you

- **Marketing site:** coded in Next, or built in Framer‑the‑tool (app stays coded)?
- **Hosting shape:** frontend same‑origin behind the API (simplest cookies) vs separate origin
  (needs the CORS/cookie change in §8.2)?
- **Type risk level:** keep the mono‑forward "readout" voice as specced (recommended, distinctive),
  or dial mono back to data‑only for a more conventional feel?

Nothing here is built yet — this is the plan to build against.
