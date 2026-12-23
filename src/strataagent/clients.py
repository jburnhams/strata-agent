"""The model client every command uses, chosen by the `llm_backend` setting."""

from typing import Any

from strataagent import llm, settings
from strataagent.acp import AcpClient


def make_client(*args: Any, backend: str | None = None, **kwargs: Any) -> llm.LlmClient:
    """`args` are `llm.StrataModelsClient`'s: it is the client, or the ACP client's fallback. `backend` overrides `llm_backend`."""
    direct = llm.StrataModelsClient(*args, **kwargs)
    if (backend or settings.llm_backend()) != "acp":
        return direct
    timeout = max(float(kwargs.get("timeout") or 0), 1800.0)
    return AcpClient(
        settings.acp_models(),
        fallback=direct,
        command=settings.acp_command(),
        agy_command=settings.acp_agy_command(),
        timeout=timeout,
    )
