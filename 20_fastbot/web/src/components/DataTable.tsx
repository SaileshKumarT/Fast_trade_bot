import { Fragment, type ReactNode, useMemo, useRef, useState } from "react";

export interface Column<T> {
  key: string;
  label: string;
  render: (row: T) => ReactNode;
  /** Sort key; columns without one are not sortable. */
  sort?: (row: T) => number | string | null;
  align?: "r";
  title?: string;
}

/** Sortable, sticky-header table. New rows (by `rowKey`) get a brief highlight after the first render. */
export function DataTable<T>({ rows, columns, rowKey, initialSort, expand, footer, empty, label }: {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  initialSort?: { key: string; dir: 1 | -1 };
  expand?: (row: T) => ReactNode;
  footer?: ReactNode;
  empty: ReactNode;
  label: string;
}) {
  const [sort, setSort] = useState(initialSort ?? null);
  const [open, setOpen] = useState<string | null>(null);
  const seen = useRef<Set<string> | null>(null);

  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = columns.find((c) => c.key === sort.key);
    if (!col?.sort) return rows;
    const get = col.sort;
    return [...rows].sort((a, b) => {
      const x = get(a), y = get(b);
      if (x === y) return 0;
      if (x === null) return 1; // nulls last in both directions
      if (y === null) return -1;
      return (x < y ? -1 : 1) * sort.dir;
    });
  }, [rows, columns, sort]);

  const fresh = new Set<string>();
  const counts = new Map<string, number>();
  const keys = sorted.map((r) => {
    const k = rowKey(r);
    const n = counts.get(k) ?? 0;
    counts.set(k, n + 1);
    return n ? `${k}#${n}` : k; // identical rows (same event twice in one second) still get unique keys
  });
  if (seen.current) for (const k of keys) if (!seen.current.has(k)) fresh.add(k);
  seen.current = new Set([...(seen.current ?? []), ...keys]);

  if (!rows.length) return <div className="no-rows">{empty}</div>;

  return (
    <table className="grid" aria-label={label}>
      <thead>
        <tr>
          {columns.map((c) => {
            const active = sort?.key === c.key;
            return (
              <th
                key={c.key}
                className={`${c.align === "r" ? "r" : ""} ${c.sort ? "sortable" : ""}`}
                title={c.title}
                aria-sort={active ? (sort!.dir === 1 ? "ascending" : "descending") : undefined}
                onClick={c.sort ? () => setSort(active ? { key: c.key, dir: sort!.dir === 1 ? -1 : 1 } : { key: c.key, dir: -1 }) : undefined}
              >
                {c.label}
                {active ? <span className="arrow">{sort!.dir === 1 ? "▲" : "▼"}</span> : null}
              </th>
            );
          })}
        </tr>
      </thead>
      <tbody>
        {sorted.map((r, i) => {
          const k = keys[i]!;
          const isOpen = open === k;
          return (
            <Fragment key={k}>
              <tr
                className={`${fresh.has(k) ? "new" : ""} ${expand ? "clickable" : ""}`}
                onClick={expand ? () => setOpen(isOpen ? null : k) : undefined}
                aria-expanded={expand ? isOpen : undefined}
              >
                {columns.map((c) => (
                  <td key={c.key} className={c.align === "r" ? "r" : undefined}>{c.render(r)}</td>
                ))}
              </tr>
              {expand && isOpen ? (
                <tr>
                  <td colSpan={columns.length}>{expand(r)}</td>
                </tr>
              ) : null}
            </Fragment>
          );
        })}
      </tbody>
      {footer ? <tfoot>{footer}</tfoot> : null}
    </table>
  );
}
