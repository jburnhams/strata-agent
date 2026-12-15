"""`RunPython` for the review agent (an experiment, off by default: `ReviewRuntime.sandbox`, `review bench --sandbox`).

The reviewer gets the persistent Python sandbox (`strataagent.sandbox`) with the repository tools as host functions, so a search that takes many
calls (every caller of each changed function, every place a config key is read, a rule checked over all files) can be one loop in code, and only what
the code prints enters the conversation. The code can read the checkout through the same tools the reviewer has (same confinement, same caps per
call, a limit on calls per run of code) and nothing else: no files, no network, nothing written. The tools return text; the helpers below return
that text as it is, so the code parses it itself (split lines, `re`)."""

from collections.abc import Callable
from typing import Any

from strataagent import sandbox
from strataagent.review.tools import (
    ReviewWorkspace,
    make_definition,
    make_grep,
    make_list_files,
    make_outline,
    make_read_file,
)
from strataagent.tools import ToolContext, ToolResult, ToolSpec

DOCS = """Python for searching the checkout (read-only, at the PR's head). Do a search that needs many tool calls as one loop, print only what you
need (the printed output is what you get back; keep it short). Helpers return the text a tool of that name returns, with line numbers:
  grep(pattern, paths=None, context=0, fixed=False, function=False, max_matches=200)  matches as `path:line:text`
  read_file(path, start_line=None, end_line=None)     numbered lines of one file
  definition(name)                                     where an identifier is defined
  outline(path)                                        a file's functions and classes
  list_files(path='')                                  one folder
An error is raised as an exception (catch it to go on). `re` and `json` can be imported. Example, the callers of every changed name:
  names = ['parse_findings', 'pool']
  for n in names:
      print(n, grep(r'\\b' + n + r'\\(', max_matches=30))"""

PRELUDE = ""
PROMPT_NOTE = """

You also have `run_python`: Python in a sandbox with grep, read_file, definition, outline and list_files as functions (see `get_python_docs`). Use it when
checking a change means many lookups (every caller of a changed function, every use of a renamed key, the same rule over many files): write a loop, print
only the lines that matter. For one or two lookups the ordinary tools are quicker. Findings still need the code you read, quoted with its file and line."""
MAX_HELPER_CALLS = 60


def make_run_python(ws: ReviewWorkspace) -> list[ToolSpec]:
    """`run_python` and `get_python_docs` with the checkout's read tools as host functions (none when no sandbox can run here)."""
    specs = {
        "read_file": make_read_file(ws),
        "grep": make_grep(ws),
        "definition": make_definition(ws),
        "outline": make_outline(ws),
        "list_files": make_list_files(ws),
    }

    def functions(ctx: ToolContext, _args: dict[str, Any]) -> dict[str, Callable[..., Any]]:
        def call(name: str, args: dict[str, Any]) -> str:
            res: ToolResult = specs[name].handler(ctx, {k: v for k, v in args.items() if v is not None})
            if res.is_error:
                raise ValueError(res.text.removeprefix("Error: "))
            return res.text

        def grep(
            pattern: str,
            paths: list[str] | None = None,
            context: int = 0,
            fixed: bool = False,
            function: bool = False,
            max_matches: int = 200,
        ) -> str:
            return call(
                "grep",
                {
                    "pattern": pattern,
                    "paths": paths,
                    "context": context,
                    "fixed": fixed,
                    "function": function,
                    "max_matches": max_matches,
                },
            )

        def read_file(path: str, start_line: int | None = None, end_line: int | None = None) -> str:
            return call("read_file", {"path": path, "start_line": start_line, "end_line": end_line})

        def definition(name: str) -> str:
            return call("definition", {"name": name})

        def outline(path: str) -> str:
            return call("outline", {"path": path})

        def list_files(path: str = "") -> str:
            return call("list_files", {"path": path})

        return {
            "grep": grep,
            "read_file": read_file,
            "definition": definition,
            "outline": outline,
            "list_files": list_files,
        }

    session = sandbox.CodeSession(PRELUDE)
    return sandbox.code_tools(
        session,
        docs=DOCS,
        functions=functions,
        description=(
            "Run Python over the checkout: loops of grep/read_file/definition/outline/list_files calls, results parsed with re. "
            "Use it for searches that would take many separate tool calls; print only what you need."
        ),
    )


def wanted(rt_sandbox: bool) -> bool:
    return rt_sandbox and sandbox.available()


__all__ = ["DOCS", "make_run_python", "wanted"]
