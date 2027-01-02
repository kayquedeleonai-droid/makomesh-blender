# Mako Mesh — Loft and Lathe (live)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Loft (a surface through several profiles) and Lathe (turn a profile around an axis, live)."""

import math
import json
from math import pi

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

LOFT_KEY = "modpro_loft"
LATHE = "Lathe"


# ---------------------------------------------------------------------------
# profiles
# ---------------------------------------------------------------------------

def _chain(edges_by_vert, start, closed_hint=None):
    order, prev, cur = [start], None, start
    while True:
        nxt = [v for v in edges_by_vert[cur] if v != prev]
        if not nxt or nxt[0] == start:
            return order, bool(nxt) and nxt[0] == start
        prev, cur = cur, nxt[0]
        if cur in order:
            return order, True
        order.append(cur)


def profile_points(context, obj):
    """World points of a profile object (curve, or mesh edges / the border of its faces) and whether it is closed."""
    dg = context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    try:
        me = ev.to_mesh()
    except RuntimeError:
        return None, False
    try:
        mw = obj.matrix_world
        if me.polygons:
            count = {}
            for p in me.polygons:
                for k in p.edge_keys:
                    count[k] = count.get(k, 0) + 1
            keys = [k for k, c in count.items() if c == 1]
        else:
            keys = [tuple(e.vertices) for e in me.edges]
        if not keys:
            return None, False
        nb = {}
        for a, b in keys:
            nb.setdefault(a, []).append(b)
            nb.setdefault(b, []).append(a)
        if any(len(v) > 2 for v in nb.values()):
            # several borders: keep the longest one
            pass
        ends = [v for v, n in nb.items() if len(n) == 1]
        start = ends[0] if ends else next(iter(nb))
        order, closed = _chain(nb, start)
        pts = [mw @ me.vertices[i].co for i in order]
        return pts, closed and not ends
    finally:
        ev.to_mesh_clear()


def resample(pts, closed, n):
    """n points evenly spaced along the polyline."""
    seq = pts + [pts[0]] if closed else list(pts)
    seg = [(seq[i + 1] - seq[i]).length for i in range(len(seq) - 1)]
    total = sum(seg)
    if total < 1e-12:
        return [pts[0].copy() for _ in range(n)]
    count = n if closed else n - 1
    out, i, acc = [], 0, 0.0
    for k in range(n):
        target = total * k / count
        while i < len(seg) - 1 and acc + seg[i] < target:
            acc += seg[i]
            i += 1
        t = 0.0 if seg[i] < 1e-12 else (target - acc) / seg[i]
        out.append(seq[i].lerp(seq[i + 1], max(0.0, min(1.0, t))))
    return out


def align(prev, cur, closed):
    n = len(cur)
    if closed:
        best = None
        for rev in (False, True):
            c = list(reversed(cur)) if rev else cur
            for off in range(n):
                cost = sum((prev[i] - c[(i + off) % n]).length_squared for i in range(n))
                if best is None or cost < best[0]:
                    best = (cost, [c[(i + off) % n] for i in range(n)])
        return best[1]
    a = sum((prev[i] - cur[i]).length_squared for i in range(n))
    b = sum((prev[i] - cur[n - 1 - i]).length_squared for i in range(n))
    return list(cur) if a <= b else list(reversed(cur))


def order_profiles(objs):
    """Chain the profiles by distance, starting at the one farthest from the middle."""
    if len(objs) < 3:
        return list(objs)
    centers = {o: o.matrix_world.translation.copy() for o in objs}
    mid = sum(centers.values(), Vector()) / len(objs)
    cur = max(objs, key=lambda o: (centers[o] - mid).length)
    out, left = [cur], set(objs) - {cur}
    while left:
        cur = min(left, key=lambda o: (centers[o] - centers[out[-1]]).length)
        out.append(cur)
        left.discard(cur)
    return out


def _catmull(p0, p1, p2, p3, t):
    t2, t3 = t * t, t * t * t
    return 0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)


def loft_rows(profiles, segments, smooth):
    rows = []
    m = len(profiles)
    for k in range(m - 1):
        steps = segments + 1
        for s in range(steps):
            t = s / steps
            if s == 0:
                rows.append(profiles[k])
                continue
            p0 = profiles[max(k - 1, 0)]
            p1, p2 = profiles[k], profiles[k + 1]
            p3 = profiles[min(k + 2, m - 1)]
            if smooth:
                rows.append([_catmull(p0[i], p1[i], p2[i], p3[i], t) for i in range(len(p1))])
            else:
                rows.append([p1[i].lerp(p2[i], t) for i in range(len(p1))])
    rows.append(profiles[-1])
    return rows


