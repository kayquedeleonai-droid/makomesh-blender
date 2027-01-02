---
title: Retopo
slug: retopo
group: Retopology
cat: retopo
summary: From a dense sculpt, scan or boolean result to clean quads — by hand with Quad Draw, in one click with Auto Quads, or as a Subdivision-ready cage with Quad Cage. Then check it.
---

![The Retopo tab.](img/panel/tab_retopo.png "Retopo: Draw by hand, Automatic, Check and Rig-ready."){.narrow}

## Pick your route

| Your mesh | Route |
|---|---|
| A sculpt, a scan or any dense mesh, and you want control of every loop | [Make Live](#tool-make_live) → [Quad Draw](#tool-quad_draw) |
| The same, and you want it done now | [Auto Quads](#tool-auto_quads) (your Quad Draw strokes can guide it) |
| A hard-surface part made with cuts, to subdivide | [Quad Cage](#tool-quad_cage) |
| No sculpt yet, only an idea or a reference | [Quad Draw on a plane](#quad-draw-without-a-sculpt) |
| A design you want rebuilt as even quads | [Smart Retopo](#tool-smart_retopo) |

Finish every route with [Topo Guide](#tool-topo_guide) and [Check Mesh](#tool-check_mesh).

## 1 · The surface to draw on

:::tool modpro.make_live
The live part gets a light tint. Its wireframe follows **Live Wireframe**: Auto (not on dense sculpts) → On → Off. **Live Off** turns it off and restores your snapping.
:::

## 2 · Draw quads by hand

:::tool modpro.quad_draw
#### Keys
| Keys | What they do |
|---|---|
| [[LMB]] | Place a dot · drag a vertex or an edge (it welds on release) |
| [[Shift]] (hover) · [[Shift+LMB]] | Smart fill: holding [[Shift]] previews exactly the quad that will be made under the cursor, reusing border edges and dots, continuing strips and filling gaps and holes (a triangle only where no quad fits, never overlapping); click makes it · [[Shift+Wheel]] tries the next candidate. Works with symmetry |
| [[Shift]] + drag | Relax brush (pen pressure works) · [[M]] cycles the relax mode: Auto-Lock, Interior, Border, All |
| [[Shift]] + [[MMB]] drag | Relax only the selection |
| [[Ctrl+LMB]] | Insert an edge loop at the cursor (previewed) · by the border: extend |
| [[Ctrl]] + [[MMB]] | Insert the loop centered |
| [[L]] | Insert a loop on the nearest edge |
| [[Tab]] + drag | Lay a strip of quads · [[Tab]] + [[MMB]] extends the whole border |
| [[Ctrl+Shift+LMB]] | Delete a face, or a whole edge loop (it lights up red first) |
| [[Ctrl+Shift]] + [[MMB]] | Slide an edge loop |
| [[X]] · [[Shift+X]] · [[Ctrl+X]] | Symmetry on/off · next axis · Object / World space |
| [[F]] | Patch the hole under the mouse with quads — [[Wheel]] turns the grid, [[Ctrl+Wheel]] changes its shape, [[Shift+Wheel]] cycles the layouts, click / [[F]] / [[Enter]] keeps, [[Esc]] / [[RMB]] takes it out |
| [[C]] | Contours: drag across a limb for a ring; the next ring bridges into a tube; [[Wheel]] = points per ring |
| <kbd>[</kbd> <kbd>]</kbd> | Brush size |
| [[R]] [[R]] | Relax everything (press twice) |
| [[P]] · [[D]] · [[Ctrl+D]] | Plane ↔ Live surface · depth lock · lock at the hovered vertex |
| [[RMB]] | Options menu: auto-weld, tolerance, relax mode, symmetry, offset, back faces |
| [[Enter]] / [[Esc]] | Finish · [[Y]] re-enters the tool |

The corner of the view counts faces, triangles, n-gons and poles live, and marks them on the mesh.
:::

### Quad Draw without a sculpt

With no Live part, Quad Draw draws on a plane facing the view through the 3D cursor — poly-by-poly modeling from scratch. [[P]] switches between plane and Live surface. In the front view block the outline, then go to the side view and drag points: they keep the depth they had. [[D]] locks the depth.

### Contours: a limb in one go

In Quad Draw press [[C]], drag across the arm at the shoulder, then at the elbow and the wrist: the rings bridge into a tube. [[Wheel]] sets the points per ring.

:::tool modpro.retopo_relax
:::

:::tool modpro.stick_to_live
:::

## Automatic

:::tool modpro.auto_quads desc="One click from a dense sculpt or scan to clean quads: target face count, hard edges kept, symmetry, your Quad Draw strokes as guides, more quads where it bends. Works on millions of triangles."
#### Options
| Option | What it does |
|---|---|
| **Faces** | Target face count |
| **Keep Hard Edges**, **Hard Angle** | Keep sharp features as edge paths |
| **Symmetry** | None, X, Y or Z |
| **Use Strokes as Guides** | Quad Draw strokes (or a retopo mesh stuck to the part): their open edges and sharp / seam edges become edge paths of the result |
| **Adaptive** | More quads where it bends |
| **Relax**, **Variation** | Smoothing passes; try another layout |

Meshes that aren't closed are repaired first, or Auto Quads tells you exactly why it can't run. Your selection is restored afterwards.
:::

:::tool modpro.quad_cage
See the full option list on the [Cuts page](cuts.html#tool-quad_cage).
:::

:::tool modpro.quad_cage_back
:::

:::tool modpro.clean_to_quads
:::

:::tool modpro.smart_retopo
:::

:::tool modpro.patch_pattern_modal
Layouts: **Grid** (no pole), and **1**, **2** or **3 poles**. Odd borders get one triangle in their sharpest corner. Inside Quad Draw, [[F]] does the same.
:::

## Check and fix

:::tool modpro.topo_guide
:::

:::tool modpro.topo_guide_report
:::

:::tool modpro.check_mesh
Each issue has a **Select** button: click it, fix the selection (with Mako's tools or Blender's), and run Check Mesh again. It reads the final result, with modifiers.
:::

:::tool modpro.edit_edge_flow
:::

## Rig-ready topology

:::tool modpro.mirror_topology
:::

:::tool modpro.topo_lock
:::

:::tool modpro.transfer_by_id
:::

:::tool modpro.qc_run
Studio QC is covered with the exports: [Export & Studio QC](export-qc.html#tool-qc_run).
:::

## Every Retopo tool

[Auto Quads](#tool-auto_quads) has its own card above.

:::tools section=retopo skip=modpro.auto_quads
