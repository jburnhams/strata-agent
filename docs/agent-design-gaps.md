# Gaps between strata-agent and the agent design

**Short answer: no, strata-agent does not implement the whole design.** Of the 23 feature records in `agent-design`, 15 are implemented, 4 are prototypes, and 4 have not started. That count reflects strata-agent `main` at f54722e (2026-12-04) plus the GitHub review pipeline (2026-12-06), which moves FEAT-TRIGGERS and FEAT-WORKSPACE-BINDING from not started to prototype, after the tool snapshots (#29) and the shared budget ledger (#30) merged; the agent-design records still show the older status. The design's decision log (`spec/keel/decisions.md` §14a) has 87 rows, and many of the ones that describe platform behaviour depend on the features that are missing.

Dates: the status records were checked at agent-design revision `44fac64` on 2026-12-02. On 2026-12-04 I spot-checked the "not found" claims against strata-agent `origin/main` and they still hold, except where noted, and updated the two rows #29 and #30 changed. This file is a list, not a re-audit of every feature.

- Source: `jburnhams/agent-design`, `data/implementation/FEAT-*.yaml` (status, evidence and the notes behind each "not found").
- Design text: `spec/keel/` and the decision log in `spec/keel/decisions.md` §14a.
- Evidence rule used: a status of `untested` or `exploratory` means no controlled evaluation exists. "Implemented" here does not mean it is proven to work.

## Feature status

| Feature | Design | Implementation | What is missing (from the record) |
|---|---|---|---|
| FEAT-ARTIFACT-STORE | accepted | implemented | — |
| FEAT-BATCH-PARKING | accepted | implemented | Only one batch-routed run is on record; no cost or latency comparison with synchronous runs. |
| FEAT-BUDGET-LEDGER | proposed | implemented | One ledger over a run and its children, checked at three admission points (#30): before a model request, before a tool starts (MCP handoffs included, since they are tools), and before a sub-agent spawns. Not built: MCP `keel/charge` reporting and the transcript's budget note. |
| FEAT-CACHE-COLLAPSE | accepted | implemented | — |
| FEAT-CONTEXT-OVERFLOW | accepted | implemented | Not shown to have run in a real trial. |
| FEAT-DELEGATION-OBO | accepted | **not started** | No principal, delegation or token-exchange code. Single-owner by design today. |
| FEAT-DEPLOYMENT-TIERS | accepted | **not started** | No `Deployment` resource or tier→model map. |
| FEAT-ENDING-TOOLS | accepted | implemented | Generation of ending tools from a contract was not checked. |
| FEAT-FEEDBACK-TOOLS | proposed | implemented | Only the record's note: built from the memory proposal, which is not yet accepted as a whole. |
| FEAT-FROZEN-CRITERIA | accepted | implemented | No controlled evaluation of the completion check. |
| FEAT-GATES | accepted | **prototype** | The vectorisation gallery can approve or reject an SVG-bound pipeline edge. Keel still needs clarification, action and spinoff gates, principal sets, and reply channels. |
| FEAT-MCP-CLIENT | accepted | **prototype** | Keel-specific stubs remain in strata-agent. Protocol work now lives in strata-python. |
| FEAT-PIPELINES | accepted | **prototype** | Linear stage chains with opt-in retry policy and attempt caps on Python agent stages. General edge gates, CEL conditions, settle waits, spinoffs, template retry defaults, and budget multipliers remain open. |
| FEAT-RUN-ENGINE | accepted | implemented | — |
| FEAT-SINKS-CONTINUATIONS | accepted | **not started** | No sink or continuation code. Pipeline stages are wired in Python. |
| FEAT-SUBAGENTS | accepted | implemented | General: `SpawnSubagent` runs isolated or fork children, which the vectorisation harness also uses. |
| FEAT-TEMPLATES | accepted | implemented | Immutability after publish is stated, not enforced (not checked). No inheritance or params binding. |
| FEAT-TOOL-ERROR-MONITOR | accepted | implemented | No evaluation. |
| FEAT-TOOL-GROUPS | accepted | implemented | Saved, versioned groups and `:preview` were not found. |
| FEAT-TOOL-SNAPSHOTS | accepted | implemented | Per-run digests of each MCP `tools/list`, refused on change, with `strata-agent repin` (#29). Template and deployment pins were not built. |
| FEAT-TRIGGERS | accepted | **prototype** | One trigger exists: `review/dispatcher.py` polls GitHub for new PR heads and starts a review, deduped on the head SHA in `pr_reviews`. It is code, not a declared `Trigger` record (no `source`/`filter`/`params` CEL, no concurrency policy beyond supersede, no webhook or MCP-event source), and nothing else uses it. |
| FEAT-UNREAD | proposed | implemented | — |
| FEAT-WORKSPACE-BINDING | accepted | **prototype** | A review gets a read-only checkout of the exact head SHA (`strata_python.gitrepo`, verified, removed afterwards) and confined read tools. There is no sandbox: `RunCheck` runs owner-configured commands on a scratch copy with the network cut off where `unshare` allows, as the same user. No `workspace: bind` for MCP servers, no branch or share workspaces for sub-agents. |

## Decisions that depend on missing features

These come from `spec/keel/decisions.md` §14a. Each row is a platform behaviour the design chose; it cannot be true of strata-agent until the feature it needs exists.

- **Tool snapshots** (2026-10-23): a template version pins each MCP server's `tools/list` by digest, and a changed schema refuses the run. Built per run (#29). Template-version pins are not built.
- **On-behalf-of** (2026-10-23) and **Invoker sessions** (2026-10-23): three identities per run, per-call token exchange, stored and revocable delegations, and session delegations for chat users. Needs FEAT-DELEGATION-OBO.
- **Tier→model map** (2026-10-23): in a `Deployment` resource with provider capabilities. Needs FEAT-DEPLOYMENT-TIERS.
- **Outputs: sinks and continuations** (2026-10-23) and **Cross-template edges** (2026-10-23): sinks are template-declared deliveries, and continuations are template-declared edges. Needs FEAT-SINKS-CONTINUATIONS.
- **Late approvals** (2026-10-23), **Policy defaults** (2026-10-23: gate expiry 7 days, delegation cap 24 hours, `stranded` after 1 hour, `waiting_stale` after 3 days) and **Retrying `failed`** (2026-10-23): the vectorisation edge expires after seven days and blocks its pipeline. Late approval policies, delegation caps, `stranded` and `waiting_stale` remain open.
- **Scope limits** (2026-10-23): pipelines are paths, and expressions are CEL. CEL is not found in the pipeline code, and pipelines have no branches. The record is consistent with the code here, so this is a gap only for CEL.
- **Draft runs** (2026-10-23): drafts run only on a sandbox deployment, with sinks and actions recorded instead of delivered. Needs deployments and sinks.
- **Approval inputs** (2026-10-26): an `approve` question binds to a digest of its action and staged paths. The current edge binds the SVG digest. Binding a proposed action and staged paths requires `approve_action`.
- **Server requests in a hands-off run** (2026-11-09): a responder can be configured per server. The default (cancel at once) now exists through strata-python 0.5.1 and is shown in the run view. **Gap:** no deployment configuration for a responder.
- **Responder-answered elicitation** (2026-11-11): a responder's answer is a reissued call, allowed only for idempotent or read-only tools. **Checked 2026-12-05: not built.** strata-agent has no responder or elicitation code. The only related check is `readOnlyHint` (`mcp_client.py`), which marks a tool read-only and is not an idempotence rule.
- **MCP task handles** (2026-11-09): the engine saves acknowledged handles and polls them across worker restarts. A lost or expired handle records `outcome: unknown` in the trace and run report. An explicit agent stage retry inherits its pending handle and follows it before the model runs. An expired or missing handle blocks the stage. Automatic retry applies the same recovery path for classified interruptions. Model-invoked `harness/FollowTask` remains open.
- **Sub-agent reports** (2026-10-26): a `Task` result is wrapped as `<subagent_report>` with the lowest trust. **Checked 2026-12-05: not built.** A child's result is returned as plain JSON in the tool result (`builtins.py`, `SpawnSubagent`); there is no wrapper and no trust level.
- **Budget admission points** (2026-11-16): one ledger checked before each model request, tool start (MCP handoffs included, since they are tools) and sub-agent spawn. Built (#30). The turn cap is checked only at the model request, so it does not by itself block a tool or spawn inside an admitted turn. Token and spend limits still apply there and can refuse later tools or spawns.
- **MCP events as a trigger source** (2026-11-23): needs triggers. Not started.
- **Outbound text** (2026-11-23): a harness check that rewrites outbound text and tool arguments marked `outbound: true`. **Checked 2026-12-06: partly built.** `review/outbound.py` rewrites mentions, closing keywords, CI directives and command lines and prepends the disclosure, and the review's post stage runs it on every string it sends. There is still no `outbound: true` marker on tool arguments, no `outbound_rewrite` run event, and no other sink.
- **Egress entries as capability grants** (2026-11-30): **Checked 2026-12-05: not built.** No egress code in `src/strataagent/`.
- **Unread sources** (2026-11-30): the harness records failed reads in `Run.outcome.unread`. **Checked 2026-12-05: implemented, with a limit.** When a read-only tool returns an error, `engine.py` appends its tool, arguments and reason to `state["unread"]`, and that list is saved as `Run.outcome.unread`. Only errored read-only calls are recorded.
- **Frozen acceptance criteria** (2026-11-11): the completion check FAILs unless each criterion is met. The implement report exists. The record says the criteria were not shown to the model in one trial and that this was fixed the same day. No controlled evaluation exists.
- **Multi-agent shapes at matched spend** (2026-12-03): a sub-agent, fan-out or board ships only if it beats the single-agent template at the same budget. No such comparison is recorded.
- **Campaigns** (2026-12-03: `forge.campaign`) and **Lens** templates (2026-12-03): these are workloads for the design's other products, not strata-agent features. Not started here.

## Not verified

- Most of the decision log (87 rows) was not checked row by row against the code. Rows marked "not checked" above are the ones I could name as strata-agent behaviour.
- Records were checked at `44fac64`. Commits since then were not all reviewed. The record for FEAT-MCP-CLIENT names `RunSpec.mcp_defer_threshold`, which was not checked.
- Evaluation: the design's rule is that a feature is only "confirmed" with a controlled evaluation. Most features here are `untested` or `exploratory`, so the table above overstates confidence even where code exists.

## What to do next

1. Expose registered pipeline definitions and retry controls through the API.
2. Exercise the shared approval path on the next workload that needs a human decision.
