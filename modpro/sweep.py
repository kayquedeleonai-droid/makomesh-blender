# Mako Mesh — Sweep: a profile swept along a path curve, live
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Sweep: a profile swept along a path curve, live (Geometry Nodes on the path).

Profile = a preset (I-beam, L, T, U, tube, rail, molding, seal, groove…) or any curve you pick.
Mode Add makes a part; mode Cut makes it a cutter of a part (a groove along the line: "Cut with Line")."""

from math import cos, pi, radians, sin

import bmesh
import bpy
from bpy.props import EnumProperty, FloatProperty
from mathutils import Vector

from .nature import S, _lib, _math, _new_group, get_input, set_input

GROUP = "Mako Sweep"
MOD = "Mako Sweep"
PROFILE_LIB = "Mako Profiles"


# ---------------------------------------------------------------------------
# preset profiles (unit size: about 1 x 1, centred; 2D in XY)
# ---------------------------------------------------------------------------

def _rounded_rect(w, h, r, seg=4):
    pts = []
    r = min(r, w / 2, h / 2)
    for cx, cy, a0 in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180),
                       (w / 2 - r, -h / 2 + r, 270)):
        for k in range(seg + 1):
            a = radians(a0 + 90 * k / seg)
            pts.append((cx + r * cos(a), cy + r * sin(a)))
    return pts


def _circle(r, n=24):
    return [(r * cos(2 * pi * k / n), r * sin(2 * pi * k / n)) for k in range(n)]


PRESETS = {
    # key: (label, outline points, holes)
    'I_BEAM': ("I-Beam", [(-0.5, 0.5), (0.5, 0.5), (0.5, 0.4), (0.06, 0.4), (0.06, -0.4), (0.5, -0.4), (0.5, -0.5),
                          (-0.5, -0.5), (-0.5, -0.4), (-0.06, -0.4), (-0.06, 0.4), (-0.5, 0.4)], []),
    'L_ANGLE': ("L Angle", [(-0.5, -0.5), (0.5, -0.5), (0.5, -0.4), (-0.4, -0.4), (-0.4, 0.5), (-0.5, 0.5)], []),
    'T_BAR': ("T Bar", [(-0.5, 0.5), (0.5, 0.5), (0.5, 0.4), (0.06, 0.4), (0.06, -0.5), (-0.06, -0.5),
                        (-0.06, 0.4), (-0.5, 0.4)], []),
    'U_CHANNEL': ("U Channel", [(-0.5, 0.5), (-0.4, 0.5), (-0.4, -0.4), (0.4, -0.4), (0.4, 0.5), (0.5, 0.5),
                                (0.5, -0.5), (-0.5, -0.5)], []),
    'BOX_TUBE': ("Box Tube", _rounded_rect(1, 1, 0.08), [_rounded_rect(0.84, 0.84, 0.02)]),
    'ROUND_TUBE': ("Round Tube", _circle(0.5), [_circle(0.42)]),
    'ROUND': ("Round Bar", _circle(0.5), []),
    'SQUARE': ("Square Bar", _rounded_rect(1, 1, 0.04), []),
    'RAIL': ("Rail", [(-0.5, -0.5), (0.5, -0.5), (0.5, -0.3), (0.15, -0.3), (0.15, 0.2), (0.32, 0.25),
                      (0.32, 0.5), (-0.32, 0.5), (-0.32, 0.25), (-0.15, 0.2), (-0.15, -0.3), (-0.5, -0.3)], []),
    'MOLDING': ("Frame Molding", [(-0.5, -0.5), (0.5, -0.5), (0.5, -0.1), (0.3, 0.0), (0.3, 0.2), (0.1, 0.25),
                                  (0.0, 0.45), (-0.3, 0.5), (-0.5, 0.5)], []),
    'SEAL': ("Rubber Seal", [(-0.5, -0.5), (0.5, -0.5)] + [(0.5 * cos(a), 0.5 * sin(a) - 0.0)
                                                         for a in [pi * k / 12 for k in range(13)]][:-1]
             + [(-0.5, -0.5)], []),
    'HALF_ROUND': ("Half Round", [(0.5 * cos(a), 0.5 * sin(a)) for a in [pi * k / 16 for k in range(17)]], []),
    'V_GROOVE': ("V Groove", [(-0.5, 0.5), (0.5, 0.5), (0.0, -0.5)], []),
    'U_GROOVE': ("U Groove", [(-0.5, 0.5), (0.5, 0.5)] + [(0.5 * cos(a), 0.5 * sin(a))
                                                        for a in [-pi * k / 12 for k in range(13)]][1:-1], []),
}
PRESET_ITEMS = [(k, v[0], "") for k, v in PRESETS.items()] + [('SELECTED', "Selected Curve", "Use the other "
                                                                "selected curve as the profile")]


def _area(pts):
    return 0.5 * sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                     for i in range(len(pts)))


def profile_is_cw(obj):
    """True when the profile's first (outer) spline runs clockwise: its sweep faces would point inward."""
    if obj is None or obj.type != 'CURVE' or not obj.data.splines:
        return False
    sp = obj.data.splines[0]
    pts = [(p.co.x, p.co.y) for p in sp.points] if sp.type != 'BEZIER' else \
        [(p.co.x, p.co.y) for p in sp.bezier_points]
    return len(pts) > 2 and _area(pts) < 0


