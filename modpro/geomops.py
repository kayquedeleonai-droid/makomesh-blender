# Mako Mesh — Geometry engine: every History action in plain bmesh
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako geometry engine: every action in plain bmesh.

Each function takes a bmesh with the selection already made and the parameters (p),
changes the geometry and leaves the result selected (as Blender would).
It works in Edit Mode and outside it, so the History can rebuild everything.
"""

from math import atan2, cos, sin, pi, radians

import bmesh
from mathutils import Vector

TITLES = {
    'EXTRUDE': "Extrude", 'INSET': "Inset", 'BEVEL': "Bevel", 'PANEL_LINE': "Panel Line", 'CIRCLE': "Circle",
    'HOLE': "Round Hole", 'FLATTEN': "Flatten", 'STRAIGHTEN': "Straighten", 'RELAX': "Relax",
    'SUBDIVIDE': "Subdivide", 'MERGE': "Merge at Center", 'BRIDGE': "Bridge", 'GRID_FILL': "Grid Fill",
    'FILL': "Fill", 'DISSOLVE': "Planar Dissolve", 'QUADS': "Tris to Quads", 'MARK': "Mark Edges",
    'SYMMETRIZE': "Symmetrize", 'CLEANUP': "Clean Up Mesh", 'MOVE': "Manual edit (position)",
    'CHECKPOINT': "Manual edit (topology)", 'SUPPORT': "Support Loops", 'CIRCULARIZE': "Circularize", 'SPIN': "Spin",
    'BEND': "Bend Face", 'SMOOTH_SUB': "Smooth Subdivide",
}
ICONS = {
    'EXTRUDE': "extrude", 'INSET': "inset", 'BEVEL': "bevel", 'PANEL_LINE': "panel_line", 'CIRCLE': "circle",
    'HOLE': "hole", 'FLATTEN': "flatten", 'STRAIGHTEN': "straighten", 'RELAX': "relax", 'SUBDIVIDE': "subdivide",
    'MERGE': "merge", 'BRIDGE': "bridge", 'GRID_FILL': "gridfill", 'FILL': "fill", 'DISSOLVE': "dissolve",
    'QUADS': "quads", 'MARK': "mark_sharp", 'SYMMETRIZE': "sym_x", 'CLEANUP': "cleanup", 'MOVE': "edit_mode",
    'CHECKPOINT': "edit_mode", 'SUPPORT': "support_loops", 'CIRCULARIZE': "circularize", 'SPIN': "spin",
    'BEND': "bend_face", 'SMOOTH_SUB': "sm_smooth",
}
# editable fields of each step (property, label)
SHOWN = {}          # step kind -> function(step, field): is this value of any use right now?


def fields_of(st):
    """[(property, label)] of a step, without the values that do nothing in its present state."""
    test = SHOWN.get(st.op)
    return [f for f in FIELDS.get(st.op, []) if test is None or test(st, f[0])]


FIELDS = {
    'EXTRUDE': [("amount", "Distance"), ("ext_elem", "Extrude"), ("ext_dir", "Direction"), ("individual", "Individual Faces")],
    'INSET': [("thickness", "Thickness"), ("depth", "Depth"), ("inset_individual", "Individual"),
              ("outset", "Outset"), ("inset_round", "Round Corners"), ("inset_keep", "Keep Shape")],
    'BEVEL': [("width", "Size"), ("segments", "Segments"), ("profile", "Profile"), ("vertices", "Vertices Only"),
              ("bev_corner", "Corner"), ("bev_wide", "Wide Edges"), ("bev_axis", "Wide Along"), ("bev_limit", "Limit")],
    'PANEL_LINE': [("pl_width", "Width"), ("pl_depth", "Depth")],
    'CIRCLE': [("influence", "Influence"), ("circle_cuts", "Extra Divisions"), ("uniform", "Even Spacing")],
    'HOLE': [("hole_margin", "Margin"), ("hole_segments", "Sides"), ("hole_thickness", "Rim"),
             ("hole_depth", "Depth")],
    'FLATTEN': [("flat_plane", "Plane"), ("flat_to", "Level"), ("influence", "Influence")],
    'STRAIGHTEN': [("uniform", "Even Spacing")],
    'RELAX': [("relax_factor", "Strength"), ("relax_repeat", "Iterations")],
    'SUBDIVIDE': [("sub_cuts", "Cuts")],
    'MERGE': [],
    'BRIDGE': [("bridge_cuts", "Cuts"), ("bridge_smooth", "Smooth"), ("bridge_twist", "Twist")],
    'SPIN': [("spin_angle", "Angle"), ("spin_steps", "Steps"), ("spin_axis", "Axis"),
             ("spin_merge", "Weld Seam")],
    'BEND': [("bend_angle", "Angle")],
    'GRID_FILL': [("grid_span", "Side"), ("grid_offset", "Rotate")],
    'FILL': [],
    'DISSOLVE': [("dissolve_angle", "Angle")],
    'QUADS': [],
    'MARK': [("mark_kind", "Type"), ("mark_value", "Strength"), ("mark_soft", "Softness"), ("mark_clear", "Clear")],
    'SYMMETRIZE': [("sym_axis", "Axis"), ("sym_positive", "From + to −")],
    'CLEANUP': [("clean_dist", "Distance")],
    'MOVE': [("influence", "Influence")],
    'CHECKPOINT': [],
    'SUPPORT': [("support_width", "Distance"), ("support_auto", "Hard Edges (auto)"), ("support_angle", "Angle")],
    'SMOOTH_SUB': [("smooth_levels", "Levels"), ("smooth_amount", "Smoothness"), ("smooth_keep", "Keep Sharp Edges"),
                   ("smooth_shade", "Shade Smooth")],
    'CIRCULARIZE': [("circ_twist", "Twist"), ("circ_size", "Size"), ("circ_ring", "Ring Around"),
                    ("circ_ring_size", "Ring Size"), ("circ_flatten", "Flatten")],
}


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def sel_faces(bm):
    return [f for f in bm.faces if f.select]


def sel_edges(bm):
    return [e for e in bm.edges if e.select]


def sel_verts(bm):
    return [v for v in bm.verts if v.select]


def _vkey(v):
    """A vertex's place, to pick 'the first' of a set the same way on every History rebuild (sets of bmesh
    elements iterate in memory order, which changes from one rebuild to the next)."""
    c = v.co
    return (round(c.x, 5), round(c.y, 5), round(c.z, 5))


def select_only(bm, faces=(), edges=(), verts=()):
    for seq in (bm.verts, bm.edges, bm.faces):
        for x in seq:
            x.select = False
    for f in faces:
        if f.is_valid:
            f.select = True
    for e in edges:
        if e.is_valid:
            e.select = True
    for v in verts:
        if v.is_valid:
            v.select = True
    bm.select_flush(True)


def _region_loops(bm):
    """Ordered loops of the selected edges, or of the border of the selected faces."""
    faces = sel_faces(bm)
    if faces:
        fs = set(faces)
        edges = [e for e in bm.edges if sum(1 for f in e.link_faces if f in fs) == 1]
    else:
        edges = sel_edges(bm)
    adj = {}
    for e in edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    seen, loops = set(), []
    for e0 in edges:
        if e0 in seen:
            continue
        comp, stack = set(), [e0]
        while stack:
            e = stack.pop()
            if e in comp:
                continue
            comp.add(e)
            for v in e.verts:
                stack.extend(x for x in adj[v] if x not in comp)
        seen |= comp
        verts = {v for e in comp for v in e.verts}
        deg = {v: sum(1 for e in adj[v] if e in comp) for v in verts}
        if any(d > 2 for d in deg.values()):
            continue
        ends = [v for v, d in deg.items() if d == 1]
        start = min(ends or verts, key=_vkey)     # not set order: the same start on every rebuild
        order, prev, cur = [start], None, start
        while True:
            nxt = None
            cands = [e.other_vert(cur) for e in adj[cur] if e in comp]
            cands = [o for o in cands if o is not prev and o not in order]
            if cands:
                # the edge list is in memory order (it changes between rebuilds): on a closed loop the start has
                # two ways to go, take the same one every time (else Round Hole / Circle come out another way)
                nxt = min(cands, key=_vkey) if len(cands) > 1 else cands[0]
            if nxt is None:
                break
            order.append(nxt)
            prev, cur = cur, nxt
        loops.append((order, not ends))
    return loops


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def _push_along_normals(verts, faces, amount):
    """Move vertices along the face normals (uniform thickness)."""
    fset = set(faces)
    moves = {}
    for v in verts:
        ns = [f.normal for f in v.link_faces if f in fset]
        if not ns:
            ns = [f.normal for f in v.link_faces]
        if not ns:
            continue
        n = sum(ns, Vector())
        if n.length < 1e-12:
            continue
        n.normalize()
        k = min(max(n.dot(m), 0.25) for m in ns)
        moves[v] = n * (amount / k)
    for v, d in moves.items():
        v.co += d


def _axis_offset(p, amount):
    """The move of an extrusion along a world axis, in the mesh's own space (None: along the normals)."""
    d = getattr(p, "ext_dir", 'NORMAL')
    if d == 'NORMAL':
        return None
    w = Vector((1.0 if d == 'X' else 0.0, 1.0 if d == 'Y' else 0.0, 1.0 if d == 'Z' else 0.0)) * amount
    ob = getattr(p, "id_data", None)
    if ob is not None and getattr(ob, "matrix_world", None) is not None:
        try:
            return ob.matrix_world.inverted_safe().to_3x3() @ w
        except Exception:
            pass
    return w


