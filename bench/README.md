# ReviewBench driver scripts

The scripts that ran the review agent's experiments (2026-12), kept here so a run can be repeated. They drive
[ReviewBench](https://github.com/review-bench/ReviewBench) (a local checkout, `REVIEWBENCH`, default `~/code/reviewbench`) with `strata-agent review bench`.

**Policy (2026-12-16):** no more evaluation runs on reviews: free tokens are gone and new options are tried on real pull requests instead
(alternatives `a|b` in a setting, compared from `rd_review_runs`; docs/review.md, "Staged tools and alternatives"). Use these for a one-off reproduction
or a model comparison the owner asks for, on a free model group (`review bench` refuses a paid model without `--allow-paid`).

## Layout

Run from this directory; everything the scripts make is under `runs/` and `work/` (git-ignored).

- `<set>-indices.json`: the PR indices of a ReviewBench set (`dev`, `dev2`, `lang`, `tsp`, `big`, `held`; any other set name is the 25-PR test set).
- `runs/<set>-base/.work/repos` (`lang-base`, `big-seed`, `held-seed`): a seed of cloned repositories that each arm copies, so arms do not re-clone.
- `work/judge-repos`: the repositories the judge reads.

## Steps

1. `./arm2.sh SET NAME "EXTRA ARGS" PAR [CODE]` runs an arm: reviews every PR of the set that has no result in `runs/NAME` (`PAR` at a time), then judges it.
   `EXTRA` goes to `review bench` as given (`"--profile extended"`, `"--tool-shares History=50"`, `"--tool-reveal run_python=brief"`); `CODE` is the
   strata-agent checkout to run (default: this repository), so a frozen worktree gives an arm fixed code. The reviewer is `free:muse-ember-1.1-api`.
2. `fill4.sh SET NAME MODEL PAR [CODE]` reviews the PRs of the set that have no `ok:` in their log (so a stopped run resumes) and then judges the whole run again: it clears
   `runs/NAME-je/scoring` first, so a finished run is judged again from scratch. `judge-ember.sh NAME` is the judge step alone and `rejudge8.sh NAME` the same with up to ten
   tries (a PR with many findings fails the matcher's JSON now and then; a retry resumes from the checkpoint). Both judge with Muse Ember.
3. `./score.py runs/NAME-je [...]` prints precision, recall, F1, turns, cost per PR, cache share and the composite score (quality 75 %, efficiency 25 %).
   `./paired.py BASE ARM [ARM...]` is the paired comparison by PR (mean difference and t); `./bysize.py` splits it by PR size, `./by_language.py` by language.

Judge noise is about two recall points, so only differences well above that, on the same code, mean anything; cost compares only between runs on the same code
(cache hit 93 to 95 %).

Do not edit the checkout an arm is running from while it runs: freeze it as a worktree first.
