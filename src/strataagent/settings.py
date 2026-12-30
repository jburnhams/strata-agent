"""User settings: one JSON file, `~/.strata-agent/settings.json` (moved with `STRATA_AGENT_HOME`).

`STRATA_AGENT_MODELS_URL`, `STRATA_AGENT_DEFAULT_MODEL`, and `STRATA_AGENT_DEFAULT_PRIORITY` override the file:

  models_url        base URL of the local strata-models service (default: `http://127.0.0.1:8366`).
  default_model     default strata-models model key for new runs (default: `claude-haiku-5-5-api`, the `chat` role's model).
  default_priority  default scheduling priority: `high` (sync), `normal` (batched), or `low` (batched evals).
  resend_thinking   which new runs send a model its own thinking back on their next turns, for the providers that take it (thinking.py,
                    docs/thinking.md): `half` (default) draws half of them, `true` all, `false` none. A run keeps what it began with.
  service_url       where `strata-agent submit` finds the running service (default http://127.0.0.1:8360).
  worker_parallel   agent slots: jobs (queued runs and reviews) the worker has running at once, 1 to 16 (default 1).
  worker_review_command  command that reviews one queued pull request, e.g. `strata-agent review work --post --max 1`; the
                    worker runs it in a slot (default empty: something else takes the review queue).
  llm_backend       who takes model turns: `strata-models` (default) or `acp`, an ACP agent (OpenCode) on its own plan sign-in,
                    waiting while the plan's allowance is spent (docs/acp.md).
  review_llm_backend  the same for pull-request reviews alone; empty (default) follows `llm_backend`.
  acp_models        `requested=agent-model` pairs for `llm_backend=acp`; `*` is the rest and the value `strata-models` keeps an id there.
  acp_groups        `acp-small`, `acp-medium`, `acp-large`: `name=model,model;...`: agent ids only, OpenCode members first, the rest by allowance left; `>` starts a lower priority.
  acp_concurrency   `name=N,...`: turns a harness (`claude-code`) or agent (`claude-code/haiku`) may work on at once, across all
                    processes (default empty: no limit). A group passes a full agent over; time waiting on tools does not count.
  acp_reserve_percent  a plan with no more than this share of its 5-hour window or week left gets no new runs from a group (default 10; 0: none).
  acp_command       OpenCode's executable (default `opencode`).
  acp_agy_command   Antigravity's executable, for `agy/<model>` ids (default `agy`).
  acp_claude_command  Claude Code's ACP adapter, for `claude-code/<model>` ids (default `claude-agent-acp`).
  acp_codex_command   Codex's ACP adapter, for `codex/<model>` ids (default `codex-acp`).

Pull-request review (`strata-agent review`, see docs/review.md); the GitHub token is `GITHUB_TOKEN` or `GH_TOKEN`, never a setting:

  review_repos        `owner/name` repositories `review poll` watches (comma-separated in the environment). `owner/*` is every
                      repository the token's account owns under that name (forks and archived ones left out), and `-owner/name`
                      takes one out again.
  review_public_readable  private `owner/name` repositories that a review of a public repository may still read with `repo` (comma-separated
                      in the environment). Their contents can then be quoted in public comments, so list only what may be. Empty (default): none.
  review_since        ISO time (`2026-12-09T07:00:00Z`): `review poll` leaves heads committed before it alone, so turning the
                      poller on for many repositories does not review their backlog. Empty (default) means no limit.
  review_details_url  base address of this app as a reader reaches it (`https://omarchy.example/strata-agent`): a finished review's check run and
                      status comment link to `<base>/runs/<run id>`, the run's transcript, tokens and events. Empty (default): no link.
  review_model        model for the real review harness (the poller, `review run`, @mentions, follow-ups): default the `small` group, so it follows whichever small
                      model strata-models puts first. Ids separated by `|` (`small|glm-5.3-opencode-go-api`) split the pull requests between models with equal chance, drawn once per PR (review/modelshare.py, review/choice.py). `review bench` (evals) does not use it: it runs on the `free` group only (docs/review.md).
  review_llm_timeout  seconds one model call may take in a review (default 1800).
  review_settle       seconds a pull request must stay unchanged before its head is reviewed (default 120).
  review_workers      how many heads `review poll` reviews at once (default 12, the 12 calls Ember allows at once; a review mostly waits for the model).
  review_passes       independent review passes pooled into one review: 1 (default), 2 or 3. Two raised recall about six points on ReviewBench
                      for about 1.8 times the cost, a third added none (docs/review-prompt-changes.md).
  review_max_comments the most comments one review posts: a whole number from 1 to 100, or `none` for no limit (default 15).
  review_auto_large   `false` (default): the poller does not split a large pull request between reviewers; an authorised
                      `@<bot> review` comment (or `review run`) does. `true` splits it without being asked.
  review_auto_followup `false` (default): a later push of a reviewed pull request is reviewed only when asked the same way.
  review_requested_model  model of a large or follow-up review that was asked for (default the `free` group; `free-medium`,
                      or `free:<model>` to try one first; empty: `review_model`, as any other review).
  review_effort_free  thinking effort of a reviewer on a free group (`medium`; `low`, `high`, or empty for the model's own).
  review_effort_paid  the same on any other model (`low`). Either can be alternatives, `none|low|medium`, one drawn for each pull
                      request (`none`: the least the model offers).
  review_large        `true` (default) reviews a pull request over 1,500 changed lines or 40 files by splitting it between reviewers, each reading
                      its share in pages; `false` skips it, as before 2026-12-11 (docs/review.md, "Large pull requests").
  review_split_chars  a pull request under the size limits whose diff is over this many characters is split between reviewers (as a large one
                      is) instead of read by one reviewer: 0 (default) is off, in every profile; 18000 is the size measured (docs/review.md, "Mid-size pull requests").
  (Any of the three below may be alternatives separated by `|`, e.g. `History=100|`: each pull request uses one, chosen with equal chance, so options are tried on
  real reviews over time and compared afterwards; review/choice.py.)
  review_tool_shares  `name=percent` pairs (`History=50,run_python=10`): the share of pull requests whose reviewer is offered each named tool, so a new tool can
                      be A/B tested on live reviews. A tool with no share is always offered; `run_python` (Python in a sandbox over the checkout, read-only) is off
                      until given one. The draw is a hash of the pull request and the tool, so every pass, group and follow-up review of it agrees, a re-run decides
                      the same way, tools are drawn independently and raising a share only adds pull requests. Runs record `tool_draws` in their context (docs/review.md).
  review_tool_reveal  `name=brief` pairs (`run_python=brief,History=brief`): tools offered with a one-line description, the full one coming with the tool's
                      first result. Default none (review/reveal.py). Runs record `tool_reveal` in their context.
  review_large_max_comments  the most comments a large pull request posts: 1 to 100, or `none` (default: no limit).
  review_report_findings  `true` gives every reviewer (a single review, each pass, each group of a large one) a `ReportFindings` tool (a few findings per call, each with a ref) so a finding is
                      kept as soon as it is made; `false` (default) ends with all findings in `Complete`. Off until measured (docs/review.md).
  review_compaction   `off` (default), or `<characters>:<turns>` such as `120000:4`: once the review's messages hold that many characters, tool results older
                      than that many turns become stubs the model can `Read` back (engine.Compaction). Off until measured. `context:<tokens>` is a safety net
                      for a model of that context size: compaction starts at 60 % of it (about 4 characters a token), 4 turns kept.
  review_sandbox_runner engine of a review's `run_python` (`monty`, `eryx`, `quickjs`; alternatives such as `monty|eryx` are drawn per pull request and
                      recorded as `sandbox_engine`); empty uses `sandbox_runner`
  review_context_cope `off` (default), `compact`, `switch` or `compact+switch`: how a review copes as its measured context nears its model's limit (review_context_limits). `compact` stubs
                      old tool results at 80 % of the limit; `switch` moves the rest of the run to the next model up the limits at 90 %; `compact+switch` compacts, then switches when
                      compaction keeps being needed. Alternatives (`compact|switch|compact+switch`) are drawn once per pull request, like review_model, and recorded (review/context.py).
  review_context_limits  `model=tokens` pairs: the context each review model is trusted with (a policy, not its window). Default `small-fast=100000,claude-haiku-5-5-api=100000,glm-5.3-opencode-go-api=150000,small=200000`;
                      a model not named has 150000. The models above a run's own are where `switch` goes, smallest first.
  review_context_route  `true` scales each review_model alternative's chance by how likely the pull request's review is to stay under that model's limit (lines and files changed predict it
                      weakly: it shifts the draw, it does not choose); `false` (default) draws with equal chance.
  review_post         `true` posts reviews to GitHub; `false` (default) records them without posting (a dry run).
  review_diff_format  `numbered` (each new-file line carries its number) or `unified` (git's own text).

Review data store (`strata-agent review-data`, see docs/review-data.md):

  github_gateway_url  the GitHub gateway to send our requests through (docs/github-gateway.md); empty calls GitHub directly
  review_data_model   model that screens and judges reviewer comments (default: the `small` group, so it follows whichever small model
                      strata-models currently puts first, Muse Ember at the time of writing; a model that reads a comment and its diff hunk and answers in a fixed JSON shape is enough).

Redraw (`strata-agent redraw`, see docs/still-redraw.md):

  redraw_model        model that draws (default: the chat role's model).
  redraw_judge_model  model that judges each step; a different model from the one that draws, by default the cheaper
                      hosted model with the same role (a larger or paid model needs a stated reason).

Diagrams (`strata-agent diagram`, see docs/diagrams.md; a picture drawn to a written brief):

  diagram_model       model that draws: the free group, Muse Ember 1.1 first (free, takes pictures and tools; it is free only until 2026-12-15 and then leaves the free groups by itself, the next free model taking over).
  diagram_judge_model model that judges each step, a different one from the author (default `free:nemotron-3.5-super-vl-free-opencode`, free, takes pictures).
  diagram_retrospective_model  model that reads a finished diagram run (default: the free group, Muse Ember preferred).
                      A diagram run only uses the free groups (`free`, `free:<model>`, `free-small`...); a paid model is refused unless `--allow-paid`.
  sandbox_runner  sandbox agents' code tools run Python in: auto (Monty, else a subprocess), monty, subprocess, eryx or quickjs
  model_kit_dir       a checkout (after `uv sync`) whose modelkit checks and draws `asset_model` programs
                      (docs/asset-models.md); empty (default): the checkout strata-agent runs from
  model_site_dir      a folder made by `wheels/site.py`: the same kit built for eryx
  model_sandbox       where an `asset_model` program runs (`monty`, `eryx`, or `monty|eryx` (default), drawn per run
                      with equal chance and kept in the run's brief as `_sandbox`)
  etch_url            the Etch service the art director looks reference pictures up in (default: the local one)
  etch_one_reply_author  Etch drawings by this author model have no judge, only code checks: an emoji is one reply with
                      one retry, a labelled diagram may also edit (default acp-sonnet-low, an ACP group you define in
                      acp_groups; empty: off)
  diagram_font        path of a .ttf or .otf file the renderer draws labels in, instead of the bundled font for the brief's family (Instrument
                      Sans, flashtap's face, the default; or Geist, strata-react's). The renderer never uses system fonts. `--font` overrides it.

Stories (`strata-agent story`, see docs/stories.md; three different models, so nothing grades itself):

  story_model         model that writes and edits (default: the free group, Muse Ember preferred).
  story_judge_model   model that reads the story blind through the `judge-story` role (default: the free group, Iceman preferred).
  story_sanity_model  model that does the last sense and wording check (default: the free group, Gemini Flash preferred).
Authoring (`strata-agent author`, docs/authoring.md): authoring_code_mode `off|python` (alternatives with equal chance, one drawn for each run and recorded on it: whether the author is given `run_python`).
Lessons (`strata-agent lesson`, docs/lessons.md; the same three-model rule): lesson_model, lesson_judge_model, lesson_sanity_model, with the story task's defaults.

Round review (`strata-agent round-review`, docs/round-review.md): round_review_model (the reviewer: default the free group, Muse Ember preferred, which takes pictures and tools) and round_review_solver_model (the second opinion that solves each round blind: default `free:gemini-3.8-flash-api`); the two must differ.
  retrospective_model  model that reads a finished run and files what got in its way (`strata-agent retrospective`).

PR review retrospectives (reviewretro.py): review_retrospect (`true` default: the worker analyses the finished PR reviews it picks), review_retrospect_model (default the free group, Muse Ember preferred), review_retrospect_per_day (default 30), review_retrospect_random (percent of the other reviews, default 3). Failed reviews and reviews with a new kind of tool error are picked first.

Report clusters (`strata-agent clusters`, reportclusters.py):

  cluster_reports     `true` (default) lets the worker embed new problem reports and learning candidates and group them as they arrive; `false` leaves it to `clusters refresh`.
  cluster_similarity  how alike two groups must be on average to be one (cosine, 0.5 to 0.99, default 0.85: measured on 405 problem reports, docs/progress.md).
  cluster_merge_similarity  how alike the titles and summaries of two named groups must be on average for them to be shown as one issue (default 0.8:
                      on 47 named groups it joined 13 groups of the one missing-chat-role bug and kept the rest apart).
  cluster_title_model model that names a group (default `claude-haiku-5-5-api`; a group is named from a few of its members, in batches)."""

