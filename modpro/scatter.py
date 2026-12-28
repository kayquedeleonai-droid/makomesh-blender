# Mako Mesh — Scatter: rocks, grass, debris and hard-surface details spread over a part, live
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Scatter: rocks, grass, debris and hard-surface details (bolts, rivets) spread over a part — live, in its History.

How it works
------------
* Every scatter is a **History step of the surface** (op SCATTER / SCATTER_FACES / SCATTER_EDGES / SCATTER_POINTS /
  SCATTER_CENTERS). Its values (density, spacing, size, rules...) are step fields: they show in the step's balloon,
  undo, copy to other parts, turn off, delete, reorder, lock and bake like every other step.
* The step's bmesh part only writes a **mask attribute** ``mako_sc_<uid>`` (face / edge / point float) on what was
  selected when it was made; the History finds that selection again after earlier steps change the part. It never
  changes the surface's geometry.
* The copies live on a light **scatter layer** object (a child of the surface, "Rocks · Ground"): one Geometry Nodes
  modifier (``Mako Scatter 2``, built in Python, Blender 4.5+) reads the evaluated surface through Object Info and
  puts instances of the sources on points: Poisson fill with a density factor from the mask, along edges, at
  vertices or at face centres. The layer's own mesh holds the paint strokes (add / erase / grow / shrink).
* After a rebuild (``history.reconcile_mods``, patched here) ``sync(obj)`` makes each layer match its step: inputs,
  sources, visibility (a step turned off hides its layer, a deleted step deletes it).
* **Realize** is a step too (SCATTER_REAL): while it is on, the copies are real objects (linked duplicates) or one
  mesh, kept in sync with the scatter; turn it off or delete it and the live layer is back.

