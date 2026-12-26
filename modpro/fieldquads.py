# SPDX-License-Identifier: GPL-3.0-or-later
# Portions adapted from Instant Meshes (https://github.com/wjakob/instant-meshes),
# Copyright (c) 2015 Wenzel Jakob, BSD 3-Clause License — see licenses/BSD-3-Clause-InstantMeshes.txt
"""Field-aligned quad layout (Instant Meshes style, numpy only).

Used by Quad Cage (every patch between hard edges) and Auto Quads (the whole surface, guide strokes included).

1. Cross field (4-RoSy): the smoothest field of directions, solved globally as one sparse complex linear system
   (conjugate gradients, Knoeppel et al. 2013). Hard edges / patch borders / guide strokes fix the direction along
   themselves; where the surface bends one way more than the other the field leans to the principal curvature
   (soft term weighted by the anisotropy), so loops run around a cylinder or a torus instead of across it.
2. Position field: a square lattice of spacing H floating on the surface (Jakob et al. 2015, extrinsic form): seeded
   by a breadth-first sweep from the borders, then smoothed (Jacobi). Borders and strokes put a lattice line on
   themselves; corners put a lattice node on themselves.
3. Extraction: vertices whose lattice nodes coincide merge into one cluster; unit lattice steps become edges; cells
   (4-cycles turning ~90 degrees) become quads; the few leftover holes (the singularities) become one polygon.
4. Borders: the layout stops one row short of a fixed border (Quad Cage: the hard-edge sampling shared with the
   next patch) and a strip of quads zips the two together, so neighbouring patches always meet exactly.

Everything is checked (manifold, no folds, same topology as the patch); a patch that fails keeps the old layout.
"""
import math
from collections import deque

import numpy as np

AQ = np.array([0.0, 1.0, 0.0, 1.0])
BQ = np.array([0.0, 0.0, 1.0, 1.0])


# ---------------------------------------------------------------------------------------------------------------
# mesh helpers
# ---------------------------------------------------------------------------------------------------------------

def _norm(a, eps=1e-20):
    n = np.sqrt((a * a).sum(-1, keepdims=True))
    return a / np.maximum(n, eps)


def _dot(a, b):
    return (a * b).sum(-1)


def topology(F):
    """Unique undirected edges (E, 2) of a triangle array."""
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    e.sort(axis=1)
    return np.unique(e, axis=0)


def vertex_normals(V, F):
    fn = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    N = np.zeros_like(V)
    for k in range(3):
        np.add.at(N, F[:, k], fn)
    return _norm(N)


def frames(N):
    ax = np.eye(3)[np.argmin(np.abs(N), axis=1)]
    e1 = _norm(np.cross(N, ax))
    e2 = np.cross(N, e1)
    return e1, e2


def _bc(idx, w, n):
    if np.iscomplexobj(w):
        return np.bincount(idx, w.real, n) + 1j * np.bincount(idx, w.imag, n)
    return np.bincount(idx, w, n)


# ---------------------------------------------------------------------------------------------------------------
# 1. cross field
# ---------------------------------------------------------------------------------------------------------------

def curvature_target(V, N, E, e1, e2):
    """Per vertex: (unit 4-RoSy principal direction as a complex number in the local frame, anisotropy |k1 - k2|)."""
    n = len(V)
    I = np.concatenate([E[:, 0], E[:, 1]])
    J = np.concatenate([E[:, 1], E[:, 0]])
    dp = V[J] - V[I]
    dn = N[J] - N[I]
    x, y = _dot(dp, e1[I]), _dot(dp, e2[I])
    nx, ny = _dot(dn, e1[I]), _dot(dn, e2[I])
    # least squares S: dn = S dp  ->  S = (sum dn dp^T)(sum dp dp^T)^-1
    pxx, pxy, pyy = _bc(I, x * x, n), _bc(I, x * y, n), _bc(I, y * y, n)
    nxx, nxy, nyx, nyy = _bc(I, nx * x, n), _bc(I, nx * y, n), _bc(I, ny * x, n), _bc(I, ny * y, n)
    det = pxx * pyy - pxy * pxy
    ok = np.abs(det) > 1e-30
    det = np.where(ok, det, 1.0)
    ixx, ixy, iyy = pyy / det, -pxy / det, pxx / det
    s00 = nxx * ixx + nxy * ixy
    s01 = nxx * ixy + nxy * iyy
    s10 = nyx * ixx + nyy * ixy
    s11 = nyx * ixy + nyy * iyy
    b = 0.5 * (s01 + s10)
    z = (s00 - s11) + 2j * b
    mag = np.abs(z)
    z4 = np.where(mag > 1e-12, (z / np.maximum(mag, 1e-12)) ** 2, 0)
    mag = np.where(ok, mag, 0.0)
    return z4, mag


