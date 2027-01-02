# Mako Mesh — Cuts and stencils as History steps, and a round edge for every cut
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Every live cut of a part is a step of its History: on / off, delete, its values in the balloon.

Two states, one step:
- Live (how a cut starts): a modifier on top of the mesh. These steps stay at the end of the History, after every mesh
  step, because that is where they act. Moving the cutter is instant.
- In the mesh ("In Mesh", or moved up before another step): the History itself makes the cut, at its place in the order.
  The steps after it work on the cut shape (bevel the rim, extrude the floor). The cutter stays: move it and the part is
  rebuilt. The modifier is kept switched off and tells how to cut.

A cut and its step know each other by an id stored on the cutter. sync(obj) brings the two together: new cuts get a step,
steps whose cut is gone go away. It runs from a timer after something changed, never in the middle of a modal tool."""
import math
import time
import uuid

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

from . import geomops as G
from . import hs_tools as HS
from . import stencil as ST
from . import plating
from . import hsteps

CID = "modpro_cid"
IN = "modpro_in_mesh"
ROUND_ATTR = "mk_round"
TMP = "Mako_cut_tmp"
OPS = ('CUT', 'STENCIL', 'GRID', 'PLATE')
BASE_MAX = 400000            # vertices: heavier parts keep their cuts as plain modifiers (no copy of the mesh is made)


# ---------------------------------------------------------------- who is who
def cid_of(cutter, make=True):
    if make and not cutter.get(CID):
        cutter[CID] = uuid.uuid4().hex[:10]
    return cutter.get(CID, "")


def cuts(obj):
    """[(modifier, cutter)] of the part's own Mako cuts (panel lines have their curve: not here)."""
    return [(m, c) for m, c, _o in HS.cut_mods(obj) if c.get(HS.CUTTER_TAG) is not None and not c.get("modpro_pline_owner")]


def find(obj, cid):
    return next(((m, c) for m, c in cuts(obj) if c.get(CID) == cid), (None, None)) if cid else (None, None)


def step_cut(st):
    """(modifier, cutter) of a cut step, or (None, None)."""
    o = getattr(st, "id_data", None)
    return find(o, st.cut_id) if o is not None and st.op in OPS else (None, None)


def step_of(obj, cutter):
    cid = cutter.get(CID)
    return next((st for st in obj.modpro_hist.steps if st.op in OPS and st.cut_id == cid), None) if cid else None


def round_of(obj, m):
    """The Bevel that rounds the rim of cut m: right after it."""
    i = obj.modifiers.find(m.name)
    n = obj.modifiers[i + 1] if 0 <= i < len(obj.modifiers) - 1 else None
    return n if n is not None and HS.is_round(n) else None


# ---------------------------------------------------------------- a round rim for one cut
def set_round(obj, cutter, width, segments=6, profile=0.5):
    """Round the edge one cut leaves on the part (0: back to a hard edge). Only that cut's rim: every cut has its own."""
    from . import cutpass
    cutpass.loosen(obj)
    m = next((m for m, c in cuts(obj) if c is cutter), None)
    if m is None:
        return False
    bev = round_of(obj, m)
    if width <= 1e-7:
        if bev is not None:
            obj.modifiers.remove(bev)
        return True
    if bev is not None and (m.type != 'NODES' or not m.node_group.get("modpro_round")):
        obj.modifiers.remove(bev)
        bev = None
    if m.type == 'BOOLEAN':                    # the node version of the cut knows its rim
        m = HS.to_node_cut(obj, m, cutter)
    if not m.node_group.get("modpro_round"):
        HS.mark_rim(m.node_group, ROUND_ATTR)
    if bev is None:
        bev = obj.modifiers.new(f"Round {cutter.name}", 'BEVEL')
        bev.limit_method, bev.edge_weight = 'WEIGHT', ROUND_ATTR
        bev.use_clamp_overlap = True
        bev.harden_normals = False
        bev.show_expanded = False
        bev.show_viewport, bev.show_render, bev.show_in_editmode = m.show_viewport, m.show_render, m.show_in_editmode
        obj.modifiers.move(len(obj.modifiers) - 1, obj.modifiers.find(m.name) + 1)
    bev.width, bev.segments, bev.profile = width, segments, profile
    return True


# ---------------------------------------------------------------- the steps
def _quiet(fn):
    from . import history as H
    was, H._guard = H._guard, True
    try:
        return fn()
    finally:
        H._guard = was


# A dragged slider sends a change for every pixel. The value is kept at once and the cut follows from a timer: a light
# one with the newest values while they change, the final one when they rest (or when the drag ends: flush).
REST = 0.3                  # seconds without a change before the final cut (longer for cuts that take long)
DRAFT = "mk_draft"          # on a cutter: it is a light one, the final one is still to be made
LIVE = None                 # tests: True / False instead of "not in background"
_due = {}                   # (part, cut id) -> [when it changed last, light cut made for this change?]
_cost = [0.0, 0.0]          # seconds the last light and the last final cut took


def _upd_cut(self, context):
    """A value of a cut step changed: the cut follows; a cut in the mesh rebuilds the part."""
    from . import history as H
    if H._guard or step_cut(self)[0] is None:
        return
    if not (LIVE if LIVE is not None else not bpy.app.background):
        _remake(self)
        return
    _due[(self.id_data.name, self.cut_id)] = [time.perf_counter(), False]
    if not bpy.app.timers.is_registered(_follow):
        bpy.app.timers.register(_follow, first_interval=0.0)


