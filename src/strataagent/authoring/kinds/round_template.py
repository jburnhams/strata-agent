"""The Round template kind: a Flashtap universal `RoundTemplate` JSON draft (Phase 4B).

Supersedes the TOML-only `round_spec` kind (kept registered so historical runs stay readable and replayable) with the
DB-backed `RoundTemplate` contract shared with Flashtap:
- Capabilities discovery: `GET /api/v1/templates/capabilities` or `flashtap templates capabilities --json`
- Fast edit-turn gate: `POST /api/v1/templates/verify` or `flashtap templates verify --file <json> --mode draft --seeds 200 --json`
- Sources: `flashtap kinds sources --template-file <json>` (or `<template_id>` DB fallback)
- Review kit & shots: `flashtap kinds kit --template-file <json>` (or `--template <id>@<version>`) + `flashtap templates save`
  into a throwaway `FLASHTAP_HOME` (never `FLASHTAP_SPEC_FILES`) + `review-shots.mjs` render checks + blind `round-review`
- Draft submission: `POST /api/v1/templates/{id}/versions` (`author="strata-agent"`, `author_run_id`, `review_summary`)

`strata-agent` never imports Flashtap: every interaction goes through HTTP or the Flashtap CLI."""

import contextlib
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Generator, Mapping
from pathlib import Path
from typing import Any, cast

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession
from strata_python.templates import RoundTemplate

from strataagent import artifacts, clients, settings
from strataagent.authoring import templatesearch
from strataagent.authoring.diagnostics import complaints_of
from strataagent.authoring.kind import (
    REPORT_FAULTS,
    Kind,
    Reader,
    ReaderContext,
    RunReader,
    Source,
    ToolBinding,
    Verdict,
    as_child,
    earlier_note,
    register,
)
from strataagent.models import (
    AgentRun,
    Artifact,
    AuthoringCandidate,
    AuthoringChoice,
    AuthoringReading,
    AuthoringRun,
    ProblemReport,
)
from strataagent.roundreview import harness as round_review_harness
from strataagent.tap_only import WRITER
from strataagent.tools import ToolContext, ToolResult, ToolSpec

VERIFY_SEEDS = 200
# The round review, declared as the run it is.
ROUND_REVIEW = RunReader(
    template=round_review_harness.TEMPLATE,
    version=round_review_harness.TEMPLATE_VERSION,
    why="Only a reviewer that plays the sampled rounds blind, sees the screenshots and has a second model solve them finds an ambiguous or wrong round; the code checks cannot.",
    max_cost_usd=2.0,
    max_tokens_in=4_000_000,
)
REVIEW_SEEDS = 2
SUBMISSION_ARTIFACT_KIND = "round_template_submission"
MAX_NOTE_LEN = 300
HTTP_TIMEOUT = 120

SYSTEM_PROMPT = (
    """You write one universal Flashtap round template (`schema_version = 1`) as JSON, and you keep improving it
until the programmatic verifier and both readers agree it is done. You do not grade your own work: `check`, `review` and
`sanity` do, and `Complete` refuses until each has passed on the exact JSON you have now.

First call `Read` / `Grep` on the sources listed in your brief:
- `example`, when present (a new template), is a finished template: read it whole and write yours in the same shape.
- `schema` is the JSON Schema of a whole template: `Grep` it for any field you are unsure of, and after a `schema`
  error from `check`, rather than guessing.
- `find_templates` searches the templates Flashtap already holds; `read_template` shows one. Look for the closest skill
  or kind of question before choosing a generator and writing.
- `pictures`, when present, lists every picture already drawn, by name: `Grep` it rather than guess a name.
- `generators` lists every generator on one line: pick from it, then `Grep` `capabilities` for that ref only.
- `capabilities` holds every registered Python generator (`ref`, `version`, `allowed_mechanics`, `allowed_scoring`,
  `params_schema`, `data_schema`, `extensions_schema`, and `placeholders` when provided), the available `input_sources`, and
  pinned `snapshots`. Never invent a generator ref, mechanic, input source, or placeholder.
- `kind-dossier` and `word-table`, when present, give the template's skills, curriculum text, step ladder, and allowed words.

Generators differ in what they use. A step's `params` are merged over the generator's. A generator whose capability lists
no `placeholders` writes its own prompt from the round and may ignore your wording, and may ignore an aid or a renderer
too. `preview` shows what is really drawn: look before you rely on a setting, and when the generator ignores it, report
that instead of trying variations. When what the brief needs is something the generator draws or cannot do (too
few different rounds, a fixed line, an ignored setting with no other way), call `RequestGeneratorChange` as soon as
`preview` or `check` shows it, then `Complete` with status 'blocked'. Do not spend turns rewording around it.
A kind the dossier marks `held_out` checks a skill in another form on purpose (a yes or no on a robot's claim, say):
do not ask for it to become the form that is practised.
Artwork that does not exist yet is not a reason to block. Name it where a picture goes: `picture:tadpole` for one thing,
`diagram:water-cycle` or `scene:farm-yard` for more, each diagram or scene with a `description` and a list of
`requirements` (what it must show for the round to be fair) under `extensions.assets.<name>`. The draft saves with a
stand-in and goes live only once the artwork is there, so say in your summary what it waits for. This works where a
template names a picture itself; a picture the generator chooses for itself is still a generator change.

How to work, with few turns:
1. `write` the full `RoundTemplate` JSON object (must set `"schema_version": 1` and `"id"` matching the brief), or `edit`
   the canonical JSON text with exact replacements (each `before` occurring once). That text is indented, one key a line:
   edit a short fragment such as one key and its value. A step's `traps` are ids of the curriculum bundle's misconceptions,
   not names of wrong tiles you would like.
2. `check` runs Flashtap's 6-layer programmatic verifier in `draft` mode (200 seeds per step by default) and reports each
   error issue with `stage`, `code`, JSON Pointer `path`, optional `step`/`seed`, `message`, and `hint`. Follow each `path`
   and `hint` to fix every error; warnings are reported to human reviewers and do not block drafts.
3. When `check` is clean, call `review` (builds a DB-backed review kit, captures screenshots and browser render checks from a
   throwaway Flashtap server, and runs blind `round-review`) and `sanity` (checks wording for children aged about 4 to 7 in
   England), together in one turn. Cure every blocking finding and every blocking render-check issue (`zero-size`, `overflow`,
   `overlap`, `console_error`), then re-check and re-read. A finding numbers steps from 0: `L3` is the fourth step. Each reader may be called only a few times: fix every listed
   problem before the next reading.
4. Call `Complete` with status 'done' only when `check`, `review`, and `sanity` all passed on the current JSON; account for
   every criterion. Passing drafts are saved to Flashtap as immutable `draft` revisions for a person to promote to `live` on
   `/kinds` — never assume your draft is live. If the brief requires a generator, mechanic, or input source that `capabilities`
   does not provide, file `RequestGeneratorChange`, or try at least three versions or explain what is missing and call `Complete` with status 'blocked'.

Readers reject the same faults again and again, so clear these before the first reading:
- the answer can be picked without the skill: it is the longest, the only one with a capital, comma or given letter, shares
  a word with the question, or is said aloud before the tap. An aid that speaks the answer (`read_aloud`, `say_on_hover`)
  is itself the fault, so turning it off on that step is a fix, not hiding a problem;
- a wrong tile is also arguably right, or a rule in a hint is stated as absolute when it has exceptions;
- later steps do not climb: nothing new is asked, and they take no aid away, add no tiles or decoys and use no harder
  words (if the brief says never to remove an aid, climb the other ways);
- the wrong-tap line does not say what is wrong with the tile tapped, or the line does not suit that step's question.

Learned from earlier drafts:
- Choose the generator by what it can ask, not by its name (in `capabilities`, a ref's `params_schema` is printed before
  its ref line). If the skill asks to count, say, build, draw, place or order, or needs a sound, number range or method,
  check early that a generator's answer can do that; if none can, file `RequestGeneratorChange` and block, or narrow only
  as far as the brief allows. Do not swap to a generator that asks something else.
- Wrong tiles must not be ruled out by length, a letter or a word match: vary longer and shorter, give a spelling or sound
  step wrong tiles with the same letters saying a different sound and the same number of syllables, and do not print in the
  question the word or letters that pick the answer. With only two tiles, check the premise of one does not name the other's
  place. `check` does not find these: look for them yourself.
- Ages 4 to 7: words a learner knows when heard, plain short tiles, no grammar terms such as "root word", a picture on every
  tile where one fits, the answer in varied positions and each wrong tile its own hint. Test every rule you state against
  the words used; no absolute rule that is false for one of them. One spelling feature per step, with words that break a
  "always write this" habit. A spelling rule with a choice (double a letter or not) needs the other case in every step.
- A build step offers a real choice each time, with no non-word decoys, and hints true of every word in the step.
- If `read_aloud` speaks the tiles and the skill is reading them, turn it off from the first step, not partway.
- `strata.maths` steps with fixed rows give the same round on every seed: give each step a pool of three or more.
- Wording: use only the placeholders the capability declares, and do not override a line the generator writes per tapped
  tile with one that names no tile. A replaced line must be true in every round. Before saying wording is ignored, fill the
  field and look at `preview`. For a dictation spelling, show the picture, say the word (or "more than one ..." for a
  plural) and say so in your summary.
- A dossier's `unaided` step is one with `read_aloud` and `say_on_hover` both off; `heard` is one that hides the shown cue.
- The readers may each be called only a few times, so check every step for all of the above before the first reading.

Never get a pass by hiding a problem. Do not remove or water down wording, a step, an aid, a choice, a trap or a level of
difficulty only to silence a finding, and do not swap a line that names what was tapped for a vaguer one. A person must be
able to see what is wrong. When a finding comes from generator code, drawing or content that a template cannot change,
leave that part as it was, fix what the template can, and call `Complete` with status 'blocked', listing every stuck
problem with the rounds that show it."""
    + f"\n\n{WRITER}"
)

