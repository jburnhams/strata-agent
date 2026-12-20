# Unit tests

Shared commands, layout, hermetic setup and file-ownership rules are in [`tests/README.md`](../README.md); read that first. This file is owned by unit-test work.

Fast and isolated: synthetic data, a migrated SQLite copy per test for the records; no external services, no network. `pytest tests/unit --cov` is what CI gates on (`fail_under` in `pyproject.toml`).

## Where things are tested

| Module | Tests | Coverage | Status | Notes |
| --- | --- | --- | --- | --- |
| `review/diff.py` | `test_review_diff.py` | 98% | done | merge-base, renames, binary, generated and per-file elision, anchors, `numbered` vs `unified`, `fit` |
| `review/findings.py` | `test_review_findings.py` | 100% | done | the completion gate: anchors, elided files, malformed entries, duplicates, the cap |
| `review/outbound.py` | `test_review_outbound.py` | 100% | done | each rewrite, code left alone, idempotence (hypothesis) |
| `review/tools.py`, `review/config.py` | `test_review_tools.py`, `test_review_runtime.py` | 95%+ | done | confined reads, symlink out, windows, grep limits, checks (real subprocess; isolation refusal), config file |
| `review/post.py`, `review/envelope.py` | `test_review_post.py` | 98% | done | repeat detection, ordering, held back, outbound rewrites, nonce-wrapped strangers' text |
| `review/pipeline.py`, `review/dispatcher.py` | `test_review_pipeline.py`, `test_review_dispatcher.py` | 92% | done | a real git remote over `file://`, the real GitHub client on the loopback server, a scripted model: post, dry run, clean, repeat, head moved, 422 fallback, gate loop, checks, failure, polling, skips, supersede, force |
| `channels.py` | `test_channels.py` | 98%+ | done | post once and retry a failed post, principal option reply answers, participant note beside it, automation and own comments ignored, earlier comments ignored, written answer, only a principal's yes starts an action, conditional yes resumes, race with the run page, named principals, principal rules (pr_author, requested_by, assignee reassigned, team), nobody-can-answer wording, outcome mirror once and retried, late replies to a closed gate, no token needed without a channel |
| `gate_api.py` | `test_gate_api.py` (both kinds listed and paged, answered, cancelled, over HTTP), `test_spinoffs.py` (the third kind) | 98%+ | done | the one gate resource, ids, `answerable_by=me`, approvals name their digest |
| `spinoffs.py`, `continuations.py` | `test_spinoffs.py` (declaration, `Complete`, filing, caps, waiting and resuming, the approval gate, over HTTP) | 100% | done | spin-offs: proposals filed once, a parent waits on a blocking child, approval binds to the proposal |
| `clarify.py`, `AskUser` | `test_clarify.py`, `test_approve_action.py` (approve_action: fixed options, action in the digest, a yes starts a transcript-free child run, decline or note resumes, a pipeline stage hands over to the execute run) | 98%+ | done | park without a model call, bound reply resumes the same run, repeat and conflicting replies, stale digest, bad options, expiry by reply and by worker pass, one open gate per run, exclusivity, grant by spec |
| `settings.py` | `test_settings.py` | 100% | done | greeting and style defaults, environment overrides, save/reset, the choices |
| `review/policy.py`, `reviewdata/live.py`, `reviewdata/decomposition.py`, `choice_protocol.py`, `pipeline_observation.py` | `test_review_policy.py`, `test_reviewdata_admission.py`, `test_review_compare.py`, `test_choice_protocol.py` | exact hash shares, choice replay, durable reservation and negative eligibility, frozen configuration, clustered weighted summaries | done | Synthetic data, real migrated SQLite and local runtimes; unknown quality and eligibility remain explicit |
| `greet.py` | `test_greet.py` | 100% | done | formatting, length limits and their sentences, the style, hypothesis properties, keeping and clearing, ids never reused, cursor paging after a removed cursor, times answered in UTC |
| `models.py`, `migrations/` | `test_database.py` | 100% | done | strata-python's standard tests: migrations up and down, schema matches the models |
| `system.py` | `test_system.py` | 100% | done | folder sizes (files that vanish mid-walk) |
| `cli.py`, `db.py` | `test_cli.py` | 100% | done | doctor, hello (kept and not), messages, set with choices, serve delegation, openapi |
| `server/app.py` | `test_server.py` | 100% | done | the committed `openapi.json`, landing/static index with its relative `<base>`, hello, send, clear, paging, removing one, error bodies, system, settings with choices, `main` |
