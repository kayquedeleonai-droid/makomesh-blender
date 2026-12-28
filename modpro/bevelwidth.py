# Mako Mesh — Bevel Width: one drag sets the live bevel of every selected part
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Bevel Width: one drag changes the live bevel of every selected part at once, each relative to its own width (so a
small bolt and a big hull keep their proportion). Typed numbers set the active part's width exactly (the others
follow in proportion). Uses the shared modal keys (modalkeys.KEYS). Esc / right click put every width and segment
count back as it was; confirming writes the new values into each part's Sharpen History step, so a later rebuild
keeps them.

Also: Boolean from the Smart Menu (selected parts cut / join / slice / intersect the active one).
"""

from math import exp

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty

BEV_NAMES = ("Sharpen Bevel",)


def part_bevel(obj):
    """The bevel a part's width gesture drives: Sharpen Bevel, else its last Bevel modifier."""
    if obj is None or obj.type != 'MESH':
        return None
    for n in BEV_NAMES:
        m = obj.modifiers.get(n)
        if m is not None and m.type == 'BEVEL':
            return m
    bevs = [m for m in obj.modifiers if m.type == 'BEVEL']
    return bevs[-1] if bevs else None


def targets(context):
    out = []
    objs = list(context.selected_objects)
    a = context.active_object
    if a is not None and a not in objs:
        objs.append(a)
    for o in objs:
        if o.type == 'MESH' and part_bevel(o) is not None:
            out.append(o)
    return out


def sharpen_step(obj):
    try:
        steps = [st for st in obj.modpro_hist.steps if st.op == 'SHARPEN' and st.enabled]
    except AttributeError:
        return None
    return steps[-1] if steps else None


def write_steps(objs):
    """Put each part's bevel width / segments into its Sharpen step (the step rebuilds to the same result)."""
    for o in objs:
        m = part_bevel(o)
        st = sharpen_step(o)
        if m is None or st is None or m.name != BEV_NAMES[0]:
            continue
        if abs(st.sc_width - m.width) > 1e-9 or st.sc_segments != m.segments:
            from . import history as H
            H._guard = True
            try:
                st.sc_width = m.width
                st.sc_segments = m.segments
            finally:
                H._guard = False


