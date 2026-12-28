# Mako Mesh — Simulation: one-click physics presets
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Simulation section: one-click physics presets for modeling and quick effects.

Rigid body (drop & settle), soft body, cloth (flag, drape, inflate), forces
(wind, turbulence, vortex), particles (sparks, dust, rain, debris, scatter),
fire & smoke. Everything can be played, baked, and frozen into normal meshes.
"""

from math import radians

import bpy
from .editcheck import guard_poll
import bmesh
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

PHYS_MODS = {'CLOTH', 'SOFT_BODY', 'COLLISION', 'FLUID', 'PARTICLE_SYSTEM', 'DYNAMIC_PAINT'}


def _meshes(context):
    return [o for o in context.selected_objects if o.type == 'MESH' and o.get("modpro_cutter") is None]


def _ensure_world(scene):
    if scene.rigidbody_world is None:
        with bpy.context.temp_override(scene=scene):
            bpy.ops.rigidbody.world_add()
    rbw = scene.rigidbody_world
    if rbw.collection is None:
        rbw.collection = bpy.data.collections.new("RigidBodyWorld")
    rbw.point_cache.frame_start = scene.frame_start
    rbw.point_cache.frame_end = max(scene.frame_end, scene.frame_start + 250)
    return rbw


def _with(obj, fn):
    """Run an operator on one object as if it were the only selected/active one."""
    ctx = bpy.context
    vl = ctx.view_layer
    prev = vl.objects.active
    swap = (4, 3, 0) <= bpy.app.version < (5, 2, 0) and prev is not obj  # 4.3-5.1: rigid body constraint ops read the view layer (4.2 crashes with it)
    if swap:
        try:
            vl.objects.active = obj
        except (RuntimeError, TypeError, ValueError):
            swap = False
    try:
        with ctx.temp_override(object=obj, active_object=obj, selected_objects=[obj],
                               selected_editable_objects=[obj]):
            return fn()
    finally:
        if swap:
            try:
                vl.objects.active = prev
            except (RuntimeError, TypeError, ValueError, ReferenceError):
                pass


# ---------------------------------------------------------------------------
# Snapshot / reset: every simulation tool remembers the part as it was
# ---------------------------------------------------------------------------

ORIG_KEY = "modpro_sim_orig"
MADE_KEY = "modpro_sim_made"
SIM_ADDED_MODS = {"Inflate Detail"}


def snapshot(o):
    """Remember the whole part (mesh, modifiers, vertex groups, place) before the first simulation touches it."""
    if o is None or o.get(ORIG_KEY) is not None or o.get(MADE_KEY) is not None:
        return
    if o.type not in {'MESH', 'CURVE'}:
        return
    backup = o.copy()
    if o.data is not None:
        backup.data = o.data.copy()
        backup.data.name = f"Mako Orig · {o.name}"
    backup.name = f"Mako Orig · {o.name}"
    for k in list(backup.keys()):
        if k.startswith("modpro_sim"):
            del backup[k]
    backup.use_fake_user = True
    backup["modpro_sim_backup"] = True
    o[ORIG_KEY] = backup
    o["modpro_sim_mat"] = [v for row in o.matrix_world for v in row]
    o["modpro_sim_live"] = bool(getattr(getattr(o, "modpro", None), "live", False))
    o["modpro_sim_hidden"] = bool(o.hide_render)


def mark_made(o, owner=""):
    if o is not None:
        o[MADE_KEY] = owner or ""


def has_snapshot(o):
    return o.get(ORIG_KEY) is not None


def _drop_snapshot(o):
    backup = o.get(ORIG_KEY)
    for k in (ORIG_KEY, "modpro_sim_mat", "modpro_sim_mods", "modpro_sim_live", "modpro_sim_hidden"):
        if k in o:
            del o[k]
    if isinstance(backup, bpy.types.Object) and backup.name in bpy.data.objects:
        data = backup.data
        bpy.data.objects.remove(backup)
        _free_data(data)


def _free_data(data):
    if data is None or data.users:
        return
    for coll in (bpy.data.meshes, bpy.data.curves):
        if data.name in coll and coll[data.name] == data:
            coll.remove(data)
            return


SKIP_MOD_PROPS = {"name", "type", "rna_type", "is_override_data", "persistent_uid", "is_active", "is_pinned_to_last"}


def copy_modifier(src, dst):
    m = dst.modifiers.new(src.name, src.type)
    for p in src.bl_rna.properties:
        if p.is_readonly or p.identifier in SKIP_MOD_PROPS:
            continue
        try:
            setattr(m, p.identifier, getattr(src, p.identifier))
        except (AttributeError, TypeError, ValueError, RuntimeError):
            pass
    if src.type == 'NODES':
        for k in src.keys():
            try:
                m[k] = src[k]
            except (TypeError, KeyError):
                pass
    return m


def restore(o):
    """Back to the geometry, place, modifiers and vertex groups the part had before any simulation."""
    if not has_snapshot(o):
        return False
    clear_physics([o])
    if o.rigid_body_constraint is not None:
        _with(o, lambda: bpy.ops.rigidbody.constraint_remove())
    backup = o.get(ORIG_KEY)
    if isinstance(backup, bpy.types.Object):
        for m in list(o.modifiers):
            o.modifiers.remove(m)
        if backup.data is not None and o.data is not None and backup.type == o.type:
            old = o.data
            name = old.name
            new = backup.data.copy()
            o.data = new
            _free_data(old)
            new.name = name
        keep_groups = {g.name for g in backup.vertex_groups}
        for g in [g for g in o.vertex_groups if g.name not in keep_groups]:
            o.vertex_groups.remove(g)
        for m in backup.modifiers:
            if m.type in PHYS_MODS or m.name in SIM_ADDED_MODS:
                continue
            copy_modifier(m, o)
    vals = list(o.get("modpro_sim_mat", []))
    if len(vals) == 16:
        o.matrix_world = Matrix([vals[0:4], vals[4:8], vals[8:12], vals[12:16]])
    o.hide_set(False)
    o.hide_render = bool(o.get("modpro_sim_hidden", False))
    o.hide_viewport = False
    if o.get("modpro_sim_live") and hasattr(o, "modpro") and o.modpro.kind != 'NONE':
        o.modpro.live = True
    _drop_snapshot(o)
    return True


def _remove_made(objs):
    n = 0
    for x in list(objs):
        if x.name not in bpy.data.objects:
            continue
        data = x.data
        bpy.data.objects.remove(x)
        n += 1
        if data is not None and data.users == 0:
            for coll in (bpy.data.meshes, bpy.data.curves):
                if data.name in coll and coll[data.name] == data:
                    coll.remove(data)
                    break
    return n


def reset_geometry(context, objs=None):
    """Reset the given parts (None = everything): delete what the simulation made, restore the rest.
    Returns (restored, deleted)."""
    scene = context.scene
    if context.screen is not None and context.screen.is_animation_playing:
        bpy.ops.screen.animation_cancel(restore_frame=False)
    all_objs = [o for o in bpy.data.objects if not o.get("modpro_sim_backup")]
    if objs is None:
        owners = [o for o in all_objs if has_snapshot(o)]
        made = [o for o in all_objs if o.get(MADE_KEY) is not None]
    else:
        owner_names = set()
        for o in objs:
            if o.get(MADE_KEY) is not None:
                if o[MADE_KEY]:
                    owner_names.add(o[MADE_KEY])
            else:
                owner_names.add(o.name)
        owners = [o for o in all_objs if o.name in owner_names and has_snapshot(o)]
        made = [o for o in all_objs if o.get(MADE_KEY) is not None
                and (o[MADE_KEY] in owner_names or o in objs)]
    # forces/domains made by the owners lose their target: delete before restoring
    deleted = _remove_made(made)
    restored = sum(1 for o in owners if restore(o))
    if objs is None:
        if scene.rigidbody_world is not None:
            scene.rigidbody_world.point_cache.frame_end = scene.rigidbody_world.point_cache.frame_end
        coll = bpy.data.collections.get("Mako Sim Assets")
        if coll is not None and not coll.objects:
            bpy.data.collections.remove(coll)
    scene.frame_set(scene.frame_start)
    return restored, deleted


def keep_result(objs):
    """Forget the originals: the current result becomes the part."""
    names = {o.name for o in objs}
    for o in bpy.data.objects:
        if o.get(MADE_KEY) is not None and (o[MADE_KEY] in names or o in objs):
            del o[MADE_KEY]
    n = 0
    for o in objs:
        if has_snapshot(o):
            _drop_snapshot(o)
            n += 1
    return n


def _drop_fresh(objs):
    for o in objs:
        try:
            if has_snapshot(o):
                _drop_snapshot(o)
        except ReferenceError:
            pass


def tracked(execute):
    """Wrap an operator's execute: snapshot the parts it touches, tag everything it creates."""
    def wrapper(self, context):
        sel = list(context.selected_objects)
        act = context.view_layer.objects.active
        fresh = []                            # snapshots made for this call (dropped again if it cancels)
        for o in sel:
            if o.type == 'MESH' or o.type == 'CURVE':
                had = has_snapshot(o)
                snapshot(o)
                if not had and has_snapshot(o):
                    fresh.append(o)
        before = set(bpy.data.objects)
        phys_before = {o.name for o in bpy.data.objects if _has_physics(o)}
        try:
            result = execute(self, context)
        except Exception:
            _drop_fresh(fresh)
            raise
        if 'CANCELLED' in result:
            _drop_fresh(fresh)                # nothing was done: leave no "Mako Orig" copy behind
            return result
        owner = act.name if act is not None and act.name in bpy.data.objects else (sel[0].name if sel else "")
        if owner and owner in bpy.data.objects and bpy.data.objects[owner].get(MADE_KEY) is not None:
            owner = bpy.data.objects[owner][MADE_KEY]
        assets = bpy.data.collections.get("Mako Sim Assets")
        for o in list(bpy.data.objects):
            if o.get("modpro_sim_backup"):
                continue
            if o not in before:
                for k in (ORIG_KEY, "modpro_sim_mat", "modpro_sim_mods", "modpro_sim_live", "modpro_sim_hidden"):
                    if k in o:
                        del o[k]
                is_asset = assets is not None and o.name in assets.objects
                if not (is_asset and o.get(MADE_KEY) == "__assets__") and not o.get(MADE_KEY):
                    mark_made(o, owner)
            elif o in before and o.name not in phys_before and _has_physics(o):
                snapshot(o)
        return result
    wrapper.__name__ = execute.__name__
    wrapper.__doc__ = execute.__doc__
    return wrapper


