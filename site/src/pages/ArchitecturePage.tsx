import * as React from "react";
import { Status, ToggleGroup } from "strata-react";
import { AGENT_DESIGN_URL, FEATURE_COUNTS, FEATURE_STATUS, REPO_URL, VOICE_PROSE } from "../content/siteData";

type FilterStatus = "all" | "implemented" | "prototype" | "not_started";

const STATUS_LABEL: Record<"implemented" | "prototype" | "not_started", { label: string; tone: "success" | "info" | "neutral" }> = {
  implemented: { label: "Implemented", tone: "success" },
  prototype: { label: "Prototype", tone: "info" },
  not_started: { label: "Not started", tone: "neutral" },
};

export function ArchitecturePage() {
  const [filter, setFilter] = React.useState<FilterStatus>("all");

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
              . &ldquo;Implemented&rdquo; means code exists; controlled evaluations remain open for several features.
            </p>
          </div>

          <ToggleGroup
            label="Filter features by status"
            value={filter}
            onChange={(v) => setFilter(v as FilterStatus)}
            options={[
              { value: "all", label: `All (${FEATURE_COUNTS.total})` },
              { value: "implemented", label: `Implemented (${FEATURE_COUNTS.implemented})` },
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
    </div>
  );
}
