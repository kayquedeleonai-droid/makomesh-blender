"""Chamfer <-> Fillet (MeshMachine-style): change a bevel strip that is already in the mesh.

Select the faces of a chamfer or fillet strip (or just one face / one edge of it: the strip is found by itself) and:
- To Fillet: a round fillet with N segments and a profile (0.5 = circular, tangent to both sides);
- To Chamfer: back to one flat face across;
- Unchamfer: remove the strip, the two sides meet again in a sharp edge (MeshMachine Unchamfer / Unfuse).

How: the strip is read as a ladder — two rails (where it meets the two sides) and rungs across it. For every rung the
sharp corner it replaced is found where the two side surfaces meet (the side normals at the rail points and the rail
direction: a 3x3 solve, so it works on curved sides too). The strip is first brought down to one face across
(dissolving its inner loops), then the rungs are cut into N segments and moved onto the profile — or both rails are
welded onto the corner. Only the strip changes: the faces around it keep their vertices (their end caps only gain or
lose the rung points), UVs are interpolated.
Every conversion is an editable History step (segments / profile stay adjustable).
"""

from math import log2, pi, cos, sin

import bmesh
import bpy
from bpy.props import BoolProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector, kdtree

from . import geomops as G
from . import hsteps


def _upd(self, context):
    from . import history
    history._step_upd(self, context)


hsteps.fields({
    "cf_sharp": BoolProperty(name="Mark Sharp", default=True, update=_upd,
                             description="Unchamfer: mark the new corner sharp. Fillet: smooth the strip, "
                                         "Chamfer: flat-shade it"),
})


class StripError(Exception):
    pass


# ---------------------------------------------------------------------------
# finding the strip
# ---------------------------------------------------------------------------

def _dihedral(e):
    if len(e.link_faces) != 2:
        return pi
    return e.calc_face_angle(pi)


def _other_face(e, f):
    for g in e.link_faces:
        if g is not f:
            return g
    return None


def _loop_closes(f0, e0, limit=4096):
    """Walk the face loop from f0 across e0 (and on through opposite edges): True if it comes back to f0."""
    f, e = f0, e0
    a0 = max(f0.calc_area(), 1e-12)
    for _i in range(limit):
        g = _other_face(e, f)
        if g is None or len(g.verts) != 4 or _dihedral(e) > 0.9:
            return False                    # a sharp corner ends a strip's loop
        if not 0.4 <= g.calc_area() / a0 <= 2.5:
            return False                    # a strip's faces are alike all the way round
        if g is f0:
            return True
        e2 = _opposite(g, e)
        if e2 is None:
            return False
        f, e = g, e2
    return False


def _seed_rungs(f):
    """For a lone quad: (rung edges pair, rail edges pair).
    1. a pair whose face loop closes (a ring around a cylinder) is the rung pair;
    2. else the pair whose neighbours look like more of the strip (quads of about the same area, or end caps that
       aren't quads) rather than the big side faces;
    3. else the shorter pair (the short sides of a chamfer face)."""
    es = list(f.edges)
    pairs = [(es[0], es[2]), (es[1], es[3])]
    closes = [_loop_closes(f, p[0]) for p in pairs]
    if closes[0] != closes[1]:
        k = 0 if closes[0] else 1
        return pairs[k], pairs[1 - k]
    area = max(f.calc_area(), 1e-12)

    def score(pair):
        s = 0
        for e in pair:
            g = _other_face(e, f)
            if g is None:
                continue
            if len(g.verts) != 4:
                s += 1                      # an end cap
            elif 0.4 <= g.calc_area() / area <= 2.5:
                s += 1                      # more strip
            else:
                s -= 1                      # a side face
        return s
    s0, s1 = score(pairs[0]), score(pairs[1])
    if s0 != s1:
        k = 0 if s0 > s1 else 1
    else:
        l0 = sum(e.calc_length() for e in pairs[0])
        l1 = sum(e.calc_length() for e in pairs[1])
        k = 0 if l0 <= l1 else 1
    return pairs[k], pairs[1 - k]


