---
title: Export & Studio QC
slug: export-qc
group: Pipeline
cat: finish
summary: One click to a file that's right for Unity, Unreal, Godot, the web, a 3D printer or a film pipeline — checked against a studio profile first, if you want.
---

## Export Ready

The **Export** family of the **Hard S** tab starts with [Bake Final](finish.html#tool-bake_final), which makes one clean, closed mesh of the selected parts. The other tiles (**GLB**, **FBX Unity**, **FBX Unreal**, **OBJ**, **STL Print**, **USD Cage**, **Alembic Cage**) export the selected parts (or everything visible). Cutters and other Mako helpers are left out, and modifiers are applied **in the file only** — your .blend keeps its History and live modifiers.

:::tools section=acabamento groups="Export"

| Preset | Target |
|---|---|
| **GLB** | glTF binary for the web and Godot |
| **FBX Unity** | FBX with Unity's axes and scale |
| **FBX Unreal** | FBX with Unreal's axes and smoothing |
| **STL Print** | Millimeters, one closed mesh |
| **OBJ** | The universal format |
| **USD Cage** / **Alembic Cage** | The Subdivision cage with its creases, for film pipelines (below) |

**Where files go:** `<blend folder>/export` when the .blend is saved; otherwise a *Mako Mesh Exports* folder in your Documents (or Downloads).

### Studio QC before the file is written

Every Export Ready preset has **Studio QC first**: **Auto** (on once this scene works with a Studio QC profile — you ran, loaded or saved one), **On** or **Off**. A failing part stops the export and opens the report, part by part, with **Select** buttons and **Export Anyway**.

:::tool modpro.export_qc_force
:::

## Film cages

:::tool modpro.export_usd_cage
:::

:::tool modpro.export_abc_cage
:::

## Studio QC

:::tool modpro.qc_run
#### Built-in profiles
| Profile | Checks (fail ✕ / warn △) |
|---|---|
| **Game prop** | ✕ n-gons, non-manifold, lamina, zero-area, flipped normals, loose parts, doubles, missing UVs, naming (`SM_…`), frozen transforms, baked history, triangle budget (10,000) · △ UV overlaps, UV flips, self-intersections |
| **Film hero subD** | ✕ n-gons, non-manifold, lamina, zero-area, flipped, loose, doubles, missing / overlapping / flipped UVs, frozen transforms, baked history · △ triangles, poles, self-intersections, naming (`…_geo`) |
| **Creature rig-ready** | ✕ n-gons in deforming areas, poles, non-manifold, lamina, zero-area, flipped, loose, doubles, self-intersections, X symmetry, loops around eyes and mouth (≥ 3), missing / overlapping / flipped UVs, naming, frozen transforms, baked history · △ n-gons, triangles |

**Save QC Profile** writes the current profile as JSON — share it with your team or edit its rules in a text editor; **Load QC Profile** makes a .json the current one.
:::

:::tools
modpro.qc_save_profile
modpro.qc_load_profile
:::

## Before you export

| Target | Run first |
|---|---|
| A game engine | [Check Mesh](retopo.html#tool-check_mesh) or Studio QC (*Game prop*), then the FBX / GLB preset |
| A 3D printer | **Scale Check**, then Check Mesh (open borders and self-intersections matter), then **STL Print** |
| A film pipeline | [Topology Guide](retopo.html#tool-topo_guide), Studio QC (*Film hero subD*), then **USD Cage** or **Alembic Cage** |
