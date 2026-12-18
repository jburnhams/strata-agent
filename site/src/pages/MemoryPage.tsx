import { Metric, MetricStrip, Status } from "strata-react";
import { EvalCard } from "../components/EvalCard";
import { evalById } from "../content/evals";
import { MEMORY_DATA as M, HARNESS_TRIALS, REPO_URL } from "../content/siteData";

const TOOLS = [
  ["ReportProblem", "The agent files a structured report when a tool, the harness or the brief stops it doing the work: what happened, what it expected, a workaround, evidence, a priority (blocker or impairment). Reports are triaged by a person."],
  ["Retrospect", "At the end of a run the agent (or a separate one-turn retrospective run) records candidate learnings: category, subject, observation, implication, evidence, confidence. They are stored, never read back automatically."],
  ["RunDigest", "Deterministic friction telemetry on every finished run (tool errors, rollbacks, cache collapses, learnings captured). It exists because a model will not file a problem it does not think is one."],
  ["Promotion and injection", "A person promotes a candidate; a run with inject_promoted_learnings set gets the promoted learnings in its prompt. This is the whole loop: capture, a person decides, reuse."],
];

export function MemoryPage() {
  const trials = HARNESS_TRIALS.filter((t) => /Retrospect|learnings|Agent-reported/i.test(t.trial));
  return (
    <div className="space-y-12">
      <section className="max-w-3xl space-y-3">
        <div className="flex flex-wrap gap-2">
          <Status tone="info">Keel memory loop</Status>
          <Status tone="warning">Small samples</Status>
        </div>
        <h1 className="type-title text-foreground">Memory and retrospectives: what the agent learns from its own runs</h1>
        <div className="space-y-3 type-body text-muted-foreground">
          <p>
            Keel Core lets an agent say what went wrong and what it learned, and lets a person decide what later runs are told. The
            loop has been built since the start of December and tried twice on small fixtures, and has been collecting data on real
            work since. The honest summary: capturing is cheap and works, the one reuse trial is encouraging but tiny, and the part
            that has not kept pace is a person triaging what was captured.
          </p>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="type-heading text-foreground">The pieces</h2>
        <div className="grid gap-4 md:grid-cols-2">
          {TOOLS.map(([title, text]) => (
            <div key={title} className="rounded-surface border border-border bg-card p-4 space-y-1.5">
              <h3 className="type-label text-foreground">{title}</h3>
              <p className="type-body-sm text-muted-foreground">{text}</p>
            </div>
          ))}
        </div>
        <p className="type-caption text-muted-foreground">
          Design: agent-design <code className="font-mono">spec/memory.md</code> (§3b to §3c, build order). Code and screens:{" "}
          <a className="text-primary hover:underline" href={`${REPO_URL}/blob/main/docs/progress.md`} target="_blank" rel="noreferrer">docs/progress.md</a>, 2026-12-01.
        </p>
      </section>

      <section className="max-w-3xl space-y-3">
        <h2 className="type-heading text-foreground">Designed but not built</h2>
        <p className="type-body text-muted-foreground">
          The loop above is the small first proposal. The memory design Keel adopted on 2026-12-03 is much larger, and almost none of it
          exists in code: no memory stores (run, user, team, tool group, global), no note or search tools, no validation, versions or
          moderation queue, no indexed transcripts, and no consolidation run, staged or otherwise. The database has no table for any of
          them. What is built is capture (ReportProblem, Retrospect), an after-run retrospective that files problem reports, and a person
          promoting a learning so a template can inject it. Nothing is written back to a store, and nothing is recalled by search.
        </p>
        <p className="type-caption text-muted-foreground">
          Checked against the code on 2026-12-18; the records are FEAT-MEMORY-STORES and FEAT-MEMORY-CONSOLIDATION (not started) and
          FEAT-RETROSPECTIVE-ANALYSIS (built) in agent-design, shown with every other feature on the Architecture page.
        </p>
      </section>

      <section className="space-y-4">
        <div className="max-w-3xl">
          <h2 className="type-heading text-foreground">What the trials found</h2>
          <p className="type-body-sm text-muted-foreground">
            Three findings, all exploratory. The hypothesis they bear on (learnings recorded by earlier runs and promoted by a person
            cut turns and cost for later runs of similar tasks) is recorded as exploratory evidence only, with held-out tasks and
            harmful learnings still to be measured.
          </p>
        </div>
        <ol className="max-w-3xl list-decimal space-y-2 pl-5 type-body-sm text-muted-foreground">
          <li>
            <strong className="text-foreground">Reuse helps, on a toy.</strong> Injecting promoted learnings cut turns and cost by 33% to 39%
            across two fixtures and two light models. Six runs, and the learnings were drawn from the same fixtures they were tested on, so
            this shows the mechanism works, not that learnings generalise.
          </li>
          <li>
            <strong className="text-foreground">Caution in the wording backfires.</strong> Adding &ldquo;only if / skip&rdquo; caveats to the
            Retrospect tool dropped recall of worthwhile signals from 2 of 2 to 0 of 2 on both models; the plain wording got all four calls
            right. The hedged wording made both models skip it. Twelve calls, $0.0035: it supports keeping one wording and
            nothing broader.
          </li>
          <li>
            <strong className="text-foreground">Agents do not report what they do not call a bug.</strong> Haiku treated &ldquo;tool
            defect&rdquo; as crashes and spec violations only, so a three-variant ReportProblem eval led to telemetry that does not depend on
            the model&apos;s judgement (RunDigest) and sharper wording for capability gaps. When it did report, the reports were useful: two
            filed during live trials led directly to new fitters.
          </li>
        </ol>
        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Trial</th>
                <th className="px-4 py-2.5 font-medium">What changed</th>
                <th className="px-4 py-2.5 font-medium">Measured</th>
                <th className="px-4 py-2.5 font-medium">Caveat</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {trials.map((t) => (
                <tr key={t.trial}>
                  <td className="px-4 py-2.5 font-medium text-foreground">{t.trial}</td>
                  <td className="px-4 py-2.5 text-muted-foreground">{t.change}</td>
                  <td className="px-4 py-2.5 text-foreground">{t.measured}</td>
                  <td className="px-4 py-2.5 type-caption text-muted-foreground">{t.caveat}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="space-y-3">
          <EvalCard record={evalById("EVAL-MEMORY-LOOP-V4")} />
          <EvalCard record={evalById("EVAL-RETROSPECT-AB")} />
        </div>
      </section>

      <section className="space-y-4">
        <div className="max-w-3xl">
          <h2 className="type-heading text-foreground">What the live loop has collected</h2>
          <p className="type-body-sm text-muted-foreground">
            Counts from the live records as of {M.asOf}. They are a snapshot, and they show where the loop is stuck more than what it knows.
          </p>
        </div>
        <MetricStrip label="Live memory loop">
          <Metric label="Retrospective runs" value={String(M.retrospectiveRuns)} note={`${M.retrospectiveDone} done, about $${M.retrospectiveCostPerRun.toFixed(4)} each, one turn`} />
          <Metric label="Candidate learnings" value={String(M.candidates)} note={`${M.promoted} promoted`} />
          <Metric label="Problem reports" value={String(M.reports)} note={`${M.reportsOpen} still open`} />
          <Metric label="Reuse on real work" value="None yet" note="nothing promoted, nothing injected" />
        </MetricStrip>
        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Where from</th>
                <th className="px-4 py-2.5 font-medium">Reports</th>
                <th className="px-4 py-2.5 font-medium">What they are</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {M.byArea.map((r) => (
                <tr key={r.area}>
                  <td className="whitespace-nowrap px-4 py-2.5 font-mono type-caption text-foreground">{r.area}</td>
                  <td className="px-4 py-2.5 font-mono tabular-nums text-foreground">{r.reports}</td>
                  <td className="px-4 py-2.5 text-muted-foreground">{r.kind}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="max-w-3xl space-y-2 type-body-sm text-muted-foreground">
          <p>Examples of candidate learnings and reports that read as real:</p>
          <ul className="list-disc space-y-1 pl-5">
            {M.examples.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
          <p>
            What this says: the retrospective is nearly free and finds specific, checkable friction (a tool that needs an argument it
            does not say, a limit two checkers disagree on). It also files a lot of noise (almost half of all reports are one setup
            fault repeated), and with every report still open, none of it has yet been turned into a change or a promoted learning.
            The next measurement is the one the hypothesis names: promoted learnings against held-out tasks, with harmful learnings
            counted as well as helpful ones.
          </p>
        </div>
      </section>
    </div>
  );
}
