import * as React from "react";

/** Labels in the records are snake_case keys; show them as words. */
export function words(key: string): string {
  return key.replace(/_/g, " ");
}

/** The records use Markdown code ticks; the page shows plain words. */
export function plain(text: string): string {
  return text.replace(/`/g, "");
}

export type Unit = "percent" | "usd" | "plain";

/** Pick how to show a metric from its unit text and values (the records say the unit in words). */
export function unitOf(unit: string | undefined, values: number[]): Unit {
  const u = (unit ?? "").toLowerCase();
  if (u.includes("usd")) return "usd";
  if (/(share|proportion|fraction)/.test(u) && values.every((v) => Math.abs(v) <= 1)) return "percent";
  return "plain";
}

export function fmt(value: number, unit: Unit): string {
  if (unit === "percent") return `${(value * 100).toFixed(1)}%`;
  if (unit === "usd") return `$${value < 0.1 ? value.toFixed(4) : value.toFixed(2)}`;
  if (Number.isInteger(value)) return String(value);
  return Math.abs(value) < 10 ? value.toFixed(3).replace(/0+$/, "").replace(/\.$/, "") : value.toFixed(1);
}

export type Bar = { label: string; value: number; note?: string };

/** Horizontal bars from zero; negative values are drawn in the warning colour. Pure CSS, no chart library. */
export function BarList({
  items,
  unit = "plain",
  max,
  caption,
}: {
  items: Bar[];
  unit?: Unit;
  max?: number;
  caption?: string;
}) {
  const top = max ?? Math.max(...items.map((i) => Math.abs(i.value)), 1e-9);
  return (
    <figure className="space-y-1.5">
      {caption ? <figcaption className="type-caption text-muted-foreground">{caption}</figcaption> : null}
      <ul className="space-y-1">
        {items.map((item) => (
          <li key={item.label} className="grid grid-cols-[minmax(0,12rem)_1fr_auto] items-center gap-2 sm:grid-cols-[minmax(0,16rem)_1fr_auto]">
            <span className="truncate type-caption text-foreground" title={item.label}>
              {item.label}
            </span>
            <span className="h-2.5 rounded-full bg-surface-sunken" aria-hidden="true">
              <span
                className={`block h-full rounded-full ${item.value < 0 ? "bg-warning" : "bg-primary"}`}
                style={{ width: `${Math.max(1, Math.min(100, (Math.abs(item.value) / top) * 100))}%` }}
              />
            </span>
            <span className="whitespace-nowrap text-right font-mono type-caption tabular-nums text-foreground">
              {fmt(item.value, unit)}
              {item.note ? <span className="text-muted-foreground"> {item.note}</span> : null}
            </span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

type Cell = string | number | boolean | null;

/** A table from either a list of row objects or `{columns, rows}`, as the records write them. */
export function RecordTable({ table }: { table: unknown }) {
  let columns: string[] = [];
  let rows: Cell[][] = [];
  if (Array.isArray(table)) {
    const objects = table as Record<string, Cell>[];
    columns = Array.from(new Set(objects.flatMap((o) => Object.keys(o))));
    rows = objects.map((o) => columns.map((c) => o[c] ?? null));
  } else if (table && typeof table === "object" && "columns" in table && "rows" in table) {
    const t = table as { columns: string[]; rows: Cell[][] };
    columns = t.columns;
    rows = t.rows;
  } else {
    return null;
  }
  return (
    <div className="overflow-x-auto rounded-control border border-border">
      <table className="w-full border-collapse text-left">
        <thead>
          <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
            {columns.map((c) => (
              <th key={c} className="whitespace-nowrap px-3 py-1.5 font-medium">
                {words(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border type-caption">
          {rows.map((row, i) => (
            <tr key={i}>
              {row.map((cell, j) => (
                <td key={j} className="whitespace-nowrap px-3 py-1.5 font-mono tabular-nums text-foreground">
                  {cell === null ? "–" : String(cell)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Section({ children }: { children: React.ReactNode }) {
  return <section className="space-y-3">{children}</section>;
}