def _has_physics(o):
    if o.rigid_body is not None or o.rigid_body_constraint is not None:
        return True
    if o.field is not None and o.field.type != 'NONE':
        return True
    return any(m.type in PHYS_MODS for m in getattr(o, "modifiers", ()))


# ---------------------------------------------------------------------------
# Collision shape for hard-surface parts
# ---------------------------------------------------------------------------

SHAPE_FOR_KIND = {'CUBE': 'BOX', 'SPHERE': 'SPHERE', 'CYLINDER': 'CYLINDER'}


def auto_shape(o):
    """Fast primitive shape when the part is one, convex hull when it is nearly convex, real mesh otherwise."""
    s = getattr(o, "modpro", None)
    if s is not None and s.kind in SHAPE_FOR_KIND and s.live:
        hist = getattr(o, "modpro_hist", None)
        if hist is None or len(hist.steps) == 0:
            if s.kind != 'CYLINDER' or abs(getattr(s, "radius_top", s.radius) - s.radius) < 1e-4:
                return SHAPE_FOR_KIND[s.kind]
    if o.type != 'MESH' or not o.data.polygons:
        return 'CONVEX_HULL'
    bm = bmesh.new()
    bm.from_mesh(o.data)
    vol = abs(bm.calc_volume())
    hull = bmesh.new()
    for v in bm.verts:
        hull.verts.new(v.co)
    bm.free()
    if len(hull.verts) < 4:
        hull.free()
        return 'CONVEX_HULL'
    bmesh.ops.convex_hull(hull, input=list(hull.verts))
    hv = abs(hull.calc_volume())
    hull.free()
    if hv < 1e-9:
        return 'CONVEX_HULL'
    return 'CONVEX_HULL' if vol / hv > 0.82 else 'MESH'


