# Mako Mesh — Plating: a skin of panels over the selected faces, in one cut, with bolts along their edges
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Plating (Hard S): the selected faces become a skin of panels.

The seams follow the outline of the selection, so a tapered wing gets tapered panels and a band around a hull gets panels that
go all the way round. Rows are shifted against each other like brickwork. Some panels can lie deeper, open as a hatch or carry
slots, and bolts run along the edges. Everything is one cutter (however many panels there are) and one step of the History."""
import json
import math
import random

import bmesh
import bpy
import numpy as np
from bpy.props import BoolProperty, FloatProperty, IntProperty
from mathutils import Vector

from . import hs_tools as HS
from . import hsteps
from . import stencil as ST

KEY = "mako_plating"
DEFAULTS = dict(rows=3, cols=4, shift=0.5, uneven=0.35, gap=0.004, depth=0.005, margin=0.0, cut=0.25, sunk=0.2, hatch=0.15, vent=0.1,
                bolts=True, bolt=0.006, space=0.04, seed=1)


# ---------------------------------------------------------------- where: the outline of the selection
def _loops(faces):
    """The borders of a set of faces, each as a ring of points with the faces on its left."""
    inside = set(faces)
    nxt = {}
    for f in faces:
        for lp in f.loops:
            if sum(g in inside for g in lp.edge.link_faces) == 1:
                nxt.setdefault(lp.vert, []).append(lp.link_loop_next.vert)
    out = []
    while nxt:
        a = next(iter(nxt))
        ring, v = [], a
        while v in nxt:
            ring.append(v)
            w = nxt[v].pop()
            if not nxt[v]:
                del nxt[v]
            v = w
        if len(ring) > 2:
            out.append([v.co.copy() for v in ring])
    return sorted(out, key=lambda r: -_length(r + r[:1]))


def _length(line):
    return sum((b - a).length for a, b in zip(line, line[1:]))


def _corners(ring):
    """The four corners of a ring: its sharpest turns that leave four sides of some length."""
    n, total = len(ring), _length(ring + ring[:1])
    acc = [0.0]
    for a, b in zip(ring, ring[1:] + ring[:1]):
        acc.append(acc[-1] + (b - a).length)
    reach = total * 0.03

    def along(s):
        s %= total
        i = max(k for k in range(n) if acc[k] <= s + 1e-12)
        d = acc[i + 1] - acc[i]
        return ring[i].lerp(ring[(i + 1) % n], (s - acc[i]) / d if d > 1e-12 else 0.0)
    turn = []
    for i in range(n):                                  # over a stretch: a rounded corner counts as one
        p = ring[i]
        a, b = p - along(acc[i] - reach), along(acc[i] + reach) - p
        turn.append((a.angle(b, 0.0) if a.length and b.length else 0.0, i))
    got = []
    for _t, i in sorted(turn, reverse=True):
        if all(min(abs(acc[i] - acc[j]), total - abs(acc[i] - acc[j])) > total * 0.06 for j in got):
            got.append(i)
        if len(got) == 4:
            break
    return sorted(got) if len(got) == 4 else None


def read(obj):
    """{"kind": PATCH | BELT, lines...} of the selected faces in the part's space, or a text that says why not."""
    edit = obj.mode == 'EDIT'
    bm = bmesh.from_edit_mesh(obj.data) if edit else bmesh.new()
    if not edit:
        bm.from_mesh(obj.data)
    try:
        faces = [f for f in bm.faces if f.select]
        if not faces:
            return "select the faces to cover in Edit Mode first"
        loops = _loops(faces)
        plain = lambda r: [list(p) for p in r]          # noqa: E731
        if len(loops) == 2 and min(_length(r + r[:1]) for r in loops) > 1e-6:
            a, b = loops[0], loops[1][::-1]
            k = min(range(len(b)), key=lambda i: (b[i] - a[0]).length)
            b = b[k:] + b[:k]
            return {"kind": 'BELT', "a": plain(a + a[:1]), "b": plain(b + b[:1])}
        if len(loops) != 1:
            return "the selection needs one outline (or two, all the way round the part)"
        ring = loops[0]
        c = _corners(ring)
        if c is None:
            return "the selection has no four corners to follow"
        side = lambda i, j: ring[i:j + 1] if i < j else ring[i:] + ring[:j + 1]      # noqa: E731
        s = [side(c[k], c[(k + 1) % 4]) for k in range(4)]
        if _length(s[0]) + _length(s[2]) < _length(s[1]) + _length(s[3]):
            s = s[1:] + s[:1]                            # rows run along the longer way
        return {"kind": 'PATCH', "low": plain(s[0]), "right": plain(s[1]), "top": plain(s[2][::-1]), "left": plain(s[3][::-1])}
    finally:
        if not edit:
            bm.free()


