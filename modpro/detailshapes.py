# Mako Mesh — Detail shapes: the catalog of hard-surface shapes Pattern Fill and Detail Stamp use
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""A shape is drawn in a cell of size 1 around 0 and scaled to the pattern's pitch. build(key, gap, width, corner) gives
(variants, thinnest part, thinnest wall). A variant is a list of pieces (ring function, depth factor) or (ring function,
depth factor, island function): ring(g) is the piece's outline grown by g, always with the same number of points; an
island is left standing in its middle (a screw head in its bore, a hatch inside its gap). A pattern with several
variants mixes them; an empty variant is a rest."""
import math

from mathutils import Matrix, Vector

V = Vector
DETAIL = 1          # multiplies the points of every curve (2: single stencils; 1: patterns with many cells)


def ngon(n, r, rot=0.0, c=(0, 0)):
    n = n * DETAIL if n >= 16 else n            # a circle; fewer sides are a real polygon
    return [V((c[0] + math.cos(rot + math.tau * k / n) * r, c[1] + math.sin(rot + math.tau * k / n) * r))
            for k in range(n)]


def rect(w, h, c=(0, 0)):
    a, b = w / 2, h / 2
    return [V((c[0] + x, c[1] + y)) for x, y in ((-a, -b), (a, -b), (a, b), (-a, b))]


def chamfered(w, h, k, c=(0, 0), corners="1111"):
    """A rectangle with cut corners (bottom-left, bottom-right, top-right, top-left)."""
    a, b = w / 2, h / 2
    out = []
    for on, (x, y), (p, q) in zip(corners, ((-a, -b), (a, -b), (a, b), (-a, b)),
                                  (((0, k), (k, 0)), ((-k, 0), (0, k)), ((0, -k), (-k, 0)), ((k, 0), (0, -k)))):
        out += [V((c[0] + x + d[0], c[1] + y + d[1])) for d in (p, q)] if on == "1" else [V((c[0] + x, c[1] + y))]
    return out


def turned(ring, a, c=(0, 0)):
    m = Matrix.Rotation(a, 2)
    return [m @ p + V(c) for p in ring]


def stroke(pts, w):
    """A polyline as a closed outline of width w (mitred turns, flat ends)."""
    pts = [V(p) for p in pts]
    left, right = [], []
    for i, p in enumerate(pts):
        d0 = (p - pts[i - 1]).normalized() if i else (pts[1] - p).normalized()
        d1 = (pts[i + 1] - p).normalized() if i < len(pts) - 1 else d0
        n0 = V((-d0.y, d0.x))
        m = n0 + V((-d1.y, d1.x))
        m = m * (w / 2 / m.dot(n0))
        left.append(p + m)
        right.append(p - m)
    return right + left[::-1]


def arc_band(r0, r1, a0, a1, seg=None):
    seg = (seg or max(3, int(abs(a1 - a0) / 0.14))) * DETAIL
    an = [a0 + (a1 - a0) * k / seg for k in range(seg + 1)]
    return [V((math.cos(a) * r1, math.sin(a) * r1)) for a in an] + \
        [V((math.cos(a) * r0, math.sin(a) * r0)) for a in reversed(an)]


def capsule(length, width, seg=6):
    seg = seg * DETAIL
    r = width / 2
    h = max(length / 2 - r, 0.0)
    out = [V((h + math.cos(a) * r, math.sin(a) * r))
           for a in (-math.pi / 2 + math.pi * k / seg for k in range(seg + 1))]
    return out + [-p for p in out]


def star3(reach, width, seg=6):
    """Three rounded arms at 90°, 210° and 330°: one closed ring."""
    seg = seg * DETAIL
    h = width / 2
    out = []
    for k in range(3):
        a = math.pi / 2 + k * math.tau / 3
        c = V((math.cos(a), math.sin(a))) * max(reach - h, h)
        out += [c + V((math.cos(t), math.sin(t))) * h
                for t in (a - math.pi / 2 + math.pi * j / seg for j in range(seg + 1))]
        b = a + math.pi / 3
        out.append(V((math.cos(b), math.sin(b))) * (h / math.sin(math.pi / 3)))
    return out


def cross(size, width):
    a, b = size / 2, width / 2
    return [V(p) for p in ((b, -a), (b, -b), (a, -b), (a, b), (b, b), (b, a), (-b, a), (-b, b), (-a, b), (-a, -b),
                           (-b, -b), (-b, -a))]


def offset_ring(ring, d):
    """The ring moved outwards by d (mitred corners)."""
    if abs(d) < 1e-12:
        return [p.copy() for p in ring]
    out, n = [], len(ring)
    for i, p in enumerate(ring):
        e0 = (p - ring[i - 1]).normalized()
        e1 = (ring[(i + 1) % n] - p).normalized()
        n0 = V((e0.y, -e0.x))
        m = n0 + V((e1.y, -e1.x))
        k = m.dot(n0)
        out.append(p + (m * (d / k) if k > 0.15 else n0 * d))
    return out


def round_ring(ring, r, seg=5, grow=0.0, least=1e-6):
    """Every corner of the ring as an arc: radius r, plus grow on outer corners and minus it on inner ones, so rings of
    different sizes run parallel. Always the same number of points per corner."""
    seg = seg * DETAIL
    out, n = [], len(ring)
    for i, p in enumerate(ring):
        a, b = ring[i - 1] - p, ring[(i + 1) % n] - p
        la, lb = a.length, b.length
        a, b = a / la, b / lb
        ang = math.acos(max(-1.0, min(1.0, a.dot(b))))
        outer = a.x * b.y - a.y * b.x < 0                         # counter-clockwise ring: a corner that sticks out
        rad = max(r + (grow if outer else -grow), least)
        t = min(rad / math.tan(ang / 2), 0.48 * la, 0.48 * lb)
        q0, q1 = p + a * t, p + b * t
        c = p + (a + b).normalized() * (t / math.cos(ang / 2))
        v0, v1 = q0 - c, q1 - c
        full = math.acos(max(-1.0, min(1.0, v0.normalized().dot(v1.normalized()))))
        side = 1 if v0.x * v1.y - v0.y * v1.x > 0 else -1
        for k in range(seg + 1):
            th = side * full * k / seg
            out.append(c + V((v0.x * math.cos(th) - v0.y * math.sin(th), v0.x * math.sin(th) + v0.y * math.cos(th))))
    return out


# ---------------------------------------------------------------- the catalog
# key: (name, tip, family, lattice, first Across, through?)
C = {}
DEPTH = {"Grids": 0.25, "Vents": 0.2, "Sci-fi": 0.1, "Fasteners": 0.12, "Details": 0.06, "Markings": 0.04}   # of a cell


def _add(key, name, tip, family, lattice='SQUARE', across=8, through=True):
    C[key] = (name, tip, family, lattice, across, through)


for _a in (
    ('DOT', "Dots", "Round holes", "Grids"),
    ('DOTSTAG', "Dots Staggered", "Round holes in offset rows: a speaker grille", "Grids", 'HEX'),
    ('HEX', "Hex", "Hexagons on a square grid", "Grids"),
    ('HONEYCOMB', "Honeycomb", "Hexagons nested with an even wall between them", "Grids", 'HEX'),
    ('SQUARE', "Squares", "Square holes", "Grids"),
    ('DIAMOND', "Diamonds", "Squares on their corner, nested", "Grids", 'BRICK2'),
    ('OCTAGON', "Octagons", "Octagons with a small square between them", "Grids", 'SQUARE', 6),
    ('TRIANGLE', "Triangles", "Triangles, one up and one down: a truss", "Grids", 'TRI', 4),
    ('CROSS', "Crosses", "Plus-shaped holes", "Grids"),
    ('SLOT', "Slots", "Rounded slots, staggered like a vent", "Vents", 'SLOT', 5),
    ('LOUVER', "Louvers", "Long bars side by side", "Vents", 'SQUARE', 2),
    ('SLANT', "Slanted Bars", "Leaning bars in a row", "Vents", 'SQUARE', 3),
    ('HAZARD', "Hazard Stripes", "Wide leaning stripes with flat ends", "Markings", 'SQUARE', 2, False),
    ('CHEVRON', "Chevrons", "Rows of V shapes", "Vents", 'SQUARE', 5),
    ('HERRING', "Herringbone", "Slots that lean left and right in turn", "Vents", 'ALT', 6),
    ('TRISKELE', "Y Slots", "Three-armed slots, nested", "Sci-fi", 'HEX'),
    ('CUBES', "Cube Lattice", "Thin three-armed grooves that read as stacked cubes", "Sci-fi", 'HEX', 5),
    ('XPANEL', "X Panel", "Four rounded triangles around an X brace; tiles without a seam", "Sci-fi", 'SQUARE', 1, False),
    ('TRUSS', "Truss Frame", "Two triangles and a diagonal brace per tile", "Sci-fi", 'ALT', 2, False),
    ('BRICK', "Tech Bricks", "Plates with two cut corners, in offset rows", "Sci-fi", 'BRICK', 4, False),
    ('SCALES', "Armor Scales", "Pointed plates, overlapping rows", "Sci-fi", 'BRICK', 5, False),
    ('ARROWS', "Arrows", "Arrow heads in a row", "Markings", 'SQUARE', 5, False),
    ('GREEBLE', "Greeble", "Small machine details mixed at random: ports, slots, dots, plates", "Sci-fi", 'MIX', 5, False),
    ('CIRCUIT', "Circuit", "Traces and pads mixed at random", "Sci-fi", 'MIX', 6, False),
    ('DATA', "Data Dashes", "Dashes of different lengths, like a readout", "Sci-fi", 'MIX', 7, False),
    ('SOCKET', "Hex Socket", "A round recess with a hex key hole", "Fasteners", 'SQUARE', 2, False),
    ('PHILLIPS', "Cross Screw", "A round recess with a cross drive", "Fasteners", 'SQUARE', 2, False),
    ('FLATSCREW', "Slot Screw", "A round recess with a straight slot", "Fasteners", 'SQUARE', 2, False),
    ('TORX', "Star Screw", "A round recess with a six-point drive", "Fasteners", 'SQUARE', 2, False),
    ('BOLTS4', "Bolt Pattern", "Four bolt holes around a bore", "Fasteners", 'SQUARE', 1),
    ('FLANGE', "Flange", "Eight holes around a bore", "Fasteners", 'SQUARE', 1),
    ('FAN', "Fan Vent", "Curved blades around a hub", "Details", 'SQUARE', 1),
    ('TURBINE', "Radial Slots", "Straight slots around the middle", "Details", 'SQUARE', 1),
    ('SPEAKER', "Speaker", "Dots in rings", "Details", 'SQUARE', 1),
    ('ROUNDVENT', "Round Vent", "Horizontal slots inside a circle", "Details", 'SQUARE', 1),
    ('RINGS', "Split Rings", "Two broken rings around a dot", "Details", 'SQUARE', 1, False),
    ('RADAR', "Radar", "Arcs that open to one side", "Markings", 'SQUARE', 1, False),
    ('RETICLE', "Reticle", "A ring in four parts with cross marks", "Markings", 'SQUARE', 1, False),
    ('BRACKETS', "Corner Brackets", "Four corner marks", "Markings", 'SQUARE', 1, False),
    ('HATCH', "Hatch", "A cut-corner panel with four bolts", "Details", 'SQUARE', 1, False),
    ('HANDLE', "Pull Handle", "A recess with a deeper finger slot", "Details", 'SQUARE', 1, False),
    ('PORTS', "Port Row", "A connector row: two ports and four pins", "Details", 'SQUARE', 1, False),
    ('TRIPLE', "Triple Slash", "Three leaning cuts", "Markings", 'SQUARE', 1, False),
    ('CHEV3', "Triple Chevron", "Three arrows, one after the other", "Markings", 'SQUARE', 1, False),
    ('KEYHOLE', "Keyhole Plate", "A plate with a round hole and a slot", "Details", 'SQUARE', 1, False),
    ('DATABAR', "Data Bar", "A bar-code strip", "Markings", 'SQUARE', 1, False),
    ('ARROWUP', "Arrow", "One arrow", "Markings", 'SQUARE', 1, False),
):
    _add(*_a)


def _torx(r0, r1):
    return [V((math.cos(a), math.sin(a))) * (r1 if k % 2 == 0 else r0)
            for k, a in ((k, math.tau * k / 12) for k in range(12))]


def build(key, gap=0.4, width=0.28, corner=0.25):
    if key in {'GREEBLE', 'DATA'}:
        gap = min(gap, 0.6)                      # their small parts close up past this
    w = 1 - gap
    r = corner * w * 0.22

    def P(ring, k=1.0, rad=None, seg=5):                # a polygon with the shape's corner rounding
        q = r if rad is None else rad
        return ((lambda g: round_ring(offset_ring(ring, g), q, seg, grow=g, least=2e-3)) if q > 0 else
                (lambda g: offset_ring(ring, g))), k

    def G(make, t, k=1.0):                       # a groove of width t around an island: make(grow) -> ring
        return make, k, lambda g: make(-t - g)

    def R(ring, k=1.0):                          # drawn as it is
        return (lambda g: offset_ring(ring, g)), k

    def D(rad, c=(0, 0), k=1.0, n=24):
        return (lambda g: ngon(n, rad + g, 0, c)), k

    def S(length, t, a=0.0, c=(0, 0), k=1.0):    # a rounded slot
        return (lambda g: turned(capsule(length + 2 * g, t + 2 * g), a, c)), k

    s3, pi = math.sqrt(3), math.pi
    if key in {'DOT', 'DOTSTAG'}:
        return [[D(w / 2)]], w, gap
    if key == 'HEX':
        return [[P(ngon(6, w / 2))]], w, gap
    if key == 'HONEYCOMB':
        return [[P(ngon(6, w / s3, pi / 6))]], w, gap
    if key == 'SQUARE':
        return [[P(rect(w, w))]], w, gap
    if key == 'DIAMOND':
        return [[P(ngon(4, 0.5 - gap * 0.5 * 0.707))]], w * 0.7, gap * 0.5
    if key == 'OCTAGON':
        c = 0.29
        q = chamfered(w, w, w * c)
        return [[P(q), P(ngon(4, max(c * 0.75 - gap * 0.25, 0.05), 0, (0.5, 0.5)))]], w * 0.3, gap * 0.4
    if key == 'TRIANGLE':
        return [[P(offset_ring(ngon(3, 1 / s3, pi / 2), -gap * 0.29))]], w * 0.5, gap * 0.5
    if key == 'CROSS':
        t = min(width * 0.65, w * 0.8)
        a = min(w * 1.17, 0.94)
        return [[P(cross(a, t))]], t, 1 - a
    if key == 'SLOT':
        t, a = min(width * 0.65, w), min(w * 1.2, 0.94)
        return [[S(a, t)]], t, min(1 - a, 0.5 - min(t, 0.45))
    if key == 'LOUVER':
        t = 0.2 * (1 - gap)
        return [[S(1 - 0.35 * gap, t, 0, (0, -0.4 + 0.2 * k)) for k in range(5)]], t, 0.2 * gap
    if key == 'SLANT':
        t = 0.25 * (1 - gap)
        return [[S(0.8, t, 1.05, (-0.375 + 0.25 * k, 0)) for k in range(4)]], t * 0.8, 0.12 * gap
    if key == 'HAZARD':
        h, d = 0.42, 0.22                       # leaning flat bars, all inside the cell, so the next tile goes on
        t = d * (1 - gap * 1.25) if gap < 0.7 else 0.03
        return [[R([V((x - 0.1 - t / 2, -h)), V((x - 0.1 + t / 2, -h)), V((x + 0.1 + t / 2, h)), V((x + 0.1 - t / 2, h))])
                 for x in (d * (k - 1.5) for k in range(4))]], t * 0.7, d - t
    if key == 'CHEVRON':
        t, a = min(width * 0.47, 0.4), min(w * 1.27, 0.9) / 2
        return [[P(stroke([(-a, -a * 0.5), (0, a * 0.5), (a, -a * 0.5)], t), rad=r * 0.5)]], t, (1 - 2 * a) * 0.8
    if key == 'HERRING':
        t = min(width * 0.9, 0.5 * w)
        return [[S(w * 1.15, t, 0.785)], [S(w * 1.15, t, -0.785)]], t, gap * 0.3
    if key in {'TRISKELE', 'CUBES'}:
        cubes = key == 'CUBES'
        t = width * (0.32 if cubes else 0.57)
        # three tips meet between the cells: keep them apart, and the chamfer inside what is left between them
        apart = max(gap / s3 * (0.25 if cubes else 0.45), (0.03 + t) / s3 - t / 2)
        reach = 1 / s3 - apart
        t = min(t, reach * 0.9)
        return [[((lambda g: star3(reach + g, t + 2 * g)), 1.0)]], t, s3 * (apart + t / 2) - t
    if key == 'XPANEL':
        tri = offset_ring([V((-0.5, -0.5)), V((0.5, -0.5)), V((0, 0))], -gap * 0.25)
        return [[P(turned(tri, k * pi / 2), rad=corner * 0.24, seg=9) for k in range(4)]], w * 0.4, gap * 0.5
    if key == 'TRUSS':
        a = offset_ring([V((-0.5, -0.5)), V((0.5, -0.5)), V((-0.5, 0.5))], -gap * 0.2)
        b = [-p for p in a]
        m = [[V((-p.x, p.y)) for p in reversed(q)] for q in (a, b)]
        return [[P(q, rad=corner * 0.24, seg=8) for q in z] for z in ((a, b), m)], w * 0.4, gap * 0.4
    if key == 'BRICK':
        return [[P(chamfered(1 - gap * 0.35, 0.5 - gap * 0.35, 0.14, corners="0101"), rad=r * 0.4)]], 0.3, gap * 0.35
    if key == 'SCALES':
        h = 0.5 - gap * 0.45
        x = 0.5 - gap * 0.35
        return [[P([V((0, -h)), V((x, -h * 0.35)), V((x, h * 0.62)), V((0, 0.02)), V((-x, h * 0.62)),
                    V((-x, -h * 0.35))], rad=r * 0.3)]], 0.3, gap * 0.25
    if key == 'ARROWS':
        a = w / 2
        return [[P([V((-a, -a)), V((0, -a * 0.35)), V((a, -a)), V((0, a))], rad=r * 0.5)]], w * 0.35, gap
    if key == 'GREEBLE':
        t = 0.14
        return [[P(chamfered(w, w * 0.7, 0.12), rad=0.01), S(w * 0.55, t, 0, (0, 0), 1.8)],
                [S(w, t, 0, (0, y)) for y in (-0.22, 0, 0.22)],
                [D(0.09, (x, y)) for x in (-0.18, 0.18) for y in (-0.18, 0.18)],
                [D(w * 0.42), P(ngon(6, w * 0.22), 1.8, rad=0.01)],
                [P(rect(w, 0.16, (0, 0.2)), rad=0.02), P(chamfered(w, 0.3, 0.1, (0, -0.15), "1010"), rad=0.01)],
                [P(stroke([(-w / 2 + 0.05, -w / 2 + 0.05), (-w / 2 + 0.05, w / 2 - 0.05), (w / 2 - 0.05, w / 2 - 0.05)], 0.1),
                   rad=0.01), D(0.1, (0.1, -0.1))],
                [P(rect(0.1, w * h, (x, 0)), rad=0.015) for x, h in ((-0.2, 0.9), (0, 0.55), (0.2, 0.75))], [], [], []], 0.09, 0.07
    if key == 'CIRCUIT':
        t = 0.05
        e = 0.44
        return [[P(stroke([(-e, 0), (-0.12, 0), (0.12, 0.24), (e, 0.24)], t), rad=0.01), D(0.09, (0.25, -0.12))],
                [P(stroke([(-e, 0.24), (0.1, 0.24)], t), rad=0.01), D(0.1, (0.27, 0.24)),
                 P(stroke([(-e, -0.12), (e, -0.12)], t), rad=0.01)],
                [D(0.12, (-0.2, -0.2)), P(stroke([(-0.2, 0.06), (-0.2, 0.3), (e, 0.3)], t), rad=0.01),
                 P(stroke([(0.05, -0.2), (0.25, -0.2), (0.25, 0.1)], t), rad=0.01)], []], 0.05, 0.05
    if key == 'DATA':
        return [[P(rect(n * 0.9, 0.16, (0, y)), rad=0.02) for n, y in rows] for rows in
                (((1, 0.25), (0.5, -0.25)), ((0.4, 0.25), (0.9, -0.25)), ((0.75, 0.25), (0.25, -0.25)),
                 ((0.2, 0.25), (0.6, -0.25)))], 0.14, 0.09
    # ---- fasteners: a recess and its drive, deeper
    if key in {'SOCKET', 'PHILLIPS', 'FLATSCREW', 'TORX'}:
        head = G(lambda g: ngon(40, 0.44 + g), 0.055)
        drive = {'SOCKET': lambda: P(ngon(6, 0.2), rad=0.0), 'PHILLIPS': lambda: P(cross(0.46, 0.11), rad=0.012),
                 'FLATSCREW': lambda: P(rect(0.6, 0.085), rad=0.008), 'TORX': lambda: P(_torx(0.14, 0.22), rad=0.025)}[key]()
        return [[head, drive]], 0.085, 0.1
    if key == 'BOLTS4':
        return [[D(0.24, n=40)] + [D(0.07, (x, y)) for x in (-0.36, 0.36) for y in (-0.36, 0.36)]], 0.14, 0.15
    if key == 'FLANGE':
        return [[D(0.24, n=40)] + [D(0.05, (math.cos(a) * 0.39, math.sin(a) * 0.39)) for a in
                                   (pi * k / 4 for k in range(8))]], 0.1, 0.08
    # ---- details
    if key == 'FAN':
        n, tw = 9, 0.4
        out = [G(lambda g: ngon(56, 0.49 + g), 0.02), D(0.1)]
        for k in range(n):
            a = math.tau * k / n
            rr = [0.17 + 0.26 * j / (6 * DETAIL) for j in range(6 * DETAIL + 1)]
            land = 0.028 + 0.03 * gap                       # the metal between two blades, the same all along
            wide = [pi / n - math.asin(land / 2 / q) for q in rr]
            side = [V((math.cos(a + e + tw * (q - 0.17) / 0.26), math.sin(a + e + tw * (q - 0.17) / 0.26))) * q
                    for q, e in zip(rr, wide)]
            other = [V((math.cos(a - e + tw * (q - 0.17) / 0.26), math.sin(a - e + tw * (q - 0.17) / 0.26))) * q
                     for q, e in zip(rr, wide)]
            out.append(R(other + side[::-1]))
        return [out], 0.02, 0.03
    if key == 'TURBINE':
        n = 12
        return [[S(0.24, 0.115 * (1 - gap * 0.4), a, (math.cos(a) * 0.33, math.sin(a) * 0.33))
                 for a in (math.tau * k / n for k in range(n))] + [D(0.1)]], 0.08, 0.05
    if key == 'SPEAKER':
        q = 0.052 * (1 - gap)
        out, d = [G(lambda g: ngon(56, 0.49 + g), 0.02), D(q, n=16)], 0.42 / 4.3
        for j in range(1, 5):
            out += [D(q, (math.cos(a) * j * d, math.sin(a) * j * d), n=16)
                    for a in (math.tau * k / (6 * j) for k in range(6 * j))]
        return [out], 0.02, 0.03
    if key == 'ROUNDVENT':
        out, m = [], 5
        for k in range(m):
            y = (k - (m - 1) / 2) * 0.17
            out.append(S(2 * math.sqrt(0.46 ** 2 - y * y), 0.17 * (1 - gap * 0.75) + 0.0, 0, (0, y)))
        return [out], 0.1, 0.17 * gap * 0.7
    if key == 'RINGS':
        return [[D(0.1)] + [R(arc_band(0.2, 0.25, a + 0.16, a + math.tau / 3 - 0.16)) for a in
                            (math.tau * k / 3 for k in range(3))] +
                 [R(arc_band(0.38, 0.43, a + 0.09, a + math.tau / 3 - 0.09)) for a in (math.tau * k / 3 for k in range(3))]], 0.05, 0.07
    if key == 'RADAR':
        return [[D(0.07, (0, -0.32))] + [R([p + V((0, -0.32)) for p in arc_band(q, q + 0.09, pi / 2 - 0.75, pi / 2 + 0.75)])
                                         for q in (0.2, 0.4, 0.6)]], 0.09, 0.08
    if key == 'RETICLE':
        return [[R(arc_band(0.28, 0.35, pi / 2 * k + 0.2, pi / 2 * (k + 1) - 0.2)) for k in range(4)] +
                [P(turned(rect(0.2, 0.05, (0.37, 0)), pi / 2 * k), rad=0.0) for k in range(4)] + [D(0.04)]], 0.05, 0.03
    if key == 'BRACKETS':
        q, t = 0.42, 0.09
        return [[P(turned(stroke([(q - 0.24, q), (q, q), (q, q - 0.24)], t)[::-1] if False else
                          stroke([(q, q - 0.24), (q, q), (q - 0.24, q)], t), pi / 2 * k), rad=0.01) for k in range(4)]], t, 0.15
    if key == 'HATCH':
        return [[G(lambda g: round_ring(offset_ring(chamfered(0.94, 0.94, 0.14), g), 0.02, grow=g, least=2e-3), 0.03)] +
                [D(0.035, (x, y), 2.0, 16) for x in (-0.3, 0.3) for y in (-0.3, 0.3)]], 0.03, 0.06
    if key == 'HANDLE':
        return [[P(rect(0.92, 0.36), rad=0.14, seg=8), P(rect(0.7, 0.13, (0, 0.05)), 2.6, rad=0.05)]], 0.13, 0.06
    if key == 'PORTS':
        return [[G(lambda g: round_ring(offset_ring(chamfered(0.98, 0.34, 0.07), g), 0.015, grow=g, least=2e-3), 0.02)] +
                [P(chamfered(0.22, 0.16, 0.05, (x, 0.0), "1100"), 2.0, rad=0.01) for x in (-0.3, -0.01)] +
                [D(0.03, (0.22 + 0.12 * i, y), 2.0, 16) for i in range(2) for y in (-0.055, 0.055)]], 0.02, 0.04
    if key == 'TRIPLE':
        return [[P([V((x - 0.2, -0.32)), V((x - 0.08, -0.32)), V((x + 0.2, 0.32)), V((x + 0.08, 0.32))], rad=0.01)
                 for x in (-0.26, 0, 0.26)]], 0.09, 0.1
    if key == 'CHEV3':
        return [[P(stroke([(-0.3, y - 0.13), (0, y + 0.13), (0.3, y - 0.13)], 0.11), rad=0.01) for y in (-0.27, 0, 0.27)]], 0.1, 0.12
    if key == 'KEYHOLE':
        return [[P(chamfered(0.6, 0.9, 0.12), rad=0.02), D(0.13, (0, 0.14), 2.4), S(0.4, 0.13, pi / 2, (0, -0.1), 2.41)]], 0.13, 0.1
    if key == 'DATABAR':
        out, x = [], -0.45
        for a in (0.05, 0.02, 0.08, 0.03, 0.03, 0.07, 0.02, 0.05, 0.09, 0.03, 0.05):
            out.append(P(rect(a, 0.3, (x + a / 2, 0)), rad=0.0))
            x += a + 0.037
        return [out], 0.02, 0.03
    if key == 'ARROWUP':
        return [[P([V((-0.12, -0.44)), V((0.12, -0.44)), V((0.12, 0.02)), V((0.34, 0.02)), V((0, 0.44)), V((-0.34, 0.02)),
                    V((-0.12, 0.02))], rad=0.015)]], 0.2, 0.2
    raise KeyError(key)


def lattice(kind, us, vs, seed=0):
    """[(u, v, turn, variant number)] cell centres covering us x vs cells, centred. Rows are 1 cell apart (or as the
    lattice nests)."""
    import random
    if kind == 'TRI':
        row = math.sqrt(3) / 2
        nr, nc = max(1, int(vs / row + 1e-4)), int(us) * 2 + 3
        out = []
        for j in range(nr):
            y0 = (j - nr / 2) * row
            for i in range(-nc, nc + 1):
                up = (i + j) % 2 == 0
                out.append((i / 2, y0 + (row / 3 if up else 2 * row / 3), 0.0 if up else math.pi, 0))
        return out
    row = {'HEX': math.sqrt(3) / 2, 'SLOT': 0.5, 'BRICK': 0.5, 'BRICK2': 0.5}.get(kind, 1.0)
    stag = kind in {'HEX', 'SLOT', 'BRICK', 'BRICK2'}
    nu, nv = max(1, int(us + 1e-4)), max(1, int(vs / row + 1e-4))
    if kind == 'BRICK2':
        nv = max(1, int((vs - 1) / row + 1 + 1e-4))
    rnd = random.Random(seed)
    out = []
    for j in range(nv):
        k = nu + 1 if stag and j % 2 else nu
        for i in range(k):
            turn, var = 0.0, 0
            if kind == 'MIX':
                turn, var = rnd.randrange(4) * math.pi / 2, rnd.randrange(1000)
            elif kind == 'ALT':
                var = i + j
            out.append((i - (k - 1) / 2, (j - (nv - 1) / 2) * row, turn, var))
    return out
