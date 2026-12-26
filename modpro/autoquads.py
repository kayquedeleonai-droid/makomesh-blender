"""Auto Quads: one click from a dense sculpt / scan / AI mesh to clean, even quads.

  1. proxy      the source is decimated in C to a light copy (millions of triangles -> a few hundred thousand)
  2. quads      Smart Retopo on the proxy: watertight voxel copy, QuadriFlow at the target face count (hard edges
                kept by QuadriFlow, symmetry X with a welded seam)
  3. back       every quad vertex is put back on the ORIGINAL surface (not the proxy), the quads are evened out
                along it, and pulled onto the original's hard edges (found by angle) and corners
  4. guides     Quad Draw strokes / an existing retopo's open edges, sharp or seam edges become edge paths of the
                result (the closest edge path is snapped onto each stroke)
  5. adaptive   more quads where the surface bends: the vertices slide toward curved areas (density follows
                curvature, the topology stays all quads)
The source stays as the hidden reference (Back to Design / Redo / Compare work as for Smart Retopo); the time of
every step is reported."""
import heapq
import math
import time

import bpy
import bmesh
import numpy as np
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

from . import retopo as R


# ---------------------------------------------------------------------------------------------------------------
# source data in numpy (fast on millions of triangles)
# ---------------------------------------------------------------------------------------------------------------

def mesh_arrays(me):
    nv, ne, nl, npoly = len(me.vertices), len(me.edges), len(me.loops), len(me.polygons)
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get("co", co)
    ev = np.empty(ne * 2, np.int32)
    me.edges.foreach_get("vertices", ev)
    le = np.empty(nl, np.int32)
    me.loops.foreach_get("edge_index", le)
    ls = np.empty(npoly, np.int32)
    me.polygons.foreach_get("loop_start", ls)
    lt = np.empty(npoly, np.int32)
    me.polygons.foreach_get("loop_total", lt)
    pn = np.empty(npoly * 3, np.float32)
    me.polygons.foreach_get("normal", pn)
    return co.reshape(-1, 3), ev.reshape(-1, 2), le, ls, lt, pn.reshape(-1, 3)


def tri_count(me):
    lt = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_total", lt)
    return int((lt - 2).sum())


def hard_features(me, angle, scale=(1.0, 1.0, 1.0), cap=200000):
    """Hard edges of a mesh (face angle > angle) as segments (in the scaled frame) and corner points (3+ hard
    edges meet). All numpy."""
    co, ev, le, ls, lt, pn = mesh_arrays(me)
    if not len(le):
        return [], []
    face_of_loop = np.repeat(np.arange(len(ls)), lt)
    order = np.argsort(le, kind='stable')
    f_sorted = face_of_loop[order]
    counts = np.bincount(le, minlength=len(ev))
    starts = np.concatenate(([0], np.cumsum(counts)[:-1]))
    two = np.nonzero(counts == 2)[0]
    fa = f_sorted[starts[two]]
    fb = f_sorted[starts[two] + 1]
    cosang = np.einsum('ij,ij->i', pn[fa], pn[fb])
    hard = two[cosang < math.cos(angle)]
    if len(hard) > cap:                                   # a noisy scan: the strongest ones only
        hard = hard[np.argsort(cosang[np.searchsorted(two, hard)])[:cap]]
    s = np.array(scale, np.float32)
    a = co[ev[hard, 0]] * s
    b = co[ev[hard, 1]] * s
    segs = [(Vector(p), Vector(q)) for p, q in zip(a.tolist(), b.tolist())]
    vc = np.bincount(ev[hard].ravel(), minlength=len(co))
    corners = [Vector(p) for p in (co[vc >= 3] * s).tolist()]
    return segs, corners


class FrameBVH:
    """Nearest point on the original surface for points given in the retopo's scaled frame."""

    def __init__(self, bvh, scale):
        self.bvh = bvh
        self.s = Vector(scale)
        self.si = Vector([1.0 / x if x else 1.0 for x in scale])

    def find_nearest(self, co):
        p = Vector((co.x * self.si.x, co.y * self.si.y, co.z * self.si.z))
        hit = self.bvh.find_nearest(p)
        if hit[0] is None:
            return hit
        q = Vector((hit[0].x * self.s.x, hit[0].y * self.s.y, hit[0].z * self.s.z))
        n = Vector((hit[1].x * self.si.x, hit[1].y * self.si.y, hit[1].z * self.si.z)).normalized()
        return q, n, hit[2], (q - co).length


# ---------------------------------------------------------------------------------------------------------------
# guides
# ---------------------------------------------------------------------------------------------------------------

def guide_object(context, src, name=""):
    """The mesh whose strokes guide the quads: by name, else a Quad Draw / retopo mesh stuck to this source."""
    if name:
        o = bpy.data.objects.get(name)
        return o if o is not None and o.type == 'MESH' and o is not src else None
    for o in context.scene.objects:
        if o is src or o.type != 'MESH':
            continue
        for m in o.modifiers:
            if m.type == 'SHRINKWRAP' and m.target is src:
                return o
        if o.get("modpro_retopo_guide_of") == src.name:
            return o
    return None


