---
title: Hard S: details & bevels
slug: finish
group: Modeling
cat: finish
summary: Everything that makes a part read as hard surface — details placed where you point, patterns, grips and panel lines, Sharpen in one click, bevels per edge, chamfers turned into fillets and back, support loops and creases for Subdivision.
---

Hard-surface tools live in the **Hard S** tab: **Face grid**, **Panels**, **Repeat & move**, **Stencils**, **Surface**, **Panel lines**, **Sharpen**, **Bevel & fillet**, **Creases**, **SubD**, **Shading**, **Add modifier**, **UV & bake** and **Export**; weld beads, decals and the studio light wait in **Extras**. Bevel itself ([[Ctrl+B]]) is a History step in Edit Mode — see [Edit Mode tools](edit-mode.html).

![The Hard S tab, all tools shown.](img/panel/tab_acabamento_all.png "Hard S, expanded."){.narrow}

## Face Grid

:::tool modpro.face_grid
Point at a face: a grid lies on it. Draw, then take the drawing itself and push it in or pull it out.

#### Draw
1. [[Tab]] picks what you draw with: **cells** (drag over them), **lines** (click the corners, the first one closes the shape), **circles** (drag from the middle) or **triangles** (drag from the middle to a corner; [[P]] changes to diamond, pentagon, hexagon or octagon, [[Shift]] points it freely).
2. Shapes that touch become one. **Blue** is solid. [[X]] changes to **red**: a red shape is a hole in the blue one.
3. To round a corner of a line, keep the button down on it and drag. Or point at any corner and press [[C]]: square, 45°, round. Away from the corners, [[C]] changes all of them.
4. Press the mouse on the blue drawing and drag: in cuts, out raises, past the back is a hole. Or type the depth and press [[Enter]]; with a minus it goes out.
5. The cut can still be changed: pull it again, type another number, add a red shape. Draw beside it to begin the next one, on the same grid.

