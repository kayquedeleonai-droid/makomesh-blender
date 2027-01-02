# Mako Mesh — Panel catalog: tool tiles, labels, tooltips and layout
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""New tools for the panel: (section key, label, operator idname, icon key, tooltip).

The panel reads NEW_TOOLS and puts each tool in its section (an unknown icon key falls back to the section icon).
"""

NEW_TOOLS = [
    ("visual", "Record Timelapse", "modpro.timelapse_record", "timelapse_record", "A picture after each action"),
    ("visual", "Make Video", "modpro.timelapse_video", "timelapse_video", "The pictures become an MP4"),
    ("visual", "Timelapse Settings", "modpro.timelapse_settings", "timelapse_settings", "Camera, size and space used"),
    ("cortes", "Cuts in Edit", "modpro.cuts_in_edit", "cuts_edit", "Live cuts show in Edit Mode too"),
    ("cortes", "Round Cut", "modpro.round_cut", "round_cut", "Round the edge a cut leaves"),
    ("cortes", "Cuts into Mesh", "modpro.cuts_into_mesh", "cuts_mesh", "Live cuts become part of the mesh, still editable"),
    ("acabamento", "Light Tone", "modpro.tone|kind=LIGHT", "tone_light", "Light grey paint"),
    ("acabamento", "Mid Tone", "modpro.tone|kind=MID", "tone_mid", "Mid grey paint"),
    ("acabamento", "Dark Tone", "modpro.tone|kind=DARK", "tone_dark", "Near-black paint"),
    ("acabamento", "Edge Kit", "modpro.edge_kit", "edge_kit", "Details along the selected edges"),
    ("acabamento", "Auto Panels", "modpro.auto_panels", "auto_panels", "Divide the selected faces into panels"),
    ("acabamento", "Face Grid", "modpro.face_grid", "face_grid", "Draw on a grid on the face, then push or pull"),
    ("acabamento", "Edit Grid Drawing", "modpro.face_grid|edit=True", "face_grid_edit", "Open a Grid Cut again"),
    ("acabamento", "Plating", "modpro.plating", "plating", "Cover the selected faces with panels"),
    ("acabamento", "Radial Array", "modpro.radial_around", "radial_around", "Repeat the part around an object you click"),
    ("acabamento", "Hinge", "modpro.hinge", "hinge", "Make the part turn like a door"),
    ("criar", "Hinge Part", "modpro.asset|kind=HINGE", "as_hinge", "Two leaves and a pin"),
    ("criar", "Latch", "modpro.asset|kind=LATCH", "as_latch", "A quick latch for a cover"),
    ("criar", "Handle", "modpro.asset|kind=HANDLE", "as_handle", "A grab bar on two feet"),
    ("criar", "Piston", "modpro.asset|kind=PISTON", "as_piston", "A cylinder and its rod"),
    ("criar", "Fuel Cap", "modpro.asset|kind=CAP", "as_cap", "A filler with a grip and a bolted ring"),
    ("criar", "Wheel", "modpro.asset|kind=WHEEL", "as_wheel", "A tyre on a bolted rim"),
    ("criar", "Seat", "modpro.asset|kind=SEAT", "as_seat", "A pilot seat with arm rests"),
    ("criar", "Control Stick", "modpro.asset|kind=STICK", "as_stick", "A stick with its boot and buttons"),
    ("criar", "Console", "modpro.asset|kind=CONSOLE", "as_console", "A desk with screens, keys and knobs"),
    ("criar", "Nav Light", "modpro.asset|kind=LIGHT", "as_light", "A lens in a faired base"),
    ("criar", "Grille", "modpro.asset|kind=GRILLE", "as_grille", "A ring with slats that open"),
    ("acabamento", "Save as Stencil", "modpro.save_stencil", "save_stencil", "Keep a grid drawing in Stencils"),
    ("acabamento", "Bake Final", "modpro.bake_final", "bake_final", "Everything live as one clean mesh"),
    ("acabamento", "Seam Line", "modpro.panel_line_draw|seam=True", "panel_seam", "A hairline between two plates"),
    ("acabamento", "Edit Line Points", "modpro.panel_line_draw|edit=True", "panel_line_edit", "Move a panel line's points"),
    ("acabamento", "Stencils", "modpro.stencil_library", "stencil_lib", "Details to place on the part, by picture"),
    ("acabamento", "Surface Grip", "modpro.surface_grip", "surface_grip",
     "Knurling, weaves, metal finishes or panel lines as a material: fine relief with no geometry"),
    ("acabamento", "Pattern Fill", "modpro.pattern_fill", "pattern_fill",
     "Fill the selected faces with a pattern of holes, recesses or relief, as a live cut"),
    ("acabamento", "Variable Bevel", "modpro.variable_bevel", "bevel",
     "Bevel the selected edges with per-edge widths: drag = width, wheel = segments, E over an edge = its own "
     "width. Editable in the History"),
    ("acabamento", "Vertex Bevel", "modpro.vertex_bevel", "bevel",
     "Round the selected corners: drag = size, wheel = segments. One History step"),
    ("acabamento", "Clean + Bevel", "modpro.clean_bevel", "cleanup",
     "After booleans: apply cuts, weld, dissolve flat faces, sharp + bevel by angle, Bevel modifier and hardened "
     "normals — one editable step"),
    ("editar", "Dynamic Duplicate", "modpro.dynamic_duplicate", "curve_array",
     "Shift+D that stays editable: drag = place the copies, wheel = count, Ctrl+wheel = radial around the 3D cursor"),
    ("biblioteca", "Place on Surface", "modpro.place_parts", "Stick",
     "Drag the active part (or a Library part) over any surface: it stands on the normal. Click = stamp, "
     "Shift+click = a row, wheel = size"),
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
     "Make the selected loops follow the curvature of the loops around them. Editable in the History"),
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
     "Mouse = thickness, Ctrl = depth, B or I = individual / region, O = outset. Spread by default"),
]
# Mako Sheet Rig: not in the panel (it confused people); its operators stay registered so files that use it open.
NEW_TOOLS += [   # Maya parity (live.py, softsel.py, qc_profiles.py, bridge.py, subdpreview.py, topoguard.py, decals.py)
    ("editar", "Live for All Tools", "modpro.live_all_tools", "magnet",
     "With a live part: rotate, scale, extrude, slide and soft-selection moves keep the vertices on its surface. "
     "Click again: only G snaps"),
    ("editar", "Stick to Live", "modpro.live_stick_selection", "magnet",
     "Put the selected vertices on the live surface now (closest point)"),
    ("editar", "Soft Select", "modpro.soft_select", "proportional",
     "Soft Selection: on/off. Hold B and drag in Edit Mode = radius. Surface / Volume / Global falloff, "
     "curve presets and X symmetry in Adjust Last Operation"),
    ("editar", "Bridge", "modpro.bridge", "bridge",
     "Faces between two selected border loops: segments, twist, smoothness. Editable History step"),
    ("editar", "Append to Polygon", "modpro.append_polygon", "face",
     "Click a border edge, then points (or border vertices): Enter builds the face"),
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
     "Boolean result → all quads, ready for Subdivision: loops follow the hard edges, a support loop on each side, "
     "poles kept off the edges. Density, Detail on Curvature, Support Loops / Creases"),
    ("retopo", "Clean to Quads", "modpro.clean_to_quads", "cleanup",
     "Light clean-up of the mesh itself: weld, dissolve flat leftovers, pair triangles into quads (All Quads "
     "splits every face once)"),
    ("retopo", "Topology Guide", "modpro.topo_guide", "support_loops",
     "Score the mesh for Subdivision (A–F) and mark what to fix right in the viewport: poles on curves or hard "
     "edges, triangles on curves, hard edges without support loops, dents and pinches after SubD"),
    ("retopo", "Topology Report", "modpro.topo_guide_report", "scale_check",
     "What a good Subdivision mesh is, and what this one needs: each problem explained, with Select buttons"),
    ("acabamento", "Topology Guide", "modpro.topo_guide", "support_loops",
     "Check the part before Subdivision: poles, triangles, missing support loops, dents and pinches, with tips"),
]
NEW_TOOLS += [
    ("retopo", "Cage → Design", "modpro.quad_cage_back", "eye",
     "Delete the Quad Cage and show the design it was built from"),
]
NEW_TOOLS += [   # retopo + texturing pipeline (autoquads.py, patterns.py, uvtools.py, bake.py)
    ("retopo", "Auto Quads", "modpro.auto_quads", "quads",
     "One click from a dense sculpt or scan (millions of triangles) to clean quads: face count, hard "
     "edges kept, symmetry, your Quad Draw strokes as guides, more quads where it bends"),
    ("retopo", "Patch Patterns", "modpro.patch_pattern_modal", "gridfill",
     "Mouse by a hole (or select its border): fill it with quads and wheel through the layouts — grid, 1, 2 or 3 "
     "poles. Click/Enter keeps, Esc takes it out"),
    ("acabamento", "Auto Seams + UV", "modpro.auto_seams_uv", "mark_seam",
     "Seams on patch borders, hard edges and by angle (balls and tubes opened by themselves), unwrap, the same "
     "texel density everywhere, pack in 0–1 or UDIM tiles"),
    ("acabamento", "Bake from Live", "modpro.bake_from_live", "bake",
     "One click: normal map (tangent) + AO from the Live / sculpt mesh onto this retopo. UVs if none, measured "
     "cage, images saved next to the .blend, preview material"),
]
NEW_TOOLS += [   # hard-surface (drawcut.py, sharpen.py, chamfer.py, boolclean.py)
    ("cortes", "Draw Cutter", "modpro.draw_cutter", "draw_cut",
     "Draw a box, circle, polygon or lasso on the surface and pull its depth: a live, editable cut. "
     "M = Cut/Slice/Union/Inset/Intersect/Make · Ctrl = snap to points/grid · Shift = fine depth · W = % of wall · "
     "V = keep cutter shown · H = help"),
    ("cortes", "Adjust Draw Cutter", "modpro.draw_cutter_adjust", "cutter_adjust",
     "Select a Draw Cutter: change its depth, through, bevel, inset, mirror and array afterwards"),
    ("cortes", "Boolean Cleanup", "modpro.boolean_cleanup", "bool_clean",
     "After the cuts: weld doubles and seam points, collapse tiny edges, fix slivers, dissolve coplanar splits, "
     "optional quads on flat caps, fix normals — and report what was fixed. The cuts stay live (seams welded "
     "live); Apply Cuts first is optional"),
    ("acabamento", "Sharpen", "modpro.sharpen", "sharpen",
     "Mark hard edges by angle and add a live bevel, smooth shading and weighted normals in one editable step"),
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

NEW_TOOLS += [   # hard-surface builder (modalkeys.py, bevelwidth.py, smartmenu.py)
    ("cortes", "Repeat Cut", "modpro.draw_cutter_repeat", "draw_cut",
     "Stamp the last drawn cut again under the mouse, same shape and options (Alt+Shift+R)"),
    ("acabamento", "Bevel Width", "modpro.bevel_width", "bevel",
     "Drag to change the bevel width of all selected parts at once, each relative to its size"),
    ("acabamento", "Strip Width", "modpro.strip_width", "chamfer",
     "Make a chamfer or fillet strip wider or narrower afterwards, keeping its shape and UVs"),
    ("visual", "Smart Menu", "modpro.smart_menu", "shortcuts",
     "A menu whose first items follow the selection; the rest stays in place (Shift+Q)"),
]

# ===========================================================================
# The panel catalog: how every tile READS.
#
# The tiles themselves still come from the sidebar sections (ui.py) and NEW_TOOLS above; nothing here changes an
# operator. The A2 panel (panel_a2.py) and the command palette (palette.py) read this catalog to give each tile
#   · a name artists already use (Blender / Maya / industry terms, see the English glossary),
#   · a family inside its tab (the labelled groups of the expanded grid, in workflow order),
#   · a tooltip that says what it does and when to reach for it (the key is added from the keymap),
#   · search words (what people type: "hole", "round edge", "clean boolean", "retopo"…).
#
# A tile is found by the most specific key that exists:
#   "idname#Tile Text"  →  "idname@icon"  →  "idname|k=v,k=v" (all its props, sorted)  →  "idname"
#
# LAYOUT[section] = [(family, [keys…]), …]. A tile listed in no family goes to "More" before "Extras".
# The "Extras" family is hidden until the user opens it (rarely used / not hard-surface; nothing is deleted).
# PINNED[section] = the tiles the two-row (collapsed) grid shows first.
# HOME[key] = the one tab a tool lives in (no duplicate tiles across tabs); PLACE[key] = moved to another tab.
# ===========================================================================

TIPS = {
    # ---- Create ------------------------------------------------------------------------------------------
    "modpro.add@cube": ("Cube", "Add a cube part with live size, bevel and segments. Start a blockout here; "
                        "in Edit Mode it lands on the selection"),
    "modpro.add@cylinder": ("Cylinder", "Add a cylinder part (sides, caps, bevel stay editable). Use for shafts, "
                            "bosses and round blockouts"),
    "modpro.add@sphere": ("Sphere", "Add a sphere part with editable segments. Use for domes, joints and caps"),
    "modpro.add@plane": ("Plane", "Add a plane part. Start panels, floors or extrusions from a flat face"),
    "modpro.add@torus": ("Torus", "Add a torus part (ring). Use for rings, seals and tyres"),
    "modpro.add@spring": ("Spring", "Add a coil spring part: turns, radius and wire thickness stay editable"),
    "modpro.add@monkey": ("Monkey", "Add Blender's Suzanne test head. Handy to test a tool, not for real parts"),
    "modpro.add@bolt": ("Bolt", "Add a hex bolt part: head, thread length and size stay editable"),
    "modpro.add@nut": ("Nut", "Add a hex nut part. Pair it with Bolt on fastener details"),
    "modpro.add@rivet": ("Rivet", "Add a rivet head. Use for panel seams; Panel Line can rivet a whole line"),
    "modpro.add@vent": ("Vent", "Add a vent grille part with editable slats. Drop it on a panel, then cut or blend"),
    "modpro.add@slot": ("Slot", "Add a rounded slot part (a pill shape). Use as a detail or as a cutter"),
    # Create › Parts adds through the Library's part operator (M sizes with Real scale, bolt variations)
    "modpro.lib_part@bolt": ("Bolt", "Add a bolt: M size with Real scale, hex or round head, shaft on or off. "
                                     "Right-click: size and head"),
    "modpro.lib_part@nut": ("Nut", "Add a hex nut in the M size (with Real scale). Pair it with Bolt. "
                                   "Right-click: size"),
    "modpro.lib_part@rivet": ("Rivet", "Add a rivet head in the M size (with Real scale). Panel Line can rivet a "
                                       "whole line. Right-click: size"),
    "modpro.lib_part@vent": ("Vent", "Add a vent grille part with editable slats. Drop it on a panel, then cut or "
                                     "blend"),
    "modpro.lib_part@slot": ("Slot", "Add a rounded slot part (a pill shape). Use as a detail or as a cutter"),
    "modpro.lib_part@spring": ("Spring", "Add a coil spring part: turns, radius and wire thickness stay editable"),
    "modpro.draw_shape@draw_shape": ("Polygon", "Draw a polygon on a surface or the ground, then pull it up. "
                                     "Keys while drawing: R rect · C circle · N n-gon · E ellipse"),
    "modpro.draw_shape#Rectangle": ("Rectangle", "Draw a rectangle on a surface or the ground and pull it into a part"),
    "modpro.draw_shape#Circle": ("Circle", "Draw a circle on a surface or the ground and pull it into a part"),
    "modpro.draw_shape@shape_ngon": ("N-gon", "Draw a regular n-gon (wheel = sides) on a surface and pull it up"),
    "modpro.draw_shape#Ellipse": ("Ellipse", "Draw an ellipse on a surface or the ground and pull it into a part"),
    "modpro.draw_shape#Star": ("Star", "Draw a star (wheel = points) on a surface and pull it into a part"),
    "modpro.draw_shape@shape_donut": ("Donut", "Draw a ring (a disc with a hole) on a surface and pull it up"),
    "modpro.draw_shape@shape_egg": ("Egg", "Draw an egg outline on a surface and pull it into a part"),
    "modpro.draw_shape#Freehand": ("Freehand", "Draw any outline freehand and pull it into a part. Shift + stroke "
                                               "adds to a Freehand part, Ctrl + stroke cuts it"),
    "modpro.draw_shape@shape_text": ("Text", "Type text on a surface: a 3D text part. For engraved text use "
                                     "Cuts › Engrave"),
    "modpro.draw_shape@shape_cut": ("Shape Cut", "Draw a shape that cuts instead of adding. Draw Cutter (Cuts) is "
                                    "the full version"),
    "modpro.sdf_blend": ("SDF Blend", "Melt the selected parts into one smooth form, like clay (up to 8). Use for "
                         "organic blends and fillets between parts"),
    "modpro.sdf_part": ("SDF Carve", "Make the selected SDF part carve into the blend instead of adding to it, like a "
                                     "soft cutter"),
    "modpro.sdf_apply": ("Apply SDF", "Turn the SDF blend into a plain mesh and delete its parts. Do it when the "
                         "shape is final"),
    "modpro.sdf_bake": ("Bake to Quads", "Turn the SDF blend into clean all-quad topology that keeps its form. "
                        "The blend stays hidden: Back to Design brings it back"),
    "modpro.draw_shape@shape_line": ("Line", "Draw a spline line on a surface or the ground (a path for sweeps, "
                                     "pipes and cables)"),
    "modpro.draw_shape@shape_arc": ("Arc", "Draw a spline arc on a surface or the ground: a path or a profile for "
                                           "Sweep"),
    "modpro.draw_shape@shape_helix": ("Helix", "Draw a spline helix (a coil path for springs and threads)"),
    "modpro.draw_shape#Spline Rectangle": ("Spline Rect", "Draw a rectangle as a spline curve, not a mesh"),
    "modpro.draw_shape#Spline Circle": ("Spline Circle", "Draw a circle as a spline curve, not a mesh"),
    "modpro.draw_shape#Spline Ellipse": ("Spline Ellipse", "Draw an ellipse as a spline curve, not a mesh"),
    "modpro.draw_shape#Spline Star": ("Spline Star", "Draw a star as a spline curve, not a mesh"),
    "modpro.draw_shape#Spline Freehand": ("Spline Freehand", "Draw a freehand spline curve on a surface"),
    # ---- Curves -----------------------------------------------------------------------------------------
    "modpro.add@c_rect": ("Rect Curve", "Add a rectangle curve. A profile or path for Sweep, Lathe and Pipe"),
    "modpro.add@c_circle": ("Circle Curve", "Add a circle curve. A profile or path for Sweep, Lathe and Pipe"),
    "modpro.add@c_poly": ("Polygon Curve", "Add a polygon curve (a closed path with corners)"),
    "modpro.add@c_line": ("Line Curve", "Add a straight curve to bend into a path for sweeps, cables and pipes"),
    "modpro.lathe": ("Lathe", "Spin a profile (curve or edges) around an axis into a round part. Stays live: "
                     "edit the profile later"),
    "modpro.loft": ("Loft", "Build a surface through 2 or more profiles (curves or edge loops), in order"),
    "modpro.sweep@sweep_beam": ("I-Beam", "Sweep an I-beam profile along the active curve (or selected edges)"),
    "modpro.sweep@sweep_l": ("L Angle", "Sweep an L-angle profile along the active curve (or selected edges)"),
    "modpro.sweep@sweep_u": ("U Channel", "Sweep a U-channel profile along the active curve (or selected edges)"),
    "modpro.sweep@sweep_tube": ("Tube", "Sweep a round tube along the active curve (or selected edges)"),
    "modpro.sweep@sweep_rail": ("Rail", "Sweep a rail profile along the active curve (or selected edges)"),
    "modpro.sweep@sweep_molding": ("Molding", "Sweep a trim molding profile along the active curve"),
    "modpro.sweep@sweep_seal": ("Rubber Seal", "Sweep a rubber seal profile along the active curve (door and "
                                "window seals)"),
    "modpro.sweep@sweep_custom": ("My Profile", "Sweep your own profile curve along the active curve"),
    "modpro.sweep#Groove V": ("Groove V", "Cut a V groove along the active curve (or selected edges)"),
    "modpro.sweep#Groove U": ("Groove U", "Cut a round U groove along the active curve (or selected edges)"),
    "modpro.curve_array": ("Curve Array", "Repeat the part along a curve and bend it to follow: chains, rails, "
                           "cable ties, studs. Select the part, then the curve"),
    "modpro.cable_draw": ("Draw Cable", "Click where a cable starts and ends (on parts or the ground): it hangs "
                          "and goes around things"),
    "modpro.cable_add": ("Cable Between", "A cable between the selection: 2 vertices (Edit Mode) or 2 parts"),
    "modpro.pipe_draw": ("Draw Pipe", "Click on surfaces to lay a pipe run with bends · Shift keeps it straight on "
                         "an axis"),
    "modpro.pipe": ("Pipe on Curve", "A pipe along the selected curve or edges, with bends, flanges and bolts"),
    # ---- Cuts -------------------------------------------------------------------------------------------
    "modpro.draw_cutter": ("Draw Cutter", "Draw a box, circle, polygon or lasso on the part and pull its depth: a "
                                          "live cut you can edit later"),
    "modpro.draw_cutter_repeat": ("Repeat Cut", "Stamp the last drawn cut again under the mouse, same shape and "
                                  "options (Alt+Shift+R)"),
    "modpro.bevel_width": ("Bevel Width", "Drag to change the bevel width of all selected parts at once, each "
                           "relative to its size"),
    "modpro.strip_width": ("Strip Width", "Make a chamfer or fillet strip wider or narrower afterwards, keeping its "
                           "shape and UVs"),
    "modpro.smart_menu": ("Smart Menu", "A menu whose first items follow the selection; the rest stays in place "
                          "(Shift+Q)"),
    "modpro.instant_cut": ("Instant Cut", "Draw a rectangle, circle or freehand shape over the part: it is cut "
                           "through at once. Fast holes and slots"),
    "modpro.edge_cutter": ("Edge Cutter", "A clean bevel made by a boolean along an edge: point at an edge, press "
                           "and drag. Works in Edit and Object Mode"),
    "modpro.curve_cutter": ("Curve to Cutter", "Turn the selected closed curve into a cutter for the other "
                            "selected part"),
    "modpro.add_cutter@cut_box": ("Cube Cutter", "Add a cube cutter that cuts the active part (live boolean). "
                                  "Move or scale it to shape the hole"),
    "modpro.add_cutter@cut_cyl": ("Cylinder Cutter", "Add a cylinder cutter: round holes and bores (live boolean)"),
    "modpro.add_cutter@cut_slot": ("Slot Cutter", "Add a slot cutter: rounded slots (live boolean)"),
    "modpro.add_cutter@cut_sphere": ("Sphere Cutter", "Add a sphere cutter: dimples and round pockets"),
    "modpro.selected_to_cutters": ("To Cutters", "The selected parts become cutters of the active part (select "
                                   "the target last)"),
    "modpro.draw_cutter_adjust": ("Adjust Cutter", "Select a Draw Cutter: change its depth, through, bevel, inset, "
                                  "mirror and array afterwards"),
    "modpro.toggle_cutters|everything=True": ("All Cutters", "Show or hide every cutter in the scene, so only the design "
                                              "is in view. The cuts stay live"),
    "modpro.cuts_in_edit": ("Cuts in Edit", "Live cuts show in Edit Mode too, so you see what they remove while you "
                            "model. Turn it off when a heavy part gets slow to edit"),
    "modpro.face_grid": ("Face Grid", "A grid on the face under the mouse. Draw with cells, curves or circles: blue is solid, red is "
                         "a hole. Then push it in or pull it out"),
    "modpro.face_grid|edit=True": ("Edit Grid Drawing", "Open the picked Grid Cut of the History again: change its shapes, holes, corners "
                                   "and depth"),
    "modpro.plating": ("Plating", "Cover the selected faces with panels, hatches, slots and bolts that follow their outline. One cut, one step."),
    "modpro.radial_around": ("Radial Array", "Select the part, then click the object in the middle: copies go around it. Wheel: how many."),
    "modpro.hinge": ("Hinge", "Turns the part about the picked edge, or about a pin selected last. Open swings it."),
    "modpro.save_stencil": ("Save as Stencil", "Keeps the drawing of the picked Grid Cut as your own stencil, under Mine."),
    "modpro.timelapse_record": ("Record Timelapse", "A picture after each action, taken when you pause, with a camera of its own. Click again to stop. Undone actions are left out."),
    "modpro.timelapse_video": ("Make Video", "An MP4 of this file's timelapse, with tool names and a final turn. It is made in the background."),
    "modpro.timelapse_settings": ("Timelapse Settings", "Turntable or your own view, picture size, how long a picture takes, and deleting the pictures."),
    "modpro.bake_final": ("Bake Final", "The selected parts and all their cuts as one clean, closed mesh. The originals are kept, hidden."),
    "modpro.stencil_library": ("Stencils", "227 details by picture: panels, triangles, screws, tubes, vents, wear. Click one, "
                               "then click on the part. Sunk, raised or a hole"),
    "modpro.round_cut": ("Round Cut", "Round the edges a cut leaves, live: drag = radius, wheel = smoothness. The picked cut, or "
                         "every cut of the part"),
    "modpro.cuts_into_mesh": ("Cuts into Mesh", "Put the live cuts into the mesh as History steps: select, bevel and extrude "
                              "their edges in Edit Mode. The cutters stay, so nothing is lost"),
    "modpro.edge_kit": ("Edge Kit", "A row of screws, pins, slots or any stencil along the selected edges"),
    "modpro.auto_panels": ("Auto Panels", "Divides the selected faces into panels with joints, screws and sunken plates"),
    "modpro.tone|kind=LIGHT": ("Light Tone", "Light grey paint: the selected faces, the selected stencils or the whole part"),
    "modpro.tone|kind=MID": ("Mid Tone", "Mid grey paint: the selected faces, the selected stencils or the whole part"),
    "modpro.tone|kind=DARK": ("Dark Tone", "Near-black paint: the selected faces, the selected stencils or the whole part"),
    "modpro.surface_grip": ("Surface Grip", "20 fine surfaces as a material: knurling, weaves, metal finishes, "
                            "panel lines. Relief with no geometry, at real scale"),
    "modpro.toggle_cutters": (None, "Show or hide the active part's cutters (the number is how many it has)"),
    "modpro.apply_cutters": ("Apply Cuts", "Apply every cut to the mesh and delete the cutters. Do it before "
                             "Boolean Cleanup or Quad Cage"),
    "modpro.boolean_cleanup": ("Boolean Cleanup", "After the cuts: weld seams, collapse tiny edges, fix slivers and "
                                                  "normals, dissolve flat splits. The cuts stay live"),
    "modpro.seam_bevel": ("Seam Bevel", "Round the seams where the cuts meet the part. Live: move a cutter and "
                          "the rounding follows"),
    "modpro.quad_cage": ("Quad Cage", "Rebuild a cut part as an all-quad SubD cage that keeps its hard edges "
                         "(support loops or creases)"),
    "modpro.quad_cage_back": ("Back to Design", "Delete the Quad Cage and show the design it was built from"),
    "modpro.pattern_fill": ("Pattern Fill", "Fill the selected faces with a pattern, one of 227 shapes: grids, vents, screws, "
                            "panels. Holes, recesses or relief, as one live cut"),
    "modpro.panel_line_draw@panel_line": ("Panel Line", "Click points on the part: the groove is cut while you draw. Drag "
                                          "a point to move it, click on the line to put one in"),
    "modpro.panel_line_draw|seam=True": ("Seam Line", "Click points on the part: a hairline gap, like two plates side by side. "
                                         "Width, depth and edges in its balloon"),
    "modpro.panel_line_draw|edit=True": ("Edit Line Points", "Open a panel line again: drag its points on the part, put "
                                         "points in, take them out. The groove follows"),
    "modpro.panel_line_draw@panel_rivets": ("Rivet Line", "Click points on the part: a row of rivets along the line, evenly "
                                            "spaced. Size and spacing stay editable"),
    "modpro.panel_line_draw@panel_hatch": ("Hatch", "Click the corners of a panel on the part: a deep, straight gap sets "
                                           "it apart"),
    "modpro.panel_line_from_curve": ("Curve to Panel", "Turn the selected curve into a panel line on the active "
                                     "part"),
    "modpro.emboss@emboss": ("Emboss", "Click on the part: raised text (or the selected logo curve) that hugs "
                             "the surface"),
    "modpro.emboss@engrave": ("Engrave", "Click on the part: text cut into the surface"),
    "modpro.emboss@emboss_logo": ("Emboss Logo", "Raise the selected logo curve on the part's surface"),
    "modpro.section#Cut X": ("Section X", "Live section view across X: see inside the parts (nothing is cut)"),
    "modpro.section#Cut Y": ("Section Y", "Live section view across Y: see inside the parts (nothing is cut)"),
    "modpro.section#Cut Z": ("Section Z", "Live section view across Z: see inside the parts (nothing is cut)"),
    "modpro.section@section_flip": ("Flip Section", "Show the other side of the section view"),
    "modpro.section|action=TOGGLE": ("Show Section", "Show or hide the section view"),
    "modpro.section|action=REMOVE": ("End Section", "Remove the section view (the parts were never cut)"),
    "modpro.section_outline": ("Section Outline", "Turn the section's outline into curves (drawings, profiles, "
                               "a new Sweep)"),
    # ---- Finish -----------------------------------------------------------------------------------------
    "modpro.sharpen": ("Sharpen", "Mark hard edges by angle and add a live bevel, smooth shading and weighted "
                       "normals in one editable step"),
    "modpro.sharpen_step": ("Sharpen Step", "Apply the current Sharpen bevel and sharpen again with a smaller one "
                            "(a second bevel pass)"),
    "modpro.sharpen_clear": ("Clear Sharp", "Clear sharp edges and bevel weights and take the Sharpen modifiers "
                             "off. Start the finish over"),
    "modpro.finish": ("Quick Finish", "One click: angle bevel + Weighted Normal + smooth shading. For simple "
                      "parts; Sharpen gives more control"),
    "modpro.variable_bevel": ("Variable Bevel", "Bevel the selected edges, each with its own width (drag = width, "
                              "E over an edge = its width). Editable"),
    "modpro.vertex_bevel": ("Vertex Bevel", "Round the selected corners: drag = size, wheel = segments"),
    "modpro.clean_bevel": ("Clean + Bevel", "After booleans: apply cuts, weld, dissolve flat faces, then bevel by "
                           "angle with Weighted Normal. One step"),
    "modpro.variable_fillet": ("Variable Fillet", "Round an edge chain with a radius that changes from one end to "
                               "the other (Edit Mode)"),
    "modpro.variable_fillet|clear=True": ("Clear Fillet", "Remove the variable fillet from the selected edges"),
    "modpro.to_fillet": ("To Fillet", "Select a chamfer strip: it becomes a round fillet. Wheel = segments, mouse "
                         "= profile"),
    "modpro.to_chamfer": ("To Chamfer", "Select a fillet / round bevel strip: it becomes one flat chamfer face"),
    "modpro.unchamfer": ("Remove Chamfer", "Unchamfer: remove the selected chamfer or fillet strip: the sides meet again in a "
                         "sharp corner"),
    "modpro.support_loops": ("Support Loops", "Add holding loops beside the hard edges so Subdivision keeps the "
                             "corners crisp. Editable"),
    "modpro.smooth_preview@sm_cage": ("SubD Cage", "Smooth Preview off: see the cage only (like key 1)"),
    "modpro.smooth_preview@sm_both": ("Cage + Smooth", "Smooth Preview with the cage wire on top (like key 2)"),
    "modpro.smooth_preview@sm_smooth": ("SubD Smooth", "Smooth Preview: see the subdivided surface (like key 3)"),
    "modpro.crease_set_new|source=SELECTED": ("Crease Set", "Save the selected edges as a named crease set (kept "
                                              "in the part)"),
    "modpro.crease_set_new|source=HARD": ("Crease Hard", "New crease set from every hard edge of the part"),
    "modpro.crease_set_edit|action=DELETE": ("Delete Set", "Delete the active crease set"),
    "modpro.crease_set_edit|action=ADD": ("Add to Set", "Add the selected edges to the active crease set"),
    "modpro.crease_set_edit|action=REMOVE": ("Remove from Set", "Take the selected edges out of the active crease "
                                             "set"),
    "modpro.crease_set_edit|action=SELECT": ("Select Set", "Select the edges of the active crease set"),
    "modpro.crease_set_edit|action=REFIND": ("Find Set", "Find the active crease set's edges again after edits"),
    "modpro.apply_all": ("Apply Mods", "Apply every modifier of the part (bevels, booleans…) into the mesh"),
    "modpro.shade@flat": ("Shade Flat", "Flat shading on the selected parts (every face shows)"),
    "modpro.shade@smooth": ("Shade Smooth", "Smooth shading on the selected parts, no hard edges. For round or "
                                            "subdivided parts"),
    "modpro.shade@auto": ("Smooth by Angle", "Smooth shading split at hard angles (Blender's Smooth by Angle)"),
    "modpro.add_modifier@mod_bevel": ("Bevel Mod", "Add a Bevel modifier tuned for hard-surface (angle limit, "
                                      "3 segments)"),
    "modpro.add_modifier@mod_subsurf": ("SubD Mod", "Add a Subdivision Surface modifier: the part turns smooth and "
                                                    "round. Use with support loops or creases"),
    "modpro.add_modifier@mod_solidify": ("Solidify", "Add a Solidify modifier: give a surface thickness"),
    "modpro.add_modifier@mod_mirror": ("Mirror Mod", "Add a Mirror modifier (X, clipping on): model one half, see "
                                                     "both"),
    "modpro.add_modifier@mod_array": ("Array", "Add an Array modifier: repeat the part in a line"),
    "modpro.add_modifier@mod_boolean": ("Boolean", "Add a Boolean modifier to cut with another part"),
    "modpro.add_modifier@mod_normals": ("Normals", "Add a Weighted Normal modifier: flat faces stay flat "
                                        "next to bevels"),
    "modpro.auto_seams_uv": ("Auto Seams", "Seams on patch borders and hard edges, unwrap, even texel density, "
                             "pack (0–1 or UDIM). One click UVs"),
    "modpro.auto_uv|method=AUTO": ("Auto UV", "Unwrap the selected parts in one click: seams, unwrap, real-size "
                                   "texel density, pack"),
    "modpro.auto_uv|method=SMART": ("Smart UV", "Blender's Smart UV Project with even texel density. Quick UVs "
                                    "for props"),
    "modpro.auto_uv|method=BOX": ("Box UV", "Box-project UVs (cube mapping). Good for tiling materials"),
    "modpro.uv_checker": ("UV Checker", "Show a checker on the selected parts to see stretching and texel "
                          "density. Click again to remove"),
    "modpro.bake": ("Bake to Low", "Bake the selected high parts onto the active low part: normal map, AO, "
                    "color"),
    "modpro.bake_from_live": ("Bake Live", "Bake a normal map + AO from the Live / sculpt mesh onto this "
                              "retopo. UVs added if missing"),
    "modpro.export@export_glb": ("GLB", "Export GLB for the web, Godot and viewers (selected parts, or all visible)"),
    "modpro.export|preset=FBX_UNITY": ("FBX Unity", "Export FBX set up for Unity (scale, axes, smoothing)"),
    "modpro.export|preset=FBX_UNREAL": ("FBX Unreal", "Export FBX set up for Unreal (scale, axes, smoothing)"),
    "modpro.export@export_stl": ("STL Print", "Export STL for 3D printing (in millimeters)"),
    "modpro.export@export_obj": ("OBJ", "Export OBJ, the universal mesh format"),
    "modpro.export_usd_cage": ("USD Cage", "Export the SubD cage as USD with creases (film pipelines)"),
    "modpro.export_abc_cage": ("Alembic Cage", "Export the SubD cage as Alembic with creases"),
    "modpro.weld@weld": ("Weld Beads", "Weld the selected parts (2–4): a bead along every seam where they meet"),
    "modpro.weld@weld_smooth": ("Smooth Weld", "A smooth weld seam between the selected parts"),
    "modpro.weld@weld_square": ("Square Weld", "A square weld seam between the selected parts"),
    "modpro.decal_place": ("Decal", "Click a face: a decal that hugs it (panel line, vent, warning stripe or your "
                           "image). Wheel = size"),
    # ---- Retopo -----------------------------------------------------------------------------------------
    "modpro.make_live": ("Make Live", "Make the active part the Live surface: new quads and moved vertices stick "
                         "to it. Step 1 of retopology"),
    "modpro.quad_draw": ("Quad Draw", "Draw clean quads over the Live surface: click dots, Shift = quad, Ctrl = "
                         "loop, F = patch. Step 2 of retopology"),
    "modpro.retopo_relax": ("Relax", "Even out the retopo mesh and stick it back onto the Live surface"),
    "modpro.stick_to_live": ("Stick", "Drop the selected parts onto the Live surface (closest point)"),
    "modpro.edit_edge_flow": ("Edge Flow", "Make the selected loops follow the curvature around them. Editable"),
    "modpro.patch_pattern_modal": ("Patch Fill", "Mouse by a hole: fill it with quads and wheel through layouts "
                                   "(grid, 1, 2 or 3 poles)"),
    "modpro.auto_quads": ("Auto Quads", "One click from a dense sculpt or scan to clean quads: face "
                          "count, hard edges, symmetry"),
    "modpro.smart_retopo": ("Smart Retopo", "Rebuild a designed part as even quads that follow its shape. Design "
                            "first, topology later"),
    "modpro.clean_to_quads": ("Clean to Quads", "Light cleanup in place: weld, dissolve flat leftovers, pair "
                              "triangles into quads"),
    "modpro.check_mesh": ("Check Mesh", "Find n-gons, triangles, poles, non-manifold, flipped normals and loose "
                          "parts, with Select buttons"),
    "modpro.topo_guide": ("Topo Guide", "Grade the mesh for Subdivision (A–F) and mark what to fix in the view: "
                          "poles, missing support loops"),
    "modpro.topo_guide_report": ("Topo Report", "The Topology Guide's report: each problem explained, with Select "
                                 "buttons"),
    "modpro.qc_run": ("Studio QC", "Check against a studio profile (game prop, film hero, creature): UVs, n-gons, "
                      "naming, poly budget"),
    "modpro.mirror_topology": ("Mirror by ID", "Copy the +X half onto −X through the topology: vertex order and "
                               "count stay the same"),
    "modpro.topo_lock": ("Lock Topo", "Warn as soon as an edit changes the vertex count or order (blend-shape "
                         "safe). Click again to unlock"),
    "modpro.transfer_by_id": ("Transfer by ID", "Copy vertex positions from the other selected mesh with the same "
                              "vertex order"),
    "modpro.sheet_open": ("Model Sheet", "Open the model sheet's split editor (or add a sheet). Same as Measure › "
                          "Edit Sheet"),
    # ---- Measure ----------------------------------------------------------------------------------------
    "modpro.ruler": ("Ruler", "Drag to measure distances and angles anywhere (Blender's ruler)"),
    "modpro.set_real_size": ("Exact Size", "Type the real size of the part: it is scaled to match (bevels keep "
                             "their look)"),
    "modpro.size_reference": ("Human Scale", "Show or hide a 1.75 m person at the 3D cursor to judge size (never "
                              "rendered)"),
    "modpro.scale_check": ("Scale Check", "Find parts with unapplied or mirrored scale, odd sizes, or bevels bigger "
                           "than the part"),
    "modpro.ref_add": ("Add Photos", "Add photo references or blueprints: names with front, side, top… go on "
                       "their axis"),
    "modpro.sheet_add": ("Add Sheet", "Drop one model sheet: the views are found, split and placed on their axis "
                         "planes at the 3D cursor"),
    "modpro.sheet_edit": ("Edit Sheet", "Split editor: drag corners, pick each box's view, move the Top/Bottom "
                          "bars"),
    "modpro.sheet_scale": ("Sheet Scale", "Scale the sheet (and the meshes built on it). Alt: the sheet only"),
    "modpro.sheet_toggle": ("Show Sheet", "Show or hide the model sheet in this viewport only"),
    "modpro.sheet_pick": ("Sheet to Scale", "Click two points of a known length on the sheet and type it: the "
                          "sheet gets real size"),
    "modpro.sheet_build_on": ("Follow Sheet", "The selected meshes follow the sheet when it scales"),
    "modpro.sheet_bake_scale": ("Bake Scale", "Apply the sheet's scale to the meshes built on it (History and "
                                "bevels follow)"),
    "modpro.maya_keys": ("Maya Keys", "Use Maya-style keys: Q/W/E/R, 1/2/3 smooth preview, Alt navigation, F "
                         "frame. Click again to revert"),
    # ---- Edit -------------------------------------------------------------------------------------------
    "modpro.edit_mesh": ("Edit Mesh", "Enter Edit Mode on the part (Tab). Its edits are kept in the History"),
    "modpro.extrude": ("Extrude", "Pull the selected faces out along their normal (edges and vertices straight "
                       "up). Editable step"),
    "modpro.inset": ("Inset", "Inset the selected faces (negative depth pushes them in). Editable step"),
    "modpro.smart_inset": ("Smart Inset", "Inset that never folds over itself. Mouse = thickness, Ctrl = depth, "
                           "B or I = individual / region, O = outset"),
    "modpro.bevel": ("Bevel", "Bevel the selected edges (or vertices). Editable step"),
    "modpro.bridge": ("Bridge", "Faces between two selected border loops: segments, twist, smoothness. Editable "
                      "History step"),
    "modpro.step|op=BRIDGE": ("Bridge", "Faces between two selected border loops, kept as a History step (the same "
                              "as Bridge)"),
    "modpro.step|op=GRID_FILL": ("Grid Fill", "Fill the selected border loop with a grid of quads"),
    "modpro.step|op=FILL": ("Fill", "Fill the selected border with faces (Blender's Fill)"),
    "modpro.step|op=SUBDIVIDE": ("Subdiv", "Subdivide the selected faces or edges (Blender's Subdivide)"),
    "modpro.step|op=SMOOTH_SUB": ("Smooth Subdiv", "Subdivide the selection and smooth it"),
    "modpro.step|op=MERGE": ("Merge Center", "Merge the selected vertices at their center"),
    "modpro.step|op=DISSOLVE": ("Planar Dissolve", "Dissolve the edges between flat faces (cleans cut leftovers)"),
    "modpro.step|op=QUADS": ("Tris to Quads", "Pair the selected triangles into quads"),
    "modpro.spin": ("Spin", "Spin the selected profile around an axis (a lathe in Edit Mode). Editable step"),
    "modpro.bend_face": ("Bend Face", "Fold faces around an edge: click the edge, drag the angle"),
    "modpro.modal_seam": ("Hover Mark", "Hover edges to mark seams, sharps, creases or bevel weights. Click = mark, "
                          "Shift+click = clear"),
    "modpro.multicut": ("Multi-Cut", "Click edges to cut across faces · Ctrl+click inserts an edge loop"),
    "modpro.quick_loops": ("Quick Loops", "Hover an edge, wheel = how many loops, move = their spacing"),
    "modpro.smart_slide": ("Smart Slide", "Hover an edge and drag: a new loop offset from it along the surface"),
    "modpro.circularize": ("Circularize", "Turn the selected faces (e.g. a 3×3 square) into a perfect circle with "
                           "clean wires. Before a round hole"),
    "modpro.circle": ("Loop Circle", "Turn the selected loop (or a face selection's border) into a perfect circle"),
    "modpro.hole": ("Hole", "A round hole in the selected faces: margin, rim and depth stay adjustable"),
    "modpro.flatten": ("Flatten", "Put the selected vertices on one plane (best fit, or the same X, Y or Z)"),
    "modpro.straighten": ("Straighten", "Put the selected edge path on a straight line"),
    "modpro.relax": ("Relax", "Even out the spacing of the selected vertices while keeping the shape"),
    "modpro.resample": ("Resample", "Change how many segments a rounded edge has, keeping its shape"),
    "modpro.slide_merge": ("Slide Merge", "Drag a vertex onto another one: they merge, neighbours slide along"),
    "modpro.target_weld": ("Target Weld", "Click a vertex (or edge), then the target: they merge exactly at the "
                           "target"),
    "modpro.surface_edges": ("Edge Surface", "Make faces from the selected edges: two open chains become a sheet"),
    "modpro.copy_into#Copy Into": ("Copy Into", "Copy the selected geometry into another part, in place, with its "
                                   "materials"),
    "modpro.copy_into#Move Into": ("Move Into", "Move the selected geometry into another part, in place"),
    "modpro.split_loose": ("Split Loose", "Make a separate part of every loose piece, each with its own origin"),
    "modpro.bevel_weight#Bevel Weight": ("Bevel Weight", "Give the selected edges bevel weight (a Weight-limited "
                                         "Bevel rounds only these)"),
    "modpro.bevel_weight#Clear Weight": ("Clear Weight", "Remove bevel weight from the selected edges"),
    "modpro.panel_line": ("Panel Edges", "A recessed panel groove along the selected edges"),
    "modpro.select_sharp": ("Sharp by Angle", "Select edges sharper than the angle and mark them sharp"),
    "modpro.mark_edges|kind=SHARP": ("Mark Sharp", "Mark the selected edges sharp (shading splits there)"),
    "modpro.mark_edges|kind=CREASE": ("Mark Crease", "Crease the selected edges: Subdivision keeps them sharp. Softness in the balloon rounds them, live"),
    "modpro.mark_edges|kind=SEAM": ("Mark Seam", "Mark the selected edges as UV seams: where the UVs split when you "
                                                 "unwrap"),
    "modpro.mark_edges|clear=True,kind=SHARP": ("Clear Sharp", "Clear sharp from the selected edges"),
    "modpro.mark_edges|clear=True,kind=CREASE": ("Clear Crease", "Clear crease from the selected edges"),
    "modpro.mark_edges|clear=True,kind=SEAM": ("Clear Seam", "Clear UV seams from the selected edges"),
    "modpro.symmetrize|axis=X,positive=True": ("+X → −X", "Symmetrize: copy the +X side onto −X"),
    "modpro.symmetrize|axis=Y,positive=True": ("+Y → −Y", "Symmetrize: copy the +Y side onto −Y"),
    "modpro.symmetrize|axis=Z,positive=True": ("+Z → −Z", "Symmetrize: copy the +Z side onto −Z"),
    "modpro.symmetrize|axis=X,positive=False": ("−X → +X", "Symmetrize: copy the −X side onto +X"),
    "modpro.symmetrize|axis=Y,positive=False": ("−Y → +Y", "Symmetrize: copy the −Y side onto +Y"),
    "modpro.symmetrize|axis=Z,positive=False": ("−Z → +Z", "Symmetrize: copy the −Z side onto +Z"),
    "modpro.auto_symmetry": ("Auto Mirror", "Symmetrize in one step: keep the half facing the camera, bisect, mirror "
                                            "and weld"),
    "modpro.cleanup": ("Clean Up Mesh", "Fix black or overlapping faces: merge doubles, delete zero-area faces, "
                       "fix normals"),
    "modpro.dynamic_duplicate": ("Copy Array", "Dynamic Duplicate: a Shift+D that stays editable: drag = place, wheel = count, "
                                 "Ctrl+wheel = radial"),
    "modpro.live_all_tools": ("Live Tools", "Every move, rotate, extrude and slide keeps vertices on the Live "
                              "surface. Click again to stop"),
    "modpro.live_stick_selection": ("Stick to Live", "Put the selected vertices on the Live surface now"),
    "modpro.soft_select": ("Soft Selection", "Soft selection on / off: moves fade out around the selection. In Edit "
                                             "Mode hold B and drag = radius"),
    "modpro.append_polygon": ("Append Polygon", "Click a border edge, then points: Enter builds the face"),
    # ---- Deform -----------------------------------------------------------------------------------------
    "modpro.deform@bend": ("Bend", "Bend the part around its axis with a live Bend deformer (the angle stays "
                                   "adjustable)"),
    "modpro.deform@taper": ("Taper", "Taper the part with a live deformer: one end narrower than the other"),
    "modpro.deform@twist": ("Twist", "Twist the part around its axis with a live deformer"),
    "modpro.deform@stretch": ("Stretch", "Squash and stretch the part along an axis with a live deformer"),
    "modpro.conform": ("Conform", "Press the selected parts or decals onto the active part's surface"),
    "modpro.lattice": ("Lattice", "Add a lattice cage around the part: move its points to deform"),
    "modpro.radial_array": ("Radial Array", "Repeat the part in a circle (bolts around a wheel)"),
    # ---- Origin -----------------------------------------------------------------------------------------
    "modpro.attach": ("Attach", "Place the selected part on another surface: it follows the mouse, standing on "
                      "the normal"),
    "modpro.blend_detail|skirt=False": ("Blend Detail", "Make the selected parts grow out of the surface under them "
                                        "with no seam"),
    "modpro.blend_detail|skirt=True": ("Blend + Skirt", "Blend Detail with a skirt that fills the gap at the base"),
    "modpro.origin@o_point": ("Exact Point", "Put the origin on an exact bounding-box point"),
    "modpro.cursor@o_center": ("Cursor Center", "Put the 3D cursor at the middle of the part"),
    "modpro.cursor@o_base": ("Cursor Base", "Put the 3D cursor at the middle of the part's bottom"),
    "modpro.cursor@o_top": ("Cursor Top", "Put the 3D cursor at the middle of the part's top"),
    "modpro.cursor@o_cursor": ("Cursor Origin", "Put the 3D cursor on the part's origin"),
    "modpro.cursor@o_sel": ("Cursor to Sel.", "Put the 3D cursor on the selection"),
    "modpro.cursor@o_world": ("Cursor World", "Put the 3D cursor back at the world center"),
    "modpro.cursor@o_point": ("Cursor Point", "Put the 3D cursor on an exact bounding-box point"),
    "modpro.align|action=TO_CURSOR": ("Part to Cursor", "Move the part to the 3D cursor"),
    "modpro.align|action=DROP": ("Drop to Floor", "Drop the part so it rests on the floor (Z = 0)"),
    "modpro.align|action=ORIENT": ("Orient to Face", "Turn the part's own axes to follow the selected face (Z = its "
                                                     "normal); the mesh doesn't move. Edit Mode"),
    "modpro.align|action=RESET_ROT": ("Clear Rotation", "Clear the part's rotation (stand it up straight)"),
    "modpro.align|action=APPLY_SCALE": ("Apply Scale", "Apply the part's scale (bevels and modifiers behave again)"),
    "modpro.align|action=APPLY_ROT": ("Apply Rotation", "Apply the part's rotation"),
    "modpro.face_to_face": ("Face to Face", "Snap a part onto another, face to face: select both parts, click a "
                            "face on the part to move, then one on the target. Gap and Spin after"),
    "modpro.distribute|axis=X": ("Distribute X", "Space the selected parts evenly along X (the ends stay)"),
    "modpro.distribute|axis=Y": ("Distribute Y", "Space the selected parts evenly along Y (the ends stay)"),
    "modpro.distribute|axis=Z": ("Distribute Z", "Space the selected parts evenly along Z (the ends stay)"),
    # ---- Display ----------------------------------------------------------------------------------------
    "modpro.tour": ("Take the Tour", "A walk through the panel, tab by tab. Or what's new"),
    "modpro.shortcut_sheet": ("Shortcut Sheet", "Every Mako key on one sheet (hold ? or F1 over the 3D view)"),
    "modpro.shortcuts": ("Edit Keys", "See and change every Mako shortcut"),
    "modpro.bug_report": ("Report a Bug", "Copy your system info and Mako's last errors to the clipboard for a "
                          "bug report"),
    "modpro.feedback": ("Contact Us", "Send feedback: tell us about a bug, an idea or something confusing; you see everything "
                        "before it is sent"),
    "modpro.check_update": ("Updates", "Look for a newer Mako now (needs Allow Online Access)"),
    "wm.call_menu|name=MODPRO_MT_profiles": ("Profiles", "Saved favorites, tab order, panel look and keys: switch "
                                             "or save one"),
    "modpro.look_cycle": ("Viewport Look", "Cycle the viewport look: clay + cavity → glossy → curvature → your "
                          "shading"),
    "modpro.subd_preview": ("SubD Preview", "Smooth Preview with the cage wire and creases: Alt+1 cage · Alt+2 "
                            "both · Alt+3 smooth"),
    "modpro.reset_panel_layout": ("Reset Layout", "Put the Mako panel back as it came: docked right, nothing "
                                  "floating"),
    "modpro.reset_section_order": ("Reset Order", "Put the panel's sections back in their original order"),
    "modpro.studio": ("Studio Light", "Light the selected parts like a product photo: 3 soft lights, a backdrop "
                      "and a camera"),
    "modpro.studio|look=GREY": ("Studio Grey", "Light the selected parts like a product photo (grey backdrop)"),
    "modpro.studio|look=DARK": ("Studio Dark", "Product-photo lights on a dark backdrop"),
    "modpro.studio|look=WHITE": ("Studio White", "Product-photo lights on a white backdrop"),
}
for _k, _th in (("MONO", "Mako Mono"), ("MIDNIGHT", "Midnight"), ("OBSIDIAN", "Obsidian"), ("GRAPHITE", "Graphite"), ("SMOKE", "Smoke"),
                ("STEEL", "Steel"), ("INK", "Ink")):
    TIPS[f"modpro.mako_theme|theme={_k}"] = (_th, f"Give Blender's whole interface the dark {_th} theme")
TIPS["modpro.mako_theme|theme=DEFAULT"] = ("Blender", "Back to Blender's own theme")
for _m, _w in (("CENTER", "the middle of its bounding box"), ("BASE", "the middle of its bottom"),
               ("TOP", "the middle of its top"), ("CURSOR", "the 3D cursor"), ("SELECTION", "the selection"),
               ("WORLD", "the world center")):
    TIPS[f"modpro.origin|mode={_m}"] = (None, f"Put the part's origin at {_w} (the part doesn't move)")
for _ax in "XYZ":
    for _m, _nm, _w in (("MIN", "Min", "low side"), ("CENTER", "Mid", "center"), ("MAX", "Max", "high side"),
                        ("ON_MIN", "Before", "place them just before it"), ("ON_MAX", "After",
                                                                            "place them just after it")):
        _what = (f"line up their {_w} with the active part's" if not _m.startswith("ON") else _w)
        TIPS[f"modpro.align_to|axis={_ax},mode={_m}"] = (
            f"{_ax} {_nm}", f"Align the selected parts to the active part on {_ax}: {_what}")

# words people type that the names don't contain (purpose words, other apps' terms). Search only: these are never
# shown in the panel.
SYNONYMS = {
    "modpro.draw_cutter": "hole cut boolean cutter boxcutter box cutter difference carve pocket recess",
    "modpro.instant_cut": "hole cut boolean quick cut slot punch through",
    "modpro.add_cutter": "hole boolean cutter difference bore",
    "modpro.edge_cutter": "round edge bevel boolean chamfer edge",
    "modpro.hole": "hole round hole drill bore circle opening",
    "modpro.circularize": "round hole circle loop looptools",
    "modpro.boolean_cleanup": "clean boolean cleanup fix mesh weld doubles slivers tidy",
    "modpro.clean_bevel": "clean boolean bevel finish",
    "modpro.cleanup": "clean fix mesh doubles merge by distance black faces normals",
    "modpro.clean_to_quads": "clean triangles quads tris to quads",
    "modpro.sharpen": "sharpen hard edges bevel weight weighted normals finish hardops csharp ssharp",
    "modpro.sharpen_step": "step second bevel pass sharpen",
    "modpro.draw_cutter_repeat": "repeat cut again stamp",
    "modpro.bevel_width": "bevel width size round edge all parts",
    "modpro.strip_width": "chamfer fillet strip width wider narrower",
    "modpro.smart_menu": "menu context quick menu",
    "modpro.sharpen_clear": "clear sharp reset unsharpen",
    "modpro.finish": "finish auto smooth weighted normals bevel",
    "modpro.variable_bevel": "round edge bevel chamfer fillet width",
    "modpro.vertex_bevel": "round corner vertex bevel",
    "modpro.bevel": "round edge chamfer fillet",
    "modpro.to_fillet": "round edge fillet chamfer to round meshmachine",
    "modpro.to_chamfer": "flat bevel chamfer",
    "modpro.unchamfer": "unbevel remove bevel unfuse sharp corner meshmachine",
    "modpro.variable_fillet": "round edge fillet radius",
    "modpro.support_loops": "holding loops support edges subd crisp corners control loops",
    "modpro.quad_cage": "retopo quads subd cage boolean to quads hard surface subdivision",
    "modpro.auto_quads": "retopo retopology auto retopo zremesh zremesher quad remesher quadriflow remesh quads",
    "modpro.smart_retopo": "retopo retopology remesh quads",
    "modpro.quad_draw": "retopo retopology quad draw draw quads maya topology",
    "modpro.make_live": "retopo live surface make live snap shrinkwrap",
    "modpro.retopo_relax": "retopo relax smooth",
    "modpro.patch_pattern_modal": "retopo fill hole patch grid fill quads",
    "modpro.edit_edge_flow": "edge flow loops curvature maya",
    "modpro.check_mesh": "check validate errors ngons poles non-manifold clean",
    "modpro.topo_guide": "topology check subd grade poles support loops",
    "modpro.topo_guide_report": "topology report check",
    "modpro.qc_run": "quality check qc validate studio",
    "modpro.multicut": "knife multi-cut multicut cut loop edge loop maya",
    "modpro.quick_loops": "loop cut edge loops insert loops",
    "modpro.smart_slide": "offset edge loop slide",
    "modpro.smart_inset": "inset faces offset border thickness overlap outset",
    "modpro.inset": "inset faces offset",
    "modpro.extrude": "extrude pull push",
    "modpro.bridge": "bridge connect loops",
    "modpro.soft_select": "soft selection proportional falloff",
    "modpro.target_weld": "merge weld snap vertex",
    "modpro.slide_merge": "merge drag vertex",
    "modpro.panel_line_draw": "panel line groove seam rivet",
    "modpro.panel_line": "panel line groove",
    "modpro.emboss": "text logo emboss engrave lettering",
    "modpro.section": "section cut slice view inside cross section clipping",
    "modpro.mark_edges": "mark sharp crease seam clear",
    "modpro.auto_seams_uv": "uv unwrap seams texel density pack udim",
    "modpro.auto_uv": "uv unwrap",
    "modpro.uv_checker": "uv checker texel stretch",
    "modpro.bake": "bake normal map ao high low",
    "modpro.bake_from_live": "bake normal map ao sculpt retopo",
    "modpro.export": "export fbx obj glb gltf stl game engine unity unreal godot print",
    "modpro.sdf_blend": "blend melt clay metaball smooth union",
    "modpro.lathe": "lathe revolve spin screw",
    "modpro.loft": "loft surface rails skin",
    "modpro.sweep": "sweep profile extrude along curve beam",
    "modpro.curve_array": "array along curve chain",
    "modpro.radial_array": "radial array circular array polar",
    "modpro.lattice": "lattice cage deform ffd",
    "modpro.sheet_add": "model sheet reference blueprint image front side top",
    "modpro.ref_add": "reference image photo blueprint",
    "modpro.ruler": "measure ruler distance angle",
    "modpro.set_real_size": "size dimensions real scale",
    "modpro.mirror_topology": "mirror topology symmetry vertex order",
    "modpro.symmetrize": "symmetry mirror symmetrize",
    "modpro.auto_symmetry": "symmetry mirror bisect",
    "modpro.dynamic_duplicate": "duplicate copy array instance",
    "modpro.tour": "help start tutorial onboarding getting started",
    "modpro.decal_place": "decal sticker label",
    "modpro.lib_part": "part bolt screw nut rivet fastener hardware vent slot spring metric m3 m4 m5 m6 m8 m10 m12 m16",
    "modpro.lib_material": "material color paint shader metal plastic glass rubber wear dirt",
    "modpro.kit_save": "kit save asset library my parts reuse",
    "modpro.kit_add": "kit asset library my parts insert",
}

LAYOUT = {
    "criar": [
        ("Primitives", ["modpro.add@cube", "modpro.add@cylinder", "modpro.add@sphere", "modpro.add@plane",
                        "modpro.add@torus"]),
        # "Parts": the one home of the parts, with M sizes
        ("Parts", ["modpro.lib_part@bolt", "modpro.lib_part@nut", "modpro.lib_part@rivet", "modpro.lib_part@vent",
                   "modpro.lib_part@slot", "modpro.lib_part@spring"]),
        ("Functional parts", ["modpro.asset|kind=HINGE", "modpro.asset|kind=LATCH", "modpro.asset|kind=HANDLE", "modpro.asset|kind=PISTON",
                              "modpro.asset|kind=CAP", "modpro.asset|kind=WHEEL", "modpro.asset|kind=GRILLE", "modpro.asset|kind=LIGHT",
                              "modpro.asset|kind=SEAT", "modpro.asset|kind=STICK", "modpro.asset|kind=CONSOLE"]),
        ("Draw a shape", ["modpro.draw_shape@draw_shape", "modpro.draw_shape#Rectangle", "modpro.draw_shape#Circle",
                          "modpro.draw_shape@shape_ngon", "modpro.draw_shape#Ellipse", "modpro.draw_shape#Star",
                          "modpro.draw_shape#Freehand", "modpro.draw_shape@shape_text"]),
        ("Splines", ["modpro.draw_shape@shape_line", "modpro.draw_shape@shape_arc", "modpro.draw_shape@shape_helix",
                     "modpro.draw_shape#Spline Rectangle", "modpro.draw_shape#Spline Circle",
                     "modpro.draw_shape#Spline Ellipse", "modpro.draw_shape#Spline Star",
                     "modpro.draw_shape#Spline Freehand"]),
        ("SDF Blend", ["modpro.sdf_blend", "modpro.sdf_part", "modpro.sdf_apply", "modpro.sdf_bake"]),
    ],
    "curvas": [
        ("Curves", ["modpro.add@c_circle", "modpro.add@c_line", "modpro.add@c_rect", "modpro.add@c_poly"]),
        ("Lathe & Loft", ["modpro.lathe", "modpro.loft"]),
        ("Sweep a profile", ["modpro.sweep@sweep_tube", "modpro.sweep@sweep_beam", "modpro.sweep@sweep_l",
                             "modpro.sweep@sweep_u", "modpro.sweep@sweep_rail", "modpro.sweep@sweep_custom",
                             "modpro.sweep#Groove V", "modpro.sweep#Groove U"]),
        ("Along a curve", ["modpro.curve_array", "modpro.pipe_draw", "modpro.pipe", "modpro.cable_draw",
                           "modpro.cable_add"]),
        ("Extras", ["modpro.sweep@sweep_molding", "modpro.sweep@sweep_seal"]),
    ],
    "cortes": [
        ("Draw a cut", ["modpro.draw_cutter", "modpro.draw_cutter_repeat", "modpro.instant_cut", "modpro.edge_cutter", "modpro.curve_cutter"]),
        ("Cutters", ["modpro.add_cutter@cut_box", "modpro.add_cutter@cut_cyl", "modpro.add_cutter@cut_slot",
                     "modpro.add_cutter@cut_sphere", "modpro.selected_to_cutters", "modpro.draw_cutter_adjust",
                     "modpro.toggle_cutters|everything=False", "modpro.toggle_cutters|everything=True",
                     "modpro.cuts_in_edit", "modpro.apply_cutters"]),
        ("Work on the cut", ["modpro.round_cut", "modpro.cuts_into_mesh"]),
        ("Clean up", ["modpro.boolean_cleanup", "modpro.seam_bevel", "modpro.quad_cage", "modpro.quad_cage_back"]),
        ("Text & logo", ["modpro.emboss@emboss", "modpro.emboss@engrave", "modpro.emboss@emboss_logo"]),
        ("Section view", ["modpro.section#Cut X", "modpro.section#Cut Y", "modpro.section#Cut Z",
                          "modpro.section@section_flip", "modpro.section|action=TOGGLE", "modpro.section_outline",
                          "modpro.section|action=REMOVE"]),
    ],
    "acabamento": [
        ("Face grid", ["modpro.face_grid@face_grid", "modpro.face_grid@face_grid_edit", "modpro.save_stencil"]),
        ("Panels", ["modpro.plating", "modpro.auto_panels"]),
        ("Repeat & move", ["modpro.radial_around", "modpro.curve_array", "modpro.hinge"]),
        ("Stencils", ["modpro.stencil_library", "modpro.pattern_fill", "modpro.edge_kit"]),
        ("Surface", ["modpro.surface_grip", "modpro.tone|kind=LIGHT", "modpro.tone|kind=MID", "modpro.tone|kind=DARK"]),
        ("Panel lines", ["modpro.panel_line_draw@panel_line", "modpro.panel_line_draw|seam=True", "modpro.panel_line_draw@panel_rivets",
                    "modpro.panel_line_draw@panel_hatch", "modpro.panel_line_draw|edit=True", "modpro.panel_line_from_curve"]),
        ("Sharpen", ["modpro.sharpen", "modpro.sharpen_step", "modpro.sharpen_clear", "modpro.finish"]),
        ("Bevel & fillet", ["modpro.variable_bevel", "modpro.bevel_width", "modpro.vertex_bevel", "modpro.clean_bevel",
                            "modpro.to_fillet", "modpro.to_chamfer", "modpro.unchamfer", "modpro.strip_width", "modpro.variable_fillet",
                            "modpro.variable_fillet|clear=True"]),
        ("Creases", ["modpro.crease_set_new|source=SELECTED", "modpro.crease_set_new|source=HARD",
                     "modpro.crease_set_edit|action=SELECT", "modpro.crease_set_edit|action=ADD",
                     "modpro.crease_set_edit|action=REMOVE", "modpro.crease_set_edit|action=REFIND",
                     "modpro.crease_set_edit|action=DELETE"]),
        ("SubD", ["modpro.support_loops", "modpro.smooth_preview@sm_cage", "modpro.smooth_preview@sm_both",
                  "modpro.smooth_preview@sm_smooth"]),
        ("Shading", ["modpro.shade@auto", "modpro.shade@smooth", "modpro.shade@flat"]),
        ("Add modifier", ["modpro.add_modifier@mod_bevel", "modpro.add_modifier@mod_normals",
                          "modpro.add_modifier@mod_subsurf", "modpro.add_modifier@mod_mirror",
                          "modpro.add_modifier@mod_solidify", "modpro.add_modifier@mod_array",
                          "modpro.add_modifier@mod_boolean", "modpro.apply_all"]),
        ("UV & bake", ["modpro.auto_seams_uv", "modpro.auto_uv|method=AUTO", "modpro.auto_uv|method=SMART",
                       "modpro.auto_uv|method=BOX", "modpro.uv_checker", "modpro.bake", "modpro.bake_from_live"]),
        ("Export", ["modpro.bake_final", "modpro.export@export_glb", "modpro.export|preset=FBX_UNITY", "modpro.export|preset=FBX_UNREAL",
                    "modpro.export@export_obj", "modpro.export@export_stl", "modpro.export_usd_cage",
                    "modpro.export_abc_cage"]),
        ("Extras", ["modpro.weld@weld", "modpro.weld@weld_smooth", "modpro.weld@weld_square",
                    "modpro.decal_place", "modpro.studio"]),
    ],
    "retopo": [
        ("Draw by hand", ["modpro.make_live", "modpro.quad_draw", "modpro.retopo_relax", "modpro.stick_to_live",
                          "modpro.edit_edge_flow", "modpro.patch_pattern_modal"]),
        ("Automatic", ["modpro.auto_quads", "modpro.smart_retopo", "modpro.clean_to_quads"]),
        ("Check", ["modpro.check_mesh", "modpro.topo_guide", "modpro.topo_guide_report", "modpro.qc_run"]),
        ("Rig-ready", ["modpro.mirror_topology", "modpro.topo_lock", "modpro.transfer_by_id"]),
    ],
    "medida": [
        ("Measure", ["modpro.ruler", "modpro.set_real_size", "modpro.size_reference", "modpro.scale_check"]),
    ],
    "editar": [
        ("Model", ["modpro.edit_mesh", "modpro.extrude", "modpro.inset", "modpro.smart_inset", "modpro.bevel",
                   "modpro.bridge", "modpro.step|op=GRID_FILL", "modpro.step|op=FILL", "modpro.spin",
                   "modpro.bend_face", "modpro.append_polygon", "modpro.dynamic_duplicate"]),
        ("Cut & loops", ["modpro.multicut", "modpro.quick_loops", "modpro.smart_slide", "modpro.step|op=SUBDIVIDE",
                         "modpro.step|op=SMOOTH_SUB"]),
        ("Shape", ["modpro.circularize", "modpro.circle", "modpro.hole", "modpro.flatten", "modpro.straighten",
                   "modpro.relax"]),
        ("Merge & clean", ["modpro.target_weld", "modpro.slide_merge", "modpro.step|op=MERGE",
                           "modpro.step|op=DISSOLVE", "modpro.step|op=QUADS", "modpro.cleanup", "modpro.resample"]),
        ("Edges", ["modpro.mark_edges|kind=SHARP", "modpro.mark_edges|kind=CREASE", "modpro.mark_edges|kind=SEAM",
                   "modpro.mark_edges|clear=True,kind=SHARP", "modpro.mark_edges|clear=True,kind=CREASE",
                   "modpro.mark_edges|clear=True,kind=SEAM", "modpro.select_sharp", "modpro.modal_seam",
                   "modpro.bevel_weight#Bevel Weight", "modpro.bevel_weight#Clear Weight", "modpro.panel_line"]),
        ("Symmetry", ["modpro.auto_symmetry", "modpro.symmetrize|axis=X,positive=True",
                      "modpro.symmetrize|axis=Y,positive=True", "modpro.symmetrize|axis=Z,positive=True",
                      "modpro.symmetrize|axis=X,positive=False", "modpro.symmetrize|axis=Y,positive=False",
                      "modpro.symmetrize|axis=Z,positive=False"]),
        ("Parts", ["modpro.copy_into#Copy Into", "modpro.copy_into#Move Into", "modpro.split_loose",
                   "modpro.surface_edges"]),
        ("Live surface", ["modpro.soft_select", "modpro.live_all_tools", "modpro.live_stick_selection"]),
        # Quick Bridge (modpro.step op=BRIDGE) is the same History step as Bridge. It stays registered (saved
        # favorites, the E pie) but has no tile of its own
    ],
    "deformar": [
        ("Deform", ["modpro.deform@bend", "modpro.deform@taper", "modpro.deform@twist", "modpro.deform@stretch"]),
        ("Cage & conform", ["modpro.lattice", "modpro.conform"]),
        ("Repeat", ["modpro.radial_array"]),
    ],
    "origem": [
        ("Origin", ["modpro.origin|mode=CENTER", "modpro.origin|mode=BASE", "modpro.origin|mode=TOP",
                    "modpro.origin|mode=CURSOR", "modpro.origin|mode=SELECTION", "modpro.origin|mode=WORLD",
                    "modpro.origin@o_point"]),
        ("3D Cursor", ["modpro.cursor@o_center", "modpro.cursor@o_base", "modpro.cursor@o_top",
                       "modpro.cursor@o_cursor", "modpro.cursor@o_sel", "modpro.cursor@o_world",
                       "modpro.cursor@o_point"]),
    ],
    "visual": [
        ("Help", ["modpro.tour", "modpro.shortcut_sheet", "modpro.shortcuts", "modpro.bug_report",
                  "modpro.feedback", "modpro.check_update"]),
        ("View", ["modpro.look_cycle", "modpro.subd_preview", "modpro.smart_menu", "modpro.maya_keys",
                  "wm.call_menu|name=MODPRO_MT_profiles"]),
        ("Timelapse", ["modpro.timelapse_record", "modpro.timelapse_video", "modpro.timelapse_settings"]),
        ("Studio light", ["modpro.studio|look=GREY", "modpro.studio|look=DARK", "modpro.studio|look=WHITE"]),
        ("Blender theme", [f"modpro.mako_theme|theme={t_}" for t_ in ("MONO", "MIDNIGHT", "OBSIDIAN", "GRAPHITE", "SMOKE", "STEEL",
                                                                       "INK", "DEFAULT")]),
        ("Panel", ["modpro.reset_panel_layout", "modpro.reset_section_order"]),
    ],
}

PINNED = {
    "criar": ["modpro.add@cube", "modpro.add@cylinder", "modpro.add@sphere", "modpro.add@plane", "modpro.add@torus",
              "modpro.draw_shape@draw_shape", "modpro.draw_shape#Rectangle", "modpro.draw_shape#Circle",
              "modpro.lib_part@bolt", "modpro.lib_part@rivet", "modpro.sdf_blend"],
    "curvas": ["modpro.add@c_circle", "modpro.add@c_line", "modpro.lathe", "modpro.loft", "modpro.sweep@sweep_tube",
               "modpro.sweep@sweep_beam", "modpro.curve_array", "modpro.pipe_draw", "modpro.cable_draw",
               "modpro.add@c_rect", "modpro.pipe"],
    "cortes": ["modpro.draw_cutter", "modpro.instant_cut", "modpro.add_cutter@cut_box", "modpro.add_cutter@cut_cyl",
               "modpro.boolean_cleanup", "modpro.quad_cage", "modpro.edge_cutter", "modpro.apply_cutters",
               "modpro.round_cut", "modpro.cuts_into_mesh", "modpro.toggle_cutters|everything=False"],
    "acabamento": ["modpro.face_grid@face_grid", "modpro.stencil_library", "modpro.pattern_fill", "modpro.panel_line_draw@panel_line", "modpro.sharpen",
                   "modpro.variable_bevel", "modpro.vertex_bevel", "modpro.to_fillet", "modpro.to_chamfer",
                   "modpro.sharpen_step", "modpro.unchamfer", "modpro.clean_bevel",
                   "modpro.support_loops", "modpro.auto_seams_uv", "modpro.sharpen_clear"],
    "retopo": ["modpro.quad_draw", "modpro.make_live", "modpro.retopo_relax", "modpro.edit_edge_flow",
               "modpro.patch_pattern_modal", "modpro.auto_quads", "modpro.smart_retopo", "modpro.check_mesh",
               "modpro.topo_guide", "modpro.clean_to_quads", "modpro.stick_to_live"],
    "origem": ["modpro.origin|mode=CENTER", "modpro.origin|mode=BASE", "modpro.origin|mode=TOP",
               "modpro.cursor@o_center", "modpro.cursor@o_base", "modpro.cursor@o_world"],
    "visual": ["modpro.tour", "modpro.shortcut_sheet", "modpro.look_cycle", "modpro.subd_preview", "modpro.maya_keys",
               "wm.call_menu|name=MODPRO_MT_profiles", "modpro.shortcuts", "modpro.bug_report", "modpro.check_update",
               "modpro.studio|look=GREY", "modpro.reset_panel_layout"],
    "editar": ["modpro.extrude", "modpro.inset", "modpro.bevel", "modpro.multicut", "modpro.quick_loops",
               "modpro.bridge", "modpro.smart_inset", "modpro.target_weld", "modpro.step|op=GRID_FILL",
               "modpro.circularize", "modpro.soft_select"],
}

# the one tab each tool lives in (it showed in two before); PLACE moves a tool to a tab that fits its job better
HOME = {"modpro.quad_cage": "cortes", "modpro.topo_guide": "retopo", "modpro.smart_retopo": "retopo",
        "modpro.edge_cutter": "cortes", "modpro.make_live": "retopo"}
PLACE = {"modpro.quad_cage_back": "cortes", "modpro.maya_keys": "visual",
         "modpro.panel_line_draw": "acabamento", "modpro.panel_line_from_curve": "acabamento"}

# stack controls of the sidebar (a modifier's up / down / apply / remove, the SubD level − / +): they act on one
# row of a list, so they are no tool tiles in the panel grid (the sidebar and the History keep them)
SKIP = {"modpro.modifier_action", "modpro.smooth_preview|level=-1", "modpro.smooth_preview|level=1"}

# what each tab is for: the tip line says it while nothing is hovered (and the tab's tooltip)
TAB_PURPOSE = {
    "criar": "Block out: primitives, parts and drawn shapes",
    "curvas": "Profiles and paths: lathe, loft, sweep, pipes, cables",
    "cortes": "Cut holes and slots into a part, then clean up",
    "acabamento": "Hard surface: patterns, panel lines, bevels, creases, then export",
    "retopo": "Rebuild clean quads: draw by hand or automatic, then check",
    "medida": "Real size, ruler and scale check",
    "editar": "Edit Mode tools: extrude, inset, loops, merge, marks",
    "deformar": "Bend, taper, twist, lattice, radial array",
    "origem": "Place, align and distribute parts",
    "visual": "Help, keys, viewport look, themes",
    "biblioteca": "Materials and your kits · parts are in Create",
}

# a tile's own glyph (vicons / icon_paths), where its sidebar icon is shared with another tool of the same tab
GLYPHS = {
    "modpro.instant_cut": "instant_cut", "modpro.check_mesh": "check_mesh", "modpro.qc_run": "studio_qc",
    "modpro.clean_to_quads": "clean_quads", "modpro.auto_quads": "auto_quads", "modpro.topo_lock": "lock",
    "modpro.transfer_by_id": "transfer_id", "modpro.vertex_bevel": "vertex_bevel", "modpro.smart_inset": "smart_inset",
    "modpro.target_weld": "target_weld", "modpro.append_polygon": "append_poly", "modpro.soft_select": "soft_select",
    "modpro.bake_from_live": "bake_live", "modpro.export_usd_cage": "export_cage",
    "modpro.export_abc_cage": "export_cage_abc", "modpro.decal_place": "decal", "modpro.maya_keys": "maya_keys",
    "modpro.ref_add": "photo", "modpro.clean_bevel": "cleanup", "modpro.auto_symmetry": "sec_simetria",
    "modpro.live_all_tools": "Snap", "modpro.live_stick_selection": "keep", "modpro.copy_into#Move Into": "to_mesh",
    "modpro.dynamic_duplicate": "copy", "modpro.quad_cage_back": "reset_geo", "modpro.section|action=REMOVE":
    "Remove Section", "modpro.section|action=TOGGLE": "Solid", "modpro.shade@auto": "limit_angle",
    "modpro.auto_uv|method=SMART": "auto", "modpro.auto_uv|method=BOX": "Cube", "modpro.topo_guide_report":
    "scale_check", "modpro.mark_edges|clear=True,kind=SHARP": "unmark_sharp",
    "modpro.mark_edges|clear=True,kind=CREASE": "unmark_crease", "modpro.mark_edges|clear=True,kind=SEAM":
    "unmark_seam", "modpro.bevel_weight#Clear Weight": "unmark_weight", "modpro.topo_guide": "support_loops",
    "modpro.sheet_toggle": "X-Ray", "modpro.look_cycle": "Solid", "modpro.variable_bevel": "var_bevel",
    "modpro.variable_fillet|clear=True": "unmark_vfillet", "modpro.reset_panel_layout": "Reset Panel Layout",
    "modpro.reset_section_order": "Reset Section Order", "modpro.subd_preview": "sm_both",
    "modpro.crease_set_new|source=HARD": "mark_crease", "modpro.draw_cutter_repeat": "repeat_cut",
    "modpro.pattern_fill": "pattern_fill",
    "modpro.toggle_cutters|everything=True": "cutters_all", "modpro.cuts_in_edit": "cuts_edit",
    "modpro.timelapse_record": "timelapse_record", "modpro.timelapse_video": "timelapse_video", "modpro.timelapse_settings": "timelapse_settings", "modpro.face_grid": "face_grid", "modpro.face_grid|edit=True": "face_grid_edit", "modpro.save_stencil": "save_stencil", "modpro.plating": "plating", "modpro.radial_around": "radial_around", "modpro.hinge": "hinge", "modpro.asset|kind=HINGE": "as_hinge", "modpro.asset|kind=LATCH": "as_latch", "modpro.asset|kind=HANDLE": "as_handle", "modpro.asset|kind=PISTON": "as_piston", "modpro.asset|kind=CAP": "as_cap", "modpro.asset|kind=WHEEL": "as_wheel", "modpro.asset|kind=SEAT": "as_seat", "modpro.asset|kind=STICK": "as_stick", "modpro.asset|kind=CONSOLE": "as_console", "modpro.asset|kind=LIGHT": "as_light", "modpro.asset|kind=GRILLE": "as_grille", "modpro.bake_final": "bake_final", "modpro.panel_line_draw|edit=True": "panel_line_edit", "modpro.panel_line_draw|seam=True": "panel_seam", "modpro.stencil_library": "stencil_lib", "modpro.surface_grip": "surface_grip", "modpro.detail_stamp": "detail_stamp", "modpro.round_cut": "round_cut",
    "modpro.cuts_into_mesh": "cuts_mesh", "modpro.edge_kit": "edge_kit", "modpro.auto_panels": "auto_panels",
    "modpro.tone|kind=LIGHT": "tone_light", "modpro.tone|kind=MID": "tone_mid", "modpro.tone|kind=DARK": "tone_dark",
    "modpro.bevel_width": "bevel_width", "modpro.strip_width": "strip_width", "modpro.smart_menu": "smart_menu",
    "modpro.sheet_pick": "sheet_pick",
    "wm.call_menu|name=MODPRO_MT_profiles": "Settings", "modpro.shortcuts": "keys_edit",
    "modpro.section#Cut X": "section_x", "modpro.section#Cut Y": "section_y", "modpro.section#Cut Z": "section_z",
    "modpro.export|preset=FBX_UNITY": "export_unity", "modpro.export|preset=FBX_UNREAL": "export_unreal",
}

NEW_TOOLS += [   # hard-surface: Blend Union (blendunion.py)
    ("cortes", "Blend Union", "modpro.blend_union", "union",
     "Join parts that go into each other with a round fillet where they meet (a rolling ball); the rest of both "
     "parts stays exactly as it was. Select the parts, the main one last. Radius, Resolution and Smoothness stay "
     "editable in the History. Soft (SDF) remeshes everything into one soft blend"),
]
TIPS["modpro.blend_union"] = ("Blend Union", "Join parts that go into each other with a round fillet where they meet; "
                                             "the rest stays as it was. Select the parts, the main one last")
SYNONYMS["modpro.blend_union"] = "fillet join smooth union blend weld round seam merge parts intersection"
for _fam, _keys in LAYOUT.get("cortes", []):
    if _fam == "Clean up" and "modpro.blend_union" not in _keys:
        _keys.insert(_keys.index("modpro.seam_bevel") + 1 if "modpro.seam_bevel" in _keys else len(_keys),
                     "modpro.blend_union")
GLYPHS["modpro.blend_union"] = "sdf_blend"
SYNONYMS["modpro.timelapse_record"] = "timelapse time lapse record film video process capture camera turntable"
SYNONYMS["modpro.timelapse_video"] = "timelapse time lapse video mp4 film export process"
SYNONYMS["modpro.timelapse_settings"] = "timelapse time lapse settings camera size delete pictures"
SYNONYMS["modpro.bake_final"] = "bake final merge join apply everything one mesh export retopology union collapse"
SYNONYMS["modpro.save_stencil"] = "save stencil own custom shape library keep drawing grid mine"
GLYPHS["modpro.sdf_bake"] = "sdf_bake"
SYNONYMS["modpro.sdf_bake"] = "bake quads retopology retopo remesh quadriflow clean topology sdf blend convert"

# ---------------------------------------------------------------------------
# 0.80 Scatter (scatter.py): the second-row tab where Origin was (Origin and the 3D cursor are in the Pivot card).
# Every scatter is a History step of the part; the copies live on a light child object ("Rocks · Ground").
# ---------------------------------------------------------------------------
LAYOUT["espalhar"] = [
    ("Scatter", ["modpro.scatter_add|where=FILL", "modpro.scatter_paint|kind=ADD", "modpro.scatter_paint|kind=ERASE",
                 "modpro.scatter_add|where=EDGES", "modpro.scatter_add|where=POINTS",
                 "modpro.scatter_add|where=CENTERS"]),
    ("Looks", ["modpro.scatter_preset|preset=ROCKS", "modpro.scatter_preset|preset=GRASS",
               "modpro.scatter_preset|preset=DEBRIS", "modpro.scatter_preset|preset=BOLTS"]),
    ("Sources", ["modpro.scatter_sources|action=SELECTED", "modpro.scatter_drawer|which=look",
                 "modpro.scatter_sources|action=AVOID"]),
    ("Rules", ["modpro.scatter_drawer|which=rules", "modpro.scatter_add|where=VGROUP", "modpro.scatter_paint|kind=GROW",
               "modpro.scatter_paint|kind=SHRINK"]),
    ("Realize", ["modpro.scatter_realize|mode=OBJECTS", "modpro.scatter_realize|mode=MESH"]),
]
PINNED["espalhar"] = ["modpro.scatter_add|where=FILL", "modpro.scatter_paint|kind=ADD",
                      "modpro.scatter_paint|kind=ERASE", "modpro.scatter_add|where=EDGES",
                      "modpro.scatter_add|where=POINTS", "modpro.scatter_preset|preset=ROCKS",
                      "modpro.scatter_preset|preset=GRASS", "modpro.scatter_preset|preset=BOLTS",
                      "modpro.scatter_sources|action=SELECTED", "modpro.scatter_drawer|which=look",
                      "modpro.scatter_drawer|which=rules"]
TAB_PURPOSE["espalhar"] = "Spread rocks, grass, bolts · History steps"
TIPS.update({
    "modpro.scatter_add|where=FILL": ("Fill", "Cover the part with copies (Edit Mode: only the selected faces). The "
                                              "selected objects are what is scattered, else rocks"),
    "modpro.scatter_paint|kind=ADD": ("Paint", "Paint copies on with a brush: drag over the part · Ctrl: erase · "
                                               "Shift: bigger · F / wheel: brush size · Enter: done"),
    "modpro.scatter_paint|kind=ERASE": ("Erase", "Erase copies of the picked scatter where you drag (any scatter: "
                                                 "fill, paint, edges): clear a path through the grass"),
    "modpro.scatter_add|where=EDGES": ("Along Edges", "A row along the selected edges (Edit Mode): bolts, rivets, "
                                                      "studs. Spacing = pitch, Side Offset moves the row off the edge"),
    "modpro.scatter_add|where=POINTS": ("On Points", "One copy on each selected vertex (Edit Mode), square on the "
                                                     "surface"),
    "modpro.scatter_add|where=CENTERS": ("Face Centers", "One copy in the middle of each selected face (Edit Mode)"),
    "modpro.scatter_add|where=VGROUP": ("Vertex Group", "Fill where the active vertex group is painted: its weight "
                                                        "thins the copies out"),
    "modpro.scatter_preset|preset=ROCKS": ("Rocks", "Rocks half sunk in the ground, in loose clumps, none on steep "
                                                    "slopes · a new Fill (Edit Mode: the selected faces)"),
    "modpro.scatter_preset|preset=GRASS": ("Grass", "Dense grass tufts that lean a little, in patches · a new Fill"),
    "modpro.scatter_preset|preset=DEBRIS": ("Debris", "Small chips and pebbles in any orientation · a new Fill"),
    "modpro.scatter_preset|preset=BOLTS": ("Bolts", "Hex bolt heads square on the surface · a new Fill (for a row: "
                                                    "Along Edges)"),
    "modpro.scatter_sources|action=SELECTED": ("Use Selected", "The selected objects become what is scattered "
                                                               "(select them, the surface last): a rock set, your "
                                                               "kit parts, a collection instance"),
    "modpro.scatter_drawer|which=look": ("Mix", "The picked scatter's look: preset, sources and how often each is "
                                                "picked (70% rock A, 30% rock B), density, size, sink"),
    "modpro.scatter_sources|action=AVOID": ("Avoid", "Keep copies away from the selected objects: a path, a house, "
                                                     "a pipe (distance in Rules)"),
    "modpro.scatter_drawer|which=rules": ("Rules", "Where copies may go (slope, edge fade, clumps, avoid, camera "
                                                   "only) and how they draw in the view"),
    "modpro.scatter_paint|kind=GROW": ("Bigger", "Brush: the copies under it get bigger"),
    "modpro.scatter_paint|kind=SHRINK": ("Smaller", "Brush: the copies under it get smaller"),
    "modpro.scatter_realize|mode=OBJECTS": ("Realize", "Make the copies real objects you can move one by one (they "
                                                       "share their mesh): a History step, turn it off to go back"),
    "modpro.scatter_realize|mode=MESH": ("Realize Mesh", "All copies as one mesh (export, sculpt over): a History "
                                                         "step, turn it off to go back"),
})
for _k in ("modpro.scatter_add", "modpro.scatter_paint", "modpro.scatter_preset"):
    SYNONYMS[_k] = ("scatter spread distribute strew sprinkle instance foliage rocks grass pebbles debris bolts "
                    "rivets studs particles geometry nodes poisson paint brush biome")
SYNONYMS["modpro.scatter_sources"] = "scatter sources mix weights kit collection assets avoid exclude"
SYNONYMS["modpro.scatter_realize"] = "scatter realize make real bake instances apply convert objects mesh"
SYNONYMS["modpro.scatter_drawer"] = "scatter rules slope height edge fade clumps camera culling lod display bounds"

# the Align tab (alignment.py) — the 6th tab of the second row. Align: the 3×3 matrix (axis × side) on the
# active part, then Stack, Match Rotation, Face to Face; World: centre on the world per axis, to the world origin,
# drop to the floor; Distribute. In Edit Mode the matrix lines the selected points up (an editable Flatten step).
_AL = "modpro.align_axis"
_AL_SIDE = {"MIN": ("Min", "− sides"), "CENTER": ("Mid", "middles"), "MAX": ("Max", "+ sides")}
_AL_AXW = {"X": "left/right", "Y": "front/back", "Z": "bottom/top"}
for _ax in "XYZ":
    for _sd, (_nm, _w) in _AL_SIDE.items():
        TIPS[f"{_AL}|axis={_ax},side={_sd}"] = (
            f"{_ax} {_nm}", f"Line up the {_w} on {_ax} ({_AL_AXW[_ax]}), on the active part "
                            f"(selected last). One part: on the world · Edit Mode: the points")
TIPS[f"{_AL}|axis=Z,side=AFTER"] = ("Stack", "Stack the parts on top of the active one, touching, one above the "
                                             "other. Axis, side and gap in Adjust Last Operation")
TIPS["modpro.match_rotation"] = ("Match Rotation", "Turn the selected parts to the active part's rotation; each "
                                                   "keeps its place and size. Heading Only in Adjust Last Operation")
for _ax in "XYZ":
    TIPS[f"{_AL}|axis={_ax},side=CENTER,target=WORLD"] = (
        f"Center {_ax}", f"Center the parts on the world's {_ax} axis ({_AL_AXW[_ax]}) by what you see; "
                         f"the other axes stay")
TIPS[f"{_AL}|axis=ALL,side=CENTER,target=WORLD"] = ("Center", "Center the parts on the world on X, Y and Z, by "
                                                              "what you see (Bounds) · Origin in Adjust Last Operation")
TIPS[f"{_AL}|axis=ALL,by=ORIGIN,side=CENTER,target=WORLD"] = ("To World Origin", "Send the parts to 0, 0, 0 by "
                                                                              "their origin (like Alt+G)")
TIPS[f"{_AL}|axis=Z,side=MIN,target=WORLD"] = ("Drop to Floor", "Rest the lowest point of each part on the floor "
                                                                "(Z = 0); X and Y stay")
SYNONYMS[_AL] = ("align line up center centre middle left right top bottom front back min max world origin zero "
                 "floor ground drop stack next to touching snap together put on top level same height")
SYNONYMS["modpro.match_rotation"] = "match rotation orient same angle copy rotation align rotation turn like"
LAYOUT["alinhar"] = [
    ("Align", [f"{_AL}|axis={a},side={s}" for a in "XYZ" for s in ("MIN", "CENTER", "MAX")]
     + [f"{_AL}|axis=Z,side=AFTER", "modpro.match_rotation", "modpro.face_to_face"]),
    ("World", [f"{_AL}|axis={a},side=CENTER,target=WORLD" for a in "XYZ"]
     + [f"{_AL}|axis=ALL,side=CENTER,target=WORLD", f"{_AL}|axis=ALL,by=ORIGIN,side=CENTER,target=WORLD",
        f"{_AL}|axis=Z,side=MIN,target=WORLD"]),
    ("Distribute", ["modpro.distribute|axis=X", "modpro.distribute|axis=Y", "modpro.distribute|axis=Z"]),
    ("Place", ["modpro.attach", "modpro.blend_detail|skirt=False", "modpro.blend_detail|skirt=True",
               "modpro.align|action=ORIENT", "modpro.align|action=TO_CURSOR", "modpro.align|action=RESET_ROT"]),
]
PINNED["alinhar"] = LAYOUT["alinhar"][0][1][:9] + [f"{_AL}|axis=ALL,by=ORIGIN,side=CENTER,target=WORLD",
                                                   f"{_AL}|axis=Z,side=MIN,target=WORLD"]
TAB_PURPOSE["alinhar"] = "Line up, center, stack and spread parts"
for _ax in "XYZ":     # the family says Distribute: the tiles say along what (Distribute X no longer squeezed)
    TIPS[f"modpro.distribute|axis={_ax}"] = (f"Along {_ax}", f"Space 3 or more parts evenly along {_ax}: equal gaps "
                                                              f"(Equal Centers in Adjust Last Operation); the two "
                                                              f"end parts stay put")
# one home: the old Align to active / Distribute / Face to Face tiles of Origin live here now (the operators stay
# registered, so old favorites and keys keep working; Align to active's 15 tiles became the 9 of the matrix)
HOME.update({"modpro.align_to": "alinhar", "modpro.distribute": "alinhar", "modpro.face_to_face": "alinhar",
             "modpro.attach": "alinhar", "modpro.blend_detail": "alinhar", "modpro.align": "alinhar"})
# the Origin tab left the tabs (Scatter took its place): Place on a Surface and the part moves live in Align now;
# Origin and 3D Cursor stay in the Pivot card
GLYPHS.update({"modpro.distribute|axis=Y": "al_distribute_y", "modpro.distribute|axis=Z": "al_distribute_z",
               f"{_AL}|axis=Z,side=MIN,target=WORLD": "drop"})
