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
from bpy.props import EnumProperty, FloatProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from . import detailshapes as DS
from . import patternfill as PF
from . import stencil as ST

_draw = {"handle": None, "lines": []}
_run = {"on": False, "tick": 0.0, "shape": None, "next": None}      # the stamp that is running, and the shape picked for it
_last = {"pattern": 'TRIANGLE', "size": 0.0, "depth": 1.0, "bevel": 0.5}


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


def wrap_at(surf, m, size):
    """The ST.Wrap of a stencil at frame m, or None where the surface is flat (or has a hard edge) under it."""
    try:
        w = ST.Wrap(_Local(surf, m), Vector(), Vector((0, 0, 1)), Vector((1, 0, 0)), size * 0.56, size * 0.56, 9)
    except (ValueError, ZeroDivisionError):
        return None
    return None if w.flat() or w.hard() else w


def place(target, m, size, surf=None, cutter=None, check=True, **params):
    """Make a stencil at frame m (the part's space), or remake / move an existing one. (cutter, message)."""
    if surf is None:
        surf = PF._surface(target, None, True)
    p = {"layout": 'SINGLE', "across": 1, "margin": 0.0, **params}
    c, msg = PF.apply_pattern(target, stamp_region(target, size), p, cutter, matrix=m, wrap=wrap_at(surf, m, size), check=check)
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
    return place(target, frame_of(target, cutter), size or got[1]["stamp"], cutter=cutter, **{**got[0], **params})


def outline(pattern, size, m, mw, wrap=None):
    """World-space line segments of the shape on the surface."""
    variants, _t, _w = PF.build_shape(pattern)
    ground = wrap or ST.Flat((0, 0, 0), (0, 0, 1), (1, 0, 0))
    out = []
    mm = mw @ m
    for w in variants[0]:
        for ring in (w[0], *(r for r in w[2:3] if r is not None)):
            pts = []
            for q in ring(0.0):
                p, n = ground.at(q.x * size, q.y * size)
                pts.append(mm @ (p + n * size * 0.004))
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


def running():
    return _run["on"] and time.perf_counter() - _run["tick"] < 1.0


def shape_now():
    return _run["shape"] if running() else _last["pattern"]


def change_to(key):
    """Another shape for the stamp that is running (Stencil Library)."""
    _run["next"] = key


