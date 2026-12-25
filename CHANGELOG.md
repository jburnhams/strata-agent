# Changelog

Newest first, grouped by day. One entry per change, in the same commit or PR as the change.

## 2026-12-25

**`asset_model`: our own agent writes 3D models** — Jonathan: take USDCraft's approach, tools and prompts, not its SDK, and use our own agent over ACP.

- **new** `src/strataagent/authoring/kinds/asset_model.py`: the kind; model programs are built in bubblewrap with strata-threedee's `modelkit`, checked, and shown after every change; `render_candidate` looks from any angle and pose. Prompt adapted from USDCraft's (Apache-2.0).
- `settings.py`: `model_kit_dir`. `authoring/submit.py`: `asset_model` can be submitted. `authoring/kinds/__init__.py` imports it.
- **new** `docs/asset-models.md`, `tests/unit/test_authoring_asset_model.py`.

## 2026-12-24: Python 3.13 or later

- **An Etch drawing can be a later scene of another.** Asked: keep scenes of one story matching. `first_scene_svg` on a drawing request is shown to the author, who copies what both scenes have in common.

- **Library pictures only when a brief asks.** Asked: use them only where pictures must match. `diagram_solo` and `diagram_checked` draw everything themselves; a brief naming "library picture #n" gets the `_library` kind with the find, get and insert tools.

- **Etch drawings reuse library pictures.** Asked: a search, get and insert picture tool. `diagram_solo` and `diagram_checked` authors have `find_pictures`, `get_picture` and `insert_picture` (approved pictures, placed by handle; no XML handled), and a rewrite keeps what was inserted.

**Authoring names missing artwork instead of blocking.** Asked: build templates that reference pictures not made yet.
- `authoring/kinds/round_template.py`: the author is told the `picture:`, `diagram:` and `scene:` names and `extensions.assets`.


