#!/usr/bin/env python3
"""Results by PR size. Usage: bysize.py BASE_RUN ARM_RUN [...]  (each a -je folder). Size = diff characters and changed files of the PR, which `review bench` writes into each findings file (`diff_chars`, `files`) since 2026-12-16; runs made before then have no sizes and give no rows."""
import glob, json, os, sys
from statistics import mean, stdev
import math
sys.path.insert(0, os.path.dirname(__file__))
from paired import per_pr, t_stat

def sizes(run):
    out = {}
    src = run.replace('-je', '')
    for f in glob.glob(f"{src}/findings/*.json"):
        d = json.load(open(f))
        out[os.path.basename(f)[:-5]] = (d.get('diff_chars') or 0, len(d.get('files') or []) if isinstance(d.get('files'), list) else (d.get('files') or 0))
    return out

def keyed(run):
    rows = per_pr(run)
    sz = sizes(run)
    out = {}
    for k, r in rows.items():
        s = next((v for b, v in sz.items() if b.startswith(k) or k.startswith(b)), None)
        out[k] = (r, s)
    return out

runs = sys.argv[1:]
data = {r: keyed(r) for r in runs}
base = data[runs[0]]
keys = [k for k in base if all(k in data[r] for r in runs) and base[k][1] and base[k][1][0]]
chars = sorted(base[k][1][0] for k in keys)
edges = [chars[int(len(chars) * q)] for q in (0.25, 0.5, 0.75)]
def bucket(c):
    return sum(c > e for e in edges)
names = [f"<= {edges[0]//1000}k", f"{edges[0]//1000}-{edges[1]//1000}k", f"{edges[1]//1000}-{edges[2]//1000}k", f"> {edges[2]//1000}k"]
print("PRs", len(keys), "diff chars quartile edges", edges)
for b in range(4):
    ks = [k for k in keys if bucket(base[k][1][0]) == b]
    if not ks:
        print(f"{names[b]:>9s} n= 0 (no PRs in this bucket)")
        continue
    files = mean(base[k][1][1] for k in ks)
    tp = mean(base[k][0]['tp'] for k in ks)
    line = f"{names[b]:>9s} n={len(ks):2d} files~{files:4.0f} known issues~{tp:4.1f} |"
    for r in runs:
        got = sum(data[r][k][0]['got'] for k in ks); t = sum(data[r][k][0]['tp'] for k in ks)
        line += f" {os.path.basename(r)[:-3][:22]:>22s} {100*got/max(t,1):5.1f}%"
    print(line)
    for r in runs[1:]:
        diffs = [100 * (data[r][k][0]['got'] - base[k][0]['got']) / max(base[k][0]['tp'], 1) for k in ks]
        print(f"{'':>9s} {os.path.basename(r)[:-3]} vs {os.path.basename(runs[0])[:-3]}: mean {mean(diffs):+6.1f} points  t {t_stat(diffs):+5.2f}")
