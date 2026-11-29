# Agentic vectorisation of scanned illustrations
## Research review and technical investigation specification

**Version:** 0.1 · **Literature review:** 29 November 2026 · **Status:** research programme, not a production specification

## Executive summary

Develop a computational graphics harness that enables an inexpensive vision-language model (initially Claude Haiku) to reconstruct detailed scanned illustrations into compact, editable vector graphics more successfully than a frontier model (initially Claude Opus) generating SVG directly. The distinguishing contribution is the harness: representations, geometric algorithms, specialist learned models, candidate search, perceptual evaluation and structured visual feedback. The language model should make high-level decisions only where they genuinely add value.

The desired output is not a literal vector encoding of the pixels. Recover continuous strokes, meaningful filled regions, geometric primitives, repeating motifs, hatching and object structure wherever supported by evidence. Preserve unstructured but meaningful detail using conventional contour tracing. Deliberately tolerate small discrepancies when correcting them would produce less useful geometry. Never make successful semantic inference a prerequisite for obtaining a usable vectorisation.

This is an empirical research proposal. Existing work supports individual mechanisms but does not establish their combined effectiveness on complex historical scans, nor that Haiku will beat Opus. The first deliverable should be an evaluation workbench with interchangeable backends, not a large application or newly trained model.

# Part I — Research review

## 1. Problem formulation

Potrace is a sophisticated polygon-to-Bézier contour tracer, not a pixel-by-pixel encoder [R01]. Its limitation is representational: both edges of a pen stroke become a filled outline, junctions are represented by the union of ink regions, and repeated geometry is typically encoded independently. A scan may require many control points merely to reproduce irregular boundaries. Such a result can be faithful yet difficult to edit and unnecessarily large.

Rasterisation is many-to-one. A raster cannot uniquely identify original pen trajectories, intended symmetry, hidden geometry or the artist's underlying drawing program. Consequently we seek plausible, economical, observable reconstructions under a chosen fidelity policy, not recovery of an unknowable ground truth. Historical engraving, in particular, may contain meaningful irregularities rather than scanning defects. Do not equate smoothness with correctness.

Distinguish these reconstruction problems:

| Problem | Desired representation | Typical failure |
|---|---|---|
| Filled-region tracing | Closed contours and holes | Noise encoded as geometry |
| Stroke reconstruction | Centrelines, widths, joins, endpoints | Fragmented or incorrectly connected strokes |
| Geometric fitting | Lines, arcs, ellipses, splines | Over-regularisation of freehand art |
| Layer reconstruction | Ordered regions and occlusion | Incorrectly completing hidden content |
| Semantic grouping | Objects and parts | Incorrect boundaries or invented features |
| Procedural reconstruction | Shared templates, hatch families, patterns | Erasure of intentional variation |
| SVG optimisation | Compact valid serialisation | Smaller bytes without better editability |

## 2. Classical geometry and specialist stroke recovery

The highest-priority research branch for scanned monochrome line art is stroke topology, not general image-to-SVG generation.

