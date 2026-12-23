# Model turns over ACP (`llm_backend=acp`)

strata-agent can take its model turns from an [ACP](https://agentclientprotocol.com) agent, `opencode acp`, on that agent's own plan
sign-in, in place of strata-models. It applies to every job that goes through `llm.LlmClient`: agent runs, reviews, judges, lessons,
stories, diagrams. Embeddings and other non-chat calls stay on strata-models.

## Turning it on

| Setting | Meaning | Default |
|---|---|---|
| `llm_backend` | `strata-models` or `acp` | `strata-models` |
| `acp_models` | `requested=agent-model` pairs; `*` is every other id; the value `strata-models` keeps an id there | `*=google-ai-plan/gemini-4-neon` |
| `acp_command` | the agent's executable | `opencode` |

Sign the agent in first (`opencode`, then `/connect`), as the user the services run as. A model id with a `/` in it
(`--model google-ai-plan/gemini-helium`) goes to the agent whatever `acp_models` says.

## How a turn works

The engine still owns the loop, tools, gates and budgets. The agent is started with our system prompt, every tool of its own denied,
and our tools offered over MCP. A tool call it makes is held and returned as the turn's `tool_calls`; the engine runs the tool and
the result answers the held call. A request whose history the agent has not seen (compaction, a resumed run, a second process) starts
a new agent with the history written out.

## What is recorded, compared with strata-models

Kept per turn: response text, tool calls and arguments, tool results, stop reason, model, input, output and cache-read tokens
(read from the agent's server once the step is over; reasoning tokens are counted as output).

Not available: money cost or list price (a plan bills none, so `max_cost_usd` never stops a run), `max_tokens`, temperature, a forced
`tool_choice`, batch priority (`normal` and `low` turns are taken at once), and a group's model preference.

## When the allowance is spent

The plan's used-up message (not a passing rate limit) moves that run to strata-models under the model id it asked for, and it stays
there. Other calls on that agent model go to strata-models for an hour, then try again.

## Before turning it on

- The provider's terms apply to everything sent. Google's plan sign-in logs prompts and responses, may have people review them, and
  may train on them: that includes the code of private repositories under review.
- Each conversation is an agent process. `review_workers` bounds how many run at once.
