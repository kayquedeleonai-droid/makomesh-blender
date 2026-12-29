# Mako Mesh — Smart Retopo: rebuild the finished design as clean, even quads
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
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
GROOVE = (1.3, 2.4)        # guide groove pressed into the voxel copy: half width, depth (in voxels)


def _eval_bm(context, o, matrix):
    dg = context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, depsgraph=dg)
    bm = bmesh.new()
    bm.from_mesh(me)
    bpy.data.meshes.remove(me)
    bm.transform(matrix)
    if matrix.determinant() < 0:      # a mirrored part (negative scale): baking it in turns the faces inside out
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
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


def close_holes(bm, keep=None):
    """QuadriFlow sometimes leaves a tiny hole: fill it, as quads when the hole allows. keep(edge) -> True leaves
    that border open (the seam of a half)."""
    edges = [e for e in bm.edges if e.is_boundary and not (keep and keep(e))]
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


def symmetrize(bm, axis, edge_length, snap_all=True):
    """Make the result exactly symmetric with a clean seam: snap vertices that sit almost on the plane onto it, cut
    at the plane (bisect), drop the negative half, mirror the positive half and weld the seam. QuadriFlow's own
    symmetry left doubled vertices and overlapping faces at the seam."""
    a = 'XYZ'.index(axis)
    eps = max(edge_length * 1e-4, 1e-7)
    snap = edge_length * 0.12
    # snap_all: every vertex near the plane (QuadriFlow's symmetric seam has doubled verts just off it); otherwise
    # only where the surface really crosses the plane (snapping a ridge that only comes close puts a fold there)
    crossing = [v for v in bm.verts if abs(v.co[a]) < snap and v.co[a] != 0.0
                and (snap_all or v.is_boundary
                     or any((e.other_vert(v).co[a] > 0) != (v.co[a] > 0) for e in v.link_edges))]
    for v in crossing:
        v.co[a] = 0.0
    no = Vector((0, 0, 0))
    no[a] = 1.0
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=eps, plane_co=(0, 0, 0),
                           plane_no=no, clear_inner=True)
    neg = [v for v in bm.verts if v.co[a] < -eps]
    if neg:
        bmesh.ops.delete(bm, geom=neg, context='VERTS')
    flat = [f for f in bm.faces if all(abs(v.co[a]) <= eps for v in f.verts)]     # faces lying in the plane
    if flat:
        bmesh.ops.delete(bm, geom=flat, context='FACES_ONLY')
    for v in bm.verts:
        if abs(v.co[a]) <= eps:
            v.co[a] = 0.0
    bmesh.ops.mirror(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], matrix=Matrix.Identity(4),
                     merge_dist=eps * 10, axis=axis)
    bmesh.ops.remove_doubles(bm, verts=[v for v in bm.verts if abs(v.co[a]) <= eps * 10], dist=eps * 10)
    wire = [e for e in bm.edges if not e.link_faces]
    if wire:
        bmesh.ops.delete(bm, geom=wire, context='EDGES')
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    ngons = [f for f in bm.faces if len(f.verts) > 4]
    if ngons:
        bmesh.ops.triangulate(bm, faces=ngons, quad_method='BEAUTY', ngon_method='BEAUTY')
    tris = [f for f in bm.faces if len(f.verts) == 3]
    if tris:                     # the cut turns quads into a triangle + pentagon pair: join triangles back
        bmesh.ops.join_triangles(bm, faces=tris, angle_face_threshold=0.7, angle_shape_threshold=0.9,
                                 cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False,
                                 cmp_materials=False)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.normal_update()


def seam_defects(bm, axis, band):
    """Defects near the symmetry plane (|coord| < band): non-manifold or open edges, doubled verts and
    self-intersecting faces. Defects elsewhere don't depend on how the symmetry was made."""
    from .validate import doubled_verts, self_intersections
    a = 'XYZ'.index(axis)
    near = lambda co: abs(co[a]) < band
    n = sum(1 for e in bm.edges if len(e.link_faces) != 2 and any(near(v.co) for v in e.verts))
    n += sum(1 for v in doubled_verts(bm) if near(v.co))
    n += sum(1 for f in self_intersections(bm)[0] if near(f.calc_center_median()))
    return n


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