Values are in meters at real scale; the surface's own scale is taken out (a scaled ground does not make big rocks).
"""

import json
import zlib
import math
import random
import time
from math import pi, radians

import bmesh
import bpy
import gpu
from bpy.props import EnumProperty, FloatProperty, IntProperty, StringProperty, BoolProperty
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from . import geomops as G
from . import hsteps as HS

GROUP = "Mako Scatter 2"
GROUP_VERSION = 6
MOD = "Mako Scatter"
ATTR = "mako_sc_{}"
SRC_COLL = "Mako Scatter Sources {}"
REAL_COLL = "{} · Real"
UID_KEY = "mako_sc_uid"
SURF_KEY = "mako_sc_surface"
REAL_KEY = "mako_sc_real"
MAX_SOURCES = 8
MAX_POINTS = 3_000_000          # a density that would make more copies than this is lowered (and the step says so)
MODES = {'SCATTER': 0, 'SCATTER_FACES': 1, 'SCATTER_EDGES': 4, 'SCATTER_POINTS': 5, 'SCATTER_CENTERS': 6}
FILL_OPS = {'SCATTER', 'SCATTER_FACES'}
POINT_OPS = {'SCATTER_EDGES', 'SCATTER_POINTS', 'SCATTER_CENTERS'}
SC_OPS = set(MODES)
REAL_OP = 'SCATTER_REAL'
STROKE_KINDS = {'ADD': 0, 'ERASE': 1, 'GROW': 2, 'SHRINK': 3}


# ---------------------------------------------------------------------------
# step fields
# ---------------------------------------------------------------------------

def _upd(self, context):
    from . import history
    history._step_upd(self, context)


def _f(name, default, lo, hi, sub='NONE', desc="", soft=None):
    kw = dict(name=name, default=default, min=lo, max=hi, subtype=sub, update=_upd, description=desc)
    if soft is not None:
        kw["soft_max"] = soft
    if sub == 'DISTANCE':
        kw["precision"] = 3
    return FloatProperty(**kw)


PRESET_ITEMS = [('ROCKS', "Rocks", "Rocks half sunk in the ground, in loose clumps"),
                ('GRASS', "Grass", "Dense grass tufts that lean a little, thinner on steep ground"),
                ('DEBRIS', "Debris", "Small chips and pebbles in any orientation"),
                ('BOLTS', "Bolts", "Hex bolt heads standing square on the surface"),
                ('CUSTOM', "Custom", "Your own sources")]

FIELDS = {
    "sc_uid": IntProperty(default=0, min=0),
    "sc_mode": EnumProperty(name="Where", default='SURFACE', update=_upd, items=[
        ('SURFACE', "Whole surface", "Everywhere on the part"),
        ('VGROUP', "Vertex group", "Where the vertex group is painted (its weight thins the copies out)"),
        ('PAINT', "Painted", "Only where you painted strokes")]),
    "sc_vgroup": StringProperty(name="Vertex Group", default="", update=_upd),
    "sc_preset": EnumProperty(name="Look", default='ROCKS', items=PRESET_ITEMS, update=_upd),
    "sc_density": _f("Density", 4.0, 0.0, 1e6, desc="Copies per square meter (before the rules thin them out)",
                     soft=2000.0),
    "sc_spacing": _f("Spacing", 0.3, 0.0, 100.0, 'DISTANCE',
                     "No two copies closer than this (Poisson). Along edges: the distance from one copy to the next"),
    "sc_seed": IntProperty(name="Seed", default=0, min=0, max=100000, update=_upd,
                           description="Another random layout with the same values"),
    "sc_size": _f("Size", 1.0, 0.0, 1000.0, desc="Scale of the sources (1 = their own size)", soft=10.0),
    "sc_size_rand": _f("Size Variation", 0.4, 0.0, 1.0, 'FACTOR', "0 = all the same size, 1 = from none to double"),
    "sc_turn": _f("Random Turn", 1.0, 0.0, 1.0, 'FACTOR', "Turn around their up axis: 0 = all the same way, 1 = any"),
    "sc_tilt": _f("Random Tilt", radians(10), 0.0, pi, 'ANGLE', "How far each copy may lean at random"),
    "sc_align": _f("Follow Surface", 0.5, 0.0, 1.0, 'FACTOR', "0 = stand straight up (world Z), 1 = square on the "
                                                                "surface"),
    "sc_slope": _f("Max Slope", pi, 0.0, pi, 'ANGLE', "Only where the ground is flatter than this (180° = anywhere)"),
    "sc_hmin": _f("Min Height", -1000.0, -1e6, 1e6, 'DISTANCE', "Nothing below this height (world Z)"),
    "sc_hmax": _f("Max Height", 1000.0, -1e6, 1e6, 'DISTANCE', "Nothing above this height (world Z)"),
    "sc_edge": _f("Edge Fade", 0.0, 0.0, 100.0, 'DISTANCE', "Thinner towards the border of the area (0 = sharp border)"),
    "sc_clump": _f("Clumps", 0.0, 0.0, 1.0, 'FACTOR', "0 = even, 1 = in patches with gaps between"),
    "sc_clump_size": _f("Clump Size", 2.0, 0.01, 1000.0, 'DISTANCE', "How big the patches are"),
    "sc_sink": _f("Sink", 0.0, -10.0, 10.0, 'DISTANCE', "Push the copies into the surface (rocks that grow out of "
                                                        "the ground) — a bigger copy sinks more"),
    "sc_offset": _f("Side Offset", 0.0, -10.0, 10.0, 'DISTANCE', "Along edges: move the row off the edge, onto the "
                                                                 "surface (negative = past the edge)"),
    "sc_avoid": _f("Avoid Distance", 0.0, 0.0, 100.0, 'DISTANCE', "Keep this far from the avoid objects (0 = off)"),
    "sc_display": EnumProperty(name="Display", default='FULL', update=_upd, items=[
        ('FULL', "Full", "The copies as they are"),
        ('POINTS', "Points", "Dots in the viewport (renders show the copies): fastest with 100k+"),
        ('BOUNDS', "Boxes", "Bounding boxes in the viewport")]),
    "sc_view": _f("Viewport %", 1.0, 0.01, 1.0, 'FACTOR', "Show fewer in the viewport (renders show all)"),
    "sc_cam": BoolProperty(name="Camera Only", default=False, update=_upd,
                           description="Only what the scene camera sees (a margin around), and not too far away"),
    "sc_cam_far": _f("Camera Distance", 200.0, 0.1, 1e6, 'DISTANCE', "Camera Only: nothing farther than this"),
    "sr_mode": EnumProperty(name="As", default='OBJECTS', update=_upd, items=[
        ('OBJECTS', "Objects", "Each copy a real object sharing its source's mesh (light, each can be moved)"),
        ('MESH', "One mesh", "All copies joined into one mesh object")]),
}
for _i in range(MAX_SOURCES):
    FIELDS[f"sc_w{_i}"] = _f(f"Weight {_i + 1}", 1.0, 0.0, 1.0, 'FACTOR', "How often this source is picked")

BALLOON = [("sc_density", "Density"), ("sc_spacing", "Spacing"), ("sc_size", "Size"), ("sc_size_rand", "Variation"),
           ("sc_align", "Follow Surface"), ("sc_clump", "Clumps"), ("sc_slope", "Max Slope"), ("sc_sink", "Sink"),
           ("sc_seed", "Seed")]
BALLOON_EDGE = [("sc_spacing", "Spacing"), ("sc_offset", "Side Offset"), ("sc_size", "Size"),
                ("sc_size_rand", "Variation"), ("sc_turn", "Random Turn"), ("sc_sink", "Sink"), ("sc_seed", "Seed")]
BALLOON_PTS = [("sc_size", "Size"), ("sc_size_rand", "Variation"), ("sc_turn", "Random Turn"), ("sc_sink", "Sink"),
               ("sc_seed", "Seed")]

PRESETS = {
    'ROCKS': dict(sc_density=3.0, sc_spacing=0.4, sc_size=0.35, sc_size_rand=0.6, sc_turn=1.0, sc_tilt=radians(14),
                  sc_align=0.5, sc_slope=radians(45), sc_sink=0.04, sc_clump=0.35, sc_clump_size=3.0, sc_offset=0.0),
    'GRASS': dict(sc_density=150.0, sc_spacing=0.03, sc_size=1.0, sc_size_rand=0.35, sc_turn=1.0, sc_tilt=radians(14),
                  sc_align=0.35, sc_slope=radians(40), sc_sink=0.0, sc_clump=0.5, sc_clump_size=1.5, sc_offset=0.0),
    'DEBRIS': dict(sc_density=40.0, sc_spacing=0.04, sc_size=0.05, sc_size_rand=0.7, sc_turn=1.0, sc_tilt=radians(80),
                   sc_align=1.0, sc_slope=radians(70), sc_sink=0.003, sc_clump=0.6, sc_clump_size=0.8, sc_offset=0.0),
    'BOLTS': dict(sc_density=60.0, sc_spacing=0.06, sc_size=1.0, sc_size_rand=0.0, sc_turn=0.0, sc_tilt=0.0,
                  sc_align=1.0, sc_slope=pi, sc_sink=0.0, sc_clump=0.0, sc_clump_size=2.0, sc_offset=0.0),
}
PRESET_NAMES = {k: n for k, n, _d in PRESET_ITEMS}
OP_WORD = {'SCATTER': "Fill", 'SCATTER_FACES': "on Faces", 'SCATTER_EDGES': "along Edges",
           'SCATTER_POINTS': "on Points", 'SCATTER_CENTERS': "on Face Centers"}


# ---------------------------------------------------------------------------
# the step: a mask attribute on what was selected (the geometry stays as it is)
# ---------------------------------------------------------------------------

def _domain(op):
    return {'SCATTER_FACES': 'FACE', 'SCATTER_CENTERS': 'FACE', 'SCATTER_EDGES': 'EDGE',
            'SCATTER_POINTS': 'VERT'}.get(op)


def _seq(bm, dom):
    return {'FACE': bm.faces, 'EDGE': bm.edges, 'VERT': bm.verts}[dom]


EDGE_N = "mako_sc_{}_n"         # along edges: the normal of the face the row sits on (per edge)
EDGE_S = "mako_sc_{}_s"         # …and the direction across the edge, onto that face


def _layers(bm, p):
    dom = _domain(p.op)
    if dom is None:
        return False
    seq = _seq(bm, dom)
    name = ATTR.format(p.sc_uid)
    made = False
    if seq.layers.float.get(name) is None:
        seq.layers.float.new(name)
        made = True
    if p.op == 'SCATTER_EDGES':
        for nm in (EDGE_N.format(p.sc_uid), EDGE_S.format(p.sc_uid)):
            if bm.edges.layers.float_vector.get(nm) is None:
                bm.edges.layers.float_vector.new(nm)
                made = True
    return made


def _edge_frames(bm, p):
    """For each selected edge: the face of the row (the neighbour with the most selected edges: the top of a box for
    a loop around it; ties by the most upward), its normal and the direction from the edge onto it."""
    nl = bm.edges.layers.float_vector.get(EDGE_N.format(p.sc_uid))
    sl = bm.edges.layers.float_vector.get(EDGE_S.format(p.sc_uid))
    if nl is None or sl is None:
        return
    sel = [e for e in bm.edges if e.select]
    cnt = {}
    for e in sel:
        for f in e.link_faces:
            cnt[f] = cnt.get(f, 0) + 1
    for e in bm.edges:
        e[nl] = (0.0, 0.0, 0.0)
        e[sl] = (0.0, 0.0, 0.0)
    for e in sel:
        a, b = e.verts[0].co, e.verts[1].co
        t = b - a
        if t.length < 1e-12:
            continue
        t.normalize()
        fs = list(e.link_faces)
        if not fs:
            e[nl] = (0.0, 0.0, 1.0)
            continue
        f = max(fs, key=lambda f_: (cnt.get(f_, 0), round(f_.normal.z, 4),
                                    tuple(round(c, 5) for c in f_.calc_center_median())))
        d = f.calc_center_median() - (a + b) / 2
        d -= t * d.dot(t)
        if d.length > 1e-12:
            d.normalize()
        e[nl] = f.normal.normalized()
        e[sl] = d


_area = {}          # (obj ptr, uid) -> area of the masked part (part space, m²): the count guard


def _step_fn(bm, p):
    obj = getattr(p, "id_data", None)
    dom = _domain(p.op)
    area = 0.0
    if dom is not None:
        seq = _seq(bm, dom)
        lay = seq.layers.float.get(ATTR.format(p.sc_uid))
        if lay is None:
            return False
        n = 0
        for x in seq:
            on = x.select
            x[lay] = 1.0 if on else 0.0
            if on:
                n += 1
                if dom == 'FACE':
                    area += x.calc_area()
        if not n:
            return False
        if p.op == 'SCATTER_EDGES':
            _edge_frames(bm, p)
    else:
        area = sum(f.calc_area() for f in bm.faces)
        if not len(bm.faces):
            return False
    if obj is not None:
        _area[(obj.as_pointer(), p.sc_uid)] = area
    return True


def _real_fn(bm, p):
    obj = getattr(p, "id_data", None)
    if obj is None:
        return True
    return any(s.op in SC_OPS and s.sc_uid == p.sc_uid for s in obj.modpro_hist.steps)


def _mods(st):
    """Pseudo modifier names: history.reconcile_mods hands them back as 'dropped' when the step is deleted."""
    return {f"\u2058scatter:{st.sc_uid}"} if st.op in SC_OPS else {f"\u2058scatter_real:{st.sc_uid}"}


HS.fields(FIELDS)
for _op, _title, _icon, _need in (('SCATTER', "Scatter", "sc_fill", None),
                                  ('SCATTER_FACES', "Scatter on Faces", "sc_faces", 'FACE'),
                                  ('SCATTER_EDGES', "Scatter along Edges", "sc_edges", 'EDGE'),
                                  ('SCATTER_POINTS', "Scatter on Points", "sc_points", 'VERT'),
                                  ('SCATTER_CENTERS', "Scatter on Face Centers", "sc_centers", 'FACE')):
    HS.kind(_op, _step_fn, _title, _icon,
            BALLOON_EDGE if _op == 'SCATTER_EDGES' else (BALLOON_PTS if _op in POINT_OPS else BALLOON),
            needs=_need, mods=_mods, layers=_layers)
HS.kind(REAL_OP, _real_fn, "Realize Scatter", "sc_realize", [("sr_mode", "As")], needs=None, mods=_mods)


# ---------------------------------------------------------------------------
# node group (built in Python; sockets found by identifier or name, so 4.5 … 5.x build the same graph)
# ---------------------------------------------------------------------------

def _N():
    from . import nature as NA
    return NA


INPUTS = [
    ("Surface", 'NodeSocketObject', None), ("Sources", 'NodeSocketCollection', None), ("Mode", 'NodeSocketInt', 0),
    ("Mask", 'NodeSocketString', ""), ("Edge Normal", 'NodeSocketString', ""), ("Edge Side", 'NodeSocketString', ""), ("Density", 'NodeSocketFloat', 4.0), ("Spacing", 'NodeSocketFloat', 0.3),
    ("Seed", 'NodeSocketInt', 0), ("Size", 'NodeSocketFloat', 1.0), ("Size Random", 'NodeSocketFloat', 0.4),
    ("Turn", 'NodeSocketFloat', 1.0), ("Tilt", 'NodeSocketFloat', 0.17), ("Align", 'NodeSocketFloat', 0.5),
    ("Max Slope", 'NodeSocketFloat', pi), ("Min Height", 'NodeSocketFloat', -1e6),
    ("Max Height", 'NodeSocketFloat', 1e6), ("Edge Fade", 'NodeSocketFloat', 0.0), ("Clumps", 'NodeSocketFloat', 0.0),
    ("Clump Size", 'NodeSocketFloat', 2.0), ("Sink", 'NodeSocketFloat', 0.0), ("Offset", 'NodeSocketFloat', 0.0),
    ("Avoid", 'NodeSocketCollection', None), ("Avoid Distance", 'NodeSocketFloat', 0.0),
    ("Display", 'NodeSocketInt', 0), ("Viewport", 'NodeSocketFloat', 1.0), ("Cam Cull", 'NodeSocketBool', False),
    ("Camera", 'NodeSocketObject', None), ("Cam Tan X", 'NodeSocketFloat', 1.0), ("Cam Tan Y", 'NodeSocketFloat', 1.0),
    ("Cam Far", 'NodeSocketFloat', 1e6), ("Realize", 'NodeSocketBool', False),
] + [(f"T{k}", 'NodeSocketFloat', 2.0) for k in range(1, MAX_SOURCES)]


def group():
    g = bpy.data.node_groups.get(GROUP)
    if g is not None and g.get("mako_v") == GROUP_VERSION:
        return g
    if g is not None:
        g.name = GROUP + " (old)"
    NA = _N()
    S, M, V = NA.S, None, None
    g = bpy.data.node_groups.new(GROUP, 'GeometryNodeTree')
    g["mako_v"] = GROUP_VERSION
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    for nm, tp, dv in INPUTS:
        sk = g.interface.new_socket(nm, in_out='INPUT', socket_type=tp)
        if dv is not None and hasattr(sk, "default_value"):
            sk.default_value = dv
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = g.nodes, g.links
    gi = N.new('NodeGroupInput')
    go = N.new('NodeGroupOutput')

    def I(n):
        return gi.outputs[n]

    def node(t, **kw):
        n = N.new(t)
        for k, v in kw.items():
            setattr(n, k, v)
        return n

    def link(a, b):
        L.new(a, b)

    def math_(op, a=None, b=None, c=None):
        n = node('ShaderNodeMath', operation=op)
        for i, v in enumerate((a, b, c)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                link(v, n.inputs[i])
        return n.outputs[0]

    def vmath(op, a=None, b=None, scale=None):
        n = node('ShaderNodeVectorMath', operation=op)
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (tuple, list)):
                n.inputs[i].default_value = v
            else:
                link(v, n.inputs[i])
        if scale is not None:
            sk = S(n.inputs, "Scale")
            if isinstance(scale, (int, float)):
                sk.default_value = scale
            else:
                link(scale, sk)
        return n.outputs[0] if op not in {'DOT_PRODUCT', 'LENGTH', 'DISTANCE'} else S(n.outputs, "Value")

    def cmp(op, a, b, dtype='FLOAT'):
        n = node('FunctionNodeCompare', data_type=dtype, operation=op)
        ins = NA.enabled_sockets(n.inputs)
        for sk, v in zip(ins[:2], (a, b)):
            if isinstance(v, (int, float)):
                sk.default_value = v
            else:
                link(v, sk)
        return S(n.outputs, "Result")

    def bool_(op, a, b=None):
        n = node('FunctionNodeBooleanMath', operation=op)
        link(a, n.inputs[0])
        if b is not None:
            if isinstance(b, bool):
                n.inputs[1].default_value = b
            else:
                link(b, n.inputs[1])
        return n.outputs[0]

    def rnd(kind, lo, hi, off):
        n = node('FunctionNodeRandomValue', data_type=kind)
        for nm, v in (("Min", lo), ("Max", hi)):
            sk = S(n.inputs, nm)
            if isinstance(v, (int, float)):
                sk.default_value = v
            else:
                link(v, sk)
        link(math_('ADD', I("Seed"), off), S(n.inputs, "Seed"))
        return S(n.outputs, "Value")

    def named(name, dtype='FLOAT'):
        n = node('GeometryNodeInputNamedAttribute', data_type=dtype)
        if isinstance(name, str):
            S(n.inputs, "Name").default_value = name
        else:
            link(name, S(n.inputs, "Name"))
        return S(n.outputs, "Attribute")

    def store(geo, name, value, domain='POINT', dtype='FLOAT_VECTOR'):
        n = node('GeometryNodeStoreNamedAttribute', data_type=dtype, domain=domain)
        link(geo, S(n.inputs, "Geometry"))
        S(n.inputs, "Name").default_value = name
        link(value, S(n.inputs, "Value"))
        return S(n.outputs, "Geometry")

    def separate(geo, sel, domain):
        n = node('GeometryNodeSeparateGeometry', domain=domain)
        link(geo, S(n.inputs, "Geometry"))
        link(sel, S(n.inputs, "Selection"))
        return S(n.outputs, "Selection")

    def switch(kind, sw, a, b):
        n = node('GeometryNodeSwitch', input_type=kind)
        link(sw, S(n.inputs, "Switch"))
        for nm, v in (("False", a), ("True", b)):
            sk = S(n.inputs, nm)
            if isinstance(v, (int, float, bool)):
                sk.default_value = v
            else:
                link(v, sk)
        return S(n.outputs, "Output")

    def clamp01(v):
        n = node('ShaderNodeClamp')
        link(v, n.inputs[0])
        return n.outputs[0]

    def sel_xyz(v, comp):
        n = node('ShaderNodeSeparateXYZ')
        link(v, n.inputs[0])
        return n.outputs[comp]

    pos = node('GeometryNodeInputPosition').outputs[0]
    mode = I("Mode")
    # --- the surface (evaluated, every modifier on it), in the layer's space
    sinf = node('GeometryNodeObjectInfo', transform_space='RELATIVE')
    link(I("Surface"), S(sinf.inputs, "Object"))
    surf = S(sinf.outputs, "Geometry")
    nrm = S(node('GeometryNodeInputNormal').outputs, "Normal")
    mask = named(I("Mask"))
    on_mask = cmp('GREATER_THAN', mask, 0.5)
    # --- A: fill (Poisson) on the whole part / faces / vertex group / paint
    is_faces = cmp('EQUAL', mode, 1, 'INT')
    is_vg = cmp('EQUAL', mode, 2, 'INT')
    fsel = switch('BOOLEAN', is_faces, True, on_mask)
    dfac = switch('FLOAT', bool_('OR', is_faces, is_vg), 1.0, mask)
    dist = node('GeometryNodeDistributePointsOnFaces', distribute_method='POISSON')
    link(surf, S(dist.inputs, "Mesh"))
    link(fsel, S(dist.inputs, "Selection"))
    link(I("Spacing"), S(dist.inputs, "Distance Min"))
    link(I("Density"), S(dist.inputs, "Density Max"))
    link(dfac, S(dist.inputs, "Density Factor"))
    link(I("Seed"), S(dist.inputs, "Seed"))
    fill = store(S(dist.outputs, "Points"), "sc_n", S(dist.outputs, "Normal"))
    # --- B: along the masked edges, one copy every Spacing (normal + side of the face the row sits on, per edge)
    surf_vn = store(surf, "sc_n", nrm)
    en_ = named(I("Edge Normal"), 'FLOAT_VECTOR')
    es_ = named(I("Edge Side"), 'FLOAT_VECTOR')
    surf_en = store(store(surf, "sc_n", en_, 'POINT'), "sc_s", es_, 'POINT')
    eg = separate(surf_en, on_mask, 'EDGE')
    m2c = node('GeometryNodeMeshToCurve')
    link(eg, S(m2c.inputs, "Mesh"))
    res = node('GeometryNodeResampleCurve')
    link(S(m2c.outputs, "Curve"), S(res.inputs, "Curve"))
    msk = S(res.inputs, "Mode")
    if msk is not None and getattr(msk, "type", "") == 'MENU':
        msk.default_value = 'Length'
    elif hasattr(res, "mode"):
        res.mode = 'LENGTH'
    link(math_('MAXIMUM', I("Spacing"), 0.001), S(res.inputs, "Length"))
    c2p = node('GeometryNodeCurveToPoints', mode='EVALUATED')
    link(S(res.outputs, "Curve"), S(c2p.inputs, "Curve"))
    edges = store(S(c2p.outputs, "Points"), "sc_t", S(c2p.outputs, "Tangent"))
    # --- C: at the masked vertices; D: at the masked faces' centres
    vg = separate(surf_vn, on_mask, 'POINT')
    m2p = node('GeometryNodeMeshToPoints', mode='VERTICES')
    link(vg, S(m2p.inputs, "Mesh"))
    surf_fn = store(surf, "sc_n", nrm, 'FACE')
    fg = separate(surf_fn, on_mask, 'FACE')
    m2pf = node('GeometryNodeMeshToPoints', mode='FACES')
    link(fg, S(m2pf.inputs, "Mesh"))
    pick = node('GeometryNodeIndexSwitch', data_type='GEOMETRY')
    while len([s for s in pick.inputs if s.name.isdigit()]) < 7:
        pick.index_switch_items.new()
    link(mode, S(pick.inputs, "Index"))
    slots = [s for s in pick.inputs if s.name.isdigit()]
    for k, src in enumerate((fill, fill, fill, fill, edges, S(m2p.outputs, "Points"), S(m2pf.outputs, "Points"))):
        link(src, slots[k])
    pts = S(pick.outputs, "Output")
    # --- the rules, per point: keep with a probability
    N_ = vmath('NORMALIZE', named("sc_n", 'FLOAT_VECTOR'))
    T_ = named("sc_t", 'FLOAT_VECTOR')
    selfo = node('GeometryNodeSelfObject')
    oself = node('GeometryNodeObjectInfo', transform_space='ORIGINAL')
    link(selfo.outputs[0], S(oself.inputs, "Object"))
    wrot = S(oself.outputs, "Rotation")
    inv = node('FunctionNodeInvertRotation')
    link(wrot, inv.inputs[0])
    upn = node('FunctionNodeRotateVector')
    S(upn.inputs, "Vector").default_value = (0, 0, 1)
    link(inv.outputs[0], S(upn.inputs, "Rotation"))
    up = upn.outputs[0]
    wn = node('FunctionNodeRotateVector')
    link(N_, S(wn.inputs, "Vector"))
    link(wrot, S(wn.inputs, "Rotation"))
    # slope: soft over 4°
    lo_cos = math_('COSINE', I("Max Slope"))
    slope_f = clamp01(math_('DIVIDE', math_('SUBTRACT', sel_xyz(wn.outputs[0], 2), lo_cos), 0.035))
    slope_f = switch('FLOAT', cmp('GREATER_EQUAL', I("Max Slope"), 3.1), slope_f, 1.0)
    # height band (world Z)
    wp = node('FunctionNodeTransformPoint')
    link(pos, S(wp.inputs, "Vector"))
    link(S(oself.outputs, "Transform"), S(wp.inputs, "Transform"))
    wz = sel_xyz(wp.outputs[0], 2)
    band = bool_('AND', cmp('GREATER_EQUAL', wz, I("Min Height")), cmp('LESS_EQUAL', wz, I("Max Height")))
    # edge fade: distance to the border of the area
    region = separate(surf, switch('BOOLEAN', is_faces, True, on_mask), 'FACE')
    en = node('GeometryNodeInputMeshEdgeNeighbors')
    border = separate(region, cmp('EQUAL', S(en.outputs, "Face Count"), 1, 'INT'), 'EDGE')
    prox = node('GeometryNodeProximity', target_element='EDGES')
    link(border, prox.inputs[0])
    bsize = node('GeometryNodeAttributeDomainSize', component='MESH')
    link(border, bsize.inputs[0])
    has_border = cmp('GREATER_THAN', S(bsize.outputs, "Edge Count"), 0, 'INT')
    edge_f = clamp01(math_('DIVIDE', S(prox.outputs, "Distance"), math_('MAXIMUM', I("Edge Fade"), 1e-6)))
    edge_f = switch('FLOAT', bool_('AND', has_border, cmp('GREATER_THAN', I("Edge Fade"), 0.0)), 1.0, edge_f)
    # clumps: patches of a noise
    nz = node('ShaderNodeTexNoise')
    link(vmath('SCALE', pos, scale=math_('DIVIDE', 1.0, math_('MAXIMUM', I("Clump Size"), 0.01))), S(nz.inputs, "Vector"))
    S(nz.inputs, "Detail").default_value = 1.0
    fac = S(nz.outputs, "Fac") or S(nz.outputs, "Factor")
    patch = clamp01(math_('ADD', math_('MULTIPLY', math_('SUBTRACT', fac, 0.5), 5.0), 0.5))
    clump_f = math_('ADD', math_('MULTIPLY', math_('SUBTRACT', patch, 1.0), I("Clumps")), 1.0)
    # paint strokes (the layer's own points): add (paint mode), erase (any mode), grow / shrink (size)
    strokes = I("Geometry")
    kind = named("sc_k", 'INT')

    def brush(k):
        sp = separate(strokes, cmp('EQUAL', kind, k, 'INT'), 'POINT')
        sn = node('GeometryNodeSampleNearest', domain='POINT')
        link(sp, S(sn.inputs, "Geometry"))
        link(pos, S(sn.inputs, "Sample Position"))
        idx = S(sn.outputs, "Index")

        def at(value, dtype):
            si = node('GeometryNodeSampleIndex', data_type=dtype, domain='POINT')
            link(sp, S(si.inputs, "Geometry"))
            link(value, S(si.inputs, "Value"))
            link(idx, S(si.inputs, "Index"))
            return S(si.outputs, "Value")
        d = vmath('DISTANCE', pos, at(pos, 'FLOAT_VECTOR'))
        r = math_('MAXIMUM', at(named("sc_r"), 'FLOAT'), 1e-6)
        w = clamp01(math_('SUBTRACT', 1.0, math_('DIVIDE', d, r)))
        w = math_('MULTIPLY', w, math_('SUBTRACT', 3.0, math_('MULTIPLY', w, 2.0)))       # smooth
        w = math_('MULTIPLY', w, math_('MULTIPLY', w, at(named("sc_s"), 'FLOAT')))
        cnt = node('GeometryNodeAttributeDomainSize', component='MESH')      # the strokes are loose vertices
        link(sp, cnt.inputs[0])
        return switch('FLOAT', cmp('GREATER_THAN', S(cnt.outputs, "Point Count"), 0, 'INT'), 0.0, w)
    add_w = brush(0)
    paint_f = switch('FLOAT', cmp('EQUAL', mode, 3, 'INT'), 1.0, clamp01(math_('MULTIPLY', add_w, 1.5)))
    erased = cmp('GREATER_THAN', brush(1), 0.02)
    grow = math_('SUBTRACT', math_('ADD', 1.0, brush(2)), math_('MULTIPLY', brush(3), 0.7))
    # avoid: distance to the faces of the avoid collection
    ainf = node('GeometryNodeCollectionInfo', transform_space='RELATIVE')
    link(I("Avoid"), S(ainf.inputs, "Collection"))
    areal = node('GeometryNodeRealizeInstances')
    link(S(ainf.outputs, "Instances"), S(areal.inputs, "Geometry"))
    aprox = node('GeometryNodeProximity', target_element='FACES')
    link(S(areal.outputs, "Geometry"), aprox.inputs[0])
    asize = node('GeometryNodeAttributeDomainSize', component='MESH')
    link(S(areal.outputs, "Geometry"), asize.inputs[0])
    # inside a closed avoid object counts as near (the nearest face looks away from the point)
    sns = node('GeometryNodeSampleNearestSurface', data_type='FLOAT_VECTOR')
    link(S(areal.outputs, "Geometry"), S(sns.inputs, "Mesh"))
    link(nrm, S(sns.inputs, "Value"))
    link(pos, S(sns.inputs, "Sample Position"))
    inside = cmp('LESS_THAN', vmath('DOT_PRODUCT', vmath('SUBTRACT', pos, S(aprox.outputs, "Position")),
                                    S(sns.outputs, "Value")), 0.0)
    near = bool_('AND', bool_('OR', cmp('LESS_THAN', S(aprox.outputs, "Distance"), I("Avoid Distance")), inside),
                 bool_('AND', cmp('GREATER_THAN', S(asize.outputs, "Face Count"), 0, 'INT'),
                       cmp('GREATER_THAN', I("Avoid Distance"), 0.0)))
    # camera: inside the view (Python passes tan of the half angles, margin included) and closer than Cam Far
    cinf = node('GeometryNodeObjectInfo', transform_space='RELATIVE')
    link(I("Camera"), S(cinf.inputs, "Object"))
    cinv = node('FunctionNodeInvertRotation')
    link(S(cinf.outputs, "Rotation"), cinv.inputs[0])
    cl = node('FunctionNodeRotateVector')
    link(vmath('SUBTRACT', pos, S(cinf.outputs, "Location")), S(cl.inputs, "Vector"))
    link(cinv.outputs[0], S(cl.inputs, "Rotation"))
    cx, cy = sel_xyz(cl.outputs[0], 0), sel_xyz(cl.outputs[1] if False else cl.outputs[0], 1)
    depth = math_('MULTIPLY', sel_xyz(cl.outputs[0], 2), -1.0)
    in_x = cmp('LESS_EQUAL', math_('ABSOLUTE', cx), math_('MULTIPLY', depth, I("Cam Tan X")))
    in_y = cmp('LESS_EQUAL', math_('ABSOLUTE', cy), math_('MULTIPLY', depth, I("Cam Tan Y")))
    in_z = bool_('AND', cmp('GREATER_THAN', depth, 0.0), cmp('LESS_EQUAL', depth, I("Cam Far")))
    seen = bool_('AND', bool_('AND', in_x, in_y), in_z)
    cam_ok = bool_('OR', bool_('NOT', I("Cam Cull")), seen)
    # viewport %
    isv = node('GeometryNodeIsViewport').outputs[0]
    vp_ok = bool_('OR', bool_('NOT', isv), cmp('LESS_THAN', rnd('FLOAT', 0.0, 1.0, 71), I("Viewport")))
    prob = math_('MULTIPLY', math_('MULTIPLY', math_('MULTIPLY', slope_f, edge_f), clump_f), paint_f)
    keep = cmp('LESS_THAN', rnd('FLOAT', 0.0, 1.0, 7), prob)
    keep = bool_('AND', keep, band)
    keep = bool_('AND', keep, bool_('NOT', erased))
    keep = bool_('AND', keep, bool_('NOT', near))
    keep = bool_('AND', keep, cam_ok)
    keep = bool_('AND', keep, vp_ok)
    dele = node('GeometryNodeDeleteGeometry', domain='POINT')
    link(pts, S(dele.inputs, "Geometry"))
    link(bool_('NOT', keep), S(dele.inputs, "Selection"))
    kept = S(dele.outputs, "Geometry")
    # --- rotation: up blended with the normal, then along the edge (edges), random turn and tilt
    mix = node('ShaderNodeMix', data_type='VECTOR')
    link(I("Align"), S(mix.inputs, "Factor"))
    link(up, S(mix.inputs, "A"))
    link(N_, S(mix.inputs, "B"))
    axis = vmath('NORMALIZE', S(mix.outputs, "Result"))
    a1 = node('FunctionNodeAlignRotationToVector', axis='Z')
    link(axis, S(a1.inputs, "Vector"))
    a2 = node('FunctionNodeAlignRotationToVector', axis='X', pivot_axis='Z')
    link(S(a1.outputs, "Rotation"), S(a2.inputs, "Rotation"))
    link(T_, S(a2.inputs, "Vector"))
    turn = node('FunctionNodeAxisAngleToRotation')
    S(turn.inputs, "Axis").default_value = (0, 0, 1)
    link(math_('MULTIPLY', rnd('FLOAT', 0.0, 2 * pi, 11), I("Turn")), S(turn.inputs, "Angle"))
    r1 = node('FunctionNodeRotateRotation', rotation_space='LOCAL')
    link(S(a2.outputs, "Rotation"), S(r1.inputs, "Rotation"))
    link(S(turn.outputs, "Rotation"), S(r1.inputs, "Rotate By"))
    ta = rnd('FLOAT', 0.0, 2 * pi, 19)
    tax = node('ShaderNodeCombineXYZ')
    link(math_('COSINE', ta), tax.inputs[0])
    link(math_('SINE', ta), tax.inputs[1])
    tilt = node('FunctionNodeAxisAngleToRotation')
    link(tax.outputs[0], S(tilt.inputs, "Axis"))
    link(math_('MULTIPLY', rnd('FLOAT', 0.0, 1.0, 23), I("Tilt")), S(tilt.inputs, "Angle"))
    r2 = node('FunctionNodeRotateRotation', rotation_space='LOCAL')
    link(S(r1.outputs, "Rotation"), S(r2.inputs, "Rotation"))
    link(S(tilt.outputs, "Rotation"), S(r2.inputs, "Rotate By"))
    rel = math_('MULTIPLY', math_('ADD', 1.0, math_('MULTIPLY', rnd('FLOAT', -1.0, 1.0, 53), I("Size Random"))), grow)
    rel = math_('MAXIMUM', rel, 0.0)
    scale = math_('MULTIPLY', rel, I("Size"))
    # sink along the up axis, side offset off the edge
    side = vmath('NORMALIZE', named("sc_s", 'FLOAT_VECTOR'))       # onto the face of the row (edges)
    off = vmath('ADD', vmath('SCALE', axis, scale=math_('MULTIPLY', math_('MULTIPLY', I("Sink"), rel), -1.0)),
                vmath('SCALE', side, scale=I("Offset")))
    setp = node('GeometryNodeSetPosition')
    link(kept, S(setp.inputs, "Geometry"))
    link(off, S(setp.inputs, "Offset"))
    placed = S(setp.outputs, "Geometry")
    # --- the sources, picked by weight (cumulative thresholds T1..T7)
    rp = rnd('FLOAT', 0.0, 1.0, 37)
    idx = None
    for k in range(1, MAX_SOURCES):
        b = math_('MULTIPLY', cmp('GREATER_THAN', rp, I(f"T{k}")), 1.0)
        idx = b if idx is None else math_('ADD', idx, b)
    ci = node('GeometryNodeCollectionInfo', transform_space='ORIGINAL')
    link(I("Sources"), S(ci.inputs, "Collection"))
    S(ci.inputs, "Separate Children").default_value = True
    S(ci.inputs, "Reset Children").default_value = True
    iop = node('GeometryNodeInstanceOnPoints')
    link(placed, S(iop.inputs, "Points"))
    link(S(ci.outputs, "Instances"), S(iop.inputs, "Instance"))
    S(iop.inputs, "Pick Instance").default_value = True
    f2i = node('FunctionNodeFloatToInt', rounding_mode='ROUND')
    link(idx, f2i.inputs[0])
    link(f2i.outputs[0], S(iop.inputs, "Instance Index"))
    link(S(r2.outputs, "Rotation"), S(iop.inputs, "Rotation"))
    link(scale, S(iop.inputs, "Scale"))
    inst = S(iop.outputs, "Instances")
    # display: dots in the viewport
    dots = node('GeometryNodeSetPointRadius')
    link(placed, S(dots.inputs, "Points"))
    link(math_('MAXIMUM', math_('MULTIPLY', scale, 0.05), 0.002), S(dots.inputs, "Radius"))
    as_dots = bool_('AND', isv, cmp('EQUAL', I("Display"), 1, 'INT'))
    shown = switch('GEOMETRY', as_dots, inst, S(dots.outputs, "Points"))
    real = node('GeometryNodeRealizeInstances')
    link(shown, S(real.inputs, "Geometry"))
    out = switch('GEOMETRY', I("Realize"), shown, S(real.outputs, "Geometry"))
    link(out, go.inputs[0])
    return g


# ---------------------------------------------------------------------------
# sources: the presets' own objects (kept out of the scene) or yours
# ---------------------------------------------------------------------------

def _lib(name):
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
    return c


def _hex_head(name, across=0.010, height=0.004, washer=True):
    """A hex bolt head (M6-ish: 10 mm across flats) with a thin washer, standing on z = 0."""
    bm = bmesh.new()
    r = across / 2 / math.cos(pi / 6)
    z0 = 0.0
    if washer:
        bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=across * 0.62, radius2=across * 0.62,
                              depth=height * 0.25, matrix=Matrix.Translation((0, 0, height * 0.125)))
        z0 = height * 0.25
    ret = bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=r, radius2=r, depth=height,
                                matrix=Matrix.Translation((0, 0, z0 + height / 2)))
    top = [v for v in ret["verts"] if v.co.z > z0 + height * 0.99]
    for v in top:                                    # a small chamfer on the top
        v.co.x *= 0.88
        v.co.y *= 0.88
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.data.materials.append(_metal())
    return ob


def _rivet(name, radius=0.004):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=8, radius=radius)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z < -1e-6], context='VERTS')
    for v in bm.verts:
        v.co.z *= 0.55
    bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary])
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    ob.data.materials.append(_metal())
    return ob


def _metal():
    m = bpy.data.materials.get("Mako Bolt Steel")
    if m is None:
        m = bpy.data.materials.new("Mako Bolt Steel")
        m.diffuse_color = (0.55, 0.56, 0.58, 1)
        m.metallic = 1.0
        m.roughness = 0.35
    return m


def preset_sources(preset):
    """[(object, weight)] of a preset: generated once into a library collection that is not in the scene."""
    NA = _N()
    if preset == 'ROCKS':
        c = NA.rock_library(6)
        return [(o, 1.0) for o in sorted(c.objects, key=lambda o: o.name)[:6]]
    if preset == 'GRASS':
        c = NA.grass_library(5)
        return [(o, 1.0) for o in sorted(c.objects, key=lambda o: o.name)[:5]]
    if preset == 'DEBRIS':
        c = _lib("Mako Debris")
        if len(c.objects) < 4:
            for i in range(len(c.objects), 4):
                o = NA.make_rock(f"Chip {i + 1}", 4000 + i * 31, 1.0, detail=1)
                c.objects.link(o)
        return [(o, 1.0) for o in sorted(c.objects, key=lambda o: o.name)[:4]]
    if preset == 'BOLTS':
        c = _lib("Mako Scatter Parts")
        have = {o.name: o for o in c.objects}
        hexo = have.get("Hex Head") or _hex_head("Hex Head")
        riv = have.get("Rivet Head") or _rivet("Rivet Head")
        for o in (hexo, riv):
            if o.name not in c.objects:
                c.objects.link(o)
        return [(hexo, 1.0), (riv, 0.0)]
    return []


def data(st):
    try:
        d = json.loads(st.data) if st.data else {}
    except ValueError:
        d = {}
    d.setdefault("src", [])
    d.setdefault("strokes", [])
    d.setdefault("avoid", [])
    return d


def set_data(st, d):
    from . import history as H
    prev = H._guard
    H._guard = True
    try:
        st.data = json.dumps(d, separators=(",", ":"))
    finally:
        H._guard = prev


def _set_fields(st, vals):
    from . import history as H
    prev = H._guard
    H._guard = True
    try:
        for k, v in vals.items():
            setattr(st, k, v)
    finally:
        H._guard = prev


def _resolve(entry):
    nm, kind = entry[0], entry[1] if len(entry) > 1 else "O"
    return (bpy.data.collections.get(nm) if kind == "C" else bpy.data.objects.get(nm)), kind


def set_sources(st, items):
    """items: [(object or collection, weight)] (at most 8)."""
    items = [(x, w) for x, w in items if x is not None][:MAX_SOURCES]
    d = data(st)
    d["src"] = [[x.name, "C" if isinstance(x, bpy.types.Collection) else "O"] for x, _w in items]
    set_data(st, d)
    _set_fields(st, {f"sc_w{i}": float(w) for i, (_x, w) in enumerate(items)})


def sources(st):
    """[(object / collection or None, weight, name)]."""
    out = []
    for i, e in enumerate(data(st)["src"][:MAX_SOURCES]):
        x, _k = _resolve(e)
        out.append((x, getattr(st, f"sc_w{i}"), e[0]))
    return out


# ---------------------------------------------------------------------------
# layers: one object per scatter step, a child of the surface
# ---------------------------------------------------------------------------

def is_layer(ob):
    return ob is not None and UID_KEY in ob.keys() and ob.get(SURF_KEY) is not None


def owner(ob):
    """(surface, step index) of a scatter layer (or of a realized copy's collection owner), else (None, -1)."""
    if not is_layer(ob):
        return None, -1
    surf = ob.parent if ob.parent is not None else bpy.data.objects.get(ob.get(SURF_KEY, ""))
    if surf is None or surf.type != 'MESH':
        return None, -1
    uid = int(ob[UID_KEY])
    for i, st in enumerate(surf.modpro_hist.steps):
        if st.op in SC_OPS and st.sc_uid == uid:
            return surf, i
    return surf, -1


def find_layer(obj, uid):
    for ch in obj.children:
        if ch.get(UID_KEY) == uid and is_layer(ch):
            return ch
    for o in bpy.data.objects:
        if o.get(UID_KEY) == uid and o.get(SURF_KEY) == obj.name and o.parent is None:
            return o
    return None


def layers_of(obj):
    return [ch for ch in obj.children if is_layer(ch)]


def _layer_name(obj, st):
    return f"{st.name} · {obj.name}"


def ensure_layer(obj, st):
    lay = find_layer(obj, st.sc_uid)
    if lay is None:
        me = bpy.data.meshes.new(_layer_name(obj, st))
        lay = bpy.data.objects.new(_layer_name(obj, st), me)
        colls = list(obj.users_collection) or [bpy.context.scene.collection]
        colls[0].objects.link(lay)
        lay.parent = obj
        lay.matrix_parent_inverse = Matrix.Identity(4)
        lay.matrix_basis = Matrix.Identity(4)
        lay[UID_KEY] = st.sc_uid
        lay[SURF_KEY] = obj.name
        lay.hide_render = False
    mod = lay.modifiers.get(MOD)
    if mod is None or mod.type != 'NODES':
        mod = lay.modifiers.new(MOD, 'NODES')
    if mod.node_group is None or mod.node_group.name != GROUP or mod.node_group.get("mako_v") != GROUP_VERSION:
        mod.node_group = group()
    if lay.get(SURF_KEY) != obj.name:
        lay[SURF_KEY] = obj.name
    if lay.get("mako_sc_name") != st.name:          # the step renamed (or named after it was made): the layer too
        lay.name = _layer_name(obj, st)
        lay["mako_sc_name"] = st.name
    return lay


def _src_coll(obj, st):
    name = SRC_COLL.format(f"{obj.name}.{st.sc_uid}")
    c = bpy.data.collections.get(name)
    if c is None:
        c = bpy.data.collections.new(name)
    return c


def _sync_sources(obj, st, lay):
    """The step's sources into its own collection, in order; returns the cumulative thresholds T1..T7."""
    c = _src_coll(obj, st)
    srcs = [(x, w) for x, w, _n in sources(st) if x is not None and x is not obj and x is not lay]
    want = [x for x, _w in srcs]
    have = list(c.objects) + list(c.children)
    if have != want:
        for o in list(c.objects):
            c.objects.unlink(o)
        for ch in list(c.children):
            c.children.unlink(ch)
        for x in want:
            try:
                if isinstance(x, bpy.types.Collection):
                    c.children.link(x)
                else:
                    c.objects.link(x)
            except RuntimeError:
                pass
    # Collection Info lists the objects first, then the child collections: the thresholds follow that order
    order = [(x, w) for x, w in srcs if not isinstance(x, bpy.types.Collection)] + \
            [(x, w) for x, w in srcs if isinstance(x, bpy.types.Collection)]
    ws = [max(0.0, w) for _x, w in order]
    tot = sum(ws)
    th = []
    if tot <= 0:
        ws = [1.0] * len(order)
        tot = float(len(order)) or 1.0
    acc = 0.0
    for k in range(1, MAX_SOURCES):
        if k < len(ws):
            acc += ws[k - 1]
            th.append(acc / tot)
        else:
            th.append(2.0)
    return c, th


def _avoid_coll(obj, st):
    names = data(st)["avoid"]
    name = f"Mako Scatter Avoid {obj.name}.{st.sc_uid}"
    c = bpy.data.collections.get(name)
    if not names:
        return None
    if c is None:
        c = bpy.data.collections.new(name)
    want = [o for o in (bpy.data.objects.get(n) for n in names) if o is not None]
    if list(c.objects) != want:
        for o in list(c.objects):
            c.objects.unlink(o)
        for o in want:
            c.objects.link(o)
    return c


def write_strokes(lay, st):
    """The paint strokes (part space: [x, y, z, radius, kind, strength]) as the layer's points."""
    strokes = data(st)["strokes"]
    key = str(zlib.crc32(json.dumps(strokes, separators=(",", ":")).encode()))
    if lay.get("mako_sc_strokes") == key and len(lay.data.vertices) == len(strokes):
        return
    me = lay.data
    bm = bmesh.new()
    rl = bm.verts.layers.float.new("sc_r")
    sl = bm.verts.layers.float.new("sc_s")
    kl = bm.verts.layers.int.new("sc_k")
    for s in strokes:
        v = bm.verts.new(s[:3])
        v[rl] = float(s[3])
        v[kl] = int(s[4])
        v[sl] = float(s[5]) if len(s) > 5 else 1.0
    bm.to_mesh(me)
    bm.free()
    me.update()
    lay["mako_sc_strokes"] = key


def _scales(obj):
    m = obj.matrix_world.to_3x3()
    sx, sy, sz = (m.col[i].length for i in range(3))
    lin = max((abs(sx * sy * sz)) ** (1.0 / 3.0), 1e-9)
    return lin


def _camera(context):
    sc = context.scene
    cam = sc.camera
    if cam is None or cam.type != 'CAMERA':
        return None, 1.0, 1.0
    r = sc.render
    try:
        fx, fy = cam.data.angle_x, cam.data.angle_y
        ax = r.resolution_x * r.pixel_aspect_x
        ay = r.resolution_y * r.pixel_aspect_y
        if cam.data.sensor_fit == 'AUTO':
            a = cam.data.angle
            if ax >= ay:
                fx, fy = a, 2 * math.atan(math.tan(a / 2) * ay / max(ax, 1))
            else:
                fy, fx = a, 2 * math.atan(math.tan(a / 2) * ax / max(ay, 1))
    except AttributeError:
        fx = fy = radians(60)
    k = 1.15                                           # a margin around the frame (shadows, motion)
    return cam, math.tan(fx / 2) * k, math.tan(fy / 2) * k


def _set(mod, name, value):
    _N().set_input(mod, name, value)


def _get(mod, name):
    return _N().get_input(mod, name)


def _set_if(mod, name, value):
    try:
        cur = _get(mod, name)
    except Exception:
        cur = None
    if isinstance(value, float) and isinstance(cur, float):
        if abs(cur - value) <= 1e-9 * max(1.0, abs(value)):
            return
    elif cur == value:
        return
    _set(mod, name, value)


def _scatter_visible(h, i):
    st = h.steps[i]
    if not st.enabled or st.broken:
        return False
    from . import history as H
    if hasattr(H, "failed_there") and False:
        return False
    return True


def realized_by(h, uid):
    for st in h.steps:
        if st.op == REAL_OP and st.sc_uid == uid and st.enabled:
            return st
    return None


NOTES = {}           # (obj name, uid) -> a short note for the panel ("density lowered: 3M max")


def sync_step(obj, st, context=None):
    context = context or bpy.context
    lay = ensure_layer(obj, st)
    write_strokes(lay, st)
    mod = lay.modifiers[MOD]
    lin = _scales(obj)
    c, th = _sync_sources(obj, st, lay)
    mode = MODES[st.op]
    if st.op == 'SCATTER':
        mode = {'SURFACE': 0, 'VGROUP': 2, 'PAINT': 3}[st.sc_mode]
    mask = st.sc_vgroup if mode == 2 else ATTR.format(st.sc_uid)
    dens = st.sc_density * lin * lin
    area = _area.get((obj.as_pointer(), st.sc_uid))
    note = ""
    if area is not None and mode in (0, 1, 2, 3) and dens * area > MAX_POINTS:
        dens = MAX_POINTS / max(area, 1e-9)
        note = f"Density lowered: at most {MAX_POINTS // 1_000_000}M copies"
    NOTES[(obj.name, st.sc_uid)] = note
    cam, tx, ty = _camera(context) if st.sc_cam else (None, 1.0, 1.0)
    vals = {"Surface": obj, "Sources": c, "Mode": mode, "Mask": mask, "Density": dens,
            "Edge Normal": EDGE_N.format(st.sc_uid), "Edge Side": EDGE_S.format(st.sc_uid),
            "Spacing": st.sc_spacing / lin, "Seed": st.sc_seed, "Size": st.sc_size / lin,
            "Size Random": st.sc_size_rand, "Turn": st.sc_turn, "Tilt": st.sc_tilt,
            "Align": st.sc_align, "Max Slope": st.sc_slope, "Min Height": st.sc_hmin, "Max Height": st.sc_hmax,
            "Edge Fade": st.sc_edge / lin if mode in (0, 1, 2, 3) else 0.0,
            "Clumps": st.sc_clump if mode in (0, 1, 2, 3) else 0.0, "Clump Size": st.sc_clump_size / lin,
            "Sink": st.sc_sink / lin, "Offset": st.sc_offset / lin if mode == 4 else 0.0,
            "Avoid": _avoid_coll(obj, st), "Avoid Distance": st.sc_avoid / lin,
            "Display": 1 if st.sc_display == 'POINTS' else 0, "Viewport": st.sc_view,
            "Cam Cull": bool(st.sc_cam and cam is not None), "Camera": cam, "Cam Tan X": tx, "Cam Tan Y": ty,
            "Cam Far": st.sc_cam_far / lin}
    for k in range(1, MAX_SOURCES):
        vals[f"T{k}"] = th[k - 1]
    for k, v in vals.items():
        _set_if(mod, k, v)
    want_disp = 'BOUNDS' if st.sc_display == 'BOUNDS' else 'TEXTURED'
    if lay.display_type != want_disp:
        lay.display_type = want_disp
    h = obj.modpro_hist
    show = st.enabled and not st.broken and realized_by(h, st.sc_uid) is None
    if mod.show_viewport != show:
        mod.show_viewport = show
    if mod.show_render != show:
        mod.show_render = show
    return lay


def _fix_uids(obj):
    """A duplicated step (History › Duplicate) brings its uid along: give the copy its own (and its own layer)."""
    h = obj.modpro_hist
    seen, changed = set(), False
    for st in h.steps:
        if st.op not in SC_OPS:
            continue
        if st.sc_uid in seen:
            _set_fields(st, {"sc_uid": next_uid(obj)})
            changed = True
        seen.add(st.sc_uid)
    return changed


def next_uid(obj):
    used = {s.sc_uid for s in obj.modpro_hist.steps if s.op in SC_OPS}
    used |= {int(ch.get(UID_KEY, -1)) for ch in layers_of(obj)}
    i = 1
    while i in used:
        i += 1
    return i


_busy = [False]


def sync(obj, dropped=(), context=None):
    """Every scatter layer of obj made to match its step (after a History rebuild)."""
    if obj is None or obj.type != 'MESH' or _busy[0]:
        return
    _busy[0] = True
    try:
        h = obj.modpro_hist
        if _fix_uids(obj):
            from . import history as H
            H.replay(obj, check_manual=False)
        for name in dropped:
            if name.startswith("\u2058scatter:"):
                uid = int(name.rsplit(":", 1)[1])
                if not any(s.op in SC_OPS and s.sc_uid == uid for s in h.steps):
                    remove_layer(obj, uid)
            elif name.startswith("\u2058scatter_real:"):
                uid = int(name.rsplit(":", 1)[1])
                if realized_by(h, uid) is None:
                    unrealize(obj, uid)
        for st in h.steps:
            if st.op in SC_OPS:
                sync_step(obj, st, context)
        for st in h.steps:
            if st.op == REAL_OP:
                sc = next((s for s in h.steps if s.op in SC_OPS and s.sc_uid == st.sc_uid), None)
                if st.enabled and sc is not None and sc.enabled and not sc.broken:
                    realize(obj, sc, st, context)
                else:
                    unrealize(obj, st.sc_uid)
                    if sc is not None:
                        sync_step(obj, sc, context)
    finally:
        _busy[0] = False


def remove_layer(obj, uid):
    unrealize(obj, uid)
    lay = find_layer(obj, uid)
    if lay is not None:
        me = lay.data
        bpy.data.objects.remove(lay)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
    for nm in (SRC_COLL.format(f"{obj.name}.{uid}"), f"Mako Scatter Avoid {obj.name}.{uid}"):
        c = bpy.data.collections.get(nm)
        if c is not None and c.users == 0:
            bpy.data.collections.remove(c)
    _area.pop((obj.as_pointer(), uid), None)


# ---------------------------------------------------------------------------
# Realize: the copies as real objects (or one mesh), kept in sync while the step is on
# ---------------------------------------------------------------------------

def instances(lay, context=None):
    """[(4x4 matrix in world space, object or collection)] of a layer's copies (as evaluated now)."""
    context = context or bpy.context
    dg = context.evaluated_depsgraph_get()
    ev = lay.evaluated_get(dg)
    out = []
    GS = getattr(bpy.types, "GeometrySet", None)
    if GS is not None and hasattr(GS, "from_evaluated_object"):
        gs = GS.from_evaluated_object(ev)
        pc = gs.instances_pointcloud()
        refs = gs.instance_references()
        if pc is None:
            return out
        n = len(pc.points)
        if not n:
            return out
        import numpy as np
        tr = np.empty(n * 16, dtype=np.float32)
        pc.attributes["instance_transform"].data.foreach_get("value", tr)
        ri = np.zeros(n, dtype=np.int32)
        a = pc.attributes.get(".reference_index")
        if a is not None:
            a.data.foreach_get("value", ri)
        tr = tr.reshape(n, 4, 4)
        mw = lay.matrix_world
        for k in range(n):
            m = Matrix(tr[k].tolist()).transposed()
            ref = refs[ri[k]] if 0 <= ri[k] < len(refs) else None
            out.append((mw @ m, getattr(ref, "original", ref)))
        return out
    for inst in dg.object_instances:                  # older Blender: the depsgraph's instance list
        if inst.is_instance and inst.parent is not None and inst.parent.original == lay:
            out.append((inst.matrix_world.copy(), inst.object.original))
    return out


def dots(lay, context=None):
    """World positions of a layer shown as dots (Display: Points), else []."""
    context = context or bpy.context
    GS = getattr(bpy.types, "GeometrySet", None)
    if GS is None or not hasattr(GS, "from_evaluated_object"):
        return []
    gs = GS.from_evaluated_object(lay.evaluated_get(context.evaluated_depsgraph_get()))
    pc = gs.pointcloud
    if pc is None or not len(pc.points):
        return []
    mw = lay.matrix_world
    return [(mw @ p.co)[:] for p in pc.points]


def _real_coll(obj, uid):
    lay = find_layer(obj, uid)
    nm = REAL_COLL.format(lay.name if lay is not None else f"Scatter {uid} · {obj.name}")
    return bpy.data.collections.get(nm), nm


def unrealize(obj, uid):
    c, _nm = _real_coll(obj, uid)
    lay = find_layer(obj, uid)
    if lay is not None and REAL_KEY in lay.keys():
        del lay[REAL_KEY]
    if c is None:
        return
    for o in list(c.objects):
        me = o.data if o.type == 'MESH' and o.get("mako_sc_joined") else None
        bpy.data.objects.remove(o)
        if me is not None and me.users == 0:
            bpy.data.meshes.remove(me)
    bpy.data.collections.remove(c)


def _real_sig(obj, sc, rs):
    from . import history as H
    return str(hash((H._step_key(sc), obj.modpro_hist.result_sig, rs.sr_mode, tuple(map(tuple, obj.matrix_world)))))


def realize(obj, sc, rs, context=None):
    context = context or bpy.context
    lay = ensure_layer(obj, sc)
    sig = _real_sig(obj, sc, rs)
    c, nm = _real_coll(obj, sc.sc_uid)
    if c is not None and lay.get(REAL_KEY) == sig:
        mod = lay.modifiers[MOD]
        if mod.show_viewport or mod.show_render:
            mod.show_viewport = mod.show_render = False
        return c
    unrealize(obj, sc.sc_uid)
    mod = lay.modifiers[MOD]
    mod.show_viewport = mod.show_render = True
    vp = _get(mod, "Viewport")
    disp = _get(mod, "Display")
    _set(mod, "Viewport", 1.0)
    _set(mod, "Display", 0)
    lay.update_tag()
    c = bpy.data.collections.new(nm)
    parent = (list(obj.users_collection) or [context.scene.collection])[0]
    parent.children.link(c)
    try:
        if rs.sr_mode == 'MESH':
            _set(mod, "Realize", True)
            lay.update_tag()
            dg = context.evaluated_depsgraph_get()
            ev = lay.evaluated_get(dg)
            me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
            me.name = nm
            ob = bpy.data.objects.new(nm, me)
            ob.matrix_world = lay.matrix_world
            ob["mako_sc_joined"] = True
            c.objects.link(ob)
            _set(mod, "Realize", False)
        else:
            for k, (m, ref) in enumerate(instances(lay, context)):
                if ref is None:
                    continue
                if isinstance(ref, bpy.types.Collection):
                    ob = bpy.data.objects.new(f"{ref.name}.{k:05d}", None)
                    ob.instance_type = 'COLLECTION'
                    ob.instance_collection = ref
                else:
                    ob = bpy.data.objects.new(f"{ref.name}.{k:05d}", ref.data)
                ob.matrix_world = m
                c.objects.link(ob)
    finally:
        _set(mod, "Viewport", vp if vp is not None else 1.0)
        _set(mod, "Display", disp if disp is not None else 0)
    mod.show_viewport = mod.show_render = False
    lay[REAL_KEY] = sig
    return c


# ---------------------------------------------------------------------------
# History glue: after every rebuild the layers follow their steps
# ---------------------------------------------------------------------------

def _vg_indices(obj):
    """The vertex groups (indices) a Scatter › Vertex Group step of obj reads."""
    out = []
    for st in obj.modpro_hist.steps:
        if st.op == 'SCATTER' and st.sc_mode == 'VGROUP' and st.sc_vgroup:
            vg = obj.vertex_groups.get(st.sc_vgroup)
            if vg is not None and vg.index not in out:
                out.append(vg.index)
    return out


def carry_weights(obj, bm):
    """Scatter › Vertex Group follows the group as it is painted NOW. A History rebuild starts from the base (the mesh
    when the History began, or the procedural shape), whose weights are old or missing: just before the rebuilt mesh
    replaces the part, the weights of the groups a scatter reads are read off the live part and put on the new mesh by
    position: the same vertex gets its own weight back, a new or moved one the weight interpolated on the nearest face
    of the live part (an Inset, a Subdivide, an Extrude earlier in the History keep the painted area)."""
    if obj is None or getattr(obj, "type", None) != 'MESH' or not len(bm.verts):
        return False
    gis = _vg_indices(obj)
    if not gis:
        return False
    me = obj.data
    if obj.mode == 'EDIT':
        old, own = bmesh.from_edit_mesh(me), False
    else:
        old, own = bmesh.new(), True
        old.from_mesh(me)
    try:
        n_old = len(old.verts)
        if not n_old:
            return False
        old.verts.ensure_lookup_table()
        old.verts.index_update()
        dl = old.verts.layers.deform.active
        W = {gi: [0.0] * n_old for gi in gis}
        if dl is not None:
            for v in old.verts:
                d = v[dl]
                for gi in gis:
                    W[gi][v.index] = d.get(gi, 0.0)
        new = list(bm.verts)
        lo = Vector((min(v.co.x for v in old.verts), min(v.co.y for v in old.verts), min(v.co.z for v in old.verts)))
        hi = Vector((max(v.co.x for v in old.verts), max(v.co.y for v in old.verts), max(v.co.z for v in old.verts)))
        eps = max((hi - lo).length, 1e-6) * 1e-6
        if len(new) == n_old and all((a.co - b.co).length_squared <= eps * eps for a, b in zip(new, old.verts)):
            src = [((i, 1.0),) for i in range(n_old)]           # same vertices (a value changed, same topology)
        else:
            from mathutils import kdtree
            from mathutils.bvhtree import BVHTree
            from mathutils.interpolate import poly_3d_calc
            kd = kdtree.KDTree(n_old)
            for v in old.verts:
                kd.insert(v.co, v.index)
            kd.balance()
            old.faces.ensure_lookup_table()
            bvh = BVHTree.FromBMesh(old) if len(old.faces) else None
            src = []
            for v in new:
                _c, i, dist = kd.find(v.co)
                if dist <= eps or bvh is None:
                    src.append(((i, 1.0),))
                    continue
                loc, _n, fi, _d = bvh.find_nearest(v.co)
                if fi is None:
                    src.append(((i, 1.0),))
                    continue
                fv = old.faces[fi].verts
                ws = poly_3d_calc([x.co for x in fv], loc)
                src.append(tuple((x.index, w) for x, w in zip(fv, ws)))
        dn = bm.verts.layers.deform.verify()
        for v, s in zip(bm.verts, src):
            d = v[dn]
            for gi in gis:
                w = sum(W[gi][i] * f for i, f in s)
                if w > 1e-6:
                    d[gi] = min(1.0, w)
                elif gi in d:
                    del d[gi]
        return True
    finally:
        if own:
            old.free()


def _install():
    from . import history as H
    if getattr(H, "_mako_scatter", False):
        return
    H._mako_scatter = True
    H._KEEPS_ORDER |= SC_OPS | {REAL_OP}
    orig_w = H.write_bm

    def write_bm(obj, bm, _o=orig_w):
        try:
            carry_weights(obj, bm)
        except Exception as e:              # a scatter must never break the History
            print("Mako scatter (weights):", e)
        return _o(obj, bm)
    H.write_bm = write_bm
    H._mako_scatter_orig_w = orig_w
    orig = H.reconcile_mods

    def reconcile_mods(obj, dropped=(), _o=orig):
        _o(obj, dropped)
        if any(s.op in SC_OPS or s.op == REAL_OP for s in obj.modpro_hist.steps) or \
                any(str(d).startswith("\u2058scatter") for d in dropped) or layers_of(obj):
            try:
                sync(obj, dropped)
            except Exception as e:          # a scatter must never break the History
                print("Mako scatter:", e)
    H.reconcile_mods = reconcile_mods
    H._mako_scatter_orig = orig


def _uninstall():
    from . import history as H
    if getattr(H, "_mako_scatter", False):
        H.reconcile_mods = H._mako_scatter_orig
        if getattr(H, "_mako_scatter_orig_w", None) is not None:
            H.write_bm = H._mako_scatter_orig_w
            H._mako_scatter_orig_w = None
        H._mako_scatter = False


# ---------------------------------------------------------------------------
# what the tools act on
# ---------------------------------------------------------------------------

def surface_of(context):
    """The surface the Scatter tools work on: the active mesh, or the owner of an active scatter layer."""
    ob = context.active_object
    if ob is None:
        return None
    if is_layer(ob):
        s, _i = owner(ob)
        return s
    return ob if ob.type == 'MESH' else None


def active_step(context, obj=None):
    """(surface, step index) of the scatter the drawers edit: the picked History step, else the newest scatter."""
    ob = context.active_object
    if obj is None and is_layer(ob):
        s, i = owner(ob)
        if s is not None and i >= 0:
            return s, i
    obj = obj or surface_of(context)
    if obj is None:
        return None, -1
    h = obj.modpro_hist
    if 0 <= h.active < len(h.steps) and h.steps[h.active].op in SC_OPS:
        return obj, h.active
    if 0 <= h.active < len(h.steps) and h.steps[h.active].op == REAL_OP:
        uid = h.steps[h.active].sc_uid
        for i, st in enumerate(h.steps):
            if st.op in SC_OPS and st.sc_uid == uid:
                return obj, i
    for i in range(len(h.steps) - 1, -1, -1):
        if h.steps[i].op in SC_OPS:
            return obj, i
    return obj, -1


def count(obj, st, context=None):
    lay = find_layer(obj, st.sc_uid)
    if lay is None:
        return 0
    try:
        return len(instances(lay, context))
    except Exception:
        return 0


def _hist_ok(obj):
    from . import history as H
    return H.not_editable(obj)


# ---------------------------------------------------------------------------
# operators
# ---------------------------------------------------------------------------

def _picked_sources(context, surf):
    out = []
    for o in context.selected_objects:
        if o is surf or is_layer(o) or o.type not in {'MESH', 'CURVE', 'FONT', 'META', 'SURFACE', 'EMPTY'}:
            continue
        if o.type == 'EMPTY' and o.instance_collection is not None:
            out.append((o.instance_collection, 1.0))
        elif o.type != 'EMPTY':
            out.append((o, 1.0))
    return out[:MAX_SOURCES]


def _edit_selection(context, obj, dom):
    if obj.mode != 'EDIT':
        return 0
    bm = bmesh.from_edit_mesh(obj.data)
    seq = {'FACE': bm.faces, 'EDGE': bm.edges, 'VERT': bm.verts}[dom]
    return sum(1 for x in seq if x.select)


def add_scatter(context, op='SCATTER', preset='AUTO', mode='SURFACE', srcs=None, name=None, **vals):
    """Add a scatter step on the active surface; returns (surface, step) or (None, why)."""
    from . import history as H
    surf = surface_of(context)
    if surf is None:
        return None, "Select the surface (a mesh) first"
    why = H.not_editable(surf)
    if why:
        return None, why
    if context.view_layer.objects.active is not surf:
        context.view_layer.objects.active = surf
    if preset == 'AUTO':
        preset = 'BOLTS' if op in POINT_OPS else 'ROCKS'
    if srcs is None:
        srcs = _picked_sources(context, surf)
    if srcs:
        preset_vals = dict(PRESETS.get(preset if preset != 'CUSTOM' else 'ROCKS'))
    else:
        preset_vals = dict(PRESETS[preset if preset in PRESETS else 'ROCKS'])
    params = dict(preset_vals)
    params.update(sc_uid=next_uid(surf), sc_preset=preset if not srcs else 'CUSTOM', sc_mode=mode)
    if op != 'SCATTER':
        params.pop("sc_mode")
    params.update(vals)
    # a step works on the selection: Object Mode = the whole part (records "all")
    st = H.add_step(context, op, **params)
    if st is None:
        return None, H.last_error[0] or "This scatter doesn't fit the selection"
    _set_fields(st, params)             # real scale must not stretch the preset's meters / the height band
    if not srcs:
        srcs = preset_sources(preset if preset in PRESETS else 'ROCKS')
    set_sources(st, srcs)
    H.replay(surf, check_manual=False)
    look = PRESET_NAMES.get(st.sc_preset, "Scatter") if st.sc_preset != 'CUSTOM' else \
        (srcs[0][0].name if len(srcs) == 1 else "Mix")
    word = {'VGROUP': "on Group", 'PAINT': "Painted"}.get(mode) if op == 'SCATTER' else None
    _set_fields(st, {"name": name or f"{look} {word or OP_WORD.get(op, '')}".strip()})
    sync(surf, context=context)
    return surf, st


def _undo_safe_sync(context):
    s = surface_of(context)
    if s is not None:
        sync(s, context=context)


class MODPRO_OT_scatter_add(bpy.types.Operator):
    """Scatter copies over the part: a live History step (density, spacing, size, rules stay editable)"""
    bl_idname = "modpro.scatter_add"
    bl_label = "Scatter"
    bl_options = {'REGISTER', 'UNDO'}

    where: EnumProperty(name="Where", default='FILL', items=[
        ('FILL', "Fill", "The whole part (Object Mode) or the selected faces (Edit Mode)"),
        ('EDGES', "Along Edges", "A row along the selected edges (Edit Mode): bolts, rivets"),
        ('POINTS', "On Points", "One copy on each selected vertex (Edit Mode)"),
        ('CENTERS', "Face Centers", "One copy in the middle of each selected face (Edit Mode)"),
        ('VGROUP', "Vertex Group", "Where the active vertex group is painted")])
    preset: EnumProperty(name="Look", default='AUTO', items=[('AUTO', "Auto", "Rocks to fill, bolts on edges and "
                                                                               "points; your selected objects if any")]
                         + PRESET_ITEMS[:4])

    @classmethod
    def description(cls, context, props):
        return {'FILL': "Fill the part with copies (Object Mode: everywhere · Edit Mode: on the selected faces). "
                        "Selected objects become the sources, else rocks",
                'EDGES': "A row of copies along the selected edges (Edit Mode): bolts, rivets, studs",
                'POINTS': "A copy on each selected vertex (Edit Mode)",
                'CENTERS': "A copy in the middle of each selected face (Edit Mode)",
                'VGROUP': "Fill where the active vertex group is painted (its weight thins them out)"}[props.where]

    @classmethod
    def poll(cls, context):
        s = surface_of(context)
        if s is None:
            cls.poll_message_set("Select the surface (a mesh)")
            return False
        return True

    def execute(self, context):
        surf = surface_of(context)
        op, mode, extra = 'SCATTER', 'SURFACE', {}
        w = self.where
        if w == 'FILL' and surf.mode == 'EDIT' and _edit_selection(context, surf, 'FACE'):
            op = 'SCATTER_FACES'
        elif w == 'EDGES':
            op = 'SCATTER_EDGES'
        elif w == 'POINTS':
            op = 'SCATTER_POINTS'
        elif w == 'CENTERS':
            op = 'SCATTER_CENTERS'
        elif w == 'VGROUP':
            vg = surf.vertex_groups.active
            if vg is None:
                self.report({'WARNING'}, "The part has no vertex group: paint one first (Weight Paint)")
                return {'CANCELLED'}
            mode, extra = 'VGROUP', {"sc_vgroup": vg.name}
        need = _domain(op)
        if need is not None and _edit_selection(context, surf, need) == 0:
            what = {'FACE': "faces", 'EDGE': "edges", 'VERT': "vertices"}[need]
            self.report({'WARNING'}, f"Edit Mode: select the {what} first")
            return {'CANCELLED'}
        got, st = add_scatter(context, op, self.preset, mode, **extra)
        if got is None:
            self.report({'WARNING'}, st)
            return {'CANCELLED'}
        self.report({'INFO'}, f"{st.name}: a History step · its values are in the balloon and the Scatter tab")
        return {'FINISHED'}


class MODPRO_OT_scatter_preset(bpy.types.Operator):
    """Rocks, Grass, Debris or Bolts: on the picked scatter it changes the look (sources and values); with no
    scatter yet it fills the part (Edit Mode: the selected faces)"""
    bl_idname = "modpro.scatter_preset"
    bl_label = "Scatter Preset"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Look", items=PRESET_ITEMS[:4])
    new: BoolProperty(name="New Scatter", default=True, description="Add a new scatter (off: change the picked one)")

    @classmethod
    def description(cls, context, props):
        return dict((k, f"{n}: {d}. Fills the part (Edit Mode: the selected faces) as a new History step")
                    for k, n, d in PRESET_ITEMS)[props.preset]

    @classmethod
    def poll(cls, context):
        return surface_of(context) is not None

    def execute(self, context):
        if not self.new:
            surf, i = active_step(context)
            if surf is None or i < 0:
                self.report({'WARNING'}, "No scatter to change")
                return {'CANCELLED'}
            st = surf.modpro_hist.steps[i]
            apply_preset(surf, st, self.preset)
            return {'FINISHED'}
        surf = surface_of(context)
        op = 'SCATTER_FACES' if surf.mode == 'EDIT' and _edit_selection(context, surf, 'FACE') else 'SCATTER'
        got, st = add_scatter(context, op, self.preset, srcs=[])
        if got is None:
            self.report({'WARNING'}, st)
            return {'CANCELLED'}
        return {'FINISHED'}


def apply_preset(surf, st, preset):
    from . import history as H
    vals = dict(PRESETS[preset])
    if st.op in POINT_OPS:
        vals.pop("sc_density", None)
    vals["sc_preset"] = preset
    _set_fields(st, vals)
    set_sources(st, preset_sources(preset))
    H.replay(surf, check_manual=False)


def _ray_to_surface(context, surf, region, rv3d, coord):
    from bpy_extras import view3d_utils
    o = view3d_utils.region_2d_to_origin_3d(region, rv3d, coord)
    d = view3d_utils.region_2d_to_vector_3d(region, rv3d, coord)
    mi = surf.matrix_world.inverted()
    lo = mi @ o
    ld = (mi.to_3x3() @ d).normalized()
    dg = context.evaluated_depsgraph_get()
    ev = surf.evaluated_get(dg)
    ok, loc, nrm, _i = ev.ray_cast(lo, ld)
    return (loc, nrm) if ok else (None, None)


def add_stroke(st, pts, radius, kind, strength=1.0):
    """Append stroke samples (part space) to a scatter step."""
    d = data(st)
    k = STROKE_KINDS.get(kind, 0) if isinstance(kind, str) else int(kind)
    for p in pts:
        d["strokes"].append([round(p[0], 5), round(p[1], 5), round(p[2], 5), round(radius, 5), k,
                             round(strength, 3)])
    set_data(st, d)


def _paint_target(context, surf, kind):
    """The scatter a stroke goes to: the picked one; Paint (add) with none picked: a new painted scatter."""
    _s, i = active_step(context, surf)
    h = surf.modpro_hist
    if i >= 0:
        st = h.steps[i]
        if kind != 'ADD' or (st.op == 'SCATTER' and st.sc_mode == 'PAINT'):
            return st
    if kind != 'ADD':
        return None
    got, st = add_scatter(context, 'SCATTER', 'AUTO', 'PAINT')
    return st if got is not None else None


class MODPRO_OT_scatter_paint(bpy.types.Operator):
    """Paint copies on the part with a brush (a live History step). Drag: paint · Ctrl: erase · Shift: bigger copies
    · Shift+Ctrl: smaller · F / wheel: brush size · Enter or right-click: done · Esc: cancel"""
    bl_idname = "modpro.scatter_paint"
    bl_label = "Scatter Paint"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Brush", default='ADD', items=[
        ('ADD', "Paint", "Paint copies on"), ('ERASE', "Erase", "Take copies away (works on any scatter)"),
        ('GROW', "Bigger", "Make the copies under the brush bigger"),
        ('SHRINK', "Smaller", "Make the copies under the brush smaller")])
    radius: FloatProperty(name="Radius", default=0.5, min=0.001, subtype='DISTANCE')
    strength: FloatProperty(name="Strength", default=1.0, min=0.0, max=1.0, subtype='FACTOR')
    stroke: StringProperty(name="Stroke", default="", options={'SKIP_SAVE'},
                           description="Scripts / tests: a JSON list of world points [[x, y, z], ...] painted at once")

    @classmethod
    def description(cls, context, props):
        return {'ADD': "Paint copies onto the part: drag over it (a live History step) · Ctrl: erase · F: brush size",
                'ERASE': "Erase copies of the picked scatter where you drag (fill, paint or edges)",
                'GROW': "Copies under the brush get bigger", 'SHRINK': "Copies under the brush get smaller"}[props.kind]

    @classmethod
    def poll(cls, context):
        return surface_of(context) is not None

    def execute(self, context):
        surf = surface_of(context)
        if surf.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            pts = json.loads(self.stroke) if self.stroke else []
        except ValueError:
            pts = []
        if not pts:
            self.report({'WARNING'}, "Nothing painted")
            return {'CANCELLED'}
        st = _paint_target(context, surf, self.kind)
        if st is None:
            self.report({'WARNING'}, "Pick a scatter first (its History step)")
            return {'CANCELLED'}
        mi = surf.matrix_world.inverted()
        add_stroke(st, [mi @ Vector(p[:3]) for p in pts], self.radius / _scales(surf), self.kind, self.strength)
        sync(surf, context=context)
        return {'FINISHED'}

    def invoke(self, context, event):
        surf = surface_of(context)
        if context.area is None or context.area.type != 'VIEW_3D' or self.stroke:
            return self.execute(context)
        if surf.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        context.view_layer.objects.active = surf
        self._surf = surf.name
        self._region = context.region           # the brush is drawn in this view only
        self._rv3d = context.region_data
        self._down = False
        self._pts = []
        self._last = None
        self._mouse = (event.mouse_region_x, event.mouse_region_y)
        self._kind = self.kind
        # the session: which scatter each brush goes to (Paint: a painted scatter; Erase / Bigger / Smaller: the
        # scatter picked when the tool started), and what every scatter held before (Esc puts it all back)
        self._tgt = {}
        h = surf.modpro_hist
        _s, i = active_step(context, surf)
        self._picked = h.steps[i].sc_uid if i >= 0 else None
        self._before = {s.sc_uid: s.data for s in h.steps if s.op in SC_OPS}
        self._active0 = h.active
        self._strokes = 0
        size = max(surf.dimensions) if max(surf.dimensions) > 0 else 1.0
        if self.radius == 0.5 and size < 4:
            self.radius = size * 0.08
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_brush, (self,), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Scatter Paint · drag: paint · Ctrl: erase · Shift: bigger · "
                                          "Shift+Ctrl: smaller · F / wheel: size · Enter / right-click: done · "
                                          "Esc: cancel (takes back this session's strokes)")
        return {'RUNNING_MODAL'}

    def _finish(self, context, ok=True):
        if getattr(self, "_h", None) is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
            except (ValueError, RuntimeError):
                pass
            self._h = None
        try:
            context.workspace.status_text_set(None)
        except (AttributeError, RuntimeError):
            pass
        if context.area is not None:
            context.area.tag_redraw()

    def _target(self, context, surf, kind):
        """The scatter step this brush goes to in this session (made once: a session adds at most one step)."""
        group = 'ADD' if kind == 'ADD' else 'EDIT'
        steps = surf.modpro_hist.steps
        uid = self._tgt.get(group)
        if uid is None:
            if group == 'ADD':
                st = _paint_target(context, surf, 'ADD')
                uid = st.sc_uid if st is not None else None
            else:
                uid = self._picked if self._picked is not None else self._tgt.get('ADD')
                if uid is None:
                    _s, i = active_step(context, surf)
                    uid = steps[i].sc_uid if i >= 0 else None
            if uid is None:
                return None
            self._tgt[group] = uid
        return next((s for s in steps if s.op in SC_OPS and s.sc_uid == uid), None)

    def _commit(self, context):
        surf = bpy.data.objects.get(self._surf)
        if surf is None or not self._pts:
            self._pts = []
            return
        kind = self._kind
        st = self._target(context, surf, kind)
        if st is None:
            self._pts = []
            self.report({'WARNING'}, "Pick a scatter first (its History step)")
            return
        add_stroke(st, self._pts, self.radius / _scales(surf), kind, self.strength)
        self._strokes += len(self._pts)
        self._pts = []
        sync(surf, context=context)

    def _cancel(self, context):
        """Esc: every stroke of this session taken back, a scatter made by it removed."""
        from . import history as H
        self._pts = []
        surf = bpy.data.objects.get(self._surf)
        if surf is None:
            return
        h = surf.modpro_hist
        dropped = set()
        for i in range(len(h.steps) - 1, -1, -1):
            st = h.steps[i]
            if st.op not in SC_OPS:
                continue
            if st.sc_uid not in self._before:
                dropped |= _mods(st)
                h.steps.remove(i)
            elif st.data != self._before[st.sc_uid]:
                prev = H._guard
                H._guard = True
                try:
                    st.data = self._before[st.sc_uid]
                finally:
                    H._guard = prev
        h.active = min(self._active0, len(h.steps) - 1)
        H.replay(surf, check_manual=False)
        if dropped:
            H.reconcile_mods(surf, dropped)
        sync(surf, context=context)

    def modal(self, context, event):
        if context.area is not None:
            context.area.tag_redraw()
        surf = bpy.data.objects.get(self._surf)
        if surf is None:
            self._finish(context)
            return {'CANCELLED'}
        t = event.type
        if t in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM', 'NDOF_MOTION'}:
            return {'PASS_THROUGH'}
        if t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not event.ctrl:
            self.radius *= 1.12 if t == 'WHEELUPMOUSE' else 1 / 1.12
            return {'RUNNING_MODAL'}
        if t == 'F' and event.value == 'PRESS':
            self.radius *= 1.25 if not event.shift else 0.8
            return {'RUNNING_MODAL'}
        if t in {'RET', 'NUMPAD_ENTER', 'RIGHTMOUSE', 'SPACE'} and event.value == 'PRESS':
            self._commit(context)
            self._finish(context)
            return {'FINISHED'} if self._strokes else {'CANCELLED'}     # nothing painted: no undo step
        if t == 'ESC' and event.value == 'PRESS':
            self._cancel(context)
            self._finish(context)
            return {'CANCELLED'}
        self._mouse = (event.mouse_region_x, event.mouse_region_y)
        if t == 'LEFTMOUSE':
            if event.value == 'PRESS':
                self._down = True
                self._last = None
                self._kind = ('SHRINK' if event.ctrl else 'GROW') if event.shift else \
                    ('ERASE' if event.ctrl else self.kind)
                self._sample(context, surf)         # a click alone paints a dab
            elif event.value == 'RELEASE' and self._down:
                self._down = False
                self._sample(context, surf)
                self._commit(context)
                self._last = None
            return {'RUNNING_MODAL'}
        if t in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'} and self._down:
            self._sample(context, surf)
            if len(self._pts) >= 6:
                self._commit(context)
            return {'RUNNING_MODAL'}
        return {'RUNNING_MODAL'} if t in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE'} else {'PASS_THROUGH'}

    def _sample(self, context, surf):
        region = context.region or getattr(self, "_region", None)
        rv3d = context.region_data or getattr(self, "_rv3d", None)
        if region is None or rv3d is None:
            return
        loc, _n = _ray_to_surface(context, surf, region, rv3d, self._mouse)
        if loc is None:
            return
        r = self.radius / _scales(surf)
        if self._last is not None and (loc - self._last).length < r * 0.35:
            return
        self._last = loc.copy()
        self._pts.append(loc)


