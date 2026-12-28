# Mako Mesh — Auto Seams + UV for retopo meshes
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Auto Seams + UV for retopo meshes: seams where a texture artist would put them, then unwrap and pack.

Seams come from (each can be turned off):
  patch borders  where the patch id changes (Patch Pattern / Quad Draw patches, 'modpro_patch'), face sets and
                 materials
  hard edges     edges marked sharp
  angle          edges sharper than the angle
  your seams     kept
Then every island is made flat-able: a closed island (a ball, a capsule) gets a cut around its middle, a tube (two
or more open loops) gets a cut joining its loops. Unwrap (angle based), the same texel density on every island,
pack into 0-1 or across UDIM tiles (each tile keeps the same density)."""
import heapq
import math
import time

import bpy
import bmesh
from bpy.props import BoolProperty, FloatProperty, IntProperty
from mathutils import Vector


# ---------------------------------------------------------------------------------------------------------------
# seams
# ---------------------------------------------------------------------------------------------------------------

def _islands(bm, cut):
    """Faces grouped across edges that aren't cut(e)."""
    seen = set()
    out = []
    for f0 in bm.faces:
        if f0 in seen:
            continue
        comp, stack = [], [f0]
        seen.add(f0)
        while stack:
            f = stack.pop()
            comp.append(f)
            for e in f.edges:
                if cut(e):
                    continue
                for g in e.link_faces:
                    if g not in seen:
                        seen.add(g)
                        stack.append(g)
        out.append(comp)
    return out


def _open_loops(faces, cut):
    """Groups of connected open edges (mesh border or cut) around an island."""
    fs = set(faces)
    edges = set()
    for f in faces:
        for e in f.edges:
            if cut(e) or len([g for g in e.link_faces if g in fs]) < 2:
                edges.add(e)
    adj = {}
    for e in edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    seen, loops = set(), []
    for e0 in edges:
        if e0 in seen:
            continue
        comp, stack = set(), [e0]
        while stack:
            e = stack.pop()
            if e in comp:
                continue
            comp.add(e)
            for v in e.verts:
                stack.extend(x for x in adj[v] if x not in comp)
        seen |= comp
        loops.append({v for e in comp for v in e.verts})
    return loops


def _path(faces, src, dst):
    """Shortest edge path inside the island from any vertex of src to any of dst (list of edges)."""
    fs = set(faces)
    verts = {v for f in faces for v in f.verts}
    dist = {v: 0.0 for v in src}
    prev = {}
    pq = [(0.0, id(v), v) for v in src]
    heapq.heapify(pq)
    while pq:
        d, _i, v = heapq.heappop(pq)
        if d > dist.get(v, 1e30):
            continue
        if v in dst:
            out = []
            while v in prev:
                e = prev[v]
                out.append(e)
                v = e.other_vert(v)
            return out
        for e in v.link_edges:
            if not any(g in fs for g in e.link_faces):
                continue
            w = e.other_vert(v)
            if w not in verts:
                continue
            nd = d + e.calc_length()
            if nd < dist.get(w, 1e30):
                dist[w] = nd
                prev[w] = e
                heapq.heappush(pq, (nd, id(w), w))
    return []


def _cut_closed(faces):
    """A closed island: seams on the edges between the faces above and below its middle (across its longest
    side), so it opens into two caps."""
    cs = [f.calc_center_median() for f in faces]
    lo = Vector((min(c.x for c in cs), min(c.y for c in cs), min(c.z for c in cs)))
    hi = Vector((max(c.x for c in cs), max(c.y for c in cs), max(c.z for c in cs)))
    ax = max(range(3), key=lambda i: hi[i] - lo[i])
    mid = (lo[ax] + hi[ax]) / 2
    above = {f for f, c in zip(faces, cs) if c[ax] > mid}
    n = 0
    for f in faces:
        if f in above:
            continue
        for e in f.edges:
            if any(g in above for g in e.link_faces):
                e.seam = True
                n += 1
    return n


