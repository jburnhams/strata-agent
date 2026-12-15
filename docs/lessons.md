# Writing a lesson from the curriculum, checked three ways

Status: **built, not yet run live** (`src/strataagent/lessons/`, `strata-agent lesson-specs`, `strata-agent lesson`). Designed in learning-research `exercises/lessons/`; the lesson model, its rounds and the spec builder are strata-python's (`lessons`, `lessonspec`).

## What it is for

A lesson is a few true statements about the world that together contain one skill, with rounds that test it was learned. Writing lots of them by hand does not scale, so the work is split the way the story task splits it: a **spec** says what to teach and what to check against, an **author agent** writes and rewrites the lesson, and checks the author cannot grade itself decide when it is done.

## Where the spec comes from

`strata-agent lesson-specs <curriculum> --out specs/ [--subject science] [--band L0.3] [--skill ID]` reads a learning-research style export (`subjects/*/*/nodes.json`, `edges.json`, `mappings/*.json`) and writes one spec per factual or conceptual skill (`strata_python.lessonspec`). A spec holds:

- the skill, its band and description;
- **passages**: where the programme speaks of the skill, each with its source slug and reference, and the programme's own words where a mapped objective gives them;
- the **misconceptions** that point at the skill (from `misconception-of` edges);
- the **held-out example forms** the skill names;
- **limits** for the band: sentences, words and claims.

It holds sources, never claims or wording: the author writes the claims and cites a passage for each.

## The three checks, and the gate

| Check | Who runs it | What it says |
|---|---|---|
| `check` (code) | `strata_python.lessons` (`problems`, `coverage`) and this module | The lesson is well formed; teaches the spec's skill at the spec's band within its limits; each claim cites a source slug the spec has or says it is unchecked; every claim is tested by two round types, one on an example the text never showed |
| `judge` | strata-models' `judge-lesson` role (preset `lesson-judge-v2`, context `{spec, lesson}`) on a model that is not the author, given the passages | Each claim is `supported` (a passage says it), `unchecked` (true but no passage states it: for a person) or `contradicted` (false, or wider than the passage); each wrong version is really wrong, not arguable (a reasonable person could not call it right for some animal, age or situation), and each claim has at least one that is not silly; the skill is taught. A contradicted claim or a true wrong version fails it whatever verdict the model gives, and so does a reading that skips or repeats a claim, a wrong version or an example, or faults an example (one that fits another claim, or a held-out one the lesson already says), or leaves out a flag or a wrong version, or leaves out a flag; it also sees the examples and flags one that fits another claim |
| `sanity` | `lessons/readers.py` on a third model | Makes sense, wording clear for the band, safe, true, nothing can be taken two ways |

`Complete(done)` is refused (the completion gate) unless all three hold on the author's **current** text; a change makes every reading stale. The result is the last text that passed, stored as a `lesson` artifact with `status: draft` always: a person signs a lesson off. The run also reports the **unchecked claims** (the judge's, and any the author marked), which are what that person has to look at.

The author, the judge and the sanity reader must be three different models (`run_lesson` refuses otherwise). Settings: `lesson_model`, `lesson_judge_model`, `lesson_sanity_model` (same defaults as the story task).

## Running it

```bash
./strata-agent lesson-specs path/to/curriculum --out specs --subject science --band L0.3
./strata-agent lesson specs/*.json --out lessons/ [--max-turns 16 --max-cost 1.0]
```

Each spec is a run; the command prints one line each (status, readings used, unchecked claim ids) and exits 0 only if every lesson was approved. The curriculum files are private text read at run time; nothing from them is committed here.

## Why the judge reads passages, not memory

A model asked "is this true?" answers from what it remembers, and agrees with a plausible overreach. Given the programme's own passages it can say whether the claim is the programme's or wider than it (the hand-checked first lessons found "living things need food and water" wider than the programme's "water"), and it can say honestly when no passage speaks of a claim. Claims in the second case are not failures: they are reported for a person.

## Not built

- The judge sees only the passages the spec carries: the programme's words where a mapped objective gives them, otherwise a reference. A lookup tool that returns the stored curriculum text for a source and section (the private `curricula/` folder) would let it read the section a reference names; it needs the folder's location as a setting.
- A lesson eval for `judge-lesson` in strata-models (candidates compared on real lessons): the role's first pick, Sonnet 5.5, is unmeasured.
- Reader spend does not count toward `--max-cost` (calls are capped by count).
- No calibration of either reader against labelled lessons (the first lessons are checked claim by claim by hand instead).
- Importing a passing lesson into an app's pack is the app's job (Flashtap reads `--out`).