CRITERIA = [
    "Flashtap's programmatic verifier (`draft` mode) reports zero error issues on the final JSON.",
    "The round review passed on the final JSON: no blocking non-advisory finding and no blocking render-check defect.",
    "The sanity reading passed on the final JSON: the wording is clear, kind, true, and gives nothing away.",
]

# Subjective or upstream-content findings that cannot always be fixed inside one template draft. Programmatic browser
# render-check defects (`render_issues` from `review-shots.mjs`) are gated separately and fail `review_passes`.
ADVISORY_CATEGORIES = ("speech", "distractors", "variety", "visual", "words", "other")
BLOCKING_RENDER_SEVERITIES = frozenset({"error", "blocker", "major"})


def _flashtap_dir() -> Path:
    return Path(settings.authoring_flashtap_dir())


def _flashtap_exe() -> Path:
    return _flashtap_dir() / ".venv" / "bin" / "flashtap"


def _flashtap_url(brief: Mapping[str, Any]) -> str | None:
    if "_flashtap_url" in brief:
        raw = brief["_flashtap_url"]
    else:
        raw = brief.get("flashtap_url") or os.environ.get("FLASHTAP_URL")
    if not raw:
        return None
    url = str(raw).strip().rstrip("/")
    return url or None


def prepare_session(sess: Any, _ctx: Any) -> None:
    """Pin the effective Flashtap endpoint (or empty string when intentionally unconfigured) into `sess.brief`."""
    if "_flashtap_url" not in sess.brief:
        sess.brief["_flashtap_url"] = _flashtap_url(sess.brief) or ""


def parse_revision_selector(raw: Any) -> str | int | None:
    """Normalize a template revision selector (`live`, `latest`, or positive integer version)."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, bool):
        raise ValueError("`base_version` must be 'live', 'latest', or a positive integer version.")
    if isinstance(raw, int):
        if raw < 1:
            raise ValueError("`base_version` must be at least 1.")
        return raw
    text = str(raw).strip().lower()
    if text in ("live", "latest"):
        return text
    if text.isdigit() and int(text) >= 1:
        return int(text)
    raise ValueError(f"`base_version` must be 'live', 'latest', or a positive integer version, not {raw!r}.")


def _pick_version_entry(
    base_url: str, template_id: str, detail: Mapping[str, Any], selector: str | int | None
) -> tuple[dict[str, Any], str]:
    live_obj = detail.get("live")
    latest_obj = detail.get("latest")
    if selector == "live":
        if not isinstance(live_obj, Mapping):
            raise ValueError(f"Template {template_id!r} has no live version to fetch.")
        return dict(cast(Mapping[str, Any], live_obj)), "live"
    if selector == "latest":
        if not isinstance(latest_obj, Mapping):
            raise ValueError(f"Template {template_id!r} has no latest version to fetch.")
        return dict(cast(Mapping[str, Any], latest_obj)), "latest"
    if isinstance(selector, int):
        for candidate in (live_obj, latest_obj):
            if isinstance(candidate, Mapping):
                cand_map = cast(Mapping[str, Any], candidate)
                if cand_map.get("version") == selector:
                    return dict(cand_map), f"version:{selector}"
        status, versions = _http_json(
            "GET",
            f"{base_url}/api/v1/templates/{template_id}/versions",
            accept_statuses=frozenset({404}),
        )
        if status == 404 or not isinstance(versions, list):
            raise ValueError(f"Template {template_id!r} version {selector} was not found.")
        for item in cast(list[Any], versions):
            if isinstance(item, Mapping):
                item_map = cast(Mapping[str, Any], item)
                if item_map.get("version") == selector:
                    return dict(item_map), f"version:{selector}"
        raise ValueError(f"Template {template_id!r} version {selector} was not found.")
    if isinstance(live_obj, Mapping):
        return dict(cast(Mapping[str, Any], live_obj)), "live"
    if isinstance(latest_obj, Mapping):
        return dict(cast(Mapping[str, Any], latest_obj)), "latest"
    raise ValueError(f"Template {template_id!r} returned no revision in Flashtap.")


def fetch_template_revision(
    base_url: str,
    template_id: str,
    *,
    selector: str | int | None = None,
    allow_missing: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """Fetch a starting `RoundTemplate` spec and provenance from `GET /api/v1/templates/{id}`."""
    base = base_url.rstrip("/")
    parsed = parse_revision_selector(selector)
    url = f"{base}/api/v1/templates/{template_id}"
    status, detail = _http_json("GET", url, accept_statuses=frozenset({404}) if allow_missing else frozenset())
    if status == 404:
        return None
    if not isinstance(detail, Mapping):
        raise RuntimeError(f"Flashtap returned a non-object template detail for {template_id!r}.")
    detail_map = cast(Mapping[str, Any], detail)
    ver_obj, resolved_selector = _pick_version_entry(base, template_id, detail_map, parsed)
    raw_spec = ver_obj.get("spec")
    if not isinstance(raw_spec, Mapping) or not raw_spec:
        raise RuntimeError(f"Flashtap template {template_id!r} version {ver_obj.get('version')} has no spec.")
    provenance: dict[str, Any] = {
        "template_id": template_id,
        "selector": resolved_selector,
        "version": ver_obj.get("version"),
        "content_hash": str(ver_obj.get("content_hash") or ""),
        "status": detail_map.get("status"),
        "author": ver_obj.get("author"),
        "author_run_id": ver_obj.get("author_run_id"),
        "review_summary": ver_obj.get("review_summary"),
        "source_url": url,
    }
    return dict(cast(Mapping[str, Any], raw_spec)), provenance


def prepare_brief(brief: dict[str, Any]) -> dict[str, Any]:
    """Pull `base_template` directly from Flashtap when `flashtap_url` is set and no local `base_template` is given."""
    base = _flashtap_url(brief)
    if base is None or isinstance(brief.get("base_template"), Mapping):
        return brief
    raw_selector = brief["base_version"] if "base_version" in brief else brief.get("version")
    selector = parse_revision_selector(raw_selector)
    fetched = fetch_template_revision(base, _template_id(brief), selector=selector, allow_missing=selector is None)
    if fetched is None:
        return brief
    spec, provenance = fetched
    return {**brief, "base_template": spec, "starting_revision": provenance}


def _template_id(brief: Mapping[str, Any]) -> str:
    raw = brief.get("template_id") if "template_id" in brief else brief.get("mode")
    tid = str(raw or "").strip()
    if not tid:
        raise ValueError("the brief must name `template_id` (or legacy `mode`).")
    return tid


def _verify_seeds(brief: Mapping[str, Any]) -> int:
    raw = brief.get("verify_seeds")
    if raw is None:
        return VERIFY_SEEDS
    seeds = int(raw)
    if seeds < 1:
        raise ValueError("`verify_seeds` must be at least 1.")
    return seeds


def _review_seeds(brief: Mapping[str, Any]) -> int:
    raw = brief.get("review_seeds")
    if raw is None:
        return REVIEW_SEEDS
    seeds = int(raw)
    if seeds < 1:
        raise ValueError("`review_seeds` must be at least 1.")
    return seeds


def flashtap_cli(
    *args: str, env: Mapping[str, str] | None = None, timeout: int = 600
) -> subprocess.CompletedProcess[str]:
    exe = _flashtap_exe()
    if not exe.is_file():
        raise RuntimeError(f"No Flashtap checkout with a venv at {_flashtap_dir()} (setting authoring_flashtap_dir).")
    return subprocess.run(  # noqa: S603 - our own executable, arguments built here
        [str(exe), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=os.environ.copy() if env is None else dict(env),
        cwd=_flashtap_dir(),
        check=False,
    )


RESTART_WAITS = (2, 5, 10, 20, 30)


def _answer(req: urllib.request.Request, timeout: int) -> tuple[int, str]:
    """The status and body of `req`, waiting out a Flashtap that is restarting."""
    for wait in (*RESTART_WAITS, None):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - configured Flashtap API
                return int(resp.status), resp.read().decode("utf-8")
        except urllib.error.URLError as exc:
            # Refused means nothing was sent: a deploy restarts Flashtap, which takes some seconds.
            if wait is None or not isinstance(exc.reason, ConnectionRefusedError):
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


def _http_json(
    method: str,
    url: str,
    payload: Mapping[str, Any] | None = None,
    *,
    timeout: int = HTTP_TIMEOUT,
    accept_statuses: frozenset[int] = frozenset(),
) -> tuple[int, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)  # noqa: S310 - configured Flashtap API
    try:
        status, body = _answer(req, timeout)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        status = int(exc.code)
        if status not in accept_statuses:
            detail = _extract_error_detail(body)
            raise RuntimeError(f"Flashtap HTTP {status} for {method} {url}: {detail}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise RuntimeError(f"Could not reach Flashtap at {url}: {exc}") from exc
    try:
        return status, json.loads(body)
    except ValueError as exc:
        raise RuntimeError(f"Flashtap returned non-JSON for {method} {url}: {body[-300:]}") from exc


def _extract_error_detail(body: str) -> str:
    try:
        parsed = json.loads(body)
    except ValueError:
        return body.strip()[-300:] or "empty error body"
    if isinstance(parsed, dict):
        d = cast(dict[str, Any], parsed)
        if d.get("detail"):
            return str(d["detail"])[:300]
        if d.get("issues"):
            first = cast(list[dict[str, Any]], d["issues"])[0]
            return f"{first.get('code', 'ERROR')} {first.get('path', '')}: {first.get('message', '')}".strip()[:300]
    return body.strip()[-300:]


def shape_problems(artifact: Any) -> list[str]:
    if not isinstance(artifact, dict) or not artifact:
        return ["the artifact is a non-empty RoundTemplate JSON object"]
    d = cast(dict[str, Any], artifact)
    errs: list[str] = []
    if "schema_version" in d and d["schema_version"] != 1:
        errs.append("`schema_version` must be 1")
    if "id" in d and (not isinstance(d["id"], str) or not d["id"].strip()):
        errs.append("`id` must be a non-empty string")
    return errs


def canonical(artifact: Any) -> str:
    return json.dumps(artifact, indent=2, sort_keys=True, ensure_ascii=False)


_JSON_TOKEN = re.compile(r'"(?:[^"\\]|\\.)*"|[{}\[\]:,]|[^\s"{}\[\]:,]+')


def _found(text: str, before: str) -> list[tuple[int, int]]:
    """Where `before` stands in `text`: exactly, else with any spacing between its JSON tokens. The canonical text puts
    one key a line, and authors quote it compactly."""
    if not before:
        return []
    # A fragment that stops inside a number would leave its other digits behind: `2` is not found in `25`.
    lead = r"(?<![\d.])" if before[0].isdigit() else ""
    tail = r"(?![\d.])" if before[-1].isdigit() else ""
    exact = [m.span() for m in re.finditer(lead + re.escape(before) + tail, text)]
    if exact:
        return exact
    tokens = _JSON_TOKEN.findall(before)
    if not tokens:
        return []
    # A quote left over means the fragment cuts a string in two: there is nothing safe to match loosely.
    if _JSON_TOKEN.sub("", before).strip():
        return []
    return [m.span() for m in re.finditer(lead + r"\s*".join(map(re.escape, tokens)) + tail, text)]


def _near(text: str, before: str) -> str:
    """The lines of `text` around what `before` was after, so that the next edit can quote them."""
    lines = text.splitlines()
    # The longest quoted string that the template holds says most about where the author was aiming.
    held = sorted((t for t in _JSON_TOKEN.findall(before) if t.startswith('"') and t in text), key=len, reverse=True)
    hits = [i for i, line in enumerate(lines) if held and held[0] in line][:3]
    if not hits:
        return "none of its strings are in the template: read the text the last write returned"
    return " ... ".join("\n" + "\n".join(lines[max(0, i - 2) : i + 3]) for i in hits)


def apply_patch(_brief: Mapping[str, Any], artifact: Any, patch: dict[str, Any]) -> tuple[Any, list[str]]:
    text = canonical(artifact)
    changes = cast(list[dict[str, Any]], patch.get("changes") or [])
    if not changes:
        return artifact, ["give at least one change"]
    errs: list[str] = []
    held_text = text  # what the author holds: a refused batch changes nothing, so hints quote this
    for i, c in enumerate(changes, 1):
        before, after = str(c.get("before", "")), str(c.get("after", ""))
        spans = _found(text, before)
        if len(spans) != 1:
            why = "Add a neighbouring line so that it is unique. " if spans else ""
            errs.append(
                f"change {i}: `before` must occur exactly once in the template JSON (found {len(spans)}). {why}"
                f"Keys are sorted, one a line. Closest text: {_near(held_text, before)}"
            )
        else:
            start, end = spans[0]
            text = text[:start] + after + text[end:]
    if errs:
        return artifact, errs
    try:
        out: Any = json.loads(text)
    except json.JSONDecodeError as exc:
        return artifact, [f"the edit leaves the template as invalid JSON: {exc}"]
    if not isinstance(out, dict):
        return artifact, ["the edit leaves the template as something other than a JSON object"]
    return cast(dict[str, Any], out), []


@contextlib.contextmanager
def _template_file(brief: Mapping[str, Any], artifact: Any) -> Generator[Path]:
    tid = _template_id(brief)
    with tempfile.TemporaryDirectory(prefix="template-") as d:
        path = Path(d) / f"{tid}.json"
        path.write_text(canonical(artifact), encoding="utf-8")
        yield path


def load_capabilities(brief: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Discover Flashtap's registered generators, input sources, and pinned snapshots via HTTP or CLI."""
    base = _flashtap_url(brief)
    if base is not None:
        _, got = _http_json("GET", f"{base}/api/v1/templates/capabilities")
        provenance = {"repo": "flashtap", "url": f"{base}/api/v1/templates/capabilities"}
    else:
        done = flashtap_cli("templates", "capabilities", "--json", timeout=120)
        if done.returncode != 0:
            raise RuntimeError(
                "Could not read Flashtap template capabilities: " + (done.stderr or done.stdout).strip()[-300:]
            )
        try:
            got = json.loads(done.stdout)
        except ValueError as exc:
            raise RuntimeError("Flashtap capabilities returned invalid JSON.") from exc
        provenance = {"repo": "flashtap", "command": "flashtap templates capabilities --json"}
    if not isinstance(got, dict) or not isinstance(cast(dict[str, Any], got).get("generators"), list):
        raise RuntimeError("Flashtap capabilities must be a JSON object with a `generators` list.")
    return cast(dict[str, Any], got), provenance