def extrude(bm, p):
    """Extrude what the selection is made of: faces, edges or vertices (the select mode decides: in Edge
    mode a face's edges are extruded as edges, not as the face)."""
    axis = _axis_offset(p, p.amount)
    elem = getattr(p, "ext_elem", 'AUTO')
    faces = sel_faces(bm) if elem in {'AUTO', 'FACE'} else []
    if faces:
        if p.individual:
            res = bmesh.ops.extrude_discrete_faces(bm, faces=faces)
            new = res['faces']
            for f in new:
                f.normal_update()
                d = f.normal * p.amount if axis is None else axis
                for v in f.verts:
                    v.co += d
        else:
            res = bmesh.ops.extrude_face_region(bm, geom=faces, use_keep_orig=False,
                                                use_normal_flip=False, use_select_history=False)
            new = [g for g in res['geom'] if isinstance(g, bmesh.types.BMFace)]
            bmesh.ops.delete(bm, geom=faces, context='FACES')
            for f in new:
                f.normal_update()
            nverts = {v for f in new for v in f.verts}
            if axis is None:
                _push_along_normals(nverts, new, p.amount)
            else:
                for v in nverts:
                    v.co += axis
        bm.normal_update()
        select_only(bm, faces=new)
        return True
    if elem == 'FACE':
        return False
    edges = sel_edges(bm) if elem in {'AUTO', 'EDGE'} else []
    if edges:
        if axis is None:
            n = Vector()
            for e in edges:
                for f in e.link_faces:
                    n += f.normal
            n = n.normalized() if n.length > 1e-9 else Vector((0, 0, 1))
            off = n * p.amount
        else:
            off = axis
        res = bmesh.ops.extrude_edge_only(bm, edges=edges)
        nv = [g for g in res['geom'] if isinstance(g, bmesh.types.BMVert)]
        ne = [g for g in res['geom'] if isinstance(g, bmesh.types.BMEdge)]
        for v in nv:
            v.co += off
        select_only(bm, edges=[e for e in ne if all(v in nv for v in e.verts)])
        bm.normal_update()
        return True
    if elem == 'EDGE':
        return False
    verts = sel_verts(bm)
    if verts:
        res = bmesh.ops.extrude_vert_indiv(bm, verts=verts)
        nv = res['verts']
        for old, v in zip(verts, nv):
            if axis is None:
                n = old.normal if old.normal.length > 1e-9 else Vector((0, 0, 1))
                v.co += n.normalized() * p.amount
            else:
                v.co += axis
        select_only(bm, verts=nv)
        return True
    return False


def inset(bm, p):
    """Smart Inset by default (never folds: short edges merge, crowded vertices stop before crossing);
    a step whose data says {"inset": "blender"} uses Blender's own Inset."""
    faces = sel_faces(bm)
    if not faces:
        return False
    from . import smart_inset
    inner = smart_inset.step_inset(bm, faces, p)
    select_only(bm, faces=[f for f in inner if f.is_valid])
    return True


def _has_hole(faces):
    """More than one outline around a region of faces."""
    links = {}
    for e in {e for f in faces for e in f.edges}:
        if sum(f in faces for f in e.link_faces) == 1:
            for v in e.verts:
                links.setdefault(v, []).append(e.other_vert(v))
    seen, loops = set(), 0
    for v in links:
        if v in seen:
            continue
        loops += 1
        todo = [v]
        while todo:
            w = todo.pop()
            if w not in seen:
                seen.add(w)
                todo += links[w]
    return loops > 1


def _make_way(bm):
    """Loops that cross a flat face shape nothing, but a bevel stops where they begin. The flat faces beside the edges lose
    them, as few as it takes. Returns the edges that are left of the ones to bevel."""
    mark = bm.edges.layers.int.get("mk_way") or bm.edges.layers.int.new("mk_way")       # a new layer: the edges are read again
    edges = sel_edges(bm)
    for e in bm.edges:
        e[mark] = 0
    for e in edges:
        e[mark] = 1
    flat, seen, regions = radians(0.3), set(), []
    for start in [f for e in edges for f in e.link_faces]:            # the flat regions the edges lie on
        if start in seen:
            continue
        seen.add(start)
        region, todo = [start], [start]
        while todo:
            f = todo.pop()
            for e in f.edges:
                if e[mark] or len(e.link_faces) != 2 or not e.smooth or e.seam:
                    continue
                g = next(x for x in e.link_faces if x is not f) if e.link_faces[0] is not e.link_faces[1] else f
                if g not in seen and g.material_index == start.material_index and g.normal.angle(start.normal, 9.0) < flat:
                    seen.add(g)
                    region.append(g)
                    todo.append(g)
        if len(region) > 1:
            regions.append((region, start.normal.copy()))
    for region, n in regions:
        inside = set(region)
        hole = _has_hole(inside)
        if not hole:
            made = bmesh.ops.dissolve_faces(bm, faces=region, use_verts=False)["region"]
        else:                                           # a face cannot have a hole: as few edges as it takes stay
            inner = [e for e in {e for f in region for e in f.edges} if all(f in inside for f in e.link_faces)]
            made = bmesh.ops.dissolve_limit(bm, angle_limit=flat, use_dissolve_boundaries=False, verts=[], edges=inner, delimit=set())["region"]
        for f in made:
            if isinstance(f, bmesh.types.BMFace) and f.is_valid:
                f.normal_update()
                if f.normal.dot(n) < 0:
                    f.normal_flip()
    for v in {v for e in bm.edges if e[mark] for v in e.verts}:      # points that are left in the middle of a straight edge
        if v.is_valid and len(v.link_edges) == 2 and all(e[mark] for e in v.link_edges):
            a, b = (e.other_vert(v).co - v.co for e in v.link_edges)
            if a.length > 1e-9 and b.length > 1e-9 and a.angle(-b) < flat:
                one = v.link_edges[0]
                far = one.other_vert(v)
                other = next(e for e in v.link_edges if e is not one).other_vert(v)
                bmesh.utils.vert_collapse_edge(v, one)
                joined = bm.edges.get((far, other)) if far.is_valid and other.is_valid else None
                if joined is not None:
                    joined[mark] = 1
    for f in bm.faces:
        f.select = False
    for e in bm.edges:
        e.select_set(bool(e[mark]))
    bm.edges.layers.int.remove(mark)
    return sel_edges(bm)


