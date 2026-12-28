# Mako Mesh — Quad Draw smart Shift fill
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Quad Draw smart Shift fill: which face Shift + hover previews and Shift + click makes (Maya's Quad Draw).

Maya behaviour this follows: with Shift held, the face that would be made sits under the cursor and is drawn
before the click; it is built from the free dots and the open (border) vertices around the cursor, prefers to
close against an existing border edge, continues the strip that was just filled, never makes a bow-tie and never
covers an existing face. When three open points and the cursor make a better quad than anything already there,
the cursor becomes the fourth corner (a new vertex on the surface); a three-sided gap becomes a triangle only when
no quad fits.

How a face is chosen (all on screen, where the user is looking, then checked in 3D):
1. the K open points nearest the cursor (dots, border / wire vertices) inside a search radius; the cursor over an
   existing face gives nothing;
2. every 4 of them (and every 3 + the cursor, and every 3 for a triangle) in convex order, scored at once with
   numpy: does it hold the cursor, angles near 90 degrees, even edge lengths, the size of the quads around it,
   existing border edges it closes (strongly preferred), the face filled last (strip continuation);
   hard rejects: concave / bow-tie, an edge that already has two faces, an existing edge as a diagonal, an existing
   face on the same side of a shared edge, another open point inside it;
3. the best ones in order get the full check: no existing vertex inside or on its edges, no existing edge crossing
   it, not folded in 3D (both diagonal splits face the same way), not across the mirror plane; the first that
   passes is the answer.
With symmetry the same search also runs on the mirrored half (the images of the real vertices): a face found there
is made on the real side, so Shift works on whichever side of the model the cursor is.

Everything here is plain data in / plain data out (screen points as numpy arrays, vertex indices), so the
preview draws exactly the face a click makes.
"""

from itertools import combinations
import math

try:
    import numpy as np
except ImportError:          # pragma: no cover
    np = None

R_PX = 260.0          # open points further than this from the cursor (screen px) are not looked at
K_PTS = 9             # open points that may make the face
NEAR_VERTS = 120      # vertices looked at around the cursor (open or not)
TOP = 24              # candidates that get the full check
MIN_ANG = math.radians(22.0)
MAX_ANG = math.radians(168.0)
CUR_MIN_ANG = math.radians(32.0)     # a quad with the cursor as a corner: a little stricter
CUR_MAX_ANG = math.radians(160.0)

T_QUAD, T_EDGE, T_TRI_HOLE, T_CURSOR, T_TRI, T_NEAR = 0, 1, 2, 3, 4, 5
TIER_NAMES = {T_QUAD: "quad", T_EDGE: "quad (cursor on its edge)", T_TRI_HOLE: "tri (3-sided gap)",
              T_CURSOR: "quad + new point", T_TRI: "tri", T_NEAR: "quad (near)"}

_COMB = {}


def _combos(k, r):
    key = (k, r)
    c = _COMB.get(key)
    if c is None:
        c = np.array(list(combinations(range(k), r)), dtype=np.int64).reshape(-1, r)
        _COMB[key] = c
    return c


class Cand:
    """A face to make. verts: bmesh vertex indices in drawing order (-1: a new vertex at the cursor);
    pts: their screen points (what the preview draws); side: 0 real, 1 found on the mirrored half."""
    __slots__ = ("verts", "pts", "score", "tier", "side", "shared", "cursor_w", "why")

    def __init__(self, verts, pts, score, tier, side=0, shared=0):
        self.verts = tuple(int(v) for v in verts)
        self.pts = [(float(p[0]), float(p[1])) for p in pts]
        self.score = float(score)
        self.tier = int(tier)
        self.side = side
        self.shared = int(shared)
        self.cursor_w = None
        self.why = ""

    @property
    def kind(self):
        return TIER_NAMES.get(self.tier, "?")

    @property
    def has_cursor(self):
        return -1 in self.verts

    def __repr__(self):
        return f"Cand({self.kind}, verts={self.verts}, score={self.score:.2f}, side={self.side})"


class Scene:
    """What a search needs. xy: (n, 2) screen points of the vertices (NaN: hidden), index = bmesh index;
    E: (m, 2) vertex index pairs of every edge; img: the same for the mirrored images (or None);
    world(i) -> world point of vertex i; mirror_w: world -> world mirror (or None); last: vertex indices of the face
    filled last; cursor(): (world point, normal) under the cursor (lazy) or None; fold_ok(points_w) -> bool;
    weld_px: a cursor this close to a vertex means that vertex."""

    def __init__(self, bm, xy, E, img=None, world=None, last=(), cursor=None, weld_px=15.0, mirror_w=None,
                 plane_side=None, normal_at=None, plane_side_w=None):
        self.bm, self.xy, self.E, self.img = bm, xy, E, img
        self.world = world
        self.last = set(last or ())
        self.cursor = cursor
        self.weld_px = float(weld_px)
        self.mirror_w = mirror_w
        self.plane_side = plane_side          # vertex index -> signed distance to the mirror plane (or None)
        self.normal_at = normal_at            # world point -> surface normal (or None)
        self.plane_side_w = plane_side_w      # world point -> signed distance to the mirror plane
        self._cursor_val = None
        self._cursor_done = False
        self.stats = {}
        self._subs = {}
        self._other_xy = ()
        self.midhalf = {}

    def cursor_hit(self):
        if not self._cursor_done:
            self._cursor_done = True
            try:
                self._cursor_val = self.cursor() if self.cursor is not None else None
            except Exception:
                self._cursor_val = None
        return self._cursor_val


# ------------------------------------------------------------------ geometry helpers (screen)

def _inside_poly(p, poly, edge_tol=0.0):
    """p strictly inside the convex CCW polygon poly (with edge_tol px kept off its edges)."""
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        ex, ey = bx - ax, by - ay
        L = math.hypot(ex, ey)
        if L < 1e-9:
            return False
        if (ex * (p[1] - ay) - ey * (p[0] - ax)) / L <= edge_tol:
            return False
    return True


def _on_or_inside(p, poly, tol=1.0):
    """p inside the convex CCW polygon or within tol px of one of its edges."""
    n = len(poly)
    inside = True
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        ex, ey = bx - ax, by - ay
        L2 = ex * ex + ey * ey
        if L2 < 1e-12:
            continue
        if ex * (p[1] - ay) - ey * (p[0] - ax) < 0:
            inside = False
        t = max(0.0, min(1.0, ((p[0] - ax) * ex + (p[1] - ay) * ey) / L2))
        if math.hypot(ax + ex * t - p[0], ay + ey * t - p[1]) <= tol:
            return True
    return inside


def _cross_seg(p1, p2, p3, p4):
    """Proper crossing of two segments (touching at an end does not count)."""
    def o(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2 = o(p3, p4, p1), o(p3, p4, p2)
    d3, d4 = o(p1, p2, p3), o(p1, p2, p4)
    e = 1e-7
    return ((d1 > e and d2 < -e) or (d1 < -e and d2 > e)) and ((d3 > e and d4 < -e) or (d3 < -e and d4 > e))


def _poly_xy(xy, f):
    pts = []
    for v in f.verts:
        p = xy[v.index]
        if p[0] != p[0]:           # NaN: hidden
            return None
        pts.append((float(p[0]), float(p[1])))
    return pts


def _in_any_poly(p, polys):
    """p inside one of these (possibly concave) screen polygons (crossing number)."""
    x, y = p
    for poly in polys:
        if x < min(q[0] for q in poly) or x > max(q[0] for q in poly) or \
                y < min(q[1] for q in poly) or y > max(q[1] for q in poly):
            continue
        c = False
        n = len(poly)
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            if (y1 > y) != (y2 > y):
                if x1 + (y - y1) * (x2 - x1) / (y2 - y1) > x:
                    c = not c
        if c:
            return True
    return False


# ------------------------------------------------------------------ the search

def _gather(sc, xy, mouse):
    """Vertices around the cursor: (open point indices (nearest first), nearby faces' screen polygons, nearby
    vertex indices, the screen box they cover)."""
    bm = sc.bm
    n = len(xy)
    if n == 0:
        return None
    mx, my = float(mouse[0]), float(mouse[1])
    with np.errstate(invalid='ignore'):
        box = (np.abs(xy[:, 0] - mx) <= R_PX) & (np.abs(xy[:, 1] - my) <= R_PX)
    idx = np.nonzero(box)[0]
    if not len(idx):
        return None
    d2 = (xy[idx, 0] - mx) ** 2 + (xy[idx, 1] - my) ** 2
    ok = d2 <= R_PX * R_PX
    idx, d2 = idx[ok], d2[ok]
    box_idx = idx
    order = np.argsort(d2, kind='stable')
    dmin = float(math.sqrt(d2[order[0]]))
    idx = idx[order][:NEAR_VERTS]
    bm.verts.ensure_lookup_table()
    pts, faces = [], set()
    n_near = 0
    for i in idx:
        i = int(i)
        v = bm.verts[i]
        n_near += 1
        lf = v.link_faces
        if n_near <= 16:
            faces.update(lf)
        elif len(pts) >= K_PTS:
            break
        if len(pts) >= K_PTS:
            continue
        if not lf:
            pts.append(i)
        elif v.is_boundary or any(e.is_wire for e in v.link_edges):
            pts.append(i)
    polys = []
    for f in faces:
        p = _poly_xy(xy, f)
        if p is not None:
            polys.append(p)
    return pts, polys, dmin, box_idx


def _pair_tables(sc, xy, pts):
    """k x k tables over the open points: S edge state (0 none, 1 border / wire, 2 has two faces),
    FS side of the existing face of a border edge (+1 left of i->j on screen, -1 right, 0 none / unknown)."""
    bm = sc.bm
    k = len(pts)
    pos = {v: a for a, v in enumerate(pts)}
    S = np.zeros((k, k), np.int8)
    FS = np.zeros((k, k), np.float64)
    for a, vi in enumerate(pts):
        v = bm.verts[vi]
        for e in v.link_edges:
            o = e.other_vert(v)
            b = pos.get(o.index)
            if b is None or b <= a:
                continue
            nf = len(e.link_faces)
            st = 2 if nf >= 2 else 1
            S[a, b] = S[b, a] = st
            if nf == 1:
                f = e.link_faces[0]
                poly = _poly_xy(xy, f)
                if poly is not None:
                    cx = sum(p[0] for p in poly) / len(poly)
                    cy = sum(p[1] for p in poly) / len(poly)
                    pa, pb = xy[vi], xy[o.index]
                    cr = (pb[0] - pa[0]) * (cy - pa[1]) - (pb[1] - pa[1]) * (cx - pa[0])
                    s = 1.0 if cr > 0 else (-1.0 if cr < 0 else 0.0)
                    FS[a, b], FS[b, a] = s, -s
    return S, FS


def _local_scale(sc, xy, pts):
    """Median screen length of the existing edges at these points (None for loose dots only)."""
    bm = sc.bm
    L = []
    for vi in pts:
        v = bm.verts[vi]
        for e in v.link_edges:
            if not e.link_faces:
                continue
            a, b = xy[e.verts[0].index], xy[e.verts[1].index]
            d = math.hypot(float(a[0] - b[0]), float(a[1] - b[1]))
            if d == d and d > 0:
                L.append(d)
    if not L:
        return None
    L.sort()
    return L[len(L) // 2]


def _order_convex(P):
    """(c, r, 2) points → the order (c, r) around each set's centre (counter-clockwise on screen)."""
    cen = P.mean(axis=1, keepdims=True)
    ang = np.arctan2(P[:, :, 1] - cen[:, :, 1], P[:, :, 0] - cen[:, :, 0])
    return np.argsort(ang, axis=1)


def _poly_metrics(Q, M, amin, amax):
    """Q (c, r, 2) polygons in CCW order, M (2,) the cursor. Returns (valid convex mask, inside-distance (0 inside),
    mean edge length, max/min edge ratio, mean |angle - 90| / 90, centroid distance)."""
    D = np.roll(Q, -1, axis=1) - Q                       # edge i: Q[i] -> Q[i+1]
    Ls = np.sqrt((D ** 2).sum(-1))                        # (c, r)
    Dp = np.roll(D, 1, axis=1)                             # edge into vertex i
    cr = Dp[:, :, 0] * D[:, :, 1] - Dp[:, :, 1] * D[:, :, 0]
    with np.errstate(invalid='ignore', divide='ignore'):
        cosang = -(Dp * D).sum(-1) / (np.roll(Ls, 1, axis=1) * Ls)
        ang = np.arccos(np.clip(cosang, -1, 1))            # interior angle at each vertex
    valid = (cr > 0).all(1) & (ang >= amin).all(1) & (ang <= amax).all(1) & (Ls > 2.0).all(1)
    # the cursor: inside (all left of the edges) or its distance to the outline
    R = M[None, None, :] - Q
    side = D[:, :, 0] * R[:, :, 1] - D[:, :, 1] * R[:, :, 0]
    inside = (side >= 0).all(1)
    with np.errstate(invalid='ignore', divide='ignore'):
        t = np.clip((R * D).sum(-1) / np.maximum(Ls ** 2, 1e-12), 0, 1)
    proj = Q + D * t[:, :, None]
    dseg = np.sqrt(((proj - M[None, None, :]) ** 2).sum(-1)).min(1)
    dist = np.where(inside, 0.0, dseg)
    Lm = Ls.mean(1)
    ratio = Ls.max(1) / np.maximum(Ls.min(1), 1e-6)
    r = Q.shape[1]
    ideal = math.pi * (r - 2) / r
    dv = np.abs(ang - ideal) / ideal
    adev = dv.mean(1) + 1.2 * dv.max(1) ** 2           # the worst corner counts most (a skewed diamond loses)
    cen = Q.mean(1)
    cdist = np.sqrt(((cen - M[None, :]) ** 2).sum(-1))
    return valid, dist, Lm, ratio, adev, cdist


def _points_inside(Q, P, own, tol=None):
    """(c,) True where one of the points P (k, 2) that is not one of the polygon's own (own: (c, r) indices into P,
    -1 for the cursor) lies inside the polygon or within 1 px of its outline."""
    c, r = Q.shape[0], Q.shape[1]
    k = len(P)
    if not k or not c:
        return np.zeros(c, bool)
    D = np.roll(Q, -1, axis=1) - Q                       # (c, r, 2)
    R = P[None, None, :, :] - Q[:, :, None, :]           # (c, r, k, 2)
    side = D[:, :, None, 0] * R[..., 1] - D[:, :, None, 1] * R[..., 0]
    Ls = np.sqrt((D ** 2).sum(-1))[:, :, None]
    sd = side / np.maximum(Ls, 1e-9)                      # signed distance to each edge line (left +)
    t = np.ones(c) if tol is None else np.asarray(tol, np.float64)
    # (c, k): inside, or so close to the outline that it was surely meant as a corner (a skipped dot there
    # would leave a sliver / T-junction): the face must use it or leave it alone
    near = sd > -t[:, None, None]
    inside = near.all(1)
    # (outside one edge by less than tol but beyond its ends is not "on" it: check the distance to the segment)
    if tol is not None:
        tt = np.clip(((R * D[:, :, None, :]).sum(-1)) / np.maximum(Ls ** 2, 1e-12), 0, 1)
        pr = Q[:, :, None, :] + D[:, :, None, :] * tt[..., None]
        dseg = np.sqrt(((pr - P[None, None, :, :]) ** 2).sum(-1)).min(1)          # (c, k)
        inside = (sd > -1.0).all(1) | (dseg < t[:, None])
    mine = np.zeros((c, k), bool)
    for j in range(r):
        col = own[:, j]
        okc = col >= 0
        mine[np.nonzero(okc)[0], col[okc]] = True
    return (inside & ~mine).any(1)


def _pin(Q, P, Ci, Lm, valid):
    """_points_inside on the rows still valid only (most combinations are already out)."""
    out = np.zeros(len(Q), bool)
    rows = np.nonzero(valid)[0]
    if len(rows):
        out[rows] = _points_inside(Q[rows], P, Ci[rows], np.maximum(4.0, 0.2 * Lm[rows]))
    return out


def search_side(sc, xy, mouse, side=0, polys_extra=(), g=None):
    """The ranked candidates (best first) from one projection (side 0: the real vertices, 1: their mirror
    images). Returns (list of Cand, info dict). g: _gather's result for this projection (made when not given)."""
    info = {}
    if g is None:
        g = _gather(sc, xy, mouse)
    if g is None:
        return [], info
    pts, polys, dmin, _box = g
    M = np.array((float(mouse[0]), float(mouse[1])))
    if _in_any_poly((M[0], M[1]), polys) or _in_any_poly((M[0], M[1]), polys_extra):
        info["over_face"] = True
        return [], info
    # dots lying inside an existing face are no use (and would make a face over it)
    pts = [i for i in pts if sc.bm.verts[i].link_faces or not _in_any_poly(tuple(xy[i]), polys)]
    k = len(pts)
    info["k"] = k
    if k < 3:
        return [], info
    P = xy[pts].astype(np.float64)
    S, FS = _pair_tables(sc, xy, pts)
    s_px = _local_scale(sc, xy, pts)
    last = np.array([1 if i in sc.last else 0 for i in pts], np.int8)
    out = []

    def topo(Ci):
        """per candidate: forbidden (edge with 2 faces, existing diagonal, face on the same side), shared border
        edges, edges shared with the last face. Ci: (c, r) point indices in CCW order (-1: the cursor)."""
        c, r = Ci.shape
        bad = np.zeros(c, bool)
        shared = np.zeros(c, np.int64)
        lastadj = np.zeros(c, np.int64)
        for j in range(r):
            a, b = Ci[:, j], Ci[:, (j + 1) % r]
            ok = (a >= 0) & (b >= 0)
            aa, bb = np.where(ok, a, 0), np.where(ok, b, 0)
            st = np.where(ok, S[aa, bb], 0)
            bad |= st == 2
            bad |= ok & (FS[aa, bb] > 0)                  # the existing face is on the inside of this edge
            shared += st == 1
            lastadj += (ok & (st > 0) & (last[aa] > 0) & (last[bb] > 0)).astype(np.int64)
        if r == 4:
            for a, b in ((Ci[:, 0], Ci[:, 2]), (Ci[:, 1], Ci[:, 3])):
                ok = (a >= 0) & (b >= 0)
                aa, bb = np.where(ok, a, 0), np.where(ok, b, 0)
                bad |= ok & (S[aa, bb] > 0)               # an existing edge would run across it
        return bad, shared, lastadj

    def score(dist, Lm, ratio, adev, cdist, shared, lastadj):
        s = 2.5 * adev + 0.8 * np.log(ratio) + 0.8 * cdist / np.maximum(Lm, 1e-6) \
            + 4.0 * dist / np.maximum(Lm, 1e-6) - 0.5 * shared - 0.5 * np.minimum(lastadj, 1)
        if s_px:
            s = s + 0.5 * np.abs(np.log(np.maximum(Lm, 1e-6) / s_px))
        return s

    # --- 4 open points
    if k >= 4:
        C4 = _combos(k, 4)
        Pq = P[C4]
        o = _order_convex(Pq)
        Ci = np.take_along_axis(C4, o, axis=1)
        Q = P[Ci]
        valid, dist, Lm, ratio, adev, cdist = _poly_metrics(Q, M, MIN_ANG, MAX_ANG)
        bad, shared, lastadj = topo(Ci)
        valid &= ~bad
        valid &= ~_pin(Q, P, Ci, Lm, valid)
        margin = np.maximum(6.0, 0.25 * Lm)
        near_ok = dist <= np.maximum(40.0, 0.6 * Lm)
        valid &= near_ok
        sc_ = score(dist, Lm, ratio, adev, cdist, shared, lastadj)
        tier = np.where(dist <= 0.0, T_QUAD, np.where(dist <= margin, T_EDGE, T_NEAR))
        for c in np.nonzero(valid)[0]:
            out.append(Cand([pts[j] for j in Ci[c]], Q[c], sc_[c], tier[c], side, shared[c]))
    # --- 3 open points: a triangle under the cursor
    C3 = _combos(k, 3)
    Pt = P[C3]
    o = _order_convex(Pt)
    Ci3 = np.take_along_axis(C3, o, axis=1)
    T = P[Ci3]
    valid, dist, Lm, ratio, adev, cdist = _poly_metrics(T, M, math.radians(12.0), math.radians(150.0))
    bad, shared, lastadj = topo(Ci3)
    valid &= ~bad & (dist <= 0.0)
    valid &= ~_pin(T, P, Ci3, Lm, valid)
    sc_ = score(dist, Lm, ratio, adev, cdist, shared, lastadj)
    for c in np.nonzero(valid)[0]:
        out.append(Cand([pts[j] for j in Ci3[c]], T[c], sc_[c], T_TRI_HOLE if shared[c] == 3 else T_TRI, side,
                        shared[c]))
    # --- 3 open points + the cursor as the 4th corner
    info["dmin"] = dmin
    if dmin > sc.weld_px:
        C3c = np.concatenate([C3, np.full((len(C3), 1), -1, np.int64)], axis=1)
        Pc = np.concatenate([P[C3], np.broadcast_to(M, (len(C3), 1, 2))], axis=1)
        o = _order_convex(Pc)
        Cic = np.take_along_axis(C3c, o, axis=1)
        Qc = np.take_along_axis(Pc, o[:, :, None], axis=1)
        valid, dist, Lm, ratio, adev, cdist = _poly_metrics(Qc, M, CUR_MIN_ANG, CUR_MAX_ANG)
        bad, shared, lastadj = topo(Cic)
        valid &= ~bad
        valid &= ~_pin(Qc, P, Cic, Lm, valid)
        if s_px:
            valid &= Lm <= 2.5 * s_px                     # not a long reach across empty space
        sc_ = score(dist, Lm, ratio, adev, cdist, shared, lastadj) + np.where(shared == 0, 0.8, 0.0)
        for c in np.nonzero(valid)[0]:
            out.append(Cand([pts[j] if j >= 0 else -1 for j in Cic[c]], Qc[c], sc_[c], T_CURSOR, side, shared[c]))
    out.sort(key=lambda c: (c.tier, c.score))
    info["n"] = len(out)
    return out, info


def _box_subset(sc, xy, box):
    """Vertex indices and edges (vertex pairs) whose screen boxes meet box = (x0, x1, y0, y1)."""
    x0, x1, y0, y1 = box
    with np.errstate(invalid='ignore'):
        vin = np.nonzero((xy[:, 0] >= x0) & (xy[:, 0] <= x1) & (xy[:, 1] >= y0) & (xy[:, 1] <= y1))[0]
    E = sc.E
    if E is None or not len(E):
        return vin, np.zeros((0, 2), np.int64)
    a, b = xy[E[:, 0]], xy[E[:, 1]]
    with np.errstate(invalid='ignore'):
        ex0, ex1 = np.minimum(a[:, 0], b[:, 0]), np.maximum(a[:, 0], b[:, 0])
        ey0, ey1 = np.minimum(a[:, 1], b[:, 1]), np.maximum(a[:, 1], b[:, 1])
        ein = np.nonzero((ex1 >= x0) & (ex0 <= x1) & (ey1 >= y0) & (ey0 <= y1))[0]
    return vin, np.asarray(E[ein], np.int64)


def _edge_subset(sc, xy, box):
    """Edges (vertex pairs) whose screen boxes meet box; uses the screen cache's edge middles / half sizes
    when the Scene has them (sc.midhalf[id(xy)])."""
    E = sc.E
    if E is None or not len(E):
        return np.zeros((0, 2), np.int64)
    x0, x1, y0, y1 = box
    mh = getattr(sc, "midhalf", {}).get(id(xy))
    if mh is not None and mh[0] is not None and len(mh[0]) == len(E):
        mid, half = mh
        with np.errstate(invalid='ignore'):
            k = (mid[:, 0] + half >= x0) & (mid[:, 0] - half <= x1) & (mid[:, 1] + half >= y0) & \
                (mid[:, 1] - half <= y1)
        return np.asarray(E[np.nonzero(k)[0]], np.int64)
    return _box_subset(sc, xy, box)[1]


def _obstacles(sc, xy, cand_pts, pad=2.0, sub=None):
    """Vertices and edges whose screen boxes meet the candidate's box (numpy box tests; sub: a subset already
    cut out around the cursor, so each candidate only looks at a few dozen)."""
    xs = [p[0] for p in cand_pts]
    ys = [p[1] for p in cand_pts]
    box = (min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad)
    if sub is None:
        return _box_subset(sc, xy, box)
    sv, se = sub
    x0, x1, y0, y1 = box
    if len(sv):
        p = xy[sv]
        with np.errstate(invalid='ignore'):
            sv = sv[(p[:, 0] >= x0) & (p[:, 0] <= x1) & (p[:, 1] >= y0) & (p[:, 1] <= y1)]
    if len(se):
        a, b = xy[se[:, 0]], xy[se[:, 1]]
        with np.errstate(invalid='ignore'):
            k = (np.maximum(a[:, 0], b[:, 0]) >= x0) & (np.minimum(a[:, 0], b[:, 0]) <= x1) & \
                (np.maximum(a[:, 1], b[:, 1]) >= y0) & (np.minimum(a[:, 1], b[:, 1]) <= y1)
        se = se[k]
    return sv, se


def _clear_of(sc, xy, cand, sub=None):
    """No existing vertex inside / on the candidate, no existing edge crossing it (on this projection)."""
    poly = cand.pts
    own = set(v for v in cand.verts if v >= 0)
    vin, ein = _obstacles(sc, xy, poly, sub=sub)
    for i in vin:
        i = int(i)
        if i in own:
            continue
        if _on_or_inside((float(xy[i, 0]), float(xy[i, 1])), poly, 1.0):
            return False, "a vertex inside"
    n = len(poly)
    for a, b in ein:
        a, b = int(a), int(b)
        pa, pb = xy[a], xy[b]
        if pa[0] != pa[0] or pb[0] != pb[0]:
            continue
        pa, pb = (float(pa[0]), float(pa[1])), (float(pb[0]), float(pb[1]))
        for j in range(n):
            u, w = cand.verts[j], cand.verts[(j + 1) % n]
            if u >= 0 and u in (a, b) or w >= 0 and w in (a, b):
                continue
            if _cross_seg(poly[j], poly[(j + 1) % n], pa, pb):
                return False, "an edge across it"
        if a in own and b in own:
            continue
        # an edge from one of its corners into its inside
        for u, q in ((a, pb), (b, pa)):
            if u in own and _inside_poly(q, poly, 0.5):
                return False, "an edge into it"
        if a not in own and b not in own:
            mid = ((pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2)
            if _inside_poly(mid, poly, 0.5):
                return False, "an edge inside"
    return True, ""


def _fold_ok(points_w, normal=None):
    """Both diagonal splits of the quad face the same way (no bow-tie / fold in 3D); with normal, also not
    standing on edge to the surface."""
    if len(points_w) == 3:
        return (points_w[1] - points_w[0]).cross(points_w[2] - points_w[0]).length > 1e-12
    a, b, c, d = points_w
    n1 = (b - a).cross(c - a)
    n2 = (c - a).cross(d - a)
    n3 = (c - b).cross(d - b)
    n4 = (d - b).cross(a - b)
    if min(n1.length, n2.length, n3.length, n4.length) < 1e-14:
        return False
    if n1.dot(n2) <= 0 or n3.dot(n4) <= 0:
        return False
    if normal is not None:
        n = n1 + n2
        if n.length > 0 and abs(n.normalized().dot(normal)) < 0.15:
            return False
    return True


def validate(sc, cand, xy):
    """The full check of one candidate. Fills cand.cursor_w for a quad with a new point."""
    bm = sc.bm
    real = [v for v in cand.verts if v >= 0]
    if len(real) == len(cand.verts):
        vs = [bm.verts[i] for i in real]
        if bm.faces.get(vs) is not None:
            return False, "exists"
    ok, why = _clear_of(sc, xy, cand, sc._subs.get(id(xy)))
    if not ok:
        return False, why
    for other in getattr(sc, "_other_xy", ()):          # the other half's geometry, seen on this side
        if other is not None:
            ok, why = _clear_of(sc, other, cand, sc._subs.get(id(other)))
            if not ok:
                return False, "mirror: " + why
    pw = []
    for v in cand.verts:
        if v >= 0:
            p = sc.world(v)
            if cand.side == 1 and sc.mirror_w is not None:
                p = sc.mirror_w @ p                   # where the image is seen
            pw.append(p)
        else:
            h = sc.cursor_hit()
            if h is None:
                return False, "no surface under the cursor"
            pw.append(h[0])
    if cand.has_cursor:
        L3 = [(pw[i] - pw[(i + 1) % len(pw)]).length for i in range(len(pw))]
        if min(L3) <= 0 or max(L3) / min(L3) > 6.0:
            return False, "depth jump"
    nrm = None
    if sc.normal_at is not None:
        try:
            nrm = sc.normal_at(sum(pw, pw[0] * 0) / len(pw))
        except Exception:
            nrm = None
    if not _fold_ok(pw, nrm):
        return False, "folded"
    if sc.plane_side is not None:
        ds = [sc.plane_side(v) for v in real]
        if cand.has_cursor and sc.plane_side_w is not None:
            h = sc.cursor_hit()
            p = h[0]
            if cand.side == 1 and sc.mirror_w is not None:
                p = sc.mirror_w @ p
            ds.append(sc.plane_side_w(p))
        if any(d > 0 for d in ds) and any(d < 0 for d in ds):
            return False, "across the mirror plane"
    if cand.has_cursor:
        h = sc.cursor_hit()
        p = h[0]
        if cand.side == 1 and sc.mirror_w is not None:
            p = sc.mirror_w @ p                       # the new point is made on the real half
        cand.cursor_w = (p, h[1])
    return True, ""


def find(sc, mouse, nth=0):
    """The face Shift would make at mouse (a Cand) or None. sc: a Scene. nth: the nth-best valid face instead
    (Shift + wheel cycles through the alternatives; it wraps round)."""
    if np is None or sc.xy is None or len(sc.xy) != len(sc.bm.verts):
        return None
    sides = [(0, sc.xy)]
    if sc.img is not None and len(sc.img) == len(sc.xy):
        sides.append((1, sc.img))
    allc = []
    sc.stats = {}
    mx, my = float(mouse[0]), float(mouse[1])
    big = R_PX + 4
    gs = {s_: _gather(sc, xy, mouse) for s_, xy in sides}
    sc._subs = {}
    for s_, xy in sides:
        g = gs[s_]
        vin = np.asarray(g[3], np.int64) if g is not None else np.zeros(0, np.int64)
        sc._subs[id(xy)] = (vin, _edge_subset(sc, xy, (mx - big, mx + big, my - big, my + big)))
    for side, xy in sides:
        others = [x for s, x in sides if s != side]
        extra = []
        for s2, _x in sides:                           # the mouse over a face of the other half: nothing
            if s2 != side and gs[s2] is not None:
                extra = gs[s2][1]
        if gs[side] is None:
            continue
        cands, info = search_side(sc, xy, mouse, side, extra, gs[side])
        sc.stats[side] = info
        allc += [(c, xy, others) for c in cands]
    allc.sort(key=lambda t: (t[0].tier, t[0].score))
    tried = 0
    good = []
    want = max(0, int(nth))
    for c, xy, others in allc:
        if tried >= TOP + 3 * want:
            break
        tried += 1
        sc._other_xy = others
        ok, why = validate(sc, c, xy)
        if ok:
            if any(set(g.verts) == set(c.verts) and g.side == c.side for g in good):
                continue
            good.append(c)
            if len(good) > want:
                break
    sc.stats["tried"] = tried
    sc.stats["valid"] = len(good)
    if not good:
        return None
    return good[want % len(good)] if len(good) <= want else good[want]


def register():
    pass


def unregister():
    pass
