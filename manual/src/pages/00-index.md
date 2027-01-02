---
title: Mako Mesh Manual
slug: index
group: Start
cat: brand
summary: A 3D modeling add-on for Blender that speeds up your workflow, with an editable History — procedural and non-destructive. Find a tool, learn its keys, get the workflow.
---

Mako Mesh puts a compact panel inside the 3D view and turns your Edit Mode actions into **steps you can change later**. Model a part, go back to the third step, make the extrude deeper — everything after it rebuilds. Around that core: live cutters you draw on the surface, one-click bevel finishing, an inset that never folds, quad retopology from hand-drawn to fully automatic, and a material and kit Library.

![The Mako panel in the 3D view: Pivot card, favorites, two rows of tabs and the History bar.](img/panel/panel_black.png "The Mako panel (Black tone, UI scale 2). Everything runs from here, from the command palette (Alt+Space) and from Blender's F3 search."){.narrow}


## Start here

<div class="cards">
<a href="getting-started.html" style="--cat:#3d7bff;--cat-l:#2563eb"><span class="ticon"><svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5v11 M7.5 10l4.5 4.5 4.5-4.5 M4.5 17.5v3h15v-3"/></svg></span><b>Install &amp; first run</b><span>Install the zip, take the tour, learn the panel in five minutes.</span></a>
<a href="history.html" style="--cat:#3d7bff;--cat-l:#2563eb"><span class="ticon"><svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 12a8.5 8.5 0 1 0 2.49-6.01 M2.5 3v4h4 M12 7.5V12l3 2"/></svg></span><b>History</b><span>Every step stays editable: change it, turn it off, reorder it.</span></a>
<a href="workflow.html" style="--cat:#3d7bff;--cat-l:#2563eb"><span class="ticon"><svg class="i" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="M10.5 3.5a7 7 0 1 0 0 14a7 7 0 1 0 0-14Z M15.5 15.5l5 5"/></svg></span><b>Find anything</b><span>Command palette, shortcut sheet, favorites 1–8, profiles.</span></a>
</div>

## Tools by tab

The panel has two rows of tabs: **Create · Edit · Hard S · Cuts · Curves · Retopo**, then **Measure · Scatter · Deform · Display · Library · Align**. Every tab is one click away. Each page below covers one area, with every tool's keys, options and tips.

| Area | What you do there |
|---|---|
| [Create](create.html) | Primitives that stay editable, parts (bolts, nuts, rivets, vents, slots, springs), functional parts (hinges, latches, wheels, pistons…), drawn shapes, splines, SDF blends |
| [Curves & Deform](curves-deform.html) | Lathe, loft, sweeps, cables, pipes; bend, taper, twist, conform, radial array |
| [Cuts](cuts.html) | Draw Cutter, Repeat Cut, Instant Cut, live cutters, Round Cut, Boolean Cleanup, Blend Union, Quad Cage, text and logos, section view |
| [Hard S: details & bevels](finish.html) | Face Grid, Stencils, Pattern Fill, Plating, Radial Array, Hinge, Surface Grip, Panel Line, Sharpen, Variable Bevel, Bevel Width, Strip Width, To Fillet / To Chamfer / Remove Chamfer, support loops, creases, shading |
| [Smart Inset](smart-inset.html) | The inset that never folds over itself |
| [Edit Mode tools](edit-mode.html) | Extrude, Bridge, Multi-Cut, Quick Loops, Target Weld, Soft Select, Auto Symmetry and more |
| [Retopo](retopo.html) | Make Live, Quad Draw, Auto Quads, Patch Fill, Topo Guide, Check Mesh, Mirror by ID |
| [Measure, Pivot & Align](measure-pivot.html) | Real scale, exact size, ruler; the Pivot card (origin, 3D cursor, mirror, apply, view, snap, flatten, gizmo, align); the Align tab (line up, center on the world, stack, distribute, place on a surface) |
| [Display, Library & Extra Modules](more-modules.html) | Help, viewport look, Blender themes; materials and your kits; Sculpt, Simulation, Rig and Nature |
| [Export & Studio QC](export-qc.html) | Bake Final, one-click exports for engines, print and film, with studio checks |
| [Bake & UV](bake-uv.html) | Auto Seams + UV, Auto UV, Bake from Live, Bake High → Low |

## Conventions

- **LMB / MMB / RMB**: left, middle, right mouse button. **Wheel**: the mouse wheel.
- Keys look like [[Ctrl+B]]. On macOS, Blender maps [[Ctrl]] to [[Ctrl]] (not [[Cmd]]) unless you changed it.
- *Italic paths* are places in the UI: *Edit › Preferences › Add-ons › Mako Mesh*.
- **Bold Title Case** names are buttons and tools exactly as the panel shows them.
- A tool's description in its card comes straight from the add-on's tooltip, so it always matches your version.
