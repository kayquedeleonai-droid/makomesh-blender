# Mako Mesh — Fire and smoke: looks, quality levels, background bake, mesh conversion
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Fire & smoke: ready-made looks, quality levels, background bake with cache next to the .blend,
and smoke/fire turned into a mesh."""

import os

import bpy
from bpy.props import EnumProperty, FloatProperty
from mathutils import Vector

from . import sim
from .sim import _bounds, _meshes, _select_only, mark_made, tracked

# --- Fire/smoke capability guard -----------------------------------------------------------------
# Blender's fire & smoke rely on mantaflow, which is only as good as the Blender build it ships in. On
# some builds mantaflow cannot bake at all (the generated sim raises `LevelsetGrid.setConst` / a
# `fluid_data_dict_*` NameError, or the solver aborts) so the domain stays empty and the user never gets
# fire. We refuse to advertise a feature we cannot stand behind, and we must NOT auto-run a sim to test it
# (on a broken build a probe bake crashes the whole process). So the Fire & Smoke tiles sit behind an
# explicit preference, OFF by default: the artist turns it on once they have confirmed, on their machine,
# that a bake actually produces fire. See ModProPreferences.enable_fire.
def fire_available(context=None):
    """True only when the artist has enabled Fire & Smoke in the add-on preferences (default off)."""
    try:
        from .marking import get_prefs
        return bool(get_prefs(context).enable_fire)
    except Exception:
        return False


# --- end capability guard ------------------------------------------------------------------------

# Domain size around the emitter, in emitter sizes: (side margin, below, above)
FIRE_PRESETS = {
    'CANDLE': dict(label="Candle", style='FIRE', fuel=0.6, temp=1.0, burn=0.9, flame_smoke=0.05,
                   flame_vort=0.1, vort=0.05, alpha=1.0, beta=1.5, dissolve=8, smoke=(0.4, 0.4, 0.4),
                   box=(1.5, 0.3, 5.0), vel=0.0),
    'TORCH': dict(label="Torch", style='BOTH', fuel=1.0, temp=1.5, burn=0.75, flame_smoke=0.6,
                  flame_vort=0.5, vort=0.1, alpha=1.0, beta=1.5, dissolve=25, smoke=(0.25, 0.25, 0.25),
                  box=(1.5, 0.3, 5.0), vel=0.0),
    'CAMPFIRE': dict(label="Campfire", style='BOTH', fuel=1.5, temp=2.0, burn=0.6, flame_smoke=1.0,
                     flame_vort=0.6, vort=0.2, alpha=1.0, beta=2.0, dissolve=40, smoke=(0.15, 0.15, 0.15),
                     box=(1.2, 0.2, 3.5), vel=0.0),
    'EXPLOSION': dict(label="Explosion", style='BOTH', fuel=3.0, temp=3.0, burn=0.5, flame_smoke=2.0,
                      flame_vort=1.0, vort=0.4, alpha=0.5, beta=3.0, dissolve=60, smoke=(0.12, 0.11, 0.1),
                      box=(3.0, 1.0, 5.0), vel=3.0, burst=5),
    'CHIMNEY': dict(label="Chimney Smoke", style='SMOKE', fuel=0.0, temp=1.5, burn=0.0, flame_smoke=0.0,
                    flame_vort=0.0, vort=0.25, alpha=0.5, beta=0.8, dissolve=70, smoke=(0.55, 0.55, 0.57),
                    box=(2.0, 0.2, 7.0), vel=1.0),
}

QUALITY = {
    # resolution, cache, noise (upres), max time steps
    'DRAFT': dict(res=32, cache='REPLAY', noise=False, steps=2),
    'PREVIEW': dict(res=64, cache='REPLAY', noise=False, steps=3),
    'FINAL': dict(res=128, cache='ALL', noise=True, steps=4),
}


def domains(context=None):
    return [o for o in bpy.data.objects if o.type == 'MESH' and o.modifiers.get("Fluid")
            and o.modifiers["Fluid"].fluid_type == 'DOMAIN']


def domain_of(context):
    o = context.active_object
    if o is not None and o in domains():
        return o
    if o is not None:
        m = o.modifiers.get("Fluid") if o.type == 'MESH' else None
        if m is not None and m.fluid_type == 'FLOW':
            own = [d for d in domains() if d.get(sim.MADE_KEY) == o.name]
            if own:
                return own[0]
    ds = domains()
    return ds[0] if len(ds) == 1 else None


def voxels(d):
    ds = d.modifiers["Fluid"].domain_settings
    dim = d.dimensions
    big = max(dim) or 1.0
    n = 1
    for v in dim:
        n *= max(1, round(ds.resolution_max * v / big))
    if ds.use_noise:
        n *= ds.noise_scale ** 3
    return n


def weight_label(d):
    n = voxels(d)
    if n < 300_000:
        return f"{n / 1e6:.2f} M voxels · fast", 'CHECKMARK'
    if n < 2_500_000:
        return f"{n / 1e6:.1f} M voxels · medium", 'TIME'
    return f"{n / 1e6:.1f} M voxels · slow", 'ERROR'


def cache_dir(d):
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in d.name)
    if bpy.data.filepath:
        return f"//modpro_cache/{safe}", True
    return os.path.join(bpy.app.tempdir or "/tmp", "modpro_cache", safe), False


def set_quality(d, quality):
    q = QUALITY[quality]
    ds = d.modifiers["Fluid"].domain_settings
    ds.resolution_max = q['res']
    ds.cache_type = q['cache']
    ds.use_noise = q['noise']
    if q['noise']:
        ds.noise_scale = 2
    ds.timesteps_max = q['steps']
    ds.use_adaptive_timesteps = True
    ds.use_adaptive_domain = True
    ds.cache_data_format = 'OPENVDB'
    path, _saved = cache_dir(d)
    ds.cache_directory = path
    d["modpro_quality"] = quality


def fit_domain(d, emitters, box):
    lo, hi = _bounds(emitters)
    size = max(hi.x - lo.x, hi.y - lo.y, hi.z - lo.z, 0.1)
    side, below, above = box
    c = (lo + hi) / 2
    w = (hi.x - lo.x) + 2 * side * size
    dd = (hi.y - lo.y) + 2 * side * size
    z0 = lo.z - below * size
    z1 = hi.z + above * size
    # size from the raw mesh: the evaluated domain is shrunk by the fluid modifier (adaptive domain)
    vs = [v.co for v in d.data.vertices]
    lo_l = Vector((min(v.x for v in vs), min(v.y for v in vs), min(v.z for v in vs)))
    hi_l = Vector((max(v.x for v in vs), max(v.y for v in vs), max(v.z for v in vs)))
    size_l = hi_l - lo_l
    mid_l = (lo_l + hi_l) / 2
    d.rotation_euler = (0, 0, 0)
    d.scale = (w / max(size_l.x, 1e-6), dd / max(size_l.y, 1e-6), (z1 - z0) / max(size_l.z, 1e-6))
    d.location = Vector((c.x, c.y, (z0 + z1) / 2)) - Vector((mid_l.x * d.scale.x, mid_l.y * d.scale.y, mid_l.z * d.scale.z))


def _fire_look(d, p):
    mat = d.active_material
    if mat is None or not mat.use_nodes:
        return
    vol = next((n for n in mat.node_tree.nodes if n.bl_idname == 'ShaderNodeVolumePrincipled'), None)
    if vol is None:
        return
    vol.inputs["Color"].default_value = (*p['smoke'], 1)
    if p['style'] != 'SMOKE':
        vol.inputs["Blackbody Intensity"].default_value = 1.0
        vol.inputs["Density"].default_value = 1.0 if p['style'] == 'BOTH' else 0.4
    else:
        vol.inputs["Blackbody Intensity"].default_value = 0.0
        vol.inputs["Density"].default_value = 2.0


def apply_preset(context, emitters, d, preset, quality):
    p = FIRE_PRESETS[preset]
    for e in emitters:
        fs = e.modifiers["Fluid"].flow_settings
        fs.flow_type = p['style']
        fs.flow_behavior = 'INFLOW'
        fs.fuel_amount = p['fuel'] or 1.0
        fs.temperature = p['temp']
        fs.smoke_color = p['smoke']
        fs.surface_distance = 1.5
        fs.subframes = 1 if preset == 'EXPLOSION' else 0
        fs.use_initial_velocity = p['vel'] > 0
        if p['vel'] > 0:
            fs.velocity_normal = p['vel']
            fs.velocity_coord = (0, 0, p['vel'] * 0.3)
        if p.get('burst'):
            start = context.scene.frame_start
            fs.use_inflow = True
            fs.keyframe_insert("use_inflow", frame=start)
            fs.use_inflow = False
            fs.keyframe_insert("use_inflow", frame=start + p['burst'])
    ds = d.modifiers["Fluid"].domain_settings
    ds.vorticity = p['vort']
    ds.alpha = p['alpha']
    ds.beta = p['beta']
    ds.use_dissolve_smoke = True
    ds.dissolve_speed = p['dissolve']
    ds.use_dissolve_smoke_log = preset in {'CHIMNEY', 'EXPLOSION'}
    if p['style'] != 'SMOKE':
        ds.burning_rate = p['burn']
        ds.flame_smoke = p['flame_smoke']
        ds.flame_vorticity = p['flame_vort']
    fit_domain(d, emitters, p['box'])
    set_quality(d, quality)
    _fire_look(d, p)
    d.name = f"{p['label']} Domain"
    d["modpro_fire_preset"] = preset


def make_fire(context, emitters, preset, quality):
    """Turn the emitters into fire/smoke sources with one domain fitted around them."""
    p = FIRE_PRESETS[preset]
    for e in emitters:
        sim.snapshot(e)
    existing = [e for e in emitters if e.modifiers.get("Fluid") and e.modifiers["Fluid"].fluid_type == 'FLOW']
    fresh = [e for e in emitters if e.modifiers.get("Fluid") is None]
    d = None
    if existing:
        own = [x for x in domains() if x.get(sim.MADE_KEY) in {e.name for e in existing}]
        d = own[0] if own else None
    if fresh or d is None:
        sel = list(context.selected_objects)
        targets = fresh or existing
        for o in sel:
            o.select_set(False)
        for o in targets:
            o.select_set(True)
        context.view_layer.objects.active = targets[0]
        before = set(bpy.data.objects)
        if fresh:
            bpy.ops.object.quick_smoke(style=p['style'])
        new = [o for o in bpy.data.objects if o not in before]
        doms = [o for o in new if o.modifiers.get("Fluid") and o.modifiers["Fluid"].fluid_type == 'DOMAIN']
        d = doms[0] if doms else d
        for o in sel:
            o.select_set(True)
    if d is None:
        return None
    mark_made(d, emitters[0].name)
    apply_preset(context, emitters, d, preset, quality)
    sim._frame_range(context.scene)
    return d


class MODPRO_OT_sim_fire_preset(bpy.types.Operator):
    """Fire/smoke look ready to go: the domain is sized around the part for that effect"""
    bl_idname = "modpro.sim_fire_preset"
    bl_label = "Fire Preset"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Preset", items=[(k, v['label'], "") for k, v in FIRE_PRESETS.items()])
    quality: EnumProperty(name="Quality", default='PREVIEW', items=[
        ('DRAFT', "Draft", "Fast and blocky, plays live while you adjust"),
        ('PREVIEW', "Preview", "Good to judge the look, still plays live"),
        ('FINAL', "Final", "Fine detail and extra noise, needs a bake")])

    @classmethod
    def description(cls, context, props):
        return {
            'CANDLE': "Small calm flame (select the wick)",
            'TORCH': "Lively flame with a little smoke",
            'CAMPFIRE': "Big fire with thick dark smoke",
            'EXPLOSION': "A burst of fire and smoke that stops emitting after a few frames",
            'CHIMNEY': "A slow column of gray smoke",
        }[props.preset]

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool([o for o in _meshes(context) if o not in domains()])

    def invoke(self, context, event):
        self.quality = context.window_manager.modpro_ui.sim_quality
        return self.execute(context)

    def execute(self, context):
        emitters = [o for o in _meshes(context) if o not in domains()]
        d = make_fire(context, emitters, self.preset, self.quality)
        if d is None:
            self.report({'WARNING'}, "Could not create the domain")
            return {'CANCELLED'}
        _select_only(context, emitters, emitters[0])
        return {'FINISHED'}


class MODPRO_OT_sim_fire_quality(bpy.types.Operator):
    """Change the quality of the fire/smoke domain (Draft and Preview play live, Final needs a bake)"""
    bl_idname = "modpro.sim_fire_quality"
    bl_label = "Fire Quality"
    bl_options = {'REGISTER', 'UNDO'}

    quality: EnumProperty(name="Quality", items=[('DRAFT', "Draft", "Fast and blocky, plays live"),
                                 ('PREVIEW', "Preview", "Good to judge the look, plays live"),
                                 ('FINAL', "Final", "Fine detail and extra noise, needs a bake")])

    @classmethod
    def description(cls, context, props):
        return {'DRAFT': "Draft: fast and blocky, plays live while you adjust",
                'PREVIEW': "Preview: good to judge the look, still plays live",
                'FINAL': "Final: fine detail and extra noise, bake it to see it"}[props.quality]

    def execute(self, context):
        context.window_manager.modpro_ui.sim_quality = self.quality
        doms = [domain_of(context)] if domain_of(context) else domains()
        for d in doms:
            set_quality(d, self.quality)
        return {'FINISHED'}


def _run_bake(d, free):
    """Run Blender's own fluid bake as a background job (progress bar in the status bar, Esc stops it)."""
    with bpy.context.temp_override(object=d, active_object=d, selected_objects=[d], selected_editable_objects=[d]):
        if free:
            return bpy.ops.fluid.free_all()
        return bpy.ops.fluid.bake_all('INVOKE_DEFAULT')