class _Line:
    def __init__(self, pts):
        self.p = np.array(pts, float)
        d = np.linalg.norm(np.diff(self.p, axis=0), axis=1)
        self.s = np.concatenate(([0], np.cumsum(d)))
        self.length = self.s[-1]
        self.s = self.s / max(self.length, 1e-12)

    def at(self, t):
        return np.stack([np.interp(t, self.s, self.p[:, k]) for k in range(3)], -1)


class Sheet:
    """Points of the skin: (s along a row, t across the rows), 0 to 1, on the part's surface."""

    def __init__(self, where, surf):
        self.surf, self.belt = surf, where["kind"] == 'BELT'
        if self.belt:
            self.a, self.b = _Line(where["a"]), _Line(where["b"])
            mid = self.a.at(np.linspace(0, 1, 60)), self.b.at(np.linspace(0, 1, 60))
            self.w, self.h = (self.a.length + self.b.length) / 2, float(np.linalg.norm(mid[0] - mid[1], axis=1).mean())
        else:
            self.l = {k: _Line(where[k]) for k in ("low", "right", "top", "left")}
            self.w, self.h = (self.l["low"].length + self.l["top"].length) / 2, (self.l["left"].length + self.l["right"].length) / 2

    def flat(self, st):
        s, t = st[:, 0], st[:, 1]
        if self.belt:
            s = s % 1.0
            return self.a.at(s) * (1 - t)[:, None] + self.b.at(s) * t[:, None]
        low, top, lef, rig = self.l["low"].at(s), self.l["top"].at(s), self.l["left"].at(t), self.l["right"].at(t)
        s, t = s[:, None], t[:, None]
        c = [self.l["low"].p[0], self.l["low"].p[-1], self.l["top"].p[0], self.l["top"].p[-1]]
        return low * (1 - t) + top * t + lef * (1 - s) + rig * s - (c[0] * (1 - s) * (1 - t) + c[1] * s * (1 - t) + c[2] * (1 - s) * t + c[3] * s * t)

    def lay(self, st):
        """(points, normals) on the surface."""
        st = np.asarray(st, float)
        key, back = np.unique(np.round(st * [1 if self.belt else 1, 1], 9), axis=0, return_inverse=True)
        p = self.flat(key)
        co, no = np.empty_like(p), np.empty_like(p)
        for i, q in enumerate(p.tolist()):
            a, n = self.surf.nearest(Vector(q))
            co[i], no[i] = a[:], n[:]
        back = back.reshape(-1)
        return co[back], no[back]

    def scale(self, s, t):
        """World length of one unit of s and of t at a place."""
        e = 1e-3
        s0, t0 = min(max(s, e), 1 - e), min(max(t, e), 1 - e)
        q = self.flat(np.array([[s0 - e, t0], [s0 + e, t0], [s0, t0 - e], [s0, t0 + e]]))
        return max(np.linalg.norm(q[1] - q[0]) / (2 * e), 1e-9), max(np.linalg.norm(q[3] - q[2]) / (2 * e), 1e-9)


