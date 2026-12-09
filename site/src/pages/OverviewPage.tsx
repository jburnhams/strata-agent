import * as React from "react";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router";
import { Metric, MetricStrip, PipelineDiagram, Status, type PipelineStage, type PipelineStep } from "strata-react";
import { AGENT_DESIGN_URL, REPO_URL, SNAPSHOT_DATE, VOICE_PROSE } from "../content/siteData";

const STAGE_NOTES: Record<string, string> = {
  trigger:
    "Work enters through the CLI, HTTP API, or the PR poller (deduplicated on repo, PR number, and head SHA, waiting for rapid pushes to settle).",
  engine:
    "Keel Core drives a nine-state resumable turn machine (including waiting_tool and budget_exhausted). Synchronous steps hold a database lease rather than a row lock; normal/low runs park for Claude Message Batches.",
  gates:
    "Python enforces ToolGroup grants, argument pinning, MCP tool-list SHA-256 snapshots, shared parent+child spend budgets, and pre-completion gates.",
  models:
    "strata-models owns local GPU VRAM, cloud API keys, spend ledgers, routing, and batching. strata-agent never holds provider keys or manages VRAM.",
  evals:
    "Outcomes feed back into merged-PR back-tests, ReviewBench imports, ReportProblem triage, and Retrospect A/B tests.",
};

const PLATFORM_STEPS: PipelineStep[] = [
  {
    id: "trigger",
    label: "Workloads & Triggers",
    subtitle: "PR poller · Vectorise · Redraw",
    edgeLabel: "RunSpec",
  },
  {
    id: "engine",
    label: "Keel Core Engine",
    subtitle: "Resumable turns · DB leases",
    status: { label: "15/23 features", tone: "info" },
    edgeLabel: "tool / model step",
  },
  {
    id: "gates",
    label: "Structural Gates",
    subtitle: "Budgets · Snapshots · Complete",
    status: { label: "Python-enforced", tone: "success" },
    edgeLabel: "API / batch",
  },
  {
    id: "models",
    label: "strata-models",
    subtitle: "VRAM · Keys · Routing · Batches",
    edgeLabel: "traces",
  },
  {
    id: "evals",
    label: "Evals & Feedback",
    subtitle: "Back-tests · ReviewBench · Retrospect",
  },
];

