---
title: Scatter
slug: scatter
group: Modeling
cat: scatter
summary: Spread rocks, grass, debris or bolts over a part — fill it, paint them on, or line them up along edges and points. Every scatter is a History step you can change later.
---

The **Scatter** tab spreads copies of other objects over the selected part. The copies live in a light layer parented to the part ("Rocks Fill · Ground"), drawn by Geometry Nodes, so even 100,000 copies keep the file small. Nothing is applied to the part's mesh.

## Where to scatter

- **Fill** covers the whole part; in Edit Mode, only the selected faces.
- **Paint** brushes copies on in the viewport; **Erase** brushes them off (any scatter). **Bigger** and **Smaller** brush their size.
- **Along Edges** puts a row of copies along the selected edges, inside the face (Side Offset moves the row in).
- **On Points** puts one copy on each selected vertex; **Face Centers**, one on each selected face — bolts on a panel, rivets along a seam.

## What to scatter

- **Looks** are ready-made starting points: **Rocks**, **Grass**, **Debris**, **Bolts**.
- **Use Selected** scatters the other selected objects. **Mix** sets weights between sources (70 % rock A, 30 % rock B), your My Kits included. **Avoid** keeps copies away from the selected objects (a path, a pipe).

## Rules

The **Rules** drawer: Max slope, Edge fade, Clumps, Follow surface (align to the normal or stay upright), Avoid distance, Camera only, and the viewport **Display** (Full, Points, Boxes) with a Viewport % for very dense scatters. Density, minimum distance, seed, size and rotation ranges are in Adjust Last Operation and in the step's balloon.

## In the History

Each scatter is a step of the part's [History](history.html): change its density or rules later, turn it off (the layer hides), reorder it, copy it to other parts, lock or bake it like any step. Hovering the step lights its copies and shows how many there are. If an earlier step changes the faces, the scatter finds its faces again.

**Realize** is a step too: **Realize** makes the copies real objects that share their mesh, **Realize Mesh** makes them one mesh (to export or sculpt over). Turn the step off or delete it and the scatter is live again.

## Every Scatter tool

:::tools section=espalhar