def baking():
    for job in ('OBJECT_SIM_FLUID', 'OBJECT_BAKE'):
        try:
            if bpy.app.is_job_running(job):
                return True
        except (TypeError, ValueError):
            continue
    return False


class MODPRO_OT_sim_fire_bake(bpy.types.Operator):
    """Bake the fire/smoke in the background: Blender stays usable, progress shows in the status bar (Esc stops)"""
    bl_idname = "modpro.sim_fire_bake"
    bl_label = "Bake Fire & Smoke"

    free: EnumProperty(name="Free Bake", items=[('BAKE', "Bake", ""), ('FREE', "Free", "")], default='BAKE')

    @classmethod
    def description(cls, context, props):
        if props.free == 'FREE':
            return "Delete the baked fire/smoke so you can change it again"
        return "Bake the fire/smoke in the background (Blender stays usable, Esc stops). The cache is saved next to the .blend"

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and domain_of(context) is not None

    def execute(self, context):
        d = domain_of(context)
        ds = d.modifiers["Fluid"].domain_settings
        path, saved = cache_dir(d)
        if self.free == 'FREE':
            _run_bake(d, True)
            return {'FINISHED'}
        if ds.cache_type == 'REPLAY':
            ds.cache_type = 'ALL'
        ds.cache_data_format = 'OPENVDB'
        ds.cache_directory = path
        ds.cache_frame_start = context.scene.frame_start
        ds.cache_frame_end = context.scene.frame_end
        if not saved:
            self.report({'WARNING'}, "Save the .blend first to keep the cache with your file (using a temp folder now)")
        _run_bake(d, False)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Smoke / fire to mesh
