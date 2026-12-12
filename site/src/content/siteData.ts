export const REPO_URL = "https://github.com/jburnhams/strata-agent";
export const AGENT_DESIGN_URL = "https://github.com/jburnhams/agent-design";
export const STRATA_MODELS_URL = "https://github.com/jburnhams/strata-models";
export const STRATA_PYTHON_URL = "https://github.com/jburnhams/strata-python";
export const STRATA_REACT_URL = "https://github.com/jburnhams/strata-react";
export const STRATA_VOICE_URL = "https://github.com/jburnhams/strata-voice";
export const TAXONOMIES_URL = "https://github.com/jburnhams/taxonomies";

export const SNAPSHOT_DATE = "2026-12-09";

/**
 * Page prose generated with strata-voice (`strata-voice writing compose create --medium web --published`)
 * from verified fact lists checked against docs/ and src/. Each block passed strata-voice's fact check
 * ("Checked: it adds nothing it was not given.").
 */
export const VOICE_PROSE = {
  overview: [
    "strata-agent is a local-first agent platform. It implements the Keel Core design on top of strata-models.",
    "strata-models owns GPU VRAM, cloud API keys, spend budgets, routing and batching. strata-agent sits one layer above it and owns versioned templates, pipelines, resumable multi-turn runs, content-addressed artifacts and structural gates. It also has a React UI built on strata-react.",
    "The two main workloads so far are automated GitHub pull-request code review and agentic vectorisation of scanned illustrations.",
    "The project is evals-led. Prompt changes, tool designs and memory loops are tested against benchmarks and back-tests, and negative results and caveats are kept on record.",
    "The codebase is agentic-coded. It's written largely by coding agents working against written specs, strict type checks and hermetic tests, with human review.",
  ],
  architecture: [
    "strata-agent implements Keel Core, the lean kernel of the Keel design in jburnhams/agent-design. There is a strict seam with strata-models. strata-models owns GPU VRAM, cloud API keys, spend budgets, routing and Claude Message Batches. strata-agent owns the turn loop, versioned templates, pipelines, artifacts, tools, budgets and traces.",
    "The turn engine is a resumable state machine with nine states: queued, running, waiting_llm, waiting_tool, waiting_human, done, failed, blocked and budget_exhausted. High-priority runs call strata-models synchronously. Normal and low-priority runs park and get swept into Claude Message Batches at 50% lower API cost. Synchronous steps hold a database lease rather than an open transaction row lock, so slow model calls don't hit Postgres idle-in-transaction timeouts, and a crashed driver can be taken over cleanly from its saved checkpoint.",
    "Structural gates are enforced in Python rather than relying on prompts. They are ToolGroup grants, per-tool argument pinning, pre-completion gates and read/write boundaries. A shared budget ledger tracks tokens and spend across a run and all of its sub-agents, and it's checked before every model call, tool start and sub-agent spawn. Each run also pins a SHA-256 digest of every MCP server's tool list on first attach. If the schema changes, the run refuses to continue until it's explicitly repinned with strata-agent repin.",
    "Artifacts (images, SVGs, scene graphs and oversized tool outputs) live in a content-addressed SHA-256 store and are passed by artifact:// reference. Images are retained for one turn by default, so visual tool outputs don't pile up in every later turn's context.",
    "strata-agent doesn't implement all of agent-design yet. Of 23 feature records, 15 are implemented. Five are prototypes: gates, the MCP client, pipelines, triggers and workspace binding. Three haven't started: delegation on-behalf-of, deployment tiers, and sinks and continuations.",
  ],
  review: [
    "I'll walk through how strata-agent review works against a GitHub pull request. It runs a three-stage pipeline of context, review and post, and one pipeline run is bound to one exact head SHA.",
    "The context stage is deterministic. It fetches the exact head SHA and verifies it with git rev-parse, then computes the merge-base diff and gathers earlier reviews and threads. Any untrusted PR text is wrapped in per-run nonced external delimiters.",
    "The reviewer agent has no Bash or shell tool. Giving a model arbitrary shell access on a machine holding tokens, while it reads an untrusted PR, is a confused-deputy risk, and the design avoids it. Instead the reviewer reads the checkout through confined tools: ReadFile, Grep, ListFiles and FileDiff. It can run only owner-configured build or test commands, through RunCheck, in a scratch copy without .git, with a timeout, a minimal environment and no network where unshare -rn allows. The Complete tool enforces a completion gate. It refuses findings that are malformed, duplicated, outside changed files, or not anchored to shown diff lines.",
    "Before posting, the post stage re-reads the PR and posts nothing if the head SHA has moved. It holds back repeats of existing comments, including bot comments, along with low-confidence non-blockers and anything past the comment limit (15 by default). It posts at most one COMMENT review, and never approves or blocks. Every outbound string passes an outbound text check that breaks unauthorised @mentions and closing keywords, strips CI directives, fences slash commands and prepends a disclosure line.",
    "While a review runs, the poller adds an eyes reaction and keeps a single edited status comment on the PR, showing tool progress and the final outcome.",
    "Some planned pieces aren't built yet: a second-model validator for findings, webhook triggers (for now it polls on a timer and waits for pushes to settle), a full sandbox for RunCheck, and interdiff re-review sessions.",
  ],
  evals: [
    "strata-agent is developed evals-led. I state a hypothesis before running anything, test each change against a benchmark or a back-test, and write down the negative results and limitations next to the improvements.",
    "The first PR review back-test used 20 merged PRs with 192 inline comments. Raw recall against all comments came out at 2-5%. That number mixed two questions: which comments are worth finding, and whether the reviewer finds them. The review eval protocol separates them. Claude and Gemini judges label the comments, and their consensus defines a wanted set of 149 of the 192 reviewer comments. Blind runs then hide the existing comments from the reviewer.",
    "On blind runs of those 20 PRs, I revised the prompt from v1 to v2, adding checks for callee signatures, value flow, error-path state and tests that cannot fail. Precision rose from 73% (19/26) to 88% (28/32), while recall stayed flat at 4-7%. That result is in-sample and from a single run. Confirming it on a held-out test split and measuring variance across repeats is still open work.",
    "For external benchmarking, strata-agent review bench runs the production review pipeline on ReviewBench tasks, with unmodified upstream judging and scoring. review bench-import stores the judged runs in the database, so you can inspect them on the web app's Benchmark screen.",
    "In the agentic vectorisation workload, live trials changed the harness. Agents filed structured ReportProblem records when they lacked a primitive, and that led directly to fitter:hatch_field and fitter:bezier.",
    "Trials also caught a negative result. An A/B test on the Retrospect learning tool showed that adding \"only if / skip\" caveats dropped signal recall from 2/2 to 0/2 on both Haiku and Gemini Flash Lite, so I kept the simpler version.",
    "Promoted Retrospect learnings cut turns and cost by 33-39% on synthetic fixtures. Lenient batch tool calls cut the cost of a 6-fixture trial by 30% ($0.0156 to $0.0110) with zero tool errors. Adding top_improvable_regions on four real 19th-century wood engravings raised mean IoU from 0.9459 to 0.9496, while cutting turns by 19% and cost by 13% ($0.0116 to $0.0101 total).",
  ],
  process: [
    "strata-agent is agentic-coded. The Python backend, the React UI, the tests, the migrations and the documentation are largely written by coding agents rather than typed by hand line by line.",
    "The work is structured around explicit specs and guardrails. The Keel design and decision log lives in jburnhams/agent-design, the repository rules are in AGENTS.md, and a controlled glossary is kept in jburnhams/taxonomies.",
    "Every change goes through automated checks. On the Python side that's ruff lint and format, strict pyright and ty type checking, Alembic migration checks, and hermetic unit and integration tests against real SQLite and Postgres, with coverage ratchets. On the web side it's Oxlint, TypeScript, OpenAPI-generated types, MSW integration tests, Storybook and Playwright visual regression baselines.",
    "My part is setting goals, making architectural trade-offs, resolving evaluation disagreements, reviewing pull requests and visual diffs, and deciding what ships.",
    "The repository sits inside a shared Strata stack. strata-python covers the server, CLI, database and GitHub/git helpers. strata-react provides the design system and UI components. strata-models handles local and cloud model serving and evals.",
    "Even the prose on this documentation site was generated using strata-voice from verified fact lists, rather than written as marketing copy, so the facts and measurements carry the argument.",
  ],
} as const;