def _bounds(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _material(name, color, emission=0.0):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        b = mat.node_tree.nodes.get("Principled BSDF")
        if b:
            b.inputs["Base Color"].default_value = color
            if emission > 0:
                for key in ("Emission Color", "Emission"):
                    if key in b.inputs:
                        b.inputs[key].default_value = color
                        break
                if "Emission Strength" in b.inputs:
                    b.inputs["Emission Strength"].default_value = emission
        mat.diffuse_color = color
    return mat


def _hidden_mesh(name, verts, faces, mat=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    if mat:
        me.materials.append(mat)
    ob = bpy.data.objects.new(name, me)
    coll = bpy.data.collections.get("Mako Sim Assets")
    if coll is None:
        coll = bpy.data.collections.new("Mako Sim Assets")
        bpy.context.scene.collection.children.link(coll)
        coll.hide_render = False
    coll.objects.link(ob)
    ob.hide_set(True)
    ob.hide_render = False
    ob[MADE_KEY] = "__assets__"
    return ob


def _ico(name, r, mat=None):
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=1, radius=r)
    verts = [v.co.copy() for v in bm.verts]
    bm.verts.index_update()
    faces = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return _hidden_mesh(name, verts, faces, mat)


def _box(name, sx, sy, sz, mat=None):
    v = [(x * sx / 2, y * sy / 2, z * sz / 2) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    f = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return _hidden_mesh(name, v, f, mat)


def _grid_plane(context, name, sx, sy, nx, ny, matrix):
    from . import geometry as geo
    verts, faces, _s = geo.plane(sx, sy, nx, ny)
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    context.collection.objects.link(ob)
    ob.matrix_world = matrix
    return ob


def _select_only(context, objs, active=None):
    for o in context.selected_objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    if active is not None or objs:
        context.view_layer.objects.active = active or objs[0]


def _frame_range(scene, end=250):
    if scene.frame_end < end:
        scene.frame_end = end


# ---------------------------------------------------------------------------
# Rigid body
# ---------------------------------------------------------------------------

RB_PRESETS = {
    'ACTIVE': dict(type='ACTIVE', shape='CONVEX_HULL', mass=1.0, friction=0.6, bounce=0.1),
    'PASSIVE': dict(type='PASSIVE', shape='MESH', mass=1.0, friction=0.7, bounce=0.1),
    'BOUNCY': dict(type='ACTIVE', shape='CONVEX_HULL', mass=0.5, friction=0.3, bounce=0.85),
    'HEAVY': dict(type='ACTIVE', shape='CONVEX_HULL', mass=20.0, friction=0.9, bounce=0.0),
}


def pick_shape(context, o, preset_shape):
    mode = getattr(context.window_manager.modpro_ui, "sim_shape", 'AUTO')
    if preset_shape == 'MESH':
        return 'MESH'
    if mode == 'AUTO':
        return auto_shape(o)
    return mode


def add_rigid(context, objs, preset, shape=None):
    p = RB_PRESETS[preset]
    _ensure_world(context.scene)
    for o in objs:
        if o.rigid_body is None:
            _with(o, lambda: bpy.ops.rigidbody.object_add(type=p['type']))
        rb = o.rigid_body
        rb.type = p['type']
        rb.collision_shape = shape or pick_shape(context, o, p['shape'])
        rb.mass = p['mass']
        rb.friction = p['friction']
        rb.restitution = p['bounce']
        rb.collision_margin = 0.0 if rb.collision_shape == 'MESH' else 0.001
        rb.use_margin = True


@guard_poll
class MODPRO_OT_sim_rigid(bpy.types.Operator):
    """Make the selected parts rigid bodies"""
    bl_idname = "modpro.sim_rigid"
    bl_label = "Rigid Body"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Preset", items=[
        ('ACTIVE', "Falls", "Falls and collides"),
        ('PASSIVE', "Ground / Static", "Doesn't move, others collide with it"),
        ('BOUNCY', "Bouncy", "Light and bouncy, like rubber"),
        ('HEAVY', "Heavy", "Heavy, doesn't bounce, like metal or stone")])

    @classmethod
    def description(cls, context, props):
        return {'ACTIVE': "Selected parts fall and collide", 'PASSIVE': "Selected parts stay still as ground/obstacles",
                'BOUNCY': "Light, bouncy parts", 'HEAVY': "Heavy parts that don't bounce"}[props.preset]

    @classmethod
    def poll(cls, context):
        return bool(_meshes(context)) and context.mode == 'OBJECT'

    def execute(self, context):
        add_rigid(context, _meshes(context), self.preset)
        _frame_range(context.scene)
        return {'FINISHED'}


def settle(context, movers, frames=120, floor=True, others=None, blast=None, precise=False):
    """Drop parts, let them settle, freeze where they land. Returns the final matrices.
    others: obstacles (None = every visible mesh). blast: (center, strength) push at the start."""
    scene = context.scene
    rbw = _ensure_world(scene)
    old_quality = (rbw.substeps_per_frame, rbw.solver_iterations)
    if precise:
        rbw.substeps_per_frame = max(rbw.substeps_per_frame, 20)
        rbw.solver_iterations = max(rbw.solver_iterations, 20)
    temp_rb, temp_obj = [], []
    for o in movers:
        if o.rigid_body is None:
            temp_rb.append(o)
    add_rigid(context, [o for o in movers if o.rigid_body is None], 'ACTIVE')
    for o in movers:
        if o.rigid_body.type != 'ACTIVE':
            o.rigid_body.type = 'ACTIVE'
    if others is None:
        others = [o for o in scene.objects if o.type == 'MESH' and o not in movers and o.visible_get()
                  and o.get("modpro_cutter") is None and o.rigid_body is None]
    else:
        others = [o for o in others if o.rigid_body is None]
    add_rigid(context, others, 'PASSIVE')
    temp_rb += others
    if floor:
        lo, _hi = _bounds(movers + others) if others else _bounds(movers)
        z = min(0.0, lo.z) if not others else min(lo.z, 0.0)
        ground = _grid_plane(context, "Mako Temp Floor", 1000, 1000, 1, 1, Matrix.Translation((0, 0, z)))
        add_rigid(context, [ground], 'PASSIVE')
        temp_obj.append(ground)
    start = scene.frame_start
    if blast is not None:
        center, strength = blast
        bpy.ops.object.effector_add(type='FORCE', location=center)
        push = context.view_layer.objects.active
        push.name = "Mako Temp Blast"
        push.field.strength = strength
        push.field.flow = 0.0
        push.field.keyframe_insert("strength", frame=start)
        push.field.strength = 0.0
        push.field.keyframe_insert("strength", frame=start + 4)
        temp_obj.append(push)
    rbw.point_cache.frame_end = max(rbw.point_cache.frame_end, start + frames)
    rbw.point_cache.frame_start = start
    scene.frame_set(start)
    for f in range(start, start + frames + 1):
        scene.frame_set(f)
    finals = {o.name: o.matrix_world.copy() for o in movers}
    for o in temp_rb + [o for o in movers]:
        if o.rigid_body is not None:
            _with(o, lambda: bpy.ops.rigidbody.object_remove())
    for o in temp_obj:
        bpy.data.objects.remove(o)
    rbw.substeps_per_frame, rbw.solver_iterations = old_quality
    scene.frame_set(start)
    for o in movers:
        o.matrix_world = finals[o.name]
    return finals


