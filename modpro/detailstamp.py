# Mako Mesh — Detail Stamp: place hard-surface details exactly where you point
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Detail Stamp (Hard S): the picked shape of the catalog follows the mouse over the part, drawn on its surface at its
real size; every click leaves one as a live cut. Each stamp is its own cutter: show the cutters and move, turn or
delete it like any other, or run Pattern Fill on it to change its settings."""
import math

import bpy
import gpu
from bpy.props import EnumProperty, FloatProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from . import detailshapes as DS
from . import patternfill as PF

_draw = {"handle": None, "lines": []}
_last = {"pattern": 'TRIANGLE', "size": 0.0}


def frame(normal, angle=0.0):
    """(x, y) on the surface: x level with the part's ground plane, turned by angle."""
    n = normal.normalized()
    x = Vector((0, 0, 1)).cross(n)
    if x.length < 0.05:
        x = Vector((1, 0, 0)) - n * n.x
    x.normalize()
    x = Matrix.Rotation(angle, 3, n) @ x
    return x, n.cross(x)


def region_at(target, point, normal, size, angle=0.0):
    """A square region of the given size on the surface at a point (the part's own space), for build_mesh."""
    x, y = frame(normal, angle)
    h = size / 2
    a, b, c, d = (point + x * sx * h + y * sy * h for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)))
    n = normal.normalized()
    low = min(((Vector(v.co) - point).dot(n) for v in target.data.vertices), default=-size)
    return {"c": list(point), "n": list(n), "u": list(x), "tris": [[list(a), list(b), list(c)], [list(a), list(c), list(d)]],
            "hi": 0.0, "lo": 0.0, "low": min(low, -size * 0.01)}


def stamp(target, point, normal, size, angle=0.0, **params):
    """One live stamp. Returns (cutter, message)."""
    reg = region_at(target, Vector(point), Vector(normal), size, angle)
    p = {"layout": 'SINGLE', "across": 1, "margin": 0.0, **params}
    cutter, msg = PF.apply_pattern(target, reg, p)
    if cutter is not None:
        cutter.name = f"Stamp {PF.CATALOG[p['pattern']][0]}"
        for m, c, _o in PF.HS.cut_mods(target):
            if c is cutter:
                m.name = f"Cut {cutter.name}"
        cutter.hide_set(True)
    return cutter, msg


def outline(pattern, size, point, normal, angle, mw):
    """World-space line segments of the shape on the surface."""
    variants, _t, _w = PF.build_shape(pattern)
    x, y = frame(normal, angle)
    p0 = point + normal.normalized() * size * 0.004
    out = []
    for w in variants[0]:
        for ring in (w[0], *w[2:]):
            pts = [mw @ (p0 + x * q.x * size + y * q.y * size) for q in ring(0.0)]
            for i, p in enumerate(pts):
                out += [pts[i - 1], p]
    return out


def _draw_cb():
    if not _draw["lines"]:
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


