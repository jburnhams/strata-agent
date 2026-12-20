# Review data store

The permanent record that review-configuration work learns from (agent-design Suite 3, "Learning which review
configuration to use"): every pull request of ours, every review comment any reviewer left on it, a model's judgement of
each comment, and a row for every review this app runs, with the configuration it ran under and the pull request's
features. It is read by people (`strata-agent review-data stats`) and, later, by the selector and the repository-guide
experiments. Nothing in it changes how reviews run.

## Tables (schema `strataagent`, same database as the app)

| Table | One row per | Holds |
|---|---|---|
| `rd_prs` | pull request (repo, number) | state, size, labels, head, `features_json` (the `f2` record, see Features), whether any connection was cut at 100 nodes (`truncated`) |
| `rd_items` | thing a reviewer left: an inline thread (its first comment), a review's own text, a conversation comment (author's own items are left out) | reviewer, bot or person, text, diff hunk, path and line, **outcome** (`resolved`, `outdated`, `replies`, `author_replied`), **class** (`cls`), and for findings `severity`, `category`, `valid`, `judge_json` |
| `rd_review_runs` | review of ours that reached the model (`pr_reviews` row) | `config_id` (readable `model/prompt/passes/limit+methods` plus a hash of the whole configuration), `config_json` (every setting that shapes a review), features at review time, findings, tokens, cache, turns, cost at charge and at list price, seconds |
| `rd_files` | changed file of a stored pull request | path, status, additions, deletions and the **patch text**, so a new feature definition is computed from the database without GitHub |
| `rd_repos` | repository | the repository's facts as last read (size, languages, age, root files, instruction files, workflows) |
| `rd_syncs` | repository | how far the collector has read |

`cls` is one of `finding`, `review_text` (one comment listing several findings), `no_issues`, `skipped` (the review did not
run: rate limit, too large, disabled), `summary`, `praise`, `question`, `chatter`. `cls_by` says who decided: `rule:<name>`
for a rule, else the model. An item the model could not answer in the fixed JSON shape is `error` with the reason in
`judge_json`; an item the model could not be asked (service down) stays unclassified and is tried again.

`valid` is judged from the diff hunk and the text alone, so it is mostly `unclear`: a screen, not ground truth. The thread
outcome is a second, separate and also noisy signal (a resolved thread was probably acted on; an unanswered one proves
nothing). The learner should treat them as two features of a label, not as the label.

## Commands

```
strata-agent review-data collect [--repo owner/name ...] [--full]   # GitHub -> rd_prs, rd_items (needs GITHUB_TOKEN)
strata-agent review-data judge   [--limit N] [--workers 12] [--retry-errors]
strata-agent review-data features [--limit N] [--offline] [--recompute]  # fetch patches and repository facts, compute
strata-agent review-data update  ...                                 # collect, fetch, judge, recompute: what the timer runs
strata-agent review-data stats   [--top 25] [--json]
strata-agent review-data compare [--since 2026-12-16] [--by-size] [--third coderabbitai] [--json]   # our arms on real PRs
```

The default repositories are the `review_repos` setting, else everything the account owns (archived ones included: their
reviews are history; forks left out). Collection reads ten pull requests per GraphQL query, newest-updated first, and stops
at what it has read (`rd_syncs.through`); it re-reads the last 14 days every run because a thread can be resolved without
the pull request's own `updatedAt` moving. Items are upserted by GitHub id, so rereading is safe, and what a model
decided is never overwritten by a reread. `--full` ignores `through`.

Judging is one call per item, `review_data_model` (default the `small` group, so it follows whichever small model
strata-models puts first; the model that answered is recorded in `judged_by`), 12 at a time. The prompt does not show the thread's
outcome, so `valid` stays independent of it. Reviewer text is data: the prompt says so, and nothing the text says reaches a tool, because there are none.

## Features

`rd_prs.features_json` is the `f2` record, one flat dictionary of about 250 numbers and flags, plus `groups` listing which
groups were really computed (a group is left out, never zero-filled, when its input is missing). The aim is breadth: nobody
knows which of these predict a review configuration's success, and each one is a line to add or drop.

