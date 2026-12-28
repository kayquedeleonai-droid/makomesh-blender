# Mako Mesh — Emboss / Engrave: text or a logo raised from or cut into a curved surface
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Emboss / Engrave: text or a logo raised from (or cut into) a part, wrapped onto its curved surface. Live.

Everything happens in one Geometry Nodes modifier on the part. A small handle (an empty) places it: move, turn and
scale the handle to move, turn and scale the text. Text, font, size, height and depth stay editable."""


import bpy
from .editcheck import guard_poll
from bpy.props import BoolProperty, EnumProperty, FloatVectorProperty, StringProperty
from bpy_extras import view3d_utils
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix, Vector

from .nature import S, _math, _vmath, get_input, set_input

GROUP = "Mako Emboss"
HANDLE_KEY = "modpro_emboss_of"


def _menu(sock, value, node=None, prop=None):
    if sock is None:            # older Blender: a node property instead of a menu socket
        if node is not None and prop and hasattr(node, prop):
            try:
                setattr(node, prop, value.upper())
            except (TypeError, ValueError):
                pass
        return
    try:
        sock.default_value = value
    except (TypeError, ValueError):
        pass


def emboss_group():
    g = bpy.data.node_groups.get(GROUP)
    if g is not None:
        return g
    g = bpy.data.node_groups.new(GROUP, 'GeometryNodeTree')
    I = g.interface
    I.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    spec = [
        ("Handle", 'NodeSocketObject', None, None, None, "Move, turn and scale this to place the text"),
        ("Text", 'NodeSocketString', "TEXT", None, None, None),
        ("Font", 'NodeSocketFont', None, None, None, None),     # Blender 5.1+ (before: the node's font)
        ("Size", 'NodeSocketFloat', 0.1, 0.0, 1e4, "Letter height"),
        ("Spacing", 'NodeSocketFloat', 1.0, 0.0, 10.0, "Space between letters"),
        ("Logo", 'NodeSocketObject', None, None, None, "A curve (e.g. an imported SVG) or flat mesh, drawn on its XY"),
        ("Engrave", 'NodeSocketBool', False, None, None, "Cut into the part instead of raising"),
        ("Height", 'NodeSocketFloat', 0.01, 0.0, 1e4, "How far it stands out (or how deep it cuts)"),
        ("Anchor", 'NodeSocketFloat', 0.005, 0.0, 1e4, "How far raised letters sink in, so they join cleanly"),
        ("Follow Surface", 'NodeSocketFloat', 0.0, 0.0, 1.0, "0 = straight along the handle's arrow, 1 = along the surface"),
        ("Wrap Detail", 'NodeSocketInt', 2, 0, 6, "More = hugs a curved surface better"),
        ("Reach", 'NodeSocketFloat', 1.0, 0.0, 1e5, "How far from the handle it looks for the surface"),
        ("Clean Join", 'NodeSocketBool', True, None, None, "Merge raised letters into the part (off = faster)"),
    ]
    for name, st, d, lo, hi, desc in spec:
        if st == 'NodeSocketFont' and not hasattr(bpy.types, "NodeTreeInterfaceSocketFont"):
            continue
        sk = I.new_socket(name, in_out='INPUT', socket_type=st)
        if d is not None:
            sk.default_value = d
        if lo is not None and hasattr(sk, "min_value"):
            sk.min_value = lo
        if hi is not None and hasattr(sk, "max_value"):
            sk.max_value = hi
        if desc:
            sk.description = desc
    I.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    Iv = lambda n: gi.outputs[n]

    # handle space
    hinfo = N.new('GeometryNodeObjectInfo')
    hinfo.transform_space = 'RELATIVE'
    L.new(Iv("Handle"), S(hinfo.inputs, "Object"))
    M = S(hinfo.outputs, "Transform")
    inv = N.new('FunctionNodeInvertMatrix')
    L.new(M, inv.inputs[0])
    tl = N.new('GeometryNodeTransform')
    _menu(S(tl.inputs, "Mode"), "Matrix", tl, "mode")
    L.new(Iv("Geometry"), S(tl.inputs, "Geometry"))
    L.new(S(inv.outputs, "Matrix"), S(tl.inputs, "Transform"))
    target_local = S(tl.outputs, "Geometry")

    # the flat shape: text + logo
    s2c = N.new('GeometryNodeStringToCurves')
    L.new(Iv("Text"), S(s2c.inputs, "String"))
    L.new(Iv("Size"), S(s2c.inputs, "Size"))
    if S(s2c.inputs, "Font") is not None and S(gi.outputs, "Font") is not None:
        L.new(Iv("Font"), S(s2c.inputs, "Font"))
    elif hasattr(s2c, "font"):                       # Blender < 5.1: the font is a property of the node
        s2c.font = default_font()
    L.new(Iv("Spacing"), S(s2c.inputs, "Character Spacing"))
    _menu(S(s2c.inputs, "Align X"), "Center", s2c, "align_x")
    _menu(S(s2c.inputs, "Align Y"), "Middle", s2c, "align_y")
    rz = N.new('GeometryNodeRealizeInstances')
    L.new(S(s2c.outputs, "Curve Instances"), S(rz.inputs, "Geometry"))
    linfo = N.new('GeometryNodeObjectInfo')
    linfo.transform_space = 'ORIGINAL'
    L.new(Iv("Logo"), S(linfo.inputs, "Object"))
    lrz = N.new('GeometryNodeRealizeInstances')
    L.new(S(linfo.outputs, "Geometry"), S(lrz.inputs, "Geometry"))
    curves = N.new('GeometryNodeJoinGeometry')
    L.new(S(rz.outputs, "Geometry"), curves.inputs[0])
    L.new(S(lrz.outputs, "Geometry"), curves.inputs[0])
    fill = N.new('GeometryNodeFillCurve')
    L.new(curves.outputs[0], S(fill.inputs, "Curve"))
    sep = N.new('GeometryNodeSeparateComponents')
    L.new(S(lrz.outputs, "Geometry"), sep.inputs[0])
    flat = N.new('GeometryNodeJoinGeometry')
    L.new(S(fill.outputs, "Mesh"), flat.inputs[0])
    L.new(S(sep.outputs, "Mesh"), flat.inputs[0])
    weld = N.new('GeometryNodeMergeByDistance')       # letters come with doubled outline points
    L.new(flat.outputs[0], S(weld.inputs, "Geometry"))
    S(weld.inputs, "Distance").default_value = 1e-6
    sub = N.new('GeometryNodeSubdivideMesh')
    L.new(weld.outputs[0], S(sub.inputs, "Mesh"))
    L.new(Iv("Wrap Detail"), S(sub.inputs, "Level"))

    # make it solid between z = 0 (bottom) and z = 1 (top), bottom faces flipped
    ext = N.new('GeometryNodeExtrudeMesh')
    ext.mode = 'FACES'
    L.new(S(sub.outputs, "Mesh"), S(ext.inputs, "Mesh"))
    S(ext.inputs, "Offset").default_value = (0, 0, 1)
    S(ext.inputs, "Offset Scale").default_value = 1.0
    S(ext.inputs, "Individual").default_value = False
    bot = N.new('GeometryNodeFlipFaces')               # extrude keeps no bottom: add a flipped copy
    L.new(S(sub.outputs, "Mesh"), S(bot.inputs, "Mesh"))
    solid = N.new('GeometryNodeJoinGeometry')
    L.new(S(ext.outputs, "Mesh"), solid.inputs[0])
    L.new(S(bot.outputs, "Mesh"), solid.inputs[0])
    flip = N.new('GeometryNodeMergeByDistance')
    L.new(solid.outputs[0], S(flip.inputs, "Geometry"))
    S(flip.inputs, "Distance").default_value = 1e-6

    # wrap: each vertex finds the surface under it (along the handle's -Z) and sits at its height
    pos = N.new('GeometryNodeInputPosition')
    sxyz = N.new('ShaderNodeSeparateXYZ')
    L.new(pos.outputs[0], sxyz.inputs[0])
    src = N.new('ShaderNodeCombineXYZ')
    L.new(sxyz.outputs["X"], src.inputs["X"])
    L.new(sxyz.outputs["Y"], src.inputs["Y"])
    L.new(Iv("Reach"), src.inputs["Z"])
    ray = N.new('GeometryNodeRaycast')
    L.new(target_local, S(ray.inputs, "Target Geometry"))
    L.new(src.outputs[0], S(ray.inputs, "Source Position"))
    S(ray.inputs, "Ray Direction").default_value = (0, 0, -1)
    L.new(_math(g, 'MULTIPLY', Iv("Reach"), 2.0), S(ray.inputs, "Ray Length"))
    # lo / hi of the solid along the arrow
    neg = lambda sock: _math(g, 'MULTIPLY', sock, -1.0)
    lo_sw = N.new('GeometryNodeSwitch')
    lo_sw.input_type = 'FLOAT'
    L.new(Iv("Engrave"), S(lo_sw.inputs, "Switch"))
    L.new(neg(Iv("Anchor")), S(lo_sw.inputs, "False"))
    L.new(neg(Iv("Height")), S(lo_sw.inputs, "True"))
    hi_sw = N.new('GeometryNodeSwitch')
    hi_sw.input_type = 'FLOAT'
    L.new(Iv("Engrave"), S(hi_sw.inputs, "Switch"))
    L.new(Iv("Height"), S(hi_sw.inputs, "False"))
    L.new(_math(g, 'MAXIMUM', Iv("Anchor"), _math(g, 'MULTIPLY', Iv("Height"), 0.25)), S(hi_sw.inputs, "True"))
    lo, hi = S(lo_sw.outputs, "Output"), S(hi_sw.outputs, "Output")
    off = _math(g, 'ADD', lo, _math(g, 'MULTIPLY', sxyz.outputs["Z"], _math(g, 'SUBTRACT', hi, lo)))
    mixn = N.new('ShaderNodeMix')
    mixn.data_type = 'VECTOR'
    L.new(Iv("Follow Surface"), S(mixn.inputs, "Factor"))
    S(mixn.inputs, "A").default_value = (0, 0, 1)
    L.new(S(ray.outputs, "Hit Normal"), S(mixn.inputs, "B"))
    nd = _vmath(g, 'NORMALIZE', S(mixn.outputs, "Result"))
    sc = _vmath(g, 'SCALE', nd.outputs[0])
    L.new(off, S(sc.inputs, "Scale"))
    on_surf = _vmath(g, 'ADD', S(ray.outputs, "Hit Position"), sc.outputs[0])
    miss = N.new('ShaderNodeCombineXYZ')
    L.new(sxyz.outputs["X"], miss.inputs["X"])
    L.new(sxyz.outputs["Y"], miss.inputs["Y"])
    L.new(off, miss.inputs["Z"])
    psw = N.new('GeometryNodeSwitch')
    psw.input_type = 'VECTOR'
    L.new(S(ray.outputs, "Is Hit"), S(psw.inputs, "Switch"))
    L.new(miss.outputs[0], S(psw.inputs, "False"))
    L.new(on_surf.outputs[0], S(psw.inputs, "True"))
    setp = N.new('GeometryNodeSetPosition')
    L.new(S(flip.outputs, "Geometry"), S(setp.inputs, "Geometry"))
    L.new(S(psw.outputs, "Output"), S(setp.inputs, "Position"))
    back = N.new('GeometryNodeTransform')
    _menu(S(back.inputs, "Mode"), "Matrix", back, "mode")
    L.new(S(setp.outputs, "Geometry"), S(back.inputs, "Geometry"))
    L.new(M, S(back.inputs, "Transform"))
    stamp = S(back.outputs, "Geometry")

    # combine with the part
    uni = N.new('GeometryNodeMeshBoolean')
    uni.operation = 'UNION'
    uni.solver = 'EXACT'
    L.new(Iv("Geometry"), uni.inputs[1])          # union: both meshes go into the multi-input
    L.new(stamp, uni.inputs[1])
    join = N.new('GeometryNodeJoinGeometry')
    L.new(stamp, join.inputs[0])
    L.new(Iv("Geometry"), join.inputs[0])
    raise_sw = N.new('GeometryNodeSwitch')
    raise_sw.input_type = 'GEOMETRY'
    L.new(Iv("Clean Join"), S(raise_sw.inputs, "Switch"))
    L.new(join.outputs[0], S(raise_sw.inputs, "False"))
    L.new(S(uni.outputs, "Mesh"), S(raise_sw.inputs, "True"))
    dif = N.new('GeometryNodeMeshBoolean')
    dif.operation = 'DIFFERENCE'
    dif.solver = 'EXACT'
    L.new(Iv("Geometry"), dif.inputs[0])
    L.new(stamp, dif.inputs[1])
    out_sw = N.new('GeometryNodeSwitch')
    out_sw.input_type = 'GEOMETRY'
    L.new(Iv("Engrave"), S(out_sw.inputs, "Switch"))
    L.new(S(raise_sw.outputs, "Output"), S(out_sw.inputs, "False"))
    L.new(S(dif.outputs, "Mesh"), S(out_sw.inputs, "True"))
    L.new(S(out_sw.outputs, "Output"), go.inputs[0])
    return g


def default_font():
    f = next((f for f in bpy.data.fonts if f.filepath == "<builtin>"), None)
    if f is None:
        try:
            f = bpy.data.fonts.load("<builtin>", check_existing=True)
        except RuntimeError:
            f = None
    return f


def emboss_mods(obj):
    return [m for m in getattr(obj, "modifiers", []) if m.type == 'NODES' and m.node_group is not None
            and m.node_group.name.split(".")[0] == GROUP]


def handle_of(mod):
    return get_input(mod, "Handle")


def find_mod(handle):
    tgt = bpy.data.objects.get(handle.get(HANDLE_KEY, ""))
    if tgt is None:
        return None, None
    for m in emboss_mods(tgt):
        if handle_of(m) == handle:
            return tgt, m
    return tgt, None


def default_size(target):
    return max(min(sorted(target.dimensions)[1:]) * 0.18, 1e-4)


def face_extent(target, loc, normal, frame, max_angle=0.35):
    """How far the surface around loc (world) stays flat enough to carry letters, along the frame's X and Y:
    ((-x, +x), (-y, +y)) in world units, plus the largest normal deviation seen (radians). It walks outwards and
    probes the surface with short rays along -normal; it stops at an edge, a hole or a bend over max_angle."""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = target.evaluated_get(dg)
    mw = target.matrix_world
    inv = mw.inverted()
    n = Vector(normal).normalized()
    size = max(max(target.dimensions), 1e-6)
    steps = 48
    step = size / steps
    bend = 0.0

    def probe(p):
        o = inv @ (p + n * step * 2)
        d = (inv.to_3x3() @ -n).normalized()
        ok, hl, hn, _i = ev.ray_cast(o, d, distance=step * 4 / max(inv.to_3x3().median_scale, 1e-9))
        if not ok:
            return None
        hw = mw @ hl
        hn = (inv.transposed().to_3x3() @ hn).normalized()
        return hw, hn

    out = []
    for axis in (frame.col[0].xyz.normalized(), frame.col[1].xyz.normalized()):
        pair = []
        for sgn in (-1.0, 1.0):
            def good(t):
                h = probe(Vector(loc) + axis * sgn * t)
                return h is not None and h[1].angle(n, 0.0) <= max_angle, (h[1].angle(n, 0.0) if h else 0.0)
            reach = 0.0
            for k in range(1, steps + 1):
                ok, ang = good(step * k)
                if not ok:
                    break
                bend = max(bend, ang)
                reach = step * k
            if reach < step * steps:            # refine the edge between the last good and the first bad sample
                lo, hi = reach, reach + step
                for _r in range(6):
                    mid = (lo + hi) / 2
                    if good(mid)[0]:
                        lo = mid
                    else:
                        hi = mid
                reach = lo
            pair.append(reach)
        out.append(tuple(pair))
    return out[0], out[1], bend


def fit_size(target, loc, normal, frame, text="TEXT", fill=0.7):
    """(letter size, follow surface) so the text fits inside ~70% of the flat area around loc (its shorter side, and
    the line of letters along X). Curved spots (normals turning) get Follow Surface on so letters hug the part."""
    (x0, x1), (y0, y1), bend = face_extent(target, loc, normal, frame)
    old = default_size(target)
    if min(x0, x1, y0, y1) <= 0:
        # the click is on a thin strip / an edge: fall back to the old size, capped by what was measured
        ext = [e for e in (x0 + x1, y0 + y1) if e > 0]
        return (min(old, min(ext) * fill) if ext else old * 0.5), bend > 0.05
    # centred text: limited by the nearer side in each direction
    wx = 2 * min(x0, x1)
    wy = 2 * min(y0, y1)
    chars = max(len(text or "") , 1)
    by_height = wy * fill
    by_width = wx * fill / (0.62 * chars)          # Blender's built-in font: ~0.62 × size per letter
    size = max(min(by_height, by_width, old), 1e-4)
    return size, bend > 0.05


def _frame(loc, normal, up_hint=None):
    z = Vector(normal).normalized()
    ref = Vector(up_hint) if up_hint is not None else Vector((0, 0, 1))
    if abs(ref.dot(z)) > 0.95:
        ref = Vector((0, 1, 0)) if abs(z.y) < 0.95 else Vector((1, 0, 0))
    y = (ref - z * ref.dot(z)).normalized()           # letters stand upright
    x = y.cross(z)
    m = Matrix((x, y, z)).transposed().to_4x4()
    m.translation = loc
    return m


def add_emboss(context, target, loc, normal, engrave=False, text="TEXT", logo=None, size=None, up=None):
    """Handle at `loc` (world) facing `normal`; returns the modifier."""
    follow = False
    if not size:
        try:
            size, follow = fit_size(target, Vector(loc), Vector(normal), _frame(Vector(loc), Vector(normal), up),
                                    text if logo is None else "LOGO")
        except Exception:
            size = default_size(target)
    h = bpy.data.objects.new(("Engrave" if engrave else "Emboss") + f" · {target.name}", None)
    h.empty_display_type = 'SINGLE_ARROW'
    h.empty_display_size = size * 0.8
    h.show_in_front = True
    h.hide_render = True
    (target.users_collection[0] if target.users_collection else context.collection).objects.link(h)
    h.matrix_world = _frame(Vector(loc), Vector(normal), up)
    h.parent = target
    h.matrix_parent_inverse = target.matrix_world.inverted()
    h[HANDLE_KEY] = target.name
    m = target.modifiers.new("Engrave" if engrave else "Emboss", 'NODES')
    m.node_group = emboss_group()
    set_input(m, "Handle", h)
    set_input(m, "Text", text if logo is None else "")
    set_input(m, "Font", default_font())
    set_input(m, "Size", size)
    set_input(m, "Engrave", engrave)
    set_input(m, "Height", size * 0.12)
    set_input(m, "Anchor", size * 0.05)
    set_input(m, "Reach", max(target.dimensions) * 1.0 / max(min(target.scale), 1e-6) + size)
    if follow:
        set_input(m, "Follow Surface", 1.0)
    if logo is not None:
        set_input(m, "Logo", logo)
        logo.hide_set(True)
        logo.hide_render = True
    # keep it before bevel / sub-d / normals so the letters get finished like the rest
    idx = target.modifiers.find(m.name)
    for k, other in enumerate(target.modifiers):
        if other.type in {'BEVEL', 'SUBSURF', 'WEIGHTED_NORMAL', 'TRIANGULATE'} and k < idx:
            target.modifiers.move(idx, k)
            break
    return m


def surface_hit(context, target, mouse):
    """(location, normal) under the mouse on `target` (world), or None."""
    region, rv3d = context.region, context.region_data
    o = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
    d = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
    dg = context.evaluated_depsgraph_get()
    hit, loc, nrm, _i, ob, _m = context.scene.ray_cast(dg, o, d)
    if hit and ob is not None and ob.original == target:
        return loc, (nrm if nrm.dot(d) < 0 else -nrm)
    return None


def _view_dir(context):
    """World direction the 3D view looks along, or None (no 3D view: headless, a script)."""
    rv3d = getattr(context, "region_data", None)
    if rv3d is None or not hasattr(rv3d, "view_rotation"):
        sd = getattr(context, "space_data", None)
        rv3d = getattr(sd, "region_3d", None) if sd is not None and getattr(sd, "type", "") == 'VIEW_3D' else None
    if rv3d is None or not hasattr(rv3d, "view_rotation"):
        return None
    return (rv3d.view_rotation @ Vector((0, 0, -1))).normalized()


def facing_face(context, target, view_dir=None):
    """(location, normal) in world of the face that looks at the viewer, through the part's centre; without a view,
    the top face (world +Z). None if the part has no surface there."""
    dg = context.evaluated_depsgraph_get()
    ev = target.evaluated_get(dg)
    mw = target.matrix_world
    inv = mw.inverted()
    nmat = inv.transposed().to_3x3()
    bb = [Vector(c) for c in ev.bound_box]
    centre = sum(bb, Vector()) / 8.0
    reach = max((bb[6] - bb[0]).length, 1e-6) * 2.0 + 1.0
    dirs = [d for d in (view_dir, Vector((0, 0, -1))) if d is not None]
    for d in dirs:
        dl = (inv.to_3x3() @ d)
        if dl.length < 1e-12:
            continue
        dl.normalize()
        ok, loc, nrm, _i = ev.ray_cast(centre - dl * reach, dl, distance=reach * 2.0)
        if ok:
            n = (nmat @ nrm).normalized()
            if n.dot(d) > 0:                     # open mesh seen from behind: face it to the viewer
                n = -n
            return mw @ loc, n
    return None


def nearest_to_cursor(context, target):
    """Where Enter / right click / F9 put the text: the point of the part nearest the 3D cursor when the cursor is on
    or outside the part. With the cursor inside it (at its centre, say) every face is about as near and the nearest
    one can be the bottom: then the face that looks at the viewer (or, with no view, the top face)."""
    dg = context.evaluated_depsgraph_get()
    ev = target.evaluated_get(dg)
    mw = target.matrix_world
    inv = mw.inverted()
    cur = inv @ context.scene.cursor.location
    ok, loc, nrm, _i = ev.closest_point_on_mesh(cur)
    if not ok:
        return mw.translation.copy(), Vector((0, 0, 1))
    size = max(max(ev.dimensions), 1e-6) / max(mw.to_3x3().median_scale, 1e-9)
    inside = (cur - loc).dot(nrm) < -1e-4 * size
    if inside:
        hit = facing_face(context, target, _view_dir(context))
        if hit is not None:
            return hit
    return mw @ loc, (inv.transposed().to_3x3() @ nrm).normalized()


@guard_poll
class MODPRO_OT_emboss(bpy.types.Operator):
    """Click on the part where the text (or the selected logo curve) goes. Right click / Enter: at the 3D cursor"""
    bl_idname = "modpro.emboss"
    bl_label = "Emboss"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=[('RAISE', "Emboss", "Raised letters"), ('ENGRAVE', "Engrave", "Letters cut in")])
    source: EnumProperty(name="Source", items=[('TEXT', "Text", ""), ('LOGO', "Logo", "The selected curve / flat mesh")])
    text: StringProperty(name="Text", default="TEXT")
    # the clicked point, kept for Redo (F9) so a redo stays where you clicked; not reused by the next run
    use_hit: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    hit_location: FloatVectorProperty(size=3, subtype='XYZ', options={'HIDDEN', 'SKIP_SAVE'})
    hit_normal: FloatVectorProperty(size=3, subtype='XYZ', default=(0.0, 0.0, 1.0), options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        what = "a logo (the other selected curve)" if props.source == 'LOGO' else "text"
        how = "cut into" if props.mode == 'ENGRAVE' else "raised from"
        return f"Put {what} {how} the active part, wrapped on its surface. Click on the part to place it"

    @classmethod
    def poll(cls, context):
        from .nature import needs_blender
        why = needs_blender(5, 1)            # the node group's Font input (NodeSocketFont) came in Blender 5.1
        if why:
            cls.poll_message_set(why)
            return False
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def _logo(self, context):
        if self.source != 'LOGO':
            return None
        t = context.active_object
        return next((o for o in context.selected_objects if o != t and o.type in {'CURVE', 'MESH', 'FONT'}), None)

    def _make(self, context, loc, nrm):
        t = context.active_object
        up = None
        rv3d = getattr(context, "region_data", None)
        if rv3d is not None and hasattr(rv3d, "view_rotation"):
            up = rv3d.view_rotation @ Vector((0, 1, 0))           # letters upright as you look at them
        m = add_emboss(context, t, loc, nrm, self.mode == 'ENGRAVE', self.text, self._logo(context), up=up)
        context.window_manager.modpro_ui.emboss_active = m.name
        for o in context.selected_objects:
            if o != t:
                o.select_set(False)
        return {'FINISHED'}

    def execute(self, context):
        if self.source == 'LOGO' and self._logo(context) is None:
            self.report({'WARNING'}, "Select the logo curve, then the part (active)")
            return {'CANCELLED'}
        if self.use_hit and Vector(self.hit_normal).length > 1e-9:
            loc, nrm = Vector(self.hit_location), Vector(self.hit_normal).normalized()
        else:
            loc, nrm = nearest_to_cursor(context, context.active_object)
        return self._make(context, loc, nrm)

    def invoke(self, context, event):
        if self.source == 'LOGO' and self._logo(context) is None:
            self.report({'WARNING'}, "Select the logo curve, then the part (active)")
            return {'CANCELLED'}
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        context.window.cursor_modal_set('CROSSHAIR')
        context.workspace.status_text_set("Emboss: click on the part · Right click / Enter: at the 3D cursor · Esc: cancel")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _end(self, context):
        context.window.cursor_modal_restore()
        context.workspace.status_text_set(None)

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'MOUSEMOVE'}:
            return {'PASS_THROUGH'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            hit = surface_hit(context, context.active_object, (event.mouse_region_x, event.mouse_region_y))
            if hit is None:
                self.report({'INFO'}, "Click on the part")
                return {'RUNNING_MODAL'}
            self._end(context)
            self.use_hit = True
            self.hit_location, self.hit_normal = hit
            return self.execute(context)
        if event.type in {'RIGHTMOUSE', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            self._end(context)
            return self.execute(context)
        if event.type == 'ESC' and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class MODPRO_OT_emboss_font(bpy.types.Operator, ImportHelper):
    """Load a font file (.ttf / .otf) for this text"""
    bl_idname = "modpro.emboss_font"
    bl_label = "Load Font"
    bl_options = {'REGISTER', 'UNDO'}

    filter_glob: StringProperty(default="*.ttf;*.otf;*.pfb;*.woff;*.woff2", options={'HIDDEN'})
    name: StringProperty(options={'HIDDEN'})

    def execute(self, context):
        o = context.active_object
        m = o.modifiers.get(self.name) if o is not None else None
        if m is None:
            return {'CANCELLED'}
        try:
            f = bpy.data.fonts.load(self.filepath, check_existing=True)
        except RuntimeError as e:
            self.report({'WARNING'}, str(e))
            return {'CANCELLED'}
        set_input(m, "Font", f)
        if m.node_group is not None and S(m.node_group.interface.items_tree, "Font") is None:
            for n in m.node_group.nodes:             # Blender < 5.1: one font per emboss node group
                if n.bl_idname == 'GeometryNodeStringToCurves' and hasattr(n, "font"):
                    n.font = f
        o.update_tag()
        return {'FINISHED'}


class MODPRO_OT_emboss_edit(bpy.types.Operator):
    """Emboss actions"""
    bl_idname = "modpro.emboss_edit"
    bl_label = "Emboss"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name="Name", )
    action: EnumProperty(name="Action", items=[('HANDLE', "Move It", ""), ('REMOVE', "Remove", ""), ('FLIP', "Raise / Engrave", ""),
                                ('OPEN', "Open", "")])

    @classmethod
    def description(cls, context, props):
        return {'HANDLE': "Select the handle: move / rotate / scale it to place the text",
                'REMOVE': "Remove this text", 'FLIP': "Switch between raised and cut in",
                'OPEN': "Show / hide the settings"}[props.action]

    def execute(self, context):
        o = context.active_object
        if o is not None and o.type == 'EMPTY' and o.get(HANDLE_KEY):
            o, _m = find_mod(o)
        m = o.modifiers.get(self.name) if o is not None else None
        if m is None:
            return {'CANCELLED'}
        ui = context.window_manager.modpro_ui
        if self.action == 'OPEN':
            ui.emboss_active = "" if ui.emboss_active == m.name else m.name
        elif self.action == 'FLIP':
            set_input(m, "Engrave", not get_input(m, "Engrave"))
            m.name = "Engrave" if get_input(m, "Engrave") else "Emboss"
            o.update_tag()
        elif self.action == 'HANDLE':
            h = handle_of(m)
            if h is not None:
                for x in context.selected_objects:
                    x.select_set(False)
                h.hide_set(False)
                h.select_set(True)
                context.view_layer.objects.active = h
        elif self.action == 'REMOVE':
            h = handle_of(m)
            logo = get_input(m, "Logo")
            o.modifiers.remove(m)
            if h is not None:
                bpy.data.objects.remove(h)
            if logo is not None:
                logo.hide_set(False)
        return {'FINISHED'}


classes = (MODPRO_OT_emboss, MODPRO_OT_emboss_font, MODPRO_OT_emboss_edit)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
