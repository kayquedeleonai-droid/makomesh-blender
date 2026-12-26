"""Quad Cage: turn a boolean result into an all-quad cage that subdivides cleanly and keeps its hard edges.

How it works (one History-free step; the design stays as a hidden reference, like Smart Retopo):

1. Read the design (modifiers applied, scale baked) and find its hard edges: face angle above the limit, or edges
   marked sharp / with bevel weight / crease. The hard edges cut the surface into patches (flat panels, the wall of
   a hole, a rounded side...) and are split into feature lines at the corners.
2. Isotropic remeshing (Botsch & Kobbelt): split long edges, collapse short ones, flip edges towards valence 6,
   slide the vertices along the surface. Hard-edge vertices only slide along their own feature line, corners never
   move, and every vertex stays on its own patch, so the hard edges come through exactly. The edge length shrinks
   where the surface curves ("Detail on Curvature") and every closed hard loop keeps enough sides to stay round.
3. Triangles are paired into quads (never across a hard edge), then every face is split Catmull-Clark style
   (centre + edge midpoints): the result is 100% quads, at the requested density.
4. Quad relax along the surface (hard edges pinned to their lines), so the quads are even.
5. Holding edges: every patch gets a thin inset ring along its border, so Subdivision Surface keeps the hard edge
   (a support loop on each side of it). Or edge creases, or nothing (pure cage).
6. Fit: the smooth vertices are nudged so the subdivided surface lands on the design (Subdivision shrinks curved
   areas).

Also: Clean to Quads, a light in-place pass (weld, flat n-gons dissolved, triangles paired, optional split to quads).
"""

import math
import time

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

SRC_KEY = "modpro_qcage_src"
CORNER_ANGLE = math.radians(35.0)      # a hard line turning more than this at a vertex is a corner
MIN_LOOP_SEGS = 4                       # a closed hard loop keeps at least this many sides (x2 after the split)


# ---------------------------------------------------------------------------
# Hard edges, feature lines and patches of the design
# ---------------------------------------------------------------------------

def hard_edges(bm, angle, use_marks=True):
    """Edges that must stay hard: face angle > angle, open borders, non-manifold, and (use_marks) edges marked
    sharp, with a bevel weight or a crease."""
    bw = bm.edges.layers.float.get("bevel_weight_edge")
    cr = bm.edges.layers.float.get("crease_edge")
    out = set()
    for e in bm.edges:
        if not e.link_faces:
            continue
        if len(e.link_faces) != 2:
            out.add(e)
            continue
        if e.calc_face_angle(0.0) > angle:
            out.add(e)
        elif use_marks and (not e.smooth or (bw and e[bw] > 0.0) or (cr and e[cr] > 0.0)):
            out.add(e)
    return out


class Chain:
    """A feature line (polyline) with arc-length parameter t."""

    def __init__(self, pts, closed):
        self.pts = [p.copy() for p in pts]
        self.closed = closed
        if closed:
            self.pts.append(self.pts[0].copy())
        self.cum = [0.0]
        for i in range(1, len(self.pts)):
            self.cum.append(self.cum[-1] + (self.pts[i] - self.pts[i - 1]).length)
        self.length = self.cum[-1] or 1e-9
        turn = 0.0
        for i in range(1, len(self.pts) - 1):
            a, b = self.pts[i] - self.pts[i - 1], self.pts[i + 1] - self.pts[i]
            if a.length > 1e-12 and b.length > 1e-12:
                turn += a.angle(b, 0.0)
        if closed and len(self.pts) > 2:
            a, b = self.pts[-1] - self.pts[-2], self.pts[1] - self.pts[0]
            if a.length > 1e-12 and b.length > 1e-12:
                turn += a.angle(b, 0.0)
        self.turn = turn
        self.size = 0.0        # target edge length along the line (set by the remesher)

    def wrap(self, t):
        if self.closed:
            return t % self.length
        return min(max(t, 0.0), self.length)

    def eval(self, t):
        t = self.wrap(t)
        cum = self.cum
        lo, hi = 0, len(cum) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if cum[mid] <= t:
                lo = mid
            else:
                hi = mid
        seg = cum[hi] - cum[lo]
        f = (t - cum[lo]) / seg if seg > 1e-12 else 0.0
        pts = self.pts
        p1, p2 = pts[lo], pts[hi]
        n = len(pts)
        if n <= 2:
            return p1.lerp(p2, f)
        if lo > 0:
            p0 = pts[lo - 1]
        elif self.closed:
            p0 = pts[-2]
        else:
            p0 = p1 * 2.0 - p2
        if hi < n - 1:
            p3 = pts[hi + 1]
        elif self.closed:
            p3 = pts[1]
        else:
            p3 = p2 * 2.0 - p1
        # centripetal-ish safety: fall back to the chord when the neighbours are very uneven
        l01, l12, l23 = (p1 - p0).length, (p2 - p1).length, (p3 - p2).length
        if l12 < 1e-12 or l01 > 4 * l12 or l23 > 4 * l12 or l01 * 4 < l12 or l23 * 4 < l12:
            return p1.lerp(p2, f)
        f2, f3 = f * f, f * f * f
        return 0.5 * ((2.0 * p1) + (-p0 + p2) * f + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * f2 +
                      (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * f3)

    def mid(self, ta, tb):
        """Parameter halfway between ta and tb (the short way round on a closed line)."""
        if self.closed:
            d = (tb - ta) % self.length
            if d > self.length * 0.5:
                d -= self.length
            return self.wrap(ta + d * 0.5)
        return (ta + tb) * 0.5

    def delta(self, ta, tb):
        """Signed tb - ta (the short way round on a closed line)."""
        d = tb - ta
        if self.closed:
            d %= self.length
            if d > self.length * 0.5:
                d -= self.length
        return d


def feature_lines(bm, feat):
    """Split the hard-edge graph into lines at corners. Returns (chains, vert_info) where vert_info[v] is
    ('C',) for a corner or ('F', chain_index, t) for a vertex on a line."""
    bm.verts.index_update()
    bm.edges.index_update()
    deg = {}
    for e in feat:
        for v in e.verts:
            deg[v] = deg.get(v, 0) + 1
    corner = set()
    for v, n in deg.items():
        if n != 2:
            corner.add(v)
            continue
        a, b = [e.other_vert(v) for e in v.link_edges if e in feat]
        da, db = v.co - a.co, b.co - v.co
        if da.length < 1e-12 or db.length < 1e-12 or da.angle(db, 0.0) > CORNER_ANGLE:
            corner.add(v)
    info = {v: ('C',) for v in corner}
    chains = []
    used = set()

    def walk(v0, e0):
        pts, verts = [v0.co], [v0]
        v, e = v0, e0
        while True:
            used.add(e)
            v = e.other_vert(v)
            pts.append(v.co)
            verts.append(v)
            if v in corner or v is v0:
                break
            nxt = [x for x in v.link_edges if x in feat and x not in used]
            if not nxt:
                break
            e = nxt[0]
        return pts, verts

    for v0 in sorted(corner, key=lambda v: v.index):
        for e0 in v0.link_edges:
            if e0 in feat and e0 not in used:
                pts, verts = walk(v0, e0)
                ch = Chain(pts, False)
                k = len(chains)
                chains.append(ch)
                for i, v in enumerate(verts):
                    if v not in corner:
                        info[v] = ('F', k, ch.cum[i])
    for e0 in sorted(feat, key=lambda e: e.index):     # closed lines without a corner (the rim of a round hole)
        if e0 in used:
            continue
        v0 = e0.verts[0]
        pts, verts = walk(v0, e0)
        if verts[-1] is v0:
            pts, verts = pts[:-1], verts[:-1]
        ch = Chain(pts, True)
        k = len(chains)
        chains.append(ch)
        for i, v in enumerate(verts):
            info[v] = ('F', k, ch.cum[i])
    return chains, info


def patches(bm, feat):
    """Face -> patch index: faces joined by soft edges."""
    pid = {}
    n = 0
    for f0 in bm.faces:
        if f0 in pid:
            continue
        pid[f0] = n
        stack = [f0]
        while stack:
            f = stack.pop()
            for e in f.edges:
                if e in feat:
                    continue
                for g in e.link_faces:
                    if g not in pid:
                        pid[g] = n
                        stack.append(g)
        n += 1
    return pid, n


# ---------------------------------------------------------------------------
# Isotropic remesher with feature lines (Botsch & Kobbelt 2004)
# ---------------------------------------------------------------------------

K_FREE, K_LINE, K_CORNER = 0, 1, 2


class PatchSurface:
    """The design surface of one patch. find_nearest() is BVHTree's, then Phong-smoothed with the patch's own vertex
    normals, so a faceted cylinder gives a round cage (flat patches are unchanged; hard edges stay put because the
    normals never mix two patches)."""

    def __init__(self, verts, tris, alpha=0.75):
        self.verts = verts
        self.tris = tris
        self.alpha = alpha
        self.bvh = BVHTree.FromPolygons(verts, tris, all_triangles=True)
        acc = {}
        for a, b, c in tris:
            pa, pb, pc = verts[a], verts[b], verts[c]
            n = (pb - pa).cross(pc - pa)
            if n.length < 1e-20:
                continue
            nn = n.normalized()
            for i, (u, w) in ((a, (pb - pa, pc - pa)), (b, (pc - pb, pa - pb)), (c, (pa - pc, pb - pc))):
                ang = u.angle(w, 0.0)
                acc[i] = acc.get(i, Vector()) + nn * ang
        self.vn = {i: n.normalized() for i, n in acc.items() if n.length > 1e-12}
        self.curved = any(self.vn[a].dot(self.vn[b]) < 0.9999 for a, b, _c in tris if a in self.vn and b in self.vn)

    def find_nearest(self, co):
        hit, nrm, i, d = self.bvh.find_nearest(co)
        if hit is None or not self.curved or self.alpha <= 0.0:
            return hit, nrm, i, d
        a, b, c = self.tris[i]
        pa, pb, pc = self.verts[a], self.verts[b], self.verts[c]
        na, nb, nc = self.vn.get(a, nrm), self.vn.get(b, nrm), self.vn.get(c, nrm)
        from mathutils.geometry import barycentric_transform
        w = barycentric_transform(hit, pa, pb, pc, Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1)))
        wa, wb, wc = w
        star = (wa * (hit - na * (hit - pa).dot(na)) + wb * (hit - nb * (hit - pb).dot(nb)) +
                wc * (hit - nc * (hit - pc).dot(nc)))
        out = hit.lerp(star, self.alpha)
        n = (na * wa + nb * wb + nc * wc)
        if n.length > 1e-12:
            nrm = n.normalized()
        return out, nrm, i, (out - co).length


