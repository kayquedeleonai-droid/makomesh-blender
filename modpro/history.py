# Mako Mesh — Editable History per part (steps, rebuild, manual edits)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Editable History per part.

Every geometry action becomes a step stored on the object (action + parameters +
where it was applied). Changing any step rebuilds the part from its base.

Where a step was applied is remembered two ways: by element index
(when the mesh before the step has the same element count) and by
position/direction relative to the part's bounding box (when an earlier step changed
the count). If it cannot be found, the step is marked red and skipped.

Edits made by hand enter the History on their own:
- only vertex positions moved -> a "Manual edit (position)" step
- the topology changed (delete, knife, loop cut...) -> a "Manual edit (topology)" step,
  which becomes the new base: the steps before it are locked.
"""

import base64
import json
import time
import zlib
from math import pi, radians

import bmesh
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty, FloatVectorProperty)
from mathutils import Matrix, Vector, kdtree

from . import geomops as G
from . import stepkinds as _SK   # new step kinds (Variable Bevel, Clean + Bevel, Edge Flow): fills geomops

_guard = False
TMP_NAME = "Mako_tmp"
REPLAY_HOOKS = []       # fn(part): called after a part was rebuilt (shared steps pass their values on: histx)
MENU_HOOKS = []         # fn(layout, context, part, step index): more items in the step's right-click menu
SYNC_EXTRA = []         # step properties beside the values that linked duplicates (Alt+D) keep too ("link")


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

def _step_upd(self, context):
    if _guard:
        return
    obj = self.id_data
    if isinstance(obj, bpy.types.Object):
        replay(obj, check_manual=True)


def _dist(name, default, mn=None, step=1):
    kw = dict(name=name, default=default, subtype='DISTANCE', precision=3, step=step, update=_step_upd)
    if mn is not None:
        kw['min'] = mn
    return FloatProperty(**kw)


STEP_FIELDS = {
    "amount": _dist("Distance", 0.25),
    "individual": BoolProperty(name="Individual Faces", default=False, update=_step_upd),
    "thickness": _dist("Thickness", 0.1, 1e-4),
    "depth": _dist("Depth", 0.0),
    "inset_individual": BoolProperty(name="Individual", default=False, update=_step_upd),
    "outset": BoolProperty(name="Outset", default=False, update=_step_upd),
    "inset_round": FloatProperty(name="Round Corners", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                                 update=_step_upd, description="0: straight corners. Up: the inner corners as arcs"),
    "inset_keep": BoolProperty(name="Keep Shape", default=False, update=_step_upd,
                               description="Stop before a narrow part of the shape closes"),
    "width": _dist("Size", 0.05, 1e-4),
    "segments": IntProperty(name="Segments", default=3, min=1, max=100, soft_max=24, update=_step_upd),
    "profile": FloatProperty(name="Profile", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_step_upd),
    "vertices": BoolProperty(name="Vertices Only", default=False, update=_step_upd),
    "bev_corner": EnumProperty(name="Corner", default='EVEN', update=_step_upd, items=[
        ('EVEN', "Even", "The same round everywhere, with a ball in the corner"),
        ('RUN', "Run Through", "The edges along one axis get a wide round and the others follow around it, like a machined part"),
        ('CUT', "Cut Corner", "The corner is cut flat where the rounds meet")]),
    "bev_wide": FloatProperty(name="Wide Edges", default=4.0, min=1.0, max=30.0, soft_max=12.0, update=_step_upd,
                              description="Run Through: how many times wider the round of the main edges is"),
    "bev_limit": EnumProperty(name="Limit", default='LOOPS', update=_step_upd, items=[
        ('SHAPE', "Shape", "Loops that cross a flat face make way, so only the shape itself holds the bevel"),
        ('LOOPS', "Loops", "Every loop stays, and the bevel stops where the first one is"),
        ('NONE', "None", "Nothing holds it. Around edges shorter than the bevel, faces can go over each other")]),
    "bev_held": FloatProperty(name="Held At", default=0.0, options={'HIDDEN'}),
    "bev_axis": EnumProperty(name="Wide Along", default='Z', update=_step_upd, items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")],
                             description="Run Through: the main edges are the ones along this axis"),
    "pl_width": _dist("Width", 0.03, 1e-4, 0.1),
    "pl_depth": _dist("Depth", 0.03, 1e-4, 0.1),
    "flat_plane": EnumProperty(name="Plane", default='AUTO', update=_step_upd, items=[
        ('AUTO', "Auto", "The plane the points lie closest to (for a row of points, bumps along the "
                         "surface are flattened)"),
        ('NORMAL', "Normal", "Square to the average normal: flat as seen from straight on"),
        ('X', "X", "Same X for all: flat across the world X axis"),
        ('Y', "Y", "Same Y for all: flat across the world Y axis (depth)"),
        ('Z', "Z", "Same Z for all: all at one height"),
        ('LX', "Local X", "Flat across the part's own X axis"), ('LY', "Local Y", "Flat across the part's own Y axis"),
        ('LZ', "Local Z", "Flat across the part's own Z axis"),
        ('VIEW', "View", "Flat in depth, as seen from the view it was made in: like scaling to 0 on the "
                         "depth axis")]),
    "flat_view": FloatVectorProperty(name="View Depth", size=3, default=(0.0, 0.0, 1.0), update=_step_upd),
    "flat_to": EnumProperty(name="Level", default='CENTER', update=_step_upd, items=[
        ('CENTER', "Mid", "Through the middle of the points"), ('MIN', "Min", "At the lowest point"),
        ('MAX', "Max", "At the highest point")]),
    "influence": FloatProperty(name="Influence", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                               update=_step_upd),
    "uniform": BoolProperty(name="Even Spacing", default=True, update=_step_upd),
    "circle_cuts": IntProperty(name="Extra Divisions", default=0, min=0, max=16, update=_step_upd),
    "hole_margin": _dist("Margin", 0.1, 0.0, 0.1),
    "hole_segments": IntProperty(name="Sides", default=24, min=6, max=128, soft_max=64, update=_step_upd),
    "hole_thickness": _dist("Rim", 0.05, 0.0, 0.1),
    "hole_depth": _dist("Depth", 0.2, 0.0),
    "relax_factor": FloatProperty(name="Strength", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                                  update=_step_upd),
    "relax_repeat": IntProperty(name="Iterations", default=3, min=1, max=50, update=_step_upd),
    "sub_cuts": IntProperty(name="Cuts", default=1, min=1, max=32, soft_max=10, update=_step_upd),
    "bridge_cuts": IntProperty(name="Cuts", default=0, min=0, max=32, soft_max=10, update=_step_upd),
    "bridge_smooth": FloatProperty(name="Smooth", default=0.0, min=0.0, max=3.0, soft_max=2.0, update=_step_upd,
                                   description="0 = straight bridge, 1 = flows out of both surfaces (loft), more = rounder"),
    "bridge_twist": IntProperty(name="Twist", default=0, min=-64, max=64, update=_step_upd,
                                description="Shift which vertices connect (fixes a twisted bridge)"),
    "spin_angle": FloatProperty(name="Angle", default=2 * pi, min=-2 * pi, max=2 * pi, subtype='ANGLE',
                                update=_step_upd),
    "spin_steps": IntProperty(name="Steps", default=16, min=1, max=512, soft_max=128, update=_step_upd),
    "ext_elem": EnumProperty(name="Extrude", default='AUTO', update=_step_upd, items=[
        ('AUTO', "Auto", "Faces if any are selected, else edges, else vertices"),
        ('FACE', "Faces", ""), ('EDGE', "Edges", ""), ('VERT', "Vertices", "")]),
    "ext_dir": EnumProperty(name="Direction", default='NORMAL', update=_step_upd, items=[
        ('NORMAL', "Normal", "Out from the surface"),
        ('X', "X", "Along the world X axis"), ('Y', "Y", "Along the world Y axis"),
        ('Z', "Z", "Along the world Z axis (straight up)")]),
    "spin_axis": EnumProperty(name="Axis", default='Z', update=_step_upd,
                              items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")]),
    "spin_center": FloatVectorProperty(name="Center", size=3, subtype='TRANSLATION', update=_step_upd,
                                       description="Point the axis goes through (part space)"),
    "bend_angle": FloatProperty(name="Angle", default=0.0, min=-2 * pi, max=2 * pi, subtype='ANGLE',
                                update=_step_upd, description="How far the faces fold around the edge"),
    "bend_a": FloatVectorProperty(name="Axis Start", size=3, subtype='TRANSLATION', update=_step_upd),
    "bend_b": FloatVectorProperty(name="Axis End", size=3, subtype='TRANSLATION', update=_step_upd),
    "spin_merge": BoolProperty(name="Weld Seam", default=True, update=_step_upd,
                               description="On a full turn, weld the last ring onto the first"),
    "grid_span": IntProperty(name="Side", default=0, min=0, max=64, update=_step_upd,
                             description="How many edges on one side of the grid (0 = automatic)"),
    "grid_offset": IntProperty(name="Rotate", default=0, min=0, max=256, update=_step_upd),
    "dissolve_angle": FloatProperty(name="Angle", default=radians(5), min=0.0, max=radians(180),
                                    subtype='ANGLE', update=_step_upd),
    "mark_kind": EnumProperty(name="Type", default='SHARP', update=_step_upd, items=[
        ('SHARP', "Sharp", ""), ('CREASE', "Crease", ""), ('SEAM', "Seam", ""),
        ('BEVEL_WEIGHT', "Bevel Weight", "")]),
    "mark_value": FloatProperty(name="Strength", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                                update=_step_upd),
    "mark_soft": FloatProperty(name="Softness", default=0.0, min=0.0, soft_max=1.0, subtype='DISTANCE', precision=4, update=_step_upd,
                               description="Crease: round the held edge to this radius. Live, no edges added to your "
                                           "mesh. 0 = as hard as the crease"),
    "mark_clear": BoolProperty(name="Clear", default=False, update=_step_upd),
    "sym_axis": EnumProperty(name="Axis", default='X', update=_step_upd,
                             items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")]),
    "sym_positive": BoolProperty(name="From + to -", default=True, update=_step_upd),
    "support_width": _dist("Distance", 0.04, 1e-6),
    "support_auto": BoolProperty(name="Hard Edges (auto)", default=True, update=_step_upd,
                                 description="Use every hard edge (by angle or marked sharp) instead of the selection"),
    "support_angle": FloatProperty(name="Angle", default=radians(30), min=radians(1), max=radians(180),
                                   subtype='ANGLE', update=_step_upd),
    "circ_twist": FloatProperty(name="Twist", default=0.0, min=-radians(180), max=radians(180),
                                soft_min=-radians(45), soft_max=radians(45), subtype='ANGLE', update=_step_upd,
                                description="Rotation of the circle (0 = the angle that keeps the edge flow straightest)"),
    "circ_size": FloatProperty(name="Size", default=1.0, min=0.05, max=2.0, subtype='FACTOR', update=_step_upd),
    "circ_ring": BoolProperty(name="Ring Around", default=True, update=_step_upd,
                              description="Add a ring of quads around the circle (clean topology for subdivision)"),
    "circ_ring_size": FloatProperty(name="Ring Size", default=0.3, min=0.01, max=0.9, subtype='FACTOR', update=_step_upd),
    "circ_flatten": FloatProperty(name="Flatten", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=_step_upd),
    "smooth_levels": IntProperty(name="Levels", default=2, min=1, max=5, soft_max=4, update=_step_upd,
                                 description="How many times the part is subdivided and smoothed (each level: 4× faces)"),
    "smooth_amount": FloatProperty(name="Smoothness", default=1.0, min=0.0, max=1.0, subtype='FACTOR',
                                   update=_step_upd, description="0 = only subdivide (shape kept), 1 = fully smooth"),
    "smooth_keep": BoolProperty(name="Keep Sharp Edges", default=True, update=_step_upd,
                                description="Edges marked sharp or fully creased (and open borders) stay crisp"),
    "smooth_shade": BoolProperty(name="Shade Smooth", default=True, update=_step_upd),
    "clean_dist": FloatProperty(name="Distance", default=1e-4, min=0.0, subtype='DISTANCE', precision=5,
                                update=_step_upd),
}
STEP_FIELDS.update(_SK.STEP_FIELDS)

ModProStep = type("ModProStep", (bpy.types.PropertyGroup,), {"__annotations__": dict(
    op=StringProperty(),
    name=StringProperty(name="Name"),
    enabled=BoolProperty(name="Enabled", default=True, update=_step_upd,
                         description="Toggle this step (the part is rebuilt without it)"),
    broken=BoolProperty(default=False),
    sel=StringProperty(),
    data=StringProperty(),
    mesh=PointerProperty(type=bpy.types.Mesh),
    ui_open=BoolProperty(default=False),            # its balloon is expanded
    ui_dx=FloatProperty(default=0.0),               # its balloon was dragged by the user
    ui_dy=FloatProperty(default=0.0),
    ui_pin=BoolProperty(default=False),             # docked mode: the user put this balloon somewhere else
    ui_px=FloatProperty(default=0.0),               # pinned spot: right edge / top edge distance (unscaled px)
    ui_py=FloatProperty(default=0.0),
    **STEP_FIELDS,
)})


def _active_upd(self, context):
    from . import hud
    try:
        hud.tag_redraw()
    except Exception:
        pass


class ModProHistory(bpy.types.PropertyGroup):
    steps: CollectionProperty(type=ModProStep)
    base_shift: bpy.props.FloatVectorProperty(size=3, default=(0, 0, 0))
    active: IntProperty(default=-1, min=-1, update=_active_upd)
    base_mesh: PointerProperty(type=bpy.types.Mesh)
    result_mesh: PointerProperty(type=bpy.types.Mesh)
    result_sig: StringProperty()


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

def hist(obj):
    return obj.modpro_hist


def _pack(obj_):
    return base64.b64encode(zlib.compress(json.dumps(obj_, separators=(',', ':')).encode())).decode()


def _unpack(s):
    if not s:
        return None
    return json.loads(zlib.decompress(base64.b64decode(s.encode())).decode())


_SIG_TMP = "Mako_sig_tmp"


def _attr(me, name, domain, dtype, n, width=1, prop="value"):
    """A mesh attribute as a numpy array (fast), or None when the mesh has no such attribute."""
    import numpy as np
    a = me.attributes.get(name)
    if a is None or a.domain != domain or len(a.data) != n:
        return None
    out = np.zeros(n * width, dtype)
    try:
        a.data.foreach_get(prop, out)
    except (TypeError, RuntimeError):
        return None
    return out.reshape(-1, width) if width > 1 else out


def sig_mesh(me):
    """Fingerprint of a mesh: counts, three weighted sums of the positions (linear, second moments and one that
    depends on vertex order, so a centered scale / rotate / mirror by hand is noticed) and the hand marks
    (seams, sharp edges, smooth faces, creases, bevel weights). Read through the mesh attributes (fast)."""
    import numpy as np
    nv, ne, nf = len(me.vertices), len(me.edges), len(me.polygons)
    co = _attr(me, "position", 'POINT', np.float32, nv, 3, "vector")
    if co is None:
        co = np.empty(nv * 3, np.float32)
        me.vertices.foreach_get("co", co)
    co = co.astype(np.float64).reshape(-1, 3)
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    w = (np.arange(nv) % 13 + 1).astype(np.float64)
    acc = float((x + 3.1 * y + 7.3 * z).sum())
    acc2 = float((1.7 * x * x + 2.3 * y * y + 2.9 * z * z + 1.1 * x * y + 0.7 * y * z + 0.3 * z * x).sum())
    acc3 = float((w * (x - 2.2 * y + 1.3 * z)).sum())
    out = [f"{nv}/{ne}/{nf}/{acc:.5f}/{acc2:.5f}/{acc3:.5f}"]
    # marks weighted by where they are (not by element order: two rebuilds may list edges in another order)
    ev = _attr(me, ".edge_verts", 'EDGE', np.int32, ne, 2)
    if ev is None:
        ev = np.zeros(ne * 2, np.int32)
        me.edges.foreach_get("vertices", ev)
        ev = ev.reshape(-1, 2)
    ev = ev.reshape(-1)
    mid = (co[ev[0::2]] + co[ev[1::2]]) * 0.5 if ne else np.zeros((0, 3))
    we = 7.0 + mid @ np.array([1.3, 2.1, 2.9]) if ne else np.zeros(0)
    for prop, attr in (("use_seam", "uv_seam"), ("use_edge_sharp", "sharp_edge")):
        b = np.zeros(ne, bool)
        if me.attributes.get(attr) is not None:
            got = _attr(me, attr, 'EDGE', bool, ne)
            if got is not None:
                b = got
        elif ne and attr not in ("uv_seam", "sharp_edge"):
            me.edges.foreach_get(prop, b)
        out.append(f"{int(b.sum())}:{float((we * b).sum()):.4f}")
    sf = _attr(me, "sharp_face", 'FACE', bool, nf) if me.attributes.get("sharp_face") is not None else None
    if sf is not None:
        fsm = ~sf
    elif me.attributes.get("sharp_face") is None:
        fsm = np.ones(nf, bool)           # no sharp_face attribute: every face is smooth
    else:
        fsm = np.zeros(nf, bool)
        me.polygons.foreach_get("use_smooth", fsm)
    if nf and fsm.any():
        # weighted by the place of each face's corners (sum over its loops: no face centers to compute)
        ls = np.zeros(nf, np.int32)
        me.polygons.foreach_get("loop_start", ls)
        lv = _attr(me, ".corner_vert", 'CORNER', np.int32, len(me.loops))
        if lv is None:
            lv = np.zeros(len(me.loops), np.int32)
            me.loops.foreach_get("vertex_index", lv)
        cw = co[lv] @ np.array([1.7, 2.3, 3.1])
        wf = 7.0 + np.add.reduceat(cw, ls) if len(cw) else np.zeros(nf)
    else:
        wf = np.zeros(nf)
    out.append(f"{int(fsm.sum())}:{float((wf * fsm).sum()):.4f}")
    for name in ("crease_edge", "bevel_weight_edge"):
        v = _attr(me, name, 'EDGE', np.float32, ne)
        out.append(f"{float((we * v.astype(np.float64)).sum()):.4f}" if v is not None else "0.0000")
    paint = _attr(me, "material_index", 'FACE', np.int32, nf) if nf and me.attributes.get("material_index") is not None else None
    if paint is not None and paint.any():           # faces with a material of their own, by the place of their corners
        ls = np.zeros(nf, np.int32)
        me.polygons.foreach_get("loop_start", ls)
        lv = np.zeros(len(me.loops), np.int32)
        me.loops.foreach_get("vertex_index", lv)
        out.append(f"m{float(((7.0 + np.add.reduceat(co[lv] @ np.array([1.7, 2.3, 3.1]), ls)) * paint).sum()):.4f}")
    return "/".join(out)


def sig_bm(bm):
    """Same fingerprint as sig_mesh, for a bmesh (written to a scratch mesh first: that is fast, the sums are
    done with numpy)."""
    me = bpy.data.meshes.get(_SIG_TMP)
    if me is None:
        me = bpy.data.meshes.new(_SIG_TMP)
    bm.to_mesh(me)
    s = sig_mesh(me)
    me.clear_geometry()
    return s


def _bounds(bm):
    if not len(bm.verts):
        return Vector(), Vector((1, 1, 1))
    xs = [v.co.x for v in bm.verts]
    ys = [v.co.y for v in bm.verts]
    zs = [v.co.z for v in bm.verts]
    lo = Vector((min(xs), min(ys), min(zs)))
    hi = Vector((max(xs), max(ys), max(zs)))
    size = hi - lo
    big = max(max(size), 1e-6)
    size = Vector([max(c, big * 0.05) for c in size])
    return lo, size


def _norm(co, lo, size):
    return [round((co[i] - lo[i]) / size[i], 6) for i in range(3)]


def _r(v):
    return [round(c, 6) for c in v]


def capture(bm):
    """Store where the selection is: exact position, position relative to the box, and direction.
    Everything selected is stored as one flag (a step on a whole 25k-face part stays a few bytes)."""
    n = [len(bm.verts), len(bm.edges), len(bm.faces)]
    if n[0] and all(v.select for v in bm.verts) and all(e.select for e in bm.edges) and \
            all(f.select for f in bm.faces):
        return _pack({"n": n, "all": 1, "f": [], "e": [], "v": []})
    lo, size = _bounds(bm)
    d = {"n": [len(bm.verts), len(bm.edges), len(bm.faces)], "lo": _r(lo), "size": _r(size),
         "f": [], "e": [], "v": []}
    for f in bm.faces:
        if f.select:
            c = f.calc_center_median()
            d["f"].append(_r(c) + _norm(c, lo, size) + [round(x, 5) for x in f.normal])
    for e in bm.edges:
        if e.select:
            a, b = e.verts[0].co, e.verts[1].co
            dv = (b - a).normalized()
            m = (a + b) / 2
            d["e"].append(_r(m) + _norm(m, lo, size) + [round(abs(x), 5) for x in dv])
    for v in bm.verts:
        if v.select:
            d["v"].append(_r(v.co) + _norm(v.co, lo, size))
    return _pack(d)


def _match(items, recs, key_fn, extra_fn, lo, size, normalized, tol):
    """For each record, find the nearest current element (position + direction)."""
    if not recs:
        return []
    kd = kdtree.KDTree(len(items))
    for i, x in enumerate(items):
        co = key_fn(x)
        kd.insert(Vector(_norm(co, lo, size)) if normalized else co, i)
    kd.balance()
    used, out = set(), []
    for r in recs:
        target = Vector(r[3:6]) if normalized else Vector(r[0:3])
        best, bs = None, 9e9
        for _co, i, dist in kd.find_n(target, 8):
            if i in used:
                continue
            score = dist + extra_fn(items[i], r)
            if score < bs:
                best, bs = i, score
        if best is None or bs > tol:
            return None
        used.add(best)
        out.append(items[best])
    return out


def _face_extra(f, r):
    return 0.5 * (1 - f.normal.dot(Vector(r[6:9])))


def _edge_extra(e, r):
    d = (e.verts[1].co - e.verts[0].co).normalized()
    return 0.3 * max(0.0, 1 - (abs(d.x) * r[6] + abs(d.y) * r[7] + abs(d.z) * r[8])) if d.length else 0.3


def _edge_mid(e):
    return (e.verts[0].co + e.verts[1].co) / 2


def _arrays(bm):
    """(vertex places, edge vertex indices, face centers, face normals) as numpy arrays, in the bmesh's order."""
    import numpy as np
    me = bpy.data.meshes.get(_CANON_TMP)
    if me is None:
        me = bpy.data.meshes.new(_CANON_TMP)
    bm.to_mesh(me)
    try:
        nv, ne, nf = len(me.vertices), len(me.edges), len(me.polygons)
        co = np.empty(nv * 3, np.float32)
        me.vertices.foreach_get("co", co)
        ev = np.empty(ne * 2, np.int32)
        me.edges.foreach_get("vertices", ev)
        fc = np.empty(nf * 3, np.float32)
        fn = np.empty(nf * 3, np.float32)
        if nf:
            me.polygons.foreach_get("center", fc)
            me.polygons.foreach_get("normal", fn)
        return (co.astype(np.float64).reshape(-1, 3), ev.reshape(-1, 2), fc.astype(np.float64).reshape(-1, 3),
                fn.astype(np.float64).reshape(-1, 3))
    finally:
        me.clear_geometry()


