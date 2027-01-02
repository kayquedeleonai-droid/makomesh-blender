# Mako Mesh — Pattern Fill: fills the selected faces with a pattern of holes, recesses or relief, as a live cut
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Pattern Fill (Hard S): the selected faces get a pattern: one of the shapes of detailshapes.py, from plain grids
to vents, screws and sci-fi panels. The pattern is one live cutter, so the part keeps its own topology (no
loops run across the model) and Apply Cuts, Cutters and the modifier rows of the History treat it like any cut.

Sizes follow the region: "Across" is how many cells fit its short side, so the pattern always fits whole and centred,
whatever the size of the part. Every cell that would stick out of the selected faces is left out. The settings are
stored on the cutter: select it and run Pattern Fill again to change them."""
import json
import numpy as np
import math

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector
from mathutils.geometry import intersect_point_tri_2d

from . import detailshapes as DS
from . import detailshapes2 as DS2
from . import hs_tools as HS
from . import stencil as ST
from . import stencils_damage as DAMAGE
from . import stencils_mech as MECH
from . import stencils_scifi as SCIFI

KEY = "modpro_pattern"
MAX_CELLS = 4000
MAX_POINTS = 220000
STENCILS = {**SCIFI.C3, **MECH.C3, **DAMAGE.C4}            # shapes made to be placed one by one
CATALOG = {**DS.C, **DS2.C2, **STENCILS}
_FAMILIES = ("Grids", "Vents", "Sci-fi", "Triangles", "Panels", "Symbols", "Details", "Screws", "Fasteners", "Tubes",
             "Connectors", "Mechanisms", "Markings", "Wear", "Damage")
CATALOG = {k: v for f in _FAMILIES for k, v in CATALOG.items() if v[2] == f}
KEYS_ = list(CATALOG)
_items = []


def build_shape(key, *settings):
    if key.startswith("OWN_"):
        from . import ownstencils
        return ownstencils.build(key)
    make = DAMAGE.build4 if key in DAMAGE.C4 else SCIFI.build3 if key in SCIFI.C3 else MECH.build3 if key in MECH.C3 else DS2.build2 if key in DS2.C2 else DS.build
    return make(key, *settings)


_gapped = {}


def uses_gap(key):
    """Does the Spacing / Hole Size change this shape at all? (Fixed parts, like a screw head, ignore it.)"""
    if key not in _gapped:
        a, b = ([[tuple(round(x, 5) for q in w[0](0.0) for x in q) for w in v] for v in build_shape(key, g)[0]] for g in (0.3, 0.6))
        _gapped[key] = a != b
    return _gapped[key]


def pattern_items(self, context):
    """The catalog with a small picture of each shape."""
    from .icons import icon
    if not _items or not _items[0][3]:
        _items[:] = [(k, CATALOG[k][0], f"{CATALOG[k][2]} · {CATALOG[k][1]}", icon("pat_" + k.lower()), i)
                     for i, k in enumerate(KEYS_)]
    return _items

MODES = [
    ('AUTO', "Auto", "Hole, recess or relief: what suits the shape"),
    ('THROUGH', "Hole", "Open: you see the other side"),
    ('RECESS', "Sunk", "Pressed into the surface, with a floor"),
    ('RELIEF', "Raised", "The same design, standing up from the surface"),
]
LAYOUTS = [
    ('AUTO', "Auto", "Fill the faces, or one shape in the middle for the shapes of the Details family"),
    ('FILL', "Fill", "Cover the selected faces"),
    ('SINGLE', "Single", "One shape, where Offset puts it"),
    ('RADIAL', "Radial", "Copies in a circle, turned to the middle"),
    ('MIRROR', "Mirror", "Two shapes, one on each side of the middle"),
]
EDGES = [
    ('AUTO', "Auto", "A fine rounded lip, and none on the thin markings"),
    ('SHARP', "Sharp", "Straight edge"),
    ('CHAMFER', "Chamfer", "Flat chamfer around every shape"),
    ('ROUND', "Round", "Rounded lip around every shape"),
]


# ---------------------------------------------------------------- the region
def read_region(obj):
    """The selected faces (Edit Mode), or the flat top (Object Mode), as a plain dict in the part's space."""
    edit = obj.mode == 'EDIT'
    bm = bmesh.from_edit_mesh(obj.data) if edit else bmesh.new()
    if not edit:
        bm.from_mesh(obj.data)
    try:
        bm.normal_update()
        faces = [f for f in bm.faces if f.select] if edit else []
        if not edit and bm.faces:
            top = max(bm.faces, key=lambda f: (round(f.normal.z, 3), f.calc_center_median().z))
            z = top.calc_center_median().z
            tol = 1e-4 * max(max(obj.dimensions), 1e-6)
            faces = [f for f in bm.faces if f.normal.dot(top.normal) > 0.999 and
                     abs((f.calc_center_median() - top.calc_center_median()).dot(top.normal)) < tol] or [top]
            del z
        if not faces:
            return None
        n = sum((f.normal * f.calc_area() for f in faces), Vector())
        if n.length < 1e-12:
            return None
        n.normalize()
        # the pattern lines up with the region's longest edge; between equals, the level one, so it stands upright
        size = max(max(obj.dimensions), 1e-9)
        ed = max({e for f in faces for e in f.edges if sum(g in faces for g in e.link_faces) < 2} or faces[0].edges,
                 key=lambda e: (round(e.calc_length() / size, 3), 1 - abs((e.verts[1].co - e.verts[0].co).normalized().z),
                                abs((e.verts[1].co - e.verts[0].co).normalized().x)))
        u = ed.verts[1].co - ed.verts[0].co
        u -= n * u.dot(n)
        if u.length < 1e-9:
            u = n.orthogonal()
        u.normalize()
        if max(u, key=abs) < 0:
            u.negate()
        v = n.cross(u)
        sel = set(faces)
        co = [w.co for w in {w for f in faces for w in f.verts}]
        us, vs = [c.dot(u) for c in co], [c.dot(v) for c in co]
        mid = u * ((min(us) + max(us)) / 2) + v * ((min(vs) + max(vs)) / 2)
        mid += n * (sum(c.dot(n) for c in co) / len(co))
        hs = [(c - mid).dot(n) for c in co]
        low = min((w.co - mid).dot(n) for w in bm.verts)
        tris = [[list(lp.vert.co) for lp in t] for t in bm.calc_loop_triangles() if t[0].face in sel]
        return {"c": list(mid), "n": list(n), "u": list(u), "tris": tris, "hi": max(hs), "lo": min(hs), "low": low}
    finally:
        if not edit:
            bm.free()


