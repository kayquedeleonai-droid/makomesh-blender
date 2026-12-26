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
NEW_TOOLS += [
    ("editar", "Smart Inset", "modpro.smart_inset", "inset",
     "Inset that never folds over itself: short edges merge, crowded vertices stop before they cross. "
     "Mouse = thickness, Ctrl = depth, wheel = individual/region, Alt = outset, C = collapse/clamp"),
]
NEW_TOOLS += [   # Mako Sheet Rig (sheet.py)
    ("medida", "Add Sheet", "modpro.sheet_add", "ref_photo",
     "Drop one model sheet: the views are found and split, lined up by their top/bottom, placed on the axis planes "
     "at the 3D cursor. Drawn only in the matching ortho view, never selectable"),
    ("medida", "Edit Sheet", "modpro.sheet_edit", "ref_origin",
     "Split editor: drag corners, pick each box's view (Tab), flip (F), move the Top/Bottom bars and the Center "
     "line. Ctrl+'"),
    ("medida", "Sheet Scale", "modpro.sheet_scale", "ref_scale",
     "Scale the sheet. Sheet + Model: the meshes built on it follow. Alt: Sheet only, around a landmark you click"),
    ("medida", "Show/Hide", "modpro.sheet_toggle", "eye",
     "Show or hide the model sheet in this viewport only ('). Shift+' cycles Behind / Depth / Over"),
    ("medida", "Sheet Real Scale", "modpro.sheet_pick", "real_scale",
     "Click two points of a known length on the sheet and type it: the sheet (and what's built on it) gets real "
     "size"),
    ("medida", "Built on Sheet", "modpro.sheet_build_on", "attach",
     "The selected meshes follow the sheet when it scales (Sheet + Model). Bake Sheet Scale applies it"),
    ("medida", "Bake Sheet Scale", "modpro.sheet_bake_scale", "apply_scale",
     "Apply the sheet's scale to the meshes built on it: History and bevel widths follow, the sheet keeps its size"),
    ("retopo", "Model Sheet", "modpro.sheet_open", "ref_photo",
     "Step 0: the model sheet. Opens the split editor, or adds a sheet (old photo references are converted)"),
]
NEW_TOOLS += [   # Maya parity (live.py, softsel.py, qc_profiles.py, bridge.py, subdpreview.py, topoguard.py, decals.py)
    ("editar", "Live for All Tools", "modpro.live_all_tools", "magnet",
     "With a live part: rotate, scale, extrude, slide and soft-selection moves keep the vertices on its surface "
     "(Maya Make Live). Click again: only G snaps"),
    ("editar", "Stick to Live", "modpro.live_stick_selection", "magnet",
     "Put the selected vertices on the live surface now (closest point)"),
    ("editar", "Soft Select", "modpro.soft_select", "proportional",
     "Soft selection (Maya B): on/off. Hold B and drag in Edit Mode = radius. Surface / Volume / Global falloff, "
     "curve presets and X symmetry in Adjust Last Operation"),
    ("editar", "Bridge", "modpro.bridge", "bridge",
     "Faces between two selected border loops: segments, twist, smoothness (Maya Bridge)"),
    ("editar", "Append to Polygon", "modpro.append_polygon", "face",
     "Click a border edge, then points (or border vertices): Enter builds the face (Maya)"),
    ("visual", "SubD Preview", "modpro.subd_preview", "Subdivision",
     "Smooth preview with the cage wire and creases: Alt+1 cage · Alt+2 cage + smooth · Alt+3 smooth · "
     "Page Up/Down level (1/2/3 stay Blender's select modes)"),
    ("retopo", "Studio QC", "modpro.qc_run", "cleanup",
     "QC profiles (Game prop, Film hero subD, Creature rig-ready or your JSON): UV overlaps / flips, n-gons in "
     "deforming areas, loops around eyes/mouth, naming, frozen transforms, history, poly budget. Select buttons"),
    ("retopo", "Lock Topology", "modpro.topo_lock", "lock",
     "Blend-shape safe: warns as soon as an operation changes the vertex count or order. Click again to unlock"),
    ("retopo", "Transfer by ID", "modpro.transfer_by_id", "shape_key",
     "Copy vertex positions from the other selected mesh with the same vertex order (as a shape key or direct)"),
    ("acabamento", "Decal", "modpro.decal_place", "decal",
     "Click a face: a decal that hugs it (panel line, vent grille, warning stripe, or your image). Wheel = size, "
     "Ctrl+wheel = spin"),
]
NEW_TOOLS += [   # Quad Cage + Topology Guide (quadcage.py, topoguide.py)
    ("cortes", "Quad Cage", "modpro.quad_cage", "quads",
     "After the cuts: rebuild the part as an all-quad cage that keeps its hard edges under Subdivision (support "
     "loops or creases). The design stays hidden as reference; run again on the cage to redo"),
    ("retopo", "Quad Cage", "modpro.quad_cage", "quads",
     "Boolean result -> all quads, ready for Subdivision: loops follow the hard edges, a support loop on each side, "
     "poles kept off the edges. Density, Detail on Curvature, Support Loops / Creases"),
    ("retopo", "Clean to Quads", "modpro.clean_to_quads", "cleanup",
     "Light clean-up of the mesh itself: weld, dissolve flat leftovers, pair triangles into quads (All Quads "
     "splits every face once)"),
    ("retopo", "Topology Guide", "modpro.topo_guide", "support_loops",
     "Score the mesh for Subdivision (A-F) and mark what to fix right in the viewport: poles on curves or hard "
     "edges, triangles on curves, hard edges without support loops, dents and pinches after SubD"),
    ("retopo", "Topology Report", "modpro.topo_guide_report", "scale_check",
     "What a good Subdivision mesh is, and what this one needs: each problem explained, with Select buttons"),
    ("acabamento", "Topology Guide", "modpro.topo_guide", "support_loops",
     "Check the part before the SubD: poles, triangles, missing support loops, dents and pinches, with tips"),
]
NEW_TOOLS += [
    ("retopo", "Cage → Design", "modpro.quad_cage_back", "eye",
     "Delete the Quad Cage and show the design it was built from"),
]
NEW_TOOLS += [   # retopo + texturing pipeline (autoquads.py, patterns.py, uvtools.py, bake.py)
    ("retopo", "Auto Quads", "modpro.auto_quads", "quads",
     "One click from a dense sculpt / scan / AI mesh (millions of triangles) to clean quads: face count, hard "
     "edges kept, symmetry, your Quad Draw strokes as guides, more quads where it bends"),
    ("retopo", "Patch Patterns", "modpro.patch_pattern_modal", "gridfill",
     "Mouse by a hole (or select its border): fill it with quads and wheel through the layouts — grid, 1, 2 or 3 "
     "poles. Click/Enter keeps, Esc takes it out"),
    ("acabamento", "Auto Seams + UV", "modpro.auto_seams_uv", "mark_seam",
     "Seams on patch borders, hard edges and by angle (balls and tubes opened by themselves), unwrap, the same "
     "texel density everywhere, pack in 0-1 or UDIM tiles"),
    ("acabamento", "Bake from Live", "modpro.bake_from_live", "bake",
     "One click: normal map (tangent) + AO from the Live / sculpt mesh onto this retopo. UVs if none, measured "
     "cage, images saved next to the .blend, preview material"),
]
NEW_TOOLS += [   # hard-surface (drawcut.py, sharpen.py, chamfer.py, boolclean.py)
    ("cortes", "Draw Cutter", "modpro.draw_cutter", "draw_cut",
     "Draw a box, circle, polygon or lasso right on the face under the mouse, pull the depth, click: live cut. "
     "Shift square · Ctrl grid · M Cut/Slice/Union/Inset · T through · wheel bevel · X/Y/Z mirror · A array · "
     "type sizes"),
    ("cortes", "Adjust Draw Cutter", "modpro.draw_cutter_adjust", "cutter_adjust",
     "Select a Draw Cutter: change its depth, through, bevel, inset, mirror and array afterwards"),
    ("cortes", "Boolean Cleanup", "modpro.boolean_cleanup", "bool_clean",
     "After the cuts: weld doubles and seam points, collapse tiny edges, fix slivers, dissolve coplanar splits, "
     "optional quads on flat caps, fix normals — and report what was fixed. Editable in the History"),
    ("acabamento", "Sharpen", "modpro.sharpen", "sharpen",
     "HardOps Sharpen: sharp + bevel weight by angle, Bevel + Auto Smooth + Weighted Normal after the cuts. "
     "Soft / Medium / Hard, booleans kept live / applied / applied + cleaned. Editable in the History"),
    ("acabamento", "Sharpen Step", "modpro.sharpen_step", "sharpen_step",
     "Apply everything up to the Sharpen bevel and Sharpen again with a smaller bevel (a second bevel pass)"),
    ("acabamento", "Clear Sharp", "modpro.sharpen_clear", "clear_sharp",
     "Clear sharp edges and bevel weights (crease / seams optional) and take the Sharpen modifiers off"),
    ("acabamento", "To Fillet", "modpro.to_fillet", "fillet",
     "Select a chamfer strip (or one face / edge of it): it becomes a round fillet. Wheel = segments, mouse = "
     "profile. Editable in the History"),
    ("acabamento", "To Chamfer", "modpro.to_chamfer", "chamfer",
     "Select a fillet / round bevel strip: it becomes one flat chamfer face across"),
    ("acabamento", "Unchamfer", "modpro.unchamfer", "unchamfer",
     "Remove the selected chamfer / fillet strip: the two sides meet again in a sharp corner, the faces around "
     "keep their topology"),
]
