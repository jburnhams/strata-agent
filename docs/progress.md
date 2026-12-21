# Progress log

## 2026-12-20: Pipeline observation and unactivated PR-stable review cohorts

Jonathan asked for the reviewed design realignment, not an orchestration rewrite. The implementation preserves the direct review/pass/large-worker/post pipeline and existing model, tool, large-PR and completion-gate behavior. Pipeline inspection now exposes a versioned observation of deterministic and agent stage attempts, including skips, failures and interruption; legacy runs without observation remain explicitly incomplete rather than receiving invented model turns. Archive export validates the same contract.

Ordinary review settings now allow the existing `normal` and `extended` profiles to be assigned by exact integer weights, keyed by repository and PR number in their own namespace. The default is deterministic normal; no repository, live percentage or spending ceiling was enabled. Configuration is frozen before checkout/model work, then applied to that first execution and inherited across retries and automatic follow-ups. One review-data reservation survives each attempt's crash and service-failure paths, stays unsettled after a failed post, and settles monotonically on terminal success without invented starts or zero-cost model calls. The `--sampled --json` report weights real primary traffic only and leaves unadjudicated quality and unavailable uncertainty explicit. Tests use loopback git/GitHub and scripted model clients; no paid review or synthetic replay experiment was run.

Final pre-publication review found and corrected two first-execution compatibility issues: a newly weighted extended assignment now runs both frozen passes from its first execution, while a customized normal-only production runtime retains its established passes, comment limits, split threshold and explicit model selector by remaining a custom legacy observation. Four scripted turns in the extended regression are two actual review passes plus their structured completion turns, not four review executions. Ordinary runtimes with default normal settings remain deterministic normal; no enabled live cohort or measured review-quality result was added.
## 2026-12-21: The repeated SVG comparison is mixed, concentrated in the hard briefs

Following the one-brief smoke below, the shipped comparison ran on **all 30 public corpus briefs, twice, on both arms** (`svg:direct_xml,author_svg`, 120 planned roots), at revision `e2a4f16`, experiment `authoring-corpus-parity-20261221`. The alternating command used `--runs 2 --parallel 2 --max-turns 20` with the existing model settings and input/cost caps. Both arms received the same public brief and prompt, the same bundled Instrument Sans bytes, the configured free author `free:muse-ember-1.1-api`, and the separate free reviewing judge and fidelity scorer `free:nemotron-3.5-super-vl-free-opencode`. The run store was isolated from the ordinary user history. Charged cost was $0; list cost and tokens below are whole authoring trees, excluding scorers.

| arm | met / planned | mean fidelity | median fidelity | universal quality | author turns | judge verdicts | tree tokens | tree steps | list cost/run | tree seconds |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `svg:direct_xml` | 53/60 (88%) | 0.8174 | 0.8633 | 0.9372 | 6.917 | 0.983 | 104,438 | 10.9 | $0.011668 | 304.1 |
| `author_svg` | 59/60 (98%) | 0.8505 | 0.8469 | 0.8182 | 4.900 | 1.117 | 90,646 | 9.7 | $0.011658 | 294.7 |

The two arms received matching actual brief/model/font resources and budgets, checked from their stored run specifications. `met` is completion with no code problems, not a quality score. Strict fidelity includes **every planned case**: a stored scorer result, or zero when no valid drawing existed.

| tier (planned pairs) | legacy met | shared met | legacy mean fidelity | shared mean fidelity | paired shared - legacy |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 (12) | 12/12 | 12/12 | 0.9244 | 0.9066 | -0.0178 |
| 2 (12) | 11/12 | 12/12 | 0.9236 | 0.9082 | -0.0154 |
| 3 (12) | 12/12 | 11/12 | 0.8573 | 0.8361 | -0.0212 |
| 4 (12) | 11/12 | 12/12 | 0.7854 | 0.8237 | +0.0383 |
| 5 (12) | 7/12 | 12/12 | 0.5964 | 0.7781 | +0.1817 |

Across all 60 pairs, the mean fidelity difference was **+0.0331 shared**, median **-0.0083**; **14 pairs favor shared by at least 0.05 and 18 favor legacy**. A descriptive 10,000-draw cluster bootstrap, resampling each brief's two repeats together (seed 20261221), put the mean difference's central 95% at **-0.0236 to +0.1054**. That is an exploratory uncertainty summary, not a pre-registered significance test or a general winner. Tiers 1-3 slightly favor legacy fidelity; the major completion and fidelity differences are on the hard tiers, especially tier 5. Seconds mainly expose the free service's queues; token/step changes cannot be attributed to list-cost or wall-clock savings.

Four legacy runs (one frog life cycle, one eye-focusing, and both ocean food-web attempts) ended with no valid SVG and are counted as zero fidelity rather than removed. Their summaries record malformed whole-document SVG submissions; they do not retain raw completion bytes, so this does not establish an XML-parser bug or why the model lost the document root. Two more legacy runs exhausted their turn budget with an unapproved fallback. One legacy number-line run blocked after repeated judge timeouts, while one shared heart run blocked when its reviewing judge stopped without an ending tool call. Neither blocked record is relabelled a repeated-complaint stall: `stalled` remained empty. They stay in the measured cohort and are not silently counted as successes.

**Evaluator findings.** Eleven rows initially had no fetched fidelity score. One re-read scored on the first unscored repair; ten more were refused before a new scorer call because a `diagram.fidelity` child inherited its already-spent parent tree's 20-turn budget. Scoring now creates a separately budgeted evaluation linked through the run's `scored_run_id` context, with backward lookup for old scorer children. The authoring turn/input/cost budgets remain unchanged; the scorer has its own one-turn/$0.50 maximum per attempt. All ten missing scores were then recovered with the same configured free scorer—no overridden, synthesized or zeroed score. Failed first scoring attempts remain visible. The fixed lookup also handles legacy child-lineage scores, and a foreground spent-budget regression proves the scorer gets exactly one usable call rather than unrestricted retries.

The first long command ended at its four-hour tool limit and was resumed from persisted runs; its eventual full report read 120 planned roots. A read-only independent protocol review identified that repeat identity was encoded only in memory, not the run record. The returned root cohort was therefore frozen and checked directly. Raw ordinal reconstruction swaps repeat labels for two shared plate-boundary roots. The retained returned-root pairing derives from the call-result manifest; exact repeat provenance for those labels is **not asserted**, although arm/tier aggregate fidelity does not change when repeat labels within one brief are permuted. New roots now record both the planned repeat and the individual launch attempt, including a pending attempt that was interrupted; resumption counts them and report readback selects one terminal attempt per repeat, with ordinal compatibility for older roots. This is an experimental bookkeeping correction, not a change to either measured author or judge configuration.

Both whole-cohort readback and focused replay of a failed legacy run, its matched shared run, and the two plate-boundary roots showed no additional model runs, turns or tokens. Configured model aliases are not frozen provider weights, streams are stochastic, repeat pairing after the old resume had the limitation above, and no blind human-quality panel was run. The SVG prompt/tool surfaces and reviewing lifecycle also changed together; this experiment cannot attribute a quality effect to lifecycle consolidation alone. It supports tighter follow-up on hard-brief authoring failures and repeated hard-tier comparisons—not retirement of the legacy path. The private store, root manifest, command/report outputs, per-pair deltas and scorer-outcome snapshots remain private evaluation artifacts; the tables and limitations here are the durable public record.

## 2026-12-20: Legacy and shared SVG authoring both meet one smoke brief

