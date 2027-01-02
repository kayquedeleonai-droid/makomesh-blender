# Mako Mesh — What belongs to a cut follows its part: the material of its walls, and cutters of its own for a copy
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Two things Blender does not do for a part with live cuts.

- The walls of a cut take the material of the face the cut lies on, also when it is given or changed afterwards. A cutter with
  a material of its own (a tone, or one somebody put there) keeps it.
- A duplicated part (Shift+D) still points to the cutters of the first one, which stay where they are. The copy gets its own:
  cutters, panel lines and bolts."""
import bpy
import numpy as np
from mathutils import Vector

from . import hs_tools as HS

ME, MAT, SEEN = "mako_me", "mk_mat", "mk_mat_seen"


# ---------------------------------------------------------------- materials
def _mates(o):
    """[(object whose walls follow, where it lies in the part's space)]"""
    out = []
    for _m, c, _o in HS.cut_mods(o):
        if c.type != 'MESH' or c.get(HS.CUTTER_TAG) is None or c.get("modpro_tone", 'PART') != 'PART' or not len(c.data.vertices):
            continue
        to = o.matrix_world.inverted_safe() @ c.matrix_world
        n = len(c.data.vertices)
        at = to @ c.data.vertices[n // 2].co if c.get("modpro_pline_owner") else to @ (sum((Vector(k) for k in c.bound_box), Vector()) / 8)
        out.append((c, at))
        for name in (c.get("mako_bolts"), getattr(getattr(bpy.data.objects.get(c.get("modpro_pline_owner", "")), "modpro_pline", None), "rivets_obj", None)):
            b = bpy.data.objects.get(name) if isinstance(name, str) else name
            if b is not None and b.type == 'MESH':
                out.append((b, at))
    return out


def _state(o):
    mats = [s.material.name if s.material else "" for s in o.material_slots]
    me, tail = o.data, 0
    if len(mats) > 1 and me.attributes.get("material_index") is not None and o.mode != 'EDIT':
        a = np.zeros(len(me.polygons), np.int32)
        me.polygons.foreach_get("material_index", a)
        tail = int((a * (np.arange(len(a)) % 9973 + 1)).sum())
    return f"{mats}{tail}{sum(1 for _ in HS.cut_mods(o))}"


def stale(o):
    return o.mode != 'EDIT' and bool(len(o.material_slots)) and o.get(SEEN) != _state(o)


def follow_materials(o):
    """The walls of the part's cuts in the material of the face they are cut into."""
    if not len(o.material_slots) or o.mode == 'EDIT' or not len(o.data.polygons):
        return
    slots = [s.material for s in o.material_slots]
    tree = None
    if len(slots) > 1:
        from mathutils.bvhtree import BVHTree
        tree = BVHTree.FromPolygons([v.co for v in o.data.vertices], [tuple(p.vertices) for p in o.data.polygons])
    for c, at in _mates(o):
        mine = c.data.materials
        now = next((m for m in mine if m is not None), None)
        if now is not None and c.get(MAT) != now.name and (MAT in c or now not in slots):
            continue                                    # somebody gave it this one
        want = slots[0]
        if tree is not None:
            hit = tree.find_nearest(at)
            if hit[2] is not None:
                want = slots[min(o.data.polygons[hit[2]].material_index, len(slots) - 1)]
        if want is not now and len(mine) <= 1:
            if len(mine):
                mine[0] = want
            elif want is not None:
                mine.append(want)
        if want is not None:
            c[MAT] = want.name
        elif MAT in c:
            del c[MAT]
    o[SEEN] = _state(o)


# ---------------------------------------------------------------- a copy of a part
def origin(o):
    """The part this one is a fresh copy of (its cutters are still the other's), or None."""
    was = o.get(ME)
    if was is None or was == o.name:
        return None
    a = bpy.data.objects.get(was)
    if a is None or a is o or a.get(ME) != was:
        return None
    return a if any(c.parent is a for _m, c, _o in HS.cut_mods(o)) else None


def _again(x, old, new, same_mesh=False):
    """A copy of something that lies on the old part, at the same place of the new one."""
    y = x.copy()
    if x.data is not None and not same_mesh:
        y.data = x.data.copy()
    for col in (new.users_collection or [bpy.context.scene.collection])[:1]:
        col.objects.link(y)
    if x.parent is old:
        y.parent = new
        y.matrix_parent_inverse = x.matrix_parent_inverse.copy()
        y.matrix_basis = x.matrix_basis.copy()
    y.hide_viewport, y.hide_render = x.hide_viewport, x.hide_render
    try:
        y.hide_set(x.hide_get())
    except RuntimeError:
        pass
    if y.get(HS.CUTTER_TAG) is not None:
        y[HS.CUTTER_TAG] = new.name
    y.select_set(False)
    return y


def own(o, a):
    """Cutters, panel lines and bolts of its own for o, a copy of a."""
    from . import cutpass as CP
    for m in [m for m in o.modifiers if CP.is_pass(m)]:
        CP._drop_pass(o, m)
    made, lines = {}, {}
    for m, c, _op in list(HS.cut_mods(o)):
        if c.parent is not a:
            continue
        n = made.get(c)
        if n is None:
            n = made[c] = _again(c, a, o)
            for ch in c.children:
                k = _again(ch, c, n)
                k.parent, k.matrix_parent_inverse, k.matrix_basis = n, ch.matrix_parent_inverse.copy(), ch.matrix_basis.copy()
            bolts = bpy.data.objects.get(c.get("mako_bolts", ""))
            if bolts is not None:
                b = _again(bolts, a, o)
                n["mako_bolts"], b["mako_bolts_of"] = b.name, n.name
            line = bpy.data.objects.get(c.get("modpro_pline_owner", ""))
            if line is not None:
                lines.setdefault(line, []).append(n)
        if m.type == 'BOOLEAN':
            m.object = n
            continue
        g = m.node_group = m.node_group.copy()
        g["mk_cutter"] = n
        if g.get("mk_hand"):
            CP.set_mode(g, False)
        if CP.settled(g):
            CP.unsettle(g, n)
        else:
            g.nodes["Cutter"].inputs["Object"].default_value = n
    from . import panellines as PL
    for line, cutters in lines.items():
        s = line.modpro_pline
        new = _again(line, a, o)
        PL._pending.discard(new.name)
        q = new.modpro_pline
        q["target"] = o
        for attr in ("groove", "hatch_outer", "hatch_inner"):
            x = getattr(s, attr)
            if x is not None and x in made:
                q[attr] = made[x]
                made[x]["modpro_pline_owner"] = new.name
        for attr in ("rivets_obj", "hatch_piece"):
            x = getattr(s, attr)
            if x is not None:
                y = _again(x, a, o)
                y["modpro_pline_owner"] = new.name
                q[attr] = y
        PL._made[new.name] = PL.state_of(new)
    o.update_tag()
    CP.schedule(o)


def wants(o):
    """Cheap: is there something to do for this part?"""
    return o.get(ME) != o.name or stale(o)


def tend(o):
    """Called when a part with cuts changed."""
    if not HS.cut_mods(o):
        return
    a = origin(o)
    if a is not None:
        own(o, a)
    if o.get(ME) != o.name:
        o[ME] = o.name
    if stale(o):
        follow_materials(o)
