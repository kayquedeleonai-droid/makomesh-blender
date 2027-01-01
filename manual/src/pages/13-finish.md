---
title: Hard S: details & bevels
slug: finish
group: Modeling
cat: finish
summary: Everything that makes a part read as hard surface — details placed where you point, patterns, grips and panel lines, Sharpen in one click, bevels per edge, chamfers turned into fillets and back, support loops and creases for Subdivision.
---

Hard-surface tools live in the **Hard S** tab: **Detail**, **Sharpen**, **Bevel & fillet**, **SubD**, **Shading**, **Add modifier**, **UV & bake** and **Export**; weld beads, decals and the studio light wait in **Extras**. Bevel itself ([[Ctrl+B]]) is a History step in Edit Mode — see [Edit Mode tools](edit-mode.html).

![The Hard S tab, all tools shown.](img/panel/tab_acabamento_all.png "Hard S, expanded."){.narrow}

## Details

Details are live cuts: the part keeps its own topology, and no loops run across it.

:::tool modpro.detail_stamp
#### Keys
| Key | What it does |
|---|---|
| [[LMB]] | Place one, as many as you want |
| [[Wheel]] | Size |
| [[Shift+Wheel]], [[Q]] / [[E]] | Turn |
| [[A]] / [[D]] | Other shape |
| [[M]] | Hole, recess or relief |
| [[C]] | Sharp, chamfered or round edge |
| [[Ctrl]] | Snap to the middle of the face |
| [[Backspace]] | Take the last one back |
| [[Enter]] / [[Esc]] | Done |

To move one later, turn on **Cutters**, select it and move it like any part.
:::

:::tool modpro.pattern_fill
Select faces in Edit Mode, then click **Pattern Fill**. The part goes back to Object Mode so you see the result. **Across** is how many cells fit the short side, so a pattern always fits whole, whatever the size of the part. **Placement** fills the faces, places one shape, turns copies around the middle, or mirrors two. **Follow Surface** turns every shape to a curved face.

To change it later, turn on **Cutters**, select the pattern's cutter and run **Pattern Fill** again.
:::

:::tool modpro.surface_grip
Fine relief as a material on the selected faces: no geometry. See it in Material Preview or Rendered.
:::

**Panel Line**, **Rivet Line**, **Hatch** and **Curve to Panel** are in this family too: see [Panel lines](cuts.html#panel-lines-text-and-logos).

## The one-click finish

:::tool modpro.sharpen
#### Options
| Option | What it does |
|---|---|
| **Preset** | **Soft** — wide, round bevels on the main edges (40°) · **Medium** — the usual hard-surface bevel (30°) · **Hard** — tight bevels on more edges (20°) · **Custom** — your own values |
| **Booleans** | **Keep Live** leaves the cuts live (their seams are beveled too) · **Apply** applies the cuts first and deletes the cutters · **Apply + Clean** applies, runs [Boolean Cleanup](cuts.html#tool-boolean_cleanup), then marks |
| **Angle**, **Bevel Width**, **Segments**, **Profile**, **Bevel By** | The bevel itself |
| **Auto Smooth**, **Weighted Normals** | The shading modifiers added after the bevel |
| **Additive** | Keep the marks you already had and add to them |

It's one editable [History](history.html) step: click it later to change any value.
:::

![Sharpen, before and after.](img/models/sharpen_before_after.png "Sharpen (Medium) on a cut part: sharp edges and bevel weights by angle, Bevel + Auto Smooth + Weighted Normal.")

:::tool modpro.sharpen_step
**Next Width** sets the size of the second bevel as a share of the first.
:::

:::tool modpro.sharpen_clear
Choose what to clear: **Sharp**, **Bevel Weight**, **Crease**, **Seam**, and **Remove Modifiers**.
:::

:::tool modpro.clean_bevel
:::

:::tool modpro.finish
:::

## Bevels per edge and per corner

:::tool modpro.variable_bevel
#### Steps
1. Edit Mode: select the edges.
2. **Variable Bevel**, drag for the width, [[Wheel]] for segments.
3. [[Alt+LMB]] an edge, then drag, to give that edge its own width.

Off in the History hides its modifier; Delete removes it.
:::

:::tool modpro.vertex_bevel
:::

:::tool modpro.variable_fillet
In Edit Mode, **Clear Fillet** removes the variable fillet from the selected edges.
:::

:::tool modpro.bevel_width
Select one or more beveled parts, click **Bevel Width** and drag: every part's bevel grows or shrinks together, each relative to its own size.
:::

:::tool modpro.strip_width
Select a chamfer or fillet strip in Edit Mode and drag: the strip gets wider or narrower, keeping its profile and its UVs.
:::

:::tip title="Round corners: G2 or G1"
*Preferences › Rounded corners* picks the shape of every rounding Mako makes — bevels, fillets, Edge Cutter, Seam Bevel: **Continuous (G2)**, where the curvature grows smoothly out of the flat face so reflections flow over the edge, or **Circular (G1)**, Blender's plain arc.
:::

## Chamfer ↔ fillet

![Chamfer to fillet, fillet to chamfer, and Remove Chamfer.](img/models/chamfer_fillet_unchamfer.png "Left: a chamfered rim. Middle: the same chamfer after To Fillet. Right: a beveled cube with one strip removed by Remove Chamfer — that edge is a sharp corner again.")

:::tool modpro.to_fillet
#### Keys
[[Wheel]] segments · move the mouse left / right for the profile · click or [[Enter]] done · [[Esc]] cancel.

**Find Strip** grows the selection to the whole strip when you select only one face or edge of it.
:::

:::tool modpro.to_chamfer
:::

:::tool modpro.unchamfer title="Remove Chamfer"
:::

## Subdivision: support loops, creases, preview

:::tool modpro.support_loops
:::

:::tool modpro.smooth_preview mode=3 title="Smooth Preview" key="Alt+3"
**SubD Cage**, **Cage + Smooth** and **SubD Smooth** in the SubD family switch the preview of the selected parts: the real (low) mesh, the smooth surface with the cage on top, or only the smooth surface. The keys are [[Alt+1]] [[Alt+2]] [[Alt+3]] (or [[1]] [[2]] [[3]] with **Smooth Preview keys** set to *1 / 2 / 3*), and [[Page Up]] / [[Page Down]] change the level. The preview is a *Smooth Preview* Subdivision modifier shown in the viewport only — apply it to keep it in renders and exports.
:::

:::tool modpro.crease_set_new source=SELECTED title="Crease Sets"
Named sets of creased edges, saved in the part: **Crease Set** from the selected edges, **Crease Hard** from every hard edge of the part; **Delete Set** removes the active one. In Edit Mode more buttons add to, take from, select and refind a set. A lighter alternative to support loops when your renderer reads creases.
:::

## Shading, modifiers and weld

:::tools section=acabamento groups="Shading,Add modifier"

**Weld Beads**, **Smooth Weld** and **Square Weld** (Extras) draw weld seams along the selected edges.

:::tool modpro.decal_place
Presets: **Panel Line**, **Vent Grille**, **Warning Stripe** (no image files needed), or your own image.
:::

## Every Hard S tool

:::tools section=acabamento