# ---------------------------------------------------------------- what: the cells
def cells(sheet, p):
    """[(s0, s1, t0, t1, kind, chamfered corners)] row by row, from the settings."""
    rnd = random.Random(p["seed"])
    rows, cols = max(1, p["rows"]), max(1, p["cols"])
    mt = p["margin"]
    ms = 0.0 if sheet.belt else mt * sheet.h / max(sheet.w, 1e-9)

    def split(n, a, b, uneven):
        w = [1 + uneven * rnd.uniform(-0.8, 0.8) for _ in range(n)]
        out, x = [a], a
        for v in w:
            x += (b - a) * v / sum(w)
            out.append(x)
        out[-1] = b
        return out
    ts = split(rows, mt, 1 - mt, p["uneven"])
    out = []
    for r, (t0, t1) in enumerate(zip(ts, ts[1:])):
        x = split(cols, ms, 1 - ms, p["uneven"])
        if r % 2 and p["shift"] > 0 and cols > 1:
            d = p["shift"] * (1 - 2 * ms) / cols
            x = [v + d for v in x] if sheet.belt else [x[0]] + [v + d * 0.5 for v in x[1:-1]] + [x[-1]]
            if not sheet.belt and rnd.random() < 0.6:   # a short one at the start, as a real seam plan has
                x = [x[0], x[0] + (x[1] - x[0]) * 0.45] + x[1:]
        row = []
        for s0, s1 in zip(x, x[1:]):
            q = rnd.random()
            kind = 'SUNK' if q < p["sunk"] else 'HATCH' if q < p["sunk"] + p["hatch"] else 'VENT' if q < p["sunk"] + p["hatch"] + p["vent"] else 'PLAIN'
            cut = rnd.choice((0b0001, 0b0010, 0b0100, 0b1000, 0b0101, 0b1010)) if rnd.random() < p["cut"] else 0
            row.append((s0, s1, t0, t1, kind, cut))
        out.append(row)
    return out


class _Net:
    """A flat net of faces in (s, t); its border becomes the walls of a closed solid."""

    def __init__(self):
        self.p, self.f, self.ids = [], [], {}

    def v(self, s, t, belt=False):
        k = (round((s % 1.0 if belt and abs(s % 1.0 - 1) > 1e-9 else s if not belt else 0.0), 8), round(t, 8))
        if k not in self.ids:
            self.ids[k] = len(self.p)
            self.p.append((s, t))
        return self.ids[k]

    def face(self, ids):
        ids = [a for i, a in enumerate(ids) if a != ids[i - 1]]
        if len(ids) > 2:
            self.f.append(ids)

    def zip(self, lo, hi):
        """Triangles between two lines of (id, s), both with rising s."""
        i = j = 0
        while i < len(lo) - 1 or j < len(hi) - 1:
            if j == len(hi) - 1 or i < len(lo) - 1 and lo[i + 1][1] <= hi[j + 1][1]:
                self.face([lo[i][0], lo[i + 1][0], hi[j][0]])
                i += 1
            else:
                self.face([lo[i][0], hi[j + 1][0], hi[j][0]])
                j += 1


def _steps(a, b, step):
    n = max(1, math.ceil(abs(b - a) / max(step, 1e-9)))
    return [a + (b - a) * i / n for i in range(n + 1)]