def auto_seams(bm, angle=math.radians(60), patch_borders=True, hard_edges=True, use_angle=True,
               keep_existing=True, fix_islands=True):
    """Mark seams on bm. Returns how many edges became seams (new ones)."""
    if not keep_existing:
        for e in bm.edges:
            e.seam = False
    before = sum(1 for e in bm.edges if e.seam)
    pl = bm.faces.layers.int.get("modpro_patch")
    fsl = bm.faces.layers.int.get(".sculpt_face_set")
    for e in bm.edges:
        if e.seam:
            continue
        lf = e.link_faces
        if len(lf) != 2:
            continue
        a, b = lf
        if patch_borders and ((pl is not None and a[pl] != b[pl]) or (fsl is not None and a[fsl] != b[fsl])
                              or a.material_index != b.material_index):
            e.seam = True
        elif hard_edges and not e.smooth:
            e.seam = True
        elif use_angle and e.calc_face_angle(0.0) > angle:
            e.seam = True
    if fix_islands:
        cut = lambda e: e.seam
        for faces in _islands(bm, cut):
            loops = _open_loops(faces, cut)
            if not loops:
                _cut_closed(faces)
                continue
            guard = 0
            while len(loops) > 1 and guard < 8:          # a tube: join its open loops with a cut
                guard += 1
                p = _path(faces, loops[0], set().union(*loops[1:]))
                if not p:
                    break
                for e in p:
                    e.seam = True
                loops = _open_loops(faces, cut)
    return sum(1 for e in bm.edges if e.seam) - before


# ---------------------------------------------------------------------------------------------------------------
# UV islands, density, UDIM
# ---------------------------------------------------------------------------------------------------------------

def _poly_area2(pts):
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2


def island_density(bm, uv, mw, islands):
    """sqrt(UV area / 3D area) per island (relative texel density)."""
    out = []
    for faces in islands:
        a2 = sum(_poly_area2([l[uv].uv for l in f.loops]) for f in faces)
        a3 = 0.0
        for f in faces:
            co = [mw @ v.co for v in f.verts]
            for i in range(1, len(co) - 1):
                a3 += (co[i] - co[0]).cross(co[i + 1] - co[0]).length / 2
        out.append(math.sqrt(a2 / a3) if a3 > 1e-12 and a2 > 0 else 0.0)
    return out


def island_bad(faces, uv, mw, max_spread=0.45):
    """The island's unwrap is poor: faces folded over (UV winding against the rest) or texel size varying a lot
    from face to face (spread = std / mean of sqrt(UV area / 3D area))."""
    sizes, signs = [], 0
    for f in faces:
        p = [l[uv].uv for l in f.loops]
        s2 = 0.0
        for i in range(len(p)):
            s2 += p[i].x * p[(i + 1) % len(p)].y - p[(i + 1) % len(p)].x * p[i].y
        co = [mw @ v.co for v in f.verts]
        a3 = sum((co[i] - co[0]).cross(co[i + 1] - co[0]).length / 2 for i in range(1, len(co) - 1))
        if a3 > 1e-12:
            sizes.append(math.sqrt(abs(s2) / 2 / a3))
        signs += 1 if s2 > 0 else -1
    if abs(signs) < len(faces) - 1:                  # some faces flipped
        return True
    if not sizes:
        return False
    m = sum(sizes) / len(sizes)
    if m <= 0:
        return True
    sd = math.sqrt(sum((x - m) ** 2 for x in sizes) / len(sizes))
    return sd / m > max_spread


def _scale_uv(faces, uv, k, about):
    done = set()
    for f in faces:
        for l in f.loops:
            if l in done:
                continue
            done.add(l)
            l[uv].uv = about + (l[uv].uv - about) * k


TARGET_COVERAGE = 0.70        # share of the 0-1 square the islands should fill
MAX_SPLITS = 6                # at most this many extra cuts to reach it
SPLIT_FACES = 20000           # denser parts get no extra cuts (each try is a full unwrap + pack)
SPLIT_SECONDS = 45.0          # safety net only: no new cut after this long


