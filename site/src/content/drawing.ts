import data from "./drawing.generated.json";

export type ArmRow = {
  group: "sandbox" | "specialist" | "start" | "judge";
  label: string;
  note: string;
  runs: number;
  left_out: number;
  met: number;
  fidelity: number | null;
  quality: number | null;
  steps: number;
  list_cost: number;
  seconds: number;
};

export type ScorerWord = { score: number; part: string; flaw: string };

export type GalleryEntry = {
  image: string;
  brief: string;
  brief_id: string;
  tier: number;
  arm: string;
  fidelity: number | null;
  steps: number | null;
  seconds: number | null;
  scorer: ScorerWord[];
};

export type GalleryCase = { id: string; title: string; blurb: string; entries: GalleryEntry[] };

export type SearchCombo = {
  author: string;
  judge: string;
  scorer: string;
  n: number;
  fidelity: number;
  cost_per_run: number;
  value: number;
};

export const DRAWING = data as unknown as {
  arms: ArmRow[];
  model_search: SearchCombo[];
  gallery: GalleryCase[];
};
