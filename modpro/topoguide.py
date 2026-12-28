# Mako Mesh — Topology Guide: how ready a mesh is for Subdivision, and what to fix
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Topology Guide: how ready is this mesh for Subdivision Surface, and what to fix, in plain words.

It scores the mesh (0-100, A-F) and marks the problem spots in the viewport with a short tip each:

- poles (vertices with 3, 5 or 6+ edges): fine on flat panels, harmful on curves and on/next to hard edges;
- triangles and n-gons: harmless on a flat panel ringed by holding edges, they pinch on curves;
- hard edges without holding edges (support loops) or crease: they round off under Subdivision;
- long thin faces and sudden jumps in face size on curved areas (uneven flow);
- what Subdivision actually does: dents on flat panels and pinches (the subdivided normal jumps), measured on the
  Catmull-Clark result itself;
- plus Check Mesh's basics (non-manifold, open borders) and its pole statistics.

Rules of thumb (Pixar's OpenSubdiv modeling notes, polycount hard-surface threads): keep quads even, keep
extraordinary vertices (poles) where the surface is flat, hold every hard edge with a support loop on both sides
(or a crease), and avoid triangles / n-gons on curved areas.
"""

import math
import time

import bmesh
import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, StringProperty
from mathutils import Vector

FLAT_DEG = 3.0          # a vertex whose faces all lie within this of its normal is "flat"
SOFT_DEG = 8.0          # ... within this: a gentle curve (a pole there seldom shows)
DENT_RATIO = 0.005      # a flat face whose subdivided centre leaves its plane by this share of its size

# kind -> (label, severity 0 info / 1 minor / 2 major / 3 critical, colour, lesson)
KINDS = {
    'NON_MANIFOLD': ("Non-manifold", 3, (1.0, 0.15, 0.2),
                     "An edge with 3+ faces: Subdivision can't make a surface here. Fix it first."),
    'HOLE': ("Open border", 2, (1.0, 0.35, 0.2),
             "An open hole: Subdivision shrinks open borders. Fill it, or crease the border on purpose."),
    'POLE_EDGE': ("Pole on a hard edge", 2, (1.0, 0.55, 0.1),
                  "A pole (3, 5 or 6+ edges) on or next to a hard edge bends the support loop and leaves a dent or a "
                  "wobble in the highlight. Slide it into the flat area beside the edge."),
    'POLE_CURVED': ("Pole on a curve", 2, (1.0, 0.7, 0.15),
                    "Poles on curved areas pinch: the subdivided surface gets a star-shaped ripple. Move it to a flat "
                    "spot or where the curvature is lowest."),
    'POLE_SOFT': ("Pole on a gentle curve", 1, (1.0, 0.85, 0.45),
                  "On a gentle curve a pole rarely shows, but it can ripple a highlight. Keep it off the parts the "
                  "camera sees up close."),
    'POLE_6': ("6+ pole", 2, (1.0, 0.4, 0.6),
               "Six or more edges in one vertex make a visible bump or dimple. Split it into two 5-poles."),
    'TRI_CURVED': ("Triangle on a curve", 2, (0.95, 0.3, 0.9),
                   "A triangle on a curve pinches under Subdivision. Pair it with a neighbor into a quad, or move it "
                   "to a flat area."),
    'NGON_CURVED': ("N-gon on a curve", 3, (0.85, 0.2, 1.0),
                    "An n-gon on a curve makes a lumpy, pinched patch. Cut it into quads."),
    'NGON_FLAT': ("Flat n-gon", 1, (0.7, 0.5, 1.0),
                  "Flat n-gons subdivide flat, but their pole shows in reflections if the panel isn't ringed by "
                  "holding edges. Fine for hidden panels; cut into quads for hero parts."),
    'TRI_FLAT': ("Flat triangle", 0, (0.65, 0.6, 0.95),
                 "A triangle on a flat panel is harmless once the panel is held by support loops."),
    'NO_SUPPORT': ("Hard edge without support", 2, (1.0, 0.6, 0.0),
                   "This hard edge has no holding edge close to it (and no crease): Subdivision will round it into a "
                   "soft bevel. Add a support loop on each side, or crease it."),
    'LONG_THIN': ("Long thin face", 1, (0.3, 0.8, 1.0),
                  "A long, thin face on a curve twists the flow and shades unevenly. Add a loop across it."),
    'UNEVEN': ("Uneven spacing", 1, (0.35, 0.65, 1.0),
               "Face size jumps here on a curve: the subdivided surface wobbles. Spread the loops more evenly."),
    'DENT': ("Dent under SubD", 2, (1.0, 0.85, 0.2),
             "This face is flat in the cage but bends after Subdivision (a dent): its neighbors pull it. Hold the "
             "panel with support loops, or pull the neighbors flat."),
    'PINCH': ("Pinch under SubD", 2, (1.0, 0.25, 0.45),
              "The subdivided normal jumps here (pinching). Usually a pole or a triangle on a curve, or two edges "
              "too close together."),
    'POLE_FLAT': ("Pole on a flat panel", 0, (0.45, 0.85, 0.45),
                  "Good place for a pole: flat areas hide them."),
}
TIPS = {
    'NON_MANIFOLD': "Fix this non-manifold spot first",
    'HOLE': "Open border: fill it or crease it",
    'POLE_EDGE': "Move this {n}-pole off the hard edge",
    'POLE_CURVED': "Move this {n}-pole to a flatter spot",
    'POLE_SOFT': "{n}-pole on a gentle curve",
    'POLE_6': "Split this {n}-pole into two 5-poles",
    'TRI_CURVED': "Triangle on a curve: make it a quad",
    'NGON_CURVED': "N-gon on a curve: cut it into quads",
    'NGON_FLAT': "Flat n-gon: ring it with support loops",
    'TRI_FLAT': "Flat triangle: fine if held",
    'NO_SUPPORT': "Add a support loop here",
    'LONG_THIN': "Long thin face: add a loop across",
    'UNEVEN': "Even out the spacing here",
    'DENT': "Dent after SubD: hold this panel",
    'PINCH': "Pinch after SubD: check the pole/tri",
    'POLE_FLAT': "Pole on a flat panel: OK",
}
WEIGHT = {3: 6.0, 2: 2.5, 1: 0.8, 0: 0.0}


def _bm_for(obj):
    if obj.mode == 'EDIT':
        return bmesh.from_edit_mesh(obj.data), False
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    return bm, True


def _hard(bm, angle):
    cr = bm.edges.layers.float.get("crease_edge")
    out, creased = set(), set()
    for e in bm.edges:
        if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > angle:
            out.add(e)
            if cr is not None and e[cr] >= 0.9:
                creased.add(e)
        elif cr is not None and e.link_faces and e[cr] >= 0.9:
            out.add(e)
            creased.add(e)
    return out, creased


def _flat_vert(v):
    n = v.normal
    return all(f.normal.angle(n, 0.0) < math.radians(FLAT_DEG) for f in v.link_faces)


def _face_width(f, e):
    """How far the face reaches away from edge e (perpendicular distance of its farthest vertex)."""
    a, b = e.verts[0].co, e.verts[1].co
    d = b - a
    if d.length < 1e-12:
        return 0.0
    dn = d.normalized()
    w = 0.0
    for v in f.verts:
        p = v.co - a
        w = max(w, (p - dn * p.dot(dn)).length)
    return w


def subd_check(bm, size):
    """(dent faces, pinch verts) from Blender's own Subdivision (level 1 on the limit surface; its vertices come as
    cage vertices, then one per edge, then one per face, in order):
    - dent: a flat face, away from hard edges, whose limit centre leaves the face's plane (its neighbours bend it);
    - pinch: a vertex whose limit normal turns far from the cage normal."""
    me = bpy.data.meshes.new("_tg_sub")
    bm.to_mesh(me)
    tmp = bpy.data.objects.new("_tg_sub", me)
    bpy.context.scene.collection.objects.link(tmp)
    m = tmp.modifiers.new("s", 'SUBSURF')
    m.levels = 1
    m.use_limit_surface = True
    m.boundary_smooth = 'PRESERVE_CORNERS'
    cr = bm.edges.layers.float.get("crease_edge")
    dents, pinches = [], []
    sharp = math.radians(25.0)
    try:
        dg = bpy.context.evaluated_depsgraph_get()
        ev = tmp.evaluated_get(dg)
        em = ev.to_mesh()
        nv, ne, nf = len(bm.verts), len(bm.edges), len(bm.faces)
        if len(em.vertices) == nv + ne + nf:
            bm.verts.ensure_lookup_table()
            sub_n = em.vertex_normals

            def held(e):
                return (len(e.link_faces) == 2 and e.calc_face_angle(0.0) > sharp) or (cr is not None and e[cr] > 0)

            flat_tol = math.radians(FLAT_DEG)
            # faces in a hard edge's fillet zone (up to its support loop) are meant to roll off: skip them
            zone = {v for e in bm.edges if held(e) or len(e.link_faces) != 2 for v in e.verts}
            zone |= {e.other_vert(v) for v in list(zone) for e in v.link_edges}
            for f in bm.faces:
                if any(v in zone for v in f.verts):
                    continue
                n = f.normal
                c = f.calc_center_median()
                ln = sum(e.calc_length() for e in f.edges) / len(f.edges)
                if any(abs((v.co - c).dot(n)) > ln * 1e-3 for v in f.verts):
                    continue            # not a flat face
                nb = [g for e in f.edges for g in e.link_faces if g is not f]
                if sum(1 for g in nb if g.normal.angle(n, 0.0) <= flat_tol) * 4 < len(nb) * 3:
                    continue            # not part of a flat panel (on a curve its limit is meant to bend)
                p = em.vertices[nv + ne + f.index].co
                if abs((p - c).dot(n)) > ln * DENT_RATIO:
                    dents.append(f)
            for i, v in enumerate(bm.verts):
                if not v.link_faces or v.is_boundary or any(held(e) for e in v.link_edges):
                    continue
                sn = Vector(sub_n[i].vector)
                if sn.length > 0.5 and sn.angle(v.normal, 0.0) > math.radians(18.0):
                    pinches.append(v)
        ev.to_mesh_clear()
    finally:
        bpy.data.objects.remove(tmp)
        bpy.data.meshes.remove(me)
    return dents, pinches


def analyze(obj, angle=math.radians(30.0), subd=True, bm=None, max_faces=60000):
    """Score + issues for obj's mesh. Returns a dict: score, grade, counts, issues [(kind, local co, tip, index,
    elem)], lines [(a, b)] (hard edges missing support, local coords), stats."""
    own = False
    if bm is None:
        bm, own = _bm_for(obj)
    t0 = time.time()
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.verts.index_update()
    bm.faces.index_update()
    bm.edges.index_update()
    bm.normal_update()
    nf = len(bm.faces)
    out = {"score": 100, "grade": "A", "counts": {k: 0 for k in KINDS}, "issues": [], "lines": [], "stats": {},
           "missing_edges": []}
    if not nf:
        if own:
            bm.free()
        out["score"], out["grade"] = 0, "F"
        out["stats"] = {"faces": 0, "quads_pct": 0.0, "hard_edges": 0, "held_pct": 0.0, "poles3": 0, "poles5": 0,
                        "poles6": 0, "seconds": 0.0}
        return out
    lo = Vector([min(v.co[i] for v in bm.verts) for i in range(3)])
    hi = Vector([max(v.co[i] for v in bm.verts) for i in range(3)])
    size = max(hi - lo) or 1.0
    hard, creased = _hard(bm, angle)
    hard_v = {v for e in hard for v in e.verts}
    hard_deg = {}
    for e in hard:
        for v in e.verts:
            hard_deg[v] = hard_deg.get(v, 0) + 1
    near_hard = set(hard_v)
    for v in hard_v:
        for e in v.link_edges:
            near_hard.add(e.other_vert(v))
    issues = []

    def add(kind, co, idx, elem, n=0):
        issues.append((kind, co.copy(), TIPS[kind].format(n=n), idx, elem))

    # Check Mesh basics
    from . import validate
    nonman = 0
    for e in bm.edges:
        if len(e.link_faces) > 2:
            add('NON_MANIFOLD', (e.verts[0].co + e.verts[1].co) * 0.5, e.index, 'EDGE')
            nonman += 1
        elif len(e.link_faces) == 1:
            add('HOLE', (e.verts[0].co + e.verts[1].co) * 0.5, e.index, 'EDGE')
    # poles
    for v in bm.verts:
        if not v.link_faces or v.is_boundary:
            continue
        n = len(v.link_edges)
        if n == 4:
            continue
        if hard_deg.get(v, 0) >= 3 or (hard_deg.get(v, 0) == 2 and n == 3):
            continue                      # a corner where hard edges meet: the natural place for a 3-pole
        if n >= 6:
            add('POLE_6', v.co, v.index, 'VERT', n)
        elif v in near_hard and hard:
            add('POLE_EDGE', v.co, v.index, 'VERT', n)
        elif _flat_vert(v):
            add('POLE_FLAT', v.co, v.index, 'VERT', n)
        elif max(f.normal.angle(v.normal, 0.0) for f in v.link_faces) < math.radians(SOFT_DEG):
            add('POLE_SOFT', v.co, v.index, 'VERT', n)
        else:
            add('POLE_CURVED', v.co, v.index, 'VERT', n)
    # triangles / n-gons
    for f in bm.faces:
        k = len(f.verts)
        if k == 4:
            continue
        flat = all(f.normal.angle(g.normal, 0.0) < math.radians(FLAT_DEG)
                   for e in f.edges for g in e.link_faces if g is not f and e not in hard)
        c = f.calc_center_median()
        if k == 3:
            add('TRI_FLAT' if flat else 'TRI_CURVED', c, f.index, 'FACE')
        else:
            add('NGON_FLAT' if flat else 'NGON_CURVED', c, f.index, 'FACE')
    # hard edges without holding edges: a face beside the edge reaches far away from it
    missing = []
    for e in hard:
        if e in creased or len(e.link_faces) != 2:
            continue
        ln = e.calc_length()
        if ln < 1e-9:
            continue
        for f in e.link_faces:
            fh = [x for x in f.edges if x in hard]
            if len(fh) == 2 and fh[0] is not fh[1]:
                cv = set(fh[0].verts) & set(fh[1].verts)
                if cv and hard_deg.get(next(iter(cv)), 0) >= 3:
                    continue              # the corner patch of a held corner: it is the support itself
            w = _face_width(f, e)
            if w > max(0.5 * ln, size * 0.04) and w > size * 0.012:
                missing.append(e)
                break
    for e in missing:
        out["lines"].append((e.verts[0].co.copy(), e.verts[1].co.copy()))
    for i, e in enumerate(sorted(missing, key=lambda x: -x.calc_length())):
        if i % 4 == 0:                    # one marker per few edges: the orange line shows the rest
            add('NO_SUPPORT', (e.verts[0].co + e.verts[1].co) * 0.5, e.index, 'EDGE')
    out["missing_edges"] = [e.index for e in missing]
    # flow on curved areas
    for f in bm.faces:
        if len(f.verts) != 4 or any(e in hard for e in f.edges):
            continue                      # support strips are meant to be thin
        if all(_flat_vert(v) for v in f.verts):
            continue
        ls = [e.calc_length() for e in f.edges]
        if min(ls) > 1e-9 and max(ls) / min(ls) > 6.0:
            add('LONG_THIN', f.calc_center_median(), f.index, 'FACE')
            continue
        a = f.calc_area()
        jump = any(g is not f and g.calc_area() > a * 6.0 and not any(x in hard for x in g.edges)
                   for e in f.edges for g in e.link_faces)
        if jump:
            add('UNEVEN', f.calc_center_median(), f.index, 'FACE')
    # what Subdivision really does
    if subd and nf <= max_faces and not nonman:
        try:
            dents, pinches = subd_check(bm, size)
        except Exception:
            dents, pinches = [], []
        for f in dents:
            add('DENT', f.calc_center_median(), f.index, 'FACE')
        for v in pinches:
            add('PINCH', v.co, v.index, 'VERT')
    counts = {k: 0 for k in KINDS}
    for kind, *_r in issues:
        counts[kind] += 1
    counts['NO_SUPPORT'] = len(missing)
    out["score"], out["grade"] = score_of(counts, nf, nonman)
    out["counts"] = counts
    out["issues"] = issues
    quads = sum(1 for f in bm.faces if len(f.verts) == 4)
    ps = validate.pole_stats(bm)
    out["stats"] = {"faces": nf, "quads_pct": quads * 100.0 / nf, "hard_edges": len(hard),
                    "held_pct": (100.0 * (len(hard) - len(missing)) / len(hard)) if hard else 100.0,
                    "poles3": ps['POLES3'], "poles5": ps['POLES5'], "poles6": ps['POLES6'],
                    "seconds": time.time() - t0}
    if own:
        bm.free()
    return out


def grade_of(score):
    return "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D" if score >= 40 else "F"


def score_of(counts, nf, nonman=0, skip=()):
    """(score 0-100, grade) from the issue counts; skip: kinds left out (e.g. the design's own open borders when
    judging a cage made from it)."""
    pen = sum(WEIGHT[KINDS[k][1]] * n for k, n in counts.items() if k not in skip)
    pen = pen * 1000.0 / max(nf, 250)            # weighted problems per 1000 faces
    score = max(0, min(100, int(round(100.0 * math.exp(-pen * 0.0037)))))
    if nonman:
        score = min(score, 30)
    return score, grade_of(score)


def top_tips(res, n=3):
    """The few things to fix first, in plain words."""
    order = sorted((k for k, c in res["counts"].items() if c and KINDS[k][1] > 0),
                   key=lambda k: (-KINDS[k][1], -res["counts"][k]))
    return [f"{KINDS[k][0]} ({res['counts'][k]}): {KINDS[k][3]}" for k in order[:n]]


# ---------------------------------------------------------------------------
# Viewport overlay
# ---------------------------------------------------------------------------

_state = {"obj": None, "res": None, "h3": None, "h2": None, "stale": False, "show_info": False, "max_labels": 10,
          "report": None}


def _draw3d():
    try:
        import gpu
        from gpu_extras.batch import batch_for_shader
        res, name = _state["res"], _state["obj"]
        o = bpy.data.objects.get(name) if name else None
        if res is None or o is None or not o.visible_get():
            return
        mw = o.matrix_world
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('LESS_EQUAL')
        if res["lines"]:
            sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            pts = []
            for a, b in res["lines"]:
                pts += [mw @ a, mw @ b]
            vp = gpu.state.viewport_get()
            sh.uniform_float("viewportSize", (vp[2], vp[3]))
            sh.uniform_float("lineWidth", 3.0)
            sh.uniform_float("color", (*KINDS['NO_SUPPORT'][2], 0.9))
            batch_for_shader(sh, 'LINES', {"pos": pts}).draw(sh)
        psh = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
        by = {}
        for kind, co, _tip, _i, _e in res["issues"]:
            if KINDS[kind][1] == 0 and not _state["show_info"]:
                continue
            by.setdefault(kind, []).append(mw @ co)
        for kind, pts in by.items():
            gpu.state.point_size_set(6.0 + 3.0 * KINDS[kind][1])
            psh.uniform_float("color", (*KINDS[kind][2], 0.95))
            batch_for_shader(psh, 'POINTS', {"pos": pts}).draw(psh)
        gpu.state.point_size_set(1.0)
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')
    except Exception:
        pass


def label_layout(res, project, width, height, max_labels=10, char_w=6.5, line_h=13.0, visible=None, same_tip=2):
    """Which tips get a label, and where (screen space): worst first, then nearest to the view centre; labels never
    overlap and stay on screen, a tip is repeated at most same_tip times (the dots show the rest) and hidden spots
    (visible(co) False) get none. project(co) -> (x, y) or None. Returns [(x, y, w, h, kind, tip)]."""
    cx, cy = width * 0.5, height * 0.5
    cand = []
    for kind, co, tip, _i, _e in res["issues"]:
        sev = KINDS[kind][1]
        if sev == 0:
            continue
        p = project(co)
        if p is None or not (0 <= p[0] <= width and 0 <= p[1] <= height):
            continue
        cand.append((-sev, (p[0] - cx) ** 2 + (p[1] - cy) ** 2, p, kind, tip, co))
    cand.sort(key=lambda c: (c[0], c[1]))
    placed = []
    used = {}
    for _sv, _d, p, kind, tip, co in cand:
        if len(placed) >= max_labels:
            break
        if used.get(tip, 0) >= same_tip:
            continue
        if visible is not None and not visible(co):
            continue
        w, h = len(tip) * char_w + 14, line_h + 10
        x = min(max(p[0] + 8, 2), width - w - 2)
        y = min(max(p[1] + 6, 2), height - h - 2)
        if any(not (x + w < b[0] or b[0] + b[2] < x or y + h < b[1] or b[1] + b[3] < y) for b in placed):
            continue
        placed.append((x, y, w, h, kind, tip))
        used[tip] = used.get(tip, 0) + 1
    return placed


def _draw2d():
    try:
        import blf
        from bpy_extras.view3d_utils import location_3d_to_region_2d
        ctx = bpy.context
        res, name = _state["res"], _state["obj"]
        o = bpy.data.objects.get(name) if name else None
        if res is None or o is None or not o.visible_get():
            return
        region, rv3d = ctx.region, ctx.region_data
        if region is None or rv3d is None:
            return
        try:
            from .panel import scale
            s = scale()
        except Exception:
            s = 1.0
        mw = o.matrix_world
        blf.size(0, 11 * s)
        cw = blf.dimensions(0, "abcdefghijklmnopqrstuvwxyz")[0] / 26.0
        lh = blf.dimensions(0, "Hg")[1]

        def project(co):
            p = location_3d_to_region_2d(region, rv3d, mw @ co)
            return None if p is None else (p.x, p.y)

        from bpy_extras.view3d_utils import region_2d_to_origin_3d
        dg = ctx.evaluated_depsgraph_get()

        def visible(co):
            """No label for a spot hidden behind the part (the dots are depth-tested already)."""
            w = mw @ co
            p = location_3d_to_region_2d(region, rv3d, w)
            if p is None:
                return False
            org = region_2d_to_origin_3d(region, rv3d, p)
            d = w - org
            dist = d.length
            if dist < 1e-9:
                return True
            hit, loc, *_r = ctx.scene.ray_cast(dg, org, d / dist, distance=dist * 1.01)
            return not hit or (loc - w).length < max(1e-4, dist * 2e-3)

        for x, y, w, h, kind, tip in label_layout(res, project, region.width, region.height, _state["max_labels"],
                                                  cw * 1.05, lh, visible):
            _chip((x, y, w, h), KINDS[kind][2], s)
            blf.color(0, 0.96, 0.97, 0.98, 1.0)
            blf.position(0, x + 8 * s, y + (h - lh) * 0.5 + 1, 0)
            blf.draw(0, tip)
        txt = f"Topology {res['grade']}  {res['score']}/100"
        blf.size(0, 13 * s)
        tw, th = blf.dimensions(0, txt)
        box = (14 * s, region.height - 46 * s, tw + 22 * s, th + 14 * s)
        g = res["grade"]
        col = (0.25, 0.8, 0.4) if g in "AB" else (1.0, 0.75, 0.2) if g == "C" else (1.0, 0.35, 0.3)
        _chip(box, col, s)
        blf.color(0, 0.97, 0.98, 0.99, 1.0)
        blf.position(0, box[0] + 11 * s, box[1] + 7 * s, 0)
        blf.draw(0, txt)
    except Exception:
        pass


def _chip(box, accent, s):
    import gpu
    from gpu_extras.batch import batch_for_shader
    x, y, w, h = box
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    sh.uniform_float("color", (0.08, 0.09, 0.11, 0.86))
    batch_for_shader(sh, 'TRI_FAN', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]}).draw(sh)
    sh.uniform_float("color", (*accent, 1.0))
    batch_for_shader(sh, 'TRI_FAN', {"pos": [(x, y), (x + 3 * s, y), (x + 3 * s, y + h), (x, y + h)]}).draw(sh)
    gpu.state.blend_set('NONE')


def overlay_on(obj, res):
    _state["obj"] = obj.name
    _state["res"] = res
    if _state["h3"] is None:
        _state["h3"] = bpy.types.SpaceView3D.draw_handler_add(_draw3d, (), 'WINDOW', 'POST_VIEW')
        _state["h2"] = bpy.types.SpaceView3D.draw_handler_add(_draw2d, (), 'WINDOW', 'POST_PIXEL')
    if _depsgraph_cb not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_depsgraph_cb)
    _redraw_all()


def overlay_off():
    if _state["h3"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_state["h3"], 'WINDOW')
        bpy.types.SpaceView3D.draw_handler_remove(_state["h2"], 'WINDOW')
    _state["h3"] = _state["h2"] = None
    _state["res"] = None
    _state["obj"] = None
    if _depsgraph_cb in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_depsgraph_cb)
    _redraw_all()


def is_on():
    return _state["h3"] is not None


def _redraw_all():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for w in wm.windows:
        for a in w.screen.areas:
            if a.type == 'VIEW_3D':
                a.tag_redraw()


def _refresh():
    """Live update (throttled): re-analyse the guided mesh after an edit."""
    _state["stale"] = False
    o = bpy.data.objects.get(_state["obj"] or "")
    if o is None or o.type != 'MESH' or not is_on():
        return None
    try:
        if len(o.data.polygons) <= 20000 or o.mode == 'EDIT':
            _state["res"] = analyze(o, subd=o.mode != 'EDIT')
    except Exception:
        pass
    _redraw_all()
    return None


@persistent
def _depsgraph_cb(scene, depsgraph):
    if not is_on() or _state["stale"]:
        return
    o = bpy.data.objects.get(_state["obj"] or "")
    if o is None:
        return
    for u in depsgraph.updates:
        idb = u.id
        hit = (isinstance(idb, bpy.types.Object) and idb.name == o.name and u.is_updated_geometry) or \
              (isinstance(idb, bpy.types.Mesh) and o.data is not None and idb.name == o.data.name)
        if hit:
            _state["stale"] = True
            bpy.app.timers.register(_refresh, first_interval=0.4)
            return


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

def _mesh(context):
    o = context.active_object
    return o if o is not None and o.type == 'MESH' else None


class MODPRO_OT_topo_guide(bpy.types.Operator):
    """Score this mesh for Subdivision (A-F) and mark what to fix in the viewport, with a short tip at each spot:
