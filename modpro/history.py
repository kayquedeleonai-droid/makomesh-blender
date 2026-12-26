"""Historico editavel por peca.

Cada acao de geometria vira um passo guardado no objeto (acao + parametros +
onde foi aplicada). Mudar qualquer passo refaz a peca desde a base.

Onde o passo foi aplicado e lembrado de dois jeitos: pelo numero do elemento
(quando a malha antes do passo tem a mesma quantidade de elementos) e pela
posicao/direcao relativa a caixa da peca (quando um passo anterior mudou a
quantidade). Se nao der para achar, o passo fica marcado em vermelho e e pulado.

Edicoes feitas a mao entram sozinhas no historico:
- mexeu so na posicao dos vertices -> passo "Edicao manual (posicao)"
- mudou a topologia (apagou, faca, loop cut...) -> passo "Edicao manual (topologia)",
  que vira a nova base: os passos de antes ficam travados.
"""

import base64
import json
import zlib
from math import pi, radians

import bmesh
import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, IntProperty,
                       PointerProperty, StringProperty, FloatVectorProperty)
from mathutils import Vector, kdtree

from . import geomops as G
from . import stepkinds as _SK   # new step kinds (Variable Bevel, Clean + Bevel, Edge Flow): fills geomops

_guard = False
TMP_NAME = "Mako_tmp"


