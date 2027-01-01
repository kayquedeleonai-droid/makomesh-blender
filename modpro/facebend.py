# Mako Mesh — Face Grid on curved surfaces: the surface rolled out flat, and back
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""A curved face for Face Grid. The drawing is always flat; a ground lays it on the part:

- Turn: anything turned around an axis (the side of a cylinder or cone, a ball, a domed cap), rolled out like a label. x runs
  around, y along the profile. A full turn closes on itself, so whole cells go round and a drawing can be repeated around.
- Patch: any other curved surface: a piece of it around the mouse, walked step by step so that lengths stay true.

Both are kept with the cut (data / ground_of), so a value of its step can change later without the tool."""
import math

import numpy as np
from mathutils import Matrix, Vector

from . import stencil as ST

LEAN = math.cos(math.radians(35))


class Turn:
    """x around, y along a profile, in the cut's own frame."""
    kind = 'TURN'

    def __init__(self, o, a, u, prof, ref, way, span):
        self.o, self.a, self.u = Vector(o), Vector(a), Vector(u)
        self.v = self.a.cross(self.u)
        self.prof = np.array(prof, float)               # s, r, z, normal r, normal z
        self.ref, self.way = ref, way                   # the radius lengths are true at; +1: seen from outside
        self.wrap = math.tau * ref if span is None else 0.0
        self.span = (0.0, self.wrap) if span is None else tuple(span)
        straight = len(self.prof) == 2
        bend = ref if straight else min(ref, self._tight())
        self.step = (ref * math.radians(5), ref * math.radians(20) if straight else bend * math.radians(6))
        self.press = None

    def _tight(self):
        s, n = self.prof[:, 0], np.arctan2(self.prof[:, 4], self.prof[:, 3])
        k = np.abs(np.diff(np.unwrap(n))) / np.maximum(np.diff(s), 1e-12)
        return 1 / max(float(np.median(k)), 1e-6)

    def deepest(self):
        """How far in one can go before the walls meet on the axis."""
        on = np.abs(self.prof[:, 3]) > 0.35
        return float((self.prof[on, 1] / np.abs(self.prof[on, 3])).min()) if on.any() else self.ref

    def _pro(self, y):
        s = self.prof[:, 0]
        out = [np.interp(y, s, self.prof[:, k]) for k in (1, 2, 3, 4)]
        for end, side in ((0, y < s[0]), (-1, y > s[-1])):   # past an end it runs on straight
            if side.any():
                nr, nz = self.prof[end, 3], self.prof[end, 4]
                d = y[side] - s[end]
                dr, dz = (-nz, nr) if self.way > 0 else (nz, -nr)
                out[0][side], out[1][side] = self.prof[end, 1] + dr * d, self.prof[end, 2] + dz * d
        return out

    def many(self, xy, exact=True):
        t = self.way * xy[:, 0] / self.ref
        r, z, nr, nz = self._pro(xy[:, 1])
        out = np.array(self.u) * np.cos(t)[:, None] + np.array(self.v) * np.sin(t)[:, None]
        co = np.array(self.o) + np.array(self.a) * z[:, None] + out * r[:, None]
        no = out * nr[:, None] + np.array(self.a) * nz[:, None]
        no /= np.maximum(np.linalg.norm(no, axis=1), 1e-12)[:, None]
        return (self.press(co, no) if exact and self.press else co), no

    def flat(self, p, near=None):
        """Where a point of the surface is on the rolled out one; on a full turn the copy next to `near`."""
        d = p - self.o
        z = d.dot(self.a)
        out = d - self.a * z
        x = math.atan2(out.dot(self.v), out.dot(self.u)) * self.way
        r, pro = out.length, self.prof
        best = None
        for i in range(len(pro) - 1):
            a, b = Vector(pro[i, 1:3]), Vector(pro[i + 1, 1:3])
            e = b - a
            t = (Vector((r, z)) - a).dot(e) / max(e.length_squared, 1e-20)
            t = min(max(t, 0.0 if i else -1e9), 1.0 if i < len(pro) - 2 else 1e9)
            far = (a + e * t - Vector((r, z))).length
            if best is None or far < best[0]:
                best = (far, pro[i, 0] + (pro[i + 1, 0] - pro[i, 0]) * t)
        x *= self.ref
        if self.wrap:
            mid = near if near is not None else self.wrap / 2
            x = mid + (x - mid + self.wrap / 2) % self.wrap - self.wrap / 2
        else:
            mid = sum(self.span) / 2
            full = math.tau * self.ref
            x = mid + (x - mid + full / 2) % full - full / 2
        return Vector((x, best[1]))

    def rect(self):
        return self.span[0], self.span[1], float(self.prof[0, 0]), float(self.prof[-1, 0])

    def data(self):
        f = lambda v: [round(x, 7) for x in v]          # noqa: E731
        return {"kind": 'TURN', "o": f(self.o), "a": f(self.a), "u": f(self.u), "prof": [f(r) for r in self.prof.tolist()], "ref": self.ref, "way": self.way,
                "span": None if self.wrap else list(self.span)}

    def moved(self, m):
        """The same in another frame (m: a rigid matrix)."""
        r = m.to_3x3()
        t = Turn(m @ self.o, r @ self.a, r @ self.u, self.prof, self.ref, self.way, None if self.wrap else self.span)
        return t


