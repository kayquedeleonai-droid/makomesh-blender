---
title: Measure, Pivot & Align
slug: measure-pivot
group: Modeling
cat: measure
summary: Real-world scale, exact sizes and a quick ruler; the Pivot card for origin, 3D cursor, mirror, apply, view, snap, flatten, gizmo and align; and the Origin tab for placing and lining up parts.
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
| **Align** | Line parts up on the active one | Align X / Y / Z · By Min / Mid / Max · Spread X / Y / Z with a live **Gap** |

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

**Line up parts.** Select them, active last › **Align X / Y / Z**; Min / Mid / Max picks the sides. **Spread** lays them in a row; drag **Gap** to change the spacing, ↻ puts them back.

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

## The Origin tab: placement and alignment

![The Origin tab, all tools shown.](img/panel/tab_origem_all.png "Origin, expanded."){.narrow}

The families: **Origin** and **3D Cursor** (Center, Base, Top, Cursor, Selection, World, Exact Point), **Align to active**, **Place**, **Align** and **Distribute**. **Top** and **Base** always mean the world's top and bottom, also on a part turned upside down.

### Place on a surface

:::tool modpro.attach
:::

:::tool modpro.place_parts
:::

:::tool modpro.blend_detail skirt=False
**Blend + Skirt** adds a skirt that melts the base into the surface.
:::

:::tool modpro.face_to_face
#### Steps (Object Mode)
1. Select both parts.
2. **Face to Face**, then click a face on the part to move, then a face on the target: the first face lands flat on the second.
:::

:::tool modpro.make_live
More on Live surfaces in [Retopo](retopo.html#tool-make_live).
:::

### Every Origin tool

:::tools section=origem
