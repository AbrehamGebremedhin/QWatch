// §7 — every /app/* route is a client component: cookie auth + poll-driven live state means
// there is no server-fetching win to chase, and no "use client" to bolt on later.
"use client";

import { AppShell } from "@/components/app-shell";

export default function AppLayout({ children }: { children: React.ReactNode }) {
  return <AppShell>{children}</AppShell>;
}
