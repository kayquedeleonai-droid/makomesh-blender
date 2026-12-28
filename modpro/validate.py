# Mako Mesh — Mesh validator (rig-ready check) and topological mirror
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mesh validator (rig-ready check) and topological mirror.

Check Mesh counts what breaks rigging, subdivision and export: n-gons, triangles, poles with more than 5 edges,
non-manifold edges, open borders, lamina (duplicate) faces, zero-area faces, flipped normals, loose geometry,
unapplied scale and X symmetry (topological: does each vertex have a mirror partner through the mesh's edges, and do
the positions match). Every issue has a Select button.

Mirror (keep vertex IDs) copies one half onto the other through the topology, so vertex order / count never change
(blend shapes, skin weights and UVs keep working), like Maya's Symmetrize with topology.
"""

import json
import time
from collections import deque

import bmesh
import bpy
from .editcheck import guard_poll
from bpy.props import EnumProperty
from mathutils import Vector

ISSUES = [
    ('NGONS', "N-gons", "Faces with more than 4 sides"),
    ('TRIS', "Triangles", "3-sided faces"),
    ('POLES', "Poles > 5", "Vertices where more than 5 edges meet"),
    ('NON_MANIFOLD', "Non-manifold", "Edges shared by more than 2 faces, and bow-tie vertices"),
    ('BORDERS', "Open borders", "Edges with a single face (holes)"),
    ('LAMINA', "Lamina faces", "Faces that use exactly the same vertices as another face"),
    ('ZERO_AREA', "Zero area", "Faces with no area and zero-length edges"),
    ('FLIPPED', "Flipped normals", "Faces facing the opposite way from their neighbors (or inward)"),
    ('LOOSE', "Loose geometry", "Vertices without edges and edges without faces"),
    ('SCALE', "Unapplied scale", "The object's scale isn't 1 (or is negative): apply it before rigging"),
    ('SYMMETRY', "Not symmetric (X)", "Vertices without a mirror partner across X (topology or position)"),
    ('DOUBLES', "Doubled vertices", "Vertices at the same spot as another one (Merge by Distance would weld them)"),
    ('SELF_X', "Self-intersections", "Faces that cut through other faces of the same mesh"),
]
# pole statistics: shown as information, not as issues (a cube has eight 3-poles and is fine)
POLE_INFO = [('POLES3', "3-poles"), ('POLES5', "5-poles"), ('POLES6', "6+ poles")]
ISSUE_NAMES = {k: n for k, n, _d in ISSUES}
# what the Select button selects for each issue
ELEM = {'NGONS': 'FACE', 'TRIS': 'FACE', 'POLES': 'VERT', 'NON_MANIFOLD': 'EDGE', 'BORDERS': 'EDGE',
        'LAMINA': 'FACE', 'ZERO_AREA': 'FACE', 'FLIPPED': 'FACE', 'LOOSE': 'VERT', 'SCALE': None, 'SYMMETRY': 'VERT',
        'DOUBLES': 'VERT', 'SELF_X': 'FACE'}
DOUBLE_DIST = 1e-4
TIME_BOX = 2.0          # seconds for the self-intersection search before it gives a partial ("at least") count


# ---------------------------------------------------------------------------
# Mesh health helpers (shared by Check Mesh, Clean + Bevel and the boolean guards)
# ---------------------------------------------------------------------------

def doubled_verts(bm, dist=DOUBLE_DIST):
    """Vertices that Merge by Distance would weld onto another one (the ones that would disappear)."""
    if len(bm.verts) < 2:
        return []
    from mathutils.kdtree import KDTree
    bm.verts.ensure_lookup_table()
    kd = KDTree(len(bm.verts))
    for i, v in enumerate(bm.verts):
        kd.insert(v.co, i)
    kd.balance()
    out = []
    for i, v in enumerate(bm.verts):
        for _co, j, _d in kd.find_range(v.co, dist):
            if j < i:
                out.append(v)
                break
    return out


def self_intersections(bm, time_box=TIME_BOX):
    """(faces of bm that intersect a non-neighbouring face, complete?). Uses a BVH overlap test on a triangulated
    copy; pairs that share a vertex are neighbours, not intersections. Stops after time_box seconds."""
    from mathutils.bvhtree import BVHTree
    if not len(bm.faces):
        return [], True
    t0 = time.perf_counter()
    bm.faces.ensure_lookup_table()
    verts = [v.co.copy() for v in bm.verts]
    bm.verts.index_update()
    tris, owner = [], []
    for lt in bm.calc_loop_triangles():
        tris.append((lt[0].vert.index, lt[1].vert.index, lt[2].vert.index))
        owner.append(lt[0].face.index)
    try:
        tree = BVHTree.FromPolygons(verts, tris, all_triangles=True, epsilon=0.0)
        pairs = tree.overlap(tree)
    except Exception:
        return [], False
    hit = set()
    complete = True
    for n, (a, b) in enumerate(pairs):
        if a >= b:
            continue
        fa, fb = owner[a], owner[b]
        if fa == fb or (fa in hit and fb in hit):
            continue
        ta, tb = tris[a], tris[b]
        if ta[0] in tb or ta[1] in tb or ta[2] in tb:
            continue
        hit.add(fa)
        hit.add(fb)
        if not n & 1023 and time.perf_counter() - t0 > time_box:
            complete = False
            break
    return [bm.faces[i] for i in sorted(hit)], complete


def pole_stats(bm):
    """{'POLES3', 'POLES5', 'POLES6'}: interior vertices with 3, 5 and 6+ edges."""
    c = {'POLES3': 0, 'POLES5': 0, 'POLES6': 0}
    for v in bm.verts:
        if not v.link_faces or v.is_boundary:
            continue
        n = len(v.link_edges)
        if n == 3:
            c['POLES3'] += 1
        elif n == 5:
            c['POLES5'] += 1
        elif n > 5:
            c['POLES6'] += 1
    return c


def health(bm, time_box=TIME_BOX):
    """Solid-mesh health: {'non_manifold', 'boundary', 'wire', 'self_x', 'complete'}."""
    nm = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    nm += sum(1 for v in bm.verts if v.link_faces and not v.is_manifold and not v.is_boundary
              and all(len(e.link_faces) <= 2 for e in v.link_edges))
    sx, complete = self_intersections(bm, time_box)
    return {'non_manifold': nm, 'boundary': sum(1 for e in bm.edges if len(e.link_faces) == 1),
            'wire': sum(1 for e in bm.edges if not e.link_faces), 'self_x': len(sx), 'complete': complete}


def is_healthy(h, allow_boundary=True):
    return not h['non_manifold'] and not h['self_x'] and (allow_boundary or not h['boundary'])


def repair(bm, dist=1e-4, max_hole=12):
    """Light repair after booleans: merge by distance, dissolve degenerate, delete loose, fill small holes (only
    when the mesh is mostly closed), drop faces that are exact duplicates, recalc normals. Returns bm."""
    if not len(bm.verts):
        return bm
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=dist)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=dist)
    zero = [f for f in bm.faces if f.calc_area() < 1e-12]
    if zero:
        bmesh.ops.delete(bm, geom=zero, context='FACES')
    seen = {}
    dup = []
    for f in bm.faces:
        k = frozenset(f.verts)
        if k in seen:
            dup.append(f)
        else:
            seen[k] = f
    if dup:
        bmesh.ops.delete(bm, geom=dup, context='FACES_ONLY')
    loose_e = [e for e in bm.edges if not e.link_faces]
    if loose_e and len(bm.faces):
        bmesh.ops.delete(bm, geom=loose_e, context='EDGES')
    loose_v = [v for v in bm.verts if not v.link_edges]
    if loose_v:
        bmesh.ops.delete(bm, geom=loose_v, context='VERTS')
    border = [e for e in bm.edges if len(e.link_faces) == 1]
    if border and len(border) < 0.05 * max(len(bm.edges), 1):
        bmesh.ops.holes_fill(bm, edges=border, sides=max_hole)
    if len(bm.faces):
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def evaluated_bm(obj):
    """bmesh of obj with its modifiers applied (object space)."""
    dg = bpy.context.evaluated_depsgraph_get()
    oe = obj.evaluated_get(dg)
    me = oe.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(me)
    oe.to_mesh_clear()
    return bm


# ---------------------------------------------------------------------------
# Topological mirror map
# ---------------------------------------------------------------------------

def _mir(co, axis):
    c = Vector(co)
    c[axis] = -c[axis]
    return c


def _side(face, axis):
    return face.calc_center_median()[axis]


_CTOL = [1e-3, 0]        # (how far a center vertex may be from the plane, axis) for the current mirror_map


def _pair_faces(fa, fb, la, lb, vmap, fmap, queue, side_a):
    """Walk fa forward from la and fb backward from lb (a mirror reverses the winding), pairing vertices and edges."""
    n = len(fa.verts)
    if len(fb.verts) != n:
        return False
    a, b = la, lb
    for _k in range(n):
        va, vb = a.vert, b.vert
        if vmap.get(va, vb) is not vb or vmap.get(vb, va) is not va:
            return False
        if va is vb and abs(va.co[_CTOL[1]]) > _CTOL[0]:
            return False                       # a vertex that is its own mirror must sit on the plane
        vmap[va] = vb
        vmap[vb] = va
        if va is not vb:
            side_a.setdefault(va, True)
            side_a.setdefault(vb, False)
        ea, eb = a.edge, b.link_loop_prev.edge
        # neighbours across the paired edges
        na = [f for f in ea.link_faces if f is not fa]
        nb = [f for f in eb.link_faces if f is not fb]
        if len(na) == 1 and len(nb) == 1:
            queue.append((na[0], nb[0], ea, eb))
        elif len(na) != len(nb):
            return False
        a, b = a.link_loop_next, b.link_loop_prev
    fmap[fa] = fb
    fmap[fb] = fa
    return True


def _start_loops(fa, fb, ea, eb, vmap):
    """Loops to start the paired walk: la on ea in fa, lb in fb at vmap[la.vert] whose previous edge is eb."""
    la = next((l for l in fa.loops if l.edge is ea), None)
    if la is None:
        return None
    want = vmap.get(la.vert)
    if want is None:
        # first pairing of this edge: the two ends of a self-mirrored edge are their own partners
        return None
    lb = next((l for l in fb.loops if l.vert is want and l.link_loop_prev.edge is eb), None)
    if lb is None:
        return None
    return la, lb


def _flood(queue, vmap, fmap, side_a):
    ok = True
    tried = set()          # face pairs already attempted: a failed pair can re-queue its neighbours, which re-queue
    while queue:           # it, so without this the queue grows without end on non-symmetric / non-manifold meshes
        na, nb, ea, eb = queue.popleft()
        key = (na, nb, ea, eb)
        if key in tried:
            continue
        tried.add(key)
        if na in fmap:
            if fmap[na] is not nb:
                ok = False
            continue
        if nb in fmap:
            ok = False
            continue
        stl = _start_loops(na, nb, ea, eb, vmap)
        if stl is None or not _pair_faces(na, nb, stl[0], stl[1], vmap, fmap, queue, side_a):
            ok = False
    return ok


def mirror_map(bm, axis=0, seed_edge=None, tol=None):
    """Map each vertex to its mirror partner through the topology (dict vert -> vert, and which side each is on).
    Returns (vmap, side_a, ok). side_a[v] is True for vertices on the seed's + side."""
    if tol is None:
        lo = [min(v.co[i] for v in bm.verts) for i in range(3)] if bm.verts else [0, 0, 0]
        hi = [max(v.co[i] for v in bm.verts) for i in range(3)] if bm.verts else [1, 1, 1]
        tol = max(max(h - l for h, l in zip(hi, lo)), 1e-6) * 1e-3
    vmap, fmap, side_a = {}, {}, {}
    _CTOL[0], _CTOL[1] = tol * 50, axis        # center vertices: within 5% of the part's size of the plane
    ok = True
    seeds = []
    if seed_edge is not None:
        seeds.append(seed_edge)
    seeds += [e for e in bm.edges if len(e.link_faces) == 2 and abs(e.verts[0].co[axis]) <= tol
              and abs(e.verts[1].co[axis]) <= tol]
    for e0 in seeds:
        if not e0.is_valid or len(e0.link_faces) != 2:
            continue
        f1, f2 = e0.link_faces
        if f1 in fmap or f2 in fmap:
            continue
        fa, fb = (f1, f2) if _side(f1, axis) >= _side(f2, axis) else (f2, f1)
        for v in e0.verts:
            if vmap.get(v, v) is not v:
                ok = False
            vmap[v] = v
        st = _start_loops(fa, fb, e0, e0, vmap)
        if st is None:
            ok = False
            continue
        queue = deque()
        if not _pair_faces(fa, fb, st[0], st[1], vmap, fmap, queue, side_a):
            ok = False
            continue
        if not _flood(queue, vmap, fmap, side_a):
            ok = False
    # parts without a center edge: a face that straddles the plane maps onto itself (reversed)
    for f in list(bm.faces):
        if f in fmap or abs(_side(f, axis)) > tol:
            continue
        la = f.loops[0]
        best, bd = None, None
        for lb in f.loops:
            a, b, err = la, lb, 0.0
            for _k in range(len(f.verts)):
                err += (_mir(a.vert.co, axis) - b.vert.co).length
                a, b = a.link_loop_next, b.link_loop_prev
            if bd is None or err < bd:
                best, bd = lb, err
        if best is None:
            continue
        queue = deque()
        if not _pair_faces(f, f, la, best, vmap, fmap, queue, side_a):
            ok = False
            continue
        if not _flood(queue, vmap, fmap, side_a):
            ok = False
    # loose parts off the plane (Suzanne's eyes, teeth, buttons): each one is the mirror twin of another loose part
    if len(fmap) < len(bm.faces):
        _pair_islands(bm, axis, vmap, fmap, side_a, tol)
    if len(fmap) < len(bm.faces):
        ok = False
    return vmap, side_a, ok