export type FeatureStatusRow = {
  id: string;
  area: string;
  status: "implemented" | "prototype" | "not_started";
  note: string;
};

export const FEATURE_STATUS: FeatureStatusRow[] = [
  { id: "FEAT-RUN-ENGINE", area: "Resumable turn engine & DB leases", status: "implemented", note: "Nine-state machine (including waiting_tool and budget_exhausted); synchronous calls release the DB transaction behind a lease." },
  { id: "FEAT-BATCH-PARKING", area: "Wave-batched parking", status: "implemented", note: "Normal/low priority runs park on strata-models Claude Message Batches (50% off)." },
  { id: "FEAT-ARTIFACT-STORE", area: "Content-addressed artifact store", status: "implemented", note: "SHA-256 blobs on disk with DB provenance; artifact:// refs + 1-turn image retention." },
  { id: "FEAT-BUDGET-LEDGER", area: "Shared tree budget ledger", status: "implemented", note: "Checked across parent + sub-agents before model calls, tool starts, and spawns." },
  { id: "FEAT-TOOL-GROUPS", area: "Tool groups & argument pinning", status: "implemented", note: "Structural tool grants and per-tool argument overrides enforced in Python." },
  { id: "FEAT-TOOL-SNAPSHOTS", area: "MCP tool schema snapshots", status: "implemented", note: "Per-run digest pin on first attach; refuses on schema drift until strata-agent repin." },
  { id: "FEAT-SUBAGENTS", area: "Isolated & forked sub-agents", status: "implemented", note: "SpawnSubagent under shared budget ledger; visible in RunDetailScreen tree." },
  { id: "FEAT-ENDING-TOOLS", area: "Ending tools & completion gate", status: "implemented", note: "Complete refuses malformed, unanchored, or unmet-criteria submissions." },
  { id: "FEAT-FROZEN-CRITERIA", area: "Frozen acceptance criteria", status: "implemented", note: "Criteria accounted for one by one at completion; controlled eval still open." },
  { id: "FEAT-CACHE-COLLAPSE", area: "Prompt-cache collapse detection", status: "implemented", note: "Byte-identical tool schemas across turns; catches cache regressions in trials." },
  { id: "FEAT-CONTEXT-OVERFLOW", area: "Context overflow handling", status: "implemented", note: "Trailing-batch overflow stubbing and PatchToolCalls repair." },
  { id: "FEAT-TOOL-ERROR-MONITOR", area: "Consecutive tool-error monitor", status: "implemented", note: "Injects <system-reminder> steer after repeated tool errors; logged on RunDigest." },
  { id: "FEAT-FEEDBACK-TOOLS", area: "ReportProblem & Retrospect", status: "implemented", note: "Self-feedback and promoted learning loop backed by DB tables and UI triage screens." },
  { id: "FEAT-TEMPLATES", area: "Versioned templates", status: "implemented", note: "Template records and runs; post-publish immutability enforcement still open." },
  { id: "FEAT-UNREAD", area: "Unread source tracking", status: "implemented", note: "Errored read-only tool calls recorded in Run.outcome.unread." },
  { id: "FEAT-GATES", area: "Human approval gates", status: "prototype", note: "SVG-bound approval edge in vectorisation gallery (7-day expiry); general gates open." },
  { id: "FEAT-MCP-CLIENT", area: "Streamable HTTP MCP client", status: "prototype", note: "Working client in mcp_client.py; shared protocol layers moving to strata-python." },
  { id: "FEAT-PIPELINES", area: "Multi-stage pipelines", status: "prototype", note: "Linear deterministic + model stage chains with bounded retry; CEL edges open." },
  { id: "FEAT-TRIGGERS", area: "Triggers", status: "prototype", note: "PR poller deduplicated on (repo, number, head_sha); declarative Trigger records open." },
  { id: "FEAT-WORKSPACE-BINDING", area: "Workspace binding", status: "prototype", note: "Exact-SHA checkout + confined read tools + unshare -rn checks; full sandbox open." },
  { id: "FEAT-DELEGATION-OBO", area: "On-behalf-of delegation", status: "not_started", note: "Single-owner by design today; no per-call token exchange." },
  { id: "FEAT-DEPLOYMENT-TIERS", area: "Deployment tier→model map", status: "not_started", note: "No Deployment resource yet; model selection comes from settings." },
  { id: "FEAT-SINKS-CONTINUATIONS", area: "Declarative sinks & continuations", status: "not_started", note: "Pipeline stages are wired in Python rather than template-declared sinks." },
];