class Remesher:
    def __init__(self, bm, feat, chains, info, pid, npatch, h, detail=0.5):
        self.bm = bm
        self.chains = chains
        self.h = h
        self.L_kind = bm.verts.layers.int.new("qc_kind")
        self.L_chain = bm.verts.layers.int.new("qc_chain")
        self.L_t = bm.verts.layers.float.new("qc_t")
        self.L_feat = bm.edges.layers.int.new("qc_feat")
        self.L_patch = bm.faces.layers.int.new("qc_patch")
        # feat / info / pid are keyed by element index (new layers make old element references unsafe)
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        for v in bm.verts:
            v[self.L_kind] = K_FREE
        for vi, i in info.items():
            v = bm.verts[vi]
            if i[0] == 'C':
                v[self.L_kind] = K_CORNER
            else:
                v[self.L_kind] = K_LINE
                v[self.L_chain] = i[1]
                v[self.L_t] = i[2]
        for e in bm.edges:
            e[self.L_feat] = 0
        for ei in feat:
            bm.edges[ei][self.L_feat] = 1
        for f in bm.faces:
            f[self.L_patch] = pid[f.index]
        pid = {f: f[self.L_patch] for f in bm.faces}
        # one surface per patch: a vertex never slides over a hard edge onto the next panel
        self.bvh = {}
        bm.verts.index_update()
        by = {}
        for f in bm.faces:
            by.setdefault(pid[f], []).append(f)
        allv = [v.co.copy() for v in bm.verts]
        for p, fs in by.items():
            tris = []
            for f in fs:
                vs = [v.index for v in f.verts]
                for k in range(1, len(vs) - 1):
                    tris.append((vs[0], vs[k], vs[k + 1]))
            self.bvh[p] = PatchSurface(allv, tris)
        self.bvh_all = BVHTree.FromBMesh(bm)
        self._counts = None
        self._pending = None
        self._sizing(detail, by)

    # -- sizing: smaller edges where the design curves --------------------------------------------------------
    def _sizing(self, detail, by):
        h = self.h
        cs, ks = [], []
        bm = self.bm
        bm.normal_update()
        for p, fs in by.items():
            pts = [(f.calc_center_median(), f.normal.copy()) for f in fs if f.calc_area() > 1e-14]
            if not pts:
                continue
            kd = KDTree(len(pts))
            for i, (c, _n) in enumerate(pts):
                kd.insert(c, i)
            kd.balance()
            r = h * 0.75
            for c, n in pts:
                k = 0.0
                for co, j, d in kd.find_range(c, r):
                    if d < h * 0.125:
                        continue
                    a = n.angle(pts[j][1], 0.0)
                    if a > math.radians(2.0):
                        k = max(k, a / d)
                cs.append(c)
                ks.append(k)
        self.kd_size = KDTree(max(1, len(cs)))
        self.sizes = []
        for i, (c, k) in enumerate(zip(cs, ks)):
            self.kd_size.insert(c, i)
            self.sizes.append(max(h * 0.25, h / (1.0 + 2.0 * detail * k * h)))
        self.kd_size.balance()
        for ch in self.chains:
            s = h
            if ch.length > 1e-9 and detail > 0:
                kap = ch.turn / ch.length
                s = max(h * 0.25, h / (1.0 + 2.0 * detail * kap * h))
            if ch.closed:
                s = min(s, ch.length / MIN_LOOP_SEGS)
            ch.size = s

    def size_at(self, v):
        if v[self.L_kind] == K_LINE:
            return self.chains[v[self.L_chain]].size
        if not self.sizes:
            return self.h
        _co, i, _d = self.kd_size.find(v.co)
        s = self.sizes[i] if i is not None else self.h
        if v[self.L_kind] == K_CORNER:
            for e in v.link_edges:
                if e[self.L_feat]:
                    o = e.other_vert(v)
                    if o[self.L_kind] == K_LINE:
                        s = min(s, self.chains[o[self.L_chain]].size)
        return s

    def vpatch(self, v):
        for f in v.link_faces:
            return f[self.L_patch]
        return -1

    # -- the four steps ------------------------------------------------------------------------------------------
    def split_long(self, sz):
        bm = self.bm
        todo = []
        for e in bm.edges:
            a, b = e.verts
            t = min(sz.get(a, self.h), sz.get(b, self.h))
            ln = e.calc_length()
            if ln > t * 4.0 / 3.0:
                todo.append((ln / t, e))
        todo.sort(key=lambda x: -x[0])
        n = 0
        for _r, e in todo:
            if not e.is_valid:
                continue
            a, b = e.verts
            nv = self.split_edge(e)
            if nv is not None:
                sz[nv] = min(sz.get(a, self.h), sz.get(b, self.h))
                n += 1
        return n

    def split_edge(self, e):
        """Split e in the middle (on its hard line if it is one) and re-triangulate both sides."""
        bm = self.bm
        a, b = e.verts
        feat = e[self.L_feat]
        if feat:
            ch, t = self._line_mid(a, b)
            if ch is None:
                return None
        ne, nv = bmesh.utils.edge_split(e, a, 0.5)
        ne[self.L_feat] = feat
        if feat:
            nv[self.L_kind] = K_LINE
            nv[self.L_chain] = ch
            nv[self.L_t] = t
            nv.co = self.chains[ch].eval(t)
        else:
            nv[self.L_kind] = K_FREE
        for f in list(nv.link_faces):
            if len(f.verts) == 4:
                nb = {x.other_vert(nv) for x in nv.link_edges}
                opp = [v for v in f.verts if v is not nv and v not in nb]
                if opp:
                    bmesh.utils.face_split(f, nv, opp[0])
        if not feat:
            tree = self.bvh.get(self.vpatch(nv))
            if tree is not None:
                hit = tree.find_nearest(nv.co)[0]
                if hit is not None:
                    nv.co = hit
        return nv

    def equalize_loops(self):
        """Every closed hard loop gets exactly round(length / size) evenly spaced edges, so the two rims of a hole
        (same length, same curvature) match and its wall can become a clean grid."""
        changed = 0
        for k, ch in enumerate(self.chains):
            if not ch.closed:
                continue
            target = max(MIN_LOOP_SEGS, int(round(ch.length / max(ch.size, 1e-9))))
            for _guard in range(64):
                es = [e for e in self.bm.edges if e[self.L_feat] and all(
                    v[self.L_kind] == K_LINE and v[self.L_chain] == k for v in e.verts)]
                n = len(es)
                if n == target or not es:
                    break
                if n < target:
                    e = max(es, key=lambda x: x.calc_length())
                    if self.split_edge(e) is None:
                        break
                else:
                    sz = {}
                    done = False
                    for e in sorted(es, key=lambda x: x.calc_length()):
                        self._counts = None
                        res = self._collapse_plan(e, sz)
                        if res is None:
                            continue
                        keep, gone, co, layers = res
                        state = (keep[self.L_kind], keep[self.L_chain], keep[self.L_t])
                        keep.co = co
                        gone.co = co
                        bmesh.ops.weld_verts(self.bm, targetmap={gone: keep})
                        if keep.is_valid:
                            keep[self.L_kind], keep[self.L_chain], keep[self.L_t] = state
                            for lay, val in layers:
                                keep[lay] = val
                        done = True
                        break
                    if not done:
                        break
                changed += 1
            # even spacing along the loop
            vs = sorted({v for e in self.bm.edges if e[self.L_feat] for v in e.verts
                         if v[self.L_kind] == K_LINE and v[self.L_chain] == k}, key=lambda v: v[self.L_t])
            if len(vs) >= 3:
                t0 = vs[0][self.L_t]
                step = ch.length / len(vs)
                for i, v in enumerate(vs):
                    v[self.L_t] = ch.wrap(t0 + i * step)
                    v.co = ch.eval(v[self.L_t])
        return changed

    def _line_mid(self, a, b):
        """(chain, t) of the midpoint of a hard edge between a and b."""
        ka, kb = a[self.L_kind], b[self.L_kind]
        if ka == K_LINE and kb == K_LINE:
            if a[self.L_chain] != b[self.L_chain]:
                return None, 0.0
            ch = self.chains[a[self.L_chain]]
            return a[self.L_chain], ch.mid(a[self.L_t], b[self.L_t])
        if ka == K_LINE or kb == K_LINE:
            v, c = (a, b) if ka == K_LINE else (b, a)
            k = v[self.L_chain]
            ch = self.chains[k]
            tc = self._corner_t(ch, c, v[self.L_t])
            return k, ch.mid(v[self.L_t], tc)
        # corner - corner: the line that joins them (two lines can join the same corners: take the nearer one)
        return corner_line(self.chains, a.co, b.co)

    def _corner_t(self, ch, c, tnear):
        """Parameter of corner c on chain ch (the end nearest to tnear)."""
        if ch.closed:
            return tnear
        d0 = (ch.pts[0] - c.co).length
        d1 = (ch.pts[-1] - c.co).length
        if abs(d0 - d1) < 1e-9:
            return 0.0 if tnear < ch.length * 0.5 else ch.length
        return 0.0 if d0 < d1 else ch.length

    def collapse_short(self, sz, passes=4):
        """Collapse edges shorter than 4/5 of the target. Independent collapses (no shared one-ring) are welded in
        one call per pass: a bmesh op per edge would be slow on big meshes."""
        bm = self.bm
        total = 0
        for _p in range(passes):
            self._counts = None
            self._pending = None
            todo = []
            for e in bm.edges:
                a, b = e.verts
                t = min(sz.get(a, self.h), sz.get(b, self.h))
                ln = e.calc_length()
                if ln < t * 0.8:
                    todo.append((ln / t, e))
            if not todo:
                break
            todo.sort(key=lambda x: x[0])
            locked = set()
            plans = []
            for _r, e in todo:
                a, b = e.verts
                if a in locked or b in locked:
                    continue
                res = self._collapse_plan(e, sz)
                if res is None:
                    continue
                keep, gone, co, layers = res
                if self._pending is not None and self._counts is not None:
                    self._counts[self._pending] = self._counts.get(self._pending, 1) - 1
                state = (keep[self.L_kind], keep[self.L_chain], keep[self.L_t])
                plans.append((keep, gone, co, state, layers))
                for v in (a, b):
                    locked.add(v)
                    for x in v.link_edges:
                        locked.add(x.other_vert(v))
            if not plans:
                break
            for keep, gone, co, state, layers in plans:
                keep.co = co
                gone.co = co
            bmesh.ops.weld_verts(bm, targetmap={gone: keep for keep, gone, _c, _s, _l in plans})
            for keep, gone, co, state, layers in plans:
                s_ = keep if keep.is_valid else None
                if s_ is None:
                    continue
                s_[self.L_kind], s_[self.L_chain], s_[self.L_t] = state
                for lay, val in layers:
                    s_[lay] = val
                sz[s_] = self.size_at(s_)
            total += len(plans)
        return total

    def _collapse_plan(self, e, sz):
        self._pending = None
        a, b = e.verts
        if len(e.link_faces) != 2 and not e[self.L_feat]:
            return None
        ka, kb = a[self.L_kind], b[self.L_kind]
        feat = e[self.L_feat]
        layers = []
        if ka == K_FREE and kb == K_FREE:
            keep, gone, co = a, b, (a.co + b.co) * 0.5
            if self.vpatch(a) != self.vpatch(b):
                return None
        elif ka == K_FREE:
            keep, gone, co = b, a, b.co.copy()
        elif kb == K_FREE:
            keep, gone, co = a, b, a.co.copy()
        elif not feat:
            return None
        elif ka == K_CORNER and kb == K_CORNER:
            return None
        elif ka == K_CORNER or kb == K_CORNER:
            keep, gone = (a, b) if ka == K_CORNER else (b, a)
            co = keep.co.copy()
            ch = self.chains[gone[self.L_chain]]
            # don't shrink a line to nothing
            if ch.length < 2.0 * ch.size * 0.8 and not ch.closed:
                return None
        else:
            if a[self.L_chain] != b[self.L_chain]:
                return None
            k = a[self.L_chain]
            ch = self.chains[k]
            if ch.closed and self._line_count(k) <= MIN_LOOP_SEGS:
                return None
            t = ch.mid(a[self.L_t], b[self.L_t])
            keep, gone, co = a, b, ch.eval(t)
            layers = [(self.L_t, t)]
            if ch.closed and self._counts is not None:
                self._pending = k
        # link condition: the two ends share exactly the vertices opposite the edge
        na = {x.other_vert(a) for x in a.link_edges}
        nb = {x.other_vert(b) for x in b.link_edges}
        common = na & nb
        if len(common) != len(e.link_faces):
            return None
        # a hard edge must not be welded onto another hard edge (two lines through one vertex)
        if not feat and keep[self.L_kind] != K_FREE and gone[self.L_kind] != K_FREE:
            return None
        lim = min(sz.get(a, self.h), sz.get(b, self.h)) * 4.0 / 3.0
        ef = set(e.link_faces)
        for x in gone.link_edges:
            o = x.other_vert(gone)
            if o is keep:
                continue
            if (o.co - co).length > lim:
                return None
        for x in keep.link_edges:
            o = x.other_vert(keep)
            if o is gone:
                continue
            if (o.co - co).length > lim:
                return None
        # no face may flip or collapse
        for v in (keep, gone):
            for f in v.link_faces:
                if f in ef:
                    continue
                pts = [co if (u is keep or u is gone) else u.co for u in f.verts]
                n0 = f.normal
                n1 = (pts[1] - pts[0]).cross(pts[2] - pts[0])
                if n1.length < 1e-14 or n1.normalized().dot(n0) < 0.3:
                    return None
        # keep vertices with at least 3 edges
        for o in common:
            if len(o.link_edges) <= 3:
                return None
        return keep, gone, co, layers

    def _line_count(self, k):
        """Edges on closed line k (cached per collapse pass)."""
        c = self._counts
        if c is None:
            c = self._counts = {}
            for e in self.bm.edges:
                if e[self.L_feat]:
                    a, b = e.verts
                    if a[self.L_kind] == K_LINE and b[self.L_kind] == K_LINE and a[self.L_chain] == b[self.L_chain]:
                        c[a[self.L_chain]] = c.get(a[self.L_chain], 0) + 1
        return c.get(k, 0)

    def flip(self):
        n = 0
        for e in list(self.bm.edges):
            if not e.is_valid or e[self.L_feat] or len(e.link_faces) != 2:
                continue
            f1, f2 = e.link_faces
            if len(f1.verts) != 3 or len(f2.verts) != 3:
                continue
            a, b = e.verts
            c = [v for v in f1.verts if v is not a and v is not b][0]
            d = [v for v in f2.verts if v is not a and v is not b][0]
            if c is d or any(x.other_vert(c) is d for x in c.link_edges):
                continue
            if f1.normal.angle(f2.normal, 0.0) > math.radians(20.0):
                continue

            def opt(v):
                return 4 if v.is_boundary else (6 if v[self.L_kind] != K_CORNER else len(v.link_edges))

            va, vb, vc, vd = (len(v.link_edges) for v in (a, b, c, d))
            before = (va - opt(a)) ** 2 + (vb - opt(b)) ** 2 + (vc - opt(c)) ** 2 + (vd - opt(d)) ** 2
            after = (va - 1 - opt(a)) ** 2 + (vb - 1 - opt(b)) ** 2 + (vc + 1 - opt(c)) ** 2 + (vd + 1 - opt(d)) ** 2
            if after >= before:
                continue
            # the flipped triangles must face the same way and not be slivers
            nrm = f1.normal + f2.normal
            t1 = (a.co - c.co).cross(d.co - c.co)
            t2 = (b.co - d.co).cross(c.co - d.co)
            if t1.length < 1e-14 or t2.length < 1e-14:
                continue
            if (t1.dot(nrm) > 0) != (t2.dot(nrm) > 0):
                continue
            if abs(t1.normalized().dot(t2.normalized())) < 0.5:
                continue
            if bmesh.utils.edge_rotate(e, False) is not None:
                n += 1
        self.bm.normal_update()
        return n

    def relax(self, lam=0.5):
        bm = self.bm
        bm.normal_update()
        new = {}
        for v in bm.verts:
            k = v[self.L_kind]
            if k == K_CORNER or not v.link_edges:
                continue
            if k == K_LINE:
                ch = self.chains[v[self.L_chain]]
                ts = []
                for e in v.link_edges:
                    if not e[self.L_feat]:
                        continue
                    o = e.other_vert(v)
                    if o[self.L_kind] == K_LINE and o[self.L_chain] == v[self.L_chain]:
                        ts.append(ch.delta(v[self.L_t], o[self.L_t]))
                    elif o[self.L_kind] == K_CORNER:
                        ts.append(ch.delta(v[self.L_t], self._corner_t(ch, o, v[self.L_t])))
                if len(ts) == 2:
                    new[v] = ('T', ch.wrap(v[self.L_t] + lam * 0.5 * (ts[0] + ts[1])))
                continue
            # area-weighted centroid of the one-ring triangles (keeps the size distribution)
            acc, wsum = Vector(), 0.0
            for f in v.link_faces:
                a = f.calc_area()
                acc += f.calc_center_median() * a
                wsum += a
            if wsum < 1e-14:
                continue
            q = acc / wsum
            d = q - v.co
            d -= v.normal * d.dot(v.normal)
            new[v] = ('P', v.co + d * lam)
        for v, (kind, val) in new.items():
            if kind == 'T':
                v[self.L_t] = val
                v.co = self.chains[v[self.L_chain]].eval(val)
            else:
                self.project(v, val)

    def project(self, v, co):
        p = self.vpatch(v)
        tree = self.bvh.get(p, self.bvh_all)
        hit, nrm, _i, _d = tree.find_nearest(co)
        if hit is None:
            return
        if v.normal.length > 0.5 and nrm.dot(v.normal) < 0.2:
            return        # would land on the far side of a thin part
        v.co = hit

    def fix_line_fans(self):
        """A triangle with two hard edges meeting at a line vertex (not a corner) leaves that vertex with one face
        on its side, which turns into a folded support quad later: split the triangle's third edge."""
        n = 0
        for f in list(self.bm.faces):
            if not f.is_valid or len(f.verts) != 3:
                continue
            for l in f.loops:
                v = l.vert
                if v[self.L_kind] != K_LINE:
                    continue
                e1, e2 = l.edge, l.link_loop_prev.edge
                if e1[self.L_feat] and e2[self.L_feat]:
                    third = l.link_loop_next.edge
                    if third[self.L_feat]:
                        break
                    a = third.verts[0]
                    ne, nv = bmesh.utils.edge_split(third, a, 0.5)
                    ne[self.L_feat] = 0
                    nv[self.L_kind] = K_FREE
                    for g in list(nv.link_faces):
                        if len(g.verts) == 4:
                            nb = {x.other_vert(nv) for x in nv.link_edges}
                            opp = [u for u in g.verts if u is not nv and u not in nb]
                            if opp:
                                bmesh.utils.face_split(g, nv, opp[0])
                    tree = self.bvh.get(self.vpatch(nv))
                    if tree is not None:
                        hit = tree.find_nearest(nv.co)[0]
                        if hit is not None:
                            nv.co = hit
                    n += 1
                    break
        return n

    def run(self, iterations=8):
        for it in range(iterations):
            sz = {v: self.size_at(v) for v in self.bm.verts}
            self.split_long(sz)
            sz = {v: self.size_at(v) for v in self.bm.verts}
            self.collapse_short(sz)
            self.flip()
            self.relax(0.6 if it < iterations - 1 else 0.4)
        self.equalize_loops()
        self.flip()
        self.fix_line_fans()
        self.relax(0.3)
        self.relax(0.3)
        self.bm.normal_update()


