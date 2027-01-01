# Mako Mesh — Make Live: turn a part into a magnetic surface
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Make Live: turn a part into a magnetic surface (like Maya's Make Live).

While a part is live:
- moving objects snaps them onto it by their origin, aligned to the normal;
- moving vertices in Edit Mode slides them over it;
- "Place on Live" stamps parts on it with a click;
- "Stick to Live" drops the selected parts onto it;
- Quad Draw draws retopology on it.
Turning it off restores your snapping settings.
"""

import json

import bpy
from bpy.props import EnumProperty, FloatProperty, PointerProperty
from bpy_extras.view3d_utils import region_2d_to_origin_3d, region_2d_to_vector_3d
from mathutils import Matrix, Vector

from .placement import _frame

SNAP_KEYS = ("use_snap", "snap_elements_base", "snap_elements_individual", "use_snap_align_rotation",
             "snap_target", "use_snap_self", "use_snap_backface_culling", "use_snap_translate",
             "use_snap_edit", "use_snap_nonedit", "use_snap_selectable", "use_snap_rotate", "use_snap_scale",
             "use_snap_peel_object", "snap_face_nearest_steps")


def live_object(context=None):
    sc = (context or bpy.context).scene
    o = getattr(sc, "modpro_live", None)
    if o is not None and o.name not in sc.objects:
        return None
    return o


# ---------------------------------------------------------------------------
# Surface queries (only on the live object)
# ---------------------------------------------------------------------------

def ray_live(context, origin_w, dir_w, live=None, backfaces=True):
    """Ray against the live object only. Returns (location, normal) in world space or None.
    backfaces=False: faces turned away from the ray are passed through (the inside of an open part, the far
    wall seen through a hole), like Maya's Quad Draw with "snap to back faces" off."""
    live = live or live_object(context)
    if live is None:
        return None
    dg = context.evaluated_depsgraph_get()
    ev = live.evaluated_get(dg)
    mw = live.matrix_world
    mwi = mw.inverted()
    o_l = mwi @ origin_w
    d_l = (mwi.to_3x3() @ dir_w).normalized()
    eps = 1e-5 * max(max(live.dimensions), 1e-3)
    for _ in range(16):
        ok, loc, nor, _i = ev.ray_cast(o_l, d_l)
        if not ok:
            return None
        if backfaces or nor.dot(d_l) <= 0.0:
            n_w = (mwi.to_3x3().transposed() @ nor).normalized()
            return mw @ loc, n_w
        o_l = loc + d_l * eps                    # a back face: look further along the ray
    return None


def closest_live(context, point_w, live=None):
    live = live or live_object(context)
    if live is None:
        return None
    dg = context.evaluated_depsgraph_get()
    ev = live.evaluated_get(dg)
    mw = live.matrix_world
    mwi = mw.inverted()
    ok, loc, nor, _i = ev.closest_point_on_mesh(mwi @ point_w)
    if not ok:
        return None
    return mw @ loc, (mwi.to_3x3().transposed() @ nor).normalized()


def mouse_ray(context, region, rv3d, x, y):
    o = region_2d_to_origin_3d(region, rv3d, (x, y))
    d = region_2d_to_vector_3d(region, rv3d, (x, y))
    return o, d


# ---------------------------------------------------------------------------
# Make Live
# ---------------------------------------------------------------------------

def _backup_snap(scene):
    ts = scene.tool_settings
    data = {}
    for k in SNAP_KEYS:
        if hasattr(ts, k):
            v = getattr(ts, k)
            data[k] = sorted(v) if isinstance(v, set) else v
    scene["modpro_snap_backup"] = json.dumps(data)


def _restore_snap(scene):
    raw = scene.get("modpro_snap_backup")
    if not raw:
        return
    ts = scene.tool_settings
    for k, v in json.loads(raw).items():
        try:
            setattr(ts, k, set(v) if isinstance(v, list) else v)
        except (TypeError, AttributeError, ValueError):
            pass
    del scene["modpro_snap_backup"]


WIRE_FACE_LIMIT = 150_000       # Auto: a denser part (a sculpt) doesn't get the wireframe, only the tint
LIVE_TINT = (0.62, 0.86, 1.0, 1.0)  # a light blue tint (seen in Object colour shading)
WIRE_MODES = [('AUTO', "Auto", "Wireframe on light parts only (not on dense sculpts)"),
              ('ON', "On", "Always show the wireframe on the live part"),
              ('OFF', "Off", "Never show the wireframe, only the tint")]


def wire_wanted(obj, mode='AUTO'):
    """Should the live part show its wireframe? Auto: only when it is light enough to stay readable/fast."""
    if mode == 'ON':
        return True
    if mode == 'OFF':
        return False
    try:
        return len(obj.data.polygons) <= WIRE_FACE_LIMIT
    except AttributeError:
        return False


def _live_look(obj, scene, on):
    """Turns the live look on (tint, wireframe as wanted) or gives the part its own look back."""
    if on:
        if "modpro_live_look" not in obj:
            obj["modpro_live_look"] = json.dumps({"wire": bool(obj.show_wire), "color": list(obj.color)})
        obj.show_wire = wire_wanted(obj, getattr(scene, "modpro_live_wire", 'AUTO'))
        obj.color = LIVE_TINT
        return
    raw = obj.get("modpro_live_look")
    if raw:
        try:
            d = json.loads(raw)
            obj.show_wire = bool(d.get("wire", False))
            obj.color = d.get("color", (1, 1, 1, 1))
        except (ValueError, TypeError):
            obj.show_wire = False
        del obj["modpro_live_look"]
    else:
        obj.show_wire = False


def set_wire_mode(context, mode):
    """Live wireframe Auto / On / Off; the live part follows at once."""
    scene = context.scene
    try:
        scene.modpro_live_wire = mode
    except (AttributeError, TypeError):
        return
    live = live_object(context)
    if live is not None:
        live.show_wire = wire_wanted(live, mode)


def set_live(context, obj):
    scene = context.scene
    old = live_object(context)
    if old is not None:
        old.hide_select = False
        _live_look(old, scene, False)
        old.show_in_front = False
    if obj is None:
        scene.modpro_live = None
        _restore_snap(scene)
        return
    if old is None:
        _backup_snap(scene)
    scene.modpro_live = obj
    obj.hide_select = True          # can't be selected by accident, still receives snapping
    _live_look(obj, scene, True)    # light tint; the wireframe only where it helps (not on a huge sculpt)
    obj.select_set(False)
    ts = scene.tool_settings
    ts.use_snap = True
    ts.snap_elements_base = {'FACE'}
    ts.snap_elements_individual = {'FACE_PROJECT'}   # "Project individual elements" onto the live part
    ts.use_snap_align_rotation = True
    ts.snap_target = 'CENTER'       # objects snap by their origin
    ts.use_snap_self = False
    ts.use_snap_backface_culling = True
    for k, v in (("use_snap_translate", True), ("use_snap_edit", True), ("use_snap_nonedit", True),
                 ("use_snap_selectable", False)):      # the live part is unselectable but must still be a target
        try:
            setattr(ts, k, v)
        except (AttributeError, TypeError):
            pass
    live_all_reset()


class MODPRO_OT_make_live(bpy.types.Operator):
    """Make the active part a live surface: things you create or move stick to it (toggle)"""
    bl_idname = "modpro.make_live"
    bl_label = "Make Live"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        obj = context.active_object
        live = live_object(context)
        if live is not None and (obj is None or obj == live or obj.type != 'MESH'):
            set_live(context, None)
            self.report({'INFO'}, "Live surface off")
            return {'FINISHED'}
        if obj is None or obj.type != 'MESH':
            self.report({'WARNING'}, "Select a mesh to make live")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            # the part being edited can't be the surface its own vertices stick to: explain, stay in Edit Mode
            self.report({'WARNING'}, "Make Live picks the surface other parts stick to: Tab to Object Mode and "
                                     "select that part (the mesh you are editing can't stick to itself)")
            return {'CANCELLED'}
        set_live(context, obj)
        self.report({'INFO'}, f"{obj.name} is live: moved parts and vertices now stick to it")
        return {'FINISHED'}


class MODPRO_OT_live_wire(bpy.types.Operator):
    """Live part wireframe: Auto (not on dense sculpts) → On → Off"""
    bl_idname = "modpro.live_wire"
    bl_label = "Live Wireframe"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Wireframe", items=WIRE_MODES + [('CYCLE', "Next", "")], default='CYCLE')

    def execute(self, context):
        cur = getattr(context.scene, "modpro_live_wire", 'AUTO')
        order = [m[0] for m in WIRE_MODES]
        mode = order[(order.index(cur) + 1) % len(order)] if self.mode == 'CYCLE' else self.mode
        set_wire_mode(context, mode)
        self.report({'INFO'}, f"Live wireframe: {mode.title()}")
        return {'FINISHED'}


class MODPRO_OT_live_off(bpy.types.Operator):
    """Turn the live surface off and restore your snapping"""
    bl_idname = "modpro.live_off"
    bl_label = "Live Off"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        set_live(context, None)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Live for every tool (Maya: anything that moves vertices keeps them on the live surface)
# ---------------------------------------------------------------------------
# Snapping (Face Project) covers G with the mouse. Rotate, scale, extrude, slide, smooth and proportional
# (soft selection) moves are not projected by Blender, so after any edit that moved vertices we pull the vertices
# that moved (and new ones) onto the closest point of the live surface. Selection-only changes move nothing and are
# left alone; undo/redo only refresh the reference positions.

_coords = {}            # object name -> list of local vertex positions after the last sync
_flags = {"pending": False, "resync": False}
PERSISTENT_MODALS = {"MODPRO_OT_hud_modal", "MODPRO_OT_panel_modal"}
LIVE_ALL_MAX_VERTS = 400_000
MOVE_EPS = 1e-7


def live_all_reset():
    _coords.clear()


def _live_all_on(scene):
    return getattr(scene, "modpro_live_all", False) and getattr(scene, "modpro_live", None) is not None


def _edit_objects(context, live):
    objs = getattr(context, "objects_in_mode", None) or ([context.edit_object] if context.edit_object else [])
    return [o for o in objs if o is not None and o.type == 'MESH' and o != live and o.mode == 'EDIT']


def _surface(context, live):
    """(bvh in the live part's local space, matrix_world) of what you see of the live part."""
    from mathutils.bvhtree import BVHTree
    dg = context.evaluated_depsgraph_get()
    ev = live.evaluated_get(dg)
    return BVHTree.FromObject(ev, dg), live.matrix_world.copy()


def project_points(context, points_w, live=None, offset=0.0, surf=None):
    """Closest point on the live surface for each world point (None where there is no surface)."""
    live = live or live_object(context)
    if live is None:
        return [None] * len(points_w)
    bvh, mw = surf or _surface(context, live)
    mwi = mw.inverted()
    nm = mwi.to_3x3().transposed()
    out = []
    for p in points_w:
        loc, nor, _i, _d = bvh.find_nearest(mwi @ p)
        if loc is None:
            out.append(None)
            continue
        w = mw @ loc
        if offset:
            w = w + (nm @ nor).normalized() * offset
        out.append(w)
    return out


def stick_verts(context, obj, bm, verts, live=None, surf=None):
    """Put these vertices of obj (Edit Mode bmesh) on the live surface. Returns how many moved."""
    live = live or live_object(context)
    if live is None or not verts:
        return 0
    mw = obj.matrix_world
    mwi = mw.inverted()
    off = getattr(context.scene, "modpro_live_offset", 0.0)
    hits = project_points(context, [mw @ v.co for v in verts], live, off, surf)
    n = 0
    for v, h in zip(verts, hits):
        if h is not None:
            v.co = mwi @ h
            n += 1
    return n


def sync_live(context, project=True):
    """Compare every edit object with its last known positions: vertices that moved (or are new) go onto the live
    surface. project=False only stores the positions (after undo, on entering Edit Mode). Returns how many stuck."""
    import bmesh
    live = live_object(context)
    if live is None:
        _coords.clear()
        return 0
    surf = None
    total = 0
    seen = set()
    for obj in _edit_objects(context, live):
        seen.add(obj.name)
        bm = bmesh.from_edit_mesh(obj.data)
        if len(bm.verts) > LIVE_ALL_MAX_VERTS:
            continue
        bm.verts.ensure_lookup_table()
        old = _coords.get(obj.name)
        if old is None and len(obj.data.vertices):
            # first look since Edit Mode began: the object-mode mesh still holds the positions from then
            old = [tuple(v.co) for v in obj.data.vertices]
        moved = []
        if project and old is not None and len(bm.verts) >= len(old):
            for i, v in enumerate(bm.verts):
                if i >= len(old):
                    moved.append(v)                     # new vertices (extrude, duplicate, cuts)
                else:
                    o = old[i]
                    c = v.co
                    if abs(c.x - o[0]) > MOVE_EPS or abs(c.y - o[1]) > MOVE_EPS or abs(c.z - o[2]) > MOVE_EPS:
                        moved.append(v)
        if moved:
            if surf is None:
                surf = _surface(context, live)
            total += stick_verts(context, obj, bm, moved, live, surf)
            bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=False)
        _coords[obj.name] = [tuple(v.co) for v in bm.verts]
    for k in list(_coords):
        if k not in seen:
            del _coords[k]
    return total