# ---------------------------------------------------------------------------
# Propriedades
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
    "width": _dist("Size", 0.05, 1e-4),
    "segments": IntProperty(name="Segments", default=3, min=1, max=100, soft_max=24, update=_step_upd),
    "profile": FloatProperty(name="Profile", default=0.5, min=0.0, max=1.0, subtype='FACTOR', update=_step_upd),
    "vertices": BoolProperty(name="Vertices Only", default=False, update=_step_upd),
    "pl_width": _dist("Width", 0.03, 1e-4, 0.1),
    "pl_depth": _dist("Depth", 0.03, 1e-4, 0.1),
    "flat_plane": EnumProperty(name="Plane", default='AUTO', update=_step_upd, items=[
        ('AUTO', "Auto", "The plane the points lie closest to (a row of points: their bumps along the "
                         "surface are pressed out)"),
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
                                description="Turn the circle: 0 = the turn that keeps the wireframe straightest"),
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
# Utilidades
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


def sig_mesh(me):
    """Fingerprint of a mesh: counts, three weighted sums of the positions (linear, second moments and one that
    depends on vertex order, so a centred scale / rotate / mirror by hand is noticed) and the hand marks
    (seams, sharp edges, smooth faces, creases, bevel weights)."""
    import numpy as np
    nv, ne, nf = len(me.vertices), len(me.edges), len(me.polygons)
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
    ev = np.zeros(ne * 2, np.int32)
    me.edges.foreach_get("vertices", ev)
    mid = (co[ev[0::2]] + co[ev[1::2]]) * 0.5 if ne else np.zeros((0, 3))
    we = 7.0 + mid @ np.array([1.3, 2.1, 2.9]) if ne else np.zeros(0)
    for prop in ("use_seam", "use_edge_sharp"):
        b = np.zeros(ne, bool)
        me.edges.foreach_get(prop, b)
        out.append(f"{int(b.sum())}:{float((we * b).sum()):.4f}")
    fsm = np.zeros(nf, bool)
    me.polygons.foreach_get("use_smooth", fsm)
    if nf:
        fc = np.zeros(nf * 3, np.float32)
        me.polygons.foreach_get("center", fc)
        wf = 7.0 + fc.astype(np.float64).reshape(-1, 3) @ np.array([1.7, 2.3, 3.1])
    else:
        wf = np.zeros(0)
    out.append(f"{int(fsm.sum())}:{float((wf * fsm).sum()):.4f}")
    for name in ("crease_edge", "bevel_weight_edge"):
        a = me.attributes.get(name)
        if a is not None and a.domain == 'EDGE' and len(a.data) == ne:
            v = np.zeros(ne, np.float32)
            a.data.foreach_get("value", v)
            out.append(f"{float((we * v.astype(np.float64)).sum()):.4f}")
        else:
            out.append("0.0000")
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
    """Guarda onde esta a selecao: posicao exata, posicao relativa a caixa e direcao."""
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
    """Para cada registro acha o elemento atual mais proximo (posicao + direcao)."""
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


def restore(bm, packed):
    d = _unpack(packed)
    if d is None:
        return False
    for seq in (bm.verts, bm.edges, bm.faces):
        for x in seq:
            x.select = False
    lo, size = _bounds(bm)
    diag = max(size.length, 1e-6)
    tight = diag * 1e-4
    sel = None
    for normalized, tf, te, tv in ((False, tight, tight, tight), (True, 0.35, 0.3, 0.2)):
        faces = _match(list(bm.faces), d["f"], lambda f: f.calc_center_median(), _face_extra,
                       lo, size, normalized, tf)
        if faces is None:
            continue
        # posicao exata: restaura tudo (faces, arestas e vertices marcados)
        # posicao relativa: so o principal (faces, senao arestas, senao vertices)
        edges = _match(list(bm.edges), d["e"], _edge_mid, _edge_extra, lo, size, normalized, te) \
            if (not normalized or not d["f"]) else []
        if edges is None:
            continue
        verts = _match(list(bm.verts), d["v"], lambda v: v.co, lambda v, r: 0.0, lo, size, normalized, tv) \
            if (not normalized or (not d["f"] and not d["e"])) else []
        if verts is None:
            continue
        sel = (faces, edges, verts)
        break
    if sel is None:
        return False
    faces, edges, verts = sel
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
# Reconstrucao
# ---------------------------------------------------------------------------

def last_checkpoint(h):
    idx = -1
    for i, st in enumerate(h.steps):
        if st.enabled and st.op == 'CHECKPOINT' and st.mesh is not None:
            idx = i
    return idx


def _base_bm(obj):
    from . import props
    h = hist(obj)
    bm = bmesh.new()
    if h.base_mesh is not None:
        bm.from_mesh(h.base_mesh)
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


_prefix = {}        # part -> (key, step index, bmesh): the part as it is just before its selected step


def _step_key(st):
    vals = [st.op, st.enabled, st.sel, st.data, st.mesh.name if st.mesh is not None else ""]
    for k in STEP_FIELDS:
        v = getattr(st, k)
        vals.append(tuple(v) if not isinstance(v, (str, int, float, bool)) else v)
    return hash(tuple(vals))


def clear_cache(obj=None):
    for k in ([obj.as_pointer()] if obj is not None else list(_prefix)):
        c = _prefix.pop(k, None)
        if c is not None:
            c[2].free()


def replay_to_bm(obj, upto=None):
    """Rebuild the part from its base (or the last manual topology edit). While a step's value is dragged only
    that step and the ones after it run: the part as it was just before the selected step is kept in memory,
    keyed by everything that made it (the start mesh and every earlier step's values)."""
    h = hist(obj)
    ck = last_checkpoint(h)
    if ck >= 0:
        bm = bmesh.new()
        bm.from_mesh(h.steps[ck].mesh)
        begin = ck + 1
    else:
        bm = _base_bm(obj)
        begin = 0
        if bm is None:
            return None
    end = len(h.steps) if upto is None else min(upto, len(h.steps))
    use_cache = upto is None and len(bm.verts) <= 20000 and begin < end
    keys, start = [], begin
    if use_cache:
        run = hash(("mako", sig_bm(bm), begin))
        for i in range(begin, end):
            run = hash((run, _step_key(h.steps[i])))
            keys.append(run)
        c = _prefix.get(obj.as_pointer())
        if c is not None and begin < c[1] <= end and keys[c[1] - begin - 1] == c[0]:
            bm.free()
            bm = c[2].copy()
            start = c[1]
    snap = h.active if use_cache and begin < h.active < end else None
    for i in range(start, end):
        st = h.steps[i]
        if not st.enabled or st.op == 'CHECKPOINT':
            continue
        ok = False
        if i > start or start > begin:  # packed copy: elements in a fixed order (a step's deletions leave holes
            nb = bm.copy()              # that the next step would refill in another order), so a rebuild from
            bm.free()                   # the cache and a full one run every step on the very same mesh
            bm = nb
        if i == snap:
            c = _prefix.get(obj.as_pointer())
            if c is None or c[1] != i or c[0] != keys[i - begin - 1]:
                clear_cache(obj)
                if len(_prefix) > 32:
                    clear_cache()
                _prefix[obj.as_pointer()] = (keys[i - begin - 1], i, bm.copy())
        bm.normal_update()          # a step before may leave new faces without normals (garbage, not zero):
        try:                        # every step starts from true normals, so a rebuild always gives the same part
            if st.op == 'MOVE':
                ok = _apply_moves(bm, _unpack(st.data) or {"m": []}, st.influence)
            else:
                if G.ensure_layers(bm, st):
                    pass
                if G.NEEDS.get(st.op) is None or (st.op == 'SUPPORT' and st.support_auto):
                    ok = G.apply(st.op, bm, st)
                elif restore(bm, st.sel):
                    ok = G.apply(st.op, bm, st)
        except Exception as e:  # um passo quebrado nunca derruba a peca
            print("Mako history:", st.name, e)
            ok = False
        if st.broken != (not ok):
            st.broken = not ok
    bm.normal_update()
    return bm


MARK_LAYERS = ("crease_edge", "bevel_weight_edge")


def _apply_moves(bm, data, influence):
    moves = data.get("m", [])
    ok = True
    if moves:
        ok = _apply_positions(bm, moves, influence)
    if data.get("k") or data.get("s"):
        ok = _apply_marks(bm, data.get("k", []), data.get("s", [])) and ok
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


def _apply_marks(bm, erecs, frecs):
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
    frecs = []
    for f in cur.faces:
        x = fk.get(frozenset(v.index for v in f.verts))
        if x is not None and x.smooth != f.smooth:
            c = f.calc_center_median()
            frecs.append(_r(c) + _norm(c, lo, size) + [round(n, 5) for n in f.normal] + [int(f.smooth)])
    return erecs, frecs


def _tmp_mesh():
    me = bpy.data.meshes.get(TMP_NAME)
    if me is None:
        me = bpy.data.meshes.new(TMP_NAME)
    return me


def write_bm(obj, bm):
    if len(obj.modpro_creases.sets):
        from . import crease
        crease.reapply_bm(obj, bm)      # crease sets come back on every rebuilt mesh
    me = obj.data
    if obj.mode == 'EDIT':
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
    if _guard:
        return False
    _guard = True
    try:
        if check_manual:
            record_manual(obj)
        bm = replay_to_bm(obj)
        if bm is None:
            return False
        write_bm(obj, bm)               # crease sets are written into bm first, so the result saved has them
        save_result(obj, bm)
        bm.free()
        reconcile_mods(obj)
        sync_linked(obj)
    finally:
        _guard = False
    from . import hud
    try:
        hud.tag_redraw()
    except Exception:
        pass
    return True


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
    """Guarda o ultimo resultado: serve para descobrir depois o que foi mexido a mao."""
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
                copy_step(st, hd.steps.add())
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


def record_manual(obj):
    """Se a malha foi mexida fora do Mako, guarda isso como um passo."""
    global _guard
    h = hist(obj)
    if not h.result_sig:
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
        moves, erecs, frecs = [], [], []
        if same:
            # topologia igual: acha cada vertice que mexeu (pela ordem; confere que o resto bate)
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
                same = False  # ligacoes diferentes: virou outra topologia
            else:
                for a, b in zip(expected.verts, cur.verts):
                    if (b.co - a.co).length > diag * 1e-6:
                        moves.append(_r(a.co) + _norm(a.co, lo, size) + _r(b.co - a.co))
                erecs, frecs = _diff_marks(expected, cur)
        if same and not (moves or erecs or frecs):
            h.result_sig = sig          # nothing really changed (an older signature, float noise): no empty step
        elif same:
            st = _new_step(h, 'MOVE', None if moves else "Manual edit (marks)")
            d = {"m": moves}
            if erecs:
                d["k"] = erecs
            if frecs:
                d["s"] = frecs
            st.data = _pack(d)
            save_result(obj, cur)
        else:
            me = bpy.data.meshes.new(f"Mako {obj.name} base")
            cur.to_mesh(me)
            st = _new_step(h, 'CHECKPOINT')
            st.mesh = me
            save_result(obj, cur)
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
    """Primeiro passo: define a base (procedural ou copia da malha atual)."""
    from . import props
    h = hist(obj)
    if len(h.steps) or h.base_mesh is not None:
        return
    s = obj.modpro
    if not (s.kind in props.MESH_KINDS and s.live):
        me = bpy.data.meshes.new(f"Mako {obj.name} base")
        bm_now.to_mesh(me)
        h.base_mesh = me
        save_result(obj, bm_now)
        return
    base = _base_bm(obj)
    save_result(obj, base if base is not None else bm_now)
    if base is not None:
        base.free()


def add_step(context, op, **params):
    """Executa uma acao na selecao atual e guarda como passo do historico."""
    global _guard
    obj = context.active_object
    if obj is None or obj.type != 'MESH':
        return None
    h = hist(obj)
    bm, owned = current_bm(obj)
    if not len(h.steps) and h.base_mesh is None:
        start_history(obj, bm)
    if owned:
        bm.free()
    record_manual(obj)  # o que foi mexido a mao antes desta acao entra no historico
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
        # o resultado sai sempre da reconstrucao: o que voce ve e o que o historico refaz depois
        new = replay_to_bm(obj)
        if new is None or h.steps[len(h.steps) - 1].broken:
            if new is not None:
                new.free()
            h.steps.remove(len(h.steps) - 1)
            return None
        write_bm(obj, new)
        save_result(obj, new)
        new.free()
        h.active = len(h.steps) - 1
        sync_linked(obj)
    finally:
        _guard = False
    from . import hud
    hud.ensure_running()
    return st


def bake(obj):
    """Assa o historico: a malha fica como esta e os passos somem."""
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
    clear_cache(obj)
    for o in _linked(obj):
        if len(o.modpro_hist.steps) or o.modpro_hist.base_mesh is not None:
            bake(o)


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
    """Mudar a origem de uma peca com historico: move a base e os checkpoints junto."""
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
        h = hist(o)
        bm, owned = current_bm(o)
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
            failed.append(o.name)
        else:
            h.active = len(h.steps) - 1
            done_.append(o.name)
    return done_, failed


# ---------------------------------------------------------------------------
# Operadores do historico
# ---------------------------------------------------------------------------

STEP_OPS = [(k, v, "") for k, v in G.TITLES.items() if k not in {'MOVE', 'CHECKPOINT'}]


class MODPRO_OT_step(bpy.types.Operator):
    """Run the action and keep it in the part's history"""
    bl_idname = "modpro.step"
    bl_label = "Action"
    bl_options = {'REGISTER', 'UNDO'}

    op: EnumProperty(items=STEP_OPS)
    mark_kind: EnumProperty(name="Type", default='SHARP', items=[
        ('SHARP', "Sharp", ""), ('CREASE', "Crease", ""), ('SEAM', "Seam", ""),
        ('BEVEL_WEIGHT', "Bevel Weight", "")])
    mark_clear: BoolProperty(default=False)
    sym_axis: EnumProperty(default='X', items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    sym_positive: BoolProperty(default=True)

    @classmethod
    def description(cls, context, props):
        return f"{G.TITLES.get(props.op, '')} (kept in the history, editable later)"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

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
            self.report({'WARNING'}, f"{G.TITLES[op]}: the selection doesn't work for this action")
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

    action: EnumProperty(items=[
        ('BASE', "Base", "Show the base parameters"),
        ('DELETE', "Delete", "Delete the step and rebuild the part"),
        ('DUPLICATE', "Duplicate", "Repeat the step right after"),
        ('UP', "Move Up", "Do this step earlier"),
        ('DOWN', "Move Down", "Do this step later"),
        ('RECORD', "Record Manual Edit", "Record what you changed by hand now"),
        ('BAKE', "Bake History", "Keep the mesh as it is and clear the history"),
        ('REBUILD', "Rebuild", "Rebuild the part from the history"),
        ('UNLOCK', "Unlock", "Remove the manual topology edit that locks the earlier steps (that manual edit is lost)"),
        ('COPY_TO', "Copy to Selected", "Add this step to the other selected parts too"),
    ])

    @classmethod
    def description(cls, context, props):
        return {'BASE': "Show the base parameters", 'DELETE': "Delete the step and rebuild the part",
                'DUPLICATE': "Repeat the step right after", 'UP': "Do this step earlier",
                'DOWN': "Do this step later",
                'RECORD': "Record what you changed by hand now",
                'BAKE': "Keep the mesh as it is and clear the history",
                'REBUILD': "Rebuild the part from the history",
                'UNLOCK': "Remove the manual topology edit that locks the earlier steps (that manual edit is lost)",
                'COPY_TO': "Add this step to the other selected parts too (found there by its place on the part)",
                }.get(props.action, "History")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def execute(self, context):
        global _guard
        obj = context.active_object
        h = hist(obj)
        i = h.active
        a = self.action
        if a == 'BASE':
            h.active = -1
            return {'FINISHED'}
        if a == 'RECORD':
            st = record_manual(obj)
            self.report({'INFO'}, "Nothing changed" if st is None else f"Recorded: {st.name}")
            return {'FINISHED'}
        if a == 'BAKE':
            bake(obj)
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
            if h.steps[i].op in {'CHECKPOINT', 'MOVE'}:
                self.report({'WARNING'}, "Manual edits belong to their part: they can't be copied")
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
        replay(obj, check_manual=False)
        if dropped:
            reconcile_mods(obj, dropped)
        return {'FINISHED'}


classes = (ModProStep, ModProHistory, MODPRO_OT_step, MODPRO_OT_hist)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_hist = PointerProperty(type=ModProHistory)


def unregister():
    clear_cache()
    del bpy.types.Object.modpro_hist
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