# ---------------------------------------------------------------------------
# Triangles -> all quads
# ---------------------------------------------------------------------------

def pair_triangles(bm, L_feat, L_kind=None):
    for e in bm.edges:
        e.smooth = not e[L_feat]
    tris = [f for f in bm.faces if len(f.verts) == 3]
    bmesh.ops.join_triangles(bm, faces=tris, cmp_sharp=True, angle_face_threshold=math.radians(25.0),
                             angle_shape_threshold=math.radians(70.0), topology_influence=1.0)
    if L_kind is None:
        return
    # a quad holding both hard edges of a line vertex (not a corner) would fold its support ring: split it back
    for f in list(bm.faces):
        if len(f.verts) != 4:
            continue
        for l in f.loops:
            v = l.vert
            if v[L_kind] == K_LINE and l.edge[L_feat] and l.link_loop_prev.edge[L_feat]:
                opp = l.link_loop_next.link_loop_next.vert
                bmesh.utils.face_split(f, v, opp)
                break


def cc_split(bm, chains, L):
    """Every face -> one quad per corner (centre + edge midpoints). Returns a new bmesh with the same layers
    (kind / chain / t on verts, feat on edges, patch on faces)."""
    Lk, Lc, Lt, Lf, Lp = L
    out = bmesh.new()
    ok, oc, ot = (out.verts.layers.int.new("qc_kind"), out.verts.layers.int.new("qc_chain"),
                  out.verts.layers.float.new("qc_t"))
    of = out.edges.layers.int.new("qc_feat")
    op = out.faces.layers.int.new("qc_patch")
    vmap = {}
    for v in bm.verts:
        nv = out.verts.new(v.co)
        nv[ok], nv[oc], nv[ot] = v[Lk], v[Lc], v[Lt]
        vmap[v] = nv
    emap = {}
    for e in bm.edges:
        a, b = e.verts
        nv = out.verts.new((a.co + b.co) * 0.5)
        if e[Lf]:
            nv[ok] = K_LINE
            k, t = _edge_line_mid(e, chains, Lk, Lc, Lt)
            if k is not None:
                nv[oc] = k
                nv[ot] = t
                nv.co = chains[k].eval(t)
        emap[e] = nv
    feat_pairs = set()
    for e in bm.edges:
        if e[Lf]:
            m = emap[e]
            feat_pairs.add(frozenset((vmap[e.verts[0]], m)))
            feat_pairs.add(frozenset((vmap[e.verts[1]], m)))
    for f in bm.faces:
        c = out.verts.new(f.calc_center_median())
        loops = list(f.loops)
        n = len(loops)
        for i in range(n):
            l = loops[i]
            prev = loops[i - 1]
            q = (vmap[l.vert], emap[l.edge], c, emap[prev.edge])
            try:
                nf = out.faces.new(q)
            except ValueError:
                continue
            nf[op] = f[Lp]
            nf.smooth = True
    out.edges.ensure_lookup_table()
    for e in out.edges:
        if frozenset(e.verts) in feat_pairs:
            e[of] = 1
    out.normal_update()
    return out, (ok, oc, ot, of, op)