poles on curves or hard edges, triangles / n-gons on curves, hard edges without support loops, dents and pinches
after Subdivision. Click again to hide"""
    bl_idname = "modpro.topo_guide"
    bl_label = "Topology Guide"
    bl_options = {'REGISTER'}

    action: EnumProperty(name="Action", items=[('TOGGLE', "Toggle", ""), ('ON', "On", ""), ('OFF', "Off", "")],
                         default='TOGGLE', options={'SKIP_SAVE'})
    show_info: BoolProperty(name="Show Good Spots Too", default=False, options={'SKIP_SAVE'},
                            description="Also mark poles that sit well (flat panels)")

    @classmethod
    def poll(cls, context):
        return _mesh(context) is not None or is_on()

    def execute(self, context):
        o = _mesh(context)
        if self.action == 'OFF' or (self.action == 'TOGGLE' and is_on() and (o is None or _state["obj"] == o.name)):
            overlay_off()
            self.report({'INFO'}, "Topology Guide off")
            return {'FINISHED'}
        if o is None:
            return {'CANCELLED'}
        if o.mode == 'EDIT':
            o.update_from_editmode()
        res = analyze(o)
        _state["show_info"] = self.show_info
        overlay_on(o, res)
        tips = top_tips(res, 1)
        msg = f"Topology {res['grade']} ({res['score']}/100), {res['stats']['quads_pct']:.0f}% quads"
        if tips:
            msg += " · fix first: " + tips[0].split(":")[0]
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class MODPRO_OT_topo_guide_report(bpy.types.Operator):
    """The Topology Guide's report: score, what each problem means and how to fix it, with Select buttons"""
    bl_idname = "modpro.topo_guide_report"
    bl_label = "Topology Report"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        return _mesh(context) is not None

    def invoke(self, context, event):
        o = _mesh(context)
        if o.mode == 'EDIT':
            o.update_from_editmode()
        _state["report"] = analyze(o)
        return context.window_manager.invoke_popup(self, width=460)

    def execute(self, context):
        _state["report"] = analyze(_mesh(context))
        return {'FINISHED'}

    def draw(self, context):
        draw_report(self.layout, _state.get("report"))


