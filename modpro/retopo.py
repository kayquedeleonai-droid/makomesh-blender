"""Design first, topology later: rebuild the finished design as clean, even quads.

Pipeline: freeze the design (booleans, bevels, history...) -> watertight voxel remesh -> QuadriFlow quads at the
edge length you choose -> relax the quads along the surface and project them back onto the design -> mark sharp
corners. The design stays hidden as the reference, so you can redo it at another density or go back."""

import time

import bpy
import bmesh
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

DENSITY = {'LOW': 14.0, 'MEDIUM': 24.0, 'HIGH': 40.0, 'ULTRA': 64.0}   # edges along the longest side
SRC_KEY = "modpro_retopo_src"


def _eval_bm(context, o, matrix):
    dg = context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, depsgraph=dg)
    bm = bmesh.new()
    bm.from_mesh(me)
    bpy.data.meshes.remove(me)
    bm.transform(matrix)
    return bm


def _frames(o):
    """Work in the part's own axes (so symmetry is the part's), with its scale baked in."""
    loc, rot, sca = o.matrix_world.decompose()
    return Matrix.Diagonal(sca).to_4x4(), Matrix.Translation(loc) @ rot.to_matrix().to_4x4()


def edge_length_for(o, density, custom=0.0):
    if density == 'CUSTOM' and custom > 0:
        return custom
    big = max(o.dimensions) or 1.0
    return big / DENSITY.get(density, 24.0)


def relax_project(bm, src_bvh, iterations=6, strength=0.5, sharp_angle=0.6):
    """Even out the quads along the surface, then pull every vertex back onto the design."""
    bm.verts.ensure_lookup_table()
    bm.normal_update()
    corner = set()
    for v in bm.verts:
        if v.is_boundary:
            corner.add(v)
            continue
        for e in v.link_edges:
            if e.is_manifold and e.calc_face_angle(0.0) > sharp_angle:
                corner.add(v)
                break
    for _i in range(iterations):
        new = {}
        for v in bm.verts:
            if v in corner:
                continue
            nb = [e.other_vert(v).co for e in v.link_edges]
            if not nb:
                continue
            avg = sum(nb, Vector()) / len(nb)
            d = avg - v.co
            d -= v.normal * d.dot(v.normal)          # slide along the surface only
            new[v] = v.co + d * strength
        for v, co in new.items():
            hit = src_bvh.find_nearest(co)
            v.co = hit[0] if hit[0] is not None else co
        bm.normal_update()
    for v in corner:
        hit = src_bvh.find_nearest(v.co)
        if hit[0] is not None:
            v.co = hit[0]


def design_features(src_bm, angle=0.6):
    """Sharp edges (segments) and corner points of the design."""
    segs = []
    count = {}
    for e in src_bm.edges:
        if e.is_manifold and e.calc_face_angle(0.0) > angle:
            a, b = e.verts[0].co.copy(), e.verts[1].co.copy()
            segs.append((a, b))
            for v in e.verts:
                count[v] = count.get(v, 0) + 1
    corners = [v.co.copy() for v, n in count.items() if n >= 3]
    return segs, corners


def snap_features(bm, segs, corners, edge_length):
    """Pull vertices that sit near a sharp edge onto it, and the closest vertex onto each corner."""
    from mathutils.kdtree import KDTree
    from mathutils.geometry import intersect_point_line
    if not segs:
        return 0
    step = edge_length * 0.25
    samples = []
    for i, (a, b) in enumerate(segs):
        n = max(1, int((b - a).length / step))
        for k in range(n + 1):
            samples.append((a.lerp(b, k / n), i))
    kd = KDTree(len(samples))
    for j, (p, _i) in enumerate(samples):
        kd.insert(p, j)
    kd.balance()
    reach = edge_length * 0.45
    moved = 0
    for v in bm.verts:
        co, j, d = kd.find(v.co)
        if co is None or d > reach:
            continue
        a, b = segs[samples[j][1]]
        q, t = intersect_point_line(v.co, a, b)
        t = max(0.0, min(1.0, t))
        v.co = a.lerp(b, t)
        moved += 1
    if corners:
        vk = KDTree(len(bm.verts))
        for v in bm.verts:
            vk.insert(v.co, v.index)
        vk.balance()
        bm.verts.ensure_lookup_table()
        for c in corners:
            co, idx, d = vk.find(c)
            if co is not None and d < edge_length * 0.7:
                bm.verts[idx].co = c
    return moved


def close_holes(bm):
    """QuadriFlow sometimes leaves a tiny hole: fill it, as quads when the hole allows."""
    edges = [e for e in bm.edges if e.is_boundary]
    if not edges:
        return 0
    new = bmesh.ops.holes_fill(bm, edges=edges, sides=0)["faces"]
    for f in new:
        while f.is_valid and len(f.verts) > 4 and len(f.verts) % 2 == 0:
            vs = list(f.verts)
            res = bmesh.utils.face_split(f, vs[0], vs[3])
            if not res or res[0] is None:
                break
            a = res[0]
            f = a if len(a.verts) > 4 else f
            if len(f.verts) <= 4:
                break
    bm.normal_update()
    return len(new)


