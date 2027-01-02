# Mako Mesh — Blend Union: a smooth fillet where intersecting parts meet
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Blend Union: join parts that go into each other with a smooth, rounded fillet where they meet, instead of a hard
crease — and leave everything else exactly as it was.

How it works (one editable History step, "Blend Union"):
1. Union: an Exact boolean of the part's overlapping pieces (Self Intersection on; UVs, materials, flat / smooth
   shading and sharp edges kept). Each piece is numbered first, so the seam is exactly the boolean's intersection
   edges whose two faces come from different pieces.
2. Rolling-ball sweep: along each seam loop, sections every Radius·(π/2)/Resolution. Per section the centre of the
   ball of the Radius that touches both parts is solved (equidistant from the two pieces, from the nearest points),
   the two contact points are where it rests on each part, and the cross-section is the ball's arc between them
   (Smoothness eases it into a longer, curvature-continuous curve). The arc is closed under the surface into a thin
   solid ("fillet tube") — quads, Resolution segments across.
3. Union again (part ∪ fillet tubes, Exact): outside the fillet the parts are untouched (deviation 0); the arc's ends
   dip a hair under the surfaces so the cut is clean, and the thin slivers that leaves on the contact lines are
   merged. A spot where the seam turns tighter than the ball (the fillet would fold through itself) or where the
   union goes wrong is left sharp and reported, so the result is always closed.
The fillet faces are smooth-shaded and kept as a "Blend Band" vertex group for other tools.

