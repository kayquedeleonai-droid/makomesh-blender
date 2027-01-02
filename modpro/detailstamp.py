# Mako Mesh — Detail Stamp: place hard-surface details exactly where you point
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Detail Stamp (Hard S): the picked stencil follows the mouse over the part as a real, live cut, flat or curved
surface; every click leaves one. Depth (how far it sinks) and bevel change while you place it, and later in the History.
A stencil knows its place on the part: run the tool with one selected to pick it up and slide it somewhere else."""
import json
import math
import time

import bpy
import gpu
import numpy as np
from bpy.props import EnumProperty, FloatProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from . import detailshapes as DS
from . import patternfill as PF
from . import stencil as ST

_draw = {"handle": None, "lines": ()}
_run = {"on": False, "tick": 0.0, "shape": None, "next": None}      # the stamp that is running, and the shape picked for it
_rings = {}                              # outlines to draw: shape -> its line points
OPEN, AWAY = "MP Preview Open", "mk_away"
PREVIEW = "modpro_preview"               # on the preview object: the name of the part it stands for
_last = {"pattern": 'TRIANGLE', "size": 0.0, "depth": 1.0, "bevel": 0.25, "mode": 'RECESS', "edge": 'ROUND'}


def frame(normal, angle=0.0, up=None):
    """(x, y) on the surface: x level with the part's ground plane, turned by angle."""
    n = normal.normalized()
    x = Vector((0, 0, 1)).cross(n)
    if x.length < 0.05:
        x = Vector((1, 0, 0)) - n * n.x
    x.normalize()
    x = Matrix.Rotation(angle, 3, n) @ x
    return x, n.cross(x)


def frame_matrix(point, normal, angle=0.0):
    x, y = frame(normal, angle)
    m = Matrix((x, y, normal.normalized())).transposed().to_4x4()
    m.translation = point
    return m


def stamp_region(target, size):
    """The square a stencil is drawn in, around its own origin."""
    h = size / 2
    a, b, c, d = ([x * h, y * h, 0.0] for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1)))
    low = -max((Vector(v).length for v in target.bound_box), default=size) * 2.1
    return {"c": [0, 0, 0], "n": [0, 0, 1], "u": [1, 0, 0], "tris": [[a, b, c], [a, c, d]], "hi": 0.0, "lo": 0.0,
            "low": min(low, -size), "stamp": size}


class _Local:
    """A part's surface seen from a stencil's own frame."""

    def __init__(self, surf, m):
        self.surf, self.m, self.i = surf, m, m.inverted_safe()
        self.r, self.ri = m.to_3x3(), self.i.to_3x3()

    def nearest(self, p):
        q, n = self.surf.nearest(self.m @ p)
        return self.i @ Vector(q), (self.ri @ Vector(n)).normalized()

    def point(self, p):
        q = self.surf.bvh.find_nearest(self.m @ p)[0]
        return self.i @ q if q is not None else p


def wrap_at(surf, m, size, cells=9):
    """The ST.Wrap of a stencil at frame m, or None where the surface is flat (or has a hard edge) under it."""
    try:
        w = ST.Wrap(_Local(surf, m), Vector(), Vector((0, 0, 1)), Vector((1, 0, 0)), size * 0.56, size * 0.56, cells)
    except (ValueError, ZeroDivisionError):
        return None
    return None if w.flat() or w.hard() else w


MIRRORS = ("", "X", "Y", "Z", "XY")


def axis_at(target, m, part=None):
    """(point, direction) of what a stencil at frame m goes round, in the part's space: the axis of the turned surface it
    lies on (cylinder, cone, ball), else the normal of the face through the middle of the part."""
    from . import facebend as FB
    from . import facegrid as FG
    n = m.to_3x3().col[2].normalized()
    lo, hi = (Vector(f(v[k] for v in target.bound_box) for k in range(3)) for f in (min, max))
    mid = (lo + hi) / 2
    try:
        w = target.matrix_world
        part = part or FG.bare_part(bpy.context, target, FG.Part(bpy.context, target))
        p = w @ m.translation
        d = (w.to_3x3() @ n).normalized()
        got = FB.find(part, int(part.poly[part.bvh.find_nearest(p)[2]]), d, w.to_3x3())
        if got is not None:
            i = w.inverted()
            return i @ got[0].o, (i.to_3x3() @ got[0].a).normalized()
    except (AttributeError, ValueError, ZeroDivisionError, TypeError, IndexError) as e:
        print("Mako stencils: axis", repr(e))
    return mid, n


def repeat_of(target, m, spin=1, mirror="", old=None):
    """What the cut keeps about its copies, or None for a single one."""
    if spin < 2 and not mirror:
        return None
    o, a = (Vector(old["o"]), Vector(old["a"])) if old else axis_at(target, m)
    lo, hi = (Vector(f(v[k] for v in target.bound_box) for k in range(3)) for f in (min, max))
    return {"spin": int(spin), "mirror": mirror, "o": list(o), "a": list(a), "c": list((lo + hi) / 2)}


