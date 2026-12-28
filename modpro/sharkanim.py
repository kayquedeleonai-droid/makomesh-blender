# Mako Mesh — The swimming shark shown while Mako updates (pure geometry)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""The Mako shark that swims while Mako updates: pure geometry (no bpy), shared by the panel (GPU) and the
preview generator (cairo).

shark(t) gives the outline of a mako shark in side view, head to the right, about 2.6 units long, for time t in
seconds: the body undulates more toward the tail, the lunate tail sweeps, the whole fish bobs a little.
streaks(t) gives the speed lines that rush past behind it, so it reads as fast while staying in place.
"""
import math

SWIM_HZ = 2.2          # tail beats per second


def _h(x):
    """Half thickness of the body at x in [-1, 1] (tail stalk at -1, snout at +1)."""
    if x <= -1.0 or x >= 1.0:
        return 0.0
    b = (1 + x) ** 0.62 * (1 - x) ** 0.92
    return 0.27 * b / 1.0255           # normalised: a stocky mako, thickest ~0.27


def _sway(x, t):
    k = ((1 - x) / 2) ** 2.2                       # nothing at the snout, most at the tail
    return 0.075 * k * math.sin(2 * math.pi * SWIM_HZ * t - (1 - x) * 2.6)


def _bob(t):
    return 0.025 * math.sin(2 * math.pi * 0.55 * t)


def shark(t, n=44):
    """{part: [(x, y), ...]} closed outlines: body, belly (lighter underside), dorsal, pectoral, tail, eye (centre +
    radius), gills (open polylines)."""
    bob = _bob(t)
    xs = [-1 + 2 * (i / n) ** 1.0 for i in range(n + 1)]
    top, bot, belly = [], [], []
    for x in xs:
        s = _sway(x, t) + bob
        snout_drop = 0.05 * max(0.0, x - 0.55) / 0.45          # the conical snout points slightly down
        top.append((x, s + _h(x) * 1.0 - snout_drop * 0.6))
        bot.append((x, s - _h(x) * 0.82 - snout_drop * 0.2))
        belly.append((x, s - _h(x) * 0.18 - snout_drop * 0.3))
    body = top + list(reversed(bot))
    under = belly + list(reversed(bot))

    def at(x):
        return _sway(x, t) + bob

    # first dorsal fin, swept back
    xd = 0.02
    yd = at(xd) + _h(xd)
    dorsal = [(xd + 0.17, yd - 0.02), (xd - 0.04, yd + 0.33), (xd - 0.13, yd + 0.31), (xd - 0.18, yd - 0.02)]
    # long pectoral fin
    xp = 0.32
    yp = at(xp) - _h(xp) * 0.55
    pectoral = [(xp + 0.10, yp), (xp - 0.28, yp - 0.36), (xp - 0.33, yp - 0.33), (xp - 0.08, yp + 0.02)]
    # lunate tail: two lobes around the stalk, turning with the beat
    xt = -0.97
    yt = at(xt)
    ang = 0.32 * math.cos(2 * math.pi * SWIM_HZ * t - 2 * 2.6 + 0.6)
    ca, sa = math.cos(ang), math.sin(ang)
    lobes = [(0.03, 0.04), (-0.17, 0.21), (-0.36, 0.47), (-0.29, 0.49), (-0.11, 0.15), (-0.08, 0.0),
             (-0.11, -0.12), (-0.30, -0.39), (-0.35, -0.37), (-0.15, -0.19), (0.03, -0.04)]
    tail = [(xt + px * ca - py * sa, yt + px * sa + py * ca) for px, py in lobes]
    # small second dorsal / anal fins near the stalk
    xs2 = -0.72
    second = [(xs2 + 0.05, at(xs2) + _h(xs2)), (xs2 - 0.04, at(xs2) + _h(xs2) + 0.07), (xs2 - 0.07, at(xs2) + _h(xs2))]
    anal = [(xs2 + 0.04, at(xs2) - _h(xs2) * 0.82), (xs2 - 0.04, at(xs2) - _h(xs2) * 0.82 - 0.06),
            (xs2 - 0.07, at(xs2) - _h(xs2) * 0.82)]
    ex = 0.74
    eye = (ex, at(ex) + _h(ex) * 0.25, 0.022)
    gills = []
    for k in range(4):
        gx = 0.50 - k * 0.055
        gy = at(gx)
        gills.append([(gx + 0.015, gy + _h(gx) * 0.45), (gx - 0.012, gy - _h(gx) * 0.35)])
    return {"body": body, "belly": under, "dorsal": dorsal, "pectoral": pectoral, "tail": tail,
            "second": second, "anal": anal, "eye": eye, "gills": gills}


def streaks(t, count=14, width=4.4, seed=7):
    """Speed lines rushing left behind the shark: [(x0, x1, y, alpha, thickness)] in shark units, x in
    [-width/2, width/2]."""
    out = []
    r = seed
    for i in range(count):
        r = (r * 1103515245 + 12345) & 0x7fffffff
        y = ((r % 1000) / 1000 - 0.5) * 1.15
        r = (r * 1103515245 + 12345) & 0x7fffffff
        speed = 2.2 + (r % 1000) / 1000 * 3.2
        r = (r * 1103515245 + 12345) & 0x7fffffff
        length = 0.35 + (r % 1000) / 1000 * 0.9
        r = (r * 1103515245 + 12345) & 0x7fffffff
        phase = (r % 1000) / 1000
        span = width + length
        x1 = width / 2 - ((t * speed / span + phase) % 1.0) * span
        x0 = x1 + length
        alpha = 0.18 + 0.5 * (speed - 2.2) / 3.2
        out.append((x0, x1, y, alpha, 0.008 + 0.012 * (speed - 2.2) / 3.2))
    return out


def fit(pts, cx, cy, scale, flip_y=False):
    sy = -scale if flip_y else scale
    return [(cx + x * scale, cy + y * sy) for x, y in pts]