def auto_unwrap(context, objs, angle=math.radians(60), patch_borders=True, hard_edges=True, use_angle=True,
                keep_existing=True, margin=None, udim_tiles=1, tex_size=2048, rotate=True, margin_px=4,
                target_coverage=TARGET_COVERAGE):
    """Seams + unwrap + equal density + pack for objs (meshes). Returns a dict report (coverage = share of the
    0-1 square, or of the tiles, covered by islands). margin: in UV units; None = margin_px pixels of tex_size.
    Hidden faces stay hidden and the face selection comes back as it was."""
    rep = {"seams": 0, "islands": 0, "tiles": udim_tiles, "density_spread": 0.0, "coverage": 0.0, "splits": 0}
    objs = [o for o in objs if o.type == 'MESH' and len(o.data.polygons)]
    if not objs:
        return None
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    if margin is None:
        margin = max(0.0, margin_px) / float(max(16, tex_size))
    saved = {}
    for o in objs:
        ps = o.data.polygons
        hid = [False] * len(ps)
        sel = [False] * len(ps)
        ps.foreach_get("hide", hid)
        ps.foreach_get("select", sel)
        saved[o.name] = (hid, sel)
    for o in context.selected_objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
        me = o.data
        if not me.uv_layers:
            me.uv_layers.new(name="UVMap")
        bm = bmesh.new()
        bm.from_mesh(me)
        rep["seams"] += auto_seams(bm, angle, patch_borders, hard_edges, use_angle, keep_existing)
        bm.to_mesh(me)
        bm.free()
    context.view_layer.objects.active = objs[0]
    ts = context.scene.tool_settings
    sync = ts.use_uv_select_sync
    ts.use_uv_select_sync = False             # UV ops act on the selected faces only (UDIM packs tile by tile)
    try:
        _unwrap_pack(context, objs, rep, margin, udim_tiles, tex_size, rotate, target_coverage)
    finally:
        ts.use_uv_select_sync = sync
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in objs:                               # the user's hidden faces and selection come back
            hid, sel = saved.get(o.name, (None, None))
            if hid is not None and len(hid) == len(o.data.polygons):
                restore_faces(o.data, hid, sel)
            o["modpro_uv_coverage"] = round(rep.get("coverage", 0.0) * 100.0, 1)
    return rep


def restore_faces(me, hid, sel):
    """Face hide / select flags back, vertices and edges following their faces."""
    me.polygons.foreach_set("select", sel)
    me.polygons.foreach_set("hide", hid)
    vsel = [False] * len(me.vertices)
    vhid = [True] * len(me.vertices)
    esel = [False] * len(me.edges)
    ehid = [True] * len(me.edges)
    ek = {k: i for i, k in enumerate(me.edge_keys)}
    for p in me.polygons:
        for v in p.vertices:
            vsel[v] = vsel[v] or p.select
            vhid[v] = vhid[v] and p.hide
        for k in p.edge_keys:
            i = ek.get(k)
            if i is not None:
                esel[i] = esel[i] or p.select
                ehid[i] = ehid[i] and p.hide
    me.vertices.foreach_set("select", vsel)
    me.vertices.foreach_set("hide", vhid)
    me.edges.foreach_set("select", esel)
    me.edges.foreach_set("hide", ehid)
    me.update()


def uv_coverage(objs, tiles=1):
    """Share of the UV square (or of the tiles) covered by the islands (edit-mode bmesh)."""
    tot = 0.0
    for o in objs:
        bm = bmesh.from_edit_mesh(o.data)
        uv = bm.loops.layers.uv.active
        if uv is None:
            continue
        tot += sum(_poly_area2([l[uv].uv for l in f.loops]) for f in bm.faces)
    return tot / max(1, tiles)


def _pack(margin, rotate, shape, rot_method='CARDINAL'):
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.select_all(action='SELECT')
    kw = dict(udim_source='CLOSEST_UDIM', rotate=rotate, scale=True, margin=margin, shape_method=shape)
    try:
        bpy.ops.uv.pack_islands(rotate_method=rot_method, margin_method='ADD', **kw)
    except TypeError:                                # older Blender: no rotate / margin method
        bpy.ops.uv.pack_islands(**kw)


def _mean_fill(objs):
    """Area-weighted share of their bounding boxes the islands fill (1 = rectangles: box packing is exact)."""
    tot = acc = 0.0
    for o in objs:
        bm = bmesh.from_edit_mesh(o.data)
        uv = bm.loops.layers.uv.active
        for faces in _islands(bm, lambda e: e.seam or len(e.link_faces) != 2):
            fill, a = _island_fill(faces, uv)
            tot += a
            acc += a * fill
    return acc / tot if tot > 0 else 1.0


