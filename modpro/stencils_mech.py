# Mako Mesh — Detail shapes, third catalog: screws, tubes, connectors and mechanisms with solids that stand in the cut
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite.
"""Same conventions as detailshapes.py: a cell of size 1 around 0, build3(key, gap, width, corner) gives (variants,
thinnest part, thinnest wall). A piece is (ring function of grow, depth factor[, island function or None[, opts]]);
opts with "add" makes it a solid that is put in after the cutting, from a depth factor up to a height.
Heights in this file are in cell units above (+) or below (-) the surface, at the normal depth of 0.06.
C3: the catalog entries."""
import math

from mathutils import Vector

from . import detailshapes as DS


V = Vector
rect, turned, offset_ring = DS.rect, DS.turned, DS.offset_ring
pi, tau = math.pi, math.tau
DEPTH = 0.06


# ---------------------------------------------------------------- outlines: functions of grow
def ngon(n, r, rot=0.0, c=(0, 0)):
    """A circle or polygon with exactly n points."""
    return [V((c[0] + math.cos(rot + tau * k / n) * r, c[1] + math.sin(rot + tau * k / n) * r)) for k in range(n)]


def round_ring(ring, r, seg=8, grow=0.0, least=2e-3):
    """Rounded corners with seg steps each, whatever the detail setting of the catalog is."""
    return DS.round_ring(ring, r, max(1, seg // DS.DETAIL), grow=grow, least=least)


def paired(make, hole):
    """An outline and the hole in it, both read along the same rays from the middle of the hole, so that they have the
    same points and the rim between them is a clean strip."""
    a, b = make(0.0), hole(0.0)
    c = sum(b, V((0, 0))) / len(b)
    def spread(ring):
        return [math.atan2(p.y - c.y, p.x - c.x) % tau for p in ring]
    rays = []
    for t in sorted(spread(a) + spread(b)):
        if not rays or t - rays[-1] > 4e-3:
            rays.append(t)
    if rays[0] + tau - rays[-1] < 4e-3:
        rays.pop()

    def read(ring):
        an = spread(ring)
        k = min(range(len(ring)), key=an.__getitem__)
        ring, an = ring[k:] + ring[:k], an[k:] + an[:k]
        ring, an = [ring[-1]] + ring + [ring[0]], [an[-1] - tau] + an + [an[0] + tau]
        out, i = [], 0
        for t in rays:
            while i < len(an) - 2 and an[i + 1] < t:
                i += 1
            p, q, d = ring[i] - c, ring[i + 1] - ring[i], V((math.cos(t), math.sin(t)))
            den = q.x * d.y - q.y * d.x
            x = min(max((p.y * d.x - p.x * d.y) / den, 0.0), 1.0) if abs(den) > 1e-12 else 0.0
            out.append(c + p + q * x)
        return out
    return (lambda g: read(make(g))), (lambda g: read(hole(g)))


def lim(g, m):
    """Grow, but never shrink a part of half width m past the point where its outline would fold."""
    return max(g, -0.7 * m)


def disc(r, c=(0, 0), n=72):
    return lambda g: ngon(n, r + lim(g, r), 0, c)


def poly(ring, rad=0.012, m=None, seg=8):
    """A polygon with rounded corners; m = half of its narrowest part."""
    ring = [V(p) for p in ring]
    if m is None:
        xs, ys = [p.x for p in ring], [p.y for p in ring]
        m = min(max(xs) - min(xs), max(ys) - min(ys)) / 2
    return lambda g: round_ring(offset_ring(ring, lim(g, m)), rad, seg, grow=lim(g, m), least=2e-3)


def box(w, h, c=(0, 0), rad=0.015, a=0.0):
    return poly(turned(rect(w, h), a, c), rad, min(w, h) / 2)


def hexa(r, rot=0.0, c=(0, 0), rad=0.014):
    return poly(ngon(6, r, rot, c), rad, r * 0.8)


def slot(length, t, a=0.0, c=(0, 0)):
    """A bar with full round ends."""
    ends = [V((math.cos(a), math.sin(a))) * (s * (length - t) / 2) + V(c) for s in (-1, 1)]
    return lambda g: sweep(ends, t / 2 + lim(g, t / 2))


def wavy(r, n, amp, c=(0, 0), rot=0.0, per=8):
    """A disc with n soft lobes: a knurl, or a star drive."""
    k = n * per
    def make(g):
        q = lim(g, r - amp)
        return [V((c[0] + math.cos(t) * s, c[1] + math.sin(t) * s)) for t, s in
                ((tau * i / k, r + q + amp * math.cos(n * (tau * i / k - rot))) for i in range(k))]
    return make


def band(r0, r1, a0, a1, rad=0.01, c=(0, 0)):
    """A piece of a ring between two angles."""
    n = max(6, int(abs(a1 - a0) / (pi / 2) * 20))
    def make(g):
        g = lim(g, min(r1 - r0, (a1 - a0) * (r0 + r1) / 2) / 2)
        p, q, out = r0 - g, r1 + g, []
        e0, e1 = g / p, g / q
        k = min(rad, (q - p) * 0.45)
        # corner arcs in (angle, radius): the quarter turns keep the ends round
        for r, e, s, t0 in ((q, e1, -1, 1), (p, e0, 1, -1)):
            lo, hi = a0 - e + k / r, a1 + e - k / r
            arc = [(lo + (hi - lo) * i / n, r) for i in range(n + 1)]
            c0 = [(lo - math.sin(u) * k / r, r + s * k * (1 - math.cos(u))) for u in (pi / 2 * j / 6 for j in range(6, 0, -1))]
            c1 = [(hi + math.sin(u) * k / r, r + s * k * (1 - math.cos(u))) for u in (pi / 2 * j / 6 for j in range(1, 7))]
            run = c0 + arc + c1
            out += run if t0 > 0 else run[::-1]
        return [V((c[0] + math.cos(t) * r, c[1] + math.sin(t) * r)) for t, r in out]
    return make


# ---------------------------------------------------------------- centre lines
def route(points, r=0.1, n=14):
    """A centre line: straight runs joined by round bends of radius r (n points per quarter turn)."""
    P = [V(p) for p in points]
    out = [P[0]]
    for i in range(1, len(P) - 1):
        a, p, b = P[i - 1], P[i], P[i + 1]
        u, v = (p - a).normalized(), (b - p).normalized()
        turn = math.atan2(u.x * v.y - u.y * v.x, u.dot(v))
        t, s = r * math.tan(abs(turn) / 2), 1 if turn > 0 else -1
        q = p - u * t
        c = q + V((-u.y, u.x)) * (r * s)
        k = max(4, int(math.ceil(abs(turn) / (pi / 2) * n)))
        d = q - c
        out += [c + V((d.x * math.cos(h) - d.y * math.sin(h), d.x * math.sin(h) + d.y * math.cos(h)))
                for h in (turn * j / k for j in range(k + 1))]
    return out + [P[-1]]


def arc(r, a0, a1, c=(0, 0), n=16):
    k = max(8, int(abs(a1 - a0) / (pi / 2) * n))
    return [V((c[0] + math.cos(t) * r, c[1] + math.sin(t) * r)) for t in (a0 + (a1 - a0) * j / k for j in range(k + 1))]


def _tangents(line):
    """Direction in every point; on a fillet the mean of its two chords, so both sides stay true arcs."""
    out = []
    for i, p in enumerate(line):
        d0 = (p - line[i - 1]) if i else None
        d1 = (line[i + 1] - p) if i < len(line) - 1 else None
        if d0 is None or d1 is None:
            out.append((d1 or d0).normalized())
            continue
        # a long straight run meets short arc chords: the tangent there is the straight run's own direction
        l0, l1 = d0.length, d1.length
        u, v = d0 / l0, d1 / l1
        out.append(u if l0 > 1.6 * l1 else v if l1 > 1.6 * l0 else (u + v).normalized())
    return out


def sweep(line, h, seg=18):
    """The closed outline around a centre line, half width h, with full round ends."""
    T = _tangents(line)
    nrm = [V((-t.y, t.x)) for t in T]
    right = [p - n * h for p, n in zip(line, nrm)]
    left = [p + n * h for p, n in zip(line, nrm)]
    def cap(p, n, s):
        t = V((n.y, -n.x)) * s
        return [p + (n * (-math.cos(u) * s) + t * math.sin(u)) * h for u in (pi * j / seg for j in range(1, seg))]
    return right + cap(line[-1], nrm[-1], 1) + left[::-1] + cap(line[0], nrm[0], -1)


def ribbon(line, h, r=0.0, over=0.0, seg=10):
    """The same with square ends; r rounds their corners, over pushes the ends out."""
    T = _tangents(line)
    N = [V((-t.y, t.x)) for t in T]
    if r <= 0:
        return [p - n * h for p, n in zip(line, N)] + [p + n * h for p, n in reversed(list(zip(line, N)))]
    def corner(p, t, n, a0):                     # t points out of the end, n to the left of t
        m = p + t * (over - r) + n * ((h - r) * (-1 if a0 < 0 else 1))
        return [m + (t * math.cos(u) + n * math.sin(u)) * r for u in (a0 + pi / 2 * i / seg for i in range(seg + 1))]
    a, b = line[0], line[-1]
    return [p - n * h for p, n in zip(line[1:-1], N[1:-1])] + corner(b, T[-1], N[-1], -pi / 2) + corner(b, T[-1], N[-1], 0.0) + \
        [p + n * h for p, n in reversed(list(zip(line[1:-1], N[1:-1])))] + corner(a, -T[0], -N[0], -pi / 2) + corner(a, -T[0], -N[0], 0.0)


def spot(line, s):
    """(point, angle) at the part s (0 to 1) of a centre line's length."""
    d = [(b - a).length for a, b in zip(line, line[1:])]
    left = s * sum(d)
    for a, b, q in zip(line, line[1:], d):
        if left <= q + 1e-9:
            return a + (b - a) * (left / q), math.atan2(b.y - a.y, b.x - a.x)
        left -= q
    return line[-1], math.atan2(*(line[-1] - line[-2]).yx)


# ---------------------------------------------------------------- pieces
def cut(make, k=1.0):
    return make, k


def _opts(z, k, prof, w):
    o = {"add": True, "from": -(k + 0.3), "to": 0.0 if z >= 0 else z / DEPTH, "h": z if z >= 0 else 0.0, "prof": prof}
    if w:
        o["w"] = w
    return o


def solid(make, z, k=1.0, hole=None, wall=None):
    """A block up to z with a small rounded lip, standing on a floor of depth k; hole = an outline left open in it."""
    if hole is None:
        return make, 1.0, None, _opts(z, k, 'FLAT', 0)
    q = (wall or 0.1) / 2
    a, b = paired(make, hole)
    return (lambda g: a(lim(g, q))), 1.0, (lambda g: b(-lim(g, q))), _opts(z, k, 'FLAT', 0)


def tube(line, w, z, k=1.0, flat=True):
    """A pipe along a centre line. flat: cut square at the line's ends (for pipes that run into a wall or a sleeve);
    otherwise it closes with round ends, half a width past them."""
    if flat:
        return (lambda g: ribbon(line, w / 2 + g)), 1.0, None, _opts(z, k, 'TUBE', w)
    return (lambda g: sweep(line, w / 2 + g)), 1.0, None, _opts(z, k, 'TUBE', w)


def crown(g, w):
    """How far up the half round of a TUBE of width w this outline is: 0 at its widest, 1 at the top."""
    return min(max(-g / (0.48 * w), 0.0), 1.0)


def torus(r, w, z, k=1.0, c=(0, 0), n=96):
    """A round bar bent to a ring: r is the middle of the bar."""
    return (lambda g: ngon(n, r + w / 2 + g, 0, c)), 1.0, (lambda g: ngon(n, r - w / 2 - g, 0, c)), _opts(z, k, 'TUBE', w)


def dome(r, hgt, z, k=1.0, c=(0, 0), top=0.0, hole=None, n=72):
    """A polished dome, hgt high, that closes to the radius top; hole = a drive left open in it."""
    w = 2 * hgt
    def make(g):
        return ngon(n, r + max(g, 0.0) - (r - max(top, r * 0.01)) * crown(g, w), 0, c)
    isl = None
    if hole is not None:
        def isl(g):
            return hole(-max(g, 0.0) + 0.006 * crown(g, w) ** 3)
        make, isl = paired(make, isl)
    return make, 1.0, isl, _opts(z, k, 'TUBE', w)


def collar(c, a, along, w, z, k=1.0, flat=0.0, lean=0.0):
    """A band around a pipe of direction a: half round across (w wide), straight along it. flat > 0 gives a hexagon nut
    instead of a round band; lean slants it, like the turn of a spring."""
    u, v = V((math.cos(a), math.sin(a))), V((-math.sin(a), math.cos(a)))
    c = V(c)
    def make(g):
        t = crown(g, w)
        y = (w / 2 + g) if g > 0 or not flat else w / 2 * (1 - (1 - flat) * math.sqrt(max(1 - (1 - t) ** 2, 0.0)))
        y = max(y, 0.01 * w)
        x = along / 2 + (g if g > 0 else -min(0.006, along * 0.16) * t ** 2)
        return [c + u * (p * x + q * y * lean) + v * (q * y) for p, q in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    return make, 1.0, None, _opts(z, k, 'TUBE', w)


def nut(c, a, along, w, z, k=1.0):
    return collar(c, a, along, w, z, k, flat=0.52)


def rivet(c, r, z, k=1.0, hgt=None):
    return dome(r, hgt or r * 0.6, z, k, c)


def capscrew(c, r, z, k=1.0, turn=0.0):
    """A small socket head."""
    return solid(disc(r, c), z, k, hexa(r * 0.52, turn, c, 0.004), r * 0.45)


def hexhead(c, r, z, k=1.0, turn=0.0):
    """A small hex head on its washer."""
    return [solid(disc(r * 1.28, c), z - r * 0.55, k), solid(hexa(r, turn, c, 0.006), z - 0.004, k),
            solid(disc(r * 0.76, c), z + 0.004, k)]


def saddle(c, a, w, z, k=1.0, along=0.07, ear=0.06):
    """A clamp over a pipe: a band and two ears with rivets."""
    v, c = V((-math.sin(a), math.cos(a))), V(c)
    big = w + 0.03
    low = -k * DEPTH + 0.022
    q = big / 2 + ear * 0.5
    return [solid(slot(big + 2 * ear + 0.01, along * 0.92, a + pi / 2, c), low, k), collar(c, a, along, big, z + 0.015, k)] + \
        [rivet(c + v * (s * q), 0.021, low + 0.016, k) for s in (-1, 1)]


def port(c, r, z, k=1.0):
    """A bolted seat a pipe runs into: a disc and its raised lip."""
    return [solid(disc(r, c), z - 0.062, k), torus(r * 0.74, r * 0.34, z, k, c, 72)]


def ring_of(n, r, a0=0.0, c=(0, 0)):
    return [(c[0] + math.cos(a0 + tau * i / n) * r, c[1] + math.sin(a0 + tau * i / n) * r) for i in range(n)]


FOUR = [(-1, -1), (1, -1), (1, 1), (-1, 1)]


# ---------------------------------------------------------------- the catalog
C3 = {}
_MAKE = {}


def _shape(key, name, tip, family, thin=0.04, wall=0.04):
    def keep(f):
        C3[key] = (name, tip, family, 'SQUARE', 1, False)
        _MAKE[key] = (f, thin, wall)
        return f
    return keep


# ---- screws
@_shape('CAPSCREW', "Cap Screw", "A knurled socket head standing in its counterbore", "Screws", 0.08, 0.1)
def _f(s):
    return [cut(disc(0.47, n=96), 1.7), solid(disc(0.425, n=96), -0.08, 1.7),
            solid(wavy(0.35, 32, 0.006, per=6), -0.008, 1.7, hexa(0.185), 0.16),
            solid(disc(0.325, n=96), 0.0, 1.7, hexa(0.185), 0.13)]


@_shape('BUTTONHEAD', "Button Head", "A low polished dome with a hex key hole", "Screws", 0.06, 0.1)
def _f(s):
    return [cut(disc(0.47, n=96), 1.2), dome(0.4, 0.07, 0.03, 1.2, top=0.184, hole=hexa(0.17), n=96)]


@_shape('CUPWASHER', "Countersunk Screw", "A flush cross-head screw in a polished cup washer", "Screws", 0.05, 0.05)
def _f(s):
    def cross(g):
        q = lim(-g, 0.04)
        ring = [V(p) for p in ((0.048, -0.21), (0.048, -0.048), (0.21, -0.048), (0.21, 0.048), (0.048, 0.048), (0.048, 0.21),
                               (-0.048, 0.21), (-0.048, 0.048), (-0.21, 0.048), (-0.21, -0.048), (-0.048, -0.048), (-0.048, -0.21))]
        return round_ring(offset_ring(ring, -q), 0.014, 8, grow=-q, least=2e-3)
    return [cut(disc(0.465, n=96), 1.3), torus(0.395, 0.105, 0.03, 1.3),
            solid(disc(0.325, n=96), -0.012, 1.3, lambda g: cross(g), 0.12)]


@_shape('HEXBOLT', "Hex Bolt", "A hex head on its washer, in a round seat", "Screws", 0.05, 0.04)
def _f(s):
    return [cut(disc(0.47, n=96), 1.0), solid(disc(0.425, n=96), -0.032, 1.0), solid(hexa(0.34, pi / 6, rad=0.02), 0.042),
            solid(disc(0.272, n=96), 0.052)]


@_shape('FLANGEBOLT', "Flange Bolt", "A hex head that flares out to a polished flange", "Screws", 0.05, 0.04)
def _f(s):
    return [cut(disc(0.48, n=96), 0.8), dome(0.445, 0.05, 0.012, 0.8, top=0.28, n=96),
            solid(hexa(0.3, 0, rad=0.018), 0.07, 0.8, disc(0.19), 0.1), solid(disc(0.2), 0.045, 0.8)]


@_shape('STARDRIVE', "Star Drive", "A pan head with a six-lobe drive and its security pin", "Screws", 0.05, 0.04)
def _f(s):
    return [cut(disc(0.47, n=96), 1.5), dome(0.405, 0.06, 0.012, 1.5, top=0.226, hole=wavy(0.18, 6, 0.032, per=16), n=96),
            dome(0.05, 0.02, -0.025, 1.5)]


@_shape('TRIDRIVE', "Tri-Drive", "A flat head with three offset wings", "Screws", 0.05, 0.04)
def _f(s):
    def wings(g):                                 # three arms, each set off to one side of the middle
        q, out = lim(g, 0.032), []
        for i in range(3):
            a = tau * i / 3
            out += turned([V(p) for p in ((0.055, -0.065), (0.265, -0.065), (0.265, 0.005))], a) + \
                turned([V((0.02, 0.005))], a)
        return round_ring(offset_ring(out, q), 0.012, 8, grow=q, least=2e-3)
    return [cut(disc(0.47, n=96), 1.4), solid(disc(0.43, n=96), -0.06, 1.4), solid(disc(0.385, n=96), 0.0, 1.4, wings, 0.1)]


@_shape('THUMBSCREW', "Thumb Screw", "A knurled knob with a wide coin slot", "Screws", 0.06, 0.04)
def _f(s):
    def half(a):
        def make(g):
            q, r, n = lim(g, 0.1), 0.335, 84
            y = 0.045 - q
            b = math.asin(y / (r + q))
            return turned([V((math.cos(t) * (r + q), math.sin(t) * (r + q))) for t in
                           (b + (pi - 2 * b) * i / n for i in range(n + 1))], a)
        return make
    return [cut(disc(0.48, n=96), 0.9), solid(wavy(0.41, 32, 0.012, per=6), 0.022, 0.9), solid(half(pi / 4), 0.065, 0.9),
            solid(half(5 * pi / 4), 0.065, 0.9)]


@_shape('CAPNUT', "Cap Nut", "An acorn nut with a polished dome", "Screws", 0.05, 0.04)
def _f(s):
    return [cut(disc(0.47, n=96), 1.0), solid(disc(0.42, n=96), -0.03), solid(hexa(0.34, 0, rad=0.02), 0.03),
            solid(disc(0.272, n=96), 0.04), dome(0.24, 0.1, 0.135, n=96)]


@_shape('CASTLENUT', "Castle Nut", "A slotted nut locked by a split pin", "Screws", 0.035, 0.03)
def _f(s):
    g0 = 0.036 / 0.235
    return [cut(disc(0.47, n=96), 1.0), solid(disc(0.425, n=96), -0.032), solid(hexa(0.345, pi / 6, rad=0.02), 0.012)] + \
        [solid(band(0.175, 0.29, pi / 3 * i + g0, pi / 3 * (i + 1) - g0), 0.066) for i in range(6)] + \
        [dome(0.14, 0.03, 0.058, top=0.09), tube([V((-0.36, 0)), V((0.34, 0))], 0.042, 0.052), rivet((-0.36, 0), 0.042, 0.062, hgt=0.04)]


@_shape('RIVETROW', "Rivet Rows", "Two staggered rows of round rivets on a lap strip", "Screws", 0.05, 0.03)
def _f(s):
    return [cut(box(0.96, 0.36, rad=0.03), 0.7), solid(box(0.9, 0.3, rad=0.02), -0.008, 0.7)] + \
        [rivet((x, 0.07), 0.042, 0.024, 0.7) for x in (-0.36, -0.18, 0, 0.18, 0.36)] + \
        [rivet((x, -0.07), 0.042, 0.024, 0.7) for x in (-0.27, -0.09, 0.09, 0.27)]


@_shape('CAPTIVE', "Captive Screw", "A spring-loaded panel screw in its riveted housing", "Screws", 0.04, 0.04)
def _f(s):
    plate = [V(p) for p in ((-0.42, -0.1), (-0.2, -0.24), (0.2, -0.24), (0.42, -0.1), (0.42, 0.1), (0.2, 0.24), (-0.2, 0.24), (-0.42, 0.1))]
    return [cut(poly(offset_ring(plate, 0.035), 0.07), 0.8), solid(poly(plate, 0.06), -0.01, 0.8),
            solid(disc(0.225, n=96), 0.03, 0.8, disc(0.18), 0.05), solid(wavy(0.155, 24, 0.005, per=6), 0.046, 0.8, slot(0.23, 0.04, pi / 5), 0.06),
            solid(disc(0.14), 0.056, 0.8, slot(0.23, 0.04, pi / 5), 0.05),
            solid(disc(0.13), 0.022, 0.8), rivet((-0.34, 0), 0.04, 0.014, 0.8), rivet((0.34, 0), 0.04, 0.014, 0.8)]


@_shape('SLOTPLATE', "Slotted Plate", "A screw and washer clamped on an adjusting slot", "Screws", 0.05, 0.05)
def _f(s):
    return [cut(box(0.96, 0.46, rad=0.08), 0.9), solid(box(0.89, 0.39, rad=0.055), -0.012, 1.7, slot(0.68, 0.15), 0.1),
            cut(slot(0.72, 0.19), 1.7), solid(disc(0.158, (-0.15, 0)), 0.008, 1.7),
            solid(disc(0.118, (-0.15, 0)), 0.066, 1.7, hexa(0.062, 0.3, (-0.15, 0), 0.006), 0.05),
            solid(disc(0.07, (-0.15, 0)), 0.03, 1.7)]


@_shape('SCREWTAB', "Screw Tab", "Two button screws on a raised tab", "Screws", 0.05, 0.03)
def _f(s):
    out = [cut(slot(0.97, 0.43), 0.9), solid(slot(0.9, 0.36), 0.008, 0.9), solid(slot(0.17, 0.05, pi / 2), 0.024, 0.9)]
    for x in (-0.27, 0.27):
        out += [solid(disc(0.135, (x, 0)), 0.02, 0.9), dome(0.115, 0.035, 0.056, 0.9, (x, 0), 0.066, hexa(0.05, 0.3 if x < 0 else 0.9, (x, 0), 0.006)),
                solid(disc(0.053, (x, 0)), 0.03, 0.9)]
    return out


@_shape('DRAINPLUG', "Plug", "A sealed plug with a square key and its O-ring", "Screws", 0.05, 0.04)
def _f(s):
    return [cut(disc(0.48, n=96), 1.5), torus(0.42, 0.085, -0.018, 1.5), solid(disc(0.36, n=96), 0.0, 1.5),
            solid(disc(0.27, n=96), 0.018, 1.5), solid(box(0.27, 0.27, rad=0.035, a=pi / 4), 0.085, 1.5)]


# ---- tubes
@_shape('PIPERUN', "Pipe Run", "One pipe in a channel, held by two clamps", "Tubes", 0.06, 0.04)
def _f(s):
    k, w, z = 1.7, 0.125, -0.014
    return [cut(box(0.94, 0.34, rad=0.07), k), tube([V((-0.49, 0)), V((0.49, 0))], w, z, k)] + \
        [q for x in (-0.17, 0.17) for q in saddle((x, 0), 0, w, z, k, 0.085, 0.055)] + \
        [nut((t * 0.37, 0), 0, 0.085, 0.18, z + 0.024, k) for t in (-1, 1)] + [collar((t * 0.425, 0), 0, 0.045, 0.215, z + 0.036, k) for t in (-1, 1)]


@_shape('PIPEDUO', "Twin Pipes", "Two pipes under three bolted bars", "Tubes", 0.05, 0.04)
def _f(s):
    k, w, z, out = 1.7, 0.11, -0.014, []
    for y in (-0.085, 0.085):
        out += [tube([V((-0.49, y)), V((0.49, y))], w, z, k)] + [collar((t * 0.425, y), 0, 0.045, 0.15, z + 0.02, k) for t in (-1, 1)]
    for x in (-0.28, 0, 0.28):
        out += [solid(slot(0.4, 0.09, pi / 2, (x, 0)), 0.022, k), capscrew((x, 0), 0.033, 0.046, k, 0.4)]
    return [cut(box(0.94, 0.44, rad=0.05), k)] + out


@_shape('PIPETRIO', "Triple Pipes", "Three pipes of different sizes through one block", "Tubes", 0.04, 0.03)
def _f(s):
    k, out = 1.9, []
    for y, w in ((-0.15, 0.13), (0.02, 0.09), (0.15, 0.06)):
        z = -0.014 - (0.13 - w) * 0.15
        out += [tube([V((-0.49, y)), V((0.49, y))], w, z, k)] + [nut((t * 0.38, y), 0, 0.07, w + 0.035, z + 0.016, k) for t in (-1, 1)]
    return [cut(box(0.94, 0.56, rad=0.05), k)] + out + [solid(box(0.24, 0.5, rad=0.03), 0.03, k), solid(box(0.17, 0.3, (0, -0.01), rad=0.02), 0.042, k)] + \
        [capscrew((x, y), 0.03, 0.05, k, 0.2) for x in (-0.075, 0.075) for y in (-0.205, 0.205)]


@_shape('PIPESBEND', "S Bend", "A pipe that swings across its channel between two ports", "Tubes", 0.06, 0.04)
def _f(s):
    k, w, z = 1.4, 0.11, 0.004
    line = route([(-0.35, -0.22), (0, -0.22), (0, 0.22), (0.35, 0.22)], 0.16, 20)
    e = ((-0.35, -0.22), (0.35, 0.22))
    return [cut(lambda g: sweep(line, 0.125 + g, 32), k), tube(line, w, z, k, False)] + [q for c in e for q in port(c, 0.1, 0.022, k)] + \
        [nut((-0.215, -0.22), 0, 0.06, 0.15, z + 0.018, k), nut((0.215, 0.22), 0, 0.06, 0.15, z + 0.018, k)]


@_shape('PIPEUBEND', "U Bend", "A return bend that comes out of a bolted block", "Tubes", 0.06, 0.04)
def _f(s):
    k, w, z = 1.4, 0.12, 0.006
    line = [V((-0.34, -0.17))] + arc(0.17, -pi / 2, pi / 2, (0.16, 0), 24) + [V((-0.34, 0.17))]
    def pan(g):
        r = 0.27 + g
        return [V((-0.41, -r))] + [V((0.16 + math.cos(t) * r, math.sin(t) * r)) for t in (-pi / 2 + pi * i / 48 for i in range(49))] + \
            [V((-0.41, r))] + [V((-0.41 + math.cos(t) * (0.05 + g), y * 0.22 + math.sin(t) * (0.05 + g))) for y, t0 in ((1, pi / 2), (-1, pi))
                                for t in (t0 + pi / 2 * i / 12 for i in range(1 if y > 0 else 0, 13 if y > 0 else 12))]
    return [cut(pan, k), tube(line, w, z, k)] + [nut((-0.19, y), 0, 0.07, 0.165, z + 0.02, k) for y in (-0.17, 0.17)] + \
        [solid(box(0.16, 0.47, (-0.335, 0), 0.025), 0.045, k)] + [capscrew((-0.335, y), 0.04, 0.068, k, 0.3) for y in (-0.17, 0, 0.17)] + \
        saddle((0.1, 0.17), 0, w, z, k, 0.06, 0.03)[1:2] + saddle((0.1, -0.17), 0, w, z, k, 0.06, 0.03)[1:2]


@_shape('PIPEPORT', "Pipe to Port", "An elbow that runs into a bolted round port", "Tubes", 0.06, 0.04)
def _f(s):
    k, w, z = 1.7, 0.13, -0.014
    line = route([(-0.49, 0.27), (0.17, 0.27), (0.17, -0.2)], 0.15, 24)
    c = (0.17, -0.2)
    return [cut(lambda g: sweep([V((-0.365, 0.27))] + line[1:-1] + [V((0.17, -0.19))], 0.12 + g, 32), k), cut(disc(0.28, c, 96), k * 0.72),
            solid(disc(0.245, c, 96), 0.002, k), torus(0.105, 0.06, 0.05, k, c, 72), tube(line, w, z, k),
            nut((0.17, 0.088), -pi / 2, 0.065, 0.18, z + 0.03, k), collar((-0.4, 0.27), 0, 0.05, 0.2, z + 0.03, k),
            nut((-0.325, 0.27), 0, 0.08, 0.175, z + 0.022, k)] + [rivet(p, 0.03, 0.024, k) for p in ring_of(6, 0.195, 0, c) if abs(p[0] - 0.17) > 0.02 or p[1] < -0.2] \
        + [dome(0.07, 0.03, 0.036, k, c)]


@_shape('PIPEBAY', "Pipe Bay", "Pipes that cross an open bay and go back into the part", "Tubes", 0.04, 0.04)
def _f(s):
    k = 2.0
    out = [cut(poly([(-0.46, -0.27), (-0.39, -0.34), (0.39, -0.34), (0.46, -0.27), (0.46, 0.27), (0.39, 0.34), (-0.39, 0.34), (-0.46, 0.27)], 0.02), k)]
    for x, w in ((-0.29, 0.16), (-0.08, 0.09), (0.05, 0.09)):
        out += [tube([V((x, -0.44)), V((x, 0.44))], w, -0.012, k)] + [collar((x, y), pi / 2, 0.04, w + 0.03, -0.002, k) for y in (-0.315, 0.315)]
    line = route([(0.2, -0.44), (0.2, -0.02), (0.33, 0.11), (0.33, 0.44)], 0.1, 20)
    return out + [tube(line, 0.09, -0.012, k), collar((0.2, -0.315), pi / 2, 0.04, 0.12, -0.002, k), collar((0.33, 0.315), pi / 2, 0.04, 0.12, -0.002, k),
                  solid(slot(0.27, 0.07, 0, (-0.015, 0.19)), 0.01, k), capscrew((-0.015, 0.19), 0.027, 0.028, k)]


@_shape('RIBHOSE', "Ribbed Hose", "A flexible ribbed hose between two sleeves", "Tubes", 0.03, 0.04)
def _f(s):
    k, w, z = 1.7, 0.12, -0.014
    line = route([(-0.49, 0.18), (-0.06, 0.18), (0.1, -0.18), (0.49, -0.18)], 0.24, 32)
    short = [V((-0.37, 0.18))] + line[1:-1] + [V((0.37, -0.18))]
    out = [cut(lambda g: sweep(short, 0.115 + g, 32), k), tube(line, w, z, k)]
    n = 17
    for i in range(n):
        p, a = spot(line, 0.24 + 0.52 * i / (n - 1))
        out.append(collar(p, a, 0.02, w + 0.042, z + 0.021, k))
    for s0, s1 in ((0.045, 0.145), (0.955, 0.855)):
        (p, a), (q, _b) = spot(line, s0), spot(line, s1)
        out += [collar(p.lerp(q, 0.55), a, 0.13, w + 0.055, z + 0.03, k), collar(p.lerp(q, 0.06), a, 0.045, w + 0.085, z + 0.045, k)]
    return out


@_shape('CABLETIES', "Cable Bundle", "Five cables held together by three ties", "Tubes", 0.04, 0.03)
def _f(s):
    k, out = 1.6, []
    mid = route([(-0.49, -0.1), (-0.1, -0.1), (0.1, 0.1), (0.49, 0.1)], 0.3, 28)
    T = _tangents(mid)
    for i, (o, w, z) in enumerate(((-0.1, 0.05, -0.022), (-0.055, 0.062, -0.008), (0.0, 0.07, -0.006), (0.055, 0.062, -0.012), (0.1, 0.052, -0.02))):
        out.append(tube([p + V((-t.y, t.x)) * o for p, t in zip(mid, T)], w, z, k))
    def pan(g):
        return round_ring(offset_ring([V(p) for p in ((-0.46, -0.28), (-0.06, -0.28), (0.14, -0.08), (0.46, -0.08), (0.46, 0.28), (0.06, 0.28), (-0.14, 0.08), (-0.46, 0.08))], g),
                          0.05, 10, grow=g, least=2e-3)
    for q in (0.16, 0.5, 0.84):
        p, a = spot(mid, q)
        v = V((-math.sin(a), math.cos(a)))
        out += [collar(p, a, 0.04, 0.275, 0.02, k), solid(box(0.07, 0.055, p + v * 0.07, 0.01, a), 0.036, k)]
    return [cut(pan, k)] + out


@_shape('MANIFOLD', "Manifold", "A main pipe that feeds four branches", "Tubes", 0.05, 0.04)
def _f(s):
    k, z = 1.5, 0.02
    out = [cut(box(0.97, 0.72, rad=0.06), k)]
    for x in (-0.3, -0.1, 0.1, 0.3):
        out += [tube([V((x, 0.18)), V((x, -0.255))], 0.085, -0.008, k, False), nut((x, 0.035), pi / 2, 0.06, 0.125, 0.012, k),
                solid(disc(0.082, (x, -0.255)), -0.03, k), torus(0.058, 0.03, -0.01, k, (x, -0.255), 64)]
    return out + [tube([V((-0.44, 0.18)), V((0.44, 0.18))], 0.17, z, k)] + [collar((t * 0.43, 0.18), 0, 0.05, 0.225, z + 0.028, k) for t in (-1, 1)] + \
        [collar((x, 0.18), 0, 0.03, 0.2, z + 0.015, k) for x in (-0.2, 0, 0.2)]


@_shape('PIPEDIVE', "Diving Pipes", "Two pipes that rise out of the surface and dive back in", "Tubes", 0.06, 0.04)
def _f(s):
    out, k, w = [], 0.8, 0.11
    for c, d in (((-0.03, 0.14), 0.6), ((0.03, -0.14), 0.6)):
        for t in (-1, 1):
            e = (c[0] + t * d / 2, c[1])
            out += [cut(disc(0.115, e), k), torus(0.082, 0.042, 0.014, k, e, 72)]
        out += [tube([V((c[0] - d / 2, c[1])), V((c[0] + d / 2, c[1]))], w, 0.062, k, False)]
        out += [collar((c[0] + t * 0.135, c[1]), 0, 0.045, 0.142, 0.078, 0.0) for t in (-1, 1)]
    return out + [solid(slot(0.58, 0.075, pi / 2), 0.03, 0.0), capscrew((0, 0), 0.032, 0.05, 0.0), rivet((0, 0.25), 0.026, 0.044, 0.0), rivet((0, -0.25), 0.026, 0.044, 0.0)]


@_shape('JUNCTIONBOX', "Junction Box", "A lidded box where three conduits meet", "Tubes", 0.05, 0.03)
def _f(s):
    k, w, z = 1.3, 0.095, -0.004
    def pan(g):
        return round_ring(offset_ring([V(p) for p in ((-0.48, -0.1), (-0.27, -0.1), (-0.27, -0.27), (0.27, -0.27), (0.27, -0.1), (0.48, -0.1), (0.48, 0.1), (0.27, 0.1),
                                                     (0.27, 0.27), (0.1, 0.27), (0.1, 0.48), (-0.1, 0.48), (-0.1, 0.27), (-0.27, 0.27), (-0.27, 0.1), (-0.48, 0.1))], g),
                          0.025, 8, grow=g, least=2e-3)
    out = [cut(pan, k)]
    for a in (0, pi / 2, pi):
        u = V((math.cos(a), math.sin(a)))
        out += [tube([u * 0.1, u * 0.49], w, z, k), nut(u * 0.265, a, 0.06, 0.15, z + 0.022, k), collar(u * 0.31, a, 0.035, 0.125, z + 0.014, k),
                collar(u * 0.45, a, 0.04, 0.125, z + 0.014, k)]
    return out + [solid(box(0.46, 0.46, rad=0.04), 0.045, k), solid(box(0.4, 0.4, rad=0.03), 0.06, k), solid(box(0.18, 0.18, rad=0.02), 0.07, k)] + \
        [rivet((x * 0.15, y * 0.15), 0.026, 0.073, k) for x, y in FOUR]


@_shape('COOLLOOP', "Coolant Loop", "One pipe that folds back and forth over a cold plate", "Tubes", 0.05, 0.03)
def _f(s):
    k, w, z, x, d = 1.5, 0.085, -0.006, 0.27, 0.145
    ys = [0.29 - d * i for i in range(5)]
    line = [V((-0.4, ys[0]))]
    for i in range(4):
        t = 1 if i % 2 == 0 else -1
        line += [V((t * x + math.cos(a) * d / 2 * t, (ys[i] + ys[i + 1]) / 2 + math.sin(a) * d / 2)) for a in (pi / 2 - pi * j / 28 for j in range(29))]
    line.append(V((0.4, ys[4])))
    return [cut(box(0.97, 0.78, rad=0.05), k)] + [tube(line, w, z, k, False)] + \
        [q for e, a in (((-0.4, ys[0]), 0), ((0.4, ys[4]), 0)) for q in port(e, 0.075, 0.016, k)] + \
        [solid(slot(0.7, 0.05, pi / 2, (x0, 0)), 0.008, k) for x0 in (-0.14, 0.14)] + \
        [rivet((x0, y), 0.019, 0.02, k) for x0 in (-0.14, 0.14) for y in (-0.3175, 0.3175)]


@_shape('FLANGEPIPE', "Flanged Pipe", "A wide pipe between two bolted flange pairs", "Tubes", 0.05, 0.03)
def _f(s):
    k, z, w = 2.5, -0.014, 0.25
    out = [cut(box(0.94, 0.5, rad=0.05), k), tube([V((-0.49, 0)), V((0.49, 0))], w, z, k)]
    for t in (-1, 1):
        out += [collar((t * (0.28 + e), 0), 0, 0.045, 0.43, z + 0.05 - 0.002 * i, k) for i, e in enumerate((-0.033, 0.033))]
        out += [nut((t * (0.28 + e), y), 0, 0.045, 0.058, -0.05, k) for e in (-0.075, 0.075) for y in (-0.172, 0.172)]
        out += [nut((t * (0.28 + e), 0), 0, 0.04, 0.06, z + 0.045, k) for e in (-0.073, 0.073)]
        out += [collar((t * 0.43, 0), 0, 0.04, 0.3, z + 0.025, k)]
    return out + [collar((0, 0), 0, 0.07, w + 0.03, z + 0.015, k)]


@_shape('PIPEJOG', "Parallel Jog", "Three pipes that sidestep together and keep their distance", "Tubes", 0.05, 0.03)
def _f(s):
    k, z, w = 1.5, -0.014, 0.085
    mid = route([(-0.49, -0.13), (-0.13, -0.13), (0.13, 0.13), (0.49, 0.13)], 0.24, 32)
    T = _tangents(mid)
    off = lambda o: [p + V((-t.y, t.x)) * o for p, t in zip(mid, T)]
    short = [V((-0.46, -0.13))] + mid[1:-1] + [V((0.46, 0.13))]
    def pan(g):
        return ribbon(short, 0.2 + g, 0.045 + g, g)
    out = [cut(pan, k)] + [tube(off(o), w, z, k) for o in (-0.115, 0, 0.115)]
    for c in ((-0.3, -0.13), (0.3, 0.13)):
        out += [solid(box(0.085, 0.36, c, 0.02), 0.022, k)] + [capscrew((c[0], c[1] + y), 0.027, 0.044, k) for y in (-0.0575, 0.0575)]
    return out


@_shape('PIPETEE', "Pipe Tee", "Three pipes joined by a polished ball fitting", "Tubes", 0.06, 0.04)
def _f(s):
    k, w, z = 1.5, 0.13, 0.01
    c = (0, 0.1)
    def pan(g):
        return round_ring(offset_ring([V(p) for p in ((-0.47, -0.03), (-0.13, -0.03), (-0.13, -0.47), (0.13, -0.47), (0.13, -0.03), (0.47, -0.03), (0.47, 0.23), (0.17, 0.23),
                                                     (0.09, 0.31), (-0.09, 0.31), (-0.17, 0.23), (-0.47, 0.23))], g), 0.04, 10, grow=g, least=2e-3)
    out = [cut(pan, k)]
    for a, n in ((0, 0.44), (pi, 0.44), (-pi / 2, 0.54)):
        u, o = V((math.cos(a), math.sin(a))), V(c)
        out += [tube([o, o + u * n], w, z, k), collar(o + u * 0.15, a, 0.05, 0.17, z + 0.02, k), nut(o + u * 0.215, a, 0.075, 0.19, z + 0.03, k),
                collar(o + u * n, a, 0.05, 0.2, z + 0.035, k)]
    return out + [dome(0.14, 0.1, 0.075, k, c, n=96), solid(hexa(0.06, 0, c, 0.008), 0.09, k)]


# ---- connectors
@_shape('MULTIPIN', "Multi-Pin Plug", "A keyed round socket with pins down in its well", "Connectors", 0.04, 0.03)
def _f(s):
    def well(g):                                  # round, with one key bump at the top
        r, h, b = 0.3 + g, 0.05 - g, 0.24
        a = math.asin(h / r)
        return [V((math.cos(t) * r, math.sin(t) * r)) for t in (pi / 2 + a + (tau - 2 * a) * i / 90 for i in range(91))] + [V((h, b + g)), V((-h, b + g))]
    return [cut(disc(0.485, n=96), 0.8), solid(disc(0.445, n=96), 0.0, 0.8, disc(0.37), 0.06), torus(0.35, 0.07, 0.035, 0.8),
            cut(well, 2.4)] + \
        [q for p in [(0, 0)] + ring_of(6, 0.13, 0.0) + ring_of(9, 0.235, -pi / 2) if p[1] < 0.2 for q in (dome(0.027, 0.02, -0.05, 2.4, p, n=64),)] + \
        [rivet(p, 0.02, 0.01, 0.8) for p in ring_of(4, 0.415, pi / 4)]


@_shape('LEVERLOCK', "Lever Lock Plug", "A cable plug held down by a wire bail", "Connectors", 0.05, 0.03)
def _f(s):
    k = 1.4
    bail = route([(-0.19, -0.27), (0.31, -0.27), (0.31, 0.27), (-0.19, 0.27)], 0.09, 16)
    return [cut(box(0.96, 0.7, rad=0.06), k), solid(box(0.52, 0.4, (-0.06, 0), 0.03), 0.02, k), solid(box(0.42, 0.3, (-0.07, 0), 0.02), 0.034, k),
            tube([V((-0.2, 0)), V((-0.49, 0))], 0.14, -0.012, k)] + [collar((x, 0), 0, 0.03, 0.18, 0.01, k) for x in (-0.345, -0.39, -0.435)] + \
        [solid(box(0.09, 0.14, (0.235, 0), 0.015), 0.01, k), tube(bail, 0.05, 0.045, k)] + \
        [q for y in (-0.27, 0.27) for q in (solid(disc(0.062, (-0.19, y)), 0.03, k), rivet((-0.19, y), 0.036, 0.062, k))] + \
        [solid(box(0.1, 0.2, (0.36, 0), 0.02), 0.055, k)] + [solid(slot(0.2, 0.026, pi / 2, (x, 0)), 0.046, k) for x in (-0.17, -0.11, -0.05)]


@_shape('QUICKCOUPLE', "Quick Coupling", "A hose coupling with a knurled sliding sleeve", "Connectors", 0.03, 0.03)
def _f(s):
    k, z = 2.0, -0.014
    r = lambda w: z + (w - 0.15) / 2
    return [cut(slot(0.94, 0.42), k), tube([V((-0.49, 0)), V((0.49, 0))], 0.15, z, k), nut((-0.31, 0), 0, 0.1, 0.25, r(0.24), k),
            collar((-0.235, 0), 0, 0.06, 0.2, r(0.2), k), collar((0, 0), 0, 0.36, 0.27, r(0.27), k)] + \
        [collar((-0.1 + 0.04 * i, 0), 0, 0.02, 0.292, r(0.292), k) for i in range(6)] + \
        [collar((x, 0), 0, 0.04, 0.305, r(0.305), k) for x in (-0.16, 0.16)] + [collar((0.24 + 0.05 * i, 0), 0, 0.028, 0.2 - 0.008 * i, r(0.2 - 0.008 * i), k) for i in range(4)]


@_shape('HANDWHEEL', "Valve Wheel", "A spoked hand wheel over a pipe", "Connectors", 0.05, 0.04)
def _f(s):
    k = 1.4
    return [cut(disc(0.43, n=96), k), cut(box(0.96, 0.26, rad=0.03), k * 0.75), tube([V((-0.49, 0)), V((0.49, 0))], 0.14, -0.02, k)] + \
        [collar((t * 0.45, 0), 0, 0.035, 0.2, 0.01, k) for t in (-1, 1)] + [solid(disc(0.17), -0.006, k)] + \
        [tube([V((math.cos(a), math.sin(a))) * 0.05, V((math.cos(a), math.sin(a))) * 0.33], 0.05, 0.062, k) for a in (pi / 2 + tau * i / 5 for i in range(5))] + \
        [torus(0.335, 0.078, 0.078, k), dome(0.1, 0.03, 0.084, k, top=0.07), solid(hexa(0.052, 0, rad=0.008), 0.105, k)]


@_shape('DIAL', "Dial", "A gauge with a polished bezel, ticks and a needle", "Connectors", 0.02, 0.03)
def _f(s):
    k = 1.2
    out = [cut(disc(0.485, n=96), k), torus(0.43, 0.09, 0.03, k), ]
    for i in range(13):
        a = -pi / 4 + 1.5 * pi * i / 12
        n = 0.085 if i % 3 == 0 else 0.05
        out.append(cut(box(n, 0.026 if i % 3 == 0 else 0.018, (math.cos(a) * (0.345 - n / 2), math.sin(a) * (0.345 - n / 2)), 0.006, a), 1.7))
    d = 2.2
    needle = turned([V((-0.1, -0.022)), V((0.22, -0.009)), V((0.22, 0.009)), V((-0.1, 0.022))], d)
    return out + [solid(poly(needle, 0.004, 0.009), -0.018, k), dome(0.062, 0.025, 0.002, k), solid(slot(0.14, 0.045, 0, (0, -0.235)), -0.05, k)]


@_shape('ANTENNABASE', "Antenna Base", "A threaded antenna mount on a square flange", "Connectors", 0.04, 0.03)
def _f(s):
    k = 0.8
    return [cut(box(0.96, 0.96, rad=0.12), k), solid(box(0.89, 0.89, rad=0.09), 0.0, k), torus(0.32, 0.05, 0.018, k), solid(hexa(0.27, pi / 6, rad=0.015), 0.05, k),
            solid(disc(0.212, n=96), 0.06, k), solid(disc(0.16), 0.105, k, disc(0.105), 0.05), dome(0.05, 0.025, 0.095, k)] + \
        [q for x, y in FOUR for q in (capscrew((x * 0.335, y * 0.335), 0.062, 0.03, k, x * y * 0.3),)]


@_shape('CHARGEPORT', "Charging Port", "Two power pins and three signal pins behind a flush rim", "Connectors", 0.05, 0.04)
def _f(s):
    face = [V(p) for p in ((-0.36, 0.26), (-0.36, 0.0), (-0.16, -0.27), (0.16, -0.27), (0.36, 0.0), (0.36, 0.26))]
    out = [cut(poly(offset_ring(face, 0.11), 0.16, seg=14), 0.8), solid(poly(offset_ring(face, 0.075), 0.13, seg=14), 0.014, 2.0, poly(face, 0.08, seg=12), 0.07),
           cut(poly(offset_ring(face, 0.025), 0.1, seg=12), 2.0)]
    for c, r in (((-0.17, 0.1), 0.115), ((0.17, 0.1), 0.115), ((0, -0.15), 0.072)):
        out += [solid(disc(r, c), -0.045, 2.0, disc(r * 0.68, c), r * 0.3), dome(r * 0.34, 0.02, -0.055, 2.0, c, n=64)]
    return out + [dome(0.032, 0.015, -0.07, 2.0, (x, -0.09), n=64) for x in (-0.13, 0.13)] + \
        [rivet((x, 0.305), 0.018, 0.022, 0.8) for x in (-0.3, 0.3)]


@_shape('SENSORDOME', "Sensor Dome", "A polished dome under a ring with three screws", "Connectors", 0.05, 0.03)
def _f(s):
    k = 1.1
    return [cut(disc(0.485, n=96), k), solid(disc(0.445, n=96), 0.006, k, disc(0.3), 0.14), torus(0.3, 0.05, 0.03, k), dome(0.262, 0.15, 0.13, k, n=96)] + \
        [q for p in ring_of(3, 0.383, pi / 2) for q in (capscrew(p, 0.042, 0.026, k, 0.3),)] + \
        [solid(band(0.362, 0.404, a - 0.3, a + 0.3, 0.018), 0.016, k) for a in (pi / 2 + pi / 3 + tau * i / 3 for i in range(3))]


@_shape('LENSSTACK', "Lens Stack", "Stepped rings that go down to a curved front glass", "Connectors", 0.03, 0.03)
def _f(s):
    return [cut(disc(0.485, n=96), 1.0), solid(wavy(0.445, 36, 0.007, per=5), 0.03, 1.0, disc(0.355, n=96), 0.09), torus(0.4, 0.04, 0.044, 1.0),
            cut(disc(0.375, n=96), 2.6), solid(disc(0.385, n=96), 0.0, 2.6, disc(0.31, n=96), 0.07), solid(disc(0.33, n=96), -0.04, 2.6, disc(0.265, n=96), 0.05),
            solid(disc(0.285, n=96), -0.075, 2.6, disc(0.225, n=96), 0.05), dome(0.215, 0.06, -0.06, 2.6, n=96)]


@_shape('COAXROW', "Coax Row", "Three threaded jacks with their hex nuts", "Connectors", 0.03, 0.03)
def _f(s):
    k = 1.0
    out = [cut(box(0.97, 0.4, rad=0.05), k), solid(box(0.91, 0.34, rad=0.03), -0.022, k)]
    for i, x in enumerate((-0.3, 0, 0.3)):
        c = (x, 0)
        out += [solid(disc(0.138, c), -0.008, k), solid(hexa(0.13, 0.2 + 0.35 * i, c, 0.01), 0.022, k), solid(disc(0.103, c), 0.028, k),
                solid(disc(0.082, c), 0.066, k, disc(0.052, c), 0.03), dome(0.021, 0.015, 0.06, k, c, n=64)]
    return out + [rivet((x, y), 0.019, -0.008, k) for x in (-0.15, 0.15) for y in (-0.125, 0.125)]


# ---- mechanisms
@_shape('OVERLATCH', "Over-Center Latch", "A latch lever with a side pivot and its keeper", "Mechanisms", 0.05, 0.03)
def _f(s):
    k = 1.5
    lever = [(-0.16, -0.13), (0.3, -0.13), (0.38, -0.05), (0.38, 0.05), (0.3, 0.13), (-0.16, 0.13)]
    return [cut(box(0.96, 0.44, rad=0.05), k), cut(box(0.16, 0.2, (0.395, 0), 0.02), 2.3), solid(box(0.12, 0.34, (-0.4, 0), 0.02), 0.02, k),
            solid(box(0.05, 0.26, (-0.385, 0), 0.01), 0.05, k), solid(box(0.3, 0.16, (-0.24, 0), 0.02), 0.03, k),
            solid(poly(lever, 0.02, 0.1), 0.055, k), solid(poly([(-0.02, -0.075), (0.22, -0.075), (0.27, -0.025), (0.27, 0.025), (0.22, 0.075), (-0.02, 0.075)], 0.012, 0.07), 0.068, k),
            collar((-0.09, 0), pi / 2, 0.36, 0.085, 0.075, k)] + \
        [collar((-0.09, y), pi / 2, 0.04, 0.11, 0.0845, k) for y in (-0.165, 0.165)]


@_shape('TOGGLECLAMP', "Toggle Clamp", "A wire loop pulled over a hook by a small lever", "Mechanisms", 0.045, 0.03)
def _f(s):
    k = 1.3
    loop = route([(-0.1, -0.115), (0.33, -0.115), (0.33, 0.115), (-0.1, 0.115)], 0.07, 16)
    return [cut(box(0.97, 0.46, rad=0.06), k), solid(box(0.34, 0.38, (-0.28, 0), 0.03), -0.03, k), solid(box(0.2, 0.32, (0.335, 0), 0.03), -0.032, k),
            solid(box(0.1, 0.15, (0.285, 0), 0.015), 0.012, k), solid(box(0.05, 0.15, (0.255, 0), 0.012), 0.066, k), tube(loop, 0.045, 0.03, k),
            solid(poly([(-0.46, -0.065), (-0.38, -0.085), (-0.05, -0.085), (-0.05, 0.085), (-0.38, 0.085), (-0.46, 0.065)], 0.025, 0.07), 0.034, k),
            collar((-0.1, 0), pi / 2, 0.3, 0.07, 0.056, k), collar((-0.23, 0), pi / 2, 0.24, 0.055, 0.046, k)] + \
        [solid(slot(0.12, 0.022, pi / 2, (x, 0)), 0.043, k) for x in (-0.42, -0.38, -0.34)] + \
        [rivet((x, y), 0.023, -0.014, k) for x, y in ((-0.4, -0.145), (-0.4, 0.145), (0.4, 0.1), (0.4, -0.1))]


@_shape('PINHINGE', "Pin Hinge", "Five knuckles on one pin, between two screwed leaves", "Mechanisms", 0.05, 0.025)
def _f(s):
    k = 0.9
    out = [cut(box(0.86, 0.96, rad=0.05), k)]
    for t in (-1, 1):
        out += [solid(box(0.33, 0.88, (t * 0.225, 0), 0.03), -0.01, k)]
        out += [q for y in (-0.33, 0, 0.33) for q in (capscrew((t * (0.28 if y else 0.24), y), 0.052, 0.016, k, 0.3 + y),)]
    out += [tube([V((0, -0.44)), V((0, 0.44))], 0.08, 0.05, k)]
    for i in range(5):
        y = -0.33 + 0.165 * i
        t = -1 if i % 2 else 1
        out += [collar((0, y), pi / 2, 0.145, 0.145, 0.082, k), solid(box(0.12, 0.14, (t * 0.065, y), 0.006), 0.012, k)]
    return out + [collar((0, t * 0.43), pi / 2, 0.03, 0.115, 0.068, k) for t in (-1, 1)]


@_shape('CUPHANDLE', "Cup Handle", "A round grip bar over a deep finger cup", "Mechanisms", 0.06, 0.04)
def _f(s):
    k = 2.2
    return [cut(box(0.97, 0.5, rad=0.2, a=0), 0.7), cut(box(0.74, 0.37, rad=0.17), k), tube([V((-0.39, 0)), V((0.39, 0))], 0.12, 0.028, k)] + \
        [q for t in (-1, 1) for q in (collar((t * 0.345, 0), 0, 0.05, 0.16, 0.048, k), solid(disc(0.068, (t * 0.412, 0)), 0.006, k), capscrew((t * 0.415, 0), 0.04, 0.026, k, 0.3))] + \
        [collar((x, 0), 0, 0.022, 0.134, 0.035, k) for x in (-0.16, -0.08, 0, 0.08, 0.16)]


@_shape('ACTUATOR', "Actuator", "A piston with its rod, seated between two pinned ends", "Mechanisms", 0.05, 0.03)
def _f(s):
    k, z = 1.7, 0.0
    r = lambda w: z + (w - 0.1) / 2
    out = [cut(slot(0.98, 0.34), k), tube([V((-0.3, 0)), V((0.36, 0))], 0.085, r(0.085), k), collar((-0.12, 0), 0, 0.34, 0.215, r(0.215), k),
           collar((-0.285, 0), 0, 0.045, 0.245, r(0.245), k), collar((0.045, 0), 0, 0.05, 0.245, r(0.245), k), collar((0.09, 0), 0, 0.05, 0.15, r(0.15), k),
           collar((-0.07, 0), 0, 0.024, 0.228, r(0.228), k), nut((0.275, 0), 0, 0.055, 0.135, r(0.135), k)]
    for x in (-0.39, 0.385):
        out += [solid(disc(0.085, (x, 0)), 0.014, k), solid(disc(0.05, (x, 0)), 0.03, k), dome(0.034, 0.015, 0.042, k, (x, 0))]
    return out + [solid(box(0.09, 0.1, (-0.33, 0), 0.01), 0.002, k)]


@_shape('SLIDERAIL', "Slide Rail", "A bolted carriage that runs on two round rails", "Mechanisms", 0.05, 0.03)
def _f(s):
    k = 1.5
    out = [cut(box(0.97, 0.56, rad=0.04), k), cut(slot(0.84, 0.05), 2.1)]
    for y in (-0.165, 0.165):
        out += [tube([V((-0.46, y)), V((0.46, y))], 0.09, -0.012, k)] + [solid(box(0.06, 0.15, (t * 0.44, y), 0.015), 0.01, k) for t in (-1, 1)]
    return out + [solid(box(0.36, 0.48, (-0.07, 0), 0.03), 0.045, k), solid(box(0.2, 0.2, (-0.07, 0), 0.02), 0.058, k, disc(0.05, (-0.07, 0)), 0.08)] + \
        [q for x in (-0.2, 0.06) for y in (-0.185, 0.185) for q in (capscrew((x, y), 0.032, 0.064, k, 0.2),)] + \
        [collar((x, y), 0, 0.03, 0.115, 0.0005, k) for x in (-0.27, 0.13) for y in (-0.165, 0.165)]


@_shape('BALLBEARING', "Ball Bearing", "Polished balls between two races, around a bore", "Mechanisms", 0.04, 0.03)
def _f(s):
    k = 1.3
    return [cut(disc(0.49, n=96), k), solid(disc(0.465, n=96), 0.0, k, disc(0.345, n=96), 0.1), torus(0.405, 0.045, 0.014, k),
            solid(disc(0.235, n=96), 0.0, k, disc(0.13), 0.09), cut(disc(0.145), 2.6), solid(disc(0.15), -0.05, 2.6, disc(0.1), 0.04)] + \
        [dome(0.05, 0.05, -0.002, k, p) for p in ring_of(11, 0.29, pi / 2)]


@_shape('GEARSEAT', "Gear Seat", "Two meshed gears in a stepped housing", "Mechanisms", 0.03, 0.025)
def _f(s):
    k = 1.5
    def gear(c, n, r, h, rot):
        ring = []
        for i in range(n):
            a = rot + tau * i / n
            st = tau / n
            for q, rr in ((-0.25, r - h), (-0.12, r + h), (0.12, r + h), (0.25, r - h)):
                ring.append(V((c[0] + math.cos(a + q * st) * rr, c[1] + math.sin(a + q * st) * rr)))
        return poly(ring, 0.006, 0.016, 2)
    c1, c2 = (-0.13, -0.08), (0.26, 0.18)
    a = math.atan2(c2[1] - c1[1], c2[0] - c1[0])
    d = math.dist(c1, c2)
    r1, r2 = d * 16 / 23, d * 7 / 23
    def pan(g):                                  # two discs joined by their outer tangents
        p, q = 0.36 - 0.006 + g, 0.215 + g
        b = math.acos((p - q) / d)
        return [V((c1[0] + math.cos(t) * p, c1[1] + math.sin(t) * p)) for t in (a + b + (tau - 2 * b) * i / 72 for i in range(73))] + \
            [V((c2[0] + math.cos(t) * q, c2[1] + math.sin(t) * q)) for t in (a - b + 2 * b * i / 40 for i in range(41))]
    return [cut(pan, k), solid(gear(c1, 16, r1, 0.021, a), -0.022, k), torus(0.215, 0.04, -0.006, k, c1), solid(disc(0.12, c1), 0.002, k),
            solid(disc(0.085, c1), 0.03, k, hexa(0.045, 0.2, c1, 0.006), 0.04), solid(gear(c2, 7, r2, 0.021, a + pi + tau / 14), -0.016, k),
            solid(disc(0.066, c2), 0.008, k), dome(0.042, 0.018, 0.024, k, c2)]


@_shape('SPRINGSEAT', "Spring Seat", "A coil spring on its rod, between two seats", "Mechanisms", 0.03, 0.02)
def _f(s):
    k, n = 1.8, 9
    out = [cut(box(0.97, 0.38, rad=0.06), k), tube([V((-0.44, 0)), V((0.44, 0))], 0.1, -0.035, k)]
    for i in range(n):
        out.append(collar((-0.272 + 0.544 * i / (n - 1), 0), 0, 0.034, 0.24, 0.022, k, lean=0.13))
    for t in (-1, 1):
        out += [collar((t * 0.34, 0), 0, 0.035, 0.28, 0.044, k), nut((t * 0.39, 0), 0, 0.07, 0.19, 0.005, k), collar((t * 0.45, 0), 0, 0.04, 0.22, 0.02, k)]
    return out


@_shape('RELEASELEVER', "Release Lever", "A lever on a pivot with its curved guide slot", "Mechanisms", 0.05, 0.03)
def _f(s):
    c, k = (-0.22, -0.22), 1.1
    def housing(g):
        pts = [V(c) + V(p) for p in ((-0.19, -0.19), (0.62, -0.19), (0.66, -0.15), (0.66, 0.06), (0.06, 0.66), (-0.15, 0.66), (-0.19, 0.62))]
        return round_ring(offset_ring(pts, g), 0.07, 12, grow=g, least=2e-3)
    a = pi / 3.4
    u, v = V((math.cos(a), math.sin(a))), V((-math.sin(a), math.cos(a)))
    o = V(c)
    arm = [o + u * p + v * q for p, q in ((-0.03, -0.085), (0.3, -0.05), (0.52, -0.05), (0.52, 0.05), (0.3, 0.05), (-0.03, 0.085))]
    return [cut(housing, k), cut(lambda g: sweep(arc(0.42, 0.16, pi / 2 - 0.16, c, 24), 0.036 + g), 2.0), solid(poly(arm, 0.03, 0.045), 0.03, k),
            solid(disc(0.135, c), 0.04, k), solid(disc(0.095, c), 0.058, k, hexa(0.05, 0.2, c, 0.006), 0.045), dome(0.056, 0.03, 0.064, k, o + u * 0.42),
            solid(box(0.05, 0.14, o + u * 0.505, 0.015, a), 0.066, k)] + \
        [rivet(c0, 0.028, -0.04, k) for c0 in ((0.37, -0.34), (-0.34, 0.37))]


# ---- the industrial case set
@_shape('SLOTBOLT', "Slot Bolt", "A socket bolt sunk in the middle of a long slot", "Screws", 0.05, 0.04)
def _f(s):
    return [cut(slot(0.97, 0.2), 1.3), cut(disc(0.2), 2.2), solid(disc(0.163), -0.085, 2.2), dome(0.137, 0.03, -0.022, 2.2, top=0.098, hole=hexa(0.065, 0.2, rad=0.006)),
            solid(disc(0.07), -0.06, 2.2)]


@_shape('RAISEDBOLT', "Raised Bolt", "A tall hex bolt and washer on a shallow spot face", "Screws", 0.05, 0.04)
def _f(s):
    return [cut(disc(0.48, n=96), 0.3), solid(disc(0.42, n=96), 0.032, 0.3), dome(0.335, 0.03, 0.058, 0.3, top=0.28, n=96), solid(hexa(0.285, pi / 6, rad=0.018), 0.15, 0.3),
            solid(disc(0.226, n=96), 0.162, 0.3, disc(0.13), 0.08), solid(disc(0.14), 0.152, 0.3)]


def foot(make, r, z):
    """A hollow fillet of radius r where something stands on the surface; z = its top."""
    w = 2 * r
    def ring(g):
        h = math.sqrt(max(1 - (1 - crown(g, w)) ** 2, 0.0))             # height on the quarter turn, 0 to 1
        return make(r * (1 - math.sqrt(max(1 - (1 - h) ** 2, 0.0))) + max(g, 0.0))
    return ring, 1.0, None, _opts(z, 0.0, 'TUBE', w)


@_shape('BOSSPAD', "Boss Pad", "A raised pad with a soft foot, two bolts and locating pins", "Screws", 0.05, 0.04)
def _f(s):
    pad = box(0.78, 0.4, rad=0.1)
    out = [cut(disc(0.014, (x * 0.455, y * 0.16), 24), 1.0) for x, y in FOUR] + [foot(pad, 0.035, 0.0345), solid(pad, 0.07, 0.0)]
    for x in (-0.24, 0.24):
        out += [solid(disc(0.115, (x, 0)), 0.08, 0.0), dome(0.092, 0.03, 0.115, 0.0, (x, 0), 0.06, hexa(0.043, 0.3 + x, (x, 0), 0.005)), solid(disc(0.046, (x, 0)), 0.088, 0.0)]
    return out + [solid(slot(0.2, 0.05, pi / 2), 0.08, 0.0)]


@_shape('PORTCAP', "Three-Step Port", "Three steps down to a domed cap, with pins around it", "Connectors", 0.04, 0.03)
def _f(s):
    return [cut(disc(0.46, n=96), 1.0), cut(disc(0.35, n=96), 2.0), cut(disc(0.25, n=96), 3.0), torus(0.3, 0.05, -0.088, 2.0), solid(disc(0.205, n=96), -0.04, 3.0),
            dome(0.185, 0.035, -0.012, 3.0, top=0.1, hole=hexa(0.062, 0.2, rad=0.006), n=96), solid(disc(0.066), -0.045, 3.0)] + \
        [solid(band(0.37, 0.435, a - 0.36, a + 0.36, 0.014), -0.022, 1.0) for a in (pi / 6 + tau * i / 3 for i in range(3))] + \
        [capscrew(p, 0.03, -0.006, 1.0, 0.2) for p in ring_of(3, 0.4025, pi / 6)] + [rivet(p, 0.016, -0.046, 1.0) for p in ring_of(3, 0.4025, pi / 2)]


@_shape('CORNERPORT', "Corner Port", "A capped round port in a housing with cut corners", "Connectors", 0.04, 0.03)
def _f(s):
    c = (-0.04, -0.04)
    case = [(-0.44, -0.44), (0.3, -0.44), (0.44, -0.3), (0.44, 0.14), (0.14, 0.44), (-0.3, 0.44), (-0.44, 0.3)]
    return [cut(poly(case, 0.07, 0.3), 0.9), cut(disc(0.315, c, 96), 2.0), cut(disc(0.235, c, 96), 3.0), torus(0.34, 0.045, -0.012, 0.9, c),
            solid(disc(0.195, c, 96), -0.03, 3.0), solid(disc(0.165, c, 96), -0.006, 3.0, disc(0.1, c), 0.06), dome(0.085, 0.02, -0.01, 3.0, c)] + \
        [solid(box(0.075, 0.1, (c[0] + math.cos(a) * 0.24, c[1] + math.sin(a) * 0.24), 0.01, a), -0.045, 3.0) for a in (pi / 4 + pi / 2 * i for i in range(4))] + \
        [capscrew(p, 0.037, -0.022, 0.9, 0.3) for p in ((0.36, -0.36 + 0.03), (-0.36 + 0.03, 0.36), (-0.37, -0.37))] + \
        [cut(slot(0.15, 0.028, -pi / 4, (0.255, 0.255)), 1.5), cut(disc(0.014, (0.375, 0.1), 24), 1.5), cut(disc(0.014, (0.1, 0.375), 24), 1.5)]


@_shape('TWOSTAGE', "Two-Stage Piston", "A telescopic piston with a clevis and a pin at each end", "Mechanisms", 0.05, 0.03)
def _f(s):
    k = 2.3
    r = lambda w: -0.02 + (w - 0.1) / 2
    out = [cut(box(0.97, 0.36, rad=0.07), k), tube([V((-0.35, 0)), V((0.36, 0))], 0.08, r(0.08), k), collar((-0.14, 0), 0, 0.26, 0.24, r(0.24), k),
           collar((-0.255, 0), 0, 0.04, 0.265, r(0.265), k), collar((-0.02, 0), 0, 0.045, 0.265, r(0.265), k), collar((0.09, 0), 0, 0.2, 0.155, r(0.155), k),
           collar((0.185, 0), 0, 0.035, 0.18, r(0.18), k), nut((0.262, 0), 0, 0.04, 0.125, r(0.125), k)]
    for t in (-1, 1):
        x = t * 0.395
        out += [solid(box(0.05, 0.19, (t * 0.315, 0), 0.01), 0.0, k)] + [solid(slot(0.17, 0.05, 0, (t * 0.375, y)), 0.018, k) for y in (-0.07, 0.07)] + \
            [collar((x, 0), pi / 2, 0.25, 0.05, 0.036, k)]
    return out


for _k in sorted(C3, key=lambda k: ("Screws", "Tubes", "Connectors", "Mechanisms").index(C3[k][2])):
    C3[_k] = C3.pop(_k)


def build3(key, gap=0.4, width=0.28, corner=0.25):
    make, thin, wall = _MAKE[key]
    return [make(corner)], thin, wall
