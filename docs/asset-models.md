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

- `model_kit_dir`: a strata-threedee checkout after `uv sync` (`strata-agent set model_kit_dir <folder>`).
- `bubblewrap`: the program is model-written Python, so it runs only with no network, no home and the kit read-only.
  Without `bwrap` the kind refuses to run; there is no unsandboxed fallback.

## Run

```bash
echo '{"name": "swing", "brief": "A garden swing: an A-frame and a seat that swings."}' > swing.json
uv run strata-agent submit asset_model swing.json --wait   # the running service; --wait prints the result
```

The author is `claude-code/sonnet` over ACP ([acp.md](acp.md)) unless `--models author=...` says otherwise. The result
is `{"code": "<model.py>"}`; a person looks at it and adds it to strata-threedee, which builds and files it.
