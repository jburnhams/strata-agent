# Our own models

Simple low-poly models built by script with Blender's `bpy`, one function per thing, released as CC0-1.0. They fill what
the openly licensed packs do not have, so that everything Etch has a picture of, and the words of strata-taxonomy's
`key-concepts` list, have a model. No model file is in git: the scripts are the source.

```bash
uv venv --python 3.13 venv                     # bpy's wheels need exactly 3.13
uv pip install --python venv/bin/python bpy==5.3.1 numpy pillow "strata-python[model3d]>=1.3.3,<2"
venv/bin/python made/build.py --out build/     # every model, from the repository root
venv/bin/python made/build.py food_1 --only "red apple" --out build/ --sheet sheet.png
```

Flags also need `rsvg-convert` (librsvg) on the path; each public-domain flag file is fetched once from Wikimedia Commons,
checked against the SHA-1 in `flags.json`, and kept in `made/cache/`.

- `kit.py`: the shapes models are made of. `models/*.py`: the models, grouped by theme (`kc_*` and `km_*`: the key-concept words).
- `build.py` stands each model on the floor, warns where parts do not touch (rain, confetti and pairs do on purpose) or
  there are too many triangles, and with `--sheet` draws each from two sides as the library would. Look at the sheet.
- A name is the one Etch or the word list uses, exactly.

## Models that move

`motion/bicycle.py OUT.glb` builds the bicycle as jointed parts with a recorded ride (`motion/bicycle-ride.json`), a
pedalling loop, draft-spec joints and a tap that starts and stops the pedalling. It is not in the library yet, and needs
a viewer that reads KHR_interactivity for the tap (Babylon.js does).

## Into the library

```bash
uv run python made/manifest.py build/ ETCH/src/etch/solid/packs   # rewrites Etch's made.toml after models change
etch models import made --folder build/   # in Etch
```

## Not yet done

- No model: oman's flag (not public domain) and the list's "describing" words (tall, wet, angry): each is a quality of
  something, not a thing.
- A body part that reads as something else on its own (knee, chin, wrist) is shown where it is, with a red ring round it
  (`km_people.py`). Uncle and aunt are an adult with a child, which nothing but the name tells from a parent.
- Some words are already covered by a model under another name (apple by `red apple`); they need
  the name on the concept, which is strata-taxonomy's, not a second model.
