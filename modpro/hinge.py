# Mako Mesh — Hinge: a part that turns about an edge, between two limits, with one slider
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Hinge (Hard S). Doors, flaps, covers, legs: pick the edge it turns about (Edit Mode), or the part and then the pin it turns
around (Object Mode, the pin last). The part gets a small pivot with Open (0 to 1) between two angles; Open can be animated."""
import math

import bpy
from bpy.props import BoolProperty, FloatProperty, PointerProperty
from mathutils import Matrix, Vector


class ModProHinge(bpy.types.PropertyGroup):
    on: BoolProperty(default=False)
    open: FloatProperty(name="Open", default=0.0, min=0.0, max=1.0, subtype='FACTOR', description="From closed to open")
    low: FloatProperty(name="Closed At", default=0.0, min=-math.tau, max=math.tau, subtype='ANGLE')
    high: FloatProperty(name="Open At", default=math.pi / 2, min=-math.tau, max=math.tau, subtype='ANGLE')


def of(ob):
    """The pivot an object turns on (or itself)."""
    while ob is not None:
        h = getattr(ob, "modpro_hinge", None)
        if h is not None and h.on:
            return ob
        ob = ob.parent
    return None


def free(context, ob):
    """A part that can move on its own. Cuts made by something that stays behind go into its mesh, and its Symmetry keeps
    the plane it has now (else the plane would swing along)."""
    if ob.type != 'MESH':
        return
    from . import hs_tools as HS
    mir = HS.find_mirror(ob)
    if any(c is not None and c.parent is not ob for _m, c, _o in HS.cut_mods(ob)):
        was = mir.show_viewport if mir is not None else None
        if mir is not None:
            mir.show_viewport = False
        dg = context.evaluated_depsgraph_get()
        dg.update()
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        for m in [m for m in ob.modifiers if m is not mir]:
            ob.modifiers.remove(m)
        for k in ("custom_normal", HS.SHADE_ATTR, HS.SHADE_AT, HS.SEAM_ATTR):
            at = me.attributes.get(k)
            if at is not None:
                me.attributes.remove(at)
        if hasattr(me, "set_sharp_from_angle"):
            me.set_sharp_from_angle(angle=0.52)
        old, ob.data = ob.data, me
        me.name = ob.name
        if old.users == 0:
            bpy.data.meshes.remove(old)
        h = getattr(ob, "modpro_hist", None)
        if h is not None:
            h.steps.clear()
        if mir is not None:
            mir.show_viewport = was
    if mir is not None and mir.mirror_object is None:
        e = bpy.data.objects.new(f"Mirror {ob.name}", None)
        for col in (ob.users_collection or [context.scene.collection])[:1]:
            col.objects.link(e)
        e.empty_display_size = e.empty_display_size * 0.05
        e.matrix_world = ob.matrix_world
        e.hide_set(True)
        mir.mirror_object = e
    context.view_layer.update()


def make(context, parts, at, axis, low=0.0, high=math.pi / 2, name=""):
    """A pivot at a point, its X along the axis; the parts hang on it where they are."""
    for o in parts:
        free(context, o)
    e = bpy.data.objects.new(f"Hinge {name or parts[0].name}", None)
    for col in (parts[0].users_collection or [context.scene.collection])[:1]:
        col.objects.link(e)
    e.empty_display_type = 'SINGLE_ARROW'
    e.empty_display_size = max(max(parts[0].dimensions) * 0.25, 1e-3)
    x = Vector(axis).normalized()
    base = Matrix.Translation(at) @ x.to_track_quat('X', 'Z').to_matrix().to_4x4()
    up = parts[0].parent
    if up is not None and up not in parts:
        e.parent = up
        e.matrix_parent_inverse = up.matrix_world.inverted_safe() @ base       # so that its own rotation starts at zero
    else:
        # without a parent the frame goes into the delta transform: rotation stays free for Open
        e.delta_location = base.translation
        e.delta_rotation_euler = base.to_euler()
    context.view_layer.update()
    h = e.modpro_hinge
    h.on, h.low, h.high = True, low, high
    d = e.driver_add("rotation_euler", 0).driver
    d.type = 'SCRIPTED'
    for v, path in (("o", "open"), ("a", "low"), ("b", "high")):
        var = d.variables.new()
        var.name = v
        var.targets[0].id = e
        var.targets[0].data_path = f"modpro_hinge.{path}"
    d.expression = "a + (b - a) * o"
    for o in parts:
        w = o.matrix_world.copy()
        o.parent = e
        o.matrix_parent_inverse = base.inverted()
        o.matrix_basis = w if up is None or up in parts else base @ base.inverted() @ w
    context.view_layer.update()
    return e


class MODPRO_OT_hinge(bpy.types.Operator):
    """Make the part turn like a door. Edit Mode: pick the edge it turns about. Object Mode: select the part, then the pin last.
    Open in its balloon swings it between two angles"""
    bl_idname = "modpro.hinge"
    bl_label = "Hinge"
    bl_options = {'REGISTER', 'UNDO'}

    low: FloatProperty(name="Closed At", default=0.0, min=-math.tau, max=math.tau, subtype='ANGLE')
    high: FloatProperty(name="Open At", default=math.pi / 2, min=-math.tau, max=math.tau, subtype='ANGLE')
    open: FloatProperty(name="Open", default=0.0, min=0.0, max=1.0, subtype='FACTOR')
    flip: BoolProperty(name="Other Way", default=False)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        import bmesh
        act = context.active_object
        if context.mode == 'EDIT_MESH':
            bm = bmesh.from_edit_mesh(act.data)
            es = [e for e in bm.edges if e.select]
            if not es:
                self.report({'WARNING'}, "Hinge: pick the edge the part turns about")
                return {'CANCELLED'}
            w = act.matrix_world
            co = [w @ v.co for v in {v for e in es for v in e.verts}]
            a = max(co, key=lambda p: (p - co[0]).length)
            b = max(co, key=lambda p: (p - a).length)
            at, axis, parts = (a + b) / 2, b - a, [act]
            bpy.ops.object.mode_set(mode='OBJECT')
        else:
            parts = [o for o in context.selected_objects if o is not act and o.type != 'EMPTY']
            if not parts:
                self.report({'WARNING'}, "Hinge: pick an edge in Edit Mode, or select the part and then its pin")
                return {'CANCELLED'}
            d = act.dimensions                          # the pin's own long or round axis
            k = min(range(3), key=lambda k: abs(d[(k + 1) % 3] - d[(k + 2) % 3]) / max(d[(k + 1) % 3], d[(k + 2) % 3], 1e-9) - d[k] / max(d.length, 1e-9) * 0.1)
            at, axis = act.matrix_world @ (sum((Vector(c) for c in act.bound_box), Vector()) / 8), act.matrix_world.to_3x3().col[k]
        if max(axis, key=abs) < 0:                      # the same way round for both sides of a part
            axis = -axis
        e = make(context, parts, at, -axis if self.flip else axis, self.low, self.high)
        e.modpro_hinge.open = self.open
        self.report({'INFO'}, f"Hinge: {len(parts)} part{'s' if len(parts) != 1 else ''}, Open swings {'them' if len(parts) != 1 else 'it'}")
        return {'FINISHED'}


def register():
    bpy.utils.register_class(ModProHinge)
    bpy.types.Object.modpro_hinge = PointerProperty(type=ModProHinge)
    bpy.utils.register_class(MODPRO_OT_hinge)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_hinge)
    del bpy.types.Object.modpro_hinge
    bpy.utils.unregister_class(ModProHinge)