def _pending():
    """[(key, step)] of what is due; what is gone is forgotten."""
    out = []
    for key in list(_due):
        o = bpy.data.objects.get(key[0])
        st = next((s for s in o.modpro_hist.steps if s.cut_id == key[1]), None) if o is not None else None
        if st is None or step_cut(st)[0] is None:
            del _due[key]
        else:
            out.append((key, st))
    return out


def _follow():
    wait = None
    for key, st in _pending():
        t, drawn = _due[key]
        rest = time.perf_counter() - t > REST + min(_cost[1] * 1.5, 2.0)
        if drawn and not rest:
            wait = 0.03
            continue
        t0 = time.perf_counter()
        try:
            _remake(st, draft=not rest)
            bpy.context.view_layer.update()
        except Exception as e:                      # a bad value must not stop the timer for good
            print("Mako cut step:", e)
            rest = True
        _cost[0] = time.perf_counter() - t0
        if rest:
            _cost[1] = _cost[0]
            _due.pop(key, None)
        elif key in _due:
            _due[key][1] = True
        # leave the interface some room to show the value between two cuts
        wait = 0.0 if wait is None and not _due else min(max(_cost[0] * 0.4, 0.02), 0.25)
    return wait if _due else None


@bpy.app.handlers.persistent
def flush(_a=None, _b=None):
    """Make what is still to be made, now: the end of a drag, before an undo step or a save."""
    for key, st in _pending():
        _due.pop(key, None)
        try:
            _remake(st)
        except Exception as e:
            print("Mako cut step:", e)


@bpy.app.handlers.persistent
def _finish_light(_a=None, _b=None):
    """After an undo or a load: a cut that was still a light one gets its final shape."""
    for o in bpy.data.objects:
        if o.type == 'MESH' and len(o.modpro_hist.steps):
            for st in o.modpro_hist.steps:
                if st.op == 'STENCIL' and (step_cut(st)[1] or {}).get(DRAFT):
                    _due[(o.name, st.cut_id)] = [0.0, True]
    if _due and not bpy.app.timers.is_registered(_follow):
        bpy.app.timers.register(_follow, first_interval=0.05)


def stencil_params(st):
    """The stencil's settings as its step says."""
    s = {"edge": st.cut_edge if st.cut_bevel > 0.01 else 'SHARP', "edge_size": max(st.cut_bevel, 0.02)}
    if st.is_property_set("cut_mode"):
        s["mode"] = st.cut_mode
        s["gap"] = min(max(1.0 - st.cut_fill, 0.02), 0.95)
        if st.cut_count:
            s["across"] = st.cut_count
    s["depth"] = st.cut_depth
    return s


def change_shape(st, pattern):
    """Another stencil at the same place, with the same settings."""
    import json
    from . import patternfill as PF
    _m, c = step_cut(st)
    p, r = PF.stored(c)
    c[PF.KEY] = json.dumps({"p": {**p, "pattern": pattern}, "r": r})
    _remake(st, fresh=True)
    _quiet(lambda: setattr(st, "name", PF.CATALOG[pattern][0]))


def _remake(st, draft=False, fresh=False):
    """Make the cut of a step again with the step's values. fresh: also when none of them changed (another shape)."""
    obj = st.id_data
    _m, c = step_cut(st)
    if st.op == 'PLATE':
        if draft:                                       # one cut with every panel: it follows when the value rests
            return
        from . import plating as PT
        got = PT.stored(c)
        if got is None:
            return
        want = {**PT.DEFAULTS, **got[0], **{k: getattr(st, "plate_" + k) for k in PT.DEFAULTS}}
        if not fresh and all(abs(float(want[k]) - float(got[0].get(k, PT.DEFAULTS[k]))) < 1e-7 for k in PT.DEFAULTS):
            return
        PT.apply(obj, got[1], want, c)
        place_mods(obj)
        if st.cut_in:
            refresh(obj, [st])
        from . import hud
        hud.tag_redraw()
        return
    if st.op == 'STENCIL':
        from . import detailstamp as DT
        from . import patternfill as PF
        from .autodetail import paint_cutter
        p, r = PF.stored(c)
        if c.get("modpro_tone", 'PART') != st.cut_tone:
            paint_cutter(obj, c, st.cut_tone)
        s = stencil_params(st)
        have = PF.resolve(p)
        rep = r.get("repeat")
        now, want = ((rep or {}).get("spin", 1), (rep or {}).get("mirror", "")), (st.grid_spin, MIRROR[st.cut_mirror])
        if "stamp" in r and now != want:
            rep = DT.repeat_of(obj, DT.frame_of(obj, c), *want, old=rep)
        same = not fresh and now == want and all((abs(have[k] - v) < 1e-7 if isinstance(v, float) else have[k] == v) for k, v in s.items()) and \
            abs(r.get("stamp", st.cut_size) - st.cut_size) < 1e-9
        if same and not draft and not c.get(DRAFT):      # only the tone changed, or nothing did
            obj.update_tag()
            from . import hud
            hud.tag_redraw()
            return
        if same and draft:
            return
        if "stamp" in r:
            s.pop("across", None)
            s["repeat"] = rep
            got = DT.rebuild(obj, c, st.cut_size, check=not draft, draft=draft, **s)
        else:
            got = PF.apply_pattern(obj, r, {**p, **s}, c, check=not draft, draft=draft)
        if got[0] is not None:
            if draft:
                c[DRAFT] = True
            elif c.get(DRAFT):
                del c[DRAFT]
    elif st.op == 'GRID':
        from . import facegrid as FG
        from .autodetail import paint_cutter
        if c.get("modpro_tone", 'PART') != st.cut_tone:
            paint_cutter(obj, c, st.cut_tone)
        d = FG.unpack(c)
        every, corners = [st.grid_corner, st.grid_csize], d["corners"]
        if every[0] != d["every"][0]:                   # a style for all of them: the single ones follow
            corners = {}
        elif d["every"][1] > 0:
            corners = {k: [v[0], v[1] * every[1] / d["every"][1]] for k, v in corners.items()}
        FG.remake(obj, c, depth=st.cut_depth, mode=st.cut_mode, edge=st.cut_edge, lip=st.cut_bevel, every=every, corners=corners, spin=st.grid_spin,
                  foot=st.grid_foot, taper=st.grid_taper, twist=st.grid_twist, tilt=st.grid_tilt, lean=st.grid_lean)
    else:
        set_round(obj, c, st.cut_round, st.cut_segments, st.cut_profile)
    if st.cut_in:
        refresh(obj, [st])
    from . import hud
    hud.tag_redraw()


