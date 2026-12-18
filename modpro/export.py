"""Export ready: one click to GLB / FBX / STL / OBJ with the right settings for where the file goes.

Mako helpers (cutters, section planes, SDF parts, handles, references) are left out, modifiers are applied
in the file (the scene is not changed), and sizes stay real (1 Blender unit = 1 m).
"""
import os
import bpy
import bmesh
from bpy.props import EnumProperty, StringProperty, BoolProperty

PRESETS = [
    ('GLB', "GLB · Godot / Web", "glTF binary: Godot, three.js, web viewers, Sketchfab. Y up, meters"),
    ('FBX_UNITY', "FBX · Unity", "FBX for Unity: scale 1, -Z forward, Y up, transforms baked"),
    ('FBX_UNREAL', "FBX · Unreal", "FBX for Unreal: centimeters, X forward, Z up, smoothing groups"),
    ('STL', "STL · 3D Print", "STL in millimeters for slicers, with a printability check"),
    ('OBJ', "OBJ", "Wavefront OBJ with materials (.mtl), meters, Y up"),
]
EXT = {'GLB': ".glb", 'FBX_UNITY': ".fbx", 'FBX_UNREAL': ".fbx", 'STL': ".stl", 'OBJ': ".obj"}


def _enable(module):
    import addon_utils
    try:
        loaded, _state = addon_utils.check(module)
        if not loaded:
            addon_utils.enable(module, default_set=False)
    except Exception:
        pass


def is_helper(o):
    """Objects that only build the model: never exported."""
    if o.get("modpro_cutter") is not None or o.get("modpro_sdf_part") or o.get("modpro_section_plane"):
        return True
    if o.type == 'MESH' and o.display_type in {'WIRE', 'BOUNDS'}:
        return True
    if o.type == 'EMPTY' and (o.get("modpro_handle") or o.empty_display_type == 'IMAGE'):
        return True
    if o.type in {'MESH', 'CURVE', 'FONT', 'CURVES'} and not o.visible_camera:
        return True
    if o.hide_render:
        return True
    return False


