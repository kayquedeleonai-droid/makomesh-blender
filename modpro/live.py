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
             "snap_target", "use_snap_self", "use_snap_backface_culling", "use_snap_translate")


def live_object(context=None):
    sc = (context or bpy.context).scene
    o = getattr(sc, "modpro_live", None)
    if o is not None and o.name not in sc.objects:
        return None
    return o


# ---------------------------------------------------------------------------
# Surface queries (only on the live object)
# ---------------------------------------------------------------------------

def ray_live(context, origin_w, dir_w, live=None):
    """Ray against the live object only. Returns (location, normal) in world space or None."""
    live = live or live_object(context)
    if live is None:
        return None
    dg = context.evaluated_depsgraph_get()
    ev = live.evaluated_get(dg)
    mw = live.matrix_world
    mwi = mw.inverted()
    o_l = mwi @ origin_w
    d_l = (mwi.to_3x3() @ dir_w).normalized()
    ok, loc, nor, _i = ev.ray_cast(o_l, d_l)
    if not ok:
        return None
    n_w = (mwi.to_3x3().transposed() @ nor).normalized()
    return mw @ loc, n_w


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


def set_live(context, obj):
    scene = context.scene
    old = live_object(context)
    if old is not None:
        old.hide_select = False
        old.show_wire = False
        old.show_in_front = False
    if obj is None:
        scene.modpro_live = None
        _restore_snap(scene)
        return
    if old is None:
        _backup_snap(scene)
    scene.modpro_live = obj
    obj.hide_select = True          # nao seleciona sem querer, mas continua recebendo snap
    obj.show_wire = True
    obj.select_set(False)
    ts = scene.tool_settings
    ts.use_snap = True
    ts.snap_elements_base = {'FACE'}
    ts.snap_elements_individual = {'FACE_PROJECT'}
    ts.use_snap_align_rotation = True
    ts.snap_target = 'CENTER'       # objetos grudam pela origem
    ts.use_snap_self = False
    ts.use_snap_backface_culling = True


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
            bpy.ops.object.mode_set(mode='OBJECT')
        set_live(context, obj)
        self.report({'INFO'}, f"{obj.name} is live: moved parts and vertices now stick to it")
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
    """Click on the live surface to stamp parts on it (right click or Esc to stop)"""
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
        context.workspace.status_text_set("Place on Live: click to place  |  Right click / Esc: done")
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


classes = (MODPRO_OT_make_live, MODPRO_OT_live_off, MODPRO_OT_stick_to_live, MODPRO_OT_place_on_live)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.modpro_live = PointerProperty(type=bpy.types.Object)


def unregister():
    del bpy.types.Scene.modpro_live
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
