"""Subdivision preview per object, like Maya's 1 / 2 / 3.

Alt+1 = cage (no preview) · Alt+2 = smooth preview + the cage wire on top · Alt+3 = smooth preview only.
Page Up / Page Down = preview level (of the selected parts that have the preview on).
(1 / 2 / 3 stay Blender's select modes and Mako's favourites, so the preview lives on Alt+1/2/3.)

The preview is a Subdivision modifier named "Mako SubD Preview" (viewport only, uses creases, never rendered or
exported unless you apply it). The cage is drawn as a wire over the smooth result, creased edges in orange (thicker
the harder the crease), and Blender's crease overlay is turned on.
"""

import bpy
import gpu
from bpy.props import EnumProperty, IntProperty
from gpu_extras.batch import batch_for_shader

MOD_NAME = "Mako SubD Preview"
KEY = "modpro_subd_preview"
MODES = [('CAGE', "Cage (1)", "No smooth preview"),
         ('BOTH', "Cage + Smooth (2)", "Smooth preview with the cage wire on top"),
         ('SMOOTH', "Smooth (3)", "Smooth preview only")]
MAX_CAGE_EDGES = 200_000


def preview_mod(obj, create=False):
    m = obj.modifiers.get(MOD_NAME)
    if m is None and create:
        m = obj.modifiers.new(MOD_NAME, 'SUBSURF')
        m.levels = 2
        m.render_levels = 0
        m.show_render = False
        m.show_on_cage = False
        m.show_in_editmode = True
        m.show_only_control_edges = True
        try:
            m.use_creases = True
            m.use_custom_normals = False
        except AttributeError:
            pass
        m.show_expanded = False
    return m


def set_mode(obj, mode, level=None):
    """Put one object in cage / both / smooth. Returns the modifier (or None in cage mode)."""
    if obj.type != 'MESH':
        return None
    if mode == 'CAGE':
        m = preview_mod(obj)
        if m is not None:
            obj.modifiers.remove(m)
        if KEY in obj:
            del obj[KEY]
        return None
    m = preview_mod(obj, create=True)
    m.show_viewport = True
    if level is not None:
        m.levels = max(0, min(6, level))
    obj[KEY] = mode
    return m


def mode_of(obj):
    return obj.get(KEY, 'CAGE') if preview_mod(obj) is not None else 'CAGE'


def change_level(obj, delta):
    m = preview_mod(obj)
    if m is None:
        return None
    m.levels = max(0, min(6, m.levels + delta))
    return m.levels


def _crease_layer(me):
    a = me.attributes.get("crease_edge")
    if a is None or a.domain != 'EDGE':
        return None
    return a


def cage_lines(obj):
    """World-space lines of the cage: (plain lines, [(crease, lines)])."""
    me = obj.data
    if len(me.edges) > MAX_CAGE_EDGES:
        return [], []
    mw = obj.matrix_world
    co = [mw @ v.co for v in me.vertices]
    cr = _crease_layer(me)
    plain = []
    creased = {}
    for i, e in enumerate(me.edges):
        a, b = e.vertices
        c = cr.data[i].value if cr is not None else 0.0
        if c > 0.01:
            creased.setdefault(round(c, 1), []).extend((co[a], co[b]))
        else:
            plain.extend((co[a], co[b]))
    return plain, sorted(creased.items())


_handle = [None]
_lines_cache = {}


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    if _lines_cache and any(u.is_updated_geometry or u.is_updated_transform for u in depsgraph.updates):
        _lines_cache.clear()


def cached_lines(o):
    k = (o.name, o.data.as_pointer(), len(o.data.edges))
    r = _lines_cache.get(k)
    if r is None:
        r = _lines_cache[k] = cage_lines(o)
    return r


def _draw():
    try:
        ctx = bpy.context
        vl = ctx.view_layer
        objs = [o for o in vl.objects if o.type == 'MESH' and o.get(KEY) == 'BOTH' and o.visible_get()
                and preview_mod(o) is not None]
        if not objs:
            return
        sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        rg = ctx.region
        sh.uniform_float("viewportSize", (rg.width, rg.height))
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('LESS_EQUAL')
        for o in objs:
            if o.mode == 'EDIT':
                continue                      # Blender draws the cage itself in Edit Mode
            plain, creased = cached_lines(o)
            if plain:
                sh.uniform_float("lineWidth", 1.2)
                sh.uniform_float("color", (0.05, 0.05, 0.06, 0.85))
                batch_for_shader(sh, 'LINES', {"pos": plain}).draw(sh)
            for c, lines in creased:
                sh.uniform_float("lineWidth", 1.5 + 2.5 * c)
                sh.uniform_float("color", (1.0, 0.55, 0.1, 0.95))
                batch_for_shader(sh, 'LINES', {"pos": lines}).draw(sh)
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')
    except (ReferenceError, AttributeError, ValueError, RuntimeError):
        pass


