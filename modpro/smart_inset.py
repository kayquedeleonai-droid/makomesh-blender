# Mako Mesh — Smart Inset: Blender's Inset that never folds over itself
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Smart Inset: Blender's Inset that never folds over itself.

Blender's Inset moves every new vertex along a fixed miter direction by the full thickness. When the faces have
short edges, dense fans, sharp corners or concave notches, neighbouring vertices pass each other: edges cross, faces
flip and the result overlaps. Smart Inset keeps Blender's topology and exact positions wherever they are clean and
only steps in where they are not:

1. Wavefront with edge events (straight-skeleton style). Each new vertex travels P(t) = P0 + t·D, t ∈ [0, 1]
   (D = Blender's even-offset miter for the asked thickness). When an inner edge would shrink to nothing at time
   t_c, its two vertices are merged there and the merged vertex goes on along the new bisector of its two
   remaining edges (solved from their offset lines), so the thickness stays even. A merge that would leave a face
   with fewer than three corners is not done: the corners of that face stop just before they meet.
2. Clamp. Every face touching a moved vertex must stay simple, keep its original orientation and a real area, and
   no edge may cross another edge of the nearby surface (tested in each face's plane, so curved parts work too).
   Vertices of a face or edge pair that fails are pulled back along their own path until it is clean.
3. The merges are welded (no zero-area faces, manifold result) and normals updated.

Collapse mode does 1 + 2 (even thickness, short edges merge); Clamp mode never changes the topology: vertices stop
where they would collide (like Bevel's Clamp Overlap). With nothing to fix the result is exactly Blender's Inset.

Spread mode (the default) starts from the Collapse result and then gives every outer vertex its own inner vertex
again (a clean 1:1 quad strip, nothing welded). Where a rounded corner (a run of vertices that each turn a little)
would be squeezed - its inner radius R - t falling under SPREAD_K x R, or its vertices merged - the inner corner
becomes a fillet of radius SPREAD_K x R tangent to the two even-offset lines next to it, and the run's vertices are
laid on it by a mix of their turning angle and their arc length (for a circular corner: matched angles, so the rungs
of the strip are rays of the homothety between both arcs and can't cross). Straight neighbours inside the fillet's
reach join the run; sharp corners stay sharp. Every run is checked like the rest; one that can't be made clean with
a smaller radius keeps the Collapse result. With no squeezed corner the result is exactly Blender's Inset.
"""

import heapq
import json
from math import atan2, cos, radians, sin, sqrt, tan

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from mathutils import Vector

END_SNAP = 1.02               # edges that would end shorter than 2 % of their length are collapsed too
ENGINE_KEY = "inset"          # key in a History step's `data` JSON: "smart" (default) or "blender"
PREVIEW_COST = 0.08           # Smart Inset slower than this (s): drags preview with Blender's inset
SPREAD_K = 0.35               # Spread: an inner corner keeps at least 35 % of its outer radius
CURVE_TURN = radians(40.0)    # Spread: vertices turning less than this are samples of a curve (a rounded corner)
MODES = ('SPREAD', 'COLLAPSE', 'CLAMP')


# ---------------------------------------------------------------------------------------------------------------
# step options (stored in the History step's free `data` string, so history.py needs no new fields)
# ---------------------------------------------------------------------------------------------------------------

def step_options(p):
    """Options of an INSET History step: engine ('smart' | 'blender'), even (bool), mode ('SPREAD' | 'COLLAPSE' |
    'CLAMP'). A step without options ("" - every step made before Spread existed) keeps Collapse."""
    raw = getattr(p, "data", "") or ""
    opts = {}
    if raw.startswith("{"):
        try:
            opts = json.loads(raw)
        except ValueError:
            opts = {}
    return {"engine": opts.get(ENGINE_KEY, "smart"), "even": bool(opts.get("even", True)),
            "mode": opts.get("mode", "COLLAPSE")}


def pack_options(engine="smart", even=True, mode="SPREAD"):
    if engine == "smart" and even and mode == "COLLAPSE":
        return ""                                    # the old default: nothing stored (old steps read the same)
    return json.dumps({ENGINE_KEY: engine, "even": bool(even), "mode": mode})


# ---------------------------------------------------------------------------------------------------------------
# small geometry helpers
# ---------------------------------------------------------------------------------------------------------------

def _basis(n):
    n = n.normalized() if n.length > 1e-12 else Vector((0, 0, 1))
    a = Vector((1, 0, 0)) if abs(n.x) < 0.9 else Vector((0, 1, 0))
    x = n.cross(a).normalized()
    return x, n.cross(x)


def _newell(pts):
    n = Vector((0.0, 0.0, 0.0))
    k = len(pts)
    for i in range(k):
        a, b = pts[i], pts[(i + 1) % k]
        n.x += (a.y - b.y) * (a.z + b.z)
        n.y += (a.z - b.z) * (a.x + b.x)
        n.z += (a.x - b.x) * (a.y + b.y)
    return n


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _seg_cross(p1, p2, p3, p4, eps):
    """Proper crossing of 2D segments p1p2 and p3p4 (touching within eps doesn't count)."""
    d1 = _orient(p3[0], p3[1], p4[0], p4[1], p1[0], p1[1])
    d2 = _orient(p3[0], p3[1], p4[0], p4[1], p2[0], p2[1])
    if (d1 > eps and d2 > eps) or (d1 < -eps and d2 < -eps) or abs(d1) <= eps or abs(d2) <= eps:
        return False
    d3 = _orient(p1[0], p1[1], p2[0], p2[1], p3[0], p3[1])
    d4 = _orient(p1[0], p1[1], p2[0], p2[1], p4[0], p4[1])
    return (d3 > eps and d4 < -eps) or (d3 < -eps and d4 > eps)


def _poly_ok(pts2, eps_area, eps):
    """Simple and counter-clockwise with a real area."""
    k = len(pts2)
    if k < 3:
        return False
    a = 0.0
    for i in range(k):
        x0, y0 = pts2[i]
        x1, y1 = pts2[(i + 1) % k]
        a += x0 * y1 - x1 * y0
    if a * 0.5 <= eps_area:
        return False
    if k == 3:
        return True
    for i in range(k):
        p1, p2 = pts2[i], pts2[(i + 1) % k]
        for j in range(i + 2, k):
            if i == 0 and j == k - 1:
                continue
            if _seg_cross(p1, p2, pts2[j], pts2[(j + 1) % k], eps):
                return False
    return True


def _run_blender(bm, faces, T, depth, individual, outset, even, relative, boundary):
    if individual:
        res = bmesh.ops.inset_individual(bm, faces=faces, thickness=T, depth=depth, use_even_offset=even,
                                         use_relative_offset=relative)
    else:
        res = bmesh.ops.inset_region(bm, faces=faces, thickness=T, depth=depth, use_boundary=boundary,
                                     use_even_offset=even, use_relative_offset=relative, use_outset=outset)
    lay = bm.faces.layers.int.get("_si_inner")
    if lay is not None:
        for f in res.get("faces", ()):      # the new rim faces copied the mark from their face: clear it
            f[lay] = 0
    return res


# ---------------------------------------------------------------------------------------------------------------
# the wavefront
# ---------------------------------------------------------------------------------------------------------------

class _Front:
    """Moving vertices P(t) = S + (t - ts)·D with edge events (merge) and freezes."""

    def __init__(self, moving, P0, B, nbrs, faces, faces_of, vnorm, mode, comp=None, caps=None):
        self.mode = mode
        self.comp = comp or {}
        self.caps = caps or {}
        self.blocked = {}            # component -> time its inner face would collapse
        self.eps_len = 0.0
        self.uf = {i: i for i in moving}
        self.S = {i: P0[i].copy() for i in moving}
        self.D = {i: B[i].copy() for i in moving}
        self.ts = {i: 0.0 for i in moving}
        self.frozen = {i: False for i in moving}
        self.ver = {i: 0 for i in moving}
        self.members = {i: [i] for i in moving}
        self.nbr = {i: set(nbrs[i]) for i in moving}
        self.faces = faces
        self.faces_of = {i: set(faces_of.get(i, ())) for i in moving}
        self.vnorm = vnorm
        self.heap = []
        self.now = 0.0
        self.merges = 0
        self.freezes = 0

    def find(self, i):
        uf = self.uf
        while uf[i] != i:
            uf[i] = uf[uf[i]]
            i = uf[i]
        return i

    def key(self, i):
        return self.find(i) if i in self.uf else i

    def pos(self, g, t):
        return self.S[g] + self.D[g] * (t - self.ts[g])

    def vel(self, g):
        return self.D[g]

    def push_edge(self, g, h):
        if self.frozen[g] and self.frozen[h]:
            return
        t = self.now
        e = self.pos(h, t) - self.pos(g, t)
        if e.length < self.eps_len:              # already on top of each other: merge now
            heapq.heappush(self.heap, (t, 0, g, h, self.ver[g], self.ver[h]))
            return
        de = self.vel(h) - self.vel(g)
        den = e.dot(de)
        if den >= -1e-30:
            return
        tc = t - e.length_squared / den
        if tc <= END_SNAP:
            heapq.heappush(self.heap, (tc, 0, g, h, self.ver[g], self.ver[h]))

    def push_freeze(self, g, tf):
        heapq.heappush(self.heap, (tf, 1, g, g, -1, -1))

    def freeze(self, g, t):
        if self.frozen[g]:
            return
        self.S[g] = self.pos(g, t)
        self.ts[g] = t
        self.D[g] = Vector((0.0, 0.0, 0.0))
        self.frozen[g] = True
        self.ver[g] += 1
        self.freezes += 1

    def distinct_after(self, fi, g, h):
        ks = []
        for v in self.faces[fi]:
            k = self.key(v)
            if k == h:
                k = g
            if not ks or ks[-1] != k:
                ks.append(k)
        if len(ks) > 1 and ks[0] == ks[-1]:
            ks.pop()
        return len(ks), len(set(ks)) == len(ks)

    def _new_dir(self, g, h, M, t, p, n):
        """Direction of the merged vertex: on both offset lines (edges p-g and h-n keep moving parallel)."""
        N = (self.vnorm.get(g, Vector()) + self.vnorm.get(h, Vector()))
        if N.length < 1e-12:
            return None
        N.normalize()
        out = []
        for a, b, Da in ((p, g, self.D[g]), (n, h, self.D[h])):
            u = self.pos(b, t) - self.pos(a, t)
            if u.length < 1e-15:
                u = self.S[b] - self.S[a]
            u = u - N * u.dot(N)
            if u.length < 1e-15:
                return None
            nn = N.cross(u).normalized()
            w = Da.dot(nn)
            if w < 0:
                nn, w = -nn, -w
            out.append((nn, w))
        (n1, w1), (n2, w2) = out
        if n1.cross(n2).length < 0.05:          # the two edges are (anti)parallel: no bisector
            return 'PARALLEL' if n1.dot(n2) < 0 else None
        # solve n1·D = w1, n2·D = w2, N·D = 0
        from mathutils import Matrix
        m = Matrix((n1, n2, N))
        try:
            mi = m.inverted()
        except ValueError:
            return None
        d = mi @ Vector((w1, w2, 0.0))
        cap = 8.0 * max(self.D[g].length, self.D[h].length, 1e-12)
        if d.length > cap:
            return None
        return d

    def run(self):
        for g in list(self.uf):
            cap = self.caps.get(self.comp.get(g), 1.0)
            if cap < 1.0:
                self.push_freeze(g, max(cap, 0.0))
            for h in self.nbr[g]:
                if g < h:
                    self.push_edge(g, h)
        while self.heap:
            t, kind, g, h, vg, vh = heapq.heappop(self.heap)
            if t > END_SNAP:
                break
            t = min(t, 1.0)          # an edge that would be left at under 2 % of its length merges at the end
            self.now = max(self.now, t)
            if kind == 1:
                r = self.find(g)
                if not self.frozen[r]:
                    self.freeze(r, self.now)
                    for n in self.nbr[r]:
                        self.push_edge(r, n)
                continue
            if self.find(g) != g or self.find(h) != h or self.ver[g] != vg or self.ver[h] != vh:
                continue
            if h not in self.nbr[g]:
                continue
            tc = self.now
            if self.mode == 'CLAMP':
                # Clamp: the first contact in a loop limits that whole loop (no merging, no topology change)
                c = self.comp.get(g)
                if c is not None and c not in self.blocked:
                    self.blocked[c] = tc
                continue
            blocked = None
            for fi in self.faces_of[g] & self.faces_of[h]:
                cnt, simple = self.distinct_after(fi, g, h)
                if cnt < 3 or not simple:
                    blocked = fi
                    break
            if blocked is not None:
                c = self.comp.get(g)
                if c is not None and c not in self.blocked:
                    self.blocked[c] = tc          # the caller stops this component earlier and runs again
                tf = max(self.now, tc - 0.08 * max(tc - max(self.ts[g], self.ts[h]), 0.0))
                for v in self.faces[blocked]:
                    k = self.key(v)
                    if k in self.frozen and not self.frozen[k]:
                        self.push_freeze(k, tf)
                        self.ver[k] += 1          # its pending collapses are re-made after the freeze
                continue
            # merge h into g at tc
            M = (self.pos(g, tc) + self.pos(h, tc)) * 0.5
            p_side = [x for x in self.nbr[g] if x != h]
            n_side = [x for x in self.nbr[h] if x != g]
            frozen = self.frozen[g] or self.frozen[h]
            d = None
            if not frozen and len(p_side) == 1 and len(n_side) == 1 and p_side[0] != n_side[0]:
                d = self._new_dir(g, h, M, tc, p_side[0], n_side[0])
                if isinstance(d, str):
                    # the sides left are facing each other: from here the loop only thins into a line
                    c = self.comp.get(g)
                    if c is not None and c not in self.blocked and self.mode == 'COLLAPSE':
                        self.blocked[c] = tc
                    d = None
            self.uf[h] = g
            self.members[g] += self.members.pop(h)
            self.faces_of[g] |= self.faces_of[h]
            nb = (self.nbr[g] | self.nbr[h]) - {g, h}
            for x in self.nbr[h]:
                if x != g:
                    self.nbr[x].discard(h)
                    self.nbr[x].add(g)
            self.nbr[g] = nb
            self.nbr[h] = set()
            self.S[g] = M
            self.ts[g] = tc
            self.vnorm[g] = (self.vnorm.get(g, Vector()) + self.vnorm.get(h, Vector()))
            if d is None:
                self.D[g] = Vector((0.0, 0.0, 0.0))
                self.frozen[g] = True
            else:
                self.D[g] = d
                self.frozen[g] = False
            self.ver[g] += 1
            self.merges += 1
            for x in nb:
                self.push_edge(g, x)
        # where everything ends (frozen ones keep their stop point)
        self.end = {g: (self.ts[g] if self.frozen[g] else 1.0) for g in self.uf if self.find(g) == g}


# ---------------------------------------------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------------------------------------------

class _Check:
    def __init__(self, faces, fnorm, size):
        self.faces = faces
        self.fnorm = fnorm
        self.eps_area = (size * 1e-6) ** 2
        self.eps = (size * 1e-9) ** 2
        self.eps_len = size * 1e-5
        self.size = size
        self.basis = [_basis(n) for n in fnorm]

    def bad(self, key, F, moving_keys):
        """Moving keys that take part in a broken face or a crossing."""
        bad = set()
        edges = {}
        for fi, vs in enumerate(self.faces):
            ks = []
            for v in vs:
                k = key(v)
                if not ks or ks[-1] != k:
                    ks.append(k)
            if len(ks) > 1 and ks[0] == ks[-1]:
                ks.pop()
            x, y = self.basis[fi]
            ok = len(ks) >= 3 and len(set(ks)) == len(ks)
            if ok:
                pts = [(F[k].dot(x), F[k].dot(y)) for k in ks]
                ok = _poly_ok(pts, self.eps_area, self.eps)
            if not ok:
                bad.update(k for k in ks if k in moving_keys)
            for i in range(len(ks)):
                a, b = ks[i], ks[(i + 1) % len(ks)]
                if a != b:
                    edges.setdefault((a, b) if a < b else (b, a), fi)
                    if (F[a] - F[b]).length < self.eps_len:
                        bad.update(k for k in (a, b) if k in moving_keys)
        bad |= self._crossings(edges, F, moving_keys)
        return bad

    def session(self, key, F, moving_keys):
        """An incremental check for a fixed key mapping and moving set: `F` may then change only for the keys
        given to `_Session.bad(changed)` (the clean-up passes move a few vertices each time)."""
        return _Session(self, key, F, moving_keys)

    def _frame(self, f1, f2):
        """(unit normal, x, y) of the plane two faces are compared in, None if they face too differently.
        Depends on the two faces only: cached."""
        fp = self.__dict__.setdefault("_fp", {})
        k = (f1, f2)
        r = fp.get(k, 0)
        if r == 0:
            n1, n2 = self.fnorm[f1], self.fnorm[f2]
            if n1.dot(n2) < 0.5:
                r = None
            else:
                nn = n1 + n2
                x, y = _basis(nn)
                r = (nn.normalized(), x, y)
            fp[k] = r
        return r

    def _pair_cross(self, F, a, b, f1, c, d, f2):
        fr = self._frame(f1, f2)
        if fr is None:
            return False
        nh, x, y = fr
        Fa, Fb, Fc, Fd = F[a], F[b], F[c], F[d]
        if abs((Fc - Fa).dot(nh)) > 0.25 * max((Fa - Fb).length, (Fc - Fd).length):
            return False
        return _seg_cross((Fa.dot(x), Fa.dot(y)), (Fb.dot(x), Fb.dot(y)), (Fc.dot(x), Fc.dot(y)),
                          (Fd.dot(x), Fd.dot(y)), self.eps)

    def _crossings(self, edges, F, moving_keys):
        el = [(a, b, fi) for (a, b), fi in edges.items()]
        if len(el) < 2:
            return set()
        lens = sorted((F[a] - F[b]).length for a, b, _ in el)
        cell = max(lens[len(lens) // 2], self.size * 1e-4)
        grid = {}
        for idx, (a, b, fi) in enumerate(el):
            pa, pb = F[a], F[b]
            lo = [min(pa[i], pb[i]) for i in range(3)]
            hi = [max(pa[i], pb[i]) for i in range(3)]
            i0 = [int(lo[i] // cell) for i in range(3)]
            i1 = [int(hi[i] // cell) for i in range(3)]
            if (i1[0] - i0[0] + 1) * (i1[1] - i0[1] + 1) * (i1[2] - i0[2] + 1) > 4096:
                i1 = [min(i1[i], i0[i] + 15) for i in range(3)]
            for gx in range(i0[0], i1[0] + 1):
                for gy in range(i0[1], i1[1] + 1):
                    for gz in range(i0[2], i1[2] + 1):
                        grid.setdefault((gx, gy, gz), []).append(idx)
        bad = set()
        seen = set()
        for lst in grid.values():
            n = len(lst)
            for ii in range(n):
                e1 = el[lst[ii]]
                for jj in range(ii + 1, n):
                    e2 = el[lst[jj]]
                    a, b, f1 = e1
                    c, d, f2 = e2
                    if a == c or a == d or b == c or b == d:
                        continue
                    if not (a in moving_keys or b in moving_keys or c in moving_keys or d in moving_keys):
                        continue
                    pk = (lst[ii], lst[jj]) if lst[ii] < lst[jj] else (lst[jj], lst[ii])
                    if pk in seen:
                        continue
                    seen.add(pk)
                    # (faces facing too differently, or far apart along the normal: not touching on the surface)
                    if self._pair_cross(F, a, b, f1, c, d, f2):
                        bad.update(k for k in (a, b, c, d) if k in moving_keys)
        return bad


class _Session:
    """_Check.bad, kept up to date: the faces, short edges and crossing pairs are found once, then only the ones
    touching moved keys are checked again (the grid cell is fixed at the first call). Same rules as _Check.bad."""

    def __init__(self, check, key, F, moving_keys):
        self.c = check
        self.F = F
        self.mk = moving_keys
        nf = len(check.faces)
        self.fks = [None] * nf
        self.key_faces = {}
        edges = {}
        for fi, vs in enumerate(check.faces):
            ks = []
            for v in vs:
                k = key(v)
                if not ks or ks[-1] != k:
                    ks.append(k)
            if len(ks) > 1 and ks[0] == ks[-1]:
                ks.pop()
            self.fks[fi] = ks
            for k in set(ks):
                self.key_faces.setdefault(k, []).append(fi)
            for i in range(len(ks)):
                a, b = ks[i], ks[(i + 1) % len(ks)]
                if a != b:
                    edges.setdefault((a, b) if a < b else (b, a), fi)
        self.el = [(a, b, fi) for (a, b), fi in edges.items()]
        self.key_edges = {}
        for idx, (a, b, _fi) in enumerate(self.el):
            self.key_edges.setdefault(a, []).append(idx)
            self.key_edges.setdefault(b, []).append(idx)
        self.bad_faces = set()
        for fi in range(nf):
            if not self._face_ok(fi):
                self.bad_faces.add(fi)
        self.short = set()
        for idx in range(len(self.el)):
            self._edge_len(idx)
        if self.el:
            lens = sorted((F[a] - F[b]).length for a, b, _ in self.el)
            self.cell = max(lens[len(lens) // 2], check.size * 1e-4)
        else:
            self.cell = 1.0
        self.grid = {}
        self.cells = [()] * len(self.el)
        self.cross = {}                     # edge -> set of edges it crosses
        for idx in range(len(self.el)):
            self._insert(idx)
        seen = set()
        for lst in self.grid.values():
            n = len(lst)
            for ii in range(n):
                for jj in range(ii + 1, n):
                    i, j = lst[ii], lst[jj]
                    pk = (i, j) if i < j else (j, i)
                    if pk in seen:
                        continue
                    seen.add(pk)
                    self._test(i, j)

    def _face_ok(self, fi):
        c = self.c
        ks = self.fks[fi]
        if not (len(ks) >= 3 and len(set(ks)) == len(ks)):
            return False
        x, y = c.basis[fi]
        F = self.F
        return _poly_ok([(F[k].dot(x), F[k].dot(y)) for k in ks], c.eps_area, c.eps)

    def _edge_len(self, idx):
        a, b, _fi = self.el[idx]
        if (self.F[a] - self.F[b]).length < self.c.eps_len:
            self.short.add(idx)
        else:
            self.short.discard(idx)

    def _cells_of(self, idx):
        a, b, _fi = self.el[idx]
        pa, pb = self.F[a], self.F[b]
        cell = self.cell
        i0 = [int(min(pa[i], pb[i]) // cell) for i in range(3)]
        i1 = [int(max(pa[i], pb[i]) // cell) for i in range(3)]
        if (i1[0] - i0[0] + 1) * (i1[1] - i0[1] + 1) * (i1[2] - i0[2] + 1) > 4096:
            i1 = [min(i1[i], i0[i] + 15) for i in range(3)]
        return [(gx, gy, gz) for gx in range(i0[0], i1[0] + 1) for gy in range(i0[1], i1[1] + 1)
                for gz in range(i0[2], i1[2] + 1)]

    def _insert(self, idx):
        cs = self._cells_of(idx)
        self.cells[idx] = cs
        g = self.grid
        for ck in cs:
            g.setdefault(ck, []).append(idx)

    def _remove(self, idx):
        g = self.grid
        for ck in self.cells[idx]:
            lst = g.get(ck)
            if lst is not None:
                try:
                    lst.remove(idx)
                except ValueError:
                    pass
                if not lst:
                    del g[ck]
        self.cells[idx] = ()
        for j in self.cross.pop(idx, ()):
            s = self.cross.get(j)
            if s is not None:
                s.discard(idx)
                if not s:
                    del self.cross[j]

    def _test(self, i, j):
        a, b, f1 = self.el[i]
        c, d, f2 = self.el[j]
        if a == c or a == d or b == c or b == d:
            return
        mk = self.mk
        if not (a in mk or b in mk or c in mk or d in mk):
            return
        if self.c._pair_cross(self.F, a, b, f1, c, d, f2):
            self.cross.setdefault(i, set()).add(j)
            self.cross.setdefault(j, set()).add(i)

    def bad(self, changed=()):
        """Moving keys in a broken face, a too-short edge or a crossing, after the keys in `changed` moved."""
        if changed:
            faces, eds = set(), set()
            for k in changed:
                faces.update(self.key_faces.get(k, ()))
                eds.update(self.key_edges.get(k, ()))
            for fi in faces:
                if self._face_ok(fi):
                    self.bad_faces.discard(fi)
                else:
                    self.bad_faces.add(fi)
            for idx in eds:
                self._edge_len(idx)
                self._remove(idx)
            for idx in eds:
                self._insert(idx)
            done = set()
            g = self.grid
            for idx in eds:
                for ck in self.cells[idx]:
                    for j in g.get(ck, ()):
                        if j == idx:
                            continue
                        pk = (idx, j) if idx < j else (j, idx)
                        if pk in done:
                            continue
                        done.add(pk)
                        if j in self.cross.get(idx, ()):
                            continue
                        self._test(idx, j)
        mk = self.mk
        bad = set()
        for fi in self.bad_faces:
            bad.update(k for k in self.fks[fi] if k in mk)
        for idx in self.short:
            a, b, _fi = self.el[idx]
            bad.update(k for k in (a, b) if k in mk)
        for i, js in self.cross.items():
            a, b, _fi = self.el[i]
            bad.update(k for k in (a, b) if k in mk)
        return bad


# ---------------------------------------------------------------------------------------------------------------
# Spread: 1:1 inner loop, squeezed rounded corners become proportional fillets
# ---------------------------------------------------------------------------------------------------------------

def _inner_loops(bm, mset, src, faces=None):
    """Ordered inner loops: cycles of moved vertices linked through their rim quads (src a, src b, b, a).
    Loops that aren't simple cycles (a boundary vertex used twice...) are left out.
    `faces`: the faces touching a moved vertex, in index order (a rim quad always does), else all faces."""
    adj = {}
    for f in (bm.faces if faces is None else faces):
        if len(f.verts) != 4:
            continue
        idx = [v.index for v in f.verts]
        mv = [i for i in idx if i in mset]
        if len(mv) != 2:
            continue
        a, b = mv
        sa, sb = src.get(a), src.get(b)
        if sa is None or sb is None or {i for i in idx if i not in mset} != {sa, sb}:
            continue
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    loops, seen = [], set()
    for i in adj:
        if i in seen or len(adj[i]) != 2:
            continue
        loop, prev, cur, ok = [i], None, i, True
        seen.add(i)
        while True:
            if len(adj.get(cur, ())) != 2:
                ok = False
                break
            nx = sorted(x for x in adj[cur] if x != prev)
            n = nx[0]
            if n == i:
                break
            if n in seen:
                ok = False
                break
            loop.append(n)
            seen.add(n)
            prev, cur = cur, n
        if ok and len(loop) >= 3:
            loops.append(loop)
    return loops


def _rot(v, a):
    c, s = cos(a), sin(a)
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c)


def _spread_runs(loop, P0, Q, B, vnorm, link, k):
    """Runs of one loop to lay on fillets, and the new points of their vertices.
    loop: ordered moved vertices; P0: their start points (the outer loop); Q: their inner points so far;
    B: Blender's move vectors (they tell the inside); link[i]: edge i (vertex i -> i+1) folded or merged, so it
    must lie inside a run; k: inner radius / outer radius. Returns ([(members, {vertex: Vector})], failed runs)."""
    n = len(loop)
    p = [P0[m] for m in loop]
    q = [Q[m] for m in loop]
    N = []
    for i, m in enumerate(loop):
        # the surface normal from the loop's own tangent and Blender's (in-surface) move: walls of a depth inset
        # don't tilt it, and the inside is always on the left
        nn = (p[(i + 1) % n] - p[i - 1]).cross(B[m])
        vn = vnorm.get(m, Vector((0, 0, 1)))
        if nn.length < 1e-9 * max(B[m].length * (p[(i + 1) % n] - p[i - 1]).length, 1e-30):
            nn = vn
        N.append(nn.normalized() if nn.length > 0 else Vector((0, 0, 1)))
    sg = 0.0                     # + when the inside (where the vertices move) is on the left of the loop
    for i in range(n):
        sg += N[i].dot((p[(i + 1) % n] - p[i - 1]).cross(B[loop[i]]))
    sg = 1.0 if sg >= 0 else -1.0
    el = [(p[(i + 1) % n] - p[i]).length for i in range(n)]         # edge i: vertex i -> i+1
    tl = [(q[i] - p[i]).length for i in range(n)]
    alpha, rad = [0.0] * n, [float("inf")] * n
    for i in range(n):
        e1, e2 = p[i] - p[i - 1], p[(i + 1) % n] - p[i]
        e1 = e1 - N[i] * e1.dot(N[i])
        e2 = e2 - N[i] * e2.dot(N[i])
        if e1.length < 1e-15 or e2.length < 1e-15:
            continue
        a = sg * atan2(N[i].dot(e1.cross(e2)), e1.dot(e2))
        alpha[i] = a
        if a > 1e-9:
            rad[i] = min(e1.length, e2.length) / (2.0 * tan(0.5 * a))
    teff = sorted(tl)[n // 2]
    flag = [link[i - 1] or link[i] or
            (0.0 < alpha[i] <= CURVE_TURN and rad[i] * (1.0 - k) < max(tl[i], 0.5 * teff)) for i in range(n)]
    if not any(flag):
        return [], 0

    def linked(i):
        j = (i + 1) % n
        if not (flag[i] and flag[j]):
            return False
        if link[i]:
            return True
        return el[i] <= 3.0 * max(min(el[i - 1], el[j]), 1e-12)     # a long edge between two corners: apart

    lk = [linked(i) for i in range(n)]
    if all(lk):
        return [], (1 if any(link) else 0)     # the whole loop is one squeezed curve: nothing to anchor to
    start = next(i for i in range(n) if not lk[i - 1])
    runs, cur = [], []
    for idx in [(start + t) % n for t in range(n)]:
        if not flag[idx] or (cur and not lk[cur[-1]]):
            if len(cur) >= 2:
                runs.append(cur)
            cur = [idx] if flag[idx] else []
            continue
        cur.append(idx)
    if len(cur) >= 2:
        runs.append(cur)
    failed = 0
    for i in range(n):          # a folded/merged edge no run can hold: this loop can't be made 1:1 here
        if link[i] and not any(i in r and (i + 1) % n in r for r in runs):
            failed += 1
    owner = {}
    for ri, r in enumerate(runs):
        for idx in r:
            owner[idx] = ri
    geo = {}
    for ri, r in enumerate(runs):
        g = _run_geo(ri, r, n, p, q, N, el, alpha, sg, k, owner)
        if g is None:
            failed += 1
            for idx in r:
                if owner.get(idx) == ri:
                    owner[idx] = -1          # blocks its neighbours like a sharp corner
            continue
        geo[ri] = g
    out = []
    for ri, g in geo.items():
        tau = g["r"] * tan(0.5 * g["th"])
        for side in ("a", "b"):
            nb = g[side]
            o = owner.get(nb)
            if o is not None and o != ri and o in geo:
                tau = min(tau, 0.48 * (g["X3"] - geo[o]["X3"]).length)       # two fillets share this edge
            elif o is not None or abs(alpha[nb]) > CURVE_TURN:
                tau = min(tau, g["lam_" + side] - g["gap"])                  # a sharp corner stays put
        if tau <= 0:
            failed += 1
            continue
        g["tau"] = tau
        g["r"] = tau / tan(0.5 * g["th"])
        pos = _lay_run(g, p, q, el, alpha, sg, loop)
        if pos is None:
            failed += 1
            continue
        out.append(([loop[i] for i in g["run"]], pos))
    return out, failed


def _run_geo(ri, seed, n, p, q, N, el, alpha, sg, k, owner):
    """Frame, offset lines, corner point and fillet radius of a run; free straight neighbours inside the
    fillet's reach join it (the radius comes from the curved seed only)."""
    run = list(seed)
    S = sum(el[run[t]] for t in range(len(run) - 1))
    turn = sum(alpha[i] for i in run) - 0.5 * (alpha[run[0]] + alpha[run[-1]])
    Rc = S / turn if turn > 1e-6 else S / max(sum(alpha[i] for i in run), 1e-6)
    r = k * Rc
    Nn = Vector((0.0, 0.0, 0.0))
    for i in run:
        Nn += N[i]
    if Nn.length < 1e-12:
        return None
    Nn.normalize()
    ex, ey = _basis(Nn)
    O = sum((q[i] for i in run), Vector()) / len(run)

    def to2(v):
        d = v - O
        return (d.dot(ex), d.dot(ey))

    def perp(d):
        return (-sg * d[1], sg * d[0])

    for _grow in range(n):
        a, b = (run[0] - 1) % n, (run[-1] + 1) % n
        if a == b or a in run or b in run or len(run) >= n - 1:
            return None
        pa, pi, pj, pb = to2(p[a]), to2(p[run[0]]), to2(p[run[-1]]), to2(p[b])
        qa, qb = to2(q[a]), to2(q[b])
        din = (pi[0] - pa[0], pi[1] - pa[1])
        dout = (pb[0] - pj[0], pb[1] - pj[1])
        li, lo = sqrt(din[0] ** 2 + din[1] ** 2), sqrt(dout[0] ** 2 + dout[1] ** 2)
        if li < 1e-15 or lo < 1e-15:
            return None
        din, dout = (din[0] / li, din[1] / li), (dout[0] / lo, dout[1] / lo)
        nin, nout = perp(din), perp(dout)
        # offset lines through the neighbours' own inner points (their real distance: caps, uneven...)
        dist_in = (qa[0] - pa[0]) * nin[0] + (qa[1] - pa[1]) * nin[1]
        dist_out = (qb[0] - pb[0]) * nout[0] + (qb[1] - pb[1]) * nout[1]
        A = (pa[0] + dist_in * nin[0], pa[1] + dist_in * nin[1])
        Bp = (pb[0] + dist_out * nout[0], pb[1] + dist_out * nout[1])
        cr = din[0] * dout[1] - din[1] * dout[0]
        th = sg * atan2(cr, din[0] * dout[0] + din[1] * dout[1])
        if th < 0.05 or th > radians(160.0):
            return None
        s_ = ((Bp[0] - A[0]) * dout[1] - (Bp[1] - A[1]) * dout[0]) / cr
        X = (A[0] + s_ * din[0], A[1] + s_ * din[1])
        tau = r * tan(0.5 * th)
        lam_a = -((qa[0] - X[0]) * din[0] + (qa[1] - X[1]) * din[1])      # > 0: before the corner
        lam_b = (qb[0] - X[0]) * dout[0] + (qb[1] - X[1]) * dout[1]       # > 0: after it
        gap = 0.25 * (r * th) / (len(run) + 1)
        grew = False
        for side, lam in (("a", lam_a), ("b", lam_b)):
            if lam >= tau + gap:
                continue
            nb = a if side == "a" else b
            if owner.get(nb) is None and abs(alpha[nb]) <= CURVE_TURN:
                if side == "a":
                    run.insert(0, a)
                else:
                    run.append(b)
                owner[nb] = ri
                grew = True
                break
        if not grew:
            break
    else:
        return None
    return dict(run=run, a=a, b=b, O=O, Nn=Nn, ex=ex, ey=ey, din=din, dout=dout, X=X, th=th, r=r,
                lam_a=lam_a, lam_b=lam_b, gap=gap, X3=O + ex * X[0] + ey * X[1])


def _lay_run(g, p, q, el, alpha, sg, loop):
    """Points of a run's vertices on its fillet: half their turning angle, half their arc length."""
    run, th, r, tau = g["run"], g["th"], g["r"], g["tau"]
    if r <= 0:
        return None
    m = len(run)
    tot = sum(max(alpha[i], 0.0) for i in run)
    cum, ua = 0.0, []
    for i in run:
        ai = max(alpha[i], 0.0)
        ua.append((cum + 0.5 * ai) / tot if tot > 1e-12 else 0.5)
        cum += ai
    lens = [0.0]
    for t in range(m - 1):
        lens.append(lens[-1] + el[run[t]])
    Sall = lens[-1]
    h = 0.5 * Sall / max(m - 1, 1)
    ul = [(c + h) / (Sall + 2 * h) if Sall > 1e-15 else (t + 1) / (m + 1) for t, c in enumerate(lens)]
    u = [0.5 * (x + y) for x, y in zip(ua, ul)]
    gu = 0.35 / (m + 1)                     # inner spacing never under 35 % of an even split
    for t in range(m):
        lo = (gu * 0.5) if t == 0 else u[t - 1] + gu
        u[t] = max(u[t], lo)
    hi = 1.0 - 0.5 * gu
    if u[-1] > hi:                          # pushed past the end: squeeze back into [u0, hi]
        u0, u1 = u[0], u[-1]
        if u0 >= hi:
            return None
        u = [u0 + (x - u0) * (hi - u0) / (u1 - u0) if u1 > u0 else u0 for x in u]
    X, din = g["X"], g["din"]
    T1 = (X[0] - tau * din[0], X[1] - tau * din[1])
    nc = (-sg * din[1], sg * din[0])
    C = (T1[0] + r * nc[0], T1[1] + r * nc[1])
    v0 = (T1[0] - C[0], T1[1] - C[1])
    O, Nn, ex, ey = g["O"], g["Nn"], g["ex"], g["ey"]
    ha = (q[g["a"]] - O).dot(Nn)
    hb = (q[g["b"]] - O).dot(Nn)
    pos = {}
    for t, i in enumerate(run):
        w = _rot(v0, sg * u[t] * th)
        pos[loop[i]] = O + ex * (C[0] + w[0]) + ey * (C[1] + w[1]) + Nn * (ha + (hb - ha) * u[t])
    return pos


# ---------------------------------------------------------------------------------------------------------------
# public: inset on a bmesh
# ---------------------------------------------------------------------------------------------------------------

def _micro_spread(lp, Qc, P0, root, f):
    """Last resort before welding: each merge group of the Collapse loop is spread along the two Collapse edges at
    its point, over a fraction f of their lengths (never more than the group's own outer length)."""
    n = len(lp)
    roots = [root[i] for i in lp]
    if len(set(roots)) < 3:
        return None
    start = next(t for t in range(n) if roots[t] != roots[t - 1])
    order = [(start + t) % n for t in range(n)]
    groups, cur = [], [order[0]]
    for t in order[1:]:
        if roots[t] == roots[cur[-1]]:
            cur.append(t)
        else:
            groups.append(cur)
            cur = [t]
    groups.append(cur)
    pos = {}
    for gi, g in enumerate(groups):
        if len(g) < 2:
            continue
        X = Qc[lp[g[0]]]
        qa = Qc[lp[groups[gi - 1][-1]]]
        qb = Qc[lp[groups[(gi + 1) % len(groups)][0]]]
        da, db = (X - qa).length, (qb - X).length
        if da < 1e-12 or db < 1e-12:
            return None
        S = sum((P0[lp[g[t + 1]]] - P0[lp[g[t]]]).length for t in range(len(g) - 1))
        tau = min(f * da, f * db, 0.5 * S) if S > 0 else min(f * da, f * db)
        A = X + (qa - X) * (tau / da)
        Bq = X + (qb - X) * (tau / db)
        m = len(g)
        for t, idx in enumerate(g):
            u = (t + 1) / (m + 1) * 2.0          # 0..2 along A -> X -> B
            pos[lp[idx]] = A.lerp(X, u) if u <= 1.0 else X.lerp(Bq, u - 1.0)
    return pos or None


def _uv_fits(bm, faces):
    """Per selected face and UV map: the affine map (face plane -> UV) that fits its corners, if it fits well
    (a planar face unwrapped without distortion). Spread moves inner vertices a long way: their UVs follow it."""
    fits = {}
    layers = list(bm.loops.layers.uv.values())
    if not layers:
        return fits
    for f in faces:
        if len(f.verts) < 3:
            continue
        n = f.normal if f.normal.length > 0.5 else _newell([v.co for v in f.verts]).normalized()
        ex, ey = _basis(n)
        o = f.calc_center_median()
        xy = [((l.vert.co - o).dot(ex), (l.vert.co - o).dot(ey)) for l in f.loops]
        sxx = sum(x * x for x, y in xy)
        sxy = sum(x * y for x, y in xy)
        syy = sum(y * y for x, y in xy)
        det = sxx * syy - sxy * sxy
        if abs(det) < 1e-24:
            continue
        mx = sum(x for x, y in xy) / len(xy)
        my = sum(y for x, y in xy) / len(xy)
        per = []
        for lay in layers:
            uv = [l[lay].uv.copy() for l in f.loops]
            mu = sum((u for u in uv), Vector((0.0, 0.0))) / len(uv)
            coef = []
            for c in range(2):
                bx = sum(x * (u[c] - mu[c]) for (x, y), u in zip(xy, uv))
                by = sum(y * (u[c] - mu[c]) for (x, y), u in zip(xy, uv))
                coef.append(((bx * syy - by * sxy) / det, (by * sxx - bx * sxy) / det))
            err = max(abs(mu[c] + coef[c][0] * (x - mx) + coef[c][1] * (y - my) - u[c])
                      for (x, y), u in zip(xy, uv) for c in range(2))
            span = max(max(u[c] for u in uv) - min(u[c] for u in uv) for c in range(2))
            per.append((lay, mu, coef) if err <= 1e-3 * max(span, 1e-9) else None)
        fits[f] = (o, ex, ey, mx, my, per)
    return fits


def _uv_apply(bm, v, fits):
    """New UVs of a moved inner vertex from the affine map of the inner face it belongs to."""
    if not fits:
        return
    own = [f for f in v.link_faces if f in fits]
    if not own:
        return
    for l in v.link_loops:
        f = l.face if l.face in fits else own[0]
        o, ex, ey, mx, my, per = fits[f]
        x, y = (v.co - o).dot(ex) - mx, (v.co - o).dot(ey) - my
        for item in per:
            if item is None:
                continue
            lay, mu, coef = item
            l[lay].uv = (mu[0] + coef[0][0] * x + coef[0][1] * y, mu[1] + coef[1][0] * x + coef[1][1] * y)


def _flat_check(check, faces, Pt0, P0, lift):
    """A depth inset checked from above: every vertex's depth offset (its start point minus where it was before
    the inset) is taken out, so the strip is checked flat (the walls of a clean flat strip can't cross), with face
    planes from the flattened barely-inset copy."""
    def flat(i, co):
        d = lift.get(i)
        return co - d if d is not None else co
    fn = []
    for fi, idx in enumerate(faces):
        nn = _newell([flat(i, Pt0[i]) for i in idx])
        fn.append(nn.normalized() if nn.length > 0 else check.fnorm[fi])
    return _Check(faces, fn, check.size), flat


def _spread(bm, moving, mset, src, comp, skip, caps, front, F, P0, B, vnorm, check, vkey, st, flat=None,
            levels=None, near=None):
    """New inner points {vertex: Vector} (no merges) for the loops that could be spread cleanly.
    Each loop is tried from its even offset (Blender's points, squeezed corners on fillets) with a shrinking
    fillet radius, then from the Collapse points; a loop where nothing is clean keeps Collapse.
    front=None: the pass before any wavefront (F holds Blender's points, nothing is merged)."""
    loops = _inner_loops(bm, mset, src, near)
    root = {i: front.find(i) for i in moving} if front is not None else {i: i for i in moving}
    members = front.members if front is not None else {}
    Qc = {i: F[root[i]] for i in moving if comp[i] not in skip}
    Qb = {i: P0[i] + B[i] * min(caps.get(comp[i], 1.0), 1.0) for i in moving if comp[i] not in skip}
    mk = {vkey(i) for i in moving if comp[i] not in skip}
    todo = [lp for lp in loops if all(i in Qc for i in lp)]
    spread, nruns, failed = {}, 0, 0
    if levels is None:
        levels = [("even", SPREAD_K), ("even", SPREAD_K * 0.55), ("even", SPREAD_K * 0.3),
                  ("collapse", SPREAD_K), ("collapse", SPREAD_K * 0.4),
                  ("micro", 0.3), ("micro", 0.1), ("micro", 0.03)]
    for lv, (src_kind, k) in enumerate(levels):
        if not todo:
            break
        cand = []                                  # (loop, {vertex: point}, runs)
        for lp in todo:
            n = len(lp)
            if src_kind == "micro":
                pos = _micro_spread(lp, Qc, P0, root, k)
                cand.append((lp, pos, 0))
                continue
            if src_kind == "even":
                Q = Qb
                link = [(Q[lp[(i + 1) % n]] - Q[lp[i]]).dot(P0[lp[(i + 1) % n]] - P0[lp[i]]) <=
                        0.02 * (P0[lp[(i + 1) % n]] - P0[lp[i]]).length_squared for i in range(n)]
            else:
                Q = Qc
                link = [root[lp[i]] == root[lp[(i + 1) % n]] for i in range(n)]
            runs, fl = _spread_runs(lp, P0, Q, B, vnorm, link, k)
            if fl or not runs:
                if not any(link) and not runs:
                    continue                       # nothing squeezed: the loop keeps its points
                cand.append((lp, None, 0))
                continue
            pos = {i: Q[i] for i in lp} if src_kind == "even" else {}
            for mem, pp in runs:
                pos.update(pp)
            if src_kind == "collapse":             # only whole merge groups may be split
                ms = set(pos)
                if not all(set(members.get(root[i], [i])) <= ms for i in ms):
                    cand.append((lp, None, 0))
                    continue
            cand.append((lp, pos, len(runs)))
        trial = dict(spread)
        for _lp, pos, _n in cand:
            if pos:
                trial.update(pos)

        def key(v, _t=trial):
            return v if v in _t else vkey(v)

        F2 = dict(F)
        F2.update(trial)
        if flat is not None:
            F2 = {i: flat(i, co) for i, co in F2.items()}
        bad = check.bad(key, F2, mk | set(trial)) if trial else set()
        nxt = []
        for lp, pos, nr in cand:
            if pos and not any(i in bad for i in pos):
                spread.update(pos)
                nruns += nr
            else:
                nxt.append(lp)
        todo = nxt
    failed = len(todo)
    st.update(spread_runs=st.get("spread_runs", 0) + nruns, spread_failed=failed)
    return spread


def _bounds(*point_lists):
    """(min, max) corners of the box of all the points (Vectors) given, as Vectors (numpy when it's there)."""
    from itertools import chain
    pts = chain.from_iterable(point_lists)
    try:
        import numpy as np
    except ImportError:
        pts = [tuple(p) for p in pts]
        return (Vector([min(p[i] for p in pts) for i in range(3)]), Vector([max(p[i] for p in pts) for i in range(3)]))
    a = np.fromiter(chain.from_iterable(pts), dtype=np.float64).reshape(-1, 3)
    return Vector(a.min(axis=0).tolist()), Vector(a.max(axis=0).tolist())


def _near_verts(target, faces, sel_verts):
    """The caller's vertices an inset of `faces` can have given an id to: the selection's vertices and the new
    ones (each joined to its source by a rim face), in the caller's order (as iterating `target.verts`)."""
    vs = set(sel_verts)
    for v in sel_verts:
        if v.is_valid:
            for f in v.link_faces:
                vs.update(f.verts)
    for f in faces:
        if f.is_valid:
            vs.update(f.verts)
    vs = [v for v in vs if v.is_valid]
    target.verts.index_update()
    vs.sort(key=lambda v: v.index)
    return vs


class _NoFront:
    """Stands in for the wavefront when Spread laid every loop straight from the even offset."""
    merges = freezes = 0

    def __init__(self):
        self.members = {}

    def find(self, i):
        return i

    def key(self, i):
        return i


def inset_bm(bm, faces, thickness, depth=0.0, individual=False, outset=False, even=True, relative=False,
             boundary=True, mode='SPREAD', stats=None):
    """Inset `faces` of `bm` without self-intersections. Returns the inner faces (the original faces, now inset).
    mode: 'SPREAD' (default, 1:1 strip, rounded corners kept proportional), 'COLLAPSE' or 'CLAMP'.
    `stats` (a dict) gets: merges (wavefront merges), welded (vertices really welded in the result), freezes,
    clamped (vertices pulled back), scale (global fallback factor), spread_runs / spread_failed (Spread)."""
    faces = [f for f in faces if f.is_valid]
    if not faces:
        return []
    if individual:
        outset = False
    bm.normal_update()
    T = abs(float(thickness))
    bm.faces.index_update()
    fsel = {f.index for f in faces}
    lay = bm.faces.layers.int.get("_si_inner")
    fresh = lay is None
    if fresh:
        lay = bm.faces.layers.int.new("_si_inner")     # a new layer is all 0: only the selection to mark
    vlay = bm.verts.layers.int.get("_si_vid")
    vfresh = vlay is None
    if vfresh:
        vlay = bm.verts.layers.int.new("_si_vid")
    bm.faces.ensure_lookup_table()          # a new layer re-allocates the elements: take them again
    faces = [bm.faces[i] for i in sorted(fsel)]
    if fresh:
        for f in faces:
            f[lay] = 1
    else:
        for f in bm.faces:
            f[lay] = 1 if f.index in fsel else 0
    # new vertices copy their source's id: used to match copies. Only the selection's vertices are copied, so
    # only they need one (a new layer is all 0; the ids are the same as numbering every vertex)
    if vfresh:
        bm.verts.index_update()
        for v in {v for f in faces for v in f.verts}:
            v[vlay] = v.index + 1
    else:
        for i, v in enumerate(bm.verts):
            v[vlay] = i + 1
    # (only the selection's vertices can move or be copied: the other start points are never asked for)
    orig_co = ({v[vlay]: v.co.copy() for f in faces for v in f.verts} if mode == 'SPREAD' and depth else {})
    target = bm

    def _inner(work=None, welded=False):
        if work is not None and work is not target:
            work.free()
        target.faces.index_update()
        lay2 = target.faces.layers.int.get("_si_inner")
        if lay2 is None:
            keep = []
        elif welded:
            keep = [f.index for f in target.faces if f[lay2] == 1]
        else:
            # no weld: the marked faces are the selected ones (Blender's inset keeps them as its inner faces,
            # and the rim faces it adds were cleared), in index order as a scan would list them
            keep = sorted(f.index for f in faces if f.is_valid and f[lay2] == 1)
        if lay2 is not None:
            target.faces.layers.int.remove(lay2)
        vl = target.verts.layers.int.get("_si_vid")
        if vl is not None:
            target.verts.layers.int.remove(vl)
        target.faces.ensure_lookup_table()
        target.verts.index_update()
        return [target.faces[i] for i in keep]

    if T < 1e-12:
        _run_blender(bm, faces, T, depth, individual, outset, even, relative, boundary)
        return _inner()

    bm.verts.index_update()
    bm.faces.index_update()
    bm.faces.ensure_lookup_table()
    fidx = [f.index for f in faces]
    sel_verts = {v for f in faces for v in f.verts}
    n0 = len(bm.verts)
    # Blender's inset moves only the selection's vertices and the new ones it adds (appended after the n0 old
    # ones in the fresh copies below): the only vertices that can move. Everything is worked out around them.
    region_idx = sorted({v.index for v in sel_verts})
    lo = Vector([min(v.co[i] for v in sel_verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in sel_verts) for i in range(3)])
    size = max((hi - lo).length, 1e-6)
    # smallest gap a stopped loop may leave (and smallest ring worth making), from the size of the whole part:
    # a loop that would shrink to a point stops at least this far before it, so insets chained on the same face
    # don't shrink it geometrically down to zero-length edges and zero-area faces (a History rebuild then
    # can't tell those faces apart); a loop that can't keep both its ring and its gap is left as it was
    # (only the wavefront needs it: worked out the first time it's asked, from the worked copy's untouched
    # vertices and the selection's vertices as they were before the inset)
    sel_co = [v.co.copy() for v in sel_verts]
    region_set = set(region_idx)
    gmin_box = []

    def _gmin():
        if not gmin_box:
            from itertools import islice
            old = (v.co for v in islice(bm.verts, n0) if v.index not in region_set)
            pl, ph = _bounds(old, sel_co)
            gmin_box.append(max((ph - pl).length, size) * 1e-4)
        return gmin_box[0]
    elen = [e.calc_length() for f in faces for e in f.edges]
    elen = sorted(x for x in elen if x > 0) or [size]
    t0 = min(0.01 * T, 1e-3 * elen[len(elen) // 2], 0.5 * T)
    t0 = max(t0, T * 1e-5)

    # Both runs on fresh copies: a copy is compact, so the two results list their elements in the same order
    # (running on `bm` itself could reuse freed slots and shuffle the order). The result is written back at the end.
    cp = target.copy()
    cp.faces.ensure_lookup_table()
    _run_blender(cp, [cp.faces[i] for i in fidx], t0, depth, individual, outset, even, relative, boundary)
    bm = target.copy()
    bm.faces.ensure_lookup_table()
    _run_blender(bm, [bm.faces[i] for i in fidx], T, depth, individual, outset, even, relative, boundary)
    # the same inset on the caller's bmesh (keeps every layer: UVs, shape keys...); matched to `bm` at the end
    uvfit = _uv_fits(target, faces) if mode == 'SPREAD' else {}
    vl0 = target.verts.layers.int.get("_si_vid")
    region_co = {v[vl0]: v.co.copy() for f in faces for v in f.verts} if (mode == 'SPREAD' and not individual) else {}
    _run_blender(target, faces, T, depth, individual, outset, even, relative, boundary)
    bm.verts.index_update()
    bm.faces.index_update()
    cp.verts.index_update()
    cp.faces.index_update()
    if len(cp.verts) != len(bm.verts) or len(cp.faces) != len(bm.faces):
        cp.free()
        return _inner(bm)         # shouldn't happen: keep Blender's result
    cp.verts.ensure_lookup_table()
    bm.verts.ensure_lookup_table()
    k = t0 / T
    kk = k / (1.0 - k)
    cpv, bmv = cp.verts, bm.verts
    Pt0, P1, P0 = {}, {}, {}

    def _take(i):
        # barely-inset point, Blender's point and the start point extrapolated from both (as Blender's move)
        a = cpv[i].co.copy()
        b = bmv[i].co.copy()
        Pt0[i] = a
        P1[i] = b
        P0[i] = a - (b - a) * kk

    cand = region_idx + list(range(n0, len(bmv)))
    for i in cand:
        _take(i)
    eps_move = size * 1e-7
    moving = [i for i in cand if (P1[i] - P0[i]).length > eps_move]
    if not moving:
        cp.free()
        return _inner(bm)
    mset = set(moving)

    # faces touching moved vertices; reference normals from the barely-inset copy (all valid there)
    faces_l, fnorm, faces_of = [], [], {}
    cp.faces.ensure_lookup_table()
    bm.verts.ensure_lookup_table()
    near = {f.index: f for i in moving for f in bm.verts[i].link_faces}     # (in index order, as bm.faces)
    near_faces = [near[fx] for fx in sorted(near)]
    for f in near_faces:
        idx = [v.index for v in f.verts]
        for i in idx:
            if i not in Pt0:
                _take(i)
        n = _newell([Pt0[i] for i in idx])
        if n.length < 1e-20:
            n = cp.faces[f.index].normal.copy()
        fi = len(faces_l)
        faces_l.append(idx)
        fnorm.append(n.normalized() if n.length > 0 else Vector((0, 0, 1)))
        for i in idx:
            if i in mset:
                faces_of.setdefault(i, []).append(fi)
    # also the one-ring faces of the static vertices next to moved ones (catch crossings into neighbours)
    ring = set()
    bm.verts.ensure_lookup_table()
    for i in moving:
        for f in bm.verts[i].link_faces:
            for v in f.verts:
                if v.index not in mset:
                    ring.add(v.index)
    have = {tuple(f) for f in faces_l}
    for i in ring:
        for f in bm.verts[i].link_faces:
            idx = tuple(v.index for v in f.verts)
            if idx in have:
                continue
            have.add(idx)
            for j in idx:
                if j not in Pt0:
                    _take(j)
            n = _newell([Pt0[j] for j in idx])
            faces_l.append(list(idx))
            fnorm.append(n.normalized() if n.length > 0 else Vector((0, 0, 1)))
    cp.free()
    # the vertices the checks, the wavefront and Spread ever look at: the faces around the move (all taken above)
    U = sorted(Pt0)

    nbrs = {i: [] for i in moving}
    bm.edges.index_update()
    near_e = {e.index: e for i in moving for e in bm.verts[i].link_edges}
    for ex in sorted(near_e):
        e = near_e[ex]
        a, b = e.verts[0].index, e.verts[1].index
        if a in mset and b in mset:
            nbrs[a].append(b)
            nbrs[b].append(a)
    vnorm = {}
    for i in moving:
        n = Vector((0.0, 0.0, 0.0))
        for fi in faces_of.get(i, ()):
            n += fnorm[fi]
        vnorm[i] = n.normalized() if n.length > 1e-12 else Vector((0, 0, 1))

    # components of the moving front (one per inner loop): each can be stopped on its own
    comp = {}
    for i in moving:
        if i in comp:
            continue
        stack = [i]
        comp[i] = i
        while stack:
            a = stack.pop()
            for b in nbrs[a]:
                if b not in comp:
                    comp[b] = i
                    stack.append(b)

    # each new vertex's source (the original it was copied from: same id, not moved); a loop can be left
    # un-inset (its new vertices welded back onto their sources) only if every new vertex has one
    vl_w = bm.verts.layers.int.get("_si_vid")
    src_of_id = {bm.verts[i][vl_w]: i for i in cand if i not in mset}      # (sources: selection's vertices)
    src = {i: src_of_id.get(bm.verts[i][vl_w]) for i in moving}
    skippable = {comp[i] for i in moving}
    for i in moving:
        if src[i] is None:
            skippable.discard(comp[i])

    check = _Check(faces_l, fnorm, size)
    st = stats if stats is not None else {}
    chk, flat = check, None
    if mode == 'SPREAD' and abs(depth) > 1e-12:
        vl_f = bm.verts.layers.int.get("_si_vid")
        lift = {}
        for i in U:
            o = orig_co.get(bm.verts[i][vl_f])
            if o is not None and (P0[i] - o).length > size * 1e-7:
                lift[i] = P0[i] - o
        chk, flat = _flat_check(check, faces_l, Pt0, P0, lift)
    B = {i: P1[i] - P0[i] for i in U}
    pre = None
    if mode == 'SPREAD':
        # first straight from the even offset (Blender's points + fillets): no wavefront needed when it's clean
        Fb = {i: (P1[i] if i in mset else P0[i]) for i in U}
        stp = {}
        sp = _spread(bm, moving, mset, src, comp, set(), {}, None, Fb, P0, B, vnorm, chk, lambda v: v, stp, flat,
                     levels=[("even", SPREAD_K), ("even", SPREAD_K * 0.55), ("even", SPREAD_K * 0.3)],
                     near=near_faces)
        if not stp.get("spread_failed"):
            Fb.update(sp)
            Fc = {i: flat(i, co) for i, co in Fb.items()} if flat is not None else Fb
            if not chk.bad(lambda v: v, Fc, mset):
                pre = (sp, Fb, stp.get("spread_runs", 0))
    caps = {}
    F = None
    front = None
    clamped = set()
    clean = False
    skip = set()
    for _attempt in range(0 if pre else 24):
        front = _Front(moving, P0, B, nbrs, faces_l, faces_of, dict(vnorm),
                       'COLLAPSE' if mode == 'SPREAD' else mode, comp, caps)
        front.eps_len = size * 1e-6
        front.run()
        if front.blocked:
            # an inner face would shrink to a point/line: stop that loop at 92 % of that moment, run again
            changed = False
            for c, tb in front.blocked.items():
                gmin = _gmin()
                new = min(0.92 * tb, tb - 2.0 * gmin / T)
                if new * T < gmin and c in skippable:
                    new = 0.0                     # no room for a ring and a gap: leave this loop as it is
                new = max(new, 0.0)
                if new < caps.get(c, 1.0) - 1e-9:
                    caps[c] = new
                    changed = True
            if changed:
                continue
        skip = {c for c, v in caps.items() if v <= 0.0 and c in skippable}
        end = {g: t for g, t in front.end.items() if comp.get(g) not in skip}
        roots = list(end)
        F = {i: P0[i] for i in U if i not in mset}

        def vkey(v, _k=front.key, _skip=skip):
            # a skipped loop's new vertices stand for their sources: its ring faces vanish, its faces are the old ones
            return src[v] if v in mset and comp[v] in _skip else _k(v)

        def place(g):
            F[g] = front.pos(g, end[g])

        for g in roots:
            place(g)
        rset = set(roots)
        clamped = set()
        stuck_set = set()
        sess = check.session(vkey, F, rset)
        moved = ()
        for _pass in range(60):
            bad = sess.bad(moved)
            if not bad:
                clean = True
                break
            moved = set()
            for g in bad:
                span = end[g] - front.ts[g]
                if span <= 1e-4:
                    stuck_set.add(g)
                    continue
                end[g] = front.ts[g] + span * 0.75
                clamped.add(g)
                place(g)
                moved.add(g)
            if stuck_set and _pass > 30:
                break
            if not moved:
                break               # only stuck vertices are left: the next passes would see exactly the same
        if clean:
            break
        # couldn't be cleaned by pulling single vertices back (they merged already): stop those loops earlier
        for c in {comp.get(g) for g in (stuck_set or bad)}:
            caps[c] = caps.get(c, 1.0) * 0.7
            if caps[c] * T < _gmin() and c in skippable:
                caps[c] = 0.0
    if pre:
        front, clean = _NoFront(), True
        F = pre[1]
    scale = min(caps.values()) if caps else 1.0
    st.update(merges=front.merges, freezes=front.freezes, clamped=len(clamped), scale=scale,
              clean=bool(clean), skipped=len(skip))

    # Spread: every vertex its own inner point again; squeezed rounded corners become proportional fillets
    spread = {}
    if pre:
        spread = pre[0]
        st.update(spread_runs=pre[2], spread_failed=0)
    elif mode == 'SPREAD' and clean:
        spread = _spread(bm, moving, mset, src, comp, skip, caps, front, F, P0, B, vnorm, chk, vkey, st, flat,
                         near=near_faces)
    welded = 0
    for g, mem in front.members.items():
        if len(mem) > 1 and front.find(g) == g and comp[g] not in skip and g not in spread:
            welded += len(mem) - 1
    st["welded"] = welded

    # match the caller's vertices to the worked copy (same inset: same points and ids, maybe another order)
    from mathutils.kdtree import KDTree
    bm.verts.ensure_lookup_table()
    vl_c = bm.verts.layers.int.get("_si_vid")
    vl_t = target.verts.layers.int.get("_si_vid")
    need = set(moving) | {src[i] for i in moving if comp[i] in skip}
    # only vertices sharing an id with a needed one can be its match (new vertices copy their source's id)
    need_ids = {bm.verts[i][vl_c] for i in need}
    cand_v = [i for i in cand if bm.verts[i][vl_c] in need_ids]           # (ids only on these: see above)
    kd = KDTree(len(cand_v))
    for i in cand_v:
        kd.insert(bm.verts[i].co, i)
    kd.balance()
    tmap = {}
    used = set()
    tol = size * 1e-6
    for tv in _near_verts(target, faces, sel_verts):
        if tv[vl_t] not in need_ids:
            continue
        cands = kd.find_range(tv.co, tol)
        if not cands:
            continue
        cands.sort(key=lambda c: c[2])
        pick = None
        for co, i, d in cands:
            if i not in used and bm.verts[i][vl_c] == tv[vl_t]:
                pick = i
                break
        if pick is None:
            for co, i, d in cands:
                if i not in used:
                    pick = i
                    break
        if pick is not None:
            used.add(pick)
            if pick in need:
                tmap[pick] = tv
    if len(tmap) != len(need):
        st["clean"] = False           # couldn't match (shouldn't happen): leave Blender's result
        return _inner(bm)

    # write positions and weld the merged groups; a skipped loop's new vertices go back onto their sources
    targetmap = {}
    for i in moving:
        if comp[i] in skip:
            targetmap[tmap[i]] = tmap[src[i]]
        else:
            if i in spread:
                tv = tmap[i]
                d = spread[i] - tv.co
                for sl in target.verts.layers.shape.values():     # shape keys move along with the base
                    tv[sl] = tv[sl] + d
                tv.co = spread[i]
                _uv_apply(target, tv, uvfit)
            else:
                tmap[i].co = F[front.find(i)]
    for g, mem in front.members.items():
        if len(mem) > 1 and front.find(g) == g and comp[g] not in skip and g not in spread:
            tv = tmap[g]
            for m in mem:
                if m != g:
                    targetmap[tmap[m]] = tv
    if targetmap:
        bmesh.ops.weld_verts(target, targetmap=targetmap)
        # a weld can leave a doubled edge pair as a 2-sided face / zero-area sliver: remove them
        bad_f = [f for f in target.faces if len(f.verts) < 3 or f.calc_area() <= check.eps_area]
        if bad_f:
            bmesh.ops.dissolve_degenerate(target, dist=size * 1e-7,
                                          edges=list({e for f in bad_f for e in f.edges}))
    if region_co and not targetmap and not skip:
        st["interior_moved"] = _spread_interior(target, region_co, uvfit)
    target.normal_update()
    return _inner(bm, welded=bool(targetmap))


def _harmonic_solve(interior, nb, base, region_co, vl, disp):
    """The harmonic move of the interior vertices (weights 1/edge length, the rim's move fixed), solved with
    conjugate gradients in numpy: the same system the Gauss-Seidel loop iterates on, solved to convergence in a
    fraction of the time. Writes disp[v] for each interior vertex. False when numpy isn't there (caller iterates)."""
    try:
        import numpy as np
    except ImportError:
        return False
    n = len(interior)
    index = {v: i for i, v in enumerate(interior)}
    pos = [base[v] for v in interior]          # rest positions: interior first, then the rim neighbors
    rim_i, rim_d = {}, []
    ri, rj = [], []                            # (interior row, column in pos)
    for i, v in enumerate(interior):
        for u in nb[v]:
            j = index.get(u)
            if j is None:
                j = rim_i.get(u)
                if j is None:
                    j = rim_i[u] = len(pos)
                    pos.append(region_co.get(u[vl], u.co))
                    rim_d.append(disp[u])
            ri.append(i)
            rj.append(j)
    P = np.array([tuple(c) for c in pos], dtype=np.float64).reshape(-1, 3)
    D = np.array([tuple(d) for d in rim_d], dtype=np.float64).reshape(-1, 3)
    ri = np.asarray(ri, dtype=np.int64)
    rj = np.asarray(rj, dtype=np.int64)
    w = 1.0 / np.maximum(np.linalg.norm(P[rj] - P[ri], axis=1), 1e-12)
    diag = np.bincount(ri, weights=w, minlength=n)
    diag[diag == 0.0] = 1.0                    # no neighbors: stays where it is (move 0)
    on_rim = rj >= n
    rhs = np.zeros((n, 3))
    if on_rim.any():
        wr, rr, cr = w[on_rim], ri[on_rim], rj[on_rim] - n
        for k in range(3):
            rhs[:, k] = np.bincount(rr, weights=wr * D[cr, k], minlength=n)
    inner_e = ~on_rim
    rows, cols, ws = ri[inner_e], rj[inner_e], w[inner_e]

    rows3 = (rows[:, None] * 3 + np.arange(3)[None, :]).ravel()
    ws3 = np.repeat(ws, 3)

    def matvec(x):
        y = diag[:, None] * x
        if len(ws):
            y -= np.bincount(rows3, weights=ws3 * x[cols].ravel(), minlength=3 * n).reshape(n, 3)
        return y

    # Jacobi-preconditioned conjugate gradients, the three coordinates at once
    x = np.zeros((n, 3))
    r = rhs.copy()
    z = r / diag[:, None]
    p = z.copy()
    rz = (r * z).sum(axis=0)
    bnorm = max(float(np.abs(rhs).max()), 1e-300)
    for _it in range(4 * n + 200):
        if float(np.abs(r).max()) <= 1e-8 * bnorm:
            break
        Ap = matvec(p)
        pAp = (p * Ap).sum(axis=0)
        alpha = np.where(np.abs(pAp) > 1e-300, rz / np.where(pAp == 0, 1.0, pAp), 0.0)
        x += p * alpha
        r -= Ap * alpha
        z = r / diag[:, None]
        rz_new = (r * z).sum(axis=0)
        beta = np.where(np.abs(rz) > 1e-300, rz_new / np.where(rz == 0, 1.0, rz), 0.0)
        p = z + p * beta
        rz = rz_new
    if not np.all(np.isfinite(x)):
        return False
    for i, v in enumerate(interior):
        disp[v] = Vector((float(x[i, 0]), float(x[i, 1]), float(x[i, 2])))
    return True


def _spread_interior(target, region_co, uvfit=None, iters=400):
    """Spread with vertices inside the region: Blender's inset moves only the rim of the region, so the first row of
    inner faces gets squeezed (the rim 'thins'). The inner vertices follow the rim instead: their move is the
    harmonic interpolation (mean-value weights, Gauss-Seidel) of the rim's move, so every row shrinks in proportion.
    Checked: if any inner face would flip, nothing moves. Returns the number of vertices moved."""
    lay = target.faces.layers.int.get("_si_inner")
    vl = target.verts.layers.int.get("_si_vid")
    if lay is None or vl is None:
        return 0
    inner = [f for f in target.faces if f[lay] == 1]
    if not inner:
        return 0
    iset = set(inner)
    rim = set()
    for f in inner:
        for e in f.edges:
            if sum(1 for g in e.link_faces if g in iset) == 1:
                rim.update(e.verts)
    verts = {v for f in inner for v in f.verts}
    interior = [v for v in verts if v not in rim]
    if not interior:
        return 0
    disp = {}
    for v in rim:
        o = region_co.get(v[vl])
        if o is None:
            return 0
        disp[v] = v.co - o
    if max((d.length for d in disp.values()), default=0.0) < 1e-12:
        return 0
    base = {v: region_co.get(v[vl], v.co).copy() for v in interior}
    nb = {v: [e.other_vert(v) for e in v.link_edges if e.other_vert(v) in verts] for v in interior}
    for v in interior:
        disp[v] = Vector((0.0, 0.0, 0.0))
    solved = _harmonic_solve(interior, nb, base, region_co, vl, disp)
    for _it in range(0 if solved else iters):
        delta = 0.0
        for v in interior:
            ns = nb[v]
            if not ns:
                continue
            acc = Vector((0.0, 0.0, 0.0))
            wsum = 0.0
            for u in ns:
                w = 1.0 / max((base.get(u, region_co.get(u[vl], u.co)) - base[v]).length, 1e-12)
                acc += disp[u] * w
                wsum += w
            nd = acc / wsum
            delta = max(delta, (nd - disp[v]).length)
            disp[v] = nd
        if delta < 1e-9:
            break
    old = {f: f.normal.copy() for f in inner}
    prev = {v: v.co.copy() for v in interior}
    for v in interior:
        v.co = base[v] + disp[v]
    for f in inner:
        f.normal_update()
        if old[f].length > 0.5 and f.normal.dot(old[f]) < 0.2:
            for v in interior:            # a fold: keep Blender's positions
                v.co = prev[v]
            for g in inner:
                g.normal_update()
            return 0
    for sl in target.verts.layers.shape.values():          # shape keys move along with the base
        for v in interior:
            v[sl] = v[sl] + (v.co - prev[v])
    # UVs stay: the rim keeps its source's UVs (Blender's inset), so the texture shrinks with the rows, evenly
    return len(interior)


# ---------------------------------------------------------------------------------------------------------------
# the History hook (geomops.inset calls this) and Blender's classic inset
# ---------------------------------------------------------------------------------------------------------------

def classic_bm(bm, faces, thickness, depth, individual, outset):
    if individual:
        bmesh.ops.inset_individual(bm, faces=faces, thickness=thickness, depth=depth,
                                   use_even_offset=True, use_relative_offset=False)
    else:
        bmesh.ops.inset_region(bm, faces=faces, thickness=thickness, depth=depth, use_boundary=True,
                               use_even_offset=True, use_relative_offset=False, use_outset=outset)
    return [f for f in faces if f.is_valid]


def step_inset(bm, faces, p):
    """Run an INSET History step `p` (thickness, depth, inset_individual, outset, data = options)."""
    o = step_options(p)
    if o["engine"] == "blender":
        return classic_bm(bm, faces, p.thickness, p.depth, p.inset_individual, p.outset)
    t = p.thickness
    if getattr(p, "inset_keep", False) and not p.outset and not p.inset_individual:
        t = min(t, shape_limit(faces))
    inner = inset_bm(bm, faces, t, depth=p.depth, individual=p.inset_individual, outset=p.outset,
                     even=o["even"], mode=o["mode"])
    round_corners(inner, getattr(p, "inset_round", 0.0), bm=bm)
    return inner


_limits = {}             # the outline of a selection -> its limit (the same one is asked for on every mouse move)
_LIMIT_MAX = 500         # border edges: past this the limit would cost more than the inset


def shape_limit(faces):
    """The largest thickness that keeps the outline's shape: most of half its narrowest neck (a passage next to an inner
    corner). Past it, the neck closes to a line and the shape is lost. An outline without inner corners has no neck:
    infinity."""
    faces = [f for f in faces if f.is_valid]
    sel = set(faces)
    n = sum((f.normal * f.calc_area() for f in faces), Vector())
    if n.length < 1e-12:
        return float("inf")
    n.normalize()
    u = n.orthogonal().normalized()
    v = n.cross(u)
    segs, into = [], {}
    for f in faces:
        for lp in f.loops:
            if sum(g in sel for g in lp.edge.link_faces) > 1:
                continue
            a, b = lp.vert, lp.link_loop_next.vert
            p, q = Vector((a.co.dot(u), a.co.dot(v))), Vector((b.co.dot(u), b.co.dot(v)))
            if (q - p).length > 1e-9:
                d = (q - p).normalized()
                into[b] = d
                segs.append((p, q, Vector((-d.y, d.x)), a, b, d))     # the inside is on the left of the loop
    if len(segs) > _LIMIT_MAX:
        return float("inf")
    key = tuple(sorted((round(s_[0].x, 6), round(s_[0].y, 6), round(s_[1].x, 6), round(s_[1].y, 6)) for s_ in segs))
    if key in _limits:
        return _limits[key]
    inner = {a for _p, _q, _m, a, _b, d in segs if a in into and into[a].x * d.y - into[a].y * d.x < -0.3}
    best = float("inf")
    for p, q, m, a0, b0, _d in segs if inner else ():
        for k in (0.02, 0.25, 0.5, 0.75, 0.98):
            o = p.lerp(q, k)
            near = None
            for a, b, w, a1, b1, _e in segs:
                if a1 in (a0, b0) or b1 in (a0, b0):
                    continue
                e = b - a
                den = m.x * e.y - m.y * e.x
                if abs(den) < 1e-12:
                    continue
                r = a - o
                t = (r.x * e.y - r.y * e.x) / den
                s = (r.x * m.y - r.y * m.x) / den
                if t > 1e-7 and -1e-6 <= s <= 1 + 1e-6 and (near is None or t < near[0]):
                    near = (t, w, a1, b1)
            if near is not None and near[1].dot(m) < -0.8 and inner & {a0, b0, near[2], near[3]}:
                best = min(best, near[0] * 0.5 * 0.7)
    if len(_limits) > 64:
        _limits.clear()
    _limits[key] = best
    return best


def round_corners(inner, amount, side=3, bm=None):
    """The corners of the inner outline as arcs (amount 0-1: from straight to as round as the shortest side allows).
    Only the outline changes: no loops, the rim keeps its corner edges."""
    if amount <= 1e-4:
        return
    from bmesh.utils import edge_split
    sel = {f for f in inner if f.is_valid}
    border = {}
    for f in sel:
        for lp in f.loops:
            if sum(g in sel for g in lp.edge.link_faces) == 1:
                border.setdefault(lp.vert, []).append(lp.edge)
                border.setdefault(lp.link_loop_next.vert, []).append(lp.edge)
    jobs = []
    for w, es in border.items():
        if len(es) != 2:
            continue
        a, b = (e.other_vert(w).co - w.co for e in es)
        if min(a.length, b.length) < 1e-9:
            continue
        ang = a.angle(b)
        if 0.2 < ang < 2.62:                # a real corner; a flatter turn is already part of a curve
            jobs.append((w, es, a.copy(), b.copy(), ang))
    if not jobs:
        return
    radius = min(tan(g / 2) * min(a.length, b.length) for _w, _e, a, b, g in jobs) * 0.49 * amount
    todo = []
    uvs = list(bm.loops.layers.uv) if bm is not None else []
    for w, es, a, b, g in jobs:
        t = radius / tan(g / 2)
        c = w.co + (a.normalized() + b.normalized()).normalized() * (radius / sin(g / 2))
        d0, d1 = w.co + a.normalized() * t - c, w.co + b.normalized() * t - c
        full = d0.angle(d1)
        arc = [c + (d0 * sin((1 - k) * full) + d1 * sin(k * full)) / sin(full)
               for k in (i / (2 * side) for i in range(2 * side + 1))]
        # texture coordinates of the corner and its two sides: the arc points get theirs from the same slant
        ends, ref = [e.other_vert(w) for e in es], {}
        f = next((f for f in w.link_faces if all(x in f.verts for x in ends)), None)
        for lay in uvs if f is not None else ():
            at = {lp.vert: lp[lay].uv.copy() for lp in f.loops}
            ref[lay] = (at[w], at[ends[0]] - at[w], at[ends[1]] - at[w])
        todo.append((w, a, b, arc, ref))
    for w, a, b, arc, ref in todo:
        home, fresh = w.co.copy(), [w]
        for d, pts in ((a, arc[:side]), (b, arc[side + 1:][::-1])):      # farthest from the corner first
            e = max((e for e in w.link_edges if e in _outline(w, sel)),
                    key=lambda e: (e.other_vert(w).co - w.co).normalized().dot(d.normalized()))
            for p in pts:
                e, nv = edge_split(e, w, 0.5)
                nv.co = p
                fresh.append(nv)
                e = next(x for x in w.link_edges if x.other_vert(w) is nv)
        w.co = arc[side]
        aa, bb, ab = a.dot(a), b.dot(b), a.dot(b)
        den = aa * bb - ab * ab
        for lay, (at, da, db) in ref.items():
            for x in fresh:
                r = x.co - home
                i, j = (r.dot(a) * bb - r.dot(b) * ab) / den, (r.dot(b) * aa - r.dot(a) * ab) / den
                for lp in x.link_loops:
                    lp[lay].uv = at + da * i + db * j


def _outline(w, sel):
    return {e for e in w.link_edges if sum(g in sel for g in e.link_faces) == 1}


# ---------------------------------------------------------------------------------------------------------------
# the modal tool
# ---------------------------------------------------------------------------------------------------------------

def _sel_center_2d(context, obj, bm):
    from bpy_extras import view3d_utils
    vs = [v.co for v in bm.verts if v.select]
    if not vs or context.region is None or context.region_data is None:
        return None, None
    c = sum(vs, Vector()) / len(vs)
    cw = obj.matrix_world @ c
    p = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, cw)
    if p is None:
        return None, None
    # world size of one pixel at the selection (to turn mouse pixels into a thickness)
    q = view3d_utils.region_2d_to_location_3d(context.region, context.region_data, p + Vector((1, 0)), cw)
    px = (q - cw).length
    sc = obj.matrix_world.to_scale()
    px /= max((abs(sc.x) + abs(sc.y) + abs(sc.z)) / 3.0, 1e-9)
    return p, px


class MODPRO_OT_smart_inset(bpy.types.Operator):
    """Inset that never folds: every vertex keeps its own inner vertex, rounded corners stay rounded in proportion
    (Spread by default). Mouse = thickness, Ctrl = depth, B or I = individual or region, O = outset,
    E = even thickness, R = straight / round corners, K = keep shape, C = spread / collapse / clamp, Shift = precise, Alt + mouse or wheel = navigate,
    click/Enter = done, Esc = cancel"""
    bl_idname = "modpro.smart_inset"
    bl_label = "Smart Inset"
    bl_options = {'REGISTER', 'UNDO'}

    thickness: FloatProperty(name="Thickness", default=0.1, min=0.0, subtype='DISTANCE', precision=4, step=1)
    depth: FloatProperty(name="Depth", default=0.0, subtype='DISTANCE', precision=4, step=1,
                         description="Negative sinks the middle, positive raises it")
    individual: BoolProperty(name="Individual Faces", default=False)
    outset: BoolProperty(name="Outset", default=False, description="Grow the region outwards instead")
    even: BoolProperty(name="Even Thickness", default=True,
                       description="Keep the rim the same width at corners (Blender's Offset Even)")
    mode: EnumProperty(name="Overlap", default='SPREAD', items=[
        ('SPREAD', "Spread", "Every vertex keeps its own inner vertex (clean quad strip); squeezed rounded corners "
                             "stay rounded in proportion instead of merging"),
        ('COLLAPSE', "Collapse", "Short edges merge and the inset goes on with an even rim (straight skeleton)"),
        ('CLAMP', "Clamp", "Nothing merges: vertices stop where they would cross (like Bevel's Clamp Overlap)")])
    corners: FloatProperty(name="Round Corners", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                           description="0: straight corners. Up: the inner corners as arcs")
    keep: BoolProperty(name="Keep Shape", default=True, description="Stop before a narrow part of the shape closes")
    engine: EnumProperty(name="Engine", default='SMART', items=[
        ('SMART', "Smart", "No self-intersections"), ('BLENDER', "Blender", "Blender's own Inset (may overlap)")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    # --- shared ---
    def _engine(self):
        # while dragging on a heavy part the preview uses Blender's inset; the Smart result follows when the
        # mouse rests and on confirm
        return 'BLENDER' if getattr(self, "_preview", False) else self.engine

    def _data(self):
        return pack_options("blender" if self._engine() == 'BLENDER' else "smart", self.even, self.mode)

    def _apply_direct(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        if getattr(self, "_orig", None) is not None:
            bm.clear()
            bm.from_mesh(self._orig)
        faces = [f for f in bm.faces if f.select]
        if not faces:
            return False
        if self._engine() == 'BLENDER':
            inner = classic_bm(bm, faces, self.thickness, self.depth, self.individual, self.outset)
        else:
            t = self.thickness
            if self.keep and not self.outset and not self.individual:
                t = min(t, shape_limit(faces))
            inner = inset_bm(bm, faces, t, depth=self.depth, individual=self.individual,
                             outset=self.outset, even=self.even, mode=self.mode)
            round_corners(inner, self.corners, bm=bm)
        for el in (bm.verts, bm.edges, bm.faces):
            for x in el:
                x.select = False
        for f in inner:
            if f.is_valid:
                f.select_set(True)
        bm.select_flush_mode()
        bmesh.update_edit_mesh(obj.data)
        return True

    def _use_history(self, context):
        try:
            from . import interactive
            return interactive.use_history(context, 'INSET')
        except Exception:
            return False

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        if not any(f.select for f in bm.faces):
            self.report({'WARNING'}, "Select faces to inset")
            return {'CANCELLED'}
        if self._use_history(context):
            from . import history
            st = history.add_step(context, 'INSET', thickness=max(self.thickness, 1e-4), depth=self.depth,
                                  inset_individual=self.individual, outset=self.outset, data=self._data(),
                                  inset_round=self.corners, inset_keep=self.keep)
            if st is not None:
                self._set_step(st)
                return {'FINISHED'}
        self._orig = None
        return {'FINISHED'} if self._apply_direct(context) else {'CANCELLED'}

    def _set_step(self, st):
        from . import history
        prev = history._guard
        history._guard = True              # set every field, then rebuild once
        try:
            st.data = self._data()
            st.inset_individual = self.individual
            st.outset = self.outset
            st.inset_round = self.corners
            st.inset_keep = self.keep
            st.depth = self.depth
        finally:
            history._guard = prev
        st.thickness = max(self.thickness, 1e-4)     # its update rebuilds the part

    # --- modal ---
    def invoke(self, context, event):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        if not any(f.select for f in bm.faces):
            self.report({'WARNING'}, "Select faces to inset")
            return {'CANCELLED'}
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        c2d, px = _sel_center_2d(context, obj, bm)
        self.c2d = c2d if c2d is not None else Vector((context.region.width / 2, context.region.height / 2))
        self.px = px if px else max(max(obj.dimensions), 1e-3) / 400.0
        m = Vector((event.mouse_region_x, event.mouse_region_y))
        self.d0 = max((m - self.c2d).length, 20.0)
        self.thickness = 1e-4
        self.depth = 0.0
        self.base_t = 0.0
        self.base_d = 0.0
        self.ctrl = False
        self.shift = False
        self.anchor = self.d0
        self.obj = obj
        self.step_index = -1
        self._orig = None
        self._cost = 0.0
        self._pending = False
        self._timer = None
        if self._use_history(context):
            from . import history
            st = history.add_step(context, 'INSET', thickness=1e-4, depth=0.0,
                                  inset_individual=self.individual, outset=self.outset, data=self._data(),
                                  inset_round=self.corners, inset_keep=self.keep)
            if st is not None:
                self.step_index = list(obj.modpro_hist.steps).index(st)
                self._set_step(st)
        if self.step_index < 0:
            self._orig = bpy.data.meshes.new("_mako_smart_inset_orig")
            bm.to_mesh(self._orig)
            self._apply_direct(context)
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _step(self):
        h = self.obj.modpro_hist
        return h.steps[self.step_index] if 0 <= self.step_index < len(h.steps) else None

    def _refresh(self, context, drag=False):
        """Recompute. drag=True (mouse moves): when the Smart result took longer than PREVIEW_COST, show Blender's
        inset now and the Smart one once the mouse rests (timer) or on confirm."""
        import time
        heavy = self.engine == 'SMART' and getattr(self, "_cost", 0.0) > PREVIEW_COST
        self._preview = bool(drag and heavy)
        t = time.perf_counter()
        try:
            if self.step_index >= 0:
                st = self._step()
                if st is not None:
                    self._set_step(st)
            else:
                self._apply_direct(context)
        finally:
            if not self._preview:
                self._cost = time.perf_counter() - t
            self._pending = self._preview
            self._preview = False
            self._last_move = time.perf_counter()
        if self._pending and getattr(self, "_timer", None) is None and context.window is not None:
            try:
                self._timer = context.window_manager.event_timer_add(0.05, window=context.window)
            except Exception:
                self._timer = None
        self._header(context)

    def _settle(self, context):
        """The Smart result after a preview."""
        if getattr(self, "_pending", False):
            self._refresh(context)

    def _header(self, context):
        try:
            from .measure import fmt
            f = lambda v: fmt(context.scene, v)          # noqa: E731
        except Exception:
            f = lambda v: f"{v:.4f}"                      # noqa: E731
        num = getattr(self, "num", "")
        tgt = getattr(self, "num_target", 'T')
        th = f"[{num}|]" if num and tgt == 'T' else f(self.thickness)
        dp = f"[{num}|]" if num and tgt == 'D' else f(self.depth)
        if context.area:
            context.area.header_text_set(
                f"Smart Inset  Thickness {th}  Depth {dp}  ·  type a value (Tab: thickness/depth, Backspace)"
                f"  ·  {'Individual' if self.individual else 'Region'} (B)"
                f"  ·  Outset {'on' if self.outset else 'off'} (O)  ·  Even {'on' if self.even else 'off'} (E)"
                f"  ·  Corners {'round' if self.corners > 0 else 'straight'} (R)"
                f"  ·  Keep shape {'on' if self.keep else 'off'} (K)  ·  {self.mode.title()} (C)  ·  Ctrl depth · Shift precise · Alt+mouse navigates"
                f"  ·  click/Enter ok · Esc/RMB/Ctrl+Z cancel"
                f"{'  ·  quick preview (Smart result when the mouse rests)' if getattr(self, '_pending', False) else ''}")

    NUM_KEYS = {'ZERO': '0', 'ONE': '1', 'TWO': '2', 'THREE': '3', 'FOUR': '4', 'FIVE': '5', 'SIX': '6',
                'SEVEN': '7', 'EIGHT': '8', 'NINE': '9', 'NUMPAD_0': '0', 'NUMPAD_1': '1', 'NUMPAD_2': '2',
                'NUMPAD_3': '3', 'NUMPAD_4': '4', 'NUMPAD_5': '5', 'NUMPAD_6': '6', 'NUMPAD_7': '7',
                'NUMPAD_8': '8', 'NUMPAD_9': '9', 'PERIOD': '.', 'NUMPAD_PERIOD': '.', 'COMMA': '.'}

    def _apply_num(self, context):
        """Typed value -> thickness or depth (in scene units)."""
        txt = getattr(self, "num", "")
        try:
            v = float(txt) if txt not in ("", "-", ".", "-.") else None
        except ValueError:
            v = None
        if v is not None:
            try:
                us = context.scene.unit_settings
                if us.system != 'NONE' and us.scale_length > 0:
                    v = v / us.scale_length
            except Exception:
                pass
            if getattr(self, "num_target", 'T') == 'D':
                self.depth = v
            else:
                self.thickness = max(1e-4, abs(v))
        self._refresh(context)

    def modal(self, context, event):
        num = getattr(self, "num", "")
        # Maya / emulated navigation: Alt + mouse never touches the tool, it goes to the view
        if event.alt and event.type in {'LEFTMOUSE', 'MIDDLEMOUSE', 'RIGHTMOUSE', 'MOUSEMOVE',
                                        'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            self._reanchor = True
            return {'PASS_THROUGH'}
        if event.type in {'LEFT_ALT', 'RIGHT_ALT', 'OSKEY'}:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            if num:                                       # a typed value wins over the mouse (like Blender)
                return {'RUNNING_MODAL'}
            m = Vector((event.mouse_region_x, event.mouse_region_y))
            d = (m - self.c2d).length
            if (event.ctrl != self.ctrl or event.shift != self.shift or getattr(self, "_reanchor", False)):
                self.ctrl, self.shift = event.ctrl, event.shift     # re-anchor: no jump on Ctrl/Shift/navigation
                self.anchor = d
                self.base_t, self.base_d = self.thickness, self.depth
                self._reanchor = False
            k = self.px * (0.1 if event.shift else 1.0)
            if event.ctrl:
                self.depth = self.base_d + (d - self.anchor) * k
            else:
                self.thickness = max(1e-4, self.base_t + (self.anchor - d) * k)
            self._refresh(context, drag=True)
            return {'RUNNING_MODAL'}
        if event.type == 'TIMER':
            import time
            if getattr(self, "_pending", False) and time.perf_counter() - getattr(self, "_last_move", 0.0) > 0.15:
                self._settle(context)
            return {'PASS_THROUGH'}
        if event.value == 'PRESS':
            if event.type == 'Z' and (event.ctrl or getattr(event, "oskey", False)):
                return self._end(context, False)          # Ctrl+Z steps back: the inset is undone
            if event.type in self.NUM_KEYS and not event.ctrl:
                self.num = num + self.NUM_KEYS[event.type]
                self._apply_num(context)
                return {'RUNNING_MODAL'}
            if event.type in {'MINUS', 'NUMPAD_MINUS'}:
                self.num = num[1:] if num.startswith("-") else "-" + num
                self._apply_num(context)
                return {'RUNNING_MODAL'}
            if event.type == 'BACK_SPACE':
                self.num = num[:-1]
                if not self.num:
                    self._reanchor = True
                self._apply_num(context)
                return {'RUNNING_MODAL'}
            if event.type == 'TAB':
                self.num_target = 'D' if getattr(self, "num_target", 'T') == 'T' else 'T'
                self.num = ""
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type in {'B', 'I'}:
                self.individual = not self.individual
                if self.individual:
                    self.outset = False
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type == 'O':
                if not self.individual:
                    self.outset = not self.outset
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type == 'E':
                self.even = not self.even
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type == 'R':          # straight / rounded corners
                self.corners = 0.0 if self.corners > 0 else 0.6
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type == 'K':
                self.keep = not self.keep
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type == 'C':
                self.mode = MODES[(MODES.index(self.mode) + 1) % len(MODES)]
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
                return self._end(context, True)
            if event.type in {'ESC', 'RIGHTMOUSE'}:
                return self._end(context, False)
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM',
                          'NDOF_MOTION'}:
            self._reanchor = True
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}

    def _end(self, context, ok):
        if getattr(self, "_timer", None) is not None:
            try:
                context.window_manager.event_timer_remove(self._timer)
            except Exception:
                pass
            self._timer = None
        if ok:
            self._settle(context)          # the drag showed Blender's preview: make the Smart result
        self._pending = False
        if context.area:
            context.area.header_text_set(None)
        if self.step_index >= 0:
            if not ok:
                from . import interactive
                interactive.cancel(self.obj, self.step_index)
        else:
            if not ok and self._orig is not None:
                bm = bmesh.from_edit_mesh(self.obj.data)
                bm.clear()
                bm.from_mesh(self._orig)
                bmesh.update_edit_mesh(self.obj.data)
        if self._orig is not None:
            bpy.data.meshes.remove(self._orig)
            self._orig = None
        return {'FINISHED'} if ok else {'CANCELLED'}


classes = (MODPRO_OT_smart_inset,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
