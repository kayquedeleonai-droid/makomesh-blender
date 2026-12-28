# Mako Mesh — Soft Selection
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Soft Selection like Maya (B, B + drag).

Mapped onto Blender's proportional editing so every move tool (G/R/S, gizmos, Live) uses it:
- Falloff mode: Surface (connected, distance along the mesh), Volume (straight distance), Global (straight
  distance, also the other objects in Edit Mode with you);
- Falloff curve presets (Smooth = Maya's default, Linear, Sharp, Dome, Root, Flat);
- Symmetry X (mirror editing: the soft move happens on both sides).

Keys (Edit Mode): B tap = soft selection on/off, hold B and drag = radius (a circle shows it, the vertices show the
falloff as a yellow → red gradient). Turn the B key off in the Soft Select settings to get Blender's box select back.
"""

import heapq
import math

import bmesh
import bpy
import gpu
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.kdtree import KDTree

MODES = [('SURFACE', "Surface", "Distance along the mesh (connected): the lip doesn't pull the other lip"),
         ('VOLUME', "Volume", "Straight distance in space, through gaps"),
         ('GLOBAL', "Global", "Straight distance, and the other objects in Edit Mode move too")]
CURVES = [('SMOOTH', "Smooth", "Smooth bell curve (default)"),
          ('LINEAR', "Linear", "A straight ramp"),
          ('SHARP', "Sharp", "A tight point"),
          ('SPHERE', "Dome", "Round, wide top"),
          ('ROOT', "Root", "Wide, soft edge"),
          ('INVERSE_SQUARE', "Inverse Square", "Strong near the selection"),
          ('CONSTANT', "Flat", "The whole radius moves the same")]
OVERLAY_MAX_VERTS = 60_000


def falloff(curve, d):
    """Weight (0..1) at normalized distance d (0 = on the selection, 1 = the radius), like Blender's
    proportional falloffs."""
    if d >= 1.0:
        return 0.0
    d = max(0.0, d)
    t = 1.0 - d
    if curve == 'SMOOTH':
        return 3 * t * t - 2 * t * t * t
    if curve == 'SPHERE':
        return math.sqrt(max(0.0, 2 * t - t * t))
    if curve == 'ROOT':
        return math.sqrt(t)
    if curve == 'SHARP':
        return t * t
    if curve == 'INVERSE_SQUARE':
        return t * (2.0 - t)
    if curve == 'CONSTANT':
        return 1.0
    return t                                   # LINEAR (and RANDOM: no stable preview)


def _mirror_seeds(bm, sel, mw):
    """The selected vertices plus their X mirror partners (by position), for symmetry."""
    kd = KDTree(len(bm.verts))
    for v in bm.verts:
        kd.insert(v.co, v.index)
    kd.balance()
    out = set(sel)
    tol = 1e-4 * max(1e-3, max((v.co.length for v in sel), default=1.0))
    for v in sel:
        co, idx, dist = kd.find(Vector((-v.co.x, v.co.y, v.co.z)))
        if idx is not None and dist <= max(tol, 1e-5):
            out.add(bm.verts[idx])
    return out


def soft_weights(bm, mw, size, mode='SURFACE', curve='SMOOTH', mirror=False):
    """{vertex index: weight} of the soft selection (selected = 1). World-space distances (object scale counts),
    Surface walks the edges (Dijkstra), Volume/Global measure straight."""
    bm.verts.ensure_lookup_table()
    sel = [v for v in bm.verts if v.select]
    if not sel:
        return {}
    if mirror:
        sel = list(_mirror_seeds(bm, sel, mw))
    w = {v.index: 1.0 for v in sel}
    if size <= 0:
        return w
    if mode == 'SURFACE':
        dist = {v.index: 0.0 for v in sel}
        heap = [(0.0, v.index) for v in sel]
        heapq.heapify(heap)
        wco = {}

        def W(v):
            c = wco.get(v.index)
            if c is None:
                c = wco[v.index] = mw @ v.co
            return c
        while heap:
            d, i = heapq.heappop(heap)
            if d > dist.get(i, 1e30) or d >= size:
                continue
            v = bm.verts[i]
            for e in v.link_edges:
                o = e.other_vert(v)
                nd = d + (W(o) - W(v)).length
                if nd < size and nd < dist.get(o.index, 1e30):
                    dist[o.index] = nd
                    heapq.heappush(heap, (nd, o.index))
        for i, d in dist.items():
            w[i] = max(w.get(i, 0.0), falloff(curve, d / size))
        return w
    kd = KDTree(len(sel))
    for k, v in enumerate(sel):
        kd.insert(mw @ v.co, k)
    kd.balance()
    for v in bm.verts:
        if v.index in w:
            continue
        _c, _i, d = kd.find(mw @ v.co)
        if d is not None and d < size:
            wt = falloff(curve, d / size)
            if wt > 0:
                w[v.index] = wt
    return w


def apply_settings(context, enabled=None, mode=None, curve=None, size=None, mirror=None):
    """Write the soft selection into Blender's proportional editing (and the Mako scene settings)."""
    sc = context.scene
    ts = sc.tool_settings
    if mode is not None and sc.modpro_soft_mode != mode:
        sc.modpro_soft_mode = mode
    if curve is not None and sc.modpro_soft_curve != curve:
        sc.modpro_soft_curve = curve
    if mirror is not None and sc.modpro_soft_mirror != mirror:
        sc.modpro_soft_mirror = mirror
    if enabled is not None:
        ts.use_proportional_edit = enabled
        ts.use_proportional_edit_objects = enabled and sc.modpro_soft_mode == 'GLOBAL' and context.mode == 'OBJECT'
    m = sc.modpro_soft_mode
    ts.use_proportional_connected = (m == 'SURFACE')
    ts.use_proportional_projected = False
    ts.proportional_edit_falloff = sc.modpro_soft_curve
    if size is not None:
        ts.proportional_size = max(1e-5, size)
        ts.proportional_distance = ts.proportional_size
    ob = context.edit_object or context.active_object
    if ob is not None and ob.type == 'MESH' and mirror is not None:
        ob.data.use_mirror_x = sc.modpro_soft_mirror
        try:
            ob.data.use_mirror_topology = False
        except AttributeError:
            pass
    return ts


def _upd(self, context):
    apply_settings(context)


def _mirror_upd(self, context):
    apply_settings(context, mirror=self.modpro_soft_mirror)


# ---------------------------------------------------------------------------
# Overlay: the falloff gradient on the vertices (yellow = 1 → red → none)
# ---------------------------------------------------------------------------

_cache = {"key": None, "pts": [], "cols": []}
_handle = [None]


def gradient(w):
    """Maya's colors: 1 = yellow, 0.5 = orange, ~0 = dark red."""
    return (1.0, 0.15 + 0.85 * w, 0.05 * w, 0.35 + 0.65 * w)


def overlay_data(context):
    ob = context.edit_object
    sc = context.scene
    ts = sc.tool_settings
    if ob is None or ob.type != 'MESH' or not ts.use_proportional_edit or not sc.modpro_soft_overlay:
        return [], []
    bm = bmesh.from_edit_mesh(ob.data)
    if len(bm.verts) > OVERLAY_MAX_VERTS:
        return [], []
    key = (ob.name, len(bm.verts), round(ts.proportional_size, 6), sc.modpro_soft_mode, sc.modpro_soft_curve,
           sc.modpro_soft_mirror, tuple(ob.matrix_world.col[3]),
           hash(tuple(v.index for v in bm.verts if v.select)), hash(tuple(round(c, 5) for v in bm.verts if v.select
                                                                        for c in v.co)))
    if _cache["key"] == key:
        return _cache["pts"], _cache["cols"]
    mw = ob.matrix_world
    w = soft_weights(bm, mw, ts.proportional_size, sc.modpro_soft_mode, sc.modpro_soft_curve, sc.modpro_soft_mirror)
    bm.verts.ensure_lookup_table()
    pts = [mw @ bm.verts[i].co for i in w]
    cols = [gradient(x) for x in w.values()]
    _cache.update(key=key, pts=pts, cols=cols)
    return pts, cols


def _draw_overlay():
    try:
        ctx = bpy.context
        if ctx.mode != 'EDIT_MESH':
            return
        pts, cols = overlay_data(ctx)
        if not pts:
            return
        sh = gpu.shader.from_builtin('SMOOTH_COLOR')
        gpu.state.blend_set('ALPHA')
        gpu.state.point_size_set(6.0 * ctx.preferences.system.ui_scale)
        gpu.state.depth_test_set('LESS_EQUAL')
        batch_for_shader(sh, 'POINTS', {"pos": pts, "color": cols}).draw(sh)
        gpu.state.depth_test_set('NONE')
        gpu.state.point_size_set(1.0)
        gpu.state.blend_set('NONE')
    except (ReferenceError, AttributeError, ValueError):
        pass


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class MODPRO_OT_soft_select(bpy.types.Operator):
    """Soft Selection: moves fade out around the selection. Surface / Volume / Global falloff, curve presets,
X symmetry. Every move tool uses it (Blender proportional editing)"""
    bl_idname = "modpro.soft_select"
    bl_label = "Soft Select"
    bl_options = {'REGISTER', 'UNDO'}

    enable: EnumProperty(name="Soft Selection", default='TOGGLE', items=[
        ('TOGGLE', "Toggle", ""), ('ON', "On", ""), ('OFF', "Off", ""), ('KEEP', "Keep", "")])
    mode: EnumProperty(name="Falloff Mode", items=MODES + [('KEEP', "Keep", "")], default='KEEP')
    curve: EnumProperty(name="Falloff Curve", items=CURVES + [('KEEP', "Keep", "")], default='KEEP')
    radius: FloatProperty(name="Radius", default=0.0, min=0.0, subtype='DISTANCE',
                          description="0 = keep the current radius")
    mirror: EnumProperty(name="Symmetry X", default='KEEP', items=[('KEEP', "Keep", ""), ('ON', "On", ""),
                                                                    ('OFF', "Off", "")])

    def execute(self, context):
        ts = context.scene.tool_settings
        en = {'TOGGLE': not ts.use_proportional_edit, 'ON': True, 'OFF': False, 'KEEP': None}[self.enable]
        apply_settings(context, enabled=en, mode=None if self.mode == 'KEEP' else self.mode,
                       curve=None if self.curve == 'KEEP' else self.curve,
                       size=self.radius if self.radius > 0 else None,
                       mirror=None if self.mirror == 'KEEP' else self.mirror == 'ON')
        sc = context.scene
        self.report({'INFO'}, ("Soft selection on · " if ts.use_proportional_edit else "Soft selection off · ") +
                    f"{sc.modpro_soft_mode.title()} · {sc.modpro_soft_curve.title()} · r {ts.proportional_size:.3g}")
        return {'FINISHED'}


def _draw_circle(op, context):
    c = op.center2d
    if c is None:
        return
    r = op.radius_px
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.line_width_set(2.0)
    n = 64
    pts = [(c.x + r * math.cos(2 * math.pi * k / n), c.y + r * math.sin(2 * math.pi * k / n)) for k in range(n + 1)]
    sh.uniform_float("color", (1.0, 0.78, 0.2, 0.95))
    batch_for_shader(sh, 'LINE_STRIP', {"pos": pts}).draw(sh)
    sh.uniform_float("color", (1.0, 0.78, 0.2, 0.25))
    inner = [(c.x + r * 0.5 * math.cos(2 * math.pi * k / n), c.y + r * 0.5 * math.sin(2 * math.pi * k / n))
             for k in range(n + 1)]
    batch_for_shader(sh, 'LINE_STRIP', {"pos": inner}).draw(sh)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')
    import blf
    blf.size(0, int(12 * context.preferences.system.ui_scale))
    blf.color(0, 1, 1, 1, 1)
    blf.position(0, c.x + r + 8, c.y, 0)
    blf.draw(0, f"Soft {context.scene.tool_settings.proportional_size:.3g}")


def radius_from_drag(start, dx):
    """New radius from a horizontal drag of dx pixels (exponential: same feel at any scale)."""
    return max(1e-5, start * math.exp(dx * 0.006))


class MODPRO_OT_soft_select_adjust(bpy.types.Operator):
    """B key: tap = soft selection on/off · hold B and drag = radius (circle + gradient on the vertices)"""
    bl_idname = "modpro.soft_select_adjust"
    bl_label = "Soft Select Radius"
    bl_options = {'REGISTER', 'UNDO'}

    radius: FloatProperty(name="Radius", default=0.0, min=0.0, subtype='DISTANCE')

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def execute(self, context):
        if self.radius > 0:
            apply_settings(context, enabled=True, size=self.radius)
        return {'FINISHED'}

    def _center(self, context):
        ob = context.edit_object or context.active_object
        if ob is None:
            return None, None
        if ob.mode == 'EDIT' and ob.type == 'MESH':
            bm = bmesh.from_edit_mesh(ob.data)
            sel = [v.co for v in bm.verts if v.select]
            if sel:
                return ob.matrix_world @ (sum(sel, Vector()) / len(sel)), ob
        return ob.matrix_world.translation.copy(), ob

    def _px(self, context):
        if self.center3d is None:
            return 60.0
        rv = context.region_data
        a = view3d_utils.location_3d_to_region_2d(context.region, rv, self.center3d)
        side = rv.view_rotation @ Vector((1, 0, 0))
        b = view3d_utils.location_3d_to_region_2d(context.region, rv,
                                                  self.center3d + side * context.scene.tool_settings.proportional_size)
        if a is None or b is None:
            return 60.0
        return max(4.0, (b - a).length)

    def invoke(self, context, event):
        if event.type == 'B' and not bkey_on(context.scene):
            return {'PASS_THROUGH'}                    # B left to Blender's box select
        ts = context.scene.tool_settings
        self.start = ts.proportional_size
        self.was_on = ts.use_proportional_edit
        self.x0 = event.mouse_x
        self.dragged = False
        self.key = event.type if event.type not in {'LEFTMOUSE', 'MIDDLEMOUSE'} else None
        self.center3d, _ob = self._center(context)
        self.center2d = (view3d_utils.location_3d_to_region_2d(context.region, context.region_data, self.center3d)
                         if self.center3d is not None else None)
        self.radius_px = self._px(context)
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_circle, (self, context), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Soft Select · drag: radius · release B / click: done · Esc / right "
                                          "click: cancel · tap B: on/off")
        return {'RUNNING_MODAL'}

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        context.workspace.status_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        ts = context.scene.tool_settings
        if event.type == 'MOUSEMOVE':
            dx = event.mouse_x - self.x0
            if abs(dx) > 3 or self.dragged:
                if not self.dragged:
                    apply_settings(context, enabled=True)
                self.dragged = True
                ts.proportional_size = radius_from_drag(self.start, dx)
                ts.proportional_distance = ts.proportional_size
                self.radius_px = self._px(context)
                context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            ts.proportional_size = self.start
            ts.use_proportional_edit = self.was_on
            self._end(context)
            return {'CANCELLED'}
        done = ((self.key and event.type == self.key and event.value == 'RELEASE')
                or (event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS'))
        if done:
            if not self.dragged:                       # a tap: Maya's B toggles soft selection
                apply_settings(context, enabled=not self.was_on)
            self.radius = ts.proportional_size
            self._end(context)
            return {'FINISHED'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'MIDDLEMOUSE'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_soft_select, MODPRO_OT_soft_select_adjust)
addon_keymaps = []


def bkey_on(scene):
    """B = soft selection: the scene's "B Key (Maya)" option (Use Maya-Style Keys turns it on)."""
    return bool(scene is not None and getattr(scene, "modpro_soft_bkey", False))


def sync_bkey(scene=None):
    """The B key item is active only when B soft selection is on, so Blender's box select keeps B otherwise
    (and Preferences > Keymap shows the real state)."""
    if scene is None:
        scene = getattr(bpy.context, "scene", None)
    on = bkey_on(scene)
    for _km, kmi in addon_keymaps:
        try:
            kmi.active = on
        except (ReferenceError, RuntimeError):
            pass


def _bkey_upd(self, context):
    sync_bkey(self)


@bpy.app.handlers.persistent
def _bkey_load_post(*_args):
    sync_bkey()


def register():
    for c in classes:
        bpy.utils.register_class(c)
    S = bpy.types.Scene
    S.modpro_soft_mode = EnumProperty(name="Falloff Mode", items=MODES, default='SURFACE', update=_upd)
    S.modpro_soft_curve = EnumProperty(name="Falloff Curve", items=CURVES, default='SMOOTH', update=_upd)
    S.modpro_soft_mirror = BoolProperty(name="Symmetry X", default=False, update=_mirror_upd)
    S.modpro_soft_overlay = BoolProperty(name="Falloff Colors", default=True,
                                         description="Show the soft selection falloff on the vertices")
    S.modpro_soft_bkey = BoolProperty(name="B Key (Maya)", default=False, update=_bkey_upd,
                                      description="B = soft selection in Edit Mode (off: Blender's box select)")
    _handle[0] = bpy.types.SpaceView3D.draw_handler_add(_draw_overlay, (), 'WINDOW', 'POST_VIEW')
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="Mesh", space_type='EMPTY')
        kmi = km.keymap_items.new(MODPRO_OT_soft_select_adjust.bl_idname, 'B', 'PRESS')
        kmi.active = False                    # off until B soft selection is turned on (scene option / Maya keys)
        addon_keymaps.append((km, kmi))
    sync_bkey()
    if _bkey_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_bkey_load_post)


def unregister():
    if _bkey_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_bkey_load_post)
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    addon_keymaps.clear()
    if _handle[0] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle[0], 'WINDOW')
        _handle[0] = None
    S = bpy.types.Scene
    for k in ("modpro_soft_bkey", "modpro_soft_overlay", "modpro_soft_mirror", "modpro_soft_curve",
              "modpro_soft_mode"):
        if hasattr(S, k):
            delattr(S, k)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
