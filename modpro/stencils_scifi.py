# Mako Mesh — Stencils, sci-fi pack: triangles, tech symbols, armor panels, grilles and wear
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite.
"""Single stencils in a cell of size 1 around 0. build3(key) gives (variants, thinnest part, thinnest wall).
A piece is (ring, depth), (ring, depth, island) or (ring, depth, island or None, opts); ring(g) is the outline grown by g,
counter-clockwise, always with the same number of points. opts with "add" is a solid put in after the cutting.
C3: the catalog entries. DEEP3: shapes with pieces that overlap on purpose. ADDS3: shapes with added solids."""
import math
import random

from mathutils import Vector

from . import detailshapes as DS


V = Vector
rect, chamfered, turned, stroke = DS.rect, DS.chamfered, DS.turned, DS.stroke
PI, S3 = math.pi, math.sqrt(3)


# ---------------------------------------------------------------- helpers
# own curves with fixed point counts: a groove and its island must always match, whatever DS.DETAIL says
def ngon(n, r, rot=0.0, c=(0, 0)):
    return [V((c[0] + math.cos(rot + math.tau * k / n) * r, c[1] + math.sin(rot + math.tau * k / n) * r)) for k in range(n)]


def arc_band(r0, r1, a0, a1, seg):
    an = [a0 + (a1 - a0) * k / seg for k in range(seg + 1)]
    return [V((math.cos(a) * r1, math.sin(a) * r1)) for a in an] + [V((math.cos(a) * r0, math.sin(a) * r0)) for a in reversed(an)]


def capsule(length, width, seg):
    r, h = width / 2, max((length - width) / 2, 0.0)
    out = [V((h + math.cos(a) * r, math.sin(a) * r)) for a in (-PI / 2 + PI * k / seg for k in range(seg + 1))]
    return out + [-p for p in out]


def many(r):
    """Points of a circle of radius r."""
    return 128 if r > 0.08 else 64


def pts(*p):
    return [V(q) for q in p]


def area(ring):
    return sum(ring[i - 1].x * p.y - ring[i - 1].y * p.x for i, p in enumerate(ring)) / 2


def ccw(ring):
    return list(ring) if area(ring) > 0 else list(reversed(ring))


def offset_ring(ring, d):
    """The ring moved outwards by d, sharp corners too."""
    out, n = [], len(ring)
    for i, p in enumerate(ring):
        e0, e1 = (p - ring[i - 1]).normalized(), (ring[(i + 1) % n] - p).normalized()
        n0 = V((e0.y, -e0.x))
        m = n0 + V((e1.y, -e1.x))
        k = m.dot(n0)
        out.append(p + (m * (d / k) if k > 0.02 else n0 * d))
    return out


def moved(ring, x, y):
    return [p + V((x, y)) for p in ring]


def flipped(ring):
    """Mirrored left to right, still counter-clockwise."""
    return [V((-p.x, p.y)) for p in reversed(ring)]


def polar(r, a, c=(0, 0)):
    return V((c[0] + math.cos(a) * r, c[1] + math.sin(a) * r))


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


def split(ring, a, b):
    return clipped(ring, a, b), clipped(ring, b, a)


def inset(ring, d):
    """A convex ring moved inwards by d; short edges that run out are left out."""
    out = ring
    for i, q in enumerate(ring):
        p = ring[i - 1]
        e = (q - p).normalized() * 1.0
        m = V((-e.y, e.x)) * d
        out = clipped(out, p + m, q + m)
    return [p for i, p in enumerate(out) if (p - out[i - 1]).length > 4e-3]


def common(ring, window):
    """What two convex rings share."""
    for i, q in enumerate(window):
        ring = clipped(ring, window[i - 1], q)
        if len(ring) < 3:
            return []
    return ring


def inside(window, p, margin):
    """Is p in the convex window, margin away from its border?"""
    for i, q in enumerate(window):
        e = (q - window[i - 1]).normalized()
        if e.x * (p.y - q.y) - e.y * (p.x - q.x) < margin:
            return False
    return True


def honey(window, r, pitch, margin, shift=(0, 0)):
    """Centres of a honeycomb of holes of radius r that fit in the window."""
    row, out = pitch * S3 / 2, []
    for j in range(-14, 15):
        for i in range(-14, 15):
            p = V(((i + (0.5 if j % 2 else 0.0)) * pitch + shift[0], j * row + shift[1]))
            if inside(window, p, r + margin):
                out.append(p)
    return out


def around(n, part, start=0.0, c=(0, 0)):
    """The points of part, n times around the middle, as one ring."""
    return [q for k in range(n) for q in turned(pts(*part), start + math.tau * k / n, c)]


def crossing(ring):
    """Does the ring cross itself?"""
    n = len(ring)

    def side(a, b, c):
        return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)
    for i in range(n):
        a, b = ring[i], ring[(i + 1) % n]
        for j in range(i + 2, n - (i == 0)):
            c, d = ring[j], ring[(j + 1) % n]
            if side(a, b, c) * side(a, b, d) < 0 and side(c, d, a) * side(c, d, b) < 0:
                return True
    return False


def reach(ring, way):
    """How far the ring can be offset (way: 1 out, -1 in) before an edge turns over or the outline folds."""
    def good(d):
        q = offset_ring(ring, d * way)
        if any((q[i] - q[i - 1]).dot(ring[i] - ring[i - 1]) <= 0 for i in range(len(q))):
            return False
        return len(ring) > 30 or not crossing(q)
    lo, hi = 0.0, 0.16
    if good(hi):
        return hi
    for _ in range(11):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if good(m) else (lo, m)
    return lo


def soft(ring, rad):
    """ring(g) of a polygon with rounded corners: 9 points per 90 degrees of turn; points of a curve stay as they are.
    rad: one radius, or one for each corner."""
    ring = ccw(ring)
    n = len(ring)
    rads = list(rad) if isinstance(rad, (list, tuple)) else [rad] * n
    segs = []
    for i, p in enumerate(ring):
        u, v = (p - ring[i - 1]).normalized(), (ring[(i + 1) % n] - p).normalized()
        turn = abs(math.atan2(u.x * v.y - u.y * v.x, u.dot(v)))
        segs.append(0 if turn < 0.3 or rads[i] <= 0 else max(3, math.ceil(turn / (PI / 2) * 9 - 1e-6)))
    low, high = -0.92 * reach(ring, -1), 0.92 * reach(ring, 1)

    def make(g):
        g = min(max(g, low), high)
        base, out = offset_ring(ring, g), []
        for i, p in enumerate(base):
            if not segs[i]:
                out.append(p)
                continue
            a, b = base[i - 1] - p, base[(i + 1) % n] - p
            la, lb = a.length, b.length
            a, b = a / la, b / lb
            ang = math.acos(max(-1.0, min(1.0, a.dot(b))))
            r = max(rads[i] + (g if a.x * b.y - a.y * b.x < 0 else -g), 2e-3)
            t = min(r / math.tan(ang / 2), 0.47 * la, 0.47 * lb)
            q0, q1 = p + a * t, p + b * t
            c = p + (a + b).normalized() * (t / math.cos(ang / 2))
            v0, v1 = q0 - c, q1 - c
            full = math.atan2(v0.x * v1.y - v0.y * v1.x, v0.dot(v1))
            for k in range(segs[i] + 1):
                th = full * k / segs[i]
                out.append(c + V((v0.x * math.cos(th) - v0.y * math.sin(th), v0.x * math.sin(th) + v0.y * math.cos(th))))
        return out
    return make


def P(ring, k=1.0, rad=0.012):
    """A polygon with rounded corners, cut to depth k."""
    return soft(ring, rad), k


def G(ring, t, k=1.0, rad=0.012):
    """A groove of width t just inside a polygon; its middle stays."""
    make = soft(ring, rad)
    return (lambda g: make(max(g, -0.485 * t))), k, (lambda g: make(-t - max(g, -0.485 * t)))


def D(r, c=(0, 0), k=1.0):
    return (lambda g: ngon(many(r), max(r + g, r * 0.1), 0, c)), k


def GD(r, t, c=(0, 0), k=1.0):
    """A round groove."""
    return (lambda g: ngon(many(r), r + max(g, -0.485 * t), 0, c)), k, \
        (lambda g: ngon(many(r), max(r - t - max(g, -0.485 * t), r * 0.05), 0, c))


def S(length, t, a=0.0, c=(0, 0), k=1.0):
    """A slot with full-round ends."""
    def make(g):
        g = max(g, -0.49 * t)
        return turned(capsule(length + 2 * g, t + 2 * g, 32 if t > 0.06 else 18), a, c)
    return make, k


def GS(length, w, t, a=0.0, c=(0, 0), k=1.0):
    """A groove along the outline of a slot."""
    make = S(length, w, a, c)[0]
    return (lambda g: make(max(g, -0.485 * t))), k, (lambda g: make(-t - max(g, -0.485 * t)))


def B(r0, r1, a0, a1, k=1.0, c=(0, 0), rad=0.008):
    """A piece of a ring."""
    seg = max(6, math.ceil(abs(a1 - a0) / (PI / 2) * 20))
    return P(moved(arc_band(r0, r1, a0, a1, seg), *c), k, rad)


def solid(piece, a, b, h=0.0, prof="FLAT", w=0.0):
    """The piece as a solid added after the cutting, from depth factor a to b, plus h."""
    o = {"add": True, "from": a, "to": b, "h": h, "prof": prof}
    if w:
        o["w"] = w
    return piece[0], 1.0, (piece[2] if len(piece) > 2 else None), o


def pocket(ring, rad, d0=0.6, ledge=0.03, d1=1.5):
    """A convex pocket with a ledge around its floor."""
    return [P(ring, d0, rad), P(inset(ccw(ring), ledge), d1, max(rad - ledge * 0.7, 0.01))]


def rivet(c, r=0.032, d=1.0):
    """A domed head in its seat."""
    return [D(r, c, d), solid(D(r * 0.68, c), -d - 0.3, -0.3 * d, 0, "DOME")]


def bolt(c, r=0.06, d=1.0, a=0.0):
    """A flush head with a hex key, in a round gap."""
    return [GD(r, r * 0.3, c, d), P(ngon(6, r * 0.38, a, c), d, 0.0)]


def tri(i, c=(0, -0.13), rot=0.0):
    """An equilateral triangle, i from its middle to each side. 0.27 fills the cell."""
    return ngon(3, 2 * i, PI / 2 + rot, c)