def profile_makes_mesh(obj):
    """True when a profile curve has its own Bevel / Extrude / 2D fill: Blender then hands the sweep a mesh (the
    beveled tube), not the curve, and the sweep comes out empty."""
    if obj is None or obj.type != 'CURVE':
        return False
    cu = obj.data
    bev_obj = getattr(cu, "bevel_mode", 'ROUND') == 'OBJECT' and cu.bevel_object is not None
    filled = cu.dimensions == '2D' and cu.fill_mode != 'NONE' and any(sp.use_cyclic_u for sp in cu.splines)
    return cu.bevel_depth > 0.0 or bev_obj or cu.extrude > 0.0 or filled


def strip_profile_bevel(obj):
    """Turn off the profile's own Bevel / Extrude / fill so the sweep reads its spline points (the shape stays
    live: edit the curve and the sweep follows). The old values are kept on the curve ("modpro_sweep_bevel")."""
    if not profile_makes_mesh(obj):
        return False
    cu = obj.data
    cu["modpro_sweep_bevel"] = {"bevel_depth": cu.bevel_depth, "extrude": cu.extrude, "fill_mode": cu.fill_mode,
                                "bevel_object": cu.bevel_object.name if cu.bevel_object else ""}
    cu.bevel_depth = 0.0
    cu.extrude = 0.0
    if getattr(cu, "bevel_mode", None) == 'OBJECT':
        cu.bevel_object = None
    if cu.dimensions == '2D':
        cu.fill_mode = 'NONE'
    return True


def _clean(pts):
    out = []
    for p in pts:
        if not out or (Vector(p) - Vector(out[-1])).length > 1e-6:
            out.append(p)
    if len(out) > 2 and (Vector(out[0]) - Vector(out[-1])).length < 1e-6:
        out.pop()
    return out


def preset_profile(key):
    """A curve object (kept out of the scene) holding the preset profile."""
    name = f"MP Profile {PRESETS[key][0]}"
    obj = bpy.data.objects.get(name)
    if obj is not None and obj.type == 'CURVE':
        return obj
    _label, outline, holes = PRESETS[key]
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '2D'
    cu.fill_mode = 'NONE'
    for i, loop in enumerate([outline] + holes):
        pts = _clean(loop)
        if (_area(pts) < 0) == (i == 0):        # outline counter-clockwise, holes clockwise
            pts = pts[::-1]
        sp = cu.splines.new('POLY')
        sp.points.add(len(pts) - 1)
        for p, (x, y) in zip(sp.points, pts):
            p.co = (x, y, 0.0, 1.0)
        sp.use_cyclic_u = True
    obj = bpy.data.objects.new(name, cu)
    lib = _lib(PROFILE_LIB)
    lib.objects.link(obj)
    return obj


# ---------------------------------------------------------------------------
# geometry nodes
# ---------------------------------------------------------------------------

