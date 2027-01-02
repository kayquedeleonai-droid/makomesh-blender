---
title: Display, Library & Extra Modules
slug: more-modules
group: Reference
cat: display
summary: The Display tab (help, viewport look, studio light, Blender themes), the Library tab (materials and your kits) and the optional extra modules — Sculpt, Simulation, Rig and Nature.
---

## Display

The **Display** tab (second row of tabs) holds help, the viewport look and the panel's own resets: **Help**, **View**, **Timelapse**, **Studio light**, **Blender theme** and **Panel**.

![The Display tab.](img/panel/tab_visual_all.png "Display, expanded."){.narrow}

:::tool modpro.tour
**Take the Tour** opens the first-run cards again: one for each part of the panel and each tab. After an update, one card shows what's new by itself.
:::

:::tool modpro.look_cycle
:::

:::tool modpro.subd_preview
:::

:::tool modpro.smart_menu key="Shift+Q"
Press [[Shift+Q]] over the 3D view (or click **Smart Menu**): the first items follow what's selected — the likely next tool for a face, an edge loop or a part — and the rest of the menu stays in the same place every time, so your hand learns it.
:::

:::tool modpro.timelapse_record
Records how a part is made. While it is on, Mako takes one picture after each action, when you pause for a moment: it does not film the screen, and your view and your file are not touched. A red **REC** in the corner counts the pictures. Click again to stop. Record again in the same file later and it goes on where it was.

What you undo leaves the video too. In the Rendered view it waits, so that your render is not interrupted.
:::

:::tool modpro.timelapse_video
Makes an MP4 next to your .blend (or in your home folder while the file is not saved). Choose how many pictures per second, whether the **tool names** are written in the corner, and whether it ends with the finished part turning **once around**. It is made in the background, and the corner of the view says how far it is.
:::

:::tool modpro.timelapse_settings
**Turntable** is a camera of its own that turns slowly around the part and always shows all of it; **My View** takes the pictures from where you look. **Size** is 720p or 1080p. Here you also see how long a picture takes on your computer and how much space the pictures use, and you can delete them once the video is done.
:::

:::tool modpro.mako_theme theme=MONO title="Blender Theme"
Dark, monochrome themes for Blender's whole interface — **Mako Mono**, **Midnight** (near-black, with a soft radial glow in the middle of the 3D view), **Obsidian**, **Graphite**, **Smoke**, **Steel**, **Ink** — and **Blender** to go back to Blender's own theme. The panel follows the theme.
:::

**Profiles** opens the [workspace profiles](workflow.html#workspace-profiles); **Maya Keys** turns on the [Maya-style keys](keymaps.html#maya-style-keys). **Reset Layout** puts the panel back as it came (docked right, sections in order, none floating or on an edge); **Reset Order** restores the tab order.

:::tools section=visual

## Library

The **Library** tab uses the same two-row tile grid as every other tab, in two families: **Materials** and **My Kits**. Bolts, nuts and the other parts live in [Create › Parts](create.html#tool-lib_part).

![The Library tab.](img/panel/tab_biblioteca.png "Library: material families, Wear & Dirt, Place, Save as Kit and your kits."){.narrow}

### Materials

**Simple**, **Plastic**, **Metal** and **Glass** each open the Materials drawer on that family: small swatches, with a larger preview while you hover one. Click a swatch to paint the selected parts ([[Ctrl]]+click adds it as a new material slot; in Edit Mode it paints the selected faces). A family tile shows the material of the active part when it is one of the Library's, and how many parts use it. The tiles are grey until a part that can take a material is selected.

**Wear & Dirt** opens the drawer's **Edge wear** and **Dirt in corners** sliders for the active part's Library material (they show in Cycles renders; glass has none).

![The Materials drawer on Metal.](img/panel/drawer_lib_metal.png "Metal: the swatches, a larger preview on hover."){.narrow}

### My Kits

- **Place** puts the active part on any surface under the mouse, standing on its normal — see [Place](#tool-place_parts).
- **Save as Kit** stores the selected parts in your own library — outside this file, available in every project. Your kits follow as tiles with a thumbnail (**+N** when there are more than fit); click one to add it at the 3D cursor.
- Right-click a kit: **Rename**, **Delete** or open the kits **Folder**.

:::tool modpro.place_parts
:::

:::tools
modpro.lib_material
modpro.kit_save
modpro.kit_add
modpro.kit_rename
modpro.kit_remove
modpro.kit_folder
:::

## Extra modules

Sculpt, Simulation, Rig and Nature are **hidden by default**. Turn on **Extra Modules** in [Preferences](preferences.html): a **More** tab then appears at the end of the first row of tabs with these sections. They stay installed either way.

### Sculpt

:::tools section=sculpt

### Simulation

:::tools section=sim

### Rig

:::tools section=rig

### Nature

:::tools section=natureza