@guard_poll
class MODPRO_OT_sim_settle(bpy.types.Operator):
    """Drop the selected parts and let them settle naturally on the ground and other parts, then freeze them"""
    bl_idname = "modpro.sim_settle"
    bl_label = "Drop & Settle"
    bl_options = {'REGISTER', 'UNDO'}

    frames: IntProperty(name="Frames", default=120, min=10, max=1000)
    floor: BoolProperty(name="Floor", default=True, description="Add an invisible floor at Z = 0 while simulating")

    @classmethod
    def poll(cls, context):
        return bool(_meshes(context)) and context.mode == 'OBJECT'

    def execute(self, context):
        movers = _meshes(context)
        settle(context, movers, self.frames, self.floor)
        _select_only(context, movers)
        self.report({'INFO'}, f"{len(movers)} part(s) settled")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Soft body & collision
# ---------------------------------------------------------------------------

SOFT_PRESETS = {
    'JELLY': dict(pull=0.6, push=0.6, bend=0.4, damping=0.5, mass=1.0, friction=0.5),
    'RUBBER': dict(pull=0.95, push=0.95, bend=4.0, damping=5.0, mass=1.0, friction=0.8),
    'DOUGH': dict(pull=0.3, push=0.3, bend=0.1, damping=20.0, mass=2.0, friction=4.0),
}


def add_collision(objs, thickness=0.02):
    for o in objs:
        m = next((m for m in o.modifiers if m.type == 'COLLISION'), None) or o.modifiers.new("Collision", 'COLLISION')
        o.collision.thickness_outer = thickness
        o.collision.use_culling = True


class MODPRO_OT_sim_soft(bpy.types.Operator):
    """Soft body: the selected parts wobble and squish when they hit things"""
    bl_idname = "modpro.sim_soft"
    bl_label = "Soft Body"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Preset", items=[('JELLY', "Jelly", ""), ('RUBBER', "Rubber", ""), ('DOUGH', "Dough", "")])

    @classmethod
    def poll(cls, context):
        return bool(_meshes(context)) and context.mode == 'OBJECT'

    def execute(self, context):
        p = SOFT_PRESETS[self.preset]
        objs = _meshes(context)
        for o in objs:
            m = next((m for m in o.modifiers if m.type == 'SOFT_BODY'), None) or o.modifiers.new("Soft Body", 'SOFT_BODY')
            sb = o.soft_body
            sb.use_goal = False
            sb.use_edges = True
            sb.pull, sb.push, sb.bend = p['pull'], p['push'], p['bend']
            sb.damping = p['damping']
            sb.mass = p['mass']
            sb.friction = p['friction']
            sb.use_self_collision = True
            sb.use_stiff_quads = True
        others = [o for o in context.scene.objects if o.type == 'MESH' and o not in objs and o.visible_get()
                  and o.get("modpro_cutter") is None]
        add_collision(others)
        _frame_range(context.scene)
        return {'FINISHED'}


class MODPRO_OT_sim_collider(bpy.types.Operator):
    """Cloth, soft bodies and particles bounce off the selected parts"""
    bl_idname = "modpro.sim_collider"
    bl_label = "Make Collider"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(_meshes(context)) and context.mode == 'OBJECT'

    def execute(self, context):
        add_collision(_meshes(context))
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Cloth: flag, drape, inflate
# ---------------------------------------------------------------------------

CLOTH = {
    'SILK': dict(quality=6, mass=0.15, air=1.0, tension=5, compression=5, shear=5, bending=0.05),
    'COTTON': dict(quality=6, mass=0.3, air=1.0, tension=15, compression=15, shear=15, bending=0.5),
    'LEATHER': dict(quality=8, mass=0.4, air=1.0, tension=80, compression=80, shear=80, bending=150),
    'RUBBER': dict(quality=8, mass=0.3, air=1.0, tension=15, compression=15, shear=15, bending=25),
}


def add_cloth(o, kind='COTTON', pin_group=None, self_collision=True, pressure=0.0):
    p = CLOTH[kind]
    m = next((m for m in o.modifiers if m.type == 'CLOTH'), None) or o.modifiers.new("Cloth", 'CLOTH')
    st = m.settings
    st.quality = p['quality']
    st.mass = p['mass']
    st.air_damping = p['air']
    st.tension_stiffness = p['tension']
    st.compression_stiffness = p['compression']
    st.shear_stiffness = p['shear']
    st.bending_stiffness = p['bending']
    if pin_group:
        st.vertex_group_mass = pin_group
    cs = m.collision_settings
    cs.use_collision = True
    cs.use_self_collision = self_collision
    cs.distance_min = 0.005
    cs.self_distance_min = 0.005
    if pressure:
        st.use_pressure = True
        st.uniform_pressure_force = pressure
        st.effector_weights.gravity = 0.0
    return m