import datetime
import math
import shlex
import urllib.parse
from typing import Literal, cast

from strata_python.settings import ListSetting, Setting, Settings, boolean, non_empty

from strataagent import acp_gate
from strataagent import acp_groups as acp_groups_spec
from strataagent.review import policy

Priority = Literal["high", "normal", "low"]
PRIORITIES: tuple[Priority, ...] = ("high", "normal", "low")


def _seconds(value: str, *, allow_zero: bool) -> str:
    """Normaliser for a number of seconds: finite, and positive (or zero where zero means "off"). A text that only fails at the
    `float()` in the getter would save and then break every later poll."""
    text = non_empty(value)
    try:
        seconds = float(text)
    except ValueError:
        raise ValueError(f"seconds must be a number, not {text!r}") from None
    if not math.isfinite(seconds) or seconds < 0 or (seconds == 0 and not allow_zero):
        raise ValueError(f"seconds must be {'zero or more' if allow_zero else 'more than zero'}, not {text!r}")
    return text


def _settle_seconds(value: str) -> str:
    return _seconds(value, allow_zero=True)  # 0 turns the wait off


def _timeout_seconds(value: str) -> str:
    return _seconds(value, allow_zero=False)


def _passes(value: str) -> str:
    try:
        n = int(value.strip())
    except ValueError:
        raise ValueError(f"review_passes is 1, 2 or 3, not {value!r}") from None
    if not 1 <= n <= 3:
        raise ValueError(f"review_passes is 1, 2 or 3, not {value!r}")
    return str(n)


