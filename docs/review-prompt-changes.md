# Reviewer prompt: changes and the evals behind them

The reviewer's system prompt lives in `src/strataagent/review/envelope.py` (`SYSTEM_PROMPT`). This file is the log: each version, what changed and why, the eval that supports it, and what is still open. The eval protocol is in [`review-eval.md`](./review-eval.md); the back-test that started it is in [`review.md`](./review.md). Model names are left out here on purpose: the models are called "default" (the review model setting) and "alternative", and judges are A, B and C.

## Versions

| version | commit | what changed |
|---|---|---|
| v1 | `94bae9b` and earlier | Prompt as first written: report defects the author and CI would not catch; exclude style, naming and speculation; check the head commit before reporting. |
| v2 | `6c31cc1` | Adds the checks the back-test found missing: call against callee signature; values flowing through the change (wrong source, id or key, discarded result); the state an error path leaves; tests that cannot fail. Asks for every substantiated defect, strongest first, not just the first. The style and naming exclusions are unchanged. |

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

### Repeats (interim)

Three more blind runs of v1 and of v2 measure variance. Judging of the repeat findings is only partly done: the two Claude judges are out until the budget rolls over, so these numbers use an **interim** wanted rule: a finding or comment is wanted when the codex judge and the Gemini judge both say substantive. They are not comparable to the consensus rule above.

| run | findings | interim wanted (precision) | recall, 3 lines | recall, 10 lines |
|---|---|---|---|---|
| v1 repeat 1 | 26 | 73% (19) | 7/146 (5%) | 11/146 (8%) |
| v1 repeat 2 | 31 | 71% (22) | 7/146 (5%) | 13/146 (9%) |
| v1 repeat 3 | 31 | 84% (26) | 5/146 (3%) | 8/146 (5%) |
| v2 repeat 1 (17 of 20 PRs) | 18 | 89% (16) | 4/146 (3%) | 5/146 (3%) |
| v2 repeats 2 and 3 | failed (budget) | – | – | – |

The codex judge agrees with the earlier three judges on 77–85% of the 274 candidates (80–85% on substantive yes/no). It labels more items substantive (247 of 274), so it is lenient in the same direction.

Read with care: v1's precision ranges from 71% to 84% across its own repeats, so the blind v1-to-v2 gap (73% to 88%) is inside the repeat spread. Recall is 3–9% in every run. Only one v2 repeat finished, on 17 of 20 PRs.

## Decision and status

- **Adopted: v2** (`6c31cc1`). Precision rose 15 points on the blind runs with recall unchanged. It is the best version measured, and it is deployed on the review timer.
- **Not yet met: the held-out test.** `review-eval.md` asks that prompt revisions be written on a dev split and confirmed on a test split that is not tuned on. v2 was written after reading the misses of the same 20 PRs it is scored on, so the 88% is an in-sample figure. Confirm it on held-out PRs before trusting it.
- **Not yet met: variance.** The v1 repeats show precision from 71% to 84% on the same PRs, so the gap between runs 4 and 5 is within the spread. Only one v2 repeat finished.

## Open

1. Repeat v2 runs once the Claude budget rolls over (2026-12-08), then judge them with all three judges and score at 3 and 10 lines.
2. Choose a held-out test split (every fourth PR by number, as `review-eval.md` says) and rerun v1 and v2 on it.
3. Re-judge the repeat findings with the Claude judges after the budget rolls over, and use the consensus rule again.
4. Keep a change table here: every prompt change gets a row, its dev and test numbers, and the decision.

## Caveats

- The judges are lenient: most candidates read as substantive, so the nit filter removes less than it should.
- Matching uses line windows; reviewer comments were made on earlier commits, so recall is probably understated.
- Judges and reviewers share the same two providers, so a model may favour its own style.