class Patch:
    """A piece of any curved surface around the origin of the cut's frame."""
    kind = 'PATCH'
    wrap = 0.0

    def __init__(self, surf, half, cells=12):
        self.w = ST.Wrap(surf, Vector(), Vector((0, 0, 1)), Vector((1, 0, 0)), half, half, cells)
        self.half, self.cells, self.step = half, cells, (self.w.step, self.w.step)
        g = self.w.grid
        self.keys = list(g)
        self.pts = np.array([g[k][0][:] for k in self.keys])

    def deepest(self):
        return self.w.step / max(self.w.turn, 1e-3)

    def many(self, xy, exact=True):
        return self.w.many(xy, exact)

    def flat(self, p, near=None):
        i, j = self.keys[int(np.argmin(((self.pts - np.array(p)) ** 2).sum(1)))]
        g, s = self.w.grid, self.w.step
        q = g[(i, j)][0]
        out = []
        for a, b in (((i - 1, j), (i + 1, j)), ((i, j - 1), (i, j + 1))):
            e = g.get(b, (q,))[0] - g.get(a, (q,))[0]
            n = (b in g) + (a in g)
            out.append((p - q).dot(e) / max(e.length_squared, 1e-20) * n)
        return Vector(((i + out[0]) * s, (j + out[1]) * s))

    def rect(self):
        h = self.half
        return -h, h, -h, h

    def data(self):
        return {"kind": 'PATCH', "half": self.half, "cells": self.cells}


# ---------------------------------------------------------------- finding it
def _pairs(part):
    """Neighbouring polygons (made once)."""
    if getattr(part, "pairs", None) is None:
        order = np.argsort(part.edge, kind="stable")
        e, f = part.edge[order], part.face[order]
        same = np.flatnonzero(e[1:] == e[:-1])
        part.pairs = f[same], f[same + 1]
    return part.pairs


def _grow(part, f, allowed):
    a, b = _pairs(part)
    ok = allowed[a] & allowed[b]
    a, b = a[ok], b[ok]
    mark = np.zeros(len(part.start), bool)
    mark[f] = True
    while True:
        go = mark[a] != mark[b]
        if not go.any():
            return mark
        mark[a[go]] = mark[b[go]] = True


def _centres(part):
    n = len(part.start)
    co = part.co[part.vert]
    return np.stack([np.bincount(part.face, co[:, k], n) for k in range(3)], 1) / part.total[:, None]