def _max_comments(value: str) -> str:
    text = value.strip().lower()
    if text == "none":
        return "none"  # no limit
    try:
        n = int(text)
    except ValueError:
        raise ValueError(f"review_max_comments is a whole number from 1 to 100, or none, not {value!r}") from None
    if not 1 <= n <= 100:
        raise ValueError(f"review_max_comments is a whole number from 1 to 100, or none, not {value!r}")
    return str(n)


CONTEXT_FRACTION = 0.6  # of a model's context at which `review_compaction = context:<tokens>` starts compacting
CONTEXT_KEEP_TURNS = 4


def _compaction(value: str) -> str:
    """`off`, or `<characters>:<turns>` (for example `120000:4`): see `engine.Compaction`."""
    text = value.strip().lower()
    if text == "off":
        return text
    if text.startswith("context:"):
        try:
            tokens = int(text.removeprefix("context:"))
        except ValueError:
            raise ValueError(f"review_compaction context:<tokens> needs a whole number, not {value!r}") from None
        if tokens < 1000:
            raise ValueError("review_compaction context:<tokens> needs at least 1000 tokens")
        return f"{int(tokens * 4 * CONTEXT_FRACTION)}:{CONTEXT_KEEP_TURNS}"
    try:
        chars, turns = (int(x) for x in text.split(":"))
    except ValueError:
        raise ValueError(
            f"review_compaction is `off` or <characters>:<turns kept>, such as 120000:4, not {value!r}"
        ) from None
    if chars < 1000 or turns < 1:
        raise ValueError("review_compaction needs at least 1000 characters and 1 turn kept")
    return f"{chars}:{turns}"


