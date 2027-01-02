# Changelog

Newest first, grouped by day. One entry per change, in the same commit or PR as the change.

## 2027-01-02: the round review runs as the author's child (plan item 2.4)

A reader may be a template at a version, run as a child, its verdict bound to the candidate's digest (agent-design §4k clause 3).
The round review is the first.

- `authoring/kind.py`: **new** `RunReader`, `Reader.as_run`, `as_child`.
- `authoring/tools.py`, `runner.py`: the reading records its run, template and text; a rebuild refuses another text's; room for
  readings is added to the run's budgets.
- `engine.py`: `RunBudgets.reader_cost_usd`, `reader_tokens_in`; a reader's turns are not counted against the root's.
- `roundreview/harness.py`: `TEMPLATE_VERSION`, `parent_run_id`, `reader_of`.
- `authoring/kinds/round_template.py`, `round_spec.py`: declare `ROUND_REVIEW`.
- `web/openapi.json`, `web/src/api.generated.ts`, `docs/authoring.md`; **new** `tests/unit/test_authoring_run_readers.py`.
- Not covered: the review's second-model looks and solves are still outside the ledger.

## 2027-01-02: a queued vectorisation is shown its source

Found in review of agent-design's record of 2.2: a `vectorise_svg` or `vectorise_scene` run queued over HTTP had no source picture, and a
scene run no starting scene. Only the arm command gave them.

- `authoring/kind.py`, `runner.py`: `Kind.opening`, what the first message adds from the prepared session.
- `authoring/kinds/vectorise.py`: the source's reference and picture; the Arm B scene is set up with the session, so a rebuild has it too.
- `tests/unit/test_authoring_inputs.py`.

## 2027-01-02: no member of a group is tried first

The owner asked for OpenCode to stop being tried ahead of the draw: its Google plan is no longer available.

- `acp.py`: every member of a group is drawn, OpenCode's included.
- `acp_groups.py`, `settings.py`: the default groups and `acp_models` no longer name `google-ai-plan/` models.

## 2027-01-02: a complaint about step 4 no longer takes out a round of step 0

Found while scoring the review on sound rounds: findings about later steps, put on the kind, would have withdrawn the round
of step 0 that was being reviewed.

- `src/strataagent/roundreview/findings.py`: a finding's **new** `steps`, the steps one on the kind is about, needed when it
  is in `level`. `withdraw_too_hard` lets such a finding answer for those steps only. Flashtap withdraws by it; an older
  Flashtap ignores the field and withdraws them all, as before.
- `src/strataagent/roundreview/harness.py`: tells the reviewer.
- `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`; `tests/unit/test_round_demand.py`;
  `docs/round-review.md`.

## 2027-01-02: every round the review calls too hard comes out of play

Asked: whether the nightly review should withdraw rounds it finds too hard for their school year. The owner: "Withdraw all of
them".

- `src/strataagent/roundreview/findings.py`: **new** `withdraw_too_hard` and a finding's `too_hard`. Most such rounds were
  withdrawn already, since "too hard is never minor"; two kinds still got through. A finding that said so but was called minor
  is now major, and a step said to be too hard holds every one of its rounds, where one finding on one round had been enough.
  A minor `level` finding must say which way it is wrong.
- `src/strataagent/roundreview/harness.py`: applies it when a review completes, and tells the reviewer what it does.
- `src/strataagent/roundreview/cases.py`: the severities that withdraw are kept in one place.
- `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`: a finding's `too_hard`.
- `tests/unit/test_round_demand.py`, `tests/unit/test_round_review.py`; `docs/round-review.md`.

## 2027-01-02: two pictures of one thing are found in template rounds too

Asked: score the round review on rounds the owner had reported. The second model saw both dogs in a round that asked for "dog", and nothing was reported.

- `src/strataagent/roundreview/kit.py`: a template's kit names its pictures without their set (`dog`, not `noto:dog`), which
  read as a word printed on the tile, so neither check for two pictures of one thing had ever run on a template round. They
  get their set as the kit is read. **New** `above`: what is shown over the tiles, which a template keeps under `stimulus`; a
  speaker there is no picture, and a word printed there is one to read, so two pictures of it are still a clash. `drawn` moves here from `pictures.py`. An answer may name a picture with or without its set.
- `src/strataagent/roundreview/pictures.py`, `src/strataagent/roundreview/looking.py`: use both.
- `tests/unit/test_round_pictures.py`; `docs/round-review.md`.

## 2027-01-02: every authoring kind through the queue

Asked: plan item 2.2 (agent-design `tools-and-agents.md` §4k clause 10).

- `src/strataagent/authoring/inputs.py`: **new**. A brief's files are uploaded artifacts: a kind declares them (`Kind.file_fields`), the
  command line uploads them, the service refuses a path, and the engine finds the stored file at each start and rebuild.
- `src/strataagent/server/app.py`: **new** `POST /api/artifacts` (pictures only, read from the bytes, refused past 25 MB while still arriving).
- `src/strataagent/authoring/submit.py`, `cli.py`: `submit` takes every kind and gains `--code-mode`; `author` goes through the same upload and
  intake, and still runs in its own process. `author` now drops a brief's `_` keys and `flashtap_url`, as `submit` did (`--flashtap-url` stays).
- `authoring/kind.py`, `kinds/`: `file_fields` and `drafts`. Only drafting kinds need `FLASHTAP_URL` to be queued, so `round_spec` no longer does.
- `kinds/redraw.py`: the picture shown to the author carries its real media type (a JPEG was labelled PNG). Stored briefs with a path still rebuild.
- `src/strataagent/service.py`: `call` can post bytes.
- `docs/authoring.md`; `tests/unit/test_authoring_inputs.py` (**new**).

## 2027-01-02: every ACP group draw uses the review rankings

The owner asked for the rankings to be the model preference of every caller, not of reviews alone.

- `acp.py`: a job with one effort (a question, a diagram, a lesson, any agent run) draws its group's member by the same weights, at that
  effort, and has the explore share too. A job that names no effort has one drawn with the member, by the same weights, from the
  efforts reviews draw from (`review_effort_paid`). Before, only a job with effort choices drew by findings.

## 2027-01-02: model time is recorded apart from tool time

The owner asked for latency that this machine's load does not move.

- `acp.py`, `llm.py`: a response carries `model_seconds`: over ACP, from the agent having its tools' results to the last thing it says; from
  strata-models, the job's run time (no queue wait or load; needs strata-models #436). A batch turn has none.
- `engine.py`: `llm_response` events record `model_seconds`, and `tool_result` events the tool's `seconds`.

## 2027-01-02: engine guards as the design has them

Asked: plan item 1.10.

- `src/strataagent/streaks.py`: **new**. Tool error streaks count model responses, not calls, and continue only on the same failure
  (agent-design `spec/keel/run-spec.md` §3): a validator's `(error type, path)` pairs, or the error code with a digest of the arguments.
- `src/strataagent/engine.py`: streaks use it and end on a person's answer; a final turn that calls no ending tool now ends
  `budget_exhausted`, not `failed`; a request still too long after the final turn's steer is an `infra_failure`; each final-turn steer says to give
  `budget_exhausted` if more room could help and `blocked` only if it could not; `context_overflow` records the bytes moved; cache state is kept for each model; the run digest has
  `cache_collapse_reasons` and `cache_read_ratio`.
- `src/strataagent/llm.py`: a cache collapse is `unexpected`, `unknown`, `ttl_expired` or `compacted`, only the first two are events,
  and a prefix that stays cold reports once.
- `src/strataagent/settings.py`: **new** `cache_retention` (default `claude-*=300`), each provider's cache window by model.
- `src/strataagent/builtins.py`: a sub-agent's report arrives in a nonce-tagged `<subagent_report>` block with a `trust` value.
- `src/strataagent/tools.py`, `src/strataagent/review/findings.py`, `src/strataagent/review/followup.py`,
  `src/strataagent/roundreview/findings.py`, `src/strataagent/roundreview/looking.py`, `src/strataagent/roundreview/pictures.py`:
  validation refusals say which fields, for the streaks.
- `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`:
  the digest's new fields and the new setting.
- `tests/unit/`: a test for each clause.
- `docs/engine-guards.md`: **new**.

## 2027-01-02: the review draw is by findings per effective dollar

The owner asked for findings per cost in place of findings per token, which models count and price so differently, with a review on a free
model or of unknown cost taken to cost the average of its size of pull request.

- **new** `planvalue.py`, `plan-value refresh|show`, `deploy/strata-agent-plan-value.{service,timer}`: each CLI's plan (Google's is the
  `acp_google_plan` setting, default Google AI Pro, as neither CLI says) and what mypriors.com measures a dollar of it to buy. What cannot
  be read keeps what was read before, and the unit fails once, so it alerts.
- `acp.py`, `llm.py`, `engine.py`: each ACP call records `effective_cost_usd` (list price over that figure); **new** column
  `runs.effective_cost_usd`, shown on the run page, the reviews list and a review's usage line.
- `armodds.py`: an arm's worth is its score per effective dollar; `review odds` shows it.

## 2027-01-02: the review draw allows for pull request size and date

The owner asked for size and recency to be in the draw, since an arm that had small pull requests, or only an earlier and cheaper period,
looked better than it was.

- `armodds.py`: an arm's score per token is set against all arms' on reviews of like size and day, newer reviews count for more (half-life
  five days). Then, as little data says little, an arm is blended with its model over all efforts, and that with all reviews together
  (the overall figure now counts each arm by its reviews, so one with two cannot move it).
- `cli.py`: `review odds` shows the adjusted figure beside the plain one.
- `tests/unit/test_armodds.py`, `docs/review.md`: to match.

## 2027-01-02: four small gaps closed

Asked: plan item 1.9.