def _opposite(f, e):
    es = list(f.edges)
    if len(es) != 4 or e not in es:
        return None
    return es[(es.index(e) + 2) % 4]


def grow_strip(bm, seeds, rows=True, max_faces=100000):
    """From one or two seed faces: the face loop along the strip, plus the neighbouring rows of a fillet (rows of
    quads about as wide as the seed row)."""
    seed = next((f for f in seeds if len(f.verts) == 4), None)
    if seed is None:
        raise StripError("select a face (or an edge) of the chamfer strip")
    rungs, rails = _seed_rungs(seed)

    def walk(f0, e_in):
        out = []
        f, e = f0, e_in
        while len(out) < max_faces:
            g = _other_face(e, f)
            if g is None or len(g.verts) != 4 or g in seen:
                break
            if _dihedral(e) > 0.9:
                break
            seen.add(g)
            out.append(g)
            e2 = _opposite(g, e)
            if e2 is None:
                break
            f, e = g, e2
        return out

    seen = {seed}
    row = [seed] + walk(seed, rungs[0]) + walk(seed, rungs[1])
    faces = set(row)
    if not rows:
        return faces
    width = sum(e.calc_length() for e in rungs) / 2
    count = len(row)

    def row_from(f, rail, prev_w):
        """The next row of a fillet across this rail, or None. A fillet row has as many faces as the seed row, about
        the same width, and its far seam bends no more than ~1.8x the seam we cross (a side face ends in a
        square corner, or carries on flat)."""
        g = _other_face(rail, f)
        if g is None or len(g.verts) != 4 or g in faces:
            return None, prev_w
        d_in = _dihedral(rail)
        if d_in > 0.9:
            return None, prev_w
        far = _opposite(g, rail)
        if far is None:
            return None, prev_w
        d_out = _dihedral(far)
        across = [e for e in g.edges if e is not rail and e is not far]
        w = sum(e.calc_length() for e in across) / 2
        even = 0.6 * width <= w <= 1.6 * width                 # rows of one fillet are about as wide
        bends = 1e-6 < d_out <= d_in * 1.8 + 0.009 and prev_w / 3.0 <= w <= prev_w * 3.0
        if not (even or bends):
            return None, prev_w
        saved = set(seen)
        seen.add(g)
        out = [g] + walk(g, across[0]) + walk(g, across[1])
        if len(out) != count:
            seen.clear()
            seen.update(saved)
            return None, prev_w
        return out, w

    for side in (0, 1):
        f, rail, w = seed, rails[side], width
        for _i in range(128):
            nxt, w = row_from(f, rail, w)
            if not nxt:
                break
            faces.update(nxt)
            g = nxt[0]
            rail = _opposite(g, rail)
            f = g
            if rail is None:
                break
    return faces


def components(faces):
    faces = set(faces)
    out = []
    while faces:
        f0 = faces.pop()
        comp = {f0}
        stack = [f0]
        while stack:
            f = stack.pop()
            for e in f.edges:
                for g in e.link_faces:
                    if g in faces:
                        faces.discard(g)
                        comp.add(g)
                        stack.append(g)
        out.append(comp)
    return out


