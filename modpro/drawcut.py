# Mako Mesh — Draw Cutter: draw a boolean cutter on the surface under the mouse
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Draw Cutter: draw a boolean cutter right on the surface under the mouse.

Hover a part: the face under the mouse gives the drawing plane (its normal, its longest edge as the X axis, a grid
that starts at that edge). Draw a Box (drag), a Circle (drag the radius, wheel = sides), a Polygon (clicks) or a
Lasso (freehand), then pull the depth with the mouse and click. The boolean result is live the whole time.

Keys while drawing (the shared modal keys, modalkeys.KEYS): Shift = square / 15° steps (depth: fine), Ctrl = snap
(to a point of the part — corner, edge middle, face centre — within 12 px, shown as dots; else to the grid; [ ] =
grid size), Tab or B/C/P/L = shape, M or 1-6 = mode (Cut / Slice / Union / Inset / Intersect / Make), T = through all,
W = typed depth in % of the wall, wheel = bevel segments (circle: sides), Ctrl+wheel = bevel width, Shift+wheel =
inset thickness, X / Y / Z = mirror on the part's axes, A / Shift+A = array, V = keep the cutter shown, H = hide the
key help, type numbers = size / depth (Tab = next field, Enter = done), Backspace = undo a point / a digit, right
click or Ctrl+Z = one step back, Esc = cancel (nothing is left behind: preview cutter, selection, mode, header).
Alt + mouse, the middle mouse and the numpad pass through to the view.

Make draws a new part (no boolean); Intersect keeps only what is inside the shape. Repeat Cut (Alt+Shift+R) stamps
the last shape again under the mouse with all its options.

The cutter is a regular Mako cutter (hs_tools: tagged, wire, parented to the part, Cut modifier first in the stack),
hidden when done, and keeps everything it was drawn with (``mako_drawcut`` on the cutter) so Adjust Draw Cutter can
change its depth, bevel, mirror and array later.
"""

import json
from math import atan2, cos, floor, log10, pi, sin

import bmesh
import bpy
from bpy.props import (BoolProperty, BoolVectorProperty, CollectionProperty, EnumProperty, FloatProperty,
                       FloatVectorProperty, IntProperty)
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

SHAPES = [('BOX', "Box", "Drag a rectangle (Shift = square)"),
          ('CIRCLE', "Circle", "Drag from the center out (wheel = sides)"),
          ('POLY', "Polygon", "Click the corners; click the first one or press Enter to close"),
          ('LASSO', "Lasso", "Draw a closed freehand shape")]
MODES = [('CUT', "Cut", "Subtract the shape from the part"),
         ('SLICE', "Slice", "Cut, and keep the cut-out piece as its own part"),
         ('UNION', "Union", "Add the shape to the part (pulled out of the surface)"),
         ('INSET', "Inset", "Cut a channel that follows the outline (a panel groove): the middle stays"),
         ('INTERSECT', "Intersect", "Keep only the part of the part inside the shape"),
         ('MAKE', "Make", "Make the shape as a new part of its own (no boolean)")]
SHAPE_KEYS = {'B': 'BOX', 'C': 'CIRCLE', 'P': 'POLY', 'L': 'LASSO'}
MODE_KEYS = {'ONE': 'CUT', 'TWO': 'SLICE', 'THREE': 'UNION', 'FOUR': 'INSET', 'FIVE': 'INTERSECT', 'SIX': 'MAKE'}
LAST = {}                    # the last finished cut's params (Repeat Cut)
SNAP_PX = 12
DIGITS = {'ZERO': "0", 'ONE': "1", 'TWO': "2", 'THREE': "3", 'FOUR': "4", 'FIVE': "5", 'SIX': "6",
          'SEVEN': "7", 'EIGHT': "8", 'NINE': "9", 'PERIOD': "."}
DC_KEY = "mako_drawcut"
BEV, ARR, MIR = "DC Bevel", "DC Array", "DC Mirror"


# ---------------------------------------------------------------------------
# geometry helpers (pure)
# ---------------------------------------------------------------------------

def nice_step(x):
    """1, 2 or 5 x 10^k closest below x."""
    if x <= 0:
        return 0.1
    k = floor(log10(x))
    base = 10 ** k
    for m in (5, 2, 1):
        if m * base <= x:
            return m * base
    return base


def area2(pts):
    n = len(pts)
    return 0.5 * sum(pts[i].x * pts[(i + 1) % n].y - pts[(i + 1) % n].x * pts[i].y for i in range(n))


def ccw(pts):
    pts = [Vector((p[0], p[1])) for p in pts]
    if len(pts) >= 3 and area2(pts) < 0:
        pts.reverse()
    return pts


def dedupe(pts, eps):
    out = []
    for p in pts:
        if not out or (p - out[-1]).length > eps:
            out.append(p)
    while len(out) > 2 and (out[0] - out[-1]).length <= eps:
        out.pop()
    return out


def box_outline(a, b):
    a, b = Vector(a), Vector(b)
    return ccw([(a.x, a.y), (b.x, a.y), (b.x, b.y), (a.x, b.y)])


def circle_outline(c, r, sides):
    c = Vector(c)
    return [c + Vector((cos(2 * pi * k / sides), sin(2 * pi * k / sides))) * r for k in range(sides)]


def offset_inward(pts, t):
    """CCW outline moved inward by t (mitred, the mitre capped at 4 t)."""
    n = len(pts)
    out = []
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        d1 = (p1 - p0).normalized()
        d2 = (p2 - p1).normalized()
        n1 = Vector((-d1.y, d1.x))
        n2 = Vector((-d2.y, d2.x))
        m = n1 + n2
        if m.length < 1e-9:
            m = n1
        m.normalize()
        k = max(m.dot(n1), 0.25)
        out.append(p1 + m * (t / k))
    return out


def min_extent(pts):
    xs = [p.x for p in pts]
    ys = [p.y for p in pts]
    return max(min(max(xs) - min(xs), max(ys) - min(ys)), 1e-6)


def snap_angle(prev, p, step=pi / 12):
    d = p - prev
    if d.length < 1e-12:
        return p
    a = round(atan2(d.y, d.x) / step) * step
    return prev + Vector((cos(a), sin(a))) * d.length


def frame_matrix(o, u, n):
    n = n.normalized()
    u = (u - n * u.dot(n)).normalized()
    v = n.cross(u)
    m = Matrix((u, v, n)).transposed().to_4x4()
    m.translation = o
    return m


# ---------------------------------------------------------------------------
# the part under the mouse
# ---------------------------------------------------------------------------

def is_cutter(o):
    from .hs_tools import CUTTER_TAG
    return o.get(CUTTER_TAG) is not None


def candidates(context):
    sel = [o for o in context.selected_objects if o.type == 'MESH' and not is_cutter(o) and o.visible_get()]
    a = context.active_object
    if a is not None and a.type == 'MESH' and not is_cutter(a) and a not in sel and a.visible_get():
        sel.append(a)
    if sel:
        return sel
    return [o for o in context.visible_objects if o.type == 'MESH' and not is_cutter(o)]


def ray_hit(context, objs, origin, direction):
    """(object, world point, world normal facing the ray, polygon index) of the closest hit, else None."""
    dg = context.evaluated_depsgraph_get()
    best = None
    for o in objs:
        oe = o.evaluated_get(dg)
        mw = oe.matrix_world
        try:
            inv = mw.inverted()
        except ValueError:
            continue
        lo = inv @ origin
        ld = (inv.to_3x3() @ direction)
        if ld.length < 1e-12:
            continue
        ok, loc, nrm, idx = oe.ray_cast(lo, ld.normalized())
        if not ok:
            continue
        w = mw @ loc
        d = (w - origin).length
        if best is None or d < best[4]:
            n = (inv.transposed().to_3x3() @ nrm).normalized()
            if n.dot(direction) > 0:
                n = -n
            best = (o, w, n, idx, d)
    return best[:4] if best else None


def face_axis(context, obj, index, n):
    """World direction of the hit face's longest edge (the drawing X axis) and its start (grid origin)."""
    dg = context.evaluated_depsgraph_get()
    oe = obj.evaluated_get(dg)
    me = oe.data
    mw = oe.matrix_world
    try:
        poly = me.polygons[index]
    except (IndexError, TypeError):
        return None, None
    vs = [mw @ me.vertices[i].co for i in poly.vertices]
    best, bl, start = None, -1.0, None
    for i in range(len(vs)):
        e = vs[(i + 1) % len(vs)] - vs[i]
        e = e - n * e.dot(n)
        if e.length > bl + 1e-9:
            best, bl, start = e, e.length, vs[i]
    if best is None or bl < 1e-9:
        return None, None
    return best.normalized(), start


def fallback_frame(context, target, rv3d):
    """No face under the mouse: the part's local plane that faces the view most, through its middle."""
    mw = target.matrix_world
    bb = [mw @ Vector(c) for c in target.bound_box]
    c = sum(bb, Vector()) / 8
    view = rv3d.view_rotation @ Vector((0, 0, 1))
    axes = [mw.col[i].xyz.normalized() for i in range(3)]
    k = max(range(3), key=lambda i: abs(axes[i].dot(view)))
    n = axes[k] if axes[k].dot(view) > 0 else -axes[k]
    u = axes[(k + 1) % 3]
    # the plane goes through the top of the box along n
    top = max((p - c).dot(n) for p in bb)
    return frame_matrix(c + n * top, u, n)


