---
title: Cuts
slug: cuts
group: Modeling
cat: cuts
summary: Draw a cutter right on the surface, cut a hole in one stroke, keep every cutter live — then clean the result and turn it into quads.
---

![The Cuts tab.](img/panel/tab_cortes.png "The Cuts tab."){.narrow}

## Which cut tool?

| You want… | Use |
|---|---|
| A cut drawn exactly where the mouse is, sized by typing, still editable later | [Draw Cutter](#tool-draw_cutter) |
| The same cut again, somewhere else | [Repeat Cut](#tool-draw_cutter_repeat) |
| A quick hole while blocking out | [Instant Cut](#tool-instant_cut) |
| A cutter object you move and scale like any part | [Cube / Cylinder / Slot / Sphere Cutter](#live-cutters) |
| A bevel made by a cut along an edge | [Edge Cutter](#tool-edge_cutter) |
| To fix the mess booleans leave behind | [Boolean Cleanup](#tool-boolean_cleanup) |
| Two parts joined with a round fillet where they meet | [Blend Union](#tool-blend_union) |
| To make the cut part subdivide cleanly | [Quad Cage](#tool-quad_cage) |

Every cut is a boolean. New cuts use Blender's **Exact** solver; turn on **Fast booleans (Manifold)** in [Preferences](preferences.html) for 2–8× faster cuts on closed meshes. Parts that aren't closed get a warning before a cut.

:::tool modpro.draw_cutter
Draw Cutter works in three stages: **hover** to pick the face and the shape, **draw** the outline on that face, then pull the **depth**. The cut updates live the whole time, and the cutter stays attached to the part (hidden), so you can change it later.

#### Steps
1. Hover the face you want to cut. The outline snaps to that face's plane.
2. Pick a shape — [[B]] box, [[C]] circle, [[P]] polygon, [[L]] lasso, or [[Tab]] to cycle — and a mode with [[M]] or [[1]]–[[6]]: **Cut**, **Slice** (keeps the cut-out piece as its own part), **Union** (pulls the shape out of the surface), **Inset** (a groove along the outline), **Intersect** (keeps only what is inside the shape) or **Make** (a new part of its own, no boolean).
3. Drag (box, circle, lasso) or click the corners (polygon; click the first corner or press [[Enter]] to close). Type numbers for an exact size, [[Enter]] for the next value.
4. Move the mouse to set the depth, [[T]] to cut through everything, and click to finish.

#### Keys
| Stage | Keys |
|---|---|
| Hover | [[B]] [[C]] [[P]] [[L]] or [[Tab]] shape · [[M]] or [[1]]–[[6]] mode · [[Alt]] + mouse navigates · [[Esc]] |
| Draw | [[Shift]] square (polygon: 15° steps) · [[Ctrl]] snap to a point of the part (corner, edge middle, face center, shown as dots), else to the grid · <kbd>[</kbd> <kbd>]</kbd> grid size · numbers = size · [[Backspace]] removes a typed digit or the last polygon point · [[Enter]] next · [[RMB]] back · [[Esc]] cancel |
| Depth | Mouse = depth · [[Shift]] fine · [[T]] through all · [[W]] type the depth in % of the wall · [[Wheel]] bevel segments (circle: sides) · [[Ctrl+Wheel]] bevel width · [[Shift+Wheel]] inset width · [[X]] [[Y]] [[Z]] mirror · [[A]] / [[Shift+A]] array count · [[H]] hide the cutter · click = done · [[RMB]] back |

#### Change it later
Select the cutter (**Cutters (N)** shows them) and run **Adjust Cutter**, then tune depth, through, bevel, inset, mirror, array and circle sides in Blender's *Adjust Last Operation* panel.
:::

![Before and after: five Draw Cutter cuts on one part (cut, inset, union, a circle through, a beveled mirrored box).](img/models/drawcut_before_after.png "Five stacked Draw Cutter cuts on one cube: Cut, Inset, Union, Circle through, and a beveled box mirrored on Y.")

:::tool modpro.draw_cutter_adjust
:::

:::tool modpro.draw_cutter_repeat key="Alt+Shift+R"
Hover where the next cut should go and press [[Alt+Shift+R]] (or click **Repeat Cut**): the last Draw Cutter shape is stamped again under the mouse, with the same size, depth, mode, bevel, mirror and array. {op=modpro.draw_cutter_repeat key="Alt+Shift+R"}
:::

:::tool modpro.instant_cut
#### Steps
1. Select the part.
2. **Instant Cut**, then drag over the part. [[R]] / [[C]] / [[F]] (or [[Tab]]) switch between rectangle, circle and freehand; [[Ctrl]] keeps it square or round.
3. Release: the part is cut through. The cutter is a regular Mako cutter — move it later, or apply it.

Self-crossing freehand strokes are handled, and the tool has a redo panel (*Adjust Last Operation*).
:::

## Live cutters

**Cube Cutter**, **Cylinder Cutter**, **Slot Cutter** and **Sphere Cutter** add a cutter object to the active part — in Edit Mode it is centered on the selection and goes through the surface. The cut stays live: move, rotate or scale the cutter any time. **To Cutters** turns the selected parts into cutters of the active one (select the target last). **Curve to Cutter** turns a closed curve into a cutter.

:::tools
modpro.add_cutter kind=CUBE
modpro.add_cutter kind=CYLINDER
modpro.add_cutter kind=SLOT
modpro.add_cutter kind=SPHERE
modpro.selected_to_cutters
modpro.toggle_cutters
modpro.apply_cutters
modpro.curve_cutter
:::

- **Cutters (N)** shows or hides the cutters (N is how many the part has). **All Cutters** does it for the whole scene, so only the design is in view.
- **Apply Cuts** bakes all cuts into the mesh and deletes the cutters; it refuses a cut that would leave nothing of the part.
- Overlapping cutters get slightly different depths automatically, so their faces don't fight.
- A cutter that overlaps itself (mirrored about its origin, tight arrays, joined cutters) or only touches a face or an edge no longer erases the part or leaves open edges.

:::tool modpro.cuts_in_edit
:::

:::tool modpro.edge_cutter
#### Keys
| Keys | |
|---|---|
| Drag | Width |
| [[Wheel]] | Segments |
| [[C]] | Round ↔ chamfer |
| [[Tab]] | What to cut: face border, loop or edge |
| [[Shift]] | Fine |

The cut stays editable: select the cutter to change Width, Segments and Shape. **Use Part's Bevel** gives it the same width and segments as the part's own Bevel modifier.
:::

:::sprite modpro_edge_cutter caption="Edge Cutter: a clean bevel made with a cut."

## Work on the cut

The family **Work on the cut**. Every cut is a step of the [History](history.html#cuts-and-stencils).

:::tool modpro.round_cut
Move the mouse for the radius, [[Wheel]] for how smooth it is. It rounds the cut picked in the History, or every cut of the part when none is picked. Each cut keeps its own radius in its History step.
:::

:::tool modpro.cuts_into_mesh
The cuts become real geometry of the part at their place in the History, so that the next steps can work on what they left. They stay steps: move the cutter and the part follows.
:::

## Clean up

The **Clean up** family: **Boolean Cleanup**, **Seam Bevel**, **Blend Union**, **Quad Cage** and **Back to Design**.

:::tool modpro.seam_bevel
Rounds the seams where the cuts meet the part, and the rounding follows when you move a cutter.
:::

:::tool modpro.boolean_cleanup
#### Options
| Option | What it does |
|---|---|
| **Apply Cuts First** | Bake the live cuts before cleaning |
| **Weld Distance** / **Seam Merge** | Merge doubled vertices, and near points along the cut seams |
| **Tiny Edges** | Collapse edges shorter than this |
| **Flat Angle** | Dissolve splits between faces flatter than this |
| **Quads on Flat Caps** | Turn flat n-gon caps into quads |
| **Fix Normals** | Make the normals consistent |

The report tells you what was fixed. The step is editable in the [History](history.html).
:::

![Boolean Cleanup, before and after.](img/models/boolclean_before_after.png "Boolean Cleanup: slivers, doubled seam points and coplanar splits removed.")

:::tool modpro.blend_union
A rolling ball sweeps the seam where the parts meet and builds a clean quad fillet strip; everything outside the fillet stays exactly as it was. Spots too tight for the ball stay sharp.

#### Steps
1. Select the parts that go into each other, the main one last.
2. **Blend Union**.
3. Change **Radius**, **Resolution** and **Smoothness** later in the [History](history.html). **Soft (SDF)** blends the whole shape instead of only the seam.
:::

:::tool modpro.quad_cage
#### Options
| Option | What it does |
|---|---|
| **Topology** | **Auto** keeps a light, mostly-quad mesh and remeshes boolean results and dense meshes · **Keep Topology** cleans to quads and adds holding loops, the existing quads stay · **Remesh** builds new field-aligned quads |
| **Density (faces)** | About how many quads before the holding loops (0 = automatic) |
| **Detail on Curvature** | More quads where the surface bends |
| **Hard Edge Angle** / **Use Sharp / Bevel / Crease Marks** | How hard edges are found |
| **Hard Edges** | **Support Loops** (works everywhere), **Creases** (fewer faces, needs a renderer that reads creases) or **None** |
| **Edge Tightness** | How close the holding loop sits to the hard edge |
| **Fit Subdivided Shape**, **Relax**, **Add Subdivision (2)** | Shape fitting and preview |

The design stays hidden as a reference. Run Quad Cage again on the cage to redo it with other settings, or **Back to Design** to delete the cage and show the design again.
:::

![Quad Cage on a boolean result.](img/models/quadcage.png "Quad Cage on a cut part: before (left pair) and with the 0.71 field-aligned layout (right pair) — fewer poles, none on the hard edges.")

## Panel lines, text and logos

The panel line tools are in the **Hard S** tab, family **Panel lines**. Text and logos are in the **Cuts** tab.

:::tool modpro.panel_line_draw
Click points on the part's surface: the groove is cut while you draw, and it follows curves and runs over hard edges.

| Key | What it does |
|---|---|
| Drag a point | Move it |
| Click on the line | Put a point in |
| [[RMB]] or [[X]] on a point | Take it out |
| [[Backspace]] | Take the last point out |
| [[Shift]] | Steps of 15° |
| [[C]], or a click on the first point | Close the line |
| [[Ctrl+Wheel]] | Radius of the corners, down to sharp |
| [[+]] / [[-]] | Width |
| [[G]] | A hairline seam, like two plates side by side; again: back to a groove |
| [[P]] | Round, V or square |
| [[H]] / [[R]] | Hatch / rivets |
| [[Enter]] / [[Esc]] | Done / cancel |

Its balloon has **Width**, **Depth**, **Corners**, **Edge** (crisp to soft) and **Shape**: all of them live.
:::

:::tool modpro.panel_line_draw seam=True title="Seam Line" id="tool-seam_line" desc="Click points on the part: a hairline gap, like two plates side by side."
The same tool, starting with the hairline: narrow and deep, with straight walls and crisp edges.
:::

:::tool modpro.panel_line_draw edit=True title="Edit Line Points" id="tool-edit_line_points" desc="Open a panel line again: drag its points on the part, put points in, take them out. The groove follows."
Opens a finished line again, with the keys above. Pick the line, or the part: then it is the newest one on it.
:::

**Rivet Line** and **Hatch** start the same tool with rivets or a hatch on. **Curve to Panel** presses a selected curve onto the active part as a panel line.

**Emboss**, **Engrave** and **Emboss Logo** raise or sink text or a logo on the part:

:::tools section=cortes groups="Text & logo"

## Section View

A live cut through the selected parts (all visible parts when none is selected), to see inside. Move or turn the **Section Plane** to slide the cut; the cut faces are hatched red. **Section X / Y / Z** start it on an axis, **Flip Section** shows the other side, **Show Section** turns it off and on, **Section Outline** turns the section's outline into curves — for drawings, profiles or a new Sweep — and **End Section** removes it.

:::tools
modpro.section axis=X action=ADD
modpro.section axis=Y action=ADD
modpro.section axis=Z action=ADD
modpro.section action=FLIP
modpro.section action=TOGGLE
modpro.section_outline
modpro.section action=REMOVE
:::

## Every Cuts tool

:::tools section=cortes