FLAG_WIND_SCALE = 600.0
FLAG_TURB_RATIO = 0.1


def make_flag(context, obj=None, kind='SILK', wind_strength=8.0):
    # wind_strength is the friendly 0-20 scale of the panel; cloth needs thousands in Blender units
    field_strength = wind_strength * FLAG_WIND_SCALE
    """A pinned flag waving in the wind. Uses the selected plane, or creates one at the 3D cursor."""
    scene = context.scene
    if obj is None:
        m = Matrix.Translation(scene.cursor.location + Vector((0, 0, 1.5))) @ Matrix.Rotation(radians(90), 4, 'X')
        obj = _grid_plane(context, "Flag", 2.0, 1.2, 40, 24, m)
        obj.data.materials.append(_material("Mako Flag", (0.85, 0.12, 0.12, 1)))
        new_flag = True
    else:
        new_flag = False
    xs = [v.co.x for v in obj.data.vertices]
    xmin = min(xs)
    span = (max(xs) - xmin) or 1.0
    vg = obj.vertex_groups.get("Pin") or obj.vertex_groups.new(name="Pin")
    vg.add([v.index for v in obj.data.vertices if v.co.x - xmin < span * 0.01], 1.0, 'REPLACE')
    add_cloth(obj, kind, pin_group="Pin", self_collision=False)
    if new_flag:
        base = scene.cursor.location
        top = obj.matrix_world @ Vector((xmin, 0, 0))
        me = bpy.data.meshes.new("Flag Pole")
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=0.035, radius2=0.035, depth=top.z - base.z + 0.65)
        bm.to_mesh(me)
        bm.free()
        pole = bpy.data.objects.new("Flag Pole", me)
        context.collection.objects.link(pole)
        pole.location = (top.x - 0.04, top.y, base.z + (top.z - base.z + 0.65) / 2)
        pole.data.materials.append(_material("Mako Pole", (0.6, 0.6, 0.62, 1)))
        for f in pole.data.polygons:
            f.use_smooth = True
        obj["modpro_pole"] = pole.name
    # wind blowing along the cloth's +X, with gusts
    mw = obj.matrix_world
    xdir = (mw.to_3x3() @ Vector((1, 0, 0))).normalized()
    start = mw @ Vector((xmin, 0, 0)) - xdir * 1.0
    wind = add_force(context, 'WIND', start, xdir, field_strength)
    wind.field.noise = 2.0
    wind.field.flow = 0.0
    # the flag's wind only blows around the flag, not on every cloth in the scene
    reach = span * obj.matrix_world.to_scale().x + 1.5
    wind.field.use_max_distance = True
    wind.field.distance_max = reach
    turb = add_force(context, 'TURBULENCE', mw.translation, xdir, field_strength * FLAG_TURB_RATIO)
    turb.field.size = 0.8
    turb.field.noise = 1.0
    turb.field.use_max_distance = True
    turb.field.distance_max = reach * 0.75
    _frame_range(scene)
    return obj, wind


def make_drape(context, targets, kind='COTTON', res=60):
    lo, hi = _bounds(targets)
    size = max(hi.x - lo.x, hi.y - lo.y) * 1.6
    c = (lo + hi) / 2
    m = Matrix.Translation((c.x, c.y, hi.z + size * 0.15))
    sheet = _grid_plane(context, "Drape", size, size, res, res, m)
    sheet.data.materials.append(_material("Mako Cloth", (0.75, 0.7, 0.6, 1)))
    add_cloth(sheet, kind)
    add_collision(targets, 0.01)
    _frame_range(context.scene)
    return sheet


def make_inflate(context, o, pressure=6.0, kind='RUBBER', levels=3):
    if len(o.data.polygons) < 200 and not any(m.type == 'SUBSURF' for m in o.modifiers):
        sd = o.modifiers.new("Inflate Detail", 'SUBSURF')
        sd.subdivision_type = 'SIMPLE'
        sd.levels = levels
        sd.render_levels = levels
        # cloth after subdivision
    m = add_cloth(o, kind, self_collision=False, pressure=pressure)
    names = [x.name for x in o.modifiers]
    o.modifiers.move(names.index(m.name), len(names) - 1)
    m.settings.shrink_min = 0.0
    _frame_range(context.scene)
    return m


class MODPRO_OT_sim_cloth(bpy.types.Operator):
    """Cloth presets: flag in the wind, drape a sheet over parts, or inflate a part like a cushion"""
    bl_idname = "modpro.sim_cloth"
    bl_label = "Cloth"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Kind", items=[('FLAG', "Flag", ""), ('DRAPE', "Drape", ""), ('INFLATE', "Inflate", "")])
    fabric: EnumProperty(name="Fabric", default='COTTON', items=[
        ('SILK', "Silk", ""), ('COTTON', "Cotton", ""), ('LEATHER', "Leather", ""), ('RUBBER', "Rubber", "")])
    strength: FloatProperty(name="Wind / Pressure", default=0.0, min=0.0,
                            description="Wind strength for flags, pressure for inflate (0 = preset)")

    @classmethod
    def description(cls, context, props):
        return {'FLAG': "A flag pinned on one side, waving in the wind (uses the selected plane or makes one)",
                'DRAPE': "A sheet falls over the selected parts and settles on them",
                'INFLATE': "The selected part inflates like a cushion or pillow (uses cloth pressure)"}[props.kind]

    def invoke(self, context, event):
        self.fabric = context.window_manager.modpro_ui.sim_fabric
        return self.execute(context)

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        objs = _meshes(context)
        if self.kind == 'FLAG':
            plane = next((o for o in objs if o.dimensions.z < 1e-4 or min(o.dimensions) < 1e-4), None)
            flag, _w = make_flag(context, plane, self.fabric, self.strength or 8.0)
            _select_only(context, [flag])
        elif self.kind == 'DRAPE':
            if not objs:
                self.report({'WARNING'}, "Select the parts the cloth should fall on")
                return {'CANCELLED'}
            sheet = make_drape(context, objs, self.fabric)
            _select_only(context, [sheet])
        else:
            if not objs:
                self.report({'WARNING'}, "Select the part to inflate")
                return {'CANCELLED'}
            for o in objs:
                make_inflate(context, o, self.strength or 6.0, self.fabric)
        context.scene.frame_set(context.scene.frame_start)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Forces
