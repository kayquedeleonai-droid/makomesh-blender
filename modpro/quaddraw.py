"""Quad Draw: retopology drawn on the live surface (like Maya's Quad Draw).

Maya reference (Autodesk Maya 2023 help, "Quad Draw Tool" and the Quad Draw hotkey page):
https://help.autodesk.com/cloudhelp/2023/ENU/Maya-Modeling/files/GUID-35D650EE-C840-4E4B-8E5C-DC5FFE4DA53A.htm
https://help.autodesk.com/cloudhelp/2016/ENU/Maya/files/GUID-ED28E6BC-6141-491C-8C1B-2AE6FC813284.htm

Click             : drop a dot on the live surface (or drag an existing vertex over it; let go on another
                    vertex and they weld, the target lights up before you let go; the tolerance is in pixels)
Shift + hover     : previews the face under the cursor, built from the dots and open (border) vertices around
                    it (qdfill.py): closes against existing border edges, continues the strip just filled, fills
                    holes / gaps between faces, never a bow-tie or a face over another. Three points and the
                    cursor make a quad with a new point at the cursor; a 3-sided gap gets a triangle only when no
                    quad fits. With symmetry it works on the mirrored half too (the real face is made)
Shift + click     : makes exactly the previewed face (nothing when nothing is previewed)
Shift + wheel     : the next / previous candidate face at the cursor
Shift + drag      : relax brush (mode: Auto-Lock / Interior / Border / All, M cycles). Auto-Lock: a stroke that
                    starts on a border vertex relaxes the border too, any other stroke only the interior
Shift + MMB drag  : relax only the selected vertices (nothing selected: Blender's pan)
Ctrl + hover/click: by an inner edge: preview and insert an edge loop where the cursor is along the edge
                    (Maya). Ctrl + MMB click: the loop goes in the middle of the edges.
                    By a border edge: extend it toward the mouse; keep dragging to lay a whole strip
Tab + drag        : extend the nearest border edge (Maya's Tab extend) ·  Tab + MMB drag: the whole border
Ctrl+Shift click  : delete the face under the mouse (on an edge: its loop) ·  Ctrl+Shift+MMB: slide a loop
Alt + click       : left to Blender / Maya navigation (orbit); deleting with Alt is an option (menu)
Over a vertex     : it lights up; press and drag to move it
L                 : insert an edge loop through the edge under the mouse (middle)
X / Shift+X / Ctrl+X: symmetry on/off · next axis (X, Y, Z) · Object / World space
R R               : relax everything (press R twice within 1.5 s) ·  [ ] : brush size ·  M : relax mode
P                 : draw on a plane instead of the Live surface (no Live part: always on the plane).
                    The plane faces the view and goes through the 3D cursor: poly-by-poly modelling over a
                    model sheet, laying out the edge flow without a sculpt underneath
D / Ctrl+D        : plane depth lock on/off · lock the depth at the vertex under the mouse (or the 3D cursor)
Right click       : Quad Draw options at the cursor (auto-weld, weld tolerance, relax mode, symmetry, surface
                    offset, snap to back faces, plane / surface …)
Esc / Enter       : done ·  Y (Edit Mode, with Maya navigation on): back into the last tool
"""

import bmesh
import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Matrix, Vector
try:
    import numpy as np
except ImportError:          # pragma: no cover
    np = None

from . import live as L
from . import hud
from .marking import line, ring

OFFSET = 1e-3   # fica um tiquinho acima da superficie para nao piscar
_plane_mode = [False]     # drawing on the view plane through the 3D cursor (no Live surface)

# Tool settings (kept between runs, like Maya's tool options). The in-tool menu (right click) edits them.
SETTINGS = {
    "auto_weld": True,        # let go of a vertex near another: they become one
    "weld_px": 15,            # ... closer than this on screen (pixels)
    "relax_mode": 'AUTO',     # AUTO (Auto-Lock), INTERIOR, BORDER, ALL
    "sym_axis": 'X',          # mirror axis
    "sym_space": 'OBJECT',    # OBJECT (the Live part's / the retopo's own axes) or WORLD
    "offset": OFFSET,         # surface offset, a fraction of the Live part's size
    "backfaces": False,       # snap to back faces (off: the far side of the surface is skipped and hidden)
    "depth_lock": False,      # plane mode: new points use the locked depth
    "depth_point": None,      # ... this world point (3D cursor or a vertex)
    "alt_delete": False,      # Alt + click deletes (off: Alt is left to navigation, Maya habit)
}
RELAX_MODES = ('AUTO', 'INTERIOR', 'BORDER', 'ALL')
RELAX_NAMES = {'AUTO': "Auto-Lock", 'INTERIOR': "Interior", 'BORDER': "Border", 'ALL': "All"}
WELD_PRESETS = (8, 15, 25, 40)
OFFSET_PRESETS = (0.0, 5e-4, 1e-3, 2.5e-3, 5e-3)
R_CONFIRM_S = 1.5         # R relaxes everything only when pressed again within this time
_last_tool = [None]       # Y re-enters it


def _lift(obj=None):
    """How far points sit above the Live surface (world units)."""
    return SETTINGS["offset"] * _scale(obj)


def _weld_px():
    return float(SETTINGS.get("weld_px") or WELD_PX * 1.5)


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
    v = bm.verts.new(_local(obj, hit_w + normal_w * _lift(obj)))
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


def _size_hint(obj=None):
    """A length for tolerances: the Live part's size, else the retopo's own, else 1."""
    sc = _scale(obj)
    if sc > 0:
        return sc
    try:
        return max(max(obj.dimensions), 1e-3) if obj is not None and max(obj.dimensions) > 0 else 1.0
    except (AttributeError, ReferenceError, TypeError):
        return 1.0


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
            p = hit[0] + hit[1] * _lift(obj)
        new.append(bm.verts.new(_local(obj, p)))
    try:
        f = bm.faces.new((a, b, new[1], new[0]))
    except ValueError:
        for v in new:
            bm.verts.remove(v)
        return None
    _wind(context, obj, f)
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


def _delete_faces(bm, faces):
    """Deletes faces and the edges / vertices only they used (the user's loose dots elsewhere stay)."""
    edges = {e for f in faces for e in f.edges}
    verts = {v for f in faces for v in f.verts}
    bmesh.ops.delete(bm, geom=list(faces), context='FACES_ONLY')
    dead_e = [e for e in edges if e.is_valid and not e.link_faces]
    if dead_e:
        for e in dead_e:
            bm.edges.remove(e)
    dead_v = [v for v in verts if v.is_valid and not v.link_edges]
    if dead_v:
        bmesh.ops.delete(bm, geom=dead_v, context='VERTS')


def delete_at(bm, to2d, mouse, obj):
    f0 = face_under(bm, to2d, mouse, obj)
    faces = [f0] if f0 is not None else \
        nearest(bm.faces, to2d, mouse, lambda f: _world(obj, f.calc_center_median()), n=1, maxdist=60)
    if faces:
        _delete_faces(bm, faces)
        return True
    dots = nearest([v for v in bm.verts if not v.link_edges], to2d, mouse, lambda v: _world(obj, v.co), 1, 30)
    if dots:
        bmesh.ops.delete(bm, geom=dots, context='VERTS')
        return True
    return False


def relax_flags(mode, start_on_border=False):
    """(interior, border): which vertices a relax moves in this mode. Auto-Lock: the border only when the
    stroke starts on it (Maya's Relax "Auto Lock")."""
    mode = mode or 'INTERIOR'
    if mode == 'AUTO':
        return True, bool(start_on_border)
    return mode in {'INTERIOR', 'ALL'}, mode in {'BORDER', 'ALL'}


def _border_corner(v, nbs):
    """A border vertex where the border turns sharply (the corner of a patch): it stays put."""
    if len(nbs) != 2:
        return True
    a, b = (nbs[0].co - v.co), (nbs[1].co - v.co)
    if a.length < 1e-12 or b.length < 1e-12:
        return True
    return a.normalized().dot(b.normalized()) > -0.5       # turns more than 60 degrees


def _relax_target(v):
    """Where Laplacian smoothing pulls v: the middle of its neighbours (along the border for a border vertex),
    or None when it must stay (a loose dot, a border corner)."""
    if not v.link_faces:
        return None
    if v.is_boundary:
        nbs = [e.other_vert(v) for e in v.link_edges if e.is_boundary]
        if _border_corner(v, nbs):
            return None
    else:
        nbs = [e.other_vert(v) for e in v.link_edges]
    if not nbs:
        return None
    return sum((o.co for o in nbs), Vector()) / len(nbs)