def mark_sharp(bm, angle=0.7):
    for e in bm.edges:
        e.smooth = not (e.is_manifold and e.calc_face_angle(0.0) > angle)
    for f in bm.faces:
        f.smooth = True


def report(bm, src_bm, src_bvh):
    faces = len(bm.faces)
    quads = sum(1 for f in bm.faces if len(f.verts) == 4)
    poles = sum(1 for v in bm.verts if not v.is_boundary and len(v.link_edges) not in (4,))
    res_bvh = BVHTree.FromBMesh(bm)
    dev = [res_bvh.find_nearest(v.co)[3] or 0.0 for v in list(src_bm.verts)[:: max(1, len(src_bm.verts) // 4000)]]
    size = max((max(v.co[i] for v in src_bm.verts) - min(v.co[i] for v in src_bm.verts)) for i in range(3)) or 1.0
    return {
        "faces": faces,
        "quads": quads / faces * 100 if faces else 0.0,
        "poles": poles,
        "dev_max": max(dev) if dev else 0.0,
        "dev_mean": sum(dev) / len(dev) if dev else 0.0,
        "dev_pct": (max(dev) / size * 100) if dev else 0.0,
    }


def smart_retopo(context, src, edge_length, keep_sharp=True, symmetry='NONE', relax=6, seed=0):
    """Build '<name> Retopo' from the design. Returns (object, report) or (None, error message)."""
    t0 = time.time()
    scale_m, place_m = _frames(src)
    src_bm = _eval_bm(context, src, scale_m)
    if len(src_bm.faces) < 4:
        src_bm.free()
        return None, "The design has no faces"
    src_bvh = BVHTree.FromBMesh(src_bm)

    me = bpy.data.meshes.new(f"{src.name} Retopo")
    src_bm.to_mesh(me)
    work = bpy.data.objects.new(f"{src.name} Retopo", me)
    for coll in (src.users_collection or [context.collection]):
        coll.objects.link(work)
        break
    sel = list(context.selected_objects)
    for o in sel:
        o.select_set(False)
    work.select_set(True)
    context.view_layer.objects.active = work

    # 1 + 2. watertight voxel copy, then QuadriFlow quads. QuadriFlow sometimes refuses one voxel grid and accepts
    # the next, so a few slightly different grids are tried.
    base = me.copy()
    big = max(work.dimensions) or 1.0
    voxel0 = max(edge_length / 5.0, big / 380.0)
    area = sum(f.calc_area() for f in src_bm.faces)
    target = max(24, int(area / (edge_length * edge_length)))
    ok = False
    for k, f in enumerate((1.0, 0.93, 1.08, 0.86, 1.17, 0.8)):
        if k:
            old = work.data
            work.data = base.copy()
            bpy.data.meshes.remove(old)
        me = work.data
        r = work.modifiers.new("Watertight", 'REMESH')
        r.mode = 'VOXEL'
        r.voxel_size = voxel0 * f
        r.use_smooth_shade = False
        with context.temp_override(object=work, active_object=work, selected_objects=[work]):
            bpy.ops.object.modifier_apply(modifier=r.name)
        if not me.polygons:
            continue
        me.use_mirror_x = symmetry == 'X'
        me.use_mirror_y = symmetry == 'Y'
        me.use_mirror_z = symmetry == 'Z'
        with context.temp_override(object=work, active_object=work, selected_objects=[work],
                                   selected_editable_objects=[work]):
            try:
                res = bpy.ops.object.quadriflow_remesh(mode='FACES', target_faces=target,
                                                       use_preserve_sharp=keep_sharp, use_preserve_boundary=True,
                                                       use_mesh_symmetry=symmetry != 'NONE',
                                                       smooth_normals=False, seed=seed + k)
            except RuntimeError:
                res = {'CANCELLED'}
        me = work.data
        if res == {'FINISHED'} and me.polygons:
            ok = True
            break
    bpy.data.meshes.remove(base)
    if not ok:
        data = work.data
        bpy.data.objects.remove(work)
        if data.users == 0:
            bpy.data.meshes.remove(data)
        src_bm.free()
        return None, "QuadriFlow could not rebuild this shape: try another density or turn Keep Sharp off"

    # 3. relax + project back onto the design, sharp corners
    bm = bmesh.new()
    bm.from_mesh(me)
    close_holes(bm)
    relax_project(bm, src_bvh, iterations=relax)
    if keep_sharp:
        segs, corners = design_features(src_bm)
        snap_features(bm, segs, corners, edge_length)
        bm.normal_update()
    mark_sharp(bm)
    rep = report(bm, src_bm, src_bvh)
    bm.to_mesh(me)
    bm.free()
    src_bm.free()
    me.use_mirror_x = me.use_mirror_y = me.use_mirror_z = False
    work.matrix_world = place_m
    me.update()
    rep["seconds"] = time.time() - t0
    rep["edge"] = edge_length

    work[SRC_KEY] = src.name
    for k, v in rep.items():
        work[f"modpro_retopo_{k}"] = v
    if src.data is not None and src.data.materials:
        for m in src.data.materials:
            me.materials.append(m)
    if src.type == 'MESH' and len(src.modpro_creases.sets):
        from . import crease
        crease.transfer(src, work, scale_m)
    src.hide_set(True)
    src.hide_render = True
    src["modpro_retopo_hidden"] = True
    return work, rep


def source_of(o):
    if o is None:
        return None
    name = o.get(SRC_KEY)
    return bpy.data.objects.get(name) if name else None


class MODPRO_OT_smart_retopo(bpy.types.Operator):
    """Design first, topology later: rebuild the part as clean, even quads that follow the design (the design stays as a hidden reference)"""
    bl_idname = "modpro.smart_retopo"
    bl_label = "Smart Retopo"
    bl_options = {'REGISTER', 'UNDO'}

    density: EnumProperty(name="Density", default='MEDIUM', items=[
        ('LOW', "Low", "Few big quads: game-ready, background parts"),
        ('MEDIUM', "Medium", "Balanced"),
        ('HIGH', "High", "More detail kept"),
        ('ULTRA', "Ultra", "Close-ups, small details"),
        ('CUSTOM', "Custom", "Choose the edge length yourself")])
    edge_length: FloatProperty(name="Edge Length", default=0.1, min=1e-4, subtype='DISTANCE', precision=4)
    keep_sharp: BoolProperty(name="Keep Sharp Corners", default=True)
    symmetry: EnumProperty(name="Symmetry", default='NONE', items=[
        ('NONE', "None", ""), ('X', "X", "Same topology on both sides of X"),
        ('Y', "Y", ""), ('Z', "Z", "")])
    relax: IntProperty(name="Relax", default=6, min=0, max=50, description="Even out the quads along the surface")
    seed: IntProperty(name="Variation", default=0, min=0, description="Try another layout of the quads")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'MESH', 'CURVE'} and context.mode == 'OBJECT'

    def invoke(self, context, event):
        ui = context.window_manager.modpro_ui
        self.density = ui.retopo_density
        self.edge_length = ui.retopo_edge
        self.keep_sharp = ui.retopo_sharp
        self.symmetry = ui.retopo_symmetry
        self.relax = ui.retopo_relax
        return self.execute(context)

    def execute(self, context):
        o = context.active_object
        src = source_of(o)
        redo = src is not None
        if redo:                       # redo from the design at the new settings
            old = o
            src.hide_set(False)
            data = old.data
            bpy.data.objects.remove(old)
            if data.users == 0:
                bpy.data.meshes.remove(data)
        else:
            src = o
        L = edge_length_for(src, self.density, self.edge_length)
        work, rep = smart_retopo(context, src, L, self.keep_sharp, self.symmetry, self.relax, self.seed)
        if work is None:
            if redo:
                src.hide_set(True)
            self.report({'WARNING'}, rep)
            return {'CANCELLED'}
        self.report({'INFO'}, f"{rep['faces']} faces, {rep['quads']:.0f}% quads, {rep['seconds']:.1f} s")
        return {'FINISHED'}


class MODPRO_OT_retopo_back(bpy.types.Operator):
    """Delete this retopology and show the design again"""
    bl_idname = "modpro.retopo_back"
    bl_label = "Back to Design"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return source_of(context.active_object) is not None

    def execute(self, context):
        o = context.active_object
        src = source_of(o)
        data = o.data
        bpy.data.objects.remove(o)
        if data.users == 0:
            bpy.data.meshes.remove(data)
        src.hide_set(False)
        src.hide_render = False
        if "modpro_retopo_hidden" in src:
            del src["modpro_retopo_hidden"]
        src.select_set(True)
        context.view_layer.objects.active = src
        return {'FINISHED'}


class MODPRO_OT_retopo_compare(bpy.types.Operator):
    """Show/hide the design next to the retopology to compare"""
    bl_idname = "modpro.retopo_compare"
    bl_label = "Compare with Design"

    @classmethod
    def poll(cls, context):
        return source_of(context.active_object) is not None

    def execute(self, context):
        src = source_of(context.active_object)
        show = src.hide_get()
        src.hide_set(not show)
        if show:
            src.display_type = 'WIRE'
        else:
            src.display_type = 'TEXTURED'
        return {'FINISHED'}


classes = (MODPRO_OT_smart_retopo, MODPRO_OT_retopo_back, MODPRO_OT_retopo_compare)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
