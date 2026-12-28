# Mako Mesh — Draw Shape: a polygon, rectangle or circle drawn on a surface becomes a part or a cut
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Draw Shape: draw a polygon, rectangle or circle right on a surface (or the ground) and get a solid part or a cut.

The shape stays procedural: depth, direction, rounded corners, sides and size can be changed afterwards.
The drawing plane is the surface you click first (its normal is the shape's Z)."""

from math import atan2, cos, pi, radians, sin, tan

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


def outline_loops(sh):
    """-> (loops, closed). loops: 2D lists (outer first, counter-clockwise; holes clockwise).
    The helix comes back as one 3D list (x, y, z)."""
    k = sh.kind
    if k in {'POLY', 'RECT', 'CIRCLE'}:
        return [outline(sh)], True
    if k == 'NGON':
        pts = _ring(max(sh.sides, 3), sh.radius, sh.radius)
        return [rounded(pts, sh.corner, sh.corner_segments, None, getattr(sh, "corner_g2", False))], True
    if k == 'ELLIPSE':
        return [_ring(max(sh.sides, 8), sh.width / 2, sh.height / 2)], True
    if k == 'STAR':
        n = max(sh.sides, 3)
        r1, r2 = sh.radius, sh.radius * sh.inner
        pts = [Vector((cos(pi / 2 + pi * i / n) * (r1 if i % 2 == 0 else r2),
                       sin(pi / 2 + pi * i / n) * (r1 if i % 2 == 0 else r2))) for i in range(2 * n)]
        return [rounded(pts, sh.corner, sh.corner_segments, None, getattr(sh, "corner_g2", False))], True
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
        return [_ring(max(sh.sides, 4), sh.radius, sh.radius, sh.angle_from, sh.angle_to, closed=False)], False
    if k == 'LINE':
        return [[Vector(p.co) for p in sh.points]], False
    if k == 'HELIX':
        n = max(sh.sides, 6)
        steps = max(int(n * sh.turns), 2)
        pts = [Vector((cos(2 * pi * i / n) * sh.radius, sin(2 * pi * i / n) * sh.radius,
                       sh.helix_height * i / steps)) for i in range(steps + 1)]
        return [pts], False
    if k == 'FREEHAND':
        pts = clean2([Vector(p.co) for p in sh.points])
        if len(pts) >= 3 and area2(pts) < 0:
            pts.reverse()
        return [pts], True
    return [[]], True


def build(bm, sh):
    loops, closed = outline_loops(sh)
    if not closed or not loops or len(loops[0]) < 3:
        return False
    if len(loops) > 1:
        return _build_ring(bm, sh, loops[0], loops[1])
    pts = loops[0]
    d, o = sh.depth, sh.offset
    if sh.direction == 'UP':            # overlap goes into the surface it grows from
        z0, z1 = -o, d
    elif sh.direction == 'DOWN':        # overlap sticks out of the surface it cuts
        z0, z1 = -d, o
    else:
        z0, z1 = -d / 2 - o, d / 2 + o
    bottom = [bm.verts.new((p.x, p.y, z0)) for p in pts]
    top = [bm.verts.new((p.x, p.y, z1)) for p in pts]
    bm.faces.new(list(reversed(bottom)))
    bm.faces.new(top)
    n = len(pts)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((bottom[i], bottom[j], top[j], top[i]))
    bm.normal_update()
    # sharp outline, smooth fillets
    for e in bm.edges:
        if len(e.link_faces) == 2 and e.calc_face_angle(0) > radians(35):
            e.smooth = False
    for f in bm.faces:
        f.smooth = abs(f.normal.z) < 0.5 and sh.corner > 0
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
    bm = bmesh.new()
    build(bm, sh)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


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
               depth=None, center=None, output='MESH', extra=None, radii=None):
    """Create the shape object. pts2d are in the frame's XY. action SOLID or CUT (uses Cuts → operation).
    output MESH (a solid) or CURVE (a parametric spline, e.g. for Sweep). extra: more shape settings."""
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
        hs_tools.apply_cut_mode(context, target, obj, ui.cut_operation, ui.cut_gap)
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


