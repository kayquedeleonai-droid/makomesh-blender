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
import time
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
    edge: FloatProperty(name="Edge", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                        description="How round the two edges of the groove are: 0 = crisp, 1 = soft")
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


def _sides(surf):
    """Which triangles meet at every edge (made once, when a line first runs over something that bends)."""
    got = getattr(surf, "_sides", None)
    if got is None:
        got = {}
        for t, tri in enumerate(surf.tris):
            for k in range(3):
                a, b = tri[k], tri[(k + 1) % 3]
                got.setdefault((a, b) if a < b else (b, a), []).append(t)
        surf._sides = got
    return got


def walk(surf, a, b):
    """The way from a to b over the surface, straight as seen from above it: [(pos, normal, stretch)] at every edge it crosses,
    or None. Over a hard edge the normal is halfway and the stretch keeps the groove as deep as beside it."""
    _p, na, ta, _d = surf.bvh.find_nearest(a)
    _p, nb, tb, _d = surf.bvh.find_nearest(b)
    if ta is None or ta == tb:
        return [] if ta is not None else None
    sides, co = _sides(surf), surf.co
    up = na + nb
    go = b - a
    if up.length < 0.1 or go.length < 1e-12 or (cut := go.cross(up)).length < 1e-12:
        return None
    cut.normalize()
    at = a.dot(cut) + go.length * 1.7e-6                # a hair aside: never exactly through a corner of the mesh
    facet = lambda t: (co[surf.tris[t][1]] - co[surf.tris[t][0]]).cross(co[surf.tris[t][2]] - co[surf.tris[t][0]]).normalized()     # noqa: E731

    def crossings(t):
        tri = surf.tris[t]
        h = [co[i].dot(cut) - at for i in tri]
        out = []
        for k in range(3):
            i, j, u, v = tri[k], tri[(k + 1) % 3], h[k], h[(k + 1) % 3]
            if (u > 0) != (v > 0):
                out.append(((i, j) if i < j else (j, i), co[i].lerp(co[j], u / (u - v))))
        return out
    best = None
    for first in crossings(ta):                         # both ways round: the shorter one
        out, t, (edge, q), ln, last = [], ta, first, (first[1] - a).length, first[1]
        for _ in range(4000):
            other = [x for x in sides.get(edge, ()) if x != t]
            if len(other) != 1:
                break
            n1, n2 = facet(t), facet(other[0])
            lean = n1.angle(n2, 0.0)
            if lean > 0.3:
                e = (co[edge[1]] - co[edge[0]]).normalized()        # the groove is mitred along the edge itself
                e = e / max(abs(e.dot(cut)), 0.25)
                out.append((q, (n1 + n2).normalized(), 1 / max(math.cos(lean / 2), 0.35), e))
            else:
                out.append((q, Vector(surf.nearest(q)[1]).normalized(), 1.0))
            t = other[0]
            if t == tb:
                ln += (b - last).length
                if best is None or ln < best[0]:
                    best = (ln, out)
                break
            nxt = [c for c in crossings(t) if c[0] != edge]
            if not nxt or best is not None and ln > best[0]:
                break
            edge, q = nxt[0]
            ln, last = ln + (q - last).length, q
    return best[1] if best is not None else None


