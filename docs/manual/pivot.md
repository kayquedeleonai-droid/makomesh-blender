# Pivot

The Pivot card sits at the top of the panel. One-action buttons click straight through; a small corner wedge means the button has options (click or RMB opens a drawer laid over the panel — nothing below moves). The caption line under the buttons says what the button under the mouse does and its key.

| Button | Click | Options |
|---|---|---|
| **Origin** | Origin to center | Center, Base, Top, Cursor, Selection, World, exact bounding-box point |
| **Cursor** | 3D cursor to selection | Center, Base, Top, Origin, Selection, World, cursor to point |
| **Mirror X / Y / Z** | Mirror across the axis | Bisect, Flip side, Around: Local / World / Cursor / Active |
| **Apply L / R / S** | Bake location / rotation / scale | Apply all (Object Mode) |
| **View** | Wire / Solid / X-Ray (**Z** pie, **Alt+Z** X-Ray) | Material, Rendered, edge overlay, Select visible only / through |
| **Flatten** *(Edit Mode)* | Press points onto one plane, no merging | Auto, View, X/Y/Z, Local X/Y/Z; level Min / Mid / Max |
| **Gizmo** | Axes of the move/scale gizmo | Fit to selection, Normal, Local, Global |
| **Align** | Line parts up on the active one | X/Y/Z, Min/Mid/Max; Spread with a live Gap |

## How to…

**Scale points flat like Maya's "scale to 0".** Edit Mode › select › *Flatten › Auto* (onto the plane they lie closest to) or *View* (flat in depth as you see them). Each flatten is a History step: its balloon lets you change the plane later.

**Rebuild a lost local axis.** Edit Mode › select points › *Gizmo › Fit*: X along the points, Z across their plane, the pivot in their middle and the Scale tool on.

**Line up parts.** Select them (active last) › *Align X/Y/Z*; Min/Mid/Max picks the sides. *Spread* lays them in a row; drag *Gap* (Ctrl fine, Shift 5 cm steps, double-click = 0). ↻ puts them back.

**Select only what you see.** *View › Select: Visible only*. It holds in Solid and Wire.