def carve_guides(me, lines, width, depth):
    """Steer QuadriFlow with guide strokes: a thin V groove is pressed into the (temporary, voxelised) copy along
    every stroke. QuadriFlow keeps sharp creases as edges of its field, so its loops run along the stroke; the result
    is put back on the real surface afterwards, so the groove never shows. Returns the number of moved vertices."""
    import numpy as np
    n = len(me.vertices)
    if not n or not lines:
        return 0
    co = np.empty(n * 3)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    me.update()
    nr = np.empty(n * 3)
    me.vertices.foreach_get("normal", nr)
    nr = nr.reshape(-1, 3)
    best = np.full(n, np.inf)
    for pts in lines:
        P = np.array([p[:] for p in pts], dtype=np.float64)
        for a, b in zip(P[:-1], P[1:]):
            d = b - a
            L2 = float(d @ d)
            if L2 < 1e-20:
                continue
            lo, hi = np.minimum(a, b) - width, np.maximum(a, b) + width
            m = np.nonzero(((co >= lo) & (co <= hi)).all(1))[0]
            if not len(m):
                continue
            t = np.clip(((co[m] - a) @ d) / L2, 0.0, 1.0)
            dist = np.linalg.norm(co[m] - (a + t[:, None] * d), axis=1)
            best[m] = np.minimum(best[m], dist)
    hit = best < width
    if not hit.any():
        return 0
    co[hit] -= nr[hit] * (depth * (1.0 - best[hit] / width))[:, None]
    me.vertices.foreach_set("co", co.ravel())
    me.update()
    return int(hit.sum())


def manifold_census(me):
    """(open edges, non-manifold edges, non-manifold vertices) of a mesh, numpy-fast."""
    import numpy as np
    ne = len(me.edges)
    if not ne:
        return 0, 0, 0
    le = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("edge_index", le)
    cnt = np.bincount(le, minlength=ne)
    return int((cnt == 1).sum()), int((cnt > 2).sum()), 0


def make_manifold(me):
    """Voxel copies can touch themselves (two surfaces one voxel apart share an edge or a vertex): the faces around
    every non-manifold edge / vertex are cut out, the holes filled, normals made consistent. True when clean."""
    bm = bmesh.new()
    bm.from_mesh(me)
    for _r in range(3):
        bad_e = [e for e in bm.edges if len(e.link_faces) > 2]
        bad_v = [v for v in bm.verts if not v.is_manifold and v.link_faces]
        if not bad_e and not bad_v and all(len(e.link_faces) == 2 for e in bm.edges):
            break
        faces = {f for e in bad_e for f in e.link_faces} | {f for v in bad_v for f in v.link_faces}
        if faces:
            bmesh.ops.delete(bm, geom=list(faces), context='FACES')
        loose = [v for v in bm.verts if not v.link_faces]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context='VERTS')
        bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=0)
        tri = [f for f in bm.faces if len(f.verts) > 4]
        if tri:
            bmesh.ops.triangulate(bm, faces=tri)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    ok = all(len(e.link_faces) == 2 for e in bm.edges) and all(v.is_manifold for v in bm.verts)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return ok


QF_MIN_EDGE = 1e-4      # QuadriFlow's own check: an edge whose ends are this close on every axis counts as zero length


def quadriflow_ready(me):
    """True when Blender's QuadriFlow will take this mesh (the same test it runs: every edge has exactly two faces
    that walk it in opposite directions, and no edge is shorter than QF_MIN_EDGE on all three axes)."""
    import numpy as np
    ne, nl = len(me.edges), len(me.loops)
    if not ne or not nl:
        return False
    le = np.empty(nl, np.int64)
    lv = np.empty(nl, np.int64)
    me.loops.foreach_get("edge_index", le)
    me.loops.foreach_get("vertex_index", lv)
    if (np.bincount(le, minlength=ne) != 2).any():
        return False
    order = np.argsort(le, kind="stable")
    v2 = lv[order].reshape(-1, 2)                     # the two corners of each edge start at different vertices
    if (v2[:, 0] == v2[:, 1]).any():
        return False
    ev = np.empty(ne * 2, np.int64)
    me.edges.foreach_get("vertices", ev)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ev = ev.reshape(-1, 2)
    d = np.abs(co[ev[:, 0]] - co[ev[:, 1]])
    return not (d <= QF_MIN_EDGE).all(axis=1).any()