def is_curved(reg):
    span = max((Vector(a) - Vector(reg["c"])).length for t in reg["tris"] for a in t)
    return reg["hi"] - reg["lo"] > span * 2e-3


# ---------------------------------------------------------------- the cutter
DEFAULTS = dict(pattern='DOT', layout='AUTO', mode='AUTO', across=0, seed=0, gap=0.4, depth=0.0, margin=0.3, rotation=0.0,
                corner=0.25, width=0.28, edge='AUTO', edge_size=0.25, count=6, radius=0.3, offset_u=0.0, offset_v=0.0,
                conform=False)


def resolve(params):
    """The settings with every Auto turned into what suits the shape."""
    p = {**DEFAULTS, **params}
    if p["pattern"] not in CATALOG and p.get("own"):    # a stencil of someone's own that came with this file
        from . import ownstencils
        ownstencils.put(p["own"], False)
    _n, _t, family, _l, across, through = CATALOG[p["pattern"]]
    if p["layout"] == 'AUTO':
        one = across == 1 and (family in {"Details", "Markings"} or p["pattern"] in STENCILS)
        p["layout"] = 'SINGLE' if one or p["pattern"] in {'BOLTS4', 'FLANGE'} else 'FILL'
    if p["mode"] == 'AUTO':
        p["mode"] = 'THROUGH' if through and p["layout"] != 'SINGLE' else 'RECESS'
    if p["edge"] == 'AUTO':
        p["edge"] = 'SHARP' if family == "Markings" else 'ROUND'
    p["across"] = p["across"] or across
    return p


EXACT = {'SCALES'}         # plates that nest into each other: Manifold joins their thin walls badly
LOOSE = {'ORTHOGRID', 'OCTAGON', 'DIAMOND', 'DOT'}        # shapes whose pieces may be left out one by one; the others come whole or not at all


EDGE_NAMES = (('ROUND', "Round"), ('CHAMFER', "Flat"), ('SHARP', "Sharp"))


def auto_depth(pattern, mode, cell, single=False):
    """A depth that suits a shape of this size. One stencil is a detail of the surface: it stays shallow."""
    if pattern.startswith("OWN_"):
        from . import ownstencils
        if ownstencils.depth(pattern) > 0:
            return cell * ownstencils.depth(pattern)
    d = 0.08 if mode == 'RELIEF' else DS.DEPTH.get(CATALOG[pattern][2], 0.06)
    return cell * (min(d, 0.2 if CATALOG[pattern][2] == "Vents" and pattern in SCIFI.C3 else 0.06) if single and mode != 'RELIEF' else d)