def _face_islands(faces):
    """Connected pieces (through edges) of a set of faces."""
    left = set(faces)
    out = []
    while left:
        f0 = left.pop()
        isl, stack = [f0], [f0]
        while stack:
            f = stack.pop()
            for e in f.edges:
                for g in e.link_faces:
                    if g in left:
                        left.discard(g)
                        isl.append(g)
                        stack.append(g)
        out.append(isl)
    return out


def _isl_center(faces):
    vs = {v for f in faces for v in f.verts}
    return sum((v.co for v in vs), Vector()) / max(len(vs), 1), vs


def _match_island(A, B, axis, tol):
    """Pair island A (+ side) with island B through the topology: (vmap, fmap, side_a) or None. Seeds are tried on
    faces of B near the mirror of a face of A (positions only rank the seeds, so a twin that was moved or edited
    still pairs); among the pairings that cover both islands, the one that fits the mirrored shape best wins."""
    ca, vsa = _isl_center(A)
    cb, _vsb = _isl_center(B)
    shift = cb - _mir(ca, axis)            # the twin may sit a little off its mirrored place
    bset = set(B)
    fa = max(A, key=lambda f: ((f.calc_center_median() - ca).length, len(f.verts)))
    n = len(fa.verts)
    target = _mir(fa.calc_center_median(), axis) + shift
    cands = sorted((f for f in B if len(f.verts) == n), key=lambda f: (f.calc_center_median() - target).length)[:6]
    la = fa.loops[0]
    trials = []
    for fb in cands:
        for lb in fb.loops:
            err, a, b = 0.0, la, lb
            for _k in range(n):
                err += (_mir(a.vert.co, axis) + shift - b.vert.co).length
                a, b = a.link_loop_next, b.link_loop_prev
            trials.append((err, fb, lb))
    trials.sort(key=lambda t: t[0])
    best = None
    tries = 0
    for _err, fb, lb in trials:
        if tries >= 4:
            break
        vm, fm, sa = {}, {}, {}
        queue = deque()
        if not _pair_faces(fa, fb, la, lb, vm, fm, queue, sa) or not _flood(queue, vm, fm, sa):
            continue
        if len(fm) != len(A) + len(B) or any(fm.get(f) not in bset for f in A):
            continue
        tries += 1
        err = sum((_mir(v.co, axis) + shift - vm[v].co).length for v in vsa if v in vm)
        if best is None or err < best[0]:
            best = (err, vm, fm, sa)
        if err <= tol * len(vsa):
            break
    return None if best is None else best[1:]


