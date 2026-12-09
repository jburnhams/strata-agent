import { Status } from "strata-react";
import {
  AGENT_DESIGN_URL,
  REPO_URL,
  STRATA_MODELS_URL,
  STRATA_PYTHON_URL,
  STRATA_REACT_URL,
  STRATA_VOICE_URL,
  TAXONOMIES_URL,
  VOICE_PROSE,
} from "../content/siteData";

const SHARED_STACK = [
  {
    name: "agent-design",
    url: AGENT_DESIGN_URL,
    role: "Keel specification, decision log with rejected alternatives, evaluation recipes, and implementation status records.",
  },
  {
    name: "strata-models",
    url: STRATA_MODELS_URL,
    role: "Local GPU/CPU model serving, cloud API routing, spend budgets, Claude Message Batches, and centralised evals API.",
  },
  {
    name: "strata-python",
    url: STRATA_PYTHON_URL,
    role: "Shared FastAPI/CLI skeleton, SQLAlchemy/Alembic database layer, GitHub/gitrepo helpers, hermetic pytest plugin, and strata-check.",
  },
  {
    name: "strata-react",
    url: STRATA_REACT_URL,
    role: "Design system, semantic token contract, accessible components, Storybook conventions, and strata-visual regression runner.",
  },
  {
    name: "taxonomies",
    url: TAXONOMIES_URL,
    role: "Controlled glossary keeping prose and documentation aligned on heading terms across repositories.",
  },
  {
    name: "strata-voice",
    url: STRATA_VOICE_URL,
    role: "Written-voice composer used to generate the prose on this site from verified fact lists.",
  },
];

export function ProcessPage() {
  return (
    <div className="space-y-8">
      <section className="max-w-3xl space-y-3">
        <Status tone="warning">Agentic-coded</Status>
        <h1 className="type-title text-foreground">How strata-agent is built</h1>
        <div className="space-y-3 type-body text-muted-foreground">
          {VOICE_PROSE.process.map((paragraph, idx) => (
            <p key={idx}>{paragraph}</p>
          ))}
        </div>
      </section>

      <section className="grid gap-4 md:grid-cols-2">
        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">Automated gates on every change</h2>
          <ul className="space-y-1.5 type-body-sm text-muted-foreground list-disc pl-5">
            <li>
              <strong className="text-foreground">Python:</strong>{" "}
              <code className="font-mono">uv lock --check</code>, <code className="font-mono">ruff</code>, strict{" "}
              <code className="font-mono">pyright</code>, <code className="font-mono">ty</code>,{" "}
              <code className="font-mono">strata-db check</code>, hermetic SQLite &amp; Postgres unit/integration suites
              with ratcheting coverage floors.
            </li>
            <li>
              <strong className="text-foreground">Web UI:</strong> Oxfmt + Oxlint with type info, TypeScript strict
              checks, OpenAPI-generated client drift check (<code className="font-mono">api-types:check</code>), MSW
              integration tests with coverage gate, Storybook build, and Playwright light/dark visual baselines.
            </li>
            <li>
              <strong className="text-foreground">Docs &amp; logs:</strong>{" "}
              <a
                href={`${REPO_URL}/blob/main/AGENTS.md`}
                target="_blank"
                rel="noreferrer"
                className="text-primary hover:underline"
              >
                AGENTS.md
              </a>{" "}
              requires changelog and doc updates in the same commit as code changes.
            </li>
          </ul>
        </div>

        <div className="rounded-surface border border-border bg-card p-4 space-y-2">
          <h2 className="type-heading text-foreground">Division of labour</h2>
          <ul className="space-y-1.5 type-body-sm text-muted-foreground list-disc pl-5">
            <li>
              <strong className="text-foreground">Coding agents:</strong> implement features against{" "}
              <code className="font-mono">agent-design</code>, author unit/integration/visual tests, run evals, and
              record results in <code className="font-mono">docs/progress.md</code> and{" "}
              <code className="font-mono">CHANGELOG.md</code>.
            </li>
            <li>
              <strong className="text-foreground">Human owner:</strong> sets goals and scope, makes architectural
              trade-offs, adjudicates eval disagreements, reviews pull requests and visual diffs, and decides what
              ships.
            </li>
          </ul>
        </div>
      </section>

      <section className="space-y-3">
        <h2 className="type-heading text-foreground">Shared Strata stack</h2>
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {SHARED_STACK.map((repo) => (
            <a
              key={repo.name}
              href={repo.url}
              target="_blank"
              rel="noreferrer"
              className="rounded-surface border border-border bg-card p-4 transition-state hover:border-primary/50 space-y-1.5 block"
            >
              <div className="font-mono type-label text-primary">{repo.name}</div>
              <p className="type-caption text-muted-foreground">{repo.role}</p>
            </a>
          ))}
        </div>
      </section>
    </div>
  );
}