class TargetInfo:
    """What the cutter needs to know about the part (before it is cut): its points (for through-all) and a BVH of
    its surface (for the height of the surface over the drawn footprint)."""

    def __init__(self, context, target):
        dg = context.evaluated_depsgraph_get()
        oe = target.evaluated_get(dg)
        self.mw = oe.matrix_world.copy()
        me = oe.to_mesh()
        try:
            self.pts = [self.mw @ v.co for v in me.vertices]
            bm = bmesh.new()
            bm.from_mesh(me)
            bm.transform(self.mw)
            self.bvh = BVHTree.FromBMesh(bm)
            self.face_pts = [[v.co.copy() for v in f.verts] for f in bm.faces]   # for the stamp's own ray
            # snap points: corners, edge middles, face centres (capped so huge meshes stay fast)
            from mathutils import kdtree
            sp = [v.co.copy() for v in bm.verts]
            sp += [(e.verts[0].co + e.verts[1].co) / 2 for e in bm.edges]
            sp += [f.calc_center_median() for f in bm.faces]
            sp = sp[:300000]
            self.snap_pts = sp
            self.kd = kdtree.KDTree(max(len(sp), 1))
            for i, q in enumerate(sp):
                self.kd.insert(q, i)
            self.kd.balance()
            bm.free()
        finally:
            oe.to_mesh_clear()
        if self.pts:
            lo = Vector([min(p[i] for p in self.pts) for i in range(3)])
            hi = Vector([max(p[i] for p in self.pts) for i in range(3)])
            self.size = max((hi - lo).length, 1e-4)
        else:
            self.size = 1.0

    def hit(self, origin, direction):
        """(world point, normal facing the ray, face index) on the part as it was before this session's preview cut,
        else None."""
        loc, nrm, idx, _d = self.bvh.ray_cast(origin, direction)
        if loc is None:
            return None
        n = nrm.normalized()
        if n.dot(direction) > 0:
            n = -n
        return loc, n, idx

    def axis(self, idx, n):
        """The face's longest edge (projected on its plane), as in face_axis()."""
        try:
            vs = self.face_pts[idx]
        except (IndexError, TypeError, AttributeError):
            return None
        best, bl = None, -1.0
        for i in range(len(vs)):
            e = vs[(i + 1) % len(vs)] - vs[i]
            e = e - n * e.dot(n)
            if e.length > bl + 1e-9:
                best, bl = e, e.length
        return best.normalized() if best is not None and bl > 1e-9 else None

    def wall(self, frame, pts2):
        """Thickness of the part under the footprint's middle (along the plane normal), or 0 when it can't be
        measured (nothing behind the surface)."""
        if not pts2:
            return 0.0
        o = frame.translation
        u, v, n = (frame.col[i].xyz for i in range(3))
        c = sum(pts2, Vector((0, 0))) / len(pts2)
        top, _d = self.span(frame)
        start = o + u * c.x + v * c.y + n * (top + self.size * 0.01)
        hit = self.bvh.ray_cast(start, -n, top + self.size * 3)
        if hit[0] is None:
            return 0.0
        eps = self.size * 1e-5
        back = self.bvh.ray_cast(hit[0] - n * eps, -n, self.size * 3)
        return (back[0] - hit[0]).length if back[0] is not None else 0.0

    def span(self, frame):
        """(highest above, deepest below) the plane, of the whole part (>= 0)."""
        o = frame.translation
        n = frame.col[2].xyz
        if not self.pts:
            return 0.0, 1.0
        hs = [(p - o).dot(n) for p in self.pts]
        return max(max(hs), 0.0), max(-min(hs), 0.0)

    def surface(self, frame, pts2):
        """(max, min) height of the part's surface over the footprint (outline + some inside points)."""
        o = frame.translation
        u, v, n = (frame.col[i].xyz for i in range(3))
        top, _deep = self.span(frame)
        far = top + self.size
        samples = list(pts2)
        if pts2:
            c = sum(pts2, Vector((0, 0))) / len(pts2)
            samples.append(c)
            samples += [c.lerp(p, 0.5) for p in pts2[:: max(1, len(pts2) // 12)]]
        hs = []
        for p in samples:
            start = o + u * p.x + v * p.y + n * far
            hit = self.bvh.ray_cast(start, -n, far + self.size * 2)
            if hit[0] is not None:
                hs.append((hit[0] - o).dot(n))
        if not hs:
            return 0.0, 0.0
        return max(hs), min(hs)


# ---------------------------------------------------------------------------
# building the cutter
# ---------------------------------------------------------------------------

def default_params():
    return dict(shape='BOX', mode='CUT', pts=[], circle=None, sides=32, depth=0.2, through=False,
                bevel_w=0.0, bevel_seg=0, inset=0.0, mirror=[False, False, False], array_n=1, array_gap=0.5,
                frame=[list(r) for r in Matrix.Identity(4)])


def outline_of(p):
    if p['shape'] == 'CIRCLE' and p.get('circle'):
        cx, cy, r = p['circle']
        return circle_outline((cx, cy), r, max(3, int(p['sides'])))
    return ccw(p['pts'])


def z_range(p, info, frame, pts2):
    """(bottom, top) of the cutter in the plane frame."""
    size = info.size
    m = max(size * 0.01, 1e-4)
    above, below = info.span(frame)
    if p['mode'] in {'UNION', 'MAKE'}:
        s_hi, s_lo = info.surface(frame, pts2)
        bot = min(s_lo, 0.0) - m
        top = max(p['depth'], bot + m)
        return bot, top
    if p['through']:
        return -(below + m), above + m
    s_hi, _s_lo = info.surface(frame, pts2)
    top = max(s_hi, 0.0) + m
    bot = -max(p['depth'], 1e-5)
    return bot, top


def _uv_name(target):
    uv = target.data.uv_layers.active if target is not None and target.type == 'MESH' else None
    return uv.name if uv is not None else "UVMap"


def fill_mesh(me, outer, zb, zt, inner=None, bevel=False, uv_name="UVMap"):
    """A closed prism (or a ring prism when inner is given) in the plane frame. Vertical edges carry bevel weight 1
    when bevel is on. Planar UVs (caps: x/y, walls: length around/z) so cut walls get sensible UVs."""
    bm = bmesh.new()
    bw = bm.edges.layers.float.new("bevel_weight_edge")
    uvl = bm.loops.layers.uv.new(uv_name)
    size = max(max(max(p.x for p in outer) - min(p.x for p in outer), max(p.y for p in outer) -
                   min(p.y for p in outer)), 1e-6)

    def ring(pts):
        b = [bm.verts.new((p.x, p.y, zb)) for p in pts]
        t = [bm.verts.new((p.x, p.y, zt)) for p in pts]
        return b, t

    ob, ot = ring(outer)
    n = len(outer)
    walls = []
    for i in range(n):
        j = (i + 1) % n
        walls.append((bm.faces.new((ob[i], ob[j], ot[j], ot[i])), i, outer))
    if inner is None:
        bm.faces.new(list(reversed(ob)))
        bm.faces.new(ot)
    else:
        ib, it = ring(inner)
        for i in range(n):
            j = (i + 1) % n
            walls.append((bm.faces.new((ib[j], ib[i], it[i], it[j])), i, inner))
            bm.faces.new((ob[i], ib[i], ib[j], ob[j])[::-1])
            bm.faces.new((ot[i], ot[j], it[j], it[i]))
    bm.edges.ensure_lookup_table()
    for e in bm.edges:
        a, b = e.verts
        vertical = abs(a.co.x - b.co.x) < 1e-12 and abs(a.co.y - b.co.y) < 1e-12
        e[bw] = 1.0 if (bevel and vertical) else 0.0
    # UVs
    wall_faces = {f for f, _i, _o in walls}
    perim = {}
    for f, i, pts in walls:
        key = id(pts)
        if key not in perim:
            acc, s = [0.0], 0.0
            for k in range(len(pts)):
                s += (pts[(k + 1) % len(pts)] - pts[k]).length
                acc.append(s)
            perim[key] = acc
        acc = perim[key]
        for loop in f.loops:
            co = loop.vert.co
            k = i if (Vector((co.x, co.y)) - pts[i]).length < 1e-9 else i + 1
            loop[uvl].uv = (acc[k] / size, (co.z - zb) / size)
    for f in bm.faces:
        if f in wall_faces:
            continue
        for loop in f.loops:
            loop[uvl].uv = (loop.vert.co.x / size, loop.vert.co.y / size)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    me.update()


def sync_modifiers(cutter, target, p, outer):
    """Bevel (vertical edges), Array (along the drawing X) and Mirror (the part's axes) on the cutter."""
    want_bev = p['bevel_seg'] > 0 and p['bevel_w'] > 0 and p['shape'] != 'CIRCLE'
    m = cutter.modifiers.get(BEV)
    if want_bev:
        if m is None:
            m = cutter.modifiers.new(BEV, 'BEVEL')
        m.limit_method = 'WEIGHT'
        m.affect = 'EDGES'
        m.width = min(p['bevel_w'], min_extent(outer) * 0.5)
        m.segments = int(p['bevel_seg'])
        m.use_clamp_overlap = True
        m.profile = 0.5
    elif m is not None:
        cutter.modifiers.remove(m)
    m = cutter.modifiers.get(ARR)
    if p['array_n'] > 1:
        if m is None:
            m = cutter.modifiers.new(ARR, 'ARRAY')
        m.count = int(p['array_n'])
        m.use_relative_offset = True
        m.relative_offset_displace = (1.0 + p['array_gap'], 0.0, 0.0)
        m.use_merge_vertices = False
    elif m is not None:
        cutter.modifiers.remove(m)
    m = cutter.modifiers.get(MIR)
    if any(p['mirror']):
        if m is None:
            m = cutter.modifiers.new(MIR, 'MIRROR')
        m.use_axis = tuple(bool(x) for x in p['mirror'])
        m.mirror_object = target
        m.use_mirror_merge = False
        m.use_bisect_axis = (False, False, False)
    elif m is not None:
        cutter.modifiers.remove(m)
    order = [n for n in (BEV, ARR, MIR) if cutter.modifiers.get(n) is not None]
    for i, n in enumerate(order):
        k = cutter.modifiers.find(n)
        if k != i:
            cutter.modifiers.move(k, i)


def build(cutter, target, p, info):
    """(Re)make the cutter mesh and modifiers from the params. Returns False when the shape has no area."""
    frame = Matrix([list(r) for r in p['frame']])
    outer = dedupe(outline_of(p), max(info.size * 1e-6, 1e-9))
    if len(outer) < 3 or abs(area2(outer)) < (info.size * 1e-4) ** 2:
        return False
    zb, zt = z_range(p, info, frame, outer)
    inner = None
    if p['mode'] == 'INSET':
        t = p['inset'] if p['inset'] > 0 else min_extent(outer) * 0.1
        t = min(t, min_extent(outer) * 0.45)
        inner = offset_inward(outer, t)
    fill_mesh(cutter.data, outer, zb, zt, inner, bevel=p['bevel_seg'] > 0 and p['bevel_w'] > 0,
              uv_name=_uv_name(target))
    if cutter.parent is None:
        cutter.matrix_world = frame
    sync_modifiers(cutter, target, p, outer)
    return True


def boolean_op(mode):
    return {'UNION': 'UNION', 'INTERSECT': 'INTERSECT'}.get(mode, 'DIFFERENCE')


def style_made(obj):
    """A Make shape is a regular part: solid, rendered, casts shadows."""
    obj.display_type = 'TEXTURED'
    obj.hide_render = False
    obj.visible_shadow = True
    obj.name = obj.name.replace("Draw Cutter", "Shape")


def cut_modifier(target, cutter):
    from .hs_tools import cut_mods
    for m, c, _op in cut_mods(target):
        if c is cutter:
            return m
    return None


def set_operation(target, cutter, op):
    m = cut_modifier(target, cutter)
    if m is None:
        return
    if m.type == 'BOOLEAN':
        if m.operation != op:
            m.operation = op
    else:
        boo = m.node_group.nodes.get("Boolean") if m.node_group else None
        if boo is not None and boo.operation != op:   # a seam cut: rebuild it with the new operation
            from . import hs_tools as HS
            idx = list(target.modifiers).index(m)
            g = m.node_group
            was = (m.name, m.show_viewport, m.show_render, m.show_in_editmode, boo.solver)
            target.modifiers.remove(m)
            if g is not None and g.users == 0:
                bpy.data.node_groups.remove(g)
            m = HS._seam_mod(target, cutter, op)
            m.name, m.show_viewport, m.show_render, m.show_in_editmode, m.node_group.nodes["Boolean"].solver = was
            HS.set_boolean_flags(m, target, cutter)
            target.modifiers.move(len(target.modifiers) - 1, idx)


def tune_boolean(target, cutter, p):
    """Self Intersection when the cutter overlaps itself (mirror / array copies, or a lasso that crosses itself), Hole
    Tolerant on an open part; for plain cuts and seam cuts alike."""
    from . import hs_tools as HS
    m = cut_modifier(target, cutter)
    if m is None:
        return
    HS.set_boolean_flags(m, target, cutter)
    if m.type == 'BOOLEAN' and m.solver == 'EXACT' and (any(p['mirror']) or p['array_n'] > 1):
        m.use_self = True


def new_cutter(context, target, name="Draw Cutter"):
    me = bpy.data.meshes.new(name)
    cutter = bpy.data.objects.new(name, me)
    for coll in (target.users_collection or [context.collection]):
        coll.objects.link(cutter)
    cutter.display_type = 'WIRE'
    cutter.hide_render = True
    cutter.visible_shadow = False
    return cutter


def attach(context, target, cutter, p):
    """Make it a Mako cutter of the part: tag, wire, parent, the Cut modifier first in the stack."""
    from . import hs_tools as HS
    HS._style_cutter(cutter, target)
    HS._cut_warnings.clear()
    HS._add_boolean(target, cutter, boolean_op(p['mode']))
    tune_boolean(target, cutter, p)


def store(cutter, p):
    cutter[DC_KEY] = json.dumps(p)


def params_of(cutter):
    try:
        p = json.loads(cutter.get(DC_KEY, ""))
    except (TypeError, ValueError):
        return None
    d = default_params()
    d.update(p)
    return d


def remove_cutter(cutter):
    """Take a cutter out of every part that uses it, then delete it (and its mesh)."""
    if cutter is None:
        return
    from .hs_tools import cut_mods
    for o in bpy.data.objects:
        if o.type != 'MESH':
            continue
        for m, c, _op in list(cut_mods(o)):
            if c is cutter:
                g = m.node_group if m.type == 'NODES' else None
                o.modifiers.remove(m)
                if g is not None and g.users == 0:
                    bpy.data.node_groups.remove(g)
    me = cutter.data
    bpy.data.objects.remove(cutter)
    if me is not None and me.users == 0:
        bpy.data.meshes.remove(me)


def make_slice(context, target, cutter):
    from . import hs_tools as HS
    piece = HS._duplicate_part(context, target, "Slice")
    HS._add_boolean(piece, cutter, 'INTERSECT')
    return piece


# ---------------------------------------------------------------------------
# the interactive session (no Blender operator inside: tests drive it with plain events)
# ---------------------------------------------------------------------------

class Session:
    """State of one Draw Cutter run. ``handle(context, event)`` returns 'RUN', 'PASS', 'DONE' or 'CANCEL'."""

    def __init__(self, context, region, rv3d, settings=None):
        self.region, self.rv3d = region, rv3d
        self.p = default_params()
        if settings:
            self.p.update(settings)
        self.stage = 'HOVER'            # HOVER -> DRAW -> DEPTH ; DRAW_EDIT after a step back
        self.target = None
        self.info = None
        self.frame = None
        self.grid0 = Vector((0, 0))
        self.grid = 0.1
        self.cutter = None
        self.mouse = Vector((0, 0))
        self.a = None                   # first corner / center (plane coords)
        self.b = None
        self.poly = []                  # polygon / lasso points (plane coords)
        self.dragging = False
        self.typed = ""
        self.field = 0                  # typed field: 0 = width / radius, 1 = height
        self.typed_vals = {}
        self.depth_ref = None
        self.hide = True
        self.snap = False
        self.square = False
        self.note = ""
        self.depth_set = False
        self.fine = False
        self.wall_pct = False           # W: typed depth = % of the wall
        self.show_help = True
        self.snap_pt = None             # the part point Ctrl snapped to (plane coords), for the dots
        self.stamp = None               # Repeat Cut: the shape (centred) to stamp under the mouse
        self.piece = None
        self.made = None
        self.objs = candidates(context)
        self.start_active = context.view_layer.objects.active
        self.start_sel = [o.name for o in context.selected_objects]

    # ---- view helpers
    def ray(self, x, y):
        co = Vector((x, y))
        return (view3d_utils.region_2d_to_origin_3d(self.region, self.rv3d, co),
                view3d_utils.region_2d_to_vector_3d(self.region, self.rv3d, co).normalized())

    def to2d(self, w):
        return view3d_utils.location_3d_to_region_2d(self.region, self.rv3d, w)

    def plane_point(self, x, y):
        """Mouse -> plane coords (None when the ray misses the plane)."""
        o, d = self.ray(x, y)
        n = self.frame.col[2].xyz
        org = self.frame.translation
        den = d.dot(n)
        if abs(den) < 1e-9:
            return None
        t = (org - o).dot(n) / den
        w = o + d * t
        q = w - org
        return Vector((q.dot(self.frame.col[0].xyz), q.dot(self.frame.col[1].xyz)))

    def world(self, p2, z=0.0):
        f = self.frame
        return f.translation + f.col[0].xyz * p2.x + f.col[1].xyz * p2.y + f.col[2].xyz * z

    def px_size(self):
        """World units per pixel on the plane at its origin."""
        org = self.frame.translation
        a = self.to2d(org)
        if a is None:
            return self.info.size / 500 if self.info else 0.01
        b = view3d_utils.region_2d_to_location_3d(self.region, self.rv3d, a + Vector((1, 0)), org)
        return max((b - org).length, 1e-7)

    def geo_snap(self, p2):
        """The part point (corner, edge middle, face centre) within SNAP_PX of p2 on screen, in plane coords; only
        points on or near the drawing plane count."""
        info = self.info
        if info is None or not getattr(info, "snap_pts", None) or self.frame is None:
            return None
        w = self.world(p2)
        r = self.px_size() * SNAP_PX * 1.5
        n = self.frame.col[2].xyz
        tol = max(info.size * 0.02, r)
        m2 = self.to2d(w)
        best, bd = None, SNAP_PX
        for co, _i, _d in info.kd.find_range(w, r + tol):
            if abs((co - self.frame.translation).dot(n)) > tol:
                continue
            s2 = self.to2d(co)
            if s2 is None or m2 is None:
                continue
            d = (s2 - m2).length
            if d <= bd:
                q = co - self.frame.translation
                best, bd = Vector((q.dot(self.frame.col[0].xyz), q.dot(self.frame.col[1].xyz))), d
        return best

    def snapped(self, p2):
        if not self.snap or p2 is None:
            self.snap_pt = None
            return p2
        gs = self.geo_snap(p2)
        self.snap_pt = gs
        if gs is not None:
            return gs
        g = self.grid
        q = p2 - self.grid0
        return Vector((round(q.x / g) * g, round(q.y / g) * g)) + self.grid0

    # ---- picking the plane
    def pick(self, context, x, y):
        o, d = self.ray(x, y)
        hit = ray_hit(context, self.objs, o, d)
        if hit is None:
            if self.target is None:
                act = context.active_object
                tgt = act if act is not None and act in self.objs else (self.objs[0] if self.objs else None)
                if tgt is None:
                    return False
                self._set_target(context, tgt)
                self.frame = fallback_frame(context, tgt, self.rv3d)
                self._grid_from(None)
            return True
        obj, w, n, idx = hit
        if obj is not self.target:
            self._set_target(context, obj)
        u, start = face_axis(context, obj, idx, n)
        if u is None:
            u = n.orthogonal()
            start = w
        self.frame = frame_matrix(w, u, n)
        self._grid_from(start)
        return True

    def _set_target(self, context, obj):
        self.target = obj
        self.info = TargetInfo(context, obj)
        if not self.depth_set:
            self.p['depth'] = max(self.info.size * 0.08, 1e-4)

    def _grid_from(self, start):
        if start is not None:
            q = start - self.frame.translation
            self.grid0 = Vector((q.dot(self.frame.col[0].xyz), q.dot(self.frame.col[1].xyz)))
        else:
            self.grid0 = Vector((0, 0))
        if not getattr(self, "grid_user", False):
            self.grid = nice_step(self.info.size / 16) if self.info else 0.1

    # ---- the outline being drawn
    def outline(self):
        sh = self.p['shape']
        if sh in {'BOX', 'CIRCLE'}:
            if self.a is None or self.b is None:
                return []
            a, b = self.a, self.b
            if sh == 'BOX':
                d = b - a
                if self.square:
                    s = max(abs(d.x), abs(d.y))
                    b = a + Vector((s if d.x >= 0 else -s, s if d.y >= 0 else -s))
                return box_outline(a, b)
            return circle_outline(a, (b - a).length, max(3, int(self.p['sides'])))
        pts = list(self.poly)
        if sh == 'POLY' and self.stage == 'DRAW' and self.cur is not None:
            pts = pts + [self.cur]
        return pts

    cur = None

    def _commit_shape(self):
        """Write the outline into the params (plane coords)."""
        sh = self.p['shape']
        if sh == 'CIRCLE' and self.a is not None and self.b is not None:
            self.p['circle'] = [self.a.x, self.a.y, (self.b - self.a).length]
            self.p['pts'] = []
        else:
            pts = self.outline()
            if sh == 'LASSO':
                pts = self._clean_lasso(pts)
            self.p['pts'] = [[q.x, q.y] for q in pts]
            self.p['circle'] = None
        self.p['frame'] = [list(r) for r in self.frame]

    def _clean_lasso(self, pts):
        from . import instantcut as IC
        if len(pts) < 3:
            return pts
        eps = self.px_size() * 4
        pts = dedupe([Vector(p) for p in pts], eps)
        loops = [l for l in IC.untangle(pts) if len(l) >= 3]
        if not loops:
            return []
        best = max(loops, key=lambda l: abs(IC.area_2d(l)))
        if len(loops) > 1:
            self.note = f"the lasso crossed itself: kept the largest of {len(loops)} loops"
        return best

    # ---- live preview
    def update(self, context):
        if self.frame is None or self.target is None:
            return
        if self.stage != 'STAMP':
            self._commit_shape()
        ok = len(outline_of(self.p)) >= 3
        make = self.p['mode'] == 'MAKE'
        if ok:
            if self.cutter is None:
                self.cutter = new_cutter(context, self.target)
            if self.cutter.parent is None:
                self.cutter.matrix_world = Matrix([list(r) for r in self.p['frame']])
            ok = build(self.cutter, self.target, self.p, self.info)
            m = cut_modifier(self.target, self.cutter)
            if make:
                if m is not None:
                    self.target.modifiers.remove(m)
                self.cutter.display_type = 'SOLID'
            else:
                self.cutter.display_type = 'WIRE'
                if ok and m is None:
                    from . import hs_tools as HS
                    HS._cut_warnings.clear()
                    HS._add_boolean(self.target, self.cutter, boolean_op(self.p['mode']))
                set_operation(self.target, self.cutter, boolean_op(self.p['mode']))
                tune_boolean(self.target, self.cutter, self.p)
        if self.cutter is not None:
            m = cut_modifier(self.target, self.cutter)
            if m is not None:
                m.show_viewport = bool(ok)
        try:
            self.region.tag_redraw()
        except Exception:
            pass

    def drop_preview(self):
        if self.cutter is not None:
            remove_cutter(self.cutter)
            self.cutter = None

    # ---- events
    def handle(self, context, ev):
        t, v = ev.type, ev.value
        if t in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM', 'NDOF_MOTION'} or t.startswith('NDOF') or \
                (t.startswith('NUMPAD_') and t not in {'NUMPAD_ENTER'}):
            return 'PASS'
        if ev.alt and t not in {'TIMER'}:
            return 'PASS'                     # Alt + mouse: industry-standard navigation
        self.snap = bool(ev.ctrl)
        self.square = bool(ev.shift)
        x, y = ev.mouse_region_x, ev.mouse_region_y
        if self.stage == 'DEPTH' and bool(ev.shift) != self.fine and t in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE',
                                                                              'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.fine = bool(ev.shift)        # Shift: fine depth from here on (no jump)
            self.depth_ref = (Vector((x, y)), self.p['depth'])
        if t == 'MOUSEMOVE' or t == 'INBETWEEN_MOUSEMOVE':
            return self._move(context, x, y)
        if v == 'PRESS' and t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return self._wheel(context, t == 'WHEELUPMOUSE', ev)
        if t == 'LEFTMOUSE':
            return self._lmb(context, v, x, y, ev)
        if v != 'PRESS':
            return 'RUN'
        if t == 'ESC':
            return 'CANCEL'
        if t == 'RIGHTMOUSE' or (t == 'Z' and ev.ctrl):
            return self._back(context)
        if t in DIGITS and (self.stage in {'DRAW', 'DEPTH', 'DRAW_EDIT'} or self.typed) and not ev.ctrl:
            if not (t in MODE_KEYS and self.stage == 'HOVER'):
                self.typed += DIGITS[t]
                return 'RUN'
        if t == 'BACK_SPACE':
            if self.typed:
                self.typed = self.typed[:-1]
            elif self.p['shape'] == 'POLY' and self.stage == 'DRAW' and self.poly:
                self.poly.pop()
                self.update(context)
            return 'RUN'
        if t in {'RET', 'NUMPAD_ENTER', 'SPACE'}:
            return self._enter(context)
        if t == 'TAB':
            if self.typed:
                self._apply_typed(context, advance=False)
                return 'RUN'
            if self.stage == 'HOVER':
                order = [s[0] for s in SHAPES]
                self.p['shape'] = order[(order.index(self.p['shape']) + 1) % len(order)]
            return 'RUN'
        if t in SHAPE_KEYS and self.stage == 'HOVER':
            self.p['shape'] = SHAPE_KEYS[t]
            return 'RUN'
        if t in MODE_KEYS or t == 'M':
            order = [m[0] for m in MODES]
            self.p['mode'] = MODE_KEYS.get(t) or order[(order.index(self.p['mode']) + 1) % len(order)]
            self.update(context)
            return 'RUN'
        if t == 'T':
            self.p['through'] = not self.p['through']
            self.update(context)
            return 'RUN'
        if t in {'X', 'Y', 'Z'}:
            k = 'XYZ'.index(t)
            self.p['mirror'][k] = not self.p['mirror'][k]
            self.update(context)
            return 'RUN'
        if t == 'A':
            self.p['array_n'] = max(1, self.p['array_n'] + (-1 if ev.shift else 1))
            self.update(context)
            return 'RUN'
        if t == 'V':
            self.hide = not self.hide
            return 'RUN'
        if t == 'H':
            self.show_help = not self.show_help
            return 'RUN'
        if t == 'W':
            self.wall_pct = not self.wall_pct
            return 'RUN'
        if t in {'LEFT_BRACKET', 'RIGHT_BRACKET'}:
            self.grid_user = True
            self.grid = self.grid * (2.0 if t == 'RIGHT_BRACKET' else 0.5)
            return 'RUN'
        return 'RUN'

    def _move(self, context, x, y):
        self.mouse = Vector((x, y))
        if self.stage == 'HOVER':
            self.pick(context, x, y)
            if self.snap and self.frame is not None:
                self.snapped(self.plane_point(x, y))
            else:
                self.snap_pt = None
            return 'RUN'
        if self.stage == 'STAMP':
            return self._stamp_move(context, x, y)
        if self.stage in {'DRAW', 'DRAW_EDIT'}:
            p = self.plane_point(x, y)
            if p is None:
                return 'RUN'
            sh = self.p['shape']
            if sh in {'BOX', 'CIRCLE'}:
                if self.a is not None and (self.dragging or self.stage == 'DRAW_EDIT' or self.clickclick):
                    self.b = self._snap_b(p)
                    self.update(context)
            elif sh == 'POLY':
                q = self.snapped(p)
                if self.square and self.poly:
                    q = snap_angle(self.poly[-1], q)
                self.cur = q
                self.update(context)
            elif sh == 'LASSO' and self.dragging:
                if not self.poly or (p - self.poly[-1]).length > self.px_size() * 3:
                    self.poly.append(p)
                    self.update(context)
            return 'RUN'
        if self.stage == 'DEPTH':
            self.p['depth'] = self._depth_from_mouse(x, y)
            if self.p['through'] and self.p['mode'] != 'UNION':
                pass
            self.update(context)
        return 'RUN'

    clickclick = False

    def _snap_b(self, p):
        if self.p['shape'] == 'CIRCLE' and self.snap:
            r = (p - self.a).length
            r = max(round(r / self.grid) * self.grid, self.grid)
            d = p - self.a
            return self.a + (d.normalized() if d.length > 1e-12 else Vector((1, 0))) * r
        return self.snapped(p)

    def _depth_from_mouse(self, x, y):
        ref = self.depth_ref
        org = self.frame.translation
        n = self.frame.col[2].xyz
        L = self.info.size * 0.25
        a = self.to2d(org)
        b = self.to2d(org + n * L)
        mv = Vector((x, y)) - ref[0]
        if a is not None and b is not None and (b - a).length > 6:
            s = (b - a)
            k = s.length / L                         # pixels per world unit along the normal
            along = mv.dot(s.normalized()) / k       # + = out of the surface
        else:
            along = -mv.y * self.px_size()          # looking down the normal: drag down = deeper
        if self.fine:
            along *= 0.1
        d = ref[1] + (along if self.p['mode'] in {'UNION', 'MAKE'} else -along)
        if self.snap:
            wall = self.wall()
            if self.wall_pct and wall > 0:
                step = wall * 0.1
                d = max(round(d / step) * step, step)
            else:
                d = max(round(d / self.grid) * self.grid, self.grid)
        return max(d, self.info.size * 1e-4)

    def _wheel(self, context, up, ev):
        if self.stage == 'HOVER':
            return 'PASS'
        f = 1 if up else -1
        if ev.ctrl:
            base = self.p['bevel_w'] or self._extent() * 0.1
            self.p['bevel_w'] = max(base * (1.25 if up else 0.8), 1e-5)
            if self.p['bevel_seg'] == 0:
                self.p['bevel_seg'] = 1
        elif ev.shift:
            base = self.p['inset'] or self._extent() * 0.1
            self.p['inset'] = max(base * (1.25 if up else 0.8), 1e-5)
        elif self.p['shape'] == 'CIRCLE':
            self.p['sides'] = max(3, min(256, self.p['sides'] + f * (4 if self.p['sides'] >= 16 else 1)))
        else:
            self.p['bevel_seg'] = max(0, min(32, self.p['bevel_seg'] + f))
            if self.p['bevel_seg'] and not self.p['bevel_w']:
                self.p['bevel_w'] = self._extent() * 0.1
        self.update(context)
        return 'RUN'

    def wall(self):
        """The part's thickness under the shape (0 = unknown)."""
        if self.info is None or self.frame is None:
            return 0.0
        pts = outline_of(self.p) if (self.p['pts'] or self.p.get('circle')) else []
        if len(pts) < 3:
            m = self.plane_point(self.mouse.x, self.mouse.y)
            pts = [m] if m is not None else []
        key = (tuple(round(c, 6) for c in self.frame.translation), len(pts),
               tuple(round(c, 5) for c in (sum(pts, Vector((0, 0))) / len(pts))) if pts else ())
        if getattr(self, "_wall_key", None) != key:
            self._wall_key = key
            self._wall = self.info.wall(self.frame, pts)
        return self._wall

    # ---- Repeat Cut: stamp the last shape under the mouse
    def start_stamp(self, context, x, y, last):
        """Take the last cut's params; the shape is re-centred so it follows the mouse."""
        q = dict(last)
        if q.get('shape') == 'CIRCLE' and q.get('circle'):
            q['circle'] = [0.0, 0.0, q['circle'][2]]
            q['pts'] = []
        else:
            pts = [Vector(c) for c in q.get('pts', [])]
            if len(pts) < 3:
                return False
            c = sum(pts, Vector((0, 0))) / len(pts)
            q['pts'] = [[a.x - c.x, a.y - c.y] for a in pts]
        if q.get('mode') == 'SLICE':
            pass
        self.p.update(q)
        self.depth_set = True
        self.stamp = True
        self.stage = 'STAMP'
        self.mouse = Vector((x, y))
        self._stamp_move(context, x, y)
        return True

    def _stamp_move(self, context, x, y):
        """The stamp follows the surface under the mouse. The current part is hit on its geometry from before the
        preview (else the ray would land in the preview's own pocket and the stamp would chase itself)."""
        o, d = self.ray(x, y)
        own = self.info.hit(o, d) if self.info is not None and self.target is not None else None
        others = [x_ for x_ in self.objs if x_ is not self.target]
        hit = ray_hit(context, others, o, d) if others else None
        if own is not None and (hit is None or (own[0] - o).length <= (hit[1] - o).length):
            obj, (w, n, idx) = self.target, own
            u = self.info.axis(idx, n)
        elif hit is not None:
            obj, w, n, idx = hit
            if self.cutter is not None:
                self.drop_preview()
            self._set_target(context, obj)
            u, _start = face_axis(context, obj, idx, n)
        else:
            return 'RUN'
        if u is None:
            u = n.orthogonal()
        self.frame = frame_matrix(w, u, n)
        self.p['frame'] = [list(r) for r in self.frame]
        if self.snap:
            gs = self.geo_snap(Vector((0, 0)))
            self.snap_pt = gs
            if gs is not None:                    # Ctrl: centre the stamp on a point of the part
                self.frame = frame_matrix(self.world(gs), u, n)
                self.p['frame'] = [list(r) for r in self.frame]
        if self.cutter is not None and self.cutter.parent is None:
            self.cutter.matrix_world = self.frame
        self.update(context)
        return 'RUN'

    def _extent(self):
        pts = outline_of(self.p)
        return min_extent(pts) if len(pts) >= 3 else (self.info.size * 0.1 if self.info else 0.1)

    def _lmb(self, context, v, x, y, ev):
        sh = self.p['shape']
        if self.stage == 'STAMP':
            if v == 'PRESS' and self.cutter is not None and self.frame is not None:
                return 'DONE'
            return 'RUN'
        if self.stage == 'HOVER' and v == 'PRESS':
            if self.frame is None and not self.pick(context, x, y):
                return 'RUN'
            if self.frame is None:
                return 'RUN'
            p = self.plane_point(x, y)
            if p is None:
                return 'RUN'
            p = self.snapped(p)
            self.stage = 'DRAW'
            self.dragging = True
            self.press_px = Vector((x, y))
            if sh in {'BOX', 'CIRCLE'}:
                self.a, self.b = p, p.copy()
            elif sh == 'POLY':
                self.poly = [p]
                self.cur = p
            else:
                self.poly = [p]
            return 'RUN'
        if self.stage in {'DRAW', 'DRAW_EDIT'}:
            if sh in {'BOX', 'CIRCLE'}:
                if v == 'RELEASE' and self.dragging:
                    self.dragging = False
                    if (Vector((x, y)) - self.press_px).length < 4 and self.stage == 'DRAW':
                        self.clickclick = True        # a click without a drag: the next click sets the corner
                        return 'RUN'
                    return self._to_depth(context, x, y)
                if v == 'PRESS' and (self.clickclick or self.stage == 'DRAW_EDIT'):
                    p = self.plane_point(x, y)
                    if p is not None:
                        self.b = self._snap_b(p)
                    self.clickclick = False
                    return self._to_depth(context, x, y)
                return 'RUN'
            if sh == 'POLY' and v == 'PRESS':
                p = self.plane_point(x, y)
                if p is None:
                    return 'RUN'
                q = self.snapped(p)
                if self.square and self.poly:
                    q = snap_angle(self.poly[-1], q)
                first = self.to2d(self.world(self.poly[0])) if self.poly else None
                if len(self.poly) >= 3 and first is not None and (Vector((x, y)) - first).length < 12:
                    self.cur = None
                    return self._to_depth(context, x, y)
                if not self.poly or (q - self.poly[-1]).length > self.px_size() * 2:
                    self.poly.append(q)
                self.cur = q
                self.update(context)
                return 'RUN'
            if sh == 'LASSO' and v == 'RELEASE' and self.dragging:
                self.dragging = False
                if len(self.poly) < 3:
                    return self._back(context)
                return self._to_depth(context, x, y)
            return 'RUN'
        if self.stage == 'DEPTH' and v == 'PRESS':
            return 'DONE'
        return 'RUN'

    def _to_depth(self, context, x, y):
        self.cur = None
        self.update(context)
        pts = outline_of(self.p)
        if len(pts) < 3 or abs(area2(dedupe(pts, 1e-12))) < (self.info.size * 1e-4) ** 2:
            self.note = "the shape has no area: draw a bigger one"
            return self._back(context)
        self.stage = 'DEPTH'
        self.depth_ref = (Vector((x, y)), self.p['depth'])
        self.update(context)
        return 'RUN'

    def _back(self, context):
        """Right click: one step back."""
        sh = self.p['shape']
        if self.stage == 'STAMP':
            return 'CANCEL'
        if self.stage == 'DEPTH':
            if sh == 'LASSO':
                return self._reset(context)
            self.stage = 'DRAW_EDIT' if sh in {'BOX', 'CIRCLE'} else 'DRAW'
            self.typed = ""
            return 'RUN'
        if self.stage in {'DRAW', 'DRAW_EDIT'}:
            if sh == 'POLY' and len(self.poly) > 1:
                self.poly.pop()
                self.update(context)
                return 'RUN'
            return self._reset(context)
        return 'CANCEL'

    def _reset(self, context):
        self.drop_preview()
        self.stage = 'HOVER'
        self.a = self.b = self.cur = None
        self.poly = []
        self.dragging = self.clickclick = False
        self.typed = ""
        self.field = 0
        self.typed_vals = {}
        return 'RUN'

    def _enter(self, context):
        if self.typed:
            return self._apply_typed(context, advance=True)
        if self.stage == 'DRAW' and self.p['shape'] in {'POLY', 'LASSO'} and len(self.poly) >= 3:
            self.cur = None
            return self._to_depth(context, self.mouse.x, self.mouse.y)
        if self.stage in {'DRAW', 'DRAW_EDIT'} and self.a is not None and self.b is not None:
            return self._to_depth(context, self.mouse.x, self.mouse.y)
        if self.stage in {'DEPTH', 'STAMP'} and self.cutter is not None:
            return 'DONE'
        return 'RUN'

    def _apply_typed(self, context, advance):
        try:
            val = float(self.typed)
        except ValueError:
            self.typed = ""
            return 'RUN'
        self.typed = ""
        if val <= 0:
            return 'RUN'
        if self.stage in {'DEPTH', 'STAMP'}:
            wall = self.wall()
            self.p['depth'] = val * wall / 100.0 if (self.wall_pct and wall > 0) else val
            self.p['through'] = False
            self.depth_set = True
            self.update(context)
            return 'DONE' if advance and self.stage == 'DEPTH' else 'RUN'
        sh = self.p['shape']
        if self.stage == 'HOVER' or self.a is None:
            return 'RUN'
        if sh == 'CIRCLE':
            d = (self.b - self.a) if self.b is not None else Vector((1, 0))
            if d.length < 1e-12:
                d = Vector((1, 0))
            self.b = self.a + d.normalized() * val
            self.update(context)
            return self._to_depth(context, self.mouse.x, self.mouse.y) if advance else 'RUN'
        if sh == 'BOX':
            self.typed_vals[self.field] = val
            w = self.typed_vals.get(0)
            h = self.typed_vals.get(1, w)
            d = (self.b - self.a) if self.b is not None else Vector((1, 1))
            sx = -1 if d.x < 0 else 1
            sy = -1 if d.y < 0 else 1
            self.b = self.a + Vector((sx * w, sy * h))
            self.dragging = False
            self.update(context)
            if advance or self.field == 1:
                self.field = 0
                return self._to_depth(context, self.mouse.x, self.mouse.y)
            self.field = 1
            return 'RUN'
        return 'RUN'

    # ---- end
    def finish(self, context):
        """Keep the cutter: it becomes a regular Mako cutter of the part (hidden unless H). Returns the cutter."""
        if self.cutter is None or self.target is None:
            return None
        c, tgt = self.cutter, self.target
        LAST.clear()
        LAST.update(json.loads(json.dumps(self.p)))
        if self.p['mode'] == 'MAKE':
            m = cut_modifier(tgt, c)
            if m is not None:
                tgt.modifiers.remove(m)
            style_made(c)
            store(c, self.p)
            self.cutter = None
            for o in context.selected_objects:
                o.select_set(False)
            c.select_set(True)
            context.view_layer.objects.active = c
            self.made = c
            return c
        m = cut_modifier(tgt, c)
        if m is not None:
            m.show_viewport = True
        from . import hs_tools as HS
        HS._style_cutter(c, tgt)
        store(c, self.p)
        piece = make_slice(context, tgt, c) if self.p['mode'] == 'SLICE' else None
        if self.hide:
            c.hide_set(True)
        self.cutter = None
        for o in context.selected_objects:
            o.select_set(False)
        tgt.select_set(True)
        context.view_layer.objects.active = tgt
        self.piece = piece
        return c

    def cancel(self, context):
        self.drop_preview()
        try:
            for o in context.selected_objects:
                o.select_set(False)
            for n in self.start_sel:
                o = bpy.data.objects.get(n)
                if o is not None:
                    o.select_set(True)
            context.view_layer.objects.active = self.start_active
        except Exception:
            pass

    # ---- HUD text
    def hud_rows(self):
        from .modalkeys import unit
        p = self.p
        names = dict((k, n) for k, n, _d in SHAPES)
        modes = dict((k, n) for k, n, _d in MODES)
        pts = outline_of(p) if (p['pts'] or p.get('circle')) else []
        rows = [("Shape · Mode", f"{names[p['shape']]} · {modes[p['mode']]}")]
        if pts and len(pts) >= 3:
            xs = [q.x for q in pts]
            ys = [q.y for q in pts]
            if p['shape'] == 'CIRCLE' and p.get('circle'):
                rows.append(("Radius", f"{unit(p['circle'][2])}  ·  {p['sides']} sides"))
            else:
                rows.append(("Size", f"{unit(max(xs) - min(xs))} × {unit(max(ys) - min(ys))}"))
        wall = self.wall() if self.stage in {'DEPTH', 'STAMP'} else 0.0
        if p['through'] and p['mode'] not in {'UNION', 'MAKE'}:
            dep = "through all"
        else:
            dep = unit(p['depth'])
            if wall > 0 and p['mode'] not in {'UNION', 'MAKE'}:
                dep += f"  ·  {100 * p['depth'] / wall:.0f}% of wall"
        if self.fine and self.stage == 'DEPTH':
            dep += "  (fine)"
        rows.append(("Height" if p['mode'] in {'UNION', 'MAKE'} else "Depth", dep))
        rows.append(("Bevel", f"{p['bevel_seg']} segments · {unit(p['bevel_w'])}" if p['bevel_seg'] else "off"))
        if p['mode'] == 'INSET':
            rows.append(("Inset", unit(p['inset']) if p['inset'] else "auto (10%)"))
        mir = " ".join(a for a, on in zip("XYZ", p['mirror']) if on)
        if mir or p['array_n'] > 1:
            rows.append(("Mirror · Array", f"{mir or 'none'} · {p['array_n']} copies"))
        snap = ""
        if self.snap:
            snap = "  (on a point)" if self.snap_pt is not None else "  (snapping)"
        rows.append(("Grid", unit(self.grid) + snap))
        if self.typed:
            rows.append(("Typed", self.typed + ("% of wall" if self.wall_pct and self.stage in {'DEPTH', 'STAMP'}
                                                else "") + "_"))
        return rows

    def legend(self):
        """[(keys, what)] for the HUD legend: everything that works now (wrapped, never cut)."""
        if self.stage == 'HOVER':
            return [("LMB drag", "draw"), ("Tab / B C P L", "shape"), ("M / 1-6", "mode"),
                    ("Ctrl", "snap point / grid"), ("[ ]", "grid size"), ("Alt / MMB", "navigate"), ("H", "help"),
                    ("Esc", "cancel")]
        if self.stage == 'STAMP':
            return [("LMB", "stamp"), ("Ctrl", "on a point"), ("0-9 Enter", "depth"), ("W", "% of wall"),
                    ("Wheel", "bevel"), ("X Y Z", "mirror"), ("A", "array"), ("M", "mode"), ("H", "help"),
                    ("RMB / Esc", "cancel")]
        if self.stage == 'DEPTH':
            return [("Move", "depth"), ("Shift", "fine"), ("Ctrl", "snap"), ("0-9 Enter", "type depth"),
                    ("W", "typed = % of wall"), ("T", "through"), ("Wheel", "bevel segments"),
                    ("Ctrl+Wheel", "bevel width"), ("X Y Z", "mirror"), ("A / Shift+A", "array"),
                    ("V", "keep cutter shown"), ("LMB / Enter", "done"), ("RMB", "back"), ("H", "help"),
                    ("Esc", "cancel")]
        return [("Shift", "square / 15°"), ("Ctrl", "snap point / grid"), ("0-9 Tab Enter", "type size"),
                ("Backspace", "undo point"), ("Wheel", "bevel / sides"), ("RMB", "back"), ("H", "help"),
                ("Esc", "cancel")]

    def hint(self):
        return " · ".join(f"{k} {v}" for k, v in self.legend())


# ---------------------------------------------------------------------------
# drawing (outline + grid in the view, a HUD card in A2 tokens)
# ---------------------------------------------------------------------------

def _lines(sh, coords, color, width=2.0):
    import gpu
    from gpu_extras.batch import batch_for_shader
    if len(coords) < 2:
        return
    sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    sh.uniform_float("lineWidth", width)
    sh.uniform_float("color", color)
    batch_for_shader(sh, 'LINES', {"pos": coords}).draw(sh)


def draw_view(sess):
    """POST_VIEW: the outline on the plane and, while snapping, the grid around the mouse."""
    if sess is None or sess.frame is None:
        return
    import gpu
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    try:
        if sess.snap or sess.stage == 'HOVER':
            m = sess.plane_point(sess.mouse.x, sess.mouse.y)
            if m is not None:
                g = sess.grid
                c = sess.snapped(m) if sess.snap else m
                k = 6
                segs = []
                for i in range(-k, k + 1):
                    x0 = round((c.x - sess.grid0.x) / g) * g + sess.grid0.x + i * g
                    y0 = round((c.y - sess.grid0.y) / g) * g + sess.grid0.y + i * g
                    segs += [sess.world(Vector((x0, c.y - k * g))), sess.world(Vector((x0, c.y + k * g)))]
                    segs += [sess.world(Vector((c.x - k * g, y0))), sess.world(Vector((c.x + k * g, y0)))]
                _lines(sh, [tuple(p) for p in segs], (1, 1, 1, 0.12 if sess.snap else 0.05), 1.0)
        if sess.snap and sess.info is not None and getattr(sess.info, "kd", None) is not None:
            _snap_dots(sess)
        pts = sess.outline() if sess.stage not in {'DEPTH', 'STAMP'} else outline_of(sess.p)
        if len(pts) >= 2:
            loop = [sess.world(p) for p in pts]
            segs = []
            closed = sess.p['shape'] != 'POLY' or sess.stage in {'DEPTH', 'STAMP'}
            n = len(loop)
            for i in range(n if closed else n - 1):
                segs += [tuple(loop[i]), tuple(loop[(i + 1) % n])]
            col = {'UNION': (0.24, 0.48, 1.0, 0.95), 'MAKE': (0.36, 0.86, 0.5, 0.95),
                   'INTERSECT': (0.75, 0.45, 1.0, 0.95)}.get(sess.p['mode'], (1.0, 0.36, 0.28, 0.95))
            _lines(sh, segs, col, 2.0)
    finally:
        gpu.state.blend_set('NONE')


def snap_candidates(sess, radius_px=60, limit=400):
    """Part points near the mouse that Ctrl can snap to: [(world point, is the chosen one)]."""
    if sess.frame is None or sess.info is None:
        return []
    m = sess.plane_point(sess.mouse.x, sess.mouse.y)
    if m is None:
        return []
    w = sess.world(m)
    r = sess.px_size() * radius_px
    n = sess.frame.col[2].xyz
    tol = max(sess.info.size * 0.02, sess.px_size() * SNAP_PX * 1.5)
    out = []
    f = sess.frame
    eps = max(sess.info.size * 1e-6, 1e-9)
    for co, _i, _d in sess.info.kd.find_range(w, r + tol)[:limit]:
        q = co - f.translation
        if abs(q.dot(n)) > tol:
            continue
        q2 = Vector((q.dot(f.col[0].xyz), q.dot(f.col[1].xyz)))
        out.append((co, sess.snap_pt is not None and (q2 - sess.snap_pt).length < eps))
    return out


def _snap_dots(sess):
    import gpu
    from gpu_extras.batch import batch_for_shader
    pts = snap_candidates(sess)
    if not pts:
        return
    sh = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
    gpu.state.point_size_set(5.0)
    sh.uniform_float("color", (1, 1, 1, 0.55))
    batch_for_shader(sh, 'POINTS', {"pos": [tuple(p) for p, on in pts if not on]}).draw(sh)
    hot = [tuple(p) for p, on in pts if on]
    if hot:
        gpu.state.point_size_set(10.0)
        sh.uniform_float("color", (0.24, 0.48, 1.0, 1.0))
        batch_for_shader(sh, 'POINTS', {"pos": hot}).draw(sh)
    gpu.state.point_size_set(1.0)


def draw_hud(sess):
    """POST_PIXEL: the shared modal HUD card (modalkeys): values with units, and a key legend that wraps."""
    if sess is None:
        return
    from . import modalkeys as MK
    stage = {'HOVER': "pick a face", 'DRAW': "drawing", 'DRAW_EDIT': "reshape", 'DEPTH': "depth",
             'STAMP': "repeat"}[sess.stage]
    title = "Repeat Cut" if sess.stage == 'STAMP' else ("Draw Shape" if sess.p['mode'] == 'MAKE' else "Draw Cutter")
    return MK.draw_card(sess.region, sess.mouse, title, stage, sess.hud_rows(), sess.legend(), sess.show_help,
                        sess.note)


# ---------------------------------------------------------------------------
# operators
# ---------------------------------------------------------------------------

class MODPRO_PG_dc_point(bpy.types.PropertyGroup):
    co: FloatVectorProperty(size=2)


def _view(context):
    from .instantcut import _view as v
    return v(context)


class _DrawCutterBase:

    shape: EnumProperty(name="Shape", items=SHAPES, default='BOX')
    mode: EnumProperty(name="Mode", items=MODES, default='CUT')
    depth: FloatProperty(name="Depth", default=0.2, min=1e-5, subtype='DISTANCE', precision=4,
                         description="How deep the cut goes (Union: how high it stands) from the face")
    through: BoolProperty(name="Through All", default=False, description="Cut through the whole part")
    sides: IntProperty(name="Circle Sides", default=32, min=3, max=256)
    bevel_segments: IntProperty(name="Bevel Segments", default=0, min=0, max=32,
                                description="Round the cutter's corners (0 = sharp)")
    bevel_width: FloatProperty(name="Bevel Width", default=0.0, min=0.0, subtype='DISTANCE', precision=4)
    inset: FloatProperty(name="Inset Thickness", default=0.0, min=0.0, subtype='DISTANCE', precision=4,
                         description="Inset mode: width of the channel (0 = 10% of the shape)")
    mirror: BoolVectorProperty(name="Mirror", size=3, default=(False, False, False), subtype='XYZ',
                               description="Mirror the cutter across the part's own axes")
    array_count: IntProperty(name="Array", default=1, min=1, max=256)
    array_gap: FloatProperty(name="Array Gap", default=0.5, min=-0.99, max=20.0,
                             description="Space between copies, as a fraction of the cutter's width")
    hide_cutter: BoolProperty(name="Hide Cutter", default=True,
                              description="Hide the cutter when done (Show/Hide Cuts brings it back)")
    # the drawn outline (plane coords) and the plane (world): F9 / scripts rebuild the same cut
    points: CollectionProperty(type=MODPRO_PG_dc_point, options={'HIDDEN', 'SKIP_SAVE'})
    circle: FloatVectorProperty(size=3, options={'HIDDEN', 'SKIP_SAVE'})
    frame: FloatVectorProperty(size=16, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return context.mode in {'OBJECT', 'EDIT_MESH'} and (o is None or o.type == 'MESH' or
                                                             any(x.type == 'MESH' for x in context.visible_objects))

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.prop(self, "mode")
        if self.shape == 'CIRCLE':
            lay.prop(self, "sides")
        row = lay.row()
        row.prop(self, "through")
        if not self.through or self.mode == 'UNION':
            lay.prop(self, "depth")
        if self.shape != 'CIRCLE':
            lay.prop(self, "bevel_segments")
            if self.bevel_segments:
                lay.prop(self, "bevel_width")
        if self.mode == 'INSET':
            lay.prop(self, "inset")
        lay.prop(self, "mirror", toggle=True)
        lay.prop(self, "array_count")
        if self.array_count > 1:
            lay.prop(self, "array_gap")
        lay.prop(self, "hide_cutter")

    # ---- params <-> properties
    def _params(self):
        p = default_params()
        p.update(shape=self.shape, mode=self.mode, depth=self.depth, through=self.through, sides=self.sides,
                 bevel_seg=self.bevel_segments, bevel_w=self.bevel_width, inset=self.inset,
                 mirror=list(self.mirror), array_n=self.array_count, array_gap=self.array_gap)
        p['pts'] = [list(q.co) for q in self.points]
        p['circle'] = list(self.circle) if self.shape == 'CIRCLE' and self.circle[2] > 0 else None
        f = list(self.frame)
        p['frame'] = [f[0:4], f[4:8], f[8:12], f[12:16]]
        return p

    def _store(self, p, hide):
        self.shape, self.mode = p['shape'], p['mode']
        self.depth, self.through, self.sides = max(p['depth'], 1e-5), p['through'], p['sides']
        self.bevel_segments, self.bevel_width, self.inset = p['bevel_seg'], p['bevel_w'], p['inset']
        self.mirror = p['mirror']
        self.array_count, self.array_gap = p['array_n'], p['array_gap']
        self.hide_cutter = hide
        self.points.clear()
        for q in p['pts']:
            self.points.add().co = q
        self.circle = p['circle'] if p.get('circle') else (0.0, 0.0, 0.0)
        self.frame = [c for r in p['frame'] for c in r]

    def execute(self, context):
        target = context.active_object
        if target is None or target.type != 'MESH' or is_cutter(target):
            self.report({'WARNING'}, "Draw Cutter: select the part to cut")
            return {'CANCELLED'}
        p = self._params()
        if abs(Matrix([list(r) for r in p['frame']]).determinant()) < 1e-9:
            self.report({'WARNING'}, "Draw Cutter: draw on the part (no drawing plane stored)")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        res = cut_from_params(context, target, p, self.hide_cutter, op=self)
        return {'FINISHED'} if res is not None else {'CANCELLED'}

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            self.report({'WARNING'}, "Draw Cutter works in the 3D view")
            return {'CANCELLED'}
        self.start_mode = context.mode
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        region, rv3d = _view(context)
        settings = dict(shape=self.shape, mode=self.mode, sides=self.sides,
                        bevel_seg=self.bevel_segments, bevel_w=self.bevel_width, through=self.through)
        self.sess = Session(context, region, rv3d, settings)
        if not self.sess.objs:
            self._mode_back(context)
            self.report({'WARNING'}, "Draw Cutter: no part to cut")
            return {'CANCELLED'}
        if not self._begin(context, event):
            self._mode_back(context)
            return {'CANCELLED'}
        return self._run(context)

    def _begin(self, context, event):
        self.sess.pick(context, event.mouse_region_x, event.mouse_region_y)
        self.sess.mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        return True

    def _mode_back(self, context):
        """Esc / an error: back to the mode the tool started in (Edit Mode starts switch to Object Mode)."""
        if getattr(self, "start_mode", 'OBJECT') == 'EDIT_MESH' and context.mode == 'OBJECT':
            a = context.view_layer.objects.active
            if a is not None and a.type == 'MESH':
                try:
                    bpy.ops.object.mode_set(mode='EDIT')
                except RuntimeError:
                    pass

    def _run(self, context):
        self._h = []
        try:
            self._h.append(('VIEW', bpy.types.SpaceView3D.draw_handler_add(self._dv, (), 'WINDOW', 'POST_VIEW')))
            self._h.append(('PIXEL', bpy.types.SpaceView3D.draw_handler_add(self._dp, (), 'WINDOW', 'POST_PIXEL')))
        except Exception:
            pass
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {'RUNNING_MODAL'}

    def _dv(self):
        try:
            draw_view(self.sess)
        except Exception:
            pass

    def _dp(self):
        try:
            draw_hud(self.sess)
        except Exception:
            pass

    def _status(self, context):
        if context.area is not None:
            context.area.header_text_set(f"{'Repeat Cut' if self.sess.stage == 'STAMP' else 'Draw Cutter'}  |  "
                                         f"{self.sess.hint()}")
            context.area.tag_redraw()

    def _end(self, context):
        for _k, h in getattr(self, "_h", []):
            try:
                bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
            except Exception:
                pass
        self._h = []
        try:
            context.window.cursor_modal_restore()
        except Exception:
            pass
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        try:
            r = self.sess.handle(context, event)
        except Exception as e:                  # never leave a half-made cutter behind
            import traceback
            traceback.print_exc()
            self.sess.cancel(context)
            self._end(context)
            self._mode_back(context)
            self.report({'ERROR'}, f"Draw Cutter stopped: {e}")
            return {'CANCELLED'}
        if r == 'PASS':
            return {'PASS_THROUGH'}
        if r == 'CANCEL':
            self.sess.cancel(context)
            self._end(context)
            self._mode_back(context)
            return {'CANCELLED'}
        if r == 'DONE':
            sess = self.sess
            self._store(sess.p, sess.hide)
            c = sess.finish(context)
            self._end(context)
            if c is None:
                self._mode_back(context)
                return {'CANCELLED'}
            from .hs_tools import flush_cut_warnings
            flush_cut_warnings(self, sess.target)
            if sess.note:
                self.report({'INFO'}, f"Draw Cutter: {sess.note}")
            return {'FINISHED'}
        self._status(context)
        return {'RUNNING_MODAL'}


def cut_from_params(context, target, p, hide=True, op=None):
    """Make the cutter from stored params and cut the part (F9 / scripts / tests). Returns the cutter or None."""
    info = TargetInfo(context, target)
    cutter = new_cutter(context, target)
    if not build(cutter, target, p, info):
        remove_cutter(cutter)
        if op is not None:
            op.report({'WARNING'}, "Draw Cutter: the shape has no area")
        return None
    LAST.clear()
    LAST.update(json.loads(json.dumps(p)))
    if p['mode'] == 'MAKE':
        style_made(cutter)
        store(cutter, p)
        for o in context.selected_objects:
            o.select_set(False)
        cutter.select_set(True)
        context.view_layer.objects.active = cutter
        return cutter
    attach(context, target, cutter, p)
    store(cutter, p)
    if p['mode'] == 'SLICE':
        make_slice(context, target, cutter)
    if hide:
        cutter.hide_set(True)
    from .hs_tools import flush_cut_warnings
    flush_cut_warnings(op, target)
    for o in context.selected_objects:
        o.select_set(False)
    target.select_set(True)
    context.view_layer.objects.active = target
    return cutter


def _active_draw_cutter(context):
    o = context.active_object
    if o is not None and o.get(DC_KEY) is not None:
        return o
    return None


class MODPRO_OT_draw_cutter_adjust(bpy.types.Operator):
    """Change a drawn cutter's depth, bevel, inset, mirror, array or mode after the fact"""
    bl_idname = "modpro.draw_cutter_adjust"
    bl_label = "Adjust Draw Cutter"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=[m for m in MODES if m[0] not in {'SLICE', 'MAKE'}], default='CUT')
    depth: FloatProperty(name="Depth", default=0.2, min=1e-5, subtype='DISTANCE', precision=4)
    through: BoolProperty(name="Through All", default=False)
    sides: IntProperty(name="Circle Sides", default=32, min=3, max=256)
    bevel_segments: IntProperty(name="Bevel Segments", default=0, min=0, max=32)
    bevel_width: FloatProperty(name="Bevel Width", default=0.0, min=0.0, subtype='DISTANCE', precision=4)
    inset: FloatProperty(name="Inset Thickness", default=0.0, min=0.0, subtype='DISTANCE', precision=4)
    mirror: BoolVectorProperty(name="Mirror", size=3, subtype='XYZ')
    array_count: IntProperty(name="Array", default=1, min=1, max=256)
    array_gap: FloatProperty(name="Array Gap", default=0.5, min=-0.99, max=20.0)

    @classmethod
    def poll(cls, context):
        c = _active_draw_cutter(context)
        return c is not None and c.parent is not None and context.mode == 'OBJECT'

    def invoke(self, context, event):
        p = params_of(context.active_object)
        if p is None:
            return {'CANCELLED'}
        self.mode = p['mode'] if p['mode'] not in {'SLICE', 'MAKE'} else 'CUT'
        self.depth, self.through, self.sides = max(p['depth'], 1e-5), p['through'], p['sides']
        self.bevel_segments, self.bevel_width, self.inset = p['bevel_seg'], p['bevel_w'], p['inset']
        self.mirror = p['mirror']
        self.array_count, self.array_gap = p['array_n'], p['array_gap']
        return self.execute(context)

    def execute(self, context):
        c = context.active_object
        p = params_of(c)
        tgt = c.parent
        if p is None or tgt is None:
            return {'CANCELLED'}
        if p['mode'] != 'SLICE':
            p['mode'] = self.mode
        p.update(depth=self.depth, through=self.through, sides=self.sides, bevel_seg=self.bevel_segments,
                 bevel_w=self.bevel_width, inset=self.inset, mirror=list(self.mirror), array_n=self.array_count,
                 array_gap=self.array_gap)
        m = cut_modifier(tgt, c)
        was = m.show_viewport if m is not None else True
        if m is not None:
            m.show_viewport = False                  # measure the part without this cut
        context.view_layer.update()
        info = TargetInfo(context, tgt)
        if m is not None:
            m.show_viewport = was
        # the stored frame is the cutter's world frame when it was made: follow the cutter if it was moved since
        mw = c.matrix_world.normalized()
        p['frame'] = [list(r) for r in mw]
        if not build(c, tgt, p, info):
            self.report({'WARNING'}, "Adjust Draw Cutter: the shape has no area")
            return {'CANCELLED'}
        set_operation(tgt, c, boolean_op(p['mode']))
        tune_boolean(tgt, c, p)
        store(c, p)
        return {'FINISHED'}


class MODPRO_OT_draw_cutter(_DrawCutterBase, bpy.types.Operator):
    """Draw a box, circle, polygon or lasso on the surface and pull its depth: a live, editable cut"""
    bl_idname = "modpro.draw_cutter"
    bl_label = "Draw Cutter"
    bl_options = {'REGISTER', 'UNDO'}


class MODPRO_OT_draw_cutter_repeat(_DrawCutterBase, bpy.types.Operator):
    """Stamp the last drawn cut again under the mouse, with the same shape, size, depth and options"""
    bl_idname = "modpro.draw_cutter_repeat"
    bl_label = "Repeat Cut"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(LAST) and _DrawCutterBase.poll.__func__(cls, context)

    def _begin(self, context, event):
        if not LAST:
            self.report({'WARNING'}, "Repeat Cut: draw a cut first")
            return False
        ok = self.sess.start_stamp(context, event.mouse_region_x, event.mouse_region_y, LAST)
        if not ok:
            self.report({'WARNING'}, "Repeat Cut: the last shape can't be stamped")
        return ok



classes = (MODPRO_PG_dc_point, MODPRO_OT_draw_cutter, MODPRO_OT_draw_cutter_adjust, MODPRO_OT_draw_cutter_repeat)
KEYMAP = [("Object Mode", 'EMPTY'), ("Mesh", 'EMPTY')]
REPEAT_KEY = ('R', dict(alt=True, shift=True))     # Shift+R is Blender's Repeat Last: not taken
_keymaps = []


def register():
    for c in classes:
        bpy.utils.register_class(c)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        for name, space in KEYMAP:
            km = kc.keymaps.new(name=name, space_type=space)
            _keymaps.append((km, km.keymap_items.new(MODPRO_OT_draw_cutter_repeat.bl_idname, REPEAT_KEY[0], 'PRESS',
                                                     **REPEAT_KEY[1])))


def unregister():
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _keymaps.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
