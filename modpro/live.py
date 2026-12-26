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
    obj.hide_select = True          # nao seleciona sem querer, mas continua recebendo snap
    _live_look(obj, scene, True)    # light tint; the wireframe only where it helps (not on a huge sculpt)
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


classes = (MODPRO_OT_make_live, MODPRO_OT_live_off, MODPRO_OT_live_wire, MODPRO_OT_stick_to_live,
           MODPRO_OT_place_on_live)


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


def unregister():
    del bpy.types.Scene.modpro_live_wire
    del bpy.types.Scene.modpro_live
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
