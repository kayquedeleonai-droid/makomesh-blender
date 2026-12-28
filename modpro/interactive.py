# Mako Mesh — Blender's E, I and Ctrl+B as editable History steps with the same drag feel
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Blender's own keys (E, I, Ctrl+B) on any mesh become editable History steps, with the same drag feel:
move the mouse to set the value, click/Enter to confirm, Esc/right-click to cancel, Shift = precise, Ctrl = snap,
wheel = bevel segments. When the selection doesn't suit a step, Blender's own tool runs instead, so nothing blocks you."""

import bpy
import bmesh
from bpy.props import EnumProperty

from . import history

SPEC = {
    'EXTRUDE': dict(field="amount", start=0.0, lo=None, native=("view3d", "edit_mesh_extrude_move_normal"),
                    label="Extrude"),
    'INSET': dict(field="thickness", start=1e-4, lo=1e-4, native=("mesh", "inset"), label="Inset"),
    'BEVEL': dict(field="width", start=1e-4, lo=1e-4, native=("mesh", "bevel"), label="Bevel"),
}


MAX_FACES = 150_000   # above this, rebuilding the history on every drag would be slow: Blender's tool runs


_why = ""


def use_history(context, op):
    """True when this key should make a Mako History step: any mesh, one object in Edit Mode, a fitting
    selection (Blender's own tool runs otherwise, so nothing ever blocks; _why says why, for the message)."""
    global _why
    _why = ""
    o = context.active_object
    if o is None or o.type != 'MESH' or context.mode != 'EDIT_MESH':
        return False
    if len(context.objects_in_mode) > 1:
        _why = "several objects are in Edit Mode"
        return False
    bm = bmesh.from_edit_mesh(o.data)
    if len(bm.faces) > MAX_FACES:
        _why = f"the part has over {MAX_FACES:,} faces"
        return False
    if op == 'EXTRUDE':
        return any(f.select for f in bm.faces) or any(e.select for e in bm.edges)
    if op == 'INSET':
        return any(f.select for f in bm.faces)
    if op == 'BEVEL':
        return any(e.select for e in bm.edges) or any(v.select for v in bm.verts)
    return False


def start(context, op):
    """Make the step at its start value. Returns the step (or None)."""
    sp = SPEC[op]
    params = {sp["field"]: sp["start"]}
    if op == 'BEVEL':
        vm = tuple(context.tool_settings.mesh_select_mode)
        from .corners import bevel_profile
        params.update(segments=3, vertices=vm[0] and not vm[1] and not vm[2], profile=bevel_profile())
    return history.add_step(context, op, **params)


def set_value(step, op, value):
    sp = SPEC[op]
    if sp["lo"] is not None:
        value = max(sp["lo"], value)
    setattr(step, sp["field"], value)          # the step's update rebuilds the part live


def cancel(obj, index):
    h = obj.modpro_hist
    if 0 <= index < len(h.steps):
        h.steps.remove(index)
        h.active = -1
        history.replay(obj, check_manual=False)


class MODPRO_OT_step_drag(bpy.types.Operator):
    """Extrude / Inset / Bevel by dragging, kept as an editable History step"""
    bl_idname = "modpro.step_drag"
    bl_label = "Drag Step"
    bl_options = {'REGISTER', 'UNDO'}

    op: EnumProperty(name="Action", items=[('EXTRUDE', "Extrude", ""), ('INSET', "Inset", ""), ('BEVEL', "Bevel", "")])

    @classmethod
    def description(cls, context, props):
        return f"{SPEC[props.op]['label']} by dragging the mouse, kept in the History (editable later)"

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def _native(self):
        mod, name = SPEC[self.op]["native"]
        try:
            if self.op == 'BEVEL':
                return getattr(getattr(bpy.ops, mod), name)('INVOKE_DEFAULT', affect='EDGES')
            return getattr(getattr(bpy.ops, mod), name)('INVOKE_DEFAULT')
        except RuntimeError:
            return {'CANCELLED'}

    def invoke(self, context, event):
        if self.op == 'INSET' and context.mode == 'EDIT_MESH':
            # I = Smart Inset (Blender's feel: mouse thickness, Ctrl depth, B or I individual, O outset)
            try:
                bmi = bmesh.from_edit_mesh(context.active_object.data)
                if any(f.select for f in bmi.faces):
                    bpy.ops.modpro.smart_inset('INVOKE_DEFAULT')
                    return {'CANCELLED'}
            except (RuntimeError, AttributeError):
                pass
        if not use_history(context, self.op):
            if _why:
                self.report({'INFO'}, f"Blender's own {SPEC[self.op]['label']} (no balloon): {_why}")
            self._native()
            return {'CANCELLED'}
        obj = context.active_object
        st = start(context, self.op)
        if st is None:
            self._native()
            return {'CANCELLED'}
        self.obj = obj
        self.index = list(obj.modpro_hist.steps).index(st)
        self.x0 = event.mouse_x
        self.size = max(max(obj.dimensions), 1e-3)
        self.value = SPEC[self.op]["start"]
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _step(self):
        h = self.obj.modpro_hist
        return h.steps[self.index] if self.index < len(h.steps) else None

    def _header(self, context):
        from .measure import fmt
        st = self._step()
        extra = f" · {st.segments} segments (wheel)" if self.op == 'BEVEL' and st is not None else ""
        if context.area:
            context.area.header_text_set(
                f"{SPEC[self.op]['label']}: {fmt(context.scene, self.value)}{extra}   ·   Shift precise · Ctrl snap · "
                "click/Enter confirm · Esc cancel")

    def modal(self, context, event):
        st = self._step()
        if st is None:
            return self._end(context, {'CANCELLED'})
        if event.type == 'MOUSEMOVE':
            k = self.size / (2000.0 if event.shift else 400.0)
            v = (event.mouse_x - self.x0) * k
            if event.ctrl:
                step = self.size / 20.0
                v = round(v / step) * step
            if self.op != 'EXTRUDE':
                v = abs(v)
            if abs(v - self.value) > 1e-7:
                self.value = v
                set_value(st, self.op, v)
            self._header(context)
            return {'RUNNING_MODAL'}
        if self.op == 'BEVEL' and event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS', 'NUMPAD_MINUS'} \
                and event.value == 'PRESS':
            st.segments = max(1, st.segments + (1 if event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS'} else -1))
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS':
            return self._end(context, {'FINISHED'})
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            cancel(self.obj, self.index)
            return self._end(context, {'CANCELLED'})
        return {'RUNNING_MODAL'}

    def _end(self, context, result):
        if context.area:
            context.area.header_text_set(None)
        return result


addon_keymaps = []


def add_keymaps(on=True):
    remove_keymaps()
    if not on:
        return
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    km = kc.keymaps.new(name="Mesh", space_type='EMPTY')
    try:                     # Maya keys: E is the Rotate tool, the extrude step moves to Ctrl+E (as in Maya)
        from . import keymap_maya
        maya = keymap_maya.is_active()
    except Exception:
        maya = False
    for key, op, ctrl in (('E', 'EXTRUDE', maya), ('I', 'INSET', False), ('B', 'BEVEL', True)):
        kmi = km.keymap_items.new(MODPRO_OT_step_drag.bl_idname, key, 'PRESS', ctrl=ctrl)
        kmi.properties.op = op
        addon_keymaps.append((km, kmi))


def remove_keymaps():
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    addon_keymaps.clear()


classes = (MODPRO_OT_step_drag,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    remove_keymaps()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
