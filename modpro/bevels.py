# Mako Mesh — Variable Bevel, Vertex Bevel, Clean + Bevel and Edit Edge Flow
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Bevel tools: Variable Bevel (per-edge widths), Vertex Bevel, Clean + Bevel (after booleans), Edit Edge Flow.

All of them are editable History steps (see stepkinds.py). The interactive versions are modal:
drag = width, wheel = segments, E over an edge (Variable Bevel) = give that edge its own width,
click / Enter = done, right-click / Esc = cancel (the step is removed).
"""

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from bpy_extras import view3d_utils
from mathutils import Vector

from . import history
from . import stepkinds as SK


def _edit_mesh(context):
    o = context.active_object
    return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'


def _mesh_obj(context):
    o = context.active_object
    return o is not None and o.type == 'MESH'


def _step_index(obj, st):
    h = obj.modpro_hist
    for i, s in enumerate(h.steps):
        if s == st:
            return i
    return len(h.steps) - 1


def remove_step(obj, index):
    """Drop a step (a cancelled modal) and rebuild the part without it."""
    h = obj.modpro_hist
    if not 0 <= index < len(h.steps):
        return
    st = h.steps[index]
    mod_name = None
    if st.op == 'VBEVEL':
        mod_name = SK.VB_MOD.format(st.vb_uid)
    h.steps.remove(index)
    h.active = min(h.active, len(h.steps) - 1)
    history.replay(obj, check_manual=False)
    if mod_name and obj.modifiers.get(mod_name) is not None:
        obj.modifiers.remove(obj.modifiers[mod_name])
    from .hsteps import drop_empty_history
    drop_empty_history(obj)


def _pixel_size(context, co_world):
    """World units per pixel at a point (for drag = distance)."""
    region, rv3d = context.region, context.region_data
    if region is None or rv3d is None:
        return 0.01
    p = view3d_utils.location_3d_to_region_2d(region, rv3d, co_world)
    if p is None:
        return 0.01
    a = view3d_utils.region_2d_to_location_3d(region, rv3d, p, co_world)
    b = view3d_utils.region_2d_to_location_3d(region, rv3d, p + Vector((1, 0)), co_world)
    return max((b - a).length, 1e-6)


def _sel_center(obj):
    bm = bmesh.from_edit_mesh(obj.data)
    vs = [v.co for v in bm.verts if v.select]
    c = sum(vs, Vector()) / len(vs) if vs else Vector()
    return obj.matrix_world @ c


class _StepModal:
    """The shared modal keys (modalkeys.KEYS) on the History step this operator just made: move = width (Shift =
    fine, Ctrl = round), wheel = segments, Ctrl+wheel = width x1.1, typed numbers (Tab = width / segments, Enter =
    apply), H = help, Alt / middle mouse = navigate, click / Enter / Space = done, right click / Esc = cancel (the step
    is removed, the select mode goes back)."""
    width_field = "width"
    seg_field = "segments"
    title = "Bevel"

    def _start_modal(self, context, event, st):
        from . import modalkeys as MK
        obj = context.active_object
        self.obj_name = obj.name
        self.index = _step_index(obj, st)
        self.x0 = event.mouse_region_x
        self.last_x = event.mouse_region_x
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        self.w0 = getattr(st, self.width_field)
        self.px = _pixel_size(context, _sel_center(obj))
        self.edge_mid = None
        self.typed = MK.Typed(2)
        self.show_help = True
        self.region = context.region
        if not hasattr(self, "_sel_mode"):
            self._sel_mode = tuple(context.tool_settings.mesh_select_mode)
        if not hasattr(self, "_snap"):
            from .chamfer import SelSnapshot
            self._snap = SelSnapshot(context, obj)
        self.hud = MK.HudHandle()
        self.hud.add(self._draw_hud)
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _step(self, context):
        obj = bpy.data.objects.get(self.obj_name)
        if obj is None:
            return None, None
        h = obj.modpro_hist
        return obj, (h.steps[self.index] if 0 <= self.index < len(h.steps) else None)

    def _rows(self, st):
        from .modalkeys import unit
        rows = [("Width", unit(getattr(st, self.width_field))), ("Segments", str(getattr(st, self.seg_field)))]
        if self.typed.active():
            rows.append(("Typed " + ("width" if self.typed.field == 0 else "segments"), self.typed.text()))
        return rows

    def _legend(self):
        out = [("Move", "width"), ("Shift", "fine"), ("Ctrl", "round"), ("Wheel", "segments"),
               ("Ctrl+Wheel", "width x1.1"), ("0-9 Tab Enter", "type width / segments")]
        if self._alt_click_ok():
            out.append(("E over an edge", "its own width"))
        return out + [("LMB / Enter", "done"), ("H", "help"), ("Alt / MMB", "navigate"), ("RMB / Esc", "cancel")]

    def _draw_hud(self):
        try:
            from . import modalkeys as MK
            _obj, st = self._step(bpy.context)
            if st is None or self.region is None:
                return
            MK.draw_card(self.region, self.mouse, self.title, "", self._rows(st), self._legend(), self.show_help)
        except Exception:
            pass

    def _header(self, context, extra=""):
        _obj, st = self._step(context)
        if st is None or context.area is None:
            return
        txt = (f"{self.title}: width {getattr(st, self.width_field):.4f} · segments {getattr(st, self.seg_field)}"
               f"{extra}  |  drag = width · wheel = segments · type = value · click/Enter = done · Esc = cancel")
        context.area.header_text_set(txt)
        context.area.tag_redraw()

    def _finish(self, context):
        if getattr(self, "hud", None) is not None:
            self.hud.remove()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def _drag(self, context, event, st):
        dx = event.mouse_region_x - self.last_x
        self.last_x = event.mouse_region_x
        w = getattr(st, self.width_field) + dx * self.px * (0.1 if event.shift else 1.0)
        if event.ctrl:
            from .drawcut import nice_step
            g = nice_step(max(self.w0, 1e-5) / 5)
            w = round(w / g) * g
        setattr(st, self.width_field, max(1e-5, w))

    def modal(self, context, event):
        from . import modalkeys as MK
        obj, st = self._step(context)
        if st is None:
            self._finish(context)
            return {'CANCELLED'}
        if event.type == 'E' and event.value == 'PRESS' and self._alt_click_ok():
            self._alt_click(context, event, obj, st)        # E over an edge: drag that edge's own width
            return {'RUNNING_MODAL'}
        if MK.is_nav(event, self.typed.active()):
            return {'PASS_THROUGH'}
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            self.mouse = (event.mouse_region_x, event.mouse_region_y)
            if not self.typed.active():
                self._drag(context, event, st)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS', 'NUMPAD_MINUS'}:
            up = event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS'}
            if event.ctrl:
                setattr(st, self.width_field, max(1e-5, getattr(st, self.width_field) * (1.1 if up else 1 / 1.1)))
            else:
                setattr(st, self.seg_field, max(1, min(64, getattr(st, self.seg_field) + (1 if up else -1))))
            self._header(context)
            return {'RUNNING_MODAL'}
        if self.typed.feed(event):
            if event.type == 'TAB':
                self._typed(st, self.typed.values.get(1 - self.typed.field), 1 - self.typed.field)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type == 'H':
            self.show_help = not self.show_help
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type in {'RET', 'NUMPAD_ENTER'} and self.typed.active():
            f = self.typed.field
            self._typed(st, self.typed.commit(), f)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
            self._finish(context)
            return {'FINISHED'}
        if event.type in {'RIGHTMOUSE', 'ESC'} or (event.type == 'Z' and event.ctrl):
            if self.typed.active() and event.type == 'RIGHTMOUSE':
                self.typed.buf = ""
                return {'RUNNING_MODAL'}
            remove_step(obj, self.index)
            context.tool_settings.mesh_select_mode = self._sel_mode
            self._snap.mode = self._sel_mode
            self._snap.restore(context)
            self._finish(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}

    def _typed(self, st, v, field):
        if v is None:
            return
        if field == 0 and v > 0:
            setattr(st, self.width_field, v)
        elif field == 1:
            setattr(st, self.seg_field, max(1, min(64, int(round(v)))))

    def _alt_click_ok(self):
        return False

    def _alt_click(self, context, event, obj, st):
        pass


# ---------------------------------------------------------------------------
# Variable Bevel
# ---------------------------------------------------------------------------

def next_vb_uid(obj):
    used = {s.vb_uid for s in obj.modpro_hist.steps if s.op == 'VBEVEL'}
    used |= {int(m.name.rsplit(" ", 1)[-1]) for m in obj.modifiers
             if m.name.startswith("Variable Bevel ") and m.name.rsplit(" ", 1)[-1].isdigit()}
    i = 0
    while i in used:
        i += 1
    return i


def pick_edge(context, obj, mouse, only_selected=True, radius=40):
    """The edge under the mouse (screen distance to the drawn segment). Returns its middle in part space."""
    region, rv3d = context.region, context.region_data
    if region is None or rv3d is None:
        return None
    bm = bmesh.from_edit_mesh(obj.data)
    mw = obj.matrix_world
    best, bd = None, radius
    m = Vector(mouse)
    for e in bm.edges:
        if only_selected and not e.select:
            continue
        a = view3d_utils.location_3d_to_region_2d(region, rv3d, mw @ e.verts[0].co)
        b = view3d_utils.location_3d_to_region_2d(region, rv3d, mw @ e.verts[1].co)
        if a is None or b is None:
            continue
        ab = b - a
        t = 0.0 if ab.length_squared < 1e-9 else max(0.0, min(1.0, (m - a).dot(ab) / ab.length_squared))
        d = (a + ab * t - m).length
        if d < bd:
            best, bd = e, d
    if best is None:
        return None
    return (best.verts[0].co + best.verts[1].co) / 2


def edge_width(st, mid):
    for o in SK.vb_data(st)["ov"]:
        if (Vector(o[:3]) - Vector(mid)).length < 1e-5:
            return o[3]
    return st.width


class MODPRO_OT_variable_bevel(_StepModal, bpy.types.Operator):
    """Bevel the selected edges with a live width you can vary per edge (E over an edge), as an editable step"""
    bl_idname = "modpro.variable_bevel"
    bl_label = "Variable Bevel"
    bl_options = {'REGISTER', 'UNDO'}

    width: FloatProperty(name="Width", default=0.05, min=1e-5, subtype='DISTANCE', precision=4)
    segments: IntProperty(name="Segments", default=3, min=1, max=64)
    profile: FloatProperty(name="Profile", default=0.5, min=0.0, max=1.0, subtype='FACTOR')
    title = "Variable Bevel"

    @classmethod
    def poll(cls, context):
        return _edit_mesh(context)

    def _make(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        if not any(e.select for e in bm.edges):
            self.report({'WARNING'}, "Select the edges to bevel")
            return None
        st = history.add_step(context, 'VBEVEL', width=self.width, segments=self.segments, profile=self.profile,
                              vb_uid=next_vb_uid(obj))
        if st is None:
            self.report({'WARNING'}, "Variable Bevel: the selection doesn't work for this action")
        return st

    def execute(self, context):
        return {'FINISHED'} if self._make(context) is not None else {'CANCELLED'}

    def invoke(self, context, event):
        st = self._make(context)
        if st is None:
            return {'CANCELLED'}
        return self._start_modal(context, event, st)

    def _alt_click_ok(self):
        return True

    def _alt_click(self, context, event, obj, st):
        mid = pick_edge(context, obj, (event.mouse_region_x, event.mouse_region_y))
        if mid is None:
            self.edge_mid = None
            return
        self.edge_mid = mid
        self.x0 = event.mouse_region_x
        self.w0 = edge_width(st, mid)
        self._header(context, "  · own width for one edge")

    def _drag(self, context, event, st):
        if self.edge_mid is None:
            return _StepModal._drag(self, context, event, st)
        w = max(1e-5, self.w0 + (event.mouse_region_x - self.x0) * self.px)
        SK.vb_set_override(st, self.edge_mid, w)
        obj = bpy.data.objects.get(self.obj_name)
        history.replay(obj, check_manual=False)


def set_edge_width(obj, step_index, mid, width):
    """Script / test entry: give the edge at mid (part space) of a Variable Bevel step its own width."""
    st = obj.modpro_hist.steps[step_index]
    SK.vb_set_override(st, mid, width)
    history.replay(obj, check_manual=False)


# ---------------------------------------------------------------------------
# Vertex Bevel
# ---------------------------------------------------------------------------

class MODPRO_OT_vertex_bevel(_StepModal, bpy.types.Operator):
    """Round the selected corners (vertex bevel). Drag = size, wheel = segments. One editable History step"""
    bl_idname = "modpro.vertex_bevel"
    bl_label = "Vertex Bevel"
    bl_options = {'REGISTER', 'UNDO'}

    width: FloatProperty(name="Size", default=0.1, min=1e-5, subtype='DISTANCE', precision=4)
    segments: IntProperty(name="Segments", default=4, min=1, max=64)
    profile: FloatProperty(name="Profile", default=0.5, min=0.0, max=1.0, subtype='FACTOR')
    title = "Vertex Bevel"

    @classmethod
    def poll(cls, context):
        return _edit_mesh(context)

    def _make(self, context):
        bm = bmesh.from_edit_mesh(context.active_object.data)
        if not any(v.select for v in bm.verts):
            self.report({'WARNING'}, "Select the corner vertices to round")
            return None
        st = history.add_step(context, 'BEVEL', width=self.width, segments=self.segments, profile=self.profile,
                              vertices=True)
        if st is not None:
            st.name = "Vertex Bevel"
        else:
            self.report({'WARNING'}, "Vertex Bevel: select corner vertices")
        return st

    def execute(self, context):
        return {'FINISHED'} if self._make(context) is not None else {'CANCELLED'}

    def invoke(self, context, event):
        self._sel_mode = tuple(context.tool_settings.mesh_select_mode)
        from .chamfer import SelSnapshot
        self._snap = SelSnapshot(context, context.active_object)
        st = self._make(context)
        if st is None:
            return {'CANCELLED'}
        context.tool_settings.mesh_select_mode = (True, False, False)
        return self._start_modal(context, event, st)


# ---------------------------------------------------------------------------
# Clean + Bevel (Smart Bevel after booleans)
# ---------------------------------------------------------------------------

class MODPRO_OT_clean_bevel(bpy.types.Operator):
    """Clean the mesh after booleans and bevel it in one editable step: apply the cuts, weld by distance, dissolve