def streak(spine, widths):
    """A tapered scratch with pointed ends along a line of points."""
    spine = pts(*spine)
    n = len(spine)
    d = [(spine[min(i + 1, n - 1)] - spine[max(i - 1, 0)]).normalized() for i in range(n)]

    def make(g):
        h = [max(w / 2 + g, w * 0.08) for w in widths]
        low = [p + V((q.y, -q.x)) * e for p, q, e in zip(spine, d, h)]
        up = [p - V((q.y, -q.x)) * e for p, q, e in zip(spine, d, h)]
        return [spine[0] - d[0] * (h[0] * 1.6)] + low + [spine[-1] + d[-1] * (h[-1] * 1.6)] + up[::-1]
    return make


def shard(seed, n, rx, ry, c=(0, 0), rough=0.3, rot=0.0):
    """A broken outline: n corners around an ellipse, always the same for a seed."""
    rnd = random.Random(seed)
    out = []
    for k in range(n):
        a = math.tau * (k + rnd.uniform(-0.3, 0.3)) / n
        q = 1 - rough * rnd.random()
        out.append(V((math.cos(a) * rx * q, math.sin(a) * ry * q)))
    return turned(out, rot, c)


# ---------------------------------------------------------------- the catalog
C3 = {}
for _f, _items in (
    ("Triangles", (
        ('TRIPLATE', "Tri Hatch", "A triangular lid with a stepped window and three rivets"),
        ('TRITWIST', "Twisted Steps", "Triangles that turn as they step down"),
        ('TRISPLIT', "Split Triangle", "Two halves with a stepped gap, each at its own depth"),
        ('TRINOTCH', "Notched Triangle", "A recess with a notch in each side and a raised core"),
        ('TRIPORTS', "Tri Port", "Three bores and a hex key in a soft triangle"),
        ('TRILOCK', "Interlocked Triangle", "Three bars that lock around a deep core"),
        ('TRISHARD', "Triangle Shards", "A triangle broken into uneven plates at four depths"),
        ('TRIHATCH', "Hatched Triangle", "Leaning cuts inside a triangular frame"),
        ('TRIVENT', "Tri Vent", "Deep slats in a triangular recess"),
        ('TRIMESH', "Tri Grille", "A mesh of small triangles in a triangular recess"),
        ('TRIRADIAL', "Radial Triangles", "Six split wedges around a bolt"),
        ('TRIARROW', "Stacked Arrow", "A split arrowhead and three triangles that fade out behind it"),
        ('TRUSSCORNER', "Truss Corner", "A gusset with a bore, ribs and ledged pockets"),
        ('TRIIRIS', "Tri Iris", "Three blades close around a triangular opening"),
        ('TRIFRAME', "Caution Frame", "Three corner brackets around a striped triangle"),
        ('DELTA', "Delta Marker", "A split arrowhead with a deep spine"),
        ('TRIPAIR', "Paired Triangles", "Two right triangles and a riveted diagonal"),
        ('TRIFLANGE', "Tri Flange", "A raised three-bolt flange around a bore"),
        ('TRISTRIP', "Truss Strip", "A long row of triangles, up and down in turn; for edges"),
    )),
    ("Symbols", (
        ('HEXTECH', "Hex Emblem", "A broken hexagon ring around a stepped core"),
        ('HEXCLUSTER', "Hex Cluster", "Seven cells at different depths"),
        ('HEXTRACE', "Hex Node", "A hexagon with traces that run to pads"),
        ('TARGETLOCK', "Target Lock", "Ring parts and four triangles that point to the middle"),
        ('ALIGNMARK', "Alignment Mark", "Uneven corner marks, a scale and a stepped centre"),
        ('INDEXDIAL', "Index Dial", "A scale of ticks with a pointer"),
        ('OCTALOCK', "Octagon Lock", "An octagon ring with four keys and a turned core"),
        ('CHARGEBARS', "Charge Bars", "Leaning bars in a frame, each one deeper"),
        ('GLYPH', "Angular Glyph", "An abstract sign made of bent channels"),
    )),
    ("Panels", (
        ('SEATSLOT', "Seated Slot", "A long slot with a screw seat in the middle"),
        ('HAIRPANEL', "Hairline Panel", "A thin-line lid with two round and two cut corners"),
        ('HAIRJOG', "Jogged Hairline", "A fine panel joint that steps aside, with pins along it"),
        ('HAIRJOINT', "Hairline Junction", "Fine joints that meet around a cut-corner plate"),
        ('MICROPINS', "Pins & Dashes", "A sparse set of pins and short dashes for quiet areas"),
        ('MICROCORNER', "Corner Micro Set", "Pins, dashes and two small pads that turn a corner"),
        ('STEPARMOR', "Stepped Armor", "A cut-corner plate inside a stepped border, with bolts"),
        ('WINGARMOR', "Winged Armor", "A wide plate with swept sides, a spine and bolts"),
        ('ANGLESPLIT', "Angular Split", "Three plates at three depths with slanted joints"),
        ('HINGEHATCH', "Hinged Hatch", "A hatch with a pipe hinge and a latch pocket"),
        ('ROUNDHATCH', "Round Hatch", "A round lid with a grab bar and eight rivets"),
        ('CORNERPLATE', "Corner Plate", "An L-shaped plate for a corner, with a stepped inside"),
        ('CORNERGUARD', "Corner Guard", "A triangular guard with stepped shelves for a corner"),
        ('XBRACE', "X Brace Panel", "Ledged pockets, nested V grooves and riveted seams"),
        ('XHUB', "X Hub Panel", "A wide X brace with a round hub"),
        ('ARMBRACKET', "Pocketed Arm", "A milled arm: bore, ribs and deep pockets"),
        ('EDGEBRACKET', "Pocketed Rail", "A long tapered bracket with ribs and two bores; for edges"),
        ('EDGESTEP', "Notched Strip", "A long plate with uneven notches and rivets; for edges"),
        ('EDGETUBE', "Conduit Strip", "A pipe with clamps in a long channel; for edges"),
        ('EDGETEETH', "Toothed Strip", "Leaning deep cuts in a long channel; for edges"),
        ('TECHCORE', "Tech Core", "An uneven panel around a round port"),
        ('TECHBAY', "Tech Bay", "An uneven bay with a module, slots and a pipe"),
        ('TECHLID', "Tech Lid", "A notched lid with a shelf, slots and a key bolt"),
    )),
    ("Vents", (
        ('SCOOPTAPER', "Tapered Scoop", "A flush scoop: deep and round at one end, thin at the other"),
        ('DOTBLOCK', "Dot Block", "Twelve staggered holes in a leaning block"),
        ('DOTTRAIL', "Dot Trail", "Nine holes that break away from a block"),
        ('MESHINSERT', "Mesh Insert", "A hex mesh behind a raised lip"),
        ('ARROWVENT', "Arrow Vent", "Swept slats in a hexagonal frame"),
        ('BARGRILLE', "Bar Grille", "Round bars across a deep opening"),
        ('DIAMESH', "Diamond Insert", "A diamond mesh with a solid corner and a bolt"),
        ('HEXVENT', "Hex Vent", "Three fields of slats that meet in a hexagon"),
        ('LONGVENT', "Long Vent", "A narrow vent with a solid bridge; for edges"),
    )),
    ("Wear", (
        ('WEARCHIPS', "Paint Chips", "One big chip and its splinters"),
        ('WEARNICK', "Edge Nick", "A bite with a straight side; lay it on an edge"),
        ('WEARSCRATCH', "Scratches", "Tapered scratches, one across the others"),
        ('WEARGOUGE', "Gouge", "A long cut that gets deeper, with a pushed-up lip"),
        ('WEARDENT', "Dent Ring", "An uneven ring pressed around a low middle"),
        ('WEARIMPACT', "Impact", "A crater with a raised rim and short cracks"),
        ('WEARFLAKE', "Flaked Patch", "A bare patch with flakes that still hold on"),
        ('WEARSCRAPE', "Scrape", "A rubbed patch that ends in streaks"),
    )),
):
    for _k, _n, _t in _items:
        C3[_k] = (_n, _t, _f, 'SQUARE', 1, False)

THIN = {                                         # measured: (thinnest part, thinnest wall or ledge; kept small where edges stay crisp)
    'TRIPLATE': (0.024, 0.027), 'TRITWIST': (0.087, 0.020), 'TRISPLIT': (0.060, 0.020), 'TRINOTCH': (0.028, 0.024),
    'TRIPORTS': (0.030, 0.035), 'TRILOCK': (0.035, 0.035), 'TRISHARD': (0.064, 0.026), 'TRIHATCH': (0.028, 0.035),
    'TRIVENT': (0.040, 0.038), 'TRIMESH': (0.050, 0.025), 'TRIRADIAL': (0.028, 0.028), 'TRIARROW': (0.047, 0.022),
    'TRUSSCORNER': (0.020, 0.020), 'TRIIRIS': (0.026, 0.045), 'TRIFRAME': (0.038, 0.035), 'DELTA': (0.044, 0.020),
    'TRIPAIR': (0.046, 0.037), 'TRIFLANGE': (0.018, 0.020), 'TRISTRIP': (0.069, 0.026), 'HEXTECH': (0.044, 0.029),
    'HEXCLUSTER': (0.120, 0.022), 'HEXTRACE': (0.026, 0.027), 'TARGETLOCK': (0.024, 0.023), 'ALIGNMARK': (0.022, 0.024),
    'INDEXDIAL': (0.022, 0.034), 'OCTALOCK': (0.030, 0.035), 'CHARGEBARS': (0.044, 0.038), 'GLYPH': (0.085, 0.053),
    'SEATSLOT': (0.020, 0.035), 'HAIRPANEL': (0.010, 0.014), 'HAIRJOG': (0.009, 0.014), 'HAIRJOINT': (0.009, 0.014),
    'MICROPINS': (0.020, 0.014), 'MICROCORNER': (0.020, 0.014), 'STEPARMOR': (0.030, 0.025), 'WINGARMOR': (0.030, 0.027),
    'ANGLESPLIT': (0.035, 0.014), 'HINGEHATCH': (0.026, 0.033), 'ROUNDHATCH': (0.025, 0.026), 'CORNERPLATE': (0.018, 0.019),
    'CORNERGUARD': (0.024, 0.027), 'XBRACE': (0.014, 0.021), 'XHUB': (0.020, 0.022), 'ARMBRACKET': (0.020, 0.016),
    'EDGEBRACKET': (0.018, 0.013), 'EDGESTEP': (0.022, 0.016), 'EDGETUBE': (0.040, 0.020), 'EDGETEETH': (0.037, 0.030),
    'TECHCORE': (0.019, 0.020), 'TECHBAY': (0.050, 0.040), 'TECHLID': (0.022, 0.025), 'SCOOPTAPER': (0.097, 0.014),
    'DOTBLOCK': (0.022, 0.071), 'DOTTRAIL': (0.022, 0.078), 'MESHINSERT': (0.065, 0.027), 'ARROWVENT': (0.052, 0.036),
    'BARGRILLE': (0.050, 0.060), 'DIAMESH': (0.022, 0.024), 'HEXVENT': (0.057, 0.032), 'LONGVENT': (0.042, 0.020),
    'WEARCHIPS': (0.030, 0.018), 'WEARNICK': (0.095, 0.020), 'WEARSCRATCH': (0.012, 0.020), 'WEARGOUGE': (0.012, 0.017),
    'WEARDENT': (0.091, 0.020), 'WEARIMPACT': (0.013, 0.020), 'WEARFLAKE': (0.058, 0.020), 'WEARSCRAPE': (0.011, 0.019),
}


