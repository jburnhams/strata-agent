"""What a plan's use really costs: the list price over what mypriors.com says one dollar of the plan buys.

`refresh` (a daily timer) asks each CLI which plan it is on and mypriors for the figure of each model on it, and keeps both in
`plan-value.json`. A part that cannot be read keeps what was read before. `multiplier` is what everything else asks: None for an
agent with no plan here (OpenCode's free and Go models) or a model mypriors does not list, whose cost is then not known."""

import datetime
import json
import logging
import os
import re
import subprocess
import urllib.request
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, cast

log = logging.getLogger(__name__)

SOURCE = "https://mypriors.com/api/v1/subsidies"  # no key; asks to be credited (docs/review.md does)
PLAN_OF_AGENT = {"claude-code": "claude", "codex": "codex", "agy": "google", "google-ai-plan": "google"}
CLAUDE_PLANS = {"pro": "Claude Pro", "max_5x": "Claude Max 5x"}  # `planTier`, else `subscriptionType`
CODEX_PLANS = {"plus": "ChatGPT Plus", "pro": "ChatGPT Pro 20x", "prolite": "ChatGPT Pro 10x"}  # `plan_type`
ALIASES = {"gemini-helium": "gemini-4-helium"}  # our name for a model to mypriors'


def path() -> Path:
    return Path(os.environ.get("STRATA_AGENT_HOME") or Path.home() / ".strata-agent") / "plan-value.json"


def read() -> dict[str, Any]:
    """What the last `refresh` kept, or empty."""
    try:
        return cast(dict[str, Any], json.loads(path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def model_id(price_name: str) -> str:
    """mypriors' id for the name strata-models prices a model under: `claude-haiku-5-5-api` is `claude-haiku-5.5`."""
    name = re.sub(r"-(\d+)-(\d+)$", r"-\1.\2", price_name.removesuffix("-api"))
    return ALIASES.get(name, name)


def multiplier(agent_model: str, price_name: str, kept: Mapping[str, Any] | None = None) -> float | None:
    """The dollars of list-price use that one dollar of the plan behind `agent_model` buys, or None where that is not known."""
    plan = PLAN_OF_AGENT.get(agent_model.partition("/")[0])
    if plan is None:
        return None
    got = (read() if kept is None else kept).get("plans", {}).get(plan, {}).get("models", {}).get(model_id(price_name))
    return float(got) if got else None


def claude_plan(command: str = "claude") -> str:
    out = subprocess.run([command, "auth", "status"], capture_output=True, text=True, timeout=60, check=True).stdout  # noqa: S603
    got = cast(dict[str, Any], json.loads(out))
    tier = str(got.get("planTier") or got.get("subscriptionType") or "")
    if tier not in CLAUDE_PLANS:
        raise ValueError(f"claude says its plan is {tier!r}, which has no price here")
    return CLAUDE_PLANS[tier]


def codex_plan() -> str:
    """The plan in the newest session log that names one: Codex writes it with every response, while its sign-in token goes stale."""
    root = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    for log_file in sorted(root.glob("**/rollout-*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
        found = re.findall(r'"plan_type":\s*"([^"]+)"', log_file.read_text(encoding="utf-8", errors="replace"))
        if found:
            if found[-1] not in CODEX_PLANS:
                raise ValueError(f"codex says its plan is {found[-1]!r}, which has no price here")
            return CODEX_PLANS[found[-1]]
    raise ValueError("no recent codex session log names a plan")


def fetch() -> dict[str, dict[str, float]]:
    """Plan name to model id to dollars of use a dollar, from mypriors."""
    request = urllib.request.Request(SOURCE, headers={"User-Agent": "strata-agent"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - the constant above
        got = cast(dict[str, Any], json.load(response))
    return {
        str(plan["name"]): {str(m["id"]): float(m["valuePerDollar"]) for m in plan["models"] if m.get("valuePerDollar")}
        for company in got["companies"]
        for plan in company["plans"]
    }


def refresh(
    google_plan: str,
    *,
    claude: Callable[[], str] = claude_plan,
    codex: Callable[[], str] = codex_plan,
    source: Callable[[], dict[str, dict[str, float]]] = fetch,
    now: datetime.datetime | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """Read each plan and its figures, keep what was read, and say which of the problems are new since the last time (the
    ones worth an alert). Google's plan is the `acp_google_plan` setting: neither of its CLIs says which it is."""
    kept = read()
    at = (now or datetime.datetime.now(datetime.UTC)).isoformat(timespec="seconds")
    problems: dict[str, str] = {}
    values: dict[str, dict[str, float]] = {}
    try:
        values = source()
    except Exception as e:  # whatever went wrong, what was read before stands
        problems["mypriors"] = f"could not read mypriors: {e}"
    plans = dict(cast(dict[str, Any], kept.get("plans", {})))
    readers: dict[str, Callable[[], str]] = {"claude": claude, "codex": codex, "google": lambda: google_plan}
    for key, reader in readers.items():
        before = cast(dict[str, Any], plans.get(key, {}))
        try:
            name = reader()
        except Exception as e:
            problems[key] = f"could not read the {key} plan: {e}"
            name = str(before.get("name") or "")
        if not values or not name:
            continue
        if name not in values:
            problems[f"{key}-price"] = f"mypriors has no plan called {name!r}"
            continue
        plans[key] = {"name": name, "models": values[name], "read": at}
    out = {"checked": at, "plans": plans, "problems": problems}
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(out, indent=1, sort_keys=True), encoding="utf-8")
    temporary.replace(target)
    known = cast(dict[str, str], kept.get("problems", {}))
    return out, [text for key, text in problems.items() if key not in known]
