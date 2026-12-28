# Mako Mesh — History step kinds for Variable Bevel, Clean + Bevel and Edit Edge Flow
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""New editable History step kinds (Variable Bevel, Clean + Bevel, Edit Edge Flow) and their fields.

history.py merges STEP_FIELDS into the step property group and this module registers the bmesh functions in
geomops (OPS / TITLES / ICONS / FIELDS / NEEDS), so the steps replay, show balloons and can be edited like the
built-in ones. Steps that drive a modifier (Variable Bevel, Clean + Bevel) reach their part through
``step.id_data`` while the history replays: the bmesh part writes the weights, the modifier does the rounding.
"""

import json
from math import radians

import bmesh
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Vector, kdtree

from . import geomops as G


def _upd(self, context):
    from . import history
    history._step_upd(self, context)


def _dist(name, default, mn=None, desc=""):
    kw = dict(name=name, default=default, subtype='DISTANCE', precision=3, step=1, update=_upd, description=desc)
    if mn is not None:
        kw['min'] = mn
    return FloatProperty(**kw)


STEP_FIELDS = {
    "vb_uid": IntProperty(default=0, min=0),
    "sc_sharp_angle": FloatProperty(name="Sharp Angle", default=radians(30), min=radians(1), max=radians(180),
                                    subtype='ANGLE', update=_upd,
                                    description="Edges sharper than this are marked sharp and get the bevel"),
    "sc_width": _dist("Bevel Width", 0.02, 0.0, "Width of the bevel modifier (0 = no bevel, only clean + sharp)"),
    "sc_segments": IntProperty(name="Bevel Segments", default=3, min=1, max=64, soft_max=12, update=_upd),
    "sc_limit": EnumProperty(name="Bevel By", default='WEIGHT', update=_upd, items=[
        ('WEIGHT', "Weight", "Only the edges found sharp by this step (stable: welds and flat faces don't bevel)"),
        ('ANGLE', "Angle", "Every edge sharper than the angle, decided by the modifier (follows later edits)")]),
    "sc_harden": BoolProperty(name="Harden Normals", default=True, update=_upd,
                              description="Weighted / hardened normals: flat faces stay flat next to the bevels"),
    "flow_adjust": FloatProperty(name="Adjust", default=1.0, min=-1.0, max=2.0, soft_min=0.0, soft_max=1.0,
                                 update=_upd, description="1 = follow the curvature of the surrounding loops, "
                                                          "0 = straight between the neighbors (flat)"),
    "support_mode": EnumProperty(name="Width", default='ABSOLUTE', update=_upd, items=[
        ('RELATIVE', "Relative", "A fraction of the length of the edges the loops slide along: the loops sit at the "
                                 "same proportion on big and small parts"),
        ('ABSOLUTE', "Absolute", "The same distance everywhere")]),
    "support_frac": FloatProperty(name="Fraction", default=0.1, min=0.001, max=0.5, subtype='FACTOR', update=_upd,
                                  description="How far the support loops sit, as a fraction of the edge length"),
}

VB_ATTR = "mako_vbevel_{}"
VB_MOD = "Variable Bevel {}"
SC_ATTR = "mako_smart_bevel"
SC_MOD = "Smart Bevel"
SC_WN = "Smart Normals"


def _obj(p):
    o = getattr(p, "id_data", None)
    return o if o is not None and getattr(o, "type", None) == 'MESH' else None


def _place_before_finish(obj, m):
    """Put a new modifier before subdivision / weighted normals / triangulate (after mirror and cuts)."""
    mods = list(obj.modifiers)
    idx = mods.index(m)
    first = next((k for k, mm in enumerate(mods) if mm.type in {'SUBSURF', 'WEIGHTED_NORMAL', 'TRIANGULATE'}
                  and mm != m), None)
    if first is not None and first < idx:
        obj.modifiers.move(idx, first)


def _bevel_mod(obj, name):
    m = obj.modifiers.get(name)
    if m is None or m.type != 'BEVEL':
        m = obj.modifiers.new(name, 'BEVEL')
        _place_before_finish(obj, m)
    return m


# ---------------------------------------------------------------------------
# Variable Bevel
# ---------------------------------------------------------------------------

def vb_data(p):
    try:
        d = json.loads(p.data) if p.data else {}
    except ValueError:
        d = {}
    d.setdefault("ov", [])
    return d


def vb_set_override(p, mid, width):
    """Give the edge whose middle is at mid (part space) its own width (0 or less: remove)."""
    from . import history
    d = vb_data(p)
    ov = [o for o in d["ov"] if (Vector(o[:3]) - Vector(mid)).length > 1e-5]
    if width > 0:
        ov.append([round(c, 6) for c in mid] + [float(width)])
    d["ov"] = ov
    prev = history._guard
    history._guard = True
    try:
        p.data = json.dumps(d)
    finally:
        history._guard = prev


def _vb_widths(edges, p):
    d = vb_data(p)
    w = {e: p.width for e in edges}
    if d["ov"] and edges:
        kd = kdtree.KDTree(len(edges))
        for i, e in enumerate(edges):
            kd.insert((e.verts[0].co + e.verts[1].co) / 2, i)
        kd.balance()
        for o in d["ov"]:
            co, i, dist = kd.find(Vector(o[:3]))
            if i is not None and dist <= max(edges[i].calc_length() * 0.5, 1e-5):
                w[edges[i]] = o[3]
    return w


def variable_bevel(bm, p):
    edges = G.sel_edges(bm)
    if not edges:
        return False
    lay = bm.edges.layers.float.get(VB_ATTR.format(p.vb_uid))
    if lay is None:
        return False
    for e in bm.edges:
        e[lay] = 0.0
    w = _vb_widths(edges, p)
    wmax = max(w.values()) if w else 0.0
    if wmax <= 0:
        return False
    for e, x in w.items():
        e[lay] = max(0.0, min(1.0, x / wmax))
    obj = _obj(p)
    if obj is not None:
        m = _bevel_mod(obj, VB_MOD.format(p.vb_uid))
        m.limit_method = 'WEIGHT'
        m.edge_weight = VB_ATTR.format(p.vb_uid)
        m.affect = 'EDGES'
        m.offset_type = 'OFFSET'
        m.width = wmax
        m.segments = p.segments
        m.profile = p.profile
        m.use_clamp_overlap = True
        m.miter_outer = 'MITER_ARC'
    return True


# ---------------------------------------------------------------------------
# Clean + Bevel (after booleans)
# ---------------------------------------------------------------------------

def _ekey(e):
    a, b = sorted((tuple(round(c, 5) for c in v.co) for v in e.verts))
    return a + b


def planar_dissolve(bm, angle):
    """Merge faces that meet flatter than angle, then drop the points left in the middle of a straight edge.
    Same result as Blender's Limited Dissolve, but the same on every History rebuild (dissolve_limit breaks its
    ties by memory address, so a rebuild could come out with other n-gons and the steps after it drift)."""
    low = [e for e in bm.edges if e.is_manifold and e.calc_face_angle(0.0) < angle]
    if low:
        low.sort(key=_ekey)
        bmesh.ops.dissolve_edges(bm, edges=low, use_verts=False, use_face_split=False)
    mids = []
    for v in bm.verts:
        if len(v.link_edges) == 2 and v.link_faces:
            a, b = (e.other_vert(v).co - v.co for e in v.link_edges)
            if a.length > 1e-12 and b.length > 1e-12 and a.angle(-b) < angle:
                mids.append(v)
    if mids:
        mids.sort(key=lambda v: tuple(round(c, 5) for c in v.co))
        bmesh.ops.dissolve_verts(bm, verts=mids, use_face_split=False, use_boundary_tear=False)


def smart_clean(bm, p):
    if not len(bm.verts):
        return False
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=p.clean_dist)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=max(p.clean_dist, 1e-6))
    bad = [f for f in bm.faces if f.calc_area() < 1e-10]
    if bad:
        bmesh.ops.delete(bm, geom=bad, context='FACES')
    if p.dissolve_angle > 0 and len(bm.faces):
        planar_dissolve(bm, p.dissolve_angle)
    loose_e = [e for e in bm.edges if not e.link_faces]
    if loose_e and len(bm.faces):
        bmesh.ops.delete(bm, geom=loose_e, context='EDGES')
    loose_v = [v for v in bm.verts if not v.link_edges]
    if loose_v and len(bm.faces):
        bmesh.ops.delete(bm, geom=loose_v, context='VERTS')
    lay = bm.edges.layers.float.get(SC_ATTR)
    if lay is None:
        lay = bm.edges.layers.float.new(SC_ATTR)
    for e in bm.edges:
        hard = e.is_manifold and e.calc_face_angle(0.0) > p.sc_sharp_angle
        e.smooth = not hard
        e[lay] = 1.0 if hard else 0.0
    for f in bm.faces:
        f.smooth = True
    bm.normal_update()
    obj = _obj(p)
    if obj is not None:
        m = obj.modifiers.get(SC_MOD)
        if p.sc_width > 0:
            m = _bevel_mod(obj, SC_MOD)
            m.width = p.sc_width
            m.segments = p.sc_segments
            m.use_clamp_overlap = True
            m.harden_normals = p.sc_harden
            m.miter_outer = 'MITER_ARC'
            if p.sc_limit == 'WEIGHT':
                m.limit_method = 'WEIGHT'
                m.edge_weight = SC_ATTR
            else:
                m.limit_method = 'ANGLE'
                m.angle_limit = p.sc_sharp_angle
        elif m is not None:
            obj.modifiers.remove(m)
        wn = obj.modifiers.get(SC_WN)
        if p.sc_harden:
            if wn is None or wn.type != 'WEIGHTED_NORMAL':
                wn = obj.modifiers.new(SC_WN, 'WEIGHTED_NORMAL')
            wn.keep_sharp = True
            wn.mode = 'FACE_AREA'
            mods = list(obj.modifiers)
            idx = mods.index(wn)
            sub = next((k for k, mm in enumerate(mods) if mm.type in {'SUBSURF', 'TRIANGULATE'}), None)
            if sub is not None and sub < idx:
                obj.modifiers.move(idx, sub)
        elif wn is not None:
            obj.modifiers.remove(wn)
    return True


# ---------------------------------------------------------------------------
# Edit Edge Flow (Maya)
# ---------------------------------------------------------------------------

def _edge_between(a, b):
    for e in a.link_edges:
        if e.other_vert(a) is b:
            return e
    return None


def _continue_ring(prev, at):
    """The vertex after 'at' going straight on from prev (across the quad ring)."""
    inc = _edge_between(prev, at)
    if inc is None:
        return None
    inc_faces = set(inc.link_faces)
    cands = [e for e in at.link_edges if e is not inc]
    if not cands:
        return None
    straight = [e for e in cands if not (set(e.link_faces) & inc_faces)]
    d0 = (at.co - prev.co)
    if len(straight) == 1:
        return straight[0].other_vert(at)
    pool = straight or cands
    if d0.length < 1e-12:
        return None
    d0 = d0.normalized()
    best = max(pool, key=lambda e: d0.dot((e.other_vert(at).co - at.co).normalized())
               if (e.other_vert(at).co - at.co).length > 1e-12 else -2)
    if d0.dot((best.other_vert(at).co - at.co).normalized()) < 0.2:
        return None
    return best.other_vert(at)


def _hermite(p0, p1, m0, m1, t):
    t2, t3 = t * t, t * t * t
    return ((2 * t3 - 3 * t2 + 1) * p0 + (t3 - 2 * t2 + t) * m0 + (-2 * t3 + 3 * t2) * p1 + (t3 - t2) * m1)


def edge_flow(bm, p):
    edges = G.sel_edges(bm)
    if not edges:
        return False
    eset = set(edges)
    verts = {v for e in edges for v in e.verts}
    targets = {}
    for v in verts:
        cross = [e for e in v.link_edges if e not in eset and e.other_vert(v) not in verts]
        if len(cross) != 2:
            continue
        a, b = cross[0].other_vert(v), cross[1].other_vert(v)
        a2, b2 = _continue_ring(v, a), _continue_ring(v, b)
        la, lb = (v.co - a.co).length, (v.co - b.co).length
        if la + lb < 1e-12:
            continue
        t = la / (la + lb)
        lin = a.co.lerp(b.co, t)
        span = b.co - a.co
        sl = span.length
        # Catmull-Rom tangents through the next vertices of the ring (a missing neighbor = straight on)
        ma = (b.co - a2.co) * (sl / max((a.co - a2.co).length + sl, 1e-12)) if a2 is not None else span
        mb = (b2.co - a.co) * (sl / max((b2.co - b.co).length + sl, 1e-12)) if b2 is not None else span
        curve = _hermite(a.co, b.co, ma, mb, t)
        targets[v] = lin.lerp(curve, p.flow_adjust)
    if not targets:
        return False
    for v, co in targets.items():
        v.co = co
    bm.normal_update()
    return True


# ---------------------------------------------------------------------------
# Layers (created before the selection is read: a new layer invalidates element references)
# ---------------------------------------------------------------------------

def ensure_layers(bm, p):
    op = getattr(p, "op", "")
    made = False
    if op == 'VBEVEL':
        name = VB_ATTR.format(p.vb_uid)
        if bm.edges.layers.float.get(name) is None:
            bm.edges.layers.float.new(name)
            made = True
    elif op == 'SMART_CLEAN':
        if bm.edges.layers.float.get(SC_ATTR) is None:
            bm.edges.layers.float.new(SC_ATTR)
            made = True
    return made


def _install():
    if getattr(G, "_mako_newsteps", False):
        return
    G._mako_newsteps = True
    G.TITLES.update({'VBEVEL': "Variable Bevel", 'SMART_CLEAN': "Clean + Bevel", 'EDGE_FLOW': "Edit Edge Flow"})
    G.ICONS.update({'VBEVEL': "bevel", 'SMART_CLEAN': "cleanup", 'EDGE_FLOW': "relax"})
    G.FIELDS.update({
        'VBEVEL': [("width", "Width"), ("segments", "Segments"), ("profile", "Profile")],
        'SMART_CLEAN': [("clean_dist", "Weld Distance"), ("dissolve_angle", "Flat Angle"),
                        ("sc_sharp_angle", "Sharp Angle"), ("sc_width", "Bevel Width"),
                        ("sc_segments", "Bevel Segments"), ("sc_limit", "Bevel By"), ("sc_harden", "Harden Normals")],
        'EDGE_FLOW': [("flow_adjust", "Adjust")],
    })
    sup = G.FIELDS.get('SUPPORT', [])
    if not any(f[0] == "support_mode" for f in sup):
        G.FIELDS['SUPPORT'] = [("support_mode", "Width"), ("support_frac", "Fraction")] + list(sup)
    G.OPS.update({'VBEVEL': variable_bevel, 'SMART_CLEAN': smart_clean, 'EDGE_FLOW': edge_flow})
    G.NEEDS.update({'VBEVEL': 'EDGE', 'SMART_CLEAN': None, 'EDGE_FLOW': 'EDGE'})
    orig = G.ensure_layers

    def ensure_all(bm, p, _orig=orig):
        a = _orig(bm, p)
        b = ensure_layers(bm, p)
        return a or b
    G.ensure_layers = ensure_all


_install()