def draw_report(lay, res):
    if not res:
        lay.label(text="No mesh")
        return
    st = res["stats"]
    lay.label(text=f"Subdivision readiness: {res['grade']}  ({res['score']}/100)",
              icon='CHECKMARK' if res["grade"] in "AB" else 'ERROR')
    row = lay.row()
    row.label(text=f"{st['faces']} faces · {st['quads_pct']:.0f}% quads")
    row.label(text=f"Hard edges held: {st['held_pct']:.0f}%")
    lay.label(text=f"Poles: {st['poles3']} three · {st['poles5']} five · {st['poles6']} six+")
    lay.separator()
    shown = 0
    for k in sorted(KINDS, key=lambda k: -KINDS[k][1]):
        n = res["counts"].get(k, 0)
        if not n or KINDS[k][1] == 0:
            continue
        box = lay.box()
        r = box.row()
        r.label(text=f"{KINDS[k][0]}: {n}", icon='DOT')
        r.operator("modpro.topo_guide_select", text="Select").kind = k
        col = box.column(align=True)
        for line in _wrap(KINDS[k][3], 70):
            col.label(text=line)
        shown += 1
    if not shown:
        lay.label(text="Nothing to fix: even quads, poles on flat areas, every hard edge held.", icon='CHECKMARK')
    lay.separator()
    col = lay.column(align=True)
    col.label(text="A good Subdivision mesh, in short:")
    for line in ("· Quads wherever it curves; tris / n-gons only on flat, held panels",
                 "· Poles on flat areas, never on a curve or on a hard edge",
                 "· Every hard edge: a support loop on each side (or a crease)",
                 "· Even spacing; the closer the support loop, the sharper the edge"):
        col.label(text=line)
    lay.operator("modpro.topo_guide", text="Hide Guide" if is_on() else "Show in Viewport").action = \
        'OFF' if is_on() else 'ON'