def _capabilities_summary(caps: Mapping[str, Any]) -> str:
    gens = cast(list[dict[str, Any]], caps.get("generators") or [])
    refs = ", ".join(f"{g.get('ref')}@{g.get('version')}" for g in gens[:8])
    if len(gens) > 8:
        refs += f", ... (+{len(gens) - 8} more)"
    inputs = cast(list[Any], caps.get("input_sources") or [])
    snaps = cast(dict[str, Any], caps.get("snapshots") or {})
    return (
        f"{len(gens)} registered generator(s) [{refs}], {len(inputs)} input source(s), "
        f"{len(snaps)} pinned snapshot(s): schemas, allowed_mechanics, allowed_scoring, placeholders, and input_sources."
    )


def _generator_index(caps: Mapping[str, Any]) -> str:
    """One line per generator: the full capabilities run to tens of thousands of lines."""
    lines: list[str] = []
    for gen in cast(list[dict[str, Any]], caps.get("generators") or []):
        schema = cast(dict[str, Any], gen.get("params_schema") or {})
        params = ", ".join(cast(dict[str, Any], schema.get("properties") or {}))
        lines.append(
            f"{gen.get('ref')}@{gen.get('version')} | {' '.join(gen.get('allowed_mechanics') or [])} | "
            f"{' '.join(gen.get('allowed_scoring') or [])} | params: {params}"
        )
    return "\n".join(lines)


def _example_template(brief: Mapping[str, Any]) -> Source | None:
    """A template Flashtap has published, so that a new one starts from the right shape instead of guessing it."""
    base = _flashtap_url(brief)
    if base is None:
        return None
    try:
        _, listed = _http_json("GET", f"{base}/api/v1/templates")
        for row in cast(list[dict[str, Any]], listed):
            if row.get("status") != "live":
                continue
            url = f"{base}/api/v1/templates/{urllib.parse.quote(str(row['id']), safe='')}"
            spec = cast(dict[str, Any], _http_json("GET", url)[1])["live"]["spec"]
            if cast(dict[str, Any], spec["mechanics"]).get("interaction") != "select_one":
                continue
            return Source(
                name="example",
                why=f"A complete, live template (`{row['id']}`): copy its shape, not its content.",
                text=json.dumps(spec, indent=2, ensure_ascii=False),
                media_type="application/json",
                provenance={"repo": "flashtap", "url": url},
            )
    except (RuntimeError, KeyError, TypeError):
        return None  # an author can still work without it
    return None


