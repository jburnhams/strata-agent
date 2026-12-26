# The model kit's wheels for eryx

eryx (CPython in WebAssembly) can load compiled packages only when they are built for it. These recipes build the three
the kit needs that nobody publishes: manifold3d, python-fcl and Pillow (PNG only). They follow
[eryx-recipes](https://github.com/eryx-org/eryx-recipes) (MIT or Apache-2.0); numpy is built from its recipe.

`.github/workflows/wheels.yml` lays these over eryx-recipes at a pinned commit, builds them, and builds every example of
the kit inside eryx (`check.py`). A run started by hand on `main` publishes the wheels as a GitHub release
(`wheels-<run number>`): that release is where they are kept. eryx-recipes' `build.py` needs one change, allowing
python-fcl's source to come from GitHub (it has no sdist on PyPI); the workflow makes it.

`site.py OUT` makes the folder a sandbox builds from (the released wheels, the kit's pure packages and the kit itself).
A program that runs the kit, such as strata-agent's `asset_model`, points at such a folder; make it again after the kit
or the wheels change.

Until the workflow has run on this repository's `main`, pass `--wheels` with a `wheels-*` release of strata-threedee downloaded.