| ID | Research / implementation | Contribution and relevance | Investigation |
|---|---|---|---|
| R01 | [Selinger, Potrace: a polygon-based tracing algorithm (2003)](https://potrace.sourceforge.net/potrace.pdf); [software](https://potrace.sourceforge.net/) | Binary contour extraction, smoothing and curve optimisation | Strong baseline with parameter sweeps; fallback for filled and ambiguous regions |
| R02 | [VTracer](https://github.com/visioncortex/vtracer) | Colour-capable region tracing; Rust implementation | Compare size, geometry and high-resolution throughput |
| R03 | [AutoTrace](https://github.com/autotrace/autotrace) | Outline and centreline tracing | Classical stroke baseline |
| R04 | [Fidelity vs. Simplicity: A Global Approach to Line Drawing Vectorization (SIGGRAPH 2016)](https://www-sop.inria.fr/reves/Basilic/2016/FLB16/) | Directly balances geometric fidelity with curve number and degree | Reproduce principle and inspect available executable; important intellectual precedent |
| R05 | [Vectorization of Line Drawings via Polyvector Fields (2018–19)](https://dspace.mit.edu/entities/publication/65581613-d48e-42be-b71d-6dcecb16eccf); [code](https://github.com/bmpix/PolyVectorization) | Directional fields for intersecting strokes | Compare junction routing and topology |
| R06 | [Keypoint-Driven PolyVector Flow](https://github.com/ivanpuhachov/line-drawing-vectorization-polyvector-flow) | Keypoint-aware geometric reconstruction | Evaluate on corners and intersections |
| R07 | [Deep Vectorization of Technical Drawings (2020)](https://github.com/Vahe1994/Deep-Vectorization-of-Technical-Drawings) | Learned primitive recovery and optimisation | Technical drawings; test transfer to artistic linework |
| R08 | [Virtual Sketching (2021)](https://github.com/MarkMoHR/virtual_sketching) | Sequential neural pen simulation | Compare number and continuity of recovered strokes |
| R09 | [Deep Sketch Vectorization via Implicit Surface Extraction (SIGGRAPH 2024)](https://cragl.cs.gmu.edu/sketchvector/) | Learned distance fields and key geometric information, followed by dual-contouring reconstruction | Primary learned stroke backend |
| R10 | [SketchKit](https://github.com/CISLab-HKUST/SketchKit); [vectorisation documentation](https://cislab.hkust-gz.edu.cn/projects/sketchkit/docs/manual/4_vectorization.html) | Common interface for DeepVecSIG24 and LineDrawer | First integration spike; compare both methods without committing to either |
| R11 | [LineDrawer (2025)](https://www.sciencedirect.com/science/article/pii/S0097849325002067) | Perception-inspired stroke decomposition | Test via SketchKit; inspect stroke splitting and merging |
| R12 | [Single-Line Drawing Vectorization (2025)](https://doi.org/10.1111/cgf.70228); [code](https://github.com/tanguymagne/SLD-Vectorization) | Recovery of a single self-intersecting trajectory | Restricted use case, useful routing ideas |
| R13 | [Stroke Vectorization via Involution Prediction (VMV 2026)](https://diglib.eg.org/items/a1d8cc89-ccac-4932-b3c4-65eaf64623de); [code/checkpoints](https://github.com/verven/InvolutionStrokeVectorization) | Separates centreline geometry from learned pairing of branches through junctions | High priority for complex intersections; measure topology, not just appearance |
| R14 | [2D Gaussian Splatting for Bézier Spline Line Art Vectorization (SIGGRAPH 2026)](https://igl.ethz.ch/projects/2DGS-vectorization/) | Skeleton subgraphs split using semantic/depth features; spline and brush-appearance optimisation | Important for variable-width artistic strokes; public implementation not established in this review |
| R15 | [State-of-the-art Report in Sketch Processing (2025)](https://onlinelibrary.wiley.com/doi/10.1111/cgf.70079) | Comprehensive survey of cleanup, grouping and vectorisation | Use to expand literature and identify suitable datasets |
| R16 | [Inkvec](https://github.com/logolabs/inkvec) | Recent compactness-oriented tracing project with geometric simplification | Promising baseline; treat project-reported benchmarks as unvalidated |

R04 is particularly important: balancing simplicity against observation fidelity was already studied a decade ago. R09 and R13 offer different ways of recovering structure unavailable to ordinary contour tracers. R14 suggests that brush appearance and geometry should remain separate in the internal representation. None establishes general success on degraded engravings.

Additional reading queue: [Topology-Driven Vectorization of Clean Line Drawings (2012)](https://la.disneyresearch.com/wp-content/uploads/Topology-Driven-Vectorization-of-Line-Drawings-Paper.pdf), [arbitrary-thickness vectorisation (2022)](https://doi.org/10.1111/cgf.14485), [coarse-to-fine curve network optimisation (2023)](https://doi.org/10.1111/cgf.14787), and [SmartTracer (2026)](https://doi.org/10.1016/j.cagd.2026.102568). Verify exact methods, code availability and applicability during the implementation survey.

## 3. Decomposition, hierarchy and layers

A complex illustration need not be solved as one large sequence of SVG commands. Region proposals can dramatically narrow the geometry problem; they must nevertheless allow overlap, shared boundaries and strokes crossing semantic regions.

| ID | Research | Contribution / application |
|---|---|---|
| R17 | [InkLayer: Instance Segmentation of Scene Sketches Using Natural Image Priors (SIGGRAPH 2025)](https://inklayer.github.io/); [code](https://github.com/miatang13/InkLayer); [InkScenes dataset](https://www.inkscenes-dataset.com/) | Sketch-specific instance segmentation, layer ordering and optional completion. Compare against generic segmentation on sparse and dense line art. |
| R18 | [Illustrator's Depth: Monocular Layer Index Prediction for Image Decomposition (CVPR 2026)](https://openaccess.thecvf.com/content/CVPR2026/html/Maruani_Illustrators_Depth_Monocular_Layer_Index_Prediction_for_Image_Decomposition_CVPR_2026_paper.html); [code](https://github.com/nissmar/illustrators_depth) | Predicts discrete stacking order and integrates with tracing. Direct evidence for the usefulness of learned decomposition followed by traditional geometry. |
| R19 | [Lang-SVG: Hierarchical Image Vectorization with Language Priors (2026)](https://arxiv.org/abs/2611.15941); [project](https://xiliu8006.github.io/Lang-SVG/) | Hierarchical language-guided decomposition; directly relevant to the agent's region graph and labels. |
| R20 | [LayerPeeler: Autoregressive Peeling for Layer-wise Image Vectorization (SIGGRAPH Asia 2025)](https://layerpeeler.github.io/); [code](https://github.com/kingnobro/LayerPeeler) | Progressive separation and completion of layers. Hidden geometry must be flagged as inferred, not observed. |
| R21 | [AmodalSVG: Amodal Image Vectorization via Semantic Layer Peeling (2026 preprint)](https://arxiv.org/abs/2604.10940) | VLM-guided semantic decomposition, inpainting and per-layer primitive budgets. Investigate budgets independently of completion. |
| R22 | [SuperSVG (2024)](https://github.com/sjtuplayer/SuperSVG); [SuperSVG++ (2026)](https://orca.cardiff.ac.uk/id/eprint/190597/) | Superpixel-based reconstruction, later semantic layered decomposition. |
| R23 | [Layered Image Vectorization via Semantic Simplification (CVPR 2025)](https://szuviz.github.io/layered_vectorization/) | Coarse-to-fine reconstruction guided by simplified raster images. Compare against direct residual addition. |
| R24 | [AnchorFlow: Learning Anchor Placement for Faithful and Editable SVG Reconstruction (2026 preprint)](https://arxiv.org/abs/2605.19551) | Predicts sparse designer-like anchors and fits curves. Especially relevant for component-level fitting; results on clean single paths do not imply success on engraving scans. |
| R25 | [Segment Anything 3](https://github.com/facebookresearch/sam3) | Generic promptable region proposals; benchmark against sketch-specific methods rather than assume superiority. |

R18 is the most direct precedent for the hybrid decomposition/tracing hypothesis; R19 for language-assisted hierarchy. R17 is more directly targeted at line drawings. The distinction between semantic object segmentation and geometric ink decomposition is essential: a leaf, its contour, veins and hatching are overlapping analytical entities, not mutually exclusive pixel classes.

## 4. Specialised SVG generation models

| ID | Research | Role |
|---|---|---|
| R26 | [StarVector (CVPR 2025)](https://openaccess.thecvf.com/content/CVPR2025/html/Rodriguez_StarVector_Generating_Scalable_Vector_Graphics_Code_from_Images_and_Text_CVPR_2025_paper.html); [code/models](https://github.com/joanrod/star-vector) | Image/text-to-SVG foundation model; baseline and region-level candidate generator |
| R27 | [OmniSVG (NeurIPS 2025)](https://omnisvg.github.io/); [code/models](https://github.com/OmniSVG/OmniSVG) | More complex illustrations, specialised tokenisation, MMSVG data |
| R28 | [VectorArk (CVPR 2026)](https://openaccess.thecvf.com/content/CVPR2026/html/Gehlaut_VectorArk_Learning_Practical_Image_Vectorization_with_Rounded_Polygon_Representation_CVPR_2026_paper.html); [project](https://vectorark.github.io/) | Rounded polygon representation and real-world robustness; investigate intermediate representation and SArena benchmark |
| R29 | [DuetSVG](https://intchous.github.io/DuetSVG-site/) | Joint raster and SVG token prediction provides visual guidance |
| R30 | [Rendering-Aware Reinforcement Learning for Vector Graphics Generation](https://starvector.github.io/rlrf/) | Training from rendered output with reconstruction, semantic and code-efficiency rewards |
| R31 | [IntroSVG](https://github.com/gitcat-404/IntroSVG) | Generator/critic approach; primarily text-driven generation, adjacent rather than direct evidence |

Use these models as competing proposal generators, not necessarily the primary reconstruction engine. Evaluate on full images and isolated components, with identical source crops and export constraints. Models trained on digital illustrations may hallucinate or regularise historical linework excessively; context limits and coordinate quantisation also matter. Specialist models' benchmark results are not comparable across different datasets or rendering settings.

## 5. Inverse rendering and efficient parameterisation

| ID | Research / implementation | Role |
|---|---|---|
| R32 | [Li et al., Differentiable Vector Graphics Rasterization for Editing and Learning (2020)](https://people.csail.mit.edu/tzumao/diffvg/); [DiffVG](https://github.com/BachiLi/diffvg) | Continuous optimisation of geometry, width, opacity and appearance through rendered loss |
| R33 | [Towards Layer-Wise Image Vectorization / LIVE (CVPR 2022)](https://openaccess.thecvf.com/content/CVPR2022/html/Ma_Towards_Layer-Wise_Image_Vectorization_CVPR_2022_paper.html); [code](https://github.com/Picsart-AI-Research/LIVE-Layerwise-Image-Vectorization) | Progressive addition of paths with component-wise initialisation and topology-aware objectives |
| R34 | [Optimize & Reduce: A Top-Down Approach for Image Vectorization (AAAI 2024)](https://mlanthology.org/aaai/2024/hirschorn2024aaai-optimize/) | Start with many shapes and reduce them through optimisation; counterpart to progressive addition |
| R35 | [Less is More: Efficient Image Vectorization with Adaptive Parameterization / AdaVec (CVPR 2025)](https://openaccess.thecvf.com/content/CVPR2025/html/Zhao_Less_is_More_Efficient_Image_Vectorization_with_Adaptive_Parameterization_CVPR_2025_paper.html); [code](https://github.com/IMU-Group/AdaVec) | Adaptive path/control-point budgets, decomposition and differentiable refinement |
| R36 | [CLIPasso: Semantically-Aware Object Sketching (SIGGRAPH 2022)](https://arxiv.org/abs/2202.05822); [code](https://github.com/yael-vinker/CLIPasso) | Perceptual abstraction under stroke-count budgets; useful objectives but intentionally not facsimile reconstruction |
| R37 | [Primitive](https://github.com/fogleman/primitive); [Geometrize](https://github.com/Tw1ddle/geometrize-lib); [Primeval](https://github.com/domoarigatomrburato/primeval) | Practical greedy primitive approximation; adapt candidate generation/search rather than copy painterly output |
| R38 | [Editable Image Geometric Abstraction via Neural Primitive Assembly (ICCV 2023)](https://openaccess.thecvf.com/content/ICCV2023/html/Chen_Editable_Image_Geometric_Abstraction_via_Neural_Primitive_Assembly_ICCV_2023_paper.html); [ClipArtVectorization / PolyFit](https://www.cs.ubc.ca/labs/imager/tr/2020/ClipArtVectorization/) | Geometric primitives and perceptually meaningful abstraction |

The architecture should combine bottom-up substitution of expensive traced geometry with top-down reconstruction of meaningful detail. Continuous optimisation is an optional candidate refiner, not a replacement for discrete decisions about what representation to use. Differentiable rendering can overfit scanning noise if the objective rewards it.

## 6. Agentic correction and interface design

| ID | Research / implementation | Implication |
|---|---|---|
| R39 | [RefineSVG (ACM Multimedia 2026)](https://github.com/liuxiaobo66/RefineSVG) | Specialised model receives draft rendering and discrepancy map; evidence for feedback in trained models |
| R40 | [Render-in-the-Loop: Vector Graphics Generation via Visual Self-Feedback (ECCV 2026)](https://arxiv.org/abs/2604.20730); [code](https://github.com/Yukinonooo/Render-in-the-Loop) | Interleaved generation and visual feedback, rather than waiting for complete SVG |
| R41 | [Evaluating Constrained Iterative Refinement for SVG Generation with Off-the-Shelf VLMs (2026)](https://arxiv.org/abs/2608.28678) | Counterevidence: constrained decoding improves validity, but visual self-correction is unreliable and repeated refinement can degrade results |
| R42 | [SWE-agent: Agent-Computer Interfaces Enable Automated Software Engineering (NeurIPS 2024)](https://arxiv.org/abs/2405.15793) | Domain-specific interfaces can materially improve agent performance; transfer to graphics remains a hypothesis |
| R43 | [Toolformer (2023)](https://arxiv.org/abs/2302.04761) | Tools can compensate for model limitations; trained tool-use setup is not equivalent to our agent |
| R44 | [AgentFloor (2026 preprint)](https://arxiv.org/abs/2605.00334) | Smaller models can perform many structured, short-horizon tool tasks; limited benchmark and no illustration evidence |
| R45 | [agent-svgtools](https://github.com/wyrd-company/agent-svgtools); [documentation](https://wyrd.foo/docs/agent-svgtools/) | Agent-oriented rendering, localisation, auditing and comparison; inspect tool contract before reimplementing |
| R46 | [png2svg](https://github.com/iannuttall/png2svg) | Agent-led geometric reconstruction of logos/icons; precedent for clean reconstruction rather than literal tracing |
| R47 | [svgsmith](https://github.com/realproject7/svgsmith) | Tracer selection, verification and agent-friendly CLI; baseline/integration candidate |

R41 is as important as R39–40: feeding an LLM a diff map and telling it to improve arbitrary path coordinates is not a reliable method. Candidate-based tool calls, measured operations, transactional validation and retention of the best state are central safeguards. The model must have leverage over the result rather than merely more opportunities to make mistakes.

## 7. Procedural reconstruction and perceptual objectives

Research beyond conventional vectorisation is especially promising for patterned ornament and engraved shading. [DreamCoder (PLDI 2021), R48](https://doi.org/10.1145/3453483.3454080) learns reusable program abstractions, including in inverse graphics. [ShapeCoder (SIGGRAPH 2023), R49](https://arxiv.org/abs/2305.05661) discovers reusable abstractions from unstructured primitives. These are adjacent methods, not drop-in scanned-art vectorisers. Their relevance is the minimum-description-length formulation: reusable definitions can replace many independent parameters. Start with fixed procedural families, not unrestricted program synthesis.

For perceptual metrics investigate [LPIPS, R50](https://arxiv.org/abs/1801.03924), [DINOv2, R51](https://arxiv.org/abs/2304.07193), [clDice, R52](https://arxiv.org/abs/2003.07311), [SSIM, R53](https://doi.org/10.1109/TIP.2003.819861) and [DreamSim, R54](https://arxiv.org/abs/2306.09344). LPIPS and feature embeddings may fail on thin strokes and text; clDice measures skeleton connectivity rather than artistic intent and originates in tubular segmentation. Calibrate against human judgements on the actual corpus. Do not use any metric as a sole acceptance criterion.

Additional research tracks: structure tensors and Gabor filters for hatch orientation; FFT/autocorrelation for spacing; steerable filters and line fields for curved hatching; Procrustes alignment and shape descriptors for motifs; robust fitting and minimum-description-length model selection; halftone detection and document-image binarisation; shape grammars and inverse procedural modelling. Search specifically for historical engraving and print reproduction datasets. These are proposed avenues, not verified solutions to the complete task.

# Part II — Technical investigation specification

## 8. Hypotheses, goals and non-goals

**H1 — Harness leverage:** Haiku with the full harness beats Opus direct SVG generation in human-rated clean reconstruction and produces more compact/editable vectors at matched fidelity, with lower total cost.

**H2 — Agent contribution:** Haiku with the harness beats an otherwise identical deterministic controller on ambiguous structural decisions; without this result a language model is unnecessary.

**H3 — Model substitution:** Haiku and Opus using the same harness perform similarly, suggesting that the hard numerical work has been successfully delegated.

**H4 — Selective residuals:** tolerance-aware coverage, structural residual classification and candidate substitution beat literal signed residual tracing on the fidelity–complexity frontier.

**H5 — Mixed representations:** centreline, primitive and procedural representations plus fallback contours outperform contour-only simplification at matched visual quality.

**H6 — Iteration:** bounded feedback improves quality per unit cost compared with one-shot decisions; improvements plateau and can be detected reliably.

Goals: fully vector SVG by default, with semantic groups where credible; preserve essential source features and intentional style; high-resolution support; reproducible evaluation; external state, reversible editing and deterministic fallback. Initial scope: monochrome and limited-palette illustration, prioritising scans rather than logos. A clean reconstruction is the default policy. Optional facsimile and abstraction modes support controlled variation.

Non-goals: perfect recovery of original drawing order, universal photographic vectorisation, hallucinated completion of occluded artwork, training a general-purpose SVG foundation model, full editor UI, production API/SLA. Raster texture embedding is a separate optional mode and must never be passed off as pure vector output.

## 9. Architecture: tools, not a monolithic model

```mermaid
flowchart TD
  A[Source and scan analysis] --> B[Full conventional trace baseline]
  A --> C[Multi-scale region and stroke proposals]
  B --> D[Scene graph and candidate store]
  C --> D
  D --> E[Deterministic candidate generation and screening]
  E --> F{Ambiguous useful decision?}
  F -->|No| G[Deterministic selection]
  F -->|Yes| H[Haiku with local evidence]
  H --> I[Fit, group, replace or inspect tools]
  I --> G
  G --> J[Transactional render and verification]
  J --> K[Selective residual analysis]
  K -->|Meaningful unexplained structure| E
  K -->|Unresolved detail| L[Local contour fallback]
  K -->|Explained or immaterial| M[Accept best feasible scene]
  L --> J
  M --> N[SVG and report]
```

Three levels of computation, in preferred order: deterministic geometry and validation; specialised learned perception and ranking; general-purpose language-model reasoning. The controller manages a priority queue, region dependencies, cost budget, version history, retries and stopping. The model selects candidate actions only at ambiguous points. Use no arbitrary SVG code execution in the default controller.

Bootstrap with a conventional full-image trace; retain it immutably as a comparison and fallback. A candidate may replace portions of the baseline or propose new structure from the original scan. Never assume that adding a residual is harmless: verify the whole affected composite. The fallback guarantees a valid conventional output when the tracer succeeds, not perfect fidelity or artistic quality.

### 9.1 Implementation modules (provisional)

| Module | Responsibilities |
|---|---|
| ingest | Decode, immutable source and metadata, DPI/colour/alpha, preprocessing views |
| regions | Region proposal graph, overlapping masks, tiles, transforms, layer order |
| geometry | Curves, strokes, primitives, spatial index, topology, boolean operations |
| backends | Adapters for classical tracing, specialist models and fitters |
| candidates | Alternative representations, provenance, dependency tracking, cached metrics |
| evaluator | Rendering, multiscale comparisons, residual classification, complexity, hard guards |
| controller | Scheduling, deterministic selection, budgets, rollback, fallback |
| agent | Provider-agnostic tool client, prompt/context builder, bounded decision loop |
| export | SVG compiler, optional expanded/interoperable export, optimisation, verification |
| benchmark | Corpus manifests, versioned experiments, reports, comparisons and replay |

Prototype in Python with typed models and NumPy arrays; use subprocess/container adapters to isolate incompatible research dependencies. Rust/C++ geometry where it demonstrably improves performance. A CLI and static HTML comparison gallery precede an interactive application. MCP exposure is optional; keep the typed internal tool contracts independent of transport. The user did not prescribe a runtime or language; these are research defaults.

## 10. Internal representation and invariants

SVG is an export format, not the source of truth. SVG's ordinary stroke-width property is constant along a path. Variable-width centrelines need a richer internal model and may compile to outlines, preserving editability in the project representation even if the SVG has more coordinates.

```yaml
project:
  source: {id: sha256, width: 4800, height: 3200, units: source_px}
  policy: clean_v1
  baseline_scene: scene_0
  accepted_scene: scene_12
region:
  id: r17
  parent_ids: [r3]
  evidence: [mask_17, crop_17, junctions_4]
  relations: {overlaps: [r21], shares_strokes: [s9]}
  label: leaf_outline
  label_confidence: 0.71
  status: accepted_with_tolerance
component:
  id: c17
  source_regions: [r17]
  z_order: 12
  representation: variable_width_stroke
  geometry_ref: geom_61
  appearance_ref: ink_2
  candidates: [cand_13, cand_14, cand_15]
  accepted_candidate: cand_14
  provenance: {backend: fitter, version: pinned, seed: 0}
  coverage_ref: coverage_61
  ignored_residuals: [res_8]
  uncertainty: observed_geometry
```

This is illustrative, not a final schema. Define types for line, circle, ellipse, arc, polyline, cubic/quadratic splines, variable-width stroke, filled contour with holes, repeated instance, hatch family, group, clip/mask, gradient and fallback fragment. Explicitly track observed versus inferred geometry, source evidence, confidence, coordinate transforms and dependencies. Store large geometry and masks in a content-addressed artifact store, not model context.

Invariants: stable IDs, global source-coordinate alignment, immutable original and baseline, no dangling references, valid geometry and layering, deterministic export given a scene/version, reversible accepted operations, and traceable reasons for ignored residuals. Shared strokes may have multiple memberships but render once. Crops and tiles preserve transforms and stitching information.

## 11. Stage A — preprocessing and structural proposals

Generate several analysis views: original colour/intensity; adaptive binary ink mask; soft ink probability; local noise and stroke-width estimate; edges; distance transform; skeleton graph; background/halftone classification. Test global Otsu and adaptive Sauvola thresholding, local contrast correction, morphology, illumination removal and optional learned cleanup. Do not overwrite source or irreversibly erase thin marks. Evaluate threshold sensitivity and avoid hard-coded resolution-dependent parameters.

Propose regions at multiple scales from connected components, skeleton graph components, watershed/superpixels, local thickness/texture, semantic segmentation (R17/R25) and layer order (R18). Keep overlapping regions and hierarchical relationships. Dense linework may form one connected component; split via junctions, orientation, local motifs and semantic evidence, not connected components alone. Process tiled high-resolution views with overlap, then reconcile boundary-crossing geometry. Evaluate seam artefacts and global consistency.

## 12. Stage B — competing reconstruction candidates

For each region, generate candidates appropriate to measured characteristics, not a single chosen algorithm:

| Family | Candidate generation | Validation |
|---|---|---|
| Simple geometry | Robust line/arc/ellipse fit, RANSAC, geometric least squares | Residual, curvature, aspect, corner and endpoint consistency |
| Freeform curves | Adaptive spline fitting, split/merge, tangent constraints | Edge/centreline distance, width, continuity |
| Strokes | Classical skeleton + branch routing, SketchKit, Involution | Junction pairing, stroke count, topology and width |
| Filled shapes | Potrace, VTracer, Inkvec, anchor fitting | IoU, holes, boundary and parameter count |
| Hatching | Orientation, spacing, family detection, clipped pattern or individual curves | Direction/spacing distribution, local density, meaningful line variations |
| Repeated motifs | Shape matching, registration, shared template and affine or limited nonrigid transforms | Match residual per instance, independence of actual differences |
| Specialist SVG | StarVector, OmniSVG and other available models on crops | Render validity, local geometry, hallucination, complexity |
| Existing vector simplification | Merge, substitute primitive, reduce anchors, deduplicate definitions | Rendered comparison and topology guards |

Generate candidates cheaply first; run expensive methods only if expected improvement warrants their cost. Use coarse-to-fine fitting, adaptive budgets and multistart search where needed. Keep nondominated candidates; include the current accepted representation and relevant baseline as controls. A candidate should return a measured improvement, a complexity delta and relevant visual evidence, not simply a new SVG.

## 13. Stage C — selective residuals and intentional simplification

The central design principle is that some image differences are desirable. A smooth approximation of a wobbly line can be preferable to an exact outline. A naive subtraction followed by tracing would undo that gain. Residual ink must be classified relative to a reconstructed structure, not simply declared missing.

Let I be the source ink coverage, R(V) the antialiased rendered vector coverage, and E = I - R(V). Positive E is missing ink; negative E is excess ink. Preserve both signs. Compute a separate structure-aware explanation mask for each accepted component. It represents source marks plausibly explained by that component, even when the raster differs. Use local tolerances normalised by width, scan uncertainty and semantic importance; never indiscriminately dilate the entire reconstruction.

### 13.1 Residual classification

| Category | Evidence | Preferred action |
|---|---|---|
| Explained boundary variation | Near existing curve; consistent tangent/normal displacement; no new branch or feature | Accept existing geometry, record tolerance |
| Geometric misfit | Systematic deviation or wrong proportions beyond tolerance | Refit or replace the existing primitive |
| Width/appearance misfit | Matching centreline, inconsistent cross-section or tone | Adjust width/appearance if meaningful |
| Missing structure | Unmatched skeleton, new junction, separate feature or semantically important mark | Generate a stroke/primitive/region candidate |
| Missing texture | Coherent repeated marks, density, direction, stippling | Fit pattern or individual strokes; otherwise local trace |
| Excess geometry | Unsupported branch, wrong hole, crossing or overdraw | Trim/refit/replace; use masks only if justified |
| Incidental noise | Scan artefacts supported by local statistics and context | Ignore, record confidence and reason |
| Ambiguous | Competing explanations or uncertain intention | Compare candidates, optionally ask agent; preserve via fallback if important |

Begin with distance-transform bands and connected residual components. Improve using tangent alignment, skeleton correspondences, local curvature and width, corner/junction preservation, foreground/background topology, and evidence from different binarisations. A thin new parallel stroke close to an existing one must not be swallowed by a broad tolerance band; check one-to-one centreline correspondence and separate local maxima. Conversely a displaced existing stroke must not produce two corrective slivers. Evaluate these cases explicitly.

A region may be accepted with known residuals. Store a residual ledger containing source location, class, confidence, related component, tolerance and action. Accepted residuals should not repeatedly re-enter the work queue unless their dependencies change or the fidelity policy is changed. The final report visualises ignored and unresolved marks separately.

### 13.2 Fallback policy

When specialist and primitive methods cannot produce an acceptable reconstruction, trace the coherent unexplained region with a conventional contour engine. Include necessary context padding and resolve overlap against accepted geometry. Prefer replacing a whole local component with its baseline representation over accumulating complicated positive and negative patches. Use a signed mask/Boolean correction only if it improves the total scene under the selected policy and remains editable. Keep fallback paths in labelled groups with provenance.

The system is not obliged to close the pixel gap after a region passes its perceptual constraints. Purely literal residual tracing is an ablation baseline, not the default policy. Preserve unresolved important details when uncertainty remains; only ignore discrepancies with positive evidence that they are immaterial or within the configured tolerance.

## 14. Stage D — evaluation and candidate selection

Use constrained multi-objective optimisation rather than a global pixel score. A provisional formulation:

```
minimise C(V) subject to:
  D_perceptual(I, R(V)) <= policy_limit
  D_geometry(I, R(V), evidence) <= local_tolerances
  D_topology(I, V, evidence) <= allowed_topology_error
  all protected features and export invariants hold
```

There is no universal setting of these tolerances. Calibrate on a development corpus and validate on unseen images. Where appropriate compare candidates using weighted losses, lexicographic rules and a Pareto set. Treat semantic and stylistic judgments as uncertain, not ground truth. Do not permit excellent aggregate similarity to hide deletion of a small but important feature.

Define complexity as a vector of measurements: number of independent geometric scalars, anchors and segments; stroke and object counts; number and reuse of definitions; transform parameters; mask/clip complexity; expanded SVG bytes; raw/minified/gzipped bytes. A compact `<path>` containing thousands of coordinates is not structurally simple. Report internal scene complexity and exported SVG complexity separately. Include the cost of shared definitions and reference overhead; avoid claiming a procedural representation is compact if its required flattened export is enormous.

### 14.1 Fidelity policies

| Policy | Objective | Typical tolerance |
|---|---|---|
| Clean (default) | Preserve meaningful detail and character while regularising nuisance variation | Small, evidence-dependent deviations; keep hatching and significant irregularities |
| Facsimile | Preserve observed ink and genuine irregularities | Stricter edge/width matching; no invented hidden marks |
| Abstract | Preserve principal structures under a stronger complexity budget | May omit secondary detail with explicit reporting |

Offer per-region overrides and protected features. These are provisional policies to be calibrated, not fixed numeric settings or a promise that all artistic distinctions can be inferred.

### 14.2 Feedback packet

The agent receives compact, comparable observations: overview with numbered regions; source crop at native detail; candidate renders at matching scale; foreground/edge overlays; filtered residuals; topology warnings; per-candidate complexity and quality deltas; recommendation and uncertainty; prior rejected attempts. Use stable IDs and pixel-to-scene transforms. Visualise individual path/stroke attribution by colouring or isolating relevant components. The agent may request larger context only when needed. Avoid a context window filled with raw XML, dense point arrays or a full-resolution illustration repeated every turn.

## 15. Stage E — agent-facing tool contracts

High-level tools should encapsulate algorithms and candidate searches. Expose measured operations rather than asking the model to calculate coordinates. Prefer choices among a small Pareto-filtered shortlist; provide explicit failure reasons and fallback alternatives. The following is the target interface to refine through experiments, not a requirement to implement every tool immediately.

| Tool | Inputs | Output / contract |
|---|---|---|
| `analyse_image` | source ID, policy | Overview, scan properties, region types, risks, recommended next actions |
| `decompose` | region ID, strategy/budget | Overlapping region proposals, relation graph, confidence, evidence IDs |
| `inspect` | IDs, view types, scale | Local crop, render, stroke/geometry attribution, context and metrics |
| `propose_reconstructions` | region ID, allowed families, budget | Ranked alternatives including baseline and current state; no mutation |
| `find_simplifications` | component/group IDs, tolerance | Proposals for merge, primitive substitution, anchor reduction, deduplication |
| `find_patterns` | region/group IDs | Hatching, repetition, symmetry candidates with fit evidence |
| `compare_candidates` | candidate IDs, policy | Aligned thumbnails, signed and filtered differences, metrics and guards |
| `optimise` | candidate ID, constraints, budget | Refined candidate; preserve original; report convergence/failure |
| `find_unexplained_details` | scene version, region ID | Classified residuals, importance, uncertainty, suggested operations |
| `trace_remaining` | residual/region IDs, engine/budget | Conventional trace candidate with seam/overlap validation |
| `apply_candidate` | candidate ID, expected version | Transactional commit only after validation; new version or typed rejection |
| `critique` | scene/region IDs | Structural, stylistic and visual warnings; independent of proposer where feasible |
| `accept` | region ID, reason, policy, expected version | Mark as sufficiently reconstructed; record tolerated residuals and guards |
| `rollback` | version ID | Restore version or create a new revision pointing to it |

Example read-only response (hypothetical values):

```json
{
  "region_id": "r17",
  "scene_version": "v12",
  "source_kind": "curved_ink_stroke",
  "candidates": [
    {"id": "c1", "kind": "arc", "parameters": 5, "warnings": ["endpoint_misalignment"]},
    {"id": "c2", "kind": "cubic_stroke", "parameters": 8, "guards_pass": true},
    {"id": "c3", "kind": "contour", "parameters": 186, "guards_pass": true}
  ],
  "recommendation": "c2",
  "reason": "c3 mainly reproduces boundary variation; no additional supported branch",
  "unresolved_details": [],
  "evidence": ["crop17", "comparison17", "edge_overlay17"],
  "allowed_actions": ["apply_candidate", "inspect", "propose_reconstructions"]
}
```

The agent might simply select c2. A deterministic rule should do so without a model call when the decision is sufficiently unambiguous. Recommendations are not authoritative: expose the evidence and allow a competing candidate. Use structured outputs, enumerated tool arguments, typed error codes, idempotent read calls and version checks on writes. Limit result sizes and paginate large candidate collections. Validate referenced IDs and prevent stale commits. Every accepted operation must be replayable from stored candidates even if the model is no longer available.

## 16. Controller, iteration and cost control

```python
# Research pseudocode: intentionally backend-independent.
scene = trace_baseline(source)
queue = initialise_regions(source, scene)
best = scene
while queue and budget.available():
    region = queue.pop_highest_expected_value()
    proposals = generate_and_screen(region, scene, budget)
    decision = deterministic_decision(proposals, policy)
    if decision.is_ambiguous and budget.can_call_agent():
        decision = agent_choose(compact_evidence(proposals), allowed_actions)
    trial = apply_to_copy(scene, decision)
    if validates(trial, policy):
        scene = trial
        best = update_best_feasible(best, scene, policy)
        queue.update(affected_regions(scene, decision))
    residuals = classify_residuals(scene, region, policy)
    queue.add(actionable(residuals))
    if region_stalled(region):
        scene = accept_or_fallback(scene, region, policy)
return verify_and_export(best_feasible_including_fallback(scene, best))
```

Budget dimensions: calls, input/output tokens including images, wall time, CPU/GPU seconds, peak memory, estimated monetary cost, candidate expansions and region retries. Maintain cached image analysis, deterministic proposal outputs and rendered artifacts keyed by source/version/backend/settings. Parallelise independent regions; serialize conflicting commits or jointly validate them. Terminate when no actionable residuals remain, improvements fall below calibrated thresholds for a fixed patience window, or the budget is exhausted. Do not return the latest state merely because it is latest. Preserve the best feasible result, including the baseline, for the chosen policy.

Test 0, 1, 3, 5, 10 and 20 decision rounds, but also use fixed spend/time budgets because rounds differ in cost. Compare local and global critique passes. Record every decision, candidate, prompt version, model identifier, seed where available, and latency. Agent failures should not block export. Provider errors or malformed tool calls trigger bounded retries then deterministic fallback.

Use Haiku as the production-target agent in experiments. Pin exact model snapshot/API identifiers at execution time; do not assume that a marketing model name identifies a reproducible endpoint. Use Opus as an experimental comparator and development diagnostic, not a silent escalation in the Haiku arm. If an Opus replay succeeds where Haiku fails, identify whether the missing capability is observation, candidate generation, ranking, planning or instruction following; improve the interface and rerun on a held-out case. Consider local small models or trained decision classifiers only after measuring recurring decision types.

## 17. Supporting implementation inventory

| Area | Candidate libraries / implementations |
|---|---|
| Raster processing | [OpenCV](https://github.com/opencv/opencv), [scikit-image](https://github.com/scikit-image/scikit-image), Pillow, NumPy |
| Skeletons and graph analysis | [Skan](https://github.com/jni/skan), [NetworkX](https://github.com/networkx/networkx), [polyvec](https://pypi.org/project/polyvec/) |
| Fitting and optimisation | [SciPy](https://github.com/scipy/scipy), [FitCurves](https://github.com/volkerp/fitCurves), [arc-line vectorisation](https://github.com/mitmedialab/curvature-segmented-arc-line-vectorization), PyTorch |
| Geometry and spatial operations | [Shapely](https://github.com/shapely/shapely), [Kurbo](https://github.com/linebender/kurbo), [svgpathtools](https://github.com/mathandy/svgpathtools) |
| Simplification | [svg-path-simplify](https://github.com/herrstrietzel/svg-path-simplify), [SVGO](https://github.com/svg/svgo) |
| Rendering | [resvg](https://github.com/linebender/resvg), CairoSVG, browser renderer as interoperability check |
| Differentiable rendering | [DiffVG](https://github.com/BachiLi/diffvg), [PyTorch-SVGRender](https://github.com/QianYu-Lab/PyTorch-SVGRender) |
| Interactive inspection | [Paper.js](https://github.com/paperjs/paper.js), browser SVG/canvas |
| Tracing, learned models and agents | R01–R03, R09–R14, R16–R29, R32–R35, R39–R47 |

These are candidates, not a dependency lockfile. For every backend produce a manifest with repository URL, commit, paper/version, licence for code and weights separately, hardware requirements, installation commands, supported inputs/outputs, maximum practical resolution, runtime, failure modes and adapter tests. Repository links do not establish installation success. In particular check copyleft distribution obligations for tracing engines; subprocess isolation is an engineering convenience, not a blanket exemption from licence obligations.

Use a common adapter interface `propose(source, region, settings, budget) -> Candidate[]`. Test a small set of fixtures before running the corpus. Never download or execute arbitrary code suggested by model outputs. Sandbox research binaries, disable unnecessary network access, cap input dimensions and resource usage. Treat SVG as untrusted XML: reject scripts, event handlers, foreign objects, external references, remote fonts, malicious paths and excessive nesting. Pure-vector output rejects embedded images; validate renderability with two independent renderers for representative samples.

# Part III — Experimental programme

## 18. Corpus and ground truth

Build a stratified corpus, rather than rely on icon benchmarks. Initial proposed pilot: 120 unique images (60 known-vector synthetic scans and 60 actual scans), then expand to 300+ after observing variance and failure modes. Stratify by clean illustration, dense engraving/cross-hatching, botanical/anatomical plates, cartoons/woodcuts, diagrams/maps, and decorative motifs. Include a small limited-palette extension. Split by source artist/collection/template family to prevent near-duplicate leakage. Include high-resolution sources and controlled low-resolution counterparts.

Known-vector subset: use original SVG geometry with meaningful groups and primitives where possible. Simulate DPI variation, blur, antialiasing/rasteriser variation, compression, paper texture, skew, ink spread, dropout and staining. Include controlled fixtures for junctions, small intentional dots versus noise, near-parallel strokes, hatching, thin text, repeated nonidentical motifs, holes and occlusion. Compare against original geometry while recognising that equivalent vector structures may differ.

Real-scan subset: curate public-domain and appropriately licensed works from [Biodiversity Heritage Library](https://www.biodiversitylibrary.org/), [British Library](https://www.bl.uk/), [Internet Archive](https://archive.org/) and [Wikimedia Commons](https://commons.wikimedia.org/). Record per-item provenance and rights. For real scans there is no unique original SVG; use blinded human comparisons, expert annotations of important features and targeted edit tasks. Maintain both raw source and a clearly described cleaned reference where available. Do not evaluate only against our own preprocessing decisions.

External benchmark candidates: [InkScenes](https://www.inkscenes-dataset.com/) (synthetic scene sketches with instance masks), [Rough Sketch Cleanup Benchmark](https://cragl.cs.gmu.edu/sketchbench/), [SVG-Bench / StarVector](https://starvector.github.io/starvector/), MMSVG-2M/MMSVGBench (R27), SArena (R28), SVG-Stack-1K (R39), intersection annotations in R13, and [Quick, Draw!](https://github.com/googlecreativelab/quickdraw-dataset) for simple known stroke trajectories. Use each for its own intended subtask. Audit licenses, overlaps and training-set contamination. Separate clean digital re-vectorisation scores from real scans; public benchmarks may already be in model training sets.

## 19. Measurement protocol

| Axis | Metrics and method |
|---|---|
| Pixel/appearance | Foreground IoU, signed ink error, MAE, SSIM/MS-SSIM; report background-masked and full-frame metrics |
| Geometric | Symmetric distance-transform/Chamfer edge distance, percentile Hausdorff, landmark and curvature error, centreline/width agreement |
| Topology | Connected components, holes, endpoints, junction detection and routing, stroke fragmentation, clDice where meaningful |
| Perceptual | LPIPS, DINO features, DreamSim; calibrate on line art; multiscale rendering and feature-protection checks |
| Stylistic | Blind human preference for preservation of intentional mark variation, proportions, hatching, artistic character |
| Compactness | Independent parameters, paths, segments, anchors, definition and instance counts, masks, raw/minified/gzipped SVG bytes |
| Editability | Recoverable meaningful groups and primitives; time/operations to change a stroke, recolour a part, move a motif, alter hatching without unintended changes |
| Reliability | Invalid SVGs, fallback rate/coverage, hallucinated geometry, crashes, guard rejections, run-to-run variance |
| Cost/performance | Model call counts/tokens/actual spend, specialist GPU time, CPU time, wall time, peak memory, total cost |

Render at source-aligned resolution and several fixed display scales; use a fixed colour/alpha/background protocol. Evaluate high-resolution crops separately: global scores can hide lost local detail. Report both quality–complexity and quality–cost frontiers, including renderer and optimiser costs. Compare at matched budgets or matched quality rather than cherry-picking presets. Sweep conventional tracer parameters thoroughly. Normalise SVG serialisation for bytes comparison without erasing meaningful groups; report optimised and unoptimised sizes.

Human rubric: overall similarity, feature preservation, clean geometry, stylistic preservation and editability as separate scores. Randomise and blind method labels; use at least two independent raters on a pilot subset, adjudicate disagreements and report agreement. Allow ties. Evaluate original scan alongside candidates; do not equate mere preference for cleaner artwork with accurate reconstruction. Use paired image-level bootstrap confidence intervals, stratified results and repeated seeds for stochastic systems. Tune thresholds and prompts on development split only, then freeze them before test evaluation. Report failures as failures rather than excluding them.

## 20. Core comparison and ablations

| ID | Controller/model | Tools | Question |
|---|---|---|---|
| A | None | Potrace/VTracer/AutoTrace/Inkvec sweeps | How strong are ordinary baselines? |
| B | Deterministic | Full available specialist/geometric toolset | What can software alone achieve? |
| C | Haiku | Direct SVG, common validity check | Cheap model without leverage |
| D | Opus | Direct SVG, common validity check | Primary frontier comparison |
| E | Haiku | Render/diff/refine raw SVG | Does feedback alone help? |
| F | Opus | Same render/diff/refine interface | Stronger iterative baseline |
| G | Haiku | Full candidate and feedback harness | Primary target |
| H | Opus | Identical full harness | Is frontier intelligence still necessary? |
| I | Specialist | StarVector/OmniSVG and others as available | How does a trained SVG model compare? |
| J | Optimisation | AdaVec/LIVE/O&R where runnable | How strong is inverse rendering? |
| K | Commercial (optional) | Vectorizer.AI, Recraft, Illustrator Image Trace, Vector Magic | Practical external quality baselines |

Use equivalent image inputs, fidelity instructions and output restrictions; direct generation may use a common SVG parser/render check but not full specialist tools. Record whether models internally resize images. Compare both identical budgets and unrestricted per-method best outcomes within a declared maximum. A cheap model calling expensive GPU models may be more costly than direct Opus; report total system cost, not just LLM fees.

Ablate G by removing one feature family at a time: region decomposition; stroke models; primitive fitting; procedural patterns; specialist SVG proposals; differentiable refinement; structured candidate recommendation; local visual feedback; independent critique; selective residual classification; fallback; rollback/best-state retention. Also compare full-scene versus region-local context, raw code editing versus structured candidate choices, deterministic-only versus agent-only acceptance, and signed pixel residuals versus explanation-aware residuals. For the key interactions test combinations (e.g. segmentation × stroke recovery; feedback × candidate tools), not just single removals. Track performance per iteration and cumulative cost.

### 20.1 Proposed decision gates (to pre-register after pilot)

- H1: G beats D on blinded clean reconstruction preference with a paired confidence interval excluding chance, without materially worse protected-feature accuracy, and is more compact at matched quality. Aim for at least 2x lower total cost; adjust this aspirational target after measuring compute costs, before held-out evaluation.
- H2: G improves on B sufficiently to justify incremental cost and complexity. If not, retain deterministic controller and narrow LLM use to cases where it demonstrably helps.
- H3: pre-register a practical equivalence/noninferiority margin for G versus H (e.g. five percentage points in preference on a calibrated rubric). Do not interpret nonsignificance as equivalence.
- H4/H5: show a better Pareto frontier on real scans, not just synthetic icons; target at least 30% fewer independent parameters at equivalent human-rated quality as an initial engineering aspiration, not an established result.
- H6: demonstrate improvement over one-shot at matched spend, or stop early; reject indefinite refinement.
- Reliability: on valid supported input, retain a valid conventional fallback whenever the tracer succeeds. Report cases that exceed memory/time budgets explicitly. Export must not contain raster embedding in pure-vector mode.

If statistical power is inadequate, report uncertainty and increase corpus size rather than declaring victory. A failure of the Haiku hypothesis is a useful result, not a reason to change the benchmark after observing test results.

## 21. Investigation roadmap and deliverables

| Phase | Work | Deliverable and exit criterion |
|---|---|---|
| 0 — Reproducibility | Corpus manifests, renderer, metrics, backend audit, reproducible environment | Small fixture suite and versioned run format; verified exports |
| 1 — Conventional baseline | Parameter sweeps on Potrace, VTracer, AutoTrace, Inkvec; inspect existing agent tools | Baseline Pareto frontiers and gallery; know what the hybrid must beat |
| 2 — Geometric candidates | Skeleton graph, robust curve/primitive fitting, substitution of expensive contours | Candidate store and deterministic controller; measurable wins on controlled fixtures |
| 3 — Specialist stroke recovery | SketchKit, Involution, PolyVector methods; variable widths; junction tests | Comparative adapter report, identify domain failures |
| 4 — Segmentation | InkLayer, generic segmentation and Illustrator's Depth; tile reconciliation | Region graph and evidence that decomposition improves downstream output |
| 5 — Selective residuals | Signed residuals, tolerance bands, classifier, topology guards, fallback | Controlled missing/excess/near-parallel/noise tests; beat literal residual baseline |
| 6 — Agent harness | Candidate tool contracts, local observations, Haiku/Opus comparison, bounded loops | Replayable agent traces; B–H comparisons on pilot |
| 7 — Procedural abstraction | Hatch families, repeated motifs, symmetry, shared definitions; optional numerical refinement | Demonstrate savings without stylistic loss, otherwise defer |
| 8 — Specialist generation and advanced optimisation | Component-level SVG models, AdaVec/DiffVG, learned anchors as available | Measure marginal gain and cost; remove weak backends |
| 9 — Held-out evaluation | Freeze policy, prompts, corpus and adapters; paired comparisons and human review | Research report, artefacts and go/no-go decisions |
| 10 — Product design (conditional) | Select proven components; UI, packaging and deployment choices | Production spec derived from evidence, not this proposal |

Phases 2–5 can overlap; the order is a suggested investigation path, not a fixed implementation dependency graph. Do not build an elaborate agent controller before the deterministic candidate interface yields credible options. Phase 6 should initially use a thin controller and a few tools; refine the tool vocabulary by inspecting actual failures. Avoid training until a specific repeated failure cannot be solved economically with existing algorithms/models.

Suggested run directory:

```
experiments/<run-id>/
  manifest.json          # corpus split, model/commit IDs, policy, hardware
  inputs.jsonl           # immutable source references
  predictions/           # SVG and scene graphs
  candidates/            # cached geometry and evidence
  renders/               # source-aligned and multiscale comparisons
  traces.jsonl           # tool calls, decisions, budgets, failures
  metrics.jsonl          # per-image per-candidate measurements
  report.html            # comparison gallery and Pareto plots
```

The minimal useful prototype is a command-line workbench that imports one source, produces baseline traces, generates competing local stroke/primitive candidates, renders them, classifies residuals and outputs a validated SVG with metrics and a decision log. The same interface must support scripted deterministic selection and an agent. This is enough to start testing the core hypothesis before building semantic hierarchy or procedural features at scale.

## 22. Risks and open questions

| Risk | Mitigation / investigation |
|---|---|
| Pixel-perfect metric rewards noise | Calibrate structural tolerances and independent human rubric; report pixel metrics separately |
| Simplification deletes important fine detail | Protected features, local topology checks, source-evidence ledger, fallback |
| Segmentation destroys continuous strokes | Overlapping proposals, shared stroke graph, global reassembly |
| Models hallucinate or over-smooth | Local render validation, provenance, conservative fallback, no hidden completion by default |
| Agent repeats bad edits or overfits own critique | Bounded retries, independent guards, best-state tracking, deterministic controller |
| Hatching is genuinely irregular | Fit procedural family only when measured evidence supports it; keep explicit strokes otherwise |
| Full-resolution models exceed resources | Coarse-to-fine tiles, context padding, cached proposals, test seam handling |
| Internal compactness does not translate to SVG | Report both representations, expanded exports, editor compatibility tests |
| Research repositories are brittle or restricted | Pin commits, isolate dependencies, inspect code/weight/data licences, use alternatives |
| Benchmark leakage and unfair model costs | Private held-out scans, stratified splits, exact endpoint versions, cost accounting |

Outstanding decisions: what counts as intentional irregularity in different styles; how to weight small but semantically important features; whether model decisions should be local or hierarchical; how to infer confidence without trusting model self-reports; when an expensive specialist should run; what primitive and procedural vocabulary covers most useful cases; how much true editability standard SVG can preserve; whether the agent can be eliminated from common paths entirely.

## 23. Further reading and research leads

The references above are indexed R01–R54 and include linked primary papers, project pages and repositories. Additional leads from the initial research discussion, to validate during Phase 0 rather than treat as proven dependencies:

- [Differentiable Hierarchical Visual Tokenization](https://dsb-ifi.github.io/dHT/) — region hierarchy and superpixels.
- [DesigNet](https://www.sciencedirect.com/science/article/pii/S0097849326000981) — continuous SVG geometry and design constraints.
- [SketchForge](https://khangcntn123.github.io/SketchForge) — structural strokes versus texture.
- [End-to-End Line Drawing Vectorization](https://research.monash.edu/en/publications/end-to-end-line-drawing-vectorization/) — transformer-based stroke reconstruction.
- [Deep Vectorization of Technical Drawings](https://github.com/Vahe1994/Deep-Vectorization-of-Technical-Drawings), R07 — investigate synthetic degradation and cleaning.
- Document-image restoration and binarisation benchmarks (DIBCO), historical print/engraving segmentation, mathematical morphology and robust scale-space processing.
- Curve approximation using Schneider fitting, dynamic programming for segmentation, robust losses and curvature-adaptive simplification; compare against the classical fidelity/simplicity formulation R04.
- Hatching analysis, directional-field texture synthesis, ornamental motif retrieval, inverse procedural graphics and minimum-description-length program induction (R48–49).
- Model tool-use reliability, structured actions, visual grounding and cost-sensitive routing; distinguish model training improvements from harness improvements (R39–44).
- [Vectorizer.AI](https://vectorizer.ai/), [Recraft](https://www.recraft.ai/), [Adobe Image Trace](https://helpx.adobe.com/illustrator/using/image-trace.html), [Vector Magic](https://vectormagic.com/) — optional black-box comparisons, not evidence of specific internal algorithms.

## 24. Evidence status and next action

This review used public research abstracts, conference/project pages and repository documentation. The core recent papers and major implementations were checked against those public sources; additional references and library links are carried forward as investigation leads and have not all been independently checked in detail. Newest 2026 results, preprints and repository-reported benchmarks should be treated as provisional. No model weights or source repositories were installed, no experiments were run, and no benchmark results were independently reproduced. No claims are made about actual Haiku/Opus performance on this task. The document deliberately avoids combining incomparable published numeric benchmarks into a ranking.

The immediate action is Phase 0–1: create the evaluation workbench and baseline corpus, pin and smoke-test the most promising implementations (Potrace, VTracer, AutoTrace, Inkvec, SketchKit, Involution, agent-svgtools), then construct a primitive-versus-contour candidate generator and selective residual fixtures. Only after establishing a credible deterministic candidate pool should the agent comparison begin.

**Success is not a clever model producing a clever SVG. Success is an inexpensive model making a few well-supported decisions over powerful tools, while the graphics engine does the difficult work and refuses to undo a good approximation merely to reproduce pixel noise.**