def _llm_backend(value: str) -> str:
    value = value.strip()
    if value not in ("strata-models", "acp"):
        raise ValueError("llm_backend is strata-models or acp")
    return value


def _acp_groups(value: str) -> str:
    acp_groups_spec.parse(value)
    return value.strip()


def _acp_concurrency(value: str) -> str:
    acp_gate.parse_concurrency(value)
    return value.strip()


def _review_llm_backend(value: str) -> str:
    return _llm_backend(value) if value.strip() else ""


def _pairs(value: str) -> list[tuple[str, str]]:
    pairs = [tuple(part.strip() for part in item.partition("=")[::2]) for item in value.split(",") if item.strip()]
    if not all(k and v for k, v in pairs):
        raise ValueError("acp_models is comma-separated requested=model pairs, such as *=google-ai-plan/gemini-helium")
    return cast("list[tuple[str, str]]", pairs)


def _acp_models(value: str) -> str:
    return ",".join(f"{k}={v}" for k, v in _pairs(value))


def _review_model(value: str) -> str:
    from strataagent.review import modelshare  # local: review imports settings

    return modelshare.canonical(value.strip())


def _effort(value: str) -> str:
    from strataagent.review import choice  # local: review imports settings

    def one(effort: str) -> str:
        effort = effort.lower()
        if effort not in ("", "none", "low", "medium", "high"):
            raise ValueError(f"a review effort is none, low, medium, high, or empty for the model's own, not {value!r}")
        return effort

    return choice.canonical(value.strip(), one)


def review_effort_free() -> str:
    return SETTINGS.get("review_effort_free")


def review_effort_paid() -> str:
    return SETTINGS.get("review_effort_paid")


def _requested_model(value: str) -> str:
    """One model id or group, or empty: it is used as written, with no draw between alternatives."""
    model = value.strip()
    if "|" in model or (model and model.endswith(":")):
        raise ValueError(f"review_requested_model is one model or group such as free or free:<model>, not {value!r}")
    return model


def _review_sandbox_runner(value: str) -> str:
    """Empty, or runner names that can reach a checkout, as alternatives separated by `|`: each pull request draws one."""
    names = [a.strip() for a in value.split("|")]
    bad = [n for n in names if n and n not in ("monty", "eryx", "quickjs")]
    if bad:
        raise ValueError(
            f"review_sandbox_runner is monty, eryx or quickjs (or alternatives separated by |), not {bad[0]!r}"
        )
    return "|".join(names)


def _model_sandbox(value: str) -> str:
    names = [a.strip() for a in value.split("|")]
    bad = [n for n in names if n not in ("monty", "eryx")]
    if bad:
        raise ValueError(f"model_sandbox is monty or eryx (or both separated by |), not {bad[0]!r}")
    return "|".join(names)


def _context_cope(value: str) -> str:
    from strataagent.review import context  # local: review imports settings

    return context.canonical_cope(value.strip() or "off")


def _context_limits(value: str) -> str:
    from strataagent.review import context

    return context.canonical_limits(value) if value.strip() else ""


def _large_max_comments(value: str) -> str:
    try:
        return _max_comments(value)
    except ValueError:
        raise ValueError(f"review_large_max_comments is a whole number from 1 to 100, or none, not {value!r}") from None


def _code_mode(value: str) -> str:
    """`off` or `python`, or alternatives of them separated by `|`: each authoring run draws one (authoring/runner.py)."""
    alts = [a.strip() for a in value.split("|")]
    bad = [a for a in alts if a not in ("off", "python")]
    if bad:
        raise ValueError(f"authoring_code_mode is off or python (or alternatives separated by |), not {bad[0]!r}")
    return "|".join(alts)


def _tool_reveal(value: str) -> str:
    """`name=brief` pairs, as the setting keeps them, or alternatives of them separated by `|` (review/reveal.py, review/choice.py)."""
    from strataagent.review import choice, reveal

    return choice.canonical(value, reveal.canonical)


def _tool_shares(value: str) -> str:
    """`name=percent` pairs, as the setting keeps them, or alternatives of them separated by `|` (review/shares.py, review/choice.py)."""
    from strataagent.review import choice, shares

    return choice.canonical(value, shares.canonical)


def _split_chars(value: str) -> str:
    try:
        n = int(value.strip())
    except ValueError:
        raise ValueError(
            f"review_split_chars is 0 (off) or a number of characters from 5000 to 150000, not {value!r}"
        ) from None
    if n != 0 and not 5_000 <= n <= 150_000:
        raise ValueError(f"review_split_chars is 0 (off) or a number of characters from 5000 to 150000, not {value!r}")
    return str(n)


def valid_split_chars(value: str) -> int:
    """`review_split_chars` as a number, by the setting's own rule (0, or 5000 to 150000); for a command-line override."""
    return int(_split_chars(value))


def _workers(value: str) -> str:
    try:
        n = int(value.strip())
    except ValueError:
        raise ValueError(f"review_workers is a whole number from 1 to 32, not {value!r}") from None
    if not 1 <= n <= 32:
        raise ValueError(f"review_workers is a whole number from 1 to 32, not {value!r}")
    return str(n)