def _edge_line_mid(e, chains, Lk, Lc, Lt):
    a, b = e.verts
    ka, kb = a[Lk], b[Lk]
    if ka == K_LINE and kb == K_LINE and a[Lc] == b[Lc]:
        ch = chains[a[Lc]]
        return a[Lc], ch.mid(a[Lt], b[Lt])
    if ka == K_LINE or kb == K_LINE:
        v, c = (a, b) if ka == K_LINE else (b, a)
        ch = chains[v[Lc]]
        if ch.closed:
            return None, 0.0
        d0, d1 = (ch.pts[0] - c.co).length, (ch.pts[-1] - c.co).length
        tc = 0.0 if d0 < d1 else ch.length
        return v[Lc], ch.mid(v[Lt], tc)
    return corner_line(chains, a.co, b.co)


def corner_line(chains, pa, pb, tol=1e-6):
    """(chain, t of its middle) for the line running from corner pa to corner pb; when several do (a round rim
    split by two corners), the one whose middle is nearest to the edge's middle."""
    mid = (pa + pb) * 0.5
    best, bd = None, None
    for k, ch in enumerate(chains):
        if ch.closed:
            continue
        p0, p1 = ch.pts[0], ch.pts[-1]
        if ((p0 - pa).length < tol and (p1 - pb).length < tol) or ((p0 - pb).length < tol and (p1 - pa).length < tol):
            d = (ch.eval(ch.length * 0.5) - mid).length
            if bd is None or d < bd:
                best, bd = k, d
    if best is None:
        return None, 0.0
    return best, chains[best].length * 0.5


