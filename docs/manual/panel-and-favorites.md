# Panel & favorites

The **Mako panel** is a compact card drawn inside every 3D view (it is not Blender's N sidebar). Top to bottom:

1. **Header**: the fin logo, *Search*, *Update*, *Settings*, *Dock* and *Collapse*.
2. **Pivot**: origin, cursor, mirror, apply, view, flatten, gizmo, align (see [Pivot](pivot.md)).
3. **Favorites 1–8**.
4. **Six tool tabs**: Create, Curves, Deform, Cuts, Measure, Retopo, plus **More** (Edit, Finish, Origin, Display, Library and the extra modules).
5. **Tool grid**: 12 tools at a time, the rest behind "+N". A one-line tip names the tool under the mouse.
6. **History bar**: the steps of the selected part (opens into the full card, see [History](history.md)).

## Shortcuts

| Keys | What it does |
|---|---|
| **Alt+Space** | Command palette (search and run any tool) |
| **1–8** | Run favorite 1–8 over any 3D view (Edit Mode: 1/2/3 stay vertex/edge/face) |
| **Ctrl+1–8** (in the palette) | Make the highlighted tool favorite N |
| **? / F1** (hold) | Shortcut sheet; a quick tap pins it |
| **Ctrl+Shift+Space** | Classic search popup |
| **Ctrl+Shift+Alt+Space** | Show / hide the Mako panel |
| **N** (over a viewport) | Hide the panel in that viewport only |
| **Ctrl+Wheel** (over the panel) | Darker / lighter panel |
| **Shift+Alt+A** | Mako pie menu |
| **RMB** / **Shift+RMB** | Marking menu: modes / tools |

## How to…

**Dock or float the panel.** Drag the header: drop it near the left or right edge to dock (a cyan bar shows where), anywhere else to float. The *Dock* button switches between docked and floating. With the view split into several viewports, each viewport keeps its own dock side, fold state and open sections.

**Pull a section out.** Drag a tab or section title out of the panel: it becomes a floating window. Drop it on a viewport edge (rest there a third of a second) to make an edge bar of icon tiles. Drop it back on the panel to put it back. *Display › Reset Layout* puts everything back.

**Make the panel darker.** *Display › Panel tone*: Black (default), Graphite or Abyss, then the *Darkness* slider — or Ctrl+Wheel over the panel. Text and category colors never change, only the neutrals.

**Favorites.** Drag any tile onto the row, or press **Ctrl+1–8** on a tool in the palette. Drag to reorder; Ctrl+click, the ×, RMB or dragging off removes one. *Save… / Load…* writes them to a file. *Preferences › Mako › Favorite keys*: 1–8 in the 3D view (default), Alt+1–8, or only over the panel.

## Command palette (Alt+Space)

A search box laid over the viewport. Type part of a name ("bev"), initials ("qd" = Quad Draw), a word from the description ("boolean" finds Instant Cut) or a group ("sheet"). With nothing typed, it lists your recent tools first, then your favorites, then everything by group.

| Keys | |
|---|---|
| **↑ ↓ / Tab / Wheel** | Move |
| **Enter / LMB** | Run |
| **Ctrl+1–8** | Make it favorite N (takes the slot, or moves it there) |
| **Ctrl+Backspace** | Delete a word |
| **Esc / RMB / click outside** | Close |

## Workspace profiles

One click sets favorites, tab order, panel tone and Darkness, dock side and Maya keys for a kind of work. Built in: **Hard-surface**, **Retopo** (Quad Draw first, Graphite, docked left, Maya keys on) and **Sheet** (sheet tools first, Abyss, darker). *Save Current as…* makes your own; *Export… / Import…* share a `.json` with your team (unknown values in a file are ignored; tools a version doesn't have are skipped and reported). Open the menu from *Display › Profiles* or the palette ("profile").

## Tour and What's new

After installing, four cards explain the panel, favorites & keys, Quad Draw and the Sheet Rig, once. After an update, one card lists the top lines of what changed. Both reopen from the palette: "Mako Tour".