def along(surf, pts, closed, step):
    """densify, but walked over the surface where it bends: [(pos, normal, stretch)]. Hard edges keep their own point."""
    if len(pts) < 2:
        return [(*surf.nearest(p), 1.0) for p in pts]
    first = [(Vector(q), Vector(n)) for q, n in (surf.nearest(p) for p in pts)]
    out = []
    for a, b in list(zip(first, first[1:])) + ([(first[-1], first[0])] if closed else []):
        out.append((*a, 1.0))
        ln = (b[0] - a[0]).length
        flat = a[1].angle(b[1], 0.0) < 0.02 and all(
            (q - a[0].lerp(b[0], f)).length < ln * 1e-3 + 1e-9 and Vector(n).angle(a[1], 0.0) < 0.02
            for f in (0.17, 0.33, 0.5, 0.67, 0.83) for q, n in (surf.nearest(a[0].lerp(b[0], f)),))
        if flat or ln < 1e-9:
            continue
        got = walk(surf, a[0], b[0])
        if got is None:
            out += [(*x, 1.0) for x in densify(surf, [a[0], b[0]], False, step)[1:-1]]
            continue
        last = out[-1]
        for k, x in enumerate(got):                     # where it hardly bends the points in between are not needed
            ahead = got[k + 1] if k + 1 < len(got) else (*b, 1.0)
            if x[2] > 1.0 or x[1].angle(last[1], 0.0) > 0.07 or ahead[1].angle(last[1], 0.0) > 0.12:
                if (x[0] - last[0]).length > step * 0.02:
                    out.append(x)
                    last = x
    if not closed:
        out.append((*first[-1], 1.0))
    return out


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
    samples = [x[:2] for x in samples]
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
def profile_points(kind, w, d, segments=6, edge=0.5):
    """The groove's section: [(x, height)], from the left lip over the bottom to the right lip, closed above. The lips
    are rounded a little: it is that edge that catches the light and draws the line."""
    up = max(d, w) * 0.6
    h = w / 2
    e = min(w * 0.36, d * 0.8) * max(edge, 0.02)         # the lips
    lip = [(-h - e * 0.02, up), (-h - e * 0.02, e * 0.10), (-h + e * 0.08, -e * 0.38), (-h + e * 0.38, -e * 0.78), (-h + e, -e)] \
        if edge > 0.75 else [(-h - e * 0.02, up), (-h - e * 0.02, e * 0.15), (-h + e * 0.30, -e * 0.30), (-h + e, -e)]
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


def sweep_mesh(bm, fr, prof, closed, stretch=None):
    """A closed tube of `prof` (x along side, y along normal) along the frames: mitred corners, rounded open ends."""
    n = len(fr)
    wide = max(x for x, _y in prof)
    stations = []
    for i, (p, nm, t, side) in enumerate(fr):
        k = 1.0
        if stretch and len(stretch[i]) > 3:             # over a hard edge: mitred along it, and as deep as beside it
            e = stretch[i][3]
            stations.append((p, nm, e if e.dot(side) > 0 else -e, 1.0, stretch[i][2]))
            continue
        if closed or 0 < i < n - 1:                     # a corner is as wide as the straight parts
            go = fr[(i + 1) % n][0] - p
            k = 1.0 / max(abs(go.normalized().dot(t)), 0.4) if go.length > 1e-12 else 1.0
        stations.append((p, nm, side, k, 1.0))
    if not closed and n > 1:
        def end(f, way):
            p, nm, t, side = f
            turns = [math.pi / 2 * k / 7 for k in range(1, 7)] + [math.pi / 2 * 0.985]
            return [(p + t * way * wide * math.sin(a), nm, side, math.cos(a), max(1.0 - math.sin(a) ** 4, 0.06)) for a in turns]
        stations = end(fr[0], -1)[::-1] + stations + end(fr[-1], 1)
    rings = [[bm.verts.new(p + side * x * k + nm * (y * max(deep, 1.0) if y > 0 else y * deep)) for x, y in prof]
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


def round_corners(pts, radius, closed, segments=14, sharpest=None):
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
        if ang < 1e-3 or abs(ang - math.pi) < 1e-3 or sharpest is not None and ang > sharpest:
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
                                          "rivet_offset", "rivet_sides", "rivet_style", "step", "closed", "corner", "groove_on", "edge")),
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
    loop = s.closed and len(pts) >= 3
    least = s.width * 1.3                               # a tighter bend would fold the groove's inner side over itself
    if s.corner > 0:
        pts = round_corners(pts, max(s.corner, least), loop)
    else:                                               # sharp corners stay sharp, but a hairpin has no room for a mitre
        pts = round_corners(pts, least, loop, sharpest=math.radians(50))
    surf = surface_of(context, target)
    closed = s.closed and len(pts) >= 3
    samples = along(surf, pts, closed, s.step)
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
        sweep_mesh(bm, fr, profile_points('SQUARE' if hatch else s.profile, s.width, deep, edge=s.edge), closed, samples)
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
    if t is not None:
        from . import stencil as ST
        ST.tidy_normals(t)


