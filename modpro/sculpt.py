"""Sculpt rapido: pinceis em botoes, simetria, remesh e simplificar."""

import bpy
from bpy.props import StringProperty

# (nome do pincel no Blender, texto do botao, icone, dica)
BRUSHES = [
    ("Grab", "Grab", 'VIEW_PAN', "Pulls part of the shape"),
    ("Elastic Grab", "Soft Grab", 'HAND', "Pulls with soft falloff, great for silhouettes"),
    ("Smooth", "Smooth", 'MOD_SMOOTH', "Smooths the surface"),
    ("Inflate/Deflate", "Inflate", 'SPHERECURVE', "Inflates (Ctrl deflates)"),
    ("Flatten/Contrast", "Flatten", 'SNAP_FACE', "Flattens the area onto a plane"),
    ("Trim", "Trim Plane", 'SELECT_SUBTRACT', "Cuts the surface to a flat plane (hard-surface)"),
    ("Scrape Multiplane", "Crisp Edge", 'SHARPCURVE', "Makes crisp corners between two planes"),
    ("Crease Sharp", "Crease", 'EDGE_CREASE', "Scores a thin crease"),
    ("Clay Strips", "Clay", 'BRUSH_DATA', "Builds up volume in layers"),
    ("Draw Sharp", "Draw Sharp", 'LINCURVE', "Draws fine details"),
    ("Pinch/Magnify", "Pinch", 'PIVOT_MEDIAN', "Pinches the surface to sharpen corners"),
    ("Snake Hook", "Stretch", 'FORCE_CURVE', "Pulls long shapes out"),
]
LEGACY_TOOL = {  # Blender 4.2 (antes dos pinceis-asset)
    "Grab": "Grab", "Elastic Grab": "Elastic Deform", "Smooth": "Smooth", "Inflate/Deflate": "Inflate",
    "Flatten/Contrast": "Flatten", "Trim": "Flatten", "Scrape Multiplane": "Multi-plane Scrape",
    "Crease Sharp": "Crease", "Clay Strips": "Clay Strips", "Draw Sharp": "Draw Sharp",
    "Pinch/Magnify": "Pinch", "Snake Hook": "Snake Hook",
}


def paint_settings(context):
    ts = context.tool_settings
    sc = ts.sculpt
    ups = getattr(sc, "unified_paint_settings", None) or getattr(ts, "unified_paint_settings", None)
    return sc, ups


def _enter_sculpt(context):
    obj = context.active_object
    obj.modpro.live = False
    if context.mode != 'SCULPT':
        bpy.ops.object.mode_set(mode='SCULPT')


class MODPRO_OT_sculpt_mode(bpy.types.Operator):
    """Enter/leave Sculpt Mode (the part stops being procedural)"""
    bl_idname = "modpro.sculpt_mode"
    bl_label = "Sculpt Mode"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH'

    def execute(self, context):
        if context.mode == 'SCULPT':
            bpy.ops.object.mode_set(mode='OBJECT')
        else:
            _enter_sculpt(context)
        return {'FINISHED'}


class MODPRO_OT_sculpt_brush(bpy.types.Operator):
    """Pick the sculpt brush"""
    bl_idname = "modpro.sculpt_brush"
    bl_label = "Brush"
    bl_options = {'REGISTER', 'UNDO'}

    brush: StringProperty()

    @classmethod
    def description(cls, context, props):
        for b in BRUSHES:
            if b[0] == props.brush:
                return b[3]
        return ""

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH'

    def execute(self, context):
        _enter_sculpt(context)
        try:
            bpy.ops.brush.asset_activate(
                asset_library_type='ESSENTIALS',
                relative_asset_identifier=f"brushes/essentials_brushes-mesh_sculpt.blend/Brush/{self.brush}")
        except (AttributeError, RuntimeError, TypeError):
            try:
                bpy.ops.wm.tool_set_by_id(name="builtin_brush." + LEGACY_TOOL.get(self.brush, self.brush))
            except RuntimeError as e:
                self.report({'WARNING'}, f"Couldn't find the brush {self.brush}: {e}")
                return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_remesh(bpy.types.Operator):
    """Rebuild the mesh dense and even, ready for sculpting"""
    bl_idname = "modpro.remesh"
    bl_label = "Remesh"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH' and context.mode in {'OBJECT', 'SCULPT'}

    def execute(self, context):
        obj = context.active_object
        obj.modpro.live = False
        obj.data.remesh_voxel_size = context.window_manager.modpro_ui.remesh_size
        obj.data.use_remesh_fix_poles = True
        obj.data.use_remesh_preserve_volume = True
        n = len(obj.data.vertices)
        bpy.ops.object.voxel_remesh()
        self.report({'INFO'}, f"Remesh: {n} -> {len(obj.data.vertices)} vertices")
        return {'FINISHED'}


class MODPRO_OT_simplify(bpy.types.Operator):
    """Add a modifier that reduces polygons (adjust the ratio)"""
    bl_idname = "modpro.simplify"
    bl_label = "Simplify"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH'

    def execute(self, context):
        obj = context.active_object
        m = obj.modifiers.get("Simplify") or obj.modifiers.new("Simplify", 'DECIMATE')
        m.ratio = 0.3
        m.use_collapse_triangulate = False
        return {'FINISHED'}


classes = (MODPRO_OT_sculpt_mode, MODPRO_OT_sculpt_brush, MODPRO_OT_remesh, MODPRO_OT_simplify)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
