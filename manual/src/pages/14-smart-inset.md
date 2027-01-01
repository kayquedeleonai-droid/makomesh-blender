---
title: Smart Inset
slug: smart-inset
group: Modeling
cat: edit
summary: Blender's inset, minus the overlaps. Where faces have short edges, dense fans or sharp corners, Smart Inset steps in so nothing crosses or flips.
---

Blender's Inset moves every new vertex by the full thickness along a fixed direction. Where faces have short edges, dense fans, sharp corners or notches, neighbors pass each other: edges cross, faces flip, the result overlaps. **Smart Inset keeps Blender's result wherever it is clean and only steps in where it isn't.** It is Mako's default inset: [[I]] in Edit Mode, the ring menu and the panel.

![Blender's Inset vs Smart Inset on a 48-segment fan.](img/models/smart_inset.png "Same cap, same thickness. Left: Blender's Inset (1008 overlaps, 432 crossings). Right: Smart Inset (0 and 0).")

:::tool modpro.smart_inset key="I" keyop=modpro.step_drag desc="An inset that never folds over itself: every vertex keeps its own inner vertex, and rounded corners stay rounded in proportion. With nothing to fix, the result is exactly Blender's Inset."
#### Steps
1. Edit Mode: select faces.
2. Press [[I]] (or click **Smart Inset** in the **Edit** tab) and move the mouse for the thickness.
3. Click or [[Enter]] to confirm. The inset is a [History](history.html) step: change it any time.

#### Keys while dragging
| Keys | What they do |
|---|---|
| Mouse | Thickness |
| [[Ctrl]] + mouse | Depth (negative sinks the middle, positive raises it) |
| [[Shift]] | Precise |
| [[B]] or [[I]] | Region ↔ individual faces |
| [[O]] | Outset — grow the region outward (region mode only) |
| [[E]] | Even thickness at corners |
| [[R]] | Corners straight or round |
| [[K]] | Keep Shape: stop before a narrow part of the selection closes (on by default) |
| [[C]] | Overlap mode: Spread → Collapse → Clamp |
| Numbers, [[-]], [[Backspace]] | Type an exact value · [[Tab]] switches between thickness and depth |
| [[Alt]] + mouse, [[MMB]], [[Wheel]] | Navigate the view without leaving the tool |
| [[LMB]] / [[Enter]] / [[Space]] | Confirm |
| [[Esc]] / [[RMB]] / [[Ctrl+Z]] | Cancel |
:::

## The three overlap modes

| Mode | What happens where it would overlap |
|---|---|
| **Spread** *(default)* | Every outer vertex keeps its own inner vertex: no merges, no crossings, and an inner corner stays round in proportion to the outer one. |
| **Collapse** | An edge that would shrink to nothing merges its two vertices; the merged vertex carries on along the new bisector, so the thickness stays even. Merges are welded: no zero-area faces. |
| **Clamp** | Vertices stop right before they would collide. The topology never changes — use it when you must keep the vertex count (for a later Edit Edge Flow, or a rig). |

## Change it later

Click the inset's step in the History card. Its balloon has **Thickness**, **Depth**, **Individual**, **Outset**, **Even**, the overlap **Mode** and the **Engine** (Smart, or Blender's own Inset for comparison).

:::tip title="An L-shaped region, evenly"
Select it, press [[I]], then [[E]] for even thickness. Press [[C]] until **Clamp** if you need to keep the vertex count.
:::