# ---------------------------------------------------------------------------

def _set_mode(node, enum_value, menu_value):
    """Blender 4.x keeps the resolution mode as a node property, 5.x as a menu input."""
    if hasattr(node, "resolution_mode"):
        node.resolution_mode = enum_value
        return
    sock = node.inputs.get("Resolution Mode")
    if sock is not None:
        sock.default_value = menu_value


def _gn_group(radius, voxel, threshold):
    """Points -> volume -> mesh, built fresh with the values baked into the nodes."""
    g = bpy.data.node_groups.new("Mako Smoke To Mesh", 'GeometryNodeTree')
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    n = g.nodes
    gi = n.new('NodeGroupInput')
    go = n.new('NodeGroupOutput')
    m2p = n.new('GeometryNodeMeshToPoints')
    p2v = n.new('GeometryNodePointsToVolume')
    v2m = n.new('GeometryNodeVolumeToMesh')
    g.links.new(gi.outputs[0], m2p.inputs["Mesh"])
    g.links.new(m2p.outputs[0], p2v.inputs["Points"])
    _set_mode(p2v, 'VOXEL_SIZE', "Size")
    p2v.inputs["Radius"].default_value = radius
    p2v.inputs["Voxel Size"].default_value = voxel
    g.links.new(p2v.outputs[0], v2m.inputs["Volume"])
    _set_mode(v2m, 'GRID', "Grid")
    v2m.inputs["Threshold"].default_value = threshold
    g.links.new(v2m.outputs[0], go.inputs[0])
    return g


