# Mako Mesh — Align and spread the selected parts
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Align & spread the selected parts (the ALIGN / SPREAD rows of the panel).

ALIGN lines the parts up on X, Y and/or Z (their min sides, centres or max sides) on the active part.
SPREAD lays them in a row along one axis with a set gap between them. Both work from where the parts
were when the arranging started, so changing the gap or switching an axis off again is live and exact.
"""

from mathutils import Matrix, Vector

AXI = {'X': 0, 'Y': 1, 'Z': 2}
_session = {"names": None, "orig": {}, "applied": {}}


def _bounds(o):
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _parts(context):
    """The selected parts that can move (children follow their parents, so they are left out)."""
    sel = [o for o in context.selected_objects if o.type not in {'CAMERA', 'LIGHT'}]
    names = {o.name for o in sel}
    return [o for o in sel if not (o.parent and o.parent.name in names)]


def _capture(objs):
    _session["names"] = frozenset(o.name for o in objs)
    _session["orig"] = {o.name: o.matrix_world.translation.copy() for o in objs}
    _session["applied"] = {}


def _fresh(objs):
    """Start over from the current places when the selection changed or a part was moved by hand."""
    names = frozenset(o.name for o in objs)
    if names != _session["names"]:
        return True
    for o in objs:
        a = _session["applied"].get(o.name)
        if a is None or (o.matrix_world.translation - a).length > 1e-6:
            return True
    return False


def reset_session():
    _session.update(names=None, orig={}, applied={})


def apply(context, report=None):
    """Put the selected parts where the ALIGN / SPREAD settings say, from their starting places."""
    ui = context.window_manager.modpro_ui
    if context.mode != 'OBJECT':
        return "Align works in Object Mode"
    objs = _parts(context)
    if len(objs) < 2:
        return "Select two or more parts"
    if _fresh(objs):
        _capture(objs)
    orig = _session["orig"]
    # back to the start, then arrange
    for o in objs:
        o.matrix_world.translation = orig[o.name]
    context.view_layer.update()
    bounds = {o.name: _bounds(o) for o in objs}
    active = context.active_object if context.active_object in objs else None
    anchor = ui.align_anchor

    def pick(lo, hi, i):
        return lo[i] if anchor == 'MIN' else hi[i] if anchor == 'MAX' else (lo[i] + hi[i]) / 2

    moves = {o.name: Vector() for o in objs}
    for ax, on in (('X', ui.align_x), ('Y', ui.align_y), ('Z', ui.align_z)):
        if not on or ax == ui.spread_axis:
            continue
        i = AXI[ax]
        if active is not None:
            target = pick(*bounds[active.name], i)
        else:
            target = sum(pick(*bounds[o.name], i) for o in objs) / len(objs)
        for o in objs:
            moves[o.name][i] = target - pick(*bounds[o.name], i)
    if ui.spread_axis != 'NONE':
        i = AXI[ui.spread_axis]
        # keep their order along the axis (ties: the order they were selected in, the active one first)
        order = sorted(objs, key=lambda o: ((bounds[o.name][0][i] + bounds[o.name][1][i]) / 2,
                                            0 if o is active else 1, o.name))
        first = order[0]
        cur = bounds[first.name][1][i]
        for o in order[1:]:
            lo, hi = bounds[o.name]
            moves[o.name][i] = cur + ui.spread_gap - lo[i]
            cur = cur + ui.spread_gap + (hi[i] - lo[i])
    for o in objs:
        o.matrix_world = Matrix.Translation(moves[o.name]) @ o.matrix_world
    context.view_layer.update()
    _session["applied"] = {o.name: o.matrix_world.translation.copy() for o in objs}
    return None


def restore(context):
    """Put the parts back where they were when the arranging started."""
    objs = _parts(context)
    if not _session["orig"]:
        return False
    for o in objs:
        p = _session["orig"].get(o.name)
        if p is not None:
            o.matrix_world.translation = p
    reset_session()
    return True


_busy = [False]


def on_change(self, context):
    """Update callback of the ALIGN / SPREAD settings: arrange right away."""
    if _busy[0]:
        return
    _busy[0] = True
    try:
        msg = apply(context)
        if msg:
            try:
                from . import panel as P
                P.toast(msg)
            except Exception:
                pass
    finally:
        _busy[0] = False


def register():
    pass


def unregister():
    reset_session()
