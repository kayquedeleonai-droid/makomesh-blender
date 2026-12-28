# Mako Mesh — Smart Menu (Shift+Q): a menu that follows what you have selected
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Smart Menu: one key (Shift+Q in Object and Edit Mode) opens a menu whose top three items follow what you have:

- a part with no bevel         -> Sharpen · Draw Cutter · Mirror X
- a part with a Sharpen bevel  -> Bevel Width · Sharpen Step · Clear Sharp
- two or more parts selected   -> Cut · Union · Slice (the others cut the active one)
- a cutter selected            -> Adjust Draw Cutter · Apply Cuts · Show/Hide Cuts
- a dense mesh (100k+ tris)    -> Auto Quads · Quad Cage · Clean to Quads
- Edit Mode, a chamfer / fillet strip selected -> To Fillet · Strip Width · Unchamfer
- Edit Mode, anything else     -> Variable Bevel · Vertex Bevel · Smart Inset

Under them, always the same sections in the same order (Cut, Finish, Strip, Retopo), so the hand learns where
things are. Modal tools start where the mouse is (INVOKE). Blender's Q (Quick Favorites) is left alone; the menu also
offers Quick Favorites at the bottom for anyone who moves it to Q.

suggestions(context) is plain Python (tests read it without drawing).
"""

import bpy

DENSE_TRIS = 100_000
KEY = ('Q', dict(shift=True))          # Q = Quick Favorites, Alt+Q = Transfer Mode, Ctrl+Q = Quit: Shift+Q is free
KEYMAPS = [("Object Mode", 'EMPTY'), ("Mesh", 'EMPTY')]

# (label, operator, icon, props)
ITEMS = {
    "sharpen": ("Sharpen", "modpro.sharpen", 'MOD_BEVEL', {}),
    "draw_cutter": ("Draw Cutter", "modpro.draw_cutter", 'GREASEPENCIL', {}),
    "repeat_cut": ("Repeat Cut", "modpro.draw_cutter_repeat", 'FILE_REFRESH', {}),
    "mirror_x": ("Mirror X", "modpro.mirror", 'MOD_MIRROR', {"axis": 'X'}),
    "bevel_width": ("Bevel Width", "modpro.bevel_width", 'DRIVER_DISTANCE', {}),
    "sharpen_step": ("Sharpen Step", "modpro.sharpen_step", 'MOD_BEVEL', {}),
    "clear_sharp": ("Clear Sharp", "modpro.sharpen_clear", 'X', {}),
    "cut": ("Cut", "modpro.smart_boolean", 'SELECT_SUBTRACT', {"operation": 'DIFFERENCE'}),
    "union": ("Union", "modpro.smart_boolean", 'SELECT_EXTEND', {"operation": 'UNION'}),
    "slice": ("Slice", "modpro.smart_boolean", 'SELECT_DIFFERENCE', {"operation": 'SLICE'}),
    "intersect": ("Intersect", "modpro.smart_boolean", 'SELECT_INTERSECT', {"operation": 'INTERSECT'}),
    "adjust_cutter": ("Adjust Draw Cutter", "modpro.draw_cutter_adjust", 'MODIFIER', {}),
    "apply_cuts": ("Apply Cuts", "modpro.apply_cutters", 'CHECKMARK', {}),
    "toggle_cuts": ("Show/Hide Cuts", "modpro.toggle_cutters", 'HIDE_OFF', {}),
    "cleanup": ("Boolean Cleanup", "modpro.boolean_cleanup", 'BRUSH_DATA', {}),
    "auto_quads": ("Auto Quads", "modpro.auto_quads", 'MOD_REMESH', {}),
    "quad_cage": ("Quad Cage", "modpro.quad_cage", 'MESH_GRID', {}),
    "clean_quads": ("Clean to Quads", "modpro.clean_to_quads", 'MESH_PLANE', {}),
    "to_fillet": ("To Fillet", "modpro.to_fillet", 'SPHERECURVE', {}),
    "to_chamfer": ("To Chamfer", "modpro.to_chamfer", 'LINCURVE', {}),
    "strip_width": ("Strip Width", "modpro.strip_width", 'DRIVER_DISTANCE', {}),
    "unchamfer": ("Unchamfer", "modpro.unchamfer", 'NOCURVE', {}),
    "variable_bevel": ("Variable Bevel", "modpro.variable_bevel", 'MOD_BEVEL', {}),
    "vertex_bevel": ("Vertex Bevel", "modpro.vertex_bevel", 'VERTEXSEL', {}),
    "smart_inset": ("Smart Inset", "modpro.smart_inset", 'FACESEL', {}),
}

SECTIONS = [
    ("Cut", ["draw_cutter", "repeat_cut", "cleanup", "toggle_cuts", "apply_cuts"]),
    ("Finish", ["sharpen", "bevel_width", "sharpen_step", "clear_sharp"]),
    ("Strip", ["to_fillet", "to_chamfer", "strip_width", "unchamfer"]),
    ("Retopo", ["quad_cage", "auto_quads", "clean_quads"]),
]


def _is_cutter(o):
    from .hs_tools import CUTTER_TAG
    return o is not None and o.get(CUTTER_TAG) is not None


def _tris(o):
    me = o.data
    try:
        return sum(len(p.vertices) - 2 for p in me.polygons) if len(me.polygons) < 400_000 else len(me.polygons) * 2
    except AttributeError:
        return 0


def _strip_selected(obj):
    """Is a chamfer / fillet strip selected (or one face / edge of one)? Read-only and cheap."""
    import bmesh
    from . import chamfer as CH
    bm = bmesh.from_edit_mesh(obj.data)
    faces = [f for f in bm.faces if f.select and len(f.verts) == 4]
    if len(faces) > 5000:
        return False
    try:
        if len(faces) >= 2:
            return CH._is_band(CH.strip_only(faces))
        seeds = faces
        if not seeds:
            e = next((e for e in bm.edges if e.select), None)
            if e is None:
                return False
            seeds = [f for f in e.link_faces if len(f.verts) == 4][:1]
        if not seeds:
            return False
        grown = CH.grow_strip(bm, seeds, rows=True)
        return len(grown) >= 2 and CH.even_band(grown) and CH._is_band(grown)
    except (CH.StripError, ValueError, ReferenceError):
        return False


def suggestions(context):
    """(state name, [item keys]) — the three items on top."""
    o = context.active_object
    if context.mode == 'EDIT_MESH' and o is not None and o.type == 'MESH':
        if _strip_selected(o):
            return "strip", ["to_fillet", "strip_width", "unchamfer"]
        return "edit", ["variable_bevel", "vertex_bevel", "smart_inset"]
    sel = [x for x in context.selected_objects if x.type == 'MESH']
    if o is not None and _is_cutter(o):
        return "cutter", ["adjust_cutter", "apply_cuts", "toggle_cuts"]
    if len(sel) >= 2 and o is not None and o.type == 'MESH':
        return "booleans", ["cut", "union", "slice"]
    if o is not None and o.type == 'MESH':
        if _tris(o) >= DENSE_TRIS:
            return "dense", ["auto_quads", "quad_cage", "clean_quads"]
        from .bevelwidth import part_bevel
        if part_bevel(o) is not None:
            return "bevelled", ["bevel_width", "sharpen_step", "clear_sharp"]
        return "plain", ["sharpen", "draw_cutter", "mirror_x"]
    return "empty", ["draw_cutter"]


def _item(layout, key, prefix=""):
    label, op, icon, props = ITEMS[key]
    try:
        b = layout.operator(op, text=prefix + label, icon=icon)
    except Exception:
        return
    for k, v in props.items():
        try:
            setattr(b, k, v)
        except (AttributeError, TypeError):
            pass


class MODPRO_MT_smart_menu(bpy.types.Menu):
    bl_idname = "MODPRO_MT_smart_menu"
    bl_label = "Mako Smart Menu"
    bl_description = "A menu whose first items follow what is selected; the rest stays in the same place"

    def draw(self, context):
        lay = self.layout
        lay.operator_context = 'INVOKE_DEFAULT'
        state, top = suggestions(context)
        for k in top:
            _item(lay, k)
        edit = context.mode == 'EDIT_MESH'
        for title, keys in SECTIONS:
            if edit and title in {"Cut", "Finish"}:
                keys = [k for k in keys if k in {"draw_cutter", "sharpen"}]
            if not edit and title == "Strip":
                continue
            keys = [k for k in keys if k not in top]
            if not keys:
                continue
            lay.separator()
            lay.label(text=title)
            for k in keys:
                _item(lay, k)
        lay.separator()
        lay.menu("SCREEN_MT_user_menu", text="Quick Favorites", icon='SOLO_ON')


class MODPRO_OT_smart_menu(bpy.types.Operator):
    """Open the Smart Menu: the first items follow the selection, the rest stays in place"""
    bl_idname = "modpro.smart_menu"
    bl_label = "Smart Menu"

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        bpy.ops.wm.call_menu(name=MODPRO_MT_smart_menu.bl_idname)
        return {'FINISHED'}


classes = (MODPRO_MT_smart_menu, MODPRO_OT_smart_menu)
_keymaps = []


def register():
    for c in classes:
        bpy.utils.register_class(c)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        for name, space in KEYMAPS:
            km = kc.keymaps.new(name=name, space_type=space)
            kmi = km.keymap_items.new("wm.call_menu", KEY[0], 'PRESS', **KEY[1])
            kmi.properties.name = MODPRO_MT_smart_menu.bl_idname
            _keymaps.append((km, kmi))


def unregister():
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _keymaps.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
