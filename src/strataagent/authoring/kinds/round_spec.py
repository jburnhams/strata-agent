"""Legacy Round spec kind: a Flashtap kind of round written as a TOML spec file (`src/flashtap/specs/<mode>.toml`).

Superseded by `round_template` (universal DB-backed `RoundTemplate` JSON authoring in `round_template.py`); kept
registered so existing stored `round_spec` authoring runs remain readable and replayable.

The artifact is the TOML text. The author edits it by exact replacement. The code check is Flashtap's own sweep
(`flashtap kinds check --spec`). The readers are the round review (a kit made from the candidate, screenshots from a
throwaway server that draws the candidate, the round-review agent on Haiku) and a sanity reading of the wording for
children. Adopting a result is a person's: a pull request in Flashtap that adds the file, bumps the template version and
re-records the parity hashes. A spec can use only the pools and boards Flashtap has; a brief that needs another is code."""

import contextlib
import json
import os
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Generator, Mapping
from pathlib import Path
from typing import Any, cast

from strataagent import clients, settings
from strataagent.authoring.diagnostics import complaints_of
from strataagent.authoring.kind import REPORT_FAULTS, Kind, Reader, Source, Verdict, earlier_note, no_hiding, register
from strataagent.authoring.kinds.round_template import throwaway_env
<<<<<<< HEAD
from strataagent.flashtap_rounds import WHAT_A_ROUND_MAY_ASK
=======
from strataagent.tap_only import WRITER
>>>>>>> origin/main

SWEEP_SEEDS = 300
SYSTEM_PROMPT = (
    """You write one kind of round for a learning game for children of about 4 to 7 in England, as a spec file
(TOML), and you keep improving it until the checks agree it is done. You do not grade your own work: `check`, `review` and
`sanity` do, and `Complete` refuses until each has passed on the exact text you have now.

"""
    + WHAT_A_ROUND_MAY_ASK
    + """
A brief that can only be met by breaking this is blocked: say so and write nothing around it.

A spec holds: mode, shape ("pick_picture"), pool (where the answer and the wrong tiles come from), prompt (printed), show (the
big picture), say (said aloud; empty says the prompt), success and wrong (the lines a tap says), distractor (the rule that
chose the wrong tiles, for pools that take one), read_aloud, say_on_hover, lead. A text may name fields: {word} {picture} {a}
{label} {colour} {COLOUR} {letter} {answer_word} {answer_label} and the pool's own fields; `wrong` may name {mate_word} in a pool
whose wrong tiles have a mate. Your brief names the kind (mode) and what to change. The pools and the board are fixed: if the
brief needs another, call `Complete` with status 'blocked' and say what is missing.

How to work, with few turns: first `Read` the sources the brief names (what the kind's skill is, what the programmes say of
it, the words it may draw); a line or a word is right or wrong against them, not against taste.
1. `write` the whole file, or `edit` an existing one (exact replacements, each `before` found once).
2. `check` runs Flashtap's sweep of hundreds of rounds at every step and lists what is malformed; fix every problem.
3. When `check` is clean, call `review` (a model plays the rounds as a learner, tries each, sees the screenshots and
   reports faults) and `sanity` (the wording for children), together in one turn. Read what they list; each finding is yours to
   cure, then check and review and sanity again.
   `sanity` reads the template wording, so a slip that only some words cause (a plural noun) cannot be cured by an edit: do not
   chase it. If the same finding comes back after two honest tries, stop editing and say so in `Complete`.
What cures the usual findings (an edit of the spec, never the pool):
- "the big picture above the tiles gives the answer away" or "picture-to-picture matching": set `show = ""` (an empty `show` draws no big picture).
- "wrong-tap feedback names the tile the learner tapped" or teaches by elimination: write `wrong` without {label} or {a}, for example "Not quite. Listen again and have another look."
- A plural or article slip that only some words cause, a loose picture label, a close distractor: not curable here; do not chase it.
A reader's finding is yours to try to cure with an edit before you give up: `Complete` with status 'blocked' or 'failed' is refused before three versions have been tried.
4. Call `Complete` with status 'done' only when all passed on the current text; account for every criterion."""
<<<<<<< HEAD
=======
    + f"\n\n{WRITER}"
>>>>>>> origin/main
)

CRITERIA = [
    "Flashtap's sweep finds no malformed round at any step.",
    "The round review passed on the final text: no blocker or major finding.",
    "The sanity reading passed on the final text: the wording is clear, kind and gives nothing away.",
]


def _flashtap_dir() -> Path:
    return Path(settings.authoring_flashtap_dir())