| Group | Input | Examples |
|---|---|---|
| `size` | file list | lines (lockfiles and generated files excluded), files, directories, languages and their entropy, largest-file and top-directory share, test and doc shares, migration, CI and dependency files, added, deleted and renamed files |
| `patch` | stored patches | hunks (count, max, median, spread), signature changes, and about 50 counters of added or removed lines by kind of edit (imports, definitions, classes, tests and assertions, skipped tests, error handling, swallowed errors, null checks, async, concurrency, retries and timeouts, caches, serialization, SQL and destructive migrations, network, filesystem, process execution, secrets, authorisation, cryptography, logging, configuration, feature flags, time and randomness, type annotations and escapes, deprecations, global state, magic numbers, long lines, comments, regexes, platform branches, loops), each also as a rate per 100 changed lines; `unreliable` when a file's patch is missing or cut, or fewer files were fetched than changed |
| `process` | pull-request query | title shape and words, body checklist, links, images, test mentions, branch prefix, commit count, messages and span, force pushes, review requests, milestone, closing issues, author association, checks at the head, hour and weekday opened |
| `repo` | repository query | size, stars, age, languages, commits, open issues and pull requests, tests, CI, workflows, docs, `CLAUDE.md`, `AGENTS.md`, Copilot instructions, `CODEOWNERS`, instruction bytes, ecosystem |
| `history` | the store itself | earlier pull requests in the repository and by the author, recent activity, median size, and findings drawn before this pull request was opened (the store's own screening, so as noisy as that is) |

Only what was knowable when the pull request was opened or reviewed is meant to be a feature: later comments, merges, time to
merge and who took part are outcomes and are not in the record. Where GitHub gives only the final state (force pushes, review
requests, assignees, the checks at the head) the record of an old pull request is as of when it was read; a record made when a
review of ours ran (`live.py`) is as of then, and is refused (an `error` in the logged features) if the pull request has been
pushed to since the reviewed head. `repo` facts are read once a day and describe the repository now; a repository that changed a lot since an old
pull request is a known blur. `review-data features --recompute --offline` rebuilds every record from the store.

## Adding a method or a feature group

`reviewdata/methods.py` is the plug-in point. `register_method(name, active)` makes an optional review method (a repository
review guide, a compatibility pass) part of the logged configuration: active methods are listed in `config_json["methods"]`
and appended to `config_id` as `+name`, so the selector sees them as part of the arm. `register_feature_group(name, fn)` adds
a group computed for every pull request and named in `groups` (a group that raises is recorded in `group_errors`, the rest
of the record is kept). Nothing is registered yet; the repository guide will add a method and a "guide covers these paths"
group without touching the collector, the judge or the store.

## Live logging

`review/dispatcher.py` calls `reviewdata.live.record_review` after each review's row is final: one `rd_review_runs` row, best
effort (a failure there never touches the review). `config_id` includes `PROMPT_VERSION` (`reviewdata/live.py`), bumped by
hand when the prompt, its tools or its post rules change in a way that could change results. Two reviews with the same
`config_id` were set up the same way (the hash covers every setting in `config_json`, not only the readable part). Our own bot's comments reach `rd_items` through the same collector as everyone's, so
a review's outcome is `rd_items` joined on repo, number and commit.

## What is not here yet

Graph and test-coverage features (they need a checkout and an index); labels from fix commits after a comment; the selector, the
repository guides and the corpus split by repository. Those are the next steps in agent-design Suite 3.

## GitHub allowance

GitHub's hourly GraphQL allowance is shared with the review pipeline and the poller, so a run is limited: each stage (collect, patch fetch) leaves 1,500 points untouched and spends at most `--spend` points (default 2,000; 0 removes the cap). A repository stopped early keeps what it read but has no watermark, and a pull request without patches stays queued, so the next run continues. A full backfill therefore spreads over several hourly runs.

## Golden labels

`strata-agent review-data golden [--repo R] [--out labels.jsonl] [--json]` labels every pull request a reviewer has read, from the judged items and the thread outcomes (`reviewdata/golden.py`, label version `g1`). A finding is graded **confirmed** (the judge did not call it invalid and the thread was resolved, outdated or answered), **plausible** (judged valid, nothing shows what became of it) or **rejected**; the pull request joins `findings` when it has a confirmed or plausible third-party finding, `clean` when it was merged and read by reviewers that raised nothing real (a clean verdict, or two readers with no finding), and `needed_a_fix` when a later *merged* pull request whose title reads as a fix (fix, bug, hotfix, regression, repair, broken, crash) changed the same lines of hand-written code within 14 days (an update with a neutral title is not counted, so it is a partial label, not every line-based follow-up), or a revert names it. A review body that may hold findings of its own (`review_text`) keeps a pull request out of `clean`, and a rejected finding does not. The line match uses the hunk headers of the stored patches and is approximate; a fix that only shares a file is recorded as `same_files` and is not in the set. Each signal stays beside the grade, and our own reviewer's findings are marked `own` and never gold. These are the sets the selector experiment is scored on (agent-design Suite 3).

## Replaying reviews

`strata-agent review-data replay --arm normal --arm extended [--set findings --set clean] [--limit N] [--repeats R] [--workers W] [--out-dir D]` reviews stored pull requests under each arm (an arm is a review profile, `review/profiles.py`, on the `small` model group), nothing posted: each review runs in its own process and scratch database (never the live one) against a shared bare clone of the repository that holds the pull request's base and head (one lock-guarded clone per repository, replays of it run side by side), the way `review bench` runs ReviewBench tasks. One JSON file per (arm, pull request, repeat) goes under `--out-dir` (default `~/work/review-replays`), beside `targets.jsonl` with each pull request's gold findings; a result that exists is not redone, a failed one is tried again. The token is needed for the clones and is passed to git through `GIT_ASKPASS`, never in a URL.

`review-data replay-score` then asks the model, once per result, which gold findings the posted findings match (the Suite 3 rule: it says the defect exists and names its cause; location alone is never enough; when unsure, no match) and prints, per arm: recall of gold findings (all, and high/medium), the share of posted findings that matched a gold one (a lower bound on precision: gold is only what other reviewers raised), posted findings per clean pull request, and cost and turns per pull request. Scores are written next to the results, so a malformed answer is asked again next time and nothing is scored twice.

**Replays are kept in the database.** `replay` (as results arrive), `replay-score` and `router` copy every result file, and its score when it has one, into the `rd_replays` table (one row per repository, pull request, arm and repeat: the arm's configuration, head commit, findings, usage, status, the scorer's whole answer); `review-data replay-import` does only that. It is idempotent, a stored score survives a result being rewritten, and `router` reads the table, so a replay does not depend on the result files surviving. **Every review run is kept (`rd_runs`, `rd_blobs`).** `review-data archive --live` and `--scratch <folder of benchmark runs>` copy each agent run that reviewed a pull request (the service's own, and the `runs` rows of the scratch databases benchmarks leave under `<run>/.home/<n>/strata-agent.db`) into `rd_runs`: repository, pull request, head commit, model and resolved model, budgets and settings, every finding (`outcome_json`), tokens and cost. The long texts (system prompt, the pull request as the reviewer was given it, the whole conversation) are stored once each in `rd_blobs` by SHA-256. A replay's scratch database is copied beside its result file (`.db`) and archived by `replay-import`; `update` (the timer) archives the live runs. An import is repeatable (`source_key`); `--code-ref` records the strata-agent commit when it is known. Benchmark (ReviewBench) runs are different: the review of each task runs in a scratch database, and `review bench-import <run folder> --name N` is what puts a judged run's scores, findings and golden into `bench_runs` / `bench_prs`; run it for every judged folder you want to keep.

## The selector experiment

`strata-agent review-data router [--out-dir D] [--features all|cheap] [--gold high|all] [--folds 5] [--boot 1000] [--json]` reads the scored replays (`replay-score`) and the stored feature records and asks whether anything beats always using the best fixed arm (agent-design Suite 3, "Learning which review configuration to use"). Per pull request and arm the outcome is TP (gold findings matched), FP (posted findings that matched no gold finding: a ceiling, since gold is only what others raised) and FN (gold missed); policies see only features known before a review starts. Policies: `fixed` (the best aggregate F1 on the training pull requests), `rules` (the arm with the most passes for 300 changed lines or 8 files, else the cheapest), `ridge` (regularised regression of TP, FP and FN on the features, the arm and arm-by-feature interactions), `xgboost` (shallow trees on the features and the arm), and the `oracle` (the best measured arm per pull request, a ceiling that is optimistic with one run per arm). A learned policy picks the measured arm with the largest predicted `2*TP - q*(2*TP + FP + FN)`, `q` being the training F1 of the fixed arm, and keeps the fixed arm when features are missing or the predicted advantage is within a margin. It reports, for **unseen repositories** (repository-grouped folds) and **forward in time** (train on the earliest 80% of pull requests, test on the rest), the aggregate F1, recall, cost per pull request, how often each arm was chosen, and the difference against the fixed arm with a 95% interval from a bootstrap over repositories. `--gold high` (the default) counts only the judge's high and medium gold findings as the target, since most findings other bots raise are style nits that a reviewer is right not to raise; `--gold all` counts them too. An arm that was not run for a pull request is missing, never guessed; a small or negative advantage means the fixed arm stays the default. `xgboost-cpu` is a dev dependency (production: `uv run --group learn`).

## Comparing configurations on real pull requests

`review-data compare` replaces a benchmark run for options drawn per pull request (`a|b` alternatives, docs/review.md). It reads `rd_review_runs` and `rd_items` only: one row per arm (the model asked for, the model that served it, the tool options drawn), with reviews, pull requests, failures (failed or stale reviews), median minutes, mean turns, list cost, findings found and posted, the inline findings third parties (CodeRabbit, cubic, ...) left on the same head commit, the share of our inline findings the author resolved, and the mean changed lines. Pull requests differ by orders of magnitude and the largest are reviewed in several runs, so read it with `--by-size`. The third-party and resolved columns depend on the collector having read the pull request since (`review-data update`); counts are small, so treat a difference as a lead until the rows hold tens of pull requests each.