def _snapshot(objs):
    out = []
    for o in objs:
        bm = bmesh.from_edit_mesh(o.data)
        uv = bm.loops.layers.uv.active
        out.append((o, [e.seam for e in bm.edges], [l[uv].uv.copy() for f in bm.faces for l in f.loops]))
    return out


def _restore(snap):
    for o, seams, uvs in snap:
        bm = bmesh.from_edit_mesh(o.data)
        uv = bm.loops.layers.uv.active
        for e, sm in zip(bm.edges, seams):
            e.seam = sm
        it = iter(uvs)
        for f in bm.faces:
            for l in f.loops:
                l[uv].uv = next(it)
        bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)


def _unwrap_all(objs, margin):
    bpy.ops.mesh.select_all(action='SELECT')
    bpy.ops.uv.select_all(action='SELECT')
    bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=margin)
    recut = 0
    for _round in range(4):                          # islands that came out stretched or folded: cut in two, redo
        cut = 0
        for o in objs:
            bm = bmesh.from_edit_mesh(o.data)
            uv = bm.loops.layers.uv.active
            for faces in _islands(bm, lambda e: e.seam or len(e.link_faces) != 2):
                if len(faces) >= 8 and island_bad(faces, uv, o.matrix_world):
                    cut += _cut_closed(faces)
            bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)
        recut += cut
        if not cut:
            break
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.uv.select_all(action='SELECT')
        bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=margin)
    return recut


def _equal_density(objs, tex_size):
    for o in objs:                                   # the same texel density on every island of every part
        bm = bmesh.from_edit_mesh(o.data)
        uv = bm.loops.layers.uv.active
        isl = _islands(bm, lambda e: e.seam or len(e.link_faces) != 2)
        ds = island_density(bm, uv, o.matrix_world, isl)
        for faces, d in zip(isl, ds):
            if d > 0:
                cs = [l[uv].uv for f in faces for l in f.loops]
                c = sum(cs, Vector((0.0, 0.0))) / len(cs)
                _scale_uv(faces, uv, (1024.0 / tex_size) / d, c)
        bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)


def _island_fill(faces, uv):
    """UV area of the island / area of its bounding box (1 = a rectangle, ~0.785 = a disk, low = an L or a ring)."""
    us = [l[uv].uv for f in faces for l in f.loops]
    w = max(u.x for u in us) - min(u.x for u in us)
    h = max(u.y for u in us) - min(u.y for u in us)
    a = sum(_poly_area2([l[uv].uv for l in f.loops]) for f in faces)
    return (a / (w * h) if w * h > 1e-12 else 1.0), a


def _split_worst(objs, min_faces=24):
    """Cut the island that wastes the most room (big, and far from filling its box) in two. Returns the new seam
    edges as (object, edge index) to take back if it did not help, or [] when nothing is worth cutting."""
    best = None
    for o in objs:
        bm = bmesh.from_edit_mesh(o.data)
        uv = bm.loops.layers.uv.active
        for faces in _islands(bm, lambda e: e.seam or len(e.link_faces) != 2):
            if len(faces) < min_faces:
                continue
            fill, a = _island_fill(faces, uv)
            waste = a * (1.0 / max(fill, 1e-3) - 1.0)
            if fill < 0.9 and (best is None or waste > best[0]):
                best = (waste, o, faces)
    if best is None:
        return []
    _w, o, faces = best
    bm = bmesh.from_edit_mesh(o.data)
    bm.edges.index_update()
    before = {e for f in faces for e in f.edges if e.seam}
    _cut_closed(faces)
    new = [(o, e.index) for f in faces for e in f.edges if e.seam and e not in before]
    bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)
    return list(set(new))