def network(sheet, rows, gap, step):
    """(the net of the seams, [the outline of every cell with its corners]) ."""
    net, belt, rims = _Net(), sheet.belt, []
    ds, dt = step / sheet.w, step / sheet.h
    half = gap / 2
    boxes = []
    for row in rows:                                    # every cell shrinks by half a gap, measured where it is
        r = []
        for s0, s1, t0, t1, kind, cut in row:
            sm, tm = (s0 + s1) / 2, (t0 + t1) / 2
            a0, a1 = half / sheet.scale(s0 % 1 if belt else s0, tm)[0], half / sheet.scale(s1 % 1 if belt else s1, tm)[0]
            b0, b1 = half / sheet.scale(sm % 1 if belt else sm, t0)[1], half / sheet.scale(sm % 1 if belt else sm, t1)[1]
            r.append([s0 + a0, s1 - a1, t0 + b0, t1 - b1, kind, cut])
        lo, hi = max(c[2] for c in r), min(c[3] for c in r)      # one straight line for the whole row
        for c in r:
            c[2], c[3] = lo, hi
        boxes.append(r)
    v = lambda s, t: net.v(s, t, belt)                  # noqa: E731

    def chamfer(c):
        s0, s1, t0, t1, _k, cut = c
        w, h = (s1 - s0) * sheet.w, (t1 - t0) * sheet.h
        d = min(w, h) * 0.22
        return (d / sheet.w, d / sheet.h) if cut and d > gap * 2 else (0.0, 0.0)

    def side(c, top):
        """The lower or upper edge of a cell as (id, s); a chamfer leaves its corner in the net."""
        s0, s1, t0, t1, _k, cut = c
        cs, _ct = chamfer(c)
        t = t1 if top else t0
        l, r = (cut & (8 if top else 1)) and cs, (cut & (4 if top else 2)) and cs
        a, b = s0 + (l or 0), s1 - (r or 0)
        pts = ([s0] if l else []) + _steps(a, b, ds) + ([s1] if r else [])
        return [(v(s, t), s) for s in pts]
    for r, row in enumerate(boxes):
        t0, t1 = row[0][2], row[0][3]
        for i, c in enumerate(row):                     # the gap to the next cell, and the chamfered corners
            s0, s1, _a, _b, _k, cut = c
            cs, ct = chamfer(c)
            for bit, s, t, x, y in ((1, s0, t0, cs, ct), (2, s1, t0, -cs, ct), (4, s1, t1, -cs, -ct), (8, s0, t1, cs, -ct)):
                if cut & bit and cs:
                    q = [v(s, t), v(s + x, t), v(s, t + y)]
                    net.face(q if x * y > 0 else q[::-1])
            last = i == len(row) - 1
            if last and not belt:
                continue
            d = row[(i + 1) % len(row)]
            e0 = d[0] + (1.0 if last else 0.0)

            def wall(c_, right):
                s_ = c_[1] if right else c_[0]
                cs_, ct_ = chamfer(c_)
                lo, hi = (c_[5] & (2 if right else 1)) and ct_, (c_[5] & (4 if right else 8)) and ct_
                pts = ([t0] if lo else []) + _steps(t0 + (lo or 0), t1 - (hi or 0), dt) + ([t1] if hi else [])
                off = 1.0 if last and not right else 0.0
                return [(v(s_ + off, t), t) for t in pts]
            net.zip(wall(d, False), wall(c, True))
            del e0
        if not belt:                                    # the frame at both ends of the row
            for c, right in ((row[0], False), (row[-1], True)):
                s_ = c[1] if right else c[0]
                cs_, ct_ = chamfer(c)
                lo, hi = (c[5] & (2 if right else 1)) and ct_, (c[5] & (4 if right else 8)) and ct_
                pts = ([t0] if lo else []) + _steps(t0 + (lo or 0), t1 - (hi or 0), dt) + ([t1] if hi else [])
                w = gap / sheet.scale(s_, (t0 + t1) / 2)[0]
                mine, far = [(v(s_, t), t) for t in pts], [(v(s_ + (w if right else -w), t), t) for t in _steps(t0, t1, dt)]
                net.zip(far, mine) if right else net.zip(mine, far)
    ends = []
    for row in boxes:
        if belt:
            ends.append((None, None))
        else:
            tm = (row[0][2] + row[0][3]) / 2
            ends.append((row[0][0] - gap / sheet.scale(row[0][0], tm)[0], row[-1][1] + gap / sheet.scale(row[-1][1], tm)[0]))

    def line(r, top):
        row = boxes[r]
        t = row[0][3] if top else row[0][2]
        out = [] if belt else [(v(ends[r][0], t), ends[r][0])]
        for c in row:
            out += side(c, top)
        if belt:
            out.append((out[0][0], out[0][1] + 1.0))
        else:
            out.append((v(ends[r][1], t), ends[r][1]))
        return out

    def turned(ln, s):
        """A closed line that starts near s."""
        k = min(range(len(ln) - 1), key=lambda i: abs((ln[i][1] - s + 0.5) % 1.0 - 0.5))
        base = ln[:-1]
        base = base[k:] + [(i, q + 1.0) for i, q in base[:k]]
        d = round(s - base[0][1])
        base = [(i, q + d) for i, q in base]
        return base + [(base[0][0], base[0][1] + 1.0)]
    for r in range(len(boxes) - 1):
        lo, hi = line(r, True), line(r + 1, False)
        net.zip(lo, turned(hi, lo[0][1]) if belt else hi)
    for r, top in ((0, False), (len(boxes) - 1, True)):  # the frame along the first and the last row
        ln = line(r, top)
        t = boxes[r][0][3 if top else 2]
        w = gap / sheet.scale(0.5, min(max(t, 0), 1))[1]
        a, b = ln[0][1], ln[-1][1]
        far = [(v(s, t + (w if top else -w)), s) for s in _steps(a, b, ds)]
        if belt:
            far[-1] = (far[0][0], far[-1][1])
        net.zip(ln, far) if top else net.zip(far, ln)
    for row in boxes:
        rims += [(c, chamfer(c)) for c in row]
    return net, rims


