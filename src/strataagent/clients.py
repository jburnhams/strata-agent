"""The model client every command uses: each request goes to strata-models or an ACP agent by its model id."""

from typing import Any

from strataagent import llm, settings
from strataagent.acp import AcpClient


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
        timeout=timeout,
    )
