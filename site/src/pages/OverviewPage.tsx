import * as React from "react";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router";
import { Metric, MetricStrip, PipelineDiagram, Status, type PipelineStage, type PipelineStep } from "strata-react";
import { EVALS } from "../content/evals";
import { FEATURE_COUNTS, SNAPSHOT_DATE, VOICE_PROSE } from "../content/siteData";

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

// A visitor reads the first tile and stops. "0 / 29 fully built" is true under agent-design's strict
// status (implemented = every clause of the accepted design, with a named test) and reads as
// "nothing exists". So the count shown is features with code, the strict count stays in the note
// and on Architecture, and the strip opens with a measured finding.
const WITH_CODE = FEATURE_COUNTS.implemented + FEATURE_COUNTS.partial + FEATURE_COUNTS.prototype;
// An implemented feature still has its core built, so it stays in this figure when it leaves `partial`.
const CORE_BUILT = FEATURE_COUNTS.implemented + FEATURE_COUNTS.partial;

const PLATFORM_STEPS: PipelineStep[] = [
  {
    id: "trigger",
    label: "Workloads & Triggers",
    subtitle: "PR review · Diagrams · Vectorise",
    edgeLabel: "RunSpec",
  },
  {
    id: "engine",
    label: "Keel Core Engine",
    subtitle: "Resumable turns · DB leases",
    status: { label: `${WITH_CODE}/${FEATURE_COUNTS.total} with code`, tone: "info" },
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
          <Metric label="Two review passes*" value="+10.3 pts" note="recall, 57 PRs (41.6% to 52.4%), 1.9x cost" />
          <Metric label="Diagram agent*" value="27 / 30" note="briefs met, strict fidelity 0.855" />
          <Metric label="Designed features with code" value={`${WITH_CODE} / ${FEATURE_COUNTS.total}`} note={`${CORE_BUILT} with the core built, ${FEATURE_COUNTS.prototype} prototypes; ${FEATURE_COUNTS.implemented} yet pass every clause of the design`} />
          <Metric label="Evaluation records" value={String(EVALS.length)} note="all on the Evals page" />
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
        <h2 className="type-heading text-foreground">Recent recorded evaluation findings</h2>
        <div className="grid gap-4 md:grid-cols-3">
          {[
            {
              tone: "success" as const,
              badge: "Adopted",
              title: "A second review pass adds about ten points of recall; a third adds nothing.",
              text: "On 57 PRs in six languages two independent passes took recall from 41.6% to 52.4% (paired +10.3, t 2.76) at 1.9 times the cost. On 55 very large PRs, splitting the diff between reviewers took recall from 27.3% to 47% unless a 10-comment limit was kept, which erased it.",
              to: "/review",
              cta: "Code Review →",
            },
            {
              tone: "warning" as const,
              badge: "Negative result",
              title: "Text-to-SVG specialist models draw a picture, not the diagram the brief asks for.",
              text: "Alone, five specialists scored a mean fidelity of 0.016 to 0.067 on 30 briefs where the author agent scored 0.855. Starting the agent from their drawing, or from a layout sketch, did not beat starting blank.",
              to: "/drawing",
              cta: "SVG drawing →",
            },
            {
              tone: "info" as const,
              badge: "No router",
              title: "No feature set picks a better review configuration per pull request than always using one.",
              text: "On 1,380 replayed PRs, learned policies matched but did not beat fixed extended. A repeat study found that a PR where extended looked better in one run mostly did not stay better in two more (27 of 88).",
              to: "/evals",
              cta: "Evals →",
            },
          ].map((c) => (
            <article key={c.title} className="flex flex-col justify-between rounded-surface border border-border bg-card p-4">
              <div className="space-y-2">
                <Status tone={c.tone}>{c.badge}</Status>
                <h3 className="type-label text-foreground">{c.title}</h3>
                <p className="type-caption text-muted-foreground">{c.text}</p>
              </div>
              <div className="mt-3 flex items-center justify-end border-t border-border pt-2.5">
                <Link to={c.to} className="type-caption font-medium text-primary hover:underline">
                  {c.cta}
                </Link>
              </div>
            </article>
          ))}
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">GitHub pull-request review</h2>
          <p className="type-body-sm text-muted-foreground">
            Three-stage pipeline bound to an exact head SHA, with no shell tool, confined checkout reads, a completion
            gate and outbound text rewrites, tuned against ReviewBench and replays of real pull requests.
          </p>
          <Link to="/review" className="inline-flex items-center gap-1 type-caption font-medium text-primary hover:underline">
            Read the review pipeline design
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>

        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">Drawing SVG from a written brief</h2>
          <p className="type-body-sm text-muted-foreground">
            A coding agent whose code is SVG, checked by code and a second model and scored strictly. Thirty briefs, many
            experiments, and the pictures themselves, good and bad.
          </p>
          <Link to="/drawing" className="inline-flex items-center gap-1 type-caption font-medium text-primary hover:underline">
            See the drawings and the results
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