def rim(c, ch, inset_s, inset_t, ds, dt):
    """The outline of a cell, moved inwards, as (s, t) counter-clockwise."""
    s0, s1, t0, t1, _k, cut = c
    s0, s1, t0, t1 = s0 + inset_s, s1 - inset_s, t0 + inset_t, t1 - inset_t
    if s1 <= s0 or t1 <= t0:
        return []
    cs, ct = min(ch[0], (s1 - s0) * 0.45), min(ch[1], (t1 - t0) * 0.45)
    pts = []
    for bit, a, b in ((1, (s0, t0 + ct), (s0 + cs, t0)), (2, (s1 - cs, t0), (s1, t0 + ct)), (4, (s1, t1 - ct), (s1 - cs, t1)), (8, (s0 + cs, t1), (s0, t1 - ct))):
        pts += [a, b] if cut & bit and cs else [{1: (s0, t0), 2: (s1, t0), 4: (s1, t1), 8: (s0, t1)}[bit]]
    out = []
    for p, q in zip(pts, pts[1:] + pts[:1]):
        n = max(1, math.ceil(max(abs(q[0] - p[0]) / ds, abs(q[1] - p[1]) / dt)))
        out += [(p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n) for i in range(n)]
    return out


def _round(c, w, h, rad, sheet, k=5):
    """A rounded rectangle around c (s, t), sizes in world units."""
    a, b = sheet.w, sheet.h
    rad = min(rad, w * 0.49, h * 0.49)
    out = []
    for x, y, q in ((w / 2 - rad, h / 2 - rad, 0), (-w / 2 + rad, h / 2 - rad, 1), (-w / 2 + rad, -h / 2 + rad, 2), (w / 2 - rad, -h / 2 + rad, 3)):
        for i in range(k + 1):
            g = math.pi / 2 * (q + i / k)
            out.append((c[0] + (x + rad * math.cos(g)) / a, c[1] + (y + rad * math.sin(g)) / b))
    return out


def _dense(ring, sheet, step):
    out = []
    for p, q in zip(ring, ring[1:] + ring[:1]):
        n = max(1, math.ceil(math.hypot((q[0] - p[0]) * sheet.w, (q[1] - p[1]) * sheet.h) / step))
        out += [(p[0] + (q[0] - p[0]) * i / n, p[1] + (q[1] - p[1]) * i / n) for i in range(n)]
    return out


class _Solid:
    """Closed pieces on the sheet, with the operand every face belongs to."""

    def __init__(self, sheet):
        self.sheet, self.co, self.faces, self.part = sheet, [], [], []

    def add(self, pts, faces, top, low, part):
        """A net of faces (counter-clockwise seen from outside) from height top down to low."""
        co, no = self.sheet.lay(pts)
        n, k = len(pts), len(self.co)
        self.co += (co + no * top).tolist() + (co + no * low).tolist()
        use = {}
        for f in faces:
            for a, b in zip(f, f[1:] + f[:1]):
                use[(a, b)] = use.get((a, b), 0) + 1
        for f in faces:
            self.faces += [[k + i for i in f], [k + n + i for i in reversed(f)]]
        for (a, b) in use:
            if (b, a) not in use:
                self.faces.append([k + a, k + n + a, k + n + b, k + b])
        self.part += [part] * (len(self.faces) - len(self.part))

    def ring(self, out, inn, top, low, part):
        n = len(out)
        self.add(out + inn, [[i, (i + 1) % n, n + (i + 1) % n, n + i] for i in range(n)], top, low, part)

    def patch(self, ring, top, low, part, step):
        """A filled outline, with points inside so that it can follow a curve."""
        from .facegrid import sheet as fill
        w, h = self.sheet.w, self.sheet.h
        flat = [Vector((s * w, t * h)) for s, t in ring]
        more, tris = fill([flat], (step * 2, step * 2))
        pts = flat + more
        self.add([(q.x / w, q.y / h) for q in pts], [list(t) for t in tris], top, low, part)


