---
title: Create
slug: create
group: Modeling
cat: create
summary: Parts that stay editable. Primitives, bolts and other parts, drawn shapes, splines and SDF blends — each with its settings in a balloon next to the part.
---

![The Create tab with every tool shown (“+N More” expanded).](img/panel/tab_criar_all.png "Create, expanded."){.narrow}

The tab's families, in the order of the job: **Primitives**, **Parts**, **Functional parts**, **Draw a shape**, **Splines** and **SDF Blend**.

## How Create parts work

A part made from the Create tab is **procedural**: its size, segments and bevels sit in a **balloon** next to the part, and you can change them until you start editing its mesh. Type a value, drag it, or click ✓ (or anywhere away from the balloon) to close it. Click the part again to bring the balloon back. Press [[H]] to hide every balloon if you turned on **H hides/shows the balloons** in [Preferences](preferences.html).

- Sizes follow **Measure › m / cm / mm**. With Real Scale off, parts use Mako's classic sizes.
- In **Edit Mode**, a Create tile adds the primitive into the mesh you are editing, placed on the selected vertex, edge or face and facing out.
- The first History step on a part (an extrude, an inset…) turns it into a regular mesh with a History. To turn a drawn shape into a plain mesh by hand, use the History's **Bake up to Here**.

:::tool modpro.add kind=CUBE title="Primitives"
**Cube**, **Cylinder**, **Sphere**, **Plane** and **Torus**. All use the same balloon.

#### Steps
1. Click a tile. The part lands at the 3D cursor (or on the selection in Edit Mode).
2. Set its size and segments in the balloon. Drag a number with [[Ctrl]] for steps, [[Shift]] for fine control.
3. ✓ or click away.

#### Tips
- To put a part on a surface, add it, then use **Align › Attach**: it follows the mouse standing on the surface. Click places it, the wheel turns it, [[Shift+LMB]] places a copy and keeps going. See [Measure, Pivot & Align](measure-pivot.html#place-on-a-surface).
:::

:::tool modpro.lib_part title="Parts"
**Bolt**, **Nut**, **Rivet**, **Vent**, **Slot** and **Spring**: ready parts placed on the selection or at the 3D cursor. This is the one home of the parts (the Library holds materials and your kits).

- **Right-click Bolt, Nut or Rivet** for its options: size **M3–M16**, **Hex head** / **Round head** (bolt) and **Shaft** on or off. With **Real Scale** on (Measure tab) the M size is the real metric size; the drawer title says when Real Scale is off.
- Size, Head and Shaft also stay editable in *Adjust Last Operation* right after you add the part.
:::

![The Bolt options: M size, head and shaft.](img/panel/drawer_part_bolt_hex.png "Right-click Bolt: M3–M16, hex or round head, shaft."){.narrow}

:::sprite modpro_add-kind-BOLT caption="Bolt: head, shank and thread in one procedural part."

:::tool modpro.draw_shape mode=POLY action=SOLID output=MESH title="Draw Shape"
**Polygon**, **Rectangle**, **Circle**, **N-gon**, **Ellipse**, **Star**, **Freehand** and **Text** in the **Draw a shape** family all open the same drawing tool; the tile only picks the starting shape. To cut a shape into a part, use **Cuts › Draw Cutter**.

**After you draw it**, press [[F9]] (Adjust Last Operation): Height, Height Cuts, Subdivision, Caps, Segments / Sides and Side Points, plus Points (Freehand), Turns and Height (Helix), Closed and Sweep (Arc). The drawn shape stays the part's procedural base in its [History](history.html): change any value later in the balloon, the N panel or F9 and the part rebuilds with every step on top. Right-click the History's **Base** step → **Edit Shape** to move, add or remove points (Rectangle, N-gon and Star become a Polygon you can edit point by point).

**Close a shape**: with Line, Polygon and Freehand, coming near the first point snaps to it (the point grows, in blue) and a click closes the curve. Arc: near 360° it snaps to a full circle; turn **Closed** on or off later.

**Freehand booleans**: with Freehand active, draw over a Freehand part holding [[Shift]] to add the new stroke or [[Ctrl]] to subtract it (+ / − shows by the cursor). The result is closed, with no overlapping faces, and each one is a *Freehand Combine* step you can edit later.

#### Keys while drawing
| Keys | |
|---|---|
| [[P]] [[R]] [[C]] [[N]] [[E]] [[S]] [[A]] [[L]] [[H]] [[F]] [[T]] | Polygon · Rectangle · Circle · NGon · Ellipse · Star · Arc · Line · Helix · Freehand · Text |
| Mouse wheel | More / fewer sides or segments |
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
3. **SDF Carve** makes the selected part cut into the blend instead of adding to it.
4. **Apply SDF** turns the result into a plain mesh and deletes its parts.
5. **Bake to Quads** turns it into clean all-quad topology that keeps the form (retopology, then shrinkwrapped back onto the blend). In its redo panel (F9): **Detail** (about how many quads), **Keep Sharp**, **Symmetry**, **Smooth** and **Keep Original** (on: the blend and its parts stay hidden, **Back to Design** brings them back; off: the blend itself becomes the quad mesh, a History step when it has a History).

A new blend starts light: its voxel and blend radius follow the parts' size, so it updates in a fraction of a second. For finer detail lower **Voxel Size** in SDF Blend Settings.

While you move a part or drag a setting, the blend is computed coarser so it stays fluid, then once at full quality when you let go (**Preview while moving** and **Preview Detail** in SDF Blend Settings). Render, export, save and Apply always use full quality.
:::

:::sprite modpro_sdf_blend caption="SDF Blend: parts melt into one form, like clay."

## Functional parts

Small assemblies for machines, vehicles and ships: **Hinge Part**, **Latch**, **Handle**, **Piston**, **Fuel Cap**, **Wheel**, **Grille**, **Nav Light**, **Seat**, **Control Stick** and **Console**. Each one lands at the 3D cursor, or on the face you picked in Edit Mode, and **Size**, **Length**, **Width**, **Count** and **Open** (how far it is open or pulled out) are in *Adjust Last Operation*. To change one later, select it in Object Mode and click its tile again. Put a **Piston** or a **Hinge Part** where it belongs, then make the cover turn with [Hinge](finish.html#repeat-and-move).

## Every Create tool

:::tools section=criar

:::note title="Splines"
The **Splines** family draws editable curves (**Line**, **Arc**, **Helix** and the Spline shapes: **Spline Rect**, **Spline Circle**, **Spline Ellipse**, **Spline Star**, **Spline Freehand**) instead of meshes. To turn a curve into a solid, see [Curves & Deform](curves-deform.html).
:::