def _since(value: str) -> str:
    """Normaliser for `review_since`: empty, or a time with a zone (`Z` or an offset), so it compares with GitHub's timestamps."""
    text = value.strip()
    if text:
        try:
            when = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"review_since is an ISO time such as 2026-12-09T07:00:00Z, not {text!r}") from None
        if when.tzinfo is None:
            raise ValueError("review_since needs a zone: end it with Z or an offset such as +00:00")
    return text


def _similarity(value: str) -> str:
    try:
        number = float(value)
    except ValueError:
        raise ValueError(f"similarity is a number from 0.5 to 0.99, not {value!r}") from None
    if not 0.5 <= number <= 0.99:
        raise ValueError(f"similarity is a number from 0.5 to 0.99, not {value!r}")
    return str(number)


def _whole(value: str) -> str:
    if not value.strip().isdigit():
        raise ValueError(f"this is a whole number of at least 0, not {value!r}")
    return str(int(value))


def _percent(value: str) -> str:
    text = _whole(value)
    if int(text) > 100:
        raise ValueError(f"a percent is a whole number from 0 to 100, not {value!r}")
    return text


def _base_url(value: str) -> str:
    """Normaliser for `review_details_url`: empty, or an http(s) address without a trailing slash."""
    text = value.strip().rstrip("/")
    if text:
        parts = urllib.parse.urlsplit(text)
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
            raise ValueError(
                f"review_details_url is an http(s) address with a host and no query or fragment, such as https://host/strata-agent, not {text!r}"
            )
    return text


def _command(value: str) -> str:
    shlex.split(value)  # an unbalanced quote is refused here rather than stopping the worker
    return value.strip()


MAX_WORKER_PARALLEL = 16


def _parallel(value: str) -> str:
    number = int(non_empty(value))
    if not 1 <= number <= MAX_WORKER_PARALLEL:
        raise ValueError("Use a whole number of runs from 1 to 16.")
    return str(number)


SETTINGS = Settings(
    "strata-agent",
    [
        Setting("models_url", default="http://127.0.0.1:8366", normalise=non_empty),
        Setting("default_model", default="claude-haiku-5-5-api", normalise=non_empty),
        Setting("default_priority", default="normal", choices=list(PRIORITIES)),
        Setting("resend_thinking", default="half", choices=["half", "true", "false"]),
        ListSetting("review_repos", sep=","),
        ListSetting("review_public_readable", sep=","),
        Setting("review_since", default="", normalise=_since),
        Setting("review_details_url", default="", normalise=_base_url),
        Setting("review_model", default="small", normalise=_review_model),
        Setting("review_llm_timeout", default="1800", normalise=_timeout_seconds),
        Setting("review_settle", default="120", normalise=_settle_seconds),
        Setting("review_workers", default="12", normalise=_workers),
        Setting("review_profile", default="normal", normalise=policy.canonical),
        Setting("review_profile_weights", default="75,25", normalise=policy.normalise_weights),
        Setting("review_passes", default="1", normalise=_passes),
        Setting("review_max_comments", default="15", normalise=_max_comments),
        Setting("review_large", default="true", normalise=boolean),
        Setting("review_auto_large", default="false", normalise=boolean),
        Setting("review_auto_followup", default="false", normalise=boolean),
        Setting("review_effort_free", default="medium", normalise=_effort),
        Setting("review_effort_paid", default="low", normalise=_effort),
        Setting("review_requested_model", default="free", normalise=_requested_model),
        Setting("review_large_max_comments", default="none", normalise=_large_max_comments),
        Setting("review_report_findings", default="false", normalise=boolean),
        Setting("review_tool_shares", default="", normalise=_tool_shares),
        Setting("review_tool_reveal", default="", normalise=_tool_reveal),
        Setting("review_compaction", default="off", normalise=_compaction),
        Setting("review_context_cope", default="off", normalise=_context_cope),
        Setting("review_sandbox_runner", default="", normalise=_review_sandbox_runner),
        Setting("review_context_limits", default="", normalise=_context_limits),
        Setting("review_context_route", default="false", normalise=boolean),
        Setting("review_split_chars", default="0", normalise=_split_chars),
        Setting("review_post", default="false", normalise=boolean),
        Setting("review_diff_format", default="numbered", choices=["unified", "numbered"]),
        Setting("review_data_model", default="small", normalise=non_empty),
        Setting("github_gateway_url", default=""),
        Setting("redraw_model", default="claude-haiku-5-5-api", normalise=non_empty),
        Setting("redraw_judge_model", default="gemini-3.8-flash-api", normalise=non_empty),
        Setting("diagram_model", default="free:muse-ember-1.1-api", normalise=non_empty),
        Setting("diagram_judge_model", default="free:nemotron-3.5-super-vl-free-opencode", normalise=non_empty),
        Setting("diagram_retrospective_model", default="free:muse-ember-1.1-api", normalise=non_empty),
        Setting("diagram_font", default=""),
        Setting("model_kit_dir", default=""),
        Setting("model_site_dir", default=""),
        Setting("model_sandbox", default="monty|eryx", normalise=_model_sandbox),
        Setting("etch_url", default="http://127.0.0.1:8376", normalise=non_empty),
        Setting("etch_one_reply_author", default="acp-sonnet-low"),
        Setting("sandbox_runner", default="auto", choices=["auto", "monty", "subprocess", "eryx", "quickjs"]),
        Setting("story_model", default="free:muse-ember-1.1-api", normalise=non_empty),
        Setting("story_judge_model", default="free:iceman-contributor-free-opencode-api", normalise=non_empty),
        Setting("story_sanity_model", default="free:gemini-3.8-flash-api", normalise=non_empty),
        Setting("lesson_model", default="free:muse-ember-1.1-api", normalise=non_empty),
        Setting("lesson_judge_model", default="free", normalise=non_empty),
        Setting("lesson_sanity_model", default="free:gemini-3.8-flash-api", normalise=non_empty),
        Setting("round_review_model", default="free:muse-ember-1.1-api", normalise=non_empty),
        Setting("round_review_solver_model", default="free:gemini-3.8-flash-api", normalise=non_empty),
        Setting("retrospective_model", default="gemini-3.8-flash-api", normalise=non_empty),
        Setting("review_retrospect", default="true", normalise=boolean),
        Setting("review_retrospect_model", default="free:muse-ember-1.1-api", normalise=non_empty),
        Setting("review_retrospect_per_day", default="30", normalise=_whole),
        Setting("review_retrospect_random", default="3", normalise=_percent),
        Setting("cluster_reports", default="true", normalise=boolean),
        Setting("cluster_similarity", default="0.85", normalise=_similarity),
        Setting("cluster_merge_similarity", default="0.8", normalise=_similarity),
        Setting("cluster_title_model", default="claude-haiku-5-5-api", normalise=non_empty),
        Setting("authoring_model", default="claude-sonnet-5-5-api", normalise=non_empty),
        Setting("round_spec_review_model", default="claude-haiku-5-5-api", normalise=non_empty),
        Setting(
            "round_spec_review_solver_model", default="free:nemotron-3.5-super-vl-free-opencode", normalise=non_empty
        ),
        Setting("round_spec_sanity_model", default="free:gemini-3.8-flash-api", normalise=non_empty),
        Setting("authoring_code_mode", default="off|python", normalise=_code_mode),
        Setting("authoring_report_problem_share", default="15", normalise=_percent),
        Setting("authoring_flashtap_dir", default="~/code/github/flashtap", normalise=non_empty),
        Setting("llm_backend", default="strata-models", normalise=_llm_backend),
        Setting("service_url", default="http://127.0.0.1:8360", normalise=non_empty),
        Setting("worker_parallel", default="1", normalise=_parallel),
        Setting("worker_review_command", default="", normalise=_command),
        Setting("review_llm_backend", default="", normalise=_review_llm_backend),
        Setting("acp_models", default="*=google-ai-plan/gemini-helium", normalise=_acp_models),
        Setting("acp_groups", default=acp_groups_spec.DEFAULT_GROUPS, normalise=_acp_groups),
        Setting("acp_reserve_percent", default="10", normalise=_percent),
        Setting("acp_concurrency", default="", normalise=_acp_concurrency),
        Setting("acp_command", default="opencode", normalise=non_empty),
        Setting("acp_agy_command", default="agy", normalise=non_empty),
        Setting("acp_claude_command", default="claude-agent-acp", normalise=non_empty),
        Setting("acp_codex_command", default="codex-acp", normalise=non_empty),
    ],
)


