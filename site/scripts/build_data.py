#!/usr/bin/env python3
"""Regenerate the site's data files from the evaluation records and the drawing experiments.

The site is data driven: nothing on the Evals, Code Review or SVG drawing pages is typed by hand
that a record already holds. Run this when a record or an experiment changes, then commit the
generated files (they are what CI builds from; CI never needs the records or the database).

    python3 site/scripts/build_data.py \
        --records PATH/TO/agent-design/data/evaluations [--extra-record FILE ...] \
        --features PATH/TO/agent-design/data/implementation \
        --decisions PATH/TO/agent-design/data/decisions \
        --gaps-doc docs/agent-design-gaps.md \
        --experiments PATH/TO/results-folder \
        --export PATH/TO/blind-export-folder \
        [--psql-database NAME]

Needs PyYAML (``python3 -m pip install pyyaml``). ``--export`` also needs ImageMagick (``magick``) and
``--psql-database`` needs ``psql`` on the PATH; both are checked before anything is deleted or written.

Inputs (all optional except --records; a missing input leaves that output untouched):

- ``--records``: the agent-design evaluation records (YAML, one per evaluation). Becomes
  ``src/content/evals.generated.json``. Machine paths and host names in the text are removed.
- ``--features``: agent-design's implementation records (``data/implementation``). Becomes
  ``src/content/features.generated.json``, the feature-status table on the Architecture page and its counts.
- ``--decisions``: agent-design's decision records (``data/decisions``). Becomes
  ``src/content/decisions.generated.json`` (title, status, date, the features and evaluations each cites).
- ``--experiments``: a folder of ``diagram-report --out`` JSON files, one per experiment
  (``{"rows": [...], "summary": [...]}``). Becomes the arm tables in ``src/content/drawing.generated.json``.
- ``--export``: a ``diagram-export`` folder (``manifest.json`` and one folder per arm with
  ``<brief>.png``/``.svg``). The pictures in the gallery are copied from it, reduced, to ``public/gallery/``.
- ``--psql-database``: the database the runs live in, to read the scorer's own words (its main flaw for
  each check) for the gallery pictures. Without it the pictures carry scores only.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

SITE = Path(__file__).resolve().parent.parent
CONTENT = SITE / "src" / "content"
GALLERY_DIR = SITE / "public" / "gallery"

AREA_BY_PREFIX = [
    ("EVAL-DIAGRAM", "drawing"),
    ("EVAL-REVIEW", "review"),
    ("EVAL-VEC", "vectorisation"),
    ("EVAL-RETROSPECT", "vectorisation"),
    ("EVAL-MEMORY", "vectorisation"),
    ("EVAL-CACHE", "vectorisation"),
    ("EVAL-FMT", "formats"),
]


def scrub(text: str) -> str:
    """Take machine-specific details out of a record's prose (rule 4 of AGENTS.md)."""
    text = re.sub(r"~/work/[\w./-]+", "a scratch folder", text)
    text = re.sub(r"/home/[\w./-]+", "a local folder", text)
    text = re.sub(r"\bomarchy\b", "the owner's machine", text, flags=re.I)
    return text


def scrub_all(value):
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list):
        return [scrub_all(v) for v in value]
    if isinstance(value, dict):
        return {k: scrub_all(v) for k, v in value.items()}
    return value


def area_of(eval_id: str) -> str:
    for prefix, area in AREA_BY_PREFIX:
        if eval_id.startswith(prefix):
            return area
    return "other"


