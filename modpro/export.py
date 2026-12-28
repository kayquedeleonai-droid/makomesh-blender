# Mako Mesh — Export Ready: one-click GLB / FBX / STL / OBJ with the right settings
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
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
    ('USD_CAGE', "USD Cage (film)", "USD of the subdivision cage for a film pipeline: no modifiers applied (except the "
                                    "ones you keep), Catmull-Clark scheme, edge and vertex creases preserved"),
    ('ABC_CAGE', "Alembic Cage", "Alembic of the subdivision cage (OSubD schema): no modifiers applied (except the ones "
                                 "you keep), creases preserved"),
]
EXT = {'GLB': ".glb", 'FBX_UNITY': ".fbx", 'FBX_UNREAL': ".fbx", 'STL': ".stl", 'OBJ': ".obj",
       'USD_CAGE': ".usdc", 'ABC_CAGE': ".abc"}
CAGE_PRESETS = {'USD_CAGE', 'ABC_CAGE'}
KEEP_ITEMS = [('MIRROR', "Mirror", "Keep symmetry modifiers (the cage gets both halves)"),
              ('BOOLEAN', "Cuts", "Keep boolean cuts and Mako seam cuts (applied into the cage)"),
              ('ARRAY', "Arrays", "Keep array modifiers"),
              ('SOLIDIFY', "Solidify", "Keep solidify (shell thickness)"),
              ('OTHER', "Other", "Keep every other modifier except subdivision, bevel and weighted normals")]
_ALWAYS_OFF = {'SUBSURF', 'MULTIRES', 'BEVEL', 'WEIGHTED_NORMAL', 'TRIANGULATE'}


def _cage_keep(m, keep):
    t = m.type
    if t in _ALWAYS_OFF:
        return False
    if t == 'MIRROR':
        return 'MIRROR' in keep
    if t == 'BOOLEAN' or (t == 'NODES' and m.name.startswith(("Cut ", "Seam "))):
        return 'BOOLEAN' in keep
    if t == 'ARRAY':
        return 'ARRAY' in keep
    if t == 'SOLIDIFY':
        return 'SOLIDIFY' in keep
    return 'OTHER' in keep


def cage_mods_off(objs, keep, preset):
    """Switch off the modifiers the cage must not have; returns what to restore. For USD the last Subdivision stays
    on (not applied: the exporter turns it into the Catmull-Clark scheme); for Alembic it is skipped by the
    exporter (OSubD schema, not applied)."""
    saved = []
    for o in objs:
        mods = list(getattr(o, "modifiers", []))
        last_sub = next((m for m in reversed(mods) if m.type == 'SUBSURF'), None)
        kept = [m for m in mods if _cage_keep(m, keep)]
        # the subdivision is exported as a scheme only when it is the last modifier that runs: if a kept modifier
        # comes after it, it goes off and a temporary one is added at the end (run_export)
        if last_sub is not None and kept and mods.index(kept[-1]) > mods.index(last_sub):
            last_sub = None
        if last_sub is None and any(m.type == 'SUBSURF' for m in mods):
            o["_mako_cage_needs_sub"] = True
        for m in mods:
            on = m in kept or m is last_sub
            saved.append((o.name, m.name, m.show_viewport, m.show_render))
            if not on:
                m.show_viewport = False
                m.show_render = False
    return saved


def cage_mods_restore(saved):
    for oname, mname, v, r in saved:
        o = bpy.data.objects.get(oname)
        m = o.modifiers.get(mname) if o is not None else None
        if m is not None:
            m.show_viewport, m.show_render = v, r


def _no_subsurf_needed(objs):
    out = []
    for o in objs:
        if o.type != 'MESH':
            continue
        if o.pop("_mako_cage_needs_sub", None) or not any(m.type == 'SUBSURF' for m in o.modifiers):
            out.append(o)
    return out