def let_go(curve):
    """The groove was baked: the line goes, its rivets stay as a plain object."""
    s = curve.modpro_pline
    _pending.discard(curve.name)
    if s.rivets_obj is not None and "modpro_pline_owner" in s.rivets_obj:
        del s.rivets_obj["modpro_pline_owner"]
    for o in (s.groove,):
        if o is not None:
            bpy.data.objects.remove(o)
    bpy.data.objects.remove(curve)


def defaults_for(target):
    size = max(target.dimensions) if max(target.dimensions) > 0 else 1.0
    w = round(size * 0.004, 5)
    return dict(width=w, depth=w * 0.8, rivet_size=w * 0.8, rivet_spacing=w * 5, rivet_offset=w * 1.8,
                step=size * 0.006, hatch_depth=size * 0.02)


def seam_for(target):
    """A hairline between two plates that sit side by side: narrow, deep, straight walls, crisp edges."""
    size = max(target.dimensions) if max(target.dimensions) > 0 else 1.0
    return dict(width=round(size * 0.001, 6), depth=round(size * 0.005, 6), profile=2, edge=0.3)


def soft_corner(pts, closed, width):
    """The corner radius a new line starts with: a line looks machined with soft corners."""
    sides = [(pts[i] - pts[i - 1]).length for i in range(0 if closed else 1, len(pts))]
    if closed:
        return round(max(min(sides) * 0.18, width * 1.5), 5)
    return round(max(min(width * 2.5, min(sides) * 0.4), width * 1.3), 5)       # an open line: small, just not a spike


