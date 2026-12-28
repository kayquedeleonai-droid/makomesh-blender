# Mako Mesh — Bake from Live: normal map and AO from the sculpt onto the retopo mesh
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Bake from Live: one click from the retopo mesh to a normal map (tangent) + AO baked from the Live / sculpt mesh.

The high mesh is found by itself: the Live part, else the design the retopo was made from (Smart Retopo / Auto
Quads), else the target of the retopo's Shrinkwrap. No UVs: Auto Seams + UV first. The cage (how far out the rays
start) is measured: the largest gap between the retopo and the high surface, plus a margin. Images are saved next to
the .blend (when the file was never saved: packed into it, a copy in a per-session temp folder, and the dialog
offers Save As first) and shown on the retopo with a preview material."""
import os
import tempfile
import time

import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty
from mathutils.bvhtree import BVHTree

PREVIEW_MAT = "{} Mako Bake"


def find_high(context, low):
    """The mesh the retopo should take its detail from, or None."""
    from . import live as L
    from . import retopo as R
    live = L.live_object(context)
    if live is not None and live is not low and live.type == 'MESH':
        return live
    src = R.source_of(low)
    if src is not None and src.type == 'MESH':
        return src
    for m in low.modifiers:
        if m.type == 'SHRINKWRAP' and m.target is not None and m.target is not low and m.target.type == 'MESH':
            return m.target
    return None


def measure_cage(context, low, high, samples=4000):
    """(extrusion, max ray distance, max gap) in world units: the gap between the low mesh's points and the high
    surface, measured, so the rays start outside the high mesh everywhere."""
    dg = context.evaluated_depsgraph_get()
    hev = high.evaluated_get(dg)
    bvh = BVHTree.FromObject(hev, dg)
    lev = low.evaluated_get(dg)
    me = lev.to_mesh()
    hm, hmi = high.matrix_world, high.matrix_world.inverted()
    lm = low.matrix_world
    pts = [v.co for v in me.vertices] + [p.center for p in me.polygons]   # corners and face middles
    step = max(1, len(pts) // samples)
    gap = 0.0
    for co in pts[::step]:
        p = lm @ co
        hit = bvh.find_nearest(hmi @ p)
        if hit[0] is not None:
            gap = max(gap, (hm @ hit[0] - p).length)
    lev.to_mesh_clear()
    from . import uvbake
    diag = uvbake._bbox_diag([low, high])
    ext = max(gap * 1.5, diag * 0.004)
    return ext, ext * 2.0 + diag * 0.002, gap


_SESSION = time.strftime("%Y%m%d-%H%M%S")


def file_saved():
    return bool(bpy.data.is_saved and bpy.data.filepath)


def out_folder():
    """Next to the .blend; an unsaved file gets its own temp folder per session (projects never mix)."""
    if file_saved():
        return os.path.dirname(bpy.path.abspath(bpy.data.filepath))
    d = os.path.join(tempfile.gettempdir(), "mako_bake", f"untitled_{_SESSION}_{os.getpid()}")
    os.makedirs(d, exist_ok=True)
    return d


def _file_tag():
    return os.path.splitext(os.path.basename(bpy.data.filepath))[0] + "_" if bpy.data.filepath else ""


def preview_material(low, imgs):
    """'<low> Mako Bake': Principled with the normal map plugged in and the AO multiplied over a light grey."""
    name = PREVIEW_MAT.format(low.name)
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (100, 0)
    bsdf.inputs["Roughness"].default_value = 0.55
    nt.links.new(bsdf.outputs[0], out.inputs[0])
    if "NORMAL" in imgs:
        t = nt.nodes.new("ShaderNodeTexImage")
        t.name = "MP Bake NORMAL"
        t.image = imgs["NORMAL"]
        t.location = (-600, -200)
        nm = nt.nodes.new("ShaderNodeNormalMap")
        nm.location = (-250, -200)
        nt.links.new(t.outputs["Color"], nm.inputs["Color"])
        nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
    if "AO" in imgs:
        t = nt.nodes.new("ShaderNodeTexImage")
        t.name = "MP Bake AO"
        t.image = imgs["AO"]
        t.location = (-600, 200)
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = 'RGBA'
        mix.blend_type = 'MULTIPLY'
        mix.inputs[0].default_value = 1.0
        mix.inputs[6].default_value = (0.8, 0.8, 0.8, 1.0)
        mix.location = (-250, 200)
        nt.links.new(t.outputs["Color"], mix.inputs[7])
        nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
    if "modpro_bake_prev_mats" not in low:
        low["modpro_bake_prev_mats"] = [m.name if m else "" for m in low.data.materials]
    low.data.materials.clear()
    low.data.materials.append(mat)
    return mat


def bake_from_live(context, low, high=None, size=2048, maps=('NORMAL', 'AO'), samples=32, margin=16,
                   auto_uv=True):
    """Bake maps from high onto low. Returns (report dict) or raises RuntimeError with a readable message."""
    t0 = time.time()
    high = high or find_high(context, low)
    if high is None:
        raise RuntimeError("No Live part or design to bake from: make the sculpt Live first")
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    rep = {"high": high.name, "uv_made": False}
    if not low.data.uv_layers and auto_uv:
        from . import uvtools
        uvtools.auto_unwrap(context, [low])
        rep["uv_made"] = True
    ext, ray, gap = measure_cage(context, low, high)
    rep.update(extrusion=ext, ray=ray, gap=gap)
    # the high part must be visible and renderable while baking (the retopo hides its design)
    hstate = (high.hide_get(), high.hide_render, high.hide_viewport, high.hide_select)
    high.hide_set(False)
    high.hide_render = False
    high.hide_viewport = False
    high.hide_select = False
    sel = list(context.selected_objects)
    act = context.view_layer.objects.active
    for o in sel:
        o.select_set(False)
    high.select_set(True)
    low.select_set(True)
    context.view_layer.objects.active = low
    sc = context.scene
    prev = (sc.render.engine, sc.cycles.samples, sc.cycles.device)
    sc.render.engine = 'CYCLES'
    sc.cycles.samples = samples
    try:
        cp = context.preferences.addons.get("cycles")
        sc.cycles.device = 'GPU' if cp and cp.preferences.has_active_device() else 'CPU'
    except Exception:
        sc.cycles.device = 'CPU'
    folder = out_folder()
    rep["unsaved"] = not file_saved()
    tag = _file_tag()
    imgs, paths = {}, {}
    # a material with an image node for the bake to write into
    tmp = bpy.data.materials.new("MP bake target")
    tmp.use_nodes = True
    prev_mats = [m for m in low.data.materials]
    low.data.materials.clear()
    low.data.materials.append(tmp)
    tnode = tmp.node_tree.nodes.new("ShaderNodeTexImage")
    tmp.node_tree.nodes.active = tnode
    try:
        for kind in maps:
            iname = f"{low.name}_{kind.lower()}"
            img = bpy.data.images.get(iname)
            if img is not None and tuple(img.size) != (size, size):
                bpy.data.images.remove(img)
                img = None
            if img is None:
                img = bpy.data.images.new(iname, size, size, alpha=False, float_buffer=(kind == 'NORMAL'))
            img.colorspace_settings.name = 'Non-Color'
            tnode.image = img
            try:
                bpy.ops.object.bake(type=kind, use_selected_to_active=True, cage_extrusion=ext,
                                    max_ray_distance=ray, margin=margin, use_clear=True, normal_space='TANGENT')
            except RuntimeError as ex:
                raise RuntimeError(f"Bake {kind.title()} failed: {ex}")
            path = os.path.join(folder, f"{tag}{iname}.png")
            img.filepath_raw = path
            img.file_format = 'PNG'
            try:
                img.save()
            except RuntimeError:
                pass
            img.filepath = path
            if rep["unsaved"]:
                try:
                    img.pack()                   # kept inside the .blend: the temp folder may be cleaned
                except RuntimeError:
                    pass
            imgs[kind] = img
            paths[kind] = path
    finally:
        low.data.materials.clear()
        for m in prev_mats:
            low.data.materials.append(m)
        bpy.data.materials.remove(tmp)
        sc.render.engine, sc.cycles.samples = prev[0], prev[1]
        try:
            sc.cycles.device = prev[2]
        except Exception:
            pass
        high.select_set(False)
        high.hide_select = hstate[3]
        high.hide_viewport = hstate[2]
        high.hide_render = hstate[1]
        high.hide_set(hstate[0])
        for o in sel:
            try:
                o.select_set(True)
            except RuntimeError:
                pass
        low.select_set(True)
        context.view_layer.objects.active = act if act is not None else low
    preview_material(low, imgs)
    rep.update(paths=paths, folder=folder, seconds=time.time() - t0, size=size)
    return rep


class MODPRO_OT_bake_from_live(bpy.types.Operator):
    """One click: bake a tangent normal map and AO from the Live / sculpt mesh onto this retopo. UVs are made if