# ---------------------------------------------------------------------------

FORCE_DEFAULTS = {'WIND': 6.0, 'TURBULENCE': 4.0, 'VORTEX': 3.0, 'FORCE': 20.0, 'DRAG': 1.0}


def add_force(context, kind, location, direction, strength=None):
    prev_sel = list(context.selected_objects)
    prev_act = context.view_layer.objects.active
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.object.effector_add(type=kind, location=location)
    ob = context.view_layer.objects.active
    ob.name = f"{kind.title()} Force"
    ob.empty_display_size = 1.0
    for o in context.selected_objects:
        o.select_set(False)
    for o in prev_sel:
        o.select_set(True)
    context.view_layer.objects.active = prev_act
    ob.field.strength = FORCE_DEFAULTS[kind] if strength is None else strength
    rot = Vector((0, 0, 1)).rotation_difference(direction.normalized() if direction.length else Vector((0, 0, 1)))
    ob.matrix_world = Matrix.Translation(location) @ rot.to_matrix().to_4x4()
    return ob


class MODPRO_OT_sim_force(bpy.types.Operator):
    """Add a force at the 3D cursor, aimed at the selected parts"""
    bl_idname = "modpro.sim_force"
    bl_label = "Force"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Kind", items=[('WIND', "Wind", "Blows in one direction"),
                              ('TURBULENCE', "Turbulence", "Random gusts and swirls"),
                              ('VORTEX', "Vortex", "Spins things around"),
                              ('FORCE', "Explode", "Pushes everything away from a point"),
                              ('DRAG', "Air Drag", "Slows things down")])

    @classmethod
    def description(cls, context, props):
        return {'WIND': "Wind blowing toward the selected parts", 'TURBULENCE': "Random gusts and swirls",
                'VORTEX': "A spinning force (tornado)", 'FORCE': "Pushes everything away from the cursor (blast)",
                'DRAG': "Air resistance that slows things down"}[props.kind]

    def execute(self, context):
        loc = context.scene.cursor.location.copy()
        objs = _meshes(context)
        if objs:
            lo, hi = _bounds(objs)
            target = (lo + hi) / 2
            if (target - loc).length < 1e-4:
                loc = target - Vector((max(hi - lo) * 1.5 + 1, 0, 0))
            direction = target - loc
        else:
            direction = Vector((1, 0, 0))
        f = add_force(context, self.kind, loc, direction)
        if self.kind == 'FORCE':
            f.field.strength = 20.0  # positive pushes away
        _select_only(context, [f])
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Particles
# ---------------------------------------------------------------------------

def add_particles(context, emitter, preset, item=None):
    mod = emitter.modifiers.new(f"{preset.title()}", 'PARTICLE_SYSTEM')
    psys = emitter.particle_systems[-1]
    ps = psys.settings
    ps.name = f"Mako {preset.title()}"
    scene = context.scene
    dims = max(max(emitter.dimensions), 1e-3)
    ps.frame_start = scene.frame_start
    ps.frame_end = scene.frame_start + 60
    if preset == 'SPARKS':
        ps.count = 600
        ps.lifetime = 30
        ps.lifetime_random = 0.5
        ps.normal_factor = 3.0
        ps.factor_random = 2.0
        ps.render_type = 'OBJECT'
        ps.instance_object = _ico("Spark", 0.015, _material("Mako Spark", (1.0, 0.45, 0.05, 1), 12.0))
        ps.particle_size = 1.0
        ps.size_random = 0.6
    elif preset == 'DUST':
        ps.count = 2000
        ps.frame_end = scene.frame_start + 200
        ps.lifetime = 250
        ps.normal_factor = 0.05
        ps.brownian_factor = 0.2
        ps.effector_weights.gravity = 0.02
        ps.render_type = 'OBJECT'
        ps.instance_object = _ico("Dust", 0.004, _material("Mako Dust", (0.8, 0.75, 0.65, 1)))
        ps.size_random = 0.8
    elif preset == 'RAIN':
        ps.count = 4000
        ps.frame_end = scene.frame_end
        ps.lifetime = 60
        ps.emit_from = 'FACE'
        ps.normal_factor = -6.0
        ps.render_type = 'OBJECT'
        ps.instance_object = _box("Raindrop", 0.006, 0.006, 0.12, _material("Mako Water", (0.6, 0.75, 0.9, 1)))
        ps.use_rotations = True
        ps.rotation_mode = 'VEL'
        ps.use_dynamic_rotation = False
    elif preset == 'DEBRIS':
        ps.count = 120
        ps.frame_end = scene.frame_start + 5
        ps.lifetime = scene.frame_end
        ps.normal_factor = 4.0
        ps.factor_random = 3.0
        ps.use_rotations = True
        ps.rotation_factor_random = 1.0
        ps.angular_velocity_mode = 'RAND'
        ps.angular_velocity_factor = 4.0
        ps.use_dynamic_rotation = True
        coll = bpy.data.collections.get("Mako Debris")
        if coll is None:
            coll = bpy.data.collections.new("Mako Debris")
            mat = _material("Mako Debris", (0.45, 0.42, 0.4, 1))
            for i, (sx, sy, sz) in enumerate(((0.08, 0.06, 0.05), (0.05, 0.05, 0.03), (0.1, 0.04, 0.04))):
                b = _box(f"Debris {i + 1}", sx, sy, sz, mat)
                coll.objects.link(b)
            coll.objects.link(_ico("Debris 4", 0.04, mat))
        ps.render_type = 'COLLECTION'
        ps.instance_collection = coll
        ps.use_collection_pick_random = True
        ps.size_random = 0.7
    else:  # SCATTER (static, for modeling)
        ps.type = 'HAIR'
        ps.use_advanced_hair = True
        ps.count = 40
        ps.hair_length = dims * 0.05
        ps.render_type = 'OBJECT'
        ps.instance_object = item
        ps.particle_size = 1.0
        ps.size_random = 0.4
        ps.use_rotations = True
        ps.rotation_mode = 'NOR'
        ps.phase_factor_random = 2.0
        ps.use_rotation_instance = True
        psys.seed = 7
    return psys