BRUSH_COLORS = {'ADD': (0.24, 0.88, 0.69, 0.9), 'ERASE': (1.0, 0.4, 0.35, 0.9)}
BRUSH_OTHER = (0.6, 0.75, 1.0, 0.9)            # Bigger / Smaller


def brush_circle(op, context, region, rv3d):
    """The brush outline in region pixels (49 points), its colour and its radius in pixels."""
    x, y = op._mouse
    surf = bpy.data.objects.get(op._surf)
    if surf is None:
        return None
    from bpy_extras import view3d_utils
    loc, _n = _ray_to_surface(context, surf, region, rv3d, (x, y))
    rpx = 40.0
    if loc is not None:
        w = surf.matrix_world @ loc
        side = rv3d.view_rotation @ Vector((1, 0, 0))
        a = view3d_utils.location_3d_to_region_2d(region, rv3d, w)
        b = view3d_utils.location_3d_to_region_2d(region, rv3d, w + side * op.radius)
        if a is not None and b is not None:
            rpx = max(4.0, (b - a).length)
    pts = [(x + rpx * math.cos(t * 2 * pi / 48), y + rpx * math.sin(t * 2 * pi / 48)) for t in range(49)]
    col = BRUSH_COLORS.get(op._kind if op._down else op.kind, BRUSH_OTHER)
    return pts, col, rpx