def guide_polylines(obj, to_frame):
    """Stroke chains of the guide mesh (wire edges, open borders, edges marked sharp or seam) as point lists in
    the retopo frame. Chains break where more than two stroke edges meet."""
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    edges = [e for e in bm.edges if e.is_wire or e.is_boundary or e.seam or not e.smooth]
    adj = {}
    for e in edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    used = set()
    lines = []
    mw = obj.matrix_world

    def walk(v, e):
        pts = [v]
        while True:
            used.add(e)
            w = e.other_vert(v)
            pts.append(w)
            nxt = [x for x in adj[w] if x not in used]
            if len(adj[w]) != 2 or not nxt:
                return pts
            v, e = w, nxt[0]

    for v in adj:                                   # chains from ends / junctions first, then closed loops
        if len(adj[v]) != 2:
            for e in adj[v]:
                if e not in used:
                    lines.append(walk(v, e))
    for e in edges:
        if e not in used:
            lines.append(walk(e.verts[0], e))
    out = [[to_frame @ (mw @ v.co) for v in pts] for pts in lines if len(pts) >= 2]
    bm.free()
    return out


def _poly_kd(lines, step):
    samples = []
    for li, pts in enumerate(lines):
        for i in range(len(pts) - 1):
            a, b = pts[i], pts[i + 1]
            n = max(1, int((b - a).length / step))
            for k in range(n + 1):
                samples.append((a.lerp(b, k / n), li, i))
    kd = KDTree(max(1, len(samples)))
    for j, (p, _li, _i) in enumerate(samples):
        kd.insert(p, j)
    kd.balance()
    return kd, samples


def snap_guides(bm, lines, edge_length):
    """Each stroke becomes an edge path: the cheapest path (length, plus distance from the stroke) between the
    vertices nearest its ends, its vertices put onto the stroke. Returns the set of locked vertices."""
    from mathutils.geometry import intersect_point_line
    locked = set()
    if not lines or not len(bm.verts):
        return locked
    bm.verts.ensure_lookup_table()
    vkd = KDTree(len(bm.verts))
    for v in bm.verts:
        vkd.insert(v.co, v.index)
    vkd.balance()
    for pts in lines:
        kd, samples = _poly_kd([pts], edge_length * 0.25)

        def dist(p):
            _c, j, d = kd.find(p)
            return d if d is not None else 1e9
        # waypoints every ~3 edges along the stroke: the path goes through each
        L = sum((pts[i + 1] - pts[i]).length for i in range(len(pts) - 1))
        n = max(1, int(L / (edge_length * 3)))
        way = []
        i = 0
        targets = [L * k / n for k in range(n + 1)]
        seg_start = 0.0
        for tgt in targets:
            while i < len(pts) - 2 and seg_start + (pts[i + 1] - pts[i]).length < tgt:
                seg_start += (pts[i + 1] - pts[i]).length
                i += 1
            sl = (pts[i + 1] - pts[i]).length or 1.0
            way.append(pts[i].lerp(pts[i + 1], max(0.0, min(1.0, (tgt - seg_start) / sl))))
        wv = []
        for p in way:
            _c, idx, _d = vkd.find(p)
            if idx is not None and (not wv or wv[-1] is not bm.verts[idx]):
                wv.append(bm.verts[idx])
        path = [wv[0]] if wv else []
        for a, b in zip(wv, wv[1:]):
            seg = _dijkstra(a, b, dist, edge_length)
            path += seg[1:]
        for v in path:
            _c, j, _d = kd.find(v.co)
            if j is None:
                continue
            p0, _li, si = samples[j]
            a, b = pts[si], pts[min(si + 1, len(pts) - 1)]
            q, t = intersect_point_line(v.co, a, b)
            t = max(0.0, min(1.0, t))
            v.co = a.lerp(b, t)
            locked.add(v)
    return locked


def _dijkstra(a, b, dist, L):
    best = {a: 0.0}
    prev = {}
    pq = [(0.0, id(a), a)]
    while pq:
        d, _i, v = heapq.heappop(pq)
        if v is b:
            break
        if d > best.get(v, 1e30):
            continue
        for e in v.link_edges:
            w = e.other_vert(v)
            mid = (v.co + w.co) / 2
            c = e.calc_length() * (1.0 + 6.0 * dist(mid) / L)
            nd = d + c
            if nd < best.get(w, 1e30):
                best[w] = nd
                prev[w] = v
                heapq.heappush(pq, (nd, id(w), w))
    if b not in best:
        return [a]
    out = [b]
    while out[-1] is not a:
        out.append(prev[out[-1]])
    return list(reversed(out))


# ---------------------------------------------------------------------------------------------------------------
# adaptive density (r-adaptivity: the same quads, slid toward curved areas)
# ---------------------------------------------------------------------------------------------------------------

def curvature(bm):
    """Per vertex: how fast the normal turns (radians per unit length), lightly smoothed."""
    bm.normal_update()
    k = {}
    for v in bm.verts:
        acc, n = 0.0, 0
        for e in v.link_edges:
            w = e.other_vert(v)
            L = e.calc_length()
            if L > 1e-12:
                acc += v.normal.angle(w.normal, 0.0) / L
                n += 1
        k[v] = acc / n if n else 0.0
    for _ in range(2):
        k = {v: (k[v] + sum(k[e.other_vert(v)] for e in v.link_edges)) / (1 + len(v.link_edges)) for v in bm.verts}
    return k