def _enable(module):
    import addon_utils
    try:
        loaded, _state = addon_utils.check(module)
        if not loaded:
            addon_utils.enable(module, default_set=False)
    except Exception as ex:
        try:
            from .support import log_error
            log_error(f"enable {module}", ex)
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


def _sdf_full(context):
    """A live SDF Blend still showing its coarse preview goes out at full detail."""
    try:
        from . import sdf
        sdf.force_full(context)
    except Exception:
        pass


def print_check(context, objs):
    """Open edges and non-manifold edges of the evaluated meshes (what the slicer gets)."""
    _sdf_full(context)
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


EXPORT_SUBFOLDER = "Mako Mesh Exports"


def default_folder():
    """Where exports go by default: <blend folder>/export when the file is saved; otherwise a "Mako Mesh Exports"
    folder in the user's Documents (or Downloads, or the temp folder), never the bare home folder."""
    blend = bpy.data.filepath
    if blend:
        return os.path.join(os.path.dirname(blend), "export")
    home = os.path.expanduser("~")
    cands = []
    if os.name == 'nt':
        up = os.environ.get("USERPROFILE", home)
        cands += [os.path.join(up, "Documents"), os.path.join(up, "Downloads")]
    xdg = os.environ.get("XDG_DOCUMENTS_DIR")
    if xdg:
        cands.append(os.path.expandvars(xdg))
    cands += [os.path.join(home, "Documents"), os.path.join(home, "Downloads")]
    for c in cands:
        if c and os.path.isdir(c):
            return os.path.join(c, EXPORT_SUBFOLDER)
    import tempfile
    return os.path.join(tempfile.gettempdir(), EXPORT_SUBFOLDER)


def default_path(context, preset):
    blend = bpy.data.filepath
    base = os.path.splitext(os.path.basename(blend))[0] if blend else "model"
    act = context.active_object
    if act is not None and len(context.selected_objects) <= 1:
        base = act.name
    folder = default_folder()
    if preset in CAGE_PRESETS:
        base += "_cage"
    return os.path.join(folder, bpy.path.clean_name(base) + EXT[preset])


def usd_has_units():
    try:
        return "convert_scene_units" in bpy.ops.wm.usd_export.get_rna_type().properties
    except Exception:
        return False


def run_export(context, preset, filepath, objs, stl_units='MM', keep=frozenset({'MIRROR'}), cage_units='M'):
    os.makedirs(os.path.dirname(os.path.abspath(filepath)) or ".", exist_ok=True)
    _sdf_full(context)
    saved = cage_mods_off(objs, keep, preset) if preset in CAGE_PRESETS else []
    if preset in CAGE_PRESETS:
        # a part without a usable Subdivision still goes out as a Catmull-Clark cage: add one for the export only
        temp = []
        for o in _no_subsurf_needed(objs):
            m = o.modifiers.new("Mako Cage Subdiv", 'SUBSURF')
            m.levels = m.render_levels = 1
            temp.append((o.name, m.name))
        saved.append(("__temp__", temp))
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
            # Blender units -> meters (Unit Scale), then meters -> mm for slicers
            scale = (1000.0 if stl_units == 'MM' else 1.0) * scene_unit_scale(context.scene)
            bpy.ops.wm.stl_export(filepath=filepath, export_selected_objects=True, apply_modifiers=True,
                                  global_scale=scale, ascii_format=False)
        elif preset == 'OBJ':
            bpy.ops.wm.obj_export(filepath=filepath, export_selected_objects=True, apply_modifiers=True,
                                  export_materials=True, forward_axis='NEGATIVE_Z', up_axis='Y')
        elif preset == 'USD_CAGE':
            kw = dict(filepath=filepath, selected_objects_only=True, export_subdivision='BEST_MATCH',
                      evaluation_mode='VIEWPORT', export_animation=False, export_materials=True,
                      export_uvmaps=True, export_normals=False, triangulate_meshes=False)
            if _op_has("wm.usd_export", "convert_scene_units"):         # Blender 4.4+
                kw["convert_scene_units"] = 'CENTIMETERS' if cage_units == 'CM' else 'METERS'
            bpy.ops.wm.usd_export(**kw)
        elif preset == 'ABC_CAGE':
            f = context.scene.frame_current
            bpy.ops.wm.alembic_export(filepath=filepath, selected=True, start=f, end=f, subdiv_schema=True,
                                      apply_subdiv=False, evaluation_mode='VIEWPORT', uvs=True, normals=False,
                                      triangulate=False,
                                      global_scale=(100.0 if cage_units == 'CM' else 1.0) * scene_unit_scale(context.scene),
                                      as_background_job=False)
    finally:
        temp = []
        for item in list(saved):
            if item[0] == "__temp__":
                temp = item[1]
                saved.remove(item)
        cage_mods_restore(saved)
        for oname, mname in temp:
            o = bpy.data.objects.get(oname)
            m = o.modifiers.get(mname) if o is not None else None
            if m is not None:
                o.modifiers.remove(m)
        for o in context.selected_objects:
            o.select_set(False)
        for o in prev_sel:
            if o.name in context.view_layer.objects:
                o.select_set(True)
        context.view_layer.objects.active = prev_act