def _pair_islands(bm, axis, vmap, fmap, side_a, tol):
    """Loose parts that no center line reaches: pair each + side part with its mirror twin (same face and vertex
    count, nearest to its mirrored place). Parts with no twin stay unmatched (the caller then says no)."""
    isl = []
    for faces in _face_islands([f for f in bm.faces if f not in fmap]):
        c, vs = _isl_center(faces)
        isl.append((faces, c, len(faces), len(vs)))
    used = set()
    plus = sorted((k for k, t in enumerate(isl) if t[1][axis] > tol), key=lambda k: -isl[k][2])
    for k in plus:
        A, ca, nf, nv = isl[k]
        want = _mir(ca, axis)
        cands = sorted((j for j, t in enumerate(isl) if j != k and j not in used and j not in plus
                        and t[2] == nf and t[3] == nv), key=lambda j: (isl[j][1] - want).length)
        for j in cands[:4]:
            got = _match_island(A, isl[j][0], axis, tol)
            if got is not None:
                vm, fm, sa = got
                vmap.update(vm)
                fmap.update(fm)
                for v, s_ in sa.items():
                    side_a.setdefault(v, s_)
                used.add(j)
                break


def symmetry_report(bm, axis=0):
    """(unmatched verts, verts whose partner isn't at the mirrored position, topology ok)."""
    vmap, _side_a, ok = mirror_map(bm, axis)
    lo = [min(v.co[i] for v in bm.verts) for i in range(3)] if bm.verts else [0, 0, 0]
    hi = [max(v.co[i] for v in bm.verts) for i in range(3)] if bm.verts else [1, 1, 1]
    tol = max(max(h - l for h, l in zip(hi, lo)), 1e-6) * 1e-3
    unmatched = [v for v in bm.verts if v not in vmap]
    off = [v for v, w in vmap.items() if (_mir(v.co, axis) - w.co).length > tol]
    return unmatched, off, ok and not unmatched