def _flashtap(*args: str, env: Mapping[str, str] | None = None, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    exe = _flashtap_dir() / ".venv" / "bin" / "flashtap"
    if not exe.is_file():
        raise RuntimeError(f"No Flashtap checkout with a venv at {_flashtap_dir()} (setting authoring_flashtap_dir).")
    return subprocess.run(  # noqa: S603 - our own executable, arguments built here
        [str(exe), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env={**os.environ, **(env or {})},
        cwd=_flashtap_dir(),
        check=False,
    )


def _spec_mode(brief: Mapping[str, Any]) -> str:
    return str(brief["mode"])


def shape_problems(artifact: Any) -> list[str]:
    text = cast(dict[str, Any], artifact).get("toml") if isinstance(artifact, dict) else None
    if not isinstance(text, str):
        return ['the artifact is an object {"toml": "<the whole spec file>"}']
    return [] if text.strip() else ["the spec file is empty"]


def canonical(artifact: Any) -> str:
    return str(cast(dict[str, Any], artifact)["toml"])


def apply_patch(_brief: Mapping[str, Any], artifact: Any, patch: dict[str, Any]) -> tuple[Any, list[str]]:
    text = canonical(artifact)
    changes = cast(list[dict[str, Any]], patch.get("changes") or [])
    if not changes:
        return artifact, ["give at least one change"]
    errs: list[str] = []
    for i, c in enumerate(changes, 1):
        before, after = str(c.get("before", "")), str(c.get("after", ""))
        n = text.count(before) if before else 0
        if n != 1:
            errs.append(f"change {i}: `before` must occur exactly once (found {n})")
        else:
            text = text.replace(before, after)
    return ({"toml": text} if not errs else artifact), errs


@contextlib.contextmanager
def _spec_file(brief: Mapping[str, Any], artifact: Any) -> Generator[Path]:
    with tempfile.TemporaryDirectory(prefix="spec-") as d:
        path = Path(d) / f"{_spec_mode(brief)}.toml"
        path.write_text(canonical(artifact), encoding="utf-8")
        yield path


def code_checks(brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    """Flashtap's sweep on the candidate: exit 1 lists the problems as JSON on stdout."""
    with _spec_file(brief, artifact) as path:
        done = _flashtap("kinds", "check", "--spec", str(path), "--seeds", str(SWEEP_SEEDS), timeout=300)
    try:
        got = cast(dict[str, Any], json.loads(done.stdout))
    except ValueError:
        return [("sweep", (done.stderr or done.stdout or "no answer").strip()[-300:])]
    out = [("sweep", str(p)) for p in cast(list[str], got.get("problems") or [])]
    if got.get("mode") and got["mode"] != _spec_mode(brief):
        out.append(("mode", f"the spec is for {got['mode']}, the brief asks for {_spec_mode(brief)}"))
    return out


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextlib.contextmanager
def _server(spec: Path, home: Path) -> Generator[str]:
    """A throwaway Flashtap server with its own home that draws the candidate spec's rounds."""
    port = _free_port()
    exe = _flashtap_dir() / ".venv" / "bin" / "flashtap"
    env = {**throwaway_env(home), "FLASHTAP_SPEC_FILES": str(spec)}
    proc = subprocess.Popen(  # noqa: S603 - our own executable
        [str(exe), "serve", "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        cwd=_flashtap_dir(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            if proc.poll() is not None:
                raise RuntimeError("The throwaway Flashtap server stopped at start.")
            try:
                with urllib.request.urlopen(f"{base}/api/health", timeout=2):  # noqa: S310 - local
                    break
            except (urllib.error.URLError, OSError):
                time.sleep(1)
        else:
            raise RuntimeError("The throwaway Flashtap server did not answer in two minutes.")
        yield base
    finally:
        proc.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=15)
        if proc.poll() is None:
            proc.kill()


def make_kit(brief: Mapping[str, Any], artifact: Any, out: Path, *, shots: bool) -> Path:
    """A review kit for the candidate; with `shots` its screenshots too (from a server that draws the candidate)."""
    mode = _spec_mode(brief)
    with _spec_file(brief, artifact) as spec:
        done = _flashtap("kinds", "kit", "--spec", str(spec), "--out", str(out), "--seeds", "2", mode)
        if done.returncode != 0:
            raise RuntimeError("The review kit could not be made: " + (done.stderr or done.stdout).strip()[-300:])
        if shots:
            with _server(spec, out / "home") as base:
                node = subprocess.run(  # noqa: S603
                    ["node", "scripts/review-shots.mjs", base, str(out / mode)],  # noqa: S607
                    capture_output=True,
                    text=True,
                    cwd=_flashtap_dir() / "web",
                    timeout=900,
                    check=False,
                )
            if node.returncode != 0:
                raise RuntimeError("The screenshots could not be made: " + (node.stderr or node.stdout).strip()[-300:])
    return out / mode


def kind_sources(brief: Mapping[str, Any]) -> list[Source]:
    """What a spec may be checked against, as Flashtap chooses it (`flashtap kinds sources`): the kind's dossier (skills
    with the programmes' text, the step ladder) and, for a kind drawing words by category, the table of its words."""
    mode = _spec_mode(brief)
    with tempfile.TemporaryDirectory(prefix="spec-sources-") as d:
        done = _flashtap("kinds", "sources", mode, "--out", d, timeout=300)
        if done.returncode != 0:
            raise RuntimeError("The sources could not be made: " + (done.stderr or done.stdout).strip()[-300:])
        got = json.loads((Path(d) / "sources.json").read_text(encoding="utf-8"))
    return [
        Source(
            name=g["name"],
            why=g["why"],
            text=g["text"],
            media_type=g["media_type"],
            provenance={"repo": "flashtap", "command": f"flashtap kinds sources {mode}"},
        )
        for g in got
    ]


def _source_text(brief: Mapping[str, Any]) -> str:
    src = cast(dict[str, str], brief.get("_sources") or {})
    return "\n\n".join(f"SOURCE {n}:\n{t}" for n, t in src.items())


def review(brief: Mapping[str, Any], artifact: Any, model: str, _approved: Any) -> Verdict:
    """The round review of the candidate on a model that is not the author (a nested agent run, minutes)."""
    from strataagent import db
    from strataagent.roundreview import harness as rr
    from strataagent.roundreview.kit import author_brief_note

    with tempfile.TemporaryDirectory(prefix="spec-kit-") as d, db.session() as s:
        kit = make_kit(brief, artifact, Path(d), shots=True)
        res = rr.run_round_review(
            s,
            kit,
            model=model,
            solver_model=settings.round_spec_review_solver_model(),
            extra_notes=[
                *([author_brief_note(str(brief["request"]))] if brief.get("request") else []),
                *([earlier] if (earlier := earlier_note(brief)) else []),
                *(
                    f"Source `{n}` (what the kind may draw): {t}"
                    for n, t in cast(dict[str, str], brief.get("_sources") or {}).items()
                ),
            ],
        )
    findings = [f.model_dump() for f in res.findings]
    return {
        "completed": bool(res.summary),
        "summary": res.summary,
        "findings": findings,
        "solver_disagreed": res.solver_disagreed,
        "notes": res.notes,
    }


# Findings in these categories come from the pool's words, pictures and the one template every word shares ("Where is the
# scissors?", a loose label, a close distractor), so no edit of the spec can cure them: they are reported to the person who
# adopts the spec, and do not fail the gate.
ADVISORY_CATEGORIES = ("speech", "distractors", "variety", "visual", "words", "other")


def review_passes(v: Verdict) -> tuple[bool, list[str]]:
    findings = cast(list[dict[str, Any]], v.get("findings") or [])
    bad = [
        f"{f['severity']}: {f['title']} ({f['round']}) {f.get('suggestion', '')}".strip()
        for f in findings
        if f.get("severity") in ("blocker", "major") and f.get("category") not in ADVISORY_CATEGORIES
    ]
    if not v.get("completed"):
        why = [str(n) for n in cast(list[Any], v.get("notes") or [])]
        return False, ["the reviewer did not finish, so there is no review", *why, *bad]
    return not bad, bad


SANITY_PROMPT = """You are the last check on a kind of round for a learning game for children aged about 4 to 7 in England. Below
are sample rounds exactly as the game draws them, then what each tap says. Be strict but fair; a trivial style preference is
not a problem. The words the pool draws are fixed by the word table below: check a round's words against it (a word the table
does not hold is a fault), but how a picture is labelled is not yours to fail. The prompt and the lines are templates shared by every word, so a grammar slip that only some words cause
(a plural such as "scissors", "a"/"an") cannot be cured in the spec: mention it in problems but do not fail for it. Answer: wording_clear (every printed and said line is clear and natural for that age; British English),
nothing_given_away (the printed prompt does not hand over the answer; the wrong-tap lines do not mislead), feedback_teaches (a wrong
tap says something true and kind that helps), safe_and_true (nothing frightening; any fact is true), problems (each in a few words),
verdict (pass, review for a real doubt, fail for a clear error). Fail a spec whose wording or rounds break this rule: {rule}
Below, after the spec, are the sources the kind is judged against (what its skill is and what the programmes say of it; the
words it can draw, by level): check the lines and the words against them.
{spec}
{sources}
ROUNDS:
{rounds}"""
SANITY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,  # Anthropic's structured output refuses a schema without it
    "required": ["wording_clear", "nothing_given_away", "feedback_teaches", "safe_and_true", "problems", "verdict"],
    "properties": {
        **{
            k: {"type": "boolean"} for k in ("wording_clear", "nothing_given_away", "feedback_teaches", "safe_and_true")
        },
        "problems": {"type": "array", "items": {"type": "string"}},
        "verdict": {"type": "string", "enum": ["pass", "review", "fail"]},
    },
}


def sanity(brief: Mapping[str, Any], artifact: Any, model: str, _approved: Any) -> Verdict:
    from strata_python.clients import models

    from strataagent.roundreview import kit as kitlib

    with tempfile.TemporaryDirectory(prefix="spec-kit-") as d:
        folder = make_kit(brief, artifact, Path(d), shots=False)
        kit = kitlib.load(folder)
        rounds = "\n\n".join(
            kitlib.render_blind(kit, r, notes=False) + "\n" + kitlib.render_key(r) for r in kit.rounds[:8]
        )
    prompt = SANITY_PROMPT.format(
        rule=WHAT_A_ROUND_MAY_ASK, spec=canonical(artifact), rounds=rounds, sources=_source_text(brief)
    )
    if earlier := earlier_note(brief):
        prompt = f"{prompt}\n\n{earlier}"
    raw: Any
    if clients.over_acp(model):
        raw = clients.ask_json(prompt, model, SANITY_SCHEMA)
    else:
        answer = models.ask(
            prompt,
            "strata-agent",
            role="text",
            model=model,
            priority="low",
            schema=SANITY_SCHEMA,
            max_tokens=3000,  # Haiku spends tokens thinking before it answers
            temperature=0,
        )
        raw = answer.get("json") or answer.get("text")
    if isinstance(raw, str):
        start, end = raw.find("{"), raw.rfind("}")
        raw = json.loads(raw[start : end + 1]) if start >= 0 else None
    if not isinstance(raw, dict) or cast(dict[str, Any], raw).get("verdict") not in ("pass", "review", "fail"):
        raise RuntimeError("the sanity answer holds no verdict")  # the reader's fault, not the author's text
    return cast(dict[str, Any], raw)


def sanity_passes(v: Verdict) -> tuple[bool, list[str]]:
    """The four answers decide: when all hold, the spec's wording passes whatever else the reader doubts (the pool's pictures
    and labels, a plural the template cannot cure); what it doubts is listed for the person adopting the spec."""
    held = all(v.get(k) is True for k in ("wording_clear", "nothing_given_away", "feedback_teaches", "safe_and_true"))
    ok = v.get("verdict") == "pass" or held
    return ok, [str(p)[:200] for p in cast(list[Any], v.get("problems") or [])]


ROUND_SPEC = register(
    Kind(
        name="round_spec",
        system_prompt=SYSTEM_PROMPT
        + no_hiding(
            "Do not empty, shorten or blur a line, or drop a field, only so that a reader has nothing to object to."
        )
        + REPORT_FAULTS,
        report_faults=True,
        criteria=CRITERIA,
        artifact_description='The whole spec file as {"toml": "<text>"}.',
        artifact_schema={
            "type": "object",
            "properties": {"toml": {"type": "string", "description": "The whole spec file."}},
            "required": ["toml"],
        },
        patch_description="Exact replacements in the spec file: changes, each with before (found once) and after.",
        patch_schema={
            "type": "object",
            "properties": {
                "changes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"before": {"type": "string"}, "after": {"type": "string"}},
                        "required": ["before", "after"],
                    },
                }
            },
            "required": ["changes"],
        },
        canonical=canonical,
        default_models=lambda: default_models(),
        min_versions_before_giving_up=3,
        sources=kind_sources,
        shape_problems=shape_problems,
        apply_patch=apply_patch,
        code_checks=code_checks,
        readers=(
            Reader(
                "review",
                "A model plays the candidate's sampled rounds as a learner, tries each, sees the screenshots and reports findings. A blocker or major finding fails it.",
                review,
                review_passes,
                model_key="review",
                max_calls=4,
                sources=("word-table",),
                complaints=complaints_of(review_passes),
            ),
            Reader(
                "sanity",
                "A model checks the wording of sampled rounds for children: clear, nothing given away, feedback that teaches, safe and true.",
                sanity,
                sanity_passes,
                model_key="sanity",
                max_calls=4,
                sources=("kind-dossier", "word-table"),
                complaints=complaints_of(sanity_passes),
            ),
        ),
    )
)


def default_models() -> dict[str, str]:
    return {
        "author": settings.authoring_model(),
        "review": settings.round_spec_review_model(),
        "sanity": settings.round_spec_sanity_model(),
    }