def build_evals(records: Path, extra: list[Path]) -> None:
    files = sorted(records.glob("EVAL-*.yaml")) + extra
    out = []
    for path in files:
        d = yaml.safe_load(path.read_text())
        if d.get("kind") != "eval":
            continue
        workload = d.get("workload") or {}
        out.append(
            scrub_all(
                {
                    "id": d["id"],
                    "area": area_of(d["id"]),
                    "title": d["title"],
                    "headline": d["headline"],
                    "status": d.get("status", ""),
                    "maturity": d.get("maturity", ""),
                    "run_date": str(d.get("run_date", "")),
                    "hypothesis": d.get("hypothesis", ""),
                    "dataset": workload.get("dataset", "") if isinstance(workload, dict) else str(workload),
                    "n": workload.get("n") if isinstance(workload, dict) else None,
                    "split": workload.get("split", "") if isinstance(workload, dict) else "",
                    "model": d.get("model", ""),
                    "arms": d.get("arms") or [],
                    "intervention": d.get("intervention", ""),
                    "results": d.get("results") or [],
                    "failures": d.get("failures", ""),
                    "limitations": d.get("limitations") or [],
                    "reproducibility": d.get("reproducibility", ""),
                }
            )
        )
    out.sort(key=lambda e: (e["run_date"], e["id"]), reverse=True)
    (CONTENT / "evals.generated.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"evals: {len(out)} records")


def build_features(folder: Path) -> None:
    status = {
        "implemented": "implemented",
        "partial": "partial",
        "prototype": "prototype",
        "not-started": "not_started",
    }
    rows = []
    for path in sorted(folder.glob("FEAT-*.yaml")):
        d = yaml.safe_load(path.read_text())
        note = " ".join(str(d.get("note", "")).split())
        first = ""
        for sentence in re.split(r"(?<=[.!?])\s", note):
            if first and len(first) + len(sentence) > 230:
                break
            first = f"{first} {sentence}".strip()
        if len(first) > 260:
            first = first[:257].rsplit(" ", 1)[0] + "..."
        rows.append(
            {
                "id": d["id"],
                "area": d["title"],
                "status": status[d["implementation"]],
                "verified": str(d.get("last_verified", "")),
                "design": d.get("design_status", ""),
                "evidence": d.get("evidence_level", ""),
                "decisions": d.get("decisions") or [],
                "full_note": scrub(note),
                "note": scrub(first),
                "missing": [scrub(" ".join(str(m).split())) for m in d.get("missing") or []],
            }
        )
    order = {"implemented": 0, "partial": 1, "prototype": 2, "not_started": 3}
    rows.sort(key=lambda r: (order[r["status"]], r["id"]))
    (CONTENT / "features.generated.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    print(f"features: {len(rows)} records")


def build_decisions(folder: Path) -> None:
    rows = []
    for path in sorted(folder.glob("DEC-*.yaml")):
        d = yaml.safe_load(path.read_text())
        evidence = [
            e["ref"] for e in d.get("evidence") or [] if isinstance(e, dict) and e.get("ref", "").startswith("EVAL-")
        ]
        rows.append(
            scrub_all(
                {
                    "id": d["id"],
                    "title": d["title"],
                    "status": d.get("status", ""),
                    "date": str(d.get("date", "")),
                    "decided_by": d.get("decided_by", ""),
                    "features": d.get("features") or [],
                    "evals": evidence,
                    "chosen": " ".join(str(d.get("chosen", "")).split())[:300],
                }
            )
        )
    rows.sort(key=lambda r: (r["date"], r["id"]), reverse=True)
    (CONTENT / "decisions.generated.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    print(f"decisions: {len(rows)} records")


def write_gaps_doc(path: Path, features: Path) -> None:
    """Refresh the counts and the feature table of docs/agent-design-gaps.md from the implementation records."""
    rows = [yaml.safe_load(p.read_text()) for p in sorted(features.glob("FEAT-*.yaml"))]
    count = {
        k: sum(1 for r in rows if r["implementation"] == k)
        for k in ("implemented", "partial", "prototype", "not-started")
    }
    newest = max(str(r.get("last_verified", "")) for r in rows)
    table = [
        "| Feature | Design | Implementation | Evidence | What the record says (first sentences) |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        note = " ".join(str(r.get("note", "")).split()).replace("|", "/")
        if len(note) > 330:
            note = note[:327].rsplit(" ", 1)[0] + "..."
        impl = (
            r["implementation"]
            .replace("not-started", "**not started**")
            .replace("prototype", "**prototype**")
            .replace("partial", "**partial**")
        )
        table.append(f"| {r['id']} | {r['design_status']} | {impl} | {r['evidence_level']} | {note} |")
    text = path.read_text()
    head_end = text.index("- Source:")
    intro = (
        "# Gaps between strata-agent and the agent design\n\n"
        f"**Short answer: no, strata-agent does not implement the whole design.** Of the {len(rows)} feature records in `agent-design`, "
        f"{count['implemented']} are implemented, {count['partial']} are partial, {count['prototype']} are prototypes and {count['not-started']} have not started "
        f"(counted from the records, newest verified {newest}; `site/scripts/build_data.py --gaps-doc` rewrites this paragraph and the table). "
        "The decisions section below is written by hand and is older than the table: a bullet that names a check date was re-read then, and the others are carried from the pass of 2026-12-06.\n\n"
    )
    start = text.index("## Feature status")
    end = text.index("## Decisions that depend on missing features")
    new = intro + text[head_end:start] + "## Feature status\n\n" + "\n".join(table) + "\n\n" + text[end:]
    path.write_text(new)


# --- drawing experiments -------------------------------------------------------------------------

# One row of the arm tables: (group, label, result file stem, what the arm is). Order is the order shown.
ARMS = [
    (
        "sandbox",
        "monty_xml on Monty (before)",
        "sandbox-xml-monty",
        "Python sandbox engine, tiers 3 to 5, two runs each",
    ),
    ("sandbox", "monty_xml on Eryx (before)", "sandbox-xml-eryx", ""),
    ("sandbox", "monty_strings on Monty", "sandbox-strings-monty", ""),
    ("sandbox", "monty_strings on a subprocess", "sandbox-strings-subprocess", ""),
    ("sandbox", "monty_strings on Eryx (before)", "sandbox-strings-eryx", ""),
    ("sandbox", "monty_xml on Monty (after)", "sandbox2-xml-monty", ""),
    ("sandbox", "monty_xml on Eryx (after)", "sandbox2-xml-eryx", ""),
    ("sandbox", "monty_strings on Eryx (after)", "sandbox2-strings-eryx", ""),
    (
        "specialist",
        "Agent alone",
        "specialist-vs-agent-agent",
        "30 briefs, the author agent against text-to-SVG specialists",
    ),
    ("specialist", "Agent started from SVGThinker-7B's drawing", "specialist-start-svgdraw-svgthinker-7b", ""),
    ("specialist", "Agent started from OmniSVG 4B's drawing", "specialist-start-svgdraw-omnisvg-4b", ""),
    ("specialist", "SVGThinker-7B alone", "specialist-vs-agent-svgdraw-svgthinker-7b", ""),
    ("specialist", "IntroSVG-7B alone", "specialist-vs-agent-svgdraw-introsvg-7b", ""),
    ("specialist", "SVGen-coder-7B alone", "specialist-vs-agent-svgdraw-svgen-coder-7b", ""),
    ("specialist", "InternSVG-8B alone", "specialist-vs-agent-svgdraw-internsvg-8b", ""),
    ("specialist", "OmniSVG 4B alone", "specialist-vs-agent-svgdraw-omnisvg-4b", ""),
    (
        "start",
        "Agent alone (Haiku author)",
        "layout-start-2-svg_monty_xml",
        "30 briefs, one Haiku author, a plan or start added first",
    ),
    ("start", "Layout sketch", "layout-start-2-svg_layout_claude-haiku-5-5-api", ""),
    ("start", "Layout words drawn by SVGThinker-7B", "layout-start-layout_spec", ""),
    ("start", "SVGThinker-7B's drawing of the whole brief", "layout-start-2-svg_monty_xml_svgdraw-svgthinker-7b", ""),
    ("start", "Overview written with the spec", "layout-start-2-overview", ""),
    ("start", "Gold layout (from the agent's own drawings)", "layout-start-2-gold", ""),
    ("start", "Gold description drawn once by Haiku", "gold-start-1-svg_gold_claude-haiku-5-5-api", ""),
    ("start", "Gold description drawn once by SVGThinker-7B", "gold-start-2-svgthinker", ""),
    (
        "start",
        "Parts drawn by SVGThinker-7B, agent assembles",
        "components-1-svg_parts_claude-haiku-5-5-api_svgdraw-svgthinker-7b",
        "",
    ),
    ("start", "Parts drawn by a full agent each, agent assembles", "components-2-svg_parts_claude-haiku-5-5-api", ""),
    ("judge", "Judge answers plainly", "judge-cites-1-plain", "14 briefs, the judge asked to quote what it saw or not"),
    ("judge", "Judge must cite the drawing", "judge-cites-1-cites", ""),
]


def build_arms(folder: Path) -> list[dict]:
    rows = []
    for group, label, stem, note in ARMS:
        matches = sorted(folder.glob(f"{stem}.json"))
        if not matches:
            print(f"  arms: no file for {stem}")
            continue
        s = json.loads(matches[0].read_text())["summary"][0]
        rows.append(
            {
                "group": group,
                "label": label,
                "note": note,
                "runs": s["runs"],
                "left_out": s.get("failed_to_run", 0),
                "met": s["met"],
                "fidelity": s["mean_fidelity"],
                "quality": s["mean_quality"],
                "steps": s["mean_steps"],
                "list_cost": s["mean_list_cost_usd"],
                "seconds": s["mean_seconds"],
            }
        )
    return rows


def build_model_search(folder: Path) -> list[dict]:
    out = []
    for name in ("model-search-3",):
        path = folder / f"{name}.json"
        if not path.exists():
            continue
        d = json.loads(path.read_text())
        for c in sorted(d["combos"], key=lambda c: -c["value"]):
            out.append(
                {
                    "author": c["author"],
                    "judge": c["judge"],
                    "scorer": c["scorer"],
                    "n": c["n"],
                    "fidelity": round(c["mean"], 3),
                    "cost_per_run": round(c["cost_per_run"], 4),
                    "value": round(c["value"], 3),
                }
            )
    return out


# --- gallery ---------------------------------------------------------------------------------------

# Each case: a title, what it shows, and the (arm, brief) pictures. Arm names are the export folders.
GALLERY_CASES = [
    {
        "id": "good",
        "title": "Where the agent draws what the brief asks for",
        "blurb": "Flat shapes, exact counts, labels in their places. These scored 0.93 to 1.00 on the strict fidelity score, the top of its range.",
        "entries": [
            ("agent", "t1-count-the-ducks"),
            ("agent", "t1-moon-phases-row"),
            ("agent", "t2-number-line-fractions"),
            ("agent", "t3-angle-types"),
            ("agent", "t3-atom-structure"),
            ("agent", "t1-shapes-and-names"),
        ],
    },
    {
        "id": "scenes",
        "title": "Scenes: attractive, and scored down for what the brief asked",
        "blurb": "A scene looks finished long before it meets every check. The strict scorer marked each of these down (0.53 to 0.86) and named why; read its words under each picture.",
        "entries": [
            ("agent", "t5-castle-village-panorama"),
            ("agent", "t4-enchanted-forest-scene"),
            ("agent", "t3-gingerbread-scene"),
            ("agent", "t1-fox-and-moon"),
            ("agent", "t4-life-cycle-frog"),
            ("agent", "t2-solar-system-inner"),
        ],
    },
    {
        "id": "labelled",
        "title": "Labelled diagrams: leader lines that stop on an outline",
        "blurb": "Simple labelled diagrams (angles, an atom) come out near-perfect. When a label must point at one region inside a drawing, as in the eye and the heart, the agent often stops the line on the outline instead, and the scorer says so.",
        "entries": [
            ("agent", "t5-eye-cross-section"),
            ("agent+svgthinker-7b", "t5-eye-cross-section"),
            ("agent", "t3-heart-chambers"),
            ("agent+svgthinker-7b", "t3-heart-chambers"),
            ("agent", "t3-parts-of-a-flower"),
            ("agent+svgthinker-7b", "t4-life-cycle-frog"),
        ],
    },
    {
        "id": "specialists",
        "title": "The specialists alone: a plausible picture, not the diagram",
        "blurb": "The same brief given to the strongest text-to-SVG specialist (SVGThinker-7B), and to the others, with only its words (no labels, no sizes). Fidelity 0.00 to 0.21: the labels, counts and relations the brief states are missing.",
        "entries": [
            ("specialist-svgthinker-7b", "t1-fox-and-moon"),
            ("specialist-svgthinker-7b", "t3-heart-chambers"),
            ("specialist-svgthinker-7b", "t5-eye-cross-section"),
            ("specialist-svgthinker-7b", "t4-enchanted-forest-scene"),
            ("specialist-introsvg-7b", "t5-eye-cross-section"),
            ("specialist-svgen-coder-7b", "t3-heart-chambers"),
        ],
    },
    {
        "id": "plans",
        "title": "Starting from a drawing: same brief, three starts",
        "blurb": "The agent alone, the agent started from SVGThinker-7B's drawing, and from OmniSVG's. The starts were quicker in these runs and no better.",
        "entries": [
            ("agent", "t4-enchanted-forest-scene"),
            ("agent+svgthinker-7b", "t4-enchanted-forest-scene"),
            ("agent+omnisvg-4b", "t4-enchanted-forest-scene"),
            ("agent", "t5-mitosis-stages"),
            ("agent+svgthinker-7b", "t5-mitosis-stages"),
            ("agent+omnisvg-4b", "t5-mitosis-stages"),
        ],
    },
]

ARM_LABEL = {
    "agent": "Agent alone",
    "agent+svgthinker-7b": "Agent started from SVGThinker-7B",
    "agent+omnisvg-4b": "Agent started from OmniSVG 4B",
    "specialist-svgthinker-7b": "SVGThinker-7B alone",
    "specialist-introsvg-7b": "IntroSVG-7B alone",
    "specialist-svgen-coder-7b": "SVGen-coder-7B alone",
    "specialist-internsvg-8b": "InternSVG-8B alone",
    "specialist-omnisvg-4b": "OmniSVG 4B alone",
}


def psql_json(database: str, sql: str) -> str | None:
    cmd = ["psql", database, "-At", "-c", sql] if database else ["psql", "-At", "-c", sql]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)  # noqa: S603
    return res.stdout.strip() or None if res.returncode == 0 else None


def scorer_words(database: str, run_id: int, brief: dict) -> list[dict]:
    """The scorer's main flaw for each part of a run's fidelity score, worst first (at most three)."""
    raw = psql_json(
        database,
        f"select outcome_json from strataagent.runs where parent_run_id={int(run_id)} "  # noqa: S608
        "and template_name='diagram.fidelity' order by id desc limit 1",
    )
    if not raw:
        return []
    try:
        summary = json.loads(json.loads(raw)["summary"])
    except (KeyError, ValueError, TypeError):
        return []
    checks = {c["id"]: c for c in (brief.get("spec") or {}).get("checks", [])}
    flaws = []
    for cid, c in (summary.get("checks") or {}).items():
        label = checks.get(cid, {}).get("look_for", cid)
        flaws.append((c.get("score", 10), label, c.get("flaw", "")))
    for i, c in enumerate(summary.get("requirements") or []):
        reqs = brief.get("requirements") or []
        flaws.append((c.get("score", 10), reqs[i] if i < len(reqs) else f"requirement {i + 1}", c.get("flaw", "")))
    for part in ("composition", "style", "polish"):
        c = summary.get(part) or {}
        if c:
            flaws.append((c.get("score", 10), part, c.get("flaw", "")))
    flaws = [f for f in flaws if f[2]]
    flaws.sort(key=lambda f: f[0])
    seen: set[str] = set()
    out = []
    for score, part, text in flaws:
        if text in seen:
            continue  # the scorer repeats one flaw under composition and polish
        seen.add(text)
        out.append({"score": score, "part": part, "flaw": scrub(text)})
    return out[:3]


def build_gallery(export: Path, database: str) -> list[dict]:
    manifest = json.loads((export / "manifest.json").read_text())
    by_key = {(d["arm"], d["brief"]): d for d in manifest["drawings"]}
    if shutil.which("magick") is None:
        sys.exit("--export needs ImageMagick (`magick`) on the PATH; the existing gallery is untouched")
    GALLERY_DIR.mkdir(parents=True, exist_ok=True)
    for old in GALLERY_DIR.glob("*.png"):
        old.unlink()
    cases = []
    for case in GALLERY_CASES:
        entries = []
        for arm, brief_id in case["entries"]:
            d = by_key.get((arm, brief_id))
            src = export / arm / f"{brief_id}.png"
            if d is None or not src.exists():
                print(f"  gallery: missing {arm}/{brief_id}")
                continue
            name = f"{arm.replace('+', '-')}__{brief_id}.png"
            subprocess.run(  # noqa: S603
                [
                    "magick",
                    str(src),
                    "-resize",
                    "760x",
                    "-strip",
                    "-define",
                    "png:compression-level=9",
                    str(GALLERY_DIR / name),
                ],
                check=True,
            )
            brief = manifest["briefs"][brief_id]
            entries.append(
                {
                    "image": f"gallery/{name}",
                    "brief": brief["title"],
                    "brief_id": brief_id,
                    "tier": int(brief_id[1]),
                    "arm": ARM_LABEL.get(arm, arm),
                    "fidelity": d.get("fidelity"),
                    "steps": d.get("steps"),
                    "seconds": d.get("seconds"),
                    "scorer": scorer_words(database, d["run_id"], brief) if database is not None else [],
                }
            )
        cases.append({"id": case["id"], "title": case["title"], "blurb": case["blurb"], "entries": entries})
    return cases


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--records", type=Path, required=True)
    ap.add_argument("--extra-record", type=Path, action="append", default=[])
    ap.add_argument("--features", type=Path)
    ap.add_argument("--decisions", type=Path)
    ap.add_argument("--gaps-doc", type=Path, help="docs/agent-design-gaps.md, refreshed from --features")
    ap.add_argument("--experiments", type=Path)
    ap.add_argument("--export", type=Path)
    ap.add_argument("--psql-database", default=None, help="database name for psql; '' uses the PG* environment")
    args = ap.parse_args()
    if args.psql_database is not None and shutil.which("psql") is None:
        sys.exit("--psql-database needs `psql` on the PATH")
    if args.export and shutil.which("magick") is None:
        sys.exit("--export needs ImageMagick (`magick`) on the PATH")

    build_evals(args.records, args.extra_record)
    if args.features:
        build_features(args.features)
    if args.decisions:
        build_decisions(args.decisions)
    if args.gaps_doc and args.features:
        write_gaps_doc(args.gaps_doc, args.features)
    drawing = {}
    drawing_path = CONTENT / "drawing.generated.json"
    if drawing_path.exists():
        drawing = json.loads(drawing_path.read_text())
    if args.experiments:
        drawing["arms"] = build_arms(args.experiments)
        drawing["model_search"] = build_model_search(args.experiments)
    if args.export:
        drawing["gallery"] = build_gallery(args.export, args.psql_database)
    drawing_path.write_text(json.dumps(drawing, indent=1, ensure_ascii=False) + "\n")
    print("drawing:", {k: len(v) for k, v in drawing.items()})
    return 0


if __name__ == "__main__":
    sys.exit(main())
