# Mako Mesh — Auto Symmetry: one-click symmetry that picks the side for you
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Auto Symmetry: one click symmetry that picks the side for you.

Keeps the half facing the camera (or the bigger half when the view is straight on / there is no view), bisects at
the part's center plane, mirrors and welds the seam — one editable History step (Symmetrize) — and briefly draws the
seam in the viewport.
"""

import bmesh
import bpy
from .editcheck import guard_poll
from bpy.props import EnumProperty
from mathutils import Vector

from . import history

_seams = []          # (obj name, axis, time) shown for a moment



_timers = []        # every timer this module registered: unregister() removes the ones still pending


def _timer_add(fn, **kw):
    """bpy.app.timers.register that remembers fn, so disabling the add-on leaves no timer behind."""
    _timers[:] = [f for f in _timers if bpy.app.timers.is_registered(f)]
    _timers.append(fn)
    return bpy.app.timers.register(fn, **kw)


def _timers_clear():
    for f in _timers:
        try:
            if bpy.app.timers.is_registered(f):
                bpy.app.timers.unregister(f)
        except (ValueError, RuntimeError):
            pass
    _timers.clear()

def bigger_side(obj, axis):
    """+1 when the + half of the part (local axis) has more surface than the - half, else -1."""
    if obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(obj.data).copy()
    else:
        bm = bmesh.new()
        bm.from_mesh(obj.data)
    pos = neg = 0.0
    for f in bm.faces:
        c = f.calc_center_median()[axis]
        a = f.calc_area()
        if c > 1e-6:
            pos += a
        elif c < -1e-6:
            neg += a
    if not len(bm.faces):
        for v in bm.verts:
            if v.co[axis] > 0:
                pos += 1
            elif v.co[axis] < 0:
                neg += 1
    bm.free()
    return 1 if pos >= neg else -1


def camera_side(obj, axis, view_location, view_dir=None):
    """+1 / -1: the half facing the camera, 0 when the camera looks straight along the mirror plane."""
    if view_location is None:
        return 0
    loc = obj.matrix_world.inverted_safe() @ Vector(view_location)
    dims = max(max(obj.dimensions), 1e-6)
    if abs(loc[axis]) < dims * 0.05:
        return 0
    return 1 if loc[axis] > 0 else -1


def auto_axis(obj, view_rotation=None):
    """The part's local axis closest to the screen's horizontal (what you see as left/right). X without a view."""
    if view_rotation is None:
        return 'X'
    right = view_rotation @ Vector((1, 0, 0))
    r = obj.matrix_world.to_3x3().normalized()
    return 'XYZ'[max(range(3), key=lambda k: abs(r.col[k].dot(right)))]


def _view(context):
    rv3d = getattr(context, "region_data", None)
    if rv3d is None:
        return None, None
    vi = rv3d.view_matrix.inverted()
    return vi.translation.copy(), rv3d.view_rotation.copy()


def _draw_seams():
    import time
    try:
        import gpu
        from gpu_extras.batch import batch_for_shader
    except Exception:
        return
    now = time.time()
    _seams[:] = [s for s in _seams if now - s[2] < 2.5]
    for name, axis, t in _seams:
        obj = bpy.data.objects.get(name)
        if obj is None:
            continue
        bb = [Vector(c) for c in obj.bound_box]
        lo = Vector([min(c[i] for c in bb) for i in range(3)])
        hi = Vector([max(c[i] for c in bb) for i in range(3)])
        i, j = [k for k in range(3) if k != axis]
        pts = []
        for a, b in ((lo[i], lo[j]), (hi[i], lo[j]), (hi[i], hi[j]), (lo[i], hi[j])):
            p = Vector((0, 0, 0))
            p[i], p[j] = a, b
            pts.append(obj.matrix_world @ p)
        alpha = max(0.0, 1.0 - (now - t) / 2.5)
        sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
        sh.uniform_float("lineWidth", 2.5)
        sh.uniform_float("color", (0.55, 0.36, 0.96, 0.9 * alpha))
        lines = [pts[0], pts[1], pts[1], pts[2], pts[2], pts[3], pts[3], pts[0]]
        batch_for_shader(sh, 'LINES', {"pos": lines}).draw(sh)
        gpu.state.blend_set('NONE')


_handle = [None]


def show_seam(context, obj, axis):
    import time
    _seams.append((obj.name, axis, time.time()))
    if bpy.app.background:
        return
    if _handle[0] is None:
        try:
            _handle[0] = bpy.types.SpaceView3D.draw_handler_add(_draw_seams, (), 'WINDOW', 'POST_VIEW')
        except Exception:
            return

    def tick():
        for a in getattr(bpy.context.screen, "areas", []) if bpy.context.screen else []:
            if a.type == 'VIEW_3D':
                a.tag_redraw()
        if _seams:
            return 0.1
        return None
    _timer_add(tick, first_interval=0.05)


@guard_poll
class MODPRO_OT_auto_symmetry(bpy.types.Operator):
    """Auto Symmetry: keep the half facing the camera (or the bigger half), bisect at the center, mirror and weld the
seam in one editable History step"""
    bl_idname = "modpro.auto_symmetry"
    bl_label = "Auto Symmetry"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Axis", default='AUTO', items=[
        ('AUTO', "Auto", "The part's axis that runs left-right on screen (X without a view)"),
        ('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    keep: EnumProperty(name="Keep", default='CAMERA', items=[
        ('CAMERA', "Facing Camera", "The half the camera sees (the bigger half if the view is straight on)"),
        ('BIGGER', "Bigger Half", "The half with more surface"),
        ('POSITIVE', "+ Half", ""), ('NEGATIVE', "− Half", "")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def execute(self, context):
        obj = context.active_object
        loc, rot = _view(context)
        axis = self.axis if self.axis != 'AUTO' else auto_axis(obj, rot)
        k = 'XYZ'.index(axis)
        side = 0
        if self.keep == 'POSITIVE':
            side = 1
        elif self.keep == 'NEGATIVE':
            side = -1
        elif self.keep == 'CAMERA':
            side = camera_side(obj, k, loc)
        if side == 0:
            side = bigger_side(obj, k)
        st = history.add_step(context, 'SYMMETRIZE', sym_axis=axis, sym_positive=side > 0)
        if st is None:
            self.report({'WARNING'}, "Auto Symmetry failed on this mesh")
            return {'CANCELLED'}
        st.name = f"Auto Symmetry {axis} ({'+' if side > 0 else '−'} kept)"
        show_seam(context, obj, k)
        self.report({'INFO'}, f"Symmetry on {axis}: kept the {'+' if side > 0 else '−'} half")
        return {'FINISHED'}


classes = (MODPRO_OT_auto_symmetry,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    _timers_clear()
    if _handle[0] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_handle[0], 'WINDOW')
        except Exception:
            pass
        _handle[0] = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
