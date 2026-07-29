"use client";

import { useTheme } from "next-themes";
import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";
import { Button } from "@/components/ui/button";

/**
 * §2.1's theme pair. Dark is primary — status legibility and the audience — and the daylight
 * variant is designed alongside it, not a naive inversion.
 */
export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  // the server has no way to know the stored preference, so render the button only once the
  // client knows which state it is in — otherwise the icon flips after hydration
  useEffect(() => setMounted(true), []);

  const dark = resolvedTheme !== "light";
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label={dark ? "Switch to the daylight theme" : "Switch to the night theme"}
      onClick={() => setTheme(dark ? "light" : "dark")}
    >
      {mounted ? dark ? <Sun /> : <Moon /> : <span className="size-3.5" />}
    </Button>
  );
}