it has none, the cage is measured, the images are saved next to the .blend and shown on the part"""
    bl_idname = "modpro.bake_from_live"
    bl_label = "Bake from Live"
    bl_options = {'REGISTER', 'UNDO'}

    size: EnumProperty(name="Size", default='2048',
                       items=[(s, s, "") for s in ("256", "512", "1024", "2048", "4096")])
    normal: BoolProperty(name="Normal", default=True)
    ao: BoolProperty(name="AO", default=True)
    samples: IntProperty(name="Samples", default=32, min=1, max=1024, description="AO quality (Normal needs few)")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and len(o.data.polygons) > 0

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=340)

    def draw(self, context):
        lay = self.layout
        if not file_saved():
            box = lay.box()
            col = box.column(align=True)
            col.label(text="File not saved: maps go to a temp folder", icon='ERROR')
            col.label(text="(packed into the .blend). Save first to keep")
            col.label(text="them as PNGs next to the file.")
            box.operator("wm.save_as_mainfile", text="Save As…", icon='FILE_TICK')
        lay.prop(self, "size")
        row = lay.row(align=True)
        row.prop(self, "normal", toggle=True)
        row.prop(self, "ao", toggle=True)
        lay.prop(self, "samples")

    def execute(self, context):
        low = context.active_object
        maps = [m for m, on in (('NORMAL', self.normal), ('AO', self.ao)) if on]
        if not maps:
            self.report({'WARNING'}, "Pick Normal and/or AO")
            return {'CANCELLED'}
        try:
            rep = bake_from_live(context, low, size=int(self.size), maps=maps, samples=self.samples)
        except RuntimeError as ex:
            self.report({'ERROR'}, str(ex))
            return {'CANCELLED'}
        msg = (f"Baked {' + '.join(m.title() for m in maps)} from {rep['high']} at {rep['size']}px "
               f"in {rep['seconds']:.1f} s · cage {rep['extrusion']:.4f} m · saved in {rep['folder']}")
        if rep.get("unsaved"):
            self.report({'WARNING'}, msg + ". The file is not saved: the maps are packed into the .blend and the "
                                           "PNGs are in a temp folder. Use File > Save As to keep them next to it")
        else:
            self.report({'INFO'}, msg)
        return {'FINISHED'}


classes = (MODPRO_OT_bake_from_live,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
