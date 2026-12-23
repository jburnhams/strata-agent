# Deploying

The app is one process: `uv run strata-agent serve` (FastAPI plus the built React app), paired with `uv run strata-agent worker` (or `POST /api/worker/tick`) to drive queued runs and poll parked `strata-models` batch jobs. Run it however you run long-lived services; [deploy/strata-agent.service](../deploy/strata-agent.service) is a systemd user-unit example.

1. Build the web app once per checkout: `cd web && npm ci && npm run build` (writes into `src/strataagent/server/static/`).
2. `uv sync --locked --no-dev` installs the runtime dependencies only.
3. Choose where the records go. With nothing set they go to a SQLite file in the app's home, `~/.strata-agent/strata-agent.db` (move it with `STRATA_AGENT_HOME`), outside the checkout, so a fresh checkout keeps them. For the shared Postgres, give the service `STRATA_AGENT_DATABASE_URL` (or `STRATA_DB_URL`) and `STRATA_DB_LIVE=1` from an environment file only the service user can read; strata-python's README ("Database") has the rest. The schema is migrated when the server first needs it.
4. Start `uv run --locked --no-dev strata-agent serve --host 127.0.0.1 --port <port>`. In a service, give uv's full path: systemd does not search `~/.local/bin`.
5. Put a reverse proxy in front if you want TLS or a shared hostname. The app works under a path prefix (`/<prefix>/`) with no configuration: see "Reverse-proxy support" in [AGENTS.md](../AGENTS.md). Forward the prefix-stripped path to the app.
6. Check `GET /api/health`: it returns `{"ok": true, "version": ..., "commit": ...}` (`commit` is the checkout's, or null for an installed wheel).

## Keep the service and the repo in step

A service file that names a launch command can go stale when the repo is restructured, and the failure only shows as a restart loop. So:

- Start the app only through the `strata-agent` console script (`uv run strata-agent serve`), never through a path to a source file.
- Change the unit in the same change as any rename of the package, the command or the port.
- After a restart, a port that answers is not proof the right app is running: compare `/api/health`'s `commit` with the checkout's (`git rev-parse HEAD`).
- Records live outside the checkout (step 3), so redeploying never touches them; a new revision in `src/strataagent/migrations/` is applied on the first request after the restart.

## Review timer

`strata-agent-review.timer` (a user unit in the owner's dotfiles, not in this repo) runs `strata-agent review poll --post --max 5`; the example timer in the repo (`deploy/strata-agent-review.timer`) fires a minute after each pass ends, and the live one is set separately in those dotfiles (30 minutes until changed). Polling that often is cheap (a pass that finds nothing new is one GitHub list call per repository, about 300 an hour for five repositories against the 5,000 an hour a token gets; a head is reviewed once its pull request has stayed unchanged for `review_settle` seconds, default 120, so a run of pushes is reviewed once). The job reads the GitHub token from the `gh` login when it runs, and when `review_model` is a Claude model it skips the poll while that API budget in strata-models has less than 1 USD left, because a head that fails for lack of budget is recorded as failed and not retried. Repositories come from the `review_repos` setting and posting from `review_post`; both are in `~/.strata-agent/settings.json`.

## Etch drawing requests (opt-in)

Off by default. To let Etch ask for drawings, write `etch-service.json` in the app home:

```json
{"enabled": true, "auth_token": "<long random secret>", "allowed_models": ["free"]}
```

Restart the server. `POST /api/etch/drawings` (bearer token) starts a low-priority authoring run that a worker resumes; `GET` reads its status and the one passing candidate; `cancel`, `retry` and `consume` follow, and `verdict` keeps whether a person approved, edited or rejected the picture (docs/authoring.md). Only the listed models are accepted: exact free model IDs or a free group (`free`, `free:<model>`, which strata-models serves from free models only); `default` and `auto` are refused. A run that cost anything is never consumed.
