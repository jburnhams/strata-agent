# Changelog

Newest first, grouped by day. One entry per change, in the same commit or PR as the change.

## 2027-01-02: four small gaps closed

Asked: plan item 1.9.

- `src/strataagent/engine.py`: **new** `record_outbound_rewrite`, an `outbound_rewrite` event naming the delivery, the rules and a count
  of each (agent-design `spec/keel/tools-and-agents.md` §4d).
- `src/strataagent/review/pipeline.py`: records the review's rewrites, and thread replies' as each is delivered; **new** `rewrite_run`;
  runs record `tool_applies`, kept from the earlier run when a conversation is carried on with nothing pushed.
- `src/strataagent/review/followup.py`: thread results say which rewrites were delivered.
- `src/strataagent/review/status.py`, `src/strataagent/review/dispatcher.py`: check annotations' rewrites are recorded once the check
  run is written, for the annotations it was sent.
- `src/strataagent/review/mentions.py`, `src/strataagent/channels.py`: record comment answers, gate questions and outcomes.
- `src/strataagent/pipelines.py`: a deterministic stage is given its pipeline run's id.
- `src/strataagent/review/kindnotes.py`, `src/strataagent/reviewdata/impact.py`: `review-data impact` compares a note by file kind only
  across pull requests that could have been shown it. Older runs are judged by their opening message, else by stored files of the
  reviewed head, and left out with neither.
- `src/strataagent/acp.py`, `src/strataagent/clients.py`, `src/strataagent/settings.py`: **new** `acp_explore_percent` (2): the share of
  weighted review runs on which each group member is asked first, whatever its tier, so its findings weight does not go stale (cut to
  an even split when too large for the group). It changes which member some live reviews use once deployed.
- `src/strataagent/settings.py`, `src/strataagent/llm.py`, `src/strataagent/authoring/runner.py`, `src/strataagent/stories/harness.py`,
  `src/strataagent/lessons/harness.py`: **new** run priority `urgent`, answered at once like `high` (which is what strata-models is told)
  and claimed by a worker first.
- `web/openapi.json`, `web/src/api.generated.ts`: the schema and types with `urgent` and the new setting.
- `web/src/api.ts`: the priority choice. `web/src/mocks/fixtures.ts`, `web/src/mocks/handlers.ts`: the mocks.
- `web/tests/visual/baselines/`: `screens-settings--general--dark.png`, `screens-settings--general--light.png`, `settings--general--phone--dark.png`,
  `settings--general--phone--light.png`, `settings--general--wide--dark.png`, `settings--general--wide--light.png`, `screens-settings--phone--dark.png`, `screens-settings--phone--light.png`.
- `web/tests/integration/SettingsScreen.test.tsx`: the new setting.
- `tests/unit/test_review_pipeline.py`, `test_review_mentions.py`, `test_channels.py`, `test_review_impact.py`, `test_acp_groups.py`,
  `test_engine.py`, `test_server.py`, `test_review_status.py`: tests of the above.
- `tests/integration/test_cli.py`, `tests/integration/test_server_api.py`: they used `urgent` as a bad priority, now `asap`.
- `docs/acp.md`, `docs/review.md`, `docs/implementation-plan.md`, `docs/agent-design-gaps.md`: to match.