def _upd_in(self, context):
    from . import history as H
    if H._guard:
        return
    obj = self.id_data
    if self.cut_in:
        refresh(obj, [self], force=True)
    else:
        _quiet(lambda: H.settle_cuts(obj.modpro_hist))
        H.replay(obj)
        place_mods(obj)


MIRROR = {'NONE': "", 'X': "X", 'Y': "Y", 'Z': "Z", 'XY': "XY"}


hsteps.fields({
    "cut_mirror": EnumProperty(name="Mirror", default='NONE', update=_upd_cut, description="The same stencil on the other side of the part too", items=[
        ('NONE', "Off", "Only where it was placed"), ('X', "X", "Across the part's X"), ('Y', "Y", "Across the part's Y"),
        ('Z', "Z", "Across the part's Z"), ('XY', "X + Y", "Four of them")]),
    "cut_id": StringProperty(),
    "cut_sig": StringProperty(),
    "cut_in": BoolProperty(name="In Mesh", default=False, update=_upd_in,
                           description="The History makes this cut in the mesh, at its place in the order: the steps after "
                                       "it work on the cut shape. Off: a live modifier on top of everything"),
    "cut_round": FloatProperty(name="Round Edge", default=0.0, min=0.0, subtype='DISTANCE', precision=4, step=1, update=_upd_cut,
                               description="Rounds the edge this cut leaves on the part"),
    "cut_segments": IntProperty(name="Smoothness", default=6, min=1, max=32, update=_upd_cut, description="Segments of the round edge"),
    "cut_profile": FloatProperty(name="Edge Shape", default=0.5, min=0.05, max=1.0, subtype='FACTOR', update=_upd_cut,
                                 description="0.25: a flat chamfer, 0.5: round, higher: fuller"),
    "cut_mode": EnumProperty(name="Type", default='RECESS', update=_upd_cut, description="What the stencil does to the part", items=[
        ('THROUGH', "Hole", "Open all the way through: you see the other side"),
        ('RECESS', "Sunk", "Pressed into the surface, with a floor"), ('RELIEF', "Raised", "Stands up from the surface")]),
    "cut_edge": EnumProperty(name="Edge", default='ROUND', update=_upd_cut, description="How the rim looks", items=[
        ('ROUND', "Round", "A soft, rounded rim"), ('CHAMFER', "Flat", "A flat bevel: crisp, machined"), ('SHARP', "Sharp", "A hard edge")]),
    "grid_corner": EnumProperty(name="Corners", default='SHARP', update=_upd_cut, description="The corners of the drawing", items=[
        ('SHARP', "Square", "Square corners"), ('FLAT', "45°", "Cut at an angle"), ('ROUND', "Round", "Rounded")]),
    "grid_foot": FloatProperty(name="Contact", default=0.0, min=0.0, subtype='DISTANCE', precision=4, step=1, update=_upd_cut,
                               description="Round the edge where the raised piece meets the part"),
    "grid_taper": FloatProperty(name="Taper", default=0.0, min=-3.0, max=0.95, subtype='FACTOR', soft_min=-1.0, update=_upd_cut,
                                description="The far end (top or floor) gets smaller, or larger below zero"),
    "grid_twist": FloatProperty(name="Twist", default=0.0, min=-math.tau, max=math.tau, subtype='ANGLE', update=_upd_cut,
                                description="Turns the far end"),
    "grid_tilt": FloatProperty(name="Tilt", default=0.0, min=-math.radians(80), max=math.radians(80), subtype='ANGLE', update=_upd_cut,
                               description="The far end leans: a slanted top, or a floor that runs like a ramp"),
    "grid_lean": FloatProperty(name="Tilt Direction", default=0.0, min=-math.tau, max=math.tau, subtype='ANGLE', update=_upd_cut,
                               description="Which way the far end leans"),
    "grid_spin": IntProperty(name="Around", default=1, min=1, max=120, update=_upd_cut,
                             description="How many times it comes round its middle, or round the axis of a turned part (1: once)"),
    "grid_csize": FloatProperty(name="Corner Size", default=0.01, min=0.0, subtype='DISTANCE', precision=4, step=1, update=_upd_cut,
                                description="How much of every corner is cut or rounded"),
    "cut_fill": FloatProperty(name="Hole Size", default=0.6, min=0.05, max=0.98, subtype='FACTOR', update=_upd_cut,
                              description="How much of its cell each shape fills"),
    "cut_count": IntProperty(name="Across", default=0, min=0, max=100, soft_max=30, update=_upd_cut,
                             description="Shapes across the short side"),
    "cut_depth": FloatProperty(name="Depth", default=0.01, min=0.0, subtype='DISTANCE', precision=4, step=1, update=_upd_cut,
                               description="How deep the stencil sinks (or how high it stands)"),
    "cut_bevel": FloatProperty(name="Bevel", default=0.5, min=0.0, max=2.0, soft_max=1.0, subtype='FACTOR', update=_upd_cut,
                               description="Size of the rounded lip of the stencil"),
    "cut_tone": EnumProperty(name="Tone", default='PART', update=_upd_cut, description="Paint of the inside of the stencil", items=[
        ('PART', "Part", "The part's own material"), ('LIGHT', "Light", ""), ('MID', "Mid", ""), ('DARK', "Dark", "")]),
    "cut_size": FloatProperty(name="Size", default=0.2, min=1e-5, subtype='DISTANCE', precision=4, step=1, update=_upd_cut),
})