def set_points(curve, pts, closed):
    """The line runs through these points now (the part's space)."""
    cd = curve.data
    if len(cd.splines) != 1 or cd.splines[0].type != 'POLY' or len(cd.splines[0].points) != len(pts):
        cd.splines.clear()
        cd.splines.new('POLY').points.add(len(pts) - 1)
    for p, q in zip(cd.splines[0].points, pts):
        p.co = (q.x, q.y, q.z, 1.0)
    cd.splines[0].use_cyclic_u = closed and len(pts) >= 3
    curve.modpro_pline["closed"] = closed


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
    if "corner" not in settings:
        s["corner"] = soft_corner(pts_local, closed, s.width)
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
class Line:
    """Drawing a line, or editing one: points that can be dragged, put in and taken out, with the groove cut all the while.
    Plain events in (handle), so tests can drive it. Answers RUN, PASS, DONE or CANCEL."""

    SLOW = 0.12                                         # seconds: a heavier part is cut when the button is let go

    def __init__(self, context, target, region=None, rv3d=None, curve=None, hatch=False, rivets=False, seam=False):
        self.target, self.region, self.rv3d, self.curve = target, region, rv3d, curve
        self.surf = surface_of(context, target)
        self.mw = target.matrix_world.copy()
        self.inv = self.mw.inverted()
        self.edit = curve is not None
        self.mouse = Vector((0, 0))
        self.hover = None                               # the surface under the mouse
        self.near = self.seg = self.drag = None         # the point under the mouse; the side of the line; the point in hand
        self.moved = False
        self.cost, self.due, self.note = 0.0, False, ""
        if self.edit:
            s = curve.modpro_pline
            self.pts, self.closed = control_points(curve), s.closed
            self.before = ([p.copy() for p in self.pts], {k: getattr(s, k) for k in ("closed", "hatch", "rivets", "width", "depth", "corner", "edge")}, s["profile"] if "profile" in s else 0)
            self.hatch, self.rivets, self.width, self.depth, self.corner = s.hatch, s.rivets, s.width, s.depth, s.corner
        else:
            d = defaults_for(target)
            self.pts, self.closed, self.hatch, self.rivets = [], hatch, hatch, rivets
            self.width, self.depth, self.corner = d["width"], d["depth"], None
        self.edge = self.curve.modpro_pline.edge if self.edit else 0.5
        self.profile = [k for k, _n, _d in PROFILES].index(self.curve.modpro_pline.profile) if self.edit else 0
        if seam:
            self.seam()
        self.only = rivets and not hatch and not self.edit          # Rivet Line: a row of rivets, no groove behind it

    # ---- view
    def ray(self, x, y):
        co = Vector((x, y))
        return view3d_utils.region_2d_to_origin_3d(self.region, self.rv3d, co), view3d_utils.region_2d_to_vector_3d(self.region, self.rv3d, co)

    def to2d(self, w):
        return view3d_utils.location_3d_to_region_2d(self.region, self.rv3d, w)

    def hit(self, x, y):
        o, d = self.ray(x, y)
        return self.surf.ray(self.inv @ o, (self.inv.to_3x3() @ d).normalized())[0]

    def seen(self, p):
        """Is a point of the line on the side of the part that faces us?"""
        q = self.to2d(self.mw @ p)
        if q is None:
            return False
        o, d = self.ray(q.x, q.y)
        o, d = self.inv @ o, (self.inv.to_3x3() @ d).normalized()
        hit = self.surf.ray(o, d)[0]
        far = (p - o).dot(d)
        return hit is None or (hit - o).dot(d) > far - max(self.width * 2, max(self.target.dimensions) * 0.01)

    def point_at(self, reach=13):
        best = None
        for i, p in enumerate(self.pts):
            q = self.to2d(self.mw @ p)
            if q is not None and (q - self.mouse).length < reach and self.seen(p) and (q - self.mouse).length < reach:
                best, reach = i, (q - self.mouse).length
        return best

    def side_at(self, reach=9):
        """The side of the line under the mouse: a click there puts a point in."""
        n, best = len(self.pts), None
        for i in range(n if self.closed and n > 2 else n - 1):
            a, b = self.to2d(self.mw @ self.pts[i]), self.to2d(self.mw @ self.pts[(i + 1) % n])
            if a is None or b is None or (b - a).length < 1e-6:
                continue
            t = min(max((self.mouse - a).dot(b - a) / (b - a).length_squared, 0), 1)
            far = (a.lerp(b, t) - self.mouse).length
            if far < reach and self.seen(self.pts[i].lerp(self.pts[(i + 1) % n], t)):
                best, reach = i, far
        return best

    def straight(self, q):
        """Shift: 15 degree steps from the point before."""
        k = self.drag if self.drag is not None else len(self.pts)
        if k == 0 or not self.pts:
            return q
        a = self.pts[k - 1]
        n = self.surf.nearest(a)[1]
        u = Vector((1, 0, 0)) - n * n.x
        u = u.normalized() if u.length > 0.1 else (Vector((0, 1, 0)) - n * n.y).normalized()
        v, d = n.cross(u), q - a
        t = math.radians(15)
        t *= round(math.atan2(d.dot(v), d.dot(u)) / t)
        return Vector(self.surf.nearest(a + (u * math.cos(t) + v * math.sin(t)) * math.hypot(d.dot(u), d.dot(v)))[0])

    # ---- the line itself
    def update(self, context, final=True):
        """The groove follows the points."""
        n = len(self.pts)
        if n < 2:
            self.drop()
            return
        if not final and self.cost > self.SLOW:
            self.due = True
            return
        t = time.perf_counter()
        corner = self.corner if self.corner is not None else soft_corner(self.pts, self.closed and n > 2, self.width)
        if self.curve is None:
            d = defaults_for(self.target)
            row = dict(groove_on=False, rivet_sides=3, rivet_offset=0.0, rivet_size=d["rivet_size"] * 2, rivet_spacing=d["rivet_spacing"] * 1.6) \
                if self.only else {}
            self.curve = make_panel_line(context, self.target, self.pts, closed=self.closed and n > 2, hatch=self.hatch, rivets=self.rivets,
                                         width=self.width, depth=self.depth, corner=corner, edge=self.edge, profile=self.profile, **row)
        else:
            s = self.curve.modpro_pline
            set_points(self.curve, self.pts, self.closed and n > 2)
            for k, v in (("hatch", self.hatch and self.closed and n > 2), ("rivets", self.rivets), ("width", self.width), ("depth", self.depth), ("corner", corner), ("edge", self.edge), ("profile", self.profile)):
                s[k] = v
            rebuild(context, self.curve)
        context.view_layer.update()
        self.cost, self.due = time.perf_counter() - t, False

    def seam(self):
        """G: a hairline seam, two plates side by side; again: back to a groove."""
        d, now = seam_for(self.target), defaults_for(self.target)
        if self.profile == 2 and abs(self.width - d["width"]) < d["width"] * 0.01:
            d = dict(width=now["width"], depth=now["depth"], profile=0, edge=0.5)
        self.width, self.depth, self.profile, self.edge = d["width"], d["depth"], d["profile"], d["edge"]

    def drop(self):
        if self.curve is not None and not self.edit:
            remove_line(self.curve)
            self.curve = None

    def cancel(self, context):
        if self.edit:
            pts, vals, self.profile = self.before
            self.edge = vals["edge"]
            self.pts, self.closed = pts, vals["closed"]
            self.hatch, self.rivets, self.width, self.depth, self.corner = (vals[k] for k in ("hatch", "rivets", "width", "depth", "corner"))
            self.update(context)
        else:
            self.drop()
        return 'CANCEL'

    def take_out(self, context, i):
        if len(self.pts) <= 2 and self.edit:
            self.note = "a line needs two points"
            return
        self.pts.pop(i)
        self.near = self.drag = None
        self.update(context)

    def handle(self, context, ev):
        t, press = ev.type, ev.value == 'PRESS'
        if ev.alt or t in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not ev.ctrl or \
                t.startswith('NDOF') or t.startswith('NUMPAD_') and t[7:].isdigit():
            return 'PASS'
        self.mouse = Vector((ev.mouse_region_x, ev.mouse_region_y))
        if t in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'}:
            self.hover = self.hit(*self.mouse)
            if self.drag is not None and self.hover is not None:
                if not self.moved and (self.mouse - self.down).length < 4:
                    return 'RUN'
                self.moved = True
                self.pts[self.drag] = self.straight(self.hover) if ev.shift else self.hover.copy()
                self.update(context, False)
            elif self.drag is None:
                self.near = self.point_at()
                self.seg = self.side_at() if self.near is None else None
                if ev.shift and self.hover is not None and self.pts:
                    self.hover = self.straight(self.hover)
            return 'RUN'
        if t == 'LEFTMOUSE':
            if press:
                return self.click(context, ev)
            if self.drag is not None:
                first, self.drag = self.drag == 0 and not self.moved and self.fresh is False, None
                if first and not self.edit and not self.closed and len(self.pts) > 2:       # a click on the first point closes it
                    self.closed = True
                    self.update(context)
                elif self.moved or self.due:
                    self.update(context)
            return 'RUN'
        if not press:
            return 'RUN'
        self.note = ""
        if t in {'RET', 'NUMPAD_ENTER', 'SPACE'} or t == 'RIGHTMOUSE' and self.near is None:
            if self.due:
                self.update(context)
            return 'DONE' if self.curve is not None else 'CANCEL'
        if t in {'RIGHTMOUSE', 'X', 'DEL'} and self.near is not None:
            self.take_out(context, self.near)
        elif t == 'ESC':
            return self.cancel(context)
        elif t == 'BACK_SPACE' and self.pts:
            self.take_out(context, len(self.pts) - 1)
        elif t == 'C':
            self.closed = not self.closed
            self.update(context)
        elif t == 'H':
            self.hatch = not self.hatch
            self.closed = self.closed or self.hatch
            self.update(context)
        elif t == 'R':
            self.rivets = not self.rivets
            self.update(context)
        elif t == 'G':
            self.seam()
            self.update(context)
        elif t == 'P':
            self.profile = (self.profile + 1) % 3
            self.update(context)
        elif t in {'EQUAL', 'NUMPAD_PLUS', 'MINUS', 'NUMPAD_MINUS'}:
            k = 1.2 if t in {'EQUAL', 'NUMPAD_PLUS'} else 1 / 1.2
            self.width, self.depth = self.width * k, self.depth * k
            self.update(context)
        elif t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:   # with Ctrl
            now = self.corner if self.corner is not None else soft_corner(self.pts, self.closed, self.width) if len(self.pts) > 1 else self.width * 4
            self.corner = max(now, self.width) * 1.25 if t == 'WHEELUPMOUSE' else 0.0 if now < self.width * 1.3 else now / 1.25
            self.update(context)
        return 'RUN'

    def click(self, context, ev):
        self.near = self.point_at()
        self.seg = self.side_at() if self.near is None else None
        self.hover = self.hit(*self.mouse) or self.hover
        self.moved, self.down, self.fresh, self.note = False, self.mouse.copy(), False, ""
        if self.near is not None:
            self.drag = self.near
            return 'RUN'
        q = self.hit(*self.mouse)
        if q is None:
            return 'RUN'
        self.fresh = True
        if self.seg is not None:
            self.pts.insert(self.seg + 1, q)
            self.drag = self.seg + 1
        elif self.edit and self.closed:
            self.note = "click on the line to put a point in"
            return 'RUN'
        else:
            q = self.straight(q) if ev.shift else q
            a, b = (self.to2d(self.mw @ p) for p in (self.pts[0], self.pts[-1])) if len(self.pts) > 1 else (None, None)
            if self.edit and a is not None and b is not None and (a - self.mouse).length < (b - self.mouse).length:
                self.pts.insert(0, q)                   # an open line grows at the nearer end
                self.drag = 0
            else:
                self.pts.append(q)
                self.drag = len(self.pts) - 1
        self.near, self.seg = self.drag, None
        self.update(context)
        return 'RUN'

    def readout(self):
        from .modalkeys import unit
        kind = "Hatch" if self.hatch and self.closed else "Rivet Line" if self.only and self.rivets else "Panel Line"
        rows = [("Points", f"{len(self.pts)} · {'closed' if self.closed else 'open'}"), ("Width", f"{unit(self.width)} · {PROFILES[self.profile][1].lower()}"),
                ("Corners", "as drawn" if self.corner == 0 else unit(self.corner) if self.corner else "soft")]
        if self.rivets:
            rows.append(("Rivets", "on"))
        return kind, "EDIT" if self.edit else "DRAW", rows, [
            ("LMB", "point, or drag one"), ("on the line", "put a point in"), ("RMB / X on a point", "take it out"), ("Shift", "15° steps"),
            ("C", "close"), ("Ctrl+Wheel", "corner radius"), ("+ −", "width"), ("G", "hairline seam"), ("P", "round / V / square"), ("H", "hatch"), ("R", "rivets"), ("Enter", "done"), ("Esc", "cancel")]