def scene_unit_scale(scene):
    """Meters per Blender unit (Scene > Units > Unit Scale); 1 when the unit system is None."""
    us = scene.unit_settings
    if us.system == 'NONE' or not us.scale_length or us.scale_length <= 0:
        return 1.0
    return float(us.scale_length)


def _op_has(idname, prop):
    """Does this Blender's operator have that property (options added in newer versions)?"""
    try:
        mod, name = idname.split(".")
        return prop in getattr(getattr(bpy.ops, mod), name).get_rna_type().properties
    except Exception:
        return False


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
    keep_mods: EnumProperty(name="Keep", items=KEEP_ITEMS, options={'ENUM_FLAG'}, default={'MIRROR'},
                            description="Cage export: modifiers applied into the cage (subdivision, bevel and "
                                        "weighted normals never are)")
    cage_units: EnumProperty(name="Units", items=[('CM', "Centimeters", "Film / Maya default (1 unit = 1 cm)"),
                                                  ('M', "Meters", "Blender units (1 unit = 1 m)")], default='CM')
    qc_first: EnumProperty(name="Studio QC first", default='AUTO', items=[
        ('AUTO', "Auto", "On once this scene works with a Studio QC profile (you ran, loaded or saved one)"),
        ('ON', "On", "Check the parts with the scene's Studio QC profile before writing the file"),
        ('OFF', "Off", "Export without the check")],
        description="Check the parts with the scene's Studio QC profile before writing the file: a failing part "
                    "stops the export and shows the report (Select / Export anyway)")
    force: BoolProperty(default=False, options={'HIDDEN', 'SKIP_SAVE'})
    check_ext: BoolProperty(default=True, options={'HIDDEN'})
    filter_glob: StringProperty(default="*.glb;*.fbx;*.stl;*.obj;*.usd;*.usdc;*.usda;*.abc", options={'HIDDEN'})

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
        row = col.row(align=True)
        row.prop(self, "qc_first")
        sub = row.row()
        sub.active = qc_wanted(context, self.qc_first)
        sub.label(text=qc_profile_for(context, self.preset))
        if self.preset == 'STL':
            col.prop(self, "stl_units")
        if self.preset in CAGE_PRESETS:
            col.prop(self, "cage_units")
            col.label(text="Keep these modifiers:")
            col.prop(self, "keep_mods")

    def execute(self, context):
        path = bpy.path.abspath(self.filepath or default_path(context, self.preset))
        ext = EXT[self.preset]
        if self.preset == 'USD_CAGE' and path.lower().endswith((".usd", ".usda", ".usdc")):
            ext = os.path.splitext(path)[1].lower()
        if not path.lower().endswith(ext):
            path = os.path.splitext(path)[0] + ext
        objs = export_objects(context, self.selected_only)
        if not objs:
            self.report({'WARNING'}, "Nothing to export (select parts, or turn off Selected Only)")
            return {'CANCELLED'}
        if qc_wanted(context, self.qc_first) and not self.force:
            rep = qc_gate(context, objs, self.preset)
            if rep is not None and not rep["passed"]:
                PENDING.clear()
                PENDING.update(preset=self.preset, filepath=path, selected_only=self.selected_only,
                               stl_units=self.stl_units, keep_mods=set(self.keep_mods), cage_units=self.cage_units,
                               report=rep)
                bad = [n for n, r in rep["parts"].items() if not r["passed"]]
                self.report({'WARNING'}, f"Studio QC ({rep['profile']}): {len(bad)} part(s) fail — "
                                         f"{', '.join(bad[:3])}. Not exported: see the report (Export anyway)")
                try:
                    bpy.ops.modpro.export_qc_report('INVOKE_DEFAULT')
                except RuntimeError:
                    pass
                return {'CANCELLED'}
        try:
            run_export(context, self.preset, path, objs, self.stl_units, set(self.keep_mods), self.cage_units)
        except Exception as ex:          # exporter errors reach the user, not a traceback
            self.report({'ERROR'}, f"Export failed: {ex}")
            return {'CANCELLED'}
        size = os.path.getsize(path) / 1024 if os.path.exists(path) else 0
        where = os.path.basename(path) if self.filepath else path       # a default path is always shown in full
        msg = f"Exported {len(objs)} part{'s' if len(objs) != 1 else ''} → {where} ({size:.0f} KB)"
        if self.preset == 'STL':
            bad = print_check(context, objs)
            if bad:
                names = ", ".join(f"{n} ({c})" for n, c in bad[:3])
                self.report({'WARNING'}, msg + f" · not watertight: {names} open edges")
                return {'FINISHED'}
            msg += " · watertight ✓"
        if self.preset == 'USD_CAGE' and self.cage_units == 'CM' and not usd_has_units():
            self.report({'WARNING'}, msg + " · in meters: USD centimeters need Blender 4.4 or later")
            return {'FINISHED'}
        self.report({'INFO'}, msg)
        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------
