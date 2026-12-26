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


def sig_bm(bm):
    nv, ne, nf = len(bm.verts), len(bm.edges), len(bm.faces)
    acc = 0.0
    if nv <= 60000:
        for v in bm.verts:
            c = v.co
            acc += c.x + 3.1 * c.y + 7.3 * c.z
    else:
        bm.verts.ensure_lookup_table()
        for i in range(0, nv, max(1, nv // 512)):
            c = bm.verts[i].co
            acc += c.x + 3.1 * c.y + 7.3 * c.z
    return f"{nv}/{ne}/{nf}/{acc:.5f}"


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


def replay_to_bm(obj, upto=None):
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
    for i in range(begin, end):
        st = h.steps[i]
        if not st.enabled or st.op == 'CHECKPOINT':
            continue
        ok = False
        try:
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


def _apply_moves(bm, data, influence):
    moves = data.get("m", [])
    if not moves:
        return True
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
        save_result(obj, bm)
        write_bm(obj, bm)
        bm.free()
    finally:
        _guard = False
    from . import hud
    try:
        hud.tag_redraw()
    except Exception:
        pass
    return True


def save_result(obj, bm):
    """Guarda o ultimo resultado: serve para descobrir depois o que foi mexido a mao."""
    h = hist(obj)
    h.result_sig = sig_bm(bm)
    if h.result_mesh is None:
        h.result_mesh = bpy.data.meshes.new(f"Mako {obj.name} result")
    bm.to_mesh(h.result_mesh)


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
    cur, owned = current_bm(obj)
    sig = sig_bm(cur)
    if sig == h.result_sig:
        if owned:
            cur.free()
        return None
    prev = _guard
    _guard = True
    try:
        if h.result_mesh is not None:
            expected = bmesh.new()
            expected.from_mesh(h.result_mesh)
        else:
            expected = replay_to_bm(obj)
        same = expected is not None and (len(expected.verts), len(expected.edges), len(expected.faces)) == \
            (len(cur.verts), len(cur.edges), len(cur.faces))
        moves = []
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
        if same:
            st = _new_step(h, 'MOVE')
            st.data = _pack({"m": moves})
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
        save_result(obj, new)
        write_bm(obj, new)
        new.free()
        h.active = len(h.steps) - 1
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
        for k in ["op", "name", "enabled", "sel", "data", "mesh"] + list(STEP_FIELDS):
            setattr(dst, k, getattr(src, k))
    finally:
        _guard = False


def transform_bases(obj, matrix):
    """Mudar a origem de uma peca com historico: move a base e os checkpoints junto."""
    h = hist(obj)
    for me in [h.base_mesh] + [st.mesh for st in h.steps if st.mesh is not None]:
        if me is not None:
            me.transform(matrix)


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
    ])

    @classmethod
    def description(cls, context, props):
        return {'BASE': "Show the base parameters", 'DELETE': "Delete the step and rebuild the part",
                'DUPLICATE': "Repeat the step right after", 'UP': "Do this step earlier",
                'DOWN': "Do this step later",
                'RECORD': "Record what you changed by hand now",
                'BAKE': "Keep the mesh as it is and clear the history",
                'REBUILD': "Rebuild the part from the history"}[props.action]

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def execute(self, context):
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
        record_manual(obj)
        if a == 'DELETE':
            me = h.steps[i].mesh
            h.steps.remove(i)
            if me is not None and me.users == 0:
                bpy.data.meshes.remove(me)
            h.active = min(i, len(h.steps) - 1)
        elif a == 'DUPLICATE':
            st = h.steps.add()
            copy_step(h.steps[i], st)
            h.steps.move(len(h.steps) - 1, i + 1)
            h.active = i + 1
        elif a == 'UP' and i > 0:
            h.steps.move(i, i - 1)
            h.active = i - 1
        elif a == 'DOWN' and i < len(h.steps) - 1:
            h.steps.move(i, i + 1)
            h.active = i + 1
        replay(obj, check_manual=False)
        return {'FINISHED'}


classes = (ModProStep, ModProHistory, MODPRO_OT_step, MODPRO_OT_hist)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_hist = PointerProperty(type=ModProHistory)


def unregister():
    del bpy.types.Object.modpro_hist
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