def quad_relax(bm, chains, L, bvh, iterations=10, lam=0.5, pinned=()):
    """Even out the quads along the surface; vertices on hard lines slide along them, corners stay."""
    Lk, Lc, Lt, Lf, Lp = L
    pinned = set(pinned)
    for _it in range(iterations):
        bm.normal_update()
        new = {}
        for v in bm.verts:
            if v in pinned:
                continue
            k = v[Lk]
            if k == K_CORNER or not v.link_faces:
                continue
            if k == K_LINE:
                ch = chains[v[Lc]]
                ts = []
                for e in v.link_edges:
                    if not e[Lf]:
                        continue
                    o = e.other_vert(v)
                    if o[Lk] == K_LINE and o[Lc] == v[Lc]:
                        ts.append(ch.delta(v[Lt], o[Lt]))
                    elif o[Lk] == K_CORNER and not ch.closed:
                        d0, d1 = (ch.pts[0] - o.co).length, (ch.pts[-1] - o.co).length
                        ts.append(ch.delta(v[Lt], 0.0 if d0 < d1 else ch.length))
                if len(ts) == 2:
                    new[v] = ('T', ch.wrap(v[Lt] + lam * 0.5 * (ts[0] + ts[1])))
                continue
            if v.is_boundary:
                continue
            # quad Laplacian: average of the face centres (weights the diagonals in, keeps quads square)
            acc = Vector()
            for f in v.link_faces:
                acc += f.calc_center_median()
            q = acc / len(v.link_faces)
            acc2 = Vector()
            for e in v.link_edges:
                acc2 += e.other_vert(v).co
            q = (q + acc2 / len(v.link_edges)) * 0.5
            d = q - v.co
            d -= v.normal * d.dot(v.normal)
            new[v] = ('P', v.co + d * lam)
        for v, (kind, val) in new.items():
            if kind == 'T':
                v[Lt] = val
                v.co = chains[v[Lc]].eval(val)
            else:
                p = next(iter(v.link_faces))[Lp]
                tree = bvh.get(p)
                if tree is None:
                    continue
                hit, nrm, _i, _d = tree.find_nearest(val)
                if hit is not None and (v.normal.length < 0.5 or nrm.dot(v.normal) > 0.2):
                    v.co = hit


# ---------------------------------------------------------------------------
# Tubes: the wall of a drilled hole (or a boss) as a clean grid
# ---------------------------------------------------------------------------

def _patch_loops(fs, Lp, p):
    """Border loops (vertex lists) of the faces fs of patch p, or None if they don't close."""
    fset = set(fs)
    nxt = {}
    for f in fs:
        for l in f.loops:
            e = l.edge
            if sum(1 for g in e.link_faces if g in fset) == 1:
                nxt[l.vert] = l.link_loop_next.vert
    loops, seen = [], set()
    for v0 in nxt:
        if v0 in seen:
            continue
        loop, v = [], v0
        while v not in seen:
            seen.add(v)
            loop.append(v)
            v = nxt.get(v)
            if v is None:
                return None
        if v is not v0:
            return None
        loops.append(loop)
    return loops


def grid_tubes(bm, L, bvh, edge):
    """A patch shaped like a tube (two border loops with the same number of vertices: the wall of a round hole, a
    boss, a pipe) is re-made as a straight grid between its two rims: loops run around the hole, no poles."""
    Lk, Lc, Lt, Lf, Lp = L
    by = {}
    for f in bm.faces:
        by.setdefault(f[Lp], []).append(f)
    done = 0
    for p, fs in by.items():
        loops = _patch_loops(fs, Lp, p)
        if not loops or len(loops) != 2 or len(loops[0]) != len(loops[1]) or len(loops[0]) < 6:
            continue
        verts = {v for f in fs for v in f.verts}
        edges = {e for f in fs for e in f.edges}
        if len(verts) - len(edges) + len(fs) != 0:
            continue                                  # not an annulus
        A, B = loops
        n = len(A)
        best = None
        for Bo in (B, B[::-1]):
            for sft in range(n):
                d = sum((A[i].co - Bo[(i + sft) % n].co).length for i in range(n))
                if best is None or d < best[0]:
                    best = (d, Bo, sft)
        _d, Bo, sft = best
        B2 = [Bo[(i + sft) % n] for i in range(n)]
        lens = [(A[i].co - B2[i].co).length for i in range(n)]
        mean = sum(lens) / n
        if mean < 1e-9 or max(lens) > 2.5 * min(lens) + edge:
            continue                                  # rims too twisted for a straight grid
        rows = max(1, int(round(mean / edge)))
        tree = bvh.get(p)
        nrm_ref = fs[0].normal.copy()
        c_ref = fs[0].calc_center_median()
        if tree is not None:
            _h, nn, _i, _dd = tree.find_nearest(c_ref)
            if nn is not None:
                nrm_ref = nn
        # plan the grid first and keep the old faces if any planned quad would fold (a notch in the wall)
        plan = [[v.co.copy() for v in A]]
        for r in range(1, rows):
            row = []
            for i in range(n):
                co = A[i].co.lerp(B2[i].co, r / rows)
                if tree is not None:
                    hit = tree.find_nearest(co)[0]
                    if hit is not None:
                        co = hit
                row.append(co)
            plan.append(row)
        plan.append([v.co.copy() for v in B2])
        sign, ok = 0, True
        for r in range(rows):
            for i in range(n):
                a, b, c = plan[r][i], plan[r][(i + 1) % n], plan[r + 1][(i + 1) % n]
                d = plan[r + 1][i]
                fn = (c - a).cross(d - b)
                ctr = (a + b + c + d) * 0.25
                sn = None
                if tree is not None:
                    sn = tree.find_nearest(ctr)[1]
                if fn.length < 1e-14 or sn is None:
                    ok = False
                    break
                dd = fn.normalized().dot(sn)
                sgn = 1 if dd > 0 else -1
                if abs(dd) < 0.5 or (sign and sgn != sign):
                    ok = False
                    break
                sign = sgn
            if not ok:
                break
        if not ok:
            continue
        bmesh.ops.delete(bm, geom=list(fs), context='FACES_ONLY')
        border = set(A) | set(B2)
        loose_e = [e for e in edges if e.is_valid and not e.link_faces and not (e.verts[0] in border and
                                                                                 e.verts[1] in border and e[Lf])]
        bmesh.ops.delete(bm, geom=loose_e, context='EDGES')
        loose_v = [v for v in verts if v.is_valid and v not in border and not v.link_edges]
        if loose_v:
            bmesh.ops.delete(bm, geom=loose_v, context='VERTS')
        grid = [A]
        for r in range(1, rows):
            row = []
            for i in range(n):
                v = bm.verts.new(plan[r][i])
                v[Lk] = K_FREE
                row.append(v)
            grid.append(row)
        grid.append(B2)
        new = []
        for r in range(rows):
            for i in range(n):
                q = (grid[r][i], grid[r][(i + 1) % n], grid[r + 1][(i + 1) % n], grid[r + 1][i])
                try:
                    f = bm.faces.new(q)
                except ValueError:
                    continue
                f[Lp] = p
                f.smooth = True
                new.append(f)
        bm.normal_update()
        if new:
            # face the same way as the design
            ref = min(new, key=lambda f: (f.calc_center_median() - c_ref).length)
            if ref.normal.dot(nrm_ref) < 0:
                for f in new:
                    f.normal_flip()
        done += 1
    bm.normal_update()
    return done


# ---------------------------------------------------------------------------
# Holding edges
# ---------------------------------------------------------------------------

def _inset_patch(bm, fs, width, L, tree, transfer):
    """Inset one patch's faces by width (clamped so it never folds). Returns (strip faces, ring verts, border verts).
    inset_region usually keeps the old vertex for the inner ring and leaves a new one on the border, but not always,
    so both cases are handled: the ring vertex is whichever moved off the border. transfer: the border vertex gets
    the hard-line info."""
    Lk, Lc, Lt, Lf, Lp = L
    old = {v: v.co.copy() for f in fs for v in f.verts}
    kd = KDTree(max(1, len(old)))
    for i, co in enumerate(old.values()):
        kd.insert(co, i)
    kd.balance()
    before = set(bm.verts)
    res = bmesh.ops.inset_region(bm, faces=fs, use_boundary=True, use_even_offset=True, thickness=width, depth=0.0)
    strip = res['faces']
    newset = {v for f in strip for v in f.verts if v not in before}

    def at_old(v):
        if v in old:
            return (v.co - old[v]).length <= 1e-9
        _c, _i, d = kd.find(v.co)
        return d is not None and d < 1e-7

    border = {v for v in newset if at_old(v)} | {v for v in old if at_old(v) and any(f in strip for f in v.link_faces)}
    ring = [v for v in old if not at_old(v)] + [v for v in newset if v not in border]
    ringset = set(ring)
    frac, full, partner, start = {}, {}, {}, {}
    for m in ring:
        o = next((e.other_vert(m) for e in m.link_edges if e.other_vert(m) in border), None)
        if o is None:
            continue
        partner[m] = o
        p0 = o.co.copy()
        start[m] = p0
        # the old neighbours inside (ahead of the ring) limit how far it goes: it never folds over
        nbr = [old.get(e.other_vert(m), e.other_vert(m).co) for e in m.link_edges
               if e.other_vert(m) not in border and e.other_vert(m) not in newset]
        d = m.co - p0
        full[m] = d
        lim = width * 2.0
        if d.length > 1e-12:
            dh = d.normalized()
            for u in nbr:
                pr = (u - p0).dot(dh)
                if pr > 0.25 * (u - p0).length:
                    lim = min(lim, 0.45 * pr)
            frac[m] = min(1.0, lim / d.length)
        else:
            frac[m] = 1.0
    # neighbours along the ring may differ by 25% at most: a jagged ring would fold its corner quads
    for _k in range(4):
        for m in frac:
            rn = [e.other_vert(m) for e in m.link_edges if e.other_vert(m) in frac]
            if rn:
                frac[m] = min(frac[m], 1.25 * min(frac[r] for r in rn))
    for m in ring:
        if m in frac:
            m.co = start[m] + full[m] * frac[m]
        if tree is not None:
            hit = tree.find_nearest(m.co)[0]
            if hit is not None:
                m.co = hit
        o = partner.get(m)
        if transfer:
            if o is not None and o in newset and m in old:
                o[Lk], o[Lc], o[Lt] = m[Lk], m[Lc], m[Lt]
            m[Lk] = K_FREE
    return strip, [m for m in ring if m in partner], partner