_brush_err = [None]


def _draw_brush(op):
    try:
        ctx = bpy.context
        mine = getattr(op, "_region", None)
        region = ctx.region
        if region is not None and mine is not None and region != mine:
            return                                  # another 3D view: the brush is only where you paint
        region = region or mine
        rv3d = ctx.region_data or getattr(op, "_rv3d", None)
        if region is None or rv3d is None:
            return
        got = brush_circle(op, ctx, region, rv3d)
        if got is None:
            return
        pts, col, _r = got
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        gpu.state.blend_set('ALPHA')
        b = batch_for_shader(sh, 'LINE_STRIP', {"pos": pts})
        sh.bind()
        sh.uniform_float("color", col)
        b.draw(sh)
        gpu.state.blend_set('NONE')
    except ReferenceError:
        pass                                        # the operator ended between two redraws
    except Exception as e:
        if _brush_err[0] != str(e):                 # said once, not every redraw
            _brush_err[0] = str(e)
            print("Mako scatter brush:", e)


class MODPRO_OT_scatter_sources(bpy.types.Operator):
    """The sources of the picked scatter: your selected objects, a kit, or back to its preset"""
    bl_idname = "modpro.scatter_sources"
    bl_label = "Scatter Sources"
    bl_options = {'REGISTER', 'UNDO'}

    action: EnumProperty(name="Action", default='SELECTED', items=[
        ('SELECTED', "Use Selected", "The selected objects (not the surface) become the sources, equal weights"),
        ('ADD', "Add Selected", "Add the selected objects to the sources"),
        ('KIT', "Kit", "A kit from your library (My Kits)"),
        ('AVOID', "Avoid Selected", "Keep the copies away from the selected objects (a path, a house…)"),
        ('PRESET', "Preset", "Back to the preset's own sources"),
        ('EVEN', "Even Mix", "Every source the same weight")])
    name: StringProperty(name="Kit", default="")

    @classmethod
    def description(cls, context, props):
        return {'SELECTED': "Use the selected objects as what is scattered (select them, then the surface last). "
                            "With no scatter yet: a new Fill with them",
                'ADD': "Add the selected objects to the sources of the picked scatter",
                'KIT': "Scatter a kit from My Kits", 'AVOID': "Keep copies away from the selected objects (they "
                                                               "stay where they are): set the distance in Rules",
                'PRESET': "Back to the preset's own rocks / grass / bolts",
                'EVEN': "Every source picked as often (weights 1)"}[props.action]

    @classmethod
    def poll(cls, context):
        return surface_of(context) is not None

    def execute(self, context):
        from . import history as H
        surf, i = active_step(context)
        a = self.action
        picked = _picked_sources(context, surf) if surf is not None else []
        if a == 'KIT':
            objs = load_kit(self.name)
            if not objs:
                self.report({'WARNING'}, f"Kit '{self.name}' not found")
                return {'CANCELLED'}
            picked = [(o, 1.0) for o in objs]
        if i < 0:
            if a in {'SELECTED', 'ADD', 'KIT'} and picked:
                got, st = add_scatter(context, 'SCATTER', 'AUTO', srcs=picked)
                return {'FINISHED'} if got is not None else {'CANCELLED'}
            self.report({'WARNING'}, "Add a scatter first (Fill, Paint, Along Edges…)")
            return {'CANCELLED'}
        st = surf.modpro_hist.steps[i]
        if a in {'SELECTED', 'KIT'}:
            if not picked:
                self.report({'WARNING'}, "Select the objects to scatter, then the surface last")
                return {'CANCELLED'}
            set_sources(st, picked)
            _set_fields(st, {"sc_preset": 'CUSTOM'})
        elif a == 'ADD':
            cur = [(x, w) for x, w, _n in sources(st) if x is not None]
            have = {x for x, _w in cur}
            set_sources(st, cur + [(x, w) for x, w in picked if x not in have])
            _set_fields(st, {"sc_preset": 'CUSTOM'})
        elif a == 'AVOID':
            d = data(st)
            d["avoid"] = [o.name for o in context.selected_objects if o is not surf and not is_layer(o)]
            set_data(st, d)
            if d["avoid"] and st.sc_avoid <= 0:
                _set_fields(st, {"sc_avoid": 0.25})
        elif a == 'PRESET':
            pr = st.sc_preset if st.sc_preset in PRESETS else ('BOLTS' if st.op in POINT_OPS else 'ROCKS')
            set_sources(st, preset_sources(pr))
        elif a == 'EVEN':
            _set_fields(st, {f"sc_w{k}": 1.0 for k in range(MAX_SOURCES)})
        if context.view_layer.objects.active is not surf:
            for o in context.selected_objects:
                o.select_set(False)
            surf.select_set(True)
            context.view_layer.objects.active = surf
        H.replay(surf, check_manual=False)
        return {'FINISHED'}