def _mods(st):
    m, _c = step_cut(st)
    if m is None:
        return set()
    r = round_of(st.id_data, m)
    return {m.name} | ({r.name} if r is not None else set())


def _run(bm, p):
    """The step itself: nothing for a live cut (its modifier does it), the real cut for one in the mesh."""
    if not p.cut_in:
        return True
    obj = p.id_data
    m, c = step_cut(p)
    if m is None:
        return False
    from . import history as H
    H.mark_sources(bm)
    return cut_bm(bm, obj, m, round_of(obj, m))


def cut_bm(bm, obj, m, bev=None):
    me = bpy.data.meshes.new(TMP)
    bm.to_mesh(me)
    for mat in obj.data.materials:
        me.materials.append(mat)
    ob = bpy.data.objects.new(TMP, me)
    bpy.context.scene.collection.objects.link(ob)
    res = None
    try:
        ob.matrix_world = obj.matrix_world
        n = ob.modifiers.new("Cut", m.type)
        if m.type == 'NODES':
            from . import cutpass
            cutpass.alone(m)
            n.node_group = m.node_group
        else:
            for k in ("object", "operation", "solver", "use_self", "use_hole_tolerant", "double_threshold", "material_mode"):
                if hasattr(m, k):
                    setattr(n, k, getattr(m, k))
        if bev is not None:
            b = ob.modifiers.new("Round", 'BEVEL')
            for k in ("limit_method", "edge_weight", "width", "segments", "profile", "use_clamp_overlap", "miter_outer", "miter_inner"):
                setattr(b, k, getattr(bev, k))
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        res = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        if not len(res.polygons):
            return False
        for k in (ROUND_ATTR, HS.SEAM_ATTR, "mk_part", "mk_deep"):
            a = res.attributes.get(k)
            if a is not None:
                res.attributes.remove(a)
        bm.clear()
        bm.from_mesh(res)
        for f in bm.faces:
            f.select = False
        return True
    finally:
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        if res is not None:
            bpy.data.meshes.remove(res)


def signature(obj, st):
    """What an in-mesh cut depends on: the cutter's place on the part, its shape and how it cuts."""
    m, c = step_cut(st)
    if m is None:
        return ""
    import numpy as np
    me = c.data
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    mx = obj.matrix_world.inverted_safe() @ c.matrix_world
    r = round_of(obj, m)
    vals = (tuple(round(v, 5) for row in mx for v in row), len(me.polygons), hash(np.round(co, 5).tobytes()),
            str([(x.type, x.show_viewport) for x in c.modifiers]),
            m.type, HS.cut_operation(m), m.solver if m.type == 'BOOLEAN' else "",
            (round(r.width, 6), r.segments, round(r.profile, 3)) if r is not None else ())
    return str(hash(vals))


def refresh(obj, steps=None, force=False):
    """Rebuild the part when an in-mesh cut changed (its cutter moved, its values)."""
    from . import history as H
    todo = []
    for st in steps or [s for s in obj.modpro_hist.steps if s.op in OPS and s.cut_in]:
        sig = signature(obj, st)
        if sig != st.cut_sig or force:
            todo.append((st, sig))
    if not todo:
        return False

    def put():
        for st, sig in todo:
            st.cut_sig = sig
    H.record_manual(obj)
    _quiet(put)
    H.replay(obj, check_manual=False)
    place_mods(obj)
    return True


