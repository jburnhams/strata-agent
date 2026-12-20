import data from "./evals.generated.json";

/** One evaluation record from agent-design, as `scripts/build_data.py` copies it. */
export type EvalResult = {
  metric: string;
  unit?: string;
  direction?: string;
  values?: Record<string, number>;
  table?: unknown;
  range?: string;
  derived?: string;
};

export type EvalRecord = {
  id: string;
  area: "review" | "drawing" | "vectorisation" | "formats" | "other";
  title: string;
  headline: string;
  status: string;
  maturity: string;
  run_date: string;
  hypothesis: string;
  dataset: string;
  n: number | null;
  split: string;
  model: string;
  arms: string[];
  intervention: string;
  results: EvalResult[];
  failures: string;
  limitations: string[];
  reproducibility: string;
};

export const EVALS = data as EvalRecord[];

export const AREA_LABEL: Record<EvalRecord["area"], string> = {
  review: "Code review",
  drawing: "SVG drawing",
  vectorisation: "Vectorisation & harness",
  formats: "Tool output formats",
  other: "Other",
};

export function evalById(id: string): EvalRecord {
  const found = EVALS.find((e) => e.id === id);
  if (!found) throw new Error(`no evaluation record ${id}`);
  return found;
}
