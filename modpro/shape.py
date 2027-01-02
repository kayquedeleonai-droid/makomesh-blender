# Mako Mesh — Draw Shape: a polygon, rectangle or circle drawn on a surface becomes a part or a cut
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Draw Shape: draw a polygon, rectangle or circle right on a surface (or the ground) and get a solid part or a cut.

The shape stays procedural: depth, direction, rounded corners, sides and size can be changed afterwards — in
Adjust Last Operation (F9) right after drawing, and later in the part's balloon / History (the shape is the base of
the part's History, so its steps are rebuilt on top). Edit Shape moves, adds and removes the outline's points.
Freehand: Shift held when the stroke starts adds it to the Freehand part under it, Ctrl subtracts it (a 2D boolean
of the outlines, one History step each). The drawing plane is the surface you click first (its normal is Z)."""

import json
from math import atan2, ceil, cos, pi, radians, sin, tan

import blf
import bmesh
import bpy
import gpu
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, PointerProperty, StringProperty)
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

SHAPE_KEY = "modpro_shape_target"


# ---------------------------------------------------------------------------
# 2D geometry
# ---------------------------------------------------------------------------

def area2(pts):
    return 0.5 * sum(pts[i].x * pts[(i + 1) % len(pts)].y - pts[(i + 1) % len(pts)].x * pts[i].y
                     for i in range(len(pts)))


def clean2(pts, eps=1e-6):
    out = []
    for p in pts:
        if not out or (p - out[-1]).length > eps:
            out.append(p)
    while len(out) > 1 and (out[0] - out[-1]).length <= eps:
        out.pop()
    # drop collinear points
    i = 0
    while len(out) > 3 and i < len(out):
        a, b, c = out[i - 1], out[i], out[(i + 1) % len(out)]
        if abs((b - a).to_3d().cross((c - b).to_3d()).z) < eps * max((c - a).length, eps):
            out.pop(i)
        else:
            i += 1
    return out


def rounded(pts, radius, segments, radii=None, g2=False):
    """Round the corners of a closed 2D polygon. radius: for every corner; radii: per corner (the larger wins).
    The radius shrinks where an edge is too short. g2: continuous (Apple-style) corners: a superellipse that
    eases out of the straight edges (curvature 0 at the joints) instead of a circular arc."""
    n = len(pts)
    if n < 3 or segments < 1 or (radius <= 0 and not any(r > 0 for r in (radii or ()))):
        return list(pts)
    if g2:
        from .corners import corner_point, G2_EXPONENT
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        rad = max(radius, radii[i] if radii and i < len(radii) else 0.0)
        a, b = (p0 - p1), (p2 - p1)
        la, lb = a.length, b.length
        if rad <= 0 or la < 1e-9 or lb < 1e-9:
            out.append(p1)
            continue
        a.normalize()
        b.normalize()
        ang = a.angle(b)
        if ang < 1e-3 or abs(ang - pi) < 1e-3:
            out.append(p1)
            continue
        t = rad / tan(ang / 2)
        if g2:
            # same visual size as the circle, but the curve starts further out and eases in
            t = min(t * 1.35, la * 0.5, lb * 0.5)
            va, vb = a * t, b * t
            for k in range(segments + 1):
                x, y = corner_point(k / segments, G2_EXPONENT)
                out.append(p1 + vb * (1 - x) + va * (1 - y))
            continue
        t = min(t, la * 0.5, lb * 0.5)
        r = t * tan(ang / 2)
        s0, s1 = p1 + a * t, p1 + b * t
        bis = (a + b).normalized()
        c = p1 + bis * (r / sin(ang / 2))
        a0 = atan2(s0.y - c.y, s0.x - c.x)
        a1 = atan2(s1.y - c.y, s1.x - c.x)
        d = a1 - a0
        while d > pi:
            d -= 2 * pi
        while d < -pi:
            d += 2 * pi
        for k in range(segments + 1):
            ak = a0 + d * k / segments
            out.append(Vector((c.x + cos(ak) * r, c.y + sin(ak) * r)))
    return clean2(out, 1e-7)


def outline(sh):
    """2D outline (counter-clockwise) for the shape's settings."""
    if sh.kind == 'RECT':
        w, h = sh.width / 2, sh.height / 2
        pts = [Vector((-w, -h)), Vector((w, -h)), Vector((w, h)), Vector((-w, h))]
    elif sh.kind == 'CIRCLE':
        pts = [Vector((cos(2 * pi * k / sh.sides) * sh.radius, sin(2 * pi * k / sh.sides) * sh.radius))
               for k in range(sh.sides)]
        return pts
    else:
        raw = [(Vector(p.co), getattr(p, "radius", 0.0)) for p in sh.points]
        keep = []
        for co, r in raw:                       # drop repeated points, keep each corner's radius
            if keep and (co - keep[-1][0]).length < 1e-6:
                keep[-1] = (keep[-1][0], max(keep[-1][1], r))
            else:
                keep.append((co, r))
        if len(keep) > 1 and (keep[0][0] - keep[-1][0]).length < 1e-6:
            keep.pop()
        pts = [c for c, _r in keep]
        radii = [r for _c, r in keep]
        if len(pts) < 3:
            return pts
        if area2(pts) < 0:
            pts.reverse()
            radii.reverse()
        return rounded(pts, sh.corner, sh.corner_segments, radii, getattr(sh, "corner_g2", False))
    if area2(pts) < 0:
        pts.reverse()
    return rounded(pts, sh.corner, sh.corner_segments, None, getattr(sh, "corner_g2", False))


OPEN_KINDS = {'ARC', 'LINE', 'HELIX'}
SHAPE_KINDS = [
    ('POLY', "Polygon", "Click points"), ('RECT', "Rectangle", "Two corners"), ('CIRCLE', "Circle", "Center, edge"),
    ('NGON', "NGon", "Center, corner (6 sides)"), ('ELLIPSE', "Ellipse", "Two corners"),
    ('STAR', "Star", "Center, tip"), ('DONUT', "Donut", "Center, edge (ring with a hole)"),
    ('EGG', "Egg", "Center, edge"), ('ARC', "Arc", "Center, start, end (open)"),
    ('LINE', "Line", "Click points (open)"), ('HELIX', "Helix", "Center, edge (a spiral up)"),
    ('FREEHAND', "Freehand", "Press and drag"), ('TEXT', "Text", "Click where it goes"),
]


def _ring(n, rx, ry, a0=0.0, a1=2 * pi, closed=True):
    count = n if closed else n + 1
    step = (a1 - a0) / n
    return [Vector((cos(a0 + step * k) * rx, sin(a0 + step * k) * ry)) for k in range(count)]


def _side_cuts(loop, n, closed, skip_short=0.0):
    """n extra points along each straight side (sides shorter than skip_short are rounded-corner steps: kept)."""
    if n <= 0 or len(loop) < 2:
        return loop
    out = []
    m = len(loop) if closed else len(loop) - 1
    for i in range(m):
        a, b = loop[i], loop[(i + 1) % len(loop)]
        out.append(a)
        if (b - a).length > skip_short:
            for k in range(1, n + 1):
                out.append(a.lerp(b, k / (n + 1)))
    if not closed:
        out.append(loop[-1])
    return out


def resample_loop(pts, n):
    """n points evenly spaced along the closed loop (0 or < 3: as it is)."""
    if n < 3 or len(pts) < 3:
        return list(pts)
    segs = [(pts[i], pts[(i + 1) % len(pts)]) for i in range(len(pts))]
    lens = [(b - a).length for a, b in segs]
    total = sum(lens)
    if total <= 1e-12:
        return list(pts)
    out, i, acc = [], 0, 0.0
    for k in range(n):
        d = total * k / n
        while i < len(segs) - 1 and acc + lens[i] < d:
            acc += lens[i]
            i += 1
        a, b = segs[i]
        t = (d - acc) / lens[i] if lens[i] > 1e-12 else 0.0
        out.append(a.lerp(b, min(max(t, 0.0), 1.0)))
    return out


def _cuts(sh, loop, closed=True):
    n = getattr(sh, "edge_cuts", 0)
    if n <= 0:
        return loop
    r = max([sh.corner] + [getattr(p, "radius", 0.0) for p in getattr(sh, "points", [])] + [0.0])
    short = r * pi / max(sh.corner_segments, 1) * 1.01 if r > 0 else 0.0
    return _side_cuts(loop, n, closed, short)


def freehand_loops(sh):
    """The Freehand outline: resampled when Points is set, a self-crossing stroke resolved into simple loops."""
    pts = clean2([Vector(p.co) for p in sh.points])
    if len(pts) < 3:
        return [pts]
    pts = resample_loop(pts, getattr(sh, "resample", 0))
    from . import shapebool as SB
    loops = SB.resolve(pts)
    return loops or [pts if area2(pts) >= 0 else pts[::-1]]


def outline_loops(sh):
    """-> (loops, closed). loops: 2D lists (outer first, counter-clockwise; holes clockwise).
    The helix comes back as one 3D list (x, y, z)."""
    k = sh.kind
    if k in {'POLY', 'RECT'}:
        return [_cuts(sh, outline(sh))], True
    if k == 'CIRCLE':
        return [outline(sh)], True
    if k == 'NGON':
        pts = _ring(max(sh.sides, 3), sh.radius, sh.radius)
        return [_cuts(sh, rounded(pts, sh.corner, sh.corner_segments, None, getattr(sh, "corner_g2", False)))], True
    if k == 'ELLIPSE':
        return [_ring(max(sh.sides, 8), sh.width / 2, sh.height / 2)], True
    if k == 'STAR':
        n = max(sh.sides, 3)
        r1, r2 = sh.radius, sh.radius * sh.inner
        pts = [Vector((cos(pi / 2 + pi * i / n) * (r1 if i % 2 == 0 else r2),
                       sin(pi / 2 + pi * i / n) * (r1 if i % 2 == 0 else r2))) for i in range(2 * n)]
        return [_cuts(sh, rounded(pts, sh.corner, sh.corner_segments, None, getattr(sh, "corner_g2", False)))], True
    if k == 'DONUT':
        n = max(sh.sides, 8)
        outer = _ring(n, sh.radius, sh.radius)
        inner = _ring(n, sh.radius * sh.inner, sh.radius * sh.inner)[::-1]
        return [outer, inner], True
    if k == 'EGG':
        n = max(sh.sides, 8)
        pts = []
        for i in range(n):
            a = 2 * pi * i / n
            y = sin(a) * sh.radius * 1.25
            x = cos(a) * sh.radius * (1.0 + sh.inner * 0.35 * sin(a) * -1)
            pts.append(Vector((x, y)))
        return [pts], True
    if k == 'ARC':
        if getattr(sh, "closed", False):            # closed: the full circle
            return [_ring(max(sh.sides, 4), sh.radius, sh.radius, sh.angle_from, sh.angle_from + 2 * pi)], True
        return [_ring(max(sh.sides, 4), sh.radius, sh.radius, sh.angle_from, sh.angle_to, closed=False)], False
    if k == 'LINE':
        closed = bool(getattr(sh, "closed", False)) and len(sh.points) >= 3
        return [_cuts(sh, [Vector(p.co) for p in sh.points], closed)], closed
    if k == 'HELIX':
        n = max(sh.sides, 6)
        steps = max(int(n * sh.turns), 2)
        pts = [Vector((cos(2 * pi * i / n) * sh.radius, sin(2 * pi * i / n) * sh.radius,
                       sh.helix_height * i / steps)) for i in range(steps + 1)]
        return [pts], False
    if k == 'FREEHAND':
        return freehand_loops(sh), True
    return [[]], True


