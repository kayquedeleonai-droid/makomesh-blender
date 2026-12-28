# Mako Mesh — Quad Cage: a boolean result to an all-quad cage that subdivides cleanly
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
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
FIELD_LOG = []                          # (patch, faces, True | why not) of the last field layout
FIELD_DEBUG = None                      # set to {} to keep per-patch field data (tests / renders)
COONS_DEBUG = False
SKIP_NOTCHED_TUBES = True
ORIENT_ITERS = 60                       # non-linear smoothing sweeps of the cross field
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
        self.equalize_open = False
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

    def _chain_edges(self, k):
        out = []
        for e in self.bm.edges:
            if not e[self.L_feat]:
                continue
            a, b = e.verts
            ka, kb = a[self.L_kind], b[self.L_kind]
            if ka == K_LINE and kb == K_LINE:
                if a[self.L_chain] == k and b[self.L_chain] == k:
                    out.append(e)
            elif ka == K_LINE or kb == K_LINE:
                v = a if ka == K_LINE else b
                if v[self.L_chain] == k:
                    out.append(e)
            elif ka == K_CORNER and kb == K_CORNER:
                if corner_line(self.chains, a.co, b.co)[0] == k:
                    out.append(e)
        return out

    def equalize_lines(self):
        """Open hard lines (corner to corner) get round(length / size) evenly spaced edges too: the field layout of
        the patches on both sides then meets them one quad per edge."""
        for k, ch in enumerate(self.chains):
            if ch.closed:
                continue
            target = max(1, int(round(ch.length / max(ch.size, 1e-9))))
            for _guard in range(64):
                es = self._chain_edges(k)
                n = len(es)
                if n == target or not es:
                    break
                if n < target:
                    e = max(es, key=lambda x: x.calc_length())
                    if self.split_edge(e) is None:
                        break
                else:
                    done = False
                    for e in sorted(es, key=lambda x: x.calc_length()):
                        self._counts = None
                        res = self._collapse_plan(e, {}, relaxed=True)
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
            vs = sorted({v for e in self._chain_edges(k) for v in e.verts if v[self.L_kind] == K_LINE},
                        key=lambda v: v[self.L_t])
            m = len(vs)
            for i, v in enumerate(vs):
                v[self.L_t] = ch.length * (i + 1) / (m + 1)
                v.co = ch.eval(v[self.L_t])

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

    def _collapse_plan(self, e, sz, relaxed=False):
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
        lim = min(sz.get(a, self.h), sz.get(b, self.h)) * (4.0 / 3.0 if not relaxed else 3.0)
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
        if self.equalize_open:
            self.equalize_lines()
        self.flip()
        self.fix_line_fans()
        self.relax(0.3)
        self.relax(0.3)
        self.bm.normal_update()


# ---------------------------------------------------------------------------
# Field-aligned layout of every patch (fieldquads): loops follow the hard edges and the curvature
# ---------------------------------------------------------------------------

def _patch_border_loops(fs):
    """Border loops of a set of faces as vertex lists, in the faces' winding (half-edges without a twin)."""
    fset = set(fs)
    nxt = {}
    for f in fs:
        for l in f.loops:
            e = l.edge
            if sum(1 for g in e.link_faces if g in fset) == 1:
                if l.vert in nxt:
                    return None
                nxt[l.vert] = l.link_loop_next.vert
    loops, seen = [], set()
    for v0 in list(nxt):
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


def field_layout(R, H, levels=1, curv=0.5, min_interior=6, log=None):
    """Re-lay every patch of the remeshed triangles as field-aligned quads (see fieldquads). The patch borders (the
    hard-edge sampling shared with the neighbour patches) are kept, so a patch that fails just keeps its triangles.
    Returns the number of patches re-laid."""
    import numpy as np
    from . import fieldquads as FQ
    bm = R.bm
    Lk, Lc, Lt, Lf, Lp = R.L_kind, R.L_chain, R.L_t, R.L_feat, R.L_patch
    by = {}
    for f in bm.faces:
        by.setdefault(f[Lp], []).append(f)
    done = 0
    for p, fs in sorted(by.items()):
        try:
            ok = _field_patch(bm, R, p, fs, H, levels, curv, min_interior, np, FQ)
        except Exception as ex:          # a patch that can't be laid out keeps its triangles
            import traceback
            ok = f"error {ex!r} " + traceback.format_exc()[-300:]
        if log is not None:
            log.append((p, len(fs), ok))
        done += 1 if ok is True else 0
    bm.normal_update()
    return done