def llm_backend() -> str:
    """Who takes model turns: `strata-models`, or `acp` (docs/acp.md)."""
    return SETTINGS.get("llm_backend")


def review_llm_backend() -> str:
    """Who takes a pull-request review's model turns."""
    return SETTINGS.get("review_llm_backend") or llm_backend()


def acp_models() -> dict[str, str]:
    """`requested=agent-model` pairs; `*` is every id not named."""
    return dict(_pairs(SETTINGS.get("acp_models")))


def acp_command() -> str:
    return SETTINGS.get("acp_command")


def acp_groups() -> dict[str, list[acp_groups_spec.Member]]:
    return acp_groups_spec.parse(SETTINGS.get("acp_groups"))


def acp_concurrency() -> dict[str, int]:
    """How many turns each agent or harness may work on at once; one not named has no limit."""
    return acp_gate.parse_concurrency(SETTINGS.get("acp_concurrency"))


def acp_reserve_percent() -> float:
    return float(SETTINGS.get("acp_reserve_percent"))


def acp_claude_command() -> str:
    return SETTINGS.get("acp_claude_command")


def acp_codex_command() -> str:
    return SETTINGS.get("acp_codex_command")


def acp_agy_command() -> str:
    return SETTINGS.get("acp_agy_command")


def models_url() -> str:
    """Configured base URL for `strata-models`."""
    return SETTINGS.get("models_url")


def default_model() -> str:
    """Default model/role name when a run does not specify one."""
    return SETTINGS.get("default_model")


def resend_thinking() -> str:
    """Which new runs send a model its earlier thinking back: `half`, `true` or `false` (thinking.py `draw`)."""
    return SETTINGS.get("resend_thinking")


def default_priority() -> Priority:
    """Default run priority (`high`, `normal`, or `low`)."""
    return cast(Priority, SETTINGS.get("default_priority"))


def review_repos() -> list[str]:
    """Repositories (`owner/name`) the review poller watches."""
    return SETTINGS.get_list("review_repos")


def review_public_readable() -> list[str]:
    """The private repositories a public review may read (`review_public_readable`)."""
    return SETTINGS.get_list("review_public_readable")


def review_since() -> datetime.datetime | None:
    """Heads committed before this time are not reviewed by `review poll` (None: no limit)."""
    text = SETTINGS.get("review_since")
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")) if text else None


