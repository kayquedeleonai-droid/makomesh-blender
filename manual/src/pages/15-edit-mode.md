---
title: Edit Mode Tools
slug: edit-mode
group: Modeling
cat: edit
summary: Extrude, inset and bevel as History steps, plus the fast mesh tools — Multi-Cut, Quick Loops, Bridge, Target Weld, Soft Select, Auto Symmetry and more.
---

The **Edit** tab (beside **Create**) fills up when you [[Tab]] into Edit Mode on a mesh: **Model**, **Cut & loops**, **Shape**, **Merge & clean**, **Edges**, **Symmetry**, **Parts** and **Live surface**. Outside Edit Mode it shows **Edit Mesh** and the tools that work on whole parts:

:::tools section=editar

![The Edit tab in Edit Mode, all tools shown.](img/panel/tab_editar_all.png "Edit, in Edit Mode, expanded."){.narrow}

## Extrude, Inset, Bevel — as History steps

:::tool modpro.extrude key="E" keyop=modpro.step_drag
With **E / I / Ctrl+B make History steps** on (the default), Blender's own keys make editable steps on any mesh:

| Keys | Step |
|---|---|
| [[E]] | Extrude {op=modpro.step_drag key="E"} |
| [[I]] | [Smart Inset](smart-inset.html) {op=modpro.step_drag key="I"} |
| [[Ctrl+B]] | Bevel {op=modpro.step_drag key="Ctrl+B"} |

While dragging: [[Shift]] precise, [[Ctrl]] snap, click or [[Enter]] confirm, [[Esc]] cancel. Blender's tool runs instead when the selection doesn't fit. With [Maya-style keys](keymaps.html#maya-style-keys) on, [[E]] is the Rotate tool and the extrude step moves to [[Ctrl+E]].
:::

:::sprite modpro_extrude caption="Extrude: faces out from the surface, edges and vertices straight up."

:::tool modpro.bevel key="Ctrl+B" keyop=modpro.step_drag
Where beveled edges meet, **Corner** in the step's balloon picks the look: **Even** (the same round everywhere), **Run Through** (the edges along one axis get a wide round and the others follow; **Wide Edges** and **Wide Along** set it) or **Cut Corner** (cut flat).

**Limit** decides when the bevel stops growing: **Shape** (default) ignores loops that only cross a flat face and stops at the shortest real edge, **Loops** stops at every edge, **None** never stops, so faces can overlap. When something holds it, the balloon shows the size it got (*held at*): leave the tiny edges out of the selection to let the rest grow.
:::

## Cut and loop

:::tool modpro.multicut
| Keys | |
|---|---|
| Click edges | Cut across faces |
| [[Ctrl+LMB]] | Insert an edge loop (previewed) |
| [[Shift]] | Snap to 10% steps, with a readout |
| [[MMB]] drag | Slide the new loop or the last point |
| [[Enter]] / [[Space]] / [[RMB]] | Finish |
:::

:::tool modpro.quick_loops
:::

:::tool modpro.resample
:::

:::tool modpro.slide_merge
:::

## Build and weld faces

:::tool modpro.bridge
Select two border loops (or faces to bridge around) and click **Bridge**. It is one History step: click it later to change **Cuts**, **Twist** and **Smooth**.
:::

:::tool modpro.append_polygon
:::

:::tool modpro.target_weld
:::

## Shape and symmetry

The **Symmetry** family: **Auto Mirror** keeps the half facing the camera (or the bigger half), mirrors it and welds the seam in one History step; **+X → −X**, **+Y → −Y**, **+Z → −Z** and the reverse arrows copy one side of the mesh onto the other.

:::tool modpro.dynamic_duplicate
:::

:::tool modpro.auto_symmetry
:::

:::tool modpro.bend_face
:::

:::sprite modpro_bend_face caption="Bend Face: fold faces around an edge."

:::tool modpro.soft_select key="B" keyop=modpro.soft_select_adjust
In Edit Mode, with **B Key for soft selection** on (Maya-style keys turn it on), tap [[B]] to toggle soft selection and hold [[B]] and drag to set the radius. Off, [[B]] stays Blender's box select. Falloff mode, curve and X symmetry are in *Adjust Last Operation*.
:::

## Live surface

:::tool modpro.live_all_tools
Needs a Live part — see [Make Live](retopo.html#tool-make_live).
:::

:::tool modpro.live_stick_selection
:::

## Marking edges

:::tool modpro.modal_seam
| Keys | |
|---|---|
| Hover + click | Mark · [[Shift+LMB]] clears · drag paints |
| [[S]] [[H]] [[C]] [[B]] | Seam · sharp · crease · bevel weight |
| [[1]]–[[4]] or [[Tab]] | Mode: Loop, Flat border, Path, Edge |
:::

## Every Edit tool

:::tools section=editar mode=edit