def build3(key, gap=0.4, width=0.28, corner=0.25):
    pieces = _pieces(key)
    k = 0.07 / DS.DEPTH.get(C3[key][2], 0.07)        # every stencil is drawn for a depth of 0.06 to 0.07 of the cell
    if k < 1:
        pieces = [(w[0], w[1] * k, *w[2:3], *({**o, "from": o["from"] * k, "to": o["to"] * k} for o in w[3:4])) for w in pieces]
    return ([pieces],) + THIN.get(key, (0.03, 0.03))


def _pieces(key):
    R0 = (0, -0.13)                              # the middle of the big triangles

    # ================================================================ triangles
    if key == 'TRIPLATE':
        out = [G(tri(0.27), 0.024, 1.0, 0.05), P(tri(0.165), 0.55, 0.03), P(tri(0.12), 1.7, 0.018)]
        out.append(solid(P(tri(0.055), 1, 0.012), -2.0, -0.75))
        for k in range(3):
            out += rivet(polar(0.378, PI / 2 + math.tau * k / 3, R0), 0.03)
        return out
    if key == 'TRITWIST':
        out, i, a = [], 0.265, 0.0
        for d in (0.5, 1.0, 1.5, 2.0, 2.5):
            out.append(P(tri(i, (0, -0.11), a), d, 0.014))
            a += math.radians(11)
            i = i * 0.762 - 0.012                    # the next one fits inside, with a ledge
        return out
    if key == 'TRISPLIT':
        left = pts((-0.4677, -0.4), (-0.1, -0.4), (-0.1, -0.15), (0.02, -0.03), (0.02, 0.375), (0, 0.41))
        right = pts((-0.055, -0.4), (0.4677, -0.4), (0.065, 0.297), (0.065, -0.049), (-0.055, -0.169))
        return [P(left, 0.6, [0.025, 0.012, 0.012, 0.012, 0.004, 0.012]), P(right, 1.5, 0.014),
                P(pts((-0.35, -0.35), (-0.15, -0.35), (-0.15, -0.13), (-0.03, -0.01), (-0.03, 0.205)), 1.4, 0.014),
                solid(P(pts((0.02, -0.34), (0.3, -0.34), (0.115, -0.02), (0.115, -0.105), (0.02, -0.2)), 1, 0.014), -1.8, -0.7)] + \
            rivet((-0.2, -0.27), 0.03, 2.0)[:1]
    if key == 'TRINOTCH':
        side = [(-0.4677, -0.27), (-0.13, -0.27), (-0.085, -0.19), (0.085, -0.19), (0.13, -0.27)]
        return [P(around(3, side, 0, R0), 0.55, [0.035, 0.012, 0.02, 0.02, 0.012] * 3),
                G(ngon(6, 0.168, PI / 6, R0), 0.036, 1.6, 0.012), P(ngon(3, 0.075, PI / 2, R0), 1.6, 0.01)] + \
            [P(turned(pts((-0.03, -0.022), (0.03, -0.022), (0, 0.032)), a - PI / 2, polar(0.37, a, R0)), 1.6, 0.006)
             for a in (PI / 2 + math.tau * k / 3 for k in range(3))]
    if key == 'TRIPORTS':
        out = [P(tri(0.27, (0, -0.1)), 0.55, 0.13), P(ngon(6, 0.085, 0, (0, -0.1)), 1.8, 0.006)]
        for k in range(3):
            a = PI / 2 + math.tau * k / 3
            c = polar(0.275, a, (0, -0.1))
            out += [D(0.085, c, 1.5), solid(D(0.045, c), -1.8, -0.3, 0, "DOME"),
                    S(0.09, 0.03, a + PI, polar(0.19, a + PI, (0, -0.1)), 1.5)]
        return out
    if key == 'TRILOCK':
        bar = [(-0.2887, -0.27), (0.4677, -0.27), (0.3984, -0.15), (-0.2194, -0.15)]
        out = []
        for k in range(3):
            a = math.tau * k / 3
            out += [P(turned(pts(*bar), a, R0), 0.8, 0.014),
                    S(0.26, 0.035, a, V(R0) + turned(pts((0.02, -0.21)), a)[0], 1.9)]
        return out + [P(tri(0.1), 1.6, 0.015), solid(P(tri(0.045), 1, 0.01), -1.9, -0.4)]
    if key == 'TRISHARD':
        t = tri(0.27)
        a, b = split(t, (-0.5, -0.17), (0.5, 0.06))          # top / bottom
        a0, a1 = split(a, (0.04, -0.2), (-0.03, 0.5))
        b0, b1 = split(b, (-0.16, -0.5), (0.03, 0.1))
        b2, b3 = split(b1, (0.22, -0.5), (0.13, 0.1))
        out = [P(offset_ring(q, -0.013), d, 0.008) for q, d in ((a0, 1.5), (a1, 0.6), (b0, 0.5), (b2, 1.1), (b3, 2.0))]
        return out + [P(offset_ring(b0, -0.055), 1.5, 0.008)] + rivet((0.095, -0.3), 0.032, 2.0)[:1]
    if key == 'TRIHATCH':
        out, w = [G(tri(0.27), 0.03, 0.8, 0.03)], tri(0.205)
        for i in range(-5, 6):
            x = i * 0.085
            q = common(pts((x - 0.13, -0.45), (x - 0.085, -0.45), (x + 0.235, 0.35), (x + 0.19, 0.35)), w)
            if len(q) > 2 and area(q) > 0.0035:
                out.append(P(q, 1.6 if i % 3 else 0.8, 0.007))
        return out
    if key == 'TRIVENT':
        out, w = [P(tri(0.27), 0.5, 0.04)], tri(0.232)
        for i in range(6):
            y = -0.345 + i * 0.094
            q = common(rect(1, 0.052, (0, y)), w)
            out.append(P(q, 2.4, 0.01))
        return out + [D(0.02, (0, 0.235), 2.4)]
    if key == 'TRIMESH':
        out, n = [P(tri(0.27), 0.5, 0.035)], 5
        h = 0.228 * 3 / n                                  # height of a small cell
        for j in range(n):
            for i in range(2 * (n - j) - 1):
                x = (i - (n - j - 1)) * h / S3
                y = -0.358 + j * h + (h / 3 if i % 2 == 0 else 2 * h / 3)
                out.append(P(ngon(3, 2 * (h / 3 - 0.0125), PI / 2 if i % 2 == 0 else -PI / 2, (x, y)), 2.2, 0.005))
        return out
    if key == 'TRIRADIAL':
        out = []
        for k in range(6):
            a = math.tau * k / 6 + PI / 2
            wedge = pts((0.115, 0.0), (0.475, -0.208), (0.475, 0.208))
            lo, hi = split(wedge, (0.385, -0.5), (0.385, 0.5))
            out += [P(turned(offset_ring(lo, -0.014), a), 1.0 if k % 2 else 1.7, 0.01), P(turned(offset_ring(hi, -0.014), a), 0.6, 0.01)]
        return out + bolt((0, 0), 0.095, 1.0)
    if key == 'TRIARROW':
        head = pts((-0.46, 0.03), (0.46, 0.03), (0, 0.48))
        out, aim = [P(turned(head, -PI / 2), 0.5, 0.02)], -PI / 2
        for q, d in zip(split(inset(head, 0.045), (0.07, -0.5), (-0.03, 0.5)), (1.5, 1.0)):
            out.append(P(turned(inset(q, 0.011), aim), d, 0.008))
        for y, z, d in ((-0.155, 0.27, 1.5), (-0.315, 0.2, 1.0), (-0.45, 0.14, 0.5)):
            out.append(P(turned(pts((-z, y), (z, y), (0, y + z * 0.56)), aim), d, 0.01))
        return out
    if key == 'TRUSSCORNER':
        line = pts((-0.48, -0.48), (0.4, -0.48), (0.48, -0.4), (0.48, -0.3), (-0.3, 0.48), (-0.4, 0.48), (-0.48, 0.4))
        out = [G(line, 0.02, 0.8, 0.02)]
        inner = clipped(pts((-0.42, -0.42), (0.38, -0.42), (0.38, -0.34), (-0.34, 0.38), (-0.42, 0.38)), (-0.46, 0.09), (0.09, -0.46))
        half = clipped(inner, (0.1, 0.1), (-0.5, -0.5))       # below the spine; the other half mirrors it
        for z in split(half, (0.1, -0.5), (-0.05, 0.02)):
            z = inset(z, 0.021)
            for q in (z, ccw([V((p.y, p.x)) for p in z])):
                out += pocket(q, 0.02, 0.6, 0.02, 1.9)
        return out + [GD(0.135, 0.025, (-0.3, -0.3), 0.8), D(0.07, (-0.3, -0.3), 2.2)]
    if key == 'TRIIRIS':
        out = [D(0.47, (0, 0), 0.45), P(ngon(3, 0.23, PI / 2), 2.4, 0.01)]
        for k in range(3):
            a = PI / 2 + math.tau * k / 3
            d = a - math.radians(150)                # along a side, on past the corner
            e = V((math.cos(d), math.sin(d)))
            p = polar(0.2, a)
            out.append(P(stroke([p + e * 0.03, p - e * 0.215], 0.026), 1.2, 0.004))
            out += [B(0.385, 0.425, a + 1.0, a + 1.72, 1.2)] + rivet(polar(0.33, a + 0.72), 0.036, 1.2)
            out.append(S(0.15, 0.03, a + PI / 2 + PI, polar(0.2, a + PI), 1.2))
        return out
    if key == 'TRIFRAME':
        out = []
        for k in range(3):
            a = math.tau * k / 3
            m = tri(0.27, (0, 0))
            b = m[2]
            u = (m[0] - b).normalized()
            arm = pts(b, b + u * 0.3, b + u * 0.3 + V((-0.0693 * 0.866, -0.0693 * 0.5)), b + V((-0.12, 0.0693)),
                      b + V((-0.3, 0.0693)), b + V((-0.3, 0)))
            out.append(P(turned(arm, a, R0), 1.0, [0.035, 0.008, 0.008, 0.012, 0.008, 0.008]))
        out.append(P(tri(0.165), 0.5, 0.02))
        for x in (-0.13, 0, 0.13):
            q = common(pts((x - 0.075, -0.3), (x - 0.02, -0.3), (x + 0.095, 0.2), (x + 0.04, 0.2)), tri(0.13))
            if len(q) > 2:
                out.append(P(q, 1.7, 0.006))
        return out
    if key == 'DELTA':
        wing = pts((-0.4, -0.44), (-0.045, -0.23), (-0.045, 0.34))
        low, up = split(wing, (-0.5, -0.06), (0.1, -0.16))
        out = []
        for q, d in ((offset_ring(low, -0.01), 0.6), (offset_ring(up, -0.01), 1.3)):
            out += [P(q, d, 0.01), P(flipped(q), d, 0.01)]
        return out + [P(pts((-0.022, -0.3), (0, -0.34), (0.022, -0.3), (0.022, 0.42), (0, 0.47), (-0.022, 0.42)), 2.0, 0.006),
                      P(pts((-0.13, -0.42), (0, -0.48), (0.13, -0.42), (0, -0.385)), 1.0, 0.006)]
    if key == 'TRIPAIR':
        a = pts((-0.47, -0.37), (0.37, 0.47), (-0.47, 0.47))
        out = []
        for q in (a, [-p for p in a]):
            out.append(P(q, 0.55, 0.045))
        out.append(P(offset_ring(a, -0.045), 1.7, 0.02))
        out.append(solid(P(offset_ring(a, -0.115), 1, 0.015), -2.0, -0.6))
        b = offset_ring([-p for p in a], -0.045)
        for i in range(4):
            lo = 0.425 - i * 0.1
            q = common(pts((lo - 0.055, -0.5), (lo, -0.5), (lo, 0.5), (lo - 0.055, 0.5)), b)
            out.append(P(q, 1.7, 0.008))
        return out + [q for t in (-0.34, 0.0, 0.34) for q in rivet((t, t), 0.034, 1.0)]
    if key == 'TRIFLANGE':
        c = (0, -0.09)
        out = [(soft(tri(0.285, c), 0.16), 1.0, soft(tri(0.245, c), 0.12)), D(0.1, c, 1.6),
               solid(GD(0.152, 0.045, c), -0.3, 0.1, 0.012, "TUBE", 0.045)]
        for k in range(3):
            p = polar(0.285, PI / 2 + math.tau * k / 3, c)
            out += [GD(0.062, 0.018, p, 0.8), P(ngon(6, 0.024, 0, p), 0.8, 0.0)]
        return out
    if key == 'TRISTRIP':
        out, n = [P(chamfered(0.98, 0.24, 0.05, (0, 0), "1010"), 0.5, 0.012)], 7
        h, w = 0.16, 0.235
        for i in range(n):
            x, s = (i - (n - 1) / 2) * 0.115, 1 if i % 2 else -1
            q = ccw(pts((x - w / 2, -s * h / 2), (x + w / 2, -s * h / 2), (x, s * h / 2)))
            out.append(P(offset_ring(q, -0.014), 1.8, 0.01))
        return out

    # ================================================================ symbols
    if key == 'HEXTECH':
        out = []
        for k, (r0, r1, a0, a1) in enumerate(((0.35, 0.43, 0, 2), (0.35, 0.43, 2, 3), (0.35, 0.43, 3, 5), (0.35, 0.43, 5, 6))):
            c = [PI / 3 * i for i in range(a0, a1 + 1)]
            o, i_ = [polar(r1 / 0.866, a) for a in c], [polar(r0 / 0.866, a) for a in c]
            e = 0.05
            for q in (o, i_):
                u, v = (q[1] - q[0]).normalized(), (q[-2] - q[-1]).normalized()
                q[0], q[-1] = q[0] + u * e, q[-1] + v * e
            out.append(P(o + i_[::-1], 1.0 if k % 2 == 0 else 1.7, 0.01))
        return out + [P(ngon(6, 0.33, 0), 0.5, 0.012), P(ngon(6, 0.235, PI / 6), 1.1, 0.01), P(ngon(6, 0.15, 0), 2.0, 0.01),
                      solid(P(ngon(6, 0.085, 0), 1, 0.008), -2.3, -0.5)] + \
            [D(0.022, polar(0.255, PI / 3 * k), 1.1) for k in range(6)]
    if key == 'HEXCLUSTER':
        r, p = 0.155, 0.29
        cs = [V((0, 0))] + [polar(p, PI / 3 * k) for k in range(6)]
        out = [P(ngon(6, r, PI / 6, c), d, 0.012) for c, d in zip(cs, (0.5, 1.8, 0.5, 1.0, 1.8, 0.5, 1.0))]
        out += [P(ngon(6, 0.1, PI / 6, cs[i]), 1.6, 0.008) for i in (0, 2)]
        out += [solid(P(ngon(6, 0.085, PI / 6, cs[i]), 1, 0.01), -1.3, -0.3) for i in (3, 6)]
        return out + [solid(D(0.06, cs[5]), -0.8, 0.0, 0, "DOME")]
    if key == 'HEXTRACE':
        out = [G(ngon(6, 0.2, PI / 6), 0.035, 1.0, 0.01), P(ngon(6, 0.1, PI / 6), 1.8, 0.01)]
        for k, (bend, far) in enumerate(((1, 0.42), (0, 0.44), (-1, 0.42), (1, 0.42), (0, 0.44), (-1, 0.42))):
            a = PI / 3 * k + PI / 6
            path = [(0.225, 0), (far - 0.02, 0)] if not bend else [(0.225, 0), (0.28, 0), (0.335, 0.055 * bend * S3 / 1.3), (far - 0.02, 0.055 * bend * S3 / 1.3)]
            out.append(P(turned(stroke(path, 0.026), a), 1.0, 0.006))
            e = turned(pts((far, path[-1][1])), a)[0]
            out.append(P(ngon(6, 0.045, a, e), 1.6, 0.006) if bend else D(0.04, e, 1.6))
        return out
    if key == 'TARGETLOCK':
        out = [D(0.17, (0, 0), 0.6), D(0.11, (0, 0), 1.4), solid(D(0.05), -1.7, -0.3, 0, "DOME")]
        for k in range(4):
            a = PI / 2 * k
            out += [B(0.385, 0.455, a + 0.2, a + PI / 2 - 0.2, 0.6), B(0.235, 0.275, a + 0.4, a + PI / 2 - 0.4, 1.0),
                    P(turned(pts((0.215, 0), (0.44, -0.065), (0.44, 0.065)), a), 1.4, 0.008)]
            out += [B(0.408, 0.432, a + 0.45, a + PI / 2 - 0.45, 1.4, rad=0.004)]
        return out
    if key == 'ALIGNMARK':
        out = [P(stroke([(0.2, 0.445), (0.445, 0.445), (0.445, 0.05)], 0.06), 1.0, 0.01),
               P(stroke([(-0.3, -0.445), (-0.445, -0.445), (-0.445, -0.3)], 0.06), 1.0, 0.01),
               P(stroke([(-0.445, 0.25), (-0.445, 0.445), (-0.18, 0.445)], 0.03), 1.0, 0.008)]
        out += [P(rect(0.022, 0.13 if i % 4 == 0 else 0.07, (-0.14 + 0.073 * i, -0.47 + (0.065 if i % 4 == 0 else 0.035))), 1.0, 0.004)
                for i in range(9)]
        q = ngon(4, 0.27, 0, (0, 0.03))
        out += [G(q, 0.03, 1.0, 0.01), P(ngon(4, 0.17, 0, (0, 0.03)), 0.6, 0.008), D(0.065, (0, 0.03), 1.8)]
        out += [P(turned(rect(0.07, 0.026, (0.325, 0)), a, (0, 0.03)), 1.0, 0.004) for a in (0, PI / 2, PI, -PI / 2)]
        return out
    if key == 'INDEXDIAL':
        out = [GD(0.25, 0.03, (0, 0), 1.0), D(0.16, (0, 0), 0.6), P(rect(0.25, 0.045), 1.6, 0.01)]
        for i in range(3, 28):                       # a tick every 12 degrees, open at the top
            a, long = PI / 2 + math.tau * i / 30, i % 3 == 0
            out.append(P(turned(rect(0.13, 0.03, (0.395, 0)) if long else rect(0.07, 0.022, (0.425, 0)), a), 1.0, 0.005))
        return out + [P(pts((0, 0.28), (0.085, 0.45), (-0.085, 0.45)), 1.6, 0.01)]
    if key == 'OCTALOCK':
        o = lambda q: ngon(8, q / math.cos(PI / 8), PI / 8)
        out = [G(o(0.47), 0.03, 0.8, 0.012), P(o(0.3), 0.55, 0.012), P(turned(rect(0.27, 0.27), PI / 4), 1.5, 0.03),
               solid(P(turned(rect(0.14, 0.14), PI / 4), 1, 0.015), -1.8, -0.2), ]
        for k in range(4):
            a = PI / 2 * k
            out.append(P(turned(pts((0.335, -0.055), (0.4, -0.08), (0.4, 0.08), (0.335, 0.055)), a), 1.6, 0.008))
            out.append(D(0.025, polar(0.37, a + PI / 4), 0.8))
        return out
    if key == 'CHARGEBARS':
        out = [P(pts((-0.48, -0.17), (0.37, -0.17), (0.48, 0.05), (0.48, 0.17), (-0.37, 0.17), (-0.48, -0.05)), 0.45, 0.014)]
        for i in range(6):
            x = -0.325 + i * 0.13
            out.append(P(pts((x - 0.085, -0.12), (x + 0.005, -0.12), (x + 0.085, 0.12), (x - 0.005, 0.12)), 0.9 + 0.28 * i, 0.01))
        return out + [P(pts((-0.48, -0.26), (0.1, -0.26), (0.13, -0.215), (-0.48, -0.215)), 0.8, 0.006), D(0.022, (0.19, -0.238), 0.8),
                      P(pts((0.48, 0.26), (-0.1, 0.26), (-0.13, 0.215), (0.48, 0.215)), 0.8, 0.006), D(0.022, (-0.19, 0.238), 0.8)]
    if key == 'GLYPH':
        t = 0.085
        return [P(stroke([(-0.33, 0.45), (-0.33, 0.02), (-0.1, -0.21), (-0.1, -0.46)], t), 1.2, 0.01),
                P(stroke([(-0.16, 0.4), (-0.16, 0.09), (0.05, -0.12), (0.3, -0.12), (0.3, 0.14)], t), 0.6, 0.01),
                P(pts((0.02, 0.46), (0.02, 0.17), (0.17, 0.02), (0.17, 0.31)), 1.2, 0.01),
                P(ngon(4, 0.085, 0, (0.3, 0.33)), 0.6, 0.01), P(stroke([(0.06, -0.46), (0.06, -0.29), (0.37, -0.29)], t), 1.8, 0.01),
                P(pts((-0.42, -0.45), (-0.2, -0.45), (-0.2, -0.23)), 1.8, 0.01)]

    # ================================================================ panels
    if key == 'SEATSLOT':
        c = (0.13, -0.055)

        def key_hole(g):                             # a hexagon with as many points as the head around it
            q = ngon(6, 0.058 - max(g, -0.018), 0, c)
            return [q[i].lerp(q[(i + 1) % 6], k / 11) for i in range(6) for k in range(11)]
        return [S(0.96, 0.14, 0, (0, 0.0), 1.0), S(0.89, 0.07, 0, (0, 0.0), 2.0), D(0.155, c, 1.4),
                solid((D(0.115, c)[0], 1, None), -2.3, -0.45), solid((lambda g: ngon(66, 0.106 + max(g, -0.018), 0, c), 1, key_hole), -0.75, 0.0),
                S(0.16, 0.02, 0, (-0.3, 0.13), 0.5), D(0.013, (-0.4, -0.12), 0.5), D(0.013, (0.4, -0.12), 0.5)]
    hair = lambda line, rad=0.0: P(stroke(line, 0.009), 0.3, rad)          # a fine panel joint
    pin = lambda *c: D(0.013, c, 0.6)
    dash = lambda x, y, a=0.0, l=0.1: S(l, 0.02, a, (x, y), 0.6)
    if key == 'HAIRPANEL':
        a = pts((-0.48, -0.36), (0.34, -0.36), (0.48, -0.22), (0.48, 0.36), (-0.3, 0.36), (-0.48, 0.18))
        return [G(a, 0.01, 0.35, [0.12, 0.008, 0.008, 0.12, 0.008, 0.008]), dash(-0.34, 0.1, PI / 4), dash(0.3, 0.29, 0, 0.16), dash(0.41, -0.1, PI / 2),
                pin(-0.37, -0.25), pin(-0.3, -0.25), pin(0.33, -0.27), pin(0.4, 0.2), dash(-0.06, -0.29, 0, 0.12)] + \
            [D(0.027, (-0.06 + 0.1 * i + (0.05 if j % 2 else 0), -0.04 + 0.0866 * j), 1.3) for i, j in ((0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (0, 2), (1, 2))]
    if key == 'HAIRJOG':
        out = [hair([(-0.48, -0.1), (-0.22, -0.1), (-0.12, 0.0), (0.06, 0.0), (0.06, 0.04), (0.2, 0.04), (0.28, 0.12), (0.48, 0.12)]),
               hair([(-0.07, -0.035), (0.095, -0.035), (0.095, 0.005), (0.215, 0.005), (0.25, 0.04)])]
        out += [pin(*c) for c in ((-0.41, -0.05), (-0.24, -0.05), (-0.41, -0.15), (-0.06, 0.05), (0.33, 0.17), (0.44, 0.17), (0.3, 0.06), (0.2, -0.06))]
        return out + [dash(0.41, 0.045, 0, 0.1), dash(-0.2, -0.17, PI / 4, 0.09), dash(0.08, 0.11, 0, 0.12)]
    if key == 'HAIRJOINT':
        a = pts((-0.17, -0.2), (0.11, -0.2), (0.2, -0.11), (0.2, 0.2), (-0.08, 0.2), (-0.17, 0.11))
        out = [G(a, 0.01, 0.35, [0.05, 0.006, 0.006, 0.05, 0.006, 0.006]), hair([(-0.48, 0.0), (-0.34, 0.0), (-0.3, 0.04), (-0.192, 0.04)]),
               hair([(0.222, -0.03), (0.3, -0.03), (0.38, -0.11), (0.48, -0.11)]), hair([(0.03, 0.222), (0.03, 0.3), (0.1, 0.37), (0.1, 0.48)]),
               hair([(-0.04, -0.222), (-0.04, -0.33), (-0.1, -0.39), (-0.1, -0.48)])]
        out += [GD(0.062, 0.016, (0.015, 0.0), 1.0), D(0.024, (0.015, 0.0), 1.0)]
        out += [pin(*c) for c in ((-0.11, -0.14), (0.14, 0.14), (-0.27, 0.1), (-0.4, 0.06), (0.28, 0.03), (0.42, -0.05), (0.09, 0.27), (-0.1, -0.29), (0.02, -0.4))]
        return out + [dash(-0.1, 0.09, PI / 4, 0.07), dash(0.12, -0.11, PI / 4, 0.07), dash(0.33, 0.24, PI / 2, 0.14), dash(-0.34, -0.2, 0, 0.14)]
    if key == 'MICROPINS':
        return [pin(*c) for c in ((-0.4, 0.3), (-0.4, 0.14), (-0.1, 0.22), (0.18, 0.36), (0.3, -0.02), (0.38, -0.02), (-0.28, -0.3), (0.08, -0.36), (0.42, -0.32))] + \
            [dash(-0.27, 0.36, 0, 0.14), dash(0.12, 0.12, PI / 4, 0.09), dash(0.4, 0.26, PI / 2, 0.16), dash(-0.38, -0.12, PI / 2, 0.1),
             dash(-0.08, -0.12, 0, 0.1), dash(0.24, -0.26, -PI / 4, 0.09), dash(-0.12, -0.38, 0, 0.12)]
    if key == 'MICROCORNER':
        out = [pin(*c) for c in ((-0.42, 0.44), (-0.42, 0.28), (-0.42, 0.06), (-0.3, -0.3), (-0.42, -0.42), (-0.06, -0.42), (0.16, -0.42), (0.44, -0.42))]
        out += [dash(-0.42, 0.17, PI / 2, 0.1), dash(-0.42, -0.16, PI / 2, 0.18), dash(-0.22, -0.42, 0, 0.14), dash(0.3, -0.42, 0, 0.12), dash(-0.2, -0.2, PI / 4, 0.09)]
        return out + [q for x in (0.0, 0.11) for q in (P(rect(0.08, 0.08, (x, -0.3)), 0.7, 0.016), P(rect(0.045, 0.045, (x, -0.3)), 1.3, 0.01))]
    if key == 'STEPARMOR':
        a = pts((-0.48, -0.36), (-0.36, -0.48), (0.28, -0.48), (0.48, -0.28), (0.48, 0.36), (0.36, 0.48), (-0.14, 0.48), (-0.22, 0.4),
                (-0.48, 0.4))
        out = [P(a, 0.4, 0.012), G(offset_ring(a, -0.045), 0.03, 1.3, 0.012)]
        out += [P(pts((-0.31, -0.17), (-0.17, -0.31), (0.15, -0.31), (0.31, -0.15), (0.31, 0.19), (0.19, 0.31), (-0.11, 0.31), (-0.25, 0.17), (-0.31, 0.17)),
                  0.9, 0.012), P(pts((-0.2, -0.2), (0.1, -0.2), (0.2, -0.1), (0.2, 0.09), (-0.2, 0.09)), 1.8, 0.012),
                S(0.2, 0.034, 0, (0.06, 0.2), 1.8)]
        for p in ((-0.31, -0.31), (0.285, -0.285), (0.315, 0.315), (-0.3, 0.262)):
            out += rivet(p, 0.034, 1.3)
        return out
    if key == 'WINGARMOR':
        half = [(0.1, -0.44), (0.2, -0.34), (0.34, -0.34), (0.48, -0.06), (0.48, 0.26), (0.38, 0.36), (0.16, 0.36), (0.09, 0.44)]
        a = pts(*half) + pts(*[(-x, y) for x, y in reversed(half)])
        out = [G(a, 0.03, 1.1, 0.01)]
        in1 = pts((0.055, -0.27), (0.17, -0.27), (0.3, -0.27), (0.405, -0.05), (0.405, 0.06), (0.055, -0.07))
        in2 = pts((0.055, -0.02), (0.405, 0.11), (0.405, 0.23), (0.35, 0.285), (0.055, 0.285))
        out += [P(in1, 0.5, 0.012), P(flipped(in1), 0.5, 0.012), P(in2, 0.9, 0.012), P(flipped(in2), 0.9, 0.012)]
        for s in (1, -1):
            q = pts((0.12, 0.06), (0.33, 0.14), (0.33, 0.215), (0.12, 0.215))
            out.append(P(q if s > 0 else flipped(q), 1.6, 0.01))
            out += [D(0.03, (s * 0.285, -0.17), 1.6)]
            out.append(S(0.11, 0.032, 0.35 * s, (s * 0.15, -0.17), 1.6))
        return out + [P(rect(0.035, 0.5, (0, 0.03)), 1.6, 0.012), D(0.028, (0, -0.32), 1.6)]
    if key == 'ANGLESPLIT':
        q = chamfered(0.96, 0.96, 0.14, (0, 0), "0101")
        a, b = split(q, (-0.5, 0.0), (0.5, 0.34))
        b0, b1 = split(b, (0.1, -0.5), (-0.08, 0.3))
        h = 0.012
        a, b0, b1 = (offset_ring(z, -h) for z in (a, b0, b1))
        out = [P(a, 0.5, 0.01), P(b0, 1.5, 0.01), P(b1, 0.9, 0.01)]
        out += [P(pts((-0.4, 0.13), (-0.1, 0.232), (-0.1, 0.29), (-0.4, 0.29)), 1.4, 0.01), S(0.2, 0.035, 0, (0.18, 0.41), 1.4),
                solid(P(offset_ring(b0, -0.07), 1, 0.01), -1.8, -0.6)]
        out += [P(offset_ring(pts((0.17, -0.4), (0.39, -0.4), (0.39, 0.19), (0.03, 0.07)), 0.0), 1.7, 0.012)]
        for p in ((-0.3, 0.405), (0.41, 0.4)):
            out += rivet(p, 0.03, 1.1)
        return out
    if key == 'HINGEHATCH':
        a = pts((-0.36, -0.47), (0.25, -0.47), (0.46, -0.26), (0.46, 0.47), (-0.36, 0.47))
        out = [G(a, 0.026, 1.2, [0.03, 0.02, 0.02, 0.06, 0.03]),
               P(pts((-0.2, -0.33), (0.2, -0.33), (0.32, -0.21), (0.32, 0.02), (-0.2, 0.02)), 0.5, 0.02),
               P(pts((-0.13, -0.27), (0.17, -0.27), (0.26, -0.18), (0.26, -0.04), (-0.13, -0.04)), 1.2, 0.015),
               P(rect(0.27, 0.19, (0.16, 0.24)), 1.6, 0.035)]
        out.append(solid(P(rect(0.07, 0.24, (0.16, 0.24)), 1, 0.01), -1.9, -0.3))
        for y in (-0.25, 0.25):
            out += [P(rect(0.15, 0.3, (-0.405, y)), 1.4, 0.02),
                    solid(S(0.27, 0.085, PI / 2, (-0.405, y)), -1.7, 0.0, 0.01, "TUBE", 0.085)]
        for p in ((-0.25, 0.37), (0.36, 0.38), (-0.26, -0.385)):
            out.append(D(0.026, p, 0.5))
        return out
    if key == 'ROUNDHATCH':
        out = [GD(0.48, 0.026, (0, 0), 1.2), D(0.25, (0, 0), 0.5), S(0.4, 0.2, 0, (0, 0), 1.7),
               solid(S(0.42, 0.065, 0, (0, 0)), -2.0, 0.0, 0.004, "TUBE", 0.065)]
        for k in range(8):
            out += rivet(polar(0.385, PI / 4 * k + PI / 8), 0.034, 1.0)
        return out + [B(0.3, 0.325, PI / 2 * k + 0.25, PI / 2 * k + 1.32, 0.9, rad=0.006) for k in (0, 1, 2, 3)]
    if key == 'CORNERPLATE':
        a = pts((-0.48, -0.48), (0.4, -0.48), (0.48, -0.4), (0.48, -0.2), (0.42, -0.14), (0.02, -0.14), (-0.14, 0.02), (-0.14, 0.42),
                (-0.2, 0.48), (-0.4, 0.48), (-0.48, 0.4))
        out = [G(a, 0.03, 1.0, 0.014)]
        b = pts((-0.42, -0.42), (0.04, -0.42), (0.04, -0.2), (-0.01, -0.2), (-0.2, -0.01), (-0.2, 0.04), (-0.42, 0.04))
        out += [P(b, 0.5, 0.012), P(pts((-0.37, -0.37), (-0.09, -0.37), (-0.09, -0.19), (-0.19, -0.09), (-0.37, -0.09)), 1.4, 0.012)]
        out += bolt((0.34, -0.31), 0.06, 1.0) + bolt((-0.31, 0.34), 0.06, 1.0)
        out += [S(0.14, 0.035, PI / 2, (0.132, -0.31), 1.4), S(0.14, 0.035, PI / 2, (0.2, -0.31), 1.4),
                S(0.14, 0.035, 0, (-0.31, 0.132), 1.4), S(0.14, 0.035, 0, (-0.31, 0.2), 1.4)]
        return out
    if key == 'CORNERGUARD':
        out, cell = [], rect(0.96, 0.96)
        for lo, hi, d in ((-0.1, 0.13, 0.5), (-0.34, -0.14, 1.0)):     # bands across the corner
            out.append(P(common(pts((lo + 0.5, -0.5), (hi + 0.5, -0.5), (-0.5, hi + 0.5), (-0.5, lo + 0.5)), cell), d, 0.012))
        out.append(P(pts((-0.48, -0.48), (0.1, -0.48), (-0.48, 0.1)), 1.5, 0.02))
        out.append(solid(P(pts((-0.42, -0.42), (-0.04, -0.42), (-0.42, -0.04)), 1, 0.015), -1.8, -0.5))
        out += [S(0.17, 0.045, -PI / 4, V((0.0075 + t, 0.0075 - t)), 1.5) for t in (-0.27, 0.0, 0.27)]
        for t in (-0.135, 0.135):
            out += rivet(V((0.0075 + t, 0.0075 - t)), 0.034, 1.5)
        out += [D(0.03, V((-0.12 + t, -0.12 - t)), 1.5) for t in (-0.2, -0.1, 0.0, 0.1, 0.2)]
        return out + [P(stroke([(0.46, -0.275), (-0.275, 0.46)], 0.024), 1.0, 0.004)]
    if key == 'XBRACE':
        out = [G(rect(0.97, 0.97), 0.018, 0.7, 0.03)]
        for k in range(4):
            a = PI / 2 * k
            out += [(P(turned(q[0], a), q[1], q[2])) for q in
                    ((pts((-0.235, 0.405), (-0.035, 0.205), (0.035, 0.205), (0.235, 0.405)), 0.7, 0.04),
                     (pts((-0.165, 0.375), (-0.022, 0.235), (0.022, 0.235), (0.165, 0.375)), 1.7, 0.02))]
            for c, s in ((0.06, 0.15), (0.122, 0.13)):
                out.append(P(turned(stroke([(-s, s + c), (0, c), (s, s + c)], 0.022), a), 0.7, 0.004))
            out.append(P(turned(rect(0.44, 0.014, (0.405, 0)), a + PI / 4), 0.7, 0.003))
            out += [q for c in ((0.41, 0.31), (0.31, 0.41)) for q in rivet(turned(pts(c), a)[0], 0.026, 0.8)]
        return out + [P(ngon(4, 0.026, PI / 4), 2.0, 0.0)]
    if key == 'XHUB':
        frame = chamfered(0.98, 0.72, 0.07)
        out = [G(frame, 0.022, 0.8, 0.012)]
        top = pts((-0.33, 0.29), (-0.11, 0.155), (0.11, 0.155), (0.33, 0.29))
        side = pts((0.195, 0.09), (0.42, 0.235), (0.42, -0.235), (0.195, -0.09))
        for q in (top, [-p for p in top], side, [-p for p in side]):
            out += pocket(offset_ring(ccw(q), -0.0), 0.022, 0.6, 0.022, 1.7)
        out += [GD(0.125, 0.025, (0, 0), 0.8), D(0.065, (0, 0), 2.0)]
        for p in ((0.265, 0.19),):
            for sx in (1, -1):
                for sy in (1, -1):
                    out.append(S(0.1, 0.02, math.atan2(sy * 0.2, sx * 0.31), (sx * 0.262, sy * 0.19), 0.8))
        return out
    if key == 'ARMBRACKET':
        bc = V((-0.3, -0.28))
        arc = [polar(0.17, math.radians(150 + 150 * k / 28), bc) for k in range(29)]
        line = arc + pts((0.26, -0.17), (0.47, 0.1), (0.47, 0.36), (0.36, 0.47), (0.1, 0.47), (-0.1, 0.41))
        out = [G(line, 0.02, 0.8, 0.03), D(0.125, bc, 0.6), D(0.085, bc, 2.2), solid(GD(0.117, 0.03, bc), -0.9, 0.0, 0.006, "TUBE", 0.03)]
        inner = pts((-0.03, -0.26), (0.22, -0.13), (0.42, 0.12), (0.42, 0.34), (0.34, 0.42), (0.12, 0.42), (-0.06, 0.365), (-0.27, -0.01))
        up, lo = split(inner, (-0.16, -0.15), (0.43, 0.22))
        u0, u1 = split(up, (0.13, -0.1), (0.05, 0.5))
        l0, l1 = split(lo, (0.28, -0.3), (0.1, 0.1))
        l2, l3 = split(l0, (0.5, -0.02), (0.2, 0.11))
        u2, u3 = split(u0, (-0.02, -0.1), (-0.3, 0.25))
        for q in (u1, u2, u3, l1, l2, l3):
            q = inset(q, 0.017)
            if len(q) > 2 and area(q) > 0.003:
                out += pocket(q, 0.02, 0.6, 0.016, 1.9)
        return out
    if key == 'EDGEBRACKET':
        line = pts((-0.48, -0.1), (-0.4, -0.15), (0.4, -0.15), (0.48, -0.09), (0.48, 0.0), (0.3, 0.17), (-0.36, 0.17), (-0.48, 0.06))
        out = [G(line, 0.018, 0.8, 0.02), D(0.056, (-0.38, 0.0), 0.6), D(0.034, (-0.38, 0.0), 2.0)]
        out += [D(0.026, (0.413, -0.05), 1.8)]
        inner = pts((-0.29, -0.11), (0.35, -0.11), (0.35, 0.055), (0.28, 0.13), (-0.29, 0.13))
        xs = (-0.29, -0.13, 0.03, 0.19, 0.36)
        for i in range(4):
            cell = common(pts((xs[i] + 0.006, -0.2), (xs[i + 1] - 0.006, -0.2), (xs[i + 1] - 0.006, 0.2), (xs[i] + 0.006, 0.2)), inner)
            a, b = ((xs[i], -0.11), (xs[i + 1], 0.13)) if i % 2 else ((xs[i], 0.13), (xs[i + 1], -0.11))
            for q in split(cell, a, b):
                out += pocket(inset(q, 0.011), 0.014, 0.6, 0.0135, 1.8)
        return out
    if key == 'EDGESTEP':
        a = pts((-0.49, -0.1), (-0.33, -0.1), (-0.3, -0.06), (-0.12, -0.06), (-0.09, -0.1), (0.22, -0.1), (0.26, -0.06), (0.49, -0.06),
                (0.49, 0.065), (0.42, 0.1), (0.1, 0.1), (0.06, 0.06), (-0.06, 0.06), (-0.1, 0.1), (-0.49, 0.1))
        out = [G(a, 0.022, 1.0, 0.006)]
        out += [P(pts((0.13, -0.05), (0.2, -0.05), (0.24, -0.012), (0.44, -0.012), (0.44, 0.03), (0.41, 0.05), (0.13, 0.05)), 0.5, 0.006),
                S(0.15, 0.03, 0, (0.33, 0.019), 1.5), P(rect(0.035, 0.062, (0.175, 0.0)), 1.5, 0.006), S(0.16, 0.034, 0, (-0.19, 0.01), 1.5),
                P(rect(0.032, 0.066, (-0.045, -0.02)), 1.5, 0.006)]
        return out + rivet((-0.413, 0.0), 0.034, 1.0) + rivet((0.045, -0.018), 0.03, 1.0)
    if key == 'EDGETUBE':
        out = [S(0.98, 0.17, 0, (0, 0), 1.3), solid(S(0.9, 0.075), -1.6, 0.0, -0.01, "TUBE", 0.075)]
        for x in (-0.3, 0.0, 0.3):
            out.append(solid(P(chamfered(0.085, 0.14, 0.02, (x, 0)), 1, 0.006), -1.6, 0.0, 0.006))
        return out + [D(0.02, (x, y), 0.8) for x in (-0.15, 0.15) for y in (-0.125, 0.125)]
    if key == 'EDGETEETH':
        out = [P(chamfered(0.98, 0.18, 0.05, (0, 0), "0101"), 0.45, 0.01)]
        for i in range(9):
            x = -0.3 + i * 0.075
            out.append(P(pts((x - 0.045, -0.06), (x - 0.005, -0.06), (x + 0.045, 0.06), (x + 0.005, 0.06)), 1.8, 0.008))
        return out + rivet((-0.425, 0.0), 0.034, 1.4) + rivet((0.425, 0.0), 0.034, 1.4)
    if key == 'TECHCORE':
        a = pts((-0.47, -0.33), (-0.33, -0.47), (0.16, -0.47), (0.24, -0.39), (0.47, -0.39), (0.47, 0.2), (0.39, 0.28), (0.39, 0.47), (-0.28, 0.47),
                (-0.47, 0.28))
        c = (-0.1, 0.06)
        out = [G(a, 0.026, 1.0, 0.012), D(0.25, c, 0.5), (D(0.2, c)[0], 1.3, D(0.135, c)[0]), D(0.07, c, 1.6)]
        out += [P(pts((0.22, 0.02), (0.4, 0.02), (0.4, 0.17), (0.32, 0.25), (0.32, 0.4), (0.13, 0.4), (0.13, 0.33), (0.22, 0.24)), 0.6, 0.012),
                S(0.12, 0.035, PI / 2, (0.34, 0.1), 1.6), D(0.03, (0.255, 0.33), 1.6)]
        out += [P(rect(0.035, 0.13, (-0.24 + 0.065 * i, -0.32)), 1.3, 0.008) for i in range(5)]
        out += bolt((0.33, -0.25), 0.065, 1.0)
        return out + [D(0.026, (-0.33, -0.2), 0.8), D(0.026, (0.16, -0.14), 0.8), S(0.11, 0.024, PI / 2, (0.16, -0.3), 0.8)]
    if key == 'TECHBAY':
        a = pts((-0.48, -0.44), (0.3, -0.44), (0.48, -0.26), (0.48, 0.44), (0.06, 0.44), (-0.04, 0.34), (-0.48, 0.34))
        out = [P(a, 0.9, 0.016)]
        m = pts((-0.41, -0.07), (-0.05, -0.07), (0.03, 0.01), (0.03, 0.27), (-0.41, 0.27))
        out += [solid(P(m, 1, 0.012), -1.2, 0.0), solid(P(pts((-0.34, 0.0), (-0.1, 0.0), (-0.04, 0.06), (-0.04, 0.2), (-0.34, 0.2)), 1, 0.01), -0.3, 0.0, 0.016)]
        out += [P(rect(0.27, 0.05, (0.265, y)), 2.2, 0.012) for y in (-0.07, 0.02, 0.11, 0.2, 0.29)]
        path = pts((-0.53, -0.21), (-0.14, -0.21))
        path += [V((-0.14, -0.31)) + V((math.sin(t), math.cos(t))) * 0.1 for t in (PI / 4 * k / 8 for k in range(1, 9))]
        e = path[-1]
        d = V((1, -1)).normalized()
        f = e + d * 0.03
        cc = f + V((1, 1)).normalized() * 0.1
        path += [cc + V((math.sin(t), math.cos(t))) * 0.1 for t in (PI + PI / 4 - PI / 4 * k / 8 for k in range(9))]
        path += pts((0.26, path[-1].y))
        out += [solid(P(stroke(path, 0.06), 1, 0.004), -1.2, 0.0, -0.012, "TUBE", 0.06),
                solid(P(rect(0.1, 0.12, (0.25, path[-1].y)), 1, 0.01), -1.2, 0.0, 0.0), solid(P(rect(0.05, 0.1, (-0.3, -0.21)), 1, 0.008), -1.2, 0.0, 0.004)]
        return out
    if key == 'TECHLID':
        a = pts((-0.47, -0.47), (0.08, -0.47), (0.14, -0.41), (0.33, -0.41), (0.47, -0.27), (0.47, 0.06), (0.41, 0.12), (0.41, 0.3), (0.47, 0.36),
                (0.47, 0.47), (-0.33, 0.47), (-0.47, 0.33), (-0.47, 0.06), (-0.4, -0.01), (-0.4, -0.2), (-0.47, -0.27))
        out = [G(a, 0.026, 1.1, 0.008)]
        out += [P(pts((-0.33, 0.0), (0.05, 0.0), (0.34, 0.0), (0.34, 0.39), (-0.29, 0.39), (-0.39, 0.29), (-0.39, 0.06)), 0.5, 0.012),
                P(pts((-0.3, 0.06), (0.0, 0.06), (0.1, 0.16), (0.1, 0.33), (-0.26, 0.33), (-0.33, 0.26), (-0.33, 0.09)), 1.2, 0.01)]
        out += [S(0.24, 0.035, PI / 2, (0.17 + 0.06 * i, 0.195), 1.5) for i in range(3)]
        out += bolt((-0.23, -0.25), 0.085, 1.0)
        out += [G(pts((-0.08, -0.36), (0.1, -0.36), (0.16, -0.3), (0.3, -0.3), (0.39, -0.21), (0.39, -0.07), (-0.08, -0.07)), 0.022, 0.8, 0.008),
                P(rect(0.16, 0.08, (0.05, -0.18)), 1.2, 0.01), D(0.026, (0.3, -0.15), 1.2), D(0.026, (0.21, -0.15), 1.2)]
        return out

    # ================================================================ vents
    if key == 'SCOOPTAPER':
        def tear(x0, x1, h, n=40):
            """A half-round head at the right, a straight taper to a small round tip at the left."""
            def make(g):
                a, q = h + g, 0.014 + max(g, -0.01)
                a = max(a, 0.006)
                c1, c0 = x1 - h, x0 + 0.014
                t = math.acos(max(-1.0, min(1.0, (q - a) / (c1 - c0))))      # where the taper touches both circles
                t = PI - t
                out = [V((c1 + math.cos(u) * a, math.sin(u) * a)) for u in (-(PI - t) + 2 * (PI - t) * k / n for k in range(n + 1))]
                return out + [V((c0 + math.cos(u) * q, math.sin(u) * q)) for u in (PI - t + 2 * t * k / 16 for k in range(17))]
            return make
        out = []
        for k in range(6):
            f = k / 5
            out.append((tear(-0.48 + 0.62 * f, 0.48 - 0.07 * f, 0.135 - 0.07 * f), 0.35 + 0.45 * k))
        return out
    if key == 'DOTBLOCK':
        return [D(0.034, ((i - 1.5) * 0.17 + (j - 1) * 0.085, (j - 1) * 0.125), 1.6) for j in range(3) for i in range(4)] + \
            [S(0.17, 0.022, 0, (-0.255, 0.24), 0.5), D(0.013, (0.34, -0.235), 0.5)]
    if key == 'DOTTRAIL':
        p, h = 0.15, 0.13
        spots = [(0, 0), (1, 0), (2, 0), (0, 1), (1, 1), (0, 2), (1, 2), (0, 3), (3, 0)]
        return [D(0.036, (-0.24 + i * p + (p / 2 if j % 2 else 0), -0.2 + j * h), 1.6) for i, j in spots] + \
            [S(0.11, 0.022, PI / 4, (0.22, 0.1), 0.5)]
    if key == 'MESHINSERT':
        a = pts((-0.48, -0.22), (-0.34, -0.36), (0.48, -0.36), (0.48, 0.22), (0.34, 0.36), (-0.48, 0.36))
        b = offset_ring(a, -0.065)
        out = [P(b, 1.0, 0.014), solid((soft(a, 0.02), 1, lambda g: soft(b, 0.014)(-g)), -0.3, 0.0, 0.014)]
        w = offset_ring(a, -0.085)
        return out + [P(ngon(6, 0.04, PI / 6, c), 2.4, 0.0) for c in honey(w, 0.032, 0.0965, 0.0)]
    if key == 'ARROWVENT':
        a = pts((-0.28, -0.47), (0.28, -0.47), (0.46, -0.29), (0.46, 0.24), (0.23, 0.47), (-0.23, 0.47), (-0.46, 0.24), (-0.46, -0.29))
        w = clipped(offset_ring(a, -0.045), (0.018, 0.5), (0.018, -0.5))
        out = [P(a, 0.5, 0.014)]
        for i in range(-6, 8):
            y = i * 0.105
            q = common(pts((0, y), (0.5, y - 0.27), (0.5, y - 0.21), (0, y + 0.06)), w)
            if len(q) > 2 and area(q) > 0.006:
                out += [P(q, 2.0, 0.008), P(flipped(q), 2.0, 0.008)]
        return out
    if key == 'BARGRILLE':
        a = chamfered(0.96, 0.66, 0.1, (0, 0), "0101")
        out = [P(a, 0.5, 0.014), P(offset_ring(a, -0.06), 2.2, 0.014)]
        out += [solid(S(0.9, 0.05, 0, (0, y)), -1.5, -0.55, 0.018, "TUBE", 0.05) for y in (-0.18, -0.09, 0, 0.09, 0.18)]
        return out + [solid(P(rect(0.05, 0.6, (x, 0)), 1, 0.006), -2.5, -0.45) for x in (-0.2, 0.2)]
    if key == 'DIAMESH':
        a = pts((-0.47, -0.47), (0.47, -0.47), (0.47, 0.13), (0.13, 0.47), (-0.47, 0.47))
        w = pts((-0.42, -0.17), (-0.17, -0.42), (0.42, -0.42), (0.42, 0.11), (0.11, 0.42), (-0.42, 0.42))
        out = [P(pts((-0.47, -0.14), (-0.14, -0.47), (0.47, -0.47), (0.47, 0.13), (0.13, 0.47), (-0.47, 0.47)), 0.5, 0.016)]
        p = 0.074
        for i in range(-7, 8):
            for j in range(-7, 8):
                if (i + j) % 2 == 0:
                    c = V((i * p, j * p))
                    if inside(w, c, 0.04):
                        out.append(P(ngon(4, 0.055, 0, c), 2.2, 0.005))
        return out + bolt((-0.38, -0.38), 0.075, 1.0)
    if key == 'HEXVENT':
        out, v = [P(ngon(6, 0.49), 0.45, 0.02)], [polar(0.44, PI / 3 * k) for k in range(6)]
        for k in range(3):                           # three fields of slats that meet in the middle
            along, side = v[2 * k], v[(2 * k + 2) % 6]
            for i in range(4):
                lo, hi = 0.07 + i * 0.235, 0.07 + i * 0.235 + 0.15
                out.append(P([along * lo + side * 0.07, along * hi + side * 0.07, along * hi + side * 0.985, along * lo + side * 0.985], 2.0, 0.01))
        return out
    if key == 'LONGVENT':
        out = [S(0.98, 0.21, 0, (0, 0), 0.5)]
        for x in (-1, 1):
            out += [S(h, 0.042, 0, (x * (0.085 + h / 2), y), 2.0) for y, h in ((-0.064, 0.32), (0.0, 0.345), (0.064, 0.32))]
        return out + rivet((0, 0), 0.045, 1.3)

    # ================================================================ wear
    if key == 'WEARCHIPS':
        big = shard(11, 15, 0.27, 0.21, (-0.05, 0.03), 0.34, 0.35)
        out = [P(big, 0.5, 0.006), P([V((-0.07, 0.04)) + (p - V((-0.05, 0.03))) * 0.62 for p in shard(23, 12, 0.25, 0.2, (-0.05, 0.03), 0.34, 0.35)], 1.0, 0.006)]
        for s, n, r, c in ((3, 8, 0.07, (0.33, 0.1)), (5, 7, 0.045, (0.25, 0.28)), (8, 7, 0.055, (-0.38, -0.12)), (9, 7, 0.035, (0.3, -0.07)),
                           (13, 8, 0.06, (0.16, -0.28)), (15, 6, 0.03, (-0.25, -0.27)), (17, 6, 0.032, (-0.2, 0.34)), (19, 6, 0.028, (0.43, -0.03)),
                           (21, 6, 0.026, (0.06, 0.34))):
            out.append(P(shard(s, n, r, r * 0.75, c, 0.3, s), 0.5, 0.004))
        return out
    if key == 'WEARNICK':
        top = [(0.47, 0), (0.43, 0.05), (0.36, 0.06), (0.31, 0.12), (0.24, 0.13), (0.19, 0.22), (0.1, 0.25), (0.05, 0.21), (-0.03, 0.27), (-0.1, 0.2),
               (-0.17, 0.19), (-0.21, 0.11), (-0.3, 0.1), (-0.34, 0.045), (-0.44, 0.035), (-0.48, 0)]
        mid = [(0.3, -0.012), (0.24, 0.06), (0.17, 0.08), (0.13, 0.155), (0.06, 0.16), (0.02, 0.13), (-0.04, 0.17), (-0.1, 0.1), (-0.17, 0.09), (-0.25, -0.012)]
        low = [(0.17, -0.024), (0.12, 0.05), (0.06, 0.09), (0.0, 0.06), (-0.06, 0.08), (-0.14, -0.024)]
        return [P(pts(*[(x, y - 0.1) for x, y in q]), d, 0.008) for q, d in ((top, 0.5), (mid, 1.1), (low, 1.8))]
    if key == 'WEARSCRATCH':
        def line(a, b, bow, w, n=13):
            a, b = V(a), V(b)
            d = (b - a)
            m = V((-d.y, d.x)) * bow
            t = [k / (n - 1) for k in range(n)]
            return [a + d * q + m * (4 * q * (1 - q)) for q in t], [w * (0.18 + 0.82 * math.sin(PI * min(q * 1.5, 0.5 + q * 0.5)) ** 0.8) for q in t]
        out = []
        for a, b, bow, w, d in (((-0.46, -0.2), (0.34, 0.32), 0.02, 0.034, 0.6), ((-0.4, -0.27), (0.2, 0.1), 0.02, 0.022, 0.6),
                                ((-0.15, 0.09), (0.18, 0.31), 0.015, 0.02, 0.6), ((-0.2, -0.25), (0.45, 0.2), 0.025, 0.028, 0.6),
                                ((0.12, -0.19), (0.43, 0.03), 0.02, 0.02, 0.6), ((-0.44, 0.0), (-0.24, 0.12), 0.02, 0.02, 0.6),
                                ((-0.22, 0.4), (0.12, -0.38), -0.03, 0.03, 1.0)):
            out.append((streak(*line(a, b, bow, w)), d))
        return out
    if key == 'WEARGOUGE':
        def drop(x0, x1, w, y=0.0, n=40):
            """Blunt at the right, a long tail to the left."""
            def make(g):
                out = []
                for k in range(n + 1):
                    q = k / n
                    x = x1 - (x1 - x0) * q ** 1.25
                    h = w / 2 * (math.sin(PI * min(1, q * 2.2 if q < 0.227 else 0.5 + (q - 0.227) * 0.63)) ** 0.75 if 0 < q < 1 else 0)
                    h *= 1 + 0.07 * math.sin(q * 23) + 0.05 * math.sin(q * 41 + 1)
                    out.append((x, h, 0.06 * math.sin((x + 0.5) * 2.2)))
                f = 1 + g / (w / 2)
                cx = (x0 + x1) / 2
                fx = 1 + 2 * g / (x1 - x0)
                up = [V((cx + (x - cx) * fx, y + m + h * max(f, 0.05))) for x, h, m in out]
                lo = [V((cx + (x - cx) * fx, y + m - h * max(f, 0.05))) for x, h, m in out[1:-1]]
                return up + lo[::-1]
            return make
        lip = [polar(0.118 + 0.01 * math.sin(3 * a), a, (0.3, 0.06)) for a in (-1.25 + 2.5 * k / 24 for k in range(25))]
        out = [(drop(-0.47, 0.38, 0.17), 0.5), (drop(-0.25, 0.355, 0.115), 1.1), (drop(-0.02, 0.33, 0.065), 1.8)]
        out.append(solid((streak(lip, [0.012 + 0.032 * math.sin(PI * k / 24) for k in range(25)]), 1), -0.4, 0.0, 0.01))
        return out + [(streak([(-0.38, -0.1), (-0.2, -0.085), (0.02, -0.07)], [0.01, 0.02, 0.008]), 0.5)]
    if key == 'WEARDENT':
        def ring(r, seed, amp):
            rnd = random.Random(seed)
            ph = [rnd.uniform(0, 6.28) for _ in range(3)]
            return lambda g: [polar(r * (1 + amp * (math.sin(2 * a + ph[0]) + 0.5 * math.sin(3 * a + ph[1]) + 0.25 * math.sin(5 * a + ph[2]))) + g, a)
                              for a in (math.tau * k / 96 for k in range(96))]
        o, i = ring(0.34, 2, 0.035), ring(0.22, 5, 0.05)
        return [(ring(0.43, 1, 0.035), 0.3), (o, 0.9, lambda g: moved(i(-g), 0.045, 0.03))]
    if key == 'WEARIMPACT':
        hole = shard(4, 16, 0.15, 0.15, (0, 0), 0.16)
        out = [P(shard(6, 18, 0.215, 0.215, (0, 0), 0.12), 0.8, 0.008), P(hole, 2.0, 0.008)]
        rim = lambda r: (lambda g: [polar(r * (1 + 0.035 * math.sin(3 * a + 1) + 0.03 * math.sin(7 * a)) + g, a) for a in (math.tau * k / 96 for k in range(96))])
        q = rim(0.26)
        out.append(solid((lambda g: q(max(g, -0.0218)), 1, lambda g: q(-0.045 - max(g, -0.0218))), -0.4, 0.0, 0.003, "TUBE", 0.045))
        for a, l, w in ((0.3, 0.19, 0.03), (1.25, 0.12, 0.022), (2.2, 0.17, 0.028), (3.3, 0.2, 0.03), (4.4, 0.13, 0.024), (5.3, 0.18, 0.028)):
            p, b = polar(0.285, a), a + 0.12
            m = p + polar(l * 0.5, b)
            out.append((streak([p, m, m + polar(l * 0.5, b - 0.45)], [w, w * 0.7, w * 0.2]), 0.7))
        return out
    if key == 'WEARFLAKE':
        out = [P(shard(31, 30, 0.46, 0.36, (0, 0), 0.15), 0.5, 0.007), P(shard(35, 12, 0.11, 0.08, (0.19, -0.09), 0.3, 1.0), 1.0, 0.006)]
        for sd, n, x, y, c, a in ((33, 11, 0.15, 0.1, (-0.1, 0.05), 0.4), (37, 8, 0.055, 0.04, (0.18, 0.12), 0.3), (39, 8, 0.05, 0.035, (-0.02, -0.17), 0.9)):
            out.append(solid(P(shard(sd, n, x, y, c, 0.28, a), 1, 0.006), -0.8, 0.0))
        return out
    if key == 'WEARSCRAPE':
        rnd, out = random.Random(12), [P(shard(41, 22, 0.31, 0.115, (0, 0), 0.2, 0.12), 0.3, 0.008)]
        for j in range(8):
            y = -0.2 + 0.057 * j
            f = 1 - abs(j - 3.5) / 6
            x0, x1 = -0.46 * f * (0.65 + 0.35 * rnd.random()), 0.47 * f * (0.6 + 0.4 * rnd.random())
            w = 0.016 + 0.014 * rnd.random()
            line = [(x0 + (x1 - x0) * k / 8, y + 0.12 * (x0 + (x1 - x0) * k / 8) + 0.006 * math.sin(k * 1.3 + j)) for k in range(9)]
            out.append((streak(line, [w * q for q in (0.25, 0.6, 0.95, 1.0, 0.8, 0.95, 0.7, 0.4, 0.12)]), 0.9))
        return out
    raise KeyError(key)
