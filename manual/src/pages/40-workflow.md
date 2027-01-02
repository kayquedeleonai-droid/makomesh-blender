---
title: Palette, Shortcuts, Profiles & Favorites
slug: workflow
group: Workflow
cat: workflow
summary: Find any tool without hunting through tabs. The command palette, the shortcut sheet, favorites on 1–8 and favorite sets, workspace profiles you can share, the Smart Menu, the pie and the ring menus.
---

## Command palette

:::tool modpro.palette key="Alt+Space"
Type part of a name (“bev”), initials (“qd” = Quad Draw), a word from the description (“boolean”), a purpose (“hole”, “round edge”, “clean boolean”) or a group (“retopo”). With nothing typed it lists your recent tools first, then your favorites, then everything by group.

| Keys | |
|---|---|
| [[↑]] [[↓]] / [[Tab]] / [[Wheel]] | Move |
| [[Enter]] / [[LMB]] | Run |
| [[Ctrl+1]]–[[Ctrl+8]] | Make the highlighted tool favorite N (takes the slot, or moves it there) |
| [[Ctrl+Backspace]] | Delete a word |
| [[Esc]] / [[RMB]] / click outside | Close |

The header's **Search** button opens it too. [[Ctrl+Shift+Space]] opens the classic search popup instead. {op=modpro.tool_search key="Ctrl+Shift+Space"}
:::

![The command palette searching “bev”.](img/ui/palette_bev.png "The palette: type “bev”, every bevel tool with its group; the footer shows the tool's description and the keys.")

## Shortcut sheet

:::tool modpro.shortcut_sheet key="?"
Hold [[?]] (that's [[Shift+/]]) or [[F1]] over a 3D view: every Mako key for your current settings. Keys that work in your mode are bright, keys for another mode are dim, and keys that are turned off show as plain text with where to turn them on. Tap instead of holding to pin the sheet. {op=modpro.shortcut_sheet key="F1"}

[[F1]] over a button still opens Blender's manual for that button — over the viewport there's no button, so the sheet opens.
:::

![The shortcut sheet in Object Mode.](img/ui/sheet_object.png "The shortcut sheet: bright = works now, dim = other mode, plain = off.")

## Favorites 1–8

The favorites row has **8 fixed slots**, numbered 1–8. Drag any tile onto a slot (or press [[Ctrl+1]]–[[Ctrl+8]] on a tool in the palette to put it exactly in that slot). Keys [[1]]–[[8]] run them over any 3D view.

- In Edit Mode, [[1]] [[2]] [[3]] stay vertex / edge / face; [[4]]–[[8]] run favorites. **Favorites take 1/2/3 in Edit Mode** changes that.
- Empty slots keep Blender's meaning for their key.
- **Favorite keys** in [Preferences](preferences.html): *1–8 in the 3D view* (default), *Alt+1–8*, or *Only over the panel*.
- Drag a favorite to another slot to move it. [[Ctrl+LMB]], its ×, right-click or dragging it off the row removes it.
- A slot keeps its number: removing a favorite leaves the slot empty, and no other key moves.
- A favorite whose tool isn't in this version (an old set, a file from a newer Mako) stays in its slot as a **ghost**: dim, it does nothing, and its key stays put. Right-click it to clear the slot.

## Favorite sets

Hover the favorites row: a small pill shows the active set's name. Click it for the **Favorite sets** drawer.

![The Favorite sets drawer.](img/panel/drawer_favsets.png "Favorite sets: your sets with their tools' icons, Update, Save as new, Import, Export and Undo load."){.narrow}

| Do this | How |
|---|---|
| Switch to a set | Click it: its 8 tools go on 1–8 |
| Keep your changes in the set | **Update** saves 1–8 into the active set |
| Make a new set | **Save as new…** saves 1–8 under a name |
| Share sets | **Export…** writes your sets to a `.json`; **Import…** reads one (a name you already have gets “(2)”) |
| Go back | **Undo load** brings back the favorites you had before the last load |
| Rename, delete | Right-click a set |
| A set for Edit Mode | Right-click a set › **Edit Mode**: it loads by itself when you enter Edit Mode, and your previous favorites come back when you leave it (changes you make meanwhile are kept) |

**Hard-surface** and **Retopo** come built in. Sets are kept in Mako's settings file, so they survive updates.

## Workspace profiles

One click sets your favorite set, tab order, panel tone and Darkness, dock side and Maya-style keys for a kind of work. A profile points to a [favorite set](#favorite-sets) by name (it doesn't keep its own copy of the 8), so updating the set updates every profile that uses it. Open profiles from *Display › Profiles*, the About card, or the palette (“profile”).

| Profile | Favorite set | Look |
|---|---|---|
| **Hard-surface** | **Hard-surface**: Smart Inset, Variable Bevel, Instant Cut, Multi-Cut, Panel Line, Support Loops, Weld, Check Mesh | Black, docked right |
| **Retopo** | **Retopo**: Quad Draw, Relax, Smart Retopo, Make Live, Stick, Auto Symmetry, Topo Guide, Check Mesh | Graphite, docked left, Maya-style keys on |

**Save Current as Profile** makes your own (your current 1–8 become a set if they aren't one yet). **Export Profiles** / **Import Profiles** share a `.json` with your team: unknown values in a file are ignored, and tools your version doesn't have are skipped and reported.

:::tools
modpro.profile_save
modpro.profile_export
modpro.profile_import
modpro.profile_delete
:::

## Pie menu and ring menus

| Keys | |
|---|---|
| [[Alt+Shift+A]] | Mako pie menu {op=wm.call_menu_pie key="Alt+Shift+A"} |
| [[RMB]] | Ring menu: modes (Object, Edit, Sculpt…) — on by default; the ring has a **Blender Menu** item for Blender's own context menu {op=modpro.marking_menu key="RMB"} |
| [[Alt+RMB]] | Ring menu: tools (or [[Shift+RMB]], see **Tool Ring Key** in Preferences) {op=modpro.marking_menu key="Alt+RMB"} |

**Next step, from the selection.** In Edit Mode the ring shows a short row of the tools you'd use next, under the eight items:

| Selection | Row |
|---|---|
| Faces | Extrude · Inset · Hole (Bridge for two separate regions) |
| A hole's border | Grid Fill (even edge count) · Fill · Extrude |
| Two border loops | Bridge · Fill · Extrude |
| Edges | Bevel · Extrude · Subdivide |
| One vertex | Vertex Bevel · Extrude |
| Two or more vertices | Merge at Center · Connect · Vertex Bevel |

Only tools that can run on that selection show; Extrude, Inset and Bevel open the same drag as E, I and Ctrl+B and become History steps.

Turn the ring menus off with **Maya-Style Right-Click Menu** in [Preferences](preferences.html).

## Smart Menu

[[Shift+Q]] over the 3D view opens the **Smart Menu**: its first items follow the selection, the rest stays in place. It is also a tile in *Display › View*. See [Smart Menu](more-modules.html#tool-smart_menu).

## Tour, What's new and About

- **Tour**: the cards from the first run, one for each part of the panel and each tab. **What's new**: after an update, one card lists the top changes.
- Click the **MAKO Mesh** wordmark in the panel header for the **About** card: **What's New**, **Shortcut Sheet**, **Take the Tour**, **Profiles**, **Check for Updates**, **Report a Bug** and **Send Feedback**.

![The About card.](img/panel/about_card.png "Click the wordmark: the About card."){.narrow}