def _field_patch(bm, R, p, fs, H, levels, curv, min_interior, np, FQ):
    Lk, Lc, Lt, Lf, Lp = R.L_kind, R.L_chain, R.L_t, R.L_feat, R.L_patch
    if any(len(f.verts) != 3 for f in fs):
        return "L3: if any(len(f.verts) != 3 for f in fs):"
    loops = _patch_border_loops(fs)
    if loops is None:
        return "L6: if loops is None:"
    border = {v for lp in loops for v in lp}
    bm.verts.index_update()
    verts = sorted({v for f in fs for v in f.verts}, key=lambda v: v.index)
    interior = [v for v in verts if v not in border]
    tree = R.bvh.get(p)
    if tree is None:
        return "no surface"
    if _coons_patch(bm, R, p, fs, loops, verts, interior, border, tree, np, FQ):
        return True
    if SKIP_NOTCHED_TUBES and getattr(tree, "curved", False) and len(loops) == 2 and \
            any(v[Lk] == K_CORNER for lp in loops for v in lp):
        lmax = max(sum((lp[i].co - lp[i - 1].co).length for i in range(len(lp))) for lp in loops)
        if sum(f.calc_area() for f in fs) < lmax * 6 * H:
            return "notched tube (hole wall cut by another hole): the isotropic layout holds its edges better"
    if len(interior) < min_interior:
        return "L11: if len(interior) < min_interior:"
    tree = R.bvh.get(p)
    if tree is None:
        return "L14: if tree is None:"
    # patch area must hold a few lattice cells
    area = sum(f.calc_area() for f in fs)
    if area < 6 * H * H:
        return "L18: if area < 6 * H * H:"
    loc = {v: i for i, v in enumerate(verts)}
    V = np.array([v.co[:] for v in verts], dtype=np.float64)
    F = np.array([[loc[v] for v in f.verts] for f in fs], dtype=np.int64)
    is_b = np.zeros(len(V), bool)
    for v in border:
        is_b[loc[v]] = True
    is_corner = np.zeros(len(V), bool)
    free_b = np.zeros(len(V), bool)        # border of a small round hole: the layout runs past it
    for lp in loops:
        ln = sum((lp[i].co - lp[i - 1].co).length for i in range(len(lp)))
        if ln < 12.0 * H and not any(v[Lk] == K_CORNER for v in lp):
            for v in lp:
                free_b[loc[v]] = True
    # corners of the border: hard-line corners, or where the border turns
    for lp in loops:
        if free_b[loc[lp[0]]]:
            continue
        n = len(lp)
        for i, v in enumerate(lp):
            a, b = lp[i - 1].co, lp[(i + 1) % n].co
            d1, d2 = v.co - a, b - v.co
            if v[Lk] == K_CORNER or d1.length < 1e-12 or d2.length < 1e-12 or d1.angle(d2, 0.0) > CORNER_ANGLE:
                is_corner[loc[v]] = True
    feat_pair = {}
    for f in fs:
        for e in f.edges:
            a, b = loc[e.verts[0]], loc[e.verts[1]]
            feat_pair[(min(a, b), max(a, b))] = e
    vlist = list(verts)

    def mid0(i, j):
        e = feat_pair.get((i, j))
        a, b = vlist[i], vlist[j]
        if e is not None and is_b[i] and is_b[j] and (e[Lf] or e.is_boundary):
            ch, t = R._line_mid(a, b)
            if ch is not None:
                return np.array(R.chains[ch].eval(t)[:])
            return (V[i] + V[j]) * 0.5
        hit = tree.find_nearest(Vector(((V[i] + V[j]) * 0.5).tolist()))[0]
        return np.array(hit[:]) if hit is not None else (V[i] + V[j]) * 0.5

    # fine mesh: 1-to-4 splits; border midpoints stay on the hard lines
    Vf, Ff = V, F
    bf = is_b.copy()
    cf = is_corner.copy()
    ff = free_b.copy()
    for lev in range(levels):
        Eo = FQ.topology(Ff)
        cnt = {}
        for t in Ff.tolist():
            for k in range(3):
                a, b = t[k], t[(k + 1) % 3]
                key = (min(a, b), max(a, b))
                cnt[key] = cnt.get(key, 0) + 1
        bedge = {k for k, c in cnt.items() if c == 1}
        if lev == 0:
            fn = mid0
        else:
            Vprev = Vf

            def fn(i, j, Vprev=Vprev, bedge=bedge):
                m = (Vprev[i] + Vprev[j]) * 0.5
                if (min(i, j), max(i, j)) in bedge:
                    return m
                hit = tree.find_nearest(Vector(m.tolist()))[0]
                return np.array(hit[:]) if hit is not None else m
        Vn, Fn, Ee, n0 = FQ.subdivide(Vf, Ff, fn)
        nb = np.zeros(len(Vn), bool)
        nb[:n0] = bf
        nb[n0:] = [(int(a), int(b)) in bedge for a, b in Ee.tolist()]
        nc = np.zeros(len(Vn), bool)
        nc[:n0] = cf
        nfr = np.zeros(len(Vn), bool)
        nfr[:n0] = ff
        nfr[n0:] = [bool(ff[int(a)] and ff[int(b)]) for a, b in Ee.tolist()]
        Vf, Ff, bf, cf, ff = Vn, Fn, nb, nc, nfr
    # lattice spacing: the patch's own border spacing (the lines are evenly split), so the rows meet it 1:1
    il = sorted(e.calc_length() for f in fs for e in f.edges if not e[Lf])
    if il:
        H = min(H, max(0.5 * H, il[len(il) // 2]))      # the remesher made curved patches finer
    bl = [(lp[i].co - lp[i - 1].co).length for lp in loops if not free_b[loc[lp[0]]] for i in range(len(lp))]
    if bl:
        bl.sort()
        Hb = bl[len(bl) // 2]
        if 0.75 * H < Hb < 1.33 * H:
            H = Hb
    E = FQ.topology(Ff)
    N = FQ.vertex_normals(Vf, Ff)
    # border tangents (along the border loops of the fine mesh)
    cnt = {}
    for t in Ff.tolist():
        for k in range(3):
            a, b = t[k], t[(k + 1) % 3]
            cnt[(a, b)] = cnt.get((a, b), 0) + 1
    bn = {}
    for (a, b) in cnt:
        if (b, a) not in cnt:
            bn.setdefault(a, []).append(b)
            bn.setdefault(b, []).append(a)
    tang = np.full((len(Vf), 3), np.nan)
    for i, nbs in bn.items():
        if len(nbs) != 2 or cf[i] or ff[i]:
            continue
        d = Vf[nbs[0]] - Vf[nbs[1]]
        d = d - N[i] * np.dot(d, N[i])
        ln = np.linalg.norm(d)
        if ln > 1e-12:
            tang[i] = d / ln
    Q, _e1, _e2 = FQ.cross_field(Vf, N, E, tang, curv=curv, H=H)
    Q = FQ.smooth_orientations(Vf, N, Q, E, fixed=~np.isnan(tang[:, 0]), iters=ORIENT_ITERS)
    adj = FQ.adjacency(E, len(Vf))
    O, T = FQ.position_field(Vf, N, Q, E, H, line_dir=tang, adj=adj)
    P, NN, QQ, _faces, vc, cadj = FQ.extract(Vf, N, Q, T, O, E, H, exclude=bf)
    # sites: the patch's border vertices (shared with the next patch) + the lattice clusters inside
    bverts = [v for lp in loops for v in lp]
    nb_ = len(bverts)
    from mathutils.kdtree import KDTree as _KD
    bpos = Vf[bf]
    kdb = _KD(max(1, len(bpos)))
    for i, co in enumerate(bpos.tolist()):
        kdb.insert(co, i)
    kdb.balance()
    near = set()
    for c in {int(c) for c in vc.tolist() if c >= 0}:
        _co, _i, d = kdb.find(P[c].tolist())
        if d is not None and d < 0.5 * H:
            near.add(c)
    vc = np.array([-1 if c in near else c for c in vc.tolist()])
    used_c = sorted({int(c) for c in vc.tolist() if c >= 0})
    cmap = {c: nb_ + k for k, c in enumerate(used_c)}
    S = np.zeros((nb_ + len(used_c), 3))
    SN = np.zeros_like(S)
    for k, v in enumerate(bverts):
        S[k] = v.co[:]
    for c, k in cmap.items():
        hit, nrm, _i, _d = tree.find_nearest(Vector(P[c].tolist()))
        S[k] = hit[:] if hit is not None else P[c]
        SN[k] = nrm[:] if nrm is not None else NN[c]
    lab = np.array([cmap.get(int(c), -1) if c >= 0 else -1 for c in vc.tolist()])
    # fine border vertices: the nearest border vertex along the border
    bidx = {loc[v]: k for k, v in enumerate(bverts)}          # T_H local index -> site (fine index == T_H index)
    fb = {}
    for (a_, b_) in cnt:
        if (b_, a_) not in cnt:
            fb[a_] = b_
    seen_b = set()
    for s0 in list(fb):
        if s0 in seen_b:
            continue
        loop, v = [], s0
        while v not in seen_b and v in fb:
            seen_b.add(v)
            loop.append(v)
            v = fb[v]
        marks = [i for i, x in enumerate(loop) if x in bidx]
        if not marks:
            return "border without vertices"
        m = len(loop)
        for t, i in enumerate(marks):
            j = marks[(t + 1) % len(marks)]
            span = (j - i) % m or m
            for d in range(span):
                x = loop[(i + d) % m]
                lab[x] = bidx[loop[i]] if d <= span // 2 else bidx[loop[j]]
    lab[bf & (lab < 0)] = -1
    for i in np.nonzero(~bf)[0].tolist():
        if lab[i] >= 0 and lab[i] < nb_:
            lab[i] = -1
    lab = FQ.grow_labels(Vf, Ff, lab, adj)
    for k, v in enumerate(bverts):
        SN[k] = tree.find_nearest(v.co)[1][:] if tree.find_nearest(v.co)[1] is not None else (0, 0, 1)
    tris = FQ.voronoi_dual(Ff, lab)
    tris = FQ.manifold_faces(tris, S, SN)
    border_he = set()
    for lp in loops:
        for i in range(len(lp)):
            border_he.add((bidx[loc[lp[i]]], bidx[loc[lp[(i + 1) % len(lp)]]]))
    tris = FQ.repair_flips(tris, S, SN, border_he)
    tris = [t for t in tris if FQ.face_ok(t, S, SN, 0.3)]
    faces_ = [list(t) for t in tris]
    for _round in range(5):
        hf = FQ.fill_holes(faces_, border_he, S, SN)
        if hf is None:
            return "tangled hole"
        polys, fans = hf
        add_p, add_n = [], []
        nS = len(S)
        for loop in fans:
            c = S[loop].mean(0)
            hit, nrm, _i, _d = tree.find_nearest(Vector(c.tolist()))
            add_p.append(hit[:] if hit is not None else c)
            add_n.append(nrm[:] if nrm is not None else SN[loop].mean(0))
            for i in range(len(loop)):
                faces_.append([nS, loop[i], loop[(i + 1) % len(loop)]])
            nS += 1
        if add_p:
            S = np.concatenate([S, np.array(add_p)])
            SN = np.concatenate([SN, np.array(add_n)])
        faces_ += [list(pl) for pl in polys]
        tri_ = FQ.repair_flips([f for f in faces_ if len(f) == 3], S, SN, border_he)
        faces_ = tri_ + [f for f in faces_ if len(f) != 3]
        bad = [f for f in faces_ if not FQ.face_ok(f, S, SN)]
        if not bad:
            break
        # take the folded spot out with its neighbours and fill it again (one fan)
        badv = {x for f in bad for x in f}
        faces_ = [f for f in faces_ if not badv.intersection(f)]
    allf_i = FQ.pair_faces(faces_, S, SN)
    if FIELD_DEBUG is not None:
        FIELD_DEBUG[p] = dict(V=Vf, F=Ff, Q=Q, O=O, P=S, faces=[f for f in allf_i if len(f) == 4],
                              raw=[f for f in allf_i if len(f) != 4], rl=None, bf=bf,
                              loops=[[v.co[:] for v in lp] for lp in loops], adj=[set() for _ in range(len(S))])

    if FIELD_DEBUG is not None:
        FIELD_DEBUG[p] = dict(V=Vf, F=Ff, Q=Q, O=O, P=S, faces=[f for f in allf_i if len(f) == 4],
                              raw=[f for f in allf_i if len(f) != 4], rl=None, bf=bf,
                              bad=[f for f in allf_i if not FQ.face_ok(f, S, SN)],
                              loops=[[v.co[:] for v in lp] for lp in loops], adj=[set() for _ in range(len(S))])

    def tag(i):
        return bverts[i] if i < nb_ else ('c', i)
    allf = [[tag(i) for i in f] for f in allf_i]
    P = S

    def pos(x):
        return Vector(P[x[1]].tolist()) if isinstance(x, tuple) else x.co
    he = set()
    for f in allf:
        key = [x if isinstance(x, tuple) else ('v', loc[x]) for x in f]
        if len(set(key)) != len(key):
            return "repeated vertex"
        for i in range(len(key)):
            h = (key[i], key[(i + 1) % len(key)])
            if h in he:
                return "edge used twice"
            he.add(h)
        pts = [pos(x) for x in f]
        c = sum(pts, Vector()) / len(pts)
        nrm = Vector()
        for i in range(len(pts)):
            nrm += pts[i].cross(pts[(i + 1) % len(pts)])
        if nrm.length < 1e-14:
            return "degenerate face"
        hit, sn, _i, _d = tree.find_nearest(c)
        if sn is None or nrm.normalized().dot(sn) < 0.2:
            return "face against the surface"
    for lp in loops:
        for i in range(len(lp)):
            if (('v', loc[lp[i]]), ('v', loc[lp[(i + 1) % len(lp)]])) not in he:
                return "border edge missing"
    for (a_, b_) in he:
        if (b_, a_) not in he and not (a_[0] == 'v' and b_[0] == 'v'):
            return "open edge inside"
    vset = {x for h in he for x in h}
    eset = {frozenset(h) for h in he}
    chi_new = len(vset) - len(eset) + len(allf)
    pe = {e for f in fs for e in f.edges}
    chi_old = len(verts) - len(pe) + len(fs)
    if chi_new != chi_old:
        return f"topology {chi_new} != {chi_old}"
    _commit_patch(bm, R, p, fs, interior, border, allf, P)
    return True


def _commit_patch(bm, R, p, fs, interior, border, allf, P):
    """Replace the patch's triangles by allf (vertex lists: existing border BMVerts or ('c', i) = new vertex at
    P[i])."""
    Lk, Lf, Lp = R.L_kind, R.L_feat, R.L_patch
    cv = {}
    for f in allf:
        for x in f:
            if isinstance(x, tuple) and x[1] not in cv:
                nv = bm.verts.new(P[x[1]].tolist())
                nv[Lk] = K_FREE
                cv[x[1]] = nv
    bmesh.ops.delete(bm, geom=list(fs), context='FACES_ONLY')
    for v in interior:
        if v.is_valid and not v.link_faces:
            bm.verts.remove(v)
    for f in allf:
        vs = [cv[x[1]] if isinstance(x, tuple) else x for x in f]
        try:
            nf = bm.faces.new(vs)
        except ValueError:
            continue
        nf[Lp] = p
        nf.smooth = True
    loose = [e for e in bm.edges if not e.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='EDGES')


def _coons_patch(bm, R, p, fs, loops, verts, interior, border, tree, np, FQ):
    """A four-sided patch whose opposite sides have the same number of edges becomes a plain grid (transfinite
    interpolation, put on the surface): no pole at all."""
    if len(loops) != 1:
        return False
    lp = loops[0]
    n = len(lp)
    Lk = R.L_kind
    cs = []
    for i, v in enumerate(lp):
        a, b = lp[i - 1].co, lp[(i + 1) % n].co
        d1, d2 = v.co - a, b - v.co
        if v[Lk] == K_CORNER or d1.length < 1e-12 or d2.length < 1e-12 or d1.angle(d2, 0.0) > CORNER_ANGLE:
            cs.append(i)
    if len(cs) != 4:
        if COONS_DEBUG: print("coons corners", len(cs))
        return False
    sides = []
    for k in range(4):
        i0, i1 = cs[k], cs[(k + 1) % 4]
        m = (i1 - i0) % n
        sides.append([lp[(i0 + t) % n] for t in range(m + 1)])
    n0, n1 = len(sides[0]) - 1, len(sides[1]) - 1
    if n0 != len(sides[2]) - 1 or n1 != len(sides[3]) - 1 or n0 < 1 or n1 < 1:
        if COONS_DEBUG: print("coons sides", [len(x) - 1 for x in sides])
        return False
    G = [[None] * (n1 + 1) for _ in range(n0 + 1)]
    for i in range(n0 + 1):
        G[i][0] = sides[0][i]
        G[i][n1] = sides[2][n0 - i]
    for j in range(n1 + 1):
        G[n0][j] = sides[1][j]
        G[0][j] = sides[3][n1 - j]

    def arc(side):
        acc = [0.0]
        for a, b in zip(side, side[1:]):
            acc.append(acc[-1] + (b.co - a.co).length)
        tot = acc[-1] or 1.0
        return [x / tot for x in acc]
    u0, u2 = arc([G[i][0] for i in range(n0 + 1)]), arc([G[i][n1] for i in range(n0 + 1)])
    v3, v1 = arc([G[0][j] for j in range(n1 + 1)]), arc([G[n0][j] for j in range(n1 + 1)])
    P = []
    idx = {}
    c00, cn0, c0n, cnn = G[0][0].co, G[n0][0].co, G[0][n1].co, G[n0][n1].co
    for i in range(1, n0):
        for j in range(1, n1):
            v = (1 - i / n0) * v3[j] + (i / n0) * v1[j]
            u = (1 - j / n1) * u0[i] + (j / n1) * u2[i]
            pt = ((1 - v) * G[i][0].co + v * G[i][n1].co + (1 - u) * G[0][j].co + u * G[n0][j].co -
                  ((1 - u) * (1 - v) * c00 + u * (1 - v) * cn0 + (1 - u) * v * c0n + u * v * cnn))
            hit = tree.find_nearest(pt)[0]
            idx[(i, j)] = len(P)
            P.append((hit if hit is not None else pt)[:])
    P = np.array(P) if P else np.zeros((0, 3))

    def node(i, j):
        if 0 < i < n0 and 0 < j < n1:
            return ('c', idx[(i, j)])
        return G[i][j]

    def co(x):
        return Vector(P[x[1]].tolist()) if isinstance(x, tuple) else x.co
    allf = []
    for i in range(n0):
        for j in range(n1):
            f = [node(i, j), node(i + 1, j), node(i + 1, j + 1), node(i, j + 1)]
            pts = [co(x) for x in f]
            nrm = (pts[2] - pts[0]).cross(pts[3] - pts[1])
            hit, sn, _i, _d = tree.find_nearest(sum(pts, Vector()) / 4)
            if nrm.length < 1e-14 or sn is None or nrm.normalized().dot(sn) < 0.3:
                return False
            allf.append(f)
    _commit_patch(bm, R, p, fs, interior, border, allf, P)
    return True


# ---------------------------------------------------------------------------
# Triangles -> all quads
# ---------------------------------------------------------------------------

def _join_triangles(bm, tris, face_angle, shape_angle):
    """bmesh join_triangles; topology_influence only exists from Blender 4.4."""
    try:
        bmesh.ops.join_triangles(bm, faces=tris, cmp_sharp=True, angle_face_threshold=face_angle,
                                 angle_shape_threshold=shape_angle, topology_influence=1.0)
    except TypeError:
        bmesh.ops.join_triangles(bm, faces=tris, cmp_sharp=True, angle_face_threshold=face_angle,
                                 angle_shape_threshold=shape_angle)


def pair_triangles(bm, L_feat, L_kind=None):
    for e in bm.edges:
        e.smooth = not e[L_feat]
    tris = [f for f in bm.faces if len(f.verts) == 3]
    _join_triangles(bm, tris, math.radians(25.0), math.radians(70.0))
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


def _dissolve_doublets(bm, Lk):
    """A free vertex shared by only two faces (a doublet) is dissolved: the two faces become one."""
    for _r in range(4):
        dbl = [v for v in bm.verts if v[Lk] == K_FREE and len(v.link_edges) == 2 and len(v.link_faces) == 2]
        if not dbl:
            break
        bmesh.ops.dissolve_verts(bm, verts=dbl)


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

# Finishing modifiers: they round / shade the design but are not the design. Quad Cage reads the design without
# them and turns their marks (sharp, bevel weight, crease, the bevel's own angle) into hard edges, so the cage gets
# clean holding loops instead of remeshing (or keeping) thousands of tiny bevel faces.
FINISH_TYPES = {'BEVEL', 'WEIGHTED_NORMAL', 'SUBSURF', 'MULTIRES', 'TRIANGULATE', 'SMOOTH', 'CORRECTIVE_SMOOTH',
                'LAPLACIANSMOOTH', 'DECIMATE', 'EDGE_SPLIT'}
FINISH_NAMES = {"Sharpen Bevel", "Sharpen Weld", "Sharpen Smooth", "Sharpen Normals", "MP Shade Restore"}


def finishing_mods(src):
    """Modifiers Quad Cage leaves out: bevels and what follows them for shading (Weld right after a bevel, Smooth by
    Angle node groups, Weighted Normal), subdivision, triangulate, smoothing. Booleans, mirror, array, solidify...
    stay: they are the design."""
    out = []
    prev_bevel = False
    for m in getattr(src, "modifiers", ()):
        g = getattr(m, "node_group", None) if m.type == 'NODES' else None
        fin = (m.type in FINISH_TYPES or m.name in FINISH_NAMES or
               (m.type == 'WELD' and prev_bevel) or
               (g is not None and (g.get("mako_auto_smooth") or g.name.startswith("Smooth by Angle"))))
        if fin:
            out.append(m)
        prev_bevel = m.type == 'BEVEL' or (prev_bevel and fin)
    return out


def _source(context, src, design_only=True):
    """(working bmesh, scale matrix, place matrix, info). design_only: evaluated without the finishing modifiers;
    info['skipped'] names them, info['angle'] is the smallest angle limit of a skipped angle-limited bevel."""
    from . import retopo
    scale_m, place_m = retopo._frames(src)
    skipped, ang = [], None
    if design_only and src.type == 'MESH':
        for m in finishing_mods(src):
            if not m.show_viewport:
                continue
            if m.type == 'BEVEL' and m.limit_method == 'ANGLE':
                ang = m.angle_limit if ang is None else min(ang, m.angle_limit)
            skipped.append(m)
    try:
        for m in skipped:
            m.show_viewport = False
        bm = retopo._eval_bm(context, src, scale_m)
    finally:
        for m in skipped:
            m.show_viewport = True
    return bm, scale_m, place_m, {"skipped": [m.name for m in skipped], "angle": ang}


def unbevel(bm, Lq, max_turn=math.radians(135.0)):
    """Collapse applied bevel bands (a Sharpen Step, an applied Bevel modifier) back to sharp edges, in place.

    A band is a run of thin faces (narrower than a fifth of the cage's quad edge) joined along their long sides, with
    real faces on both sides that turn 20..135 degrees from each other. Its short "rung" edges (and the tiny corner
    patches where bands meet) are merged into one vertex each, placed where the flanking face planes meet (the sharp
    corner the bevel rounded off), so the volume stays and the cage gets a clean hard edge instead of a strip of
    sliver faces. Thin ribs (parallel flanks) and hole walls are left alone. Returns the number of merged groups."""
    if not bm.faces or Lq <= 0:
        return 0
    bm.normal_update()
    tw = Lq * 0.2
    info = {}
    for f in bm.faces:
        ls = [e.calc_length() for e in f.edges]
        le = max(ls)
        if le < 1e-12:
            continue
        w = f.calc_area() / le
        if w < tw and le > 2.5 * w:
            info[f] = (w, le)
    if not info:
        return 0

    def long_edge(e, f):
        w, le = info[f]
        return e.calc_length() > max(2.0 * w, 0.5 * le)
    # components of thin faces joined along their long sides
    comp = {}
    bands = []
    for f0 in info:
        if f0 in comp:
            continue
        stack, cur = [f0], []
        comp[f0] = len(bands)
        while stack:
            f = stack.pop()
            cur.append(f)
            for e in f.edges:
                if not long_edge(e, f):
                    continue
                for g in e.link_faces:
                    if g is not f and g in info and g not in comp and long_edge(e, g):
                        comp[g] = len(bands)
                        stack.append(g)
        bands.append(cur)
    doomed = set()
    for faces in bands:
        width = sum(info[f][0] for f in faces)
        if width > tw * 1.5 or len(faces) > 12:
            continue
        flanks = []
        fs = set(faces)
        for f in faces:
            for e in f.edges:
                if long_edge(e, f):
                    flanks += [g for g in e.link_faces if g not in fs and g not in info]
        if len(flanks) < 2:
            continue
        turn = max(a.normal.angle(b.normal, 0.0) for a in flanks for b in flanks)
        if turn < math.radians(20.0) or turn > max_turn:
            continue
        doomed |= fs
    if not doomed:
        return 0
    # tiny corner patches touching the bands (where two or three bevels meet) go too
    grow = True
    while grow:
        grow = False
        for f in {g for d in list(doomed) for v in d.verts for g in v.link_faces} - doomed:
            if max(e.calc_length() for e in f.edges) < tw * 1.5:
                doomed.add(f)
                grow = True
    short = set()
    for f in doomed:
        for e in f.edges:
            if f in info and long_edge(e, f):
                continue
            if e.calc_length() < tw * 1.5:
                short.add(e)
    # vertex groups joined by short edges
    parent = {}

    def find(v):
        while parent.get(v, v) is not v:
            parent[v] = parent.get(parent[v], parent[v])
            v = parent[v]
        return v
    for e in short:
        a, b = find(e.verts[0]), find(e.verts[1])
        if a is not b:
            parent[a] = b
    groups = {}
    for e in short:
        for v in e.verts:
            groups.setdefault(find(v), set()).add(v)
    plans = []
    from mathutils import Matrix
    for vs in groups.values():
        if len(vs) < 2:
            continue
        c = sum((v.co for v in vs), Vector()) / len(vs)
        span = max((v.co - c).length for v in vs)
        planes = []
        for v in vs:
            for f in v.link_faces:
                if f in doomed or f.calc_area() < 1e-14:
                    continue
                n = f.normal
                if all(n.angle(m, 0.0) > math.radians(8.0) for m, _p in planes):
                    planes.append((n.copy(), f.calc_center_median()))
        eps = 0.02
        A = Matrix(((eps, 0, 0), (0, eps, 0), (0, 0, eps)))
        bb = c * eps
        for n, p in planes:
            for i in range(3):
                for j in range(3):
                    A[i][j] += n[i] * n[j]
            bb += n * n.dot(p)
        try:
            x = A.inverted() @ bb
        except ValueError:
            x = c
        if (x - c).length > max(span * 3.0, 1e-9):
            x = c
        plans.append((list(vs), x))
    n = 0
    for vs, x in plans:
        vs = [v for v in vs if v.is_valid]
        if len(vs) < 2:
            continue
        bmesh.ops.pointmerge(bm, verts=vs, merge_co=x)
        n += 1
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=Lq * 1e-4)
    bm.normal_update()
    return n


def zero_area_faces(bm, size=None):
    """Faces with (almost) no area: below a millionth of the mean face area."""
    if not bm.faces:
        return []
    areas = [f.calc_area() for f in bm.faces]
    mean = sum(areas) / len(areas)
    tol = max(mean * 1e-6, 1e-12)
    return [f for f, a in zip(bm.faces, areas) if a <= tol]


def fix_zero_faces(bm, rounds=4):
    """Collapse the shortest edge of every (almost) zero-area face. Returns how many are left (0 normally)."""
    for _r in range(rounds):
        bad = zero_area_faces(bm)
        if not bad:
            return 0
        edges = set()
        for f in bad:
            if f.is_valid:
                edges.add(min(f.edges, key=lambda e: e.calc_length()))
        bmesh.ops.collapse(bm, edges=[e for e in edges if e.is_valid])
        bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=1e-9)
        bm.normal_update()
    return len(zero_area_faces(bm))


def signed_volume(bm):
    vol = 0.0
    for f in bm.faces:
        vs = [v.co for v in f.verts]
        for i in range(1, len(vs) - 1):
            vol += vs[0].dot(vs[i].cross(vs[i + 1]))
    return vol / 6.0


def guide_score(cage, angle=math.radians(30.0), open_design=False):
    """Topology Guide's grade for a cage bmesh (the same score the user sees with the Guide on). open_design: the
    design itself has open borders (Suzanne's eyes): the cage's open borders are not held against it."""
    from . import topoguide
    try:
        res = topoguide.analyze(None, angle=angle, bm=cage)
        if open_design and res["counts"].get("HOLE"):
            return topoguide.score_of(res["counts"], res["stats"]["faces"], res["counts"].get("NON_MANIFOLD", 0),
                                      skip=("HOLE",))
        return res["score"], res["grade"]
    except Exception:
        import traceback
        traceback.print_exc()
        return 0, "F"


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
    """Final quad edge length for a target face count (0 = auto: about 24 quads along the longest side, at most
    ~6000 quads before the holding loops)."""
    if target_faces and target_faces > 0:
        return math.sqrt(area / target_faces)
    return max(size / 24.0, math.sqrt(area / 6000.0))


def build_cage(src_bm, angle=math.radians(30.0), use_marks=True, target_faces=0, detail=0.5, support='SUPPORT',
               support_width=0.18, fit=True, relax=10, iterations=8, clean_loops=True, flow='FIELD', field_levels=1,
               field_curv=0.5):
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
    R.equalize_open = flow == 'FIELD'
    R.run(iterations)
    L = (R.L_kind, R.L_chain, R.L_t, R.L_feat, R.L_patch)
    nfield = 0
    if flow == 'FIELD':
        FIELD_LOG.clear()
        nfield = field_layout(R, h, levels=field_levels, curv=field_curv, log=FIELD_LOG)
    pair_triangles(work, R.L_feat, R.L_kind)
    _dissolve_doublets(work, R.L_kind)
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
            "field_patches": nfield,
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
    v_src, v_sub = signed_volume(src_bm), signed_volume(sub)
    closed = not any(len(e.link_faces) != 2 for e in src_bm.edges)
    vol_err = ((v_sub - v_src) / abs(v_src) * 100.0) if closed and abs(v_src) > 1e-12 else 0.0
    sub.free()
    dists.sort()
    angs.sort()
    return {
        "zero_faces": len(zero_area_faces(cage)), "vol_err_pct": vol_err,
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


def input_kind(me):
    """'KEEP' when the design is already a light, mostly-quad mesh (a cube, a base mesh, Suzanne): it is cleaned and
    given holding loops instead of being remeshed. 'REMESH' for boolean results / triangle soups / dense meshes."""
    nf = len(me.polygons)
    if nf == 0:
        return 'REMESH'
    quads = sum(1 for p in me.polygons if p.loop_total == 4)
    return 'KEEP' if nf <= 5000 and quads >= 0.9 * nf else 'REMESH'


def auto_target(me, size_edge_faces=0):
    """Default density from the input: a few times its own face count, within 400..6000 quads."""
    return int(max(400, min(6000, len(me.polygons) * 4)))


def keep_cage(src_bm, angle=math.radians(30.0), use_marks=True, support='SUPPORT', support_width=0.18):
    """Topology-preserving cage: Clean to Quads (split once to all quads only if triangles / n-gons are left), then
    holding loops on the hard edges (a square-profile two-segment bevel: the edge stays where it is, a loop runs on
    each side, corners become three quads) or creases where a bevel would leave n-gons. On a light, smooth model
    (Suzanne) only really hard edges (above 50 degrees, or marked) are held. Returns (cage bmesh, None, info)."""
    t0 = time.time()
    bm = src_bm.copy()
    clean_to_quads(bm, angle, all_quads=False)
    if any(len(f.verts) != 4 for f in bm.faces):
        clean_to_quads(bm, angle, all_quads=True)
    cl = bm.edges.layers.float.get("crease_edge") or bm.edges.layers.float.new("crease_edge")
    ang = max(angle, math.radians(50.0))
    feat = [e for e in hard_edges(bm, ang, use_marks) if len(e.link_faces) == 2]
    used = support
    if feat and support == 'SUPPORT':
        trial = bm.copy()
        tl = trial.edges.layers.float.get("crease_edge")
        trial.edges.ensure_lookup_table()
        bm.edges.index_update()
        tfeat = [trial.edges[e.index] for e in feat]
        bmesh.ops.bevel(trial, geom=tfeat, offset=max(3.0, support_width * 100.0 * 0.7), offset_type='PERCENT',
                        segments=2, profile=1.0, affect='EDGES', clamp_overlap=True)
        vmax0 = max((len(v.link_edges) for v in bm.verts), default=4)
        if all(len(f.verts) == 4 for f in trial.faces) and \
                max((len(v.link_edges) for v in trial.verts), default=4) <= max(6, vmax0):
            bm.free()
            bm = trial
            cl = tl
        else:
            trial.free()
            used = 'CREASE'           # a bevel would leave n-gons / star poles here: crease the edges instead
    if feat and used == 'CREASE':
        for e in feat:
            if e.is_valid:
                e[cl] = 1.0
    for f in bm.faces:
        f.smooth = True
    bm.normal_update()
    info = {"edge": 0.0, "hard_edges": len(feat), "lines": 0, "patches": 0, "tubes": 0, "field_patches": 0,
            "seconds": time.time() - t0, "mode": "keep", "support_used": used}
    return bm, None, info


KEEP_MIN_SCORE_AUTO = 75      # Auto keeps the topology only when the Topology Guide grades the result B or better
KEEP_MIN_SCORE = 40           # an explicit Keep Topology never hands back an F-grade cage
TIME_CAP = 60.0               # seconds: no second remesh attempt after this


def _try_unbevel(src_bm, target_faces=0):
    """unbevel() on a copy; kept only when it stays closed / manifold and the volume moves less than 1.5 %."""
    if len(src_bm.faces) < 8:
        return 0
    lo = Vector([min(v.co[i] for v in src_bm.verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in src_bm.verts) for i in range(3)])
    size = max(hi - lo) or 1.0
    area = sum(f.calc_area() for f in src_bm.faces)
    Lq = edge_length_for(area, target_faces, size)
    trial = src_bm.copy()
    try:
        n = unbevel(trial, Lq)
    except Exception:
        import traceback
        traceback.print_exc()
        trial.free()
        return 0
    if not n:
        trial.free()
        return 0

    def opened(b):
        return sum(1 for e in b.edges if len(e.link_faces) != 2)
    v0, v1 = signed_volume(src_bm), signed_volume(trial)
    ok = opened(trial) <= opened(src_bm) and abs(v0) > 1e-12 and abs(v1 - v0) / abs(v0) < 0.015 and \
        not zero_area_faces(trial)
    if ok:
        src_bm.clear()
        tmp = bpy.data.meshes.new("_qc_unbevel")
        trial.to_mesh(tmp)
        src_bm.from_mesh(tmp)
        bpy.data.meshes.remove(tmp)
    trial.free()
    return n if ok else 0


def quad_cage(context, src, **kw):
    """Build '<name> Cage' next to the design (hidden as reference). Returns (object, info) or (None, message).
    mode: 'AUTO' (keep the topology of a light quad mesh when that grades B or better, remesh the rest), 'KEEP' or
    'REMESH'. The design is read without its finishing modifiers (Sharpen's bevel / weld / smooth / normals, any
    Bevel, Subdivision...): their marks become the cage's hard edges (design_only=False reads the full stack)."""
    add_subd = kw.pop("add_subd", True)
    mode = kw.pop("mode", 'AUTO')
    design_only = kw.pop("design_only", True)
    time_cap = kw.pop("time_cap", TIME_CAP)
    t_start = time.time()
    src_bm, scale_m, place_m, sinfo = _source(context, src, design_only)
    if len(src_bm.faces) < 4:
        src_bm.free()
        return None, "The design has no faces"
    nb = 0
    if kw.pop("unbevel", True):
        nb = _try_unbevel(src_bm, kw.get("target_faces", 0))
    angle = kw.get("angle", math.radians(30.0))
    if sinfo["angle"] is not None and kw.get("use_marks", True) and sinfo["angle"] < angle:
        angle = max(math.radians(1.0), sinfo["angle"])          # an angle-limited bevel marks down to its angle
        kw["angle"] = angle
    from . import validate as _val
    try:
        src_h = _val.health(src_bm, time_box=1.0)        # the design's own faults don't count against the cage
    except Exception:
        src_h = {"self_x": 0, "non_manifold": 0}
    sx0, nm0 = src_h.get("self_x", 0) or 0, src_h.get("non_manifold", 0) or 0
    open_design = any(len(e.link_faces) == 1 for e in src_bm.edges)
    auto = mode == 'AUTO'
    if auto:
        tmp = bpy.data.meshes.new("_qc_kind")
        src_bm.to_mesh(tmp)
        mode = input_kind(tmp)
        bpy.data.meshes.remove(tmp)
    note = ""
    if mode == 'KEEP':
        sw = kw.get("support_width", 0.18)
        while True:
            cage, L, info = keep_cage(src_bm, angle, kw.get("use_marks", True), kw.get("support", 'SUPPORT'), sw)
            info.update(stats(cage, src_bm, angle))
            # the holding loops round the part off: tighter loops until the volume is within 1 %
            if abs(info["vol_err_pct"]) <= 1.0 or sw <= 0.035 or info.get("support_used") != 'SUPPORT':
                break
            cage.free()
            sw = max(0.03, sw * 0.5)
        info["support_width_used"] = sw
        score, grade = guide_score(cage, angle, open_design)
        info["guide_score"], info["guide_grade"] = score, grade
        grow = max(1.0, info["faces"] / max(1, len(src_bm.faces)))
        clean = (info["self_x"] <= sx0 * grow * 1.5 and
                 info["non_manifold"] <= nm0 * grow + max(2, int(info["faces"] * 0.002)) and
                 info["quads_pct"] >= 99.0 and info["zero_faces"] == 0 and abs(info["vol_err_pct"]) <= 1.0)
        need = KEEP_MIN_SCORE_AUTO if auto else KEEP_MIN_SCORE
        if score >= need and (clean or (not auto and info["zero_faces"] == 0)):
            info["unbevelled"] = nb
            info["skipped_mods"] = ", ".join(sinfo["skipped"])
            src_bm.free()
            return _cage_object(context, src, cage, info, place_m, add_subd)
        note = f"Keep Topology would grade {grade} ({score}/100)" + ("" if clean else " with faults") + \
            ": remeshed instead"
        cage.free()                      # star poles / folds here: remesh instead
    # the field layout is tried first; a cage that comes out tangled (self-intersections, holes, zero-area faces,
    # volume off by more than 1 %) is rebuilt with the plain isotropic layout, and the best one is
    # kept (the field one on a tie)
    attempts = [dict(kw)]
    if kw.get("flow", "FIELD") == "FIELD":
        attempts += [dict(kw, flow='ISOTROPIC')]
    best, best_key, err = None, None, None
    for a in attempts:
        if best is not None and time.time() - t_start > time_cap:
            break
        work = src_bm.copy()
        try:
            cage, L, info = build_cage(work, **a)
            info.update(stats(cage, work, angle))
        except Exception as ex:          # never leave a half-made object behind
            import traceback
            traceback.print_exc()
            err = ex
            work.free()
            continue
        work.free()
        info["flow"] = 0 if a.get("flow", "FIELD") != "FIELD" else a.get("field_levels", 1)
        bad = (max(0, info["self_x"] - sx0) + max(0, info["non_manifold"] - nm0) +
               (1 if info["quads_pct"] < 99.0 else 0) + info["zero_faces"] +
               (1 if abs(info["vol_err_pct"]) > 1.0 else 0))
        key = bad
        if best is None or key < best_key:
            if best is not None:
                best[0].free()
            best, best_key = (cage, L, info), key
        else:
            cage.free()
        if bad == 0:
            break
    if best is None:
        src_bm.free()
        return None, f"Quad Cage failed: {err}"
    cage, L, info = best
    if info.get("zero_faces"):
        info["zero_faces"] = fix_zero_faces(cage)
        info["faces"] = len(cage.faces)
        info["quads_pct"] = sum(1 for f in cage.faces if len(f.verts) == 4) / max(1, len(cage.faces)) * 100.0
    info["guide_score"], info["guide_grade"] = guide_score(cage, angle, open_design)
    info["mode"] = "remesh"
    info["note"] = note
    info["unbevelled"] = nb
    info["skipped_mods"] = ", ".join(sinfo["skipped"])
    info["seconds"] = time.time() - t_start
    src_bm.free()
    return _cage_object(context, src, cage, info, place_m, add_subd)


def _cage_object(context, src, cage, info, place_m, add_subd):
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
    from . import retopo as _rt
    _rt.link_source(obj, src, SRC_KEY)
    for k, v in info.items():
        if isinstance(v, (int, float, str)):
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
    from . import retopo as _rt
    return _rt.source_from(o, SRC_KEY)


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
        _join_triangles(bm, tris, math.radians(40.0), math.radians(60.0))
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

    mode: EnumProperty(name="Topology", default='AUTO', items=[
        ('AUTO', "Auto", "Keep the topology of a light, mostly-quad mesh; remesh boolean results and dense meshes"),
        ('KEEP', "Keep Topology", "Clean to quads and add holding loops: the existing quads stay"),
        ('REMESH', "Remesh", "New field-aligned quads at the density below")])
    target_faces: IntProperty(name="Density (faces)", default=0, min=0, soft_max=20000,
                              description="About how many quads before the holding loops (0 = auto, from the "
                                          "input's size and face count)")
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
        col.prop(self, "mode")
        o = context.active_object
        src = source_of(o) or o
        kind = self.mode
        if kind == 'AUTO' and src is not None and src.type == 'MESH':
            kind = input_kind(src.data)
            col.label(text=f"Auto: {'keeping the topology' if kind == 'KEEP' else 'remeshing'}", icon='INFO')
        sub = col.column()
        sub.active = kind != 'KEEP'
        sub.prop(self, "target_faces")
        if self.target_faces == 0 and src is not None and src.type == 'MESH':
            got = o.get("modpro_qcage_faces") if o is not None else None
            sub.label(text=f"Auto density: ≈{int(got) if got else auto_target(src.data)} faces")
        sub.prop(self, "detail")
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
        from . import retopo as _rt
        o = context.active_object
        src = source_of(o)
        redo = src is not None
        if redo and not _rt.in_view_layer(context, src):
            self.report({'WARNING'}, _rt.EXCLUDED_MSG.format(name=src.name))
            return {'CANCELLED'}
        if redo:
            src.hide_set(False)
            data = o.data
            bpy.data.objects.remove(o)
            if data.users == 0:
                bpy.data.meshes.remove(data)
        else:
            src = o
        obj, info = quad_cage(context, src, mode=self.mode, angle=self.angle, use_marks=self.use_marks,
                              target_faces=self.target_faces, detail=self.detail, support=self.support,
                              support_width=self.support_width, fit=self.fit, relax=self.relax,
                              add_subd=self.add_subd)
        if obj is None:
            if redo:
                src.hide_set(True)
            self.report({'WARNING'}, info)
            return {'CANCELLED'}
        how = "kept the topology" if info.get("mode") == "keep" else "remeshed"
        q = info['quads_pct']
        qs = "100" if info['faces'] and info.get('quads_pct', 0) >= 100.0 else f"{min(q, 99.9):.1f}"
        extra = ""
        if info.get("skipped_mods"):
            extra += " Read without the finishing modifiers (their marks are the hard edges)."
        if info.get("note"):
            extra += " " + info["note"] + "."
        self.report({'INFO'}, f"Quad Cage ({how}): Topology {info.get('guide_grade', '?')} "
                              f"({info.get('guide_score', 0)}/100), {info['faces']} faces, {qs}% quads, "
                              f"{info['seconds']:.1f} s.{extra} The design is hidden (Cage → Design brings it back)")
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
        from . import retopo as _rt
        o = context.active_object
        src = source_of(o)
        if not _rt.in_view_layer(context, src):       # nothing is deleted when the design can't come back
            self.report({'WARNING'}, _rt.EXCLUDED_MSG.format(name=src.name))
            return {'CANCELLED'}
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