def place_mods(obj):
    """Modifiers of in-mesh cuts stay off (the mesh has the cut already); the live ones show as their step says."""
    for st in obj.modpro_hist.steps:
        if st.op not in OPS:
            continue
        m, c = step_cut(st)
        if m is None:
            continue
        show = st.enabled and not st.cut_in
        for x in (m, round_of(obj, m)):
            if x is not None and (x.show_viewport != show or x.show_render != show):
                x.show_viewport = x.show_render = show
        rv = bpy.data.objects.get(c.get("mako_bolts", ""))
        if rv is not None and rv.hide_viewport == st.enabled:
            rv.hide_viewport = rv.hide_render = not st.enabled       # the bolts of a Plating go with its step
        if bool(c.get(IN)) != st.cut_in:
            if st.cut_in:
                c[IN] = True
            else:
                del c[IN]


def _title(c):
    from . import patternfill as PF
    got = PF.stored(c)
    if c.get("mako_grid"):
        return "Grid Cut"
    if c.get("mako_plating"):
        return "Plating"
    if c.name.startswith(("Edge Kit", "Auto Panels")):
        return c.name.split(".")[0]
    if got:
        return PF.CATALOG.get(got[0]["pattern"], ("Stencil",))[0]
    n = c.name.split(".")[0]
    return {"Cutter": "Cut", "Draw Cutter": "Draw Cut"}.get(n, n if n.lower().startswith(("cut", "instant")) else f"Cut {n}")[:60]


def _fill_more(st, p, r):
    from . import patternfill as PF
    q = PF.resolve(p)
    st.cut_mode, st.cut_fill = q["mode"], 1.0 - p["gap"]
    st.cut_edge = p["edge"] if p["edge"] in {'CHAMFER', 'SHARP'} else 'ROUND'
    st.cut_count = q["across"] if "stamp" not in r and "spots" not in r and "panels" not in r and q["layout"] == 'FILL' else 0


def _old(obj):
    """Stencil steps of files from before the Type existed."""
    return [st for st in obj.modpro_hist.steps if st.op == 'STENCIL' and not st.is_property_set("cut_mode")]


def _shown(st, field):
    """The values that do something: a hole has no depth, a single stencil has a size, a pattern a hole size."""
    if field == "cut_depth":
        return st.cut_mode != 'THROUGH' or not HS._is_closed(st.id_data)        # on a sheet: how thick the rim of the hole is
    if field == "cut_bevel":
        return st.cut_edge != 'SHARP'
    if field in {"cut_size", "cut_fill", "cut_count", "grid_spin", "cut_mirror"}:
        from . import patternfill as PF
        got = PF.stored(step_cut(st)[1]) if step_cut(st)[1] is not None else None
        single = bool(got and "stamp" in got[1])
        if field == "cut_fill" and got and not PF.uses_gap(got[0]["pattern"]):
            return False
        return single if field in {"cut_size", "grid_spin", "cut_mirror"} else not single and (st.cut_count > 0 or field == "cut_fill" and "panels" not in (got[1] if got else {}))
    return True


def _fill(obj, st, m, c):
    """The step's values from the cut as it is."""
    from . import detailshapes as DS
    from . import patternfill as PF
    got = PF.stored(c)
    if c.get("mako_plating"):
        from . import plating as PT
        st.op = 'PLATE'
        for k, v in {**PT.DEFAULTS, **PT.stored(c)[0]}.items():
            setattr(st, "plate_" + k, v)
    elif c.get("mako_grid"):
        from . import facegrid as FG
        d = FG.unpack(c)
        st.op = 'GRID'
        st.cut_mode, st.cut_depth, st.cut_edge, st.cut_bevel = d["mode"], d["depth"], d["edge"], d["lip"]
        st.grid_spin = d.get("spin", 1)
        for k in ("foot", "taper", "twist", "tilt", "lean"):
            setattr(st, "grid_" + k, d.get(k, 0.0))
        st.grid_corner, st.grid_csize, st.cut_tone = d["every"][0], d["every"][1], c.get("modpro_tone", 'PART')
    elif got:
        p, r = got
        st.op = 'STENCIL'
        st.cut_size = r.get("stamp", 0.0) or 1.0
        rep = r.get("repeat") or {}
        st.grid_spin = rep.get("spin", 1)
        st.cut_mirror = next((k for k, v in MIRROR.items() if v == rep.get("mirror", "")), 'NONE')
        pitch = r.get("stamp")
        auto = PF.auto_depth(p["pattern"], PF.resolve(p)["mode"], pitch, True) if pitch else float(c.data.get("mk_depth", 0.01))
        st.cut_depth = p["depth"] if p["depth"] > 0 else auto
        st.cut_bevel = max(p["edge_size"], 0.05)         # also for a sharp edge: picking Round later shows something
        _fill_more(st, p, r)
        st.cut_tone = c.get("modpro_tone", 'PART')
    else:
        st.op = 'CUT'
        bev = round_of(obj, m)
        if bev is not None:
            st.cut_round, st.cut_segments, st.cut_profile = bev.width, bev.segments, bev.profile


