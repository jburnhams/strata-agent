# Asset models

The `asset_model` authoring kind writes a 3D model, with its joints, as a program. The approach and tools are
[USDCraft](https://github.com/NVlabs/USDCraft)'s (write, compile and check, render, repair, finish), reimplemented on
this engine; the prompt is adapted from theirs (Apache-2.0). The program runs on
[strata-threedee](https://github.com/jburnhams/strata-threedee)'s `modelkit` (its README is what the author reads).

| USDCraft | here |
|---|---|
| `write_model`, `apply_patch` with `validate` | `write`, `edit`: the kit runs and four views are shown after every change |
| `check_model`, `compile_model` | the engine's `code_problems`: the kit's checks and the program's own tests |
| `render_candidate` | `render_candidate`: up to four angles, joint poses or modes (material, clay, parts) |
| `read_file`, `search_docs`, `find_examples` | `Read`, `Grep` over the kit's reference and examples |
| `finish_generation` | `Complete` |

## Set up

```bash
strata-agent set model_kit_dir <strata-threedee checkout, after `uv sync`>
strata-agent set model_site_dir <folder made there by `python wheels/site.py <folder>`>   # for eryx
strata-agent set model_sandbox 'monty|eryx'   # the default; `monty` or `eryx` alone pins one
```

Make the site folder again after the kit changes. eryx needs `uv sync --extra engines`. The kit venv and this app must
be on the same Python minor version.

## Where the program runs

It is model-written Python, so it runs only in a sandbox with no network, no environment and none of the host's files.
There is no unsandboxed fallback.

| | `build()` and `tests()` | the kit's checks, GLB and pictures |
|---|---|---|
| `monty` | in Monty; `modelkit` is a host module, so only what `asset_host.py` lists exists | natively, same process |
| `eryx` | in eryx, with the kit built for WebAssembly; it leaves the model as JSON | natively, from that JSON |

The native part is `asset_host.py`, run with the kit's libraries as its own process (time and, on Linux, memory limited).
At the time limit its whole process group is killed, and Monty's worker also has the limit itself, so an endless program
cannot be left running.

Each run draws one sandbox with equal chance and keeps it as `_sandbox` in its brief (a brief may name it). Compare them
with `select context->'brief'->>'_sandbox', status, count(*) from <runs table> where context->>'kind' = 'asset_model' group by 1, 2`.

Programs are asked to import only `modelkit` and `math`, with no `yield` and no decorators, which Monty does not have;
both sandboxes get the same instructions. `tests/data/asset_model_parity.py` calls everything the kit offers and must
give the same report and picture in both.

## Run

```bash
echo '{"name": "swing", "brief": "A garden swing: an A-frame and a seat that swings."}' > swing.json
uv run strata-agent submit asset_model swing.json --wait   # the running service; --wait prints the result
```

The author is `claude-code/sonnet` over ACP ([acp.md](acp.md)) unless `--models author=...` says otherwise. The result
is `{"code": "<model.py>"}`; a person looks at it and adds it to strata-threedee, which builds and files it.
