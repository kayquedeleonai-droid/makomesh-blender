# Smart Inset

Blender's Inset moves every new vertex by the full thickness along a fixed direction. Where faces have short edges, dense fans, sharp corners or notches, neighbors pass each other: edges cross, faces flip, the result overlaps. **Smart Inset keeps Blender's result wherever it is clean and only steps in where it isn't.** It is Mako's default inset (**I**, the ring menu and the panel).

## What it does

1. **Collapse** (default): as the border moves in, an edge that would shrink to nothing merges its two vertices, and the merged vertex goes on along the new bisector, so the thickness stays even.
2. **Clamp**: vertices stop just before they would collide; the topology never changes (like Bevel's Clamp Overlap).
3. Merges are welded: no zero-area faces, a manifold result.

With nothing to fix, the result is exactly Blender's Inset.

## Keys (while dragging)

| Keys | |
|---|---|
| **Wheel / B** | Region ↔ individual faces |
| **Alt** | Outset |
| **E** | Even thickness |
| **C** | Collapse ↔ Clamp |
| **Ctrl** | Depth |
| **Shift** | Precise |
| **LMB / Enter** · **Esc** | Confirm · cancel |

## How to…

**Inset a dense cap.** Select the cylinder's cap (32 segments) › **I** › drag past the point where Blender's inset would fold: the short edges merge and the ring stays clean.

**Inset an L-shaped region evenly.** Select › I › **E** for even thickness, **C** for Clamp if you must keep the vertex count (for a later Edit Edge Flow or a rig).

**Change it later.** The step's balloon has Thickness, Depth, Individual, Outset, Even, Mode, and the engine (Smart or Blender's).
