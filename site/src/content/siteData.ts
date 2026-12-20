import decisions from "./decisions.generated.json";
import features from "./features.generated.json";

export const REPO_URL = "https://github.com/jburnhams/strata-agent";
export const AGENT_DESIGN_URL = "https://github.com/jburnhams/agent-design";
export const STRATA_MODELS_URL = "https://github.com/jburnhams/strata-models";
export const STRATA_PYTHON_URL = "https://github.com/jburnhams/strata-python";
export const STRATA_REACT_URL = "https://github.com/jburnhams/strata-react";
export const STRATA_VOICE_URL = "https://github.com/jburnhams/strata-voice";
export const TAXONOMIES_URL = "https://github.com/jburnhams/taxonomies";

export const SNAPSHOT_DATE = "2026-12-18";


/**
 * Page prose generated with strata-voice (`strata-voice writing compose create --medium web --published`)
 * from verified fact lists checked against docs/ and src/. Each block passed strata-voice's fact check
 * ("Checked: it adds nothing it was not given.").
 */
const FEATURE_COUNTS_PROSE = {
  total: features.length,
  implemented: features.filter((f) => f.status === "implemented").length,
  partial: features.filter((f) => f.status === "partial").length,
  prototype: features.filter((f) => f.status === "prototype").length,
  notStarted: features.filter((f) => f.status === "not_started").length,
};

