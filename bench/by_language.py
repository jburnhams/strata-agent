#!/usr/bin/env python3
"""Recall and findings by language for judged runs. Usage: by_language.py RUN_DIR [RUN_DIR ...] (each a -je folder)."""
import json, glob, sys, collections, os
RB = os.environ.get('REVIEWBENCH', os.path.expanduser('~/code/reviewbench'))
man = {f"{e['nwo'].replace('/', '_')}_{e['pr_number']}-{e['head'][:8]}": e['language'] for e in json.load(open(os.path.join(RB, 'corpus', 'manifest.json')))}
def stats(run):
    d = json.load(open(f'{run}/scoring/results.details.json'))
    tp = collections.Counter(); got = collections.Counter(); cand = collections.Counter(); good = collections.Counter(); prs = collections.Counter()
    for pr in d:
        lang = man.get(pr['pr_key'], 'unknown'); prs[lang] += 1
        g = json.load(open(glob.glob(f"{RB}/golden/{pr['pr_key']}*.json")[0]))['findings']
        covered = {i for c in pr['candidate_findings'] for i in c.get('covered_golden_indices', [])}
        tp[lang] += sum(1 for f in g if f.get('tp_fp') == 'tp'); got[lang] += len(covered)
        cand[lang] += len(pr['candidate_findings']); good[lang] += sum(1 for c in pr['candidate_findings'] if c['status'] in ('matched_tp', 'novel_tp'))
    return prs, tp, got, cand, good
runs = [(r, stats(r)) for r in sys.argv[1:]]
langs = sorted({l for _, s in runs for l in s[0]})
print('language'.ljust(18), 'PRs', *[r.rstrip('/').split('/')[-1][:14].ljust(24) for r, _ in runs])
for l in langs:
    row = [l.ljust(18), str(runs[0][1][0].get(l, 0)).rjust(3)]
    for r, (prs, tp, got, cand, good) in runs:
        row.append(f"R {got[l]:>2}/{tp[l]:<3}={100*got[l]/max(tp[l],1):4.0f}%  P {100*good[l]/max(cand[l],1):3.0f}% n{cand[l]:<3}".ljust(24))
    print(*row)