def _show_creases(context):
    scr = context.screen
    for area in (scr.areas if scr else []):
        if area.type == 'VIEW_3D':
            for sp in area.spaces:
                if sp.type == 'VIEW_3D':
                    try:
                        sp.overlay.show_edge_crease = True
                    except AttributeError:
                        pass


class MODPRO_OT_subd_preview(bpy.types.Operator):
    """Smooth preview like Maya: Alt+1 cage · Alt+2 cage + smooth · Alt+3 smooth (selected parts)"""
    bl_idname = "modpro.subd_preview"
    bl_label = "SubD Preview"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Display", items=MODES + [('TOGGLE', "Toggle", "Cage ↔ cage + smooth")],
                       default='TOGGLE')
    level: IntProperty(name="Level", default=0, min=0, max=6, description="0 = keep the current level (2 when new)")

    def _objs(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        if context.active_object and context.active_object.type == 'MESH' and context.active_object not in objs:
            objs.append(context.active_object)
        return objs

    def execute(self, context):
        objs = self._objs(context)
        if not objs:
            self.report({'WARNING'}, "Select a mesh")
            return {'CANCELLED'}
        mode = self.mode
        if mode == 'TOGGLE':
            mode = 'CAGE' if mode_of(objs[0]) != 'CAGE' else 'BOTH'
        for o in objs:
            set_mode(o, mode, self.level or None)
        if mode != 'CAGE':
            _show_creases(context)
        self.report({'INFO'}, f"SubD preview: {dict((k, n) for k, n, _d in MODES)[mode]} · {len(objs)} part(s)")
        return {'FINISHED'}


class MODPRO_OT_subd_level(bpy.types.Operator):
    """Preview level up / down (Page Up / Page Down) on the selected parts with the preview on"""
    bl_idname = "modpro.subd_level"
    bl_label = "SubD Preview Level"
    bl_options = {'REGISTER', 'UNDO'}

    delta: IntProperty(name="Step", default=1, min=-6, max=6)

    @classmethod
    def poll(cls, context):
        return any(preview_mod(o) is not None for o in context.selected_objects if o.type == 'MESH') or (
            context.active_object is not None and context.active_object.type == 'MESH'
            and preview_mod(context.active_object) is not None)

    def execute(self, context):
        objs = {o for o in context.selected_objects if o.type == 'MESH'}
        if context.active_object is not None and context.active_object.type == 'MESH':
            objs.add(context.active_object)
        lv = None
        for o in objs:
            r = change_level(o, self.delta)
            lv = r if r is not None else lv
        if lv is None:
            return {'CANCELLED'}
        self.report({'INFO'}, f"SubD preview level {lv}")
        return {'FINISHED'}


classes = (MODPRO_OT_subd_preview, MODPRO_OT_subd_level)
addon_keymaps = []


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _handle[0] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_VIEW')
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        for kmname in ("Object Mode", "Mesh"):
            km = kc.keymaps.new(name=kmname, space_type='EMPTY')
            for key, mode in (('ONE', 'CAGE'), ('TWO', 'BOTH'), ('THREE', 'SMOOTH')):
                kmi = km.keymap_items.new(MODPRO_OT_subd_preview.bl_idname, key, 'PRESS', alt=True)
                kmi.properties.mode = mode
                addon_keymaps.append((km, kmi))
            for key, d in (('PAGE_UP', 1), ('PAGE_DOWN', -1)):
                kmi = km.keymap_items.new(MODPRO_OT_subd_level.bl_idname, key, 'PRESS')
                kmi.properties.delta = d
                addon_keymaps.append((km, kmi))


def unregister():
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    addon_keymaps.clear()
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    _lines_cache.clear()
    if _handle[0] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle[0], 'WINDOW')
        _handle[0] = None
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