def place(target, m, size, surf=None, cutter=None, check=True, draft=False, repeat=None, **params):
    """Make a stencil at frame m (the part's space), or remake / move an existing one. (cutter, message).
    repeat: its copies (repeat_of)."""
    if surf is None:
        surf = PF._surface(target, None, True)
    p = {"layout": 'SINGLE', "across": 1, "margin": 0.0, **params}
    reg = stamp_region(target, size)
    if repeat:
        reg["repeat"] = repeat
    c, msg = PF.apply_pattern(target, reg, p, cutter, matrix=m, wrap=wrap_at(surf, m, size, 5 if draft else 9), check=check, draft=draft)
    if c is None:
        return None, msg
    if cutter is None:
        c.name = f"Stencil {PF.CATALOG[p['pattern']][0]}"
        for x, k, _o in PF.HS.cut_mods(target):
            if k is c:
                x.name = f"Cut {c.name}"
        c.hide_set(True)
    c.matrix_world = target.matrix_world @ m
    return c, msg


def stamp(target, point, normal, size, angle=0.0, **params):
    """One live stencil at a point of the part. Returns (cutter, message)."""
    return place(target, frame_matrix(Vector(point), Vector(normal), angle), size, **params)


def frame_of(target, cutter):
    """The frame a stencil has now on its part (also after it was moved by hand), without its scale."""
    m = target.matrix_world.inverted_safe() @ cutter.matrix_world
    loc, rot, _sc = m.decompose()
    return Matrix.Translation(loc) @ rot.to_matrix().to_4x4()


def rebuild(target, cutter, size=None, **params):
    """Remake a stencil where it is now with other settings."""
    got = PF.stored(cutter)
    if got is None or "stamp" not in got[1]:
        return None, "not a stencil"
    return place(target, frame_of(target, cutter), size or got[1]["stamp"], cutter=cutter,
                 **{"repeat": got[1].get("repeat"), **got[0], **params})


def outline(pattern, size, m, mw, wrap=None):
    """World-space line segments of the shape on the surface."""
    if pattern not in _rings:
        rings = []
        for w in PF.build_shape(pattern)[0][0]:
            for ring in (w[0], *(r for r in w[2:3] if r is not None), *(w[3].get("holes", ()) if len(w) > 3 else ())):
                pts = ring(0.0)
                pts = [pts[i] for i in ST.thin_out([pts], 1e-3)]
                for i, q in enumerate(pts):
                    rings += [(pts[i - 1].x, pts[i - 1].y, 0.004), (q.x, q.y, 0.004)]
        _rings[pattern] = np.array(rings)
    ground = wrap or ST.Flat((0, 0, 0), (0, 0, 1), (1, 0, 0))
    mm = np.array(mw @ m)
    co = ST.lay(_rings[pattern] * size, ground, False)
    return (co @ mm[:3, :3].T + mm[:3, 3]).astype(np.float32)