def _busy(context):
    wm = context.window_manager
    for win in getattr(wm, "windows", []):
        for op in getattr(win, "modal_operators", []):
            if op.bl_idname not in PERSISTENT_MODALS:
                return True
    return False


def _tick():
    ctx = bpy.context
    try:
        if _busy(ctx):
            return 0.12                             # still dragging: look again when the tool is done
    except (AttributeError, ReferenceError):
        pass
    _flags["pending"] = False
    try:
        if ctx.mode != 'EDIT_MESH' or not _live_all_on(ctx.scene):
            _coords.clear()
            return None
        resync = _flags["resync"]
        _flags["resync"] = False
        n = sync_live(ctx, project=not resync)
        if n:
            try:
                bpy.ops.ed.undo_push(message="Live: stick to surface")
            except RuntimeError:
                pass
    except (ReferenceError, RuntimeError, AttributeError):
        pass
    return None


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    if not _live_all_on(scene):
        return
    if not any(u.is_updated_geometry for u in depsgraph.updates):
        return
    if not _flags["pending"]:
        _flags["pending"] = True
        bpy.app.timers.register(_tick, first_interval=0.05)


@bpy.app.handlers.persistent
def _on_undo(scene, *_a):
    _flags["resync"] = True                         # undo/redo: take the positions as they are