def _axis(part, sel, cen, own):
    """(point, direction) of the axis all these polygons turn around, or None."""
    n, c, w = part.nor[sel], cen[sel], part.area[sel]
    if len(n) < 4:
        return None
    m = (n * w[:, None]).sum(0) / w.sum()
    val, vec = np.linalg.eigh(((n - m) * w[:, None]).T @ (n - m) / w.sum())
    if val[1] < 1e-4:
        return None
    size = float(np.linalg.norm(c.max(0) - c.min(0)))
    mine = [np.array(own.col[k].normalized()[:]) for k in (2, 0, 1)]
    tries = [vec[:, 0], *mine] if val[0] < val[1] * 0.02 else [*mine, vec[:, 0]]      # a ball turns around any axis: the part's own
    for a in tries:
        side = np.cross(a, n)
        ln = np.linalg.norm(side, axis=1)
        ok = ln > 0.15
        if ok.sum() < 4:
            continue
        s, h = side[ok] / ln[ok][:, None], (side[ok] / ln[ok][:, None] * c[ok]).sum(1)
        p, *_ = np.linalg.lstsq(np.vstack([s, a * 10]), np.append(h, 10 * float(a @ c.mean(0))), rcond=None)
        if np.abs(s @ p - h).max() < size * 0.012:
            return p, a
    return None


def find(part, f, n, own):
    """(Turn in world space, polygons) of the turned surface polygon f belongs to, or None."""
    near = part.nor @ part.nor[f]
    size = part.area
    a, b = _pairs(part)
    lean = (part.nor[a] * part.nor[b]).sum(1) > LEAN
    joined = np.zeros(len(size), bool)                  # only over soft edges
    joined[f] = True
    ok = (size > size[f] * 0.002) & (size < size[f] * 400)
    a, b = a[lean & ok[a] & ok[b]], b[lean & ok[a] & ok[b]]
    for _ in range(4000):
        go = joined[a] != joined[b]
        if not go.any():
            break
        joined[a[go]] = joined[b[go]] = True
    cen = _centres(part)
    close = joined & (near > 0.3)
    # a straight profile first (cylinder, cone): polygons with the same lean to the axis
    got = None
    for sel in (close, close & _same_lean(part, f, close), joined):
        ax = _axis(part, np.flatnonzero(sel), cen, own)
        if ax is not None:
            got = ax
            break
    if got is None:
        return None
    p, a_ = got
    if max(a_, key=abs) < 0:
        a_ = -a_
    lean_ = part.nor @ a_
    rel = cen - p
    z = rel @ a_
    r = np.linalg.norm(rel - z[:, None] * a_, axis=1)
    out = ((rel - z[:, None] * a_) * part.nor).sum(1)
    way = 1 if out[f] > 0 else -1
    if r[f] < part.size * 1e-3:
        return None
    straight = joined & (np.abs(lean_ - lean_[f]) < 0.02) & (out * way > 0)
    k = lean_[f] / max(math.sqrt(max(1 - lean_[f] ** 2, 0)), 1e-6) * way
    straight &= np.abs((r - r[f]) + k * (z - z[f])) < r[f] * 0.06
    band = _grow(part, f, straight)
    line = band.sum() >= 6 and _turned(part, cen, band, p, a_) > 1.0
    if line:
        two = part.nor[band]
        line = np.abs((two @ part.nor[f])).min() < 0.985
    if line and _round_profile(part, f, lean_, joined, band):
        line = False
    if not line:
        band = _grow(part, f, joined & (out * way > 0) & (r > r[f] * 0.0))
    vs = np.unique(part.vert[band[part.face]])
    d = part.co[vs] - p
    vz = d @ a_
    vr = np.linalg.norm(d - vz[:, None] * a_, axis=1)
    prof = _profile(vz, vr, line, part.size)
    if prof is None:
        return None
    pz, pr = prof
    s = np.concatenate(([0.0], np.cumsum(np.hypot(np.diff(pz), np.diff(pr)))))
    dz, dr = np.diff(pz), np.diff(pr)
    ln = np.maximum(np.hypot(dz, dr), 1e-12)
    seg = np.stack([dz / ln, -dr / ln], 1) * way        # normal of each piece: (r, z)
    nn = np.vstack([seg[:1], (seg[1:] + seg[:-1]) / 2, seg[-1:]])
    nn /= np.maximum(np.linalg.norm(nn, axis=1), 1e-12)[:, None]
    ax = Vector(a_)
    u = Vector((1, 0, 0)) - ax * ax.x
    u = u.normalized() if u.length > 0.3 else (Vector((0, 1, 0)) - ax * ax.y).normalized()
    v = ax.cross(u)
    big = d[vr > vr.max() * 0.3]
    ang = np.sort(np.arctan2(big @ np.array(v), big @ np.array(u)))
    gap = np.append(np.diff(ang), ang[0] + math.tau - ang[-1])
    ref, span = float(pr.max()), None
    if gap.max() > math.radians(46):
        i = int(gap.argmax())
        lo = ang[(i + 1) % len(ang)]
        wide = math.tau - gap[i]
        span = (lo * ref, (lo + wide) * ref) if way > 0 else (-(lo + wide) * ref, -lo * ref)
    return Turn(Vector(p), ax, u, np.column_stack([s, pr, pz, nn]), ref, way, span), np.flatnonzero(band)