Following the authoring migration, `diagram-arms` ran its new `author_svg` arm against the existing `svg:direct_xml` arm on `docs/diagram-briefs/hen-and-barn.json`, one run per arm, experiment `authoring-parity-smoke`. The two runs alternated and ran concurrently (`--parallel 2`) with a 20-turn cap and an isolated throwaway SQLite/artifact home, not the ordinary run history. Neither charged anything: the author was the configured `free:muse-ember-1.1-api`; judge and strict fidelity scorer were `free:nemotron-3.5-super-vl-free-opencode`.

| arm | status / met | code problems | fidelity | universal quality | author turns | judge verdicts | tree tokens | tree steps | tool calls | list cost | tree seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `svg:direct_xml` | done, 1/1 | 0 | 0.8700 | 1.00 | 3 | 1 | 20,152 | 4 | 5 | $0.002964 | 59.6 |
| `author_svg` | done, 1/1 | 0 | 0.8467 | 1.00 | 3 | 1 | 26,103 | 5 | 6 | $0.003422 | 63.4 |

The two SVG/render results were read back from their stored records and inspected: both are valid but different drawings. The smoke establishes that a real paired run and model-free authoring-result readback work. It does **not** establish general parity or a winner: this is one easy brief, one run per arm on a free, queued model service, with a different SVG prompt/tool surface as well as a different lifecycle. Seconds are not attributed to the lifecycle; tokens, steps and list cost are observations for this run, not estimated effects. Fidelity is the model scorer's result, not blind human judging. No legacy entry point retires on this evidence. The raw `rows.json` and throwaway run store are retained with the owner's private evaluation artifacts; the command above and table are the durable public record. A larger repeated corpus comparison is still required.

## 2026-12-18: Grouping problem reports by what they say (embeddings work; two levels needed)

Asked for (owner): see whether embeddings cluster the retrospective findings well, using the strata-models embedding role, and if so make it automatic. Data: the 405 problem reports on the live store (248 blockers, 113 impairments, 44 notes, all still open; 148 filed on 15 Dec alone) and 10 learning candidates.

**Method.** bge-m3 (`text-embed`, 1024 numbers, one call of about two minutes the first time because the model loads) of `subject kind: name. problem. Expected: expected`. Average-link agglomeration over cosine distance, cut at similarity 0.8 / 0.85 / 0.9: 92 / 155 / 254 groups (59 / 111 / 195 of them single reports). Read by hand at 0.85, the large groups were each one issue; at 0.8 a 179-report group mixed several. A greedy "nearest centre" assignment (the obvious way to do it as reports arrive) agreed with average-link at an adjusted Rand index of only 0.3 and changed with the order of arrival, so the grouping is **recomputed from the vectors each time** and identity is kept by member overlap instead.

**What it shows.** About 150 of the 405 reports are one bug (a model with no chat role assigned to `diagram.specialist`), 22 are the `Complete` / `judge` gate refusing an approved drawing, 16 to 19 are a palette with no green for a green gallbladder, about 30 are the label check refusing the atomic numbers and symbols in the periodic-table brief, 8 are the round reviewer's read-only tools unable to repair a kind spec, 4 are `Solve` failing on a batch-API schema. The rest are mostly single reports.

**The first level over-splits.** The no-chat-role bug came out as about 15 groups (reports name different models and pictures). Naming each group with Haiku (47 groups, about 45 s) and embedding the *titles and summaries* put them together: at 0.75 / 0.8 / 0.85 / 0.9 the 47 named groups fall to 17 / 24 / 33 / 43; at 0.8 one issue holds 13 groups and 169 reports, and the label-check groups fall to two. 0.8 is the default (`cluster_merge_similarity`); a group of two reports can still be an issue of its own. On the 405 reports the whole result is 155 groups, 44 named, about 9 issues with five or more reports.

**Cost.** Embedding is free (local, low priority). Naming is one Haiku call per ten groups, a few cents for the backlog, and only for groups of two or more that are new or have grown to 1.5 times the size their title was written for. Not run on the live store yet: the migration comes with the deploy, then `strata-agent clusters refresh` once.

## 2026-12-16: What the reviewer does in a Python sandbox, and the tools that came from it (ReviewBench, no recall gain)

Asked for (owner): see whether a Python sandbox helps a review, see what the reviewer uses it for, and give it tools for what it keeps building, so the tools do the work. Setup: 57 ReviewBench PRs (six languages), one run per PR per arm, reviewer and judge Muse Ember, the judge unmodified; run from frozen worktrees of the code under test; judge noise between identical runs is about 2 recall points. The sandbox (`run_python`, `review/codetools.py`) is for **reading and analysing source with code only**: no processes, no network, no writes, no project build or tests; review roles still have no shell.

**Engines** (same tools and prompt, 57 PRs). Monty: recall 39.6 % and 28 % of calls errored; eryx (full CPython in WebAssembly): 39.5 % and 13 %; QuickJS (JavaScript): 38.2 % and 22 %, and used least. With the tool docs as a function and the batch tools merged: eryx recall 38.4 %, precision 90.3 %, $0.0124, 8 % errors; Monty recall 35.5 %, $0.0135, 25 % errors. eryx is the better engine; none of them raised recall over no sandbox.

**Baselines on the same code** (no sandbox): plain tools 40.6 % recall, 94.4 % precision, 13.9 turns, $0.0137; with `reads`/`patterns` batch arguments 38.4 %, 13.0 turns, $0.0132; with batch and `ListFiles pattern` 39.6 %, 91.9 %, 12.0 turns, $0.0123 (the code live on 2026-12-16). All within the judge noise on recall; turns and cost fell 14 % and 10 % (cache hit rate was 93 to 95 % on these; an older 60 % baseline is not comparable). Batch use: `reads` on about 70 % of `ReadFile` calls, `patterns` on about 55 % of `Grep` calls, `pattern` on 20 of 96 `ListFiles` calls. Batch, glob and eryx together: recall 38.9 %, precision 89.5 %, 14.1 turns, $0.0139 (295 sandbox calls on 40 of 57 PRs).

**What the sandbox was used for.** In the earlier screens: about 30 % of 897 cells walked the whole tree (`rglob`, `os.walk`, `glob`), the reason for `ListFiles pattern`; 14 % of 1,711 cells reached for git (base versions, history, blame, `.git` objects), 18 % tested a regex and 27 % replayed logic; most cells batched 3 to 6 `grep` or `read_file` calls (the reason for `reads` and `patterns`); about 5 of 69 cells in the first screen were scratch notes (fixed by telling the model that plain text stays visible). In the last run, with all the tools below and eryx (197 cells): 81 % read raw files with `open()` (26 % three or more files in one cell, 7 % defined their own `show(path, a, b)` helper), about 15 % checked names defined in some files against uses in others, 14 % tallied across files, 7 % extracted multi-line blocks with a regex, 6 % did width or number arithmetic, 4 % checked JSON or TOML invariants, 4 % asked for the docs, 2 % checked a snippet, and 10 % tried to import or run the project or call a subprocess (refused).