class MODPRO_OT_live_all_tools(bpy.types.Operator):
    """Live for every tool: rotate, scale, extrude, slide and soft-selection moves keep the vertices on the live
surface (toggle)"""
    bl_idname = "modpro.live_all_tools"
    bl_label = "Live for All Tools"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        sc = context.scene
        sc.modpro_live_all = not sc.modpro_live_all
        live_all_reset()
        self.report({'INFO'}, "Live for all tools: " + ("on" if sc.modpro_live_all else "off (G snapping only)"))
        return {'FINISHED'}


class MODPRO_OT_live_stick_selection(bpy.types.Operator):
    """Put the selected vertices on the live surface now (closest point, like a Shrinkwrap on the selection)"""
    bl_idname = "modpro.live_stick_selection"
    bl_label = "Stick Selection to Live"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return live_object(context) is not None and context.mode == 'EDIT_MESH'

    def execute(self, context):
        import bmesh
        live = live_object(context)
        n = 0
        for obj in _edit_objects(context, live):
            bm = bmesh.from_edit_mesh(obj.data)
            n += stick_verts(context, obj, bm, [v for v in bm.verts if v.select], live)
            bmesh.update_edit_mesh(obj.data)
        sync_live(context, project=False)
        self.report({'INFO'}, f"{n} vertices on {live.name}")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Place / stick