class Preview:
    """What you see while a stencil is under the mouse: the part baked as it is, with that one cut. The part itself
    waits, hidden. On a big part only a patch around the mouse is cut (ob) and the other faces are just drawn (rest),
    so the speed depends neither on the size of the part nor on the cuts it already has."""
    SMALL = 2500                # faces: below this the whole part is cut

    def __init__(self, target, skip=None):
        self.target, self.cutter, self.bases, self.patch = target, None, [], None
        off = [m for m, c, _o in PF.HS.cut_mods(target) if c is skip and m.show_viewport] if skip is not None else []
        for m in off:
            m.show_viewport = False
        try:
            dg = bpy.context.evaluated_depsgraph_get()
            dg.update()
            self.base = self._bake(target, dg)
        finally:
            for m in off:
                m.show_viewport = True
        self.ob, self.rest = self._object(self.base), self._object(self.base)
        for a, b in zip(target.material_slots, self.ob.material_slots):
            if a.link == 'OBJECT':                  # the meshes get what the object shows
                self.base.materials[b.slot_index] = a.material
        self.was, self.quiet = target.hide_viewport, []
        self._read()

    def hide(self):
        """The part waits. Its cutters too: one that is not off keeps the whole part being evaluated."""
        self.target.hide_viewport = True
        for c in self.target.children:
            if c.get(PF.HS.CUTTER_TAG) is not None and not c.hide_viewport:
                c.hide_viewport = True
                self.quiet.append(c.name)

    def _object(self, me):
        t = self.target
        ob = bpy.data.objects.new("MP Stencil Preview", me)
        ob[PREVIEW] = t.name
        for col in (t.users_collection or [bpy.context.scene.collection])[:1]:
            col.objects.link(ob)
        ob.matrix_world = t.matrix_world
        for key in ("show_wire", "show_all_edges", "color"):
            setattr(ob, key, getattr(t, key))
        sp = getattr(bpy.context, "space_data", None)
        if sp is not None and sp.type == 'VIEW_3D' and sp.local_view is not None:
            ob.local_view_set(sp, True)
        return ob

    @staticmethod
    def _bake(ob, dg):
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        me.name = "MP Stencil Preview"
        a = me.attributes.get("custom_normal")
        if a is not None and a.data_type != 'INT16_2D':        # plain vectors: the faces of a cut would get none and turn black
            nor = np.empty(len(me.loops) * 3, np.float32)
            me.corner_normals.foreach_get("vector", nor)
            me.attributes.remove(a)
            me.normals_split_custom_set(nor.reshape(-1, 3))
        return me

    def _read(self):
        """The base as arrays, to take patches out of it."""
        self.whole()
        me, n = self.base, len(self.base.polygons)
        self.data = None
        if n < self.SMALL or not PF.HS._is_closed(self.ob):
            return

        def get(what, key, kind, k=1):
            a = np.empty(len(what) * k, kind)
            what.foreach_get(key, a)
            return a.reshape(-1, k) if k > 1 else a
        d = dict(co=get(me.vertices, "co", np.float32, 3), start=get(me.polygons, "loop_start", np.int32),
                 total=get(me.polygons, "loop_total", np.int32), vert=get(me.loops, "vertex_index", np.int32),
                 edge=get(me.loops, "edge_index", np.int32), mid=get(me.polygons, "center", np.float32, 3),
                 mat=get(me.polygons, "material_index", np.int32), smooth=get(me.polygons, "use_smooth", bool),
                 sharp=get(me.edges, "use_edge_sharp", bool), nor=get(me.corner_normals, "vector", np.float32, 3))
        d["face"] = np.repeat(np.arange(n), d["total"])
        far = np.linalg.norm(d["co"][d["vert"]] - d["mid"][d["face"]], axis=1)
        d["r"] = np.maximum.reduceat(far, d["start"])
        self.data = d

    def whole(self):
        """Cut the whole part."""
        old = self.ob.data
        self.patch = None
        self.ob.data = self.base
        if old is not self.base and old.users == 0:
            bpy.data.meshes.remove(old)
        m = self.ob.modifiers.get(OPEN)
        if m is not None:
            self.ob.modifiers.remove(m)
        self.rest.hide_viewport = True

    def near(self, m, size, depth):
        """Have a patch ready around a stencil at frame m."""
        if self.data is None:
            return
        c, n = np.array(m.translation), np.array(m.to_3x3().col[2])
        if self.patch is not None:
            pc, pr, pd = self.patch
            if np.linalg.norm(c - pc) + size * 0.8 < pr and depth < pd:
                return
        d, rad, deep = self.data, size * 1.2, max(depth * 1.5, size * 0.3)
        hit = np.linalg.norm(d["mid"] - c, axis=1) - d["r"] < rad
        faces = self._joined(np.flatnonzero(hit), c)
        if len(faces) > len(d["mid"]) * 0.7:
            self.patch = None
            self.whole()
            self.patch = (c, rad, math.inf)
            return
        me = self._solid(faces, c - n * (rad * 2 + deep * 4))
        if me is None:
            self.whole()
            self.patch = (c, rad, math.inf)
            return
        old, self.ob.data = self.ob.data, me
        if old is not self.base and old.users == 0:
            bpy.data.meshes.remove(old)
        self.patch = (c, rad, deep)
        mask = np.zeros(len(d["mid"]), np.int32)
        mask[faces] = 1
        a = self.base.attributes.get(AWAY) or self.base.attributes.new(AWAY, 'INT', 'FACE')
        a.data.foreach_set("value", mask)
        self.base.update_tag()
        for ob in (self.ob, self.rest):
            if ob.modifiers.get(OPEN) is None:
                x = ob.modifiers.new(OPEN, 'NODES')
                x.node_group = _open_group()
                if hasattr(x, "use_pin_to_last"):
                    x.use_pin_to_last = True
        self.rest.hide_viewport = False

    def _joined(self, faces, c):
        """Of these faces, the ones that hang together with the face nearest to c."""
        d = self.data
        on = np.zeros(len(d["mid"]), bool)
        on[faces] = True
        first = self.target_face(c)
        if first is None or not on[first]:
            return faces
        loops = np.flatnonzero(on[d["face"]])
        order = loops[np.argsort(d["edge"][loops], kind="stable")]
        e, f = d["edge"][order], d["face"][order]
        same = np.flatnonzero(e[1:] == e[:-1])
        a, b = f[same], f[same + 1]
        mark = np.zeros(len(on), bool)
        mark[first] = True
        while True:
            go = mark[a] != mark[b]
            if not go.any():
                break
            mark[a[go]] = mark[b[go]] = True
        return np.flatnonzero(mark)

    def target_face(self, c):
        ok, _p, _n, i = self.ob.closest_point_on_mesh(Vector(c)) if self.ob.data is self.base else (False, 0, 0, 0)
        if ok:
            return i
        d = self.data
        return int(np.argmin(np.linalg.norm(d["mid"] - c, axis=1) - d["r"]))

    def _solid(self, faces, tip):
        """A closed mesh: the faces, and a cone from their border down to a point inside the part (marked AWAY)."""
        d = self.data
        total = d["total"][faces]
        begin = np.concatenate(([0], np.cumsum(total)[:-1]))
        loops = np.repeat(d["start"][faces] - begin, total) + np.arange(total.sum())
        vert, edge = d["vert"][loops], d["edge"][loops]
        after = np.arange(len(loops)) + 1
        after[begin + total - 1] = begin
        many = np.bincount(edge, minlength=len(d["sharp"]))
        rim = np.flatnonzero(many[edge] == 1)
        used, new = np.unique(vert, return_inverse=True)
        new = new.reshape(-1)
        a, b = new[rim], new[after[rim]]
        if not len(rim) or len(np.unique(a)) != len(a) or len(np.unique(b)) != len(b):
            return None                                  # the border touches itself
        k = len(used)
        co = np.vstack((d["co"][used], np.array(tip, np.float32)[None]))
        corners = np.concatenate((new, np.column_stack((b, a, np.full(len(a), k))).ravel()))
        me = bpy.data.meshes.new("MP Stencil Preview")
        me.vertices.add(len(co))
        me.vertices.foreach_set("co", co.ravel())
        me.loops.add(len(corners))
        me.loops.foreach_set("vertex_index", corners.astype(np.int32))
        nf = len(faces) + len(a)
        me.polygons.add(nf)
        me.polygons.foreach_set("loop_start", np.concatenate((begin, total.sum() + 3 * np.arange(len(a)))).astype(np.int32))
        me.update(calc_edges=True)
        zero = np.zeros(len(a), np.int32)
        for mat in self.base.materials:
            me.materials.append(mat)
        me.polygons.foreach_set("material_index", np.concatenate((d["mat"][faces], zero)).astype(np.int32))
        me.polygons.foreach_set("use_smooth", np.concatenate((d["smooth"][faces], zero.astype(bool))))
        away = me.attributes.new(AWAY, 'INT', 'FACE')
        away.data.foreach_set("value", np.concatenate((np.zeros(len(faces), np.int32), zero + 1)))
        le = np.empty(len(me.loops), np.int32)
        me.loops.foreach_get("edge_index", le)
        sharp = np.zeros(len(me.edges), bool)
        sharp[le[:len(edge)]] = d["sharp"][edge]
        sharp[le[rim]] = True
        me.edges.foreach_set("use_edge_sharp", sharp)
        me.normals_split_custom_set(np.vstack((d["nor"][loops], np.zeros((3 * len(a), 3), np.float32))))
        return me

    def mod(self):
        return next((m for m, c, _o in PF.HS.cut_mods(self.ob) if c is self.cutter), None)

    def show(self, on):
        m = self.mod() if self.cutter is not None else None
        if m is not None and m.show_viewport != on:
            m.show_viewport = on

    def keep(self):
        """The cut under the mouse stays: it becomes part of the base."""
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        me = self._bake(self.ob, dg)
        self.bases.append(self.base)
        self._set(me)

    def back(self):
        if self.bases:
            old = self.base
            self._set(self.bases.pop())
            bpy.data.meshes.remove(old)

    def _set(self, me):
        self.drop()
        self.whole()
        self.base = self.ob.data = self.rest.data = me
        self._read()

    def drop(self):
        if self.cutter is not None:
            PF._discard(self.ob, self.cutter)
            self.cutter = None
        self.ob.modifiers.clear()
        self.patch = None

    def end(self):
        self.drop()
        mes = {self.ob.data, self.base, *self.bases}
        bpy.data.objects.remove(self.ob)
        bpy.data.objects.remove(self.rest)
        for me in mes:
            if me.users == 0:
                bpy.data.meshes.remove(me)
        g = bpy.data.node_groups.get(OPEN)
        if g is not None and g.users == 0:
            bpy.data.node_groups.remove(g)
        self.target.hide_viewport = self.was
        for name in self.quiet:
            if name in bpy.data.objects:
                bpy.data.objects[name].hide_viewport = False
        show_again(self.target)


