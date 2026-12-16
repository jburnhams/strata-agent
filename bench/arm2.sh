#!/usr/bin/env bash
# Usage: arm2.sh SET NAME "EXTRA ARGS" PAR [CODE]  -- review the set's PRs into runs/NAME (fill4.sh), judge with Ember (rejudge8.sh) and score. EXTRA is passed to `review bench` as given (e.g. "--profile extended").
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
set_="$1"; name="$2"; extra="$3"; par="${4:-8}"; code="${5:-$(cd "$here/.." && pwd)}"
mkdir -p "$here/runs/$name/.work"
seed="$here/runs/lang-base/.work/repos"; [ "$set_" = big ] && seed="$here/runs/big-seed/.work/repos"; [ "$set_" = held ] && seed="$here/runs/held-seed/.work/repos"
[ -d "$here/runs/$name/.work/repos" ] || cp -a --reflink=auto "$seed" "$here/runs/$name/.work/repos"
EXTRA="$extra" "$here/fill4.sh" "$set_" "$name" free:muse-ember-1.1-api "$par" "$code" > "$here/fill-$name.out" 2>&1
"$here/rejudge8.sh" "$name" > /dev/null 2>&1
python3 "$here/score.py" "$here/runs/$name-je" | tee "$here/runs-$name-je.out"
