"""The model client every command uses: each request goes to strata-models or an ACP agent by its model id."""

import json
from collections.abc import Sequence
from typing import Any

from strataagent import db, llm, planvalue, settings
from strataagent.acp import AcpClient, is_agent_id
from strataagent.acp_gate import Places
from strataagent.armodds import Cost, Odds


def effective_cost(direct: llm.StrataModelsClient) -> Cost:
    """What calls already made would be worth now: their list price, as recorded or asked of strata-models, over today's plan value."""

    def cost(model: str, calls: Sequence[llm.LlmUsage]) -> float | None:
        price_name = settings.acp_list_price_name(model)
        worth = planvalue.multiplier(model, price_name)  # read each time: a long-lived worker sees each refresh
        if worth is None:
            # Not over a plan: what was charged, where anything was.
            charged = sum(c.cost_usd for c in calls)
            return charged or None
        listed = sum(c.list_cost_usd or 0.0 for c in calls if not c.unpriced_steps and c.list_cost_usd is not None)
        unpriced = [c for c in calls if c.unpriced_steps or c.list_cost_usd is None]
        if unpriced:
            # A record sums a turn's steps: priced as that many average requests, so a long prompt's tier is not crossed by the sum.
            steps: list[llm.LlmUsage] = []
            for c in unpriced:
                n = max(1, c.model_steps)
                each = c.model_copy(
                    update={
                        name: getattr(c, name) // n for name in ("tokens_in", "tokens_out", "cache_read", "cache_write")
                    }
                )
                steps.extend([each] * n)
            got = direct.list_cost(price_name, steps)
            if got is None:
                return None
            listed += got
        return listed / worth

    return cost


def make_client(*args: Any, backend: str | None = None, **kwargs: Any) -> llm.LlmClient:
    """`args` are `llm.StrataModelsClient`'s: it serves every strata-models id. An agent id (`agy/<model>`, `provider/model`)
    goes to an ACP agent; with `backend` (else `llm_backend`) `acp`, so do the ids `acp_models` names."""
    direct = llm.StrataModelsClient(*args, **kwargs)
    timeout = max(float(kwargs.get("timeout") or 0), 1800.0)
    return AcpClient(
        settings.acp_models() if (backend or settings.llm_backend()) == "acp" else {},
        fallback=direct,
        command=settings.acp_command(),
        agy_command=settings.acp_agy_command(),
        claude_command=settings.acp_claude_command(),
        codex_command=settings.acp_codex_command(),
        groups=settings.acp_groups(),
        reserve=settings.acp_reserve_percent(),
        explore=settings.acp_explore_share(),
        default_efforts=[e for e in settings.review_effort_paid().split("|") if e],
        places=Places(settings.acp_concurrency()),
        timeout=timeout,
        odds=Odds(db.session, effective_cost(direct)),
        pricer=lambda model, steps: direct.list_cost(settings.acp_list_price_name(model), steps),
        multiplier=lambda model: planvalue.multiplier(model, settings.acp_list_price_name(model)),
    )


def over_acp(model: str) -> bool:
    """Whether a model id is one only an agent can serve: an agent id or an `acp-` group, which strata-models does not know."""
    name = llm.split_fallback(model)[0].partition(":")[0]
    return is_agent_id(name) or name in settings.acp_groups()


def ask_json(prompt: str, model: str, schema: dict[str, Any], client: llm.LlmClient | None = None) -> str:
    """One question to an agent, for a JSON answer. ACP has no structured output, so the schema goes in the prompt and the
    caller reads the object out of the text."""
    client = client or make_client(base_url=settings.models_url())
    asked = f"{prompt}\n\nAnswer with only a JSON object that matches this schema:\n{json.dumps(schema)}"
    return client.complete(
        llm.LlmRequest(model=model, priority="low", messages=[{"role": "user", "content": asked}])
    ).text
