"""Single questions to an agent: which ids go over ACP, and how the schema is asked for."""

from typing import Any

from strataagent import clients, llm


class Recorder:
    def __init__(self) -> None:
        self.seen: list[llm.LlmRequest] = []

    def complete(self, req: llm.LlmRequest) -> llm.LlmResponse:
        self.seen.append(req)
        return llm.LlmResponse(text='{"ok": true}')


def test_groups_and_agent_ids_go_over_acp() -> None:
    assert clients.over_acp("acp-small")
    assert clients.over_acp("agy/gemini-helium")
    assert not clients.over_acp("free")
    assert not clients.over_acp("claude-haiku-5-5-api")


def test_schema_goes_in_the_prompt() -> None:
    client: Any = Recorder()
    assert clients.ask_json("Is it clear?", "acp-small", {"type": "object"}, client=client) == '{"ok": true}'
    sent = client.seen[0]
    assert sent.model == "acp-small"
    assert sent.messages[0]["content"].startswith("Is it clear?")
    assert '{"type": "object"}' in sent.messages[0]["content"]