Soft (SDF) mode (Blender 5.3+): the same parts as a live SDF Blend (sdf.py) — a soft, voxel-remeshed blend of
everything (smoother joins, but the whole part is remeshed).
"""

from math import cos, pi, radians, sin, sqrt

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from . import hsteps

SEAM = "mako_bu_seam"
GROUP = "Mako Blend Union"
BAND_VG = "Blend Band"
TMP = "Mako_bu_tmp"
LAST = {}


def _upd(self, context):
    from . import history
    history._step_upd(self, context)


hsteps.fields({
    "bu_radius": FloatProperty(name="Radius", default=0.1, min=1e-5, subtype='DISTANCE', precision=4, step=1,
                               update=_upd, description="Radius of the rounded fillet where the parts meet"),
    "bu_res": IntProperty(name="Resolution", default=8, min=2, max=48, update=_upd,
                          description="Segments across the fillet (density of the mesh near the seam)"),
    "bu_smooth": FloatProperty(name="Smoothness", default=0.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                               description="0 = exact round fillet (rolling ball). Higher = a softer blend that "
                                           "eases into the surfaces (curvature continuous)"),
    "bu_quads": BoolProperty(name="Quads", default=True, update=_upd,
                             description="Join the triangles the union leaves on the fillet into quads"),
    "bu_hole": BoolProperty(name="Hole Tolerant", default=False, update=_upd,
                            description="For open or non-manifold pieces: slower, but the union still works"),
})


# --------------------------------------------------------------------------- 1 union + seam
def union_group():
    g = bpy.data.node_groups.get(GROUP)
    if g is not None and g.get("mako_bu") == 3:
        return g
    if g is not None:
        bpy.data.node_groups.remove(g)
    g = bpy.data.node_groups.new(GROUP, 'GeometryNodeTree')
    g["mako_bu"] = 3
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    boo = N.new('GeometryNodeMeshBoolean')
    boo.name = "Boolean"
    boo.operation = 'UNION'
    boo.solver = 'EXACT'
    L.new(gi.outputs[0], boo.inputs[1])
    si = boo.inputs.get("Self Intersection")
    if si is not None:
        si.default_value = True
    st = N.new('GeometryNodeStoreNamedAttribute')
    st.data_type = 'FLOAT'
    st.domain = 'EDGE'
    st.inputs["Name"].default_value = SEAM
    L.new(boo.outputs["Mesh"], st.inputs["Geometry"])
    L.new(boo.outputs["Intersecting Edges"], st.inputs["Value"])
    L.new(st.outputs[0], go.inputs[0])
    return g


FLAT, SHARP = "mako_bu_flat", "mako_bu_sharp"


def _shading(out):
    fl = out.faces.layers.int.get(FLAT)
    sl = out.edges.layers.int.get(SHARP)
    if fl is not None:
        for f in out.faces:
            f.smooth = not f[fl]
        out.faces.layers.int.remove(fl)
    if sl is not None:
        for e in out.edges:
            e.smooth = not e[sl]
        out.edges.layers.int.remove(sl)
    return out


def union_bm(bm, hole=False, fast=True):
    """Exact self-union of bm's pieces. Returns a new bmesh with the SEAM edge layer (1 on intersection edges). Flat
    shading and sharp edges are carried through as attributes (the boolean node drops them)."""
    fl = bm.faces.layers.int.get(FLAT) or bm.faces.layers.int.new(FLAT)
    sl = bm.edges.layers.int.get(SHARP) or bm.edges.layers.int.new(SHARP)
    for f in bm.faces:
        f[fl] = 0 if f.smooth else 1
    for e in bm.edges:
        e[sl] = 0 if e.smooth else 1
    if not hole and fast:
        from . import bakefinal
        out = bakefinal.union(bm)
        if out is not None:
            bm.faces.layers.int.remove(bm.faces.layers.int[FLAT])
            bm.edges.layers.int.remove(bm.edges.layers.int[SHARP])
            return _shading(out)
        fl, sl = bm.faces.layers.int[FLAT], bm.edges.layers.int[SHARP]
    me = bpy.data.meshes.new(TMP)
    bm.to_mesh(me)
    bm.faces.layers.int.remove(fl)
    bm.edges.layers.int.remove(sl)
    ob = bpy.data.objects.new(TMP, me)
    sc = bpy.context.scene
    sc.collection.objects.link(ob)
    res = None
    try:
        mod = ob.modifiers.new("Union", 'NODES')
        g = union_group()
        ht = g.nodes["Boolean"].inputs.get("Hole Tolerant")
        if ht is not None and ht.default_value != bool(hole):
            ht.default_value = bool(hole)
        mod.node_group = g
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        ev = ob.evaluated_get(dg)
        res = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        out = bmesh.new()
        out.from_mesh(res)
        return _shading(out)
    finally:
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        if res is not None:
            bpy.data.meshes.remove(res)


def seam_edges(bm):
    """The edges where two parts meet: the boolean's intersection edges whose two faces come from different parts
    (the boolean also flags the new edges it adds inside a cut face). Else the concave hard edges."""
    lay = bm.edges.layers.float.get(SEAM)
    pl = bm.faces.layers.int.get(PIECE)

    def real(e):
        if lay is None or e[lay] <= 0.5 or len(e.link_faces) != 2:
            return False
        return pl is None or e.link_faces[0][pl] != e.link_faces[1][pl]
    seam = [e for e in bm.edges if real(e)]
    if lay is not None:
        for e in bm.edges:                 # keep it a clean 0 / 1
            e[lay] = 1.0 if real(e) else 0.0
    if seam:
        return seam, "intersections"
    seam = [e for e in bm.edges if e.is_manifold and e.calc_face_angle_signed(0.0) < -radians(20)]
    return seam, "concave edges"


# --------------------------------------------------------------------------- 2 the rolling-ball sweep
PIECE, FIL = "mako_bu_piece", "mako_bu_fil"


def tag_pieces(bm):
    """Number the connected pieces (face layer PIECE): the boolean carries it, so each face of the union says which
    part it came from."""
    lay = bm.faces.layers.int.get(PIECE) or bm.faces.layers.int.new(PIECE)
    left = set(bm.faces)
    k = 0
    for f0 in sorted(bm.faces, key=lambda f: f.index):
        if f0 not in left:
            continue
        stack = [f0]
        left.discard(f0)
        while stack:
            f = stack.pop()
            f[lay] = k
            for e in f.edges:
                for g in e.link_faces:
                    if g in left:
                        left.discard(g)
                        stack.append(g)
        k += 1
    return k


def chains(seam):
    """Seam edges → ordered point chains [(verts, closed)], broken where more than two seam edges meet."""
    adj = {}
    for e in seam:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    used = set()
    out = []
    starts = [v for v, es in adj.items() if len(es) != 2] + list(adj)
    for v0 in starts:
        for e0 in adj[v0]:
            if e0 in used:
                continue
            pts, v, e = [v0], v0, e0
            closed = False
            while True:
                used.add(e)
                v = e.other_vert(v)
                if v is v0:
                    closed = True
                    break
                pts.append(v)
                nxt = [x for x in adj[v] if x not in used] if len(adj[v]) == 2 else []
                if not nxt:
                    break
                e = nxt[0]
            out.append((pts, closed))
    return out


def resample(pts, closed, step):
    co = [v.co.copy() for v in pts]
    if closed:
        co.append(co[0])
    seg = [(co[i + 1] - co[i]).length for i in range(len(co) - 1)]
    L = sum(seg)
    if L < 1e-12:
        return [], L
    n = max(int(round(L / step)), 3 if closed else 1)
    out = []
    i, acc = 0, 0.0
    for k in range(n + (0 if closed else 1)):
        t = L * k / n
        while i < len(seg) - 1 and acc + seg[i] < t:
            acc += seg[i]
            i += 1
        u = 0.0 if seg[i] < 1e-12 else min(max((t - acc) / seg[i], 0.0), 1.0)
        out.append(co[i].lerp(co[i + 1], u))
    return out, L


def piece_bvh(bm, piece):
    lay = bm.faces.layers.int[PIECE]
    faces = [f for f in bm.faces if f[lay] == piece]
    if not faces:
        return None, []
    vs = sorted({v for f in faces for v in f.verts}, key=lambda v: v.index)
    idx = {v: i for i, v in enumerate(vs)}
    return BVHTree.FromPolygons([v.co for v in vs], [[idx[v] for v in f.verts] for f in faces]), faces


def solve_ball(s, na, nb, r, A, B, iters=24):
    """Centre of the ball of radius r touching both surfaces near the seam point s, and the two contact points."""
    nbis = na + nb
    if nbis.length < 1e-9:
        return None
    c = s + nbis.normalized() * (r / max(sqrt((1 + na.dot(nb)) / 2), 0.2))
    a = b = None
    for _i in range(iters):
        ha, hb = A.find_nearest(c), B.find_nearest(c)
        if ha[0] is None or hb[0] is None:
            return None
        a, b = ha[0], hb[0]
        da, db = (c - a), (c - b)
        if da.length < 1e-12 or db.length < 1e-12:
            return None
        if da.dot(ha[1]) < 0:                 # the centre went inside a part: out along its normal
            da = -da
        if db.dot(hb[1]) < 0:
            db = -db
        step = da.normalized() * (r - da.length) + db.normalized() * (r - db.length)
        c = c + step * 0.7
        if step.length < r * 1e-6:
            break
    ha, hb = A.find_nearest(c), B.find_nearest(c)
    a, b = ha[0], hb[0]
    if abs((c - a).length - r) > r * 0.02 or abs((c - b).length - r) > r * 0.02:
        return None
    return c, a, ha[1], b, hb[1]


def _depth(bvh, p, n, cap):
    """How deep the solid goes under p (ray along -n), capped."""
    hit = bvh.ray_cast(p - n * (cap * 1e-3), -n, cap * 4)
    if hit[0] is None:
        return cap
    return min(cap, max((hit[0] - p).length * 0.4, cap * 0.02))


def profile(c, a, b, r, m, smooth, A, B):
    """The fillet cross-section from a to b: the ball's arc (smooth 0) easing into a softer, curvature-continuous curve
    that reaches further out (smooth 1)."""
    u, w = (a - c).normalized(), (b - c).normalized()
    ang = u.angle(w, 0.0)
    if ang < 1e-4:
        return [a, b]
    arc = []
    for j in range(m + 1):
        t = j / m
        sa = sin((1 - t) * ang) / sin(ang)
        sb = sin(t * ang) / sin(ang)
        arc.append(c + (u * sa + w * sb) * r)
    if smooth <= 0:
        return arc
    k = c + (u + w).normalized() * (r / max(cos(ang / 2), 1e-3))      # where the two tangents meet
    a2 = A.find_nearest(a + (a - k) * smooth)[0] or a
    b2 = B.find_nearest(b + (b - k) * smooth)[0] or b
    P = [a2, a2.lerp(k, 0.45), a2.lerp(k, 0.85), b2.lerp(k, 0.85), b2.lerp(k, 0.45), b2]
    soft = []
    for j in range(m + 1):
        t = j / m
        q = Vector()
        for i, pt in enumerate(P):
            q += pt * (_binom5[i] * (t ** i) * ((1 - t) ** (5 - i)))
        soft.append(q)
    return [x.lerp(y, smooth) for x, y in zip(arc, soft)]


_binom5 = (1, 5, 10, 10, 5, 1)


def defects(res, r):
    """Where the union went wrong: non-manifold edges, folded faces (neighbours facing opposite ways), zero-area
    faces — as points."""
    out = []
    tiny = (r * 1e-3) ** 2
    for e in res.edges:
        n = len(e.link_faces)
        if n != 2:
            out.append((e.verts[0].co + e.verts[1].co) * 0.5)
            continue
        f1, f2 = e.link_faces
        if f1.normal.dot(f2.normal) < -0.5 and f1.calc_area() > tiny and f2.calc_area() > tiny:
            out.append((e.verts[0].co + e.verts[1].co) * 0.5)
    for f in res.faces:
        if f.calc_area() < tiny * 1e-2:
            out.append(f.calc_center_median())
    return out


def sweep(bm, p, st, banned=()):
    """Build the fillet solid along every seam chain: per section the arc (or soft curve) between the contacts, closed
    under the surface. Returns a bmesh of closed tubes, or None."""
    r = max(p.bu_radius, 1e-6)
    m = max(p.bu_res, 2)
    seam, source = seam_edges(bm)
    st["source"] = source
    st["seam"] = len(seam)
    if not seam:
        return None
    lay = bm.faces.layers.int.get(PIECE)
    if lay is None:
        return None
    bm.normal_update()
    bvh_all = BVHTree.FromBMesh(bm)
    trees = {}

    def tree(k):
        if k not in trees:
            trees[k] = piece_bvh(bm, k)[0]
        return trees[k]
    ban_kd = None
    if banned:
        ban_kd = KDTree(len(banned))
        for i, co in enumerate(banned):
            ban_kd.insert(co, i)
        ban_kd.balance()
    out = bmesh.new()
    fil = out.faces.layers.int.new(FIL)
    eps = r * 2e-3
    st["sections"] = 0
    st["skipped"] = 0
    for pts, closed in chains(seam):
        # which two parts this chain separates (the faces of its first edge)
        e0 = next((e for e in pts[0].link_edges if e in set(seam) and (e.other_vert(pts[0]) in pts)), None)
        if e0 is None or len(e0.link_faces) != 2:
            continue
        fa, fb = e0.link_faces
        ka, kb = fa[lay], fb[lay]
        if ka == kb:                          # concave edges of one part (no boolean seam): split by side
            A = B = bvh_all
        else:
            A, B = tree(ka), tree(kb)
        if A is None or B is None:
            continue
        step = r * (pi / 2) / m
        samples, L = resample(pts, closed, step)
        prev = [None]

        def section(sp, check_prev=True):
            ha, hb = A.find_nearest(sp), B.find_nearest(sp)
            if ha[0] is None or hb[0] is None:
                return None
            na, nb = (fa.normal, fb.normal) if ka == kb else (ha[1], hb[1])
            sol = solve_ball(sp, na, nb, r, A, B)
            if sol is None:
                return None
            c, a, na2, b, nb2 = sol
            ang = (a - c).angle(b - c, 0.0)
            if not (radians(4) < ang < radians(176) and (c - sp).dot(na2 + nb2) > 0):
                return None
            pv = prev[0]
            if check_prev and pv is not None:          # no jumps (a ball that slid to another spot)
                lim = step * 3 + r * 0.25
                if (c - pv[0]).length > lim or (a - pv[1]).length > lim + r or (b - pv[2]).length > lim + r:
                    return None
            prof = profile(c, a, b, r, m, p.bu_smooth, A, B)
            prof[0] = prof[0] - na2 * eps                  # the ends dip just under the surfaces: a clean cut
            prof[-1] = prof[-1] - nb2 * eps
            nbis = (na2 + nb2).normalized() if (na2 + nb2).length > 1e-9 else na2
            da = _depth(bvh_all, a, na2, r * 0.3)
            db = _depth(bvh_all, b, nb2, r * 0.3)
            dsp = _depth(bvh_all, sp, nbis, r * 0.3)
            prev[0] = (c, a, b)
            st["band"] = max(st.get("band", 0.0), (prof[0] - sp).length, (prof[-1] - sp).length)
            return [a - na2 * da] + prof + [b - nb2 * db, sp - nbis * dsp]

        secs = []
        miss = 0
        for sp in samples:
            if _near(sp, ban_kd, r * 2.5):
                prev[0] = None                         # a gap: the next section starts afresh
                secs.append(None)
                continue
            sec = section(sp)
            miss = miss + 1 if sec is None else 0
            if miss >= 2:                              # two misses in a row: stop comparing with a stale neighbour
                prev[0] = None
            secs.append(sec)
        # folds: where the seam turns tighter than the ball, the next section lands behind this one (its points go
        # backwards along the seam) and the tube would fold through itself; leave that stretch sharp
        ns = len(secs)
        for i in range(ns):
            j = (i + 1) % ns
            if (not closed and j == 0) or secs[i] is None or secs[j] is None:
                continue
            t = samples[j] - samples[i]
            if t.length < 1e-12:
                continue
            P, Q = secs[i], secs[j]
            if any((Q[k] - P[k]).dot(t) <= 0 for k in range(1, m + 2)):     # the fillet's own points
                secs[j] = None
        st["skipped"] += sum(1 for x in secs if x is None)
        # runs of good sections: each becomes a tube (closed only if the whole loop is good)
        runs, cur = [], []
        for poly in secs:
            if poly is None:
                if len(cur) >= 2:
                    runs.append((cur, False))
                cur = []
            else:
                cur.append(poly)
        if len(cur) >= 2:
            runs.append((cur, closed and len(cur) == len(secs)))
        if closed and len(runs) >= 2 and secs[0] is not None and secs[-1] is not None:
            last_run, _c = runs.pop()
            first_run, _c2 = runs[0]
            runs[0] = (last_run + first_run, False)
        for run, run_closed in runs:
            _tube(out, fil, run, run_closed, m)
            st["sections"] += len(run)
    if not len(out.faces):
        out.free()
        return None
    return out


def _near(co, kd, d):
    return kd is not None and kd.find(co)[2] < d


def _tube(out, fil, secs, closed, m):
    rows = [[out.verts.new(co) for co in poly] for poly in secs]
    n = len(rows[0])
    last = len(rows) if closed else len(rows) - 1
    new_faces = []
    for i in range(last):
        r0, r1 = rows[i], rows[(i + 1) % len(rows)]
        for j in range(n):
            q = (r0[j], r0[(j + 1) % n], r1[(j + 1) % n], r1[j])
            try:
                f = out.faces.new(q)
            except ValueError:
                continue
            f[fil] = 1 if 1 <= j <= m else 2           # 1 = the arc (the fillet), 2 = under the surface
            new_faces.append(f)
    if not closed:
        for rr, rev in ((rows[0], True), (rows[-1], False)):
            try:
                f = out.faces.new(list(reversed(rr)) if rev else rr)
                f[fil] = 2
                new_faces.append(f)
            except ValueError:
                pass
    # outward normals: the tube's volume must be positive
    bmesh.ops.recalc_face_normals(out, faces=new_faces)
    vol = sum(f.verts[0].co.dot(f.verts[i].co.cross(f.verts[i + 1].co)) / 6.0
              for f in new_faces for i in range(1, len(f.verts) - 1))
    if vol < 0:
        bmesh.ops.reverse_faces(out, faces=new_faces)


# --------------------------------------------------------------------------- the step
def blend_union(bm, p):
    obj = getattr(p, "id_data", None)
    if not len(bm.faces):
        return False
    lin = obj.matrix_world.to_3x3() if isinstance(obj, bpy.types.Object) else Matrix.Identity(3)
    if abs(lin.determinant()) < 1e-18:
        return False
    flip = lin.determinant() < 0
    M = lin.to_4x4()
    bm.transform(M)                      # work in world size: the radius is a world distance
    if flip:
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    st = dict(seam=0, sections=0, source="", radius=p.bu_radius)
    ok = False
    try:
        tag_pieces(bm)
        u = union_bm(bm, getattr(p, "bu_hole", False))
        if u is not None and len(u.faces):
            ok = True
            res = u
            r = max(p.bu_radius, 1e-6)
            base_bad = len(defects(u, r))
            banned = []
            for _try in range(3):
                # a spot where the union of the fillet goes wrong (a seam that turns tighter than the ball, the
                # fillet's end grazing another surface) is left sharp and the rest is filleted again
                st["skipped"] = 0
                tubes = sweep(u, p, st, banned)
                if tubes is None:
                    break
                work = u.copy()
                got = fillet_union(work, tubes, p, st)
                tubes.free()
                if got is not work:
                    work.free()
                bad = defects(got, r)
                if len(bad) <= base_bad or _try == 2:
                    if len(bad) > base_bad:
                        got.free()          # still broken: keep the plain union (closed) rather than a bad fillet
                        st["failed"] = True
                        break
                    if res is not u:
                        res.free()
                    res = got
                    st["left_sharp"] = len(banned)
                    break
                banned += bad
                got.free()
            if res is not u:
                u.free()
            bm.clear()
            tmp = bpy.data.meshes.new(TMP)
            try:
                res.to_mesh(tmp)
                bm.from_mesh(tmp)
            finally:
                bpy.data.meshes.remove(tmp)
            res.free()
    finally:
        bm.transform(M.inverted())
        if flip:
            bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
        bm.normal_update()
    # the fillet as a vertex group ("Blend Band": 1 on the fillet) for other tools
    lay = bm.faces.layers.int.get(FIL)
    vg = obj.vertex_groups.get(BAND_VG) if isinstance(obj, bpy.types.Object) else None
    if lay is not None and vg is not None:
        dl = bm.verts.layers.deform.verify()
        for f in bm.faces:
            if f[lay] == 1:
                for v in f.verts:
                    v[dl][vg.index] = 1.0
    for layers, name in ((bm.edges.layers.float, SEAM), (bm.faces.layers.int, PIECE), (bm.faces.layers.int, FIL)):
        lay = layers.get(name)
        if lay is not None:
            layers.remove(lay)
    LAST.clear()
    LAST.update(st)
    return ok


def fillet_union(u, tubes, p, st):
    """U ∪ the fillet tubes (Exact, Self Intersection): the parts stay exactly as they were outside the fillet.
    The fillet faces get smooth shading, the material and UVs of the part they rest on."""
    lay_u = u.faces.layers.int.get(FIL) or u.faces.layers.int.new(FIL)
    for f in u.faces:
        f[lay_u] = 0
    # UVs / materials for the tube: from the nearest point of the parts
    u.verts.index_update()
    kd = KDTree(len(u.verts))
    for v in u.verts:
        kd.insert(v.co, v.index)
    kd.balance()
    me = bpy.data.meshes.new(TMP)
    try:
        tubes.to_mesh(me)
        u.from_mesh(me)                       # appended: one bmesh, two kinds of pieces
    finally:
        bpy.data.meshes.remove(me)
    lay_u = u.faces.layers.int[FIL]
    uvl = u.loops.layers.uv.active
    u.verts.ensure_lookup_table()
    tube_faces = [f for f in u.faces if f[lay_u] > 0]
    for f in tube_faces:
        near = [kd.find(l.vert.co) for l in f.loops]
        f.material_index = u.verts[near[0][1]].link_faces[0].material_index if u.verts[near[0][1]].link_faces else 0
        if uvl is not None:
            for l, (_co, vi, _d) in zip(f.loops, near):
                vv = u.verts[vi]
                if vv.link_loops:
                    l[uvl].uv = vv.link_loops[0][uvl].uv
        f.smooth = True
    res = union_bm(u, getattr(p, "bu_hole", False))
    if res is None:
        return u
    lay = res.faces.layers.int.get(FIL)
    if lay is not None:
        fil = [f for f in res.faces if f[lay] == 1]
        for f in fil:
            f.smooth = True
        fs = set(fil)
        for e in {e for f in fil for e in f.edges}:
            if all(g in fs for g in e.link_faces):
                e.smooth = True
        st["fillet_faces"] = len(fil)
        # tidy the contact lines: the dipped ends leave thin slivers where the fillet meets the parts
        from .boolclean import fix_slivers, split_pinches, weld_doubles
        r = max(p.bu_radius, 1e-6)
        res.verts.index_update()
        res.edges.index_update()
        verts = sorted({v for f in fil for v in f.verts}, key=lambda v: v.index)
        weld_doubles(res, verts, r * 1e-4)
        res.edges.index_update()
        bmesh.ops.dissolve_degenerate(res, edges=sorted({e for v in verts if v.is_valid for e in v.link_edges},
                                                        key=lambda e: e.index), dist=r * 2e-3)
        fix_slivers(res, (r * 3e-3) ** 2, r * 3e-3)     # thinner than the dip (eps): contact-line slivers
        st["pinches"] = split_pinches(res)       # where the fillet's end just touches a part
        if p.bu_quads:
            fil = [f for f in res.faces if f[lay] == 1 and len(f.verts) == 3]
            bmesh.ops.join_triangles(res, faces=fil, angle_face_threshold=radians(20),
                                     angle_shape_threshold=radians(40), cmp_seam=False, cmp_sharp=False,
                                     cmp_uvs=False, cmp_vcols=False, cmp_materials=True)
    return res


hsteps.kind('BLEND_UNION', blend_union, "Blend Union", "MOD_BOOLEAN",
            [("bu_radius", "Radius"), ("bu_res", "Resolution"), ("bu_smooth", "Smoothness"),
             ("bu_quads", "Quads"), ("bu_hole", "Hole Tolerant")], needs=None)


# --------------------------------------------------------------------------- operator
def _pieces_into(context, target, others):
    """Bring the other parts (with their modifiers) into the target's mesh, in its space. Returns how many."""
    dg = context.evaluated_depsgraph_get()
    inv = target.matrix_world.inverted()
    bm = bmesh.new()
    bm.from_mesh(target.data)
    n = 0
    for o in others:
        ev = o.evaluated_get(dg)
        me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
        try:
            # materials: map the piece's slots onto the target's (appending the new ones)
            remap = []
            for m in me.materials:
                if m is None:
                    remap.append(0)
                    continue
                if m.name not in target.data.materials:
                    target.data.materials.append(m)
                remap.append(list(target.data.materials).index(target.data.materials[m.name]))
            mtx = inv @ o.matrix_world
            me.transform(mtx)
            if mtx.determinant() < 0:
                me.flip_normals()
            if remap:
                for poly in me.polygons:
                    poly.material_index = remap[min(poly.material_index, len(remap) - 1)]
            bm.from_mesh(me)              # appends
            n += 1
        finally:
            bpy.data.meshes.remove(me)
    bm.to_mesh(target.data)
    bm.free()
    target.data.update()
    return n


