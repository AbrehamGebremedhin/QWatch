"use client";

import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp } from "lucide-react";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

// §6 StatusTable — dense, sortable, tabular figures, hairline rules instead of cards.
// Column headers are display face (§2.2: mono headers eat the horizontal budget dense data needs).

const HEADER_TYPE =
  "h-8 font-display text-[11px] font-medium tracking-[0.1em] uppercase text-bone-dim";

export type Column<T> = {
  key: string;
  header: string;
  cell: (row: T) => React.ReactNode;
  /** omit to make the column unsortable */
  sort?: (a: T, b: T) => number;
  className?: string;
  headerClassName?: string;
};

export function StatusTable<T>({
  columns,
  rows,
  rowKey,
  onRowClick,
  loading,
  empty,
  defaultSort,
  skeletonRows = 5,
}: {
  columns: Column<T>[];
  rows: T[] | undefined;
  rowKey: (row: T) => string;
  onRowClick?: (row: T) => void;
  loading?: boolean;
  empty?: React.ReactNode;
  defaultSort?: { key: string; dir: "asc" | "desc" };
  skeletonRows?: number;
}) {
  const [sort, setSort] = useState(defaultSort ?? null);

  const sorted = useMemo(() => {
    if (!rows) return rows;
    const col = sort && columns.find((c) => c.key === sort.key);
    if (!col?.sort) return rows;
    const cmp = col.sort;
    return [...rows].sort((a, b) => (sort!.dir === "asc" ? cmp(a, b) : cmp(b, a)));
  }, [rows, sort, columns]);

  // §3 loading-states: skeletons in the row shape, never a blank frame
  if (loading) {
    return (
      <div className="divide-y divide-hairline">
        {Array.from({ length: skeletonRows }).map((_, i) => (
          <div key={i} className="flex h-9 items-center gap-4 px-2">
            <Skeleton className="h-3 w-40" />
            <Skeleton className="h-3 w-20" />
            <Skeleton className="ml-auto h-3 w-16" />
          </div>
        ))}
      </div>
    );
  }

  if (!sorted?.length) return <>{empty}</>;

  return (
    <Table>
      <TableHeader>
        <TableRow className="border-hairline hover:bg-transparent">
          {columns.map((c) => {
            const active = sort?.key === c.key;
            return (
              <TableHead
                key={c.key}
                aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : "none"}
                // deliberately NOT c.className: a data column's `font-mono` would leak into the
                // header, and §2.2 puts headers in the display face
                className={cn(HEADER_TYPE, c.headerClassName)}
              >
                {c.sort ? (
                  <button
                    type="button"
                    className={cn(HEADER_TYPE, "inline-flex items-center gap-1 hover:text-bone")}
                    onClick={() =>
                      setSort((s) =>
                        s?.key === c.key
                          ? { key: c.key, dir: s.dir === "asc" ? "desc" : "asc" }
                          : { key: c.key, dir: "desc" },
                      )
                    }
                  >
                    {c.header}
                    {active &&
                      (sort!.dir === "asc" ? (
                        <ArrowUp className="size-3" />
                      ) : (
                        <ArrowDown className="size-3" />
                      ))}
                  </button>
                ) : (
                  c.header
                )}
              </TableHead>
            );
          })}
        </TableRow>
      </TableHeader>
      <TableBody>
        {sorted.map((row) => (
          <TableRow
            key={rowKey(row)}
            onClick={onRowClick ? () => onRowClick(row) : undefined}
            tabIndex={onRowClick ? 0 : undefined}
            onKeyDown={
              onRowClick
                ? (e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      onRowClick(row);
                    }
                  }
                : undefined
            }
            className={cn(
              "border-hairline hover:bg-ink-raised",
              onRowClick && "cursor-pointer",
            )}
          >
            {columns.map((c) => (
              <TableCell key={c.key} className={cn("h-9 py-0", c.className)}>
                {c.cell(row)}
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
