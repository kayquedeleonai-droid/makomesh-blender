# Mako Mesh — Procedural cables that hang with gravity, wrap around parts and end in connectors
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Real cables: hang between two points with gravity, leave each surface straight out, go around the parts, end in
connectors, and come in bundles. Live: move an end (or the part it is plugged into) and the cable settles again.

Each end is a small handle (an empty) parented to the part it sits on. The cable itself is a mesh rebuilt from a
small position-based rope simulation."""

import random
from math import cos, pi, sin, sqrt

import bmesh
import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

CABLE_KEY = "modpro_cable_end"
_sig = {}
_busy = False


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def _upd(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object) and self.is_cable:
        rebuild(obj, context)


class ModProCable(bpy.types.PropertyGroup):
    is_cable: BoolProperty(default=False, update=lambda self, context: _invalidate())
    end_a: PointerProperty(type=bpy.types.Object)
    end_b: PointerProperty(type=bpy.types.Object)
    slack: FloatProperty(name="Slack", default=1.15, min=1.0, max=4.0, update=_upd,
                         description="Cable length compared to the straight distance (1 = tight)")
    radius: FloatProperty(name="Thickness", default=0.01, min=1e-5, subtype='DISTANCE', precision=4, update=_upd,
                          description="Cable radius")
    stiff: FloatProperty(name="Stiff Ends", default=0.5, min=0.0, max=3.0, update=_upd,
                         description="How far the cable leaves each surface straight out before it bends")
    segments: IntProperty(name="Detail", default=40, min=6, max=200, update=_upd)
    sides: IntProperty(name="Sides", default=10, min=3, max=32, update=_upd)
    count: IntProperty(name="Cables", default=1, min=1, max=12, update=_upd, description="Cables in the bundle")
    spread: FloatProperty(name="Spacing", default=2.4, min=2.0, max=10.0, update=_upd,
                          description="Distance between cables of a bundle, in thicknesses")
    vary: FloatProperty(name="Variation", default=0.15, min=0.0, max=1.0, update=_upd,
                        description="Each cable of a bundle hangs a bit differently")
    avoid: BoolProperty(name="Avoid Parts", default=True, update=_upd,
                        description="The cable goes around the parts its ends are plugged into (and Avoid list)")
    avoid_all: BoolProperty(name="Avoid Everything", default=False, update=_upd,
                            description="Also go around every other visible part (slower)")
    floor: BoolProperty(name="Rest on Floor", default=True, update=_upd,
                        description="The cable lies down at the bottom of the parts it is plugged into")
    connector: EnumProperty(name="Ends", default='PLUG', update=_upd, items=[
        ('NONE', "Bare", "No connector"), ('SLEEVE', "Sleeve", "A plain sleeve"),
        ('PLUG', "Plug", "Plug with a flange on the surface"), ('JACK', "Round Jack", "Ribbed round connector")])
    seed: IntProperty(name="Seed", default=0, update=_upd)


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------

def _colliders(context, cab, cable_obj):
    objs = set()
    if cab.avoid:
        for e in (cab.end_a, cab.end_b):
            if e is not None and e.parent is not None and e.parent.type == 'MESH':
                objs.add(e.parent)
    if cab.avoid_all:
        for o in context.view_layer.objects:
            if o.type == 'MESH' and o.visible_get() and not o.modpro_cable.is_cable and o.display_type not in {'WIRE', 'BOUNDS'}:
                objs.add(o)
    objs.discard(cable_obj)
    dg = context.evaluated_depsgraph_get()
    out = []
    for o in objs:
        try:
            bvh = BVHTree.FromObject(o, dg)
        except (ValueError, RuntimeError):
            continue
        mw = o.matrix_world
        sc = max(abs(v) for v in mw.to_scale()) or 1.0
        out.append((bvh, mw.inverted(), mw, mw.inverted().transposed().to_3x3(), sc))
    return out


def _push_out(p, cols, r):
    for bvh, inv, mw, nmat, sc in cols:
        lp = inv @ p
        loc, nrm, _i, dist = bvh.find_nearest(lp)
        if loc is None:
            continue
        wloc = mw @ loc
        wn = (nmat @ nrm).normalized()
        v = p - wloc
        dist = v.length
        side = v.dot(wn)
        if side < -0.5 * dist:                  # clearly behind the face: inside the part
            p = wloc + wn * r
        elif dist < r:                          # touching: push straight away from the nearest point
            p = wloc + (v / dist if dist > 1e-9 else wn) * r
    return p


def hang(a0, a1, b1, b0, length, n, cols, r, iters=90, gravity=Vector((0, 0, -1)), floor=None):
    """Rope from a1 to b1 (a0 / b0: fixed plug points before them). Returns the point list a0..b0."""
    D = (b1 - a1).length
    total = max(length, D * 1.0001)
    pts = []
    sag = sqrt(max(0.0, 3.0 / 8.0 * D * (total - D))) if D > 1e-9 else total / 2
    for i in range(n + 1):
        t = i / n
        p = a1.lerp(b1, t) + gravity * (4 * sag * t * (1 - t))
        pts.append(p)
    seg = total / n

    def lengths(passes):
        for _pass in range(passes):
            for i in range(n):
                d = pts[i + 1] - pts[i]
                ln = d.length
                if ln < 1e-12:
                    continue
                corr = d * ((ln - seg) / ln)
                if i == 0:
                    pts[i + 1] = pts[i + 1] - corr
                elif i + 1 == n:
                    pts[i] = pts[i] + corr
                else:
                    pts[i] = pts[i] + corr * 0.5
                    pts[i + 1] = pts[i + 1] - corr * 0.5

    def bend(k):
        """Bending stiffness: pull each point towards the line of its neighbours (no tiny kinks)."""
        for i in range(1, n):
            pts[i] = pts[i].lerp((pts[i - 1] + pts[i + 1]) * 0.5, k)

    def floor_clamp():
        if floor is not None:
            on = []
            for i in range(1, n):
                if pts[i].z < floor + r * 1.05:
                    pts[i].z = floor + r
                    on.append(i)
            for i in on:                                    # friction: lying cable relaxes into a smooth curve
                pts[i] = pts[i].lerp((pts[i - 1] + pts[i + 1]) * 0.5, 0.45)
                pts[i].z = max(pts[i].z, floor + r)

    for it in range(iters):
        g_step = seg * 0.05 * (1.0 - it / iters)          # gravity fades so the rope ends at its own length
        for i in range(1, n):
            pts[i] = pts[i] + gravity * g_step
        lengths(8)
        bend(0.25)
        if cols and it % 2 == 0:
            for i in range(1, n):
                pts[i] = _push_out(pts[i], cols, r * 1.02)
        floor_clamp()
    for _k in range(10):                                   # settle: length first, then contacts
        bend(0.15)
        lengths(6)
        if cols:
            for i in range(1, n):
                pts[i] = _push_out(pts[i], cols, r * 1.02)
        floor_clamp()
    if cols:
        for i in range(1, n):
            pts[i] = _push_out(pts[i], cols, r * 1.02)
    return [a0] + pts + [b0]


def _smooth(pts, sub=3):
    """Catmull-Rom through the points."""
    out = []
    n = len(pts)
    for i in range(n - 1):
        p0, p1, p2 = pts[max(i - 1, 0)], pts[i], pts[i + 1]
        p3 = pts[min(i + 2, n - 1)]
        for k in range(sub):
            t = k / sub
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                              + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    out.append(pts[-1])
    clean = [out[0]]
    for p in out[1:]:
        if (p - clean[-1]).length > 1e-7:
            clean.append(p)
    return clean


def _tube(bm, pts, r, sides, n0, mat=0, cap=True):
    """Sweep a circle along pts with parallel transport. n0: start reference normal."""
    if len(pts) < 2:
        return
    t = (pts[1] - pts[0]).normalized()
    u = n0 - t * n0.dot(t)
    if u.length < 1e-6:
        u = t.orthogonal()
    u.normalize()
    rings = []
    for i, p in enumerate(pts):
        if 0 < i < len(pts) - 1:
            tn = (pts[i + 1] - pts[i - 1]).normalized()
        else:
            tn = (pts[min(i + 1, len(pts) - 1)] - pts[max(i - 1, 0)]).normalized()
        u = u - tn * u.dot(tn)
        if u.length < 1e-9:
            u = tn.orthogonal()
        u.normalize()
        v = tn.cross(u)
        rings.append([bm.verts.new(p + (u * cos(2 * pi * k / sides) + v * sin(2 * pi * k / sides)) * r)
                      for k in range(sides)])
    for r0, r1 in zip(rings, rings[1:]):
        for k in range(sides):
            f = bm.faces.new((r0[k], r0[(k + 1) % sides], r1[(k + 1) % sides], r1[k]))
            f.smooth = True
            f.material_index = mat
    if cap:
        f = bm.faces.new(list(reversed(rings[0])))
        f.material_index = mat
        f = bm.faces.new(rings[-1])
        f.material_index = mat


def _connector(bm, base, n, r, kind, sides):
    """Connector standing on the surface at `base`, along `n`."""
    if kind == 'NONE':
        return
    z = n.normalized()
    x = z.orthogonal().normalized()
    rot = Matrix((x, z.cross(x), z)).transposed().to_4x4()

    def cyl(r1, r2, z0, z1, segs=max(sides * 2, 12)):
        m = Matrix.Translation(base + z * ((z0 + z1) / 2)) @ rot
        res = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r1, radius2=r2,
                                    depth=max(z1 - z0, 1e-6), matrix=m)
        for f in {f for v in res['verts'] for f in v.link_faces}:
            f.material_index = 1
            f.smooth = abs(f.normal.dot(z)) < 0.9

    if kind == 'SLEEVE':
        cyl(r * 1.6, r * 1.6, 0.0, r * 5)
        cyl(r * 1.6, r * 1.15, r * 5, r * 7)
    elif kind == 'PLUG':
        cyl(r * 2.6, r * 2.6, -r * 0.2, r * 0.6)
        cyl(r * 1.7, r * 1.7, r * 0.6, r * 5)
        cyl(r * 1.7, r * 1.15, r * 5, r * 8)
    elif kind == 'JACK':
        cyl(r * 2.8, r * 2.8, -r * 0.2, r * 0.8)
        for k in range(4):
            z0 = r * (0.8 + k * 1.1)
            cyl(r * 2.2, r * 2.2, z0, z0 + r * 0.7)
            cyl(r * 1.9, r * 1.9, z0 + r * 0.7, z0 + r * 1.1)
        cyl(r * 1.9, r * 1.15, r * 5.2, r * 8)


def floor_height(cab):
    zs = []
    for e in (cab.end_a, cab.end_b):
        p = e.parent if e is not None else None
        if p is not None:
            zs += [(p.matrix_world @ Vector(c)).z for c in p.bound_box]
        elif e is not None:
            zs.append(e.matrix_world.translation.z)
    return min(zs) if zs else 0.0


def _end_frame(e):
    m = e.matrix_world
    return m.translation.copy(), (m.to_3x3() @ Vector((0, 0, 1))).normalized(), (m.to_3x3() @ Vector((1, 0, 0))).normalized()


def _stub(cab):
    if cab.connector == 'NONE':
        return cab.radius * (2 + 8 * cab.stiff)
    return cab.radius * (8 + 6 * cab.stiff)


def rebuild(obj, context=None):
    """Simulate and rebuild the cable mesh (world positions written in the object's space)."""
    global _busy
    cab = obj.modpro_cable
    if not cab.is_cable or cab.end_a is None or cab.end_b is None or obj.mode == 'EDIT':
        return False
    context = context or bpy.context
    _busy = True
    try:
        pa, na, xa = _end_frame(cab.end_a)
        pb, nb, xb = _end_frame(cab.end_b)
        r = cab.radius
        stub = _stub(cab)
        cols = _colliders(context, cab, obj)
        rnd = random.Random(cab.seed)
        bm = bmesh.new()
        # bundle: cables side by side across the run
        side = (pb - pa).cross(Vector((0, 0, 1)))
        if side.length < 1e-6:
            side = xa
        side.normalize()
        sa = (side - na * side.dot(na)).normalized() if (side - na * side.dot(na)).length > 1e-6 else xa
        sb = (side - nb * side.dot(nb)).normalized() if (side - nb * side.dot(nb)).length > 1e-6 else xb
        gap = r * cab.spread
        for k in range(cab.count):
            o = (k - (cab.count - 1) / 2) * gap
            a0, b0 = pa + sa * o, pb + sb * o
            a1, b1 = a0 + na * stub, b0 + nb * stub
            # the straight stub: several fixed points so the cable stays straight there
            length = (b1 - a1).length * cab.slack * (1 + (rnd.uniform(-1, 1) * cab.vary * 0.15 if cab.count > 1 else 0))
            fl = floor_height(cab) if cab.floor else None
            pts = hang(a0, a1, b1, b0, length, cab.segments, cols, r, floor=fl)
            pts = [a0, a0.lerp(a1, 0.5)] + pts[1:-1] + [b0.lerp(b1, 0.5), b0]
            pts = _smooth(pts, 3)
            keep = 6                    # the straight end stubs stay as they are
            if cols:                    # the smooth curve may cut a corner between sim points: push it out too
                for _pass in range(2):
                    for i in range(keep, len(pts) - keep):
                        pts[i] = _push_out(pts[i], cols, r * 1.03)
                    for i in range(keep, len(pts) - keep):
                        pts[i] = pts[i].lerp((pts[i - 1] + pts[i + 1]) * 0.5, 0.3)
                for i in range(keep, len(pts) - keep):
                    pts[i] = _push_out(pts[i], cols, r * 1.03)
            if fl is not None:
                for i in range(keep, len(pts) - keep):
                    if pts[i].z < fl + r:
                        pts[i].z = fl + r
            _tube(bm, pts, r, cab.sides, xa, mat=0)
            _connector(bm, a0, na, r, cab.connector, cab.sides)
            _connector(bm, b0, nb, r, cab.connector, cab.sides)
        bm.transform(obj.matrix_world.inverted())
        bm.normal_update()
        bm.to_mesh(obj.data)
        bm.free()
        obj.data.update()
        _sig[obj.name] = signature(obj)
    finally:
        _busy = False
    return True


def signature(obj):
    cab = obj.modpro_cable
    parts = [tuple(round(v, 6) for row in obj.matrix_world for v in row)]
    for e in (cab.end_a, cab.end_b):
        if e is None:
            return None
        parts.append(tuple(round(v, 6) for row in e.matrix_world for v in row))
        if cab.avoid and e.parent is not None:
            parts.append(tuple(round(v, 6) for row in e.parent.matrix_world for v in row))
    return tuple(parts)


_cable_cache = {"key": None, "names": ()}


def _invalidate(*_args):
    _cable_cache["key"] = None


def cables(scene=None):
    """Cable objects. The full scan of bpy.data.objects runs only when objects were added or removed (or after
    load / undo / a cable was made): every depsgraph update asks for this list."""
    objs = bpy.data.objects
    key = len(objs)
    if _cable_cache["key"] != key:
        _cable_cache["names"] = tuple(o.name for o in objs if o.type == 'MESH' and o.modpro_cable.is_cable)
        _cable_cache["key"] = key
    out = []
    for n in _cable_cache["names"]:
        o = objs.get(n)
        if o is None or o.type != 'MESH' or not o.modpro_cable.is_cable:
            _cable_cache["key"] = None              # renamed / changed: scan again next time
            continue
        out.append(o)
    return out


@persistent
def _on_depsgraph(scene, depsgraph):
    if _busy:
        return
    cs = cables()
    if not cs:
        return
    for o in cs:
        try:
            if o.name not in scene.objects or o.mode == 'EDIT':
                continue
            s = signature(o)
            if s is not None and _sig.get(o.name) != s:
                rebuild(o)
        except ReferenceError:
            pass


# ---------------------------------------------------------------------------
# Creating
# ---------------------------------------------------------------------------

def _materials(me):
    rub = bpy.data.materials.get("Mako Cable")
    if rub is None:
        rub = bpy.data.materials.new("Mako Cable")
        rub.diffuse_color = (0.03, 0.03, 0.035, 1)
        rub.use_nodes = True
        b = rub.node_tree.nodes.get("Principled BSDF")
        if b:
            b.inputs["Base Color"].default_value = (0.03, 0.03, 0.035, 1)
            b.inputs["Roughness"].default_value = 0.45
    met = bpy.data.materials.get("Mako Connector")
    if met is None:
        met = bpy.data.materials.new("Mako Connector")
        met.diffuse_color = (0.7, 0.7, 0.72, 1)
        met.use_nodes = True
        b = met.node_tree.nodes.get("Principled BSDF")
        if b:
            b.inputs["Base Color"].default_value = (0.75, 0.75, 0.78, 1)
            b.inputs["Metallic"].default_value = 1.0
            b.inputs["Roughness"].default_value = 0.3
    me.materials.append(rub)
    me.materials.append(met)


def _end(context, name, loc, normal, parent, size):
    e = bpy.data.objects.new(name, None)
    e.empty_display_type = 'SINGLE_ARROW'
    e.empty_display_size = size
    e.show_in_front = True
    e.hide_render = True
    coll = parent.users_collection[0] if parent is not None and parent.users_collection else context.collection
    coll.objects.link(e)
    z = Vector(normal).normalized()
    x = z.orthogonal().normalized()
    m = Matrix((x, z.cross(x), z)).transposed().to_4x4()
    m.translation = loc
    e.matrix_world = m
    if parent is not None:
        e.parent = parent
        e.matrix_parent_inverse = parent.matrix_world.inverted()
    return e


def default_radius(context, a, b):
    from .measure import real_unit
    d = (Vector(b) - Vector(a)).length
    if real_unit(context.scene):
        return max(min(d * 0.012, 0.01), 0.0015)
    return max(d * 0.012, 1e-4)


def make_cable(context, a, b, radius=None, **params):
    """a / b: (location, normal, part or None). Returns the cable object."""
    radius = radius or default_radius(context, a[0], b[0])
    me = bpy.data.meshes.new("Cable")
    obj = bpy.data.objects.new("Cable", me)
    coll = a[2].users_collection[0] if a[2] is not None and a[2].users_collection else context.collection
    coll.objects.link(obj)
    _materials(me)
    ea = _end(context, "Cable End A", a[0], a[1], a[2], radius * 6)
    eb = _end(context, "Cable End B", b[0], b[1], b[2], radius * 6)
    ea[CABLE_KEY] = eb[CABLE_KEY] = obj.name
    cab = obj.modpro_cable
    cab.is_cable = False
    cab.end_a, cab.end_b = ea, eb
    cab.radius = radius
    for k, v in params.items():
        setattr(cab, k, v)
    cab.is_cable = True
    _invalidate()
    rebuild(obj, context)
    return obj


def surface_point(context, mouse):
    region, rv3d = context.region, context.region_data
    o = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
    d = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
    dg = context.evaluated_depsgraph_get()
    hit, loc, nrm, _i, ob, _m = context.scene.ray_cast(dg, o, d)
    if hit and ob is not None and not ob.original.modpro_cable.is_cable:
        return loc, (nrm if nrm.dot(d) < 0 else -nrm), ob.original
    if abs(d.z) > 1e-9 and -o.z / d.z > 0:
        return o + d * (-o.z / d.z), Vector((0, 0, 1)), None
    # nothing under the mouse and no ground in sight (looking level or up): a point at the 3D cursor's depth,
    # facing the view, so a cable can always be drawn in empty space
    c = context.scene.cursor.location
    t = (c - o).dot(d)
    p = o + d * max(t, 0.1)
    return p, -d.normalized(), None


def _draw_preview(op, context):
    import gpu
    from gpu_extras.batch import batch_for_shader
    if op.first is None:
        return
    pts = [op.first[0]] + ([op.hover[0]] if op.hover is not None else [])
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    gpu.state.line_width_set(2.0)
    if len(pts) == 2:
        b = batch_for_shader(sh, 'LINES', {"pos": pts})
        sh.uniform_float("color", (1.0, 0.75, 0.2, 0.9))
        b.draw(sh)
    gpu.state.point_size_set(10.0)
    b = batch_for_shader(sh, 'POINTS', {"pos": pts})
    sh.uniform_float("color", (1, 1, 1, 1))
    b.draw(sh)
    gpu.state.point_size_set(1.0)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


class MODPRO_OT_cable_draw(bpy.types.Operator):
    """Click where the cable starts and where it ends (on parts or the ground). It hangs, goes around the parts and
plugs in. Esc cancels"""
    bl_idname = "modpro.cable_draw"
    bl_label = "Draw Cable"
    bl_options = {'REGISTER', 'UNDO'}

    connector: EnumProperty(name="Ends", default='PLUG', items=[
        ('NONE', "Bare", ""), ('SLEEVE', "Sleeve", ""), ('PLUG', "Plug", ""), ('JACK', "Round Jack", "")])
    count: IntProperty(name="Cables", default=1, min=1, max=12)

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.first = None
        self.hover = None
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_preview, (self, context), 'WINDOW', 'POST_VIEW')
        context.window.cursor_modal_set('CROSSHAIR')
        context.workspace.status_text_set("Draw Cable: click the start, then the end · Esc: cancel")
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        context.window.cursor_modal_restore()
        context.workspace.status_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        if event.type == 'MOUSEMOVE':
            self.hover = surface_point(context, mouse) if self.first is not None else None
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            hit = surface_point(context, mouse)
            if hit is None:
                return {'RUNNING_MODAL'}
            if self.first is None:
                self.first = hit
                return {'RUNNING_MODAL'}
            self._end(context)
            if (hit[0] - self.first[0]).length < 1e-6:
                return {'CANCELLED'}
            obj = make_cable(context, self.first, hit, connector=self.connector, count=self.count)
            _select(context, obj)
            return {'FINISHED'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


def _select(context, obj):
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj


class MODPRO_OT_cable_add(bpy.types.Operator):
    """Cable between the selection: 2 vertices (Edit Mode) or 2 parts (it plugs into the facing sides)"""
    bl_idname = "modpro.cable_add"
    bl_label = "Cable from Selection"
    bl_options = {'REGISTER', 'UNDO'}

    connector: EnumProperty(name="Ends", default='PLUG', items=[
        ('NONE', "Bare", ""), ('SLEEVE', "Sleeve", ""), ('PLUG', "Plug", ""), ('JACK', "Round Jack", "")])
    count: IntProperty(name="Cables", default=1, min=1, max=12)

    def execute(self, context):
        obj = context.active_object
        if context.mode == 'EDIT_MESH' and obj is not None:
            bm = bmesh.from_edit_mesh(obj.data)
            vs = [v for v in bm.verts if v.select]
            if len(vs) != 2:
                self.report({'WARNING'}, "Select exactly 2 vertices")
                return {'CANCELLED'}
            mw = obj.matrix_world
            nm = mw.inverted().transposed().to_3x3()
            ends = [(mw @ v.co, (nm @ v.normal).normalized(), obj) for v in vs]
            bpy.ops.object.mode_set(mode='OBJECT')
        else:
            parts = [o for o in context.selected_objects if o.type == 'MESH' and not o.modpro_cable.is_cable]
            if len(parts) != 2:
                self.report({'WARNING'}, "Select 2 parts (or 2 vertices in Edit Mode)")
                return {'CANCELLED'}
            dg = context.evaluated_depsgraph_get()
            ends = []
            for me_, other in ((parts[0], parts[1]), (parts[1], parts[0])):
                ev = me_.evaluated_get(dg)
                inv = me_.matrix_world.inverted()
                ok, loc, nrm, _i = ev.closest_point_on_mesh(inv @ other.matrix_world.translation)
                mw = me_.matrix_world
                if not ok:
                    ends.append((mw.translation.copy(), Vector((0, 0, 1)), me_))
                else:
                    ends.append((mw @ loc, (mw.inverted().transposed().to_3x3() @ nrm).normalized(), me_))
        c = make_cable(context, ends[0], ends[1], connector=self.connector, count=self.count)
        _select(context, c)
        return {'FINISHED'}


def cable_of(obj):
    if obj is None:
        return None
    if obj.type == 'MESH' and obj.modpro_cable.is_cable:
        return obj
    if obj.get(CABLE_KEY):
        return bpy.data.objects.get(obj[CABLE_KEY])
    return None


class MODPRO_OT_cable_action(bpy.types.Operator):
    """Cable actions"""
    bl_idname = "modpro.cable_action"
    bl_label = "Cable"
    bl_options = {'REGISTER', 'UNDO'}

    action: EnumProperty(name="Action", items=[('ENDS', "Move Ends", ""), ('REMOVE', "Remove", ""), ('FREEZE', "Freeze", ""),
                                ('SETTLE', "Settle", ""), ('RESEED', "Shuffle", "")])

    @classmethod
    def description(cls, context, props):
        return {'ENDS': "Select both ends: move / rotate them (they stay plugged into their parts)",
                'REMOVE': "Delete the cable and its ends",
                'FREEZE': "Keep it as a plain mesh (stops updating, ends removed)",
                'SETTLE': "Hang it again now",
                'RESEED': "Hang the cables of the bundle differently"}[props.action]

    @classmethod
    def poll(cls, context):
        return cable_of(context.active_object) is not None

    def execute(self, context):
        c = cable_of(context.active_object)
        cab = c.modpro_cable
        ends = [e for e in (cab.end_a, cab.end_b) if e is not None]
        if self.action == 'ENDS':
            for o in context.selected_objects:
                o.select_set(False)
            for e in ends:
                e.hide_set(False)
                e.select_set(True)
            context.view_layer.objects.active = ends[0] if ends else c
        elif self.action == 'SETTLE':
            rebuild(c, context)
        elif self.action == 'RESEED':
            cab.seed += 1
        elif self.action in {'REMOVE', 'FREEZE'}:
            cab.is_cable = False
            for e in ends:
                bpy.data.objects.remove(e)
            _sig.pop(c.name, None)
            if self.action == 'REMOVE':
                me = c.data
                bpy.data.objects.remove(c)
                if me.users == 0:
                    bpy.data.meshes.remove(me)
            else:
                _select(context, c)
        return {'FINISHED'}


classes = (ModProCable, MODPRO_OT_cable_draw, MODPRO_OT_cable_add, MODPRO_OT_cable_action)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_cable = PointerProperty(type=ModProCable)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    for hl in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_reload not in hl:
            hl.append(_on_reload)
    _invalidate()


@persistent
def _on_reload(*_args):
    _invalidate()


def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    for hl in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_reload in hl:
            hl.remove(_on_reload)
    del bpy.types.Object.modpro_cable
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