def _unwrap_pack(context, objs, rep, margin, udim_tiles, tex_size, rotate, target=TARGET_COVERAGE):
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.reveal(select=False)                # every face is unwrapped; auto_unwrap hides them again after
    rep["recut"] = _unwrap_all(objs, margin)
    _equal_density(objs, tex_size)
    if udim_tiles <= 1:
        nf = sum(len(o.data.polygons) for o in objs)

        def pack():
            # box-like islands (hard-surface parts): rectangle packing, instant and as tight as it gets for them.
            # Rounded islands (organic): Blender's shape packer nests them (it is slow on a few box islands)
            _pack(margin, rotate, 'AABB')
            c = uv_coverage(objs)
            if c >= target or _mean_fill(objs) > 0.9:
                return c
            snap = _snapshot(objs)
            _pack(margin, rotate, 'CONCAVE')
            c2 = uv_coverage(objs)
            if c2 < c:
                _restore(snap)
                return c
            return c2
        cov = pack()
        # still under the target: cut the island wasting the most room in two, unwrap and pack again; the best
        # layout seen is kept (cuts that did not help are taken back)
        best = (cov, _snapshot(objs), 0) if cov < target else None
        t0 = time.time()
        k = 0
        for k in range(MAX_SPLITS if target > 0 and nf <= SPLIT_FACES else 0):
            if cov >= target or time.time() - t0 > SPLIT_SECONDS:
                break
            if not _split_worst(objs):
                break
            _unwrap_all(objs, margin)
            _equal_density(objs, tex_size)
            cov = pack()
            if cov > best[0]:
                best = (cov, _snapshot(objs) if cov < target else None, k + 1)
        if best is not None:
            if best[0] > cov and best[1] is not None:
                _restore(best[1])
                cov = best[0]
            rep["splits"] = best[2]
        rep["coverage"] = cov
    else:
        per_obj = []
        for o in objs:
            bm = bmesh.from_edit_mesh(o.data)
            uv = bm.loops.layers.uv.active
            isl = _islands(bm, lambda e: e.seam or len(e.link_faces) != 2)
            per_obj.append((o, isl))
        # all parts' islands share the tiles
        allisl = [(o, f) for o, isl in per_obj for f in isl]
        areas = []
        for o, faces in allisl:
            uv = bmesh.from_edit_mesh(o.data).loops.layers.uv.active
            areas.append(sum(_poly_area2([l[uv].uv for l in f.loops]) for f in faces))
        load = [0.0] * udim_tiles
        tile_of = {}
        for i in sorted(range(len(allisl)), key=lambda i: -areas[i]):
            t = min(range(udim_tiles), key=lambda t: load[t])
            load[t] += areas[i]
            tile_of[i] = t
        # pack tile by tile: only that tile's faces selected, packed in 0-1, then moved to the tile
        for t in range(udim_tiles):
            mine = [allisl[i] for i in range(len(allisl)) if tile_of[i] == t]
            if not mine:
                continue
            for o in objs:
                bm = bmesh.from_edit_mesh(o.data)
                for f in bm.faces:
                    f.select = False
            for o, faces in mine:
                for f in faces:
                    f.select = True
            for o in objs:
                bm = bmesh.from_edit_mesh(o.data)
                bm.select_flush_mode()
                bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)
            bpy.ops.uv.select_all(action='SELECT')
            try:
                bpy.ops.uv.pack_islands(udim_source='CLOSEST_UDIM', rotate=rotate, rotate_method='CARDINAL',
                                        scale=True, margin_method='FRACTION', margin=margin, shape_method='CONCAVE')
            except TypeError:
                bpy.ops.uv.pack_islands(udim_source='CLOSEST_UDIM', rotate=rotate, scale=True, margin=margin,
                                        shape_method='CONCAVE')
            off = Vector((t % 10, t // 10))
            for o, faces in mine:
                uv = bmesh.from_edit_mesh(o.data).loops.layers.uv.active
                for f in faces:
                    for l in f.loops:
                        l[uv].uv = l[uv].uv + off
            for o in objs:
                bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)
        bpy.ops.mesh.select_all(action='SELECT')
        # each tile was scaled on its own: bring every tile down to the smallest density (still inside its tile)
        dens = {}
        for i, (o, faces) in enumerate(allisl):
            bm = bmesh.from_edit_mesh(o.data)
            uv = bm.loops.layers.uv.active
            d = island_density(bm, uv, o.matrix_world, [faces])[0]
            dens.setdefault(tile_of[i], []).append(d)
        tile_d = {t: sum(v) / len(v) for t, v in dens.items() if v}
        dmin = min(tile_d.values()) if tile_d else 1.0
        for i, (o, faces) in enumerate(allisl):
            bm = bmesh.from_edit_mesh(o.data)
            uv = bm.loops.layers.uv.active
            t = tile_of[i]
            k = dmin / tile_d[t] if tile_d.get(t) else 1.0
            _scale_uv(faces, uv, k, Vector((t % 10, t // 10)))
        for o in objs:
            bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)
        rep["coverage"] = uv_coverage(objs, udim_tiles)
    # report: islands and how even the density came out
    ds = []
    for o in objs:
        bm = bmesh.from_edit_mesh(o.data)
        uv = bm.loops.layers.uv.active
        isl = _islands(bm, lambda e: e.seam or len(e.link_faces) != 2)
        rep["islands"] += len(isl)
        ds += [d for d in island_density(bm, uv, o.matrix_world, isl) if d > 0]
    if ds:
        rep["density_spread"] = (max(ds) - min(ds)) / (sum(ds) / len(ds))


# ---------------------------------------------------------------------------------------------------------------
# operators
# ---------------------------------------------------------------------------------------------------------------

class MODPRO_OT_auto_seams_uv(bpy.types.Operator):
    """Seams where a texture artist would put them (patch borders, hard edges, angle), then unwrap, the same texel
density everywhere and pack (0-1 or UDIM tiles). Closed parts and tubes are opened automatically"""
    bl_idname = "modpro.auto_seams_uv"
    bl_label = "Auto Seams + UV"
    bl_options = {'REGISTER', 'UNDO'}

    patch_borders: BoolProperty(name="Patch Borders", default=True,
                                description="Seams where patches, face sets or materials meet")
    hard_edges: BoolProperty(name="Hard Edges", default=True, description="Seams on edges marked sharp")
    use_angle: BoolProperty(name="By Angle", default=True)
    angle: FloatProperty(name="Angle", default=math.radians(60), min=math.radians(5), max=math.radians(150),
                         subtype='ANGLE')
    keep_existing: BoolProperty(name="Keep My Seams", default=True)
    udim_tiles: IntProperty(name="UDIM Tiles", default=1, min=1, max=20,
                            description="1 = everything in 0-1; more = spread the islands over UDIM tiles "
                                        "(1001, 1002...) at the same texel density")
    margin_px: IntProperty(name="Margin (px)", default=4, min=0, max=64,
                           description="Space between islands, in pixels of the texture size below")
    tex_size: IntProperty(name="Texture Size", default=2048, min=64, max=16384)
    target_coverage: FloatProperty(name="Fill Target", default=TARGET_COVERAGE, min=0.0, max=0.9, subtype='FACTOR',
                                   description="Islands that waste room are cut (up to 6 times) until they fill "
                                               "this much of the square. 0 = never add cuts")
    show_checker: BoolProperty(name="Show Checker", default=False,
                               description="Put a checker on the part right after, to see stretching")

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects) or \
            (context.active_object is not None and context.active_object.type == 'MESH')

    def execute(self, context):
        mode = context.mode
        objs = [o for o in context.selected_objects if o.type == 'MESH'] or [context.active_object]
        rep = auto_unwrap(context, objs, self.angle, self.patch_borders, self.hard_edges, self.use_angle,
                          self.keep_existing, None, self.udim_tiles, self.tex_size, margin_px=self.margin_px,
                          target_coverage=self.target_coverage)
        if rep is None:
            self.report({'WARNING'}, "No faces to unwrap")
            return {'CANCELLED'}
        if self.show_checker:
            from . import uvbake
            if not all(uvbake.checker_on(o) for o in objs):
                bpy.ops.modpro.uv_checker()
        if mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        tiles = f" · {self.udim_tiles} UDIM tiles" if self.udim_tiles > 1 else ""
        cut = f" (+{rep['splits']} cuts to fill)" if rep.get("splits") else ""
        self.report({'INFO'}, f"{rep['islands']} islands{cut} · {rep['coverage'] * 100:.0f}% of the UV square "
                              f"used · {rep['seams']} new seams · density spread "
                              f"{rep['density_spread'] * 100:.0f}%{tiles}")
        return {'FINISHED'}


classes = (MODPRO_OT_auto_seams_uv,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
