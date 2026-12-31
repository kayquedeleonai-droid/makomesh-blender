# Mako Mesh — Mesh and curve generators for the procedural parts
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako geometry generators.

Every mesh generator returns (verts, faces, sharp_edges), where sharp_edges
is a set of vertex index pairs that should get hard shading
(e.g. the rim between the side and the cap of a cylinder).
Curve generators return (points_2d, closed).
"""

from math import ceil, cos, sin, tan, pi, atan2, sqrt, acos


# ---------------------------------------------------------------------------
# Meshes
# ---------------------------------------------------------------------------

def box(sx, sy, sz, nx, ny, nz, base_origin):
    """Box with independent segments in X, Y and Z."""
    nx, ny, nz = max(1, nx), max(1, ny), max(1, nz)
    z0 = 0.0 if base_origin else -sz / 2
    index = {}
    verts = []

    def v(i, j, k):
        key = (i, j, k)
        if key not in index:
            index[key] = len(verts)
            verts.append((-sx / 2 + sx * i / nx,
                          -sy / 2 + sy * j / ny,
                          z0 + sz * k / nz))
        return index[key]

    faces = []
    for i in range(nx):
        for j in range(ny):
            faces.append((v(i, j, 0), v(i, j + 1, 0), v(i + 1, j + 1, 0), v(i + 1, j, 0)))
            faces.append((v(i, j, nz), v(i + 1, j, nz), v(i + 1, j + 1, nz), v(i, j + 1, nz)))
    for i in range(nx):
        for k in range(nz):
            faces.append((v(i, 0, k), v(i + 1, 0, k), v(i + 1, 0, k + 1), v(i, 0, k + 1)))
            faces.append((v(i, ny, k), v(i, ny, k + 1), v(i + 1, ny, k + 1), v(i + 1, ny, k)))
    for j in range(ny):
        for k in range(nz):
            faces.append((v(0, j, k), v(0, j, k + 1), v(0, j + 1, k + 1), v(0, j + 1, k)))
            faces.append((v(nx, j, k), v(nx, j + 1, k), v(nx, j + 1, k + 1), v(nx, j, k + 1)))
    return verts, faces, set()


def plane(sx, sy, nx, ny):
    nx, ny = max(1, nx), max(1, ny)
    verts = [(-sx / 2 + sx * i / nx, -sy / 2 + sy * j / ny, 0.0)
             for j in range(ny + 1) for i in range(nx + 1)]
    w = nx + 1
    faces = [(j * w + i, j * w + i + 1, (j + 1) * w + i + 1, (j + 1) * w + i)
             for j in range(ny) for i in range(nx)]
    return verts, faces, set()


def cylinder(r_bottom, r_top, height, segments, seg_height, cap_fill, base_origin):
    """Cylinder / cone. A top radius of 0 makes a pointed cone."""
    segments = max(3, segments)
    seg_height = max(1, seg_height)
    z0 = 0.0 if base_origin else -height / 2
    eps = 1e-6
    verts, faces, rings = [], [], []

    for k in range(seg_height + 1):
        t = k / seg_height
        r = r_bottom + (r_top - r_bottom) * t
        z = z0 + height * t
        if r < eps and k in (0, seg_height):
            rings.append([len(verts)] * segments)  # single tip
            verts.append((0.0, 0.0, z))
        else:
            ring = []
            for s in range(segments):
                a = 2 * pi * s / segments
                ring.append(len(verts))
                verts.append((r * cos(a), r * sin(a), z))
            rings.append(ring)

    for k in range(seg_height):
        a, b = rings[k], rings[k + 1]
        for s in range(segments):
            s2 = (s + 1) % segments
            quad = [a[s], a[s2], b[s2], b[s]]
            uniq = []
            for q in quad:
                if q not in uniq:
                    uniq.append(q)
            if len(uniq) >= 3:
                faces.append(tuple(uniq))

    sharp = set()

    def cap(ring, top):
        if len(set(ring)) == 1 or cap_fill == 'NONE':
            return
        for s in range(segments):
            sharp.add(tuple(sorted((ring[s], ring[(s + 1) % segments]))))
        if cap_fill == 'NGON':
            faces.append(tuple(ring) if top else tuple(reversed(ring)))
        else:  # TRIFAN
            c = len(verts)
            verts.append((0.0, 0.0, verts[ring[0]][2]))
            for s in range(segments):
                s2 = (s + 1) % segments
                faces.append((ring[s], ring[s2], c) if top else (ring[s2], ring[s], c))

    cap(rings[0], False)
    cap(rings[-1], True)
    return verts, faces, sharp


def uv_sphere(radius, u_seg, v_seg, base_origin):
    u_seg, v_seg = max(3, u_seg), max(2, v_seg)
    zoff = radius if base_origin else 0.0
    verts = [(0.0, 0.0, -radius + zoff)]
    for j in range(1, v_seg):
        phi = -pi / 2 + pi * j / v_seg
        for i in range(u_seg):
            th = 2 * pi * i / u_seg
            verts.append((radius * cos(phi) * cos(th), radius * cos(phi) * sin(th), radius * sin(phi) + zoff))
    top = len(verts)
    verts.append((0.0, 0.0, radius + zoff))

    def idx(j, i):  # j = 1..v_seg-1
        return 1 + (j - 1) * u_seg + (i % u_seg)

    faces = []
    for i in range(u_seg):
        faces.append((0, idx(1, i + 1), idx(1, i)))
        faces.append((top, idx(v_seg - 1, i), idx(v_seg - 1, i + 1)))
    for j in range(1, v_seg - 1):
        for i in range(u_seg):
            faces.append((idx(j, i), idx(j, i + 1), idx(j + 1, i + 1), idx(j + 1, i)))
    return verts, faces, set()


def torus(major_r, minor_r, major_seg, minor_seg, base_origin):
    major_seg, minor_seg = max(3, major_seg), max(3, minor_seg)
    zoff = minor_r if base_origin else 0.0
    verts = []
    for i in range(major_seg):
        a = 2 * pi * i / major_seg
        for j in range(minor_seg):
            b = 2 * pi * j / minor_seg
            r = major_r + minor_r * cos(b)
            verts.append((r * cos(a), r * sin(a), minor_r * sin(b) + zoff))
    faces = []
    for i in range(major_seg):
        i2 = (i + 1) % major_seg
        for j in range(minor_seg):
            j2 = (j + 1) % minor_seg
            faces.append((i * minor_seg + j, i2 * minor_seg + j, i2 * minor_seg + j2, i * minor_seg + j2))
    return verts, faces, set()


def _norm(v):
    l = sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2) or 1.0
    return (v[0] / l, v[1] / l, v[2] / l)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def spring(coil_r, wire_r, turns, height, seg_turn, wire_seg, caps, base_origin):
    """Spring: a circle swept along a helix."""
    wire_seg = max(3, wire_seg)
    turns = max(0.05, turns)
    n = max(2, int(round(turns * max(3, seg_turn))) + 1)
    total = 2 * pi * turns
    z0 = wire_r if base_origin else -height / 2
    rise = height / total if total else 0.0
    verts, faces, rings = [], [], []

    for i in range(n):
        t = total * i / (n - 1)
        p = (coil_r * cos(t), coil_r * sin(t), z0 + height * i / (n - 1))
        tang = _norm((-coil_r * sin(t), coil_r * cos(t), rise))
        radial = (cos(t), sin(t), 0.0)
        b = _norm(_cross(tang, radial))
        nrm = _norm(_cross(b, tang))
        ring = []
        for j in range(wire_seg):
            a = 2 * pi * j / wire_seg
            ring.append(len(verts))
            verts.append((p[0] + wire_r * (cos(a) * nrm[0] + sin(a) * b[0]),
                          p[1] + wire_r * (cos(a) * nrm[1] + sin(a) * b[1]),
                          p[2] + wire_r * (cos(a) * nrm[2] + sin(a) * b[2])))
        rings.append(ring)

    for i in range(n - 1):
        a, c = rings[i], rings[i + 1]
        for j in range(wire_seg):
            j2 = (j + 1) % wire_seg
            faces.append((a[j], a[j2], c[j2], c[j]))

    sharp = set()
    if caps:
        for ring, rev in ((rings[0], True), (rings[-1], False)):
            for j in range(wire_seg):
                sharp.add(tuple(sorted((ring[j], ring[(j + 1) % wire_seg]))))
            faces.append(tuple(reversed(ring)) if rev else tuple(ring))
    return verts, faces, sharp


# ---------------------------------------------------------------------------
# Curves (2D points on the XY plane)
# ---------------------------------------------------------------------------

def _round_corners(pts, radius, segs, closed):
    """Round every corner of a polyline with an arc of `segs` segments."""
    if radius <= 0 or segs <= 0 or len(pts) < 3:
        return [[p] for p in pts]
    out = []
    n = len(pts)
    for i, p in enumerate(pts):
        if not closed and (i == 0 or i == n - 1):
            out.append([p])
            continue
        a, c = pts[i - 1], pts[(i + 1) % n]
        u = (a[0] - p[0], a[1] - p[1])
        w = (c[0] - p[0], c[1] - p[1])
        lu, lw = sqrt(u[0] ** 2 + u[1] ** 2), sqrt(w[0] ** 2 + w[1] ** 2)
        if lu < 1e-9 or lw < 1e-9:
            out.append([p])
            continue
        u, w = (u[0] / lu, u[1] / lu), (w[0] / lw, w[1] / lw)
        dot = max(-1.0, min(1.0, u[0] * w[0] + u[1] * w[1]))
        theta = acos(dot)
        if theta < 1e-4 or theta > pi - 1e-4:
            out.append([p])
            continue
        half = theta / 2
        d = min(radius / tan(half), lu / 2, lw / 2)
        r = d * tan(half)
        t1 = (p[0] + u[0] * d, p[1] + u[1] * d)
        t2 = (p[0] + w[0] * d, p[1] + w[1] * d)
        bis = (u[0] + w[0], u[1] + w[1])
        lb = sqrt(bis[0] ** 2 + bis[1] ** 2)
        dist = r / sin(half)
        cen = (p[0] + bis[0] / lb * dist, p[1] + bis[1] / lb * dist)
        a1 = atan2(t1[1] - cen[1], t1[0] - cen[0])
        a2 = atan2(t2[1] - cen[1], t2[0] - cen[0])
        delta = a2 - a1
        while delta > pi:
            delta -= 2 * pi
        while delta < -pi:
            delta += 2 * pi
        out.append([(cen[0] + r * cos(a1 + delta * k / segs), cen[1] + r * sin(a1 + delta * k / segs))
                    for k in range(segs + 1)])
    return out


def _assemble(groups, side_div, closed):
    """Join the corners and add extra divisions on the straight runs."""
    pts = []
    n = len(groups)
    for i, g in enumerate(groups):
        pts.extend(g)
        if not closed and i == n - 1:
            break
        nxt = groups[(i + 1) % n][0]
        last = g[-1]
        for k in range(1, side_div + 1):
            t = k / (side_div + 1)
            pts.append((last[0] + (nxt[0] - last[0]) * t, last[1] + (nxt[1] - last[1]) * t))
    return pts


def rectangle(w, h, radius, corner_segs, side_div, blend='G1', which=(True, True, True, True)):
    """Rectangle outline, counter-clockwise from the bottom left. Each corner can be rounded or sharp;
    G1 rounds with a circular arc, G2 with a superellipse quarter whose curvature fades to zero where it
    meets the sides (no visible seam)."""
    r = max(0.0, min(radius, w / 2 - 1e-6, h / 2 - 1e-6))
    corners = [(-1, -1), (1, -1), (1, 1), (-1, 1)]           # signs of BL, BR, TR, TL
    groups = []
    for i, (sx, sy) in enumerate(corners):
        px, py = sx * w / 2, sy * h / 2
        if r <= 1e-9 or not which[i]:
            groups.append([(px, py)])
            continue
        rc = r
        if blend == 'G2':     # a smooth corner starts further along the sides to look as round as a G1 one
            rc = max(0.0, min(r * 1.6, w / 2 - 1e-6, h / 2 - 1e-6))
        cx, cy = px - sx * rc, py - sy * rc                  # centre of the corner
        segs = max(1, corner_segs) * (2 if blend == 'G2' else 1)
        # going counter-clockwise: from the point on the side before the corner to the point after it
        a0 = {0: pi, 1: 1.5 * pi, 2: 0.0, 3: 0.5 * pi}[i]
        pts = []
        for k in range(segs + 1):
            t = a0 + 0.5 * pi * k / segs
            c, s_ = cos(t), sin(t)
            if blend == 'G2':                                 # superellipse, exponent 4
                e = 0.5
                c = (abs(c) ** e) * (1 if c >= 0 else -1)
                s_ = (abs(s_) ** e) * (1 if s_ >= 0 else -1)
            pts.append((cx + rc * c, cy + rc * s_))
        groups.append(pts)
    return _assemble(groups, side_div, True), True


def polygon(sides, radius, corner_r, corner_segs, side_div):
    sides = max(3, sides)
    base = [(radius * cos(pi / 2 + 2 * pi * i / sides), radius * sin(pi / 2 + 2 * pi * i / sides))
            for i in range(sides)]
    return _assemble(_round_corners(base, corner_r, corner_segs, True), side_div, True), True


def circle(radius, segments):
    segments = max(3, segments)
    return [(radius * cos(2 * pi * i / segments), radius * sin(2 * pi * i / segments))
            for i in range(segments)], True


def line(length, side_div):
    pts = [(-length / 2, 0.0), (length / 2, 0.0)]
    return _assemble([[pts[0]], [pts[1]]], side_div, False), False


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

class _Builder:
    """Joins several pieces (islands) into one mesh."""

    def __init__(self):
        self.verts, self.faces, self.sharp = [], [], set()

    def add(self, data):
        v, f, s = data
        off = len(self.verts)
        self.verts.extend(v)
        self.faces.extend(tuple(i + off for i in face) for face in f)
        self.sharp.update((a + off, b + off) for a, b in s)
        return self

    def result(self):
        return self.verts, self.faces, self.sharp


def prism(outline, z0, z1, caps=True, sharp_sides=False):
    """Extrude a closed 2D outline (counter-clockwise) from z0 to z1."""
    n = len(outline)
    verts = [(x, y, z0) for x, y in outline] + [(x, y, z1) for x, y in outline]
    faces = [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    sharp = set()
    if sharp_sides:
        for i in range(n):
            sharp.add((i, n + i))
    if caps:
        faces.append(tuple(reversed(range(n))))
        faces.append(tuple(range(n, 2 * n)))
        for i in range(n):
            sharp.add((i, (i + 1) % n))
            sharp.add((n + i, n + (i + 1) % n))
    return verts, faces, sharp


def box_at(cx, cy, cz, sx, sy, sz):
    out = [(cx - sx / 2, cy - sy / 2), (cx + sx / 2, cy - sy / 2),
           (cx + sx / 2, cy + sy / 2), (cx - sx / 2, cy + sy / 2)]
    return prism(out, cz - sz / 2, cz + sz / 2, sharp_sides=True)


def revolve(profile, segments, sharp_rows=()):
    """Revolve a profile [(radius, z), ...] around the Z axis.
    Points with radius 0 become a pole (a single vertex)."""
    segments = max(3, segments)
    verts, rows = [], []
    for r, z in profile:
        if r < 1e-7:
            rows.append([len(verts)] * segments)
            verts.append((0.0, 0.0, z))
        else:
            row = []
            for s in range(segments):
                a = 2 * pi * s / segments
                row.append(len(verts))
                verts.append((r * cos(a), r * sin(a), z))
            rows.append(row)
    faces = []
    for k in range(len(rows) - 1):
        a, b = rows[k], rows[k + 1]
        for s in range(segments):
            s2 = (s + 1) % segments
            quad = []
            for q in (a[s], a[s2], b[s2], b[s]):
                if q not in quad:
                    quad.append(q)
            if len(quad) >= 3:
                faces.append(tuple(quad))
    sharp = set()
    for k in sharp_rows:
        row = rows[k]
        if len(set(row)) > 1:
            for s in range(segments):
                sharp.add((row[s], row[(s + 1) % segments]))
    return verts, faces, sharp


def _hex_points(r, per_side):
    pts = []
    corners = [(r * cos(pi / 6 + pi / 3 * i), r * sin(pi / 6 + pi / 3 * i)) for i in range(6)]
    for i in range(6):
        a, b = corners[i], corners[(i + 1) % 6]
        for k in range(per_side):
            t = k / per_side
            pts.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
    return pts


# ---------------------------------------------------------------------------
# Hard-surface details (the base sits at z = 0 and the part grows towards +Z)
# ---------------------------------------------------------------------------

def slot(length, width, height, segs, base_origin):
    """Slot / capsule: a rectangle with round ends, extruded."""
    segs = max(1, segs)
    r = width / 2
    half = max(0.0, length / 2 - r)
    out = []
    for k in range(segs + 1):
        a = -pi / 2 + pi * k / segs
        out.append((half + r * cos(a), r * sin(a)))
    for k in range(segs + 1):
        a = pi / 2 + pi * k / segs
        out.append((-half + r * cos(a), r * sin(a)))
    if half < 1e-7:  # a circle: drop the repeated points
        out = out[:-1]
        out = out[:segs] + out[segs + 1:]
    z0 = 0.0 if base_origin else -height / 2
    return prism(out, z0, z0 + height)


def bolt(head_r, head_h, head_type, shaft_len, shaft_r, segs):
    """Bolt: head (hex or round) resting on z=0, shaft going down."""
    b = _Builder()
    if head_type == 'HEX':
        b.add(prism(_hex_points(head_r, 1), 0.0, head_h, sharp_sides=True))
        if shaft_len > 0:
            b.add(revolve([(0, -shaft_len), (shaft_r, -shaft_len), (shaft_r, 0.001), (0, 0.001)], segs, (1, 2)))
    else:
        prof = []
        if shaft_len > 0:
            prof += [(0, -shaft_len), (shaft_r, -shaft_len), (shaft_r, 0.0)]
        else:
            prof += [(0, 0.0)]
        prof += [(head_r, 0.0), (head_r, head_h * 0.25)]
        steps = 6
        for k in range(1, steps + 1):
            a = pi / 2 * k / steps
            prof.append((head_r * cos(a), head_h * 0.25 + head_h * 0.75 * sin(a)))
        prof[-1] = (0, head_h)
        sharp_rows = (1, 2, 3) if shaft_len > 0 else (1,)
        b.add(revolve(prof, segs, sharp_rows))
    return b.result()


def nut(outer_r, inner_r, height, per_side):
    """Hex nut with a round hole."""
    per_side = max(1, per_side)
    outer = _hex_points(outer_r, per_side)
    n = len(outer)
    inner_r = min(inner_r, outer_r * 0.85)
    inner = [(inner_r * cos(pi / 6 + 2 * pi * i / n), inner_r * sin(pi / 6 + 2 * pi * i / n)) for i in range(n)]
    verts = ([(x, y, 0.0) for x, y in outer] + [(x, y, height) for x, y in outer] +
             [(x, y, 0.0) for x, y in inner] + [(x, y, height) for x, y in inner])
    ob, ot, ib, it = 0, n, 2 * n, 3 * n
    faces, sharp = [], set()
    for i in range(n):
        j = (i + 1) % n
        faces.append((ob + i, ob + j, ot + j, ot + i))      # outer wall
        faces.append((ib + j, ib + i, it + i, it + j))      # hole wall
        faces.append((ot + i, ot + j, it + j, it + i))      # top
        faces.append((ob + j, ob + i, ib + i, ib + j))      # base
        for a, c in ((ob + i, ob + j), (ot + i, ot + j), (ib + i, ib + j), (it + i, it + j)):
            sharp.add((a, c))
        if i % per_side == 0:  # hexagon corners
            sharp.add((ob + i, ot + i))
    return verts, faces, sharp


def rivet(radius, height, segs, rings):
    """Rivet: a flattened dome resting on z=0. A tall dome gets more rings (the same spacing as a flat one), so
    raising the height never makes it look low-poly."""
    rings = max(2, rings)
    if height > radius > 0:
        rings = min(max(rings, int(ceil(rings * height / radius))), 256)
    prof = [(0, 0.0), (radius, 0.0)]
    for k in range(1, rings + 1):
        a = pi / 2 * k / rings
        prof.append((radius * cos(a), height * sin(a)))
    prof[-1] = (0, height)
    return revolve(prof, segs, (1,))


def _weld(data, eps=1e-5):
    """Merge coincident vertices (merge-by-distance) of a (verts, faces, sharp) tuple, remapping faces and
    the sharp-edge pairs. Used where a part is assembled from several boxes whose touching corners land on the
    same point: the result looks identical but carries no weldable doubles."""
    verts, faces, sharp = data[:3]
    q = 1.0 / eps
    seen, remap, out_verts = {}, [None] * len(verts), []
    for i, v in enumerate(verts):
        key = (round(v[0] * q), round(v[1] * q), round(v[2] * q))
        j = seen.get(key)
        if j is None:
            j = seen[key] = len(out_verts)
            out_verts.append(v)
        remap[i] = j
    out_faces = []
    for f in faces:
        nf = tuple(remap[i] for i in f)
        dedup = []
        for i in nf:
            if not dedup or dedup[-1] != i:
                dedup.append(i)
        if len(dedup) > 1 and dedup[0] == dedup[-1]:
            dedup.pop()
        if len(dedup) >= 3:
            out_faces.append(tuple(dedup))
    out_sharp = {(remap[a], remap[b]) for a, b in sharp if remap[a] != remap[b]}
    return (out_verts, out_faces, out_sharp) + tuple(data[3:])


def vent(width, depth, height, bars, frame):
    """Vent grille: frame + slats."""
    bars = max(1, bars)
    frame = min(frame, width / 4, depth / 4)
    b = _Builder()
    hz = height / 2
    b.add(box_at(0, -depth / 2 + frame / 2, hz, width, frame, height))
    b.add(box_at(0, depth / 2 - frame / 2, hz, width, frame, height))
    b.add(box_at(-width / 2 + frame / 2, 0, hz, frame, depth - 2 * frame, height))
    b.add(box_at(width / 2 - frame / 2, 0, hz, frame, depth - 2 * frame, height))
    inner_w = width - 2 * frame
    gap = inner_w / (bars + 1)
    bar_w = min(frame, gap * 0.5)
    for i in range(bars):
        x = -inner_w / 2 + gap * (i + 1)
        b.add(box_at(x, 0, height * 0.4, bar_w, depth - 2 * frame, height * 0.8))
    # The four frame rails share corner vertices where they meet; weld them so the part comes out clean
    # (no weldable doubles) like the other primitives, without changing its shape.
    return _weld(b.result())


def monkey(size, base_origin):
    """Blender's Suzanne, scaled so she is `size` wide."""
    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_monkey(bm)
    xs = [v.co.x for v in bm.verts]
    k = size / max(max(xs) - min(xs), 1e-6)
    verts = [(v.co.x * k, v.co.y * k, v.co.z * k) for v in bm.verts]
    faces = [tuple(v.index for v in f.verts) for f in bm.faces]
    bm.free()
    if base_origin:
        zmin = min(v[2] for v in verts)
        verts = [(v[0], v[1], v[2] - zmin) for v in verts]
    return verts, faces, []