def _fits(ring, q, rot, margin, grow, inside):
    ring = ring[::max(1, len(ring) // 12)]
    mid = q + rot @ (sum(ring, Vector((0, 0))) / len(ring))
    for a in ring:
        a = q + rot @ a
        a = a + (a - mid).normalized() * (margin * 0.49 + grow) if margin else a * (1 - 1e-6) + mid * 1e-6
        if not inside(a):
            return False
    return inside(mid)


def _region_wrap(reg, surf, u, v, n, c, us, vs):
    """(Wrap, test, half sizes) for a curved region: the surface walked from its middle, and who is inside it."""
    from mathutils.bvhtree import BVHTree
    co = [Vector(a) for t in reg["tris"] for a in t]
    tree = BVHTree.FromPolygons(co, [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(len(reg["tris"]))])
    size = max(us, vs)
    tol = size * 2e-3

    def on(p):
        hit = tree.find_nearest(p)
        return hit[0] is not None and hit[3] < tol
    wr = ST.Wrap(surf, c, n, u, size * 0.9, size * 0.9, 24)
    reach = []
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        k = 0
        lim = wr.nx if dx else wr.ny
        while k < lim and on(wr.grid[(dx * (k + 1), dy * (k + 1))][0]):
            k += 1
        reach.append((k + 0.5) * wr.step)
    return wr, lambda q: on(wr.at(q.x, q.y)[0]), reach


def build_mesh(reg, params, surface=None, wrap=None, draft=False, shell=False):
    """(mesh, number of shapes) or (None, why). surface: lay the shapes on it; wrap: a ready ST.Wrap (Detail Stamp);
    draft: a light version to drag around; shell: the part is a sheet without thickness: a hole gets a rim as deep as
    Depth says, and nothing below it."""
    p = resolve(params)
    c, n, u = Vector(reg["c"]), Vector(reg["n"]), Vector(reg["u"])
    u = Matrix.Rotation(p["rotation"], 3, n) @ u
    v = n.cross(u)
    flat = [[Vector(((Vector(a) - c).dot(u), (Vector(a) - c).dot(v))) for a in t] for t in reg["tris"]]
    xs, ys = [a.x for t in flat for a in t], [a.y for t in flat for a in t]
    us, vs = max(xs) - min(xs), max(ys) - min(ys)
    shift = Vector(((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2))
    ground, within = ST.Flat(c, n, u), None
    if wrap is not None:
        ground = wrap
    elif surface is not None:
        wr, test, (e, w, t, b) = _region_wrap(reg, surface, u, v, n, c, us, vs)
        if not wr.flat():
            ground, within = wr, test
            us, vs, shift = e + w, t + b, Vector(((e - w) / 2, (t - b) / 2))
    short = min(us, vs)
    # the margin is a share of a cell: solve the pitch so that Across cells + both margins fill the short side
    pitch = short / (max(p["across"], 1) + 2 * p["margin"])
    margin = p["margin"] * pitch
    cat = CATALOG[p["pattern"]]
    depth = p["depth"] if p["depth"] > 0 else auto_depth(p["pattern"], p["mode"], pitch, "stamp" in reg)
    off = Vector((p["offset_u"] * us, p["offset_v"] * vs))
    lay = p["layout"]
    if lay == 'FILL':
        cells = DS.lattice(cat[3], (us - 2 * margin) / pitch, (vs - 2 * margin) / pitch, p["seed"])
        spots = [(shift + Vector((a, b)) * pitch, t, k) for a, b, t, k in cells]
    elif lay == 'RADIAL':
        k = max(p["count"], 1)
        spots = [(shift + off + Vector((math.cos(a), math.sin(a))) * p["radius"] * short, a - math.pi / 2, i)
                 for i, a in ((i, math.pi / 2 + math.tau * i / k) for i in range(k))]
    elif lay == 'MIRROR':
        d = Vector((p["radius"] * us, 0))
        spots = [(shift + off - d, 0.0, 0), (shift + off + d, math.pi if p["pattern"] == 'TRIANGLE' else 0.0, 0)]
    else:
        spots = [(shift + off, 0.0, p["seed"])]
    if "spots" in reg:                                 # Edge Kit, Auto Panels: the places come with the region
        pitch, lay = reg["cell"], 'GIVEN'
        margin = 0.0
        depth = p["depth"] if p["depth"] > 0 else auto_depth(p["pattern"], p["mode"], pitch, "stamp" in reg)
        spots = [(Vector(q[:2]), q[2], i) for i, q in enumerate(reg["spots"])]
    DS.DETAIL = 2 if len(spots) <= 12 and "panels" not in reg and not draft else 1           # few shapes are looked at from close by
    try:
        return _build(p, reg, spots, flat, ground, within, pitch, margin, depth, short, lay, draft, shell)
    finally:
        DS.DETAIL = 1


_thin = {}
LAST = {}           # the points of the mesh made last, as (x, y, height): the stamp slides them over a curve


def _light(key, variants, tol):
    """The same pieces without the points that nobody can see (tol in cells)."""
    if key not in _thin:
        if len(_thin) > 400:
            _thin.clear()
        _thin[key] = [[ST.thin_out([w[0](0.0)] + ([w[2](0.0)] if len(w) > 2 and w[2] is not None else []), tol) for w in v]
                      for v in variants]

    def pick(ring, ids):
        def get(g):
            r = ring(g)
            return [r[i] for i in ids]
        return get
    out = []
    for v, idv in zip(variants, _thin[key]):
        out.append([(pick(w[0], ids), w[1], *((pick(w[2], ids) if w[2] is not None else None,) if len(w) > 2 else ()), *w[3:])
                    for w, ids in zip(v, idv)])
    return out


def _dish(s):
    """The depth of a dent from its middle (s 0) to its rim (1): round in the middle, a soft edge at the rim."""
    return 0.35 * (1 - s * s) + 0.65 * (1 + math.cos(math.pi * s)) / 2


def _build(p, reg, spots, flat, ground, within, pitch, margin, depth, short, lay, draft=False, shell=False):
    many = len(spots) > 60
    if "panels" in reg:
        from .autodetail import panel_pieces
        one, thin, wall = panel_pieces(reg["panels"])
        variants = [one]
    else:
        how = (p["pattern"], p["gap"], p["width"], p["corner"])
        variants, thin, wall = build_shape(*how)
        variants = _light((*how, DS.DETAIL, draft, many), variants, (6e-3 if many else 1.2e-3) if draft else 2e-4)
    if len(spots) * max(map(len, variants)) > MAX_CELLS:
        return None, f"{len(spots) * max(map(len, variants))} shapes is too many: lower Across"
    boxes = [(t, min(a.x for a in t), max(a.x for a in t), min(a.y for a in t), max(a.y for a in t)) for t in flat]
    tol = short * 1e-5

    def inside(q):
        return any(x0 - tol <= q.x <= x1 + tol and y0 - tol <= q.y <= y1 + tol and intersect_point_tri_2d(q, *t)
                   for t, x0, x1, y0, y1 in boxes)
    inside = within or inside
    curved = ground.step is not None
    eps = pitch * 0.05
    hi, lo = (ground.sag(), 0.0) if curved else (reg["hi"], reg["lo"])
    relief, through = p["mode"] == 'RELIEF', p["mode"] == 'THROUGH'
    seg = (1 if many else 2) if draft else 4
    tall = 3 if draft else 6 if DS.DETAIL > 1 else 4          # pipes and domes: their rounding is the shape itself
    lip = 0.0 if p["edge"] == 'SHARP' else min(p["edge_size"] * min(0.05, wall * 0.45), wall * 0.48)        # in cells
    d_ = depth / pitch

    def floor_under(piece, variant):
        """Depth factor of the recess a deeper piece starts from (0: the surface)."""
        pts = piece[0](0.0)
        pts = pts[::max(1, len(pts) // 8)]
        best = 0.0
        for w in variant:
            if best < w[1] < piece[1] and not (len(w) > 3 and w[3].get("add")):
                r = w[0](0.0)
                hole = w[2](0.0) if len(w) > 2 and w[2] is not None else None
                if all(ST.inside(r, q) and not (hole and ST.inside(hole, q)) for q in pts):
                    best = w[1]
        return best

    def profile(piece, variant):
        """([(height, growth)], is the piece a hole?), heights and growth in cells."""
        k, isl, o = piece[1], len(piece) > 2 and piece[2] is not None, piece[3] if len(piece) > 3 else {}
        if o.get("add"):
            up = -2 * o["from"] * d_ if relief else 0.0          # raised: what stood on a floor stands on that plate
            rows = ST.solid_profile(o["from"] * d_ + up - (0.01 if relief else 0.0), o["to"] * d_ + up + o.get("h", 0.0), o.get("prof", 'FLAT'), o.get("w", thin),
                                    max(lip, 0.006), seg if o.get("prof", 'FLAT') == 'FLAT' else tall)
            if relief:                                          # ... and where there is no plate under it, on the part itself
                rows[-1] = (-0.05 + (lo - hi) / pitch * (not curved), rows[-1][1])
            return rows, False
        if o.get("bowl"):
            r, deep, n = o["bowl"] * 0.985, k * d_, 7 if draft else 18
            if relief:
                rows = [(hi / pitch * (not curved) + deep * _dish(s), -r * (1 - s)) for s in (j / n for j in range(n + 1))]
                return rows + [(-0.05 + (lo - hi) / pitch * (not curved), 0.0)], False
            if not through:
                base, e = 0.0 if curved else lo / pitch, 0.02 * deep         # over the rim it goes on at a slant: a clean cut
                out = e / max(deep * 1.4 / r, 1e-6)
                return [((hi + eps) / pitch, out), (base + e, out)] + [(base - deep * _dish(1 - j / n), -r * j / n) for j in range(1, n + 1)], False
        if relief:
            return ST.solid_profile(-0.05 + (lo - hi) / pitch * (not curved), hi / pitch * (not curved) + k * d_, 'FLAT', thin,
                                    lip, seg) if lip else [(hi / pitch * (not curved) + k * d_, 0.0), (-0.05 + (lo - hi) / pitch * (not curved), 0.0)], False
        k0 = floor_under(piece, variant)
        e = min(lip, (k - k0) * d_ * 0.6)
        base = (0.0 if curved else lo / pitch) - k0 * d_
        hole = through and not isl
        if hole and shell:
            return ST.cut_profile((k - k0) * d_, e, p["edge"], (hi + eps) / pitch, 0.0, seg, base), True
        fl = 0.0 if p["edge"] == 'SHARP' or lay == 'FILL' and len(spots) > 12 else min(e, (k - k0) * d_ * 0.35, thin * 0.2)
        return ST.cut_profile((k - k0) * d_, e, p["edge"], base + k0 * d_ * 0.3 if k0 else (hi + eps) / pitch, fl, seg, base,
                              (reg["low"] - max(eps, abs(reg["low"]) * 0.02)) / pitch if hole else None), hole
    # every depth is its own operand of the node, and so is every solid: what overlaps inside one operand would break it
    levels = sorted({w[1] for v_ in variants for w in v_ if not (len(w) > 3 and w[3].get("add"))})
    cuts, adds = len(levels), 0
    ready = []
    for v_ in variants:
        row, k_add = [], 0
        for w in v_:
            if through and (len(w) > 3 and w[3].get("add") or shell and floor_under(w, v_)):
                continue                # nothing stands, or starts, in the middle of a hole
            prof, hole = profile(w, v_)
            add = len(w) > 3 and w[3].get("add")
            part = cuts + k_add if add else levels.index(w[1])
            k_add += bool(add)
            sizes = [(h * pitch, [a * pitch for a in w[0](g)]) for h, g in prof]
            holes = [(h * pitch, [a * pitch for a in w[2](g)]) for h, g in prof] if len(w) > 2 and w[2] is not None else None
            many = [[(h * pitch, [a * pitch for a in f(g)]) for h, g in prof] for f in (w[3].get("holes", ()) if len(w) > 3 else ())]
            row.append(([a * pitch for a in w[0](0.0)], sizes, holes, part, hole, len(prof) if shell else max(0, len(prof) - 2), many))
        adds = max(adds, k_add)
        ready.append(row)
    if adds > ST.MAX_ADD:
        return None, "this shape has too many solids"
    points = len(spots) * max((sum(len(w[0]) * len(w[1]) for w in v_) for v_ in ready), default=0)
    if points > MAX_POINTS:
        return None, "too much detail for one cut: lower Across, or use a simpler Edge"
    grow = lip * pitch
    me, made, same = ST.Mesher(), 0, {}
    for q, turn, number in spots:
        rot = Matrix.Rotation(turn, 2)
        pieces = ready[number % len(ready)]
        if lay == 'FILL':               # a shape past the border (or in a hole of the selection) is left out
            pieces = [w for w in pieces if _fits(w[0], q, rot, margin, grow, inside)] if len(ready) == 1 and \
                p["pattern"] in LOOSE else (pieces if all(_fits(w[0], q, rot, margin, grow, inside) for w in pieces) else [])
        if not pieces:
            continue
        made += len(pieces)
        key = (number % len(ready), round(turn, 6), tuple(id(w) for w in pieces)) if not curved else len(same)
        if key in same:
            same[key][1].append(q)
        else:
            same[key] = (pieces, [q], rot)
    for pieces, where, rot in same.values():
        one = ST.Mesher() if len(where) > 1 else me
        at = Vector((0, 0)) if len(where) > 1 else where[0]
        for _ring, sizes, holes, part, hole, lips, many in pieces:
            sizes, holes = ([(h, [at + rot @ a for a in w]) for h, w in z] if z else None for z in (sizes, holes))
            one.piece(ground, sizes, part, hole, lips, holes, [[(h, [at + rot @ a for a in w]) for h, w in z] for z in many])
        if one is not me:
            me.repeat(one, [tuple(q) for q in where])
    if not made:
        return None, "No whole shape fits in the selected faces: raise Across or lower Margin"
    straight = curved and through and "stamp" in reg and not shell
    if straight:
        ground.drop = -abs(reg["low"]) * 0.5
    out = me.mesh("Pattern", ground, exact=not draft)
    LAST.update(src=me.src, drop=ground.drop if straight else None, top=hi + eps if curved and not relief else None)
    out["mk_ops"] = (cuts, adds)
    out["mk_depth"] = depth
    out["mk_low"] = max(-min((h for v_ in ready for w in v_ for h, _r in w[1]), default=0.0), depth) + pitch * 0.05
    return out, made


def _surface(obj, reg, conform):
    """The part as it is without its cuts (a shape lies on the surface, not in the holes made before)."""
    if not conform:
        return None
    from .panellines import Surface
    cuts = [m for m, _c, _o in HS.cut_mods(obj) if m.show_viewport]
    for m in cuts:
        m.show_viewport = False
    try:
        bpy.context.view_layer.update()
        return Surface(bpy.context, obj)
    finally:
        for m in cuts:
            m.show_viewport = True


def places(rep, m):
    """Where the copies of a stencil at frame m are (matrices in its own frame, the first is itself). rep: spin copies around the
    axis (o, a), and mirrored across the planes named in mirror through the middle c; all in the part's space."""
    flips = [Matrix.Identity(4)]
    c = Vector(rep.get("c", (0, 0, 0)))
    for k, name in enumerate("XYZ"):
        if name in rep.get("mirror", ""):
            s = Matrix.Diagonal([-1.0 if j == k else 1.0 for j in range(3)] + [1.0])
            s = Matrix.Translation(c) @ s @ Matrix.Translation(-c)
            flips += [s @ f for f in flips]
    n, o, a = max(1, int(rep.get("spin", 1))), Vector(rep.get("o", (0, 0, 0))), Vector(rep.get("a", (0, 0, 1)))
    turns = [Matrix.Translation(o) @ Matrix.Rotation(math.tau * k / n, 4, a) @ Matrix.Translation(-o) for k in range(n)]
    i, out, seen = m.inverted(), [], []
    for f in flips:
        for t in turns:
            x = t @ f
            at = x @ m.translation
            if all((at - q).length > 1e-5 * max(1.0, q.length) for q in seen):       # on the mirror or the axis itself: once
                seen.append(at)
                out.append(i @ x @ m)
    return out


def repeated(me, rep, m):
    """The cutter with its copies. Those that run into each other (holes that cross in the middle) are operands of their own."""
    at = places(rep, m)
    if len(at) < 2:
        return me
    from mathutils.bvhtree import BVHTree
    co, polys = [v.co.copy() for v in me.vertices], [tuple(f.vertices) for f in me.polygons]
    trees = [BVHTree.FromPolygons([x @ v for v in co], polys) for x in at]
    near = max((v.length for v in co), default=0.0) * 2
    slot, cuts, adds = [], *me["mk_ops"]
    for i, t in enumerate(trees):
        used = {slot[j] for j in range(i) if (at[i].translation - at[j].translation).length < near and trees[j].overlap(t)}
        slot.append(next(k for k in range(i + 1) if k not in used))
    sets = max(slot) + 1
    bm = bmesh.new()
    for x, k in zip(at, slot):
        one = me.copy()
        if sets > 1:
            a = one.attributes[ST.PART]
            v = np.empty(len(one.polygons), np.int32)
            a.data.foreach_get("value", v)
            a.data.foreach_set("value", np.where(v < cuts, v + cuts * k, v + cuts * (sets - 1) + adds * k).astype(np.int32))
        one.transform(x)
        if x.determinant() < 0:
            one.flip_normals()
        bm.from_mesh(one)
        bpy.data.meshes.remove(one)
    keep = {k: me[k] for k in me.keys()}
    bm.to_mesh(me)
    bm.free()
    for k, v in keep.items():
        me[k] = v
    me["mk_ops"] = (cuts * sets, adds * sets)
    me.update()
    return me


def apply_pattern(target, reg, params, cutter=None, matrix=None, wrap=None, check=True, draft=False):
    """Make (or remake) the live cutter. (cutter, message); cutter None when nothing could be made. matrix: the cutter's
    own place on the part (Detail Stamp: the region is given around its origin)."""
    p = resolve(params)
    try:
        me, info = build_mesh(reg, p, _surface(target, reg, p["conform"]) if wrap is None and matrix is None else None, wrap, draft,
                              not HS._is_closed(target))
    except (ZeroDivisionError, ValueError):       # a shape closed up at extreme settings
        return None, "these settings close the shape: lower Spacing"
    if me is None:
        return None, info
    if reg.get("repeat") and matrix is not None:
        me = repeated(me, reg["repeat"], matrix)
    if p["pattern"].startswith("OWN_"):
        from . import ownstencils
        p["own"] = {k: v for k, v in ownstencils.SHAPES[p["pattern"]].items() if k != "kept"}
    else:
        p.pop("own", None)
    tone = cutter.get("modpro_tone", 'PART') if cutter is not None else 'PART'
    if tone != 'PART':
        from .autodetail import tone_material
        me.materials.append(tone_material(tone))
    elif len(target.data.materials) and target.data.materials[0] is not None:
        me.materials.append(target.data.materials[0])       # the walls get the part's material, not a slot of their own
    label = CATALOG[p["pattern"]][0]
    fresh = cutter is None
    op = 'UNION' if p["mode"] == 'RELIEF' else 'DIFFERENCE'
    if fresh:
        cutter = bpy.data.objects.new(f"Pattern {label}", me)
        for col in (target.users_collection or [bpy.context.scene.collection])[:1]:
            col.objects.link(cutter)
        cutter.matrix_world = target.matrix_world @ matrix if matrix is not None else target.matrix_world
        HS._style_cutter(cutter, target)
    else:
        old, cutter.data = cutter.data, me
        if old.users == 0:
            bpy.data.meshes.remove(old)
    cuts, adds = me["mk_ops"]
    ST.set_modifier(target, cutter, op, cuts, adds, 'EXACT' if p["pattern"] in EXACT else 'MANIFOLD')
    cutter[KEY] = json.dumps({"p": p, "r": reg if matrix is None and "stamp" not in reg else reg})
    if check and not _result_ok(target, cutter):
        if fresh:
            _discard(target, cutter)
            return None, "these settings break the part: lower Spacing, or pick another Edge"
        return cutter, f"{label}: {info} shape{'s' if info != 1 else ''}, but the cut left open edges"
    return cutter, f"{label}: {info} shape{'s' if info != 1 else ''}"


def _result_ok(target, cutter):
    """The live result is closed; when it isn't, the Exact solver gets a try."""
    if HS.cut_result_ok(target)[0]:
        return True
    for m, c, _o in HS.cut_mods(target):
        if c is cutter and m.type == 'NODES':
            boxes = [n for n in m.node_group.nodes if n.bl_idname == 'GeometryNodeMeshBoolean']
            was = [b.solver for b in boxes]
            for b in boxes:
                b.solver = 'EXACT'
            if HS.cut_result_ok(target)[0]:
                return True
            for b, k in zip(boxes, was):
                b.solver = k
    return False


def _discard(target, cutter):
    for m, c, _o in list(HS.cut_mods(target)):
        if c is cutter:
            target.modifiers.remove(m)
    ST.tidy_normals(target)
    me = cutter.data
    bpy.data.objects.remove(cutter)
    if me.users == 0:
        bpy.data.meshes.remove(me)


def stored(cutter):
    try:
        d = json.loads(cutter.get(KEY, ""))
        if d["p"]["pattern"] not in CATALOG and d["p"].get("own"):       # someone's own stencil, that came with this file
            from . import ownstencils
            ownstencils.put(d["p"]["own"], False)
        return d["p"], d["r"]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


class MODPRO_OT_pattern_fill(bpy.types.Operator):
    """Fill the selected faces with a pattern of holes, recesses or relief: a live cut that adds no loops to the part.
    Select its cutter and run it again to change the settings"""
    bl_idname = "modpro.pattern_fill"
    bl_label = "Pattern Fill"
    bl_options = {'REGISTER', 'UNDO'}

    pattern: EnumProperty(name="Pattern", items=pattern_items)
    layout_: EnumProperty(name="Placement", items=LAYOUTS, default='AUTO')
    mode: EnumProperty(name="Mode", items=MODES, default='AUTO')
    across: IntProperty(name="Across", default=0, min=0, max=100, soft_max=30,
                        description="Cells across the short side of the region (0: a good number for the pattern)")
    gap: FloatProperty(name="Spacing", default=0.4, min=0.02, max=0.95, subtype='FACTOR')
    width: FloatProperty(name="Arm Width", default=0.28, min=0.03, max=0.8, subtype='FACTOR',
                         description="Width of slots, arms and crosses")
    corner: FloatProperty(name="Corner Round", default=0.25, min=0.0, max=1.0, subtype='FACTOR')
    depth: FloatProperty(name="Depth", default=0.0, min=0.0, subtype='DISTANCE', precision=4,
                         description="Depth of a recess, height of a relief (0: from the size of a cell)")
    margin: FloatProperty(name="Margin", default=0.3, min=0.0, max=5.0,
                          description="Clear border around the region, in cells")
    rotation: FloatProperty(name="Rotation", default=0.0, subtype='ANGLE')
    edge: EnumProperty(name="Edge", items=EDGES, default='AUTO')
    edge_size: FloatProperty(name="Bevel", default=0.25, min=0.02, max=2.0, soft_max=1.0, subtype='FACTOR')
    count: IntProperty(name="Count", default=6, min=1, max=200)
    radius: FloatProperty(name="Radius", default=0.3, min=0.0, max=2.0, description="Distance from the middle, "
                          "as a share of the region")
    offset_u: FloatProperty(name="Offset X", default=0.0, soft_min=-0.5, soft_max=0.5)
    offset_v: FloatProperty(name="Offset Y", default=0.0, soft_min=-0.5, soft_max=0.5)
    seed: IntProperty(name="Seed", default=0, min=0, description="Another mix (Greeble, Tech Blocks, Circuit, Data)")
    conform: BoolProperty(name="Follow Surface", default=False,
                          description="Turn every shape to the surface under it. Off: one straight cut")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None

    def invoke(self, context, event):
        o = context.active_object
        got = stored(o) if o.mode == 'OBJECT' else None
        if got:
            for k, v in got[0].items():
                setattr(self, "layout_" if k == "layout" else k, v)
        elif read_region(o) is not None and not self.properties.is_property_set("pattern"):
            return bpy.ops.modpro.stencil_library('INVOKE_DEFAULT', goal='FILL') and {'CANCELLED'}
        return self.execute(context)

    def _params(self):
        return {k: getattr(self, "layout_" if k == "layout" else k) for k in DEFAULTS}

    def execute(self, context):
        o = context.active_object
        got = stored(o) if o.mode == 'OBJECT' else None
        if got and o.parent is not None and o.parent.type == 'MESH':
            if "stamp" in got[1]:
                from . import detailstamp
                cutter, msg = detailstamp.rebuild(o.parent, o, **{**self._params(), "layout": 'SINGLE', "across": 1, "margin": 0.0})
            else:
                cutter, msg = apply_pattern(o.parent, got[1], self._params(), cutter=o)
        else:
            reg = read_region(o)
            if reg is not None and not self.properties.is_property_set("conform"):
                self.conform = is_curved(reg)
            if reg is None:
                self.report({'WARNING'}, "Select the faces to fill")
                return {'CANCELLED'}
            me, why = build_mesh(reg, self._params())
            if me is None:
                self.report({'WARNING'}, "Pattern Fill · " + why)
                return {'CANCELLED'}
            bpy.data.meshes.remove(me)
            if o.mode == 'EDIT':        # the result is seen whole in Object Mode
                bpy.ops.object.mode_set(mode='OBJECT')
            cutter, msg = apply_pattern(o, reg, self._params())
            if cutter is not None:
                cutter.hide_set(True)   # the design, not its wires (Cutters shows them)
        self.report({'INFO'} if cutter else {'WARNING'}, "Pattern Fill · " + msg)
        return {'FINISHED'} if cutter else {'CANCELLED'}

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.use_property_decorate = False
        lay.template_icon_view(self, "pattern", show_labels=True, scale=5.0, scale_popup=5.0)
        for k in ("pattern", "layout_", "mode"):
            lay.prop(self, k)
        real = resolve(self._params())
        col = lay.column(align=True)
        col.prop(self, "across")
        col.prop(self, "gap")
        if CATALOG[self.pattern][3] == 'MIX':
            col.prop(self, "seed")
        if self.pattern in {'SLOT', 'TRISKELE', 'CUBES', 'CROSS', 'CHEVRON', 'HERRING'}:
            col.prop(self, "width")
        if self.pattern not in {'DOT', 'SLOT', 'TRISKELE', 'CUBES'}:
            col.prop(self, "corner")
        if real["layout"] == 'FILL':
            col.prop(self, "margin")
        else:
            if real["layout"] == 'RADIAL':
                col.prop(self, "count")
            if real["layout"] != 'SINGLE':
                col.prop(self, "radius")
            col.prop(self, "offset_u")
            col.prop(self, "offset_v")
        col.prop(self, "rotation")
        col.prop(self, "depth")
        col = lay.column(align=True)
        col.prop(self, "edge")
        if real["edge"] != 'SHARP':
            col.prop(self, "edge_size")
        lay.prop(self, "conform")


def register():
    bpy.utils.register_class(MODPRO_OT_pattern_fill)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_pattern_fill)
