---
title: Palette, Shortcuts, Profiles & Favorites
slug: workflow
group: Workflow
cat: workflow
summary: Find any tool without hunting through tabs. The command palette, the shortcut sheet, favorites on 1–8, workspace profiles you can share, the pie and the ring menus.
---

## Command palette

:::tool modpro.palette key="Alt+Space"
Type part of a name (“bev”), initials (“qd” = Quad Draw), a word from the description (“boolean”) or a group (“sheet”). With nothing typed it lists your recent tools first, then your favorites, then everything by group.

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

Drag any tile onto the favorites row (or press [[Ctrl+1]]–[[Ctrl+8]] on a tool in the palette). Keys [[1]]–[[8]] run them over any 3D view.

- In Edit Mode, [[1]] [[2]] [[3]] stay vertex / edge / face; [[4]]–[[8]] run favorites. **Favorites take 1/2/3 in Edit Mode** changes that.
- Empty slots keep Blender's meaning for their key.
- **Favorite keys** in [Preferences](preferences.html): *1–8 in the 3D view* (default), *Alt+1–8*, or *Only over the panel*.
- Drag a favorite to reorder it. [[Ctrl+LMB]], its ×, right-click or dragging it off the row removes it.
- **Save Favorites** / **Load Favorites** write them to a file, to use on another computer or keep sets.

## Workspace profiles

One click sets your favorites, tab order, panel tone and Darkness, dock side and Maya-style keys for a kind of work. Open them from *More › Display › Profiles*, the About card, or the palette (“profile”).

| Profile | Favorites | Look |
|---|---|---|
| **Hard-surface** | Smart Inset, Variable Bevel, Instant Cut, Multi-Cut, Panel Line, Support Loops, Weld, Check Mesh | Black, docked right |
| **Retopo** | Quad Draw, Relax on Surface, Smart Retopo, Make Live, Stick to Surface, Symmetrize, Compare with Design, Check Mesh | Graphite, docked left, Maya-style keys on |
| **Sheet** | Add Sheet, Edit Sheet, Sheet Real Length, Sheet Scale, Quad Draw, Cube, Ruler, Symmetrize | Abyss, darker, docked right |

**Save Current as Profile** makes your own. **Export Profiles** / **Import Profiles** share a `.json` with your team: unknown values in a file are ignored, and tools your version doesn't have are skipped and reported.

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
| [[Shift+RMB]] | Ring menu: tools (or [[Alt+RMB]], see *Tools with* in Preferences) {op=modpro.marking_menu key="Shift+RMB"} |

Turn the ring menus off with **Maya-style right-click menu** in [Preferences](preferences.html).

:::planned id=smart_menu title="Smart Menu"
A context-aware menu that offers the next likely tool for what's selected. This section is filled in when the feature ships.
:::

## Tour, What's new and About

- **Tour**: the four cards from the first run. **What's new**: after an update, one card lists the top changes.
- Click the **MAKO** wordmark in the panel header for the **About** card: What's new, Shortcut Sheet, Tour, Profiles, Check for Updates, Report a Bug.

![The About card.](img/panel/about_card.png "Click the wordmark: the About card."){.narrow}
