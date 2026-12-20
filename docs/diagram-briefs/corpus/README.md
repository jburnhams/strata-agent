# Diagram corpus

30 briefs for evals, 6 per tier (tiers 1 to 5), named `t<tier>-<slug>.json` (list and counts in `index.json`). Subjects mix science, education and children's-story illustrations.

| Tier | Difficulty | What makes it so |
| --- | --- | --- |
| 1 | easy | 3 to 6 elements, one row or a simple scene, a few labels |
| 2 | medium | 5 to 8 elements, labels with leader lines, an order to get right (planets, food chain, map path) |
| 3 | hard | many labelled parts (heart, flower, rock cycle), directed arrows, exact counts (atom), correct angles |
| 4 | very hard | anatomy with nine labels and no crossing leaders, a parallel circuit as one closed rectilinear loop, a six-stage cycle with changing body shapes, a mood scene with depth, molecule lattices with exact H2O shape, a strict tree |
| 5 | extreme | 20+ elements with exact positions and many labels: five mitosis stages with chromosome arrangements, an eye cross-section with leader lines, the first 20 elements in a periodic grid, a castle village panorama with depth, three plate boundaries with arrows, an ocean food web with directed links |

Run them (free groups only):

    strata-agent diagram-arms docs/diagram-briefs/corpus --ladder --runs 2
    strata-agent diagram-arms docs/diagram-briefs/corpus --tier 3,4 --arms svg:direct_xml,svg:full

The primary measure is the share of briefs where every requirement is met on the final render, reported per arm and, with `--tier`, per difficulty. Elements and relations are checked by code; requirements by the judge. Tier 5 is very hard on purpose (a five-stage mitosis strip, the eye focusing light, the first twenty elements in their grid, a depth-layered storybook panorama, three plate boundaries, a twelve-organism food web with directed links): most of what a model draws there is good but not right, which is what the fidelity score is for. Tier 4 requirements ("feels magical", "no two leaders cross") are intentionally ones a judge can fail, to leave room above the easy tiers.

## The judge spec

Every brief carries a `spec` (`JudgeSpec` in `diagrams/brief.py`), written the way flashtap lessons and stories are specified: the purpose and audience, ground-truth `facts` the picture must not contradict, `checks` (each with what a person sees when right, what when wrong, a weight 1 to 3 and the element it is about), composition, style, common failures, and what an excellent and a failing picture look like. The judge gets it appended to the brief's rubric; the author never sees it (it would be the answer key). Checks can be scored one by one in an eval, and weight 3 marks the ones a picture cannot fail and be acceptable.