def review_details_url() -> str:
    """The base address the review's details link starts from ('' for none)."""
    return SETTINGS.get("review_details_url")


def review_llm_timeout() -> float:
    """Seconds one model call may take during a review. A slow hosted model with a long diff in context took over the 300 s default
    (the strata-models endpoint answered 504), which failed a whole review after 38 good tool calls."""
    return float(SETTINGS.get("review_llm_timeout"))


def review_settle() -> float:
    """Seconds a pull request must stay unchanged before `review poll` reviews its head, so a run of pushes is reviewed once."""
    return float(SETTINGS.get("review_settle"))


def review_max_comments() -> int | None:
    """Comments one review posts at most; None is no limit."""
    value = SETTINGS.get("review_max_comments")
    return None if value == "none" else int(value)


def review_large() -> bool:
    """Whether a pull request over the size limits is reviewed (split between reviewers) rather than skipped."""
    return SETTINGS.get("review_large") == "true"


def review_auto_large() -> bool:
    return SETTINGS.get("review_auto_large") == "true"


def review_auto_followup() -> bool:
    return SETTINGS.get("review_auto_followup") == "true"


def review_requested_model() -> str:
    return SETTINGS.get("review_requested_model")


def review_compaction() -> tuple[int, int] | None:
    """The review's compaction as (characters, turns kept), or None when off."""
    value = SETTINGS.get("review_compaction")
    if value == "off":
        return None
    chars, turns = value.split(":")
    return int(chars), int(turns)


def review_report_findings() -> bool:
    """Whether every reviewer reports findings as they go (`ReportFindings`) instead of all in `Complete`."""
    return SETTINGS.get("review_report_findings") == "true"


def review_large_max_comments() -> int | None:
    """Comments a large pull request posts at most; None is no limit."""
    value = SETTINGS.get("review_large_max_comments")
    return None if value == "none" else int(value)


def review_sandbox_engines() -> list[str]:
    """The alternatives of `review_sandbox_runner`; none when it is empty."""
    value = SETTINGS.get("review_sandbox_runner")
    return value.split("|") if value else []


def review_context_cope_options() -> list[str]:
    """The alternatives of the context-coping setting, one per `|`; `["off"]` by default."""
    from strataagent.review import context

    return context.parse_cope(SETTINGS.get("review_context_cope") or "off")


def review_context_limits() -> list[tuple[str, int]]:
    """The context each review model is trusted with, smallest first (review/context.py)."""
    from strataagent.review import context

    return context.parse_limits(SETTINGS.get("review_context_limits") or context.DEFAULT_LIMITS)


def review_context_route() -> bool:
    return SETTINGS.get("review_context_route") == "true"


def review_tool_reveal_options() -> list[dict[str, str]]:
    """The alternatives of the staging setting, one per `|` (review/choice.py); one when it has none."""
    from strataagent.review import choice, reveal

    return [reveal.parse(a) for a in choice.split(SETTINGS.get("review_tool_reveal"))]


def review_tool_shares_options() -> list[dict[str, int]]:
    """The alternatives of the shares setting, one per `|` (review/choice.py); one when it has none."""
    from strataagent.review import choice, shares

    return [shares.parse(a) for a in choice.split(SETTINGS.get("review_tool_shares"))]


def review_split_chars() -> int:
    """Diffs over this many characters are split between reviewers even under the size limits; 0 is off."""
    return int(SETTINGS.get("review_split_chars"))


def review_profile() -> str:
    """normal defaults, or a separately configured PR-stable real-review cohort."""
    return policy.canonical(SETTINGS.get("review_profile"))


def review_profile_weights() -> tuple[int, ...]:
    return policy.parse_weights(SETTINGS.get("review_profile_weights"))


def review_passes() -> int:
    """How many independent review passes are pooled (1 is the single pass)."""
    return int(SETTINGS.get("review_passes"))


def review_workers() -> int:
    """How many heads `review poll` reviews at once."""
    return int(SETTINGS.get("review_workers"))


def github_gateway_url() -> str:
    """The GitHub gateway our own requests go through (`http://127.0.0.1:8384`); empty to call GitHub directly."""
    return SETTINGS.get("github_gateway_url")


def review_data_model() -> str:
    return SETTINGS.get("review_data_model")


def is_free_group(model: str) -> bool:
    """Whether a model id asks for one of strata-models' free groups: `free`, `free-small`..., or `free:<model key>` /
    `free-medium:<model key>` (the named model first, any other free model after it). Evals and diagram runs use only these unless told to spend."""
    group = model.split(":", 1)[0]
    return group == "free" or group.startswith("free-")


def review_model() -> str:
    return SETTINGS.get("review_model")


def review_post() -> bool:
    """Whether reviews are posted to GitHub (false: record only)."""
    return SETTINGS.get("review_post") == "true"


def review_diff_format() -> Literal["unified", "numbered"]:
    return cast(Literal["unified", "numbered"], SETTINGS.get("review_diff_format"))


def redraw_model() -> str:
    """Model that draws in a redraw run."""
    return SETTINGS.get("redraw_model")


def diagram_model() -> str:
    """Model that draws in a diagram run."""
    return SETTINGS.get("diagram_model")


def round_review_model() -> str:
    return SETTINGS.get("round_review_model")


def round_review_solver_model() -> str:
    return SETTINGS.get("round_review_solver_model")