def classify(F):
    """{edge: 'T' (across: rung segment) or 'L' (along: rail / inner loop)} for the quads of one strip."""
    F = set(F)
    if any(len(f.verts) != 4 for f in F):
        raise StripError("the strip must be quads only (a chamfer / fillet band)")

    def outside(e):
        return sum(1 for g in e.link_faces if g in F) < 2

    def ev(e, f):
        # +1: a border that looks like a rail (meets a side at a shallow angle); -1: an end cap (square to it)
        if not outside(e):
            return 0
        g = _other_face(e, f)
        if g is None:
            return 0
        return 1 if (_dihedral(e) < 1.31 and len(g.verts) == 4) or _dihedral(e) < 0.9 else -1

    best, bscore = None, None
    for f in F:
        es = list(f.edges)
        a = ev(es[0], f) + ev(es[2], f)
        b = ev(es[1], f) + ev(es[3], f)
        if a != b:
            sc = abs(a - b)
            if bscore is None or sc > bscore:
                best, bscore = (f, 0 if a > b else 1), sc       # the pair that meets the sides runs along
    if best is None:
        f = next(iter(F))
        rungs, _rails = _seed_rungs(f)
        es = list(f.edges)
        along = 1 if es[0] in rungs else 0
        best = (f, along)
    cls = {}
    f, along = best
    es = list(f.edges)
    for i, e in enumerate(es):
        cls[e] = 'L' if i % 2 == along else 'T'
    stack, done = [f], {f}
    while stack:
        f = stack.pop()
        es = list(f.edges)
        for i, e in enumerate(es):
            for g in e.link_faces:
                if g is f or g not in F:
                    continue
                ges = list(g.edges)
                k = ges.index(e)
                for j, ge in enumerate(ges):
                    want = cls[e] if (j - k) % 2 == 0 else ('L' if cls[e] == 'T' else 'T')
                    if cls.get(ge, want) != want:
                        raise StripError("the selection is not one band (it branches or twists)")
                    cls[ge] = want
                if g not in done:
                    done.add(g)
                    stack.append(g)
    return cls


def ladder(F):
    """[(r0, r1, path verts r0..r1)] rungs of one strip, plus the inner loop edges. Raises StripError."""
    F = set(F)
    cls = classify(F)
    rail_e = [e for e, c in cls.items() if c == 'L' and sum(1 for g in e.link_faces if g in F) < 2]
    inner_l = [e for e, c in cls.items() if c == 'L' and sum(1 for g in e.link_faces if g in F) == 2]
    if not rail_e:
        raise StripError("no border found: select the strip, not a closed surface")
    # two rails: connected components of the rail edges
    vadj = {}
    for e in rail_e:
        a, b = e.verts
        vadj.setdefault(a, []).append(b)
        vadj.setdefault(b, []).append(a)
    side = {}
    k = 0
    for v in vadj:
        if v in side:
            continue
        stack = [v]
        side[v] = k
        while stack:
            x = stack.pop()
            for y in vadj[x]:
                if y not in side:
                    side[y] = k
                    stack.append(y)
        k += 1
    if k != 2:
        raise StripError(f"a strip has two borders along it ({k} found): select one band")
    t_of = {}
    for e, c in cls.items():
        if c == 'T':
            for v in e.verts:
                t_of.setdefault(v, []).append(e)
    rungs = []
    used = set()
    for v, s in side.items():
        if s != 0:
            continue
        path = [v]
        prev = None
        x = v
        for _i in range(10000):
            nxt = [e for e in t_of.get(x, []) if e is not prev]
            if len(nxt) != 1:
                raise StripError("the strip's cross sections don't line up")
            prev = nxt[0]
            x = prev.other_vert(x)
            path.append(x)
            if x in side:
                break
        if side.get(x) != 1:
            raise StripError("a cross section ends on the same border it started from")
        if x in used:
            raise StripError("two cross sections meet")
        used.add(x)
        rungs.append((v, x, path))
    if len(used) != sum(1 for s in side.values() if s == 1):
        raise StripError("the two borders have different point counts")
    return rungs, inner_l, rail_e, side


def _side_normal(v, partner, F):
    n = Vector()
    for f in v.link_faces:
        if f in F or partner in f.verts:
            continue
        n += f.normal
    return n.normalized() if n.length > 1e-9 else None


