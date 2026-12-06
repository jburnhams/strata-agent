# Review eval: what should the reviewer want to find?

The first back-test ([`review.md`](./review.md), "First back-test") scored the reviewer against every inline comment a human or bot left, and recall was 2-5%. That number mixes two questions: **which comments are worth finding** (the target) and **does the reviewer find them** (the score). This eval separates them. It follows agent-design's Suite 3 recipe ([`spec/eval.md`](https://github.com/jburnhams/agent-design/blob/main/spec/eval.md)): a golden set built from reviewed PRs, scored by matching.

## Hypotheses (stated before any run)

- **H1** Most existing comments are nits or style (naming, wording, formatting) that the reviewer should skip; the worth-finding set is a minority.
- **H2** Recall on the worth-finding set is higher than the 2-5% on all comments, because the prompt already excludes nits.
- **H3** A prompt revision aimed at the misses (below) raises recall on the worth-finding set without lowering precision by more than 5 points.
- **H4** Model choice matters more for finding than diff format (the first run: format moved recall by 1 point, model by 3).

A hypothesis is *confirmed* only with the numbers in the result table; with n below 100 comments per class it is reported as `exploratory`.

## Corpus

The 20 merged PRs of the first back-test (4 strata-agent, 5 strata-python, 4 strata-react, 6 strata-models; 192 inline comments). Comments are the unit. Hold out 5 PRs, chosen once before labelling by sorting PR numbers and taking every fourth, as the **test** split; prompt revisions are written only from the other 15 (**dev**).

## Step 1: label every comment (what to want)

Each comment gets one **class**, from the comment text, the diff hunk it sits on and the PR title only (never the author's later fix, so the label cannot leak what the reviewer should have seen):

| Class | Meaning | Worth finding? |
|---|---|---|
| `bug` | wrong behaviour on some input or platform | yes |
| `security` | trust, secrets, injection, permissions | yes |
| `robustness` | missing handling that fails in practice (races, cleanup, timeouts) | yes |
| `contract` | breaks a documented rule or an API/compat promise | yes |
| `test-gap` | a behaviour the change adds that no test covers | yes, lower weight |
| `design` | structure or naming that affects later change | no (reported separately) |
| `nit` | wording, style, formatting, preference | no |
| `question`/`praise`/`noise` | not a finding | no |

Label with **at least two models from two providers** (one Claude, one Gemini, paid API keys, a temperature of 0, the same prompt) and keep a third as tie-break. Report agreement per class as Cohen's kappa between the two labellers. A comment is worth finding when both agree on a "yes" class, or the tie-break does. Disagreements go to Jonathan as a short list; he decides them. Record the model ids, the date, the prompt text and every raw label in the results folder so the labelling can be re-run.

## Step 2: score the reviewer (does it find them)

Run the review pipeline in dry-run mode over the corpus with each reviewer model (at least one Claude and one Gemini) and `numbered` diffs. A finding **matches** a comment when it is on the same file, within 5 lines, and a judge model says they describe the same defect; the judge is a different model from the one that produced the finding, and 20% of matches are checked by hand. Report, per reviewer model and split:

- recall on worth-finding comments, per class, with the count behind it;
- precision (findings that match a worth-finding comment);
- **unmatched findings** read by hand: real defects the humans missed are credited, noise is counted;
- tokens and cost per PR, and wall time.

Use bootstrap confidence intervals over PRs (the PR is the unit of independence, not the comment). Say plainly when intervals overlap.

## Step 3: refine the prompt on dev, confirm on test

Read the **misses** on dev: worth-finding comments the reviewer did not raise. For each, say why: not noticed, noticed and filtered by the posting rules, or out of reach of the tools (needed a check run, or a file it did not open). Change the review prompt or the tools to address the cause, one change at a time, re-running dev after each, and keep a table of change, dev recall and dev precision. Do not tune on test. Run the final prompt and the original once on test and report both. Reject a change that raises recall only by raising low-severity findings.

## Write-up

`docs/review.md` gets the final table and the decision (default model, prompt, what the pipeline wants to find); the raw labels, matches and run records go in a results folder outside the repository if they quote PR text from private repositories, with their path named in the write-up. Limitations to state: one corpus from one owner, hand-checked matching, labellers from the same two providers as the reviewers (a model may favour its own style), and low n per class.
