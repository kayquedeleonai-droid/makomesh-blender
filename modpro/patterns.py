"""Patch patterns: fill a closed border with clean quads, choosing the layout (Nitro Retopo / Retopia style).

A border of N edges (N even) can be filled with
  GRID   0 poles  4 sides (a, b, a, b): a plain grid
  POLE1  1 pole   a 3-sided (valence-3 pole) or 5-sided (valence-5 pole) star: each side split in two, a spoke from
                  every split point to the centre, a grid in every corner
  POLE2  2 poles  a chord across the patch, a 3-sided star on each side
  POLE3  3 poles  two chords: three 3-sided stars
An odd border can't be all quads: one triangle is tucked into its sharpest corner, the rest is quads.

Every layout and every placement of its corners that fits is scored (corners where the border really turns, even
quads, few poles) and the best ones are offered: the wheel cycles them, the fill stays on the Live surface.

Python API (Quad Draw can call it, see bottom of this docstring):
    cands = candidates(ring_co, family='AUTO')            # ring_co: border points in order (Vectors, any space)
    new = fill_border(context, obj, ring_idx, cands[k])   # edit mesh, returns the new inner vertex indices
    unfill_patch(obj, pid)                                # takes a patch back out (pid = obj["modpro_patch_last"])
    s = PatchSession(context, obj, ring_idx); s.cycle(+1); s.keep() / s.cancel()

Operators: modpro.patch_pattern (fills the selected closed border; F9: pattern + variant), modpro.patch_pattern_modal
(mouse by a hole or a selected border: wheel cycles the patterns, click/Enter keeps, Esc/right-click takes it out).
"""
import math

import bpy
import bmesh
from bpy.props import EnumProperty, IntProperty, BoolProperty
from mathutils import Vector
from mathutils.bvhtree import BVHTree

FAMILIES = [
    ('AUTO', "Auto", "Every layout that fits, best first"),
    ('GRID', "Grid", "No pole: a plain grid between 4 sides"),
    ('POLE1', "1 Pole", "One pole in the middle: 3 sides (valence 3) or 5 sides (valence 5)"),
    ('POLE2', "2 Poles", "A chord across the patch and a 3-sided star on each side"),
    ('POLE3', "3 Poles", "Two chords: three 3-sided stars"),
]
FAMILY_NAMES = {k: n for k, n, _d in FAMILIES}
PATCH_ATTR = "modpro_patch"
MAX_ENUM = 64              # borders longer than this get Grid / 1-pole only (the search grows fast)


# ---------------------------------------------------------------------------------------------------------------
# combinatorics: layouts in index space
# ---------------------------------------------------------------------------------------------------------------