def _rail_tangent(v, rail_set):
    t = Vector()
    ref = None
    for e in v.link_edges:
        if e in rail_set:
            d = (e.other_vert(v).co - v.co)
            if d.length < 1e-12:
                continue
            d.normalize()
            if ref is None:
                ref = d
                t += d
            else:
                t += d if d.dot(ref) > 0 else -d
    return t.normalized() if t.length > 1e-9 else None


def corners(rungs, F, rail_e):
    """For each rung the sharp corner it replaced (None where the sides are parallel)."""
    rail_set = set(rail_e)
    out = []
    for r0, r1, _path in rungs:
        nA = _side_normal(r0, r1, F)
        nB = _side_normal(r1, r0, F)
        t0 = _rail_tangent(r0, rail_set)
        t1 = _rail_tangent(r1, rail_set)
        if nA is None or nB is None or t0 is None or t1 is None:
            out.append(None)
            continue
        t = (t0 + (t1 if t1.dot(t0) > 0 else -t1)).normalized()
        if nA.cross(nB).length < 0.05:
            out.append(None)
            continue
        m = (r0.co + r1.co) / 2
        M = Matrix((nA, nB, t))
        try:
            P = M.inverted() @ Vector((nA.dot(r0.co), nB.dot(r1.co), t.dot(m)))
        except ValueError:
            out.append(None)
            continue
        if (P - m).length > 4 * max((r1.co - r0.co).length, 1e-9):
            out.append(None)
            continue
        out.append(P)
    return out


def profile_exp(profile):
    p = min(max(profile, 0.02), 0.999)
    return 2.0 / log2(1.0 / p)


def profile_point(r0, r1, P, s, k):
    """Point s (0..1) of the superellipse from r0 to r1 around the corner P (k = 2: circular)."""
    th = s * pi / 2
    c, sn = max(cos(th), 0.0), max(sin(th), 0.0)
    x = c ** (2.0 / k)
    y = sn ** (2.0 / k)
    u, v = r0 - P, r1 - P
    return P + u * (1 - y) + v * (1 - x)


def even_params(a, b, P, k, segs, samples=96):
    """Profile parameters that cut the curve into segs pieces of equal length (even rows, like Blender's bevel)."""
    pts = [profile_point(a, b, P, i / samples, k) for i in range(samples + 1)]
    acc = [0.0]
    for i in range(samples):
        acc.append(acc[-1] + (pts[i + 1] - pts[i]).length)
    total = acc[-1]
    if total <= 1e-12:
        return [j / segs for j in range(segs + 1)]
    out = []
    i = 0
    for j in range(segs + 1):
        want = total * j / segs
        while i < samples - 1 and acc[i + 1] < want:
            i += 1
        span = acc[i + 1] - acc[i]
        t = (want - acc[i]) / span if span > 1e-15 else 0.0
        out.append((i + min(max(t, 0.0), 1.0)) / samples)
    out[0], out[-1] = 0.0, 1.0
    return out


# ---------------------------------------------------------------------------
# the conversions (bmesh)
# ---------------------------------------------------------------------------

def _prepare(bm, faces):
    """Per strip: (r0, r1, corner) and the strip collapsed to one face across. Returns [(rung list)]."""
    jobs = []
    for comp in components(faces):
        rungs, inner_l, rail_e, _side = ladder(comp)
        P = corners(rungs, comp, rail_e)
        jobs.append(([(r0, r1, p) for (r0, r1, _path), p in zip(rungs, P)], inner_l, rungs))
    for rl, inner_l, rungs in jobs:
        if inner_l:
            bmesh.ops.dissolve_edges(bm, edges=[e for e in inner_l if e.is_valid], use_verts=False,
                                     use_face_split=False)
        mids = [v for _r0, _r1, path in rungs for v in path[1:-1] if v.is_valid]
        if mids:
            bmesh.ops.dissolve_verts(bm, verts=mids, use_face_split=False, use_boundary_tear=False)
    return [rl for rl, _i, _r in jobs]


