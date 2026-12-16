#!/usr/bin/env bash
# Usage: rejudge8.sh NAME -- judge runs/NAME-je again with up to 10 tries: a PR with many findings fails the matcher's JSON now and then, and a retry resumes from the checkpoint.
here="$(cd "$(dirname "$0")" && pwd)"; r="$here/runs/$1-je"
for t in 1 2 3 4 5 6 7 8 9 10; do
  [ -s "$r/scoring/results.json" ] && break
  RB_REPOS="$here/work/judge-repos" RB_PRIORITY=high JUDGE_CONCURRENCY=12 STRATA_MODELS_URL=http://localhost:8366 "${REVIEWBENCH:-$HOME/code/reviewbench}"/runners/judge.sh "$r" muse-ember-1.1-api > "$r/judge-retry-b$t.log" 2>&1
done
python3 "$here/score.py" "$r" | tee "$here/runs-$1-je.out"
