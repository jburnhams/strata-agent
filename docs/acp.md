# Model turns over ACP (`llm_backend=acp`)

strata-agent can take its model turns from an [ACP](https://agentclientprotocol.com) agent, `opencode acp` or `agy acp`, on that
agent's own plan sign-in, in place of strata-models. It applies to every job that goes through `llm.LlmClient`: agent runs, reviews, judges, lessons,
stories, diagrams. Embeddings and other non-chat calls stay on strata-models.

## Turning it on

| Setting | Meaning | Default |
|---|---|---|
| `llm_backend` | `strata-models` or `acp` | `strata-models` |
| `review_llm_backend` | the same, for `strata-agent review` alone (poll, run, @mentions, follow-ups); empty follows `llm_backend` | empty |
| `acp_models` | `requested=agent-model` pairs; `*` is every other id; the value `strata-models` keeps an id there | `*=google-ai-plan/gemini-helium` |
| `acp_google_plan` | the Google AI plan behind agy and OpenCode, by its mypriors name | `Google AI Pro` |
| `acp_list_prices` | `agent-model=price-name` pairs for list cost (below); a model not named is priced under its own name | Claude and Gemini 4 names |
| `acp_command` | OpenCode's executable | `opencode` |
| `acp_agy_command` | Antigravity's executable | `agy` |

Sign the agent in first (`opencode`, then `/connect`), as the user the services run as. An agent model id
(such as `--model google-ai-plan/gemini-helium`) goes to an agent whatever `acp_models` says: `agy/<model>` to Antigravity
(`agy/gemini-helium`), `google-ai-plan/` and `opencode/` ids to OpenCode. The two can be compared as `a|b` alternatives of `review_model`.
A job that asks for no reasoning effort gets `low` from either agent, so the two are like for like.

## What differs between the agents

One client (`acp.py`) serves both; `acp_agents.py` holds the differences.

| | OpenCode | Antigravity |
|---|---|---|
| system prompt | its agent configuration (replaces its own) | `AGENTS.md` of an empty workspace (added to its own) |
| own tools | denied by permissions | refused by a `PreToolUse` hook; a run of one stops the turn |
| usage per turn | read from its server after the step | reported over ACP as it goes, with its own hidden steps |

Antigravity reads each tool's schema before calling it and keeps its own long prompt (about 13,000 tokens), and adds the user's
global rules (`~/.gemini/config/GEMINI.md`).

## How a turn works

The engine still owns the loop, tools, gates and budgets. The agent is started with our system prompt, every tool of its own denied,
and our tools offered over MCP. A tool call it makes is held and returned as the turn's `tool_calls`; the engine runs the tool and
the result answers the held call. A request whose history the agent has not seen (compaction, a resumed run, a second process) starts
a new agent with the history written out.

## Several calls in one turn

A turn is whatever calls arrive together. Claude Code and Codex run an MCP tool beside others only when it is marked
`readOnlyHint`; without the mark every call was its own turn. The engine names the tools that are safe side by side
(`ToolGroup.parallel_names`: read-only, which is `ToolSpec`'s default, or `ToolSpec.parallel` for a write that touches only its own item) and the MCP server marks
those. Antigravity sends one call at a time whatever the mark says, each after the last is answered, though the model asked for them
together. So on a response's first call the whole response is read from agy's log
(`~/.gemini/antigravity-cli/brain/<session>/.system_generated/logs/transcript_full.jsonl`), returned as one turn, and each later
call is answered as it arrives. That format is agy's own: if it cannot be read (a warning is logged) each call is a turn again.
The tools a run repeats also take a list (`tools.with_many`):
`Read reads`, `Grep patterns`, `InspectImage images`, `ReportProblem problems`, `Retrospect learnings`, and in a round review
`ShowRound`, `Screenshot`, `ShowKey`, `Listen`, `Solve` (`rounds`) and `Attempt attempts`.

## What is recorded, compared with strata-models

Kept per turn: response text, tool calls and arguments, tool results, stop reason, model, input, output and cache-read tokens
(read from the agent's server once the step is over; reasoning tokens are counted as output).

Not available: money cost (a plan bills none, so `max_cost_usd` never stops a run; see "List cost and limits"), `max_tokens`, temperature, a forced
`tool_choice`, batch priority (`normal` and `low` turns are taken at once), and a group's model preference.

## When the allowance is spent

Work sent to an agent never moves to strata-models. The plan's used-up message (not a passing rate limit) marks the whole harness
(OpenCode, agy, Claude Code or Codex) as spent, and the call waits. While it is marked, one call every 10 minutes tries it, across
every process on the machine (`~/.strata-agent/acp-spent/`); the first that succeeds clears the mark.
A run the worker picked from its queue goes back to `queued` while it waits, as does a review's stage run taken from the review
queue (`docs/review.md`). A sub-agent goes back to `queued` too, with its parent `waiting_tool` on the `SpawnSubagent` call until it is due. A run a harness or a person drives inline, and its sub-agents, wait in place and renew their lease. After `stranded_after_s` (an hour) it is listed on the System page (`GET /api/runs/stranded`).

A run waiting in place keeps its process (a review run by hand, for one); a slot stopped by its time limit is taken again later.

## Turns at once

`acp_concurrency` (`claude-code=4,codex=3`) limits how many turns a harness or agent id works on at once, over every process on the machine, as
strata-models does per model. A group passes a full agent over, except the one a run's conversation is on, which it waits for. A conversation
waiting on a tool result holds no place, so an author waiting on its own review cannot deadlock it.

## Before turning it on

- The provider's terms apply to everything sent. Google's plan sign-in logs prompts and responses, may have people review them, and
  may train on them: that includes the code of private repositories under review.
- Each conversation is an agent process. `review_workers` bounds how many run at once.

## What is recorded

Each turn's event also has `model_seconds`: from the agent having its tools' results (or its prompt) to the last thing it says. Our tools run between turns, so the machine's load on them is not in it; a tool's own time is `seconds` on its `tool_result` event. The agent's own overhead and the network are in it.

Money charged is always zero: a plan bills nothing (the list cost is below). Each turn's `llm_response` event holds the model, the reasoning effort the agent
was set to, and its tokens: in, out, cache read and write, the thinking part of the output, and how many model requests they cover.

## List cost and limits

What the use is worth in money paid is recorded beside it as `effective_cost_usd`: the list cost over the plan's value (`planvalue.py`, `docs/review.md`). The Google plan is the `acp_google_plan` setting.

A plan bills nothing, so each model request is also recorded at its **list cost** (agent-design `spec/keel/run-spec.md`
§3f): strata-models `POST /api/list-cost` prices the tokens from its own tables, under the name `acp_list_prices` gives the
agent's model. The run page shows it as "List cost (calculated)". It is for comparison only, and no budget reads it. A request
that nothing prices (no price for the model, or a strata-models without the endpoint) is counted and shown as unpriced, never
as $0. An agent that reports usage as it goes may fold several requests into one report, which then meets a long-context
rate as one request.

Money cannot stop such a run, so publish rule R23 asks for a turn limit and a token or time limit. Every run here has both
`max_turns` and `max_tokens_in` (`RunBudgets` defaults them; `max_seconds` is optional), so none can be admitted without.

## Choosing an agent for one job

Name an agent id as the job's model and it runs on that agent, whatever `llm_backend` says: `--model agy/gemini-helium`
(Antigravity) or `--model google-ai-plan/gemini-helium` (OpenCode). With the allowance spent the job waits, as above; any other error fails the call. It does
not move to another agent: name a group for that.

To compare the two on real reviews, give `review_model` both: `google-ai-plan/gemini-helium|agy/gemini-helium`. Each pull
request is drawn one and keeps it.

## Claude Code and Codex

`claude-code/<model>` (such as `claude-code/sonnet`) and `codex/<model>` (such as `codex/gpt-6-luna`) run on the Claude and
ChatGPT sign-ins through their ACP adapters, installed with
`npm install -g @agentclientprotocol/claude-agent-acp @agentclientprotocol/codex-acp`. They use the same plan limits as your own
sessions; API keys are removed from their environment so nothing is billed per token.

- Claude Code gets no built-in tools, no user or project settings, and only our MCP server; our system prompt replaces its own.
- Codex has its shell and add-ons turned off, a read-only sandbox, your MCP servers disabled, and our tools approved in
  advance. Its system prompt goes in as developer instructions, on top of its own, and it keeps a few built-ins (code mode,
  sub-agents), so it is less bare than the others.

Usage per step is read from each one's session log (`~/.claude/projects`, `~/.codex/sessions`).

## Thinking

An agent keeps its thinking while its process lives and loses it when the conversation moves to a new one: `docs/thinking.md`.

## Groups

`acp-small`, `acp-medium` and `acp-large` (`acp_groups`) are named like a model, by a job, `review_model` or `a|b` alternative,
and work whatever `llm_backend` says. `acp_models` can map to one (`*=acp-small`), so that ids
such as `free` fail over between agents too. A run goes to the group's OpenCode member first, since that plan has an allowance of its own.
The other agents are drawn at random weighted also by what each has found in code reviews, whoever is asking (`docs/review.md`), weighted by what each plan has left (the smaller of the 5-hour window and the week; a plan
that does not say gets the average of those that do):


- `>` in place of a comma starts a lower priority: `acp-sonnet=claude-code/sonnet>agy/claude-sonnet-5-5`. The members before
  it are ordered as above; those after are asked only when none of those can take the call (spent, at the reserve, failed or with
  no place free). A run already on a lower member stays there.
- A member whose harness is spent is passed over (Antigravity's Claude and Gemini models are marked apart, as their allowances are, and so is OpenCode Go (`opencode-go/…`)).
  Leave OpenCode Go's "Use balance" off, or it bills credit past the plan's limits. One that fails some other way (agent not starting or gone) is tried after the
  others for 10 minutes, and the next is tried; a later turn of a run picks up from the transcript. A context overflow is not a
  reason to change member.
- A run stays on the member that served it.
- **Exploring:** members are drawn by what each has found, so each member is also asked first on `acp_explore_percent` (2)
  of runs, whatever its tier or the OpenCode rule, so that none goes unasked and its weight stale. The reserve still applies. `0` switches it off.
- **Reserve:** a plan with `acp_reserve_percent` (10) or less left of its 5-hour window or its week takes no new runs. Read from `agy -p /usage`,
  `claude -p /usage` and Codex's session logs, at most every 10 minutes across all the processes on the machine (kept in `acp-usage/` in
  the application's home). On Linux with bubblewrap, `claude -p /usage` runs with its saved sessions hidden behind an empty folder: it
  otherwise reads a week of them, gigabytes each time, for a breakdown nobody here uses. OpenCode reports nothing.
- When no member can take a call for want of allowance, it waits and goes round again every 10 minutes. When all failed for other
  reasons, the call fails.
- Members are agents only: a strata-models id is refused.

For authoring, name a group per role (`strata-agent author round_template brief.json --models author=acp-small review=acp-small
sanity=acp-small`). The round review's blind solver stays on its own setting.

`model@high` gives a member its own effort; otherwise the job's, else `low`.