def weld_short_edges(me, dist=QF_MIN_EDGE * 1.5):
    """Collapse the edges QuadriFlow would call zero length."""
    bm = bmesh.new()
    bm.from_mesh(me)
    short = [e for e in bm.edges if all(abs(a - b) <= dist for a, b in zip(e.verts[0].co, e.verts[1].co))]
    if short:
        bmesh.ops.collapse(bm, edges=short, uvs=False)
        bmesh.ops.dissolve_degenerate(bm, dist=dist * 0.1, edges=bm.edges[:])
        bm.to_mesh(me)
        me.update()
    bm.free()


def smart_retopo(context, src, edge_length, keep_sharp=True, symmetry='NONE', relax=6, seed=0, _mode='SYM',
                 voxel_div=5.0, steer=None):
    """Build '<name> Retopo' from the design. Returns (object, report) or (None, error message).
    With symmetry, three ways are tried until the result is clean (manifold, closed, no self-intersections):
    SYM = QuadriFlow's symmetric mode, then made exactly symmetric (symmetrize); HALF = quads on the +half with the
    seam kept as a border, mirrored and welded (all quads); CUT = plain QuadriFlow cut at the plane and mirrored
    (always clean, a few triangles on the seam)."""
    t0 = time.time()
    scale_m, place_m = _frames(src)
    src_bm = _eval_bm(context, src, scale_m)
    if len(src_bm.faces) < 4:
        src_bm.free()
        return None, "The design has no faces"
    edge_length0 = edge_length
    # very small / very large parts are worked on at a normal size (voxel sizes, QuadriFlow and the tolerances all
    # have limits) and scaled back at the end
    lo = Vector([min(v.co[i] for v in src_bm.verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in src_bm.verts) for i in range(3)])
    big0 = max(hi - lo) or 1.0
    knorm = 4.0 / big0 if (big0 < 0.05 or big0 > 500.0) else 1.0
    if knorm != 1.0:
        src_bm.transform(Matrix.Scale(knorm, 4))
        edge_length = edge_length * knorm
        if steer:
            steer = [[p * knorm for p in pts] for pts in steer]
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
    voxel0 = max(edge_length / voxel_div, big / 380.0)     # voxel_div: voxels per quad edge (Auto Quads: fewer)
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
        rname = r.name                                  # r is freed once applied: never read it afterwards
        with context.temp_override(object=work, active_object=work, selected_objects=[work]):
            try:
                bpy.ops.object.modifier_apply(modifier=rname)
            except RuntimeError:
                pass
        if work.modifiers.get(rname) is not None:       # it could not be applied: don't stack them up
            work.modifiers.remove(work.modifiers[rname])
        me = work.data
        if not me.polygons:
            continue
        make_manifold(me)
        half = symmetry != 'NONE' and _mode == 'HALF'
        if half:                 # fallback: quads on the +half only (seam kept as a border), mirrored afterwards
            hb = bmesh.new()
            hb.from_mesh(me)
            no = Vector((0, 0, 0))
            no['XYZ'.index(symmetry)] = 1.0
            bmesh.ops.bisect_plane(hb, geom=hb.verts[:] + hb.edges[:] + hb.faces[:], dist=voxel0 * 1e-3,
                                   plane_co=(0, 0, 0), plane_no=no, clear_inner=True)
            hb.to_mesh(me)
            hb.free()
            if not me.polygons:
                continue
        if steer:
            vox = voxel0 * f
            carve_guides(me, steer, vox * GROOVE[0], vox * GROOVE[1])
        if not quadriflow_ready(me):
            # QuadriFlow refuses a grid with edges shorter than 1e-4 (voxel copies have a few), and then prints
            # "the mesh needs to be manifold…" even though the part is manifold: weld them first, and
            # if the grid still isn't fit, go to the next one without calling it
            weld_short_edges(me)
            make_manifold(me)
            if not me.polygons or not quadriflow_ready(me):
                continue
        use_sym = symmetry != 'NONE' and _mode == 'SYM'
        me.use_mirror_x = use_sym and symmetry == 'X'
        me.use_mirror_y = use_sym and symmetry == 'Y'
        me.use_mirror_z = use_sym and symmetry == 'Z'
        with context.temp_override(object=work, active_object=work, selected_objects=[work],
                                   selected_editable_objects=[work]):
            try:
                res = bpy.ops.object.quadriflow_remesh(mode='FACES', target_faces=target,
                                                       use_preserve_sharp=keep_sharp or bool(steer),
                                                       use_preserve_boundary=True,
                                                       use_mesh_symmetry=use_sym,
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
        nxt = {'SYM': 'HALF', 'HALF': 'CUT'}.get(_mode) if symmetry in {'X', 'Y', 'Z'} else None
        if nxt:
            # QuadriFlow's mirror mode refuses meshes that are not symmetric to begin with (a sculpt, a scan): build
            # one half with the seam kept as a border, or the whole and cut it, then mirror
            for o in sel:
                if o.name in context.view_layer.objects:
                    o.select_set(True)
            context.view_layer.objects.active = src
            return smart_retopo(context, src, edge_length0, keep_sharp, symmetry, relax, seed, _mode=nxt,
                                voxel_div=voxel_div, steer=None if steer is None else
                                [[p / knorm for p in pts] for pts in steer])
        return None, "QuadriFlow could not rebuild this shape: try another density or turn Keep Sharp off"

    # 3. relax + project back onto the design, sharp corners
    bm = bmesh.new()
    bm.from_mesh(me)
    half = symmetry in {'X', 'Y', 'Z'} and _mode == 'HALF'
    sa = 'XYZ'.index(symmetry) if half else 0
    if half:
        lim = edge_length * 0.25
        close_holes(bm, keep=lambda e: all(abs(v.co[sa]) < lim for v in e.verts))
        seam = [v for v in bm.verts if v.is_boundary and abs(v.co[sa]) < lim]
        for v in seam:
            v.co[sa] = 0.0
    else:
        close_holes(bm)
    relax_project(bm, src_bvh, iterations=relax)
    if half:                     # the seam border stays on the plane
        for v in bm.verts:
            if v.is_boundary and abs(v.co[sa]) < edge_length * 0.5 or v.co[sa] < 0:
                v.co[sa] = 0.0
    if keep_sharp:
        segs, corners = design_features(src_bm)
        snap_features(bm, segs, corners, edge_length)
        bm.normal_update()
    if symmetry in {'X', 'Y', 'Z'}:
        # QuadriFlow's symmetric mode can leave doubled verts / overlapping faces on the seam: cut, mirror, weld
        symmetrize(bm, symmetry, edge_length, snap_all=_mode == 'SYM')
        nxt = {'SYM': 'HALF', 'HALF': 'CUT'}.get(_mode)
        if nxt and seam_defects(bm, symmetry, edge_length * 1.5):
            bm.free()
            src_bm.free()
            data = work.data
            bpy.data.objects.remove(work)
            if data.users == 0:
                bpy.data.meshes.remove(data)
            src.select_set(True)
            context.view_layer.objects.active = src
            return smart_retopo(context, src, edge_length0, keep_sharp, symmetry, relax, seed, _mode=nxt,
                                voxel_div=voxel_div, steer=None if steer is None else
                                [[p / knorm for p in pts] for pts in steer])
    mark_sharp(bm)
    rep = report(bm, src_bm, src_bvh)
    if knorm != 1.0:
        bm.transform(Matrix.Scale(1.0 / knorm, 4))
        rep["dev_max"] /= knorm
        rep["dev_mean"] /= knorm
        edge_length = edge_length0
    bm.to_mesh(me)
    bm.free()
    src_bm.free()
    me.use_mirror_x = me.use_mirror_y = me.use_mirror_z = False
    work.matrix_world = place_m
    me.update()
    rep["seconds"] = time.time() - t0
    rep["edge"] = edge_length

    link_source(work, src)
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


SRC_PTR = "modpro_src_obj"      # an ID pointer to the design: survives renames, never picks another object


def link_source(result, src, key=None):
    """Remember the design of a result (cage / retopo): an object pointer, plus its name for older files."""
    result[key or SRC_KEY] = src.name
    try:
        result[SRC_PTR] = src
    except (TypeError, ValueError):
        pass


def source_from(o, key):
    """The design a result was made from: by pointer (renames are fine; a deleted design gives None, never a new
    object that took its name); files from before the pointer fall back to the stored name."""
    if o is None:
        return None
    if SRC_PTR in o.keys():
        ptr = o.get(SRC_PTR)
        if isinstance(ptr, bpy.types.Object) and bpy.data.objects.get(ptr.name) == ptr and ptr is not o:
            return ptr
        return None
    name = o.get(key)
    src = bpy.data.objects.get(name) if name else None
    return src if src is not o else None


def in_view_layer(context, ob):
    """False when the object can't be shown (its collection is excluded / not in this view layer)."""
    return ob is not None and context.view_layer.objects.get(ob.name) == ob


EXCLUDED_MSG = ("The design '{name}' is in a collection that is excluded from this view layer: include it again "
                "(the checkbox in the Outliner) and retry")


def source_of(o):
    return source_from(o, SRC_KEY)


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
        if redo and not in_view_layer(context, src):
            self.report({'WARNING'}, EXCLUDED_MSG.format(name=src.name))
            return {'CANCELLED'}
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
        if not in_view_layer(context, src):           # nothing is deleted when the design can't come back
            self.report({'WARNING'}, EXCLUDED_MSG.format(name=src.name))
            return {'CANCELLED'}
        data = o.data
        bpy.data.objects.remove(o)
        if data.users == 0:
            bpy.data.meshes.remove(data)
        src.hide_set(False)
        src.hide_render = False
        if "modpro_retopo_hidden" in src:
            del src["modpro_retopo_hidden"]
        for c in src.children:                        # an SDF Blend baked to quads: its parts come back too
            if c.get("modpro_sdf_bake_hidden"):
                c.hide_set(False)
                del c["modpro_sdf_bake_hidden"]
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
        if not in_view_layer(context, src):
            self.report({'WARNING'}, EXCLUDED_MSG.format(name=src.name))
            return {'CANCELLED'}
        show = src.hide_get()
        src.hide_set(not show)
        if show:
            src.display_type = 'WIRE'
        else:
            src.display_type = 'TEXTURED'
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Quad Draw slide, callable (scripts, F9): the same slide as Ctrl+Shift+MMB in Quad Draw, outside its modal
# ---------------------------------------------------------------------------

def slide_loop(context, obj, edge, t, on_surface=True):
    """Slide the edge loop through `edge` (a BMEdge of obj's edit mesh) along its ring: t in -0.95..0.95 is the
    fraction of the way to the neighbour loop on side A (t > 0) or side B (t < 0). With on_surface the vertices are
    put back on the Live surface (as Quad Draw does). Returns the number of vertices moved."""
    from . import quaddraw as Q
    loop = Q.edge_loop(edge)
    vs, sides = Q.slide_sides(loop)
    if not vs:
        return 0
    t = max(-0.95, min(0.95, t))
    mw = obj.matrix_world
    orig = [mw @ v.co for v in vs]
    moved = 0
    for v, o, (a, b) in zip(vs, orig, sides):
        tgt = a if t >= 0 else b
        if tgt is None:
            continue
        w = o.lerp(mw @ tgt.co, abs(t))
        if on_surface:
            c = Q._closest(context, w)
            if c is not None:
                w = c[0] + c[1] * Q._lift(obj)
        v.co = mw.inverted() @ w
        moved += 1
    return moved


class MODPRO_OT_qd_slide_loop(bpy.types.Operator):
    """Slide the selected edge loop along its ring, staying on the Live surface (Quad Draw's Ctrl+Shift+MMB slide
as a regular tool: F9 / redo and scripts can set the amount)"""
    bl_idname = "modpro.qd_slide_loop"
    bl_label = "Slide Loop (Quad Draw)"
    bl_options = {'REGISTER', 'UNDO'}

    factor: FloatProperty(name="Factor", default=0.5, min=-0.95, max=0.95, subtype='FACTOR',
                          description="How far towards the next loop (negative: the other side)")
    on_surface: BoolProperty(name="Stay on Surface", default=True,
                             description="Put the vertices back on the Live surface after sliding")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        sel = [e for e in bm.edges if e.select]
        e = bm.select_history.active if isinstance(bm.select_history.active, bmesh.types.BMEdge) else None
        e = e or (sel[0] if sel else None)
        if e is None:
            self.report({'WARNING'}, "Select an edge of the loop to slide")
            return {'CANCELLED'}
        n = slide_loop(context, obj, e, self.factor, self.on_surface)
        if not n:
            self.report({'WARNING'}, "This edge has no loop to slide along (needs quads on both sides)")
            return {'CANCELLED'}
        bmesh.update_edit_mesh(obj.data)
        return {'FINISHED'}


classes = (MODPRO_OT_smart_retopo, MODPRO_OT_retopo_back, MODPRO_OT_retopo_compare, MODPRO_OT_qd_slide_loop)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