def mirror_topology(bm, axis=0, positive_to_negative=True):
    """Copy one half onto the other through the topology; vertex order and count stay the same.
    Returns the number of vertices moved, or -1 if the topology isn't symmetric."""
    vmap, side_a, ok = mirror_map(bm, axis)
    if not vmap:
        return -1
    if not ok or len(vmap) < len(bm.verts):
        return -1
    moved = 0
    done = set()
    for v, w in vmap.items():
        if v in done:
            continue
        done.add(v)
        done.add(w)
        if v is w:
            if abs(v.co[axis]) > 0:
                co = v.co.copy()
                co[axis] = 0.0
                v.co = co
                moved += 1
            continue
        if abs(v.co[axis] - w.co[axis]) > 1e-9:
            a, b = (v, w) if v.co[axis] > w.co[axis] else (w, v)        # a: the + side one
        else:
            a, b = (v, w) if side_a.get(v, True) else (w, v)
        src, dst = (a, b) if positive_to_negative else (b, a)
        new = _mir(src.co, axis)
        if (dst.co - new).length > 0:
            dst.co = new
            moved += 1
    bm.normal_update()
    return moved


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------

def _flipped_faces(bm):
    """Faces in the minority orientation of their connected piece (or the whole piece when a closed piece points
    inward)."""
    out = []
    seen = set()
    for f0 in bm.faces:
        if f0 in seen:
            continue
        flip = {f0: False}
        comp = [f0]
        seen.add(f0)
        q = deque([f0])
        closed = True
        while q:
            f = q.popleft()
            for l in f.loops:
                e = l.edge
                fs = e.link_faces
                if len(fs) == 1:
                    closed = False
                if len(fs) != 2:
                    continue
                g = fs[0] if fs[1] is f else fs[1]
                lg = next((x for x in g.loops if x.edge is e), None)
                if lg is None:
                    continue
                consistent = lg.vert is not l.vert          # neighbours walk a shared edge in opposite directions
                want = flip[f] if consistent else not flip[f]
                if g not in flip:
                    flip[g] = want
                    seen.add(g)
                    comp.append(g)
                    q.append(g)
        a = [f for f in comp if not flip[f]]
        b = [f for f in comp if flip[f]]
        minority, majority = (b, a) if len(b) <= len(a) else (a, b)
        if closed and majority:
            # signed volume of the majority orientation (minority counted reversed)
            vol = 0.0
            for f in comp:
                s = -1.0 if f in set(minority) else 1.0
                vs = [v.co for v in f.verts]
                for i in range(1, len(vs) - 1):
                    vol += s * vs[0].dot(vs[i].cross(vs[i + 1])) / 6.0
            if vol < 0:
                minority = majority
        out += minority
    return out


