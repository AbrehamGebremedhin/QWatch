"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import {
  CreditCard,
  Gauge,
  Menu,
  Send,
  Settings,
  TerminalSquare,
} from "lucide-react";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { CommandPalette } from "@/components/command-palette";
import { ThemeToggle } from "@/components/theme-toggle";
import { cn } from "@/lib/utils";
import { useAccount } from "@/lib/queries";

const NAV = [
  { href: "/app", label: "Dashboard", Icon: Gauge },
  { href: "/app/channels", label: "Channels", Icon: Send },
  { href: "/app/runners", label: "Runners", Icon: TerminalSquare },
  { href: "/app/billing", label: "Billing", Icon: CreditCard },
  { href: "/app/settings", label: "Settings", Icon: Settings },
];

function Wordmark() {
  return (
    <Link href="/app" className="flex items-center gap-2 px-3 py-4">
      <span className="grid h-4 w-4 place-items-center">
        <span className="h-2.5 w-2.5 rounded-[1px] border border-signal" />
      </span>
      <span className="font-display text-sm font-semibold tracking-[0.18em] uppercase">QWatch</span>
    </Link>
  );
}

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <nav className="flex flex-col gap-px px-2" aria-label="Main">
      {NAV.map(({ href, label, Icon }) => {
        // /app must not light up for /app/channels; deeper routes should light their section
        const active = href === "/app" ? pathname === "/app" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            onClick={onNavigate}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex h-9 items-center gap-2.5 rounded-[3px] px-2.5 font-display text-[13px] transition-colors",
              active
                ? "bg-ink text-signal signal-glow"
                : "text-bone-dim hover:bg-ink hover:text-bone",
            )}
          >
            <Icon className="size-4" />
            {label}
          </Link>
        );
      })}
    </nav>
  );
}

function AccountFooter() {
  const { data } = useAccount();
  return (
    <div className="mt-auto flex items-center gap-2 border-t border-hairline px-3 py-3">
      <div className="min-w-0 flex-1">
        <div className="truncate font-mono text-[11px] text-bone-dim">
          {data?.github_login ?? "—"}
        </div>
        <div className="eyebrow mt-1 text-[10px]">{data?.tier ?? "…"} plan</div>
      </div>
      <ThemeToggle />
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex min-h-dvh flex-col lg:flex-row">
      {/* §9 — a keyboard user must be able to skip the rail on every page */}
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-[3px] focus:bg-bone focus:px-3 focus:py-2 focus:font-display focus:text-[13px] focus:text-ink"
      >
        Skip to content
      </a>
      <CommandPalette />

      {/* ≥1024px: the persistent console rail */}
      <aside className="hidden w-56 shrink-0 flex-col border-r border-hairline bg-ink-raised lg:flex">
        <Wordmark />
        <NavList />
        <AccountFooter />
      </aside>

      {/* <1024px: top bar + drawer (§10 adaptive-navigation) */}
      <header className="flex items-center justify-between border-b border-hairline bg-ink-raised lg:hidden">
        <Wordmark />
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetTrigger
            render={
              <Button variant="ghost" size="icon" aria-label="Open navigation">
                <Menu />
              </Button>
            }
          />
          <SheetContent side="left" className="w-56 bg-ink-raised p-0">
            <SheetTitle className="sr-only">Navigation</SheetTitle>
            <div className="flex h-full flex-col">
              <Wordmark />
              <NavList onNavigate={() => setOpen(false)} />
              <AccountFooter />
            </div>
          </SheetContent>
        </Sheet>
      </header>

      <main id="main" className="min-w-0 flex-1">
        {children}
      </main>
    </div>
  );
}
