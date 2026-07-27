# QWatch dashboard

The console for the Phase 6 API (`cloud/`). Next.js App Router + TypeScript + Tailwind v4 +
shadcn/ui + `motion`. Design and build order: [`docs/frontend-plan.md`](../docs/frontend-plan.md).

## Run it

```sh
cp .env.example .env.local
npm install
npm run dev            # http://localhost:3000
```

The API side, from `cloud/`:

```sh
QWATCH_CLOUD_CORS_ORIGINS=http://localhost:3000 \
QWATCH_CLOUD_COOKIE_INSECURE=1 \
QWATCH_CLOUD_ALLOW_PRIVATE=1 \
QWATCH_CLOUD_DASHBOARD_URL=http://localhost:3000/app \
  python -m qwatch_cloud serve
```

`npm run typecheck` · `npm run test` (node's own runner over `lib/*.test.ts`) · `npm run build`.

## Shape

| Path | What |
|------|------|
| `app/` | routes — `/` marketing, `/login`, `/app/*` console (all client, §7) |
| `components/` | `ui/` is shadcn re-themed by token; everything else is QWatch's own |
| `lib/api.ts` | the only place that talks to the backend (cookie auth, ETag revalidation) |
| `lib/queries.ts` | TanStack Query hooks + the polling cadence (§7) |
| `proxy.ts` | cookie-presence guard on `/app/*` — a UX guard, not the security boundary |

Design tokens live in `app/globals.css`; shadcn's semantic variables are re-pointed at them, so
primitives inherit the palette instead of being edited one by one.