export const VOICE_PROSE = {
  overview: [
    "strata-agent is a local-first agent platform. It implements the Keel Core design on top of strata-models.",
    "strata-models owns GPU VRAM, cloud API keys, spend budgets, routing and batching. strata-agent sits one layer above it and owns versioned templates, pipelines, resumable multi-turn runs, content-addressed artifacts and structural gates. It also has a React UI built on strata-react.",
    "The main workloads so far are automated GitHub pull-request code review, drawing SVG diagrams and illustrations from a written brief, and agentic vectorisation of scanned illustrations. The same engine now also authors other artifacts, starting with Flashtap rounds written as spec files.",
    "The project is evals-led. Prompt changes, tool designs and memory loops are tested against benchmarks and back-tests, and negative results and caveats are kept on record.",
    "The codebase is agentic-coded. It's written largely by coding agents working against written specs, strict type checks and hermetic tests, with human review.",
  ],
  architecture: [
    "strata-agent implements Keel Core, the lean kernel of the Keel design in jburnhams/agent-design. There is a strict seam with strata-models. strata-models owns GPU VRAM, cloud API keys, spend budgets, routing and Claude Message Batches. strata-agent owns the turn loop, versioned templates, pipelines, artifacts, tools, budgets and traces.",
    "The turn engine is a resumable state machine with nine states: queued, running, waiting_llm, waiting_tool, waiting_human, done, failed, blocked and budget_exhausted. High-priority runs call strata-models synchronously. Normal and low-priority runs park and get swept into Claude Message Batches at 50% lower API cost. Synchronous steps hold a database lease rather than an open transaction row lock, so slow model calls don't hit Postgres idle-in-transaction timeouts, and a crashed driver can be taken over cleanly from its saved checkpoint.",
    "Structural gates are enforced in Python rather than relying on prompts. They are ToolGroup grants, per-tool argument pinning, pre-completion gates and read/write boundaries. A shared budget ledger tracks tokens and spend across a run and all of its sub-agents, and it's checked before every model call, tool start and sub-agent spawn. Each run also pins a SHA-256 digest of every MCP server's tool list on first attach. If the schema changes, the run refuses to continue until it's explicitly repinned with strata-agent repin.",
    "Artifacts (images, SVGs, scene graphs and oversized tool outputs) live in a content-addressed SHA-256 store and are passed by artifact:// reference. Images are retained for one turn by default, so visual tool outputs don't pile up in every later turn's context.",
    `strata-agent doesn't implement the agent-design yet, and few features are complete. Each feature is judged clause by clause against the accepted design: of ${FEATURE_COUNTS_PROSE.total} feature records, ${FEATURE_COUNTS_PROSE.implemented} are implemented, ${FEATURE_COUNTS_PROSE.partial} are partial (the core is built, some clause is missing or differs), ${FEATURE_COUNTS_PROSE.prototype} are prototypes and ${FEATURE_COUNTS_PROSE.notStarted} have not started, among them the memory stores and deployment tiers. Each lists what is missing.`,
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
  status: "implemented" | "partial" | "prototype" | "not_started";
  verified: string;
  design: string;
  evidence: string;
  decisions: string[];
  full_note: string;
  note: string;
  missing: string[];
};

export type DecisionRow = {
  id: string;
  title: string;
  status: string;
  date: string;
  decided_by: string;
  features: string[];
  evals: string[];
  chosen: string;
};

/** From agent-design's decision records (`scripts/build_data.py --decisions`), newest first. */
export const DECISIONS = decisions as DecisionRow[];

/** From agent-design's implementation records (`scripts/build_data.py --features`); each row says when it was last verified. */
export const FEATURE_STATUS = features as FeatureStatusRow[];

export const FEATURE_COUNTS = {
  total: FEATURE_STATUS.length,
  implemented: FEATURE_STATUS.filter((f) => f.status === "implemented").length,
  partial: FEATURE_STATUS.filter((f) => f.status === "partial").length,
  prototype: FEATURE_STATUS.filter((f) => f.status === "prototype").length,
  notStarted: FEATURE_STATUS.filter((f) => f.status === "not_started").length,
};

export type ReviewToolRow = {
  tool: string;
  purpose: string;
  boundary: string;
};

export const REVIEW_TOOLS: ReviewToolRow[] = [
  { tool: "ReadFile", purpose: "Read numbered lines of any file at the head commit, or at another revision (at: base, a commit, a tag). Match, block (from/to) and several-window reads in one call.", boundary: "Confined to checkout (no .., no .git, no symlink escape); 400-line window; 2 MB cap; binary refused." },
  { tool: "Grep", purpose: "Search the tree via git grep with ripgrep-style options (files or counts only, word, multiline, context, function), at head or another revision; several searches in one call.", boundary: "No pathspec magic; 50 matches default (200 max); 400 chars per line; pattern run in a child process with a time limit." },
  { tool: "ListFiles", purpose: "List one directory with sizes, or every file matching a glob.", boundary: "300 entries; 2000 glob matches; confined to checkout." },
  { tool: "History", purpose: "Commits of the repository or a path (following renames), blame of lines, one commit, search by message or by added or removed text, the PR's own commits.", boundary: "Blobless clone, contents fetched on demand, 30 s limit; 12,000 characters." },
  { tool: "FileDiff", purpose: "Inspect the PR's change to one file with up to 60 lines of context.", boundary: "14,000-character cap per call." },
  { tool: "RunCheck", purpose: "Run an owner-named compile, type-check, or test command.", boundary: "Only commands declared in the owner's review.json; no shell; scratch copy without .git; timeout; minimal env; network isolation via unshare -rn required by default." },
  { tool: "Complete", purpose: "Submit final status, summary, and structured findings.", boundary: "Completion gate refuses malformed, duplicate, out-of-diff, or unanchored findings (max 15 per pass)." },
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

export type FindingRow = {
  area: "Code review" | "SVG drawing";
  id: string;
  asked: string;
  found: string;
  outcome: "adopted" | "built-off" | "reverted" | "not-adopted";
  decision: string;
};

/**
 * What each evaluation changed. The numbers are quoted from the records (evals.generated.json); the decision is
 * what the repository did with them (CHANGELOG.md, docs/review.md, docs/progress.md).
 */
export const FINDINGS: FindingRow[] = [
  { area: "Code review", id: "EVAL-REVIEWBENCH-PROMPT-V3", asked: "A wider finder scope with batched reads", found: "Held-out composite score 0.332 to 0.403, recall 24.5% to 30.9%, turns 18.1 to 11.2, precision unchanged.", outcome: "adopted", decision: "Became the review prompt." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-ROLLING-CACHE", asked: "Mark the conversation tail cacheable", found: "Haiku cache-read share 4.5% to 82%; cost per review down 32%.", outcome: "adopted", decision: "Fixed in strata-models, which every model call uses." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-READ-LESS", asked: "A reading paragraph and two lookup tools", found: "Turns 15.0 to 12.8, cost $0.0279 to $0.0231, recall 41.6% both. A 150-line window, outline-first reads, delta reads and a running findings list did not help.", outcome: "adopted", decision: "The paragraph and lookups stayed; the rest were dropped." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-CONTRACT-LINE", asked: "A conditional changed-contract check in the prompt", found: "Recall down 6.2 points (t -2.4) for 3.4 fewer turns.", outcome: "reverted", decision: "The line was removed." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-PROMPT-CONTENT", asked: "Generic checks, language blocks, principles from a repository's review history", found: "Recall within noise on 61 PRs (+1.2 and +0.3 against -4.6 for the generic lines, which finished different PRs).", outcome: "not-adopted", decision: "Prompt left as it was." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-SMALL-OPTIONS", asked: "Reference lookup, base-file reads, rare-name seeding, appeal, version evidence", found: "None moved recall by more than 3.6 points either way; appeal and version check +2.5 precision (t 1.2, 1.4).", outcome: "not-adopted", decision: "None adopted." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-PASSES", asked: "More than one independent review pass", found: "Two passes: recall 41.6% to 52.4% (paired +10.3, t 2.76) at 1.9 times the cost. A third pass added 0.4 points.", outcome: "adopted", decision: "The extended profile is two pooled passes with no comment limit; the normal profile stays at one pass and 15 comments." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-LARGE-PR", asked: "Split a very large PR between reviewers", found: "Recall 27.3% (one paged reviewer) to 46.7% (contiguous split), precision 90.9% to 96.0%, cost $0.055 to $0.14; a 10-comment limit erased the gain.", outcome: "adopted", decision: "PRs over 1,500 changed lines or 40 files are split into contiguous groups, one reviewer each; no comment limit on the split." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-MID-SPLIT-RULE", asked: "Two passes up to 18,000 diff characters and a split above", found: "Recall equal to two passes everywhere (+0.9 and +0.7, not significant) for a quarter to a third more turns.", outcome: "built-off", decision: "Built as an option (review_split_chars), off in every profile." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-FREE-GROUP", asked: "One pass on the free model group", found: "Recall 40.2% against 41.6% at about $0.012 against $0.026 a review (paired -3.2, t -0.9).", outcome: "adopted", decision: "The free group stays available as the cheap option." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-REPO-GUIDE", asked: "A repository review guide in the prompt", found: "Two guide-less controls differed by 6.5 points; five 6,000-character guides sat between -9.2 and +5.1.", outcome: "not-adopted", decision: "No guide beat the spread between controls." },
  { area: "Code review", id: "EVAL-REVIEWBENCH-RESUME", asked: "Resume a review when the PR is updated", found: "Update turn 4.7 turns and $0.010 against 21.2 turns and $0.025 for a fresh review, recall 10.6% against 9.5%. New findings anywhere in the diff: 19.8% against 19.1%, not shown to help.", outcome: "adopted", decision: "Resume is the follow-up review. The wider scope for new findings is still a setting." },
  { area: "Code review", id: "EVAL-REVIEW-REPORT-COMPACTION", asked: "History compaction and a ReportFindings tool on large PRs", found: "Recall 0.21 to 0.23 in every arm; compaction cost 1.6 to 2.5 times, ReportFindings 1.13 times.", outcome: "not-adopted", decision: "Neither is on by default." },
  { area: "Code review", id: "EVAL-REVIEW-SANDBOX-AND-TOOLS", asked: "A Python sandbox for the reviewer (Monty, eryx, QuickJS)", found: "No engine raised recall over the plain tools (37.4% to 40.6% plain; eryx 38.4% to 39.5%). Reading what the sandbox was used for produced batch reads, glob and History tools.", outcome: "not-adopted", decision: "Sandbox off in every profile; the tools it suggested were added to the plain toolset." },
  { area: "Code review", id: "EVAL-REVIEW-ROUTER-REPLAYS", asked: "Pick the review configuration per PR from features and embeddings", found: "On 1,380 PRs no learned policy beat always using extended; an oracle would gain 0.024 F1, so the gap exists but the features do not find it.", outcome: "not-adopted", decision: "No router built; a fixed policy is kept." },
  { area: "Code review", id: "EVAL-REVIEW-HINTS-AND-REPEATS", asked: "Hints from earlier PRs' findings; does 'extended helps here' repeat?", found: "Hints: recall 0.101 against 0.102 (similar), 0.067 against 0.079 (themes). Repeat study: extended +0.048 on average, but only 27 of 88 PRs that looked ahead stayed ahead.", outcome: "not-adopted", decision: "No hints. The per-PR label a router would learn is mostly noise." },
  { area: "Code review", id: "EVAL-REVIEW-ONESHOT-CHEAP", asked: "Cheap, free or local one-shot reviewers", found: "At most 10 of 43 hand-checked known bugs (Haiku, one file per call); the automatic score overstated hits two to three times.", outcome: "not-adopted", decision: "Not adopted; the agentic reviewer was developed instead, with the free and small model groups as options." },
  { area: "SVG drawing", id: "EVAL-DIAGRAM-SANDBOX-ENGINES", asked: "Which Python engine for the drawing agent", found: "30 to 33 of 36 briefs met on every engine and profile; failed code-tool calls fell from about a quarter to a tenth once `await` was optional and failures carried a remedy.", outcome: "adopted", decision: "The sandbox accepts any `await` style and explains common failures; no engine ranked." },
  { area: "SVG drawing", id: "EVAL-DIAGRAM-SPECIALISTS", asked: "Text-to-SVG specialist models, alone or as a start", found: "Specialists alone: fidelity 0.016 to 0.067 against 0.855 for the agent. Agent started from SVGThinker-7B: 29 of 30 met against 27, in 81 s against 190 (different batches).", outcome: "built-off", decision: "Specialist arms and a specialist_part tool exist; none is the default." },
  { area: "SVG drawing", id: "EVAL-DIAGRAM-LAYOUT-START", asked: "A plan first: layout sketch, specialist layout, overview, gold layout", found: "19 to 22 of 30 met against 22 for the agent alone; fidelity 0.787 to 0.824 against 0.814.", outcome: "not-adopted", decision: "The agent starts from a blank page." },
];

/** From `strata-agent review-data stats` on the date given; a snapshot, not a live counter. */
export const REVIEW_DATA = {
  asOf: "2026-12-18",
  prs: 6450,
  items: 17893,
  findings: 7658,
  runs: 757,
  byReviewer: [
    { reviewer: "gemini-code-assist", findings: 2127, valid: 642, resolved: 152 },
    { reviewer: "chatgpt-codex-connector", findings: 1625, valid: 291, resolved: 472 },
    { reviewer: "strata-agent", findings: 1533, valid: 307, resolved: 53 },
    { reviewer: "coderabbitai", findings: 1419, valid: 247, resolved: 431 },
    { reviewer: "cubic-dev-ai", findings: 780, valid: 288, resolved: 498 },
    { reviewer: "greptile-apps", findings: 174, valid: 26, resolved: 98 },
  ],
};

/** From the live records on the date given (`learning_candidates`, `problem_reports`, `run.retrospective` runs); a snapshot. */
export const MEMORY_DATA = {
  asOf: "2026-12-18",
  retrospectiveRuns: 187,
  retrospectiveDone: 186,
  retrospectiveCostPerRun: 0.0003,
  candidates: 10,
  promoted: 0,
  reports: 376,
  reportsOpen: 376,
  byArea: [
    { area: "diagram.specialist", reports: 185, kind: "Almost all setup blockers: a model assigned to the template that has no chat role, so the run failed before any turn. Infrastructure, not agent insight." },
    { area: "diagram.draw-svg", reports: 149, kind: "Harness and tool impairments: the judge (22), write_svg (5), Complete (4), and brief rules that cannot all be met (no background and no text, but a preset background)." },
    { area: "story.write", reports: 18, kind: "Checker tools called by name rather than through Read; limits the judge and the code disagree on." },
    { area: "round-review.review", reports: 13, kind: "Tool impairments in the Solve tool." },
    { area: "redraw.draw", reports: 8, kind: "Reports from the redraw harness." },
  ],
  examples: [
    "Grep without an artifact ref fails repeatedly and wastes turns.",
    "Judge key-fact fixes demanded 14 to 16 word sentences while the code limit is 10.",
    "Universal checks flag crossings between separate line elements but not within a multi-segment path.",
    "Checker tools are invoked by name (judge, sanity, structure), not via Read; repeated Read calls failed.",
  ],
};