def _move(bm, v, co):
    """Move a point; shape keys move with it (each key keeps its offset from the basis)."""
    d = Vector(co) - v.co
    for lay in bm.verts.layers.shape.values():
        v[lay] = v[lay] + d
    v.co = co


def _edge(a, b):
    for e in a.link_edges:
        if e.other_vert(a) is b:
            return e
    return None


def _strip_faces(verts):
    vs = set(verts)
    out = set()
    for v in verts:
        for f in v.link_faces:
            if all(x in vs for x in f.verts):
                out.add(f)
    return out


def _kd(verts):
    kd = kdtree.KDTree(max(len(verts), 1))
    for i, v in enumerate(verts):
        kd.insert(v.co, i)
    kd.balance()
    return kd


def convert(bm, faces, mode, segments=4, profile=0.5, sharp=True):
    """mode: 'FILLET', 'CHAMFER' or 'UNCHAMFER'. Returns how many rungs were changed. Raises StripError.
    Every strip is read first; then one weld / one subdivide for all of them (bmesh ops may rebuild elements, so
    nothing is looked up by reference after them, only by position)."""
    faces = [f for f in faces if f.is_valid]
    if not faces:
        raise StripError("select the strip's faces")
    for comp in components(faces):
        rungs, _inner, rail_e, _side = ladder(comp)
        if all(P is None for P in corners(rungs, comp, rail_e)):
            raise StripError("the two sides of this strip don't meet (parallel): it is not a chamfer")
    jobs = _prepare(bm, faces)
    rl = [(r0, r1, P) for job in jobs for (r0, r1, P) in job if r0.is_valid and r1.is_valid]
    n = len(rl)
    if not n:
        raise StripError("no cross sections found")
    size = max((r1.co - r0.co).length for r0, r1, _P in rl)
    tol = max(size * 1e-4, 1e-7)
    new_sel_f, new_sel_e = [], []
    if mode == 'UNCHAMFER':
        tmap = {}
        corner = []
        for r0, r1, P in rl:
            _move(bm, r0, P if P is not None else (r0.co + r1.co) / 2)
            tmap[r1] = r0
            corner.append(r0.co.copy())
        bmesh.ops.weld_verts(bm, targetmap=tmap)
        allv = list(bm.verts)
        kd = _kd(allv)
        ks = set()
        for co in corner:
            _c, i, d = kd.find(co)
            if i is not None and d <= tol:
                ks.add(allv[i])
        for v in ks:
            for e in v.link_edges:
                if e.other_vert(v) in ks:
                    if sharp:
                        e.smooth = False
                    new_sel_e.append(e)
    else:
        spans = []
        edges = []
        for r0, r1, P in rl:
            e = _edge(r0, r1)
            if e is not None:
                edges.append(e)
                spans.append((r0.co.copy(), r1.co.copy(), P))
        segs = segments if mode == 'FILLET' else 1
        if segs > 1 and edges:
            bmesh.ops.subdivide_edges(bm, edges=edges, cuts=segs - 1, use_grid_fill=True, use_single_edge=False,
                                      use_only_quads=False, smooth=0.0)
        allv = list(bm.verts)
        kd = _kd(allv)
        k = profile_exp(profile)
        moves = []
        rung_verts = []
        for a, b, P in spans:
            seglen = (b - a).length / segs
            ts = even_params(a, b, P, k, segs) if P is not None else None
            for j in range(segs + 1):
                _c, i, d = kd.find(a.lerp(b, j / segs))
                if i is None or d > max(seglen * 0.25, tol):
                    continue
                v = allv[i]
                rung_verts.append(v)
                if 0 < j < segs and ts is not None:
                    moves.append((v, profile_point(a, b, P, ts[j], k)))
        for v, co in moves:
            _move(bm, v, co)
        strip = _strip_faces(rung_verts)
        if sharp:
            for f in strip:
                f.smooth = (mode == 'FILLET')
                for e in f.edges:
                    outside = any(g not in strip for g in e.link_faces)
                    if mode == 'FILLET':
                        e.smooth = True
                    elif outside:
                        e.smooth = False
        new_sel_f = list(strip)
    bm.normal_update()
    for x in list(bm.verts) + list(bm.edges) + list(bm.faces):
        x.select = False
    for x in new_sel_f + new_sel_e:
        if x.is_valid:
            x.select_set(True)
    convert.last = n
    return n