def export_objects(context, selected_only=True):
    pool = context.selected_objects if selected_only and context.selected_objects else context.visible_objects
    kinds = {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META', 'CURVES'}
    out = [o for o in pool if o.type in kinds and not is_helper(o) and o.visible_get()]
    # welds / sweeps / SDF results are children of their parts: take them along
    if selected_only:
        have = set(out)
        for o in list(out):
            for ch in o.children_recursive:
                if ch not in have and ch.type in kinds and not is_helper(ch) and ch.visible_get():
                    out.append(ch)
                    have.add(ch)
    return out


def print_check(context, objs):
    """Open edges and non-manifold edges of the evaluated meshes (what the slicer gets)."""
    dg = context.evaluated_depsgraph_get()
    bad = []
    for o in objs:
        if o.type != 'MESH':
            continue
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        bm = bmesh.new()
        bm.from_mesh(me)
        n_open = sum(1 for e in bm.edges if not e.is_manifold)
        bm.free()
        ev.to_mesh_clear()
        if n_open:
            bad.append((o.name, n_open))
    return bad


def default_path(context, preset):
    blend = bpy.data.filepath
    base = os.path.splitext(os.path.basename(blend))[0] if blend else "model"
    act = context.active_object
    if act is not None and len(context.selected_objects) <= 1:
        base = act.name
    folder = os.path.join(os.path.dirname(blend), "export") if blend else os.path.expanduser("~")
    return os.path.join(folder, bpy.path.clean_name(base) + EXT[preset])


def run_export(context, preset, filepath, objs, stl_units='MM'):
    os.makedirs(os.path.dirname(os.path.abspath(filepath)) or ".", exist_ok=True)
    prev_sel = list(context.selected_objects)
    prev_act = context.view_layer.objects.active
    for o in prev_sel:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    if objs:
        context.view_layer.objects.active = objs[0]
    try:
        if preset == 'GLB':
            _enable("io_scene_gltf2")
            bpy.ops.export_scene.gltf(filepath=filepath, export_format='GLB', use_selection=True,
                                      export_apply=True, export_yup=True)
        elif preset in {'FBX_UNITY', 'FBX_UNREAL'}:
            _enable("io_scene_fbx")
            common = dict(filepath=filepath, use_selection=True, use_mesh_modifiers=True,
                          object_types={'MESH', 'EMPTY', 'ARMATURE', 'OTHER'}, add_leaf_bones=False,
                          path_mode='COPY', embed_textures=True)
            if preset == 'FBX_UNITY':
                bpy.ops.export_scene.fbx(apply_scale_options='FBX_SCALE_ALL', axis_forward='-Z', axis_up='Y',
                                         bake_space_transform=True, mesh_smooth_type='OFF', **common)
            else:
                bpy.ops.export_scene.fbx(apply_scale_options='FBX_SCALE_NONE', global_scale=1.0,
                                         apply_unit_scale=True, axis_forward='X', axis_up='Z',
                                         mesh_smooth_type='FACE', use_tspace=True, **common)
        elif preset == 'STL':
            scale = 1000.0 if stl_units == 'MM' else 1.0
            bpy.ops.wm.stl_export(filepath=filepath, export_selected_objects=True, apply_modifiers=True,
                                  global_scale=scale, ascii_format=False)
        elif preset == 'OBJ':
            bpy.ops.wm.obj_export(filepath=filepath, export_selected_objects=True, apply_modifiers=True,
                                  export_materials=True, forward_axis='NEGATIVE_Z', up_axis='Y')
    finally:
        for o in context.selected_objects:
            o.select_set(False)
        for o in prev_sel:
            if o.name in context.view_layer.objects:
                o.select_set(True)
        context.view_layer.objects.active = prev_act


class MODPRO_OT_export(bpy.types.Operator):
    """Export the selected parts (or everything visible) ready for a game engine, the web or a 3D printer.
Cutters and other Mako helpers are left out and modifiers are applied in the file only"""
    bl_idname = "modpro.export"
    bl_label = "Export Ready"
    bl_options = {'REGISTER'}

    preset: EnumProperty(name="For", items=PRESETS, default='GLB')
    filepath: StringProperty(subtype='FILE_PATH', options={'SKIP_SAVE'})
    selected_only: BoolProperty(name="Selected Only", default=True,
                                description="Only the selected parts (plus their welds, sweeps…). Off = everything visible")
    stl_units: EnumProperty(name="STL Units", items=[('MM', "Millimeters", "Slicers expect mm"),
                                                     ('M', "Meters", "")], default='MM')
    check_ext: BoolProperty(default=True, options={'HIDDEN'})
    filter_glob: StringProperty(default="*.glb;*.fbx;*.stl;*.obj", options={'HIDDEN'})

    @classmethod
    def description(cls, context, props):
        return next((d for k, _n, d in PRESETS if k == props.preset), cls.__doc__)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = default_path(context, self.preset)
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def draw(self, context):
        col = self.layout.column()
        col.prop(self, "preset")
        col.prop(self, "selected_only")
        if self.preset == 'STL':
            col.prop(self, "stl_units")

    def execute(self, context):
        path = bpy.path.abspath(self.filepath or default_path(context, self.preset))
        ext = EXT[self.preset]
        if not path.lower().endswith(ext):
            path = os.path.splitext(path)[0] + ext
        objs = export_objects(context, self.selected_only)
        if not objs:
            self.report({'WARNING'}, "Nothing to export (select parts, or turn off Selected Only)")
            return {'CANCELLED'}
        try:
            run_export(context, self.preset, path, objs, self.stl_units)
        except Exception as ex:          # exporter errors reach the user, not a traceback
            self.report({'ERROR'}, f"Export failed: {ex}")
            return {'CANCELLED'}
        size = os.path.getsize(path) / 1024 if os.path.exists(path) else 0
        msg = f"Exported {len(objs)} part{'s' if len(objs) != 1 else ''} → {os.path.basename(path)} ({size:.0f} KB)"
        if self.preset == 'STL':
            bad = print_check(context, objs)
            if bad:
                names = ", ".join(f"{n} ({c})" for n, c in bad[:3])
                self.report({'WARNING'}, msg + f" · not watertight: {names} open edges")
                return {'FINISHED'}
            msg += " · watertight ✓"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


classes = (MODPRO_OT_export,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
