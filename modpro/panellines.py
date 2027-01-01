# Mako Mesh — Panel Lines + Rivets: grooves drawn on the surface, rivet rows, hatches
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Panel Lines + Rivets: draw on a part's surface; the line becomes a groove that follows the curvature, with
optional rows of rivets standing on the surface, or (closed lines) a hatch: a separate panel with a gap.

Each panel line is a poly curve (the points you clicked, in the part's space) parented to the part, plus the
objects it drives: a groove cutter (a boolean on the part), a rivets mesh, or for a hatch an outer cutter, an
inner cutter and the hatch piece. Everything is rebuilt from the curve and its settings: change a setting, or move
the curve's points in Edit Mode, and the groove, rivets and hatch follow. Points are projected onto the part with
its smooth normals, so lines stay on curved surfaces.
"""
import math
import bpy
import numpy as np
import bmesh
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
from bpy_extras import view3d_utils
from bpy.props import FloatProperty, BoolProperty, EnumProperty, PointerProperty

PROFILES = [('U', "Round", "Rounded groove"), ('V', "V", "V-shaped groove"), ('SQUARE', "Square", "Flat-bottom groove")]
SIDES = [('BOTH', "Both", ""), ('LEFT', "Left", ""), ('RIGHT', "Right", ""), ('NONE', "Center", "On the line itself")]
STYLES = [('DOME', "Dome", "Round-head rivets"), ('FLAT', "Flat", "Flat-head rivets"),
          ('FLUSH', "Flush", "Flush rivets: just a disc in the surface")]


# ------------------------------------------------------------------ settings

_timers = []        # every timer this module registered: unregister() removes the ones still pending


def _timer_add(fn, **kw):
    """bpy.app.timers.register that remembers fn, so disabling the add-on leaves no timer behind."""
    _timers[:] = [f for f in _timers if bpy.app.timers.is_registered(f)]
    _timers.append(fn)
    return bpy.app.timers.register(fn, **kw)


def _timers_clear():
    for f in _timers:
        try:
            if bpy.app.timers.is_registered(f):
                bpy.app.timers.unregister(f)
        except (ValueError, RuntimeError):
            pass
    _timers.clear()

def _upd(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object) and self.target is not None:
        schedule(obj)


class ModProPanelLine(bpy.types.PropertyGroup):
    target: PointerProperty(name="Part", type=bpy.types.Object)
    groove: PointerProperty(type=bpy.types.Object)
    rivets_obj: PointerProperty(type=bpy.types.Object)
    hatch_outer: PointerProperty(type=bpy.types.Object)
    hatch_inner: PointerProperty(type=bpy.types.Object)
    hatch_piece: PointerProperty(type=bpy.types.Object)
    width: FloatProperty(name="Width", default=0.006, min=0.0001, soft_max=0.1, subtype='DISTANCE', update=_upd,
                         precision=4, description="Width of the groove (or of the hatch's gap)")
    depth: FloatProperty(name="Depth", default=0.004, min=0.0001, soft_max=0.1, subtype='DISTANCE', update=_upd,
                         precision=4)
    profile: EnumProperty(name="Profile", items=PROFILES, default='U', update=_upd)
    groove_on: BoolProperty(name="Groove", default=True, update=_upd, description="Cut the line into the part. Off: only its rivets")
    hatch: BoolProperty(name="Hatch", default=False, update=_upd,
                        description="Closed line: a deep, straight gap that sets a panel apart")
    hatch_depth: FloatProperty(name="Hatch Thickness", default=0.02, min=0.0005, soft_max=0.5, subtype='DISTANCE',
                               update=_upd, precision=4)
    rivets: BoolProperty(name="Rivets", default=False, update=_upd)
    rivet_size: FloatProperty(name="Rivet Size", default=0.004, min=0.0002, soft_max=0.05, subtype='DISTANCE',
                              update=_upd, precision=4, description="Rivet head diameter")
    rivet_spacing: FloatProperty(name="Spacing", default=0.025, min=0.001, soft_max=0.5, subtype='DISTANCE',
                                 update=_upd, precision=4)
    rivet_offset: FloatProperty(name="Distance", default=0.008, min=0.0, soft_max=0.2, subtype='DISTANCE',
                                update=_upd, precision=4, description="Distance of the rivet rows from the line")
    rivet_sides: EnumProperty(name="Sides", items=SIDES, default='BOTH', update=_upd)
    rivet_style: EnumProperty(name="Style", items=STYLES, default='DOME', update=_upd)
    step: FloatProperty(name="Detail", default=0.01, min=0.0005, soft_max=0.2, subtype='DISTANCE', update=_upd,
                        precision=4, description="Distance between the points that follow the surface")
    closed: BoolProperty(name="Closed", default=False, update=_upd)
    corner: FloatProperty(name="Corner Radius", default=0.0, min=0.0, soft_max=1.0, subtype='DISTANCE', update=_upd,
                          description="Round the line's corners with continuous (G2) curves, like a real access "
                                      "panel. 0 = sharp corners")


def owner_of(obj):
    """The panel line curve that drives obj (or obj itself)."""
    if obj is None:
        return None
    if obj.type == 'CURVE' and obj.modpro_pline.target is not None:
        return obj
    n = obj.get("modpro_pline_owner")
    o = bpy.data.objects.get(n) if n else None
    return o if o is not None and o.type == 'CURVE' else None


# ------------------------------------------------------------------ surface sampling
class Surface:
    """Nearest point + smooth normal on a part (its evaluated shape without panel-line cuts), in its local space."""

    def __init__(self, context, target):
        muted = []
        for m in target.modifiers:
            if m.type in {'BOOLEAN', 'NODES'} and m.show_viewport:
                ob = getattr(m, "object", None)
                if ob is not None and ob.get("modpro_pline_owner"):
                    m.show_viewport = False
                    muted.append(m)
                elif m.type == 'NODES' and m.name.startswith("Cut ") and "Panel Line" in m.name:
                    m.show_viewport = False
                    muted.append(m)
        dg = context.evaluated_depsgraph_get()
        if muted:
            dg.update()
        ev = target.evaluated_get(dg)
        me = ev.to_mesh()
        me.calc_loop_triangles()
        self.co = [v.co.copy() for v in me.vertices]
        self.tris = [tuple(t.vertices) for t in me.loop_triangles]
        self.tri_loops = [tuple(t.loops) for t in me.loop_triangles]
        self.cn = [c.vector.copy() for c in me.corner_normals]
        ev.to_mesh_clear()
        for m in muted:
            m.show_viewport = True
        self.bvh = BVHTree.FromPolygons(self.co, self.tris)

    def nearest(self, p):
        loc, fn, idx, _d = self.bvh.find_nearest(p)
        if loc is None:
            return p, Vector((0, 0, 1))
        return loc, self._normal(loc, idx, fn)

    def ray(self, origin, direction):
        loc, fn, idx, _d = self.bvh.ray_cast(origin, direction)
        if loc is None:
            return None, None
        return loc, self._normal(loc, idx, fn)

    def _normal(self, p, idx, fallback):
        a, b, c = (self.co[i] for i in self.tris[idx])
        la, lb, lc = self.tri_loops[idx]
        v0, v1, v2 = b - a, c - a, p - a
        d00, d01, d11 = v0.dot(v0), v0.dot(v1), v1.dot(v1)
        d20, d21 = v2.dot(v0), v2.dot(v1)
        den = d00 * d11 - d01 * d01
        if abs(den) < 1e-18:
            return fallback.normalized()
        v = (d11 * d20 - d01 * d21) / den
        w = (d00 * d21 - d01 * d20) / den
        u = 1 - v - w
        n = self.cn[la] * u + self.cn[lb] * v + self.cn[lc] * w
        return n.normalized() if n.length > 1e-9 else fallback.normalized()


def densify(surf, pts, closed, step):
    """The clicked points pressed onto the surface: [(pos, normal)], with more in between only where the surface bends
    away from the straight line (never closer than `step`). A straight line on a flat face stays two points."""
    if len(pts) < 2:
        return [surf.nearest(p) for p in pts]
    first = [(Vector(q), Vector(n)) for q, n in (surf.nearest(p) for p in pts)]
    segs = list(zip(first, first[1:])) + ([(first[-1], first[0])] if closed else [])

    def between(a, b, depth):
        """The points strictly between a and b."""
        ln = (b[0] - a[0]).length
        if ln <= step * 1.5 or depth > 9:
            return []
        q, n = surf.nearest(a[0].lerp(b[0], 0.5))
        m = (Vector(q), Vector(n))
        bent = (m[0] - a[0].lerp(b[0], 0.5)).length > ln * 0.004 or a[1].angle(b[1], 0.0) > 0.12 or a[1].angle(m[1], 0.0) > 0.06
        if not bent and depth >= 2:             # looked at the quarters too: nothing bends here
            return []
        left, right = between(a, m, depth + 1), between(m, b, depth + 1)
        return left + [m] + right if bent or left or right else []
    out = []
    for a, b in segs:
        out.append(a)
        out += between(a, b, 0)
    if not closed:
        out.append(first[-1])
    return out


def frames(samples, closed):
    """(pos, normal, tangent, side) per sample; side = tangent x normal (to the right of the line)."""
    n = len(samples)
    out = []
    for i, (p, nm) in enumerate(samples):
        if closed:
            a, b = samples[(i - 1) % n][0], samples[(i + 1) % n][0]
        else:
            a = samples[max(i - 1, 0)][0]
            b = samples[min(i + 1, n - 1)][0]
        t = (b - p).normalized() + (p - a).normalized()         # halfway between both directions, whatever their lengths
        t = t - nm * t.dot(nm)
        t = t.normalized() if t.length > 1e-12 else nm.orthogonal().normalized()
        side = t.cross(nm).normalized()
        out.append((p, nm, t, side))
    return out


# ------------------------------------------------------------------ geometry
def profile_points(kind, w, d, segments=4):
    """The groove's section: [(x, height)], from the left lip over the bottom to the right lip, closed above. The lips
    are rounded a little: it is that edge that catches the light and draws the line."""
    up = max(d, w) * 0.6
    h = w / 2
    e = min(w * 0.18, d * 0.4)                          # the lips
    lip = [(-h - e * 0.02, up), (-h - e * 0.02, e * 0.15), (-h + e * 0.30, -e * 0.30), (-h + e, -e)]
    if kind == 'V':
        half = lip + [(-w * 0.03, -d * 0.97)]
        mid = [(0.0, -d)]
    elif kind == 'SQUARE':
        f = min(e, (d - e) * 0.5)
        half = lip + [(-h + e, -d + f), (-h + e + f * 0.3, -d + f * 0.3), (-h + e + f, -d)]
        mid = []
    else:                                               # round bottom: half an ellipse
        rx, ry = h - e, min(h - e, d - e)
        half = lip + ([(-h + e, -d + ry)] if d - e - ry > d * 0.02 else [])
        arc = [math.pi + math.pi * k / (segments * 2) for k in range(1, segments * 2)]
        pts = [(rx * math.cos(a), -d + ry + ry * math.sin(a)) for a in arc]
        return half + pts + [(-x, y) for x, y in reversed(half)]
    return half + mid + [(-x, y) for x, y in reversed(half)]


def sweep_mesh(bm, fr, prof, closed):
    """A closed tube of `prof` (x along side, y along normal) along the frames: mitred corners, rounded open ends."""
    n = len(fr)
    wide = max(x for x, _y in prof)
    stations = []
    for i, (p, nm, t, side) in enumerate(fr):
        k = 1.0
        if closed or 0 < i < n - 1:                     # a corner is as wide as the straight parts
            go = fr[(i + 1) % n][0] - p
            k = 1.0 / max(abs(go.normalized().dot(t)), 0.4) if go.length > 1e-12 else 1.0
        stations.append((p, nm, side, k, 1.0))
    if not closed and n > 1:
        def end(f, way):
            p, nm, t, side = f
            return [(p + t * way * wide * s, nm, side, math.sqrt(max(1 - s * s, 0.0)) or 0.05, 1.0 - 0.9 * s * s * s)
                    for s in (0.45, 0.8, 0.985)]
        stations = end(fr[0], -1)[::-1] + stations + end(fr[-1], 1)
    rings = [[bm.verts.new(p + side * x * k + nm * (y if y > 0 else y * deep)) for x, y in prof]
             for p, nm, side, k, deep in stations]
    m = len(prof)
    count = len(rings) if closed else len(rings) - 1
    for i in range(count):
        A, B = rings[i], rings[(i + 1) % len(rings)]
        for j in range(m):
            k = (j + 1) % m
            try:
                bm.faces.new((A[j], A[k], B[k], B[j]))
            except ValueError:
                pass
    if not closed:
        for ring in (rings[0], rings[-1]):
            try:
                bm.faces.new(ring)
            except ValueError:
                pass


def rivet_positions(surf, fr, closed, spacing, offset, sides):
    """Rivet (pos, normal, tangent): rows beside the line, every row spaced evenly along itself (closest to `spacing`)."""
    if len(fr) < 2:
        return []
    out, n = [], len(fr)
    for way in {'BOTH': (1, -1), 'LEFT': (-1,), 'RIGHT': (1,), 'NONE': (0,)}[sides]:
        row = []
        for i, (p, nm, t, side) in enumerate(fr):
            k = 1.0
            if way and (closed or 0 < i < n - 1):       # the row keeps its distance round a corner
                go = (fr[(i + 1) % n][0] - p)
                k = 1.0 / max(abs(go.normalized().dot(t)), 0.4) if go.length > 1e-12 else 1.0
            row.append((p + side * (offset * way * k), nm, t))
        if way:                                         # inside a tight corner the row would turn back on itself
            row = [f for i, f in enumerate(row) if (not closed and i in {0, n - 1}) or
                   (row[(i + 1) % n][0] - row[i - 1][0]).dot(f[2]) > 0] or row
        pts = row + [row[0]] if closed else row
        acc = [0.0]
        for f, g in zip(pts, pts[1:]):
            acc.append(acc[-1] + (g[0] - f[0]).length)
        if acc[-1] <= 1e-9:
            continue
        gaps = max(1, round(acc[-1] / spacing))
        step, j = acc[-1] / gaps, 0
        for c in range(gaps if closed else gaps + 1):
            s = min(c * step, acc[-1])
            while j < len(acc) - 2 and acc[j + 1] < s:
                j += 1
            f = (s - acc[j]) / max(acc[j + 1] - acc[j], 1e-12)
            q, qn = surf.nearest(pts[j][0].lerp(pts[j + 1][0], f))
            t = (pts[j + 1][0] - pts[j][0]).normalized()
            out.append((Vector(q), Vector(qn).normalized(), t if t.length else pts[j][2]))
    return out


RIVETS = {          # (radius, height) from the skirt below the surface to the top, for a radius of 1
    'DOME': [(1.0, -0.15), (1.0, 0.04), (0.94, 0.16), (0.78, 0.34), (0.55, 0.48), (0.28, 0.57), (0.0, 0.60)],
    'FLAT': [(1.0, -0.15), (1.0, 0.22), (0.95, 0.28), (0.86, 0.30), (0.0, 0.30)],
    'FLUSH': [(1.0, -0.10), (1.0, 0.02), (0.96, 0.05), (0.0, 0.05)],
}


def rivet_mesh(ob, places, size, style, sides=20):
    """One rivet, laid out at every (position, normal, tangent)."""
    prof = RIVETS[style]
    ring = [(math.cos(math.tau * i / sides), math.sin(math.tau * i / sides)) for i in range(sides)]
    one = [(x * r, y * r, z) for r, z in prof[:-1] for x, y in ring] + [(0.0, 0.0, prof[-1][1])]
    faces = [(k * sides + i, k * sides + (i + 1) % sides, (k + 1) * sides + (i + 1) % sides, (k + 1) * sides + i)
             for k in range(len(prof) - 2) for i in range(sides)]
    tip = len(one) - 1
    faces += [(tip - sides + i, tip - sides + (i + 1) % sides, tip) for i in range(sides)] + [tuple(reversed(range(sides)))]
    one, n = np.array(one) * size / 2, len(places)
    total = np.tile(np.array([len(f) for f in faces], np.int32), n)
    flat = np.array([i for f in faces for i in f], np.int32)
    co = np.empty((n, len(one), 3))
    for i, (p, nm, t) in enumerate(places):
        t = (t - nm * t.dot(nm)).normalized()
        co[i] = one @ np.array((t, nm.cross(t), nm)) + np.array(p)
    me = ob.data
    me.clear_geometry()
    if not n:
        return
    me.vertices.add(n * len(one))
    me.vertices.foreach_set("co", co.astype(np.float32).ravel())
    me.loops.add(len(flat) * n)
    me.loops.foreach_set("vertex_index", (np.tile(flat, n) + np.repeat(np.arange(n, dtype=np.int32) * len(one), len(flat))).astype(np.int32))
    me.polygons.add(len(total))
    me.polygons.foreach_set("loop_start", np.concatenate(([0], np.cumsum(total)[:-1])).astype(np.int32))
    me.update(calc_edges=True)
    me.polygons.foreach_set("use_smooth", np.ones(len(total), bool))
    if hasattr(me, "set_sharp_from_angle"):
        me.set_sharp_from_angle(angle=0.7)
    me.update()
    ob.update_tag()


def _write(obj, bm):
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    obj.update_tag()


# ------------------------------------------------------------------ objects
def _helper(curve, name, target, cutter=True):
    from . import hs_tools as HS
    me = bpy.data.meshes.new(name)
    o = bpy.data.objects.new(name, me)
    for c in target.users_collection:
        c.objects.link(o)
    o.matrix_world = target.matrix_world.copy()
    o["modpro_pline_owner"] = curve.name
    if cutter:
        HS._style_cutter(o, target)
    else:
        o.parent = target
        o.matrix_parent_inverse = target.matrix_world.inverted()
    return o


def round_corners(pts, radius, closed, segments=10):
    """Round every corner of a 3D polyline with a continuous (G2) curve: a superellipse that eases out of the
    straight sides. Open lines keep their two end points. The radius shrinks where a side is too short."""
    import math
    from .corners import corner_point, G2_EXPONENT
    n = len(pts)
    if radius <= 0 or n < 3:
        return list(pts)
    out = []
    idx = range(n) if closed else range(n)
    for i in idx:
        if not closed and (i == 0 or i == n - 1):
            out.append(pts[i])
            continue
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        a, b = p0 - p1, p2 - p1
        la, lb = a.length, b.length
        if la < 1e-9 or lb < 1e-9:
            out.append(p1)
            continue
        a.normalize()
        b.normalize()
        ang = a.angle(b)
        if ang < 1e-3 or abs(ang - math.pi) < 1e-3:
            out.append(p1)
            continue
        t = min(radius / math.tan(ang / 2) * 1.35, la * 0.5, lb * 0.5)
        va, vb = a * t, b * t
        for k in range(segments + 1):
            x, y = corner_point(k / segments, G2_EXPONENT)
            out.append(p1 + vb * (1 - x) + va * (1 - y))
    return out


def control_points(curve):
    sp = curve.data.splines[0] if curve.data.splines else None
    if sp is None:
        return []
    return [Vector(p.co[:3]) for p in sp.points] if sp.type == 'POLY' else [b.co.copy() for b in sp.bezier_points]


_surfaces = {}      # part -> (what it looked like, its Surface): dragging a value does not read the part again
_made = {}          # panel line -> the points and settings it was built with


def surface_of(context, target):
    from . import hs_tools as HS
    me = target.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    cut = {m.name for m, _c, _o in HS.cut_mods(target)}
    key = (len(me.polygons), hash(co.tobytes()), tuple((m.name, m.type, m.show_viewport) for m in target.modifiers if m.name not in cut))
    got = _surfaces.get(target.name)
    if got is None or got[0] != key or any(m.name not in cut and m.type not in {'NODES', 'WEIGHTED_NORMAL'} for m in target.modifiers):
        from .patternfill import _surface
        if len(_surfaces) > 8:
            _surfaces.clear()
        got = _surfaces[target.name] = (key, _surface(target, None, True))
    return got[1]


def state_of(curve):
    s = curve.modpro_pline
    return (tuple(tuple(round(x, 7) for x in p) for p in control_points(curve)),
            tuple(getattr(s, k) for k in ("width", "depth", "profile", "hatch", "hatch_depth", "rivets", "rivet_size", "rivet_spacing",
                                          "rivet_offset", "rivet_sides", "rivet_style", "step", "closed", "corner", "groove_on")),
            s.target.name if s.target else "")


def rebuild(context, curve):
    from . import hs_tools as HS
    s = curve.modpro_pline
    target = s.target
    if target is None or target.name not in bpy.data.objects:
        return
    pts = control_points(curve)
    if len(pts) < 2:
        return
    if s.corner > 0:
        pts = round_corners(pts, s.corner, s.closed and len(pts) >= 3)
    surf = surface_of(context, target)
    closed = s.closed and len(pts) >= 3
    samples = densify(surf, pts, closed, s.step)
    fr = frames(samples, closed)
    hatch = s.hatch and closed
    # the groove (a hatch is a panel with a deep, straight gap around it: it stays in the part)
    from . import stencil as ST
    if s.groove_on or hatch:
        if s.groove is None:
            s.groove = _helper(curve, "Panel Line Groove", target)
            s.groove.hide_set(True)                     # the line itself stays to be picked, not its tube
            if len(target.data.materials) and target.data.materials[0] is not None:
                s.groove.data.materials.append(target.data.materials[0])
        bm = bmesh.new()
        deep = s.hatch_depth if hatch else s.depth
        sweep_mesh(bm, fr, profile_points('SQUARE' if hatch else s.profile, s.width, deep), closed)
        for f in bm.faces:
            f.smooth = True
        _write(s.groove, bm)
        if hasattr(s.groove.data, "set_sharp_from_angle"):
            s.groove.data.set_sharp_from_angle(angle=0.9)
        s.groove.data["mk_low"] = deep * 1.3
        ST.set_modifier(target, s.groove, 'DIFFERENCE', 1, 0)
    elif s.groove is not None:
        _remove_cutter(target, s.groove)
        s.groove = None
    for attr in ("hatch_outer", "hatch_inner"):         # hatches made before 0.91 had cutters and a piece of their own
        o = getattr(s, attr)
        if o is not None:
            _remove_cutter(target, o)
            setattr(s, attr, None)
    if s.hatch_piece is not None:
        bpy.data.objects.remove(s.hatch_piece)
        s.hatch_piece = None
    # rivets
    if s.rivets:
        if s.rivets_obj is None:
            s.rivets_obj = _helper(curve, "Panel Line Rivets", target, cutter=False)
            for slot in target.material_slots[:1]:
                if slot.material is not None:
                    s.rivets_obj.data.materials.append(slot.material)
        sides = s.rivet_sides
        if hatch and sides == 'BOTH':                   # a hatch is screwed down on its own side of the gap
            centre = sum((f[0] for f in fr), Vector()) / len(fr)
            p, _n, _t, side = min(fr, key=lambda f: (f[0] - centre).length)
            sides = 'RIGHT' if side.dot(centre - p) > 0 else 'LEFT'
        off = s.rivet_offset if sides != 'NONE' else 0.0
        rivet_mesh(s.rivets_obj, rivet_positions(surf, fr, closed, s.rivet_spacing, off, sides), s.rivet_size, s.rivet_style)
    elif s.rivets_obj is not None:
        bpy.data.objects.remove(s.rivets_obj)
        s.rivets_obj = None
    if curve.data.splines[0].use_cyclic_u != closed:            # setting it tells Blender the curve changed: only when it did
        curve.data.splines[0].use_cyclic_u = closed
    _made[curve.name] = state_of(curve)


def _remove_cutter(target, cutter):
    for m in list(target.modifiers):
        if getattr(m, "object", None) is cutter:
            target.modifiers.remove(m)
        else:
            from .hs_tools import seam_info
            si = seam_info(m)
            if si is not None and si[0] is cutter:      # by the cutter itself: names of two lines can contain each other
                g = m.node_group
                target.modifiers.remove(m)
                if g.users == 0:
                    bpy.data.node_groups.remove(g)
    for ch in list(cutter.children):
        bpy.data.objects.remove(ch)
    bpy.data.objects.remove(cutter)


def remove_line(curve):
    s = curve.modpro_pline
    t = s.target
    for attr in ("groove", "hatch_outer", "hatch_inner"):
        o = getattr(s, attr)
        if o is not None and t is not None:
            _remove_cutter(t, o)
    for attr in ("rivets_obj", "hatch_piece"):
        o = getattr(s, attr)
        if o is not None:
            bpy.data.objects.remove(o)
    bpy.data.objects.remove(curve)


def defaults_for(target):
    size = max(target.dimensions) if max(target.dimensions) > 0 else 1.0
    w = round(size * 0.004, 5)
    return dict(width=w, depth=w * 0.8, rivet_size=w * 0.8, rivet_spacing=w * 5, rivet_offset=w * 1.8,
                step=size * 0.006, hatch_depth=size * 0.02)


def make_panel_line(context, target, pts_local, closed=False, hatch=False, rivets=False, **settings):
    """Create a panel line on target through pts_local (target space). -> the curve"""
    cd = bpy.data.curves.new("Panel Line", 'CURVE')
    cd.dimensions = '3D'
    sp = cd.splines.new('POLY')
    sp.points.add(len(pts_local) - 1)
    for p, q in zip(sp.points, pts_local):
        p.co = (q.x, q.y, q.z, 1.0)
    sp.use_cyclic_u = closed
    cd.bevel_depth = 0.0
    curve = bpy.data.objects.new("Panel Line", cd)
    for c in target.users_collection:
        c.objects.link(curve)
    curve.parent = target
    curve.matrix_parent_inverse = Matrix.Identity(4)
    curve.show_in_front = True
    curve.hide_render = True
    curve.visible_camera = False
    s = curve.modpro_pline
    vals = defaults_for(target)
    vals.update(settings)
    for k, v in vals.items():
        s[k] = v
    s["closed"] = closed
    s["hatch"] = hatch and closed
    if closed and "corner" not in settings:
        side = min((pts_local[i] - pts_local[i - 1]).length for i in range(len(pts_local)))
        s["corner"] = round(side * 0.18, 5)       # a closed panel looks machined with soft G2 corners
    s["rivets"] = rivets
    s["target"] = target
    rebuild(context, curve)
    return curve


# ------------------------------------------------------------------ live updates
_pending = set()


def schedule(curve):
    _pending.add(curve.name)
    if not bpy.app.timers.is_registered(_flush):
        _timer_add(_flush, first_interval=0.12)


def _flush():
    names = list(_pending)
    _pending.clear()
    ctx = bpy.context
    for n in names:
        o = bpy.data.objects.get(n)
        if o is not None and o.type == 'CURVE' and o.modpro_pline.target is not None:
            try:
                rebuild(ctx, o)
            except Exception as ex:      # never break the UI from a timer
                print("Mako panel line:", ex)
    return None


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    for u in depsgraph.updates:
        idb = u.id
        if isinstance(idb, bpy.types.Object) and u.is_updated_geometry:
            ob = idb.original
            if ob.type == 'CURVE' and ob.modpro_pline.target is not None and ob.mode == 'EDIT':
                schedule(ob)
        elif isinstance(idb, bpy.types.Curve):
            for ob in bpy.data.objects:
                if ob.data is idb.original and ob.type == 'CURVE' and ob.modpro_pline.target is not None:
                    if _made.get(ob.name) != state_of(ob):          # not the echo of our own rebuild
                        schedule(ob)


# ------------------------------------------------------------------ drawing tool
_draw = {"handle": None, "pts": [], "closed": False, "hover": None}


def _draw_cb():
    pts = _draw["pts"]
    if not pts:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    gpu.state.line_width_set(2.5)
    line = list(pts)
    if _draw["hover"] is not None:
        line = line + [_draw["hover"]]
    if _draw["closed"] and len(pts) >= 3:
        line = line + [pts[0]]
    batch = batch_for_shader(shader, 'LINE_STRIP', {"pos": line})
    shader.uniform_float("color", (1.0, 0.78, 0.2, 1.0))
    batch.draw(shader)
    gpu.state.point_size_set(8)
    batch = batch_for_shader(shader, 'POINTS', {"pos": pts})
    shader.uniform_float("color", (1.0, 1.0, 1.0, 1.0))
    batch.draw(shader)
    gpu.state.line_width_set(1.0)
    gpu.state.point_size_set(1)
    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.blend_set('NONE')


class MODPRO_OT_panel_line_draw(bpy.types.Operator):
    """Draw a panel line on the active part: click points on its surface; the line becomes a groove that follows
the curve of the part. C closes it, H turns a closed line into a hatch, R adds rivets, + / − width,
Backspace undoes a point, Enter or right click finishes, Esc cancels"""
    bl_idname = "modpro.panel_line_draw"
    bl_label = "Draw Panel Line"
    bl_options = {'REGISTER', 'UNDO'}

    hatch: BoolProperty(name="Hatch", default=False, options={'SKIP_SAVE'})
    rivets: BoolProperty(name="Rivets", default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT' and context.area \
            and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        self.target = context.active_object
        self.surf = Surface(context, self.target)
        self.mw = self.target.matrix_world.copy()
        self.inv = self.mw.inverted()
        self.pts = []
        self.closed = self.hatch
        self.only = self.rivets and not self.hatch          # Rivet Line: a row of rivets, no groove behind it
        self.width_k = 1.0
        _draw.update(pts=[], closed=self.closed, hover=None)
        if _draw["handle"] is None:
            _draw["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_cb, (), 'WINDOW', 'POST_VIEW')
        from .edgetools import overlay_on
        overlay_on()
        self._text(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _hit(self, context, event):
        region, rv3d = context.region, context.region_data
        co = (event.mouse_region_x, event.mouse_region_y)
        o = self.inv @ view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
        d = (self.inv.to_3x3() @ view3d_utils.region_2d_to_vector_3d(region, rv3d, co)).normalized()
        loc, _n = self.surf.ray(o, d)
        return loc

    def _text(self, context, event):
        from .edgetools import hud, WHITE, GOLD, GREY, _redraw
        kind = "HATCH" if (self.hatch and self.closed) else "RIVET LINE" if self.only and self.rivets else "PANEL LINE"
        hud(event, [(kind, WHITE, 12),
                    (f"{len(self.pts)} points · {'closed' if self.closed else 'open'} · rivets "
                     f"{'on' if self.rivets else 'off'} · width ×{self.width_k:.2f}", GOLD, 11),
                    ("click = point · C close · H hatch · R rivets · + − width · Backspace undo · Enter done", GREY,
                     9.5)])
        _redraw(context)

    def _sync_draw(self):
        _draw["pts"] = [self.mw @ p for p in self.pts]
        _draw["closed"] = self.closed

    def _end(self, context):
        if _draw["handle"] is not None:
            bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], 'WINDOW')
            _draw["handle"] = None
        _draw.update(pts=[], hover=None)
        from .edgetools import overlay_off, _redraw
        overlay_off()
        _redraw(context)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            loc = self._hit(context, event)
            _draw["hover"] = (self.mw @ loc) if loc is not None else None
            self._text(context, event)
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            loc = self._hit(context, event)
            if loc is not None:
                self.pts.append(loc)
                self._sync_draw()
            self._text(context, event)
        elif event.type == 'BACK_SPACE' and event.value == 'PRESS' and self.pts:
            self.pts.pop()
            self._sync_draw()
            self._text(context, event)
        elif event.type == 'C' and event.value == 'PRESS':
            self.closed = not self.closed
            self._sync_draw()
            self._text(context, event)
        elif event.type == 'H' and event.value == 'PRESS':
            self.hatch = not self.hatch
            if self.hatch:
                self.closed = True
            self._sync_draw()
            self._text(context, event)
        elif event.type == 'R' and event.value == 'PRESS':
            self.rivets = not self.rivets
            self._text(context, event)
        elif event.type in {'EQUAL', 'NUMPAD_PLUS'} and event.value == 'PRESS':
            self.width_k *= 1.25
            self._text(context, event)
        elif event.type in {'MINUS', 'NUMPAD_MINUS'} and event.value == 'PRESS':
            self.width_k /= 1.25
            self._text(context, event)
        elif event.type in {'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            if len(self.pts) < 2:
                return {'CANCELLED'}
            d = defaults_for(self.target)
            only = self.only and self.rivets
            row = dict(groove_on=False, rivet_sides=3, rivet_offset=0.0, rivet_size=d["rivet_size"] * 2 * self.width_k,
                       rivet_spacing=d["rivet_spacing"] * 1.6) if only else {}
            curve = make_panel_line(context, self.target, self.pts, closed=self.closed and len(self.pts) >= 3,
                                    hatch=self.hatch, rivets=self.rivets,
                                    width=d["width"] * self.width_k, depth=d["depth"] * self.width_k, **row)
            for o in context.selected_objects:
                o.select_set(False)
            curve.select_set(True)
            context.view_layer.objects.active = curve
            self.report({'INFO'}, "Panel line ready · adjust it in the Settings card · Tab to move its points")
            return {'FINISHED'}
        elif event.type == 'ESC' and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        elif event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


class MODPRO_OT_panel_line_from_curve(bpy.types.Operator):
    """Turn the selected curve into a panel line on the active part (its points are pressed onto the surface)"""
    bl_idname = "modpro.panel_line_from_curve"
    bl_label = "Panel Line from Curve"
    bl_options = {'REGISTER', 'UNDO'}

    rivets: BoolProperty(name="Rivets", default=False)
    hatch: BoolProperty(name="Hatch (closed curves)", default=False)

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return (context.mode == 'OBJECT' and a is not None and a.type == 'MESH'
                and any(o.type == 'CURVE' for o in context.selected_objects))

    def execute(self, context):
        target = context.active_object
        inv = target.matrix_world.inverted()
        made = 0
        for c in [o for o in context.selected_objects if o.type == 'CURVE' and o.modpro_pline.target is None]:
            for sp in c.data.splines:
                if sp.type == 'POLY':
                    pts = [inv @ (c.matrix_world @ Vector(p.co[:3])) for p in sp.points]
                elif sp.type == 'BEZIER':
                    pts = []
                    bp = sp.bezier_points
                    segs = list(zip(bp, bp[1:])) + ([(bp[-1], bp[0])] if sp.use_cyclic_u else [])
                    from mathutils.geometry import interpolate_bezier
                    for a, b in segs:
                        pts += interpolate_bezier(a.co, a.handle_right, b.handle_left, b.co, 8)[:-1]
                    if not sp.use_cyclic_u:
                        pts.append(bp[-1].co.copy())
                    pts = [inv @ (c.matrix_world @ p) for p in pts]
                else:
                    continue
                if len(pts) >= 2:
                    make_panel_line(context, target, pts, closed=sp.use_cyclic_u, hatch=self.hatch,
                                    rivets=self.rivets)
                    made += 1
            c.hide_set(True)
        if not made:
            self.report({'WARNING'}, "Select a curve and then the part (active)")
            return {'CANCELLED'}
        self.report({'INFO'}, f"{made} panel line{'s' if made > 1 else ''}")
        return {'FINISHED'}


class MODPRO_OT_panel_line_remove(bpy.types.Operator):
    """Remove the selected panel lines with their groove, rivets and hatch"""
    bl_idname = "modpro.panel_line_remove"
    bl_label = "Remove Panel Line"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        curves = {owner_of(o) for o in context.selected_objects} - {None}
        if not curves:
            self.report({'WARNING'}, "Select a panel line first")
            return {'CANCELLED'}
        for c in curves:
            remove_line(c)
        return {'FINISHED'}


def draw_settings(layout, obj):
    c = owner_of(obj)
    if c is None:
        return False
    s = c.modpro_pline
    box = layout.box()
    box.label(text="Panel Line", icon='MOD_SCREW')
    col = box.column(align=True)
    if s.closed:
        col.prop(s, "hatch", toggle=True)
    col.prop(s, "groove_on", toggle=True)
    col.prop(s, "width")
    col.prop(s, "corner")
    if not (s.hatch and s.closed):
        col.prop(s, "depth")
        col.row(align=True).prop(s, "profile", expand=True)
    else:
        col.prop(s, "hatch_depth")
    col.prop(s, "step")
    col = box.column(align=True)
    col.prop(s, "rivets", toggle=True)
    if s.rivets:
        col.prop(s, "rivet_size")
        col.prop(s, "rivet_spacing")
        col.prop(s, "rivet_offset")
        col.row(align=True).prop(s, "rivet_sides", expand=True)
        col.row(align=True).prop(s, "rivet_style", expand=True)
    box.operator("modpro.panel_line_remove", icon='X')
    return True


classes = (ModProPanelLine, MODPRO_OT_panel_line_draw, MODPRO_OT_panel_line_from_curve,
           MODPRO_OT_panel_line_remove)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_pline = PointerProperty(type=ModProPanelLine)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    _timers_clear()
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    if _draw["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw["handle"], 'WINDOW')
        _draw["handle"] = None
    del bpy.types.Object.modpro_pline
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