class MODPRO_OT_sim_particles(bpy.types.Operator):
    """Particle presets on the selected part"""
    bl_idname = "modpro.sim_particles"
    bl_label = "Particles"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Preset", items=[('SPARKS', "Sparks", ""), ('DUST', "Dust", ""), ('RAIN', "Rain", ""),
                                ('DEBRIS', "Debris", ""), ('SCATTER', "Scatter", "")])
    count: IntProperty(name="Count", default=0, min=0, description="0 = preset")

    @classmethod
    def description(cls, context, props):
        return {'SPARKS': "Hot glowing sparks shooting out of the selected part",
                'DUST': "Fine dust floating around the selected part",
                'RAIN': "Rain falling (from a cloud plane above the selection)",
                'DEBRIS': "Chunks blasting out of the selected part and falling",
                'SCATTER': "Scatter copies of a part over the surface (select the item, then the surface last)"
                }[props.preset]

    def execute(self, context):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        objs = _meshes(context)
        scene = context.scene
        if self.preset == 'RAIN':
            if objs:
                lo, hi = _bounds(objs)
                c, size = (lo + hi) / 2, max(hi.x - lo.x, hi.y - lo.y) * 2 + 2
                z = hi.z + size * 0.5
            else:
                c, size, z = scene.cursor.location, 10.0, scene.cursor.location.z + 6
            cloud = _grid_plane(context, "Rain Cloud", size, size, 1, 1, Matrix.Translation((c.x, c.y, z)))
            cloud.display_type = 'WIRE'
            cloud.hide_render = True
            psys = add_particles(context, cloud, 'RAIN')
            add_collision(objs)
            _select_only(context, [cloud])
        else:
            if not objs:
                self.report({'WARNING'}, "Select a part to emit from")
                return {'CANCELLED'}
            active = context.active_object if context.active_object in objs else objs[0]
            item = None
            if self.preset == 'SCATTER':
                items = [o for o in objs if o != active]
                item = items[0] if items else None
                if item is None:
                    from .operators import create_primitive
                    item = create_primitive(context, 'RIVET', name="Scatter Item")
                    item.hide_set(True)
                    context.view_layer.objects.active = active
            psys = add_particles(context, active, self.preset, item)
            if self.preset in {'DEBRIS', 'SPARKS'}:
                add_collision([o for o in scene.objects if o.type == 'MESH' and o != active and o.visible_get()
                               and o.get("modpro_cutter") is None and not o.particle_systems])
            _select_only(context, [active])
        if self.count:
            psys.settings.count = self.count
        _frame_range(scene)
        scene.frame_set(scene.frame_start)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Fire & smoke
# ---------------------------------------------------------------------------

class MODPRO_OT_sim_fire(bpy.types.Operator):
    """Fire and/or smoke coming out of the selected parts (creates the smoke domain around them)"""
    bl_idname = "modpro.sim_fire"
    bl_label = "Fire & Smoke"
    bl_options = {'REGISTER', 'UNDO'}

    style: EnumProperty(name="Style", items=[('FIRE', "Fire", ""), ('SMOKE', "Smoke", ""), ('BOTH', "Fire + Smoke", "")])
    resolution: IntProperty(name="Detail", default=64, min=16, max=512,
                            description="Domain resolution: higher = more detail, slower")

    @classmethod
    def poll(cls, context):
        return bool(_meshes(context)) and context.mode == 'OBJECT'

    def invoke(self, context, event):
        self.resolution = context.window_manager.modpro_ui.sim_resolution
        return self.execute(context)

    def execute(self, context):
        flow_type = {'FIRE': 'FIRE', 'SMOKE': 'SMOKE', 'BOTH': 'BOTH'}[self.style]
        fresh, existing = [], []
        for o in _meshes(context):
            m = o.modifiers.get("Fluid")
            if m is not None and m.fluid_type == 'FLOW':
                m.flow_settings.flow_type = flow_type
                existing.append(o)
            elif m is None:
                fresh.append(o)
        if not fresh and not existing:
            self.report({'WARNING'}, "Select parts that are not already a fire/smoke domain")
            return {'CANCELLED'}
        domains = [o for o in bpy.data.objects
                   if o.modifiers.get("Fluid") and o.modifiers["Fluid"].fluid_type == 'DOMAIN'] if existing else []
        if fresh:
            sel = list(context.selected_objects)
            for o in sel:
                if o not in fresh:
                    o.select_set(False)
            context.view_layer.objects.active = fresh[0]
            before = set(bpy.data.objects)
            bpy.ops.object.quick_smoke(style=self.style)
            domains += [o for o in bpy.data.objects if o not in before]
            for o in sel:
                o.select_set(True)
        for d in domains:
            m = d.modifiers.get("Fluid")
            if m and m.fluid_type == 'DOMAIN':
                ds = m.domain_settings
                ds.resolution_max = self.resolution
                ds.use_adaptive_domain = True
                ds.cache_frame_end = context.scene.frame_end
                ds.use_noise = False
                d.name = "Fire Domain" if self.style != 'SMOKE' else "Smoke Domain"
        _frame_range(context.scene)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Playback, bake, freeze, clear
# ---------------------------------------------------------------------------

class MODPRO_OT_sim_fluid_bake(bpy.types.Operator):
    """Bake the fire/smoke of the selected domain (can take a while)"""
    bl_idname = "modpro.sim_fluid_bake"
    bl_label = "Bake Fire/Smoke Domain"

    clear: BoolProperty(name="Clear", default=False)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        m = o.modifiers.get("Fluid") if o else None
        return m is not None and m.fluid_type == 'DOMAIN'

    def execute(self, context):
        if self.clear:
            bpy.ops.fluid.free_all()
        else:
            bpy.ops.fluid.bake_all()
        return {'FINISHED'}


class MODPRO_OT_sim_play(bpy.types.Operator):
    """Play / pause the simulation"""
    bl_idname = "modpro.sim_play"
    bl_label = "Play"

    def execute(self, context):
        bpy.ops.screen.animation_play()
        return {'FINISHED'}


