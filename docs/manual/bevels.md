# Bevels

| Tool | What it does |
|---|---|
| **Bevel** (Ctrl+B) | Blender's bevel as a History step |
| **Variable Bevel** | Different widths per edge (a non-destructive Bevel modifier driven by weights) |
| **Vertex Bevel** | Rounds corners at vertices |
| **Clean + Bevel** | Smart bevel after booleans: repairs or warns on broken results first |
| **Variable Fillet** | A fillet along an edge chain with changing radius |
| **Support Loops** | Holding loops at a relative distance, for Sub-D |
| **Crease Sets** | Named sets of creased edges, saved in the part |
| **Hard-Surface Finish** | Auto-smooth + weighted normals in one click |

## How to…

**Bevel after a boolean.** *Clean + Bevel*: it merges slivers, dissolves the boolean's stray edges and bevels the cut's edges; if the result can't be repaired it tells you where.

**Sub-D ready edges.** Select the hard edges › *Support Loops* (distance relative to the part) › *Sub-D › 3 Smooth* (or **Alt+3**) to check. Use *Crease Sets* for a lighter alternative.

**Different radii on one part.** *Variable Bevel* › pick edges › set each width in the balloon. The step stays editable; Off hides its modifier, Delete removes it.
