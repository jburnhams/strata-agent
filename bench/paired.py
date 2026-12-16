#!/usr/bin/env python3
"""Paired comparison of judged runs by PR. Usage: paired.py BASE_RUN ARM_RUN [ARM_RUN ...]   (each a -je folder)

Recall of a PR = known true issues the run's findings cover / known true issues (the same quantity by_language.py sums); precision = findings
that matched a true issue or are novel true / findings. Differences are over the PRs both runs reviewed (a skipped PR has no findings file, so it
is out), the paired t is mean / (sd / sqrt(n)). Cost is at Ember's list price (the free spell counts as its price after it ends)."""
import collections
import glob
import json
import math
import os
import sys

RB = os.environ.get("REVIEWBENCH", os.path.expanduser("~/code/reviewbench"))
from statistics import mean, stdev


def golden_tp(pr_key):
    g = json.load(open(glob.glob(f"{RB}/golden/{pr_key}*.json")[0]))["findings"]
    return sum(1 for f in g if f.get("tp_fp") == "tp")


def per_pr(run):
    d = json.load(open(f"{run}/scoring/results.details.json"))
    out = {}
    for pr in d:
        key = pr["pr_key"]
        covered = {i for c in pr["candidate_findings"] for i in c.get("covered_golden_indices", [])}
        tp = golden_tp(key)
        cand = pr["candidate_findings"]
        good = sum(1 for c in cand if c["status"] in ("matched_tp", "novel_tp"))
        out[key] = dict(tp=tp, got=len(covered), cand=len(cand), good=good)
    for f in glob.glob(f"{run}/findings/*.json"):
        base = os.path.basename(f)[:-5]
        u = json.load(open(f)).get("usage", {})
        if "skipped" in u or not u.get("prompt_tokens"):
            continue
        cost = u["cost_usd"]
        if cost == 0:
            cost = ((u["prompt_tokens"] - u["cached_tokens"]) * 0.07 + u["cached_tokens"] * 0.002 + u["completion_tokens"] * 0.35) / 1e6
        key = next((k for k in out if base.startswith(k) or k.startswith(base)), None)
        if key:
            out[key].update(turns=u["turns"], cost=cost, ptok=u["prompt_tokens"], ctok=u["cached_tokens"], otok=u["completion_tokens"])
    return out


def t_stat(xs):
    if len(xs) < 3:
        return float("nan")
    sd = stdev(xs)
    return mean(xs) / (sd / math.sqrt(len(xs))) if sd else float("inf") if mean(xs) else 0.0


def summary(rows, label):
    rows = [r for r in rows if "turns" in r]
    tp = sum(r["tp"] for r in rows)
    got = sum(r["got"] for r in rows)
    cand = sum(r["cand"] for r in rows)
    good = sum(r["good"] for r in rows)
    macro = mean(r["got"] / r["tp"] for r in rows if r["tp"]) if any(r["tp"] for r in rows) else 0
    ptok = sum(r["ptok"] for r in rows)
    print(f"{label:28s} n={len(rows):3d} recall {100*got/max(tp,1):5.1f}% (macro {100*macro:5.1f}%) precision {100*good/max(cand,1):5.1f}% findings {cand/len(rows):4.1f}/PR  "
          f"turns {mean(r['turns'] for r in rows):5.1f} cost ${mean(r['cost'] for r in rows):.4f} req {ptok/max(sum(r['turns'] for r in rows),1)/1000:5.1f}k cache {100*sum(r['ctok'] for r in rows)/max(ptok,1):3.0f}% tokens/PR {ptok/len(rows)/1000:6.0f}k in {sum(r['otok'] for r in rows)/len(rows)/1000:4.1f}k out")


def main():
    runs = [r.rstrip("/") for r in sys.argv[1:]]
    data = {r: per_pr(r) for r in runs}
    base = data[runs[0]]
    for r in runs:
        summary(list(data[r].values()), os.path.basename(r))
    print()
    for r in runs[1:]:
        both = [k for k in base if k in data[r] and "turns" in base[k] and "turns" in data[r][k]]
        print(f"{os.path.basename(r)} vs {os.path.basename(runs[0])}  ({len(both)} PRs reviewed by both)")
        for name, fn in [
            ("recall (points)", lambda k: 100 * (data[r][k]["got"] / data[r][k]["tp"] - base[k]["got"] / base[k]["tp"]) if base[k]["tp"] else None),
            ("precision (points)", lambda k: 100 * (data[r][k]["good"] / data[r][k]["cand"] - base[k]["good"] / base[k]["cand"]) if base[k]["cand"] and data[r][k]["cand"] else None),
            ("findings", lambda k: data[r][k]["cand"] - base[k]["cand"]),
            ("turns", lambda k: data[r][k]["turns"] - base[k]["turns"]),
            ("cost ($)", lambda k: data[r][k]["cost"] - base[k]["cost"]),
            ("input tokens (k)", lambda k: (data[r][k]["ptok"] - base[k]["ptok"]) / 1000),
        ]:
            xs = [v for k in both if (v := fn(k)) is not None]
            if xs:
                print(f"   {name:20s} mean {mean(xs):+9.3f}  t {t_stat(xs):+6.2f}  (n={len(xs)})")
        print()


if __name__ == "__main__":
    main()
