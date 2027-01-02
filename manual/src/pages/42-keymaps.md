---
title: Keymaps
slug: keymaps
group: Workflow
cat: workflow
summary: Every key Mako adds, why it picked those keys, how to change them, and the Maya-style keys switch.
---

Hold [[?]] or [[F1]] over a 3D view for the live [shortcut sheet](workflow.html#shortcut-sheet). This page is the full reference.

## Global keys

| Keys | What it does |
|---|---|
| [[Alt+Space]] | Command palette {op=modpro.palette key="Alt+Space"} |
| [[?]] / [[F1]] | Shortcut sheet (hold; tap to pin) {op=modpro.shortcut_sheet key="F1"} |
| [[1]]–[[8]] | Favorites (see *Favorite keys*: 1–8, Alt+1–8, or over the panel only) |
| [[Ctrl+Shift+Space]] | Classic search popup {op=modpro.tool_search key="Ctrl+Shift+Space"} |
| [[Ctrl+Alt+Shift+Space]] | Show / hide the panel {op=modpro.panel_toggle key="Ctrl+Alt+Shift+Space"} |
| [[Alt+Shift+A]] | Mako pie menu {op=wm.call_menu_pie key="Alt+Shift+A"} |
| [[RMB]] / [[Alt+RMB]] | Ring menus: modes / tools (option; the tools key can be Shift+RMB) {op=modpro.marking_menu key="RMB"} |
| [[Alt+Shift+R]] | Repeat Cut: the last Draw Cutter shape again under the mouse {op=modpro.draw_cutter_repeat key="Alt+Shift+R"} |
| [[Shift+Q]] | Smart Menu |
| [[Shift+Tab]] | Snapping on / off (Blender's key; the Pivot card's Snap button follows it) |
| [[E]] · [[I]] · [[Ctrl+B]] *(Edit Mode)* | Extrude · Smart Inset · Bevel as History steps {op=modpro.step_drag key="Ctrl+B"} |
| [[Alt+1]] / [[Alt+2]] / [[Alt+3]] | Smooth preview: cage / cage + smooth / smooth {op=modpro.smooth_preview key="Alt+3"} |
| [[Page Up]] / [[Page Down]] | Smooth preview level {op=modpro.smooth_preview key="Page Up"} |
| [[Y]] | Re-enter the last Mako drawing tool {op=modpro.reenter_tool key="Y"} |
| [[B]] *(Edit Mode)* | Soft selection: tap on/off, hold and drag = radius — only with its **B Key** option on {op=modpro.soft_select_adjust key="B"} |
| [[H]] | Hide / show balloons — only with **H hides/shows the balloons** on |
| [[Ctrl+Wheel]] *(over the panel)* | Darker / lighter panel |

:::tip title="Change a key"
*Preferences › Mako Mesh › Shortcuts* lists the main keys: click one, press the new key; the ✕ turns it off. For the others, use Blender's *Preferences › Keymap* and search for the tool's name.
:::

## Every key the add-on registers

Generated from Blender's add-on keyconfig for this version:

:::generated keymap

## Why these keys

Blender 5.3's default keymap leaves [[Alt+Space]] free in the 3D View, Window and Screen keymaps ([[Space]] plays, [[Shift+Space]] is the toolbar, [[Ctrl+Space]] and [[Ctrl+Alt+Space]] maximize the area). [[Shift+/]] is free in the 3D View ([[/]] is Local View). [[F1]] opens the manual for the button under the mouse; over the viewport there's no button, and the 3D View keymap is asked before the Window keymap — so [[F1]] over the viewport shows the sheet and [[F1]] over a button still opens Blender's manual.

## Maya-style keys

:::tool modpro.maya_keys
:::

*Display › Maya Keys* (or search “maya” in the palette) switches on, in one click:

- [[Q]] / [[W]] / [[E]] / [[R]]: Select / Move / Rotate / Scale tools (Object and Edit Mode)
- [[1]] / [[2]] / [[3]]: smooth preview cage / cage + smooth / smooth
- [[Alt+LMB]] / [[Alt+MMB]] / [[Alt+RMB]]: orbit / pan / zoom
- [[F]] / [[A]]: frame selected / frame all
- [[B]]: soft selection (tap on/off, hold and drag for the radius)

Because [[E]] becomes Rotate, Mako's extrude step moves to [[Ctrl+E]]. Click **Maya Keys** again to put your previous keys back — it remembers them across restarts. The **Retopo** [profile](workflow.html#workspace-profiles) turns Maya-style keys on for you.

:::note
Maya® is a trademark of Autodesk, Inc. Mako Mesh is not affiliated with Autodesk; “Maya-style” only names a familiar key layout.
:::

## Keys inside tools

| Tool | Keys |
|---|---|
| [Quad Draw](retopo.html#tool-quad_draw) | Click dot · Shift+click quad · Shift+drag relax · Ctrl+click loop · Tab+drag strip · X symmetry · F patch · C contours · R R relax all · P plane / Live · RMB options |
| [Draw Cutter](cuts.html#tool-draw_cutter) | B C P L / Tab shape · M or 1–6 mode · Shift square · Ctrl grid · T through · Wheel bevel · X Y Z mirror · A array |
| [Face Grid](finish.html#tool-face_grid) | Tab what to draw · P polygon · X solid / hole · Wheel cells · Shift+Wheel turn · R round · ↑ ↓ how many · S symmetry · C corner · I in / out · T through · N own part · K save as stencil |
| [Stencils](finish.html#tool-stencil_library) | Click place · Tab pictures · A / D shape · W / X family · I invert · M sunk / raised / hole · F edge · hold S depth · hold B edge size · R around · V mirror · Q / E turn |
| [Panel Line](cuts.html#tool-panel_line_draw) | Click points · drag moves one · RMB / X takes one out · C close · G seam · P shape · H hatch · R rivets · + / − width · Ctrl+Wheel corners |
| [Round Cut](cuts.html#tool-round_cut) | Drag radius · Wheel smoothness · Shift fine |
| [Radial Array](finish.html#tool-radial_around) | Wheel copies · click the object in the middle · Esc |
| [Variable Bevel](finish.html#tool-variable_bevel) | Drag width · Wheel segments · E over an edge: its own width |
| [Smart Inset](smart-inset.html) | B / I region ↔ individual · O outset · E even · R corners · K keep shape · C overlap mode · Ctrl depth · Shift precise · type a value |
| [Instant Cut](cuts.html#tool-instant_cut) | R / C / F or Tab shape · Ctrl square / round · Esc |
| [Draw Shape](create.html#tool-draw_shape-poly-solid-mesh) | P R C N E S D G A L H F T shape · O curve / solid · X cut · M mirror · Ctrl grid · Shift 15° |
| [Edge Cutter](cuts.html#tool-edge_cutter) | Drag width · Wheel segments · C round / chamfer · Tab what to cut · Shift fine |
| [Multi-Cut](edit-mode.html#tool-multicut) | Click edges · Ctrl+click loop · Shift 10% steps · MMB drag slide · Enter / Space / RMB finish |
| [To Fillet](finish.html#tool-to_fillet) | Wheel segments · mouse profile · click / Enter done · Esc |
| [Modal Seam](edit-mode.html#tool-modal_seam) | S seam · H sharp · C crease · B bevel weight · 1–4 / Tab mode · Shift+click clear |
| Bend Face | Drag angle · Ctrl 15° · Shift fine |
| Resample | Wheel or + / − segments · Enter · Esc |
| Quick Loops | Wheel count · drag spread · click apply |
| Attach | Click place · Wheel turn (Ctrl: 5° steps) · Shift+click keep placing · Esc |
| Place on Surface | Wheel size · Ctrl+Wheel spin · click stamp · Shift+click a row · Esc |
| Dynamic Duplicate | Drag place · Wheel count · Ctrl+Wheel linear / radial · click done · Esc |
| Target Weld | Click a vertex then the target (or drag onto it) · RMB / Esc done |
| Decal | Click a face · Wheel size · Ctrl+Wheel spin · RMB / Esc done |
| Balloons | H hide / show (option) · drag the title to move · double-click the title to dock |