def cross_field(V, N, E, fixed_dir=None, curv=0.5, H=1.0, iters=400, tol=1e-7, smooth_curv=True):
    """4-RoSy field. fixed_dir: (n, 3) array with NaN rows for free vertices (others: a tangent the field must
    follow). curv: weight of the principal-curvature alignment. Returns (Q unit tangent per vertex, e1, e2)."""
    n = len(V)
    e1, e2 = frames(N)
    I, J = E[:, 0], E[:, 1]
    d = V[J] - V[I]
    ai = np.arctan2(_dot(d, e2[I]), _dot(d, e1[I]))
    aj = np.arctan2(_dot(d, e2[J]), _dot(d, e1[J]))
    r = np.exp(4j * (ai - aj))                # u_i ~ r * u_j
    II = np.concatenate([I, J])
    JJ = np.concatenate([J, I])
    RR = np.concatenate([r, np.conj(r)])
    deg = np.bincount(II, minlength=n).astype(float)

    alpha = np.zeros(n)
    target = np.zeros(n, complex)
    if curv > 0:
        z4, mag = curvature_target(V, N, E, e1, e2)
        # smooth the principal directions over about a lattice cell (bumps and noise make them flicker), then
        # trust them only where they stay coherent
        z = z4 * mag
        ln = np.sqrt(((V[J] - V[I]) ** 2).sum(-1)).mean() if len(I) else H
        steps = int(np.clip((H / max(ln, 1e-12)) ** 2, 4, 60))
        for _s in range(steps):
            z = (z + _bc(II, RR * z[JJ], n)) / (1.0 + deg)
        zm = np.abs(z)
        target = np.where(zm > 1e-12, z / np.maximum(zm, 1e-12), 0)
        coh = zm / np.maximum(_bc(II, np.ones(len(II)), n) * 0 + mag, 1e-12)      # 1 = all neighbours agree
        k = np.clip(zm * H, 0.0, 1.5) * np.clip(coh, 0.0, 1.0)
        alpha = curv * k * k * 4.0
    fixed = np.zeros(n, bool)
    g = np.zeros(n, complex)
    if fixed_dir is not None:
        fixed = ~np.isnan(fixed_dir[:, 0])
        if fixed.any():
            fd = fixed_dir[fixed]
            ang = np.arctan2(_dot(fd, e2[fixed]), _dot(fd, e1[fixed]))
            g[fixed] = np.exp(4j * ang)
    free = ~fixed
    if not free.any():
        u = g
    else:
        eps = 1e-6
        has_anchor = fixed.any() or (alpha > 1e-3).sum() > max(3, 0.002 * n)

        def amul(x):
            y = (deg + alpha + eps) * x - _bc(II, RR * x[JJ], n)
            y[fixed] = 0.0
            return y

        def cg(b, x0):
            x = x0.copy()
            x[fixed] = g[fixed]
            # residual with fixed values folded into the right side
            rres = b - amul_full(x)
            rres[fixed] = 0.0
            p = rres.copy()
            rs = np.vdot(rres, rres).real
            b2 = max(np.vdot(b, b).real, 1e-30)
            for _k in range(iters):
                if rs < tol * tol * b2:
                    break
                Ap = amul(p)
                pAp = np.vdot(p, Ap).real
                if abs(pAp) < 1e-30:
                    break
                a = rs / pAp
                x += a * p
                rres -= a * Ap
                rs2 = np.vdot(rres, rres).real
                p = rres + (rs2 / rs) * p
                rs = rs2
            return x

        def amul_full(x):
            y = (deg + alpha + eps) * x - _bc(II, RR * x[JJ], n)
            return y

        if has_anchor:
            b = alpha * target
            b[fixed] = 0.0
            u = cg(b, np.where(fixed, g, target))
        else:
            # no anchor: smoothest field = lowest eigenvector (inverse power iteration)
            rng = np.random.default_rng(1)
            u = np.exp(1j * rng.uniform(0, 2 * np.pi, n)) + alpha * target
            for _k in range(6):
                u = cg(u / max(np.abs(u).max(), 1e-30), u)
        if smooth_curv:
            pass
    ang = np.angle(u) / 4.0
    Q = e1 * np.cos(ang)[:, None] + e2 * np.sin(ang)[:, None]
    Q[np.abs(u) < 1e-12] = e1[np.abs(u) < 1e-12]
    return _norm(Q), e1, e2


def smooth_orientations(V, N, Q, E, fixed=None, iters=60, col=None):
    """Instant-Meshes style non-linear smoothing of the unit 4-RoSy field (Gauss-Seidel by colour classes): the
    linear solve leaves a few high-order singularities where the field shrinks; this splits them into the +-1/4
    ones a quad layout needs."""
    n = len(V)
    if col is None:
        col = _coloring(E, n)
    I = np.concatenate([E[:, 0], E[:, 1]])
    J = np.concatenate([E[:, 1], E[:, 0]])
    classes = []
    for c in range(int(col.max()) + 1 if n else 0):
        mask = col[I] == c
        verts = np.nonzero(col == c)[0]
        if fixed is not None:
            verts = verts[~fixed[verts]]
            mask &= ~fixed[I]
        if len(verts):
            classes.append((verts, I[mask], J[mask]))
    Q = Q.copy()
    for _it in range(iters):
        for verts, Ic, Jc in classes:
            qi, ni, qj, nj = Q[Ic], N[Ic], Q[Jc], N[Jc]
            A = [qi, np.cross(ni, qi)]
            B = [qj, np.cross(nj, qj)]
            best = np.full(len(Ic), -1.0)
            out = np.zeros_like(qj)
            for a in range(2):
                for b in range(2):
                    dp = _dot(A[a], B[b])
                    sc = np.abs(dp)
                    better = sc > best
                    best = np.where(better, sc, best)
                    # B[b] rotated into A[a]'s place, expressed as a rotation of q_j that lines up with q_i
                    cand = np.sign(dp + 1e-30)[:, None] * B[b]
                    if a == 1:      # A[1] = n x q_i  ->  the matching q direction is -n x cand
                        cand = -np.cross(ni, cand)
                    out = np.where(better[:, None], cand, out)
            acc = np.zeros((n, 3))
            for k in range(3):
                acc[:, k] = np.bincount(Ic, out[:, k], n)
            qn = Q[verts] + acc[verts]
            nv = N[verts]
            qn = qn - nv * _dot(qn, nv)[:, None]
            Q[verts] = _norm(qn)
    return Q


# ---------------------------------------------------------------------------------------------------------------
# 2. position field (extrinsic, Jakob et al. 2015)
# ---------------------------------------------------------------------------------------------------------------

# Adapted from Instant Meshes src/field.cpp (middle_point), BSD-3-Clause, (c) 2015 Wenzel Jakob.
def _middle(p0, n0, p1, n1):
    n0p0, n0p1 = _dot(n0, p0), _dot(n0, p1)
    n1p0, n1p1 = _dot(n1, p0), _dot(n1, p1)
    n0n1 = _dot(n0, n1)
    den = 1.0 / (1.0 - n0n1 * n0n1 + 1e-4)
    l0 = 2.0 * (n0p1 - n0p0 - n0n1 * (n1p0 - n1p1)) * den
    l1 = 2.0 * (n1p0 - n1p1 - n0n1 * (n0p1 - n0p0)) * den
    return 0.5 * (p0 + p1) - 0.25 * (n0 * l0[:, None] + n1 * l1[:, None])


# Adapted from Instant Meshes src/field.cpp (position_floor / position_round / compat_position_extrinsic),
# BSD-3-Clause, (c) 2015 Wenzel Jakob.
def _floor(o, q, t, p, H):
    d = p - o
    return o + q * (np.floor(_dot(q, d) / H) * H)[:, None] + t * (np.floor(_dot(t, d) / H) * H)[:, None]


def _round(o, q, t, p, H):
    d = p - o
    return o + q * (np.round(_dot(q, d) / H) * H)[:, None] + t * (np.round(_dot(t, d) / H) * H)[:, None]