def _star_spokes(n):
    """Spoke lengths s for a star with side counts n (n_i = s_(i-1) + s_(i+1)), or None if no positive integers."""
    S = len(n)
    if S == 3:
        tot = n[0] + n[1] + n[2]
        if tot % 2:
            return None
        s = [tot // 2 - n[i] for i in range(3)]       # s_i = (n_(i+1) + n_(i+2) - n_i) / 2
    elif S == 5:
        tot = sum(n)                               # n_i = s_(i-1) + s_(i+1)  =>  s_i = n_(i-1) + n_i + n_(i+1) - sum/2
        if tot % 2:
            return None
        h = tot // 2
        s = [n[(i - 1) % 5] + n[i] + n[(i + 1) % 5] - h for i in range(5)]
        if any(s[(i - 1) % 5] + s[(i + 1) % 5] != n[i] for i in range(5)):
            return None
    else:
        return None
    if any(v < 1 for v in s):
        return None
    return s


def _compositions(total, parts, lo, hi):
    """Ordered ways to write total as parts integers in [lo, hi]."""
    if parts == 1:
        if lo <= total <= hi:
            yield (total,)
        return
    for a in range(lo, min(hi, total - lo * (parts - 1)) + 1):
        for rest in _compositions(total - a, parts - 1, lo, hi):
            yield (a,) + rest


# ---------------------------------------------------------------------------------------------------------------
# geometry helpers
# ---------------------------------------------------------------------------------------------------------------

def _plane(pts):
    c = sum(pts, Vector()) / len(pts)
    n = Vector()
    for i in range(len(pts)):                       # Newell's normal
        a, b = pts[i] - c, pts[(i + 1) % len(pts)] - c
        n += a.cross(b)
    if n.length < 1e-12:
        n = Vector((0, 0, 1))
    n.normalize()
    x = (pts[0] - c)
    x -= n * x.dot(n)
    if x.length < 1e-12:
        x = n.orthogonal()
    x.normalize()
    y = n.cross(x)
    return c, n, x, y


def _turns(pts):
    """How much the border turns at each point (0 = straight, ~pi/2 = a square corner), in its best-fit plane."""
    c, n, x, y = _plane(pts)
    q = [Vector(((p - c).dot(x), (p - c).dot(y))) for p in pts]
    N = len(q)
    out = []
    for i in range(N):
        a = (q[i] - q[i - 1])
        b = (q[(i + 1) % N] - q[i])
        if a.length < 1e-12 or b.length < 1e-12:
            out.append(0.0)
            continue
        ang = math.atan2(a.x * b.y - a.y * b.x, a.dot(b))
        out.append(abs(ang))
    return out


class _Build:
    """Points (first N = the border) and quads, built side by side."""

    def __init__(self, ring_co):
        self.P = [Vector(p) for p in ring_co]
        self.F = []

    def add(self, p):
        self.P.append(Vector(p))
        return len(self.P) - 1

    def line(self, a, b, n, via=None):
        """Indices a .. b with n edges (n-1 new points on the straight line, or along via(t))."""
        out = [a]
        for k in range(1, n):
            t = k / n
            out.append(self.add(via(t) if via else self.P[a].lerp(self.P[b], t)))
        out.append(b)
        return out

    def coons(self, bottom, right, top, left):
        """Grid between 4 index polylines: bottom c00->c10, right c10->c11, top c01->c11, left c00->c01."""
        a, b = len(bottom) - 1, len(left) - 1
        assert len(top) - 1 == a and len(right) - 1 == b, "grid sides don't match"
        P = self.P
        c00, c10, c01, c11 = P[bottom[0]], P[bottom[-1]], P[top[0]], P[top[-1]]
        G = [[None] * (b + 1) for _ in range(a + 1)]
        for i in range(a + 1):
            G[i][0], G[i][b] = bottom[i], top[i]
        for j in range(b + 1):
            G[0][j], G[a][j] = left[j], right[j]
        for i in range(1, a):
            u = i / a
            for j in range(1, b):
                v = j / b
                p = ((1 - v) * P[bottom[i]] + v * P[top[i]] + (1 - u) * P[left[j]] + u * P[right[j]]
                     - ((1 - u) * (1 - v) * c00 + u * (1 - v) * c10 + (1 - u) * v * c01 + u * v * c11))
                G[i][j] = self.add(p)
        for i in range(a):
            for j in range(b):
                self.F.append((G[i][j], G[i + 1][j], G[i + 1][j + 1], G[i][j + 1]))

    def star(self, loop, corners, n):
        """A star over a closed index loop: corners = positions in loop, n = edges per side."""
        s = _star_spokes(n)
        S = len(n)
        M = len(loop)
        P = self.P
        cen = self.add(sum((P[i] for i in loop), Vector()) / M)
        side = []
        for i in range(S):
            k0 = corners[i]
            side.append([loop[(k0 + t) % M] for t in range(n[i] + 1)])
        mids = [side[i][s[(i - 1) % S]] for i in range(S)]          # a_i = s_(i-1) edges from corner i
        spokes = [self.line(mids[i], cen, s[i]) for i in range(S)]    # mid_i -> centre
        for i in range(S):
            a_i = s[(i - 1) % S]
            bottom = side[i][:a_i + 1]                     # c_i -> m_i
            right = spokes[i]                              # m_i -> centre
            top = spokes[(i - 1) % S]                      # m_(i-1) -> centre
            prev = side[(i - 1) % S]
            left = list(reversed(prev[len(prev) - 1 - s[i]:]))     # c_i back to m_(i-1) (s_i edges)
            self.coons(bottom, right, top, left)

    def grid(self, loop, corners, n):
        M = len(loop)
        side = [[loop[(corners[i] + t) % M] for t in range(n[i] + 1)] for i in range(4)]
        self.coons(side[0], side[1], list(reversed(side[2])), list(reversed(side[3])))


def _apply(b, plan):
    """Run a plan: ('GRID'|'STAR', loop, corners, n) or ('CHORD', loop, p, q, c, plan1, plan2)."""
    kind = plan[0]
    if kind == 'GRID':
        b.grid(plan[1], plan[2], plan[3])
    elif kind == 'STAR':
        b.star(plan[1], plan[2], plan[3])
    elif kind == 'CHORD':
        _k, loop, p, q, c, sub1, sub2 = plan
        M = len(loop)
        ch = b.line(loop[p], loop[q], c)                    # loop[p] -> loop[q]
        arc1 = [loop[(p + t) % M] for t in range((q - p) % M + 1)]          # p .. q
        arc2 = [loop[(q + t) % M] for t in range((p - q) % M + 1)]          # q .. p
        l1 = arc1 + list(reversed(ch[1:-1]))               # p..q then back along the chord
        l2 = arc2 + ch[1:-1]                               # q..p then along the chord to q
        _apply(b, sub1(l1))
        _apply(b, sub2(l2))


# ---------------------------------------------------------------------------------------------------------------
# candidates
# ---------------------------------------------------------------------------------------------------------------

class Candidate(dict):
    """family, label, poles, score, plan, tri (odd border: the corner turned into a triangle), pts, faces."""


def _corner_cost(turn, corners, n, M):
    """Corners on straight stretches and very uneven sides cost more."""
    c = sum((1.0 - min(turn[k % M], math.pi / 2) / (math.pi / 2)) ** 2 for k in corners)
    mean = M / len(n)
    c += 0.6 * sum(((x - mean) / mean) ** 2 for x in n) / len(n)
    return c


def _stars_on(loop_len, turn, S, fixed=None, limit=40):
    """Best star plans (corners, n) on a loop of loop_len points. fixed: corner positions that must be corners
    (a chord's ends)."""
    out = []
    M = loop_len
    if M < 2 * S:
        return out
    if fixed is None:
        if M % 2:
            return out
        starts = range(M) if M <= 24 else sorted(range(M), key=lambda k: -turn[k])[:8]
        h = M // 2                                   # sum of the spokes; side i = s_(i-1) + s_(i+1)
        lo = max(1, h // (3 * S))
        hi = max(lo, (2 * h) // S + 1)
        sides = []
        for sp in _compositions(h, S, lo, hi):
            n = [sp[(i - 1) % S] + sp[(i + 1) % S] for i in range(S)]
            if S == 5 and min(n) < 2:
                continue
            sides.append(n)
        seen = set()
        for k0 in starts:
            for n in sides:
                corners = [k0]
                for x in n[:-1]:
                    corners.append((corners[-1] + x) % M)
                key = tuple(sorted(corners))
                if key in seen:
                    continue
                seen.add(key)
                out.append((_corner_cost(turn, corners, n, M), corners, n))
    else:                                    # 3-sided: corners fixed[0]=0 and fixed[1]=chord start, one more free
        f0, f1 = fixed                           # loop: 0 .. f1 is the arc, f1 .. M is the chord
        nc = M - f1
        for k in range(1, f1):
            n = [k, f1 - k, nc]
            if _star_spokes(n) is None:
                continue
            corners = [0, k, f1]
            out.append((_corner_cost(turn, [k], n, M), corners, n))
    out.sort(key=lambda t: t[0])
    return out[:limit]


def _grids_on(M, turn):
    out = []
    if M < 4 or M % 2:
        return out
    h = M // 2
    starts = range(M) if M <= 32 else sorted(range(M), key=lambda k: -turn[k])[:16]
    seen = set()
    for k0 in starts:
        for a in range(1, h):
            n = [a, h - a, a, h - a]
            corners = [k0, (k0 + a) % M, (k0 + h) % M, (k0 + h + a) % M]
            key = tuple(sorted(corners))
            if key in seen:
                continue
            seen.add(key)
            out.append((_corner_cost(turn, corners, n, M), corners, n))
    out.sort(key=lambda t: t[0])
    return out


def _chord_plans(M, turn, depth, limit=6):
    """Plans with `depth` chords (depth+1 stars). Chord p->q with c edges; the part p..q gets a star whose corners
    are p, q and one more; the rest recursively."""
    plans = []
    if M > MAX_ENUM:
        return plans
    step = 1 if M <= 20 else max(1, M // 12)
    cmax = max(1, min(4 if M <= 24 else 3, M // 6))
    for p in range(0, M, step):
        for span in range(2, M - 1):
            q = (p + span) % M
            for c in range(1, cmax + 1):
                m1 = span + c                     # loop 1 = arc p..q (span edges) + chord (c edges)
                m2 = (M - span) + c
                if m1 % 2 or m2 % 2 or m1 < 6 or m2 < 6:
                    continue
                t1 = [turn[(p + t) % M] for t in range(span + 1)] + [math.pi / 2] * (c - 1)
                t1[0] = t1[span] = math.pi / 2              # chord ends are corners
                s1 = _stars_on(m1, t1, 3, fixed=(0, span), limit=1)
                if not s1:
                    continue
                t2 = [turn[(q + t) % M] for t in range(M - span + 1)] + [math.pi / 2] * (c - 1)
                if depth == 1:
                    s2 = _stars_on(m2, t2, 3, fixed=(0, M - span), limit=1)
                    if not s2:
                        continue
                    cost = s1[0][0] + s2[0][0] + 0.05 * abs(c - (span / 3))
                    plans.append((cost, p, q, c, ('S', s1[0]), ('S', s2[0])))
                else:
                    if m2 > 40:
                        continue
                    sub = _chord_plans_fixed(m2, t2, M - span)
                    if not sub:
                        continue
                    cost = s1[0][0] + sub[0][0]
                    plans.append((cost, p, q, c, ('S', s1[0]), ('C', sub[0])))
    plans.sort(key=lambda t: t[0])
    return plans[:limit]


def _chord_plans_fixed(M, turn, f1):
    """Two stars in a loop whose part f1..M (a chord) must stay one side of one star: a second chord from inside
    the arc 0..f1 to the far chord end or start."""
    out = []
    for p in range(1, f1):
        for q in (0, f1):
            for c in range(1, 4):
                # chord p -> q inside this loop; one side must contain the whole old chord
                if q == f1:
                    span = f1 - p                  # arc p..f1, then old chord f1..M=0 ... other part
                    m1 = span + c
                    m2 = (M - span) + c
                else:
                    span = (M - p)                 # arc p..M(=0)
                    m1 = span + c
                    m2 = (M - span) + c
                if m1 % 2 or m2 % 2 or m1 < 6 or m2 < 6:
                    continue
                if _first_star(M, p, q, c, None, 1) is None or _first_star(M, p, q, c, None, 2) is None:
                    continue
                cost = 0.3 + 0.05 * c + 0.3 * abs(m1 - m2) / (m1 + m2)
                out.append((cost, p, q, c, m1, m2))
    out.sort(key=lambda t: t[0])
    return out


def _plan_from(choice, loop_len):
    """A recursive plan function for _apply from a search result."""
    kind, data = choice
    if kind == 'S':
        _cost, corners, n = data
        return lambda loop: ('STAR', loop, corners, n)
    raise ValueError(kind)


def _build_candidate(ring_co, family, plan, poles, label, cost):
    b = _Build(ring_co)
    try:
        _apply(b, plan)
    except (AssertionError, IndexError, TypeError):
        return None
    c = Candidate(family=family, label=label, poles=poles, cost=cost, plan=plan, pts=b.P, faces=b.F)
    return c


def _relax(pts, faces, fixed_n, iterations=8, surface=None):
    """Even the inner points out; surface(p) -> point back on the surface (or None)."""
    nb = {}
    for f in faces:
        for k in range(len(f)):
            a, b = f[k], f[(k + 1) % len(f)]
            nb.setdefault(a, set()).add(b)
            nb.setdefault(b, set()).add(a)
    inner = [i for i in nb if i >= fixed_n]
    for _ in range(iterations):
        new = {}
        for i in inner:
            ns = nb[i]
            new[i] = sum((pts[j] for j in ns), Vector()) / len(ns)
        for i, p in new.items():
            q = surface(p) if surface else None
            pts[i] = pts[i].lerp(q if q is not None else p, 0.6)


def quality(pts, faces, normal):
    """0..1: how square the quads are (worst corner angle), 0 for a quad flipped against the patch."""
    if not faces:
        return 0.0
    tot = 0.0
    worst = 1.0
    for f in faces:
        P = [pts[i] for i in f]
        fn = (P[2] - P[0]).cross(P[3] - P[1]) if len(P) == 4 else (P[1] - P[0]).cross(P[2] - P[0])
        if fn.dot(normal) <= 0:
            q = 0.0
        else:
            q = 1.0
            for k in range(len(P)):
                a = P[k - 1] - P[k]
                b = P[(k + 1) % len(P)] - P[k]
                if a.length < 1e-12 or b.length < 1e-12:
                    q = 0.0
                    break
                ang = a.angle(b)
                q = min(q, 1.0 - abs(ang - math.pi / 2) / (math.pi / 2))
        tot += q
        worst = min(worst, q)
    return 0.5 * tot / len(faces) + 0.5 * worst


def candidates(ring_co, family='AUTO', surface=None, per_family=3):
    """Ranked fills for a closed border (points in order). Each candidate has pts (border first), faces (quads, the
    border's winding), label, family, poles, score, tri (odd border: (prev, corner, next) border positions)."""
    ring = [Vector(p) for p in ring_co]
    N0 = len(ring)
    if N0 < 3:
        return []
    tri = None
    keep = list(range(N0))
    if N0 % 2:                                     # odd: a triangle in the sharpest corner, the rest is even
        if N0 < 5:
            return []
        t = _turns(ring)
        k = max(range(N0), key=lambda i: t[i])
        tri = ((k - 1) % N0, k, (k + 1) % N0)
        keep = [i for i in range(N0) if i != k]
    loop_pts = [ring[i] for i in keep]
    M = len(loop_pts)
    turn = _turns(loop_pts)
    _c, normal, _x, _y = _plane(loop_pts)
    loop = list(range(M))
    raw = []
    fams = [family] if family != 'AUTO' else ['GRID', 'POLE1', 'POLE2', 'POLE3']
    if 'GRID' in fams:
        for cost, corners, n in _grids_on(M, turn)[:per_family * 3]:
            raw.append(('GRID', ('GRID', loop, corners, n), 0, f"Grid {n[0]}×{n[1]}", cost))
    if 'POLE1' in fams:
        for S in (3, 5):
            for cost, corners, n in _stars_on(M, turn, S, limit=per_family * 3):
                raw.append(('POLE1', ('STAR', loop, corners, n), 1, f"1 pole · {S} sides", cost + 0.1 * (S == 5)))
                raw[-1] = raw[-1] + (f"POLE1_{S}",)
    if 'POLE2' in fams:
        for cost, p, q, c, (_s, s1), (_s2, s2) in _chord_plans(M, turn, 1, limit=per_family * 3):
            plan = ('CHORD', loop, p, q, c,
                    (lambda corners, n: (lambda l: ('STAR', l, corners, n)))(s1[1], s1[2]),
                    (lambda corners, n: (lambda l: ('STAR', l, corners, n)))(s2[1], s2[2]))
            raw.append(('POLE2', plan, 2, "2 poles", cost + 0.15))
    if 'POLE3' in fams and M <= 40:
        for cost, p, q, c, (_s, s1), (_k, sub) in _chord_plans(M, turn, 2, limit=per_family * 2):
            _sc, p2, q2, c2, m1b, m2b = sub

            def second(l, p2=p2, q2=q2, c2=c2):
                m = len(l)
                st1 = _first_star(m, p2, q2, c2, l, part=1)
                st2 = _first_star(m, p2, q2, c2, l, part=2)
                if st1 is None or st2 is None:
                    raise IndexError("no star")
                return ('CHORD', l, p2, q2, c2, st1, st2)
            plan = ('CHORD', loop, p, q, c,
                    (lambda corners, n: (lambda l: ('STAR', l, corners, n)))(s1[1], s1[2]), second)
            raw.append(('POLE3', plan, 3, "3 poles", cost + 0.3))
    out = []
    per = {}
    raw.sort(key=lambda r: r[4])
    for r in raw:
        fam, plan, poles, label, cost = r[:5]
        key = r[5] if len(r) > 5 else fam
        if per.get(key, 0) >= per_family * 2:
            continue
        cand = _build_candidate(loop_pts, fam, plan, poles, label, cost)
        if cand is None:
            continue
        pts, faces = cand["pts"], cand["faces"]
        if not faces:
            continue
        # quality after an even-out on the patch's own shape (the surface comes later, at the real fill)
        _relax(pts, faces, M, 6, surface)
        q = quality(pts, faces, normal)
        if q <= 0.02:
            continue
        cand["quality"] = q
        cand["score"] = (1.0 - q) + 0.25 * cost + 0.08 * poles
        # back to the caller's border numbering
        remap = {i: keep[i] for i in range(M)}
        extra = {}
        for i in range(M, len(pts)):
            extra[i] = N0 + (i - M)
        def rm(i):
            return remap[i] if i < M else extra[i]
        cand["faces"] = [tuple(rm(i) for i in f) for f in faces]
        cand["pts"] = list(ring) + pts[M:]
        cand["tri"] = tri
        cand["key"] = key
        if tri:
            cand["label"] += " + 1 tri"
        out.append(cand)
        per[key] = per.get(key, 0) + 1
    out.sort(key=lambda c: c["score"])
    # one of each family first (so the wheel shows the variety), then the runners-up
    firsts, rest, seen = [], [], set()
    for c in out:
        (rest if c["key"] in seen else firsts).append(c)
        seen.add(c["key"])
    res = []
    for c in firsts + rest:
        sig = (len(c["faces"]), round(c["score"], 4))
        if any((len(o["faces"]), round(o["score"], 4)) == sig for o in res):
            continue
        res.append(c)
        if sum(1 for o in res if o["key"] == c["key"]) > per_family:
            res.pop()
    return res


def _first_star(m, p, q, c, loop, part):
    """The star on one side of chord p->q (c edges) of a loop of m points, its chord a whole side."""
    if part == 1:
        span = (q - p) % m
        mm = span + c
        fixed = (0, span)
    else:
        span = (p - q) % m
        mm = span + c
        fixed = (0, span)
    st = _stars_on(mm, [math.pi / 2] * mm, 3, fixed=fixed, limit=1)
    if not st:
        return None
    _cost, corners, n = st[0]
    return lambda l, corners=corners, n=n: ('STAR', l, corners, n)


# ---------------------------------------------------------------------------------------------------------------
# into the mesh
# ---------------------------------------------------------------------------------------------------------------

def _live_surface(context, obj):
    """p (obj local) -> closest point on the Live surface (obj local), or None without a Live part."""
    try:
        from . import live as L
        live = L.live_object(context)
    except Exception:
        live = None
    if live is None or live == obj:
        return None
    mw = obj.matrix_world
    mwi = mw.inverted()
    try:
        from . import quaddraw as Q
        lift = Q._lift(obj)
    except Exception:
        lift = 0.0

    def f(p):
        hit = L.closest_live(context, mw @ p, live)
        if hit is None:
            return None
        return mwi @ (hit[0] + hit[1] * lift)
    return f


def _patch_layer(bm):
    lay = bm.faces.layers.int.get(PATCH_ATTR)
    if lay is None:
        lay = bm.faces.layers.int.new(PATCH_ATTR)
    return lay


def fill_border(context, obj, ring_idx, cand, live=True, relax=20):
    """Build the candidate in obj's edit mesh on the border ring_idx (vertex indices in order). The new faces are
    selected (only them, like Quad Draw's grid patch) and tagged with a patch id (face attribute 'modpro_patch',
    obj['modpro_patch_last']). Returns the new inner vertex indices (or None)."""
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    if not ring_idx or any(not (0 <= i < len(bm.verts)) for i in ring_idx):
        return None
    ring = [bm.verts[i] for i in ring_idx]
    N = len(ring)
    pts = [Vector(p) for p in cand["pts"]]
    for i in range(N):                                # the border as it is in the mesh now
        pts[i] = ring[i].co.copy()
    surf = _live_surface(context, obj) if live else None
    if surf is None:                                   # no Live part: keep the patch's own (Coons) shape
        shape = [p.copy() for p in pts]
        tris = []
        for f in cand["faces"]:
            tris.append((f[0], f[1], f[2]))
            tris.append((f[0], f[2], f[3]))
        try:
            bvh = BVHTree.FromPolygons(shape, tris, all_triangles=True)

            def surf(p):
                return bvh.find_nearest(p)[0]
        except Exception:
            surf = None
    _relax(pts, cand["faces"], N, relax, surf)
    lay = _patch_layer(bm)
    pid = max([f[lay] for f in bm.faces] + [0]) + 1
    for f in bm.faces:
        f.select = False
    for e in bm.edges:
        e.select = False
    for v in bm.verts:
        v.select = False
    vmap = {i: ring[i] for i in range(N)}
    newv = []
    for i in range(N, len(pts)):
        v = bm.verts.new(pts[i])
        vmap[i] = v
        newv.append(v)
    faces = [tuple(vmap[i] for i in f) for f in cand["faces"]]
    if cand.get("tri"):
        a, k, b = cand["tri"]
        faces.append((ring[a], ring[k], ring[b]))
    made = []
    for fv in faces:
        try:
            f = bm.faces.new(fv)
        except ValueError:                             # already there
            f = bm.faces.get(fv)
            if f is None:
                continue
        made.append(f)
    if not made:
        for v in newv:
            bm.verts.remove(v)
        bmesh.update_edit_mesh(obj.data)
        return None
    # winding: against the faces already on the border; otherwise outward from the Live surface / facing up
    mset = set(made)
    flip = None
    for i in range(N):
        e = bm.edges.get((ring[i], ring[(i + 1) % N]))
        if e is None:
            continue
        old = [f for f in e.link_faces if f not in mset]
        new = [f for f in e.link_faces if f in mset]
        if old and new:
            def dir_in(f):
                for l in f.loops:
                    if l.edge == e:
                        return l.vert == e.verts[0]
                return None
            flip = dir_in(old[0]) == dir_in(new[0])
            break
    if flip is None:
        c = sum((v.co for v in ring), Vector()) / N
        made[0].normal_update()
        want = None
        try:
            from . import live as L
            hit = L.closest_live(context, obj.matrix_world @ c)
            if hit is not None:
                want = obj.matrix_world.to_3x3().transposed() @ hit[1]
        except Exception:
            pass
        if want is None:
            rv3d = getattr(context, "region_data", None)
            if rv3d is not None and hasattr(rv3d, "view_rotation"):
                want = -(obj.matrix_world.inverted().to_3x3() @ (rv3d.view_rotation @ Vector((0, 0, -1))))
        if want is not None:
            n = Vector()
            for f in made:
                f.normal_update()
                n += f.normal
            flip = n.dot(want) < 0
    if flip:
        bmesh.ops.reverse_faces(bm, faces=made)
    for f in made:
        f[lay] = pid
        f.select = True
    for f in made:
        f.normal_update()
    bm.normal_update()
    bm.verts.index_update()
    bmesh.update_edit_mesh(obj.data)
    obj["modpro_patch_last"] = pid
    return [v.index for v in newv if v.is_valid]


def unfill_patch(obj, pid, ring_co=None):
    """Take the patch with this id back out: its faces, and the inner points and edges it made. The border stays
    (ring_co: where its points are, so a border of loose dots keeps its edges)."""
    bm = bmesh.from_edit_mesh(obj.data)
    lay = bm.faces.layers.int.get(PATCH_ATTR)
    if lay is None:
        return 0
    faces = [f for f in bm.faces if f[lay] == pid]
    if not faces:
        return 0
    ring = []
    if ring_co:
        from mathutils.kdtree import KDTree
        kd = KDTree(len(bm.verts))
        for i, v in enumerate(bm.verts):
            kd.insert(v.co, i)
        kd.balance()
        bm.verts.ensure_lookup_table()
        for c in ring_co:
            _co, i, d = kd.find(c)
            if i is not None and d < 1e-5:
                ring.append(bm.verts[i])
    ringset = set(ring)
    ring_e = set()
    for k in range(len(ring)):
        e = bm.edges.get((ring[k], ring[(k + 1) % len(ring)]))
        if e is not None:
            ring_e.add(e)
    verts = {v for f in faces for v in f.verts}
    edges = {e for f in faces for e in f.edges}
    n = len(faces)
    bmesh.ops.delete(bm, geom=faces, context='FACES_ONLY')
    for e in edges:
        if e.is_valid and not e.link_faces and e not in ring_e:
            bm.edges.remove(e)
    for v in verts:
        if v.is_valid and not v.link_edges and v not in ringset:
            bm.verts.remove(v)
    bmesh.update_edit_mesh(obj.data)
    return n


# ---------------------------------------------------------------------------------------------------------------
# finding the border
# ---------------------------------------------------------------------------------------------------------------

def _loop_from_edges(edges):
    """Closed ordered vertex loop from a set of edges (each vertex in exactly 2), or None."""
    if len(edges) < 3:
        return None
    adj = {}
    for e in edges:
        a, b = e.verts
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    if any(len(n) != 2 for n in adj.values()):
        return None
    start = next(iter(adj))
    loop = [start]
    prev, cur = None, start
    while True:
        nx = adj[cur][0] if adj[cur][0] is not prev else adj[cur][1]
        if nx is start:
            break
        loop.append(nx)
        prev, cur = cur, nx
        if len(loop) > len(adj):
            return None
    return loop if len(loop) == len(adj) else None


def border_loops(bm):
    """Every closed open-border loop (holes and the outline), as ordered vertex lists."""
    edges = [e for e in bm.edges if e.is_boundary or e.is_wire]
    seen = set()
    out = []
    adj = {}
    for e in edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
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
        lp = _loop_from_edges(comp)
        if lp:
            out.append(lp)
    return out


def selected_loop(bm):
    sel = [e for e in bm.edges if e.select and (e.is_boundary or e.is_wire)]
    return _loop_from_edges(sel)


def _orient_ring(obj, ring):
    """Walk the border the way the faces around it don't (so the fill's winding matches): as is, or reversed."""
    N = len(ring)
    for i in range(N):
        e = None
        for x in ring[i].link_edges:
            if x.other_vert(ring[i]) is ring[(i + 1) % N]:
                e = x
                break
        if e is None or not e.link_faces:
            continue
        f = e.link_faces[0]
        for l in f.loops:
            if l.edge == e:
                same = l.vert is ring[i]
                return list(reversed(ring)) if same else ring
    return ring


# ---------------------------------------------------------------------------------------------------------------
# a session: preview, cycle, keep or take out
# ---------------------------------------------------------------------------------------------------------------

class PatchSession:
    """One border being filled: cycle(step) shows the next layout, keep() leaves it, cancel() takes it out."""

    def __init__(self, context, obj, ring_idx, family='AUTO', live=True):
        self.context, self.obj, self.live = context, obj, live
        bm = bmesh.from_edit_mesh(obj.data)
        bm.verts.ensure_lookup_table()
        ring = _orient_ring(obj, [bm.verts[i] for i in ring_idx])
        self.ring_co = [v.co.copy() for v in ring]
        self.cands = candidates(self.ring_co, family)      # ranked on the patch's own shape (fast)
        self.i = 0
        self.pid = None
        self.new = []

    def _ring_now(self):
        bm = bmesh.from_edit_mesh(self.obj.data)
        from mathutils.kdtree import KDTree
        kd = KDTree(len(bm.verts))
        for i, v in enumerate(bm.verts):
            kd.insert(v.co, i)
        kd.balance()
        out = []
        for c in self.ring_co:
            _co, i, d = kd.find(c)
            if i is None or d > 1e-5:
                return None
            out.append(i)
        return out

    @property
    def label(self):
        if not self.cands:
            return "no layout fits"
        c = self.cands[self.i]
        return f"{self.i + 1}/{len(self.cands)}  {c['label']}  ·  {len(c['faces']) + (1 if c.get('tri') else 0)} faces"

    def show(self, i):
        if not self.cands:
            return False
        if self.pid is not None:
            unfill_patch(self.obj, self.pid, self.ring_co)
            self.pid = None
        self.i = i % len(self.cands)
        ridx = self._ring_now()
        if ridx is None:
            return False
        new = fill_border(self.context, self.obj, ridx, self.cands[self.i], live=self.live)
        if new is None:
            return False
        self.new = new
        self.pid = self.obj.get("modpro_patch_last")
        return True

    def cycle(self, step=1):
        return self.show(self.i + step)

    def keep(self):
        self.pid = None
        return True

    def cancel(self):
        if self.pid is not None:
            unfill_patch(self.obj, self.pid, self.ring_co)
            self.pid = None


def ring_near_mouse(context, obj, bm, mouse, maxpx=200):
    """The open border loop nearest the mouse on screen (vertex list), or None."""
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    region, rv3d = context.region, context.region_data
    best, bd = None, maxpx
    mw = obj.matrix_world
    for lp in border_loops(bm):
        for i in range(len(lp)):
            a = location_3d_to_region_2d(region, rv3d, mw @ lp[i].co)
            b = location_3d_to_region_2d(region, rv3d, mw @ lp[(i + 1) % len(lp)].co)
            if a is None or b is None:
                continue
            m = Vector(mouse)
            ab = b - a
            t = 0.0 if ab.length_squared < 1e-9 else max(0.0, min(1.0, (m - a).dot(ab) / ab.length_squared))
            d = (a + ab * t - m).length
            if d < bd:
                best, bd = lp, d
    return best


# ---------------------------------------------------------------------------------------------------------------
# Quad Draw hook: Shift+Wheel over a previewed F patch cycles the layouts (see the report for the lines to add)
# ---------------------------------------------------------------------------------------------------------------

def qd_cycle(op, context, step=1):
    """Called from Quad Draw's modal while its F patch preview is up (op.patch): swaps the grid for the next
    layout. op.patch keeps working with Quad Draw's own keep (click/F/Enter) and take-out (Esc/right-click), which
    delete the selected faces of the preview."""
    pt = getattr(op, "patch", None)
    if not pt:
        return False
    obj = op.obj
    from . import quaddraw as Q
    Q.unfill(obj, pt["new"], pt.get("ring_co"))           # whatever preview is up (grid or layout) goes
    ses = pt.get("pp_session")
    if ses is None:
        bm = bmesh.from_edit_mesh(obj.data)
        rv = Q._verts_at(bm, pt.get("ring_co"))
        if not rv:
            return False
        bm.verts.index_update()
        ses = PatchSession(context, obj, [v.index for v in rv])
        pt["pp_session"] = ses
        ses.i = -step if step > 0 else 0
    ses.pid = None                                        # already taken out above
    ok = ses.cycle(step)
    pt["new"] = ses.new if ok else []
    try:
        from . import quaddraw as Q
        Q._patch_mark(obj, pt)
    except Exception:
        pass
    op._rev = getattr(op, "_rev", 0) + 1
    try:
        context.workspace.status_text_set(f"Patch layout {ses.label}  |  Shift+Wheel next layout  |  "
                                          "Click / Enter keep  |  Esc remove")
    except Exception:
        pass
    return ok


# ---------------------------------------------------------------------------------------------------------------
# operators
# ---------------------------------------------------------------------------------------------------------------

class MODPRO_OT_patch_pattern(bpy.types.Operator):
    """Fill the selected closed border with quads in the layout you pick (grid, 1, 2 or 3 poles). F9: try the next
variant. Odd borders get one triangle in their sharpest corner"""
    bl_idname = "modpro.patch_pattern"
    bl_label = "Patch Pattern"
    bl_options = {'REGISTER', 'UNDO'}

    pattern: EnumProperty(name="Pattern", items=FAMILIES, default='AUTO')
    variant: IntProperty(name="Variant", default=0, min=0, description="Next layout of this pattern (wraps around)")
    on_live: BoolProperty(name="On Live Surface", default=True)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        loop = selected_loop(bm)
        if loop is None:
            self.report({'WARNING'}, "Select one closed border loop (the edges around a hole, Alt+click)")
            return {'CANCELLED'}
        bm.verts.index_update()
        ses = PatchSession(context, obj, [v.index for v in loop], self.pattern, live=self.on_live)
        if not ses.cands:
            self.report({'WARNING'}, f"No {FAMILY_NAMES[self.pattern]} layout fits a border of {len(loop)} edges")
            return {'CANCELLED'}
        if not ses.show(self.variant):
            self.report({'WARNING'}, "Couldn't fill this border")
            return {'CANCELLED'}
        ses.keep()
        self.report({'INFO'}, f"Patch {ses.label}")
        return {'FINISHED'}


def _draw_hud(self, context):
    import blf
    ses = getattr(self, "ses", None)
    if ses is None:
        return
    try:
        blf.size(0, 14)
        blf.color(0, 1, 1, 1, 0.95)
        blf.position(0, self.mouse[0] + 18, self.mouse[1] - 22, 0)
        blf.draw(0, ses.label)
        blf.size(0, 11)
        blf.color(0, 1, 1, 1, 0.6)
        blf.position(0, self.mouse[0] + 18, self.mouse[1] - 38, 0)
        blf.draw(0, "Wheel layout · Click/Enter keep · Esc remove")
    except Exception:
        pass


class MODPRO_OT_patch_pattern_modal(bpy.types.Operator):
    """Fill a hole with quads and pick the layout with the wheel (grid, 1, 2 or 3 poles): put the mouse by the hole
(or select its border), then wheel, click or Enter to keep, Esc to take it out"""
    bl_idname = "modpro.patch_pattern_modal"
    bl_label = "Patch Patterns"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def invoke(self, context, event):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        loop = selected_loop(bm)
        if loop is None and context.region_data is not None:
            loop = ring_near_mouse(context, obj, bm, self.mouse)
        if loop is None:
            self.report({'WARNING'}, "Put the mouse by a hole, or select its border")
            return {'CANCELLED'}
        bm.verts.index_update()
        self.ses = PatchSession(context, obj, [v.index for v in loop])
        if not self.ses.cands or not self.ses.show(0):
            self.report({'WARNING'}, f"No quad layout fits this border ({len(loop)} edges)")
            return {'CANCELLED'}
        self._handle = bpy.types.SpaceView3D.draw_handler_add(_draw_hud, (self, context), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        self._status(context)
        try:
            from . import autosave
            autosave.session_begin(self.bl_idname)
        except Exception:
            pass
        return {'RUNNING_MODAL'}

    def _status(self, context):
        try:
            context.workspace.status_text_set(f"Patch {self.ses.label}  |  Wheel next/previous layout  |  "
                                              "Click / Enter keep  |  Esc / right-click remove")
        except Exception:
            pass
        if context.area:
            context.area.tag_redraw()

    def _end(self, context):
        if getattr(self, "_handle", None) is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        try:
            context.workspace.status_text_set(None)
        except Exception:
            pass
        try:
            from . import autosave
            autosave.session_end(self.bl_idname)
        except Exception:
            pass
        if context.area:
            context.area.tag_redraw()

    def modal(self, context, event):
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        try:
            from . import autosave
            if autosave.handle_save_key(self, context, event):
                return {'RUNNING_MODAL'}
        except Exception:
            pass
        if event.value == 'PRESS' and event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS',
                                                     'NUMPAD_MINUS', 'RIGHT_ARROW', 'LEFT_ARROW'}:
            step = 1 if event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS', 'RIGHT_ARROW'} else -1
            self.ses.cycle(step)
            self._status(context)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE', 'F'}:
            self.ses.keep()
            self._end(context)
            return {'FINISHED'}
        if event.value == 'PRESS' and event.type in {'ESC', 'RIGHTMOUSE'}:
            self.ses.cancel()
            self._end(context)
            return {'CANCELLED'}
        if event.type == 'MOUSEMOVE' and context.area:
            context.area.tag_redraw()
        return {'RUNNING_MODAL'} if event.type not in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} \
            else {'PASS_THROUGH'}


classes = (MODPRO_OT_patch_pattern, MODPRO_OT_patch_pattern_modal)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