def analyze(obj, bm=None, evaluated=False, time_box=TIME_BOX):
    """{issue: list of elements (or True)} for the mesh of obj. evaluated=True checks the modifier result (counts
    only: the elements belong to a temporary mesh)."""
    own = bm is None
    if own and evaluated and obj.modifiers:
        if obj.mode == 'EDIT':
            obj.update_from_editmode()
        bm = evaluated_bm(obj)
        res = analyze(obj, bm, time_box=time_box)
        out = {k: len(v) for k, v in res.items()}
        bm.free()
        return out
    if own:
        if obj.mode == 'EDIT':
            bm = bmesh.from_edit_mesh(obj.data)
            own = False
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    res = {}
    res['NGONS'] = [f for f in bm.faces if len(f.verts) > 4]
    res['TRIS'] = [f for f in bm.faces if len(f.verts) == 3]
    res['POLES'] = [v for v in bm.verts if len(v.link_edges) > 5]
    nm = [e for e in bm.edges if len(e.link_faces) > 2]
    nm_v = [v for v in bm.verts if v.link_faces and not v.is_manifold and not v.is_boundary
            and all(len(e.link_faces) <= 2 for e in v.link_edges)]
    nm_set = set(nm)
    for v in nm_v:                 # bow-tie vertices: their edges go in the selection
        for e in v.link_edges:
            if e not in nm_set:
                nm_set.add(e)
                nm.append(e)
    res['NON_MANIFOLD'] = nm
    res['BORDERS'] = [e for e in bm.edges if len(e.link_faces) == 1]
    keys = {}
    for f in bm.faces:
        keys.setdefault(frozenset(v.index for v in f.verts), []).append(f)
    res['LAMINA'] = [f for fs in keys.values() if len(fs) > 1 for f in fs]
    zero_f = [f for f in bm.faces if f.calc_area() < 1e-12]
    zero_e = [e for e in bm.edges if e.calc_length() < 1e-9]
    res['ZERO_AREA'] = zero_f + [f for e in zero_e for f in e.link_faces if f not in set(zero_f)]
    res['FLIPPED'] = _flipped_faces(bm)
    loose_v = [v for v in bm.verts if not v.link_edges]
    loose_e = [e for e in bm.edges if not e.link_faces]
    res['LOOSE'] = loose_v + list({v for e in loose_e for v in e.verts})
    sc = obj.scale
    res['SCALE'] = [True] if any(abs(c - 1.0) > 1e-5 for c in sc) else []
    if len(bm.verts) and len(bm.faces):
        unmatched, off, _ok = symmetry_report(bm, 0)
        res['SYMMETRY'] = unmatched + [v for v in off if v not in set(unmatched)]
    else:
        res['SYMMETRY'] = []
    res['DOUBLES'] = doubled_verts(bm)
    res['SELF_X'] = self_intersections(bm, time_box)[0]
    out = {k: v for k, v in res.items()}
    if own:
        counts = {k: len(v) for k, v in out.items()}
        bm.free()
        return counts
    return out


def counts(obj, evaluated=False):
    if obj.mode == 'EDIT' and not (evaluated and obj.modifiers):
        return {k: len(v) for k, v in analyze(obj).items()}
    return analyze(obj, evaluated=evaluated)


def info(obj, evaluated=False):
    """Pole statistics (3-, 5- and 6+-poles) of the base mesh or the modifier result."""
    if evaluated and obj.modifiers:
        if obj.mode == 'EDIT':
            obj.update_from_editmode()
        bm = evaluated_bm(obj)
        own = True
    elif obj.mode == 'EDIT':
        bm, own = bmesh.from_edit_mesh(obj.data), False
    else:
        bm, own = bmesh.new(), True
        bm.from_mesh(obj.data)
    c = pole_stats(bm)
    if own:
        bm.free()
    return c


