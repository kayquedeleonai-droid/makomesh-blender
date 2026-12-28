# Mako Mesh — Quick Sculpt: brushes as buttons, symmetry, remesh and simplify
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Quick Sculpt: brushes as buttons, symmetry, remesh and simplify."""

import bpy
from bpy.props import StringProperty
from .editcheck import editable_reason, guard_poll

# (Blender brush name, button text, icon, tooltip)
BRUSHES = [
    ("Grab", "Grab", 'VIEW_PAN', "Pulls part of the shape"),
    ("Elastic Grab", "Soft Grab", 'HAND', "Pulls with soft falloff, great for silhouettes"),
    ("Smooth", "Smooth", 'MOD_SMOOTH', "Smooths the surface"),
    ("Inflate/Deflate", "Inflate", 'SPHERECURVE', "Inflates (Ctrl deflates)"),
    ("Flatten/Contrast", "Flatten", 'SNAP_FACE', "Flattens the area onto a plane"),
    ("Trim", "Trim Plane", 'SELECT_SUBTRACT', "Cuts the surface to a flat plane (hard-surface)"),
    ("Scrape Multiplane", "Crisp Edge", 'SHARPCURVE', "Makes crisp corners between two planes"),
    ("Crease Sharp", "Crease", 'EDGE_CREASE', "Scores a thin crease"),
    ("Clay Strips", "Clay", 'BRUSH_DATA', "Builds up volume in layers"),
    ("Draw Sharp", "Draw Sharp", 'LINCURVE', "Draws fine details"),
    ("Pinch/Magnify", "Pinch", 'PIVOT_MEDIAN', "Pinches the surface to sharpen corners"),
    ("Snake Hook", "Stretch", 'FORCE_CURVE', "Pulls long shapes out"),
]
LEGACY_TOOL = {  # Blender 4.2 (before brush assets)
    "Grab": "Grab", "Elastic Grab": "Elastic Deform", "Smooth": "Smooth", "Inflate/Deflate": "Inflate",
    "Flatten/Contrast": "Flatten", "Trim": "Flatten", "Scrape Multiplane": "Multi-plane Scrape",
    "Crease Sharp": "Crease", "Clay Strips": "Clay Strips", "Draw Sharp": "Draw Sharp",
    "Pinch/Magnify": "Pinch", "Snake Hook": "Snake Hook",
}


def paint_settings(context):
    ts = context.tool_settings
    sc = ts.sculpt
    ups = getattr(sc, "unified_paint_settings", None) or getattr(ts, "unified_paint_settings", None)
    return sc, ups


def _enter_sculpt(context):
    obj = context.active_object
    obj.modpro.live = False
    if context.mode != 'SCULPT':
        bpy.ops.object.mode_set(mode='SCULPT')


@guard_poll
class MODPRO_OT_sculpt_mode(bpy.types.Operator):
    """Enter/leave Sculpt Mode (the part stops being procedural)"""
    bl_idname = "modpro.sculpt_mode"
    bl_label = "Sculpt Mode"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH'

    def execute(self, context):
        if context.mode == 'SCULPT':
            bpy.ops.object.mode_set(mode='OBJECT')
        else:
            _enter_sculpt(context)
        return {'FINISHED'}


@guard_poll
class MODPRO_OT_sculpt_brush(bpy.types.Operator):
    """Pick the sculpt brush"""
    bl_idname = "modpro.sculpt_brush"
    bl_label = "Brush"
    bl_options = {'REGISTER', 'UNDO'}

    brush: StringProperty(name="Brush", default="Grab", description="Name of the sculpt brush to pick")

    @classmethod
    def description(cls, context, props):
        for b in BRUSHES:
            if b[0] == props.brush:
                return b[3]
        return ""

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH'

    def execute(self, context):
        _enter_sculpt(context)
        try:
            bpy.ops.brush.asset_activate(
                asset_library_type='ESSENTIALS',
                relative_asset_identifier=f"brushes/essentials_brushes-mesh_sculpt.blend/Brush/{self.brush}")
        except (AttributeError, RuntimeError, TypeError):
            try:
                bpy.ops.wm.tool_set_by_id(name="builtin_brush." + LEGACY_TOOL.get(self.brush, self.brush))
            except RuntimeError as e:
                self.report({'WARNING'}, f"Couldn't find the brush {self.brush}: {e}")
                return {'CANCELLED'}
        return {'FINISHED'}


@guard_poll
class MODPRO_OT_remesh(bpy.types.Operator):
    """Rebuild the mesh dense and even, ready for sculpting"""
    bl_idname = "modpro.remesh"
    bl_label = "Remesh"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH' and context.mode in {'OBJECT', 'SCULPT'}

    def execute(self, context):
        obj = context.active_object
        why = editable_reason(obj)
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        me = obj.data
        vs, fix_poles, note = remesh_plan(obj, context.window_manager.modpro_ui.remesh_size)
        if vs is None:
            self.report({'WARNING'}, note)
            return {'CANCELLED'}
        n = len(me.vertices)
        old = (me.remesh_voxel_size, me.use_remesh_fix_poles, me.use_remesh_preserve_volume)
        me.remesh_voxel_size = vs
        # Blender's "Fix Poles" crashes when the voxel result is a handful of voxels:
        # only use it when the part spans enough voxels.
        me.use_remesh_fix_poles = fix_poles
        me.use_remesh_preserve_volume = True
        try:
            bpy.ops.object.voxel_remesh()
        except RuntimeError as e:
            me.remesh_voxel_size, me.use_remesh_fix_poles, me.use_remesh_preserve_volume = old
            msg = str(e).replace("Error: ", "").strip().splitlines()[0] if str(e) else "Remesh failed"
            self.report({'WARNING'}, f"Remesh failed: {msg}. Try a larger Detail value")
            return {'CANCELLED'}
        obj.modpro.live = False
        txt = f"Remesh: {n} -> {len(me.vertices)} vertices"
        self.report({'WARNING'} if note else {'INFO'}, txt + (f" ({note})" if note else ""))
        return {'FINISHED'}


# Above this many voxels the remesher can use many GB of memory and the OS kills Blender.
REMESH_MAX_VOXELS = 2.0e7
# Fewer voxels than this across the part: "Fix Poles" can segfault (Blender bug) and the
# result is no longer the part's shape anyway.
REMESH_MIN_SPAN = 8.0


def remesh_plan(obj, detail_world):
    """Voxel size (mesh space) for a voxel remesh of obj, from the Detail value (world units).

    Returns (voxel_size, use_fix_poles, note). voxel_size is None when the part can't be
    remeshed (note says why). note is non-empty when the size was adjusted."""
    me = obj.data
    nv = len(me.vertices)
    if nv == 0 or len(me.polygons) == 0:
        return None, False, "The part has no faces to remesh"
    try:
        import numpy as np
        co = np.empty(nv * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        dims = [float(x) for x in (co.max(axis=0) - co.min(axis=0))]
    except Exception:
        xs = [v.co for v in me.vertices]
        dims = [max(c[i] for c in xs) - min(c[i] for c in xs) for i in range(3)]
    if not all(d == d and abs(d) != float("inf") for d in dims):
        return None, False, "The part has invalid vertex positions"
    dmax = max(dims)
    if dmax <= 1e-6:
        return None, False, "The part has no size (all vertices at one point): nothing to remesh"
    try:
        sc = max(abs(s) for s in obj.matrix_world.to_scale())
    except Exception:
        sc = 1.0
    if sc <= 1e-12:
        sc = 1.0
    vs = max(float(detail_world), 1e-9) / sc          # world detail -> mesh units
    note = ""
    if dmax / vs < REMESH_MIN_SPAN:
        vs = dmax / REMESH_MIN_SPAN
        note = "Detail was too coarse for this part; used %.4g" % (vs * sc)
    # the remesher pads the grid by a voxel on each side; a flat axis still costs ~3 voxels
    def count(v):
        n = 1.0
        for d in dims:
            n *= max(d, v) / v + 3.0
        return n
    if count(vs) > REMESH_MAX_VOXELS:
        lo, hi = vs, dmax
        for _ in range(60):
            mid = (lo + hi) * 0.5
            if count(mid) > REMESH_MAX_VOXELS:
                lo = mid
            else:
                hi = mid
        vs = hi
        note = "Detail was too fine for this part's size (memory); used %.4g" % (vs * sc)
    if vs < 2e-5:
        return None, False, "The part is too small to remesh (voxel size below 0.00002)"
    fix_poles = dmax / vs >= REMESH_MIN_SPAN * 2
    return vs, fix_poles, note



@guard_poll
class MODPRO_OT_simplify(bpy.types.Operator):
    """Add a modifier that reduces polygons (adjust the ratio)"""
    bl_idname = "modpro.simplify"
    bl_label = "Simplify"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH'

    def execute(self, context):
        obj = context.active_object
        m = obj.modifiers.get("Simplify") or obj.modifiers.new("Simplify", 'DECIMATE')
        m.ratio = 0.3
        m.use_collapse_triangulate = False
        return {'FINISHED'}


classes = (MODPRO_OT_sculpt_mode, MODPRO_OT_sculpt_brush, MODPRO_OT_remesh, MODPRO_OT_simplify)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
