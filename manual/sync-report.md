# Manual sync report — Mako Mesh 0.79.1

Checked on 2026-12-28 against the add-on in `/home/claude/modpro` (manifest **0.79.1**, Blender 5.3.1 as `bpy`),
after the 0.72–0.79.1 changes. The manual is now built from `manual/src/pages/*.md` by `python3 manual/src/build.py`
and checked by `tests/test_manual_sync.py` (release gate) and `manual/src/tools/manual_sync.py` (detailed report).

**Result: the manual matches the panel — test_manual_sync: 0 BAD · manual_sync: RESULT CLEAN.**

## 1. Removed from the panel, but documented (all removed from the manual)

| Tool / place | Where the manual had it | Now |
|---|---|---|
| Model Sheet / Sheet Rig (`modpro.sheet_*`: Add Sheet, Edit Sheet, Sheet Scale, Show Sheet, Sheet to Scale, Follow Sheet, Bake Scale, split editor) | whole page `21-sheet-rig.md` / `sheet-rig.html`; nav; index table and intro; tour card list; Retopo route table; Measure image caption and note; keymaps table + "Sheet editor" row; preferences note; palette example "sheet"; demo-scene tip | page deleted; `sheet-rig.html` is a redirect stub to `index.html` (noindex); every mention and link removed; sheet images removed from `img/models/` |
| The `'` / `Shift+'` / `Ctrl+'` sheet keys | keymaps, preferences | removed |
| "Sheet" workspace profile | workflow › profiles table | removed (built-in profiles: Hard-surface, Retopo) |
| Photo References (`ref_add`, "Add Photos", "Convert References to Sheet") | Sheet Rig page | gone with the page |
| Suzanne / Monkey | Create › Primitives card | removed |
| The **More** tab drawer (`More › Finish/Edit/Origin/Display/Library`) | 14 places on 9 pages | replaced by the tab names (two rows of tabs). "More" now only names the extra-modules tab (when Extra Modules is on) and Snap's "More ›" |
| "six tabs and More" | index, anatomy, image captions | two rows of tabs |
| Library › Parts (Add Part in the Library) | Display/Library page | parts documented in Create › Parts |
| Quick Bridge / "Bridge tile under New tools" | Edit Mode › Bridge card | one Bridge card (a History step) |
| Hardware family name "Primitives & hardware", "Shapes" family | Create | Primitives / Parts / Draw a shape / Splines / SDF Blend / Extras |
| "Download as PDF" link to `Mako-Mesh-Manual-0.79.x.pdf` (never existed) and the old `Mako-Mesh-Manual-0.71.0.pdf` (documented the Sheet Rig) | footer of every page | link replaced by `print.html`; old PDF moved out of the site to `/home/claude/work/manual-old-pdf/` (not regenerated) |
| `docs/manual/*.md` (an older, separate Markdown manual with Sheet Rig, ', More…) and `docs/videos/02-sheet-rig.md` | repo `docs/` | removed (kept in git history); `docs/manual/README.md` points to `manual/` |
| README: Sheet Rig highlight, `'` key row, Sheet Rig video, demo scene with model sheet, "PDF on each release", source path `docs/manual/src/` | `README.md` | fixed |
| Blender 4.2+ | getting started, every page header | Blender 4.5 LTS+ (from the manifest) |

## 2. In the panel, but not (or wrongly) documented (all added)

| Feature | Page |
|---|---|
| Two rows of tabs: Create · Curves · Cuts · Finish · Retopo · Measure / Origin · Edit · Deform · Display · Library | index, getting started (anatomy), every tab page |
| **MAKO Mesh** wordmark, About card buttons (What's New … Send Feedback), fin logo = keep only header + Pivot | getting started, workflow |
| **Snap** split button in the Pivot card (magnet / targets, Base, Align Rotation, Backface Culling, More ›, Shift+Tab, Alt+click cycle, amber while Live) | measure-pivot (+ screenshot) |
| Favorites: **8 fixed slots**, ghosts, Ctrl+1–8 into an exact slot | workflow |
| **Favorite sets** drawer: Update, Save as new…, Import…, Export…, Undo load, right-click rename / delete / Edit Mode tag | workflow (+ screenshot) |
| Profiles point to a favorite set; built-in sets' contents | workflow |
| Library in tiles: Simple / Plastic / Metal / Glass drawers, Wear & Dirt (Edge wear, Dirt in corners), Place, Save as Kit, kits with Rename / Delete / Folder | Display, Library & Extra Modules (+ screenshots) |
| **Create › Parts** (Bolt, Nut, Rivet, Vent, Slot, Spring) with M3–M16, Hex / Round head, Shaft | create (+ screenshot) |
| Extras family (+N Show / Hide) | create, curves, finish |
| **Repeat Cut** (Alt+Shift+R), Draw Cutter **Intersect** / **Make** modes (1–6), point snapping, W = % of wall | cuts ("Coming soon" sections replaced) |
| **Blend Union**, Clean up family, Apply Cuts refusing an empty result, self-overlapping cutters | cuts |
| **Bevel Width**, **Strip Width**, **Quick Finish**, **Clear Fillet**, Crease Hard / Delete Set | finish ("Coming soon" replaced) |
| Quad Draw **smart Shift fill** (preview, Shift+Wheel next candidate) | retopo ("Coming soon" replaced) |
| **Smart Menu** (Shift+Q) | Display page, workflow, keymaps ("Coming soon" replaced) |
| **Bridge** as a History step (Cuts, Twist, Smooth) | edit mode |
| **Face to Face** in Object Mode (steps) | measure-pivot |
| Mirror by ID with loose islands | retopo (card text from the add-on) |
| Mirror keeps the part's side; Origin Top / Base follow the world | measure-pivot |
| **Midnight** theme | Display page |
| Cable drawn in empty space (ground / 3D cursor depth) | curves |
| Updates install live, no restart; refused zip reported | getting started, troubleshooting |
| Ghost favorite slot FAQ | troubleshooting |
| Tool ring default is Alt+RMB (Tool Ring Key) | workflow, keymaps |
| Maya Keys lives in Display (card added) | keymaps, measure |
| Edit tab in Object Mode (Edit Mesh, Smart Inset, Bridge, Append Polygon, Copy Array, Target Weld, Auto Mirror, Split Loose, Live surface) | edit mode |

All screenshots of the panel (tabs, drawers, cards, tip line) and of the overlays (palette, shortcut sheet, tour,
What's new, History ghost) were re-rendered from the 0.79.1 code; new ones: Library, Edit tab, Snap, Favorite sets,
Materials drawer, Bolt options.

## 3. Renamed (the manual now uses the panel's label)

| Was in the manual | Panel label |
|---|---|
| Carve Part / Apply Blend | SDF Carve / Apply SDF |
| NGon, Draw Cut, Shapes | N-gon, Shape Cut, Draw a shape |
| Rectangle curve | Rect Curve (+ Circle / Line / Polygon Curve) |
| Edge Cable / Edge Pipe | Cable Between / Pipe on Curve |
| Box / Cylinder / Slot / Sphere (cutters), Make Cutters, Adjust Draw Cutter, Apply | Cube / Cylinder / Slot / Sphere Cutter, To Cutters, Adjust Cutter, Apply Cuts |
| Cage → Design | Back to Design |
| Line + Rivets, From Curve, Cut Outline, Text & Logo | Rivet Line, Curve to Panel, Section Outline, Text & logo |
| Unchamfer | Remove Chamfer |
| 1 Cage / 2 Both / 3 Smooth, New Crease Set | SubD Cage / Cage + Smooth / SubD Smooth, Crease Set / Crease Hard |
| Topology Guide | Topo Guide |
| Conform to Active | Conform |
| GLB Web/Godot, STL 3D Print, USD Cage (film), Export Ready family | GLB, STL Print, USD Cage, Export |
| UV & Bake, Weld, Modifiers (groups) | UV & bake, Extras, Add modifier |
| Relax on Surface, Stick to Surface, Symmetrize, Compare with Design (Retopo profile) | Relax, Stick, Auto Symmetry, Topo Guide (the Retopo set) |
| Panel tone in *More › Display* | Panel Tone / Darkness in Blender's sidebar › Mako › Display |
| Send Feedback in *More › Display › Help & Updates* | Contact Us (Display › Help) / Send Feedback (About card) |
| Page "More Modules" | "Display, Library & Extra Modules" (same file, `more-modules.html`) |

## 4. Still open (add-on code, not the manual)

- `tour.py` card 1 and `newtools.TIPS["modpro.tour"]` still say "six tabs" / "Sheet Rig"; the manual shows a corrected
  text through `src/_data/desc_overrides.json` (tour, bridge) — drop each override when the code is fixed (the test
  prints a line for each).
- `modpro.bridge` tooltip still says "(the same step as Quick Bridge)".
- The shortcut sheet lists "Marking menu: tools Shift RMB" while the default Tool Ring Key is Alt+Right-Click.
- `docs/tools/make_demo_scene.py` builds its demo on the Sheet Rig (left the panel); the README no longer points to it.

## 5. Check output

```
OK  manual found: 20 pages, 22 HTML files (/home/claude/makomesh-blender/manual)
OK  panel read: 11 tabs, 291 tiles
OK  every panel control is known to this test (new ones need a SURFACE entry and a manual section)
OK  (b) header, Pivot card, favorites and drawers are in the manual (51 controls)
OK  (b) both rows of tabs are named in the manual (11)
OK  (b) every family of every tab is mentioned (54)
OK  no tile falls outside the catalog's families (newtools.LAYOUT)
OK  (b) every visible tile is in the manual by its panel name (291)
OK  (a) the manual names no tool that left the panel (40 patterns; changelog allowed)
OK  (c) every :::tool card / :::tools line is a panel tile or a known non-tile feature (140)
OK  (c) every ':::tools section=' grid is a tab or an extra module (['acabamento', 'cortes', 'criar', 'curvas', 'deformar', 'editar', 'medida', 'natureza', 'origem', 'retopo', 'rig', 'sculpt', 'sim', 'visual'])
OK  (c) 12-cuts.md: groups="Text & logo" are families of cortes
OK  (c) 13-finish.md: groups="Shading,Add modifier" are families of acabamento
OK  (c) 31-export-qc.md: groups="Export" are families of acabamento
OK  (c) 32-bake-uv.md: groups="UV & bake" are families of acabamento
OK  (d) every internal link, image and anchor resolves (22 pages)
OK  (d) every link in the Markdown sources resolves
OK  (d) the search index points only to pages of the manual
OK  (e) every page is labelled v0.79.1
OK  (e) print.html is the 0.79.1 manual
OK  (e) the snapshot (src/_data/addon.json) is 0.79.1 (is 0.79.1)
OK  (e) the snapshot's panel is the live panel (else run manual/src/build.py)
OK  (e) every Markdown page has its HTML page
OK  (e) every HTML page comes from a Markdown page (others are redirects)
OK  (e) the HTML has every heading of its Markdown (built after the last edit)
OK  (e) sheet-rig.html is only a redirect (it left the manual)
OK  override for modpro.tour: the add-on still says ['Sheet Rig'] (fix the code, then drop the override)
OK  override for modpro.bridge: the add-on still says ['Quick Bridge'] (fix the code, then drop the override)

28 OK, 0 BAD
```

### Detailed report (manual/src/tools/manual_sync.py)

Add-on: `/home/claude/modpro` · read with: **snapshot** · version 0.79.1 · 298 operators · 291 panel tiles · 30 keymap items · 51 NEW_TOOLS
Manual: 20 pages · 109 tool cards · 31 listed tools · 19 section grids · 25 key markers

#### Errors: 0

#### Warnings: 1
### Old names and banned words (1)
- 40-workflow.md: 'Maya' outside 'Maya-style' / the trademark note: …ces)  |  Turn the ring menus off with **Maya-Style Right-Click Menu** in [Preference…

#### Notes: 4
### Shortcuts that differ from the keymap (1)
- 43-more-modules.md: card modpro.smart_menu key [Shift+Q] is a modal / indirect key (no keymap item to compare)
### Changelog (1)
- CHANGELOG: 102 versions, newest 0.79.1; manifest 0.79.1
### Tooltip overrides (code tooltip outdated) (2)
- 11-curves-deform.md: card modpro.add overrides the code tooltip. Code says now: "Create a procedural part. In Edit Mode it spawns on the selected vertex/edge/face, facing out" — drop desc= once the tooltip is fixed
- 14-smart-inset.md: card modpro.smart_inset overrides the code tooltip. Code says now: "Inset that never folds: every vertex keeps its own inner vertex, rounded corners stay rounded in proportion (Spread by default). Mouse = thickness, Ctrl = depth, B or I = individual or region, O = outset, E = even thickn" — drop desc= once the tooltip is fixed

RESULT: CLEAN