class MODPRO_OT_bevel_width(bpy.types.Operator):
    """Drag to change the bevel width of all selected parts at once, each relative to its size"""
    bl_idname = "modpro.bevel_width"
    bl_label = "Bevel Width"
    bl_options = {'REGISTER', 'UNDO'}

    factor: FloatProperty(name="Width", default=1.0, min=0.001, max=1000.0, soft_max=10.0, precision=3,
                          description="New width as a factor of each part's width now")
    segments: IntProperty(name="Segments", default=0, min=0, max=64,
                          description="Segments for every part (0 = keep each part's own)")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(targets(context))

    def _snapshot(self, context):
        self.objs = [o.name for o in targets(context)]
        self.orig = {}
        for n in self.objs:
            m = part_bevel(bpy.data.objects[n])
            self.orig[n] = (m.name, m.width, m.segments)

    def _apply(self, k, segs=None):
        for n in self.objs:
            o = bpy.data.objects.get(n)
            if o is None:
                continue
            name, w0, s0 = self.orig[n]
            m = o.modifiers.get(name)
            if m is None:
                continue
            w = max(w0 * k, 1e-6)
            if abs(m.width - w) > 1e-9:
                m.width = w
            s = segs if segs else s0
            if m.segments != s:
                m.segments = s

    def _restore(self):
        for n in self.objs:
            o = bpy.data.objects.get(n)
            if o is None:
                continue
            name, w0, s0 = self.orig[n]
            m = o.modifiers.get(name)
            if m is not None:
                m.width, m.segments = w0, s0

    def execute(self, context):
        self._snapshot(context)
        if not self.objs:
            self.report({'WARNING'}, "Bevel Width: no selected part has a bevel (Sharpen it first)")
            return {'CANCELLED'}
        self._apply(self.factor, self.segments or None)
        write_steps([bpy.data.objects[n] for n in self.objs])
        return {'FINISHED'}

    def invoke(self, context, event):
        from . import modalkeys as MK
        self._snapshot(context)
        if not self.objs:
            self.report({'WARNING'}, "Bevel Width: no selected part has a bevel (Sharpen it first)")
            return {'CANCELLED'}
        self.k = 1.0
        self.segs = 0
        self.last_x = event.mouse_region_x
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        self.typed = MK.Typed(2)
        self.show_help = True
        self.region = context.region
        a = context.active_object
        self.ref = a.name if a is not None and a.name in self.orig else self.objs[0]
        self.hud = MK.HudHandle()
        self.hud.add(self._draw)
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    # ---- display
    def _rows(self):
        from .modalkeys import unit
        _n, w0, s0 = self.orig[self.ref]
        rows = [("Width", f"{unit(w0 * self.k)}  (x{self.k:.2f})"),
                ("Segments", str(self.segs or s0)), ("Parts", str(len(self.objs)))]
        if self.typed.active():
            rows.append(("Typed " + ("width" if self.typed.field == 0 else "segments"), self.typed.text()))
        return rows

    def _legend(self):
        return [("Move", "width"), ("Shift", "fine"), ("Ctrl", "round x0.05"), ("Wheel", "segments"),
                ("Ctrl+Wheel", "width x1.1"), ("0-9 Tab Enter", "type width / segments"), ("LMB / Enter", "done"),
                ("H", "help"), ("Alt / MMB", "navigate"), ("RMB / Esc", "cancel")]

    def _draw(self):
        try:
            from . import modalkeys as MK
            MK.draw_card(self.region, self.mouse, "Bevel Width", f"{len(self.objs)} parts" if len(self.objs) > 1
                         else "", self._rows(), self._legend(), self.show_help)
        except Exception:
            pass

    def _header(self, context):
        if context.area is not None:
            context.area.header_text_set("Bevel Width: " + " · ".join(f"{k} {v}" for k, v in self._rows()))
            context.area.tag_redraw()

    def _end(self, context):
        self.hud.remove()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    # ---- events
    def _set(self, k):
        self.k = min(max(k, 0.001), 1000.0)
        self._apply(self.k, self.segs or None)

    def modal(self, context, event):
        from . import modalkeys as MK
        if MK.is_nav(event, self.typed.active()):
            return {'PASS_THROUGH'}
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            dx = event.mouse_region_x - self.last_x
            self.last_x = event.mouse_region_x
            self.mouse = (event.mouse_region_x, event.mouse_region_y)
            if not self.typed.active():
                k = self.k * exp(dx * (0.1 if event.shift else 1.0) / 250.0)
                if event.ctrl:
                    k = max(round(k * 20) / 20, 0.05)
                self._set(k)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        _n, w0, s0 = self.orig[self.ref]
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS', 'NUMPAD_MINUS'}:
            up = event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS'}
            if event.ctrl:
                self._set(self.k * (1.1 if up else 1 / 1.1))
            else:
                self.segs = max(1, min(64, (self.segs or s0) + (1 if up else -1)))
                self._apply(self.k, self.segs)
            self._header(context)
            return {'RUNNING_MODAL'}
        if self.typed.feed(event):
            if event.type == 'TAB':
                self._typed(self.typed.values.get(1 - self.typed.field), 1 - self.typed.field)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type == 'H':
            self.show_help = not self.show_help
            return {'RUNNING_MODAL'}
        if event.type in {'RET', 'NUMPAD_ENTER'} and self.typed.active():
            f = self.typed.field
            self._typed(self.typed.commit(), f)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
            self.factor, self.segments = self.k, self.segs
            write_steps([bpy.data.objects[n] for n in self.objs if n in bpy.data.objects])
            self._end(context)
            return {'FINISHED'}
        if event.type in {'RIGHTMOUSE', 'ESC'} or (event.type == 'Z' and event.ctrl):
            if self.typed.active() and event.type == 'RIGHTMOUSE':
                self.typed.buf = ""
                return {'RUNNING_MODAL'}
            self._restore()
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def _typed(self, v, field):
        if v is None:
            return
        _n, w0, _s0 = self.orig[self.ref]
        if field == 0 and v > 0 and w0 > 0:
            self._set(v / w0)
        elif field == 1:
            self.segs = max(1, min(64, int(round(v))))
            self._apply(self.k, self.segs)


class MODPRO_OT_smart_boolean(bpy.types.Operator):
    """The other selected parts cut, join, slice or intersect the active part (live cutters)"""
    bl_idname = "modpro.smart_boolean"
    bl_label = "Boolean"
    bl_options = {'REGISTER', 'UNDO'}

    operation: EnumProperty(name="Operation", default='DIFFERENCE', items=[
        ('DIFFERENCE', "Cut", "Subtract the other parts from the active one"),
        ('UNION', "Union", "Join the other parts to the active one"),
        ('SLICE', "Slice", "Cut, and keep the cut-out piece as its own part"),
        ('INTERSECT', "Intersect", "Keep only where the parts overlap")])

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return (context.mode == 'OBJECT' and a is not None and a.type == 'MESH' and
                sum(1 for o in context.selected_objects if o.type == 'MESH' and o is not a) >= 1)

    def execute(self, context):
        from . import hs_tools as HS
        target = context.active_object
        n = 0
        for o in list(context.selected_objects):
            if o is target or o.type != 'MESH':
                continue
            HS._style_cutter(o, target)
            HS.apply_cut_mode(context, target, o, self.operation)
            n += 1
        HS.flush_cut_warnings(self, target)
        for o in context.selected_objects:
            o.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target
        self.report({'INFO'}, f"Boolean: {n} cutter(s)")
        return {'FINISHED'}


classes = (MODPRO_OT_bevel_width, MODPRO_OT_smart_boolean)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
