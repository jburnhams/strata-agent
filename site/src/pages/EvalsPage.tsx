import { Status } from "strata-react";
import { HARNESS_TRIALS, REPO_URL, REVIEW_EVAL_RUNS, VOICE_PROSE } from "../content/siteData";

const OUTCOME_BADGE: Record<"improved" | "negative" | "capability", { label: string; tone: "success" | "warning" | "info" }> = {
  improved: { label: "Improved", tone: "success" },
  negative: { label: "Negative result", tone: "warning" },
  capability: { label: "Capability added", tone: "info" },
};

export function EvalsPage() {
  return (
    <div className="space-y-10">
      <section className="max-w-3xl space-y-3">
        <Status tone="info">Evals-led engineering</Status>
        <h1 className="type-title text-foreground">Evaluations, back-tests, and negative results</h1>
        <div className="space-y-3 type-body text-muted-foreground">
          {VOICE_PROSE.evals.map((paragraph, idx) => (
            <p key={idx}>{paragraph}</p>
          ))}
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <h2 className="type-heading text-foreground">PR review back-test: prompt v1 vs v2</h2>
            <p className="type-caption text-muted-foreground">
              20 merged PRs (192 inline comments; 149 consensus-wanted by ≥2 of 3 judges across Claude &amp; Gemini).
              Source:{" "}
              <a
                href={`${REPO_URL}/blob/main/docs/review-prompt-changes.md`}
                target="_blank"
                rel="noreferrer"
                className="text-primary hover:underline"
              >
                docs/review-prompt-changes.md
              </a>
              .
            </p>
          </div>
          <Status tone="warning">In-sample · single run</Status>
        </div>

        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Run</th>
                <th className="px-4 py-2.5 font-medium">Reviewer</th>
                <th className="px-4 py-2.5 font-medium">Prompt</th>
                <th className="px-4 py-2.5 font-medium">Blind</th>
                <th className="px-4 py-2.5 font-medium">Findings</th>
                <th className="px-4 py-2.5 font-medium">Precision</th>
                <th className="px-4 py-2.5 font-medium">Recall (3 lines)</th>
                <th className="px-4 py-2.5 font-medium">Recall (10 lines)</th>
                <th className="px-4 py-2.5 font-medium">Note</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {REVIEW_EVAL_RUNS.map((row) => (
                <tr key={row.run} className={row.blind ? "bg-card" : "bg-surface-sunken/40"}>
                  <td className="whitespace-nowrap px-4 py-2.5 font-mono type-caption text-foreground">{row.run}</td>
                  <td className="px-4 py-2.5 text-foreground">{row.reviewer}</td>
                  <td className="whitespace-nowrap px-4 py-2.5 font-mono type-caption text-foreground">{row.prompt}</td>
                  <td className="whitespace-nowrap px-4 py-2.5">
                    <Status tone={row.blind ? "success" : "neutral"}>{row.blind ? "Yes" : "No"}</Status>
                  </td>
                  <td className="px-4 py-2.5 font-mono tabular-nums text-foreground">{row.findings}</td>
                  <td className="whitespace-nowrap px-4 py-2.5 font-mono tabular-nums text-foreground">
                    {row.precisionPct}% ({row.precisionCount})
                  </td>
                  <td className="whitespace-nowrap px-4 py-2.5 font-mono tabular-nums text-muted-foreground">
                    {row.recall3Pct}% ({row.recall3Count})
                  </td>
                  <td className="whitespace-nowrap px-4 py-2.5 font-mono tabular-nums text-muted-foreground">
                    {row.recall10Label}
                  </td>
                  <td className="px-4 py-2.5 type-caption text-muted-foreground">{row.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="rounded-surface border border-border bg-surface-sunken p-4 space-y-1.5 type-caption text-muted-foreground">
          <p className="font-medium text-foreground">Recorded caveats and open work</p>
          <ul className="list-disc pl-5 space-y-1">
            <li>Runs 1–3 were not blind (existing PR comments were visible) and are kept only for comparison.</li>
            <li>v2 was written after reading misses on the same 20 PRs, so 88% is an in-sample figure until confirmed on the held-out split.</li>
            <li>Single run per configuration; repeat runs to measure variance are still open.</li>
            <li>Judges and reviewers share the same two providers, so provider-style preference cannot be ruled out.</li>
          </ul>
        </div>
      </section>

      <section className="rounded-surface border border-border bg-card p-4 sm:p-5 space-y-2">
        <h2 className="type-heading text-foreground">External benchmarking: ReviewBench</h2>
        <p className="type-body-sm text-muted-foreground">
          <code className="font-mono text-foreground">strata-agent review bench</code> executes the production review
          pipeline against ReviewBench tasks using the upstream contract (<code className="font-mono">RB_PR_JSON</code>,{" "}
          <code className="font-mono">RB_REPO</code>, <code className="font-mono">RB_OUT</code>) with unmodified
          upstream judging and scoring. <code className="font-mono text-foreground">review bench-import</code> loads
          judged folders into the database for the web UI&apos;s Benchmark screen, storing and displaying the judge
          model, PR-set hash, and golden hash so readers can identify comparable runs (compare runs only when the judge
          model and both hashes match).
        </p>
      </section>

      <section className="space-y-4">
        <div>
          <h2 className="type-heading text-foreground">Vectorisation &amp; harness trial log</h2>
          <p className="type-caption text-muted-foreground">
            Selected live trials from{" "}
            <a
              href={`${REPO_URL}/blob/main/docs/progress.md`}
              target="_blank"
              rel="noreferrer"
              className="text-primary hover:underline"
            >
              docs/progress.md
            </a>{" "}
            showing how measurements shaped tools, prompts, and memory loops.
          </p>
        </div>

        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Trial</th>
                <th className="px-4 py-2.5 font-medium">Outcome</th>
                <th className="px-4 py-2.5 font-medium">What changed</th>
                <th className="px-4 py-2.5 font-medium">Measured result</th>
                <th className="px-4 py-2.5 font-medium">Scope / caveat</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {HARNESS_TRIALS.map((row) => {
                const badge = OUTCOME_BADGE[row.outcome];
                return (
                  <tr key={row.trial}>
                    <td className="px-4 py-2.5 font-medium text-foreground">{row.trial}</td>
                    <td className="whitespace-nowrap px-4 py-2.5">
                      <Status tone={badge.tone}>{badge.label}</Status>
                    </td>
                    <td className="px-4 py-2.5 text-muted-foreground">{row.change}</td>
                    <td className="px-4 py-2.5 text-foreground">{row.measured}</td>
                    <td className="px-4 py-2.5 type-caption text-muted-foreground">{row.caveat}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
