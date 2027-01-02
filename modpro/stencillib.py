# Mako Mesh — Stencil Library: every stencil with its picture, by family; click a picture and it is under the mouse
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Stencils (Hard S): a window over the view with the pictures of one family at a time. A click on a picture uses it:
- STAMP: it goes under the mouse, to be placed on the part (Detail Stamp; Tab opens the window again from there);
- FILL: it fills the selected faces as a pattern (Pattern Fill);
- STEP: the picked stencil of the History gets this shape.
Below the pictures: what it does to the part (Sunk, Raised, Hole) and how its edge looks (Round, Flat, Sharp)."""
import bpy
from bpy.props import EnumProperty, StringProperty

from . import detailstamp as DT
from . import ownstencils as OW
from . import patternfill as PF

KINDS = (('RECESS', "Sunk"), ('RELIEF', "Raised"), ('THROUGH', "Hole"))
EDGES = (('ROUND', "Round"), ('CHAMFER', "Flat"), ('SHARP', "Sharp"))
PAD, CELL, NAMES, SIDE = 14, 92, 20, 132
_state = {"family": None, "scroll": 0.0, "handle": None, "sure": None}


def families():
    """[(family, its shapes)] in catalog order."""
    out = {}
    for k in PF.KEYS_:
        out.setdefault(PF.CATALOG[k][2], []).append(k)
    return list(out.items())


def layout(rw, rh, s, family, scroll=0.0, patterns=False):
    """Where everything is, in region pixels (pure: tests and drawing use the same numbers)."""
    px = lambda v: int(round(v * s))        # noqa: E731
    fams = families()
    w = min(rw - px(24), px(SIDE + PAD * 2 + 7 * (CELL + 8)))
    h = min(rh - px(24), px(640))
    x, y = (rw - w) // 2, (rh - h) // 2
    hits, top = [], y + h - px(46)
    bar = y + px(52)
    fh = min(px(28), (top - bar) // max(len(fams), 1))
    for i, (f, ks) in enumerate(fams):
        hits.append(("family", f, (x + px(8), top - (i + 1) * fh, px(SIDE) - px(8), fh - px(2)), len(ks)))
    gx, gw = x + px(SIDE + PAD), w - px(SIDE + PAD * 2)
    cols = max(1, gw // px(CELL + 8))
    step = gw / cols
    cw = int(step - px(8))
    ch = cw + px(NAMES)
    ks = dict(fams).get(family, [])
    rows = (len(ks) + cols - 1) // cols
    room = top - bar
    most = max(0, rows * (ch + px(8)) - room)
    scroll = min(max(scroll, 0.0), most)
    for i, k in enumerate(ks):
        cx, cy = int(gx + (i % cols) * step), int(top + scroll - (i // cols + 1) * (ch + px(8)) + px(8))
        if cy + ch > bar and cy < top:
            hits.append(("shape", k, (cx, cy, cw, ch), None))
    bx = gx
    for name, items in (("kind", KINDS), ("edge", EDGES)):
        for key, label in items:
            bw = px(64)
            hits.append((name, key, (bx, y + px(14), bw, px(26)), label))
            bx += bw + px(3)
        bx += px(16)
    hits.append(("close", "", (x + w - px(34), y + h - px(34), px(24), px(24)), None))
    return {"box": (x, y, w, h), "hits": hits, "clip": (gx, bar, gw, room), "most": most, "scroll": scroll, "top": top}


def hit(lay, mx, my):
    """(what, key) under the mouse, None beside everything, 'box' on the window itself."""
    for what, key, (x, y, w, h), _x in lay["hits"]:
        if x <= mx < x + w and y <= my < y + h:
            cx, cy, cw, ch = lay["clip"]
            if what == "shape" and not cy <= my < cy + ch:
                continue
            return what, key
    x, y, w, h = lay["box"]
    return 'box' if x <= mx < x + w and y <= my < y + h else None


_tris = {}


def own_picture(key, x, y, w, h, col):
    """A stencil of your own has no picture file: its shape is drawn."""
    import gpu
    from gpu_extras.batch import batch_for_shader
    if key not in _tris:
        _tris[key] = OW.triangles(key)
    k = min(w, h) * 0.86
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    b = batch_for_shader(sh, 'TRIS', {"pos": [(x + w / 2 + a * k, y + h / 2 + c * k) for a, c in _tris[key]]})
    gpu.state.blend_set('ALPHA')
    sh.uniform_float("color", (*col[:3], 0.85))
    b.draw(sh)


def draw(region, lay, family, kind, edge, now, hover, title, hint):
    import gpu
    from . import gxui as U
    from . import panel as P
    U.tone()
    s = U.scale()
    px = lambda v: int(round(v * s))        # noqa: E731
    x, y, w, h = lay["box"]
    gpu.state.blend_set('ALPHA')
    U.scrim(region, 0.25)
    U.panel_card(x, y, w, h, s, px(14))
    U.text(x + px(PAD), y + h - px(28), title, px(14), U.col("txt"))
    U.text(x + px(PAD) + U.tw(title, px(14)) + px(12), y + h - px(28), hint, px(11), U.col("muted"))
    green = "4ade80"
    for what, key, (bx, by, bw, bh), extra in lay["hits"]:
        on_it = hover == (what, key)
        if what == "family":
            if key == family:
                U.rr(bx, by, bw, bh, px(7), U.hx(green, 0.18))
            elif on_it:
                U.rr(bx, by, bw, bh, px(7), U.col("txt", 0.07))
            c = U.hx(green) if key == family else U.col("txt" if on_it else "muted")
            U.text(bx + px(9), by + bh / 2 - px(4), key, px(12), c)
            U.text(bx + bw - px(8), by + bh / 2 - px(4), str(extra), px(10), U.col("muted"), 'R')
        elif what in {"kind", "edge"}:
            sel = key == (kind if what == "kind" else edge)
            U.rr(bx, by, bw, bh, px(7), U.hx(green, 0.9) if sel else U.col("txt", 0.14 if on_it else 0.08))
            U.text(bx + bw / 2, by + bh / 2 - px(4), extra, px(12), (0.03, 0.09, 0.05, 1) if sel else U.col("txt"), 'C')
        elif what == "close":
            U.text(bx + bw / 2, by + bh / 2 - px(5), "×", px(18), U.col("txt" if on_it else "muted"), 'C')
    cx, cy, cw, ch = lay["clip"]
    vp = gpu.state.viewport_get()
    gpu.state.scissor_test_set(True)
    gpu.state.scissor_set(vp[0] + int(cx) - px(4), vp[1] + int(cy), int(cw) + px(8), int(ch))
    try:
        for what, key, (bx, by, bw, bh), _e in lay["hits"]:
            if what != "shape":
                continue
            lit = hover == (what, key)
            if lit or key == now:
                U.rr(bx - px(3), by - px(1), bw + px(6), bh + px(4), px(9), U.hx(green, 0.95 if key == now else 0.55))
            pic = bh - px(NAMES)
            U.rr(bx, by + bh - pic, bw, pic, px(7), U.col("txt", 0.06))
            if OW.is_own(key):
                own_picture(key, bx, by + bh - pic, bw, pic, U.col("txt"))
                if lit:
                    U.text(bx + bw - px(5), by + bh - px(14), "X again: delete" if _state["sure"] == key else "X delete", px(9), U.col("muted"), 'R')
            else:
                P.image("pat_" + key.lower(), bx, by + bh - pic, bw, pic)
            dark = lit or key == now
            U.text(bx + bw / 2, by + px(6), U.cut(PF.CATALOG[key][0], px(11), bw), px(11),
                   (0.03, 0.09, 0.05, 1) if dark else U.col("txt"), 'C')
    finally:
        gpu.state.scissor_test_set(False)
    if lay["most"]:
        k = ch / (ch + lay["most"])
        bar = max(ch * k, px(24))
        at = (ch - bar) * (1 - lay["scroll"] / lay["most"])
        U.rr(cx + cw + px(4), cy + at, px(4), bar, px(2), U.col("txt", 0.25))
    gpu.state.blend_set('NONE')


def _view(context):
    """(window, area, region) of the 3D view the click came from."""
    area = context.area
    if area is None or area.type != 'VIEW_3D':
        return None
    region = next((r for r in area.regions if r.type == 'WINDOW'), None)
    return (context.window, area, region) if region is not None else None


def _later(view, fn):
    """Run fn in that view once this window is gone, so that the next tool belongs to the viewport."""
    win, area, region = view

    def go():
        try:
            with bpy.context.temp_override(window=win, area=area, region=region):
                fn()
        except (ReferenceError, RuntimeError, TypeError) as e:
            print("Mako Mesh: Stencils:", e)
    bpy.app.timers.register(go, first_interval=0.01)


def use(context, key, goal, view=None):
    """Do what the window was opened for with this shape."""
    if key not in PF.CATALOG:
        return False
    DT.remember(pattern=key)
    if goal == 'STEP':
        from . import cutsteps as CS
        o = context.active_object
        h = o.modpro_hist if o is not None and o.type == 'MESH' else None
        st = h.steps[h.active] if h is not None and 0 <= h.active < len(h.steps) else None
        if st is None or st.op != 'STENCIL':
            return False
        CS.change_shape(st, key)
        return True
    if DT.running():
        DT.change_to(key)
        return True
    if goal == 'FILL':
        last = DT.last()

        o = context.active_object
        got = PF.stored(o) if o is not None and o.mode == 'OBJECT' else None
        if got and o.parent is not None:
            from . import cutsteps as CS
            st = CS.step_of(o.parent, o)
            if st is not None:
                CS.change_shape(st, key)
                return True

        def fill():
            bpy.ops.modpro.pattern_fill('EXEC_DEFAULT', True, pattern=key, mode=last["mode"], edge=last["edge"])
        (_later(view, fill) if view else fill())
        return True

    def stamp():
        if bpy.ops.modpro.detail_stamp.poll():
            bpy.ops.modpro.detail_stamp('INVOKE_DEFAULT', pattern=key)
    if view:
        _later(view, stamp)
    return True


class MODPRO_OT_stencil_pick(bpy.types.Operator):
    """Use this stencil"""
    bl_idname = "modpro.stencil_pick"
    bl_label = "Use Stencil"
    bl_options = {'INTERNAL'}

    key: StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        c = PF.CATALOG.get(props.key)
        return c[1] if c else "Use this stencil"

    def execute(self, context):
        return {'FINISHED'} if use(context, self.key, 'STAMP', _view(context)) else {'CANCELLED'}


class MODPRO_OT_stencil_library(bpy.types.Operator):
    """Place a detail on the part: pick it by its picture, then click where you want it, as many times as you like. Each one
    can sink in, stand up or be a hole"""
    bl_idname = "modpro.stencil_library"
    bl_label = "Stencils"
    bl_options = {'REGISTER'}

    goal: EnumProperty(items=[('STAMP', "Place", ""), ('FILL', "Fill", ""), ('STEP', "Change Shape", "")], default='STAMP',
                       options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return DT.MODPRO_OT_detail_stamp.poll(context)

    def _open(self, now):
        self.now = now if now in PF.CATALOG else PF.KEYS_[0]
        if self.goal == 'FILL' and _state["family"] not in dict(families()):
            self.family = "Grids"
        else:
            self.family = _state["family"] if _state["family"] in dict(families()) and self.goal != 'STEP' and not DT.running() else \
                PF.CATALOG[self.now][2]
        self.scroll, self.hover = 0.0, None

    def _lay(self):
        from . import gxui as U
        return layout(self.region.width, self.region.height, U.scale(), self.family, self.scroll)

    def invoke(self, context, event):
        view = _view(context)
        if view is None:
            return {'CANCELLED'}
        self.view, self.region = view, view[2]
        now = DT.shape_now()
        if self.goal == 'STAMP':
            got = PF.stored(context.active_object)
            if got and "stamp" in got[1] and not DT.running():       # a stencil is selected: pick it up
                _later(view, lambda: bpy.ops.modpro.detail_stamp('INVOKE_DEFAULT'))
                return {'FINISHED'}
        elif self.goal == 'FILL':
            from .patternfill import read_region
            got = PF.stored(context.active_object)
            if got:
                now = got[0]["pattern"]
            elif read_region(context.active_object) is None:
                self.report({'WARNING'}, "Pattern Fill: in Edit Mode, select the faces to fill first")
                return {'CANCELLED'}
        self._open(now)
        if _state["handle"] is not None:
            _drop()
        _state["handle"] = bpy.types.SpaceView3D.draw_handler_add(self._draw, (context.area,), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _draw(self, area):
        try:
            if bpy.context.area != area:
                return
            last = DT.last()
            title = {'STAMP': "Stencils", 'FILL': "Pattern Fill", 'STEP': "Change Shape"}[self.goal]
            hint = {'STAMP': "click one, then click on the part", 'FILL': "click one to fill the selected faces",
                    'STEP': "click the new shape"}[self.goal]
            draw(self.region, self._lay(), self.family, last["mode"], last["edge"], self.now, self.hover, title, hint)
        except ReferenceError:
            _drop()

    def _mouse(self, event):
        return event.mouse_x - self.region.x, event.mouse_y - self.region.y

    def modal(self, context, event):
        t, press = event.type, event.value == 'PRESS'
        lay = self._lay()
        if t == 'MOUSEMOVE':
            h = hit(lay, *self._mouse(event))
            self.hover = h if isinstance(h, tuple) else None
            if self.hover is None or self.hover[1] != _state["sure"]:
                _state["sure"] = None
        elif press and t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN'} or t == 'TRACKPADPAN':
            d = (event.mouse_prev_y - event.mouse_y) if t == 'TRACKPADPAN' else (-80 if t == 'WHEELUPMOUSE' else 80)
            self.scroll = min(max(lay["scroll"] + d, 0.0), lay["most"])
        elif press and t in {'DOWN_ARROW', 'UP_ARROW', 'TAB'}:
            names = [f for f, _k in families()]
            self.family = names[(names.index(self.family) + (-1 if t == 'UP_ARROW' else 1)) % len(names)]
            self.scroll = 0.0
        elif press and t in {'X', 'DEL'} and self.hover and self.hover[0] == "shape" and OW.is_own(self.hover[1]):
            key = self.hover[1]
            if _state["sure"] != key:           # once more: it is gone for every file
                _state["sure"] = key
            else:
                OW.take_out(key)
                _state["sure"], self.hover = None, None
                names = dict(families())
                if self.family not in names:
                    self.family, self.scroll = next(iter(names)), 0.0
        elif press and t in {'ESC', 'RIGHTMOUSE'}:
            return self._close(context, {'CANCELLED'})
        elif press and t == 'LEFTMOUSE':
            h = hit(lay, *self._mouse(event))
            if h is None or h == ("close", ""):
                return self._close(context, {'CANCELLED'})
            if h != 'box':
                what, key = h
                if what == "family":
                    self.family, self.scroll = key, 0.0
                    _state["family"] = key
                elif what == "kind":
                    DT.remember(mode=key)
                elif what == "edge":
                    DT.remember(edge=key)
                elif what == "shape":
                    _state["family"] = self.family
                    done = use(context, key, self.goal, self.view)
                    return self._close(context, {'FINISHED'} if done else {'CANCELLED'})
        if self.view[1] is not None:
            self.view[1].tag_redraw()
        return {'RUNNING_MODAL'}

    def _close(self, context, result):
        _drop()
        try:
            self.view[1].tag_redraw()
        except ReferenceError:
            pass
        return result

    def cancel(self, context):
        _drop()


def _drop():
    if _state["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_state["handle"], 'WINDOW')
        except Exception:
            pass
        _state["handle"] = None


_classes = (MODPRO_OT_stencil_pick, MODPRO_OT_stencil_library)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    _drop()
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