flat faces, mark sharp + bevel weight by angle, add a Bevel modifier and hardened / weighted normals"""
    bl_idname = "modpro.clean_bevel"
    bl_label = "Clean + Bevel"
    bl_options = {'REGISTER', 'UNDO'}

    apply_cuts: BoolProperty(name="Apply Cuts First", default=True,
                             description="Apply the part's boolean cuts before cleaning (the cutters are deleted)")
    weld: FloatProperty(name="Weld Distance", default=1e-4, min=0.0, subtype='DISTANCE', precision=5)
    flat_angle: FloatProperty(name="Flat Angle", default=0.0872665, min=0.0, max=0.5236, subtype='ANGLE',
                              description="Faces flatter than this are merged (limited dissolve)")
    sharp_angle: FloatProperty(name="Sharp Angle", default=0.5235988, min=0.0175, max=3.1416, subtype='ANGLE')
    width: FloatProperty(name="Bevel Width", default=0.0, min=0.0, subtype='DISTANCE', precision=4,
                         description="0 = automatic (1% of the part's size)")
    segments: IntProperty(name="Segments", default=3, min=1, max=64)
    limit: EnumProperty(name="Bevel By", default='WEIGHT', items=[('WEIGHT', "Weight", ""), ('ANGLE', "Angle", "")])
    harden: BoolProperty(name="Harden Normals", default=True)

    @classmethod
    def poll(cls, context):
        return _mesh_obj(context)

    def execute(self, context):
        obj = context.active_object
        if self.apply_cuts:
            from .hs_tools import cut_mods, CUTTER_TAG
            if any(c is not None and c.get(CUTTER_TAG) is not None for _m, c, _o in cut_mods(obj)):
                was_edit = context.mode == 'EDIT_MESH'
                if was_edit:
                    bpy.ops.object.mode_set(mode='OBJECT')
                bpy.ops.modpro.apply_cutters()
                if was_edit:
                    bpy.ops.object.mode_set(mode='EDIT')
        width = self.width or max(max(obj.dimensions), 1e-4) * 0.01 / max(max(obj.scale), 1e-6)
        state = self._health_gate(context, obj)
        if state == 'BROKEN':
            width = 0.0
        st = history.add_step(context, 'SMART_CLEAN', clean_dist=self.weld, dissolve_angle=self.flat_angle,
                              sc_sharp_angle=self.sharp_angle, sc_width=width, sc_segments=self.segments,
                              sc_limit=self.limit, sc_harden=self.harden)
        if st is None:
            self.report({'WARNING'}, "Clean + Bevel failed on this mesh")
            return {'CANCELLED'}
        if state == 'BROKEN':
            h = self.health
            self.report({'WARNING'}, (
                f"Clean + Bevel: the mesh is still broken after repair ({h['non_manifold']} non-manifold, "
                f"{h['self_x']} self-intersecting faces), so the bevel was skipped. Fix the overlapping cuts "
                f"(Check Mesh → Select) and raise Bevel Width in the History step"))
        elif state == 'REPAIRED':
            self.report({'INFO'}, "Clean + Bevel: the boolean result was repaired (welded, holes filled) before beveling")
        return {'FINISHED'}

    def _health_gate(self, context, obj):
        """Check the mesh the bevel will run on: 'OK', 'REPAIRED' (merge / delete loose / fill small holes / recalc
        normals made it manifold and free of self-intersections) or 'BROKEN' (bevel would make garbage)."""
        from . import validate as V
        edit = obj.mode == 'EDIT'
        if edit:
            bm = bmesh.from_edit_mesh(obj.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)
        try:
            self.health = h = V.health(bm)
            if V.is_healthy(h):
                return 'OK'
            V.repair(bm, dist=max(self.weld, 1e-5))
            h2 = V.health(bm)
            if edit:
                bmesh.update_edit_mesh(obj.data)
            else:
                bm.to_mesh(obj.data)
                obj.data.update()
            self.health = h2
            return 'REPAIRED' if V.is_healthy(h2) else 'BROKEN'
        finally:
            if not edit:
                bm.free()


# ---------------------------------------------------------------------------
# Edit Edge Flow
# ---------------------------------------------------------------------------

class MODPRO_OT_edit_edge_flow(bpy.types.Operator):
    """Move the selected edge loops so they follow the curvature of the loops around them, as an editable step"""
    bl_idname = "modpro.edit_edge_flow"
    bl_label = "Edit Edge Flow"
    bl_options = {'REGISTER', 'UNDO'}

    adjust: FloatProperty(name="Adjust", default=1.0, min=-1.0, max=2.0, soft_min=0.0, soft_max=1.0)

    @classmethod
    def poll(cls, context):
        return _edit_mesh(context)

    def execute(self, context):
        bm = bmesh.from_edit_mesh(context.active_object.data)
        if not any(e.select for e in bm.edges):
            self.report({'WARNING'}, "Select edge loops")
            return {'CANCELLED'}
        st = history.add_step(context, 'EDGE_FLOW', flow_adjust=self.adjust)
        if st is None:
            self.report({'WARNING'}, "Edit Edge Flow: the loops need neighbour loops on both sides")
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (MODPRO_OT_variable_bevel, MODPRO_OT_vertex_bevel, MODPRO_OT_clean_bevel, MODPRO_OT_edit_edge_flow)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
