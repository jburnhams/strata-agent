# Sending a model's thinking back

A model that thinks before each tool call works better when the next turn holds what it thought. strata-models returns the thinking behind an answer as one
opaque field on the assistant message (`reasoning_state`) and gives it back to the vendor when the message comes with it; which vendors take it is the table in
strata-models' `docs/reasoning.md`. `src/strataagent/thinking.py` is this side of it.

- **Sent back in every run**, wherever the model returns it (agent-design `spec/tools.md`, rule 2). A half-and-half trial ran from 2026-12-28 to 2026-12-31
  and ended with nothing to read: in 14 days no finished run on either side was on a model that returned thinking. Its setting and `strata-agent thinking`
  are gone; `runs.resend_thinking` keeps what the rows made then drew, and nothing writes it.
- **What is recorded**, on `runs`: `thinking_returned` (turns whose answer came with thinking) and `thinking_sent` (turns whose request carried any). Each
  `llm_response` event has `thinking_sent` (how many earlier turns' thinking the request carried) and `thinking_kept`.
- It needs a strata-models that returns the field; with an older one nothing is sent.
- **When the history changes, thinking goes.** Claude's newest models refuse thinking whose system prompt, tools or earlier messages are not those it was written
  after. Each kept answer has a hash of what the model had read; when it no longer fits (a result stubbed after an overflow, a one-turn image evicted, other tools in a follow-up run),
  the thinking of that turn and all before it is dropped for good. So a run that looks at an image every turn carries little.
- **A switch to a larger model drops it all** (`docs/review.md`, context limits): no other model can take it.
- The tool list no longer changes during a run (`review_tool_reveal`, `docs/review.md`), which would have dropped it too.
- Gemini's signature on a tool call is separate (`thought_signature`): Gemini requires it, so it is always sent.

## ACP agents

OpenCode, Antigravity, Claude Code and Codex keep their own conversation, thinking included, for as long as their process lives, and `acp.py` sends them only
what is new; the setting does not touch them. The thinking is lost when the conversation moves to a new process, which starts from a text transcript: for a resumed or continued run, when another worker takes the run, and when a group moves on to its next member. No field in ACP carries it.
