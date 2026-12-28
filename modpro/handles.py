# Mako Mesh — Viewport handles: arrows you drag directly on the part
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Viewport handles: arrows you drag directly on the part.

- Last history step (Edit or Object Mode): extrude distance, inset depth,
  hole depth, panel line depth (orange, the Edit colour). Drag it: the step
  changes live with its value next to the arrow; Esc / right-click cancels;
  one undo step on release. A click on it is not a click away (the step stays).
- Procedural part size (Object Mode): opt-in (Size Handles on Parts), so a new
  part shows only Blender's move gizmo; when on, the arrows use the axis
  colours (X red, Y green, Z blue).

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

    def tip(self):
        """World point at the end of the arrow (its base moved by the value, plus the arrow's length)."""
        try:
            v = self.getter()
        except Exception:
            v = 0.0
        return self.base + self.dir * (v + self.length)


AXIS_FALLBACK = ((1.0, 0.2, 0.32), (0.55, 0.86, 0.0), (0.16, 0.56, 1.0))


def axis_color(dir_l, context=None):
    """The theme's X / Y / Z colour for a handle along that (local) direction."""
    i = max(range(3), key=lambda k: abs(dir_l[k]))
    try:
        ui = (context or bpy.context).preferences.themes[0].user_interface
        return tuple(getattr(ui, ("axis_x", "axis_y", "axis_z")[i]))[:3]
    except Exception:
        return AXIS_FALLBACK[i]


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
            if not _drag["on"]:
                _undo_push_later()          # dragged with the gizmo: one undo step on release instead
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

    # 2) procedural base parameters (opt-in: by default a new part shows only Blender's move gizmo)
    s = obj.modpro
    if context.mode == 'OBJECT' and s.live and s.kind in BASE_HANDLES and getattr(ui, "part_handles", False):
        pts = _base_points(obj)
        if pts:
            lo, hi = _bounds(pts)
            for prop, key, mode in BASE_HANDLES[s.kind]:
                base_l, dir_l = _anchor(s.kind, key, lo, hi, s)
                base, d, k = _world(obj, base_l, dir_l)
                out.append(Spec(("BASE", s.kind, prop), base, d, k,
                                _make_getter(obj.name, prop, mode, k),
                                _make_setter(obj.name, s.kind, prop, mode, k),
                                axis_color(dir_l, context), size))
    return out[:MAX_HANDLES]


def over_handle(context, region, rv3d, co, px=14.0):
    """The handle under region point co (within px pixels of its arrow), or None: a click there drags the
    handle, it is not a click away from the step."""
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    try:
        sp = specs(context)
    except Exception:
        return None
    m = Vector(co)
    for x in sp:
        a = location_3d_to_region_2d(region, rv3d, x.base)
        b = location_3d_to_region_2d(region, rv3d, x.tip())
        if a is None or b is None:
            continue
        ab = b - a
        t = 0.0 if ab.length_squared < 1e-9 else max(0.0, min(1.0, (m - a).dot(ab) / ab.length_squared))
        if (a + ab * t - m).length <= px:
            return x
    return None


_drag = {"on": False, "label": "", "pos": None}
_readout = [None]


def _label(spec):
    names = {"amount": "Distance", "depth": "Depth", "hole_depth": "Depth", "pl_depth": "Depth",
             "size_x": "X", "size_y": "Y", "size_z": "Z", "radius": "Radius", "radius_top": "Top Radius",
             "height": "Height", "minor_radius": "Thickness"}
    prop = spec.key[2]
    try:
        v = spec.getter() / (spec.k or 1.0)
    except Exception:
        return ""
    for x in BASE_HANDLES.get(spec.key[1], ()) if spec.key[0] == "BASE" else ():
        if x[0] == prop and x[2] == HALF:
            v *= 2
    return f"{names.get(prop, prop)} {v:.3f}"


def _draw_readout():
    """The value next to the arrow while it is dragged."""
    if not _drag["on"] or _drag["pos"] is None:
        return
    import blf
    ctx = bpy.context
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    p = location_3d_to_region_2d(ctx.region, ctx.region_data, _drag["pos"]) if ctx.region_data else None
    if p is None:
        return
    blf.size(0, 14)
    blf.color(0, 1.0, 1.0, 1.0, 1.0)
    blf.position(0, p.x + 14, p.y + 6, 0)
    blf.draw(0, _drag["label"])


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
            return bool(specs(context)) or _drag["on"]      # mid-drag the arrow never vanishes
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
        modal = next((i for i, gz in enumerate(self.pool) if gz.is_modal), None)
        if modal is None and _drag["on"]:            # released (or cancelled): one undo step for the drag
            _drag["on"] = False
            _undo_push_later()
        sp = specs(context)
        if modal is not None and modal < len(getattr(self, "_last", [])) and \
                (modal >= len(sp) or sp[modal].key != self._last[modal].key):
            sp = self._last                           # mid-drag the arrow keeps its value, whatever else changes
        self._last = sp
        if modal is not None and modal < len(sp):
            _drag.update(on=True, label=_label(sp[modal]), pos=sp[modal].tip())
        keys = [x.key for x in sp]
        rebind = keys != self.keys and modal is None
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
    if _readout[0] is None:
        _readout[0] = bpy.types.SpaceView3D.draw_handler_add(_draw_readout, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    _timers_clear()
    if _readout[0] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_readout[0], 'WINDOW')
        except (ValueError, RuntimeError):
            pass
        _readout[0] = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