def _open_group():
    """Drops the faces marked AWAY."""
    g = bpy.data.node_groups.get(OPEN)
    if g is None:
        g = bpy.data.node_groups.new(OPEN, 'GeometryNodeTree')
        g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
        g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
        n, link = g.nodes, g.links.new
        at = n.new('GeometryNodeInputNamedAttribute')
        at.data_type = 'INT'
        at.inputs["Name"].default_value = AWAY
        gt = n.new('FunctionNodeCompare')
        gt.data_type, gt.operation = 'INT', 'GREATER_THAN'
        link(next(x for x in at.outputs if x.enabled), ST._ab(gt)[0])
        dl = n.new('GeometryNodeDeleteGeometry')
        dl.domain = 'FACE'
        link(n.new('NodeGroupInput').outputs[0], dl.inputs["Geometry"])
        link(gt.outputs[0], dl.inputs["Selection"])
        link(dl.outputs[0], n.new('NodeGroupOutput').inputs[0])
    return g


def show_again(target):
    target.hide_set(False)
    target.select_set(True)
    bpy.context.view_layer.objects.active = target


@bpy.app.handlers.persistent
def _clear_left(_a=None, _b=None):
    """A file saved (or autosaved) in the middle of a stamp opens with the part, not with its preview."""
    for ob in [o for o in bpy.data.objects if o.get(PREVIEW)]:
        part = bpy.data.objects.get(ob[PREVIEW])
        for c in [c for c in ob.children if c.get(PF.HS.CUTTER_TAG) is not None]:
            bpy.data.objects.remove(c)
        bpy.data.objects.remove(ob)
        if part is not None and part.name in bpy.context.view_layer.objects:
            part.hide_viewport = False
            for c in part.children:
                if c.get(PF.HS.CUTTER_TAG) is not None:
                    c.hide_viewport = False