class MODPRO_OT_detail_stamp(bpy.types.Operator):
    """Place a detail exactly where you point: click leaves it on the part as a live cut, as many as you want.
    Wheel = size, Shift + wheel or Q / E = turn, A / D = other shape, M = hole / recess / relief,
    C = sharp / chamfer / round, Ctrl = snap to the middle of the face, Backspace = undo one, Enter = done"""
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
        if o.get(PF.HS.CUTTER_TAG) is not None and o.parent is not None:
            o = o.parent
            context.view_layer.objects.active = o
        if context.mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.target = o
        self.shape = self.pattern if self.properties.is_property_set("pattern") else _last["pattern"]
        self.size = self.size or _last["size"] or max(max(o.dimensions), 1e-4) * 0.15
        self.angle = 0.0
        self.mode_ = 'AUTO'
        self.edge = 'AUTO'
        self.made = []
        self.spot = None
        self._surface(context)
        if _draw["handle"] is None:
            _draw["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_cb, (), 'WINDOW', 'POST_VIEW')
        from .edgetools import overlay_on
        overlay_on()
        self._aim(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _surface(self, context):
        """The uncut base of the part: stamps stand on it, and a click over a hole made before still hits."""
        from .panellines import Surface
        cuts = [m for m, _c, _o in PF.HS.cut_mods(self.target) if m.show_viewport]
        for m in cuts:
            m.show_viewport = False
        try:
            context.view_layer.update()
            self.surf = Surface(context, self.target)
        finally:
            for m in cuts:
                m.show_viewport = True

    def _aim(self, context, event):
        region, rv3d = context.region, context.region_data
        self.spot = None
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
                self.spot = (loc, n)
        self._show(context, event)

    def _face_middle(self, p):
        me = self.target.data
        best = min(me.polygons, key=lambda f: abs((p - f.center).dot(f.normal)) * 4 + (p - f.center).length, default=None)
        return (best.center.copy(), best.normal.copy()) if best is not None else None

    def _show(self, context, event):
        from .edgetools import GOLD, GREY, WHITE, _redraw, hud
        k = self.target.matrix_world.median_scale or 1.0
        _draw["lines"] = outline(self.shape, self.size / k, *self.spot, self.angle, self.target.matrix_world) if self.spot else []
        mode = PF.resolve({"pattern": self.shape, "mode": self.mode_})["mode"]
        names = {a: b for a, b, _d in PF.MODES}
        hud(event, [("DETAIL STAMP · " + PF.CATALOG[self.shape][0], WHITE, 12),
                    (f"{names[mode]} · {self.edge.title()} · {len(self.made)} placed", GOLD, 11),
                    ("click place · wheel size · Shift+wheel or Q E turn · A D shape · M mode · C edge · "
                     "Ctrl middle of face · Enter done", GREY, 9.5)])
        _redraw(context)

    def _place(self):
        if self.spot is None:
            return
        k = self.target.matrix_world.median_scale or 1.0
        cutter, _m = stamp(self.target, *self.spot, self.size / k, self.angle, pattern=self.shape, mode=self.mode_, edge=self.edge)
        if cutter is not None:
            self.made.append(cutter)

    def _undo_one(self):
        c = self.made.pop()
        for m, cc, _o in list(PF.HS.cut_mods(self.target)):
            if cc is c:
                self.target.modifiers.remove(m)
        me = c.data
        bpy.data.objects.remove(c)
        if me.users == 0:
            bpy.data.meshes.remove(me)

    def _end(self, context):
        if _draw["handle"] is not None:
            bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], 'WINDOW')
            _draw["handle"] = None
        _draw["lines"] = []
        _last.update(pattern=self.shape, size=self.size)
        from .edgetools import _redraw, overlay_off
        overlay_off()
        _redraw(context)

    def modal(self, context, event):
        t, press = event.type, event.value == 'PRESS'
        if t in {'MOUSEMOVE', 'LEFT_CTRL', 'RIGHT_CTRL'}:
            self._aim(context, event)
        elif t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not event.alt:
            up = t == 'WHEELUPMOUSE'
            if event.shift:
                self.angle += math.radians(15 if up else -15)
            else:
                self.size *= 1.1 if up else 1 / 1.1
            self._show(context, event)
        elif t == 'LEFTMOUSE' and press and not event.alt:
            self._place()
            self._show(context, event)
        elif press and t in {'Q', 'E'}:
            self.angle += math.radians(15 if t == 'Q' else -15)
            self._show(context, event)
        elif press and t in {'A', 'D', 'LEFT_ARROW', 'RIGHT_ARROW'}:
            k = PF.KEYS_.index(self.shape) + (1 if t in {'D', 'RIGHT_ARROW'} else -1)
            self.shape = PF.KEYS_[k % len(PF.KEYS_)]
            self._show(context, event)
        elif press and t == 'M':
            order = ['THROUGH', 'RECESS', 'RELIEF']
            now = PF.resolve({"pattern": self.shape, "mode": self.mode_})["mode"]
            self.mode_ = order[(order.index(now) + 1) % 3]
            self._show(context, event)
        elif press and t == 'C':
            order = ['SHARP', 'CHAMFER', 'ROUND']
            now = PF.resolve({"pattern": self.shape, "edge": self.edge})["edge"]
            self.edge = order[(order.index(now) + 1) % 3]
            self._show(context, event)
        elif press and (t == 'BACK_SPACE' or (t == 'Z' and (event.ctrl or event.oskey))):
            if self.made:
                self._undo_one()
            self._show(context, event)
        elif press and t in {'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE', 'ESC'}:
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


def unregister():
    if _draw["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], 'WINDOW')
        except Exception:
            pass
        _draw["handle"] = None
    bpy.utils.unregister_class(MODPRO_OT_detail_stamp)
