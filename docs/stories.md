# Writing a listening story, checked four ways

Status: **built, first live trials run** (`src/strataagent/stories/`, `strata-agent story`). Written 2026-12-14 at the owner's suggestion: let the agent iterate and edit until done, and keep the judge outside it, as a tool call, so it stays honest.

## What it is for

The Flashtap stories (short read-aloud stories with listening questions; Flashtap's `docs/stories.md`) are written by strata-models' `write-story`, `judge-story` and `edit-story` roles through strata-python's `stories.best_of_n`: one draft, then at most N judged edits, each from the best candidate so far. That is a fixed loop: it stops when the rounds run out, and the edit role may only make small patches. A story that needs a larger rewrite, or whose problem is one of meaning rather than wording, is left for a person.

This task gives the same job to an **author agent** that decides what to do next: write the whole story, patch it, run the checks, read their findings and go again, within a turn and cost budget. What it may not do is grade its own work.

## The four checks, and the gate

| Check | Who runs it | What it says |
|---|---|---|
| `check` (code) | `strata_python.stories.code_checks`, the same ones the fixed loop and the Flashtap pack use | Required wording of each key fact, length limits, the key among the choices, choices alike in form, no sound-alikes, no American forms |
| `judge` | strata-models' `judge-story` role (preset v5) on a model that is not the author | Reads the story blind (answer keys hidden), answers every question, lists issues with a severity. A blocker, or any question answered differently from its key, is a fail |
| `sanity` | `stories/sanity.py` on a third model | Does it make sense, is any language confusing or odd for the age, is every question unambiguous with the right key, is it safe and true |
| `structure` | strata-models' `describe-story` role (a cheap model), held to the text by `strata_python.stories.structure_checks` | Can the events, causes, counts and places be read back out of the sentences? A cause counts only where the later sentence says "because" or "so"; an event's actor and object must be said in its own sentence. It must score 0.9 or more, the bar Flashtap's pack export applies, so a story that passes is one the pack can keep with its reading |

`Complete(done)` is refused (the completion gate, `check_complete`) unless **all** hold on the author's *current* text:

- the code checks find no problem;
- the judge has read this exact text (a hash of title, paragraphs and questions) and passed it;
- the sanity check has read this exact text and said `pass`;
- the structure reading has read this exact text and scored 0.9 or more.

Any change to the story makes every reading stale, so the author has to ask again; it cannot carry a pass over an edit. The author's own account of its criteria is required by `make_complete_tool`, but the gate does not rely on it.

The **result is the last text that passed all four**, stored as a `story` artifact. If a later edit spoils a passing story and the run ends, the earlier passing text is still the result. A run that never passed has no result and says so (`No version of the story passed all four checks`).

The author, the judge and the sanity checker must be **three different models** (`run_story` refuses otherwise): agent-design §4h rule 3, as in the redraw task.

## Tools

`write_story` (the whole story JSON, with the numbered sentences and code problems in the answer), `edit_story` (exact replacements through `stories.apply_patch`, plus evidence updates; nothing applied if any fails; the author may remove a sentence), `check`, `judge` (at most 8 a run), `sanity` (at most 6), `structure` (at most 6), the Keel built-ins and `Complete`.

## Running it

```bash
./strata-agent story spec.json --out story.json [--model ... --judge-model ... --sanity-model ...] [--max-turns 24 --max-cost 1.0]
```

`spec.json` is the spec the strata-models story roles take (brief, key facts with `must_say` words, limits, reading level, item types, question mix, required skills; keys starting `_` stay hidden from every model). Settings `story_model`, `story_judge_model` and `story_sanity_model` default to different models of strata-models' free group. The author runs at `high` priority (a synchronous run; the command refuses other priorities); a story takes a few minutes.

A restarted worker rebuilds the story from the ledger (`rebuild_session`): story changes are replayed in order; a judge, sanity or structure call is **not** asked again, its recorded verdict (the first characters of the stored result) is put back against the text it was made on.

## What the first trials showed (2026-12-14, free group, scratch database)

- A story from a held spec whose key facts could not fit its own 7-word sentence limit ran 25 turns and ended `failed`, saying so: the judge kept asking for single-sentence key facts the limit forbids. The honest ending is the point; the cure was in the spec generator, which now refuses a key fact over the limit.
- A story the fixed loop had left for a person (awkward comparison wording) passed all three checks then in use (the structure reading came later) in 12 turns, 4 judge and 4 sanity readings.

## Not built

- The readings run through strata-models directly, not as child runs, so they are not in the run tree's shared budget ledger (`engine.ledger_reason`); the caps above stand in for it.
- No calibration of the sanity checker (labelled good and damaged stories, agreement with a person); the redraw judge's plan has the pattern.
- Importing a passing story into an app's story store is the app's job: Flashtap reads `--out` as a manual candidate.
- A queue or batch command; a batch is a shell loop over specs, one SQLite writer at a time (a shared Postgres removes the limit).
