# Compact vectorisation models

**Research supplement · 2 December 2026**
Local inference, learned geometry and policy distillation for scanned illustrations

> **Architectural note (`strata-agent` vs services):** `strata-agent` is the Keel Core platform (turn engine, memory, feedback, artifacts, subagents, MCP client) and should not host domain tools or ML model runtimes itself. Specialist vectorisation models (`StarVector-1B`, `Deep Sketch Vectorization`, `SLD-Vectorization`, `SuperSVG`, etc.) belong in `strata-models` (for shared GPU serving and `vectorise-plates` evals) and are called by Keel agents over MCP (`src/strataagent/mcp_client.py`).

## 1. Scope and recommendation

The existing project seeks to recover clean, compact, editable SVGs from detailed raster illustrations. Classical tracers are valuable but tend to encode local contours rather than recover the intended primitives, strokes and composition. The original proposal was to equip a cheap general-purpose model with geometry tools and iterative rendering feedback. This supplement explores how to remove that model from the normal inference path.

**The preferred hypothesis is a deterministic vectorisation engine with small learned modules for decisions that are genuinely ambiguous.** Large models remain useful offline as teachers, tool-policy explorers and benchmarks. A 20 GB general-purpose model is not a reasonable default dependency for this task. Preserve fine line art; compactness must not mean smoothing away meaningful details or forcing every image into geometric primitives.

| Candidate | Scale / status | Role in this project |
|---|---|---|
| Potrace / VTracer [1] | No learned weights; available | Reliable base and residual fallback |
| Single-Line Drawing Vectorization [2] | Small CNN; code available | Junction and stroke connectivity |
| Deep Sketch Vectorization [3] | Two neural stages; code available | Recover stroke topology from noisy raster |
| Underdraw [4] | 107M completion model; release unverified | Hidden-curve completion; specialist tokenisation |
| StarVector-1B [5] | 1B-class; Apache 2.0 checkpoint | Ready-to-test image-to-SVG baseline / teacher |
| VectorArk [6] | 1B-class; code marked coming soon | Geometry-first representation and training recipe |
| SmolVLM [7] | 256M / 500M; available | Candidate region-level visual policy, not an SVG model |
| SuperSVG [8] | Specialist coarse/refine network; code available | Local-region prediction, bounded path counts |

Treat 500 MB of deployed learned weights as an initial design ceiling, not a requirement stated by the user. Seek much smaller models where possible; measure total process memory independently. The aim is a quality–complexity–latency frontier rather than a model-size contest.

**Evidence status.** This is a literature and implementation survey, not a reproduced benchmark. Paper-reported results are specific to their own datasets and hardware. Model and source availability are as checked for this report; no weights were executed.

---

## 2. Direct SVG generation: useful comparators, not the default

### StarVector-1B (2025)

StarVector combines an image encoder with an adapted language decoder, producing SVG markup from an image. Its SVG-Stack corpus contains roughly two million examples. The 1B image-to-SVG checkpoint is available under Apache 2.0 [5]. Benchmark it immediately against the classical trace, using the same raster resolution and output validity rules. Its ability to produce explicit circles, rectangles and other SVG elements is useful for recovering structure rather than merely tracing.

Risks include long autoregressive output, hallucinated or omitted details, and sensitivity to input distribution. Avoid assuming that a 1B-class model is tiny on a CPU. Its published checkpoint uses custom model code, so verify the vision encoder, quantisation support, licence and complete runtime dependencies before deployment.

### VectorArk (CVPR 2026)

VectorArk fine-tunes InternVL2-1B on outlines obtained from degraded rasters. Its output is a polygon scaffold with corner radii; styling and layer ordering are subsequently recovered from the original raster. It reports training on about five million SVGs and uses rendered candidates ranked by DINO similarity at inference [6]. On SVGenius without multi-sample selection, reported mean SSIM is 0.815 versus StarVector's 0.724; the comparison is not specifically against StarVector-1B. Its easy-image single-sample inference is 3–4 seconds on an A100, not a CPU benchmark. The project site still marks code as forthcoming.

Reuse the representation and synthetic degradation strategy even if weights never become available. Test rounded polygons as one candidate family alongside lines, arcs, arbitrary cubic curves and strokes. They are not expressive enough for every flourish or highly irregular ink boundary. Separate style recovery from geometric inference, and ensure dense details do not disappear when using low-resolution outlines.

### Other useful reference models