def load_kit(name):
    """A kit's objects, loaded once into a collection that is not in the scene."""
    if not name:
        return []
    cname = f"Mako Kit · {name}"
    c = bpy.data.collections.get(cname)
    if c is not None and len(c.objects):
        return list(c.objects)
    import os
    from . import library as L
    path = os.path.join(L.kit_dir(), name + ".blend")
    if not os.path.isfile(path):
        return []
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.objects = list(src.objects)
    c = c or bpy.data.collections.new(cname)
    out = []
    for o in dst.objects:
        if o is None:
            continue
        o.matrix_world = Matrix.Identity(4) if o.parent is None else o.matrix_world
        c.objects.link(o)
        out.append(o)
    return out


class MODPRO_OT_scatter_realize(bpy.types.Operator):
    """Make the copies of the picked scatter real: objects you can move one by one (sharing their mesh), or one
    mesh. A History step: turn it off or delete it and the live scatter is back"""
    bl_idname = "modpro.scatter_realize"
    bl_label = "Realize Scatter"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="As", default='OBJECTS', items=FIELDS["sr_mode"].keywords["items"])

    @classmethod
    def poll(cls, context):
        s, i = active_step(context)
        if i < 0:
            cls.poll_message_set("Add a scatter first")
            return False
        return True

    def execute(self, context):
        from . import history as H
        surf, i = active_step(context)
        st = surf.modpro_hist.steps[i]
        h = surf.modpro_hist
        old = next((k for k, s in enumerate(h.steps) if s.op == REAL_OP and s.sc_uid == st.sc_uid), None)
        if old is not None:
            rs = h.steps[old]
            _set_fields(rs, {"sr_mode": self.mode, "enabled": True})
            H.replay(surf, check_manual=False)
            return {'FINISHED'}
        if surf.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        uid = st.sc_uid
        name = f"Realize {st.name}"
        rs = H.add_step(context, REAL_OP, sc_uid=uid, sr_mode=self.mode)
        if rs is None:
            self.report({'WARNING'}, H.last_error[0] or "Could not realize")
            return {'CANCELLED'}
        _set_fields(rs, {"name": name})
        sync(surf, context=context)
        c, _nm = _real_coll(surf, uid)
        n = len(c.objects) if c is not None else 0
        self.report({'INFO'}, f"{name}: {n} object{'s' if n != 1 else ''} · turn the step off to go back to live")
        return {'FINISHED'}


