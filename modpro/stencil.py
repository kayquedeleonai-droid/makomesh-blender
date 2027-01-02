# Mako Mesh — Stencil engine: turns a catalog shape into a smooth live cutter, on flat or curved surfaces
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""The engine behind Pattern Fill and Detail Stamp.

- Mesher: every piece of a shape is a stack of outlines (its profile: lip, wall, floor fillet), smooth-shaded, with only
  real corners sharp. On a curved surface the whole shape is laid on it (Wrap: a small geodesic grid), so lips, walls
  and floors follow a cylinder or a sphere.
- One geometry-node modifier per stencil: it cuts the pieces (each depth is its own operand, so steps can overlap), then
  adds the solids (tubes, screw heads). On an open surface (a plane) a hole is a hole: its deep walls are left out."""
import math

import bpy
from mathutils import Matrix, Vector
from mathutils.geometry import delaunay_2d_cdt, intersect_point_tri_2d

PART = "mk_part"          # face attribute: which operand of the node group a face belongs to
SLAB = "mk_slab"                         # faces that only close a sheet while it is cut
DEEP = "mk_deep"          # face attribute: wall / floor of a through piece (left out on an open surface)
MAX_ADD = 24


# ---------------------------------------------------------------- curved surfaces
class Wrap:
    """Lays flat (x, y) on a surface: a grid walked along it from the middle, step by step, so lengths stay true."""

    def __init__(self, surf, c, n, u, hx, hy, cells=10):
        self.surf = surf
        c, n = surf.nearest(Vector(c))
        c, n = Vector(c), Vector(n).normalized()
        u = (Vector(u) - n * Vector(u).dot(n)).normalized()
        self.n0, self.u0, self.c0 = n, u, c
        self.step = max(hx, hy) / cells
        self.nx, self.ny = (max(2, math.ceil(h / self.step - 1e-6)) + 1 for h in (hx, hy))
        self.grid = {}
        self.cache = {}
        self.turn = 0.0                        # the sharpest bend between two neighbours of the grid
        for sy in (1, -1):
            p, nn, uu = c, n, u
            for j in range(self.ny + 1):
                if j:
                    p, nn, uu = self._walk(p, nn, uu, nn.cross(uu) * sy)
                if j or sy == 1:
                    for sx in (1, -1):
                        q, m, w = p, nn, uu
                        for i in range(self.nx + 1):
                            if i:
                                q, m, w = self._walk(q, m, w, w * sx)
                            self.grid[(i * sx, j * sy)] = (q, m)

    def _walk(self, p, n, u, d):
        k = 4
        for _ in range(k):
            d = (d - n * d.dot(n)).normalized()
            q, m = self.surf.nearest(p + d * self.step / k)
            q, m = Vector(q), Vector(m).normalized()
            self.turn = max(self.turn, n.angle(m, 0.0) if n.length else 0.0)
            short = (q - p).length
            if 0 < short < self.step / k * 0.999:            # the nearest point falls a little short on a curve
                q, m = self.surf.nearest(p + (q - p) * (self.step / k / short))
                q, m = Vector(q), Vector(m).normalized()
            ax = n.cross(m)
            if ax.length > 1e-9:
                r = Matrix.Rotation(n.angle(m), 3, ax)
                d, u = r @ d, r @ u
            p, n = q, m
        return p, n, (u - n * u.dot(n)).normalized()

    def flat(self):
        """Is the surface a plane under the whole grid?"""
        tol = self.step * 1e-3
        return all(abs((p - self.c0).dot(self.n0)) < tol for p, _m in self.grid.values())

    def hard(self):
        """A hard edge runs under the grid: laying the shape over it would fold it."""
        return self.turn > 0.6

    def sag(self):
        return max(abs((p - self.c0).dot(self.n0)) for p, _m in self.grid.values())

    def at(self, x, y):
        key = (round(x / self.step, 7), round(y / self.step, 7))
        got = self.cache.get(key)
        if got:
            return got
        fx = min(max(key[0], -self.nx), self.nx - 1e-9)
        fy = min(max(key[1], -self.ny), self.ny - 1e-9)
        i, j = math.floor(fx), math.floor(fy)
        a, b = fx - i, fy - j
        g = self.grid
        w = (((i, j), (1 - a) * (1 - b)), ((i + 1, j), a * (1 - b)), ((i, j + 1), (1 - a) * b), ((i + 1, j + 1), a * b))
        p = sum((g[k][0] * t for k, t in w), Vector())
        n = sum((g[k][1] * t for k, t in w), Vector()).normalized()
        q = self.surf.nearest(p)[0]
        got = self.cache[key] = (Vector(q), n)
        return got


    def many(self, xy, exact=True):
        """(points, normals) as arrays for an (n, 2) array. exact: pressed onto the surface, else read off the grid."""
        import numpy as np
        if getattr(self, "table", None) is None:
            t = np.empty((2 * self.nx + 1, 2 * self.ny + 1, 6))
            for (i, j), (p, n) in self.grid.items():
                t[i + self.nx, j + self.ny] = (*p, *n)
            self.table = t
        fx = np.clip(xy[:, 0] / self.step, -self.nx, self.nx - 1e-9)
        fy = np.clip(xy[:, 1] / self.step, -self.ny, self.ny - 1e-9)
        i, j = np.floor(fx).astype(int), np.floor(fy).astype(int)
        a, b = (fx - i)[:, None], (fy - j)[:, None]
        i, j, t = i + self.nx, j + self.ny, self.table
        r = t[i, j] * (1 - a) * (1 - b) + t[i + 1, j] * a * (1 - b) + t[i, j + 1] * (1 - a) * b + t[i + 1, j + 1] * a * b
        co, no = r[:, :3], r[:, 3:]
        no = no / np.maximum(np.linalg.norm(no, axis=1), 1e-12)[:, None]
        if exact:
            _u, first, back = np.unique(np.round(xy / (self.step * 1e-6)), axis=0, return_index=True, return_inverse=True)
            near = getattr(self.surf, "point", None) or (lambda p: self.surf.nearest(p)[0])
            co = np.array([near(Vector(p))[:] for p in co[first].tolist()])[back.reshape(-1)]
        return co, no


class Flat:
    def __init__(self, c, n, u):
        self.c0, self.n0, self.u0 = Vector(c), Vector(n), Vector(u)
        self.v0 = self.n0.cross(self.u0)
        self.step = None

    def at(self, x, y):
        return self.c0 + self.u0 * x + self.v0 * y, self.n0

    def many(self, xy, exact=True):
        import numpy as np
        co = np.array(self.c0) + xy[:, :1] * np.array(self.u0) + xy[:, 1:] * np.array(self.v0)
        return co, np.broadcast_to(np.array(self.n0), co.shape)


# ---------------------------------------------------------------- profiles: [(height, growth)] from top to bottom
def _arc(k, n):
    return math.pi / 2 * k / n


def cut_profile(depth, edge, style, top, floor=0.0, seg=6, base=0.0, bottom=None):
    """A recess: lip (sharp, chamfer or round), wall, floor with a small fillet. bottom: a hole goes there instead."""
    low = base - depth if bottom is None else bottom
    e = 0.0 if style == 'SHARP' else edge
    if e <= 0:
        rows = [(top, 0.0)]
    elif style == 'ROUND':
        lip = [(-e + e * math.cos(_arc(k, seg)), e - e * math.sin(_arc(k, seg))) for k in range(seg + 1)]
        (h0, g0), (h1, g1) = lip[0], lip[1]
        # the lip crosses the surface at a slant: an outline lying exactly on it would make degenerate faces
        rows = [(top, g0 + (g0 - g1) * 0.15), (base + h0 + (h0 - h1) * 0.15, g0 + (g0 - g1) * 0.15)]
        rows += [(base + h, g) for h, g in lip[1:]]
    else:
        rows = [(top, e * 1.15), (base + e * 0.15, e * 1.15), (base - e, 0.0)]
    f = floor if bottom is None else 0.0
    if f > 0:
        n = max(3, seg // 2)
        rows += [(low + f - f * math.sin(_arc(k, n)), -(f - f * math.cos(_arc(k, n)))) for k in range(n + 1)]
    else:
        rows.append((low, 0.0))
    return rows


def solid_profile(lo, hi, prof, w, edge, seg=6):
    """Something that stands up: a small round lip, a full half-round (tube) or a shallow dome."""
    if prof == 'TUBE':
        r, n = w / 2 * 0.96, seg * 2
        cap = [(hi - r + r * math.sin(a), -(r - r * math.cos(a))) for a in (math.pi / 2 * (0.97 - 0.97 * k / n) for k in range(n + 1))]
    elif prof == 'DOME':
        r, n = w / 2 * 0.985, seg * 2
        d = min(w * 0.22, (hi - lo) * 0.45)
        cap = [(hi - d + d * math.sin(a), -(r - r * math.cos(a))) for a in (math.pi / 2 * (0.98 - 0.98 * k / n) for k in range(n + 1))]
    else:
        e = min(edge, (hi - lo) * 0.4, w * 0.3)
        cap = [(hi - e + e * math.sin(a), -(e - e * math.cos(a))) for a in (math.pi / 2 * (1 - k / seg) for k in range(seg + 1))]
    return cap + [(lo, 0.0)]


# ---------------------------------------------------------------- mesher
class Mesher:
    """Points are kept as (x, y, height) over the ground and laid on it all at once, in mesh()."""

    def __init__(self):
        self.src, self.faces, self.part, self.deep, self.tiles = [], [], [], [], []

    def _row(self, _ground, pts, h):
        i0 = len(self.src)
        self.src += [(p.x, p.y, h) for p in pts]
        return list(range(i0, len(self.src)))

    def _face(self, f, part, deep):
        self.faces.append(f)
        self.part.append(part)
        self.deep.append(deep)

    def _skin(self, a, b, part, deep):
        for i in range(len(a)):
            j = (i + 1) % len(a)
            self._face((b[i], b[j], a[j], a[i]), part, deep)

    def _cap(self, ground, row, pts, h, up, part, deep, hole=None, hole_pts=None):
        def add(f):
            self._face(tuple(f) if up else tuple(reversed(f)), part, deep)
        if ground.step is None:
            if hole is None:
                add(row)
            else:
                for i in range(len(row)):
                    j = (i + 1) % len(row)
                    add((row[i], row[j], hole[j], hole[i]))
            return
        step = ground.step
        xs, ys = [p.x for p in pts], [p.y for p in pts]
        ids, flat = list(row), list(pts)
        edges = []
        if hole is not None:
            k = len(flat)
            ids += hole
            flat += hole_pts
            edges = [(k + i, k + (i + 1) % len(hole)) for i in range(len(hole))]
        keep = step * 0.45
        near = {}
        for p in flat:
            near.setdefault((math.floor(p.x / keep), math.floor(p.y / keep)), []).append(p)
        grid = []
        for i in range(math.ceil(min(xs) / step), math.floor(max(xs) / step) + 1):
            for j in range(math.ceil(min(ys) / step), math.floor(max(ys) / step) + 1):
                q = Vector((i * step, j * step))
                a, b = math.floor(q.x / keep), math.floor(q.y / keep)
                if inside(pts, q) and not (hole_pts and inside(hole_pts, q)) and not any(
                        (q - p).length < keep for s in (-1, 0, 1) for t in (-1, 0, 1) for p in near.get((a + s, b + t), ())):
                    grid.append(q)
        out = delaunay_2d_cdt(flat + grid, edges, [list(range(len(pts)))], 1, step * 1e-6)
        new = self._row(ground, grid, h)
        ids += new
        names = []
        for k, src in enumerate(out[3]):
            names.append(ids[src[0]] if src else self._row(ground, [Vector(out[0][k])], h)[0])
        for f in out[2]:
            mid = sum((Vector(out[0][k]) for k in f), Vector((0, 0))) / len(f)
            if hole_pts and inside(hole_pts, mid):
                continue
            add([names[k] for k in f])

    def _many(self, ground, rows, part, deep, lip, many):
        """An outline with any number of holes (rings run with the solid on their left)."""
        from .facegrid import sheet
        every = [rows, *many]
        if ground.step is not None:
            out = []
            for z in every:
                cuts = [max(1, math.ceil((p - z[-1][1][i - 1]).length / (ground.step * 0.8))) for i, p in enumerate(z[-1][1])]
                out.append([(h, _split(r, cuts)) for h, r in z])
            every = out
        idx = [[self._row(ground, r, h) for h, r in z] for z in every]
        for ring in idx:
            for k, (a, b) in enumerate(zip(ring, ring[1:])):
                self._skin(a, b, part, deep and k >= lip)
        for level, up in ((0, True), (-1, False)):
            rings, h = [z[level][1] for z in every], every[0][level][0]
            far = 1e9 if ground.step is None else ground.step
            more, tris = sheet(rings, (far, far))
            names = [i for ring in idx for i in ring[level]] + self._row(ground, more, h)
            for t in tris:
                self._face(tuple(names[i] for i in (t if up else reversed(t))), part, deep and not up)

    def piece(self, ground, rows, part, deep=False, lip=0, holes=None, many=()):
        """rows: [(height, outline)] top to bottom; holes: the same for the island left standing in the middle.
        lip: the first rows that stay on an open surface. many: any number of holes, as rows like those of the outline."""
        if many:
            return self._many(ground, rows, part, deep, lip, many)
        if ground.step is not None:
            cuts = [max(1, math.ceil((p - rows[-1][1][i - 1]).length / (ground.step * 0.8))) for i, p in enumerate(rows[-1][1])]
            rows = [(h, _split(r, cuts)) for h, r in rows]
            holes = [(h, _split(r, cuts)) for h, r in holes] if holes else None
        ring = [self._row(ground, r, h) for h, r in rows]
        for k, (a, b) in enumerate(zip(ring, ring[1:])):
            self._skin(a, b, part, deep and k >= lip)
        if holes is None:
            self._cap(ground, ring[0], rows[0][1], rows[0][0], True, part, False)
            self._cap(ground, ring[-1], rows[-1][1], rows[-1][0], False, part, deep)
            return
        inner = [self._row(ground, r, h) for h, r in holes]
        for a, b in zip(inner, inner[1:]):
            self._skin(b, a, part, False)
        self._cap(ground, ring[0], rows[0][1], rows[0][0], True, part, False, inner[0], holes[0][1])
        self._cap(ground, ring[-1], rows[-1][1], rows[-1][0], False, part, False, inner[-1], holes[-1][1])

    def repeat(self, proto, spots):
        """Copies of what another Mesher holds, at these (x, y): a pattern is made once and laid out with arrays."""
        self.tiles.append((proto, spots))

    def mesh(self, name, ground, sharp=0.56, exact=True):
        import numpy as np
        srcs, totals, corners, parts, deeps, base = [], [], [], [], [], 0
        for m, spots in [(self, [(0.0, 0.0)])] * bool(self.faces) + self.tiles:
            src = np.array(m.src, float).reshape(-1, 3)
            total = np.array([len(f) for f in m.faces], np.int32)
            flat = np.fromiter((i for f in m.faces for i in f), np.int32, int(total.sum()))
            at = np.array(spots, float).reshape(-1, 2)
            n, k = len(at), len(src)
            big = np.tile(src, (n, 1))
            big[:, :2] += np.repeat(at, k, axis=0)
            srcs.append(big)
            totals.append(np.tile(total, n))
            corners.append(np.tile(flat, n) + np.repeat(np.arange(n, dtype=np.int32) * k, len(flat)) + base)
            parts.append(np.tile(np.array(m.part, np.int32), n))
            deeps.append(np.tile(np.array(m.deep, np.int32), n))
            base += n * k
        src, total, corner = np.vstack(srcs), np.concatenate(totals), np.concatenate(corners).astype(np.int32)
        self.src = src
        me = bpy.data.meshes.new(name)
        me.vertices.add(len(src))
        me.vertices.foreach_set("co", lay(src, ground, exact).astype(np.float32).ravel())
        me.loops.add(len(corner))
        me.loops.foreach_set("vertex_index", corner)
        me.polygons.add(len(total))
        me.polygons.foreach_set("loop_start", np.concatenate(([0], np.cumsum(total)[:-1])).astype(np.int32))
        me.update(calc_edges=True)
        for key, vals in ((PART, parts), (DEEP, deeps)):
            a = me.attributes.new(key, 'INT', 'FACE')
            a.data.foreach_set("value", np.concatenate(vals))
        me.polygons.foreach_set("use_smooth", np.ones(len(me.polygons), bool))
        me.update()
        if hasattr(me, "set_sharp_from_angle"):
            me.set_sharp_from_angle(angle=sharp)
        return me


def lay(src, ground, exact=True):
    """Points (x, y, height) on a ground."""
    co, no = ground.many(src[:, :2], exact)
    drop = getattr(ground, "drop", None)
    if drop is not None:                                # the far end of a hole lies straight below its rim: along the
        import numpy as np                              # surface's own normals the walls would meet and turn inside out
        # (only a stencil has this: its own frame looks along z; the facet under it may lean a little)
        no = np.where(src[:, 2:] < drop, np.array((0.0, 0.0, 1.0))[None], no)
    return co + no * src[:, 2:]


def thin_out(rings, tol):
    """The indices worth keeping of rings that share their numbering: what lies within tol of a straight line goes."""
    n = len(rings[0])
    ptss = [[(p.x, p.y) for p in r] for r in rings]

    def near(a, b):
        for r in ptss:
            (ax, ay), (bx, by) = r[a], r[b % n]
            dx, dy = bx - ax, by - ay
            ln = math.hypot(dx, dy)
            for k in range(a + 1, b):
                x, y = r[k][0] - ax, r[k][1] - ay
                t = (x * dx + y * dy) / ln / ln if ln > 1e-12 else 0.0
                if ln < 1e-12 or not -1e-6 <= t <= 1.000001 or abs(dx * y - dy * x) > tol * ln:
                    return False
        return True
    keep, i = [], 0
    while i < n:
        keep.append(i)
        j = i + 1
        while j < n and near(i, j + 1):
            j += 1
        i = j
    return keep if len(keep) >= 3 else list(range(n))


def _split(ring, cuts):
    out = []
    for i, p in enumerate(ring):
        a = ring[i - 1]
        out += [a.lerp(p, k / cuts[i]) for k in range(1, cuts[i] + 1)]
    return out


def inside(ring, q):
    odd = False
    for i, b in enumerate(ring):
        a = ring[i - 1]
        if (a.y > q.y) != (b.y > q.y) and q.x < (b.x - a.x) * (q.y - a.y) / (b.y - a.y) + a.x:
            odd = not odd
    return odd


# ---------------------------------------------------------------- the live modifier
def node_group(cutter, operation, cuts, adds, solver='MANIFOLD', open_=0.0, key=PART, add_from=None):
    """cuts / adds: how many operands cut and how many are added (face attribute mk_part: 0.. cuts, then adds)."""
    from . import hs_tools as HS
    g = HS._seam_group(cutter, operation)          # part, cutter, mirrored parts and the seam mark: as every cut
    g["modpro_stencil"] = True
    n, L = g.nodes, g.links.new
    first = n["Boolean"]
    ids = {i.identifier for i in first.bl_rna.properties["solver"].enum_items}
    solver = solver if solver in ids else 'EXACT'
    first.solver = solver
    src = next(x for x in n if x.bl_idname == 'GeometryNodeFlipFaces').outputs[0]
    attr = n.new('GeometryNodeInputNamedAttribute')
    attr.data_type = 'INT'
    attr.inputs["Name"].default_value = key

    def operand(k):
        eq = n.new('FunctionNodeCompare')
        eq.data_type, eq.operation = 'INT', 'EQUAL'
        a, b = _ab(eq)
        L(next(x for x in attr.outputs if x.enabled), a)
        b.default_value = k
        sep = n.new('GeometryNodeSeparateGeometry')
        sep.domain = 'FACE'
        L(src, sep.inputs["Geometry"])
        L(eq.outputs[0], sep.inputs["Selection"])
        return sep.outputs["Selection"]
    store = next(x for x in n if x.bl_idname == 'GeometryNodeStoreNamedAttribute')
    if open_:
        # a sheet is cut as a slab: a copy of it, moved inwards, and the sides close it. They are dropped afterwards, so
        # the cut itself is always made on a solid (on an open mesh it loses floors and leaves ragged edges).
        gi = next(x for x in n if x.bl_idname == 'NodeGroupInput').outputs[0]
        to = next(ln.to_socket for ln in gi.links)
        for ln in list(gi.links):
            g.links.remove(ln)
        ex = n.new('GeometryNodeExtrudeMesh')
        ex.inputs["Offset Scale"].default_value = -float(open_)
        ex.inputs["Individual"].default_value = False
        mark = n.new('GeometryNodeStoreNamedAttribute')
        mark.data_type, mark.domain = 'INT', 'FACE'
        mark.inputs["Name"].default_value = SLAB
        next(x for x in mark.inputs if x.name == "Value" and x.enabled).default_value = 1
        turn = n.new('GeometryNodeFlipFaces')
        both = n.new('GeometryNodeJoinGeometry')
        weld = n.new('GeometryNodeMergeByDistance')
        weld.inputs["Distance"].default_value = max(float(open_) * 1e-3, 2e-7)      # smaller ones weld nothing in Blender 4.5
        L(gi, ex.inputs["Mesh"])
        L(ex.outputs["Mesh"], mark.inputs["Geometry"])
        L(mark.outputs[0], turn.inputs[0])
        L(turn.outputs[0], both.inputs[0])
        L(gi, both.inputs[0])
        L(both.outputs[0], weld.inputs["Geometry"])
        L(weld.outputs[0], to)
    if cuts + adds > 1 or add_from is not None:
        sock = first.inputs[1]
        for ln in [ln for ln in sock.links if ln.from_node.bl_idname == 'GeometryNodeFlipFaces']:
            g.links.remove(ln)
        for k in range(cuts):
            L(operand(k), sock)
    def crisp(boo):
        """Where two pieces meet there is a real edge: without it smooth shading runs from a floor into a hole."""
        sm = n.new('GeometryNodeSetShadeSmooth')
        sm.domain = 'EDGE'
        L(boo.outputs["Mesh"], sm.inputs[0])
        L(boo.outputs["Intersecting Edges"], sm.inputs["Selection"])
        sm.inputs["Shade Smooth"].default_value = False
        return sm.outputs[0]
    def safe(boo):
        """A result that lost most of the part is a solver that gave up (a cut that just touches another): made again with
        the slower solver. That one only runs when it is needed."""
        if solver == 'EXACT':
            return crisp(boo)
        def area(sock):
            f, st = n.new('GeometryNodeInputMeshFaceArea'), n.new('GeometryNodeAttributeStatistic')
            st.data_type, st.domain = 'FLOAT', 'FACE'
            L(sock, st.inputs["Geometry"])
            L(f.outputs[0], next(x for x in st.inputs if x.name == "Attribute" and x.enabled))
            return next(x for x in st.outputs if x.name == "Sum" and x.enabled)
        part = next(iter(boo.inputs[0].links), None) or boo.inputs[1].links[-1 if boo.operation != 'UNION' else 0]
        body = part.from_socket if boo.inputs[0].links else None
        if body is None:                                # a union has one list: the part is the link that is not the cutter
            body = next((ln.from_socket for ln in boo.inputs[1].links if ln.from_node is not src_node and ln.from_node.bl_idname != 'GeometryNodeSeparateGeometry'), None)
        if body is None:
            return crisp(boo)
        b2 = n.new('GeometryNodeMeshBoolean')
        b2.name = boo.name + " Safe"
        b2.operation, b2.solver = boo.operation, 'EXACT'
        for i in (0, 1):
            for ln in list(boo.inputs[i].links):
                L(ln.from_socket, b2.inputs[i])
        less, half = n.new('FunctionNodeCompare'), n.new('ShaderNodeMath')
        less.data_type, less.operation = 'FLOAT', 'LESS_THAN'
        half.operation = 'MULTIPLY'
        half.inputs[1].default_value = 0.6
        L(area(body), half.inputs[0])
        L(area(boo.outputs["Mesh"]), _ab(less)[0])
        L(half.outputs[0], _ab(less)[1])
        sw = n.new('GeometryNodeSwitch')
        sw.input_type = 'GEOMETRY'
        L(less.outputs[0], next(x for x in sw.inputs if x.name == "Switch" and x.enabled))
        L(crisp(boo), next(x for x in sw.inputs if x.name == "False" and x.enabled))
        L(crisp(b2), next(x for x in sw.inputs if x.name == "True" and x.enabled))
        return next(x for x in sw.outputs if x.enabled)
    src_node = src.node
    out = safe(first)
    if adds:
        u = n.new('GeometryNodeMeshBoolean')
        u.name = "Add"
        u.operation, u.solver = 'UNION', solver
        L(out, u.inputs[1])
        for k in range(cuts, cuts + adds):
            L(operand(k if add_from is None else add_from + k - cuts), u.inputs[1])
        out = safe(u)
    if open_:
        for key in (DEEP, SLAB):
            deep = n.new('GeometryNodeInputNamedAttribute')
            deep.data_type = 'INT'
            deep.inputs["Name"].default_value = key
            gt = n.new('FunctionNodeCompare')
            gt.data_type, gt.operation = 'INT', 'GREATER_THAN'
            L(next(x for x in deep.outputs if x.enabled), _ab(gt)[0])
            dl = n.new('GeometryNodeDeleteGeometry')
            dl.domain = 'FACE'
            L(out, dl.inputs["Geometry"])
            L(gt.outputs[0], dl.inputs["Selection"])
            out = dl.outputs[0]
    L(out, store.inputs["Geometry"])
    last = store.outputs[0]
    for key in (PART, DEEP, SLAB, "mk_slot"):
        rm = n.new('GeometryNodeRemoveAttribute')
        rm.inputs["Name"].default_value = key
        L(last, rm.inputs["Geometry"])
        last = rm.outputs[0]
    last.node.name = "Cut Out"
    L(last, next(x for x in n if x.bl_idname == 'NodeGroupOutput').inputs[0])
    g["mk_ops"] = (cuts, adds)
    return g


def _ab(node):
    """The two live inputs of a Compare node (older Blenders list the sockets of every data type)."""
    on = [s for s in node.inputs if s.enabled and s.name in {"A", "B"}]
    return on[0], on[1]


def is_stencil(m):
    return m.type == 'NODES' and m.node_group is not None and bool(m.node_group.get("modpro_stencil"))


NORMALS = "MP Stencil Normals"


def tidy_normals(target):
    """Flat floors and plates read flat, without a grey gradient from their rounded lips: weighted normals at the end
    of the stack while the part has stencils. A Weighted Normal of the user's own is left alone."""
    from . import hs_tools as HS
    mods = target.modifiers
    mine = mods.get(NORMALS)
    if not any(is_stencil(m) for m in mods):
        if mine is not None:
            mods.remove(mine)
        return
    if any(m.type == 'WEIGHTED_NORMAL' and m.name != NORMALS for m in mods):
        if mine is not None:
            mods.remove(mine)
        return
    if mine is None:
        mine = mods.new(NORMALS, 'WEIGHTED_NORMAL')
        mine.keep_sharp = True
        mine.show_expanded = False
    last = len(mods) - 1 - (mods.get(HS.SHADE_RES) is not None) - sum(getattr(m, "use_pin_to_last", False) for m in mods)
    if mods.find(NORMALS) != last:
        mods.move(mods.find(NORMALS), last)


def set_modifier(target, cutter, operation, cuts, adds, solver='MANIFOLD'):
    """Make or remake the stencil's modifier on the part (same place, name and switches)."""
    from . import hs_tools as HS
    closed = HS._is_closed(target)
    g = node_group(cutter, operation, cuts, adds, solver, 0.0 if closed else cutter.data.get("mk_low", 0.1) * 1.5)
    m = next((m for m, c, _o in HS.cut_mods(target) if c is cutter), None)
    if m is not None and m.type == 'BOOLEAN':
        target.modifiers.remove(m)
        m = None
    if m is None:
        m = target.modifiers.new(f"Cut {cutter.name}", 'NODES')
        m.node_group = g
        HS._place_cut(target, m)
        HS.ensure_clean_shading(target)
        tidy_normals(target)
    else:
        from . import cutpass
        old = m.node_group
        cutpass.keep_mode(target, m, old, g)
        m.node_group = g
        if old is not None and old.users == 0:
            bpy.data.node_groups.remove(old)
    HS.set_boolean_flags(m, target, None)
    return m
