# Retopo & Quad Draw

The Retopo tab follows three steps, shown as a strip the first time:

1. **Make Live** — the high-poly part becomes the surface to draw on (a light tint; wireframe only up to 150k faces).
2. **Draw quads by hand** — **Quad Draw**, **Relax on Surface**, **Stick to Surface**.
3. **Or let Mako do it** — **Smart Retopo** (design first, topology later).

Also here: **Check Mesh**, **Mirror (keep IDs)**, **Edit Edge Flow**, **Model Sheet**.

Without a Live part, Quad Draw draws on a plane facing the view through the 3D cursor — poly-by-poly modeling over a model sheet. **P** switches plane ↔ Live surface.

## Quad Draw keys

| Keys | |
|---|---|
| **LMB** | Place a dot · drag a vertex or an edge (welds on release; tolerance ring in px) |
| **Shift+LMB** | Fill a quad (from an open corner it completes the square) |
| **Shift+Drag** | Relax brush (pen pressure); **M** relax mode: Auto-Lock / Interior / Border / All |
| **Shift+MMB drag** | Relax only the selection |
| **Ctrl+LMB** | Insert an edge loop at the cursor (preview follows) · by the border: extend |
| **Ctrl+MMB** | Insert the loop centered |
| **Tab+Drag** | Lay a strip of quads · **Tab+MMB** extend the whole border |
| **Ctrl+Shift+LMB** | Delete a face, or a whole edge loop (lights up red first) |
| **Ctrl+Shift+MMB** | Slide an edge loop |
| **X** | Symmetry · **Shift+X** axis · **Ctrl+X** Object / World space |
| **F** | Patch a hole with a quad grid (Wheel turns it, Ctrl+Wheel shape, Enter keeps, Esc removes) |
| **C** | Contours: drag across a limb for a ring; the next ring bridges into a tube; Wheel = points |
| **[ / ]** | Brush size |
| **R R** | Relax everything (two presses) |
| **P** / **D** / **Ctrl+D** | Plane ↔ Live · depth lock at the cursor · at the hovered vertex |
| **RMB** | Options menu (auto-weld, tolerance, relax mode, symmetry, offset, back faces) |
| **Enter / Esc** | Finish · **Y** re-enter (with Maya navigation on) |

Live diagnostics in the corner count faces, triangles, n-gons and poles, and mark them on the mesh.

## How to…

**Retopologize a sculpt.** Select the sculpt › *Make Live* › *Quad Draw*. Block the main loops with dots and Shift+click, add loops with Ctrl+click, relax with Shift+drag, press X early to work on one half. Finish with *Check Mesh*.

**An arm in one go.** In Quad Draw press **C**, drag across the arm at the shoulder, then at the elbow and the wrist: rings bridge into a tube. Wheel sets the points per ring.

**Model on a sheet without a sculpt.** *Add Sheet* (see [Sheet Rig](sheet-rig.md)), front view, *Quad Draw* (plane mode): block the outline in front, then go to the side view and drag points — they keep the depth they had. **D** locks depth.