**Tools built from it** (strata-agent #126, #127, #130, #132, #134, none an arm): `reads`/`patterns` batches; `ListFiles pattern` (glob, `**`); `History` (commits, blame, a commit's diff, message search, pickaxe by added or removed text, `scope: base`); `ReadFile` `lines`, `match`, `at`, then `from`/`to` (a block between two patterns), `raw`, and globs in `path`/`paths`; `Grep` `glob`/`exclude`, `ignore_case`, `word`, `output` (lines, files, count), `only_matching`, `multiline`, `before`/`after`, `at`, PCRE with a POSIX fallback. Result with the new tools (#132): no sandbox 37.4 % recall, 89.7 % precision, 11.6 turns, $0.0122; eryx 37.0 %, 90.1 %, 14.1 turns, $0.0129; both about two points under the 2026-12-15 baseline, inside the judge noise. In the no-sandbox run `History` was called 53 times (show a commit 24, log 18, search or pickaxe 10, blame 1), `Grep output` 50, `at` on `Grep` 13 and on `ReadFile` 8; with the sandbox on, sandbox calls fell from 295 to 197 and cells that touched git from 43 to 22. What eryx was still used for (197 cells): raw `open()` reads, cross-file checks and tallies, config invariants.

**Decisions** (owner): the sandbox gives no recall, so it stays off in every profile; a share of reviews can get it (and any other tool) to keep watching what the reviewer reaches for: `review_tool_shares` (`History=50,run_python=10`), drawn once per pull request and tool, recorded as `tool_draws` in the run context (strata-agent #135, #136). Model policy: the real harness runs on the `small` group, evals on free models only (#137).

**Not done**: a cross-reference mode ("defined but not used") is left to see in the sandbox first; the free-group second pass with `ReportFindings` is not started; a recurrence check of `History`, `at` and glob reads in live transcripts needs the tools deployed.

## 2026-12-13: Mid-size pull requests can be split between reviewers (built, not used by any profile)

Asked for (owner): switch from two passes to the split at about 18,000 characters of diff on small pull requests. `review_split_chars` (0 off) does it. Decision (owner, 2026-12-13, on the numbers below): `extended` stays two passes, so the setting is built and off in every profile. On 57 small and 54 held-out ReviewBench PRs the rule matched two passes on recall (+0.9 and +0.7 points, not significant) with a quarter to a third more turns (33 % on the 57, 28 % on the held-out set) and, on the held-out set only, +4.1 points of precision (`docs/review-prompt-changes.md`). Found on the way: a failed group reviewer or second pass was tolerated, so a review could post with part of the diff unread; fixed in #108.

## 2026-12-13: An outage no longer costs a review part of its diff silently

Found while building the 18k split: during an Ember outage about half the first-round benchmark reviews (22 of 39, 19 of 39 and 8 of 33 in three runs) lost a group reviewer or the second pass and still finished, because a tolerated stage's failure was only recorded. Live large-PR reviews could do the same (the merge failed only when no group finished). A run that fails on the model service (`failure_kind` `infra_failure`) now stops the pipeline whatever `tolerate` says, so it is carried on from the failed reviewer's conversation (up to `MAX_RESUMES`) and then asked again by the poller. Blocked, out-of-turns and gave-up endings are unchanged: their findings are still kept. Earlier ReviewBench numbers: the two-pass 57-PR run had no missing second pass (checked); the large-PR split runs logged no per-stage record, so they could not be checked.

## 2026-12-11: Large pull requests are reviewed, split between reviewers

Asked for (owner, 2026-12-11): put the best approach for large pull requests live, as they were being skipped and so got no review. Pull requests over 1,500 changed lines or 40 files are now split into groups of about 60,000 characters of diff (position order, at most 8), a reviewer reads each group in pages, the findings are pooled and up to `review_large_max_comments` (default none: all of them) are posted. `review_large` turns it off. The measurements and the reasons for the position split and the limit are in `docs/review-prompt-changes.md`, "Large pull requests"; how it works is in `docs/review.md`. Decisions made without being asked, to be changed if wrong: no comment limit on a large pull request (the owner's choice; `review_large_max_comments` sets one), the extra passes do not apply to a large pull request (not measured there), a follow-up over the limits is a whole review (its earlier threads are not reconciled). Not done: the roles (a whole-pull-request reviewer, the lens grid) and the split below the gate, still being measured.

## 2026-12-11: Comment limit 15, and a normal and an extended profile

Decision (owner, 2026-12-11): normal is one pass and at most 15 comments; extended is two pooled passes and no limit, used for the benchmark only for now. The measurements behind the limit are in `docs/review-prompt-changes.md`, "Comment limit". Not measured yet for small pull requests: the recall of two passes with the limit removed (replays are being judged).

## 2026-12-10: Independent passes raise recall; a second look at the first pass's own findings does not (ReviewBench)

Hypotheses from agent-design (`HYP-REVIEW-REPEATED-DISCOVERY`, `COVERAGE-PROMPT`, `SYMBOL-REFERENCES`, `BASE-READ`) measured on the 57-pull-request, six-language set, one run each, Muse Ember 1.1 as reviewer and judge, paired by pull request, judge code unmodified; baseline is main (prompt v6) at 41.6 % recall and 92.7 % precision, and the same configuration run twice differs by -1.3 points of recall (t -0.6).

- **Repeated discovery.** Three independent passes pooled: recall +6.3 points (t +2.2), precision -3.3 (t -1.3), $0.071 per review against $0.026 (list price). Two passes run on their own: recall +8.1 points (t +2.2), precision -0.7 (t -0.4), $0.051 per review (1.95 times), 27 turns; the first two passes of the three-pass run re-pooled: +6.3 points (t +2.5), precision +0.1; the third pass added no recall. So `review_passes` exists as a setting (default 1; 2 recommended where the extra cost is acceptable).
- **Not adopted** (all within the noise floor of the baseline): a second look naming the changed files the first pass never opened (+2.9, t +1.0, 1.8 times the cost) or asking again generically (+3.9, t +1.5, 2.1 times); a `References` tool (+1.7, t +0.6, no cost change); a `BaseRead` tool (-0.1, t -0.0).
- `AgentStage.skip` and `AgentStage.tolerate` (pipelines.py): a stage can decide from the state that it has nothing to do, and a run that ends other than `done` is recorded as that stage's outcome without stopping the pipeline. The extra passes use both.

## 2026-12-09: Which tool and context changes help the review agent (ReviewBench)

Same method as the entry below (Ember reviewer and judge, composite score, dev/test/fresh sets). Per-run numbers are in the owner's results repository. Where the tokens go: a review makes about 12 turns and 34 tool calls; `ReadFile` is 82 % of tool-result text; 29 % of the lines it returned were already in the diff or read earlier in the run; 0.6 % of tool calls fail (nearly all a guessed path). Tried, 3 dev PRs x 4 runs each unless noted (baseline 0.333): diff context 5 to 25 lines 0.316 (no fewer turns, bigger requests); adding `Definition`/`Outline`/grep context and a "read less" paragraph 0.407 (recall up, but the model made about one `Outline` and 0.4 `Definition` call a run, and turns rose to 16); lenient inputs and lists 0.327 (no change); plus a 150-line default read window 0.391, which won on the full dev set (0.481 vs 0.430), lost on the held-out test (0.389 vs 0.403) and on 25 fresh PRs (0.457 vs 0.491); first read of a long file answers with its outline 0.299; reads return only unseen lines 0.297. Wider scope (performance, accessibility, API consistency findings, "v4" of that experiment) scored 0.384 on the 3-PR screen against 0.333 and 0.437 against 0.430 on the full dev set: nothing. On 57 PRs in six languages (one run each, paired; per-run numbers in the results repository) the adopted change is the one with `Definition`, `Outline`, grep context and the "Reading" paragraph: turns 14.8 to 12.8, cost per review -16 %, requests -11 %, recall 41.6 % both; the 150-line window, wider scope and lenient tools alone are not better than baseline.

## 2026-12-09: Improving the review agent on ReviewBench

Measured with ReviewBench (judge and scoring code unmodified), reviewer and judge calls through strata-models. Composite score = F1 of grounded macro precision and recall x (0.75 + 0.25 E); E is the weighted mean of cost per PR (10), turns (6), mean input tokens per request (4) and cache-read share (5), each of the first three as 1/(1+x/ref) with refs $0.02, 8 turns, 20k tokens. Runs, scripts and the per-run table are in the owner's results repository; numbers here are copied from it. Test set = ReviewBench's 25-PR test corpus (6 skipped by the size limit, so 19 reviewed); dev set = 25 other PRs of the full corpus (seeded sample), used to iterate so the test set stays held out. One run each unless stated; n is small, so differences under about 10 % of a score are inside the run-to-run noise (4 repeats of 3 dev PRs: score 0.258 +/- 0.083 before, 0.333 +/- 0.051 after).

- **Prompt cache.** strata-models marked `cache_control` on the system prompt and the last tool but not on the conversation, so a tool loop paid full price for its growing history: Haiku 5.5 reviews read 3,443,641 of 77,216,309 input tokens from cache (4.5 %, 224 runs). One breakpoint on the last block of the last message (strata-models #294) took a 19-PR Haiku run to 82 % cache reads and $0.0161 per PR from $0.0238 (-32 %). Recall moved 14.3 % to 12.9 %, which is within noise.
- **Prompt v3** (`review/envelope.py`): also asks for missing declarations, reliability gaps, false docs, maintainability and test gaps (as `minor`), a pass over every changed file, and batched reads aiming for about 12 turns. Muse Ember 1.1 as reviewer and judge: dev set (24 PRs) score 0.351 to 0.430 (recall 26.2 % to 33.8 %, precision 93.7 % to 94.6 %, turns 18.7 to 13.6); test set (19 PRs) 0.332 to 0.403 (recall 24.5 % to 30.9 %, precision 91.2 % to 90.6 %, turns 18.1 to 11.2, cost per PR $0.026 to $0.018 at list price). Scope and turn wording changed together, so the effect on recall and on turns cannot be separated.
- **Providers that cache by themselves.** The same review runs on Muse Ember 1.1 (no explicit breakpoint) read 70 % of input tokens from cache (test set, 19 PRs, before the prompt change).
- **Judge.** Muse Ember agreed with Haiku on 44 of 46 baseline findings; scores are only compared within one judge. The benchmark's known issues are about three quarters `low` severity, so it rewards small real findings that a product may not want posted.
- **Platform.** One job per model at a time in strata-models meant every Ember, Claude and Gemini call was serial across all apps (#296); a long call cut by a restart was not retried because the client read a slow failure as a timeout (#55).

## 2026-12-09: A lease, not a row lock, across the model call

- With the live Postgres database a review died with `terminating connection due to idle-in-transaction timeout`: a synchronous step held its transaction (and the row lock that gave it exclusive ownership of the run) for the whole model call, minutes with a slow model, and strata-python's pool ends a session idle in a transaction after 120 s.
- A plain commit before the call (the first fix, #50, closed) lost the exclusivity: the engine's claim was the lock. The step now commits its checkpoint with a **lease** (`runs.lease_token`, `lease_until`, 2400 s: longer than the longest review model call) and calls the model with no transaction open. A driver that finds a live lease yields (`RunClaimLost`); one that finds it lapsed (the first driver was killed) takes the step over by clearing the token and repeating the call from the saved checkpoint, which the worker tick does for `running` runs with a lapsed lease; a driver that comes back after losing its lease finds its token gone and drops its answer. Saving the state with the lease keeps event sequence numbers unique across a takeover. Only the synchronous (`high` priority) call uses it; batch calls park the run (`waiting_llm`) as before.

## 2026-12-06: Reviewing GitHub pull requests

- Built the review pipeline of agent-design for GitHub (`docs/review.md`). The design already had the pipeline (`spec/review.md`, `forge.review`, `pr-review.trigger.json`) but for Bitbucket and with no `Bash`; what was new here is the GitHub client, the exact-SHA checkout, the tools over it, polling as the trigger, and the post stage with the outbound text check.
- Decision (the owner): reviews are posted from the first version, and the back-test on merged PRs with existing reviews runs alongside, not before. Posting is therefore guarded by what the design asks of a hands-off reviewer: one `COMMENT` review per head, repeats and low-confidence findings held back, nothing posted when the head moved, outbound text rewritten, and a disclosure line.
- Found while testing against github.com: a fetch with `GIT_CONFIG_GLOBAL` set to the null device fails (`could not read Username`) because it drops the proxy and credential setup git needs; the checkout keeps the caller's git config (strata-python `gitrepo`).
- GitHub's `line` is null for a comment on a merged PR, so repeat detection falls back to `original_line`.
- Open: the back-test (golden set from merged PRs: 201 of the first 400 merged PRs across strata-agent, strata-python, strata-models and strata-react have inline review comments), the second-model validator, a sandbox for `RunCheck`.
## 2026-12-05: Vectorisation approval edge

- The gallery opens a review after a successful candidate run. The reply binds to the SVG digest, advances the pipeline once on approval, and blocks it on rejection, expiry, or replacement. The existing single-owner app access supplies the reply principal.
- The worker can recover a terminal run whose candidate review was interrupted before commit.

## 2026-12-04: Shared budget ledger

- A run's hard budgets now apply to the whole tree: `engine.ledger_reason` checks the run's own totals against its own budgets, and the tree's totals (the run plus every child, summed by `_tree_usage`) against the root's budgets.
- Admission points: before each model request, before each tool starts (ending tools excepted, so a budget-stopped run can still finish), and before a sub-agent spawns. A refusal is a `budget_stop` event naming the budget and the point. Only the model request checks turns: a turn already admitted finishes its tool calls and spawns, so a turn cap cannot cancel work scheduled inside it. Tokens and spend are checked at all three points.
- Why the tree and not per-run copies: a child's spend was invisible to the run that started it, so a sub-agent could spend past the budget the parent was given.
- Not built yet: MCP `keel/charge` reporting, and the transcript's neutral note. Both are in `run-spec.md` §3.
- Source: agent-design FEAT-BUDGET-LEDGER and the 2026-11-16 decision on budget admission points.

## 2026-12-04: Tool snapshots for MCP tool lists

- Each run pins a digest of every MCP server's `tools/list` at its first attach (`worker._attach_mcp_tools`, `mcp_client.catalog_digest`). A later attach that sees a different digest fails the run with `MCP tool snapshot changed`, and the model is not called. The pin lives in the run's state, so it survives a restart and a parked batch.
- To accept a changed list for a refused run, run `strata-agent repin <run_id>` (`engine.repin_run`). It drops the run's pins and requeues it with its messages, so the next pass pins the current list.
- Why per run: a template-level pin would refuse every run after a legitimate server update with no record of which run agreed to what. Template and deployment pins are not built.
- Source: agent-design FEAT-TOOL-SNAPSHOTS and the 2026-10-23 decision on tool snapshots.

## 2026-12-02: Keel Core MCP tool client (`mcp_client.py`) and compact-vectorisation research supplement

- Added Keel Core's Streamable HTTP MCP tool client (`src/strataagent/mcp_client.py`, `RunSpec.mcp_servers`, wired into `worker.default_tools_for_run`) so `strata-agent` stays focused on platform features (engine, memory, feedback, artifacts, subagents) while agents call domain tools and specialist models hosted on external services (`strata-models`, etc.) over MCP.
- Saved the compact vectorisation models research supplement (`docs/compact-vectorisation-models.md`) to guide `strata-models` evals (`StarVector-1B`, `Deep Sketch Vectorization`, `SLD-Vectorization`, `SuperSVG`) alongside `arm_b`/`arm_g`.

## 2026-12-02: Live v8 hard trial on 4 real Punch & Judy wood engravings + `inspect_scene` `top_improvable_regions` & paging

- Ran live v8 trial (`claude-haiku-5-5-api`, `$0.01163` total, 4/4 `done`, 0 errors / 0 cache collapses) on 4 real 19th-century Punch & Judy wood engravings (`figures/115`, `118`, `121`, `122` at 512 px): Haiku batched 11 regions in one `propose_reconstructions(region_ids=[...])` call and lifted `engraving_121` (0.9370 → 0.9550 / 211s vs Potrace 0.9614 / 326s) and `engraving_122` (0.9267 → 0.9455 / 210s vs Potrace 0.9531 / 390s), while `engraving_118` (116 regions) exposed that `inspect_scene` only showed the top 25 by area without per-region IoU gaps.
- Upgraded `inspect_scene` in `vectorise/agent_harness.py` with per-region `current_local_iou` / `best_candidate_id` / `iou_gap`, scene-wide `top_improvable_regions` (ranked by `area_px * iou_gap`), and `sort_by` / `offset` / `limit` pagination.
- Live v8b before/after verification on the same 4 real Punch & Judy engravings (`claude-haiku-5-5-api`, 4/4 `done`, 0 errors / 0 cache collapses): Haiku immediately used `inspect_scene(sort_by="lowest_iou", limit=15)` and `top_improvable_regions` to batch-upgrade previously invisible regions (`r_028`, `r_035`, `r_045`, `r_088` on `engraving_118`), lifting `engraving_118` IoU **0.8949 → 0.9073** (+0.0124), lifting `engraving_115` **0.9880 → 0.9899** (-32% cost), cutting `engraving_121` from 5t → 3t (-46% cost), and improving overall mean IoU **0.9459 → 0.9496** while reducing total turns **16 → 13** (-19%) and total cost **`$0.01163` → `$0.01010`** (-13%).

## 2026-12-02: Keel Core `consecutive_tool_errors` monitor and `RunDetailScreen` subagent tree

- Implemented `agent-design/tools.md` §425 (`consecutive_tool_errors` monitor): tracks per-tool error streaks in `engine.py`, injects a `<system-reminder>` steer note at `consecutive_error_note_threshold` (default 3) without hard-stopping, resets on success, and records `monitor_notes` on `RunDigest`.
- Added `GET /api/runs/{run_id}/children` (`store.list_child_runs`), surfaced `Subagents` + `Monitor notes` in `RunDetailScreen`'s digest strip, and added the clickable `Subagents` table and `Parent run #N` navigation link in the `strata-react` UI.

## 2026-12-02: Lenient-batch & self-correcting errors across all harness tools (`propose_reconstructions`, `detect_hatching`, `split_region`, `rollback`)

- Documented the tool-semantics principle in `prompts/agent-design/tools.md` (`prompts#57`): lenient when intent is unambiguous (single-or-batch inputs, ordered overlapping batches), strict with resubmittable errors otherwise.
- Extended `propose_reconstructions`, `detect_hatching`, and `split_region` in `vectorise/agent_harness.py` to accept single `region_id` or batch `region_ids` (with aliases, `c_r_001` normalisation, atomic validation, and self-correcting errors) and added `Available versions:` hints to `rollback`.
- Live v6 6-fixture Haiku trial (`claude-haiku-5-5-api`, **6/6 `done`**, 24 total turns, **`$0.01095` total — 30% cheaper than the `$0.01563` Step 1 baseline**, **0 tool errors, 0 cache collapses, 0 problems reported**, mean IoU **0.9437**): Haiku used batch `propose_reconstructions(region_ids=[...])` on 4/6 fixtures and batch `apply_candidate(changes=[...])` on 2/6; `near_parallel` dropped from `budget_exhausted` / 7 turns / `$0.00423` → **`done` / 4 turns / `$0.00188` (-56% cost)**.

## 2026-12-02: Live v5 Haiku trial, final-turn prompt-cache fix, and lenient batch `apply_candidate`

- Live v5 Haiku trial (`claude-haiku-5-5-api`, `$0.00799` across `near_parallel`, `dots_and_specks`, `hatch_patch`, 0 tool errors, 0 problems reported) confirmed Problem #2 closed and caught two concrete issues: (1) `engine.py` mutated `tools.advertised_schemas(endings_only=True)` on the final-turn steer, causing a 2,158-token prompt-cache collapse on `near_parallel`; (2) `apply_candidate` only accepted one region per turn, exhausting the 6-turn budget when updating 4 strokes on `near_parallel`.
- Fixed `engine.py` to keep `tools=tools.advertised_schemas()` byte-identical on every turn (enforcing `endings_only` at tool execution time), and upgraded `apply_candidate` to accept either a single change or an ordered atomic `changes` batch (lenient when intent is unambiguous, strict with actionable self-correcting errors otherwise).
- Verified live on `near_parallel` (`claude-haiku-5-5-api`): Haiku batched all 4 region updates into a single `apply_candidate(changes=[...])` call and finished `done` in 6 turns (`$0.00326`, IoU `0.8981`, 0 errors, **0 cache collapses** — down from `budget_exhausted` / 7 turns / `$0.00423` / 1 cache collapse).

## 2026-12-01: `strata-python>=0.3.0` eval helpers, `vec_nodes` export, and harness `SpawnSubagent` wiring

- Upgraded `strata-agent` to `strata-python>=0.3.0` (`clients.models.put_eval_dataset` / `put_eval_spec` / `put_eval_outputs`) and included `"nodes"` (`complexity.segment_count`) in `vectorise/eval_export.py` so `vec_nodes` populates in `strata-models` reports.
- Wired `builtins.make_spawn_subagent_tool` (`max_depth=1`, read-only domain child tools so subagents can inspect scenes/residuals without mutating the parent's transactional scene) into `vectorise/agent_harness.py` and `worker.py`.

## 2026-12-01: Live 6-fixture Haiku trial + `strata-models` eval export verification, and `fitter:bezier` (closing Problem #2)

- Ran a live 6-fixture Haiku (`claude-haiku-5-5-api`) trial (`$0.01563` total) across the full starter corpus (`junction_cross` 0.9155 / 16 segs with rollback preserved, `near_parallel` 0.8981 / 13 segs, `hatch_patch` `budget_exhausted` 0.8915 / 105 segs, `circle_and_arc` 0.9612 / 18 segs, `dots_and_specks` 0.9263 / 16 segs, `nested_holes` 0.9924 / 16 segs) and verified `export_vectorise_eval` end-to-end against `strata-models`'s HTTP evals API (`vec_ink_f1 = 0.9996 [0.9989, 1.0000]`, `vec_ssim = 0.9634`, `vec_kb = 1.8385`, `failed = 0.00%`).
- Closed Problem #2 (`capability:propose_reconstructions` on curved strokes): added `"bezier"` `ComponentKind` in `scene.py` and least-squares skeleton-centerline `_fit_bezier` (`fitter:bezier`) in `fitters.py`. Under `arm_b` (`clean` policy), `near_parallel` now compiles to 4 pure `bezier` primitives (**IoU 0.828, 9 segments, 304 B gzip** vs. 13 segments / 695 B Potrace fallback) and `dots_and_specks` reaches 100% geometric primitives (curved stem recovered as `bezier`, 0 fallbacks).

## 2026-12-01: Live v4 memory-loop trial, `strata-models` HTTP eval bridge, and `SpawnSubagent` tool

- Live v4 trial (`claude-haiku-5-5-api` + `gemini-3.5-flash-lite-api`, `$0.00821` total across 6 runs, 0 errors / 0 cache collapses) confirmed promoted learnings cut turns and cost by 33–39% on `junction_cross` and `hatch_patch` across both models, and Haiku autonomously filed Problem #2 (`capability:propose_reconstructions`: no curved Bézier stroke fitter on `near_parallel`) + a `Retrospect` learning in the same run.
- Extended `strata-models` (`#200`: `PUT /api/evals/datasets/{name}` + `PUT /api/evals/{name}/outputs/{candidate}`) and `strata-python` (`#121`: `put_eval_dataset`/`put_eval_spec`/`put_eval_outputs`/`run_eval`/`get_eval`/`get_eval_report`) so any app can push datasets and recorded outputs into `strata-models` over HTTP.
- Added `strata-agent vectorise export-eval` (`vectorise/eval_export.py`) and the Keel Core `SpawnSubagent` built-in tool (`builtins.make_spawn_subagent_tool` + `RunDigest.subagents_spawned`).

## 2026-12-01: Live Haiku v3 trial, `Retrospect` light-model eval, promoted-learning injection, and `Learnings` / `RunDigest` UI

- Live Haiku v3 trial (`claude-haiku-5-5-api`, `$0.00579` total across 3 fixtures, 0 tool errors / 0 cache collapses):
  - `hatch_patch`: Problem #1 verified closed (Arm B opens with `fitter:hatch_field` at 0.838 / 30 segs; Haiku compared against Potrace and kept 0.962 / 126 segs because `fitter:hatch_field` missed the rounded outline corners; 0 problems filed).
  - `junction_cross`: caught a harness authority bug where Haiku tried `split_region` (+0.005 IoU for 3× segments) and deliberately called `rollback(1)`, but `finalize_run` silently saved `best_svg` (50 segs) instead of the rolled-back scene. Fixed `finalize_run` to respect `vs.current` on clean `done` completion, and calibrated `RunDigest.high_friction` to `rollbacks >= 2`.
  - `nested_holes`: 3 turns, `$0.00090`, IoU 0.9924 in 16 segments.
- Light-model `Retrospect` A/B eval (`claude-haiku-5-5-api` + `gemini-3.5-flash-lite-api`, 12 calls, `$0.00352`): `V0_current` scored **4/4** (2/2 signal capture, 2/2 routine skip), while adding `"ONLY if / skip"` caveats in either tool description or system prompt dropped signal recall to **0/2** on both models. Kept `V0_current` unchanged.
- Closed the Keel memory loop (`memory.md` §3c): added `RunSpec.inject_promoted_learnings` + `format_promoted_learnings()`, exposed `RunSummary.digest`, and built `LearningsScreen` + `RunDigest` UI badges/metrics using `strata-react` with updated visual baselines.

## 2026-12-01: Keel Core `Retrospect` (`memory.md` §3b) and distinct `budget_exhausted` status

- Implemented `memory.md` §8 Build Order #3: built-in `Retrospect` tool capturing structured evidence-backed candidate learnings (`category`, `subject`, `observation`, `implication`, `evidence`, `confidence`) into `learning_candidates` (`GET /api/learnings`, `/api/learnings/page`, `PATCH /api/learnings/{id}`, `strata-agent learnings`) with no automatic read path yet.
- Allowed `Retrospect` and `ReportProblem` during final-turn steer (`ToolSpec.allow_on_final_turn=True`), added `learnings_captured` to `RunDigest`, and separated `budget_exhausted` as its own terminal status distinct from `failed`.

## 2026-12-01: Closed agent-reported Problem #1 (`fitter:hatch_field` primitive)

- Live Haiku trial on `hatch_patch` used `detect_hatching` (`51.4°`, 21 lines, `10.98 px` spacing) and autonomously filed **Problem #1** (`capability:propose_reconstructions`: no hatch-field candidate offered).
- Added `"hatch"` `ComponentKind` in `scene.py` and `_fit_hatch` (`fitter:hatch_field`) in `fitters.py`: extracts the parallel hatch `<line>` cluster + traces only the non-hatch remainder mask (the outer border) into a compact pure-vector `<g>`.
- On `hatch_patch` (`clean` policy), Arm B now selects `fitter:hatch_field` automatically: **IoU 0.838 / 30 segments / 78 params** (down from 126 segments / 500 params for Potrace and beating VTracer's 0.792 / 2,136 params).

## 2026-12-01: Live Haiku trial, `ReportProblem` eval, `RunDigest`, multi-junction merging, and hatch detection

- Live Haiku trial (`arm_g_haiku_harness`, `claude-haiku-5-5-api`, `$0.0022–$0.0028`/run) confirmed one-turn image eviction kept input tokens flat with 0 cache collapses, and caught two harness bugs: unbounded `split_region` `sub_regions` (+5.7k tokens on `hatch_patch`) and single-centroid junction merging (leaving `junction_cross`'s vertical bar split in two).
- 3-variant `ReportProblem` eval on `strata-models` (system-prompt rules, `rollback` tool-result note, and pre-`Complete` digest gate) showed Haiku treats "tool defect" strictly as crashes/spec violations, validating `memory.md` §8 Build Order #2: added deterministic `RunDigest` friction telemetry on every finished run (`outcome.digest`) alongside sharper `ReportProblem` wording for capability gaps.
- Fixed per-junction collinearity merging in `fitters.split_region_strokes` (`junction_cross` vertical bar merges into one 212px stroke, 6 total sub-regions), capped `split_region` output to `LIST_LIMIT`, and added `detect_hatch_field` / `detect_hatching` (`hatch_patch` detected at 51.5°, 11.61px spacing, 18 parallel lines).

## 2026-12-01: Phase B vectorisation harness (Potrace fallback + skeleton-junction stroke splitting)

- Added `fallback:potrace` alongside `fallback:vtracer` in `fitters.py` (preserving inherited `<g transform>` attributes), pure-NumPy Zhang-Suen `skeletonize` + `split_region_strokes` (merging collinear crossing arms across junctions), automatic split evaluation in `arm_b.py`, and the transactional `split_region` tool in `agent_harness.py`.
- Synthetic starter corpus (`arm_b`, policy `clean`, with `potrace` on `PATH`):
  - `junction_cross`: IoU **0.915** / 16 segments (up from 0.817 / 74 segments)
  - `circle_and_arc`: IoU **0.961** / 18 segments, 2 primitives (up from 0.957 / 32 segments)
  - `nested_holes`: IoU **0.992** / 16 segments (up from 0.961)
  - `near_parallel`: IoU **0.898** / 13 segments; `hatch_patch`: IoU **0.962** / 126 segments; `dots_and_specks`: IoU **0.924** / 9 segments, 5 primitives.
  - Mean IoU across the 6 starter items rose from **0.865** to **0.942**.

## 2026-12-01: Keel Core artifact tools (`Read`, `Grep`, `InspectImage`), `ReportProblem`, and one-turn image retention

- Turned the live-trial lessons into general Keel Core capabilities from `prompts/agent-design/`:
  - **Artifacts as agent functionality** (`artifacts.md`, `vision.md`): built-in `Read` (line-numbered ranges, non-spilling), `Grep` (regex search with context), and `InspectImage` (whole or pixel-cropped `region`, with `pin` and one-turn eviction by default in `engine.py` so tool-result images don't accumulate in every later turn's token bill).
  - **Agent self-feedback** (`memory.md` §6): built-in `ReportProblem` ("report and continue", anti-lazy-blocker `workaround` guard) persisted to `problem_reports` (never fed back into model context), surfaced via `GET/PATCH /api/problems`, `strata-agent problems`, and the new `Problems` triage screen.
  - **`unread` tracking** (`keel/outputs.md` §7a): failed read-only tool calls are recorded on `run.outcome.unread`.
- Granted all four built-ins to vectorisation Arms C/D/G/H and generic criteria runs, with `artifact://` refs for source/render/diff images included in prompts and tool responses.

## 2026-11-30: deployed trial, synthetic items and four scanned engravings

- Running as a service with the records in Postgres. Corpus: the six synthetic items and four engravings from a scanned Punch and Judy book (strata-scan figures, scaled to 768 px), imported with `vectorise import`. Sweep of all ten: 87 s.
- Further faults, fixed (see the changelog): Haiku sent `Complete` in the same turn as `submit_svg`; harness answers on a scan were too large to reach the model; component ids passed as region ids.
- After the fixes, arm C and arm G on each item through the deployed API (`priority=high`, ≤10 turns):

  | item | arm C IoU / segments | arm G IoU / segments | best baseline IoU (potrace:tight) |
  |---|---|---|---|
  | junction_cross | 0.279 / 11 | 0.817 / 74 | 0.939 |
  | circle_and_arc | 0.656 / 6 | 0.957 / 32 | 0.973 |
  | punch_fig145 (Punch's head) | 0.194 / 65 | 0.794 / 40,688 | 0.898 |
  | punch_fig88 (stage) | 0.136 / 78 | 0.742 / 44,059 (blocked) | 0.839 |
  | punch_fig110 (stage) | 0.113 / 60 | 0.700 / 36,609 (blocked) | 0.819 |
  | punch_fig221 (crowd) | 0.474 / 43 | 0.927 / 14,496 | 0.965 |

  Runs took 8–45 s and cost $0.0008–0.0049 each; arm G on a scan used 17–43 k input tokens. One run at `normal` priority went through a Claude batch and was finished by the worker ($0.0006).
- Behaviour: arm C draws a few dozen strokes by eye; on an engraving that is a cartoon of it (IoU 0.1–0.5). Arm G now reads the scene, asks for alternatives for the largest region, sees that the only geometric option is one line at local IoU ~0.3, tries the contour fallback, sees no improvement, rolls back and ends `done` or `blocked`, which is the honest answer with these tools. On every item, potrace beats Arm B (whose fallback is vtracer) and so beats arm G.
- What would let the model do better, in order: potrace as the harness's contour fallback (an immediate gain on every item); splitting a region into strokes before fitting, so geometric candidates exist for touching strokes; a read tool for offloaded tool results (Keel offloads large answers but gives the model no way to page through them); hatching detection for engravings, where most of the ink is regular hatch lines a primitive could replace.

## 2026-11-30: first trial against the live strata-models (Haiku)

- Setup: the six synthetic starter items (`vectorise seed`), the baseline sweep, then arms C (Haiku writes SVG directly) and G (Haiku steers the Arm B harness) at `high` priority (synchronous `/v1/chat/completions`), and one arm G run at `normal` (parked on a Claude Message Batch, resumed by `strata-agent worker`). strata-models' `chat` role is `claude-haiku-5-5-api`.
- Faults found and fixed (see the changelog): potrace's `pt` sizes crashed the sweep in resvg; `Complete`'s frozen criteria were never shown to the model, so no run could finish `done`.
- After the fixes (max 10 turns, policy `clean`), IoU against the source:

  | item | arm C (direct SVG) | arm G (harness) | best baseline |
  |---|---|---|---|
  | junction_cross | 0.518 | 0.817 | 0.939 (potrace) |
  | circle_and_arc | 0.762 | 0.957 | — |
  | nested_holes | 0.943 | 0.961 | — |

  Each run cost $0.0006–0.0021 and took 5–20 s.
- What the model did: arm C wrote a few strokes and curves by eye (11 segments for junction_cross) and improved them once from the diff image; arm G called `inspect_scene` and `propose_reconstructions`, saw that the single-primitive fitters scored 0.09–0.12 local IoU on a region that is several crossing strokes, and kept the Arm B scene without applying anything. So arm G's numbers are Arm B's.
- What that says about the harness rather than the model: a region is one connected component, and every fitter proposes one primitive for the whole region, so any figure whose strokes touch has no geometric option but the contour fallback. Arm B's fallback is vtracer's default, which is worse than potrace on every item (mean IoU 0.865 against 0.948). Next: split a region into strokes before fitting (skeleton junctions), and offer potrace as the contour fallback.

## 2026-11-30: M3c Agentic vectorisation harness (Phase 6: Arms C, D, G, H + PilotReport)

- Implemented `src/strataagent/vectorise/agent_harness.py`: `VectorSession` (transactional versioned scene state, rollback history, best-state retention), `build_direct_tool_group` (Arms C/D `submit_svg` + `Complete`), `build_harness_tool_group` (Arms G/H `inspect_scene`, `propose_reconstructions`, `apply_candidate`, `classify_residuals`, `rollback`, `Complete` with visual `image_refs`), `run_agent_arm` (sync `high` or batch-parked `normal`/`low` on `strata-models`, persisting into `VectorCandidate` + Pareto frontier), and `build_pilot_report`.
- Added `POST /api/vectorise/items/{id}/agent`, `GET /api/vectorise/report`, and CLI `strata-agent vectorise agent|report`.

## 2026-11-29: M3b Scene graph, geometric fitters, selective residuals & Arm B controller

- Implemented `src/strataagent/vectorise/scene.py` (`SceneGraph`, `SceneComponent`, `compile_scene_to_svg`, `scene_param_count`), `fitters.py` (8-connected region extraction + competing PCA line, circle/ring, rect/frame, and local `vtracer` contour fitters), `residuals.py` (signed residual classification separating `incidental_noise` and `explained_boundary` from `missing_structure`, `ambiguous`, and `excess_geometry`), and `arm_b.py` (deterministic hybrid controller across `clean`, `facsimile`, and `abstract` policies).
- Wired `ArmBAdapter` into `backends.py` so Arm B runs alongside VTracer and Potrace in `vectorise sweep`, Pareto frontier comparisons, and the Web Comparison Gallery.

## 2026-11-29: M3a Vectorisation workbench (Phases 0–1)

- Implemented `src/strataagent/vectorise/`: untrusted SVG safety guard & complexity analyser (`svg_guard.py`), deterministic `resvg-py` renderer (`render.py`), pixel/geometric/complexity metrics & signed residual diff renderer (`metrics.py`), 6 controlled synthetic known-vector fixtures with simulated scan degradation (`corpus.py`), interchangeable `TracerAdapter` backends for VTracer (`vtracer` wheel), Potrace, AutoTrace, and Inkvec (`backends.py`), and Keel `PipelineRun` baseline sweep runner + Pareto frontier (`sweep.py`).
- Added `vector_items` and `vector_candidates` tables (`20261129_dd374e99c37a_vector_workbench_tables.py`), FastAPI endpoints (`/api/vectorise/*`), CLI commands (`vectorise backends|seed|sweep`), and `strata-react` Comparison Gallery (`VectoriseScreen` + `VectoriseDetailScreen` using `<Compare>` with side/swipe/fade/blink/difference/ink-match modes).

## 2026-11-29: M0 rename and M2 Keel Core (backend + strata-react UI)

- Chose **Keel Core** over LangChain Deep Agents + LangGraph so `strata-agent` owns the turn-loop state machine in `strata-db`, supports native crash-durable parking on `strata-models` Claude Message Batch jobs (`waiting_llm` + `pending_llm_job_id`), stays strictly typed (`pyright strict` + `ty`), and fits hybrid deterministic-controller + bounded-VLM workloads like agentic vectorisation without fighting filesystem/shell harness defaults.
- Implemented `models.py` (`templates`, `pipeline_runs`, `runs`, `run_events`, `artifacts`), `artifacts.py` (SHA-256 content-addressed store), `llm.py` (`StrataModelsClient` sync `/v1/chat/completions` + async `/api/jobs` + `CacheTracker`), `tools.py` (`ToolGroup` grants/overrides/offloading + frozen-criteria `Complete` gate), `engine.py` (resumable Turn Engine + `PatchToolCalls` + overflow stubbing + forked/isolated subagents), `pipelines.py` (deterministic + LLM stage wiring), `store.py`, FastAPI routes, CLI (`run`, `runs`, `trace`, `templates`), and `strata-react` screens (Runs, Run Detail with inline visual artifact previews, Templates, System, Settings).
- No changes needed in `strata-python` or `strata-react` yet; every screen and route compiled cleanly onto `strata-python 0.2.7` and `strata-react 1.3.3`.

## 2026-11-23: strata-python 0.2.7, the last hand-written types go

- The two gaps noted below were fixed in strata-python (#45, #46) and released as 0.2.7. `Page` and the other shared responses now list defaulted fields as required, so the Log screen's `?? null` went; `add_system` reads the `extra` callable's return annotation and names the merged model `PythonAppTemplateSystemInfo`, so `SystemStatus` comes from the schema. Mock pages now send `total: null`, as the server does, because the type requires it.

## 2026-11-23: onto strata-python 0.2.6 and strata-react 1.3.3, every dependency current

- Asked for: the latest strata-python and strata-react, every other dependency at its latest, and the working practices that make this a good example and starting point for new apps.
- Python: strata-python from PyPI (`[db]`, `[dev]`) instead of a git source tracking main, so the template uses what apps use; the weekly upgrade workflow went, as grouped dependabot does the same. The app shrank to declarations and logic: `add_error_handlers` replaced `guard()`, `add_system` replaced the hand-written `/api/system`, the plugin's fixtures and `run_cli`/`run_module` replaced `tests/utils/fakes.py` and the conftest copies.
- Records: greetings moved from `messages.json` with a lock file and a `messages.seq` id file to one SQLAlchemy table through `strata_python.db`, which is what a new app would need first. `sqlite_autoincrement` keeps ids from being reused (the reason for `messages.seq`); Postgres identities never go back. The `data_dir` setting went with the files; the database is a SQLite file in the app home unless a URL is configured. Running the unit tests on Postgres (`--pg`) found that Postgres returns times in the session's zone (`Etc/UTC`), where SQLite returns them naive: both are now answered in UTC, and CI runs the unit tests on Postgres too.
- Types: routes return `ApiModel`s, so `web/openapi.json` and `web/src/api.generated.ts` describe them, and the web app's hand-written interfaces, paths and fetch helpers went (`createTypedApi`). strata-python's `Page` leaves `next` optional in the schema (a field with a default) though it is always sent, so the Log screen says `?? null`; fixing `Page` (and the other contracts) to use `ApiModel`'s config belongs in strata-python. The System page's own fields (`greetings`, `home_bytes`) ride on `SystemInfo`'s extras, which the schema cannot name, so their type is written by hand in `api.ts`.
- Web: strata-react 0.1 to 1.3 brought React Aria (DataTable and InfiniteList are grids; `Button asChild` is gone, `ButtonLink` replaces it), `useAsyncAction`'s `validate`/`fieldErrors`, `HttpError` with the server's sentence (strata-react#42, raised here on 2026-11-09, is closed by it), `apiPage`, `appBase` and `expectOneFilledButton`. Biome and oxlint `--type-aware` (leaflet-node's stack) in this code's own style; one formatting pass.
- Visual: 78 baselines rewritten in the pinned Chromium (Playwright 1.65.1, Chromium 159) after looking at them; the bulk-selection state chooses rows with Space, since Playwright will not click React Aria's visually hidden checkbox input.

## 2026-11-09: web app rebuilt on strata-react

- Asked for: make the template use strata-react fully, as an example and starter for new apps, with Storybook and visual testing.
- The web app is now four screens built only from strata-react (`web/src/screens/`), each opening with its one question and the patterns it shows: Greetings (`useLoad` → `DataView` → `DataTable` with sort in the URL, `RowAction` + `useUndoable` + `UndoBar`, `useSelection` + `BulkBar`, `Field` + `AsyncButton`, `MetricStrip`), Log (`useInfiniteLoad` over a cursor API → `InfiniteList`), System (polled read with `StaleNotice`, `Meter` with thresholds, `CompositionBar`, `Status`, `LinkCard`) and Settings (`Tabs` in the URL, a form started from the server's values, `ColorSchemeChoice`). The hand-written `ui.tsx`, hash router and `useLoad` are gone.
- Routing moved from `#/` hashes to real paths with React Router. To keep one build working behind a reverse proxy at a prefix, the server now answers every non-API path with the app and adds a relative `<base href>` that leads back to its root (`with_base` in `server/app.py`); `api.ts` `BASE` reads it and React Router takes it as `basename`. Checked by hand through a proxy at `/pre/`: deep links, a nested unknown path, sending and removing all worked with no failed request.
- API: `GET /api/system` (`system.py`), `GET /api/messages/page?after=&limit=` (a cursor, not an offset) and `DELETE /api/messages/{id}`. Ids were `len(items) + 1`, which reuses an id once a greeting is removed; they now come from `messages.seq` and are never reused (the web app hides a removed row by id until the removal commits, so a reused id would hide a new greeting).
- Theme: generated by ux-research `palette.mjs` from the subject (postmark ink and stamp red; 42 checks pass); status roles reuse strata-react's fixture values after measuring them on this palette's grounds (every ink at least 6.0:1). Faces are bundled (`@fontsource-variable`), which the visual suite requires.
- Tests: the jsdom suite renders the app's own route tree with `renderRoutes` from `strata-react/testing`, against MSW handlers that now live in `web/src/mocks/` and also serve Storybook and the visual suite. 40 web tests, 100% coverage (floors raised to 100); Python unit coverage 100%.
- Visual: `strata-visual` screenshots every story and the production build's routes (wide and phone) light and dark: 76 baselines, written here in the pinned Chromium (Playwright 1.63.0) and re-run clean. A long, auto-paging log is not screenshotted: which rows are in view depends on when pages land (CI and this machine disagreed on the first run); its paging is covered in jsdom. New CI job `visual` in `unit.yml`.
- Gaps in strata-react, raised as issues rather than worked around: `HttpError` drops the response body, so the server's 400 reason (`detail`) cannot be shown and `api.ts` repeats the server's limits client-side (jburnhams/strata-react#42); `CompositionBar` prints 0% for a part that is small but not zero (jburnhams/strata-react#43).
- One filled button at a time: a review saw the bulk "Remove 2" and "Send greeting" both filled once rows were chosen. The ux-research docs said "one filled per view" and "BulkBar: one filled" without saying which wins; the decision (recorded in ux-research `ui-library/patterns.md` §2 and strata-react's `CLAUDE.md`) is that while rows are chosen the bulk action is the filled one and the screen's primary steps down to outline. `GreetingForm` takes `primary`; the bulk-bar test checks exactly one filled button before, during and after a selection; the four `greetings--selected` baselines changed for it.
- Left out on purpose, as this sample has no use for them: keyboard queues (`useActiveItem`, `useHotkeys`), `SelectableGrid`/`Thumbnail`, `LineChart`, `Disclosure`/row expansion, `Done`.

## 2026-10-29: template extraction

- Extracted the shared Python + React full-stack structure from `strata-360` and `strata-stills` into `python-app-template`.
- Included cross-platform `oslib.py`, atomic JSON `settings.py`, FastAPI server with `landing.html` fallback and static asset mounting from `src/app/server/static/`, React 19 + Vite 7 + Tailwind v4 web app with `withBase()` reverse-proxy path resolution, hermetic pytest and Vitest suites with MSW v3, ratcheting coverage floors, and multi-OS GitHub Actions workflows (`unit.yml` and `integration.yml`).
