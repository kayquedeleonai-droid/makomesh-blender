# Mako Mesh — Detail shapes, second catalog: machine parts, panels, vents and seams for Pattern Fill and Detail Stamp
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Same conventions as detailshapes.py: a cell of size 1 around 0, build2(key, gap, width, corner) gives (variants,
thinnest part, thinnest wall), a piece is (ring function of grow, depth factor) or, for a groove around an island that is
left standing, (ring function, depth factor, island function). An empty variant is a rest.
C2: the catalog entries. DEEP2: shapes with pieces that overlap on purpose (they need the Exact solver)."""
import math

from mathutils import Vector

from . import detailshapes as DS

V = Vector
ngon, rect, chamfered, turned, stroke = DS.ngon, DS.rect, DS.chamfered, DS.turned, DS.stroke
arc_band, capsule, offset_ring, round_ring, cross = DS.arc_band, DS.capsule, DS.offset_ring, DS.round_ring, DS.cross


# ---------------------------------------------------------------- helpers
def pts(*p):
    return [V(q) for q in p]


def moved(ring, x, y):
    return [p + V((x, y)) for p in ring]


def flipped(ring):
    """Mirrored left to right, still counter-clockwise."""
    return [V((-p.x, p.y)) for p in reversed(ring)]


def area(ring):
    return sum(ring[i - 1].x * p.y - ring[i - 1].y * p.x for i, p in enumerate(ring)) / 2


def clipped(ring, a, b):
    """The part of a convex ring to the left of the line a -> b."""
    a, d = V(a), V(b) - V(a)
    out = []
    for i, q in enumerate(ring):
        p = ring[i - 1]
        sp, sq = (d.x * (r.y - a.y) - d.y * (r.x - a.x) for r in (p, q))
        if (sp > 1e-9) != (sq > 1e-9):
            out.append(p + (q - p) * (sp / (sp - sq)))
        if sq > 1e-9:
            out.append(q.copy())
    return [p for i, p in enumerate(out) if (p - out[i - 1]).length > 1e-6]


def common(ring, window):
    """Two convex rings: what they share."""
    for i, q in enumerate(window):
        ring = clipped(ring, window[i - 1], q)
        if len(ring) < 3:
            return []
    return ring


def contains(window, p, margin):
    """Is p inside the convex window, margin away from its border?"""
    for i, q in enumerate(window):
        e = (q - window[i - 1]).normalized()
        if e.x * (p.y - q.y) - e.y * (p.x - q.x) < margin:
            return False
    return True


def mesh_in(window, r, pitch, margin):
    """Centres of a honeycomb of holes of radius r that fit in the window."""
    row, out = pitch * math.sqrt(3) / 2, []
    for j in range(-12, 13):
        for i in range(-12, 13):
            p = V(((i + (0.5 if j % 2 else 0.0)) * pitch, j * row))
            if contains(window, p, r + margin):
                out.append(p)
    return out


def scooped(n, size, rot, d, rn, seg=6):
    """A regular pocket, its sides moved in by d, with round bites of radius rn around the corners of the cell."""
    h = math.pi / 2 - math.pi / n
    b = h - math.asin(min(d / rn, 0.98 * math.sin(h)))
    out = []
    seg = seg * DS.DETAIL
    for p in ngon(n, size, rot):
        a = math.atan2(-p.y, -p.x)
        out += [p + V((math.cos(t), math.sin(t))) * rn for t in (a + b - 2 * b * k / seg for k in range(seg + 1))]
    return out


def lens(length, width, seg=8):
    """A tread-plate lozenge: two arcs with blunt tips."""
    seg = seg * DS.DETAIL
    t = [-1 + 2 * k / seg for k in range(seg + 1)]
    low = [V((x * length / 2, -width / 2 * (1 - 0.6 * x * x))) for x in t]
    return low + [-p for p in low]


def moon(r, x0, seg=12):
    """The part of a circle to the right of x0."""
    seg = seg * DS.DETAIL
    a = math.acos(x0 / r)
    return [V((math.cos(t) * r, math.sin(t) * r)) for t in (-a + 2 * a * k / seg for k in range(seg + 1))]


# ---------------------------------------------------------------- the catalog
C2 = {}
for _k, *_r in (
    ('ISOGRID', "Isogrid", "Triangle pockets with round bosses where the ribs meet", "Grids", 'TRI', 3, False),
    ('ORTHOGRID', "Rib Grid", "Square pockets, ribs and a hole in every node", "Grids", 'SQUARE', 4, False),
    ('TREAD', "Tread Plate", "Lozenges that turn left and right: an anti-slip floor", "Grids", 'ALT', 6, False),
    ('TOOTHRAIL', "Toothed Rail", "Cross slots between two guide grooves; runs on along the rail", "Fasteners", 'SQUARE', 1, False),
    ('RAILSLOT', "Rail Slots", "Long slots with a deeper channel: accessory mounts", "Fasteners", 'SQUARE', 2, False),
    ('CBORE', "Counterbore", "Three steps down to a bolt hole", "Fasteners", 'SQUARE', 2, False),
    ('QUARTER', "Quarter-Turn", "A quick-release fastener with its two rivets", "Fasteners", 'SQUARE', 2, False),
    ('PLATES', "Armor Split", "Three interlocked plates with screws; tiles without a seam", "Sci-fi", 'SQUARE', 1, False),
    ('TECHPANEL', "Tech Panels", "Asymmetrical panels with notches, slots and screws, mixed at random", "Sci-fi", 'MIX', 3, False),
    ('MACHINE', "Machine Parts", "Fins, bolts, sockets, pipes and bores mixed at random", "Sci-fi", 'MIX', 4, False),
    ('MARKS', "Service Marks", "Maintenance marks mixed at random: triangles, ticks, targets", "Markings", 'MIX', 5, False),
    ('SLITS', "Slits & Pins", "Sparse small slits and pin holes that break up a plain surface", "Sci-fi", 'MIX', 4, False),
    ('FRAMEVENT', "Framed Vent", "Deep slots in a cut-corner frame", "Details", 'SQUARE', 1, False),
    ('HEXGRILLE', "Hex Grille", "A honeycomb mesh in a frame with two cut corners", "Details", 'SQUARE', 1, False),
    ('XGRILLE', "X Grille", "Four meshed windows around an X brace", "Details", 'SQUARE', 1, False),
    ('INTAKE', "Air Intake", "A tapered mouth with blades that spread out", "Details", 'SQUARE', 1, False),
    ('SCOOP', "Flush Scoop", "A flush air duct that opens to a deep mouth", "Details", 'SQUARE', 1, False),
    ('GILLS', "Gills", "Curved slits, each shorter than the last", "Details", 'SQUARE', 1, True),
    ('CORNERVENT', "Corner Vent", "Diagonal bars that fill a corner", "Details", 'SQUARE', 1, True),
    ('RIBVENT', "Spine Vent", "Swept slats on both sides of a spine", "Details", 'SQUARE', 1, True),
    ('COOLDOTS', "Cooling Holes", "A leaning block of staggered holes", "Details", 'SQUARE', 1, True),
    ('BENTSLOTS', "Bent Slots", "Three slots with a kink", "Details", 'SQUARE', 1, True),
    ('HEATSINK', "Heat Sink", "Two banks of cooling fins in a recess", "Details", 'SQUARE', 1, False),
    ('GRIP', "Grip Serrations", "Leaning grip cuts inside a shaped outline", "Details", 'SQUARE', 1, False),
    ('BRACKET', "Bracket Pockets", "Weight-saving pockets, ribs and a bore, like a milled arm", "Details", 'SQUARE', 1, False),
    ('STEPPED', "Stepped Recess", "Three levels, each one inside the other", "Details", 'SQUARE', 1, False),
    ('ACCESS', "Access Panel", "A panel line with two notches, four screws and a latch", "Details", 'SQUARE', 1, False),
    ('NECKPLATE', "Battery Plate", "A wide plate with a neck and a deeper window", "Details", 'SQUARE', 1, False),
    ('PORTCOVER', "Port Cover", "A small lid with a hinge and a finger notch", "Details", 'SQUARE', 1, False),
    ('LATCH', "Draw Latch", "A latch tongue and its loop in a recess", "Details", 'SQUARE', 1, False),
    ('HINGE', "Hinge", "Two leaves with interlocked knuckles and screws", "Details", 'SQUARE', 1, False),
    ('ANCHOR', "Anchor Slot", "A slot with a bore at its side", "Details", 'SQUARE', 1, False),
    ('HUBCAP', "Bearing Cap", "A round recess with four ports and a hex key", "Details", 'SQUARE', 1, False),
    ('TIEDOWN', "Tie-Down", "A round pan with a bar to hook a strap on", "Details", 'SQUARE', 1, False),
    ('CONNECTOR', "Round Connector", "A keyed cable port with pins", "Details", 'SQUARE', 1, False),
    ('DSHELL', "Pin Connector", "A tapered port with nine pins and two screws", "Details", 'SQUARE', 1, False),
    ('SENSOR', "Sensor Window", "A rounded window with a lens and small emitters", "Details", 'SQUARE', 1, False),
    ('STEPSEAM', "Step Seam", "A panel line that steps, with pins on both sides", "Details", 'SQUARE', 1, False),
    ('LOCKSEAM', "Interlock Seam", "A dovetail joint line between two plates", "Details", 'SQUARE', 1, False),
    ('HEXCORE', "Hex Core", "Hexagon segments around a core", "Details", 'SQUARE', 1, False),
):
    C2[_k] = tuple(_r)

DEEP2 = {'RAILSLOT', 'CBORE', 'FRAMEVENT', 'HEXGRILLE', 'XGRILLE', 'INTAKE', 'SCOOP', 'HEATSINK',
         'STEPPED', 'PORTCOVER', 'LATCH', 'HINGE', 'ANCHOR', 'TIEDOWN', 'CONNECTOR', 'DSHELL', 'SENSOR'}


def build2(key, gap=0.4, width=0.28, corner=0.25):
    w = 1 - gap
    pi = math.pi

    def P(ring, k=1.0, rad=0.012, seg=5):               # a polygon with rounded corners
        return ((lambda g: round_ring(offset_ring(ring, g), rad, seg, grow=g, least=2e-3)) if rad > 0 else
                (lambda g: offset_ring(ring, g))), k

    def R(ring, k=1.0):                          # drawn as it is
        return (lambda g: offset_ring(ring, g)), k

    def D(rad, c=(0, 0), k=1.0, n=24):
        return (lambda g: ngon(n, rad + g, 0, c)), k

    def S(length, t, a=0.0, c=(0, 0), k=1.0, seg=6):    # a rounded slot
        return (lambda g: turned(capsule(length + 2 * g, t + 2 * g, seg), a, c)), k

    def G(ring, t, k=1.0, rad=0.012, seg=5):     # a groove of width t just inside a polygon; its middle stays
        make = P(ring, k, rad, seg)[0]
        return make, k, lambda g: make(-t - g)

    def GD(rad, t, c=(0, 0), k=1.0, n=32):       # the same around a disc
        return (lambda g: ngon(n, rad + g, 0, c)), k, (lambda g: ngon(n, rad - t - g, 0, c))

    soft = corner * 0.16                         # the Corner Round setting for plates and frames (0.04 by default)

    # ---- grids
    if key == 'ISOGRID':
        d, rn = gap * 0.14, 0.14 + 0.2 * gap
        return [[R(scooped(3, 1 / math.sqrt(3), pi / 2, d, rn))]], 0.3, 2 * d
    if key == 'ORTHOGRID':
        d, rn = gap * 0.14, 0.14 + 0.2 * gap
        return [[R(scooped(4, math.sqrt(0.5), pi / 4, d, rn)), D(rn * 0.45, (0.5, 0.5))]], rn * 0.9, min(2 * d, rn * 0.55)
    if key == 'TREAD':
        n = 0.25 + 0.95 * w
        t = min(width * 0.95, n * 0.36)
        return [[R(turned(lens(n, t), a))] for a in (pi / 4, -pi / 4)], t * 0.5, gap * 0.35
    # ---- fasteners and rails
    if key == 'TOOTHRAIL':
        t = 0.25 * (1 - min(0.1 + gap * 0.85, 0.85))
        return [[P(chamfered(t, 0.72, t * 0.3, (-0.375 + 0.25 * i, 0)), rad=0.0) for i in range(4)] +
                [S(0.94, 0.05, 0, (0, y)) for y in (-0.44, 0.44)]], min(t, 0.05), min(0.055, 0.25 - t)
    if key == 'RAILSLOT':
        t = min(0.5 * w, 0.36)
        return [[q for y in (-0.25, 0.25) for q in (S(0.88, t, 0, (0, y)), S(0.88 - t * 0.9, t * 0.42, 0, (0, y), 2.4))]], \
            t * 0.42, min(t * 0.29, 0.12, 0.5 - t)
    if key == 'CBORE':
        return [[D(0.44, n=40), D(0.28, k=1.8, n=32), D(0.14, k=2.8)]], 0.28, 0.12
    if key == 'QUARTER':
        r, h, e, f = 0.12, 0.045, 0.26, math.asin(0.045 / 0.12)
        half = pts((e, -h), (e, h)) + [V((math.cos(a) * r, math.sin(a) * r)) for a in
                                       (f + (pi - 2 * f) * i / 8 for i in range(9))]
        return [[GD(0.36, 0.045, n=40), R(turned(half + [-p for p in half], pi / 4), 2.0)] +
                [D(0.045, (s * 0.38, -s * 0.38), n=16) for s in (-1, 1)]], 0.045, 0.055
    # ---- tiles and mixes
    if key == 'PLATES':
        t = 0.02 + 0.02 * gap
        return [[P(stroke(q, t), rad=0.0) for q in (
            [(-0.48, 0.1), (-0.12, 0.1), (0.08, 0.3), (0.3, 0.3), (0.42, 0.1), (0.48, 0.1)],
            [(-0.1, 0.48), (-0.1, 0.37), (-0.04, 0.31), (-0.04, 0.265)],
            [(0.19, 0.25), (0.19, -0.02), (-0.1, -0.31), (-0.1, -0.48)])] +
                [D(0.022, c, n=12) for c in ((-0.42, 0.42), (-0.18, 0.18), (0.42, 0.42), (-0.42, 0.02), (0.27, 0.22), (-0.42, -0.42), (-0.18, -0.42), (0.42, -0.42))] +
                [S(0.16, 0.035, 0, (0.33, -0.33)), S(0.16, 0.035, 0, (0.33, -0.25))]], t, 0.03
    if key == 'TECHPANEL':
        a, t = 0.45, 0.035
        big = pts((-a, -a), (0.1, -a), (0.18, -0.35), (a, -0.35), (a, 0.2), (0.2, a), (-a, a))
        ell = pts((-a, -a), (a, -a), (a, -0.1), (0.05, -0.1), (-0.1, 0.05), (-0.1, a), (-a, a))
        notch = pts((-a, -0.3), (-0.3, -a), (a, -a), (a, 0.3), (0.3, 0.3), (0.3, a), (-a, a), (-a, 0.14), (-0.37, 0.06),
                    (-0.37, -0.1), (-a, -0.18))
        slash = rect(2 * a, 2 * a)
        return [
            [G(big, t)] + [S(0.34, 0.055, 0, (-0.16, y)) for y in (0.0, 0.11, 0.22)] + [D(0.035, c, n=16) for c in ((0.33, -0.23), (-0.34, -0.33))],
            [G(ell, t), G(chamfered(0.44, 0.44, 0.14, (0.23, 0.23), "1000"), t), D(0.1, (0.25, 0.25), n=20),
             S(0.44, 0.055, pi / 2, (-0.28, 0.14)), D(0.035, (0.33, -0.28), n=16)],
            [G(clipped(slash, (-0.26, -a), (0.24, a)), t), G(clipped(slash, (0.3, a), (-0.2, -a)), t),
             D(0.035, (0.34, -0.33), n=16), D(0.035, (-0.34, 0.33), n=16), P(rect(0.07, 0.3, (0.31, 0.05)))],
            [G(notch, t), G(chamfered(0.42, 0.36, 0.1, (0.05, -0.05), "0101"), t), D(0.035, (-0.33, 0.33), n=16),
             D(0.035, (0.34, -0.34), n=16)],
            [P(pts((-a, 0.02), (0, 0.02), (0.14, 0.16), (a, 0.16), (a, a), (-a, a))),
             G(pts((-a, -a), (a, -a), (a, 0.1), (0.165, 0.1), (0.025, -0.04), (-a, -0.04)), t),
             S(0.3, 0.055, 0, (-0.2, -0.25)), D(0.035, (0.34, -0.33), n=16)],
            [G(chamfered(0.9, 0.5, 0.16, (0, 0.2), "0001"), t)] +
            [P(rect(0.1, 0.22, (x, -0.28))) for x in (-0.4, -0.24, -0.08)] + [S(0.34, 0.1, 0, (0.24, -0.28)), P(rect(0.5, 0.1, (0.08, 0.2)))],
        ], t, 0.045
    if key == 'MACHINE':
        fins = [P(rect(0.08, 0.8 if i % 2 else 0.64, ((i - 2) * 0.18, 0)), rad=0.01) for i in range(5)]
        pipe = stroke([(-0.3, -0.42), (-0.3, 0.1), (-0.1, 0.3), (0.42, 0.3)], 0.2)
        return [
            fins,
            [GD(0.34, 0.06, (-0.06, 0.06)), P(ngon(6, 0.16, 0, (-0.06, 0.06)), 1.6, 0.0), D(0.06, (0.35, -0.35), n=16)],
            [G(chamfered(0.86, 0.5, 0.12, (0, 0.14), "1100"), 0.05)] +
            [D(0.045, (x, y), n=16) for x in (-0.24, -0.08, 0.08, 0.24) for y in (0.07, 0.23)] + [S(0.6, 0.09, 0, (0, -0.3))],
            [((lambda g: moved(capsule(0.84 + 2 * g, 0.34 + 2 * g, 12), 0, 0.2)), 1.0,
              (lambda g: moved(capsule(0.84 - 0.1 - 2 * g, 0.34 - 0.1 - 2 * g, 12), 0, 0.2))),
             D(0.07, (0.25, 0.2)), S(0.28, 0.07, 0, (-0.08, 0.2)), D(0.14, (-0.27, -0.24)), P(rect(0.44, 0.16, (0.18, -0.24)))],
            [P(pipe, rad=0.03), GD(0.17, 0.05, (0.2, -0.16), n=24), D(0.05, (0.2, -0.16), n=16)],
            [G(pts((-0.42, -0.42), (0.42, -0.42), (-0.42, 0.42)), 0.055, rad=0.05), D(0.09, (-0.2, -0.2)), D(0.13, (0.25, 0.25))],
        ], 0.05, 0.05
    if key == 'MARKS':
        tri = offset_ring(ngon(3, 0.34, pi / 2, (0, -0.04)), 0.0)
        return [
            [P(tri, rad=0.02)],
            [R([V((0, 0)) + p for p in ([V((0.03 * s, 0.03 * s))] + [V((s * 0.03 + s * math.cos(t) * 0.3, s * 0.03 + s * math.sin(t) * 0.3))
                                        for t in (pi / 2 * i / 6 for i in range(7))])]) for s in (-1, 1)],
            [P(stroke([(0.34, -0.1), (0.34, 0.34), (-0.1, 0.34)], 0.08), rad=0.0), D(0.06, (0.12, 0.12), n=16)],
            [P(rect(0.07, h, (x, h / 2 - 0.3)), rad=0.0) for x, h in ((-0.3, 0.6), (-0.15, 0.3), (0, 0.45), (0.15, 0.3), (0.3, 0.6))],
            [P(pts((x - 0.14, -0.2), (x - 0.02, -0.2), (x + 0.14, 0.2), (x + 0.02, 0.2)), rad=0.0) for x in (-0.22, 0, 0.22)],
            [P(cross(0.5, 0.09), rad=0.0)] + [D(0.045, (x, x2), n=16) for x in (-0.2, 0.2) for x2 in (-0.2, 0.2)],
            [P(pts((-0.3, -0.2), (0.02, -0.2), (0.3, 0), (0.02, 0.2), (-0.3, 0.2), (-0.08, 0)), rad=0.0)], [], [],
        ], 0.07, 0.05
    if key == 'SLITS':
        return [
            [S(0.42, 0.08, 0, (-0.1, 0.2)), D(0.04, (0.3, -0.25), n=16)],
            [D(0.045, (-0.25, 0.25), n=16), D(0.045, (-0.25, -0.05), n=16)],
            [S(0.3, 0.07, 0, (0, 0.06)), S(0.3, 0.07, 0, (0.12, -0.1))],
            [S(0.36, 0.08, pi / 4, (0.1, 0.05)), D(0.04, (-0.28, -0.28), n=16)],
            [D(0.07, (0.2, 0.2)), S(0.24, 0.07, pi / 2, (-0.2, -0.1))],
            [D(0.045, (x, -0.3), n=16) for x in (-0.3, 0, 0.3)],
            [S(0.6, 0.08, 0, (0, -0.28)), D(0.045, (-0.26, 0.1), n=16)], [], [],
        ], 0.07, 0.07
    # ---- vents
    if key == 'FRAMEVENT':
        return [[P(chamfered(0.94, 0.72, 0.13), rad=soft * 0.5)] +
                [S(0.74, 0.07, 0, (0, -0.24 + 0.12 * i), 3.0) for i in range(5)]], 0.07, 0.05
    if key == 'HEXGRILLE':
        frame = chamfered(0.94, 0.62, 0.18, corners="1010")
        return [[P(frame, rad=soft * 0.5)] + [P(ngon(6, 0.05, pi / 6, c), 3.0, 0.0) for c in mesh_in(frame, 0.046, 0.115, 0.03)]], \
            0.08, 0.028
    if key == 'XGRILLE':
        one = pts((-0.3, -0.46), (0.3, -0.46), (0.33, -0.43), (0.06, -0.14), (-0.06, -0.14), (-0.33, -0.43))
        row = [V((x, y)) for y, xs in ((-0.4, (-0.2, -0.1, 0, 0.1, 0.2)), (-0.313, (-0.141, -0.047, 0.047, 0.141)), (-0.226, (-0.05, 0.05)))
               for x in xs]
        return [[P(turned(one, a), rad=0.015) for a in (0, pi / 2, pi, -pi / 2)] +
                [P(turned(ngon(6, 0.033, pi / 6, c), a), 3.0, 0.0) for a in (0, pi / 2, pi, -pi / 2) for c in row]], 0.057, 0.02
    if key == 'INTAKE':
        out = [P(pts((-0.47, -0.34), (0.47, -0.34), (0.47, -0.22), (0.3, 0.34), (-0.3, 0.34), (-0.47, -0.22)), rad=soft * 0.5)]
        for i in range(6):
            x0, x1 = (i - 2.5) * 0.14, (i - 2.5) * 0.095
            out.append(P(pts((x0 - 0.045, -0.27), (x0 + 0.045, -0.27), (x1 + 0.03, 0.27), (x1 - 0.03, 0.27)), 3.0))
        return [out], 0.06, 0.035
    if key == 'SCOOP':
        half = [0.045, 0.055, 0.075, 0.11, 0.16, 0.215, 0.265, 0.31, 0.345, 0.37, 0.385]
        side = [V((h, -0.46 + 0.084 * i)) for i, h in enumerate(half)]
        return [[R(side + [V((-p.x, p.y)) for p in reversed(side)]), P(rect(0.6, 0.12, (0, 0.27)), 2.6, 0.03)]], 0.09, 0.05
    if key == 'GILLS':
        out = []
        for x, h, t in ((-0.4, 0.86, 0.11), (-0.18, 0.74, 0.1), (0.03, 0.6, 0.09), (0.23, 0.44, 0.09)):
            s = [-1 + i / 6 for i in range(13)]
            out.append(R([V((x + 0.14 * (1 - q * q) + t * (1 - 0.5 * q * q), q * h / 2)) for q in s] +
                         [V((x + 0.14 * (1 - q * q), q * h / 2)) for q in reversed(s)]))
        return [out], 0.036, 0.06
    if key == 'CORNERVENT':
        a, out, c = 0.44, [], -0.88
        for i, t in enumerate((0.24, 0.1, 0.1, 0.1, 0.1)):
            lo, hi = c, c + t
            out.append(P(pts((-a, -a), (hi + a, -a), (-a, hi + a)) if i == 0 else
                         pts((lo + a, -a), (hi + a, -a), (-a, hi + a), (-a, lo + a)), rad=0.01))
            c = hi + 0.06
        return [out], 0.07, 0.04
    if key == 'RIBVENT':
        window = clipped(chamfered(0.9, 0.94, 0.2), (0.04, 0.5), (0.04, -0.5))
        out = []
        for i in range(-5, 7):
            y = i * 0.145 - 0.09
            q = common(pts((0, y - 0.24), (0.5, y + 0.05), (0.5, y + 0.14), (0, y - 0.15)), window)
            if len(q) > 2 and area(q) > 0.02:
                out += [P(q, rad=0.006), P(flipped(q), rad=0.006)]
        return [out], 0.06, 0.048
    if key == 'COOLDOTS':
        return [[D(0.055, ((i - 2) * 0.16 + (j - 1.5) * 0.08, (j - 1.5) * 0.16), n=20) for j in range(4) for i in range(5)]], 0.11, 0.05
    if key == 'BENTSLOTS':
        return [[P(stroke([(x - 0.09, -0.44), (x - 0.09, -0.08), (x + 0.09, 0.12), (x + 0.09, 0.44)], 0.12), rad=0.045)
                 for x in (-0.28, 0, 0.28)]], 0.12, 0.08
    if key == 'HEATSINK':
        return [[P(rect(0.94, 0.94), rad=min(soft, 0.08))] +
                [P(rect(0.05, 0.37, ((i - 4) * 0.095, y)), 3.0, 0.0) for i in range(9) for y in (-0.22, 0.22)]], 0.05, 0.045
    # ---- pockets and panels
    if key == 'GRIP':
        out = []
        for i, (lo, hi) in enumerate(((-0.12, 0.34), (-0.23, 0.34), (-0.34, 0.34), (-0.34, 0.34), (-0.34, 0.34), (-0.34, 0.34),
                                      (-0.34, 0.23), (-0.34, 0.12))):
            x = (i - 3.5) * 0.105
            out.append(P(pts((x + lo * 0.3 - 0.03, lo), (x + lo * 0.3 + 0.03, lo), (x + hi * 0.3 + 0.03, hi), (x + hi * 0.3 - 0.03, hi))))
        return [out], 0.05, 0.04
    if key == 'BRACKET':
        a, b = V((-0.165, -0.165)), V((0.47, 0.33))          # the spine, with a V of ribs on each side
        high = pts((-0.47, 0.14), a, b, (0.47, 0.47), (-0.12, 0.47), (-0.47, 0.22))
        low = pts(a, (0.14, -0.47), (0.3, -0.47), (0.47, -0.3), b)
        out = []
        for q, f, ends in ((high, 0.34, ((-0.25, 0.4), (0.16, 0.47))), (low, 0.6, ((0.06, -0.39), (0.4, -0.37)))):
            o = a.lerp(b, f)
            e0, e1 = (V(e) for e in (ends if q is low else ends[::-1]))
            out += [clipped(q, e0, o), clipped(clipped(q, o, e0), e1, o), clipped(q, o, e1)]
        return [[P(offset_ring(q, -0.028), rad=0.035) for q in out] +
                [GD(0.14, 0.035, (-0.32, -0.32)), D(0.065, (-0.32, -0.32))]], 0.035, 0.035
    if key == 'STEPPED':
        return [[P(chamfered(0.94, 0.8, 0.2, corners="0101"), rad=soft * 0.5),
                 P(chamfered(0.74, 0.58, 0.16, (0.02, -0.02), "0101"), 1.8),
                 P(chamfered(0.4, 0.36, 0.1, (0.1, -0.04), "0101"), 2.8)]], 0.36, 0.08
    if key == 'ACCESS':
        line = pts((-0.46, -0.46), (-0.24, -0.46), (-0.18, -0.38), (0.06, -0.38), (0.12, -0.46), (0.34, -0.46), (0.46, -0.34), (0.46, -0.14),
                   (0.38, -0.07), (0.38, 0.09), (0.46, 0.16), (0.46, 0.46), (-0.34, 0.46), (-0.46, 0.34))
        return [[G(line, 0.03), G(rect(0.16, 0.34, (0.24, 0.01)), 0.03, rad=0.05), S(0.14, 0.04, pi / 2, (0.24, 0.01))] +
                [D(0.03, c, n=16) for c in ((-0.36, 0.26), (0.36, 0.36), (0.28, -0.35), (-0.36, -0.36))]], 0.03, 0.03
    if key == 'NECKPLATE':
        plate = pts((-0.16, -0.47), (0.16, -0.47), (0.16, -0.2), (0.34, -0.02), (0.34, 0.33), (0.2, 0.47), (-0.2, 0.47), (-0.34, 0.33),
                    (-0.34, -0.02), (-0.16, -0.2))
        return [[G(plate, 0.03), G(rect(0.34, 0.42, (0, 0.17)), 0.035, rad=0.08), P(rect(0.16, 0.24, (0, 0.17)), rad=0.03)] +
                [D(0.022, (x, y), n=12) for x, y in ((-0.075, -0.39), (0.075, -0.39), (-0.25, 0.3), (0.25, 0.3), (-0.25, 0.05), (0.25, 0.05))] +
                [S(0.1, 0.03, 0, (0, -0.2))] + [S(0.2, 0.045, pi / 2, (x, -0.34)) for x in (-0.25, 0.25)]], 0.03, 0.03
    if key == 'PORTCOVER':
        return [[G(rect(0.72, 0.94), 0.03, rad=0.1), P(pts((-0.18, -0.455), (0.18, -0.455), (0.1, -0.3), (-0.1, -0.3)), 2.4),
                 S(0.46, 0.04, 0, (0, 0.34))]], 0.03, 0.05
    if key == 'LATCH':
        return [[P(chamfered(0.94, 0.64, 0.1, corners="0110"), rad=soft * 0.5),
                 P(stroke([(0.04, 0.21), (-0.37, 0.21), (-0.37, -0.21), (0.04, -0.21)], 0.08), 2.4, 0.02),
                 P(chamfered(0.66, 0.24, 0.05, (0.06, 0), "0110"), 1.7), S(0.14, 0.05, pi / 2, (0.28, 0), 2.6)]], 0.05, 0.05
    if key == 'HINGE':
        g, n, hi, lo = 0.02, 5, 0.1, -0.1
        yy = [-0.45 + 0.18 * i for i in range(n + 1)]
        left, right = pts((-0.46, -0.45)), []
        for i in range(n):
            x = hi - g if i % 2 == 0 else lo - g
            y0, y1 = (yy[i] + (g if i % 2 == 0 and i else -g if i % 2 else 0), yy[i + 1] - (g if i % 2 == 0 and i < n - 1 else -g if i % 2 else 0))
            left += pts((x, y0), (x, y1))
        left += pts((-0.46, 0.45))
        right = pts((0.46, -0.45), (0.46, 0.45))
        for i in reversed(range(n)):
            x = hi + g if i % 2 == 0 else lo + g
            y0, y1 = (yy[i] - (g if i % 2 == 0 and i else -g if i % 2 else 0), yy[i + 1] + (g if i % 2 == 0 and i < n - 1 else -g if i % 2 else 0))
            right += pts((x, y1), (x, y0))
        return [[P(left, rad=0.0), P(right, rad=0.0)] + [D(0.045, (x, y), 2.2, 16) for x in (-0.3, 0.3) for y in (-0.3, 0, 0.3)]], 0.09, 0.04
    # ---- machine parts
    if key == 'ANCHOR':
        return [[S(0.92, 0.3, pi / 2, (-0.12, 0), seg=14), D(0.21, (0.1, 0.1), 1.8, 32), D(0.09, (0.1, 0.1), 2.8)]], 0.18, 0.12
    if key == 'HUBCAP':
        return [[GD(0.47, 0.035, n=48)] + [R(arc_band(0.27, 0.36, pi / 2 * i + 0.3, pi / 2 * (i + 1) - 0.3)) for i in range(4)] +
                [D(0.032, (math.cos(a) * 0.315, math.sin(a) * 0.315), n=16) for a in (pi / 2 * i for i in range(4))] +
                [GD(0.2, 0.03, n=36), P(ngon(6, 0.1), 1.0, 0.0)]], 0.03, 0.05
    if key == 'TIEDOWN':
        m = moon(0.37, 0.07)
        return [[D(0.46, n=48), P(m, 2.4, 0.0), P([-p for p in m], 2.4, 0.0)]], 0.28, 0.09
    if key == 'CONNECTOR':
        r, h = 0.4, 0.08
        f = math.asin(h / r)
        ring = [V((math.cos(a) * r, math.sin(a) * r)) for a in (pi / 2 + f + (math.tau - 2 * f) * i / 36 for i in range(37))]
        return [[R(ring + pts((h, 0.47), (-h, 0.47))), D(0.07, k=2.2)] +
                [D(0.05, (math.cos(a) * 0.23, math.sin(a) * 0.23), 2.2, 16) for a in (math.tau * i / 7 - pi / 2 for i in range(7))]], 0.1, 0.1
    if key == 'DSHELL':
        return [[P(pts((-0.24, -0.15), (0.24, -0.15), (0.31, 0.15), (-0.31, 0.15)), rad=0.04)] +
                [D(0.03, ((i - 2) * 0.105, 0.065), 2.4, 16) for i in range(5)] +
                [D(0.03, ((i - 1.5) * 0.105, -0.06), 2.4, 16) for i in range(4)] + [D(0.055, (x, 0)) for x in (-0.42, 0.42)]], 0.06, 0.045
    if key == 'SENSOR':
        return [[S(0.94, 0.5, seg=18), GD(0.19, 0.04, (-0.2, 0), 2.6), D(0.08, (-0.2, 0), 2.6), D(0.07, (0.12, 0), 1.9),
                 D(0.035, (0.28, 0.08), 1.9, 16), D(0.035, (0.28, -0.08), 1.9, 16)]], 0.04, 0.05
    # ---- seams
    if key == 'STEPSEAM':
        return [[P(stroke([(-0.48, -0.16), (-0.16, -0.16), (0.06, 0.1), (0.48, 0.1)], 0.03), rad=0.0),
                 P(stroke([(-0.06, -0.16), (0.02, -0.16), (0.16, 0.0), (0.3, 0.0)], 0.03), rad=0.0)] +
                [D(0.028, c, n=16) for c in ((-0.4, -0.05), (-0.18, -0.02), (0.12, 0.22), (0.4, 0.22), (0.4, 0.0), (-0.16, -0.27), (-0.4, -0.27))]], \
            0.03, 0.05
    if key == 'LOCKSEAM':
        y = 0.16
        return [[P(stroke([(-0.48, -y), (-0.3, -y), (-0.38, y), (-0.08, y), (-0.16, -y), (0.16, -y), (0.08, y), (0.38, y), (0.3, -y),
                           (0.48, -y)], 0.03), rad=0.0)] +
                [D(0.028, c, n=16) for c in ((-0.23, 0.05), (0.23, 0.05), (0, -0.05), (-0.23, -0.27), (0.23, -0.27), (0, 0.27))]], 0.03, 0.06
    if key == 'HEXCORE':
        out = [P(ngon(6, 0.15, pi / 6), rad=0.0)]
        for i in range(6):
            a, t3 = pi / 3 * i, math.tan(pi / 6)
            for q0, q1, e in ((0.18, 0.3, 0.025), (0.34, 0.41, 0.12)):
                out.append(P(turned(pts((q0, -q0 * t3 + e), (q1, -q1 * t3 + e), (q1, q1 * t3 - e), (q0, q0 * t3 - e)), a), rad=0.0))
        return [out], 0.06, 0.04
    raise KeyError(key)
