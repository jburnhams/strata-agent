# Review prompt log

One row per change to the reviewer's system prompt (`SYSTEM_PROMPT` in `src/strataagent/review/envelope.py`), with the eval that supports it, so the prompt can be tracked as it changes. The protocol is [`review-eval.md`](./review-eval.md); the first back-test and its retired numbers are in [`review.md`](./review.md). A change is **adopted** only when its row names a run where it beat the previous prompt on the same set; a row with n=1 or overlapping ranges says so and stays a `candidate`.

How to read a result: **recall** is wanted reviewer comments matched, **precision** is wanted findings of all findings, where *wanted* means at least two of three judge models called the item substantive. A match is the same file within the stated lines. Blind means the model did not see existing reviewer comments. Never compare a blind run with a non-blind one.

## Eval set (E1)

20 merged pull requests with inline reviewer comments from four of the owner's repositories (192 reviewer comments, 82 of our findings, 274 candidates; 212 wanted, 149 of them reviewer comments). Judges: Claude Opus 5.5, Claude Sonnet 5.5 and Gemini 4 Argon, agreeing on 81-88% of items. Reviewer: Claude Haiku 5.5, `numbered` diffs, dry runs. Limits: one corpus from one owner, judges lenient (the nit filter removed little), one rater family, strict 3-line matching probably understates recall because the human comments were made on earlier commits.

## Changes

| ID | Prompt | Change | Why | Eval | Result | Status |
|---|---|---|---|---|---|---|
| P0 | v1, shipped in #34 | Scope (bugs, security, missing or unfailable tests, breaking changes, stale docs), what is excluded (style, names, untouched lines, speculation), method (read callers at the head commit, run checks), finding fields, injection rule | Written from agent-design `spec/review.md` | E1, blind, single run | recall 4%, precision 73% | **adopted** (deployed) |
| P1 | v2 | Adds four checks: call-signature mismatches against callers, value flow (wrong constants and units), state left behind on an error path, tests that cannot fail | The unmatched wanted comments in E1 were mostly these four kinds | E1, blind, single run | recall 4%, precision 88% (+15 points) | **candidate**: n=1, within run-to-run noise; baseline repeats are done, v2 repeats are not |

## What would change the call

- **Adopt P1** when three blind repeats of each prompt show P1's precision above P0's with ranges that do not overlap, and recall not lower.
- **Reject P1** if the repeats overlap, and record why.
- Recall is about 4% for both; the next prompt change should aim at it (misses on the right file but a different line, so matching also needs the wider same-function rule alongside the strict one).
- Retired: the first back-test numbers (recall 2-6%, precision 70-90%) came from runs that were not blind and are not comparable to any row above.

## Adding a row

Copy a row, give the next ID, link the prompt text or the diff of `SYSTEM_PROMPT`, name the eval set and run (blind or not, how many repeats, which judges), put the numbers from the same scoring on the same set in the Result column, and set the status by the rule above. Do not edit an old row's numbers; add a row that supersedes it.