#### Keys
| Key | What it does |
|---|---|
| [[Wheel]] | More or fewer cells |
| [[Shift+Wheel]] | Turn the grid by 15° |
| [[F]] | Along the edge under the mouse; again: back to automatic |
| [[G]] | Whole cells from edge to edge, or a fixed size |
| Number, [[Enter]] | Before drawing: cells across, or their size. With a drawing: its depth |
| [[Ctrl+Wheel]] | Size of the corners |
| [[S]] | Symmetry: left-right, up-down, both |
| [[R]] | Round grid: what you draw comes round the middle. With a drawing: repeat it around |
| [[↑]] [[↓]] | How many around |
| [[I]] | Turn it in or out |
| [[T]] | Through the part |
| [[N]] | A part of its own instead of joined to this one |
| [[K]] | Keep the drawing as a [stencil of your own](#tool-save_stencil) |
| [[Shift]] | Square block; lines in 45° steps; fine depth |
| [[Ctrl]] | Snap to points of the face; depth in quarters of a cell |
| [[RMB]] | One step back |
| [[Enter]] / [[Esc]] | Done |
:::

![Draw in blue, holes in red, pull, done.](img/models/face_grid.png "A curved outline with two slots and a circle, pulled out of the face.")

#### Around a middle
[[R]] lays slices and rings around the middle of the face, or around a round hole beside the mouse. Draw one cell, circle or shape and it comes round: bolt holes, pockets, teeth, notches in the rim. [[↑]] and [[↓]] change how many; before drawing you can also type the number. Drag cells all the way round for a full ring. Later, **Around** in the step's values changes it.

![One drawing, six times around; a part made with four of them.](img/models/face_grid_round.png "The round grid, and a wheel with pockets, bolt holes, teeth and notches.")

:::tool modpro.face_grid edit=True title="Edit Grid Drawing" id="tool-edit_grid_drawing" desc="Open the picked Grid Cut of the History again: change its shapes, holes, corners and depth."
Pick the **Grid Cut** in the History and run it: the drawing is in your hand again, with its shapes, holes and corners.
:::

#### Shape the far end
Pick the **Grid Cut** in the History: its balloon has the values.

| Value | What it does |
|---|---|
| **Contact** | Rounds the edge where a raised piece meets the part |
| **Taper** | The top or floor gets smaller; below zero larger |
| **Twist** | Turns the top or floor |
| **Tilt**, **Tilt Direction** | A slanted top, or a floor that runs like a ramp |
| **Around** | How many times it comes round |

![Plain, Contact, Taper, Twist, Tilt.](img/models/face_grid_shapes.png "The same drawing: plain, with Contact, and with Taper, Twist and Tilt.")

#### On curved surfaces
The grid bends with the part. Around a cylinder, cone, ball or dome it has whole cells for the full turn; on any other curved surface it covers a piece around the mouse. Everything else works the same: cells, lines, circles, triangles, red holes, corners, depth. [[R]] repeats the drawing around the part. Drag all the way round for a belt. [[T]] cuts through the wall of a tube; a solid part has no other side to reach.

![The grid on a cylinder, and parts made with it.](img/models/face_grid_curved.png "Slots, holes and triangles around a tank; windows around a ball.")

## Stencils

A stencil is a finished detail — a vent, a hatch, a triangle, a screw, a pipe in its channel — that you place on the part. It is a **live cut**: the part keeps its own topology, no loops run across it, and it follows flat faces, cylinders and spheres. Each one is a step of the [History](history.html#cuts-and-stencils) with its own depth, bevel, size and tone.

:::tool modpro.stencil_library
Opens the pictures of every stencil by family. Click a picture, then click on the part, as many times as you like.

Below the pictures you choose what it does to the part:

- **Sunk** — pressed into the surface, with a floor.
- **Raised** — the same design the other way round, standing up.
- **Hole** — open, you see the other side. On a sheet without thickness, **Depth** is how thick the rim of the hole is.

And how its edge looks: **Round**, **Flat** (a crisp, machined bevel) or **Sharp**. All of it can be changed later in the stencil's History step.

#### Keys while placing
| Key | What it does |
|---|---|
| [[LMB]] | Place one |
| [[Tab]] | Open the pictures again |
| [[A]] / [[D]] | Other shape of the family |
| [[W]] / [[X]] | Other family |
| [[I]] | Invert: sunk or raised |
| [[M]] | Sunk, raised or hole |
| [[F]] | Round, flat or sharp edge |
| Hold [[S]] and move | How deep it sinks |
| Hold [[B]] and move | Size of its edge |
| [[Wheel]] | Size |
| [[Shift+Wheel]], [[Q]] / [[E]] | Turn |
| [[Ctrl]] | Snap to the middle of the face |
| [[R]], then [[Ctrl+Wheel]] | Repeat it around the part, and how many |
| [[V]] | The same one on the other side |
| [[Backspace]] | Take the last one back |
| [[Enter]] / [[Esc]] | Done |

While you move, you see a light version of the stencil; it turns into the final one when the mouse rests or when you click.

To move one later, turn on **Cutters**, select it and click **Stencils**: it is under your mouse, with its settings.

#### Around and mirrored
While placing, [[R]] repeats the stencil around the part's middle and [[Ctrl+Wheel]] changes how many; [[V]] puts the same one on the other side. Later, **Around** and **Mirror** are in its History step.
:::

The **Damage** family has scratches, cracks, dents, chips and broken spots, to wear a part down after it is finished.

:::tool modpro.save_stencil
Draw a shape with [Face Grid](#face-grid) and press [[K]] to keep it, or pick its **Grid Cut** in the History and run this tool. It gets a name and a picture and stands in the family **Mine**, in every file, with the same settings as the stencils of Mako. To delete one of yours, press [[X]] twice on its picture.
:::

![Some of the stencils.](img/models/stencils.png "Part of the library. Everything is real geometry.")

:::tool modpro.pattern_fill
Select faces in Edit Mode, click **Pattern Fill** and pick a picture: it repeats over the faces. The part goes back to Object Mode so you see the result.

The pattern's History step has its **Type** (sunk, raised, hole), **Depth**, **Edge**, **Hole Size** and **Across**, how many fit the short side. Spacing, margin, rotation and placement (fill, single, radial, mirror) are in *Adjust Last Operation*, and again when you select the pattern's cutter and run **Pattern Fill**.
:::

:::tool modpro.edge_kit
Select an edge loop or a few edges, then run it: screws, pins, slots or dashes walk along them at an even spacing, a little inside the face. In *Adjust Last Operation*, **Any Stencil** uses any other shape.
:::

:::tool modpro.auto_panels
Select a flat face and run it: it is divided into panels with fine joints, screws at the corners and some sunken plates. Change **Seed** for another layout.
:::

## Plating

:::tool modpro.plating
Select the faces to cover in Edit Mode (a wing, the side of a hull, a cowling) and run it. They become a skin of panels that follows the outline of the selection, so a tapered wing gets tapered panels. Select faces that go **all the way round** the part for a belt.

It is one cut and one step of the History, however many panels there are. Pick the step to change it:

| Value | What it does |
|---|---|
| **Rows**, **Columns** | How many panels |
| **Gap**, **Depth** | The seams between them |
| **Shift**, **Uneven** | Move every second row, and make the panels different in size |
| **Deeper**, **Hatches**, **Slots** | How many panels lie lower, open as a door, or carry slots |
| **Bolts**, **Bolt Size**, **Bolt Spacing** | Bolts along the edges. They leave out holes and other cuts |
| **Layout** | Another arrangement |

On a part with **Symmetry**, leave a small distance between the selection and the mirror plane. On a **Lathe** part, turn on **Ready for Details** and run **Apply Mods** first, so that its faces can be picked.
:::

## Repeat and move

:::tool modpro.radial_around
Blades around a hub, bolts around a flange, petals around a nozzle. Select the part, run the tool and **click the object in the middle**: the copies go around the origin of that object. [[Wheel]] changes how many before you click.

The ring stays live. Move or turn the middle and it follows. **Copies**, **Angle** (less than a full turn for an arc), **Axis** and **Rise** (a spiral) are in the balloon. An Empty works as the middle too.

To follow a drawn line instead, use [Curve Array](curves-deform.html#tool-curve_array) in the Curves tab.
:::

:::tool modpro.hinge
Doors, covers, flaps, legs. In Edit Mode, pick the edge the part turns about. In Object Mode, select the part, then its pin last. The part gets a small pivot, and **Open** in the balloon swings it between **Closed At** and **Open At**. Open can be animated.

Cuts made by something that stays behind are baked into the part, so it keeps its shape when it swings. The link between Open and the movement is kept in the file, but the slider needs Mako.
:::

## Surface and tones

:::tool modpro.tone title="Light, Mid and Dark Tone"
Three neutral paints that read well together: a light shell, a mid grey for plates and a dark one for what is deep. They go to the selected faces, the whole part, or only to the inside of the selected stencil.
:::

:::tool modpro.surface_grip
Fine relief as a material on the selected faces: no geometry. See it in Material Preview or Rendered.
:::

**Panel Line**, **Rivet Line**, **Hatch** and **Curve to Panel** have their own family, **Panel lines**: see [Panel lines](cuts.html#panel-lines-text-and-logos).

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
3. Press [[E]] with the mouse over an edge, then drag, to give that edge its own width.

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

:::tool modpro.mark_edges kind=CREASE title="Crease Softness"
**Mark Crease** keeps the selected edges hard under a Subdivision. Raise **Softness** in its balloon and they become a clean round with that radius instead. The round is live (*Crease Softness* and *Crease Hold* in the modifier list): your mesh keeps its few edges, the flat faces beside it stay flat, and it shows with or without a Subdivision. Set it back to 0 for the hard crease.
:::

:::tool modpro.crease_set_new source=SELECTED title="Crease Sets"
Named sets of creased edges, saved in the part: **Crease Set** from the selected edges, **Crease Hard** from every hard edge of the part; **Delete Set** removes the active one. In Edit Mode more buttons add to, take from, select and refind a set. Each set has its own strength and **Softness**. A lighter alternative to support loops when your renderer reads creases.
:::

## Shading, modifiers and weld

:::tools section=acabamento groups="Shading,Add modifier"

**Weld Beads**, **Smooth Weld** and **Square Weld** (Extras) draw weld seams along the selected edges.

:::tool modpro.decal_place
Presets: **Panel Line**, **Vent Grille**, **Warning Stripe** (no image files needed), or your own image.
:::

## Bake Final

:::tool modpro.bake_final
Makes one clean, closed mesh of the selected parts: cuts, stencils and modifiers go in, and parts that go into each other become one surface. **Contact** rounds the edge where they meet. The originals stay in the file, hidden, live and editable.
:::

## Every Hard S tool

:::tools section=acabamento