def compat_pos(V, N, Q, T, O, I, J, H):
    """For edges (I, J): the pair of lattice points (one of each vertex's lattice) closest to each other near the
    middle of the edge."""
    mid = _middle(V[I], N[I], V[J], N[J])
    o0 = _floor(O[I], Q[I], T[I], mid, H)
    o1 = _floor(O[J], Q[J], T[J], mid, H)
    c0 = o0[:, None, :] + (Q[I][:, None, :] * AQ[None, :, None] + T[I][:, None, :] * BQ[None, :, None]) * H
    c1 = o1[:, None, :] + (Q[J][:, None, :] * AQ[None, :, None] + T[J][:, None, :] * BQ[None, :, None]) * H
    dd = ((c0[:, :, None, :] - c1[:, None, :, :]) ** 2).sum(-1).reshape(len(I), 16)
    k = np.argmin(dd, axis=1)
    ar = np.arange(len(I))
    return c0[ar, k // 4], c1[ar, k % 4]


def _coloring(E, n):
    """Greedy graph colouring: classes of vertices with no edge inside (for Gauss-Seidel sweeps in numpy)."""
    adj = adjacency(E, n)
    col = np.full(n, -1)
    for i in range(n):
        used = {col[j] for j in adj[i] if col[j] >= 0}
        c = 0
        while c in used:
            c += 1
        col[i] = c
    return col


def _smooth_positions(V, N, Q, T, O, E, H, constrain, iters, col=None):
    """Gauss-Seidel by colour classes: every neighbour votes with its own lattice point nearest to the vertex's
    current one (so votes never straddle a cell), the vertex takes the mean, back on its tangent plane, rounded to
    the lattice node nearest to it."""
    n = len(V)
    if col is None:
        col = _coloring(E, n)
    I = np.concatenate([E[:, 0], E[:, 1]])
    J = np.concatenate([E[:, 1], E[:, 0]])
    classes = []
    for c in range(int(col.max()) + 1 if n else 0):
        mask = col[I] == c
        verts = np.nonzero(col == c)[0]
        if len(verts):
            classes.append((verts, I[mask], J[mask]))
    deg = np.bincount(I, minlength=n).astype(float)
    for _it in range(iters):
        for verts, Ic, Jc in classes:
            d = O[Ic] - O[Jc]
            v = (O[Jc] + Q[Jc] * (np.round(_dot(Q[Jc], d) / H) * H)[:, None]
                 + T[Jc] * (np.round(_dot(T[Jc], d) / H) * H)[:, None])
            acc = np.zeros((n, 3))
            for k in range(3):
                acc[:, k] = np.bincount(Ic, v[:, k] - O[Ic, k], n)
            Ov = O[verts] + acc[verts] / (1.0 + deg[verts])[:, None]
            Nv, Vv = N[verts], V[verts]
            Ov = Ov - Nv * _dot(Nv, Ov - Vv)[:, None]
            O[verts] = _round(Ov, Q[verts], T[verts], Vv, H)
        O = constrain(O)
    return O


def _constrainer(V, N, line_dir, point_mask):
    lm = None if line_dir is None else ~np.isnan(line_dir[:, 0])
    if lm is not None and not lm.any():
        lm = None
    m_perp = _norm(np.cross(N[lm], line_dir[lm])) if lm is not None else None
    pm = point_mask if point_mask is not None and point_mask.any() else None

    def constrain(O):
        if lm is not None:
            Ol = O[lm]
            O[lm] = Ol + m_perp * _dot(m_perp, V[lm] - Ol)[:, None]
        if pm is not None:
            O[pm] = V[pm]
        return O
    return constrain, lm


def _bfs_seed(V, N, Q, T, E, H, adj, first):
    n = len(V)
    O = V.copy()
    seen = np.zeros(n, bool)
    parent = np.full(n, -1)
    layers = []
    for s0 in list(first) + list(range(n)):
        if seen[s0]:
            continue
        seen[s0] = True
        frontier = [s0]
        while frontier:
            nxt = []
            for i in frontier:
                for j in adj[i]:
                    if not seen[j]:
                        seen[j] = True
                        parent[j] = i
                        nxt.append(j)
            if nxt:
                layers.append(np.array(nxt))
            frontier = nxt
    for L in layers:
        P = parent[L]
        op = O[P]
        op = op - N[L] * _dot(N[L], op - V[L])[:, None]
        O[L] = _round(op, Q[L], T[L], V[L], H)
    return O


def coarsen(V, N, Q, E, line_dir, point_mask):
    """One hierarchy level: a greedy matching of short edges with similar normals; each pair becomes one vertex.
    Returns (V, N, Q, E, line_dir, point_mask, parent) or None when it no longer shrinks."""
    n = len(V)
    I, J = E[:, 0], E[:, 1]
    ln = np.sqrt(((V[I] - V[J]) ** 2).sum(-1)) + 1e-12
    sc = _dot(N[I], N[J]) / ln
    order = np.argsort(-sc, kind='stable')
    mate = np.full(n, -1)
    Il, Jl = I.tolist(), J.tolist()
    for k in order.tolist():
        i, j = Il[k], Jl[k]
        if mate[i] < 0 and mate[j] < 0:
            mate[i] = j
            mate[j] = i
    parent = np.full(n, -1)
    nc = 0
    rep = []
    for i in range(n):
        if parent[i] >= 0:
            continue
        parent[i] = nc
        j = mate[i]
        if j >= 0:
            parent[j] = nc
        rep.append((i, j))
        nc += 1
    if nc > 0.9 * n:
        return None
    lm = np.zeros(n, bool) if line_dir is None else ~np.isnan(line_dir[:, 0])
    pm = np.zeros(n, bool) if point_mask is None else point_mask
    Vc = np.zeros((nc, 3))
    Nc = np.zeros((nc, 3))
    Qc = np.zeros((nc, 3))
    Lc = np.full((nc, 3), np.nan)
    Pc = np.zeros(nc, bool)
    for c, (i, j) in enumerate(rep):
        if j < 0:
            Vc[c], Nc[c], Qc[c] = V[i], N[i], Q[i]
            if lm[i]:
                Lc[c] = line_dir[i]
            Pc[c] = pm[i]
            continue
        Nc[c] = N[i] + N[j]
        Qc[c] = Q[i]
        # a constrained member keeps its place (the lattice line / node must stay where it is)
        if pm[i] or pm[j]:
            k = i if pm[i] else j
            Vc[c] = V[k]
            Pc[c] = True
        elif lm[i] or lm[j]:
            k = i if lm[i] else j
            Vc[c] = V[k]
            Lc[c] = line_dir[k]
        else:
            Vc[c] = 0.5 * (V[i] + V[j])
    Nc = _norm(Nc)
    Qc = _norm(Qc - Nc * _dot(Qc, Nc)[:, None])
    Ec = np.stack([parent[I], parent[J]], -1)
    Ec = Ec[Ec[:, 0] != Ec[:, 1]]
    Ec.sort(axis=1)
    Ec = np.unique(Ec, axis=0)
    lc = Lc - Nc * _dot(np.nan_to_num(Lc), Nc)[:, None]
    lc = np.where(np.isnan(Lc), np.nan, _norm(np.nan_to_num(lc)))
    return Vc, Nc, Qc, Ec, lc, Pc, parent


def position_field(V, N, Q, E, H, line_dir=None, point_mask=None, seeds=None, iters=60, adj=None, coarse_iters=200):
    """Lattice origin per vertex (a lattice point near the vertex). line_dir: (n, 3) NaN rows except vertices a
    lattice line must pass through (along that tangent); point_mask: vertices that are lattice nodes themselves.
    Solved coarse to fine on a matching hierarchy, so the lattice is coherent over the whole surface."""
    levels = [(V, N, Q, E, line_dir, point_mask, None)]
    while len(levels[-1][0]) > 150 and len(levels) < 14:
        Vl, Nl, Ql, El, Ll, Pl, _p = levels[-1]
        nxt = coarsen(Vl, Nl, Ql, El, Ll, Pl)
        if nxt is None:
            break
        levels.append(nxt)
    O = None
    for li in range(len(levels) - 1, -1, -1):
        Vl, Nl, Ql, El, Ll, Pl, _p = levels[li]
        Tl = np.cross(Nl, Ql)
        constrain, lm = _constrainer(Vl, Nl, Ll, Pl)
        if O is None:
            first = list(seeds) if seeds is not None else []
            if lm is not None:
                first += list(np.nonzero(lm)[0][:1])
            O = _bfs_seed(Vl, Nl, Ql, Tl, El, H, adjacency(El, len(Vl)), first)
            O = constrain(O)
            O = _smooth_positions(Vl, Nl, Ql, Tl, O, El, H, constrain, coarse_iters)
        else:
            parent = levels[li + 1][6]
            op = O[parent]
            op = op - Nl * _dot(Nl, op - Vl)[:, None]
            O = _round(op, Ql, Tl, Vl, H)
            O = constrain(O)
            O = _smooth_positions(Vl, Nl, Ql, Tl, O, El, H, constrain, iters)
    return O, np.cross(N, Q)


def adjacency(E, n):
    adj = [[] for _ in range(n)]
    for a, b in E.tolist():
        adj[a].append(b)
        adj[b].append(a)
    return adj


# ---------------------------------------------------------------------------------------------------------------
# 3. extraction
# ---------------------------------------------------------------------------------------------------------------

class _UF:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, a):
        p = self.p
        while p[a] != a:
            p[a] = p[p[a]]
            a = p[a]
        return a


