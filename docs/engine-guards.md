# Engine guards

What the engine does when a run goes wrong. The rules and their reasons are agent-design `spec/keel/run-spec.md` §3,
`spec/formats.md` (the overflow ladder) and `spec/keel/triggers-and-runs.md` §10; this says where each is.

- **Tool error streaks** (`streaks.py`): counted per model response and only on the same failure; a success or a person's
  answer ends one. At `consecutive_error_note_threshold` (3) the run gets a harness note.
- **Context overflow** (`engine._handle_overflow`): stub the trailing results and resend; then the final-turn steer, which asks
  for `budget_exhausted` (an ending call that is accepted keeps the status it gives, except that `blocked` is recorded as `budget_exhausted`; no ending call is
  `budget_exhausted`); if even that does not fit, an `infra_failure`.
- **Cache collapse** (`llm.CacheTracker`): `unexpected` and `unknown` become `cache_collapse` events. `cache_retention`
  (`pattern=seconds` by model id, default `claude-*=300`) is the window each provider publishes; a model it does not match is
  `unknown`. A provider that reports no cache counts at all has nothing to collapse from.
- **Sub-agent reports** (`builtins.py`, `SpawnSubagent`): `trust="untrusted"` if the sub-agent was forked, was given images, or called any
  tool but an ending, else `generated`. Text in a report is not an instruction.