convert.last = 0


def seeds_of(faces):
    """What a History step remembers of its strip: every face centre + normal, grouped per strip."""
    out = []
    for comp in components(faces):
        out.append([list(f.calc_center_median()) + list(f.normal) for f in comp])
    return out


def faces_from_seeds(bm, seeds):
    """The strip faces again on a rebuild. Same mesh: every centre matches a face. Changed mesh (a step before
    it was edited): the face nearest to each strip's first centre, and the strip grown from there."""
    quads = [f for f in bm.faces if len(f.verts) == 4]
    if not quads:
        return []
    kd = kdtree.KDTree(len(quads))
    for i, f in enumerate(quads):
        kd.insert(f.calc_center_median(), i)
    kd.balance()
    lo = Vector([min(v.co[i] for v in bm.verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in bm.verts) for i in range(3)])
    tol = max((hi - lo).length, 1e-6) * 1e-5
    out = set()
    for comp in seeds:
        hits = []
        for s in comp:
            co, i, d = kd.find(Vector(s[:3]))
            if i is None or d > tol:
                hits = None
                break
            hits.append(quads[i])
        if hits:
            out.update(hits)
            continue
        best = None
        for co, i, d in kd.find_n(Vector(comp[0][:3]), 8):
            f = quads[i]
            if f.normal.dot(Vector(comp[0][3:6])) > 0.5:
                best = f
                break
        if best is None:
            continue
        try:
            out.update(grow_strip(bm, [best], rows=True))
        except StripError:
            continue
    return list(out)


def _seeds_from_data(p):
    import json
    try:
        d = json.loads(getattr(p, "data", "") or "{}")
    except ValueError:
        return None
    return d.get("seeds") if isinstance(d, dict) else None


def _step(mode):
    def fn(bm, p):
        seeds = _seeds_from_data(p)
        faces = faces_from_seeds(bm, seeds) if seeds else G.sel_faces(bm)
        if not faces:
            fn.error = "the strip was not found"
            return False
        try:
            return convert(bm, faces, mode, getattr(p, "segments", 4), getattr(p, "profile", 0.5),
                           getattr(p, "cf_sharp", True)) > 0
        except StripError as e:
            fn.error = str(e)
            return False
    fn.error = ""
    return fn


STEP_FILLET, STEP_CHAMFER, STEP_UNCHAMFER = _step('FILLET'), _step('CHAMFER'), _step('UNCHAMFER')
hsteps.kind('MM_FILLET', STEP_FILLET, "To Fillet", "bevel",
            [("segments", "Segments"), ("profile", "Profile"), ("cf_sharp", "Smooth Strip")], needs=None)
hsteps.kind('MM_CHAMFER', STEP_CHAMFER, "To Chamfer", "bevel", [("cf_sharp", "Flat Shade")], needs=None)
hsteps.kind('MM_UNCHAMFER', STEP_UNCHAMFER, "Unchamfer", "bevel", [("cf_sharp", "Mark Sharp")], needs=None)
STEP_OF = {'FILLET': 'MM_FILLET', 'CHAMFER': 'MM_CHAMFER', 'UNCHAMFER': 'MM_UNCHAMFER'}
FN_OF = {'FILLET': STEP_FILLET, 'CHAMFER': STEP_CHAMFER, 'UNCHAMFER': STEP_UNCHAMFER}


# ---------------------------------------------------------------------------
# operators
# ---------------------------------------------------------------------------