def diagram_judge_model() -> str:
    """Model that judges each step of a diagram run (a different model from the drawer)."""
    return SETTINGS.get("diagram_judge_model")


def diagram_retrospective_model() -> str:
    """Model that reads a finished diagram run and files what got in its way."""
    return SETTINGS.get("diagram_retrospective_model")


def model_kit_dir() -> str:
    """A checkout after `uv sync` whose modelkit builds `asset_model` programs; empty: the one strata-agent runs from."""
    return SETTINGS.get("model_kit_dir")


def model_site_dir() -> str:
    """The kit built for eryx (`wheels/site.py`); empty: not made."""
    return SETTINGS.get("model_site_dir")


def model_sandbox() -> str:
    """Where `asset_model` programs run: `monty`, `eryx`, or both as alternatives separated by `|`."""
    return SETTINGS.get("model_sandbox")


def etch_url() -> str:
    """Where the art director looks up reference pictures."""
    return SETTINGS.get("etch_url").rstrip("/")


def etch_one_reply_author() -> str:
    return SETTINGS.get("etch_one_reply_author").strip()


def diagram_font() -> str:
    """A font file the diagram renderer draws labels in, or empty."""
    return SETTINGS.get("diagram_font")


def sandbox_runner() -> str:
    """Sandbox the code tools of agent runs use (`sandbox.py`): `auto` (Monty, else a subprocess), `monty` or `subprocess`."""
    return SETTINGS.get("sandbox_runner")


def redraw_judge_model() -> str:
    """Model that judges each step of a redraw run (a different model from the drawer)."""
    return SETTINGS.get("redraw_judge_model")


def story_model() -> str:
    """Model that writes and edits a story."""
    return SETTINGS.get("story_model")


def authoring_model() -> str:
    """The author of an authored artifact (`strata-agent author`, docs/authoring.md)."""
    return SETTINGS.get("authoring_model")


def round_spec_review_model() -> str:
    """The reviewer in the Round spec kind (Jonathan, 2026-12-17: Haiku only for round reviews)."""
    return SETTINGS.get("round_spec_review_model")


def round_spec_review_solver_model() -> str:
    return SETTINGS.get("round_spec_review_solver_model")


def round_spec_sanity_model() -> str:
    return SETTINGS.get("round_spec_sanity_model")


def authoring_code_mode() -> str:
    """Alternatives (`off|python`, equal chance, one drawn for each authoring run and recorded on it) for whether the author is given a code tool."""
    return SETTINGS.get("authoring_code_mode")


def authoring_report_problem_share() -> int:
    """The percentage of authoring runs that are given ReportProblem (drawn for each run and recorded on it)."""
    return int(SETTINGS.get("authoring_report_problem_share"))


def authoring_flashtap_dir() -> str:
    """A Flashtap checkout with its venv and `web/node_modules`: the Round spec kind runs its CLI and screenshot script."""
    import pathlib

    return str(pathlib.Path(SETTINGS.get("authoring_flashtap_dir")).expanduser())


def service_url() -> str:
    """Where `strata-agent submit` finds the running service."""
    return SETTINGS.get("service_url")


def worker_parallel() -> int:
    """How many runs the worker drives at once."""
    return int(SETTINGS.get("worker_parallel"))


def worker_review_command() -> str:
    """The command that reviews one queued pull request, run by the worker in a slot; empty leaves the queue alone."""
    return SETTINGS.get("worker_review_command")


def story_judge_model() -> str:
    """Model that reads a story blind (the `judge-story` role)."""
    return SETTINGS.get("story_judge_model")


def story_sanity_model() -> str:
    """Model that does the sanity check on a finished story."""
    return SETTINGS.get("story_sanity_model")


def lesson_model() -> str:
    """Model that writes a lesson."""
    return SETTINGS.get("lesson_model")


def lesson_judge_model() -> str:
    """Model that checks a lesson's claims against the curriculum passages."""
    return SETTINGS.get("lesson_judge_model")


def lesson_sanity_model() -> str:
    """Model that does the sanity check on a finished lesson."""
    return SETTINGS.get("lesson_sanity_model")


def retrospective_model() -> str:
    """Model that analyses a finished run's record."""
    return SETTINGS.get("retrospective_model")


def review_retrospect() -> bool:
    """Whether the worker analyses the finished PR reviews `reviewretro.pick` chooses."""
    return SETTINGS.get("review_retrospect") == "true"


def review_retrospect_model() -> str:
    """Model that reads a picked PR review's record."""
    return SETTINGS.get("review_retrospect_model")


def review_retrospect_per_day() -> int:
    """The most PR reviews analysed in 24 hours."""
    return int(SETTINGS.get("review_retrospect_per_day"))


def review_retrospect_random() -> int:
    """The percent of the other finished PR reviews analysed, chosen by a hash of the run."""
    return int(SETTINGS.get("review_retrospect_random"))


def cluster_reports() -> bool:
    """Whether the worker groups new reports by itself."""
    return SETTINGS.get("cluster_reports") == "true"


def cluster_similarity() -> float:
    """Average cosine similarity above which two groups of reports are one."""
    return float(SETTINGS.get("cluster_similarity"))


def cluster_merge_similarity() -> float:
    """Average similarity of two named groups' titles and summaries above which they are one issue."""
    return float(SETTINGS.get("cluster_merge_similarity"))


def cluster_title_model() -> str:
    """Model that names a group of reports."""
    return SETTINGS.get("cluster_title_model")