def build_loft(bm, rows, closed, cap):
    vs = [[bm.verts.new(p) for p in row] for row in rows]
    n = len(rows[0])
    segs = n if closed else n - 1
    for r0, r1 in zip(vs, vs[1:]):
        for i in range(segs):
            j = (i + 1) % n
            bm.faces.new((r0[i], r0[j], r1[j], r1[i]))
    if cap and closed:
        bm.faces.new(list(reversed(vs[0])))
        bm.faces.new(vs[-1])
    bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    bm.normal_update()


def loft(context, objs, points=0, segments=4, smooth=True, cap=True, target=None):
    """Returns the loft object (new or `target` rebuilt) or an error string."""
    profs = []
    for o in objs:
        pts, closed = profile_points(context, o)
        if not pts or len(pts) < 2:
            return f"'{o.name}' has no profile (use curves or edge loops)"
        profs.append((o, pts, closed))
    closed = all(c for _o, _p, c in profs)
    n = points or max(len(p) for _o, p, _c in profs)
    n = max(n, 3 if closed else 2)
    ordered = order_profiles([o for o, _p, _c in profs])
    by = {o: (p, c) for o, p, c in profs}
    rs = []
    for o in ordered:
        r = resample(by[o][0], closed, n)
        rs.append(r if not rs else align(rs[-1], r, closed))
    rows = loft_rows(rs, segments, smooth)
    bm = bmesh.new()
    build_loft(bm, rows, closed, cap)
    if target is None:
        me = bpy.data.meshes.new("Loft")
        target = bpy.data.objects.new("Loft", me)
        context.collection.objects.link(target)
    bm.to_mesh(target.data)
    bm.free()
    for p in target.data.polygons:
        p.use_smooth = smooth
    target.data.update()
    target[LOFT_KEY] = json.dumps({"sources": [o.name for o in ordered], "points": points, "segments": segments,
                                   "smooth": smooth, "cap": cap})
    return target


def loft_info(obj):
    try:
        return json.loads(obj.get(LOFT_KEY, ""))
    except (ValueError, TypeError):
        return None


class MODPRO_OT_loft(bpy.types.Operator):
    """Loft: a surface through the selected profiles (curves or edge loops, 2 or more), in order along the path"""
    bl_idname = "modpro.loft"
    bl_label = "Loft"
    bl_options = {'REGISTER', 'UNDO'}

    segments: IntProperty(name="Steps Between", default=4, min=0, max=128)
    points: IntProperty(name="Points per Profile", default=0, min=0, max=1024, description="0 = automatic")
    smooth: BoolProperty(name="Smooth", default=True, description="Flow smoothly through the profiles")
    cap: BoolProperty(name="Cap Ends", default=True, description="Close the ends (closed profiles only)")
    hide_profiles: BoolProperty(name="Hide Profiles", default=True)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and len([o for o in context.selected_objects
                                                 if o.type in {'MESH', 'CURVE'}]) >= 2

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type in {'MESH', 'CURVE'} and not o.get(LOFT_KEY)]
        res = loft(context, objs, self.points, self.segments, self.smooth, self.cap)
        if isinstance(res, str):
            self.report({'WARNING'}, res)
            return {'CANCELLED'}
        for o in objs:
            o.select_set(False)
            if self.hide_profiles:
                o.hide_set(True)
        res.select_set(True)
        context.view_layer.objects.active = res
        return {'FINISHED'}


