# Reviewer prompt: changes and the evals behind them

The reviewer's system prompt lives in `src/strataagent/review/envelope.py` (`SYSTEM_PROMPT`). This file is the log: each version, what changed and why, the eval that supports it, and what is still open. The eval protocol is in [`review-eval.md`](./review-eval.md); the back-test that started it is in [`review.md`](./review.md). Model names are left out here on purpose: the models are called "default" (the review model setting) and "alternative", and judges are A, B and C.

## Versions

| version | commit | what changed |
|---|---|---|
| v1 | `94bae9b` and earlier | Prompt as first written: report defects the author and CI would not catch; exclude style, naming and speculation; check the head commit before reporting. |
| v2 | `6c31cc1` | Adds the checks the back-test found missing: call against callee signature; values flowing through the change (wrong source, id or key, discarded result); the state an error path leaves; tests that cannot fail. Asks for every substantiated defect, strongest first, not just the first. The style and naming exclusions are unchanged. |
| v3 | this PR (strata-agent #57) | Wider scope and fewer turns, measured on ReviewBench with Ember as reviewer and judge: also asks for missing declarations, reliability gaps, false docs, maintainability and test gaps (`minor` when small), a pass over every changed file, batched reads and a target of about 12 turns. Held-out test set: score 0.332 to 0.403, recall 24.5 % to 30.9 %, turns 18.1 to 11.2 (see `docs/review.md`, Prompt v3; the ReviewBench protocol and per-run numbers are in the results repository). |

v2 text: `SYSTEM_PROMPT` at `6c31cc1`. v1 text: the same variable at `94bae9b`.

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

- **Adopted: v2** (`6c31cc1`). Precision rose 15 points on the blind runs with recall unchanged. It is the best version measured, and it is deployed on the review timer.
- **Not yet met: the held-out test.** `review-eval.md` asks that prompt revisions be written on a dev split and confirmed on a test split that is not tuned on. v2 was written after reading the misses of the same 20 PRs it is scored on, so the 88% is an in-sample figure. Confirm it on held-out PRs before trusting it.
- **Not yet met: variance.** One run per configuration. The gap between runs 4 and 5 is within what one run can show.

## Open

1. Repeat v2 runs once the Claude budget rolls over (2026-12-08), then judge them with all three judges and score at 3 and 10 lines.
2. Choose a held-out test split (every fourth PR by number, as `review-eval.md` says) and rerun v1 and v2 on it.
3. Add a second judge family once one is signed in (a codex sign-in on the eval machine has expired).
4. Keep a change table here: every prompt change gets a row, its dev and test numbers, and the decision.

## Caveats

- The judges are lenient: most candidates read as substantive, so the nit filter removes less than it should.
- Matching uses line windows; reviewer comments were made on earlier commits, so recall is probably understated.
- Judges and reviewers share the same two providers, so a model may favour its own style.
