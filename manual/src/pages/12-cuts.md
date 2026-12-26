---
title: Cuts
slug: cuts
group: Modeling
cat: cuts
summary: Draw a cutter right on the surface, cut a hole in one stroke, keep every cutter live — then clean the result and turn it into quads.
---

![The Cuts tab.](img/panel/tab_cortes.png "Cuts: live cutters first, then Panel Lines, Text & Logo, the hard-surface tools and the Section View."){.narrow}

## Which cut tool?

| You want… | Use |
|---|---|
| A cut drawn exactly where the mouse is, sized by typing, still editable later | [Draw Cutter](#tool-draw_cutter) |
| A quick hole while blocking out | [Instant Cut](#tool-instant_cut) |
| A cutter object you move and scale like any part | [Box / Cylinder / Slot / Sphere](#live-cutters) |
| A bevel made by a cut along an edge | [Edge Cutter](#tool-edge_cutter) |
| To fix the mess booleans leave behind | [Boolean Cleanup](#tool-boolean_cleanup) |
| To make the cut part subdivide cleanly | [Quad Cage](#tool-quad_cage) |

Every cut is a boolean. New cuts use Blender's **Exact** solver; turn on **Fast booleans (Manifold)** in [Preferences](preferences.html) for 2–8× faster cuts on closed meshes. Parts that aren't closed get a warning before a cut.

:::tool modpro.draw_cutter
Draw Cutter works in three stages: **hover** to pick the face and the shape, **draw** the outline on that face, then pull the **depth**. The cut updates live the whole time, and the cutter stays attached to the part (hidden), so you can change it later.

#### Steps
1. Hover the face you want to cut. The outline snaps to that face's plane.
2. Pick a shape — [[B]] box, [[C]] circle, [[P]] polygon, [[L]] lasso, or [[Tab]] to cycle — and a mode with [[M]] or [[1]]–[[4]]: **Cut**, **Slice** (keeps the cut-out piece as its own part), **Union** (pulls the shape out of the surface) or **Inset** (a groove along the outline).
3. Drag (box, circle, lasso) or click the corners (polygon; click the first corner or press [[Enter]] to close). Type numbers for an exact size, [[Enter]] for the next value.
4. Move the mouse to set the depth, [[T]] to cut through everything, and click to finish.

#### Keys
| Stage | Keys |
|---|---|
| Hover | [[B]] [[C]] [[P]] [[L]] or [[Tab]] shape · [[M]] or [[1]]–[[4]] mode · [[Alt]] + mouse navigates · [[Esc]] |
| Draw | [[Shift]] square (polygon: 15° steps) · [[Ctrl]] grid snap · <kbd>[</kbd> <kbd>]</kbd> grid size · numbers = size · [[Backspace]] removes a typed digit or the last polygon point · [[Enter]] next · [[RMB]] back · [[Esc]] cancel |
| Depth | Mouse = depth · [[T]] through all · [[Wheel]] bevel segments (circle: sides) · [[Ctrl+Wheel]] bevel width · [[Shift+Wheel]] inset width · [[X]] [[Y]] [[Z]] mirror · [[A]] / [[Shift+A]] array count · [[H]] hide the cutter · click = done · [[RMB]] back |

#### Change it later
Select the cutter (**Cutters** shows them) and run **Adjust Draw Cutter**, then tune depth, through, bevel, inset, mirror, array and circle sides in Blender's *Adjust Last Operation* panel.
:::

![Before and after: five Draw Cutter cuts on one part (cut, inset, union, a circle through, a beveled mirrored box).](img/models/drawcut_before_after.png "Five stacked Draw Cutter cuts on one cube: Cut, Inset, Union, Circle through, and a beveled box mirrored on Y.")

:::tool modpro.draw_cutter_adjust
:::

:::planned id=drawcut_make_intersect title="Draw Cutter: Make, Intersect and snapping"
New Draw Cutter modes (**Make** — a new part from the outline — and **Intersect**) and snapping of the outline to edges and vertices are on the way. This section is filled in when they ship.
:::

:::tool modpro.instant_cut
#### Steps
1. Select the part.
2. **Instant Cut**, then drag over the part. [[R]] / [[C]] / [[F]] (or [[Tab]]) switch between rectangle, circle and freehand; [[Ctrl]] keeps it square or round.
3. Release: the part is cut through. The cutter is a regular Mako cutter — move it later, or apply it.

Self-crossing freehand strokes are handled, and the tool has a redo panel (*Adjust Last Operation*).
:::

:::planned id=repeat_last_cut title="Repeat Last Cut"
Repeat the last cut on another spot or another part with one key. This section is filled in when the feature ships.
:::

## Live cutters

**Box**, **Cylinder**, **Slot** and **Sphere** add a cutter object to the active part — in Edit Mode it is centered on the selection and goes through the surface. The cut stays live: move, rotate or scale the cutter any time. **Make Cutters** turns the selected parts into cutters of the active one (select the target last).

:::tools
modpro.add_cutter kind=CUBE
modpro.add_cutter kind=CYLINDER
modpro.add_cutter kind=SLOT
modpro.add_cutter kind=SPHERE
modpro.selected_to_cutters
modpro.toggle_cutters
modpro.apply_cutters
modpro.seam_bevel
modpro.curve_cutter
:::

- **Cutters (N)** shows or hides the cutters (N is how many the part has). **Apply** bakes all cuts into the mesh and deletes the cutters.
- Overlapping cutters get slightly different depths automatically, so their faces don't fight.
- **Seam Bevel** rounds the seams where the cuts meet the part, and the rounding follows when you move a cutter.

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

The design stays hidden as a reference. Run Quad Cage again on the cage to redo it with other settings, or **Cage → Design** (Retopo tab) to delete the cage and show the design again.
:::

![Quad Cage on a boolean result.](img/models/quadcage.png "Quad Cage on a cut part: before (left pair) and with the 0.71 field-aligned layout (right pair) — fewer poles, none on the hard edges.")

## Panel lines, text and logos

:::tool modpro.panel_line_draw
#### Keys while drawing
Click points on the part's surface. [[C]] closes the line, [[H]] turns a closed line into a hatch, [[R]] adds rivets, [[+]] / [[-]] change the width, [[Backspace]] removes the last point.

**Line + Rivets** and **Hatch** start the same tool with rivets or hatching on. **From Curve** presses a selected curve onto the active part as a panel line.
:::

:::tools section=cortes groups="Text & Logo"

## Section View

A live cut through the selected parts (all visible parts when none is selected), to see inside. Move or turn the **Section Plane** to slide the cut; the cut faces are hatched red. **Cut Outline** turns the section's outline into curves — for drawings, profiles or a new Sweep.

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
