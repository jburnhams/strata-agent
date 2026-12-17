#!/usr/bin/env bash
# Usage: fill4.sh SET NAME MODEL PAR [CODE]  -- review only the PRs of the set that have no ok result in runs/NAME, then judge with Ember
set -uo pipefail
set_="$1"; name="$2"; model="$3"; par="$4"
here="$(cd "$(dirname "$0")" && pwd)"; code="${5:-$(cd "$here/.." && pwd)}"; run="$here/runs/$name"
export RB_WORK="$run/.work"
if [ "$set_" = dev ] || [ "$set_" = dev2 ] || [ "$set_" = lang ] || [ "$set_" = tsp ] || [ "$set_" = big ] || [ "$set_" = held ]; then idx="$(python3 -c "print(' '.join(map(str,__import__('json').load(open('$here/$set_-indices.json')))))")"; flag="--set full"; else idx="$(seq 0 24)"; flag="--set test"; fi
missing=""; for i in $idx; do grep -q "ok:" "$run/reviewer-$i.log" 2>/dev/null || missing="$missing $i"; done
echo "missing:$missing"
one() { i="$1"; home="$run/.home/$i"; mkdir -p "$home"; : > "$run/reviewer-$i.log"
  STRATA_AGENT_HOME="$home" STRATA_MODELS_URL=http://localhost:8366 RB_AGENT=strata-agent \
  "${REVIEWBENCH:-$HOME/code/reviewbench}"/runners/run-local.sh "$run" $flag --pr "$i" -- uv run --project "$code" --locked --no-dev strata-agent review bench ${EXTRA:-} --model "$model" >> "$run/reviewer-$i.log" 2>&1; }
export -f one; export run model RB_WORK here code flag
[ -n "$missing" ] && echo $missing | tr ' ' '\n' | xargs -P "$par" -I{} bash -c 'one {}'
mkdir -p "$here/runs/$name-je"; ln -sfn "../$name/findings" "$here/runs/$name-je/findings"
rm -rf "$here/runs/$name-je/scoring"
"$here/judge-ember.sh" "$name"