BRUTE_MAX = 3_000_000      # records x elements up to which the 8 nearest are found with numpy (no KD tree to build)


def _nearest8(P, T):
    """For each target row of T: up to 8 (index, distance) of the closest rows of P, nearest first (ties by index).
    Done with numpy in blocks: for the few records a step usually has, building a KD tree of every element in
    Python cost more than the whole search."""
    import numpy as np
    n = len(P)
    k = min(8, n)
    out = []
    blk = max(1, 400_000 // max(n, 1))
    for a in range(0, len(T), blk):
        d = ((P[None, :, :] - T[a:a + blk, None, :]) ** 2).sum(2)          # (rows, n) squared distances
        if k < n:
            part = np.argpartition(d, k - 1, axis=1)[:, :k]
        else:
            part = np.broadcast_to(np.arange(n), (len(d), n))
        pd = np.take_along_axis(d, part, 1)
        order = np.lexsort((part, pd), axis=1)
        part = np.take_along_axis(part, order, 1)
        pd = np.sqrt(np.take_along_axis(pd, order, 1))
        out.extend(zip(part.tolist(), pd.tolist()))
    return out


def _match_np(pts, recs, extra, normalized, lo, size, tol):
    """_match on numpy arrays: for each record the closest free element among its 8 nearest, by distance + extra
    (normal / direction). Returns element indices or None. Few records: a direct numpy search; many: a KD tree."""
    import numpy as np
    if not recs:
        return []
    n = len(pts)
    if not n:
        return None
    P = np.round((pts - lo) / size, 6) if normalized else pts
    if len(recs) * n <= BRUTE_MAX:
        T = np.array([r[3:6] if normalized else r[0:3] for r in recs], np.float64)
        P = np.asarray(P, np.float64)
        # only elements within tol of the records' box can be picked (score = distance + a positive extra): the
        # 8 nearest of those that could be picked are the same as among all of them
        keep = np.flatnonzero(((P >= T.min(0) - tol) & (P <= T.max(0) + tol)).all(1))
        if not len(keep):
            return None
        used, out = set(), []
        for r, (idx, dist) in zip(recs, _nearest8(P[keep], T)):
            best, bs = None, 9e9
            for i, dd in zip(keep[idx].tolist(), dist):
                if i in used:
                    continue
                score = dd + extra(i, r)
                if score < bs:
                    best, bs = i, score
            if best is None or bs > tol:
                return None
            used.add(best)
            out.append(best)
        return out
    kd = kdtree.KDTree(n)
    for i, c in enumerate(P.tolist()):
        kd.insert(c, i)
    kd.balance()
    used, out = set(), []
    for r in recs:
        target = Vector(r[3:6]) if normalized else Vector(r[0:3])
        best, bs = None, 9e9
        for _co, i, dist in kd.find_n(target, 8):
            if i in used:
                continue
            score = dist + extra(i, r)
            if score < bs:
                best, bs = i, score
        if best is None or bs > tol:
            return None
        used.add(best)
        out.append(best)
    return out


SRC, SRC_C = "mk_src", "mk_src_c"        # faces left of a face a cut went through: 1, and where its middle was


def mark_sources(bm):
    """Before a cut made in the mesh: every face remembers its middle, so a later step finds what is left of it."""
    a = bm.faces.layers.int.get(SRC) or bm.faces.layers.int.new(SRC)
    b = bm.faces.layers.float_vector.get(SRC_C) or bm.faces.layers.float_vector.new(SRC_C)
    for f in bm.faces:
        f[a] = 1
        f[b] = f.calc_center_median()


def drop_sources(bm):
    for seq, k in ((bm.faces.layers.int, SRC), (bm.faces.layers.float_vector, SRC_C)):
        lay = seq.get(k)
        if lay is not None:
            seq.remove(lay)


def _from_sources(bm, recs, tol):
    """Faces for recs (middle + normal), counting every piece a cut left of a face as that face; None when one is lost."""
    a, b = bm.faces.layers.int.get(SRC), bm.faces.layers.float_vector.get(SRC_C)
    if a is None or b is None or not recs:
        return None
    out = []
    left = [(f.index, f[b].copy(), f.normal) for f in bm.faces if f[a]]
    for r in recs:
        c, n = Vector(r[0:3]), Vector(r[6:9])
        got = [i for i, q, m in left if (q - c).length < tol and m.dot(n) > 0.999]
        if not got:
            return None
        out += got
    return out


def restore(bm, packed, out=None, need=None):
    """Select again what a step was applied to. Exact places first; when an earlier step changed the part, the
    places relative to its box, for the kind of element the step works on (need: 'FACE', 'EDGE' / 'LOOP', 'VERT'
    or None / 'ANY': faces if any were selected, else edges, else points)."""
    import numpy as np
    d = _unpack(packed)
    if d is None:
        return False
    if d.get("all"):                    # the step was made on the whole part: the whole part again
        for seq in (bm.verts, bm.edges, bm.faces):
            for x in seq:
                x.select = True
        if out is not None:
            out[:] = [list(range(len(bm.faces))), list(range(len(bm.edges))), list(range(len(bm.verts)))]
        return len(bm.verts) > 0
    for seq in (bm.verts, bm.edges, bm.faces):
        for x in seq:
            x.select = False
    co, ev, fc, fn = _arrays(bm)
    if len(co):
        lo = co.min(0)
        size = co.max(0) - lo
        big = max(float(size.max()), 1e-6)
        size = np.maximum(size, big * 0.05)
    else:
        lo, size = np.zeros(3), np.ones(3)
    em = (co[ev[:, 0]] + co[ev[:, 1]]) / 2 if len(ev) else np.zeros((0, 3))
    edir = co[ev[:, 1]] - co[ev[:, 0]] if len(ev) else np.zeros((0, 3))
    elen = np.sqrt((edir ** 2).sum(1)) if len(ev) else np.zeros(0)

    eu = np.abs(edir) / np.maximum(elen, 1e-30)[:, None] if len(ev) else np.zeros((0, 3))

    def face_extra(i, r):                  # read element by element: only the few candidates are looked at
        n = fn[i]
        return 0.5 * (1 - (float(n[0]) * r[6] + float(n[1]) * r[7] + float(n[2]) * r[8]))

    def edge_extra(i, r):
        if elen[i] <= 0:
            return 0.3
        u = eu[i]
        return 0.3 * max(0.0, 1 - (float(u[0]) * r[6] + float(u[1]) * r[7] + float(u[2]) * r[8]))

    diag = max(float(np.sqrt((size ** 2).sum())), 1e-6)
    tight = diag * 1e-4
    # the kind of element the step works on, for the relative pass: an edge step whose edges happened to close
    # a face was found back by that face alone (its other edges were lost: a Bevel on 35 edges came back on 13)
    # (the faces alone are still tried when its own elements can't all be found)
    usual = "f" if d["f"] else ("e" if d["e"] else "v")
    mains = [usual]
    if need == 'EDGE' and d["e"] and usual != "e":
        mains = ["e", usual]
    elif need == 'VERT' and d["v"] and usual != "v":
        mains = ["v", usual]
    sel = None
    flush = sel_rel = False
    passes = [(False, None)] + [(True, m) for m in mains]
    for (normalized, main), (tf, te, tv) in zip(passes, [(tight, tight, tight)] + [(0.35, 0.3, 0.2)] * len(mains)):
        # exact position: restore everything (marked faces, edges and vertices)
        # relative position: only the main one (what the step uses)
        faces = _match_np(fc, d["f"], face_extra, normalized, lo, size, tf) \
            if (not normalized or main == "f") else []
        if faces is None:
            continue
        edges = _match_np(em, d["e"], edge_extra, normalized, lo, size, te) \
            if (not normalized or main == "e") else []
        if edges is None:
            continue
        verts = _match_np(co, d["v"], lambda i, r: 0.0, normalized, lo, size, tv) \
            if (not normalized or main == "v") else []
        if verts is None:
            continue
        sel = (faces, edges, verts)
        flush = normalized and main == "e" and bool(d["f"])
        sel_rel = normalized
        break
    if (sel is None or flush or sel_rel) and d["f"] and need in {None, 'FACE', 'ANY'}:
        bm.faces.index_update()
        got = _from_sources(bm, d["f"], tight)
        if got:
            sel, flush = (got, [], []), False
    if sel is None:
        return False
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    if flush:
        # the faces those edges close were selected too (edge select mode flushes up): select them again
        es = {bm.edges[i] for i in sel[1]}
        sel = ([i for i, f in enumerate(bm.faces) if all(e in es for e in f.edges)], sel[1], sel[2])
    if out is not None:
        out[:] = [list(sel[0]), list(sel[1]), list(sel[2])]
    return _select_idx(bm, *sel, clear=False)         # everything was deselected above


def _select_idx(bm, fi, ei, vi, clear=True):
    if clear:
        for seq in (bm.verts, bm.edges, bm.faces):
            for x in seq:
                x.select = False
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    faces = [bm.faces[i] for i in fi]
    edges = [bm.edges[i] for i in ei]
    verts = [bm.verts[i] for i in vi]
    for v in verts:
        v.select = True
    for e in edges:
        e.select = True
    for f in faces:
        f.select = True
    if not verts:
        for f in faces:
            f.select_set(True)
        for e in edges:
            e.select_set(True)
    return True


# ---------------------------------------------------------------------------
# Rebuild
# ---------------------------------------------------------------------------

def last_checkpoint(h):
    idx = -1
    for i, st in enumerate(h.steps):
        if st.enabled and st.op == 'CHECKPOINT' and st.mesh is not None:
            idx = i
    return idx


def _is_shape(obj):
    sh = getattr(obj, "modpro_shape", None)
    return obj.type == 'MESH' and sh is not None and sh.is_shape and obj.get("modpro_shape_target") is None


def _base_bm(obj):
    from . import props
    h = hist(obj)
    bm = bmesh.new()
    if h.base_mesh is not None:
        bm.from_mesh(h.base_mesh)
    elif _is_shape(obj):                # a drawn shape: its outline is the procedural base
        from . import shape
        if not shape.build(bm, obj.modpro_shape):
            bm.free()
            return None
    else:
        s = obj.modpro
        data = props.mesh_data(obj) if s.kind in props.MESH_KINDS else None
        if data is None:
            bm.free()
            return None
        props.fill_bm(bm, data, s.smooth)
    shift = Vector(h.base_shift)
    if shift.length > 0:
        bmesh.ops.translate(bm, verts=bm.verts, vec=shift)
    return bm


# The per-step cache: the part as it is just before step i, for every step a rebuild went through, keyed by
# everything that made it (the start of the History and every earlier step's values), least recently used first.
# (part pointer, key) -> Snap. A rebuild starts from the latest state it finds, so changing any step only runs
# that step and the ones after it; going back to values seen before (undo a drag, the timeline, the ghost
# preview, turning a step off and on) costs almost nothing.
from collections import OrderedDict

_prefix = OrderedDict()
SNAP_BUDGET_MB = 256            # estimated memory the cache may hold (oldest states go first)
SNAP_MAX_VERTS = 200000         # heavier parts are not cached
SNAP_DENSE_MB = 1.0             # parts lighter than this keep the state before every step
SNAP_SPARSE_N = 6               # heavier ones: about this many states along the History (+ the picked step's)
_snap_used = [0.0]              # estimated MB held now
_fx_ran = {}                    # part -> {step index: key through it} of the last full run of steps with effects
rollback = {}                   # part -> (step index, time): while a value is dragged on a heavy part, the part
                                # shows only up to that step (the later ones are rebuilt once, on release; a
                                # rollback left behind for 10 s by a drag that never ended is ignored)
stats = {"hit": 0, "miss": 0, "steps_run": 0, "resumed_at": -1}

# steps whose result is the mesh only: anything else (modifiers they set on the part: Sharpen, Variable Bevel,
# Clean + Bevel, Boolean Cleanup, a kind added later) is only skipped by the cache when it last ran with the
# same earlier steps and values (else its modifiers could be left as another value made them)
PURE_OPS = {'MOVE', 'CHECKPOINT', 'EXTRUDE', 'INSET', 'SMART_INSET', 'BEVEL', 'PANEL_LINE', 'CIRCLE', 'HOLE',
            'FLATTEN', 'STRAIGHTEN', 'RELAX', 'SUBDIVIDE', 'MERGE', 'BRIDGE', 'GRID_FILL', 'FILL', 'DISSOLVE',
            'QUADS', 'MARK', 'SYMMETRIZE', 'CLEANUP', 'SUPPORT', 'CIRCULARIZE', 'SPIN', 'BEND', 'SMOOTH_SUB',
            'EDGE_FLOW', 'MM_WIDTH', 'MM_FILLET', 'MM_CHAMFER', 'MM_UNCHAMFER', 'BLEND_UNION', 'CUT', 'STENCIL', 'GRID', 'PLATE'}


class _Snap:
    __slots__ = ("i", "bm", "det", "sel", "flags", "mb")

    def __init__(self, i, bm, det, flags):
        self.i, self.bm, self.det, self.sel, self.flags = i, bm, det, None, flags
        # ~ bytes of a BMesh copy (measured: 5.4 MB for 5.4k faces with a UV map): points 120, edges 150, faces
        # 130, corners (about 2 per edge) 110
        self.mb = (len(bm.verts) * 120 + len(bm.edges) * 370 + len(bm.faces) * 130) / 1e6


def _snap_put(ptr, key, snap):
    k = (ptr, key)
    old = _prefix.pop(k, None)
    if old is not None:
        _snap_used[0] -= old.mb
        if old.bm is not snap.bm:
            old.bm.free()
    if snap.mb > SNAP_BUDGET_MB / 4:
        return None                     # too big to keep: the caller frees it
    _prefix[k] = snap
    _snap_used[0] += snap.mb
    while _snap_used[0] > SNAP_BUDGET_MB and len(_prefix) > 1:
        _k, old = _prefix.popitem(last=False)
        _snap_used[0] -= old.mb
        old.bm.free()
    return snap


def _snap_get(ptr, key):
    snap = _prefix.get((ptr, key))
    if snap is not None:
        _prefix.move_to_end((ptr, key))
    return snap


def cache_info():
    """(states held, estimated MB) of the per-step cache."""
    return len(_prefix), round(max(_snap_used[0], 0.0), 1)
_failed = {}        # part -> {step index}: skipped steps whose elements were found but the action failed there


def _set_failed(obj, i, failed):
    try:
        k = obj.as_pointer()
    except ReferenceError:
        return
    s = _failed.get(k)
    if failed:
        _failed.setdefault(k, set()).add(i)
    elif s is not None:
        s.discard(i)


def failed_there(h, index):
    """True when skipped step index was found but its action didn't work there (vs. not found at all)."""
    try:
        return index in _failed.get(h.id_data.as_pointer(), ())
    except (AttributeError, ReferenceError):
        return False


def broken_word(h, index):
    """The tag of a skipped step: 'not found' or 'failed'."""
    return "failed" if failed_there(h, index) else "not found"


def _step_key(st):
    vals = [st.op, st.enabled, st.sel, st.data, st.mesh.name if st.mesh is not None else ""]
    for k in STEP_FIELDS:
        v = getattr(st, k)
        vals.append(tuple(v) if not isinstance(v, (str, int, float, bool)) else v)
    return hash(tuple(vals))


def clear_cache(obj=None):
    ptr = obj.as_pointer() if obj is not None else None
    for k in [k for k in _prefix if ptr is None or k[0] == ptr]:
        c = _prefix.pop(k)
        _snap_used[0] -= c.mb
        c.bm.free()
    if ptr is None:
        _fx_ran.clear()
        rollback.clear()
        _snap_used[0] = 0.0
    else:
        _fx_ran.pop(ptr, None)


def _start_key(obj, h, ck):
    """What the start of a rebuild depends on, without building it (a hash of the base / manual edit mesh, or the
    procedural part's settings), plus the part's rotation / scale (steps along a world axis use it)."""
    if ck >= 0:
        me = h.steps[ck].mesh
        k = ("ck", ck, me.name, sig_mesh(me))
    elif h.base_mesh is not None:
        k = ("base", sig_mesh(h.base_mesh), tuple(round(c, 7) for c in h.base_shift))
    else:
        k = base_key(obj)
    m = obj.matrix_world.to_3x3()
    return (k, tuple(round(c, 6) for row in m for c in row))


_STRIP_STEPS = {'MM_WIDTH', 'MM_FILLET', 'MM_CHAMFER', 'MM_UNCHAMFER'}    # To Fillet / To Chamfer / Unchamfer / Strip Width

# steps that only move points or set marks / weights: the order of the elements stays as it was
_KEEPS_ORDER = {'MOVE', 'MARK', 'FLATTEN', 'STRAIGHTEN', 'RELAX', 'EDGE_FLOW', 'BEND', 'VBEVEL', 'SHARP_CLEAR'}
_CANON_TMP = "Mako_order_tmp"


ORD = "mako_ord"         # a step's input elements, numbered (int layers that live only during a rebuild)
ORDS = ("mako_ord", "mako_ord_e", "mako_ord_f")     # one name per domain (mesh attribute names are unique)


def _ord_layers(bm, make=True):
    out = []
    for seq, name in zip((bm.verts, bm.edges, bm.faces), ORDS):
        lay = seq.layers.int.get(name)
        if lay is None and make:
            lay = seq.layers.int.new(name)
        out.append(lay)
    return out


def number_elements(bm):
    """Number every element 1..n (in its order) before a step that changes the topology."""
    lv, le, lf = _ord_layers(bm)
    for lay, seq in ((lv, bm.verts), (le, bm.edges), (lf, bm.faces)):
        for i, x in enumerate(seq, 1):
            x[lay] = i


def drop_numbers(bm):
    for seq, name in zip((bm.verts, bm.edges, bm.faces), ORDS):
        lay = seq.layers.int.get(name)
        if lay is not None:
            seq.layers.int.remove(lay)


def canonical_order(bm):
    """After a step that changed the topology: elements that were there before keep their order, the new ones
    (Blender's operators list them in memory order, which changes from one run to the next) go next to the
    element they came from, ordered by place; brand-new ones go last, by place. So every later step sees the same
    mesh in the same order on every rebuild (else a dissolve, a bevel, a merge, UVs could come out another way)."""
    import numpy as np
    if bm.verts.layers.int.get(ORD) is None:
        return
    me = bpy.data.meshes.get(_CANON_TMP)
    if me is None:
        me = bpy.data.meshes.new(_CANON_TMP)
    bm.verts.index_update()
    bm.edges.index_update()
    bm.faces.index_update()
    bm.to_mesh(me)
    try:
        nv, ne, nf = len(me.vertices), len(me.edges), len(me.polygons)
        if nv != len(bm.verts) or ne != len(bm.edges) or nf != len(bm.faces):
            return
        co = _attr(me, "position", 'POINT', np.float32, nv, 3, "vector")
        if co is None:
            co = np.empty(nv * 3, np.float32)
            me.vertices.foreach_get("co", co)
        co = co.astype(np.float64).reshape(-1, 3)
        ev = np.empty(ne * 2, np.int32)
        me.edges.foreach_get("vertices", ev)
        ev = ev.reshape(-1, 2)

        def ids(domain, n):
            a = _attr(me, ORDS[('POINT', 'EDGE', 'FACE').index(domain)], domain, np.int32, n)
            if a is None:
                return np.zeros(n, np.int64)
            a = a.astype(np.int64)
            a[a <= 0] = 1 << 40                  # brand-new: after everything that was there
            return a

        def apply(seq, order):
            n = len(order)
            if n and (order != np.arange(n)).any():
                rank = np.empty(n, np.int64)
                rank[order] = np.arange(n)
                rk = rank.tolist()
                seq.sort(key=lambda x: rk[x.index])

        q = np.round(co * 1e4)
        nb = np.zeros((nv, 3))
        deg = np.zeros(nv)
        if ne:                              # (bincount: the same sums as np.add.at, ten times faster)
            both = np.concatenate((ev[:, 0], ev[:, 1]))
            other = np.concatenate((co[ev[:, 1]], co[ev[:, 0]]))
            for c in range(3):
                nb[:, c] = np.bincount(both, other[:, c], nv)
            deg = np.bincount(both, None, nv).astype(np.float64)
        nbq = np.round(nb / np.maximum(deg, 1)[:, None] * 1e4)
        vo = np.lexsort((nbq[:, 2], nbq[:, 1], nbq[:, 0], deg, q[:, 2], q[:, 1], q[:, 0], ids('POINT', nv)))
        vrank = np.empty(nv, np.int64)
        vrank[vo] = np.arange(nv)
        if ne:
            er = vrank[ev]
            eo = np.lexsort((er.max(1), er.min(1), ids('EDGE', ne)))
        if nf:
            tot = np.empty(nf, np.int32)
            me.polygons.foreach_get("loop_total", tot)
            st = np.empty(nf, np.int32)
            me.polygons.foreach_get("loop_start", st)
            lv = _attr(me, ".corner_vert", 'CORNER', np.int32, len(me.loops))
            if lv is None:
                lv = np.empty(len(me.loops), np.int32)
                me.loops.foreach_get("vertex_index", lv)
            lr = vrank[lv]
            fo = np.lexsort((np.add.reduceat(lr, st), tot, np.maximum.reduceat(lr, st), np.minimum.reduceat(lr, st),
                             ids('FACE', nf)))
        apply(bm.verts, vo)
        if ne:
            apply(bm.edges, eo)
        if nf:
            apply(bm.faces, fo)
        if ne:
            # the way each edge runs (its first / second vertex) is also memory order after some operators
            # (Extrude): the lower-numbered vertex goes first, else a later Bevel / Support can pick other faces'
            # smooth flags or come out another way on a rebuild
            er = vrank[ev]
            if (er[:, 0] > er[:, 1]).any():
                bm.verts.index_update()
                bm.edges.index_update()
                bm.faces.index_update()
                bm.to_mesh(me)
                ev2 = np.empty(ne * 2, np.int32)
                me.edges.foreach_get("vertices", ev2)
                ev2 = ev2.reshape(-1, 2)
                ev2.sort(axis=1)
                me.edges.foreach_set("vertices", ev2.ravel())
                bm.clear()
                bm.from_mesh(me)
    finally:
        me.clear_geometry()


def replay_to_bm(obj, upto=None):
    """Rebuild the part from its base (or the last manual topology edit). It starts from the latest state of the
    per-step cache that still holds (the start mesh and every earlier step's values unchanged), so only the steps
    after it run. upto: stop after that many steps (the ghost preview, the timeline, Bake up to Here)."""
    h = hist(obj)
    ptr = obj.as_pointer()
    ck = last_checkpoint(h)
    begin = ck + 1 if ck >= 0 else 0
    end = len(h.steps) if upto is None else min(upto, len(h.steps))
    rb = rollback.get(ptr) if upto is None else None
    if rb is not None and begin <= rb[0] < end and time.time() - rb[1] < 10.0:
        end = rb[0] + 1                 # a value dragged on a heavy part: up to that step only, for now
    keys = []                           # keys[i - begin]: everything up to and with step i
    run = hash(("mako", _start_key(obj, h, ck), begin))
    for i in range(begin, end):
        run = hash((run, _step_key(h.steps[i])))
        keys.append(run)
    small = True
    bm, start, cur = None, begin, None
    fx = _fx_ran.get(ptr, {})
    if begin < end:
        # the latest cached state (just before step i) that still holds; steps with effects outside the mesh
        # are only skipped if they last ran with these very values (else start before them)
        lim = end
        for j in range(begin, end):
            st = h.steps[j]
            if st.enabled and st.op not in PURE_OPS and fx.get(j) != keys[j - begin]:
                lim = j
                break
        for i in range(lim, begin, -1):
            c = _snap_get(ptr, keys[i - begin - 1])
            if c is not None and c.i == i and (c.det or i == end):
                cur = c
                start = i
                bm = c.bm.copy()        # the base is not even built: the cached part replaces it
                for j, (b, f) in zip(range(begin, i), c.flags):
                    if h.steps[j].broken != b:
                        h.steps[j].broken = b
                    _set_failed(obj, j, f)
                break
    stats["resumed_at"] = start if cur is not None else -1
    stats["hit" if cur is not None else "miss"] += 1
    if bm is None:
        if ck >= 0:
            bm = bmesh.new()
            bm.from_mesh(h.steps[ck].mesh)
        else:
            bm = _base_bm(obj)
            if bm is None:
                return None
    small = len(bm.verts) <= SNAP_MAX_VERTS
    # a light part keeps the state before every step; a heavy one (> SNAP_DENSE_MB a state) one every few steps,
    # the picked step's and the finished part: a few edits' worth of states fit in the budget instead of one
    dense = (len(bm.verts) * 120 + len(bm.edges) * 370 + len(bm.faces) * 130) / 1e6 <= SNAP_DENSE_MB
    every = 1 if dense else max(2, -(-(end - begin) // SNAP_SPARSE_N))
    det = True                      # the elements are in an order that depends only on the History
    last_on = max((i for i in range(start, end) if h.steps[i].enabled and h.steps[i].op != 'CHECKPOINT'),
                  default=-1)
    act = h.active
    failed = _failed.get(ptr, set())
    for i in range(start, end):
        st = h.steps[i]
        on = st.enabled and st.op != 'CHECKPOINT'
        sort = not det and (on or i == act)
        if sort:
            canonical_order(bm)         # every step starts from the same mesh in the same order on every rebuild
            drop_numbers(bm)
            det = True
        if i > start:
            nb = bm.copy()              # packed copy: elements in a fixed order, the links around each element
            # rebuilt in that order (a sort in place keeps the old ones, and a step's deletions leave holes the next
            # step would refill in another order): a rebuild from the cache and a full one run every step on the
            # same mesh. The state it was copied from is kept as the cache's state before step i.
            cur = None
            if small and det and i > begin and (dense or i == act or (i - begin) % every == 0):
                flags = tuple((h.steps[j].broken, j in failed) for j in range(begin, i))
                cur = _snap_put(ptr, keys[i - begin - 1], _Snap(i, bm, det, flags))
            if cur is None:
                bm.free()
            bm = nb
        elif sort:
            nb = bm.copy()
            bm.free()
            bm = nb
        if not on:
            continue
        ok = False
        found = True
        if st.op not in _KEEPS_ORDER and (i < last_on or act > i):
            number_elements(bm)         # its input numbered: what was there keeps its order afterwards
        bm.normal_update()          # a step before may leave new faces without normals (garbage, not zero):
        try:                        # every step starts from true normals, so a rebuild always gives the same part
            stats["steps_run"] += 1
            if st.op == 'MOVE':
                ok = _apply_moves(bm, _unpack(st.data) or {"m": []}, st.influence)
            else:
                G.ensure_layers(bm, st)     # layers first: a new layer invalidates element references
                if G.NEEDS.get(st.op) is None or (st.op == 'SUPPORT' and st.support_auto):
                    if st.op in _STRIP_STEPS and '"seeds"' not in (st.data or ""):
                        # a strip step without its own record of the strip (made on a mesh with shape keys,
                        # or by an older version) works on the selection: its own, not the one the step
                        # before it left
                        found = restore(bm, st.sel, None, 'FACE')
                    ok = G.apply(st.op, bm, st) if found else False
                else:
                    if cur is not None and cur.sel is not None and cur.sel[0] == st.sel:
                        found = _select_idx(bm, *cur.sel[1])
                    else:
                        got = []
                        found = restore(bm, st.sel, got, G.NEEDS.get(st.op))
                        if found and cur is not None:
                            cur.sel = (st.sel, got)     # dragging this step's value: found once
                    if found:
                        ok = G.apply(st.op, bm, st)
        except Exception as e:  # a broken step never takes the part down
            print("Mako history:", st.name, e)
            ok = False
        if st.op not in _KEEPS_ORDER:
            det = False
        if upto is None and st.op not in PURE_OPS:
            _fx_ran.setdefault(ptr, {})[i] = keys[i - begin]
        _set_failed(obj, i, not ok and found and st.op != 'MOVE')
        failed = _failed.get(ptr, set())
        if st.broken != (not ok):
            st.broken = not ok
    drop_numbers(bm)
    drop_sources(bm)
    bm.normal_update()
    if small and end - start > 1 and end > begin:
        # the finished part too: values seen before (a drag back, undo + redo, the timeline's last frame) are free
        # (not after a single step: that one is cheap to run again, and dragging the last step stays light)
        old = _prefix.get((ptr, keys[end - begin - 1]))
        if old is None or not old.det:
            flags = tuple((h.steps[j].broken, j in failed) for j in range(begin, end))
            snap = _Snap(end, bm.copy(), det, flags)
            if _snap_put(ptr, keys[end - begin - 1], snap) is None:
                snap.bm.free()
    return bm


MARK_LAYERS = ("crease_edge", "bevel_weight_edge")


def _apply_moves(bm, data, influence):
    moves = data.get("m", [])
    ok = True
    if data.get("x"):
        m = Matrix([data["x"][k:k + 4] for k in range(0, 16, 4)])
        bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
        if m.to_3x3().determinant() < 0:
            bmesh.ops.reverse_faces(bm, faces=bm.faces)
    if moves:
        ok = _apply_positions(bm, moves, influence)
    if data.get("k") or data.get("s") or data.get("p"):
        ok = _apply_marks(bm, data.get("k", []), data.get("s", []), data.get("p", [])) and ok
    return ok


def _apply_positions(bm, moves, influence):
    lo, size = _bounds(bm)
    diag = max(size.length, 1e-6)
    kd = kdtree.KDTree(len(bm.verts))
    verts = list(bm.verts)
    for i, v in enumerate(verts):
        kd.insert(v.co, i)
    kd.balance()
    kdn = None
    targets = []
    for m in moves:
        co, i, dist = kd.find(Vector(m[0:3]))
        if dist > diag * 1e-4:
            if kdn is None:
                kdn = kdtree.KDTree(len(verts))
                for j, v in enumerate(verts):
                    kdn.insert(Vector(_norm(v.co, lo, size)), j)
                kdn.balance()
            co, i, dist = kdn.find(Vector(m[3:6]))
            if dist > 0.15:
                return False
        targets.append((verts[i], Vector(m[6:9])))
    for v, dv in targets:
        v.co += dv * influence
    return True


def _apply_marks(bm, erecs, frecs, paint=()):
    """Seams / sharp / crease / bevel weight on edges and smooth shading on faces, set by hand (found like a
    step's selection: exact place first, then the place relative to the part's box)."""
    lays = {}
    if erecs:
        for n in MARK_LAYERS:                  # layers first: a new layer invalidates element references
            lays[n] = bm.edges.layers.float.get(n) or bm.edges.layers.float.new(n)
    lo, size = _bounds(bm)
    tight = max(size.length, 1e-6) * 1e-4
    ok = True
    for recs, items, key, extra, tols in ((erecs, list(bm.edges), _edge_mid, _edge_extra, (tight, 0.3)),
                                          (paint, list(bm.faces), lambda f: f.calc_center_median(), _face_extra, (tight, 0.35)),
                                          (frecs, list(bm.faces), lambda f: f.calc_center_median(), _face_extra,
                                           (tight, 0.35))):
        if not recs:
            continue
        got = _match(items, recs, key, extra, lo, size, False, tols[0])
        if got is None:
            got = _match(items, recs, key, extra, lo, size, True, tols[1])
        if got is None:
            ok = False
            continue
        for x, r in zip(got, recs):
            if recs is erecs:
                x.smooth = bool(r[9])
                x.seam = bool(r[10])
                x[lays["crease_edge"]] = r[11]
                x[lays["bevel_weight_edge"]] = r[12]
            elif recs is paint:
                x.material_index = r[9]
            else:
                x.smooth = bool(r[9])
    return ok


def _edge_marks(e, cl, bl):
    return (int(e.smooth), int(e.seam), round(e[cl], 4) if cl is not None else 0.0,
            round(e[bl], 4) if bl is not None else 0.0)


def _diff_marks(expected, cur):
    """Edges / faces whose hand marks differ (same topology). Records in the current positions."""
    lo, size = _bounds(cur)
    ek = {frozenset(v.index for v in e.verts): e for e in expected.edges}
    ecl, ebl = (expected.edges.layers.float.get(n) for n in MARK_LAYERS)
    ccl, cbl = (cur.edges.layers.float.get(n) for n in MARK_LAYERS)
    erecs = []
    for e in cur.edges:
        x = ek.get(frozenset(v.index for v in e.verts))
        if x is None:
            continue
        now = _edge_marks(e, ccl, cbl)
        if now != _edge_marks(x, ecl, ebl):
            a, b = e.verts[0].co, e.verts[1].co
            dv = (b - a).normalized()
            m = (a + b) / 2
            erecs.append(_r(m) + _norm(m, lo, size) + [round(abs(c), 5) for c in dv] + list(now))
    fk = {frozenset(v.index for v in f.verts): f for f in expected.faces}
    frecs, paint = [], []
    for f in cur.faces:
        x = fk.get(frozenset(v.index for v in f.verts))
        if x is not None and x.smooth != f.smooth:
            c = f.calc_center_median()
            frecs.append(_r(c) + _norm(c, lo, size) + [round(n, 5) for n in f.normal] + [int(f.smooth)])
        if x is not None and x.material_index != f.material_index:
            c = f.calc_center_median()
            paint.append(_r(c) + _norm(c, lo, size) + [round(n, 5) for n in f.normal] + [f.material_index])
    return erecs, frecs, paint


def _tmp_mesh():
    me = bpy.data.meshes.get(TMP_NAME)
    if me is None:
        me = bpy.data.meshes.new(TMP_NAME)
    return me


def write_bm(obj, bm):
    if "_mk_made" in obj.data:
        del obj.data["_mk_made"]        # written by Mako, not edited by hand (see props.still_generated)
    if len(obj.modpro_creases.sets):
        from . import crease
        crease.reapply_bm(obj, bm)      # crease sets come back on every rebuilt mesh
    from . import crease as _cr
    soft = _cr.hold(bm)                 # Softness of creases: what the live rounding reads
    me = obj.data
    if obj.mode == 'EDIT':
        bm.select_flush(True)           # as Edit Mode shows it (the result saved next has the same selection)
        tmp = _tmp_mesh()
        bm.to_mesh(tmp)
        be = bmesh.from_edit_mesh(me)
        be.clear()
        be.from_mesh(tmp)
        be.select_flush(True)
        bmesh.update_edit_mesh(me, loop_triangles=True, destructive=True)
    else:
        bm.to_mesh(me)
        me.update()
    _cr.refresh_soft(obj, soft)


def current_bm(obj):
    if obj.mode == 'EDIT':
        return bmesh.from_edit_mesh(obj.data), False
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    return bm, True


def replay(obj, check_manual=True):
    global _guard
    if obj is None or obj.type != 'MESH':
        return False
    h = hist(obj)
    if not len(h.steps) and h.base_mesh is None:
        return False
    if _guard or not_editable(obj):
        return False
    _guard = True
    try:
        if check_manual:
            record_manual(obj)
        user_sel = _user_selection(obj)
        bm = replay_to_bm(obj)
        if bm is None:
            return False
        write_bm(obj, bm)               # crease sets are written into bm first, so the result saved has them
        if user_sel is not None:
            _reselect(obj, user_sel)
        save_result(obj, bm)
        bm.free()
        reconcile_mods(obj)
        sync_linked(obj)
    finally:
        _guard = False
    for fn in REPLAY_HOOKS:
        try:
            fn(obj)
        except Exception as e:
            print("Mako history hook:", e)
    from . import hud
    try:
        hud.tag_redraw()
    except Exception:
        pass
    return True


def _user_selection(obj):
    """In Edit Mode, what the user selected by hand since the last rebuild (packed like a step's selection), or None
    when the selection is still the one the last step left (then the rebuild's own selection is the right one)."""
    if obj.mode != 'EDIT':
        return None
    h = hist(obj)
    me = h.result_mesh
    if me is None:
        return None
    try:
        be = bmesh.from_edit_mesh(obj.data)
    except (ValueError, RuntimeError):
        return None
    if (len(be.verts), len(be.edges), len(be.faces)) != (len(me.vertices), len(me.edges), len(me.polygons)):
        return None
    import numpy as np
    for seq, data in ((be.verts, me.vertices), (be.edges, me.edges), (be.faces, me.polygons)):
        a = np.zeros(len(data), bool)
        data.foreach_get("select", a)
        if a.tolist() != [x.select for x in seq]:
            return capture(be)
    return None


def _reselect(obj, packed):
    """Select again, on the rebuilt part, what the user had selected (found by place like a step's selection);
    when it can't all be found the rebuild's own selection stays."""
    be = bmesh.from_edit_mesh(obj.data)
    keep = ([i for i, x in enumerate(be.verts) if x.select], [i for i, x in enumerate(be.edges) if x.select],
            [i for i, x in enumerate(be.faces) if x.select])
    if not restore(be, packed):
        _select_idx(be, keep[2], keep[1], keep[0])
    be.select_flush_mode()
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)


def _holders(me, obj, attr):
    """Other parts whose History shares mesh me on purpose (linked duplicates: same mesh data)."""
    n = 0
    for o in bpy.data.objects:
        if o is obj or o.type != 'MESH' or o.data is not obj.data:
            continue
        h = o.modpro_hist
        if attr == "result" and h.result_mesh == me:
            n += 1
        elif attr == "base" and (h.base_mesh == me or any(st.mesh == me for st in h.steps)):
            n += 1
    return n


def _shared(me, obj, attr):
    return me is not None and me.users > 1 and me.users > 1 + _holders(me, obj, attr)


def unshare(obj):
    """A Shift+D copy or a separated part starts with the same History meshes as the original: give this part
    its own copies before anything writes into them (base, manual topology edits, last result)."""
    h = hist(obj)
    if _shared(h.base_mesh, obj, "base"):
        h.base_mesh = h.base_mesh.copy()
    for st in h.steps:
        if _shared(st.mesh, obj, "base"):
            st.mesh = st.mesh.copy()
    if _shared(h.result_mesh, obj, "result"):
        h.result_mesh = h.result_mesh.copy()


def save_result(obj, bm):
    """Store the last result: used later to find out what was edited by hand."""
    h = hist(obj)
    if h.result_mesh is None or _shared(h.result_mesh, obj, "result"):
        h.result_mesh = bpy.data.meshes.new(f"Mako {obj.name} result")
    bm.to_mesh(h.result_mesh)
    h.result_sig = sig_mesh(h.result_mesh)


def _linked(obj):
    if obj is None or obj.type != 'MESH' or obj.data is None or obj.data.users < 2:
        return []
    return [o for o in bpy.data.objects if o is not obj and o.type == 'MESH' and o.data is obj.data]


def _drop(me):
    if me is not None and me.users == 0:
        bpy.data.meshes.remove(me)


def sync_linked(obj):
    """Linked duplicates (Alt+D) share one mesh, so they share one History, like instances in Maya: the
    History of the part just edited is copied to the others (their meshes already show the result)."""
    global _guard
    others = _linked(obj)
    if not others:
        return
    hs = hist(obj)
    prev = _guard
    _guard = True
    try:
        for o in others:
            hd = hist(o)
            old = [hd.result_mesh, hd.base_mesh] + [st.mesh for st in hd.steps]
            hd.steps.clear()
            for st in hs.steps:
                dst = hd.steps.add()
                copy_step(st, dst)
                for k in SYNC_EXTRA:
                    setattr(dst, k, getattr(st, k))
            hd.base_mesh = hs.base_mesh
            hd.base_shift = hs.base_shift
            hd.result_mesh = hs.result_mesh
            hd.result_sig = hs.result_sig
            hd.active = hs.active
            for me in old:
                _drop(me)
    finally:
        _guard = prev


def _step_mods(st):
    """Modifiers a step makes on its part (Variable Bevel, Clean + Bevel)."""
    if st.op == 'VBEVEL':
        return {_SK.VB_MOD.format(st.vb_uid)}
    if st.op == 'SMART_CLEAN':
        return {_SK.SC_MOD, _SK.SC_WN}
    return set()


def _claimed_mods(st):
    if not st.enabled:
        return set()
    if st.op == 'SMART_CLEAN':
        return ({_SK.SC_MOD} if st.sc_width > 0 else set()) | ({_SK.SC_WN} if st.sc_harden else set())
    return _step_mods(st)


def reconcile_mods(obj, dropped=()):
    """A step that is turned off hides its modifiers (they keep their place in the stack and come back as they
    were); a deleted step takes them with it. Modifiers added by hand are never touched."""
    h = hist(obj)
    owned, keep = set(), set()
    for st in h.steps:
        owned |= _step_mods(st)
        keep |= _claimed_mods(st)
    hidden = set(obj.get("mako_step_off", []))
    was = set(hidden)
    for name in (owned | set(dropped)) - keep:
        m = obj.modifiers.get(name)
        if m is None:
            hidden.discard(name)
        elif name in owned and any(not st.enabled and name in _step_mods(st) for st in h.steps):
            if m.show_viewport or m.show_render:
                m.show_viewport = m.show_render = False
                hidden.add(name)
        else:
            obj.modifiers.remove(m)
            hidden.discard(name)
    for name in list(hidden & keep):
        m = obj.modifiers.get(name)
        if m is not None:
            m.show_viewport = m.show_render = True
        hidden.discard(name)
    if hidden != was:
        if hidden:
            obj["mako_step_off"] = sorted(hidden)
        elif "mako_step_off" in obj:
            del obj["mako_step_off"]


def next_vb_uid(obj):
    used = {s.vb_uid for s in obj.modpro_hist.steps if s.op == 'VBEVEL'}
    used |= {int(m.name.rsplit(" ", 1)[-1]) for m in obj.modifiers
             if m.name.startswith("Variable Bevel ") and m.name.rsplit(" ", 1)[-1].isdigit()}
    i = 0
    while i in used:
        i += 1
    return i


def _new_step(h, op, name=None):
    st = h.steps.add()
    st.op = op
    st.name = name or G.TITLES.get(op, op)
    return st


def _as_one(a, b):
    """(name, matrix) when one location, rotation or scale takes the points of a to those of b. None when points moved on
    their own. Earlier steps can then change freely: the matrix does not care how many points there are."""
    import numpy as np
    n = len(a.verts)
    if n < 4:
        return None
    A = np.array([v.co for v in a.verts], dtype=np.float64)
    B = np.array([v.co for v in b.verts], dtype=np.float64)
    ca, cb = A.mean(0), B.mean(0)
    X, Y = A - ca, B - cb
    size = max(float(np.abs(X).max()), 1e-9)
    _u, s, vt = np.linalg.svd(X, full_matrices=False)
    rank = int((s > s[0] * 1e-5).sum())
    if rank < 2:
        return None
    R = np.linalg.lstsq(X, Y, rcond=1e-6)[0].T
    if rank == 2:                                       # a flat part: its normal follows, scaled like the rest
        k = vt[2]
        p, q = R @ vt[0], R @ vt[1]
        up = np.cross(p, q)
        ln = np.linalg.norm(up)
        if ln < 1e-12:
            return None
        R = R + np.outer(up / ln * np.sqrt(ln) * np.sign(np.dot(np.cross(vt[0], vt[1]), k)), k)
    if float(np.abs(X @ R.T - Y).max()) > max(size, float(np.abs(Y).max())) * 2e-5:
        return None
    G_ = R.T @ R
    if np.abs(G_ - np.diag(np.diag(G_))).max() > np.abs(G_).max() * 1e-4:
        return None                                     # a shear is no location, rotation or scale
    t = cb - R @ ca
    R[np.abs(R) < 1e-7] = 0.0
    one = np.abs(np.diag(G_) - 1).max() < 1e-4
    plain = np.abs(R - np.diag(np.diag(R))).max() < 1e-5
    kind = ("Location" if plain and one and np.diag(R).min() > 0 else "Rotation" if one and np.linalg.det(R) > 0 else "Scale" if plain else "Transform")
    m = Matrix([[*map(float, R[i]), float(t[i])] for i in range(3)] + [[0.0, 0.0, 0.0, 1.0]])
    return f"Apply {kind}", m


def record_manual(obj):
    """If the mesh was edited outside Mako, store that as a step."""
    global _guard
    h = hist(obj)
    if not h.result_sig or not_editable(obj):
        return None
    unshare(obj)        # callers (Origin) may write into the meshes right after: never into another part's
    if obj.mode != 'EDIT':
        sig = sig_mesh(obj.data)
        if sig == h.result_sig:
            return None
    cur, owned = current_bm(obj)
    if obj.mode == 'EDIT':
        sig = sig_bm(cur)
    if sig == h.result_sig:
        if owned:
            cur.free()
        return None
    prev = _guard
    _guard = True
    st = None
    try:
        if h.result_mesh is not None:
            expected = bmesh.new()
            expected.from_mesh(h.result_mesh)
        else:
            expected = replay_to_bm(obj)
        same = expected is not None and (len(expected.verts), len(expected.edges), len(expected.faces)) == \
            (len(cur.verts), len(cur.edges), len(cur.faces))
        moves, erecs, frecs, paint = [], [], [], []
        if same:
            # same topology: find every vertex that moved (by index; check that the rest matches)
            expected.verts.ensure_lookup_table()
            cur.verts.ensure_lookup_table()
            lo, size = _bounds(expected)
            diag = max(size.length, 1e-6)
            from collections import Counter
            for bm_ in (expected, cur):
                bm_.verts.index_update()
            fe = Counter(frozenset(v.index for v in f.verts) for f in expected.faces)
            fc = Counter(frozenset(v.index for v in f.verts) for f in cur.faces)
            if fe != fc:
                same = False  # different connections: it is another topology now
            else:
                for a, b in zip(expected.verts, cur.verts):
                    if (b.co - a.co).length > diag * 1e-6:
                        moves.append(_r(a.co) + _norm(a.co, lo, size) + _r(b.co - a.co))
                erecs, frecs, paint = _diff_marks(expected, cur)
        if same and not (moves or erecs or frecs or paint):
            h.result_sig = sig          # nothing really changed (an older signature, float noise): no empty step
        elif same:
            whole = _as_one(expected, cur) if len(moves) > len(expected.verts) * 0.6 else None
            if whole is not None:                       # location, rotation or scale applied: the part moved as one
                name, m = whole
                moves = []
                st = _new_step(h, 'MOVE', name)
                d = {"m": [], "x": [x for row in m for x in row]}
            else:
                st = _new_step(h, 'MOVE', None if moves else "Manual edit (marks)")
                d = {"m": moves}
            if erecs:
                d["k"] = erecs
            if frecs:
                d["s"] = frecs
            if paint:
                d["p"] = paint
            st.data = _pack(d)
            save_result(obj, cur)
        else:
            me = bpy.data.meshes.new(f"Mako {obj.name} base")
            cur.to_mesh(me)
            st = _new_step(h, 'CHECKPOINT')
            st.mesh = me
            save_result(obj, cur)
        if st is not None:
            was, h.active = h.active, len(h.steps) - 1
            n = len(h.steps)
            settle_cuts(h)
            st = h.steps[h.active]
            h.active = was if was < h.active or was < 0 else min(was + 1, n - 1)
        if expected is not None:
            expected.free()
    finally:
        _guard = prev
        if owned:
            cur.free()
    if st is not None:
        sync_linked(obj)
    return st


def start_history(obj, bm_now):
    """First step: set the base (procedural, or a copy of the current mesh)."""
    from . import props
    h = hist(obj)
    if len(h.steps) or h.base_mesh is not None:
        return
    s = obj.modpro
    if not (s.kind in props.MESH_KINDS and s.live) and not _is_shape(obj):
        me = bpy.data.meshes.new(f"Mako {obj.name} base")
        bm_now.to_mesh(me)
        h.base_mesh = me
        save_result(obj, bm_now)
        return
    base = _base_bm(obj)
    save_result(obj, base if base is not None else bm_now)
    if base is not None:
        base.free()


last_error = [""]       # why the last add_step gave up (for the tool's message)


def not_editable(obj):
    """Why this part's History can't be changed here ("" = it can): linked from a library, a library override
    (its History can't get new steps), or mesh data from a library."""
    if obj is None or obj.type != 'MESH':
        return "Select a mesh part"
    if obj.library is not None:
        return f"{obj.name} is linked from a library: make it local first (Object > Relations > Make Local)"
    if obj.override_library is not None:
        return (f"{obj.name} is a library override: its History can't get new steps. Make it local first "
                f"(Object > Relations > Make Local)")
    me = obj.data
    if me is not None and (me.library is not None or getattr(me, "override_library", None) is not None):
        return f"The mesh of {obj.name} comes from a library: make it local first"
    return ""


def _drop_new_history(obj, started):
    """A tool that gave up leaves no History meshes behind (a History it had just started goes away)."""
    h = hist(obj)
    if not started or len(h.steps):
        return
    old = [h.base_mesh, h.result_mesh]
    h.base_mesh = None
    h.result_mesh = None
    h.result_sig = ""
    h.base_shift = (0, 0, 0)
    h.active = -1
    for me in old:
        _drop(me)
    clear_cache(obj)


CUT_OPS = {'CUT', 'STENCIL', 'GRID', 'PLATE'}          # cutsteps.py


def settle_cuts(h):
    """Live cuts act after every mesh step, so their steps stay at the end: the ones a new step left behind move there
    (same order). Cuts made in the mesh keep their place. The picked step stays picked."""
    while True:
        last = max((i for i, st in enumerate(h.steps) if st.op not in CUT_OPS or st.cut_in), default=-1)
        i = next((i for i in range(last) if h.steps[i].op in CUT_OPS and not h.steps[i].cut_in), None)
        if i is None:
            return
        n = len(h.steps) - 1
        h.steps.move(i, n)
        if h.active == i:
            h.active = n
        elif h.active > i:
            h.active -= 1


def add_step(context, op, **params):
    """Run an action on the current selection and store it as a History step."""
    global _guard
    obj = context.active_object
    last_error[0] = not_editable(obj)
    if last_error[0]:
        return None
    h = hist(obj)
    bm, owned = current_bm(obj)
    if op == 'BRIDGE':                 # one loop (or none): it would bridge nothing - say why, record nothing
        why = G.bridge_problem(bm)
        if why:
            if owned:
                bm.free()
            last_error[0] = f"Bridge: {why[0].lower()}{why[1:]}"
            return None
    started = not len(h.steps) and h.base_mesh is None and not h.result_sig
    if not len(h.steps) and h.base_mesh is None:
        start_history(obj, bm)
    if owned:
        bm.free()
    record_manual(obj)  # what was edited by hand before this action enters the History
    bm, owned = current_bm(obj)

    from .measure import scale_step_params
    params = scale_step_params(obj, params, STEP_FIELDS)
    _guard = True
    try:
        st = _new_step(h, op)
        for k, v in params.items():
            setattr(st, k, v)
        for other in h.steps:                       # compact: only the newest balloon opens
            other.ui_open = False
        st.ui_open = True
        st.sel = capture(bm)
        if owned:
            bm.free()
        # the result always comes from the rebuild: what you see is what the History rebuilds later
        if op == 'BRIDGE':
            G.BRIDGE_MADE[0] = -1
        new = replay_to_bm(obj)
        empty = op == 'BRIDGE' and G.BRIDGE_MADE[0] == 0      # the loops were found but no face was made
        if new is None or h.steps[len(h.steps) - 1].broken or empty:
            if new is not None:
                new.free()
            dropped = _step_mods(h.steps[len(h.steps) - 1])
            h.steps.remove(len(h.steps) - 1)
            last_error[0] = ("Bridge: these loops can't be bridged (no faces made)" if empty else
                             f"{G.TITLES.get(op, op)}: the selection doesn't work for this action")
            if dropped:
                reconcile_mods(obj, dropped)
            _drop_new_history(obj, started)
            return None
        write_bm(obj, new)
        save_result(obj, new)
        new.free()
        h.active = len(h.steps) - 1
        settle_cuts(h)
        st = h.steps[h.active]
        sync_linked(obj)
    finally:
        _guard = False
    from . import hud
    hud.ensure_running()
    return st


def bake(obj):
    """Bake the History: the mesh stays as it is and the steps go away."""
    h = hist(obj)
    meshes = [st.mesh for st in h.steps if st.mesh is not None]
    for me in (h.base_mesh, h.result_mesh):
        if me is not None:
            meshes.append(me)
    h.steps.clear()
    h.active = -1
    h.base_mesh = None
    h.result_mesh = None
    h.base_shift = (0, 0, 0)
    h.result_sig = ""
    for me in meshes:
        if me.users == 0:
            bpy.data.meshes.remove(me)
    obj.modpro.live = False
    if _is_shape(obj):
        obj.modpro_shape.is_shape = False      # a drawn shape becomes a plain mesh (what Finalize Shape did)
    clear_cache(obj)
    for o in _linked(obj):
        if len(o.modpro_hist.steps) or o.modpro_hist.base_mesh is not None:
            bake(o)


def bake_to(obj, index):
    """Bake the History up to step index (and at least up to the last manual topology edit): the part as it is
    right after that step becomes the new base, the steps up to it go, the later ones stay editable. Returns the
    number of steps baked (0: nothing done)."""
    global _guard
    h = hist(obj)
    n = len(h.steps)
    if not 0 <= index < n:
        return 0
    j = max(index, last_checkpoint(h))
    record_manual(obj)
    n = len(h.steps)
    bm = replay_to_bm(obj, upto=j + 1)
    if bm is None:
        return 0
    prev = _guard
    _guard = True
    try:
        me = bpy.data.meshes.new(f"Mako {obj.name} base")
        bm.to_mesh(me)
        bm.free()
        old = [h.base_mesh] + [h.steps[k].mesh for k in range(j + 1)]
        act = h.active
        for k in range(j, -1, -1):
            h.steps.remove(k)
        h.base_mesh = me
        h.base_shift = (0, 0, 0)
        h.active = act - (j + 1) if act > j else (0 if len(h.steps) else -1)
        if _is_shape(obj):
            obj.modpro_shape.is_shape = False  # the baked mesh is the base now, not the drawn outline
        for m in old:
            _drop(m)
    finally:
        _guard = prev
    clear_cache(obj)
    replay(obj, check_manual=False)
    return j + 1


# ---------------------------------------------------------------------------
# What the panel says about a step: its values, why it is locked / not found
# ---------------------------------------------------------------------------

def _fmt(st, k):
    v = getattr(st, k)
    try:
        prop = st.bl_rna.properties[k]
    except KeyError:
        return str(v)
    if isinstance(v, bool):
        return "on" if v else "off"
    if prop.type == 'ENUM':
        for it in prop.enum_items:
            if it.identifier == v:
                return it.name
        return str(v)
    if isinstance(v, float):
        if prop.subtype == 'ANGLE':
            return f"{v * 180.0 / pi:.0f}°"
        if prop.subtype == 'FACTOR':
            return f"{v:.2f}"
        if prop.subtype == 'DISTANCE':
            try:
                return bpy.utils.units.to_string('METRIC', 'LENGTH', v, precision=3, split_unit=False,
                                                 compatible_unit=False)
            except Exception:
                return f"{v:.3f}"
        return f"{v:.3g}"
    if isinstance(v, int):
        return str(v)
    return ""


def step_summary(st, limit=4):
    """'Distance 0.25 m · Segments 3' for a step (the first few values of its balloon)."""
    if st.op == 'CHECKPOINT':
        return "The mesh as you left it after a hand edit that changed its topology"
    if st.op == 'MOVE':
        try:
            d = _unpack(st.data) or {}
        except Exception:
            d = {}
        bits = ["The whole part"] if d.get("x") else []
        if d.get("m"):
            bits.append(f"{len(d['m'])} point{'s' if len(d['m']) != 1 else ''} moved")
        if d.get("k"):
            bits.append(f"{len(d['k'])} edge mark{'s' if len(d['k']) != 1 else ''}")
        if d.get("s"):
            bits.append(f"{len(d['s'])} face{'s' if len(d['s']) != 1 else ''} shaded")
        if d.get("p"):
            bits.append(f"{len(d['p'])} face{'s' if len(d['p']) != 1 else ''} painted")
        return " · ".join(bits) or "Hand edit"
    out = []
    for k, label in G.fields_of(st)[:limit]:
        try:
            out.append(f"{label} {_fmt(st, k)}")
        except Exception:
            pass
    return " · ".join(out)


def lock_reason(h, index):
    """Why step index can't be edited now, or "" (it can)."""
    ck = last_checkpoint(h)
    if 0 <= index < ck:
        return (f"Locked: step {ck + 1} is a hand edit that changed the topology, so the steps before it can't be "
                f"rebuilt. Unlock drops that hand edit; Bake up to Here keeps the mesh and starts the History there")
    return ""


def status(h, index):
    """('locked' | 'off' | 'not found' | '', explanation) of step index."""
    st = h.steps[index]
    why = lock_reason(h, index)
    if why:
        return "locked", why
    if not st.enabled:
        return "off", "Turned off: the part is rebuilt without it (click the eye to turn it back on)"
    if st.broken:
        if failed_there(h, index):
            return "failed", ("Skipped: it was found, but the action doesn't work there any more after an earlier "
                              "change (the place got too small, too thin...). Change its values or the earlier step "
                              "back, or delete it")
        return "not found", ("Skipped: what it was applied to isn't there any more (an earlier step changed it). "
                             "Change the earlier step back, or delete this one")
    return "", ""


# ---------------------------------------------------------------------------
# A preview / dry rebuild must leave the part's modifiers alone (some steps drive modifiers on the part)
# ---------------------------------------------------------------------------

_MOD_SKIP = {"rna_type", "name", "type", "is_override_data_editable", "persistent_uid", "is_active", "is_pinned",
             "execution_time", "show_expanded", "use_pin_to_last"}


def mods_snapshot(obj):
    snap = []
    for m in obj.modifiers:
        vals = {}
        for p in m.bl_rna.properties:
            if p.identifier in _MOD_SKIP or p.is_readonly or p.type in {'COLLECTION'}:
                continue
            try:
                v = getattr(m, p.identifier)
                vals[p.identifier] = tuple(v) if p.type in {'FLOAT', 'INT', 'BOOLEAN'} and \
                    getattr(p, "array_length", 0) else v
            except Exception:
                pass
        idp = {}
        try:
            keys = list(m.keys()) if m.type == 'NODES' else []
        except TypeError:
            keys = []
        for k in keys:                         # a Geometry Nodes modifier's inputs live in ID properties
            try:
                v = m[k]
                idp[k] = v.to_list() if hasattr(v, "to_list") else (v.to_dict() if hasattr(v, "to_dict") else v)
            except Exception:
                pass
        if m.type == 'NODES' and idp:          # SDF Blend's preview is a passing state: a step keeps the real one
            try:
                from . import sdf
                if m.node_group is not None and m.node_group.name.startswith(sdf.GROUP):
                    for it in m.node_group.interface.items_tree:
                        if getattr(it, "name", "") == sdf.PREVIEW and it.identifier in idp:
                            idp[it.identifier] = 1.0
            except Exception:
                pass
        vals["\0idp"] = idp
        snap.append((m.name, m.type, vals))
    return snap, (list(obj["mako_step_off"]) if "mako_step_off" in obj else None)


def mods_restore(obj, snap):
    mods, off = snap
    names = [n for n, _t, _v in mods]
    for m in list(obj.modifiers):
        if m.name not in names:
            obj.modifiers.remove(m)
    for k, (name, typ, vals) in enumerate(mods):
        m = obj.modifiers.get(name)
        if m is None or m.type != typ:
            # removed by the replay (a preview up to a Clear Sharp step takes Sharpen's modifiers off): made again
            # with the values it had (put back in its place below)
            if m is not None:
                obj.modifiers.remove(m)
            try:
                m = obj.modifiers.new(name, typ)
            except (RuntimeError, TypeError):
                continue
            if m is None:
                continue
            m.name = name
            if typ == 'NODES' and vals.get("node_group") is not None:
                try:
                    m.node_group = vals["node_group"]
                except Exception:
                    pass
        for key, v in vals.get("\0idp", {}).items():
            try:
                if m.get(key) != v and not (hasattr(m.get(key), "to_list") and m[key].to_list() == v):
                    m[key] = v
            except Exception:
                pass
        for key, v in vals.items():
            if key == "\0idp":
                continue
            try:
                if getattr(m, key) != v and not (isinstance(v, tuple) and tuple(getattr(m, key)) == v):
                    setattr(m, key, v)
            except Exception:
                pass
    order = [m.name for m in obj.modifiers]
    want = [n for n in names if n in order]
    for k, n in enumerate(want):
        cur = [m.name for m in obj.modifiers].index(n)
        if cur != k:
            obj.modifiers.move(cur, k)
    if off is None:
        if "mako_step_off" in obj:
            del obj["mako_step_off"]
    else:
        obj["mako_step_off"] = off


def base_key(obj):
    """Everything the start of the History depends on (the base mesh, or the procedural part's settings)."""
    h = hist(obj)
    if h.base_mesh is not None:
        me = h.base_mesh
        return ("mesh", me.name, len(me.vertices), len(me.polygons), tuple(h.base_shift))
    vals = []
    s = getattr(obj, "modpro", None)
    if _is_shape(obj):
        s = obj.modpro_shape
        vals.append(tuple((tuple(p.co), p.radius) for p in s.points))
    if s is not None:
        for p in s.bl_rna.properties:
            if p.type in {'POINTER', 'COLLECTION'} or p.identifier == "rna_type":
                continue
            try:
                v = getattr(s, p.identifier)
                vals.append(tuple(v) if hasattr(v, "__len__") and not isinstance(v, str) else v)
            except Exception:
                pass
    return ("proc", tuple(vals), tuple(h.base_shift))


def active_step(context):
    obj = context.active_object
    if obj is None or obj.type != 'MESH':
        return None
    h = hist(obj)
    if 0 <= h.active < len(h.steps):
        return h.steps[h.active]
    return None


def is_locked(h, index):
    return index < last_checkpoint(h)


def copy_step(src, dst):
    global _guard
    _guard = True
    try:
        for k in ["op", "name", "enabled", "broken", "sel", "data", "mesh"] + list(STEP_FIELDS):
            setattr(dst, k, getattr(src, k))
    finally:
        _guard = False


def transform_bases(obj, matrix):
    """Move the origin of a part with History: the base and the checkpoints move with it."""
    h = hist(obj)
    unshare(obj)
    for me in [h.base_mesh] + [st.mesh for st in h.steps if st.mesh is not None]:
        if me is not None:
            me.transform(matrix)


def copy_to(src, index, targets):
    """Put a copy of step index of src at the end of each target's History (found on the target by the place
    relative to its box, like a step whose part changed). Returns (copied, failed) object names."""
    global _guard
    st = hist(src).steps[index]
    done_, failed = [], []
    for o in targets:
        if o is src or o.type != 'MESH' or (_linked(src) and o.data is src.data):
            continue
        if not_editable(o):
            failed.append(o.name)
            continue
        h = hist(o)
        bm, owned = current_bm(o)
        started = not len(h.steps) and h.base_mesh is None and not h.result_sig
        if not len(h.steps) and h.base_mesh is None:
            start_history(o, bm)
        if owned:
            bm.free()
        record_manual(o)
        _guard = True
        try:
            new = h.steps.add()
            copy_step(st, new)
            new.ui_open = False
            if new.op == 'VBEVEL':
                new.vb_uid = next_vb_uid(o)
        finally:
            _guard = False
        replay(o, check_manual=False)
        if new.broken:
            names = _step_mods(new)
            _guard = True
            try:
                h.steps.remove(len(h.steps) - 1)
            finally:
                _guard = False
            replay(o, check_manual=False)
            reconcile_mods(o, names)
            _drop_new_history(o, started)
            failed.append(o.name)
        else:
            h.active = len(h.steps) - 1
            done_.append(o.name)
    return done_, failed


# ---------------------------------------------------------------------------
# History operators
# ---------------------------------------------------------------------------

STEP_OPS = [(k, v, "") for k, v in G.TITLES.items() if k not in {'MOVE', 'CHECKPOINT'}]


class MODPRO_OT_step(bpy.types.Operator):
    """Run the action and keep it in the part's history"""
    bl_idname = "modpro.step"
    bl_label = "Action"
    bl_options = {'REGISTER', 'UNDO'}

    op: EnumProperty(name="Action", items=STEP_OPS, description="The action to run and keep as a History step")
    mark_kind: EnumProperty(name="Type", default='SHARP', items=[
        ('SHARP', "Sharp", ""), ('CREASE', "Crease", ""), ('SEAM', "Seam", ""),
        ('BEVEL_WEIGHT', "Bevel Weight", "")])
    mark_clear: BoolProperty(name="Clear", default=False, description="Remove the mark instead of adding it")
    sym_axis: EnumProperty(name="Axis", default='X', items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    sym_positive: BoolProperty(name="From + to -", default=True,
                               description="Mirror the positive side onto the negative side (off: the other way)")

    @classmethod
    def description(cls, context, props):
        return f"{G.TITLES.get(props.op, '')} (kept in the history, editable later)"

    @classmethod
    def poll(cls, context):
        why = not_editable(context.active_object)
        if why:
            cls.poll_message_set(why)
        return not why

    def execute(self, context):
        op = self.op
        need = G.NEEDS.get(op)
        if need is not None and context.mode != 'EDIT_MESH':
            self.report({'WARNING'}, "Enter Edit Mode and select where to apply it")
            return {'CANCELLED'}
        params = {}
        if op == 'MARK':
            params = dict(mark_kind=self.mark_kind, mark_clear=self.mark_clear)
        elif op == 'SYMMETRIZE':
            params = dict(sym_axis=self.sym_axis, sym_positive=self.sym_positive)
        st = add_step(context, op, **params)
        if st is None:
            self.report({'WARNING'}, last_error[0] or f"{G.TITLES[op]}: the selection doesn't work for this action")
            return {'CANCELLED'}
        if op == 'MARK' and self.mark_kind == 'BEVEL_WEIGHT' and not self.mark_clear:
            for m in context.active_object.modifiers:
                if m.type == 'BEVEL':
                    m.limit_method = 'WEIGHT'
        return {'FINISHED'}


class MODPRO_OT_hist(bpy.types.Operator):
    """History actions"""
    bl_idname = "modpro.hist"
    bl_label = "History"
    bl_options = {'REGISTER', 'UNDO'}

    action: EnumProperty(name="Action", items=[
        ('BASE', "Base", "Show the base parameters"),
        ('DELETE', "Delete", "Delete the step and rebuild the part"),
        ('DUPLICATE', "Duplicate", "Repeat the step right after"),
        ('UP', "Move Up", "Do this step earlier"),
        ('DOWN', "Move Down", "Do this step later"),
        ('RECORD', "Record Manual Edit", "Record what you changed by hand now"),
        ('BAKE', "Bake History", "Bake what you see into the mesh (steps, cuts, stencils, modifiers) and clear the history"),
        ('REBUILD', "Rebuild", "Rebuild the part from the history"),
        ('UNLOCK', "Unlock", "Remove the manual topology edit that locks the earlier steps (that manual edit is lost)"),
        ('COPY_TO', "Copy to Selected", "Add this step to the other selected parts too"),
        ('TOGGLE', "Turn On / Off", "Turn the step off (the part is rebuilt without it) or back on"),
        ('BAKE_TO', "Bake up to Here", "Keep the part as it is after this step: the steps up to it become the "
                                       "base (no longer editable), the later ones stay editable"),
    ])
    index: IntProperty(name="Step", default=-1, min=-1,
                       description="The step to act on (-1: the picked one)")

    @classmethod
    def description(cls, context, props):
        return {'BASE': "Show the base parameters", 'DELETE': "Delete the step and rebuild the part",
                'DUPLICATE': "Repeat the step right after", 'UP': "Do this step earlier",
                'DOWN': "Do this step later",
                'RECORD': "Record what you changed by hand now",
                'BAKE': "Bake what you see into the mesh (steps, cuts, stencils, modifiers) and clear the history",
                'REBUILD': "Rebuild the part from the history",
                'UNLOCK': "Remove the manual topology edit that locks the earlier steps (that manual edit is lost)",
                'COPY_TO': "Add this step to the other selected parts too (found there by its place on the part)",
                'TOGGLE': "Turn the step off (the part is rebuilt without it) or back on",
                'BAKE_TO': "Keep the part as it is after this step: the steps up to it become the base (no longer "
                           "editable), the later ones stay editable. Also unlocks the steps before a hand edit "
                           "without losing that edit",
                }.get(props.action, "History")

    @classmethod
    def poll(cls, context):
        why = not_editable(context.active_object)
        if why:
            cls.poll_message_set(why)
        return not why

    def execute(self, context):
        global _guard
        obj = context.active_object
        h = hist(obj)
        if 0 <= self.index < len(h.steps):
            h.active = self.index
        i = h.active
        a = self.action
        if a == 'TOGGLE':
            if not 0 <= i < len(h.steps):
                return {'CANCELLED'}
            h.steps[i].enabled = not h.steps[i].enabled      # its update rebuilds the part
            return {'FINISHED'}
        if a == 'BAKE_TO':
            if not 0 <= i < len(h.steps):
                return {'CANCELLED'}
            from . import applymods, cutsteps
            cutsteps.flush()
            live = [m for m in (cutsteps.step_cut(st)[0] for st in h.steps[:i + 1] if st.op in CUT_OPS) if m is not None]
            if live and all(st.op in CUT_OPS for st in h.steps[i + 1:]):     # cuts are modifiers: they go into the mesh too
                mods, n = list(obj.modifiers), i + 1
                last = max(live, key=lambda m: next(k for k, x in enumerate(mods) if x == m))
                applymods.apply_upto(context, obj, last.name)
                cutsteps.sync(obj)
            else:
                n = bake_to(obj, i)
            if not n:
                self.report({'WARNING'}, "Nothing to bake")
                return {'CANCELLED'}
            self.report({'INFO'}, f"{n} step{'s' if n != 1 else ''} baked into the base · "
                                  f"{len(h.steps)} still editable")
            return {'FINISHED'}
        if a == 'BASE':
            h.active = -1
            return {'FINISHED'}
        if a == 'RECORD':
            st = record_manual(obj)
            self.report({'INFO'}, "Nothing changed" if st is None else f"Recorded: {st.name}")
            return {'FINISHED'}
        if a == 'BAKE':
            from . import applymods
            n = len(h.steps)
            done, kept = applymods.bake_history(context, obj)
            if done is None:
                self.report({'WARNING'}, "A cut erased this part: nothing baked. Turn the last steps off to find it")
                return {'CANCELLED'}
            msg = f"Baked into the mesh: {n} step{'s' if n != 1 else ''}, {len(done)} modifier{'s' if len(done) != 1 else ''}"
            if kept:
                msg += f" · kept {', '.join(kept[:3])}{'…' if len(kept) > 3 else ''}"
            self.report({'INFO'}, msg)
            return {'FINISHED'}
        if a == 'REBUILD':
            replay(obj)
            return {'FINISHED'}
        if a == 'UNLOCK':
            j = last_checkpoint(h)
            if j < 0:
                return {'CANCELLED'}
            me = h.steps[j].mesh
            h.steps.remove(j)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
            if i > j:
                i -= 1                  # the picked step moved up one place: keep it picked
            h.active = min(max(i, -1), len(h.steps) - 1)
            replay(obj, check_manual=False)
            self.report({'INFO'}, "Unlocked: the earlier steps can be edited again")
            return {'FINISHED'}
        if not 0 <= i < len(h.steps):
            return {'CANCELLED'}
        if a == 'COPY_TO':
            others = [o for o in context.selected_objects if o is not obj and o.type == 'MESH']
            if not others:
                self.report({'WARNING'}, "Select the other parts too (the one with the step last)")
                return {'CANCELLED'}
            if h.steps[i].op in {'CHECKPOINT', 'MOVE'} | CUT_OPS:
                self.report({'WARNING'}, "Manual edits and cuts belong to their part: they can't be copied")
                return {'CANCELLED'}
            ok, bad = copy_to(obj, i, others)
            msg = f"{h.steps[i].name} copied to {len(ok)} part{'s' if len(ok) != 1 else ''}"
            if bad:
                msg += f" · didn't fit on {', '.join(bad[:3])}{'…' if len(bad) > 3 else ''}"
            self.report({'INFO'} if ok else {'WARNING'}, msg)
            return {'FINISHED'} if ok else {'CANCELLED'}
        record_manual(obj)
        dropped = set()
        if a == 'DELETE':
            dropped = _step_mods(h.steps[i])
            me = h.steps[i].mesh
            h.steps.remove(i)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
            h.active = min(i, len(h.steps) - 1)
        elif a == 'DUPLICATE':
            if h.steps[i].op in CUT_OPS:
                self.report({'WARNING'}, "Duplicate the cutter instead (Shift+D): the copy gets its own step")
                return {'CANCELLED'}
            if h.steps[i].op == 'CHECKPOINT':
                self.report({'WARNING'}, "A manual topology edit can't be repeated")
                return {'CANCELLED'}
            st = h.steps.add()
            copy_step(h.steps[i], st)
            if st.op == 'VBEVEL':
                _guard = True
                try:
                    st.vb_uid = next_vb_uid(obj)     # its own weight layer and modifier
                finally:
                    _guard = False
            h.steps.move(len(h.steps) - 1, i + 1)
            h.active = i + 1
        elif a in {'UP', 'DOWN'}:
            j = i - 1 if a == 'UP' else i + 1
            if not 0 <= j < len(h.steps):
                return {'CANCELLED'}
            if 'CHECKPOINT' in {h.steps[i].op, h.steps[j].op} and \
                    (h.steps[i].enabled and h.steps[i].op == 'CHECKPOINT' or
                     h.steps[j].enabled and h.steps[j].op == 'CHECKPOINT'):
                self.report({'WARNING'}, "A manual topology edit keeps its place: steps can't move across it")
                return {'CANCELLED'}
            h.steps.move(i, j)
            h.active = j
            from . import cutsteps
            cutsteps.absorb(obj)         # a cut moved before a mesh step is made there, in the mesh
        replay(obj, check_manual=False)
        if dropped:
            reconcile_mods(obj, dropped)
        return {'FINISHED'}


class MODPRO_OT_hist_rename(bpy.types.Operator):
    """Give this History step a name of your own"""
    bl_idname = "modpro.hist_rename"
    bl_label = "Rename Step"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(name="Step", default=-1, min=-1)
    name: StringProperty(name="Name", description="The step's name in the History")

    @classmethod
    def poll(cls, context):
        why = not_editable(context.active_object)
        if why:
            cls.poll_message_set(why)
        return not why

    def _step(self, context):
        h = hist(context.active_object)
        i = self.index if self.index >= 0 else h.active
        return h.steps[i] if 0 <= i < len(h.steps) else None

    def invoke(self, context, event):
        st = self._step(context)
        if st is None:
            return {'CANCELLED'}
        self.name = st.name
        return context.window_manager.invoke_props_dialog(self, width=280)

    def execute(self, context):
        st = self._step(context)
        if st is None or not self.name.strip():
            return {'CANCELLED'}
        st.name = self.name.strip()[:64]
        sync_linked(context.active_object)
        return {'FINISHED'}


class MODPRO_MT_history_step(bpy.types.Menu):
    """Right-click a History step"""
    bl_idname = "MODPRO_MT_history_step"
    bl_label = "History Step"

    def draw(self, context):
        lay = self.layout
        o = context.active_object
        if o is None or o.type != 'MESH':
            return
        h = hist(o)
        i = h.active
        if not 0 <= i < len(h.steps):
            if _is_shape(o):                    # the base of a drawn shape: its outline
                lay.operator("modpro.shape_edit", text="Edit Shape", icon='CURVE_DATA').index = -1
                return
            lay.label(text="Pick a step first")
            return
        st = h.steps[i]
        lay.label(text=f"{i + 1}. {st.name}", icon='TIME')
        why = lock_reason(h, i)
        lay.separator()
        lay.operator("modpro.hist_rename", text="Rename…", icon='SORTALPHA').index = i
        if st.op != 'CHECKPOINT':
            op = lay.operator("modpro.hist", text="Duplicate", icon='DUPLICATE')
            op.action, op.index = 'DUPLICATE', i
        op = lay.operator("modpro.hist", text="Turn Off" if st.enabled else "Turn On",
                          icon='HIDE_ON' if st.enabled else 'HIDE_OFF')
        op.action, op.index = 'TOGGLE', i
        lay.separator()
        op = lay.operator("modpro.hist", text="Bake up to Here", icon='IMPORT')
        op.action, op.index = 'BAKE_TO', i
        if why:
            op = lay.operator("modpro.hist", text="Unlock (drop the hand edit)", icon='UNLOCKED')
            op.action, op.index = 'UNLOCK', i
        if st.op not in {'CHECKPOINT', 'MOVE'} and any(x is not o and x.type == 'MESH'
                                                       for x in context.selected_objects):
            op = lay.operator("modpro.hist", text="Copy to Selected", icon='PASTEDOWN')
            op.action, op.index = 'COPY_TO', i
        for fn in MENU_HOOKS:
            fn(lay, context, o, i)
        lay.separator()
        op = lay.operator("modpro.hist", text="Delete Step", icon='TRASH')
        op.action, op.index = 'DELETE', i


def _scratch_cleanup():
    for name in (TMP_NAME, _SIG_TMP, _CANON_TMP):
        me = bpy.data.meshes.get(name)
        if me is not None and me.users == 0:
            try:
                bpy.data.meshes.remove(me)
            except (ReferenceError, RuntimeError):
                pass


classes = (ModProStep, ModProHistory, MODPRO_OT_step, MODPRO_OT_hist, MODPRO_OT_hist_rename,
           MODPRO_MT_history_step)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_hist = PointerProperty(type=ModProHistory)


def unregister():
    clear_cache()
    _scratch_cleanup()
    del bpy.types.Object.modpro_hist
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