def mesh_loops(sh):
    """The closed outline loops a solid is extruded from ([] if the shape is open or too small)."""
    loops, closed = outline_loops(sh)
    if not closed:
        return []
    return [lp for lp in loops if len(lp) >= 3]


def build(bm, sh, loops=None):
    if loops is None:
        loops = mesh_loops(sh)
        if not loops:
            return False
        if sh.kind == 'DONUT' and len(loops) == 2 and getattr(sh, "height_cuts", 0) == 0 and \
                getattr(sh, "caps", 'BOTH') == 'BOTH':
            return _finish_build(bm, sh) if _build_ring(bm, sh, loops[0], loops[1]) else False
    return build_loops(bm, sh, loops)


def build_loops(bm, sh, loops):
    """Extrude closed 2D loops (outer counter-clockwise, holes clockwise) into one clean solid: walls with
    Height Cuts rows, caps per Caps (an n-gon per outline; a cap with holes is filled and joined into quads)."""
    from . import shapebool as SB
    loops = [[Vector((p.x, p.y)) for p in lp] for lp in loops if len(lp) >= 3]
    if not loops:
        return False
    if len(loops) == 1 and SB.area(loops[0]) < 0:
        loops[0].reverse()
    z0, z1 = _z_range(sh)
    cuts = max(0, getattr(sh, "height_cuts", 0))
    zs = [z0 + (z1 - z0) * k / (cuts + 1) for k in range(cuts + 2)]
    caps = getattr(sh, "caps", 'BOTH')
    for outer, holes in SB.group(loops):
        rings = []
        for lp in [outer] + holes:
            rows = [[bm.verts.new((p.x, p.y, z)) for p in lp] for z in zs]
            n = len(lp)
            for r in range(len(zs) - 1):
                for i in range(n):
                    j = (i + 1) % n
                    bm.faces.new((rows[r][i], rows[r][j], rows[r + 1][j], rows[r + 1][i]))
            rings.append(rows)
        for level, up in ((-1, True), (0, False)):
            if caps == 'NONE' or (caps == 'TOP' and not up) or (caps == 'BOTTOM' and up):
                continue
            if not holes:
                ring = rings[0][level]
                bm.faces.new(ring if up else list(reversed(ring)))
                continue
            edges = []
            for rows in rings:
                ring = rows[level]
                for i in range(len(ring)):
                    e = bm.edges.get((ring[i], ring[(i + 1) % len(ring)]))
                    if e is not None:
                        edges.append(e)
            res = bmesh.ops.triangle_fill(bm, use_beauty=True, use_dissolve=False, edges=edges)
            tris = [f for f in res.get("geom", []) if isinstance(f, bmesh.types.BMFace)]
            if tris:
                j = bmesh.ops.join_triangles(bm, faces=tris, angle_face_threshold=radians(180),
                                             angle_shape_threshold=radians(180), cmp_seam=False, cmp_sharp=False,
                                             cmp_uvs=False, cmp_vcols=False, cmp_materials=False)
                faces = [f for f in j.get("faces", []) if f.is_valid] + [f for f in tris if f.is_valid]
                for f in set(faces):
                    f.normal_update()
                    if (f.normal.z < 0) == up:
                        f.normal_flip()
    return _finish_build(bm, sh)


def _finish_build(bm, sh):
    bm.normal_update()
    # sharp outline, smooth walls (a sharp rim stays crisp under Subdivision through its crease)
    sub = getattr(sh, "subdiv", 0) > 0
    cl = None
    if sub:
        cl = bm.edges.layers.float.get("crease_edge") or bm.edges.layers.float.new("crease_edge")
    for e in bm.edges:
        sharp = len(e.link_faces) != 2 or e.calc_face_angle(0) > radians(35)
        if sharp:
            e.smooth = False
            if cl is not None:
                e[cl] = 1.0
    round_walls = sh.corner > 0 or sh.kind in {'CIRCLE', 'ELLIPSE', 'EGG', 'DONUT', 'FREEHAND'} or sub or \
        any(getattr(p, "radius", 0.0) > 0 for p in getattr(sh, "points", []))
    for f in bm.faces:
        f.smooth = abs(f.normal.z) < 0.5 and round_walls
    return True


def _z_range(sh):
    d, o = sh.depth, sh.offset
    if sh.direction == 'UP':
        return -o, d
    if sh.direction == 'DOWN':
        return -d, o
    return -d / 2 - o, d / 2 + o


def _build_ring(bm, sh, outer, inner):
    """A flat ring with a hole, extruded (outer and inner have the same number of points)."""
    z0, z1 = _z_range(sh)
    n = min(len(outer), len(inner))
    inner = inner[::-1]                  # back to counter-clockwise, aligned with outer
    ob = [bm.verts.new((p.x, p.y, z0)) for p in outer[:n]]
    ot = [bm.verts.new((p.x, p.y, z1)) for p in outer[:n]]
    ib = [bm.verts.new((p.x, p.y, z0)) for p in inner[:n]]
    it = [bm.verts.new((p.x, p.y, z1)) for p in inner[:n]]
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((ot[i], ot[j], it[j], it[i]))      # top
        bm.faces.new((ob[j], ob[i], ib[i], ib[j]))      # bottom
        bm.faces.new((ob[i], ob[j], ot[j], ot[i]))      # outer wall
        bm.faces.new((ib[j], ib[i], it[i], it[j]))      # inner wall
    bm.normal_update()
    for e in bm.edges:
        if len(e.link_faces) == 2 and e.calc_face_angle(0) > radians(35):
            e.smooth = False
    for f in bm.faces:
        f.smooth = abs(f.normal.z) < 0.5
    return True


def build_curve(cu, sh):
    """Write the shape's outline into a curve (closed shapes cyclic; holes as extra splines)."""
    loops, closed = outline_loops(sh)
    cu.splines.clear()
    cu.dimensions = '3D'
    for loop in loops:
        if len(loop) < 2:
            continue
        sp = cu.splines.new('POLY')
        sp.points.add(len(loop) - 1)
        for p, v in zip(sp.points, loop):
            p.co = (v.x, v.y, v.z if len(v) > 2 else 0.0, 1.0)
        sp.use_cyclic_u = closed
    return True


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def _pt_upd(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object):
        rebuild(obj)


class ModProShapePoint(bpy.types.PropertyGroup):
    co: FloatVectorProperty(size=2)
    radius: FloatProperty(name="Corner", default=0.0, min=0.0, subtype='DISTANCE', precision=4, update=_pt_upd,
                          description="Round this corner (0 = sharp, unless Round Corners is set for all)")


def _upd(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object):
        rebuild(obj)


class ModProShape(bpy.types.PropertyGroup):
    is_shape: BoolProperty(default=False)
    kind: EnumProperty(name="Shape", default='POLY', update=_upd, items=SHAPE_KINDS)
    inner: FloatProperty(name="Inner", default=0.5, min=0.01, max=0.99, update=_upd,
                         description="Star: inner points / Donut: hole size / Egg: how pointed")
    angle_from: FloatProperty(name="From", default=0.0, subtype='ANGLE', update=_upd)
    angle_to: FloatProperty(name="To", default=pi, subtype='ANGLE', update=_upd)
    turns: FloatProperty(name="Turns", default=3.0, min=0.1, max=200.0, update=_upd)
    helix_height: FloatProperty(name="Height", default=1.0, subtype='DISTANCE', precision=4, update=_upd)
    text: StringProperty(name="Text", default="Text", update=_upd)
    points: CollectionProperty(type=ModProShapePoint)
    width: FloatProperty(name="Width", default=1.0, min=1e-5, subtype='DISTANCE', precision=4, update=_upd)
    height: FloatProperty(name="Length", default=1.0, min=1e-5, subtype='DISTANCE', precision=4, update=_upd)
    radius: FloatProperty(name="Radius", default=0.5, min=1e-5, subtype='DISTANCE', precision=4, update=_upd)
    sides: IntProperty(name="Sides", default=32, min=3, max=256, update=_upd)
    depth: FloatProperty(name="Depth", default=0.2, min=1e-5, subtype='DISTANCE', precision=4, update=_upd)
    direction: EnumProperty(name="Direction", default='UP', update=_upd, items=[
        ('UP', "Out", "Grow out of the surface"), ('DOWN', "In", "Go into the surface (cuts)"),
        ('BOTH', "Both", "Centered on the surface")])
    offset: FloatProperty(name="Overlap", default=0.0, min=0.0, subtype='DISTANCE', precision=4, update=_upd,
                          description="Extra length past the surface so a cut is clean")
    corner: FloatProperty(name="Round Corners", default=0.0, min=0.0, subtype='DISTANCE', precision=4,
                          update=_upd)
    corner_segments: IntProperty(name="Corner Steps", default=6, min=1, max=64, update=_upd)
    corner_g2: BoolProperty(name="Continuous Corners (G2)", default=True, update=_upd,
                            description="Curvature-continuous corners: the curve eases out of the straight edges so "
                                        "reflections flow over it. Off: plain circular arcs")
    # resolution and solid options (Adjust Last Operation, the balloon, the History base)
    edge_cuts: IntProperty(name="Side Points", default=0, min=0, max=64, soft_max=16, update=_upd,
                           description="Extra points along each straight side (0 = corners only)")
    resample: IntProperty(name="Points", default=0, min=0, max=2048, soft_max=256, update=_upd,
                          description="Freehand: the outline respaced to this many even points (0 = as drawn)")
    height_cuts: IntProperty(name="Height Cuts", default=0, min=0, max=64, soft_max=16, update=_upd,
                             description="Loops around the walls, along the height")
    subdiv: IntProperty(name="Subdivision", default=0, min=0, max=4, update=_upd,
                        description="Subdivision Surface level (0 = off). The sharp rim is creased so it stays crisp")
    caps: EnumProperty(name="Caps", default='BOTH', update=_upd, items=[
        ('BOTH', "Both", "Closed top and bottom"), ('TOP', "Top", "Only the top is closed"),
        ('BOTTOM', "Bottom", "Only the bottom is closed"), ('NONE', "None", "Open: walls only")])
    closed: BoolProperty(name="Closed", default=False, update=_upd,
                         description="Arc: the full circle · Line: join the last point to the first")
    sweep: FloatProperty(name="Sweep", subtype='ANGLE', min=radians(1), max=2 * pi,
                         get=lambda s: max(s.angle_to - s.angle_from, radians(1)),
                         set=lambda s, v: setattr(s, "angle_to", s.angle_from + v),
                         description="How much of the circle the arc covers")


