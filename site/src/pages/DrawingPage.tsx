import * as React from "react";
import { Metric, MetricStrip, PipelineDiagram, Status, type PipelineStage, type PipelineStep } from "strata-react";
import { BarList } from "../components/charts";
import { EvalCard } from "../components/EvalCard";
import { evalById } from "../content/evals";
import { DRAWING, type ArmRow, type GalleryEntry } from "../content/drawing";
import { REPO_URL } from "../content/siteData";

const STAGES: PipelineStep[] = [
  { id: "brief", label: "1. Brief", subtitle: "Elements · labels · relations", edgeLabel: "words only" },
  { id: "author", label: "2. Author", subtitle: "Writes SVG, or code that does", status: { label: "Model", tone: "info" }, edgeLabel: "validated change" },
  { id: "checks", label: "3. Code checks", subtitle: "Palette · words · positions · text", status: { label: "Deterministic", tone: "neutral" }, edgeLabel: "render" },
  { id: "judge", label: "4. Judge", subtitle: "Second model, both orders", status: { label: "Model", tone: "info" }, edgeLabel: "approved drawing" },
  { id: "score", label: "5. Fidelity", subtitle: "Strict score on the brief's checks", status: { label: "Evaluation only", tone: "warning" } },
];

const STAGE_NOTES: Record<string, string> = {
  brief:
    "A brief lists the elements (each with an id), the exact labels, the positions that must hold (left of, inside, same row, ...) and the sentences a person would check by looking. It gives a palette, a canvas size and a bundled font. The author is never shown the evaluator's own specification of what a good picture contains.",
  author:
    "The author is a coding agent whose code is SVG. It can write the whole document, replace one part by id, patch with exact replacements, or run Python in a sandbox that builds shapes and calls the same tools. A change that breaks the brief (a colour outside the palette, a word that is not a listed label, a dropped element id) is refused before it exists.",
  checks:
    "Code measures the rendered picture: every element and label present, every position holding, no text over text or past the edge, no text hidden under a shape, contrast and size. Hard failures block completion; soft ones carry a penalty and never block.",
  judge:
    "A different model sees the previous approved render and the new one, in both orders, with the brief's requirements as its rubric. Only 'better' keeps a step. Code guards the judge: a step that breaks a position that held is reverted without asking it.",
  score:
    "After the run, a vision model scores the approved drawing 0 to 10 on each of the brief's own weighted checks, each requirement, and composition, style and polish, naming the main flaw each time. fidelity = 0.5 × checks + 0.25 × requirements + 0.25 × look. A run with no approved drawing scores 0. This is the number the experiments below report.",
};

function pct(n: number, d: number) {
  return `${n}/${d}`;
}