# Studio QC before export
# ---------------------------------------------------------------------------------------------------------------

PENDING = {}          # the export waiting behind a failed QC (for "Export anyway")


def qc_wanted(context, mode):
    """Is the Studio QC check on for this export? Auto = on once the scene uses a studio profile."""
    if mode == 'ON':
        return True
    if mode == 'OFF':
        return False
    return bool(getattr(context.scene, "modpro_qc_export", False))


GAME_PRESETS = {'GLB', 'FBX_UNITY', 'FBX_UNREAL'}


def qc_profile_for(context, preset=None):
    """The QC profile an export is checked with. A game export on the untouched default ("Film hero subD", which
    wants a subD cage) is checked as a "Game prop" instead; a profile the user picked, loaded or saved is kept."""
    scene = context.scene
    name = getattr(scene, "modpro_qc_profile", "") or ""
    if preset in GAME_PRESETS and name == "Film hero subD" and not scene.get("modpro_qc_profile_user"):
        return "Game prop"
    return name


def qc_gate(context, objs, preset=None):
    """Run the Studio QC profile (qc_profile_for) on the mesh parts about to be exported. Returns
    {"profile", "passed", "parts": {name: {"passed", "results"}}} or None when there is no profile / no mesh."""
    try:
        from . import qc_profiles as QP
        prof = QP.get_profile(qc_profile_for(context, preset))
    except Exception:
        return None
    if prof is None:
        return None
    parts = {}
    for o in objs:
        if o.type != 'MESH':
            continue
        try:
            results, passed = QP.run(o, prof)
        except (RuntimeError, ReferenceError, ValueError) as ex:
            results, passed = [{"key": "ERROR", "label": f"QC could not run: {ex}", "status": 'WARN', "count": 0,
                                "detail": ""}], True
        parts[o.name] = {"passed": passed, "results": results}
    if not parts:
        return None
    return {"profile": prof.get("name", ""), "passed": all(p["passed"] for p in parts.values()), "parts": parts}