def draw_line(L):
    import gpu as G
    w = lambda p: tuple(L.mw @ p)           # noqa: E731
    pts = [w(p) for p in L.pts]
    line = list(pts)
    if L.closed and len(pts) > 2:
        line.append(pts[0])
    G.state.blend_set('ALPHA')
    G.state.depth_test_set('NONE')
    try:
        sh = G.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        sh.uniform_float("viewportSize", G.state.viewport_get()[2:])
        rows = [(line, (1.0, 0.78, 0.2, 0.9))]
        if L.hover is not None and L.drag is None and L.near is None and L.seg is None and pts and not (L.edit and L.closed):
            rows.append(([pts[-1], w(L.hover)], (1.0, 0.78, 0.2, 0.4)))
        if L.seg is not None and L.drag is None:
            rows.append(([pts[L.seg], pts[(L.seg + 1) % len(pts)]], (0.29, 0.87, 0.5, 1.0)))
        for r, c in rows:
            if len(r) > 1:
                b = batch_for_shader(sh, 'LINE_STRIP', {"pos": r})
                for col, wide in (((0, 0, 0, 0.45 * c[3]), 3.5), (c, 1.6)):
                    sh.uniform_float("color", col)
                    sh.uniform_float("lineWidth", wide)
                    b.draw(sh)
        sh = G.shader.from_builtin('POINT_UNIFORM_COLOR')
        dots = [(p, (0.29, 0.87, 0.5, 1) if i in {L.near, L.drag} else (1, 1, 1, 1), 12 if i in {L.near, L.drag} else 8) for i, p in enumerate(pts)]
        if L.hover is not None and L.drag is None and L.near is None:
            dots.append((w(L.hover), (1.0, 0.78, 0.2, 1), 7))
        for p, c, size in dots:
            for col, more in (((0, 0, 0, 0.6), 3), (c, 0)):
                G.state.point_size_set(size + more)
                sh.uniform_float("color", col)
                batch_for_shader(sh, 'POINTS', {"pos": [p]}).draw(sh)
    finally:
        G.state.point_size_set(1.0)
        G.state.depth_test_set('NONE')
        G.state.blend_set('NONE')