SUBDIV_MOD = "MK Shape Subdiv"


def sync_subdiv(obj):
    """The Subdivision level as a Subdivision Surface modifier (first in the stack); 0 removes it."""
    sh = obj.modpro_shape
    lv = sh.subdiv if (sh.is_shape and obj.type == 'MESH') else 0
    m = obj.modifiers.get(SUBDIV_MOD)
    if lv <= 0:
        if m is not None:
            obj.modifiers.remove(m)
        return
    if m is None:
        m = obj.modifiers.new(SUBDIV_MOD, 'SUBSURF')
        m.show_expanded = False
        if len(obj.modifiers) > 1:
            obj.modifiers.move(len(obj.modifiers) - 1, 0)
    if m.levels != lv:
        m.levels = lv
    if m.render_levels != lv:
        m.render_levels = lv


def has_history(obj):
    h = getattr(obj, "modpro_hist", None)
    return obj.type == 'MESH' and h is not None and (len(h.steps) > 0 or h.base_mesh is not None)


def rebuild(obj):
    sh = obj.modpro_shape
    if not sh.is_shape or obj.mode == 'EDIT':
        return
    if obj.type == 'CURVE':
        build_curve(obj.data, sh)
        return
    if obj.type == 'FONT':
        obj.data.body = sh.text or " "
        obj.data.size = sh.radius
        obj.data.extrude = 0.0 if obj.get("modpro_text_curve") else sh.depth / 2
        obj.data.align_x, obj.data.align_y = 'CENTER', 'CENTER'
        return
    if obj.type != 'MESH':
        return
    sync_subdiv(obj)
    if has_history(obj) and obj.modpro_hist.base_mesh is None:
        from . import history
        history.replay(obj, check_manual=False)     # the shape is the History's base: its steps on top
        return
    bm = bmesh.new()
    build(bm, sh)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    if any("modpro_gap" in c for c in obj.children):
        from .props import sync_panel_cutters
        sync_panel_cutters(obj)


def frame_from(point, normal):
    """Matrix whose Z is the surface normal and X follows world X (or Y) projected on the surface."""
    z = Vector(normal).normalized()
    ref = Vector((1, 0, 0)) if abs(z.x) < 0.9 else Vector((0, 1, 0))
    x = (ref - z * ref.dot(z)).normalized()
    y = z.cross(x)
    m = Matrix((x, y, z)).transposed().to_4x4()
    m.translation = point
    return m


def default_depth(context, target=None):
    if target is not None:
        return max(min(target.dimensions) * 0.25, 1e-3)
    from .measure import real_unit
    return 0.02 if real_unit(context.scene) else 0.2


def make_shape(context, frame, kind, pts2d=(), width=1.0, height=1.0, radius=0.5, action='SOLID', target=None,
               depth=None, center=None, output='MESH', extra=None, radii=None, cut_op=None):
    """Create the shape object. pts2d are in the frame's XY. action SOLID or CUT (uses Cuts → operation, or
    cut_op). output MESH (a solid) or CURVE (a parametric spline, e.g. for Sweep). extra: more shape settings."""
    label = dict((k, n) for k, n, _d in SHAPE_KINDS).get(kind, "Shape")
    name = {"POLY": "Shape", "RECT": "Box Shape", "CIRCLE": "Round Shape"}.get(kind, f"{label} Shape")
    if kind in OPEN_KINDS:
        output = 'CURVE'
    if kind == 'TEXT':
        data = bpy.data.curves.new(name, 'FONT')
    elif output == 'CURVE':
        data = bpy.data.curves.new(name, 'CURVE')
    else:
        data = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, data)
    if kind == 'TEXT' and output == 'CURVE':
        obj["modpro_text_curve"] = 1
    (target.users_collection[0] if target is not None else context.collection).objects.link(obj)
    m = frame.copy()
    pts2d = [Vector(p) for p in pts2d]
    if kind in {'POLY', 'LINE', 'FREEHAND'} and pts2d:
        c = sum(pts2d, Vector((0, 0))) / len(pts2d)
        m = m @ Matrix.Translation((c.x, c.y, 0))
        pts2d = [p - c for p in pts2d]
    elif center is not None:
        m = m @ Matrix.Translation((center[0], center[1], 0))
    obj.matrix_world = m
    sh = obj.modpro_shape
    sh.is_shape = False
    sh.kind = kind
    for i, p in enumerate(pts2d):
        pt = sh.points.add()
        pt.co = p
        if radii and i < len(radii):
            pt.radius = radii[i]
    from .corners import continuous
    sh.corner_g2 = continuous()
    if radii and any(r > 0 for r in radii):
        sh.corner_segments = max(sh.corner_segments, 10)
    sh.width, sh.height, sh.radius = width, height, radius
    for k, v in (extra or {}).items():
        setattr(sh, k, v)
    cut = action == 'CUT' and target is not None and obj.type == 'MESH'
    sh.depth = depth or default_depth(context, target if cut else None)
    sh.direction = 'DOWN' if cut else 'UP'
    if cut:
        sh.offset = max(sh.depth * 0.05, 1e-4)
    sh.is_shape = True
    rebuild(obj)
    if cut:
        from . import hs_tools
        ui = context.window_manager.modpro_ui
        hs_tools._style_cutter(obj, target)
        obj[SHAPE_KEY] = target.name
        hs_tools.apply_cut_mode(context, target, obj, cut_op or ui.cut_operation, ui.cut_gap)
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


# ---------------------------------------------------------------------------
# Drawing (modal)
# ---------------------------------------------------------------------------

def _grid_step(context):
    from .measure import real_unit
    u = real_unit(context.scene)
    return {'MM': 0.001, 'CM': 0.01}.get(u, 0.05 if u else 0.1)


BRAND = (0.24, 0.55, 0.99, 1.0)
CLOSE_PX = 14                  # how near (pixels) the mouse must come to the first point to close the outline
ARC_CLOSE = radians(8)         # an arc swept this near 360° snaps closed (a full circle)


def _draw(op, context):
    loops = op.preview()
    if loops and not isinstance(loops[0], list):
        loops = [loops]
    if op.mode == 'FREEHAND' or (op.mode in {'POLY', 'LINE'} and len(op.pts) < 2):
        loops = loops[:1]
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    sh, _c = op.settings() if op.mode not in {'TEXT'} else (None, None)
    closed_arc = op.mode == 'ARC' and sh is not None and getattr(sh, "closed", False)
    for k, loop in enumerate(loops):
        pts = [op.to_world(p) for p in loop]
        if not pts:
            continue
        closed = (op.mode not in OPEN_KINDS and op.mode != 'FREEHAND' and (op.mode != 'POLY' or len(op.pts) >= 2)) \
            or closed_arc or (op.mode == 'LINE' and getattr(op, "close_hint", False))
        _draw_loop(op, shader, pts, closed=closed, dots=k == 0)
    if getattr(op, "close_hint", False) and op.frame is not None:
        # the closing cue: the first point grows, in the brand blue
        first = op.pts[0] if op.pts else (op.stroke[0] if op.stroke else None)
        if first is not None:
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('NONE')
            gpu.state.point_size_set(17.0)
            b = batch_for_shader(shader, 'POINTS', {"pos": [op.to_world(first)]})
            shader.uniform_float("color", BRAND)
            b.draw(shader)
            gpu.state.point_size_set(1.0)
            gpu.state.blend_set('NONE')


def _draw_loop(op, shader, pts, closed, dots):
    if not pts:
        return
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    gpu.state.line_width_set(3.0)
    seq = pts + [pts[0]] if closed and len(pts) > 2 else pts
    if len(seq) > 1:
        b = batch_for_shader(shader, 'LINE_STRIP', {"pos": seq})
        col = (1.0, 0.55, 0.1, 0.95) if op.action == 'CUT' or getattr(op, "bool_hint", None) == 'SUBTRACT' else (0.24, 0.55, 0.99, 0.95)
        shader.uniform_float("color", col)
        b.draw(shader)
    if not dots:
        gpu.state.line_width_set(1.0)
        gpu.state.blend_set('NONE')
        return
    gpu.state.point_size_set(9.0)
    b = batch_for_shader(shader, 'POINTS', {"pos": [op.to_world(p) for p in op.pts] or pts[:1]})
    shader.uniform_float("color", (1, 1, 1, 1))
    b.draw(shader)
    gpu.state.point_size_set(1.0)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


def _draw_px(op, context):
    """Next to the cursor: a pencil while Freehand waits, + / − while Shift / Ctrl pick union / subtract, and
    "Close" when the next click closes the outline."""
    if op.mouse is None:
        return
    x, y = op.mouse
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.line_width_set(2.0)
    if op.mode == 'FREEHAND' and not op.drawing:
        # a small pencil glyph: the body and its tip, up and right of the cursor
        body = [(x + 9, y + 9), (x + 21, y + 21)]
        tip = [(x + 6, y + 6), (x + 9, y + 9)]
        for seg, col in ((body, (1, 1, 1, 0.9)), (tip, BRAND)):
            b = batch_for_shader(shader, 'LINES', {"pos": seg})
            shader.uniform_float("color", col)
            b.draw(shader)
    label = {'UNION': "+", 'SUBTRACT': "\u2212"}.get(op.bool_hint or "", "")
    if op.close_hint:
        label = (label + " " if label else "") + "Close"
    if label:
        font = 0
        blf.size(font, 15)
        blf.color(font, *(BRAND[:3] if op.close_hint or op.bool_hint == 'UNION' else (1.0, 0.55, 0.1)), 1.0)
        blf.position(font, x + 16, y - 20, 0)
        blf.draw(font, label)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


TWO_POINT = {'RECT', 'ELLIPSE'}                       # corner to corner
CENTER_EDGE = {'CIRCLE', 'NGON', 'STAR', 'DONUT', 'EGG', 'HELIX'}
MULTI = {'POLY', 'LINE'}
KEYS = {'P': 'POLY', 'R': 'RECT', 'C': 'CIRCLE', 'N': 'NGON', 'E': 'ELLIPSE', 'S': 'STAR', 'D': 'DONUT',
        'G': 'EGG', 'A': 'ARC', 'L': 'LINE', 'H': 'HELIX', 'F': 'FREEHAND', 'T': 'TEXT'}