def _untangle(bm, links, bvh, rounds=8):
    """Safety net: a ring face that ends up facing away from the design (a fold in a tight spot) pulls its ring
    vertices back towards the hard edge until nothing is folded."""
    by_v = {}
    for m, o, lv, t, p in links:
        by_v[m] = (o, lv, t, p)
        if lv is not None:
            by_v[lv] = (o, None, None, p)
    for _r in range(rounds):
        bm.normal_update()
        bad = set()
        for f in {f for m in by_v for f in m.link_faces}:
            c = f.calc_center_median()
            info = next((by_v[v] for v in f.verts if v in by_v), None)
            if info is None:
                continue
            tree = bvh.get(info[3])
            if tree is None:
                continue
            _h, nrm, _i, _d = tree.find_nearest(c)
            if nrm is not None and f.normal.length > 0.5 and f.normal.dot(nrm) < 0.1:
                for v in f.verts:
                    if v in by_v:
                        bad.add(v)
        if not bad:
            return
        for m, (o, lv, t, p) in list(by_v.items()):
            if t is None or (m not in bad and (lv is None or lv not in bad)):
                continue
            m.co = o.co.lerp(m.co, 0.6)
            if lv is not None:
                lv.co = o.co.lerp(m.co, t)


def add_support(bm, L, bvh, width, second=0.0):
    """A thin inset ring along the border of every patch: one support loop on each side of every hard edge.
    second > 0 adds a second ring that far from the edge: it takes over the poles, so the support loop itself is
    all 4-edge vertices (a clean highlight along the edge). Returns (support-loop verts, second-ring verts)."""
    Lk, Lc, Lt, Lf, Lp = L
    by = {}
    for f in bm.faces:
        by.setdefault(f[Lp], []).append(f)
    ring, ring2 = [], []
    links = []                  # (ring vertex, its border partner, support-loop vertex or None, t, patch)
    for p, fs in by.items():
        fs = [f for f in fs if f.is_valid]
        if not any(e[Lf] or e.is_boundary for f in fs for e in f.edges):
            continue
        tree = bvh.get(p)
        if second > width * 1.5:
            # one wide ring (it takes the poles), then a loop cut through its rails close to the edge: the support
            # loop follows the ring exactly and every vertex on it has 4 edges
            strip, moved, partner = _inset_patch(bm, fs, second, L, tree, True)
            for f in strip:
                f[Lp] = p
            rails, pct, railinfo = [], {}, {}
            t = width / second
            for m in moved:
                o = partner[m]
                e = next((x for x in m.link_edges if x.other_vert(m) is o), None)
                if e is not None and e not in pct:
                    rails.append(e)
                    pct[e] = t if e.verts[0] is o else 1.0 - t
                    railinfo[e] = (m, o)
            if rails:
                loop = []
                for e in rails:
                    a = e.verts[0]
                    m_, o_ = railinfo[e]
                    _ne, nv = bmesh.utils.edge_split(e, a, pct[e])
                    nv[Lk] = K_FREE
                    loop.append(nv)
                    links.append((m_, o_, nv, t, p))
                loopset = set(loop)
                for f in {f for v in loop for f in v.link_faces}:
                    if not f.is_valid:
                        continue
                    cut = [v for v in f.verts if v in loopset]
                    if len(cut) == 2:
                        l1 = next(l for l in f.loops if l.vert is cut[0])
                        if l1.link_loop_next.vert is not cut[1] and l1.link_loop_prev.vert is not cut[1]:
                            nf, _nl = bmesh.utils.face_split(f, cut[0], cut[1])
                            nf[Lp] = p
                for v in loop:
                    if tree is not None:
                        hit = tree.find_nearest(v.co)[0]
                        if hit is not None:
                            v.co = hit
                ring += loop
            ring2 += moved
        else:
            strip, moved, partner = _inset_patch(bm, fs, width, L, tree, True)
            for f in strip:
                f[Lp] = p
            ring += moved
            for m in moved:
                links.append((m, partner[m], None, 1.0, p))
    _untangle(bm, links, bvh)
    # hard edges = patch borders (+ the dangling ones, which inset left alone)
    for e in bm.edges:
        fs = e.link_faces
        if len(fs) != 2:
            e[Lf] = 1
        elif fs[0][Lp] != fs[1][Lp]:
            e[Lf] = 1
        elif e[Lf] and not all(v[Lk] != K_FREE for v in e.verts):
            e[Lf] = 0
    bm.normal_update()
    return ring, ring2


def dangling_lines(bm, L):
    """Hard edges inside one patch (a hard line that fades out): they get a crease instead of a ring."""
    Lk, Lc, Lt, Lf, Lp = L
    out = []
    for e in bm.edges:
        if e[Lf] and len(e.link_faces) == 2:
            f1, f2 = e.link_faces
            if f1[Lp] == f2[Lp]:
                out.append(e)
    return out


# ---------------------------------------------------------------------------
# Fit the subdivided surface onto the design
# ---------------------------------------------------------------------------

def limit_positions(me, levels=1):
    """Positions of the cage vertices on the Catmull-Clark limit surface (Blender's own Subdivision)."""
    tmp = bpy.data.objects.new("_qc_limit", me)
    bpy.context.scene.collection.objects.link(tmp)
    m = tmp.modifiers.new("s", 'SUBSURF')
    m.levels = levels
    m.use_limit_surface = True
    m.boundary_smooth = 'PRESERVE_CORNERS'
    dg = bpy.context.evaluated_depsgraph_get()
    ev = tmp.evaluated_get(dg)
    em = ev.to_mesh()
    n = len(me.vertices)
    out = [em.vertices[i].co.copy() for i in range(n)]
    ev.to_mesh_clear()
    bpy.data.objects.remove(tmp)
    return out


def fit_limit(bm, L, bvh, iterations=4, skip=(), damping=0.7):
    """Move the smooth vertices (along their normal) so the subdivided surface lands on the design: Subdivision
    shrinks convex areas and pushes concave ones out. Damped, clamped per step, stops when it no longer helps."""
    Lk, Lc, Lt, Lf, Lp = L
    skip = set(skip)
    last = None
    for _it in range(iterations):
        me = bpy.data.meshes.new("_qc_fit")
        bm.to_mesh(me)
        try:
            lim = limit_positions(me)
        finally:
            bpy.data.meshes.remove(me)
        bm.verts.ensure_lookup_table()
        bm.normal_update()
        moves = []
        err = 0.0
        for i, v in enumerate(bm.verts):
            if v in skip or v[Lk] != K_FREE or not v.link_faces:
                continue
            if any(e[Lf] for e in v.link_edges):
                continue
            p = v.link_faces[0][Lp]
            tree = bvh.get(p)
            if tree is None:
                continue
            hit = tree.find_nearest(lim[i])[0]
            if hit is None:
                continue
            d = hit - lim[i]
            dn = v.normal * d.dot(v.normal)          # only along the normal: the layout stays
            err += dn.length
            cap = 0.2 * min(e.calc_length() for e in v.link_edges)
            step = dn * damping
            if step.length > cap:
                step = step.normalized() * cap
            moves.append((v, step))
        if last is not None and err > last * 0.98:
            break
        last = err
        for v, step in moves:
            v.co += step


# ---------------------------------------------------------------------------
# Whole pipeline
# ---------------------------------------------------------------------------

def _source(context, src):
    from . import retopo
    scale_m, place_m = retopo._frames(src)
    bm = retopo._eval_bm(context, src, scale_m)
    return bm, scale_m, place_m


def prepare(bm):
    """Weld, drop degenerate bits, triangulate (keeps every hard edge)."""
    if not bm.verts:
        return 1.0
    lo = Vector([min(v.co[i] for v in bm.verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in bm.verts) for i in range(3)])
    size = max((hi - lo)) or 1.0
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=size * 1e-5)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=size * 1e-6)
    loose = [v for v in bm.verts if not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3], quad_method='BEAUTY',
                          ngon_method='BEAUTY')
    bm.normal_update()
    return size


def edge_length_for(area, target_faces, size):
    """Final quad edge length for a target face count (0 = auto: about 24 quads along the longest side)."""
    if target_faces and target_faces > 0:
        return math.sqrt(area / target_faces)
    return size / 24.0