def _draw_cb():
    if not len(_draw["lines"]):
        return
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    gpu.state.line_width_set(2.0)
    b = batch_for_shader(sh, 'LINES', {"pos": _draw["lines"]})
    sh.uniform_float("color", (0.29, 0.87, 0.50, 1.0))
    b.draw(sh)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


def running():
    return _run["on"] and time.perf_counter() - _run["tick"] < 1.0


def shape_now():
    return _run["shape"] if running() else _last["pattern"]


def last():
    return dict(_last)


def remember(**kw):
    """What the Stencils window was set to; a stamp that is running takes it too."""
    _last.update(kw)
    if running():
        _run["set"] = {k: v for k, v in kw.items() if k in {"mode", "edge"}}


def change_to(key):
    """Another shape for the stamp that is running (Stencil Library)."""
    _run["next"] = key


class MODPRO_OT_detail_stamp(bpy.types.Operator):
    """Place a stencil exactly where you point: it cuts live under the mouse, click leaves it there, as many as you want.
    Hold S and move = how deep it sinks, hold B and move = its bevel, wheel = size, Shift + wheel or Q / E = turn,
    A / D = other shape, W / X = other family, Tab = Stencil Library, I = invert (sunk / raised), M = sunk / raised / hole, F = round / flat / sharp edge,
    Ctrl = snap to the middle of the face, R and V = repeat around and mirror (R then Ctrl + wheel = how many), Backspace = take one back.
    With a stencil selected: pick it up and put it somewhere else"""
    bl_idname = "modpro.detail_stamp"
    bl_label = "Detail Stamp"
    bl_options = {'REGISTER', 'UNDO'}

    pattern: EnumProperty(name="Shape", items=PF.pattern_items)
    size: FloatProperty(name="Size", default=0.0, min=0.0, subtype='DISTANCE', options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and context.mode in {'OBJECT', 'EDIT_MESH'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return {'CANCELLED'}
        o = context.active_object
        if context.mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='OBJECT')
        got = PF.stored(o)
        moving = o if got and "stamp" in got[1] and o.parent is not None and o.parent.type == 'MESH' else None
        if moving is None and o.get(PF.HS.CUTTER_TAG) is not None and o.parent is not None:
            o = o.parent
        self._start(context, o.parent if moving else o, moving)
        from .edgetools import overlay_on
        overlay_on()
        self._aim(context, event)
        context.window_manager.modal_handler_add(self)
        self.timer = context.window_manager.event_timer_add(0.02, window=context.window) if context.window else None
        return {'RUNNING_MODAL'}

    def _start(self, context, target, moving=None):
        self.target, self.moving = target, moving
        _run.update(on=True, tick=time.perf_counter(), next=None)
        context.view_layer.objects.active = target
        self.pre = Preview(target, moving)
        self.surf = PF._surface(target, None, True)
        from . import facegrid as FG
        self.part = FG.bare_part(context, target, FG.Part(context, target))      # while it can still be seen: to find its axis
        self.pre.hide()
        self.made, self.spot, self.m, self.wrap = [], None, None, None
        self.dirty, self.seen, self.key = False, 0.0, None
        self.full = False                       # the cut under the mouse is the final one, not the light one
        self.src = self.top = None              # its points over the surface
        self.pending, self.aimed = False, 0.0
        self.cost = 0.0                         # seconds the last cut took
        self.hold = None                        # ('S' | 'B', start x, start value)
        self.params = {}
        self.spin, self.flip, self.axis, self.rep = 1, "", None, None
        if moving is not None:
            p, r = PF.stored(moving)
            self.shape, self.size, self.params = p["pattern"], r["stamp"], dict(p)
            self.mode_, self.angle = PF.resolve({**p, "layout": 'SINGLE'})["mode"], 0.0
            self.edge_ = p["edge"] if p["edge"] in {'CHAMFER', 'SHARP'} else 'ROUND'
            base = self._auto_depth()
            self.deep, self.bevel = (p["depth"] / base if p["depth"] > 0 else 1.0), (p["edge_size"] if p["edge"] != 'SHARP' else 0.0)
            f = frame_of(target, moving)
            x, y = frame(f.to_3x3().col[2])
            u = f.to_3x3().col[0]
            self.angle = math.atan2(u.dot(y), u.dot(x))
            rep = r.get("repeat") or {}
            self.spin, self.flip = rep.get("spin", 1), rep.get("mirror", "")
        else:
            self.shape = self.pattern if self.properties.is_property_set("pattern") else _last["pattern"]
            if self.shape not in PF.CATALOG:
                self.shape = 'TRIANGLE'
            big = max(max(target.dimensions), 1e-4)
            self.size = self.size or (_last["size"] if big * 0.01 < _last["size"] < big else 0.0) or big * 0.2
            self.size /= target.matrix_world.median_scale or 1.0
            self.mode_, self.angle, self.edge_ = _last["mode"], 0.0, _last["edge"]
            self.deep, self.bevel = _last["depth"], _last["bevel"]
        if _draw["handle"] is None and not bpy.app.background:
            _draw["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_cb, (), 'WINDOW', 'POST_VIEW')

    def _auto_depth(self):
        return PF.auto_depth(self.shape, self.mode_, self.size, True)

    def _settings(self):
        keep = {k: self.params[k] for k in ("gap", "width", "corner", "seed") if k in self.params}
        return {**keep, "pattern": self.shape, "mode": self.mode_, "depth": self._auto_depth() * self.deep,
                "edge": self.edge_ if self.bevel > 0.01 else 'SHARP', "edge_size": max(self.bevel, 0.02)}

    # --- aiming ---
    def _aim(self, context, event):
        region, rv3d = context.region, context.region_data
        self.spot, self.pending, self.aimed = None, False, time.perf_counter()
        if region is not None and rv3d is not None:
            co = (event.mouse_region_x, event.mouse_region_y)
            inv = self.target.matrix_world.inverted()
            a = inv @ view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
            d = (inv.to_3x3() @ view3d_utils.region_2d_to_vector_3d(region, rv3d, co)).normalized()
            loc, n = self.surf.ray(a, d)
            if loc is not None:
                if event.ctrl:
                    hit = self._face_middle(loc)
                    loc, n = hit if hit else (loc, n)
                self.spot = (Vector(loc), Vector(n))
        self._changed(context, event)

    def _face_middle(self, p):
        me = self.target.data
        best = min(me.polygons, key=lambda f: abs((p - f.center).dot(f.normal)) * 4 + (p - f.center).length, default=None)
        return (best.center.copy(), best.normal.copy()) if best is not None else None

    def _changed(self, context, event):
        """Something moved or changed: draw the outline now, cut as soon as the mouse lets it."""
        if self.spot is not None:
            self.m = frame_matrix(*self.spot, self.angle)
            self.wrap = wrap_at(self.surf, self.m, self.size, 5)
            mw = self.target.matrix_world
            _draw["lines"] = one = outline(self.shape, self.size, self.m, mw, self.wrap)
            self.rep = self._repeat()
            if self.rep:                        # the copies: their outlines now, their cuts with the click
                w = mw @ self.m
                i = w.inverted()
                _draw["lines"] = np.vstack([(one @ np.array(x.to_3x3().transposed()) + np.array(x.translation)).astype(np.float32)
                                            for x in (w @ c @ i for c in PF.places(self.rep, self.m))])
        else:
            _draw["lines"] = ()
        self.dirty, self.seen = True, time.perf_counter()
        _run["shape"] = self.shape
        self._text(context, event)

    def _repeat(self):
        """The copies where the mouse is now. What they go round is looked up again only on another face."""
        if self.spin < 2 and not self.flip:
            return None
        p, n = self.m.translation, self.m.to_3x3().col[2]
        if self.axis is not None:
            o, a, flat = self.axis
            if flat is not None and abs(n.dot(flat)) > 0.9999 or flat is None and self._on_axis(p, n, o, a):
                return repeat_of(self.target, self.m, self.spin, self.flip, {"o": o, "a": a})
        o, a = axis_at(self.target, self.m, self.part)
        self.axis = (o, a, None if abs(a.dot(n)) < 0.9999 else n.copy())
        return repeat_of(self.target, self.m, self.spin, self.flip, {"o": o, "a": a})

    def _on_axis(self, p, n, o, a):
        """Still on the same turned surface: its normal points away from the axis."""
        out = (p - o) - a * (p - o).dot(a)
        return abs(n.dot(a)) < 0.999 and abs(out.normalized().cross(a).dot(n)) < 0.02

    def _cut(self, full=False):
        """The cut under the mouse, on the preview: a light one while it moves, the final one when it rests.
        With the same settings only its place changes: its points slide over the surface, nothing is rebuilt."""
        self.dirty = False
        pre = self.pre
        if self.spot is None:
            pre.show(False)
            return
        s = self._settings()
        key = (json.dumps(s, sort_keys=True), round(self.size, 9), self.wrap is None)
        if s["mode"] == 'THROUGH':
            pre.whole()
        else:
            pre.near(self.m, self.size, s["depth"])
        # a heavy final cut goes back to the light one as soon as it moves
        if pre.cutter is not None and self.key == key and (self.full if full else not self.full or self.cost <= 0.08):
            if self.wrap is not None:
                src, wrap = self.src, self.wrap if not self.full else wrap_at(self.surf, self.m, self.size) or self.wrap
                wrap.drop = self.drop
                if self.top is not None:
                    src[self.top, 2] = wrap.sag() + self.size * 0.05
                me = pre.cutter.data
                me.vertices.foreach_set("co", ST.lay(src, wrap, full).astype(np.float32).ravel())
                me.update()
            pre.cutter.matrix_world = pre.ob.matrix_world @ self.m
            pre.show(True)
            return
        c, _msg = place(pre.ob, self.m, self.size, self.surf, pre.cutter, check=False, draft=not full, **s)
        if c is None:
            pre.show(False)
            self.key = None
            return
        tone = self.moving.get("modpro_tone", 'PART') if self.moving is not None else 'PART'
        if pre.cutter is None and tone != 'PART':
            c["modpro_tone"] = tone
            place(pre.ob, self.m, self.size, self.surf, c, check=False, draft=not full, **s)
        pre.cutter, self.key, self.full = c, key, full
        self.src, self.drop = np.array(PF.LAST["src"], float), PF.LAST["drop"]
        self.top = np.abs(self.src[:, 2] - PF.LAST["top"]) < self.size * 1e-7 if PF.LAST["top"] is not None else None
        pre.show(True)

    def _text(self, context, event):
        from .edgetools import GOLD, GREY, WHITE, _redraw, hud
        mode = self.mode_
        names = {a: b for a, b, _d in PF.MODES}
        fam = PF.CATALOG[self.shape][2]
        mates = [k for k in PF.KEYS_ if PF.CATALOG[k][2] == fam]
        mates += [] if self.shape in mates else [self.shape]         # taken out of the library meanwhile
        hud(event, [(("MOVE STENCIL · " if self.moving else "DETAIL STAMP · ") + PF.CATALOG[self.shape][0]
                     + f"  ·  {fam} {mates.index(self.shape) + 1}/{len(mates)}", WHITE, 12),
                    (f"{names[mode]} · depth ×{self.deep:.2f} · {dict(PF.EDGE_NAMES)[self.edge_]} edge {self.bevel:.0%}"
                     + (f" · around ×{self.spin}" if self.spin > 1 else "") + (f" · mirror {' + '.join(self.flip)}" if self.flip else "")
                     + ("" if self.moving else f" · {len(self.made)} placed"), GOLD, 11),
                    ("Tab library · click place · hold S depth · hold B bevel · wheel size · Shift+wheel or Q E turn · "
                     "A D shape · W X family · I invert · M hole · F edge · Ctrl middle of face · Enter done", GREY, 9.5),
                    ("R repeat around" + (" · Ctrl+wheel how many" if self.spin > 1 else "") + " · V mirror", GREY, 9.5)])
        _redraw(context)

    # --- placing ---
    def _place(self):
        """Leave the cut under the mouse on the part. False when it would break it."""
        if self.spot is None:
            return False
        pre = self.pre
        self._cut(full=True)
        pre.whole()
        if self.rep and pre.cutter is not None:
            place(pre.ob, self.m, self.size, self.surf, pre.cutter, check=False, repeat=self.rep, **self._settings())
            self.key = None
        if pre.cutter is None or not PF._result_ok(pre.ob, pre.cutter):
            self.key = None
            return False
        solver = pre.mod().node_group.nodes["Boolean"].solver
        c, _msg = place(self.target, self.m, self.size, self.surf, self.moving, check=False, repeat=self.rep, **self._settings())
        if c is None:
            return False
        for m, k, _o in PF.HS.cut_mods(self.target):
            if k is c and m.type == 'NODES':
                for n in m.node_group.nodes:
                    if n.bl_idname == 'GeometryNodeMeshBoolean' and not n.name.endswith("Safe"):
                        n.solver = solver
        pre.hide()
        if self.moving is None:
            self.made.append(c)
            pre.keep()
            self.key = None
        return True

    @staticmethod
    def _ours(context, event):
        from .modalkeys import over_ui
        return not over_ui(context, event)

    def _undo_one(self):
        if self.made:
            PF._discard(self.target, self.made.pop())
            self.pre.drop()
            self.pre.back()
            self.key = None

    def _family(self, way):
        """The first shape of the next family."""
        fams = list(dict.fromkeys(PF.CATALOG[k][2] for k in PF.KEYS_))
        now = PF.CATALOG[self.shape][2]
        f = fams[((fams.index(now) if now in fams else 0) + way) % len(fams)]
        self.shape = next(k for k in PF.KEYS_ if PF.CATALOG[k][2] == f)

    def _end(self, context):
        _run.update(on=False, next=None)
        if getattr(self, "timer", None) is not None:
            context.window_manager.event_timer_remove(self.timer)
            self.timer = None
        self.pre.end()
        if _draw["handle"] is not None:
            bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], 'WINDOW')
            _draw["handle"] = None
        _draw["lines"] = ()
        if self.moving is None:
            _last.update(pattern=self.shape, size=self.size, depth=self.deep, bevel=self.bevel, mode=self.mode_, edge=self.edge_)
        from .edgetools import _redraw, overlay_off
        overlay_off()
        _redraw(context)

    def modal(self, context, event):
        t, press = event.type, event.value == 'PRESS'
        if t == 'TIMER':
            _run["tick"] = time.perf_counter()
            if _run.get("set"):
                got = _run.pop("set")
                self.mode_, self.edge_ = got.get("mode", self.mode_), got.get("edge", self.edge_)
                self._changed(context, event)
            if _run["next"]:
                self.shape, _run["next"] = _run["next"], None
                self._changed(context, event)
            if self.pending:
                self._aim(context, event)
            # the light cut follows the mouse; the final one comes when the mouse rests
            idle = time.perf_counter() - self.seen
            full = not self.dirty and not self.full and self.spot is not None and idle > 0.35 and self.hold is None
            if full or self.dirty and idle > (min(self.cost * 0.5, 0.3) if self.cost > 0.15 else 0.0):
                t0 = time.perf_counter()
                self._cut(full)
                context.view_layer.update()
                self.cost = time.perf_counter() - t0
                self._text(context, event)
            return {'RUNNING_MODAL'}
        if t in {'S', 'B'} and not event.ctrl:
            if press and self.hold is None:
                self.hold = (t, event.mouse_region_x, self.deep if t == 'S' else self.bevel)
            elif event.value == 'RELEASE':
                self.hold = None
            return {'RUNNING_MODAL'}
        if t == 'MOUSEMOVE' and self.hold is not None:
            k, x0, v0 = self.hold
            d = (event.mouse_region_x - x0) * (0.1 if event.shift else 1.0)
            if k == 'S':
                self.deep = min(max(v0 * math.exp(d / 160), 0.05), 12.0)
            else:
                self.bevel = min(max(v0 + d / 250, 0.0), 2.0)
            self._changed(context, event)
        elif t in {'MOUSEMOVE', 'LEFT_CTRL', 'RIGHT_CTRL'}:
            if time.perf_counter() - self.aimed > 0.02:
                self._aim(context, event)
            else:                               # a fast mouse sends more moves than can be shown: the timer takes the last
                self.pending = True
        elif t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not event.alt:
            up = t == 'WHEELUPMOUSE'
            if event.ctrl and self.spin > 1:
                self.spin = min(max(self.spin + (1 if up else -1), 2), 120)
            elif event.shift:
                self.angle += math.radians(15 if up else -15)
            else:
                self.size *= 1.1 if up else 1 / 1.1
            self._changed(context, event)
        elif t == 'LEFTMOUSE' and press and not event.alt and not self._ours(context, event):
            n = len(self.made)                  # a click on the panel or a balloon: done here, and it goes there
            self._end(context)
            return {'FINISHED' if n else 'CANCELLED', 'PASS_THROUGH'}
        elif t == 'LEFTMOUSE' and press and not event.alt:
            if self.pending:
                self._aim(context, event)
            if self._place():
                if self.moving is not None:
                    self._end(context)
                    return {'FINISHED'}
            elif self.spot is not None:
                self.report({'WARNING'}, "It doesn't fit cleanly here: move it a little")
            self._changed(context, event)
        elif press and t in {'Q', 'E'}:
            self.angle += math.radians(15 if t == 'Q' else -15)
            self._changed(context, event)
        elif press and t in {'A', 'D', 'LEFT_ARROW', 'RIGHT_ARROW'}:
            k = (PF.KEYS_.index(self.shape) if self.shape in PF.KEYS_ else 0) + (1 if t in {'D', 'RIGHT_ARROW'} else -1)
            self.shape = PF.KEYS_[k % len(PF.KEYS_)]
            self._changed(context, event)
        elif press and t in {'W', 'X', 'UP_ARROW', 'DOWN_ARROW'}:
            self._family(1 if t in {'X', 'DOWN_ARROW'} else -1)
            self._changed(context, event)
        elif press and t == 'TAB':
            bpy.ops.modpro.stencil_library('INVOKE_DEFAULT')
        elif press and t == 'M':
            order = ['RECESS', 'RELIEF', 'THROUGH']
            now = self.mode_
            self.mode_ = order[(order.index(now) + 1) % 3]
            self._changed(context, event)
        elif press and t == 'I':                # the same design the other way round
            self.mode_ = 'RECESS' if self.mode_ == 'RELIEF' else 'RELIEF'
            self._changed(context, event)
        elif press and t == 'R':
            self.spin = 1 if self.spin > 1 else 6
            self._changed(context, event)
        elif press and t == 'V':
            self.flip = MIRRORS[(MIRRORS.index(self.flip) + 1) % len(MIRRORS)]
            self._changed(context, event)
        elif press and t == 'F':
            order = ['ROUND', 'CHAMFER', 'SHARP']
            self.edge_ = order[(order.index(self.edge_) + 1) % 3]
            self._changed(context, event)
        elif press and (t == 'BACK_SPACE' or (t == 'Z' and (event.ctrl or event.oskey))):
            self._undo_one()
            self._changed(context, event)
        elif press and t in {'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE', 'ESC'}:
            if self.moving is not None:
                ok = t in {'RET', 'NUMPAD_ENTER', 'SPACE'} and self._place()
                self._end(context)
                return {'FINISHED'} if ok else {'CANCELLED'}
            n = len(self.made)
            self._end(context)
            if not n:
                return {'CANCELLED'}
            self.report({'INFO'}, f"Detail Stamp: {n} placed")
            return {'FINISHED'}
        elif t in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM', 'NDOF_MOTION', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} or event.alt:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


def register():
    bpy.utils.register_class(MODPRO_OT_detail_stamp)
    if _clear_left not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_clear_left)


def unregister():
    if _clear_left in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_clear_left)
    if _draw["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], 'WINDOW')
        except Exception:
            pass
        _draw["handle"] = None
    bpy.utils.unregister_class(MODPRO_OT_detail_stamp)