class MODPRO_OT_sim_reset(bpy.types.Operator):
    """Stop and go back to the first frame"""
    bl_idname = "modpro.sim_reset"
    bl_label = "Reset"

    def execute(self, context):
        if context.screen and context.screen.is_animation_playing:
            bpy.ops.screen.animation_cancel(restore_frame=False)
        context.scene.frame_set(context.scene.frame_start)
        return {'FINISHED'}


class MODPRO_OT_sim_bake(bpy.types.Operator):
    """Bake all simulations so they play back smoothly (or clear the bake)"""
    bl_idname = "modpro.sim_bake"
    bl_label = "Bake"
    bl_options = {'REGISTER'}

    clear: BoolProperty(name="Clear", default=False)

    def execute(self, context):
        if self.clear:
            bpy.ops.ptcache.free_bake_all()
        else:
            bpy.ops.ptcache.bake_all(bake=True)
        return {'FINISHED'}


def freeze(context, objs):
    """Turn the current frame of the simulation into normal geometry/transforms."""
    done = 0
    for o in objs:
        if o.rigid_body is not None:
            mw = o.matrix_world.copy()
            _with(o, lambda: bpy.ops.rigidbody.object_remove())
            o.matrix_world = mw
            done += 1
        if o.type != 'MESH':
            continue
        if o.particle_systems:
            before = set(bpy.data.objects)
            _with(o, lambda: bpy.ops.object.duplicates_make_real())
            new = [x for x in bpy.data.objects if x not in before]
            for m in [m for m in o.modifiers if m.type == 'PARTICLE_SYSTEM']:
                o.modifiers.remove(m)
            done += 1 if new else 0
        names = [m.name for m in o.modifiers]
        last = max((i for i, m in enumerate(o.modifiers) if m.type in {'CLOTH', 'SOFT_BODY'}), default=-1)
        if last >= 0:
            o.modpro.live = False
            for name in names[:last + 1]:
                m = o.modifiers.get(name)
                if m is None:
                    continue
                if m.type == 'COLLISION':
                    o.modifiers.remove(m)
                    continue
                _with(o, lambda n=name: bpy.ops.object.modifier_apply(modifier=n))
            done += 1
    return done


class MODPRO_OT_sim_freeze(bpy.types.Operator):
    """Freeze the simulation at this frame: cloth, soft bodies, rigid bodies and scattered particles become normal parts"""
    bl_idname = "modpro.sim_freeze"
    bl_label = "Freeze"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects) and context.mode == 'OBJECT'

    def execute(self, context):
        n = freeze(context, list(context.selected_objects))
        self.report({'INFO'}, f"Frozen: {n}" if n else "Nothing to freeze in the selection")
        return {'FINISHED'}


def clear_physics(objs):
    for o in objs:
        if o.rigid_body is not None:
            _with(o, lambda: bpy.ops.rigidbody.object_remove())
        for m in [m for m in o.modifiers if m.type in PHYS_MODS]:
            o.modifiers.remove(m)
        if o.field and o.field.type != 'NONE':
            o.field.type = 'NONE'


class MODPRO_OT_sim_clear(bpy.types.Operator):
    """Remove all physics from the selected parts"""
    bl_idname = "modpro.sim_clear"
    bl_label = "Clear Physics"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects) and context.mode == 'OBJECT'

    def execute(self, context):
        clear_physics(list(context.selected_objects))
        return {'FINISHED'}


class MODPRO_OT_sim_reset_geo(bpy.types.Operator):
    """Remove every simulation from the parts and bring back their original geometry and place"""
    bl_idname = "modpro.sim_reset_geo"
    bl_label = "Reset Geometry"
    bl_options = {'REGISTER', 'UNDO'}

    scope: EnumProperty(name="Scope", items=[('SELECTED', "Selected", "Reset the selected parts (and what their simulation created)"),
                               ('ALL', "All", "Reset every simulated part in the file")])

    @classmethod
    def description(cls, context, props):
        if props.scope == 'ALL':
            return "Reset everything: delete what simulations created and restore every part to how it was"
        return "Reset the selected parts: delete what their simulation created and restore their original shape"

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        objs = None if self.scope == 'ALL' else list(context.selected_objects)
        if objs is not None and not objs:
            self.report({'WARNING'}, "Select the parts to reset")
            return {'CANCELLED'}
        restored, deleted = reset_geometry(context, objs)
        if not restored and not deleted:
            self.report({'INFO'}, "Nothing to reset")
        else:
            self.report({'INFO'}, f"Restored {restored} part(s), removed {deleted} simulation object(s)")
        return {'FINISHED'}


class MODPRO_OT_sim_keep(bpy.types.Operator):
    """Keep the current result: forget the saved originals of the selected parts (Reset won't bring them back)"""
    bl_idname = "modpro.sim_keep"
    bl_label = "Keep Result"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects) and context.mode == 'OBJECT'

    def execute(self, context):
        n = keep_result(list(context.selected_objects))
        self.report({'INFO'}, f"Kept {n} part(s)")
        return {'FINISHED'}


classes = (MODPRO_OT_sim_rigid, MODPRO_OT_sim_settle, MODPRO_OT_sim_soft, MODPRO_OT_sim_collider,
           MODPRO_OT_sim_cloth, MODPRO_OT_sim_force, MODPRO_OT_sim_particles, MODPRO_OT_sim_fire,
           MODPRO_OT_sim_fluid_bake, MODPRO_OT_sim_play, MODPRO_OT_sim_reset, MODPRO_OT_sim_bake, MODPRO_OT_sim_freeze, MODPRO_OT_sim_clear,
           MODPRO_OT_sim_reset_geo, MODPRO_OT_sim_keep)

TRACKED = (MODPRO_OT_sim_rigid, MODPRO_OT_sim_settle, MODPRO_OT_sim_soft, MODPRO_OT_sim_collider,
           MODPRO_OT_sim_cloth, MODPRO_OT_sim_force, MODPRO_OT_sim_particles, MODPRO_OT_sim_fire,
           MODPRO_OT_sim_freeze)
for _c in TRACKED:
    if not getattr(_c.execute, "_modpro_tracked", False):
        _c.execute = tracked(_c.execute)
        _c.execute._modpro_tracked = True


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
