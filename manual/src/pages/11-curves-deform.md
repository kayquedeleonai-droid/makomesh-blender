---
title: Curves & Deform
slug: curves-deform
group: Modeling
cat: curves
summary: Curves that stay editable — lathe, loft, sweeps, cables, pipes, curve arrays — and live deformers: bend, taper, twist, stretch, conform, lattice and radial array.
---

## Curves

![The Curves tab, all tools shown.](img/panel/tab_curvas_all.png "Curves, expanded."){.narrow}

The tab's families: **Curves**, **Lathe & Loft**, **Sweep a profile** and **Along a curve**; **Molding** and **Rubber Seal** wait in **Extras**.

A curve has its own History: its shape (Base), what makes it solid (**Tube** or **Ribbon**) and its modifiers. The eye turns Tube / Ribbon off and remembers its size; **+ Tube** / **+ Ribbon** add what isn't there; **To Mesh** converts the curve into an editable mesh.

:::tool modpro.add kind=C_RECT title="Rect Curve" desc="A rectangle curve whose corners you round one by one; it stays editable in its balloon."
**Circle Curve**, **Line Curve**, **Rect Curve** and **Polygon Curve** start an editable curve.
The balloon has **Corner Radius**, the corner **Blend** — **G2 · Smooth** (curvature-continuous) or G1 — **Corner Segs**, and four corner switches ↖ ↗ ↙ ↘ to round only some corners.
:::

:::tool modpro.lathe
To put panel lines, stencils and cuts on a turned part, start from a curve and turn on **Ready for Details** in *Adjust Last Operation*: the profile becomes a mesh with crisp corners, and the turning stays live.
:::

:::sprite modpro_lathe caption="Lathe: a profile turned into a round part."

:::tool modpro.loft
After moving or editing the profiles, **Update Loft** rebuilds it; **Edit Profiles** shows and selects them.
:::

:::tool modpro.sweep profile=MOLDING mode=ADD title="Sweep"
A profile along a curve (or along selected edges): **Tube**, **I-Beam**, **L Angle**, **U Channel**, **Rail**, **My Profile** (your own curve), **Molding** and **Rubber Seal** (Extras), and **Groove V** / **Groove U**, which cut into the part (select the part, then the curve).
:::

:::sprite modpro_sweep caption="Sweep: a profile along a curve."

:::tool modpro.curve_array
:::

:::tool modpro.cable_draw
Click where the cable starts and where it ends — on parts, or in empty space: with no part under the mouse the point lands on the ground, or at the 3D cursor's depth. **Cable Between** makes a cable between 2 selected vertices (Edit Mode) or 2 parts.
:::

:::tool modpro.pipe_draw
**Pipe on Curve** runs a pipe along the selected curve or edges.
:::

### Every Curves tool

:::tools section=curvas

## Deform

![The Deform tab.](img/panel/tab_deformar.png "Deform."){.narrow}

Deformers are modifiers: they are listed in the part's [History](history.html) after its steps (marked **M**). Click one for its values, the eye turns it off, **Apply** makes it part of the mesh.

:::tool modpro.deform method=BEND title="Bend · Taper · Twist · Stretch"
Live deformers on the part's axis; the angle or factor sits in the balloon. Tip: put the 3D cursor where the bend should start (*Shift+S › Cursor to Selected*).
:::

:::tool modpro.conform
:::

:::sprite modpro_conform caption="Conform: press a part onto a surface, like a sticker."

:::tool modpro.lattice
:::

:::tool modpro.radial_array
To turn copies around another object and keep them linked to it, use the Hard S tab's [Radial Array](finish.html#tool-radial_around).
:::

### How to…

**Bend a pipe 90°.** Select › **Bend** › balloon: Angle 90°, pick the axis.

**Wrap a strap around a body.** Select the strap, then the body (active) › **Conform**.

**Make a turbine.** One blade › **Radial Array** › Count 12.

### Every Deform tool

:::tools section=deformar
