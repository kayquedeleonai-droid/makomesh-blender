---
title: Getting Started
slug: getting-started
group: Start
cat: brand
summary: Install Mako Mesh, take the tour and learn the panel's anatomy. Five minutes, then you're modeling.
---

## Requirements

- **Blender 4.5 LTS or later** (the add-on is a Blender extension; Blender 4.2–4.4 users can keep Mako Mesh 0.71). This manual was checked against **Blender 5.3.1**.
- Windows, macOS or Linux — anything Blender runs on. Mako draws its panel with Blender's own GPU module.
- *Optional:* **Allow Online Access** (*Edit › Preferences › System › Network*) if you want Mako to tell you about updates.

## Install

1. Download the Mako Mesh `.zip` from your Superhive library. **Don't unzip it.**
2. In Blender: *Edit › Preferences › Get Extensions*, open the **⌄** menu in the top-right corner and pick **Install from Disk…** Choose the zip.
3. Close Preferences. The Mako panel appears in the 3D view, and a short tour opens once.

:::tip title="Drag and drop works too"
In Blender 4.5 and later you can drop the zip straight onto Blender's window to install it.
:::

To update later, install the newer zip the same way: your favorites, favorite sets, profiles, theme and preferences are kept. If online access is on, Mako checks for a newer version when Blender starts and shows an **Update** button in the panel header; after an update, a card lists what's new.

Updates install **with Blender open, no restart**: a Mako tool that is still running is closed cleanly, the panel reloads with the new version and stays clickable, and your settings are backed up first.

:::note title="Why the package says “modpro”"
Blender lists the extension as **Mako Mesh**. Inside the zip, the add-on's folder and its settings keep the id `modpro`, so files and preferences from earlier versions keep working. You never need to type it.
:::

## The tour

The first time Mako starts, a short tour walks through the panel: a welcome card, the header, the Pivot card, favorites and favorite sets, then one card for each tab, the History, Search and Help. [[Enter]] or [[→]] goes on, [[←]] goes back, [[Esc]] skips it, and a click on a dot jumps to that card.

Open it again any time with **Take the Tour**: in *Display › Help*, in the command palette ([[Alt+Space]], type “tour”) or in the About card (click the **MAKO Mesh** wordmark).

## Panel anatomy

The **Mako panel** is a compact card drawn inside every 3D view (it is not Blender's N sidebar). It docks to the right edge by default; drag its header to float it or dock it left.

<div class="anatomy"><div class="an-img"><img src="img/panel/panel_black.png" alt="The Mako panel, Black tone"><span class="pin" style="left:4%;top:8%">1</span><span class="pin" style="left:4%;top:22%">2</span><span class="pin" style="left:4%;top:36.5%">3</span><span class="pin" style="left:4%;top:51%">4</span><span class="pin" style="left:4%;top:74%">5</span><span class="pin" style="left:4%;top:92%">6</span></div><ol class="an-legend"><li><span class='pin'>1</span><div><b>Header</b><span>MAKO Mesh wordmark (click: About), Search, Update, Settings, Dock / Float, Collapse.</span></div></li><li><span class='pin'>2</span><div><b>Pivot card</b><span>Pivot (origin, 3D cursor), Mirror X Y Z, Apply L R S; View, Snap, Flatten (Edit Mode), Gizmo, Align. A corner wedge = more options.</span></div></li><li><span class='pin'>3</span><div><b>Favorites</b><span>Eight fixed slots: drag any tool here, keys 1–8 run them. Hover the row for your favorite sets.</span></div></li><li><span class='pin'>4</span><div><b>Tabs</b><span>Create · Edit · Hard S · Cuts · Curves · Retopo, then Measure · Scatter · Deform · Display · Library · Align.</span></div></li><li><span class='pin'>5</span><div><b>Tool grid</b><span>Two rows of tiles; “+N More” shows every family of the tab. A dimmed tile needs a selection or another mode. Hover a tile: the tip line says what it does and its key.</span></div></li><li><span class='pin'>6</span><div><b>History bar</b><span>The steps of the active part. Click it to open the History card.</span></div></li></ol></div>

:::note title="About the pictures"
Some pictures of the panel in this manual show an earlier order of the tabs. The names and the order in the text are the ones of this version.
:::

### Show, hide, dock

| Do this | How |
|---|---|
| Show / hide the panel | [[Ctrl+Alt+Shift+Space]] over the 3D view {op=modpro.panel_toggle key="Ctrl+Alt+Shift+Space"} |
| Tuck it away in one viewport | **Collapse** (») in the header: a small tab stays on the edge; click it to bring the panel back |
| Keep only the header and the Pivot card | Click the fin logo left of the **MAKO Mesh** wordmark; click it again to bring the tools back |
| Dock or float | Drag the header: near the left or right edge it docks, at the height you drop it (a blue preview shows where); anywhere else it floats. The **Dock** / **Float** button switches between docked (top right) and floating. |
| Darker or lighter | [[Ctrl+Wheel]] over the panel, or **Panel Tone** (Black, Graphite, Abyss) and **Darkness** in Blender's sidebar ([[N]]) › *Mako › Display* |
| Pull a tab out | Drag a tab out of the panel: it becomes a floating window. Rest it on a viewport edge to make an edge bar of icons; drop it back on the panel to put it back. **Reset Layout** (*Display* tab) puts everything back. |

With the view split into several viewports, each one keeps its own dock side, fold state and open tab.

:::tip title="N is still Blender's sidebar"
By default [[N]] opens Blender's own sidebar. If you prefer [[N]] to show and hide the Mako panel, turn on **N key shows / hides the Mako panel** in [Preferences](preferences.html).
:::

### Three tones

The panel comes in three neutral tones. Text and category colors never change, only the greys.

<div class="row2" markdown="1">

![Graphite tone.](img/panel/panel_graphite.png "Graphite"){.narrow}

![Abyss tone.](img/panel/panel_abyss.png "Abyss"){.narrow}

</div>

### How the panel talks to you

- **Hover any tile**: the tip line under the grid shows its name, what it does and its key. With **Animated tooltips** on, many tiles also play a short animation.
- **Dimmed tile**: it can't run right now — it needs a selection, Edit Mode, or a second part. Hover it to see why.
- **Blue** always means *selected* or *primary* (the active tab underline, a toggle that is on, the picked History step). A **category color** only tells you which family a tool belongs to. **Amber and red** are only for warnings and destructive buttons.
- **A small corner wedge** on a Pivot button means it has options: click the wedge (or right-click the button) to open its drawer.

![The tip line naming the hovered tool.](img/panel/tip_drawcutter.png "Hover a tile: name · what it does · key. Here, Draw Cutter in the Cuts tab.")

## Your first five minutes

1. Press [[Alt+Space]] over the viewport and type what you want — “bevel”, “quad”, “hole”. [[Enter]] runs it.
2. Hold [[?]] (that's [[Shift+/]]) or [[F1]] over the viewport: every Mako key, with the ones for your current mode highlighted. Tap it to pin the sheet.
3. **Create › Cube**. Type a size in the balloon next to the part, then press ✓ or click away.
4. [[Tab]] into Edit Mode, select the top face, press [[E]] and drag: that extrude is now a **History step**. Press [[I]] for a Smart Inset step, [[Ctrl+B]] for a bevel step.
5. Open the **History** bar at the bottom of the panel, click the first Extrude and drag its Distance: everything after it rebuilds. That's the whole idea. Read [History](history.html) next.

:::tip title="A practice file"
The Superhive download includes a demo scene (`Mako-Mesh-Demo.blend`) with a half-modeled prop to practice on.
:::
