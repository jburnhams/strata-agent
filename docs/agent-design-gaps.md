# Gaps between strata-agent and the agent design

**Short answer: no, strata-agent does not implement the whole design.** Of the 24 feature records in `agent-design`, 13 are implemented, 9 are prototypes and 2 have not started (counted from the records, newest verified 2026-12-16; `site/scripts/build_data.py --gaps-doc` rewrites this paragraph and the table). The decisions section below was last checked by hand on 2026-12-06 and is older than the table.

- Source: `jburnhams/agent-design`, `data/implementation/FEAT-*.yaml` (status, evidence and the notes behind each "not found").
- Design text: `spec/keel/` and the decision log in `spec/keel/decisions.md` §14a.
- Evidence rule used: a status of `untested` or `exploratory` means no controlled evaluation exists. "Implemented" here does not mean it is proven to work.

## Feature status

| Feature | Design | Implementation | Evidence | What the record says (first sentences) |
|---|---|---|---|---|
| FEAT-ARTIFACT-STORE | accepted | implemented | untested | SHA-256 blobs with database provenance; large results and images are passed by reference. |
| FEAT-BATCH-PARKING | accepted | implemented | exploratory | Normal- and low-priority turns are submitted to strata-models and the run parks as waiting_llm until the job finishes. One batch-routed run is recorded in the log; no cost or latency comparison with synchronous runs. |
| FEAT-BUDGET-LEDGER | proposed | **prototype** | untested | The engine checks the root run and its descendants at model request, tool start, and sub-agent spawn. The turn cap applies at model request. MCP keel/charge and transcript budget notes are still open. |
| FEAT-CACHE-COLLAPSE | accepted | implemented | exploratory | Detects a collapse and records a run event. It caught a real one on 2026-12-02 (EVAL-CACHE-FINAL-TURN). |
| FEAT-CODE-SANDBOX | accepted | **prototype** | exploratory | run_python and get_python_docs on a Monty runner with a subprocess fallback, host functions as the template's own tools capped at 500 per call, provenance and generator_source artifacts, ledger replay with output digests, and InspectXml with XSD validation. Used by the diagram svg arm; the evaluation ladder that would... |
| FEAT-CONTEXT-OVERFLOW | accepted | implemented | untested | On overflow the trailing tool results are stubbed to artifact references and the turn retried once, then the final-turn steer. The progress-log sections read do not mention a run that exercised it. |
| FEAT-DELEGATION-OBO | accepted | **not started** | untested | No principal, delegation or token-exchange code found. strata-agent is a local-first single-owner platform today, which is the reason, not an oversight. (Absence established by searching the source at the pinned revision on 2026-12-02; an unreferenced file would be missed.) |
| FEAT-DEPLOYMENT-TIERS | accepted | **not started** | untested | Model choice goes through strata-models roles; no Deployment resource or tier map found. (Absence established by searching the source at the pinned revision on 2026-12-02; an unreferenced file would be missed.) |
| FEAT-ENDING-TOOLS | accepted | implemented | exploratory | Tool specs carry a use of call, finish or both, and the final-turn steer restricts to endings. Generation of ending tools from a contract was not checked. |
| FEAT-FEEDBACK-TOOLS | proposed | implemented | exploratory | Built from the memory proposal (memory.md, not yet accepted). Stored candidate learnings and problem reports; promoted learnings can be injected into later runs. |
| FEAT-FROZEN-CRITERIA | accepted | implemented | exploratory | The implementation plan names a frozen-criteria completion gate (M2c) and tools.py references it. The 2026-11-30 trial found that the frozen criteria were never shown to the model, so no run could finish done; that was fixed the same day. No controlled evaluation of the gate exists. |
| FEAT-GATES | accepted | **prototype** | untested | Built in strata-agent (PRs 66, 69, 71, 72, 77, 79, 80, 82). One resource, `gate_api.py`: GET /api/gates (state, answerable_by=me, limit, cursor), GET /api/gates/{id}, POST /api/gates/{id}/replies and POST /api/gates/{id}:cancel answer for both stored kinds (served under /api like every route of the app, not under the... |
| FEAT-MCP-CLIENT | accepted | **prototype** | untested | The shared strata-python client handles MCP 2026-07-28. Keel Core records acknowledged task handles and parks the calling turn. A restarted worker polls the original handle. Lost handles produce an unknown outcome in the run report and trace; expired handles block the stage with expired_task_handle so a person checks the... |
| FEAT-PIPELINES | accepted | **prototype** | untested | The generic runner supports linear chains of deterministic and agent stages. Python agent stages can opt into automatic retries with a total attempt cap. A classified interruption follows its inherited MCP handle before the model runs, and repeated interruptions at the same call block. Template defaults, budget multipliers,... |
| FEAT-RUN-ENGINE | accepted | implemented | exploratory | Statuses are queued, running, waiting_llm, waiting_human, done, failed, blocked and budget_exhausted. The designed lifecycle (queued → provisioning → running ⇄ finalizing → ended, plus suspended) is not implemented as written: there is no provisioning or finalizing state, and no code was found that moves a run into... |
| FEAT-SINKS-CONTINUATIONS | accepted | **prototype** | untested | Continuations are built for spin-offs only. A template declares spinoffs and one continuation edge per relation (blocks_this, follows_this); Complete(spun_off=[...]) proposals are filed as child pipeline runs of the same template with caps (per run, depth, per subject), a blocks_this parent waits and resumes with the child's... |
| FEAT-SUBAGENTS | accepted | implemented | untested | Isolated and forked modes with a depth limit; used read-only in the vectorisation harness. |
| FEAT-TEMPLATES | accepted | implemented | untested | A templates table with unique (name, version) and a content digest. Immutability after publish is stated in the model docstring; enforcement was not checked. No template inheritance or params binding found. |
| FEAT-TOOL-ERROR-MONITOR | accepted | implemented | untested | Per-tool error streaks with a steer note at a threshold (default 3). Implemented 2026-12-02; the log reports no evaluation. |
| FEAT-TOOL-GROUPS | accepted | implemented | exploratory | ToolGroup and ToolOverride support rename, fixed or narrowed arguments, and loaded, deferred or hidden visibility. Saved, versioned groups and `:preview` were not found. |
| FEAT-TOOL-SNAPSHOTS | accepted | **prototype** | untested | The worker pins each MCP tool catalog per run, refuses a changed catalog after reattachment, and exposes explicit repinning. Template-version and deployment pins are still open. |
| FEAT-TRIGGERS | accepted | **prototype** | untested | One trigger provider exists, GitHub pull requests, as a polling dispatcher keyed on (repo, number, head_sha) that skips drafts, bots and forks and supersedes a run when the head moves (review/dispatcher.py). Webhooks, other providers and general event rules were not found. No evaluation of review quality yet beyond the first... |
| FEAT-UNREAD | proposed | implemented | untested | Failed read-only tool calls are counted on the run outcome. The decision is still proposed; whether sink renders carry the "Not read" line was not checked. |
| FEAT-WORKSPACE-BINDING | accepted | **prototype** | untested | The review pipeline checks out the exact head SHA of a pull request (strata-python gitrepo, blobless clone) and gives the run confined in-process read tools and named checks (review/tools.py). A workspace bound to an MCP server, and sandboxing of the checks beyond a scratch copy and network isolation, were not found. |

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
