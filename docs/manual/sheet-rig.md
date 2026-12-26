# Sheet Rig

Model on a model sheet the modern way: **one image** with front, side, back and top views. Mako finds the views, splits them, and puts each on its axis plane at the 3D cursor. Each view shows only in its matching orthographic view, is never selectable and survives Local View.

## Keys

| Keys | |
|---|---|
| **'** | Hide / show the sheet in the viewport under the mouse |
| **Shift+'** | Depth: Behind / Depth / Over |
| **Ctrl+'** | Split editor |
| In the editor: **Tab** next view · **F** flip · **X** remove · **Wheel / MMB** zoom / pan · **Enter** apply · **Esc** cancel |
| Scaling: **M** mode · **C** pivot · **Ctrl** snap · type a factor · **Enter** confirm |

A small HUD in each viewport has opacity, depth, scale and *Edit*.

## How to…

**Set up a sheet.** *Measure › Add Sheet* (or *Retopo › Model Sheet*) › pick the image. Check the split in the editor (**Ctrl+'**): drag corners, pick each view with Tab, line up the *Top/Bottom* bars and the *Center* line; the misalignment shows in %.

**Give it real size.** *Sheet Real Scale* › click two points of a known length (e.g. head to feet) › type the length.

**Scale sheet and model together.** Mark parts with *Built on Sheet*, then *Sheet Scale* in **Sheet + Model** mode: the parts keep their proportion to the drawing. **Sheet only** scales the image around a landmark (click the feet first). *Bake Sheet Scale* makes it permanent.

**Old photo references** convert with *Convert References to Sheet*.

**Tip.** Split the 3D view into front / side / perspective viewports; each shows its own view of the sheet, and ' hides it in one without touching the others.