def density_to_mesh(context, name, values, res, start, cell, matrix, threshold=0.3, smooth=6):
    """Voxels above the threshold -> blobby mesh (points -> volume -> mesh), in world space."""
    rx, ry, rz = res
    import bmesh
    bm = bmesh.new()
    n = 0
    for k in range(rz):
        for j in range(ry):
            base = (k * ry + j) * rx
            for i in range(rx):
                if values[base + i] > threshold:
                    p = Vector((start[0] + (i + 0.5) * cell[0], start[1] + (j + 0.5) * cell[1],
                                start[2] + (k + 0.5) * cell[2]))
                    bm.verts.new(matrix @ p)
                    n += 1
    if n == 0:
        bm.free()
        return None
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    context.collection.objects.link(ob)
    world_cell = (matrix.to_3x3() @ Vector(cell))
    c = max(abs(world_cell.x), abs(world_cell.y), abs(world_cell.z))
    mod = ob.modifiers.new("Smoke To Mesh", 'NODES')
    group = _gn_group(c * 0.9, c * 0.5, 0.3)
    mod.node_group = group
    with context.temp_override(object=ob, active_object=ob, selected_objects=[ob], selected_editable_objects=[ob]):
        bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.node_groups.remove(group)
    if smooth:
        sm = ob.modifiers.new("Soften", 'CORRECTIVE_SMOOTH')
        sm.iterations = smooth
        sm.smooth_type = 'LENGTH_WEIGHTED'
        sm.use_only_smooth = True
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