class MODPRO_OT_panel_line_draw(bpy.types.Operator):
    """Draw a panel line on the part: click points on its surface, the groove is cut while you draw. Drag a point to move it, click
on the line to put one in, right click on one to take it out. C closes it, H makes it a hatch, R adds rivets"""
    bl_idname = "modpro.panel_line_draw"
    bl_label = "Draw Panel Line"
    bl_options = {'REGISTER', 'UNDO'}

    hatch: BoolProperty(name="Hatch", default=False, options={'SKIP_SAVE'})
    rivets: BoolProperty(name="Rivets", default=False, options={'SKIP_SAVE'})
    edit: BoolProperty(name="Edit", default=False, options={'SKIP_SAVE', 'HIDDEN'})
    seam: BoolProperty(name="Seam", default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and context.mode == 'OBJECT' and (o.type == 'MESH' or owner_of(o) is not None) and context.area \
            and context.area.type == 'VIEW_3D'

    @staticmethod
    def picked(o):
        """The line to edit: the active one, or the newest on the active part."""
        c = owner_of(o)
        if c is not None:
            return c
        mine = [x for x in bpy.data.objects if x.type == 'CURVE' and x.modpro_pline.target is o]
        return max(mine, key=lambda x: x.name) if mine else None

    def invoke(self, context, event):
        o = context.active_object
        c = self.picked(o) if self.edit else None
        if self.edit and c is None:
            self.report({'WARNING'}, "No panel line here yet: draw one first")
            return {'CANCELLED'}
        target = c.modpro_pline.target if c is not None else owner_of(o).modpro_pline.target if owner_of(o) is not None else o
        region = context.region if context.region.type == 'WINDOW' else next(r for r in context.area.regions if r.type == 'WINDOW')
        self.line = Line(context, target, region, context.space_data.region_3d, c, self.hatch, self.rivets, self.seam)
        add = bpy.types.SpaceView3D.draw_handler_add
        _draw["handles"] = [add(self._view, (context.area,), 'WINDOW', 'POST_VIEW'), add(self._card, (context.area,), 'WINDOW', 'POST_PIXEL')]
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _view(self, area):
        try:
            if bpy.context.area == area:
                draw_line(self.line)
        except Exception as e:                          # a drawing error must not stop the tool
            print("Mako panel line:", e)

    def _card(self, area):
        from . import modalkeys as MK
        try:
            if bpy.context.area == area:
                L = self.line
                title, chip, rows, keys = L.readout()
                MK.draw_card(L.region, L.mouse, title, chip, rows, keys, True, L.note)
        except Exception as e:
            print("Mako panel line:", e)

    def _end(self, context):
        _stop_drawing()
        if context.area is not None:
            context.area.tag_redraw()

    def cancel(self, context):
        self._end(context)

    def modal(self, context, event):
        L = self.line
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS' and L.drag is None:
            from .modalkeys import over_ui
            if over_ui(context, event):                 # the panel or a balloon: done here, and the click goes there
                self._end(context)
                return {'FINISHED' if L.curve is not None else 'CANCELLED', 'PASS_THROUGH'}
        try:
            r = L.handle(context, event)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self._end(context)
            self.report({'ERROR'}, f"Panel Line stopped: {e}")
            return {'FINISHED'} if L.curve is not None else {'CANCELLED'}
        if context.area is not None:
            context.area.tag_redraw()
        if r == 'PASS':
            return {'PASS_THROUGH'}
        if r == 'RUN':
            return {'RUNNING_MODAL'}
        self._end(context)
        if r == 'CANCEL':
            return {'CANCELLED'}
        for o in context.selected_objects:
            o.select_set(False)
        L.curve.select_set(True)
        context.view_layer.objects.active = L.curve
        self.report({'INFO'}, "Panel line ready · Edit Line Points opens it again")
        return {'FINISHED'}


_draw = {"handles": []}


def _stop_drawing():
    for h in _draw["handles"]:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
        except (ValueError, RuntimeError):
            pass
    _draw["handles"] = []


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
    col.prop(s, "edge")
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
    box.operator("modpro.panel_line_draw", text="Edit Line Points", icon='EDITMODE_HLT').edit = True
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
    _stop_drawing()
    del bpy.types.Object.modpro_pline
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