def select_issue(obj, issue):
    """Select the elements of one issue (Edit Mode). Returns how many."""
    if bpy.context.mode != 'EDIT_MESH':
        bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(obj.data)
    res = analyze(obj, bm)
    items = res.get(issue, [])
    for seq in (bm.verts, bm.edges, bm.faces):
        for x in seq:
            x.select = False
    kind = ELEM.get(issue)
    for x in items:
        if x is True:
            continue
        x.select_set(True)
    ts = bpy.context.tool_settings
    if kind == 'VERT':
        ts.mesh_select_mode = (True, False, False)
    elif kind == 'EDGE':
        ts.mesh_select_mode = (False, True, False)
    elif kind == 'FACE':
        ts.mesh_select_mode = (False, False, True)
    bm.select_mode = {kind} if kind else bm.select_mode
    bm.select_flush_mode()
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    return len([x for x in items if x is not True])


# ---------------------------------------------------------------------------
# Studio QC checks (used by the QC profiles: qc_profiles.py)
# ---------------------------------------------------------------------------

def _uv_layer(bm):
    return bm.loops.layers.uv.active


def _uv_area(f, uvl):
    uv = [l[uvl].uv for l in f.loops]
    a = 0.0
    for i in range(len(uv)):
        p, q = uv[i], uv[(i + 1) % len(uv)]
        a += p.x * q.y - q.x * p.y
    return a * 0.5


def uv_flipped(bm):
    """Faces whose UVs are mirrored (negative area in UV space). [] when there are no UVs."""
    uvl = _uv_layer(bm)
    if uvl is None:
        return []
    return [f for f in bm.faces if _uv_area(f, uvl) < -1e-12]


def uv_overlaps(bm, time_box=TIME_BOX):
    """Faces whose UVs overlap another face's UVs (shared borders don't count). Bucketed on a grid; stops after
    time_box seconds (partial result)."""
    from mathutils.geometry import intersect_tri_tri_2d
    uvl = _uv_layer(bm)
    if uvl is None:
        return []
    tris = []                                     # (face, (a, b, c), bbox)
    for f in bm.faces:
        uv = [l[uvl].uv.copy() for l in f.loops]
        if len(uv) < 3:
            continue
        c = sum(uv, Vector((0, 0))) / len(uv)
        uv = [c + (p - c) * 0.995 for p in uv]    # shrink a hair: touching borders are not overlaps
        for i in range(1, len(uv) - 1):
            t = (uv[0], uv[i], uv[i + 1])
            xs = [p.x for p in t]
            ys = [p.y for p in t]
            tris.append((f, t, (min(xs), min(ys), max(xs), max(ys))))
    if not tris:
        return []
    n = max(4, int(len(tris) ** 0.5))
    x0 = min(t[2][0] for t in tris)
    y0 = min(t[2][1] for t in tris)
    span = max(max(t[2][2] for t in tris) - x0, max(t[2][3] for t in tris) - y0, 1e-9)
    cell = span / n
    grid = {}
    for k, (_f, _t, bb) in enumerate(tris):
        for gx in range(int((bb[0] - x0) / cell), int((bb[2] - x0) / cell) + 1):
            for gy in range(int((bb[1] - y0) / cell), int((bb[3] - y0) / cell) + 1):
                grid.setdefault((gx, gy), []).append(k)
    t_end = time.perf_counter() + time_box
    bad = set()
    tested = set()
    for ks in grid.values():
        if time.perf_counter() > t_end:
            break
        for i in range(len(ks)):
            fa, ta, ba = tris[ks[i]]
            for j in range(i + 1, len(ks)):
                fb, tb, bb = tris[ks[j]]
                if fa is fb or (fa in bad and fb in bad):
                    continue
                if ba[0] > bb[2] or bb[0] > ba[2] or ba[1] > bb[3] or bb[1] > ba[3]:
                    continue
                key = (ks[i], ks[j])
                if key in tested:
                    continue
                tested.add(key)
                if intersect_tri_tri_2d(*ta, *tb):
                    bad.add(fa)
                    bad.add(fb)
    return [f for f in bm.faces if f in bad]


def mask_verts(obj, bm, group=""):
    """The deforming area: vertices of the vertex group (weight > 0), else the selected vertices, else None
    (= the whole mesh)."""
    if group and obj is not None:
        vg = obj.vertex_groups.get(group)
        dl = bm.verts.layers.deform.active
        if vg is not None and dl is not None:
            return {v for v in bm.verts if v[dl].get(vg.index, 0.0) > 0.0}
    sel = {v for v in bm.verts if v.select}
    return sel if 0 < len(sel) < len(bm.verts) else None      # everything selected marks nothing


def ngons_in_mask(obj, bm, group=""):
    m = mask_verts(obj, bm, group)
    return [f for f in bm.faces if len(f.verts) > 4 and (m is None or any(v in m for v in f.verts))]