# ---------------------------------------------------------------------------

def place_at(context, kind, loc, normal, size, view_x=None):
    """Create a procedural part standing on the surface point (base on the surface)."""
    from .operators import create_primitive
    x_hint = view_x if view_x is not None else Vector((1, 0, 0))
    m = _frame(normal, x_hint).to_4x4()
    m.translation = loc
    return create_primitive(context, kind, m, size, size, 1.0)


def stick(obj, loc, normal, keep_spin=True):
    """Move an object so its origin sits on the surface, Z along the normal."""
    mw = obj.matrix_world
    _l, rot, sc = mw.decompose()
    x_hint = rot.to_matrix() @ Vector((1, 0, 0)) if keep_spin else Vector((1, 0, 0))
    r = _frame(normal, x_hint)
    obj.matrix_world = Matrix.Translation(loc) @ r.to_4x4() @ Matrix.Diagonal(sc).to_4x4()


class MODPRO_OT_stick_to_live(bpy.types.Operator):
    """Drop the selected parts onto the live surface (closest point, standing on the normal)"""
    bl_idname = "modpro.stick_to_live"
    bl_label = "Stick to Live"
    bl_options = {'REGISTER', 'UNDO'}

    align: bpy.props.BoolProperty(name="Align to Normal", default=True)

    @classmethod
    def poll(cls, context):
        return live_object(context) is not None and context.mode == 'OBJECT'

    def execute(self, context):
        live = live_object(context)
        n = 0
        for o in context.selected_objects:
            if o == live:
                continue
            hit = closest_live(context, o.matrix_world.translation)
            if hit is None:
                continue
            loc, nor = hit
            if self.align:
                stick(o, loc, nor)
            else:
                o.matrix_world.translation = loc
            n += 1
        self.report({'INFO'}, f"{n} part(s) placed on {live.name}")
        return {'FINISHED'}