def _reach(lines, faces):
    """How far the new faces go from the edges they were made from: the width the bevel really has."""
    best = 0.0
    for v in {v for f in faces for v in f.verts}:
        near = 1e18
        for a, d, n in lines:
            t = max(0.0, min(1.0, (v.co - a).dot(d) / n))
            near = min(near, (v.co - a - d * t).length_squared)
        best = max(best, near)
    return best ** 0.5


def _bevel_free(bm, p, run):
    """run(edges, clamp) -> faces. Bevels the selected edges as wide as asked; the loops of flat faces make way when they are
    in it. What holds it then is the shape itself, and the step knows how far it got."""
    edges = sel_edges(bm)
    how = getattr(p, "bev_limit", 'LOOPS')
    if not edges or how == 'LOOPS' or len(edges) > 1500:
        return None
    lines = lambda es: [(e.verts[0].co.copy(), e.verts[1].co - e.verts[0].co, max((e.verts[1].co - e.verts[0].co).length_squared, 1e-18)) for e in es]
    if how == 'NONE':
        p.bev_held = 0.0
        return run(edges, False)
    L = lines(edges)
    trial = bm.copy()
    made = _bevel_raw(trial, sel_edges(trial), p.width, 1, 0.5, True)
    got = _reach(L, made) if made else 0.0
    trial.free()
    if got < p.width * 0.985:
        edges = _make_way(bm)
        L = lines(edges)
        faces = run(edges, True)
        got = _reach(L, [f for f in faces if f.is_valid]) if faces else 0.0
    else:
        faces = run(edges, True)
    p.bev_held = got if 0.0 < got < p.width * 0.985 else 0.0
    return faces


def _bevel_raw(bm, edges, width, segments, profile, clamp, cut=False):
    return bmesh.ops.bevel(bm, geom=list(dict.fromkeys(v for e in edges for v in e.verts)) + edges, offset=width, offset_type='OFFSET',
                           profile_type='SUPERELLIPSE', segments=segments, profile=profile, affect='EDGES', clamp_overlap=clamp,
                           material=-1, loop_slide=True, mark_seam=False, mark_sharp=False, harden_normals=False,
                           face_strength_mode='NONE', miter_outer='SHARP', miter_inner='SHARP', spread=0.1,
                           vmesh_method='CUTOFF' if cut else 'ADJ')['faces']


def _bevel(bm, offset, segments, profile, vertices):
    if vertices:
        geom = sel_verts(bm)
    else:
        geom = sel_edges(bm)
        geom = list(dict.fromkeys(v for e in geom for v in e.verts)) + geom
    if not geom:
        return []
    res = bmesh.ops.bevel(bm, geom=geom, offset=offset, offset_type='OFFSET', profile_type='SUPERELLIPSE',
                          segments=segments, profile=profile, affect='VERTICES' if vertices else 'EDGES',
                          clamp_overlap=True, material=-1, loop_slide=True, mark_seam=False, mark_sharp=False,
                          harden_normals=False, face_strength_mode='NONE', miter_outer='SHARP',
                          miter_inner='SHARP', spread=0.1, vmesh_method='ADJ')
    return res['faces']


def _bevel_ops(bm, edges, width, segments, profile, cut=False):
    return bmesh.ops.bevel(bm, geom=list({v for e in edges for v in e.verts}) + edges, offset=width, offset_type='OFFSET',
                           profile_type='SUPERELLIPSE', segments=segments, profile=profile, affect='EDGES', clamp_overlap=True,
                           material=-1, loop_slide=True, mark_seam=False, mark_sharp=False, harden_normals=False,
                           face_strength_mode='NONE', miter_outer='SHARP', miter_inner='SHARP', spread=0.1,
                           vmesh_method='CUTOFF' if cut else 'ADJ')['faces']


def bevel_run_through(bm, width, segments, profile, ratio, axis):
    """The upright edges get a wide round first; then the others get theirs, and it follows around the wide ones: the
    corner of a machined part, where the widest edge runs through."""
    mark = bm.edges.layers.int.get("mk_bev") or bm.edges.layers.int.new("mk_bev")
    edges = sel_edges(bm)
    up = Vector([axis == k for k in "XYZ"])
    wide = [e for e in edges if e.calc_length() > 1e-9 and abs((e.verts[1].co - e.verts[0].co).normalized().dot(up)) > 0.9]
    rest = [e for e in edges if e not in set(wide)]
    if not wide or not rest:
        return None
    rs = set(rest)
    ends = [v.co.copy() for v in {v for e in wide for v in e.verts} if any(x in rs for x in v.link_edges)]
    for e in bm.edges:
        e[mark] = 1 if e in rs else 0
    made = set(_bevel_ops(bm, wide, width * ratio, max(segments, 2) * 2, profile))
    todo = [e for e in bm.edges if e[mark]]
    for e in bm.edges:              # the new round's own outline at those corners: the second bevel goes around it
        lf = e.link_faces
        if not e[mark] and len(lf) == 2 and (lf[0] in made) != (lf[1] in made):
            flat = lf[1] if lf[0] in made else lf[0]
            mid = (e.verts[0].co + e.verts[1].co) / 2
            if abs(flat.normal.dot(up)) > 0.6 and min((mid - q).length for q in ends) < width * ratio * 1.6:
                todo.append(e)
    lo, hi = {f for f in made}, _bevel_ops(bm, list(dict.fromkeys(todo)), width, segments, profile)
    bm.edges.layers.int.remove(bm.edges.layers.int["mk_bev"])
    return [f for f in lo if f.is_valid] + [f for f in hi if f.is_valid]


def bevel(bm, p):
    how = getattr(p, "bev_corner", 'EVEN')
    faces = None
    if not p.vertices and how == 'RUN':
        faces = bevel_run_through(bm, p.width, p.segments, p.profile, p.bev_wide, p.bev_axis)
    elif not p.vertices:
        faces = _bevel_free(bm, p, lambda es, clamp: _bevel_raw(bm, es, p.width, p.segments, p.profile, clamp, how == 'CUT'))
    if faces is None and not p.vertices and how == 'CUT':
        faces = _bevel_ops(bm, sel_edges(bm), p.width, p.segments, p.profile, True) if sel_edges(bm) else []
    if faces is None:
        faces = _bevel(bm, p.width, p.segments, p.profile, p.vertices)
    if not faces:
        return False
    select_only(bm, faces=faces)
    return True


def panel_line(bm, p):
    faces = _bevel(bm, p.pl_width / 2, 1, 0.5, False)
    if not faces:
        return False
    select_only(bm, faces=faces)
    for f in faces:
        f.normal_update()
    class _P:
        amount = -p.pl_depth
        individual = False
    return extrude(bm, _P)


def split_edges(edges, cuts):
    for e in list(edges):
        start, remaining = e.verts[0], e
        for i in range(cuts):
            ne, nv = bmesh.utils.edge_split(remaining, start, 1.0 / (cuts + 1 - i))
            nv.select = True
            ne.select = True
            remaining = next(x for x in nv.link_edges if start not in x.verts and x in (remaining, ne))
            start = nv


def _newell(pts, c):
    n = Vector()
    for i in range(len(pts)):
        n += (pts[i] - c).cross(pts[(i + 1) % len(pts)] - c)
    return n


