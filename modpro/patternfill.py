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
import math

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector
from mathutils.geometry import intersect_point_tri_2d

from . import detailshapes as DS
from . import detailshapes2 as DS2
from . import hs_tools as HS

KEY = "modpro_pattern"
MAX_CELLS = 4000
MAX_POINTS = 150000
CATALOG = {**DS.C, **DS2.C2}
_FAMILIES = ("Grids", "Vents", "Sci-fi", "Details", "Fasteners", "Markings")
CATALOG = {k: v for f in _FAMILIES for k, v in CATALOG.items() if v[2] == f}
KEYS_ = list(CATALOG)
_items = []


def build_shape(key, *settings):
    return (DS2.build2 if key in DS2.C2 else DS.build)(key, *settings)


def pattern_items(self, context):
    """The catalog with a small picture of each shape."""
    from .icons import icon
    if not _items or not _items[0][3]:
        _items[:] = [(k, CATALOG[k][0], f"{CATALOG[k][2]} · {CATALOG[k][1]}", icon("pat_" + k.lower()), i)
                     for i, k in enumerate(KEYS_)]
    return _items

MODES = [
    ('AUTO', "Auto", "Hole, recess or relief: what suits the shape"),
    ('THROUGH', "Hole", "Cut all the way through"),
    ('RECESS', "Recess", "A shallow marking, not a hole"),
    ('RELIEF', "Relief", "Raised instead of cut"),
]
LAYOUTS = [
    ('AUTO', "Auto", "Fill the faces, or one shape in the middle for the shapes of the Details family"),
    ('FILL', "Fill", "Cover the selected faces"),
    ('SINGLE', "Single", "One shape, where Offset puts it"),
    ('RADIAL', "Radial", "Copies in a circle, turned to the middle"),
    ('MIRROR', "Mirror", "Two shapes, one on each side of the middle"),
]
EDGES = [
    ('AUTO', "Auto", "A fine chamfer, and none on the thin markings"),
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
                corner=0.25, width=0.28, edge='AUTO', edge_size=0.35, count=6, radius=0.3, offset_u=0.0, offset_v=0.0,
                conform=False)


def resolve(params):
    """The settings with every Auto turned into what suits the shape."""
    p = {**DEFAULTS, **params}
    _n, _t, family, _l, across, through = CATALOG[p["pattern"]]
    if p["layout"] == 'AUTO':
        p["layout"] = 'SINGLE' if (family in {"Details", "Markings"} and across == 1) or p["pattern"] in {'BOLTS4', 'FLANGE'} else 'FILL'
    if p["mode"] == 'AUTO':
        p["mode"] = 'THROUGH' if through else 'RECESS'
    if p["edge"] == 'AUTO':
        p["edge"] = 'SHARP' if family == "Markings" else 'CHAMFER'
    p["across"] = p["across"] or across
    return p


def _profile(p, pitch, depth, reg, conform, thin, wall):
    """[(height, how far the ring grows)] from top to bottom."""
    eps = pitch * 0.05
    hi, lo = (0.0, 0.0) if conform else (reg["hi"], reg["lo"])
    e = 0.0 if p["edge"] == 'SHARP' else min(p["edge_size"] * 0.07 * pitch, wall * 0.3)
    if p["mode"] != 'THROUGH':
        e = min(e, depth * 0.6)
    if p["mode"] == 'RELIEF':
        e = min(e, thin * 0.35)
    if p["edge"] == 'ROUND':
        lip = [(-e + e * math.cos(a), e - e * math.sin(a)) for a in (math.pi / 2 * k / 4 for k in range(5))]
    else:
        lip = [(0.0, e), (-e, 0.0)] if e > 0 else []
    if p["mode"] == 'RELIEF':
        return [(hi + depth + h, g - e) for h, g in lip] + ([] if lip else [(hi + depth, 0.0)]) + [(lo - eps, 0.0)]
    bottom = lo - depth if p["mode"] == 'RECESS' else reg["low"] - max(eps, abs(reg["low"]) * 0.02)
    if not lip:
        return [(hi + eps, 0.0), (bottom, 0.0)]
    # the lip crosses the surface at an angle: a ring lying exactly on it would make the boolean's faces degenerate
    (h0, g0), (h1, g1) = lip[0], lip[1]
    k = 0.15
    first = (h0 + (h0 - h1) * k, g0 + (g0 - g1) * k)
    base = 0.0 if hi - lo < 1e-9 or conform else lo
    return [(hi + eps, first[1]), (base + first[0], first[1])] + [(base + h, g) for h, g in lip[1:]] + [(bottom, 0.0)]


def _shape(bm, rings, c, x, y, n, holes=None):
    """One closed piece from its rings, top to bottom; holes: the rings of the island left standing in it."""
    def rows_of(rr):
        return [[bm.verts.new(c + x * q.x + y * q.y + n * h) for q in r] for h, r in rr]

    def skin(a, b):
        k = len(a)
        for i in range(k):
            j = (i + 1) % k
            bm.faces.new((b[i], b[j], a[j], a[i]))
    rows = rows_of(rings)
    for a, b in zip(rows, rows[1:]):
        skin(a, b)
    if holes is None:
        bm.faces.new(rows[0])
        bm.faces.new(rows[-1][::-1])
        return
    inner = rows_of(holes)
    for a, b in zip(inner, inner[1:]):
        skin(b, a)
    skin(inner[0], rows[0])
    skin(rows[-1], inner[-1])