def _draw(op, context):
    loops = op.preview()
    if loops and not isinstance(loops[0], list):
        loops = [loops]
    if op.mode == 'FREEHAND' or (op.mode in {'POLY', 'LINE'} and len(op.pts) < 2):
        loops = loops[:1]
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    for k, loop in enumerate(loops):
        pts = [op.to_world(p) for p in loop]
        if not pts:
            continue
        _draw_loop(op, shader, pts, closed=op.mode not in OPEN_KINDS and op.mode != 'FREEHAND'
                   and (op.mode != 'POLY' or len(op.pts) >= 2), dots=k == 0)


def _draw_loop(op, shader, pts, closed, dots):
    if not pts:
        return
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    gpu.state.line_width_set(3.0)
    seq = pts + [pts[0]] if closed and len(pts) > 2 else pts
    if len(seq) > 1:
        b = batch_for_shader(shader, 'LINE_STRIP', {"pos": seq})
        shader.uniform_float("color", (1.0, 0.55, 0.1, 0.95) if op.action == 'CUT' else (0.24, 0.55, 0.99, 0.95))
        b.draw(shader)
    if not dots:
        return
    gpu.state.point_size_set(9.0)
    b = batch_for_shader(shader, 'POINTS', {"pos": [op.to_world(p) for p in op.pts] or pts[:1]})
    shader.uniform_float("color", (1, 1, 1, 1))
    b.draw(shader)
    gpu.state.point_size_set(1.0)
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