export type ReviewToolRow = {
  tool: string;
  purpose: string;
  boundary: string;
};

export const REVIEW_TOOLS: ReviewToolRow[] = [
  { tool: "ReadFile", purpose: "Read line-numbered slices of any file at the exact head commit.", boundary: "Confined to checkout (no .., no .git, no symlink escape); 400 lines by default, configurable with end_line; 2 MB cap; binary refused." },
  { tool: "Grep", purpose: "Search the tree via git grep, returning path:line:text.", boundary: "No pathspec magic; 50 matches default (200 max); 400 chars per line." },
  { tool: "ListFiles", purpose: "List one directory with file sizes.", boundary: "Non-recursive; capped at 300 entries; confined to checkout." },
  { tool: "FileDiff", purpose: "Inspect the PR's change to one file with up to 60 lines of context.", boundary: "14,000-character cap per call." },
  { tool: "RunCheck", purpose: "Run an owner-named compile, type-check, or test command.", boundary: "Only commands declared in ~/.strata-agent/review.json; no shell; scratch copy without .git; timeout; minimal env; network isolation via unshare -rn required by default (refuses if unavailable unless require_isolation is false)." },
  { tool: "Complete", purpose: "Submit final status, summary, and structured findings.", boundary: "Completion gate refuses malformed, duplicate, out-of-diff, or unanchored findings (max 15)." },
];