DEFAULTS = {'NGON': {"sides": 6}, 'STAR': {"sides": 5, "inner": 0.45}, 'DONUT': {"sides": 48, "inner": 0.55},
            'EGG': {"sides": 48, "inner": 0.5}, 'ELLIPSE': {"sides": 48}, 'ARC': {"sides": 32},
            'HELIX': {"sides": 24, "turns": 3.0}}


class _Tmp:
    """Shape settings for the live preview while drawing (same fields as ModProShape)."""
    def __init__(self, kind, **kw):
        self.kind, self.points, self.width, self.height, self.radius = kind, [], 1.0, 1.0, 0.5
        self.sides, self.inner, self.angle_from, self.angle_to = 32, 0.5, 0.0, pi
        self.turns, self.helix_height, self.corner, self.corner_segments = 3.0, 1.0, 0.0, 10
        from .corners import continuous
        self.corner_g2 = continuous()
        for k, v in DEFAULTS.get(kind, {}).items():
            setattr(self, k, v)
        for k, v in kw.items():
            setattr(self, k, v)


class _P:
    def __init__(self, co, radius=0.0):
        self.co = co
        self.radius = radius


def _unit_factor(context):
    from .measure import real_unit
    return {'MM': 0.001, 'CM': 0.01}.get(real_unit(context.scene), 1.0)


def rdp(pts, eps):
    """Ramer-Douglas-Peucker: fewer points, same drawing."""
    if len(pts) < 3:
        return list(pts)
    a, b = pts[0], pts[-1]
    ab = b - a
    best, idx = -1.0, 0
    for i in range(1, len(pts) - 1):
        p = pts[i]
        if ab.length < 1e-12:
            d = (p - a).length
        else:
            t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
            d = (p - (a + ab * t)).length
        if d > best:
            best, idx = d, i
    if best <= eps:
        return [a, b]
    return rdp(pts[:idx + 1], eps)[:-1] + rdp(pts[idx:], eps)


def is_freehand_part(ob):
    return ob is not None and ob.type == 'MESH' and ob.modpro_shape.is_shape and ob.modpro_shape.kind == 'FREEHAND' \
        and ob.get(SHAPE_KEY) is None


_ROUND = {'CIRCLE', 'ELLIPSE', 'DONUT', 'EGG', 'ARC'}
_SIDED = {'NGON', 'STAR'}
_CORNERED = {'POLY', 'RECT', 'NGON', 'STAR'}
_KIND_KEYS = ("sides", "inner", "angle_from", "angle_to", "turns", "helix_height")


def _skip(**kw):
    kw.setdefault("options", {'SKIP_SAVE'})
    return kw