def extract(V, N, Q, T, O, E, H, keep_apart=None, exclude=None):
    """Clusters (merged vertices) and the cell faces between them. keep_apart: vertices that must stay in different
    clusters (border anchors); exclude: vertices left out (their clusters are dropped). Returns
    (cluster positions (k,3), cluster normals, cluster frames Q, faces as lists of cluster ids (CCW), cluster of each
    vertex (-1 = dropped), adjacency sets)."""
    n = len(V)
    I, J = E[:, 0], E[:, 1]
    a, b = compat_pos(V, N, Q, T, O, I, J, H)
    d = (a - O[I]) - (b - O[J])                    # node_j - node_i
    x = np.round(_dot(d, Q[I]) / H).astype(int)
    y = np.round(_dot(d, T[I]) / H).astype(int)
    err = np.sqrt(((a - b) ** 2).sum(-1))
    zero = (x == 0) & (y == 0)
    unit = (np.abs(x) + np.abs(y)) == 1
    uf = _UF(n)
    anchor = {}
    if keep_apart is not None:
        for i in np.nonzero(keep_apart)[0].tolist():
            anchor[i] = i
    order = np.nonzero(zero)[0]
    order = order[np.argsort(err[order], kind='stable')]
    for k in order.tolist():
        ra, rb = uf.find(int(I[k])), uf.find(int(J[k]))
        if ra == rb:
            continue
        if ra in anchor and rb in anchor:
            continue
        if rb in anchor:
            ra, rb = rb, ra
        uf.p[rb] = ra
    root = np.array([uf.find(i) for i in range(n)])
    roots, cid = np.unique(root, return_inverse=True)
    k = len(roots)
    drop = np.zeros(k, bool)
    if exclude is not None and exclude.any():
        drop[np.unique(cid[exclude])] = True
    cnt = np.bincount(cid, minlength=k).astype(float)
    P = np.stack([np.bincount(cid, O[:, c], k) for c in range(3)], -1) / cnt[:, None]
    NN = _norm(np.stack([np.bincount(cid, N[:, c], k) for c in range(3)], -1))
    # cluster frame: the member closest to the cluster centre
    dist = ((O - P[cid]) ** 2).sum(-1)
    best = np.full(k, -1)
    bd = np.full(k, np.inf)
    for i in np.argsort(dist).tolist():
        c = cid[i]
        if best[c] < 0:
            best[c] = i
    QQ = Q[best]
    QQ = _norm(QQ - NN * _dot(QQ, NN)[:, None])
    keep = ~drop
    adj = [set() for _ in range(k)]
    for e in np.nonzero(unit)[0].tolist():
        ca, cb = cid[I[e]], cid[J[e]]
        if ca == cb or drop[ca] or drop[cb]:
            continue
        adj[ca].add(cb)
        adj[cb].add(ca)
    faces = cells(P, NN, QQ, adj, keep)
    vc = np.where(keep[cid], cid, -1)
    return P, NN, QQ, faces, vc, adj