export type ReviewEvalRow = {
  run: string;
  reviewer: string;
  prompt: string;
  blind: boolean;
  findings: number;
  precisionPct: number;
  precisionCount: number;
  recall3Pct: number;
  recall3Count: number;
  recall10Label: string;
  note: string;
};

export const REVIEW_EVAL_RUNS: ReviewEvalRow[] = [
  { run: "Run 1", reviewer: "Default, numbered diff", prompt: "v1", blind: false, findings: 28, precisionPct: 75, precisionCount: 21, recall3Pct: 6, recall3Count: 9, recall10Label: "—", note: "Non-blind baseline (existing comments visible)" },
  { run: "Run 2", reviewer: "Default, unified diff", prompt: "v1", blind: false, findings: 21, precisionPct: 90, precisionCount: 19, recall3Pct: 4, recall3Count: 6, recall10Label: "—", note: "Non-blind format check" },
  { run: "Run 3", reviewer: "Alternative, numbered diff", prompt: "v1", blind: false, findings: 33, precisionPct: 70, precisionCount: 23, recall3Pct: 1, recall3Count: 2, recall10Label: "—", note: "Non-blind model check" },
  { run: "Run 4", reviewer: "Default, numbered diff", prompt: "v1", blind: true, findings: 26, precisionPct: 73, precisionCount: 19, recall3Pct: 4, recall3Count: 6, recall10Label: "7% (11)", note: "Blind baseline" },
  { run: "Run 5", reviewer: "Default, numbered diff", prompt: "v2", blind: true, findings: 32, precisionPct: 88, precisionCount: 28, recall3Pct: 4, recall3Count: 6, recall10Label: "7% (10)", note: "Adopted (in-sample, single run)" },
];

export type HarnessTrialRow = {
  trial: string;
  change: string;
  outcome: "improved" | "negative" | "capability";
  measured: string;
  caveat: string;
};

export const HARNESS_TRIALS: HarnessTrialRow[] = [
  {
    trial: "Retrospect tool prompt A/B",
    change: "Added \"ONLY if / skip\" caveats to tool description and system prompt",
    outcome: "negative",
    measured: "Signal recall dropped 2/2 → 0/2 on both Haiku and Gemini Flash Lite; V0_current scored 4/4.",
    caveat: "Kept V0_current unchanged (12 calls, $0.00352).",
  },
  {
    trial: "Promoted learnings injection (v4)",
    change: "Injected promoted Retrospect learnings into subsequent runs",
    outcome: "improved",
    measured: "Cut turns and cost by 33–39% on junction_cross and hatch_patch across Haiku and Gemini Flash Lite.",
    caveat: "6 runs total ($0.00821), synthetic fixtures.",
  },
  {
    trial: "Lenient batch tools & cache fix (v5–v6)",
    change: "Kept tool schemas byte-identical on final turn; added batch changes/region_ids",
    outcome: "improved",
    measured: "6/6 done, 0 tool errors, 0 cache collapses; 6-fixture cost dropped 30% ($0.01563 → $0.01095).",
    caveat: "Synthetic starter corpus; mean IoU 0.9437.",
  },
  {
    trial: "inspect_scene top_improvable_regions (v8 → v8b)",
    change: "Added per-region IoU gap ranking and pagination on scanned wood engravings",
    outcome: "improved",
    measured: "4 real 19th-century engravings: mean IoU 0.9459 → 0.9496, turns 16 → 13 (-19%), cost $0.01163 → $0.01010 (-13%).",
    caveat: "Small corpus (n=4 engravings at 512 px, single Haiku run each).",
  },
  {
    trial: "Agent-reported capability gaps",
    change: "Haiku filed ReportProblem #1 and #2 during live trials",
    outcome: "capability",
    measured: "Led directly to fitter:hatch_field (30 segs vs 126 Potrace) and fitter:bezier (9 segs / 304 B vs 13 / 695 B).",
    caveat: "Closed loop requires human review of filed problems before implementation.",
  },
];
