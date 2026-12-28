# Mako Mesh — Dynamic Duplication: Shift+D that stays editable
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Dynamic Duplication: Shift+D that stays editable.

Drag moves the copies (a linear Array along the drag), the wheel changes the count, Ctrl+wheel switches to a
radial array around the 3D cursor (the axis is the part's local axis closest to the view direction). The result is
an Array modifier named "Mako Duplicate" (listed in the History with the other modifiers), so count and spacing can
be changed later; click / Enter keeps it, right-click / Esc takes it away.
"""

from math import pi

import bpy
from bpy.props import EnumProperty, FloatVectorProperty, IntProperty
from bpy_extras import view3d_utils
from mathutils import Vector

DUP_MOD = "Mako Duplicate"
PIVOT_PREFIX = "Duplicate Pivot "
AXES = [('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")]


def _pivot_empty(obj, create=True):
    name = PIVOT_PREFIX + obj.name
    e = next((c for c in obj.children if c.get("modpro_dup_pivot")), None)
    if e is None and create:
        e = bpy.data.objects.new(name, None)
        e.empty_display_type = 'SPHERE'
        e.empty_display_size = 0.1
        e.hide_render = True
        e["modpro_dup_pivot"] = True
        for coll in obj.users_collection:
            coll.objects.link(e)
        e.parent = obj
        e.matrix_parent_inverse.identity()
    return e


def _clear_pivot(obj):
    e = _pivot_empty(obj, create=False)
    if e is not None:
        e.animation_data_clear()
        bpy.data.objects.remove(e)


def dup_mod(obj, create=True):
    m = obj.modifiers.get(DUP_MOD)
    if m is None and create:
        m = obj.modifiers.new(DUP_MOD, 'ARRAY')
        # copies before the finish (bevel / subdivision / normals) so every copy gets it
        mods = list(obj.modifiers)
        first = next((k for k, mm in enumerate(mods) if mm.type in {'BEVEL', 'SUBSURF', 'WEIGHTED_NORMAL'}), None)
        if first is not None:
            obj.modifiers.move(len(mods) - 1, first)
    return m


def set_linear(obj, count, offset_world):
    """count copies, each one offset_world further (world space vector)."""
    m = dup_mod(obj)
    _clear_pivot(obj)
    m.count = max(1, int(count))
    m.use_relative_offset = False
    m.use_object_offset = False
    m.offset_object = None
    m.use_constant_offset = True
    m.constant_offset_displace = obj.matrix_world.to_3x3().inverted_safe() @ Vector(offset_world)
    obj["modpro_dup_kind"] = 'LINEAR'
    return m


def _drive(e, path, index, obj, expr):
    fc = e.driver_add(path, index)
    d = fc.driver
    d.type = 'SCRIPTED'
    for v in list(d.variables):
        d.variables.remove(v)
    var = d.variables.new()
    var.name = "c"
    var.type = 'SINGLE_PROP'
    var.targets[0].id_type = 'OBJECT'
    var.targets[0].id = obj
    var.targets[0].data_path = f'modifiers["{DUP_MOD}"].count'
    d.expression = expr


def set_radial(obj, count, pivot_world, axis='Z'):
    """count copies in a full turn around pivot_world, about the part's local axis. Drivers keep the turn right when
    the count is changed later in the modifier / History."""
    m = dup_mod(obj)
    m.count = max(2, int(count))
    m.use_relative_offset = False
    m.use_constant_offset = False
    e = _pivot_empty(obj)
    m.use_object_offset = True
    m.offset_object = e
    k = 'XYZ'.index(axis)
    i, j = (k + 1) % 3, (k + 2) % 3
    c = obj.matrix_world.inverted_safe() @ Vector(pivot_world)
    ci, cj = round(c[i], 6), round(c[j], 6)
    e.animation_data_clear()
    e.rotation_mode = 'XYZ'
    e.rotation_euler = (0, 0, 0)
    e.location = (0, 0, 0)
    # offset = T(c) R T(-c): turn about the pivot without moving the part's origin
    a = "(2*pi/c)"
    _drive(e, "rotation_euler", k, obj, f"2*pi/c")
    _drive(e, "location", i, obj, f"{ci} - (cos{a}*{ci} - sin{a}*{cj})")
    _drive(e, "location", j, obj, f"{cj} - (sin{a}*{ci} + cos{a}*{cj})")
    # the same values now (drivers update on the next evaluation)
    import math
    ang = 2 * pi / m.count
    rot = [0.0, 0.0, 0.0]
    rot[k] = ang
    e.rotation_euler = rot
    loc = [0.0, 0.0, 0.0]
    loc[i] = ci - (math.cos(ang) * ci - math.sin(ang) * cj)
    loc[j] = cj - (math.sin(ang) * ci + math.cos(ang) * cj)
    e.location = loc
    obj["modpro_dup_kind"] = 'RADIAL'
    return m


def remove(obj):
    m = obj.modifiers.get(DUP_MOD)
    if m is not None:
        obj.modifiers.remove(m)
    _clear_pivot(obj)
    if "modpro_dup_kind" in obj:
        del obj["modpro_dup_kind"]


def auto_offset(obj, axis=(1.0, 0.0, 0.0), factor=1.2):
    """Default step between copies: 1.2 × the part's world size along the axis (so copies never overlap and never
    land 2 m away from a 2 cm screw)."""
    d = Vector(axis).normalized()
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    ts = [p.dot(d) for p in pts]
    span = max(ts) - min(ts)
    if span < 1e-6:
        span = max(max(obj.dimensions), 1e-3)
    return tuple(d * span * factor)


def nearest_local_axis(obj, dir_world):
    r = obj.matrix_world.to_3x3().normalized()
    d = Vector(dir_world).normalized()
    best = max(range(3), key=lambda k: abs(r.col[k].dot(d)))
    return 'XYZ'[best]


class MODPRO_OT_dynamic_duplicate(bpy.types.Operator):
    """Duplicate the part as an editable array: drag = where the copies go, wheel = how many,