def cells(P, NN, QQ, adj, keep, lo=math.radians(35.0), hi=math.radians(150.0)):
    TT = np.cross(NN, QQ)
    faces = {}
    for A in range(len(P)):
        if not keep[A] or len(adj[A]) < 2:
            continue
        nb = list(adj[A])
        dv = P[nb] - P[A]
        ang = np.arctan2(_dot(dv, TT[A]), _dot(dv, QQ[A]))
        o = np.argsort(ang)
        nb = [nb[i] for i in o]
        ang = ang[o]
        m = len(nb)
        for i in range(m):
            B, D = nb[i], nb[(i + 1) % m]
            gap = (ang[(i + 1) % m] - ang[i]) % (2 * math.pi)
            if m == 2 and i == 1 and gap > math.pi:
                continue
            if gap < lo or gap > hi:
                continue
            cs = (adj[B] & adj[D]) - {A}
            cs = [c for c in cs if c not in adj[A]]
            if not cs:
                continue
            want = P[B] + P[D] - P[A]
            C = min(cs, key=lambda c: ((P[c] - want) ** 2).sum())
            key = frozenset((A, B, C, D))
            if len(key) == 4 and key not in faces:
                faces[key] = (A, B, C, D)
    return list(faces.values())


# ---------------------------------------------------------------------------------------------------------------
# 4. polygon soup clean-up, boundary loops, zipper
# ---------------------------------------------------------------------------------------------------------------

def manifold_faces(faces, P, NN):
    """Drop faces until every edge has at most two faces with opposite directions and the face normals agree with
    the surface. Worst-shaped faces go first."""
    def quality(f):
        pts = P[list(f)]
        c = pts.mean(0)
        nrm = NN[list(f)].mean(0)
        q = 1.0
        for i in range(len(f)):
            a, b = pts[i - 1] - pts[i], pts[(i + 1) % len(f)] - pts[i]
            la, lb = np.linalg.norm(a), np.linalg.norm(b)
            if la < 1e-12 or lb < 1e-12:
                return -1.0
            q = min(q, 1.0 - abs(np.dot(a, b) / (la * lb)))
        fn = np.cross(pts[2] - pts[0], pts[3 % len(f)] - pts[1]) if len(f) == 4 else np.cross(pts[1] - pts[0], pts[2] - pts[0])
        ln = np.linalg.norm(fn)
        if ln < 1e-14 or np.dot(fn / ln, nrm) < 0.3:
            return -1.0
        return q
    qs = [(quality(f), f) for f in faces]
    qs.sort(key=lambda x: -x[0])
    used = set()
    out = []
    for q, f in qs:
        if q < 0.05:
            continue
        hes = [(f[i], f[(i + 1) % len(f)]) for i in range(len(f))]
        if any(h in used for h in hes):
            continue
        used.update(hes)
        out.append(f)
    return out


def clean_pinches(faces, rounds=12):
    """Drop faces until no vertex has two separate fans (a pinch), and keep the biggest edge-connected piece."""
    faces = list(faces)
    for _r in range(rounds):
        he = {}
        for k, f in enumerate(faces):
            for i in range(len(f)):
                he[(f[i], f[(i + 1) % len(f)])] = k
        out = {}
        for (a, b) in he:
            if (b, a) not in he:
                out[a] = out.get(a, 0) + 1
        bad = {v for v, c in out.items() if c > 1}
        if not bad:
            break
        faces = [f for f in faces if not bad.intersection(f)]
    # biggest piece (edge-connected)
    if not faces:
        return faces
    ef = {}
    for k, f in enumerate(faces):
        for i in range(len(f)):
            ef.setdefault(frozenset((f[i], f[(i + 1) % len(f)])), []).append(k)
    comp = [-1] * len(faces)
    best, bestn = 0, 0
    c = 0
    for s in range(len(faces)):
        if comp[s] >= 0:
            continue
        stack, n = [s], 0
        comp[s] = c
        while stack:
            k = stack.pop()
            n += 1
            f = faces[k]
            for i in range(len(f)):
                for g in ef[frozenset((f[i], f[(i + 1) % len(f)]))]:
                    if comp[g] < 0:
                        comp[g] = c
                        stack.append(g)
        if n > bestn:
            best, bestn = c, n
        c += 1
    return [f for k, f in enumerate(faces) if comp[k] == best]


def boundary_loops(faces):
    """Loops of half-edges used by one face only. None if a vertex has two outgoing boundary half-edges (pinch)."""
    he = set()
    for f in faces:
        for i in range(len(f)):
            he.add((f[i], f[(i + 1) % len(f)]))
    nxt = {}
    for a, b in he:
        if (b, a) not in he:
            if a in nxt:
                return None
            nxt[a] = b
    loops, seen = [], set()
    for s in list(nxt):
        if s in seen:
            continue
        loop, v = [], s
        while v not in seen:
            seen.add(v)
            loop.append(v)
            v = nxt.get(v)
            if v is None:
                return None
        if v != s:
            return None
        loops.append(loop)
    return loops