class MODPRO_OT_draw_shape(bpy.types.Operator):
    """Draw a shape on a surface or the ground. P Polygon · R Rectangle · C Circle · N NGon · E Ellipse · S Star ·
D Donut · G Egg · A Arc · L Line · H Helix · F Freehand · T Text. O: solid / curve · X: solid / cut · M: mirror ·
type numbers for exact sizes (Enter) · Ctrl grid · Shift 15° / square · Backspace undo · Enter / right-click finish"""
    bl_idname = "modpro.draw_shape"
    bl_label = "Draw Shape"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Shape", default='POLY', items=SHAPE_KINDS)
    action: EnumProperty(name="Result", default='SOLID', items=[
        ('SOLID', "Solid", "A new part"), ('CUT', "Cut", "Cut the surface you drew on (uses Cuts → operation)")])
    output: EnumProperty(name="Output", default='MESH', items=[
        ('MESH', "Solid", "An extruded part (or cutter)"), ('CURVE', "Curve", "A parametric spline (for Sweep, Lathe…)")])

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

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

    # ---- what the shape would be with the points so far (+ hover)
    def settings(self, final=False):
        pts = list(self.pts)
        h = None if final else self.hover
        m = self.mode
        if m in MULTI:
            seq = pts + ([h] if h is not None else [])
            rad = list(self.radii[:len(pts)]) + ([0.0] if h is not None else [])
            if self.mirror and len(seq) >= 2:
                x0 = seq[0].x
                seq = seq + [Vector((2 * x0 - p.x, p.y)) for p in reversed(seq[1:])]
                rad = rad + list(reversed(rad[1:]))
            return _Tmp(m, points=[_P(p, r) for p, r in zip(seq, rad)]), None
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
            return _Tmp(m, width=max(abs(b.x - a.x), 1e-6), height=max(abs(b.y - a.y), 1e-6)), (a + b) / 2
        if m in CENTER_EDGE:
            r = max((b - pts[0]).length, 1e-6)
            kw = {"radius": r}
            if m == 'HELIX':
                kw["helix_height"] = r * 2
            return _Tmp(m, **kw), pts[0]
        if m == 'ARC':
            c = pts[0]
            st = pts[1] if len(pts) > 1 else h
            en = pts[2] if len(pts) > 2 else (h if len(pts) > 1 else None)
            r = max((st - c).length, 1e-6)
            a0 = atan2(st.y - c.y, st.x - c.x)
            a1 = a0 + pi if en is None else atan2(en.y - c.y, en.x - c.x)
            while a1 <= a0:
                a1 += 2 * pi
            return _Tmp(m, radius=r, angle_from=a0, angle_to=a1), c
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
        if self.mode in OPEN_KINDS:
            self.output = 'CURVE'
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw, (self, context), 'WINDOW', 'POST_VIEW')
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        label = dict((k, n) for k, n, _d in SHAPE_KINDS)[self.mode]
        extra = f" · typed: {self.typed}" if self.typed else ""
        mir = " · Mirror" if self.mirror else ""
        context.workspace.status_text_set(
            f"Draw Shape [{label} · {'Curve' if self.output == 'CURVE' else self.action.title()}{mir}]{extra} · "
            "P R C N E S D G A L H F T: shape · O: solid/curve · X: cut · M: mirror · numbers + Enter: exact size · "
            "Click: corner · Click and drag: round corner (G2) · "
            "Ctrl grid · Shift 15°/square · Backspace undo · Enter/Right-click finish · Esc cancel")

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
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
        if m == 'TEXT':
            if not self.pts:
                return {'CANCELLED'}
            make_shape(context, self.frame, 'TEXT', radius=default_depth(context) * 2, center=self.pts[0],
                       output=out, extra={"text": "Text"})
            return {'FINISHED'}
        sh, c = self.settings(final=True)
        if sh is None:
            return {'CANCELLED'}
        if m in MULTI or m == 'FREEHAND':
            pts = [p.co for p in sh.points]
            if m == 'FREEHAND':
                span = max(((p - pts[0]).length for p in pts), default=0.0)
                pts = rdp(pts, max(span * 0.004, 1e-5))
            need = 2 if m == 'LINE' else 3
            if len(pts) < need:
                return {'CANCELLED'}
            radii = [p.radius for p in sh.points] if m == 'POLY' else None
            make_shape(context, self.frame, m, pts, action=self.action, target=tgt, output=out, radii=radii)
            return {'FINISHED'}
        extra = {k: getattr(sh, k) for k in ("sides", "inner", "angle_from", "angle_to", "turns", "helix_height")}
        make_shape(context, self.frame, m, width=sh.width, height=sh.height, radius=sh.radius, action=self.action,
                   target=tgt, center=c, output=out, extra=extra)
        return {'FINISHED'}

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
            return True
        if self.mode in MULTI:
            dirn = d.normalized() if d.length > 1e-9 else Vector((1, 0))
            if len(vals) > 1:              # length, angle (degrees)
                a = radians(vals[1] / _unit_factor(context))
                dirn = Vector((cos(a), sin(a)))
            self.pts.append(base + dirn * vals[0])
            return True
        return False

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        mouse = (event.mouse_region_x, event.mouse_region_y)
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
            if self.mode in OPEN_KINDS:
                self.output = 'CURVE'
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
                if self.drawing and self.hover is not None:
                    if not self.stroke or (self.hover - self.stroke[-1]).length > 1e-6:
                        self.stroke.append(self.hover.copy())
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.drawing:
            self.drawing = False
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
                if event.ctrl:
                    g = _grid_step(context)
                    self.frame.translation = Vector([round(c / g) * g for c in loc])
            else:
                p = self.plane_point(context, mouse)
                if p is None:
                    return {'RUNNING_MODAL'}
                p = self.snap(context, event, p)
                if self.mode == 'POLY' and len(self.pts) >= 3:
                    first = view3d_utils.location_3d_to_region_2d(context.region, context.region_data,
                                                                  self.to_world(self.pts[0]))
                    if first is not None and (first - Vector(mouse)).length < 12:
                        return self._finish(context)
            if self.mode == 'FREEHAND':
                self.drawing = True
                self.stroke = [p.copy()]
                return {'RUNNING_MODAL'}
            self.pts.append(p)
            self.radii.append(0.0)
            if self.mode == 'POLY':
                self.rounding = len(self.pts) - 1
                self.press_mouse = tuple(mouse)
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
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'ESC' and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type in {'RET', 'NUMPAD_ENTER', 'RIGHTMOUSE', 'SPACE'} and event.value == 'PRESS':
            return self._finish(context)
        return {'RUNNING_MODAL'}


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


classes = (ModProShapePoint, ModProShape, MODPRO_OT_draw_shape, MODPRO_OT_shape_finalize, MODPRO_OT_spline_vertex,
           MODPRO_OT_edit_spline)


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
    if _tube_guard_handler not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_tube_guard_handler)


def unregister():
    if _tube_guard_handler in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_tube_guard_handler)
    del bpy.types.Object.modpro_shape
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
