import * as React from "react";
import { PipelineDiagram, Status, type PipelineStage, type PipelineStep } from "strata-react";
import { REPO_URL, REVIEW_TOOLS, VOICE_PROSE } from "../content/siteData";

const REVIEW_STAGE_NOTES: Record<string, string> = {
  context:
    "Deterministic Python stage: reads PR metadata, performs a blobless fetch of the exact head SHA (verified via git rev-parse), computes the merge-base diff (numbered or unified, eliding generated/oversized files), gathers prior reviews and threads, and wraps untrusted PR text in per-run nonced <external> delimiters.",
  review:
    "Model stage: inspects the checkout with confined read-only tools (ReadFile, Grep, ListFiles, FileDiff) and owner-configured RunCheck commands. No Bash tool. Ends only through Complete(findings) once every finding passes the completion gate.",
  post:
    "Deterministic Python stage: re-reads the PR and posts nothing if the head SHA moved. Suppresses repeats (including bot comments), low-confidence non-blockers, and anything past the comment limit (15 by default). Rewrites outbound text (mentions, closing keywords, CI directives, slash commands, disclosure) and posts one COMMENT review.",
};

const REVIEW_STEPS: PipelineStep[] = [
  {
    id: "context",
    label: "1. Context",
    subtitle: "Exact head SHA · merge-base diff",
    status: { label: "Deterministic", tone: "neutral" },
    edgeLabel: "nonced envelope",
  },
  {
    id: "review",
    label: "2. Review",
    subtitle: "Confined tools · completion gate",
    status: { label: "Model stage", tone: "info" },
    edgeLabel: "anchored findings",
  },
  {
    id: "post",
    label: "3. Post",
    subtitle: "Head check · outbound rewrite",
    status: { label: "Deterministic", tone: "success" },
  },
];

export function ReviewPage() {
  const [selectedStage, setSelectedStage] = React.useState<string>("review");

  const handleSelect = (stage: PipelineStage) => {
    setSelectedStage(stage.id);
  };

  return (
    <div className="space-y-8">
      <section className="max-w-3xl space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Status tone="info">strata-agent review</Status>
          <Status tone="success">No Bash / shell tool</Status>
        </div>
        <h1 className="type-title text-foreground">GitHub pull-request code review</h1>
        <div className="space-y-3 type-body text-muted-foreground">
          {VOICE_PROSE.review.map((paragraph, idx) => (
            <p key={idx}>{paragraph}</p>
          ))}
        </div>
      </section>

      <section className="rounded-surface border border-border bg-card p-4 sm:p-5 space-y-4">
        <div>
          <h2 className="type-heading text-foreground">Three-stage review pipeline</h2>
          <p className="type-caption text-muted-foreground">
            One pipeline run is bound to one (repo, PR, head_sha) key. Select a stage for details.
          </p>
        </div>

        <PipelineDiagram
          steps={REVIEW_STEPS}
          selectedId={selectedStage}
          onSelect={handleSelect}
          label="GitHub pull-request review pipeline"
        />

        <p className="rounded-control border border-border bg-surface-sunken px-3.5 py-2.5 type-body-sm text-foreground">
          {REVIEW_STAGE_NOTES[selectedStage] ?? REVIEW_STAGE_NOTES.review}
        </p>
      </section>

      <section className="space-y-3">
        <div>
          <h2 className="type-heading text-foreground">Tool surface and structural boundaries</h2>
          <p className="type-caption text-muted-foreground">
            Defined in{" "}
            <a
              href={`${REPO_URL}/blob/main/src/strataagent/review/tools.py`}
              target="_blank"
              rel="noreferrer"
              className="text-primary hover:underline"
            >
              src/strataagent/review/tools.py
            </a>{" "}
            and documented in{" "}
            <a
              href={`${REPO_URL}/blob/main/docs/review.md`}
              target="_blank"
              rel="noreferrer"
              className="text-primary hover:underline"
            >
              docs/review.md
            </a>
            .
          </p>
        </div>

        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Tool</th>
                <th className="px-4 py-2.5 font-medium">Purpose</th>
                <th className="px-4 py-2.5 font-medium">Enforced boundary</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {REVIEW_TOOLS.map((row) => (
                <tr key={row.tool}>
                  <td className="whitespace-nowrap px-4 py-2.5 font-mono type-caption text-foreground">{row.tool}</td>
                  <td className="px-4 py-2.5 text-foreground">{row.purpose}</td>
                  <td className="px-4 py-2.5 text-muted-foreground">{row.boundary}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">CLI workflow</h2>
          <pre className="overflow-x-auto rounded-control border border-border bg-surface-sunken p-3 font-mono type-caption text-foreground">
{`export GITHUB_TOKEN=...
./strata-agent set review_repos octo/app,octo/lib
./strata-agent review run octo/app#12 --dry-run
./strata-agent review poll --post --max 5
./strata-agent review list`}
          </pre>
        </div>

        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">What is not built yet</h2>
          <ul className="space-y-1.5 type-body-sm text-muted-foreground list-disc pl-5">
            <li>Second-model validator for findings and specialist aggregation</li>
            <li>Webhook triggers (currently polls on a timer and waits for pushes to settle)</li>
            <li>Full sandbox isolation for RunCheck beyond unshare -rn and scratch copies</li>
            <li>Interdiff re-review sessions and automated fix stage</li>
          </ul>
        </div>
      </section>
    </div>
  );
}