OmniSVG uses discrete commands and coordinates, with 3B and larger checkpoints and the MMSVG-2M corpus [9]. It is primarily a teacher or quality comparator here, not a lightweight deployment candidate. SmolVLM-256M/500M [7] offers a smaller image-conditioned backbone: try it for primitive selection, local classification and grouping, but do not assume it has learned vectorisation out of the box.

The common principle is to design the output representation before choosing model scale. A constrained, canonical geometric language reduces sequence length, invalid states and redundant learning.

---

## 3. Underdraw and other specialist geometric models

### Underdraw: the most relevant new architectural precedent

Jiang et al., November 2026 preprint [4], train a curve-completion transformer by replacing SmolLM2-135M's vocabulary and output head with 533 geometry tokens, yielding approximately 107M parameters. Given visible curve chains and occluder context, the model fills a missing contour interval or retains a straight closure (KEEP). Normalising the coordinate system around the gap removes translation, rotation and uniform scale from the learning problem.

The model is not a complete raster vectoriser: the authors' front end incorporates a frozen SAM 2.1 encoder, an anchor predictor with 4.4M trainable parameters, tracing, depth cues and layered fitting. Their full front end takes about 94 seconds, with completion adding 2.4 seconds. The paper's 20-query comparison against hosted LLMs is promising but very small; it tests gap completion, not general vectorisation. Code and checkpoint availability have not been established.

The approach is valuable beyond its precise target. Reuse gap-local coordinates, tiny vocabularies, explicit KEEP/abstain behaviour and validation against geometric constraints. First compare against simple chord, tangent, Euler spiral and spline completion. For ordinary visible line art, no inferred hidden contour should silently change the visible drawing. Keep hidden geometry separately labelled as inferred.

### Specialist alternatives worth implementing or testing

| Work | Mechanism and transfer opportunity |
|---|---|
| Single-Line Drawing Vectorization (2025) [2] | Graph-based medial axis with a small CNN to disambiguate intersections; training uses synthetic junctions, not whole drawings. Excellent precedent for a local decision model. |
| Deep Sketch Vectorization (SIGGRAPH 2024) [3] | Learn unsigned distance fields and neural dual contouring; test preservation of fine strokes and junctions on scans. |
| Deep Vectorization of Technical Drawings (ECCV 2020) [10] | Clean image, predict primitive configurations in patches, refine geometrically. Useful for localised straight lines and smooth curves. |
| SuperSVG (CVPR 2024) [8] | Superpixel-level coarse predictions and refinement. Useful for bounded region complexity and warm-starting optimisation. |
| Perception-Driven Boundary Vectorization (2018) [11] | Learn local perceptual preferences, then combine with global continuity and simplicity. Relevant to a learned candidate scorer. |

Parameter counts for the smaller specialist networks are not confirmed here. Measure their actual exported weight sizes, dependencies and end-to-end memory rather than assigning speculative sizes. The single-line method also has a narrower domain than general filled or crosshatched illustration.

---

## 4. Proposed hybrid architecture

Maintain a scene graph with editable shapes, paths, layers and constraints; store all geometry in full precision. Neural predictions propose operations, not final authority. The renderer and geometry kernel are the source of truth.

**Pipeline:** raster analysis → local regions / stroke graph → primitive candidates → fit and score → global consistency → selective residual trace → validated SVG.

| Component | Proposed approach |
|---|---|
| Raster normalisation | Preserve raw source; estimate background, colour, noise and stroke width. Avoid irreversible blanket denoising. |
| Candidate extraction | Connected components, contours, skeletons, corners, junctions, multiscale features. |
| Geometry generation | Fit lines, circles, ellipses, arcs, rounded polygons and Béziers; compare fill vs stroke representations. |
| Local decision policy | First try heuristics, boosted trees or a tiny MLP/CNN; rank candidate operations and predict uncertainty. |
| Global organisation | Graph edges for adjacency, symmetry, continuity, occlusion and shared boundaries; optional message-passing network. |
| Gap completion | Optional geometry-token transformer or spline model; retain a simple closure if evidence is weak. |
| Residual handling | Trace only significant unexplained structures; never add pixel residuals merely to erase tiny fit differences. |
| Validation / export | Rasterise, check topology and constraints, sanitise SVG, simplify and record provenance. |

