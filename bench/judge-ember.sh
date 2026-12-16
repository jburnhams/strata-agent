#!/usr/bin/env bash
# Usage: judge-ember.sh NAME  -> runs/NAME-je scored by Muse Ember, unbatched, 12 PRs at once
here="$(cd "$(dirname "$0")" && pwd)"; r="$here/runs/$1-je"
RB_REPOS="$here/work/judge-repos" RB_PRIORITY=high JUDGE_CONCURRENCY=12 STRATA_MODELS_URL=http://localhost:8366 "${REVIEWBENCH:-$HOME/code/reviewbench}"/runners/judge.sh "$r" muse-ember-1.1-api > "$r/judge.log" 2>&1
python3 "$here/score.py" "$r" 2>&1 | tee "$here/runs-$1-je.out"
