# Reviewing a kind of Flashtap round

Status: **built and run on real kinds** (`src/strataagent/roundreview/`, `strata-agent round-review`). The sibling of the pull-request review ([review.md](review.md)) for rounds: where a code review reads a diff and returns findings anchored to lines, this reads a **kind** of Flashtap round and returns findings anchored to the sampled rounds that show them. It is a first pass for the person who signs a kind off (Flashtap's draft and live status); it changes nothing in Flashtap.

## What it is given

A **review kit** made by Flashtap (`flashtap kinds kit`, its `docs/round-review.md`): a folder with `kit.json`, `audio/` and `shots/`. This repo never imports Flashtap, so the kit is the whole contract (`roundreview/kit.py` reads both legacy `mode`/`name`/`levels` kits and template-style `id`/`title`/`steps` kits). The first message holds the **guide** (how rounds work, aids, what a good round is) and the kind's **dossier**: what it is, the skills it is credited with and their role, what the programmes say of each (descriptions, stage labels, curriculum objectives, what a skill needs and leads to, misconceptions), where it sits on the pathway and what it waits on, and every step of difficulty with its choices, number range, exposure and aids.

```bash
flashtap kinds kit sounds order --out kits && node web/scripts/review-shots.mjs <server url> kits/sounds kits/order   # in the Flashtap repo
strata-agent round-review kits/sounds kits/order --out reviews [--model ...] [--solver-model ...] [--max-turns 80] [--max-cost 2]
```

Output: `<kind>.json` (summary and findings) and `<kind>.md` per kind, and the findings as a `round-review` artifact of the run.

## Tools (all read-only)

| Tool | Does |
| --- | --- |
| `ListRounds` | every sampled round (a kind's steps at several seeds): id, step, heading, whether tried and its screenshot seen |
| `ShowRound` | the round as a learner meets it, in words: heading, what is said, the big picture, tiles or pieces and places, drawn things, aids, the step. **No answer, no feedback.** |
| `Screenshot` | the board as drawn, as an image the reviewer sees, with its artifact ref; `pin` keeps it in view; at most 8 rounds a call |
| `Listen` (only with `--audio`) | what a speech model (strata-models `transcribe`) hears in the clip of each line said before any answer, or one line; a clip that does not say its line shows |
| `Attempt` | answer a round (a tile id, or place id to piece ids) and be told right or wrong and what that tap says. The first attempt is kept as evidence |
| `ShowKey` | only after an attempt: the keyed answer, every tile's feedback and the generator that made each wrong tile |
| `Solve` | a **different** model solves the round blind from the screenshot and the text as a learner at the step might (strata-models `text` role with a schema): its answer, whether it was sure, what else seemed right, whether it agrees with the key. A disagreement or an unsure solver marks an ambiguous round |
| `Complete` | ends with the summary and findings |

## The gate

`Complete(done)` is refused until every round has been **tried** (before its key), every round's **screenshot** was looked at, with `--audio`, the speech was listened to (at least three rounds, or all there are, that have a listenable clip), and a third of the rounds were put to the solver (waived if the solver cannot run, a rate limit say). Every finding must name a round of the kit or `kind`, with a severity (blocker, major, minor), a category (wrong answer, ambiguous, gives away, level, skill, aids, speech, visual, content, feedback, distractors, variety, other), what a learner would meet, and the evidence. The reviewer and the solver must be different models. Judgement stays with the reviewer: the gate only makes sure it looked.

## The Round reviews page

`/round-reviews` lists every saved review (kind, rounds, findings by severity, summary, reviewer, run); `/round-reviews/<run id>` shows the findings (each linking to its round), the dossier and guide the reviewer was given, then **every round of the sample**: the board as a screenshot, the round in words, each line it says with a player for its clip (and, where the reviewer listened, what the speech model heard), the reviewer's first attempt, the blind solver's verdict, and the key. At the end of a run `roundreview/saved.py` keeps the kit, every screenshot and clip as artifacts and the review itself (`round-review` artifact), so the page needs nothing from Flashtap or the machine that made the kit (`GET /api/round-reviews`, `/api/round-reviews/{run_id}`). Runs made before this keep their findings only in `--out`.

**Audio and images in every transcript.** A tool result can carry `audio_refs` (artifact sha256s) beside `image_refs`: the ledger keeps them, the model is not given them, and the run page plays them in place (`ListenFn` clips here; an MCP `audio` block is stored and listed the same way). Pictures already showed there. EventLog has no audio slot, so the player is a stand-in in `RunDetailScreen.tsx` until strata-react takes one (issue raised there).

## Settings

`round_review_model` (default `free:muse-ember-1.1-api`: takes pictures and tools) and `round_review_solver_model` (default `free:gemini-3.8-flash-api`). Free groups are preferred, but the free windows (20 calls a minute, 900 a day) and the Gemini monthly cap both ran out during the first runs; a review makes about 20 turns with a dozen tool calls each, so use `--model` with a paid model when the free window is closed (a counting review on Haiku cost $0.02).

## First runs (2026-12-16)

On Haiku 5.5 as the reviewer and a free vision model as solver: **counting** (15 rounds): no findings, two design remarks. **sounds** (12 rounds): a real speech fault (the target /t/ was heard as "Let's go." in every /t/ round, 0.16 s), the stated digraph and trigraph range never the right answer, the same sound keyed to `tt` or `t` by the example word, and a distractor `dd` that is not a taught grapheme. Whether the speech model's transcript of a bare consonant is right or a limit of the model is for a person to listen to.

## Batch triage & refinement handoff

`src/strataagent/roundreview/triage.py` drives Stage 2 batch triage across DB-backed Flashtap templates (`GET /api/v1/templates` + `GET /api/v1/templates/{id}`):

```bash
strata-agent round-review --templates --flashtap-url http://127.0.0.1:8369 [--status live] [--band B0] [--only-unreviewed] [--limit 20] [--concurrency 2] [--budget 1.0] [--model claude-haiku-5-5-api] [--second-model gemini-3.8-flash-api] [--solver-model free:nemotron-3.5-super-vl-free-opencode] [--out triage]
strata-agent round-review refine <verdict_id_or_template_id> [--version live|latest|N] [--flashtap-url URL] [--execute]
```

- **Priority order**: already-`live` unreviewed revisions first, then easiest pathway band ascending (`B0 -> B7`), unreviewed before reviewed, then `template_id`.
- **Two-model-family `perfect_review` gate**: when `--second-model` (from a distinct model family than `--model`) is set and pass 1 has `0` verify errors, `0` verify warnings, `0` DOM render defects, `0` review findings, and `sanity` passes all 4 checks with `0` problems, pass 2 runs on the second model family. Spotless across both certifies `perfect_review = true`.
- **Persisted verdicts** (`round_triage_verdicts`, keyed uniquely by `(template_id, version, content_hash)`): `perfect_review` | `clean_with_notes` | `template_curable` | `upstream_content` | `code_bug`.
- **HTTP API**: `GET /api/round-review/triage`, `GET /api/round-review/triage/{id}`, `POST /api/round-review/triage`, and one-click `POST /api/round-review/triage/{id}/refine` (queues a `round_template` authoring run pre-loaded with the fetched DB revision and Stage 2 findings, no manual JSON export).

## The rounds Flashtap made overnight

`src/strataagent/roundreview/made.py` reviews the very rounds Flashtap's night job made for play (Flashtap's
`docs/night-job.md`, "some rounds are reviewed before play"), with this same reviewer: nothing about it is a second,
lighter review.

```bash
strata-agent round-review --made [--flashtap-url URL] [--limit N] [--budget 5.0] [--max-cost 2.0] [--model M] [--solver-model M] [--json]
```

- **What it reads**: `GET /api/v1/made/reviews/due` on Flashtap: the rounds waiting, by template and version, each as its step and seed. Nothing of a learner is in it.
- **The kit**: `flashtap kinds kit --template ID@V --rounds 0:123,1:456` in the Flashtap checkout (`authoring_flashtap_dir`), with screenshots, so the reviewer sees exactly what a learner will. That checkout must be new enough to know `--rounds`.
- **The review**: `run_round_review` on that kit, told that these are the rounds for tonight and not a sample. A render check that fails is a `visual` finding on its round.
- **What goes back**: `POST /api/v1/made/reviews` with the rounds the kit held, every finding, the run and whether the blind solver disagreed. Flashtap decides what a finding does (it withdraws a round on a blocker, a major or a doubted key). Rounds that could not be reviewed (no spec, a kit that could not be made, a review that did not finish) go back with one major finding, `unreviewed`, that says why, so Flashtap withdraws them and the command still exits 0. They stay due, and it exits 1, when they were never tried (the budget was spent) or when several templates were tried and not one could be reviewed: that is the reviewer being down, not the rounds.
- **Budget**: `--budget` for the whole run, `--max-cost` for one template; templates with the most rounds waiting go first, and the rest are reported as not reviewed.
- **HTTP**: `POST /api/round-review/made` does the same against the configured Flashtap.
- **When**: nothing in this repo runs it. A deployment runs the command each night after Flashtap's job has made its sets (a timer; `docs/deploying.md` is where a service's timers are described).

