# Reviewing GitHub pull requests

`strata-agent review` reviews GitHub pull requests with the Keel review pipeline of agent-design ([`spec/review.md`](https://github.com/jburnhams/agent-design/blob/main/spec/review.md), [`spec/forge-on-keel/`](https://github.com/jburnhams/agent-design/tree/main/spec/forge-on-keel)), using GitHub as the provider where the design's examples use Bitbucket. One review is one pipeline run bound to one head SHA. Code is in `src/strataagent/review/`.

```bash
export GITHUB_TOKEN=...                       # read PRs; also needed to post (never a setting, never in the repo)
strata-agent set review_repos octo/app,octo/lib
strata-agent review run octo/app#12 --dry-run # review one PR, record it, post nothing
strata-agent review poll --post --max 5       # review every new head across review_repos, post the reviews
strata-agent review list                      # what was reviewed, how it ended
```

`review_passes` (default `1`; 2 or 3) is how many independent review passes are pooled into the one review (`review/passes.py`, `docs/review-prompt-changes.md`, "Review passes"): two passes found about six points more of the known defects on ReviewBench for about twice the cost, and a third found no more. A follow-up review is always one pass. When `review_model` is a group, each later pass prefers a model of the group that no earlier pass ran on (`small:-<model>`, strata-models `docs/routing.md`, "Models to avoid"): another model misses different things. It is a preference only: a group with nothing else available, or a named model, reviews every pass with the same model. Each pass's outcome keeps `served_by` and `avoid`, so the passes that did get another model can be compared with those that did not.

`review_max_comments` (default `15`, from 10; a whole number to 100, or `none`) is the most comments one review posts; what is over it is held back and counted. **Profiles** (`review/profiles.py`): `normal` is one pass and 15 comments; `extended` is two pooled passes and no ordinary-comment limit, each part raised recall on ReviewBench (the two together are not yet measured as one live run). Each pass is held to 15 findings by the completion gate, so the limit only binds above 15 with several passes or reviewers. `review bench --profile extended` still selects the profile explicitly; `--passes` and `--max-comments` override.

`review_profile` is `normal` (default), `extended`, or `normal|extended`. With both, `review_profile_weights` is two non-negative integers (`75,25` by default), selected in that order using exact intervals. The `review-profile` draw is keyed only by repository and PR number, independent of model and tool draws and stable across heads, workers, retries and resumes. The default selects normal deterministically: **no live traffic is enabled by the allocator's presence**. Enabling an extended proportion requires a separate owner decision covering eligible repositories, proportion and budget; no such activation or live quality measurement has been made. A normal-only runtime with custom pass, comment or split settings preserves those settings and is recorded as a custom legacy observation rather than rewritten into a named arm. An explicit model selector remains independent of profile selection.

Before checkout or model work, admission seals the assignment and complete behavior configuration into the pipeline input and each reviewer's `RunSpec.context` (`review/policy.py`). Automatic follow-ups inherit that configuration without a new draw; explicit retakes keep cohort identity but may deliberately use the caller's configuration. The large-PR path retains its existing split and comment cap regardless of either profile.

`review_post` (default `false`) decides whether reviews are posted when neither `--post` nor `--dry-run` is given. The owner's decision of 2026-12-06 is to post from the first version; the setting stays `false` until the token and `review.json` are in place on the machine that runs it.

## What a review does

| Stage | Kind | What it does | Code |
| --- | --- | --- | --- |
| `context` | deterministic | Reads the PR, **checks out the exact head SHA** (a blobless fetch by SHA, verified with `rev-parse`), computes the merge-base, builds the diff, gathers earlier reviews and threads | `pipeline.py`, `diff.py`, `envelope.py` |
| `review` | agent | Read-only tools over the checkout; ends with `Complete(findings)` through the completion gate | `tools.py`, `findings.py` |
| `post` | deterministic | Reads the PR again; if the head moved, posts nothing. Holds back repeats and low-confidence findings, rewrites outbound text, posts one `COMMENT` review on the head SHA | `post.py`, `outbound.py` |

`dispatcher.py` decides which heads to review. The key is `(repo, number, head_sha)` in the `pr_reviews` table: polling twice, or restarting, never reviews one head twice; a push is a new head; an unfinished older head is marked `superseded`. Drafts, bot authors and fork PRs are recorded as `skipped` with the reason. `--bots` includes bot authors; forks are skipped because a review runs checks on the code. A re-review of the same head is `review run --force` (the old row is kept as `replaced`).

## Tools the reviewer has

| Tool | Does | Limits |
| --- | --- | --- |
| `ReadFile(path, start_line, end_line, lines, match, context, from, to, raw, at)` (`path` or `paths` may be globs) | the file at the head commit (`at: base` or a commit, tag or branch for another revision), every line numbered; `match` shows only matching lines with context; `from`/`to` read a block between two patterns; `raw` drops line numbers; `reads` takes several windows | confined to the checkout (no `..`, no `.git`, no symlink out); 400-line window; 2 MB; binary refused |
| `Grep(pattern, paths, glob, exclude, fixed, ignore_case, word, output, only_matching, multiline, before, after, context, function, at)` | `git grep` over the tree (Perl-style escapes such as `\d` work), `path:line:text`; `output: files` or `count`; `at` searches another revision; `patterns` takes several searches | no pathspec magic; 50 matches by default, 200 at most; 400 characters a line |
| `ListFiles(path, pattern, at)` | one folder, files with sizes; with `pattern` (a glob) every matching file in all folders | 300 entries; 200 matches |
| `History(path, lines, sha, search, code, scope, at, since, author, limit)` | commits of the repository or of a path (following renames); blame of `lines`; one commit (`sha`); search by message or by added/removed text; `scope: pr` for this PR's own commits | blobless clone: blame and `code` fetch contents on demand, 30 s limit; 12,000 characters |
| `FileDiff(path, context)` | the PR's change to one file with up to 60 lines of context | 14,000 characters |
| `RunCheck(name)` | a named compile, type check or test run on a scratch copy of the tree | only checks named in `review.json`; see below |
| `Complete(status, summary, findings)` | ends the review | refused until every finding is in a changed file and well formed (the gate) |

**Repeated reads.** `ReadFile`, `Grep`, `ListFiles`, `Definition`, `Outline`, `History`, `FileDiff` and `Dependency` set `ToolSpec.note_repeats`: the same call again, answering exactly what an earlier one did, gets a one-line "already shown at turn N, unchanged" while that earlier answer is still whole in the conversation (`engine._shown_before`). The call still runs, so anything changed is shown; a result compacted away is shown again. Not for errors, answers with pictures or of 300 characters or fewer, or tools that run code. A `ReadFile` window whose lines are all part of an earlier, wider window of the same file and revision is noted the same way. An agent over ACP is noted before the result is handed to it (noted later, its conversation no longer matched and it was started again), and only once for each call, since what it has dropped from its own context cannot be seen: asking again shows it.

**No shell.** agent-design gives review roles no `Bash` ([`spec/review.md`](https://github.com/jburnhams/agent-design/blob/main/spec/review.md) §2): a model that can run any command on a machine that holds tokens, reading a PR anyone could have written, is the confused-deputy case the design avoids. The need behind "read other files and run the build" is met two narrower ways: reads go through confined tools, and builds go through `RunCheck`, which runs only the commands the machine's owner wrote in `~/.strata-agent/review.json` (never anything the PR or the model supplies), with no shell, in a copy of the tree without `.git`, with a timeout, a minimal environment (only `env_pass` variables) and, where the OS allows, no network (`unshare -rn` on Linux). Where the network cannot be cut off, `RunCheck` refuses unless `require_isolation` is `false`. **Not isolated further than that**: a check still runs as the user, so list only commands you would run on a stranger's branch. This is the gap that FEAT-WORKSPACE-BINDING (a sandbox per run) closes; until then it is the owner's risk, stated here.

`review.json` (see `review/config.py`):

```json
{ "mention_allow": ["ada"],
  "repos": { "octo/app": {
    "conventions": "Docstrings say why, not what.",
    "checks": { "compile": { "argv": ["python", "-m", "compileall", "-q", "src"], "timeout_s": 120 } } } } }
```

## Formats

Two choices are options so the back-test can decide them, not arguments:

- **Diff** (`review_diff_format`): `numbered` prefixes each new-file line with its number (PR-Agent's idea; findings must cite new-file lines, so the model need not count), `unified` is git's own text. Default `numbered` until the back-test says otherwise. Either way: `-U5 -M --no-ext-diff` from the merge-base, whitespace kept, generated files, big changes to data files (`.json`, `.jsonl`, `.ndjson`, `.geojson`, `.ipynb`, `.csv`, `.tsv`, `.dat`, `.txt`, `.html`, `.htm`, `.svg`, `.asm`, `.orig` with over 300 changed lines or 20,000 characters; `FileDiff` and `ReadFile` still read them and findings can anchor to them) and files over 800 lines elided with a visible reason, and the largest files elided past 150,000 characters.
- **Tool results**: `ReadFile` and `FileDiff` number lines (`ReviewWorkspace.numbered`); `Grep` is `path:line:text`.

Everything a stranger wrote (title, description, other people's comments) is wrapped in `<external nonce="...">` with a random nonce per run; the instructions say that this, every file and every tool result is data, and that text steering the review is itself a `security` finding.

## What the PR shows while it is reviewed

When reviews are posted (not a dry run, not a history run), the poller reacts 👀 to the PR and writes one conversation comment (marked `<!-- strata-agent-review-status -->`, edited in place; a follow-up review of a later push writes its own comment, marked with the head's full SHA, so it appears at the bottom of the timeline and the earlier review's comment stays as it was) that says which head is being reviewed and by which model, then is edited at most every 20 seconds with the tool-call count and the latest tool. When the review ends the comment becomes the outcome ("N comments posted in the review above", "nothing to post", "not reviewed: ...", or "did not finish ... it will be tried again"), followed by a line of what the review took (tokens by type, the cache read and write shown inside the input; cost, as `$X charged, $Y at list price` while a model is free or discounted; turns; wall time) when it reached the model, and the 👀 is removed. The findings themselves stay in the review, because GitHub only anchors line comments to a review. Every call here is best effort: a failure is logged and never fails the review. The status comment is left out of the reviewer's own context (`status.MARKER`). Code: `review/status.py`.

## The Reviews page

`/strata-agent/reviews` in the app lists every PR head the poller looked at, newest first: the PR, its status (done, skipped with the reason, failed, running...), the commit, how long ago, the comments posted of the findings made (linking to the GitHub review), the turns, the cost charged and at list price, and a link to the review agent's transcript. It is read a page at a time (`GET /api/reviews`, the shared `Page` shape; the cursor is the id of the last row (`strata_python.db.keyset`), so it pages in the same order whatever the sort and a row added meanwhile repeats nothing). Filters (repository, status, search over the repository, the reason or the commit, and `?number=` for one PR) and the sort (updated, first seen, repository, number, status, findings, comments posted, cost) are held in the URL, so a view can be linked. Attempts a later row took over (`replaced`, `superseded`) are left out unless the status filter asks for them. `GET /api/reviews/summary` gives the counts and the repositories the filter bar uses. Code: `review/listing.py`, `paging.py`, `web/src/screens/ReviewsScreen.tsx`.

A failed review has a **Retry** button: it marks the row `requested:` and the poller's next pass runs it again from where it failed, whatever its age and earlier retries (`POST /api/reviews/{id}/retry`).

## The Checks tab

With the GitHub App's **Checks: Read & write** permission the review also shows as a check run, `strata-agent review`, on the PR's head commit: in progress with the tool-call count while it runs, then completed. A review with comments is `neutral` with an annotation on each posted finding's line (blocker, major, minor as failure, warning, notice level), a clean review is `success`, a PR it does not review is `skipped`, and one that did not finish is `neutral`. It is never `failure`: a review is advice and must not hold up a merge. With `review_details_url` set (`strata-agent set review_details_url https://host.example/strata-agent`) a running review's check has a **Details** link from its first tool call on (so the review can be followed live), and a finished review's keeps it, and the status comment a matching line, to the review agent's run page in this app (`/runs/<id>`: the transcript of every turn, tokens, cost and the event ledger). Check runs need an App token (a personal token cannot create them). Without the permission the first call is refused (403) and check runs are skipped for that process; comments and reviews carry on.

## Posting as a GitHub App

`GITHUB_TOKEN` decides who the reviews and the status comment come from. On omarchy `~/.local/bin/strata-agent-app-token` (dotfiles) mints a one-hour installation token for the review GitHub App from `~/.config/strata-agent/review-app.pem` and `review-app.id` and prints it with the bot's login (`name[bot]`); the poll script uses it when the key is there and falls back to the `gh` login when not. An installation token cannot read `/user`, so the poll hands the login over in `STRATA_AGENT_GITHUB_LOGIN`, which is how the status comment finds its own earlier comment and 👀, and which also makes `owner/*` list the repositories the app is installed on (an installation token cannot call `GET /user/repos`). The app needs Pull requests (write), Issues (write: the 👀 and the status comment), Contents (read) and Metadata (read), installed on all repositories.

A PR the poller sees and does not review gets the same comment, saying why ("Not reviewing `abc1234` (automated): it is a draft; it will be reviewed once it is marked ready for review", a bot author, a fork, too large, only dependency files (documentation-only PRs are reviewed since 2026-12-16), or a head from before polling began), so no PR it has looked at is silent. A head skipped as a draft is reviewed when the PR is marked ready, without a new push. Heads skipped before this existed (or in a dry run) get the comment on the next posting poll (`pr_reviews.noted_at` records it, 30 PRs a pass); only open PRs touched since `review_since` are covered.

## When a review fails

A review that fails on something outside it (strata-models or a provider down, an expired token, GitHub refusing the post, a pass killed) is marked `infra_failure` and taken again by the poller five minutes later, up to three times, **from where it failed**: a failed post is run again with the findings already made (no model call); a failed agent run is continued by a new run that takes over its conversation (one more turn, not the whole review). After three such carry-ons a full retry from the start takes over. Reviews that fail some other way are not taken again by the poller; run `strata-agent review run <repo> <number> --force` to take the head again. An attempt that stopped without finishing leaves its check "in progress"; the next attempt completes it ("Stopped before it finished").

## Findings and the completion gate

A finding is `path`, `line`, optional `end_line`, `severity` (blocker, major, minor), `category`, `title`, `body`, `evidence`, `confidence`, optional `suggestion`. `Complete(done)` is refused (and the model told why) unless `findings` is present, at most 15, each well formed, in a changed file and not a duplicate. A line the diff does not show is not refused (2026-12-28): it moves to the nearest shown line within 5 (the body says the real one), else the finding goes on the file, and a range end that cannot be posted is dropped. On a follow-up a non-blocker outside the delta is kept in the outcome as `out_of_scope` and not posted. This is the design's completion gate (`completion.checks` in its schema).

## Posting

One review per head, event `COMMENT` (never approves or blocks), bound to the head SHA that was read. Held back: findings that repeat an existing comment (same file, within three lines, mostly the same words, whoever wrote it, including CodeRabbit), `low`-confidence findings that are not blockers, and anything over the comment limit (`review_max_comments`, default 15; `none` for no limit). A review with no postable finding still posts its summary ("No findings.", `post_clean` in the runtime, default on) so the author sees that it ran and what it could not check. If GitHub refuses a line comment (422) the same findings go in the review body. Every string passes the **outbound text check** (`outbound.py`): mentions broken unless allowed, closing keywords broken, CI directives removed, slash-command lines put in code, and a disclosure line first.

## A review that was cut off carries on

A review's row (`pr_reviews`) is linked to its pipeline run as soon as the run exists, not when it ends. If the process dies (a restart, a crash), the row stays `running` with the run it started. A poll that finds such a row two hours stale (`INTERRUPTED_AFTER`) does not review the head again from the start: it carries the pipeline run on (`pipelines.advance_pipeline`), and the agent run resumes from its ledger at the turn it had reached. If the agent run still holds a live lease (another process is waiting on the model for it) the row is left `running` and nothing is recorded. `--force`, a new head and a retry after an infrastructure failure still start a fresh review; the settings of a resumed review are those of its agent run, not the current ones. The benchmark entry point does the same in its own database (`review bench` after a kill resumes the task and clears the dead process's lease), which is how `review-data replay` survives a restart: each replay keeps its working folder under `<out-dir>/work/` until it ends.

## The review queue

Looking and reviewing are separate. `review enqueue` (the one-minute check for the repositories that changed, and the 30-minute full pass) only reads the PR listings and adds every pull request with a head to review, or a mention to answer, to the queue (`pr_review_queue`: one row per PR, never per head), saying so on the PR ("Queued for review ... N PRs ahead of it"). It never waits for a free slot and starts no review. `review work` is one review slot: it takes the oldest queued PR, reads it again, and reviews the head it has *then*, so pushes while it waited cost nothing and nothing is reviewed twice (`dispatcher.review_pr` still checks the head, drafts, forks, size and the review start). A slot keeps taking PRs until the queue is empty (or `--max`, 12 by default, a bound on spend) and then ends.

A PR pushed to while a slot is reviewing it is marked `again`: when that review is over (or the slot died, or its take failed) the PR goes to the back of the queue. A slot takes a PR only once it has settled (`review_settle`, 120 s unpushed): one still being pushed to goes back at the end, and the slot ends (the next one starts a minute later), so a burst of commits is reviewed once. A claim is a lease (ten minutes, renewed every minute while the review runs): a slot that dies leaves its row claimed and any slot takes it again once it has lapsed, and the review it left running is carried on from its ledger; a PR whose take fails outside the review (GitHub or the database refusing) goes back, and is dropped after three takes (the next poll adds it again if it still needs a review). A PR closed or merged while it waited is dropped without a row or a comment. `strata-agent review queue` lists the queue.

A review whose agent run finds no plan allowance left (`docs/acp.md`) does not hold its slot: the run goes back to `queued`, and the PR stays in the queue with a `not_before`, until when no slot takes it. The review is then carried on from where it stopped, unless the PR has since been closed or pushed to, in which case it ends `stale` (what it found could no longer be posted) and the new head is reviewed as usual. A review run by hand (`review run`, a mention) waits in place instead.

`strata-agent-review-slots` starts one slot (a transient unit) per waiting PR up to `STRATA_AGENT_REVIEW_SLOTS` at once (8 by default; a review is mostly waiting for the model). `review poll`, which looks and reviews in one pass, is kept for one-off use. Code: `review/queue.py`, `dispatcher.enqueue_pass` and `dispatcher.work`.

## Follow-up reviews (new commits on an already-reviewed PR)

These wait to be asked unless `review_auto_followup` is `true` ("Reviews that wait to be asked", below).

When a PR receives new commits after a completed review (`PrReview.status == "done"` on an earlier head SHA), `review/followup.py` switches the pipeline into a compact follow-up session (agent-design `spec/review.md` §3a, §7 and §11d):

- **Interdiff & rebase safety:** the context stage fetches the previous reviewed head and checks ancestry (`merge-base`). If it is still an ancestor, only the interdiff (`last_head..head_sha`) is sent in `<incremental_diff>` (keeping prompt size proportional to the new commit rather than the whole PR; the reviewer can still call `FileDiff` or `ReadFile` when it needs broader context). On a force-push/rebase, `<incremental_diff>` is omitted (`rebased="true"`) and the review falls back to full scope.
- **Zero-token skip:** if the interdiff is empty and no open bot-authored thread received a new reply, the review ends `skipped` with zero model calls.
- **Thread reconciliation:** open bot-authored threads (fetched via GitHub GraphQL `reviewThreads`, matching both REST `name[bot]` and GraphQL `name` logins) are classified into `code_changed`, `replied`, or `untouched`. Only `code_changed` and `replied` threads get `<code_then>` / `<changed_since>` reconciliation blocks; `Complete` requires `thread_updates` covering every one (`resolve_fixed`, `resolve_conceded`, `reply_standing_firm`, or `leave_open`). Replies pass the outbound text check, resolved threads call `resolveReviewThread`, and `pr_review_threads` enforces at most one `reply_standing_firm` per thread across all sessions.
- **Read before calling it fixed:** `Complete` refuses `resolve_fixed`, or a carried finding called `fixed` or `still_valid`, about a file this run never read. A resumed conversation's earlier reads are of the old head, so they do not count; a file renamed since is named by its new path; a follow-up that is not rebased (resumed or fresh) counts the lines its opening message holds: the diff since the last review, and the code around each thread's line at the head (`<code_now>`, 12 lines each side, 16,000 characters in all). The message names the files; a refusal for several places gives the one `ReadFile` call that reads them.
- **Anti-duplication & budgets:** `<review_state>` lists every open prior finding, `plan_post` also suppresses findings matching a prior finding's fingerprint (`finding_fingerprint`), non-blocker findings are gated to `<incremental_diff>` lines, and follow-up turns are capped at `FOLLOWUP_MAX_TURNS` (20).

### Reviews that did not post, and reviews asked for again

A review that finished its agent work but never posted (the PR was pushed to while it ran: `stale`; or a dry run) is the prior session too. Its findings are not thrown away: they go to the next review as `<unposted_findings>`, and the reviewer answers each one in `carried_updates` (`still_valid`, with its new line if it moved; `fixed`; `wrong`). What still holds is posted with the new findings (`followup_merge`). If no code changed since and nobody replied, no model is asked: the findings are posted as they stand.

When the earlier review was one reviewer (not a large pull request's group reviewers, not over `RESUME_MAX_CHARS`), the follow-up **resumes its conversation**: the earlier run's messages, then one message with what changed, so the reviewer keeps what it read and why it said what it said. Otherwise it is the compact follow-up as before. Open threads are measured from the head they were last settled at, which is further back than the latest review when that one never posted.

`review run --force` and `@<bot> re-review` take the head again as a second look at the same head: the earlier review is resumed with the threads and replies since, and new findings may be anywhere in the diff. `review run --force --fresh` reviews from nothing, as `--force` used to.

### Pushed to while reviewing: stop, keep what was read, continue

Waiting for a review of a head that is no longer the PR's head is wasted time (a large PR's reviewers took half an hour). `review/interrupt.py` wraps the reviewer's tools: at most every 20 s (`ReviewRuntime.watch_head_s`) it reads the PR's head, and once that has moved every tool result tells the reviewer to call `Complete` now with what it has checked, and the ending is marked `cut`. Worker and pass stages that have not started are skipped (`moved`). A worker or pass that failed on the model service (not one that ended blocked or out of turns) stops the pipeline instead of being recorded: it is carried on from its conversation, then the whole review is asked for again, so a review never posts with a reviewer's part of the diff silently unread (`pipelines.AgentStage.tolerate`). The merge stage records `coverage` (the files of groups that did not finish and whether the review was cut), the row ends `stale`, and the next review reads those files whole as well as the new changes (`unreviewed`, `CUT_NOTE`).

A follow-up whose scope (the interdiff plus the unreviewed files) is over the limits uses the large-PR split (`large.make_plan`, one reviewer per group of files). Each group gets its own thread reconciliation and the carried findings on its files; carried findings on files nobody touched stand as they are. `large_merge` unions the answers.

`NEW_FINDINGS_SCOPE` (`delta`, default; `anywhere`) says whether new findings must be on lines the new commits changed. It exists for the resume evaluation (results are in the pull request that added it): Anthropic reports that about 59% of later-round findings were in code that had been there since the first pass, so `delta` may cost recall.

### One mechanism, a few variants

Every review of a PR that has an earlier review goes through the same follow-up path (`find_prior_session` → `follow_up_context`); what differs is what the context holds:

| Trigger | Earlier review | Head | What the reviewer gets |
|---|---|---|---|
| New commits after a posted review | `posted`/`clean`/`all_held` | moved | its conversation (or compact state), the interdiff, open threads |
| New commits after an unposted review (pushed during it, or a dry run) | `stale`/`dry_run` | moved | the same, plus its findings as `<unposted_findings>` |
| Pushed during a review | in flight | moved | the review is cut; the next review also reads the unread files |
| `--force`, `@bot re-review`, retried | any finished | same | second look: its conversation, threads and replies since; findings may be anywhere |
| `--force --fresh` | ignored | same | a fresh review, as before |
| Reopened, or head already reviewed | any | same | skipped unless asked again (no special handling) |
| Large scope | any | any | the same, split by group over the scope |

## Reviews that wait to be asked

The poller and the queue start only a first review of a pull request under the size limits. Two kinds cost the most and wait for a request (owner, 2026-12-22):

- a **follow-up**: a later push of a pull request that already has a review (`review_auto_followup`, default `false`);
- a **large** pull request, one that would be split between reviewers (`review_auto_large`, default `false`; this also stops the `review_split_chars` split of a mid-size one).

The head is recorded as skipped and the PR's comment says how to ask: `@<bot> review`, from a login allowed to tag the bot (below). Later pushes to a reviewed pull request share one such comment. `review run` and the Reviews page's Retry are requests too. A request is for the head the pull request has when it is taken; the next push waits again. A requested review that fails or is interrupted is taken again without a new request. With `review_large` `false` a large pull request is skipped even when asked for.

A large or follow-up review that was asked for runs on `review_requested_model` (default the `free` group; owner, 2026-12-23), not `review_model`: it never switches up to a paid model when its context grows, and a follow-up starts its own conversation instead of resuming the earlier model's. `review run --model` overrides it; setting it empty uses `review_model`.

## Thinking effort

Reviewers (and a mention's question) are sent a thinking effort: `review_effort_free` (default `medium`) on a free group, `review_effort_paid` (default `low`) on any other model, a named model with a free fallback included (owner, 2026-12-23). Empty leaves the model's own setting in strata-models. Either can be alternatives such as `none|low|medium`: each pull request draws one, with equal chance, and keeps it for its passes and follow-ups (`none` is the least the model offers: `minimal` on OpenCode Helium, else `low`). The arm is `effort` in `rd_review_runs.config_json`; each model turn's event has the effort actually set.

**A group draws by findings (owner, 2026-12-28).** When `review_model` is an ACP group, the effort is not drawn per pull request: the group draws a member and an effort together, per run, weighted by what each (model, effort) found (`armodds.py`), and the run keeps both. The weight is the mean findings (at most 3 a review) of the last 14 days' first reviews, divided by a charge for effort (low 1, medium 1.25, high 1.6), so more effort must find enough more. An arm with few reviews is pulled towards the average (as 20 reviews of it), one with none has the average, with no data all are equal, and none falls below a tenth of the average. A member's chance is the mean of its efforts' weights times what its plan has left; OpenCode's member is still asked first. `strata-agent review odds` prints the chances. Findings are counted, not judged right or wrong. The effort of an agent run is in its turns' events, not in `config_json`, which has the pull request's draw; `none` is `low` on every agent. It was not measured: the recall figures in `docs/review-prompt-changes.md` were taken at each model's own setting.

## Tagging the bot (`@mention`)

`review/mentions.py` scans open PR conversation comments and inline review threads during `review poll` (opt out with `--no-mentions`) for unhandled `@<bot>` mentions (deduped in `pr_review_triggers` by `(repo, number, comment_kind, comment_id)`, bounded by `max_reviews` alongside new-head reviews, with failed or interrupted triggers retried on the next pass):

- **On-demand review:** `@<bot>` or `@<bot> review` reviews the current head if it has not already been reviewed (recording `skipped` with `already reviewed` otherwise); `@<bot> review --force` or `@<bot> re-review` forces a fresh review.
- **Read-only Q&A:** `@<bot> <question>` runs a short read-only pass (`ReadFile`, `Grep`, `ListFiles`, `FileDiff` only — no `Bash`, no `RunCheck`, no writes, capped at `QA_MAX_TURNS = 6` and `$0.50`) and replies in place (in-thread for inline comments, or in the PR conversation).
- **Prompt-injection & authorisation guards:** bots and fork PRs are always skipped; only logins in `review.json`'s `tag_allow` (defaulting to the repository owner) may trigger. Untrusted text is sanitized (zero-width/bidi characters, HTML comments, and hidden HTML attributes stripped) and wrapped in per-run nonced `<external>` blocks separate from `<trigger_question>`, and every reply passes `rewrite_outbound`.

## Not built

- The **second model** that validates each finding (agent-design `spec/review.md` §5) and the aggregation across specialists: the review is one agent, which the design's matched-spend rule makes the baseline anyway.
- **Webhook** triggers (polling only); the **fix** stage and `review-fix` pipeline; **delegation** (it posts as whoever owns the token); a sandbox for `RunCheck`; a web screen (the CLI and the run records are the interface).
- The post result records what the outbound text check changed under `rewrites`; it is not yet a run event.

## Large pull requests

Generated files and big data changes count towards neither limit (`diff.counted_size`). A pull request over 1,500 changed lines or 40 files used to be skipped (a diff that size ended one reviewer's token budget). Since 2026-12-11 it is reviewed (since 2026-12-22 only on request, above), unless the `review_large` setting is `false` (then it is skipped as before, with the same reason on the PR). `review/large.py` and `pipeline.worker_stage` do it:

- the context stage plans the read: the files in patch order are cut into as many runs as the diff has pages of about 60,000 characters (at most 8 groups); each file is in exactly one group; the plan, and the opening message minus the diff, are kept in the pipeline state;
- the single review stage and the extra passes do not run (`review_passes` does not apply). One `w<N>` stage per group does: the same prompt as a single review plus a paragraph saying it is reviewer N of M, its diff in pages (the first in the opening message, `DiffPage(page)` for the others), the list of every changed file with the group that reads it (a very large pull request lists the other groups' files by folder), and the same tools. The completion gate takes a finding only in the group's own files; the reviewer may read the other files and report where its own changed code breaks them. Its turn budget is 40, and 15 more for each page after the first (100 at most), and each reviewer has its own cost limit;
- a reviewer that does not finish is recorded and does not lose the others' findings (what it had found before stopping is kept, and the summary says that part of the pull request was not read); if none finish the run fails, to be asked again, rather than posting an empty review;
- the merge stage pools the groups' findings like passes (`review/passes.py`: two findings in one file within three lines are one point), and the post stage applies `review_large_max_comments` (default none: every finding is posted) instead of `review_max_comments`;
- a follow-up push whose diff is over the limits is reviewed whole in the same way (the threads of the earlier round are not reconciled; the post stage still holds back what was already said). With `review_large` off it is skipped, as before;
- a diff over about 3.8 million characters (eight groups at their turn limit could not read it) is skipped with its size as the reason.

Cost: about 2.5 times one reviewer paging through the diff ($0.14 against $0.055 a pull request, list price; ReviewBench's 55 large pull requests: recall 46.7 % uncapped against 27.3 % for one paged reviewer; `docs/review-prompt-changes.md`, "Large pull requests"). `review bench` splits large tasks too (`--no-large` with `--no-size-limit` reviews them as one piece; `--large-max-comments`; the `extended` profile has no limit).

## Python sandbox for a share of reviews (`run_python`)

A reviewer can also get `run_python` (and `get_python_docs`): Python over the checkout in a sandbox, with the repository tools (`grep`, `read_file`, `definition`, `outline`, `list_files`, `diff`, `changed_files`) as functions, for a search that would take many calls. It is for **reading and analysing the source with code**, not a way to build, test or run the project: no processes, no network, no writes, read-only volumes. Review roles still have no shell, and the sandbox must not become one (eryx's shell, command and network features stay off).

It is off by default and is offered through the general per-tool share below (`strata-agent set review_tool_shares run_python=10`).

## Per-tool shares: A/B testing a tool on live reviews

**Trials ended (2026-12-31).** `Dependency` and `RunCode` go to every review (`RunCode` where the box can set all its limits), and `Query` and `LongContext` are removed: neither showed a difference in a first reading and `Query` often failed (agent-design `spec/review.md` §2b). A share still naming any of the four is ignored.

**`Dependency`.** The source of a library at the version the head's lock files pin (`uv.lock`, `poetry.lock`, `package-lock.json`, `pnpm-lock.yaml`, `Cargo.lock`; not `yarn.lock` or a `requirements.txt`; `RunCode` still installs nothing for a pnpm project). Files come only from the public PyPI, npm and crates.io hosts or a `jburnhams` GitHub repository, are checked against the lock file's hash, unpacked file by file (no links, binaries or paths that leave the folder) and never run. A git dependency gets the review's token only when the repository under review is private. Fetched packages are kept under the review work folder for 14 days after their last use.

**Arguments (2026-12-31).** The reading tools and `Dependency` take the usual other spellings (`package` for `name`, `query` for `pattern`, `offset`/`limit`, `head_limit`, `-i`), and an argument they do not use is named in the answer (`ToolSpec.also_takes`) instead of being dropped in silence. A `Dependency` `pattern` that finds nothing under `path` is searched for in the whole package.

**What has to be read before `Complete` (2026-12-31).** In a follow-up, a thread called fixed, or an earlier finding called fixed or still valid, needs its anchored line read at the new head in this run (or shown in the first message): a read that stops short of it, or a list of matching files, does not count. A refusal for this keeps the findings and answers sent, so the next `Complete` needs only `status` and `summary`. A still-valid finding moved to a line the diff does not show goes to the nearest one, or to the file. Any review is asked once for changed files it never saw (too large for its message, or on a later page it did not fetch); asked again, or on its last turn, it ends as it is.

**`RunCode`.** Run the pull request's tests, or a few lines that try its code (`review/runbox.py`). It executes pull request code, so every command runs under `bwrap`: no network but its own loopback, no home folder, a cleared environment, the system and toolchains read-only, a fresh copy of the checkout each call, `pipefail` (so a pipe does not hide a failed test), and memory, process, CPU, file-size and time limits. Dependencies (`uv.lock`, `package-lock.json`, `Cargo.lock`) are installed first, with the network and without running pull request code: lock files naming any other host are refused, `.npmrc` and `.cargo` are removed from that copy, uv does not build, npm runs no scripts, cargo only fetches. The project and `jburnhams` git dependencies are then built offline. The install shares the host's network. Not offered where bwrap cannot make namespaces (macOS, Windows) or where a systemd user scope cannot take the memory, process and CPU limits (the limits are read back from inside a scope, since `systemd-run` accepts ones it will not apply); `strata-agent doctor` says which. Not covered: `pnpm-lock.yaml`, `yarn.lock`, `requirements.txt`, npm packages that need their install script, and tests that need a service. `RunCheck` (the configured checks) is unchanged and is not boxed this way.

A cut result says how to read on: `Grep` takes `skip`, `FileDiff` takes `offset`, and `ReadFile` takes `chars` for a very long line (one ending `[+N chars]`).

**Pictures and other repositories (2026-12-28).** Every review, through the existing tools. `ReadFile` shows a png, jpeg, gif or webp and `FileDiff` shows it as base, head and changed pixels in one image, where the reviewer's model takes pictures (`images.VISION_MODELS`); Git LFS pointers cannot be viewed. `ReadFile`, `Grep`, `Definition`, `Outline` and `ListFiles` take `repo` (`review/siblings.py`): another repository of the same owner at its default branch, or at the tag or commit `at` names, fetched once per commit under the work folder. A private repository is read only when the repository under review is private, or when `private_readable` in `review.json` lists it (`owner/name`; for one that holds nothing sensitive, since a public review may then quote it).

`review_tool_shares` (`strata-agent set review_tool_shares History=50,run_python=10`; `review bench --tool-shares`) is `name=percent` pairs, e.g. `History=50,run_python=10`. A named tool is offered to that percent of pull requests and withheld from the rest; a tool with no share is always offered, `Complete` is never withheld, and `run_python` is off until given a share. The draw (`review/shares.py`) is a hash of repo, number and the tool's name (not the head): it is made once per pull request, so every pass, group and follow-up review of it agrees, which also keeps a resumed review's saved prompt in step with the tools it is offered; a re-run decides the same way, different tools are drawn independently, and raising a share only adds pull requests. Each run records what was drawn as `tool_draws` in its context (`{"History": false, ...}`), which is how the two groups are compared afterwards (the same comparison as any ReviewBench arm, on live reviews). A name that matches no tool is logged. To test a new tool: add it to the tools list, give it a share, and keep any prompt text about it in a note (`review/toolnotes.py`: tool name to text, added to the system prompt only when that tool is offered; each entry of `NOTES`), so a reviewer without it is not told about it. The tool's own description should say what its parameters do; a note is for what the role needs to know to use it well. Text about the always-offered tools stays in the base prompt (`ReadFile`'s options, `reads`, `patterns`).

**Notes by kind of file (`review/kindnotes.py`).** `TestsNote` and `CiNote` in `review_tool_shares` add a few questions about tests, or CI and deployment files, to the prompt of a share of pull requests that change such files. Off without a share; recorded in `tool_draws`.

**Large Markdown (`diff.elide_prose`, experiment only).** The `md-*` replay arms show a Markdown change over 5,000 or 20,000 characters as a note (counts, changed line ranges, or ranges with headings). Live reviews show Markdown in full: on 7 pull requests, one run per arm, on two models, every note form drew fewer findings on those files than the full diff (14 against 6 to 9) without saving tokens reliably (2026-12-27).

## Brief tools and alternatives (2026-12-16)

`review_tool_reveal` (`strata-agent set review_tool_reveal run_python=brief,History=brief`; `review bench --tool-reveal`) offers named tools with a one-line description; the tool's first result carries the full one (once). The tool list is the same on every turn, so the prompt cache holds and thinking can be sent back (`docs/thinking.md`). `deferred`, which hid a tool until it was asked for, changed the list during the run and was removed on 2026-12-28; a stored value reads as `brief`. Runs record `tool_reveal` (and `tool_shares`) as drawn in their context.

`ReportProblem` (the reviewer files a problem with its tools or the harness) is off by default and is offered through the same shares (`strata-agent set review_tool_shares ReportProblem=10`); its reports (`template_name github.pr-review`) are grouped by `strata-agent clusters` like any agent's. `strata-agent retrospective <run_id>` reads one finished review and files what got in its way, for reviews that were not offered the tool.

**Retrospectives of finished reviews (2026-12-19):** the worker analyses the reviews `reviewretro.pick` chooses (`review_retrospect*` settings): failed or budget-exhausted ones, ones with a tool error no recently analysed review showed, and 3 % of the rest; at most 30 a day on the free group, with the reports grouped by `strata-agent clusters` like any agent's.

Any of `review_tool_shares` and `review_tool_reveal` can be alternatives separated by `|` (`review/choice.py`): `run_python=brief|` is two, the second empty (the default, nothing brief). Each pull request draws one alternative with equal chance, once, from a hash of the repository, number and option, so its passes and follow-ups agree. This is how options are tried: on real pull requests over time, compared afterwards by what the runs recorded, not in evaluation runs.

## Mid-size pull requests

A pull request under the size limits is read by one reviewer, or by two independent passes in the `extended` profile. The setting `review_split_chars` (default 0, off) changes that for a diff over that many characters: it is split between reviewers exactly like a large pull request (the groups, the group reviewers, the pooling, no extra passes), in groups of about 15,000 characters and at least two groups. A diff that cannot be split (one file) keeps the single review and its passes. No profile uses it (owner, 2026-12-13: two passes stay); `review bench --split-chars 18000` runs it. A split review posts under the ordinary `max_comments` (not the large-PR limit), and the threshold is measured on the fitted diff's hunk characters while groups are sized on the full file text, so the two differ a little. A follow-up review is never split, and it cannot resume a split review's reviewer conversations (there is no single reviewer run); it starts from the new head. `review bench --split-chars N` overrides the profile.

Why 18,000: on ReviewBench's 57 small pull requests a second pass added about 15 recall points between 11,000 and 42,000 characters and almost none under 11,000, and a split matched two passes (`docs/review-prompt-changes.md`, "Mid-size pull requests"). The measured rule (two passes up to 18,000 characters, a split above) scored the same recall as two passes everywhere, a quarter to a third more turns, and a precision gain on the held-out set only; so it is not a recall gain and costs more, which is why `extended` stays two passes.

A group reviewer or second pass lost to a model-service outage no longer ends the review part-read: the run stops and is carried on (strata-agent #108, `docs/progress.md` 2026-12-13); blocked or out-of-turns endings still keep their findings.

## Benchmark: ReviewBench

**Models (2026-12-16, owner):** the real harness (the poller, `review run`, @mentions, follow-ups) runs on the `small` group (`review_model`, default `small`: whichever small model strata-models puts first). Evals stay on free models only: `review bench` ignores `review_model`, defaults to the `free` group, and refuses a model that is not on a free group (`free`, `free-small`, `free:<model>`) unless `--allow-paid` is given. The ReviewBench judge is run on a free model too.

**Fallback for a named model (2026-12-16):** strata-models never moves a named model to another, so a model at its quota reserve refuses the call. `model>fallback` (e.g. `glm-5.3-opencode-go-api>free`, usable inside `review_model` alternatives: `small|glm-5.3-opencode-go-api>free`) asks the fallback (a group such as `free`) instead after a quota refusal or an outage, and the run stays on the model that answered (the fallback should be a group: only a group's answer names the model that served it; a batch-priority call has no fallback). A request the service refused (HTTP 4xx other than 429) is raised, not retried on the fallback, and the fallback is only tried while a whole second attempt still fits in the engine's lease.

**Trying a model on a share of live reviews (2026-12-16):** `review_model` may be several ids separated by `|` (`review/choice.py`), e.g. `strata-agent set review_model 'small|glm-5.3-opencode-go-api'` (`glm-5.3-opencode-go-api` is the non-free GLM 5.3 on the OpenCode API, covered by the plan). Each pull request draws one with equal chance, once, from a hash of the repository and number (`review/modelshare.py`), so every pass and follow-up of it uses the same model; a model named twice is twice as likely, and a plain id behaves as before. The model each run used is recorded in the review data store's configuration (`rd_review_runs.config_json`, so the arms have different `config_id`s), which is how the two are compared afterwards.

`strata-agent review bench` reviews one task of [ReviewBench](https://github.com/review-bench/ReviewBench) with this same pipeline (`review/bench.py`). It reads ReviewBench's agent contract (`RB_PR_JSON`, `RB_REPO` a checkout at the head, `RB_OUT`; `RB_AGENT` names the producer) and writes the findings file. A `BenchGitHub` answers the pipeline's five GitHub questions from those files, and the review is a pinned dry run of a closed PR, so nothing is posted and no earlier comment is shown. Exported: the findings the post stage would post (its own holds apply); `usage.held` counts the rest. The product's size limit applies and a skipped task is an empty findings list with `usage.skipped`; `--no-size-limit` reviews every task, to measure the reviewer alone. Running and judging it, with every model call through strata-models and no Docker, is in the `runners/` folder of the public `jburnhams/reviewbench` fork (upstream's judge and scoring code unmodified; results are kept in the private `reviewbench-results`).

**Cost in a benchmark.** `usage.cost_usd` in the findings file is the cost at the list price (`runs.list_cost_usd`), so a free-for-now model is compared by what it will cost; `usage.charged_cost_usd` is what was charged. `reviewer_cost_usd` on the Benchmark page follows `cost_usd`.

**Keeping scores.** `strata-agent review bench-import <run folder> --golden <ReviewBench>/golden` stores a judged run (`findings/` and `scoring/`) in the app's database (`bench_runs`, `bench_prs`), and the web app's **Benchmark** page lists the runs and shows, per PR, each finding with the judge's verdict and which known issues were found or missed. Scores are copied from ReviewBench's `results.json` (the macro average over PRs is the headline), never recomputed. The same `--name` replaces an earlier import. `review bench` writes its model, tokens and cost into the findings file; ReviewBench does not record what judging cost, so pass `--judge-cost`. Runs are only comparable when they share a judge model and the PR-set and golden hashes the page shows.

The driver scripts for ReviewBench arms (run, judge, score, paired comparison) are in `bench/` (`bench/README.md`); evaluation runs are off for now, so use them only on request (2026-12-16).

### Prompt v3 (2026-12-09)

The reviewer's instructions now also ask for missing declarations (a dependency, import or registration the new code needs), reliability gaps, false docs and comments, maintainability the change introduces and test gaps, as `minor` where small, and for a pass over every changed file; they also tell the model to batch independent reads into one turn and aim for about 12 turns (each turn re-sends the whole history). Measured with Muse Ember 1.1 as reviewer and judge (judge code unmodified), composite score (F1 x (0.75 + 0.25 E), see the results repo's `agent-eval/README.md`):

| Set | Prompt | Precision / recall | Turns | Cost per PR (list price) | Score |
|---|---|---|---|---|---|
| dev, 24 PRs | before | 93.7 % / 26.2 % | 18.7 | $0.027 | 0.351 |
| dev, 24 PRs | v3 | 94.6 % / 33.8 % | 13.6 | $0.022 | 0.430 |
| test, 19 reviewed of 25 | before | 91.2 % / 24.5 % | 18.1 | $0.026 | 0.332 |
| test, 19 reviewed of 25 | v3 | 90.6 % / 30.9 % | 11.2 | $0.018 | 0.403 |

Trade-off to know: the benchmark's known issues are mostly `low` severity (about three quarters of the golden findings), so a prompt that finds small real defects scores higher; posted reviews get more `minor` comments. The post stage's holds (low confidence, the comment limit) still apply.

## Back-test

The design's recipe ([`spec/eval.md`](https://github.com/jburnhams/agent-design/blob/main/spec/eval.md) Suite 3) is a golden set from the organisation's own merged PRs: what human and bot reviewers flagged, plus lines the author changed afterwards. `strata-agent review run <merged PR> --dry-run --force` reviews a closed PR at its recorded head (`--dry-run` is what permits a closed PR, so history is never posted to), so a historic PR is a run; scoring is below once it exists.

### First back-test (2026-12-06)

20 merged PRs from four of the owner's repositories that had inline reviewer comments (192 comments in all), dry runs, on strata-models' local models. Recall is reviewer comments matched; precision is our findings that matched a reviewer comment (matched by hand against file and line). Only wall time was recorded, not cost. Thin evidence: n=20 PRs, one run each, one rater.

| Model | Diff | Recall | Precision | Findings | Time |
|---|---|---|---|---|---|
| Haiku 5.5 | numbered | 5% (10/192) | 32% (9/28) | 28 | ~32 min |
| Haiku 5.5 | unified | 4% (8/192) | 33% (7/21) | 21 | ~44 min |
| Sonnet 5.5 | numbered | 2% (4/192) | 12% (4/33) | 33 | ~17 min |

Reading: the diff format makes little difference at this n, so `numbered` stays the default. Sonnet did no better than Haiku here, so Haiku stays the default model. Recall is low for every model: most reviewer comments are style and nit-level remarks that the prompt tells the reviewer to leave out, so the number measures the policy as much as the model. Found by the run and fixed: the 2048-token output default ended the first turn with no tool call, and the 500k input budget stopped a large PR at 20 tool calls, so the review stage now sets both (`pipeline.REVIEW_MAX_OUTPUT_TOKENS`, `REVIEW_MAX_INPUT_TOKENS`). The run reported closed PRs being skipped; that was fixed earlier in this PR (`allow_closed`), and the run used a harness workaround for it.

**One model per run in a group.** When a run's model is a group, the first answer records which model served it (`strata.model`) and later turns send `<group>:<model>`, so the conversation stays on one model while the group still has it, and falls back to the rest of the group when it does not (`llm.preferring`; a continued or forked run keeps it; synchronous calls only, a batch job names no answering model). Needs the strata-models service with the preference syntax.

**Context limits and routing (2026-12-31):** a review's context grows with every tool result, and Haiku 5.5 is billed five times higher above 100k tokens. `review_context_limits` (default `small-fast=100000,claude-haiku-5-5-api=100000,glm-5.3-opencode-go-api=150000,small=200000`) says how much context each model is trusted with; the models in it, ordered by limit, are the ladder a review switches up. When the largest request so far (from the model's usage report) reaches 90 % of the limit, the rest of the run goes to the next model up, with the messages as they were returned and without the earlier model's thinking. No result the model has answered is edited (agent-design `spec/tools.md`, "When a conversation nears its model's limit"). A requested review, or one on a free group, never moves up, because the models above are paid; a `review bench` task never does either, since its result is read as its one model's. A review at the top of the ladder restarts from a summary or gets its final turn (below). The draw between `compact`, `switch` and `compact+switch` (`review_context_cope`) and the character-based `review_compaction` are gone: stubbing in place cost several times what switching did. A configuration frozen while they existed is read without them. `review_context_route=true` scales each `review_model` alternative's chance by the predicted chance the review stays under that model's limit (from the lines and files changed; weak, so it shifts the odds, floor 5 %, and never excludes a model). Each review records its peak context and switches in `rd_review_runs`; `review-data peak-fit` refits the predictor from them.

**Restarting from a summary (2026-12-31).** With no larger model left, a run may carry on in a new conversation: one turn asks for a summary (the task and limits in the requester's words, every check and what it showed, changes made, findings so far, the next step), and the next request holds the same instructions and tools, the original task, the summary and an `artifact://` ref for every earlier tool result, which `Read` shows in full. The old conversation is kept whole as an artifact named by the `conversation_restart` event, with the size before and after. A new conversation still above half the limit is the run's last restart. Where restarts are not allowed or did not help, the run gets its final turn. `review_context_restarts` (default `0|1`, drawn once per pull request, recorded and shown by `review-data compare`) sets how many a review may make, so the restart is read against ending at the limit (agent-design `spec/review.md` §2c). Any run can set `budgets.context_restarts` (0 to 2, default 0) and `budgets.context_high_water_tokens`, a mark that gives the final turn whatever the ladder still offers. A turn an ACP agent serves is left to the agent, which manages its own context.

## Errors and retries in the review stats
The status comment's token line is followed by `Errors (retries): tool 6 (2), model 1 (3), agent 0 (0)`, and each row of the Reviews page (`friction` in `GET /api/reviews`) carries the same numbers (`review/friction.py`). Tool errors are results with `is_error`, a tool retry is the next call of the tool that just failed. Model errors are failed calls (`llm_error` events, plus context overflows); model retries are the client's waits and resends (`retries` on the `llm_response` event and on the error), empty turns asked again and overflow stubs. An agent error is a run that failed; an agent retry is a second run of the same stage. Counted from the run digests, so a review still running shows what has finished.
