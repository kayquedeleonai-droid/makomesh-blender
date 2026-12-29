# Mako Mesh — SDF Blend: model like clay with signed distance fields
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""SDF Blend: model like clay. Parts are turned into signed distance fields, added or subtracted, blended with
smooth fillets and meshed again — live: move a part and the blend follows. Materials follow the nearest part.

Built on Blender's own SDF grid nodes (Mesh to SDF Grid, SDF Grid Boolean, Fillet, Mean, Grid to Mesh).

Preview while moving: while a part is moved / scaled / rotated (G R S, the gizmo), a setting is dragged or a part
is added, the viewport works with a coarser voxel (the hidden "Preview Scale" input, picked so an update stays
quick), and once you let go — or nothing changed for IDLE seconds — the real result is computed once. Render
(Is Viewport), Apply, export and save always get the real result."""

import time
import bpy
from bpy.props import BoolProperty, EnumProperty
from mathutils import Vector

from .nature import S, _math, _new_group, get_input, set_input

GROUP = "Mako SDF Blend"
SLOTS = 8
HOLDER_KEY = "modpro_sdf"
MERGE_K = 0.5          # preview only: the parts' vertices closer than this many voxels are welded first


PREVIEW = "Preview Scale"     # hidden input: the viewport works this many times coarser while you move a part


def has_preview(g):
    return g is not None and any(getattr(it, "name", "") == PREVIEW for it in g.interface.items_tree)


def sdf_group():
    g = bpy.data.node_groups.get(GROUP)
    if g is not None and has_preview(g):
        return g
    if g is not None:                 # an older file: keep it for its blends until they are moved to the new one
        g.name = GROUP + " v1"
    ins = []
    for i in range(1, SLOTS + 1):
        ins.append((f"Part {i}", 'NodeSocketObject', None, None, None, ""))
        ins.append((f"Subtract {i}", 'NodeSocketBool', False, None, None, "Carve this part out"))
    ins += [
        ("Voxel Size", 'NodeSocketFloat', 0.02, 0.0005, None, "Detail: smaller = finer and slower"),
        ("Blend", 'NodeSocketFloat', 0.05, 0.0, None, "Radius of the rounded joins between parts"),
        ("Fillet Passes", 'NodeSocketInt', 2, 0, 64, "Extra rounding of inner corners (in voxels)"),
        ("Smooth", 'NodeSocketInt', 0, 0, 32, "Soften everything, edges too"),
        ("Grow", 'NodeSocketFloat', 0.0, None, None, "Make the result thicker (+) or thinner (−)"),
        ("Adaptivity", 'NodeSocketFloat', 0.0, 0.0, 1.0, "Fewer faces on flat areas"),
        (PREVIEW, 'NodeSocketFloat', 1.0, 1.0, 64.0, "Set by Mako while you move a part: the viewport works this "
         "many times coarser (render always uses 1)"),
    ]
    g = _new_group(GROUP, ins)
    for it in g.interface.items_tree:
        if getattr(it, "name", "") == PREVIEW and hasattr(it, "hide_in_modifier"):
            it.hide_in_modifier = True
    for s in list(g.interface.items_tree):   # snapshot: changing items while iterating crashes 4.4
        if s.name in {"Voxel Size", "Grow", "Blend"} and hasattr(s, "subtype"):
            s.subtype = 'DISTANCE'
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    # preview: in the viewport only, the voxel is Preview Scale times bigger (1 = the real result, exactly)
    isv = N.new('GeometryNodeIsViewport')
    pf = _math(g, 'SUBTRACT', _math(g, 'MAXIMUM', S(gi.outputs, PREVIEW), 1.0), 1.0)
    f = _math(g, 'ADD', 1.0, _math(g, 'MULTIPLY', pf, isv.outputs[0]))
    vox = _math(g, 'MULTIPLY', S(gi.outputs, "Voxel Size"), f)

    def per_f(sock):                  # passes counted in voxels: as many fewer as the voxel is bigger
        n = N.new('FunctionNodeFloatToInt')
        n.rounding_mode = 'CEILING'
        L.new(_math(g, 'DIVIDE', sock, f), n.inputs[0])
        return n.outputs[0]
    # Blender's Mesh to SDF Grid comes back empty for voxels under ~0.03: work in a scaled-up space
    # preview only: weld the parts' vertices closer than half a voxel first. Mesh to SDF costs per triangle, and a
    # dense part has many triangles inside one coarse voxel; the real result (Preview Scale 1) skips this
    is_prev = _math(g, 'GREATER_THAN', f, 1.0001)
    merge_d = _math(g, 'MULTIPLY', vox, MERGE_K)
    k = _math(g, 'MAXIMUM', _math(g, 'DIVIDE', 0.06, vox), 1.0)
    vox_k = _math(g, 'MULTIPLY', vox, k)
    kvec = N.new('ShaderNodeCombineXYZ')
    for i in range(3):
        L.new(k, kvec.inputs[i])
    inv_k = _math(g, 'DIVIDE', 1.0, k)
    ivec = N.new('ShaderNodeCombineXYZ')
    for i in range(3):
        L.new(inv_k, ivec.inputs[i])
    reach = _math(g, 'MAXIMUM', S(gi.outputs, "Blend"), _math(g, 'ABSOLUTE', S(gi.outputs, "Grow")))
    band_f = _math(g, 'ADD', _math(g, 'CEIL', _math(g, 'DIVIDE', reach, vox)), 3.0)
    band = N.new('FunctionNodeFloatToInt')
    band.rounding_mode = 'CEILING'
    L.new(_math(g, 'MINIMUM', band_f, 64.0), band.inputs[0])
    union = N.new('GeometryNodeSDFGridBoolean')
    union.operation = 'UNION'
    subs = N.new('GeometryNodeSDFGridBoolean')
    subs.operation = 'UNION'
    parts_join = N.new('GeometryNodeJoinGeometry')
    for i in range(1, SLOTS + 1):
        oi = N.new('GeometryNodeObjectInfo')
        oi.transform_space = 'RELATIVE'
        L.new(S(gi.outputs, f"Part {i}"), oi.inputs["Object"])
        realized = N.new('GeometryNodeRealizeInstances')
        L.new(S(oi.outputs, "Geometry"), realized.inputs[0])
        weld = N.new('GeometryNodeMergeByDistance')
        L.new(realized.outputs[0], weld.inputs["Geometry"])
        L.new(merge_d, S(weld.inputs, "Distance"))
        real = N.new('GeometryNodeSwitch')
        real.input_type = 'GEOMETRY'
        L.new(is_prev, real.inputs["Switch"])
        L.new(realized.outputs[0], real.inputs["False"])
        L.new(weld.outputs[0], real.inputs["True"])
        L.new(real.outputs[0], parts_join.inputs[0])
        for want_sub, target in ((False, union), (True, subs)):
            sw = N.new('GeometryNodeSwitch')
            sw.input_type = 'GEOMETRY'
            flag = S(gi.outputs, f"Subtract {i}")
            if want_sub:
                L.new(flag, sw.inputs["Switch"])
                L.new(real.outputs[0], sw.inputs["True"])
            else:
                L.new(flag, sw.inputs["Switch"])
                L.new(real.outputs[0], sw.inputs["False"])
            up = N.new('GeometryNodeTransform')
            L.new(sw.outputs[0], up.inputs["Geometry"])
            L.new(kvec.outputs[0], S(up.inputs, "Scale"))
            m2s = N.new('GeometryNodeMeshToSDFGrid')
            L.new(up.outputs[0], m2s.inputs["Mesh"])
            L.new(vox_k, m2s.inputs["Voxel Size"])
            L.new(band.outputs[0], m2s.inputs["Band Width"])
            L.new(m2s.outputs[0], target.inputs["Grid 2"])
    diff = N.new('GeometryNodeSDFGridBoolean')
    diff.operation = 'DIFFERENCE'
    L.new(union.outputs[0], diff.inputs["Grid 1"])
    L.new(subs.outputs[0], diff.inputs["Grid 2"])
    # blend: grow then shrink by the radius (an SDF "closing"): inner corners between parts get rounded
    rk = _math(g, 'MULTIPLY', S(gi.outputs, "Blend"), k)
    grow1 = N.new('GeometryNodeSDFGridOffset')
    L.new(diff.outputs[0], grow1.inputs["Grid"])
    L.new(rk, grow1.inputs["Distance"])
    shrink1 = N.new('GeometryNodeSDFGridOffset')
    L.new(grow1.outputs[0], shrink1.inputs["Grid"])
    L.new(_math(g, 'MULTIPLY', rk, -1.0), shrink1.inputs["Distance"])
    fil = N.new('GeometryNodeSDFGridFillet')
    L.new(shrink1.outputs[0], fil.inputs["Grid"])
    L.new(per_f(S(gi.outputs, "Fillet Passes")), fil.inputs["Iterations"])
    mean = N.new('GeometryNodeSDFGridMean')
    L.new(fil.outputs[0], mean.inputs["Grid"])
    mean.inputs["Width"].default_value = 1
    L.new(per_f(S(gi.outputs, "Smooth")), mean.inputs["Iterations"])
    off = N.new('GeometryNodeSDFGridOffset')
    L.new(mean.outputs[0], off.inputs["Grid"])
    L.new(_math(g, 'MULTIPLY', S(gi.outputs, "Grow"), k), off.inputs["Distance"])
    g2m = N.new('GeometryNodeGridToMesh')
    L.new(off.outputs[0], g2m.inputs["Grid"])
    L.new(S(gi.outputs, "Adaptivity"), g2m.inputs["Adaptivity"])
    g2m.inputs["Threshold"].default_value = 0.0          # the surface itself (the default 0.1 inflates it)
    down = N.new('GeometryNodeTransform')
    L.new(g2m.outputs[0], down.inputs["Geometry"])
    L.new(ivec.outputs[0], S(down.inputs, "Scale"))
    # materials: the nearest part's material; the part meshes are joined only to carry their material slots
    mark = N.new('GeometryNodeStoreNamedAttribute')
    mark.data_type = 'BOOLEAN'
    mark.domain = 'FACE'
    mark.inputs["Name"].default_value = "modpro_sdf_result"
    L.new(down.outputs[0], mark.inputs["Geometry"])
    S(mark.inputs, "Value").default_value = True
    mi = N.new('GeometryNodeInputMaterialIndex')
    near = N.new('GeometryNodeSampleNearestSurface')
    try:
        near.data_type = 'INT'
    except (AttributeError, TypeError):
        pass
    L.new(parts_join.outputs[0], near.inputs["Mesh"])
    L.new(mi.outputs[0], S(near.inputs, "Value"))
    joined = N.new('GeometryNodeJoinGeometry')
    L.new(mark.outputs[0], joined.inputs[0])
    L.new(parts_join.outputs[0], joined.inputs[0])
    smi = N.new('GeometryNodeSetMaterialIndex')
    L.new(joined.outputs[0], smi.inputs["Geometry"])
    L.new(S(near.outputs, "Value"), smi.inputs["Material Index"])
    flag = N.new('GeometryNodeInputNamedAttribute')
    flag.data_type = 'BOOLEAN'
    flag.inputs["Name"].default_value = "modpro_sdf_result"
    inv = N.new('FunctionNodeBooleanMath')
    inv.operation = 'NOT'
    L.new(S(flag.outputs, "Attribute"), inv.inputs[0])
    dele = N.new('GeometryNodeDeleteGeometry')
    dele.domain = 'FACE'
    L.new(smi.outputs[0], dele.inputs["Geometry"])
    L.new(inv.outputs[0], dele.inputs["Selection"])
    rem = N.new('GeometryNodeRemoveAttribute')
    L.new(dele.outputs[0], rem.inputs["Geometry"])
    S(rem.inputs, "Name").default_value = "modpro_sdf_result"
    smooth = N.new('GeometryNodeSetShadeSmooth')
    L.new(rem.outputs[0], smooth.inputs["Geometry"])
    L.new(smooth.outputs[0], go.inputs[0])
    return g


def sdf_mod(obj):
    if obj is None:
        return None
    return next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None
                 and m.node_group.name.startswith(GROUP)), None)


def holder_of(obj):
    """The SDF blend object that obj belongs to (or obj itself)."""
    if obj is None:
        return None
    if sdf_mod(obj) is not None:
        return obj
    if obj.parent is not None and sdf_mod(obj.parent) is not None:
        return obj.parent
    return None


def parts_of(holder):
    m = sdf_mod(holder)
    out = []
    for i in range(1, SLOTS + 1):
        o = get_input(m, f"Part {i}")
        if o is not None:
            out.append((i, o, bool(get_input(m, f"Subtract {i}"))))
    return out


def _free_slot(m):
    for i in range(1, SLOTS + 1):
        if get_input(m, f"Part {i}") is None:
            return i
    return None


def _style_part(part, holder, subtract):
    if part.parent is not holder:
        mw = part.matrix_world.copy()
        part.parent = holder
        part.matrix_world = mw
    part.display_type = 'WIRE'
    _ray_visible(part, False)          # stays in the render (the blend reads it) but is never seen
    part.color = (1.0, 0.35, 0.3, 1.0) if subtract else (0.35, 0.75, 1.0, 1.0)
    part[HOLDER_KEY + "_part"] = 1


def _ray_visible(obj, on):
    for k in ("visible_camera", "visible_diffuse", "visible_glossy", "visible_transmission",
              "visible_volume_scatter", "visible_shadow"):
        if hasattr(obj, k):
            setattr(obj, k, on)


def auto_voxel(parts):
    pts = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box]
    if not pts:
        return 0.02
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return max((hi - lo).length / 110.0, 1e-4)


# Light defaults for a new blend (0.83). The cost of an update is mostly the rounded join (the SDF "closing": grow
# then shrink by Blend); it grows with the number of voxels on the surface and with how many voxels the Blend spans.
# 0.82 used voxel = size/110 and Blend = 6 voxels (about 5 s of CPU for 2 parts). Now: voxel = size/44 (size = the
# parts' bounding-box diagonal, so a 10 cm prop gets a voxel 10x smaller than a 1 m part), the Blend keeps the
# same radius in metres (size/18, about 2.4 voxels), Fillet Passes 1 (about the rounding in metres of 0.82's 2 passes
# of the finer voxel), Smooth 0 (a Mean pass at this voxel eats thin parts: -13% volume on 8 parts, and far more in
# the coarser preview) and Adaptivity 0 (it costs time in Grid to Mesh and gives uneven triangles; the result is
# already light). The voxel stays at most 1/8 of the thinnest part (down to 0.82's size/110), so a small part among
# big ones keeps its shape. Blends already in a file keep their own settings (they are stored on the modifier; the
# node group is unchanged).
LIGHT_DIV = 44.0        # voxels across the parts' bounding-box diagonal
LIGHT_BLEND = 18.0      # Blend radius = diagonal / this (the 0.82 radius: 6 x diagonal / 110)
LIGHT_ACROSS = 8.0      # voxels kept across the thinnest part
LIGHT_FILLET = 1
LIGHT_SMOOTH = 0


def _diag(parts):
    pts = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box]
    if not pts:
        return 0.0
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return (hi - lo).length


def light_settings(parts):
    """(voxel, blend) of a new blend: relative to the parts' size (a 10 cm prop gets a voxel 10x smaller than a
    1 m part), fast to update and still smooth."""
    d = _diag(parts)
    if d <= 0:
        return 0.02, 0.12
    vox = d / LIGHT_DIV
    thin = [min(o.dimensions) for o in parts if min(o.dimensions) > 0]
    if thin:
        vox = min(vox, min(thin) / LIGHT_ACROSS)
    vox = max(vox, d / 110.0, 1e-4)         # never finer than 0.82's default (the thin-part guard stops there)
    return vox, max(d / LIGHT_BLEND, vox)


def make_blend(context, parts, subtract=()):
    holder = _make_blend(context, parts, subtract)
    watch(holder, added=True)
    return holder


def _make_blend(context, parts, subtract=()):
    me = bpy.data.meshes.new("SDF Blend")
    holder = bpy.data.objects.new("SDF Blend", me)
    (parts[0].users_collection[0] if parts else context.collection).objects.link(holder)
    m = holder.modifiers.new(GROUP, 'NODES')
    m.node_group = sdf_group()
    vox, blend = light_settings(parts)
    set_input(m, "Voxel Size", vox)
    set_input(m, "Blend", blend)
    set_input(m, "Fillet Passes", LIGHT_FILLET)
    set_input(m, "Smooth", LIGHT_SMOOTH)
    set_input(m, "Adaptivity", 0.0)
    holder[HOLDER_KEY] = 1
    for o in parts[:SLOTS]:
        add_part(holder, o, o in subtract)
    return holder


def add_part(holder, obj, subtract=False):
    m = sdf_mod(holder)
    i = _free_slot(m)
    if i is None:
        return False
    set_input(m, f"Part {i}", obj)
    set_input(m, f"Subtract {i}", subtract)
    for ms in obj.material_slots:
        if ms.material is not None and ms.material.name not in holder.data.materials:
            holder.data.materials.append(ms.material)
    _style_part(obj, holder, subtract)
    holder.update_tag()
    watch(holder, added=True)
    return True


def remove_part(holder, obj):
    m = sdf_mod(holder)
    for i, o, _s in parts_of(holder):
        if o is obj:
            set_input(m, f"Part {i}", None)
            set_input(m, f"Subtract {i}", False)
    mw = obj.matrix_world.copy()
    obj.parent = None
    obj.matrix_world = mw
    obj.display_type = 'TEXTURED'
    _ray_visible(obj, True)
    if HOLDER_KEY + "_part" in obj:
        del obj[HOLDER_KEY + "_part"]
    holder.update_tag()


class MODPRO_OT_sdf_blend(bpy.types.Operator):
    """SDF Blend: melt the selected parts into one smooth form, like clay (up to 8 parts). The parts stay live:
move or scale one and the blend follows. Shift+click: the active part is carved out instead"""
    bl_idname = "modpro.sdf_blend"
    bl_label = "SDF Blend"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        from .nature import needs_blender
        why = needs_blender(5, 3)            # SDF grid nodes came in 5.0; unions with empty grids work from 5.3
        if why:
            cls.poll_message_set(why)
            return False
        return context.mode == 'OBJECT' and sum(1 for o in context.selected_objects if o.type == 'MESH') >= 1

    def invoke(self, context, event):
        self.carve = event.shift
        return self.execute(context)

    def execute(self, context):
        # SDF grid nodes exist from 5.0, but before 5.3 a union with an empty grid (an unused part slot) is empty
        if bpy.app.version < (5, 3, 0) or not hasattr(bpy.types, "GeometryNodeSDFGridOffset"):
            self.report({'WARNING'}, "SDF Blend needs Blender 5.3 or later")
            return {'CANCELLED'}
        parts = [o for o in context.selected_objects if o.type == 'MESH' and sdf_mod(o) is None]
        holder = next((holder_of(o) for o in context.selected_objects if holder_of(o) is not None), None)
        act = context.active_object
        sub = {act} if getattr(self, "carve", False) and act in parts else set()
        if holder is not None:                     # add the selected parts to an existing blend
            n = 0
            for o in parts:
                if o.parent is holder:
                    continue
                n += add_part(holder, o, o in sub)
            self.report({'INFO'}, f"{n} part(s) added to {holder.name}")
        else:
            if len(parts) > SLOTS:
                self.report({'WARNING'}, f"Only the first {SLOTS} parts are blended")
            holder = make_blend(context, parts, sub)
        for o in context.selected_objects:
            o.select_set(False)
        holder.select_set(True)
        context.view_layer.objects.active = holder
        return {'FINISHED'}


class MODPRO_OT_sdf_part(bpy.types.Operator):
    """Change the selected SDF parts: Add (fill), Subtract (carve) or take them out of the blend"""
    bl_idname = "modpro.sdf_part"
    bl_label = "SDF Part"
    bl_options = {'REGISTER', 'UNDO'}

    action: EnumProperty(name="Action", items=[('ADD', "Add", ""), ('SUBTRACT', "Subtract", ""), ('REMOVE', "Remove", "")])

    @classmethod
    def poll(cls, context):
        return any(holder_of(o) is not None and sdf_mod(o) is None for o in context.selected_objects)

    def execute(self, context):
        for o in context.selected_objects:
            h = holder_of(o)
            if h is None or o is h:
                continue
            if self.action == 'REMOVE':
                remove_part(h, o)
                continue
            m = sdf_mod(h)
            for i, p, _s in parts_of(h):
                if p is o:
                    set_input(m, f"Subtract {i}", self.action == 'SUBTRACT')
            _style_part(o, h, self.action == 'SUBTRACT')
            h.update_tag()
        return {'FINISHED'}


class MODPRO_OT_sdf_apply(bpy.types.Operator):
    """Turn the blend into a plain mesh and delete its parts"""
    bl_idname = "modpro.sdf_apply"
    bl_label = "Apply SDF Blend"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and holder_of(context.active_object) is not None

    def execute(self, context):
        h = holder_of(context.active_object)
        parts = [p for _i, p, _s in parts_of(h)]
        force_full(context)                    # never bake a preview: the real result, at full detail
        dg = context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(h.evaluated_get(dg))
        old = h.data
        h.modifiers.remove(sdf_mod(h))
        h.data = me
        if old.users == 0:
            bpy.data.meshes.remove(old)
        for p in parts:
            pm = p.data if p.type == 'MESH' else None
            bpy.data.objects.remove(p)
            if pm is not None and pm.users == 0:
                bpy.data.meshes.remove(pm)
        if HOLDER_KEY in h:
            del h[HOLDER_KEY]
        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------
# Bake to Quads
# ---------------------------------------------------------------------------------------------------------------
BAKE_HIDDEN = HOLDER_KEY + "_bake_hidden"      # a part hidden by Bake to Quads (Keep Original): Back to Design shows it


def _world_bvh(me, mw):
    from mathutils.bvhtree import BVHTree
    return BVHTree.FromPolygons([mw @ v.co for v in me.vertices], [tuple(p.vertices) for p in me.polygons])


def _samples(me, mw, cap=20000):
    """Points on a mesh (world): its vertices, edge midpoints and face centres (every k-th, about cap in all)."""
    V = [mw @ v.co for v in me.vertices]
    pts = V + [(V[a] + V[b]) * 0.5 for a, b in (e.vertices for e in me.edges)] + \
        [sum((V[i] for i in p.vertices), Vector()) / len(p.vertices) for p in me.polygons]
    return pts[::max(1, len(pts) // cap)]


def _one_way(pts, bvh):
    ds = []
    for p in pts:
        hit = bvh.find_nearest(p)
        ds.append(hit[3] if hit[0] is not None else 1e9)
    return (max(ds), sum(ds) / len(ds)) if ds else (0.0, 0.0)


def bake_distance(quad_me, quad_mw, sdf_me, sdf_mw):
    """How far the quads are from the SDF surface, both ways (a Hausdorff-like distance), in metres:
    dict(q2s_max, q2s_mean: quads -> SDF; s2q_max, s2q_mean: SDF -> quads; max; size: the blend's diagonal)."""
    a = _one_way(_samples(quad_me, quad_mw), _world_bvh(sdf_me, sdf_mw))
    b = _one_way(_samples(sdf_me, sdf_mw), _world_bvh(quad_me, quad_mw))
    co = [sdf_mw @ v.co for v in sdf_me.vertices]
    size = (Vector([max(c[i] for c in co) for i in range(3)]) - Vector([min(c[i] for c in co) for i in range(3)])
            ).length if co else 1.0
    return dict(q2s_max=a[0], q2s_mean=a[1], s2q_max=b[0], s2q_mean=b[1], max=max(a[0], b[0]), size=size)


def _project_onto(me, mw, bvh, rounds=2):
    """Shrinkwrap: every vertex onto the SDF surface (world bvh), except where that would flip a face."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.transform(mw)
    bm.normal_update()
    moved = 0
    for _r in range(rounds):
        old = {v: v.co.copy() for v in bm.verts}
        n0 = {f: f.normal.copy() for f in bm.faces}
        for v in bm.verts:
            hit = bvh.find_nearest(v.co)
            if hit[0] is not None:
                v.co = hit[0]
        bm.normal_update()
        back = {v for f in bm.faces if f.normal.dot(n0[f]) < 0.2 for v in f.verts}
        for v in back:
            v.co = old[v]
        bm.normal_update()
        moved += len(bm.verts) - len(back)
    bm.transform(mw.inverted())
    bm.to_mesh(me)
    bm.free()
    me.update()
    return moved


def _carry_materials(me, mw, sdf_me, sdf_mw):
    """Each quad takes the material of the nearest face of the blend (the blend's own per-part materials)."""
    me.materials.clear()
    for m in sdf_me.materials:
        me.materials.append(m)
    if len(sdf_me.materials) < 2:
        return
    bvh = _world_bvh(sdf_me, sdf_mw)
    mi = [p.material_index for p in sdf_me.polygons]
    idx = []
    for p in me.polygons:
        hit = bvh.find_nearest(mw @ p.center)
        idx.append(mi[hit[2]] if hit[2] is not None else 0)
    me.polygons.foreach_set("material_index", idx)
    me.update()


def bake_quads(context, holder, target_faces=3000, keep_sharp=True, symmetry='NONE', smooth=6, keep_original=True):
    """The blend as clean all-quad mesh: QuadriFlow (Auto Quads' core: hard edges kept, symmetry about the blend's
    origin), every vertex shrinkwrapped back onto the SDF surface, materials carried over.
    Returns (object, report) or (None, why). keep_original: a new object '<blend> Quads', the blend and its parts
    are hidden (Back to Design brings them back); else the blend itself becomes the quad mesh (parts deleted, a
    History step if it has a History)."""
    from . import autoquads as AQ, retopo as R
    t0 = time.perf_counter()
    force_full(context)                       # never from a preview: the real result
    dg = context.evaluated_depsgraph_get()
    sdf_me = bpy.data.meshes.new_from_object(holder.evaluated_get(dg), depsgraph=dg)
    sdf_mw = holder.matrix_world.copy()
    if len(sdf_me.polygons) < 4:
        bpy.data.meshes.remove(sdf_me)
        return None, "The blend is empty: nothing to bake"
    tmp = bpy.data.objects.new(f"{holder.name} bake source", sdf_me)
    (holder.users_collection[0] if holder.users_collection else context.collection).objects.link(tmp)
    tmp.matrix_world = sdf_mw
    context.view_layer.update()
    t_eval = time.perf_counter() - t0
    try:
        work, rep = AQ.auto_quads(context, tmp, int(target_faces), keep_sharp, symmetry=symmetry, relax=int(smooth))
    except Exception as ex:                   # never leave the temporary copy behind
        import traceback
        traceback.print_exc()
        work, rep = None, str(ex)
    if work is None:
        bpy.data.objects.remove(tmp)
        bpy.data.meshes.remove(sdf_me)
        why = rep if isinstance(rep, str) else "QuadriFlow could not rebuild it"
        return None, (f"Bake to Quads: could not make quads ({why}). The blend is unchanged: try another Detail, "
                      f"or turn Keep Sharp off")
    t_quads = time.perf_counter() - t0 - t_eval
    flow = rep.get("steps", {}).get("flow", "quadriflow")
    # shrinkwrap pass: back onto the SDF surface itself, so the volume and the silhouette stay
    _project_onto(work.data, work.matrix_world, _world_bvh(sdf_me, sdf_mw))
    _carry_materials(work.data, work.matrix_world, sdf_me, sdf_mw)
    for f in work.data.polygons:
        f.use_smooth = True
    dist = bake_distance(work.data, work.matrix_world, sdf_me, sdf_mw)
    import bmesh
    vol = []
    for me_, mw_ in ((sdf_me, sdf_mw), (work.data, work.matrix_world)):
        bm = bmesh.new()
        bm.from_mesh(me_)
        bm.transform(mw_)
        vol.append(abs(bm.calc_volume()))
        bm.free()
    for k in (R.SRC_KEY, R.SRC_PTR):
        if k in work.keys():
            del work[k]
    bpy.data.objects.remove(tmp)
    bpy.data.meshes.remove(sdf_me)
    faces = len(work.data.polygons)
    quads = sum(1 for p in work.data.polygons if p.loop_total == 4)
    out = dict(faces=faces, quads=quads / faces * 100 if faces else 0.0, flow=flow, volume_sdf=vol[0],
               volume_quads=vol[1], volume_pct=(vol[1] - vol[0]) / vol[0] * 100 if vol[0] else 0.0,
               t_eval=t_eval, t_quads=t_quads, **{f"dist_{k}": v for k, v in dist.items()})
    parts = [p for _i, p, _s in parts_of(holder)]
    if keep_original:
        work.name = f"{holder.name} Quads"
        work.data.name = work.name
        R.link_source(work, holder)          # Back to Design / Compare with Design: the live blend
        holder.hide_set(True)
        holder.hide_render = True
        holder["modpro_retopo_hidden"] = True
        for p in parts:
            if not p.hide_get():
                p.hide_set(True)
                p[BAKE_HIDDEN] = True
        result = work
        out["history"] = False
    else:
        me = work.data
        me.transform(holder.matrix_world.inverted() @ work.matrix_world)
        old = holder.data
        holder.modifiers.remove(sdf_mod(holder))
        holder.data = me
        me.name = holder.name
        bpy.data.objects.remove(work)
        if old.users == 0:
            bpy.data.meshes.remove(old)
        for p in parts:
            pm = p.data if p.type == 'MESH' else None
            bpy.data.objects.remove(p)
            if pm is not None and pm.users == 0:
                bpy.data.meshes.remove(pm)
        if HOLDER_KEY in holder:
            del holder[HOLDER_KEY]
        _holders.pop(holder.session_uid, None)
        out["history"] = False
        try:
            from . import history as H
            hs = H.hist(holder)
            if len(hs.steps) or hs.result_sig:
                st = H.record_manual(holder)
                if st is not None:
                    st.name = "Bake to Quads"
                    out["history"] = True
        except Exception as ex:
            print("Mako: Bake to Quads: History:", ex)
        result = holder
    out["seconds"] = time.perf_counter() - t0
    for k in ("faces", "quads", "seconds", "dist_max", "dist_q2s_mean", "dist_s2q_mean", "volume_pct", "dist_size"):
        result[f"modpro_sdf_bake_{k}"] = out[k]
    return result, out


def fmt_len(v):
    a = abs(v)
    return f"{v * 1000:.2f} mm" if a < 0.1 else (f"{v * 100:.2f} cm" if a < 1.0 else f"{v:.3f} m")


class MODPRO_OT_sdf_bake(bpy.types.Operator):
    """Turn the blend into one clean all-quad mesh that keeps its form (retopology, then shrinkwrapped back onto the blend)"""
    bl_idname = "modpro.sdf_bake"
    bl_label = "Bake to Quads"
    bl_options = {'REGISTER', 'UNDO'}

    detail: bpy.props.IntProperty(name="Detail", default=3000, min=100, soft_max=30000, max=200000,
                                  description="About how many quads the result has: more keeps finer details")
    keep_sharp: BoolProperty(name="Keep Sharp", default=True,
                             description="Quads line up on the blend's hard edges (carved cuts, cube corners)")
    symmetry: EnumProperty(name="Symmetry", default='NONE', description="The same quads on both sides of the "
                           "blend's origin", items=[('NONE', "None", "No symmetry"), ('X', "X", "Mirror across X"),
                                                    ('Y', "Y", "Mirror across Y"), ('Z', "Z", "Mirror across Z")])
    smooth: bpy.props.IntProperty(name="Smooth", default=6, min=0, max=30,
                                  description="Even out the quads along the surface (they stay on the blend)")
    keep_original: BoolProperty(name="Keep Original", default=True,
                                description="Hide the SDF blend and its parts instead of deleting them: Back to "
                                            "Design brings them back")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and holder_of(context.active_object) is not None

    def draw(self, context):
        col = self.layout.column()
        col.use_property_split = True
        col.prop(self, "detail")
        col.prop(self, "keep_sharp")
        col.row().prop(self, "symmetry", expand=True)
        col.prop(self, "smooth")
        col.prop(self, "keep_original")

    def execute(self, context):
        h = holder_of(context.active_object)
        if h is None or not parts_of(h):
            self.report({'WARNING'}, "Bake to Quads: select an SDF Blend with parts")
            return {'CANCELLED'}
        res, rep = bake_quads(context, h, self.detail, self.keep_sharp, self.symmetry, self.smooth,
                              self.keep_original)
        if res is None:
            self.report({'WARNING'}, rep)
            return {'CANCELLED'}
        for o in context.selected_objects:
            o.select_set(False)
        res.select_set(True)
        context.view_layer.objects.active = res
        fb = " (QuadriFlow refused: field layout)" if "field" in str(rep["flow"]) else ""
        self.report({'INFO'}, f"Baked to {rep['faces']:,} faces ({rep['quads']:.0f}% quads){fb} · off the blend "
                              f"max {fmt_len(rep['dist_max'])}, mean {fmt_len(rep['dist_s2q_mean'])} · "
                              f"{rep['seconds']:.1f} s")
        return {'FINISHED'}


# ---------------------------------------------------------------------------------------------------------------
# Preview while moving
# ---------------------------------------------------------------------------------------------------------------
IDLE = 0.25            # s without a change (and no transform / drag running) before the real result is computed
TICK = 0.05
DETAIL = {             # Preview Detail: update time aimed at, coarsest / finest preview, voxels kept across a part
    'LOW': dict(target=0.05, fmin=3.0, fmax=8.0, across=4.0),
    'MEDIUM': dict(target=0.08, fmin=2.0, fmax=5.0, across=6.0),
}
MOVE_OPS = ("TRANSFORM_OT_",)          # modal operators that move things: the preview stays while they run
_BG_TEST = False                       # tests: allow the preview in background mode (never for command-line renders)
_holders = {}                          # session_uid -> state (see watch)
_flags = {"t0": 0.0, "hold": 0.0, "init": False}


def _scene_opts(scene=None):
    sc = scene or getattr(bpy.context, "scene", None)
    on = bool(getattr(sc, "modpro_sdf_preview", True)) if sc is not None else True
    det = getattr(sc, "modpro_sdf_preview_detail", 'LOW') if sc is not None else 'LOW'
    return on, DETAIL.get(det, DETAIL['LOW'])


def preview_allowed(scene=None):
    if bpy.app.background and not _BG_TEST:
        return False
    return _scene_opts(scene)[0]


def _ident_map(m):
    return {it.name: it.identifier for it in m.node_group.interface.items_tree
            if getattr(it, "in_out", None) == 'INPUT' and it.name not in {"Geometry", PREVIEW}}


def _tr(o):
    return (tuple(o.location), tuple(o.rotation_euler), tuple(o.rotation_quaternion), tuple(o.rotation_axis_angle),
            tuple(o.scale), tuple(o.delta_location), tuple(o.delta_rotation_euler), tuple(o.delta_scale),
            o.parent.name if o.parent else "", o.data.is_editmode if o.type == 'MESH' else False)


def _sig(h):
    """What the user can change on a blend (its settings, its parts and their transforms) — never Preview Scale."""
    m = sdf_mod(h)
    if m is None or m.node_group is None:
        return None
    vals = []
    for name in sorted(_ident_map(m)):
        v = get_input(m, name)
        if isinstance(v, bpy.types.ID):
            vals.append((name, v.session_uid) + (_tr(v) if isinstance(v, bpy.types.Object) else ()))
        else:
            vals.append((name, round(v, 9) if isinstance(v, float) else v))
    return (tuple(vals), _tr(h))


def _get(key):
    st = _holders.get(key)
    if st is None:
        return None, None
    try:
        h = bpy.data.objects.get(st["name"])
    except (AttributeError, ReferenceError):
        h = None
    if h is None or h.session_uid != key or sdf_mod(h) is None:
        for o in bpy.data.objects:                       # renamed: find it again by its session id
            if o.session_uid == key and sdf_mod(o) is not None:
                st["name"] = o.name
                return o, st
        _holders.pop(key, None)
        return None, None
    return h, st


def watch(holder, added=False):
    """Follow this blend: from now on its changes get the coarse preview. added: it just changed (a new blend or a
    new part), so this very update is a preview too."""
    if holder is None or sdf_mod(holder) is None:
        return None
    st = _holders.get(holder.session_uid)
    if st is None:
        st = _holders[holder.session_uid] = dict(name=holder.name, sig=_sig(holder), last=0.0, preview=False, f=0.0,
                                                 t_full=0.0, t_prev=0.0, modal=False)
    st["name"] = holder.name
    if added and preview_allowed():
        st["sig"] = _sig(holder)
        _start_preview(holder, st, time.perf_counter())
    return st


def _transform_running():
    try:
        wins = bpy.context.window_manager.windows
    except AttributeError:
        return False
    for w in wins:
        try:
            for op in w.modal_operators:
                if op.bl_idname.startswith(MOVE_OPS):
                    return True
        except (AttributeError, ReferenceError):
            continue
    return False


def hold():
    """A drag of a setting started (or goes on) in Mako's panel: keep the preview until release()."""
    _flags["hold"] = time.perf_counter()


def release():
    _flags["hold"] = 0.0


def _held(now):
    return _flags["hold"] and now - _flags["hold"] < 10.0


def _pick_f(h, st, det):
    """How many times coarser the preview is: from how long the real result took (the cost falls ~ with the voxel
    count of the surface band), never so coarse that a part is less than det['across'] voxels thick."""
    m = sdf_mod(h)
    vox = max(float(get_input(m, "Voxel Size") or 0.02), 1e-6)
    f = st["f"]
    if not f:
        if st["t_full"] > 0:
            f = (st["t_full"] / det["target"]) ** 0.4
        else:
            f = det["fmin"] + 1.0
    thin = [min(o.dimensions) for _i, o, _s in parts_of(h) if min(o.dimensions) > 0]
    cap = min(det["fmax"], min(thin) / (det["across"] * vox)) if thin else det["fmax"]
    f = max(det["fmin"], min(f, det["fmax"]))
    f = min(f, cap)
    return round(f * 4) / 4


def _start_preview(h, st, now):
    on, det = _scene_opts()
    m = sdf_mod(h)
    if not on or not has_preview(m.node_group):
        return False
    f = _pick_f(h, st, det)
    st["last"] = now
    if f <= 1.25:                  # tiny parts next to the voxel: a preview would lose them, keep the real one
        return False
    st["preview"] = True
    st["f"] = f
    if abs(float(get_input(m, PREVIEW) or 1.0) - f) > 1e-6:
        set_input(m, PREVIEW, f)
    _ensure_timer()
    return True


def _finish(h, st):
    st["preview"] = False
    st["modal"] = False
    m = sdf_mod(h)
    if m is not None and has_preview(m.node_group) and abs(float(get_input(m, PREVIEW) or 1.0) - 1.0) > 1e-9:
        set_input(m, PREVIEW, 1.0)
        h.update_tag()


@bpy.app.handlers.persistent
def _on_pre(scene, *_a):
    _flags["t0"] = time.perf_counter()
    if not _holders or not preview_allowed(scene):
        return
    now = _flags["t0"]
    moving = None
    for key in list(_holders):
        h, st = _get(key)
        if h is None:
            continue
        try:
            sig = _sig(h)
        except (AttributeError, ReferenceError, TypeError):
            continue
        if sig == st["sig"]:
            continue
        st["sig"] = sig
        if moving is None:
            moving = _transform_running()
        st["modal"] = st["modal"] or moving
        if st["preview"]:
            st["last"] = now
            m = sdf_mod(h)                              # a new preview scale picked after the last update
            if abs(float(get_input(m, PREVIEW) or 1.0) - st["f"]) > 1e-6:
                set_input(m, PREVIEW, st["f"])
        else:
            _start_preview(h, st, now)


@bpy.app.handlers.persistent
def _on_post(scene, depsgraph):
    now = time.perf_counter()
    dt = now - _flags["t0"] if _flags["t0"] else 0.0
    _flags["t0"] = 0.0
    try:
        ups = [u for u in depsgraph.updates if u.is_updated_geometry and isinstance(u.id, bpy.types.Object)]
    except (AttributeError, ReferenceError):
        return
    for u in ups:
        o = u.id.original if u.id.is_evaluated else u.id
        key = o.session_uid
        if key not in _holders:
            if HOLDER_KEY in o and sdf_mod(o) is not None:      # a blend made some other way (duplicate, append)
                watch(o)
            continue
        h, st = _get(key)
        if h is None or dt <= 0:
            continue
        if st["preview"]:
            st["t_prev"] = dt
            _, det = _scene_opts(scene)
            f, tgt = st["f"], det["target"]          # aim at the target: a little coarser / finer next time
            if dt > tgt * 1.3 or dt < tgt * 0.4:
                f2 = f * max(0.8, min(1.5, (dt / tgt) ** 0.4))
                st["f"] = f2 if abs(f2 - f) > 0.2 else f
                st["f"] = _pick_f(h, st, det)
        elif abs(float(get_input(sdf_mod(h), PREVIEW) or 1.0) - 1.0) < 1e-9:
            st["t_full"] = dt
            st["f"] = 0.0                            # pick again from this real time at the next preview


def _tick():
    """The real result once you let go: nothing changed for IDLE s, no transform running, no drag held."""
    now = time.perf_counter()
    if not _holders:
        return None
    left = False
    moving = None
    for key in list(_holders):
        h, st = _get(key)
        if h is None or not st["preview"]:
            continue
        if _held(now):
            left = True
            continue
        if moving is None:
            moving = _transform_running()
        if moving:
            left = True
            continue
        if not st["modal"] and now - st["last"] < IDLE:
            left = True
            continue
        _finish(h, st)
    return TICK if left else None


def _ensure_timer():
    if bpy.app.background and not _BG_TEST:
        return
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=TICK)


def force_full(context=None, evaluate=True):
    """Every blend back to its real result now (Apply, export, save, render, the option turned off)."""
    changed = False
    for o in list(bpy.data.objects):
        m = sdf_mod(o)
        if m is None or m.node_group is None or not has_preview(m.node_group):
            continue
        st = _holders.get(o.session_uid)
        if abs(float(get_input(m, PREVIEW) or 1.0) - 1.0) > 1e-9 or (st and st["preview"]):
            if st is None:
                st = watch(o)
            _finish(o, st)
            changed = True
    if changed and evaluate:
        ctx = context or bpy.context
        try:
            ctx.evaluated_depsgraph_get()            # evaluates what was tagged
        except (AttributeError, RuntimeError):
            pass
    return changed


def upgrade(holder):
    """A blend from an older file: move it to the group with Preview Scale. Same settings, same result."""
    m = sdf_mod(holder)
    if m is None or m.node_group is None or has_preview(m.node_group):
        return False
    vals = {it.name: get_input(m, it.name) for it in m.node_group.interface.items_tree
            if getattr(it, "in_out", None) == 'INPUT' and it.name != "Geometry"}
    m.node_group = sdf_group()
    for name, v in vals.items():
        if v is not None or name.startswith("Part "):
            try:
                set_input(m, name, v)
            except (TypeError, AttributeError):
                pass
    holder.update_tag()
    return True


def _rescan():
    """After load / undo / redo: follow every blend, none left coarse (an undo step can hold a preview)."""
    _holders.clear()
    try:
        objs = list(bpy.data.objects)
    except AttributeError:
        return
    for o in objs:
        if sdf_mod(o) is None:
            continue
        upgrade(o)
        st = watch(o)
        if st is not None:
            _finish(o, st)


@bpy.app.handlers.persistent
def _on_load(*_a):
    _rescan()


@bpy.app.handlers.persistent
def _on_undo(*_a):
    _rescan()


@bpy.app.handlers.persistent
def _on_save(*_a):
    force_full(evaluate=False)


@bpy.app.handlers.persistent
def _on_render(*_a):
    force_full(evaluate=False)


def _deferred_init():
    _flags["init"] = False
    _rescan()
    return None


def _opt_update(self, context):
    if not self.modpro_sdf_preview:
        force_full(context)


def draw_settings(layout, obj):
    h = holder_of(obj)
    if h is None:
        return False
    from .nature import input_ref
    m = sdf_mod(h)
    box = layout.box()
    box.label(text=f"{h.name} · {len(parts_of(h))}/{SLOTS} parts", icon='META_BALL')
    col = box.column(align=True)
    for name in ("Blend", "Voxel Size", "Fillet Passes", "Smooth", "Grow", "Adaptivity"):
        data, prop = input_ref(m, name)
        if data is not None:
            col.prop(data, prop, text=name)
    sc = bpy.context.scene
    if hasattr(sc, "modpro_sdf_preview"):
        col = box.column(align=True)
        col.prop(sc, "modpro_sdf_preview")
        sub = col.row(align=True)
        sub.active = sc.modpro_sdf_preview
        sub.prop(sc, "modpro_sdf_preview_detail", text="Preview Detail")
    row = box.row(align=True)
    row.operator("modpro.sdf_part", text="Add").action = 'ADD'
    row.operator("modpro.sdf_part", text="Subtract").action = 'SUBTRACT'
    row.operator("modpro.sdf_part", text="Remove").action = 'REMOVE'
    row = box.row(align=True)
    row.operator("modpro.sdf_apply", icon='CHECKMARK')
    row.operator("modpro.sdf_bake", text="Bake to Quads", icon='MOD_REMESH')
    return True


classes = (MODPRO_OT_sdf_blend, MODPRO_OT_sdf_part, MODPRO_OT_sdf_apply, MODPRO_OT_sdf_bake)


_HANDLERS = (("depsgraph_update_pre", "_on_pre"), ("depsgraph_update_post", "_on_post"), ("load_post", "_on_load"),
             ("undo_post", "_on_undo"), ("redo_post", "_on_undo"), ("save_pre", "_on_save"),
             ("render_pre", "_on_render"))


def _same(fn, name):
    """A handler of ours, also one left by an earlier copy of this module (live update)."""
    return getattr(fn, "__name__", "") == name and getattr(fn, "__module__", "") == __name__


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.modpro_sdf_preview = BoolProperty(
        name="Preview while moving", default=True, update=_opt_update,
        description="While you move a part or drag a setting, the blend is shown coarser so it stays fluid; "
                    "the smooth result comes back when you let go")
    bpy.types.Scene.modpro_sdf_preview_detail = EnumProperty(
        name="Preview Detail", default='LOW',
        description="How coarse the blend is while you move a part",
        items=[('LOW', "Low", "Coarsest and fastest: fluid even with many parts"),
               ('MEDIUM', "Medium", "Finer, closer to the result; a little slower")])
    g = globals()
    for hname, fname in _HANDLERS:
        lst = getattr(bpy.app.handlers, hname)
        for fn in [f for f in lst if _same(f, fname)]:
            lst.remove(fn)
        lst.append(g[fname])
    if not bpy.app.timers.is_registered(_deferred_init):
        _flags["init"] = True
        bpy.app.timers.register(_deferred_init, first_interval=0.1)


def unregister():
    for hname, fname in _HANDLERS:
        lst = getattr(bpy.app.handlers, hname)
        for fn in [f for f in lst if _same(f, fname)]:
            lst.remove(fn)
    for t in (_tick, _deferred_init):
        if bpy.app.timers.is_registered(t):
            bpy.app.timers.unregister(t)
    try:
        force_full(evaluate=False)             # nothing left coarse when the add-on goes
    except Exception:
        pass
    _holders.clear()
    _flags.update(t0=0.0, hold=0.0, init=False)
    for p in ("modpro_sdf_preview_detail", "modpro_sdf_preview"):
        if hasattr(bpy.types.Scene, p):
            delattr(bpy.types.Scene, p)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
