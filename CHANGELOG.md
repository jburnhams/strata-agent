# Changelog

Newest first, grouped by day. One entry per change, in the same commit or PR as the change.

## 2026-12-24: Python 3.13 or later

**Authoring names missing artwork instead of blocking.** Asked: build templates that reference pictures not made yet.
- `authoring/kinds/round_template.py`: the author is told the `picture:`, `diagram:` and `scene:` names and `extensions.assets`.


- An Etch emoji drawing by `etch_one_reply_author` (default `acp-sonnet-low`) is now one reply: the new `diagram_solo` kind, checked by code with one retry and no judge. Its labelled and other drawings are `diagram_checked`: write, edit and code checks, no judge.
**Generator change requests say their kind, are shown to later runs, and can be closed.** Asked: any tweaks to the request tool.
- `authoring/kinds/round_template.py`: `kind` (fault, option, redesign); `preview` lists the open requests for the generator; the author is told what `held_out` means.
- `roundreview/harness.py`: the reviewer is told the same.
- `cli.py`: `strata-agent requests [--generator G] [--all] [--resolve ID...]`.
- `tests/unit/test_authoring_round_template.py`.

- `requires-python`, `uv.lock` and the lint and type-check targets now say 3.13, the version CI and the deployments already run.

## 2026-12-24: one CI job per PR

- `.github/workflows/ci.yml`: one Linux job with parallel steps replaces the separate jobs a PR waited for.
- `.github/workflows/extended.yml`: other platforms and older Pythons, which nothing waits for.

## 2026-12-24 (generator change requests)

**A template author can ask for the generator to be changed and stop** (branch `claude/generator-change-request`)
Asked: let the author mark a run as needing generator work early, with the generator's name and parameters, as a request to change it.

- `src/strataagent/authoring/kinds/round_template.py`: new tool `RequestGeneratorChange` files a blocker problem report on `generator:<ref>@<version>` with its parameter schema and the parameters set; the prompt says when to use it.
- `src/strataagent/authoring/tools.py`: after such a request `Complete` 'blocked' needs no three versions.
- `tests/unit/test_authoring_round_template.py`: covers the report, the refusals and the rebuild.

## 2026-12-24 (dependency age)

**Third-party releases wait 48 hours before we take them** (branch `claude/project-thread-h713dv`)
Asked: drop the ask-first rule for version updates, and hold third-party releases for 48 hours, enforced in code.

- For a look with an art director, it is now the judge: one call gives better or worse, good enough and what to change, looking at the whole shape before the parts. The separate critic model setting is gone.
- That judge is now an agent (`diagram.art_director` runs, so it goes over ACP): it can zoom, read the source and earlier attempts, and look up a reference picture in Etch (`etch_url`).
- It reviews like a code review: findings with the change to make, each major or minor. A drawing is done with no major and at most two minor, or when three reviews in a row bring no improvement.
- A full-canvas rect in the look's ground colour that the author paints itself is dropped, so pictures in a transparent look have no background.
- `.github/dependabot.yml`, `AGENTS.md`, `pyproject.toml`, `uv.lock`, `site/.npmrc` (**new**), `web/.npmrc` (**new**): uv `exclude-newer`, npm `min-release-age` and Dependabot `cooldown` where the repo uses them, and the written rule updated to match.

## 2026-12-24

**An art director and CLIP inside the drawing loop**
Asked: use CLIP and "how would you improve this" / "what is wrong with this" prompts as part of authoring.

- **new** `diagrams/critic.py`: for a look with `critic` (child-vivid), each kept drawing's judge reading also carries a vision model's faults and a CLIP likeness; a major point holds "done" for the first three judgements.
- A run that passes nothing now hands Etch its best attempt (`best_attempt`), and child-vivid's palette is a suggestion: a judged-good snail was lost to three off-palette colours.
- `settings.py`: `diagram_critic_model`. The author is told not to give up while turns remain.

**A run asked for over the API can use another app's MCP servers** (branch `claude/project-thread-iesqfr`)
Asked: strata-taxonomy offers its glossary as MCP tools and wants strata-agent jobs to check terms against them.
The engine could already do it (`RunSpec.mcp_servers`); `POST /api/runs` had no way to ask.

- `src/strataagent/store.py`: `RunCreateIn.mcp_servers` (at most 8). A URL that is not http(s), or carries a password, is refused when the run is asked for.
- `tests/unit/test_store.py`: both. `web/openapi.json`, `web/src/api.generated.ts`: regenerated.

**Round review marks the rounds Flashtap's generators mark**
Counts, tallies, grids and drawings have no single keyed answer, so every attempt read "Not yet".

- `roundreview/kit.py`, `harness.py`: an object answer is marked by `flashtap kinds mark` (needs a kit made by the Flashtap
  that has it); a kit without it says "Not marked", never wrong. ShowRound gives the answer's shape.
- Reviewer and template-author prompts take in what earlier runs learned (constant right answers, drawings that show the
  answer, pinning screenshots, what `edit` matches).

**Reviewer of an authored round is no longer given the author's task as its own**
The brief ("fix what you find by saving a new version") was passed as a bare review note, and the reviewer, whose tools only
read, reported it could not save.

- `roundreview/kit.py` `author_brief_note`, used by the `round_template` and `round_spec` reviews: the brief is framed as context.

**child-vivid is a Noto-like emoji look**
Asked: the vivid look should be similar to Noto. It drew thick outlines and one flat tone.

- `diagrams/looks.py`: no outlines, three tones a part, large subject; colours from Noto's most used; `transparent` and judge-citable `requirements`.
- `etch/adapter.py`, `etch/service.py`: adds the look's requirements and hands a transparent look's picture back without its ground.
- `authoring/kinds/diagram_svg.py`: flat colours only when the look does not ask for shading.

**Etch drawings can be drawn by an ACP agent**
An ACP agent answers at once, so the drawing request would have drawn the whole picture inside Etch's call.

- `etch/service.py`: a run whose author or judge is an `acp-` group is queued for the worker.
- `authoring/runner.py`: `queue_saved_authoring`.

## 2026-12-23

**Round spec sanity reading runs on an ACP group too**
The default sanity model is shared with `round_template`, and strata-models does not know an `acp-` group.

- `authoring/kinds/round_spec.py`: ACP ids and groups are asked over ACP.

**Round review handles checked rounds and shows what a template board draws**
Every `verifier_check` template (53 of them) failed preview, review and sanity with `KeyError: 'places'`.

- `roundreview/kit.py`: judges and shows a checked round's key; a reader is shown the board data under `stimulus`.
- `roundreview/harness.py`: `Attempt` says how to answer such a round.

**Round template authoring runs on an ACP group**
The sanity reading asked strata-models directly, which does not know `acp-small`.

- `strata-agent author round_template --models sanity=acp-small` (or an agent id) asks over ACP; the schema goes in the prompt.

**Template authoring records code faults and can write up before a time limit**
Code faults were buried in run summaries, and a run killed from outside at an hour lost its write-up.

- `round_template` and `round_spec` authoring always have `ReportProblem`, and are told to use it for faults in code; read them with `strata-agent problems`.
- `RunBudgets.max_seconds` and `strata-agent author --max-minutes`: at the limit the run gets its final turn to write up.

**The temporary strata-python git pin is gone**
strata-python 1.0.30 is on PyPI with the `reasoning_effort` the pin was for.

- Claude Code over ACP: its 5-hour limit message is now waited for, and long tool calls no longer time out after 5 minutes.
- Work sent over ACP no longer moves to strata-models: a spent plan is waited for, tried again once every 10 minutes per harness across processes, and groups hold agents only.
- Review effort can be alternatives (`none|low|medium`), drawn per pull request and recorded, to compare time, tokens and findings.
- Model groups over ACP: `acp-small`, `acp-medium`, `acp-large` give each run its OpenCode member first (an allowance of its own), else one at random weighted by what each plan has left, with failover and a 10% reserve of each plan's 5-hour window and week (`acp_groups`, `acp_reserve_percent`).
- `claude-code/<model>` and `codex/<model>` run jobs on the Claude and ChatGPT sign-ins over ACP (`acp_claude_command`, `acp_codex_command`).
- `pyproject.toml`, `uv.lock`: `strata-python[db,svg]>=1.0.30`, no `[tool.uv.sources]`.

**Model turns can come from an ACP agent.** Asked: a generic ACP ability for any agent job instead of strata-models, keeping as much turn information as possible.

- A review answered by an ACP agent says so in its header and status comment (`OpenCode gemini-helium via ACP`), and its cost reads `$0 (on a plan)`.
- The Runs screen can be filtered by what ran a run (ACP, OpenCode, agy or strata-models), and shows the model that answered.
- An agent model id (`agy/…`, `provider/model`) now runs on its agent for any job, without switching `llm_backend`; a spent allowance asks strata-models for `small-fast`.
- **new** `src/strataagent/acp.py`: `AcpClient`, an `LlmClient` over `opencode acp` that hands the agent's tool calls to our engine, falls back to strata-models when the plan's allowance is spent.
- **new** `src/strataagent/acp_agents.py`: what differs between OpenCode and Antigravity (`agy/<model>`), so both use one client.
- **new** `src/strataagent/clients.py`: `make_client`, used by every command in place of `llm.StrataModelsClient`.
- `src/strataagent/engine.py`: a turn's usage is added once the agent has the tool results; an ACP turn is never parked as a batch job.
- `src/strataagent/settings.py`: `llm_backend` (default `strata-models`), `review_llm_backend` (reviews alone), `acp_models`, `acp_command`; `web/openapi.json`, generated types and mocks follow.
- **new** `docs/acp.md`, `tests/unit/test_acp.py`, `tests/utils/fake_acp.py`.

**macOS CI runs in its own workflow, so nothing waits for it**
Asked: still see real macOS failures, without waiting for runners that are slow to start.

- **new** `.github/workflows/macos.yml`: the macOS jobs, moved as they were.
- The other workflows no longer have macOS in their matrices; docs that describe CI say so.

**The refusal comments say when not to ask**
Jonathan: a follow-up is not needed once comments are addressed with nothing significant added, and large pull requests should be split rather than reviewed.

- `src/strataagent/review/dispatcher.py`: both messages reworded.

**Review thinking effort: medium on free models, low on paid**
Jonathan: set medium effort for free and paid to low.

- `settings.py`: **new** `review_effort_free`, `review_effort_paid`.
- `llm.py`, `engine.py`: a run can carry `reasoning_effort`. `review/pipeline.py`, `mentions.py`, `runtime.py`, `policy.py`: reviewers set it.
- `pyproject.toml`, `uv.lock`: the strata-python release whose chat client takes it. Mocks, tests, `docs/review.md`.

**Large and follow-up reviews that are asked for run on the free group**
Jonathan: use the free group for them.

- `src/strataagent/settings.py`: **new** `review_requested_model`, default `free`.
- `review/dispatcher.py`, `review/modelshare.py`: the model goes into that review's data and the draw reads it.
- `review/pipeline.py`: no switch up to a paid model, no resumed conversation on it. `review/runtime.py`, `review/policy.py`: wiring; `--model` wins.
- `web/openapi.json`, mocks, tests, `docs/review.md`.

## 2026-12-22

**Review fixes to acted-on findings, repeated complaints and verdicts**
From the reviews of #216.
- `reviewdata/acted.py`: a pull request waits until its files are stored, and a file that is gone without being listed as removed is `unknown` (a rename read as a deletion); a signature over several lines no longer ends the symbol. `collect.py`: a finding whose stored anchor changes is looked at again.
- `tools.py`, `engine.py`: **new** `ToolResult.record`, kept whole in the ledger event, whose text is clipped; `authoring/tools.py`, `runner.py` rebuild a reading's complaints from it. Older runs still rebuild from the text.
- `authoring/diagnostics.py`, `session.py`: an unfinished reading no longer clears the complaints before it. `kinds/story.py`, `lesson.py`: both prompts end a run that cannot pass as `blocked`, as the no-hiding rule says.
- `authoring/kinds/lesson.py`: what the judge left unread is not a complaint about the lesson, and the sanity reader's named problems are followed instead of its flags.
- `authoring/verdicts.py`, `models.py`, migration `aa7304873db9`: a run is locked while a verdict is written, `request_id` makes a late retry safe, and only Etch's route may set the source `etch`, and it names the picture by its hash (`etch/contract.py`, `DrawingVerdict`). `authoring/candidates.py`: a last line with no newline stays apart in a diff.
- `AuthoringVerdict.tsx`, `ArmsScreen.tsx`, `mocks/handlers.ts`: the form waits for a version and sends a `request_id`, and approving clears a reason picked for a rejection; the empty "Acted on" cell says what is missing.

**Every authoring kind tells its author not to hide a problem**
The rule Jonathan gave for round templates (#213) is in the design for every kind (agent-design `spec/keel/tools-and-agents.md` §4j), but only that prompt said it.
- `authoring/kind.py`: **new** `no_hiding`, the shared paragraph with what hiding means for that artifact; `kinds/round_spec.py`, `story.py`, `lesson.py`, `diagram_svg.py`, `diagram_shapes.py`, `redraw.py`, `vectorise.py` end their prompts with it. What is left is listed under status `blocked`.
- `docs/authoring.md`, `tests/unit/test_authoring.py` (a new kind without it fails). The older story, lesson and diagram paths keep their prompts.

**A person's approve, edit or reject is kept with the authored work, with a quick reason**
Jonathan: record it, with a quick reason and optional free text. Until now nothing said whether work that passed every check was used.
- **new** `authoring/verdicts.py`, `authoring_verdicts` table (`models.py`, **new** migration `20261222_aa7304873db9`): rows are only added, the newest stands and sets the chosen version.
- `server/app.py`: `POST /api/authoring/{id}/verdicts`. `etch/http.py`, `etch/service.py`: `POST /api/etch/drawings/{id}/verdict`. Flashtap and Etch do not call them yet.
- `authoring/saved.py`, `authoring/candidates.py`: a run and the list carry the verdict, and an edit's diff.
- **new** `web/src/screens/AuthoringVerdict.tsx`, `AuthoringRunScreen.tsx`, `AuthoringScreen.tsx`: the form and what was given.
- `docs/authoring.md`, `docs/deploying.md`, **new** `tests/unit/test_authoring_verdicts.py`, `test_etch.py`, `AuthoringScreen.test.tsx`.

**A finding counts as acted on when the code changed, not when its thread was resolved**
Jonathan approved the agent-design rule (`spec/medium.md` §3e): resolving a thread costs nothing, so it is no evidence. Shares of resolved findings reported before today measured clicks.
- **new** `reviewdata/acted.py`: compares the reviewed and the merged version of each finding's file (lines within 3, or the symbol it names), for merged pull requests; what cannot be told is `unknown` and left out.
- `models.py`, **new** migration `20261222_5d1e8a40c7f2`: `rd_items` keeps the original lines and side, `acted` and `acted_head`. `reviewdata/collect.py` reads them from GitHub.
- `reviewdata/cli.py`: `review-data acted`, also run by `update`.
- `reviewdata/compare.py`, `web/src/screens/ArmsScreen.tsx`: "Acted on" replaces "Resolved"; the API adds `acted_share`, `claimed_share` (resolved, no change) and `acted_known`, and keeps `resolved_share`.
- `reviewdata/evaluation.py`: the reliability metric is `acted_on_findings` (was `resolved_findings`). `reviewdata/golden.py`: label version `g2`.
- `docs/review-data.md`, **new** `tests/unit/test_review_acted.py`, `test_review_golden.py`, `test_review_compare.py`.

**A complaint that keeps coming back is noticed in rounds, stories and lessons too**
Asked for after comparing the design with the code: the no-progress check read only a drawing judge's one worst part, so a round, story or lesson author was never told that the same finding had come back.
- `authoring/diagnostics.py`: **new** `complaints_of`, `listed_complaints` and `recount`; `authoring/kind.py`: `Reader.complaints`; `authoring/session.py`: `observe_complaints` follows each complaint on its own. A rebuilt run counts the same from its record.
- `authoring/kinds/round_spec.py`, `round_template.py`, `story.py`, `lesson.py`: every reader declares its complaints. No re-ask is made for them: a round review takes minutes.
- `docs/authoring.md`, `tests/unit/test_authoring.py`, `tests/unit/test_authoring_validation.py`.

**An extended review's second pass prefers a different model of the same group**
Jonathan: a second model is not always easy to have, but extended reviews already make a second pass, so prefer a different model there when the group has one. It needs strata-models' `group:-model` form; an older service ignores it and the pass runs as before.
- `llm.py`: `preferring` takes `avoid` and asks for `small:-a,b` until a model has answered; `is_group` moves here from `review/context.py`.
- `engine.py`: a run's state may hold `avoid`, kept when the run is carried on or its stage is retried. `pipelines.py`: `StageStart` may add state without replacing the opening message.
- `review/pipeline.py`: each later pass avoids the models of the passes before it; a pass's outcome records `served_by` and `avoid`.
- `docs/review.md`, `tests/unit/test_llm.py`, `tests/unit/test_review_passes.py`.

**Large and follow-up PR reviews run only when asked**
Jonathan: they are most of the review spend, so disable them and require an explicit comment.

- `src/strataagent/settings.py`: **new** `review_auto_large` and `review_auto_followup`, both default `false`.
- `review/dispatcher.py`: the poller and queue skip those heads and say to comment `@<bot> review`; a mention, `review run` or Retry reviews them, and stays requested if retried. The mention check is made before the pass's review, so that review's row cannot hide the comment.
- `review/pipeline.py`, `review/runtime.py`, `review/policy.py`: the same gate where the diff is sized; the two switches are not part of a review's frozen configuration.
- `review/status.py`: later unrequested pushes share one PR comment.
- `tests/unit/test_review_on_request.py` (**new**), `docs/review.md`.

**Template authoring must not hide a problem to get a pass**
Jonathan: it is fine for authoring not to fix everything through templates; most important is that it does not hide issues, so the stuck ones can be fixed by us.
- `authoring/kinds/round_template.py`: the system prompt forbids removing or weakening parts of a template to silence a finding, and asks for `blocked` with the stuck problems listed.

**Etch may ask for a paid model, with a small cost ceiling**
Jonathan: paid models are fine for the pictures the free ones draw badly. `budget.max_cost_usd` of an Etch drawing request may now be up to 1 (default 0, as before: a free model, a token cap, and a run that costs anything is never consumed). With a ceiling, the run is capped at it and is consumed only if it cost no more; the author and judge models must still be in `etch-service.json` `allowed_models` (an exact id such as `claude-sonnet-5-5`). `tests/unit/test_etch.py`.

**Etch drawings are also judged on design quality**
Jonathan: the judge should spot poor artistic or design quality too. `REALISM` gains a fifth and sixth requirement. The fifth: subject large and centred with balanced margins, confident clean shapes (no hairlines or stray marks), a small harmonious colour set with contrast, even level of detail; when it falls short the judge names the one change that would improve it most. A sixth asks the (vision) judge whether it is a good likeness and a representative example of its subject, not too simplistic, esoteric or abstract. `tests/unit/test_etch.py` (every requirement is in the brief).

**Template screenshots no longer write into the live Flashtap database**
Found while running the round review over the live templates: each review saved a new version of the template into the live database. The "throwaway" Flashtap save and server inherited `STRATA_DB_*` from the service and CLI environment, which Flashtap reads too.
- `authoring/kinds/round_template.py`: **new** `throwaway_env` drops the database settings; the kit's page URLs are pointed at the version the throwaway database holds (`_point_kit_at_version`).
- `authoring/kinds/round_spec.py`: its screenshot server uses `throwaway_env`.
- `tests/unit/test_authoring_round_template.py`: covers both.

**Etch drawings are also judged on realism**
Jonathan: a bridge that touches no ground, and a bone with every part outlined inside, passed the judge. The judge only cites listed requirements, so `etch/adapter.py` `REALISM` adds four to every Etch drawing (the last asks the judge to say how the picture could be made more recognisable or believable): what stands on, spans or hangs from something touches it; parts of one object are one merged shape with only the overall outline (no outlines inside where parts join); nothing is cropped by the edge. `tests/unit/test_etch.py`.

**Etch drawing status names the run page**
Jonathan: each new picture should link to the agent process that made it. `DrawingStatus.agent_run_id` is the run's id (`/runs/<id>`), set once the authoring run has an agent run. `tests/unit/test_etch.py`.

**Etch drawings use the named look**
Jonathan: Etch should use the existing child-vivid and educational styles, not draw unstyled. Etch's drawing request already named a look, but `compile_brief` only wrote it into a style sentence. A look that `diagrams/looks.py` knows (written leniently, so "Kids" works) is now set on the brief, so its palette, ground, drawing rules and scorer standard apply; Etch's own `background` still wins when it set one. A look strata-agent does not know (an imported icon set such as `noto`) stays provenance, as before.
- `src/strataagent/etch/adapter.py`, `tests/unit/test_etch.py`.

**Reviews can split `run_python` between sandbox engines**
Jonathan: try half on each of the two engines, to see how each is used.

- `review_sandbox_runner` (`monty|eryx`): one engine drawn per pull request, recorded on the run as `sandbox_engine` (`settings.py`, `review/pipeline.py`, `review/runtime.py`, `review/codetools.py`, `review/toolnotes.py`, `sandbox.py`). Other code tools still use `sandbox_runner`.

**Retrospective: keep a finding with no `expected`, leave out bugs in the work itself**
Reading the raw answers of 308 retrospectives: a few findings were silently dropped for a missing field, and some reports were bugs in the reviewed code.

- `src/strataagent/retrospective.py`: a finding needs only `problem`; the prompt limits the subject to tools and harness.

**Follow-up reviews only ask for `thread_updates` when there are threads**
A follow-up with no thread to reconcile was still told to answer in `thread_updates`, which `Complete` does not then offer.

- `src/strataagent/review/followup.py`: the closing ask names threads only when a <threads_to_reconcile> block is there; the rules say what to do without one.

## 2026-12-22 (Etch drawings on the free group)

**Etch's drawing routes accept strata-models' free group, not only exact model ids**
Jonathan: use the free group, not a specific model. `Models` accepts `free`, `free-<size>` and `free:<model>` besides exact ids; `default`, `auto` and URLs stay refused, and the model must still be in `etch-service.json`'s `allowed_models` (put `"free"` there). The run keeps its zero cost cap, and a run that cost anything is never consumed. `docs/deploying.md` shows `["free"]`.

## 2026-12-21 (`claude/round-template-triage-scale`)

**Authoring scale: direct DB pull, batch `round-review` triage, refinement handoff, and overlay draft submission**
Connects `round_template`, `round-review`, `story`, and `lesson` to Flashtap's DB template and overlay HTTP contracts (`docs/tech/code/learning-architecture/review-and-trial.md` §7) with zero Flashtap Python imports.

- `src/strataagent/authoring/kind.py`, `src/strataagent/authoring/runner.py`: added optional `Kind.prepare_brief` hook (runs once before `store_sources`, never on replay), extracted `_prepare_authoring` / `queue_authoring` so HTTP/CLI refinement handoff enqueues worker-ready authoring runs without duplicating `RunSpec` setup, and passed `sess.brief` into `kind.public(...)`.
- `src/strataagent/authoring/kinds/round_template.py`, `src/strataagent/cli.py`: added `parse_revision_selector`, `fetch_template_revision`, and `prepare_brief` to pull starting revisions from `GET /api/v1/templates/{id}` (defaulting to `live` if present else `latest`, or explicit `live` / `latest` / integer `--version`) with `starting_revision` provenance recorded in the run brief; parsed Flashtap's `render-report.json` alongside `render-checks.json` / `kit.json` and passed `--warn-only` to `review-shots.mjs` (tolerating older exit-1 builds when `render-report.json` exists); extracted `_passed_artifact_and_readings`.
- `src/strataagent/roundreview/triage.py` (**new**), `src/strataagent/models.py`, `src/strataagent/migrations/20261221_6cf814a982c1_round_triage_verdicts.py` (**new**), `src/strataagent/server/app.py`, `src/strataagent/cli.py`: added `round_triage_verdicts` table (`UniqueConstraint(template_id, version, content_hash)`), `round-review --templates` CLI + `GET/POST /api/round-review/triage`, `GET /api/round-review/triage/{id}`, and one-click `POST /api/round-review/triage/{id}/refine` / `round-review refine <target>`. Orders already-`live` unreviewed revisions first then `B0 -> B7`; supports `--status`, `--band`, `--only-unreviewed`, `--limit`, `--concurrency`, `--budget`, and optional `--second-model` from a distinct model family to certify `perfect_review` across both model families; classifies every revision into `perfect_review` | `clean_with_notes` | `template_curable` | `upstream_content` | `code_bug`.
- `src/strataagent/authoring/kinds/overlay_submit.py` (**new**), `src/strataagent/authoring/kinds/story.py`, `src/strataagent/authoring/kinds/lesson.py`: added idempotent draft submission to `POST /api/v1/overlays/{id}/versions` when `FLASHTAP_URL` is configured (mirroring `round_template.record_result` with `prepare_session`, persisted candidate/reading lookup, submission artifact dedupe, and `AuthoringChoice.adoption`).
- `web/openapi.json`, `web/src/api.generated.ts`: regenerated API schema and TypeScript client types for the new triage and refinement endpoints.
- `tests/unit/test_round_triage.py` (**new**), `tests/unit/test_overlay_submit.py` (**new**), `tests/unit/test_authoring_round_template.py`: unit and loopback-HTTP coverage for direct DB pull, `render-report.json`, triage ordering/classification/2-family gate/concurrency/budget cap/persistence/HTTP/CLI/refinement handoff, and story/lesson overlay submission.
- `docs/round-review.md`, `docs/authoring.md`: documented batch triage, refinement handoff, direct DB pull, and overlay draft submission.

## 2026-12-21

**Review tools: Grep `patterns` sent as a string, a bad path, ReadFile past the end, Complete errors together**
Fixes problem-report groups #180, #233, #269, #288 and #317 (live store), which cost review runs turns.

- `src/strataagent/review/batching.py`: `patterns` and `reads` sent as a JSON string (the cause of "pattern is required" in #180), with any arguments run into the same string, are read as meant. `src/strataagent/review/mentions.py`: Q&A runs get the same batch arguments.
- `src/strataagent/repotools.py`: `Grep` leaves an unusable entry in `paths` out with a note instead of failing (an error only when none is usable); `ReadFile` with a start past the end shows the last window and says so.
- `src/strataagent/tools.py`: `Complete` returns `status`, `summary` and verification problems together. `src/strataagent/review/tools.py`: `findings` is listed as required in the review's `Complete` schema (the check already refused a `done` call without it; the schema now asks for it on every status, where `[]` is fine).

## 2026-12-20

**PR-stable review profiles and complete pipeline observation**
Jonathan asked for the reviewed realignment of the GitHub reviewer: observe the actual direct pipeline, add off-by-default normal/extended allocation with frozen provenance, and report only defensible real-review outcomes. No live traffic, percentage, budget, paid benchmark or quality-improvement claim was enabled.

- `src/strataagent/pipeline_observation.py` (**new**), `src/strataagent/pipelines.py`, `src/strataagent/store.py`, `src/strataagent/server/app.py`: versioned deterministic/agent attempts on durable checkpoints, including skips, retries, tolerated failures and interrupted work; inspection exposes typed history while legacy absence remains incomplete.
- `src/strataagent/choice_protocol.py` (**new**), `tests/unit/test_choice_protocol.py` (**new**): immutable namespace/subject/options weights, exact hash intervals, ordered names and independent binding result; an explicit miss never silently becomes the first option. Support thresholds, remembered time and follow-up activation are outside this primitive.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261220_3b625ffe274b_link_findings_to_github_reviews.py` (**new**), `src/strataagent/reviewdata/collect.py`: retain and index each inline finding's GitHub review ID. Finding attribution uses that durable attempt identity before commit matching; ambiguous legacy same-head outcomes are unknown instead of bleeding between normal and extended.
- `tests/unit/test_reviewdata_admission.py` (**new**): disabled recording, explicit eligibility, reservation and terminal usage against migrated SQLite.
- `src/strataagent/reviewdata/archive.py`, `web/openapi.json`, `web/src/api.generated.ts`: archive and generated API contracts retain the same observation without inventing historical turns; the generated refresh also carries the backend's previously unrefreshed round-review `words`/nullable `word_change` fields without changing round-review behavior.
- `src/strataagent/review/policy.py` (**new**), `src/strataagent/review/runtime.py`, `src/strataagent/review/pipeline.py`, `src/strataagent/review/profiles.py`, `src/strataagent/settings.py`: exact PR-keyed normal/extended allocation (normal-only default behavior unchanged), validated draw/probability persistence, complete behavior freeze and application to the first as well as resumed/follow-up executions; model, tool and large-PR behavior remain independently configured. Customized normal-only pass, comment or split settings stay custom/legacy so their established behavior and explicit model selector survive first-execution preparation instead of being silently relabelled as the canonical normal arm.
- `src/strataagent/review/dispatcher.py`, `src/strataagent/reviewdata/live.py`: reserve the PR, pipeline and review-data identity before execution; settle one row monotonically with actual usage and explicit admission exclusions, including crash-before-agent and zero-model paths. Failed GitHub posting retains measured usage but stays `terminal: false`, `settled: false`, and `usage_complete: false` until a retry reaches a terminal pipeline outcome.
- `src/strataagent/reviewdata/decomposition.py` (**new**), `src/strataagent/reviewdata/evaluation.py` (**new**), `src/strataagent/reviewdata/cli.py`: inverse-probability sampled JSON summaries with PR-cluster uncertainty, Kish effective PR counts, unresolved/excluded denominators, explicitly defined legacy-incomplete records, and service failures stratified by PR-admission day and resolved model. The comparable ordinary first-pass slice reads the frozen configuration object (two-pass/budget-exempt attempts are not promoted to ordinary), counts a pipeline missing its PR identity as unresolved, and stays separate from service failure; it does not infer quality or drop unresolved costs. Evaluation also retains assignment namespace/config version and comparable execution windows, leaves source implementation release explicitly unknown, computes finding-effective PR counts from the frozen draw weights, and deduplicates ambiguous legacy findings per attempt. Selector/text fallbacks fail rather than silently emit ordinary comparisons.
- `tests/unit/test_pipeline_observation.py` (**new**), `tests/unit/test_review_policy.py` (**new**), `tests/unit/test_pipelines.py`, `tests/unit/test_review_archive.py`, `tests/unit/test_review_compare.py`, `tests/unit/test_review_data.py`, `tests/unit/test_review_dispatcher.py`, `tests/unit/test_server.py`, `tests/utils/review_fixtures.py`: durable lifecycle and malformed-history rejection, legacy result replay without reopening the model, malformed provenance, exact allocation, frozen follow-up/resume, observed/zero usage, inverse-probability and unavailable-quality coverage, including terminal failed versus unresolved service evidence, independent model strata and terminal completion with incomplete cost usage.
- `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`: real default profile settings and explicit round-finding `word_change: null` values keep the typed web fixtures consistent with the generated API; no rendered screen or visual baseline changes.
- `AGENTS.md`, `tests/unit/README.md`, `docs/review.md`, `docs/review-data.md`, `docs/progress.md`: document the machinery, defaults, observation/archive contract, reporting method and current lack of live measured quality. `CHANGELOG.md` records the complete change.
## 2026-12-21 (`claude/review-small-fast`)

**The review harness can use the `small-fast` group**
Jonathan: a review's model call waited 900 s on a slow small model (Savant), so the live harness moves to strata-models' new `small-fast` group (Haiku for now, strata-models #395).
- `review_model` can name `small-fast`: `review.context.is_group` knows it (no `>free` fallback is added to it) and the default `review_context_limits` gain `small-fast=100000`, Haiku's limit.
- The live setting is changed (`strata-agent set review_model small-fast`) once #395 is deployed; the old value was `small|glm-5.3-opencode-go-api>free|claude-haiku-5-5-api>free`.

## 2026-12-21

**Run the full repeated SVG-authored comparison and repair scorer lineage**

Jonathan: carry out the proposed full corpus comparison rather than extrapolating the earlier one-brief smoke. Ran 30 public briefs twice on each of `svg:direct_xml` and `author_svg`, with matched configured free models, prompts, fonts and budgets. Shared authoring met **59/60** runs and legacy **53/60**; mean fidelity was **0.8505 vs 0.8174**, but the median paired difference was **-0.0083**, so this is not a general quality win. Hard-tier differences, no-drawing failures, interruptions and the score-repair limitation are preserved rather than omitted.

- `src/strataagent/diagrams/arms.py`: records planned repeats and distinct launch attempts, lets resumption account for pending roots, selects one terminal attempt per new explicit repeat, and keeps ordinal compatibility for older data. `src/strataagent/diagrams/harness.py`, `authoring_arm.py`, `src/strataagent/authoring/runner.py` and `src/strataagent/cli.py` persist these experiment identifiers and allocate a new attempt from prior roots. Old failed or cancelled attempts stay in the run ledger for provenance instead of becoming extra samples.
- `src/strataagent/diagrams/fidelity.py`: evaluates a completed drawing as a separately budgeted scorer linked by `scored_run_id`, rather than a child whose already-spent authoring turn budget prevents scoring. The scorer still has its own one-turn/$0.50 cap; the author and judge budgets do not grow. Legacy child-lineage lookups remain supported, and source linking is exact, not a substring-only match. The corpus produced ten missing scoring results through the inherited-budget bug; all ten were subsequently fetched with the configured free scorer without changing author/judge results.
- `tests/unit/test_diagram_arms.py`: adds a real spent-turn-budget author, a separately budgeted linked score, scorer one-call enforcement and model-free stored-score readback. `tests/unit/test_diagram_authoring_arms.py`: verifies repeat/attempt persistence on both lifecycle paths, selecting a later real attempt without doubling the planned sample, pending-attempt resume accounting and faithful readback.
- `docs/progress.md`: adds the full 30-brief × two-repeat × two-arm results by tier, matched-model/font/budget checks, paired deltas, exploratory cluster bootstrap and limitations. Four legacy no-valid-SVG failures count as zero fidelity; budgets and judging failures are not silently omitted. Exact repeat reconstruction for two resumed shared plate-boundary roots is explicitly unresolved and the returned-root cohort is preserved rather than falsely claimed as a clean uninterrupted run.
- `docs/diagrams.md`: records repeat/attempt readback and independent scorer provenance. `docs/authoring.md` and `docs/implementation-plan.md`: replace the stale claim that no old/new corpus comparison ran; retain the original diagram loop and future text-kind work. No retirement or lifecycle-only causal attribution follows from these measurements.
- Validation: strict Ruff/format/Pyright/`ty` gate passed after the changes; full unit/integration and independent-review results below are updated to the final revision before commit. No test was skipped, disabled or quarantined.
## 2026-12-21 (Etch drawing requests)

**An opt-in HTTP boundary for Etch: a drawing request becomes an ordinary `diagram_svg` or `diagram_shapes` authoring run, and its status is read from that run**

Etch (jburnhams/strata-etch) owns its pictures and approval; it asks here for a candidate drawing and polls for it. This replaces the earlier half-finished adaptor (#196), which changed the worker loop and could not run.

- `src/strataagent/etch/` (**new**): `contract.py` (the bounded request: a PictureSpec, exact author and judge model IDs, a budget with `max_cost_usd` (0 at first; since raised to a per-request ceiling, see above), a retry limit), `adapter.py` (PictureSpec to a `DiagramBrief`; "A is left of/inside B" between elements also gets a code check, any other relation stays a verbatim judge criterion), `service.py`, `http.py`.
- Routes under `/api/etch/drawings` (submit 202, read, cancel, retry, consume), mounted only when `etch-service.json` in the app home sets `enabled`, a non-empty `auth_token` and `allowed_models`; every route needs the bearer token. A misconfigured enabled service fails at startup, never opens.
- Free models only: the author and judge must be exact IDs in `allowed_models` (no groups or fallbacks), the run has a token-sized cost cap, and a run that cost anything is never consumed. (Superseded: a request may now set a cost ceiling per attempt; retries each get the ceiling.)
- No worker change: the run is started low priority and parked, and a worker resumes it like any authoring run. A candidate is only ever `candidate_unapproved`; Etch stores it and approves it by a human.
- `src/strataagent/models.py` and a migration: `etch_requests` (idempotency key, request digest, the authoring run, attempts, cancel and consume bookkeeping). Status is derived from the run and its passing candidate, never stored.
- `tests/unit/test_etch.py`: configuration, auth, idempotency and clash, allow-list, succeeded/failed/cancelled, retry limits, a paid run refused, one receipt per drawing, and the brief. A passing `diagram_shapes` run yields the SVG it draws; a repeated relation does not break the brief; a concurrent identical request stops its duplicate run.

## 2026-12-21 (`claude/round-template-authoring`)

**Phase 4B: universal `RoundTemplate` JSON authoring, verification, kit review, and draft submission**

Add the `round_template` authoring kind speaking Flashtap's DB-backed `RoundTemplate` CLI/HTTP contract without importing Flashtap, while keeping `round_spec` registered so historical TOML authoring runs remain readable and replayable.

- `src/strataagent/authoring/kinds/round_template.py` (**new**) and `src/strataagent/authoring/kinds/__init__.py`: register `round_template` (`schema_version = 1` JSON artifact, exact-replacement patches, `capabilities` + template sources discovery via `GET /api/v1/templates/capabilities` or `flashtap templates capabilities --json` and `flashtap kinds sources --template-file`/DB fallback, fast edit-turn `code_checks` gate via `POST /api/v1/templates/verify` or `flashtap templates verify --mode draft --seeds 200 --json` formatting `stage:code`, JSON Pointer `path`, `step`, `seed`, `message`, and `hint`, DB-backed kit capture via `flashtap kinds kit --template`/`--template-file` + `flashtap templates save` into a throwaway `FLASHTAP_HOME` with no `FLASHTAP_SPEC_FILES` + `review-shots.mjs` render-check parsing + blind `round-review`, and idempotent draft submission via `POST /api/v1/templates/{id}/versions` recording `author="strata-agent"`, `author_run_id`, `note`, and `review_summary`).
- `src/strataagent/authoring/kinds/round_spec.py`: mark as legacy TOML kind superseded by `round_template` while preserving full read/replay compatibility for stored runs.
- `src/strataagent/roundreview/kit.py`, `src/strataagent/roundreview/harness.py`, `src/strataagent/roundreview/saved.py`: add `kind_id`, `kind_name`, and `steps_of` helpers so `round-review` reads both legacy (`mode`/`name`/`levels`) and template-style (`id`/`title`/`steps`) kits.
- `src/strataagent/cli.py`: add `--flashtap-url` to `strata-agent author` (stored privately as `_flashtap_url`, never shown to the model) and mention `round_template` in help text.
- `docs/authoring.md`, `docs/round-review.md`, `web/src/screens/AuthoringRunScreen.tsx`: document the `round_template` workflow and human promotion on Flashtap `/kinds` instead of `adopt.py`.
- `tests/unit/test_authoring_round_template.py` (**new**): covers capabilities loading (CLI and loopback HTTP), sources fallback, `VerificationReport` issue formatting/gating, review-kit wiring (`--template-file`, `--template`, `templates save`, no `FLASHTAP_SPEC_FILES`, render-check sidecar and `kit.json` parsing), `review`/`sanity` readers, idempotent draft submission over loopback HTTP, end-to-end `run_authoring` + `rebuild_session` replay, and backward compatibility with stored `round_spec` runs and template-style `round-review` kits.
- Follow-up review fixes: `round_template.py` pins the effective Flashtap URL (or `""` when unconfigured) in `prepare_session` (persisted via `dict(sess.brief)` in `authoring/runner.py`), preserves explicit env removals in `_flashtap`, rejects malformed verifier responses (including HTTP 400 error envelopes lacking boolean `ok`/list `issues`), emits blocking `RENDER_CHECKS_INVALID` errors for corrupt or unrecognized `render-checks.json`/`kit.json` payloads, repairs missing `AuthoringChoice.adoption` on existing-receipt retries, and submits the persisted `AuthoringCandidate` plus full `AuthoringReading` rows on recovery; `worker.py` retries standalone terminal authoring runs stuck in `finalizing`; `roundreview/saved.py` stores legacy `mode`/`name` aliases on template-style `round-kit` artifacts for older readers during rollback/mixed deploys.

## 2026-12-20 (Pragmatic authoring consolidation)

**Measure legacy and shared SVG authoring as paired diagram arms**

Continue the authoring migration by making the promised old/new SVG comparison runnable in the existing comparison harness, without changing the accepted authoring contract or treating one smoke run as a corpus-quality result.

- `src/strataagent/diagrams/authoring_arm.py` (**new**) runs the shared `DIAGRAM_SVG` kind under the comparison's model, custom-font and budget choices, converts its persisted candidates/readings into the ordinary diagram result, and recovers code problems, quality, unapproved drawings, judge counts and stalled complaints without another model call. `src/strataagent/authoring/runner.py` records the comparison experiment in the initial run context so an interrupted run can be resumed. `src/strataagent/diagrams/arms.py` adds `author_svg` to paired execution, fidelity scoring, experiment filtering, resume/readback and unscored-result handling; `src/strataagent/cli.py` names it in the command help.
- `src/strataagent/authoring/kinds/diagram_svg.py`: per-comparison font files now travel as private `_font_files` run metadata for checks, renders, judging and replay, rather than being lost or shown to the author. `diagram_shapes.py` and `authoring/svg_tools.py` use the same resolution so selected tools agree with the kind.
- `tests/unit/test_diagram_authoring_arms.py` (**new**): real legacy/shared runs over the same brief and scripted external models compare acceptance and fidelity; a grounded repeated complaint exercises its re-ask, stalled blocked result and unapproved fallback, plus candidate/ledger readback without further model requests. A separate kept-but-not-finished case distinguishes judge approval from passing the completion gate, so a valid approved drawing is neither discarded nor mislabelled unapproved when a run ends unfinished.
- Follow-up review fixes: `src/strataagent/diagrams/authoring_arm.py` uses the comparison-specific `diagram_arm.author_svg` template so ordinary `author diagram_svg` runs cannot leak into reports, resume or scoring. `src/strataagent/authoring/tools.py` puts each reader's verdict and re-ask count at the start of the compact result. Its count recovery excludes local position reversions without a model call, including a truncated local-revert prefix, preserves a clipped re-ask's numeric prefix, and reports only the latest valid complaint, with a malformed-latest-result fallback to only the final persisted reading. `authoring_arm.run_diagram` now also rejects the same resolved model as author and judge, as the legacy comparison path always has. `tests/unit/test_diagram_authoring_arms.py` adds an ordinary-run isolation case and a local-revert case, plus truncation and newer-nonstalled-verdict transitions.
- `docs/authoring.md`, `docs/diagrams.md` and `docs/implementation-plan.md`: document `diagram-arms ... --arms svg:direct_xml,author_svg --experiment authoring-parity`, its persisted comparison semantics and the remaining live-corpus/retirement work. `docs/progress.md` adds a one-brief free-model smoke: both arms finished and met the brief in 3 turns, with fidelity 0.8700 legacy against 0.8467 shared, 20,152 against 26,103 whole-tree tokens, and list cost $0.002964 against $0.003422. Charged cost was $0 on both arms. This exploratory n=1 is not a general quality ranking and retires nothing. The original diagram entry point remains live; no paid evaluation or multi-corpus quality conclusion is included here.
- Validation: `uv sync --locked --extra engines` installed the declared Eryx/QuickJS test runners. `scripts/check` passed lint, formatting, strict Pyright and `ty`, with **1,710 unit tests passing** and **95.02% total coverage** against the unchanged 95% floor. `uv run pytest tests/integration -n auto` passed **14 tests**, and `uv run strata-public-check` passed for the tree and wheel. The new comparison adapter has **97% focused coverage** over eleven comparison tests. No test or check was disabled.

**Repository review: restore kind-local state, and fix SVG replay and judge instruction boundaries**

Address the first completed review findings on `strata-agent#188`, including the state-restoration defect found by the next review stage, without changing the shared authoring or approval contract.

- `src/strataagent/authoring/tools.py`: sandbox undo now records and restores `Session.state`, instead of writing a non-existent `runtime` attribute while leaving kind-local cache replacements behind. The existing artifact, approval and candidate rollback is retained.
- `src/strataagent/authoring/kinds/redraw.py`: forwards the raw stored complaint to the legacy judge's one formatting step, rather than formatting it again and nesting the repeated instruction.
- `src/strataagent/authoring/svg_tools.py`: applies the filtered diagram-brief decoder when replay needs an empty source. Private tool/source state does not enter the diagram schema, and invalid briefs return a tool error rather than escaping validation.
- `src/strataagent/authoring/kinds/vectorise.py`: model fallbacks point at the canonical legacy arm map; explicit arm-specific models still win. `src/strataagent/authoring/runner.py`: removes the redundant `ToolContext` construction so tool preparation and replay share the same context.
- `tests/unit/test_authoring.py`: the rollback test exercises the interpreter-independent undo helper with accepted/rejected writes and a replaced kind-local cache entry; the existing real sandbox integration also checks an actual failing program leaves artifact, version and state unchanged. `tests/unit/test_authoring_adapters.py`: compares candidate history with its earlier snapshot, rather than with itself, and applies a recorded SVG part through private-kind metadata and verifies a malformed persisted brief is returned as a tool error without a candidate. `tests/unit/test_authoring_redraw.py`: verifies the legacy step receives the raw complaint once before its own formatting. `tests/unit/test_authoring_svg_contracts.py`: checks both invalid input and a fully labelled valid drawing, and verifies the vector fallbacks use the canonical arm defaults.
- `docs/authoring.md`: records those rollback, filtered replay, repeated-complaint and vector-default boundaries. `docs/still-redraw.md`: corrects the former standalone redraw entry point to the current `author redraw` lifecycle and generic retrospective. The earlier `CHANGELOG.md` claim that generic write/edit default off is corrected: they are enabled unless a kind explicitly opts for domain-only mutation.

**One authoring lifecycle for text, raw SVG, structured shapes, redraw and vectorisation**

Jonathan: run the taxonomy process, update agent-design and its site design, then do the code. Follow the practical engine choices rather than forcing a common patch format, reader roster or experimental profile. Paired design change: `DEC-KEEL-AUTHORING-MECHANISMS` (accepted).

- `src/strataagent/authoring/kind.py`: adds `ToolBinding`, optional starters and `prepare_session`, declared `extra_tools`, generic write/edit enabled by default with an explicit opt-out for domain-only mutation, and record-only finalization.
- `src/strataagent/authoring/diagnostics.py` (**new**): shared repeated-complaint comparison, considered re-ask thresholds and verdict normalization. `src/strataagent/diagrams/judge.py` uses its helpers. `src/strataagent/diagrams/review.py` and `src/strataagent/redraw/judge.py` can pass that considered instruction through the existing model-service readers.
- `src/strataagent/authoring/session.py`: stores kind-local deterministic runtime state, selected tool configuration, replayable mutators and complaint progress; a reverted candidate that is equivalent to the approved one preserves its good-enough completion evidence, and later negative verdicts cannot unsettle that approval.
- `src/strataagent/authoring/tools.py`: common commit helpers for generic and selected tools, one reader implementation that records repeat/re-ask counts and restores stale readings, full state rollback after a failed sandbox program, optional write/edit groups and selection frozen in the run context. `src/strataagent/tools.py` gets the public `ToolGroup.get_spec` used by those adapters.
- `src/strataagent/authoring/runner.py`: `prepare_session` before binding, deterministic starter records, full complaint/re-ask replay, optional pipeline/parking/source initialization parameters, terminal `record_result` after both inline and worker-resumed terminal runs, and transition of a parked saved record to terminal only after domain finalization.
- `src/strataagent/authoring/svg_tools.py` (**new**): adapters for raw SVG, structured shapes and shared redraw pixel tools through the revision and replay contract. It also supports explicitly selected `draw_section` via recorded part effects and `specialist_part` through the existing strata-models role plus `specialist.fit`; the latter proposes a fitted part without an artifact mutation, is placed by deterministic `set_part`, and does not replay the model call. A successful section also persists the complete structured effect JSON with its tool and run identity, so reconstruction over the engine’s 2,000-character bound uses that artifact, not clipped text or another model call; missing full output fails without fabricating content. `src/strataagent/authoring/kinds/diagram_shapes.py` (**new**) adds a `Drawing`-based kind sharing the diagram checks/reviewer. `src/strataagent/authoring/kinds/diagram_svg.py` adds selected SVG tools and public brief/font accessors; `src/strataagent/diagrams/harness.py` may initialise a supplied drawing. `src/strataagent/authoring/kinds/redraw.py` composes the upstream pixel contract with richer replay/group declarations and adds the no-progress reader safeguard; two unused transitional reference accessors are removed because pixel tools now provide their reference reads. `src/strataagent/authoring/kinds/__init__.py` registers the new kinds. The retired redraw harness is not restored.
- `src/strataagent/authoring/kinds/vectorise.py` (**new**): direct and scene kinds preserving the deterministic baseline, exact region/proposal history, direct metric-best selection, residual and fit operations, and read-only spawned inspection without replaying model calls. `src/strataagent/vectorise/agent_harness.py` exposes baseline and terminal-record helpers and retires the private synchronous old driver after matched comparisons while preserving historical rebuild and approval paths.
- `tests/unit/test_authoring.py`, `tests/unit/test_agent_harness.py`: completion-equivalence, starter/tool replay, complaint/re-ask/stall resume, approval replay and paired legacy/unified comparisons using actual SVG/fitted candidates.
- `tests/unit/test_authoring_adapters.py` (**new**): failed mutations create no candidate, successful changes use the common revision transaction, and declared context and replay modes cannot conflict.
- `tests/unit/test_authoring_svg_contracts.py` (**new**): real structured drawing patches and renders, invalid artifact/config refusal and recovery for a missing vector source.
- `tests/unit/test_authoring_svg_tools.py` (**new**): real raster rendering, selected SVG/reference tool surfaces, named-shape edits, recorded sections and deterministic reference tracing followed by ledger reconstruction. This includes multi-part SVG groups over the engine’s 2,000-character event bound, restored from their full originating-run artifact with no model client, plus an explicit missing-artifact refusal. `src/strataagent/authoring/svg_tools.py` retains the bounded event for explanation only: it is not the sole record of a model-driven section.
- `tests/unit/test_authoring_finalization.py` (**new**): real vector fit/render/replay failures immediately before recording, and after committed recording/approval but before terminal bookkeeping. A fresh-session worker resumes from `finalizing`, retains the candidate lineage and exactly one run-specific approval, and makes no renewed external-model call.
- `tests/unit/test_vector_historical.py` (**new**): original-task tools write real ledger entries (successful, failed, read-only and rollback calls); rebuilds restore exact scene lineage. Historical worker finalization preserves the same candidate and approval without duplication. Replaced source is refused, a failed direct submission blocks `no_candidate`, and old arm-tool selection works without bringing back the duplicate execution driver.
- `tests/unit/test_authoring_validation.py` (**new**): model-role requirements, frozen/rejected tool surfaces, missing sources and detached workers, malformed replay verdicts and recorded parts, complaint ignores, legacy result metadata, and the specialist model boundary using real `specialist.ask`/`fit`, safe argument rejection and no artifact mutation on failure. Older baseline client errors (`mcp_client`) and missing/unreadable SVG paths likewise award no candidate, and temporary input images are cleaned up on failure.
- `src/strataagent/vectorise/agent_harness.py` adds idempotent result lookup for the originating run's existing gate, shared by the authoring callback and historical worker finalization.
- `README.md`, `docs/authoring.md`, `docs/diagrams.md`, `docs/still-redraw.md`, `docs/implementation-plan.md` describe selected tools, durable `finalizing`, starter and auxiliary-state replay, and why availability does not establish better quality. All LLM responsibilities stay through strata-models; SVG/reference primitives stay shared in strata-python. No unnecessary new UI component or model gateway was added.

- `web/openapi.json`, `web/src/api.generated.ts`: regenerated by `uv run strata-agent openapi` and `cd web && npm run api-types` for current main's round-review `WordChange` addition, which entered through the clean fast-forward and had not updated its generated contract. `web/src/mocks/fixtures.ts`: the two older findings explicitly use the contract's nullable `word_change` with no proposal, rather than fabricating word-list edits; no unrelated UI behavior is introduced.
- `web/package-lock.json` was unchanged; locked Node 26 dependencies were installed locally so the web typecheck, lint and coverage gate can verify those generated types and fixtures without making environment changes part of the implementation.

Validation: `scripts/check` (1,695 tests passed; coverage 95.0049%, floor unchanged), `uv run pytest tests/integration -n auto` (14 passed), `uv run strata-agent openapi --check` and `cd web && npm run api-types:check` (committed contract matches server types), and `uv run strata-db check` (SQLite and Postgres migrations run, match, and downgrade cleanly). The focused PostgreSQL batch passed 94 tests. `cd web && npm run typecheck && npm run lint && npm run test:coverage:gate` passed type checking and lint, with 97 tests and its source-coverage floor. Generated OpenAPI/Web types and the nullable round-review fixture are included. Cross-OS and remote-review checks belong to the implementation PR and are not claimed as already run. Targeted SVG and vector suites exercise real render, region, corpus and replay paths. The paired fitted-scene check is evidence for that case, not a universal or multi-corpus quality claim. Existing text and diagram harnesses remain during comparison; the old redraw harness is retired upstream in #186. no test was skipped or disabled.


## 2026-12-20 (`dependabot/uv/python-fce31d1c81`)

**Tracing moves to vtracer 1.0's `Config` API**
vtracer 1.0 removed `convert_raw_image_to_svg`, so the baseline sweep stopped at `vtracer:default` and the contour fallback could not trace.
- `pyproject.toml`: the floor is `vtracer>=1.0.0`, the first release with this API.
- `src/strataagent/vectorise/vtrace.py` (**new**): `config_options` turns a preset's params into `Config` keywords and `trace_png` builds a `vtracer.Config` and calls `convert_bytes`. The presets keep their recorded `colormode` spelling (`binary` stays `binary`, anything else is `color-cluster`); an explicit `clustering` wins.
- `backends.py` (the vtracer adapter) and `fitters.py` (the contour fallback) both trace through it.
- `tests/unit/test_vtrace.py` (**new**): `config_options` for both colour modes and `clustering` over `colormode`, plus an end-to-end trace of every preset.

## 2026-12-20 (`dependabot/npm_and_yarn/web/web-6aca185a30`)

**The web group's bumps build: vite alias follows vite-plus, Storybook 11 gets its builder**
`vite-plus` 1.10 wants `@voidzero-dev/vite-plus-core` 8.4.2000, but the `vite` alias and its override still pinned 8.3.8001, so every `vp` command refused to start; and Storybook 11 imports `@storybook/builder-vite` from `storybook`, but npm nested the copy that `@storybook/react-vite` pulls in out of its reach.
- `web/package.json`, `web/package-lock.json`: the `vite` alias and its override are `vite-plus-core@8.4.2000`; `@storybook/builder-vite` ^11.0.7 is a dev dependency. Lint, typecheck, the 97 web tests, the Storybook build, `vp build` and `api-types:check` pass; the visual baselines are regenerated by the baselines workflow for the lucide-react and playwright bumps (`test:visual`).
## 2026-12-20

**Redraw kind has the pixel tools; the old redraw task is removed** (`claude/redraw-pixel-tools`)
Jonathan: port then delete. `Kind.extra_tools` and `Kind.replayed_tools` (generic engine) let a kind offer its own tools; the Redraw kind offers `colours`, `sample_colour`, `set_white_point`, `trace_parts`, `trace_pattern`, `fit_lattice`, `list_shapes`, `compare` and `check_positions` from `redraw/pixeltools.py` (moved from the old harness, labels now drawn in the bundled font), the ones that change the drawing replayed on a rebuild. Removed: `redraw/harness.py` (`run_redraw`, its tools `add_shape`/`edit_shape`/`remove_shape`/`judge`/`rollback`, `Complete` gate, after-run analysis), the `strata-agent redraw` command and the worker's redraw workload branch; its tests moved to the kind or the library tests. The `strata-agent retrospective` command stays.

**Redraw kind: `text` shapes are drawn** (`claude/redraw-text`)
Jonathan: look at the text first. In the live run the author said `text` was not usable: the prompt did not list it, and the render was given no font file, so a label drew blank (a render draws a label only in a font it has). The kind now names `text` and renders in the bundled font. The old `strataagent.redraw` harness renders without a font file too and has the same blank-label behaviour.

## 2026-12-19 (`claude/review-retrospect-picker`)

**Redraw kind on the authoring engine** (`claude/redraw-kind`, generic engine + kind)
`strata-agent author redraw BRIEF.json` runs the redraw task's plain profile (shapes added, edited and removed; render shown after each change; the task's pairwise judge in both orders) as a keep-revert kind. Generic: `Kind.reference(brief)` is stored and shown to the author as the run's first image. Not carried over: the pixel tools and the retrospective.

**Which finished PR reviews get a retrospective: failed ones, new kinds of tool error, and a small random share** (`review_retrospect*` settings, the worker)
Jonathan: decide going forward which reviews to analyse, from a sample. The 61-review sample (errors first, 2026-12-19, 117 reports) showed: a review with tool errors files about twice the reports of one without (2.5 against 1.2 a run, more of them serious); failed reviews file few reports but the novel ones (provider quota and API errors); and the common themes saturate (`ReadFile` line forms, `Grep` and `Complete` are 74 of the 117).
- `reviewretro.py` (**new**): `pick` chooses, newest first within each kind and at most what is left of the day's allowance: every review that failed or ran out of budget; reviews with a tool error whose signature (tool and error text, numbers and quoted parts removed) no review analysed in the last 14 days had, one review per new signature, most errors first; and `review_retrospect_random` percent (default 3) of the rest by a hash of the run id. `AutoRetrospect` is the worker step: every 5 minutes at most, up to 5 analyses a pass, on a thread of its own, a failure waited out for 10 minutes.
- `settings.py`: `review_retrospect` (default true), `review_retrospect_model` (default the free group, Muse Ember preferred), `review_retrospect_per_day` (30), `review_retrospect_random` (3). `worker.py` (`tick(review_retrospect=...)`), `cli.py` (`worker` passes it).
- `web/openapi.json`, `web/src/api.generated.ts`, the Settings fixtures and two server tests carry the four new settings.
- Review fixes: the window of analysed runs is read once per pick (an analysis's spec, with its transcript, once per process, kept by the worker step), candidates are read as id and status only (a review's spec holds its diff), and only analyses of PR reviews count against the daily allowance and the seen errors (a manual retrospective of a diagram run no longer uses it up).
- A started analysis counts as analysed even when the model failed (as `retrospective.analysed` always did), so a review is never retried in a loop.
- Tests: `test_reviewretro.py` (signature, the picks and their order, new-error dedupe, the daily allowance, the random share, the worker step with and without a thread, off by setting, back-off, the settings).
## 2026-12-18 (`claude/review-errors-retries-stats`)

**Review stats: tool, model and agent errors with their retries** (the status comment and the Reviews page)
Jonathan: a review that finished "clean" after six failed tool calls should read as what it was.
- `review/friction.py` (**new**): `Friction`, summed from the agent runs of a review's pipeline run (each run's digest, its `llm_error` events, and a second run of the same stage). `review/status.py` adds `Errors (retries): tool 6 (2), model 1 (3), agent 0 (0)` after the token line; `review/listing.py` and `GET /api/reviews` carry `friction` per review; the Reviews page shows it (`web/src/screens/ReviewsScreen.tsx`, fixtures, `openapi.json`, generated types, visual baselines).
- `llm.py`: `LlmResponse.retries` and `LlmError.retries` count the client's waits and resends (a restart, an overloaded provider, a lost job, a fallback), tallied per calling thread because parallel reviews share one client; `engine.py` records them on the `llm_response` and error events and in the run digest.
- Docs: `docs/review.md` ("Errors and retries in the review stats"). Tests: `test_review_friction.py`, `test_engine.py`.
## 2026-12-18 (`claude/lenient-line-windows`)

**ReadFile accepts a line window however a model writes it** (`[340, 380]`, `(a-b)`, `lines 4-5`, `[4, 5]`)
Jonathan: be lenient where the intent is clear, strict with a helpful error otherwise. The retrospective of 61 PR reviews found 24 reports of `ReadFile` refusing `[a, b]`-style windows, each costing a turn.
- `repogit.parse_window` (**new**): the one parser for a `lines` argument: `120-160`, `120:160`, `L120-L160`, `120-`, `120`, with optional brackets or parentheses or a `lines` prefix, the integer 120 and the list `[120, 160]`. `repotools._window` (ReadFile) and `repogit._line_range` (blame) both use it, so a spelling that works in one works in the other.
- A window that parses as nothing (a list of three, strings, a dict) is refused with the caller's own value in the message; it no longer reads the whole file silently.
- Tests: `test_repogit.py` (every spelling, `[4]`, `120-`, invalid values refused, blame with the new spellings).

## 2026-12-18 (`claude/post-clean-review-summary`)

**The review summary is posted even when there are no findings** (`ReviewRuntime.post_clean` now defaults on)
Jonathan: a review that found nothing left no trace on the pull request, so a quiet PR looked the same as one the reviewer never reached.
- `review/pipeline.py`, `tests/utils/review_fixtures.py`: a review with nothing to post posts its summary with "No findings." (the `post_clean` default is on); `docs/review.md` says so.
- `review/post.py`: when findings existed and every one was held back (repeats, low confidence, the cap), the summary says "No new findings." before the held-back count instead of "No findings." (found in the review of this PR).
- Tests: `test_review_pipeline.py` (a clean review posts), `test_review_post.py` (all held back says "No new findings.").

## 2026-12-19 (`claude/diagram-review`)

**The diagram kind uses the reviewing judge**
Jonathan: some of the diagram task's extras are worth porting; no new evals, decide from the data we have.
- `authoring/kinds/diagram_svg.py` (**kind-specific**): the judge reader is the task's reviewing judge (`diagrams.review.review_step`) instead of the pairwise one: 0 of 47 judgements unverified against 13 of 65 (eval 2026-12-19, `diagram-judge-review`). Decided from the stored evals, nothing re-run: ported only that; not ported, on the earlier ladder and layout evals (inspect tools worse; layout-first, specialist and SVGThinker starts no better than the agent alone; code-mode profile no better than plain XML at the same cost): part tools, code mode, profile ladder, sections, specialist.
- `docs/authoring.md`, `tests/unit/test_authoring_diagram_svg.py`.

## 2026-12-19 (`claude/review-report-problem`)


**Authoring runs offer code mode on a proportion of runs** (generic engine)
Jonathan: code mode shows what tools an agent would like, so offer it on some runs as the review agent does. The setting `authoring_code_mode` (`off|python` by default) is drawn per run and recorded in the run context; `run_python` has host functions to read and change the artifact. ReportProblem, which was in every run, is now offered to a share of runs too (`authoring_report_problem_share`, default 15%), drawn and recorded the same way.


**The PR reviewer can file problems with its own tools, for a share of reviews** (`review_tool_shares ReportProblem=10`)
Jonathan: do we have problems raised from the code review agents? There were none: the PR review agent (1,521 runs) had no `ReportProblem` tool, no prompt about it, and no after-run analysis. A first `retrospective` run over 61 recent reviews (errors first) filed 117 reports (`ReadFile` line ranges written as `[340, 380]`, `Complete` refusing findings on files outside the diff, many narrow `Grep`s). Use the per-option shares to turn it on for a part of the reviews going forward.
- `review/shares.py`: `ReportProblem` is a default-off tool (`DEFAULT_SHARES`), like `run_python`; `strata-agent set review_tool_shares ReportProblem=10` offers it to about a tenth of the pull requests (drawn once per pull request, recorded in the run's `tool_draws`), and alternatives split them (`ReportProblem=10|ReportProblem=30`, `review/choice.py`).
- `review/pipeline.py`: the review's tools include `make_report_problem_tool()` before `Complete`; the share withholds it from the rest. `review/toolnotes.py`: its prompt note (what to report, not code defects, evidence, two or three at most) is added only when the tool is offered.
- Tests: `test_review_shares.py` (default off, share, note), `test_review_pipeline.py` (withheld by default, offered with its note under a share); two existing shares tests count the new default.
- Not turned on: the setting stays as it was until Jonathan picks the share.

## 2026-12-19 (`claude/txn-probe`)

**A layout arm no longer holds a database transaction open while a specialist draws**
The layout step read its run back and then asked the specialist model (up to 15 minutes to load and draw) with that read's transaction still open, so the database's 2 minute idle-in-transaction limit cut the connection (seen on the SVGThinker layout arms). It commits first, like every other model call. A probe over all 316 diagram tests found no other model call made inside a transaction.

## 2026-12-19 (`claude/diagram-kind`)

**The svg diagram arm is a kind of the authoring engine, and the engine learns three things for it**
Jonathan: port diagrams onto the one engine.
- `authoring/kinds/diagram_svg.py` (**new, kind-specific**): the svg arm in its plainest profile as a keep-revert kind. Brief = `DiagramBrief`, artifact = `{"svg"}`, the task's code checks and its blind pairwise judge. `strata-agent author diagram_svg BRIEF.json --models author=... judge=...`. The diagram task is unchanged and stays the live path; the part-wise tools, code mode, profiles, sections, specialist and reviewing judge are not carried over.
- `authoring/kind.py`, `session.py`, `tools.py`, `runner.py` (**generic engine**): `Kind.criteria_for(brief)` (criteria that depend on the brief), `Kind.render` (the author is shown the artifact as a picture after every change), `Reader.wants_context` (a reader gets the run's tool context and model client). The session keeps the run's client, also after a rebuild by the worker.
- `tests/unit/test_authoring_diagram_svg.py` (**new**), a generic-engine test in `test_authoring.py`, `docs/authoring.md` (fourth kind and the three additions).

## 2026-12-19 (`claude/diagram-judge-review`)

**The diagram judge as a reviewer: the SVG is the code, so the judge reads the diff** (`--judge-review`, svg arms, off by default)
Jonathan: the drawing loop is write, edit, review, repeat; the judge should have the full SVG if it wants it, plus a high-resolution render it can crop.
- `diagrams/review.py` (**new**): `review_step` runs a read-only reviewer child run (`diagram.review`) given the list the picture must get right, the element-by-element diff, what the code checks measured on the approved and the candidate drawing, both renders, and refs to the two sources, the line diff and two high-resolution renders. Tools: `Read`, `Grep`, `InspectXml`, `InspectImage` (any crop of a high-resolution render) and `Complete`. It returns the same `Judgement` the pairwise judge does; one verdict, no swapped order, so no `unverified`; a reply that is no verdict is asked for once more. With `--judge-cites` a complaint that copies no line of the list is dropped.
- `diagrams/svg_harness.py` (`handle_judge`, `SvgSession.judge_review`, `new_session`, section child sessions), `diagrams/harness.py` (`_context` records `judge_review`, so a replay rebuilds the same session; `run_diagram` refuses it off the svg arm), `diagrams/arms.py`, `cli.py` (`strata-agent diagrams ... --judge-review`).
- Why: the pairwise judge sees two PNGs only, so small real edits (a font size, an invented arrow removed) come back `same` or, when the two orders disagree, `unverified`, and are reverted; its complaints sometimes contradict the brief or a measurement. Not measured yet: the arm is compared with the pairwise judge on the corpus before it becomes the default.
- `harness.judge_cost`: the run's `judge_cost_usd` counts the reviewer's child runs as well as the pairwise judge's (the review of this PR found the reviewer's spend was left out).
- Tests: `test_diagram_review.py` (verdict parsing, the diff and measurement text, keep, revert, citing, a retry, two failures, the arm check, child runs recorded).

## 2026-12-18 (`claude/cluster-nonblocking`)

**The report grouping no longer holds up the worker while it waits for the GPU**
Found at the first deploy of #170: the worker's grouping step embedded 405 reports through strata-models, where the low-priority `text-embed` job waited behind a running video-enhance job (up to two hours), and the worker's pass, which also drives queued runs, waited with it. Grouping was switched off (`strata-agent set cluster_reports false`) until this deploys.
- `merge_named`: embeds first and only then resets `merged_into` and deletes stale group vectors, so a failed embed (the commit before the wait made the earlier writes permanent) leaves the previous merge links as they were; test `test_a_failed_embed_leaves_the_earlier_merge_links_alone`.
- `reportclusters.AutoRefresh(session_factory=...)`: the refresh runs on a thread of its own, one at a time; a pass starts it and returns, and a pass that finds it still running does nothing. A failure (including one opening the session or in the cheap checks) is logged and waited out as before. Without a factory it still runs inside the pass (tests, `worker --once`).
- `cli.cmd_worker` passes the shared session factory (`db.sessions()`) for the long-running worker.
- Review round: the transaction is ended before the embedder is called (`_store_vectors` commits, then reads its rows again), so the database's idle-in-transaction timeout cannot kill a refresh that waits hours in the GPU queue; the worker wiring is tested (`worker` without `--once` passes a session factory) and so is a failing check inside the thread. Not changed: on the SQLite fallback the grouping thread and the pass use two engines (a locked write is logged and backed off, as any grouping failure is); the live store is Postgres.
- Tests: the pass returns while the embedder blocks and no second refresh starts; a failing refresh, a session that cannot open and a failing check each back off.

## 2026-12-19 (`claude/judge-review-default`)

**The reviewing judge is the default for the svg arm** (`--no-judge-review` for the pairwise judge)
Jonathan: "Default now", after the comparison on the live database (experiments `judge-review-2026-12-19/pairwise` and `/review`): every run met its brief with either judge, but the pairwise judge wasted about 1 judgement in 4 (13 `unverified`, 3 `same`, 1 `worse` of 65; the reviewer: none `unverified`, 1 `same` of 47) at similar quality and cost.
- `diagrams/harness.py` (`run_diagram(judge_review=None)`: unset means the svg arm reviews and the shapes arm judges pairwise; the context records the resolved value for every svg run; a replay of a run recorded before this reads a missing value as pairwise, so old runs replay as they ran), `diagrams/arms.py` (unset passes through; asking for it on a shapes arm still raises), `cli.py` (`diagram` and `diagram-arms` take `--judge-review/--no-judge-review`).
- Tests: `test_diagram_review.py` (the default, the opt-out, the old-run replay); `tests/utils/diagram_support.py` (`run` and the new `pairwise_compare` opt out, because the other diagram tests script the pairwise judge).
- Review fix: the two `diagram-arms` CLI tests that script the pairwise judge now pass `--no-judge-review`.
- `docs/diagrams.md`: the reviewer is the default; the pairwise judge is what `--no-judge-review` and the shapes arm use.

## 2026-12-19 (`claude/stories-kind`)

**The story task is a kind of the authoring engine**
Jonathan: port stories, lessons, diagrams and redraw onto the one engine (lessons done in #175).
- `authoring/kinds/story.py` (**new, kind-specific**): brief = the story spec, artifact = the story JSON, patch = the story task's `edit_story`. The code checks, blind judge, sanity reader, structure reader and their pass rules are the story task's own functions. The blind judge's gate (no blocker, every answer as the key) is applied in the reader, since a pass rule sees only the verdict. One model may fill author, judge and sanity (Jonathan, 2026-12-18), the story task still demands three. `strata-agent author story SPEC.json --models author=... judge=... sanity=...`. The story task is unchanged and stays the live path.
- `stories/harness.py`, `stories/sanity.py` (**generic reader fixes**, found by the first all-Haiku run): the blind judge gets 8000 tokens (strata-python fixes 3500, which a verbose model overruns: an empty answer), the sanity schema is closed for the Anthropic API and gets 3000 tokens (was 900).
- `tests/unit/test_authoring_story.py` (**new**), `docs/authoring.md` (third kind).

## 2026-12-19 (`claude/lessons-kind`)

**The lesson task is a kind of the authoring engine**
Jonathan: port stories, lessons, diagrams and redraw onto the one engine; lessons first.
- `authoring/kinds/lesson.py` (**new, kind-specific**): brief = the lesson spec, artifact = the lesson JSON, patch = exact replacement in it. The code checks, the curriculum judge, the sanity reader and their pass rules are the lesson task's own functions, so a lesson passes here when it passes there (the judge's coverage of every claim, wrong version and example is applied in the reader; the code check also requires `status` to be `draft`). The one difference is deliberate: one model may fill author, judge and sanity (Jonathan, 2026-12-18), the lesson task still demands three. `strata-agent author lesson SPEC.json --models author=... judge=... sanity=...` (one model may fill all three). The lesson task's harness is unchanged and stays the live path; its readers got the fixes below.
- `lessons/readers.py` (**generic reader fixes**, found by the first all-Haiku run): the sanity schema is closed (`additionalProperties: false`, the Anthropic API refuses an open object), the sanity reader gets 3000 tokens (was 900) and the judge 6000 (was 2500; a verbose model was cut off mid-JSON).
- Live run, all Haiku, animal diets: run 1 failed on those two reader faults (nothing to do with the lesson); run 2 passed the gate (8 versions) with a four-claim lesson that has no code problems. The old stored lesson runs were not kept (per-run homes), so there is nothing to replay; the check is the same spec through both paths.
- `tests/unit/test_authoring_lesson.py` (**new**), `docs/authoring.md` (second kind).

## 2026-12-18 (`claude/draw-harness-fixes`)

**Two harness bugs behind the biggest open problem reports of the diagram draw runs** (24 reports on the label refusal, 38 on `Complete`)
Jonathan: look at the biggest problem clusters, then fix the real ones.
- Section labels (`brief.py`: `DiagramBrief.element_labels`, `section`): a section sub-agent was told "The brief lists no labels, so draw no text" unless the parent listed labels, so a tile whose description says "box 1 H" could not carry `1` or `H` (periodic-table runs). A section now prints the brief's labels its own elements name, as whole words or phrases (`1` is not found in `10`; a label of two characters or fewer must match in case), plus any it is given.
- `Complete` gate (`redraw/judge.py` `settles`; `apply_judgement` in the redraw, shapes and svg harnesses and their replays): a step the judge could not tell from the approved drawing (`same`) and called good enough was reverted and its "good enough" thrown away, so `Complete` was refused with "did not say the approved drawing is good enough to stop" although the judge said so. Such a verdict now settles an approved drawing; `worse` and `unverified` still do not, and nothing approved yet is never settled.
- `docs/diagram-briefs/corpus/t5-periodic-table-20.json`: the colour key now names its seven families (the palette has seven; the brief said six and had no `Metalloid` label).
- Triage on the live service: the 185 `diagram.specialist` "model has no chat role" reports were made on 15 Dec while specialist arms were first built; since #125 a specialist's drawing is a bare recorded run, so they were marked resolved.
- Tests: `test_redraw.py` (a reverted `same` verdict settles; `settles` table), `test_diagrams_svg.py` (the svg session), `test_diagram_profiles.py` (section labels).

## 2026-12-18 (`claude/authoring-page`)

**An Authoring page: every version an authoring run wrote, what each reader said and what changed**
Jonathan: the candidates page was the next open item after the Round spec kind went live.
- `authoring/saved.py`, `GET /api/authoring` and `/api/authoring/{id}`: runs with their result, and a run's brief (hidden keys removed), models, the sources it was checked against, each version with its text, a unified diff from its parent, each reader's summary and problems (findings listed as `severity (category): title`), scores and the proposed or chosen version.
- Web: Authoring in the nav, `/authoring` (list) and `/authoring/:id` (versions, readings, diffs); read only, adoption stays a person's (`flashtap kinds adopt`). `openapi.json` and generated types follow.
- Tests: `test_authoring.py` (a saved run read back, a reading's shape, 404), `web/tests/integration/AuthoringScreen.test.tsx`. No visual baselines: the Round reviews page has none either.

## 2026-12-18 (`claude/cluster-reports`)

**Problem reports and learnings grouped by what they say, so one issue is one line** (`strata-agent clusters`, the Issues page, the worker)
Jonathan: see whether embeddings cluster the retrospective findings well (strata-models has a role for it), and if so make it automatic.
- Measured first on the 405 open problem reports (docs/progress.md, 2026-12-18): bge-m3 `text-embed` vectors, average-link at 0.85 cosine similarity, read by hand: each large group was one issue. About 150 reports were one bug (a model with no chat role assigned to `diagram.specialist`), but spread over about 15 groups because they name different models and pictures.
- **new** `reportclusters.py`: `average_link` (a pure function of the vectors, so it does not depend on the order reports arrived in: a greedy nearest-centre step was measured and did), `match_identities` (a regrouped group keeps the id and title of the old group it shares most members with), `embed_missing`, `regroup`, `name_clusters` (a model names groups of two or more from their six members nearest the centre, ten groups to a call, and again when a group has grown to 1.5 times the size its title was written for), `merge_named` (the second level: titles and summaries of named groups are embedded and grouped at 0.8, the oldest group of a set is the issue, the others carry `merged_into`; on the 405 reports 169 landed in one issue and the rest stayed apart), `list_clusters` / `get_cluster` / `set_cluster_status` (resolve an issue's reports in one go) and `AutoRefresh`, the worker's step (works only when a report has no vector or a group needs a name; after a failure it waits ten minutes).
- `models.py`: **new** `ReportCluster` and `ReportVector` (float32 bytes like `rd_embeddings`; also holds the second level's vectors under kind `group`); **new** migration `report_clusters_and_vectors`. Nothing is added to `problem_reports` or `learning_candidates`.
- `settings.py`: **new** `cluster_reports` (default true), `cluster_similarity` (0.85), `cluster_merge_similarity` (0.8), `cluster_title_model` (`claude-haiku-5-5-api`).
- `worker.tick(cluster_reports=...)`; `cli.cmd_worker` passes `AutoRefresh`, so the running worker groups new reports as they arrive. Tests that call `tick` do not, so none needs a model service.
- `cli.py`: **new** `strata-agent clusters [list|refresh|resolve|reopen|set-status]`. `server/app.py`: **new** `GET /api/clusters`, `GET` and `PATCH /api/clusters/{id}`. `reviewdata/hints.strata_embedder` takes an `app` name.
- `web/`: **new** Issues page (`ClustersScreen`, Problems and Learnings tabs, a row action resolves or rejects the whole issue), nav entry, mock handlers, fixtures, story, integration test; `api.generated.ts` and `openapi.json` regenerated. The visual baselines for the new story are not made here (`update-visual-baselines.yml` writes them on the CI runner).
- Review round (one automated review): `clusters resolve`/`reopen` use the status that fits the group's kind (rejected/candidate for learnings) and say which id is missing; `merge_named` no longer deletes the other kind's group vectors (and cleans up with fewer than two named groups) and shares `_store_vectors` with `embed_missing`; a naming answer that skips a group counts as a failure so the worker backs off instead of asking every pass; `pending` and `unnamed` are counts, not a read of every report, and sit inside `AutoRefresh`'s guard; tests for the `_similarity` setting, the nearest-centre title, ten-group batches, both kinds, and the status the Learnings tab sends.
- Not done: a learnings run on real data (the live store has 10 candidates, too few to judge); linking an issue to the PR that fixed it; showing an issue's member reports on its own page (the Problems page lists them).

## 2026-12-18 (`claude/learnings-fixes`)

**The ten candidate learnings, fixed where they come from** (story runs, artifact tools, the line-crossing check)
Jonathan: address the learnings, that is, fix them in the appropriate places (nine were rejected as learnings because they are harness behaviour, not facts to put in a prompt).
- Learnings 5-8 (story runs, 14 Dec; problems 20, 21, 22, 24, 25, 26): a model said `judge`, `sanity` and `structure` were not granted and called `Read` with made-up refs instead. They are granted (run 945's prompt lists them). `stories/harness.py`: `write_story`, `edit_story` and `check` answer with `next` ("Code checks are clean. Now call the tools `judge`, `sanity` and `structure` (no arguments) in one turn") when the code checks are clean and a check is still needed; the system prompt says they are tools of their own, called by name with no arguments, and that `Read` and `Grep` cannot run them.
- Learnings 2-3 (`Grep` with no ref; problem 9): `artifacts.parse_artifact_ref` adds `REF_HINT` to an empty or invalid ref: "Read and Grep open an artifact by the ref a tool result gave you; other tools (a checker such as `judge`) are called by their own name." This is on the error every model reads next, in every harness.
- Learning 1 (sanity budget; no matching problem): the budgets were already in each result (`sanity_left`); the system prompt now states them (judge 8, sanity 6, structure 6, from the constants) and says to finish the visible fixes before asking again.
- Learning 4 (the judge asked for 14-16 word key-fact sentences against a limit of 10; problem 10): the cause was in the spec (see the correction below); the author is also told to write key facts inside the words-per-sentence limit from the first draft, plain, with the subject named.
- Learning 9 (a cross drawn as one `<path>` to dodge "lines cross"; problem 244 is a related report): `diagrams/universal._is_mark` does not count two short lines (at most 12% of the picture's width, within a factor of two of each other) that cross near both their middles: a plus or X drawn on purpose. Long lines, and a line that meets another near its end, still count. `_canvas_width` reads the viewBox or width.
- **Correction to the line above on learning 4:** the judge did not ask for long sentences. Run 911's spec had key facts of 13 to 16 words against a limit of 10 and the rule is that a key fact is stated unchanged in its own sentence, so the spec contradicted itself (the code check only tests the `must_say` words, so it passed until the judge read the whole fact). `stories/harness.spec_problems` lists such facts and `run_story` refuses the spec before any turn is spent; the spec's maker (the model-written specgen) must shorten them.
- Learning 10 (Flashtap Matching, steps 0-1, the big picture is the target tile): Jonathan confirmed the picture-to-picture match is intended at those steps; rejected, no change.
- Tests: `test_stories.py` (the `next` hint, the prompt), `test_artifacts.py` (the hint on every refused ref), `test_diagram_universal.py` (marks and `_canvas_width`).

## 2026-12-18 (`claude/judge-stall`)

**No progress: the same complaint again makes the judge look again, and a third time lets the author stop** (svg arms)
Jonathan: a run needs a way to see it is stuck: when the judge gives the same finding as last time, reprompt it to reconsider or rephrase, or let the author complete saying no more progress is possible.
- `judge.finding_key` / `same_finding`: a complaint (a verdict that is not good enough) is the same as the last when its words match in order, or are at least 80% alike, and neither adds or drops a negation (a reversal is not a repeat).
- The second time in a row, the judge is asked once more (same pictures, told its last complaint and to look again and say it differently, or call it good enough if it is met or not on the list) and the author is told to do something different or check the complaint holds. The third time the result says `stalled`: the author may end with `Complete(blocked)` (not `done`, whose gate still needs every requirement met and the judge's go-ahead) saying what is left and why. Kept in the judge result (`finding`, `finding_repeats`, `verdicts`) so a replay restores the count; the extra verdict counts against the judgement cap and in `DiagramResult.judgements`.
- `DiagramResult.stalled` and `ArmRow.stalled` name the complaint a run stopped on; such a run is `blocked`, never `met`, and told apart from a plain give-up and from a budget stop by that complaint.

## 2026-12-18 (`claude/arms-db-retry`)

**A database connection cut during an arm run is asked again, and past the retries is an infra row**
Jonathan: two rows of the last experiments died on `IdleInTransactionSessionTimeout` and were never retried (only a failed model call was).
- `arms.compare`, on a `DBAPIError` (the server ended the connection: a transaction left idle past its limit, a restart), tries it again `INFRA_RETRIES` times (on a new session when parallel; the shared one after a rollback when serial); after that the row is `infra` (left out of the arm's denominators) instead of a miss. A cut after the author's run was made is not asked again (that would pay for the whole run twice): the row is `infra` with its `run_id`, readable with `rows_from_db`.
- Not done: finding what holds a transaction open for over two minutes (the live server's limit) during a slow model call; the retry only makes the comparison survive it.
## 2026-12-18 (`claude/judge-cites`)

**A judge that must cite: a complaint counts only when it quotes a requirement** (`diagram-arms --judge-cites`, svg arms)
Jonathan: of the briefs no arm gets accepted, two were blocked by judge complaints the brief never asked for (a key entry for a grey, links the brief does not list); try a judge that has to cite the rule or part of the spec behind each finding.
- `diagrams/judge.CITED_PROMPT`: the judge copies the line of "what the picture has to get right" that its worst part breaks into `citation`, and says good enough when it cannot.
- `redraw/judge.ground`: after each order's answer, a complaint (`good_enough` "no") whose citation is not a line of the rubric it was given (case and spacing aside; a quoted part of at least 12 characters counts) is dropped: that order says good enough, `worst_part` is cleared and the complaint is kept as `ungrounded` (shown to the author as `ignored_complaint`). `Judgement` gains `citation` and `ungrounded`.
- The flag is kept in the run's context (`judge_cites`), so a replay judges the same way; section sub-agents inherit it. Off by default; for the shapes arm it is refused.
## 2026-12-17 (`claude/run-plan-page`)

**The run page shows what a diagram run started from: the starting picture, the steps before its first turn, and the parts**
Jonathan: the agent page should show the intermediate steps and the images and descriptions used.
- `GET /api/runs/{id}/plan` (`diagrams/plan.py`): the starting drawing (the part `draft` the author began from, rendered on the brief's canvas and stored once), the steps before the first turn (the layout a planner wrote, the descriptions of the parts, the overview, or the description a one-go drawing came from: what each model was sent and answered) and the parts drawn by agents of their own (their final drawing and a link to each run). Empty for a run that started blank. The steps are found through the runs linked to the author's run, or, for runs made before they were linked, by the brief and the experiment.
- The run page has a section "Plan before the first turn" (hidden when there is nothing); `diagram-export` takes its starting picture and steps from the same code, and its manifest `before` now also covers the parts and gold arms.
## 2026-12-18 (`claude/site-update-svg-review`)


- Features are now shown as implemented, partial, prototype or not started, following agent-design's stricter rule (every clause of the accepted design found in code and tested): 0 implemented, 12 partial, 13 prototype, 4 not started. The Architecture page lists what each non-complete feature is missing (the records' new `missing` lists); the overview, the gaps document and the generator follow.

**GitHub Pages: full details of the code review and SVG drawing work, data driven, with the pictures**
Asked for (owner): update the GitHub pages with full details of the recent work, the code reviews and the SVG drawing; give details of all the evals and findings, make it data driven, and include many examples from the SVG work, good and bad.
- `site/src/pages/MemoryPage.tsx`: new "Designed but not built" section: the adopted memory design (stores, notes, search, moderation, consolidation) has no code; only capture, the after-run retrospective and promotion exist. The generated data now includes the three new memory feature records and the corrections to the older ones (agent-design pull request 65); the overview's feature counts and the site test follow the data instead of fixed numbers.
- `site/scripts/build_data.py` (**new**): writes `site/src/content/evals.generated.json` (30 evaluation records from agent-design, machine paths removed), `features.generated.json` (29 implementation records), and `drawing.generated.json` (28 experiment arms from the `diagram-report --out` files, the model-search table, and a gallery of 29 pictures from a `diagram-export` with each run's fidelity and the strict scorer's own words, read from the run database). The pictures are reduced and copied to `site/public/gallery/` (**new**, 1.8 MB).
- `site/src/pages/DrawingPage.tsx` (**new**, route `/drawing`): the task and the five-stage run, why a strict score, the 29 pictures in five groups (where it works; scenes scored down; labelled diagrams whose leader lines stop on an outline; specialists alone; same brief from three starts), the experiment tables (specialists, plans and starts, sandbox engines, judge that cites), the model search, the three evaluation records in full, and what is not known (no person has judged the pictures; the author changed between batches).
- `site/src/pages/EvalsPage.tsx`: all 30 records with a filter, each with its setup, every metric as bars or a table, failures and limits; a table of what each of 20 evaluations changed and what the repository did (8 adopted, 1 reverted, the rest left off or not adopted); the first back-test kept under "Where it started" with its caveats brought up to date.
- `site/src/pages/ReviewPage.tsx`: what changed after the first version (profiles, large-PR split, resume, options drawn per pull request, tools from sandbox use, context routing), the evidence (two bar charts and nine record cards), and the review data store (6,450 pull requests, 17,893 items, 757 strata-agent runs, findings by reviewer with the caveats); the tool table now includes History and the current ReadFile, Grep and ListFiles options.
- `site/src/pages/ArchitecturePage.tsx`, `OverviewPage.tsx`, `siteData.ts`: feature counts and rows are read from the records (**of 29: 0 implemented, 12 partial, 13 prototypes, 4 not started**, under agent-design's stricter rule; the page said 15 of 23 from 2026-12-09), the overview says what the engine now does (drawing, authoring), recent findings replace the three December first-week ones, `FINDINGS` (new) holds the finding and decision rows, the footer says which pages are generated.
- `site/src/components/charts.tsx`, `EvalCard.tsx`, `src/content/evals.ts`, `drawing.ts` (**new**); `site/tests/site.test.tsx` covers the new page and the generated content.
- `site/src/pages/MemoryPage.tsx` (**new**, route `/memory`; asked for after the first push): the memory loop (ReportProblem, Retrospect, RunDigest, promotion and injection), the three trial findings (reuse -33% to -39% turns and cost on six runs; caveat wording 2/2 to 0/2; agents do not report what they do not call a bug), and the live counts from the records on 2026-12-18 (187 retrospective runs, 10 candidate learnings and none promoted, 376 problem reports all open, nearly half of them one setup fault), with the honest reading that triage, not capture, is the bottleneck. `MEMORY_DATA` in `siteData.ts` holds the snapshot.
- Agent against design (asked for after the first push): `site/scripts/build_data.py --decisions` writes `decisions.generated.json` (35 records) and the features file now carries design status, evidence level and the full note; the Architecture page has a new "design against the code" section (a design-status by implementation-status by evidence table, the 11 features not fully built with what is missing, the 8 decisions that cite no feature record, and every decision with its features and evaluations). `--gaps-doc docs/agent-design-gaps.md` refreshed that doc's counts (it said 15 of 23 from 2026-12-04; the records now say 13 implemented, 9 prototypes, 2 not started of 24) and rewrote its feature table; its decisions section is marked as older.
- `AGENTS.md`, `README.md`: how to regenerate the data and the rules for the gallery.
- Not in the pictures or tables, because no record holds them: the first tool-ladder result (its database was not kept) and the live review configuration comparison (too few reviews per arm yet). The layout record (`EVAL-DIAGRAM-LAYOUT-START`) is from an open agent-design pull request (#60) and is marked so on the page.

## 2026-12-18 (`claude/round-spec-sanity`)

**Authoring: one model may fill every role; the sanity reading no longer fails on what a template cannot fix**
Jonathan: the different-models rule is too strict and unevidenced; Haiku (or Gemini Flash, GLM 5.3) for these runs.
- `runner.check_models` only requires a model for the author and each reader; the same model may fill all of them (the roles have different prompts). docs/authoring.md and the tests follow.
- Harness: a kind may set `min_versions_before_giving_up`; `Complete(failed|blocked)` is then refused (with what to do) until that many versions were tried. Round spec sets 3: a Haiku author gave up after one version, wrongly saying the spec could not change `show`. `make_complete_tool(check_every_status=)` runs the kind's check for every status.
- Round spec kind: review findings in the categories speech, distractors, variety, visual and other (the pool's words and pictures and the one template every word shares; no spec edit cures them) no longer fail the review; the sanity reading passes when its four answers (clear, nothing given away, feedback teaches, safe and true) all hold, whatever else it doubts (Haiku failed a spec on household objects and a "van" label, which are the pool's). The author prompt lists what cures the usual findings (`show = ""`, a `wrong` line without {label}).
- Sources (generic): `Kind.sources(brief)` names supporting material from another repository; the harness stores each as an artifact, lists it in the author's first message with why it is relevant and its `artifact://` ref (the author uses `Read` and `Grep`, no new tool), gives a reader the sources it names as `_sources`, and records them in the run's context. Round spec (specific): Flashtap's `kinds sources` supplies the kind dossier and the word table; the prompts tell the author to read them first and the wording check to check words against the table (needs flashtap 0.119.0).
- Round spec kind: the sanity prompt does not fail a plural or article slip that only some words cause (the prompt is one template for every word), and the author is told not to chase it. The sanity answer allows 3000 tokens (Haiku ran out at 900). The sanity schema sets `additionalProperties: false` (the Anthropic API refused it without, so a Haiku sanity reader never ran). The first live run failed only on "Where is the scissors?".

## 2026-12-18 (`claude/round-spec-kind`)

**The first real authoring kind: a Flashtap round written as a spec file, and `strata-agent author`**
Jonathan: convert the rounds to specs, then agents to create, edit and judge them; one engine for every kind (docs/authoring.md).
- `authoring/kinds/round_spec.py`: brief `{mode, request}`; artifact `{"toml": ...}`; patch = exact replacements. The code check is Flashtap's sweep (`flashtap kinds check --spec`, 300 seeds per step); readers: `review` (kit and screenshots made from the candidate, from a throwaway server that draws it (`FLASHTAP_SPEC_FILES`), then the round-review agent; a blocker or major finding fails it) and `sanity` (a model reads sample rounds and the lines each tap says, for children). Models passed in: author, review (Haiku), sanity, all different. Needs a Flashtap checkout with its venv and `web/node_modules` (`authoring_flashtap_dir`).
- `strata-agent author KIND BRIEF.json [--models ROLE=MODEL ...] [--out F]`; settings `authoring_model` (default Sonnet), `round_spec_review_model` (Haiku), `round_spec_review_solver_model`, `round_spec_sanity_model`, `authoring_flashtap_dir`.
- `web/openapi.json` and `test_server.py` follow the five new settings.
- `tests/unit/test_authoring_round_spec.py` (patches, verdict rules, the sweep's answer, kit and screenshot steps with the processes doubled) and the command in `test_authoring.py`.
- Adoption (the Flashtap PR that adds the file, bumps the template version and re-records parity) is a person's and is not built yet.

## 2026-12-17 (`claude/gold-start`)

**Gold start: a description of the finished picture drawn once, as the author's starting drawing** (arm `svg@gold:<model>`)
Jonathan: the gold layout is meant to show the potential of a good initial layout: describe the final drawing simply (main shapes, layout, colours), draw that in one go with an LLM and with a specialist, and start the agent from it.
- `diagrams/gold.py`: the brief's `overview` (written backwards from a finished drawing with `diagram-overview --drawings`) is drawn once by `<model>` (a name starting `svgdraw-` is a specialist; any other an LLM asked for the SVG, one stored `diagram.gold-draw` run, one retry) and fitted as the part `draft`; the author is told it is a one-go drawing with no labels and little detail. The description itself is taken out of the brief the author reads, and the drawing call is linked to the author's run for its cost. Not a method (the description comes from a result): the bound on what a good start gives.

## 2026-12-17 (`claude/components`)

**The picture built from its parts: each element described and drawn on its own, the author assembles** (arms `svg@parts:<planner>[+<specialist>]`, `svg@partsfull:...`)
Jonathan: break each spec into component parts, a specialist for each (or a full agent each, from a generated sub-spec), pass the outputs to the agent to assemble, combined with a layout.
- `diagrams/components.py`: the planner places each element in a box (`layout.py`); one stored `diagram.components` run writes a self-contained description of every element (no neighbours, background or words); each element is drawn alone, by the specialist after `+` (fitted into its box as `draft__<id>`) or, with no specialist, by a full agent run of its own on a one-element brief that stays in the box (the arm's author and judge, 8 turns); the parts become the group `draft` the author starts from and is told to assemble. An element that cannot be drawn is left to the author.
- `parts:` writes the descriptions from the brief the author reads; `partsfull:` from the whole brief, the judge's specification included (the answer key: an upper bound, not a method).
- Every layout, description and part-agent run is linked to the author's run, so the arm's cost, seconds and steps include them.
## 2026-12-17 (`claude/authoring-engine`)

**One authoring engine for any kind of artifact, with candidates kept (v1, no real kind yet)**
Jonathan: universal create/edit/judge agents, where only the spec and inputs differ (stories, lessons, redraw, diagrams, then Flashtap round specs); design in `docs/authoring.md`, pattern in agent-design §4j.
- `src/strataagent/authoring/`: `kind.py` (a `Kind`: brief, artifact and patch form, code checks, `Reader`s, score, judgement mode `gate` or `keep_revert`; `register`), `session.py` (the artifact, the latest reading of each reader on its hash, the gate, the last passing text, the approved version in keep-revert mode), `tools.py` (write, edit, check, one tool for each reader, `Complete` behind the gate), `runner.py` (`run_authoring(kind, brief, models=...)`: the author and every reader with a model must differ, passed in and never shown to the models; rebuild from the ledger; result stored as a draft artifact), `candidates.py` (every candidate saved with parent, patch, readings, scores; the passing one with the best total proposed; `choose` records a person's pick), `kinds/` (empty: the kinds register here).
- `models.py` and a migration: `authoring_runs`, `authoring_candidates`, `authoring_readings`, `authoring_scores`, `authoring_choices`. `worker.py` rebuilds a run with workload `authoring`.
- Review fixes: `runner.finalize_run`, called from the worker's `_finish`, keeps the candidates and the draft of a run the worker finished after a restart (`run_authoring` never saw it end); a rebuilt reading carries the ledger's recorded summary of the verdict, not an empty one; the proposal test now has two passing candidates and a higher-scoring failing one.
- `tests/unit/test_authoring.py`: 14 tests with two fake kinds (gate, keep-revert): the gate, a stale reading after an edit, a run that never passed, reader budgets, the models rule, hidden brief keys, revert, proposal and choice, rebuild after a restart, a reader asked with no transaction held open.
- `docs/authoring.md`: status updated. The story and lesson harnesses are untouched; they port later, one at a time, once the engine reproduces their gate decisions.

## 2026-12-17 (`claude/layout-start`)

**An overview in the brief, written with the spec or backwards from a drawing, and an export that keeps the intermediate pictures**
Jonathan: try writing a simple layout overview with the spec as part of the brief; and work backwards from the agent's finished drawings to a layout description as the best case; and show the layout prompts, intermediate and final results in the strata-models evals.
- `DiagramBrief.overview` (empty by default): shown to the author in `to_text` as "Layout overview".
- `diagrams/overview.py` and `strata-agent diagram-overview CORPUS --out DIR --model M [--tier] [--experiment] [--drawings DIR]`: copies the corpus with an overview in each brief, from one stored run each. Written with the whole brief (the judge's specification included; the overview states a plan, no check or fact), or with `--drawings` backwards from a finished SVG, from the drawing alone, no labels or details.
- Review fixes (layout arms): the layout calls are linked to the author's run so `tree_cost` counts them in the arm's cost, seconds and steps; a `layout:<planner>+<specialist>` arm tells the author the draft is that specialist's drawing (not a block sketch); a line block may run left or up; a shape outside `SHAPES` is a box; an unknown fill is the ink (as the specialist path does).
- `diagram-export --rename EXPERIMENT:ARM=NEW`; the export writes `<brief>.start.svg/.png` for an arm that began from a picture (a specialist's or a layout sketch), and each drawing's manifest entry has `start` and `before` (the layout the planner wrote and the words a specialist drew from, or the overview and what wrote it); a brief's `overview` is left out of the exported spec.

## 2026-12-17 (`claude/round-review-judge-scalar`)

**Round review: a place answer may name a lone piece without a list**
Asked for (owner): more round reviews. Solvers answered an Order round with `{"first": "n0", ...}`; the judge read the string as a list of characters, so every blind solve of every place round "disagreed with the key".
- `roundreview/kit.py` `judge`: a string for a place counts as that one piece.
- `roundreview/harness.py`: Solve and Listen commit before their slow model call. Slow reviewers and solvers (Muse Ember, Gemini) held the step's transaction open past the 120 s idle-in-transaction timeout, so the server ended the session and the run stayed `running`.

## 2026-12-17 (`claude/context-routing`)

**Context-aware reviews: limits per model, size-weighted routing, and compact / switch / compact then switch**
Asked for (owner): route probabilistically on key features, give each model a context limit (lower for Haiku), compact when approaching it, switch to a larger-context model for the rest of the run when compaction keeps being needed, and randomise the cope method over real reviews so they can be compared.
- `engine.py`: `ContextPolicy` (cope, limit, ladder of larger-limit models, thresholds); before each request `cope_with_context` reads the last answer's measured context (`context_of`: the provider's input count already includes cache reads) and compacts at 80 % of the limit (stubs old tool results, `compact_history(force=True)`), switches one rung up at 90 % (`switch`), or after repeated compactions or when nothing is left to stub (`compact+switch`). The model moved to, the limit, the peak and the switches are kept in run state and survive a continued run; events `compaction` and `context_switch`.
- `review/context.py`: the limits table (default Haiku 100k, GLM 150k, `small` 200k), cope parsing, the peak predictor (ln peak on ln lines and ln files, a GLM shift; fitted on 441 reviews, R2 about 0.1, so weak) and `pick_weighted`.
- Settings: `review_context_cope` (`off` default; `a|b` alternatives drawn once per pull request, hashed like the other options), `review_context_limits`, `review_context_route` (scales each `review_model` alternative's chance by its chance of staying under its limit, floor 5 %; a model is never excluded).
- Recording: `rd_review_runs.peak_context`, `compactions`, `switches` (migration `3b9c1d5e7a24`); the configuration records the drawn cope and, when routing, the model the run really drew. The Review configurations page and `review-data compare` gain peak (median k tokens), compactions and switches columns and show the cope in the tools label. `review-data peak-fit` refits the predictor from the store.
- Status comments name the model only when it is known before the pull request is sized.
- `docs/review.md`, `tests/unit/test_review_context.py`, `tests/unit/test_engine.py`, `tests/unit/test_review_compare.py`.

## 2026-12-17 (`claude/review-compare`)

**`strata-agent review-data compare`: the review configurations used on real pull requests, side by side**
Asked for (owner): with evals off, judge options from real reviews: which combinations were used and their time, cost, findings count and third-party findings.
- `src/strataagent/reviewdata/compare.py`, `cli.py`: one row per arm (model asked for, model that served it, tool shares/reveal drawn): reviews, pull requests, failed, median minutes, mean turns, list cost, findings found and posted, third-party inline findings on the same head, share of ours resolved, mean changed lines; `--by-size` splits by changed lines; `--json`, `--since`, `--third`.
- Failure columns: failed (ended failed), stale (the head moved), errors (agent runs that ended in an error, by kind: quota refusal, outage, empty answer, context, other), retried (errors a later attempt recovered).
- Web: a Review configurations page (`/reviews/arms`, `GET /api/reviews/arms`) with the same columns; a row links to the Reviews page filtered to that arm (`model`, `served_by`, `tools`, `size`, `since` on `GET /api/reviews` and `/summary`), and the failed count to its failed reviews.
- `docs/review-data.md`, `tests/unit/test_review_compare.py`, `web/tests/integration/ArmsScreen.test.tsx`.

## 2026-12-16 (`claude/round-review-audio-optin`)

**Round review: audio is opt-in, and notes at every level.** Jonathan: pre-recorded sounds like /t/ are known correct and tiny clips are mishard, so the model should not listen to them; sounds should not go to the model by default (a voice fault is a separate concern, what matters is what the round is told to say); where a kind would benefit audio can be included; and the prompt should take optional instructions at different levels.
- `roundreview/harness.py`: `audio` (default off) removes the `Listen` tool, its gate and its prompt text (`system_prompt(audio)`); with it, `Listen` skips `source: recorded` lines and clips under `MIN_LISTEN_SECONDS` (0.5 s), and neither is demanded by the gate (`_listenable`).
- `roundreview/kit.py`: `notes_block` (run, kit, step notes into the first message), round and step notes and "pre-recorded: known correct" in `render_blind`. `cli.py`: `--audio`, `--note`, `--note-file`.
- `docs/round-review.md`; `tests/unit/test_round_review.py` (6 new). Flashtap's kit adds `source` (flashtap #207).
## 2026-12-16 (`claude/model-fallback`)

**A named model can carry a fallback (`glm-5.3-opencode-go-api>free`): when it refuses for quota, or is out of service, the call is asked again of the fallback group**
GLM reviews failed for hours with "OpenCode quota is at its reserve" because strata-models never moves a named model, and `medium:glm` could reach a paid model.
- `src/strataagent/llm.py`: `with_fallback`/`split_fallback`; `StrataModelsClient.complete` retries once on the fallback after a quota refusal or an infrastructure failure (other failures are raised); `preferring` keeps later turns on the fallback's model once it has answered.
- `docs/review.md`, `tests/unit/test_llm.py`.

## 2026-12-16 (`claude/bench-scripts`)

**The ReviewBench driver scripts live in the repository**
Asked for (owner): the scripts that ran the review experiments belong in strata-agent with a how-to.
- `bench/` (**new**): `arm2.sh`, `fill4.sh`, `rejudge8.sh`, `judge-ember.sh`, `score.py`, `paired.py`, `bysize.py`, `by_language.py`, the set index files and `README.md`; paths come from `REVIEWBENCH` (default `~/code/reviewbench`) and the code under test defaults to this repository. `docs/review.md`.
- `src/strataagent/review/bench.py`: the findings file also carries `diff_chars` and `files` (the pull request's size) for `bench/bysize.py`; review findings fixed in the scripts (headers, the duplicated list-price formula, per-run PR counts, an empty size bucket, the README's account of `fill4.sh`). `tests/unit/test_review_bench.py`.
- Evaluation runs are off for now (no free tokens): options are tried on real reviews with `a|b` alternatives.

## 2026-12-16 (`claude/retry-api-503`)

**A provider's "API 503" is waited out like "HTTP 503"**
GLM 5.3 reviews failed in a burst on 2026-12-16 with `OpenCode API 503: Inference admission is unavailable` and were recorded failed with no wait, because only "HTTP 503" and "answered 503" counted as the provider being busy.
- `src/strataagent/llm.py`: "API 503" counts too, and so does a provider's "API 429/5xx" as an outage (infrastructure: the review is carried on, not recorded failed). `tests/unit/test_llm.py`.

## 2026-12-17 (`claude/layout-start`)

**A layout sketch can be the author's starting drawing: `svg@layout:<model>`**
Asked for (owner): specialist drawings are poor alone yet the agent does better starting from one than from a blank page, so try the arrangement alone: one model call turns the brief into where each element goes, in simple shapes, and the author refines that.
- `src/strataagent/diagrams/layout.py` (**new**): `task_text` (the brief as the author reads it, never the judge's specification), `parse` (lenient JSON, one block per element id), `to_svg`, `draft` (one `diagram.layout` run per attempt, one retry, fitted to the canvas at its own scale as the part `draft`).
- `src/strataagent/diagrams/arms.py`: an arm `svg@layout:<model>` (or `svg:<profile>@layout:<model>`) starts from that model's layout; `src/strataagent/diagrams/harness.py` words the author's first message for a sketch rather than a specialist's picture.
- `svg@layout:<model>+<specialist>`: the layout is turned into words (each element, how big, where) and that specialist draws the picture from them; the author starts from that drawing.
- `tests/unit/test_diagram_layout.py`.

## 2026-12-16 (`claude/replay-fidelity`)

**A run is rebuilt from its ledger even when its model reuses call ids or a result was cut short; a run that failed before its first turn is infrastructure, not a miss**
Found in the model search: every drawing a Gemini author made scored 0 and the GLM runs (a model id with no chat role) scored 0 too.
- `src/strataagent/diagrams/harness.py` (`rebuild_session`): a call takes the next result recorded under its id, in order, instead of the last one, so a model that numbers its calls from the start each turn no longer gets an earlier call's refused write replayed against a later call's success ("write_svg failed on replay"); a `run_python` result the ledger kept cut short has no digest to compare, so the check is skipped instead of failing the rebuild.
- `src/strataagent/diagrams/arms.py`: a run that failed with no turns is infrastructure (`_infra_failure`, rows rebuilt from the database), left out of its arm's means and the search's scores instead of counting as 0.
- `tests/unit/test_diagrams_svg.py`, `tests/unit/test_diagram_arms.py`.

## 2026-12-16 (`claude/unapproved-fallback`)

**A diagram run the judge approved nothing in now returns its best-checking drawing, flagged unapproved**
Asked for (owner): when the author stops blocked, failed or out of budget, still use its best result, and flag it as unapproved. (A run with approved drawings already returns the last approved one, which the judge only moves forward on an improvement.)
- `src/strataagent/diagrams/harness.py`: `best_unapproved` picks, of the versions the run drew, the one the code checks find least wrong (problems plus missing elements; the latest wins a tie; a page with none of the brief's elements is no result) and stores it as `diagram_svg_unapproved`; `finalize` uses it when nothing was approved (`DiagramResult.unapproved`, a note starting "UNAPPROVED", `approved` stays false), `latest_unapproved` reads it back.
- `src/strataagent/diagrams/arms.py`: `ArmRow.unapproved`; blocked runs are rebuilt and scored like the others (a row with an unapproved drawing is never `met`). `src/strataagent/diagrams/export.py`: blocked and failed runs are exported, the manifest marks each drawing `unapproved`.
- Review fixes: a replay that diverges no longer loses the result (no fallback instead); the fallback is recorded in the run's outcome (not by artifact kind, which an identical drawing from another run would keep) and worked out once; a blank page is no result even for a brief with no elements; the budget note no longer claims an approved drawing; docstrings and `docs/diagrams.md` updated.
- `tests/unit/test_diagrams_svg.py`: the fallback, the drew-nothing case, rows, rebuilt rows and the export flag, and a run that cannot be replayed.

## 2026-12-16 (`claude/review-model-split`)

**`review_model` can split the live reviews between models**
Asked for (owner): try the non-free GLM 5.3 through the OpenCode API on live reviews as well. Read as an A/B on a share of pull requests next to the `small` group, not a replacement; the live setting is unchanged until the owner says.
- `src/strataagent/review/modelshare.py` (**new**): `parse`, `canonical`, `pick`. `review_model` is one id (as before) or ids separated by `|` (`small|glm-5.3-opencode-go-api`), drawn with equal chance once per pull request by `review/choice.py` (a hash of the repository and number), so its passes, follow-ups and resumed reviews agree and a re-run decides the same way.
- `src/strataagent/review/pipeline.py`, `dispatcher.py`, `mentions.py`: the model is picked per pull request where `rt.model` was read (the agent run, the resume check, the posted review's model, the status comments, @mention answers). `src/strataagent/settings.py`: the setting validates and normalises weighted values. `src/strataagent/reviewdata/live.py`: the recorded configuration (and its `config_id`) carries the model the pull request drew, and the drawn tool shares and staging for a split, so the arms of any split are told apart in `rd_review_runs` (review finding).
- `tests/unit/test_review_modelshare.py`; `docs/review.md`.
- Recurrence check: compare findings and cost by the model each run recorded (`rd_review_runs.config_json`), over many real reviews; no evaluation runs. GLM 5.3's review quality is unmeasured.

## 2026-12-16 (`claude/review-reveal`)

**Tools can be shown in stages: revealed by a condition, on request, or expanded at first use**
Asked for (owner): trial reveal, in two kinds: tools that appear only once something exists (an artifact reader once an artifact is present), and ones the agent asks for or that have a short entry expanded on request or first use.
- `src/strataagent/tools.py`: `ToolSpec.brief` (one-line description until first use; the first result carries the full one), `ToolResult.reveal` (a call reveals named tools: the conditional kind), `ToolGroup.reveal/deferred/describe`, the `deferred` visibility now works (a call to a deferred tool loads it and answers with how to call it), `make_reveal_tool` (`RevealTools`, lists the deferred tools with their entries and loads those asked for).
- `src/strataagent/review/reveal.py` (**new**), `pipeline.py`, `runtime.py`, `bench.py`, `cli.py` (`review bench --tool-reveal`), `settings.py` (`review_tool_reveal`, `name=brief|deferred` pairs, default none): the review trial; runs record `tool_reveal` in their context. Web openapi/types/fixtures.
- `tests/unit/test_tool_reveal.py`.
- **Any option can be alternatives** (owner, same day: no more eval runs, options are tried on real pull requests and compared afterwards): `a|b|c` in `review_tool_shares` and `review_tool_reveal`, each pull request drawing one with equal chance, once, from a hash of the repository, number and option (`src/strataagent/review/choice.py`, `pipeline.shares_for/reveal_for`, `settings.review_tool_*_options`, `runtime.py`); an empty alternative is the option's default (`run_python=brief|` is half staged, half not). The runs record `tool_shares` and `tool_reveal` as drawn. `tests/unit/test_review_choice.py`.
- Cost: a revealed tool changes the tool list once, so the prompt cache misses once. Tried on real pull requests with alternatives (below), not in evaluation runs.

## 2026-12-16 (`claude/review-docs-only`)

**Documentation-only pull requests are reviewed**
Asked for (owner): docs often contain bugs too.
- `src/strataagent/review/dispatcher.py`: `files_reason` skips only dependency-manifest and lockfile changes; the documentation file list is gone. `tests/unit/test_review_dispatcher.py`, `docs/review.md`.
- Recurrence check: how many docs-only PRs now get findings, and whether the findings are real; a docs-only review costs about a small PR's.

## 2026-12-16 (`claude/review-tool-notes`)

**Prompt text that belongs to one tool is added only when the tool is offered**
Asked for (owner): tool-specific optional additions to a prompt, at role level; tool descriptions stay the first place a tool is explained.
- `src/strataagent/review/toolnotes.py` (**new**): `NOTES` (tool name to text or a function), `is_offered`, `text`; today `History` and `run_python`.
- `src/strataagent/review/envelope.py`: the `History` clause leaves the Reading paragraph (prompt v10, `docs/review-prompt-changes.md`). `src/strataagent/review/pipeline.py`: the prompt gets `toolnotes.text`; `tool_draws` uses `toolnotes.is_offered`. `src/strataagent/review/shares.py`: doc.
- `tests/unit/test_review_shares.py`, `tests/unit/test_review_pipeline.py`; `docs/review.md` (per-tool shares section), `docs/review-prompt-changes.md` (row v10).
- The draw follows the pull request, not its head: a follow-up that resumes an earlier review keeps that review's saved prompt, so the tools it is offered must not change between the two (CodeRabbit). `src/strataagent/review/shares.py`, `src/strataagent/settings.py`, `docs/review.md`.
- Not an arm: a cleanup with a recurrence check (`History` calls per review).

## 2026-12-16 (`claude/review-tool-shares`)

**Any review tool can be offered to a share of reviews (A/B testing tools on live reviews)**
Asked for: make the sandbox share a general per-tool percentage, so any new tool can be A/B tested.
- `src/strataagent/review/shares.py` (**new**): `review_tool_shares` pairs (`History=50,run_python=10`), the per-head, per-tool hash draw, `apply` (withholds tools, never `Complete`), `draws` (what the run records), aliases (`run_javascript`, the docs functions follow `run_python`), a warning for a name that matches no tool.
- `src/strataagent/settings.py`: `review_tool_shares` replaces `review_sandbox_percent` (merged earlier the same day, never deployed). `src/strataagent/review/runtime.py`: passes it. `src/strataagent/review/pipeline.py`: `ReviewRuntime.tool_shares`; the tool list goes through `shares.apply`; the run context records `tool_draws` instead of `sandbox`; the sandbox note and `run_python` follow the share (a benchmark `--sandbox` forces it).
- `src/strataagent/review/codetools.py`: `chosen(shares, data)` replaces the sandbox-only draw. `src/strataagent/review/bench.py`, `src/strataagent/cli.py`: `review bench --tool-shares`; the results record the shares.
- `tests/unit/test_review_shares.py` (**new**), `tests/unit/test_review_pipeline.py` (a withheld tool is not in the request), `tests/unit/test_review_codetools.py`, `tests/unit/test_server.py`, `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`; `docs/review.md` (section "Per-tool shares").
- Review fixes: a spelling of a default tool (`RunPython`, `run_javascript`) replaces its default share; `tool_draws` says `run_python` was offered only when a runner could reach the checkout; replay and resume arms carry `tool_shares` (`src/strataagent/reviewdata/replay.py`, `src/strataagent/reviewdata/resume.py`); the docs name the real command (`strata-agent set`).
- Not an arm. Check later that runs record `tool_draws` and a share on a new tool splits the live reviews as set.

## 2026-12-16 (`claude/review-small-group`)

**The real review harness runs on the `small` group; evals stay on free models**
Asked for: change the real review harness to the small model group and keep evals on free only.
- `src/strataagent/settings.py`: `review_model` defaults to `small` (was `claude-haiku-5-5-api`; the live settings file already said `small`). The text says `review bench` does not use it.
- `src/strataagent/cli.py`: `review bench --model` defaults to `free` and refuses a model not on a free group unless `--allow-paid`.
- `tests/unit/test_review_runtime.py` (default; paid and `small` refused by bench), `tests/unit/test_review_profiles.py` (bench passes `free` by default, a named free model, and a paid one only with `--allow-paid`), `tests/unit/test_server.py` (default in the settings answer), `docs/review.md` (Benchmark section). `is_free_group` moved from `src/strataagent/diagrams/harness.py` to `src/strataagent/settings.py` so the review bench does not import the diagram harness.
- Not an arm.

## 2026-12-16 (`claude/review-sandbox-record`)

**Record the sandbox trial and the tools built from it**
Asked for: results and changes written up (here, then in agent-design).
- `docs/progress.md`: entry "What the reviewer does in a Python sandbox, and the tools that came from it": engines, baselines, what the sandbox was used for, the tools built, the results with them, the decisions. Documentation only.

## 2026-12-16 (`claude/round-review`)

**`round-review`: a reviewer agent for Flashtap kinds of round**
Asked for: a round review agent, similar to code review but for rounds / kinds, given all the metadata about the game, ways to see a round (shown, said, answers, screenshots, audio clips) and to try it, the curriculum and level descriptions, returning findings.
- `src/strataagent/roundreview/` (**new**): `kit.py` (reads a Flashtap review kit; the blind view, the key, judging an attempt for choose and place rounds), `findings.py` (the finding schema and the completion gate), `harness.py` (the tools `ListRounds`, `ShowRound`, `Screenshot`, `Listen`, `Attempt`, `ShowKey`, `Solve`, the gate, `run_round_review`, markdown report).
- `cli.py`: `strata-agent round-review <kit>... --out DIR`. `settings.py`: `round_review_model`, `round_review_solver_model`.
- `docs/round-review.md` (**new**), `tests/unit/test_round_review.py` (**new**).
- **Round reviews page** (asked: store just these reviews, explore the pack and run, show all images, play all audio, ideally in the transcript so every agent benefits): `roundreview/saved.py` (**new**) keeps the kit, each screenshot and clip and the review as artifacts at the end of a run; `GET /api/round-reviews` and `/{run_id}`; `RoundReviewsScreen.tsx` and `RoundReviewScreen.tsx` (**new**, nav "Round reviews"). `ToolResult.audio_refs` (**new**, `tools.py`, `engine.py` ledger field, `mcp_client.py` stores MCP `audio` blocks): audio plays in the run transcript (`RunDetailScreen.tsx`), as pictures already showed. `Listen` keeps the clips it transcribed. Tests: `test_round_review.py`, `test_mcp_client.py`, `RoundReviewsScreen.test.tsx`.
- Review fixes: Listen is credited to the gate only once a before-answer line's clip was really heard (not on a failure, a missing file, a cap, or an after-answer line); a rate-limited or failed solver or speech model (`sm.Unavailable`, `sm.JobFailed`) now waives or errors as intended; `Complete(done)` requires the `findings` argument (`[]` for none); a round with no screenshot file counts as unseen; the place judge takes each piece once; saved transcripts are kept for clips whose file is missing.
- First real runs recorded in the doc: counting (no findings), sounds (a /t/ clip heard as "Let's go.", and three more).

## 2026-12-16 (`claude/review-sandbox-share`)

**A share of reviews gets the Python sandbox, so its use can keep being watched**
Asked for: allow the sandbox on a proportion of reviews to keep finding tool ideas; a probability set in configuration.
- `src/strataagent/settings.py`: `review_sandbox_percent` (0 to 100, default 0, `10%` accepted).
- `src/strataagent/review/codetools.py`: `draw` (hash of repo, number and head sha) and `chosen` (a benchmark arm asks outright, else the draw is under the percent and a sandbox can run here); `run_python` host functions and notes per engine (Monty, eryx, QuickJS).
- `src/strataagent/review/pipeline.py`: `ReviewRuntime.sandbox_percent`; the tool and the prompt note follow `chosen`; the run context records `sandbox`. `src/strataagent/review/runtime.py` passes the setting.
- `src/strataagent/sandbox.py`: the `eryx` runner (read-only volumes, async host functions, state kept between calls) and the `quickjs` runner; `pyproject.toml` / `uv.lock`: optional extra `engines`.
- `tests/unit/test_review_codetools.py`, `tests/unit/test_review_sandbox_percent.py` (new), `tests/unit/test_sandbox.py`; `docs/review.md` (section "Python sandbox for a share of reviews").
- Review fixes: a runner without host functions (subprocess) is never offered (`Runner.hosted`, `sandbox.hosted()`); eryx re-creates its host proxies after a failed call; QuickJS undoes a failed call by rebuilding its context from the calls that succeeded; the JavaScript `glob` refuses `..` and absolute patterns; bench results record `sandbox`; the `review_report_findings` text says every reviewer; unused `wanted()` removed. `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`: the new setting.
- `.github/workflows/unit.yml`: `uv sync --locked --extra engines`, so the eryx and QuickJS tests run in CI (without them the coverage gate fell to 94.3%). `tests/unit/test_server.py`: the settings round trip lists the new setting.
- `pyproject.toml`/`uv.lock`: `pyeryx` only on Python 3.12 and up (it has no 3.11 wheel); `src/strataagent/sandbox.py`: the eryx code is excluded from coverage (`# pragma: no cover`), `tests/unit/test_sandbox.py`: its tests carry a Python-version marker and the others fail, not skip, when `engines` is missing.
- `tests/unit/test_review_codetools.py`: the JavaScript tool (read, `read_text`, glob and its refusals, diff, docs) and the eryx tool (await, docs, hints) run through the review's own functions.
- Off until `review_sandbox_percent` is set. Check later what the runs with `sandbox: true` still use it for.

## 2026-12-16 (`claude/review-readfile`)

**`ReadFile` reads a block between two patterns, and as plain text**
Asked for: the two things the sandbox was still used for when reading (a block from one pattern to the next, and text without line numbers), without making `ReadFile` heavier.
- `src/strataagent/repotools.py`: `ReadFile` takes `from` and `to` (regular expressions): from the first line matching `from` to the next line matching `to` (no `to`: the usual window; no match for `to`: a note and the usual window; a bad pattern is an error). `raw: true` leaves out line numbers.
- `src/strataagent/review/batching.py`: `reads` items take `from`, `to`, `raw`.
- `tests/unit/test_repogit.py`: block, from only, missing `to`, missing `from`, bad pattern, `raw`, `reads`.
- `ReadFile` `path` and `paths` entries may be globs (`src/**/*.py`, `docs/*.md`): every file matched at the revision read, through the existing `paths` limits (12 files, one shared size budget, the rest named). `at` applies. Reads in `reads` items too.
- `from` keeps an explicit window end; `raw` and the missing-`to` note also apply with `match`; the `reads` item schema lists `from`, `to`, `raw` (CodeRabbit and own review).
- `docs/review.md` (tool table). No prompt change. Not an arm: check later that sandbox cells reading blocks by regex stay rare.

## 2026-12-16 (`claude/review-tools2`)

**Read, search and history tools the reviewer kept building in the sandbox**
Asked for: a few tools that each do a lot with flexible, lenient parameters; all the git work the sandbox did, as one tool; `ReadFile` extended; a better `Grep` (ripgrep features).
- `src/strataagent/repogit.py` (new): `History` (commits of the repository or a path following renames; blame with `lines`; one commit with `sha`; `search` by message, `code` by added or removed text, `scope: pr|before`, `since`, `until`, `author`, `at`), revision resolving (`base`/`before`/`old`, `head`, a sha, tag or branch; never an option), and the glob and regex helpers for `Grep`.
- `src/strataagent/repotools.py`: `ReadFile` takes `lines` (`120-160`, `120:160`, `L120-L160`), `match` with `context` and `ignore_case` (only matching lines), and `at`. `Grep` takes `glob`/`exclude`, `ignore_case`, `word`, `output` (`files`, `count`), `only_matching`, `multiline`, `before`/`after`, `at`; `\d`, `\w` and `(?i)` work (PCRE, or translated when git has none); a bad pattern is an error, not "no matches". `ListFiles` takes `at`.
- `src/strataagent/review/batching.py`: `reads` items take `lines`, `match`, `at`. `review/tools.py`: `History` in the review tools. `review/envelope.py`: one clause in the Reading paragraph (prompt v9, `docs/review-prompt-changes.md`).
- `src/strataagent/saferegex.py` (new): a pattern the model writes (`ReadFile match`, `Grep multiline`) runs in a child interpreter with an 8 s limit, so a pattern such as `(a+)+$` cannot hang the review.
- `tests/unit/test_repogit.py` (new): revisions, windows, `match`, globs, output modes, flags, multiline (fixed, word, only matching, skipped files), blame, pickaxe, literal message search, refusals, a backtracking pattern, non-ASCII names, shared options in `reads`. `tests/unit/test_repotools.py`, `tests/unit/test_review_tools.py`, `tests/unit/test_review_pipeline.py`: the tool lists now include `History`.
- `docs/review.md` (tool table), `docs/review-prompt-changes.md` (row v9 and the Adopted line).
- Not an arm. Check later in live transcripts that `History` and `at` are used and sandbox-style git digging stays rare.

## 2026-12-15 (`claude/review-findfiles`)

**`ListFiles` finds files by glob in every folder**
Asked for: look at what the reviewer did in sandbox cells and give it the tool it was missing. 30% of 897 `run_python` cells walked the whole tree (`rglob`, `os.walk`, `glob`) because `ListFiles` lists one folder only.
- `src/strataagent/repotools.py`: `ListFiles` takes `pattern` (a glob such as `src/**/*.ts`, `**/test_*.py`, relative to `path`): every matching file at the head commit with its size, at most 200. Without `pattern` it is unchanged. Tool description only; no prompt change.
- `tests/unit/test_review_tools.py`: patterns in every folder, relative to `path`, no match, confinement.
- Not an arm: check later in live transcripts that `ListFiles` with `pattern` is used and sandbox-style tree walks stay rare.

## 2026-12-15 (`claude/review-batch-tools`)

**`ReadFile` takes several windows and `Grep` several patterns in one call**
Asked for: make the batching the reviewer did in sandbox cells (3 to 6 greps and reads per cell) a plain tool feature; check later that the tools are used.
- `src/strataagent/review/batching.py`: `batch_tools` adds `reads` (up to 8 `{path, start_line, end_line}`) to `ReadFile` and `patterns` (up to 8) to `Grep`; each item is answered alone under its own heading and one budget of 20,000 characters (under the 24,000 spill limit), what is cut or not run is said and the result is `truncated`, an error only when every item that ran failed; `reads` beside `paths` answers the windows; without the new argument the tools are unchanged. `review/tools.py` applies it to the review tools.
- `src/strataagent/review/envelope.py`: the Reading paragraph names the two arguments. `docs/review-prompt-changes.md` row v8 lists what to check.
- `tests/unit/test_review_batching.py`.

## 2026-12-15 (`claude/lesson-judge-v2`)

**The lesson gate refuses arguable wrong versions and claims whose wrong versions are all silly**
Asked for: the judge to fix lessons whose answers were arguable ("animals need milk", "plants need darkness") or all silly; one silly answer among several is fine.
- `src/strataagent/lessons/readers.py`: judge preset `lesson-judge-v2` (strata-models PR 354).
- `src/strataagent/lessons/harness.py`: the judge gate fails on a wrong version the judge marks `arguable`, and on a claim whose wrong versions are all `silly`; the author's prompt says the same.
- `tests/unit/test_lessons_task.py`: both.

## 2026-12-15 (`claude/lesson-quality`)

**Lessons: no denial-only wrong versions, one idea per sentence**
Asked for: better lessons from free models; Jonathan's look at the first batch found activity claims, two ideas in one sentence and wrong versions a child rejects without the fact.
- `src/strataagent/lessons/harness.py`: author prompt rules (a claim is a fact, not an activity; a wrong version keeps the wording and changes one fact) and a code check `quality_problems` (a wrong version that only denies the claim, a `;` sentence or claim, or two long clauses joined by 'and'; a denial counts only when the wrong version is the claim with its denials flipped, so a swap that also holds a 'not' passes), run with the other code checks.
- `tests/unit/test_lessons_task.py`: the new check.
- `src/strataagent/settings.py`, `tests/unit/test_server.py`: `lesson_judge_model` defaults to the `free` group, so `judge-lesson` goes to whichever free judge has room (strata-models routes by the role's needs since #351). Checked live: a judge reading through `free` passes. The author and sanity models stay named; a group judge may land on the same model as one of them by chance, which the three-different-models check cannot see.

## 2026-12-15 (`claude/review-post-retry`)

**A GitHub App token with dots is renewed instead of refused (reviews no longer end in 401 Bad credentials)**
Asked for: the post-stage failures found in the 2026-12-15 review summary (22 of 84 failed reviews were `401 Bad credentials`, 4 more were installation rate limits).
- Cause: the token command's output is checked against a token pattern, and an installation token now has dots in it (about 380 characters). Renewal logged "the GitHub token command printed no token" 121 times on 12-14 and kept the old token, which expired after an hour into a long review.
- `src/strataagent/review/github.py`: the pattern allows dots in `ghs_`/`github_pat_` tokens only (a dotted word such as `renewal.failed.retry` is still refused). `tests/unit/test_review_github.py`: a dotted token is accepted. Rate limits (403) and 401 were already marked `infra_failure` and retried by a later poll.

## 2026-12-15 (`claude/review-notes-fix`)

**The notes sentence is version v7 in the prompt log and a test keeps it**
Asked for: CodeRabbit's two findings on #126 (merged before they were answered).
- `docs/review-prompt-changes.md`: the row is v7, after v6, and the Adopted line names v7. `tests/unit/test_review_followup.py`: both prompts carry the sentence.

## 2026-12-15 (`claude/review-notes-line`)

**The reviewer is told that plain text stays visible on later turns**
Asked for: a bug fix for the scratchpad use seen in the sandbox screen (cells holding only analysis in comments), not an experiment.
- `src/strataagent/review/envelope.py`: one sentence in the turns paragraph of `SYSTEM_PROMPT` (and so of the follow-up prompt): notes go in plain text, not a tool call.
- `docs/review-prompt-changes.md`: row v4.1 with what to check later (helper-free `run_python` cells, comment-only cells).

## 2026-12-15 (`claude/store-embeddings-hints`)

**Embeddings, hint texts and analysis reports of the review studies are kept in the database**
Asked for: store all the data of the router, embedding and hint studies, to revisit the analysis another time.
- `src/strataagent/models.py`, migration `14dde8626c28`: tables `rd_embeddings` (diff, title-and-files and gold-finding vectors, float32 bytes, per model), `rd_hints` (the text each hint arm showed, with its sha) and `rd_analyses` (report, parameters and numbers of an analysis, one row per name). Additions only.
- `src/strataagent/reviewdata/studystore.py`: save and load of the three; `review-data store-embeddings`, `store-hints` and `store-analysis NAME --kind K --file REPORT`; `replay-hints --stored-embeddings` reuses the kept vectors instead of embedding again.
- `tests/unit/test_review_studystore.py`: round trips, reruns changing nothing, a name never overwritten, the three commands.

## 2026-12-15 (`claude/lessons-judge-role`)

**The lesson judge is strata-models' `judge-lesson` role, and four review gaps closed**
Asked for: the judge role, and a follow-up for what CodeRabbit raised after the lesson task merged.
- `src/strataagent/lessons/readers.py`: `judge` calls role `judge-lesson` (preset `lesson-judge-v1`, context `{spec, lesson}`; needs strata-models with the role), so the judge's prompt and schema live there and evals can compare models; its own judge prompt, schema and passage renderers are gone. Reader calls point `STRATA_MODELS_URL` at the configured `models_url` for the call and restore it after. The sanity prompt asks that a held-out example is not already said.
- `src/strataagent/lessons/harness.py`: a judge reading that repeats a claim or wrong version, skips or faults an example does not pass; the judge result carries `unchecked_claims` first, and a rebuild restores unchecked claims from it even when the ledger clips the text.
- `tests/unit/test_lessons_task.py`, `docs/lessons.md`: the above.

## 2026-12-15 (`claude/lessons-task`)

**The lesson task: lessons written from specs built out of the curriculum**
Asked for: create lots of lessons automatically from the curriculum files, with the judge able to check against the curriculum. A third author task beside stories, with the same gate rules.
- `src/strataagent/lessons/harness.py` (new): `run_lesson`, the author's tools (`write_lesson`, `check`, `judge`, `sanity`, `Complete`), the gate over three readings of the exact text, the spec-limit and source checks, rebuild from the ledger; the result is the last passing lesson, always `draft`, with its unchecked claims listed.
- `src/strataagent/lessons/readers.py` (new): the curriculum judge (each claim `supported`, `unchecked` or `contradicted` against the spec's passages, each wrong version really wrong, the skill taught) and the sanity reader, through strata-models' `text` role with JSON schemas. A judge reading must cover every claim and every wrong version and carry its flags to pass; the examples are shown to both readers; a reading is valid for the title and level as well as the text; the code check lists the lesson's own and the spec's problems together; a restart keeps the judge's unchecked claims.
- `src/strataagent/cli.py`: `lesson-specs` (one spec per eligible skill of a curriculum export) and `lesson` (one run per spec, a folder of passing lessons). `worker.py`: the `lesson` workload rebuilds its tools. `settings.py`: `lesson_model`, `lesson_judge_model`, `lesson_sanity_model`.
- `pyproject.toml`, `uv.lock`: strata-python `>=1.0.7,<2` (`lessonspec`, `lessons`, `readaloud`); the story task already works on plain dicts so nothing there changes.
- `docs/lessons.md` (new), `tests/unit/test_lessons_task.py` (new), README and this file's layout line in AGENTS.md.
- `src/strataagent/lessons/__init__.py` (new, empty); `src/strataagent/settings.py`: the three `lesson_*` model settings; `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`, `tests/unit/test_server.py`: the settings contract and its fixtures carry them.
- Review fixes: the sanity reader passes only with every flag true; the reader calls use the configured models URL and end after 15 minutes instead of waiting for ever.

## 2026-12-14 (sharper diagram evaluation, on `main` after #116)

**A strict absolute score, six tier-5 briefs, and three fixes from reading the transcripts** (branch `claude/diagram-eval-sharper`)
Jonathan: the easy tiers do not tell the arms apart; add harder tasks or sharper criteria, and read the transcripts for confusion or steps a better tool would save.
- `src/strataagent/diagrams/fidelity.py` (new): a vision model scores the approved drawing 0 to 10 on each of the brief's own weighted checks, each requirement and composition, style and polish, naming the main flaw; combined to 0 to 1. `arms.py`: `ArmRow.fidelity`, `ArmSummary.mean_fidelity`, the frontier uses it, `score_unscored`, `tree_cost` leaves the scorer out; `cli.py`: fidelity column, `diagram-arms --no-score --score-model`, `diagram-score`.
- `docs/diagram-briefs/corpus/t5-*.json` (6 new), README, `index.json`: mitosis stages, the eye focusing light, the first twenty elements in their grid, a storybook panorama with depth, three plate boundaries, a twelve-organism food web.
- `svgsource.py`: `patch_svg` falls back to a match ignoring quotes, spacing and `/>` (it missed on 9 of 18 calls); the brief's font is set on every element instead of refusing `sans-serif` (5 of 31 writes). `svg_harness.py`: every change answer carries `brief_checks`, so `check` is not a step of its own. `lint.py`: paint only in the background colour is a lint warning.
- `docs/diagrams.md`, tests (`test_diagram_arms.py`, `test_diagrams_svg.py`, `test_diagram_profiles.py`).

## 2026-12-14 (stacked on the diagram task: `claude/diagram-svg-agent`)

**The model client retries timeouts: connect by the standard policy, response once**
Jonathan: update the clients to retry timeouts; tell connect timeouts from response timeouts, retry the latter once and treat the former with the standard policy. `llm.StrataModelsClient.timeout_kind` reads which it was from the exception strata-python's `_call` replaced (`__context__`: a `URLError` caused by a timeout is a connect timeout, so the request never reached the service; a bare `TimeoutError` is a response timeout). A connect timeout follows the standard waits and is exempt from the 30 s rule (nothing can be paid twice); a response timeout is asked again once after the first wait, then fails as infrastructure. A message that only says "timed out" is still not retried. Tests drive strata-python's own `_call` with `urlopen` scripted.

**Evals report quality and cost together, in parallel, and resumable**
Jonathan: take into account both quality and cost in the evals. `arms.py`: each row carries the run tree's list-price cost, tokens and seconds (`tree_cost`) and its tier; summaries give met share, mean quality, `$/run`, `$/met` and a quality-and-cost frontier, overall and per tier. `diagram-arms` prints them; `diagram-report` rebuilds them from the database (`rows_from_db`). Effort is agent steps and tool calls over the run tree, not wall time (Jonathan). `diagram-arms --parallel N` (each run its own session), `--resume`, and infrastructure failures retried twice then left out of the denominators.

**`InspectXml` validates against an XSD (`xmlschema`)**
Jonathan: add the XML dependency if it is worth it. It is: validating a generated XML artifact against its schema is the check a model cannot do by reading, and the library is pure Python. `xmlinspect.validate(data, schema)` and the `schema` argument of `InspectXml` `validate`; imports and includes are blocked (`allow="none"`), so a schema cannot make the tool fetch anything. `pyproject.toml`: `xmlschema`.

**Universal checks: hard failures and graduated improvements**
Jonathan: checks that apply to every picture (no overlapping text), run automatically each turn with useful feedback, separating hard failures from softer graduated improvements.
- `diagrams/universal.py` (new): hard findings (text hidden under a shape, text unreadable against its real backdrop, text too small, plus the existing overlap and off-edge ones) block `Complete`; soft findings carry a 0 to 1 penalty (contrast, small text, crowding, label sizes, margin, small or off-centre drawing, crossing lines, static lints) and add up to `quality`. `checks.Finding`, `CheckReport.findings`; every change answer carries `checks` (`fix_first`, `improve`, `quality`); `check` and `judge` return them; the svg harness caches one report per drawing. `arms`: mean `quality` per arm. Tests in `test_diagram_universal.py`.

**Diagram corpus for evals**
Jonathan: a list of scientific, educational and children's-story illustrations across difficulty, some very hard, for future evals.
- `docs/diagram-briefs/corpus/`: 24 briefs (6 per tier: easy, medium, hard, very hard; science, education, story) with `index.json` and a README. `diagram-arms` takes a folder and `--tier 3,4`. Each brief has a judge-only `spec` (purpose, facts, weighted checks, composition, style, common failures, good and poor anchors), appended to the judge's rubric and never shown to the author.

**Evaluation ladder: `svg:<profile>` arms**
Jonathan: compare against ordinary direct output with five steps: direct XML, Monty with strings, with XML helpers, with domain libraries, with inspection tools.
- `diagrams/profiles.py` (new), `svg_harness.py` (tools, prelude, host functions and system prompt per profile), `harness.py` (`profile` recorded in the run context and rebuilt on replay), `arms.py` (`svg:<profile>`, `LADDER`), `cli.py` (`diagram --profile`, `diagram-arms --arms/--ladder`). Tests in `test_diagram_profiles.py`.

**The svg arm as a coding agent: lint, auto-fix, layout tools, code mode, section sub-agents**
Jonathan: primitives tools do not help when a model can write SVG; think of it as a coding agent with SVG as the code (syntax checking and linting with fixes or useful feedback, other helpful tools, sub-agents for sections, code mode for repeated elements).
- `diagrams/lint.py` (new): auto-fix (fence, prose, XML declaration, bare `&`, missing xmlns), parse errors with line, column and caret, static lints, render-based layout lints (text over text and text off the picture block `Complete`; contrast is a warning). `svgsource.py`, `svg_harness.py`: `lint`, `measure`, `render grid`.
- `diagrams/script.py` (new): `run_script`, sandboxed Python behind a swappable `ScriptRunner` interface (Monty by default, a bubblewrap/`unshare` subprocess as fallback; setting `sandbox_runner`), a helper kit, replay digest check. `pyproject.toml`: `pydantic-monty`.
- `sandbox.py` (new, generic; Jonathan: usable for lots of things, kept generic, and a persistent REPL scoped to the task so the model defines helpers once): `Runner` interface with Monty (default) and a bubblewrap/`unshare` subprocess runner (replays successful calls), setting `sandbox_runner`, `CodeSession` (persistent, `reset`), and `code_tools(...)` that offers `run_python` and `get_python_docs` to any task (none when no runner can run). Code returns files with `save_artifact(name, content, media_type)` (text or bytes, 5 MB each, 20 a call): they travel as marked output lines on either runner, are stored with `artifacts.store_bytes` (kind `code_output`, produced by the run, meta name) and attached to the tool result, images also shown to the model. Host functions: code can call tools as plain functions (`code_tools(functions=, begin=)`; Monty only, `begin` returns an undo run when the call fails). A failed call has no effect on the session (Monty restores a dump of its state; the dump is never the stored form). Provenance (Jonathan: the source that made an artifact is worth more than the artifact): each returned file gets a `provenance` artifact and a `generator_source` artifact (prelude plus the ordered successful calls since the last reset), with inputs (`read_artifact`), `parent=`, runtime and library versions, parameters and a `reproduce` that re-runs and compares hashes. Diagrams offer `get_svg list_parts check lint measure set_part patch remove_part` and XML helpers on the tree (`find attrs set_attrs set_text translate recolour`, in `svgsource.py`, every result through the same gate) that way (experiment: code returns an XML diff or tool calls). Diagrams supply only the SVG helper kit and what is done with `emit`. `pyproject.toml`: `pydantic-monty`; `tests/unit/test_sandbox.py`.
- `diagrams/sections.py` (new): `draw_section`, child runs per section on a section brief (`DiagramBrief.section`, `region`), applied through the same gate, replayed from the ledger.
- `xmlinspect.py` (new), `InspectXml` built-in (Jonathan: artifact tools instead of reading big XML whole): modes summary, structure, text, preview, validate; the XML artifact stub points at it; `get_svg` of a big document answers with its summary and structure. No schema validation (no library).
- Pictures through the existing image tools (Jonathan): answers carry the render's artifact ref for `InspectImage`; `render` takes a version; `compare` (before/after/diff image with the changed share and box).
- `docs/diagrams.md`, `tests/unit/test_diagram_lint.py` (new), `tests/unit/test_diagrams_svg.py`.

## 2026-12-14

**Diagram task: draw a picture from a written brief (`diagrams/`, branch `claude/diagram-task`)**
Jonathan: a task of its own, separate from redraw and vectorisation, for any "draw to a brief" (flashtap lessons, story scenes, `Hotspots` maps, `GridWorld` boards). Same drawing model and judge pattern, no reference picture: the brief's requirements are the frozen criteria and the judge's rubric.
- `src/strataagent/diagrams/brief.py` (new): `DiagramBrief` (elements by shape id, labels, palette, relations, requirements).
- `src/strataagent/diagrams/checks.py` (new): code checks measured on the render: element and label presence, palette, unlisted words, text that draws nothing without a font, and nine position relations on rendered boxes.
- `src/strataagent/diagrams/harness.py` (new), `judge.py` (new): the tools, the reference-less pairwise judge that names the worst shape id, the regression guard (a step that breaks a held position is reverted without asking the judge), `Complete` that also needs the code checks to pass, replay from the ledger, `run_diagram`.
- `src/strataagent/redraw/judge.py`: `reference_sha`, prompt and template are now optional, so the same two-order asking serves both tasks; `Judgement.worst_element`.
- `src/strataagent/store.py`: accepted drawings of either task; picture labels for `diagram.judge`. `worker.py`: workload `diagram`. `cli.py`: `strata-agent diagram`. `settings.py`: `diagram_model`, `diagram_judge_model`, `diagram_font`. `web/openapi.json`.
- `docs/diagrams.md` (new), `README.md`, `AGENTS.md`, `tests/unit/test_diagrams.py` (new), `tests/data/fonts/Silkscreen-Regular.ttf` (SIL OFL, from strata-python's tests).
- Free groups only: author, judge and after-run analysis default to `free:` models that take pictures (author Muse Ember 1.1, free until 2026-12-15; judge Nemotron 3.5 Super VL) (`diagram_model`, `diagram_judge_model`, `diagram_retrospective_model`) and a model outside a free group is refused unless `--allow-paid`.
- `src/strataagent/diagrams/fonts.py`, `fonts/` (new): the apps' own faces bundled as TrueType (Instrument Sans, flashtap's, the default; Geist, strata-react's; SIL OFL), so labels match the app; resolution order `--font`, `diagram_font`, bundled by family.
- **Second arm, `--arm svg`** (Jonathan: models write SVG well, evals decide): `svg_harness.py` and `svgsource.py` (new). The author writes the whole SVG, one part by id, or an exact patch; every change is validated before it exists (allow list, palette, words, font, unique ids, no brief element dropped) and measured on the render with the same checks and judge. `arms.py` (new) and `strata-agent diagram-arms`: the same briefs through both arms, share of runs that met the brief with cost and turns; `docs/diagram-briefs/` (3 sample briefs). `checks.py` now shares its word, label and relation checks and `ink_box` with the SVG arm; `tests/utils/diagram_support.py` (new), `tests/unit/test_diagrams_svg.py`, `tests/unit/test_diagram_arms.py`.
- Not built: the strata-models `diagram` role evals and the judge calibration (see `docs/diagrams.md`, "Not built").

**Failed reviews that had their findings: repair turns, retry of an empty turn, a larger input budget**
Jonathan: of the reviews that ended `budget_exhausted` in the last days, most had called `Complete` on the final turn and been refused by its verification (a missing `thread_updates` entry, a `resolve_fixed` with no reply, a path not in the change), with no turn left to fix it, so the whole review was lost. The engine now gives up to two more final turns (`MAX_FINAL_REPAIRS`, event `final_turn_repair`) when the final turn's ending call is refused. A model answer that is empty (`finish length` from the thinking using the whole output cap, or `finish stop` with nothing said) is not repeatable (five failed reviews resumed under every setting all finished), so that turn is asked again up to twice with the output cap doubled (to 65,536; event `empty_response_retry`) before the run fails. The review's input budget is the sum of what each turn re-reads, so it grew past 3M well before the turn budget on a large pull request (group reviewers ended at 30 to 42 of 70 to 100 turns): it is now `max(3M, turns x 100k)`; `max_cost_usd` still bounds the spend.

**The drawing model, SVG guard and renderer now come from strata-python (`strata_python.svg`, branch `claude/project-thread-gdc7ws`)**
Jonathan: move the non-model SVG code into strata-python so a lesson's diagram task and a story's pictures share it with redraw. strata-python 0.7.26 holds it, with the `text` shape, a stricter guard and `font_files` for labels; this repo now imports it.
- **removed** `src/strataagent/redraw/drawing.py`, `src/strataagent/vectorise/svg_guard.py` and `src/strataagent/vectorise/render.py`: the same code lives in `strata_python.svg` (`drawing`, `guard`, `render`).
- `src/strataagent/redraw/{harness,parts}.py`, `src/strataagent/vectorise/{agent_harness,arm_b,corpus,fitters,metrics,sweep}.py` and their tests: imports now point at `strata_python.svg`.
- `pyproject.toml`, `uv.lock`: `strata-python[db,svg]>=0.7.26`; the direct `resvg-py` pin goes, the `svg` extra brings it.
- Behaviour that changes: the guard now also refuses `@import`, a `url()` that is not a `#fragment` and a relative or protocol-relative `href`, in attributes and in `<style>` text.
- Not done: redraw does not draw `text` labels yet, and stories still use their own copy of the read-aloud codec until strata-python's `readaloud` (merged, awaiting its release) is adopted.

**Story task: a fourth check, the structure reading.** The owner (2026-12-14) asked for it after 13 of the 16 stories the agent approved could not join Flashtap's pack: the pack keeps a story only with a structure reading, and the reader rejected causes not stated with "because" or "so" and events whose actor is only a pronoun. The agent never saw that rule.
- `stories/harness.py`: new `structure` tool (`describe-story` read by strata-models, then `structure_checks`/`structure_score` from strata-python), `STRUCTURE_PASS = 0.9`, `MAX_STRUCTURE = 6`, `StructureFn`, session fields `structure_runs`/`structure_reading`, a fourth completion criterion and gate line, the replay of recorded structure outcomes after a restart, `StoryResult.structure_runs`, and the system prompt tells the author how a cause is read.
- `cli.py` wording ("four checks"), the summary line prints the structure count; `docs/stories.md` title, table, gate list, tool list and replay note. Review round 1: the docs and CLI wording that still said three.
- `tests/unit/test_stories.py`: structure reader injected everywhere; new tests for the structure gate (stale after an edit, a low score blocks completion, replay).

**Replay hints: what reviewers said on earlier pull requests of the same repository, as two replay arms (`normal-similar`, `normal-themes`)**
Jonathan: a repo guide that learns from earlier pull requests, not only the repository's files; embeddings to group earlier comments and extract themes or rules.
- `reviewdata/hints.py` (new): `similar` shows the high and medium gold findings of the 3 closest earlier pull requests of the repository (bge-m3 embedding of the diff in chunks, cosine at least 0.45); `themes` groups the repository's earlier findings by embedding (cosine 0.72, at least 3 findings from at least 2 pull requests) and has a model write each group as one rule, from the pull requests before the first of the month the reviewed one was opened. Only pull requests created before the one reviewed are used.
- `review-data replay-hints` writes the hint files under `<out>/hints/<kind>/`; the arms read them as the repository's `conventions` (`run_bench_task(conventions=...)`); no file means the plain review. `replay --only-hinted` skips a hint arm's replay of a pull request that has no hint; `replay --prs FILE` takes a JSON list of `[repo, number]`.
- Measured on the free group (paired with plain normal): similar hints 0.131 against 0.141 recall on 320 pull requests (23 wins, 24 losses, mean change -0.025, CI -0.084 to +0.028); themes 0.067 against 0.054 on 91 (CI -0.077 to +0.143). No recall gain.
- `tests/unit/test_review_hints.py`, `tests/unit/test_review_replay.py`.

**A story task: an author model writes a listening story and iterates until code, a blind judge and a sanity reader all pass it (`strata-agent story`, branch `claude/story-agent`)**
Jonathan: try strata-agent for writing Flashtap stories, so the author can iterate and edit until done, with the judge a tool call that keeps it honest. See `docs/stories.md`.
- Review round on this PR: `harness.py` — a rebuilt run keeps the real judge and sanity readers (it had dummies that could never read again), a write or edit that clears the gate records the passing story, and `run_story` refuses a priority other than `high` (normal/low park the run, so the synchronous loop would stop early); `cli.py` offers `--priority high` only; tests for each in `tests/unit/test_stories.py`.
- **new** `src/strataagent/stories/harness.py`: the tools (`write_story`, `edit_story`, `check`, `judge`, `sanity`, `Complete`), the completion gate (every reading must be of the exact current text and pass), the last-passing-text result, rebuild from the ledger, `run_story`; the author, judge and sanity models must differ.
- **new** `src/strataagent/stories/sanity.py`: the sense, wording, unambiguous-answers, safe and true reading, on its own model.
- `src/strataagent/cli.py` (`story`), `worker.py` (rebuilds a story run's tools), `settings.py` (`story_model`, `story_judge_model`, `story_sanity_model`).
- **new** `tests/unit/test_stories.py`: the gate, staleness after an edit, blocker, wrong blind answer and sanity doubt each stopping completion, a spoiled later edit keeping the earlier pass, a rebuild after a restart, the command.
- **new** `docs/stories.md`; README and AGENTS.md name the task.

## 2026-12-13

**`review-data replay-score` scores several replays at once (`--workers`, default 8)**
Jonathan: scoring 1,900 replays took hours because each matcher call ran after the last. The calls are independent, so `score_dir` runs `workers` of them in a thread pool (the model service queues them) and returns the scores in the results' order; a failed one is still not written, so the next run asks again.
- Review fixes: any error from one call (a malformed reply too) is that result's error score and the pool goes on; progress is reported as each finishes, not in submission order; `--bulk` keeps the submitted job ids in `<out>/score-jobs.json` until every answer is in (a stopped run follows its jobs and does not pay twice) and a job gives up after `wait_s` (6 h).
- `--bulk` (Jonathan: use the bulk endpoint so strata-models can batch them): every matcher question is submitted first at low priority (`submit_async`) and collected afterwards, so a model with a vendor batch API (Claude, paid Gemini) is batched at half price; the free group has no batch API, so there it only queues them.
- `reviewdata/replay.py` (`score_dir(..., workers=1, bulk=False)`, `match_request`, `score_answer`), `reviewdata/cli.py` (`--workers`, `--bulk`), `tests/unit/test_review_replay.py`.

**Mid-size pull requests can be split between reviewers: `review_split_chars`, built and off in every profile (`extended` stays two passes)**
Jonathan asked for the switch at about 18,000 characters of diff on small PRs; on the measurements (same recall as two passes, a quarter to a third more turns) he then chose two passes, so no profile sets it. A diff under the size limits but over `review_split_chars` is cut into contiguous groups of about 15,000 characters (at least two), one reviewer each, pooled, no extra passes; a one-file diff is read as before.
- `src/strataagent/review/large.py` (`make_plan(group_chars, min_groups)`, `MID_GROUP_CHARS`), `pipeline.py` (`ReviewRuntime.split_chars`, the context stage), `settings.py` (`review_split_chars`, 0 or 5000 to 150000), `runtime.py`, `profiles.py` (`Profile.split_chars`, 0 in both), `bench.py`, `cli.py` (`review bench --split-chars`).
- Measured: the same recall as two passes (+0.9 on 57 PRs, +0.7 on 54 held-out PRs, neither significant), a quarter to a third more turns (33 % on the 57, 28 % on the held-out set), precision +4.1 on the held-out set. `docs/review.md` "Mid-size pull requests" says so (a group or second pass lost to an outage is handled by #108).
- Tests: `tests/unit/test_review_large.py` (mid-size), `test_review_profiles.py`. Web settings fixtures and `openapi.json` regenerated.

**The status comment no longer promises a retry the poller will not make (branch `claude/project-thread-5ds2x1`)**
CodeRabbit on #108: a review lost to a model-service outage said "It will be tried again" even after `INFRA_RETRIES` attempts, when nobody asks again. The comment now says so and names how to run it by hand.
- `src/strataagent/review/dispatcher.py`: `_infra_retries_left` (the budget half of `_retry_infrastructure`, split out); `review_pr` passes it to `finish` as `retry_pending`.
- `src/strataagent/review/status.py`: `finish(retry_pending=True)`; with it false the failure line says a service it depends on was still failing (not only the model service: a GitHub post can fail the same way) and to run it again from the Reviews page or by mentioning the bot with `re-review`.
- `tests/unit/test_review_status.py`, `tests/unit/test_review_dispatcher.py`: the wording for both cases; the budget flips after `INFRA_RETRIES` attempts.

**A reviewer lost to a model-service outage no longer drops its part of the review silently (branch `claude/project-thread-5ds2x1`)**
Jonathan: retry a failed group reviewer or extra pass, and fail the review if one is still missing. A night of Ember 500s and 503s showed it: about half the benchmark reviews lost a group reviewer or the second pass, and the review still finished (a tolerated stage's failure was recorded and the merge posted what was left). The live large-PR review had the same gap, since it failed only when no group finished.
- `src/strataagent/pipelines.py`: `tolerate` keeps what it was for a reviewer that ends other than `done` for its own reasons (blocked, out of turns, gave up: its findings are kept). A run that failed on the model service (`failure_kind` `infra_failure`) now stops the pipeline like an untolerated stage, with that failure kind in the output. The pipeline is then carried on from that reviewer's conversation (`reopen_failed`, up to `MAX_RESUMES` times) and, past that, the dispatcher asks for the review again on a later poll (`infra_failure:` rows, `INFRA_RETRIES`). The finished siblings are kept and not run again.
- `src/strataagent/llm.py`: a job that failed with HTTP 429 or a 5xx (an exhausted provider overload) is an `LlmInfrastructureError`, so the engine records `infra_failure` for it (CodeRabbit's finding: before, only an unreachable service did, and the outages that cost reviews were provider errors). A 4xx other than 429 and a context overflow stay plain failures.
- `tests/unit/test_pipelines.py`: a tolerated stage lost to an outage stops the pipeline, keeps the finished stage and is carried on without re-running it; a tolerated stage that fails for another reason is still recorded.
- `docs/review.md`, `docs/progress.md`: the behaviour and why.


**A review that is asked for again carries on the earlier one: unposted findings are checked against the new head, the conversation is resumed, and a re-review is a second look**
Jonathan, on strata-reels#112: a review ran for 30 minutes, the PR was pushed to, the finished review ended `stale` with 8 findings and was thrown away, and the new head was reviewed from nothing. A follow-up existed only after a *posted* review, and always started a fresh agent with a compact summary. Now:
- `src/strataagent/review/followup.py`: `find_prior_session` takes the latest review that finished its agent work, posted or not (post result `posted`/`clean`/`all_held`, or `stale`/`dry_run`, whose findings are `carried`), the head its threads were last settled at (`thread_base_sha`) and its one reviewer run (`resume_run_id`, unless it was a large pull request's group reviewers or over `RESUME_MAX_CHARS`). New `carried_updates` on `Complete` (`still_valid` with its moved line / `fixed` / `wrong`, every finding answered, a kept one on a line the diff shows), `kept_carried`, `resume_start`, `followup_turns`; the follow-up rules are `FOLLOWUP_RULES`, repeated in the update message when a conversation is resumed.
- `src/strataagent/pipelines.py`: `AgentStage.start` / `StageStart`, so a stage's run can begin from an earlier run's messages (and its `served_by` model).
- `src/strataagent/review/pipeline.py`: the context stage builds the update (interdiff, `<unposted_findings>`, threads measured from the head they were settled at), skips the model when no code changed (`passthrough`: the findings stand and go to the post stage), and the new `followup_merge` joins the kept and the new findings; the merge stage now always exists.
- `src/strataagent/review/dispatcher.py`, `cli.py`: `review run --force` (and `@bot re-review`) is a second look on the same head that carries on the earlier review; `--fresh` reviews from nothing.
- `src/strataagent/review/status.py`: the status comment says how many findings it is checking and that it carries on the earlier conversation.
- `src/strataagent/review/interrupt.py` (**new**), `pipeline.py`: a review whose PR was pushed to is told to complete now (`watch_head`), its ending is marked `cut`, unstarted group and pass stages are skipped, and the merge records `coverage` (unread files); the next review reads them whole. A follow-up over the limits is split by `large.make_plan` over its scope, with per-group threads and carried findings (`large_merge`). `NEW_FINDINGS_SCOPE` (`delta`/`anywhere`) is for the evaluation. `docs/review.md` has the variants table.
- `src/strataagent/review/tools.py`: `Complete` takes `carried_updates` (with `path` for a renamed file and `end_line` on its own) when there are carried findings. `src/strataagent/review/status.py`: a same-head second look is named as such, not as an incremental range.
- `tests/unit/test_review_resume.py`, `test_review_interrupt.py` (**new**): carry, resume, passthrough, retrigger, `--fresh`, a cut review, a split follow-up, the watcher. `test_review_pipeline.py`, `test_review_dispatcher.py`, `test_review_followup.py`, `test_review_large.py`: a forced review now reads threads (graphql route added), messages are read from the resumed conversation's end, and the large stage list and split follow-up expectations.

## 2026-12-12

**`review_compaction = context:<tokens>`, `review-data resume-failed`, uncapped eval arms**
Jonathan: compaction stays as a safety net for a model with a small context, or to save input cost on long runs. `context:200000` starts compacting at 60 % of that context (four characters a token), four turns kept; off by default. `review-data resume-failed` exports the failed reviews (an empty response) from the live database and carries each on in a scratch database under the `r-plain`, `r-light`, `r-mid`, `r-full` and `r-big` (output cap 65,536) arms, nothing posted; `u-*` arms run with no cap on findings or comments. Measured on the 12 large pull requests with 25 or more gold findings (free group): recall 0.21 to 0.23 in every arm, and compaction cost 1.6 to 2.5 times the plain review, so it is not on by default.

**Compaction of a review's history (off by default, `review_compaction`), and replay arms to measure it**
Jonathan: large reviews ran out of budget because every turn re-reads the whole growing history. `engine.Compaction(trigger_chars, keep_turns, min_chars)` on a `RunSpec`: once the messages hold `trigger_chars` characters, tool results older than the last `keep_turns` turns and longer than `min_chars` become stubs (the call, a short preview, and the `Read artifact://...` that restores them in full), so the model can expand any of them on demand. `review_compaction` is `off` or `<characters>:<turns>`; with it on the review tools gain `Read`. Replay arms `compact-light` (160k chars, 8 turns), `compact-mid` (80k, 4), `compact-full` (30k, 2) and `normal-report` run against `normal` with `review-data replay --large`.
- `src/strataagent/engine.py` (`Compaction`, `compact_history`), `settings.py`, `review/pipeline.py`, `review/bench.py`, `reviewdata/replay.py`, `reviewdata/cli.py` (`--large`); `tests/unit/test_review_reported.py`.

**`ReportFindings`: a large review's reviewers can report findings as they go (off by default, `review_report_findings`)**
Jonathan: a large PR's reviewer held every finding for one big `Complete`, so hitting the output cap (`finish length`), the budget or a crash lost them all. With the setting on, each group reviewer also has `ReportFindings`: up to 5 findings per call, each checked on its own and given a ref (F1, F2, ...); the answer lists the refs held so far, `withdraw` drops one, `Complete` still takes findings and they are added. They are `run_events` rows (no schema change), survive a resume, and a run that does not finish keeps them. Replay arms take `report_findings` so it can be measured against the single `Complete` before it is turned on.
- `src/strataagent/review/reported.py`, `review/tools.py` (`make_report_findings`), `pipelines.py` (`AgentStage.collect`), `settings.py`, `review/bench.py`, `reviewdata/replay.py`; `tests/unit/test_review_reported.py`.

**A review queue: the poll adds pull requests, slots take them (up to 8 at once, no longer 3)**
Jonathan: the one-minute check was capped at three review polls at once, so while three long reviews ran a new push waited with no word. Now `review enqueue` only lists and adds PRs to a queue (one row per PR, saying so on the PR), and `review work` slots take the oldest PR and review the head it has when taken (validated again at pick-up). A push while a PR is being reviewed puts it back at the end; a dead slot's claim lapses after ten minutes and its review carries on. `strata-agent-review-slots` starts a slot per waiting PR up to `STRATA_AGENT_REVIEW_SLOTS` (8).
- `src/strataagent/review/queue.py`, `dispatcher.py` (`_wanted`, `enqueue_pass`, `work`), `status.py` (`queued`), `cli.py` (`review enqueue|work|queue`), `models.py` (`PrReviewQueue`), migration `c7d4e9b2a1f3`; `docs/review.md` ("The review queue").
- Scripts (outside the repo, in `dotfiles`): `strata-agent-review-work`, `strata-agent-review-slots`, and new `-check` and `-poll`.

**A review that ends "stale" says which head took over and that the new one will be reviewed**
Jonathan: the status comment read "Not reviewed b9c5766e: stale." with no sign that a new review would follow. The row now keeps the pipeline's detail ("PR is now open at 2283889") and the comment says the newer head is reviewed by the next poll.
- `src/strataagent/review/dispatcher.py` (`_record`), `status.py`.

**A run stays on the model that answered first, while its group still has it**
Jonathan: with a group (`free`, `small`, ...) a run's turns landed on different models, which loses the provider's prompt cache and hands one model's tool calls to another (the Gemini "missing a thought_signature" failures). The first answer's `strata.model` is kept in the run state, and later calls ask for `<group>:<model key>` (strata-models #331); if the model is gone or fails, the service falls back to the rest of the group. Needs strata-models #331 deployed first: an older service does not know the syntax.
- `src/strataagent/llm.py` (`LlmResponse.served_by`, `preferring`), `engine.py`; `docs/review.md`.

**A Reviews page: every review the poller made, filtered, sorted and paged, with a Retry for failed ones**
Jonathan: a page on strata-agent showing all reviews, paginated with filters and sorting, on the common code, and a way to run a failed review again. Paging is `strata_python.db.keyset` (strata-python 0.7.15; the pin moves from `>=0.5.5,<0.6` to `>=0.7.15,<0.8`, whose breaking changes are in `effects`, which this app does not use), with an id-only cursor; the search box and filters are strata-react's `FilterBar` (2.4.9+). Retry (`POST /api/reviews/{id}/retry`) marks a failed row `requested:`, which the poller takes on its next pass at once, from where it failed, whatever its age and earlier retries.
- `src/strataagent/review/listing.py` (**new**): `list_reviews`, `summarise`, `request_retry`; LIKE wildcards in a search are text; times without a zone are sent as UTC.
- `src/strataagent/server/app.py`: `GET /api/reviews`, `GET /api/reviews/summary`, `POST /api/reviews/{id}/retry`; `web/openapi.json`, `web/src/api.generated.ts`. `src/strataagent/review/dispatcher.py`: `REQUESTED`.
- `web/src/screens/ReviewsScreen.tsx` (**new**), `routes.tsx`, `Layout.tsx`, `api.ts`, `stories/reviews.stories.tsx`, `strata-visual.config.ts`: the screen, with a story and a visual route.
- `tests/unit/test_review_listing.py`, `web/tests/integration/ReviewsScreen.test.tsx`: each filter and sort, paging through the whole list in the same order, the search by repository, reason or commit, wildcards, retry, a summary that fails, a mistyped PR number.

**Review findings on the follow-up status comment (PR 78): a follow-up comment is keyed by the whole head SHA, a rebase does not split its threads, a skipped follow-up head says so**
Jonathan: the follow-up comment's marker used the first 8 characters of the head, so two heads sharing them shared a comment; it is the whole SHA now. After a force-push every open thread reads as "code changed", so the plan says "against the rewritten history" instead of a split it cannot know. `docs/review.md` no longer says the status is one comment per PR. Tests: the marker, the rebased wording, a follow-up that ends before its plan, a skipped follow-up head's backfilled note.
- `src/strataagent/review/status.py`, `docs/review.md`; `tests/unit/test_review_status.py`, `test_review_dispatcher.py`.

**A failed review is carried on from where it failed, not reviewed again** (corrects the 2026-12-11 entry below, which said infrastructure retries start fresh: a failed stage is now continued)
Jonathan: a review that died (a followed call lost, a post refused) is retaken by the poller and continues its pipeline run: a failed post is run again with the findings already made, a failed agent run is continued by a new run carrying its conversation (`engine.continue_run`, up to 3 resumes). Check runs left in progress by the dead attempt are completed as "Stopped before it finished".
- `src/strataagent/engine.py`, `pipelines.py` (`resumable_failure`, `reopen_failed`), `review/dispatcher.py`, `review/status.py`; `docs/review.md` ("When a review fails").

## 2026-12-11

**Every status write says when it was made**
Jonathan: it is hard to tell when the last action was, and so whether a review has died. Every write to the status comment and the check run now ends with `Updated <date> <time> UTC` (the comment as a small-print last line, the check run in its summary), refreshed on each progress edit (at most every 20 s while the review calls tools) and on the outcome. A status that stops changing is visibly stale. Branch `claude/status-timestamp`.
- `src/strataagent/review/status.py`: `ReviewStatus.wall` (injectable) and `_stamp`.
- `tests/unit/test_review_status.py`: the stamp on the comment and check across start, progress and finish; the other assertions read around it.
- Jonathan: the check's "View more details" went to the app's GitHub repository, because a running review had no `details_url` (it was set only at the end). The first tool call now names the review agent's run, so from then on every progress update puts `details_url` (the run page at `review_details_url`) on the check and a "Follow the review" line in the comment (`ReviewStatus.details_base`, `tool_used(run_id=)`, `watch_tools` passes `ctx.run_id`); the first call bypasses the 20 s gap so the link is up at once. A PR that is not reviewed has no run page, so its check keeps GitHub's default link.


**A review that was cut off carries on from its agent run instead of starting again; replays survive a restart**
Jonathan: agent runs are resumable, so the review only has to remember enough to find and continue its run. `pr_reviews.pipeline_run_id` is now set when the pipeline run is created (`start_pipeline(on_created=)`), not when it ends. A poll that takes over an interrupted `running` row resumes its pipeline run (`advance_pipeline`) and the agent run continues from its ledger; a run whose lease another driver still holds is left alone. `--force`, a new head and infrastructure retries still start fresh. `run_bench_task` resumes a task cut off in its own database (clearing the dead process's lease), and `review-data replay` keeps each replay's scratch database and checkout under `<out-dir>/work/<arm>/` until the replay ends, so killing the batch loses at most the turn in flight.
- `src/strataagent/review/dispatcher.py` (`resumable`, `release_leases`, `_run_review`), `pipelines.py`, `review/bench.py`, `reviewdata/replay.py`, `reviewdata/cli.py`.
- `tests/unit/test_review_dispatcher.py` (killed mid-run, live lease, forced), `test_review_bench.py`, `test_review_replay.py`, `test_review_data_cli.py`; `docs/review.md`.

**Review data: replays are kept in the database (`rd_replays`, `review-data replay-import`)**
Jonathan: store every PR we run in the real database so the data is not lost. Replay results were only JSON files; each result, with its score, is now a row of `rd_replays` (arm configuration, head commit, findings, usage, status, the scorer's answer) written as results arrive, by `replay-score` and `router`, and by `replay-import` for what already exists on disk; `router` reads the table. Benchmark runs were already kept only when imported (`review bench-import`): all 104 judged run folders were imported into `bench_runs` / `bench_prs`.
- `src/strataagent/models.py` (`RdReplay`), migration `a41c7e2b9d05`, `reviewdata/replay.py` (`store_results`, `stored_results`, `stored_scores`), `reviewdata/cli.py`.
- `tests/unit/test_review_replay.py`, `test_review_data_cli.py`; `docs/review-data.md`.

**Review data: every review run is archived with its prompts, settings and findings (`rd_runs`, `rd_blobs`, `review-data archive`)**
Jonathan: capture all PRs we run, their head commit, all findings and how they were made (model, settings, prompts), wherever they ran, including past runs. Benchmark tasks and replays run in scratch databases that were thrown away, and the live pipeline rows are working state. `archive` copies each agent run into `rd_runs` and the long texts (system prompt, first message, conversation) once into `rd_blobs`; `--scratch` back-fills the benchmark folders, `--live` the service's runs (the timer's `update` does it), and a replay keeps its scratch database for `replay-import`.
- `src/strataagent/reviewdata/archive.py` (**new**), `models.py` (`RdBlob`, `RdRun`), migration `a41c7e2b9d05`, `replay.py` (`keep_database`), `cli.py` (`archive`, `update`).
- `tests/unit/test_review_archive.py` (**new**); `docs/review-data.md`.

**Review data: the selector experiment (`review-data router`): fixed arm, rules, ridge and XGBoost against the oracle**
Jonathan: build the regression / XGBoost method to customise the review per pull request, on the data we collect. On scored replays (one row per pull request and arm: gold findings matched, posted findings that matched none, gold missed, cost) it compares the best fixed arm, a hand-written rules router, ridge regression with arm-by-feature interactions (penalty by repository-grouped cross-validation) and shallow XGBoost, against the per-pull-request oracle. A learned policy picks the measured arm with the largest `2*TP - q*(2*TP + FP + FN)` predicted, `q` being the training F1 of the fixed arm (F1 maximisation, so a clean pull request is not mis-scored by averaging per-pull-request F1), and falls back to the fixed arm when features are missing or the predicted advantage is not above a margin. It is evaluated on unseen repositories (repository-grouped folds) and on the latest pull requests (forward in time), with the paired difference against the fixed arm and a bootstrap over repositories. `--features cheap` limits it to the features of the file list, to price the dearer feature groups. `xgboost-cpu` is a dev dependency (and the optional `learn` group).
- `src/strataagent/reviewdata/router.py` (**new**), `cli.py` (`router`), `pyproject.toml`, `uv.lock`.
- `tests/unit/test_review_router.py` (**new**: synthetic paired outcomes with a known answer), `test_review_data_cli.py`; `docs/review-data.md`.

**Review data: replay our reviewer on stored pull requests and score it against the gold findings (`review-data replay`, `replay-score`)**
Jonathan: start the rest of the work while the small model group is free. The paired outcomes the selector experiment needs (agent-design Suite 3, step 1) come from reviewing the same pull request under each configuration: `replay` checks each stored pull request out at its head, runs the production pipeline the way ReviewBench does (nothing posted, no earlier comments, a scratch database, never the live one) under each named arm (the `normal` and `extended` profiles, on `small`), and writes one result file per arm, pull request and repeat, so a run can stop and resume. `replay-score` compares what was posted with the pull request's gold findings with the Suite 3 match rule (one model call per pull request) and reports recall (all and high/medium), the share of posted findings that match a gold one (a lower bound on precision, since gold is only what others raised), posted findings on clean pull requests, cost and turns.
- `src/strataagent/reviewdata/replay.py` (**new**), `cli.py` (`replay`, `replay-one`, `replay-score`), `golden.py` (naive/aware times).
- `tests/unit/test_review_replay.py` (**new**), `test_review_data_cli.py`; `docs/review-data.md`.

**Review data: golden labels from the judged third-party reviews (`review-data golden`)**
Jonathan: use the reviews from many providers as evals. Each pull request is labelled from what its reviewers said and what became of it, in three sets for the selector experiment (Suite 3): `findings` (a third-party finding the judge did not reject and the thread shows was dealt with, or the judge called valid), `clean` (read by reviewers that raised nothing real) and `needed_a_fix` (a later fix changed the same lines of hand-written code within 14 days, or a revert names it). Each signal stays in the output beside the combined grade, and the rule is versioned (`g1`). Our own reviewer's findings are labelled but never gold. On the live store: 1,074 `findings`, 903 `needed_a_fix`, 51 `clean`; 2,467 confirmed and 436 plausible gold findings.
- `src/strataagent/reviewdata/golden.py` (**new**), `features.py` (`is_code`), `cli.py` (`review-data golden`).
- `tests/unit/test_review_golden.py` (**new**), `test_review_data_cli.py`; `docs/review-data.md`.

**Review data: each verdict carries its own judged-at time**
`judge` stamped every item in a run with the time the run started; each is now stamped as its verdict arrives, so the time says when the model answered.
- `src/strataagent/reviewdata/triage.py`, `tests/unit/test_review_data.py`.

**Review data: judging no longer holds a database transaction open while the model answers**
The first live judge run died after 3,100 items: the server ends a transaction left idle, and the judge kept one open across minutes of model calls. The reads are now committed before the first call and every result is committed as it arrives.
- `src/strataagent/reviewdata/triage.py` (`judge`), `tests/unit/test_review_data.py`.

**Large pull requests are reviewed: split between reviewers, read in pages (branch `claude/review-large-prs`)**
A pull request over 1,500 changed lines or 40 files was skipped; it is now reviewed (ReviewBench's 55 such pull requests: recall 46.7 % with no comment limit against 27.3 % for one reviewer paging through the diff)
- `src/strataagent/review/large.py` (**new**): the plan (files in patch order cut into groups of about 60,000 characters, at most 8), pages, the manifest of every file with its group, the `DiffPage` tool, the group prompt and turn budgets
- `src/strataagent/review/pipeline.py`: the context stage plans a large PR (state key `large`) instead of raising `TooLarge`; `worker_stage` (`w1`..`w8`, tolerated); `review_stage` takes a system prompt, message, scope and turn budget; `_workspace` can leave the diff whole or restrict it to a group's files; the merge stage pools the groups; `ReviewRuntime.large_prs` and `large_max_comments` (`DEFAULT_LARGE_MAX_COMMENTS`, none); a follow-up over the limits is a whole large review; `TooLarge` is now only a diff over `large.MAX_LARGE_CHARS`, or `review_large` off
- `src/strataagent/review/envelope.py`: `envelope_head` (the opening message before the file list) split out of `build_envelope`
- `src/strataagent/review/dispatcher.py`: `skip_reason(large=...)` no longer skips a large PR when the runtime reviews them
- `src/strataagent/settings.py`, `review/runtime.py`: settings `review_large` (default `true`) and `review_large_max_comments` (default `none`: no limit; 1 to 100); `web/openapi.json`, `web/src/api.generated.ts` and the mock settings follow
- `src/strataagent/review/profiles.py`, `cli.py`, `review/bench.py`: profiles carry a large-PR limit (none in both); `review bench --large-max-comments`, `--no-large`; the findings file records `large_prs`, `large_max_comments` and the split
- `tests/unit/test_review_large.py` (**new**): the plan, pages, manifest and `DiffPage`; a large PR through the pipeline (one reviewer per group, a reviewer that does not finish, the comment limit, `review_large` off, a diff beyond reading); a follow-up over the limits; the settings; `test_review_dispatcher.py` tests of the old skip run with `large_prs=False`
- `docs/review.md` ("Large pull requests"), `docs/review-prompt-changes.md`, `docs/progress.md`

**Review data: bot templates settled by rule, and a spend limit on GitHub's shared allowance**
Jonathan: check the filter on live items, and set a limit for the future. An offline pass over 5,044 collected items showed thousands of fixed bot templates (Codex summary, receipt and wrapper comments, Jules greeting, cubic and Greptile summaries, CodeRabbit auto replies) reaching the model; rules now settle them (a Codex clean receipt only when short). The first backfill also spent the hourly GraphQL allowance the reviews and poller share, so each stage now leaves `RESERVE` (1,500) points untouched and spends at most `--spend` (default 2,000, 0 for no cap); a stopped repository has no watermark and is walked again next run.
- `src/strataagent/reviewdata/triage.py`, `cli.py`, `collect.py`: the rules, `budget_left`, `collect_repo(ok=)`, `--spend`.
- `tests/unit/test_review_data.py`, `test_review_data_cli.py`: the template cases and the limits.

**The check run and the status comment link to the review's run page**
Jonathan: add the details page behind the check's "Details" link. New setting `review_details_url` (this app's address as a reader reaches it, for example `https://host.example/strata-agent`); a finished review's check run `details_url` and its status comment link to `<base>/runs/<agent run id>`, the existing run page with the transcript, tokens and events. Empty (default): no link. Branch `claude/check-details`.
- `src/strataagent/settings.py`, `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`, `tests/unit/test_server.py`: the setting and its surfaces.
- `src/strataagent/review/runtime.py`, `pipeline.py`, `dispatcher.py` (`_details_url`), `status.py`, `github.py`: the base address into the runtime, the link into `ReviewStatus.finish` and the check run create/update.
- `docs/review.md`, `tests/unit/test_review_status.py`, `test_review_pipeline.py`, `test_review_runtime.py`: the link in the check (create and update) and the comment, a multi-pass review says it links to the first pass, the setting reaching `make_runtime`, and the address validated (http(s), a host, no query or fragment).

**Review data store: every review of our pull requests, screened and judged, and a row for every review we run (branch `claude/review-store`)**
Jonathan: log first, back-populate, filter the noise and judge with Ember, a permanent store kept updated; the base for the per-repo review guide, per-PR features, the regression and XGBoost selector, and evals over our own merged PRs (agent-design Suite 3).
- `src/strataagent/models.py`, `src/strataagent/migrations/20261211_0d568206dac3_review_data_store_tables.py` (**new**): `rd_prs`, `rd_items`, `rd_files`, `rd_repos`, `rd_review_runs`, `rd_syncs`.
- `src/strataagent/reviewdata/` (**new**): `features.py` (version `f1`, Git-only preflight features), `collect.py` (GraphQL, ten pull requests a page, newest-updated first, stops at what it has read, refreshes the last 14 days), `triage.py` (rules for the unmistakable, then one Ember call per item for class, severity, category and validity; errors recorded, service failures retried later), `live.py` (the `rd_review_runs` row), `cli.py` (`strata-agent review-data collect|judge|update|stats`).
- Features `f2` (Jonathan: as many as possible): `reviewdata/patchfeatures.py` (**new**, about 50 edit-kind counters and their rates), `contextfeatures.py` (**new**, process, repository and history groups), `enrich.py` (**new**, fetches patches and repository facts, computes the record); `rd_files` and `rd_repos` hold the patches and repository facts so a new definition is a recompute, not a refetch. The pull-request query also reads commits, checks at the head, force pushes, requests and the raw body.
- `src/strataagent/reviewdata/methods.py` (**new**): the plug-in point for optional review methods (logged in the configuration and `config_id`) and extra feature groups, so the separate repository-guide work slots in without changes here; nothing is registered yet.
- `src/strataagent/review/dispatcher.py`: logs each review that reached the model, best effort; `ReviewRuntime.log_review_data` switches it off (the test helper does).
- `src/strataagent/settings.py`: `review_data_model` (default `small`, the group, so the judge follows the current small model); `web/` settings fixtures and generated types follow.
- Review round 1 (PR 87, 26 findings, all taken): outcomes and `open_hours`, `participants` out of the features (outcomes, not inputs); `hist_author_merged` counts only earlier merges; a live record is refused when the head moved; `config_id` carries a hash of every setting; the judge prompt no longer shows the thread outcome; `parse_verdict` validates instead of guessing; thread `author_replied` also reads the last ten comments; an unreadable repository leaves no watermark; patches cut or missing, and fewer files fetched than changed, mark a row `unreliable`; removed `--` lines are counted; test counters are for test files only (`prod_assert_*` apart); rules no longer drop security scanners or `LGTM, except ...`; logging happens after the status comment and cleanup and warns when it fails.
- `docs/review-data.md` (**new**), `tests/unit/test_review_data.py` (**new**, 16 tests), `tests/unit/test_review_features.py`, `test_review_data_cli.py` (**new**), `test_review_dispatcher.py`, `test_review_pipeline.py` (the data log reads each review's files, so those tests route them), `test_server.py`.

**The review also shows on the PR's Checks tab**
Jonathan: wire the review app into the checks part of a PR, as the third-party review agents do (progress, outcome, findings), keeping the comment. Needs the GitHub App to have **Checks: Read & write**; until it has, one 403 switches the check runs off for that process and everything else carries on. Branch `claude/check-runs`.
- `src/strataagent/review/github.py`: `create_check_run`, `update_check_run`, `checks_off`.
- `src/strataagent/review/status.py`: a check run named `strata-agent review` is created when a review starts (in progress), updated with the tool-call progress, and completed with the outcome: `neutral` with annotations on the posted findings' lines (blocker as failure level, major as warning, minor as notice; at most 50), `success` for nothing to flag, `skipped` for a PR it does not review (draft, bot, fork, too large...) and `neutral` for a review that did not finish. Never a `failure` conclusion: a review is advice and must not hold up a merge.
- `src/strataagent/review/pipeline.py`: the post result carries `annotations` for what was posted, passed through the same outbound text check as the review. `src/strataagent/review/dispatcher.py`: `_result` hands the post result to `ReviewStatus.finish`. `docs/review.md`: 'The Checks tab'.
- A refusal only switches check runs off when it is the missing permission, not a rate limit; a failed create is not repeated (the outcome is one create that completes the run); held-back findings are `neutral`, never `success`; annotations beyond 50 are noted in the summary.
- `tests/utils/review_fixtures.py` (checks off by default), `tests/unit/test_review_status.py`, `test_review_pipeline.py`: the create/update/complete sequence and annotations, each conclusion, a skipped run, a 403 switching it off.

**Template continuations and spin-offs: a run proposes work outside its scope, the harness files it, a person may approve it (branch `claude/project-thread-pg4c8c`)**
agent-design `orchestration.md` §6, `pipelines.md` §7f and `outputs.md` §7c: a run that finds work it should not do ends with `Complete(spun_off=[...])`, and each proposal becomes a child pipeline run of the same template (or a recorded refusal). A template declares one continuation edge per relation it offers: `blocks_this` (the run ends `blocked`, its stage waits on the child, then gets a fresh attempt with the child's report) and `follows_this` (the parent does not wait). An edge is `auto`, or `approval`, which opens a `spinoff_approval` gate bound to the proposal as filed. Asked by Jonathan ("yes do templates"), as the last unbuilt gate kind.
- Review follow-ups (PR #82): `Complete` now follows each edge's own `on.status`; `check` refuses an edge whose relation can never reach its status; `paths` and `kinds` must be lists and are capped at 20; `spun_off` is dropped when a template offers none; `advance_all` logs and skips a failing row; `advance_pipeline` takes the checkpoint lock before resuming a stage; deleting a run that a template pipeline waits on ends that pipeline run (`run_deleted`); `reply` and `cancel` treat a gate-less spin-off as unknown, like `get`; the downgrade drops `spinoffs` before rebuilding `pipeline_runs` on SQLite. Web: the badge says 'Not started' for a dropped proposal and the mocks keep template spin-off fields and answer with a full `GateView`.
- Review round 2 (PR #82): filing takes a per-subject advisory lock on Postgres before it counts open work; the expiry sweep abandons every lapsed child and commits once before waking parents; a pass claims the pipeline run's checkpoint before resuming or parking (a stale pass does nothing); deleting a run cancels its open approvals and abandons their held children, and a template pipeline whose run vanished is ended (`run_deleted`); `pipeline_runs.pipeline_name` is 140 characters so `template:` plus a 120-character name fits; `expires_after_s` is at most a year; a resumed attempt keeps the task's pinned pictures; `dependency_attempts` is per stage; a late answer to an approval is a lapse; stored proposals that are malformed are declined, not fatal; a deleted child run shows no link. Tests: all three gate kinds paged with one-item pages, and a live HTTP test that lists, answers and starts a spin-off.
- Visual baselines: `web/tests/visual/baselines/screens-runs--proposed-work*` (**new**, light and dark, written by `update-visual-baselines.yml`). The 'started' story is 28px shorter than first drawn because its child run now exists in the mock; no other baseline moved.
- `src/strataagent/continuations.py` (**new**): `SpinoffPolicy` (`max_per_run` 2, `max_depth` 0, `max_per_subject` 8, `relations`), `Continuation` (`on`, `target: self`, `params`, `carry`, `gate: auto | approval`, `run_as`) and `check`, which refuses a declaration the harness could not honour with a sentence (an offered relation with no edge, an edge for a relation not offered, two edges for one relation, the built-in approve-then-execute edge, `on.expr`, `run_as: service`, carry kinds a spin-off edge cannot deliver, a channel on an approval). `normalise_spinoffs` is what `Complete` accepts. `GateChannel` moved here from `engine.py` (still `engine.GateChannel`).
- `src/strataagent/engine.py`, `src/strataagent/store.py`: `RunSpec` and `TemplateSpec`/`TemplateIn`/`RunCreateIn` carry `spinoffs`, `continuations` and (`RunSpec`, `RunCreateIn`) `subject`; a declaration that fails `check` is refused when the template is saved or the spec built. A run created with `spinoffs` belongs to a one-stage pipeline run, so there is a stage to wait on a child.
- `src/strataagent/tools.py`, `src/strataagent/worker.py`: `Complete` gains a `spun_off` array (only the relations offered, at most `max_per_run`) and refuses, with a reason the run can act on, a `blocks_this` proposal from a run that is not ending `blocked`, an over-long title or rationale, or too many proposals.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261211_950e69fc9629_*.py` (**new**): `pipeline_runs.parent_pipeline_run_id`, `spun_off_relation`, `spinoff_depth`, `subject`, `abandon_reason`; table `spinoffs` (one row per proposal: filed or declined with the rule that stopped it, and the gate fields). Unique on (run, position), so a proposal is filed once however many workers look.
- `src/strataagent/spinoffs.py` (**new**): `file_for_run`, caps (per run, depth, open pipeline runs per subject), a child's opening message (the template's own, then the proposal and the parent's outcome as `trust="untrusted"` blocks with `<` and `>` escaped; never a transcript), `after_run` and `resume_run` (a stage parks on its `blocks_this` children, a dead child blocks it as `dependency_abandoned`, a stage is not sent round the same dependency more than twice), `advance_template`/`advance_all` (the worker's pass over template pipeline runs), and the gate (`reply`, `cancel`, `expire`: approving starts the child, a no, a lapse or a cancel abandons it, and a waiting template parent is told at once; a pipeline owned by other code finds out when it next advances).
- `src/strataagent/pipelines.py`: `advance_pipeline` files a stage run's proposals, parks the stage on a `blocks_this` child and starts the next attempt when it is done (as a hand-over, so it uses no retry).
- `src/strataagent/gate_api.py`, `src/strataagent/server/app.py`: `spinoff_approval` is the third kind on `/api/gates` (`gate_s...`); the list pages across three tables. **New** `GET /api/runs/{id}/spinoffs`.
- `web/src/screens/RunSpinoffs.tsx` (**new**), `RunDetailScreen.tsx`, `src/api.ts`, `src/mocks/handlers.ts`, `src/mocks/fixtures.ts`, `stories/runs.stories.tsx`, `tests/integration/RunsScreen.test.tsx`, `openapi.json`, `api.generated.ts`: the run page shows the proposed work, why one was not started, and "Start this work" / "Do not start" for an open approval.
- `tests/unit/test_spinoffs.py` (**new**, over 50 tests): declaration refusals, what `Complete` accepts, `follows_this` and `blocks_this` through the real worker, a dead child, the dependency bound, depth, the subject cap, every decline reason, approval (yes, no, stale digest, cancel, lapse, a blocked parent), paging across the three gate kinds, a stage in a pipeline other code owns, and the HTTP routes.
- `docs/implementation-plan.md`, `tests/unit/README.md`: the gate item and the ledger rows.
- Design adaptations, each in the agent-design decision row: `params` carry literals only (no expression language here) and `on.expr` is refused; the approve-then-execute edge is built in rather than declared; a spin-off approval is answered at the run page and the API, and posting it on a channel is refused until channels carry it; `run_as: service` is refused (no service principal yet); `bind` is `report_hash` only, since a proposal cannot change once filed; the per-subject cap lives on the template's `spinoffs` because this app has no declarative pipelines. Not built: the `health=` queries (`orphan_dependency` and the others), and a per-gate delivery lock beyond the unique key.

**Comment limit 15 (was 10), `review_max_comments`, and review profiles**
Owner's decision: a normal profile (one pass, 15 comments) and an extended one (two pooled passes, no limit), the extended one used only for the benchmark for now. Branch `claude/review-profiles`.
- `src/strataagent/review/post.py`: `DEFAULT_MAX_COMMENTS = 15`; `plan_post(max_comments=None)` posts every postable finding.
- `src/strataagent/settings.py`, `review/pipeline.py`: setting `review_max_comments` (a number to 100, or `none`; default 15); `ReviewRuntime.max_comments` is passed to the post stage.
- `src/strataagent/review/profiles.py` (**new**): `normal` and `extended`.
- `src/strataagent/cli.py`, `review/bench.py`: `review bench --profile normal|extended` (`--passes`, `--max-comments` override); the findings file records `max_comments`.
- `web/` (settings type, fixtures, settings screen test), `docs/review.md`, `docs/review-prompt-changes.md`, `docs/progress.md`.
- `tests/unit/test_review_profiles.py` (**new**), `test_review_post.py`, `test_server.py`.

## 2026-12-10

**A reply on the gate resource always names the digest it answers (branch `claude/project-thread-pg4c8c`)**
agent-design `outputs.md` §7d binds a clarify reply to the question shown, and refuses an answer to a changed question; the one gate resource let a clarify reply through without it (only approvals needed one). Found reviewing agent-design's record of the build.
- `src/strataagent/gate_api.py`: `bound_digest` is required for every kind, so a clarify answer to a question that changed since it was read is refused, as on the run page; the opening comment and `ReplyRequest` say so.
- `tests/unit/test_gate_api.py`: replies carry the digest; a bare or stale clarify reply is refused and the gate stays open; over HTTP a bare reply is a 400.

**One gate resource: list, read, answer and cancel across both kinds (branch `claude/project-thread-pg4c8c`)**
agent-design `outputs.md` §7d and `api.md`: everything waiting on a person is one resource, `GET /v1/gates?answerable_by=me&state=open`, one reply path and a `:cancel`, whatever the kind. Clarify questions and approvals lived at `/api/runs/{id}/questions` and `/api/questions/{id}/replies`, and the vectorisation edge approval at `/api/gates/{n}/replies`, so a person had no one place to look.
- `src/strataagent/gate_api.py` (**new**): `GateView` in the shape of `gate.schema.json` (question with options and the named action, `bound_digest` as `sha256:`, principal set and a note saying who may answer, channels with the posted ids, replies with `from`, a resolution with `outcome` `resume`, `execute`, `continue`, `amend` or `decline`, `expires_at`, `created_at`), `list_gates` (newest first across both tables, `state`, `answerable_by=me`, `limit`, `cursor`), `get`, `reply` and `cancel`. Ids are `gate_c` or `gate_e` plus the row id padded to ten digits, which fits the schema's `Id` and cannot collide between the two tables.
- `src/strataagent/server/app.py`: **new** `GET /api/gates`, `GET /api/gates/{id}`, `POST /api/gates/{id}:cancel`; `POST /api/gates/{id}/replies` now takes the schema's `ReplyRequest` (**changed**: it took the edge approval's `{decision, bound_digest}` and an integer id; that body is gone, and the web app answers an edge approval through this route). The `/api/questions/...` routes stay for the run page.
- `src/strataagent/clarify.py`: `cancel` (state `cancelled`; the parked run ends `failed` with `gate_cancelled`, and a pipeline stage that asked is blocked); `reply` takes the `ref` of the channel message the caller says it answers, kept on the `ui` reply row. `src/strataagent/gates.py`: `cancel` for the edge approval (blocks its pipeline, `approval_cancelled`), `GateRecord.gate_ref`, `record_of`. `src/strataagent/channels.py`: the outcome line for a cancelled question.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261210_76740e8c5c56_*.py` (**new**): `gates.opened`, `clarify_replies.in_reply_to`.
- `web/src/screens/VectoriseDetailScreen.tsx`, `web/src/mocks/handlers.ts` (the reply mock returns a `GateView`), `web/openapi.json`, `web/src/api.generated.ts`: the candidate review answers through the one reply path.
- `tests/unit/test_gate_api.py` (**new**), `tests/integration/test_server_api.py`: both kinds listed and paged, answered and cancelled, over HTTP with the schema's `from`.
- `docs/implementation-plan.md`: the gate item says one gate resource lists, answers and cancels both kinds. `tests/unit/README.md`: a ledger row for `gate_api.py` and `test_gate_api.py`.
- Review findings fixed: the list picks its page from `(time, id)` keys and loads only those gates, and the cursor is opaque (time and id), so it holds after its gate is deleted; an edge approval now stores when it was asked (`gates.opened`, migration backfills `expires` minus seven days) and is ordered by that; a run-page answer's `channel_message_ref` is kept in its own column (`clarify_replies.in_reply_to`), so it cannot collide with the polled comment's row; cancelling a gate past its time reports it expired, not cancelled, and a cancel locks the pipeline row before reading it; an approval's outcome comes from what was said, so it stays `execute` after its run is deleted; an edge decision is returned as the reply it was (who, when) and `resolution.reply_id` names it. Left as it is: a gate whose run is deleted between the committed answer and the response reads 404, which is true of the gate by then.
- Design adaptations, asked in the PR: `answerable_by=me` is every open, unexpired gate, since the app has one authenticated person who is always in the principal set; the schema's `ReplyRequest` has no digest, so an approval reply must also send `bound_digest` (an extension, because the gate may have been re-asked over changed files since the person looked and a bare click would approve what they never saw), while a clarify reply without one answers the question as it stands; `cancelled` is a state of both kinds. Not built: `spinoff_approval` (no template continuations yet) and channel adapters that answer with their own credential (the worker polls the channel itself).

**A pipeline stage can ask for approval (branch `claude/project-thread-pg4c8c`)**
agent-design `formats.md` §5a lets any run ask for an approved action; `open_gate` refused it for a pipeline stage because the pipeline would wait on a run it did not follow. Now a yes starts the execute run as the stage's own attempt.
- `src/strataagent/pipelines.py`: `replace_attempt(s, pr, previous, replacement)` makes the replacement the stage's active attempt (it backfills the attempts list, then checkpoints), so the asking run counts as superseded and `worker._superseded` does not finalise it.
- `src/strataagent/clarify.py`: the refusal in `open_gate` is **removed**; `_start_execute_run` gives the execute run the asking run's `pipeline_run_id` and `stage_name` and calls `replace_attempt`. The next `advance_pipeline` drives it and records its outcome as the stage's.
- `tests/unit/test_approve_action.py`: the refusal test is replaced by one for the hand-over and one that advances a real pipeline through an approval to `done`.
- Review findings fixed: `open_gate` refuses `AskUser` for a run whose spec did not grant it (a stage's own tool group may offer the tool, so the execute run could ask again and loop); `worker.tick` leaves a queued hand-over to `advance_pipeline` (`_is_stage_handover`: the generic tools are not the stage's); `replace_attempt` takes the checkpoint lock, loads the pipeline fresh and refuses unless the asking run is still the active attempt (a rolled-back gate stays open); the hand-over is recorded in `handovers` so it does not use up a retry attempt (`_tries`).
- Not changed: a pipeline is code, not a stored row, so whatever starts it must call `advance_pipeline` again after the answer (as it must after a clarify answer today); the worker has no generic way to do that.

**Approvals are bound to the bytes of their staged files (branch `claude/project-thread-pg4c8c`)**
agent-design `formats.md` §5a: an approval is bound to the action and the bytes of the staged files, and lapses with `approval_inputs_changed` if they change. A run's files here are content-addressed artifacts, not a workspace of paths, so the files that can be hashed are staged paths written `artifact://<sha256>`; that is a design adaptation, and a staged path that is anything else still has no bytes to hash (asked of Jonathan in the PR).
- `src/strataagent/clarify.py`: `inputs_digest` hashes the stored bytes of each `artifact://` staged path (a missing or altered blob counts as changed) and the digest the reply is bound to now covers it; asking over an artifact that does not exist is refused; a bare yes over files that changed is refused with `approval_inputs_changed`, the question is re-bound to the files as they are (a conditional update, like the claim in `reply`), and every principal reply so far is spent, so none is replayed against the new question. A blob that is gone is refused, at ask time and later, never bound as a digest a second yes could match. Files are read under the run's artifact root (kept on the gate as `artifact_root`), not only the default one.
- `src/strataagent/builtins.py`: `AskUser` passes its `artifact_root` to `open_gate`.
- `src/strataagent/channels.py`: the question comment's marker carries the digest (the old marker is still found), so a re-asked approval is posted again as a new comment; the reply that was refused is marked acted on so polling does not apply it twice.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261210_1d1bec854aa1_*.py` (**new**): `clarify_gates.inputs_digest` and `artifact_root`.
- `tests/unit/test_approve_action.py`, `test_channels.py`: bound to bytes, changed file refused and re-asked, replay refused, missing file refused, re-asked on a thread.

**Independent review passes, pooled (`review_passes`)**
ReviewBench (57 pull requests, six languages) showed two independent passes found 6 to 8 points more of the known defects than one (paired t +2.2 to +2.5) with unchanged precision at about twice the cost, and a third added nothing; a second look at the first pass's own findings and the `References` and `BaseRead` tools did not clear the noise. Branch `claude/review-pooled-passes`.
- `src/strataagent/review/passes.py` (**new**): candidates (every finding with its pass) and `pool` (findings within three lines of each other in one file are one point, strongest wording, more passes first).
- `src/strataagent/review/pipeline.py`: `ReviewRuntime.passes`; `review_stage` takes a name, `skip` and `tolerate`; `pass_stage`, `merge_stage`; `build_pipeline` adds them when `passes` is above 1. The extra passes are copies of the first, wait for it to finish and skip follow-up reviews.
- `src/strataagent/pipelines.py`: `AgentStage.skip` and `AgentStage.tolerate` (a tolerated stage is never retried through an MCP task, which can block the pipeline).
- `src/strataagent/settings.py`, `review/runtime.py`, `cli.py` (`review bench --passes`), `review/bench.py` (candidates and pool beside the findings file), `web/` (settings type and fixture).
- `docs/review-prompt-changes.md`, `docs/review.md`, `docs/progress.md`: the measurements and the setting. Default is 1.
- `tests/unit/test_review_passes.py` (**new**), `test_pipelines.py`, `test_server.py`.

**A review post that GitHub answers with a 500 or a rate limit is asked again**
A review of strata-takeout #45 was lost at the post step to a GitHub 500, after its whole cost; three more were lost to "API rate limit exceeded". Branch `claude/post-retry`.
- `src/strataagent/review/pipeline.py`: `post_review_retrying` asks again after 5, 15, 45 and 120 s for a 5xx, an unreachable GitHub or a rate-limit answer (not for a 422 or other refusals), looking first for the review the failed call may have made so none is posted twice.
- `src/strataagent/review/dispatcher.py`: a post-stage failure from GitHub (5xx, 429, rate limit) is recorded `infra_failure`, so a later poll takes the head again (up to three times).
- `tests/unit/test_review_pipeline.py`, `test_review_dispatcher.py`: the retry, the duplicate guard, no wait on a refusal, giving up after the waits, the marker.
- Outside the repo (dotfiles): the one-minute check now starts passes over only the repositories with PRs updated in the last ten minutes; a full pass over every repository was listing 71 repositories each time and used up the app's hourly allowance.

**Every PR the poller sees gets a status comment, and a draft is reviewed once it is ready**
Jonathan: it is hard to tell whether a PR has been seen; comment on all of them, drafts and bots included, either "not reviewing because X" or the live review status. Branch `claude/status-all`.
- `src/strataagent/review/dispatcher.py`: `review_pr` writes the status comment whenever it skips a head (draft, bot, fork, too large, dependency-only or documentation-only, head older than the review start) when reviews are posted; a dry run or history run writes nothing. `_ready_after_draft`: a head skipped as a draft is taken again when the PR is no longer a draft (no new push needed).
- `src/strataagent/review/status.py`: `ReviewStatus.not_reviewing(reason)`.
- `src/strataagent/models.py`, `migrations/20261210_7db2eda024f2_pr_reviews_noted_at.py` (**new**): `pr_reviews.noted_at`, set when the status comment has said what became of the head. `dispatcher._backfill_notes` says it (up to 30 a pass) for current heads skipped before the comment existed or in a dry run, so no PR touched since the start stays silent; later polls leave them alone. `review_pr` also takes a ready draft again for `review run` and mentions, not only the poll; `not_reviewing` takes a crashed attempt's 👀 off.
- `docs/review.md`: the skip comments, the backfill and the draft rule.
- `tests/unit/test_review_dispatcher.py`: the comment for each skip reason, nothing on a dry run or a history run, the backfill (once), a draft reviewed once ready (poll and `review_pr`), a stale 👀 removed.

**Revert the v4 method line; keep the reading change (branch `claude/revert-v4-line`)**
Jonathan: recall is the first objective, cost second. Measured on 57 PRs in six languages, one run each, Ember: the v4 line (conditional changed-contract sentences) lowered recall by 6.2 points against v3 (paired t -2.4). v3 method text plus the reading paragraph and tools: recall 40.4 % against 41.6 % for v3 (paired -1.3 points, t -0.5) and 36.5 % for main (+5.4 points, t 2.1), 12.2 turns (v3 15.0), $0.0238 a review (v3 $0.0279), precision 88.7 % (v3 91.9 %).
- `src/strataagent/review/envelope.py`: the four lines of the v4 method text removed. `docs/review-prompt-changes.md`: row v6, decision and the closed open item.

**Gate channels, part 2: principal sets, a reply audit row for every answer, the outcome posted back, and replies to closed gates (branch `claude/project-thread-pg4c8c`)**
Jonathan: implement the gate design as well as possible and close the gaps rather than leave them. agent-design `formats.md` §5a (who may answer, rule 3: a reply to a closed gate is recorded and resumes nothing) and `common.schema.json` `PrincipalSetRule`.
- `src/strataagent/principals.py` (**new**): the rules (`principal`, `requested_by`, `trigger_owner`, `pr_author`, `issue_reporter`, `issue_assignee`, `named`, `team`) and their words.
- `src/strataagent/channels.py`: rules are resolved when a reply arrives (a reassigned issue's new assignee may answer, the old one may not), through the issue and team membership on GitHub; a rule that names nobody adds nobody, and a question nobody can answer says so and points to the run page. `poll` also reads gates closed in the last 7 days and records what is said there without acting on it. `mirror` posts how each gate ended, once.
- `src/strataagent/clarify.py`, `src/strataagent/models.py`, `src/strataagent/migrations/20261210_35d62f53c37f_*.py` (**new**): `clarify_gates.principal_json` and `mirror_ref`, `clarify_replies.channel`; an answer on the run page leaves a `ui` reply row too, so every answer has an audit row; `acted_on` is set on the reply that answered.
- `src/strataagent/review/github.py`: `issue` and `is_team_member`.
- `src/strataagent/engine.py`, `store.py`, `cli.py`: `RunSpec.answerable_by` and `requested_by`, the same on `RunCreateIn`, `run --answerable-by` (repeatable: a rule name, `@login`, `org/team`) and `--requested-by`; naming either without a channel is refused.
- `web/`: the run page names who may answer and that the outcome is recorded on the thread, and labels a run-page answer and a reply that came after the question closed; mocks, tests, generated API types.
- Fixes for review findings that arrived on the merged channels PR: a reply is read whole before it can count as an option (a long reply that was cut is words, never a bare "approve", and a comment is only sanitised up to 8000 characters, which bounds the hidden-markup scan); an option label that ends in punctuation matches as written; the agent's own comments are told apart by their opening `<!-- strata-` marker, not the token's login, so an owner using their own token can answer; a question GitHub accepted but the worker did not record is found by its marker, not posted twice; a duplicate reply row from another worker is skipped; `worker.tick` logs and carries on when channel sync fails; an answer on the run page hands over the participants' replies too; `replied_by` holds a 39-character login; `acted_on` has a server default; the run page says "Channel" rather than claiming the question was posted. Not done, and why: a lock per gate for two workers delivering at once (one worker process runs today), and replies past the client's 1000-comment ceiling (a strata-python limit; raised there rather than worked round here).
- `tests/unit/test_channels.py`, `test_cli.py`: each rule, team membership, reassignment, the nobody-can-answer wording, mirror once and retry, late replies.

**Gate channels: a question is also posted on a GitHub PR and a principal's reply there answers it (branch `claude/project-thread-pg4c8c`)**
Jonathan chose "channels first" for the remaining gate slices. agent-design `outputs.md` §7d (a gate has channels and the external ref its replies are matched on), `medium.md` §5c, `formats.md` §5a (who may answer).
- `src/strataagent/channels.py` (**new**): `deliver` posts each open gate's question as a PR conversation comment (through `rewrite_outbound`, naming who may answer), `poll` records the comments made after it, `classify` makes each reply a `principal` (the review `tag_allow`, else the repository owner), a `participant` or `automation` (a bot, this bot), and the first principal reply answers the gate. A reply is matched to an option only if it names its id or label exactly (`match`); otherwise it is the person's own words. `sync` runs from `worker.tick` and builds no GitHub client when no open gate has a channel.
- `src/strataagent/clarify.py`: `reply` takes `replied_by` (the login the harness attested) and `others`; a *resume* gets the participants' replies in a run-nonced `<other_replies>` block beside the answer, an execute run never does (`formats.md` §5a rule 2). Records carry `channel` and `replies`.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261210_9cf8c600ce53_*.py` (**new**): `clarify_gates.channel_json` and `external_ref`; table `clarify_replies` with a unique `(gate_id, ref)`, so polling a comment twice records it once.
- `src/strataagent/engine.py`, `src/strataagent/store.py`, `src/strataagent/cli.py`: `RunSpec.channel` (`GateChannel`, `owner/repo#N`), `RunCreateIn.channel`, `run --channel`; a channel without `ask_user` is refused; deleting a run deletes its replies.
- `web/src/screens/RunQuestions.tsx`, `web/src/mocks/handlers.ts`, `web/stories/runs.stories.tsx`, `web/tests/integration/RunsScreen.test.tsx`, `web/openapi.json`, `web/src/api.generated.ts`: the run page says where the question was also posted and lists each reply with whether it counts; an answered question names who answered on the channel. Story `WaitingOnAChannel` (baselines added by the workflow).
- `tests/unit/test_channels.py` (**new**, real HTTP against the loopback GitHub from `http_server`), `tests/unit/README.md`, `docs/implementation-plan.md`.
- Review fixes: a reply with nothing left once its hidden parts are stripped is not recorded (it wedged the gate and crashed every worker tick), `sync` logs and returns when `review.json` is malformed instead of stopping the worker, and the `<other_replies>` block keeps the latest 10 replies within 6000 characters and says how many it left out.
- **Not built, and said so**: a second channel type (Jira, chat, email), mirroring an answer back as a record, `answerable_by=me` across gates, principal sets other than the allowlist, per-gate reply thread matching (GitHub conversation comments are not threaded, so the rule is "after the posted comment"), and `GET /v1/gates` / `POST /v1/gates/{id}/replies` (the run page's `/api/questions/...` routes are still the only reply API; the adapter calls the same `clarify.reply`).

**The review agent reads less: Definition, Outline, grep context and a reading paragraph (branch `claude/review-read-less`)**
Jonathan: improve the review agent's efficiency (fewer turns, smaller requests) with better tools and context. Measured on 57 PRs across six languages (TypeScript, Python, Go, C#, JavaScript, Rust), one run each, Ember reviewer and judge, paired against the same prompt without this change:
- turns 14.8 to 12.8 (paired t -2.8), cost per review $0.0277 to $0.0232 at list price (t -3.4), mean request 38.2k to 34.1k tokens (t -3.6); recall unchanged (41.6 % both), precision 91.9 % to 90.0 %, composite score 0.491 to 0.491 (the efficiency share of the score is small).
- `src/strataagent/review/tools.py`: the review agent is also offered `Definition` and `Outline` (shared module `repotools.py`).
- `src/strataagent/review/envelope.py`: a "Reading" paragraph: results are re-sent every turn, so read what you need; Outline, Definition, grep `context`, ReadFile ranges; the diff already shows the changed lines.
- Measured again on current main (v3 plus the v4 line), 56 PRs: score 0.449 to 0.481, recall 36.5 % to 39.6 % (not significant), precision 90.8 % to 94.0 %, turns 11.6 to 12.9, cost per review $0.0230 to $0.0236. Also found: the v4 line itself lowers recall against v3 by 6.2 points (paired t -2.4) while saving 3.4 turns and 17 % cost (`docs/review-prompt-changes.md`). Not separated: which half (tools or paragraph) does the work; per-language differences are inside the noise (8 to 10 PRs a language, a standard error of about 5 points). Other variants tried on the same PRs (wider scope with performance, accessibility and API findings; a 150-line window) did not beat the baseline: see `docs/progress.md`.

## 2026-12-09 (approve gates)

**Approve-action gates: a yes starts a fresh run that takes one named action (branch `claude/project-thread-pg4c8c`)**
Jonathan: pick up the other gate slices. This is the second, `approve_action` (`outputs.md` §7d, `formats.md` §5 `kind: "approve"`); spinoff approvals and channels follow.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261209_c72d5d046828_*.py` (**new**): `clarify_gates` gains `kind` (default `clarify`), `action_json` and `execute_run_id`.
- `src/strataagent/clarify.py`: `ClarifyAction`; `open_gate(..., action=)` fixes the options to Approve and Decline and binds the digest to the action (a clarify digest is unchanged); `reply` on an `approve` with no note queues `_start_execute_run` and ends the asking run, anything else resumes it as before. The execute run is a child (its spend counts in the same tree budget), gets the original task and the action in `<approved_action nonce=...>`, not the transcript, and cannot ask again (`ask_user` off).
- `src/strataagent/builtins.py`: `AskUser` takes `kind: "approve"` and `action`; an empty target or missing steps is an error the model reads. **Correction** to the entry above: `kind: approve` is no longer refused.
- `src/strataagent/engine.py`: `end_approved_run`.
- `web/src/screens/RunQuestions.tsx`, `web/src/mocks/handlers.ts`, `web/stories/runs.stories.tsx`, `web/tests/integration/RunsScreen.test.tsx`, `web/openapi.json`, `web/src/api.generated.ts`: the action is shown (operation and target in bold, steps, files), the button reads "Send reply", an answered approval links the run that took it; story `WaitingForApproval` (baselines added by the workflow).
- `tests/unit/test_approve_action.py` (**new**), `tests/unit/test_clarify.py`: tests; `docs/implementation-plan.md`.
- Review fixes: blank `operation`, `target` or `steps` is refused (stripped first); the acting run gets `RunSpec.keel_tools` (new, with `worker.default_tools_for_run`) so turning `ask_user` off does not leave it with no tools; the link says the run "was started" to take the action, since it is only queued; the mock server creates the child run its link points to.
- **Not built, and said so**: the bytes of staged files are not hashed (`formats.md` §5 says an approval lapses when they change; here only the action and path names are bound), a pipeline stage cannot ask for approval (refused when it asks, since the pipeline would wait on a run it does not know), principal sets.

## 2026-12-09

**Repository tools as a shared module; lenient inputs, several files per call, Outline and Definition (branch `claude/repo-tools`)**
Jonathan: the read, search and list tools are universal, so other agents should use them; take several inputs in one call; be lenient where the intent is clear and strict with helpful errors otherwise; try an outline and a definition lookup, and keep them in the library but only on the review agent where the measurements say they help.
- `src/strataagent/repotools.py` (**new**): `RepoView` (a git checkout at one commit, line numbers on or off) and the tools over it: `ReadFile` (`paths` for several files; a folder is listed; a missing file names the closest paths), `Grep` (`context` lines, or `function` for the whole enclosing function), `ListFiles` (a missing folder answers with the nearest one that exists), `Definition` (where a name is defined and its first lines; `names` for several), `Outline` (signatures and line ranges: Python by `ast`, other languages by a line pattern; `paths` for several), and `repo_tools(view)`.
- `src/strataagent/review/tools.py`: the generic tools moved out; `ReviewWorkspace` extends `RepoView`; the review agent keeps ReadFile, Grep, ListFiles, FileDiff, RunCheck and Complete (they now have the lenient inputs). `Definition` and `Outline` are not offered to the review agent: in the ReviewBench runs the model called them about once a run and the score did not improve (see `docs/progress.md`).
- Review round: a multi-item call stays under the 24,000-character limit above which a result is stored (20,000), names the items it did not read, is an error only when every item failed and ignores a window given beside the list; Grep with `context` or `function` limits matches, not rows; the Python outline reaches definitions under if/try and three levels down.
- `tests/unit/test_repotools.py` (**new**); `test_review_tools.py` follows the lenient behaviour (a folder given to ReadFile and a missing folder given to ListFiles are answered, not refused).

**Clarify gates: a run asks a person and waits as `waiting_human` (branch `claude/project-thread-pg4c8c`)**
Jonathan: implement the first gate slice agent-design decided on 2026-12-05 (`spec/keel/decisions.md` §14a "Clarify gates, first slice"; `outputs.md` §7d; `triggers-and-runs.md` §10; PR 18 there). Until now `waiting_human` was only an engine status and `gates.py` held only the vectorise edge approval. Wording from the `agents` glossary: the check that ends a run stays "completion gate" (the glossary's own scope note says Keel's schema identifier `gate` names the wait for a person, so the two do not clash in prose), and the wait is a "clarify gate" in code and "question" in the web app.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261209_a16de528bcbe_add_clarify_gates.py` (**new**): `clarify_gates` table, with a partial unique index so a run can have only one open gate. A separate table, not a widened `gates`: that one is tied to a pipeline run and an SVG candidate.
- `src/strataagent/clarify.py` (**new**): `open_gate`, `reply`, `expire`, `list_for_run`. The reply is bound to `bound_digest` (SHA-256 of question, context and options), claims the gate with a conditional update and resumes the run in the same transaction; the same answer twice returns the same record; an answer to a changed question or a late one is refused. Expiry is 7 days (a constant: there is no `defaults.policy` file here yet) and blocks the run as `clarify_expired`.
- `src/strataagent/builtins.py`: `AskUser` (`make_ask_user_tool`), clarify only (2 to 4 optional choices); `kind: approve` is refused until the approval slice. Not in `keel_builtin_tools()`: granted per run.
- `src/strataagent/engine.py`, `src/strataagent/tools.py`: `ToolSpec.parks_run` and `ToolResult.waiting_gate_id`. A parking tool must be the only call in its turn (same `terminal_not_exclusive` refusal as `Complete`); the engine parks the run as `waiting_human` with no model call and records `gate_opened`; `resume_from_human` puts the run back to `queued` (not `running`: a worker drives queued runs) with the answer as the next user message and records `gate_resolved`; `block_waiting_run` ends it on expiry. `RunSpec.ask_user` grants the tool.
- `src/strataagent/worker.py`, `src/strataagent/store.py`, `src/strataagent/cli.py`: the worker expires gates each pass and builds the tool for `ask_user` runs; `RunCreateIn.ask_user`; `run --ask-user`; deleting a run deletes its questions.
- `src/strataagent/server/app.py`, `web/openapi.json`, `web/src/api.generated.ts`: `GET /api/runs/{id}/questions`, `POST /api/questions/{id}/replies`. **Differs from the design on one point:** the design's single `POST /v1/gates/{id}/replies` is already taken here by the vectorise edge approval's integer ids, so clarify replies have their own path until the two resources are one.
- `web/src/screens/RunQuestions.tsx` (**new**), `RunDetailScreen.tsx`, `web/src/api.ts`, `web/src/mocks/handlers.ts`: the run page shows an open question with its options, an optional note and one filled "Send answer" button; answered and expired questions stay listed. The section is absent for runs that asked nothing, so no baseline moves.
- `docs/implementation-plan.md`: the clarify gate milestone and what stays open. `docs/overview.md`: `waiting_human` in the engine's state line points to `clarify.py`. `tests/unit/README.md`: the coverage-ledger row for `clarify.py`.
- `tests/unit/test_clarify.py` (**new**), `web/tests/integration/RunsScreen.test.tsx`: park without a model call, resume with the answer, repeat and conflicting replies, stale digest, bad options, expiry (by reply and by worker pass), one open gate per run, exclusivity, grant by spec, deletion; the page flows.
- Review fixes (strata-agent's own review of this PR): an expired question also ends a pipeline run that was `waiting` on it (as `gates.expire` does); `GET /api/runs/{id}/questions` answers 404 for a missing run; option labels are capped at 200 characters. From CodeRabbit: `step_one` returns a `waiting_human` run before rebuilding its tools (a failed MCP discovery could otherwise fail a run that is only waiting); the refusal sentence shows beside the form, not only to a screen reader; reading an expired question refreshes the run header and events; two stories (`WaitingForAnAnswer`, `QuestionAnswered`) and `tests/integration/test_server_api.py` cover the page and the real routes.
- Not done, as the decision says: approval gates, edge approvals from other templates, spinoffs, channels, `GET /v1/gates?answerable_by=me`. Not run here: the visual suite (no route state was added) and the redraw/vectorise tests that need `potrace` and `rsvg-convert`, which this container lacks.

**Review prompt v4: trace a changed contract to its consumers (branch `claude/review-changed-contracts`, PR #67)**
Jonathan: implement the agent-design changes of 2026-12-09 (commit `2a575ac`, "Changed-contract review"). Only the single-stage finder applies here: strata-agent reviews with one prompt, and the design's `bugs` role belongs to the multi-stage pipeline.
- `src/strataagent/review/envelope.py`: `SYSTEM_PROMPT` gains the changed-contract check (use the diff first, then search for uses and batch narrow reads, trace one reachable input, stop when a guard settles the path, anchor on the changed line, an unreadable or ambiguous consumer is no evidence). It rides on the existing token ceiling and the follow-up prompt, which extends this one.
- `docs/review-prompt-changes.md`: row v4 and an open item. **Not measured:** the paired ReviewBench test agent-design asks for (`HYP-REVIEW-CALLERS`, at least four runs per arm on held-out heads) has not been run, so the line is in on the design's decision and is to be kept or reverted on that result.

**PR `@mention` triggers: on-demand review and read-only Q&A (branch `feat/review-mentions`)**
Jonathan: support tagging the bot on a PR either to run a review or to answer a specific question, with prompt-injection defenses.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261209_99010ad493cd_add_pr_review_triggers_table.py` (**new**): `pr_review_triggers` table deduplicating handled `(repo, number, comment_kind, comment_id)` mentions and tracking retry `attempts`.
- `src/strataagent/review/config.py`: `ReviewConfig.tag_allow` allowlist (defaults to repository owner when empty).
- `src/strataagent/review/github.py`: `post_issue_comment` for conversation replies.
- `src/strataagent/review/mentions.py` (**new**): `sanitize_untrusted`, `parse_mention`, `is_authorised_tagger`, read-only Q&A mode (`build_qa_envelope`, `qa_tools` without `RunCheck`/`Bash`, `answer_question`, `rewrite_outbound`), `pr_needs_mention_scan`, and `handle_pr_mentions`.
- `src/strataagent/review/dispatcher.py`, `src/strataagent/cli.py`: `poll(..., check_mentions=...)` and `--no-mentions` flag on `review poll`.
- `tests/unit/test_review_mentions.py` (**new**): unit and end-to-end tests for sanitization, parsing, authorisation, fork/bot rejection, conversation and inline Q&A, outbound rewrite, on-demand review, retry backoff, and deduplication.
- `docs/review.md`: documented `@mention` triggers and prompt-injection guards.

**Follow-up reviews: interdiff scoping, thread reconciliation, and resolution (branch `feat/review-followup`)**
Jonathan: handle follow-up commits to an already-reviewed PR efficiently — check if previous comments were addressed and resolve them or reply, review new work without duplicating existing comments, and avoid resending the whole PR on every push.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261209_48533ed6a46e_add_pr_review_threads_table.py` (**new**): `pr_review_threads` table storing GraphQL thread ids, root comment ids, finding fingerprints, status (`open|resolved|withdrawn`), and `standing_firm_count`.
- `src/strataagent/review/github.py`: `ThreadComment`, `ReviewThread`, `_graphql`, `review_threads`, `reply_to_comment`, and `resolve_thread` (GraphQL `reviewThreads` + `resolveReviewThread`, REST thread replies).
- `src/strataagent/review/diff.py`: `build_diff_between`, `ensure_commit_and_is_ancestor`, and `hunks_overlapping` for interdiffs and force-push/rebase detection.
- `src/strataagent/review/followup.py` (**new**): prior-session lookup, thread classification (`code_changed` / `replied` / `untouched`), zero-token skip (`NothingNew`), compact interdiff-only envelope (`build_followup_envelope`), `FOLLOWUP_SYSTEM_PROMPT`, `gate_followup`, fingerprint hashing, and `execute_thread_updates` (enforcing `MAX_STANDING_FIRM_REPLIES = 1` and outbound text checks).
- `src/strataagent/review/tools.py`, `post.py`, `pipeline.py`, `dispatcher.py`, `status.py`: wired follow-up mode, `thread_updates` on `Complete`, fingerprint deduplication, `NothingNew` skip handling, and thread counts in `ReviewStatus.finish`.
- `tests/unit/test_review_followup.py` (**new**): end-to-end tests for fix resolution + new work review, zero-token skip, one-standing-firm-reply cap, force-push/rebase fallback, fingerprint deduplication, and `gate_followup`.
- `docs/review.md`: documented follow-up reviews and removed interdiff re-review sessions from "Not built".
**A transcript of a run: every turn, request, answer, tokens and cache in one text (branch `claude/run-transcript`)**
Jonathan: add a transcript endpoint that concatenates all turns with the exact request and response, tokens, cache usage and tool calls, to see where an agent spends its context.
- `src/strataagent/engine.py`: `run_transcript(session, run_id, max_result_chars=0)`: the system prompt, the first message, then per turn the request size, the tokens in and out, cache read and write and cost (from the run's `llm_response` events), the answer, the tool calls and their results. The request of a turn is the system prompt plus every message above it (the ledger keeps the conversation once). Not included: the tool definitions the model saw (they are built per run, not recorded).
- `src/strataagent/server/app.py`, `cli.py`: `GET /api/runs/{id}/transcript?max_result_chars=` and `strata-agent transcript RUN_ID [--max-result-chars N]`; `web/openapi.json` and `web/src/api.generated.ts` follow.
- Tests in `tests/unit/test_engine.py`, `test_cli.py` and `test_server.py`. Review round: usage is matched to a turn from the end, so a run that inherited assistant turns shows them as inherited instead of with another turn's numbers; the request size counts tool-call arguments; a negative `max_result_chars` is refused (400 on the CLI, 422 on the route).

**A review lost to a strata-models restart is asked again (branch `claude/run-resume`)**
Jonathan: why did PRs die in a restart; retry, and if it still fails let it resume when the service is back. Found: a long Muse call in flight when strata-models restarted failed with "Remote end closed connection" after more than 30 s, and the client treats a failure that slow as a timeout (asking again could pay twice), so it gave up at once and the benchmark task failed (5 of 25 dev PRs, twice).
- `llm.py`: a closed or reset connection is a restart, not a timeout, so it is retried (the usual waits, about 8 minutes) however long the call had run, while the sequence (this attempt, the waits to come and one more longest call) fits the engine's lease (`LEASE_BUDGET_S`, 3300 s of 3600); a call that timed out after the same time is still not repeated.
- `review/bench.py`: a task whose review ended as `infra_failure` is reviewed again (up to `INFRA_RETRIES`, 60 s apart), the poller's policy; any other failure still fails the task.
- Tests in `tests/unit/test_llm.py` and `test_review_bench.py`.
- Not done: resuming the old run from its ledger instead of reviewing again (the poller also starts a new attempt after 5 minutes, up to three).

**Review prompt v3: wider scope, fewer turns (branch `claude/review-prompt-v2`; the third reviewer prompt, v1 and v2 are in `docs/review-prompt-changes.md`)**
Jonathan: improve the review agent on ReviewBench (score, turns, request size, cache). Measured with the composite score in jburnhams/reviewbench-results `agent-eval/`.
- `src/strataagent/review/envelope.py`: the system prompt asks for missing declarations, reliability gaps, false docs, maintainability and test gaps (`minor` when small), a pass over each changed file, and batched reads aiming for about 12 turns.
- `src/strataagent/review/bench.py`: the exported usage also carries `turns` and `cache_write_tokens`.
- `docs/review.md`: the measured effect. Held-out test set, Ember judge: score 0.332 to 0.403, recall 24.5 % to 30.9 %, turns 18.1 to 11.2, cost per PR $0.026 to $0.018.


**List cost beside the charge, and the benchmark prices at the list price**
Jonathan: strata-models now gives a call's list cost next to what was charged (a model that is free for now charges 0); show both on the review result, and use the list cost for benchmarks. Needs strata-models #301 deployed to carry real list figures; against an older service the list cost equals the charge. Branch `claude/list-cost`.
- `src/strataagent/llm.py`: `LlmUsage.list_cost_usd` (None = the service did not say), `listed_usd`; read from the chat answer's `usage`.
- `src/strataagent/models.py`, migration `7e4b2d9a3c15`, `engine.py`: `runs.list_cost_usd` accumulated per turn (a run begun before the column counts its earlier turns at what they cost).
- `src/strataagent/review/status.py`, `dispatcher.py`: the status comment's line reads `$0.0000 charged, $0.0213 at list price` when they differ, one figure when they do not.
- `src/strataagent/migrations/20261209_7e4b2d9a3c15_run_list_cost.py` (**new**): the nullable `runs.list_cost_usd` column.
- `docs/review.md`: the cost wording and a 'Cost in a benchmark' paragraph.
- `tests/unit/test_llm.py`, `test_engine.py`, `test_review_status.py`, `test_review_pipeline.py`, `test_review_bench.py`: the list cost over real HTTP (sync and batch), the per-turn sums, the comment wording (including costs that round alike), the status sums and the benchmark's usage.
- `src/strataagent/review/bench.py`: the findings file's `usage.cost_usd` is the list cost (so a ReviewBench score and `reviewer_cost_usd` price the reviewer as it will cost); `usage.charged_cost_usd` is what was charged.

**An app installation lists its repositories from the installation**
`review_repos = owner/*` expanded through `GET /user/repos`, which a GitHub App's installation token cannot call, so the first passes as the app failed (403). With `STRATA_AGENT_GITHUB_LOGIN` set to a bot login, `ReviewGitHub.owned_repos` pages `GET /installation/repositories` (the repositories the app is installed on; `expand_repos` still filters by owner). Branch `claude/app-repo-list`.
- `src/strataagent/review/github.py`, `docs/review.md` ('Posting as a GitHub App'), `tests/unit/test_review_status.py`.

**Update README for PR code review and add GitHub Pages documentation site**
Asked by Jonathan: document the new code review agent functionality in the README, and add a static GitHub Pages documentation site built on `strata-react` (similar to `strata-stills/site`) using `strata-voice` to generate neutral, fact-grounded prose explaining the Keel Core design, evals-led workflow, and agentic-coded process. Branch `docs/readme-and-pages`.
- `README.md`: added dedicated GitHub PR code review section (3-stage pipeline, no-shell tool boundaries, `RunCheck` isolation defaults, completion gate, outbound checks, live PR status, CLI commands, ReviewBench/evals), agentic-coding note, GitHub Pages link, and updated docs/tests lists.
- `site/package.json`, `site/package-lock.json`, `site/index.html`, `site/tsconfig.json`, `site/vite.config.ts`, `site/vitest.config.ts`, `site/src/vite-env.d.ts` (**new**): Vite + React + TypeScript + Tailwind + `strata-react` configuration, lockfile, and Vitest setup for the static documentation site.
- `site/src/index.css`, `site/src/theme.css`, `site/src/theme.generated.css` (**new**): Strata stylesheet imports and palette copied from `web/src/styles/`.
- `site/src/main.tsx`, `site/src/App.tsx`, `site/src/content/siteData.ts` (**new**): app entry point, hash router + navigation shell, structured datasets, and page prose generated via `strata-voice writing compose create` from verified fact lists.
- `site/src/pages/OverviewPage.tsx`, `site/src/pages/ArchitecturePage.tsx`, `site/src/pages/ReviewPage.tsx`, `site/src/pages/EvalsPage.tsx`, `site/src/pages/ProcessPage.tsx` (**new**): documentation site pages with interactive `PipelineDiagram` stages, feature status filter, and review/eval tables.
- `site/tests/setup.ts`, `site/tests/site.test.tsx` (**new**): jsdom test setup and route smoke tests for all five pages.
- `.github/workflows/pages.yml` (**new**): GitHub Pages build, test, and deploy workflow (`VITE_BASE=/strata-agent/`), with separate concurrency groups for PR validation vs deployment.
- `.gitignore`: ignore `site/node_modules/`.

**The review status comment ends with what the review took**
Jonathan: include total tokens (by type) with the total cost and duration. When a review reached the model, the final status comment adds a line: input tokens (with the cache read and cache write inside it), output tokens, cost (or "cost not reported" for a free model), turns, wall time and the model that answered. Branch `claude/status-usage`.
- `src/strataagent/review/status.py`: `Usage`, `ReviewStatus.finish(usage=)`; no duration when `start()` never ran. `dispatcher._usage` sums the pipeline run's agent runs (all of it best effort).
- `tests/unit/test_review_status.py`, `test_review_pipeline.py`: the format, the sums, the duration and the omission cases.

**Review poll reviews several heads at once**
Jonathan: Muse Ember is free, use it to the maximum, run PRs in parallel across the platform. A pass reviewed its heads one after another although a review is mostly waiting for the model. Branch `claude/review-parallel`.
- `src/strataagent/review/dispatcher.py`: `poll(workers=, session_factory=)` picks the heads first (one at a time, so none is taken twice) and reviews them on a thread pool, each on its own session; one worker is the old behaviour.
- `src/strataagent/settings.py`, `cli.py`: setting `review_workers` (default 12, 1 to 32) and `review poll --workers`; `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts` follow.
- `tests/unit/test_review_dispatcher.py`: two heads, two workers; a missing factory is refused.
- Needs strata-models #296 (a hosted model's calls overlap) to gain anything.

## 2026-12-08

**Keep ReviewBench scores in the database, with a Benchmark page**
Asked by Jonathan, after the first ReviewBench run: store the results in our database and have a page to see them. Branch `claude/reviewbench-results-page`, on top of `review bench`.
- `src/strataagent/models.py`, `src/strataagent/migrations/20261208_dbd241a4bf34_benchmark_result_tables.py` (**new**): `bench_runs` and `bench_prs`.
- `src/strataagent/review/bench_results.py`: **new**. Imports a judged run folder, copying upstream's scores; marks known true findings found or missed from upstream's `covered_golden_indices`.
- `src/strataagent/cli.py`: **new** `review bench-import`.
- Review fixes: `bench_results.py` refuses a `--golden` folder whose hash differs from the run's `golden_hash` (upstream's definition, pinned 83b03d3), a scored PR with no details entry, and counts a PR with no findings file as unknown cost and time; `BenchDetailScreen.tsx` keeps other URL state when a PR is picked, gives each detail table its own `sortParam`, and words the empty known-issues note neutrally; `BenchScreen.test.tsx` covers loading, a 503 and the kept sort.
- `src/strataagent/review/bench.py`: the findings file carries the model and, in `usage`, tokens and cost.
- `src/strataagent/server/app.py`: **new** `GET /api/bench/runs` and `/api/bench/runs/{id}`; `web/openapi.json`, `web/src/api.generated.ts` regenerated.
- `web/src/screens/BenchScreen.tsx`, `BenchDetailScreen.tsx` (**new**), with `routes.tsx`, `Layout.tsx` (nav), `api.ts`, `mocks/`, `web/strata-visual.config.ts`, `web/stories/bench.stories.tsx` and `web/tests/integration/BenchScreen.test.tsx`.
- `tests/unit/test_bench_results.py`, `tests/utils/bench_run.py` (**new**), `tests/unit/test_review_bench.py`. `docs/review.md`: keeping scores.

**Review a ReviewBench task with the production pipeline**
Asked by Jonathan, who wants to score the reviewer on ReviewBench following its method exactly, with every model call through strata-models and no Docker. Branch `claude/project-thread-6yz62i`.
- `src/strataagent/review/bench.py`: **new**. `BenchGitHub` serves the PR, clone URL and (empty) comments from the contract's files; `run_bench_task` runs the pinned dry-run review and returns the contract's findings file (what the post stage would post, `usage.held` for the rest, `usage.skipped` for a too-large task).
- `src/strataagent/review/pipeline.py`: `ReviewRuntime.enforce_size` (default `True`, so no change for a live review); the context stage skips the size limit only when it is `False`.
- `src/strataagent/cli.py`: **new** `review bench` (`--model`, `--no-size-limit`).
- `src/strataagent/review/pipeline.py`: the post result's `held` entries now carry the finding's `title`, so two findings on one line are told apart (CodeRabbit).
- `tests/unit/test_review_bench.py`: **new** (the export, no findings, two findings on one line with one held, the command writing its file, missing variables). `docs/review.md`: the Benchmark section.
- Not run here: a real review through `review bench` needs strata-models (omarchy). `scripts/check` fails only on 7 potrace/rsvg tests (`test_redraw`, `test_vectorise`, `test_arm_b`) that also fail on `main` in this environment, which has no potrace.


**Vectorise: a propose_baseline tool and its tests**
Asked for (Jonathan, 2026-12-08): the uncommitted vectorise work in the live strata-agent checkout, fixed and opened as a PR.

- `src/strataagent/vectorise/agent_harness.py` (**changed**): `propose_baseline` reads the source image from the session it was built from (checked against its sha), not from the artifact store, so a session without a stored source is not an error. The MCP temp file and the client's list call use `contextlib.suppress` and a closed temp file.
- `tests/unit/test_propose_baseline.py` (**new**): three tests. Their context now has a real database session and a run row (a real run always has both); the tuple unpacking of the tool group matches its (spec, override) entries.

**Run page: a Pictures section**
Asked by Jonathan, who could not find the images: they were small thumbnails among the event log, the finished drawing was not shown, and a judge run showed none.
- `src/strataagent/store.py`: **new** `run_pictures` and `accepted_drawings`, read from the run's own record.
- `src/strataagent/server/app.py`: **new** `GET /api/runs/{id}/pictures`.
- `src/strataagent/redraw/harness.py`: a judge result records the drawing it accepted. Corrects the run's result too: it was chosen by artifact date, so a drawing accepted again, or already stored by another run, was missed.
- `web/src/screens/RunDetailScreen.tsx`: the Pictures section (the original with the final and accepted drawings, or a judge's three), with loading and error states.
- `web/src/api.ts`: its query key. `web/src/mocks/handlers.ts`: its mock.
- `web/openapi.json`, `web/src/api.generated.ts`: regenerated for the route.
- `tests/unit/test_redraw.py`: labels, order, and a drawing accepted again or by a second run.
- `web/tests/integration/RunsScreen.test.tsx`: the section, and a failed request.

**Redraw: smarter tools, a plain judge call, retries, and an after-run analysis**
Asked for by Jonathan after the first real runs ("the more intelligent tools the better, reduce agent calls"; the agent filed no feedback).
- `src/strataagent/redraw/harness.py`: **new** tools `trace_pattern` and `set_white_point`; `sample_colour` and `compare` take lists; `add_shape`, `edit_shape` and `trace_pattern` show the result; a 16000-token answer limit (the default was used up by a thinking model) and a larger input budget; the prompt asks for batched calls and `ReportProblem`.
- `src/strataagent/redraw/motifs.py` (**new**): finds every copy of a small repeated thing and groups them by hue against the ground (the first run with it took 27 calls fighting grey groups); `trace_pattern` takes `fills`.
- `src/strataagent/redraw/parts.py` (**new**), `drawing.py`: `trace_parts` traces the whole picture in one call (plain, flat, ink and pattern parts, potrace curves, close-ups kept in view); a pattern can be recoloured without tracing again. A `Complete` criteria entry with no `status` is now told so (it read `not met (None)`, and a run sent the same thing four times). Once the judge says good enough, its answer tells the author to finish and lists the criteria (a run polished for 27 turns past it). The first runs spent most turns zooming and tuning.
- `src/strataagent/redraw/overlay.py` (**new**), `harness.py`: position scores from outlines, `check_positions` with suggested and applied moves.
- `src/strataagent/redraw/drawing.py`: `scatter` shape. `colour.py`: white point. `compare.py`: small crops are enlarged, several crops stack.
- `src/strataagent/redraw/judge.py`: one call per order with a JSON answer (asked once more if it is not) instead of a `report_verdict` tool; a failure is an error and reverts nothing (before, it read as `unverified` and reverted the step).
- `src/strataagent/llm.py`: waits out an unreachable `strata-models` and an overloaded provider (HTTP 503); each had failed a run. A call that outlasts the service's own wait (504) is followed by its job id.
- `src/strataagent/retrospective.py` (**new**), `cli.py`, `settings.py`: the after-run analysis, `strata-agent retrospective RUN_ID`, `--no-retrospective`, `retrospective_model`.
- Review (CodeRabbit): a failed preview no longer reports a made change as failed (a restart would drop it); a failed trace leaves the white point as it was; tracing a part again replaces only its own shapes; scatter copies share one motif and are bounded; component labelling is one pass; the service's own 503 is retried and a followed job has a real deadline; a parked redraw is analysed by the worker; unfinished runs are not analysed; a verdict without a reason is refused; smaller fixes to scores, moves, outlines and colours.
- `web/openapi.json`, `web/src/api.generated.ts`: the new setting. `docs/still-redraw.md`, tests.

## 2026-12-07

**Review a PR as it stood at a named commit, and skip PRs that are too large (`claude/review-at-hash`)**
Jonathan: reviews should run from the specific hash being reviewed, not the head, with the merge-base diff; and for now reject large PRs. The pipeline already pinned one head and diffed from the merge-base (agent-design `spec/review.md` §2), but a merged PR could only be reviewed at its current head, which holds the fixes the reviewers asked for, so the back-test read fixed code (the three Gemini Flash runs on #266, #260 and #33 did).
- `src/strataagent/review/dispatcher.py` (`review_pr(at_sha=)`, `_claim(head_sha=)`), `src/strataagent/review/pipeline.py` (context and post stages): the review keys on, checks out and diffs the named commit; the PR's later comments are not shown to it; it is never posted; `src/strataagent/cli.py`: **new** `review run owner/name#N --at SHA` (needs `--dry-run`); test in `tests/unit/test_review_dispatcher.py`.
- `src/strataagent/review/dispatcher.py` (`skip_reason`): a PR over 1,500 changed lines or 40 files is skipped with the reason, because a large diff ran the reviewer out of its input-token budget (the omarchy session's change, taken from `claude/review-size-limit`; the limits are a first guess).
- CodeRabbit's three Majors: any `--at` is history, even one equal to the current head (it used to bypass the `--dry-run` refusal and show later comments); a back-test row no longer supersedes the current head's unfinished review (`poll` would never retry it); the size limits are applied to the diff of the chosen head in `pipeline.context_stage` (`size_reason`, `TooLarge`, recorded as `skipped`), the listed totals being the current head's and used only as an early skip for a live review. `tests/unit/test_review_dispatcher.py`.

**Poll every minute, and let a run of pushes settle (`claude/poll-every-minute`)**
Jonathan: why a 30-minute timer, can it not poll GitHub every minute for a new or updated PR? The interval was a guess, not a limit: a pass that finds nothing new is one list call per repository. What costs money is a review, so that stays capped (`--max 5`) and a head now waits until its PR has been quiet for `review_settle` seconds.
- `src/strataagent/review/dispatcher.py` (`poll`): reads only the newest-updated page of each repository (a push bumps `updated_at`, so a new head is on it unless the repository has more than 100 open PRs, in which case the stalest wait until updated again; CodeRabbit) instead of up to 1,000 pulls, and skips a PR changed within `settle` seconds; `tests/unit/test_review_dispatcher.py`.
- `src/strataagent/settings.py`, `cli.py`: **new** setting `review_settle` (default 120 s), passed to `poll`; `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`, `tests/unit/test_server.py` follow the settings schema.
- `src/strataagent/settings.py`: `review_settle` and `review_llm_timeout` refuse text that is not a finite number of seconds (`strata-agent set review_settle abc` used to save and break every later poll; CodeRabbit); `review_pr` checks the settle time on the pull it fetches, not only the listed one (CodeRabbit).
- `deploy/strata-agent-review.timer`: a minute after each pass ends (was five); `docs/deploying.md` says the live timer in the dotfiles is separate and that the Claude budget guard applies only when `review_model` is a Claude model.

**Redraw task: build a clean SVG step by step, with a second model judging each step**
Asked for: start the implementation of the still-redraw proposal below, as a new kind of task on the Keel harness. The agent builds named shapes with vision tools; a second model (agent-design §4h) decides, pairwise and in both orders, whether each step is closer to the reference. Numbers are hints only.

- `src/strataagent/redraw/`: **new** package: `drawing.py` (shapes, validation, SVG, tile lattice), `colour.py` (colour blobs and samples), `lattice.py` (pattern repeat by autocorrelation), `compare.py` (side-by-side and difference hints), `judge.py` (the pairwise judge as child runs, `report_verdict`), `harness.py` (tools, `Complete` with the judge's word, ledger replay, `run_redraw`, `finalize`).
- `src/strataagent/settings.py`: **new** settings `redraw_model` and `redraw_judge_model`.
- `src/strataagent/worker.py`: `default_tools_for_run` rebuilds a `redraw` run's tools from the ledger.
- `src/strataagent/cli.py`: **new** `strata-agent redraw <image>`.
- `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`: the two settings appear in the settings contract. Not regenerated or run here (the machine had Node 22, the web needs 26): the generated file was edited by hand to match `openapi.json`, so CI's `api-types:check` is the check.
- `tests/unit/test_redraw.py`: **new**. Drawing validation and rendering, colour blobs, lattice fit, compare, the judge in both orders (agree, disagree, same, worse, unfinished), the tools' error messages, ledger replay, the CLI. `tests/unit/test_server.py`: settings expectations.
- `docs/still-redraw.md`: status and a "What is built" section; the gaps listed there (independence check, calibration, real run) are not built.

**Proposal: redraw a colour still as a clean SVG, and the harness support it needs**
Asked for: a way to use the vectorisation agent for a colour video still (patterned ground, blank sheet, lettering, four small pictures), with strata-agent as a full harness built from agent-design that supports many tools and judges. A design note only; no code changed. The design half is agent-design #26.

- `docs/still-redraw.md`: **new**. The task as a second kind of task (build up a result, a second model judges each step), what Keel already provides and what is built here, the loop, the image and vector tools as one tool source, the platform work (judge template and report, calibration, ledger limits, acceptance criteria), and the open decisions. The still itself is private and stays out of the repo. After review: the note says the renderer fills only `rect`, `circle` and `ellipse` (not `polyline` or `bezier`) and that a budget stop must record the last judge-approved scene, not the ink-IoU `best_svg`.

**Carry Gemini's thought signature through the review loop (`claude/carry-thought-signature`)**
The first Gemini review dry run failed on its second turn with a 400 ("function call is missing a thought_signature"): the service returned the signature but the typed answer, `LlmToolCall` and the replayed history dropped it. Needs strata-python with `ChatToolCall.thought_signature`.
- `src/strataagent/llm.py` (`LlmToolCall.thought_signature`, read from the chat answer), `src/strataagent/engine.py` (`_replayed_call` puts it back on the history's call); `tests/unit/test_llm.py`; `uv.lock` (strata-python).

**Address the PR #33 review: one driver per run step, retry paths agree, and the Windows coverage gate**
Asked for: trigger CodeRabbit on PR #33, address its comments, and merge when CI is green. The Windows leg failed the 95% coverage gate (94.40%) because the POSIX-only tracer adapters cannot run there.

- `src/strataagent/engine.py`: **new** `RunClaimLost`, raised when another driver already holds a run's step. A `queued` step now claims its row before any model call, as a `waiting_tool` step already did, so only one driver submits. A losing driver stops instead of reloading the run as `running` and driving it. `drive_or_yield` returns `None` for that case. Batch and high-priority LLM failures are classified the same way (`_llm_failure_outcome`).
- `src/strataagent/llm.py`: `submit_async` and `poll_async` raise `LlmInfrastructureError` on `strata-models` outages, so batch-priority stages get the default infrastructure retry.
- `src/strataagent/pipelines.py`: both retry paths (policy and explicit `retry_interrupted_stage`) go through `_retry_task`, which blocks a second interruption of the same call with `repeated_infra_failure`. The expiry guard no longer needs `inherited`, so an expired handle does not need tool discovery to block. Advance stops when another driver holds the new attempt.
- `src/strataagent/tools.py`: a local `OSError` while processing a finished MCP task keeps the handle parked (`RESULT_RETRY_DELAY_S`) instead of returning `unknown`.
- `src/strataagent/worker.py`: `tick` and `_drive_one` use `drive_or_yield`. A superseded attempt of a `vectorise.review` pipeline is neither finalised nor recorded (`_superseded`).
- `src/strataagent/builtins.py`: a sub-agent drive uses `drive_or_yield`.
- `src/strataagent/vectorise/sweep.py`: the stored source is adopted before the new one is assigned, so an older overlapping import writes its own source.
- `src/strataagent/vectorise/backends.py`, `render.py`: the POSIX tracer adapters and `render_svg_with_rsvg` are `pragma: no cover`, because no Windows runner has those binaries. The Linux leg runs them (`tests/unit/test_vectorise.py`, `test_arm_b.py`).
- `tests/unit/test_run_claims.py`: **new**. A run another session has taken is not submitted; the winner submits once; a finished task keeps its handle after a storage error.
- `tests/unit/test_pipelines.py`: the retry status is saved before the second call.
- `docs/implementation-plan.md`: the retry recovery entry says what each outcome does.
- `web/stories/vectorise.stories.tsx`: the approval story seeds `mock.vectorGates`, so approve and reject change the shown gate.

Decided with Jonathan on the PR: a run refused for a changed tool list while parked on an acknowledged task resumes that task on repin, a worker rebuilds the stage's eager MCP binding, and a setup failure on a live handle is a `lease_lost` interruption that a stage may retry. Also:

- `src/strataagent/engine.py`: `RunSpec.mcp_tools` (`auto` or `eager`, default `auto`, so existing specs are unchanged). `hold_refused_run` keeps a run parked on an acknowledged task `blocked` with its continuation, and fails other runs as before. `repin_run` accepts such a blocked run and sets it back to `waiting_tool` without reissuing the call. `resume_waiting_runs` uses `hold_refused_run` for refusals and passes `lease_lost` for a setup failure while a handle is live.
- `src/strataagent/mcp_client.py`: `discover_mcp_tools`, the eager discovery with the same catalog digest as the auto path.
- `src/strataagent/worker.py`: `_attach_mcp_tools` uses eager discovery when the spec asks for it. The drive path holds a snapshot refusal the same way.
- `tests/unit/test_mcp_client.py`: an eager binding at threshold 0 keeps every tool as a schema.
- `tests/unit/test_tool_snapshots.py`: a parked task refused for a changed list is held, then resumed by repin with its continuation intact.

- `src/strataagent/engine.py`, `src/strataagent/worker.py`: `classify_setup_failure` is the one rule for a failed tool setup, used by the explicit step and by the sweep over parked runs, so both hold, wait, or fail the same way.

- `src/strataagent/tools.py`, `src/strataagent/mcp_client.py`, `src/strataagent/worker.py`: `ToolGroup.task_pollers` polls an acknowledged task by its saved identity (server, tool, arguments digest, task id). A repin whose new catalog no longer lists the task's tool still reaches the live handle. The identity and argument checks are unchanged. Tests in `tests/unit/test_run_claims.py`.

Note: a pipeline stage that is held this way is `blocked` until someone repins its run and advances the pipeline. The pipeline does not resume on its own.

Checks run: `scripts/check` (ruff, pyright, ty, 213 unit tests, coverage 95.30% on Linux); `uv run pytest tests/integration` (12 passed). Web: `npm install` fails with `ERESOLVE` on the existing dependency tree, so `lint`, `typecheck` and the story were not run locally; CI runs them.
**Let a slow model finish a review: a longer call timeout, and `.` lists the root**
The first review on a hosted NIM model made 38 good tool calls, then one model call passed the 300 s client timeout (strata-models answered 504) and the whole review failed. The same run lost a call listing `.`.
- `src/strataagent/settings.py`: `review_llm_timeout` (seconds, default 1800; `STRATA_AGENT_REVIEW_LLM_TIMEOUT`).
- `src/strataagent/cli.py`: the review client uses it.
- `src/strataagent/review/tools.py`: `list_files` takes `.` as the root.
- `tests/unit/test_review_tools.py`: `.` equals the empty path.

**Retake a head whose review pass was killed (review-service branch)**

CodeRabbit on #37 found that a pass killed after claiming a head (the unit's `TimeoutStartSec`, a reboot) left its row `running`, and `poll` skips any head with a row, so that head was never reviewed.

- `src/strataagent/review/dispatcher.py`: `poll` retakes a `running` row not updated for `INTERRUPTED_AFTER` (2 hours, longer than the unit allows), keeping the old row as `replaced`.
- `tests/unit/test_review_dispatcher.py`: a young `running` row is left alone; an old one is reviewed again.

**Example systemd units for the GitHub reviewer, and deploy notes**
Asked: get the current best version deployed and running against GitHub. `review poll` is one pass, so a timer repeats it.
- `deploy/strata-agent-review.service`, `deploy/strata-agent-review.timer` **new**: a one-shot unit and a five-minute timer, with the token and settings in an environment file outside the repo.
- `docs/review.md`: a "Deploying" section (token, settings, dry run first, what the first pass does, how the owner's own timer differs).

**Reviewer prompt v2: flag call-signature and value-flow defects, drop nothing else**
Asked for: adopt the best prompt from the blind back-test (`docs/review-eval.md`), so the review finds more of the defects reviewers raise without more noise.

- `docs/review-prompt-changes.md` **new**: the prompt log (versions, the five scored runs, decision and status, open items). v2 is adopted as the best measured; it was written on the same 20 PRs it is scored on, so a held-out confirmation is still owed.
- `src/strataagent/review/envelope.py` (**changed**): `SYSTEM_PROMPT` is the v2 text. It adds the checks the back-test found missing (a call against its callee's signature, values flowing through the change, the state an error path leaves, tests that cannot fail) and asks for every substantiated defect, not only the first. The style and naming exclusions stay.
- Back-test on 20 merged PRs, blind (the model never sees existing comments): precision on the consensus wanted set went from 73% (previous prompt) to 88% (v2) with recall unchanged at 4%. Repeat numbers are in `docs/review-eval.md` once recorded.

## 2026-12-06

**Merge main into the gate branch (#33): two Alembic heads become one**
Asked for: resolve the conflicts on PR #33 with main, which moved with the PR review pipeline (#34), and merge once green.

- `src/strataagent/migrations/20261206_a7b2c9d1e0f3_merge_pr_reviews_and_gates.py`: **new**. An empty merge revision joining `f13ce541d5c5` (PR reviews) and `4d3d73c7e77a` (pipeline approval gates). Both branches had added a table from the same parent, so Alembic saw two heads and the unit suite failed at setup. The merge changes no schema.
- `src/strataagent/models.py`: both models kept (`Gate` and `PrReview`).
- `pyproject.toml`, `AGENTS.md`: strata-python pin taken from main (`>=0.5.5`), which the review pipeline needs.
- `uv.lock`: regenerated with `uv lock`, not merged by hand.
- `docs/progress.md`: both dated sections kept, the newer review section first. `docs/agent-design-gaps.md`: main's audit kept.

**Review GitHub pull requests with the agent-design review pipeline**
Asked for: use strata-agent to review every GitHub PR automatically, as agent-design specifies but for GitHub; check out the exact hash so the reviewer can read other files and run a build; post from the first version; decide formats and tools by back-testing on merged PRs that already have reviews (the back-test is not done: see `docs/review.md`).

- CodeRabbit review of this PR, fixed: `diff.py` (git-quoted paths are unquoted; `++x` and `--x` source lines are counted), `envelope.py` (the closing tag carries the nonce, so text from the PR cannot close the block), `tools.py` (a symlink into `.git` is refused; a check whose program has a directory part is looked up in the copied tree; a timed-out check is stopped with its children), `findings.py` (a range must end on a diff line), `post.py` (a range posts with `line` as its last line and `start_line` as its first; the fallback body's file names pass the outbound check), `outbound.py` (CI directives are removed before the mention and closing-keyword passes), `dispatcher.py` (each attempt has its own checkout directory; `--force` keeps the original head in `detail`; a head that moved before context is `stale`, not `failed`; discovery looks at 1000 open PRs, `max_reviews` still bounds spend), `cli.py` (`--post` with `--dry-run` is an error), `pyproject.toml` (the review settings join `strata_tuning_vars`), `tests/utils/gitfixtures.py` (inherited `GIT_*` variables are dropped), docs (placeholders, `rewrites` field name).
- **Correction to an earlier claim**: `docs/review.md` said `review run <merged PR> --dry-run --force` reviews a closed PR, but the dispatcher skipped every non-open PR, so the back-test could not run. `--dry-run` now permits a closed PR (`allow_closed`); posting is never combined with it.
- CodeRabbit's second pass, fixed: `tools.py` (an interrupted `RunCheck`, such as Ctrl+C, kills its process group before re-raising), `pipeline.py` and `dispatcher.py` (a dry run of a closed PR is recorded as `done`/`dry_run`, and a PR that closed while a posting review ran is `skipped`, not `stale`, since the head did not move), tests (the timeout test polls the grandchild's pid instead of sleeping; the token-limit test builds the real spec).
- **new** `docs/review-eval.md`: the protocol for the second eval (label which existing reviewer comments are worth finding, with Claude and Gemini; score reviewers against that set; refine the prompt on a dev split and confirm on a held-out split).
- Back-test findings: `review/pipeline.py` sets the review run's output limit to 16,384 tokens and input budget to 3,000,000 (the defaults ended a turn with no tool call and cut a large PR off at 20 calls); `docs/review.md` has the first back-test table; test in `test_review_pipeline.py`.
- `pyproject.toml`, `uv.lock`, `AGENTS.md`: strata-python is `>=0.5.5,<0.6` (0.5.5 carries `github` and `gitrepo`); the temporary git pin is gone.
- `src/strataagent/review/pipeline.py` (`remove_tree`), `dispatcher.py`: checkouts are removed after making git's read-only pack files writable, because on Windows `rmtree(ignore_errors=True)` left them and the next run refused the directory; tests and fixtures no longer contain email-shaped strings (the public check rejects them).
- `src/strataagent/review/`: **new** package, described in `docs/review.md`. `diff.py` (the diff built by the harness from the merge-base, two renderings, visible elisions, anchors), `envelope.py` (the opening message, strangers' text in nonce-wrapped blocks, the reviewer's instructions), `tools.py` (`ReadFile`, `Grep`, `ListFiles`, `FileDiff` over the checkout; `RunCheck` for checks named in `review.json`; `Complete` with findings), `findings.py` (the finding model and the completion gate), `outbound.py` (the outbound text check, agent-design 2026-11-23), `post.py` (repeats, confidence, rendering, the 422 fallback), `pipeline.py` (`github.pr-review`: context, review, post), `dispatcher.py` (which heads, keyed by SHA; skips; supersede; poll), `config.py`, `runtime.py`.
- `src/strataagent/models.py`, `migrations/20261206_f13ce541d5c5_*.py`: **new** table `pr_reviews`, unique on `(repo, number, head_sha)`. The GitHub review id is a `BigInteger`: ids already exceed 2^31.
- `src/strataagent/settings.py`: `review_repos`, `review_model`, `review_post`, `review_diff_format`. `src/strataagent/cli.py`: `review run|poll|list`. `web/openapi.json`, `web/src/api.generated.ts` (edited by hand to match the generator, which needs Node 26: run `npm run api-types` to confirm), `web/src/mocks/fixtures.ts` and `web/tests/integration/SettingsScreen.test.tsx` for the four new settings.
- `pyproject.toml`, `uv.lock`: **temporary** `[tool.uv.sources]` pin of strata-python to its PR 144 branch, which adds `strata_python.github` and `strata_python.gitrepo`. Remove the block and raise the range once that is released.
- `tests/`: `tests/utils/gitfixtures.py`, `tests/utils/review_fixtures.py` **new**; eight `test_review_*.py` files. The pipeline tests use a real git remote fetched over `file://`, the real GitHub client against the loopback server and a scripted model. `tests/unit/test_server.py` expects the new settings.
- `docs/review.md` **new**; `docs/agent-design-gaps.md`, `AGENTS.md`, `README.md` updated.
- Checked by hand against github.com: the client read PRs 32 and 33 of this repository and the checkout fetched their head SHAs; CodeRabbit's review comments parse (a merged PR gives `line` null, so `original_line` is used for repeat detection).
- Not run: `npm run api-types`, `lint`, `typecheck` and the web tests (this machine has Node 22, the repository needs 26). Two tests, `test_potrace_fallback_on_posix` and `test_posix_external_tools_potrace_and_rsvg`, fail here with and without this change because potrace is not installed.

## 2026-12-05

**Bound automatic pipeline retries**
Asked to continue from explicit pipeline task recovery.

- `pipelines.py` adds an opt-in retry policy, persists each stage's attempt IDs and policy, and blocks a third attempt after a repeated interruption at the same tool and arguments.
- `engine.py` and `llm.py` record synchronous model-service unavailability and accept an explicit infrastructure or lease-loss classification for interrupted attempts.
- `test_pipelines.py` covers attempt limits, genuine failure opt-in, automatic MCP handle recovery, repeated interruption, and service unavailability. The implementation plan and gap audit record the remaining API work.

**Follow an inherited MCP task before retrying a pipeline stage**
Asked to carry unresolved task handles into an interrupted stage retry.

- `engine.py` records the interrupted checkpoint and carries the acknowledged handle into the new attempt. The model sees the original result before continuing.
- `pipelines.py` adds explicit stage retry. Expired or missing handles block with `expired_task_handle`. The retry and pipeline checkpoint commit together.
- `test_pipelines.py` exercises live, expired, missing, and unreachable handles against a loopback MCP endpoint. The implementation plan and gap audit describe the remaining retry policy.

**Resume acknowledged MCP tasks across worker restarts**
Asked to retain remote task handles and report lost outcomes.

- `mcp_client.py`, `tools.py`, `engine.py`, and `worker.py` park tool turns on a saved task handle and advance the same turn after polling it. The trace and run report record unknown outcomes independently of tool errors.
- `artifacts.py` keeps resumed tool artifacts in the transaction that records their result. `pipelines.py` and `cli.py` recognise a run parked on a tool.
- `RunDetailScreen.tsx` displays the unknown outcome. Python and web tests exercise resumption, expiry, a missing handle, and a confirmed failure. The implementation plan and gap audit record the remaining pipeline retry work.

**Durable vectorisation candidate approval**
Asked for a first human gate in the vectorisation gallery using the latest strata-python release.

- `gates.py` (**new**), `models.py`, and the approval migration (**new**) persist owner replies, a seven-day expiry, and the exact SVG digest. Approval and pipeline advance commit together.
- `vectorise/agent_harness.py`, `vectorise/sweep.py`, and `worker.py` open, supersede, expire, and recover reviews across regular and parked runs.
- `server/app.py`, `web/openapi.json`, and `web/src/api.generated.ts` expose the gate list and reply path. `VectoriseDetailScreen.tsx` adds review controls beside the comparison.
- `test_gates.py` (**new**), `test_agent_harness.py`, `test_server_api.py`, web handlers, the approval story and its two visual baselines, and `VectoriseScreen.test.tsx` cover persistence, expiry and old digests, concurrent replies, recovery, and the gallery.
- `pyproject.toml`, `uv.lock`, and `AGENTS.md` update strata-python to 0.5.3. The README, implementation plan, progress log and gap audit describe the shipped slice.

**Audit of the "not checked" rows in the gap list**
Asked for: check the rows the gap list marked as not checked, against code at `main` (c439c54).

- `docs/agent-design-gaps.md`: each of the six rows now says what was checked and what was found. Responder elicitation, sub-agent reports, outbound text and egress grants are not built. MCP task handles are not met: a lost task reads as a failure, not `outcome: unknown`. Unread sources: implemented. The engine records errored read-only calls in `Run.outcome.unread` (`engine.py`); a first pass wrongly said nothing wrote it, and CodeRabbit caught that.
- No code changed.

## 2026-12-04

**Gap list refreshed after the tool snapshots (#29) and the shared budget ledger (#30) merged**
Asked for: look at the gap list again and say what is left. The list still showed FEAT-TOOL-SNAPSHOTS as not started and FEAT-BUDGET-LEDGER as a prototype, and the budget-admission decision as missing.

- `docs/agent-design-gaps.md`: FEAT-TOOL-SNAPSHOTS and FEAT-BUDGET-LEDGER now read implemented, with what is not built. The count is 15 implemented, 2 prototypes, 6 not started. FEAT-SUBAGENTS corrected: sub-agents are general (`SpawnSubagent`, isolated or fork), not used only by the vectorisation harness. The decision rows for tool snapshots and budget admission points name what is built. "What to do next" now puts gates first, since they are the largest remaining item and need a design decision.
- Corrections: the earlier entry's statement that FEAT-TOOL-SNAPSHOTS had no digests holds only for `fb41124`; it is now built.
- Correction to #30's changelog: the ledger has three named admission points, not four. MCP handoffs are tools and go through tool start. The gap list now says three.

**Shared budget ledger: one budget for a run and its children, checked at four admission points**
Asked for: the next gap from `docs/agent-design-gaps.md` (agent-design FEAT-BUDGET-LEDGER and the 2026-11-16 decision on budget admission points, adopted 2026-12-03). Child runs had their own copies of the budget, so a sub-agent's spend did not count against the run that started it, and a call scheduled after the budget ran out could still run.

- `src/strataagent/engine.py`: `_usage_reason()` holds the threshold checks `_budget_reason()` used. **New** `_run_root()`, `_tree_usage()` (turns, input tokens and USD over the root and every run below it), `ledger_reason()` (a run's own totals against its own budgets, and the whole tree's totals against the root's budgets) and `_admit()`, which records a refusal as a `budget_stop` event naming the budget and the admission point. `drive_run` now checks the ledger before each model request (point `model_request`, the only point that checks turns) and before each tool starts (point `tool_start`, tokens and spend only). A refused tool gets `aborted: budget_exhausted` and does not run. Ending tools are admitted regardless, so a budget-stopped run can still finish. In the final steer turn the existing "only ending tools" message is kept.
- `src/strataagent/builtins.py`: `SpawnSubagent` checks the ledger before it starts a child (point `sub_agent_spawn`, tokens and spend only), and returns `aborted: budget_exhausted` without creating a run. **New** `ToolSpec.admission` (`src/strataagent/tools.py`, with `ToolGroup.admission_point()`) names that point, so the engine records the refusal as `sub_agent_spawn` rather than `tool_start`.
- `tests/unit/test_budget_ledger.py`: **new**. Tree totals; a child refused on the shared budget while its own budget is fine; a second tool call in the same turn refused after a sibling spends past the budget, with the ending call still admitted; a spawn refused with no child run created; a tool in an admitted turn still runs when that turn reaches `max_turns`; a refused spawn is recorded as `sub_agent_spawn`.

Review fixes (CodeRabbit on this PR, 0159a2c): (1) a turn cap no longer cancels tools or spawns of a turn the model case already admitted, since turns are checked only at `model_request` (Major); (2) a refused spawn now records its `budget_stop` event with point `sub_agent_spawn` (Minor), including a direct `SpawnSubagent` call outside the engine loop, which the engine's own check never reaches: **new** `engine.record_budget_stop()` writes the event sequenced after the run's last event; (3) `_tree_usage` sums column values, not loaded entities, so a stale identity-map row cannot be read, and the running cost is rounded to 6 decimals (Minor, both).

Behaviour change: a parent's budget now counts its children's turns, tokens and spend. Before, a run that spawned sub-agents could spend past its own budget through them. Existing runs without children are unchanged.

Not done, from `run-spec.md` §3, and left for their own change: (1) `_meta` `keel/charge` from MCP servers that set `reports_charges: true`, since no tool registry flag exists yet; (2) the transcript's neutral "budget was reached" harness note. The `budget_stop` event is recorded; the transcript note is not.

**Tool snapshots: pin each MCP server's tool list per run, refuse a run whose list changes**
Asked for: the first gap from `docs/agent-design-gaps.md` (agent-design FEAT-TOOL-SNAPSHOTS, decision 2026-10-23): a changed tool schema must not silently change what a run's model can do.

- `src/strataagent/mcp_client.py`: **new** `catalog_digest()` (sha256 over name, full description, input schema, task support and annotations, sorted by name, so reordering is not a change and a change past the 4,096-char wire cap is caught), `server_key()` (hash of the URL, so a token in a query string is not stored), `McpToolSnapshotChanged` (an `McpError`) and `SNAPSHOT_REFUSAL_PREFIX`; `discover_mcp_tools_auto()` returns the tools and the digest of the same `tools/list` result; `load_mcp_tools_auto()` is unchanged for callers.
- `src/strataagent/worker.py`: `_attach_mcp_tools()` pins each server's digest in the run's state on first attach and raises `McpToolSnapshotChanged` on any later attach that sees a different digest (a restart, a resumed batch). Pins are written only after every server attached, so a refusal leaves no pin behind. A refusal fails the run with its own message, not as a discovery failure.
- `src/strataagent/engine.py`: `MCP_SNAPSHOTS_KEY` (the state key); **new** `repin_run()` drops a refused run's pins, requeues it with its messages kept, and records a `tool_snapshot_repinned` event. It refuses any run not failed for a snapshot change.
- `src/strataagent/cli.py`: **new** `strata-agent repin <run_id>`.
- `tests/unit/test_tool_snapshots.py`: **new**, against a real loopback MCP server whose list the test edits: digest stability, pin on first attach, refusal with the pin kept, the model never called for a refused run, re-pin then re-pin on the new list, and `repin` refusing other runs.
- `tests/integration/test_cli.py`: `test_repin_only_accepts_a_run_refused_for_a_changed_tool_list`.
- `docs/progress.md`, `AGENTS.md`: the pinning rule and the re-pin command.
- Review fixes (CodeRabbit on this PR, verified against the code before changing anything):
  - `src/strataagent/worker.py`: public tool names are now allocated in name order, not catalog order. The digest ignores order, so a reversed catalog is accepted; without this, a collision with a built-in (`Read`) could hand an existing public name to a different remote tool. `test_public_names_do_not_depend_on_catalog_order` fails without the fix.
  - `src/strataagent/engine.py`: `resume_waiting_runs` records a snapshot refusal with the bare `MCP tool snapshot changed` message, so a parked (`waiting_llm`) run can be re-pinned. Before, it was wrapped as `Tool setup failed:` and `repin` rejected it. Covered by `test_a_waiting_run_refused_for_a_changed_list_can_be_repinned`.
  - Not changed: CodeRabbit's suggestion to build the catalog fixture on the shared `http_server` fixture. That fixture is a scripted-route server; the test needs a mutable JSON-RPC catalog, and `tests/unit/test_mcp_client.py` runs its own local server the same way.

Decisions: pins are per run, not per template, because a template-level pin would refuse every run after a legitimate server update with no record of which run agreed to what. Re-pin accepts the current list for every server on that run, not only the one that changed; the run was refused, so the operator is accepting the run as a whole. Not done here: a template-level or deployment-level pin, and a way to pin before the first run.

**Corrections:** none to earlier entries. The gap list's claim that FEAT-TOOL-SNAPSHOTS had "no digests of tool lists" holds for the code at `fb41124`.

**Gap list: what strata-agent does not yet implement from the agent design**

Asked for: an exhaustive list of what is missing from the agent design, filed in this repo, since the design's status records looked ahead of the code.

- `docs/agent-design-gaps.md` (**new**): the status of each of the 23 feature records, what each missing feature lacks, the decisions that depend on missing features, and the claims I did not verify. Source: agent-design `data/implementation/` at revision `44fac64` (2026-12-02), spot-checked against strata-agent `origin/main` on 2026-12-04.

**The run detail shows a cancelled input request as cancelled, with the notice from strata-react**

Asked for: a tool call that asked for input and got none should read as cancelled, not as a broken step, and say what to check before a rerun. strata-react 2.3.3 ships `InputRequestNotice` for this.

- `web/package.json`: `strata-react` `^2.1.13` becomes `^2.3.3` (the release with `InputRequestNotice`).
- `web/package-lock.json`: strata-react 2.3.3, and the packages it pulls in.
- `web/src/screens/RunDetailScreen.tsx`: a `tool_result` with `input_cancelled` shows status `cancelled` in the warning tone, with `InputRequestNotice` (`outcome="cancelled"`) in its detail. A tool with no recorded name shows as "tool". Other failed steps keep `error`.
- `web/src/mocks/fixtures.ts`: run 2 gains two cancelled `tool_result` events (one named, one not); `run_finished` moves to seq 6.
- `web/tests/integration/RunsScreen.test.tsx`: asserts the cancelled status, the notice text for both events, and that the earlier error step still reads `error`.
- `web/tests/visual/baselines/`: the four `run-detail--default--*` shots and the two `screens-runs--detail--*` shots are re-recorded for the two new rows. Only these changed; the other 98 shots matched.
- `web/tests/visual/baselines/.strata-visual.json`: the record of the Chromium that wrote the baselines. These were written with Chromium 158.0.8127.88 (the Chromium on this machine), not the 159 recorded before. If CI's Chromium differs and a shot fails, re-run `test:visual:update` on CI's browser.

Checks run: `npm run lint`, `npm run typecheck`, `npm run api-types:check`, `npm run test:coverage:gate` (branches 174/174, lines 316/316), `npx vp test run --project integration RunsScreen` (6 passed), `npm run test:visual` (98 of 104 matched before the update; the six run-detail shots were then re-recorded).

**Strata-python moves to PyPI 0.5.1, so the git override goes**

strata-python #133 (input-required handling, lenient MCP negotiation) and #134 (a worker race fix that broke the Windows CI leg) were released as 0.5.1, which is inside the `>=0.5.0,<0.6` range. The temporary `[tool.uv.sources]` pin to `ebb373c` is removed.

- `pyproject.toml`: the `[tool.uv.sources]` block is removed.
- `uv.lock`: `strata-python` `0.5.0` (git `ebb373c`) becomes `0.5.1` from PyPI.
- `AGENTS.md`: the dependency note says the override is no longer needed.
- `CHANGELOG.md`: the entry from the earlier pass that said the override stays until release is now closed out here.

**A cancelled input request is recorded as cancelled, not as a plain failure**

Asked for: the run detail should say what became of an MCP call that asked for input and was cancelled (the call may have done part of its work), so it can use `InputRequestNotice` from strata-react. This change is the backend half: the flag travels from the MCP result to the event. The notice itself follows once strata-react ships it.

- `src/strataagent/tools.py`: `ToolResult.input_cancelled` (default `False`).
- `src/strataagent/mcp_client.py`: a result that strata-python marks `inputCancelled` sets it, and stays an error.
- `src/strataagent/engine.py`: the `tool_result` event payload carries `input_cancelled`.
- `tests/unit/test_mcp_input_required.py`: asserts the flag on the cancelled result.
- `tests/unit/test_engine.py`: new `test_a_cancelled_input_request_is_recorded_as_cancelled_not_as_a_plain_failure`.

**MCP tools that ask for input are cancelled, not waited on or reissued (PR #24, strata-python #133)**

Asked for: the elicitation rule from agent-design (`DEC-KEEL-ELICITATION`: an unattended run never waits on a person, and only a deployment responder may answer). The reusable part moved to strata-python.

- `pyproject.toml`: `strata-python[db]` range is now `>=0.5.0,<0.6`, and a temporary `[tool.uv.sources]` pins strata-python to commit `ebb373c` (strata-python #133, not yet released). Remove the source once 0.5.x with input-required handling is on PyPI.
- `uv.lock`: relocked to that source.
- `tests/unit/test_mcp_input_required.py` **new**: a real local MCP server whose tool always asks for input; the tool result is an error whose text says the request was cancelled and the call may have done part of its work, and the server receives one `tools/call`.
- `AGENTS.md`: the strata-python pin line was stale (it said `>=0.3.0,<0.4`, the pyproject was already on 0.4); now matches `pyproject.toml`.
- `CHANGELOG.md`: this entry.

Not yet done: a deployment responder for idempotent or read-only tools (the rest of `DEC-KEEL-RESPONDER-REISSUE`), and the run-state wiring for `waiting_human`.

**Match strata-agent's conventions and links to agent-design**

Asked for: bring strata-agent in line with [agent-design](https://github.com/jburnhams/agent-design), the Keel design's home since 2026-12-03, starting with structure and conventions, and list what still differs. Checked against agent-design's `AGENTS.md` (evidence, glossary, design-change rules) and `spec/keel/decisions.md` §14a.

- `AGENTS.md`: **new** section "Design and vocabulary": the design lives in agent-design (`spec/keel/`, `data/implementation/` pinned in `design.yaml`); a Keel behaviour change gets a decision row there in the same pass; prose uses the heading words of the `agents` glossary, with its `lookup` and `audit` commands. Records the open conflict: agent-design's decision row says "completion checks", the glossary's heading word is `completion gate`, and this repo keeps `completion gate` until the taxonomy settles it.
- `README.md`: names agent-design as the Keel design's home and adds it to the documentation table.
- `docs/overview.md`: the design link pointed at `prompts/agent-design/keel/`, the research repository's old path; it now links `spec/keel/` in agent-design. **Correction:** the artifact store, turn engine, tool surface and pipelines were labelled "planned M2"; `docs/implementation-plan.md` has M2 done, so the labels are removed. Prose now says "sub-agents" and "model stages" (glossary words).
- `src/strataagent/builtins.py`, `engine.py`, `mcp_client.py`, `llm.py`, `tests/unit/test_engine.py`: comments cited `agent-design/tools.md` or `prompts/agent-design/`; they now cite agent-design `spec/` (the design files moved byte-identical, so the section numbers are unchanged). Comments only, no behaviour change.

Not changed here, listed for a later pass: Keel features whose status agent-design records as proposed or missing (budget ledger, feedback tools, unread reads, waiting-for-human gates, delegation and on-behalf-of, CEL expressions), and the `event ledger` wording, which the design's "No ledger" row would rename.

## 2026-12-02

**Auto-deferred MCP progressive disclosure (`RunSpec.mcp_defer_threshold`)**
Asked for: automatically switch large remote MCP tool catalogs onto `SearchMcpTools` + `CallMcpTool` progressive disclosure so growing service tool sets stay out of the cached prompt prefix (`agent-design/tools.md` §195–222).

- `src/strataagent/engine.py`: added `RunSpec.mcp_defer_threshold` (default `8`, `>= 0`; `0` forces deferred mode).
- `src/strataagent/mcp_client.py`: added `load_mcp_tools_auto()` performing a single `tools/list` discovery pass and returning either eager `ToolSpec`s or `SearchMcpTools` + `CallMcpTool` when `len(catalog) > defer_threshold`.
- `src/strataagent/worker.py`: updated `_attach_mcp_tools()` to use `load_mcp_tools_auto(url, defer_threshold=spec.mcp_defer_threshold)`.
- `tests/unit/test_mcp_client.py`: verified eager vs auto-deferred attachment and single-pass `tools/list` discovery.

**Migrate `mcp_client.py` onto `strata_python.mcp.McpHttpClient` (MCP `2026-07-28` + Tasks)**
Asked for: ensure the agent MCP stack uses the latest MCP spec (`2026-07-28` + `io.modelcontextprotocol/tasks`) via shared `strata-python` code so slow model runs execute as durable MCP Tasks instead of blocking HTTP connections.

- `src/strataagent/mcp_client.py`: removed local HTTP/SSE/JSON-RPC transport boilerplate and delegated to `strata_python.mcp.McpHttpClient`, preserving Keel-specific `<artifact>` stubs, description capping, `load_mcp_tools`, and `make_deferred_mcp_tools` (`SearchMcpTools` / `CallMcpTool`), while automatically using MCP Tasks (`max_wait_s=600.0`) for tools advertising `execution.taskSupport` (`optional` / `required`).
- `tests/unit/test_mcp_client.py`: added `test_mcp_client_auto_uses_2026_tasks_for_slow_tools` verifying automatic `2026-07-28` MCP Task polling (`resultType: "task"` -> `tasks/get`) for both eager and deferred MCP tools.
- `pyproject.toml`: bumped `strata-python` to `>=0.4.0,<0.5`.

**`InspectImage` local file ingestion, magic-byte sniffing, and announced downscaling**
Asked for: allow models to zoom into parts of images passed either by artifact ref or local file path (including MCP `<artifact kind="image" path="..."/>` previews), following `prompts/agent-design/vision.md` §3 & §7.

- `src/strataagent/builtins.py`: extended `make_inspect_image_tool()` (`InspectImage`) to accept local raster image file paths (`id` / `path` / `image` aliases) alongside `artifact://<sha256>` refs, sniff MIME via magic bytes (`png`/`jpeg`/`gif`/`webp`, 40 MB cap), parse lenient `region` shapes (`{x, y, width|w, height|h}` and `[x, y, width, height]`) cropped from original full-resolution bytes before any downscaling, convert unsupported Pillow modes (e.g. `CMYK`) to `RGB` before PNG encoding, and downscale views/crops exceeding `2000 px` with an announced scale factor.
- `tests/unit/test_builtins.py`: added unit tests for local path ingestion, magic-byte sniffing, lenient region crops, oversized downscaling, non-image/corrupt/oversized rejections, and oversized `CMYK` JPEG conversion.

**Keel Core Streamable HTTP MCP tool client (`mcp_client.py`) and compact-vectorisation research supplement**
Asked for: keep `strata-agent` focused on Keel Core platform features by calling domain tools on external services over MCP rather than hosting model/domain tools inside `strata-agent`, and record the compact vectorisation models research supplement.

- `src/strataagent/mcp_client.py` **new**: added stdlib-only Streamable HTTP JSON-RPC 2.0 MCP client (`McpHttpClient`, `load_mcp_tools`, and progressive-disclosure `make_deferred_mcp_tools` with `SearchMcpTools` + `CallMcpTool` per `agent-design/tools.md` §195–232) supporting `initialize`, `Mcp-Session-Id`, paginated `tools/list`, JSON and SSE `tools/call` responses, 4,096-char external description capping, `<artifact>` stubs for returned images/resource links (`artifacts.md` §8, `formats.md` §8g), and actionable tool-execution error mapping.
- `src/strataagent/engine.py`, `src/strataagent/worker.py`: added `RunSpec.mcp_servers` and automatic remote MCP tool discovery/attachment in `worker.default_tools_for_run()`.
- `docs/compact-vectorisation-models.md` **new**: saved the compact vectorisation models research supplement (`StarVector-1B`, `Deep Sketch Vectorization`, `SLD-Vectorization`, `SuperSVG`, `VectorArk`, `Underdraw`) with the `strata-models` + MCP architectural split.
- `tests/unit/test_mcp_client.py` **new**: real local `ThreadingHTTPServer` MCP tests covering discovery, pagination, session IDs, image artifacts, SSE, error handling, and `worker.step_one` end-to-end execution.

**`inspect_scene` `top_improvable_regions`, per-region IoU gaps, and region paging**
Asked for: use findings from the live v8 hard trial on 4 real Punch & Judy wood engravings (up to 116 regions per figure) to remove agent blindness past the top-25 regions and surface highest-impact upgrades on Turn 1.

- `src/strataagent/vectorise/agent_harness.py`: extended `inspect_scene` with `current_kind`, `current_local_iou`, `best_candidate_id`, `best_candidate_iou`, and `iou_gap` on every listed region, added `top_improvable_regions` (top 10 regions across the entire scene with `iou_gap >= 0.02`, ranked by `area_px * iou_gap`), and added `sort_by` (`area_px` / `lowest_iou` / `iou_gap`), `offset`, and `limit` pagination with self-correcting errors.
- `tests/unit/test_agent_harness.py`: unit tests for `inspect_scene` sorting, paging, `top_improvable_regions`, and validation errors.

**Keel Core `consecutive_tool_errors` monitor and `RunDetailScreen` subagent tree**
Asked for: next Keel Core milestone (`agent-design/tools.md` §425 consecutive-error monitor note + parent/child `SpawnSubagent` visibility in API and UI).

- `src/strataagent/engine.py`: added `RunBudgets.consecutive_error_note_threshold` (default `3`), per-tool consecutive error streak tracking in `_apply_response` emitting a `monitor_note` event + `<system-reminder>` steer note without hard-stopping, and `RunDigest.monitor_notes` (included in `high_friction`).
- `src/strataagent/store.py`, `src/strataagent/server/app.py`, `web/openapi.json`, `web/src/api.generated.ts`, `web/src/api.ts`: added `store.list_child_runs()` and `GET /api/runs/{run_id}/children`.
- `web/src/screens/RunDetailScreen.tsx`, `web/src/mocks/{fixtures,handlers}.ts`, `web/tests/integration/RunsScreen.test.tsx`, `web/tests/visual/baselines/`: surfaced `Subagents` and `Monitor notes` in the `Run digest` strip, added a `Subagents` table linking to child runs and a `Parent run #N` link on child runs, and updated visual baselines.
- `tests/unit/test_engine.py`, `tests/unit/test_builtins.py`: unit tests for `consecutive_tool_errors` monitor note injection + streak reset and `/api/runs/{id}/children`.

**Lenient-batch and self-correcting errors across all vectorisation harness tools**
Asked for: apply the lenient-when-unambiguous / batch-capable / strict-with-resubmittable-errors principle (documented in `prompts/agent-design/tools.md`) across every tool in the vectorisation harness, then verify with a live trial.

- `src/strataagent/vectorise/agent_harness.py`: added shared `_parse_region_ids` and `_known_regions_hint` helpers and extended `propose_reconstructions`, `detect_hatching`, and `split_region` to accept either a single `region_id` or a batch `region_ids` list (with `regions`/`ids` aliases, `c_r_001` normalisation, deduplication, atomic validation, and self-correcting errors listing `Known regions:` or `Resubmit with expected_version=...`); upgraded `rollback` errors to list `Available versions: ...`.
- `tests/unit/test_agent_harness.py`: unit tests for batch `propose_reconstructions`, `detect_hatching`, `split_region`, and self-correcting error messages across all harness tools.

**Prompt-cache-stable final-turn steer and lenient batch `apply_candidate`**
Asked for: fix the final-turn prompt-cache collapse caught in the v5 live Haiku trial and make `apply_candidate` lenient when intent is unambiguous (batch + ordered overlapping updates) while strict with actionable errors otherwise.

- `src/strataagent/engine.py`: kept `tools=tools.advertised_schemas()` byte-identical across every turn of a run so final-turn steer never mutates the `tools` prefix and busts Anthropic's prompt cache; `endings_only` and `allow_final_turn_bookkeeping` remain enforced at tool execution time.
- `src/strataagent/vectorise/agent_harness.py`: extended `apply_candidate` to accept either a single `(region_id, candidate_id)` or a batch `changes: [{region_id, candidate_id}, ...]` (with lenient `updates`/`candidates` aliases, `c_r_001` normalisation, and `region_id` inference from `<region_id>:<idx>:<prov>`), applying entries atomically in order (including overlapping `region_id`s) and returning self-correcting errors listing valid regions, candidates, or the current `expected_version`.
- `tests/unit/test_engine.py`, `tests/unit/test_agent_harness.py`: unit tests asserting byte-identical `tools` on final-turn steer and atomic/ordered batch `apply_candidate` behaviour.

## 2026-12-01

**Bump `strata-python>=0.3.0`, populate `vec_nodes` in eval export, and wire `SpawnSubagent` into vectorisation harness**
Asked for: adopt `strata-python`'s new `clients.models.put_eval_*` helpers directly, populate `vec_nodes` in `strata-models` eval reports, and wire Keel's `SpawnSubagent` into the vectorisation harness with read-only child tools.

- `pyproject.toml`, `uv.lock`, `AGENTS.md`: upgraded `strata-python[db]` to `>=0.3.0,<0.4`.
- `src/strataagent/vectorise/eval_export.py`: switched default HTTP export path to `strata_python.clients.models.put_eval_dataset` / `put_eval_spec` / `put_eval_outputs`, and included `"nodes"` (`complexity.segment_count`) in exported candidate outputs so `strata-models`'s `vec_nodes` metric populates.
- `src/strataagent/vectorise/agent_harness.py`, `src/strataagent/worker.py`: wired `make_spawn_subagent_tool` (`max_depth=1`, read-only domain child tools `inspect_scene` / `propose_reconstructions` / `classify_residuals` / `detect_hatching` + `keel_builtin_tools()` + `Complete`) into `build_harness_tool_group`, `run_agent_arm`, `tools_for_vectorise_run`, and `worker` tool resolution.
- `tests/unit/test_agent_harness.py`: unit tests verifying `"nodes"` export over real HTTP and read-only `SpawnSubagent` delegation inside `arm_g_haiku_harness`.

**Cubic Bézier curved-stroke fitter (`fitter:bezier`, closing agent-reported Problem #2)**
Asked for: close Problem #2 filed by Haiku on `near_parallel` (`propose_reconstructions` offered no curved stroke fitter).

- `src/strataagent/vectorise/scene.py`: added `"bezier"` `ComponentKind`, `component_param_count` (`9` params), and `<path d="M ... C ...">` SVG compilation.
- `src/strataagent/vectorise/fitters.py`: added pure-NumPy two-pass BFS `_longest_skeleton_path`, least-squares cubic Bézier fitter `_fit_bezier` (`fitter:bezier`) with pixel-center offset and stroke-width sweep, `"bezier"` translation in `_translate_component`, and wired `_fit_bezier` into `propose_candidates`. On `near_parallel` (`clean` policy), Arm B now recovers all 4 curved strokes as `bezier` primitives (**IoU 0.828, 9 segments, 304 B gzip** vs. 13 segments / 695 B Potrace fallback); on `dots_and_specks`, the curved stem is also recovered as `bezier` (100% geometric primitives, 0 fallbacks).
- `tests/unit/test_arm_b.py`: unit test asserting `fitter:bezier` recovery on `near_parallel` and `dots_and_specks`, param counts, translation, and tiny-region guards.

**Keel Core `SpawnSubagent` built-in tool and `strata-models` HTTP eval exporter**
Asked for: bridge `strata-agent` vectorisation runs directly into `strata-models`'s evals framework (instead of duplicating eval machinery) and expose Keel subagent delegation to agents.

- `src/strataagent/builtins.py`, `src/strataagent/engine.py`: added `make_spawn_subagent_tool()` (`SpawnSubagent` supporting `isolated` and prompt-cache-sharing `fork` modes, `max_depth` recursion guard, and bounded `max_turns`) and tracked `subagents_spawned` on `RunDigest`.
- `src/strataagent/artifacts.py`, `src/strataagent/vectorise/eval_export.py` **new**, `src/strataagent/cli.py`: added `artifacts.artifact_path()`, `export_vectorise_eval()`, and `strata-agent vectorise export-eval` pushing datasets, `vectorise` specs, and recorded SVG/PNG candidate outputs to `strata-models` over HTTP (`PUT /api/evals/datasets/{name}`, `PUT /api/evals/{name}/spec`, `PUT /api/evals/{name}/outputs/{candidate}`).
- `tests/unit/test_builtins.py`, `tests/unit/test_agent_harness.py`: unit tests for `SpawnSubagent` (`isolated`/`fork`/depth guard) and `export_vectorise_eval`.

**Keel Core promoted-learning injection, `LearningsScreen` + `RunDigest` UI, and rollback authority fix**
Asked for: close the Keel memory loop (`memory.md` §3c), surface `Learnings` + `RunDigest` in the `strata-react` UI, and fix the rollback override caught in the live Haiku v3 trial.

- `src/strataagent/engine.py`: added `RunSpec.inject_promoted_learnings` and `format_promoted_learnings()` (appending human-promoted `LearningCandidate` rows for the template to the frozen `system_prompt` snapshot at run creation so prompt caching stays stable); exposed `RunDigest` directly on `RunSummary.digest`; calibrated `RunDigest.high_friction` so a single exploratory rollback is not flagged as friction (`rollbacks >= 2`).
- `src/strataagent/vectorise/agent_harness.py`: enabled `inject_promoted_learnings=True` on vectorisation arms; respected the agent's final `vs.current` scene on clean `done` completion (preventing `best_svg` from silently overriding a deliberate `rollback`, while keeping `best_svg` as the safety net on `budget_exhausted` / `failed` / `blocked`).
- `web/src/screens/LearningsScreen.tsx` **new**, `web/src/screens/Layout.tsx`, `web/src/routes.tsx`, `web/src/screens/RunsScreen.tsx`, `web/src/screens/RunDetailScreen.tsx`, `web/stories/learnings.stories.tsx` **new**, `web/tests/integration/LearningsScreen.test.tsx` **new**, `web/tests/visual/baselines/`: added the `strata-react` `Learnings` review queue (`Promote` / `Reject` / `Reset`), surfaced `RunDigest` friction badges on `RunsScreen` and digest metrics on `RunDetailScreen`, and updated visual baselines.
- `tests/unit/test_builtins.py`, `tests/unit/test_agent_harness.py`: unit tests for promoted-learning injection, rollback friction calibration, and deliberate rollback preservation.

**Keel Core `Retrospect` candidate-learning capture (`memory.md` §3b) and distinct `budget_exhausted` status**
Asked for: next Keel Core milestone (`memory.md` §8 Build Order #3 + `agent-design/README.md` distinct `budget_exhausted` status).

- `src/strataagent/models.py`, `src/strataagent/migrations/20261201_4bb6add43243_learning_candidates_table.py` **new**: added `learning_candidates` table for evidence-backed in-session learning proposals (accumulated for human review/promotion; never auto-injected into model context).
- `src/strataagent/builtins.py`, `src/strataagent/tools.py`: added `make_retrospect_tool()` (`Retrospect`) to `keel_builtin_tools()`, added `ToolSpec.allow_on_final_turn` so `Retrospect` and `ReportProblem` remain callable alongside `Complete` during final-turn steer (`memory.md` §3b), and added `budget_exhausted` to `Complete` statuses.
- `src/strataagent/engine.py`: added `"budget_exhausted"` to `TERMINAL_STATUSES`, emitted `status="budget_exhausted"` on budget exhaustion instead of conflating with `failed`, and tracked `learnings_captured` on `RunDigest`.
- `src/strataagent/store.py`, `src/strataagent/server/app.py`, `src/strataagent/cli.py`, `web/openapi.json`, `web/src/api.generated.ts`, `web/src/api.ts`: added `GET /api/learnings`, `GET /api/learnings/page`, `PATCH /api/learnings/{id}`, `strata-agent learnings`, and `statusTone` mappings for `budget_exhausted`, `promoted`, and `rejected`.
- `tests/unit/test_builtins.py`, `web/tests/unit/logic.test.ts`: unit tests for `Retrospect`, final-turn steer permissions, `budget_exhausted`, pagination, and tone mapping.

**Hatch-field primitive fitter (`fitter:hatch_field`, closing agent-reported Problem #1)**
Asked for: close Problem #1 filed by Haiku on `hatch_patch` (`propose_reconstructions` offered no hatch-field candidate).

- `src/strataagent/vectorise/scene.py`: added `"hatch"` `ComponentKind`, `component_param_count`, and pure-vector SVG compilation (`<g>` of parallel `<line>` strokes + optional translated border contour).
- `src/strataagent/vectorise/fitters.py`: added `_extract_hatch_cluster`, `_fit_hatch` (`fitter:hatch_field`), and `hatch` translation in `_translate_component`, wired into `propose_candidates`. On `hatch_patch` (`clean` policy), Arm B now chooses `fitter:hatch_field` (IoU 0.838, 30 segments, 78 params vs. 126 segments / 500 params for Potrace and 0.792 / 2,136 params for VTracer).
- `tests/unit/test_arm_b.py`: unit test asserting `arm_b` recovers the compact `hatch` primitive on `hatch_patch`.

**Keel Core `RunDigest` friction telemetry, multi-junction stroke merging, and engraving hatch-field detection**
Asked for: iterate on general Keel Core agent telemetry and vectorisation tools using live Haiku traces on `strata-models`.

- `src/strataagent/engine.py`: added `RunDigest` and `compute_run_digest` (`memory.md` §3d) computing deterministic run-level friction (`tool_calls`, `tool_errors`, `normalisations`, `rollbacks`, `cache_collapses`, `context_overflows`, `unread_count`, `problems_reported`, `max_tool_result_chars`, `high_friction`) and storing it in `outcome.digest` on every finished run; recorded `text_chars` on `tool_result` events.
- `src/strataagent/builtins.py`: sharpened `ReportProblem` description to explicitly include capability gaps / quality ceilings alongside crashes.
- `src/strataagent/vectorise/fitters.py`: upgraded `split_region_strokes` collinearity merging to check per-junction proximity (merging multi-junction crossing bars like `junction_cross`'s full vertical stroke) and added `HatchFieldReport` / `detect_hatch_field` (recovering `hatch_patch`'s 51.5° diagonal hatch field).
- `src/strataagent/vectorise/agent_harness.py`: capped `split_region`'s `sub_regions` output to `LIST_LIMIT` (25) with totals and added the read-only `detect_hatching` tool.
- `tests/unit/test_{builtins,arm_b,agent_harness}.py`: unit tests for `RunDigest`, multi-junction collinear merging, and hatch-field detection.

**Phase B vectorisation harness: Potrace contour fallback and skeleton-junction stroke splitting**
Asked for: next phase after PR #7 — upgrade the vectorisation harness with the top two improvements identified in the live trials (`docs/progress.md`).

- `src/strataagent/vectorise/fitters.py`: added `_extract_svg_paths` (preserving inherited `<g transform>` and `fill`), `_fit_potrace_contour` (`fallback:potrace` alongside `fallback:vtracer` whenever `potrace` is on `PATH`), pure-NumPy Zhang-Suen `skeletonize`, and `split_region_strokes` (junction detection, branch separation, opposite-collinear stroke merging, and multi-source BFS pixel assignment).
- `src/strataagent/vectorise/arm_b.py`: tries `split_region_strokes` when no single geometric primitive clears the policy IoU floor, adopting split primitives when all sub-regions clear the floor and otherwise selecting the highest-IoU contour fallback (Potrace or VTracer).
- `src/strataagent/vectorise/agent_harness.py`: added transactional `split_region(region_id, expected_version)` tool to the harness `ToolGroup` and `REPLAYED_TOOLS` so agents can decompose touching-stroke regions on demand.
- `tests/unit/test_arm_b.py`, `tests/unit/test_agent_harness.py`: unit tests for stroke splitting, Potrace fallback, and the `split_region` harness tool.

**Keel Core built-in artifact tools (`Read`, `Grep`, `InspectImage`), `ReportProblem` triage queue, one-turn image retention, and `unread` tracking**
Asked for: use the vectorisation workload to drive general Keel Core agent improvements grounded in `prompts/agent-design/` (`artifacts.md`, `vision.md`, `memory.md` §6, `keel/outputs.md` §7a).

- `src/strataagent/artifacts.py`: added `parse_artifact_ref` (`artifact://<sha256>[:start-end|:raw]`), line-numbered `read_text_range`, regex `grep_text`, and self-describing `<artifact>` stub footers naming the exact next `Read`/`Grep`/`InspectImage` call.
- `src/strataagent/builtins.py` **new**, `src/strataagent/tools.py`: added `keel_builtin_tools()` (`Read`, `Grep`, `InspectImage` with pixel `region` crop and `pin`, and `ReportProblem` with the anti-lazy-blocker `workaround` guard), plus `ToolSpec.read_only` / `no_spill` and `ToolResult.pinned_image_refs` / `truncated`.
- `src/strataagent/engine.py`: implemented one-turn image eviction (`artifacts.md` §5.6 / `vision.md` §1a) so unpinned tool-result images collapse to `artifact://` notes after the model answers, and recorded failed read-only tool calls in `outcome.unread` (`keel/outputs.md` §7a).
- `src/strataagent/models.py`, `src/strataagent/migrations/20261201_3d1576f28ea0_problem_reports_table.py` **new**, `src/strataagent/store.py`, `src/strataagent/server/app.py`, `src/strataagent/cli.py`: added `problem_reports` table, `GET /api/problems`, `PATCH /api/problems/{id}`, and `strata-agent problems`.
- `src/strataagent/vectorise/agent_harness.py`, `src/strataagent/worker.py`: granted `keel_builtin_tools()` to Arms C/D/G/H and generic criteria runs, and exposed `artifact://` refs for source/render/diff images so agents can crop fine detail with `InspectImage` and report tool friction via `ReportProblem`.
- `web/src/screens/ProblemsScreen.tsx` **new**, `web/src/screens/Layout.tsx`, `web/src/routes.tsx`, `web/src/api.ts`, `web/openapi.json`, `web/src/api.generated.ts`, `web/stories/problems.stories.tsx` **new**, `web/tests/integration/ProblemsScreen.test.tsx` **new**: Problems triage screen built from `strata-react` components.
- `tests/unit/test_builtins.py` **new**: 100% coverage on `builtins.py` and `store.py`, verified on SQLite and Postgres.

## 2026-11-30

**Deployed trial on real scans: Complete alone in its turn, harness answers that fit, import and Haiku buttons**
Asked for: the same trial on the deployed app. Engravings from a scanned Punch and Judy book showed three more faults.

- `src/strataagent/engine.py`, `tools.py` (`finish_only_names`): Keel §5 `terminal_not_exclusive`. Haiku sent `submit_svg` and `Complete(done)` in one turn and finished on a score it had not seen (IoU 0.16 reported as done). An ending tool sent with other calls is now refused with that code; the other calls run. `tests/unit/test_engine.py`.
- `src/strataagent/vectorise/agent_harness.py`: on a scan `inspect_scene` answered 129 KB and `classify_residuals` 3.7 MB, which were offloaded to artifacts the model has no tool to read, so it worked blind. Both now list the 25 largest regions or residuals with totals (`LIST_LIMIT`), and residuals are counted per category. `region_id` also accepts a component id (`c_r_001`), which Haiku passed. `tests/unit/test_agent_harness.py`.
- `src/strataagent/vectorise/sweep.py` (`max_side`), `src/strataagent/cli.py`: `strata-agent vectorise import PATH...` adds pictures to the corpus, scaled to 1024 px a side by default. `tests/unit/test_vectorise.py`.
- `web/src/screens/VectoriseDetailScreen.tsx`, `web/src/api.ts`: "Haiku draws SVG" (arm C) and "Haiku steers harness" (arm G) buttons run an arm at high priority and link to its run; "Download SVG" is a `TextLink`. The header's four buttons wrap (`flex-wrap`): in one row they made the phone page 563 px wide, which the visual suite caught. `web/src/mocks/handlers.ts`, `web/tests/integration/VectoriseScreen.test.tsx`.
- `docs/progress.md`: the deployed results.

**First trial against the live strata-models: potrace sweep, Complete criteria, tool answers in the ledger**
Asked for: deploy strata-agent, try the vectorisation agent end to end with Haiku through strata-models, and use shared code from strata-python and strata-react. Running it for real found three faults the unit suite could not see.

- `src/strataagent/vectorise/backends.py`: potrace's SVG says `width="256.000000pt"`, which resvg-py refuses ("SVG has an invalid size"), so `vectorise sweep` failed on its first potrace candidate. The size is now unitless (the viewBox already maps one unit to one pixel). `tests/unit/test_vectorise.py` renders potrace's output with resvg.
- `src/strataagent/tools.py`: `Complete`'s frozen criteria were checked by exact text but never shown to the model; Haiku invented its own and `Complete(done)` was refused (arm C), or it gave up as `blocked` (arm G). The tool's description lists them and `criterion` is an enum of them. `tests/unit/test_tools.py`.
- `src/strataagent/engine.py`: `tool_result` events carry the tool's answer (`text`, clipped at 2000 characters), so a trace shows what the model saw before its next step. `tests/unit/test_engine.py`.
- `src/strataagent/cli.py`: `vectorise agent` printed `iou=parked` for a run that had finished without a candidate; it now says `none`.
- `src/strataagent/settings.py`, `engine.py`, `store.py`: the default model is `claude-haiku-5-5-api` (strata-models' key for Haiku and the `chat` role's model) instead of `claude-haiku`, which strata-models did not know and silently replaced with the role's model.
- `web/src/screens/RunDetailScreen.tsx`: the trace download is strata-react's `ButtonLink` (`href`, `download`) instead of a hand-styled `<a>`; event rows name the tool and mark a failed tool step `error` (EventLog `summary`/`status`). `web/src/mocks/fixtures.ts`, `web/tests/integration/RunsScreen.test.tsx`.
- `web/openapi.json`, `web/src/api.generated.ts`: the new default.
- `docs/progress.md`: what the trial showed.

**M3c Agentic vectorisation harness (Phase 6: Arms C, D, G, H + PilotReport)**
Wired the vectorisation domain tools into Keel Core `ToolGroup`s with visual feedback (`image_refs`), transactional versioning, rollback, best-state retention, and batch parking on `strata-models`.

- `src/strataagent/vectorise/agent_harness.py` **new**: `VectorSession`, `build_direct_tool_group` (`submit_svg` + `Complete`), `build_harness_tool_group` (`inspect_scene`, `propose_reconstructions`, `apply_candidate`, `classify_residuals`, `rollback`, `Complete`), `run_agent_arm` (`arm_c_haiku_direct`, `arm_d_opus_direct`, `arm_g_haiku_harness`, `arm_h_opus_harness`), and `build_pilot_report`.
- `src/strataagent/server/app.py`, `src/strataagent/cli.py`, `web/openapi.json`, `web/src/api.generated.ts`: added `POST /api/vectorise/items/{item_id}/agent`, `GET /api/vectorise/report`, and `strata-agent vectorise agent|report`.
- `tests/unit/test_agent_harness.py` **new**: unit tests for Arms G/H harness tools, version conflict/rollback, Arms C/D direct SVG validation, batch parking (`waiting_llm`), `PilotReport`, API, and CLI.

## 2026-11-29

**M3b Scene graph, geometric fitters, selective residuals, and Arm B deterministic controller (Phase 2)**
Implemented the deterministic hybrid vectorisation stack (`Arm B`) from `agentic-vectorisation-research-spec.md` and wired it directly into the M3 baseline sweep and Pareto comparison workbench.

- `src/strataagent/vectorise/scene.py` **new**: versioned `SceneGraph`, `SceneComponent` (`line`, `circle`, `rect`, `ellipse`, `polyline`, `fallback_svg`), `component_param_count` / `scene_param_count`, and deterministic `compile_scene_to_svg`.
- `src/strataagent/vectorise/fitters.py` **new**: pure-NumPy 8-connected `extract_regions`, competing geometric fitters (PCA line, circle/disk/ring, axis-aligned rect/frame), and local `vtracer` contour fallback (`propose_candidates`).
- `src/strataagent/vectorise/residuals.py` **new**: `classify_residuals` separating `incidental_noise` and `explained_boundary` from `missing_structure`, `ambiguous`, and `excess_geometry` using tolerance bands on signed ink residuals.
- `src/strataagent/vectorise/arm_b.py` **new**, `src/strataagent/vectorise/backends.py`: `run_arm_b` deterministic controller (`clean`, `facsimile`, `abstract`) registered as `ArmBAdapter` (`arm_b`) alongside `vtracer` and `potrace`.
- `tests/unit/test_arm_b.py` **new**: unit tests covering scene compilation, primitive recovery, all 5 residual categories, fixture benchmarks, and Pareto sweep integration.

**M3a Vectorisation workbench (Phases 0–1: corpus, `resvg-py` renderer, metrics, baseline sweeps, Comparison Gallery)**
Implemented the Phase 0–1 evaluation workbench from `agentic-vectorisation-research-spec.md` on top of Keel Core pipelines, artifacts, and `strata-react`'s `<Compare>`.

- `pyproject.toml`, `uv.lock`: added `pillow`, `numpy`, `resvg-py`, and `vtracer`.
- `src/strataagent/vectorise/` **new**: `svg_guard.py` (untrusted SVG validator + `SvgComplexity`), `render.py` (`resvg-py` deterministic SVG→PNG + optional `rsvg-convert` interop), `metrics.py` (`VectorMetrics` + signed residual diff PNG), `corpus.py` (6 controlled synthetic known-vector fixtures with simulated scan degradation), `backends.py` (`VTracerAdapter`, `PotraceAdapter`, `AutoTraceAdapter`, `InkvecAdapter`), and `sweep.py` (Keel `PipelineRun` sweep runner + Pareto frontier).
- `src/strataagent/models.py`, `src/strataagent/migrations/20261129_dd374e99c37a_vector_workbench_tables.py` **new**: `vector_items` and `vector_candidates` tables (verified on SQLite and Postgres).
- `src/strataagent/server/app.py`, `src/strataagent/cli.py`: `/api/vectorise/*` routes and `strata-agent vectorise backends|seed|sweep` CLI commands; regenerated `web/openapi.json` and `web/src/api.generated.ts`.
- `web/src/screens/{VectoriseScreen,VectoriseDetailScreen}.tsx` **new**, `web/src/screens/Layout.tsx`, `web/src/routes.tsx`, `web/src/mocks/{fixtures,handlers}.ts`, `web/stories/vectorise.stories.tsx` **new**, `web/tests/integration/VectoriseScreen.test.tsx` **new**, `web/strata-visual.config.ts`: Comparison Gallery with `<Compare>` (side/swipe/fade/blink/difference/ink-match), signed residual diff preview, and Pareto candidate table (100% web coverage).

**M0 rename (`strata-agent` / `strataagent`) and M2a–M2c Keel Core kernel**
Renamed the `python-app-template` scaffold to `strata-agent` and implemented the Keel Core backend kernel on top of `strata-python[db]` with `strata-models` sync/batch LLM seams.

- `pyproject.toml`, `uv.lock`, `strata-agent`, `strata-agent.cmd`, `deploy/strata-agent.service`, `src/strataagent/`: renamed package `app` -> `strataagent`, CLI `app` -> `strata-agent`, env prefix `APP` -> `STRATA_AGENT`, DB app `strataagent`.
- `docs/overview.md`, `docs/implementation-plan.md`, `README.md`: documented Keel Core architecture, `strata-models` sync + Batch API seam, and the agentic vectorisation roadmap (M0–M3).
- `src/strataagent/models.py`, `src/strataagent/migrations/20261129_5ce2bacb63b4_keel_core_tables.py` **new**: added `templates`, `pipeline_runs`, `runs`, `run_events`, and `artifacts` tables (verified on both SQLite and Postgres).
- `src/strataagent/artifacts.py` **new**: SHA-256 content-addressed artifact store on disk + DB metadata, preview clipping, and `<artifact>` stub formatting.
- `src/strataagent/llm.py` **new**: `LlmClient` protocol, `StrataModelsClient` (sync `/v1/chat/completions` + async `POST /api/jobs` / `GET /api/jobs/{id}` for batch waves), `ContextOverflowError`, and `CacheTracker` prompt-cache collapse detection.
- `src/strataagent/tools.py` **new**: `ToolSpec`, `ToolOverride`, `ToolGroup` (grants, fixed args, narrowed enums, tolerant input normalisation, oversized result offloading), and `make_complete_tool` with frozen acceptance-criteria and deterministic verification gates.
- `src/strataagent/engine.py` **new**: resumable Turn Engine supporting sync `high` turns and parked `normal`/`low` batch-job suspension (`waiting_llm`), `PatchToolCalls` repair, turn/token/cost budgets with final-turn steer, trailing-batch overflow stubbing, isolated/forked subagents, and `traces.jsonl` export.
- `src/strataagent/pipelines.py` **new**: `DeterministicStage`, `AgentStage`, `Pipeline`, `start_pipeline`, and `advance_pipeline` wiring deterministic Python stages and batched LLM stages in one durable `PipelineRun`.
- `src/strataagent/store.py` **new**, `src/strataagent/server/app.py`, `src/strataagent/cli.py`, `src/strataagent/settings.py`, `src/strataagent/system.py`, `src/strataagent/migrations/20261129_636627a6af2e_drop_legacy_greetings_table.py` **new**: replaced legacy greetings endpoints/CLI/settings with Keel Core `/api/templates`, `/api/runs`, `/api/runs/{id}/events`, `/api/runs/{id}/trace`, `/api/artifacts/{sha256}` (+ `/raw`), `strata-agent run|runs|trace|templates`, and `models_url`/`default_model`/`default_priority` settings.
- `web/src/screens/{RunsScreen,RunDetailScreen,TemplatesScreen}.tsx` **new**, `web/src/screens/{Layout,SystemScreen,SettingsScreen,NotFoundScreen}.tsx`, `web/src/{api,routes}.tsx`, `web/src/mocks/{fixtures,handlers}.ts`, `web/stories/{runs,templates}.stories.tsx` **new**, `web/tests/**`: replaced template screens with Keel Core `strata-react` UI (Runs, Run Detail with inline visual artifact previews, Templates, System, Settings) and regenerated `web/openapi.json` + `web/src/api.generated.ts`.
- `tests/unit/test_{artifacts,llm,tools,engine,pipelines,store,worker}.py` **new**: full unit and integration test suites on SQLite, Postgres, and jsdom/MSW.
- Codex review follow-up: added `src/strataagent/worker.py` **new** (`strata-agent worker [--once]`, `strata-agent run --execute`, `POST /api/runs/{id}/step`, `POST /api/worker/tick`) connecting queued/parked runs to `strata-models`; persisted overflow recovery state in `engine.py` when both retry attempts overflow; detached referencing `Artifact.produced_by_run_id` and child `AgentRun.parent_run_id` in `store.delete_run`; updated `docs/deploying.md`, `AGENTS.md`, `web/strata-visual.config.ts`, and visual baselines for `strata-agent`.

## 2026-11-26

**Web toolchain on Vite+ (branch `claude/project-thread-wu2cpj`)**
Jonathan asked whether the template used the full VoidZero stack and then to adopt Vite+ to standardise; strata-react did the same in jburnhams/strata-react#394. The template already had Vite 8, Vitest 5 and Oxlint; Biome did the formatting and the general linting. Dependencies: `vite-plus` added; `@biomejs/biome`, `oxlint` and `oxlint-tsgolint` removed (Vite+ brings Oxlint and its type-aware backend, and Oxfmt does the formatting).

- `web/package.json`: scripts call `vp` (`vp dev`, `vp build`, `vp test`), `lint` is `vp check --deny-warnings`, `format` is `vp fmt`. `vite` and `vitest` are `overrides` pointing at Vite+'s builds, and `vite-plus` is overridden to itself, because Storybook's optional peer `vite-plus ^0.1.15 || ^0.2.0` otherwise pulls in 0.2.9 and `vp migrate` then downgrades Vite and Vitest.
- `web/vite.config.ts`: new `fmt` block (single quotes, no semicolons, width 140, the style the code already had) and `lint` block (the type-aware rules from the old `.oxlintrc.json`, plus Oxlint's default correctness rules, which Biome used to cover in part). `web/biome.json` and `web/.oxlintrc.json` deleted. Not carried over: Biome's own lint rules (accessibility and style rules among them); Strata's components carry the accessibility behaviour.
- `web/tests/**`, `web/vitest*.config.ts`: imports of `vitest` rewritten to `vite-plus/test`; Oxfmt reformatted a few test files that Biome had formatted slightly differently. `web/.gitignore` **new** (`.vitest/`).
- `.github/workflows/unit.yml`, `README.md`, `AGENTS.md`, `docs/overview.md`: wording for the new lint and format commands.
- Checked: `npm run lint`, `typecheck`, `test:coverage:gate` (100% on every measure), `build`, and `test:visual` (78 of 78 shots match). `scripts/check` (lockfile, ruff, pyright, ty, 24 unit tests at 100% coverage): all passed.

## 2026-11-23

**strata-python 0.2.7: the system and page types come from the schema (branch `claude/project-thread-61o806`)**
Jonathan asked for the template to take the strata-python release that fixed the two issues found in the move above (strata-python#45, #46), so the web app no longer writes those types by hand.

- `pyproject.toml`, `uv.lock`: `strata-python[db]>=0.2.7,<0.3`.
- `src/app/server/app.py`: the `extra` callable returns `AppNumbers` and is annotated so, so `/api/system` is `PythonAppTemplateSystemInfo` in the schema with `greetings` and `home_bytes`.
- `web/openapi.json`, `web/src/api.generated.ts`: regenerated; `Page.next`, `Page.total`, `Folder.free_bytes`/`total_bytes` and `SystemInfo.commit` are required (sent, possibly null).
- `web/src/api.ts`: `SystemStatus` is `Schema<'PythonAppTemplateSystemInfo'>`, no hand-written fields.
- `web/src/screens/LogScreen.tsx`: the `page.next ?? null` fill-in is gone.
- `web/src/mocks/handlers.ts`, `web/tests/unit/logic.test.ts`: mock pages send `total: null` as the server does; a folder fixture names its unread disk fields.

**Latest strata-python and strata-react, every dependency current, the template as the example app (branch `claude/project-thread-61o806`)**
Jonathan asked for the template to use the latest strata-python and strata-react, for every other dependency to be at its latest, and for it to adopt the working practices that make it a good starting point for new apps. That meant taking strata-python from PyPI rather than a git source, keeping the sample's greetings in a database through `strata_python.db`, typing the API end to end, and moving the web tooling onto leaflet-node's stack (Biome + oxlint). Correction: the earlier rule that the template ships no database is superseded; greetings now live in SQLite (or Postgres) and `data_dir` is gone.

- `pyproject.toml`, `uv.lock`: `strata-python[db]>=0.2.6,<0.3` from PyPI, dev group `strata-python[dev]` plus hypothesis and diff-cover; lock upgraded; `[tool.strata-db]`; pytest `--import-mode=importlib` so both suites run together.
- `.github/dependabot.yml`: grouped uv, npm and Actions updates. `.github/workflows/upgrade-strata-python.yml`: removed (Dependabot does it).
- `src/app/strata-db.toml`, `src/app/models.py`, `src/app/db.py`, `src/app/migrations/`: **new**; the greetings table, its first revision, and where the records are (`STRATA_DB_URL`/`APP_DATABASE_URL`, else `~/.app/app.db`).
- `src/app/settings.py`: `greeting` and `style` (`choices`); `data_dir` removed.
- `src/app/greet.py`: `ApiModel` contracts (`Greeting`, `Sent`, `Cleared`), database reads and writes, a cursor-paged `Page[Sent]`; times read back from Postgres answered in UTC.
- `src/app/system.py`: the app's own numbers on the shared `/api/system`.
- `src/app/server/app.py`: `base_app(commit=)`, `add_error_handlers`, `add_database`, `add_system`; typed routes. `src/app/server/landing.html`: no data folder.
- `src/app/cli.py`: `hello --save` and `messages` through `db.session()`; `openapi [--check]`.
- `web/openapi.json`, `web/src/api.generated.ts`: **new**, generated (`uv run app openapi`, `npm run api-types`).
- `web/package.json`, `web/package-lock.json`: strata-react 1.3.3 and every dependency at its latest (React Router 8, MSW 3, Vitest 5, Storybook 10.6, Playwright 1.65.1); the TypeScript 6/7 split; `lint`, `format`, `api-types`, `api-types:check`. `web/biome.json`, `web/.oxlintrc.json`: **new**.
- `web/src/api.ts`, `web/src/main.tsx`, `web/src/screens/*`, `web/src/mocks/*`: `createTypedApi`, `appBase()`, `ButtonLink`, `useAsyncAction` field errors, `ChoiceGroup`, the system page from `/api/system`; mocks answer the new shapes (new `systemUnread` state).
- `web/stories/`, `web/tests/`, `web/strata-visual.config.ts`: React Aria roles, `expectOneFilledButton`, new disk-unread story; the selected state presses Space on the row checkboxes.
- `web/tests/visual/baselines/`: all 78 rewritten (React Aria controls, lucide 1.78, Chromium 159, the new system and settings screens).
- `tests/`: the plugin's `db_session`/`db_env`/`live_app` and `strata_python.testing` (`run_cli`, `run_module`, `assert_openapi_current`, the standard database tests) replace the app's own helpers; `tests/utils/fakes.py` removed.
- `.github/workflows/unit.yml`: `strata-db check`, `strata-public-check` on the tree and wheel, unit tests on Postgres, web lint and generated-types check. `update-visual-baselines.yml`: checkout v7.
- `README.md`, `AGENTS.md`, `docs/*`, `deploy/app.service`, `tests/**/README.md`, `web/tests/README.md`: describe the database, the typed API and the new commands; `APP_DATA` and `withBase()` references removed.

## 2026-11-09

**Regenerate visual baselines on the CI runner (branch `claude/project-thread-iw7199`)**
Jonathan wants every dependency kept current, including Dependabot's playwright and lucide-react bumps. Those change the Chromium or the icons behind every screenshot, and a laptop cannot reproduce the CI Chromium, so the baselines are now written by a manual workflow.

- `.github/workflows/update-visual-baselines.yml`: **new**; manual run on a chosen branch: `test:visual:update`, then `test:visual` to prove stability, then commits `web/tests/visual/baselines` to that branch.
- `AGENTS.md`: CI section mentions it.

**Move onto the strata-python library (branch `claude/project-thread-iw7199`)**
Jonathan asked for the shared server code to live in a `strata-python` project (like strata-react) so the template stops duplicating it, and for apps to track its latest. This replaces the template's own copies; behaviour is unchanged except where noted.

- `pyproject.toml`, `uv.lock`: depend on `strata-python` as a git source tracking `main` (the lock pins the commit); pytest options `strata_env_prefix`/`strata_tuning_vars` configure the library's plugin.
- `src/app/oslib.py`, `scripts/check.py`, `tests/utils/http_server.py`, `tests/unit/test_oslib.py`, `tests/unit/test_http_server.py`: **removed**, now `strata_python.oslib`, `strata-check` and the plugin's `http_server` fixture (the library tests them, with real processes and sockets).
- `src/app/settings.py`: declares the two settings with `strata_python.settings.Settings`; same files and `APP_*` variables. Corrections: a bad `data_dir` or blank greeting now raises ValueError from `save` (the API answers 400, as it did for a relative path), `~` in `data_dir` is expanded when saved, and a bad stored or environment value falls back to the default instead of crashing.
- `src/app/server/app.py`, `src/app/cli.py`: health, settings and page routes, `serve`, `doctor` and `set` come from the library; the app keeps its own routes and `hello`/`messages`.
- `tests/conftest.py`: hermetic environment, no-network guard and `http_server` fixture removed (plugin). The `fake_*` fixtures stay as last resorts.
- `scripts/check`, `.github/workflows/unit.yml`: run `strata-check`. `.github/workflows/upgrade-strata-python.yml` **new**: weekly lock upgrade that runs the gate and opens a PR.
- `AGENTS.md`, `README.md`: describe the library, the tracking-main rule and the upgrade workflow.

**Testing policy: real code over mocks (branch `claude/project-thread-iw7199`)**
Asked to steer tests away from mocks towards real HTTP, embedded databases and installed tools, and to make skipping deliberate.

- `AGENTS.md`: **new** Testing policy section (real by default; mocks only for true externals in quick many-case unit tests; install ffmpeg and the like instead of mocking; no silent skips, a skip is a marker with a reason and a switch; machine-heavy tests are marked and run where the machine is).
- `tests/utils/http_server.py`, `tests/unit/test_http_server.py`: **new**. A real loopback HTTP server scripted per test (`http_server` fixture in `tests/conftest.py`); a request no route answers fails the test at teardown.
- `tests/utils/fakes.py`: docstring marks the doubles as a last resort. `tests/README.md`: layout notes point to the policy.
- `pyproject.toml`: ruff `TID` rules selected, `pytest.importorskip` banned with the reason.

**AGENTS.md reorganised as the basis for apps made from the template (branch `claude/project-thread-iw7199`)**
Asked to make the agent instructions suitable as the starting point for future apps, and to point database work at the shared database project.

- `AGENTS.md`: regrouped into rules for every change (run `scripts/check`, changelog and docs in the same commit, comment the why, no secrets or machine-specific details, strict types, tests, report what was run), layout, Python tooling, tests, web, CI and a closing checklist. Says which parts to keep unchanged in a derived app. Content of the earlier bullets is kept.
- `AGENTS.md`: **new** Database section. Apps use [jburnhams/database](https://github.com/jburnhams/database) (one shared database, one schema per app, models and migrations in the app repo, `dbtool check` in CI, never one database per app) and link its adoption guide rather than repeating it.

**Generic deployment notes and a systemd unit example (branch `claude/project-thread-iw7199`)**
A Docker image was dropped from the plan because apps are not deployed that way. These files are deliberately free of machine-specific details.

- `deploy/app.service`: **new**. Example systemd user unit running `uv run --locked --no-dev app serve`.
- `docs/deploying.md`: **new**. Build, install, run, reverse-proxy and how to keep a service file in step with the repo.
- `AGENTS.md`: points to them; the stale `setup_env` mention is gone (corrects the earlier line left behind by the uv change).

**Move the Python side to uv, typed strict, one gate (branch `claude/project-thread-iw7199`)**
Asked for an evaluation of this template against current best practice; the tooling gaps it found are closed here. Behaviour of the app is unchanged.

- `pyproject.toml`: now a real project (`[project]`, hatchling build, `app` console script, `[dependency-groups] dev`), with `--strict-markers --strict-config` for pytest, ruff rules `E,F,I,B,UP,SIM,RUF,C4,PT,S` at line length 120, and pyright strict.
- `uv.lock`, `.python-version`: **new**. Builds are reproducible; CI installs with `uv sync --locked`.
- `requirements.txt`, `requirements-test.txt`, `scripts/setup_env.sh`, `scripts/setup_env.ps1`: **removed**; `uv sync` replaces them. `app` and `app.cmd` stay as thin wrappers over `uv run app`.
- `scripts/check`, `scripts/check.py`: **new**. The one gate (lockfile, ruff lint and format, pyright, ty, unit tests with coverage) for git hooks, agents and CI.
- `src/app/`: fully annotated; `__version__` now reads the package metadata. `oslib.py` relaxes pyright for that one file because its Windows branches use APIs the Linux stubs lack. Formatting is `ruff format` (separate commit, no behaviour change).
- `tests/`: new `test_version.py` and a partial-settings test (coverage is 100% again); a few asserts split for ruff's PT018.
- `.github/workflows/unit.yml`, `integration.yml`: uv with cache; lint, format and types run once on Linux 3.13; weekly `uv audit`. `.github/dependabot.yml`: **new** (uv, npm, actions).
- README, AGENTS.md, test READMEs, docs: commands updated to uv and `scripts/check`.
- Not done yet: Dockerfile and systemd unit, copier conversion, release workflow (next phases).
