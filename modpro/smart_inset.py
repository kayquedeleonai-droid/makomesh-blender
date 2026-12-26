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
"""

import heapq
import json
from math import sqrt

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from mathutils import Vector

END_SNAP = 1.02               # edges that would end shorter than 2 % of their length are collapsed too
ENGINE_KEY = "inset"          # key in a History step's `data` JSON: "smart" (default) or "blender"


# ---------------------------------------------------------------------------------------------------------------
# step options (stored in the History step's free `data` string, so history.py needs no new fields)
# ---------------------------------------------------------------------------------------------------------------

def step_options(p):
    """Options of an INSET History step: engine ('smart' | 'blender'), even (bool), mode ('COLLAPSE' | 'CLAMP')."""
    raw = getattr(p, "data", "") or ""
    opts = {}
    if raw.startswith("{"):
        try:
            opts = json.loads(raw)
        except ValueError:
            opts = {}
    return {"engine": opts.get(ENGINE_KEY, "smart"), "even": bool(opts.get("even", True)),
            "mode": opts.get("mode", "COLLAPSE")}


def pack_options(engine="smart", even=True, mode="COLLAPSE"):
    if engine == "smart" and even and mode == "COLLAPSE":
        return ""                                    # the default: nothing stored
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
                    n1, n2 = self.fnorm[f1], self.fnorm[f2]
                    if n1.dot(n2) < 0.5:
                        continue
                    nn = n1 + n2
                    # far apart along the normal: not touching on the surface
                    if abs((F[c] - F[a]).dot(nn.normalized())) > 0.25 * max((F[a] - F[b]).length,
                                                                             (F[c] - F[d]).length):
                        continue
                    x, y = _basis(nn)
                    P = [(F[k].dot(x), F[k].dot(y)) for k in (a, b, c, d)]
                    if _seg_cross(P[0], P[1], P[2], P[3], self.eps):
                        bad.update(k for k in (a, b, c, d) if k in moving_keys)
        return bad


# ---------------------------------------------------------------------------------------------------------------
# public: inset on a bmesh
# ---------------------------------------------------------------------------------------------------------------

def inset_bm(bm, faces, thickness, depth=0.0, individual=False, outset=False, even=True, relative=False,
             boundary=True, mode='COLLAPSE', stats=None):
    """Inset `faces` of `bm` without self-intersections. Returns the inner faces (the original faces, now inset).
    `stats` (a dict) gets: merges, freezes, clamped (vertices pulled back), scale (global fallback factor)."""
    faces = [f for f in faces if f.is_valid]
    if not faces:
        return []
    if individual:
        outset = False
    bm.normal_update()
    T = abs(float(thickness))
    bm.faces.index_update()
    fsel = {f.index for f in faces}
    lay = bm.faces.layers.int.get("_si_inner") or bm.faces.layers.int.new("_si_inner")
    vlay = bm.verts.layers.int.get("_si_vid") or bm.verts.layers.int.new("_si_vid")
    bm.faces.ensure_lookup_table()          # a new layer re-allocates the elements: take them again
    faces = [bm.faces[i] for i in sorted(fsel)]
    for f in bm.faces:
        f[lay] = 1 if f.index in fsel else 0
    for i, v in enumerate(bm.verts):
        v[vlay] = i + 1                      # new vertices copy their source's id: used to match copies
    target = bm

    def _inner(work=None):
        if work is not None and work is not target:
            work.free()
        target.faces.index_update()
        lay2 = target.faces.layers.int.get("_si_inner")
        keep = [f.index for f in target.faces if f[lay2] == 1] if lay2 is not None else []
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
    lo = Vector([min(v.co[i] for v in sel_verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in sel_verts) for i in range(3)])
    size = max((hi - lo).length, 1e-6)
    # smallest gap a stopped loop may leave (and smallest ring worth making), from the size of the whole part:
    # a loop that would shrink to a point stops at least this far before it, so insets chained on the same face
    # don't shrink it geometrically down to zero-length edges and zero-area faces (a History rebuild then
    # can't tell those faces apart); a loop that can't keep both its ring and its gap is left as it was
    pl = Vector([min(v.co[i] for v in bm.verts) for i in range(3)])
    ph = Vector([max(v.co[i] for v in bm.verts) for i in range(3)])
    gmin = max((ph - pl).length, size) * 1e-4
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
    _run_blender(target, faces, T, depth, individual, outset, even, relative, boundary)
    bm.verts.index_update()
    bm.faces.index_update()
    cp.verts.index_update()
    cp.faces.index_update()
    if len(cp.verts) != len(bm.verts) or len(cp.faces) != len(bm.faces):
        cp.free()
        return _inner(bm)         # shouldn't happen: keep Blender's result
    cp.verts.ensure_lookup_table()
    Pt0 = [v.co.copy() for v in cp.verts]
    P1 = [v.co.copy() for v in bm.verts]
    k = t0 / T
    P0 = [a - (b - a) * (k / (1.0 - k)) for a, b in zip(Pt0, P1)]
    eps_move = size * 1e-7
    moving = [i for i in range(len(P1)) if (P1[i] - P0[i]).length > eps_move]
    if not moving:
        cp.free()
        return _inner(bm)
    mset = set(moving)

    # faces touching moved vertices; reference normals from the barely-inset copy (all valid there)
    faces_l, fnorm, faces_of = [], [], {}
    cpf = list(cp.faces)
    for f in bm.faces:
        idx = [v.index for v in f.verts]
        if not any(i in mset for i in idx):
            continue
        n = _newell([Pt0[i] for i in idx])
        if n.length < 1e-20:
            n = cpf[f.index].normal.copy()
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
            n = _newell([Pt0[j] for j in idx])
            faces_l.append(list(idx))
            fnorm.append(n.normalized() if n.length > 0 else Vector((0, 0, 1)))
    cp.free()

    nbrs = {i: [] for i in moving}
    for e in bm.edges:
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
    src_of_id = {bm.verts[i][vl_w]: i for i in range(len(P1)) if i not in mset}
    src = {i: src_of_id.get(bm.verts[i][vl_w]) for i in moving}
    skippable = {comp[i] for i in moving}
    for i in moving:
        if src[i] is None:
            skippable.discard(comp[i])

    check = _Check(faces_l, fnorm, size)
    st = stats if stats is not None else {}
    caps = {}
    F = None
    front = None
    B = [P1[i] - P0[i] for i in range(len(P1))]
    clamped = set()
    clean = False
    skip = set()
    for _attempt in range(24):
        front = _Front(moving, P0, B, nbrs, faces_l, faces_of, dict(vnorm), mode, comp, caps)
        front.eps_len = size * 1e-6
        front.run()
        if front.blocked:
            # an inner face would shrink to a point/line: stop that loop at 92 % of that moment, run again
            changed = False
            for c, tb in front.blocked.items():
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
        F = {i: P0[i] for i in range(len(P0)) if i not in mset}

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
        for _pass in range(60):
            bad = check.bad(vkey, F, rset)
            if not bad:
                clean = True
                break
            for g in bad:
                span = end[g] - front.ts[g]
                if span <= 1e-4:
                    stuck_set.add(g)
                    continue
                end[g] = front.ts[g] + span * 0.75
                clamped.add(g)
                place(g)
            if stuck_set and _pass > 30:
                break
        if clean:
            break
        # couldn't be cleaned by pulling single vertices back (they merged already): stop those loops earlier
        for c in {comp.get(g) for g in (stuck_set or bad)}:
            caps[c] = caps.get(c, 1.0) * 0.7
            if caps[c] * T < gmin and c in skippable:
                caps[c] = 0.0
    scale = min(caps.values()) if caps else 1.0
    st.update(merges=front.merges, freezes=front.freezes, clamped=len(clamped), scale=scale,
              clean=bool(clean), skipped=len(skip))

    # match the caller's vertices to the worked copy (same inset: same points and ids, maybe another order)
    from mathutils.kdtree import KDTree
    bm.verts.ensure_lookup_table()
    vl_c = bm.verts.layers.int.get("_si_vid")
    vl_t = target.verts.layers.int.get("_si_vid")
    kd = KDTree(len(bm.verts))
    for i, v in enumerate(bm.verts):
        kd.insert(v.co, i)
    kd.balance()
    need = set(moving) | {src[i] for i in moving if comp[i] in skip}
    tmap = {}
    used = set()
    tol = size * 1e-6
    for tv in target.verts:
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
            tmap[i].co = F[front.find(i)]
    for g, mem in front.members.items():
        if len(mem) > 1 and front.find(g) == g and comp[g] not in skip:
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
    target.normal_update()
    return _inner(bm)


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
    return inset_bm(bm, faces, p.thickness, depth=p.depth, individual=p.inset_individual, outset=p.outset,
                    even=o["even"], mode=o["mode"])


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
    """Inset that never folds: short edges merge, crowded vertices stop before they cross.
    Mouse = thickness, Ctrl = depth, wheel/B/I = individual or region, Alt = outset, E = even thickness,
    C = collapse or clamp, Shift = precise, click/Enter = done, Esc = cancel"""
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
    mode: EnumProperty(name="Overlap", default='COLLAPSE', items=[
        ('COLLAPSE', "Collapse", "Short edges merge and the inset goes on with an even rim (straight skeleton)"),
        ('CLAMP', "Clamp", "Nothing merges: vertices stop where they would cross (like Bevel's Clamp Overlap)")])
    engine: EnumProperty(name="Engine", default='SMART', items=[
        ('SMART', "Smart", "No self-intersections"), ('BLENDER', "Blender", "Blender's own Inset (may overlap)")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    # --- shared ---
    def _data(self):
        return pack_options("blender" if self.engine == 'BLENDER' else "smart", self.even, self.mode)

    def _apply_direct(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        if getattr(self, "_orig", None) is not None:
            bm.clear()
            bm.from_mesh(self._orig)
        faces = [f for f in bm.faces if f.select]
        if not faces:
            return False
        if self.engine == 'BLENDER':
            inner = classic_bm(bm, faces, self.thickness, self.depth, self.individual, self.outset)
        else:
            inner = inset_bm(bm, faces, self.thickness, depth=self.depth, individual=self.individual,
                             outset=self.outset, even=self.even, mode=self.mode)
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
                                  inset_individual=self.individual, outset=self.outset)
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
        if self._use_history(context):
            from . import history
            st = history.add_step(context, 'INSET', thickness=1e-4, depth=0.0,
                                  inset_individual=self.individual, outset=self.outset)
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

    def _refresh(self, context):
        if self.step_index >= 0:
            st = self._step()
            if st is not None:
                self._set_step(st)
        else:
            self._apply_direct(context)
        self._header(context)

    def _header(self, context):
        try:
            from .measure import fmt
            f = lambda v: fmt(context.scene, v)          # noqa: E731
        except Exception:
            f = lambda v: f"{v:.4f}"                      # noqa: E731
        if context.area:
            context.area.header_text_set(
                f"Smart Inset  Thickness {f(self.thickness)}  Depth {f(self.depth)}"
                f"  ·  {'Individual' if self.individual else 'Region'} (wheel/B)"
                f"  ·  Outset {'on' if self.outset else 'off'} (Alt)  ·  Even {'on' if self.even else 'off'} (E)"
                f"  ·  {self.mode.title()} (C)  ·  Ctrl depth · Shift precise · click/Enter ok · Esc cancel")

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            m = Vector((event.mouse_region_x, event.mouse_region_y))
            d = (m - self.c2d).length
            if event.ctrl != self.ctrl or event.shift != self.shift:      # re-anchor: no jump on Ctrl/Shift
                self.ctrl, self.shift = event.ctrl, event.shift
                self.anchor = d
                self.base_t, self.base_d = self.thickness, self.depth
            k = self.px * (0.1 if event.shift else 1.0)
            if event.ctrl:
                self.depth = self.base_d + (d - self.anchor) * k
            else:
                self.thickness = max(1e-4, self.base_t + (self.anchor - d) * k)
            self._refresh(context)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS':
            if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'B', 'I'}:
                self.individual = not self.individual
                if self.individual:
                    self.outset = False
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type in {'LEFT_ALT', 'RIGHT_ALT', 'O'}:
                if not self.individual:
                    self.outset = not self.outset
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type == 'E':
                self.even = not self.even
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type == 'C':
                self.mode = 'CLAMP' if self.mode == 'COLLAPSE' else 'COLLAPSE'
                self._refresh(context)
                return {'RUNNING_MODAL'}
            if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
                return self._end(context, True)
            if event.type in {'ESC', 'RIGHTMOUSE'}:
                return self._end(context, False)
        if event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}

    def _end(self, context, ok):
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