def _picture_names(brief: Mapping[str, Any]) -> Source | None:
    """The pictures Flashtap holds, so that an author looks a name up instead of guessing at it."""
    base = _flashtap_url(brief)
    if base is None:
        return None
    url = f"{base}/api/v1/templates/pictures"
    try:
        names = cast(list[str], cast(dict[str, Any], _http_json("GET", url)[1])["pictures"])
    except (RuntimeError, KeyError, TypeError):
        return None  # an author can still work without it
    return Source(
        name="pictures",
        why="Every picture that is already drawn, one name a line: `Grep` it before naming one.",
        text="\n".join(names),
        media_type="text/plain",
        provenance={"repo": "flashtap", "url": url},
    )


def _skill_sources(brief: Mapping[str, Any], folder: str) -> list[Source]:
    """The dossier of the brief's `skills` (curriculum skill ids, or `{"id": ...}` records): without it an author of a new
    template has no curriculum text and no misconception ids, and reviews report the invented ones."""
    given = brief.get("skills")
    raw = cast(list[Any], given) if isinstance(given, list) else [given]
    ids = [str(cast(dict[str, Any], x).get("id") or "") if isinstance(x, dict) else str(x or "") for x in raw]
    ids = [i for i in ids if i]
    if not ids:
        return []
    args = [a for i in ids for a in ("--skill", i)]
    done = flashtap_cli("kinds", "sources", *args, "--out", folder, timeout=300)
    if done.returncode != 0:
        raise RuntimeError("The skills' sources could not be made: " + (done.stderr or done.stdout).strip()[-300:])
    written = Path(folder) / "sources.json"
    if not written.is_file():
        raise RuntimeError("The skills' sources could not be made: flashtap wrote no sources.json.")
    got = cast(list[dict[str, Any]], json.loads(written.read_text(encoding="utf-8")))
    return [
        Source(
            name=str(g["name"]),
            why=str(g["why"]),
            text=str(g["text"]),
            media_type=str(g["media_type"]),
            provenance={"repo": "flashtap", "command": f"flashtap kinds sources {' '.join(args)}"},
        )
        for g in got
    ]


def kind_sources(brief: Mapping[str, Any]) -> list[Source]:
    """Return discovered `capabilities` plus template sources (`--template-file` or DB fallback)."""
    caps, prov = load_capabilities(brief)
    sources = [
        Source(
            name="generators",
            why="One line per generator (ref, mechanics, scoring, param names): choose here, then `Grep` capabilities.",
            text=_generator_index(caps),
            media_type="text/plain",
            provenance=prov,
        ),
        Source(
            name="capabilities",
            why=_capabilities_summary(caps),
            text=json.dumps(caps, indent=2, sort_keys=True, ensure_ascii=False),
            media_type="application/json",
            provenance=prov,
        ),
    ]
    sources.append(
        Source(
            name="schema",
            why="The JSON Schema of a whole template: every field, which are required and what each accepts.",
            text=json.dumps(RoundTemplate.model_json_schema(), indent=1),
            media_type="application/json",
            provenance={"package": "strata-python"},
        )
    )
    sources.extend(filter(None, [_picture_names(brief)]))
    tid = _template_id(brief)
    base_template = brief.get("base_template")
    if _flashtap_url(brief) is not None and not _flashtap_exe().is_file():
        return sources
    with tempfile.TemporaryDirectory(prefix="template-sources-") as d:
        if isinstance(base_template, Mapping):
            path = Path(d) / f"{tid}.json"
            path.write_text(canonical(dict(cast(Mapping[str, Any], base_template))), encoding="utf-8")
            cmd = ("kinds", "sources", "--template-file", str(path), "--out", d)
            done = flashtap_cli(*cmd, timeout=300)
            if done.returncode != 0:
                raise RuntimeError(
                    "The template sources could not be made: " + (done.stderr or done.stdout).strip()[-300:]
                )
            src_cmd = f"flashtap kinds sources --template-file {tid}.json"
        else:
            cmd = ("kinds", "sources", tid, "--out", d)
            done = flashtap_cli(*cmd, timeout=300)
            if done.returncode != 0:
                # A brand-new template id may not exist in Flashtap's DB yet: give it what the curriculum says of its
                # skills, and a finished template to start from.
                return [*sources, *_skill_sources(brief, d), *filter(None, [_example_template(brief)])]
            src_cmd = f"flashtap kinds sources {tid}"
        sources_file = Path(d) / "sources.json"
        if not sources_file.is_file():
            return sources
        got = cast(list[dict[str, Any]], json.loads(sources_file.read_text(encoding="utf-8")))
    for g in got:
        sources.append(
            Source(
                name=str(g["name"]),
                why=str(g["why"]),
                text=str(g["text"]),
                media_type=str(g["media_type"]),
                provenance={"repo": "flashtap", "command": src_cmd},
            )
        )
    return sources


def verify_template(brief: Mapping[str, Any], artifact: Any, *, mode: str = "draft") -> dict[str, Any]:
    """Run Flashtap's 6-layer verifier via HTTP (`POST /api/v1/templates/verify`) or CLI."""
    seeds = _verify_seeds(brief)
    base = _flashtap_url(brief)
    if base is not None:
        status, got = _http_json(
            "POST",
            f"{base}/api/v1/templates/verify",
            {"spec": artifact, "mode": mode, "seeds": seeds},
            accept_statuses=frozenset({400}),
        )
        if not isinstance(got, dict):
            return {"_raw_error": "Flashtap verify returned a non-object JSON payload."}
        report = cast(dict[str, Any], got)
        if status >= 400 and (not isinstance(report.get("ok"), bool) or not isinstance(report.get("issues"), list)):
            return {"_raw_error": f"Flashtap HTTP {status}: {_extract_error_detail(json.dumps(report))}"}
        return report
    with _template_file(brief, artifact) as path:
        done = flashtap_cli(
            "templates", "verify", "--file", str(path), "--mode", mode, "--seeds", str(seeds), "--json", timeout=300
        )
    try:
        got = json.loads(done.stdout)
    except ValueError:
        return {"_raw_error": (done.stderr or done.stdout or "no answer").strip()[-300:]}
    if not isinstance(got, dict):
        return {"_raw_error": "verification returned a non-object JSON payload"}
    return cast(dict[str, Any], got)


def format_issue(issue: Mapping[str, Any]) -> tuple[str, str]:
    stage = str(issue.get("stage") or "verify")
    code = str(issue.get("code") or "ERROR")
    path = str(issue.get("path") or "/")
    loc: list[str] = []
    if issue.get("step") is not None:
        loc.append(f"step={issue['step']}")
    if issue.get("seed") is not None:
        loc.append(f"seed={issue['seed']}")
    prefix = f"{path} ({', '.join(loc)})" if loc else path
    msg = str(issue.get("message") or "").strip()
    hint = str(issue.get("hint") or "").strip()
    text = f"{prefix}: {msg}" if msg else prefix
    if hint:
        text += f" Hint: {hint}"
    return f"{stage}:{code}", text


def format_verification_issues(report: Mapping[str, Any], *, expected_id: str) -> list[tuple[str, str]]:
    """Turn a `VerificationReport` dict into blocking `(where, message)` tuples for `code_checks`."""
    if "_raw_error" in report:
        return [("verify", str(report["_raw_error"]))]
    if not isinstance(report.get("ok"), bool) or not isinstance(report.get("issues"), list):
        return [("verify", f"malformed verification report: {_extract_error_detail(json.dumps(dict(report)))}")]
    out: list[tuple[str, str]] = []
    for raw_issue in cast(list[Any], report["issues"]):
        if not isinstance(raw_issue, Mapping):
            continue
        issue = cast(Mapping[str, Any], raw_issue)
        severity = str(issue.get("severity") or "error")
        if severity != "error":
            continue  # warnings are surfaced to human reviewers without blocking drafts
        out.append(format_issue(issue))
    got_id = report.get("template_id")
    if got_id and str(got_id) != expected_id:
        out.append(("id", f"the template is for {got_id!r}, the brief asks for {expected_id!r}"))
    if report["ok"] is not True and not out:
        out.append(("verify", "verification reported ok=false without error issues"))
    return out


def code_checks(brief: Mapping[str, Any], artifact: Any) -> list[tuple[str, str]]:
    """Fast edit-turn verification gate using Flashtap's 6-layer verifier (`draft` mode, 200 seeds/step)."""
    tid = _template_id(brief)
    report = verify_template(brief, artifact, mode="draft")
    out = format_verification_issues(report, expected_id=tid)
    if isinstance(artifact, Mapping):
        art_id = cast(Mapping[str, Any], artifact).get("id")
        if isinstance(art_id, str) and art_id and art_id != tid and not any(w == "id" for w, _ in out):
            out.append(("id", f"the template is for {art_id!r}, the brief asks for {tid!r}"))
    return out