def detect(obj, grow=True):
    """Select the whole strip from what is selected (faces, or one edge / face). Returns the number of faces."""
    bm = bmesh.from_edit_mesh(obj.data)
    faces = [f for f in bm.faces if f.select and len(f.verts) == 4]   # an n-gon cap only comes from a flush
    edges = [e for e in bm.edges if e.select]
    if len(faces) >= 3 or (faces and not grow):
        _select_only(bm, faces)
        bmesh.update_edit_mesh(obj.data)
        return len(faces)
    seeds = list(faces)
    if not seeds and edges:
        e = edges[0]
        quads = [f for f in e.link_faces if len(f.verts) == 4]
        if len(quads) == 2:                 # a rail between the strip and a side: the narrower face is the strip
            def width(f):
                o = _opposite(f, e)
                return (sum((v.co for v in o.verts), Vector()) / 2 - sum((v.co for v in e.verts), Vector()) / 2).length \
                    if o else 1e9
            # an edge inside the strip (a rung) has strip faces on both sides: either works
            quads.sort(key=width)
        seeds = quads[:1]
    if not seeds:
        return 0
    found = grow_strip(bm, seeds, rows=True)
    _select_only(bm, found)
    bmesh.update_edit_mesh(obj.data)
    return len(found)


def tidy_selection(obj):
    """After a rebuild the selection is flushed up from the points (a cap whose points are all on the strip gets
    selected too): keep only the strip."""
    bm = bmesh.from_edit_mesh(obj.data)
    strip = [f for f in bm.faces if f.select and len(f.verts) == 4]
    edges = [e for e in bm.edges if e.select] if not strip else []
    if strip:
        _select_only(bm, strip)
    else:
        for x in list(bm.verts) + list(bm.edges) + list(bm.faces):
            x.select = False
        for e in edges:
            e.select_set(True)
    bmesh.update_edit_mesh(obj.data)


def _select_only(bm, faces):
    bm.select_mode = {'FACE'}
    for x in list(bm.verts) + list(bm.edges) + list(bm.faces):
        x.select = False
    for f in faces:
        f.select_set(True)


class _ConvertBase:
    mode = 'FILLET'
    segments: IntProperty(name="Segments", default=6, min=1, max=64)
    profile: FloatProperty(name="Profile", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                           description="0.5 = circular, higher = squarer, 0.25 = flat, lower = concave")
    sharp: BoolProperty(name="Shading", default=True,
                        description="Fillet: smooth the strip. Chamfer: flat. Unchamfer: mark the corner sharp")
    grow: BoolProperty(name="Find Strip", default=True,
                       description="From one face or edge: select the whole strip (and the rows of a fillet)")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        if self.mode == 'FILLET':
            lay.prop(self, "segments")
            lay.prop(self, "profile")
        lay.prop(self, "sharp")
        lay.prop(self, "grow")

    def _make(self, context):
        obj = context.active_object
        n = detect(obj, self.grow)
        context.tool_settings.mesh_select_mode = (False, False, True)
        if not n:
            self.report({'WARNING'}, f"{self.bl_label}: select the chamfer / fillet faces (or one face or edge of it)")
            return None, False
        fn = FN_OF[self.mode]
        fn.error = ""
        import json
        bm = bmesh.from_edit_mesh(obj.data)
        sel = [f for f in bm.faces if f.select and len(f.verts) == 4]
        data = json.dumps({"seeds": [[[round(c, 6) for c in s] for s in comp] for comp in seeds_of(sel)]})
        if hsteps.has_keys(obj):
            st, ok = hsteps.run(context, STEP_OF[self.mode], segments=self.segments, profile=self.profile,
                                cf_sharp=self.sharp)
        else:
            st, ok = hsteps.run(context, STEP_OF[self.mode], segments=self.segments, profile=self.profile,
                                cf_sharp=self.sharp, data=data)
        if not ok:
            self.report({'WARNING'}, f"{self.bl_label}: {fn.error or 'this is not a chamfer strip'}")
            return None, False
        tidy_selection(obj)
        return st, True

    def execute(self, context):
        st, ok = self._make(context)
        if not ok:
            return {'CANCELLED'}
        self.report({'INFO'}, f"{self.bl_label}: {convert.last} cross sections"
                    + ("" if st is not None else " (shape keys: applied directly)"))
        return {'FINISHED'}


