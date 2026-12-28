# Mako Mesh — 2D boolean of drawn outlines (Freehand union / subtract) and self-intersection cleanup
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""2D boolean of outlines, done on the curves before they are extruded, so the part stays one clean prism: closed,
no overlapping faces, no boolean slivers.

Method (an arrangement with side tests, robust for touching and overlapping edges): every edge of both inputs is
split where it meets any other edge; each piece is kept when the result region is on exactly one side of it (tested
a hair to its left and right with winding numbers, nonzero rule), oriented so the region is on its left; the kept
pieces are stitched into loops (at a shared point the sharpest left turn, so touching shapes stay simple loops).
Outer loops come back counter-clockwise, holes clockwise. A self-intersecting stroke goes through the same path
(union with nothing): a figure-eight becomes two loops, a curl is folded into its outline."""

from math import atan2, pi

from mathutils import Vector

OPS = ('UNION', 'SUBTRACT', 'INTERSECT')


def area(loop):
    n = len(loop)
    return 0.5 * sum(loop[i].x * loop[(i + 1) % n].y - loop[(i + 1) % n].x * loop[i].y for i in range(n))


def winding(p, loops):
    """Winding number of p around the loops (each loop closed)."""
    w = 0
    px, py = p.x, p.y
    for loop in loops:
        n = len(loop)
        for i in range(n):
            a, b = loop[i], loop[(i + 1) % n]
            if a.y <= py:
                if b.y > py and (b.x - a.x) * (py - a.y) - (px - a.x) * (b.y - a.y) > 0:
                    w += 1
            elif b.y <= py and (b.x - a.x) * (py - a.y) - (px - a.x) * (b.y - a.y) < 0:
                w -= 1
    return w


def _scale(loops):
    pts = [p for lp in loops for p in lp]
    if not pts:
        return 1.0
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    return max(max(xs) - min(xs), max(ys) - min(ys), 1e-9)


def _clean_loop(loop, eps):
    out = []
    for p in loop:
        if not out or (p - out[-1]).length > eps:
            out.append(p)
    while len(out) > 1 and (out[0] - out[-1]).length <= eps:
        out.pop()
    i, guard = 0, 0
    while len(out) > 3 and i < len(out) and guard < 100000:
        guard += 1
        a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
        ab, bc = b - a, c - b
        cr = ab.x * bc.y - ab.y * bc.x
        if abs(cr) <= eps * max((c - a).length, eps) and ab.dot(bc) >= 0:
            out.pop(i)              # straight through: the point adds nothing
        else:
            i += 1
    return out


def _wind(px, py, loops):
    w = 0
    for loop in loops:
        n = len(loop)
        for i in range(n):
            ax, ay = loop[i]
            bx, by = loop[(i + 1) % n]
            if ay <= py:
                if by > py and (bx - ax) * (py - ay) - (px - ax) * (by - ay) > 0:
                    w += 1
            elif by <= py and (bx - ax) * (py - ay) - (px - ax) * (by - ay) < 0:
                w -= 1
    return w


def combine(a_loops, b_loops, op='UNION'):
    """The region op(A, B) as loops (outer CCW, holes CW). Inputs: lists of 2D point loops, any orientation for B
    is fine (nonzero rule); A's holes must run the other way to its outer loops (as this function returns them).
    Works in Python floats (double precision): mathutils vectors are single precision."""
    A = [[(float(p[0]), float(p[1])) for p in lp] for lp in a_loops if len(lp) >= 3]
    B = [[(float(p[0]), float(p[1])) for p in lp] for lp in b_loops if len(lp) >= 3]
    if op not in OPS:
        op = 'UNION'
    allp = A + B
    if not allp:
        return []
    xs = [p[0] for lp in allp for p in lp]
    ys = [p[1] for lp in allp for p in lp]
    sc = max(max(xs) - min(xs), max(ys) - min(ys), 1e-9)
    eps = sc * 1e-10
    delta = sc * 1e-6

    def inside(px, py):
        ia = _wind(px, py, A) != 0 if A else False
        ib = _wind(px, py, B) != 0 if B else False
        if op == 'UNION':
            return ia or ib
        if op == 'SUBTRACT':
            return ia and not ib
        return ia and ib

    segs = []
    for lp in allp:
        n = len(lp)
        for i in range(n):
            a, b = lp[i], lp[(i + 1) % n]
            if abs(b[0] - a[0]) + abs(b[1] - a[1]) > eps:
                segs.append((a, b))
    cuts = [{0.0: None, 1.0: None} for _s in segs]      # t -> the exact point there (None: from the segment)
    boxes = [(min(a[0], b[0]) - eps, max(a[0], b[0]) + eps, min(a[1], b[1]) - eps, max(a[1], b[1]) + eps)
             for a, b in segs]
    order = sorted(range(len(segs)), key=lambda k: boxes[k][0])
    for oi, i in enumerate(order):
        bi = boxes[i]
        (ax, ay), (bx, by) = segs[i]
        rx, ry = bx - ax, by - ay
        rl2 = rx * rx + ry * ry
        for j in order[oi + 1:]:
            bj = boxes[j]
            if bj[0] > bi[1]:
                break
            if bj[2] > bi[3] or bj[3] < bi[2]:
                continue
            (cx, cy), (dx, dy) = segs[j]
            qx, qy = dx - cx, dy - cy
            ql2 = qx * qx + qy * qy
            den = rx * qy - ry * qx
            wx, wy = cx - ax, cy - ay
            if abs(den) > 1e-12 * (rl2 * ql2) ** 0.5:
                t = (wx * qy - wy * qx) / den
                u = (wx * ry - wy * rx) / den
                tt, uu = eps / rl2 ** 0.5, eps / ql2 ** 0.5
                if -tt <= t <= 1 + tt and -uu <= u <= 1 + uu:
                    t = min(max(t, 0.0), 1.0)
                    u = min(max(u, 0.0), 1.0)
                    pt = (ax + rx * t, ay + ry * t)          # one point for both edges
                    cuts[i][t] = pt
                    cuts[j][u] = pt
            elif abs(wx * ry - wy * rx) <= eps * rl2 ** 0.5:          # collinear: each end on the other edge
                for p in ((cx, cy), (dx, dy)):
                    t = ((p[0] - ax) * rx + (p[1] - ay) * ry) / rl2
                    if 0.0 < t < 1.0:
                        cuts[i][t] = p
                for p in ((ax, ay), (bx, by)):
                    u = ((p[0] - cx) * qx + (p[1] - cy) * qy) / ql2
                    if 0.0 < u < 1.0:
                        cuts[j][u] = p
    # points, merged on a fine grid (with the neighbouring cells)
    q = eps * 16
    grid = {}
    pts = []

    def vid(p):
        gx, gy = int(round(p[0] / q)), int(round(p[1] / q))
        for ox in (-1, 0, 1):
            for oy in (-1, 0, 1):
                for k in grid.get((gx + ox, gy + oy), ()):
                    if abs(pts[k][0] - p[0]) <= q and abs(pts[k][1] - p[1]) <= q:
                        return k
        pts.append(p)
        grid.setdefault((gx, gy), []).append(len(pts) - 1)
        return len(pts) - 1

    edges = set()
    for (a, b), ts in zip(segs, cuts):
        chain = []
        for t in sorted(ts):
            p = ts[t] if ts[t] is not None else (a if t == 0.0 else b if t == 1.0 else
                                                 (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            chain.append(vid(p))
        for u, v in zip(chain, chain[1:]):
            if u != v:
                edges.add((min(u, v), max(u, v)))
    directed = []
    for u, v in edges:
        (ax, ay), (bx, by) = pts[u], pts[v]
        mx, my = (ax + bx) * 0.5, (ay + by) * 0.5
        dx, dy = bx - ax, by - ay
        ln = (dx * dx + dy * dy) ** 0.5
        if ln <= eps:
            continue
        nx, ny = -dy / ln * delta, dx / ln * delta
        fl, fr = inside(mx + nx, my + ny), inside(mx - nx, my - ny)
        if fl and not fr:
            directed.append((u, v))
        elif fr and not fl:
            directed.append((v, u))
    out_of = {}
    for e in directed:
        out_of.setdefault(e[0], []).append(e)
    used = set()
    loops = []
    for e0 in directed:
        if e0 in used:
            continue
        loop = [e0[0]]
        used.add(e0)
        u, v = e0
        ok = False
        for _guard in range(len(directed) + 1):
            if v == e0[0]:
                ok = True
                break
            loop.append(v)
            cand = [e for e in out_of.get(v, ()) if e not in used]
            if not cand:
                break
            if len(cand) > 1:
                ab = atan2(pts[u][1] - pts[v][1], pts[u][0] - pts[v][0])

                def turn(e, _ab=ab, _v=v):
                    a_ = atan2(pts[e[1]][1] - pts[_v][1], pts[e[1]][0] - pts[_v][0]) - _ab
                    while a_ <= 1e-12:
                        a_ += 2 * pi
                    return a_
                cand.sort(key=turn, reverse=True)      # the sharpest left turn: touching shapes stay apart
            e = cand[0]
            used.add(e)
            u, v = e
        if ok and len(loop) >= 3:
            loops.append([Vector(pts[k]) for k in loop])
    res = []
    for lp in loops:
        lp = _clean_loop(lp, sc * 1e-7)
        if len(lp) >= 3 and abs(area(lp)) > sc * sc * 1e-9:
            res.append(lp)
    res.sort(key=lambda lp: -area(lp))         # outer loops first (largest first), then holes
    return res


def resolve(loop):
    """One drawn (maybe self-intersecting) loop -> clean simple loops (nonzero rule)."""
    return combine([], [loop], 'UNION') if len(loop) >= 3 else []


def group(loops):
    """[(outer, [holes])]: each hole (clockwise loop) goes with the smallest outer loop around it."""
    outers = [lp for lp in loops if area(lp) > 0]
    holes = [lp for lp in loops if area(lp) < 0]
    groups = [(o, []) for o in sorted(outers, key=area)]
    for h in holes:
        probe = (h[0] + h[1]) * 0.5 if len(h) > 1 else h[0]
        for o, hs in groups:
            if winding(probe, [o]) != 0:
                hs.append(h)
                break
    return groups