Ctrl+wheel = radial around the 3D cursor. Kept as an Array modifier (editable in the History)"""
    bl_idname = "modpro.dynamic_duplicate"
    bl_label = "Dynamic Duplicate"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", default='LINEAR', items=[('LINEAR', "Linear", "Copies along a line"),
                                                           ('RADIAL', "Radial", "Copies around the 3D cursor")])
    count: IntProperty(name="Count", default=2, min=1, max=1000)
    offset: FloatVectorProperty(name="Offset", size=3, subtype='TRANSLATION', default=(0.0, 0.0, 0.0),
                                description="Linear: distance from one copy to the next (world space). "
                                            "0 = automatic: 1.2 × the part's size along X")
    axis: EnumProperty(name="Axis", items=AXES, default='Z', description="Radial: the part's local axis to turn about")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'MESH', 'CURVE', 'FONT'} and context.mode == 'OBJECT'

    def execute(self, context):
        obj = context.active_object
        if self.mode == 'LINEAR':
            if Vector(self.offset).length < 1e-9:
                self.offset = auto_offset(obj)
            set_linear(obj, self.count, self.offset)
        else:
            set_radial(obj, max(2, self.count), context.scene.cursor.location, self.axis)
        return {'FINISHED'}

    # ---------------------------------------------------------------- modal
    def _plane_point(self, context, x, y):
        region, rv3d = context.region, context.region_data
        return view3d_utils.region_2d_to_location_3d(region, rv3d, (x, y), self.anchor)

    def invoke(self, context, event):
        if context.region_data is None:
            return self.execute(context)
        obj = context.active_object
        self.obj_name = obj.name
        self.had = obj.modifiers.get(DUP_MOD) is not None
        self.anchor = obj.matrix_world.translation.copy()
        self.p0 = self._plane_point(context, event.mouse_region_x, event.mouse_region_y)
        self.count = max(2, self.count)
        self.mode = 'LINEAR'
        self.offset = (0.0, 0.0, 0.0)
        view_dir = context.region_data.view_rotation @ Vector((0, 0, -1))
        self.axis = nearest_local_axis(obj, view_dir)
        set_linear(obj, self.count, self.offset)
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _header(self, context):
        if context.area is None:
            return
        what = "linear" if self.mode == 'LINEAR' else f"radial around the 3D cursor ({self.axis})"
        context.area.header_text_set(f"Dynamic Duplicate: {self.count} copies, {what}  |  drag = place · wheel = "
                                     f"count · Ctrl+wheel = linear/radial · click = done · Esc = cancel")

    def _apply(self, context):
        obj = bpy.data.objects.get(self.obj_name)
        if obj is None:
            return
        if self.mode == 'LINEAR':
            set_linear(obj, self.count, self.offset)
        else:
            set_radial(obj, max(2, self.count), context.scene.cursor.location, self.axis)

    def modal(self, context, event):
        obj = bpy.data.objects.get(self.obj_name)
        if obj is None:
            return {'CANCELLED'}
        if event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or (event.alt and 'MOUSE' in event.type
                                                                              and event.type != 'MOUSEMOVE'):
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            if self.mode == 'LINEAR':
                p = self._plane_point(context, event.mouse_region_x, event.mouse_region_y)
                if p is not None and self.p0 is not None:
                    self.offset = p - self.p0
                    self._apply(context)
            return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS':
            if event.ctrl:
                self.mode = 'RADIAL' if self.mode == 'LINEAR' else 'LINEAR'
                if self.mode == 'RADIAL':
                    self.count = max(self.count, 3)
            else:
                self.count = max(2 if self.mode == 'RADIAL' else 1,
                                 self.count + (1 if event.type == 'WHEELUPMOUSE' else -1))
            self._apply(context)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS':
            if context.area is not None:
                context.area.header_text_set(None)
            return {'FINISHED'}
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            if not self.had:
                remove(obj)
            if context.area is not None:
                context.area.header_text_set(None)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_dynamic_duplicate,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
