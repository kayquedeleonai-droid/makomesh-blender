---
title: Bevels & Finish
slug: finish
group: Modeling
cat: finish
summary: From a raw boolean to a finished hard-surface part — Sharpen in one click, bevels per edge, chamfers turned into fillets and back, support loops and creases for Subdivision.
---

The finishing tools live in **More › Finish**. Bevel itself ([[Ctrl+B]]) is a History step in Edit Mode — see [Edit Mode tools](edit-mode.html).

![The Finish section (More tab), all tools shown.](img/panel/tab_acabamento_all.png "More › Finish, expanded."){.narrow}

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
:::

:::planned id=bevel_width_drag title="Bevel width by dragging an edge"
Drag a beveled edge in the viewport to change its width directly. This section is filled in when the feature ships.
:::

:::tip title="Round corners: G2 or G1"
*Preferences › Rounded corners* picks the shape of every rounding Mako makes — bevels, fillets, Edge Cutter, Seam Bevel: **Continuous (G2)**, where the curvature grows smoothly out of the flat face so reflections flow over the edge, or **Circular (G1)**, Blender's plain arc.
:::

## Chamfer ↔ fillet

![Chamfer to fillet, fillet to chamfer, and unchamfer.](img/models/chamfer_fillet_unchamfer.png "Left: a chamfered rim. Middle: the same chamfer after To Fillet. Right: a beveled cube with one strip removed by Unchamfer — that edge is a sharp corner again.")

:::tool modpro.to_fillet
#### Keys
[[Wheel]] segments · move the mouse left / right for the profile · click or [[Enter]] done · [[Esc]] cancel.

**Find Strip** grows the selection to the whole strip when you select only one face or edge of it.
:::

:::tool modpro.to_chamfer
:::

:::tool modpro.unchamfer
:::

## Subdivision: support loops, creases, preview

:::tool modpro.support_loops
:::

:::tool modpro.smooth_preview mode=3 title="Smooth Preview" key="Alt+3"
**1 Cage**, **2 Both** and **3 Smooth** in the SubD group switch the preview of the selected parts: the real (low) mesh, the smooth surface with the cage on top, or only the smooth surface. The keys are [[Alt+1]] [[Alt+2]] [[Alt+3]] (or [[1]] [[2]] [[3]] with **Smooth Preview keys** set to *1 / 2 / 3*), and [[Page Up]] / [[Page Down]] change the level. The preview is a *Smooth Preview* Subdivision modifier shown in the viewport only — apply it to keep it in renders and exports.
:::

:::tool modpro.crease_set_new source=SELECTED title="Crease Sets"
Named sets of creased edges, saved in the part: **New Crease Set** from the selected edges or from every hard edge of the part. A lighter alternative to support loops when your renderer reads creases.
:::

## Shading, weld and modifiers

:::tools section=acabamento groups="Shading,Weld,Modifiers"

:::tool modpro.decal_place
Presets: **Panel Line**, **Vent Grille**, **Warning Stripe** (no image files needed), or your own image.
:::

## Every Finish tool

:::tools section=acabamento