def build(target, where, p, surf=None):
    """(cutter mesh, bolt places, number of panels) or (None, why, 0)."""
    from .patternfill import _surface
    surf = surf or _surface(target, None, True)
    sheet = Sheet(where, surf)
    p = {**DEFAULTS, **p}
    rows = cells(sheet, p)
    gap, depth = p["gap"], p["depth"]
    step = max(min(sheet.w, sheet.h) / 30, gap * 2.5)
    small = min((c[1] - c[0]) * sheet.w for r in rows for c in r), min((r[0][3] - r[0][2]) * sheet.h for r in rows)
    if min(small) < gap * 4:
        return None, "the panels are too small for this gap: fewer rows or columns", 0
    net, rims = network(sheet, rows, gap, step)
    up = gap * 0.6
    sol = _Solid(sheet)
    sol.add(net.p, net.f, up, -depth, 0)
    ds, dt = step / sheet.w, step / sheet.h
    bolts = []
    for c, ch in rims:
        kind = c[4]
        sm, tm = (c[0] + c[1]) / 2, (c[2] + c[3]) / 2
        ks, kt = sheet.scale(sm % 1 if sheet.belt else sm, tm)
        w, h = (c[1] - c[0]) * ks, (c[3] - c[2]) * kt
        fw, fh = sheet.w / ks, sheet.h / kt              # local sizes, in the sheet's own units
        room = min(w, h)
        band = p["bolt"] * 2.4 if p["bolts"] else gap * 2
        if kind == 'SUNK':
            out = rim(c, ch, -gap * 0.3 / ks, -gap * 0.3 / kt, ds, dt)
            sol.patch(out, up * 0.8, -depth * 0.45, 1, step)
        if kind == 'HATCH' and room > band * 4 + gap * 6:
            a, b = (w - band * 2.4) * fw, (h - band * 2.4) * fh
            rad = room * 0.13
            o, i = _round((sm, tm), a, b, rad, sheet), _round((sm, tm), a - 2 * gap * fw, b - 2 * gap * fh, max(rad - gap, gap * 0.3), sheet)
            sol.ring(o, i, up, -depth, 0)
            long = a > b                                 # two latches on a long side
            for q in (-0.26, 0.26):
                at = (sm + q * a / sheet.w, tm - (b / 2 - gap * 3.2) / sheet.h) if long else (sm + (a / 2 - gap * 3.2) / sheet.w, tm + q * b / sheet.h)
                lw = min(room * 0.2, gap * 7)
                sol.patch(_round(at, lw if long else gap * 1.5, gap * 1.5 if long else lw, gap * 0.6, sheet), up, -depth * 0.8, 0, step)
        if kind == 'VENT' and room > band * 3 + gap * 8:
            a, b = (w - band * 3) * fw, (h - band * 3) * fh
            wide = a > b
            run, across = (a, b) if wide else (b, a)
            run = min(run, across * 2.2)
            n = max(3, min(9, int(run / (gap * 5.5))))
            for q in range(n):
                o = (q + 0.5) / n - 0.5
                at = (sm + o * run / sheet.w, tm) if wide else (sm, tm + o * run / sheet.h)
                sl = run / n * 0.42
                sol.patch(_dense(_round(at, sl if wide else across * 0.8, across * 0.8 if wide else sl, sl * 0.49, sheet), sheet, step), up, -depth * 1.6, 0, step)
        if p["bolts"] and room > band * 2.2 and kind != 'SUNK':
            ins = p["bolt"] * 1.35 + gap * 0.3
            r = rim(c, ch, ins / ks, ins / kt, 1e9, 1e9)
            for a, b in zip(r, r[1:] + r[:1]):
                n = max(1, round(math.hypot((b[0] - a[0]) * ks, (b[1] - a[1]) * kt) / p["space"]))
                bolts += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    me = bpy.data.meshes.new("Plating")
    me.from_pydata(sol.co, [], sol.faces)
    a = me.attributes.new(ST.PART, 'INT', 'FACE')
    a.data.foreach_set("value", np.array(sol.part, np.int32))
    me.attributes.new(ST.DEEP, 'INT', 'FACE')
    me.update()
    me["mk_ops"] = (1 + any(q == 1 for q in sol.part), 0)
    me["mk_depth"] = depth
    me["mk_low"] = depth * 2
    places = []
    if bolts:
        co, no = sheet.lay(bolts)
        co2, _n = sheet.lay([(s + 1e-3, t) for s, t in bolts])
        places = [(Vector(q), Vector(n), Vector(r) - Vector(q)) for q, n, r in zip(co.tolist(), no.tolist(), co2.tolist())]
    return me, places, sum(len(r) for r in rows)


