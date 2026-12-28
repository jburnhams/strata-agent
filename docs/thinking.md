# Sending a model's thinking back

A model that thinks before each tool call works better when the next turn holds what it thought. strata-models returns the thinking behind an answer as one
opaque field on the assistant message (`reasoning_state`) and gives it back to the vendor when the message comes with it; which vendors take it is the table in
strata-models' `docs/reasoning.md`. `src/strataagent/thinking.py` is this side of it.

- **Off by default.** `strata-agent set resend_thinking true` (or `STRATA_AGENT_RESEND_THINKING=true` for one process) turns it on, for every run on the
  strata-models back end, live ones included. Turning it off removes it from live runs at their next turn. It needs a strata-models that returns the field;
  with an older one nothing changes.
- **Why off:** the vendors bill replayed thinking as input, and nobody has measured what it does to our reviews. To measure: run `review bench` with and
  without it (the output records `resend_thinking` and `effort`), and read `thinking_sent` (turns whose thinking the request carried) and `thinking_kept` beside
  the usage in each `llm_response` event.
- **When the history changes, thinking goes.** Claude's newest models refuse thinking whose system prompt, tools or earlier messages are not those it was written
  after. Each kept answer has a hash of what the model had read; when it no longer fits (compaction, a one-turn image evicted, other tools in a follow-up run),
  the thinking of that turn and all before it is dropped for good. So a run that looks at an image every turn, or compacts often, carries little.
- The tool list no longer changes during a run (`review_tool_reveal`, `docs/review.md`), which would have dropped it too.
- Gemini's signature on a tool call is separate (`thought_signature`): Gemini requires it, so it is always sent.

## ACP agents

OpenCode, Antigravity, Claude Code and Codex keep their own conversation, thinking included, for as long as their process lives, and `acp.py` sends them only
what is new; the setting does not touch them. The thinking is lost when the conversation moves to a new process, which starts from a text transcript: after
compaction, for a resumed or continued run, when another worker takes the run, and when a group moves on to its next member. No field in ACP carries it.