def sweep_group():
    g = bpy.data.node_groups.get(GROUP)
    if g is not None:
        return g
    g = _new_group(GROUP, [
        ("Profile", 'NodeSocketObject', None, None, None, "The curve swept along the path"),
        ("Size", 'NodeSocketFloat', 0.1, 0.0, None, "Size of the profile"),
        ("Width Scale", 'NodeSocketFloat', 1.0, 0.0, None, "Stretch the profile sideways"),
        ("Rotation", 'NodeSocketFloat', 0.0, None, None, "Turn the profile around the path"),
        ("Twist", 'NodeSocketFloat', 0.0, None, None, "Extra turn from start to end"),
        ("Offset X", 'NodeSocketFloat', 0.0, None, None, "Move the profile sideways (anchor)"),
        ("Offset Y", 'NodeSocketFloat', 0.0, None, None, "Move the profile up/down (anchor)"),
        ("Corner Radius", 'NodeSocketFloat', 0.0, 0.0, None, "Round the path's corners"),
        ("Corner Segments", 'NodeSocketInt', 6, 1, 64, ""),
        ("Fill Caps", 'NodeSocketBool', True, None, None, "Close the open ends"),
        ("Taper End", 'NodeSocketFloat', 1.0, 0.0, None, "Profile size at the end of the path (1 = same)"),
        ("Path", 'NodeSocketObject', None, None, None, "A path curve to sweep (when this object isn't the path)"),
        ("Flip Normals", 'NodeSocketBool', False, None, None, "For profiles drawn clockwise"),
    ])
    for s in list(g.interface.items_tree):   # snapshot: changing items while iterating crashes 4.4
        if getattr(s, "subtype", None) is not None and s.name in {"Rotation", "Twist"}:
            s.subtype = 'ANGLE'
        if s.name in {"Size", "Offset X", "Offset Y", "Corner Radius"} and hasattr(s, "subtype"):
            s.subtype = 'DISTANCE'
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    # path: corners rounded, tilt for rotation + twist, radius for taper
    fil = N.new('GeometryNodeFilletCurve')
    try:
        fil.mode = 'POLY'
    except (AttributeError, TypeError):
        pass
    po = N.new('GeometryNodeObjectInfo')
    po.transform_space = 'RELATIVE'
    L.new(S(gi.outputs, "Path"), po.inputs["Object"])
    jn = N.new('GeometryNodeJoinGeometry')
    L.new(S(gi.outputs, "Geometry"), jn.inputs[0])
    L.new(S(po.outputs, "Geometry"), jn.inputs[0])
    L.new(jn.outputs[0], fil.inputs["Curve"])
    L.new(S(gi.outputs, "Corner Radius"), S(fil.inputs, "Radius"))
    if S(fil.inputs, "Count") is not None:
        L.new(S(gi.outputs, "Corner Segments"), S(fil.inputs, "Count"))
    if S(fil.inputs, "Limit Radius") is not None:
        S(fil.inputs, "Limit Radius").default_value = True
    par = N.new('GeometryNodeSplineParameter')
    tw = _math(g, 'MULTIPLY', S(par.outputs, "Factor"), S(gi.outputs, "Twist"))
    tilt = _math(g, 'ADD', tw, S(gi.outputs, "Rotation"))
    st = N.new('GeometryNodeSetCurveTilt')
    L.new(fil.outputs[0], st.inputs["Curve"])
    L.new(tilt, S(st.inputs, "Tilt"))
    # taper: radius from 1 at start to Taper End
    lerp = N.new('ShaderNodeMapRange')
    L.new(S(par.outputs, "Factor"), lerp.inputs["Value"])
    lerp.inputs["To Min"].default_value = 1.0
    L.new(S(gi.outputs, "Taper End"), lerp.inputs["To Max"])
    sr = N.new('GeometryNodeSetCurveRadius')
    L.new(st.outputs[0], sr.inputs["Curve"])
    L.new(lerp.outputs[0], S(sr.inputs, "Radius"))
    # profile
    oi = N.new('GeometryNodeObjectInfo')
    oi.transform_space = 'ORIGINAL'
    L.new(S(gi.outputs, "Profile"), oi.inputs["Object"])
    comb = N.new('ShaderNodeCombineXYZ')
    L.new(S(gi.outputs, "Offset X"), comb.inputs[0])
    L.new(S(gi.outputs, "Offset Y"), comb.inputs[1])
    scl = N.new('ShaderNodeCombineXYZ')
    sx = _math(g, 'MULTIPLY', S(gi.outputs, "Size"), S(gi.outputs, "Width Scale"))
    L.new(sx, scl.inputs[0])
    L.new(S(gi.outputs, "Size"), scl.inputs[1])
    scl.inputs[2].default_value = 1.0
    tr = N.new('GeometryNodeTransform')
    L.new(S(oi.outputs, "Geometry"), tr.inputs["Geometry"])
    L.new(scl.outputs[0], S(tr.inputs, "Scale"))
    L.new(comb.outputs[0], S(tr.inputs, "Translation"))
    c2m = N.new('GeometryNodeCurveToMesh')
    L.new(sr.outputs[0], c2m.inputs["Curve"])
    L.new(tr.outputs[0], c2m.inputs["Profile Curve"])
    L.new(S(gi.outputs, "Fill Caps"), S(c2m.inputs, "Fill Caps"))
    if S(c2m.inputs, "Scale") is not None:
        rad = N.new('GeometryNodeInputRadius')
        L.new(rad.outputs[0], S(c2m.inputs, "Scale"))
    flip = N.new('GeometryNodeFlipFaces')
    L.new(c2m.outputs[0], flip.inputs["Mesh"])
    L.new(S(gi.outputs, "Flip Normals"), S(flip.inputs, "Selection"))
    smooth = N.new('GeometryNodeSetShadeSmooth')
    L.new(flip.outputs[0], smooth.inputs["Geometry"])
    if S(smooth.inputs, "Shade Smooth") is not None:
        S(smooth.inputs, "Shade Smooth").default_value = False
    L.new(smooth.outputs[0], go.inputs[0])
    return g


