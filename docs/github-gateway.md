# The GitHub gateway

GitHub's hourly allowance (5,000 requests, and 5,000 GraphQL points) belongs to the account, so every agent session, script
and service using one login spends the same one. `strata-agent github gateway` is one door for all of them:

- **Answers from memory.** A repeated REST read is checked with its ETag (a 304 is free); an identical GraphQL query is
  answered again for 15 seconds (45 when little is left). Callers asking the same thing at once share one request. Any write
  through the gateway forgets what cannot be checked.
- **Keeps a reserve.** Background work (the units and agents named in `githubgateway/server.py`) is refused once less than
  1,500 of an allowance is left. When nothing is left, or GitHub sends `Retry-After`, everyone is refused locally with the reset time.
- **Records who spends it**, by hour, caller (the agent and its folder, or the systemd unit) and route:
  `strata-agent github usage [--by caller|route|hour] [--hours 24]`. A GraphQL request's cost is the change in `used` since the
  last answer, so concurrent ones share it approximately.

It holds no token: it forwards the caller's over TLS. The unix socket is readable by its owner only; the loopback port only
ever means `api.github.com`.

## Asking the gateway instead of GitHub

On either socket, `GET /_local/...` answers from bulk GraphQL reads held for every caller:

| Path | Answer | Held |
|---|---|---|
| `/_local/repos?q=text` | The account's repositories with metadata, filtered by name or description | 1 hour |
| `/_local/repos/{owner}/{name}` | One of them | 1 hour |
| `/_local/prs?repo=owner/name` | Open pull requests (all repositories without `repo`) with CI and review state | 30 s (2 min for all) |
| `/_local/pr?ref=owner/name%23N&ref=...` | Up to 20 pull requests in one query: checks by name, reviews, open threads, comments | 15 s |
| `...&wait=checks&timeout=540` | The same, once no check is still running (one look every 30 s, shared) | |

`fresh=1` reads again. A write through the gateway ages the pull request answers at once. Without an `Authorization` header
the unix socket uses `gh auth token`; the loopback port requires the header.

## Using it

```sh
strata-agent github gateway                  # $XDG_RUNTIME_DIR/strata-github.sock and 127.0.0.1:8384; run it as a service
gh config set http_unix_socket "$XDG_RUNTIME_DIR/strata-github.sock"   # an absolute path; `""` to undo
strata-agent set github_gateway_url http://127.0.0.1:8384              # the review pipeline and data store
curl --unix-socket "$XDG_RUNTIME_DIR/strata-github.sock" http://api.github.com/rate_limit
```

`gh` has no fallback: with the setting on and the gateway stopped, every `gh` command fails, so run it with `Restart=always`
and clear the setting if it cannot start. `git` does not go through it (it costs no API allowance), and neither does anything
on another machine: hosted agents and CI use their own access.