export function OverviewPage() {
  const [selectedStage, setSelectedStage] = React.useState<string>("engine");

  const handleSelect = (stage: PipelineStage) => {
    setSelectedStage(stage.id);
  };

  return (
    <div className="space-y-10">
      <section className="space-y-5">
        <div className="flex flex-wrap items-center gap-2">
          <Status tone="info">Keel Core</Status>
          <Status tone="neutral">Evals-led</Status>
          <Status tone="warning">Agentic-coded</Status>
        </div>

        <div className="max-w-3xl space-y-3">
          <h1 className="type-title text-foreground">
            A local-first agent platform built on structural gates and evaluations.
          </h1>
          <div className="space-y-2.5 type-body text-muted-foreground">
            {VOICE_PROSE.overview.map((paragraph, idx) => (
              <p key={idx}>{paragraph}</p>
            ))}
          </div>
        </div>

        <div className="rounded-surface border border-border bg-card p-4 sm:p-5 space-y-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h2 className="type-heading text-foreground">How the platform fits together</h2>
              <p className="type-caption text-muted-foreground">
                Select a stage to inspect the boundary between strata-agent and strata-models.
              </p>
            </div>
            <Link
              to="/architecture"
              className="inline-flex items-center gap-1 type-caption font-medium text-primary hover:underline"
            >
              Architecture details
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>

          <PipelineDiagram
            steps={PLATFORM_STEPS}
            selectedId={selectedStage}
            onSelect={handleSelect}
            label="strata-agent platform flow"
          />

          <p className="rounded-control border border-border bg-surface-sunken px-3.5 py-2.5 type-body-sm text-foreground">
            {STAGE_NOTES[selectedStage] ?? STAGE_NOTES.engine}
          </p>
        </div>
      </section>

      <section aria-label="Recorded snapshot figures" className="space-y-2">
        <MetricStrip label="Recorded snapshot figures">
          <Metric label="Keel features" value="15 / 23" note="5 prototypes, 3 not started" />
          <Metric label="Review v2 precision*" value="88%" note="28/32 blind, in-sample (n=20 PRs)" />
          <Metric label="Engraving mean IoU*" value="0.9496" note="4 scans, $0.0101 total (Haiku)" />
          <Metric label="PR reviewer shell" value="None" note="Confined reads + unshare -rn checks" />
        </MetricStrip>
        <p className="type-caption text-muted-foreground">
          *Snapshot figures from recorded evaluations as of {SNAPSHOT_DATE}, not live counters. See{" "}
          <Link to="/evals" className="text-primary hover:underline">
            Evals
          </Link>{" "}
          for sample sizes and open caveats.
        </p>
      </section>

      <section className="space-y-3">
        <h2 className="type-heading text-foreground">Three recorded evaluation findings</h2>
        <div className="grid gap-4 md:grid-cols-3">
          <article className="flex flex-col justify-between rounded-surface border border-border bg-card p-4">
            <div className="space-y-2">
              <Status tone="info">In-sample gain</Status>
              <h3 className="type-label text-foreground">
                Review prompt v2 raised blind precision from 73% to 88%, with recall unchanged.
              </h3>
              <p className="type-caption text-muted-foreground">
                On 20 merged PRs (149 consensus-wanted comments), adding checks for callee signatures, value flow,
                error-path state, and tests that cannot fail moved precision from 19/26 to 28/32. Held-out confirmation
                and repeat variance are still open.
              </p>
            </div>
            <div className="mt-3 flex items-center justify-between border-t border-border pt-2.5">
              <a
                href={`${REPO_URL}/blob/main/docs/review-prompt-changes.md`}
                target="_blank"
                rel="noreferrer"
                className="type-caption font-mono text-muted-foreground hover:text-foreground"
              >
                review-prompt-changes.md
              </a>
              <Link to="/evals" className="type-caption font-medium text-primary hover:underline">
                Evals →
              </Link>
            </div>
          </article>

          <article className="flex flex-col justify-between rounded-surface border border-border bg-card p-4">
            <div className="space-y-2">
              <Status tone="warning">Negative result</Status>
              <h3 className="type-label text-foreground">
                Adding &ldquo;only if / skip&rdquo; caveats to Retrospect dropped signal recall from 2/2 to 0/2.
              </h3>
              <p className="type-caption text-muted-foreground">
                Across both Claude Haiku and Gemini Flash Lite (12 calls), cautious wording suppressed real learnings
                while the simpler V0 prompt scored 4/4 (2/2 capture, 2/2 routine skip). V0 was kept unchanged.
              </p>
            </div>
            <div className="mt-3 flex items-center justify-between border-t border-border pt-2.5">
              <a
                href={`${REPO_URL}/blob/main/docs/progress.md`}
                target="_blank"
                rel="noreferrer"
                className="type-caption font-mono text-muted-foreground hover:text-foreground"
              >
                progress.md
              </a>
              <Link to="/evals" className="type-caption font-medium text-primary hover:underline">
                Evals →
              </Link>
            </div>
          </article>

          <article className="flex flex-col justify-between rounded-surface border border-border bg-card p-4">
            <div className="space-y-2">
              <Status tone="success">Harness iteration</Status>
              <h3 className="type-label text-foreground">
                Ranking improvable regions and batching tools lifted engraving IoU while cutting cost.
              </h3>
              <p className="type-caption text-muted-foreground">
                On four 19th-century wood engravings, exposing per-region IoU gaps lifted mean IoU from 0.9459 to
                0.9496, cut turns by 19% (16 → 13), and reduced total cost by 13% ($0.0116 → $0.0101).
              </p>
            </div>
            <div className="mt-3 flex items-center justify-between border-t border-border pt-2.5">
              <a
                href={AGENT_DESIGN_URL}
                target="_blank"
                rel="noreferrer"
                className="type-caption font-mono text-muted-foreground hover:text-foreground"
              >
                agent-design
              </a>
              <Link to="/review" className="type-caption font-medium text-primary hover:underline">
                Code Review →
              </Link>
            </div>
          </article>
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">GitHub pull-request review</h2>
          <p className="type-body-sm text-muted-foreground">
            Three-stage pipeline bound to an exact head SHA, with no shell tool, confined checkout reads, a completion
            gate, outbound text rewrites, and ReviewBench integration.
          </p>
          <Link to="/review" className="inline-flex items-center gap-1 type-caption font-medium text-primary hover:underline">
            Read the review pipeline design
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>

        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">Built with agentic coding</h2>
          <p className="type-body-sm text-muted-foreground">
            The backend, React UI, tests, migrations, and docs are largely written by coding agents working against
            explicit specs, strict static checks, hermetic tests, and human review.
          </p>
          <Link to="/process" className="inline-flex items-center gap-1 type-caption font-medium text-primary hover:underline">
            Read how the repo is built
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>
      </section>
    </div>
  );
}
