# Mako Mesh — Face Grid: a grid on the face under the mouse; draw on it, then push the drawing in or pull it out
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Face Grid (Hard S). Point at a face: a grid lies on it, turned the way the face runs, with whole cells from edge to edge.
Draw with cells, lines or circles. Blue is solid, red is open: a red shape inside a blue one is a hole in it. Then take the
drawing itself and push it in (a cut) or pull it out (raised); past the back it goes through.

Every drawing is one live cut with a step in the History, kept as a drawing: Edit Grid Drawing opens it again.

Parts: the face (Face: region, direction, border), the grid (Grid: pure 2D), the drawing (region_of: shapes -> outlines with
holes -> corners), the solid (build_mesh), the tool (Session: plain events in, so tests can drive it) and the operators."""
import json
import math

import bpy
import numpy as np
from bpy.props import BoolProperty
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import delaunay_2d_cdt

from . import facebend as FB
from . import hs_tools as HS
from . import stencil as ST

KEY = "mako_grid"
CORNERS = ('SHARP', 'FLAT', 'ROUND')
TOOLS = (('CELLS', "Cells"), ('LINES', "Lines"), ('CIRCLE', "Circle"), ('POLY', "Triangle"))
SIDES = (3, 4, 5, 6, 8)
NAMES = {3: "Triangle", 4: "Diamond", 5: "Pentagon", 6: "Hexagon", 8: "Octagon"}
_last = {"mode": 'FIT', "count": 8, "size": 0.0, "tool": 'CELLS'}


# ---------------------------------------------------------------- the part, as it is now
class Part:
    """The evaluated part in world space: rays, coplanar regions, thickness."""

    def __init__(self, context, ob):
        dg = context.evaluated_depsgraph_get()
        dg.update()
        oe = ob.evaluated_get(dg)
        me = oe.to_mesh()
        try:
            mw = np.array(ob.matrix_world)

            def get(what, key, kind, k=1):
                a = np.empty(len(what) * k, kind)
                what.foreach_get(key, a)
                return a.reshape(-1, k) if k > 1 else a
            self.co = get(me.vertices, "co", np.float32, 3) @ mw[:3, :3].T + mw[:3, 3]
            self.start, self.total = get(me.polygons, "loop_start", np.int32), get(me.polygons, "loop_total", np.int32)
            self.vert, self.edge = get(me.loops, "vertex_index", np.int32), get(me.loops, "edge_index", np.int32)
            me.calc_loop_triangles()
            tris = get(me.loop_triangles, "vertices", np.int32, 3)
            self.poly = get(me.loop_triangles, "polygon_index", np.int32)
        finally:
            oe.to_mesh_clear()
        n = len(self.start)
        self.face = np.repeat(np.arange(n), self.total)
        a, b, c = (self.co[tris[:, k]] for k in range(3))
        cr = np.cross(b - a, c - a)                     # face normals in the world (also for scaled parts)
        nor = np.zeros((n, 3))
        for k in range(3):
            nor[:, k] = np.bincount(self.poly, cr[:, k], n)
        self.area = np.linalg.norm(nor, axis=1) / 2
        self.nor = nor / np.maximum(np.linalg.norm(nor, axis=1), 1e-20)[:, None]
        self.size = float(np.linalg.norm(self.co.max(0) - self.co.min(0))) if len(self.co) else 1.0
        self.bvh = BVHTree.FromPolygons(self.co.tolist(), tris.tolist()) if len(tris) else None
        self.closed = bool(n) and bool((np.bincount(self.edge) == 2).all())

    def ray(self, o, d, far=1e9):
        """(point, normal towards the ray, polygon) or None."""
        p, _n, t, _d = self.bvh.ray_cast(o, d, far) if self.bvh else (None,) * 4
        if p is None:
            return None
        f = int(self.poly[t])
        n = Vector(self.nor[f])
        return p, (-n if n.dot(d) > 0 else n), f

    def region(self, f, n):
        """The polygons joined to f that lie in its plane."""
        n = np.array(n)
        h = self.co @ n
        at = h[self.vert[self.start[f]]]
        flat = np.abs(self.nor @ n) > 0.99996
        off = np.abs(h[self.vert] - at) > self.size * 1e-4
        flat &= np.bincount(self.face, off, len(self.start)) == 0
        flat[f] = True
        loops = np.flatnonzero(flat[self.face])
        order = loops[np.argsort(self.edge[loops], kind="stable")]
        e, g = self.edge[order], self.face[order]
        same = np.flatnonzero(e[1:] == e[:-1])
        a, b = g[same], g[same + 1]
        mark = np.zeros(len(flat), bool)
        mark[f] = True
        while True:
            go = mark[a] != mark[b]
            if not go.any():
                return np.flatnonzero(mark)
            mark[a[go]] = mark[b[go]] = True

    def border(self, faces):
        """Closed vertex loops around a region."""
        on = np.zeros(len(self.start), bool)
        on[faces] = True
        loops = np.flatnonzero(on[self.face])
        many = np.bincount(self.edge[loops], minlength=int(self.edge.max()) + 1)
        rim = loops[many[self.edge[loops]] == 1]
        nxt = rim + 1
        last = self.start[self.face[rim]] + self.total[self.face[rim]]
        nxt = np.where(nxt == last, self.start[self.face[rim]], nxt)
        go = {}
        for a, b in zip(self.vert[rim].tolist(), self.vert[nxt].tolist()):
            go.setdefault(a, []).append(b)
        out = []
        while go:
            a = next(iter(go))
            ring = []
            while a in go:
                ring.append(a)
                to = go[a]
                b = to.pop()
                if not to:
                    del go[a]
                a = b
            if len(ring) > 2:
                out.append(ring)
        return out

    def inside(self, p):
        """Is a point in the solid? (odd number of walls along one direction)"""
        d, o, odd = Vector((0.2113, 0.5717, 0.7927)), Vector(p), False
        for _ in range(64):
            q = self.bvh.ray_cast(o, d)[0]
            if q is None:
                return odd
            odd, o = not odd, q + d * self.size * 1e-5
        return odd

    def wall(self, p, n):
        """Thickness under a point of the surface, 0 when there is nothing behind it."""
        q = self.bvh.ray_cast(p - n * self.size * 1e-4, -n)[0]
        return (q - p).length if q is not None else 0.0


_bare = {}


def bare_part(context, ob, part):
    """The part as it is without its cuts: what a wall was before pieces were taken out of it. (Kept while it does not change.)"""
    cuts = [m for m, _c, _o in HS.cut_mods(ob) if m.show_viewport]
    if not cuts:
        return part
    me = ob.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    off = {m.name for m in cuts}
    key = (len(me.polygons), hash(co.tobytes()), tuple(round(x, 6) for r in ob.matrix_world for x in r),
           tuple((m.name, m.type, m.show_viewport) for m in ob.modifiers if m.name not in off and not m.name.startswith("MP Cuts")))
    got = _bare.get(ob.name)
    if got is None or got[0] != key:
        for m in cuts:
            m.show_viewport = False
        try:
            context.view_layer.update()
            if len(_bare) > 4:
                _bare.clear()
            got = _bare[ob.name] = (key, Part(context, ob))
        finally:
            for m in cuts:
                m.show_viewport = True
    return got[1]


class Face:
    """A flat region: its frame (X along the way most of its border runs), its border in 2D."""

    def __init__(self, part, hit, turn=None):
        p, n, f = hit
        self.part, self.normal = part, n
        faces = part.region(f, n)
        rings = part.border(faces)
        ref = Vector((0, 0, 1)).cross(n)
        ref = ref.normalized() if ref.length > 0.05 else (Vector((1, 0, 0)) - n * n.x).normalized()
        side = n.cross(ref)
        pts = [[Vector(part.co[i]) for i in r] for r in rings]
        flat = [[Vector((q.dot(ref), q.dot(side))) for q in r] for r in pts] or [[Vector((0, 0))]]
        flat.sort(key=lambda r: -abs(_area(r)))
        a = direction(flat) if turn is None else turn
        x = ref * math.cos(a) + side * math.sin(a)
        if max(x, key=abs) < 0:                         # never depends on the camera: the same grid every time
            x = -x
        y = n.cross(x)
        base = p - n * ((p - Vector(part.co[part.vert[part.start[f]]])).dot(n))
        rim = [[Vector(((q - base).dot(x), (q - base).dot(y))) for q in r] for r in pts] or [[Vector((0, 0))]]
        rim.sort(key=lambda r: -abs(_area(r)))
        lo = Vector((min(q.x for q in rim[0]), min(q.y for q in rim[0])))
        hi = Vector((max(q.x for q in rim[0]), max(q.y for q in rim[0])))
        mid = (lo + hi) / 2                             # the frame sits in the middle of the face
        self.frame = Matrix((x, y, n)).transposed().to_4x4()
        self.frame.translation = base + x * mid.x + y * mid.y
        self.rings = [[q - mid for q in r] for r in rim]
        self.base = self.rings[0]                       # what the grid is fitted to
        self.half = (hi - lo) / 2
        self.area = sum(float(part.area[i]) for i in faces)
        self.tiny = min(self.half) * 2 < part.size * 0.004 or len(faces) == 1 and len(rings) == 1 and self._bent(part, faces[0])

    @staticmethod
    def _bent(part, f):
        """One polygon of a curved surface: most neighbours lean a little, none lies in its plane."""
        loops = range(part.start[f], part.start[f] + part.total[f])
        near = {int(g) for i in loops for g in part.face[np.flatnonzero(part.edge == part.edge[i])] if g != f}
        lean = [float(part.nor[g] @ part.nor[f]) for g in near]
        # ... and they are of its own size: the thin strips of a bevel around a cap do not make it a curved surface
        size = float(np.median([part.area[g] for g, x in zip(near, lean) if 0.9 < x < 0.99996] or [0.0]))
        return sum(0.9 < x < 0.99996 for x in lean) >= 2 and size > 0.3 * float(part.area[f])

    curved = False

    def world(self, q, h=0.0):
        return self.frame @ Vector((q.x, q.y, h))

    def normal_at(self, _q):
        return self.normal

    def adopt(self, frame, ring):
        """Use the frame (and the extent) this plane had before: a cut at its border must not move the grid."""
        m = frame.inverted() @ self.frame
        self.rings = [[(m @ Vector((q.x, q.y, 0))).xy for q in r] for r in self.rings]
        self.frame, self.base = frame.copy(), ring

    def key(self):
        n, o = self.normal, self.frame.translation
        s = self.part.size
        return tuple(round(c, 3) for c in n) + (round(o.dot(n) / s, 4),)


def _area(r):
    return sum(r[i - 1].x * r[i].y - r[i].x * r[i - 1].y for i in range(len(r))) / 2


def direction(rings):
    """The angle (0..90°) most of the border runs at; holes count for a quarter."""
    bins, total = {}, 0.0
    for k, r in enumerate(rings):
        for i in range(len(r)):
            d = r[i] - r[i - 1]
            ln = d.length * (1.0 if k == 0 else 0.25)
            if ln <= 0:
                continue
            total += ln
            a = math.degrees(math.atan2(d.y, d.x)) % 90.0
            bins.setdefault(round(a) % 90, []).append((ln, a))
    if not bins:
        return 0.0
    # neighbours count too: an edge at 44.6 and one at 45.4 run the same way
    score = {b: sum(ln for c in (b - 1, b, b + 1) for ln, _a in bins.get(c % 90, ())) for b in bins}
    top = max(score.values())
    if top < total * 0.25:
        return 0.0
    best = min((b for b in score if score[b] > top * 0.98), key=lambda b: min(b, 90 - b))
    got = [(ln, (a - best + 45) % 90 - 45 + best) for c in (best - 1, best, best + 1) for ln, a in bins.get(c % 90, ())]
    return math.radians(sum(ln * a for ln, a in got) / sum(ln for ln, _a in got))


# ---------------------------------------------------------------- the grid
def nice(x):
    """1, 2 or 5 times a power of ten, the one closest to x."""
    if x <= 0:
        return 0.1
    k = 10.0 ** math.floor(math.log10(x))
    return min((k, 2 * k, 5 * k, 10 * k), key=lambda v: abs(math.log(v / x)))


class Grid:
    """Cells on a face, in the face's 2D frame: an origin, a turn, the size of a cell and how many."""

    def __init__(self, face, mode='FIT', count=8, size=0.0, turn=0.0, origin=None):
        self.mode, self.count, self.turn, self.size = mode, max(1, int(count)), turn, size
        c, s = math.cos(turn), math.sin(turn)
        self.x, self.y = Vector((c, s)), Vector((-s, c))
        pts = [Vector((p.dot(self.x), p.dot(self.y))) for p in face.base]
        lo = Vector((min(p.x for p in pts), min(p.y for p in pts)))
        hi = Vector((max(p.x for p in pts), max(p.y for p in pts)))
        w, h = max(hi.x - lo.x, 1e-9), max(hi.y - lo.y, 1e-9)
        if mode == 'FIT':
            cell = min(w, h) / self.count
            self.nx, self.ny = max(1, round(w / cell)), max(1, round(h / cell))
            self.cell = Vector((w / self.nx, h / self.ny))
            self.o = lo
        else:
            self.size = size or nice(min(w, h) / self.count)
            self.cell = Vector((self.size, self.size))
            o = Vector((origin.dot(self.x), origin.dot(self.y))) if origin is not None else lo
            k = Vector((math.floor((lo.x - o.x) / self.size + 1e-6), math.floor((lo.y - o.y) / self.size + 1e-6)))
            self.o = Vector((o.x + k.x * self.size, o.y + k.y * self.size))
            self.nx, self.ny = (max(1, math.ceil((a - b) / self.size - 1e-6)) for a, b in ((hi.x, self.o.x), (hi.y, self.o.y)))
        self.mid = self.out((self.nx / 2, self.ny / 2)) if mode == 'FIT' else self.x * (lo.x + hi.x) / 2 + self.y * (lo.y + hi.y) / 2

    def to(self, p):
        """Plane -> cells."""
        return Vector(((p.dot(self.x) - self.o.x) / self.cell.x, (p.dot(self.y) - self.o.y) / self.cell.y))

    def out(self, c):
        """Cells -> plane."""
        return self.x * (self.o.x + c[0] * self.cell.x) + self.y * (self.o.y + c[1] * self.cell.y)

    def snap(self, p, part=2):
        """The nearest grid point; part=2: also half cells."""
        c = self.to(p)
        return self.out((round(c.x * part) / part, round(c.y * part) / part))

    def block(self, p, q, square=False):
        """The cells from p to q, as an outline."""
        a, b = self.to(p), self.to(q)
        i, j, k, m = math.floor(a.x), math.floor(a.y), math.floor(b.x), math.floor(b.y)
        if square:
            d = max(abs(k - i), abs(m - j))
            k, m = i + (d if k >= i else -d), j + (d if m >= j else -d)
        x0, x1, y0, y1 = min(i, k), max(i, k) + 1, min(j, m), max(j, m) + 1
        return [self.out(c) for c in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], (x1 - x0, y1 - y0)

    def lines(self, rings, step=1):
        """Grid lines cut to the border: [(a, b, strength)]; strength 1 for every fourth line from the middle."""
        segs = []
        for r in rings:
            segs += [(self.to(r[i - 1]), self.to(r[i])) for i in range(len(r))]
        a = np.array([[s[0].x, s[0].y, s[1].x, s[1].y] for s in segs])
        out = []
        for axis, n in ((0, self.nx), (1, self.ny)):
            o = 1 - axis
            for i in range(0, n + 1, step):
                at = min(max(i, 1e-4), n - 1e-4)
                hit = (a[:, axis] > at) != (a[:, axis + 2] > at)
                s = a[hit]
                if not len(s):
                    continue
                t = (at - s[:, axis]) / (s[:, axis + 2] - s[:, axis])
                v = np.sort(s[:, o] + (s[:, o + 2] - s[:, o]) * t)
                strong = (i - n // 2) % 4 == 0
                for u, w in zip(v[::2], v[1::2]):
                    p, q = ((i, u), (i, w)) if axis == 0 else ((u, i), (w, i))
                    out.append((self.out(p), self.out(q), strong))
        return out

    def data(self):
        return {"mode": self.mode, "count": self.count, "size": self.size, "turn": self.turn}


def _round(ring):
    """(centre, radius) of a ring that is a circle, else None."""
    if len(ring) < 8:
        return None
    a = _area(ring)
    if abs(a) < 1e-18:
        return None
    x = y = 0.0
    for i in range(len(ring)):
        p, q = ring[i - 1], ring[i]
        k = p.x * q.y - q.x * p.y
        x, y = x + (p.x + q.x) * k, y + (p.y + q.y) * k
    c = Vector((x, y)) / (6 * a)
    d = [(q - c).length for q in ring]
    r = sum(d) / len(d)
    return (c, r) if max(d) - min(d) < r * 0.02 else None


class Round(Grid):
    """Slices and rings around a middle: the face's own, or that of a round hole. Cells are pieces of a ring."""

    def __init__(self, face, count=24, turn=0.0, center=None, copies=8, at=None):
        self.mode, self.count, self.turn, self.size = 'ROUND', max(1, int(count)), turn, 0.0
        self.copies = copies
        c, s = math.cos(turn), math.sin(turn)
        self.x, self.y = Vector((c, s)), Vector((-s, c))
        if center is None:
            got = _round(face.base)
            lo = Vector((min(p.x for p in face.base), min(p.y for p in face.base)))
            hi = Vector((max(p.x for p in face.base), max(p.y for p in face.base)))
            center = got[0] if got else (lo + hi) / 2
            if at is not None:                          # beside a round hole: around that one
                for q in filter(None, map(_round, face.rings[1:])):
                    if (at - q[0]).length < q[1] * 2.5:
                        center = q[0]
        self.mid = self.o = Vector(center)
        near, far = 1e18, 0.0
        for i in range(len(face.base)):
            a, b = face.base[i - 1], face.base[i]
            d = b - a
            t = min(max((self.mid - a).dot(d) / max(d.length_squared, 1e-20), 0), 1)
            near, far = min(near, (a + d * t - self.mid).length), max(far, (b - self.mid).length)
        self.nx = self.count
        self.reach = max(near, far * 0.05)
        n = max(1, round(self.nx / (math.tau * 0.66)))   # cells about as long as wide, two thirds out
        self.step = (self.reach if near > far * 0.05 else far) / n
        self.ny = max(1, math.ceil(far / self.step - 0.02))
        self.cell = Vector((self.step, self.step))
        self.face, self._lines = face, {}

    def to(self, p):
        """Plane -> (slices, rings)."""
        d = p - self.mid
        return Vector((math.atan2(d.dot(self.y), d.dot(self.x)) % math.tau / math.tau * self.nx, d.length / self.step))

    def out(self, c):
        a = math.tau * c[0] / self.nx
        return self.mid + (self.x * math.cos(a) + self.y * math.sin(a)) * (c[1] * self.step)

    def arc(self, a, b, r):
        k = max(1, math.ceil(abs(b - a) / self.nx * 360 / 5 - 1e-6))
        return [self.out((a + (b - a) * i / k, r)) for i in range(k + 1)]

    def block(self, p, q, square=False):
        a, b = self.to(p), self.to(q)
        i, j, m, n = math.floor(a.x), math.floor(a.y), math.floor(b.x), math.floor(b.y)
        d = (m - i + self.nx // 2) % self.nx - self.nx // 2     # the short way round
        if getattr(self, "way", 0) * d < 0:                     # ... but a drag past half the circle goes on
            d += self.nx if self.way > 0 else -self.nx
        if square:
            k = max(abs(d), abs(n - j))
            d, n = k if d >= 0 else -k, j + (k if n >= j else -k)
        d = max(-self.nx, min(self.nx, d))
        x0, x1, y0, y1 = min(i, i + d), max(i, i + d) + 1, max(min(j, n), 0), max(j, n) + 1
        x1 = min(x1, x0 + self.nx)
        top = self.arc(x0, x1, y1)
        if y0 == 0:
            pts = top[:-1] if x1 - x0 == self.nx else top + [self.mid.copy()]
        else:
            pts = top + self.arc(x1, x0, y0)
        return pts, (x1 - x0, y1 - y0)

    def lines(self, rings, step=1):
        if step in self._lines:
            return self._lines[step]
        segs = []
        for r in range(step, self.ny + 1, step):
            pts = self.arc(0, self.nx, min(r, self.ny))
            segs += [(a, b, False) for a, b in zip(pts, pts[1:])]
        each = max(1, self.nx // max(self.copies, 1)) if self.copies > 1 else max(1, self.nx // 4)
        for i in range(0, self.nx, step if self.nx % step == 0 else 1):
            first = 0 if i % each == 0 else 1            # the middle stays readable
            segs += [(self.out((i, r / 4)), self.out((i, (r + 1) / 4)), i % each == 0) for r in range(first * 4, self.ny * 4)]
        mid = np.array([((a.x + b.x) / 2, (a.y + b.y) / 2) for a, b, _s in segs])
        on = np.zeros(len(mid), bool)
        for r in rings:
            on ^= _within(r, mid)
        self._lines[step] = [s for s, k in zip(segs, on) if k]
        return self._lines[step]

    def data(self):
        return {"mode": 'ROUND', "count": self.count, "size": 0.0, "turn": self.turn, "center": [self.mid.x, self.mid.y], "copies": self.copies}


# ---------------------------------------------------------------- the drawing: shapes -> outlines
def circle(c, r, n=72):
    return [c + Vector((math.cos(math.tau * k / n), math.sin(math.tau * k / n))) * r for k in range(n)]


def polygon(c, tip, n):
    """n even sides around c with a corner at tip."""
    d = tip - c
    return [turned(tip, c, math.tau * k / n) if d.length else c.copy() for k in range(n)]


def _within(ring, pts):
    """Even-odd test of many points."""
    r = np.array([(p.x, p.y) for p in ring])
    a = np.roll(r, 1, axis=0)
    x, y = pts[:, :1], pts[:, 1:]
    cross = (a[:, 1] > y) != (r[:, 1] > y)
    with np.errstate(divide='ignore', invalid='ignore'):
        at = (r[:, 0] - a[:, 0]) * (y - a[:, 1]) / (r[:, 1] - a[:, 1]) + a[:, 0]
    return (cross & (x < at)).sum(1) % 2 == 1


def turned(q, mid, a):
    d, c, s = q - mid, math.cos(a), math.sin(a)
    return Vector((mid.x + d.x * c - d.y * s, mid.y + d.x * s + d.y * c))


def comes(q, g, k, n):
    """Copy k of n around the middle; on a rolled out surface around the part."""
    if g.get("wrap"):
        return Vector((q.x + g["wrap"] * k / n, q.y))
    return turned(q, g["mid"], math.tau * k / n)


def rolled(shapes, wrap):
    """(the shapes cut to one turn, where that turn starts, is something drawn right there?). What runs over the seam comes in
    again on the other side; the seam lies in a gap of the drawing when there is one."""
    spans = []
    for s in shapes:
        if not s.get("hole"):
            x = [q.x for q in s["p"]]
            lo, hi = min(x), max(x)
            if hi - lo >= wrap * 0.99999:
                spans = [(0.0, wrap)]
                break
            lo, n = lo % wrap, hi - lo
            spans += [(lo, lo + n)] if lo + n <= wrap else [(lo, wrap), (0.0, lo + n - wrap)]
    spans.sort()
    gaps, at = [], 0.0
    for lo, hi in spans:
        if lo > at:
            gaps.append((lo - at, at, lo))
        at = max(at, hi)
    if at < wrap:
        first = spans[0][0] if spans else 0.0
        gaps = [g for g in gaps if g[1] > 0] + [(wrap - at + first, at, wrap + first)]
    best = max(gaps, default=(0.0, 0.0, 0.0))
    seam = best[0] < wrap * 1e-4
    x0 = ((best[1] + best[2]) / 2) % wrap
    if seam:                                            # all the way round: it closes where no corner is near
        xs = sorted({round(q.x % wrap, 6) for s in shapes for q in s["p"]})
        x0 = max((((b - a) % wrap or wrap, (a + ((b - a) % wrap or wrap) / 2) % wrap) for a, b in zip(xs, xs[1:] + xs[:1])))[1]
    out = []
    for s in shapes:
        x = [q.x for q in s["p"]]
        k0, k1 = math.floor((x0 - max(x)) / wrap), math.ceil((x0 + wrap - min(x)) / wrap)
        for k in range(k0, k1 + 1):
            if max(x) + k * wrap > x0 and min(x) + k * wrap < x0 + wrap:
                out.append({**s, "p": [Vector((q.x + k * wrap, q.y)) for q in s["p"]]})
    return out, x0, seam


def even_out(shapes, tol):
    """Copies that touch differ by rounding: the same place gets the same number."""
    pts = [q for s in shapes for q in s["p"]]
    for k in (0, 1):
        v = np.array([q[k] for q in pts])
        order = np.argsort(v)
        group = np.concatenate(([0], np.cumsum(np.diff(v[order]) > tol)))
        mean = np.bincount(group, v[order]) / np.bincount(group)
        for i, x in zip(order.tolist(), mean[group].tolist()):
            pts[i][k] = x


def region(draw):
    """[(outline, [holes])] of a drawing before its corners are cut: with symmetry, copies, and once around."""
    g = draw["axes"]
    shapes = mirrored(draw["shapes"], draw["sym"], g["mid"], g["x"], g["y"], draw.get("spin", 1), g)
    if not g.get("wrap"):
        return region_of(shapes), None
    shapes, x0, seam = rolled(shapes, g["wrap"])
    even_out(shapes, g["wrap"] * 3e-6)
    return region_of(shapes, window=(x0, x0 + g["wrap"]) if seam else None), (x0, x0 + g["wrap"]) if seam else None


def mirrored(shapes, sym, mid, gx, gy, spin=1, g=None):
    """The shapes, their reflections about the middle (sym: left-right, up-down) and their copies around it."""
    out = list(shapes)
    for on, ax in zip(sym, (gx, gy)):
        if on:
            out += [{**s, "p": [q - ax * 2 * (q - mid).dot(ax) for q in s["p"]][::-1]} for s in out]
    if spin > 1:
        out = [{**s, "p": [comes(q, g or {"mid": mid}, k, spin) for q in s["p"]]} for k in range(spin) for s in out]
    return out


def region_of(shapes, tol=2e-6, window=None):
    """What is solid: all blue shapes together without the red ones. [(outline, [holes])], outlines counter-clockwise."""
    blue = [s for s in shapes if not s.get("hole") and len(s["p"]) > 2]
    red = [s for s in shapes if s.get("hole") and len(s["p"]) > 2]
    if not blue:
        return []
    span = max((q.length for s in blue + red for q in s["p"]), default=1.0) or 1.0
    vs, es = [], []
    for s in blue + red:
        k, n = len(vs), len(s["p"])
        vs += [q / span for q in s["p"]]
        es += [(k + i, k + (i + 1) % n) for i in range(n)]
    if window:                                          # one turn of a rolled out surface: only what lies in it
        y = [q.y for s in blue + red for q in s["p"]]
        k, lo, hi = len(vs), min(y) - span * 0.01, max(y) + span * 0.01
        vs += [Vector(q) / span for q in ((window[0], lo), (window[1], lo), (window[1], hi), (window[0], hi))]
        es += [(k, k + 1), (k + 1, k + 2), (k + 2, k + 3), (k + 3, k)]
    co, _e, tris, _v, _x, _f = delaunay_2d_cdt(vs, es, [], 0, max(tol, 1e-6))
    if not tris:
        return []
    p = np.array([(c.x, c.y) for c in co]) * span
    t = np.array(tris)
    mid = p[t].mean(1)
    on = np.zeros(len(t), bool)
    for s in blue:
        on |= _within(s["p"], mid)
    for s in red:
        on &= ~_within(s["p"], mid)
    if window:
        on &= (mid[:, 0] > window[0]) & (mid[:, 0] < window[1])
    a, b, c = p[t[:, 0]], p[t[:, 1]], p[t[:, 2]]
    turn = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    t = np.where(turn[:, None] < 0, t[:, ::-1], t)[on & (np.abs(turn) > (span * 1e-7) ** 2)]
    go, both = {}, {(int(x), int(y)) for f in t for x, y in zip(f, np.roll(f, -1))}
    for x, y in both:
        if (y, x) not in both:
            go.setdefault(x, []).append(y)
    rings = []
    pinch = {v for v, to in go.items() if len(to) > 1}
    while go:
        first = a = next(iter(go))
        ring, came = [], None
        while a in go:
            ring.append(a)
            to = go[a]
            if len(to) > 1 and came is not None:        # two corners touch here: stay on the same piece
                d = p[a] - p[came]
                to.sort(key=lambda v: -math.atan2(d[0] * (p[v] - p[a])[1] - d[1] * (p[v] - p[a])[0], float(d @ (p[v] - p[a]))))
            b = to.pop(0)
            if not to:
                del go[a]
            came, a = a, b
            if a == first:
                break
        rings.append(ring)
    loops = []
    for ring in rings:
        pts = [(Vector(p[i]), i in pinch) for i in ring]
        pts = [q for i, q in enumerate(pts) if q[1] or (q[0] - pts[i - 1][0]).length > span * 1e-5]     # copies that touch: a hair apart
        pts = [q for i, q in enumerate(pts) if q[1] or abs(_bend(pts[i - 1][0], q[0], pts[(i + 1) % len(pts)][0])) > 1e-4]
        if len(pts) < 3 or abs(_area([q for q, _k in pts])) < (span * 1e-4) ** 2:
            continue
        flat = [q for q, _k in pts]
        for i, (q, k) in enumerate(pts):                # never four faces on one edge: draw both corners back a hair
            if k:
                u, w = (pts[i - 1][0] - q).normalized(), (pts[(i + 1) % len(pts)][0] - q).normalized()
                v = (u + w).normalized() if (u + w).length > 1e-6 else Vector((-u.y, u.x))
                flat[i] = q + v * span * 2e-4 * (1 if u.x * w.y - u.y * w.x < 0 else -1)
        loops.append(flat)
    outer = [r for r in loops if _area(r) > 0]
    got = [(r, []) for r in sorted(outer, key=_area)]
    for h in loops:
        if _area(h) < 0:
            q = np.array([(h[0].x, h[0].y)]) + np.array([tuple((h[1] - h[0]) * 0.5)])
            own = next((g for g in got if _within(g[0], q)[0]), None)
            if own:
                own[1].append(h)
    return got


def _bend(a, b, c):
    u, v = b - a, c - b
    return math.atan2(u.x * v.y - u.y * v.x, u.dot(v))


def corner_key(q, cell, wrap=0.0):
    if wrap:                                            # the same corner however often it goes round
        x = q.x % wrap
        q = Vector((0.0 if wrap - x < cell * 0.02 else x, q.y))
    return f"{round(q.x / cell * 100)},{round(q.y / cell * 100)}"


def style_at(styles, q, cell, other, wrap=0.0):
    """The style of the corner at q; a copy that was turned may land a hair beside its key."""
    got = styles.get(corner_key(q, cell, wrap))
    if got is None and styles:
        x, y = (int(v) for v in corner_key(q, cell, wrap).split(","))
        got = next((styles[k] for i in (-1, 0, 1) for j in (-1, 0, 1) if (k := f"{x + i},{y + j}") in styles), None)
    return got if got is not None else other


def corners_of(ring):
    """Indices of the real corners (the points of a circle are not)."""
    n = len(ring)
    return [i for i in range(n) if abs(_bend(ring[i - 1], ring[i], ring[(i + 1) % n])) > 0.35]


def on_seam(q, window):
    return window is not None and min(abs(q.x - window[0]), abs(q.x - window[1])) < (window[1] - window[0]) * 2e-5


def shape_corners(ring, styles, every, cell, wrap=0.0, window=None):
    """The outline with its corners cut flat or rounded. styles: {corner: (style, size)}, every: the style of the others."""
    n, out = len(ring), []
    real = set(corners_of(ring))
    want = {i: style_at(styles, ring[i], cell, every, wrap) for i in real if not on_seam(ring[i], window)}
    want = {i: w for i, w in want.items() if w[0] != 'SHARP' and w[1] > 0}
    gone, bent, nick = set(), {}, set()
    for i in want:                                      # a corner at the end of an arc: it may take more than one of its points
        q, side = ring[i], []
        for way in (-1, 1):
            pts, j, far = [q], i, 0.0
            while True:
                j = (j + way) % n
                far += (ring[j] - pts[-1]).length
                pts.append(ring[j])
                if j in real or j == i:
                    break
            side.append((pts, far * (0.499 if j in want else 0.98)))
        t = min(want[i][1], side[0][1], side[1][1])
        if t < min(want[i][1], cell) * 0.02:            # a nick where copies overlap: there is nothing to round
            nick.add(i)
            continue
        if t <= min((s[0][1] - q).length for s in side) * 0.98:
            continue
        ends = []
        for way, (pts, _far) in zip((-1, 1), side):
            left = t
            for k in range(1, len(pts)):
                ln = (pts[k] - pts[k - 1]).length
                if ln >= left:
                    ends.append((pts[k - 1].lerp(pts[k], left / max(ln, 1e-12)), (pts[k - 1] - pts[k]).normalized()))
                    break
                left -= ln
                gone.add((i + way * k) % n)
        (s, u), (e, v) = ends
        if want[i][0] == 'FLAT':
            bent[i] = [s, e]
            continue
        turn = abs(math.atan2(u.x * v.y - u.y * v.x, -u.dot(v)))
        k = max(4, math.ceil(turn / math.radians(5)))
        h = 4 / 3 * math.tan(turn / 4) / max(math.tan(turn / 2), 1e-6) * t if turn < 3 else t * 0.6
        a, b = s + u * h, e + v * h
        bent[i] = [s * (1 - x) ** 3 + a * 3 * x * (1 - x) ** 2 + b * 3 * x * x * (1 - x) + e * x ** 3 for x in (j / k for j in range(k + 1))]
    want = {i: w for i, w in want.items() if i not in nick}
    for i, q in enumerate(ring):
        if i in gone:
            continue
        if i in bent:
            out += bent[i]
            continue
        if i not in want:
            out.append(q)
            continue
        a, b = ring[i - 1], ring[(i + 1) % n]
        la, lb = (a - q).length, (b - q).length
        room = min(la * (0.499 if (i - 1) % n in want else 0.98), lb * (0.499 if (i + 1) % n in want else 0.98))
        t = min(want[i][1], room)
        u, v = (a - q).normalized(), (b - q).normalized()
        if want[i][0] == 'FLAT':
            out += [q + u * t, q + v * t]
            continue
        turn = abs(_bend(a, q, b))
        half = (math.pi - turn) / 2
        r = t * math.tan(half)
        mid = q + (u + v).normalized() * (r / max(math.sin(half), 1e-9))
        s, e = q + u * t - mid, q + v * t - mid
        k = max(4, math.ceil(turn / math.radians(5)))
        sign = 1 if s.x * e.y - s.y * e.x > 0 else -1
        for j in range(k + 1):
            x = turn * j / k * sign
            out.append(mid + Vector((s.x * math.cos(x) - s.y * math.sin(x), s.x * math.sin(x) + s.y * math.cos(x))))
    return out


def outlines(draw, face_mid=None):
    """[(outline, [holes])] of a drawing with its symmetry and corners."""
    g = draw["axes"]
    got, window = region(draw)
    cut = lambda r: shape_corners(r, draw["corners"], draw["every"], g["cell"], g.get("wrap", 0.0), window)         # noqa: E731
    return [(cut(o), [cut(h) for h in hs]) for o, hs in got]


class Warp:
    """What happens to a drawing between the face and its far end: smaller or larger, turned, its end leaning."""

    def __init__(self, draw, far, window=None):
        self.taper, self.twist = draw.get("taper", 0.0), draw.get("twist", 0.0)
        self.tilt, self.lean = draw.get("tilt", 0.0), draw.get("lean", 0.0)
        self.far = far                                  # the height of the far end, signed
        if window is not None:                          # a belt has no middle
            self.taper = self.twist = self.tilt = 0.0
        self.on = bool(far) and any(abs(v) > 1e-6 for v in (self.taper, self.twist, self.tilt))

    def rows(self, rows):
        """More rows where it turns."""
        if not self.on or abs(self.twist) < 1e-6:
            return rows
        out = [rows[0]]
        for a, b in zip(rows, rows[1:]):
            k = max(1, math.ceil(abs(self._t(b[0]) - self._t(a[0])) * abs(self.twist) / math.radians(5)))
            out += [(a[0] + (b[0] - a[0]) * i / k, a[1] + (b[1] - a[1]) * i / k) for i in range(1, k + 1)]
        return out

    def _t(self, h):
        return min(max(h / self.far, 0.0), 1.0)

    def put(self, pts, h, mid):
        """(points, heights) of a row."""
        if not self.on:
            return pts, [h] * len(pts)
        t = self._t(h)
        s, a = max(1 - self.taper * t, 0.02), self.twist * t
        pts = [turned(mid + (q - mid) * s, mid, a) for q in pts]
        if abs(self.tilt) < 1e-6 or t == 0:
            return pts, [h] * len(pts)
        d = Vector((math.cos(self.lean), math.sin(self.lean))) * math.tan(self.tilt) * t
        least = abs(self.far) * 0.03 * t                # the end never comes back through the face
        up = [h + (q - mid).dot(d) for q in pts]
        return pts, [max(x, least) if self.far > 0 else min(x, -least) for x in up]


def middle(ring):
    return Vector(((min(q.x for q in ring) + max(q.x for q in ring)) / 2, (min(q.y for q in ring) + max(q.y for q in ring)) / 2))


def foot_rows(rows, r):
    """The raised solid flares into the face: a hollow quarter round of radius r where they meet."""
    low = rows[-1]
    keep = [x for x in rows[:-1] if x[0] > r * 1.02]
    g = keep[-1][1] if keep else 0.0
    arc = [(r * (1 - math.sin(a)), g + r * (1 - math.cos(a))) for a in (math.pi / 2 * k / 8 for k in range(9))]
    return [*keep, *arc, (low[0], g + r)]


def foot_room(pieces, r):
    """The largest flare (up to r) that closes no hole and runs into no other piece."""
    for _o, holes in pieces:
        for h in holes:
            r = min(r, 0.4 * min(max(q[k] for q in h) - min(q[k] for q in h) for k in (0, 1)))
    for _ in range(6):
        wide = [{"p": grown(o, r)} for o, _h in pieces]
        if len(pieces) == 1 or len(region_of(wide)) == len(pieces):
            return r
        r *= 0.6
    return 0.0


def grown(ring, d, window=None):
    """Every point moved out of the solid by d (rings run with the solid on their left). Where the drawing closes on itself
    around the part its two ends stay where they are."""
    n, out = len(ring), []
    for i, q in enumerate(ring):
        if window is not None and on_seam(q, window):
            a, b = ring[i - 1], ring[(i + 1) % n]
            if on_seam(a, window) != on_seam(b, window):
                e = (q - a) if on_seam(b, window) else (b - q)
                e = e.normalized()
                out.append(Vector((q.x, q.y - e.x * d / max(abs(e.x), 0.35) if e.length else q.y)))
            else:
                out.append(q.copy())
            continue
        a, b = (q - ring[i - 1]).normalized(), (ring[(i + 1) % n] - q).normalized()
        u, v = Vector((a.y, -a.x)), Vector((b.y, -b.x))
        m = u + v
        m = m.normalized() if m.length > 1e-6 else u
        out.append(q + m * (d / max(m.dot(u), 0.35)))
    return out


# ---------------------------------------------------------------- the solid
def build_mesh(name, pieces, rows, open_floor=False, push=None, warp=None):
    """A closed solid from outlines with holes. rows: [(height, growth)] from the top down. push: {outline number: [vector]}
    that carries sides lying on the border of the part past it. open_floor marks the floors: a hole in a sheet drops them."""
    co, faces, deep = [], [], []
    num = 0
    for outer, holes in pieces:
        rings = [outer, *holes]
        mid = middle(outer)
        ids = []                                        # [row][ring] -> vertex numbers
        for h, g in rows:
            line = []
            for k, r in enumerate(rings):
                move = push.get(num + k) if push else None
                pts = grown(r, g)
                pts = [q + move[i] for i, q in enumerate(pts)] if move else pts
                line.append(list(range(len(co), len(co) + len(pts))))
                pts, up = warp.put(pts, h, mid) if warp else (pts, [h] * len(pts))
                co += [(q.x, q.y, z) for q, z in zip(pts, up)]
            ids.append(line)
        for a, b in zip(ids, ids[1:]):
            for ra, rb in zip(a, b):
                for i in range(len(ra)):
                    j = (i + 1) % len(ra)
                    faces.append((rb[i], rb[j], ra[j], ra[i]))
                    deep.append(0)
        num += len(rings)
        if holes:
            tris = cap(rings)
            top, low = [i for r in ids[0] for i in r], [i for r in ids[-1] for i in r]
            faces += [tuple(top[i] for i in t) for t in tris] + [tuple(low[i] for i in reversed(t)) for t in tris]
            deep += [0] * len(tris) + [int(open_floor)] * len(tris)
        else:
            faces += [tuple(ids[0][0]), tuple(reversed(ids[-1][0]))]
            deep += [0, int(open_floor)]
    me = bpy.data.meshes.new(name)
    me.from_pydata(co, [], faces)
    me["mk_closed"] = int(not me.validate(verbose=False) and _shut(me))
    for key, vals in ((ST.PART, [0] * len(faces)), (ST.DEEP, deep)):
        a = me.attributes.new(key, 'INT', 'FACE')
        a.data.foreach_set("value", np.array(vals, np.int32))
    me.polygons.foreach_set("use_smooth", np.ones(len(faces), bool))
    me.update()
    if hasattr(me, "set_sharp_from_angle"):
        me.set_sharp_from_angle(angle=0.56)
    return me


def _steps(ring, step):
    n = len(ring)
    return [max(1, math.ceil(max(abs(ring[i].x - ring[i - 1].x) / step[0], abs(ring[i].y - ring[i - 1].y) / step[1]) - 1e-6)) for i in range(n)]


def _split(ring, cuts):
    out = []
    for i, p in enumerate(ring):
        out += [ring[i - 1].lerp(p, k / cuts[i]) for k in range(1, cuts[i] + 1)]
    return out


def sheet(rings, step, room=0.0):
    """Triangles over an outline with holes, with points of a grid inside so that it can bend: (points added, triangles)."""
    pts = [q for r in rings for q in r]
    lo = Vector((min(q.x for q in rings[0]), min(q.y for q in rings[0])))
    hi = Vector((max(q.x for q in rings[0]), max(q.y for q in rings[0])))
    nx, ny = max(1, math.ceil((hi.x - lo.x) / step[0])), max(1, math.ceil((hi.y - lo.y) / step[1]))
    gx, gy = np.meshgrid(np.linspace(lo.x, hi.x, nx + 1)[1:-1], np.linspace(lo.y, hi.y, ny + 1)[1:-1])
    g = np.stack([gx.ravel(), gy.ravel()], 1)
    if len(g):
        on = _within(rings[0], g)
        for h in rings[1:]:
            on &= ~_within(h, g)
        g = g[on]
    if len(g):                                          # not too close to the border
        sx, sy = (hi.x - lo.x) / nx, (hi.y - lo.y) / ny
        ok = np.ones(len(g), bool)
        for r in rings:
            b = np.array([(q.x, q.y) for q in r])
            a = np.roll(b, 1, axis=0)
            scale = np.array([max(sx * 0.4, room * 1.6), max(sy * 0.4, room * 1.6)])
            a, b, q = a / scale, b / scale, g / scale
            d = b - a
            for lo_ in range(0, len(q), 2000):
                w = q[lo_:lo_ + 2000, None] - a[None]
                t = np.clip((w * d).sum(2) / np.maximum((d * d).sum(1), 1e-20), 0, 1)
                ok[lo_:lo_ + 2000] &= (((w - t[..., None] * d) ** 2).sum(2) > 1).all(1)
        g = g[ok]
    more = [Vector(q) for q in g.tolist()]
    span = max(q.length for q in pts) or 1.0
    es, k = [], 0
    for r in rings:
        es += [(k + i, k + (i + 1) % len(r)) for i in range(len(r))]
        k += len(r)
    co, _e, tris, src, _x, _f = delaunay_2d_cdt([q / span for q in pts + more], es, [], 0, 1e-9)
    mid = np.array([[sum(co[i][c] for i in t) / 3 * span for c in (0, 1)] for t in tris]).reshape(-1, 2)
    on = _within(rings[0], mid)
    for h in rings[1:]:
        on &= ~_within(h, mid)
    every, out = pts + more, []
    c3 = np.array([(c.x, c.y) for c in co])[np.array(tris)] if tris else np.zeros((0, 3, 2))
    e1, e2, e3 = c3[:, 1] - c3[:, 0], c3[:, 2] - c3[:, 0], c3[:, 2] - c3[:, 1]
    flat = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) < 1e-4 * np.maximum(np.maximum((e1 ** 2).sum(1), (e2 ** 2).sum(1)), (e3 ** 2).sum(1))
    on &= ~flat                                         # a sliver beside a straight side is rounding noise: bent, it would cut across
    for t, keep in zip(tris, on):
        if keep:
            a, b, c = (src[i][0] if src[i] else 0 for i in t)
            if len({a, b, c}) == 3:
                out.append((a, b, c) if _bend(every[a], every[b], every[c]) > 0 else (c, b, a))
    return more, out


def build_bent(name, pieces, rows, ground, open_floor=False, push=None, window=None, warp=None):
    """build_mesh over a ground: the outlines are divided so that they can follow the surface, and the whole is laid on it."""
    import bmesh
    flat, high, faces, deep, num = [], [], [], [], 0
    room = max(abs(g) for _h, g in rows)
    for outer, holes in pieces:
        rings = [outer, *holes]
        cuts, mid = [_steps(r, ground.step) for r in rings], middle(outer)
        ids = []
        for h, g in rows:
            line = []
            for k, r in enumerate(rings):
                move = push.get(num + k) if push else None
                pts = grown(r, g, window)
                pts = _split([q + move[i] for i, q in enumerate(pts)] if move else pts, cuts[k])
                line.append(list(range(len(flat), len(flat) + len(pts))))
                pts, up = warp.put(pts, h, mid) if warp else (pts, [h] * len(pts))
                flat += pts
                high += up
            ids.append(line)
        for a, b in zip(ids, ids[1:]):
            for ra, rb in zip(a, b):
                for i in range(len(ra)):
                    j = (i + 1) % len(ra)
                    faces.append((rb[i], rb[j], ra[j], ra[i]))
                    deep.append(0)
        num += len(rings)
        more, tris = sheet([_split(r, c) for r, c in zip(rings, cuts)], ground.step, room)
        for row, h, up in ((ids[0], rows[0][0], True), (ids[-1], rows[-1][0], False)):
            names = [i for r in row for i in r] + list(range(len(flat), len(flat) + len(more)))
            pts, hs = warp.put(more, h, mid) if warp else (more, [h] * len(more))
            flat += pts
            high += hs
            faces += [tuple(names[i] for i in (t if up else reversed(t))) for t in tris]
            deep += [0 if up else int(open_floor)] * len(tris)
    co, no = ground.many(np.array([(q.x, q.y) for q in flat], float))
    co = co + no * np.array(high)[:, None]
    me = bpy.data.meshes.new(name)
    me.from_pydata(co.tolist(), [], faces)
    for key, vals in ((ST.PART, [0] * len(faces)), (ST.DEEP, deep)):
        a = me.attributes.new(key, 'INT', 'FACE')
        a.data.foreach_set("value", np.array(vals, np.int32))
    if window:                                          # both ends of the turn meet: one ring, no wall between them
        bm = bmesh.new()
        bm.from_mesh(me)
        ends = [bm.verts[i] for i, q in enumerate(flat) if on_seam(q, window)] if not bm.verts.ensure_lookup_table() else []
        wall = {v for v in ends}
        gone = [f for f in bm.faces if all(v in wall for v in f.verts)]
        bmesh.ops.delete(bm, geom=gone, context='FACES_ONLY')
        bmesh.ops.remove_doubles(bm, verts=[v for v in ends if v.is_valid], dist=(window[1] - window[0]) * 1e-5)
        bmesh.ops.delete(bm, geom=[e for e in bm.edges if not e.link_faces], context='EDGES')
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
        bm.to_mesh(me)
        bm.free()
    me["mk_closed"] = int(_shut(me))
    me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
    me.update()
    if hasattr(me, "set_sharp_from_angle"):
        me.set_sharp_from_angle(angle=0.56)
    return me


def _shut(me):
    e = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("edge_index", e)
    return bool(len(e)) and bool((np.bincount(e, minlength=len(me.edges)) == 2).all())


def cap(rings):
    """Triangles over an outline with holes, by the points' running number."""
    pts = [q for r in rings for q in r]
    span = max(q.length for q in pts) or 1.0
    es, k = [], 0
    for r in rings:
        es += [(k + i, k + (i + 1) % len(r)) for i in range(len(r))]
        k += len(r)
    co, _e, tris, src, _x, _f = delaunay_2d_cdt([q / span for q in pts], es, [], 0, 1e-9)
    mid = np.array([[sum(co[i][c] for i in t) / 3 * span for c in (0, 1)] for t in tris]).reshape(-1, 2)
    on = _within(rings[0], mid)
    for h in rings[1:]:
        on &= ~_within(h, mid)
    out = []
    for t, keep in zip(tris, on):
        if keep:
            a, b, c = (src[i][0] if src[i] else 0 for i in t)
            if len({a, b, c}) == 3:
                out.append((a, b, c) if _bend(pts[a], pts[b], pts[c]) > 0 else (c, b, a))
    return out


def free_border(face):
    """The border of a face that ends in the open air, as 2D segments: [(a, b)]. The foot of a wall is not free."""
    part = face.part
    if face.curved and face.ground.kind == 'PATCH':
        return []                                       # its edge is not one of the part
    out, step = [], part.size * 1e-3
    way = 1 if _area(face.rings[0]) > 0 else -1
    for r in face.rings:
        for i in range(len(r)):
            a, b = r[i - 1], r[i]
            if face.curved and face.ground.wrap and abs(a.x - b.x) < 1e-9:
                continue                                # where the surface was rolled out it goes on
            d = (b - a).normalized() * way
            m = (a + b) / 2 + Vector((d.y, -d.x)) * step
            if not part.closed or not part.inside(face.world(m) - face.normal_at(m) * step * (3 if face.curved else 1)):
                out.append((a, b))
    return out


def overrun(pieces, free, far, tol):
    """Sides of the drawing that lie on a free border of the part: carried past it, or a thin skin would stay there.
    {outline number: [move of every point]}"""
    push, num = {}, 0
    if not free:
        return push
    a = np.array([(p.x, p.y) for p, _q in free])
    d = np.array([(q.x, q.y) for _p, q in free]) - a
    ln = np.maximum(np.linalg.norm(d, axis=1), 1e-12)
    d /= ln[:, None]

    def on_border(p, q):                                # both ends and the middle: an arc may run along many short edges
        if (q - p).length < tol * 3:
            return False
        for x in (p, q, (p + q) / 2):
            v = np.array((x.x, x.y)) - a
            along = (v * d).sum(1)
            if not ((np.abs(d[:, 0] * v[:, 1] - d[:, 1] * v[:, 0]) < tol) & (along > -tol) & (along < ln + tol)).any():
                return False
        return True
    for outer, holes in pieces:
        for r in (outer, *holes):
            k = len(r)
            outs = []
            for i in range(k):
                e = (r[(i + 1) % k] - r[i]).normalized()
                outs.append(Vector((e.y, -e.x)) if on_border(r[i], r[(i + 1) % k]) else None)
            if any(x is not None for x in outs):
                move = []
                for i in range(k):
                    u, v = outs[i - 1], outs[i]
                    if u is not None and v is not None:
                        m = (u + v).normalized() if (u + v).length > 1e-6 else u
                        move.append(m * (far / max(m.dot(u), 0.35)))
                    else:
                        one = u if u is not None else v
                        move.append(one * far if one is not None else Vector((0, 0)))
                push[num] = move
            num += 1
    return push


# ---------------------------------------------------------------- a drawing and its cut
def new_drawing(cell):
    return {"shapes": [], "sym": [False, False], "spin": 1, "foot": 0.0, "taper": 0.0, "twist": 0.0, "tilt": 0.0, "lean": 0.0, "corners": {}, "every": ['SHARP', cell / 2], "depth": 0.0, "mode": 'RECESS',
            "edge": 'ROUND', "lip": 0.2, "join": True}


def pack(draw, grid, face_key, free, size):
    g = draw["axes"]
    two = lambda q: [round(q.x, 7), round(q.y, 7)]          # noqa: E731
    return json.dumps({
        **{k: draw.get(k, 0.0) for k in ("foot", "taper", "twist", "tilt", "lean")}, "spin": draw.get("spin", 1), "rimtol": draw.get("rimtol", 0.0), "wall": draw.get("wall", 0.0), **{k: draw[k] for k in ("sym", "corners", "every", "depth", "mode", "edge", "lip", "join")}, "version": 1,
        "shapes": [{"p": [two(q) for q in s["p"]], "hole": bool(s.get("hole")), "round": bool(s.get("round"))} for s in draw["shapes"]],
        "axes": {"mid": two(g["mid"]), "x": two(g["x"]), "y": two(g["y"]), "cell": g["cell"], "wrap": g.get("wrap", 0.0)},
        "bend": draw.get("bend"), "grid": grid, "plane": list(face_key), "size": size, "rim": [two(q) for q in draw.get("rim", ())],
        "free": [[two(a), two(b)] for a, b in free]})


def unpack(ob):
    try:
        d = json.loads(ob.get(KEY, ""))
    except (TypeError, ValueError):
        return None
    for s in d["shapes"]:
        s["p"] = [Vector(q) for q in s["p"]]
    for k in ("mid", "x", "y"):
        d["axes"][k] = Vector(d["axes"][k])
    d["rim"] = [Vector(q) for q in d.get("rim", ())]
    d["free"] = [(Vector(a), Vector(b)) for a, b in d["free"]]
    return d


def ring_at(rows, h):
    """A ring around the walls close to the face of the part. Where edges of the part run into a wall the cut leaves extra
    points on it: they stay in that thin strip and the wall above shades smooth."""
    for i, (a, b) in enumerate(zip(rows, rows[1:])):
        if a[0] > h > b[0]:
            if min(a[0] - h, h - b[0]) < abs(h) * 0.2 or a[0] - b[0] < abs(h) * 2:
                return rows
            t = (a[0] - h) / (a[0] - b[0])
            return [*rows[:i + 1], (h, a[1] + (b[1] - a[1]) * t), *rows[i + 1:]]
    return rows


def solid(draw, free, size, closed):
    """_solid, and again with the outlines a hair thinner when their copies only just touch (that leaves a cutter open)."""
    got = None
    for slack in (0.0, 1e-5, 1e-4, 1e-3):
        new = _solid(draw, free, size, closed, slack * draw["axes"]["cell"])
        if new[0] is None or new[0].get("mk_closed"):
            if got is not None:
                bpy.data.meshes.remove(got[0])
            return new
        if got is None:
            got = new
        else:
            bpy.data.meshes.remove(new[0])
    return got


def _solid(draw, free, size, closed, slack=0.0):
    """(mesh, depth of its lowest point) of a drawing, in its own frame; (None, why) when it has no area."""
    pieces, ground = outlines(draw), draw.get("ground")
    window = region(draw)[1] if ground is not None else None
    if slack:
        pieces = [(grown(o, -slack, window), [grown(h, -slack, window) for h in hs]) for o, hs in pieces]
    if not pieces:
        return None, "nothing to cut: draw something blue"
    d, cell, mode = max(draw["depth"], size * 1e-5), draw["axes"]["cell"], draw["mode"]
    if ground is not None:
        limit = ground.deepest() * 0.95
        if mode != 'RELIEF' or getattr(ground, "way", 1) < 0:
            d = min(d, limit)
        def build(name, pcs, rows, sheet_=False, push=None):
            return build_bent(name, pcs, warp.rows(rows), ground, sheet_, push, window, warp)
    else:
        def build(name, pcs, rows, sheet_=False, push=None):
            return build_mesh(name, pcs, warp.rows(rows), sheet_, push, warp)
    far = d if mode == 'RELIEF' or not draw["join"] else -d
    if mode == 'THROUGH':
        far = -(draw.get("wall", 0.0) or d)
    warp = Warp(draw, far, window)
    e = 0.0 if draw["edge"] == 'SHARP' else min(draw["lip"] * 0.2 * cell, d * 0.45)
    ring = min(d * 0.03, cell * 0.03)
    if not draw["join"]:
        rows = ST.solid_profile(0.0, d, 'FLAT', cell, max(e, size * 1e-5), 4) if e else [(d, 0.0), (0.0, 0.0)]
        return build("Grid Part", pieces, rows), 0.0
    if mode == 'RELIEF':
        low = -size * 0.004
        rows = ST.solid_profile(low, d, 'FLAT', cell, e, 4) if e else [(d, 0.0), (low, 0.0)]
        foot = foot_room(pieces, min(draw.get("foot", 0.0), d * 0.8)) if draw.get("foot", 0.0) > size * 1e-5 else 0.0
        rows = foot_rows(rows, foot) if foot > size * 1e-5 else ring_at(rows, ring)
        return build("Grid Cut", pieces, rows), size * 0.01
    top, sheet = size * 0.01 + e, mode == 'THROUGH' and not closed
    bottom = -size * 1.05 if mode == 'THROUGH' and closed else None
    if bottom and ground is not None:                   # round a hollow part: just through its wall
        wall = draw.get("wall", 0.0) or d
        bottom = -min(wall + min(wall * 0.5, size * 0.02), limit)
    rows = ST.cut_profile(d, e, draw["edge"], top, 0.0 if mode == 'THROUGH' else min(e, d * 0.2), 4, 0.0, bottom)
    rows = ring_at(rows, -e - ring)
    push = overrun(pieces, free, size * 0.02, max(size * 2e-5, draw.get("rimtol", 0.0)))
    return build("Grid Cut", pieces, rows, sheet, push), (-bottom if bottom else d)


def make(context, target, cutter, draw, frame, free, size, grid, plane):
    """Make or remake the cut of a drawing. (object, message)."""
    closed = HS._is_closed(target)
    if draw.get("bend"):
        draw = {**draw, "ground": FB.ground_of(draw["bend"], target, frame if frame is not None else cutter.matrix_world.copy(), size)}
    me, low = solid(draw, free, size, closed)
    if me is None:
        return None, low
    for mat in target.data.materials:
        if mat is not None:
            me.materials.append(mat)
            break
    if cutter is not None and bool(cutter.get(HS.CUTTER_TAG)) != draw["join"]:
        drop(target, cutter)
        cutter = None
    if cutter is None:
        cutter = bpy.data.objects.new("Grid Cut" if draw["join"] else "Grid Part", me)
        for col in (target.users_collection or [context.scene.collection])[:1]:
            col.objects.link(cutter)
        if draw["join"]:
            HS._style_cutter(cutter, target)
            cutter.matrix_parent_inverse = target.matrix_world.inverted_safe()
            cutter.matrix_basis = frame
            cutter.hide_set(True)
        else:
            cutter.matrix_world = frame
    else:
        old, cutter.data = cutter.data, me
        if old.users == 0:
            bpy.data.meshes.remove(old)
    cutter[KEY] = pack(draw, grid, plane, free, size)
    if draw["join"]:
        me["mk_low"] = low / max(min(abs(x) for x in target.matrix_world.to_scale()), 1e-9)
        if cutter.get("modpro_tone", 'PART') != 'PART':
            from .autodetail import paint_cutter
            paint_cutter(target, cutter, cutter["modpro_tone"])
        ST.set_modifier(target, cutter, 'UNION' if draw["mode"] == 'RELIEF' else 'DIFFERENCE', 1, 0)
    return cutter, ""


def drop(target, cutter):
    if cutter.get(HS.CUTTER_TAG) is not None:
        for m, c, _o in list(HS.cut_mods(target)):
            if c is cutter:
                g = m.node_group
                target.modifiers.remove(m)
                if g is not None and g.users == 0:
                    bpy.data.node_groups.remove(g)
        ST.tidy_normals(target)
    me = cutter.data
    bpy.data.objects.remove(cutter)
    if me.users == 0:
        bpy.data.meshes.remove(me)


def remake(target, cutter, **values):
    """A value of the History step changed."""
    d = unpack(cutter)
    if d is None:
        return False
    d.update(values)
    return make(bpy.context, target, cutter, d, None, d["free"], d["size"], d["grid"], d["plane"])[0] is not None


# ---------------------------------------------------------------- the tool
class Session:
    """AIM: the grid follows the face. DRAW: there is a flat drawing. PULL: the button is down on the drawing. HOT: it is cut and
    can still be changed. handle() takes an event and answers RUN, PASS, DONE or CANCEL."""

    def __init__(self, context, target, region=None, rv3d=None, edit=None):
        self.target, self.region, self.rv3d = target, region, rv3d
        self.state, self.tool = 'AIM', _last["tool"]
        self.red = False                        # what is drawn next: a hole
        self.sides = _last.get("sides", 3)
        self.belt = False                       # on a turned surface: what is drawn goes round it
        self.copies = _last.get("copies", 8)    # how often a drawing comes round on the round grid
        self.done = []                          # cuts finished in this run
        self.draw = self.cutter = None
        self.memory = {}                        # plane -> grid
        self.part = Part(context, target)
        self.bare = bare_part(context, target, self.part)
        self.face = self.grid = self.free = None
        self.mouse = Vector((0, 0))
        self.at = None                          # the mouse on the plane
        self.press = self.start = None
        self.poly = None                        # corners clicked so far
        self.typed, self.note = "", ""
        self.pieces, self.wall, self.raw = [], 0.0, 0.0
        self.help = True
        self.size = self.part.size
        for c in target.children:
            d = unpack(c) if c.get(KEY) else None
            if d and d.get("rim"):
                b = d.get("bend")
                if b and b["kind"] == 'PATCH':
                    continue
                self.memory[tuple(d["plane"])] = (d["grid"], c.matrix_world.copy(), d["rim"],
                                                  FB.Turn(b["o"], b["a"], b["u"], b["prof"], b["ref"], b["way"], b["span"]) if b else None)
        if edit is not None:
            self._reopen(context, edit)

    # ---- view
    def ray(self, x, y):
        co = Vector((x, y))
        return (view3d_utils.region_2d_to_origin_3d(self.region, self.rv3d, co),
                view3d_utils.region_2d_to_vector_3d(self.region, self.rv3d, co).normalized())

    def to2d(self, w):
        return view3d_utils.location_3d_to_region_2d(self.region, self.rv3d, w)

    def world(self, q, h=0.0):
        return self.face.world(q, h)

    def faces_us(self, pts, nor):
        """Which of these world points lie on the side of the part that is seen."""
        o, d = self.ray(*self.mouse)
        v = pts - np.array(o) if self.rv3d is not None and self.rv3d.is_perspective else np.array([d[:]])
        return (v * nor).sum(1) < 0

    def plane_point(self, x, y):
        o, d = self.ray(x, y)
        if self.face.curved:
            hit = self.part.ray(o, d)
            if hit is None or hit[1].dot(self.face.normal_at(self.face.flat(hit[0]))) < 0.2:
                return None
            near = self.start if self.start is not None else self.at
            return self.face.flat(hit[0], near.x if near is not None else None)
        m = self.face.frame.inverted()
        a, b = m @ o, m.to_3x3() @ d
        if abs(b.z) < 1e-9 or -a.z / b.z < 0:
            return None
        q = a + b * (-a.z / b.z)
        return Vector((q.x, q.y))

    def pixel(self):
        """World length of a pixel at the mouse."""
        q = self.at or Vector((0, 0))
        a, b = self.to2d(self.world(q)), self.to2d(self.world(q + Vector((self.size * 0.01, 0))))
        c = self.to2d(self.world(q + Vector((0, self.size * 0.01))))
        if a is None or b is None or c is None:
            return self.size / 800
        return self.size * 0.01 / max((b - a).length, (c - a).length, 1e-6)

    # ---- aiming
    def aim(self, x, y):
        """AIM: the face under the mouse. Just beside the face the grid stays, so that a drag can begin there."""
        o, d = self.ray(x, y)
        hit = self.part.ray(o, d)
        if hit is None:
            if self.face is not None:
                self.at = self.plane_point(x, y)
                if self.at is None or any(not -1.5 < c < n + 1.5 for c, n in zip(self.grid.to(self.at), (self.grid.nx, self.grid.ny))):
                    self.face = self.grid = None
            return
        bare = self.on_bare(hit)
        if self.face is not None and self.face.curved and (self.face.part is self.part or bare) and \
                self.face.has(bare if self.face.part is not self.part else hit):
            self.at = self.plane_point(x, y)
            return
        if self.face is None or self.face.curved or (Vector(hit[1]) - self.face.normal).length > 1e-3 or \
                abs((hit[0] - self.face.frame.translation).dot(self.face.normal)) > self.size * 2e-4 or not self._on_face(hit[0]):
            self.face, self.free = None, None
            if bare is not None and self.bare is not self.part and Face(self.bare, bare).tiny:      # a curved wall with cuts in it
                self.face = FB.bend_at(self.bare, bare, self.target, self.size)
            if self.face is None:
                self.face = Face(self.part, hit)
                if self.face.tiny:
                    self.face = FB.bend_at(self.part, hit, self.target, self.size) or self.face
            got = self.memory.get(self.face.key())
            if got is not None and self.face.curved:
                if got[3] is not None:
                    self.face = FB.Bend(self.face.part, got[3], got[1], self.face.faces)
            elif got is not None:
                q = got[1].inverted() @ hit[0]
                if _within(got[2], np.array([(q.x, q.y)]))[0]:
                    self.face.adopt(got[1], got[2])
                else:
                    got = None
            self._grid(got[0] if got else None)
        self.at = self.plane_point(x, y)

    def on_bare(self, hit):
        """The same place on the part without its cuts; None on a floor or wall a cut made."""
        if self.bare is self.part:
            return hit
        p, n, t, d = self.bare.bvh.find_nearest(hit[0])
        if p is None or d > self.size * 2e-4:
            return None
        k = int(self.bare.poly[t])
        n = Vector(self.bare.nor[k])
        return (p, n, k) if n.dot(hit[1]) > 0.995 else None

    def _on_face(self, p):
        q = self.face.frame.inverted() @ p
        odd = False
        for r in self.face.rings:
            odd ^= bool(_within(r, np.array([(q.x, q.y)]))[0])
        return odd

    def _grid(self, got=None, **kw):
        g = {"mode": _last["mode"], "count": _last["count"], "size": _last["size"], "turn": 0.0, **(got or {}), **kw}
        if self.face.tiny:                      # a curved face: a flat grid of its own size
            g["mode"] = 'FIXED'
            g["size"] = g["size"] or nice(self.size / 40)
        if g["mode"] == 'ROUND':
            self.grid = Round(self.face, g["count"], g["turn"], g.get("center"), g.get("copies", self.copies), self.at)
            self.copies = self.grid.copies
        else:
            self.grid = Grid(self.face, g["mode"], g["count"], g["size"], g["turn"], g.get("origin"))
        if not self.face.tiny:
            _last.update(mode=self.grid.mode, count=self.grid.count, size=self.grid.size)
        self.memory[self.face.key()] = (self.grid.data(), self.face.frame, self.face.base, self.face.ground if self.face.curved else None)

    def _locked(self):
        if self.state == 'DRAW' or self.poly:
            self.note = "finish or clear the drawing first"
            return True
        return False

    def wheel(self, up, ev):
        if self.face is None:
            return 'RUN'
        if ev.ctrl:
            return self._corner_size(1.25 if up else 0.8)
        if self.grid.mode == 'ROUND':
            if ev.shift:
                if not self._locked():
                    self._round(turn=self.grid.turn + math.pi / self.grid.nx * (1 if up else -1))
            else:
                k = self.copies if self.copies > 2 else 4
                self._round(count=min(max(self.grid.count + (k if up else -k), k), 240))
            return 'RUN'
        if ev.shift:
            if not self._locked():
                size = self.grid.size if self.grid.mode == 'FIXED' else min(self.grid.cell)
                self._grid(turn=self.grid.turn + math.radians(15 if up else -15), mode='FIXED', size=size)
            return 'RUN'
        if self.grid.mode == 'FIT':
            n = self.grid.count
            k = 1 if n < 16 or n == 16 and not up else 2 if n < 32 or n == 32 and not up else 4
            self._grid(count=min(max(n + (k if up else -k), 1), 64), turn=self.grid.turn)
        else:
            self._grid(mode='FIXED', size=nice(self.grid.size * (0.5 if up else 2.0)), turn=self.grid.turn)
        self._axes()
        return 'RUN'

    def _round(self, **kw):
        g = self.grid.data() if self.grid.mode == 'ROUND' else {"count": 24, "turn": 0.0}
        self._grid({"center": g.get("center"), "count": g["count"], "turn": g["turn"]}, mode='ROUND', size=0.0, copies=self.copies, **kw)
        self._axes()

    def round(self, context):
        """R: a round grid, and what is drawn comes round; again: back."""
        if self.face is None:
            return
        if self.face.tiny or self.face.curved and not self.face.ground.wrap:
            self.note = "this surface does not go all the way round"
            return
        if self.face.curved and self.draw is None:
            self.belt = not self.belt
            self.copies = max(self.copies, 2)
            return self._even()
        if self.draw is not None:                       # the drawing keeps its grid: only its copies come and go
            self.draw["spin"] = 1 if self.draw.get("spin", 1) > 1 else max(self.copies, 2)
            return self.refresh(context)
        if self.grid.mode == 'ROUND':
            return self._grid(mode='FIT', count=8, turn=0.0)
        if self.copies < 2:
            self.copies = 8
        self.around(context, self.copies)

    def _even(self):
        """A whole number of cells for every copy around the part."""
        if self.belt and self.grid.mode == 'FIT' and (self.grid.nx % self.copies or self.grid.nx < self.copies * 2):
            k = self.copies * max(2, round(self.grid.nx / self.copies))      # one cell each would close to a ring
            self.grid.nx, self.grid.cell = k, Vector((self.face.ground.wrap / k, self.grid.cell.y))

    def around(self, context, n):
        """The number of copies around the middle; the slices stay a multiple of it."""
        n = min(max(n, 1), 120)
        self.copies = _last["copies"] = n
        if self.draw is not None:
            self.draw["spin"] = n
            self.refresh(context)
        elif self.face.curved:
            self._grid(self.grid.data())
            self._even()
        else:
            old = self.grid.count if self.grid.mode == 'ROUND' else 24
            self._round(count=n * max(2, round(old / n)) if n > 2 else max(old // 4 * 4, 8))

    def follow_edge(self):
        """F: the grid runs along the border edge nearest to the mouse, whole cells on it; again: back to automatic."""
        if self.face is None or self.at is None or self._locked():
            return
        best = None
        for r in self.face.rings:
            for i in range(len(r)):
                a, b = r[i - 1], r[i]
                d = b - a
                if d.length < 1e-9:
                    continue
                t = min(max((self.at - a).dot(d) / d.length_squared, 0), 1)
                far = (a + d * t - self.at).length
                if best is None or far < best[0]:
                    best = (far, a, b)
        _f, a, b = best
        turn = math.atan2((b - a).y, (b - a).x)
        turn = (turn + math.pi / 4) % (math.pi / 2) - math.pi / 4
        if abs(turn - self.grid.turn) < 1e-4 and abs(turn) > 1e-4:
            self._grid(turn=0.0, mode='FIT')
            return
        ln = (b - a).length
        cell = min(self.grid.cell)
        o = min((a, b), key=lambda q: (q - self.at).length)
        self._grid(mode='FIXED', turn=turn, size=ln / max(1, round(ln / cell)), origin=o)

    def toggle_fit(self):
        if self.face is None or self._locked():
            return
        fit = self.grid.mode != 'FIT'
        self._grid(mode='FIT' if fit else 'FIXED', turn=self.grid.turn, size=0.0 if fit else nice(min(self.grid.cell)))

    # ---- the drawing
    def _axes(self):
        """The drawing keeps the middle and the axes of the grid it was begun on (symmetry), the newest cell size for snapping."""
        if self.draw is not None and "axes" not in self.draw:
            g = self.grid
            self.draw["axes"] = {"mid": g.mid.copy(), "x": g.x.copy(), "y": g.y.copy(), "cell": min(g.cell), "wrap": 0.0}
            if self.face.curved:
                self.draw["bend"] = self.face.ground.data()
                wrap = self.draw["axes"]["wrap"] = self.face.ground.wrap
                if wrap and self.start is not None:     # around a part every line is as good as the next: symmetry about the nearest
                    self.draw["axes"]["mid"].x = self.grid.snap(self.start, 1).x

    def _begin(self, context):
        """A new drawing (the one that is cut already is finished)."""
        if self.draw is None:
            self.draw = new_drawing(min(self.grid.cell))
            self.draw["spin"] = self.copies if self.grid.mode == 'ROUND' or self.belt else 1
            self._axes()
            self.state = 'DRAW'

    def settle(self, context):
        """The cut is finished: the grid is free again."""
        if self.cutter is not None:
            self.done.append(self.cutter)
        self.draw = self.cutter = None
        self.pieces, self.state, self.red, self.raw = [], 'AIM', False, 0.0
        self.part = Part(context, self.target)
        self.bare = bare_part(context, self.target, self.part)
        key, self.face = self.face.key(), None
        return key

    def add(self, context, pts, smooth=False):
        if len(pts) < 3 or abs(_area(pts)) < (min(self.grid.cell) * 0.02) ** 2:
            return
        if _area(pts) < 0:
            pts = pts[::-1]
        self._begin(context)
        self.draw["shapes"].append({"p": [q.copy() for q in pts], "hole": self.red, "round": smooth})
        self.refresh(context)

    def refresh(self, context):
        """The drawing changed: its outlines, and the cut when there is one."""
        self.pieces = outlines(self.draw) if self.draw else []
        if self.state == 'HOT':
            self.cut(context)

    def hit_drawing(self, q):
        if q is None:
            return False
        wrap = self.draw["axes"].get("wrap", 0.0) if self.draw and "axes" in self.draw else 0.0
        if wrap and self.pieces:
            x0 = min(p.x for o, _h in self.pieces for p in o)
            q = Vector((x0 + (q.x - x0) % wrap, q.y))
        p = np.array([(q.x, q.y)])
        return any(_within(o, p)[0] and not any(_within(h, p)[0] for h in hs) for o, hs in self.pieces)

    def corner_at(self, reach=14):
        """The corner of the drawing under the mouse (plane position), before it was cut flat or rounded."""
        if self.draw is None:
            return None
        g = self.draw["axes"]
        best = None
        for o, hs in region(self.draw)[0]:
            for r in (o, *hs):
                for i in corners_of(r):
                    s = self.to2d(self.world(r[i]))
                    if s is not None and (not self.face.curved or self.shown(r[i])) and (s - self.mouse).length < reach and (best is None or (s - self.mouse).length < best[0]):
                        best = ((s - self.mouse).length, r[i])
        return best[1] if best else None

    def shown(self, q):
        return bool(self.faces_us(np.array([self.world(q)[:]]), np.array([self.face.normal_at(q)[:]]))[0])

    def _sides(self, q):
        """The corner and its reflections."""
        g, out = self.draw["axes"], [q]
        for on, ax in zip(self.draw["sym"], (g["x"], g["y"])):
            if on:
                out += [p - ax * 2 * (p - g["mid"]).dot(ax) for p in out]
        n = self.draw.get("spin", 1)
        return [comes(p, g, k, n) for k in range(n) for p in out]

    def corner_style(self, context):
        """C: the corner under the mouse, or all of them: square, cut at 45°, round."""
        if self.draw is None:
            return
        d, q = self.draw, self.corner_at()
        if q is None:
            d["every"][0] = CORNERS[(CORNERS.index(d["every"][0]) + 1) % 3]
            d["corners"] = {}
        else:
            keys = [corner_key(p, d["axes"]["cell"], d["axes"].get("wrap", 0.0)) for p in self._sides(q)]
            now = d["corners"].get(keys[0], d["every"])
            for k in keys:
                d["corners"][k] = [CORNERS[(CORNERS.index(now[0]) + 1) % 3], now[1]]
        self.refresh(context)

    def set_corner(self, q, size, style='ROUND'):
        for p in self._sides(q):
            self.draw["corners"][corner_key(p, self.draw["axes"]["cell"], self.draw["axes"].get("wrap", 0.0))] = [style, size]

    def _corner_size(self, k):
        if self.draw is None:
            return 'RUN'
        d, q = self.draw, self.corner_at()
        if q is None:
            if d["every"][0] == 'SHARP' and not d["corners"]:
                d["every"][0] = 'ROUND'
            d["every"][1] *= k
            for v in d["corners"].values():
                v[1] *= k
        else:
            now = style_at(d["corners"], q, d["axes"]["cell"], d["every"], d["axes"].get("wrap", 0.0))
            self.set_corner(q, now[1] * k, 'ROUND' if now[0] == 'SHARP' else now[0])
        self.refresh(bpy.context)
        return 'RUN'

    # ---- cutting
    def cut(self, context):
        if self.free is None:
            self.free = free_border(self.face)
        d = self.draw
        if d["join"] and d["depth"] <= 0:
            return False
        disc = _round(self.face.base)                   # arcs drawn along a round border: both are polygons, a hair apart
        d["rimtol"] = disc[1] * (1 - math.cos(math.pi / min(len(self.face.base), 72))) * 1.3 if disc else 0.0
        d["rim"] = self.face.base if len(self.face.base) <= 400 else []
        c, why = make(context, self.target, self.cutter, d, self.face.frame, self.free, self.size, self.grid.data(), self.face.key())
        if c is None:
            self.note = why
            return False
        self.cutter, self.state = c, 'HOT'
        return True

    def try_cut(self, context):
        """Cut, and go back to the flat drawing when it breaks the part."""
        if not self.cut(context):
            return False
        if self.draw["join"]:
            ok, _why = HS.cut_result_ok(self.target)
            if not ok:
                drop(self.target, self.cutter)
                self.cutter, self.state = None, 'DRAW'
                self.note = "this depth breaks the part: try another one"
                return False
        return True

    def set_depth(self, v):
        """v: out of the part is positive, into it negative. Past the back it is a hole."""
        d = self.draw
        self.raw = v
        if v > 0:
            d["mode"], d["depth"] = 'RELIEF', v
        else:
            d["depth"] = -v
            d["mode"] = 'THROUGH' if self.wall > 0 and -v >= self.wall * 0.999 else 'RECESS'

    def measure(self):
        """The thickness of the part under the drawing."""
        self.wall = 0.0
        if self.part.closed and self.pieces:
            pts = []
            for o, _h in self.pieces:
                mid = sum(o, Vector((0, 0))) / len(o)
                pts += [mid, *(mid.lerp(q, 0.9) for q in o[:: max(1, len(o) // 6)])]
            xy = np.array([(q.x, q.y) for q in pts])
            on = np.zeros(len(pts), bool)
            for r in self.face.rings:                   # beside the face (a round rim) it says nothing about the thickness here
                on ^= _within(r, xy)
            if self.face.curved:
                on[:] = True
                deep = self.size * 4e-3                 # begin safely under the facets
                got = [self.part.wall(self.world(q, -deep), self.face.normal_at(q)) + deep for q in pts]
                r = self.face.ground.deepest()
                self.wall = max((w for w in got if w < r * 0.9), default=0.0)        # a solid one: there is no other side to reach
                self.draw["wall"] = self.wall
                return
            self.wall = max((self.part.wall(self.world(q), self.face.normal) for q, k in zip(pts, on) if k), default=0.0)
            self.draw["wall"] = self.wall

    def pull_to(self, x, y, ev):
        """The depth for a mouse position: along the normal as it runs on screen."""
        n, p = self.face.normal_at(self.press[1]), self.world(self.press[1])
        a, b = self.to2d(p), self.to2d(p + n * self.size * 0.1)
        v = Vector((x, y)) - self.press[0]
        px = self.pixel()
        if a is not None and b is not None and (b - a).length > 0.26 * self.size * 0.1 / px:
            s = b - a
            move = v.dot(s) / s.length_squared * self.size * 0.1
        else:                                   # looking straight at the face: down is in
            move = v.y * px
        if ev.shift:
            move *= 0.1
        h = self.press[2] + move
        if abs(move) < px * 6 and self.press[2] == 0:
            return 0.0
        step = min(self.grid.cell) / 4 if ev.ctrl else 0.0 if ev.shift else nice(px * 4)
        return round(h / step) * step if step else h

    # ---- events
    def handle(self, context, ev):
        from . import modalkeys as MK
        t, press = ev.type, ev.value == 'PRESS'
        if ev.alt or MK.is_nav(ev, bool(self.typed)):
            return 'PASS'
        x, y = ev.mouse_region_x, ev.mouse_region_y
        if t in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            return self._move(context, x, y, ev)
        if t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return self.wheel(t == 'WHEELUPMOUSE', ev) if press else 'RUN'
        if t == 'LEFTMOUSE':
            self.note = ""
            return self._down(context, x, y, ev) if press else self._up(context, x, y, ev)
        if not press:
            return 'RUN'
        self.note = ""
        if t in MK.DIGITS and not ev.ctrl:
            self.typed += MK.DIGITS[t]
        elif t in {'MINUS', 'NUMPAD_MINUS'} and self.draw is not None:
            self.typed = self.typed[1:] if self.typed.startswith("-") else "-" + self.typed
        elif t == 'BACK_SPACE' and self.typed:
            self.typed = self.typed[:-1]
        elif t in {'RIGHTMOUSE', 'BACK_SPACE'} or t == 'Z' and (ev.ctrl or ev.oskey):
            return self.back(context)
        elif t in {'RET', 'NUMPAD_ENTER', 'SPACE'}:
            return self.enter(context)
        elif t == 'ESC':
            if self.typed or self.poly or self.press:
                self.typed, self.poly, self.press = "", None, None
            elif self.state == 'DRAW':
                self.draw, self.pieces, self.state = None, [], 'AIM'
            else:
                return 'DONE' if self.done or self.cutter else 'CANCEL'
        elif t == 'TAB':
            names = [k for k, _n in TOOLS]
            if not self.poly:
                self.tool = _last["tool"] = names[(names.index(self.tool) + (-1 if ev.shift else 1)) % len(names)]
        elif t == 'X':
            self.red = not self.red
            if self.red and self.draw is None:
                self.red, self.note = False, "draw something solid first: a hole goes into it"
        elif t == 'R':
            self.round(context)
        elif t in {'UP_ARROW', 'DOWN_ARROW', 'RIGHT_ARROW', 'LEFT_ARROW'}:
            now = self.draw.get("spin", 1) if self.draw else self.copies
            if self.face is not None and (self.draw is not None and now > 1 or self.grid.mode == 'ROUND' or self.belt):
                self.around(context, now + (1 if t in {'UP_ARROW', 'RIGHT_ARROW'} else -1))
        elif t == 'P':
            self.sides = _last["sides"] = SIDES[(SIDES.index(self.sides) + (-1 if ev.shift else 1)) % len(SIDES)] if self.tool == 'POLY' else self.sides
            self.tool = _last["tool"] = 'POLY'
        elif t == 'F':
            self.follow_edge()
        elif t == 'G':
            self.toggle_fit()
        elif t == 'C':
            self.corner_style(context)
        elif t == 'S' and self.face is not None:
            self.symmetry(context)
        elif t == 'T' and self.draw is not None and self.pieces:
            self.through(context)
        elif t == 'I' and self.draw is not None and self.pieces:
            self.invert(context)
        elif t == 'N' and self.draw is not None:
            self.draw["join"] = not self.draw["join"]
            if self.draw["mode"] != 'RELIEF' and not self.draw["join"]:
                self.draw["mode"] = 'RELIEF'
            self.refresh(context)
        elif t == 'K' and self.draw is not None and self.pieces:
            from . import ownstencils
            self.note = ownstencils.from_drawing(self.draw)[1]
        elif t == 'H':
            self.help = not self.help
        return 'RUN'

    def symmetry(self, context):
        """S: off, left-right, up-down, both."""
        now = self.draw["sym"] if self.draw else getattr(self, "sym", [False, False])
        k = (now[0] + 2 * now[1] + 1) % 4
        self.sym = [bool(k & 1), bool(k & 2)]
        if self.draw:
            self.draw["sym"] = list(self.sym)
            self.refresh(context)

    def through(self, context):
        d = self.draw
        self.measure()
        if self.face.curved and self.part.closed and not self.wall:
            self.note = "solid here: there is no other side to reach"
            return
        if d["mode"] == 'THROUGH':
            d["mode"], d["depth"] = 'RECESS', min(d["depth"], self.wall * 0.5) if self.wall else d["depth"]
        else:
            d["mode"], d["depth"] = 'THROUGH', max(d["depth"], min(self.grid.cell) * 0.25, self.wall)
        self.raw = -d["depth"]
        self.try_cut(context)

    def invert(self, context):
        """I: what went in comes out, and the other way round. A flat drawing comes out."""
        d = self.draw
        v = d["depth"] if d["depth"] > 0 else min(self.grid.cell) * 0.5
        out = d["mode"] != 'RELIEF' or self.state != 'HOT'
        self.measure()
        if d["mode"] == 'THROUGH':
            v = min(self.grid.cell) * 0.5
        self.set_depth(v if out else -v)
        self.try_cut(context)

    def _snap(self, q, ev):
        if not ev.ctrl:
            return self.grid.snap(q)
        reach, best = self.pixel() * 14, None           # Ctrl: a point of the face, else free
        for r in self.face.rings:
            for i, p in enumerate(r):
                for c in (p, (p + r[i - 1]) / 2):
                    if (c - q).length < reach and (best is None or (c - q).length < best[0]):
                        best = ((c - q).length, c)
        return best[1].copy() if best else q

    def _move(self, context, x, y, ev):
        self.mouse = Vector((x, y))
        if self.press is not None:                      # pulling
            v = self.pull_to(x, y, ev)
            if v or self.press[2]:
                self.state = 'PULL'
                self.set_depth(v)
            return 'RUN'
        if self.state == 'AIM' and self.start is None and not self.poly:
            self.aim(x, y)
        elif self.face is not None:
            was, self.at = self.at, self.plane_point(x, y) or self.at
            if self.start is not None and self.grid.mode == 'ROUND' and was is not None:
                a, b, n = self.grid.to(was).x, self.grid.to(self.at).x, self.grid.nx
                self.swept += (b - a + n / 2) % n - n / 2
                self.grid.way = 1 if self.swept > n * 0.45 else -1 if self.swept < -n * 0.45 else 0
        return 'RUN'

    def _down(self, context, x, y, ev):
        self.mouse = Vector((x, y))
        if self.face is None:
            self.aim(x, y)
        if self.face is None:
            return 'RUN'
        self.at = self.plane_point(x, y)
        if self.at is None:
            return 'RUN'
        if not self.red and not self.poly and self.hit_drawing(self.at):        # the drawing itself: push or pull
            self.measure()
            self.press = (Vector((x, y)), self.at.copy(), self.raw if self.state == 'HOT' else 0.0)
            return 'RUN'
        if self.state == 'HOT' and not self.red:        # beside it: the next one begins, on the same grid
            self.settle(context)
            self.aim(x, y)
            if self.face is None:
                return 'RUN'
            self.at = self.plane_point(x, y)
        self.start, self.swept, self.grid.way = self.at.copy(), 0.0, 0
        if self.tool == 'LINES':
            q = self._snap(self.at, ev)
            if ev.shift and self.poly:                  # 45 degree steps
                q = self._straight(self.poly[-1][0], q)
            if self.poly and len(self.poly) > 2 and self._near(self.poly[0][0]):
                self.start = None
                return self._close(context)
            if not self.poly or (q - self.poly[-1][0]).length > 1e-9:
                self.poly = (self.poly or []) + [[q, 0.0]]
        elif self.tool in {'CIRCLE', 'POLY'}:
            self.start = self._snap(self.at, ev)
        return 'RUN'

    def _straight(self, a, q):
        d = self.grid.to(q) - self.grid.to(a)
        k = max((Vector((1, 0)), Vector((0, 1)), Vector((1, 1)), Vector((1, -1))), key=lambda v: abs(v.normalized().dot(d)))
        t = d.dot(k) / k.length_squared
        return self.grid.out(self.grid.to(a) + k * round(t * 2) / 2)

    def _near(self, q):
        s = self.to2d(self.world(q))
        return s is not None and (s - self.mouse).length < 12

    def live(self, ev=None):
        """The outline under the button right now: (points, label), or None."""
        if self.start is None or self.at is None:
            return None
        if self.tool == 'CELLS':
            pts, n = self.grid.block(self.start, self.at, bool(ev and ev.shift))
            return pts, n
        if self.tool == 'CIRCLE':
            r = round((self.at - self.start).length / min(self.grid.cell) * 2) / 2 * min(self.grid.cell)
            return (circle(self.start, r), r) if r > 0 else None
        if self.tool == 'POLY':
            d, cell = self.at - self.start, min(self.grid.cell)
            r = round(d.length / cell * 2) / 2 * cell
            if r <= 0:
                return None
            a = math.atan2(d.y, d.x)
            if not (ev and ev.shift):                   # it points along the grid; Shift: wherever the mouse is
                turn = self.grid.turn
                if self.grid.mode == 'ROUND' and (self.start - self.grid.mid).length > cell * 0.1:
                    q = self.start - self.grid.mid      # ... on a round grid in or out, or along the ring
                    turn = math.atan2(q.y, q.x)
                part = math.radians(30)
                a = round((a - turn) / part) * part + turn
            return polygon(self.start, self.start + Vector((math.cos(a), math.sin(a))) * r, self.sides), r
        return None

    def _up(self, context, x, y, ev):
        self.mouse = Vector((x, y))
        if self.press is not None:
            self.press = None
            if self.state == 'PULL':
                self.state = 'HOT' if self.cutter is not None else 'DRAW'
                if abs(self.raw) > 1e-9:
                    self.try_cut(context)
            return 'RUN'
        if self.start is None:
            return 'RUN'
        self.at = self.plane_point(x, y) or self.at
        if self.tool == 'LINES' and self.poly:          # the button was dragged: that corner is rounded, as far as the drag
            r = (self.at - self.start).length
            if r > min(self.grid.cell) * 0.2:
                self.poly[-1][1] = round(r / min(self.grid.cell) * 4) / 4 * min(self.grid.cell)
        else:
            got = self.live(ev)
            if got:
                self._begin(context)
                if getattr(self, "sym", None) and not self.draw["shapes"]:
                    self.draw["sym"] = list(self.sym)
                self.add(context, got[0], self.tool == 'CIRCLE')
        self.start = None
        return 'RUN'

    def _close(self, context):
        pts, self.poly = self.poly, None
        self._begin(context)
        if getattr(self, "sym", None) and not self.draw["shapes"]:
            self.draw["sym"] = list(self.sym)
        for q, r in pts:
            if r > 0:
                self.set_corner(q, r)
        self.add(context, [q for q, _r in pts])
        return 'RUN'

    def value(self):
        try:
            return float(self.typed) / (bpy.context.scene.unit_settings.scale_length or 1.0)
        except ValueError:
            return None

    def enter(self, context):
        if self.typed:
            v, self.typed = self.value(), ""
            if v is None or v == 0:
                return 'RUN'
            if self.draw is not None and self.pieces:
                out = v < 0 or self.raw > 0 and v > 0 and self.state == 'HOT'
                self.measure()
                self.set_depth(abs(v) if out else -abs(v))
                self.try_cut(context)
            elif self.face is not None and not self._locked():
                if self.grid.mode == 'ROUND':
                    self.around(context, int(round(abs(v) * (bpy.context.scene.unit_settings.scale_length or 1.0))))
                elif self.grid.mode == 'FIT':
                    self._grid(count=min(max(int(abs(v) * (bpy.context.scene.unit_settings.scale_length or 1.0)), 1), 64), turn=self.grid.turn)
                else:
                    self._grid(mode='FIXED', size=abs(v), turn=self.grid.turn)
            return 'RUN'
        if self.poly:
            return self._close(context) if len(self.poly) > 2 else 'RUN'
        if self.state == 'DRAW':
            if not self.pieces:
                return 'RUN'
            self.measure()
            self.set_depth(-(min(self.grid.cell) * 0.5))
            self.try_cut(context)
            return 'RUN'
        return 'DONE' if self.done or self.cutter else 'CANCEL'

    def back(self, context):
        """One step back."""
        if self.press is not None:
            self.press = None
            self.state = 'HOT' if self.cutter is not None else 'DRAW'
        elif self.start is not None:
            self.start = None
        elif self.poly:
            self.poly = self.poly[:-1] or None
        elif self.state == 'HOT':
            drop(self.target, self.cutter)
            self.cutter, self.state, self.raw = None, 'DRAW', 0.0
        elif self.state == 'DRAW':
            self.draw["shapes"].pop()
            self.red = False if not self.draw["shapes"] else self.red
            if not self.draw["shapes"]:
                self.draw, self.pieces, self.state = None, [], 'AIM'
            else:
                self.refresh(context)
        elif self.done:
            self._reopen(context, self.done.pop())
        else:
            self.note = "nothing to take back"
        return 'RUN'

    def _reopen(self, context, c):
        """A finished drawing is in hand again."""
        d = unpack(c)
        if d is None:
            return
        mods = [m for m, k, _o in HS.cut_mods(self.target) if k is c]
        on = [m.show_viewport for m in mods]
        for m in mods:
            m.show_viewport = False
        self.part = Part(context, self.target)          # the face as it was before this cut
        for m, v in zip(mods, on):
            m.show_viewport = v
        frame = c.matrix_world.copy()
        if d.get("bend"):
            ground = FB.ground_of(d["bend"], self.target, frame, self.size)
            ground.press = None
            self.face, self.cutter, self.draw, self.free = FB.Bend(self.part, ground, frame), c, d, None
            self._grid(d["grid"])
            self.copies = d.get("spin", 1) if d.get("spin", 1) > 1 else self.copies
            self.pieces = outlines(d)
            self.raw, self.state = d["depth"] if d["mode"] == 'RELIEF' else -d["depth"], 'HOT'
            return
        n = frame.to_3x3().col[2].normalized()
        # the face under the middle of the drawing gives the border and the grid, the frame stays the cut's own
        mid = sum((q for s in d["shapes"] for q in s["p"]), Vector((0, 0))) / max(sum(len(s["p"]) for s in d["shapes"]), 1)
        face = None
        for q in (mid, *(p.lerp(mid, 0.05) for s in d["shapes"] for p in s["p"])):
            hit = self.part.ray(frame @ Vector((q.x, q.y, self.size * 0.01)), -n)
            if hit is not None and hit[1].dot(n) > 0.999 and abs((hit[0] - frame.translation).dot(n)) < self.size * 1e-3:
                face = Face(self.part, hit)
                break
        if face is None:
            self.note = "the face of this drawing is gone"
            return
        m = frame.inverted() @ face.frame
        face.adopt(frame, d["rim"] or [(m @ Vector((q.x, q.y, 0))).xy for q in face.rings[0]])
        self.face, self.cutter, self.draw, self.free = face, c, d, None
        self._grid(d["grid"])
        self.pieces = outlines(d)
        self.raw = d["depth"] if d["mode"] == 'RELIEF' else -d["depth"]
        self.state = 'HOT'


# ---------------------------------------------------------------- on screen
BLUE, RED, GREEN, AMBER = (0.24, 0.48, 1.0), (1.0, 0.36, 0.28), (0.29, 0.87, 0.50), (1.0, 0.69, 0.13)


def scene(s, shift=False):
    """What to draw for a session, in world space: {"lines": [(points, colour, width)], "fills": [(triangles, colour)],
    "dots": [(point, colour, size)]}. Lines come as pairs of points."""
    out = {"lines": [], "fills": [], "dots": []}
    if s.face is None or s.grid is None:
        return out
    up = s.pixel() * 0.6
    w = lambda q, h=0.0: tuple(s.world(q, h + up))          # noqa: E731
    bent = s.face.curved
    if bent:
        up *= 2
        step = [x * 1.0 for x in s.face.ground.step]

        def laid(a, b, h=0.0, hide=True):
            """Straight pieces of the drawing over the curve, as pairs of points, without what lies behind the part."""
            a, b = (np.array([(q[0], q[1]) for q in x], float).reshape(-1, 2) for x in (a, b))
            if not len(a):
                return []
            k = np.maximum(1, np.ceil(np.abs(b - a) / np.array(step) - 1e-6).max(1)).astype(int)
            i = np.repeat(np.arange(len(a)), k)
            t = np.arange(len(i)) - np.repeat(np.cumsum(k) - k, k)
            p, q = (a[i] + (b - a)[i] * ((t + x) / k[i])[:, None] for x in (0, 1))
            P, Q = s.face.many(p, h + up), s.face.many(q, h + up)
            if hide:
                _c, no = s.face.ground.many((p + q) / 2, False)
                on = s.faces_us((P + Q) / 2, no @ s.face.turn3.T)
                P, Q = P[on], Q[on]
            return np.stack([P, Q], 1).reshape(-1, 3).tolist()

        def filled(rings, h=0.0):
            cut = [_split(r, _steps(r, step)) for r in rings]
            more, tris = sheet(cut, step)
            pts = [q for r in cut for q in r] + more
            if not tris:
                return []
            t, xy = np.array(tris), np.array([(q.x, q.y) for q in pts])
            P = s.face.many(xy, h + up)
            _c, no = s.face.ground.many(xy[t].mean(1), False)
            on = s.faces_us(P[t].mean(1), no @ s.face.turn3.T)
            return P[t[on]].reshape(-1, 3).tolist()
    else:
        def filled(rings, h=0.0):
            pts = [q for r in rings for q in r]
            return [w(pts[i], h) for t in cap(rings) for i in t]
    pull = s.state == 'PULL' and abs(s.raw) > 1e-12

    def loop(r, h=0.0):
        if bent:
            return laid([r[i - 1] for i in range(len(r))], r, h)
        pts = [w(q, h) for q in r]
        return [p for i in range(len(pts)) for p in (pts[i - 1], pts[i])]
    if s.state != 'HOT' or s.red:
        cell = min(s.grid.cell) / s.pixel()
        every = 1 if cell >= 7 else 2 if cell >= 3.5 else 4 if cell >= 1.7 else 8
        soft, hard = [], []
        if bent:
            got = s.grid.lines(s.face.rings, every)
            if s.face.ground.wrap:                      # a line every whole copy, or every quarter turn
                k = max(1, s.grid.nx // (s.copies if s.belt else 4))
                got = [(a, b, c if abs(a.x - b.x) > 1e-9 else round((a.x - s.grid.o.x) / s.grid.cell.x) % k == 0) for a, b, c in got]
            for strong, to in ((False, soft), (True, hard)):
                to += laid([a for a, _b, c in got if bool(c) == strong], [b for _a, b, c in got if bool(c) == strong])
        else:
            for a, b, strong in s.grid.lines(s.face.rings, every):
                (hard if strong else soft).extend((w(a), w(b)))
        out["lines"] += [(soft, (1, 1, 1, 0.5), 1.0), (hard, (1, 1, 1, 0.9), 1.3)]
        out["lines"].append(([p for r in s.face.rings for p in ((laid([r[0], r[2]], [r[1], r[3]]) if s.face.ground.wrap else loop(r)) if bent else loop(r))], (1, 1, 1, 0.9), 1.5))
    if not bent and (s.draw.get("spin", 1) if s.draw else s.copies if s.grid.mode == 'ROUND' else 1) > 1:
        out["dots"].append((w(s.draw["axes"]["mid"] if s.draw else s.grid.mid), (*AMBER, 1.0), 9.0))
    sym = s.draw["sym"] if s.draw else getattr(s, "sym", [False, False])
    if any(sym):
        g, far = s.grid, s.size
        for on, ax in zip(sym, (g.y, g.x)):
            if on:
                if bent:
                    x0, x1, y0, y1 = s.face.ground.rect()
                    m = s.draw["axes"]["mid"] if s.draw else g.mid
                    a, b = (Vector((m.x, y0)), Vector((m.x, y1))) if abs(ax.y) > 0.5 else (Vector((x0, m.y)), Vector((x1, m.y)))
                    out["lines"].append((laid([a], [b]), (*AMBER, 0.6), 1.5))
                    continue
                out["lines"].append(([w(g.mid - ax * far), w(g.mid + ax * far)], (*AMBER, 0.6), 1.5))
    hot = s.state == 'HOT'
    colour = BLUE
    for o, hs in s.pieces:
        rings = [o, *hs]
        if not hot:
            out["fills"].append((filled(rings), (*BLUE, 0.28)))
        out["lines"].append((loop(o), (*colour, 1.0), 2.5))
        for h in hs:
            out["lines"].append((loop(h), (*RED, 1.0), 2.5))
        if pull:                                        # the block that is being pushed or pulled
            c = BLUE if s.raw > 0 else RED
            for r in rings:
                top, low = loop(r, s.raw), loop(r)
                walls = []
                for i in range(0, min(len(low), len(top)) if not bent else 0, 2):
                    a, b, d, e = low[i], low[i + 1], top[i + 1], top[i]
                    walls += [a, b, d, a, d, e]
                out["fills"].append((walls, (*c, 0.16)))
                out["lines"].append((top, (*c, 1.0), 2.0))
            out["fills"].append((filled(rings, s.raw), (*c, 0.28)))
    if s.draw:                                          # red shapes that stick out of the blue are still seen
        for x in s.draw["shapes"]:
            if x.get("hole"):
                out["lines"].append((loop(x["p"]), (*RED, 0.55), 1.5))
    now = RED if s.red else BLUE
    if s.start is not None:
        got = s.live(type("E", (), {"shift": shift}))
        if got:
            n = s.draw.get("spin", 1) if s.draw else s.copies if s.grid.mode == 'ROUND' or s.belt else 1
            g = s.draw["axes"] if s.draw else {"mid": s.grid.mid, "wrap": s.face.ground.wrap if bent else 0.0}
            for o, hs in region_of([{"p": got[0]}]):
                for k in range(max(n, 1)):              # the copies show fainter while it is drawn
                    t = lambda q, k=k: q if k == 0 else comes(q, g, k, n)         # noqa: E731
                    out["fills"].append((filled([[t(q) for q in r] for r in (o, *hs)]), (*now, 0.35 if k == 0 else 0.14)))
                    for r in (o, *hs):
                        out["lines"].append((loop([t(q) for q in r]), (*now, 1.0 if k == 0 else 0.45), 2.5 if k == 0 else 1.5))
    elif s.at is not None and s.press is None and not s.poly and s.state in {'AIM', 'DRAW'} or s.red and s.at is not None and not s.poly:
        if s.tool == 'CELLS' and not (s.hit_drawing(s.at) and not s.red):
            r, _n = s.grid.block(s.at, s.at)
            out["fills"].append((filled([r]), (*now, 0.22)))
            out["lines"].append((loop(r), (*now, 0.9), 1.5))
        elif s.tool != 'CELLS':
            out["dots"].append((w(s.grid.snap(s.at)), (*now, 1.0), 9.0))
    if s.poly:
        pts = [q for q, _r in s.poly]
        end = s.grid.snap(s.at) if s.at is not None and s.start is None else pts[-1]
        styles = {corner_key(q, min(s.grid.cell)): ('ROUND', r) for q, r in s.poly if r > 0}
        if s.start is not None and s.at is not None:    # the corner under the button
            r = (s.at - s.start).length
            if r > min(s.grid.cell) * 0.2:
                styles[corner_key(pts[-1], min(s.grid.cell))] = ('ROUND', r)
        line = pts + ([end] if (end - pts[-1]).length > 1e-9 else [])
        if len(line) > 2:
            r = shape_corners(line, styles, ('SHARP', 0.0), min(s.grid.cell))
            out["lines"] += [(loop(r), (*now, 0.35), 1.5)]
            first = min(range(len(r)), key=lambda i: (r[i] - line[0]).length)
            r = r[first:] + r[:first]
            stop = min(range(len(r)), key=lambda i: (r[i] - line[-1]).length)
            line = r[:stop + 1]
        if bent:
            out["lines"].append((laid(line[:-1], line[1:]), (*now, 1.0), 2.5))
        else:
            pts3 = [w(q) for q in line]
            out["lines"].append(([p for a, b in zip(pts3, pts3[1:]) for p in (a, b)], (*now, 1.0), 2.5))
        out["dots"] += [(w(q), (1, 1, 1, 1), 7.0) for q in pts]
        out["dots"].append((w(pts[0]), (*GREEN, 1), 11.0 if s._near(pts[0]) and len(pts) > 2 else 8.0))
    elif s.draw is not None and s.press is None and s.start is None:
        q = s.corner_at()
        if q is not None:
            out["dots"] += [(w(p), (1, 1, 1, 1), 9.0) for p in s._sides(q)]
    return out


def readout(s):
    """(title, chip, rows, key legend) of the card beside the mouse."""
    from .modalkeys import unit
    tool = NAMES[s.sides] if s.tool == 'POLY' else dict(TOOLS)[s.tool]
    if s.face is None:
        return "Face Grid", "AIM", [("Point at", "a face of the part")], [("Esc", "leave")]
    g = s.grid
    size = unit(g.cell.x) if abs(g.cell.x - g.cell.y) < g.cell.x * 1e-3 else f"{unit(g.cell.x)} × {unit(g.cell.y)}"
    spin = s.draw.get("spin", 1) if s.draw else s.copies if g.mode == 'ROUND' or s.belt else 1
    rows = [("Grid", f"{g.nx} × {g.ny} · {size}" if g.mode != 'ROUND' else f"round · {g.nx} slices × {g.ny} rings"), ("Draw", f"{tool} · {'red: a hole' if s.red else 'blue: solid'}")]
    if spin > 1 or g.mode == 'ROUND':
        rows.append(("Around", f"{spin} ×" if spin > 1 else "once"))
    got = s.live() if s.start is not None else None
    if got and s.tool == 'CELLS':
        rows.append(("Size", f"{got[1][0]} × {got[1][1]} cells" + (f" · {unit(got[1][0] * g.cell.x)} × {unit(got[1][1] * g.cell.y)}" if g.mode != 'ROUND' else f" · {got[1][0] * 360 / g.nx:.4g}°")))
    elif got:
        rows.append(("Radius", unit(got[1])))
    d = s.draw
    if d and (s.state in {'PULL', 'HOT'}) and d["depth"] > 0:
        way = {'RELIEF': "Out", 'RECESS': "In", 'THROUGH': "Through"}[d["mode"]]
        part = f" · {100 * d['depth'] / s.wall:.0f}% of wall" if s.wall > 0 and way == "In" else ""
        rows.append((way, unit(d["depth"]) + part if way != "Through" else "a hole"))
    if d and (d["every"][0] != 'SHARP' or d["corners"]):
        rows.append(("Corners", f"{dict(SHARP='Square', FLAT='45°', ROUND='Round')[d['every'][0]]} · {unit(d['every'][1])}"))
    if d and not d["join"]:
        rows.append(("Makes", "a part of its own"))
    if s.typed:
        rows.append(("Typed", s.typed + "_"))
    chip = {'AIM': "AIM", 'DRAW': "DRAW", 'PULL': "PULL"}.get(s.state) or {'RELIEF': "RAISED", 'RECESS': "CUT", 'THROUGH': "HOLE"}[d["mode"]]
    if s.state == 'AIM':
        keys = [("LMB", {'CELLS': "drag cells", 'LINES': "click corners, drag one to round it", 'CIRCLE': "drag a circle", 'POLY': "drag from its middle to a corner"}[s.tool]), ("Tab", "cells / lines / circle / triangle"),
                ("P", "triangle, diamond, hexagon..."),
                ("Wheel", "more / fewer cells"), ("Shift+Wheel", "turn"), ("R", "round grid, repeats around"), ("↑ ↓", "how many around"), ("F", "along this edge"), ("G", "fit / fixed size"), ("S", "symmetry"),
                ("0-9 Enter", "exact"), ("Enter", "done")]
    else:
        keys = [("Drag the drawing", "push in / pull out"), ("X", "blue solid / red hole"), ("Tab", "cells / lines / circle"), ("C", "corners"),
                ("Ctrl+Wheel", "corner size"), ("S", "symmetry"), ("R", "repeat around"), ("↑ ↓", "how many"), ("I", "in / out"), ("T", "through"), ("N", "own part"), ("K", "save as stencil"), ("0-9 Enter", "depth, - is out"), ("RMB", "back"),
                ("Enter", "done")]
    return "Face Grid", chip, rows, keys + [("H", "help")]


class MODPRO_OT_face_grid(bpy.types.Operator):
    """Draw on a grid that lies on the face under the mouse: cells, lines with round corners, circles. Blue is solid, red is a
    hole in it. Then push the drawing in or pull it out. Live, and it can be opened again"""
    bl_idname = "modpro.face_grid"
    bl_label = "Face Grid"
    bl_options = {'REGISTER', 'UNDO'}

    edit: BoolProperty(default=False, options={'SKIP_SAVE', 'HIDDEN'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and context.mode in {'OBJECT', 'EDIT_MESH'}

    @staticmethod
    def picked(context):
        """The Grid Cut to open again: the selected cutter, or the picked step of the History, or the last one."""
        o = context.active_object
        if o.get(KEY) and o.parent is not None and o.get(HS.CUTTER_TAG):
            return o.parent, o
        from . import cutsteps as CS
        h = o.modpro_hist
        steps = [s for s in h.steps if s.op == 'GRID']
        if 0 <= h.active < len(h.steps) and h.steps[h.active].op == 'GRID':
            steps.append(h.steps[h.active])
        return o, CS.step_cut(steps[-1])[1] if steps else None

    def invoke(self, context, event):
        from .drawcut import _view
        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "Face Grid works in the 3D view")
            return {'CANCELLED'}
        self.start_mode = context.mode
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        o, c = self.picked(context)
        if self.edit and c is None:
            self.report({'WARNING'}, "This part has no Grid Cut yet: draw one with Face Grid")
            return {'CANCELLED'}
        if not self.edit and o.get(HS.CUTTER_TAG) is not None and o.parent is not None:
            o = o.parent
        region, rv3d = _view(context)
        context.view_layer.objects.active = o
        self.sess = Session(context, o, region, rv3d, c if self.edit else None)
        if not len(self.sess.part.start):
            return {'CANCELLED'}
        self.shift = False
        self.sess.mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        if self.sess.state == 'AIM':
            self.sess.aim(event.mouse_region_x, event.mouse_region_y)
        add = bpy.types.SpaceView3D.draw_handler_add
        self.handles = [add(self._view, (context.area,), 'WINDOW', 'POST_VIEW'), add(self._card, (context.area,), 'WINDOW', 'POST_PIXEL')]
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _view(self, area):
        try:
            if bpy.context.area != area:
                return
            draw_scene(scene(self.sess, self.shift))
        except Exception as e:                          # a drawing error must not stop the tool
            print("Mako Face Grid:", e)

    def _card(self, area):
        from . import modalkeys as MK
        try:
            if bpy.context.area != area:
                return
            s = self.sess
            title, chip, rows, keys = readout(s)
            MK.draw_card(s.region, s.mouse, title, chip, rows, keys, s.help, s.note)
        except Exception as e:
            print("Mako Face Grid:", e)

    def _end(self, context):
        for h in getattr(self, "handles", ()):
            try:
                bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
            except Exception:
                pass
        self.handles = []
        try:
            context.window.cursor_modal_restore()
        except Exception:
            pass
        if context.area is not None:
            context.area.tag_redraw()

    def modal(self, context, event):
        s = self.sess
        self.shift = bool(event.shift)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and s.press is None and s.start is None:
            from .modalkeys import over_ui
            if over_ui(context, event):                 # the panel or a balloon: done here, and the click goes there
                self._end(context)
                return {'FINISHED' if s.done or s.cutter else 'CANCELLED', 'PASS_THROUGH'}
        try:
            r = s.handle(context, event)
        except Exception as e:                          # nothing is left half done
            import traceback
            traceback.print_exc()
            self._end(context)
            self.report({'ERROR'}, f"Face Grid stopped: {e}")
            return {'FINISHED'} if s.done or s.cutter else {'CANCELLED'}
        if context.area is not None:
            context.area.tag_redraw()
        if r == 'PASS':
            return {'PASS_THROUGH'}
        if r == 'RUN':
            over = s.draw is not None and not s.red and not s.poly and s.start is None and s.hit_drawing(s.at)
            try:
                context.window.cursor_modal_set('SCROLL_Y' if over or s.press else 'CROSSHAIR')
            except Exception:
                pass
            return {'RUNNING_MODAL'}
        self._end(context)
        if r == 'CANCEL':
            return {'CANCELLED'}
        n = len(s.done) + (s.cutter is not None)
        self.report({'INFO'}, f"Face Grid: {n} drawing{'s' if n != 1 else ''} on the part")
        return {'FINISHED'}

    def cancel(self, context):
        self._end(context)


def draw_scene(d):
    import gpu
    from gpu_extras.batch import batch_for_shader
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('LESS_EQUAL')
    try:
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        gpu.state.depth_test_set('NONE')
        for tris, c in d["fills"]:
            if tris:
                sh.uniform_float("color", c)
                batch_for_shader(sh, 'TRIS', {"pos": tris}).draw(sh)
        sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
        for pts, c, wide in d["lines"]:                 # every line on a dark halo: it reads on light and dark parts
            if len(pts) > 1:
                b = batch_for_shader(sh, 'LINES', {"pos": pts})
                for col, more in (((0, 0, 0, 0.5 * c[3]), 2.0), (c, 0.0)):
                    sh.uniform_float("color", col)
                    sh.uniform_float("lineWidth", wide + more)
                    b.draw(sh)
        sh = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
        for p, c, size in d["dots"]:
            for col, more in (((0, 0, 0, 0.6), 3.0), (c, 0.0)):
                gpu.state.point_size_set(size + more)
                sh.uniform_float("color", col)
                batch_for_shader(sh, 'POINTS', {"pos": [p]}).draw(sh)
    finally:
        gpu.state.point_size_set(1.0)
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')


def register():
    bpy.utils.register_class(MODPRO_OT_face_grid)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_face_grid)