KINDS = [('CUBE', "Cube", ""), ('CYLINDER', "Cylinder", ""), ('SPHERE', "Sphere", ""), ('TORUS', "Torus", ""),
         ('BOLT', "Bolt", ""), ('NUT', "Nut", ""), ('RIVET', "Rivet", ""), ('VENT', "Vent", ""),
         ('SLOT', "Slot", ""), ('SPRING', "Spring", "")]


class MODPRO_OT_place_on_live(bpy.types.Operator):
    """Click on the live surface to stamp parts on it (right-click or Esc to stop)"""
    bl_idname = "modpro.place_on_live"
    bl_label = "Place on Live"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Part", items=KINDS, default='RIVET')
    size: FloatProperty(name="Size", default=0.0, min=0.0, subtype='DISTANCE',
                        description="0 = automatic (relative to the live part)")

    @classmethod
    def poll(cls, context):
        return live_object(context) is not None and context.area and context.area.type == 'VIEW_3D'

    def _size(self, context):
        if self.size > 0:
            return self.size
        live = live_object(context)
        return max(max(live.dimensions), 1e-3) * 0.12 * context.window_manager.modpro_ui.live_scale

    def invoke(self, context, event):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.region = context.region
        self.rv3d = context.region_data
        self.placed = 0
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Place on Live: click to place  |  Right-click / Esc: done")
        return {'RUNNING_MODAL'}

    def _end(self, context):
        context.window.cursor_modal_restore()
        context.workspace.status_text_set(None)

    def modal(self, context, event):
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._end(context)
            return {'FINISHED'} if self.placed else {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            x, y = event.mouse_x - self.region.x, event.mouse_y - self.region.y
            o, d = mouse_ray(context, self.region, self.rv3d, x, y)
            hit = ray_live(context, o, d)
            if hit is not None:
                view_x = self.rv3d.view_rotation @ Vector((1, 0, 0))
                place_at(context, self.kind, hit[0], hit[1], self._size(context), view_x)
                self.placed += 1
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}


classes = (MODPRO_OT_make_live, MODPRO_OT_live_off, MODPRO_OT_live_wire, MODPRO_OT_stick_to_live,
           MODPRO_OT_place_on_live, MODPRO_OT_live_all_tools, MODPRO_OT_live_stick_selection)


def _wire_update(self, context):
    live = live_object(context)
    if live is not None:
        live.show_wire = wire_wanted(live, self.modpro_live_wire)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.modpro_live = PointerProperty(type=bpy.types.Object)
    bpy.types.Scene.modpro_live_wire = EnumProperty(name="Live Wireframe", items=WIRE_MODES, default='AUTO',
                                                    update=_wire_update,
                                                    description="Wireframe on the live part (Auto: not on dense sculpts)")
    bpy.types.Scene.modpro_live_all = bpy.props.BoolProperty(
        name="Live for All Tools", default=False,
        description="Retopology aid: while a Make Live surface is set, rotate, scale, extrude, slide and "
                    "soft-selection moves keep the vertices on that surface. Off by default so hard-surface "
                    "extrudes and cuts are never pulled onto the live surface")
    bpy.types.Scene.modpro_live_offset = FloatProperty(
        name="Live Offset", default=0.0, subtype='DISTANCE',
        description="Keep the vertices this far above the live surface (along its normal)")
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    for hl in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post, bpy.app.handlers.load_post):
        if _on_undo not in hl:
            hl.append(_on_undo)


def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    for hl in (bpy.app.handlers.undo_post, bpy.app.handlers.redo_post, bpy.app.handlers.load_post):
        if _on_undo in hl:
            hl.remove(_on_undo)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _flags["pending"] = False
    _coords.clear()
    del bpy.types.Scene.modpro_live_offset
    del bpy.types.Scene.modpro_live_all
    del bpy.types.Scene.modpro_live_wire
    del bpy.types.Scene.modpro_live
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
