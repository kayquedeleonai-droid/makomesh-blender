"""Quad Draw: retopology drawn on the live surface (like Maya's Quad Draw).

Click             : drop a dot on the live surface (or drag an existing vertex over it; let go on another
                    vertex and they weld, the target lights up before you let go)
Shift + click     : fill a quad from the 4 nearest open points (3 makes a triangle); the quad is previewed.
                    By an open corner of a quad (and no free dot under the mouse) the quad is completed with
                    a new point where the mouse is
Shift + drag      : relax brush, evens out the quads under the brush and sticks them to the surface
Ctrl + hover/click: by an inner edge: preview and insert an edge loop through it (like Maya).
                    By a border edge: extend it toward the mouse; keep dragging to lay a whole strip
Tab + drag        : extend the nearest border edge (Maya's Tab extend)
Alt (or Ctrl+Shift): the face under the mouse turns red; click deletes it (or the loose dot)
Over a vertex     : it lights up; press and drag to move it
L                 : insert an edge loop through the edge under the mouse
X                 : live symmetry on X (a mirror with clipping: draw one half, the other follows)
R                 : relax everything ·  [ ] : brush size
P                 : draw on a plane instead of the Live surface (no Live part: always on the plane).
                    The plane faces the view and goes through the 3D cursor: poly-by-poly modelling over a
                    model sheet, laying out the edge flow without a sculpt underneath
Right click / Esc / Enter: done
"""

import bmesh
import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector
try:
    import numpy as np
except ImportError:          # pragma: no cover
    np = None

from . import live as L
from . import hud
from .marking import line, ring

OFFSET = 1e-3   # fica um tiquinho acima da superficie para nao piscar
_plane_mode = [False]     # drawing on the view plane through the 3D cursor (no Live surface)


def _closest(context, p):
    """Point on the Live surface nearest p (None on the plane: points stay where they are drawn)."""
    return None if _plane_mode[0] else L.closest_live(context, p)


def _world(obj, co):
    return obj.matrix_world @ co


def _local(obj, p):
    return obj.matrix_world.inverted() @ p


def open_verts(bm):
    """Dots and border vertices (where new quads can attach)."""
    return [v for v in bm.verts if not v.link_faces or any(e.is_boundary or e.is_wire for e in v.link_edges)]


def nearest(items, to2d, mouse, key, n=4, maxdist=1e9):
    scored = []
    for it in items:
        p = to2d(key(it))
        if p is None:
            continue
        d = (Vector(p) - Vector(mouse)).length
        if d <= maxdist:
            scored.append((d, it))
    scored.sort(key=lambda t: t[0])
    return [it for _d, it in scored[:n]]


def add_dot(obj, bm, hit_w, normal_w):
    v = bm.verts.new(_local(obj, hit_w + normal_w * OFFSET * _scale(obj)))
    for x in bm.verts:
        x.select = False
    v.select = True
    return v


def _scale(_obj=None):
    """Offset scale: relative to the live part's size (none on the drawing plane)."""
    live = L.live_object(bpy.context)
    if _plane_mode[0] or live is None:
        return 0.0
    return max(max(live.dimensions), 1e-3)


_view_dir = [None]        # while drawing on the plane: the view's direction, faces turn toward it


def _orient(context, obj, face):
    """Face normal follows the live surface (points outward), or faces the view on the drawing plane."""
    face.normal_update()
    c = _world(obj, face.calc_center_median())
    hit = L.closest_live(context, c) if not _plane_mode[0] else None
    if hit is None:
        if _view_dir[0] is not None:
            n_w = (obj.matrix_world.to_3x3() @ face.normal)
            if n_w.dot(_view_dir[0]) > 0:
                face.normal_flip()
        return
    n_w = (obj.matrix_world.to_3x3() @ face.normal)
    if n_w.dot(hit[1]) < 0:
        face.normal_flip()


def fill(context, obj, bm, verts, to2d):
    """Make a face from 3 or 4 points, ordered around their screen center."""
    if len(verts) < 3:
        return None
    pts = [Vector(to2d(_world(obj, v.co))) for v in verts]
    c = sum(pts, Vector((0, 0))) / len(pts)
    from math import atan2
    order = sorted(range(len(verts)), key=lambda i: atan2(pts[i].y - c.y, pts[i].x - c.x))
    vs = [verts[i] for i in order]
    if bm.faces.get(vs):
        return None
    try:
        f = bm.faces.new(vs)
    except ValueError:
        return None
    _orient(context, obj, f)
    for x in bm.verts:
        x.select = False
    f.select = True
    return f


def border_edges(bm):
    return [e for e in bm.edges if e.is_boundary or e.is_wire]


def extend(context, obj, bm, edge, target_w):
    """New quad from a border edge toward a point on the surface."""
    a, b = edge.verts
    mid = (_world(obj, a.co) + _world(obj, b.co)) / 2
    d = target_w - mid
    new = []
    for v in (a, b):
        p = _world(obj, v.co) + d
        hit = _closest(context, p)
        if hit is not None:
            p = hit[0] + hit[1] * OFFSET * _scale(obj)
        new.append(bm.verts.new(_local(obj, p)))
    try:
        f = bm.faces.new((a, b, new[1], new[0]))
    except ValueError:
        return None
    _orient(context, obj, f)
    for x in bm.verts:
        x.select = False
    for v in new:
        v.select = True
    return f


def face_under(bm, to2d, mouse, obj):
    """The face whose outline on screen holds the mouse (the nearest one when several do)."""
    from mathutils.geometry import intersect_point_tri_2d
    m = Vector(mouse)
    best, bd = None, 1e18
    for f in bm.faces:
        pts = [to2d(_world(obj, v.co)) for v in f.verts]
        if any(q is None for q in pts):
            continue
        pts = [Vector(q) for q in pts]
        inside = any(intersect_point_tri_2d(m, pts[0], pts[i], pts[i + 1]) for i in range(1, len(pts) - 1))
        if inside:
            c = sum(pts, Vector((0, 0))) / len(pts)
            d = (c - m).length
            if d < bd:
                best, bd = f, d
    return best


def delete_at(bm, to2d, mouse, obj):
    f0 = face_under(bm, to2d, mouse, obj)
    faces = [f0] if f0 is not None else \
        nearest(bm.faces, to2d, mouse, lambda f: _world(obj, f.calc_center_median()), n=1, maxdist=60)
    if faces:
        bmesh.ops.delete(bm, geom=faces, context='FACES_ONLY')
        loose = [v for v in bm.verts if not v.link_edges]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context='VERTS')
        return True
    dots = nearest([v for v in bm.verts if not v.link_edges], to2d, mouse, lambda v: _world(obj, v.co), 1, 30)
    if dots:
        bmesh.ops.delete(bm, geom=dots, context='VERTS')
        return True
    return False


