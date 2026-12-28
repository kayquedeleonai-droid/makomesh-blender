---
title: Measure, Pivot & Align
slug: measure-pivot
group: Modeling
cat: measure
summary: Real-world scale, exact sizes and a quick ruler; the Pivot card for origin, 3D cursor, mirror, apply, view, snap, flatten, gizmo and align; and the Align tab for lining parts up, centering them on the world, stacking, spreading and placing them on a surface.
---

## The Pivot card

The Pivot card sits at the top of the panel, in two rows: **Pivot** (origin and 3D cursor), **Mirror** X Y Z and **Apply** L R S, then **View**, **Snap**, **Flatten**, **Gizmo** and **Align**. One-action buttons click straight through; a **corner wedge** means the button has options — click the wedge or right-click the button to open its **drawer**, laid over the panel (nothing below moves). The caption under each row names the button under the mouse. A drawer closes on a click anywhere outside it, or [[Esc]].

<div class="row2" markdown="1">

![Origin drawer.](img/panel/drawer_origin.png "Origin to: Center, Base, Top, Cursor, Selection, World."){.narrow}

![Mirror options drawer.](img/panel/drawer_mirror.png "Mirror options: Bisect / Flip side, around Local, World, Cursor or Active."){.narrow}

</div>

| Button | Click | Drawer |
|---|---|---|
| **Pivot › Origin** | Origin to the part's center | Center, Base, Top, Cursor, Selection, World |
| **Pivot › 3D Cursor** | 3D cursor to the selection | Center, Base, Top, Origin, Selection, World |
| **Mirror X / Y / Z** | Live, non-destructive symmetry on that axis. It keeps the side your part is on and copies it to the other side | Cut: **Bisect**, **Flip side** · Around: **Local**, **World**, **Cursor**, **Active** |
| **Apply L / R / S** | Apply location, rotation or scale | Location, Rotation, Scale, All |
| **View** | Wire / Solid / X-Ray | Shading: Wire, Solid, Material, Render · Overlay: Edges, X-Ray · Select: **Visible only**, **Through** |
| **Snap** | A split button: the magnet turns Blender's snapping on and off ([[Shift+Tab]] does the same); the other half shows the target | **Snap to**: Vertex, Edge, Face, Edge Center, Perpendicular, Volume, Increment, Grid, Face Nearest (click = only this one, [[Shift]]+click = add or take away) · **Base**: Closest, Center, Median, Active · **Align Rotation**, **Backface Culling** · **More ›** opens Blender's snapping popover |
| **Flatten** *(Edit Mode)* | Press the selected points onto one plane, no merging | World: Auto, View, X, Y, Z · Local: X, Y, Z · Level: Min, Mid, Max |
| **Gizmo** | Axes of the move / scale gizmo | Fit, Normal, Local, Global |
| **Align** | Line parts up on the active one, live (the one-click tools are in the [Align tab](#the-align-tab-line-up-center-stack)) | Align X / Y / Z · By Min / Mid / Max · Spread X / Y / Z with a live **Gap** |

:::tools title="Mirror X / Y / Z"
modpro.mirror axis=X
modpro.mirror axis=Y
modpro.mirror axis=Z
:::

<div class="row2" markdown="1">

![View & selection drawer.](img/panel/drawer_view.png "View & selection."){.narrow}

![Align & spread drawer.](img/panel/drawer_align.png "Align & spread, with the live Gap."){.narrow}

</div>

### Snap

![The Snap drawer.](img/panel/drawer_snap.png "Snap: targets, Base and options. The magnet half turns snapping on and off."){.narrow}

The Snap button reads and writes Blender's own snap settings, so Blender's header and [[Shift+Tab]] stay in step with it. [[Alt]]+click on the target half cycles Vertex › Edge › Face › Increment. The magnet turns amber while a [Live](retopo.html#tool-make_live) surface holds the snapping. Only the targets your Blender version has are shown.

### How to…

**Snap a part to a vertex.** Click the target half of **Snap** › **Vertex**, turn the magnet on, then move the part with [[G]].

**Scale points flat (like scaling to 0 on an axis).** Edit Mode › select › **Flatten › Auto** (the plane they lie closest to) or **View** (flat in depth as you see them). Each flatten is a History step: its balloon lets you change the plane later.

**Rebuild a lost local axis.** Edit Mode › select points › **Gizmo › Fit**: X runs along the points, Z across their plane, the pivot goes to their middle and the Scale tool is picked — press [[S]] and an axis to scale them flat.

**Line up parts.** Select them, active last › **Align X / Y / Z**; Min / Mid / Max picks the sides. **Spread** lays them in a row; drag **Gap** to change the spacing, ↻ puts them back. For one click per job (X Mid, Center X on the world, Drop to Floor…) use the [Align tab](#the-align-tab-line-up-center-stack).

**Select only what you see.** **View › Select: Visible only**. It holds in Solid and Wire.

![Flatten drawer, Edit Mode.](img/panel/drawer_flatten.png "Flatten points (Edit Mode only)."){.narrow}

:::tool modpro.gizmo_fit
:::

:::tool modpro.flatten
:::

## Measure

![The Measure tab.](img/panel/tab_medida.png "Measure: the Real Scale strip on top, then Ruler, Exact Size, Human Scale and Scale Check."){.narrow}

:::tool modpro.real_scale unit=CM title="Real Scale (m · cm · mm)"
The strip at the top of the Measure tab. It also sets the units the balloons use. Off, parts use Mako's classic sizes.
:::

:::tool modpro.set_real_size
:::

:::tool modpro.ruler
:::

:::tool modpro.size_reference
:::

:::tool modpro.scale_check
:::

:::tools section=medida

The Section View is in [Cuts](cuts.html#section-view). **Maya Keys** is in the Display tab: see [Keymaps › Maya-style keys](keymaps.html#maya-style-keys).

## The Align tab: line up, center, stack

![The Align tab, all tools shown.](img/panel/tab_alinhar_all.png "Align, expanded: the 3×3 matrix, World, Distribute."){.narrow}

The **Align** tab closes the second row of tabs. It has three families: **Align**, **World** and **Distribute**. Every tile does one thing in one click; [[F9]] (Adjust Last Operation) changes it afterwards with exact values.

### Align: the 3×3 matrix

The first nine tiles are a matrix, like the align buttons of a design tool: three axes (**X** left–right, **Y** front–back, **Z** bottom–top) times three sides (**Min**, **Mid**, **Max**). **X Min** lines up the left sides, **X Mid** the middles, **Z Min** the bottoms, and so on. The glyphs show it: X is a wall with the parts lined up on it, Z is a floor, Y leans back into depth.

- **Object Mode:** select the parts, the target **last** (the active part, it stays put). The others move on that one axis only. With one part selected, it lines up on the world (X Min puts its left side on X = 0).
- **Edit Mode:** the selected points line up on the selection's min, middle or max — an editable **Flatten** step in the [History](history.html) (Plane X / Y / Z, Level Min / Mid / Max).
- **Adjust Last Operation:** **To** Active Part, Selection (the box around them all), 3D Cursor or World; **By** Bounds (what you see, modifiers included) or Origin; **Axis** X, Y, Z or all three.

Parts are measured on their real points: a part turned 45° lines up by its corner, not by an invisible box around it. A child whose parent is selected too rides along with the parent (it isn't moved twice).

**Stack** puts the selected parts on top of the active one, touching, one above the other (the lowest first). In Adjust Last Operation: another axis, **Next to −** / **Next to +**, and a **Gap**.

**Match Rotation** turns the selected parts to the active part's rotation; each keeps its place and size. **Heading Only** turns them around Z alone (furniture on a floor).

:::tool modpro.face_to_face
#### Steps (Object Mode)
1. Select both parts.
2. **Face to Face**, then click a face on the part to move, then a face on the target: the first face lands flat on the second.
:::

### World

| Tile | What it does |
|---|---|
| **Center X** / **Center Y** / **Center Z** | Centers the parts on that world axis; the other two axes stay. By Bounds: the middle you see goes to 0, whatever the origin |
| **Center** | Centers the parts on the world on all three axes |
| **To World Origin** | Sends the parts to 0, 0, 0 by their **origin** (like [[Alt+G]]) |
| **Drop to Floor** | Rests the lowest point of each part on the floor (Z = 0); X and Y stay |

Why two kinds: **Center** asks "is it in the middle?" — the part's bounds, because Origin › Base or Top often puts the origin at the bottom or the top. **To World Origin** asks "where is the part?" — its origin. Switch **By** in Adjust Last Operation for the other one. In Edit Mode the World tiles move the selected points as one block (a History step named after the tile).

### Distribute

**Along X**, **Along Y**, **Along Z** space three or more parts evenly; the two end parts stay put. Equal gaps by default, Equal Centers in Adjust Last Operation. For a row with an exact gap you can drag, use the Pivot card's **Align › Spread** and **Gap**.

### Every Align tool

:::tools section=alinhar

## Place on a surface

Origin and 3D Cursor live in the [Pivot card](#the-pivot-card) (Center, Base, Top, Cursor, Selection, World, Exact Point); **Top** and **Base** always mean the world's top and bottom, also on a part turned upside down. The Origin tab became **Scatter** in 0.80; its placing tools moved to the Align tab's **Place** family: Attach, Blend Detail, Blend + Skirt, Orient to Face, Part to Cursor and Straighten Up.

:::tool modpro.attach
:::

:::tool modpro.blend_detail skirt=False
**Blend + Skirt** adds a skirt that melts the base into the surface.
:::
