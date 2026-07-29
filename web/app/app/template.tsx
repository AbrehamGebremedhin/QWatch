"use client";

import { motion } from "motion/react";

/**
 * §3 route change. A template re-mounts on every navigation within /app, which is exactly the
 * hook a directional crossfade needs — and one place to own it beats each page animating itself.
 *
 * This is the fallback §3 names, not the shared-element morph: View Transitions are still
 * experimental in the pinned Next (see §13), and an intercepting-route overlay would mean
 * /app/runs/[id] has to work as both a modal and a page for the sake of one animation.
 * `motion` reads prefers-reduced-motion itself, so a reduced-motion visitor gets no movement.
 */
export default function AppTemplate({ children }: { children: React.ReactNode }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.22, ease: "easeOut" }}
      className="flex min-h-full flex-1 flex-col"
    >
      {children}
    </motion.div>
  );
}