def _shells(me):
    from .hs_tools import _shell_count
    return _shell_count(me)


class MODPRO_OT_blend_union(bpy.types.Operator):
    """Join parts that go into each other with a smooth, rounded fillet where they meet (the rest stays exactly as it
    was). Select the parts, the main one last. Editable in the History: Radius, Resolution, Smoothness"""
    bl_idname = "modpro.blend_union"
    bl_label = "Blend Union"
    bl_options = {'REGISTER', 'UNDO'}

    method: EnumProperty(name="Method", default='FILLET', items=[
        ('FILLET', "Fillet", "Round fillet along the seam; the rest of both parts is kept exactly"),
        ('SDF', "Soft (SDF)", "Remesh the parts as one soft blend (Blender 5.3+): smoother, but everything is "
                              "remeshed"),
    ])
    radius: FloatProperty(name="Radius", default=0.0, min=0.0, subtype='DISTANCE', precision=4, step=1,
                          description="Fillet radius. 0 = automatic (5% of the smaller part)")
    resolution: IntProperty(name="Resolution", default=8, min=2, max=48,
                            description="Segments across the fillet")
    smooth: FloatProperty(name="Smoothness", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                          description="0 = exact round fillet. Higher = softer blend")
    quads: BoolProperty(name="Quads", default=True,
                        description="Join the triangles the union leaves on the fillet into quads")
    hole: BoolProperty(name="Hole Tolerant", default=False, description="For open or non-manifold pieces")
    keep: BoolProperty(name="Keep Originals", default=True,
                       description="Keep the other parts, hidden (else they are deleted once joined)")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def invoke(self, context, event):
        return self.execute(context)

    def _auto_radius(self, context, target, others):
        dims = [min(x for x in o.dimensions if x > 1e-9) for o in [target] + others if any(o.dimensions)]
        return max(min(dims) * 0.05, 1e-4) if dims else 0.05

    def execute(self, context):
        target = context.active_object
        others = [o for o in context.selected_objects if o is not target and o.type == 'MESH']
        from .editcheck import editable_reason
        why = editable_reason(target)
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        if not others and _shells(target.data) < 2:
            self.report({'WARNING'}, "Blend Union: select the parts that go into each other (the main one last), "
                                     "or a part made of overlapping pieces")
            return {'CANCELLED'}
        r = self.radius if self.radius > 0 else self._auto_radius(context, target, others)
        if self.method == 'SDF':
            return self._sdf(context, target, others, r)
        if others:
            _pieces_into(context, target, others)
            for o in others:
                if self.keep:
                    o.hide_set(True)
                    o.select_set(False)
                else:
                    data = o.data
                    bpy.data.objects.remove(o)
                    if data is not None and data.users == 0:
                        bpy.data.meshes.remove(data)
        if target.vertex_groups.get(BAND_VG) is None:
            target.vertex_groups.new(name=BAND_VG)
        st, ok = hsteps.run(context, 'BLEND_UNION', bu_radius=r, bu_res=self.resolution, bu_smooth=self.smooth,
                            bu_quads=self.quads, bu_hole=self.hole)
        if not ok:
            self.report({'WARNING'}, "Blend Union failed on these parts (try Hole Tolerant)")
            return {'CANCELLED'}
        if not LAST.get("seam"):
            self.report({'WARNING'}, "Blend Union: the parts don't go into each other (no seam found): joined only")
            return {'FINISHED'}
        msg = (f"Blend Union: fillet {r * 1000:.1f} mm along {LAST['seam']} seam edges ({LAST['source']}), "
               f"{LAST.get('sections', 0)} sections")
        if LAST.get("skipped"):
            msg += f" ({LAST['skipped']} spots where the ball doesn't fit were left sharp: try a smaller Radius)"
        if st is None:
            msg += " (shape keys: applied to the mesh, not a History step)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}

    def _sdf(self, context, target, others, r):
        if bpy.app.version < (5, 3, 0):
            self.report({'WARNING'}, "Blend Union: Soft (SDF) needs Blender 5.3 or newer: use Fillet")
            return {'CANCELLED'}
        from . import sdf
        parts = [target] + others
        holder = sdf.make_blend(context, parts)
        m = sdf.sdf_mod(holder)
        sdf.set_input(m, "Blend", r)
        sdf.set_input(m, "Voxel Size", max(min(sdf.auto_voxel(parts), r / 3), 1e-4))
        sdf.set_input(m, "Fillet Passes", 2)          # Soft keeps its own look (a new SDF Blend now starts at 1)
        sdf.set_input(m, "Smooth", 0)
        for o in context.selected_objects:
            o.select_set(False)
        holder.select_set(True)
        context.view_layer.objects.active = holder
        self.report({'INFO'}, "Blend Union (Soft): a live SDF Blend; the parts stay editable inside it")
        return {'FINISHED'}

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.prop(self, "method")
        for k in ("radius", "resolution", "smooth", "quads", "hole", "keep"):
            row = lay.row()
            row.active = self.method == 'FILLET' or k in ("radius",)
            row.prop(self, k)
        if LAST.get("seam") and self.method == 'FILLET':
            lay.label(text=f"{LAST.get('sections', 0)} sections, reaches {LAST.get('band', 0) * 1000:.1f} mm "
                           f"from the seam", icon='INFO')


classes = (MODPRO_OT_blend_union,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
