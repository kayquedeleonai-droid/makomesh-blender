# Mako Mesh — Cut passes: many cuts on a part, made in one go; and moving the part does not make them again
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Every cut works on its own the moment it is made. Once nothing moves for a moment the part's cuts are settled (tune):

- a cut reads a stand-in of its cutter (an object outside the scene that shares its mesh) and a fixed matrix, so moving or
  turning the whole part does not make the cut again. When the cutter is moved on its part, follow() updates the matrix.
- stencils that do not touch each other only hand their cutter over (an instance that travels with the geometry), and one
  modifier, "MP Cuts", cuts them all. A stencil that is hidden hands nothing over; one that touches an earlier one waits for it.

Nothing else has to know: a cut that was just remade works on its own again, anywhere between the others."""
import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import hs_tools as HS
from . import stencil as ST

PASS = "MP Cuts"
SLOT, ADDS = "mk_slot", 1000
LEAST = 3                                               # fewer cuts than this are not worth a pass
WAIT = 0.35
_due = {}


# ---------------------------------------------------------------- a stand-in instead of the cutter
def _still(ob):
    return ob.animation_data is None and not ob.constraints


def _can_settle(target, cutter):
    return cutter.type == 'MESH' and not cutter.modifiers and cutter.data.shape_keys is None and cutter.mode == 'OBJECT' and \
        _still(cutter) and cutter.parent is target and cutter.parent_type == 'OBJECT'


def _between(target, cutter):
    return target.matrix_world.inverted_safe() @ cutter.matrix_world


def _flat(m):
    return [m[r][c] for c in range(4) for r in range(4)]


def settled(g):
    o = g.nodes["Cutter"].inputs["Object"].default_value
    return o is not None and bool(o.get("mk_twin"))


def _write(g, m):
    """The fixed matrix; True when it changed."""
    node = g.nodes["Place"]
    vals = _flat(m)
    far = max([1.0, *(abs(v) for v in vals)]) * 4e-6       # turning the part leaves rounding noise: that is not a move
    if all(abs(s.default_value - v) < far for s, v in zip(node.inputs, vals)):
        return False
    for s, v in zip(node.inputs, vals):
        s.default_value = v
    g.nodes["Placed"].inputs["Selection"].default_value = m.to_3x3().determinant() < 0
    return True


def settle(target, m, cutter):
    """The cut reads the stand-in from now on."""
    g = m.node_group
    info, flip = g.nodes["Cutter"], g.nodes["Placed"]
    twin = bpy.data.objects.new(f".mk {cutter.name}"[:60], cutter.data)
    twin["mk_twin"] = True
    g["mk_cutter"], g["mk_part"] = cutter, target
    place = g.nodes.get("Place")
    L = g.links.new
    if place is None:
        place = g.nodes.new('FunctionNodeCombineMatrix')
        place.name = "Place"
        move = g.nodes.new('GeometryNodeTransform')
        move.name = "Move"
        if hasattr(move, "mode"):
            move.mode = 'MATRIX'
        else:
            move.inputs["Mode"].default_value = 'Matrix'
        L(place.outputs[0], move.inputs["Transform"])
    move = g.nodes["Move"]
    for ln in list(flip.inputs["Selection"].links):
        g.links.remove(ln)
    _write(g, _between(target, cutter))
    flip.inputs["Selection"].default_value = _between(target, cutter).to_3x3().determinant() < 0
    for ln in list(info.outputs["Transform"].links):     # reading it would tie the cut to where the part is
        g["mk_det"] = ln.to_node.name
        g.links.remove(ln)
    info.transform_space = 'ORIGINAL'
    info.inputs["Object"].default_value = twin
    L(info.outputs["Geometry"], move.inputs["Geometry"])
    L(move.outputs[0], flip.inputs["Mesh"])


def unsettle(g, cutter):
    """Back to the cutter itself."""
    info, flip = g.nodes["Cutter"], g.nodes["Placed"]
    twin = info.inputs["Object"].default_value
    info.transform_space = 'RELATIVE'
    info.inputs["Object"].default_value = cutter
    g.links.new(info.outputs["Geometry"], flip.inputs["Mesh"])
    if g.get("mk_det"):
        g.links.new(info.outputs["Transform"], g.nodes[g["mk_det"]].inputs[0])
    g.links.new(g.nodes["Mirrored"].outputs[0], flip.inputs["Selection"])
    if twin is not None and twin.get("mk_twin") and twin.users == 0:
        bpy.data.objects.remove(twin)


def follow(cutter):
    """A cutter was moved on its part, or has another mesh."""
    target = cutter.parent
    if target is None:
        return
    for m in target.modifiers:
        g = m.node_group if m.type == 'NODES' else None
        if g is None or not g.get("modpro_seam") or g.get("mk_cutter") is not cutter or not settled(g) or g.get("mk_part") is not target:
            continue
        twin = g.nodes["Cutter"].inputs["Object"].default_value
        if twin.data is not cutter.data:
            twin.data = cutter.data
        _write(g, _between(target, cutter))


# ---------------------------------------------------------------- handing over
def mode(g):
    return 'HAND' if g.get("mk_hand") else 'SELF'


def _out(g):
    return next(x for x in g.nodes if x.bl_idname == 'NodeGroupOutput').inputs[0]


def set_mode(g, hand):
    """hand: the cutter travels on as an instance, its faces marked with their slot in the pass."""
    if bool(g.get("mk_hand")) == hand:
        return
    n, L = g.nodes, g.links.new
    if not hand:
        L(n["Cut Out"].outputs[0], _out(g))
        g["mk_hand"] = False
        return
    join = n.get("Hand")
    if join is None:
        cuts, _adds = g["mk_ops"]
        up = n["Boolean"].operation == 'UNION'
        at = n.new('GeometryNodeInputNamedAttribute')
        at.data_type = 'INT'
        at.inputs["Name"].default_value = ST.PART
        part = next(x for x in at.outputs if x.enabled)
        late = n.new('FunctionNodeCompare')             # what is added afterwards, and every part of a raised one
        late.data_type, late.operation = 'INT', 'GREATER_EQUAL'
        a, b = ST._ab(late)
        L(part, a)
        b.default_value = 0 if up else cuts
        slot = n.new('ShaderNodeMath')
        slot.operation = 'MULTIPLY_ADD'
        L(late.outputs[0], slot.inputs[0])
        slot.inputs[1].default_value = ADDS if up else ADDS - cuts
        L(part, slot.inputs[2])
        st = n.new('GeometryNodeStoreNamedAttribute')
        st.data_type, st.domain = 'INT', 'FACE'
        st.inputs["Name"].default_value = SLOT
        L(n["Placed"].outputs[0], st.inputs["Geometry"])
        L(slot.outputs[0], next(x for x in st.inputs if x.name == "Value" and x.enabled))
        one = n.new('GeometryNodeGeometryToInstance')
        join = n.new('GeometryNodeJoinGeometry')
        join.name = "Hand"
        L(st.outputs[0], one.inputs[0])
        L(one.outputs[0], join.inputs[0])
        L(next(x for x in n if x.bl_idname == 'NodeGroupInput').outputs[0], join.inputs[0])
    L(join.outputs[0], _out(g))
    g["mk_hand"] = True


def needs(g):
    """(slots that cut, slots that add) a stencil takes in a pass."""
    cuts, adds = g["mk_ops"]
    return (0, cuts + adds) if g.nodes["Boolean"].operation == 'UNION' else (cuts, adds)


def pass_group(cuts, adds, open_):
    """The modifier that makes the cuts that were handed over."""
    g = ST.node_group(None, 'DIFFERENCE', cuts, adds, 'MANIFOLD', open_, SLOT, ADDS)
    g.name = PASS
    for k in ("modpro_seam", "modpro_stencil"):
        if k in g:
            del g[k]
    n, L = g.nodes, g.links.new
    n.remove(n["Cutter"])                               # no object here, so nothing ties it to where the part is
    gi = next(x for x in n if x.bl_idname == 'NodeGroupInput')
    to = [ln.to_socket for ln in gi.outputs[0].links]
    for ln in list(gi.outputs[0].links):
        g.links.remove(ln)
    sep = n.new('GeometryNodeSeparateComponents')
    real = n.new('GeometryNodeRealizeInstances')
    L(gi.outputs[0], sep.inputs[0])
    L(sep.outputs["Instances"], real.inputs[0])
    for s in to:
        L(sep.outputs["Mesh"], s)
    L(real.outputs[0], n["Placed"].inputs["Mesh"])
    many = n.new('GeometryNodeAttributeDomainSize')
    many.component = 'INSTANCES'
    L(sep.outputs["Instances"], many.inputs[0])
    none = n.new('FunctionNodeCompare')
    none.data_type, none.operation = 'INT', 'EQUAL'
    a, b = ST._ab(none)
    L(many.outputs["Instance Count"], a)
    b.default_value = 0
    sw = n.new('GeometryNodeSwitch')
    sw.input_type = 'GEOMETRY'
    live = {x.name: x for x in sw.inputs if x.enabled}
    L(none.outputs[0], live["Switch"])
    L(n["Cut Out"].outputs[0], live["False"])
    L(sep.outputs["Mesh"], live["True"])
    L(next(x for x in sw.outputs if x.enabled), _out(g))
    g["mk_pass"] = (cuts, adds, round(float(open_), 6))
    return g


def is_pass(m):
    return m.type == 'NODES' and m.node_group is not None and m.node_group.get("mk_pass") is not None


def keep_mode(target, m, old, new):
    """A stencil that is remade (a slider is dragged) goes on handing over when its pass has room for it."""
    if old is None or not old.get("mk_hand") or "Cut Out" not in new.nodes:
        return
    mods = list(target.modifiers)
    i = next((k for k, x in enumerate(mods) if x == m), len(mods))
    p = next((x for x in mods[i + 1:] if is_pass(x)), None)
    if p is not None and p.show_viewport:
        cuts, adds, _o = p.node_group["mk_pass"]
        a, b = needs(new)
        if a <= cuts and b <= adds:
            set_mode(new, True)


# ---------------------------------------------------------------- the plan
def _box(target, cutter):
    m = _between(target, cutter)
    pts = [m @ Vector(c) for c in cutter.bound_box]
    return [min(p[k] for p in pts) for k in range(3)], [max(p[k] for p in pts) for k in range(3)]


def _touch(a, b, d):
    return all(a[0][k] - d <= b[1][k] and b[0][k] - d <= a[1][k] for k in range(3))


def plan(target):
    """[(stencil modifiers)], one entry a pass, in the order of the stack."""
    mods = list(target.modifiers)
    cuts = {m.name: (c, op) for m, c, op in HS.cut_mods(target)}
    first = next((i for i, m in enumerate(mods) if m.name in cuts), None)
    if first is None or len(cuts) < LEAST:
        return []
    if any(m.show_viewport and m.type == 'NODES' and m.name != HS.SHADE_CAP for m in mods[:first]):
        return []                                       # it may bring instances of its own
    d = max(target.dimensions, default=1.0) / max(min((abs(x) for x in target.matrix_world.to_scale()), default=1.0), 1e-9) * 1e-4
    out, now = [], []
    for m in mods[first:]:
        if m.name not in cuts:
            if HS.is_round(m) or is_pass(m):
                continue
            break
        if not m.show_viewport:
            continue
        cutter = cuts[m.name][0]
        box = _box(target, cutter)
        if any(_touch(box, b, d) for _m, b in now):
            out.append([x for x, _b in now])
            now = []
        g = m.node_group if m.type == 'NODES' else None
        if g is not None and ST.is_stencil(m) and "Cut Out" in g.nodes and not g.get("modpro_round") and m.show_render == m.show_viewport:
            now.append((m, box))
        else:                                           # a plain cut or a rounded one: what was handed over does not travel past it
            out.append([x for x, _b in now])
            now = []
    out.append([x for x, _b in now])
    return [p for p in out if len(p) > 1]


def tune(target):
    """Settle the cuts of a part. True when something changed."""
    changed = False
    cuts = HS.cut_mods(target)
    if any(c.parent is not target or m.type == 'NODES' and m.node_group.get("mk_part") not in {None, target} for m, c, _o in cuts):
        return False                                    # a copy of a part shares its cuts: the first one looks after them
    if cuts:
        for m, c, _o in cuts:
            g = m.node_group if m.type == 'NODES' else None
            if g is None or "Placed" not in g.nodes or g.get("mk_part") not in {None, target}:
                continue
            ok = _can_settle(target, c) and _still(target)
            if settled(g) != ok:
                settle(target, m, c) if ok else unsettle(g, c)
                changed = True
    passes = plan(target)
    hand = {m.name for p in passes for m in p}
    have = [m for m in target.modifiers if is_pass(m)]
    closed = HS._is_closed(target) if passes else True
    want = []
    for p in passes:
        room = [needs(m.node_group) for m in p]
        low = 0.0 if closed else max(HS.seam_info(m)[0].data.get("mk_low", 0.1) for m in p) * 1.5
        want.append((max(a for a, _b in room), max(b for _a, b in room), round(float(low), 6)))
    for m, _c, _o in cuts:
        g = m.node_group if m.type == 'NODES' else None
        if g is not None and "Cut Out" in g.nodes and bool(g.get("mk_hand")) != (m.name in hand):
            set_mode(g, m.name in hand)
            changed = True
    for m in have[len(want):]:
        _drop_pass(target, m)
        changed = True
    for k, (p, w) in enumerate(zip(passes, want)):
        m = have[k] if k < len(have) else None
        if m is None:
            m = target.modifiers.new(PASS, 'NODES')
            m.show_expanded = False
            changed = True
        if m.node_group is None or tuple(m.node_group["mk_pass"]) != w:
            old, m.node_group = m.node_group, pass_group(*w)
            if old is not None and old.users == 0:
                bpy.data.node_groups.remove(old)
            changed = True
        at, last = target.modifiers.find(m.name), target.modifiers.find(p[-1].name)
        to = last + 1 if at > last else last
        if at != to:
            target.modifiers.move(at, to)
            changed = True
    for o in [o for o in bpy.data.objects if o.get("mk_twin") and o.users == 0]:
        bpy.data.objects.remove(o)
    return changed


def _drop_pass(target, m):
    g = m.node_group
    target.modifiers.remove(m)
    if g is not None and g.users == 0:
        bpy.data.node_groups.remove(g)


def loosen(target):
    """Every cut works on its own again: before one of them is applied or taken apart."""
    for m in [m for m in target.modifiers if is_pass(m)]:
        _drop_pass(target, m)
    for m, _c, _o in HS.cut_mods(target):
        if m.type == 'NODES' and m.node_group.get("mk_hand"):
            set_mode(m.node_group, False)


def alone(m):
    """This one cut works on its own, where its cutter is now: it is about to be used somewhere else."""
    g = m.node_group
    if g is None:
        return
    if g.get("mk_hand"):
        set_mode(g, False)
    c = (HS.seam_info(m) or (None,))[0]
    if c is not None and "Cutter" in g.nodes and settled(g):
        follow(c)


# ---------------------------------------------------------------- when nothing moves
def schedule(target):
    import time
    _due[target.name] = time.time() + WAIT
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=WAIT)


def _busy():
    from . import detailstamp
    try:
        return bool(detailstamp.running())
    except Exception:
        return False


def _tick():
    import time
    now = time.time()
    if _busy():
        return WAIT
    for name in [n for n, t in _due.items() if t <= now]:
        del _due[name]
        o = bpy.data.objects.get(name)
        if o is None or o.type != 'MESH' or o.mode != 'OBJECT' or o.library is not None:
            continue
        try:
            tune(o)
        except Exception as e:                          # never worse than before: every cut on its own
            print("Mako cuts:", e)
            try:
                loosen(o)
            except Exception:
                pass
    return 0.1 if _due else None


@bpy.app.handlers.persistent
def _watch(scene, depsgraph):
    for u in depsgraph.updates:
        if not isinstance(u.id, bpy.types.Object) or not (u.is_updated_geometry or u.is_updated_transform):
            continue
        o = u.id.original
        if o.get(HS.CUTTER_TAG) is not None and o.parent is not None:
            follow(o)
            if u.is_updated_geometry or o.mode == 'OBJECT' and o.select_get():
                schedule(o.parent)
        elif u.is_updated_geometry and o.type == 'MESH' and any(m.type == 'NODES' and m.node_group is not None and
                                                                m.node_group.get("modpro_seam") for m in o.modifiers):
            schedule(o)


def register():
    if _watch not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_watch)


def unregister():
    if _watch in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_watch)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _due.clear()
