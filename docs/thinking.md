# Sending a model's thinking back

A model that thinks before each tool call works better when the next turn holds what it thought. strata-models returns the thinking behind an answer as one
opaque field on the assistant message (`reasoning_state`) and gives it back to the vendor when the message comes with it; which vendors take it is the table in
strata-models' `docs/reasoning.md`. `src/strataagent/thinking.py` is this side of it.

- **On for half of the runs (owner, 2026-12-28), to see what it does.** Setting `resend_thinking`: `half` (default) draws each new run's answer from its id,
  `true` is every run, `false` none. The vendors bill replayed thinking as input, and nobody has measured what it does to our work.
- **A run keeps what it began with**, whatever the setting says later, and so does a run that carries on its conversation: a retry, a continued run, a fork, a
  follow-up review. One that carries on a run from before the split sends none and is in neither half. To stop it for new runs, `strata-agent set resend_thinking false`.
- **What is recorded**, on `runs`: `resend_thinking` (null for a run from before the split, which sends none), `thinking_returned` (turns whose answer came with
  thinking, in both halves) and `thinking_sent` (turns whose request carried any). They are in the API's run too. The `run_started` event has the draw, and each
  `llm_response` event `thinking_sent` (how many earlier turns' thinking the request carried) and `thinking_kept`.
- **`strata-agent thinking [--days 14] [--json]` compares the halves** for each kind of work and model: runs, how many ended done, turns, tokens, list cost,
  findings. Only models that returned thinking to some run count; on the others, ACP agents among them, the halves are the same. Findings are counted, not
  judged, and with few runs a difference is chance.
- `review bench` records how many of a review's agent runs sent it (`usage.thinking_sent_runs`) and how many were drawn to
  (`usage.resend_thinking_runs`), of `usage.agent_runs`; set the setting to `true` or `false` to
  compare on fixed pull requests.
- It needs a strata-models that returns the field; with an older one nothing is sent.
- **When the history changes, thinking goes.** Claude's newest models refuse thinking whose system prompt, tools or earlier messages are not those it was written
  after. Each kept answer has a hash of what the model had read; when it no longer fits (compaction, a one-turn image evicted, other tools in a follow-up run),
  the thinking of that turn and all before it is dropped for good. So a run that looks at an image every turn, or compacts often, carries little.
- The tool list no longer changes during a run (`review_tool_reveal`, `docs/review.md`), which would have dropped it too.
- Gemini's signature on a tool call is separate (`thought_signature`): Gemini requires it, so it is always sent.

## ACP agents

OpenCode, Antigravity, Claude Code and Codex keep their own conversation, thinking included, for as long as their process lives, and `acp.py` sends them only
what is new; the setting does not touch them. The thinking is lost when the conversation moves to a new process, which starts from a text transcript: after
compaction, for a resumed or continued run, when another worker takes the run, and when a group moves on to its next member. No field in ACP carries it.