def sweep_mod(obj):
    return next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None
                 and m.node_group.name.startswith(GROUP)), None) if obj is not None else None


def add_sweep(path_obj, profile_obj, size, holder=None):
    """holder: the object that gets the modifier (default: the path itself; a mesh for cutters)."""
    holder = holder or path_obj
    strip_profile_bevel(profile_obj)
    m = sweep_mod(holder) or holder.modifiers.new(MOD, 'NODES')
    m.node_group = sweep_group()
    set_input(m, "Profile", profile_obj)
    set_input(m, "Size", size)
    if holder is not path_obj:
        set_input(m, "Path", path_obj)
    set_input(m, "Flip Normals", profile_is_cw(profile_obj))
    hollow = profile_obj.type == 'CURVE' and len(profile_obj.data.splines) > 1
    set_input(m, "Fill Caps", not hollow)      # hollow profiles stay open at the ends
    holder["modpro_sweep"] = 1
    if path_obj.type == 'CURVE':
        path_obj.data.bevel_depth = 0.0
    return m


# ---------------------------------------------------------------------------
# path helpers
# ---------------------------------------------------------------------------

def edges_to_curve(context, obj):
    """The selected edges of a mesh in Edit Mode as a new curve object (same place)."""
    bm = bmesh.from_edit_mesh(obj.data)
    sel = [e for e in bm.edges if e.select]
    if not sel:
        return None
    from .geomops import _chains
    chains = _chains(sel) or []
    if not chains:
        return None
    cu = bpy.data.curves.new(f"{obj.name} Path", 'CURVE')
    cu.dimensions = '3D'
    for order, closed, _c in chains:
        sp = cu.splines.new('POLY')
        sp.points.add(len(order) - 1)
        for p, v in zip(sp.points, order):
            p.co = (*v.co, 1.0)
        sp.use_cyclic_u = closed
    o = bpy.data.objects.new(f"{obj.name} Sweep", cu)
    for coll in obj.users_collection:
        coll.objects.link(o)
    o.matrix_world = obj.matrix_world.copy()
    return o


def _path_length(obj):
    total = 0.0
    if obj.type != 'CURVE':
        return 1.0
    mw = obj.matrix_world
    for sp in obj.data.splines:
        pts = [mw @ (p.co.xyz) for p in sp.points] if sp.type != 'BEZIER' else \
            [mw @ p.co for p in sp.bezier_points]
        total += sum((pts[i + 1] - pts[i]).length for i in range(len(pts) - 1))
    return max(total, 1e-6)


def default_size(context, path_obj):
    from .measure import real_unit
    if real_unit(context.scene) is not None:
        return 0.02
    return max(0.01, min(0.25, _path_length(path_obj) * 0.04))


