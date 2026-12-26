"""New tools for the panel: (section key, label, operator idname, icon key, tooltip).

The panel reads NEW_TOOLS and puts each tool in its section (an unknown icon key falls back to the section icon).
"""

NEW_TOOLS = [
    ("acabamento", "Variable Bevel", "modpro.variable_bevel", "bevel",
     "Bevel the selected edges with per-edge widths: drag = width, wheel = segments, Alt+click an edge = its own "
     "width. Editable in the History"),
    ("acabamento", "Vertex Bevel", "modpro.vertex_bevel", "bevel",
     "Round the selected corners: drag = size, wheel = segments. One History step"),
    ("acabamento", "Clean + Bevel", "modpro.clean_bevel", "cleanup",
     "After booleans: apply cuts, weld, dissolve flat faces, sharp + bevel by angle, Bevel modifier and hardened "
     "normals — one editable step"),
    ("editar", "Dynamic Duplicate", "modpro.dynamic_duplicate", "curve_array",
     "Shift+D that stays editable: drag = place the copies, wheel = count, Ctrl+wheel = radial around the 3D cursor"),
    ("biblioteca", "Place on Surface", "modpro.place_parts", "Stick",
     "Drag the active part (or a Library part) over any surface: it stands on the normal. Wheel = size, "
     "Ctrl+wheel = spin, click = stamp, Shift+click = a row"),
    ("editar", "Auto Symmetry", "modpro.auto_symmetry", "Mirror X",
     "Keeps the half facing the camera (or the bigger one), bisects, mirrors and welds in one History step"),
    ("visual", "Look", "modpro.look_cycle", "Solid",
     "Cycle the viewport look: Clay + cavity → Glossy → Curvature → back to your shading"),
    ("retopo", "Check Mesh", "modpro.check_mesh", "cleanup",
     "Rig-ready check: n-gons, triangles, poles, non-manifold, flipped normals, loose parts, scale, X symmetry — "
     "with Select buttons"),
    ("retopo", "Mirror (keep IDs)", "modpro.mirror_topology", "Mirror X",
     "Copy the +X half onto −X through the topology: vertex order and count stay the same"),
    ("editar", "Target Weld", "modpro.target_weld", "merge",
     "Click a vertex (or edge) then the target, or drag one onto the other: merges exactly at the target"),
    ("retopo", "Edit Edge Flow", "modpro.edit_edge_flow", "relax",
     "Make the selected loops follow the curvature of the loops around them (Maya). Editable in the History"),
    ("cortes", "Instant Cut", "modpro.instant_cut", "Rect",
     "Draw a rectangle, circle or freehand shape over the part: it is cut through right away (a movable cutter)"),
    ("medida", "Maya Keys", "modpro.maya_keys", "Settings",
     "Use Maya-style keys: Q/W/E/R tools, 1/2/3 smooth preview, Alt navigation, F frame. Click again to revert"),
]
NEW_TOOLS += [
    ("acabamento", "USD Cage (film)", "modpro.export_usd_cage", "export_obj",
     "Export the subdivision cage as USD: Catmull-Clark scheme, edge + vertex creases, no modifiers applied except "
     "the ones you keep, centimeters"),
    ("acabamento", "Alembic Cage", "modpro.export_abc_cage", "export_obj",
     "Export the subdivision cage as Alembic (subdivision schema, creases), centimeters"),
]