def sync(obj):
    """Every cut of the part has its step, every cut step its cut, in an order that holds. True when something changed."""
    from . import history as H
    if obj is None or obj.type != 'MESH' or obj.get("modpro_preview") or H.not_editable(obj) or obj.data.users > 1:
        return False
    h = obj.modpro_hist
    for st in _old(obj):
        got = PF_stored(step_cut(st)[1])
        if got:
            _quiet(lambda: _fill_more(st, *got))
    mine = cuts(obj)
    seen = set()
    for _m, c in mine:                        # a duplicated cutter starts with the id of the first
        if c.get(CID) in seen:
            del c[CID]
        seen.add(cid_of(c))
    steps = {st.cut_id for st in h.steps if st.op in OPS}
    dead = [i for i, st in enumerate(h.steps) if st.op in OPS and st.cut_id not in seen]
    gone = [(m, c) for m, c in mine if c.get(IN) and cid_of(c) not in steps]        # baked with the History: the mesh has it
    new = [(m, c) for m, c in mine if cid_of(c) not in steps and not c.get(IN)]
    for m, c in gone:
        drop_cut(obj, m, c)
    if new and len(obj.data.vertices) > BASE_MAX and not len(h.steps):
        new = []
    if not (dead or new or gone):
        return False
    lost = any(h.steps[i].cut_in for i in dead)

    def work():
        for i in reversed(dead):
            h.steps.remove(i)
        if new and not len(h.steps) and h.base_mesh is None and not h.result_sig:
            bm, owned = H.current_bm(obj)
            H.start_history(obj, bm)
            if owned:
                bm.free()
        for m, c in new:
            st = H._new_step(h, 'PLATE' if c.get("mako_plating") else 'GRID' if c.get("mako_grid") else 'STENCIL' if _is_stencil(c) else 'CUT', _title(c))
            st.cut_id = cid_of(c)
            _fill(obj, st, m, c)
        H.settle_cuts(h)
        if new:
            h.active = next((i for i, s in enumerate(h.steps) if s.op in OPS and s.cut_id == cid_of(new[-1][1])), h.active)
        h.active = min(h.active, len(h.steps) - 1)
    _quiet(work)
    if lost:
        H.replay(obj)
    if not len(h.steps):
        hsteps.drop_empty_history(obj)
    from . import hud
    try:
        hud.ensure_running()
        hud.tag_redraw()
    except Exception:
        pass
    return True


def PF_stored(c):
    from . import patternfill as PF
    return PF.stored(c) if c is not None else None


def _is_stencil(c):
    from . import patternfill as PF
    return PF.stored(c) is not None


def drop_cut(obj, m, c):
    """Take a cut off the part: its modifiers and its cutter (unless another part is cut by it)."""
    r = round_of(obj, m)
    g = m.node_group if m.type == 'NODES' else None
    for x in (r, m):
        if x is not None:
            obj.modifiers.remove(x)
    ST.tidy_normals(obj)
    if g is not None and g.users == 0:
        bpy.data.node_groups.remove(g)
    if any(k is c for o in bpy.data.objects if o.type == 'MESH' and o is not obj for _m, k, _o in HS.cut_mods(o)):
        return
    rv = bpy.data.objects.get(c.get("mako_bolts", ""))
    if rv is not None and rv.get("mako_bolts_of") == c.name:
        bpy.data.objects.remove(rv)
    me = c.data
    for ch in list(c.children):
        bpy.data.objects.remove(ch)
    bpy.data.objects.remove(c)
    if me.users == 0:
        bpy.data.meshes.remove(me)


def absorb(obj):
    """After a step was moved by hand: a live cut that now stands before a mesh step goes into the mesh there."""
    h = obj.modpro_hist
    last = max((i for i, st in enumerate(h.steps) if st.op not in OPS), default=-1)
    todo = [st for i, st in enumerate(h.steps) if i < last and st.op in OPS and not st.cut_in]

    def put():
        for st in todo:
            st.cut_in = True
            st.cut_sig = signature(obj, st)
    if todo:
        _quiet(put)
    return bool(todo)


# ---------------------------------------------------------------- History hooks
def _install():
    from . import history as H
    if getattr(H, "_mako_cutsteps", None):
        return
    orig = H._mako_cutsteps = H.reconcile_mods

    def reconcile_mods(obj, dropped=(), _o=orig):
        gone = [(m, c) for m, c in cuts(obj) if m.name in dropped and c.get(CID) and step_of(obj, c) is None]
        for m, c in gone:
            names = {m.name} | ({round_of(obj, m).name} if round_of(obj, m) else set())
            dropped = set(dropped) - names
            drop_cut(obj, m, c)
        _o(obj, dropped)
        place_mods(obj)
    H.reconcile_mods = reconcile_mods


def _uninstall():
    from . import history as H
    if getattr(H, "_mako_cutsteps", None):
        H.reconcile_mods = H._mako_cutsteps
        H._mako_cutsteps = None


_queue = set()


def _busy():
    from . import modalkeys
    return modalkeys.busy()


def _tick():
    """After something changed: cuts and steps together, in-mesh cuts rebuilt when their cutter moved."""
    if _busy():
        return 0.2
    names = list(_queue)
    _queue.clear()
    for n in names:
        o = bpy.data.objects.get(n)
        if o is None or o.type != 'MESH' or o.library is not None:
            continue
        try:
            from . import cutmates
            cutmates.tend(o)
            sync(o)
            if o.mode == 'OBJECT':
                refresh(o)
        except Exception as e:              # a bookkeeping error must never stop the user
            print("Mako cuts in the History:", e)
    return None


