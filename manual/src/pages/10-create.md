---
title: Create
slug: create
group: Modeling
cat: create
summary: Parts that stay editable. Primitives, hardware, drawn shapes, splines and SDF blends — each with its settings in a balloon next to the part.
---

![The Create tab with every tool shown (“+N More” expanded).](img/panel/tab_criar_all.png "Create, expanded: Primitives, Shapes, SDF Blend and Splines."){.narrow}

## How Create parts work

A part made from the Create tab is **procedural**: its size, segments and bevels sit in a **balloon** next to the part, and you can change them until you start editing its mesh. Type a value, drag it, or click ✓ (or anywhere away from the balloon) to close it. Click the part again to bring the balloon back. Press [[H]] to hide every balloon if you turned on **H hides/shows the balloons** in [Preferences](preferences.html).

- Sizes follow **Measure › m / cm / mm**. With Real Scale off, parts use Mako's classic sizes.
- In **Edit Mode**, a Create tile adds the primitive into the mesh you are editing, placed on the selected vertex, edge or face and facing out.
- The first History step on a part (an extrude, an inset…) turns it into a regular mesh with a History. **Finalize** does the same by hand.

:::tool modpro.add kind=CUBE title="Primitives & hardware"
Cube, Cylinder, Sphere, Plane, Torus, Spring and Suzanne, plus hardware: **Bolt**, **Nut**, **Rivet**, **Vent** and **Slot**. All use the same balloon.

#### Steps
1. Click a tile. The part lands at the 3D cursor (or on the selection in Edit Mode).
2. Set its size and segments in the balloon. Drag a number with [[Ctrl]] for steps, [[Shift]] for fine control.
3. ✓ or click away.

#### Tips
- To put hardware on a surface, add it, then use **More › Origin › Attach**: it follows the mouse standing on the surface. Click places it, the wheel turns it, [[Shift+LMB]] places a copy and keeps going. See [Measure, Pivot & Align](measure-pivot.html#place-on-a-surface).
:::

:::sprite modpro_add-kind-BOLT caption="Bolt: head, shank and thread in one procedural part."

:::tool modpro.draw_shape mode=POLY action=SOLID output=MESH title="Draw Shape"
Polygon, Rectangle, Circle, NGon, Ellipse, Star, Donut, Egg, Freehand and Text in the **Shapes** family all open the same drawing tool; the tile only picks the starting shape. **Draw Cut** starts it in cut mode.

#### Keys while drawing
| Keys | |
|---|---|
| [[P]] [[R]] [[C]] [[N]] [[E]] [[S]] [[D]] [[G]] [[A]] [[L]] [[H]] [[F]] [[T]] | Polygon · Rectangle · Circle · NGon · Ellipse · Star · Donut · Egg · Arc · Line · Helix · Freehand · Text |
| [[O]] | Solid ↔ curve |
| [[X]] | Solid ↔ cut |
| [[M]] | Mirror |
| [[Ctrl]] | Grid snap |
| [[Shift]] | 15° steps |
| Numbers, then [[Enter]] | Exact size |
| [[Backspace]] | Undo the last point |
:::

:::sprite modpro_draw_shape caption="Draw Shape: draw on a surface or on the ground."

:::tool modpro.sdf_blend
#### Steps
1. Select two or more parts (up to 8).
2. **SDF Blend**: they melt into one smooth form. They stay live — move or scale one and the blend follows.
3. **Carve Part** makes the selected part cut into the blend instead of adding to it.
4. **Apply Blend** turns the result into a plain mesh and deletes its parts.
:::

:::sprite modpro_sdf_blend caption="SDF Blend: parts melt into one form, like clay."

## Every Create tool

:::tools section=criar

:::note title="Splines"
The **Splines** family draws editable curves (Line, Arc, Helix and the Spline shapes) instead of meshes. To turn a curve into a solid, see [Curves & Deform](curves-deform.html).
:::