def build_cage(src_bm, angle=math.radians(30.0), use_marks=True, target_faces=0, detail=0.5, support='SUPPORT',
               support_width=0.18, fit=True, relax=10, iterations=8, clean_loops=True):
    """Design bmesh (already in the working frame) -> (cage bmesh, layers, info). src_bm is changed (prepared)."""
    t0 = time.time()
    size = prepare(src_bm)
    area = sum(f.calc_area() for f in src_bm.faces)
    Lq = edge_length_for(area, target_faces, size)
    h = Lq * 2.0                     # triangles are twice the final quad edge (the split halves them)
    feat = hard_edges(src_bm, angle, use_marks)
    chains, vinfo = feature_lines(src_bm, feat)
    pid, npatch = patches(src_bm, feat)

    src_bm.verts.index_update()
    src_bm.edges.index_update()
    src_bm.faces.index_update()
    wfeat = {e.index for e in feat}
    winfo = {v.index: i for v, i in vinfo.items()}
    wpid = [0] * len(src_bm.faces)
    for f, p in pid.items():
        wpid[f.index] = p
    work = src_bm.copy()
    R = Remesher(work, wfeat, chains, winfo, wpid, npatch, h, detail)
    R.run(iterations)
    L = (R.L_kind, R.L_chain, R.L_t, R.L_feat, R.L_patch)
    pair_triangles(work, R.L_feat, R.L_kind)
    cage, L2 = cc_split(work, chains, L)
    work.free()
    quad_relax(cage, chains, L2, R.bvh, iterations=relax)
    tubes = grid_tubes(cage, L2, R.bvh, Lq)
    cl = cage.edges.layers.float.get("crease_edge") or cage.edges.layers.float.new("crease_edge")
    support_verts = []
    creased = []
    if support == 'SUPPORT':
        support_verts, ring2 = add_support(cage, L2, R.bvh, Lq * support_width,
                                           Lq * 0.5 if clean_loops else 0.0)
        support_verts = support_verts + ring2
        creased = dangling_lines(cage, L2)
    elif support == 'CREASE':
        creased = [e for e in cage.edges if e[L2[3]]]
    for e in creased:
        e[cl] = 1.0
    if fit:
        fit_limit(cage, L2, R.bvh, skip=support_verts)
    for f in cage.faces:
        f.smooth = True
    for e in cage.edges:
        e.smooth = not (support == 'CREASE' and e[L2[3]])
    cage.normal_update()
    info = {"edge": Lq, "hard_edges": len(feat), "lines": len(chains), "patches": npatch, "tubes": tubes,
            "seconds": time.time() - t0}
    return cage, L2, info


def stats(cage, src_bm, angle=math.radians(30.0), subd_levels=2, L=None):
    """Quality numbers: quads %, non-manifold, deviation (cage and cage+SubD vs design, % of size), hard-edge
    sharpness after SubD, poles on flat / curved / hard-edge areas."""
    from . import validate
    nf = len(cage.faces)
    quads = sum(1 for f in cage.faces if len(f.verts) == 4)
    h = validate.health(cage, time_box=1.0)
    lo = Vector([min(v.co[i] for v in src_bm.verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in src_bm.verts) for i in range(3)])
    size = max(hi - lo) or 1.0
    src_bvh = BVHTree.FromBMesh(src_bm)
    me = bpy.data.meshes.new("_qc_stats")
    cage.to_mesh(me)
    sub = subdivided_bm(me, subd_levels)
    bpy.data.meshes.remove(me)
    sub_bvh = BVHTree.FromBMesh(sub)
    cage_bvh = BVHTree.FromBMesh(cage)

    def hd(a_bm, b_bvh, stride_cap=6000):
        vs = list(a_bm.verts)
        st = max(1, len(vs) // stride_cap)
        m = 0.0
        for v in vs[::st]:
            d = b_bvh.find_nearest(v.co)[3]
            if d is not None:
                m = max(m, d)
        return m

    dev_cage = max(hd(cage, src_bvh), hd(src_bm, cage_bvh))
    dev_sub = max(hd(sub, src_bvh), hd(src_bm, sub_bvh))
    # hard edges after SubD: distance of the design's hard-edge points to the subdivided surface, and the normal
    # of the subdivided surface just beside the edge vs the design's face normal
    feat = hard_edges(src_bm, angle, True)
    dists, angs = [], []
    src_bm.normal_update()
    for e in feat:
        if len(e.link_faces) != 2:
            continue
        a, b = e.verts[0].co, e.verts[1].co
        ln = (b - a).length
        n = max(1, int(ln / (size * 0.01)))
        for k in range(n + 1):
            p = a.lerp(b, (k + 0.5) / (n + 1))
            d = sub_bvh.find_nearest(p)[3]
            if d is not None:
                dists.append(d)
            for f in e.link_faces:
                # step 4% of the size into the face, away from the edge
                inward = (f.calc_center_median() - p)
                inward -= (b - a).normalized() * inward.dot((b - a).normalized())
                if inward.length < 1e-9:
                    continue
                q = p + inward.normalized() * min(size * 0.04, inward.length * 0.9)
                hit, nrm, _i, _d = sub_bvh.find_nearest(q)
                if hit is not None:
                    angs.append(math.degrees(nrm.angle(f.normal, 0.0)))
    # poles: next to a hard edge (on the line or on its support loop; corners of the hard lines excepted, a
    # corner is where 3-poles belong), on flat panels, on curved areas
    flat = curved = on_hard = 0
    Lf = cage.edges.layers.int.get("qc_feat")
    cage.normal_update()
    fdeg = {}
    if Lf:
        for e in cage.edges:
            if e[Lf]:
                for v in e.verts:
                    fdeg.setdefault(v, []).append(e)
    corner = set()
    for v, es in fdeg.items():
        if len(es) != 2:
            corner.add(v)
        else:
            a, b = (e.other_vert(v).co - v.co for e in es)
            if a.length > 1e-12 and b.length > 1e-12 and a.angle(-b, 0.0) > CORNER_ANGLE:
                corner.add(v)
    near_corner = set(corner)
    for v in corner:
        for f in v.link_faces:
            near_corner.update(f.verts)
    for v in cage.verts:
        if v.is_boundary or not v.link_faces or len(v.link_edges) == 4:
            continue
        if v in fdeg or any(e2[Lf] for f in v.link_faces for e2 in f.edges) if Lf else False:
            if v not in near_corner:
                on_hard += 1
            continue
        if max(f.normal.angle(v.normal, 0.0) for f in v.link_faces) < math.radians(3.0):
            flat += 1
        else:
            curved += 1
    sub.free()
    dists.sort()
    angs.sort()
    return {
        "faces": nf, "quads_pct": quads / nf * 100.0 if nf else 0.0, "tris": sum(1 for f in cage.faces if len(f.verts) == 3),
        "ngons": sum(1 for f in cage.faces if len(f.verts) > 4),
        "non_manifold": h['non_manifold'], "borders": h['boundary'], "self_x": h['self_x'],
        "dev_cage_pct": dev_cage / size * 100.0, "dev_subd_pct": dev_sub / size * 100.0,
        "edge_dist_mean_pct": (sum(dists) / len(dists) / size * 100.0) if dists else 0.0,
        "edge_dist_max_pct": (dists[-1] / size * 100.0) if dists else 0.0,
        "edge_normal_mean_deg": (sum(angs) / len(angs)) if angs else 0.0,
        "edge_normal_p90_deg": angs[int(len(angs) * 0.9)] if angs else 0.0,
        "poles_flat": flat, "poles_curved": curved, "poles_hard": on_hard,
    }


def subdivided_bm(me, levels=2):
    tmp = bpy.data.objects.new("_qc_sub", me)
    bpy.context.scene.collection.objects.link(tmp)
    m = tmp.modifiers.new("s", 'SUBSURF')
    m.levels = levels
    m.boundary_smooth = 'PRESERVE_CORNERS'
    dg = bpy.context.evaluated_depsgraph_get()
    ev = tmp.evaluated_get(dg)
    em = ev.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(em)
    ev.to_mesh_clear()
    bpy.data.objects.remove(tmp)
    bm.normal_update()
    return bm


def quad_cage(context, src, **kw):
    """Build '<name> Cage' next to the design (hidden as reference). Returns (object, info) or (None, message)."""
    add_subd = kw.pop("add_subd", True)
    src_bm, scale_m, place_m = _source(context, src)
    if len(src_bm.faces) < 4:
        src_bm.free()
        return None, "The design has no faces"
    try:
        cage, L, info = build_cage(src_bm, **kw)
    except Exception as ex:          # never leave a half-made object behind
        src_bm.free()
        import traceback
        traceback.print_exc()
        return None, f"Quad Cage failed: {ex}"
    info.update(stats(cage, src_bm, kw.get("angle", math.radians(30.0))))
    src_bm.free()
    me = bpy.data.meshes.new(f"{src.name} Cage")
    for name in ("qc_kind", "qc_chain", "qc_t"):
        lay = cage.verts.layers.int.get(name) or cage.verts.layers.float.get(name)
        if lay is not None:
            (cage.verts.layers.int if name != "qc_t" else cage.verts.layers.float).remove(lay)
    lp = cage.faces.layers.int.get("qc_patch")
    if lp is not None:
        cage.faces.layers.int.remove(lp)
    lf = cage.edges.layers.int.get("qc_feat")
    if lf is not None:
        cage.edges.layers.int.remove(lf)
    cage.to_mesh(me)
    cage.free()
    obj = bpy.data.objects.new(f"{src.name} Cage", me)
    for coll in (src.users_collection or [context.collection]):
        coll.objects.link(obj)
        break
    obj.matrix_world = place_m
    if src.type == 'MESH' and src.data.materials:
        for m in src.data.materials:
            me.materials.append(m)
    if add_subd:
        m = obj.modifiers.new("Quad Cage SubD", 'SUBSURF')
        m.levels = 2
        m.render_levels = 2
        m.boundary_smooth = 'PRESERVE_CORNERS'
    obj[SRC_KEY] = src.name
    for k, v in info.items():
        if isinstance(v, (int, float)):
            obj[f"modpro_qcage_{k}"] = v
    for o in list(context.selected_objects):
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    src.hide_set(True)
    src.hide_render = True
    src["modpro_retopo_hidden"] = True
    return obj, info


def source_of(o):
    if o is None:
        return None
    n = o.get(SRC_KEY)
    return bpy.data.objects.get(n) if n else None


# ---------------------------------------------------------------------------
# Clean to Quads (in place, light)
# ---------------------------------------------------------------------------

def clean_to_quads(bm, angle=math.radians(30.0), planar=math.radians(1.0), all_quads=False):
    """Weld, dissolve flat leftovers (never across a hard edge), pair triangles into quads; all_quads splits every
    face once (centre + midpoints) so nothing but quads is left. Returns {'before': n-gons+tris, 'after': ...}."""
    def bad():
        return sum(1 for f in bm.faces if len(f.verts) != 4)
    before = bad()
    lo = Vector([min(v.co[i] for v in bm.verts) for i in range(3)]) if bm.verts else Vector()
    hi = Vector([max(v.co[i] for v in bm.verts) for i in range(3)]) if bm.verts else Vector((1, 1, 1))
    size = max(hi - lo) or 1.0
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=size * 1e-5)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=size * 1e-6)
    for e in bm.edges:
        if e.is_manifold and e.calc_face_angle(0.0) > angle:
            e.smooth = False
    bmesh.ops.dissolve_limit(bm, angle_limit=planar, use_dissolve_boundaries=False, verts=bm.verts[:],
                             edges=bm.edges[:], delimit={'SHARP'})
    ngons = [f for f in bm.faces if len(f.verts) > 4]
    if ngons:
        bmesh.ops.triangulate(bm, faces=ngons, quad_method='BEAUTY', ngon_method='BEAUTY')
    tris = [f for f in bm.faces if len(f.verts) == 3]
    if tris:
        bmesh.ops.join_triangles(bm, faces=tris, cmp_sharp=True, angle_face_threshold=math.radians(40.0),
                                 angle_shape_threshold=math.radians(60.0), topology_influence=1.0)
    if all_quads and bad():
        split_all_quads(bm)
    bm.normal_update()
    return {"before": before, "after": bad()}