class MODPRO_OT_sim_smoke_mesh(bpy.types.Operator):
    """Turn the smoke or fire of this frame into a mesh you can model with (stylized clouds, explosions)"""
    bl_idname = "modpro.sim_smoke_mesh"
    bl_label = "Smoke to Mesh"
    bl_options = {'REGISTER', 'UNDO'}

    source: EnumProperty(name="From", items=[('DENSITY', "Smoke", ""), ('FLAME', "Fire", "")])
    threshold: FloatProperty(name="Threshold", default=0.3, min=0.01, max=5.0,
                             description="Lower = puffier, higher = only the thick core")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and domain_of(context) is not None

    def execute(self, context):
        d = domain_of(context)
        ds = d.modifiers["Fluid"].domain_settings
        res = tuple(ds.domain_resolution)
        grid = ds.flame_grid if self.source == 'FLAME' else ds.density_grid
        values = list(grid)
        base = res[0] * res[1] * res[2]
        if base == 0 or not values:
            self.report({'WARNING'}, "No smoke on this frame: play or bake the simulation first")
            return {'CANCELLED'}
        cell = list(ds.cell_size)
        if len(values) != base:
            f = round((len(values) / base) ** (1 / 3))
            res = tuple(r * f for r in res)
            cell = [c / f for c in cell]
        ob = density_to_mesh(context, "Smoke Mesh" if self.source == 'DENSITY' else "Fire Mesh",
                             values, res, tuple(ds.start_point), cell, d.matrix_world, self.threshold)
        if ob is None:
            self.report({'WARNING'}, "Nothing above the threshold on this frame")
            return {'CANCELLED'}
        mark_made(ob, d.get(sim.MADE_KEY) or "")
        _select_only(context, [ob])
        return {'FINISHED'}


classes = (MODPRO_OT_sim_fire_preset, MODPRO_OT_sim_fire_quality, MODPRO_OT_sim_fire_bake,
           MODPRO_OT_sim_smoke_mesh)
for _c in (MODPRO_OT_sim_fire_preset,):
    if not getattr(_c.execute, "_modpro_tracked", False):
        _c.execute = tracked(_c.execute)
        _c.execute._modpro_tracked = True


@bpy.app.handlers.persistent
def _move_temp_caches(target=None, *_args):
    """Saving a file baked while unsaved: the cache sat in Blender's session temp folder, which Blender deletes on
    quit. Copy it next to the .blend being written (modpro_cache/<domain>) and point the domain there, before the
    file is written (save_pre gets the path the file is saved to)."""
    target = target if isinstance(target, str) and target else bpy.data.filepath
    if not target or os.path.basename(os.path.dirname(os.path.abspath(target))) == "mako_recovery":
        return                                   # (Mako's recovery copies don't move anything)
    import shutil
    tmp = os.path.normcase(os.path.abspath(bpy.app.tempdir or "")) if bpy.app.tempdir else ""
    if not tmp:
        return
    for o in bpy.data.objects:
        m = o.modifiers.get("Fluid") if o.type == 'MESH' else None
        if m is None or m.type != 'FLUID' or m.fluid_type != 'DOMAIN':
            continue
        ds = m.domain_settings
        cur = os.path.normcase(os.path.abspath(bpy.path.abspath(ds.cache_directory or "")))
        if not cur.startswith(tmp):
            continue
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in o.name)
        new = os.path.join(os.path.dirname(os.path.abspath(target)), "modpro_cache", safe)
        try:
            if os.path.isdir(cur):
                shutil.copytree(cur, new, dirs_exist_ok=True)
            ds.cache_directory = new
        except (OSError, shutil.Error) as ex:
            print("Mako fire cache: couldn't move the cache next to the file:", ex)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if _move_temp_caches not in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.append(_move_temp_caches)


def unregister():
    if _move_temp_caches in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.remove(_move_temp_caches)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