def _wants(o):
    """Cheap test: does this part have a cut without a step, or the other way round?"""
    if _old(o):
        return True
    from . import cutmates
    if o.get("mako_me") is not None or HS.cut_mods(o):
        if HS.cut_mods(o) and cutmates.wants(o):
            return True
    ids = {st.cut_id for st in o.modpro_hist.steps if st.op in OPS}
    mine = {c.get(CID) for _m, c in cuts(o)}
    return ids != mine


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph=None):
    from . import history as H
    if H._guard:
        return
    dg = depsgraph or bpy.context.evaluated_depsgraph_get()
    for u in dg.updates:
        o = getattr(u.id, "original", None)
        if isinstance(o, (bpy.types.Mesh, bpy.types.Material)):      # a slot filled, faces painted
            o = getattr(bpy.context, "object", None)
        if not isinstance(o, bpy.types.Object) or o.type != 'MESH' or o.name == TMP or o.get("modpro_preview"):
            continue
        if o.get(HS.CUTTER_TAG) is not None:
            if o.parent is not None and o.get(IN):
                _queue.add(o.parent.name)
        elif (len(o.modifiers) or len(o.modpro_hist.steps)) and _wants(o):
            _queue.add(o.name)
    if _queue and not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.05)


# ---------------------------------------------------------------- tools
class MODPRO_OT_round_cut(bpy.types.Operator):
    """Round the edge a cut leaves, live: the picked cut (its step in the History, or the selected cutters), else every cut
    of the part. Drag = radius, wheel = smoothness, Shift = fine"""
    bl_idname = "modpro.round_cut"
    bl_label = "Round Cut"
    bl_options = {'REGISTER', 'UNDO'}

    width: FloatProperty(name="Radius", default=0.0, min=0.0, subtype='DISTANCE', precision=4)
    segments: IntProperty(name="Smoothness", default=6, min=1, max=32)
    profile: FloatProperty(name="Edge Shape", default=0.5, min=0.05, max=1.0, subtype='FACTOR')

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and context.mode == 'OBJECT'

    def _targets(self, context):
        o = context.active_object
        sel = [c for c in context.selected_objects if c.get(HS.CUTTER_TAG) is not None and c.parent is not None and c.parent.type == 'MESH']
        if sel:
            return [(c.parent, c) for c in sel if not _is_stencil(c)]
        sync(o)
        h = o.modpro_hist
        if 0 <= h.active < len(h.steps) and h.steps[h.active].op == 'CUT':
            _m, c = step_cut(h.steps[h.active])
            if c is not None:
                return [(o, c)]
        return [(o, c) for _m, c in cuts(o) if not _is_stencil(c)]

    def _apply(self, todo, width):
        for o, c in todo:
            st = step_of(o, c)
            if st is None:
                set_round(o, c, width, self.segments, self.profile)
                continue

            def put(st=st):
                st.cut_round, st.cut_segments, st.cut_profile = width, self.segments, self.profile
            _quiet(put)
            set_round(o, c, width, self.segments, self.profile)
            if st.cut_in:
                refresh(o, [st])

    def execute(self, context):
        todo = self._targets(context)
        if not todo:
            self.report({'INFO'}, "No cuts to round on this part (a stencil has its own Bevel in the History)")
            return {'CANCELLED'}
        self._apply(todo, self.width)
        return {'FINISHED'}

    def invoke(self, context, event):
        self.todo = self._targets(context)
        if not self.todo:
            return self.execute(context)
        self.before = [(o, c, *self._now(o, c)) for o, c in self.todo]
        w = self.before[0][2]
        self.segments, self.profile = self.before[0][3], self.before[0][4]
        size = max(max(self.todo[0][0].dimensions), 1e-4)
        self.width = w or size * 0.01
        self.w0, self.x0 = self.width, event.mouse_region_x
        self._apply(self.todo, self.width)
        context.window_manager.modal_handler_add(self)
        from .edgetools import overlay_on
        overlay_on()
        self._text(context, event)
        return {'RUNNING_MODAL'}

    @staticmethod
    def _now(o, c):
        m = next(m for m, k in cuts(o) if k is c)
        b = round_of(o, m)
        return (b.width, b.segments, b.profile) if b is not None else (0.0, 6, 0.5)

    def _text(self, context, event):
        from .edgetools import GOLD, GREY, WHITE, _redraw, hud
        from .modalkeys import unit
        n = len(self.todo)
        hud(event, [("ROUND CUT" + (f" · {n} cuts" if n > 1 else ""), WHITE, 12),
                    (f"radius {unit(self.width)} · {self.segments} segments", GOLD, 11),
                    ("move = radius · wheel = smoothness · Shift = fine · click done · Esc back", GREY, 9.5)])
        _redraw(context)

    def modal(self, context, event):
        from .edgetools import _redraw, overlay_off
        t, press = event.type, event.value == 'PRESS'
        if t == 'MOUSEMOVE':
            d = (event.mouse_region_x - self.x0) * (0.1 if event.shift else 1.0)
            self.width = self.w0 * math.exp(max(min(d / 120, 8), -12))
            self._apply(self.todo, self.width)
            self._text(context, event)
        elif t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not event.alt:
            self.segments = min(max(self.segments + (1 if t == 'WHEELUPMOUSE' else -1), 1), 32)
            self._apply(self.todo, self.width)
            self._text(context, event)
        elif press and t in {'LEFTMOUSE', 'RET', 'NUMPAD_ENTER', 'SPACE'} and not event.alt:
            overlay_off()
            _redraw(context)
            return {'FINISHED'}
        elif press and t in {'ESC', 'RIGHTMOUSE'}:
            for o, c, w, s, p in self.before:
                self.segments, self.profile = s, p
                self._apply([(o, c)], w)
            overlay_off()
            _redraw(context)
            return {'CANCELLED'}
        elif t in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} or event.alt:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


