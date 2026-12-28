# Mako Mesh — Procedural pipes with real bends, hollow wall, flanges and bolts
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Pipes: draw a run on surfaces (or use a curve / selected edges) and get a procedural pipe with real
bends, optional hollow wall, flanges and bolts. Every value stays editable."""

from math import acos, cos, pi, sin, tan

import bpy
import bmesh
import gpu
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, PointerProperty)
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Quaternion, Vector


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def clean_path(pts, eps=1e-6):
    out = []
    for p in pts:
        p = Vector(p)
        if not out or (p - out[-1]).length > eps:
            out.append(p)
    # drop points that lie straight between their neighbours
    i = 1
    while i < len(out) - 1:
        a, b = (out[i] - out[i - 1]).normalized(), (out[i + 1] - out[i]).normalized()
        if a.dot(b) > 0.99999:
            out.pop(i)
        else:
            i += 1
    return out


def centerline(pts, bend_radius, bend_segments):
    """Polyline -> dense centerline with round bends. Returns (points, joints) where joints are the
    indices in points where a straight run meets a bend (for flanges)."""
    pts = clean_path(pts)
    if len(pts) < 2:
        return pts, []
    line = [pts[0]]
    joints = []
    for i in range(1, len(pts) - 1):
        p0, p1, p2 = pts[i - 1], pts[i], pts[i + 1]
        d_in = (p1 - p0).normalized()
        d_out = (p2 - p1).normalized()
        cosang = max(-1.0, min(1.0, d_in.dot(d_out)))
        theta = acos(cosang)            # turn angle
        if theta < 1e-4:
            line.append(p1)
            continue
        if bend_radius <= 1e-5:         # sharp mitred corner
            joints.append(len(line))
            line.append(p1)
            continue
        # keep the bend inside half of each straight run
        r = bend_radius
        lim = min((p1 - p0).length * (0.5 if i > 1 else 0.95), (p2 - p1).length * (0.5 if i < len(pts) - 2 else 0.95))
        t_len = r * tan(theta / 2)
        if t_len > lim:
            t_len = lim
            r = t_len / max(tan(theta / 2), 1e-9)
        a = p1 - d_in * t_len
        b = p1 + d_out * t_len
        axis = d_in.cross(d_out).normalized()
        to_center = axis.cross(d_in).normalized()
        center = a + to_center * r
        joints.append(len(line))
        line.append(a)
        n = max(2, int(bend_segments * theta / (pi / 2)))
        start = a - center
        for k in range(1, n):
            q = Quaternion(axis, theta * k / n)
            line.append(center + q @ start)
        joints.append(len(line))
        line.append(b)
    line.append(pts[-1])
    return line, joints


def frames(line):
    """Parallel-transport frames (tangent, normal) along the centerline, no twisting."""
    n = len(line)
    tangents = []
    for i in range(n):
        if i == 0:
            t = line[1] - line[0]
        elif i == n - 1:
            t = line[-1] - line[-2]
        else:
            t = (line[i + 1] - line[i]).normalized() + (line[i] - line[i - 1]).normalized()
        tangents.append(t.normalized())
    t0 = tangents[0]
    ref = Vector((0, 0, 1)) if abs(t0.z) < 0.9 else Vector((1, 0, 0))
    nrm = t0.cross(ref).cross(t0).normalized()
    normals = [nrm]
    for i in range(1, n):
        q = tangents[i - 1].rotation_difference(tangents[i])
        nrm = (q @ nrm).normalized()
        normals.append(nrm)
    return tangents, normals


def _ring(bm, c, t, nrm, radius, seg, miter=None):
    b = t.cross(nrm)
    out = []
    for k in range(seg):
        d = (nrm * cos(2 * pi * k / seg) + b * sin(2 * pi * k / seg)) * radius
        if miter is not None:
            m, f = miter
            d = d + m * d.dot(m) * (f - 1.0)
        out.append(bm.verts.new(c + d))
    return out


def miters(line):
    """Stretch the ring at each turn so straight runs keep their full radius (1 / cos(half angle))."""
    out = [None]
    for i in range(1, len(line) - 1):
        d_in = (line[i] - line[i - 1]).normalized()
        d_out = (line[i + 1] - line[i]).normalized()
        c = max(-1.0, min(1.0, d_in.dot(d_out)))
        if c > 0.99999:
            out.append(None)
            continue
        half = acos(c) / 2
        out.append(((d_out - d_in).normalized(), 1.0 / max(cos(half), 0.2)))
    out.append(None)
    return out


def _bridge(bm, r0, r1, smooth=True, flip=False):
    seg = len(r0)
    faces = []
    for k in range(seg):
        q = (r0[k], r0[(k + 1) % seg], r1[(k + 1) % seg], r1[k])
        f = bm.faces.new(tuple(reversed(q)) if flip else q)
        f.smooth = smooth
        faces.append(f)
    return faces


def _disc(bm, c, t, nrm, r_out, r_in, thick, seg):
    """A flange: ring plate centred on c, facing t."""
    h = thick / 2
    o0 = _ring(bm, c - t * h, t, nrm, r_out, seg)
    o1 = _ring(bm, c + t * h, t, nrm, r_out, seg)
    i0 = _ring(bm, c - t * h, t, nrm, r_in, seg)
    i1 = _ring(bm, c + t * h, t, nrm, r_in, seg)
    _bridge(bm, o0, o1, smooth=True)
    _bridge(bm, i1, i0, smooth=True)
    for f in _bridge(bm, o1, i1, smooth=False):
        pass
    _bridge(bm, i0, o0, smooth=False)


def _hex(bm, c, axis, radius, height):
    """Hex bolt head standing on c along axis."""
    ref = Vector((0, 0, 1)) if abs(axis.z) < 0.9 else Vector((1, 0, 0))
    u = axis.cross(ref).normalized()
    v = axis.cross(u)
    bot = [bm.verts.new(c + (u * cos(pi / 3 * k) + v * sin(pi / 3 * k)) * radius) for k in range(6)]
    top = [bm.verts.new(x.co + axis * height) for x in bot]
    for k in range(6):
        f = bm.faces.new((bot[k], bot[(k + 1) % 6], top[(k + 1) % 6], top[k]))
        f.smooth = False
    bm.faces.new(tuple(top)).smooth = False
    bm.faces.new(tuple(reversed(bot))).smooth = False


def build_pipe(bm, pts, radius=0.15, wall=0.0, bend_radius=None, segments=16, bend_segments=8,
               flanges='ENDS', flange_scale=1.8, bolts=6):
    """Build the pipe into bm. Returns the dense centerline."""
    if bend_radius is None:
        bend_radius = radius * 3.0
    line, joints = centerline(pts, bend_radius, bend_segments)
    if len(line) < 2:
        return line
    tans, nrms = frames(line)
    mit = miters(line)
    outer = [_ring(bm, c, t, n, radius, segments, m) for c, t, n, m in zip(line, tans, nrms, mit)]
    for r0, r1 in zip(outer, outer[1:]):
        _bridge(bm, r0, r1)
    if wall > 0 and wall < radius:
        inner = [_ring(bm, c, t, n, radius - wall, segments, m) for c, t, n, m in zip(line, tans, nrms, mit)]
        for r0, r1 in zip(inner, inner[1:]):
            _bridge(bm, r1, r0)
        _bridge(bm, inner[0], outer[0], smooth=False)
        _bridge(bm, outer[-1], inner[-1], smooth=False)
    else:
        bm.faces.new(tuple(reversed(outer[0]))).smooth = False
        bm.faces.new(tuple(outer[-1])).smooth = False
    spots = []
    if flanges in {'ENDS', 'ALL'}:
        spots += [0, len(line) - 1]
    if flanges in {'JOINTS', 'ALL'}:
        spots += joints
    fr = radius * flange_scale
    th = radius * 0.35
    for i in sorted(set(spots)):
        c, t, n = line[i], tans[i], nrms[i]
        # ends: flange flush with the pipe end; joints: centred on the joint
        if i == 0:
            c = c + t * th / 2
        elif i == len(line) - 1:
            c = c - t * th / 2
        _disc(bm, c, t, n, fr, radius * 0.999, th, max(segments, 24))
        if bolts > 0:
            b = t.cross(n)
            br = (radius + fr) / 2
            for k in range(bolts):
                a = 2 * pi * (k + 0.5) / bolts
                p = c + (n * cos(a) + b * sin(a)) * br
                for s in (1, -1):
                    _hex(bm, p + t * s * th / 2, t * s, radius * 0.16, radius * 0.12)
    return line


# ---------------------------------------------------------------------------
# Procedural pipe object
# ---------------------------------------------------------------------------

class ModProPipePoint(bpy.types.PropertyGroup):
    co: FloatVectorProperty(size=3, subtype='XYZ')


def _upd(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object):
        rebuild(obj)


class ModProPipe(bpy.types.PropertyGroup):
    is_pipe: BoolProperty(default=False)
    points: CollectionProperty(type=ModProPipePoint)
    radius: FloatProperty(name="Radius", default=0.15, min=1e-5, subtype='DISTANCE', precision=4, update=_upd)
    wall: FloatProperty(name="Wall", default=0.0, min=0.0, subtype='DISTANCE', precision=4, update=_upd,
                        description="Wall thickness: 0 = solid, more = hollow pipe you can see into")
    bend: FloatProperty(name="Bend Radius", default=3.0, min=0.0, soft_max=10.0, update=_upd,
                        description="Bend radius in pipe radii (3 = standard long elbow, 0 = sharp corner)")
    segments: IntProperty(name="Sides", default=16, min=3, max=128, update=_upd)
    bend_segments: IntProperty(name="Bend Steps", default=8, min=1, max=64, update=_upd)
    flanges: EnumProperty(name="Flanges", default='ENDS', update=_upd, items=[
        ('NONE', "None", "Plain pipe"), ('ENDS', "Ends", "Flanges at both ends"),
        ('JOINTS', "Joints", "Flanges where straight runs meet the bends"),
        ('ALL', "All", "Ends and joints")])
    flange_scale: FloatProperty(name="Flange Size", default=1.8, min=1.05, max=5.0, update=_upd)
    bolts: IntProperty(name="Bolts", default=6, min=0, max=32, update=_upd)


def rebuild(obj):
    pp = obj.modpro_pipe
    if not pp.is_pipe or obj.type != 'MESH' or obj.mode == 'EDIT':
        return
    bm = bmesh.new()
    pts = [Vector(p.co) for p in pp.points]
    build_pipe(bm, pts, pp.radius, pp.wall, pp.radius * pp.bend if pp.bend > 0 else 0.0, pp.segments,
               pp.bend_segments, pp.flanges, pp.flange_scale, pp.bolts)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def default_radius(context):
    from .measure import real_unit
    return 0.03 if real_unit(context.scene) else 0.15


def make_pipe(context, world_pts, radius=None, name="Pipe"):
    radius = radius or default_radius(context)
    world_pts = clean_path(world_pts)
    if len(world_pts) < 2:
        return None
    me = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, me)
    context.collection.objects.link(obj)
    origin = world_pts[0].copy()
    obj.location = origin
    pp = obj.modpro_pipe
    pp.is_pipe = False
    for p in world_pts:
        pp.points.add().co = p - origin
    pp.radius = radius
    pp.is_pipe = True
    rebuild(obj)
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


def edge_chain(bm):
    """Selected edges as an ordered chain of world-independent coordinates (or None)."""
    edges = [e for e in bm.edges if e.select]
    if not edges:
        return None
    adj = {}
    for e in edges:
        a, b = e.verts
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    if any(len(v) > 2 for v in adj.values()):
        return None
    ends = [v for v, n in adj.items() if len(n) == 1]
    start = ends[0] if ends else next(iter(adj))
    chain, prev, cur = [start], None, start
    while True:
        nxt = [v for v in adj[cur] if v is not prev]
        if not nxt or nxt[0] is start:
            break
        prev, cur = cur, nxt[0]
        chain.append(cur)
    return [v.co.copy() for v in chain]


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class MODPRO_OT_pipe(bpy.types.Operator):
    """Pipe along the selected curve or the selected edges (Edit Mode). Bends, flanges and bolts stay editable"""
    bl_idname = "modpro.pipe"
    bl_label = "Pipe from Selection"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'CURVE', 'MESH'}

    def execute(self, context):
        o = context.active_object
        pts = None
        if context.mode == 'EDIT_MESH':
            bm = bmesh.from_edit_mesh(o.data)
            chain = edge_chain(bm)
            if chain is None:
                self.report({'WARNING'}, "Select one connected line of edges")
                return {'CANCELLED'}
            pts = [o.matrix_world @ c for c in chain]
            bpy.ops.object.mode_set(mode='OBJECT')
        elif o.type == 'CURVE' and o.data.splines:
            sp = o.data.splines[0]
            src = sp.bezier_points if sp.type == 'BEZIER' else sp.points
            pts = [o.matrix_world @ Vector(p.co[:3]) for p in src]
            if sp.use_cyclic_u and pts:
                pts.append(pts[0])
        if not pts or len(pts) < 2:
            self.report({'WARNING'}, "Select a curve, or edges in Edit Mode, or use Draw Pipe")
            return {'CANCELLED'}
        p = make_pipe(context, pts)
        if p is None:
            self.report({'WARNING'}, "The path is too short")
            return {'CANCELLED'}
        return {'FINISHED'}


def _surface_point(context, region, rv3d, mouse, radius, exclude=()):
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
    dg = context.evaluated_depsgraph_get()
    hit, loc, nrm, _i, ob, _m = context.scene.ray_cast(dg, origin, direction)
    if hit and ob not in exclude:
        return loc + nrm * radius * 1.05, True
    # no surface: the ground plane z = 0, else a plane at view depth
    if abs(direction.z) > 1e-6:
        t = -origin.z / direction.z
        if t > 0:
            p = origin + direction * t
            return p + Vector((0, 0, radius * 1.05)), False
    return origin + direction * 5.0, False


def _axis_lock(prev, p):
    d = p - prev
    axis = max(range(3), key=lambda i: abs(d[i]))
    out = prev.copy()
    out[axis] = p[axis]
    return out


def _draw_preview(op, context):
    pts = list(op.points) + ([op.hover] if op.hover is not None else [])
    if not pts:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    if len(pts) > 1:
        gpu.state.line_width_set(3.0)
        b = batch_for_shader(shader, 'LINE_STRIP', {"pos": pts})
        shader.uniform_float("color", (0.02, 0.71, 0.83, 0.95))
        b.draw(shader)
    gpu.state.point_size_set(9.0)
    b = batch_for_shader(shader, 'POINTS', {"pos": pts})
    shader.uniform_float("color", (1, 1, 1, 1))
    b.draw(shader)
    gpu.state.point_size_set(1.0)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


class MODPRO_OT_pipe_draw(bpy.types.Operator):
    """Draw a pipe: click on surfaces to place the run · Shift keeps it straight along an axis · Backspace undoes · Enter / right-click finishes"""
    bl_idname = "modpro.pipe_draw"
    bl_label = "Draw Pipe"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.points = []
        self.hover = None
        self.radius = default_radius(context)
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_preview, (self, context), 'WINDOW', 'POST_VIEW')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Draw Pipe · Click: add point on a surface · Shift: straight along an axis · "
                                          "Backspace: undo · Enter/Right-click: finish · Esc: cancel")
        return {'RUNNING_MODAL'}

    def _point(self, context, event):
        p, _hit = _surface_point(context, context.region, context.region_data,
                                 (event.mouse_region_x, event.mouse_region_y), self.radius)
        if event.shift and self.points:
            p = _axis_lock(self.points[-1], p)
        return p

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        context.workspace.status_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE' or event.type in {'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.hover = self._point(context, event)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.points.append(self._point(context, event))
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'BACK_SPACE' and event.value == 'PRESS':
            if self.points:
                self.points.pop()
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'ESC' and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type in {'RET', 'NUMPAD_ENTER', 'RIGHTMOUSE', 'SPACE'} and event.value == 'PRESS':
            self._end(context)
            if len(self.points) < 2:
                return {'CANCELLED'}
            make_pipe(context, self.points, self.radius)
            return {'FINISHED'}
        return {'RUNNING_MODAL'}


class MODPRO_OT_pipe_finalize(bpy.types.Operator):
    """Keep the pipe as a normal mesh (stops being editable as a pipe)"""
    bl_idname = "modpro.pipe_finalize"
    bl_label = "Pipe to Mesh"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.modpro_pipe.is_pipe

    def execute(self, context):
        context.active_object.modpro_pipe.is_pipe = False
        return {'FINISHED'}


classes = (ModProPipePoint, ModProPipe, MODPRO_OT_pipe, MODPRO_OT_pipe_draw, MODPRO_OT_pipe_finalize)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_pipe = PointerProperty(type=ModProPipe)


def unregister():
    del bpy.types.Object.modpro_pipe
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