def relax(context, obj, bm, iterations=3):
    """Even out the retopo and stick it back onto the surface."""
    inner = [v for v in bm.verts if v.link_faces and not any(e.is_boundary for e in v.link_edges)]
    for _ in range(iterations):
        if inner:
            bmesh.ops.smooth_vert(bm, verts=inner, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
        for v in bm.verts:
            hit = _closest(context, _world(obj, v.co))
            if hit is not None:
                v.co = _local(obj, hit[0] + hit[1] * OFFSET * _scale(obj))
    bm.normal_update()


def _is_reference(obj):
    """A model sheet / reference picture: a few faces with an image on them (not something to draw into)."""
    if obj is None or obj.type != 'MESH' or len(obj.data.polygons) > 4:
        return False
    for slot in obj.material_slots:
        m = slot.material
        if m and m.use_nodes and any(n.type == 'TEX_IMAGE' and n.image for n in m.node_tree.nodes):
            return True
    return obj.type == 'MESH' and obj.get("modpro_reference") is not None


def ensure_retopo(context):
    """Draw into the active mesh (not the Live part or a reference picture), or into a new one."""
    live = L.live_object(context)
    obj = context.active_object
    if obj is None or obj.type != 'MESH' or obj == live or _is_reference(obj):
        name = "Retopo" if live is not None else "Poly Draw"
        me = bpy.data.meshes.new(name)
        obj = bpy.data.objects.new(name, me)
        context.collection.objects.link(obj)
        obj.show_in_front = True
        obj.show_wire = True
        obj.color = (0.2, 0.6, 1.0, 1.0)
        if live is not None:
            sw = obj.modifiers.new("Stick to Live", 'SHRINKWRAP')
            sw.target = live
            sw.wrap_method = 'NEAREST_SURFACEPOINT'
            sw.offset = 0.0
            sw.show_on_cage = True
            sw.show_in_editmode = True
    if context.mode != 'OBJECT' and context.active_object != obj:
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    if context.mode != 'EDIT_MESH':
        bpy.ops.object.mode_set(mode='EDIT')
    return obj


WELD_PX = 10          # let go of a vertex this close to another and they become one


def edges_near(bm, to2d, mouse, obj, maxdist=30):
    """The edge closest to the mouse on screen (distance to the segment), or None."""
    best, bd = None, maxdist
    m = Vector(mouse)
    for e in bm.edges:
        a, b = to2d(_world(obj, e.verts[0].co)), to2d(_world(obj, e.verts[1].co))
        if a is None or b is None:
            continue
        a, b = Vector(a), Vector(b)
        ab = b - a
        t = 0.0 if ab.length_squared == 0 else max(0.0, min(1.0, (m - a).dot(ab) / ab.length_squared))
        d = (a + ab * t - m).length
        if d < bd:
            best, bd = e, d
    return best


def edge_ring(e):
    """The edges across a strip of quads through e (both ways), like Blender's Select Edge Ring."""
    ring = [e]
    seen = {e}
    for start in list(e.link_loops):
        lp = start
        while True:
            f = lp.face
            if len(f.verts) != 4:
                break
            opp = lp.link_loop_next.link_loop_next
            nxt = opp.edge
            if nxt in seen:
                break
            seen.add(nxt)
            ring.append(nxt)
            twin = opp.link_loop_radial_next
            if twin == opp:
                break
            lp = twin
    return ring


def edge_loop(e):
    """The edge loop through e, in order (through 4-edge vertices; along the border through 3-edge ones)."""
    def walk(cur, v):
        out = []
        while True:
            if cur.is_boundary:
                nxt = [x for x in v.link_edges if x is not cur and x.is_boundary]
                if len(v.link_edges) != 3 or len(nxt) != 1:
                    break
                n = nxt[0]
            else:
                if len(v.link_edges) != 4 or v.is_boundary:
                    break
                faces = set(cur.link_faces)
                cand = [x for x in v.link_edges if x is not cur and not (set(x.link_faces) & faces)]
                if len(cand) != 1:
                    break
                n = cand[0]
            if n is e:
                return out, True
            if n in out:
                break
            out.append(n)
            v = n.other_vert(v)
            cur = n
        return out, False
    fwd, closed = walk(e, e.verts[1])
    if closed:
        return [e] + fwd
    back, _c = walk(e, e.verts[0])
    return list(reversed(back)) + [e] + fwd


def border_chain(e):
    """The whole open border through a border edge, in order (Maya's Tab+MMB extends all of it)."""
    def walk(cur, v):
        out = []
        while True:
            nxt = [x for x in v.link_edges if x is not cur and (x.is_boundary or x.is_wire)]
            if len(nxt) != 1:
                break
            n = nxt[0]
            if n is e:
                return out, True
            if n in out:
                break
            out.append(n)
            v = n.other_vert(v)
            cur = n
        return out, False
    fwd, closed = walk(e, e.verts[1])
    if closed:
        return [e] + fwd
    back, _c = walk(e, e.verts[0])
    return list(reversed(back)) + [e] + fwd


def loop_verts(loop):
    """The vertices of an ordered edge list, in order."""
    if not loop:
        return []
    if len(loop) == 1:
        return list(loop[0].verts)
    a, b = loop[0].verts
    start = a if b in loop[1].verts else b
    vs = [start]
    for e in loop:
        vs.append(e.other_vert(vs[-1]))
    if vs[-1] is vs[0]:
        vs.pop()
    return vs


def delete_loop(bm, e):
    """Ctrl+Shift on an edge: an inner loop is dissolved; a border loop takes its faces with it."""
    loop = edge_loop(e)
    if e.is_boundary:
        faces = list({f for x in loop for f in x.link_faces})
        bmesh.ops.delete(bm, geom=faces, context='FACES_ONLY')
    else:
        bmesh.ops.dissolve_edges(bm, edges=loop, use_verts=True)
    loose = [v for v in bm.verts if not v.link_edges]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    return len(loop)


def slide_sides(loop):
    """For each vertex of an edge loop, its neighbour on side A and on side B (quads keep the sides consistent)."""
    vs = loop_verts(loop)
    lset = set(loop)
    sides = []
    prev_a = None
    for i, v in enumerate(vs):
        others = [x for x in v.link_edges if x not in lset]
        a = b = None
        if i > 0 and prev_a is not None:
            e_prev = loop[i - 1] if i - 1 < len(loop) else None
            f = next((f for f in prev_a.link_faces if e_prev in f.edges), None) if e_prev is not None else None
            if f is not None:
                a = next((x for x in f.edges if v in x.verts and x is not e_prev and x not in lset), None)
        if a is None and others:
            if prev_a is not None and sides:
                pv, pa = vs[i - 1], sides[-1][0]
                ref = (pa.co - pv.co) if pa is not None else None
                if ref is not None:
                    others.sort(key=lambda x: -(x.other_vert(v).co - v.co).dot(ref))
            a = others[0]
        b = next((x for x in others if x is not a), None)
        sides.append((a.other_vert(v) if a else None, b.other_vert(v) if b else None))
        prev_a = a
    return vs, sides


def patch_fill(context, obj, chain_idx, span, offset=0):
    """Fills the closed border (vertex index list) with a quad grid of the given span, laid on the surface.
    Returns the new inner vertex indices, or None if Blender can't grid-fill it (odd edge count)."""
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    if not chain_idx or not all(0 <= i < len(bm.verts) for i in chain_idx):
        return None
    ring = [bm.verts[i] for i in chain_idx]
    edges = [bm.edges.get((ring[i], ring[(i + 1) % len(ring)])) for i in range(len(ring))]
    if any(e is None for e in edges):
        return None
    for f in bm.faces:
        f.select = False
    for e in bm.edges:
        e.select = False
    for v in bm.verts:
        v.select = False
    for e in edges:
        e.select = True
    for v in ring:
        v.select = True
    bmesh.update_edit_mesh(obj.data)
    try:
        r = bpy.ops.mesh.fill_grid(span=span, offset=offset, use_interp_simple=False)
    except RuntimeError:
        return None
    bm = bmesh.from_edit_mesh(obj.data)
    if 'FINISHED' not in r or not any(f.select for f in bm.faces):
        return None                             # cancelled (this span / turn doesn't fit the border): nothing made
    bm.verts.ensure_lookup_table()
    bm.verts.index_update()
    rs = set(chain_idx)
    new = [v.index for v in bm.verts if v.select and v.index not in rs and v.link_faces and all(f.select for f in v.link_faces)]
    for i in new:
        v = bm.verts[i]
        hit = _closest(context, _world(obj, v.co))
        if hit is not None:
            v.co = _local(obj, hit[0] + hit[1] * OFFSET * _scale(obj))
    for f in bm.faces:
        if f.select:
            _orient(context, obj, f)
    bm.normal_update()
    bmesh.update_edit_mesh(obj.data)
    return new


def _verts_at(bm, cos):
    """The vertices sitting at these positions, in order (indices move when Blender's fill reuses free slots;
    positions don't), or []."""
    if not cos or not len(bm.verts):
        return []
    from mathutils.kdtree import KDTree
    kd = KDTree(len(bm.verts))
    for i, v in enumerate(bm.verts):
        kd.insert(v.co, i)
    kd.balance()
    bm.verts.ensure_lookup_table()
    out = []
    for c in cos:
        _co, i, d = kd.find(c)
        if i is None or d > 1e-6:
            return []
        out.append(bm.verts[i])
    return out


def _patch_mark(obj, pt):
    """Remembers what the mesh looks like with this patch previewed (see _patch_intact)."""
    bm = bmesh.from_edit_mesh(obj.data)
    pt["nf"], pt["ns"] = len(bm.faces), sum(1 for f in bm.faces if f.select)


def _patch_intact(obj, pt):
    """The previewed patch is still in the mesh as it was made (Ctrl+Z or another tool didn't take it away):
    only then may it be kept, re-made or taken out (taking out deletes the selected faces)."""
    if "nf" not in pt:
        return True
    try:
        bm = bmesh.from_edit_mesh(obj.data)
    except (ReferenceError, AttributeError):
        return False
    return len(bm.faces) == pt["nf"] and sum(1 for f in bm.faces if f.select) == pt["ns"]


def unfill(obj, new_idx, ring_co=None):
    """Takes a patch back out (its inner vertices, its inner edges and every face it made). ring_co: where the
    border's vertices are: they and the border edges between them stay (dots stay dots)."""
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    rv = _verts_at(bm, ring_co)
    keep = set(rv)
    ring_e = {bm.edges.get((rv[k], rv[(k + 1) % len(rv)])) for k in range(len(rv))} if len(rv) > 1 else set()
    faces = [f for f in bm.faces if f.select]   # the patch is what the fill left selected
    fedges = {e for f in faces for e in f.edges}
    if faces:
        bmesh.ops.delete(bm, geom=faces, context='FACES_ONLY')
    for e in fedges:                            # edges the fill drew across the hole (span 1 adds no inner points)
        if e.is_valid and not e.link_faces and e not in ring_e:
            bm.edges.remove(e)
    loose = [v for v in bm.verts if not v.link_faces and v.select and v not in keep]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')     # its inner points and edges go too
    bmesh.update_edit_mesh(obj.data)


def contour_points(context, a_w, b_w, view_dir, near_w, count, live=None):
    """Where the plane through a stroke (a_w → b_w, along the view) cuts the Live surface: the ring around
    the limb nearest near_w, resampled to count evenly spaced points (world space), or None."""
    live = live or L.live_object(context)
    if live is None:
        return None
    n = (b_w - a_w).cross(view_dir)
    if n.length < 1e-9:
        return None
    n.normalize()
    dg = context.evaluated_depsgraph_get()
    me = live.evaluated_get(dg).to_mesh()
    try:
        tb = bmesh.new()
        tb.from_mesh(me)
    finally:
        live.evaluated_get(dg).to_mesh_clear()
    tb.transform(live.matrix_world)
    res = bmesh.ops.bisect_plane(tb, geom=list(tb.verts) + list(tb.edges) + list(tb.faces),
                                 plane_co=(a_w + b_w) / 2, plane_no=n)
    cut = [g for g in res["geom_cut"] if isinstance(g, bmesh.types.BMEdge)]
    if not cut:
        tb.free()
        return None
    cset = set(cut)
    comps, seen = [], set()
    for e in cut:                                   # connected rings of the cut
        if e in seen:
            continue
        comp, stack = [], [e]
        seen.add(e)
        while stack:
            x = stack.pop()
            comp.append(x)
            for v in x.verts:
                for y in v.link_edges:
                    if y in cset and y not in seen:
                        seen.add(y)
                        stack.append(y)
        comps.append(comp)
    best = min(comps, key=lambda c: min((v.co - near_w).length for e in c for v in e.verts))
    pts = [best[0].verts[0]]
    prev = None
    used = set()
    for _ in range(len(best) + 1):                  # walk the ring in order
        v = pts[-1]
        nxt = [e for e in v.link_edges if e in best and e not in used]
        if not nxt:
            break
        used.add(nxt[0])
        w = nxt[0].other_vert(v)
        if w is pts[0]:
            break
        pts.append(w)
    co = [v.co.copy() for v in pts]
    tb.free()
    if len(co) < 3:
        return None
    seg = [(co[(i + 1) % len(co)] - co[i]).length for i in range(len(co))]
    total = sum(seg)
    if total <= 0:
        return None
    out, step, acc, i = [], total / count, 0.0, 0
    for k in range(count):
        target = k * step
        while acc + seg[i] < target and i < len(co) - 1:
            acc += seg[i]
            i += 1
        t = (target - acc) / seg[i] if seg[i] else 0.0
        out.append(co[i].lerp(co[(i + 1) % len(co)], t))
    return out


def insert_loop(context, obj, bm, edge):
    """An edge loop across the quads through edge, laid back onto the surface."""
    ring = edge_ring(edge)
    res = bmesh.ops.subdivide_edges(bm, edges=ring, cuts=1, use_grid_fill=True)
    new = [g for g in res.get("geom_inner", []) + res.get("geom_split", []) if isinstance(g, bmesh.types.BMVert)]
    for v in new:
        hit = _closest(context, _world(obj, v.co))
        if hit is not None:
            v.co = _local(obj, hit[0] + hit[1] * OFFSET * _scale(obj))
    bm.normal_update()
    return len(ring)


def mesh_stats(bm):
    """Faces, triangles, n-gons and poles (inner vertices that don't have 4 edges) for the HUD."""
    tris = quads = ngons = 0
    for f in bm.faces:
        k = len(f.verts)
        if k == 3:
            tris += 1
        elif k == 4:
            quads += 1
        else:
            ngons += 1
    poles = []
    for v in bm.verts:
        if not v.link_faces or v.is_boundary:
            continue
        if len(v.link_edges) != 4:
            poles.append(v.index)
    return {"faces": len(bm.faces), "tris": tris, "quads": quads, "ngons": ngons, "poles": poles}


class ScreenCache:
    """The mesh projected to the screen once per (view, mesh change): hover and picks on big meshes in ~1 ms
    instead of a Python loop over every vertex and edge each frame."""

    def __init__(self):
        self.key = None
        self.cull = False
        self.xy = None
        self.edges = None
        self.ekey = None

    def get(self, bm, obj, region, rv3d, rev):
        n = len(bm.verts)
        key = (rev, n, len(bm.edges), tuple(tuple(r) for r in rv3d.perspective_matrix),
               tuple(tuple(r) for r in obj.matrix_world), region.width, region.height)
        if key == self.key:
            return self.xy
        co = np.array([v.co[:] for v in bm.verts], dtype=np.float64).reshape(-1, 3)
        m = np.array(rv3d.perspective_matrix) @ np.array(obj.matrix_world)
        h = np.hstack([co, np.ones((n, 1))]) @ m.T
        w = h[:, 3]
        xy = np.full((n, 2), np.nan)
        ok = w > 1e-6
        xy[ok, 0] = region.width / 2 * (1 + h[ok, 0] / w[ok])
        xy[ok, 1] = region.height / 2 * (1 + h[ok, 1] / w[ok])
        if self.cull and getattr(rv3d, "view_matrix", None) is not None and n:
            # the back of the mesh (normals facing away from the eye) can't be hovered or picked
            nr = np.array([v.normal[:] for v in bm.verts], dtype=np.float64).reshape(-1, 3)
            nm = np.array(obj.matrix_world.to_3x3().inverted().transposed())
            nw = nr @ nm.T
            pw = co @ np.array(obj.matrix_world.to_3x3()).T + np.array(obj.matrix_world.translation)
            vi = rv3d.view_matrix.inverted()
            if getattr(rv3d, "is_perspective", True):
                look = pw - np.array(vi.translation)
            else:
                look = np.tile(np.array(vi.to_3x3() @ Vector((0.0, 0.0, -1.0))), (n, 1))
            has = (nr ** 2).sum(1) > 1e-12                 # loose dots have no normal: always pickable
            back = has & ((nw * look).sum(1) > 0)
            xy[back] = np.nan
        self.xy, self.key = xy, key
        if self.ekey != (rev, n, len(bm.edges)):
            bm.verts.index_update()
            self.edges = np.array([(e.verts[0].index, e.verts[1].index) for e in bm.edges], dtype=np.int64).reshape(-1, 2)
            self.ekey = (rev, n, len(bm.edges))
        return xy

    def vert(self, xy, mouse, px):
        if xy is None or not len(xy):
            return None
        d = np.nansum((xy - np.array(mouse)) ** 2, axis=1)
        d[np.isnan(xy[:, 0])] = np.inf
        i = int(np.argmin(d))
        return i if d[i] <= px * px else None

    def edge(self, xy, mouse, px):
        E = self.edges
        if xy is None or E is None or not len(E):
            return None
        a, b = xy[E[:, 0]], xy[E[:, 1]]
        ab = b - a
        L2 = (ab ** 2).sum(1)
        m = np.array(mouse)
        with np.errstate(invalid='ignore', divide='ignore'):
            t = np.clip(((m - a) * ab).sum(1) / np.where(L2 == 0, 1, L2), 0, 1)
        d = ((a + ab * t[:, None] - m) ** 2).sum(1)
        d[np.isnan(d)] = np.inf
        i = int(np.argmin(d))
        return i if d[i] < px * px else None


def _maya_nav():
    """Mako's Maya navigation is on (Alt + mouse moves the view, so Quad Draw leaves those clicks alone)."""
    try:
        from .marking import get_prefs
        return bool(getattr(get_prefs(), "maya_nav", False))
    except Exception:
        return False


def weld(bm, v, to2d, obj, px=WELD_PX * 1.5, exclude=()):
    """Merges v into the nearest other vertex closer than px on screen. Returns the vertex kept or None."""
    if not v.is_valid:
        return None
    pv = to2d(_world(obj, v.co))
    if pv is None:
        return None
    best, bd = None, px
    skip = set(exclude)
    for o in bm.verts:
        if o is v or o in skip:
            continue
        po = to2d(_world(obj, o.co))
        if po is None:
            continue
        d = (Vector(po) - Vector(pv)).length
        if d < bd:
            best, bd = o, d
    if best is None:
        return None
    bmesh.ops.pointmerge(bm, verts=[v, best], merge_co=best.co.copy())
    return best


def open_corner(bm, to2d, mouse, obj, maxdist=140):
    """An open corner near the mouse: a border vertex v with two border edges (to a and b) that make less than
    a straight line. Returns (a, v, b) or None; a quad can be completed from them and the mouse point."""
    m = Vector(mouse)
    best, bd = None, maxdist
    for v in bm.verts:
        bes = [e for e in v.link_edges if e.is_boundary]
        if len(bes) != 2 or not v.link_faces:
            continue
        pv = to2d(_world(obj, v.co))
        if pv is None:
            continue
        a, b = bes[0].other_vert(v), bes[1].other_vert(v)
        pa, pb = to2d(_world(obj, a.co)), to2d(_world(obj, b.co))
        if pa is None or pb is None:
            continue
        pv, pa, pb = Vector(pv), Vector(pa), Vector(pb)
        u1, u2 = (pa - pv), (pb - pv)
        if u1.length < 1e-6 or u2.length < 1e-6 or u1.normalized().dot(u2.normalized()) < -0.85:
            continue                       # nearly straight: not a corner
        # the 4th point should sit on the open side, across from v
        guess = pa + pb - pv
        if (m - pv).dot(guess - pv) <= 0:
            continue
        d = (guess - m).length
        if d < bd:
            best, bd = (a, v, b), d
    return best


def complete_corner(context, obj, bm, corner, hit_w, normal_w):
    """Quad from an open corner (a, v, b) and a new point on the surface at the mouse."""
    a, v, b = corner
    n = bm.verts.new(_local(obj, hit_w + normal_w * OFFSET * _scale(obj)))
    try:
        f = bm.faces.new((a, v, b, n))
    except ValueError:
        bm.verts.remove(n)
        return None
    _orient(context, obj, f)
    for x in bm.verts:
        x.select = False
    f.select = True
    return f


def loop_preview(obj, edge, to2d):
    """Screen polyline through the middles of the edge ring an inserted loop would cut."""
    pts = []
    for e in edge_ring(edge):
        p = to2d(_world(obj, (e.verts[0].co + e.verts[1].co) / 2))
        if p is not None:
            pts.append(p)
    if len(pts) < 2:
        return pts
    # order the middles along the strip (nearest-neighbour walk from one end)
    rest = pts[1:]
    out = [pts[0]]
    while rest:
        last = Vector(out[-1])
        i = min(range(len(rest)), key=lambda k: (Vector(rest[k]) - last).length)
        out.append(rest.pop(i))
    return out


def weld_target(bm, v, to2d, obj, px=None):
    """The vertex v would weld to if let go now (or None)."""
    px = px or WELD_PX * 1.5
    if v is None or not v.is_valid:
        return None
    pv = to2d(_world(obj, v.co))
    if pv is None:
        return None
    best, bd = None, px
    skip = {o for e in v.link_edges for o in e.verts}     # same rule as weld: never its own neighbours
    for o in bm.verts:
        if o is v or o in skip:
            continue
        po = to2d(_world(obj, o.co))
        if po is None:
            continue
        d = (Vector(po) - Vector(pv)).length
        if d < bd:
            best, bd = o, d
    return best


def relax_brush(context, obj, bm, to2d, mouse, radius_px, strength=0.5):
    """Relaxes the vertices under a screen-space brush (falloff to the rim) and sticks them to the surface."""
    m = Vector(mouse)
    hits = []
    for v in bm.verts:
        if not v.link_faces or any(e.is_boundary for e in v.link_edges):
            continue
        p = to2d(_world(obj, v.co))
        if p is None:
            continue
        d = (Vector(p) - m).length
        if d < radius_px:
            hits.append((v, 1 - (d / radius_px) ** 2))
    if not hits:
        return 0
    targets = []
    for v, w in hits:
        ring = [e.other_vert(v).co for e in v.link_edges]
        avg = sum(ring, Vector()) / len(ring)
        targets.append((v, v.co.lerp(avg, strength * w)))
    for v, co in targets:
        hit = _closest(context, _world(obj, co))
        v.co = _local(obj, hit[0] + hit[1] * OFFSET * _scale(obj)) if hit is not None else co
    return len(targets)


MIRROR = "Quad Draw Symmetry"


def symmetry_on(obj):
    return obj.modifiers.get(MIRROR) is not None


def set_symmetry(obj, on, live=None):
    """Live symmetry on X: a Mirror with clipping and merge, around the live part when there is one."""
    m = obj.modifiers.get(MIRROR)
    if on and m is None:
        m = obj.modifiers.new(MIRROR, 'MIRROR')
        m.use_clip = True
        m.use_mirror_merge = True
        m.merge_threshold = 1e-3 * max(1.0, _scale(obj))
        m.show_on_cage = True
        m.show_in_editmode = True
        if live is not None:
            m.mirror_object = live
        # keep the mirror before the shrinkwrap so both halves stick to the surface
        try:
            obj.modifiers.move(len(obj.modifiers) - 1, 0)
        except (AttributeError, RuntimeError):
            pass
    elif not on and m is not None:
        obj.modifiers.remove(m)
    return on


def snap_center(context, obj, bm, live=None):
    """With symmetry on, points that land near the middle go exactly onto it (so the halves join)."""
    if not symmetry_on(obj):
        return
    live = live or L.live_object(context)
    mw_l = live.matrix_world if live is not None else obj.matrix_world
    tol = 0.015 * _scale(obj)
    to_l = mw_l.inverted() @ obj.matrix_world
    back = to_l.inverted()
    for v in bm.verts:
        p = to_l @ v.co
        if abs(p.x) < tol and p.x != 0.0:
            p.x = 0.0
            v.co = back @ p


class MODPRO_OT_quad_draw(bpy.types.Operator):
    """Draw a clean mesh over the Live surface, like Maya's Quad Draw. Click: dot (drag a vertex onto another: they weld) · Shift: quad from the nearest points, by an open corner it completes the quad · Ctrl by an inner edge: edge loop, by the border: extend · Tab+drag: strip · Shift+drag: relax · X: symmetry"""
    bl_idname = "modpro.quad_draw"
    bl_label = "Quad Draw"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        _plane_mode[0] = L.live_object(context) is None     # no Live part: draw on the plane
        self.obj = ensure_retopo(context)
        self.region = context.region
        self.rv3d = context.region_data
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        self.drag = None
        self.contour = None         # C: contour mode (strokes across a limb make rings; rings bridge into a tube)
        self.patch = None           # F over a hole: a grid fill being previewed (wheel = density)
        self.slide = None           # Ctrl+Shift+MMB: an edge loop sliding along its ring
        self.bext = None            # Tab+MMB: the whole border being extended
        self.edrag = None           # an edge being moved: (i, j, plane point, start point, orig a, orig b) in world
        self.shift = self.ctrl = self.alt = False
        self.tab = False
        self.press = None           # (x, y, shift, ctrl) of a press that may become a drag
        self.brushing = False       # Shift+drag: relax brush
        self.strip = None           # Ctrl+drag: the border edge the strip grows from
        self.radius = 40.0
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        self._status(context)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        sym = "on" if symmetry_on(self.obj) else "off"
        where = "on the plane (3D cursor)" if _plane_mode[0] else "on the Live surface"
        context.workspace.status_text_set(
            f"Quad Draw {where} · P switch:  Click dot / drag vertex (weld)  |  Shift+Click quad (by a corner: completes it)  |  "
            f"Shift+Drag relax  |  Ctrl by an edge: loop · by the border: extend  |  Tab+Drag strip  |  "
            f"X symmetry ({sym})  |  Ctrl+Shift+Click delete face · on an edge: its loop  |  Ctrl+Shift+MMB slide loop  |  "
            f"Tab+MMB extend border  |  F by a hole: patch  |  C contours  |  [ ] brush  |  R relax all  |  Right click / Esc done")

    def to2d(self, p):
        r = location_3d_to_region_2d(self.region, self.rv3d, p)
        return (r.x, r.y) if r is not None else None

    def _hit(self, context):
        o, d = L.mouse_ray(context, self.region, self.rv3d, *self.mouse)
        if _plane_mode[0]:
            return self._plane_hit(context, o, d)
        return L.ray_live(context, o, d)

    def _plane_hit(self, context, o, d):
        """Where the mouse ray meets the drawing plane: facing the view, through the 3D cursor."""
        from mathutils.geometry import intersect_line_plane
        n = (self.rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))).normalized()
        _view_dir[0] = n
        c = context.scene.cursor.location
        # new points sit at the depth of the points already drawn near the mouse (so a quad completed from a
        # corner stays flat with it), the 3D cursor only for the first ones
        try:
            bm = self._bm()
            near = nearest(list(bm.verts), self.to2d, self.mouse, lambda v: _world(self.obj, v.co), 3, 250)
            if near:
                c = sum((_world(self.obj, v.co) for v in near), Vector()) / len(near)
        except (AttributeError, ReferenceError):
            pass
        p = intersect_line_plane(o, o + d, c, n)
        if p is None:
            return None
        return p, -n

    def _bm(self):
        return bmesh.from_edit_mesh(self.obj.data)

    def _update(self):
        self._rev = getattr(self, "_rev", 0) + 1          # the screen cache re-projects
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=True)

    def _finish(self, context):
        _plane_mode[0] = False
        if self._handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        context.workspace.status_text_set(None)
        try:
            self.region.tag_redraw()
        except (ReferenceError, AttributeError):    # its viewport was closed meanwhile
            pass

    def _follow_view(self, context, event):
        """Work in whichever 3D view the mouse is over (perspective, side, front…), not only the one
        Quad Draw started in."""
        win = context.window
        if win is None:
            return None
        mx, my = event.mouse_x, event.mouse_y
        inside = lambda r: r.x <= mx < r.x + r.width and r.y <= my < r.y + r.height
        for area in win.screen.areas:
            if not (area.x <= mx < area.x + area.width and area.y <= my < area.y + area.height):
                continue
            if area.type != 'VIEW_3D':
                return False                    # the Outliner, Properties…: their events, not Quad Draw's
            if any(r.type != 'WINDOW' and r.width > 1 and r.height > 1 and inside(r) for r in area.regions):
                return False                    # the toolbar, sidebar or header drawn over the view
            for r in area.regions:
                if r.type == 'WINDOW' and inside(r):
                    rv = getattr(r, "data", None) or area.spaces.active.region_3d
                    if r != self.region:
                        try:
                            self.region.tag_redraw()
                        except (ReferenceError, AttributeError):
                            pass
                        self.region, self.rv3d = r, rv
                    return True
            return False
        return False

    def _over_ui(self, event):
        """The mouse is over Mako's own panel, a floating window, an edge bar or a balloon: those get the
        click (to drag a window, press a button), not Quad Draw."""
        try:
            from . import panel as P
            key = self.region.as_pointer()
            lx, ly = event.mouse_x - self.region.x, event.mouse_y - self.region.y
            lay = P._layout.get(key)
            if lay:
                for hx, hy, hw, hh, _act in lay.get("hits", []):
                    if hx <= lx <= hx + hw and hy <= ly <= hy + hh:
                        return True
                for r in [lay.get("rect")] + list(lay.get("floats") or []):
                    if r and r[0] <= lx <= r[0] + r[2] and r[1] <= ly <= r[1] + r[3]:
                        return True
            for hl in hud._layout.get(key, []) or []:
                b = hl.get("box") if isinstance(hl, dict) else None
                if b and b[0] <= event.mouse_x <= b[0] + b[2] and b[1] <= event.mouse_y <= b[1] + b[3]:
                    return True
        except Exception:
            return False
        return False

    def modal(self, context, event):
        try:                        # the mesh went away under the tool (undo past its start, deleted): end cleanly
            self.obj.data.name
        except (ReferenceError, AttributeError):
            try:
                self._finish(context)
            except (ReferenceError, AttributeError):
                pass
            return {'CANCELLED'}
        if self.drag is None and self.edrag is None and self.press is None and not getattr(self, 'slide', None) and not getattr(self, 'bext', None):     # mid-drag stay in the view it began in
            if self._follow_view(context, event) is False and event.type != 'ESC':
                if not getattr(self, "_ui_hover", False):
                    self._ui_hover = True               # no cursor ring left behind in the view
                    try:
                        self.region.tag_redraw()
                    except (ReferenceError, AttributeError):
                        pass
                return {'PASS_THROUGH'}                 # outside the 3D view: other editors get their events
            if event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MOUSEMOVE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and \
                    self._over_ui(event):                 # (right click there: a Pivot button's options)
                self._ui_hover = True
                self.region.tag_redraw()
                return {'PASS_THROUGH'}                   # Mako's panel / windows handle it
        self._ui_hover = False
        self.mouse = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
        self.shift, self.ctrl, self.alt = event.shift, event.ctrl, event.alt
        self.pressure = getattr(event, "pressure", 1.0) or 1.0     # tablet pen: harder = stronger relax
        if getattr(self, 'patch', None) and event.value == 'PRESS' and event.type in {
                'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS', 'NUMPAD_MINUS', 'LEFTMOUSE', 'F', 'RET',
                'NUMPAD_ENTER', 'SPACE', 'ESC', 'RIGHTMOUSE'} and not _patch_intact(self.obj, self.patch):
            self.patch = None                   # undone (Ctrl+Z) under the preview: nothing left to keep or take out
            self._status(context)
            if event.type in {'ESC', 'RIGHTMOUSE'}:
                return {'RUNNING_MODAL'}
        if getattr(self, 'patch', None):
            if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS', 'NUMPAD_MINUS'} and event.value == 'PRESS':
                step = 1 if event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS'} else -1
                self._patch_span(context, step, turn=not event.ctrl)   # wheel turns the grid, Ctrl+wheel its shape
                return {'RUNNING_MODAL'}
            if event.value == 'PRESS' and event.type in {'LEFTMOUSE', 'F', 'RET', 'NUMPAD_ENTER', 'SPACE'}:
                self.patch = None
                self._update()
                bpy.ops.ed.undo_push(message="Quad Draw patch")
                self._status(context)
                return {'RUNNING_MODAL'}
            if event.value == 'PRESS' and event.type in {'ESC', 'RIGHTMOUSE'}:
                unfill(self.obj, self.patch["new"], self.patch.get("ring_co"))
                self.patch = None
                self._update()
                self._status(context)
                return {'RUNNING_MODAL'}
        if event.alt and _maya_nav() and event.type in {'LEFTMOUSE', 'MIDDLEMOUSE', 'RIGHTMOUSE'}:
            self.alt = False                         # Maya navigation: Alt + mouse orbits / pans / zooms
            return {'PASS_THROUGH'}
        if _maya_nav():
            self.alt = False                         # and Alt never means delete then (Ctrl+Shift does)
        if getattr(self, 'contour', None):      # contour mode first: its clicks, wheel and Esc are its own
            ct = self.contour
            if event.type == 'ESC' and event.value == 'PRESS':
                self.contour = None
                self._status(context)
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
                ct["start"] = tuple(self.mouse)
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and ct["start"] is not None:
                self._make_contour(context, ct["start"], tuple(self.mouse))
                ct["start"] = None
                return {'RUNNING_MODAL'}
            if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS' and ct["last"]:
                ct["count"] = max(4, min(64, ct["count"] + (2 if event.type == 'WHEELUPMOUSE' else -2)))
                self._remake_contour(context)
                return {'RUNNING_MODAL'}
            if event.type == 'MOUSEMOVE':
                self.region.tag_redraw()
                return {'RUNNING_MODAL'}
        if event.type == 'TAB':                     # Maya's Tab: held, a drag extends a border edge
            self.tab = event.value == 'PRESS' or (event.value != 'RELEASE' and self.tab)
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'RIGHTMOUSE', 'ESC', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            self._finish(context)
            return {'FINISHED'}
        if event.type in {'LEFT_ALT', 'RIGHT_ALT', 'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'MIDDLEMOUSE' and event.value == 'PRESS' and not event.alt:
            if event.ctrl and event.shift:
                if self._start_slide(context):
                    return {'RUNNING_MODAL'}
            elif self.tab:
                if self._start_border(context):
                    return {'RUNNING_MODAL'}
        if event.type == 'MIDDLEMOUSE' and event.value == 'RELEASE' and (getattr(self, 'slide', None) or getattr(self, 'bext', None)):
            return self._end_mmb(context)
        if event.type == 'MOUSEMOVE':
            if getattr(self, 'slide', None) or getattr(self, 'bext', None):
                self._move_mmb(context)
                self.region.tag_redraw()
                return {'RUNNING_MODAL'}
            self._move(context)
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            return self._release(context)
        if event.value == 'PRESS' and event.type == 'P':
            if L.live_object(context) is None:
                _plane_mode[0] = True
                self.report({'INFO'}, "No Live part: drawing on the plane through the 3D cursor")
            else:
                _plane_mode[0] = not _plane_mode[0]
            self._status(context)
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type == 'C' and not event.ctrl and not event.alt:
            self.contour = None if getattr(self, 'contour', None) else {"start": None, "last": None, "count": 8}
            self._status(context)
            if self.contour:
                context.workspace.status_text_set(
                    "Contours: drag across a limb to make a ring · the next ring bridges into a tube  |  "
                    "Wheel points on the last ring  |  C or Esc back to Quad Draw")
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type == 'F' and not event.ctrl and not event.alt:
            return self._start_patch(context)
        if event.value == 'PRESS' and event.type in {'R', 'L', 'X', 'LEFT_BRACKET', 'RIGHT_BRACKET'}:
            return self._key(context, event.type)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            return self._press(context, event)
        self._rev = getattr(self, "_rev", 0) + 1      # undo or another tool may change the mesh
        return {'PASS_THROUGH'}

    # ------------------------------------------------------------ keys
    def _key(self, context, k):
        bm = self._bm()
        if k == 'R':
            relax(context, self.obj, bm)
            msg = "Quad Draw relax"
        elif k == 'L':
            e = edges_near(bm, self.to2d, self.mouse, self.obj)
            if e is None:
                return {'RUNNING_MODAL'}
            insert_loop(context, self.obj, bm, e)
            msg = "Quad Draw loop"
        elif k == 'X':
            set_symmetry(self.obj, not symmetry_on(self.obj), L.live_object(context))
            snap_center(context, self.obj, bm)
            self._status(context)
            msg = "Quad Draw symmetry"
        else:
            self.radius = max(10.0, min(300.0, self.radius * (1.2 if k == 'RIGHT_BRACKET' else 1 / 1.2)))
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        self._update()
        bpy.ops.ed.undo_push(message=msg)
        return {'RUNNING_MODAL'}

    # ------------------------------------------------------------ mouse
    def _press(self, context, event):
        bm = self._bm()
        obj = self.obj
        self.press = (self.mouse[0], self.mouse[1], event.shift, event.ctrl)
        if (event.ctrl and event.shift) or (event.alt and not _maya_nav()):
            le = self._loop_edge(bm)
            if le is not None:
                delete_loop(bm, le)
            else:
                delete_at(bm, self.to2d, self.mouse, obj)
            self.press = None
            self._update()
            bpy.ops.ed.undo_push(message="Quad Draw")
        elif event.shift:
            pass                                   # quad on release, relax brush if it drags
        elif event.ctrl or self.tab:
            tgt = ("extend", None) if self.tab and not event.ctrl else self._ctrl_target(bm)
            if tgt is not None and tgt[0] == "loop":
                insert_loop(context, obj, bm, tgt[1])
                self.press = None
                self._update()
                bpy.ops.ed.undo_push(message="Quad Draw loop")
                return {'RUNNING_MODAL'}
            hit = self._hit(context)
            es = nearest(border_edges(bm), self.to2d, self.mouse,
                         lambda e: _world(obj, (e.verts[0].co + e.verts[1].co) / 2), 1, 400)
            if hit is not None and es:
                f = extend(context, obj, bm, es[0], hit[0])
                self.strip = self._eref(bm, self._far_edge(f, es[0])) if f is not None else None
                snap_center(context, obj, bm)
                self._update()
                self.press = (self.mouse[0], self.mouse[1], False, True)
        else:
            hv = self._vert_hover(bm)
            e = self._edge_hover(bm) if hv is None else None
            if hv is not None:
                bm.verts.index_update()
                for x in bm.verts:
                    x.select = False
                hv.select = True
                self.drag = hv.index
                self._drag_depth = _world(obj, hv.co)     # on the plane: it keeps its own depth
            elif e is not None:
                bm.verts.index_update()
                for x in bm.verts:
                    x.select = False
                for x in bm.edges:
                    x.select = False
                e.select = True
                a, b = _world(obj, e.verts[0].co), _world(obj, e.verts[1].co)
                mid = (a + b) / 2
                start = self._edge_plane_point(context, mid)
                if start is not None:
                    self.edrag = (e.verts[0].index, e.verts[1].index, mid, start, a, b)
            else:
                hit = self._hit(context)
                if hit is not None:
                    add_dot(obj, bm, hit[0], hit[1])
                    snap_center(context, obj, bm)
                self._update()
                bpy.ops.ed.undo_push(message="Quad Draw")
        return {'RUNNING_MODAL'}

    def _fast(self, bm):
        """Screen coords from the cache, or None where it can't be used (tests, no numpy, no real view)."""
        if np is None or not hasattr(getattr(self, "rv3d", None), "perspective_matrix") or not hasattr(self.region, "width"):
            return None
        if not hasattr(self, "_sc"):
            self._sc, self._rev = ScreenCache(), 0
        self._sc.cull = not _plane_mode[0]          # on a Live surface the back side is hidden; on the plane it's flat
        try:
            return self._sc.get(bm, self.obj, self.region, self.rv3d, self._rev)
        except Exception:
            return None

    def _vert_hover(self, bm, px=12):
        """The vertex under the mouse (within px), or None."""
        xy = self._fast(bm)
        if xy is None:
            near = nearest(list(bm.verts), self.to2d, self.mouse, lambda v: _world(self.obj, v.co), 1, px)
            return near[0] if near else None
        i = self._sc.vert(xy, self.mouse, px)
        if i is None:
            return None
        bm.verts.ensure_lookup_table()
        return bm.verts[i]

    def _edge_hover(self, bm):
        """The edge under the mouse (no vertex closer): it lights up and a press moves it whole."""
        xy = self._fast(bm)
        if xy is None:
            return edges_near(bm, self.to2d, self.mouse, self.obj, maxdist=8)
        i = self._sc.edge(xy, self.mouse, 8)
        if i is None:
            return None
        bm.verts.ensure_lookup_table()
        a, b = self._sc.edges[i]
        return bm.edges.get((bm.verts[int(a)], bm.verts[int(b)]))

    def _edge_plane_point(self, context, mid):
        """Where the mouse ray meets the plane facing the view through the edge's start (steady while dragging)."""
        from mathutils.geometry import intersect_line_plane
        o, d = L.mouse_ray(context, self.region, self.rv3d, *self.mouse)
        n = (self.rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))).normalized()
        return intersect_line_plane(o, o + d, mid, n)

    def _ray_point(self, context, xy, near=None):
        o, d = L.mouse_ray(context, self.region, self.rv3d, *xy)
        return o, d

    def _make_contour(self, context, a_xy, b_xy, redo=False):
        """A ring where the stroke cuts the Live surface; bridged to the previous ring (a tube)."""
        ct = self.contour
        if (Vector(a_xy) - Vector(b_xy)).length < 8:
            return
        oa, da = self._ray_point(context, a_xy)
        ob, db = self._ray_point(context, b_xy)
        mid = ((a_xy[0] + b_xy[0]) / 2, (a_xy[1] + b_xy[1]) / 2)
        om, dm = self._ray_point(context, mid)
        hit = L.ray_live(context, om, dm)
        near = hit[0] if hit is not None else om + dm * 5
        depth = (near - om).dot(dm)
        a_w, b_w = oa + da * depth, ob + db * depth
        pts = contour_points(context, a_w, b_w, dm, near, ct["count"])
        if pts is None:
            self.report({'INFO'}, "Contours: the stroke must cross the Live part")
            return
        obj = self.obj
        bm = self._bm()
        ring = []
        cen = sum(pts, Vector()) / len(pts)
        for w in pts:
            out = (w - cen).normalized() * OFFSET * _scale(obj)
            ring.append(bm.verts.new(_local(obj, w + out)))
        for i in range(len(ring)):
            bm.edges.new((ring[i], ring[(i + 1) % len(ring)]))
        bm.verts.index_update()
        prev = ct.get("prev")
        newf = []
        pv = self._resolve(bm, prev) if prev else None
        if pv and len(pv) == len(ring):
            # line the rings up (nearest start, same direction), then join them with quads
            k = min(range(len(ring)), key=lambda j: (ring[j].co - pv[0].co).length)
            ring_r = ring[k:] + ring[:k]
            fwd = sum((ring_r[j].co - pv[j].co).length for j in range(len(pv)))
            rev = [ring_r[0]] + list(reversed(ring_r[1:]))
            bwd = sum((rev[j].co - pv[j].co).length for j in range(len(pv)))
            rr = ring_r if fwd <= bwd else rev
            for j in range(len(pv)):
                a, b = pv[j], pv[(j + 1) % len(pv)]
                c, d = rr[(j + 1) % len(rr)], rr[j]
                try:
                    f = bm.faces.new((a, b, c, d))
                    _orient(context, obj, f)
                    newf.append(f)
                except ValueError:
                    pass
        bm.verts.index_update()
        ct["last"] = {"a": a_xy, "b": b_xy, "ring": [v.co.copy() for v in ring], "faces": len(newf)}
        ct["prev"] = [v.co.copy() for v in ring]
        if not redo:
            ct["prev_before"] = prev
        self._update()
        bpy.ops.ed.undo_push(message="Quad Draw contour")

    @staticmethod
    def _resolve(bm, cos):
        """The vertices sitting at these local positions (indices shift after deletes, positions don't)."""
        if not cos:
            return None
        from mathutils.kdtree import KDTree
        kd = KDTree(len(bm.verts))
        for v in bm.verts:
            kd.insert(v.co, v.index)
        kd.balance()
        bm.verts.ensure_lookup_table()
        out = []
        for c in cos:
            co, i, d = kd.find(c)
            if i is None or d > 1e-6:
                return None
            out.append(bm.verts[i])
        return out

    def _remake_contour(self, context):
        """The wheel changes the points on the last ring: it is taken out and made again."""
        ct = self.contour
        last = ct["last"]
        bm = self._bm()
        bm.verts.ensure_lookup_table()
        vs = self._resolve(bm, last["ring"]) or []
        if vs:
            bmesh.ops.delete(bm, geom=vs, context='VERTS')
        self._update()
        prev = ct.get("prev_before")
        if prev and len(prev) != ct["count"]:
            prev = None                                  # a tube needs the same count on both rings
        ct["prev"] = prev
        self._make_contour(context, last["a"], last["b"], redo=True)

    def _start_patch(self, context):
        """F by a hole (a closed border): fill it with a quad grid; the wheel changes the density."""
        bm = self._bm()
        obj = self.obj
        es = nearest([e for e in bm.edges if e.is_boundary or e.is_wire], self.to2d, self.mouse,
                     lambda e: _world(obj, (e.verts[0].co + e.verts[1].co) / 2), 1, 200)
        from_dots = False
        if not es:
            es = self._ring_from_dots(bm)       # loose dots around the mouse become the patch's border
            from_dots = bool(es)
        if not es:
            self.report({'INFO'}, "Patch: put the mouse by a hole (a closed border), or drop an even ring of dots and press F inside it")
            return {'RUNNING_MODAL'}
        chain = border_chain(es[0])
        vs = loop_verts(chain)
        closed = len(chain) >= 4 and len(vs) == len(chain)      # loop_verts drops the repeated first vertex
        if not closed or len(chain) % 2:
            if from_dots:                       # the dots stay dots: the trial border isn't left behind
                self._unjoin_dots(chain)
            self.report({'WARNING'}, f"Patch needs a closed border with an even number of edges (this one has {len(chain)})")
            return {'RUNNING_MODAL'}
        bm.verts.index_update()
        idx = [v.index for v in vs]
        ring_co = [v.co.copy() for v in vs]
        span = max(1, len(chain) // 4)
        new = patch_fill(context, obj, idx, span)
        if new is None:
            if from_dots:
                bm = self._bm()
                bm.verts.ensure_lookup_table()
                rs = [bm.verts[i] for i in idx if i < len(bm.verts)]
                self._unjoin_dots([e for v in rs for e in v.link_edges if e.is_wire])
            self.report({'WARNING'}, "Patch: Blender couldn't grid-fill this border")
            return {'RUNNING_MODAL'}
        self.patch = {"ring": idx, "span": span, "offset": 0, "new": new, "n": len(chain), "ring_co": ring_co}
        _patch_mark(obj, self.patch)
        self._rev = getattr(self, "_rev", 0) + 1
        context.workspace.status_text_set(
            "Patch: Wheel turn the grid  |  Ctrl+Wheel change its shape  |  Click, F or Enter keep  |  Esc or right click remove")
        self.region.tag_redraw()
        return {'RUNNING_MODAL'}

    def _unjoin_dots(self, edges):
        """Takes out the wire edges a failed patch joined the dots with (the dots themselves stay)."""
        bm = self._bm()
        for e in {e for e in edges if e.is_valid and e.is_wire}:
            bm.edges.remove(e)
        self._update()

    def _ring_from_dots(self, bm):
        """Free dots near the mouse, joined in order around their middle: a border to fill."""
        from math import atan2
        obj = self.obj
        dots = nearest([v for v in bm.verts if not v.link_edges], self.to2d, self.mouse,
                       lambda v: _world(obj, v.co), 64, 400)
        if len(dots) < 4:
            return []
        pts = [(v, self.to2d(_world(obj, v.co))) for v in dots]
        pts = [(v, q) for v, q in pts if q is not None]
        cx = sum(q[0] for _v, q in pts) / len(pts)
        cy = sum(q[1] for _v, q in pts) / len(pts)
        pts.sort(key=lambda t: atan2(t[1][1] - cy, t[1][0] - cx))
        ring = [v for v, _q in pts]
        edges = []
        for i in range(len(ring)):
            a, b = ring[i], ring[(i + 1) % len(ring)]
            edges.append(bm.edges.get((a, b)) or bm.edges.new((a, b)))
        self._update()
        return edges[:1]

    def _patch_span(self, context, step, turn=True):
        pt = self.patch
        span, off = pt["span"], pt["offset"]
        if turn:
            off = (off + step) % pt["n"]
        else:
            span = max(1, min(pt["n"] // 2 - 1, span + step))
            if span == pt["span"]:
                return
        unfill(self.obj, pt["new"], pt.get("ring_co"))
        if pt.get("ring_co"):                   # the border's indices again (the fill may have moved them)
            bm = self._bm()
            rv = _verts_at(bm, pt["ring_co"])
            if rv:
                bm.verts.index_update()
                pt["ring"] = [v.index for v in rv]
        new = patch_fill(context, self.obj, pt["ring"], span, off)
        if new is None:
            span, off = pt["span"], pt["offset"]
            new = patch_fill(context, self.obj, pt["ring"], span, off) or []
        pt["span"], pt["offset"], pt["new"] = span, off, new
        _patch_mark(self.obj, pt)
        self._rev = getattr(self, "_rev", 0) + 1
        self.region.tag_redraw()

    def _loop_edge(self, bm):
        """An edge right under the mouse (closer than a face's middle): Ctrl+Shift there deletes its loop."""
        xy = self._fast(bm)
        if xy is not None:
            i = self._sc.edge(xy, self.mouse, 6)
            if i is None:
                return None
            bm.verts.ensure_lookup_table()
            a, b = self._sc.edges[i]
            return bm.edges.get((bm.verts[int(a)], bm.verts[int(b)]))
        return edges_near(bm, self.to2d, self.mouse, self.obj, maxdist=6)

    def _start_slide(self, context):
        bm = self._bm()
        e = self._loop_edge(bm) or edges_near(bm, self.to2d, self.mouse, self.obj, maxdist=14)
        if e is None:
            return False
        loop = edge_loop(e)
        vs, sides = slide_sides(loop)
        if not vs:
            return False
        bm.verts.index_update()
        obj = self.obj
        h = min(range(len(vs)), key=lambda i: (Vector(self.to2d(_world(obj, vs[i].co)) or (1e9, 1e9)) - Vector(self.mouse)).length)
        self.slide = {"idx": [v.index for v in vs],
                      "orig": [_world(obj, v.co) for v in vs],
                      "a": [(_world(obj, s[0].co) if s[0] else None) for s in sides],
                      "b": [(_world(obj, s[1].co) if s[1] else None) for s in sides],
                      "h": h, "start": tuple(self.mouse)}
        return True

    def _start_border(self, context):
        bm = self._bm()
        obj = self.obj
        es = nearest(border_edges(bm), self.to2d, self.mouse,
                     lambda e: _world(obj, (e.verts[0].co + e.verts[1].co) / 2), 1, 120)
        if not es:
            return False
        chain = border_chain(es[0])
        old = loop_verts(chain)
        res = bmesh.ops.extrude_edge_only(bm, edges=chain)
        newv = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
        pair = {}
        for nv in newv:
            for e in nv.link_edges:
                o = e.other_vert(nv)
                if o in old:
                    pair[o] = nv
        bm.verts.index_update()
        mid = sum((_world(obj, v.co) for v in old), Vector()) / max(1, len(old))
        start = self._edge_plane_point(context, mid)
        if start is None:
            return False
        self.bext = {"new": [pair[o].index for o in old if o in pair],
                     "orig": [_world(obj, o.co) for o in old if o in pair], "mid": mid, "start": start}
        for x in bm.verts:
            x.select = False
        for nv in newv:
            nv.select = True
        self._update()
        return True

    def _place(self, context, w):
        c = _closest(context, w)
        return c[0] + c[1] * OFFSET * _scale(self.obj) if c is not None else w

    def _move_mmb(self, context):
        obj = self.obj
        bm = self._bm()
        bm.verts.ensure_lookup_table()
        if self.slide:
            sl = self.slide
            h = sl["h"]
            o = sl["orig"][h]
            so = self.to2d(o)
            sa = self.to2d(sl["a"][h]) if sl["a"][h] is not None else None
            sb = self.to2d(sl["b"][h]) if sl["b"][h] is not None else None
            ref = sa if sa is not None else sb
            if so is None or ref is None:
                return
            d = Vector(ref) - Vector(so)
            if d.length_squared < 1e-6:
                return
            t = (Vector(self.mouse) - Vector(sl["start"])).dot(d) / d.length_squared
            if sa is None:
                t = -t
            t = max(-0.95, min(0.95, t))
            for i, idx in enumerate(sl["idx"]):
                if idx >= len(bm.verts):
                    continue
                tgt = sl["a"][i] if t >= 0 else sl["b"][i]
                if tgt is None:
                    continue
                w = sl["orig"][i].lerp(tgt, abs(t))
                bm.verts[idx].co = _local(obj, self._place(context, w))
        elif self.bext:
            be = self.bext
            p = self._edge_plane_point(context, be["mid"])
            if p is None:
                return
            dlt = p - be["start"]
            for idx, w in zip(be["new"], be["orig"]):
                if idx < len(bm.verts):
                    bm.verts[idx].co = _local(obj, self._place(context, w + dlt))
        self._update()

    def _end_mmb(self, context):
        bm = self._bm()
        if self.bext:
            bm.faces.ensure_lookup_table()
            for f in bm.faces:
                if any(v.select for v in f.verts):
                    _orient(context, self.obj, f)
            snap_center(context, self.obj, bm)
        bm.normal_update()
        self.slide = self.bext = None
        self._update()
        bpy.ops.ed.undo_push(message="Quad Draw")
        return {'RUNNING_MODAL'}

    def _corner(self, bm):
        """An open corner to complete, unless a free dot sits under the mouse (then the 4 nearest fill)."""
        dots = nearest([v for v in bm.verts if not v.link_faces], self.to2d, self.mouse,
                       lambda v: _world(self.obj, v.co), 1, 40)
        if dots:
            return None
        return open_corner(bm, self.to2d, self.mouse, self.obj)

    def _ctrl_target(self, bm):
        """With Ctrl: ('loop', edge) by an inner edge of a quad, else ('extend', border edge), or None."""
        e = edges_near(bm, self.to2d, self.mouse, self.obj, maxdist=24)
        if e is not None and not (e.is_boundary or e.is_wire) and any(len(f.verts) == 4 for f in e.link_faces):
            return ("loop", e)
        es = nearest(border_edges(bm), self.to2d, self.mouse,
                     lambda e: _world(self.obj, (e.verts[0].co + e.verts[1].co) / 2), 1, 400)
        return ("extend", es[0]) if es else None

    def _vget(self, i):
        bm = self._bm()
        bm.verts.ensure_lookup_table()
        return bm.verts[i] if i is not None and 0 <= i < len(bm.verts) else None

    def _eget(self, pair, bm=None):
        if pair is None:
            return None
        bm = bm or self._bm()
        bm.verts.ensure_lookup_table()
        if not all(0 <= i < len(bm.verts) for i in pair):
            return None
        return bm.edges.get((bm.verts[pair[0]], bm.verts[pair[1]]))

    @staticmethod
    def _eref(bm, e):
        if e is None:
            return None
        bm.verts.index_update()
        return (e.verts[0].index, e.verts[1].index)

    @staticmethod
    def _far_edge(face, from_edge):
        """The edge of a new strip quad opposite the one it grew from (the next strip grows from it)."""
        for e in face.edges:
            if not set(e.verts) & set(from_edge.verts):
                return e
        return None

    def _move(self, context):
        obj = self.obj
        if self.edrag is not None:
            i, j, mid, start, a0, b0 = self.edrag
            p = self._edge_plane_point(context, mid)
            bm = self._bm()
            bm.verts.ensure_lookup_table()
            if p is None or not (0 <= i < len(bm.verts) and 0 <= j < len(bm.verts)):
                return
            dlt = p - start
            for idx, w in ((i, a0), (j, b0)):
                w = w + dlt
                c = _closest(context, w)
                if c is not None:                       # on a Live surface: stay on it
                    w = c[0] + c[1] * OFFSET * _scale(obj) if isinstance(c, tuple) else c
                bm.verts[idx].co = _local(obj, w)
            self._update()
            return
        if self.drag is not None:
            if _plane_mode[0] and getattr(self, "_drag_depth", None) is not None and hasattr(self, "_edge_plane_point"):
                # model sheets: moving a point in a side view only changes what that view shows;
                # the depth it got in the front view stays put (and the other way round)
                p = self._edge_plane_point(context, self._drag_depth)
                if p is not None:
                    bm = self._bm()
                    bm.verts.ensure_lookup_table()
                    v = bm.verts[self.drag] if 0 <= self.drag < len(bm.verts) else None
                    if v is not None and v.is_valid:
                        v.co = _local(obj, p)
                        self._update()
                return
            hit = self._hit(context)
            bm = self._bm()                        # one handle, kept while the vertex is moved
            bm.verts.ensure_lookup_table()
            v = bm.verts[self.drag] if 0 <= self.drag < len(bm.verts) else None
            if hit is not None and v is not None and v.is_valid:
                v.co = _local(obj, hit[0] + hit[1] * OFFSET * _scale(obj))
                self._update()
            return
        if self.press is None:
            return
        px, py, sh, ct = self.press
        moved = abs(self.mouse[0] - px) > 6 or abs(self.mouse[1] - py) > 6
        if sh and not ct and moved:
            self.brushing = True
            relax_brush(context, obj, self._bm(), self.to2d, self.mouse, self.radius,
                        strength=0.5 * max(0.15, min(1.0, getattr(self, "pressure", 1.0))))
            self._update()
        elif (ct or self.tab) and not sh and self.strip is not None:
            bm = self._bm()
            edge = self._eget(self.strip, bm)
            if edge is None:
                return
            a, b = edge.verts
            mid = self.to2d(_world(obj, (a.co + b.co) / 2))
            la, lb = self.to2d(_world(obj, a.co)), self.to2d(_world(obj, b.co))
            if mid is None or la is None or lb is None:
                return
            step = max(8.0, (Vector(la) - Vector(lb)).length)          # square-ish quads
            if (Vector(self.mouse) - Vector(mid)).length > step:
                hit = self._hit(context)
                if hit is not None:
                    f = extend(context, obj, bm, edge, hit[0])
                    self.strip = self._eref(bm, self._far_edge(f, edge)) if f is not None else None
                    snap_center(context, obj, bm)
                    self._update()

    def _release(self, context):
        bm = self._bm()
        obj = self.obj
        changed = False
        if self.edrag is not None:
            bm = self._bm()
            bm.verts.ensure_lookup_table()
            vs = [bm.verts[idx] for idx in self.edrag[:2] if 0 <= idx < len(bm.verts)]
            for v in vs:                            # never onto the edge's own other end or its neighbours
                if v.is_valid:
                    near = {o for x in vs if x.is_valid for e in x.link_edges for o in e.verts}
                    weld(bm, v, self.to2d, obj, exclude=near)
            bm.normal_update()
            snap_center(context, obj, bm)
            self.edrag = None
            changed = True
        elif self.drag is not None:
            bm = self._bm()
            bm.verts.ensure_lookup_table()
            v = bm.verts[self.drag] if self.drag < len(bm.verts) else None
            near = {o for e in v.link_edges for o in e.verts} if v is not None else set()
            if v is not None and weld(bm, v, self.to2d, obj, exclude=near) is not None:   # not onto its own neighbours
                bm.normal_update()
            snap_center(context, obj, bm)
            self.drag = None
            changed = True
        elif self.press is not None:
            px, py, sh, ct = self.press
            if sh and not ct and not self.brushing:
                corner = self._corner(bm)
                hit = self._hit(context) if corner is not None else None
                if corner is not None and hit is not None:
                    complete_corner(context, obj, bm, corner, hit[0], hit[1])
                else:
                    vs = nearest(open_verts(bm), self.to2d, self.mouse, lambda v: _world(obj, v.co), 4, 400)
                    fill(context, obj, bm, vs, self.to2d)
            changed = True
        self.press = None
        self.brushing = False
        self.strip = None
        if changed:
            self._update()
            bpy.ops.ed.undo_push(message="Quad Draw")
        return {'RUNNING_MODAL'}

    def _stats(self, bm):
        rev = getattr(self, "_rev", 0)
        if getattr(self, "_stats_rev", None) != (rev, len(bm.verts), len(bm.faces)):
            bm.verts.index_update()
            self._stats_cache = mesh_stats(bm)
            self._stats_rev = (rev, len(bm.verts), len(bm.faces))
        return self._stats_cache

    def _draw_stats(self, bm, s):
        """Live diagnostics: face count, triangles, n-gons, poles; problem spots marked on the mesh."""
        st = self._stats(bm)
        obj = self.obj
        if st["faces"] <= 4000:
            bm.verts.ensure_lookup_table()
            for i in st["poles"]:
                if i < len(bm.verts):
                    p = self.to2d(_world(obj, bm.verts[i].co))
                    if p:
                        hud.rrect(p[0] - 3 * s, p[1] - 3 * s, 6 * s, 6 * s, 3 * s, (0.98, 0.6, 0.2, 0.9))
            for f in bm.faces:
                k = len(f.verts)
                if k != 4:
                    c = self.to2d(_world(obj, f.calc_center_median()))
                    if c:
                        col = (0.97, 0.36, 0.36, 0.9) if k == 3 else (0.75, 0.45, 0.98, 0.9)
                        ring(c[0], c[1], 5 * s, 1.6 * s, col)
        x, y = 16 * s, 16 * s
        hud.rrect(x - 8 * s, y - 7 * s, 330 * s, 24 * s, 7 * s, (0.08, 0.085, 0.095, 0.82))
        parts = [("Faces", st["faces"], (0.93, 0.93, 0.94, 1)),
                 ("Tris", st["tris"], (0.97, 0.45, 0.45, 1) if st["tris"] else (0.62, 0.65, 0.7, 1)),
                 ("N-gons", st["ngons"], (0.78, 0.55, 0.99, 1) if st["ngons"] else (0.62, 0.65, 0.7, 1)),
                 ("Poles", len(st["poles"]), (0.98, 0.65, 0.3, 1) if st["poles"] else (0.62, 0.65, 0.7, 1))]
        for name, val, c in parts:
            hud.text(x, y, name, 10 * s, (0.62, 0.65, 0.7, 1))
            import blf
            blf.size(0, 10 * s)
            x += blf.dimensions(0, name + " ")[0]
            hud.text(x, y, str(val), 10 * s, c)
            blf.size(0, 10 * s)
            x += blf.dimensions(0, str(val) + "    ")[0]

    def _draw(self):
        if bpy.context.region != self.region or getattr(self, "_ui_hover", False):
            return
        try:
            s = bpy.context.preferences.system.ui_scale
            mx, my = self.mouse
            bm = self._bm()
            obj = self.obj
            self._draw_stats(bm, s)
            ct = getattr(self, "contour", None)
            if ct:                                       # contour mode: the stroke being drawn
                if ct.get("start"):
                    line(*ct["start"], mx, my, 2.5 * s, (0.25, 0.85, 0.95, 0.95))
                ring(mx, my, 6 * s, 1.8 * s, (0.25, 0.85, 0.95, 0.95))
                hud.text(mx + 12 * s, my + 10 * s, f"Contours · {ct['count']} points", 10 * s, (0.8, 0.95, 1, 1))
                return
            col = (0.24, 0.55, 0.99, 1)
            corner = self._corner(bm) if self.shift and not self.ctrl and not self.brushing else None
            if corner is not None:
                pts = [self.to2d(_world(obj, v.co)) for v in corner] + [(mx, my)]
                if all(pts):
                    for i in range(4):
                        line(*pts[i], *pts[(i + 1) % 4], 2.5 * s, (1, 0.8, 0.2, 0.95))
                    hud.rrect(mx - 4 * s, my - 4 * s, 8 * s, 8 * s, 4 * s, (1, 0.8, 0.2, 0.95))
            elif self.shift and not self.ctrl:
                vs = nearest(open_verts(bm), self.to2d, self.mouse, lambda v: _world(obj, v.co), 4, 400)
                pts = [self.to2d(_world(obj, v.co)) for v in vs]
                pts = [p for p in pts if p is not None]
                if len(pts) >= 3:
                    from math import atan2
                    c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
                    pts.sort(key=lambda p: atan2(p[1] - c[1], p[0] - c[0]))
                    for i in range(len(pts)):
                        line(*pts[i], *pts[(i + 1) % len(pts)], 2.5 * s, (1, 0.8, 0.2, 0.95))
            tgt = self._ctrl_target(bm) if self.ctrl and not self.shift else None
            if tgt is not None and tgt[0] == "loop":
                pl = loop_preview(obj, tgt[1], self.to2d)
                for i in range(len(pl) - 1):
                    line(*pl[i], *pl[i + 1], 2.5 * s, (1, 0.8, 0.2, 0.95))
            elif (self.ctrl or self.tab) and not self.shift:
                es = nearest(border_edges(bm), self.to2d, self.mouse,
                             lambda e: _world(obj, (e.verts[0].co + e.verts[1].co) / 2), 1, 400)
                if es:
                    a = self.to2d(_world(obj, es[0].verts[0].co))
                    b = self.to2d(_world(obj, es[0].verts[1].co))
                    if a and b:
                        line(*a, *b, 4 * s, (1, 0.8, 0.2, 0.95))
                        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                        line(*mid, mx, my, 1.5 * s, (1, 0.8, 0.2, 0.7))
            if self.shift and not self.ctrl:
                ring(mx, my, self.radius, 1.2 * s, (0.24, 0.55, 0.99, 0.55 if not self.brushing else 0.9))
            if symmetry_on(obj):
                from .marking import line as _ln
                live = L.live_object(bpy.context)
                mwl = live.matrix_world if live is not None else obj.matrix_world
                a = self.to2d(mwl @ Vector((0, 0, -1)))
                b = self.to2d(mwl @ Vector((0, 0, 1)))
                if a and b:
                    _ln(*a, *b, 1.2 * s, (0.65, 0.55, 0.99, 0.5))      # the mirror plane, edge-on hint
            le = self._loop_edge(bm) if (self.alt or (self.ctrl and self.shift)) and not getattr(self, 'slide', None) else None
            if le is not None:                          # delete: on an edge, its whole loop goes red
                for e in edge_loop(le):
                    pa, pb = self.to2d(_world(obj, e.verts[0].co)), self.to2d(_world(obj, e.verts[1].co))
                    if pa and pb:
                        line(*pa, *pb, 3 * s, (0.97, 0.36, 0.36, 0.95))
            elif self.alt or (self.ctrl and self.shift):  # delete: the face under the mouse goes red
                f = face_under(bm, self.to2d, self.mouse, obj)
                if f is not None:
                    pts = [self.to2d(_world(obj, v.co)) for v in f.verts]
                    if all(pts):
                        for i in range(len(pts)):
                            line(*pts[i], *pts[(i + 1) % len(pts)], 3 * s, (0.97, 0.36, 0.36, 0.95))
                        c_ = (sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts))
                        line(c_[0] - 6 * s, c_[1] - 6 * s, c_[0] + 6 * s, c_[1] + 6 * s, 2.2 * s, (0.97, 0.36, 0.36, 0.95))
                        line(c_[0] - 6 * s, c_[1] + 6 * s, c_[0] + 6 * s, c_[1] - 6 * s, 2.2 * s, (0.97, 0.36, 0.36, 0.95))
            elif self.drag is None and not (self.shift or self.ctrl or self.tab):
                # over a vertex: it lights up, a press moves it
                hv = self._vert_hover(bm)
                if hv is not None:
                    pt = self.to2d(_world(obj, hv.co))
                    if pt:
                        ring(pt[0], pt[1], 8 * s, 2.0 * s, (1, 1, 1, 0.95))
                        _disc_ = hud.rrect(pt[0] - 3 * s, pt[1] - 3 * s, 6 * s, 6 * s, 3 * s, (1, 1, 1, 0.95))
                elif self.edrag is None:                # over an edge: it lights up, a press moves it
                    he = self._edge_hover(bm)
                    if he is not None:
                        pa, pb = self.to2d(_world(obj, he.verts[0].co)), self.to2d(_world(obj, he.verts[1].co))
                        if pa and pb:
                            line(*pa, *pb, 3.2 * s, (1, 1, 1, 0.95))
            if self.edrag is not None:                  # the edge being moved stays lit
                bm.verts.ensure_lookup_table()
                i, j = self.edrag[:2]
                if 0 <= i < len(bm.verts) and 0 <= j < len(bm.verts):
                    pa, pb = self.to2d(_world(obj, bm.verts[i].co)), self.to2d(_world(obj, bm.verts[j].co))
                    if pa and pb:
                        line(*pa, *pb, 3.2 * s, (1, 1, 1, 0.95))
            if self.drag is not None:                 # auto-weld: the vertex it will join lights up
                bm.verts.ensure_lookup_table()
                dv = bm.verts[self.drag] if 0 <= self.drag < len(bm.verts) else None
                t = weld_target(bm, dv, self.to2d, obj)
                if t is not None:
                    pt = self.to2d(_world(obj, t.co))
                    if pt:
                        ring(pt[0], pt[1], 9 * s, 2.2 * s, (0.3, 0.95, 0.6, 0.95))
            ring(mx, my, 7 * s, 1.8 * s, col)
            for v in bm.verts:
                if not v.link_edges:
                    p = self.to2d(_world(obj, v.co))
                    if p:
                        hud.rrect(p[0] - 4 * s, p[1] - 4 * s, 8 * s, 8 * s, 4 * s, (0.24, 0.55, 0.99, 0.95))
        except Exception as e:
            print("Mako quad draw:", e)


class MODPRO_OT_retopo_relax(bpy.types.Operator):
    """Even out the retopology and stick it back onto the live surface"""
    bl_idname = "modpro.retopo_relax"
    bl_label = "Relax on Surface"
    bl_options = {'REGISTER', 'UNDO'}

    iterations: bpy.props.IntProperty(name="Iterations", default=3, min=1, max=50)

    @classmethod
    def poll(cls, context):
        return L.live_object(context) is not None and context.mode == 'EDIT_MESH'

    def execute(self, context):
        obj = context.active_object
        relax(context, obj, bmesh.from_edit_mesh(obj.data), self.iterations)
        bmesh.update_edit_mesh(obj.data)
        return {'FINISHED'}


classes = (MODPRO_OT_quad_draw, MODPRO_OT_retopo_relax)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