Represent candidate actions as structured IDs and parameters, for example: `FIT_ELLIPSE(region)`, `KEEP_STROKE(chain)`, `MERGE_CURVES(a,b)`, `ENFORCE_SYMMETRY(group)`, `REFINE(path)`, `TRACE_RESIDUAL(region)`, `ACCEPT`. The model selects an existing proposal or bounded optimisation action. Solvers determine precise coordinates. Invalid actions are masked.

**Selective fallback:** protect accepted geometry with tolerances; evaluate residuals against edge salience, stroke continuity and local structure. If a smooth curve is within acceptable fit error, keep it rather than tracing its pixel mismatch. Preserve tiny purposeful marks, hatching and lettering using separate paths or a deliberate detail mode. Fall back conservatively when a candidate would introduce unjustified inferred geometry.

---

## 5. Data and training programme

1. Establish an oracle: enumerate candidate operations on a bounded region and select the best valid result using the evaluator. Train supervised candidate ranking before using any LLM teacher.
2. Use a stronger teacher to explore genuinely difficult multi-step states offline. Capture tool actions, intermediate states, scores and counterfactuals, not just final SVGs.
3. Correct covariate shift with DAgger-style dataset aggregation [15]: run the student, collect its actual mistakes, relabel them with the oracle or teacher and retrain.
4. Consider outcome-based RL only if long-horizon decisions improve beyond supervised ranking. RLRF [16] is a direct precedent for rendering-based learning.

---

## 6. Evaluation, resource budgets and release gates

Evaluate quality at equal complexity and complexity at equal fidelity using `strata-models` evals (`vectorise-plates.toml` and starter fixtures):

- **Visual fidelity:** `vec_ssim`, `vec_ink_f1`, `vec_tone`, `vec_colour`
- **Compactness:** `vec_kb`, `vec_nodes`
- **Deployment:** `latency_s`, `cost_usd`, `failed`, peak RSS/VRAM
- **Human editability:** blind judging (`judge = true`)

### Experiment order

1. Potrace/VTracer plus tuned numerical simplification; establish Pareto baselines.
2. StarVector-1B and available sketch models (`Deep Sketch Vectorization`, `SLD-Vectorization`, `SuperSVG`); test real scans and exact complexity budgets.
3. Local oracle-ranked candidates; add a compact learned scorer and compare with heuristics.
4. Test rounded polygon grammar and specialised junction/curve completion independently.
5. Add graph policy, teacher distillation or RL only for demonstrated residual failure modes.

---

## 7. Research references and implementation links

[1] Peter Selinger, Potrace; Vision Cortex, VTracer. https://potrace.sourceforge.net/ · https://github.com/visioncortex/vtracer
[2] Magne et al. (2025), Single-Line Drawing Vectorization, CGF. https://github.com/tanguymagne/SLD-Vectorization
[3] Yan et al. (2024), Deep Sketch Vectorization via Implicit Surface Extraction, SIGGRAPH. https://github.com/Nauhcnay/Deep-Sketch-Vectorization
[4] Jiang et al. (2026), Underdraw: Curve-Space Completion for Amodal Image Vectorization. https://arxiv.org/html/2611.36075v1
[5] Rodriguez et al., StarVector-1B (Apache 2.0). https://huggingface.co/starvector/starvector-1b-im2svg · https://github.com/joanrod/star-vector
[6] Gehlaut et al. (2026), VectorArk, CVPR. https://arxiv.org/html/2605.24398v1 · https://vectorark.github.io/
[7] Hugging Face (2025), SmolVLM. https://arxiv.org/abs/2504.05299
[8] Hu et al. (2024), SuperSVG, CVPR. https://github.com/sjtuplayer/SuperSVG
[9] OmniSVG (2025). https://github.com/OmniSVG/OmniSVG
[10] Egiazarian et al. (2020), Deep Vectorization of Technical Drawings, ECCV. https://arxiv.org/abs/2003.05471
[11] Hoshyari et al. (2018), Perception-Driven Semi-Structured Boundary Vectorization, SIGGRAPH.
[12] Li et al. (2020), DiffVG, ACM TOG.
[13] LIVE (2022). https://github.com/Picsart-AI-Research/LIVE-Layerwise-Image-Vectorization
[14] Zhao et al. (2025), AdaVec, CVPR.
[15] Ross, Gordon and Bagnell (2011), DAgger.
[16] Rodriguez et al. (2025), RLRF, NeurIPS. https://starvector.github.io/rlrf/
[17] Thinking Machines Lab, Tinker. https://tinker-docs.thinkingmachines.ai/tinker/
