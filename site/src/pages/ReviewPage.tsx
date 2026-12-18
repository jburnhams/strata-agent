import * as React from "react";
import { Link } from "react-router";
import { Metric, MetricStrip, PipelineDiagram, Status, type PipelineStage, type PipelineStep } from "strata-react";
import { BarList } from "../components/charts";
import { EvalCard } from "../components/EvalCard";
import { evalById } from "../content/evals";
import { REPO_URL, REVIEW_DATA, REVIEW_TOOLS, VOICE_PROSE } from "../content/siteData";

function recallOf(id: string, metric = "recall") {
  const values = evalById(id).results.find((r) => r.metric === metric)?.values ?? {};
  return Object.entries(values).map(([label, value]) => ({ label: label.replace(/_/g, " "), value }));
}

const EVIDENCE = [
  "EVAL-REVIEWBENCH-PROMPT-V3",
  "EVAL-REVIEWBENCH-READ-LESS",
  "EVAL-REVIEWBENCH-PASSES",
  "EVAL-REVIEWBENCH-LARGE-PR",
  "EVAL-REVIEWBENCH-FREE-GROUP",
  "EVAL-REVIEWBENCH-RESUME",
  "EVAL-REVIEW-SANDBOX-AND-TOOLS",
  "EVAL-REVIEW-ROUTER-REPLAYS",
  "EVAL-REVIEW-HINTS-AND-REPEATS",
];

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

      <section className="space-y-4">
        <div className="max-w-3xl space-y-2">
          <h2 className="type-heading text-foreground">What changed after the first version</h2>
          <p className="type-body-sm text-muted-foreground">
            Each item below was a hypothesis tried on ReviewBench or on replays of real pull requests first. The evidence section
            after it has the numbers; the <Link to="/evals" className="text-primary hover:underline">Evals page</Link> lists every
            outcome, including the changes that did not work.
          </p>
        </div>
        <div className="grid gap-4 md:grid-cols-2">
          {[
            ["Normal and extended profiles", "Normal is one pass and at most 15 comments, the product. Extended is two pooled passes with no comment limit, chosen for recall over cost and used by the benchmark for now. The limit was raised from 10 to 15 on the measurements."],
            ["Large pull requests are split", "A pull request over 1,500 changed lines or 40 files used to be skipped. Its diff is now cut into contiguous groups of about 60,000 characters (at most 8), one reviewer for each, with no comment limit on the split, because a limit of 10 erased the gain."],
            ["Updated pull requests resume", "A push to a reviewed pull request continues the earlier review: its findings carry over, a push mid-review cuts the review and the next one reads only what was unread, and a large update splits by group. Measured at about a fifth of the turns of a fresh review."],
            ["Options drawn per pull request", "A setting can hold alternatives (model, tool shares, context handling), each drawn with equal chance once per pull request by a hash, and recorded with the run. New options are not benchmarked first: they are compared over real reviews, statistically, later."],
            ["Tools from what the reviewer reached for", "A sandbox gave no recall, but reading what it was used for produced batch reads, a glob ListFiles, History (commits, blame, pickaxe), ReadFile by block or at another revision, and richer Grep options, all in the plain toolset."],
            ["Context-aware routing", "Each model has a context limit. A review nearing it compacts, or switches to a larger-context model for the rest, or both, and the method is randomised over real reviews so the methods can be compared. Peak context is predicted from changed lines and files (weakly: R² about 0.1 on 441 reviews)."],
          ].map(([title, text]) => (
            <div key={title} className="rounded-surface border border-border bg-card p-4 space-y-1.5">
              <h3 className="type-label text-foreground">{title}</h3>
              <p className="type-body-sm text-muted-foreground">{text}</p>
            </div>
          ))}
        </div>
      </section>

      <section className="space-y-4">
        <div className="max-w-3xl space-y-2">
          <h2 className="type-heading text-foreground">The evidence</h2>
          <p className="type-body-sm text-muted-foreground">
            ReviewBench scores a review against known defects (recall) and checks what it says is right (precision), judged by a
            model, with one run per pull request per arm and arms paired by pull request. Two runs of the same configuration differ
            by several points (6.5 in one record), so a difference needs to be larger than that to mean anything.
          </p>
        </div>
        <div className="grid gap-5 lg:grid-cols-2">
          <div className="rounded-surface border border-border bg-card p-4">
            <BarList
              caption="Recall on 57 PRs: independent passes and splits"
              unit="percent"
              max={0.6}
              items={recallOf("EVAL-REVIEWBENCH-PASSES")}
            />
          </div>
          <div className="rounded-surface border border-border bg-card p-4">
            <BarList
              caption="Recall on 55 large PRs: how the review is divided"
              unit="percent"
              max={0.6}
              items={recallOf("EVAL-REVIEWBENCH-LARGE-PR").slice(0, 6)}
            />
          </div>
        </div>
        <div className="space-y-3">
          {EVIDENCE.map((id) => (
            <EvalCard key={id} record={evalById(id)} />
          ))}
        </div>
      </section>

      <section className="space-y-3">
        <div className="max-w-3xl">
          <h2 className="type-heading text-foreground">A store of every review, ours and others</h2>
          <p className="type-body-sm text-muted-foreground">
            Real pull requests are the data the experiments above could not afford to keep generating. The review data store holds
            every reviewer&apos;s comments on the owner&apos;s repositories, judged, with features for each pull request: {REVIEW_DATA.prs.toLocaleString()} pull
            requests, {REVIEW_DATA.items.toLocaleString()} review items and {REVIEW_DATA.runs} review runs of strata-agent (as of {REVIEW_DATA.asOf}).
            The router and hint studies were replays over it, and the live comparison of options reads from it.
          </p>
        </div>
        <MetricStrip label="Review data store">
          <Metric label="Pull requests" value={REVIEW_DATA.prs.toLocaleString()} note="in the store" />
          <Metric label="Items" value={REVIEW_DATA.items.toLocaleString()} note="comments, summaries, chatter" />
          <Metric label="Findings" value={REVIEW_DATA.findings.toLocaleString()} note="inline, from six reviewers" />
          <Metric label="strata-agent runs" value={String(REVIEW_DATA.runs)} note="recorded review runs" />
        </MetricStrip>
        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Reviewer</th>
                <th className="px-4 py-2.5 font-medium">Findings</th>
                <th className="px-4 py-2.5 font-medium">Judged valid</th>
                <th className="px-4 py-2.5 font-medium">Thread resolved</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {REVIEW_DATA.byReviewer.map((r) => (
                <tr key={r.reviewer}>
                  <td className="px-4 py-2.5 font-mono type-caption text-foreground">{r.reviewer}</td>
                  <td className="px-4 py-2.5 font-mono tabular-nums text-foreground">{r.findings.toLocaleString()}</td>
                  <td className="px-4 py-2.5 font-mono tabular-nums text-foreground">{r.valid.toLocaleString()}</td>
                  <td className="px-4 py-2.5 font-mono tabular-nums text-muted-foreground">{r.resolved.toLocaleString()}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="max-w-3xl type-caption text-muted-foreground">
          Not a league table. &ldquo;Valid&rdquo; is a model&apos;s label (a judged subset, a different judge than the one that scored
          ReviewBench), &ldquo;resolved&rdquo; depends on how each tool and the owner use threads, the reviewers saw different
          pull requests at different times, and strata-agent ran with several experimental configurations.
        </p>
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
            <li>An automated fix stage</li>
          </ul>
        </div>
      </section>
    </div>
  );
}
