"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "next-themes";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Toaster } from "@/components/ui/sonner";
import { ApiError } from "@/lib/api";
import { useState } from "react";

export function Providers({ children }: { children: React.ReactNode }) {
  const [qc] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            // §7 — intervals only tick while the tab is focused; focus triggers an immediate refetch
            refetchIntervalInBackground: false,
            refetchOnWindowFocus: true,
            staleTime: 5_000,
            // exponential backoff on 5xx / network loss; a 4xx is never worth retrying
            retry: (count, err) =>
              err instanceof ApiError && err.status < 500 ? false : count < 3,
            retryDelay: (i) => Math.min(1000 * 2 ** i, 30_000),
          },
        },
      }),
  );
  return (
    // dark is primary (§2.1), so it is the default rather than the system preference
    <ThemeProvider attribute="class" defaultTheme="dark" enableSystem={false} disableTransitionOnChange>
      <QueryClientProvider client={qc}>
        <TooltipProvider>{children}</TooltipProvider>
        <Toaster position="bottom-right" />
      </QueryClientProvider>
    </ThemeProvider>
  );
}