class MODPRO_OT_loft_update(bpy.types.Operator):
    """Rebuild the loft from its profiles (after you moved or edited them)"""
    bl_idname = "modpro.loft_update"
    bl_label = "Update Loft"
    bl_options = {'REGISTER', 'UNDO'}

    segments: IntProperty(name="Steps Between", default=-1, min=-1, max=128)
    smooth: EnumProperty(name="Smooth", default='KEEP', items=[('KEEP', "Keep", ""), ('ON', "On", ""), ('OFF', "Off", "")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and loft_info(o) is not None

    def execute(self, context):
        obj = context.active_object
        info = loft_info(obj)
        objs = [bpy.data.objects.get(n) for n in info["sources"]]
        if any(o is None for o in objs):
            self.report({'WARNING'}, "A profile of this loft was deleted")
            return {'CANCELLED'}
        seg = info["segments"] if self.segments < 0 else self.segments
        smooth = info["smooth"] if self.smooth == 'KEEP' else self.smooth == 'ON'
        res = loft(context, objs, info["points"], seg, smooth, info["cap"], target=obj)
        if isinstance(res, str):
            self.report({'WARNING'}, res)
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_loft_profiles(bpy.types.Operator):
    """Show and select the loft's profiles to edit them (then Update Loft)"""
    bl_idname = "modpro.loft_profiles"
    bl_label = "Edit Profiles"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and loft_info(o) is not None

    def execute(self, context):
        info = loft_info(context.active_object)
        objs = [o for o in (bpy.data.objects.get(n) for n in info["sources"]) if o is not None]
        for o in context.selected_objects:
            o.select_set(False)
        for o in objs:
            o.hide_set(False)
            o.select_set(True)
        if objs:
            context.view_layer.objects.active = objs[0]
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Lathe (Object Mode, live Screw modifier)
# ---------------------------------------------------------------------------

def lathe_mod(obj):
    m = obj.modifiers.get(LATHE) if obj is not None and hasattr(obj, "modifiers") else None
    return m if m is not None and m.type == 'SCREW' else None


def crisp_lathe(context, obj):
    """The same lathe on a mesh profile: a part like any other, with its corners sharp."""
    m = lathe_mod(obj)
    keep = {k: getattr(m, k) for k in ("axis", "angle", "steps", "render_steps", "use_merge_vertices", "merge_threshold")}
    obj.modifiers.remove(m)
    dg = context.evaluated_depsgraph_get()
    dg.update()
    me = bpy.data.meshes.new_from_object(obj.evaluated_get(dg), depsgraph=dg)
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.delete(bm, geom=bm.faces[:], context='FACES_ONLY')
    k = 'XYZ'.index(keep["axis"])                       # an edge that runs along the axis turns into nothing
    far = lambda v: math.hypot(v.co[(k + 1) % 3], v.co[(k + 2) % 3])        # noqa: E731
    big = max((far(v) for v in bm.verts), default=0.0)
    bmesh.ops.delete(bm, geom=[e for e in bm.edges if all(far(v) < big * 1e-5 for v in e.verts)], context='EDGES')
    bm.to_mesh(me)
    bm.free()
    new = bpy.data.objects.new(obj.name, me)
    for c in obj.users_collection:
        c.objects.link(new)
    new.parent, new.matrix_parent_inverse = obj.parent, obj.matrix_parent_inverse.copy()
    new.matrix_world = obj.matrix_world
    name, data = obj.name, obj.data
    bpy.data.objects.remove(obj)
    if data.users == 0:
        bpy.data.curves.remove(data)
    new.name = name
    n = new.modifiers.new(LATHE, 'SCREW')
    for k, v in keep.items():
        setattr(n, k, v)
    n.screw_offset, n.use_normal_calculate, n.use_smooth_shade = 0.0, True, True
    for o in context.selected_objects:
        o.select_set(False)
    new.select_set(True)
    context.view_layer.objects.active = new
    try:
        bpy.ops.object.shade_auto_smooth(angle=0.5236)
    except (RuntimeError, AttributeError):
        pass
    return new


class MODPRO_OT_lathe(bpy.types.Operator):
    """Lathe: turn the profile (curve or mesh edges) around an axis into a round part. Stays live: angle, steps, axis"""
    bl_idname = "modpro.lathe"
    bl_label = "Lathe"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Axis", default='Z', items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    pivot: EnumProperty(name="Center", default='ORIGIN', items=[
        ('ORIGIN', "Part Origin", "Turn around the part's origin"),
        ('CURSOR', "3D Cursor", "Move the origin to the 3D cursor and turn around it")])
    steps: IntProperty(name="Steps", default=32, min=3, max=512)
    angle: FloatProperty(name="Angle", default=2 * pi, min=-2 * pi, max=2 * pi, subtype='ANGLE')
    crisp: BoolProperty(name="Ready for Details", default=False, description="The profile becomes a mesh (the turning stays live): "
                        "its corners look crisp, and panel lines, stencils and cuts go on it")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'MESH', 'CURVE'} and context.mode == 'OBJECT'

    def execute(self, context):
        obj = context.active_object
        if self.pivot == 'CURSOR':
            cur = context.scene.cursor.location.copy()
            local = obj.matrix_world.inverted() @ cur
            if obj.type == 'MESH':
                obj.data.transform(Matrix.Translation(-local))
            else:
                for sp in obj.data.splines:
                    for p in sp.bezier_points:
                        p.co -= local
                        p.handle_left -= local
                        p.handle_right -= local
                    for p in sp.points:
                        p.co = (p.co.x - local.x, p.co.y - local.y, p.co.z - local.z, p.co.w)
            obj.matrix_world.translation = cur
        m = lathe_mod(obj) or obj.modifiers.new(LATHE, 'SCREW')
        m.axis = self.axis
        m.angle = self.angle
        m.steps = m.render_steps = self.steps
        m.screw_offset = 0.0
        m.use_merge_vertices = True
        m.merge_threshold = 1e-4
        m.use_normal_calculate = True
        m.use_smooth_shade = True
        idx = obj.modifiers.find(LATHE)
        if idx > 0:                       # the lathe makes the shape: it goes first
            obj.modifiers.move(idx, 0)
        if self.crisp and obj.type == 'CURVE':
            crisp_lathe(context, obj)
        return {'FINISHED'}


classes = (MODPRO_OT_loft, MODPRO_OT_loft_update, MODPRO_OT_loft_profiles, MODPRO_OT_lathe)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