def relax(context, obj, bm, iterations=3, mode='INTERIOR'):
    """Even out the retopo and stick it back onto the surface (borders move only in Border / All mode)."""
    do_in, do_b = relax_flags('INTERIOR' if mode == 'AUTO' else mode)
    inner = [v for v in bm.verts if v.link_faces and not any(e.is_boundary for e in v.link_edges)] if do_in else []
    border = [v for v in bm.verts if v.link_faces and v.is_boundary] if do_b else []
    for _ in range(iterations):
        if inner:
            bmesh.ops.smooth_vert(bm, verts=inner, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
        if border:
            tg = [(v, _relax_target(v)) for v in border]
            for v, t in tg:
                if t is not None:
                    v.co = v.co.lerp(t, 0.5)
        for v in bm.verts:
            hit = _closest(context, _world(obj, v.co))
            if hit is not None:
                v.co = _local(obj, hit[0] + hit[1] * _lift(obj))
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
        _delete_faces(bm, list({f for x in loop for f in x.link_faces}))
    else:
        verts = {v for x in loop for v in x.verts}
        bmesh.ops.dissolve_edges(bm, edges=loop, use_verts=True)
        loose = [v for v in verts if v.is_valid and not v.link_edges]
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
            v.co = _local(obj, hit[0] + hit[1] * _lift(obj))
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


def resample(co, count, closed):
    """count evenly spaced points along a polyline (closed: around the ring; open: from end to end, both ends
    kept)."""
    n = len(co)
    if n < 2 or count < 2:
        return None
    segs = n if closed else n - 1
    seg = [(co[(i + 1) % n] - co[i]).length for i in range(segs)]
    total = sum(seg)
    if total <= 0:
        return None
    step = total / (count if closed else count - 1)
    out, acc, i = [], 0.0, 0
    for k in range(count):
        target = k * step
        while i < segs - 1 and acc + seg[i] < target:
            acc += seg[i]
            i += 1
        t = (target - acc) / seg[i] if seg[i] else 0.0
        out.append(co[i].lerp(co[(i + 1) % n], max(0.0, min(1.0, t))))
    return out


def align_ring(ring, prev, closed=True, key=Vector):
    """ring re-ordered (rotated and/or reversed) so it lines up with prev point by point with the least twist
    (smallest sum of squared distances). Same length needed; open curves are only reversed. key gives an
    item's position (ring may hold vertices)."""
    n = len(ring)
    if not prev or len(prev) != n or n < 2:
        return list(ring)
    cands = []
    if closed:
        rev = [ring[0]] + list(reversed(ring[1:]))
        for base in (list(ring), rev):
            for k in range(n):
                cands.append(base[k:] + base[:k])
    else:
        cands = [list(ring), list(reversed(ring))]
    return min(cands, key=lambda r: sum((key(r[j]) - Vector(prev[j])).length_squared for j in range(n)))


def _canonical_start(co, normal):
    """A closed ring turned counter-clockwise around normal, starting at its point furthest along a fixed
    reference direction in the plane (world +Z, or +Y when the plane is horizontal): parallel cuts start at the
    same angle, so rings line up without a twist."""
    cen = sum(co, Vector()) / len(co)
    turn = sum(((co[i] - cen).cross(co[(i + 1) % len(co)] - cen) for i in range(len(co))), Vector())
    if turn.dot(normal) < 0:
        co = list(reversed(co))
    ref = Vector((0, 0, 1))
    if abs(ref.dot(normal)) > 0.9:
        ref = Vector((0, 1, 0))
    ref = (ref - normal * ref.dot(normal)).normalized()
    k = max(range(len(co)), key=lambda i: (co[i] - cen).dot(ref))
    return co[k:] + co[:k]


def contour_points(context, a_w, b_w, view_dir, near_w, count, live=None, info=False, prev=None):
    """Where the plane through a stroke (a_w → b_w, along the view) cuts the Live surface: the ring around
    the limb nearest near_w, resampled to count evenly spaced points (world space), or None. On an open
    surface the cut may be an open curve: then its ends are kept (it is not closed into a ring).
    Closed rings start at a fixed angle (see _canonical_start); with prev (the previous ring, world points)
    the ring is also turned to line up with it point by point (minimal twist).
    info=True returns (points, closed)."""
    fail = (None, False) if info else None
    live = live or L.live_object(context)
    if live is None:
        return fail
    n = (b_w - a_w).cross(view_dir)
    if n.length < 1e-9:
        return fail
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
        return fail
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
    bset = set(best)
    deg = {}
    for e in best:
        for v in e.verts:
            deg[v] = deg.get(v, 0) + 1
    ends = [v for v, k in deg.items() if k == 1]
    closed = not ends
    start = ends[0] if ends else best[0].verts[0]
    pts = [start]
    used = set()
    for _ in range(len(best) + 1):                  # walk the ring (or the open curve from one end) in order
        v = pts[-1]
        nxt = [e for e in v.link_edges if e in bset and e not in used]
        if not nxt:
            break
        used.add(nxt[0])
        w = nxt[0].other_vert(v)
        if w is pts[0]:
            break
        pts.append(w)
    co = [v.co.copy() for v in pts]
    tb.free()
    if len(co) < (3 if closed else 2):
        return fail
    if closed:
        co = _canonical_start(co, n)
    out = resample(co, count, closed)
    if out is None:
        return fail
    if prev:
        out = align_ring(out, prev, closed)
    return (out, closed) if info else out


def ring_oriented(e, a=None):
    """The edge ring through e in order across the strip, each edge with its 'side A' vertex (the one on the
    same side as a, default e.verts[0]): [(edge, a_vert), ...], closed. Lets a loop go in off-centre and stay
    parallel (Maya's Ctrl+click puts it where the cursor is)."""
    a = a if a is not None and a in e.verts else e.verts[0]
    seen = {e}

    def walk(lp, edge, av):
        out = []
        while True:
            f = lp.face
            if len(f.verts) != 4:
                break
            opp = lp.link_loop_next.link_loop_next
            nxt = opp.edge
            na = None
            for l in f.loops:
                if l.vert is av:
                    for c in (l.link_loop_next.vert, l.link_loop_prev.vert):
                        if c not in edge.verts:
                            na = c
            if na is None:
                break
            if nxt is e:
                return out, True
            if nxt in seen:
                break
            seen.add(nxt)
            out.append((nxt, na))
            twin = opp.link_loop_radial_next
            if twin is opp:
                break
            lp, edge, av = twin, nxt, na
        return out, False

    loops = list(e.link_loops)
    if not loops:
        return [(e, a)], False
    fwd, closed = walk(loops[0], e, a)
    if closed:
        return [(e, a)] + fwd, True
    back = walk(loops[1], e, a)[0] if len(loops) > 1 else []
    return list(reversed(back)) + [(e, a)] + fwd, False


def loop_t(edge, to2d, mouse, obj, snap=0.04):
    """Where the cursor sits along the edge on screen, 0 at edge.verts[0] .. 1 at edge.verts[1] (kept off the
    ends; snaps to the middle when close to it)."""
    pa, pb = to2d(_world(obj, edge.verts[0].co)), to2d(_world(obj, edge.verts[1].co))
    if pa is None or pb is None:
        return 0.5
    pa, pb = Vector(pa), Vector(pb)
    ab = pb - pa
    if ab.length_squared < 1e-9:
        return 0.5
    t = (Vector(mouse) - pa).dot(ab) / ab.length_squared
    t = max(0.05, min(0.95, t))
    return 0.5 if abs(t - 0.5) < snap else t


def insert_loop(context, obj, bm, edge, t=0.5, a=None):
    """An edge loop across the quads through edge, laid back onto the surface. t: where along the edge
    (from a, default edge.verts[0]) it goes; 0.5 = centred. Every edge of the ring is cut at the same t from
    its own side-A end, so the new loop runs parallel to the old ones."""
    ring, _closed = ring_oriented(edge, a)
    edges = [e for e, _a in ring]
    want = []
    for e, av in ring:
        bv = e.other_vert(av)
        want.append(((av.co + bv.co) / 2, av.co.lerp(bv.co, t)))
    res = bmesh.ops.subdivide_edges(bm, edges=edges, cuts=1, use_grid_fill=True)
    new = [g for g in res.get("geom_inner", []) + res.get("geom_split", []) if isinstance(g, bmesh.types.BMVert)]
    if abs(t - 0.5) > 1e-6 and want:
        from mathutils.kdtree import KDTree
        kd = KDTree(len(want))
        for i, (mid, _p) in enumerate(want):
            kd.insert(mid, i)
        kd.balance()
        tol = 1e-5 * max(1.0, max((m.length for m, _p in want), default=1.0))
        for v in new:
            _co, i, d = kd.find(v.co)
            if i is not None and d <= tol:
                v.co = want[i][1].copy()
    for v in new:
        hit = _closest(context, _world(obj, v.co))
        if hit is not None:
            v.co = _local(obj, hit[0] + hit[1] * _lift(obj))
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
    """The mesh projected to the screen once per (view, mesh change): hover and picks on big meshes in ~1-10 ms
    instead of a Python loop over every vertex and edge each frame.

    - mesh data (coordinates, normals, edges) is read with foreach_get from the edit mesh synced once per mesh
      change (a Python loop over 1M vertices took seconds), and kept until the mesh changes;
    - the projection is redone only when the view changes, and not while the view is moving (navigation frames
      skip the hover; the first still frame projects);
    - a pick only looks at the points inside a small screen box around the mouse (vectorised box test, then the
      exact distance on the few candidates), edges by their screen midpoint box."""

    def __init__(self):
        self.key = None
        self.cull = False
        self.xy = None
        self.edges = None
        self.ekey = None
        self.mkey = None
        self.co = None
        self.nr = None
        self.mid = None
        self.half = None
        self._pending_view = None

    def _mesh(self, bm, obj, rev):
        n = len(bm.verts)
        mkey = (rev, n, len(bm.edges))
        if mkey == self.mkey and self.co is not None:
            return
        tkey = (n, len(bm.edges), len(bm.faces))         # topology: the edge list only changes with it
        co = E = None
        me = getattr(obj, "data", None)
        self.nr = None                                   # normals: read lazily (only for back-face culling)
        self._nr_src = None
        if n > 2000 and me is not None and getattr(obj, "mode", None) == 'EDIT':
            try:
                obj.update_from_editmode()
                if len(me.vertices) == n and len(me.edges) == len(bm.edges):
                    co = np.empty(n * 3, np.float32)        # float32: Blender's own layout, a plain copy
                    me.vertices.foreach_get("co", co)
                    co = co.reshape(-1, 3)
                    self._nr_src = me
                    if self.edges is not None and getattr(self, "tkey", None) == tkey:
                        E = self.edges
                    else:
                        E = np.empty(len(me.edges) * 2, np.int32)
                        me.edges.foreach_get("vertices", E)
                        E = E.reshape(-1, 2)
            except (RuntimeError, AttributeError, ReferenceError):
                co = None
        if co is None:
            bm.verts.index_update()
            co = np.array([v.co[:] for v in bm.verts], dtype=np.float32).reshape(-1, 3)
            self.nr = np.array([v.normal[:] for v in bm.verts], dtype=np.float32).reshape(-1, 3)
            E = np.array([(e.verts[0].index, e.verts[1].index) for e in bm.edges], dtype=np.int32).reshape(-1, 2)
        self.co, self.edges = co, E
        self.mkey = mkey
        self.ekey = mkey
        self.tkey = tkey
        self.key = None

    def _normals(self):
        if self.nr is None and self._nr_src is not None:
            n = len(self.co)
            nr = np.empty(n * 3, np.float32)
            self._nr_src.vertices.foreach_get("normal", nr)
            self.nr = nr.reshape(-1, 3)
        return self.nr

    def get(self, bm, obj, region, rv3d, rev, skip_moving=True, mat=None):
        """Screen points of every vertex (NaN: behind the eye or culled). mat: project with this matrix instead
        of the object's (Quad Draw's symmetry: the mirrored images of the vertices)."""
        n = len(bm.verts)
        mw = obj.matrix_world if mat is None else mat
        view = (bool(self.cull), tuple(tuple(r) for r in rv3d.perspective_matrix),
                tuple(tuple(r) for r in mw), region.width, region.height)
        key = (rev, n, len(bm.edges)) + view
        if key == self.key:
            return self.xy
        self._mesh(bm, obj, rev)
        if skip_moving and n > 200000 and self.key is not None and self.key[3:] != view:
            # the view is moving (navigation): don't re-project a big mesh every frame, wait for it to stop
            if self._pending_view != view:
                self._pending_view = view
                return np.zeros((0, 2), np.float32)       # nothing hovered this frame (not the slow path)
        self._pending_view = None
        co = self.co
        m = np.array(rv3d.perspective_matrix) @ np.array(mw)
        h = co @ m[:3, :3].T + m[:3, 3]
        w = co @ m[3, :3] + m[3, 3]
        xy = np.full((n, 2), np.nan, dtype=np.float32)
        ok = w > 1e-6
        xy[ok, 0] = region.width / 2 * (1 + h[ok, 0] / w[ok])
        xy[ok, 1] = region.height / 2 * (1 + h[ok, 1] / w[ok])
        if self.cull and getattr(rv3d, "view_matrix", None) is not None and n:
            # the back of the mesh (normals facing away from the eye) can't be hovered or picked
            nr = self._normals()
            nm = np.array(mw.to_3x3().inverted().transposed())
            nw = nr @ nm.T
            pw = co @ np.array(mw.to_3x3()).T + np.array(mw.translation)
            vi = rv3d.view_matrix.inverted()
            if getattr(rv3d, "is_perspective", True):
                look = pw - np.array(vi.translation)
            else:
                look = np.tile(np.array(vi.to_3x3() @ Vector((0.0, 0.0, -1.0))), (n, 1))
            has = (nr ** 2).sum(1) > 1e-12                 # loose dots have no normal: always pickable
            back = has & ((nw * look).sum(1) > 0)
            xy[back] = np.nan
        self.xy, self.key = xy, key
        self._grid = None
        self._queries = 0
        E = self.edges
        if E is not None and len(E):
            a, b = xy[E[:, 0]], xy[E[:, 1]]
            self.mid = (a + b) * 0.5
            self.half = np.abs(b - a).max(1) * 0.5        # box half-size of each edge on screen
        else:
            self.mid = self.half = None
        return xy

    CELL = 32.0           # screen grid cell (px); picks use px <= CELL / 2

    def _build_grid(self, region_w=None):
        """Screen-space grid (built on the second pick of a still view, so navigation never pays for it): vertices
        and short edges sorted by cell; long edges stay in a small list tested directly."""
        xy = self.xy
        C = self.CELL
        ok = ~np.isnan(xy[:, 0])
        cx = np.floor(xy[:, 0] / C)
        cy = np.floor(xy[:, 1] / C)
        span = 4096
        vk = np.where(ok, (cy + 2048) * span + (cx + 2048), -1).astype(np.int64)
        vo = np.argsort(vk, kind='stable')
        g = {"vk": vk[vo], "vo": vo, "span": span}
        if self.mid is not None:
            mid, half = self.mid, self.half
            okm = ~np.isnan(mid[:, 0])
            short = okm & (half <= C * 0.5)
            ek = np.where(short, (np.floor(mid[:, 1] / C) + 2048) * span + (np.floor(mid[:, 0] / C) + 2048),
                          -1).astype(np.int64)
            eo = np.argsort(ek, kind='stable')
            g["ek"], g["eo"] = ek[eo], eo
            g["long"] = np.nonzero(okm & ~short)[0]
        self._grid = g

    def _cells(self, keys, order, mx, my):
        C, span = self.CELL, self._grid["span"]
        cx, cy = int(np.floor(mx / C)) + 2048, int(np.floor(my / C)) + 2048
        out = []
        for dy in (-1, 0, 1):
            lo = (cy + dy) * span + cx - 1
            a = np.searchsorted(keys, lo, 'left')
            b = np.searchsorted(keys, lo + 2, 'right')
            if b > a:
                out.append(order[a:b])
        return np.concatenate(out) if out else np.zeros(0, np.int64)

    def _use_grid(self, px):
        self._queries = getattr(self, "_queries", 0) + 1
        if px > self.CELL * 0.5 or self.xy is None or len(self.xy) < 50000:
            return False
        if getattr(self, "_grid", None) is None and self._queries >= 2:
            self._build_grid()
        return getattr(self, "_grid", None) is not None

    def vert(self, xy, mouse, px):
        if xy is None or not len(xy):
            return None
        mx, my = float(mouse[0]), float(mouse[1])
        if xy is self.xy and self._use_grid(px):
            cand = self._cells(self._grid["vk"], self._grid["vo"], mx, my)
        else:
            with np.errstate(invalid='ignore'):
                box = (np.abs(xy[:, 0] - mx) <= px) & (np.abs(xy[:, 1] - my) <= px)
            cand = np.nonzero(box)[0]
        if not len(cand):
            return None
        d = (xy[cand, 0] - mx) ** 2 + (xy[cand, 1] - my) ** 2
        d = np.where(np.isnan(d), np.inf, d)
        k = int(np.argmin(d))
        return int(cand[k]) if d[k] <= px * px else None

    def edge(self, xy, mouse, px):
        E = self.edges
        if xy is None or E is None or not len(E) or not len(xy):
            return None
        mx, my = float(mouse[0]), float(mouse[1])
        if self.mid is None or len(self.mid) != len(E):
            a, b = xy[E[:, 0]], xy[E[:, 1]]
            self.mid = (a + b) * 0.5
            self.half = np.abs(b - a).max(1) * 0.5
        if xy is self.xy and self._use_grid(px) and "ek" in self._grid:
            g = self._grid
            cand = self._cells(g["ek"], g["eo"], mx, my)
            lg = g["long"]
            if len(lg):
                with np.errstate(invalid='ignore'):
                    lim = self.half[lg] + px
                    box = (np.abs(self.mid[lg, 0] - mx) <= lim) & (np.abs(self.mid[lg, 1] - my) <= lim)
                cand = np.concatenate([cand, lg[box]])
        else:
            with np.errstate(invalid='ignore'):
                lim = self.half + px
                box = (np.abs(self.mid[:, 0] - mx) <= lim) & (np.abs(self.mid[:, 1] - my) <= lim)
            cand = np.nonzero(box)[0]
        if not len(cand):
            return None
        a, b = xy[E[cand, 0]].astype(np.float64), xy[E[cand, 1]].astype(np.float64)
        ab = b - a
        L2 = (ab ** 2).sum(1)
        m = np.array((mx, my))
        with np.errstate(invalid='ignore', divide='ignore'):
            t = np.clip(((m - a) * ab).sum(1) / np.where(L2 == 0, 1, L2), 0, 1)
        d = ((a + ab * t[:, None] - m) ** 2).sum(1)
        d[np.isnan(d)] = np.inf
        k = int(np.argmin(d))
        return int(cand[k]) if d[k] < px * px else None


def _maya_nav():
    """Mako's Maya navigation is on (Alt + mouse moves the view, so Quad Draw leaves those clicks alone)."""
    try:
        from .marking import get_prefs
        return bool(getattr(get_prefs(), "maya_nav", False))
    except Exception:
        return False


def weld(bm, v, to2d, obj, px=None, exclude=()):
    """Merges v into the nearest other vertex closer than px on screen (default: the weld tolerance setting).
    Returns the vertex kept or None."""
    px = _weld_px() if px is None else px
    if not v.is_valid:
        return None
    pv = to2d(_world(obj, v.co))
    if pv is None:
        return None
    best, bd = None, px
    skip = set(exclude) | {o for f in v.link_faces for o in f.verts}    # (a quad's own corner: it would collapse)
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
    n = bm.verts.new(_local(obj, hit_w + normal_w * _lift(obj)))
    try:
        f = bm.faces.new((a, v, b, n))
    except ValueError:
        bm.verts.remove(n)
        return None
    _wind(context, obj, f)
    for x in bm.verts:
        x.select = False
    f.select = True
    return f


def _wind(context, obj, face):
    """Winding of a new face: the same way round as the faces it touches (each shared edge run the other way),
    by majority; with no neighbour (or a tie) it follows the surface / the view (see _orient)."""
    votes = 0
    for l in face.loops:
        for lo in l.edge.link_loops:
            if lo.face is face:
                continue
            votes += -1 if lo.vert is l.vert else 1
    if votes < 0:
        face.normal_flip()
    elif votes == 0:
        _orient(context, obj, face)
    face.normal_update()


def _select_only(bm, face=None, verts=()):
    for x in bm.faces:
        x.select = False
    for x in bm.edges:
        x.select = False
    for x in bm.verts:
        x.select = False
    if face is not None:
        face.select = True
    for v in verts:
        v.select = True


def mirror_world(obj, live=None):
    """World -> world reflection of Quad Draw's symmetry (None when symmetry is off)."""
    if not symmetry_on(obj):
        return None
    ai = 'XYZ'.index(sym_axis_of(obj) or SETTINGS["sym_axis"])
    F = sym_frame(obj, live)
    S = Matrix.Identity(4)
    S[ai][ai] = -1.0
    try:
        return F @ S @ F.inverted()
    except ValueError:
        return None


def fill_cand(context, obj, bm, cand):
    """Makes the face a smart Shift fill found (qdfill.Cand): existing vertices are used as they are (no
    duplicates), a corner at the cursor becomes a new vertex on the surface. Returns the face or None."""
    bm.verts.ensure_lookup_table()
    if any(i >= len(bm.verts) for i in cand.verts):
        return None
    got = {i: bm.verts[i] for i in cand.verts if i >= 0}     # (before a new vertex outdates the table)
    vs, new = [], None
    for i in cand.verts:
        if i >= 0:
            vs.append(got[i])
        else:
            if cand.cursor_w is None:
                return None
            p, nrm = cand.cursor_w
            c = _closest(context, p)
            p = c[0] + c[1] * _lift(obj) if c is not None else p + nrm * _lift(obj)
            new = bm.verts.new(_local(obj, p))
            vs.append(new)
    if len(set(vs)) != len(vs) or bm.faces.get(vs) is not None:
        if new is not None:
            bm.verts.remove(new)
        return None
    try:
        f = bm.faces.new(vs)
    except ValueError:
        if new is not None:
            bm.verts.remove(new)
        return None
    _wind(context, obj, f)
    _select_only(bm, f)
    return f


def loop_preview(obj, edge, to2d, t=0.5, a=None):
    """Screen polyline where an inserted loop would run (through each ring edge at t, in strip order)."""
    ring, closed = ring_oriented(edge, a)
    pts = []
    for e, av in ring:
        p = to2d(_world(obj, av.co.lerp(e.other_vert(av).co, t)))
        if p is not None:
            pts.append(p)
    if closed and len(pts) > 2:
        pts.append(pts[0])
    return pts


def weld_target(bm, v, to2d, obj, px=None):
    """The vertex v would weld to if let go now (or None): same tolerance as weld()."""
    px = px or _weld_px()
    if v is None or not v.is_valid:
        return None
    pv = to2d(_world(obj, v.co))
    if pv is None:
        return None
    best, bd = None, px
    skip = {o for e in v.link_edges for o in e.verts} | {o for f in v.link_faces for o in f.verts}   # as weld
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


def relax_brush(context, obj, bm, to2d, mouse, radius_px, strength=0.5, mode=None, start_on_border=False,
                only=None):
    """Relaxes the vertices under a screen-space brush (falloff to the rim) and sticks them to the surface.
    mode: see relax_flags (None = interior only); only: a set of vertices it may move (the selection)."""
    do_in, do_b = relax_flags(mode, start_on_border)
    m = Vector(mouse)
    hits = []
    for v in bm.verts:
        if not v.link_faces:
            continue
        if only is not None and v not in only:
            continue
        b = any(e.is_boundary for e in v.link_edges)
        if (b and not do_b) or (not b and not do_in):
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
        avg = _relax_target(v)
        if avg is not None:
            targets.append((v, v.co.lerp(avg, strength * w)))
    for v, co in targets:
        hit = _closest(context, _world(obj, co))
        v.co = _local(obj, hit[0] + hit[1] * _lift(obj)) if hit is not None else co
    return len(targets)


MIRROR = "Quad Draw Symmetry"


def symmetry_on(obj):
    return obj.modifiers.get(MIRROR) is not None


WORLD_EMPTY = "Quad Draw World Origin"


def _rig_frame():
    """Mako Sheet Rig: with a model sheet, World symmetry mirrors around the rig origin (its location + rotation)."""
    try:
        from . import sheet as _sheet
        sc = bpy.context.scene
        if _sheet.has_sheet(sc):
            return _sheet.rig_frame(sc)
    except Exception:
        pass
    return Matrix.Identity(4)


def _rig_or_cursor(context):
    """Plane mode's default depth: the model sheet's rig origin when there is a sheet, else the 3D cursor."""
    try:
        from . import sheet as _sheet
        p = _sheet.rig_origin(context.scene)
    except Exception:
        p = None
    return p if p is not None else context.scene.cursor.location


def _world_origin_empty():
    """An empty at the world origin (the sheet rig origin with a model sheet): the mirror centre for World
    symmetry on a moved retopo object."""
    e = bpy.data.objects.get(WORLD_EMPTY)
    if e is None:
        e = bpy.data.objects.new(WORLD_EMPTY, None)
        e.empty_display_size = 0.1
        e.hide_viewport = True
        e.hide_render = True
        try:
            bpy.context.scene.collection.objects.link(e)
        except (RuntimeError, AttributeError):
            pass
    e.matrix_world = _rig_frame()
    return e


def sym_frame(obj, live=None, space=None):
    """World matrix of the mirror's frame: the Live part (or the retopo itself) in Object space, the world
    origin in World space."""
    space = space or SETTINGS["sym_space"]
    if space == 'WORLD':
        return _rig_frame()
    return (live.matrix_world if live is not None else obj.matrix_world).copy()


def set_symmetry(obj, on, live=None, axis=None, space=None):
    """Live symmetry: a Mirror with clipping and merge on the chosen axis, in Object space (around the Live
    part when there is one) or World space. The mirrored half keeps the original vertex order (the Mirror
    modifier appends it in order), so applying it later gives a matching, symmetric mesh."""
    axis = axis or SETTINGS["sym_axis"]
    space = space or SETTINGS["sym_space"]
    m = obj.modifiers.get(MIRROR)
    if on:
        new = m is None
        if new:
            m = obj.modifiers.new(MIRROR, 'MIRROR')
        m.use_clip = True
        m.use_mirror_merge = True
        m.merge_threshold = 1e-3 * max(1.0, _size_hint(obj))
        m.show_on_cage = True
        m.show_in_editmode = True
        ai = 'XYZ'.index(axis)
        for i in range(3):
            m.use_axis[i] = i == ai
            m.use_bisect_axis[i] = False
        if space == 'WORLD':
            rf = _rig_frame()
            ident = all(abs(obj.matrix_world[r][c] - rf[r][c]) < 1e-9 for r in range(4) for c in range(4))
            m.mirror_object = None if ident else _world_origin_empty()
        else:
            m.mirror_object = live
        if new:
            # keep the mirror before the shrinkwrap so both halves stick to the surface
            try:
                obj.modifiers.move(len(obj.modifiers) - 1, 0)
            except (AttributeError, RuntimeError):
                pass
    elif m is not None:
        obj.modifiers.remove(m)
    return on


def sym_axis_of(obj):
    """The axis the existing mirror works on ('X', 'Y', 'Z') or None."""
    m = obj.modifiers.get(MIRROR)
    if m is None:
        return None
    for i in range(3):
        if m.use_axis[i]:
            return 'XYZ'[i]
    return None


def snap_center(context, obj, bm, live=None):
    """With symmetry on, points that land near the mirror plane go exactly onto it (so the halves join and
    merge on apply)."""
    if not symmetry_on(obj):
        return
    live = live or L.live_object(context)
    ai = 'XYZ'.index(sym_axis_of(obj) or SETTINGS["sym_axis"])
    mw_l = sym_frame(obj, live)
    tol = 0.015 * _size_hint(obj)
    try:
        to_l = mw_l.inverted() @ obj.matrix_world
    except ValueError:
        return
    back = to_l.inverted()
    for v in bm.verts:
        p = to_l @ v.co
        if abs(p[ai]) < tol and p[ai] != 0.0:
            p[ai] = 0.0
            v.co = back @ p


def plane_depth_center(cands, view_n, gap_px=30.0):
    """Plane mode: the point new points take their depth from, from the vertices near the mouse.
    cands: [(world point, screen distance to the mouse, screen xy)], nearest first. Points far apart in depth
    (in a side view the far cheek sits right behind the near one; in a front view the nose tip in front of
    the cheek) are split into depth layers; the layer with the most screen-weight wins (the nearer one on a
    tie), and only its points are averaged, weighted by screen distance. None without candidates."""
    if not cands:
        return None
    if len(cands) == 1:
        return cands[0][0].copy()
    n = Vector(view_n).normalized()
    z = [p.dot(n) for p, _d, _xy in cands]
    w = [1.0 / (d + 8.0) for _p, d, _xy in cands]
    # world size of a screen pixel at these points (in-plane distance over screen distance)
    p0, _d0, s0 = cands[0]
    ratios = []
    for p, _d, xy in cands[1:]:
        sd = (Vector(xy) - Vector(s0)).length
        if sd >= 4.0:
            lat = (p - p0) - n * (p - p0).dot(n)
            ratios.append(lat.length / sd)
    if ratios:
        ratios.sort()
        tol = ratios[len(ratios) // 2] * gap_px
    else:
        tol = 0.25 * (max(z) - min(z))
    tol = max(tol, 1e-9)
    order = sorted(range(len(cands)), key=lambda i: z[i])
    layers, cur = [], [order[0]]
    for i in order[1:]:
        if z[i] - z[cur[-1]] > tol:
            layers.append(cur)
            cur = [i]
        else:
            cur.append(i)
    layers.append(cur)
    score = [sum(w[i] for i in lay) for lay in layers]
    best = max(range(len(layers)), key=lambda k: score[k])
    for k in range(len(layers)):          # nearly as strong and nearer the eye: the visible side wins
        if k < best and score[k] >= 0.8 * score[best]:
            best = k
            break
    lay = layers[best]
    tw = sum(w[i] for i in lay)
    return sum((cands[i][0] * (w[i] / tw) for i in lay), Vector())


def _start_on_border(self, bm):
    """The relax stroke starts on a border vertex (Auto-Lock then relaxes the border too)."""
    try:
        hv = self._vert_hover(bm)
    except Exception:
        near = nearest(list(bm.verts), self.to2d, self.mouse, lambda v: _world(self.obj, v.co), 1, 12)
        hv = near[0] if near else None
    return bool(hv is not None and hv.link_faces and hv.is_boundary)


def _relax_mode_now():
    return SETTINGS.get("relax_mode") or 'AUTO'


# ------------------------------------------------------------------ in-tool options menu (right click)

def menu_rows(obj, context=None):
    """The rows of the Quad Draw options menu: (label, [(chip, action, active)])."""
    S = SETTINGS
    on = symmetry_on(obj) if obj is not None else False
    ax = (sym_axis_of(obj) or S["sym_axis"]) if on else None
    try:
        wire = getattr(context.scene, "modpro_live_wire", 'AUTO') if context is not None else 'AUTO'
    except (AttributeError, ReferenceError):
        wire = 'AUTO'
    rows = [
        ("Auto-weld", [("On", ("set", "auto_weld", True), S["auto_weld"]),
                       ("Off", ("set", "auto_weld", False), not S["auto_weld"])]),
        ("Weld tolerance", [(f"{p}px", ("set", "weld_px", p), int(S["weld_px"]) == p) for p in WELD_PRESETS]),
        ("Relax", [(RELAX_NAMES[m], ("set", "relax_mode", m), S["relax_mode"] == m) for m in RELAX_MODES]),
        ("Symmetry", [("Off", ("sym", None), not on)] +
                     [(a, ("sym", a), ax == a) for a in "XYZ"]),
        ("Sym space", [("Object", ("set", "sym_space", 'OBJECT'), S["sym_space"] == 'OBJECT'),
                       ("World", ("set", "sym_space", 'WORLD'), S["sym_space"] == 'WORLD')]),
        ("Surface offset", [(("0" if o == 0 else f"{o * 100:g}%"), ("set", "offset", o), abs(S["offset"] - o) < 1e-9)
                            for o in OFFSET_PRESETS]),
        ("Snap to back faces", [("Off", ("set", "backfaces", False), not S["backfaces"]),
                                ("On", ("set", "backfaces", True), S["backfaces"])]),
        ("Draw on", [("Surface", ("plane", False), not _plane_mode[0]), ("Plane", ("plane", True), _plane_mode[0])]),
        ("Depth lock", [("Off", ("set", "depth_lock", False), not S["depth_lock"]),
                        ("On", ("set", "depth_lock", True), S["depth_lock"])]),
        ("Alt + click deletes", [("Off", ("set", "alt_delete", False), not S["alt_delete"]),
                                 ("On", ("set", "alt_delete", True), S["alt_delete"])]),
        ("Live wireframe", [(t, ("wire", k), wire == k) for k, t in (('AUTO', "Auto"), ('ON', "On"), ('OFF', "Off"))]),
    ]
    return rows


def _text_w(txt, size):
    try:
        import blf
        blf.size(0, size)
        w = blf.dimensions(0, txt)[0]
        if w > 0:
            return w
    except Exception:
        pass
    return len(txt) * size * 0.58


MENU_TITLE = "Quad Draw options"
MENU_HINT = "Esc or right click close  ·  Enter finish  ·  Y back into the last tool"


def menu_layout(rows, x, y, s=1.0, region_w=None, region_h=None):
    """Box and chip rectangles of the menu with its top-left corner at (x, y) (kept inside the region), on whole
    pixels and the panel's type scale (10 px chips and labels, 11 px title). A view too small for it at this UI
    scale gets it a little smaller (never under 10 px text), so the whole menu stays on screen.
    Returns {"box": (x, y, w, h), "title": (x, y), "rows": [(label, lx, ly, [(rect, chip, action, active)])],
    "s": the scale it is drawn at}."""
    lay = _menu_layout(rows, x, y, s, region_w, region_h)
    for _i in range(3):
        bw, bh = lay["box"][2], lay["box"][3]
        k = min(((region_w - 16 * s) / bw) if region_w else 1.0, ((region_h - 16 * s) / bh) if region_h else 1.0)
        lo = max(min(1.0, s), s * 0.6)               # never under 10 px text
        if k >= 1.0 or lay["s"] <= lo + 1e-6:
            break
        lay = _menu_layout(rows, x, y, max(lo, lay["s"] * k), region_w, region_h)
    return lay


def _menu_layout(rows, x, y, s, region_w, region_h):
    R = lambda v: int(round(v))
    fs = R(10 * s)
    pad, rh, gap = R(12 * s), R(26 * s), R(4 * s)
    lab_w = max(_text_w(label, fs) for label, _c in rows) + 14 * s
    lab_w = R(lab_w)
    chip_ws = [[R(_text_w(c, fs) + 18 * s) for c, _a, _o in chips] for _label, chips in rows]
    chips_w = max(sum(ws) + gap * (len(ws) - 1) for ws in chip_ws)
    w = max(pad * 2 + lab_w + chips_w, R(_text_w(MENU_HINT, fs) + pad * 2))
    head, foot = R(32 * s), R(26 * s)
    h = head + rh * len(rows) + foot
    bx, top = R(x + 8 * s), R(y - 8 * s)
    if region_w:
        bx = max(R(4 * s), min(bx, R(region_w - w - 4 * s)))
    if region_h:
        top = max(h + R(4 * s), min(top, R(region_h - 4 * s)))
    by = top - h
    out = []
    ry = top - head
    for (label, chips), ws in zip(rows, chip_ws):
        cx = bx + pad + lab_w
        cells = []
        for (c, act, act_on), cw in zip(chips, ws):
            cells.append(((cx, ry - rh + R(3 * s), cw, rh - R(6 * s)), c, act, act_on))
            cx += cw + gap
        out.append((label, bx + pad, R(ry - rh / 2 - 3.5 * s), cells))
        ry -= rh
    return {"box": (bx, by, w, h), "title": (bx + pad, top - R(21 * s)), "hint": (bx + pad, by + R(9 * s)),
            "rows": out, "s": s}


def _qtok():
    """The panel's tokens for the Quad Draw HUD and menu (A2: tone colours, brand, type scale, radii)."""
    try:
        from . import panel_a2 as A2
        A2._tone()
        return A2
    except Exception:
        return None


BRAND_RGBA = (0x3d / 255, 0x7b / 255, 1.0, 1.0)       # Mako's brand blue, exactly #3d7bff


def _qtext(x, y, txt, size, col):
    hud.text(round(x), round(y), txt, size, col)


def _hud_bar(x, y, items, s):
    """One HUD line (stats or modes) on the panel's parts: [(label, value, colour or None)]."""
    A2 = _qtok()
    R = lambda v: int(round(v))
    fs = R(10 * s)
    w = R(sum(_text_w(k + " ", fs) + _text_w(v, fs) for k, v, _c in items) + 18 * s * (len(items) - 1) + 24 * s)
    h = R(24 * s)
    x, y = R(x), R(y)
    if A2 is not None:
        A2._card(x - R(10 * s), y - R(8 * s), w, h, R(10 * s), A2.col("pop", 0.92), A2.col("border"))
        lab_c, txt_c = A2.col("muted"), A2.col("txt")
    else:
        hud.rrect(x - R(10 * s), y - R(8 * s), w, h, R(10 * s), (0.08, 0.085, 0.095, 0.82))
        lab_c, txt_c = (0.62, 0.65, 0.7, 1), (0.93, 0.93, 0.94, 1)
    for k, v, c in items:
        hud.text(x, y, k, fs, lab_c)
        x += R(_text_w(k + " ", fs))
        hud.text(x, y, v, fs, c or txt_c)
        x += R(_text_w(v, fs) + 18 * s)


def menu_hit(lay, mx, my):
    """The chip under (mx, my): (action, chip) or None; 'inside' when on the box but not on a chip."""
    if not lay:
        return None
    for _label, _lx, _ly, cells in lay["rows"]:
        for (x, y, w, h), c, act, _on in cells:
            if x <= mx <= x + w and y <= my <= y + h:
                return act, c
    bx, by, bw, bh = lay["box"]
    return "inside" if bx <= mx <= bx + bw and by <= my <= by + bh else None


def _sync_shrinkwrap(obj):
    """The retopo's Stick to Live modifier keeps the same surface offset as new points get."""
    try:
        sw = obj.modifiers.get("Stick to Live")
        if sw is not None and sw.type == 'SHRINKWRAP':
            sw.offset = _lift(obj)
    except (AttributeError, ReferenceError):
        pass


def menu_apply(self, context, act):
    """Carries out a chip of the options menu. Returns a message for the status / undo or None."""
    kind = act[0]
    obj = self.obj
    msg = None
    if kind == "set":
        k, v = act[1], act[2]
        SETTINGS[k] = v
        if k == "offset":
            _sync_shrinkwrap(obj)
        elif k == "sym_space" and symmetry_on(obj):
            set_symmetry(obj, True, L.live_object(context))
            msg = "Quad Draw symmetry"
        elif k == "depth_lock" and v and SETTINGS["depth_point"] is None:
            SETTINGS["depth_point"] = _rig_or_cursor(context).copy()
    elif kind == "sym":
        if act[1] is None:
            set_symmetry(obj, False)
        else:
            SETTINGS["sym_axis"] = act[1]
            set_symmetry(obj, True, L.live_object(context))
            snap_center(context, obj, self._bm())
        msg = "Quad Draw symmetry"
    elif kind == "plane":
        if not act[1] and L.live_object(context) is None:
            self.report({'INFO'}, "No Live part: drawing on the plane through the 3D cursor")
        else:
            _plane_mode[0] = bool(act[1])
    elif kind == "wire":
        L.set_wire_mode(context, act[1])
    self._rev = getattr(self, "_rev", 0) + 1
    return msg


def menu_event(self, context, event):
    """Events while the options menu is open (it takes them all). Returns the modal result."""
    mn = self.menu
    if event.type == 'MOUSEMOVE':
        mn["mouse"] = tuple(self.mouse)
        self.region.tag_redraw()
        return {'RUNNING_MODAL'}
    if event.value != 'PRESS':
        return {'RUNNING_MODAL'}
    if event.type in {'RET', 'NUMPAD_ENTER'}:
        self.menu = None
        self._finish(context)
        return {'FINISHED'}
    if event.type in {'ESC', 'RIGHTMOUSE'}:
        self.menu = None
        self.region.tag_redraw()
        return {'RUNNING_MODAL'}
    if event.type == 'LEFTMOUSE':
        rows = menu_rows(self.obj, context)
        lay = menu_layout(rows, mn["x"], mn["y"], mn.get("s", 1.0), mn.get("rw"), mn.get("rh"))
        hit = menu_hit(lay, *self.mouse)
        if hit is None:
            self.menu = None                     # a click away closes it (and does nothing else)
        elif hit != "inside":
            msg = menu_apply(self, context, hit[0])
            if msg:
                self._update()
                bpy.ops.ed.undo_push(message=msg)
            try:
                self._status(context)
            except Exception:
                pass
        self.region.tag_redraw()
        return {'RUNNING_MODAL'}
    return {'RUNNING_MODAL'}


def open_menu(self, context):
    s = 1.0
    try:
        s = context.preferences.system.ui_scale or 1.0
    except AttributeError:
        pass
    self.menu = {"x": self.mouse[0], "y": self.mouse[1], "s": s, "mouse": tuple(self.mouse),
                 "rw": getattr(self.region, "width", None), "rh": getattr(self.region, "height", None)}
    try:
        self.region.tag_redraw()
    except (ReferenceError, AttributeError):
        pass


def draw_menu(self, s):
    """The options menu on the panel's parts: the card, 10 / 11 px type, the one selected style (brand tint +
    brand edge) on the chosen chip, whole pixels."""
    mn = getattr(self, "menu", None)
    if not mn:
        return
    s = mn.get("s") or s or 1.0                  # the same scale the clicks are measured with
    A2 = _qtok()
    R = lambda v: int(round(v))
    rows = menu_rows(self.obj, bpy.context)
    lay = menu_layout(rows, mn["x"], mn["y"], s, mn.get("rw"), mn.get("rh"))
    s = lay.get("s", s)                          # (a small view: the menu fitted to it)
    bx, by, bw, bh = lay["box"]
    mx, my = mn.get("mouse", (-1, -1))
    fs, ft = R(10 * s), R(11 * s)
    if A2 is None:                                # no panel module: plain colours
        hud.rrect(bx, by, bw, bh, R(12 * s), (0.09, 0.095, 0.105, 0.97))
        _qtext(*lay["title"], MENU_TITLE, ft, (0.93, 0.93, 0.94, 1))
        for label, lx, ly, cells in lay["rows"]:
            _qtext(lx, ly, label, fs, (0.62, 0.65, 0.7, 1))
            for (x, y, w, h), c, _act, on_ in cells:
                hud.rrect(x, y, w, h, R(6 * s), BRAND_RGBA if on_ else (0.16, 0.165, 0.18, 1))
                _qtext(x + R(9 * s), y + h / 2 - 3.5 * s, c, fs, (1, 1, 1, 1))
        return
    col, P_ = A2.col, A2.P()
    for i in range(6):
        k = i + 1
        hud.rrect(bx - k * s, by - (2 + k) * s, bw + 2 * k * s, bh + k * s, R(12 * s) + k * s, (0, 0, 0, 0.07 * (1 - i / 6)))
    A2._card(bx, by, bw, bh, R(12 * s), col("pop", 0.98), col("hover_line"))
    hud.rrect(bx + R(12 * s), by + bh - 2, bw - 2 * R(12 * s), 1, 0, (1, 1, 1, 0.06))
    tx, ty = lay["title"]
    P_.text(tx, ty, MENU_TITLE, ft, col("txt"), bold=True)
    for label, lx, ly, cells in lay["rows"]:
        P_.text(lx, ly, label, fs, col("muted"))
        for (x, y, w, h), c, _act, on_ in cells:
            over = x <= mx <= x + w and y <= my <= y + h
            if on_:
                A2._sel_card(x, y, w, h, R(6 * s), col("pop"))
            else:
                A2._card(x, y, w, h, R(6 * s), col("hover") if over else col("btn"),
                         col("hover_line") if over else col("border"))
            P_.text(x + w // 2, y + R((h - 0.7 * fs) / 2), c, fs, col("txt") if (on_ or over) else col("label"), 'C')
    P_.text(lay["hint"][0], lay["hint"][1], MENU_HINT, fs, col("muted"))


def _contour_top(self, bm, skip_last=False):
    """The newest contour ring that is still in the mesh, as its history entry (made current again when an
    older version of it is what Ctrl+Z brought back). Entries whose rings are all gone are dropped.
    skip_last: the one before the newest."""
    ct = self.contour
    hist = ct.setdefault("hist", [])
    seen_top = False
    k = len(hist) - 1
    while k >= 0:
        e = hist[k]
        found = None
        for ring in [e["ring"]] + list(reversed(e.get("was", []))):
            if self._resolve(bm, ring):
                found = ring
                break
        if found is None:
            if not skip_last:
                hist.pop(k)
            k -= 1
            continue
        if found is not e["ring"]:
            e["was"] = [r for r in e.get("was", []) if r is not found]
            e["ring"] = found
            e["count"] = len(found)
        if skip_last and not seen_top:
            seen_top = True
            k -= 1
            continue
        return e
    return None


def _contour_sync(self):
    """Before the wheel changes the ring: find the ring that is really there now (Ctrl+Z may have changed
    it) and count from its own number of points."""
    ct = self.contour
    top = _contour_top(self, self._bm())
    ct["last"] = top
    if top is not None:
        ct["count"] = len(top["ring"])
    return top


def _hud_tag(x, y, txt, s, warn=False):
    """A small label on the panel's popover card next to the cursor (amber only for a warning)."""
    A2 = _qtok()
    R = lambda v: int(round(v))
    fs = R(10 * s)
    w = R(_text_w(txt, fs) + 16 * s)
    x, y = R(x), R(y)
    if A2 is None:
        hud.rrect(x - R(8 * s), y - R(6 * s), w, R(20 * s), R(6 * s), (0.08, 0.085, 0.095, 0.86))
        hud.text(x, y, txt, fs, (1.0, 0.8, 0.3, 1) if warn else (0.85, 0.92, 1.0, 1))
        return
    A2._card(x - R(8 * s), y - R(6 * s), w, R(20 * s), R(6 * s), A2.col("pop", 0.95),
             A2.hx(A2.G["warn"], 0.8) if warn else A2.col("border"))
    A2.P().text(x, y, txt, fs, A2.hx(A2.G["warn"]) if warn else A2.col("txt"))


class MODPRO_OT_quad_draw(bpy.types.Operator):
    """Draw a clean mesh over the Live surface, like Maya's Quad Draw. Click: dot (drag a vertex onto another: they weld) · Shift: the quad under the cursor is previewed, click makes it (Shift+Wheel: next candidate) · Ctrl by an inner edge: edge loop at the cursor (Ctrl+MMB: centred), by the border: extend · Tab+drag: strip · Shift+drag: relax · X: symmetry · Right click: options"""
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
        self.menu = None            # right click: the options menu at the cursor
        self.mmb_relax = None       # Shift+MMB drag: relax the selection
        self._r_arm = 0.0           # R pressed once: a second R within R_CONFIRM_S relaxes everything
        _last_tool[0] = self.bl_idname
        _sync_shrinkwrap(self.obj)
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        from . import autosave; autosave.session_begin("quad_draw")
        self._status(context)
        return {'RUNNING_MODAL'}

    def _status(self, context):
        on = symmetry_on(self.obj)
        sym = f"{sym_axis_of(self.obj) or SETTINGS['sym_axis']} {SETTINGS['sym_space'].title()}" if on else "off"
        where = "on the plane (3D cursor)" if _plane_mode[0] else "on the Live surface"
        lock = " · D depth lock on" if _plane_mode[0] and SETTINGS["depth_lock"] else ""
        context.workspace.status_text_set(
            f"Quad Draw {where} · P switch{lock}:  Click dot / drag vertex (weld {int(_weld_px())}px)  |  "
            f"Shift+Click quad under the cursor (Shift+Wheel next)  |  Shift+Drag relax ({RELAX_NAMES[_relax_mode_now()]}, M mode) · Shift+MMB selection  |  "
            f"Ctrl+Click loop at cursor · Ctrl+MMB centred · by the border: extend  |  Tab+Drag strip  |  "
            f"X symmetry ({sym}) · Shift+X axis · Ctrl+X space  |  Ctrl+Shift+Click delete  |  Ctrl+Shift+MMB slide  |  "
            f"Tab+MMB extend border  |  F patch  |  C contours  |  [ ] brush  |  R R relax all  |  "
            f"Right click options  |  Esc / Enter done")

    def to2d(self, p):
        r = location_3d_to_region_2d(self.region, self.rv3d, p)
        return (r.x, r.y) if r is not None else None

    def _hit(self, context):
        o, d = L.mouse_ray(context, self.region, self.rv3d, *self.mouse)
        if _plane_mode[0]:
            return self._plane_hit(context, o, d)
        return L.ray_live(context, o, d, backfaces=SETTINGS["backfaces"])

    def _plane_hit(self, context, o, d):
        """Where the mouse ray meets the drawing plane: facing the view, through the 3D cursor."""
        from mathutils.geometry import intersect_line_plane
        n = (self.rv3d.view_rotation @ Vector((0.0, 0.0, -1.0))).normalized()
        _view_dir[0] = n
        c = _rig_or_cursor(context)
        if SETTINGS["depth_lock"]:
            # Depth Lock: every new point at the locked depth (the 3D cursor or a vertex picked with Ctrl+D)
            dp = SETTINGS["depth_point"]
            c = dp if dp is not None else c
        else:
            # new points sit at the depth of the points already drawn near the mouse (so a quad completed from
            # a corner stays flat with it), the 3D cursor only for the first ones. Only one depth layer counts:
            # in a side view the far side of a head sits right behind the near one (see plane_depth_center)
            try:
                bm = self._bm()
                m = Vector(self.mouse)
                cands = []
                for v in nearest(list(bm.verts), self.to2d, self.mouse, lambda v: _world(self.obj, v.co), 6, 250):
                    w = _world(self.obj, v.co)
                    xy = self.to2d(w)
                    if xy is not None:
                        cands.append((w, (Vector(xy) - m).length, xy))
                pc = plane_depth_center(cands, n)
                if pc is not None:
                    c = pc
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
        from . import autosave; autosave.session_end("quad_draw")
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
        if self.drag is None and self.edrag is None and self.press is None and not getattr(self, 'slide', None) and \
                not getattr(self, 'bext', None) and not getattr(self, 'mmb_relax', None) and \
                not getattr(self, 'menu', None):     # mid-drag (or with the menu open) stay in the view it began in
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
        from . import autosave
        if autosave.handle_save_key(self, context, event):
            return {'RUNNING_MODAL'}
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
            if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS' and event.shift:
                from . import patterns as PP
                PP.qd_cycle(self, context, 1 if event.type == 'WHEELUPMOUSE' else -1)
                return {'RUNNING_MODAL'}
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
        alt_del = SETTINGS["alt_delete"] and not _maya_nav()
        if event.alt and not alt_del and event.type in {'LEFTMOUSE', 'MIDDLEMOUSE', 'RIGHTMOUSE'}:
            self.alt = False                         # Maya navigation / Blender's emulated 3-button mouse:
            return {'PASS_THROUGH'}                  # Alt + mouse orbits / pans / zooms, it never deletes
        if not alt_del:
            self.alt = False                         # Alt doesn't mean delete (Ctrl+Shift does)
        if getattr(self, 'menu', None):              # the options menu takes every event while it is open
            return menu_event(self, context, event)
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
                if _contour_sync(self) is None:          # the ring was undone: nothing to change
                    self.region.tag_redraw()
                    return {'RUNNING_MODAL'}
                ct["count"] = max(4, min(64, ct["count"] + (2 if event.type == 'WHEELUPMOUSE' else -2)))
                self._remake_contour(context)
                return {'RUNNING_MODAL'}
            if event.type == 'MOUSEMOVE':
                self.region.tag_redraw()
                return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS' and event.shift and \
                not event.ctrl and self.press is None and self.drag is None:
            bm = self._bm()                          # Shift + wheel: the next / previous candidate face
            if MODPRO_OT_quad_draw._smart(self, context, bm) is not None:
                step = 1 if event.type == 'WHEELDOWNMOUSE' else -1
                self._sf_nth = max(0, getattr(self, "_sf_nth", 0) + step)
                self._sf_nth_at = tuple(self.mouse)
                self.region.tag_redraw()
                return {'RUNNING_MODAL'}
        if event.type == 'TAB':                     # Maya's Tab: held, a drag extends a border edge
            self.tab = event.value == 'PRESS' or (event.value != 'RELEASE' and self.tab)
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'RIGHTMOUSE' and event.value == 'PRESS' and not event.alt:
            open_menu(self, context)                 # Quad Draw options at the cursor
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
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
            elif event.ctrl:                         # Ctrl+MMB click: the loop goes in the middle
                bm = self._bm()
                tgt = self._ctrl_target(bm)
                if tgt is not None and tgt[0] == "loop":
                    insert_loop(context, self.obj, bm, tgt[1], 0.5)
                    self._update()
                    bpy.ops.ed.undo_push(message="Quad Draw loop")
                    return {'RUNNING_MODAL'}         # (away from an inner edge: Blender's Ctrl+MMB zoom)
            elif event.shift:                        # Shift+MMB drag: relax only the selected vertices
                bm = self._bm()
                if any(v.select and v.link_faces for v in bm.verts):
                    self.mmb_relax = {"border": _start_on_border(self, bm), "moved": False}
                    return {'RUNNING_MODAL'}         # (nothing selected: Blender's Shift+MMB pan)
        if event.type == 'MIDDLEMOUSE' and event.value == 'RELEASE' and getattr(self, 'mmb_relax', None):
            moved = self.mmb_relax.get("moved")
            self.mmb_relax = None
            if moved:
                self._update()
                bpy.ops.ed.undo_push(message="Quad Draw relax")
            return {'RUNNING_MODAL'}
        if event.type == 'MIDDLEMOUSE' and event.value == 'RELEASE' and (getattr(self, 'slide', None) or getattr(self, 'bext', None)):
            return self._end_mmb(context)
        if event.type == 'MOUSEMOVE':
            if getattr(self, 'mmb_relax', None):
                bm = self._bm()
                sel = {v for v in bm.verts if v.select}
                if sel and relax_brush(context, self.obj, bm, self.to2d, self.mouse, self.radius,
                                       strength=0.5 * max(0.15, min(1.0, getattr(self, "pressure", 1.0))),
                                       mode=_relax_mode_now(), start_on_border=self.mmb_relax["border"], only=sel):
                    self.mmb_relax["moved"] = True
                    self._update()
                self.region.tag_redraw()
                return {'RUNNING_MODAL'}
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
        if event.value == 'PRESS' and event.type in {'R', 'L', 'X', 'M', 'D', 'LEFT_BRACKET', 'RIGHT_BRACKET'}:
            return self._key(context, event.type)
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            return self._press(context, event)
        self._rev = getattr(self, "_rev", 0) + 1      # undo or another tool may change the mesh
        return {'PASS_THROUGH'}

    # ------------------------------------------------------------ keys
    def _key(self, context, k):
        import time
        bm = self._bm()
        shift, ctrl = getattr(self, "shift", False), getattr(self, "ctrl", False)
        if k == 'R':
            now = time.monotonic()
            if now - getattr(self, "_r_arm", 0.0) > R_CONFIRM_S:
                self._r_arm = now                    # first R: only arms it (the HUD asks for a second R)
                self.region.tag_redraw()
                return {'RUNNING_MODAL'}
            self._r_arm = 0.0
            relax(context, self.obj, bm, mode=_relax_mode_now())
            msg = "Quad Draw relax"
        elif k == 'L':
            e = edges_near(bm, self.to2d, self.mouse, self.obj)
            if e is None:
                return {'RUNNING_MODAL'}
            insert_loop(context, self.obj, bm, e)
            msg = "Quad Draw loop"
        elif k == 'X':
            on = symmetry_on(self.obj)
            if shift:                                # Shift+X: next axis (and on)
                cur = (sym_axis_of(self.obj) or SETTINGS["sym_axis"]) if on else SETTINGS["sym_axis"]
                SETTINGS["sym_axis"] = "XYZ"[("XYZ".index(cur) + 1) % 3] if on else cur
                set_symmetry(self.obj, True, L.live_object(context))
            elif ctrl:                               # Ctrl+X: Object / World space
                SETTINGS["sym_space"] = 'WORLD' if SETTINGS["sym_space"] == 'OBJECT' else 'OBJECT'
                if on:
                    set_symmetry(self.obj, True, L.live_object(context))
            else:
                set_symmetry(self.obj, not on, L.live_object(context))
            snap_center(context, self.obj, bm)
            self._status(context)
            msg = "Quad Draw symmetry"
        elif k == 'M':                               # relax mode: Auto-Lock → Interior → Border → All
            m = _relax_mode_now()
            SETTINGS["relax_mode"] = RELAX_MODES[(RELAX_MODES.index(m) + 1) % len(RELAX_MODES)]
            self._status(context)
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        elif k == 'D':                               # plane depth lock
            if ctrl:                                 # Ctrl+D: lock at the vertex under the mouse (or the 3D cursor)
                hv = None
                try:
                    hv = self._vert_hover(bm)
                except Exception:
                    near = nearest(list(bm.verts), self.to2d, self.mouse, lambda v: _world(self.obj, v.co), 1, 12)
                    hv = near[0] if near else None
                SETTINGS["depth_point"] = _world(self.obj, hv.co) if hv is not None else \
                    _rig_or_cursor(context).copy()
                SETTINGS["depth_lock"] = True
            else:
                SETTINGS["depth_lock"] = not SETTINGS["depth_lock"]
                if SETTINGS["depth_lock"] and SETTINGS["depth_point"] is None:
                    SETTINGS["depth_point"] = _rig_or_cursor(context).copy()
            self._status(context)
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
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
        if (event.ctrl and event.shift) or (event.alt and SETTINGS["alt_delete"] and not _maya_nav()):
            le = self._loop_edge(bm)
            if le is not None:
                delete_loop(bm, le)
            else:
                delete_at(bm, self.to2d, self.mouse, obj)
            self.press = None
            self._update()
            bpy.ops.ed.undo_push(message="Quad Draw")
        elif event.shift:
            self._relax_border = _start_on_border(self, bm)   # quad on release, relax brush if it drags
        elif event.ctrl or self.tab:
            tgt = ("extend", None) if self.tab and not event.ctrl else self._ctrl_target(bm)
            if tgt is not None and tgt[0] == "loop":
                e = tgt[1]                         # Maya: the loop goes where the cursor is along the edge
                insert_loop(context, obj, bm, e, loop_t(e, self.to2d, self.mouse, obj), e.verts[0])
                self.press = None
                self._update()
                bpy.ops.ed.undo_push(message="Quad Draw loop")
                return {'RUNNING_MODAL'}
            hit = self._hit(context)
            be = MODPRO_OT_quad_draw._nearest_border(self, bm, 400)
            es = [be] if be is not None else []
            if hit is not None and es:
                f = extend(context, obj, bm, es[0], hit[0])
                self.strip = MODPRO_OT_quad_draw._weld_strip(self, bm, f, es[0])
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
                self.press = None                 # (one undo step per dot: the release pushes nothing more)
        return {'RUNNING_MODAL'}

    def _fast(self, bm):
        """Screen coords from the cache, or None where it can't be used (tests, no numpy, no real view)."""
        if np is None or not hasattr(getattr(self, "rv3d", None), "perspective_matrix") or not hasattr(self.region, "width"):
            return None
        if not hasattr(self, "_sc"):
            self._sc, self._rev = ScreenCache(), 0
        # on a Live surface the back side is hidden (unless Snap to back faces is on); on the plane it's flat
        self._sc.cull = not _plane_mode[0] and not SETTINGS["backfaces"]
        try:
            return self._sc.get(bm, self.obj, self.region, self.rv3d, self._rev)
        except Exception:
            return None

    # ------------------------------------------------------------ smart Shift fill (see qdfill.py)
    def _view_key(self):
        pm = getattr(getattr(self, "rv3d", None), "perspective_matrix", None)
        return tuple(tuple(r) for r in pm) if pm is not None else id(self.to2d)

    def _sf_scene(self, context, bm):
        """What the smart fill searches: screen points of the vertices (from the screen cache when there is a
        real view), their mirror images with symmetry on, the edges, the last filled face."""
        from . import qdfill as QF
        obj = self.obj
        bm.verts.index_update()
        bm.verts.ensure_lookup_table()
        n = len(bm.verts)
        mw = obj.matrix_world
        live = L.live_object(context)
        mirror = mirror_world(obj, live)
        nan = (float("nan"), float("nan"))
        xy = self._fast(bm)
        img = None
        if xy is not None:
            if len(xy) != n:
                return None                       # the view is moving over a big mesh: no hover this frame
            E = self._sc.edges
            xy = np.asarray(xy, np.float64)
            if mirror is not None:
                if not hasattr(self, "_sc_img"):
                    self._sc_img = ScreenCache()
                self._sc_img.cull = self._sc.cull
                try:
                    img = self._sc_img.get(bm, obj, self.region, self.rv3d, getattr(self, "_rev", 0),
                                           mat=mirror @ mw)
                    img = np.asarray(img, np.float64) if img is not None and len(img) == n else None
                except Exception:
                    img = None
        else:
            if np is None:
                return None
            xy = np.array([self.to2d(mw @ v.co) or nan for v in bm.verts], np.float64).reshape(-1, 2)
            E = np.array([(e.verts[0].index, e.verts[1].index) for e in bm.edges], np.int64).reshape(-1, 2)
            if mirror is not None:
                mm = mirror @ mw
                img = np.array([self.to2d(mm @ v.co) or nan for v in bm.verts], np.float64).reshape(-1, 2)
        last = []
        for i, co in getattr(self, "_sf_last", None) or ():
            if 0 <= i < n and (bm.verts[i].co - co).length_squared < 1e-12:
                last.append(i)
        plane_side = plane_side_w = None
        if mirror is not None:
            ai = 'XYZ'.index(sym_axis_of(obj) or SETTINGS["sym_axis"])
            try:
                to_l = sym_frame(obj, live).inverted() @ mw
            except ValueError:
                to_l = None
            tol = 1e-4 * _size_hint(obj)
            if to_l is not None:
                def plane_side(i, to_l=to_l, ai=ai, tol=tol):
                    d = (to_l @ bm.verts[i].co)[ai]
                    return 0.0 if abs(d) <= tol else d
                fi = sym_frame(obj, live).inverted()
                stol = 0.015 * _size_hint(obj)          # (snap_center puts these on the plane)

                def plane_side_w(p, fi=fi, ai=ai, tol=stol):
                    d = (fi @ p)[ai]
                    return 0.0 if abs(d) <= tol else d
        if _plane_mode[0]:
            vr = getattr(getattr(self, "rv3d", None), "view_rotation", None)
            vd = (vr @ Vector((0.0, 0.0, -1.0))) if vr is not None else None
            normal_at = (lambda p, vd=vd: vd) if vd is not None else None
        else:
            def normal_at(p):
                h = L.closest_live(context, p)
                return h[1] if h is not None else None
        sc = QF.Scene(bm, xy, E, img=img, world=lambda i: mw @ bm.verts[i].co, last=last,
                      cursor=lambda: self._hit(context), weld_px=_weld_px(), mirror_w=mirror,
                      plane_side=plane_side, normal_at=normal_at, plane_side_w=plane_side_w)
        for arr, cache in ((xy, getattr(self, "_sc", None)), (img, getattr(self, "_sc_img", None))):
            if arr is not None and cache is not None and getattr(cache, "mid", None) is not None:
                sc.midhalf[id(arr)] = (cache.mid, cache.half)      # edge boxes, already projected
        return sc

    def _smart(self, context, bm):
        """The face Shift + click makes here (and Shift + hover previews): a qdfill.Cand or None. Cached per
        mouse position, view and mesh change, so the preview and the click are the same face."""
        from . import qdfill as QF
        nth = getattr(self, "_sf_nth", 0)
        anchor = getattr(self, "_sf_nth_at", None)
        if nth and (anchor is None or abs(self.mouse[0] - anchor[0]) + abs(self.mouse[1] - anchor[1]) > 10):
            nth = self._sf_nth = 0                # moved away: back to the best face
        key = (nth, getattr(self, "_rev", 0), tuple(self.mouse), MODPRO_OT_quad_draw._view_key(self), len(bm.verts), len(bm.edges),
               len(bm.faces), symmetry_on(self.obj), _plane_mode[0], tuple(getattr(self, "_sf_last", None) or ()))
        hit = getattr(self, "_sf_cache", None)
        if hit is not None and hit[0] == key:
            return hit[1]
        cand = None
        try:
            sc = MODPRO_OT_quad_draw._sf_scene(self, context, bm)
            if sc is not None:
                cand = QF.find(sc, self.mouse, getattr(self, "_sf_nth", 0))
                self._sf_stats = sc.stats
        except Exception as e:                    # never let the hover break the tool
            print("Mako quad draw (fill):", e)
            cand = None
        self._sf_cache = (key, cand)
        return cand

    def _smart_fill(self, context, bm):
        """Shift + click: makes the previewed face. Returns it or None."""
        cand = MODPRO_OT_quad_draw._smart(self, context, bm)
        if cand is None:
            return None
        f = fill_cand(context, self.obj, bm, cand)
        self._sf_nth = 0
        if f is not None:
            bm.verts.index_update()
            self._sf_last = tuple((v.index, v.co.copy().freeze()) for v in f.verts)
        return f

    def _weld_strip(self, bm, f, edge):
        """After Ctrl / Tab extend: the two new corners join an open vertex they land on (closing a strip onto
        existing retopo instead of leaving doubles). Returns the strip's next edge (index pair) or None."""
        if f is None:
            return None
        far = MODPRO_OT_quad_draw._far_edge(f, edge)
        if far is None:
            return None
        a, b = edge.verts
        new = list(far.verts)
        kept = []
        if SETTINGS["auto_weld"]:
            xy = getattr(getattr(self, "_sc", None), "xy", None) if np is not None else None
            bm.verts.ensure_lookup_table()
            for v in new:
                if not v.is_valid:
                    continue
                skip = {a, b} | set(new) | {o for g in v.link_faces for o in g.verts}
                pv = self.to2d(_world(self.obj, v.co))
                best = None
                if pv is not None:
                    px = _weld_px()
                    if xy is not None and len(xy) <= len(bm.verts) and len(xy):
                        with np.errstate(invalid='ignore'):
                            d2 = (xy[:, 0] - pv[0]) ** 2 + (xy[:, 1] - pv[1]) ** 2
                        cand = np.nonzero(d2 <= px * px)[0]
                        cand = cand[np.argsort(d2[cand])]
                        bm.verts.ensure_lookup_table()     # (a weld just before outdates it)
                        pool = [bm.verts[int(i)] for i in cand[:8] if int(i) < len(bm.verts)]
                    else:
                        pool = nearest(list(bm.verts), self.to2d, pv, lambda x: _world(self.obj, x.co), 8, px)
                    for o in pool:
                        if o not in skip and o.is_valid and (not o.link_faces or o.is_boundary):
                            q = self.to2d(_world(self.obj, o.co))
                            if q is not None and (Vector(q) - Vector(pv)).length <= px:
                                best = o
                                break
                if best is not None:
                    bmesh.ops.pointmerge(bm, verts=[v, best], merge_co=best.co.copy())
                    kept.append(best)
                else:
                    kept.append(v)
        else:
            kept = new
        kept = [v for v in kept if v.is_valid]
        if len(kept) != 2 or kept[0] is kept[1]:
            return None
        e = bm.edges.get(kept)
        if e is None or len(e.link_faces) > 1:
            return None                                  # closed onto existing faces: the strip ends here
        return MODPRO_OT_quad_draw._eref(bm, e)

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
        """A ring where the stroke cuts the Live surface; bridged to the previous ring (a tube). On an open
        surface the cut is an open curve: its ends stay ends, and it bridges into an open strip."""
        ct = self.contour
        hist = ct.setdefault("hist", [])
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
        pts, closed = contour_points(context, a_w, b_w, dm, near, ct["count"], info=True)
        if pts is None:
            self.report({'INFO'}, "Contours: the stroke must cross the Live part")
            return
        obj = self.obj
        bm = self._bm()
        if redo:
            prev, prev_closed = ct.get("prev"), ct.get("prev_closed", True)
        else:                                       # bridge to the newest ring still in the mesh (Ctrl+Z safe)
            top = _contour_top(self, bm)
            prev, prev_closed = (top["ring"], top.get("closed", True)) if top else (None, True)
        ring = []
        cen = sum(pts, Vector()) / len(pts)
        for w in pts:
            cl = L.closest_live(context, w)
            nrm = cl[1] if cl is not None else (w - cen).normalized()
            ring.append(bm.verts.new(_local(obj, w + nrm * _lift(obj))))
        for i in range(len(ring) if closed else len(ring) - 1):
            bm.edges.new((ring[i], ring[(i + 1) % len(ring)]))
        bm.verts.index_update()
        newf = []
        pv = self._resolve(bm, prev) if prev else None
        if pv and len(pv) == len(ring) and bool(prev_closed) == bool(closed):
            # line the rings up with the least twist (every start and both directions), then join with quads
            rr = align_ring(ring, [v.co for v in pv], closed, key=lambda v: v.co)
            spans = range(len(pv)) if closed else range(len(pv) - 1)
            for j in spans:
                a, b = pv[j], pv[(j + 1) % len(pv)]
                c, d = rr[(j + 1) % len(rr)], rr[j]
                try:
                    f = bm.faces.new((a, b, c, d))
                    _orient(context, obj, f)
                    newf.append(f)
                except ValueError:
                    pass
        bm.verts.index_update()
        entry = {"a": a_xy, "b": b_xy, "ring": [v.co.copy() for v in ring], "faces": len(newf), "closed": closed,
                 "count": len(ring), "was": []}
        if redo and hist:
            old = hist[-1]
            entry["was"] = old.get("was", []) + [old["ring"]]      # Ctrl+Z may bring an older version back
            hist[-1] = entry
        else:
            hist.append(entry)
        ct["last"] = entry
        ct["prev"] = [v.co.copy() for v in ring]
        ct["prev_closed"] = closed
        self._update()
        bpy.ops.ed.undo_push(message="Quad Draw contour")

    @staticmethod
    def _resolve(bm, cos):
        """The vertices sitting at these local positions (indices shift after deletes, positions don't)."""
        if not cos:
            return None
        from mathutils.kdtree import KDTree
        bm.verts.ensure_lookup_table()
        kd = KDTree(len(bm.verts))
        for i, v in enumerate(bm.verts):         # by position in the table (indices may be stale after undo)
            kd.insert(v.co, i)
        kd.balance()
        out = []
        for c in cos:
            co, i, d = kd.find(c)
            if i is None or d > 1e-6:
                return None
            out.append(bm.verts[i])
        return out

    def _remake_contour(self, context):
        """The wheel changes the points on the last ring: it is taken out and made again. The last ring is the
        newest one still in the mesh (after Ctrl+Z it may be an older version, or an earlier ring): that one
        is replaced, so no ring is ever left doubled."""
        ct = self.contour
        bm = self._bm()
        bm.verts.ensure_lookup_table()
        top = _contour_top(self, bm)
        if top is None:
            ct["last"] = None
            return
        prev = _contour_top(self, bm, skip_last=True)          # (looked up while the old ring is still there)
        vs = self._resolve(bm, top["ring"]) or []
        if vs:
            bmesh.ops.delete(bm, geom=vs, context='VERTS')
        self._update()
        ok = prev is not None and len(prev["ring"]) == ct["count"] and prev.get("closed", True) == top.get("closed", True)
        ct["prev"] = prev["ring"] if ok else None              # a tube needs the same count on both rings
        ct["prev_closed"] = prev.get("closed", True) if ok else True
        self._make_contour(context, top["a"], top["b"], redo=True)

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
        be = MODPRO_OT_quad_draw._nearest_border(self, bm, 120)
        es = [be] if be is not None else []
        if not es:
            return False
        chain = border_chain(es[0])
        old = loop_verts(chain)
        mid = sum((_world(obj, v.co) for v in old), Vector()) / max(1, len(old))
        start = self._edge_plane_point(context, mid)
        if start is None:
            return False                    # checked before extruding: nothing is left behind
        res = bmesh.ops.extrude_edge_only(bm, edges=chain)
        newv = [g for g in res["geom"] if isinstance(g, bmesh.types.BMVert)]
        pair = {}
        for nv in newv:
            for e in nv.link_edges:
                o = e.other_vert(nv)
                if o in old:
                    pair[o] = nv
        bm.verts.index_update()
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
        return c[0] + c[1] * _lift(self.obj) if c is not None else w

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
        xy = self._fast(bm) if hasattr(self, "_fast") else None
        if xy is not None and len(xy) == len(bm.verts) and getattr(self._sc, "edges", None) is not None:
            bm.verts.ensure_lookup_table()
            i = self._sc.edge(xy, self.mouse, 24)       # (the screen cache: no Python loop over every edge)
            e = None
            if i is not None:
                a, b = self._sc.edges[i]
                e = bm.edges.get((bm.verts[int(a)], bm.verts[int(b)]))
        else:
            e = edges_near(bm, self.to2d, self.mouse, self.obj, maxdist=24)
        if e is not None and not (e.is_boundary or e.is_wire) and any(len(f.verts) == 4 for f in e.link_faces):
            return ("loop", e)
        be = MODPRO_OT_quad_draw._nearest_border(self, bm, 400)
        return ("extend", be) if be is not None else None

    def _nearest_border(self, bm, maxpx):
        """The border (or wire) edge whose middle is nearest the mouse on screen, within maxpx, or None. Uses the
        screen cache (vectorised) when there is a real view."""
        xy = self._fast(bm) if hasattr(self, "_fast") else None
        sc = getattr(self, "_sc", None)
        if xy is not None and len(xy) == len(bm.verts) and getattr(sc, "edges", None) is not None and \
                len(sc.edges) == len(bm.edges):
            key = (getattr(self, "_rev", 0), len(bm.verts), len(bm.edges), len(bm.faces))
            bmk = getattr(self, "_bmask", None)
            if bmk is None or bmk[0] != key:
                bmk = (key, np.array([e.is_boundary or e.is_wire for e in bm.edges], bool))
                self._bmask = bmk
            mask = bmk[1]
            if not mask.any():
                return None
            E = sc.edges
            mid = (xy[E[:, 0]] + xy[E[:, 1]]) * 0.5
            with np.errstate(invalid='ignore'):
                d2 = (mid[:, 0] - self.mouse[0]) ** 2 + (mid[:, 1] - self.mouse[1]) ** 2
            d2 = np.where(mask & ~np.isnan(d2), d2, np.inf)
            k = int(np.argmin(d2))
            if not np.isfinite(d2[k]) or d2[k] > maxpx * maxpx:
                return None
            bm.verts.ensure_lookup_table()
            return bm.edges.get((bm.verts[int(E[k, 0])], bm.verts[int(E[k, 1])]))
        es = nearest(border_edges(bm), self.to2d, self.mouse,
                     lambda e: _world(self.obj, (e.verts[0].co + e.verts[1].co) / 2), 1, maxpx)
        return es[0] if es else None

    def _face_under(self, bm):
        """face_under, but only over the faces around the mouse (screen cache) when there is a real view."""
        xy = self._fast(bm) if hasattr(self, "_fast") else None
        if xy is None or len(xy) != len(bm.verts):
            return face_under(bm, self.to2d, self.mouse, self.obj)
        mx, my = self.mouse
        with np.errstate(invalid='ignore'):
            d2 = (xy[:, 0] - mx) ** 2 + (xy[:, 1] - my) ** 2
        idx = np.argsort(np.where(np.isnan(d2), np.inf, d2))[:48]
        bm.verts.ensure_lookup_table()
        bm.verts.index_update()
        faces = {f for i in idx if np.isfinite(d2[i]) for f in bm.verts[int(i)].link_faces}
        if not faces:
            return None
        from mathutils.geometry import intersect_point_tri_2d
        m = Vector(self.mouse)
        best, bd = None, 1e18
        for f in faces:
            pts = [xy[v.index] for v in f.verts]
            if any(p[0] != p[0] for p in pts):
                continue
            pts = [Vector((float(p[0]), float(p[1]))) for p in pts]
            if any(intersect_point_tri_2d(m, pts[0], pts[i], pts[i + 1]) for i in range(1, len(pts) - 1)):
                d = (sum(pts, Vector((0, 0))) / len(pts) - m).length
                if d < bd:
                    best, bd = f, d
        return best

    def _weld_target(self, bm, v):
        """weld_target through the screen cache (the draw runs it every frame while a vertex is dragged)."""
        xy = self._fast(bm) if hasattr(self, "_fast") else None
        if xy is None or len(xy) != len(bm.verts) or v is None or not v.is_valid:
            return weld_target(bm, v, self.to2d, self.obj)
        pv = self.to2d(_world(self.obj, v.co))
        if pv is None:
            return None
        px = _weld_px()
        with np.errstate(invalid='ignore'):
            d2 = (xy[:, 0] - pv[0]) ** 2 + (xy[:, 1] - pv[1]) ** 2
        cand = np.nonzero(d2 < px * px)[0]
        if not len(cand):
            return None
        skip = {o for e in v.link_edges for o in e.verts} | {o for f in v.link_faces for o in f.verts} | {v}
        bm.verts.ensure_lookup_table()
        best, bd = None, px
        for i in cand[np.argsort(d2[cand])][:12]:
            o = bm.verts[int(i)]
            if o in skip:
                continue
            q = self.to2d(_world(self.obj, o.co))
            if q is None:
                continue
            d = (Vector(q) - Vector(pv)).length
            if d < bd:
                best, bd = o, d
        return best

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
                    w = c[0] + c[1] * _lift(obj) if isinstance(c, tuple) else c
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
                v.co = _local(obj, hit[0] + hit[1] * _lift(obj))
                self._update()
            return
        if self.press is None:
            return
        px, py, sh, ct = self.press
        moved = abs(self.mouse[0] - px) > 6 or abs(self.mouse[1] - py) > 6
        if sh and not ct and moved:
            self.brushing = True
            relax_brush(context, obj, self._bm(), self.to2d, self.mouse, self.radius,
                        strength=0.5 * max(0.15, min(1.0, getattr(self, "pressure", 1.0))),
                        mode=_relax_mode_now(), start_on_border=getattr(self, "_relax_border", False))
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
                    self.strip = MODPRO_OT_quad_draw._weld_strip(self, bm, f, edge)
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
            for v in (vs if SETTINGS["auto_weld"] else ()):  # never onto the edge's own other end or its neighbours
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
            if v is not None and SETTINGS["auto_weld"] and \
                    weld(bm, v, self.to2d, obj, exclude=near) is not None:   # not onto its own neighbours
                bm.normal_update()
            snap_center(context, obj, bm)
            self.drag = None
            changed = True
        elif self.press is not None:
            px, py, sh, ct = self.press
            if sh and not ct and not self.brushing:
                changed = MODPRO_OT_quad_draw._smart_fill(self, context, bm) is not None    # exactly the previewed face (or none)
                if changed:
                    snap_center(context, obj, bm)
            else:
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
        A2 = _qtok()
        warn = A2.hx(A2.G["warn"]) if A2 else (0.98, 0.65, 0.3, 1)
        bad = A2.hx(A2.G["danger"]) if A2 else (0.97, 0.45, 0.45, 1)
        _hud_bar(16 * s, 16 * s, [("Faces", str(st["faces"]), None),
                                  ("Tris", str(st["tris"]), bad if st["tris"] else None),
                                  ("N-gons", str(st["ngons"]), (0.78, 0.55, 0.99, 1) if st["ngons"] else None),
                                  ("Poles", str(len(st["poles"])), warn if st["poles"] else None)], s)

    def _draw_modes(self, s):
        """A second HUD line: relax mode, symmetry, weld, surface / plane options (what the keys change)."""
        S = SETTINGS
        on = symmetry_on(self.obj)
        items = [("Relax", RELAX_NAMES[_relax_mode_now()], True),
                 ("Sym", f"{sym_axis_of(self.obj) or S['sym_axis']} · {S['sym_space'].title()}" if on else "Off", on),
                 ("Weld", f"{int(_weld_px())} px" if S["auto_weld"] else "Off", S["auto_weld"])]
        if _plane_mode[0]:
            items.append(("Depth", "Locked" if S["depth_lock"] else "Auto", S["depth_lock"]))
        else:
            items.append(("Offset", "0" if not S["offset"] else f"{S['offset'] * 100:g}%", True))
            if S["backfaces"]:
                items.append(("Back faces", "On", True))
        A2 = _qtok()
        on_c = A2.hx(A2.BRAND2) if A2 else (0.55, 0.78, 1.0, 1)
        _hud_bar(16 * s, 48 * s, [(k, v, on_c if act else None) for k, v, act in items], s)

    def _dot_list(self, bm):
        """Indices of the loose dots (cached per mesh change: the draw doesn't walk the whole mesh each frame)."""
        key = (getattr(self, "_rev", 0), len(bm.verts), len(bm.edges))
        c = getattr(self, "_dots_c", None)
        if c is None or c[0] != key:
            bm.verts.ensure_lookup_table()
            c = (key, [i for i, v in enumerate(bm.verts) if not v.link_edges])
            self._dots_c = c
        else:
            bm.verts.ensure_lookup_table()
        return [i for i in c[1] if i < len(bm.verts)]

    def _draw_cand(self, cand, s):
        """The Shift preview: the face (translucent fill + outline), its corners, the new point at the cursor;
        with symmetry, a face found on the mirrored half is also shown where it is made."""
        pts = cand.pts
        amber = (1.0, 0.8, 0.2, 0.95)
        try:
            import gpu
            from gpu_extras.batch import batch_for_shader
            sh = hud._sh()
            gpu.state.blend_set('ALPHA')
            tris = []
            for i in range(1, len(pts) - 1):
                tris += [pts[0], pts[i], pts[i + 1]]
            b = batch_for_shader(sh, 'TRIS', {"pos": tris})
            sh.bind()
            sh.uniform_float("color", (1.0, 0.8, 0.2, 0.22))
            b.draw(sh)
        except Exception as e:
            print("Mako quad draw (preview fill):", e)
        for i in range(len(pts)):
            line(*pts[i], *pts[(i + 1) % len(pts)], 2.5 * s, amber)
        for v, p in zip(cand.verts, pts):
            if v < 0:
                hud.rrect(p[0] - 5 * s, p[1] - 5 * s, 10 * s, 10 * s, 5 * s, amber)
            else:
                ring(p[0], p[1], 5 * s, 1.6 * s, amber, seg=16)
        if cand.side == 1:                          # found on the mirrored half: the real face goes here
            obj = self.obj
            bm = self._bm()
            bm.verts.ensure_lookup_table()
            real = []
            for v in cand.verts:
                if v >= 0:
                    real.append(self.to2d(_world(obj, bm.verts[v].co)) if v < len(bm.verts) else None)
                else:
                    real.append(self.to2d(cand.cursor_w[0]) if cand.cursor_w else None)
            if all(real):
                for i in range(len(real)):
                    line(*real[i], *real[(i + 1) % len(real)], 1.4 * s, (1.0, 0.8, 0.2, 0.45))

    def _draw(self):
        if bpy.context.region != self.region or getattr(self, "_ui_hover", False):
            return
        try:
            s = bpy.context.preferences.system.ui_scale or 1.0      # (0 when no window is open)
            mx, my = self.mouse
            bm = self._bm()
            obj = self.obj
            self._draw_stats(bm, s)
            ct = getattr(self, "contour", None)
            if ct:                                       # contour mode: the stroke being drawn
                if ct.get("start"):
                    line(*ct["start"], mx, my, 2.5 * s, (0.25, 0.85, 0.95, 0.95))
                ring(mx, my, 6 * s, 1.8 * s, (0.25, 0.85, 0.95, 0.95))
                _hud_tag(mx + 14 * s, my + 12 * s, f"Contours · {ct['count']} points", s)
                draw_menu(self, s)
                return
            col = BRAND_RGBA
            if self.shift and not self.ctrl and not self.brushing:
                cand = MODPRO_OT_quad_draw._smart(self, bpy.context, bm)      # the very face a click makes
                if cand is not None:
                    MODPRO_OT_quad_draw._draw_cand(self, cand, s)
            tgt = self._ctrl_target(bm) if self.ctrl and not self.shift else None
            if tgt is not None and tgt[0] == "loop":
                e_ = tgt[1]                              # the loop follows the cursor along the edge
                pl = loop_preview(obj, e_, self.to2d, loop_t(e_, self.to2d, self.mouse, obj), e_.verts[0])
                for i in range(len(pl) - 1):
                    line(*pl[i], *pl[i + 1], 2.5 * s, (1, 0.8, 0.2, 0.95))
            elif (self.ctrl or self.tab) and not self.shift:
                be = MODPRO_OT_quad_draw._nearest_border(self, bm, 400)
                es = [be] if be is not None else []
                if es:
                    a = self.to2d(_world(obj, es[0].verts[0].co))
                    b = self.to2d(_world(obj, es[0].verts[1].co))
                    if a and b:
                        line(*a, *b, 4 * s, (1, 0.8, 0.2, 0.95))
                        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                        line(*mid, mx, my, 1.5 * s, (1, 0.8, 0.2, 0.7))
            if self.shift and not self.ctrl:
                ring(mx, my, self.radius, 1.2 * s, (*BRAND_RGBA[:3], 0.55 if not self.brushing else 0.9))
            if symmetry_on(obj):
                live = L.live_object(bpy.context)
                mwl = sym_frame(obj, live)
                ai = 'XYZ'.index(sym_axis_of(obj) or SETTINGS["sym_axis"])
                r_ = 0.6 * _size_hint(obj)
                for k in range(3):                       # the mirror plane: its two in-plane axes, faint
                    if k == ai:
                        continue
                    d_ = Vector((0.0, 0.0, 0.0))
                    d_[k] = r_
                    a, b = self.to2d(mwl @ -d_), self.to2d(mwl @ d_)
                    if a and b:
                        line(*a, *b, 1.2 * s, (0.65, 0.55, 0.99, 0.5))
            le = self._loop_edge(bm) if (self.alt or (self.ctrl and self.shift)) and not getattr(self, 'slide', None) else None
            if le is not None:                          # delete: on an edge, its whole loop goes red
                for e in edge_loop(le):
                    pa, pb = self.to2d(_world(obj, e.verts[0].co)), self.to2d(_world(obj, e.verts[1].co))
                    if pa and pb:
                        line(*pa, *pb, 3 * s, (0.97, 0.36, 0.36, 0.95))
            elif self.alt or (self.ctrl and self.shift):  # delete: the face under the mouse goes red
                f = MODPRO_OT_quad_draw._face_under(self, bm)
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
                t = MODPRO_OT_quad_draw._weld_target(self, bm, dv) if SETTINGS["auto_weld"] else None
                if t is not None:
                    pt = self.to2d(_world(obj, t.co))
                    if pt:
                        ring(pt[0], pt[1], 9 * s, 2.2 * s, (0.3, 0.95, 0.6, 0.95))
                pd = self.to2d(_world(obj, dv.co)) if dv is not None else None
                if pd and SETTINGS["auto_weld"]:          # the weld tolerance, around the vertex being moved
                    ring(pd[0], pd[1], _weld_px(), 1.0 * s, (0.3, 0.95, 0.6, 0.35))
            if self.drag is not None or self.edrag is not None:
                lbl = f"Weld {int(_weld_px())} px" if SETTINGS["auto_weld"] else "Auto-weld off"
                _hud_tag(mx + 14 * s, my - 22 * s, lbl, s)
            ring(mx, my, 7 * s, 1.8 * s, col)
            for i in MODPRO_OT_quad_draw._dot_list(self, bm):
                p = self.to2d(_world(obj, bm.verts[i].co))
                if p:
                    hud.rrect(p[0] - 4 * s, p[1] - 4 * s, 8 * s, 8 * s, 4 * s, (*BRAND_RGBA[:3], 0.95))
            if _plane_mode[0] and SETTINGS["depth_lock"] and SETTINGS["depth_point"] is not None:
                pdp = self.to2d(SETTINGS["depth_point"])         # where the locked depth was taken
                if pdp:
                    ring(pdp[0], pdp[1], 6 * s, 1.6 * s, (0.98, 0.75, 0.25, 0.9))
            import time
            if time.monotonic() - getattr(self, "_r_arm", 0.0) <= R_CONFIRM_S:
                _hud_tag(mx + 14 * s, my + 14 * s, "Press R again to relax everything", s, warn=True)
            self._draw_modes(s)
            draw_menu(self, s)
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


class MODPRO_OT_reenter_tool(bpy.types.Operator):
    """Back into the last Mako drawing tool (Maya's Y: re-enter the last tool). Active with Maya navigation on"""
    bl_idname = "modpro.reenter_tool"
    bl_label = "Re-enter Last Tool"
    bl_options = {'INTERNAL'}

    @classmethod
    def poll(cls, context):
        # off: the key falls through to Blender's own Y (Split in Edit Mode)
        return (_last_tool[0] is not None and _maya_nav() and context.area is not None
                and context.area.type == 'VIEW_3D')

    def invoke(self, context, event):
        mod, name = _last_tool[0].split(".", 1)
        try:
            return getattr(getattr(bpy.ops, mod), name)('INVOKE_DEFAULT')
        except (AttributeError, RuntimeError):
            return {'CANCELLED'}


classes = (MODPRO_OT_quad_draw, MODPRO_OT_retopo_relax, MODPRO_OT_reenter_tool)
_keymaps = []


def register():
    for c in classes:
        bpy.utils.register_class(c)
    try:
        kc = bpy.context.window_manager.keyconfigs.addon
    except AttributeError:
        kc = None
    if kc:
        for name in ("Mesh", "Object Mode"):
            km = kc.keymaps.new(name=name, space_type='EMPTY')
            _keymaps.append((km, km.keymap_items.new(MODPRO_OT_reenter_tool.bl_idname, 'Y', 'PRESS')))


def unregister():
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _keymaps.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