def zipper(A, B, PA, PB, corner=None):
    """Faces joining loop A (positions PA) and loop B (PB), both running the same way round, the strip on the
    left of A. The rungs (A-B edges) are chosen by dynamic programming (shortest total length), then consecutive
    triangles pair into quads; at a corner of A two triangles that share it make the corner quad.
    Returns (faces as lists of ('a', i) / ('b', j), B as rotated)."""
    na, nb = len(A), len(B)
    corner = corner if corner is not None else [False] * na
    D = np.sqrt(((PA[:, None, :] - PB[None, :, :]) ** 2).sum(-1))
    i0, j0 = np.unravel_index(np.argmin(D), D.shape)
    ai = [(i0 + k) % na for k in range(na + 1)]
    bj = [(j0 + k) % nb for k in range(nb + 1)]
    R = D[np.ix_(ai, bj)]
    INF = 1e30
    cost = np.full((na + 1, nb + 1), INF)
    back = np.zeros((na + 1, nb + 1), np.int8)
    cost[0, 0] = R[0, 0]
    for i in range(na + 1):
        for j in range(nb + 1):
            if i == 0 and j == 0:
                continue
            c1 = cost[i - 1, j] if i > 0 else INF
            c2 = cost[i, j - 1] if j > 0 else INF
            if c1 <= c2:
                cost[i, j] = c1 + R[i, j]
                back[i, j] = 1          # came by an A step
            else:
                cost[i, j] = c2 + R[i, j]
                back[i, j] = 2          # came by a B step
    steps = []
    i, j = na, nb
    while i > 0 or j > 0:
        if back[i, j] == 1:
            i -= 1
            steps.append(('A', i, j))
        else:
            j -= 1
            steps.append(('B', i, j))
    steps.reverse()
    tri = []
    for t, i, j in steps:
        if t == 'A':
            tri.append(('A', [('a', ai[i]), ('a', ai[i + 1]), ('b', bj[j])], i, j))
        else:
            tri.append(('B', [('a', ai[i]), ('b', bj[j + 1]), ('b', bj[j])], i, j))
    m = len(tri)
    used = [False] * m
    faces = [None] * m
    # corner quads first: two A steps around a corner of A, or two B steps fanning from a corner of A
    for k in range(m):
        k2 = (k + 1) % m
        if used[k] or used[k2] or k2 == k:
            continue
        t1, t2 = tri[k], tri[k2]
        if t1[0] == 'A' and t2[0] == 'A' and corner[ai[t2[2]]]:
            faces[k] = [t1[1][0], t1[1][1], t2[1][1], t1[1][2]]
            used[k] = used[k2] = True
        elif t1[0] == 'B' and t2[0] == 'B' and corner[ai[t1[2]]]:
            faces[k] = [t1[1][0], t2[1][1], t1[1][1], t1[1][2]]
            used[k] = used[k2] = True
    for k in range(m):
        k2 = (k + 1) % m
        if used[k] or used[k2] or k2 == k:
            continue
        t1, t2 = tri[k], tri[k2]
        if t1[0] != t2[0]:
            if t1[0] == 'A':
                faces[k] = [t1[1][0], t1[1][1], t2[1][1], t1[1][2]]
            else:
                faces[k] = [t1[1][0], t2[1][0] if False else t2[1][1], t1[1][1], t1[1][2]]
                faces[k] = [t1[1][0], t2[1][1], t1[1][1], t1[1][2]]
            used[k] = used[k2] = True
    out = []
    for k in range(m):
        if faces[k] is not None:
            out.append(faces[k])
        elif not used[k]:
            out.append(tri[k][1])
    return out, B


def subdivide(V, F, mid_fn):
    """1-to-4 triangle split. mid_fn(i, j) -> position of the midpoint of edge (i, j) (projected by the caller).
    Returns (V2, F2, edge array, midpoint index per edge)."""
    E = topology(F)
    key = {(int(a), int(b)): k for k, (a, b) in enumerate(E.tolist())}
    n = len(V)
    mids = np.array([mid_fn(int(a), int(b)) for a, b in E.tolist()]) if len(E) else np.zeros((0, 3))
    V2 = np.concatenate([V, mids])

    def m(a, b):
        return n + key[(a, b) if a < b else (b, a)]
    F2 = []
    for a, b, c in F.tolist():
        ab, bc, ca = m(a, b), m(b, c), m(c, a)
        F2 += [(a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca)]
    return V2, np.array(F2, dtype=np.int64), E, n


# ---------------------------------------------------------------------------------------------------------------
# 5. faces from the clusters: geodesic Voronoi dual on the fine mesh, then triangles paired into cells
# ---------------------------------------------------------------------------------------------------------------

def grow_labels(V, F, label, adj=None):
    """Multi-source Dijkstra on the fine mesh: every vertex gets the label of the nearest labelled vertex."""
    import heapq
    n = len(V)
    if adj is None:
        adj = adjacency(topology(F), n)
    lab = label.copy()
    dist = np.where(lab >= 0, 0.0, np.inf)
    pq = [(0.0, int(i)) for i in np.nonzero(lab >= 0)[0]]
    heapq.heapify(pq)
    Vl = V.tolist()
    while pq:
        d, i = heapq.heappop(pq)
        if d > dist[i]:
            continue
        pi = Vl[i]
        for j in adj[i]:
            pj = Vl[j]
            nd = d + math.sqrt((pi[0] - pj[0]) ** 2 + (pi[1] - pj[1]) ** 2 + (pi[2] - pj[2]) ** 2)
            if nd < dist[j]:
                dist[j] = nd
                lab[j] = lab[i]
                heapq.heappush(pq, (nd, j))
    return lab


def voronoi_dual(F, lab):
    """Triangles (in the fine winding) of every fine triangle whose corners carry three different labels."""
    L = lab[F]
    ok = (L[:, 0] != L[:, 1]) & (L[:, 1] != L[:, 2]) & (L[:, 0] != L[:, 2]) & (L >= 0).all(1)
    out = {}
    for a, b, c in L[ok].tolist():
        key = frozenset((a, b, c))
        if key not in out:
            out[key] = (a, b, c)
    return list(out.values())


def pair_cells(tris, P, NN, min_score=0.3, relaxed=False):
    """Greedy pairing of triangles into quads across their longest edge when the quad is close to a square."""
    he = {}
    for k, t in enumerate(tris):
        for i in range(3):
            he[(t[i], t[(i + 1) % 3])] = k
    cand = []
    for (a, b), k in he.items():
        k2 = he.get((b, a))
        if k2 is None or k2 <= k:
            continue
        t1, t2 = tris[k], tris[k2]
        c = [x for x in t1 if x != a and x != b][0]
        d = [x for x in t2 if x != a and x != b][0]
        # quad c, a, d, b keeps t1's winding: t1 = (a, b, c) rotated -> ... order: a -> d -> b -> c
        q = (a, d, b, c)
        pts = P[list(q)]
        nrm = NN[list(q)].mean(0)
        sc = 1.0
        for i in range(4):
            u, w = pts[i - 1] - pts[i], pts[(i + 1) % 4] - pts[i]
            lu, lw = np.linalg.norm(u), np.linalg.norm(w)
            if lu < 1e-12 or lw < 1e-12:
                sc = 0.0
                break
            sc = min(sc, 1.0 - abs(np.dot(u, w)) / (lu * lw))
            if np.dot(np.cross(w, u), nrm) <= 0:          # concave or folded corner
                sc = 0.0
                break
        # the removed edge should be the diagonal (longer than the sides)
        diag = np.linalg.norm(P[a] - P[b])
        side = np.mean([np.linalg.norm(pts[i] - pts[(i + 1) % 4]) for i in range(4)])
        if not relaxed:
            sc *= min(1.0, diag / (1.2 * side + 1e-12))
        if sc >= min_score:
            cand.append((sc, k, k2, q))
    cand.sort(key=lambda x: -x[0])
    used = set()
    quads = []
    for sc, k, k2, q in cand:
        if k in used or k2 in used:
            continue
        used.add(k)
        used.add(k2)
        quads.append(list(q))
    rest = [list(t) for k, t in enumerate(tris) if k not in used]
    return quads + rest


