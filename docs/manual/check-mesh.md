# Check Mesh

*Retopo › Check Mesh* reads the final result (with modifiers, unless *Modifier Result* is off) and reports, each with a **Select** button:

n-gons · triangles · poles · non-manifold edges · open borders · lamina faces · zero-area faces · flipped normals · loose geometry · doubled vertices · self-intersections · unapplied scale · X symmetry.

"Mesh is rig-ready ✓" means none were found.

## How to…

**Before rigging or export.** Run Check Mesh, click *Select* next to an issue, fix it (Mako's tools or Blender's), run it again.

**Keep vertex order for blend shapes.** *Mirror (keep IDs)* mirrors and keeps vertex indices, so shape keys and rigs keep working.

**Quad Draw diagnostics.** While drawing, the corner shows the same counts live and marks poles, triangles and n-gons.
