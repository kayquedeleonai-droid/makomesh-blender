# Mako Mesh — Damage stencils: cracks, breaks, deep scratches and real dents
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Things that happened to a part, drawn like every other stencil (see stencils_scifi). Lines that run into each other have a
depth of their own each, as what overlaps at one depth would spoil the cut. A dent is a bowl: its floor curves up to the rim."""
import math
import random

from mathutils import Vector

from .stencils_scifi import P, pts, polar, shard, solid, streak

PI = math.pi
V = Vector

C4 = {}
for _k, _n, _t in (
    ('CRACK', "Crack", "A crack that branches, deep in the middle and thin at its ends"),
    ('CRACKLONG', "Long Crack", "One thin crack from side to side, with short splinters"),
    ('CRACKSTAR', "Star Crack", "Cracks that run out from where something hit"),
    ('CRACKEDGE', "Edge Crack", "A missing wedge and the crack that started there; lay it on an edge"),
    ('BREAKCHUNK', "Broken Chunk", "A piece that broke away in steps"),
    ('BREAKCORNER', "Broken Corner", "A corner that is gone; lay it over one"),
    ('BREAKPLATE', "Shattered Plate", "Slabs that sank to different depths, with cracks between them"),
    ('SCRATCHDEEP', "Deep Scratch", "One long scratch with finer ones beside it"),
    ('SCRATCHCLAW', "Claw Marks", "Four scratches side by side"),
    ('SCRATCHFINE', "Fine Scratches", "Many thin ones, every way"),
    ('DENTSOFT', "Dent", "A smooth, uneven hollow"),
    ('DENTLONG', "Long Dent", "Something long fell on it: a smooth trough"),
    ('DENTPINCH', "Creased Dent", "A dent with a fold through its middle"),
    ('DENTHAIL', "Hail Dents", "Small smooth dents in different sizes"),
    ('BULLETHITS', "Bullet Hits", "Three holes with a pressed-in rim"),
):
    C4[_k] = (_n, _t, "Damage", 'SQUARE', 1, False)

THIN = {k: (0.012, 0.016) for k in C4}
THIN.update(BREAKCHUNK=(0.05, 0.02), BREAKCORNER=(0.05, 0.02), DENTSOFT=(0.1, 0.03), DENTLONG=(0.1, 0.03), DENTPINCH=(0.02, 0.02),
            DENTHAIL=(0.05, 0.02), BULLETHITS=(0.04, 0.02))


def jag(a, b, n, amp, seed):
    """A broken line from a to b."""
    rnd = random.Random(seed)
    a, b = V(a), V(b)
    d = b - a
    m = V((-d.y, d.x))
    out, side = [a], 1
    for k in range(1, n):
        side = -side if rnd.random() < 0.75 else side
        out.append(a + d * ((k + rnd.uniform(-0.28, 0.28)) / n) + m * (side * amp * rnd.uniform(0.35, 1.0)))
    return out + [b]


def taper(n, w, a=0.2, b=0.2, seed=0):
    """Widths along a line: a and b at its ends, w in the middle, never quite even."""
    rnd = random.Random(seed)
    return [w * (a + (1 - a) * min(1, t * 3) if t < 0.5 else b + (1 - b) * min(1, (1 - t) * 3)) * rnd.uniform(0.75, 1.1)
            for t in (k / (n - 1) for k in range(n))]


def crack(line, w, k, a=0.2, b=0.15, seed=0):
    return streak(line, taper(len(line), w, a, b, seed)), k


def bowl(r, c=(0, 0), k=1.0, seed=1, amp=0.05, flat=1.0, rot=0.0):
    """A hollow with a curved floor. flat: how much shorter it is one way."""
    rnd = random.Random(seed)
    ph = [rnd.uniform(0, math.tau) for _ in range(3)]
    n = 96 if r > 0.12 else 48
    ca, sa = math.cos(rot), math.sin(rot)

    def make(g):
        out = []
        for i in range(n):
            a = math.tau * i / n
            q = max((r + g) * (1 + amp * (math.sin(2 * a + ph[0]) + 0.5 * math.sin(3 * a + ph[1]) + 0.25 * math.sin(5 * a + ph[2]))), r * 0.02)
            x, y = math.cos(a) * q, math.sin(a) * q * flat
            out.append(V((c[0] + x * ca - y * sa, c[1] + x * sa + y * ca)))
        return out
    return make, k, None, {"bowl": r}


def build4(key, gap=0.4, width=0.28, corner=0.25):
    from . import detailshapes as DS
    k = 0.07 / DS.DEPTH.get("Damage", 0.07)
    pieces = [(w[0], w[1] * k, *w[2:]) for w in _pieces(key)]
    return ([pieces],) + THIN[key]


def _pieces(key):
    if key == 'CRACK':
        main = jag((-0.45, -0.3), (0.43, 0.34), 11, 0.05, 4)
        out = [crack(main, 0.04, 2.0, 0.15, 0.1, 1)]
        for j, (i, to, n, w, d, s) in enumerate(((3, (-0.3, 0.22), 6, 0.026, 1.5, 7), (5, (0.2, -0.4), 7, 0.03, 1.6, 9), (8, (0.47, 0.06), 5, 0.022, 1.3, 11),
                                                 (7, (0.02, 0.44), 6, 0.024, 1.4, 13))):
            out.append(crack(jag(main[i], to, n, 0.06, s), w, d, 1.0, 0.1, s))
        out.append(crack(jag(jag(main[5], (0.2, -0.4), 7, 0.06, 9)[3], (0.38, -0.3), 4, 0.07, 21), 0.016, 1.1, 1.0, 0.12, 5))
        return out
    if key == 'CRACKLONG':
        main = jag((-0.49, 0.02), (0.49, -0.03), 17, 0.035, 2)
        out = [crack(main, 0.026, 1.8, 0.12, 0.12, 3)]
        for i, to, d, s in ((4, (-0.16, 0.14), 1.3, 2), (7, (0.06, -0.15), 1.4, 3), (11, (0.28, 0.1), 1.2, 5), (13, (0.4, -0.13), 1.1, 6)):
            out.append(crack(jag(main[i], to, 4, 0.08, s), 0.016, d, 1.0, 0.12, s))
        return out
    if key == 'CRACKSTAR':
        out = [P(shard(6, 11, 0.075, 0.07, (0, 0), 0.3), 2.2, 0.004)]
        for j, (a, l, w) in enumerate(((0.2, 0.45, 0.03), (1.15, 0.33, 0.024), (2.0, 0.44, 0.03), (2.95, 0.36, 0.026), (3.75, 0.46, 0.03), (4.75, 0.36, 0.026), (5.55, 0.43, 0.028))):
            line = jag(polar(0.045, a), polar(l, a + 0.1), 6, 0.06, 30 + j)
            out.append(crack(line, w, 1.5 if j % 2 else 1.7, 1.0, 0.08, j))
            if j % 2 == 0:
                out.append(crack(jag(line[3], polar(l * 0.88, a + 0.48), 3, 0.08, 50 + j), 0.014, 1.15, 1.0, 0.12, j))
        ring = [polar(0.215 + 0.012 * math.sin(5 * a), a) for a in (0.42 + 0.62 * k / 5 for k in range(6))]
        ring2 = [polar(0.235 + 0.01 * math.sin(7 * a), a) for a in (3.98 + 0.55 * k / 5 for k in range(6))]
        return out + [crack(ring, 0.013, 0.9, 0.4, 0.4), crack(ring2, 0.013, 0.9, 0.4, 0.4)]
    if key == 'CRACKEDGE':
        wedge = pts((-0.19, -0.47), (0.17, -0.47), (0.13, -0.38), (0.145, -0.31), (0.07, -0.23), (0.045, -0.13), (-0.02, -0.08), (-0.05, -0.17), (-0.11, -0.22),
                    (-0.12, -0.33), (-0.17, -0.38))
        deep = pts((-0.11, -0.485), (0.1, -0.485), (0.075, -0.37), (0.02, -0.28), (-0.01, -0.2), (-0.055, -0.27), (-0.06, -0.37))
        main = jag((-0.015, -0.13), (0.1, 0.47), 9, 0.07, 8)
        return [P(wedge, 0.9, 0.006), P(deep, 2.4, 0.006), crack(main, 0.034, 1.7, 1.0, 0.1, 2), crack(jag(main[4], (-0.24, 0.3), 5, 0.08, 4), 0.02, 1.35, 1.0, 0.1, 3),
                crack(jag(main[6], (0.33, 0.33), 4, 0.07, 6), 0.017, 1.2, 1.0, 0.1, 4)]
    if key == 'BREAKCHUNK':
        # it broke from the upper left: the steps crowd there, and run out flat on the other side
        out = []
        for d, sd, n, x, y, c, r in ((0.35, 3, 15, 0.45, 0.33, (0.01, -0.01), 0.16), (0.95, 8, 10, 0.31, 0.22, (-0.085, 0.045), 0.2), (2.1, 14, 8, 0.2, 0.125, (-0.15, 0.085), 0.2)):
            out.append(P(shard(sd, n, x, y, c, r, 0.3), d, 0.004))
        return out + [crack(jag((-0.3, 0.2), (-0.42, 0.44), 5, 0.07, 3), 0.024, 1.5, 1.0, 0.1), crack(jag((0.3, -0.15), (0.47, -0.37), 5, 0.07, 5), 0.02, 1.3, 1.0, 0.1),
                      crack(jag((0.05, 0.24), (0.27, 0.45), 5, 0.07, 9), 0.018, 1.2, 1.0, 0.1), crack(jag((0.05, -0.09), (0.3, -0.03), 5, 0.06, 12), 0.016, 1.4, 0.5, 0.1)]
    if key == 'BREAKCORNER':
        def step(s, seed):
            line = jag((-0.47 + s * 1.15, -0.47), (0.47, 0.47 - s * 1.15), 9, 0.055, seed)
            return pts(*[tuple(p) for p in line], (0.47 + s * 0.02, -0.47 - s * 0.02))
        return [P(step(0.0, 5), 0.7, 0.005), P(step(0.13, 9), 1.7, 0.005), P(step(0.28, 12), 2.9, 0.005), P(step(0.45, 15), 4.2, 0.005)]
    if key == 'BREAKPLATE':
        out = [P(shard(17, 13, 0.43, 0.4, (0, 0), 0.24), 0.3, 0.004)]                     # the field that gave way
        for sd, n, x, y, c, d in ((51, 6, 0.1, 0.075, (-0.02, 0.01), 2.6), (54, 5, 0.085, 0.06, (0.19, 0.12), 1.0), (58, 5, 0.075, 0.06, (-0.2, -0.13), 0.8), (61, 5, 0.06, 0.05, (0.08, -0.2), 1.2)):
            out.append(P(shard(sd, n, x, y, c, 0.28, sd), d, 0.003))
        for j, (a, l, w) in enumerate(((0.35, 0.48, 0.02), (1.3, 0.4, 0.016), (2.05, 0.49, 0.022), (3.05, 0.44, 0.017), (4.0, 0.49, 0.021), (4.75, 0.4, 0.015), (5.6, 0.47, 0.02))):
            out.append(crack(jag(polar(0.06, a, (-0.02, 0.01)), polar(l, a + 0.08), 6, 0.05, 70 + j), w, 1.55 + 0.05 * j, 1.0, 0.1, j))
        for j, (r, a, b) in enumerate(((0.2, 0.5, 1.95), (0.25, 2.2, 3.85), (0.21, 4.2, 5.5), (0.33, 0.55, 1.15), (0.34, 4.15, 4.6))):
            out.append(crack([polar(r * (1 + 0.1 * math.sin(k * 2.1 + j)), a + (b - a) * k / 6) for k in range(7)], 0.0125, 0.75 + 0.06 * j, 0.5, 0.4, j))
        return out
    if key == 'SCRATCHDEEP':
        out = []
        for a, b, w, d, amp, s in (((-0.47, -0.19), (0.46, 0.21), 0.042, 1.3, 0.008, 1), ((-0.33, -0.23), (0.28, 0.035), 0.014, 0.6, 0.006, 2), ((-0.22, -0.01), (0.4, 0.255), 0.016, 0.6, 0.006, 3),
                                   ((0.0, -0.13), (0.45, 0.07), 0.01, 0.5, 0.005, 4), ((-0.44, -0.08), (-0.12, 0.06), 0.01, 0.5, 0.005, 5)):
            line = jag(a, b, 14, amp, s)
            out.append((streak(line, [w * (0.1 + 0.9 * math.sin(PI * min(1, (k / 14) * 1.35)) ** 0.7 if k / 14 < 0.37 else max(1 - (k / 14 - 0.37) / 0.66, 0.08)) for k in range(15)]), d))
        return out
    if key == 'SCRATCHCLAW':
        out = []
        for j, (x, l, w) in enumerate(((-0.27, 0.8, 0.036), (-0.09, 0.94, 0.046), (0.09, 0.9, 0.044), (0.26, 0.7, 0.034))):
            line = []
            for k in range(17):
                t = k / 16
                line.append((x + 0.13 * (t - 0.5) ** 2 * 2 - 0.1 * (t - 0.5) + 0.004 * math.sin(k * 2.3 + j), (0.5 - t) * l + 0.02 * (j % 2)))
            out.append((streak(line, [w * (0.12 + 0.88 * math.sin(PI * min(1, t ** 0.62)) ** 0.8) for t in (k / 16 for k in range(17))]), 1.2))
        return out
    if key == 'SCRATCHFINE':
        rnd, out = random.Random(9), []
        for j in range(13):
            a = rnd.choice((0.45, 0.6, 0.75, 2.4, -0.1)) + rnd.uniform(-0.12, 0.12)
            l = rnd.uniform(0.16, 0.4)
            c = V((rnd.uniform(-0.27, 0.27), rnd.uniform(-0.3, 0.3)))
            d = polar(l / 2, a)
            line = [c + d * (2 * k / 6 - 1) + V((-d.y, d.x)) * (0.06 * (1 - (2 * k / 6 - 1) ** 2)) for k in range(7)]
            if max(max(abs(p.x), abs(p.y)) for p in line) < 0.48:
                out.append((streak(line, [0.0135 * q for q in (0.2, 0.7, 1, 1, 0.9, 0.6, 0.15)]), 0.45 + 0.055 * j))
        return out
    if key == 'DENTSOFT':
        return [bowl(0.42, (0, 0), 1.9, 4, 0.055, 0.86, 0.4)]
    if key == 'DENTLONG':
        return [bowl(0.46, (0, 0), 1.6, 7, 0.02, 0.36, 0.3)]
    if key == 'DENTPINCH':
        fold = [(-0.34, -0.15), (-0.18, -0.06), (0.0, 0.0), (0.18, 0.07), (0.35, 0.17)]
        return [bowl(0.43, (0, 0), 1.5, 11, 0.06, 0.74, 0.45), (streak(fold, [0.008, 0.045, 0.07, 0.045, 0.008]), 1.95),
                (streak(fold, [0.004, 0.014, 0.02, 0.014, 0.004]), 2.6), crack(jag((0.33, 0.16), (0.47, 0.24), 3, 0.05, 2), 0.014, 0.9, 1.0, 0.1)]
    if key == 'DENTHAIL':
        return [bowl(r, c, r * 11, j, 0.03, 1.0) for j, (r, c) in enumerate(((0.16, (-0.22, 0.17)), (0.12, (0.22, -0.2)), (0.1, (0.24, 0.25)), (0.085, (-0.18, -0.25)),
                                                                          (0.065, (0.02, -0.02)), (0.05, (0.4, 0.03)), (0.045, (-0.42, -0.08)), (0.04, (0.02, 0.4))))]
    if key == 'BULLETHITS':
        out = []
        for j, (r, c) in enumerate(((0.19, (-0.22, -0.16)), (0.165, (0.24, -0.02)), (0.15, (-0.05, 0.28)))):
            out += [bowl(r, c, 1.0, j + 2, 0.04), P(shard(40 + j, 15, r * 0.4, r * 0.4, c, 0.14), 3.4, 0.004)]
            for a in (0.5 + j, 2.4 + j, 4.3 + j):
                out.append(crack(jag(V(c) + polar(r * 0.5, a), V(c) + polar(r * 1.22, a + 0.15), 3, 0.08, j), 0.014, 1.6, 1.0, 0.1))
        return out
    raise KeyError(key)