def face_ok(f, P, NN, min_dot=0.2):
    pts = P[list(f)]
    nrm = np.zeros(3)
    for i in range(len(f)):
        nrm += np.cross(pts[i], pts[(i + 1) % len(f)])
    ln = np.linalg.norm(nrm)
    if ln < 1e-14:
        return False
    nn = NN[list(f)].sum(0)
    lnn = np.linalg.norm(nn)
    return lnn > 1e-12 and np.dot(nrm / ln, nn / lnn) >= min_dot


def fill_holes(faces, border_he, P, NN, max_poly=4, max_fan=32):
    """Uncovered spots: faces given as vertex lists (consistent winding), border_he the half-edges the patch border
    must have. A vertex where two holes touch takes the tightest turn. Returns (polygons, loops needing a centre
    vertex) or None."""
    he = set()
    for f in faces:
        for i in range(len(f)):
            he.add((f[i], f[(i + 1) % len(f)]))
    hole = set()
    for (a, b) in he:
        if (b, a) not in he and (a, b) not in border_he:
            hole.add((b, a))
    for h in border_he:
        if h not in he:
            hole.add(h)
    outs = {}
    for a, b in hole:
        outs.setdefault(a, []).append(b)
    used = set()
    polys, fans = [], []

    def pick(u, v):
        cand = [w for w in outs.get(v, []) if (v, w) not in used]
        if not cand:
            return None
        if len(cand) == 1:
            return cand[0]
        n = NN[v]
        r = P[u] - P[v]
        r = r - n * np.dot(r, n)
        x = r / (np.linalg.norm(r) + 1e-20)
        y = np.cross(n, x)
        best, ba = None, None
        for w in cand:
            d = P[w] - P[v]
            ang = math.atan2(np.dot(d, y), np.dot(d, x)) % (2 * math.pi)
            cw = (2 * math.pi - ang) % (2 * math.pi)      # clockwise angle from the reversed incoming edge
            if ba is None or cw < ba:
                best, ba = w, cw
        return best
    for (a0, b0) in sorted(hole):
        if (a0, b0) in used:
            continue
        loop = [a0]
        used.add((a0, b0))
        u, v = a0, b0
        guard = 0
        while v != a0:
            loop.append(v)
            w = pick(u, v)
            if w is None:
                return None
            used.add((v, w))
            u, v = v, w
            guard += 1
            if guard > 4 * len(hole) + 8:
                return None
        if len(loop) < 3 or len(set(loop)) != len(loop):
            return None
        if len(loop) <= max_poly and face_ok(loop, P, NN):
            polys.append(loop)
        elif len(loop) <= max_fan:
            fans.append(loop)
        else:
            return None
    return polys, fans


def _tri_q(t, P, NN):
    """Triangle quality: min angle sine-ish, negative when it faces away from the surface."""
    pts = P[list(t)]
    n = np.cross(pts[1] - pts[0], pts[2] - pts[0])
    ln = np.linalg.norm(n)
    if ln < 1e-14:
        return -1.0
    nn = NN[list(t)].sum(0)
    if np.dot(n, nn) <= 0.2 * ln * np.linalg.norm(nn):
        return -1.0
    l2 = sum(((pts[i] - pts[(i + 1) % 3]) ** 2).sum() for i in range(3))
    return 2.0 * math.sqrt(3.0) * ln / (l2 + 1e-30)


def repair_flips(tris, P, NN, fixed_edges=(), rounds=6):
    """Edge flips (Lawson style) that turn folded / sliver triangles into good ones. fixed_edges: undirected edges
    that must stay (the patch border)."""
    tris = [tuple(t) for t in tris]
    fixed = {frozenset(e) for e in fixed_edges}
    for _r in range(rounds):
        he = {}
        for k, t in enumerate(tris):
            for i in range(3):
                he[(t[i], t[(i + 1) % 3])] = k
        q = [_tri_q(t, P, NN) for t in tris]
        bad = [k for k in range(len(tris)) if q[k] < 0.15]
        if not bad:
            break
        changed = False
        dead = set()
        for k in bad:
            if k in dead:
                continue
            t = tris[k]
            best = None
            for i in range(3):
                a, b = t[i], t[(i + 1) % 3]
                if frozenset((a, b)) in fixed:
                    continue
                k2 = he.get((b, a))
                if k2 is None or k2 in dead:
                    continue
                c = t[(i + 2) % 3]
                t2 = tris[k2]
                d = [x for x in t2 if x != a and x != b][0]
                if c == d or (c, d) in he or (d, c) in he:
                    continue
                n1, n2 = (c, a, d), (d, b, c)
                q1, q2 = _tri_q(n1, P, NN), _tri_q(n2, P, NN)
                old = min(q[k], q[k2])
                new = min(q1, q2)
                if new > old + 1e-6 and (best is None or new > best[0]):
                    best = (new, k2, n1, n2)
            if best is not None:
                _n, k2, n1, n2 = best
                tris[k] = n1
                tris[k2] = n2
                dead.add(k)
                dead.add(k2)
                changed = True
        if not changed:
            break
    return [list(t) for t in tris]


# ---------------------------------------------------------------------------------------------------------------
# 6. a whole closed surface (Auto Quads): sites = lattice clusters, faces from the Voronoi dual, split to all quads
# ---------------------------------------------------------------------------------------------------------------

def cc_split(P, faces):
    """Every polygon -> one quad per corner (centre + edge midpoints). Returns (positions, quads, kind) with kind 0
    = old vertex, 1 = edge midpoint, 2 = face centre."""
    n = len(P)
    ekey = {}
    pts = [p for p in P]
    kind = [0] * n
    quads = []
    for f in faces:
        c = len(pts)
        pts.append(P[list(f)].mean(0))
        kind.append(2)
        m = len(f)
        mids = []
        for i in range(m):
            a, b = f[i], f[(i + 1) % m]
            k = (a, b) if a < b else (b, a)
            if k not in ekey:
                ekey[k] = len(pts)
                pts.append(0.5 * (P[a] + P[b]))
                kind.append(1)
            mids.append(ekey[k])
        for i in range(m):
            quads.append((f[i], mids[i], c, mids[i - 1]))
    return np.array(pts), quads, np.array(kind)