class MODPRO_OT_scatter_set(bpy.types.Operator):
    """A value of the picked scatter (the panel's drawers)"""
    bl_idname = "modpro.scatter_set"
    bl_label = "Scatter Setting"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    field: StringProperty()
    value: StringProperty()

    def execute(self, context):
        from . import history as H
        surf, i = active_step(context)
        if i < 0 or self.field not in FIELDS:
            return {'CANCELLED'}
        st = surf.modpro_hist.steps[i]
        cur = getattr(st, self.field)
        v = self.value
        if isinstance(cur, bool):
            v = v in {"1", "True", "true"}
        elif isinstance(cur, int):
            v = int(float(v))
        elif isinstance(cur, float):
            v = float(v)
        setattr(st, self.field, v)          # its update rebuilds the part (and the layer)
        return {'FINISHED'}


class MODPRO_OT_scatter_drawer(bpy.types.Operator):
    """Open the Scatter options of the picked scatter (look, sources and their mix, rules, display)"""
    bl_idname = "modpro.scatter_drawer"
    bl_label = "Scatter Options"
    bl_options = {'INTERNAL'}

    which: EnumProperty(items=[('look', "Look & Mix", "Preset, sources and how often each is picked, size, "
                                                      "density"),
                               ('rules', "Rules", "Slope, edges, clumps, avoid, camera, viewport display")])

    @classmethod
    def description(cls, context, props):
        return {"look": "The picked scatter's look: preset, sources and their mix (70% rock A, 30% rock B), "
                        "density, size, variation",
                "rules": "Where copies may go: slope, height, fade at the edges, clumps, avoid objects, only what the "
                         "camera sees · and how the viewport shows them (dots, boxes, fewer)"}[props.which]

    def execute(self, context):
        from . import panel_a2 as A2
        area = context.area
        if area is not None:
            A2.set_drawer(area, DRAWER + self.which)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# panel drawers (panel_a2 asks for their rows)