def _same_lean(part, f, close):
    """Polygons whose normals lie on one cone with their neighbours around f: guessed from the two closest in lean."""
    a, b = _pairs(part)
    mine = np.concatenate((b[a == f], a[b == f]))
    mine = mine[close[mine]]
    if len(mine) < 2:
        return close
    dots = part.nor[mine] @ part.nor[f]
    lean = mine[(dots < 0.99996) & (dots > LEAN)]
    if not len(lean):
        return close
    best = max(lean, key=lambda g: part.area[g])
    ax = np.cross(part.nor[f], part.nor[best])
    ax /= max(np.linalg.norm(ax), 1e-12)
    return np.abs(part.nor @ ax) < 0.02


def _turned(part, cen, band, p, a):
    d = cen[band] - p
    d = d - (d @ a)[:, None] * a
    d /= np.maximum(np.linalg.norm(d, axis=1), 1e-12)[:, None]
    return float(np.arccos(np.clip((d @ d[0]), -1, 1)).max())


def _round_profile(part, f, lean, joined, band):
    """One row of polygons of a ball looks like a cone: its neighbours along the axis lean a little too, and are of its size."""
    a, b = _pairs(part)
    out = np.concatenate((b[band[a] & ~band[b] & joined[b]], a[band[b] & ~band[a] & joined[a]]))
    if not len(out):
        return False
    return float(np.median(part.area[out])) > 0.35 * float(part.area[f]) and float(np.median(np.abs(lean[out] - lean[f]))) < 0.45


def _profile(z, r, line, size):
    tol = size * 2e-3
    order = np.argsort(z)
    z, r = z[order], r[order]
    cut = np.flatnonzero(np.diff(z) > tol) + 1
    zs, rs, loose = [], [], 0
    for a, b in zip(np.split(z, cut), np.split(r, cut)):
        zs.append(float(a.mean()))
        rs.append(float(b.max()))
        loose += float(b.max() - b.min()) > size * 0.02
    if len(zs) < 2 or not line and loose > len(zs) * 0.34:
        return None
    if line:
        return np.array([zs[0], zs[-1]]), np.array([rs[0], rs[-1]])
    return np.array(zs), np.array(rs)