def merge_close(S, lab, r):
    """Sites closer than r merge (they are one lattice node seen twice). Returns (S, lab)."""
    from mathutils.kdtree import KDTree
    n = len(S)
    if n < 2:
        return S, lab
    kd = KDTree(n)
    for i, p in enumerate(S.tolist()):
        kd.insert(p, i)
    kd.balance()
    uf = _UF(n)
    for i, p in enumerate(S.tolist()):
        for _co, j, _d in kd.find_range(p, r):
            if j != i:
                a, b = uf.find(i), uf.find(j)
                if a != b:
                    uf.p[max(a, b)] = min(a, b)
    root = np.array([uf.find(i) for i in range(n)])
    roots, new = np.unique(root, return_inverse=True)
    cnt = np.bincount(new).astype(float)
    S2 = np.stack([np.bincount(new, S[:, c]) for c in range(3)], -1) / cnt[:, None]
    lab2 = np.where(lab >= 0, new[np.maximum(lab, 0)], -1)
    return S2, lab2


def pair_faces(faces, S, SN):
    """Triangles paired into cells: square ones first, then (second pass) the sheared ones along a lattice seam."""
    tri = [f for f in faces if len(f) == 3]
    other = [f for f in faces if len(f) != 3]
    first = pair_cells(tri, S, SN)
    left = [f for f in first if len(f) == 3]
    second = pair_cells(left, S, SN, min_score=0.12, relaxed=True)
    return other + [f for f in first if len(f) != 3] + second


def merge_cells_and_dual(cells, tris, S, SN):
    """Lattice cells first (exact quads), then the Voronoi-dual triangles only where no cell is: the dual fills the
    gaps around singularities and along borders without re-cutting clean cells."""
    quads = manifold_faces([list(c) for c in cells], S, SN)
    used = set()
    cellsets = []
    for f in quads:
        for i in range(4):
            used.add((f[i], f[(i + 1) % 4]))
        cellsets.append(frozenset(f))
    inside = {}
    for cs in cellsets:
        for v in cs:
            inside.setdefault(v, []).append(cs)
    out = [list(f) for f in quads]
    rest = []
    for t in tris:
        ts = set(t)
        if any(ts <= cs for cs in inside.get(t[0], [])):
            continue
        rest.append(t)
    # triangles: keep those that don't reuse a half-edge (best shaped first)
    rest = manifold_faces(rest, S, SN)
    for t in rest:
        hes = [(t[i], t[(i + 1) % 3]) for i in range(3)]
        if any(h in used for h in hes):
            continue
        # an edge of a cell can only be crossed from the other side: fine; but a triangle that cuts through a cell
        # (uses a cell diagonal) is skipped
        if any(frozenset((h[0], h[1])) <= cs and (h[1], h[0]) not in used and (h[0], h[1]) not in used
               for h in hes for cs in inside.get(h[0], [])):
            continue
        used.update(hes)
        out.append(list(t))
    return out


def surface_quads(V, F, H, tang=None, curv=0.6, orient_iters=60, project=None):
    """Field-aligned polygons (mostly quads) on a closed triangle mesh (V, F), lattice spacing H. tang: (n, 3) NaN
    rows except vertices the field and a lattice line must follow (hard edges, guide strokes). project(points) ->
    (points, normals) onto the real surface. Returns (positions, polygons, info) or None."""
    E = topology(F)
    N = vertex_normals(V, F)
    if tang is None:
        tang = np.full((len(V), 3), np.nan)
    Q, _e1, _e2 = cross_field(V, N, E, tang, curv=curv, H=H)
    fixed = ~np.isnan(tang[:, 0])
    Q = smooth_orientations(V, N, Q, E, fixed=fixed, iters=orient_iters)
    adj = adjacency(E, len(V))
    O, T = position_field(V, N, Q, E, H, line_dir=tang, adj=adj)
    P, NN, _QQ, cell_faces, vc, _cadj = extract(V, N, Q, T, O, E, H)
    used = sorted({int(c) for c in vc.tolist() if c >= 0})
    cmap = {c: k for k, c in enumerate(used)}
    S = P[used]
    SN = NN[used]
    if project is not None:
        S, SN = project(S)
    lab = np.array([cmap.get(int(c), -1) for c in vc.tolist()])
    lab = grow_labels(V, F, lab, adj)
    tris = voronoi_dual(F, lab)
    cells_s = [[cmap[c] for c in f] for f in cell_faces if all(c in cmap for c in f)]
    faces = merge_cells_and_dual(cells_s, tris, S, SN)
    tq = repair_flips([f for f in faces if len(f) == 3], S, SN, {(f[i], f[(i + 1) % 4]) for f in faces
                                                                 if len(f) == 4 for i in range(4)})
    faces = [f for f in faces if len(f) == 4] + tq
    faces = [f for f in faces if face_ok(f, S, SN, 0.3)]
    for _round in range(5):
        hf = fill_holes(faces, set(), S, SN)
        if hf is None:
            return None
        polys, fans = hf
        add = []
        nS = len(S)
        for loop in fans:
            add.append(S[loop].mean(0))
            for i in range(len(loop)):
                faces.append([nS, loop[i], loop[(i + 1) % len(loop)]])
            nS += 1
        if add:
            A = np.array(add)
            AN = SN[[lp[0] for lp in fans]]
            if project is not None:
                A, AN = project(A)
            S = np.concatenate([S, A])
            SN = np.concatenate([SN, AN])
        faces += [list(p) for p in polys]
        tri_ = repair_flips([f for f in faces if len(f) == 3], S, SN)
        faces = tri_ + [f for f in faces if len(f) != 3]
        bad = [f for f in faces if not face_ok(f, S, SN)]
        if not bad:
            break
        badv = {x for f in bad for x in f}
        faces = [f for f in faces if not badv.intersection(f)]
    else:
        return None
    polys = pair_faces(faces, S, SN)
    # doublets (a vertex in only two faces) -> merge those faces
    info = {"sites": len(S), "coarse": len(polys), "tris": sum(1 for f in polys if len(f) == 3)}
    return S, polys, info


def register():
    """Nothing to register (a geometry library used by Quad Cage and Auto Quads)."""


def unregister():
    pass
