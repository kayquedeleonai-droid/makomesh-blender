# Keymaps

Hold **?** (Shift+/) or **F1** over a 3D view for the shortcut sheet; it highlights the keys that work in your current mode, dims the others, and shows keys that are turned off as plain text with where to turn them on. Change any Mako key in *Preferences › Mako › Keys* (click the key, press the new one; the X turns it off).

## Global (3D view)

| Keys | What it does |
|---|---|
| **Alt+Space** | Command palette |
| **? / F1** | Shortcut sheet (hold; tap to pin) |
| **1–8** | Favorites (see *Favorite keys*: 1–8 / Alt+1–8 / over the panel only) |
| **Ctrl+Shift+Space** | Classic search popup |
| **Ctrl+Shift+Alt+Space** | Show / hide the panel |
| **Shift+Alt+A** | Pie menu |
| **RMB** / **Shift+RMB** | Marking menu: modes / tools (option; modifier can be Alt) |
| **'** · **Shift+'** · **Ctrl+'** | Sheet: hide here · depth · editor |
| **E · I · Ctrl+B** (Edit Mode) | Extrude · Smart Inset · Bevel as History steps |
| **Alt+1 / 2 / 3** | Smooth preview: off / cage / smooth (1/2/3 with Maya keys) |
| **PgUp / PgDn** | Smooth preview levels |
| **Y** | Re-enter the last drawing tool (with Maya navigation) |
| **H** | Hide / show balloons (option) |

## Why these keys

Blender 5.3's default keymap leaves **Alt+Space** free in the 3D View, Window and Screen keymaps (Space plays, Shift+Space is the toolbar, Ctrl+Space and Ctrl+Alt+Space maximize the area). **Shift+/** is free in the 3D View (/ is Local View, Alt+/ removes from it). **F1** opens the manual for the button under the mouse; over the viewport there's no button, and the 3D View keymap is asked before the Window keymap — so F1 over the viewport shows the sheet and F1 over a button still opens the manual.

## Maya keys

*Measure › Maya Keys* (or *Preferences › Mako › Keys › Use Maya-style Keys*) switches on, in one click:

- **Q / W / E / R**: Select / Move / Rotate / Scale tools
- **1 / 2 / 3**: smooth preview off / cage / smooth
- **Alt+LMB / MMB / RMB**: orbit / pan / zoom
- **F / A**: frame selected / frame all

Click again to put your previous keys back (it survives restarts). The *Retopo* profile turns them on for you.

## Keys inside tools

| Tool | Keys |
|---|---|
| Quad Draw | see [Retopo & Quad Draw](retopo-and-quad-draw.md) |
| Smart Inset | Wheel/B region ↔ individual · Alt outset · E even · C collapse/clamp · Ctrl depth · Shift precise |
| Instant Cut | R / C / F or Tab shape · Ctrl square/round · Esc |
| Draw Shape | P R C N E S D G A L H F T shape · O curve/solid · X cut · M mirror · Ctrl grid · Shift 15° |
| Edge Cutter | drag width · Wheel segments · C round/chamfer · Tab what to cut · Shift fine |
| Modal Seam | S seam · H sharp · C crease · B bevel weight · 1–4 / Tab mode · Shift+click clear |
| Bend Face | drag angle · Ctrl 15° · Shift fine |
| Resample | Wheel or + / − segments · Enter · Esc |
| Quick Loops | Wheel count · drag spread · click apply |
| Slide Merge | drag a vertex onto another |
| Attach | click place · Wheel turn · Shift+click keep placing · Esc |
| Multi-Cut | click edges · Ctrl+click loop · Shift steps |
| Sheet editor | Tab view · F flip · X remove · Wheel zoom · MMB pan · Enter · Esc |
| Balloons | H hide/show · drag title to move · double-click title to dock |
