"""The model client every command uses, chosen by the `llm_backend` setting."""

from typing import Any

from strataagent import llm, settings
from strataagent.acp import AcpClient


def make_client(*args: Any, **kwargs: Any) -> llm.LlmClient:
    """`args` are `llm.StrataModelsClient`'s: it is the client, or the ACP client's fallback."""
    direct = llm.StrataModelsClient(*args, **kwargs)
    if settings.llm_backend() != "acp":
        return direct
    timeout = max(float(kwargs.get("timeout") or 0), 1800.0)
    return AcpClient(
        settings.acp_models(),
        fallback=direct,
        command=settings.acp_command(),
        agy_command=settings.acp_agy_command(),
        timeout=timeout,
    )