LOOSE = {'OCTAGON', 'DIAMOND', 'DOT'}        # shapes whose pieces may be left out one by one; the others come whole or not at all


def _fits(ring, q, rot, margin, grow, inside):
    ring = ring[::max(1, len(ring) // 12)]
    mid = q + rot @ (sum(ring, Vector((0, 0))) / len(ring))
    for a in ring:
        a = q + rot @ a
        a = a + (a - mid).normalized() * (margin * 0.49 + grow) if margin else a * (1 - 1e-6) + mid * 1e-6
        if not inside(a):
            return False
    return inside(mid)


def build_mesh(reg, params, surface=None):
    """(mesh, number of shapes) or (None, why)."""
    p = resolve(params)
    c, n, u = Vector(reg["c"]), Vector(reg["n"]), Vector(reg["u"])
    u = Matrix.Rotation(p["rotation"], 3, n) @ u
    v = n.cross(u)
    flat = [[Vector(((Vector(a) - c).dot(u), (Vector(a) - c).dot(v))) for a in t] for t in reg["tris"]]
    xs, ys = [a.x for t in flat for a in t], [a.y for t in flat for a in t]
    us, vs = max(xs) - min(xs), max(ys) - min(ys)
    shift = Vector(((max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2))
    short = min(us, vs)
    # the margin is a share of a cell: solve the pitch so that Across cells + both margins fill the short side
    pitch = short / (max(p["across"], 1) + 2 * p["margin"])
    margin = p["margin"] * pitch
    depth = p["depth"] if p["depth"] > 0 else pitch * (0.08 if p["mode"] == 'RELIEF' else DS.DEPTH[CATALOG[p["pattern"]][2]])
    variants, thin, wall = build_shape(p["pattern"], p["gap"], p["width"], p["corner"])
    thin, wall = thin * pitch, wall * pitch
    off = Vector((p["offset_u"] * us, p["offset_v"] * vs))
    lay = p["layout"]
    if lay == 'FILL':
        cells = DS.lattice(CATALOG[p["pattern"]][3], (us - 2 * margin) / pitch, (vs - 2 * margin) / pitch, p["seed"])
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
    if len(spots) * max(map(len, variants)) > MAX_CELLS:
        return None, f"{len(spots) * max(map(len, variants))} shapes is too many: lower Across"
    boxes = [(t, min(a.x for a in t), max(a.x for a in t), min(a.y for a in t), max(a.y for a in t)) for t in flat]
    tol = short * 1e-5

    def inside(q):
        return any(x0 - tol <= q.x <= x1 + tol and y0 - tol <= q.y <= y1 + tol and intersect_point_tri_2d(q, *t)
                   for t, x0, x1, y0, y1 in boxes)

    # a groove around an island never goes through: the island would fall out
    prof = {(k, isl): _profile({**p, "mode": 'RECESS'} if isl and p["mode"] == 'THROUGH' else p, pitch, depth * k, reg,
                               surface is not None, thin, wall)
            for k, isl in {(w[1], len(w) > 2) for v_ in variants for w in v_}}
    grow = max(g for q in prof.values() for _h, g in q)

    def sized(ring, w):
        return [(h, [a * pitch for a in ring(g / pitch)]) for h, g in prof[(w[1], len(w) > 2)]]
    ready = [[([a * pitch for a in w[0](0.0)], sized(w[0], w), sized(w[2], w) if len(w) > 2 else None) for w in v_]
             for v_ in variants]
    points = len(spots) * max((sum(len(w[0]) * len(w[1]) for w in v_) for v_ in ready), default=0)
    if points > MAX_POINTS:
        return None, "too much detail for one cut: lower Across, or use a simpler Edge"
    bm, made = bmesh.new(), 0
    for q, turn, number in spots:
        rot = Matrix.Rotation(turn, 2)
        pieces = ready[number % len(ready)]
        if lay == 'FILL':               # a shape past the border (or in a hole of the selection) is left out
            pieces = [w for w in pieces if _fits(w[0], q, rot, margin, grow, inside)] if len(ready) == 1 and \
                p["pattern"] in LOOSE else (pieces if all(_fits(w[0], q, rot, margin, grow, inside) for w in pieces) else [])
        for ring, sizes, holes in pieces:
            mid = q + rot @ (sum(ring, Vector((0, 0))) / len(ring))
            base, nn = c + u * mid.x + v * mid.y, n
            if surface is not None:
                hit = surface.nearest(base)
                base, nn = Vector(hit[0]), Vector(hit[1]).normalized()
            x = (u - nn * u.dot(nn)).normalized()
            y = nn.cross(x)
            sizes, holes = ([(h, [q + rot @ a - mid for a in w]) for h, w in z] if z else None for z in (sizes, holes))
            _shape(bm, sizes, base, x, y, nn, holes)
            made += 1
    if not made:
        bm.free()
        return None, "No whole shape fits in the selected faces: raise Across or lower Margin"
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new("Pattern")
    bm.to_mesh(me)
    bm.free()
    return me, made


def _surface(obj, reg, conform):
    if not conform:
        return None
    from .panellines import Surface
    return Surface(bpy.context, obj)


def apply_pattern(target, reg, params, cutter=None):
    """Make (or remake) the live cutter. (cutter, message); cutter None when nothing could be made."""
    p = resolve(params)
    try:
        me, info = build_mesh(reg, p, _surface(target, reg, p["conform"]))
    except (ZeroDivisionError, ValueError):       # a shape closed up at extreme settings
        return None, "these settings close the shape: lower Spacing"
    if me is None:
        return None, info
    label = CATALOG[p["pattern"]][0]
    old_data = cutter
    op = 'UNION' if p["mode"] == 'RELIEF' else 'DIFFERENCE'
    if cutter is None:
        cutter = bpy.data.objects.new(f"Pattern {label}", me)
        for col in (target.users_collection or [bpy.context.scene.collection])[:1]:
            col.objects.link(cutter)
        cutter.matrix_world = target.matrix_world.copy()
        HS._style_cutter(cutter, target)
        HS._add_boolean(target, cutter, op)
    else:
        old, cutter.data = cutter.data, me
        if old.users == 0:
            bpy.data.meshes.remove(old)
        from .drawcut import set_operation
        set_operation(target, cutter, op)
        if all(c is not cutter for _m, c, _o in HS.cut_mods(target)):      # a duplicated pattern: it cuts too
            HS._add_boolean(target, cutter, op)
    _pick_solver(target, cutter, p["conform"] or p["pattern"] in EXACT or (p["pattern"], p["mode"]) == ('HEX', 'RELIEF'))
    cutter[KEY] = json.dumps({"p": p, "r": reg})
    if not _result_ok(target, cutter):
        if old_data is None:
            _discard(target, cutter)
            return None, "these settings break the part: lower Spacing, or pick another Edge"
        info = f"{info}, but the cut left open edges"
    return cutter, f"{label}: {info} shape{'s' if info != 1 else ''}"


# shapes whose pieces overlap on purpose (a drive deeper than its recess), and deep V shapes: Manifold leaves folded faces
EXACT = {'HANDLE', 'KEYHOLE', 'GREEBLE', 'SCALES', 'ARROWS', *DS2.DEEP2}


def _pick_solver(target, cutter, exact):
    """A pattern is many separate closed shapes: the Manifold solver cuts them many times faster than Exact. On a
    curved region it can leave slivers, and it needs a closed part: Exact there."""
    ids = {i.identifier for i in bpy.types.BooleanModifier.bl_rna.properties["solver"].enum_items}
    want = 'MANIFOLD' if "MANIFOLD" in ids and not exact and HS._is_closed(target) else 'EXACT'
    for m, c, _o in HS.cut_mods(target):
        if c is cutter:
            box = m if m.type == 'BOOLEAN' else m.node_group.nodes["Boolean"]
            box.solver = want
            if want == 'EXACT':
                HS.set_boolean_flags(m, target, cutter)


def _result_ok(target, cutter):
    """The live result is closed; when it isn't, the other solver gets a try."""
    if HS.cut_result_ok(target)[0]:
        return True
    for m, c, _o in HS.cut_mods(target):
        if c is cutter:
            box = m if m.type == 'BOOLEAN' else m.node_group.nodes["Boolean"]
            was = box.solver
            box.solver = 'MANIFOLD' if was == 'EXACT' else 'EXACT'
            HS.set_boolean_flags(m, target, cutter)
            if HS.cut_result_ok(target)[0]:
                return True
            box.solver = was
            HS.set_boolean_flags(m, target, cutter)
    return False


def _discard(target, cutter):
    for m, c, _o in list(HS.cut_mods(target)):
        if c is cutter:
            target.modifiers.remove(m)
    me = cutter.data
    bpy.data.objects.remove(cutter)
    if me.users == 0:
        bpy.data.meshes.remove(me)


def stored(cutter):
    try:
        d = json.loads(cutter.get(KEY, ""))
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
    edge_size: FloatProperty(name="Edge Size", default=0.35, min=0.02, max=1.0, subtype='FACTOR')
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
        else:
            self.across = 0
            reg = read_region(o)
            self.conform = bool(reg and is_curved(reg))
        return self.execute(context)

    def _params(self):
        return {k: getattr(self, "layout_" if k == "layout" else k) for k in DEFAULTS}

    def execute(self, context):
        o = context.active_object
        got = stored(o) if o.mode == 'OBJECT' else None
        if got and o.parent is not None and o.parent.type == 'MESH':
            cutter, msg = apply_pattern(o.parent, got[1], self._params(), cutter=o)
        else:
            reg = read_region(o)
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
        if real["mode"] != 'THROUGH':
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