def circle_loops(bm, influence=1.0, uniform=True, cuts=0, inscribed=False):
    if cuts > 0:
        edges = []
        for verts, closed in _region_loops(bm):
            if closed:
                for i in range(len(verts)):
                    e = bm.edges.get((verts[i], verts[(i + 1) % len(verts)]))
                    if e:
                        edges.append(e)
        split_edges(edges, cuts)
    done = 0
    for verts, closed in _region_loops(bm):
        if not closed or len(verts) < 3:
            continue
        pts = [v.co.copy() for v in verts]
        c = sum(pts, Vector()) / len(pts)
        n = _newell(pts, c)
        if n.length < 1e-12:
            continue
        n.normalize()
        q = [x - n * (x - c).dot(n) for x in pts]
        d = [(x - c).length for x in q]
        r = min(d) if inscribed else sum(d) / len(d)
        u = q[0] - c
        if u.length < 1e-12:
            continue
        u.normalize()
        w = n.cross(u)
        for i, v in enumerate(verts):
            if uniform:
                a = 2 * pi * i / len(verts)
            else:
                dd = q[i] - c
                a = atan2(dd.dot(w), dd.dot(u))
            v.co = v.co.lerp(c + (u * cos(a) + w * sin(a)) * r, influence)
        done += 1
    bm.normal_update()
    return done > 0


def circle(bm, p):
    return circle_loops(bm, p.influence, p.uniform, p.circle_cuts)