def _wrap(text, n):
    words, lines, cur = text.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > n:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines


class MODPRO_OT_topo_guide_select(bpy.types.Operator):
    """Select the elements with this problem (Edit Mode)"""
    bl_idname = "modpro.topo_guide_select"
    bl_label = "Select Problem"
    bl_options = {'REGISTER', 'UNDO'}

    kind: StringProperty(name="Kind", )

    @classmethod
    def poll(cls, context):
        return _mesh(context) is not None

    def execute(self, context):
        o = _mesh(context)
        if context.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        bm = bmesh.from_edit_mesh(o.data)
        res = analyze(o, bm=bm, subd=self.kind in {'DENT', 'PINCH'})
        for seq in (bm.verts, bm.edges, bm.faces):
            for x in seq:
                x.select = False
        bm.verts.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        n = 0
        kinds = set()
        if self.kind == 'NO_SUPPORT':
            for i in res.get("missing_edges", []):
                bm.edges[i].select_set(True)
                n += 1
                kinds.add('EDGE')
        else:
            for kind, _co, _tip, i, elem in res["issues"]:
                if kind != self.kind:
                    continue
                seq = {'VERT': bm.verts, 'EDGE': bm.edges, 'FACE': bm.faces}[elem]
                seq[i].select_set(True)
                kinds.add(elem)
                n += 1
        if kinds:
            context.tool_settings.mesh_select_mode = ('VERT' in kinds, 'EDGE' in kinds, 'FACE' in kinds)
        bm.select_flush_mode()
        bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)
        self.report({'INFO'}, f"{n} selected: {KINDS.get(self.kind, ('?',))[0]}")
        return {'FINISHED'}


classes = (MODPRO_OT_topo_guide, MODPRO_OT_topo_guide_report, MODPRO_OT_topo_guide_select)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    try:
        overlay_off()
    except Exception:
        pass
    if bpy.app.timers.is_registered(_refresh):            # a pending refresh must not run on a disabled add-on
        bpy.app.timers.unregister(_refresh)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