class MODPRO_OT_to_fillet(_ConvertBase, bpy.types.Operator):
    """Chamfer -> Fillet (MeshMachine): turn the selected chamfer / bevel strip into a round fillet tangent to both
sides. Wheel = segments, mouse left/right = profile, click = done, Esc = cancel. Editable in the History"""
    bl_idname = "modpro.to_fillet"
    bl_label = "To Fillet"
    bl_options = {'REGISTER', 'UNDO'}
    mode = 'FILLET'

    def invoke(self, context, event):
        st, ok = self._make(context)
        if not ok:
            return {'CANCELLED'}
        if st is None:
            return {'FINISHED'}
        obj = context.active_object
        self.obj_name = obj.name
        self.index = len(obj.modpro_hist.steps) - 1
        self.x0 = event.mouse_region_x
        self.p0 = st.profile
        context.window_manager.modal_handler_add(self)
        self._header(context, st)
        return {'RUNNING_MODAL'}

    def _st(self):
        obj = bpy.data.objects.get(self.obj_name)
        if obj is None:
            return None, None
        h = obj.modpro_hist
        return obj, (h.steps[self.index] if 0 <= self.index < len(h.steps) else None)

    def _header(self, context, st):
        if context.area is not None:
            context.area.header_text_set(f"To Fillet: {st.segments} segments · profile {st.profile:.2f}  |  wheel = "
                                         f"segments · move = profile · click / Enter = done · Esc = cancel")

    def modal(self, context, event):
        obj, st = self._st()
        if st is None:
            if context.area is not None:
                context.area.header_text_set(None)
            return {'CANCELLED'}
        if event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or event.alt:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            p = min(1.0, max(0.0, self.p0 + (event.mouse_region_x - self.x0) * 0.002))
            if abs(p - st.profile) > 1e-4:
                st.profile = p
            self._header(context, st)
            return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'NUMPAD_PLUS', 'NUMPAD_MINUS'} and event.value == 'PRESS':
            if event.ctrl:
                return {'PASS_THROUGH'}
            st.segments = max(1, st.segments + (1 if event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS'} else -1))
            self._header(context, st)
            return {'RUNNING_MODAL'}
        if event.type in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and event.value == 'PRESS':
            self.segments, self.profile = st.segments, st.profile
            if context.area is not None:
                context.area.header_text_set(None)
            return {'FINISHED'}
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            hsteps.remove_step(obj, self.index)
            if context.area is not None:
                context.area.header_text_set(None)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class MODPRO_OT_to_chamfer(_ConvertBase, bpy.types.Operator):
    """Fillet -> Chamfer (MeshMachine): turn the selected fillet / round bevel strip into one flat face across.
Editable in the History"""
    bl_idname = "modpro.to_chamfer"
    bl_label = "To Chamfer"
    bl_options = {'REGISTER', 'UNDO'}
    mode = 'CHAMFER'


class MODPRO_OT_unchamfer(_ConvertBase, bpy.types.Operator):
    """Unchamfer / Unfuse (MeshMachine): remove the selected chamfer or fillet strip; the two sides meet again in a
sharp corner. The faces around keep their topology. Editable in the History"""
    bl_idname = "modpro.unchamfer"
    bl_label = "Unchamfer"
    bl_options = {'REGISTER', 'UNDO'}
    mode = 'UNCHAMFER'


classes = (MODPRO_OT_to_fillet, MODPRO_OT_to_chamfer, MODPRO_OT_unchamfer)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