class MODPRO_OT_export_qc_report(bpy.types.Operator):
    """Studio QC stopped the export: what fails, part by part, with Select buttons and Export Anyway"""
    bl_idname = "modpro.export_qc_report"
    bl_label = "Export: Studio QC Report"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        if not PENDING:
            return {'CANCELLED'}
        return context.window_manager.invoke_popup(self, width=440)

    def execute(self, context):
        return {'FINISHED'}

    def draw(self, context):
        from . import qc_profiles as QP
        rep = PENDING.get("report") or {}
        lay = self.layout
        lay.label(text=f"Studio QC · {rep.get('profile', '')} · not exported", icon='ERROR')
        for name, part in rep.get("parts", {}).items():
            box = lay.box()
            box.label(text=f"{name}: {'pass' if part['passed'] else 'FAIL'}",
                      icon='CHECKMARK' if part["passed"] else 'CANCEL')
            for r in part["results"]:
                if r["status"] not in ('FAIL', 'WARN'):
                    continue
                row = box.row(align=True)
                row.label(text=r["label"], icon=QP.STATUS_ICON.get(r["status"], 'DOT'))
                row.label(text=r["detail"] or str(r["count"]))
                if r["count"] and QP.ELEM.get(r["key"]):
                    op = row.operator("modpro.qc_select_part", text="Select")
                    op.obj = name
                    op.key = r["key"]
        row = lay.row(align=True)
        row.operator("modpro.export_qc_force", text="Export Anyway", icon='EXPORT')
        row.operator("modpro.qc_run", text="Open Studio QC", icon='CHECKMARK')


class MODPRO_OT_export_qc_force(bpy.types.Operator):
    """Write the file even though Studio QC failed (the report stays on the parts)"""
    bl_idname = "modpro.export_qc_force"
    bl_label = "Export Anyway"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return bool(PENDING) and context.mode == 'OBJECT'

    def execute(self, context):
        p = dict(PENDING)
        PENDING.clear()
        return bpy.ops.modpro.export(preset=p["preset"], filepath=p["filepath"], selected_only=p["selected_only"],
                                     stl_units=p["stl_units"], keep_mods=p["keep_mods"], cage_units=p["cage_units"],
                                     force=True)


class _CageExport:
    """Shared body of the cage exporters. Not registered: subclassing a *registered* operator class makes Blender
    lose the parent's Python class (its poll then always fails and the button greys out)."""
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def invoke(self, context, event):
        return bpy.ops.modpro.export('INVOKE_DEFAULT', preset=self.preset)

    def execute(self, context):
        return bpy.ops.modpro.export(preset=self.preset)


class MODPRO_OT_export_usd_cage(_CageExport, bpy.types.Operator):
    """USD Cage (film): the subdivision cage with Catmull-Clark scheme and edge / vertex creases, no modifiers
applied except the ones you keep, centimeters by default"""
    bl_idname = "modpro.export_usd_cage"
    bl_label = "USD Cage (film)"
    preset = 'USD_CAGE'


class MODPRO_OT_export_abc_cage(_CageExport, bpy.types.Operator):
    """Alembic Cage: the subdivision cage in Alembic's subdivision schema with creases, no modifiers applied except
the ones you keep, centimeters by default"""
    bl_idname = "modpro.export_abc_cage"
    bl_label = "Alembic Cage"
    preset = 'ABC_CAGE'


classes = (MODPRO_OT_export, MODPRO_OT_export_usd_cage, MODPRO_OT_export_abc_cage, MODPRO_OT_export_qc_report,
           MODPRO_OT_export_qc_force)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