## Not built

- Calibration on more than one day of play: the case set ("Cases" below) is small, and its good rounds are ones nobody complained of.
- Posting findings into Flashtap's kinds review screen: findings are files and `round_triage_verdicts` rows for now.

## Audio is opt-in, and notes at every level

What matters for a round is what it is **told to say** (its lines), not how the voice renders it: voice faults are a separate concern. So the review does **not** send sounds to a model by default: no `Listen` tool, no speech gate, and the prompt says not to report voice quality. `strata-agent round-review ... --audio` turns it on, for a kind that would benefit (one with sentences or numbers read out). Even then `Listen` refuses a line whose clip is a person's pre-recorded sound (the kit's `source: recorded`, known correct) and any clip under half a second (`MIN_LISTEN_SECONDS`: a speech model mishears a bare sound, as it heard a /t/ as "Let's go."); neither counts toward the gate.

Instructions to the reviewer can be given at every level: `--note TEXT` / `--note-file F` for one run, `notes` in `kit.json` for the whole kit, `kind.levels[n].notes` for one step, and `notes` on a round (ShowRound shows them). They go into the first message under "NOTES FOR THIS REVIEW".

## Word list findings (2026-12-20)

A fault in a round is often a fault in the word list (a picture that is not the word, ship beside boat, a word at the wrong level). A kit of picture words carries `words` in `kit.json`: `table` (every word the kind can draw, with its picture, category, level and other names, as Flashtap's authoring sources give it) and `how` (what a reviewer may propose). The `ShowWords` tool (only when the kit has `words`; `contains` filters rows) shows it. A word-list fault is reported in the category `words` with a `word_change`: `word`, `change` (picture, alias, category, level, remove, add, pair) and `detail`. The markdown shows it as "Word change: ...". Findings are files; a person adopts a change in Flashtap's `packs/words.toml` (its docs/words.md).

**Tap only.** A kind that needs timing, drawing, a ruler, precise dragging or speaking is a blocker (`not_tap_only`): Flashtap rounds only ask a learner to tap, pick, place and type untimed (`tap_only.py`).

**Negative questions.** A step that asks for the one that is not, is different or is wrong is named in `negative_steps` when the review completes (a field it must give, `[]` when there is none). Two rules go with it, and the gate refuses a review that names a step and leaves its break out (`findings.negative_gate`): a first step never asks one (a major in `level`; not for a `held_out` kind, which has no first step to speak of), and an odd one out needs at least three things (a major in `ambiguous`). Flashtap keeps the marked steps with the review, and its night job makes few of them (its `docs/night-job.md`). The writers are told the same rules and to set `extensions.negative` (`tap_only.NEGATIVE`).

**Level.** A reviewer that reads and counts without effort does not notice that a learner cannot, and rounds far too hard for a first meeting passed (2027-01-01). Two things answer that:

- `roundreview/demand.py` counts from the kit, with no model, and adds a major `level` finding for what is plainly too much: a first step that wants more than 4 answers in a round (a second step sampled alone, more than 6), or numbers past its band (10 up to L0.4, 20 up to L1.1); a step that wants more than 3 answers more than the one before, or 2 more with numbers more than doubled; and things drawn the same that only a printed name tells apart (below L1.3, unless the skill is reading). The most of any round counts, not the usual. The limit of 4 is what Flashtap's built-in kinds keep at their first steps. The reviewer is told what was counted, and cannot argue it away.
- `level_check`: the reviewer answers for every step what a learner does in one round, which printed words must be read that nobody says, and whether a learner who can only do the step before would manage. A "no", or words to read, without a major finding in `level` or `aids` is refused. Too hard is never minor.
- Every round the review calls too hard is withdrawn before play, a matter of opinion or not (the owner, 2027-01-02). A `level` finding says `too_hard`, and one that is becomes major whatever it was called; a step that `level_check` or `year_check` says is too hard gets a major finding on each of its rounds that has none (`findings.withdraw_too_hard`). A finding on the kind says which `steps` it is about, and only their rounds go: with a kit of tonight's rounds at step 0, "step 4 is too hard" had taken out step 0 (Flashtap reads `steps` in `engine/madereview.py`). Some fair rounds go too: they are looked at the next day, and either the round is corrected, or the reviewer is and the round put back (`flashtap rounds restore`).

The reviewer is told the school year a kind is for, from its band (`school_years.py`: `L0.3` is Reception, `L1.1` Year 1), and `year_check` asks whether the round is an age-appropriate way to test that skill (the owner, 2027-01-01): first how a teacher of that year would check it, then whether the round is like that, then what to ask instead. "No" must come with a major finding in `level`, `skill` or `aids`. For the first step it also says the smallest, easiest possible way to introduce the topic to a child, and whether step 0 is that. The curriculum is taken as right and the round as what to change. The years say who a round is written for; what a learner gets next still comes only from what they have shown.

A picture is judged by what it shows, not by the word it is for (the owner, 2027-01-01: asked for "dog", the picture for "dig" was a dog digging). `picture_check` lists every word a learner might say on seeing each picture, and `roundreview/pictures.py` compares them with the word asked for: a wrong tile that also shows it is a major `ambiguous` finding. It is only as good as what the reviewer says it sees, and on the first trial it named each picture by the word it was for. A template's kit names pictures without their set (`dog`); `kit.load` puts one back (`noto:dog`), since a bare name reads as a printed word and both checks would pass it over.

So another model looks first (`roundreview/looking.py`, the solver's model, one call for each of at most 6 boards, the steps in turn). It is shown the board, and the board after the browser played it, and told only what the board asks: no words of tiles, no skill, no key. Code takes one thing from its answer as a major finding: more than one drawing of the word asked for (`ambiguous`). What else it doubts (one thing of a row left alone on a second line, a thing that does not look like what the words call it, a printed number that could be taken for something else, drawings over each other) is listed in the reviewer's first message, and `look_check` must settle each one from the board: a doubt that holds becomes a `visual` finding, major if a learner would be misled or stopped and minor if they would manage. A model that cannot look is asked again after 5 and 20 seconds; if it still cannot, the review goes on and says so in `not_looked`, not in `notes`, which Flashtap counts against the round; `--made` prints it under the template.

How a learner answers climbs with the steps (the owner, 2027-01-01): multiple choice first, then a single entry, several entries only on later steps, and everything with a mouse alone. `level_check` names it for each step, and the same rules are counted from the boxes and on-screen keys the browser saw (`board` in the kit's `render-report.json`; a kit without it is judged by the reviewer alone). A kind whose dossier says it `follows` a multiple-choice kind of the same skill may start with an entry.

It does not know the learner: a round that is right for its skill and given too early (bridge or bride, for a learner on first letters) is Flashtap's choosing rule to stop.

**What is not a fault.** The prompt also names what reviews of the early English drafts reported wrongly (2026-12-24 to 31): the notation for recorded sounds (`/m.ʌ.d@60/`), a held-out form taken for a level fault, a lean read from a few seeds, and (2027-01-01, the owner) pictures that say their own names beside a printed word that is never said. That such a word can be picked out from a few letters is a fault of the wrong tiles, if any, and is reported as that.

## Cases: rounds known to be broken

`strata-agent round-review cases FOLDER` scores the reviewer on rounds a learner found broken after a review had passed them, and on good rounds as controls. `FOLDER/cases.json` is `{"cases": [{"id", "kit": "<folder>", "must_find": [{"fault", "categories", "words", "seen_in"}]}]}`; a case with an empty `must_find` is a control, where any major finding is a false alarm. The first set (2027-01-01: nine broken rounds, seven nobody complained of) is in the private learning-research, `evals/round-review/`: keep sets there, not in a public repository. A fault is found when a major or blocker finding is in one of its `categories` and says one of its `words` (if it has any). What the browser's own check found (`render-report.json`) counts too, as it does on the nightly path. `--note`, `--note-file` and `--audio` apply as to any review. `--counted-only` scores what code finds alone, with no model and no cost; names after the folder run only those cases.

When a round is reported, freeze it before it is fixed: `flashtap kinds kit --template ID@VERSION --rounds step:seed`, then `web/scripts/review-shots.mjs`, from the Flashtap it was played on, because the board changes as well as the template. Keep the voice clips out, and check that the kit names no learner. The prompt's examples are never taken from the cases, or the score would only show that it read them. Run the cases after any change to the prompt or the rules, and compare with the last run: it is a small set, and a case's wording can be met by chance, so read the findings of a case that changed.