def split_all_quads(bm):
    """In place: every face -> one quad per corner (centre + edge midpoints). Only quads are left."""
    mids = set()
    for e in list(bm.edges):
        if e.link_faces:
            _ne, nv = bmesh.utils.edge_split(e, e.verts[0], 0.5)
            mids.add(nv)
    for f in list(bm.faces):
        vs = [l.vert for l in f.loops]
        n = len(vs)
        if n < 6 or n % 2:
            continue
        start = 0 if vs[0] not in mids else 1
        c = bm.verts.new(f.calc_center_median())
        smooth, mat = f.smooth, f.material_index
        corners = [(vs[(i - 1) % n], vs[i], vs[(i + 1) % n]) for i in range(start, n + start, 2)]
        bm.faces.remove(f)
        for m0, v, m1 in corners:
            try:
                nf = bm.faces.new((v, m1, c, m0))
                nf.smooth = smooth
                nf.material_index = mat
            except ValueError:
                pass


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

SUPPORT_ITEMS = [
    ('SUPPORT', "Support Loops", "A holding loop on each side of every hard edge: works everywhere (game engines, "
                                 "USD, Alembic, any renderer)"),
    ('CREASE', "Creases", "Hard edges get full crease: fewer faces, needs a renderer that reads creases"),
    ('NONE', "None", "Pure cage: the hard edges will round off under Subdivision"),
]


class MODPRO_OT_quad_cage(bpy.types.Operator):
    """Boolean result to an all-quad cage that subdivides cleanly and keeps its hard edges (support loops or creases).
The design stays as a hidden reference: run it again on the cage to redo it with other settings"""
    bl_idname = "modpro.quad_cage"
    bl_label = "Quad Cage"
    bl_options = {'REGISTER', 'UNDO'}

    target_faces: IntProperty(name="Density (faces)", default=0, min=0, soft_max=20000,
                              description="About how many quads before the holding loops (0 = auto: ~24 along the "
                                          "longest side)")
    detail: FloatProperty(name="Detail on Curvature", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                          description="Smaller quads where the surface curves (holes, rounded sides)")
    angle: FloatProperty(name="Hard Edge Angle", default=math.radians(30.0), min=math.radians(1.0),
                         max=math.radians(120.0), subtype='ANGLE',
                         description="Edges sharper than this stay hard (plus edges marked sharp, bevel weight or "
                                     "crease)")
    use_marks: BoolProperty(name="Use Sharp / Bevel / Crease Marks", default=True)
    support: EnumProperty(name="Hard Edges", items=SUPPORT_ITEMS, default='SUPPORT')
    support_width: FloatProperty(name="Edge Tightness", default=0.18, min=0.03, max=0.45, subtype='FACTOR',
                                 description="How far the holding loop sits from the hard edge (share of a quad): "
                                             "smaller = crisper edge")
    fit: BoolProperty(name="Fit Subdivided Shape", default=True,
                      description="Move the smooth vertices so the subdivided surface lands on the design")
    relax: IntProperty(name="Relax", default=10, min=0, max=40)
    add_subd: BoolProperty(name="Add Subdivision (2)", default=True)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        col = lay.column()
        col.prop(self, "target_faces")
        col.prop(self, "detail")
        col.separator()
        col.prop(self, "angle")
        col.prop(self, "use_marks")
        col.prop(self, "support")
        sub = col.column()
        sub.active = self.support == 'SUPPORT'
        sub.prop(self, "support_width")
        col.separator()
        col.prop(self, "fit")
        col.prop(self, "relax")
        col.prop(self, "add_subd")

    def execute(self, context):
        o = context.active_object
        src = source_of(o)
        redo = src is not None
        if redo:
            src.hide_set(False)
            data = o.data
            bpy.data.objects.remove(o)
            if data.users == 0:
                bpy.data.meshes.remove(data)
        else:
            src = o
        obj, info = quad_cage(context, src, angle=self.angle, use_marks=self.use_marks,
                              target_faces=self.target_faces, detail=self.detail, support=self.support,
                              support_width=self.support_width, fit=self.fit, relax=self.relax,
                              add_subd=self.add_subd)
        if obj is None:
            if redo:
                src.hide_set(True)
            self.report({'WARNING'}, info)
            return {'CANCELLED'}
        self.report({'INFO'}, f"Quad Cage: {info['faces']} faces, {info['quads_pct']:.0f}% quads, "
                              f"{info['seconds']:.1f} s. The design is hidden (Cage → Design brings it back)")
        return {'FINISHED'}


class MODPRO_OT_quad_cage_back(bpy.types.Operator):
    """Delete the cage and show the design again"""
    bl_idname = "modpro.quad_cage_back"
    bl_label = "Back to Design"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return source_of(context.active_object) is not None and context.mode == 'OBJECT'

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


class MODPRO_OT_clean_to_quads(bpy.types.Operator):
    """Light clean-up of the mesh itself: weld, dissolve flat leftovers (hard edges kept), pair triangles into quads.
All Quads splits every face once so only quads are left"""
    bl_idname = "modpro.clean_to_quads"
    bl_label = "Clean to Quads"
    bl_options = {'REGISTER', 'UNDO'}

    angle: FloatProperty(name="Hard Edge Angle", default=math.radians(30.0), min=math.radians(1.0),
                         max=math.radians(120.0), subtype='ANGLE')
    planar: FloatProperty(name="Flat Within", default=math.radians(1.0), min=0.0, max=math.radians(15.0),
                          subtype='ANGLE', description="Faces this close to flat are merged before pairing")
    all_quads: BoolProperty(name="All Quads", default=False,
                            description="Split every face once (4x the faces) so no triangle or n-gon is left")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        o = context.active_object
        if context.mode == 'EDIT_MESH':
            bm = bmesh.from_edit_mesh(o.data)
            r = clean_to_quads(bm, self.angle, self.planar, self.all_quads)
            bmesh.update_edit_mesh(o.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(o.data)
            r = clean_to_quads(bm, self.angle, self.planar, self.all_quads)
            bm.to_mesh(o.data)
            bm.free()
            o.data.update()
        self.report({'INFO'}, f"Triangles + n-gons: {r['before']} -> {r['after']}")
        return {'FINISHED'}


classes = (MODPRO_OT_quad_cage, MODPRO_OT_quad_cage_back, MODPRO_OT_clean_to_quads)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