# ---------------------------------------------------------------- what Face Grid sees
class Bend:
    """A curved face: the same attributes as a flat one, with a ground between the drawing and the part."""
    curved, tiny = True, False

    def __init__(self, part, ground, frame, faces=None):
        self.part, self.ground, self.frame = part, ground, frame
        self.normal = frame.to_3x3().col[2].normalized()
        self.faces = None if faces is None else set(int(i) for i in faces)
        x0, x1, y0, y1 = ground.rect()
        self.base = [Vector(p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
        self.rings = [self.base]
        self.half = Vector(((x1 - x0) / 2, (y1 - y0) / 2))
        self.area = (x1 - x0) * (y1 - y0)
        self.inv = frame.inverted()
        self.turn3 = np.array(frame.to_3x3())

    def many(self, pts, h=0.0, exact=False):
        """World points over the drawing."""
        co, no = self.ground.many(np.array([(p[0], p[1]) for p in pts], float).reshape(-1, 2), exact)
        return (co + no * np.asarray(h).reshape(-1, 1)) @ self.turn3.T + np.array(self.frame.translation)

    def world(self, q, h=0.0):
        return Vector(self.many([q], h)[0])

    def normal_at(self, q):
        _co, no = self.ground.many(np.array([(q.x, q.y)]), False)
        return (self.frame.to_3x3() @ Vector(no[0])).normalized()

    def flat(self, p, near=None):
        return self.ground.flat(self.inv @ p, near)

    def has(self, hit):
        """Is this point of the part still on the same rolled out piece?"""
        if self.faces is not None:
            return hit[2] in self.faces
        q = self.flat(hit[0])
        return max(abs(q.x), abs(q.y)) < self.ground.half * 0.98 and (self.world(q) - hit[0]).length < self.ground.half * 0.15

    def key(self):
        s = self.part.size
        if self.ground.kind == 'PATCH':
            o = self.frame.translation
            return ("patch", *(round(c / s, 3) for c in o))
        g = self.ground
        o, a = self.frame @ g.o, self.frame.to_3x3() @ g.a
        o = o - a * o.dot(a)
        ends = [o + a * (float(z) + (self.frame @ g.o).dot(a)) for z in (g.prof[0, 2], g.prof[-1, 2])]
        return ("turn", g.way, *(round(c, 2) for c in a), *(round(c / s, 2) for e in ends for c in e), round(g.ref / s, 2))


def bend_at(part, hit, target, size):
    """The curved face under a point of the part, or None."""
    p, n, f = hit
    got = find(part, f, n, target.matrix_world.to_3x3())
    if got is not None:
        turn, faces = got
        x0, x1, y0, y1 = turn.rect()
        co, no = turn.many(np.array([((x0 + x1) / 2, (y0 + y1) / 2)]))
        z = Vector(no[0])
        t = turn.way * (x0 + x1) / 2 / turn.ref
        x = (turn.v * math.cos(t) - turn.u * math.sin(t)) * turn.way
        m = Matrix((x, z.cross(x), z)).transposed().to_4x4()
        m.translation = Vector(co[0])
        return Bend(part, turn.moved(m.inverted()), m, faces)
    ref = Vector((0, 0, 1)).cross(n)
    ref = ref.normalized() if ref.length > 0.05 else (Vector((1, 0, 0)) - n * n.x).normalized()
    m = Matrix((ref, n.cross(ref), n)).transposed().to_4x4()
    m.translation = p
    surf = local_surface(target, m)
    for half in (0.22, 0.14, 0.08, 0.045, 0.025):
        try:
            g = Patch(surf, size * half)
        except (ValueError, ZeroDivisionError):
            continue
        if not g.w.hard():
            return Bend(part, g, m)
    return None


# ---------------------------------------------------------------- with the cut
def local_surface(target, frame):
    """The part without its cuts, seen from a frame in the world."""
    import bpy
    from .detailstamp import _Local
    from .panellines import surface_of
    return _Local(surface_of(bpy.context, target), target.matrix_world.inverted_safe() @ frame)


def presser(target, frame, size):
    """Puts points that are nearly on the surface exactly on it, along their normals. Points beside the part stay."""
    surf = local_surface(target, frame)
    bvh, m, i = surf.surf.bvh, surf.m, surf.i
    r = m.to_3x3()
    far = size * 0.03

    def press(co, no):
        out = co.copy()
        for k, (p, n) in enumerate(zip(co.tolist(), no.tolist())):
            p, n = Vector(p), Vector(n)
            a, d = m @ (p + n * far), (r @ -n)
            s = d.length
            q = bvh.ray_cast(a, d / s, far * 2 * s)[0]
            if q is not None:
                out[k] = (i @ q)[:]
        return out
    return press


def ground_of(d, target, frame, size):
    """The ground a cut was drawn on, from its data."""
    if d["kind"] == 'PATCH':
        return Patch(local_surface(target, frame), d["half"], d["cells"])
    g = Turn(d["o"], d["a"], d["u"], d["prof"], d["ref"], d["way"], d["span"])
    g.press = presser(target, frame, size)
    return g