# ---------------------------------------------------------------------------

DRAWER = "scat:"
DRAWER_TITLES = {"scat:look": "Scatter · look & mix", "scat:rules": "Scatter · rules & display"}


def _lg(v, lo, hi):
    return max(0.0, min(1.0, (math.log10(max(v, lo)) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))))


def _ilg(f, lo, hi):
    return 10 ** (math.log10(lo) + f * (math.log10(hi) - math.log10(lo)))


# field -> (label, to slider 0..1, from slider, text)
SLIDERS = {
    "sc_density": ("Density", lambda v: _lg(v, 0.1, 2000), lambda f: round(_ilg(f, 0.1, 2000), 2),
                   lambda v: f"{v:.3g}/m²"),
    "sc_spacing": ("Spacing", lambda v: _lg(v, 0.005, 5), lambda f: round(_ilg(f, 0.005, 5), 4),
                   lambda v: f"{v * 100:.3g} cm" if v < 1 else f"{v:.2f} m"),
    "sc_size": ("Size", lambda v: _lg(v, 0.01, 10), lambda f: round(_ilg(f, 0.01, 10), 3), lambda v: f"{v:.2f}×"),
    "sc_size_rand": ("Variation", lambda v: v, lambda f: round(f, 2), lambda v: f"{v:.2f}"),
    "sc_align": ("Follow surface", lambda v: v, lambda f: round(f, 2), lambda v: f"{v:.2f}"),
    "sc_clump": ("Clumps", lambda v: v, lambda f: round(f, 2), lambda v: f"{v:.2f}"),
    "sc_sink": ("Sink", lambda v: max(0.0, min(1.0, v / 0.2)), lambda f: round(f * 0.2, 3),
                lambda v: f"{v * 100:.3g} cm"),
    "sc_slope": ("Max slope", lambda v: v / pi, lambda f: round(f * pi, 4),
                 lambda v: "any" if v >= pi - 1e-3 else f"{math.degrees(v):.0f}°"),
    "sc_edge": ("Edge fade", lambda v: _lg(v + 0.001, 0.001, 10), lambda f: round(max(0.0, _ilg(f, 0.001, 10) - 0.001), 3),
                lambda v: "off" if v <= 0 else f"{v:.2f} m"),
    "sc_view": ("Viewport", lambda v: v, lambda f: round(max(0.01, f), 2), lambda v: f"{v * 100:.0f}%"),
    "sc_offset": ("Side offset", lambda v: (v + 0.1) / 0.2, lambda f: round(f * 0.2 - 0.1, 4),
                  lambda v: f"{v * 100:.3g} cm"),
    "sc_avoid": ("Avoid", lambda v: _lg(v + 0.001, 0.001, 10), lambda f: round(max(0.0, _ilg(f, 0.001, 10) - 0.001), 3),
                 lambda v: "off" if v <= 0 else f"{v:.2f} m"),
}
for _i in range(MAX_SOURCES):
    SLIDERS[f"sc_w{_i}"] = (f"Weight {_i + 1}", lambda v: v, lambda f: round(f, 2), lambda v: f"{v * 100:.0f}%")


