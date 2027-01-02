# Mako Mesh — Smooth Preview (1 / 2 / 3) and automatic support loops
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Sub-D like Maya: Smooth Preview (1 / 2 / 3, Page Up / Page Down) and automatic support loops.

This is the ONE smooth-preview implementation and the only owner of its keys (Alt+1/2/3 or 1/2/3 in Maya mode,
Page Up / Page Down). subdpreview.py (the "SubD Preview" tile, cage wire + crease overlay) calls into it."""

import bpy
from .editcheck import guard_poll
from bpy.props import EnumProperty, FloatProperty, IntProperty

SMOOTH_NAME = "Smooth Preview"
LAST_TYPES = {'WEIGHTED_NORMAL', 'TRIANGULATE', 'NODES'}


def _targets(context):
    if context.mode == 'EDIT_MESH':
        return [o for o in context.objects_in_mode if o.type == 'MESH']
    return [o for o in context.selected_objects if o.type == 'MESH' and o.get("modpro_cutter") is None]


def smooth_mod(o, create=False):
    m = o.modifiers.get(SMOOTH_NAME)
    if m is None and create:
        m = o.modifiers.new(SMOOTH_NAME, 'SUBSURF')
        m.levels = 2
        m.render_levels = 2
        m.quality = 3
        m.use_limit_surface = True
        m.show_render = False             # a viewport preview (Maya's 3): apply it to keep it in renders/exports
        try:
            m.use_creases = True
        except AttributeError:
            pass
        # keep it before Weighted Normal / Triangulate, after mirror, bevel, booleans...
        idx = len(o.modifiers) - 1
        target = next((i for i, x in enumerate(o.modifiers) if x.type in LAST_TYPES and x != m and x.name != "Crease Hold"), None)
        if target is not None and target < idx:
            o.modifiers.move(idx, target)
    return m


PREVIEW_KEY = "modpro_subd_preview"       # 'BOTH' / 'SMOOTH' (read by subdpreview's overlay)


def preview_state(o):
    m = o.modifiers.get(SMOOTH_NAME)
    if m is None or not m.show_viewport:
        return '1'
    k = o.get(PREVIEW_KEY)
    if k in ('BOTH', 'SMOOTH'):
        return '2' if k == 'BOTH' else '3'
    return '2' if o.show_wire else '3'


def set_preview(o, mode):
    """1 = cage only (smooth off), 2 = cage + smooth, 3 = smooth only."""
    if mode == '1':
        m = smooth_mod(o)
        if m is not None:
            m.show_viewport = False
            m.show_render = False
        o.show_wire = False
        if PREVIEW_KEY in o:
            del o[PREVIEW_KEY]
        return
    m = smooth_mod(o, create=True)
    m.show_viewport = True
    m.show_render = False
    o[PREVIEW_KEY] = 'BOTH' if mode == '2' else 'SMOOTH'
    m.show_in_editmode = True
    m.show_only_control_edges = True
    if mode == '2':
        m.show_on_cage = False
        o.show_wire = True
    else:
        m.show_on_cage = True
        o.show_wire = False
    s = getattr(o, "modpro", None)
    if s is not None and s.kind != 'NONE' and s.live:
        if not s.smooth:
            s.smooth = True
    elif o.mode != 'EDIT' and o.data.polygons and not o.data.polygons[0].use_smooth:
        o.data.polygons.foreach_set("use_smooth", [True] * len(o.data.polygons))
        o.data.update()


class MODPRO_OT_smooth_preview(bpy.types.Operator):
    """Smooth subdivision preview: Cage, Cage + Smooth or Smooth"""
    bl_idname = "modpro.smooth_preview"
    bl_label = "Smooth Preview"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=[('1', "Cage", "1: the real (low) mesh, smooth preview off"),
                              ('2', "Cage + Smooth", "2: smooth surface with the cage edges on top"),
                              ('3', "Smooth", "3: only the smooth surface")])
    level: IntProperty(name="Level", default=0, min=-1, max=1, options={'SKIP_SAVE'},
                       description="+1/-1 changes the subdivision level (Page Up / Page Down)")

    @classmethod
    def description(cls, context, props):
        if props.level > 0:
            return "More smooth (Page Up): one more subdivision level"
        if props.level < 0:
            return "Less smooth (Page Down): one less subdivision level"
        return {'1': "1 · Cage: the real mesh, smooth preview off",
                '2': "2 · Cage + Smooth: smooth surface with the editable cage on top",
                '3': "3 · Smooth: only the smooth surface, in the viewport (renders and exports use the real mesh: apply the Subdivision to keep it)"}[props.mode]

    @classmethod
    def poll(cls, context):
        return bool(_targets(context))

    def execute(self, context):
        objs = _targets(context)
        if self.level:
            for o in objs:
                m = smooth_mod(o, create=True)
                if preview_state(o) == '1':
                    set_preview(o, '3')
                m.levels = max(1, min(6, m.levels + self.level))
                m.render_levels = m.levels
            self.report({'INFO'}, f"Smooth level {smooth_mod(objs[0]).levels}")
            return {'FINISHED'}
        for o in objs:
            set_preview(o, self.mode)
        return {'FINISHED'}


@guard_poll
class MODPRO_OT_support_loops(bpy.types.Operator):
    """Add holding edges next to the hard edges so a subdivision keeps the corners crisp (editable in the history)"""
    bl_idname = "modpro.support_loops"
    bl_label = "Support Loops"
    bl_options = {'REGISTER', 'UNDO'}

    width: FloatProperty(name="Distance", default=0.04, min=1e-6, subtype='DISTANCE', precision=4,
                         description="How close the holding edges are: closer = sharper corners")
    angle: FloatProperty(name="Angle", default=0.5235988, min=0.0175, max=3.1416, subtype='ANGLE',
                         description="Edges sharper than this get support loops (when nothing is selected)")
    mode: bpy.props.EnumProperty(name="Width", default='RELATIVE', items=[
        ('RELATIVE', "Relative", "A fraction of the edge length: the same look on big and small parts"),
        ('ABSOLUTE', "Absolute", "The same distance everywhere (Distance)")])
    fraction: FloatProperty(name="Fraction", default=0.1, min=0.001, max=0.5, subtype='FACTOR',
                            description="How far the loops sit, as a fraction of the edges they slide along")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def execute(self, context):
        from . import history
        o = context.active_object
        auto = True
        if context.mode == 'EDIT_MESH':
            import bmesh
            bm = bmesh.from_edit_mesh(o.data)
            auto = not any(e.select for e in bm.edges)
        mode = self.mode
        if self.properties.is_property_set("width") and not self.properties.is_property_set("mode"):
            mode = 'ABSOLUTE'           # a distance typed in (scripts, redo panel) means an absolute width
        st = history.add_step(context, 'SUPPORT', support_width=self.width, support_auto=auto,
                              support_angle=self.angle, support_mode=mode, support_frac=self.fraction)
        if st is None:
            self.report({'WARNING'}, "No hard edges found" if auto else "Select edges for the support loops")
            return {'CANCELLED'}
        if preview_state(o) == '1':
            set_preview(o, '3')
        return {'FINISHED'}


classes = (MODPRO_OT_smooth_preview, MODPRO_OT_support_loops)

KEYMAP_NAMES = ("Object Mode", "Mesh")
addon_keymaps = []


def add_keymaps(style='ALT'):
    """The only smooth-preview keys (subdpreview.py registers none): one item per key per keymap."""
    remove_keymaps()
    if style == 'OFF':
        return
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    for name in KEYMAP_NAMES:
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        for key, mode in (('ONE', '1'), ('TWO', '2'), ('THREE', '3')):
            kmi = km.keymap_items.new(MODPRO_OT_smooth_preview.bl_idname, key, 'PRESS', alt=style == 'ALT')
            kmi.properties.mode = mode
            addon_keymaps.append((km, kmi))
        for key, lv in (('PAGE_UP', 1), ('PAGE_DOWN', -1)):
            kmi = km.keymap_items.new(MODPRO_OT_smooth_preview.bl_idname, key, 'PRESS')
            kmi.properties.level = lv
            addon_keymaps.append((km, kmi))


def remove_keymaps():
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    addon_keymaps.clear()


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    remove_keymaps()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