class MODPRO_OT_cuts_into_mesh(bpy.types.Operator):
    """Put the live cuts of this part into the mesh, as History steps: then you can select, bevel and extrude their edges in
    Edit Mode. Nothing is lost: the cutters stay, and In Mesh in the step's balloon takes a cut back out"""
    bl_idname = "modpro.cuts_into_mesh"
    bl_label = "Cuts into Mesh"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and context.mode == 'OBJECT'

    def execute(self, context):
        o = context.active_object
        if o.get(HS.CUTTER_TAG) is not None and o.parent is not None:
            o = o.parent
        sync(o)
        todo = [st for st in o.modpro_hist.steps if st.op in OPS and st.enabled and not st.cut_in]
        if not todo:
            self.report({'INFO'}, "No live cuts on this part")
            return {'CANCELLED'}

        def put():
            for st in todo:
                st.cut_in = True
        _quiet(put)
        refresh(o, todo, force=True)
        bad = [st.name for st in todo if st.broken]
        self.report({'WARNING'} if bad else {'INFO'}, f"Didn't work: {', '.join(bad)}" if bad else
                    f"{len(todo)} cut{'s' if len(todo) != 1 else ''} in the mesh: work on their edges in Edit Mode")
        return {'FINISHED'}


hsteps.kind('CUT', _run, "Cut", "cut_box",
            (("cut_round", "Round Edge"), ("cut_segments", "Smoothness"), ("cut_profile", "Edge Shape"), ("cut_in", "In Mesh")),
            mods=_mods)
hsteps.kind('STENCIL', _run, "Stencil", "detail_stamp",
            (("cut_mode", "Type"), ("cut_depth", "Depth"), ("cut_edge", "Edge"), ("cut_bevel", "Bevel"), ("cut_size", "Size"), ("grid_spin", "Around"), ("cut_mirror", "Mirror"),
             ("cut_fill", "Hole Size"), ("cut_count", "Across"), ("cut_tone", "Tone"), ("cut_in", "In Mesh")), mods=_mods)
G.SHOWN['STENCIL'] = _shown
hsteps.kind('GRID', _run, "Grid Cut", "face_grid",
            (("cut_mode", "Type"), ("cut_depth", "Depth"), ("grid_foot", "Contact"), ("grid_taper", "Taper"),
             ("grid_twist", "Twist"), ("grid_tilt", "Tilt"), ("grid_lean", "Tilt Direction"), ("grid_spin", "Around"), ("grid_corner", "Corners"), ("grid_csize", "Corner Size"), ("cut_edge", "Edge"),
             ("cut_bevel", "Bevel"), ("cut_tone", "Tone"), ("cut_in", "In Mesh")), mods=_mods)


def _plate_field(k):
    from .plating import FIELDS
    kind, kw = FIELDS[k]
    return kind(**{**kw, "update": _upd_cut})


hsteps.fields({"plate_" + k: _plate_field(k) for k in plating.DEFAULTS})
hsteps.kind('PLATE', _run, "Plating", "plating",
            tuple(("plate_" + k, n) for k, n in (("rows", "Rows"), ("cols", "Columns"), ("gap", "Gap"), ("depth", "Depth"), ("shift", "Shift"), ("uneven", "Uneven"),
                                                 ("sunk", "Deeper"), ("hatch", "Hatches"), ("vent", "Slots"), ("seed", "Layout"), ("bolts", "Bolts"), ("bolt", "Bolt Size"),
                                                 ("space", "Bolt Spacing"), ("cut", "Cut Corners"), ("margin", "Margin"))) + (("cut_in", "In Mesh"),), mods=_mods)
G.SHOWN['PLATE'] = lambda st, f: st.plate_bolts or f not in {"plate_bolt", "plate_space"}


def _grid_shown(st, f):
    if f == "grid_csize":
        return st.grid_corner != 'SHARP'
    if f == "grid_foot":
        return st.cut_mode == 'RELIEF'
    if f == "grid_lean":
        return abs(st.grid_tilt) > 1e-4
    return _shown(st, f)


G.SHOWN['GRID'] = _grid_shown

_HOOKS = (("save_pre", flush), ("undo_post", _finish_light), ("redo_post", _finish_light), ("load_post", _finish_light))
_classes = (MODPRO_OT_round_cut, MODPRO_OT_cuts_into_mesh)


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    _install()
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    for name, fn in _HOOKS:
        h = getattr(bpy.app.handlers, name)
        if fn not in h:
            h.append(fn)


def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    for name, fn in _HOOKS:
        h = getattr(bpy.app.handlers, name)
        if fn in h:
            h.remove(fn)
    for fn in (_tick, _follow):
        if bpy.app.timers.is_registered(fn):
            bpy.app.timers.unregister(fn)
    _queue.clear()
    _due.clear()
    _uninstall()
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
