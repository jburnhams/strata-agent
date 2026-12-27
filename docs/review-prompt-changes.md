# Reviewer prompt: changes and the evals behind them

The reviewer's system prompt lives in `src/strataagent/review/envelope.py` (`SYSTEM_PROMPT`). This file is the log: each version, what changed and why, the eval that supports it, and what is still open. The eval protocol is in [`review-eval.md`](./review-eval.md); the back-test that started it is in [`review.md`](./review.md). Model names are left out here on purpose: the models are called "default" (the review model setting) and "alternative", and judges are A, B and C.

## Versions

| version | commit | what changed |
|---|---|---|
| v1 | `94bae9b` and earlier | Prompt as first written: report defects the author and CI would not catch; exclude style, naming and speculation; check the head commit before reporting. |
| v2 | `6c31cc1` | Adds the checks the back-test found missing: call against callee signature; values flowing through the change (wrong source, id or key, discarded result); the state an error path leaves; tests that cannot fail. Asks for every substantiated defect, strongest first, not just the first. The style and naming exclusions are unchanged. |
| v3 | this PR (strata-agent #57) | Wider scope and fewer turns, measured on ReviewBench with Ember as reviewer and judge: also asks for missing declarations, reliability gaps, false docs, maintainability and test gaps (`minor` when small), a pass over every changed file, batched reads and a target of about 12 turns. Held-out test set: score 0.332 to 0.403, recall 24.5 % to 30.9 %, turns 18.1 to 11.2 (see `docs/review.md`, Prompt v3; the ReviewBench protocol and per-run numbers are in the results repository). |
| v4 | strata-agent (strata-agent #67) | A conditional changed-contract check in the Method paragraph, from agent-design `spec/review.md` §4 "Changed contracts" and `spec/system-prompts.md` §2 (`all` role): when a changed return value, accepted input or error can break an unchanged consumer, use the diff first, then search for uses and batch narrow reads, trace one reachable input, stop when a guard or the failure settles the path, anchor on the changed line. **Not measured here.** agent-design records the benefit as untested (`HYP-REVIEW-CALLERS`) and says how to test it: held-out heads including changed-contract regressions, at least four paired runs per arm, same model, judge, budget and tools, reporting recall, precision, p95 tokens and incomplete reviews; keep the line only if recall rises beyond run variation without lowering precision or raising p95 tokens, otherwise revert it. |
| v5 | this PR | Adds a "Reading" paragraph and the `Definition` and `Outline` tools (grep `context`, ranged reads): 57 PRs in six languages, one run each, Ember reviewer and judge: turns 14.8 to 12.8, cost per review -16 %, request size -11 %, recall 41.6 % to 41.6 %, precision 91.9 % to 90.0 %. Results repository: `agent-eval/README.md`, round 4. |
| v6 | this PR | Reverts the v4 line (the conditional changed-contract sentences in the Method paragraph), keeps v5. The follow-up prompt is the first prompt plus its own rules, so it loses the line too (not measured for follow-ups). 57 PRs, six languages, one run each, Ember: v3 + v5 reading change recall 40.4 % (v3: 41.6 %, paired t -0.5; main with the v4 line: 36.5 %, paired +5.4 points, t 2.1), 12.2 turns (v3: 15.0), $0.0238 a review (v3: $0.0279), precision 88.7 % (v3: 91.9 %). |
| v7 | strata-agent (strata-agent #126) | One sentence in the turns paragraph: plain text stays in the conversation and is seen on later turns, so notes go there, not in a tool call. A bug fix, not an arm, **not measured** (owner, 2026-12-15): in a ReviewBench screen of the sandbox arm, about 5 of 69 `run_python` calls were scratchpad cells (long comment blocks, no helper call), which looks like the model writing notes somewhere durable because its reasoning is not carried between turns. **To check:** count `run_python` calls and tool calls without any lookup in later runs; if cells of comments only still appear, look at how the model sees its earlier turns (`engine.py`, assistant text). |
| v8 | strata-agent (strata-agent #127) | The Reading paragraph names `reads` (several windows of one file or several in one call) and `patterns` (several greps in one call), new arguments of `ReadFile` and `Grep` (`review/batching.py`). Not an arm: in the sandbox screen (2026-12-15) the reviewer used `run_python` mostly to batch 3 to 6 `grep`/`read_file` calls in one cell, so the plain tools now do that. **Not measured** (owner: a positive move with little downside). **To check:** whether the reviewer uses `reads`/`patterns` (count calls and the arguments in the transcripts); if it still batches in `run_python` cells, or never uses the arguments, look at the wording and the schema. |
| v10 | this PR | The `History` clause of v9 ("History gives the commits, blame and earlier versions behind a line") leaves the Reading paragraph and becomes a per-tool note, added to the prompt after the base text only when the reviewer is offered `History` (`review/toolnotes.py`), with a few more words on its parameters. Same content for a reviewer that has the tool, moved from the Reading paragraph to the end of the prompt; a reviewer without it (a tool under A/B test, `review_tool_shares`) is no longer told about it. Not an arm. **To check:** `History` calls per review stay about where they were (53 over 57 PRs). |
| v9 | strata-agent (strata-agent #132) | One clause in the Reading paragraph: `ReadFile` takes `match` (only the matching lines) and `at: base` (also on `Grep` and `ListFiles`) reads the code before this PR, and a new `History` tool gives commits, blame and earlier versions. Not an arm: 14 % of 1,711 sandbox cells reached for git (base versions, history, blame, `.git` objects) and 18 % tested a regex or 27 % replayed logic. **Not measured as an arm.** **To check:** `History` and `at` calls in live transcripts, and whether sandbox-style git digging stays rare. |

v2 text: `SYSTEM_PROMPT` at `6c31cc1`. v1 text: the same variable at `94bae9b`.

`v3s` (2026-12-27): the same prompt as `v3r`; big JSON files are left out of the diff and, with generated files, out of the size limits (`docs/review.md`, "Formats"). Not measured.

`v3t` (2026-12-27): as `v3s`, with the big-change rule extended from JSON to tables, text, HTML, SVG and disassembly. Not measured.

## Review passes (not a prompt change)

The prompt is unchanged by this entry. `review_passes` (setting; `ReviewRuntime.passes`; `review bench --passes N`) runs the same reviewer N times independently and pools what the passes found (`review/passes.py`: findings in one file within three lines are one point, kept once with the strongest wording; points that more passes saw come first). A pass beyond the first starts only after the first finished and never on a follow-up review; one that fails is recorded and the others still count.

| passes | recall vs one pass | precision | cost per review |
|---|---|---|---|
| 1 | baseline (41.6 %) | 92.7 % | $0.026 (list price), 13 turns |
| 2 | +8.1 points (paired t +2.2), run on its own; +6.3 (t +2.5) as the first two passes of the three-pass run | -0.7 (t -0.4); +0.1 | $0.051, 1.95 times, 27 turns |
| 3 | +6.3 points (t +2.2); no gain over two passes (t -0.0) | -3.3 points (t -1.3) | $0.071, 2.7 times, 38 turns |

57 pull requests in six languages, one run each, Muse Ember 1.1 as reviewer and judge, paired by pull request; noise floor (the same configuration run twice) -1.3 points of recall. The two-pass row has two measurements: a run of two passes on its own, and the first two passes of the three-pass run re-pooled from its stored candidates; they agree within noise (+1.7 points apart, t +0.5). Default stays 1: two passes double the model spend of every review, which is a choice of the deployment, not of the code. Also measured and not adopted: a second look at the first pass's own findings (generic +3.9 points, t +1.5; naming the unopened changed files +2.9, t +1.0; about 2 and 1.8 times the cost), a `References` tool (+1.7, t +0.6) and a `BaseRead` tool (-0.1, t -0.0). Run records: agent-design `data/evaluations/EVAL-REVIEWBENCH-REPEATED-DISCOVERY.yaml`.

## Comment limit (not a prompt change)

The post stage's limit moved from 10 to 15 comments per review (`review_max_comments`; `none` is no limit). On ReviewBench's 55 large pull requests (over the size gate, reviewed by the linked partition, one run, same findings replayed at each limit): 10 comments recall 23.2 %, 20 comments 33.4 % (a mean of +7.9 points per pull request, paired t +4.5; the pooled recalls above differ by 10.2 because pull requests with more known issues weigh more in them), no limit 43.4 %, with precision 92.6 %, 93.4 % and 95.3 %: the findings over the limit were mostly right. On the 57 small pull requests the limit binds less: a single pass reached 10 on 9 PRs, two passes on 16, three on 22 (the stored two-pass and three-pass candidates replayed without a limit post 7.9 and 9.3 per PR). Each pass is itself held to 15 findings by the completion gate (`findings.MAX_FINDINGS`), so with one pass a limit of 15 or more never binds, and a limit above 15 only matters when passes are pooled or a large pull request has several reviewers. The `extended` profile (two passes, no limit) is for the benchmark; the decision to use it for posted reviews is open, and its recall as a whole has not been measured yet (the two parts were: two passes with the old limit, and the limit on large pull requests).

## Large pull requests (not a prompt change)

The prompt gains a paragraph for the group reviewers of a pull request over the size limits (`large.GROUP_PROMPT`); a single review's prompt is unchanged. Until 2026-12-11 such a pull request was skipped. `review_large` (setting; `ReviewRuntime.large_prs`; `review bench` splits too unless `--no-large`) reviews it: the files in patch order are split into groups of about 60,000 characters (at most 8), a reviewer reads each group in pages and may read the rest of the repository, and the findings are pooled (`docs/review.md`, "Large pull requests").

ReviewBench's 55 pull requests over the gate (every one the product skipped), one run each, Muse Ember 1.1 as reviewer and judge, paired by pull request. At the old limit of 10 comments, one reviewer paging through the diff reached recall 24.5 %, precision 92.7 %, $0.055; splitting the files between reviewers by position, by folder or by what refers to what all reached 22 to 23 %, at $0.14 and about 62 turns, because the limit hid what the extra reading found. Without a limit the same runs: position split 46.7 % (precision 96.0 %), folder split 42.7 %, linked split 43.4 %, one paged reviewer 27.3 % (90.9 %). The position split beat the folder split by +5.5 points (t +2.2) and was indistinguishable from the linked split (+1.6, t +0.4), which needs a reference search per file, so the position split is what runs. Against one paged reviewer the split gains more as the pull request grows: by size quartile of the diff +4.5 (t 1.4), +15.3 (t 3.1), +20.5 (t 4.8) and +25.5 (t 4.3) points, and the paged reviewer's recall falls from 36.5 % to 17.6 % across the quartiles while the split stays at 43 to 48 %.

How many comments to post is the open part. A large pull request has a median of 22 findings (quartiles 14 and 36, 90th percentile 61, maximum 114); 29 of the 55 have over 20, 16 over 30 and 10 over 40. With a limit of 20 the three splits are indistinguishable (33.9 %, 33.4 %, 32.7 %); no limit gives the best recall. The default is none (owner's choice, 2026-12-11): every finding is posted, so the recall above is what a large pull request gets; `review_large_max_comments` sets a limit (40 would keep all findings of 82 % of the pull requests), and both profiles use the default. Not yet measured: roles for a whole-pull-request reviewer and a lens grid (runs are in progress), the split on pull requests under the gate (it may help the mid-sized ones; in progress), and the volume of comments on live large pull requests.

## Evidence

Corpus: 20 merged PRs with human or bot inline comments (4 strata-agent, 5 strata-python, 4 strata-react, 6 strata-models). The score is against a **consensus wanted set**: a finding or reviewer comment is "wanted" when at least 2 of 3 judges (two Claude models and one Gemini model, paid keys) label it substantive. Of 274 candidates, 212 are wanted (63 of 82 findings; 149 of 192 reviewer comments). Judges agree on 81–88% of items.

Recall is wanted reviewer comments matched by our findings, out of 149. Precision is wanted findings out of all findings.

| run | reviewer | prompt | blind | findings | precision | recall, 3 lines | recall, 10 lines |
|---|---|---|---|---|---|---|---|
| 1 | default, numbered | v1 | no | 28 | 75% (21) | 6% (9) | – |
| 2 | default, unified | v1 | no | 21 | 90% (19) | 4% (6) | – |
| 3 | alternative, numbered | v1 | no | 33 | 70% (23) | 1% (2) | – |
| 4 | default, numbered | v1 | yes | 26 | 73% (19) | 4% (6) | 7% (11) |
| 5 | default, numbered | v2 | yes | 32 | **88% (28)** | 4% (6) | 7% (10) |

Runs 1–3 are not valid for prompt choice: the model could see the existing comments and was told not to repeat them. They are kept for comparison only. Runs 4 and 5 are blind (the harness hides existing comments and reviews) and are the basis for the decision. Each is one run.

### Repeats (not yet scored)

Three more blind runs of v1 and of v2 were planned to measure variance. The three v1 repeats ran on all 20 PRs. The v2 repeats failed (the Claude budget ran out). Their findings are not yet judged by the two Claude judges, so they have no consensus score and no numbers are reported here.

## Decision and status

- **Adopted: v9 (v3 method text, v5 reading change, the v4 line reverted, v7 notes sentence, v8 batch tools, v9 git and match tools)**: recall is the first objective and cost second (owner, 2026-12-10); v6 keeps recall within noise of v3 (-1.3 points, t -0.5) and is 15 % cheaper with 2.8 fewer turns.
- **Adopted earlier: v5 (the "Reading" paragraph and the `Definition`/`Outline` tools)** on efficiency: paired over 57 PRs, 2 fewer turns, 16 % lower cost per review, equal recall (results repository, `agent-eval/README.md`, round 4). Measured again on current main (57 PRs, six languages, one run each, Ember): main (v3 plus the v4 line) scores 0.449, recall 36.5 %, 11.6 turns, $0.0230 a review; main plus v5 scores 0.481, recall 39.6 %, precision 94.0 %, 12.9 turns, $0.0236 (recall +2.4 points, not significant). The v3 prompt without the v4 line scored 0.491 (recall 41.6 %, 15.0 turns, $0.0279).
- **Adopted: v3** (strata-agent #57). Supersedes v2 (`6c31cc1`, which had raised blind precision by 15 points on the 20-PR back-test). On the ReviewBench held-out test set with Ember, v3 raised score from 0.332 to 0.403 and recall from 24.5 % to 30.9 % while cutting turns from 18.1 to 11.2.
- **Still open from the 20-PR back-test:** v2 was written after reading misses on the same 20 PRs it was scored on, and only one run per configuration was scored; confirming v2/v3 on the held-out 20-PR split and measuring repeat variance remain open.

## Open

0. (Closed 2026-12-10.) The v3-against-v4 paired test on 57 PRs: the v4 line lowered recall by 6.2 points (paired t -2.4) and score from 0.491 to 0.449, and saved 3.4 turns and 17 % of the cost per review. The owner's rule is that recall is not traded for cost, so the v4 line is reverted (row v6 below).
1. Repeat v2 runs once the Claude budget rolls over (2026-12-08), then judge them with all three judges and score at 3 and 10 lines.
2. Choose a held-out test split (every fourth PR by number, as `review-eval.md` says) and rerun v1 and v2 on it.
3. Add a second judge family once one is signed in (a codex sign-in on the eval machine has expired).
4. Keep a change table here: every prompt change gets a row, its dev and test numbers, and the decision.

## Caveats

- The judges are lenient: most candidates read as substantive, so the nit filter removes less than it should.
- Matching uses line windows; reviewer comments were made on earlier commits, so recall is probably understated.
- Judges and reviewers share the same two providers, so a model may favour its own style.


## Mid-size pull requests (2026-12-13)

Rule tested: `review_split_chars` 18000 on the `extended` profile (two passes up to 18,000 characters, contiguous groups of about 15,000 above, no extra passes on a split). Muse Ember 1.1 reviewer and judge, one run per PR, paired by PR, ReviewBench judge unmodified. Incomplete reviews (a group or second pass lost to a model outage) were discarded and re-run until all were whole.

| Set | Arm | Recall | Precision | Paired recall vs two passes |
|---|---|---|---|---|
| 57 small PRs | two passes (2026-12-11 run) | 52.4 % | 90.4 % | |
| | the rule | 55.7 % | 91.6 % | +0.9, t 0.26 (precision 0.0) |
| 54 held-out PRs (none of the 57) | two passes | 47.6 % | 89.1 % | |
| | the rule | 48.3 % | 91.4 % | +0.7, t 0.17 (precision +4.1, t 2.4) |

The rule is within noise of two passes on recall in both sets (the split PRs alone: +4.0 on 57, -3.6 on 54, neither significant), takes a quarter to a third more turns (33 % on the 57, 28 % on the held-out set), and raised precision on the held-out set only. Against one pass the rule is +11.3 recall points on the 57 (t 3.8). Costs in dollars are not comparable across the runs (Ember's cache hit rate changed from 63 % to 92 % between them).