function ArmTable({ group, title, caption }: { group: ArmRow["group"]; title: string; caption: string }) {
  const rows = DRAWING.arms.filter((r) => r.group === group);
  return (
    <section className="space-y-2">
      <div>
        <h3 className="type-label text-foreground">{title}</h3>
        <p className="type-caption text-muted-foreground">{caption}</p>
      </div>
      <div className="overflow-x-auto rounded-surface border border-border bg-card">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
              <th className="px-3 py-2 font-medium">Arm</th>
              <th className="px-3 py-2 font-medium">Runs</th>
              <th className="px-3 py-2 font-medium">Briefs met</th>
              <th className="min-w-40 px-3 py-2 font-medium">Mean fidelity</th>
              <th className="px-3 py-2 font-medium">Agent steps</th>
              <th className="px-3 py-2 font-medium">List cost / run</th>
              <th className="px-3 py-2 font-medium">Seconds</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border type-body-sm">
            {rows.map((r) => (
              <tr key={r.label}>
                <td className="px-3 py-2 text-foreground">{r.label}</td>
                <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums text-foreground">
                  {r.runs}
                  {r.left_out ? <span className="text-muted-foreground"> ({r.left_out} left out)</span> : null}
                </td>
                <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums text-foreground">{pct(r.met, r.runs)}</td>
                <td className="px-3 py-2">
                  {r.fidelity === null ? (
                    <span className="text-muted-foreground">–</span>
                  ) : (
                    <span className="flex items-center gap-2">
                      <span className="h-2 w-24 rounded-full bg-surface-sunken" aria-hidden="true">
                        <span className="block h-full rounded-full bg-primary" style={{ width: `${Math.max(1, r.fidelity * 100)}%` }} />
                      </span>
                      <span className="font-mono type-caption tabular-nums text-foreground">{r.fidelity.toFixed(3)}</span>
                    </span>
                  )}
                </td>
                <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums text-muted-foreground">{r.steps ? r.steps.toFixed(1) : "–"}</td>
                <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums text-muted-foreground">${r.list_cost.toFixed(4)}</td>
                <td className="whitespace-nowrap px-3 py-2 font-mono tabular-nums text-muted-foreground">{Math.round(r.seconds)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Picture({ entry }: { entry: GalleryEntry }) {
  const src = `${import.meta.env.BASE_URL}${entry.image}`;
  const score = entry.fidelity === null ? "not scored" : `fidelity ${entry.fidelity.toFixed(2)}`;
  const tone = entry.fidelity === null ? "neutral" : entry.fidelity >= 0.9 ? "success" : entry.fidelity >= 0.5 ? "warning" : "danger";
  return (
    <figure className="flex flex-col overflow-hidden rounded-surface border border-border bg-card">
      <img
        src={src}
        alt={`${entry.brief}, drawn by ${entry.arm} (${score})`}
        loading="lazy"
        className="w-full border-b border-border bg-white"
      />
      <figcaption className="flex flex-1 flex-col gap-1.5 p-3">
        <div className="flex flex-wrap items-center gap-2">
          <Status tone={tone}>{score}</Status>
          <span className="type-caption text-muted-foreground">tier {entry.tier}</span>
        </div>
        <p className="type-label text-foreground">{entry.brief}</p>
        <p className="type-caption text-muted-foreground">
          {entry.arm}
          {entry.steps ? ` · ${entry.steps} steps` : ""}
        </p>
        {entry.scorer.length > 0 ? (
          <ul className="mt-1 space-y-1 border-t border-border pt-2 type-caption text-muted-foreground">
            {entry.scorer.map((s) => (
              <li key={s.part + s.flaw}>
                <span className="font-mono text-foreground">{s.score}/10</span> {s.flaw}
              </li>
            ))}
          </ul>
        ) : null}
      </figcaption>
    </figure>
  );
}

export function DrawingPage() {
  const [stage, setStage] = React.useState("author");
  const fidelityOf = (label: string) => DRAWING.arms.find((a) => a.label === label)?.fidelity ?? 0;
  const metOf = (label: string) => DRAWING.arms.find((a) => a.label === label);

  return (
    <div className="space-y-12">
      <section className="max-w-3xl space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Status tone="info">strata-agent diagram</Status>
          <Status tone="warning">Exploratory results</Status>
        </div>
        <h1 className="type-title text-foreground">Drawing a picture from a written brief</h1>
        <div className="space-y-3 type-body text-muted-foreground">
          <p>
            Redraw starts from a picture and vectorisation starts from ink. This task starts from words: a brief says what a lesson
            diagram, a story scene, a tap-the-part map or a game board must contain, and an agent returns an SVG that meets it. The
            same drawing model, checks and judge pattern serve all of them.
          </p>
          <p>
            Everything below is measured the same way: 30 briefs in five difficulty tiers (ducks in a row up to a twelve-organism food
            web and a castle panorama), a strict absolute score per drawing, and the pictures themselves. The good and the bad are
            shown side by side, with the scorer&apos;s own words about what is wrong. All results are one run per brief per arm on
            free or small models unless stated, so a gap of a few briefs is noise (each record says so).
          </p>
        </div>
      </section>

      <section aria-label="Headline figures" className="space-y-2">
        <MetricStrip label="Headline figures">
          <Metric label="Author agent alone" value={`${metOf("Agent alone")?.met}/30`} note={`briefs met, fidelity ${fidelityOf("Agent alone").toFixed(3)}`} />
          <Metric label="Best specialist alone" value={fidelityOf("SVGThinker-7B alone").toFixed(3)} note="fidelity, text-to-SVG 7B model" />
          <Metric label="Python engine" value="No effect" note="30 to 33 of 36 on Monty, Eryx, subprocess" />
          <Metric label="Plans and starts" value="No gain" note="19 to 23 of 30, against 22 alone" />
        </MetricStrip>
        <p className="type-caption text-muted-foreground">
          From the records below; the specialist and sandbox batches used a free author model of the time, the plan batches a single
          Haiku author. They are not comparable with each other (the records say why).
        </p>
      </section>

      <section className="space-y-4">
        <div>
          <h2 className="type-heading text-foreground">How a drawing is made and judged</h2>
          <p className="type-caption text-muted-foreground">
            Source: <a className="text-primary hover:underline" href={`${REPO_URL}/blob/main/docs/diagrams.md`} target="_blank" rel="noreferrer">docs/diagrams.md</a>. Select a stage.
          </p>
        </div>
        <div className="rounded-surface border border-border bg-card p-4 sm:p-5 space-y-4">
          <PipelineDiagram steps={STAGES} selectedId={stage} onSelect={(s: PipelineStage) => setStage(s.id)} label="Drawing pipeline" />
          <p className="rounded-control border border-border bg-surface-sunken px-3.5 py-2.5 type-body-sm text-foreground">{STAGE_NOTES[stage]}</p>
        </div>
        <div className="max-w-3xl space-y-2 type-body-sm text-muted-foreground">
          <p>
            <strong className="text-foreground">Why a strict score.</strong> The first comparison used a universal quality score, and
            on the easy briefs every arm met the brief with quality between 0.96 and 0.99, so nothing separated them. Fidelity scores
            the drawing against what this brief asks for, names the main flaw, and leaves room: tier 5 exists so the score can
            fall. It is a model&apos;s judgement against the brief, not a person&apos;s; a blind human evaluation is built and not yet run.
          </p>
          <p>
            <strong className="text-foreground">The author&apos;s tool ladder.</strong> Each profile adds one thing: <code className="font-mono">direct_xml</code> (write and patch
            SVG, no code), <code className="font-mono">monty_strings</code> (a Python sandbox that builds strings), <code className="font-mono">monty_xml</code> (host helpers that
            read and edit the document), <code className="font-mono">monty_domain</code> (a shape library) and <code className="font-mono">monty_inspect</code> (lint, measure, compare, image and XML
            inspection). The first ladder, run into a scratch database that was not kept, found <code className="font-mono">monty_xml</code> meeting every brief it was given at about the
            cost of plain XML, and the inspection tools making it worse. Those figures are from the session notes and not in a record, so the page does not quote them;
            <code className="font-mono"> monty_xml</code> became the baseline every later experiment improves on.
          </p>
        </div>
      </section>

      <section className="space-y-6">
        <div className="max-w-3xl">
          <h2 className="type-heading text-foreground">The pictures</h2>
          <p className="type-body-sm text-muted-foreground">
            Every picture is a real run from the experiments below, copied unretouched, with its fidelity score and the scorer&apos;s
            words (the lowest-scoring parts, with the flaw it named). Scores are one run each. A 0.5 does not mean the picture is
            ugly: it means the brief asked for things the drawing does not show.
          </p>
        </div>
        {DRAWING.gallery.map((c) => (
          <div key={c.id} className="space-y-3">
            <div className="max-w-3xl">
              <h3 className="type-label text-foreground">{c.title}</h3>
              <p className="type-caption text-muted-foreground">{c.blurb}</p>
            </div>
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {c.entries.map((e) => (
                <Picture key={e.image} entry={e} />
              ))}
            </div>
          </div>
        ))}
      </section>

      <section className="space-y-5">
        <div className="max-w-3xl">
          <h2 className="type-heading text-foreground">What was tried, and what it showed</h2>
          <p className="type-body-sm text-muted-foreground">
            Each table is one experiment. <em>Briefs met</em> counts runs whose approved drawing passed every code check;
            <em> fidelity</em> is the strict score above (mean over scored runs; a run with no drawing counts 0);
            <em> left out</em> are runs that failed on infrastructure (a timeout, a quota) before drawing: they have no score and stay out
            of the fidelity mean, but briefs met is still out of every run started. Cost is the list price over the whole run tree, author, judge and sub-runs; most of these ran free.
          </p>
        </div>

        <ArmTable
          group="specialist"
          title="1. Specialist text-to-SVG models against the author agent"
          caption="30 briefs, one drawing each. The specialists get the brief's words only (no labels, no sizes). The specialist rows count only briefs where the model returned a drawing; InternSVG and OmniSVG lost rows to a database timeout while a large model loaded."
        />
        <BarList
          caption="Mean fidelity, 30 briefs"
          unit="plain"
          max={1}
          items={DRAWING.arms
            .filter((r) => r.group === "specialist" && r.fidelity !== null && !r.label.startsWith("Agent started"))
            .map((r) => ({ label: r.label, value: r.fidelity ?? 0 }))}
        />
        <p className="max-w-3xl type-body-sm text-muted-foreground">
          The specialists draw a plausible picture and miss the diagram: the labels, counts and relations the brief states. A local
          vision judge preferred SVGThinker-7B to each other specialist on most briefs, and it was the only one to return a valid,
          complete SVG every time. Started from its drawing the author met 29 of 30 briefs in 81 seconds a run against 190, but the
          two batches ran at different times on a rate-limited free model, so the speed-up is not credited to the start.
        </p>

        <ArmTable
          group="start"
          title="2. Giving the author a plan first"
          caption="30 briefs, one Haiku author, a SubQ judge and a Haiku scorer for every arm. The gold rows take a layout from the agent's own earlier drawings, so they bound what a perfect layout could give; they are not methods. The parts rows ask for each element to be drawn on its own and assembled."
        />
        <p className="max-w-3xl type-body-sm text-muted-foreground">
          None of the plans beat a blank start: 19 to 23 briefs met against 22 and fidelity 0.784 to 0.824 against 0.814, all inside the
          noise of one run per brief (one parts arm was not scored on every run, and gold start with SVGThinker met 20). Even a layout written backwards from the agent&apos;s own finished drawings did not help (21 met).
          Drawing every element with its own full agent produced the highest mean fidelity on the runs it scored (0.917) but met 19 of
          30, took 68 agent steps against 14, and cost $0.060 a run against $0.018: three times the price for a worse met share.
        </p>

        <ArmTable
          group="sandbox"
          title="3. Does the Python engine matter?"
          caption="18 briefs from tiers 3 to 5, two runs each. After the first batches the sandbox accepted await or no await on every engine and put a one-line remedy on the failures models met most."
        />
        <p className="max-w-3xl type-body-sm text-muted-foreground">
          No engine or profile was ahead by more than three runs in 36. The change that mattered was in the tool: the share of
          <code className="font-mono"> run_python</code> calls that failed fell from about a quarter to a tenth once <code className="font-mono">await</code> was optional and
          failures carried a remedy.
        </p>

        <ArmTable
          group="judge"
          title="4. Making the judge cite what it complains about"
          caption="A judge that must copy the requirement line behind each complaint (an uncited complaint is dropped) against the plain judge. Fourteen runs per arm: a pointer, not a result, and the option is on an unmerged branch."
        />
      </section>

      <section className="space-y-4">
        <div className="max-w-3xl">
          <h2 className="type-heading text-foreground">Searching for the model mix</h2>
          <p className="type-body-sm text-muted-foreground">
            A search over which model to use as author, judge and scorer (annealing over combinations, scored on fidelity against
            cost, with Sonnet as the reference) ran in three rounds. The earlier rounds exposed two faults: every drawing a Gemini
            author made scored 0, and so did every GLM run. The fixes were to rebuild a run from its ledger even when a model reuses
            call ids, and to count a run that fails before its first turn as infrastructure, not a miss. The last round is below,
            ordered by the search&apos;s own value score (fidelity traded against cost). With two to nine briefs per combination it
            ranks nothing; it shows how the price of a better score varies.
            GLM 5.3 authors lead on value because they cost almost nothing; with the same judge and scorer their fidelity (0.77) sits
            a little below Sonnet&apos;s (0.79) and Gemini&apos;s (0.81).
          </p>
        </div>
        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-3 py-2 font-medium">Author</th>
                <th className="px-3 py-2 font-medium">Judge</th>
                <th className="px-3 py-2 font-medium">Scorer</th>
                <th className="px-3 py-2 font-medium">Briefs</th>
                <th className="px-3 py-2 font-medium">Mean fidelity</th>
                <th className="px-3 py-2 font-medium">List cost / run</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {DRAWING.model_search.map((c) => (
                <tr key={`${c.author}${c.judge}${c.scorer}`}>
                  <td className="px-3 py-2 font-mono type-caption text-foreground">{c.author}</td>
                  <td className="px-3 py-2 font-mono type-caption text-foreground">{c.judge}</td>
                  <td className="px-3 py-2 font-mono type-caption text-foreground">{c.scorer}</td>
                  <td className="px-3 py-2 font-mono tabular-nums text-muted-foreground">{c.n}</td>
                  <td className="px-3 py-2 font-mono tabular-nums text-foreground">{c.fidelity.toFixed(3)}</td>
                  <td className="px-3 py-2 font-mono tabular-nums text-muted-foreground">${c.cost_per_run.toFixed(4)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="type-caption text-muted-foreground">
          Scorers and judges differ between rows, so fidelities are not directly comparable, and a scorer is itself a source of variance.
        </p>
      </section>

      <section className="space-y-3">
        <h2 className="type-heading text-foreground">Evaluation records</h2>
        <p className="max-w-3xl type-body-sm text-muted-foreground">
          The two recorded evaluations and the layout study, in full: setup, every metric, failures and limits. The records live in{" "}
          <a className="text-primary hover:underline" href="https://github.com/jburnhams/agent-design" target="_blank" rel="noreferrer">agent-design</a>;
          the layout record is an open pull request there at the time of writing.
        </p>
        {["EVAL-DIAGRAM-SPECIALISTS", "EVAL-DIAGRAM-LAYOUT-START", "EVAL-DIAGRAM-SANDBOX-ENGINES"].map((id) => (
          <EvalCard key={id} record={evalById(id)} />
        ))}
      </section>

      <section className="max-w-3xl space-y-2">
        <h2 className="type-heading text-foreground">What is not known yet</h2>
        <ul className="list-disc space-y-1.5 pl-5 type-body-sm text-muted-foreground">
          <li>No person has judged these pictures. The strict score and the local vision judge are models; the blind comparison that holds every arm, its plans and its intermediate pictures is built and waiting.</li>
          <li>The author model changed between batches (a free group, then Haiku), so the 0.855 of the agent alone and the 0.814 are not comparable. A rerun of every arm on one paid author is not done.</li>
          <li>Image-to-SVG specialists were added to the model service but not evaluated.</li>
          <li>Open ideas still to try: a specialist for each element with the agent assembling (the arm exists; with SVGThinker-7B drawing the parts it met 23 of 30, with one run left out), and pictures shown inside the evaluation output steps.</li>
        </ul>
      </section>
    </div>
  );
}