def stored(cutter):
    try:
        d = json.loads(cutter.get(KEY, ""))
        return d["p"], d["where"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def apply(target, where, p, cutter=None):
    """Make the plating, or make it again. (cutter, message)."""
    from . import panellines as PL
    got = build(target, where, p)
    if got[0] is None:
        return None, got[1]
    me, places, n = got
    if len(target.data.materials) and target.data.materials[0] is not None:
        me.materials.append(target.data.materials[0])
    fresh = cutter is None
    if fresh:
        cutter = bpy.data.objects.new("Plating", me)
        for col in (target.users_collection or [bpy.context.scene.collection])[:1]:
            col.objects.link(cutter)
        cutter.matrix_world = target.matrix_world
        HS._style_cutter(cutter, target)
        cutter.hide_set(True)
    else:
        old, cutter.data = cutter.data, me
        if old.users == 0:
            bpy.data.meshes.remove(old)
    cutter[KEY] = json.dumps({"p": {k: p[k] for k in p if k in DEFAULTS}, "where": where})
    ST.set_modifier(target, cutter, 'DIFFERENCE', me["mk_ops"][0], 0, 'MANIFOLD')
    rv = bpy.data.objects.get(cutter.get("mako_bolts", ""))
    if places:
        places = _standing(target, cutter, places, p.get("bolt", DEFAULTS["bolt"]))
    if places:
        if rv is None:
            rv = bpy.data.objects.new("Plating Bolts", bpy.data.meshes.new("Plating Bolts"))
            for col in (target.users_collection or [bpy.context.scene.collection])[:1]:
                col.objects.link(rv)
            rv.parent = target
            rv.matrix_parent_inverse.identity()
            cutter["mako_bolts"] = rv.name
            rv["mako_bolts_of"] = cutter.name
        PL.rivet_mesh(rv, places, p.get("bolt", DEFAULTS["bolt"]), 'FLAT')
        mirror_like(rv, target)
        if not rv.data.materials and len(target.data.materials) and target.data.materials[0] is not None:
            rv.data.materials.append(target.data.materials[0])
    elif rv is not None:
        d = rv.data
        bpy.data.objects.remove(rv)
        bpy.data.meshes.remove(d)
    return cutter, f"{n} panels" + (f", {len(places)} bolts" if places else "")


def _standing(target, cutter, places, size):
    """Without the bolts that would hang over a hole, a gap or another cut."""
    from mathutils.bvhtree import BVHTree
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = target.evaluated_get(dg)
    me = ev.to_mesh()
    tree = BVHTree.FromPolygons([v.co.copy() for v in me.vertices], [tuple(f.vertices) for f in me.polygons]) if len(me.polygons) else None
    ev.to_mesh_clear()
    if tree is None:
        return places
    out = []
    for q, n, t in places:
        t = (t - n * t.dot(n)).normalized()
        b = n.cross(t)
        ok = True
        for d in (t, -t, b, -b):
            hit = tree.find_nearest(q + d * size * 0.55)
            if hit[0] is None or hit[3] > size * 0.16:
                ok = False
                break
        if ok:
            out.append((q, n, t))
    return out


def mirror_like(child, target):
    """What lies on a part with Symmetry gets it too."""
    m = HS.find_mirror(target)
    c = child.modifiers.get("Mako Symmetry")
    if m is None:
        if c is not None:
            child.modifiers.remove(c)
        return
    c = c or child.modifiers.new("Mako Symmetry", 'MIRROR')
    c.mirror_object = m.mirror_object or target
    c.use_mirror_merge = False
    for k in range(3):
        c.use_axis[k] = m.use_axis[k]


FIELDS = {          # the operator's and the step's
    "rows": (IntProperty, dict(name="Rows", default=3, min=1, max=40)),
    "cols": (IntProperty, dict(name="Columns", default=4, min=1, max=80)),
    "shift": (FloatProperty, dict(name="Shift", default=0.5, min=0.0, max=1.0, subtype='FACTOR', description="How far every second row is moved")),
    "uneven": (FloatProperty, dict(name="Uneven", default=0.35, min=0.0, max=1.0, subtype='FACTOR', description="Panels of different sizes")),
    "gap": (FloatProperty, dict(name="Gap", default=0.0, min=0.0, subtype='DISTANCE', precision=4, description="Width of the seams (0: from the size)")),
    "depth": (FloatProperty, dict(name="Depth", default=0.0, min=0.0, subtype='DISTANCE', precision=4, description="Depth of the seams (0: from the gap)")),
    "margin": (FloatProperty, dict(name="Margin", default=0.03, min=0.0, max=0.4, subtype='FACTOR', description="Distance to the border of the selection")),
    "cut": (FloatProperty, dict(name="Cut Corners", default=0.25, min=0.0, max=1.0, subtype='FACTOR', description="Share of panels with a corner cut off")),
    "sunk": (FloatProperty, dict(name="Deeper", default=0.2, min=0.0, max=1.0, subtype='FACTOR', description="Share of panels that lie a little lower")),
    "hatch": (FloatProperty, dict(name="Hatches", default=0.15, min=0.0, max=1.0, subtype='FACTOR', description="Share of panels with a door and two latches")),
    "vent": (FloatProperty, dict(name="Slots", default=0.1, min=0.0, max=1.0, subtype='FACTOR', description="Share of panels with a row of slots")),
    "bolts": (BoolProperty, dict(name="Bolts", default=True)),
    "bolt": (FloatProperty, dict(name="Bolt Size", default=0.0, min=0.0, subtype='DISTANCE', precision=4, description="0: from the gap")),
    "space": (FloatProperty, dict(name="Bolt Spacing", default=0.0, min=0.0, subtype='DISTANCE', precision=4, description="0: from the bolt")),
    "seed": (IntProperty, dict(name="Layout", default=1, min=0, description="Another arrangement")),
}


class MODPRO_OT_plating(bpy.types.Operator):
    """Cover the selected faces with panels: shifted rows, some deeper, some hatches or slots, with bolts along their edges.
    One cut and one History step, whatever the number. Select faces that go all the way round for a belt"""
    bl_idname = "modpro.plating"
    bl_label = "Plating"
    bl_options = {'REGISTER', 'UNDO'}

    rows: FIELDS["rows"][0](**FIELDS["rows"][1])
    cols: FIELDS["cols"][0](**FIELDS["cols"][1])
    shift: FIELDS["shift"][0](**FIELDS["shift"][1])
    uneven: FIELDS["uneven"][0](**FIELDS["uneven"][1])
    gap: FIELDS["gap"][0](**FIELDS["gap"][1])
    depth: FIELDS["depth"][0](**FIELDS["depth"][1])
    margin: FIELDS["margin"][0](**FIELDS["margin"][1])
    cut: FIELDS["cut"][0](**FIELDS["cut"][1])
    sunk: FIELDS["sunk"][0](**FIELDS["sunk"][1])
    hatch: FIELDS["hatch"][0](**FIELDS["hatch"][1])
    vent: FIELDS["vent"][0](**FIELDS["vent"][1])
    bolts: FIELDS["bolts"][0](**FIELDS["bolts"][1])
    bolt: FIELDS["bolt"][0](**FIELDS["bolt"][1])
    space: FIELDS["space"][0](**FIELDS["space"][1])
    seed: FIELDS["seed"][0](**FIELDS["seed"][1])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        o = context.active_object
        where = read(o)
        if isinstance(where, str):
            self.report({'WARNING'}, "Plating: " + where)
            return {'CANCELLED'}
        if o.mode == 'EDIT':
            bpy.ops.object.mode_set(mode='OBJECT')
        from .patternfill import _surface
        sh = Sheet(where, _surface(o, None, True))
        cell = min(sh.h / self.rows, sh.w / self.cols)
        gap = self.gap or min(cell * 0.03, max(o.dimensions) * 0.004)
        p = {k: getattr(self, k) for k in DEFAULTS}
        p.update(gap=gap, depth=self.depth or gap * 1.2, bolt=self.bolt or gap * 1.5)
        p["space"] = self.space or p["bolt"] * 6
        c, msg = apply(o, where, p)
        self.report({'INFO'} if c else {'WARNING'}, "Plating: " + msg)
        return {'FINISHED'} if c else {'CANCELLED'}


def register():
    bpy.utils.register_class(MODPRO_OT_plating)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_plating)