- `src/strataagent/engine.py`: **new** `record_outbound_rewrite`, an `outbound_rewrite` event naming the delivery, the rules and a count
  of each (agent-design `spec/keel/tools-and-agents.md` §4d).
- `src/strataagent/review/pipeline.py`: records the review's rewrites, and thread replies' as each is delivered; **new** `rewrite_run`;
  runs record `tool_applies`, kept from the earlier run when a conversation is carried on with nothing pushed.
- `src/strataagent/review/followup.py`: thread results say which rewrites were delivered.
- `src/strataagent/review/status.py`, `src/strataagent/review/dispatcher.py`: check annotations' rewrites are recorded once the check
  run is written, for the annotations it was sent.
- `src/strataagent/review/mentions.py`, `src/strataagent/channels.py`: record comment answers, gate questions and outcomes.
- `src/strataagent/pipelines.py`: a deterministic stage is given its pipeline run's id.
- `src/strataagent/review/kindnotes.py`, `src/strataagent/reviewdata/impact.py`: `review-data impact` compares a note by file kind only
  across pull requests that could have been shown it. Older runs are judged by their opening message, else by stored files of the
  reviewed head, and left out with neither.
- `src/strataagent/acp.py`, `src/strataagent/clients.py`, `src/strataagent/settings.py`: **new** `acp_explore_percent` (2): the share of
  weighted review runs on which each group member is asked first, whatever its tier, so its findings weight does not go stale (cut to
  an even split when too large for the group). It changes which member some live reviews use once deployed.
- `src/strataagent/settings.py`, `src/strataagent/llm.py`, `src/strataagent/authoring/runner.py`, `src/strataagent/stories/harness.py`,
  `src/strataagent/lessons/harness.py`: **new** run priority `urgent`, answered at once like `high` (which is what strata-models is told)
  and claimed by a worker first.
- `web/openapi.json`, `web/src/api.generated.ts`: the schema and types with `urgent` and the new setting.
- `web/src/api.ts`: the priority choice. `web/src/mocks/fixtures.ts`, `web/src/mocks/handlers.ts`: the mocks.
- `web/tests/visual/baselines/`: `screens-settings--general--dark.png`, `screens-settings--general--light.png`, `settings--general--phone--dark.png`,
  `settings--general--phone--light.png`, `settings--general--wide--dark.png`, `settings--general--wide--light.png`, `screens-settings--phone--dark.png`, `screens-settings--phone--light.png`.
- `web/tests/integration/SettingsScreen.test.tsx`: the new setting.
- `tests/unit/test_review_pipeline.py`, `test_review_mentions.py`, `test_channels.py`, `test_review_impact.py`, `test_acp_groups.py`,
  `test_engine.py`, `test_server.py`, `test_review_status.py`: tests of the above.
- `tests/integration/test_cli.py`, `tests/integration/test_server_api.py`: they used `urgent` as a bad priority, now `asap`.
- `docs/acp.md`, `docs/review.md`, `docs/implementation-plan.md`, `docs/agent-design-gaps.md`: to match.

## 2027-01-01: a parked turn is not submitted twice

Asked: plan item 1.7 (agent-design `spec/keel/triggers-and-runs.md` §10b). The job id was stored only after strata-models
answered, so a stop in between lost it. Needs strata-models #434; an older one ignores the name.

- `engine.py`: **new** `_submit_key`, sent with every batch-priority turn; a job lost to a strata-models restart is submitted
  again (up to `MAX_LOST_JOBS` in a row) instead of failing the run, as §10b says.
- `llm.py`: `LlmRequest.submit_key`; **new** `LlmJobLost` and `LlmUnreachable` from `poll_async`. A parked run is no longer
  failed at the first poll that cannot reach strata-models: it stays parked until the job can be asked about, for up to
  an hour (`MAX_UNREACHABLE_S`) or its own `max_seconds`.
