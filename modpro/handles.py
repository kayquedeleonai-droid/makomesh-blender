# Mako Mesh — Viewport handles: arrows you drag directly on the part
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Viewport handles: arrows you drag directly on the part.

- Procedural part (Object Mode): size, radius, height...
- Last history step (Edit or Object Mode): extrude distance, inset depth,
  hole depth, panel line depth.

Uses Blender's native gizmo system, so hover, drag, snapping feel and
right-click cancel work like any built-in gizmo.
"""

import bpy
from mathutils import Matrix, Vector

from .icons import SECTIONS
from .props import MESH_KINDS

HALF = 'HALF'   # value shown = parameter / 2 (sizes measured from the center)
FULL = 'FULL'

# kind -> [(prop, axis/direction key, mode)]
BASE_HANDLES = {
    'CUBE': [("size_x", '+X', HALF), ("size_y", '+Y', HALF), ("size_z", '+Z', HALF)],
    'PLANE': [("size_x", '+X', HALF), ("size_y", '+Y', HALF)],
    'CYLINDER': [("radius", 'R_LOW', FULL), ("radius_top", 'R_TOP', FULL), ("height", '+Z', HALF)],
    'SPHERE': [("radius", 'R_MID', FULL)],
    'TORUS': [("radius", 'R_MID', FULL), ("minor_radius", 'RING_UP', FULL)],
    'SPRING': [("radius", 'R_MID', FULL), ("height", '+Z', HALF)],
    'SLOT': [("size_x", '+X', HALF), ("size_y", '+Y', HALF), ("height", '+Z', HALF)],
    'BOLT': [("radius", 'R_MID', FULL), ("height", 'UP0', FULL)],
    'NUT': [("radius", 'R_MID', FULL), ("height", 'UP0', FULL)],
    'RIVET': [("radius", 'R_LOW0', FULL), ("height", 'UP0', FULL)],
    'VENT': [("size_x", '+X', HALF), ("size_y", '+Y', HALF), ("height", 'UP0', FULL)],
    'C_RECT': [("size_x", '+X', HALF), ("size_y", '+Y', HALF)],
    'C_CIRCLE': [("radius", 'R_MID', FULL)],
    'C_POLY': [("radius", 'R_MID', FULL)],
    'C_LINE': [("size_x", '+X', HALF)],
}
STEP_HANDLES = {  # op -> (prop, direction along the selected faces' normal: +1 out / -1 in)
    'EXTRUDE': ("amount", +1),
    'INSET': ("depth", +1),
    'HOLE': ("hole_depth", -1),
    'PANEL_LINE': ("pl_depth", -1),
}
MAX_HANDLES = 6
MINS = {"size_x": 1e-3, "size_y": 1e-3, "size_z": 1e-3, "radius": 1e-3, "minor_radius": 1e-4, "height": 1e-3,
        "radius_top": 0.0, "hole_depth": 0.0, "pl_depth": 1e-4}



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

class Spec:
    __slots__ = ("key", "base", "dir", "k", "getter", "setter", "color", "length")

    def __init__(self, key, base, direction, k, getter, setter, color, length):
        self.key, self.base, self.dir, self.k = key, base, direction, k
        self.getter, self.setter, self.color, self.length = getter, setter, color, length


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _base_points(obj):
    """Points of the procedural base (without history steps or modifiers)."""
    from . import props
    s = obj.modpro
    if obj.type == 'MESH' and s.kind in MESH_KINDS:
        data = props.mesh_data(obj)
        if data:
            return [Vector(v) for v in data[0]]
    if obj.type == 'CURVE':
        return [p.co.xyz.copy() for sp in obj.data.splines for p in sp.points]
    return [Vector(c) for c in obj.bound_box]


def _bounds(pts):
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _anchor(kind, key, lo, hi, s):
    """(base point, direction) in local space for a handle placement key."""
    c = (lo + hi) / 2
    if key == '+X':
        return c, Vector((1, 0, 0))
    if key == '+Y':
        return c, Vector((0, 1, 0))
    if key == '+Z':
        return c, Vector((0, 0, 1))
    if key == 'R_MID':
        return Vector((c.x, c.y, c.z)), Vector((1, 0, 0))
    if key == 'R_LOW':
        return Vector((c.x, c.y, lo.z)), Vector((1, 0, 0))
    if key == 'R_LOW0':
        return Vector((c.x, c.y, lo.z)), Vector((1, 0, 0))
    if key == 'R_TOP':
        return Vector((c.x, c.y, hi.z)), Vector((0, 1, 0))
    if key == 'RING_UP':
        return Vector((c.x + s.radius, c.y, c.z)), Vector((0, 0, 1))
    if key == 'UP0':
        return Vector((c.x, c.y, lo.z)), Vector((0, 0, 1))
    return c, Vector((0, 0, 1))


def _world(obj, base_l, dir_l):
    mw = obj.matrix_world
    d = mw.to_3x3() @ dir_l
    k = d.length or 1.0
    return mw @ base_l, d / k, k


def _selected_faces(obj, context):
    """Center and average normal (local) of the selected faces of the current result."""
    if obj.mode == 'EDIT':
        import bmesh
        bm = bmesh.from_edit_mesh(obj.data)
        faces = [(f.calc_center_median(), f.normal.copy(), f.calc_area()) for f in bm.faces if f.select]
    else:
        me = obj.data
        faces = [(p.center.copy(), p.normal.copy(), p.area) for p in me.polygons if p.select]
    if not faces:
        return None
    tot = sum(a for _c, _n, a in faces) or 1.0
    c = sum((c * a for c, _n, a in faces), Vector()) / tot
    n = sum((n * a for _c, n, a in faces), Vector())
    if n.length < 1e-9:
        return None
    return c, n.normalized()


# ---------------------------------------------------------------------------
# Handle specs
# ---------------------------------------------------------------------------

def _undo_push_later():

    def _push():
        try:
            bpy.ops.ed.undo_push(message="Mako: handle")
        except RuntimeError:
            pass
        return None
    if not bpy.app.timers.is_registered(_push):
        _timer_add(_push, first_interval=0.5)


def _make_setter(obj_name, kind, prop, mode, k, step_index=None):
    def setter(value):
        obj = bpy.data.objects.get(obj_name)
        if obj is None:
            return
        if step_index is None:
            data = obj.modpro
        else:
            steps = obj.modpro_hist.steps
            if step_index >= len(steps):
                return
            data = steps[step_index]
        v = value / k
        if mode == HALF:
            v *= 2
        v = max(MINS.get(prop, -1e9), v)
        if abs(getattr(data, prop) - v) > 1e-7:
            setattr(data, prop, v)
            _undo_push_later()
    return setter


def _make_getter(obj_name, prop, mode, k, step_index=None):
    def getter():
        obj = bpy.data.objects.get(obj_name)
        if obj is None:
            return 0.0
        if step_index is None:
            data = obj.modpro
        else:
            steps = obj.modpro_hist.steps
            if step_index >= len(steps):
                return 0.0
            data = steps[step_index]
        v = getattr(data, prop)
        return (v / 2 if mode == HALF else v) * k
    return getter


def specs(context):
    try:
        ui = context.window_manager.modpro_ui
    except AttributeError:
        return []
    obj = context.active_object
    if not ui.handles or obj is None or obj.type not in {'MESH', 'CURVE'}:
        return []
    if context.mode not in {'OBJECT', 'EDIT_MESH'} or obj.get("modpro_cutter") is not None and False:
        return []
    out = []
    size = max(max(obj.dimensions), 1e-3) * 0.35 * ui.handle_size

    # 1) last history step (the one the selection belongs to)
    if obj.type == 'MESH':
        h = obj.modpro_hist
        last = max((i for i, st in enumerate(h.steps) if st.enabled), default=-1)
        if 0 <= h.active == last and h.steps[last].op in STEP_HANDLES and not h.steps[last].broken:
            st = h.steps[last]
            prop, sign = STEP_HANDLES[st.op]
            sel = _selected_faces(obj, context)
            if sel is not None:
                c, n = sel
                n = n * sign
                base_l = c - n * getattr(st, prop)
                base, d, k = _world(obj, base_l, n)
                out.append(Spec(("STEP", last, prop), base, d, k,
                                _make_getter(obj.name, prop, FULL, k, last),
                                _make_setter(obj.name, st.op, prop, FULL, k, last),
                                SECTIONS["editar"][2], size))
                return out

    # 2) procedural base parameters
    s = obj.modpro
    if context.mode == 'OBJECT' and s.live and s.kind in BASE_HANDLES:
        pts = _base_points(obj)
        if pts:
            lo, hi = _bounds(pts)
            color = SECTIONS["curvas" if s.kind.startswith("C_") else "criar"][2]
            for prop, key, mode in BASE_HANDLES[s.kind]:
                base_l, dir_l = _anchor(s.kind, key, lo, hi, s)
                base, d, k = _world(obj, base_l, dir_l)
                out.append(Spec(("BASE", s.kind, prop), base, d, k,
                                _make_getter(obj.name, prop, mode, k),
                                _make_setter(obj.name, s.kind, prop, mode, k),
                                color, size))
    return out[:MAX_HANDLES]


def handle_matrix(spec):
    rot = Vector((0, 0, 1)).rotation_difference(spec.dir).to_matrix().to_4x4()
    return Matrix.Translation(spec.base) @ rot


# ---------------------------------------------------------------------------
# Gizmo group
# ---------------------------------------------------------------------------

class MODPRO_GGT_handles(bpy.types.GizmoGroup):
    bl_idname = "MODPRO_GGT_handles"
    bl_label = "Mako Handles"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'3D', 'PERSISTENT'}

    @classmethod
    def poll(cls, context):
        try:
            return bool(specs(context))
        except Exception:
            return False

    def setup(self, context):
        self.pool = []
        self.keys = []
        for _ in range(MAX_HANDLES):
            gz = self.gizmos.new("GIZMO_GT_arrow_3d")
            gz.draw_style = 'BOX'
            gz.use_draw_scale = False
            gz.scale_basis = 1.0
            gz.alpha = 0.9
            gz.alpha_highlight = 1.0
            gz.color_highlight = (1.0, 1.0, 1.0)
            gz.hide = True
            self.pool.append(gz)

    def _sync(self, context):
        sp = specs(context)
        keys = [x.key for x in sp]
        rebind = keys != self.keys
        for i, gz in enumerate(self.pool):
            if i < len(sp):
                x = sp[i]
                if rebind and not gz.is_modal:
                    gz.target_set_handler("offset", get=x.getter, set=x.setter)
                gz.matrix_basis = handle_matrix(x)
                gz.length = x.length
                gz.color = x.color[:3]
                gz.hide = False
            else:
                gz.hide = True
        if rebind:
            self.keys = keys

    def refresh(self, context):
        self._sync(context)

    def draw_prepare(self, context):
        self._sync(context)


classes = (MODPRO_GGT_handles,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    _timers_clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