class MODPRO_OT_detail_stamp(bpy.types.Operator):
    """Place a stencil exactly where you point: it cuts live under the mouse, click leaves it there, as many as you want.
    Hold S and move = how deep it sinks, hold B and move = its bevel, wheel = size, Shift + wheel or Q / E = turn,
    A / D = other shape, W / X = other family, Tab = Stencil Library, M = hole / recess / relief,
    Ctrl = snap to the middle of the face, Backspace = take one back.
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
        self.timer = context.window_manager.event_timer_add(0.04, window=context.window) if context.window else None
        return {'RUNNING_MODAL'}

    def _start(self, context, target, moving=None):
        self.target, self.moving = target, moving
        _run.update(on=True, tick=time.perf_counter(), next=None)
        context.view_layer.objects.active = target
        self.surf = PF._surface(target, None, True)
        self.made, self.spot, self.m, self.wrap = [], None, None, None
        self.ghost = moving                     # the live cut under the mouse
        self.dirty, self.seen, self.key = False, 0.0, None
        self.cost = 0.0                         # seconds the last cut took
        self.hold = None                        # ('S' | 'B', start x, start value)
        self.params = {}
        if moving is not None:
            p, r = PF.stored(moving)
            self.before = (moving.matrix_world.copy(), moving[PF.KEY])
            self.shape, self.size, self.params = p["pattern"], r["stamp"], dict(p)
            self.mode_, self.angle = p["mode"], 0.0
            base = self._auto_depth()
            self.deep, self.bevel = (p["depth"] / base if p["depth"] > 0 else 1.0), (p["edge_size"] if p["edge"] != 'SHARP' else 0.0)
            f = frame_of(target, moving)
            x, y = frame(f.to_3x3().col[2])
            u = f.to_3x3().col[0]
            self.angle = math.atan2(u.dot(y), u.dot(x))
        else:
            self.before = None
            self.shape = self.pattern if self.properties.is_property_set("pattern") else _last["pattern"]
            if self.shape not in PF.CATALOG:
                self.shape = 'TRIANGLE'
            big = max(max(target.dimensions), 1e-4)
            self.size = self.size or (_last["size"] if big * 0.01 < _last["size"] < big else 0.0) or big * 0.2
            self.size /= target.matrix_world.median_scale or 1.0
            self.mode_, self.angle = 'AUTO', 0.0
            self.deep, self.bevel = _last["depth"], _last["bevel"]
        if _draw["handle"] is None and not bpy.app.background:
            _draw["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_cb, (), 'WINDOW', 'POST_VIEW')

    def _auto_depth(self):
        mode = PF.resolve({"pattern": self.shape, "mode": self.mode_, "layout": 'SINGLE'})["mode"]
        return self.size * (0.08 if mode == 'RELIEF' else DS.DEPTH.get(PF.CATALOG[self.shape][2], 0.06))

    def _settings(self):
        keep = {k: self.params[k] for k in ("gap", "width", "corner", "seed") if k in self.params}
        return {**keep, "pattern": self.shape, "mode": self.mode_, "depth": self._auto_depth() * self.deep,
                "edge": 'ROUND' if self.bevel > 0.01 else 'SHARP', "edge_size": max(self.bevel, 0.02)}

    # --- aiming ---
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
            self.wrap = wrap_at(self.surf, self.m, self.size)
            _draw["lines"] = outline(self.shape, self.size, self.m, self.target.matrix_world, self.wrap)
        else:
            _draw["lines"] = []
        self.dirty, self.seen = True, time.perf_counter()
        _run["shape"] = self.shape
        self._text(context, event)

    def _cut(self):
        """The real cut under the mouse. On a flat face only its place changes: no rebuild."""
        self.dirty = False
        if self.spot is None:
            if self.ghost is not None and self.moving is None:
                self._drop(self.ghost)
                self.ghost = None
            return
        s = self._settings()
        key = (json.dumps(s, sort_keys=True), round(self.size, 9))
        if self.ghost is not None and self.wrap is None and self.key == key:
            self.ghost.matrix_world = self.target.matrix_world @ self.m
            return
        c, _msg = place(self.target, self.m, self.size, self.surf, self.ghost, check=False, **s)
        if c is not None:
            self.ghost = c
            self.key = key if self.wrap is None else None

    def _text(self, context, event):
        from .edgetools import GOLD, GREY, WHITE, _redraw, hud
        mode = PF.resolve({"pattern": self.shape, "mode": self.mode_, "layout": 'SINGLE'})["mode"]
        names = {a: b for a, b, _d in PF.MODES}
        fam = PF.CATALOG[self.shape][2]
        mates = [k for k in PF.KEYS_ if PF.CATALOG[k][2] == fam]
        hud(event, [(("MOVE STENCIL · " if self.moving else "DETAIL STAMP · ") + PF.CATALOG[self.shape][0]
                     + f"  ·  {fam} {mates.index(self.shape) + 1}/{len(mates)}", WHITE, 12),
                    (f"{names[mode]} · depth ×{self.deep:.2f} · bevel {self.bevel:.0%}"
                     + ("" if self.moving else f" · {len(self.made)} placed"), GOLD, 11),
                    ("Tab library · click place · hold S depth · hold B bevel · wheel size · Shift+wheel or Q E turn · "
                     "A D shape · W X family · M mode · Ctrl middle of face · Enter done", GREY, 9.5)])
        _redraw(context)

    # --- placing ---
    def _place(self):
        """Leave the cut under the mouse on the part. False when it would break it."""
        if self.spot is None:
            return False
        if self.dirty or self.ghost is None:
            self._cut()
        if self.ghost is None:
            return False
        if not PF._result_ok(self.target, self.ghost):
            if self.moving is None:
                self._drop(self.ghost)
                self.ghost = self.key = None
            return False
        if self.moving is None:
            self.made.append(self.ghost)
            self.ghost = self.key = None
        return True

    def _drop(self, c):
        PF._discard(self.target, c)

    def _family(self, way):
        """The first shape of the next family."""
        fams = list(dict.fromkeys(PF.CATALOG[k][2] for k in PF.KEYS_))
        f = fams[(fams.index(PF.CATALOG[self.shape][2]) + way) % len(fams)]
        self.shape = next(k for k in PF.KEYS_ if PF.CATALOG[k][2] == f)

    def _end(self, context, ok=True):
        _run.update(on=False, next=None)
        if getattr(self, "timer", None) is not None:
            context.window_manager.event_timer_remove(self.timer)
            self.timer = None
        if self.moving is None and self.ghost is not None:
            self._drop(self.ghost)
            self.ghost = None
        elif self.moving is not None and not ok:
            old = json.loads(self.before[1])
            self.moving.matrix_world = self.before[0]
            rebuild(self.target, self.moving, old["r"]["stamp"], **old["p"])
        if _draw["handle"] is not None:
            bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], 'WINDOW')
            _draw["handle"] = None
        _draw["lines"] = []
        if self.moving is None:
            _last.update(pattern=self.shape, size=self.size, depth=self.deep, bevel=self.bevel)
        from .edgetools import _redraw, overlay_off
        overlay_off()
        _redraw(context)

    def modal(self, context, event):
        t, press = event.type, event.value == 'PRESS'
        if t == 'TIMER':
            _run["tick"] = time.perf_counter()
            if _run["next"]:
                self.shape, _run["next"] = _run["next"], None
                self._changed(context, event)
            # a light cut follows the mouse at once; on a curve it is remade when the mouse slows down
            # (the slower the cut, the longer it waits: the outline follows meanwhile)
            wait = (0.06 if self.wrap is not None else 0.0) + (min(self.cost * 0.5, 0.5) if self.cost > 0.15 else 0.0)
            if self.dirty and time.perf_counter() - self.seen > wait:
                t0 = time.perf_counter()
                self._cut()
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
            self._aim(context, event)
        elif t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not event.alt:
            up = t == 'WHEELUPMOUSE'
            if event.shift:
                self.angle += math.radians(15 if up else -15)
            else:
                self.size *= 1.1 if up else 1 / 1.1
            self._changed(context, event)
        elif t == 'LEFTMOUSE' and press and not event.alt:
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
            k = PF.KEYS_.index(self.shape) + (1 if t in {'D', 'RIGHT_ARROW'} else -1)
            self.shape = PF.KEYS_[k % len(PF.KEYS_)]
            self._changed(context, event)
        elif press and t in {'W', 'X', 'UP_ARROW', 'DOWN_ARROW'}:
            self._family(1 if t in {'X', 'DOWN_ARROW'} else -1)
            self._changed(context, event)
        elif press and t == 'TAB':
            bpy.ops.modpro.stencil_library('INVOKE_DEFAULT')
        elif press and t == 'M':
            order = ['THROUGH', 'RECESS', 'RELIEF']
            now = PF.resolve({"pattern": self.shape, "mode": self.mode_, "layout": 'SINGLE'})["mode"]
            self.mode_ = order[(order.index(now) + 1) % 3]
            self._changed(context, event)
        elif press and (t == 'BACK_SPACE' or (t == 'Z' and (event.ctrl or event.oskey))):
            if self.made:
                self._drop(self.made.pop())
            self._changed(context, event)
        elif press and t in {'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE', 'ESC'}:
            if self.moving is not None:
                ok = t in {'RET', 'NUMPAD_ENTER', 'SPACE'} and self._place()
                self._end(context, ok)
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


def unregister():
    if _draw["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], 'WINDOW')
        except Exception:
            pass
        _draw["handle"] = None
    bpy.utils.unregister_class(MODPRO_OT_detail_stamp)
