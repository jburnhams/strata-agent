#!/usr/bin/env python3
"""Composite review score. Usage: score.py RUN_DIR [REF_RUN_DIR]. See README.md for the definition."""
import json, glob, sys, os
from statistics import mean
REF = dict(cost=0.02, turns=8.0, req=20000.0)   # value at which that efficiency term scores 0.5
W = dict(cost=0.10, turns=0.06, req=0.04, cache=0.05)  # sums to 0.25; quality share is 0.75
def eff(x, ref): return 1 / (1 + x / ref)
def load(run):
    res = json.load(open(f'{run}/scoring/results.json'))['macro']['overall']
    P, R = res['grounded_precision'], res['grounded_recall']
    F1 = 2*P*R/(P+R) if P+R else 0
    rows = []
    for f in glob.glob(f'{run}/findings/*.json'):
        if os.path.basename(f).startswith('results'): continue
        u = json.load(open(f))['usage']
        if 'skipped' in u: continue
        if u['cost_usd'] == 0 and u['prompt_tokens']:  # Ember is free until 12-15: score it at its list price
            u = dict(u, cost_usd=((u['prompt_tokens'] - u['cached_tokens']) * 0.07 + u['cached_tokens'] * 0.002 + u['completion_tokens'] * 0.35) / 1e6)
        rows.append(u)
    n = len(rows)
    turns = mean(u['turns'] for u in rows); cost = mean(u['cost_usd'] for u in rows)
    ptok = sum(u['prompt_tokens'] for u in rows); cached = sum(u['cached_tokens'] for u in rows)
    allt = sum(u['turns'] for u in rows)
    req = ptok / allt  # mean input tokens per request (cached ones included)
    cache = cached / ptok if ptok else 0
    E = (W['cost']*eff(cost, REF['cost']) + W['turns']*eff(turns, REF['turns']) + W['req']*eff(req, REF['req']) + W['cache']*cache) / sum(W.values())
    score = F1 * (0.75 + 0.25*E)
    return dict(P=P, R=R, F1=F1, n=n, turns=turns, cost=cost, total_cost=sum(u['cost_usd'] for u in rows), req=req, cache=cache, E=E, score=score,
                findings=res['candidate_count'])
if __name__ == '__main__':
    for run in sys.argv[1:]:
        d = load(run)
        print(f"{os.path.basename(run.rstrip('/')):28s} P {d['P']:.1%} R {d['R']:.1%} F1 {d['F1']:.3f} | PRs {d['n']} find {d['findings']} turns {d['turns']:.1f} "
              f"$/PR {d['cost']:.4f} (total ${d['total_cost']:.2f}) req {d['req']/1000:.1f}k cache {d['cache']:.0%} | E {d['E']:.3f} SCORE {d['score']:.4f}")
