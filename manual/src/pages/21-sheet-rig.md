---
title: Sheet Rig
slug: sheet-rig
group: Retopology
cat: measure
summary: One model sheet in; front, side, back and top split onto their axes, each visible only in its matching view, never in your way.
---

Drop **one image** with front, side, back and top views. Mako finds the views, splits them and puts each on its axis plane at the 3D cursor. Each view shows only in its matching orthographic view, is never selectable and survives Local View. (One image per view works too: name the files *front*, *side*, *top*…)

![Three viewports, each showing only its own view of the sheet.](img/models/sheet_views.png "Front, Right and Top each see only their view; the perspective view sees none. Each viewport has a small HUD: opacity, depth, scale, Edit.")

## Set up a sheet

:::tool modpro.sheet_add
:::

:::tool modpro.sheet_edit key="Ctrl+'"
#### Keys in the split editor
| Keys | |
|---|---|
| Drag a corner | Resize a box · drag on an empty spot draws a new box |
| [[Tab]] | The view of the hovered box (Front, Right, Back, Top…) |
| [[F]] | Flip the box |
| [[X]] | Remove the box |
| [[Wheel]] / [[MMB]] drag | Zoom / pan |
| [[Ctrl+Z]] / [[Ctrl+Shift+Z]] | Undo / redo inside the editor |
| [[Enter]] / [[Esc]] | Apply / cancel (Esc asks when there are changes) |

Line up the **Top** and **Bottom** bars and the **Center** line; the misalignment shows in %. **Auto** finds the boxes again, **Reset** starts over.
:::

![The split editor.](img/models/sheet_editor.png "The split editor: one box per view, the Top / Bottom bars, and the misalignment readout (0.0 %).")

:::tool modpro.sheet_open
:::

## Keys in the viewport

| Keys | |
|---|---|
| [[']] | Hide / show the sheet in the viewport under the mouse {op=modpro.sheet_toggle key="'"} |
| [[Shift+']] | Depth: Behind (never hides the model) · Depth (a card in space) · Over (on top, see-through) {op=modpro.sheet_depth key="Shift+'"} |
| [[Ctrl+']] | The split editor {op=modpro.sheet_edit key="Ctrl+'"} |

## Give it real size

:::tool modpro.sheet_pick
Example: click the top of the head and the soles of the feet, type `1.8 m`.
:::

:::tool modpro.sheet_scale
#### Keys while scaling
[[M]] switches **Sheet + Model** ↔ **Sheet only** · [[C]] pivot: rig origin ↔ 3D cursor (Sheet + Model) · [[Ctrl]] snap · type a factor · [[Enter]] or click confirms · [[Esc]] cancels.
:::

:::tool modpro.sheet_build_on
:::

:::tool modpro.sheet_bake_scale
:::

:::tool modpro.sheet_toggle
:::

## Old photo references

Photo references from older versions convert with **Convert References to Sheet**: same places, same sizes. **Model Sheet** (Retopo tab) offers it when it finds old references.

:::tip title="Split the view"
Split the 3D view into front, side and perspective viewports. Each shows its own view of the sheet, and [[']] hides it in one without touching the others. Then model with [Quad Draw on a plane](retopo.html#quad-draw-without-a-sculpt): points keep their depth when you switch views.
:::
