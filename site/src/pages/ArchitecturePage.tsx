import * as React from "react";
import { Status, ToggleGroup } from "strata-react";
import { plain } from "../components/charts";
import { AGENT_DESIGN_URL, DECISIONS, FEATURE_COUNTS, FEATURE_STATUS, REPO_URL, VOICE_PROSE } from "../content/siteData";

type FilterStatus = "all" | "implemented" | "partial" | "prototype" | "not_started";

const STATUS_LABEL: Record<"implemented" | "partial" | "prototype" | "not_started", { label: string; tone: "success" | "info" | "neutral" | "warning" }> = {
  implemented: { label: "Implemented", tone: "success" },
  partial: { label: "Partial", tone: "warning" },
  prototype: { label: "Prototype", tone: "info" },
  not_started: { label: "Not started", tone: "neutral" },
};

export function ArchitecturePage() {
  const [filter, setFilter] = React.useState<FilterStatus>("all");

  const designRows = ["accepted", "proposed"].map((design) => {
    const rows = FEATURE_STATUS.filter((f) => f.design === design);
    return {
      design,
      implemented: rows.filter((f) => f.status === "implemented").length,
      partial: rows.filter((f) => f.status === "partial").length,
      prototype: rows.filter((f) => f.status === "prototype").length,
      notStarted: rows.filter((f) => f.status === "not_started").length,
      exploratory: rows.filter((f) => f.evidence === "exploratory").length,
      untested: rows.filter((f) => f.evidence === "untested").length,
    };
  });
  const noFeature = DECISIONS.filter((d) => d.features.length === 0);

  const visibleRows =
    filter === "all" ? FEATURE_STATUS : FEATURE_STATUS.filter((row) => row.status === filter);

  return (
    <div className="space-y-8">
      <section className="max-w-3xl space-y-3">
        <Status tone="info">Keel Core</Status>
        <h1 className="type-title text-foreground">Architecture and design boundaries</h1>
        <div className="space-y-3 type-body text-muted-foreground">
          {VOICE_PROSE.architecture.map((paragraph, idx) => (
            <p key={idx}>{paragraph}</p>
          ))}
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">Owned by strata-agent</h2>
          <ul className="space-y-1.5 type-body-sm text-muted-foreground list-disc pl-5">
            <li>Versioned templates, multi-stage pipelines, and sub-agent spawning</li>
            <li>Resumable nine-state turn engine with DB leases (no open transactions during model calls)</li>
            <li>Content-addressed SHA-256 artifact store and one-turn image retention</li>
            <li>Python-enforced ToolGroup grants, argument pinning, MCP tool snapshots, and completion gates</li>
            <li>Shared parent+child token and spend budget ledger</li>
            <li>React UI on strata-react for runs, learnings, problems, vectorisation, and ReviewBench results</li>
          </ul>
        </div>

        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">Delegated to strata-models</h2>
          <ul className="space-y-1.5 type-body-sm text-muted-foreground list-disc pl-5">
            <li>Local GPU VRAM ownership, eviction, and classical CPU model runtimes</li>
            <li>Cloud API keys, provider adapters, and per-provider spend limits</li>
            <li>Priority queue routing (sync /v1/chat/completions vs parked batch jobs)</li>
            <li>Claude Message Batches sweeping for normal/low priority turns (50% lower API cost)</li>
            <li>Centralised evaluation storage and statistical reporting API</li>
          </ul>
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="type-heading text-foreground">Implementation status against agent-design</h2>
            <p className="type-caption text-muted-foreground">
              Tracked in{" "}
              <a
                href={`${REPO_URL}/blob/main/docs/agent-design-gaps.md`}
                target="_blank"
                rel="noreferrer"
                className="text-primary hover:underline"
              >
                docs/agent-design-gaps.md
              </a>{" "}
              against{" "}
              <a href={AGENT_DESIGN_URL} target="_blank" rel="noreferrer" className="text-primary hover:underline">
                jburnhams/agent-design
              </a>
              . &ldquo;Implemented&rdquo; means every clause of the accepted design was found in code and tested, which is rare; most features are partial. No feature has a controlled evaluation.
            </p>
          </div>

          <ToggleGroup
            label="Filter features by status"
            value={filter}
            onChange={(v) => setFilter(v as FilterStatus)}
            options={[
              { value: "all", label: `All (${FEATURE_COUNTS.total})` },
              { value: "implemented", label: `Implemented (${FEATURE_COUNTS.implemented})` },
              { value: "partial", label: `Partial (${FEATURE_COUNTS.partial})` },
              { value: "prototype", label: `Prototype (${FEATURE_COUNTS.prototype})` },
              { value: "not_started", label: `Not started (${FEATURE_COUNTS.notStarted})` },
            ]}
          />
        </div>

        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Feature</th>
                <th className="px-4 py-2.5 font-medium">Area</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="px-4 py-2.5 font-medium">Current state &amp; gaps</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {visibleRows.map((row) => {
                const badge = STATUS_LABEL[row.status];
                return (
                  <tr key={row.id}>
                    <td className="whitespace-nowrap px-4 py-2.5 font-mono type-caption text-foreground">{row.id}</td>
                    <td className="px-4 py-2.5 font-medium text-foreground">{row.area}</td>
                    <td className="whitespace-nowrap px-4 py-2.5">
                      <Status tone={badge.tone}>{badge.label}</Status>
                    </td>
                    <td className="px-4 py-2.5 text-muted-foreground">{row.note}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="space-y-4">
        <div className="max-w-3xl space-y-2">
          <h2 className="type-heading text-foreground">The design against the code</h2>
          <p className="type-body-sm text-muted-foreground">
            The design lives in agent-design: {DECISIONS.length} decision records and {FEATURE_COUNTS.total} feature records, each saying
            whether the design is accepted, whether strata-agent implements it, and how much evidence there is. Both tables below are
            counted from those records. &ldquo;Implemented&rdquo; means every clause of the accepted design was found in code and tested, so it is rare; &ldquo;partial&rdquo; means the core is built and a named clause is missing or differs. Evidence says whether anything measured it.
          </p>
        </div>
        <div className="overflow-x-auto rounded-surface border border-border bg-card">
          <table className="w-full border-collapse text-left">
            <thead>
              <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                <th className="px-4 py-2.5 font-medium">Design status</th>
                <th className="px-4 py-2.5 font-medium">Implemented</th>
                <th className="px-4 py-2.5 font-medium">Partial</th>
                <th className="px-4 py-2.5 font-medium">Prototype</th>
                <th className="px-4 py-2.5 font-medium">Not started</th>
                <th className="px-4 py-2.5 font-medium">Exploratory evidence</th>
                <th className="px-4 py-2.5 font-medium">Untested</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border type-body-sm">
              {designRows.map((r) => (
                <tr key={r.design}>
                  <td className="px-4 py-2.5 font-medium text-foreground">{r.design}</td>
                  {[r.implemented, r.partial, r.prototype, r.notStarted, r.exploratory, r.untested].map((n, i) => (
                    <td key={i} className="px-4 py-2.5 font-mono tabular-nums text-foreground">{n}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="max-w-3xl type-caption text-muted-foreground">
          No feature has a controlled evaluation behind it ({FEATURE_STATUS.filter((f) => f.evidence === "untested").length} are untested,{" "}
          {FEATURE_STATUS.filter((f) => f.evidence === "exploratory").length} have exploratory evidence), which is the design&apos;s own
          rule for calling a feature confirmed. The evaluations that exist are on the <a className="text-primary hover:underline" href="#/evals">Evals page</a>.
        </p>

        <div className="max-w-3xl">
          <h3 className="type-label text-foreground">Where the design is ahead of the code</h3>
          <p className="type-caption text-muted-foreground">Features not fully built, with what the record says is missing.</p>
        </div>
        <ul className="space-y-2">
          {FEATURE_STATUS.filter((f) => f.status !== "implemented").map((f) => (
            <li key={f.id} className="rounded-surface border border-border bg-card p-3 type-body-sm">
              <div className="flex flex-wrap items-center gap-2">
                <Status tone={STATUS_LABEL[f.status].tone}>{STATUS_LABEL[f.status].label}</Status>
                <span className="font-medium text-foreground">{f.area}</span>
                <span className="font-mono type-caption text-muted-foreground">{f.id} · verified {f.verified}</span>
              </div>
              {f.missing.length > 0 ? (
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {f.missing.map((m) => (
                    <li key={m}>{plain(m)}</li>
                  ))}
                </ul>
              ) : (
                <p className="mt-1 text-muted-foreground">{f.full_note.length > 420 ? `${f.full_note.slice(0, 417)}...` : f.full_note}</p>
              )}
            </li>
          ))}
        </ul>

        <div className="max-w-3xl">
          <h3 className="type-label text-foreground">Where the code is ahead of the records</h3>
          <p className="type-body-sm text-muted-foreground">
            {noFeature.length} of the {DECISIONS.length} decisions cite no feature record, so their implementation is not tracked at all.
            Some are built without a record: the rolling cache, for instance, is deployed in the model gateway, which this repository does not hold.
          </p>
        </div>

        <div className="space-y-2">
          <h3 className="type-label text-foreground">Decision records</h3>
          <div className="overflow-x-auto rounded-surface border border-border bg-card">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-border bg-surface-sunken type-caption text-muted-foreground">
                  <th className="px-3 py-2 font-medium">Date</th>
                  <th className="px-3 py-2 font-medium">Decision</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 font-medium">Features</th>
                  <th className="px-3 py-2 font-medium">Evaluations</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border type-body-sm">
                {DECISIONS.map((d) => (
                  <tr key={d.id}>
                    <td className="whitespace-nowrap px-3 py-2 font-mono type-caption text-muted-foreground">{d.date}</td>
                    <td className="px-3 py-2">
                      <p className="text-foreground">{d.title}</p>
                      <p className="font-mono type-caption text-muted-foreground">{d.id}</p>
                    </td>
                    <td className="whitespace-nowrap px-3 py-2">
                      <Status tone={d.status === "accepted" ? "success" : "warning"}>{d.status}</Status>
                    </td>
                    <td className="px-3 py-2 font-mono type-caption text-muted-foreground">{d.features.join(", ") || "none cited"}</td>
                    <td className="px-3 py-2 font-mono type-caption text-muted-foreground">{d.evals.join(", ") || "none"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </section>
    </div>
  );
}