def boundary_loops(bm):
    """Every hole as an ordered list of vertices (closed border loops only)."""
    seen = set()
    loops = []
    for e0 in bm.edges:
        if e0 in seen or len(e0.link_faces) != 1:
            continue
        seen.add(e0)
        chain = [e0.verts[0]]
        prev, v = e0, e0.verts[1]
        closed = False
        while True:
            if v is chain[0]:
                closed = True
                break
            chain.append(v)
            nxt = [x for x in v.link_edges if x is not prev and len(x.link_faces) == 1 and x not in seen]
            if not nxt:
                break
            prev = nxt[0]
            seen.add(prev)
            v = prev.other_vert(v)
        if closed and len(chain) >= 3:
            loops.append(chain)
    return loops


def concentric_loops(bm, ring_verts, max_rings=16):
    """How many clean concentric edge loops surround this hole (eyes, mouth): ring after ring, every face between
    two rings is a quad that spans them (2 + 2 vertices) and the next ring closes on itself."""
    ring = set(ring_verts)
    visited = set(ring)
    used = set()
    count = 0
    for _k in range(max_rings):
        faces = {f for v in ring for f in v.link_faces} - used
        if not faces:
            break
        nxt_edges = []
        ok = True
        nxt = set()
        for f in faces:
            if len(f.verts) != 4:
                ok = False
                break
            inside = [v for v in f.verts if v in ring]
            outside = [v for v in f.verts if v not in visited]
            if len(inside) != 2 or len(outside) != 2:
                ok = False
                break
            nxt.update(outside)
            nxt_edges.append(frozenset(outside))
        if not ok or not nxt:
            break
        deg = {}
        for e in set(nxt_edges):
            for v in e:
                deg[v] = deg.get(v, 0) + 1
        if len(set(nxt_edges)) != len(faces) or any(d != 2 for d in deg.values()) or len(deg) != len(nxt):
            break
        # single cycle
        adj = {}
        for e in nxt_edges:
            a, b = tuple(e)
            adj.setdefault(a, []).append(b)
            adj.setdefault(b, []).append(a)
        start = next(iter(nxt))
        stack, comp = [start], {start}
        while stack:
            x = stack.pop()
            for y in adj[x]:
                if y not in comp:
                    comp.add(y)
                    stack.append(y)
        if len(comp) != len(nxt):
            break
        count += 1
        used |= faces
        visited |= nxt
        ring = nxt
    return count


def hole_loop_report(obj, bm, group=""):
    """[(hole verts, concentric loop count)] for the marked holes: border loops touching the vertex group, else the
    selection (a partial one). [] when no hole is marked."""
    m = mask_verts(obj, bm, group)
    if not m:
        return []
    return [(h, concentric_loops(bm, h)) for h in boundary_loops(bm) if any(v in m for v in h)]


def name_ok(name, pattern):
    import re
    if not pattern:
        return True
    try:
        return re.fullmatch(pattern, name) is not None
    except re.error:
        return False


def transforms_frozen(obj, location=False, tol=1e-5):
    if any(abs(a) > tol for a in obj.rotation_euler) or any(abs(c - 1.0) > tol for c in obj.scale):
        return False
    if obj.rotation_mode == 'QUATERNION' and any(abs(a - b) > tol for a, b in zip(obj.rotation_quaternion,
                                                                               (1, 0, 0, 0))):
        return False
    if location and any(abs(c) > tol for c in obj.location):
        return False
    return True


def history_left(obj, allowed=()):
    """What is still 'live history' (Maya: construction history): modifiers not in allowed (types) and Mako History
    steps."""
    out = [m.name for m in obj.modifiers if m.type not in set(allowed)]
    h = getattr(obj, "modpro_hist", None)
    if h is not None and (len(getattr(h, "steps", ())) or getattr(h, "base_mesh", None) is not None):
        out.append("Mako History")
    return out


def tri_count(obj, evaluated=True):
    if evaluated:
        dg = bpy.context.evaluated_depsgraph_get()
        ev = obj.evaluated_get(dg)
        me = ev.to_mesh()
        try:
            return sum(len(p.vertices) - 2 for p in me.polygons)
        finally:
            ev.to_mesh_clear()
    return sum(len(p.vertices) - 2 for p in obj.data.polygons)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

def _mesh(context):
    o = context.active_object
    return o if o is not None and o.type == 'MESH' else None