class MODPRO_OT_draw_shape(bpy.types.Operator):
    """Draw a shape on a surface or the ground. P Polygon · R Rectangle · C Circle · N NGon · E Ellipse · S Star ·
D Donut · G Egg · A Arc · L Line · H Helix · F Freehand · T Text. O: solid / curve · X: solid / cut · M: mirror ·
type numbers for exact sizes (Enter) · Ctrl grid · Shift 15° / square · Backspace undo · Enter / right-click finish.
Freehand: Shift + stroke adds to the Freehand part under it, Ctrl + stroke cuts it"""
    bl_idname = "modpro.draw_shape"
    bl_label = "Draw Shape"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Shape", default='POLY', items=SHAPE_KINDS)
    action: EnumProperty(name="Result", default='SOLID', items=[
        ('SOLID', "Solid", "A new part"), ('CUT', "Cut", "Cut the surface you drew on (uses Cuts → operation)")])
    output: EnumProperty(name="Output", default='MESH', items=[
        ('MESH', "Solid", "An extruded part (or cutter)"), ('CURVE', "Curve", "A parametric spline (for Sweep, Lathe…)")])
    # what was drawn (Adjust Last Operation rebuilds from it) and the settings the panel shows; 0 = as drawn / auto
    data: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    depth: FloatProperty(**_skip(name="Height", default=0.0, min=0.0, subtype='DISTANCE', precision=4,
                                 description="How far the shape is pulled up (0 = automatic)"))
    width: FloatProperty(**_skip(name="Width", default=0.0, min=0.0, subtype='DISTANCE', precision=4))
    length: FloatProperty(**_skip(name="Length", default=0.0, min=0.0, subtype='DISTANCE', precision=4))
    radius: FloatProperty(**_skip(name="Radius", default=0.0, min=0.0, subtype='DISTANCE', precision=4))
    sides: IntProperty(**_skip(name="Segments", default=0, min=0, max=256,
                               description="Points around a round shape, sides of an N-gon, points of a star"))
    inner: FloatProperty(**_skip(name="Inner", default=0.0, min=0.0, max=0.99,
                                 description="Star: inner points · Donut: hole · Egg: how pointed (0 = as drawn)"))
    corner: FloatProperty(**_skip(name="Round Corners", default=0.0, min=0.0, subtype='DISTANCE', precision=4))
    edge_cuts: IntProperty(**_skip(name="Side Points", default=0, min=0, max=64, soft_max=16,
                                   description="Extra points along each straight side"))
    resample: IntProperty(**_skip(name="Points", default=0, min=0, max=2048, soft_max=256,
                                  description="Freehand: the outline respaced to this many even points (0 = as drawn)"))
    height_cuts: IntProperty(**_skip(name="Height Cuts", default=0, min=0, max=64, soft_max=16,
                                     description="Loops around the walls, along the height"))
    subdiv: IntProperty(**_skip(name="Subdivision", default=0, min=0, max=4,
                                description="Subdivision Surface level (0 = off)"))
    caps: EnumProperty(**_skip(name="Caps", default='BOTH', items=[
        ('BOTH', "Both", "Closed top and bottom"), ('TOP', "Top", "Only the top"), ('BOTTOM', "Bottom", "Only the bottom"),
        ('NONE', "None", "Open: walls only")]))
    closed: BoolProperty(**_skip(name="Closed", default=False,
                                 description="Arc: the full circle · Line: join the last point to the first"))
    sweep: FloatProperty(**_skip(name="Sweep", default=0.0, min=0.0, max=2 * pi, subtype='ANGLE',
                                 description="How much of the circle the arc covers (0 = as drawn)"))
    turns: FloatProperty(**_skip(name="Turns", default=0.0, min=0.0, max=200.0, description="0 = as drawn"))
    helix_height: FloatProperty(**_skip(name="Height", default=0.0, min=0.0, subtype='DISTANCE', precision=4,
                                        description="The helix's height (0 = as drawn)"))
    combine: EnumProperty(**_skip(name="Combine", default='NONE', items=[
        ('NONE', "New Part", "A new part"), ('UNION', "Add", "Add to the Freehand part it was drawn on (Shift)"),
        ('SUBTRACT', "Subtract", "Cut out of the Freehand part it was drawn on (Ctrl)")]))

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    # ---- Adjust Last Operation
    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.use_property_decorate = False
        try:
            d = json.loads(self.data or "{}")
        except ValueError:
            d = {}
        k = d.get("kind", self.mode)
        mesh = d.get("output", self.output) == 'MESH' and k not in OPEN_KINDS and k != 'TEXT'
        col = lay.column(align=True)
        if k == 'FREEHAND' and d.get("bool_target"):
            col.prop(self, "combine")
        if k in TWO_POINT:
            col.prop(self, "width")
            col.prop(self, "length")
        if k in CENTER_EDGE or k in {'ARC', 'TEXT'}:
            col.prop(self, "radius", text="Size" if k == 'TEXT' else "Radius")
        if k in _ROUND or k in _SIDED or k == 'HELIX':
            col.prop(self, "sides", text={"NGON": "Sides", "STAR": "Points", "HELIX": "Points per Turn"}.get(k, "Segments"))
        if k in {'STAR', 'DONUT', 'EGG'}:
            col.prop(self, "inner", text={"STAR": "Inner Radius", "DONUT": "Hole", "EGG": "Pointed"}[k])
        if k == 'ARC':
            col.prop(self, "closed")
            sub = col.column(align=True)
            sub.active = not self.closed
            sub.prop(self, "sweep")
        if k == 'HELIX':
            col.prop(self, "turns")
            col.prop(self, "helix_height")
        if k in _CORNERED or k == 'LINE':
            col.prop(self, "edge_cuts")
        if k == 'LINE':
            col.prop(self, "closed")
        if k == 'FREEHAND':
            col.prop(self, "resample")
        if k in _CORNERED and mesh:
            col.prop(self, "corner")
        if mesh and self.combine == 'NONE':
            col = lay.column(align=True)
            col.prop(self, "depth")
            col.prop(self, "height_cuts")
            col.prop(self, "subdiv")
            col.prop(self, "caps")

    def execute(self, context):
        """Rebuild what was drawn with the panel's values (Adjust Last Operation, or a script with data)."""
        try:
            d = json.loads(self.data or "{}")
        except ValueError:
            d = {}
        if not d.get("frame"):
            self.report({'WARNING'}, "Draw Shape: draw it in the viewport (nothing to rebuild)")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        return self._make(context, d)

    def _extra(self, d):
        k = d["kind"]
        ex = {n: d[n] for n in _KIND_KEYS if n in d}
        if self.sides > 0:
            ex["sides"] = self.sides
        if self.inner > 0:
            ex["inner"] = self.inner
        if self.turns > 0:
            ex["turns"] = self.turns
        if self.helix_height > 0:
            ex["helix_height"] = self.helix_height
        if k == 'ARC' and self.sweep > 0:
            ex["angle_to"] = ex.get("angle_from", 0.0) + self.sweep
        ex.update(edge_cuts=self.edge_cuts, resample=self.resample, height_cuts=self.height_cuts, subdiv=self.subdiv,
                  caps=self.caps, closed=self.closed)
        if self.corner > 0:
            ex["corner"] = self.corner
        return ex

    def _write_back(self, obj):
        """The values the part got, so the panel shows (and redoes) what was made."""
        sh = obj.modpro_shape
        k = sh.kind
        self.depth = sh.depth
        if k in TWO_POINT:
            self.width, self.length = sh.width, sh.height
        if k in CENTER_EDGE or k in {'ARC', 'TEXT'}:
            self.radius = sh.radius
        if k in _ROUND or k in _SIDED or k == 'HELIX':
            self.sides = sh.sides
        if k in {'STAR', 'DONUT', 'EGG'}:
            self.inner = sh.inner
        if k == 'ARC':
            self.sweep = sh.angle_to - sh.angle_from
        if k == 'HELIX':
            self.turns, self.helix_height = sh.turns, sh.helix_height
        self.corner = sh.corner
        self.closed = sh.closed

    def _make(self, context, d):
        frame = Matrix([d["frame"][i * 4:i * 4 + 4] for i in range(4)])
        k = d["kind"]
        out = d.get("output", 'MESH')
        action = d.get("action", 'SOLID')
        tgt = bpy.data.objects.get(d.get("target", "")) if d.get("target") else None
        if self.combine in {'UNION', 'SUBTRACT'} and k == 'FREEHAND':
            bt = bpy.data.objects.get(d.get("bool_target", ""))
            if bt is not None:
                return self._combine(context, d, frame, bt, self.combine)
        if k == 'TEXT':
            obj = make_shape(context, frame, 'TEXT', radius=self.radius or d.get("radius", 0.5),
                             center=d.get("center"), output=out, extra={"text": "Text"})
            self._write_back(obj)
            return {'FINISHED'}
        pts = [Vector(p) for p in d.get("pts", [])]
        w = self.width or d.get("width", 1.0)
        hgt = self.length or d.get("height", 1.0)
        r = self.radius or d.get("radius", 0.5)
        obj = make_shape(context, frame, k, pts, width=w, height=hgt, radius=r, action=action, target=tgt,
                         depth=self.depth or None, center=d.get("center"), output=out, extra=self._extra(d),
                         radii=d.get("radii"))
        self._write_back(obj)
        return {'FINISHED'}

    def _combine(self, context, d, frame, part, mode):
        """Freehand + Shift / Ctrl over a Freehand part: a 2D boolean of the outlines (one History step) when the
        stroke lies on the part's plane, else an Exact boolean with a new Freehand cutter."""
        from . import hsteps
        pts = [list(p) for p in d.get("pts", [])]
        if d.get("coplanar") and len(pts) >= 3:
            for o in context.selected_objects:
                o.select_set(False)
            part.select_set(True)
            context.view_layer.objects.active = part
            st, ok = hsteps.run(context, 'SHAPE_BOOL', sb_mode=mode, data=json.dumps({"pts": pts}))
            if ok:
                self.report({'INFO'}, f"{'Added to' if mode == 'UNION' else 'Cut out of'} {part.name} "
                                      f"(History step {len(part.modpro_hist.steps)})")
                return {'FINISHED'}
            if mode == 'SUBTRACT' and _bool_empties(part, pts):
                self.report({'WARNING'}, "The stroke covers the whole part: nothing would be left")
                return {'CANCELLED'}
        # another plane, another kind of part or a part with other History steps: a live Exact boolean
        from . import hs_tools
        vpts = [Vector(p) for p in pts]
        if mode == 'SUBTRACT':
            obj = make_shape(context, frame, 'FREEHAND', vpts, action='CUT', target=part, depth=self.depth or None,
                             extra=self._extra(d), cut_op='DIFFERENCE')
        else:
            obj = make_shape(context, frame, 'FREEHAND', vpts, action='SOLID', target=part,
                             depth=self.depth or None, extra=self._extra(d))
            obj.modpro_shape.offset = max(obj.modpro_shape.depth * 0.05, 1e-4)    # sinks a hair into the part
            hs_tools._style_cutter(obj, part)
            obj[SHAPE_KEY] = part.name
            hs_tools.apply_cut_mode(context, part, obj, 'UNION')
        self._write_back(obj)
        self.report({'INFO'}, f"{part.name}: {'cut' if mode == 'SUBTRACT' else 'joined'} with a live boolean "
                              f"(not on its drawing plane)")
        return {'FINISHED'}

    # plane helpers
    def to_world(self, p):
        return self.frame @ Vector((p.x, p.y, p.z if len(p) > 2 else 0.0))

    def ray(self, context, mouse):
        region, rv3d = context.region, context.region_data
        o = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
        d = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
        return o, d

    def first_hit(self, context, mouse):
        o, d = self.ray(context, mouse)
        dg = context.evaluated_depsgraph_get()
        hit, loc, nrm, _i, ob, _m = context.scene.ray_cast(dg, o, d)
        if hit:
            if nrm.dot(d) > 0:
                nrm = -nrm
            return loc, nrm, ob.original if ob else None
        if abs(d.z) > 1e-6 and -o.z / d.z > 0:
            return o + d * (-o.z / d.z), Vector((0, 0, 1)), None
        return o + d * 5.0, -d, None

    def plane_point(self, context, mouse):
        o, d = self.ray(context, mouse)
        inv = self.frame.inverted()
        lo = inv @ o
        ld = (inv.to_3x3() @ d)
        if abs(ld.z) < 1e-9:
            return None
        t = -lo.z / ld.z
        p = lo + ld * t
        return Vector((p.x, p.y))

    def snap(self, context, event, p):
        if self.mode == 'FREEHAND':
            return p                  # Ctrl / Shift pick subtract / add while drawing freehand
        if event.ctrl:
            g = _grid_step(context)
            p = Vector((round(p.x / g) * g, round(p.y / g) * g))
        if event.shift:
            base = self.pts[-1] if self.pts else None
            if base is not None:
                d = p - base
                if self.mode in TWO_POINT:
                    s_ = max(abs(d.x), abs(d.y))
                    p = base + Vector((s_ if d.x >= 0 else -s_, s_ if d.y >= 0 else -s_))
                elif self.mode in MULTI or self.mode == 'ARC':
                    a = round(atan2(d.y, d.x) / radians(15)) * radians(15)
                    p = base + Vector((cos(a), sin(a))) * d.length
        return p

    def _px(self, context, p):
        try:
            return view3d_utils.location_3d_to_region_2d(context.region, context.region_data, self.to_world(p))
        except Exception:
            return None

    def _near_first(self, context, mouse):
        """The mouse is close enough to the first point to close the outline."""
        if self.frame is None:
            return False
        if self.mode in MULTI:
            if len(self.pts) < 3:
                return False
            first = self.pts[0]
        elif self.mode == 'FREEHAND':
            if not self.drawing or len(self.stroke) < 8:
                return False
            first = self.stroke[0]
            # only once the stroke has gone away from its start
            far = max((self._px(context, q) - self._px(context, first)).length
                      for q in self.stroke[::max(1, len(self.stroke) // 16)]
                      if self._px(context, q) is not None and self._px(context, first) is not None) \
                if self._px(context, first) is not None else 0.0
            if far < CLOSE_PX * 3:
                return False
        else:
            return False
        fp = self._px(context, first)
        return fp is not None and (fp - Vector(mouse)).length < CLOSE_PX

    # ---- what the shape would be with the points so far (+ hover)
    def settings(self, final=False):
        pts = list(self.pts)
        h = None if final else self.hover
        m = self.mode
        sl = getattr(self, "sides_live", None)
        live = {} if sl is None else {"sides": sl}
        close = getattr(self, "close_hint", False)
        if m in MULTI:
            seq = pts + ([h] if h is not None and not close else [])
            rad = list(self.radii[:len(pts)]) + ([0.0] if h is not None and not close else [])
            if self.mirror and len(seq) >= 2:
                x0 = seq[0].x
                seq = seq + [Vector((2 * x0 - p.x, p.y)) for p in reversed(seq[1:])]
                rad = rad + list(reversed(rad[1:]))
            return _Tmp(m, points=[_P(p, r) for p, r in zip(seq, rad)],
                        closed=close or getattr(self, "line_closed", False)), None
        if m == 'FREEHAND':
            seq = list(self.stroke)
            if self.mirror and len(seq) >= 2:
                x0 = seq[0].x
                seq = seq + [Vector((2 * x0 - p.x, p.y)) for p in reversed(seq[1:])]
            return _Tmp(m, points=[_P(p) for p in seq]), None
        if not pts:
            return None, None
        b = pts[1] if len(pts) > 1 else h
        if b is None:
            return None, None
        if m in TWO_POINT:
            a = pts[0]
            return _Tmp(m, width=max(abs(b.x - a.x), 1e-6), height=max(abs(b.y - a.y), 1e-6), **live), (a + b) / 2
        if m in CENTER_EDGE:
            r = max((b - pts[0]).length, 1e-6)
            kw = {"radius": r}
            if m == 'HELIX':
                kw["helix_height"] = r * 2
            kw.update(live)
            return _Tmp(m, **kw), pts[0]
        if m == 'ARC':
            c = pts[0]
            st = pts[1] if len(pts) > 1 else h
            r = max((st - c).length, 1e-6)
            a0 = atan2(st.y - c.y, st.x - c.x)
            acc = getattr(self, "arc_sweep", 0.0)
            if len(pts) > 1 and abs(acc) > radians(0.5):
                sw = max(-2 * pi, min(2 * pi, acc))
            else:
                en = pts[2] if len(pts) > 2 else (h if len(pts) > 1 else None)
                a1 = a0 + pi if en is None else atan2(en.y - c.y, en.x - c.x)
                while a1 <= a0:
                    a1 += 2 * pi
                sw = a1 - a0
            closed = abs(sw) >= 2 * pi - ARC_CLOSE
            if closed:
                sw = 2 * pi if sw > 0 else -2 * pi
            af, at = (a0 + sw, a0) if sw < 0 else (a0, a0 + sw)
            return _Tmp(m, radius=r, angle_from=af, angle_to=at, closed=closed, **live), c
        return None, None

    def preview(self):
        if self.mode == 'TEXT':
            return []
        sh, c = self.settings()
        if sh is None:
            return list(self.pts)
        loops, _closed = outline_loops(sh)
        off = Vector((c.x, c.y)) if c is not None else Vector((0, 0))
        out = []
        for loop in loops:
            out.append([Vector((p.x + off.x, p.y + off.y, p.z if len(p) > 2 else 0.0)) for p in loop])
        return out

    def invoke(self, context, event):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.frame = None
        self.target = None
        self.pts = []
        self.radii = []          # per corner (Polygon): press and drag on a point to round it
        self.rounding = None     # index of the corner being rounded while the mouse is held
        self.press_mouse = None
        self.stroke = []
        self.drawing = False
        self.hover = None
        self.mirror = False
        self.typed = ""
        self.mouse = None
        self.close_hint = False   # the next click closes the outline (first point highlighted, "Close")
        self.line_closed = False
        self.bool_hint = None     # Freehand: 'UNION' (Shift) / 'SUBTRACT' (Ctrl) while the key is held
        self.bool_mode = None     # picked when the stroke started
        self.bool_part = None
        self.coplanar = False
        self.sides_live = None    # the wheel changes the sides / segments while drawing
        self.arc_sweep = 0.0
        self.arc_prev = None
        if self.mode in OPEN_KINDS:
            self.output = 'CURVE'
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw, (self, context), 'WINDOW', 'POST_VIEW')
        self._hp = bpy.types.SpaceView3D.draw_handler_add(_draw_px, (self, context), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        self._cursor(context)
        self._status(context)
        return {'RUNNING_MODAL'}

    def _cursor(self, context, reset=False):
        win = getattr(context, "window", None)
        if win is None:
            return
        try:
            if reset:
                win.cursor_modal_restore()
            else:
                win.cursor_modal_set('PAINT_BRUSH' if self.mode == 'FREEHAND' else 'CROSSHAIR')
        except Exception:
            pass

    def _status(self, context):
        label = dict((k, n) for k, n, _d in SHAPE_KINDS)[self.mode]
        extra = f" · typed: {self.typed}" if self.typed else ""
        mir = " · Mirror" if self.mirror else ""
        free = " · Shift + stroke: add to the part · Ctrl + stroke: subtract" if self.mode == 'FREEHAND' else ""
        context.workspace.status_text_set(
            f"Draw Shape [{label} · {'Curve' if self.output == 'CURVE' else self.action.title()}{mir}]{extra} · "
            "P R C N E S D G A L H F T: shape · O: solid/curve · X: cut · M: mirror · numbers + Enter: exact size · "
            "Wheel: sides · Click: corner · Click and drag: round corner (G2) · click the first point: close · "
            f"Ctrl grid · Shift 15°/square · Backspace undo · Enter/Right-click finish · Esc cancel{free}")

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        if getattr(self, "_hp", None) is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._hp, 'WINDOW')
            self._hp = None
        self._cursor(context, reset=True)
        context.workspace.status_text_set(None)
        context.area.tag_redraw()

    def _finish(self, context):
        self._end(context)
        if self.frame is None:
            return {'CANCELLED'}
        out = self.output
        tgt = self.target if self.action == 'CUT' and out == 'MESH' else None
        if self.action == 'CUT' and out == 'MESH' and tgt is None:
            self.report({'WARNING'}, "Draw on a part to cut it; made a solid instead")
        m = self.mode
        d = {"frame": [c for row in self.frame for c in row], "kind": m, "output": out, "action": self.action,
             "target": tgt.name if tgt is not None else ""}
        if m == 'TEXT':
            if not self.pts:
                return {'CANCELLED'}
            d.update(center=list(self.pts[0]), radius=default_depth(context) * 2)
            self.data = json.dumps(d)
            return self._make(context, d)
        sh, c = self.settings(final=True)
        if sh is None:
            return {'CANCELLED'}
        if m in MULTI or m == 'FREEHAND':
            pts = [p.co for p in sh.points]
            if m == 'FREEHAND':
                span = max(((p - pts[0]).length for p in pts), default=0.0)
                pts = rdp(pts, max(span * 0.004, 1e-5))
                if len(pts) > 3 and (pts[-1] - pts[0]).length < span * 1e-3:
                    pts.pop()             # it ended on its start: no doubled point
            need = 2 if m == 'LINE' else 3
            if len(pts) < need:
                return {'CANCELLED'}
            d["pts"] = [list(p) for p in pts]
            if m == 'POLY':
                d["radii"] = [p.radius for p in sh.points]
            if m == 'LINE':
                self.closed = bool(self.line_closed)
            if m == 'FREEHAND' and self.bool_mode and self.bool_part is not None:
                d["bool_target"] = self.bool_part.name
                d["coplanar"] = bool(self.coplanar)
                self.combine = self.bool_mode
        else:
            d.update({n: getattr(sh, n) for n in _KIND_KEYS})
            d.update(width=sh.width, height=sh.height, radius=sh.radius,
                     center=list(c) if c is not None else None)
            if m == 'ARC':
                self.closed = bool(getattr(sh, "closed", False))
        self.data = json.dumps(d)
        return self._make(context, d)

    def _needed(self):
        return {'ARC': 3, 'TEXT': 1}.get(self.mode, 2)

    def _apply_typed(self, context):
        """Numbers typed while drawing: a size (radius / width,height / segment length) in scene units."""
        txt = self.typed.replace(";", ",").replace(" ", ",")
        self.typed = ""
        try:
            vals = [float(v) * _unit_factor(context) for v in txt.split(",") if v not in {"", "-"}]
        except ValueError:
            return False
        if not vals or not self.pts:
            return False
        base = self.pts[-1]
        h = self.hover if self.hover is not None else base + Vector((1, 0))
        d = h - base
        if self.mode in TWO_POINT:
            w = vals[0]
            hh = vals[1] if len(vals) > 1 else vals[0]
            sx = 1 if d.x >= 0 else -1
            sy = 1 if d.y >= 0 else -1
            self.pts.append(base + Vector((w * sx, hh * sy)))
            return True
        if self.mode in CENTER_EDGE or (self.mode == 'ARC' and len(self.pts) == 1):
            dirn = d.normalized() if d.length > 1e-9 else Vector((1, 0))
            self.pts.append(self.pts[0] + dirn * vals[0])
            if self.mode == 'ARC':
                self._arc_start()
            return True
        if self.mode in MULTI:
            dirn = d.normalized() if d.length > 1e-9 else Vector((1, 0))
            if len(vals) > 1:              # length, angle (degrees)
                a = radians(vals[1] / _unit_factor(context))
                dirn = Vector((cos(a), sin(a)))
            self.pts.append(base + dirn * vals[0])
            return True
        return False

    def _arc_start(self):
        c, st = self.pts[0], self.pts[1]
        self.arc_prev = atan2(st.y - c.y, st.x - c.x)
        self.arc_sweep = 0.0

    def _arc_track(self):
        """Follow the mouse around the arc's centre: the sweep adds up (a full turn snaps closed)."""
        if self.mode != 'ARC' or len(self.pts) != 2 or self.hover is None or self.arc_prev is None:
            return
        c = self.pts[0]
        dv = self.hover - c
        if dv.length < 1e-9:
            return
        a = atan2(dv.y, dv.x)
        da = a - self.arc_prev
        while da > pi:
            da -= 2 * pi
        while da <= -pi:
            da += 2 * pi
        self.arc_sweep = max(-2 * pi, min(2 * pi, self.arc_sweep + da))
        self.arc_prev = a
        self.close_hint = abs(self.arc_sweep) >= 2 * pi - ARC_CLOSE

    def _start_stroke(self, context, event, mouse, loc, nrm, ob):
        """Freehand: Shift / Ctrl at the press over a Freehand part picks add / subtract; on its own plane the
        stroke is drawn in the part's own outline space (so the outlines combine exactly)."""
        mode = 'SUBTRACT' if event.ctrl else ('UNION' if event.shift else None)
        self.bool_mode = None
        self.bool_part = None
        self.coplanar = False
        if mode is None or ob is None or ob.type != 'MESH':
            return
        part = ob
        if part.modpro_shape.is_shape and part.get(SHAPE_KEY):
            part = bpy.data.objects.get(part[SHAPE_KEY]) or part
        self.bool_mode, self.bool_part = mode, part
        if is_freehand_part(part):
            mw = part.matrix_world
            z = (mw.to_3x3() @ Vector((0, 0, 1))).normalized()
            if abs(z.dot(nrm.normalized())) > 0.999:
                lz = (mw.inverted() @ loc).z
                self.frame = mw @ Matrix.Translation((0, 0, lz))
                self.coplanar = True

    def modal(self, context, event):
        if event.alt and event.type in {'LEFTMOUSE', 'MIDDLEMOUSE', 'RIGHTMOUSE', 'MOUSEMOVE',
                                        'INBETWEEN_MOUSEMOVE', 'TRACKPADPAN', 'TRACKPADZOOM'} and not self.drawing:
            return {'PASS_THROUGH'}       # Alt + mouse: navigation (Maya style), never a click on the shape
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and self.pts and \
                (self.mode in CENTER_EDGE or self.mode in TWO_POINT or self.mode == 'ARC') and \
                self.mode not in {'RECT'} and not event.ctrl:
            sh, _c = self.settings()
            cur = self.sides_live if self.sides_live is not None else (sh.sides if sh is not None else 32)
            self.sides_live = max(3, min(256, cur + (1 if event.type == 'WHEELUPMOUSE' else -1)))
            context.workspace.status_text_set(f"Sides: {self.sides_live} · wheel to change")
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        self.mouse = mouse
        if self.mode == 'FREEHAND' and not self.drawing:
            self.bool_hint = 'SUBTRACT' if event.ctrl else ('UNION' if event.shift else None)
        # typed sizes
        digit = {'ZERO': '0', 'ONE': '1', 'TWO': '2', 'THREE': '3', 'FOUR': '4', 'FIVE': '5', 'SIX': '6',
                 'SEVEN': '7', 'EIGHT': '8', 'NINE': '9', 'PERIOD': '.', 'COMMA': ',', 'MINUS': '-',
                 'NUMPAD_0': '0', 'NUMPAD_1': '1', 'NUMPAD_2': '2', 'NUMPAD_3': '3', 'NUMPAD_4': '4',
                 'NUMPAD_5': '5', 'NUMPAD_6': '6', 'NUMPAD_7': '7', 'NUMPAD_8': '8', 'NUMPAD_9': '9',
                 'NUMPAD_PERIOD': '.', 'NUMPAD_MINUS': '-'}
        if event.value == 'PRESS' and event.type in digit and self.pts:
            self.typed += digit[event.type]
            self._status(context)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type == 'BACK_SPACE' and self.typed:
            self.typed = self.typed[:-1]
            self._status(context)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type in {'RET', 'NUMPAD_ENTER'} and self.typed:
            if self._apply_typed(context) and self.mode not in MULTI and len(self.pts) >= self._needed():
                return self._finish(context)
            self._status(context)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type in KEYS and not self.pts and not self.stroke:
            self.mode = KEYS[event.type]
            self.sides_live = None
            if self.mode in OPEN_KINDS:
                self.output = 'CURVE'
            self._cursor(context)
            self._status(context)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type == 'O':
            self.output = 'MESH' if self.output == 'CURVE' and self.mode not in OPEN_KINDS else 'CURVE'
            self._status(context)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type == 'X':
            self.action = 'CUT' if self.action == 'SOLID' else 'SOLID'
            if self.action == 'CUT' and self.mode not in OPEN_KINDS:
                self.output = 'MESH'
            self._status(context)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type == 'M':
            self.mirror = not self.mirror
            self._status(context)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if self.rounding is not None and event.type == 'MOUSEMOVE':
            # press and drag on a corner: the drag length is the corner's radius
            p = self.plane_point(context, mouse)
            moved = (Vector(mouse) - Vector(self.press_mouse)).length if self.press_mouse else 0.0
            if p is not None and self.rounding < len(self.pts):
                self.radii[self.rounding] = (p - self.pts[self.rounding]).length if moved > 6 else 0.0
                self.hover = None
                context.workspace.status_text_set(
                    f"Round corner: {self.radii[self.rounding]:.4g} · release to keep · drag back to the point for sharp")
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if self.rounding is not None and event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.rounding = None
            self.press_mouse = None
            self._status(context)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'MOUSEMOVE', 'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            if self.frame is not None:
                p = self.plane_point(context, mouse)
                self.hover = self.snap(context, event, p) if p is not None else None
                if self.mode in MULTI or self.mode == 'FREEHAND':
                    self.close_hint = self._near_first(context, mouse)
                    if self.close_hint and self.mode in MULTI:
                        self.hover = self.pts[0].copy()        # snapped onto the first point
                self._arc_track()
                if self.drawing and self.hover is not None:
                    if not self.stroke or (self.hover - self.stroke[-1]).length > 1e-6:
                        self.stroke.append(self.hover.copy())
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.drawing:
            self.drawing = False
            if self.close_hint and len(self.stroke) > 3:
                # ended on its start: the last bits that run back over the start go, the loop closes cleanly
                first = self._px(context, self.stroke[0])
                while len(self.stroke) > 3 and first is not None and self._px(context, self.stroke[-1]) is not None \
                        and (self._px(context, self.stroke[-1]) - first).length < CLOSE_PX:
                    self.stroke.pop()
            self.close_hint = False
            if len(self.stroke) >= 3:
                return self._finish(context)
            self.stroke = []
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.frame is None:
                loc, nrm, ob = self.first_hit(context, mouse)
                self.frame = frame_from(loc, nrm)
                self.target = ob if ob is not None and ob.type == 'MESH' else None
                if self.target is not None and self.target.modpro_shape.is_shape and self.target.get(SHAPE_KEY):
                    self.target = bpy.data.objects.get(self.target[SHAPE_KEY])
                p = Vector((0.0, 0.0))
                if self.mode == 'FREEHAND':
                    self._start_stroke(context, event, mouse, loc, nrm, ob)
                    if self.coplanar:
                        p = self.plane_point(context, mouse) or p
                elif event.ctrl:
                    g = _grid_step(context)
                    self.frame.translation = Vector([round(c / g) * g for c in loc])
            else:
                p = self.plane_point(context, mouse)
                if p is None:
                    return {'RUNNING_MODAL'}
                p = self.snap(context, event, p)
                if self.mode in MULTI and len(self.pts) >= 3 and self._near_first(context, mouse):
                    self.line_closed = self.mode == 'LINE'
                    self.close_hint = False
                    return self._finish(context)        # closed on the first point: no extra point
            if self.mode == 'FREEHAND':
                self.drawing = True
                self.stroke = [p.copy()]
                return {'RUNNING_MODAL'}
            self.pts.append(p)
            self.radii.append(0.0)
            if self.mode == 'POLY':
                self.rounding = len(self.pts) - 1
                self.press_mouse = tuple(mouse)
            if self.mode == 'ARC' and len(self.pts) == 2:
                self._arc_start()
            if self.mode not in MULTI and len(self.pts) >= self._needed():
                return self._finish(context)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'BACK_SPACE' and event.value == 'PRESS':
            if self.pts:
                self.pts.pop()
                if self.radii:
                    self.radii.pop()
            if not self.pts:
                self.frame = None
            self.close_hint = False
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'ESC' and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type in {'RET', 'NUMPAD_ENTER', 'RIGHTMOUSE', 'SPACE'} and event.value == 'PRESS':
            return self._finish(context)
        return {'RUNNING_MODAL'}


def _bool_empties(part, pts):
    from . import shapebool as SB
    loops = mesh_loops(part.modpro_shape)
    return not SB.combine(loops, [[Vector(p) for p in pts]], 'SUBTRACT')


class MODPRO_OT_spline_vertex(bpy.types.Operator):
    """Spline vertex type: Corner, Smooth, Bezier, Bezier Corner — on the selected points.
Turns the curve into Bezier if needed"""
    bl_idname = "modpro.spline_vertex"
    bl_label = "Spline Vertex Type"
    bl_options = {'REGISTER', 'UNDO'}

    vtype: EnumProperty(name="Type", default='CORNER', items=[
        ('CORNER', "Corner", "Sharp corner, straight segments"), ('SMOOTH', "Smooth", "Automatic smooth curve"),
        ('BEZIER', "Bezier", "Smooth with aligned handles you can drag"),
        ('BEZIER_CORNER', "Bezier Corner", "Handles move independently")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'CURVE' and context.mode == 'EDIT_CURVE'

    def execute(self, context):
        o = context.active_object
        if any(sp.type != 'BEZIER' for sp in o.data.splines):
            bpy.ops.curve.spline_type_set(type='BEZIER')
        handle = {'CORNER': 'VECTOR', 'SMOOTH': 'AUTO', 'BEZIER': 'ALIGNED', 'BEZIER_CORNER': 'FREE_ALIGN'}[self.vtype]
        bpy.ops.curve.handle_type_set(type=handle)
        return {'FINISHED'}


class MODPRO_OT_edit_spline(bpy.types.Operator):
    """Edit the shape's spline by hand (vertex, segment and spline levels). The shape stops being parametric"""
    bl_idname = "modpro.edit_spline"
    bl_label = "Edit Spline"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'CURVE'

    def execute(self, context):
        o = context.active_object
        o.modpro_shape.is_shape = False
        bpy.ops.object.mode_set(mode='EDIT')
        return {'FINISHED'}


class MODPRO_OT_shape_finalize(bpy.types.Operator):
    """Keep the shape as a normal mesh (it stops being editable as a shape)"""
    bl_idname = "modpro.shape_finalize"
    bl_label = "Finalize Shape"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'MESH', 'CURVE', 'FONT'} and o.modpro_shape.is_shape

    def execute(self, context):
        context.active_object.modpro_shape.is_shape = False
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Freehand combine: a History step (2D boolean of the outlines, then the part is extruded again)
# ---------------------------------------------------------------------------

BOOL_OP = 'SHAPE_BOOL'


def _bool_pts(st):
    try:
        return [Vector(p) for p in json.loads(st.data or "{}").get("pts", [])]
    except (ValueError, TypeError):
        return []


def combined_loops(obj, upto):
    """The part's outline after its base and every Freehand combine step up to index upto (None if a step of
    another kind comes before: then the outline can't be combined in 2D)."""
    from . import shapebool as SB
    h = obj.modpro_hist
    loops = mesh_loops(obj.modpro_shape)
    for j in range(upto + 1):
        st = h.steps[j]
        if not st.enabled:
            continue
        if st.op != BOOL_OP:
            return None
        pts = _bool_pts(st)
        if len(pts) >= 3:
            loops = SB.combine(loops, [pts], st.sb_mode)
    return loops


def _bool_step(bm, p):
    obj = getattr(p, "id_data", None)
    if obj is None or getattr(obj, "type", None) != 'MESH' or not obj.modpro_shape.is_shape:
        return False
    h = obj.modpro_hist
    if h.base_mesh is not None:
        return False
    try:
        ptr = p.as_pointer()
    except AttributeError:
        return False
    idx = next((i for i, st in enumerate(h.steps) if st.as_pointer() == ptr), None)
    if idx is None:
        return False
    loops = combined_loops(obj, idx)
    if not loops:
        return False
    bm.clear()
    return build_loops(bm, obj.modpro_shape, loops)


def _bool_menu(lay, context, o, i):
    h = o.modpro_hist
    if 0 <= i < len(h.steps) and h.steps[i].op == BOOL_OP:
        lay.operator("modpro.shape_edit", text="Edit Stroke", icon='CURVE_DATA').index = i


# ---------------------------------------------------------------------------
# Edit Shape: move, add and remove the outline's points (the base, or a Freehand combine step's stroke)
# ---------------------------------------------------------------------------

POINT_KINDS = {'POLY', 'LINE', 'FREEHAND'}
TO_POLY = {'RECT', 'NGON', 'STAR'}          # their corners become points (the shape turns into a Polygon)


def corner_points(sh):
    """The corners of a Rectangle / N-gon / Star, before rounding (counter-clockwise)."""
    if sh.kind == 'RECT':
        w, h = sh.width / 2, sh.height / 2
        return [Vector((-w, -h)), Vector((w, -h)), Vector((w, h)), Vector((-w, h))]
    if sh.kind == 'NGON':
        return _ring(max(sh.sides, 3), sh.radius, sh.radius)
    if sh.kind == 'STAR':
        n = max(sh.sides, 3)
        r1, r2 = sh.radius, sh.radius * sh.inner
        return [Vector((cos(pi / 2 + pi * i / n) * (r1 if i % 2 == 0 else r2),
                        sin(pi / 2 + pi * i / n) * (r1 if i % 2 == 0 else r2))) for i in range(2 * n)]
    return [Vector(p.co) for p in sh.points]


def _edit_draw(op, context):
    if op.obj is None or op.obj.name not in bpy.data.objects:
        return
    mw = op.obj.matrix_world
    pts = [mw @ Vector((p.x, p.y, 0.0)) for p in op.pts]
    if not pts:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    gpu.state.line_width_set(2.0)
    seq = pts + [pts[0]] if op.closed_loop and len(pts) > 2 else pts
    b = batch_for_shader(shader, 'LINE_STRIP', {"pos": seq})
    shader.uniform_float("color", (0.24, 0.55, 0.99, 0.9))
    b.draw(shader)
    gpu.state.point_size_set(9.0)
    b = batch_for_shader(shader, 'POINTS', {"pos": pts})
    shader.uniform_float("color", (1, 1, 1, 1))
    b.draw(shader)
    hi = op.drag if op.drag is not None else op.hover_pt
    if hi is not None and hi < len(pts):
        gpu.state.point_size_set(15.0)
        b = batch_for_shader(shader, 'POINTS', {"pos": [pts[hi]]})
        shader.uniform_float("color", BRAND)
        b.draw(shader)
    elif op.hover_edge is not None:
        gpu.state.point_size_set(11.0)
        i, t = op.hover_edge
        a, c = op.pts[i], op.pts[(i + 1) % len(op.pts)]
        q = a.lerp(c, t)
        b = batch_for_shader(shader, 'POINTS', {"pos": [mw @ Vector((q.x, q.y, 0.0))]})
        shader.uniform_float("color", (0.24, 0.55, 0.99, 0.6))
        b.draw(shader)
    gpu.state.point_size_set(1.0)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


class MODPRO_OT_shape_edit(bpy.types.Operator):
    """Edit the drawn outline: drag a point to move it, click an edge to add a point, X / Delete removes the point
    under the mouse. Enter / right-click: done · Esc: back as it was. Rectangle, N-gon and Star become a Polygon"""
    bl_idname = "modpro.shape_edit"
    bl_label = "Edit Shape"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(name="Step", default=-1, min=-1,
                       description="-1: the shape's outline · a step's number: that Freehand combine's stroke")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        if o is None or o.type not in {'MESH', 'CURVE'} or not o.modpro_shape.is_shape:
            cls.poll_message_set("Select a drawn shape (Create › Draw a shape)")
            return False
        return context.area is None or context.area.type == 'VIEW_3D'

    def _points(self):
        if self.index >= 0:
            st = self.obj.modpro_hist.steps[self.index]
            return _bool_pts(st), [0.0] * len(_bool_pts(st))
        sh = self.obj.modpro_shape
        if sh.kind in TO_POLY:
            pts = corner_points(sh)
            return pts, [0.0] * len(pts)
        return [Vector(p.co) for p in sh.points], [p.radius for p in sh.points]

    def write(self):
        """The edited points back into the shape (or its step) and the part rebuilt."""
        obj = self.obj
        if self.index >= 0:
            st = obj.modpro_hist.steps[self.index]
            st.data = json.dumps({"pts": [list(p) for p in self.pts]})
            from . import history
            history.replay(obj, check_manual=False)
            return
        sh = obj.modpro_shape
        was = sh.is_shape
        sh.is_shape = False                 # one rebuild for the whole change
        if sh.kind in TO_POLY:
            sh.kind = 'POLY'
        sh.points.clear()
        for p, r in zip(self.pts, self.radii):
            pt = sh.points.add()
            pt.co = p
            pt.radius = r
        sh.is_shape = was
        rebuild(obj)

    def invoke(self, context, event):
        self.obj = context.active_object
        sh = self.obj.modpro_shape
        if self.index >= 0:
            h = self.obj.modpro_hist
            if not (self.index < len(h.steps) and h.steps[self.index].op == BOOL_OP):
                self.report({'WARNING'}, "That step has no stroke to edit")
                return {'CANCELLED'}
        elif sh.kind not in POINT_KINDS | TO_POLY:
            self.report({'WARNING'}, f"A {sh.kind.title()} has no points to move: change its size and Segments in "
                                     f"its menu (Adjust Last Operation or its balloon)")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.pts, self.radii = self._points()
        self.orig = ([p.copy() for p in self.pts], list(self.radii), sh.kind,
                     self.obj.modpro_hist.steps[self.index].data if self.index >= 0 else None)
        self.closed_loop = self.index >= 0 or sh.kind != 'LINE' or sh.closed
        self.min_pts = 2 if (self.index < 0 and sh.kind == 'LINE') else 3
        self.drag = None
        self.hover_pt = None
        self.hover_edge = None
        self.moved = False
        self._h = bpy.types.SpaceView3D.draw_handler_add(_edit_draw, (self, context), 'WINDOW', 'POST_VIEW')
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        context.workspace.status_text_set(
            f"Edit Shape · {len(self.pts)} points · drag a point: move · click an edge: add a point · X / Delete: "
            "remove the point under the mouse · Ctrl: grid · Enter / right-click: done · Esc: cancel")

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        context.workspace.status_text_set(None)
        if context.area is not None:
            context.area.tag_redraw()

    def plane(self, context, mouse):
        region, rv3d = context.region, context.region_data
        o = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
        d = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
        inv = self.obj.matrix_world.inverted()
        lo, ld = inv @ o, inv.to_3x3() @ d
        if abs(ld.z) < 1e-9:
            return None
        p = lo + ld * (-lo.z / ld.z)
        return Vector((p.x, p.y))

    def px(self, context, p):
        return view3d_utils.location_3d_to_region_2d(context.region, context.region_data,
                                                     self.obj.matrix_world @ Vector((p.x, p.y, 0.0)))

    def pick(self, context, mouse):
        m = Vector(mouse)
        self.hover_pt, self.hover_edge = None, None
        best = 10.0
        sp = [self.px(context, p) for p in self.pts]
        for i, q in enumerate(sp):
            if q is not None and (q - m).length < best:
                best, self.hover_pt = (q - m).length, i
        if self.hover_pt is not None:
            return
        best = 8.0
        n = len(self.pts)
        for i in range(n if self.closed_loop else n - 1):
            a, b = sp[i], sp[(i + 1) % n]
            if a is None or b is None:
                continue
            ab = b - a
            if ab.length < 1e-6:
                continue
            t = max(0.0, min(1.0, (m - a).dot(ab) / ab.length_squared))
            dd = (a + ab * t - m).length
            if dd < best and 0.05 < t < 0.95:
                best, self.hover_edge = dd, (i, t)

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or \
                (event.alt and event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MOUSEMOVE'} and self.drag is None):
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
        if event.type == 'MOUSEMOVE':
            if self.drag is not None:
                p = self.plane(context, mouse)
                if p is not None:
                    if event.ctrl:
                        g = _grid_step(context)
                        p = Vector((round(p.x / g) * g, round(p.y / g) * g))
                    self.pts[self.drag] = p
                    self.moved = True
                    self.write()
            else:
                self.pick(context, mouse)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.pick(context, mouse)
            if self.hover_pt is not None:
                self.drag = self.hover_pt
            elif self.hover_edge is not None:
                i, t = self.hover_edge
                a, b = self.pts[i], self.pts[(i + 1) % len(self.pts)]
                self.pts.insert(i + 1, a.lerp(b, t))
                self.radii.insert(i + 1, 0.0)
                self.drag = i + 1
                self.moved = True
                self.write()
                self._status(context)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.drag = None
            return {'RUNNING_MODAL'}
        if event.type in {'X', 'DEL'} and event.value == 'PRESS':
            self.pick(context, mouse)
            if self.hover_pt is not None:
                if len(self.pts) > self.min_pts:
                    self.pts.pop(self.hover_pt)
                    self.radii.pop(self.hover_pt)
                    self.hover_pt = None
                    self.moved = True
                    self.write()
                    self._status(context)
                else:
                    self.report({'WARNING'}, f"A shape needs at least {self.min_pts} points")
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            return {'FINISHED'} if self.moved else {'CANCELLED'}
        if event.type == 'ESC' and event.value == 'PRESS':
            pts, radii, kind, data = self.orig
            if self.index >= 0:
                self.obj.modpro_hist.steps[self.index].data = data
                from . import history
                history.replay(self.obj, check_manual=False)
            else:
                sh = self.obj.modpro_shape
                was = sh.is_shape
                sh.is_shape = False
                sh.kind = kind
                if kind in TO_POLY:
                    sh.points.clear()
                else:
                    sh.points.clear()
                    for p, r in zip(pts, radii):
                        pt = sh.points.add()
                        pt.co, pt.radius = p, r
                sh.is_shape = was
                rebuild(self.obj)
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


def _sb_upd(self, context):
    from . import history
    history._step_upd(self, context)


from . import hsteps as _HS                     # noqa: E402

_HS.fields({"sb_mode": EnumProperty(name="Combine", default='UNION', update=_sb_upd, items=[
    ('UNION', "Add", "The stroke is added to the part"), ('SUBTRACT', "Subtract", "The stroke is cut out of the part"),
    ('INTERSECT', "Intersect", "Only where the stroke and the part overlap is kept")])})
_HS.kind(BOOL_OP, _bool_step, "Freehand Combine", "shape_free", flds=("sb_mode",), needs=None)


classes = (ModProShapePoint, ModProShape, MODPRO_OT_draw_shape, MODPRO_OT_shape_finalize, MODPRO_OT_spline_vertex,
           MODPRO_OT_edit_spline, MODPRO_OT_shape_edit)


# ---------------------------------------------------------------------------
# Tube guard: watertight caps on open curves, no self-intersecting helix tubes
# ---------------------------------------------------------------------------

WELD_CAPS = "MK Weld Caps"
ALLOW_OVERLAP = "mk_tube_allow_overlap"     # object custom property: the user wants the thick tube anyway


def helix_pitch(obj):
    sh = getattr(obj, "modpro_shape", None)
    if sh is None or not sh.is_shape or sh.kind != 'HELIX' or sh.turns <= 0:
        return None
    return abs(sh.helix_height) / sh.turns


def tube_guard(obj):
    """Keep a curve tube clean. Open splines with filled caps get a Weld modifier (Blender's cap fans are not joined
    to the tube, so the mesh had doubled verts and open borders). On a helix a tube radius over half the pitch makes
    the coils cut through each other: clamp it (unless the object has the custom property mk_tube_allow_overlap)
    and return a warning."""
    if obj is None or obj.type != 'CURVE':
        return ""
    cu = obj.data
    msg = ""
    pitch = helix_pitch(obj)
    if pitch is not None and cu.bevel_depth > pitch / 2 + 1e-9:
        if obj.get(ALLOW_OVERLAP):
            msg = (f"Tube radius {cu.bevel_depth:.3g} is over half the helix pitch ({pitch / 2:.3g}): "
                   f"the coils intersect")
        else:
            lim = pitch / 2 * 0.98
            msg = (f"Tube radius clamped to {lim:.3g} (half the helix pitch): a thicker tube makes the coils cut "
                   f"through each other. Set the object property '{ALLOW_OVERLAP}' to allow it")
            cu.bevel_depth = lim
    want = cu.bevel_depth > 0 and cu.use_fill_caps and any(not sp.use_cyclic_u for sp in cu.splines)
    m = obj.modifiers.get(WELD_CAPS)
    if want:
        if m is None:
            m = obj.modifiers.new(WELD_CAPS, 'WELD')
            m.show_expanded = False
            if len(obj.modifiers) > 1:
                obj.modifiers.move(len(obj.modifiers) - 1, 0)
        thr = max(cu.bevel_depth * 1e-3, 1e-6)
        if abs(m.merge_threshold - thr) > thr * 1e-3:
            m.merge_threshold = thr
    elif m is not None:
        obj.modifiers.remove(m)
    return msg


_guard_busy = False


@bpy.app.handlers.persistent
def _tube_guard_handler(scene, depsgraph):
    global _guard_busy
    if _guard_busy:
        return
    _guard_busy = True
    try:
        for u in depsgraph.updates:
            ob = u.id
            if not isinstance(ob, bpy.types.Object) or ob.type != 'CURVE' or not u.is_updated_geometry:
                continue
            ob = ob.original
            cu = ob.data
            if cu.bevel_depth <= 0 and ob.modifiers.get(WELD_CAPS) is None:
                continue
            msg = tube_guard(ob)
            if msg and ob.get("_mk_tube_msg") != msg:
                ob["_mk_tube_msg"] = msg
                print("Mako Mesh:", msg)
                try:
                    from .panel import toast
                    toast(msg)
                except Exception:
                    pass
    finally:
        _guard_busy = False


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_shape = PointerProperty(type=ModProShape)
    from . import history
    if _bool_menu not in history.MENU_HOOKS:
        history.MENU_HOOKS.append(_bool_menu)
    if _tube_guard_handler not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_tube_guard_handler)


def unregister():
    from . import history
    if _bool_menu in history.MENU_HOOKS:
        history.MENU_HOOKS.remove(_bool_menu)
    if _tube_guard_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_tube_guard_handler)
    del bpy.types.Object.modpro_shape
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