class MODPRO_OT_sweep(bpy.types.Operator):
    """Sweep a profile along the active curve (or the selected edges in Edit Mode). Add makes a part;
Cut makes a groove in the other selected part. Everything stays editable: profile, size, twist, corners"""
    bl_idname = "modpro.sweep"
    bl_label = "Sweep"
    bl_options = {'REGISTER', 'UNDO'}

    profile: EnumProperty(name="Profile", items=PRESET_ITEMS, default='I_BEAM')
    mode: EnumProperty(name="Mode", default='ADD', items=[('ADD', "Add", "Make a part along the path"),
                                                         ('CUT', "Cut", "Cut a groove along the path into a part")])
    size: FloatProperty(name="Size", default=0.0, min=0.0, subtype='DISTANCE',
                        description="0 = automatic (from the path's length, or 2 cm with Real Scale)")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and (o.type == 'CURVE' or (o.type == 'MESH' and context.mode == 'EDIT_MESH'))

    def execute(self, context):
        src = context.active_object
        target = None
        if src.type == 'MESH':
            target = src if self.mode == 'CUT' else None
            path = edges_to_curve(context, src)
            if path is None:
                self.report({'WARNING'}, "Select a chain of edges")
                return {'CANCELLED'}
            bpy.ops.object.mode_set(mode='OBJECT')
        else:
            path = src
        others = [o for o in context.selected_objects if o is not src]
        if self.profile == 'SELECTED':
            prof = next((o for o in others if o.type == 'CURVE'), None)
            if prof is None:
                self.report({'WARNING'}, "Select the profile curve too (the path last)")
                return {'CANCELLED'}
            others = [o for o in others if o is not prof]
        else:
            prof = preset_profile(self.profile if self.profile != 'SELECTED' else 'I_BEAM')
        if self.mode == 'CUT' and target is None:
            target = next((o for o in others if o.type == 'MESH'), None) or (path.parent if path.parent and
                                                                             path.parent.type == 'MESH' else None)
            if target is None:
                self.report({'WARNING'}, "Cut: select the part to cut too (the path last)")
                return {'CANCELLED'}
        stripped = self.profile == 'SELECTED' and profile_makes_mesh(prof)
        size = self.size or default_size(context, path)
        if self.mode == 'CUT' and self.profile in {'I_BEAM', 'L_ANGLE', 'T_BAR', 'U_CHANNEL', 'BOX_TUBE',
                                                   'ROUND_TUBE', 'RAIL', 'MOLDING', 'SEAL'}:
            prof = preset_profile('U_GROOVE')
        if self.mode == 'CUT':
            # Blender's boolean takes meshes only: a mesh cutter reads the path curve live
            from .hs_tools import _add_boolean, _style_cutter
            me = bpy.data.meshes.new(f"{path.name} Groove")
            cutter = bpy.data.objects.new(f"{path.name} Groove", me)
            for coll in target.users_collection:
                coll.objects.link(cutter)
            cutter.matrix_world = path.matrix_world.copy()
            m = add_sweep(path, prof, size, holder=cutter)
            set_input(m, "Fill Caps", True)
            _style_cutter(cutter, target)
            if path.parent is None:
                mw = path.matrix_world.copy()
                path.parent = target
                path.matrix_world = mw
            _add_boolean(target, cutter, 'DIFFERENCE')
            from .hs_tools import flush_cut_warnings
            flush_cut_warnings(self, target)
            sel = path
        else:
            add_sweep(path, prof, size)
            sel = path
        if stripped:
            self.report({'INFO'}, f"Profile \"{prof.name}\": its own Bevel / Extrude / Fill was turned off so the sweep "
                                  "can read the curve (it would hand the sweep a mesh)")
        for o in context.selected_objects:
            o.select_set(False)
        sel.select_set(True)
        context.view_layer.objects.active = sel
        return {'FINISHED'}


def holder_of(path):
    """The object whose sweep reads this path (itself, or a groove cutter)."""
    if sweep_mod(path) is not None:
        return path
    for o in bpy.data.objects:
        m = sweep_mod(o)
        if m is not None and get_input(m, "Path") is path:
            return o
    return None


def draw_settings(layout, obj):
    obj = holder_of(obj) if obj is not None else None
    m = sweep_mod(obj)
    if m is None:
        return False
    from .nature import input_ref
    box = layout.box()
    box.label(text="Sweep", icon='CURVE_PATH')
    prof = get_input(m, "Profile")
    if profile_makes_mesh(prof):
        box.label(text=f"\"{prof.name}\" has a Bevel / Extrude / Fill: the sweep is empty", icon='ERROR')
        box.label(text="Turn them off on the profile curve (Curve > Geometry)")
    for name in ("Profile", "Flip Normals", "Size", "Width Scale", "Rotation", "Twist", "Taper End", "Offset X", "Offset Y",
                 "Corner Radius", "Corner Segments", "Fill Caps"):
        data, prop = input_ref(m, name)
        if data is not None:
            box.prop(data, prop, text=name)
    row = box.row(align=True)
    for k in ('I_BEAM', 'L_ANGLE', 'U_CHANNEL', 'ROUND_TUBE', 'RAIL', 'MOLDING'):
        row.operator("modpro.sweep_profile", text=PRESETS[k][0].split()[0]).profile = k
    return True


class MODPRO_OT_sweep_profile(bpy.types.Operator):
    """Swap the sweep's profile for this preset"""
    bl_idname = "modpro.sweep_profile"
    bl_label = "Sweep Profile"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    profile: EnumProperty(items=[(k, v[0], "") for k, v in PRESETS.items()])

    def execute(self, context):
        h = holder_of(context.active_object)
        m = sweep_mod(h)
        if m is None:
            return {'CANCELLED'}
        prof = preset_profile(self.profile)
        set_input(m, "Profile", prof)
        set_input(m, "Fill Caps", len(prof.data.splines) == 1)
        set_input(m, "Flip Normals", profile_is_cw(prof))
        h.update_tag()
        return {'FINISHED'}


classes = (MODPRO_OT_sweep, MODPRO_OT_sweep_profile)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