def adapt_density(bm, surf, strength=0.5, iterations=16, locked=()):
    """Weighted even-out: edges in curved areas pull harder (become shorter), flat areas get bigger quads."""
    if strength <= 0:
        return
    locked = set(locked)
    k = curvature(bm)
    vals = sorted(k.values())
    med = vals[len(vals) // 2] or 1e-9
    w = {v: (1.0 + 2.0 * strength * min(4.0, k[v] / med)) ** 2 for v in bm.verts}
    free = [v for v in bm.verts if v not in locked and not v.is_boundary]
    for _ in range(iterations):
        bm.normal_update()
        new = {}
        for v in free:
            tot, acc = 0.0, Vector()
            for e in v.link_edges:
                u = e.other_vert(v)
                we = (w[v] + w[u]) / 2
                acc += u.co * we
                tot += we
            if tot <= 0:
                continue
            d = acc / tot - v.co
            d -= v.normal * d.dot(v.normal)
            new[v] = v.co + d * 0.5
        for v, co in new.items():
            hit = surf.find_nearest(co)
            v.co = hit[0] if hit[0] is not None else co


def _bad_faces(bm, surf, min_angle=0.35):
    """Faces folded against the source surface, or with a corner sharper than min_angle (slivers)."""
    flipped, sliver = [], []
    bm.normal_update()
    for f in bm.faces:
        hit = surf.find_nearest(f.calc_center_median())
        if hit[1] is not None and f.normal.dot(hit[1]) < 0:
            flipped.append(f)
            continue
        vs = [v.co for v in f.verts]
        for i in range(len(vs)):
            a, b = vs[i - 1] - vs[i], vs[(i + 1) % len(vs)] - vs[i]
            if a.length > 1e-12 and b.length > 1e-12 and a.angle(b) < min_angle:
                sliver.append(f)
                break
    return flipped, sliver


def untangle(bm, surf, locked=(), features=(), iterations=8):
    """Smooth out folded and sliver quads where they are (their points slide to the middle of their neighbours,
    back on the surface). Feature points move only to unfold a face. Returns (flipped, slivers) left."""
    locked, features = set(locked), set(features)
    for _ in range(iterations):
        flipped, sliver = _bad_faces(bm, surf)
        if not flipped and not sliver:
            return 0, 0
        move = set()
        for f in flipped:
            move.update(v for v in f.verts if v not in locked)
        for f in sliver:
            move.update(v for v in f.verts if v not in locked and v not in features)
        ring = set()
        for v in move:                              # and their neighbours, a little
            ring.update(e.other_vert(v) for e in v.link_edges)
        ring = {v for v in ring - move if v not in locked and v not in features and not v.is_boundary}
        for group, k in ((move, 0.7), (ring, 0.3)):
            new = {}
            for v in group:
                if v.is_boundary or not v.link_edges:
                    continue
                avg = sum((e.other_vert(v).co for e in v.link_edges), Vector()) / len(v.link_edges)
                new[v] = v.co.lerp(avg, k)
            for v, co in new.items():
                hit = surf.find_nearest(co)
                v.co = hit[0] if hit[0] is not None else co
    flipped, sliver = _bad_faces(bm, surf)
    return len(flipped), len(sliver)


def enforce_symmetry(bm, axis='X', tol=None):
    """Exact mirror: every vertex on the - side takes the mirrored place of its + partner, seam on the plane."""
    a = 'XYZ'.index(axis)
    pos = [v for v in bm.verts if v.co[a] > 0]
    if not pos:
        return 0
    kd = KDTree(len(pos))
    for i, v in enumerate(pos):
        kd.insert(v.co, i)
    kd.balance()
    if tol is None:
        L = sum(e.calc_length() for e in bm.edges) / max(1, len(bm.edges))
        tol = L * 0.6
    n = 0
    for v in bm.verts:
        if v.co[a] < 0:
            m = v.co.copy()
            m[a] = -m[a]
            co, i, d = kd.find(m)
            if co is not None and d < tol:
                p = pos[i].co.copy()
                p[a] = -p[a]
                v.co = p
                n += 1
    return n


def _pairs(bm, axis):
    """Mirror partners of a symmetric result: every vertex on the - side with its + side twin, and the seam verts."""
    a = 'XYZ'.index(axis)
    pos = [v for v in bm.verts if v.co[a] > 0]
    if not pos:
        return [], []
    kd = KDTree(len(pos))
    for i, v in enumerate(pos):
        kd.insert(v.co, i)
    kd.balance()
    L = sum(e.calc_length() for e in bm.edges) / max(1, len(bm.edges))
    pairs, seam = [], []
    for v in bm.verts:
        if abs(v.co[a]) < L * 1e-3:
            seam.append(v)
        elif v.co[a] < 0:
            m = v.co.copy()
            m[a] = -m[a]
            co, i, d = kd.find(m)
            if co is not None and d < L * 0.3:
                pairs.append((pos[i], v))
    return pairs, seam


def _mirror_apply(pairs, seam, axis):
    a = 'XYZ'.index(axis)
    for p, q in pairs:
        c = p.co.copy()
        c[a] = -c[a]
        q.co = c
    for v in seam:
        v.co[a] = 0.0


# ---------------------------------------------------------------------------------------------------------------
# open meshes: capped internally, the caps taken off the result, the borders kept
# ---------------------------------------------------------------------------------------------------------------

def cap_holes(me):
    """Fill every open border of `me` (in place, a temporary copy) with triangulated caps. Returns
    (number of borders filled, set of cap face indices)."""
    bm = bmesh.new()
    bm.from_mesh(me)
    edges = [e for e in bm.edges if e.is_boundary]
    if not edges:
        bm.free()
        return 0, set()
    lay = bm.faces.layers.int.new("aq_cap")
    new = bmesh.ops.holes_fill(bm, edges=edges, sides=0)["faces"]
    for f in new:
        f[lay] = 1
    big = [f for f in new if len(f.verts) > 3]
    if big:
        bmesh.ops.triangulate(bm, faces=big, quad_method='BEAUTY', ngon_method='BEAUTY')
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.faces.index_update()
    caps = {f.index for f in bm.faces if f[lay]}
    bm.faces.layers.int.remove(lay)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return len(new), caps


def border_segments(me, scale):
    """(A, B) numpy arrays of the open-border edges of `me`, in the scaled frame."""
    co, ev, le, ls, lt, pn = mesh_arrays(me)
    cnt = np.bincount(le, minlength=len(ev)) if len(le) else np.zeros(0, int)
    b = np.nonzero(cnt == 1)[0]
    s = np.array(scale, np.float64)
    return co[ev[b, 0]].astype(np.float64) * s, co[ev[b, 1]].astype(np.float64) * s


def drop_caps(bm, cap_bm, caps, surf=None, L=0.0):
    """Delete the result faces that sit on a cap of the capped copy (nearest face of the copy is a cap face), then
    the dangling bits. Returns the number of faces removed."""
    if not caps:
        return 0
    bvh = BVHTree.FromBMesh(cap_bm)
    open_bvh = None
    if surf is not None:
        open_bvh = surf
    kill = set()
    for f in bm.faces:
        c = f.calc_center_median()
        hit = bvh.find_nearest(c)
        if hit[0] is None or hit[2] not in caps:
            continue
        if open_bvh is not None and L > 0:
            h2 = open_bvh.find_nearest(c)
            if h2[0] is not None and h2[3] < L * 0.25:
                continue                    # still on the real surface (next to the border)
        kill.add(f)
    # a lone face or two is noise (a cap hidden inside the volume): only real areas over a cap go
    seen = set()
    for f0 in list(kill):
        if f0 in seen:
            continue
        comp, stack = [], [f0]
        seen.add(f0)
        while stack:
            f = stack.pop()
            comp.append(f)
            for e in f.edges:
                for g in e.link_faces:
                    if g in kill and g not in seen:
                        seen.add(g)
                        stack.append(g)
        if len(comp) < 3:
            kill.difference_update(comp)
    kill = list(kill)
    n = len(kill)
    if kill:
        bmesh.ops.delete(bm, geom=kill, context='FACES')
    for _r in range(4):
        # faces hanging on by one edge, and bow-tie vertices where two removed areas touch
        bad = [f for f in bm.faces if sum(1 for e in f.edges if e.is_boundary) >= len(f.edges) - 1]
        bad += [f for v in bm.verts if v.link_faces and not v.is_manifold for f in v.link_faces[:1]]
        bad = list(set(bad))
        if not bad:
            break
        bmesh.ops.delete(bm, geom=bad, context='FACES')
        n += len(bad)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    return n


def snap_border(bm, A, B):
    """Put every open-border vertex of the result on the closest open-border edge of the original."""
    if not len(A):
        return 0
    D = B - A
    L2 = np.maximum((D * D).sum(1), 1e-20)
    n = 0
    for v in bm.verts:
        if not v.is_boundary:
            continue
        p = np.array(v.co[:])
        t = np.clip(((p - A) * D).sum(1) / L2, 0.0, 1.0)
        Q = A + t[:, None] * D
        k = int(np.argmin(((Q - p) ** 2).sum(1)))
        v.co = Q[k].tolist()
        n += 1
    return n


def _field_fallback(context, src, proxy, L, scale_m, place_m, segs, symmetry, dg, scale):
    """field_retopo on the (closed) proxy; with symmetry the result is cut at the plane, its + half mirrored and
    welded (retopo.symmetrize). Returns (object, report) or (None, why)."""
    surf = FrameBVH(BVHTree.FromObject(src, dg), scale)
    work, rep = field_retopo(context, src, proxy, L, scale_m, place_m, surf, segs=segs)
    if work is None or symmetry not in {'X', 'Y', 'Z'}:
        return work, rep
    bm = bmesh.new()
    bm.from_mesh(work.data)
    R.symmetrize(bm, symmetry, L, snap_all=False)
    bm.to_mesh(work.data)
    bm.free()
    work.data.update()
    return work, rep


def find_result(src):
    """The Auto Quads result already made from src (redo in place reuses it)."""
    for o in bpy.data.objects:
        if o is not src and o.type == 'MESH' and o.get("modpro_aq_result") and R.source_of(o) == src:
            return o
    return None


# ---------------------------------------------------------------------------------------------------------------
# the pipeline
# ---------------------------------------------------------------------------------------------------------------

def auto_quads(context, src, target_faces=4000, keep_sharp=True, sharp_angle=math.radians(35), symmetry='NONE',
               guide=None, adaptive=0.0, relax=6, proxy_cap=None, seed=0, voxel_div=3.0, flow='QUADRIFLOW'):
    """Returns (object, report) or (None, message)."""
    T = {}
    t0 = time.time()
    scale_m, place_m = R._frames(src)
    scale = scale_m.to_scale()
    dg = context.evaluated_depsgraph_get()
    ev = src.evaluated_get(dg)
    hm = bpy.data.meshes.new_from_object(ev, depsgraph=dg)
    tris = tri_count(hm)
    if tris < 4:
        bpy.data.meshes.remove(hm)
        return None, "The mesh has no faces"
    # 0. open meshes (Suzanne, scans, AI meshes): every hole is capped on a temporary copy, the quads are built on
    # the closed copy, then the cap faces are taken off the result and its borders put on the original's borders
    t = time.time()
    op0, nm0, _x = R.manifold_census(hm)
    cm = hm.copy()
    nholes, caps = cap_holes(cm) if op0 else (0, set())
    cap_bm = None
    bA = bB = np.zeros((0, 3))
    if nholes:
        cap_bm = bmesh.new()
        cap_bm.from_mesh(cm)
        cap_bm.transform(scale_m)
        bA, bB = border_segments(hm, scale)
    T["caps"] = time.time() - t
    # 1. proxy
    t = time.time()
    cap = proxy_cap or int(max(60000, min(300000, target_faces * 24)))
    proxy = bpy.data.objects.new(f"{src.name} AQ proxy", cm)
    proxy.matrix_world = src.matrix_world.copy()
    (src.users_collection[0] if src.users_collection else context.collection).objects.link(proxy)
    if tris > cap:                                  # vertex clustering in numpy: seconds, not minutes
        L0 = math.sqrt(_area(hm, scale) / max(16, target_faces))
        cluster_proxy(cm, proxy.data, scale, L0 / voxel_div / 1.4)
    T["proxy"] = time.time() - t
    T["proxy_tris"] = tri_count(proxy.data)
    # hard edges of the original (numpy), in the retopo frame
    t = time.time()
    segs, corners = hard_features(hm, sharp_angle, scale) if keep_sharp else ([], [])
    T["features"] = time.time() - t
    # 2. quads on the proxy
    t = time.time()
    area = _area(hm, scale)
    L = math.sqrt(area / max(16, target_faces))
    work, rep = None, None
    T["flow"] = "quadriflow"
    if flow == 'FIELD' and symmetry == 'NONE':
        # our own field-aligned layout: guide strokes and hard edges steer the field itself
        bvh0 = BVHTree.FromObject(src, dg)
        surf0 = FrameBVH(bvh0, scale)
        glines = []
        if guide is not None:
            glines = guide_polylines(guide, place_m.inverted())
        try:
            work, rep = field_retopo(context, src, proxy, L, scale_m, place_m, surf0, segs=segs, lines=glines)
        except Exception as ex:
            import traceback
            traceback.print_exc()
            work, rep = None, str(ex)
        if work is not None:
            T["flow"] = "field"
        else:
            T["field_fail"] = rep
    steer = None
    if guide is not None:
        # the strokes steer QuadriFlow's field (pressed into its proxy as creases), not just snap afterwards; in the
        # proxy's own frame
        to_proxy = (R._frames(proxy)[0]) @ proxy.matrix_world.inverted()
        steer = []
        for pts in guide_polylines(guide, Matrix()):
            steer.append([to_proxy @ p for p in pts])
        if symmetry in {'X', 'Y', 'Z'}:
            a = 'XYZ'.index(symmetry)
            for pts in list(steer):
                m = [p.copy() for p in pts]
                for p in m:
                    p[a] = -p[a]
                steer.append(m)
    if work is None:
        work, rep = R.smart_retopo(context, proxy, L, keep_sharp, symmetry, relax, seed, voxel_div=voxel_div,
                                   steer=steer)
    if work is None:
        # QuadriFlow refused every voxel grid (it happens on some sculpts and capped scans): Auto Quads' own field
        # layout does not depend on it
        qf_why = rep
        try:
            work, rep = _field_fallback(context, src, proxy, L, scale_m, place_m, segs, symmetry, dg, scale)
        except Exception as ex:
            import traceback
            traceback.print_exc()
            work, rep = None, qf_why
        if work is not None:
            T["flow"] = "field (QuadriFlow refused)"
        else:
            print("Auto Quads: field fallback:", rep)
            rep = qf_why
    T["quadriflow"] = time.time() - t
    pdata = proxy.data
    bpy.data.objects.remove(proxy)
    if pdata.users == 0:
        bpy.data.meshes.remove(pdata)
    if work is None:
        op_, nm_, _x = R.manifold_census(hm)
        bpy.data.meshes.remove(hm)
        if cap_bm is not None:
            cap_bm.free()
        if nm_:
            rep = (f"Could not rebuild: the mesh has {nm_} non-manifold edges (faces sharing an edge three ways) "
                   f"and the automatic repair was not enough. Try fewer faces, or Check Mesh → fix first")
        elif op_:
            rep = (f"Could not rebuild: the mesh has {op_} open edges that could not be capped. "
                   f"Try fewer faces, or fill the holes first")
        return None, rep
    # 3. back onto the original surface
    t = time.time()
    bvh = BVHTree.FromObject(src, dg)
    surf = FrameBVH(bvh, scale)
    bm = bmesh.new()
    bm.from_mesh(work.data)
    dropped = 0
    if cap_bm is not None:
        dropped = drop_caps(bm, cap_bm, caps, FrameBVH(BVHTree.FromObject(src, dg), scale), L)
        cap_bm.free()
        snap_border(bm, bA, bB)
    bm.verts.ensure_lookup_table()
    pairs, seam = _pairs(bm, symmetry) if symmetry in {'X', 'Y', 'Z'} else ([], [])
    for v in bm.verts:
        hit = surf.find_nearest(v.co)
        if hit[0] is not None:
            v.co = hit[0]
    R.relax_project(bm, surf, iterations=max(2, relax // 2), sharp_angle=sharp_angle)
    if segs:
        R.snap_features(bm, segs, corners, L)
    if pairs or seam:
        _mirror_apply(pairs, seam, symmetry)
    T["project"] = time.time() - t
    # 4. guides
    t = time.time()
    locked = set()
    nguides = 0
    if guide is not None:
        to_frame = place_m.inverted()                           # world -> the retopo frame
        lines = guide_polylines(guide, to_frame)
        if symmetry in {'X', 'Y', 'Z'}:
            a = 'XYZ'.index(symmetry)
            mir = []
            for pts in lines:
                if all(p[a] >= -L * 0.1 for p in pts):
                    m = [p.copy() for p in pts]
                    for p in m:
                        p[a] = -p[a]
                    mir.append(m)
            lines = lines + mir
        locked = snap_guides(bm, lines, L)
        nguides = len(lines)
        if pairs or seam:
            _mirror_apply(pairs, seam, symmetry)
    T["guides"] = time.time() - t
    # 5. adaptive density
    t = time.time()
    if adaptive > 0:
        sharp_v = {v for e in bm.edges if e.is_manifold and e.calc_face_angle(0.0) > sharp_angle for v in e.verts}
        adapt_density(bm, surf, adaptive, locked=locked | sharp_v | set(seam))
        if pairs or seam:
            _mirror_apply(pairs, seam, symmetry)
    T["adaptive"] = time.time() - t
    # 6. untangle what the projection / snapping folded
    t = time.time()
    feat = {v for e in bm.edges if e.is_manifold and e.calc_face_angle(0.0) > sharp_angle for v in e.verts}
    left = untangle(bm, surf, locked=locked | set(seam), features=feat)
    if pairs or seam:
        _mirror_apply(pairs, seam, symmetry)
    T["untangle"] = time.time() - t
    R.mark_sharp(bm, sharp_angle)
    bm.normal_update()
    # report against the original
    t = time.time()
    res_bvh = BVHTree.FromBMesh(bm)
    co = np.empty(len(hm.vertices) * 3, np.float32)
    hm.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)[:: max(1, len(hm.vertices) // 4000)] * np.array(scale, np.float32)
    dev = [res_bvh.find_nearest(Vector(p))[3] or 0.0 for p in co.tolist()]
    big = float((co.max(0) - co.min(0)).max()) if len(co) else 1.0
    kept = _sharp_kept(bm, segs, L) if segs else None
    T["report"] = time.time() - t
    faces = len(bm.faces)
    quads = sum(1 for f in bm.faces if len(f.verts) == 4)
    bm.to_mesh(work.data)
    bm.free()
    work.data.update()
    bpy.data.meshes.remove(hm)
    # the result belongs to the original
    work.name = f"{src.name} Retopo"
    work.data.name = work.name
    R.link_source(work, src)
    work["modpro_aq_result"] = 1
    src.hide_set(True)
    src.hide_render = True
    src["modpro_retopo_hidden"] = True
    out = {
        "faces": faces, "quads": quads / faces * 100 if faces else 0.0, "poles": rep.get("poles", 0),
        "dev_max": max(dev) if dev else 0.0, "dev_pct": (max(dev) / big * 100) if dev and big else 0.0,
        "dev_mean": sum(dev) / len(dev) if dev else 0.0,
        "source_tris": tris, "sharp_kept": kept, "folded": left[0], "slivers": left[1], "guides": nguides, "seconds": time.time() - t0, "steps": T,
        "edge": L,
        "holes": nholes, "cap_faces_removed": dropped, "open_edges": op0,
    }
    for k in ("faces", "quads", "dev_pct", "seconds"):
        work[f"modpro_retopo_{k}"] = out[k]
    return work, out


def _guide_tangents(V, lines, radius):
    """(n, 3) tangents (NaN = free) of the vertices within radius of a polyline."""
    T = np.full((len(V), 3), np.nan)
    D = np.full(len(V), np.inf)
    for pts in lines:
        P = np.array([p[:] for p in pts], dtype=np.float64)
        for a, b in zip(P[:-1], P[1:]):
            d = b - a
            L2 = float(d @ d)
            if L2 < 1e-20:
                continue
            lo = np.minimum(a, b) - radius
            hi = np.maximum(a, b) + radius
            m = np.nonzero(((V >= lo) & (V <= hi)).all(1))[0]
            if not len(m):
                continue
            t = np.clip(((V[m] - a) @ d) / L2, 0.0, 1.0)
            dist = np.linalg.norm(V[m] - (a + t[:, None] * d), axis=1)
            ok = (dist < radius) & (dist < D[m])
            T[m[ok]] = d / math.sqrt(L2)
            D[m[ok]] = dist[ok]
    return T


def field_retopo(context, src, proxy, L, scale_m, place_m, surf, segs=(), lines=(), curv=0.6):
    """Auto Quads' own layout: a fine watertight copy of the proxy, a cross field that follows the curvature, the
    hard edges and the guide strokes, a lattice of 2L, polygons from it, split once -> all quads of about L.
    Returns (object, report) or (None, why)."""
    from . import fieldquads as FQ
    t0 = time.time()
    pm = bpy.data.meshes.new_from_object(proxy.evaluated_get(context.evaluated_depsgraph_get()))
    pm.transform(scale_m)
    tmp = bpy.data.objects.new("_aq_fine", pm)
    context.scene.collection.objects.link(tmp)
    try:
        r = tmp.modifiers.new("v", 'REMESH')
        r.mode = 'VOXEL'
        r.voxel_size = L / 2.0
        r.use_smooth_shade = False
        fm = bpy.data.meshes.new_from_object(tmp.evaluated_get(context.evaluated_depsgraph_get()))
    finally:
        bpy.data.objects.remove(tmp)
        bpy.data.meshes.remove(pm)
    if len(fm.polygons) < 16:
        bpy.data.meshes.remove(fm)
        return None, "the shape is too small for this density"
    V = np.empty(len(fm.vertices) * 3)
    fm.vertices.foreach_get("co", V)
    V = V.reshape(-1, 3)
    F = triangles(fm).astype(np.int64)
    bpy.data.meshes.remove(fm)

    def project(X):
        P = np.empty_like(X)
        NN = np.zeros_like(X)
        for i, x in enumerate(X.tolist()):
            hit = surf.find_nearest(Vector(x))
            if hit[0] is not None:
                P[i] = hit[0][:]
                NN[i] = hit[1][:]
            else:
                P[i] = x
                NN[i] = (0.0, 0.0, 1.0)
        return P, NN
    V, _n = project(V)
    tang = np.full((len(V), 3), np.nan)
    if segs:
        tang = _guide_tangents(V, [[a, b] for a, b in segs], L * 0.3)
    if lines:
        g = _guide_tangents(V, lines, L * 0.35)
        m = ~np.isnan(g[:, 0])
        tang[m] = g[m]                      # strokes win over hard edges
    res = FQ.surface_quads(V, F, 2.0 * L, tang, curv=curv, project=project)
    if res is None:
        return None, "the field layout could not close"
    S, polys, info = res
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in S.tolist()]
    for f in polys:
        try:
            bm.faces.new([vs[i] for i in f])
        except ValueError:
            pass
    for _r in range(4):
        dbl = [v for v in bm.verts if len(v.link_edges) == 2 and len(v.link_faces) == 2]
        if not dbl:
            break
        bmesh.ops.dissolve_verts(bm, verts=dbl)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    if not bm.faces or any(not e.is_manifold for e in bm.edges):
        bm.free()
        return None, "the field layout left open edges"
    bm.verts.index_update()
    P0 = np.array([v.co[:] for v in bm.verts])
    pl = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    P2, quads, _kind = FQ.cc_split(P0, pl)
    P2, _n = project(P2)
    me = bpy.data.meshes.new(f"{src.name} Retopo")
    bm = bmesh.new()
    vs = [bm.verts.new(p) for p in P2.tolist()]
    for q in quads:
        try:
            bm.faces.new([vs[i] for i in q])
        except ValueError:
            pass
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    work = bpy.data.objects.new(f"{src.name} Retopo", me)
    for coll in (src.users_collection or [context.collection]):
        coll.objects.link(work)
        break
    work.matrix_world = place_m
    for o in list(context.selected_objects):
        o.select_set(False)
    work.select_set(True)
    context.view_layer.objects.active = work
    poles = 0
    vdeg = np.zeros(len(P2), int)
    for q in quads:
        for i in q:
            vdeg[i] += 1
    poles = int(((vdeg != 4) & (vdeg > 0)).sum())
    return work, {"poles": poles, "seconds": time.time() - t0, "field": info}


def triangles(me):
    """(n, 3) vertex indices: every polygon fanned into triangles."""
    vi = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", vi)
    ls = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_start", ls)
    lt = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_total", lt)
    out = []
    for k in range(3, int(lt.max()) + 1 if len(lt) else 3):
        sel = ls[lt == k]
        for j in range(1, k - 1):
            out.append(np.stack([vi[sel], vi[sel + j], vi[sel + j + 1]], -1))
    return np.concatenate(out) if out else np.zeros((0, 3), np.int32)


def cluster_proxy(src_me, dst_me, scale, cell):
    """dst_me = src_me simplified by vertex clustering (cells of `cell` in the scaled frame): the triangles whose
    corners fall in 3 different cells, once each. A light stand-in for the voxel copy (made watertight there)."""
    co = np.empty(len(src_me.vertices) * 3, np.float64)
    src_me.vertices.foreach_get("co", co)
    s = np.array(scale, np.float64)
    P = co.reshape(-1, 3) * s
    key = np.floor(P / cell).astype(np.int64)
    key -= key.min(0)
    dims = key.max(0) + 1
    flat = (key[:, 0] * dims[1] + key[:, 1]) * dims[2] + key[:, 2]
    uniq, inv = np.unique(flat, return_inverse=True)
    cnt = np.bincount(inv)
    rep = np.stack([np.bincount(inv, P[:, k]) for k in range(3)], -1) / cnt[:, None]
    T = inv[triangles(src_me)]
    ok = (T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])
    T = T[ok]
    srt = np.sort(T, 1)
    _u, first = np.unique(srt, axis=0, return_index=True)
    T = T[np.sort(first)]
    dst_me.clear_geometry()
    dst_me.vertices.add(len(rep))
    dst_me.vertices.foreach_set("co", (rep / s).astype(np.float32).ravel())
    dst_me.loops.add(len(T) * 3)
    dst_me.loops.foreach_set("vertex_index", T.astype(np.int32).ravel())
    dst_me.polygons.add(len(T))
    dst_me.polygons.foreach_set("loop_start", np.arange(0, len(T) * 3, 3, dtype=np.int32))
    dst_me.update(calc_edges=True)
    return len(T)


def _area(me, scale):
    co, ev, le, ls, lt, pn = mesh_arrays(me)
    # fan triangles of every polygon
    vi = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", vi)
    s = np.array(scale, np.float32)
    P = co * s
    first = np.repeat(ls, lt - 2)
    off = np.concatenate([np.arange(1, t - 1) for t in lt]) if len(lt) < 50000 else None
    if off is None:                                         # big meshes are triangles almost always
        tri = lt == 3
        a = P[vi[ls[tri]]]
        b = P[vi[ls[tri] + 1]]
        c = P[vi[ls[tri] + 2]]
        area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum()
        rest = np.nonzero(~tri)[0]
        for p in rest.tolist():
            pts = P[vi[ls[p]:ls[p] + lt[p]]]
            for k in range(1, len(pts) - 1):
                area += 0.5 * np.linalg.norm(np.cross(pts[k] - pts[0], pts[k + 1] - pts[0]))
        return float(area)
    a = P[vi[first]]
    b = P[vi[first + off]]
    c = P[vi[first + off + 1]]
    return float(0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1).sum())


def _sharp_kept(bm, segs, L, samples=3000):
    """Share of the original's hard-edge length that has a result edge on it (within 15% of an edge)."""
    pts = []
    step = max(1, len(segs) // samples)
    for a, b in segs[::step]:
        pts.append((a + b) / 2)
    if not pts:
        return None
    edges = [e for e in bm.edges]
    kd = KDTree(len(edges) * 3)
    for i, e in enumerate(edges):
        a, b = e.verts[0].co, e.verts[1].co
        for k, t in enumerate((0.25, 0.5, 0.75)):
            kd.insert(a.lerp(b, t), i * 3 + k)
    kd.balance()
    from mathutils.geometry import intersect_point_line
    ok = 0
    for p in pts:
        best = 1e9
        for _co, j, _d in kd.find_n(p, 6):
            e = edges[j // 3]
            q, t = intersect_point_line(p, e.verts[0].co, e.verts[1].co)
            t = max(0.0, min(1.0, t))
            best = min(best, (e.verts[0].co.lerp(e.verts[1].co, t) - p).length)
        ok += best < L * 0.15
    return ok / len(pts) * 100


def _swap_into(context, prev, work):
    """Give the previous result object the new mesh (its name, collections, modifiers and materials stay)."""
    old = prev.data
    new = work.data
    for m in old.materials:
        if m is not None and m.name not in {x.name for x in new.materials if x}:
            new.materials.append(m)
    for k in list(work.keys()):
        prev[k] = work[k]
    prev.matrix_world = work.matrix_world.copy()
    bpy.data.objects.remove(work)
    prev.data = new
    if old.users == 0:
        bpy.data.meshes.remove(old)
    new.name = prev.name
    prev.hide_set(False)
    return prev


class MODPRO_OT_auto_quads(bpy.types.Operator):
    """One click from a dense sculpt, scan or AI mesh to clean quads: target face count, hard edges kept,
symmetry, your Quad Draw strokes as guides, more quads where it bends. Works on millions of triangles"""
    bl_idname = "modpro.auto_quads"
    bl_label = "Auto Quads"
    bl_options = {'REGISTER', 'UNDO'}

    target_faces: IntProperty(name="Faces", default=4000, min=50, soft_max=50000, max=500000,
                              description="About how many quads the result has")
    keep_sharp: BoolProperty(name="Keep Hard Edges", default=True)
    sharp_angle: FloatProperty(name="Hard Angle", default=math.radians(35), min=math.radians(5),
                               max=math.radians(120), subtype='ANGLE',
                               description="Edges bent more than this are hard edges: quads line up on them")
    symmetry: EnumProperty(name="Symmetry", default='NONE', items=[
        ('NONE', "None", ""), ('X', "X", "Same quads on both sides of the part's X"),
        ('Y', "Y", ""), ('Z', "Z", "")])
    use_guides: BoolProperty(name="Use Strokes as Guides", default=True,
                             description="Quad Draw strokes / a retopo mesh stuck to this part: its open edges and "
                                         "sharp/seam edges become edge paths of the result")
    guide: StringProperty(name="Guide Mesh", default="", description="Empty: found by itself")
    adaptive: FloatProperty(name="Adaptive", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                            description="More quads where the surface bends, fewer on flat areas")
    relax: IntProperty(name="Relax", default=6, min=0, max=30)
    seed: IntProperty(name="Variation", default=0, min=0)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def execute(self, context):
        o = context.active_object
        src = R.source_of(o)
        prev = None
        if src is not None and not R.in_view_layer(context, src):
            self.report({'WARNING'}, R.EXCLUDED_MSG.format(name=src.name))
            return {'CANCELLED'}
        if src is not None:                         # redo from the design, in place: the same object gets new quads
            prev = o if o.get("modpro_aq_result") else None
            if prev is None:
                data = o.data
                bpy.data.objects.remove(o)
                if data.users == 0:
                    bpy.data.meshes.remove(data)
            src.hide_set(False)
        else:
            src = o
            prev = find_result(src)                 # run again on the design: refresh its result, no "Retopo.001"
        if prev is not None and not R.in_view_layer(context, prev):
            prev = None                             # a result in an excluded collection is left alone
        if prev is not None:
            prev.hide_set(True)
        g = guide_object(context, src, self.guide) if self.use_guides else None
        sel = [x for x in context.selected_objects if x is not src]
        try:
            work, rep = auto_quads(context, src, self.target_faces, self.keep_sharp, self.sharp_angle,
                                   self.symmetry, g, self.adaptive, self.relax, seed=self.seed)
        except Exception as ex:
            import traceback
            traceback.print_exc()
            work, rep = None, f"Auto Quads failed: {ex}"
        if work is not None and prev is not None and prev.name in bpy.data.objects:
            work = _swap_into(context, prev, work)
        elif prev is not None and prev.name in bpy.data.objects:
            prev.hide_set(False)
        if work is None:
            # never leave the user with nothing selected: the source comes back, active and selected
            src.hide_set(False)
            for x in context.selected_objects:
                x.select_set(False)
            for x in sel:
                if x.name in context.view_layer.objects:
                    x.select_set(True)
            src.select_set(True)
            context.view_layer.objects.active = src
            self.report({'WARNING'}, rep)
            return {'CANCELLED'}
        for x in context.selected_objects:
            x.select_set(False)
        work.select_set(True)
        context.view_layer.objects.active = work
        sk = f" · hard edges {rep['sharp_kept']:.0f}%" if rep.get("sharp_kept") is not None else ""
        if rep.get("holes"):
            sk += f" · {rep['holes']} open borders kept"
        gd = f" · {rep['guides']} guide strokes" if rep["guides"] else ""
        self.report({'INFO'}, f"{rep['source_tris']:,} tris → {rep['faces']:,} faces ({rep['quads']:.0f}% quads)"
                              f"{sk}{gd} in {rep['seconds']:.1f} s")
        return {'FINISHED'}


classes = (MODPRO_OT_auto_quads,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