- `pyproject.toml`, `uv.lock`: strata-python 1.18.5 (`chat_submit(key=)`).
- `tests/unit/test_engine.py`: a worker stopped between submit and commit; a job lost repeatedly.
- `tests/unit/test_acp.py`: the unpriced count is asserted exactly (review comment on #352).
- `docs/implementation-plan.md`: 1.7 done; `docs/overview.md`: how a parked turn is found again; `AGENTS.md`: the strata-python floor.

## 2027-01-02: a group of four drawn as three and one is no broken row

The second night's review withdrew rounds of More or fewer and Same number for "One of a row is left alone on a second
line": the model that looks had named a group to count, in its tile, and code made that a major finding with nobody able to
say no.

- `roundreview/looking.py`: one left alone is now a doubt that the reviewer settles from the board, as the others are; the
  looker is told that groups to count and answer choices are not it.
- `roundreview/made.py`, `cli.py`: `round-review --made` prints and returns `not_looked`, the boards the second model
  could not look at, which nothing recorded for a night's run.
- `tests/unit/test_round_looking.py`, `test_round_made.py`, `docs/round-review.md`.

## 2027-01-01: a counted drawing is held to its own number

Found by the review of #360: the count rule of #355 had a drawing reported when it differed from the number in the question, but a
wrong tile rightly shows another.

- `roundreview/harness.py`: the count is compared with the number that drawing is meant to show.
- `tests/unit/test_round_review.py`: the rule's wording, which had no test.

## 2027-01-01: a word picked out by a few letters is a fault of the wrong tiles, not of the spoken names

Reviewing "Read a long word" again, the reviewer no longer said that a picture's name gave the answer away, but asked for silent
pictures all the same, because a learner might know the word from part of its spelling. Silent pictures change nothing there.

- `src/strataagent/roundreview/harness.py`: such a finding names the wrong tiles that one letter rules out, and asks for closer ones.
- `tests/unit/test_round_review.py`, `docs/round-review.md`: to match.

## 2027-01-01: a story round is reviewed with the story it was made from

A review of a story or lesson template ended with no screenshots: "Pinned overlay ... missing from template_overlay_versions".
The throwaway Flashtap was filled by an export and an import, which number the overlays again from 1, so a round pinned to
version 2 found none. Found by the deployed reviewer.

- `authoring/kinds/round_template.py` `_copy_overlays`: uses Flashtap's `templates copy-overlays`, which keeps
  the numbers. Deploy Flashtap first: an older one does not know the command.
- `tests/unit/test_authoring_round_template.py`.

Also, three false alarms in the first night's review of made rounds: the number of a quick
look's 3, 2, 1 read as the answer given away, the Wait and Go lamp read as a button, and seven drawn seeds counted as ten.

- `roundreview/harness.py` `SYSTEM_PROMPT`: says what the count and the lamp are, and that a wrong number of drawn things is
  reported only after counting row by row, with that count as its evidence. `roundreview/looking.py` `PROMPT`: the same of the
  lamp and of counts. Not scored again on the test set. Flashtap's side (the picture waits for the count) is in its #447.
- The same prompt: a short printed tile that is said aloud is no fault (the owner, 2027-01-01: "Short tiles with voice over
  are ok"). About 30 of the 131 findings on the story drafts were that. Six words as the length of "short" is ours.

## 2027-01-01: review models and efforts are drawn by score per million tokens

The owner asked for the draw to follow acted-on, severity-weighted findings per million tokens instead of findings for a review.

- `armodds.py`: an arm's worth is that measure over the first reviews of merged pull requests in the last 14 days, read from the review
  data store. The cap of 3 findings and the charge for effort are gone.
- `cli.py`: `review odds` shows the score for a review and per million tokens.
- `tests/unit/test_armodds.py`, `docs/review.md`: to match.

## 2027-01-01: a picture that says its own name is not the answer given away

Asked: the owner passed two Flashtap reading drafts whose only major finding was that the pictures say their names. The word is
printed and never said, so it still has to be read.

- `roundreview/harness.py`: the reviewer's list of things that are not faults says so, and says when it is one: the answer's name said
  by the question or a cue in a round that credits reading.
- `docs/round-review.md`; `tests/unit/test_round_review.py`.

## 2027-01-01: gpt-6.1-terra takes gpt-6-luna's place in `acp-small`

The owner asked to retire luna, which over 28 to 31 December found the fewest acted-on findings per token of the four review models.

- `acp_groups.py`: the default `acp-small` names `codex/gpt-6.1-terra` instead of `codex/gpt-6-luna`. The live setting was changed the same way.

## 2027-01-01: a model over its limit is no fault of the round

From the first real use of the stricter round reviewer, on number drafts: a free model over its limit was written down as a
finding and the draft did not pass; a first step of one single-digit number was failed for having no picture; reading
a coin's value was called a barrier in a round about paying.

- `roundreview/looking.py`: **new** `patiently`, which asks a model shown a board up to three times (after 5 and 20 seconds).
- `roundreview/harness.py`, `cli.py`: **new** `not_looked` on the result, for the boards the second model could not see. They were in
  `notes`, which Flashtap counts against the round. `authoring/kinds/round_spec.py`, `round_template.py` pass it on.
- `roundreview/harness.py`: a solver that could not run is told to the reviewer as the service's fault, never a finding.
  Two rules in the prompt: what the skill names is no barrier, and a smaller first step means fewer and smaller, not another skill.
- `docs/round-review.md`; `tests/unit/test_round_looking.py`, `test_round_review.py`, `test_authoring_round_spec.py`, `test_authoring_round_template.py`.

## 2027-01-01: a solver that names a tile by its picture agrees with the key

Asked: found while reviewing Flashtap's English drafts. The blind solver answered "concept-1194", the picture of the tile `frost`, and the review recorded a disagreement with the key on two boards whose keys were right.

- `roundreview/kit.py`: `_tile_named` reads a tile's word first, then its picture's name, each only when one tile has it.
- `tests/unit/test_round_review.py`: **new** test for both, for a picture two tiles share, and for a word before a picture.

## 2027-01-01: a run over ACP shows a list cost

Asked: plan item 1.4 (agent-design `spec/keel/run-spec.md` §3f). Needs strata-models with `POST /api/list-cost`
(strata-models #432); until that is deployed the requests show as unpriced.

- `acp.py`, `clients.py`, `llm.py`: each model request an agent serves is priced through strata-models, and one with no price is counted.
- `settings.py`: **new** `acp_list_prices`, the price name for an agent's model.
- `engine.py`: a run's view carries `list_cost_usd` and `unpriced_requests`.
- `web/`: the run page shows "List cost (calculated)"; API types, mocks and tests with it.
- `docs/acp.md`: **new** "List cost and limits": also why R23 holds at admission (`max_turns` and `max_tokens_in` always exist).
- `tests/unit/test_acp.py`: pricing per request, the endpoint call, and a run over ACP stopping at its token limit with a list cost.

## 2027-01-01: the round review catches rounds that are too hard for the learner who meets them

Asked (the owner, 2027-01-01): "Look at how to improve review to pick up issues I raised": eight numbers to 50 to sort, "how many are between Hal and Ann?" with no voice, and bridge or bride, each met far too early. All had been reviewed that morning. The reviews had seen that names must be read and that a step went past its skill's numbers, and called both minor, which withdraws nothing; nothing asked them how much a round holds.

- **New** `roundreview/demand.py`: counts from the kit how many answers a round wants, its largest number, and whether only printed names tell apart things drawn the same. What is plainly too much (more than 4 answers or numbers past the band at a first step, a big jump between steps, look-alikes with printed names) is a major `level` finding whatever the reviewer says.
- `roundreview/findings.py`, `roundreview/harness.py`: `level_check`, an answer for every step (what a learner does, what they must read, whether one who has just reached it manages), required to complete; a "no" or unsaid words to read must come with a major finding. The prompt says how to judge a level and that too hard is never minor.
- How a learner answers, also asked today: "possible for mouse only and favour multiple choice for first rounds, then a single entry, and only multiple entry on later rounds". `tap_only.py` tells writers (`LADDER`) and reviewers; `level_check` names how each step is answered; a typed first step, a second step with several boxes, or a box with no keys on the screen is a major finding, counted from what the browser saw (`render-report.json` `board`, from the Flashtap that writes it). A kind that `follows` a multiple-choice one of its skill may start with an entry.
- **New** `roundreview/pictures.py`: picture clashes, asked the same day ("which pic is d o g but the pic for dig also showed a dog"). `picture_check` is required when tiles are pictures: every word a learner might say on seeing each one. Code compares them with the word asked for, and a wrong tile that also shows it (or a picture above printed words that also shows a wrong one) is a major `ambiguous` finding.
- **New** `school_years.py`, and `year_check` in `findings.py` and `harness.py`: "the review / judge agent should be given a target age / school year and asked if the round is an age appropriate way to test that particular skill" (the owner, the same day). The reviewer is told the school year of the kind's band, says how a teacher of that year checks the skill before it judges, and a round that does not suit is a major finding with what to ask instead. It never suggests moving the skill: "very unlikely the curriculum is wrong, just our interpretation of it into rounds is poor". For a first step it says "what is smallest / easiest possible way to introduce this topic to a child" (the owner), and a step 0 that is not that is major. Writers are told the same through `tap_only.py`.
- **New** `roundreview/cases.py`, `strata-agent round-review cases FOLDER [CASE ...] [--counted-only]` (`cli.py`): "we need to use the broken versions to improve our judging / review agent so it can find these and similar issues" (the owner, the same day). Scores the reviewer on frozen kits whose faults are known, with good rounds as controls.
- The prompt names what the reported rounds had and reviews passed: a fact nobody taught (straight is shorter than slanted), a printed number read as something else, a gesture that is not what the words say, answers that contradict each other, a round that adds nothing to a simpler kind, one thing alone on a wrapped line.
- `kit.py`, `harness.py`: what the browser pressed, and the board after it (`played` in `render-report.json`, `Screenshot played=true`), so a fault that only shows once answered can be seen.
- `harness.py`, `findings.py`: a trial's reviews were refused up to nine times, one missing field at a time. The first refusal now lays out everything `Complete` wants and every wrong field is named at once. `level_check` and `picture_check` are in the result (`--json`), which left the first out.
- `roundreview/saved.py`: the answers are kept with the review.
- First score on the nine broken rounds (18 faults): the reviewer before this work found none that held up when read, this one about 7, nearly all from counting; every fault that had to be seen was missed. So:
  - **New** `roundreview/looking.py`: a second model is shown each board, before and after it was played, and is told only what it asks. Two drawings of the word asked for, and one of a row left alone on a line, are findings by code; its other doubts the reviewer must settle one by one (`look_check`).
  - `harness.py`: the solver is shown the board's picture. It had only the text, where a picture is an id ("concept-1382"), so it failed good rounds it could not see (3 of 4 in one review) and the template's `sanity_ok` with them.
  - `cases.py`, `kit.py` (`rendered`): the browser's own findings are scored with the reviewer's, as the nightly review reports them. They were left out, so a board that locked after a wrong answer was scored as missed.
  - `demand.py` says when nothing says the names that tell things apart; `findings.py` names every bad field of a finding at once.
  - From the pull request's review: the most answers of any round count at a first step, not the usual; grammar and listening in English are not taken for reading; an unreadable `render-report.json` is a finding in `cases` too, and an unfinished review's cost is kept; `cases` takes `--note`, `--note-file` and `--audio`.
- **New** `tests/unit/test_round_demand.py`, `tests/unit/test_round_looking.py`, `tests/unit/test_round_pictures.py`, `tests/unit/test_round_cases.py`, `tests/unit/test_school_years.py`; `tests/unit/test_round_review.py`; `docs/round-review.md`.

## 2027-01-01: a sub-agent on a spent plan goes back to the queue, and its parent waits

Asked: the next part of the gap left by item 1.1 (agent-design `spec/keel/run-spec.md` §3f).

- `engine.py`, `tools.py`: a tool can return `pending_child`; the engine parks the run as `waiting_tool` and makes the same call again once the child is due. Ending the parent ends the child.
- `builtins.py`: `SpawnSubagent` passes `may_defer` to the child's drive and picks the same child up when called again.
- Still waiting in place: runs a harness or a person drives inline (with their sub-agents), and model calls made inside a tool handler.
- **New** `tests/unit/test_subagent_parked.py`; `docs/acp.md`, `docs/implementation-plan.md`.

## 2027-01-01: review stage runs go back to the queue on a spent plan too

Asked: the gap left by item 1.1 (agent-design `spec/keel/run-spec.md` §3f): a run waiting for plan allowance returns to `queued`.

- `pipelines.py`: `advance_pipeline` and `reopen_failed` take `may_defer`; a parked run is not driven before its retry time, and its pipeline reads `waiting`.
- `review/dispatcher.py`, `review/queue.py`, `models.py`, **new** migration `20270101_9b3f6c1d2a47`: a queue take whose run is parked gives the slot back and leaves the PR until `pr_review_queue.not_before`; it is then carried on, or ended `stale` if the PR was closed or pushed to.
- `worker.py`: stage runs the worker drives itself (gate and spin-off pipelines) may be deferred; a parked run whose tools are not the worker's is left to its driver.
- Still waiting in place: sub-agent runs, runs a harness or a person drives inline, and model calls made inside a tool handler.
- **New** `tests/unit/test_review_parked.py`; `docs/acp.md`, `docs/review.md`, `docs/implementation-plan.md`.

## 2027-01-01: made rounds that could not be reviewed are handed back as a major finding

Asked (the owner, 2027-01-01): "failure to review a round should be treated same as major finding not fail process". The first nightly run exited as failed and left four templates' rounds unreviewed and in play.

- `roundreview/made.py`: no spec, no kit or an unfinished review posts one major finding on the kind (`unreviewed`), so Flashtap withdraws the rounds; `MadeReviewOut.unreviewed` says why. A kit command that runs out of time counts too; before, it ended the whole run. Still errors of the run, with the rounds left due: an entry that names no rounds, a spent budget, a Flashtap that does not take the findings, and a run where several templates were tried and none could be reviewed (the reviewer is down, and withdrawing every new round would empty the sets).
- `cli.py`: `round-review --made` exits 0 for them and counts them apart.
- `docs/round-review.md`; `tests/unit/test_round_made.py`; `web/openapi.json`, `web/src/api.generated.ts`.

## 2027-01-01: no run stays `running` past its lease, and stranded runs are listed

Asked: item 1.1 of the implementation plan (agent-design `spec/keel/run-spec.md` §3f).

- `llm.py`, `acp.py`: a client tells the caller (`LlmRequest.on_wait`) before it sleeps for want of a place or of plan allowance.
- `engine.py`: the lease is renewed at each such wait; with `may_defer` a run with no allowance goes back to `queued` until `not_before` (event `allowance_wait`). A `running` run with no lease is now claimed like a queued one.
- `worker.py`: defers runs that are neither a pipeline stage nor a sub-agent, skips ones not yet due, and takes over a `running` run with no lease that nothing has touched for a lease's length.
- `models.py`, **new** migration `20270101_4a7d2e91c5b8`: `runs.waiting_since` and `runs.not_before`.
- `store.py`, `server/app.py`, `settings.py`: **new** `GET /api/runs/stranded` and the `stranded_after_s` setting (default 3600).
- `web/`: a "Stranded runs" table on the System screen, with its mocks, tests, OpenAPI types and 14 visual baselines; review fixes: a run is taken over only when its model call's lease has lapsed or it was left between turns (a `lease_until` with no token), and the worker rechecks that deadline in the claim itself, so a late slot leaves a run whose driver came back, and a claim count (`runs.claims`) stops a driver that comes back after a takeover (the authoring and stage harnesses now drive through `engine.drive_run` for it); a sub-agent or stage run that died in a model call is no longer taken over with generic tools; one left mid-turn in a tool, and stalled sub-agent and stage runs, are listed.
- **New** `tests/unit/test_stranded.py`; `docs/acp.md`, `docs/implementation-plan.md`.

## 2027-01-01: the round review marks negative questions and holds them to two rules

Asked (the owner's plan for Flashtap, phase 4): a first step never asks a "not" or "different" question, and an odd one out needs at least three things. The tap-only rule was already told to writers and reviewer.

- `roundreview/findings.py`: `negative_steps` on a report, `negative_gate` (a marked first step needs a major in `level`, a marked step with fewer than three tiles a major in `ambiguous`).
- `roundreview/harness.py`: the rules in the prompt, `negative_steps` required when a review completes and returned in the result; three things earlier reviews of early English drafts reported wrongly are named as no fault (recorded-sound notation, a held-out form's own shape, a lean in a few seeds).
- `roundreview/saved.py`: the saved review keeps `negative_steps`.
- `tap_only.py`: **new** `NEGATIVE`, part of `WRITER`: the rules, and the `extensions.negative` mark to set.
- `docs/round-review.md`; `tests/unit/test_round_review.py`, `test_tap_only.py`.

## 2027-01-01: the round review reads the rounds Flashtap made overnight

Asked (the owner, 2026-12-31, of Flashtap's review of made rounds: "why wouldnt we use the existing strata-agent judge? they can see the board and other supporting stuff. don't duplicate it with a worse version"). Flashtap's side is flashtap #420.

- **New** `roundreview/made.py`: `review_made` reads the rounds waiting on Flashtap (`GET /api/v1/made/reviews/due`), builds a kit of exactly those rounds for each template version, reviews it with `run_round_review` and posts the findings back (`POST /api/v1/made/reviews`); a run budget and a budget for one template; a review that did not finish posts nothing.
- `authoring/kinds/round_template.py`: `make_kit(rounds=)` passes `--rounds` to `flashtap kinds kit`.
- `cli.py`: `round-review --made`. `server/app.py`: **new** `POST /api/round-review/made`; `web/openapi.json` and `web/src/api.generated.ts` follow.
- **New** `tests/unit/test_round_made.py`: against a real local server standing in for Flashtap.
- Answering the review of #341: an entry Flashtap sends with no template, version or rounds is that entry's error and the rest are still reviewed; an empty rounds argument no longer builds a sample kit.
- `docs/round-review.md`: "The rounds Flashtap made overnight". Not built: the nightly run itself, which is a deployment's timer.
## 2026-12-31: `RunCode` only where all its limits can be applied

Asked (the owner, 2026-12-31): plan item 1.8, also raised by the review of #337.

- `review/runbox.py`: `available()` now needs a systemd scope whose memory, process and CPU limits are read back from inside it; `unavailable()` says why not. A host that only had the namespaces used to run pull request code with no such caps.
- `cli.py`: `doctor` has a "RunCode box" row.
- `tests/unit/test_review_runbox.py`, `.github/workflows/ci.yml`: a host without the scope gets no tool; CI enables a user manager so the box's limits are tested there.
- `docs/review.md`, `docs/implementation-plan.md`: say so; 1.8 done.

## 2026-12-31: every authoring ending that is not done says why

Asked (the owner, 2026-12-30, the reconciled plan, item 1.2): agent-design §4k clause 8.

- **new** `authoring/endings.py`: one of seven classes, set from recorded facts (a stop, a limit, a reader that will not run, a filed generator or blocking request, an engine error), else the author's `reason`.
- `authoring/tools.py`, `tools.py`: `Complete` takes `reason`, asked for when the harness cannot tell.
- `models.py`, **new** migration `7c1e4a9b2f60`: `ending_reason` and who said it; stored runs are filled from their facts and marked `backfill`, and one with no fact stays empty.
- `authoring/runner.py`: the reason is stored when a finished run is saved.
- `authoring/saved.py`, `web/openapi.json`, `web/src/api.generated.ts`, `web/src/screens/AuthoringScreen.tsx`, `web/src/mocks/fixtures.ts`: the API carries the reason and the Authoring page shows each and counts them.
- `tests/unit/test_authoring_endings.py` (**new**), `test_authoring.py`, `test_agent_harness.py`, `test_diagram_authoring_arms.py`, `web/tests/integration/AuthoringScreen.test.tsx`: cover it; scripted endings name a reason.
- `docs/authoring.md`, `docs/implementation-plan.md`: say so; 1.2 done.

## 2026-12-31: a run at the top of its ladder restarts from a summary

Asked (the owner, 2026-12-31): the rest of the context policy of agent-design #90 (plan item 1.13).

- `engine.py`: `fit_context` answers a conversation near a limit in the design's order (switch, restart from a summary, final turn); `RunBudgets.context_restarts` and `context_high_water_tokens`; `conversation_restart` and `context_summary_failed` events. The summary turn keeps the tool schemas, which providers require with a history that holds tool calls, and a tool call in it counts as no summary. Turns an ACP agent serves are left alone, where before a review on a group could be told to switch.
- `settings.py`, `review/`, `reviewdata/`: `review_context_restarts` (default `0|1`), drawn per pull request and recorded; an older frozen configuration means 0.
- `web/`: API types and settings mocks.
- Answering the review of #339: a summary request that will not be answered (budget, overflow) is taken back; a run that carries on keeps its restart state; the summary turn's artifacts are committed with the turn; a person's answer is kept in the new conversation. `review/followup.py`, `tests/unit/test_review_context.py`.

## 2026-12-31: a follow-up review is shown the code it is asked about

Asked (the owner, 2026-12-31, "yes please" to the follow-up review reports).

- `review/followup.py`, `review/pipeline.py`: each thread to reconcile that has a line at the head is sent with the code around it (`<code_now>`), and `Complete` counts it as read. A resumed review's diff counts too (it was sent, but the check ignored it). The update says the diff and code are there; a refusal for several unread places gives the one `ReadFile` call that reads them.

## 2026-12-31: switch models near the limit, never edit a sent result; the ended trials removed

Asked (the owner, 2026-12-31): implement the decisions of agent-design #90, starting with these.

- `engine.py`: `ContextPolicy` is a limit, a ladder and `switch_at`; `switch_up_ladder` replaces `cope_with_context`. A switch carries the messages as returned, without the earlier model's thinking. `Compaction`, `compact_history` and the `compaction` event are gone; the fields of stored specs are dropped on reading. Overflow recovery is unchanged.
- `review/`: every review switches up `review_context_limits` (a requested one has no ladder, its larger models being paid). `review_context_cope`, `review_compaction`, `Query` (**deleted** `review/query.py`) and `LongContext` are gone; `Dependency` and `RunCode` are no longer on a share; `Read` is always offered. `review/policy.py` reads a frozen configuration that still names the retired fields.
- `thinking.py`, `engine.py`, `settings.py`, `cli.py`: thinking is sent back in every run. The `resend_thinking` setting, the `strata-agent thinking` command and `thinkingreport.py` (**deleted**) are gone; the column is kept for old rows and left out of the API.
- `reviewdata/`: the `u-compact-*` and `r-light`/`r-mid`/`r-full` replay arms are gone; `resume-failed` keeps `r-plain` and `r-big`.
- `clarify.py`, `pipelines.py`, `spinoffs.py`, `models.py`: stop passing the thinking draw on; the column is marked as history.
- `review/followup.py`: a follow-up on the same model keeps the model it had moved up to and the measured size; on another model it drops the earlier thinking.
- `review/pipeline.py`, `review/bench.py`: no move up from a free group or in the bench.
- `docs/review.md`, `docs/thinking.md`, `docs/review-data.md`, `docs/implementation-plan.md`: match the above.
- `tests/unit/`: compaction, Query and thinking-trial tests removed or replaced; switch and resume tests added.
- `web/src/api.generated.ts`, `web/openapi.json`, `web/src/mocks/`, `web/tests/integration/SettingsScreen.test.tsx`: the removed fields.

## 2026-12-31: a long read's later ranges count as read

Asked (the owner, 2026-12-31, "continue" on the problem reports).

- `engine.py`, `review/followup.py`: the `tool_result` event of `ReadFile`, `FileDiff`, `DiffPage` and `Grep` also keeps a clipped answer whole (`read_text`). The follow-up read check saw only the first 2,000 characters, so it refused lines that had been read.
- `repotools.py`: `ListFiles` with a `pattern` no file name matches lists the files in folders that match it.
- `review/siblings.py`: `repo: "listory"` reads `strata-listory` when reviewing a `strata-*` repository.

## 2026-12-31: more faults reported against the review tools

Asked (the owner, 2026-12-31): fix the next batch of problem reports, lenient where intent is clear, else a clear error.

- `engine.py`: a `ReadFile` window inside an earlier one is noted like a repeat. An agent over ACP is noted before it is handed the result (noted afterwards, its conversation no longer matched and was started again), once per call. This corrects "Agents over ACP keep their own context and are not covered".
- `review/followup.py`, `review/tools.py`: a claim needs the anchored line read, not just any part of the file (and a list of matching files is no read); a `Complete` refused for that keeps what it sent; a carried finding moved off the diff is placed, not refused.
- `review/tools.py`, `review/large.py`, `review/pipeline.py`: `Complete` asks once, never on the last turn, for changed files the reviewer never saw.
- `review/dependency.py`: reads `pnpm-lock.yaml`; takes `package`, `query`, `paths`, `start_line`/`end_line`; a search under a wrong `path` covers the whole package; "no pin" and "no match" say what to try.
- `tools.py`, `repotools.py`, `repogit.py`: an argument a reading tool does not use is named (`ToolSpec.also_takes`); more of the usual aliases. `review/batching.py`, `images.py`, `siblings.py` keep the whole tool spec when they wrap it.
- `docs/review.md`; `tests/unit/test_engine.py`, `test_review_large.py`, `test_review_resume.py`, **new** `test_review_tool_reports_followup.py`.

## 2026-12-31: six faults the review agent reported about its own tools

Asked (the owner, 2026-12-31): fix the problem reports about `RunCode`, `Grep`, `ReadFile`, `Dependency` and `run_python`.

- `review/runbox.py`: a command runs with `pipefail`, so `pytest | tail` reports the tests' failure (exit 141 carries what SIGPIPE can mean); a refused `files` path or `folder` is named with the reason, and a write that fails is no longer "the box could not run".
- `repotools.py`: `Grep` whose `paths` and include globs all name no file is an error that says so (with close file names), not "No matches" under a note. `ReadFile` takes several windows mixed with single lines (`1-20,35,50-60`), as a list, or after the path (`a.py:1-20,50-60`). An inline source map is cut from every shown line, and `Definition` (so `Dependency` `symbol`) skips `.map` files.
- `sandbox.py`: a failed `run_python` (Monty) or `run_javascript` keeps the exception first and adds the traceback with line numbers.
- From the review of this change: `lines` is a string or a list in the schema; several windows take every spelling one does; only a source map comment is cut, `chars` reads included; `Grep` suggests files of the revision searched; a NUL or over-long `files` name is refused by name; exit 141 is no longer called harmless; a Monty traceback marks frames from earlier calls.
- `docs/review.md`; `tests/unit/test_review_runbox.py`, `test_review_tool_filters.py`, `test_sandbox.py`, **new** `test_review_tool_reports_reading.py`.

## 2026-12-31: the plan as numbered items, with one authoring platform

Asked (the owner, 2026-12-31): the coding use case is not a priority but has a lot in common with the other authoring (rounds, 3D models, worlds); put it all into a phased plan ready for work. Docs only.

- `docs/implementation-plan.md`: "Next" is now five phases of numbered items, each with what it is done by and what it needs. Phase 2 is new: the parts every authoring kind repeats (declared checks, a reader as a run, submission, a person's verdict, revise, wants, batches, tree artifacts) move into the engine, then world and game level kinds. The coding use case becomes three later items on that platform.
- `docs/agent-design-gaps.md`: its closing pointer names the phases.

## 2026-12-31: the docs say what is built and what is next

Asked (the owner, 2026-12-30): reconcile this code with agent-design and plan the way forward. This is the docs half; no code changes behaviour.

- `docs/implementation-plan.md`: a "Next" section ahead of the done milestones, in the order of the reconciliation.
- `docs/agent-design-gaps.md`, `site/src/content/*.generated.json`: made again from agent-design's records, which were re-read at `ad81da2` (42 features, 33 evaluations, 55 decisions). The hand-written bullets for model sources, continuations, approval inputs, MCP events and egress were checked again and say so.
- `site/scripts/build_data.py`: the gaps intro no longer carries a fixed "last checked" date.
- `AGENTS.md`: the strata-python range as `pyproject.toml` has it; the "open conflict" over "completion gate" is gone, since agent-design uses the glossary's word. `README.md`: `asset_model` builds in Monty or eryx; the sandbox engines as the setting lists them. `docs/still-redraw.md`.

## 2026-12-31: the site's snapshot date follows the regenerated records

Asked (the owner, 2026-12-31): the project sites are out of date. This site's generated records dated from 2026-12-18.

- `site/src/content/siteData.ts`: `SNAPSHOT_DATE` is 2026-12-31, the newest checked date in the records main now holds (42 features, 33 evaluations, 55 decisions). This branch had regenerated them from agent-design `bc10a33`; main regenerated from a later revision first, and the merge keeps main's files.

## 2026-12-30: the site's first tile counts features with code

Asked (the owner, 2026-12-30): reshape the public pages so a visitor sees what is there. The overview's first tile read "Keel features fully built: 0 / 29", true under agent-design's strict status and read by a skimmer as "nothing built".

- `site/src/pages/OverviewPage.tsx`: the strip opens with the two-review-passes finding; the feature tile is "Designed features with code" (implemented + partial + prototype over the total), with the strict count kept in its note; the diagram's engine badge says the same. Architecture still lists every feature's strict status.
- `site/tests/site.test.tsx`: the tile, its note, the engine badge and which of the five tiles comes first.
- Follow-up (review): the "core built" figure counts implemented features as well as partial ones, so it does not fall when a feature is finished.

## 2026-12-30: a repeated reading call is not shown twice

Asked (the owner, approving a change earlier held as a design decision): reviewers report making the same call again later in a run ("The identical Definition call was made twice, four turns apart").

- `engine.py`: a call to a tool that opts in, with the same arguments and the same answer as one still whole in the conversation, gets "[Already shown at turn N, unchanged: ...]". The call still runs: its new answer is what is compared, so a moved head, a stubbed (compacted or overflowed) earlier result, an error or a short answer all show in full.
- `tools.py`: `ToolSpec.note_repeats`. `review/tools.py`, `review/dependency.py`: set on the reading tools; never on `RunCheck`, `RunCode`, `run_python`.
- `review/status.py`: `watch_tools` copies the whole spec (it dropped newer fields).
- `tests/unit/test_engine.py`, `docs/review.md`.
- Follow-up: `engine.py` notes nothing for a call id a turn uses twice, so another tool's result is never swapped.

## 2026-12-30: reading tools, the next round of reported friction

Asked (the owner, 2026-12-30): keep working on the problem reports.

- `review/query.py`: quoted pointer segments, closest keys when one is missing, a `value` column on object rows, columns from entries only when at least half are objects, and a shorter SQL error that says where a missing column is.
- `repotools.py`, `review/batching.py`, `review/tools.py`: cut results can be continued (`Grep` `skip`, `FileDiff` `offset`, `ReadFile` `chars` for long lines); more than two batched patterns take 20 matches each.
- `repotools.py`, `review/siblings.py`: a bare file name with one home is read there, a name found nowhere says so, `ListFiles` falls back to ignoring case, `-` and `_`, and a missing path names an already-read sibling repository that has it.
- `repotools.py`, `builtins.py`: clearer answers to a `Grep` with no pattern, a half-empty `paths` and a `Read` with no ref.
- **new** `tests/unit/test_review_tool_friction.py`.

## 2026-12-30: checking what Claude has left no longer reads a week of sessions

Asked (the owner, 2026-12-30): find why the worker read so much, then share one saved answer and get the percentage without the breakdown.

- `acp_groups.py`: `claude -p /usage` runs with `~/.claude/projects` hidden (bubblewrap, else as before); what each plan has left is shared between processes (`usage_root`), one asking at a time.
- `acp.py`, `docs/acp.md`, `tests/unit/test_acp_groups.py`.

## 2026-12-30: two follow-ups from the retrospectives

Asked (the owner, 2026-12-30): apply the recommendations on the learnings and retrospectives.

- `review/batching.py`: `repo` on one item of `reads` is kept; it was dropped, so the item read the pull request's own file.
- `authoring/kinds/round_template.py`: the prompt says review findings number steps from 0 (learning 161).
- `tests/unit/test_review_siblings.py`.

## 2026-12-30: private repositories a public review may read

Asked (the owner, 2026-12-30): a list of allowed private repositories, for ones with nothing sensitive in them.

- `review/config.py`: `private_readable`, a list of `owner/name` in `review.json`; empty by default.
- `review/siblings.py`, `review/pipeline.py`: `repo` reads a listed private repository from a public review. Git dependencies are unchanged.
- `docs/review.md`, `tests/unit/test_review_siblings.py`.

## 2026-12-30: fixes for what reviewers reported, and skill text for template authors

Asked (the owner, 2026-12-30): group what the agents reported and fix what is worth fixing.

- `acp.py`, `acp_agents.py`: a resumed conversation longer than an agent reads (Antigravity, about 180,000 bytes) has its oldest tool results, then old call arguments, then the middle of its first message stubbed. It used to lose its end, the latest request.
- `review/followup.py`: the threads and earlier findings to answer come before the diffs; `Complete` reports every fault at once, lists the valid thread ids and takes `id`, `note`, `status`, `resolve`, and numeric-string refs.
- `review/pipeline.py`, `repogit.py`: a thread or earlier finding on a file renamed since is named by its new path.
- `review/tools.py`: `FileDiff` with `since` and no `path` lists only the files changed since; `at` ends the diff at another revision. Unread-file refusals carry the other faults too.
- `repotools.py`, `review/batching.py`: `Grep` and `ReadFile` take the argument names reviewers send, keep them when batched, and say what was sent when refused. A missing `dist/` or `node_modules/` path points to `Dependency`.
- `review/siblings.py`: `repo` reads take `at` as a tag, version or commit of that repository; `History` refuses `repo` instead of answering about the wrong one.
- `authoring/kinds/round_template.py`: a new template whose brief names `skills` gets their `kind-dossier` from `flashtap kinds sources --skill`. Deploy Flashtap first: an older one has no `--skill` and the run fails.
- `tests/unit/`: new cases in `test_acp.py`, `test_review_followup.py`, `test_review_tools.py`, `test_review_siblings.py`, `test_authoring_round_template.py`.

## 2026-12-29: browser faults are logged

- Takes strata-react 3.24.6 and starts its client log in the web app's `main.tsx`, so errors and slow or failed requests reach the site's collector.

## 2026-12-29

**Untimed typing is allowed in a Flashtap round.** Asked: typing is not dexterity, so it stays while nothing times it.

- `tap_only.py`, `roundreview/findings.py`: typing words is no longer a breach.

**Flashtap round writers and the reviewer are told rounds are tap only.** Asked: stop rounds that need drawing, a ruler, timing, speaking or typing words being written.

- `tap_only.py` (**new**): the rule. `authoring/kinds/round_template.py` and `round_spec.py` put it in the writer's instructions.
- `roundreview/harness.py`, `findings.py`: a round that breaks it is a blocker in the new category `not_tap_only`.

**The collector takes plain events too.** Asked: application starts and other non-error logs.

- `clientevents.py`: a kind `event`; `GET /api/client-events?kind=` filters.

**One collector for browsers' faults.** Asked: after a hung request that nothing on the server showed, one endpoint and table for every app.

- `clientevents.py` (**new**): merges batches from strata-react's `startClientLog` by app and fingerprint, each batch counted once; `POST`/`GET`/`PATCH /api/client-events`.
- `models.py`, `migrations/20261229_d1915eb6841d_client_events.py` (**new**): `client_events`, `client_event_batches`.
- `server/app.py`, `web/openapi.json`, `web/src/api.generated.ts`, `tests/unit/test_client_events.py` (**new**).

## 2026-12-28

**The round reviewer is told what the board says after a wrong answer.** Asked: fix what round reviews find.

- `roundreview/kit.py`: the verdict is "Not yet." plus the board's own sentences where the Flashtap checkout's marker sends them (flashtap #357); `tests/unit/test_round_review.py`.

**Late review findings on the answer formats.** Asked: fix the answer format reports; these arrived as #313 merged.

- `roundreview/kit.py`: a piece named by id is never also taken for another piece's word, spaces round a word are ignored, and a marker that cannot be asked raises `MarkFailed`.
- `roundreview/harness.py`: a failed marker is not a solver disagreement.

**The round reviewer reads answers written another way.** Asked: fix the reports of the answer format shown differing from what is marked.

- `roundreview/kit.py`: a clock tile answers to "8:25", pieces answer to their words, game rounds are not marked, and a refused shape is shown again.
- `roundreview/shapes.py`: canvas coordinates written as strings are numbers.
- `roundreview/harness.py`: the marker's code is kept apart from the learner's words, two refused shapes unlock the key, and an unreadable solver answer is not a disagreement.

**A review is no longer rejected over where a finding points.** Asked: fix the rejected `Complete` submissions and the missing check runner in the problem reports

- `review/findings.py`: a line the diff does not show moves to the nearest within 5, else the finding goes on the file; a bad range end is dropped.
- `review/followup.py`: a follow-up's non-blocker outside the delta is set aside (`out_of_scope`), and the update names the files to read before calling something fixed.
- `review/envelope.py`: `RunCheck` is only mentioned when the repository has checks.

**Advice learned by earlier runs is now in the author and reviewer prompts.** Asked: put the learned advice from the open learnings and reports into the prompts.

- `authoring/kinds/round_template.py`: the author gets advice on choosing a generator, wrong tiles that give the answer away, wording and reading load, and aids; the sanity reader is told a same-letters, other-sound tile is in scope and not to remove an aid the brief keeps.
- `roundreview/harness.py`: a step listing the checks earlier reviews found worth making.
- `authoring/kinds/diagram_svg.py`: palette fills, black parts, highlights, fix all flaws in one edit.
- `authoring/kinds/asset_model.py`: thin rods without `tube`.

**A model's thinking can be sent back to it, the tool list stays fixed, and the benchmark takes an effort.** Asked: implement all three changes the weekly research called for, and check every model, ACP agent and provider for resending thinking; then have it on for half of the runs, fixed for a whole run and recorded, to monitor its effect. The provider table is in strata-models' `docs/reasoning.md`; the ACP agents are in `docs/thinking.md`.

- `src/strataagent/thinking.py`, `docs/thinking.md` (**new**): setting `resend_thinking`: `half` (default) of new runs, `true` all, `false` none. A run, and any that carries on its conversation, keeps what it began with. An answer's thinking (strata-models' `reasoning_state`) stays on its message with a hash of what the model had read, and is dropped when that no longer fits. Needs the matching strata-models release; without it nothing changes.
- `llm.py`: `LlmResponse.reasoning_state`. `engine.py`: keeps and sends it; `llm_response` events record `thinking_sent` and `thinking_kept`. `settings.py`, `web/openapi.json`, `web/src/api.generated.ts`, `web/src/mocks/fixtures.ts`, `web/tests/integration/SettingsScreen.test.tsx`: the setting.
- `models.py`, `migrations/20261228_b3c95e17a2d4_runs_resend_thinking.py` (**new**): `runs.resend_thinking`, `thinking_returned`, `thinking_sent`, also in the API's run. `pipelines.py`, `spinoffs.py`, `clarify.py`, `review/followup.py`: a run that carries on another takes its draw.
- `thinkingreport.py` (**new**), `cli.py`: `strata-agent thinking` compares the two halves by kind of work and model.
- `tools.py`, `review/reveal.py`: a `brief` tool keeps its one-line description on every turn (it grew to the full one after its first use); `deferred`, `RevealTools` and `ToolResult.reveal` are removed, since they changed the tool list during a run. A stored `deferred` reads as `brief`. Which tools have given their full description is kept in the run's state, so a run that is resumed or carried on does not repeat it.
- `cli.py`, `review/bench.py`: `review bench --effort none|low|medium|high`; the output records `effort` and how many of the review's runs were to send thinking back and did. The default is still the model's own effort.
- `docs/review.md`, `docs/overview.md`, `docs/acp.md`, `AGENTS.md`; `tests/unit/test_thinking.py` (**new**), `test_tool_reveal.py`, `test_review_bench.py`, `test_review_choice.py`, `test_review_modelshare.py`, `test_review_policy.py`, `test_review_profiles.py`, `test_server.py`.

**Review models and efforts are drawn by what they have found.** Asked: "use this findings data to add to the probabilistic choice of model and effort levels. add sol into the mix"

- `armodds.py` (**new**): weight of a (model, effort) from the findings of the last 14 days' first reviews, charged for effort; even with no data.
- `acp.py`, `clients.py`: a group draws its member and effort by those weights (times what each plan has left), and a run keeps both.
- `engine.py`, `llm.py`, `review/pipeline.py`, `review/mentions.py`: `effort_choices`.
- `acp_groups.py`: `codex/gpt-6.2-sol` in `acp-small`.
- `cli.py`: `review odds`.

**Round review screenshots show the rounds being reviewed.** Asked: review the word rounds; the reviewer reported that "stick" showed a loaf of bread. The screenshot server's throwaway home had no word lists, so it drew other words for the same seeds.

- `authoring/kinds/round_template.py`: `make_kit` copies the word lists into the throwaway home.

**Six shared faults the authoring and review agents reported.** Asked: fix the harness problems found in the agents' problem reports, learnings and retrospectives.

- Round review `Attempt`: a bare string is no longer compared with a key only the game can mark (it was recorded as a wrong first try); a tile may be named by its word and a paint by its label; the error and `ShowRound` show the shape (`roundreview/kit.py`, `shapes.py`).
- Round review `Screenshot` says its artifact ref, takes `pin`, and says it takes at most 8 rounds (`roundreview/harness.py`).
- Authoring: a reader that will not run lets the run end `blocked`; `passed` is the one verdict of a gate reader; `check` shows the template verifier's counts; readers are told what earlier readings asked (`authoring/`).
- A follow-up code review cannot call a finding fixed or still there about a file the run never read (`review/followup.py`, `tools.py`, `pipeline.py`). Tests that resolved without reading now read first.
- From review: only a successful look at the new head counts as reading (`review/followup.py`, `pipeline.py`); a reader that answers without a verdict or does not finish counts as broken, and its verdict is kept for a rebuild (`authoring/tools.py`, `runner.py`, the two round kinds); a wrong-shaped `Attempt` shows the blind shape, never the key's example (`roundreview/kit.py`).
- `docs/review.md`, `round-review.md`, `authoring.md`; tests in `test_authoring.py`, `test_round_review.py`, `test_round_shapes.py`, `test_review_resume.py`, `test_review_followup.py`.

**GitHub requests go through one gateway, and the data store reads only what changed.** Asked: "GitHub's hourly request limit is used up", find the data and route all our requests through strata-agent. The hourly `review-data update` re-read about 2,500 pull requests at about 21 points per 10, more than the 5,000 an hour the account has.

- `src/strataagent/githubgateway/` (**new**): the proxy (`server.py`), its cache and reserve (`policy.py`), usage counts (`usage.py`) and `github gateway|usage` (`cli.py`), `/_local/` bulk cached reads for agents (`local.py`); `docs/github-gateway.md` (**new**).
- `models.py`, `migrations/20261228_458f0bf6033d_github_gateway_usage.py` (**new**): `github_usage`.
- `reviewdata/collect.py`, `reviewdata/cli.py`: list first (1 point per 100), read in full only new or changed pull requests, plus at most 150 a run not read for 24 hours.
- `review/github.py`, `settings.py`: `github_gateway_url`; `cli.py`: the `github` command.
- `tests/unit/test_github_gateway.py` (**new**), `test_review_data.py`.

**Reviews can look at pictures and read your other repositories.** Asked: of the access the remaining problem reports wanted, build image viewing and other-repo reading, inside the existing tools if possible.

- `ReadFile` shows a png, jpeg, gif or webp; `FileDiff` shows it as base, head and the changed pixels in red. Only where the reviewer's model takes pictures.
- `ReadFile`, `Grep`, `Definition`, `Outline` and `ListFiles` take `repo`: another repository of the same owner at its default branch. A private repository is read only into the review of a private one.

**Reviews: reading a renamed file at the base.** Asked: look at the remaining code review problem reports.

- `ReadFile` with `at` on a file renamed since then reads it under its old name and says so.

**Reviews: the rest of the reported tool problems.** Asked: look at the remaining code review problem reports.

- A finding can be `file_level`: a defect in a binary file, a file whose hunks are not shown or unchanged code is posted in the review text instead of being refused.
- `FileDiff` with no path lists the changed files; `lines` narrows a long diff to some hunks; `since` shows what changed from an earlier commit.
- `Grep` with no match says where the pattern does match outside `paths`/`glob`, or where its longest name occurs; PDF and PostScript files are left out unless named; a list sent as `pattern` is searched one by one.
- `History` has `details` (full messages and files) and `patch` (the changes to a path). A missing `at` revision names the head and base. A `from` anchor that matches nothing lists likely lines. An inverted artifact range is read as the lines between.
- A provider stream cut by a connection reset is asked again twice instead of failing the run. Follow-up reviews may take 20 turns (from 10). `Complete` reports every error in a finding at once.

**Detailed trees and bushes.** Asked: more and higher poly big tree and bush models.

- **new** `made/models/trees_1.py`: oak, birch, willow, poplar, apple and spruce trees and three bushes, lumpy foliage with leaves standing off it.

**Reviews can run a pull request's tests and code, in a box.** Asked: introduce the proposed abilities to a proportion of reviews.

- A `RunCode` tool: a shell command under `bwrap` with no network, no home folder and no tokens, dependencies installed from the lock files without running the pull request's code. Off without a share in `review_tool_shares`.

**Reviews can read the libraries a repository depends on.** Asked: introduce the proposed abilities to a proportion of reviews.

- A `Dependency` tool: the source of a library at the version the lock file pins, fetched from PyPI, npm, crates.io or a `jburnhams` repository, hash checked and never run. Off without a share in `review_tool_shares`.

**Five more birds for Post Island.** Asked: a few different birds, with shades varied through Etch's repainting.

- **new** `made/models/birds_1.py`: puffin, tern, goose, pelican and parrot, each a body and a wing.

**Two abilities on trial on a share of reviews: data queries and longer context.** Asked: introduce the proposed abilities to a proportion of reviews and monitor the impact.

- A `Query` tool for JSON, CSV, TOML and lock files: SQL over the file, its shape, or what the pull request changed in it.
- `LongContext`: the drawn reviews are held to twice the context before compacting or switching model.
- Both are off without a share in `review_tool_shares`. `strata-agent review-data impact` compares the reviews that got a share with those that did not.

**Ground, sea and sky models for game boards.** Asked: far more varied little flowers and grass, with all assets fetched from Etch.

- **new** `made/models/ground_1.py`: grasses, flower clumps, mushrooms, pebbles, cliff stones, toy sailing boats, seagull and butterfly parts.

## 2026-12-27

**A batched `match` read searched only the first 400 lines.** Asked: work through the remaining problems.

- `repotools.py`: `ReadFile` with `reads` now searches the whole file, as a single call does; `ListFiles` takes `dir`/`folder` and `glob` (also a list).

**The rest of the code review tool reports.** Asked: work through the remaining problems.

- `ReadFile`: several ranges in `lines`; `a.py:10-40` or `a.json, lines 1-20` as the path; files up to 20 MB by window; a plain wrong extension or a package asked for as a module is read, and said so; a file missing at `base` says it is new.
- `Grep`: `\t` works; a long line is cut around its match; a pattern sent as an object is read.
- `Definition` lists declarations before calls. `Outline` counts lines as `ReadFile` does.
- `History`: a commit that misses the `path` lists what it changed; the PR's commits come with messages and files.
- Arguments sent as JSON strings are parsed; an over-long finding title is cut, not refused.
- `run_python` helpers take the tools' own arguments (`glob`, `at`, `match` ...).

**A batched tool call's heading says when it is cut.** Asked: why did a round review report a false finding? The heading echoed the first 80 characters of an answer with no sign of the cut, and the reviewer read it back as what it had sent. The cut is now at 400 characters and says so.

**Code review reports: follow-ups after a merge, `Grep` with paths and globs, false cache alarms.** Asked: fix the faults reported by review runs.

- `review/followup.py`: merging the base branch into a PR put other people's files into the follow-up's scope, and a finding on them was refused as "not a changed file". The scope is now the PR's own files.
- `repotools.py`: `Grep` with both `paths` and `glob` searched either; it now searches the globbed files under the paths.
- `engine.py`: a turn reporting no usage (common over ACP) no longer counts as a cache collapse or an empty context; counts summed over several model steps are averaged over them; cache collapses no longer set `high_friction`.
- `review/batching.py`: batched answers share the size budget, so the first cannot starve the rest; `FileDiff` takes `paths`.
- `review/findings.py`: a malformed finding is asked for again, not dropped.

**Review tools take brace patterns and say when a filter names nothing.** Asked: fix the reported problems with these tools.

- `repogit.py`, `repotools.py`: `{a,b}` works in `ListFiles`, `ReadFile` and `Grep` (it matched no file); `Grep` names any path or glob that matches no file, which read as "no hits".
- `review/findings.py`, `followup.py`: a finding refused for its line is told which lines it may use.
- `tests/unit/test_review_tool_filters.py`.

**The after-run analysis is told what the run had; a preview shows the picture above the question.** Asked: the analysis filed "no diff tool" for reviews that had `FileDiff` and the diff in their first message.

- `engine.py`, `retrospective.py`: a run records the tools offered to it (`tools_offered` in its state), and the analysis is given them; what the run was asked and how it ended are marked where shortened.
- `roundreview/kit.py`: the text of a round names the `pictures` above its question, which only screenshots showed.
- `tests/unit/test_retrospective_record.py`, `test_round_review.py`.

**Antigravity's batched tool calls are one turn; no false "cut off" reports.** Asked: find why agy reviews run out of turns, and fix the faults agents report.

- `acp.py`, `acp_agents.py`: Gemini asks for several calls at once, but `agy acp` sends each only after the last is answered, so each was a turn. The whole response is now read from agy's log (`~/.gemini/antigravity-cli/brain/<session>/…/transcript_full.jsonl`, an internal format) and run as one turn; a log that cannot be read gives the old behaviour. **Corrects** the 2026-12-25 entry's "Antigravity takes five either way": five turns, but one model response.
- `retrospective.py`: the record the after-run analysis reads shortens results without saying so, and it filed them as tools returning partial output. It now marks every cut.
- `review/batching.py`: `ReadFile reads` items may use `start`/`end` and take the call's `path`.
- `roundreview/harness.py`: the prompt names `ShowWords` only when the kit has a word list.
- `tests/`: `test_acp.py`, `test_review_batching.py`, `test_round_review.py`, **new** `test_retrospective_record.py`; `utils/fake_acp.py` can send calls one by one. `docs/acp.md`.

**Round review: nitpicks, and answers in the wrong shape.** Jonathan: fix legitimate findings; nitpicks need a lower level that does not block a trial.
- Round review: a sum written without spaces, and a step's sign written as a story word, are read for what they say.
- `roundreview/findings.py`, `harness.py`: a `nit` severity below `minor`, with what each means.
- `roundreview/triage.py`: nits do not stop a clean verdict. `saved.py`, `cli.py`, `round_template.py`, `web/`: nits are counted and shown.
- **new** `roundreview/shapes.py`: before marking, `"3"` is read as 3, a sentence as its tiles, a side's name as its side and a bond's blank as its row. Right answers written this way were counted as the solver disagreeing.
- **new** `tests/unit/test_round_shapes.py`.

**Test and CI notes under A/B test; the large-Markdown experiment.** Jonathan: try notes by file kind; see whether large Markdown can be left out.
- **new** `review/kindnotes.py`, `tests/unit/test_review_kindnotes.py`; `review/shares.py`, `review/pipeline.py`: `TestsNote`, `CiNote`, off without a share.
- `review/diff.py`, `review/bench.py`, `reviewdata/replay.py`: `md-*` replay arms. Result: Markdown stays shown in full.
- `docs/review.md`, tests.

**Big changes to more data files are left out of a review.** Jonathan: a big change to certain file types is only mentioned.
- `review/diff.py`: `DATA_SUFFIXES` adds `.csv`, `.tsv`, `.dat`, `.txt`, `.html`, `.htm`, `.svg`, `.asm`, `.orig`.
- `reviewdata/live.py`: `v3t`. `docs/review.md`, `docs/review-prompt-changes.md`, tests.

**Big JSON files are left out of a review and do not make a pull request large.** Jonathan: learning-research 125 was called too big over its JSON.
- `review/diff.py`: a data file over 300 changed lines or 20,000 characters is elided but keeps its anchors; it and generated files are not counted towards the size limits.
- `review/dispatcher.py`, `review/pipeline.py`: size is the counted lines and files.
- `review/findings.py`, `review/followup.py`: a finding may anchor to a left-out data file.
- `reviewdata/live.py`: `PROMPT_VERSION` `v3s`. `docs/review.md`, `docs/review-prompt-changes.md`, tests.

## 2026-12-26

**Drawn wheels say which way they turn.** Jonathan: a bicycle's wheels went backwards.
- `etch/adapter.py`: the brief asks for `data-turn` on a wheel (strata-etch PR 93 reads it).
- `tests/unit/test_etch.py`: the same.

**Round review says a marker's code is not shown to the learner.** Reviews of the first MEP rounds reported `(off_by_one)` as learner-facing text, and a badly shaped reviewer answer as a right answer refused.
- `roundreview/kit.py`: Solve's reply labels the code; an answer the board could not have sent is refused, not marked wrong.
- `tests/unit/test_round_review.py`: the same.

**Etch drawings record their moving parts.** Jonathan: the drawing agent should tag parts as it draws.
- `etch/adapter.py`: the brief of an Etch drawing asks for `data-moves`, `data-pivot` and friends on parts that move; Etch (strata-etch PR 77) proposes them for approval.
- Etch uses `diagram_svg` by default. `diagram_shapes` writes its document from shapes, so it cannot carry the marks yet.
**Tuppence, the robot postie of strata-game's Post Island, as a kit program.** Asked: use Etch's models in the game, and add what it lacks; its only robot was a boxy purple one.
- **new** `movers/robot-postie.py`: a round teal robot, 0.69 m tall, with two headlamps, a cap, a satchel of letters and wheels that turn. Filed in Etch as a candidate (`robot`, variant `postie`).

**A finished asset_model run files itself in Etch.** Run 20809's letterbox had to be built and imported by hand, and its program was kept nowhere.
- `authoring/kinds/asset_model.py`: a passing run sends its GLB to Etch (`etch_url`) as a candidate, once per run, with the program in `asset.extras.strata`. The brief may give `category` and `variant`.
- `tests/unit/test_authoring_asset_model.py`, `docs/asset-models.md`: the same.

**The model kit no longer reads from strata-threedee.** It is to be archived.
- `.github/workflows/ci.yml`: the eryx wheels come from this repository's `wheels-4` release.
- `authoring/kinds/asset_model.py`: the kit sources' provenance names this repository.
- `README.md`, `wheels/README.md`: the same.

**Sandbox limits stop runaways, not slow work.** Jonathan: 10 s may be too short.
- `sandbox.py`: a call now has 10 minutes (was 10 s) and a sandbox 6 hours (was 1 h). Time inside host functions never counted.
- `tests/unit/test_sandbox.py`: tests keep a 10 s limit so an endless loop in one still ends quickly.
- `docs/diagrams.md`: the new figure.

**asset_model: an endless model program no longer leaves a process spinning.** Asked from a runaway process alert.
- `authoring/kinds/asset_model.py`: the host runs in its own process group, which is killed at the time limit; before, only the host was, and Monty's worker kept running.
- `authoring/asset_host.py`: the Monty session also has the time limit itself (`max_feed_duration_secs`).
- `tests/unit/test_authoring_asset_model.py`: the endless-program test checks nothing is left running (it fails on the old code).
- `docs/asset-models.md`: says so.
- `sandbox.py`: every sandbox now has a time per call and a maximum lifetime (**new** `Limits`, 10 s and 1 h by default), which a job sets for itself on `CodeSession`. A Monty worker is killed at its lifetime, busy or idle; eryx and QuickJS, which run inside our process, are discarded at their next call.
- `authoring/asset_host.py`: the host also ends itself shortly after its time limit, if nothing else has.
- `tests/unit/test_sandbox.py`: tests for both limits.

## 2026-12-25 (errors stay where they happen)

**Model authoring moves here from strata-threedee** (branch `claude/project-thread-fjdgd7`). strata-threedee is being retired into Etch, which only keeps and serves assets; strata-agent owns how they are made.

- `modelkit/`, `assets/`, `made/`, `movers/`, `wheels/`, `.github/workflows/wheels.yml`: **new**, copied from strata-threedee; they draw with `strata_python.model3d` in place of its `threedee` package. `made/manifest.py` now takes Etch's packs folder.
- `pyproject.toml`: a `kit` dependency group (in `dev`) with their libraries, strata-python 1.3.3 or later, and the kit linted by `scripts/check`.
- `authoring/kinds/asset_model.py`: with no `model_kit_dir` set, the checkout it runs from is the kit. `ci.yml` no longer checks strata-threedee out; its tests (**new** `test_modelkit.py`, `test_assets.py`) run here.
- `modelkit/README.md`: name a material for each thing someone might recolour, because Etch repaints by material name; `test_modelkit.py` checks it against `strata_python.colours`.
- `authoring/kinds/asset_model.py`: a program that never ends is stopped on Windows too (its whole process tree is killed; the run hung before).

**strata-react 3.11.2 (branch `claude/project-thread-738ib8`)**
Jonathan: apps should not die on one error.

- `web/package.json`, `package-lock.json`: strata-react 3.11.2, which contains a render error to its own section and shows a notice with details.
- `web/src/routes.tsx`: `RouteError` as the root `errorElement`.

## 2026-12-25

**Template authors get the schema and can search existing templates.** Asked for: a schema and an example, and a smart search of existing templates with embeddings from strata-models.

- `src/strataagent/authoring/templatesearch.py` (**new**): templates ranked by `text-embed` (bge-m3) against a query, vectors cached by version.
- `src/strataagent/authoring/kinds/round_template.py`: **new** source `schema` and tools `find_templates`, `read_template`.
- `tests/unit/test_authoring_round_template.py`: covers them.

**Round template authors start from an example and a generator index.** Asked for: find why authoring runs run out of turns. In 36 runs, new templates guessed their layout through repeated schema errors and searched a 30,000-line capabilities source; a Flashtap deploy failed calls in 6.

- `src/strataagent/authoring/kinds/round_template.py`: **new** sources `generators` (one line each) and, for a new template, `example` (a live template); a refused Flashtap connection is waited out.
- `tests/unit/test_authoring_round_template.py`: covers the three.

**`asset_model` runs in Monty or eryx, drawn evenly; bubblewrap is gone.** Asked for: build out Monty alongside eryx, with parity, and trial both on an even split to see issues.

- `src/strataagent/authoring/asset_host.py` (**new**): the native half. Runs the program in Monty with `modelkit` as a host module, or rebuilds the model eryx left as JSON, then uses the kit's own checks, export and pictures.
- `src/strataagent/authoring/kinds/asset_model.py`: eryx runs only the program and its tests; each run draws `_sandbox` in its brief; the author is told the restrictions both share; the bubblewrap path removed.
- `src/strataagent/settings.py`: **new** `model_site_dir` and `model_sandbox`.
- `tests/unit/test_authoring_asset_model.py`, `tests/data/asset_model_parity.py` (**new**): tests on the real kit, the same program in both.
- `.github/workflows/ci.yml`: fetches and builds the kit.
- `docs/asset-models.md`: setup and how to compare the two.

**The model sandbox can be eryx** — asked: build the model kit for eryx rather than add a second sandbox.

- `src/strataagent/authoring/kinds/asset_model.py`: when `model_kit_dir` is a folder made by strata-threedee's `wheels/site.py`, programs are built in eryx (10 minute limit, 2 GB); a checkout still runs in bubblewrap. A link the program leaves in place of its report or picture is not read.
- `tests/unit/test_authoring_asset_model.py`, `docs/asset-models.md`, `src/strataagent/settings.py`.

**A long tool call no longer loses the turn** — the desk fan and office chair runs hit `IdleInTransactionSessionTimeout` on the live database.

- `engine.py`: while a tool runs, the step's transaction may sit idle for as long as its lease, not the pool's 120 s. `tests/unit/test_engine.py`: reproduces the error on Postgres.

**`asset_model`'s sandbox starts a uv venv's Python** — the first run on the deployed service ended `blocked`: `bwrap: execvp .venv/bin/python: No such file or directory`.

- `authoring/kinds/asset_model.py`: the links on the way to the interpreter are made inside the sandbox; uv goes through an alias folder that was not there. `tests/unit/test_authoring_asset_model.py`: that layout.

**OpenCode Go's models can be group members.** Asked: use its Haiku as a lower priority.

- `acp_agents.py`, `acp_gate.py`: `opencode-go/…` is an agent id, with its own spent mark.

**`asset_model`: our own agent writes 3D models** — Jonathan: take USDCraft's approach, tools and prompts, not its SDK, and use our own agent over ACP.

- **new** `src/strataagent/authoring/kinds/asset_model.py`: the kind; model programs are built in bubblewrap with strata-threedee's `modelkit`, checked, and shown after every change; `render_candidate` looks from any angle and pose. Prompt adapted from USDCraft's (Apache-2.0).
- `settings.py`: `model_kit_dir`. `authoring/submit.py`: `asset_model` can be submitted. `authoring/kinds/__init__.py` imports it.
- **new** `docs/asset-models.md`, `tests/unit/test_authoring_asset_model.py`.

**Priorities within an ACP group.** Asked: use Antigravity's Sonnet as a lower priority in the Sonnet groups.

- `acp_groups.py`, `acp.py`: `>` in `acp_groups` starts a lower priority, asked only when the members before it cannot take the call.
- `acp_gate.py`: **new** `allowance`: a spent Antigravity Claude model no longer marks its Gemini models spent, or the reverse.

**Agents over ACP can make several tool calls in one turn.** Asked: our tools should take several items, and agents should be able to call several tools in a turn.

- `acp.py`: tools safe side by side are marked `readOnlyHint`, without which Claude Code and Codex ran one call a turn (tried: five lookups took five turns without it, one with it; Antigravity took five either way).
- `tools.py`: **new** `with_many` (a tool also takes a list of items), `ToolSpec.parallel` and `ToolGroup.parallel_names`.
- `builtins.py`, `roundreview/harness.py`: list arguments on the tools runs repeat, and the review prompt asks for rounds a few at a time.
- `llm.py`, `engine.py`: `LlmRequest.parallel_tools` carries the names to the ACP client; strata-models is not sent it.
- `tools.py`: tools are read-only unless they say otherwise; every tool that writes, records or ends the run now says `read_only=False`. `RunCheck` and the round `preview` only look, so they are now read-only.
- `docs/acp.md`: "Several calls in one turn". **new** `tests/unit/test_with_many.py`.

## 2026-12-24: Python 3.13 or later

- **An Etch drawing can be a later scene of another.** Asked: keep scenes of one story matching. `first_scene_svg` on a drawing request is shown to the author, who copies what both scenes have in common.

- **Library pictures only when a brief asks.** Asked: use them only where pictures must match. `diagram_solo` and `diagram_checked` draw everything themselves; a brief naming "library picture #n" gets the `_library` kind with the find, get and insert tools.

- **Etch drawings reuse library pictures.** Asked: a search, get and insert picture tool. `diagram_solo` and `diagram_checked` authors have `find_pictures`, `get_picture` and `insert_picture` (approved pictures, placed by handle; no XML handled), and a rewrite keeps what was inserted.

**Authoring names missing artwork instead of blocking.** Asked: build templates that reference pictures not made yet.
- `authoring/kinds/round_template.py`: the author is told the `picture:`, `diagram:` and `scene:` names and `extensions.assets`.