def set_slider(context, which, f):
    """panel.set_slider hook: which = 'sc:<field>'."""
    field = which[3:]
    surf, i = active_step(context)
    if i < 0 or field not in SLIDERS:
        return
    st = surf.modpro_hist.steps[i]
    v = SLIDERS[field][2](max(0.0, min(1.0, f)))
    if isinstance(getattr(st, field), int):
        v = int(v)
    if getattr(st, field) != v:
        setattr(st, field, v)


def _slider_item(st, field, ok=True, label=None):
    lab, to, _fr, txt = SLIDERS[field]
    v = getattr(st, field) if st is not None else 0.0
    return dict(label=label or lab, field=field, value=to(v) if st is not None else 0.0,
                text=txt(v) if st is not None else "–", act=("slider", "sc:" + field) if (ok and st is not None) else None,
                title=label or lab, desc=FIELDS[field].keywords.get("description", ""))


def drawer_rows(context, d):
    """Rows for panel_a2's drawer (kinds: buttons, toggles, seg, head, foot, slider)."""
    surf, i = active_step(context)
    st = surf.modpro_hist.steps[i] if surf is not None and i >= 0 else None
    why = "Add a scatter first (Fill, Paint, Along Edges…)" if st is None else ""
    ok = st is not None
    rows = []
    if surf is None:
        return [("", "head", [dict(label="Select the surface (a mesh)")])]
    if st is None:
        rows.append(("", "head", [dict(label="No scatter on this part yet")]))
    else:
        n = count(surf, st, context) if st.enabled else 0
        word = "copies" if n != 1 else "copy"
        rows.append(("", "head", [dict(label=f"{st.name}", right=f"{n:,} {word} · step {i + 1}")]))
        note = NOTES.get((surf.name, st.sc_uid))
        if note:
            rows.append(("", "head", [dict(label=note)]))

    def set_(field, value):
        return ("op", "modpro.scatter_set", {"field": field, "value": str(value)}, ok, field)
    if d == "scat:look":
        rows.append(("", "seg", [dict(label=n, act=("op", "modpro.scatter_preset", {"preset": k, "new": not ok},
                                                       True, n), on=ok and st.sc_preset == k, title=n,
                                          desc=(f"Change this scatter to {n.lower()}: " if ok else "A new fill: ") + dsc)
                                     for k, n, dsc in PRESET_ITEMS[:4]]))
        if ok:
            srcs = sources(st)
            for k, (x, w, nm) in enumerate(srcs[:4]):
                it = _slider_item(st, f"sc_w{k}", label=(nm if x is not None else nm + " (missing)"))
                it["desc"] = "How often this source is picked (the others share the rest)"
                tot = sum(max(0.0, ww) for _x, ww, _n in srcs) or 1.0
                it["text"] = f"{max(0.0, w) / tot * 100:.0f}%"
                rows.append(("", "slider", [it]))
            if len(srcs) > 4:
                rows.append(("", "head", [dict(label=f"+{len(srcs) - 4} more sources (History balloon)")]))
        rows.append(("", "buttons", [
            dict(label="Selected", act=("op", "modpro.scatter_sources", {"action": 'SELECTED'}, True, "Use selected"),
                 title="Use selected", desc="The selected objects become the sources (select them, the surface last)"),
            dict(label="+ Add", act=("op", "modpro.scatter_sources", {"action": 'ADD'}, ok, "Add selected"), ok=ok,
                 title="Add selected", desc="Add the selected objects to the mix" if ok else why),
            dict(label="Even", act=("op", "modpro.scatter_sources", {"action": 'EVEN'}, ok, "Even mix"), ok=ok,
                 title="Even mix", desc="Every source picked as often" if ok else why)]))
        try:
            from . import library as L
            kits = L.list_kits()[:3]
        except Exception:
            kits = []
        if kits:                             # My Kits: your own parts as what is scattered
            rows.append(("", "buttons", [dict(label=k, act=("op", "modpro.scatter_sources", {"action": 'KIT', "name": k},
                                                            True, f"Kit {k}"), title=f"Scatter the kit “{k}”",
                                              desc="Its objects become the sources (a new Fill if there is no "
                                                   "scatter yet)") for k in kits]))
        for f_ in ("sc_density", "sc_size", "sc_size_rand", "sc_sink"):
            if st is not None and st.op in POINT_OPS and f_ == "sc_density":
                f_ = "sc_spacing" if st.op == 'SCATTER_EDGES' else "sc_size_rand"
                if f_ == "sc_size_rand":
                    continue
            rows.append(("", "slider", [_slider_item(st, f_, ok)]))
        rows.append(("", "foot", [dict(label="Also in the step's balloon · Ctrl+Z")]))
    else:
        rows.append(("", "slider", [_slider_item(st, "sc_slope", ok)]))
        if st is None or st.op in FILL_OPS:
            rows.append(("", "slider", [_slider_item(st, "sc_edge", ok)]))
            rows.append(("", "slider", [_slider_item(st, "sc_clump", ok)]))
        else:
            rows.append(("", "slider", [_slider_item(st, "sc_offset", ok)]))
        rows.append(("", "slider", [_slider_item(st, "sc_align", ok)]))
        rows.append(("", "slider", [_slider_item(st, "sc_avoid", ok)]))
        rows.append(("", "toggles", [
            dict(label="Avoid selected", act=("op", "modpro.scatter_sources", {"action": 'AVOID'}, ok, "Avoid"),
                 ok=ok, on=bool(ok and data(st)["avoid"]), title="Avoid selected",
                 desc=("Keep away from: " + ", ".join(data(st)["avoid"][:3])) if ok and data(st)["avoid"]
                 else "Select a path, a house… then the surface: copies keep the Avoid distance from them"),
            dict(label="Camera only", act=set_("sc_cam", not (ok and st.sc_cam)), ok=ok, on=bool(ok and st.sc_cam),
                 title="Camera only", desc="Only what the scene camera sees (+15% margin), up to Camera Distance")]))
        rows.append(("", "seg", [dict(label=n, act=set_("sc_display", k), on=ok and st.sc_display == k, ok=ok,
                                          title=f"Display: {n}", desc=dsc)
                                     for k, n, dsc in FIELDS["sc_display"].keywords["items"]]))
        rows.append(("", "slider", [_slider_item(st, "sc_view", ok)]))
    return rows


def tile_rclick(t):
    """The drawer a Scatter tile opens on right-click (Mix / Rules: also their own click, through their operator)."""
    idn = t.get("idname") or ""
    if idn == "modpro.scatter_drawer":
        return DRAWER + (t.get("props") or {}).get("which", "look")
    if idn.startswith("modpro.scatter_"):
        return DRAWER + ("rules" if idn == "modpro.scatter_realize" else "look")
    return None


# ---------------------------------------------------------------------------
# ghost: hover a scatter step in the History and its copies light up
# ---------------------------------------------------------------------------

_ghost = {"key": None, "pts": None, "batch": None}
_ghost_h = [None]


def ghost_points(obj, i, limit=60000):
    st = obj.modpro_hist.steps[i]
    if st.op not in SC_OPS and st.op != REAL_OP:
        return None
    sc = st if st.op in SC_OPS else next((s for s in obj.modpro_hist.steps if s.op in SC_OPS and
                                          s.sc_uid == st.sc_uid), None)
    if sc is None:
        return []
    lay = find_layer(obj, sc.sc_uid)
    if lay is None:
        return []
    mod = lay.modifiers.get(MOD)
    pts = []
    try:
        if mod is not None and mod.show_viewport:
            pts = [m.translation[:] for m, _r in instances(lay)] or dots(lay)
        else:
            c, _nm = _real_coll(obj, sc.sc_uid)
            pts = [o.matrix_world.translation[:] for o in (c.objects if c is not None else [])]
    except Exception:
        pts = []
    if len(pts) > limit:
        step_ = len(pts) / limit
        pts = [pts[int(k * step_)] for k in range(limit)]
    return pts


def _draw_ghost():
    try:
        from . import histpreview as HPV
        name, i = HPV._st.get("obj"), HPV._st.get("step", -1)
        obj = bpy.data.objects.get(name) if name else None
        if obj is None or not 0 <= i < len(obj.modpro_hist.steps):
            return
        st = obj.modpro_hist.steps[i]
        if st.op not in SC_OPS and st.op != REAL_OP:
            return
        from . import history as H
        key = (name, i, H._step_key(st), obj.modpro_hist.result_sig)
        if _ghost["key"] != key:
            pts = ghost_points(obj, i) or []
            _ghost.update(key=key, pts=pts, batch=None)
        if not _ghost["pts"]:
            return
        sh = gpu.shader.from_builtin('POINT_UNIFORM_COLOR' if hasattr(gpu.shader, "from_builtin") else 'UNIFORM_COLOR')
        if _ghost["batch"] is None:
            _ghost["batch"] = batch_for_shader(sh, 'POINTS', {"pos": _ghost["pts"]})
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        gpu.state.point_size_set(5.0)
        sh.bind()
        sh.uniform_float("color", (0.24, 0.88, 0.69, 0.85))
        _ghost["batch"].draw(sh)
        gpu.state.point_size_set(1.0)
        gpu.state.blend_set('NONE')
    except Exception as e:
        print("Mako scatter ghost:", e)


def _patch_preview():
    from . import histpreview as HPV
    if getattr(HPV, "_mako_scatter", False):
        return
    HPV._mako_scatter = True
    orig = HPV.label_text

    def label_text(data, _o=orig):
        t = _o(data)
        try:
            obj = bpy.data.objects.get(HPV._st.get("obj") or "")
            i = data["step"] if data else -1
            if obj is not None and 0 <= i < len(obj.modpro_hist.steps):
                st = obj.modpro_hist.steps[i]
                if st.op in SC_OPS or st.op == REAL_OP:
                    n = len(ghost_points(obj, i, limit=10 ** 9) or [])
                    head = t.split(" · ")
                    return " · ".join(head[:2]) + f" · {n:,} copies"
        except Exception:
            pass
        return t
    HPV.label_text = label_text
    HPV._mako_scatter_orig = orig


def _unpatch_preview():
    from . import histpreview as HPV
    if getattr(HPV, "_mako_scatter", False):
        HPV.label_text = HPV._mako_scatter_orig
        HPV._mako_scatter = False


@bpy.app.handlers.persistent
def _on_load(_d):
    _area.clear()
    NOTES.clear()
    _ghost.update(key=None, pts=None, batch=None)


classes = (MODPRO_OT_scatter_add, MODPRO_OT_scatter_preset, MODPRO_OT_scatter_paint, MODPRO_OT_scatter_sources,
           MODPRO_OT_scatter_realize, MODPRO_OT_scatter_set, MODPRO_OT_scatter_drawer)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _install()
    _patch_preview()
    if _ghost_h[0] is None:
        _ghost_h[0] = bpy.types.SpaceView3D.draw_handler_add(_draw_ghost, (), 'WINDOW', 'POST_VIEW')
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    if _ghost_h[0] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_ghost_h[0], 'WINDOW')
        except (ValueError, RuntimeError):
            pass
        _ghost_h[0] = None
    _unpatch_preview()
    _uninstall()
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