def hole(bm, p):
    faces = sel_faces(bm)
    if not faces:
        return False
    if len(faces) > 1:
        res = bmesh.ops.dissolve_faces(bm, faces=faces, use_verts=False)
        faces = res['region']
        select_only(bm, faces=faces)
    if len(faces) != 1:
        return False
    f = faces[0]
    if p.hole_margin > 0:
        bmesh.ops.inset_region(bm, faces=[f], thickness=p.hole_margin, depth=0, use_boundary=True,
                               use_even_offset=True)
    select_only(bm, faces=[f])
    n = len(f.verts)
    if n < p.hole_segments:
        split_edges(list(f.edges), -(-p.hole_segments // n) - 1)
    select_only(bm, faces=[f])
    circle_loops(bm, 1.0, True, 0, inscribed=True)
    if p.hole_thickness > 0:
        bmesh.ops.inset_region(bm, faces=[f], thickness=p.hole_thickness, depth=0, use_boundary=True,
                               use_even_offset=True)
        select_only(bm, faces=[f])
    if p.hole_depth > 0:
        class _P:
            amount = -p.hole_depth
            individual = False
        extrude(bm, _P)
    return True


def flatten(bm, p):
    """Put the selected points on one plane. Auto finds the plane they lie closest to; a row of points (an
    edge loop across a part) gets its bumps along the surface normal pressed out. X / Y / Z (world) give all
    the same X, Y or Z, without needing the right local axis."""
    verts = sel_verts(bm)
    if len(verts) < 2:
        return False
    import numpy as np
    plane = getattr(p, "flat_plane", 'AUTO')
    c = sum((v.co for v in verts), Vector()) / len(verts)
    ob = getattr(p, "id_data", None)
    mw = ob.matrix_world.to_3x3() if ob is not None and hasattr(ob, "matrix_world") else None
    if plane in {'LX', 'LY', 'LZ'}:
        n = Vector((1.0 if plane == 'LX' else 0.0, 1.0 if plane == 'LY' else 0.0, 1.0 if plane == 'LZ' else 0.0))
    elif plane == 'VIEW':
        n = Vector(getattr(p, "flat_view", (0.0, 0.0, 1.0)))
    elif plane in {'X', 'Y', 'Z'}:
        w = Vector((1.0 if plane == 'X' else 0.0, 1.0 if plane == 'Y' else 0.0, 1.0 if plane == 'Z' else 0.0))
        n = (mw.transposed() @ w) if mw is not None else w      # a world plane's normal, in the mesh's space
    else:
        if len(verts) < 3:
            return False
        vn = sum((v.normal for v in verts), Vector())
        faces = sel_faces(bm)
        n = sum((f.normal * f.calc_area() for f in faces), Vector()) if faces and plane == 'AUTO' else Vector()
        if plane == 'NORMAL':
            n = vn.copy()
        if n.length < 1e-12:
            a_ = np.array([tuple(v.co - c) for v in verts])
            wv, vec = np.linalg.eigh(a_.T @ a_)
            n = Vector(vec[:, 0])
            line = Vector(vec[:, 2])
            if wv[1] < 0.04 * max(wv[2], 1e-12) and vn.length > 1e-9:
                # nearly a straight row: any plane through the line fits; take the one that presses the
                # bumps along the surface out (normal = the vertex normals, minus the row's direction)
                m = vn - line * vn.dot(line)
                if m.length > 1e-9:
                    n = m
    if n.length < 1e-12:
        return False
    n.normalize()
    to = getattr(p, "flat_to", 'CENTER')
    if to != 'CENTER':
        ds = [(v.co - c).dot(n) for v in verts]
        c = c + n * (min(ds) if to == 'MIN' else max(ds))
    for v in verts:
        v.co = v.co.lerp(v.co - n * (v.co - c).dot(n), p.influence)
    bm.normal_update()
    return True


def straighten(bm, p):
    done = False
    for verts, closed in _region_loops(bm):
        if closed or len(verts) < 3:
            continue
        a, b = verts[0].co.copy(), verts[-1].co.copy()
        ab = b - a
        L2 = ab.length_squared
        if L2 < 1e-12:
            continue
        for i, v in enumerate(verts):
            t = i / (len(verts) - 1) if p.uniform else max(0.0, min(1.0, (v.co - a).dot(ab) / L2))
            v.co = a + ab * t
        done = True
    bm.normal_update()
    return done


def relax(bm, p):
    verts = sel_verts(bm)
    if not verts:
        return False
    for _ in range(p.relax_repeat):
        bmesh.ops.smooth_vert(bm, verts=verts, factor=p.relax_factor, use_axis_x=True, use_axis_y=True,
                              use_axis_z=True)
    bm.normal_update()
    return True


def subdivide(bm, p):
    edges = sel_edges(bm)
    if not edges:
        return False
    faces = sel_faces(bm)
    res = bmesh.ops.subdivide_edges(bm, edges=edges, cuts=p.sub_cuts, use_grid_fill=True,
                                    use_single_edge=False, use_only_quads=False)
    inner = [g for g in res['geom_inner'] + res['geom_split']]
    for g in inner:
        g.select = True
    for f in faces:
        if f.is_valid:
            f.select = True
    for f in bm.faces:
        if all(v.select for v in f.verts) and faces:
            f.select = True
    return True


def merge(bm, p):
    verts = sel_verts(bm)
    if len(verts) < 2:
        return False
    c = sum((v.co for v in verts), Vector()) / len(verts)
    bmesh.ops.pointmerge(bm, verts=verts, merge_co=c)
    return True


def _chains(edges):
    """Connected edge sets -> [(ordered verts, closed)] or None if a set branches."""
    edges = set(edges)
    out = []
    while edges:
        e0 = edges.pop()
        comp = {e0}
        stack = list(e0.verts)
        while stack:
            v = stack.pop()
            for e in v.link_edges:
                if e in edges:
                    edges.discard(e)
                    comp.add(e)
                    stack.extend(e.verts)
        verts = {v for e in comp for v in e.verts}
        deg = {v: sum(1 for e in v.link_edges if e in comp) for v in verts}
        if any(d > 2 for d in deg.values()):
            return None
        ends = [v for v, d in deg.items() if d == 1]
        closed = not ends
        start = min(ends or verts, key=_vkey)     # not set order: the same start on every rebuild
        order, prev = [start], None
        cur = start
        while True:
            nxt = [e.other_vert(cur) for e in cur.link_edges if e in comp and e.other_vert(cur) is not prev]
            if not nxt or nxt[0] is start:
                break
            if prev is None and len(nxt) > 1:
                nxt.sort(key=_vkey)             # a closed loop: the same way round on every rebuild
            prev, cur = cur, nxt[0]
            order.append(cur)
        out.append((order, closed, comp))
    # the chains in the same order on every rebuild (the set above pops them in memory order: a Bridge's
    # Twist then turned the other way on some rebuilds)
    out.sort(key=lambda c: _vkey(c[0][0]))
    return out


def _out_dir(v, loop_edges):
    """Direction pointing away from the mesh the loop belongs to (None for a bare wire loop)."""
    d = Vector()
    for e in v.link_edges:
        if e not in loop_edges and e.link_faces:
            d += (v.co - e.other_vert(v).co).normalized()
    return d.normalized() if d.length > 1e-9 else None


def _loop_dir(loop, loop_edges, toward):
    """Direction a bridge leaves this loop: average of its surface directions, else its plane normal facing `toward`."""
    d = Vector()
    for v in loop:
        o = _out_dir(v, loop_edges)
        if o is not None:
            d += o
    if d.length > 1e-9:
        return d.normalized()
    c = sum((v.co for v in loop), Vector()) / len(loop)
    n = Vector()
    for i in range(len(loop)):
        n += (loop[i].co - c).cross(loop[(i + 1) % len(loop)].co - c)
    if n.length < 1e-12:
        return (toward - c).normalized() if (toward - c).length > 1e-12 else Vector((0, 0, 1))
    n.normalize()
    return n if n.dot(toward - c) >= 0 else -n


def _align(a, b, closed, twist, a_edges=None, b_edges=None):
    n = len(a)
    ca = sum((v.co for v in a), Vector()) / n
    cb = sum((v.co for v in b), Vector()) / n
    if closed:
        # compare the rings after turning B's travel direction onto A's: a bent bridge does not twist
        rot = None
        if a_edges is not None:
            da = _loop_dir(a, a_edges, cb)              # leaving A
            db = -_loop_dir(b, b_edges, ca)             # arriving at B
            rot = db.rotation_difference(da).to_matrix()
        pa = [v.co - ca for v in a]
        best = None
        for rev in (False, True):
            bb = list(reversed(b)) if rev else b
            pb = [(rot @ (v.co - cb)) if rot is not None else (v.co - cb) for v in bb]
            for off in range(n):
                cost = sum((pa[i] - pb[(i + off) % n]).length_squared for i in range(n))
                if best is None or cost < best[0]:
                    best = (cost, rev, off)
        _c, rev, off = best
        bb = list(reversed(b)) if rev else b
        off += twist
        return [bb[(i + off) % n] for i in range(n)]
    straight = sum((a[i].co - b[i].co).length_squared for i in range(n))
    flipped = sum((a[i].co - b[n - 1 - i].co).length_squared for i in range(n))
    return list(b) if straight <= flipped else list(reversed(b))


def smooth_bridge(bm, la, lb, closed, cuts, smooth, twist):
    """Bridge two loops with the same count, rows placed on Hermite curves that leave each loop in the direction
    of its own surface (smooth = 0 straight, 1 natural, 2 bulgy)."""
    a_edges, b_edges = la[2], lb[2]
    a, b = la[0], _align(la[0], lb[0], closed, twist, a_edges, b_edges)
    n = len(a)
    rows = [a]
    for k in range(1, cuts + 1):
        t = k / (cuts + 1)
        h00, h10, h01, h11 = 2 * t ** 3 - 3 * t ** 2 + 1, t ** 3 - 2 * t ** 2 + t, -2 * t ** 3 + 3 * t ** 2, t ** 3 - t ** 2
        row = []
        for i in range(n):
            pa, pb = a[i].co, b[i].co
            span = pb - pa
            if smooth <= 0 or span.length < 1e-9:
                co = pa.lerp(pb, t)
            else:
                ta = _out_dir(a[i], a_edges) or span.normalized()
                ob = _out_dir(b[i], b_edges)
                tb = -ob if ob is not None else span.normalized()
                m = smooth * span.length
                co = h00 * pa + h10 * m * ta + h01 * pb + h11 * m * tb
            row.append(bm.verts.new(co))
        rows.append(row)
    rows.append(b)
    faces = []
    segs = n if closed else n - 1
    for r0, r1 in zip(rows, rows[1:]):
        for i in range(segs):
            j = (i + 1) % n
            quad = (r0[i], r0[j], r1[j], r1[i])
            if len(set(quad)) < 3:
                continue
            try:
                faces.append(bm.faces.new(quad if len(set(quad)) == 4 else tuple(dict.fromkeys(quad))))
            except ValueError:
                pass
    # wind the new faces against the existing faces on loop A, so normals match the mesh
    e = bm.edges.get((a[0], a[1])) if n > 1 else None
    old = [f for f in (e.link_faces if e else []) if f not in set(faces)]
    if old:
        lp = next(l for l in old[0].loops if l.vert is a[0])
        if lp.link_loop_next.vert is a[1]:
            for f in faces:
                f.normal_flip()
    elif faces:
        bmesh.ops.recalc_face_normals(bm, faces=faces)
    return faces


BRIDGE_MADE = [0]        # faces the last Bridge made (History.add_step won't keep a Bridge step that made none)


def _edge_groups(edges):
    """Number of connected groups of `edges`."""
    left = set(edges)
    n = 0
    while left:
        n += 1
        stack = [left.pop()]
        while stack:
            e = stack.pop()
            for v in e.verts:
                for x in v.link_edges:
                    if x in left:
                        left.discard(x)
                        stack.append(x)
    return n


def bridge_problem(bm):
    """Why a Bridge of the selection can't make anything (a message), None when it can run: with no faces
    selected it needs two (or more) separate edge loops or chains."""
    if any(f.select for f in bm.faces):
        return None
    n = _edge_groups(sel_edges(bm))
    if n < 2:
        return f"Select two border loops (found {n} group(s))"
    return None


def bridge(bm, p):
    BRIDGE_MADE[0] = 0
    faces = sel_faces(bm)
    if faces:
        fs = set(faces)
        edges = [e for e in bm.edges if sum(1 for f in e.link_faces if f in fs) == 1]
        bmesh.ops.delete(bm, geom=faces, context='FACES_ONLY')
        edges = [e for e in edges if e.is_valid]
    else:
        edges = sel_edges(bm)
    if not edges:
        return False
    smooth = getattr(p, "bridge_smooth", 0.0)
    twist = getattr(p, "bridge_twist", 0)
    chains = _chains(edges)
    if (smooth > 0 or twist) and chains and len(chains) == 2 and len(chains[0][0]) == len(chains[1][0]) \
            and chains[0][1] == chains[1][1] and len(chains[0][0]) > 1:
        new = smooth_bridge(bm, chains[0], chains[1], chains[0][1], p.bridge_cuts, smooth, twist)
        bm.normal_update()
        select_only(bm, faces=new)
        BRIDGE_MADE[0] = len(new)
        return bool(new)
    res = bmesh.ops.bridge_loops(bm, edges=edges, use_pairs=False, use_cyclic=False, use_merge=False,
                                 merge_factor=0.5, twist_offset=twist)
    new = res['faces']
    BRIDGE_MADE[0] = len(new)
    if p.bridge_cuts > 0 and new:
        inner = [e for e in res['edges'] if len(e.link_faces) == 2 and all(f in new for f in e.link_faces)]
        if inner:
            bmesh.ops.subdivide_edges(bm, edges=inner, cuts=p.bridge_cuts, use_grid_fill=True)
    bm.normal_update()
    select_only(bm, faces=[f for f in bm.faces if f.is_valid and f in set(new)] if new else ())
    return True


def spin(bm, p):
    """Lathe the selection (profile edges, vertices or faces) around an axis through `spin_center`."""
    verts = sel_verts(bm)
    if not verts:
        return False
    vs = set(verts)
    edges = [e for e in bm.edges if e.select or all(v in vs for v in e.verts)]
    faces = sel_faces(bm)
    axis = Vector({'X': (1, 0, 0), 'Y': (0, 1, 0), 'Z': (0, 0, 1)}[p.spin_axis])
    cent = Vector(p.spin_center)
    full = abs(abs(p.spin_angle) - 2 * pi) < 1e-4
    before = set(bm.faces)
    res = bmesh.ops.spin(bm, geom=list(verts) + edges + faces, cent=cent, axis=axis, dvec=Vector(),
                         angle=p.spin_angle, steps=max(1, p.spin_steps), use_merge=full and p.spin_merge,
                         use_normal_flip=False, use_duplicate=False)
    new = [f for f in bm.faces if f not in before]
    # points on the axis would leave a fan of collapsed faces: weld them
    ax = [v for v in bm.verts if ((v.co - cent) - axis * (v.co - cent).dot(axis)).length < 1e-6]
    if ax:
        bmesh.ops.remove_doubles(bm, verts=ax, dist=1e-6)
    new = [f for f in new if f.is_valid]
    bmesh.ops.dissolve_degenerate(bm, dist=1e-7, edges=list(dict.fromkeys(e for f in new for e in f.edges)))
    new = [f for f in bm.faces if f not in before and f.is_valid]
    if new:
        bmesh.ops.recalc_face_normals(bm, faces=new)
    bm.normal_update()
    select_only(bm, faces=new)
    return bool(new)


def _coons_fill(bm, loop, span, offset):
    """Fill a closed loop with a grid of quads (Coons patch)."""
    n = len(loop)
    if n < 4 or n % 2:
        return []
    half = n // 2
    a = span if 0 < span < half else max(1, half // 2)
    b = half - a
    if b < 1:
        return []
    L = loop[offset % n:] + loop[:offset % n]
    co = [v.co.copy() for v in L]

    def bottom(i): return L[i]
    def top(i): return L[2 * a + b - i]
    def left(j): return L[(n - j) % n]
    def right(j): return L[a + j]

    P00, Pa0, P0b, Pab = co[0], co[a], co[(n - b) % n], co[a + b]
    grid = {}
    for i in range(a + 1):
        for j in range(b + 1):
            if j == 0:
                grid[i, j] = bottom(i)
            elif j == b:
                grid[i, j] = top(i)
            elif i == 0:
                grid[i, j] = left(j)
            elif i == a:
                grid[i, j] = right(j)
            else:
                u, v = i / a, j / b
                pt = ((1 - v) * bottom(i).co + v * top(i).co + (1 - u) * left(j).co + u * right(j).co
                      - ((1 - u) * (1 - v) * P00 + u * (1 - v) * Pa0 + (1 - u) * v * P0b + u * v * Pab))
                grid[i, j] = bm.verts.new(pt)
    new = []
    for i in range(a):
        for j in range(b):
            q = [grid[i, j], grid[i + 1, j], grid[i + 1, j + 1], grid[i, j + 1]]
            try:
                new.append(bm.faces.new(q))
            except ValueError:
                pass
    # orient like the neighbouring faces
    for f in new:
        for lp in f.loops:
            e = lp.edge
            others = [x for x in e.link_faces if x not in new]
            if others:
                ol = next(l for l in others[0].loops if l.edge == e)
                if ol.vert == lp.vert:
                    bmesh.ops.reverse_faces(bm, faces=new)
                break
        else:
            continue
        break
    bm.normal_update()
    return new


def grid_fill(bm, p):
    edges = sel_edges(bm)
    if not edges:
        return False
    loops = [l for l in _region_loops(bm)]
    if len(loops) == 1 and loops[0][1]:
        new = _coons_fill(bm, loops[0][0], p.grid_span, p.grid_offset)
    else:
        res = bmesh.ops.grid_fill(bm, edges=edges, mat_nr=0, use_smooth=False, use_interp_simple=False)
        new = res['faces']
    select_only(bm, faces=new)
    return bool(new)


def fill(bm, p):
    geom = sel_verts(bm) + sel_edges(bm)
    if not geom:
        return False
    res = bmesh.ops.contextual_create(bm, geom=geom, mat_nr=0, use_smooth=False)
    select_only(bm, faces=res['faces'], edges=res['edges'])
    return True


def dissolve(bm, p):
    verts, edges = sel_verts(bm), sel_edges(bm)
    if not verts:
        return False
    bmesh.ops.dissolve_limit(bm, angle_limit=p.dissolve_angle, use_dissolve_boundaries=False,
                             verts=verts, edges=edges, delimit=set())
    return True


def quads(bm, p):
    faces = sel_faces(bm)
    if not faces:
        return False
    bmesh.ops.join_triangles(bm, faces=faces, cmp_seam=False, cmp_sharp=False, cmp_uvs=False, cmp_vcols=False,
                             cmp_materials=False, angle_face_threshold=radians(40),
                             angle_shape_threshold=radians(40))
    return True


LAYERS = {'CREASE': 'crease_edge', 'BEVEL_WEIGHT': 'bevel_weight_edge'}


SOFT = "mako_crease_soft"            # crease.SOFT_ATTR


def ensure_layers(bm, p):
    """Create the layers BEFORE reading the selection (creating a layer invalidates references)."""
    made = False
    if p is not None and getattr(p, "op", "") == 'MARK' and p.mark_kind in LAYERS:
        if bm.edges.layers.float.get(LAYERS[p.mark_kind]) is None:
            bm.edges.layers.float.new(LAYERS[p.mark_kind])
            made = True
        if p.mark_kind == 'CREASE' and p.mark_soft > 0 and not p.mark_clear and bm.edges.layers.float.get(SOFT) is None:
            bm.edges.layers.float.new(SOFT)
            made = True
    return made


def mark(bm, p):
    edges = sel_edges(bm)
    if not edges:
        return False
    k = p.mark_kind
    if k == 'SHARP':
        for e in edges:
            e.smooth = p.mark_clear
    elif k == 'SEAM':
        for e in edges:
            e.seam = not p.mark_clear
    else:
        lay = bm.edges.layers.float.get(LAYERS[k])
        for e in edges:
            e[lay] = 0.0 if p.mark_clear else p.mark_value
        soft = bm.edges.layers.float.get(SOFT) if k == 'CREASE' else None
        if soft is not None:
            for e in edges:
                e[soft] = 0.0 if p.mark_clear else p.mark_soft
    return True


def symmetrize(bm, p):
    d = ('' if p.sym_positive else '-') + p.sym_axis
    bmesh.ops.symmetrize(bm, input=list(bm.verts) + list(bm.edges) + list(bm.faces), direction=d, dist=1e-4,
                         use_shapekey=False)
    bm.normal_update()
    return True


def cleanup(bm, p):
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=p.clean_dist)
    bad = [f for f in bm.faces if f.calc_area() < 1e-10]
    if bad:
        bmesh.ops.delete(bm, geom=bad, context='FACES')
    if len(bm.faces):
        loose_e = [e for e in bm.edges if not e.link_faces]
        if loose_e:
            bmesh.ops.delete(bm, geom=loose_e, context='EDGES')
        loose_v = [v for v in bm.verts if not v.link_edges]
        if loose_v:
            bmesh.ops.delete(bm, geom=loose_v, context='VERTS')
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return True


def _components(faces):
    left = set(faces)
    comps = []
    while left:
        stack = [left.pop()]
        comp = set(stack)
        while stack:
            f = stack.pop()
            for e in f.edges:
                for g in e.link_faces:
                    if g in left:
                        left.discard(g)
                        comp.add(g)
                        stack.append(g)
        comps.append(comp)
    return comps


def _boundary_loop(comp):
    """Ordered border of a face patch, running the same way as the faces (None if not one closed loop)."""
    nxt = {}
    for f in comp:
        for l in f.loops:
            if sum(1 for g in l.edge.link_faces if g in comp) == 1:
                if l.vert in nxt:
                    return None
                nxt[l.vert] = l.link_loop_next.vert
    if len(nxt) < 3:
        return None
    start = min(nxt, key=_vkey)
    loop, v = [start], nxt[start]
    while v is not start:
        if v not in nxt or len(loop) > len(nxt):
            return None
        loop.append(v)
        v = nxt[v]
    return loop if len(loop) == len(nxt) else None


def circularize_patch(comp, twist=0.0, size=1.0, flatten=1.0, relax=12):
    loop = _boundary_loop(comp)
    if loop is None:
        return False
    pts = [v.co.copy() for v in loop]
    c = sum(pts, Vector()) / len(pts)
    n = _newell(pts, c)
    if n.length < 1e-12:
        return False
    n.normalize()
    q = [x - n * (x - c).dot(n) for x in pts]
    r = min((x - c).length for x in q) * size
    u = (q[0] - c).normalized()
    w = n.cross(u)
    N = len(loop)
    # the rotation that moves the vertices the least: the wireframe stays straight
    sx = sy = 0.0
    for k, x in enumerate(q):
        d = x - c
        a = atan2(d.dot(w), d.dot(u)) - 2 * pi * k / N
        sx += cos(a)
        sy += sin(a)
    a0 = atan2(sy, sx) + twist
    for k, v in enumerate(loop):
        a = a0 + 2 * pi * k / N
        v.co = c + (u * cos(a) + w * sin(a)) * r
    border = set(loop)
    inner = {v for f in comp for v in f.verts} - border
    for v in inner:
        v.co = v.co - n * (v.co - c).dot(n) * flatten
    for _i in range(relax if inner else 0):
        new = {}
        for v in inner:
            nb = [e.other_vert(v).co for e in v.link_edges]
            new[v] = sum(nb, Vector()) / len(nb)
        for v, co in new.items():
            v.co = co - n * (co - c).dot(n) * flatten
    return True


def circularize(bm, p):
    faces = sel_faces(bm)
    if not faces:
        return False
    if p.circ_ring:
        lens = [e.calc_length() for f in faces for e in f.edges]
        t = (sum(lens) / len(lens)) * p.circ_ring_size if lens else 0.0
        bmesh.ops.inset_region(bm, faces=faces, thickness=t, depth=0.0, use_even_offset=True,
                               use_boundary=True, use_outset=False)
        faces = [f for f in faces if f.is_valid]
    done = 0
    for comp in _components(faces):
        if circularize_patch(comp, p.circ_twist, p.circ_size, p.circ_flatten):
            done += 1
    if not done:
        return False
    select_only(bm, faces=faces)
    bm.normal_update()
    return True


def hard_edges(bm, angle):
    out = []
    for e in bm.edges:
        if not e.is_manifold:
            continue
        if not e.smooth or e.calc_face_angle(0.0) > angle:
            out.append(e)
    return out


def _support_rooms(edges):
    """For each hard edge: how far (perpendicular to it) a support loop can go before it meets the next vertex, or
    the loop coming from a hard edge on the other side (then half way). Edges with no limit found are left out."""
    hard = set(edges)
    hv = {v for e in edges for v in e.verts}
    rooms = {}

    def put(e, r):
        rooms[e] = r if e not in rooms else min(rooms[e], r)
    for h in edges:
        d = h.verts[1].co - h.verts[0].co
        if d.length < 1e-12:
            continue
        d = d.normalized()
        for v in h.verts:
            for e in v.link_edges:
                if e in hard or not any(f in h.link_faces for f in e.link_faces):
                    continue
                w = e.other_vert(v)
                u = w.co - v.co
                perp = (u - d * u.dot(d)).length
                if perp < max(1e-12, 1e-3 * u.length):
                    continue      # in line with the hard edge (a straight run that isn't hard): the loop doesn't slide on it
                if w in hv:
                    perp *= 0.5
                put(h, perp)
    # a face held by hard edges on several sides (a corner patch): its loops meet near its inner centre
    for f in {f for e in edges for f in e.link_faces}:
        fh = [e for e in f.edges if e in hard]
        if not any(set(a.verts) & set(b.verts) for i, a in enumerate(fh) for b in fh[i + 1:]):
            continue                      # hard edges only on opposite sides: the term above covers it
        per = sum(e.calc_length() for e in f.edges)
        if per > 1e-12:
            r = 2.0 * f.calc_area() / per
            if r > 1e-12:
                for e in fh:
                    put(e, r)
    return rooms


def _weld_is_clean(bm, verts, dist):
    """True when welding verts (within dist) leaves no edge with more than two faces (tried on a copy)."""
    co = {}
    dup = False
    for v in verts:
        k = tuple(round(c / dist) for c in v.co)
        if k in co:
            dup = True
            break
        co[k] = v
    if not dup:
        return False                      # nothing on top of each other: nothing to weld
    bm.verts.index_update()
    idx = [v.index for v in verts]
    t = bm.copy()
    try:
        t.verts.ensure_lookup_table()
        before = sum(1 for e in t.edges if len(e.link_faces) > 2)
        bmesh.ops.remove_doubles(t, verts=[t.verts[i] for i in idx], dist=dist)
        return sum(1 for e in t.edges if len(e.link_faces) > 2) <= before
    finally:
        t.free()


def support(bm, p):
    """Holding edges on both sides of the hard edges, so a subdivision keeps the corners crisp."""
    edges = hard_edges(bm, p.support_angle) if p.support_auto else sel_edges(bm)
    if not edges:
        return False
    geom = list(dict.fromkeys(v for e in edges for v in e.verts)) + edges
    rel = getattr(p, "support_mode", 'ABSOLUTE') == 'RELATIVE'
    # relative: a fraction of the edges the loops slide along (bevel 'PERCENT'), the same look on any size
    offset, otype = (getattr(p, "support_frac", 0.1) * 100.0, 'PERCENT') if rel else (p.support_width, 'OFFSET')
    # Bevel's clamp_overlap stops the loops exactly where they meet: on a narrow face between two hard edges (a
    # chamfer from an earlier Bevel) that leaves zero-length edges and zero-area faces. Stop them short instead.
    rooms = _support_rooms(edges)
    if not rel and rooms:
        # a near-degenerate spot (two points almost on top of each other after earlier steps) leaves room for a
        # loop a thousandth of the width asked: it can't hold one there, so those edges get none (otherwise the
        # loops would shrink to that size on the whole part: hundreds of points almost on top of each other)
        tiny = {e for e, r in rooms.items() if r < 0.01 * offset}
        if tiny:
            edges = [e for e in edges if e not in tiny]
            if not edges:
                return False
            geom = list(dict.fromkeys(v for e in edges for v in e.verts)) + edges
            rooms = {e: r for e, r in rooms.items() if e not in tiny}
    room = min(rooms.values()) if rooms else None
    if room is not None:
        offset = min(offset, 45.0) if rel else min(offset, 0.9 * room)
    res = bmesh.ops.bevel(bm, geom=geom, offset=offset, offset_type=otype, profile_type='SUPERELLIPSE',
                          segments=2, profile=1.0, affect='EDGES', clamp_overlap=True, material=-1,
                          loop_slide=True, mark_seam=False, mark_sharp=False, harden_normals=False,
                          face_strength_mode='NONE', miter_outer='SHARP', miter_inner='SHARP', spread=0.1,
                          vmesh_method='ADJ')
    if not res['faces']:
        return False
    # where a loop could not move at all (a corner squeezed by its neighbours) Bevel leaves points on top of each
    # other and flat faces between them: weld those (the loops elsewhere are untouched)
    dist = max(min(offset if otype == 'OFFSET' else 1e-3, 1e-3) * 1e-3, 1e-7)
    bm.verts.index_update()
    vs = sorted({v for f in res['faces'] if f.is_valid for v in f.verts}, key=lambda v: v.index)   # not set order
    if vs and _weld_is_clean(bm, vs, dist):
        bmesh.ops.remove_doubles(bm, verts=vs, dist=dist)
    faces = [f for f in res['faces'] if f.is_valid]
    if not faces:
        return False
    select_only(bm, faces=faces)
    return True


def bend(bm, p):
    """Fold the selected faces around the axis bend_a -> bend_b (part space) by bend_angle."""
    from mathutils import Matrix
    faces = sel_faces(bm)
    a, b = Vector(p.bend_a), Vector(p.bend_b)
    axis = b - a
    if not faces or axis.length < 1e-9:
        return False
    axis.normalize()

    def on_axis(v):
        d = v.co - a
        return (d - axis * d.dot(axis)).length < 1e-5

    verts = [v for v in {v for f in faces for v in f.verts} if not on_axis(v)]
    if not verts:
        return False
    m = Matrix.Translation(a) @ Matrix.Rotation(p.bend_angle, 4, axis) @ Matrix.Translation(-a)
    for v in verts:
        v.co = m @ v.co
    bm.normal_update()
    select_only(bm, faces=faces)
    return True


def _cc_once(bm, amount, keep):
    """One Catmull-Clark level on the whole mesh: every face becomes quads, and the surface is smoothed.
    Open borders (and, with keep, edges marked sharp or fully creased) stay as creases.
    Vertices are tracked through the topology changes by an id layer (bmesh wrappers aren't stable keys)."""
    cr = bm.edges.layers.float.get("crease_edge")
    idl = bm.verts.layers.int.get("_mp_cc") or bm.verts.layers.int.new("_mp_cc")

    def hard(e):
        if len(e.link_faces) != 2:
            return True
        return keep and (not e.smooth or (cr is not None and e[cr] >= 0.99))

    faces, edges, verts = list(bm.faces), list(bm.edges), list(bm.verts)
    if not faces:
        return False
    for i, v in enumerate(verts):
        v[idl] = i + 1
    key = lambda vs: frozenset(v[idl] for v in vs)
    fpt = {}
    fp_by_face = []
    for f in faces:
        c = f.calc_center_median()
        fpt[key(f.verts)] = c
        fp_by_face.append(c)
    fidx = {f.index: i for i, f in enumerate(faces)} if False else None
    face_pt = {}
    for f, c in zip(faces, fp_by_face):
        face_pt[key(f.verts)] = c
    hard_e = [hard(e) for e in edges]
    ept = {}
    for e, hd in zip(edges, hard_e):
        a, b = e.verts
        mid = (a.co + b.co) / 2
        if hd:
            ept[key((a, b))] = mid
        else:
            f1, f2 = e.link_faces
            cc = (a.co + b.co + face_pt[key(f1.verts)] + face_pt[key(f2.verts)]) / 4
            ept[key((a, b))] = mid + (cc - mid) * amount
    hard_set = {key(e.verts) for e, hd in zip(edges, hard_e) if hd}
    vpt = {}
    for v in verts:
        if not v.link_faces:
            continue
        hs = [e for e in v.link_edges if key(e.verts) in hard_set]
        if len(hs) >= 3 or (len(v.link_faces) == 1 and len(hs) == 2):
            continue                                  # a corner (also of an open border): stays where it is
        if len(hs) == 2:
            cc = (6 * v.co + hs[0].other_vert(v).co + hs[1].other_vert(v).co) / 8
        else:
            n = len(v.link_edges)
            if n < 3:
                continue
            F = sum((face_pt[key(f.verts)] for f in v.link_faces), Vector()) / len(v.link_faces)
            R = sum(((e.verts[0].co + e.verts[1].co) / 2 for e in v.link_edges), Vector()) / n
            cc = (F + 2 * R + (n - 3) * v.co) / n
        vpt[v[idl]] = v.co + (cc - v.co) * amount
    # topology: split every edge, poke every face, then dissolve the spokes to the old corners -> quads
    res = bmesh.ops.bisect_edges(bm, edges=edges, cuts=1)
    for nv in (x for x in res["geom_split"] if isinstance(x, bmesh.types.BMVert)):
        nv[idl] = 0
        ends = [e.other_vert(nv) for e in nv.link_edges]
        ends = [w for w in ends if w[idl] > 0]
        if len(ends) == 2:
            p = ept.get(key(ends))
            if p is not None:
                nv.co = p
    pk = bmesh.ops.poke(bm, faces=list(bm.faces), center_mode='MEAN')
    spokes = []
    for c in pk["verts"]:
        c[idl] = 0
    for c in pk["verts"]:
        corners = [e.other_vert(c) for e in c.link_edges if e.other_vert(c)[idl] > 0]
        p = face_pt.get(key(corners))
        if p is not None:
            c.co = p
        spokes += [e for e in c.link_edges if e.other_vert(c)[idl] > 0]
    bmesh.ops.dissolve_edges(bm, edges=spokes, use_verts=False, use_face_split=False)
    for v in bm.verts:
        p = vpt.get(v[idl]) if v[idl] > 0 else None
        if p is not None:
            v.co = p
    bm.verts.layers.int.remove(idl)
    return True


def smooth_subdivide(bm, p):
    """Smooth Subdivide: Catmull-Clark levels kept in the History (the density stays editable per part)."""
    if not bm.faces:
        return False
    amount = getattr(p, "smooth_amount", 1.0)
    for _i in range(max(1, min(5, getattr(p, "smooth_levels", 1)))):
        if len(bm.faces) > 400000:
            break                       # safety: a level more would be millions of faces
        _cc_once(bm, amount, getattr(p, "smooth_keep", True))
    if getattr(p, "smooth_shade", True):
        for f in bm.faces:
            f.smooth = True
    bm.normal_update()
    for el in (bm.verts, bm.edges, bm.faces):
        for x in el:
            x.select = False
    return True


OPS = {
    'EXTRUDE': extrude, 'INSET': inset, 'BEVEL': bevel, 'PANEL_LINE': panel_line, 'CIRCLE': circle,
    'HOLE': hole, 'FLATTEN': flatten, 'STRAIGHTEN': straighten, 'RELAX': relax, 'SUBDIVIDE': subdivide,
    'MERGE': merge, 'BRIDGE': bridge, 'GRID_FILL': grid_fill, 'FILL': fill, 'DISSOLVE': dissolve,
    'QUADS': quads, 'MARK': mark, 'SYMMETRIZE': symmetrize, 'CLEANUP': cleanup, 'SUPPORT': support,
    'CIRCULARIZE': circularize, 'SPIN': spin, 'BEND': bend, 'SMOOTH_SUB': smooth_subdivide,
}
NEEDS = {  # what has to be selected
    'EXTRUDE': 'ANY', 'INSET': 'FACE', 'BEVEL': 'EDGE', 'PANEL_LINE': 'EDGE', 'CIRCLE': 'LOOP', 'HOLE': 'FACE',
    'FLATTEN': 'VERT', 'STRAIGHTEN': 'EDGE', 'RELAX': 'VERT', 'SUBDIVIDE': 'EDGE', 'MERGE': 'VERT',
    'BRIDGE': 'EDGE', 'GRID_FILL': 'EDGE', 'FILL': 'VERT', 'DISSOLVE': 'VERT', 'QUADS': 'FACE', 'MARK': 'EDGE',
    'SYMMETRIZE': None, 'CLEANUP': None, 'SUPPORT': 'EDGE', 'CIRCULARIZE': 'FACE', 'SPIN': 'VERT',
    'BEND': 'FACE', 'SMOOTH_SUB': None,
}


def apply(op, bm, p):
    fn = OPS.get(op)
    if fn is None:
        return False
    return fn(bm, p)