class MODPRO_OT_check_mesh(bpy.types.Operator):
    """Rig-ready check: n-gons, triangles, poles, non-manifold, open borders, lamina, zero-area, flipped normals,
loose geometry, unapplied scale and X symmetry, with a Select button for each issue"""
    bl_idname = "modpro.check_mesh"
    bl_label = "Check Mesh"
    bl_options = {'REGISTER'}

    use_modifiers: bpy.props.BoolProperty(
        name="Modifier Result", default=True,
        description="Check what you see (the mesh with its modifiers: booleans, bevels…). Off = the base mesh")

    def execute(self, context):
        o = _mesh(context)
        if o is None:
            self.report({'WARNING'}, "Select a mesh")
            return {'CANCELLED'}
        t0 = time.perf_counter()
        ev = self.use_modifiers and bool(o.modifiers)
        c = counts(o, evaluated=ev)
        o["modpro_check"] = json.dumps(c)
        o["modpro_check_info"] = json.dumps(dict(info(o, evaluated=ev), evaluated=ev,
                                                 seconds=round(time.perf_counter() - t0, 3)))
        bad = [f"{ISSUE_NAMES[k]} {n}" for k, n in c.items() if n]
        src = " (modifier result)" if ev else ""
        self.report({'INFO'} if not bad else {'WARNING'},
                    f"Mesh is rig-ready{src} ✓" if not bad else f"Check Mesh{src}: " + ", ".join(bad))
        return {'FINISHED'}

    def invoke(self, context, event):
        r = self.execute(context)
        if r == {'FINISHED'}:
            return context.window_manager.invoke_popup(self, width=320)
        return r

    def draw(self, context):
        o = _mesh(context)
        lay = self.layout
        if o is None:
            return
        try:
            c = json.loads(o.get("modpro_check", "{}"))
        except ValueError:
            c = {}
        try:
            inf = json.loads(o.get("modpro_check_info", "{}"))
        except ValueError:
            inf = {}
        lay.label(text=f"Check Mesh · {o.name}", icon='CHECKMARK')
        lay.label(text="Modifier result" if inf.get("evaluated") else "Base mesh (no modifiers)",
                  icon='MODIFIER' if inf.get("evaluated") else 'MESH_DATA')
        col = lay.column(align=True)
        for k, name, desc in ISSUES:
            n = c.get(k, 0)
            row = col.row(align=True)
            row.label(text=name, icon='CHECKBOX_HLT' if not n else 'ERROR')
            row.label(text=str(n) if k != 'SCALE' else ("OK" if not n else "Apply"))
            if n and ELEM.get(k):
                op = row.operator("modpro.check_select", text="Select")
                op.issue = k
            elif n and k == 'SCALE':
                row.operator("object.transform_apply", text="Apply").scale = True
            else:
                row.label(text="")
        if inf:
            r = lay.row(align=True)
            r.label(text="  ".join(f"{n}: {inf.get(k, 0)}" for k, n in POLE_INFO), icon='INFO')
        lay.separator()
        r = lay.row(align=True)
        r.operator("modpro.mirror_topology", text="Mirror +X → −X").direction = 'POS'
        r.operator("modpro.mirror_topology", text="Mirror −X → +X").direction = 'NEG'


@guard_poll
class MODPRO_OT_check_select(bpy.types.Operator):
    """Select the elements of this issue (Edit Mode)"""
    bl_idname = "modpro.check_select"
    bl_label = "Select Issue"
    bl_options = {'REGISTER', 'UNDO'}

    issue: EnumProperty(name="Issue", items=[(k, n, d) for k, n, d in ISSUES])

    @classmethod
    def description(cls, context, props):
        return next((f"Select: {d}" for k, _n, d in ISSUES if k == props.issue), cls.__doc__)

    def execute(self, context):
        o = _mesh(context)
        if o is None:
            self.report({'WARNING'}, "Select a mesh part first")
            return {'CANCELLED'}
        if ELEM.get(self.issue) is None:
            self.report({'INFO'}, f"{ISSUE_NAMES.get(self.issue, self.issue)}: nothing to select in the mesh")
            return {'CANCELLED'}
        n = select_issue(o, self.issue)
        self.report({'INFO'}, f"{n} selected ({ISSUE_NAMES[self.issue]})")
        return {'FINISHED'}


class MODPRO_OT_mirror_topology(bpy.types.Operator):
    """Mirror one half onto the other through the topology across X, keeping every vertex ID (order and count
don't change: blend shapes, skin weights and UVs keep working). Needs a topologically symmetric mesh with a center
line on X = 0; loose parts off the center (eyes, teeth) are paired with their mirror twin"""
    bl_idname = "modpro.mirror_topology"
    bl_label = "Mirror (keep vertex IDs)"
    bl_options = {'REGISTER', 'UNDO'}

    direction: EnumProperty(name="Direction", default='POS', items=[
        ('POS', "+X to −X", "The +X half is copied onto the −X half"),
        ('NEG', "−X to +X", "The −X half is copied onto the +X half")])

    @classmethod
    def poll(cls, context):
        return _mesh(context) is not None

    def execute(self, context):
        o = _mesh(context)
        if o.mode == 'EDIT':
            bm = bmesh.from_edit_mesh(o.data)
            n = mirror_topology(bm, 0, self.direction == 'POS')
            bmesh.update_edit_mesh(o.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(o.data)
            n = mirror_topology(bm, 0, self.direction == 'POS')
            if n >= 0:
                bm.to_mesh(o.data)
                o.data.update()
            bm.free()
        if n < 0:
            self.report({'WARNING'}, "The topology isn't symmetric across X (no center line at X = 0, or a loose part has no mirror "
                                   "twin)")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Mirrored: {n} vertices moved, vertex IDs kept")
        return {'FINISHED'}


classes = (MODPRO_OT_check_mesh, MODPRO_OT_check_select, MODPRO_OT_mirror_topology)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