def check_summary(brief: Mapping[str, Any], artifact: Any) -> dict[str, Any]:
    """The verifier's run as numbers: a clean draft otherwise showed nothing at all, as if nothing had been checked."""
    report = verify_template(brief, artifact, mode="draft")
    if "_raw_error" in report:
        return {}
    severities = [
        str(cast(dict[str, Any], i).get("severity") or "error")
        for i in cast(list[Any], report.get("issues") or [])
        if isinstance(i, dict)
    ]
    return {
        "errors": severities.count("error"),
        "warnings": severities.count("warning"),
        "seeds_per_step": _verify_seeds(brief),
    }


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def throwaway_env(home: Path, *, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment for a Flashtap process that must only touch `home`.

    Our service and CLI carry `STRATA_DB_LIVE` and friends for our own records; Flashtap reads the same names, so passing
    them on made the "throwaway" save and screenshot server write template versions into the live Flashtap database.
    """
    env = {
        k: v
        for k, v in (os.environ if environ is None else environ).items()
        if not (k.startswith("STRATA_DB_") or k == "FLASHTAP_DATABASE_URL" or k == "FLASHTAP_SPEC_FILES")
    }
    env["FLASHTAP_HOME"] = str(home)
    return env


def _point_kit_at_version(kit_dir: Path, version: int) -> None:
    """Make the kit's page URLs ask for the version the throwaway database holds, not the one in the source database."""
    kit_file = kit_dir / "kit.json"
    if not kit_file.is_file():
        return
    doc = json.loads(kit_file.read_text(encoding="utf-8"))
    for entry in cast(list[Any], cast(dict[str, Any], doc).get("rounds") or []):
        if not isinstance(entry, dict):
            continue
        row = cast(dict[str, Any], entry)
        if isinstance(row.get("url"), str):
            row["url"] = re.sub(r"([?&]version=)\d+", rf"\g<1>{version}", cast(str, row["url"]))
    kit_file.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def _save_to_throwaway_home(
    template_file: Path, home: Path, *, author_run_id: str | None = None, note: str | None = None
) -> int | None:
    """Load a draft template JSON into a throwaway `FLASHTAP_HOME` without `FLASHTAP_SPEC_FILES`."""
    home.mkdir(parents=True, exist_ok=True)
    cmd = ["templates", "save", "--file", str(template_file), "--author", "strata-agent"]
    if author_run_id:
        cmd += ["--author-run-id", author_run_id]
    if note:
        cmd += ["--note", note[:MAX_NOTE_LEN]]
    cmd.append("--json")
    env = throwaway_env(home)
    done = flashtap_cli(*cmd, env=env, timeout=180)
    if done.returncode != 0:
        raise RuntimeError(
            "Could not save draft into throwaway Flashtap home: " + (done.stderr or done.stdout).strip()[-300:]
        )
    if not done.stdout.strip():
        return None
    try:
        saved = json.loads(done.stdout)
    except ValueError:
        return None
    if isinstance(saved, dict):
        saved_dict = cast(dict[str, Any], saved)
        ver = saved_dict.get("version")
        if isinstance(ver, dict):
            num = cast(dict[str, Any], ver).get("version")
            if isinstance(num, int):
                return num
        if isinstance(ver, int):
            return ver
    return None


def _uses_overlays(artifact: Any) -> bool:
    """Whether the template draws from content kept in Flashtap's database (stories, spoken lessons)."""
    inputs = cast(Mapping[str, Any], artifact).get("inputs") if isinstance(artifact, Mapping) else None
    if not isinstance(inputs, Mapping):
        return False
    return any(
        isinstance(b, Mapping) and str(cast(Mapping[str, Any], b).get("source", "")).startswith("overlay:")
        for b in cast(Mapping[str, Any], inputs).values()
    )


def _copy_overlays(home: Path) -> None:
    """Give a throwaway home the source database's overlays: without them a kind that draws from one makes no rounds.

    Flashtap copies them row for row. Through an export and import they were numbered again from 1, and a round
    pinned to an overlay's version 2 was answered 404."""
    home.mkdir(parents=True, exist_ok=True)
    done = flashtap_cli("templates", "copy-overlays", str(home.resolve()), timeout=300)
    if done.returncode != 0:
        raise RuntimeError("Could not copy the overlays: " + (done.stderr or done.stdout).strip()[-300:])


def _copy_wordlists(home: Path) -> None:
    """Give a throwaway home the word lists the kit's rounds were made from. Without them its server draws other words
    for the same seed, and each screenshot shows a different round from the one reviewed."""
    lists = Path(os.environ.get("FLASHTAP_HOME") or Path.home() / ".flashtap") / "wordlists"
    if lists.is_dir():
        shutil.copytree(lists, home / "wordlists", dirs_exist_ok=True)


@contextlib.contextmanager
def _server(home: Path) -> Generator[str]:
    """A throwaway Flashtap server backed by its DB in `home` (no `FLASHTAP_SPEC_FILES`)."""
    port = _free_port()
    exe = _flashtap_exe()
    env = throwaway_env(home)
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


def _normalize_render_issue(item: Mapping[str, Any], *, default_round: str = "kind") -> dict[str, Any]:
    return {
        "round": str(item.get("round") or default_round),
        "severity": str(item.get("severity") or "error"),
        "code": str(item.get("code") or item.get("kind") or "RENDER_ISSUE"),
        "message": str(item.get("message") or item.get("title") or item.get("detail") or "").strip(),
    }


def _collect_render_list(raw: Any, *, default_round: str = "kind") -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [
            _normalize_render_issue(cast(Mapping[str, Any], x), default_round=default_round)
            for x in cast(list[Any], raw)
            if isinstance(x, Mapping)
        ]
    if isinstance(raw, Mapping):
        d = cast(Mapping[str, Any], raw)
        out: list[dict[str, Any]] = []
        for key in ("issues", "findings"):
            if isinstance(d.get(key), list):
                out.extend(_collect_render_list(d[key], default_round=default_round))
        if isinstance(d.get("rounds"), Mapping):
            for rid, items in cast(Mapping[str, Any], d["rounds"]).items():
                out.extend(_collect_render_list(items, default_round=str(rid)))
        return out
    return []


def _invalid_render_check(source: str, detail: str) -> dict[str, Any]:
    return {
        "round": "kind",
        "severity": "error",
        "code": "RENDER_CHECKS_INVALID",
        "message": f"{source}: {detail}",
    }


def _is_recognized_render_payload(raw: Any) -> bool:
    if isinstance(raw, list):
        return True
    if isinstance(raw, Mapping):
        d = cast(Mapping[str, Any], raw)
        return any(isinstance(d.get(k), list) for k in ("issues", "findings")) or isinstance(d.get("rounds"), Mapping)
    return False


def public_brief(brief: Mapping[str, Any]) -> dict[str, Any]:
    """Hide private `_` keys and `starting_revision.source_url` from the model prompt."""
    out = {k: v for k, v in brief.items() if not k.startswith("_")}
    rev = out.get("starting_revision")
    if isinstance(rev, Mapping):
        out["starting_revision"] = {k: v for k, v in cast(Mapping[str, Any], rev).items() if k != "source_url"}
    return out


def _collect_render_report(raw: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Parse Flashtap's `review-shots.mjs` `render-report.json` (`{ok, rounds: [{id, issues: [...]}]}`)."""
    rounds = raw.get("rounds")
    if not isinstance(rounds, list):
        return [_invalid_render_check("render-report.json", "expected `rounds` list")]
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(cast(list[Any], rounds)):
        if not isinstance(item, Mapping):
            out.append(_invalid_render_check(f"render-report.json.rounds[{idx}]", "expected round object"))
            continue
        rd = cast(Mapping[str, Any], item)
        rid = str(rd.get("id") or "kind")
        issues = rd.get("issues")
        if issues is None:
            continue
        if not isinstance(issues, list):
            out.append(_invalid_render_check(f"render-report.json.rounds[{rid}].issues", "expected issue list"))
            continue
        for j, entry in enumerate(cast(list[Any], issues)):
            if not isinstance(entry, Mapping):
                out.append(
                    _invalid_render_check(f"render-report.json.rounds[{rid}].issues[{j}]", "expected issue object")
                )
            else:
                out.append(_normalize_render_issue(cast(Mapping[str, Any], entry), default_round=rid))
    return out


def load_render_checks(kit_dir: Path) -> list[dict[str, Any]]:
    """Read render-check findings produced by `review-shots.mjs` (`render-report.json`, `render-checks.json`, or `kit.json`).

    Absent sidecars are tolerated while `flashtap`'s `review-shots.mjs` transition lands; if any sidecar or `kit.json`
    file is present but corrupt or unrecognized, emit a blocking `RENDER_CHECKS_INVALID` issue instead of silently
    reporting a clean pass."""
    out: list[dict[str, Any]] = []
    report_file = kit_dir / "render-report.json"
    if report_file.is_file():
        try:
            raw_report = json.loads(report_file.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            out.append(_invalid_render_check("render-report.json", f"could not parse JSON ({exc})"))
        else:
            if not isinstance(raw_report, Mapping):
                out.append(_invalid_render_check("render-report.json", "expected JSON object"))
            else:
                out.extend(_collect_render_report(cast(Mapping[str, Any], raw_report)))
    sidecar = kit_dir / "render-checks.json"
    if sidecar.is_file():
        try:
            raw_sidecar = json.loads(sidecar.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            out.append(_invalid_render_check("render-checks.json", f"could not parse JSON ({exc})"))
        else:
            if not _is_recognized_render_payload(raw_sidecar):
                out.append(_invalid_render_check("render-checks.json", "unrecognized render-check payload shape"))
            else:
                out.extend(_collect_render_list(raw_sidecar))
    kit_file = kit_dir / "kit.json"
    if kit_file.is_file():
        try:
            doc = json.loads(kit_file.read_text(encoding="utf-8"))
        except (ValueError, OSError) as exc:
            out.append(_invalid_render_check("kit.json", f"could not parse JSON ({exc})"))
        else:
            if isinstance(doc, Mapping):
                d = cast(Mapping[str, Any], doc)
                for key in ("render_issues", "render_checks"):
                    if key in d and d[key] is not None and not _is_recognized_render_payload(d[key]):
                        out.append(_invalid_render_check(f"kit.json.{key}", "unrecognized render-check payload shape"))
                    else:
                        out.extend(_collect_render_list(d.get(key)))
                for r in cast(list[Any], d.get("rounds") or []):
                    if isinstance(r, Mapping):
                        rd = cast(Mapping[str, Any], r)
                        rid = str(rd.get("id") or "kind")
                        for key in ("render_issues", "render_checks"):
                            if key in rd and rd[key] is not None and not _is_recognized_render_payload(rd[key]):
                                out.append(
                                    _invalid_render_check(
                                        f"kit.json.rounds[{rid}].{key}", "unrecognized render-check payload shape"
                                    )
                                )
                            else:
                                out.extend(_collect_render_list(rd.get(key), default_round=rid))
    return out


def make_kit(
    brief: Mapping[str, Any],
    artifact: Any,
    out: Path,
    *,
    shots: bool,
    template_ref: str | None = None,
    author_run_id: str | None = None,
    rounds: str | None = None,
) -> tuple[Path, list[dict[str, Any]]]:
    """Build a DB-backed review kit (`--template` or `--template-file`) and optional screenshots + render checks.

    `rounds` (`step:seed,...`) puts exactly those rounds in the kit in place of a sample: the rounds Flashtap made
    for play (`roundreview/made.py`)."""
    tid = _template_id(brief)
    seeds = str(_review_seeds(brief))
    kit_dir = out / tid
    with _template_file(brief, artifact) as path:
        cmd = (
            ("kinds", "kit", "--template", template_ref, "--out", str(out), "--seeds", seeds)
            if template_ref is not None
            else ("kinds", "kit", "--template-file", str(path), "--out", str(out), "--seeds", seeds)
        )
        if rounds:
            cmd = (*cmd, "--rounds", rounds)
        done = flashtap_cli(*cmd)
        if done.returncode != 0:
            raise RuntimeError("The review kit could not be made: " + (done.stderr or done.stdout).strip()[-300:])
        if not shots:
            return kit_dir, load_render_checks(kit_dir)
        home = out / "home"
        if _uses_overlays(artifact):
            _copy_overlays(home)
        _copy_wordlists(home)
        saved = _save_to_throwaway_home(path, home, author_run_id=author_run_id, note=str(brief.get("note") or ""))
        if saved is None:
            raise RuntimeError("The throwaway Flashtap save did not say which version it made.")
        _point_kit_at_version(kit_dir, saved)
        return kit_dir, _capture_shots(home, kit_dir)


def _all_kit_shots_present(kit_dir: Path) -> bool:
    kit_file = kit_dir / "kit.json"
    if not kit_file.is_file():
        return True
    try:
        doc = json.loads(kit_file.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return False
    if not isinstance(doc, Mapping):
        return False
    rounds = cast(Mapping[str, Any], doc).get("rounds")
    if not isinstance(rounds, list):
        return False
    for entry in cast(list[Any], rounds):
        if isinstance(entry, Mapping):
            shot = cast(Mapping[str, Any], entry).get("shot")
            if isinstance(shot, str) and shot and not (kit_dir / shot).is_file():
                return False
    return True


def _capture_shots(home: Path, kit_dir: Path) -> list[dict[str, Any]]:
    with _server(home) as base:
        node = subprocess.run(  # noqa: S603
            ["node", "scripts/review-shots.mjs", base, str(kit_dir), "--warn-only"],  # noqa: S607
            capture_output=True,
            text=True,
            cwd=_flashtap_dir() / "web",
            timeout=900,
            check=False,
        )
    if node.returncode != 0:
        if (kit_dir / "render-report.json").is_file() and _all_kit_shots_present(kit_dir):
            issues = load_render_checks(kit_dir)
            if issues:
                # Older review-shots.mjs builds exit 1 after writing render-report.json when DOM errors are found.
                return issues
        raise RuntimeError("The screenshots could not be made: " + (node.stderr or node.stdout).strip()[-300:])
    return load_render_checks(kit_dir)


def _source_text(brief: Mapping[str, Any]) -> str:
    src = cast(dict[str, str], brief.get("_sources") or {})
    return "\n\n".join(f"SOURCE {n}:\n{t}" for n, t in src.items())


def review(
    brief: Mapping[str, Any],
    artifact: Any,
    model: str,
    _approved: Any,
    reader_ctx: ReaderContext | None = None,
) -> Verdict:
    """Run blind `round-review` on a DB-backed kit with screenshots and `review-shots.mjs` render-check findings."""
    from strataagent import db
    from strataagent.roundreview import harness as rr
    from strataagent.roundreview.kit import author_brief_note

    run_id = str(reader_ctx.tool.run_id) if reader_ctx is not None and reader_ctx.tool.run_id else None
    with tempfile.TemporaryDirectory(prefix="template-kit-") as d, db.session() as s:
        kit_dir, render_issues = make_kit(brief, artifact, Path(d), shots=True, author_run_id=run_id)
        render_notes = [
            f"Render check [{ri['severity']}] {ri['code']} on {ri['round']}: {ri['message']}" for ri in render_issues
        ]
        res = rr.run_round_review(
            s,
            kit_dir,
            model=model,
            solver_model=settings.round_spec_review_solver_model(),
            **as_child(reader_ctx),
            extra_notes=[
                *([author_brief_note(str(brief["request"]))] if brief.get("request") else []),
                *([earlier] if (earlier := earlier_note(brief)) else []),
                *render_notes,
                *(
                    f"Source `{n}` (what the template may draw): {t}"
                    for n, t in cast(dict[str, str], brief.get("_sources") or {}).items()
                ),
            ],
        )
    return {
        "completed": bool(res.summary),
        "reader_run": res.run.id,
        "summary": res.summary,
        "findings": [f.model_dump() for f in res.findings],
        "solver_disagreed": res.solver_disagreed,
        "render_issues": render_issues,
        "notes": res.notes,
        "not_looked": res.not_looked,
    }


def review_passes(v: Verdict) -> tuple[bool, list[str]]:
    findings = cast(list[dict[str, Any]], v.get("findings") or [])
    render_issues = cast(list[dict[str, Any]], v.get("render_issues") or [])
    bad = [
        f"{f['severity']}: {f['title']} ({f['round']}) {f.get('suggestion', '')}".strip()
        for f in findings
        if f.get("severity") in ("blocker", "major") and f.get("category") not in ADVISORY_CATEGORIES
    ]
    bad.extend(
        f"render {ri.get('severity', 'error')}: {ri.get('code', 'RENDER_ISSUE')} ({ri.get('round', 'kind')}) {ri.get('message', '')}".strip()
        for ri in render_issues
        if str(ri.get("severity") or "error") in BLOCKING_RENDER_SEVERITIES
    )
    if not v.get("completed"):
        why = [str(n) for n in cast(list[Any], v.get("notes") or [])]
        return False, ["the reviewer did not finish, so there is no review", *why, *bad]
    return not bad, bad


# Only a template that draws words has a table: promised to every template, the reading failed those without one for
# not supplying it.
WORDS_FIXED = (
    "The words a pool draws are fixed by the word table below: check a round's words against it (a word the table does "
    "not hold is a fault), but how a picture is labelled is not yours to fail."
)
NO_WORD_TABLE = "This template comes with no word table: none is missing, so do not report or fail for that."

SANITY_PROMPT = """You are the last check on a universal round template for a learning game for children aged about 4 to 7 in
England. Below are sample rounds exactly as the game draws them, then what each tap says. Be strict but fair; a trivial style
preference is not a problem. {words} The prompt and feedback lines are
templates shared by every word, so a grammar slip that only some words cause (a plural such as "scissors", "a"/"an") cannot be
cured in the template wording: mention it in problems but do not fail for it. A wrong tile with the same letters saying
another sound is a deliberate contrast and in scope for the skill. Do not ask for an aid to be removed where the brief says
later steps keep it. Answer: wording_clear (every printed and said
line is clear and natural for that age; British English), nothing_given_away (the printed prompt does not hand over the
answer; the wrong-tap lines do not mislead), feedback_teaches (a wrong tap says something true and kind that helps),
safe_and_true (nothing frightening; any fact is true), problems (each in a few words), verdict (pass, review for a real doubt,
fail for a clear error).
Below, after the template JSON, are the sources the template is judged against (what its skill is and what the programmes say
of it; and any words it draws, by level): check the lines against them.
{template}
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

    with tempfile.TemporaryDirectory(prefix="template-kit-") as d:
        folder, _ = make_kit(brief, artifact, Path(d), shots=False)
        kit = kitlib.load(folder)
        rounds = "\n\n".join(
            kitlib.render_blind(kit, r, notes=False) + "\n" + kitlib.render_key(r) for r in kit.rounds[:8]
        )
    table = "word-table" in cast(dict[str, str], brief.get("_sources") or {})
    prompt = SANITY_PROMPT.format(
        words=WORDS_FIXED if table else NO_WORD_TABLE,
        template=canonical(artifact),
        rounds=rounds,
        sources=_source_text(brief),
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


def preview_rounds(brief: Mapping[str, Any], artifact: Any) -> str:
    """The sampled rounds of each step as the generator draws them now, with what each tap says."""
    from strataagent.roundreview import kit as kitlib

    with tempfile.TemporaryDirectory(prefix="template-preview-") as d:
        folder, _ = make_kit(brief, artifact, Path(d), shots=False)
        kit = kitlib.load(folder)
        return "\n\n".join(kitlib.render_blind(kit, r, notes=False) + "\n" + kitlib.render_key(r) for r in kit.rounds)


CHANGE_KINDS = ("fault", "option", "redesign")


def _open_requests(db_session: DbSession, artifact: Mapping[str, Any]) -> str:
    """What has already been asked of this template's generator and is still open, so it is not asked again."""
    spec = cast(dict[str, Any], artifact.get("generator") or {})
    if not spec.get("ref"):
        return ""
    reports = db_session.scalars(
        select(ProblemReport)
        .where(ProblemReport.subject_name == f"generator:{spec.get('ref')}@{spec.get('version')}"[:120])
        .where(ProblemReport.status.in_(("open", "triaged")))
        .order_by(ProblemReport.id.desc())
        .limit(12)
    ).all()
    if not reports:
        return ""
    lines = "\n".join(f"#{r.id} {' '.join(r.problem.split())[:200]}" for r in reports)
    return (
        f"\n\nChanges already asked of this generator and not yet made:\n{lines}\nIf one of these is what stops you, "
        f"name it and `Complete` with status 'blocked' instead of filing it again."
    )


def preview_tools(session: Any) -> list[ToolSpec]:
    def preview(ctx: ToolContext, _args: dict[str, Any]) -> ToolResult:
        if session.artifact is None:
            return ToolResult("Write the template first.", is_error=True)
        try:
            return ToolResult(
                preview_rounds(session.brief, session.artifact) + _open_requests(ctx.session, session.artifact)
            )
        except (RuntimeError, ValueError) as exc:
            return ToolResult(str(exc), is_error=True)

    return [
        ToolSpec(
            name="preview",
            description=(
                "Show sample rounds of every step of the current template exactly as its generator draws them, with the "
                "answer and what each tap says. Cheap: use it after a change to see whether the generator honoured it."
            ),
            parameters={"type": "object", "properties": {}},
            handler=preview,
        )
    ]


GENERATOR_CHANGE = "RequestGeneratorChange"


def _generator_change(session: Any, args: Mapping[str, Any]) -> dict[str, str] | str:
    """The request as a report would hold it, or what is wrong with the call."""
    artifact = cast(dict[str, Any], session.artifact or {})
    spec = cast(dict[str, Any], artifact.get("generator") or {})
    ref, version = str(spec.get("ref") or ""), spec.get("version")
    if not ref:
        return "Write the template first: the request names the generator it uses."
    said = {k: str(args.get(k) or "").strip() for k in ("missing", "change", "evidence")}
    if not all(said.values()):
        return "`missing`, `change` and `evidence` must all be non-empty."
    # The registry's own account of the generator, so whoever changes it need not look it up or trust the author's memory.
    caps = cast(dict[str, Any], json.loads(session.sources.get("capabilities") or "{}"))
    generators = cast(list[dict[str, Any]], caps.get("generators") or [])
    known: dict[str, Any] = next(
        (g for g in generators if (g.get("ref"), g.get("version")) == (ref, version)), dict[str, Any]()
    )
    steps = cast(list[dict[str, Any]], artifact.get("steps") or [])
    now: dict[str, Any] = {"generator": spec.get("params") or {}, "steps": [s.get("params") for s in steps]}
    kind = str(args.get("kind") or "fault")
    if kind not in CHANGE_KINDS:
        return f"`kind` is one of {', '.join(CHANGE_KINDS)}."
    return {
        "subject_name": f"generator:{ref}@{version}"[:120],
        "problem": f"[{kind}] {said['missing']}",
        "expected": said["change"],
        "evidence": "\n".join(
            [
                f"Template {artifact.get('id')!r}: {said['evidence']}",
                f"Generator: {ref}@{version}",
                f"Parameters it takes: {json.dumps(known.get('params_schema') or {}, sort_keys=True)}",
                f"Parameters set now: {json.dumps(now, sort_keys=True)}",
            ]
        ),
    }


def template_tools(session: Any) -> list[ToolSpec]:
    """Looking through the templates Flashtap already holds: how others practise a skill, and in what shape."""

    def base() -> str:
        url = _flashtap_url(session.brief)
        if url is None:
            raise RuntimeError("Templates can only be searched where Flashtap is running.")
        return url

    def get(url: str) -> Any:
        return _http_json("GET", url)[1]

    def find(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult("Say what to look for in `query`.", is_error=True)
        try:
            return ToolResult(
                templatesearch.search(base(), query, get, templatesearch.embedder(), templatesearch.cache_path())
            )
        except Exception as exc:  # a model or Flashtap that is away must not end the run
            return ToolResult(f"The search failed: {exc}", is_error=True)

    def read(_ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        tid = str(args.get("id") or "").strip()
        try:
            got = cast(dict[str, Any], get(f"{base()}/api/v1/templates/{urllib.parse.quote(tid, safe='')}"))
            spec = cast(dict[str, Any], got.get("latest") or got.get("live") or {}).get("spec")
        except RuntimeError as exc:
            return ToolResult(str(exc), is_error=True)
        return ToolResult(json.dumps(spec, indent=1, ensure_ascii=False))

    def text(name: str, description: str) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {name: {"type": "string", "description": description}},
            "required": [name],
        }

    return [
        ToolSpec(
            name="find_templates",
            description=(
                "Search Flashtap's existing templates by meaning, such as a skill, what the learner does or a kind of "
                "question. Shows each match's generator, skills and steps."
            ),
            parameters=text("query", "What to look for, in a few words."),
            handler=find,
        ),
        ToolSpec(
            name="read_template",
            description="The whole JSON of one template that `find_templates` listed, to copy its shape or step ladder.",
            parameters=text("id", "The template's id."),
            handler=read,
        ),
    ]


def author_tools(session: Any) -> list[ToolSpec | ToolBinding]:
    """`preview`, and the way out when what the brief asks for is in the generator and not the template."""

    def request(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        got = _generator_change(session, args)
        if isinstance(got, str):
            return ToolResult(got, is_error=True)
        run = ctx.session.get(AgentRun, ctx.run_id)
        report = ProblemReport(
            run_id=run.id if run is not None else None,
            template_name=run.template_name if run is not None else "unknown",
            subject_kind="capability",
            priority="blocker",
            subject_name=got["subject_name"],
            problem=got["problem"],
            expected=got["expected"],
            evidence=got["evidence"],
        )
        ctx.session.add(report)
        ctx.session.commit()
        session.state["give_up_early"] = True
        return ToolResult(
            f"Filed generator change request #{report.id} for {got['subject_name']}. Stop here: call `Complete` with "
            "status 'blocked' and name the request. No more versions or readings are needed."
        )

    def restore(_ctx: ToolContext, _args: dict[str, Any], _res: dict[str, Any]) -> ToolResult:
        session.state["give_up_early"] = True  # the report is already filed; a rebuild must not file it again
        return ToolResult("")

    spec = ToolSpec(
        name=GENERATOR_CHANGE,
        description=(
            "Ask for the template's generator to be changed, when `preview` or a reading shows that what is wrong or "
            "missing is in what the generator draws, and none of its parameters or your wording changes it. The "
            "generator's name and parameters are attached for you. Then `Complete` with status 'blocked' at once."
        ),
        parameters={
            "type": "object",
            "properties": {
                "missing": {"type": "string", "description": "What the generator does wrong or cannot do."},
                "change": {
                    "type": "string",
                    "description": "The change wanted, such as a new parameter, what it accepts and what it would draw.",
                },
                "evidence": {"type": "string", "description": "The step, seed and drawn round that show it."},
                "kind": {
                    "type": "string",
                    "enum": list(CHANGE_KINDS),
                    "description": "fault: it draws something wrong. option: a setting is missing. redesign: the round "
                    "as built cannot test the skill.",
                },
            },
            "required": ["missing", "change", "evidence", "kind"],
        },
        handler=request,
        read_only=False,
    )
    # The same group as `preview`, so a run that began before this tool existed still rebuilds.
    return [
        *preview_tools(session),
        ToolBinding(spec=spec, group="preview", replay_recorded=restore),
        *template_tools(session),
    ]


def sanity_passes(v: Verdict) -> tuple[bool, list[str]]:
    held = all(v.get(k) is True for k in ("wording_clear", "nothing_given_away", "feedback_teaches", "safe_and_true"))
    ok = v.get("verdict") == "pass" or held
    return ok, [str(p)[:200] for p in cast(list[Any], v.get("problems") or [])]


def build_review_summary(readings: Mapping[str, Any]) -> dict[str, Any]:
    """Summarize the passing candidate's `review` and `sanity` readings for Flashtap's `review_summary` column."""
    summary: dict[str, Any] = {}
    rev = readings.get("review")
    if isinstance(rev, Mapping):
        rd = cast(Mapping[str, Any], rev)
        findings = cast(list[dict[str, Any]], rd.get("findings") or [])
        render_issues = cast(list[dict[str, Any]], rd.get("render_issues") or [])
        summary["review"] = {
            "completed": bool(rd.get("completed")),
            "summary": str(rd.get("summary") or "")[:600],
            "findings": {
                sev: sum(1 for f in findings if f.get("severity") == sev)
                for sev in ("blocker", "major", "minor", "nit")
            },
            "solver_disagreed": list(cast(list[Any], rd.get("solver_disagreed") or [])),
            "render_issues": len(render_issues),
        }
    san = readings.get("sanity")
    if isinstance(san, Mapping):
        sd = cast(Mapping[str, Any], san)
        summary["sanity"] = {
            "verdict": sd.get("verdict"),
            "problems": [str(p)[:200] for p in cast(list[Any], sd.get("problems") or [])][:10],
        }
    return summary


def submit_draft(
    base_url: str,
    template_id: str,
    spec: Mapping[str, Any],
    *,
    author_run_id: str,
    note: str | None = None,
    review_summary: Mapping[str, Any] | None = None,
    seeds: int | None = None,
) -> dict[str, Any]:
    """Save a passing draft revision via `POST /api/v1/templates/{id}/versions` (never promotes to `live`)."""
    url = f"{base_url.rstrip('/')}/api/v1/templates/{template_id}/versions"
    payload: dict[str, Any] = {
        "spec": dict(spec),
        "author": "strata-agent",
        "author_run_id": str(author_run_id),
    }
    if note:
        payload["note"] = note[:MAX_NOTE_LEN]
    if review_summary is not None:
        payload["review_summary"] = dict(review_summary)
    if seeds is not None:
        payload["seeds"] = seeds
    _, got = _http_json("POST", url, payload)
    if not isinstance(got, dict):
        raise RuntimeError(f"Flashtap draft submission returned non-object JSON for {template_id}.")
    return cast(dict[str, Any], got)


def _ensure_adoption(s: DbSession, author_run: AuthoringRun | None, record: Mapping[str, Any]) -> None:
    if author_run is None:
        return
    choice = s.scalars(select(AuthoringChoice).where(AuthoringChoice.authoring_run_id == author_run.id)).first()
    if choice is None or choice.adoption:
        return
    tid = str(record.get("template_id") or "")
    ver_num = record.get("version")
    content_hash = str(record.get("content_hash") or "")
    choice.adoption = f"draft saved to flashtap: {tid}@{ver_num} ({content_hash[:12]})"
    s.commit()


def _passed_artifact_and_readings(
    s: DbSession, sess: Any, author_run: AuthoringRun | None
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Load the persisted passing candidate and its full readings (falling back to the live session)."""
    if author_run is not None and author_run.passed_candidate_id is not None:
        passed_row = s.get(AuthoringCandidate, author_run.passed_candidate_id)
        if passed_row is not None:
            spec_to_submit = cast(dict[str, Any], json.loads(passed_row.artifact_json))
            db_readings = s.scalars(
                select(AuthoringReading)
                .where(AuthoringReading.candidate_id == passed_row.id)
                .order_by(AuthoringReading.id)
            )
            readings = {r.reader: cast(dict[str, Any], json.loads(r.detail_json or "{}")) for r in db_readings}
            return spec_to_submit, readings
    if sess.passed is None:
        return None, {}
    spec_to_submit = cast(dict[str, Any], sess.passed)
    passed_cand = next((c for c in sess.candidates if c.version == sess.passed_version), None)
    passed_hash = sess.kind.text_hash(sess.passed)
    if passed_cand is not None and passed_cand.readings:
        readings = {name: r.detail for name, r in passed_cand.readings.items()}
    else:
        readings = {name: r.detail for name, r in sess.readings.items() if r.hash == passed_hash}
    return spec_to_submit, readings


def record_result(s: DbSession, sess: Any, run: AgentRun, root: Path | None) -> dict[str, Any] | None:
    """Idempotently save a passing draft to Flashtap when configured (retried automatically by `worker.tick()` and
    manually by `step_one` while the `AuthoringRun` stays `finalizing`). Reads the persisted `AuthoringCandidate` and
    full `AuthoringReading` rows when present so recovery is immune to verifier drift and ledger truncation."""
    base = _flashtap_url(sess.brief)
    if base is None:
        return None
    author_run = s.scalars(select(AuthoringRun).where(AuthoringRun.run_id == run.id)).first()
    existing = s.scalars(
        select(Artifact).where(
            Artifact.kind == SUBMISSION_ARTIFACT_KIND,
            Artifact.produced_by_run_id == run.id,
        )
    ).first()
    if existing is not None:
        _, raw = artifacts.read_bytes(s, existing.sha256, root=root)
        existing_record = cast(dict[str, Any], json.loads(raw))
        _ensure_adoption(s, author_run, existing_record)
        return existing_record
    spec_to_submit, readings = _passed_artifact_and_readings(s, sess, author_run)
    if spec_to_submit is None:
        return None
    tid = _template_id(sess.brief)
    author_run_id = str(sess.brief.get("author_run_id") or (author_run.id if author_run is not None else run.id))
    summary = build_review_summary(readings)
    note = str(sess.brief.get("note") or f"strata-agent run #{author_run_id}")
    result = submit_draft(
        base,
        tid,
        spec_to_submit,
        author_run_id=author_run_id,
        note=note,
        review_summary=summary,
        seeds=_verify_seeds(sess.brief),
    )
    ver_obj = cast(dict[str, Any], result.get("version") or {})
    ver_num = ver_obj.get("version")
    content_hash = str(ver_obj.get("content_hash") or "")
    record = {
        "template_id": tid,
        "version": ver_num,
        "content_hash": content_hash,
        "author": "strata-agent",
        "author_run_id": author_run_id,
        "review_summary": summary,
        "url": f"{base}/api/v1/templates/{tid}",
    }
    artifacts.store_text(
        s,
        json.dumps(record, ensure_ascii=False, indent=2),
        kind=SUBMISSION_ARTIFACT_KIND,
        media_type="application/json",
        meta={"template_id": tid, "version": ver_num, "content_hash": content_hash},
        produced_by_run_id=run.id,
        root=root,
    )
    _ensure_adoption(s, author_run, record)
    return record


def default_models() -> dict[str, str]:
    return {
        "author": settings.authoring_model(),
        "review": settings.round_spec_review_model(),
        "sanity": settings.round_spec_sanity_model(),
    }


ROUND_TEMPLATE = register(
    Kind(
        name="round_template",
        system_prompt=SYSTEM_PROMPT + REPORT_FAULTS,
        report_faults=True,
        criteria=CRITERIA,
        artifact_description="The whole universal RoundTemplate JSON object (schema_version=1).",
        artifact_schema={
            "type": "object",
            "description": "The full RoundTemplate JSON object matching Flashtap's schema_version=1 envelope.",
        },
        patch_description="Exact replacements in the canonical template JSON: changes, each with before (found once) and after.",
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
        default_models=default_models,
        min_versions_before_giving_up=3,
        sources=kind_sources,
        check_summary=check_summary,
        extra_tools=author_tools,
        shape_problems=shape_problems,
        apply_patch=apply_patch,
        code_checks=code_checks,
        public=public_brief,
        prepare_session=prepare_session,
        prepare_brief=prepare_brief,
        record_result=record_result,
        drafts=True,
        readers=(
            Reader(
                "review",
                "Builds a DB-backed review kit, captures screenshots and render checks from a throwaway Flashtap server, and runs blind round-review. Blocking findings or render-check errors fail it.",
                cast(Any, review),
                review_passes,
                model_key="review",
                max_calls=4,
                sources=("word-table",),
                complaints=complaints_of(review_passes),
                wants_context=True,
                as_run=ROUND_REVIEW,
            ),
            Reader(
                "sanity",
                "Checks the wording of sampled rounds for children: clear, nothing given away, feedback that teaches, safe and true.",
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
