# Mako Mesh — History step kinds for Sharpen, Chamfer / Fillet and Boolean Cleanup
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Glue for the hard-surface step kinds (Sharpen, Chamfer / Fillet, Boolean Cleanup) without editing history.py.

- ``fields(dict)``: extra History step fields. At register time they are added to history.STEP_FIELDS (so the step
  key, copy and scaling see them) and set on the registered step PropertyGroup.
- ``kind(op, fn, title, icon, fields, needs, mods, claimed)``: a step kind for geomops (OPS / TITLES / ICONS / FIELDS /
  NEEDS) and the modifiers it owns, so turning the step off hides them and deleting it removes them (history's
  reconcile_mods).
- ``run(context, op, direct_ok=True, **params)``: add the step, or — on a mesh with shape keys, which the History
  rebuild would flatten — run the same function directly on the mesh (shape keys kept) and return None.
"""

import bmesh
import bpy

from . import geomops as G

_FIELDS = {}
_KINDS = {}          # op -> (mods(step) -> set, claimed(step) -> set)
_layers = []         # (op, fn(bm, step) -> made?)


def fields(d):
    _FIELDS.update(d)


def kind(op, fn, title, icon, flds=(), needs=None, mods=None, claimed=None, layers=None):
    G.OPS[op] = fn
    G.TITLES[op] = title
    G.ICONS[op] = icon
    G.FIELDS[op] = list(flds)
    G.NEEDS[op] = needs
    if mods is not None:
        _KINDS[op] = (mods, claimed or mods)
    if layers is not None:
        _layers.append((op, layers))


def _install_patches():
    from . import history as H
    if getattr(H, "_mako_hs10", False):
        return
    H._mako_hs10 = True
    orig_mods, orig_claimed = H._step_mods, H._claimed_mods

    def step_mods(st, _o=orig_mods):
        k = _KINDS.get(st.op)
        return set(k[0](st)) if k else _o(st)

    def claimed_mods(st, _o=orig_claimed):
        k = _KINDS.get(st.op)
        if k:
            return set(k[1](st)) if st.enabled else set()
        return _o(st)
    H._step_mods = step_mods
    H._claimed_mods = claimed_mods
    orig_layers = G.ensure_layers

    def ensure_all(bm, p, _o=orig_layers):
        a = _o(bm, p)
        b = False
        for op, fn in _layers:
            if getattr(p, "op", "") == op:
                b = fn(bm, p) or b
        return a or b
    G.ensure_layers = ensure_all


class _Params:
    """A stand-in for a History step when a tool runs directly (shape keys): the fields, the part as id_data."""

    def __init__(self, obj, op, params):
        from . import history as H
        self.op = op
        self.id_data = obj
        self.data = ""
        for k, prop in H.STEP_FIELDS.items():
            kw = getattr(prop, "keywords", {})
            if "default" in kw:
                setattr(self, k, kw["default"])
        for k, v in params.items():
            setattr(self, k, v)


def has_keys(obj):
    return obj is not None and obj.type == 'MESH' and obj.data.shape_keys is not None


def run(context, op, **params):
    """Returns (step or None, ok). On a mesh with shape keys the tool edits the mesh directly (no History step)."""
    from . import history as H
    obj = context.active_object
    if not has_keys(obj):
        st = H.add_step(context, op, **params)
        return st, st is not None
    p = _Params(obj, op, params)
    edit = obj.mode == 'EDIT'
    if edit:
        bm = bmesh.from_edit_mesh(obj.data)
    else:
        bm = bmesh.new()
        bm.from_mesh(obj.data)
    try:
        G.ensure_layers(bm, p)
        if G.NEEDS.get(op) is not None and not any(
                x.select for x in (bm.faces if G.NEEDS[op] == 'FACE' else bm.edges)):
            return None, False
        ok = bool(G.apply(op, bm, p))
        if ok:
            if edit:
                bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
            else:
                bm.to_mesh(obj.data)
                obj.data.update()
    finally:
        if not edit:
            bm.free()
    return None, ok


def remove_step(obj, index):
    """Drop a step and rebuild the part without it (its modifiers go with it)."""
    from . import history as H
    h = obj.modpro_hist
    if not 0 <= index < len(h.steps):
        return
    st = h.steps[index]
    names = H._step_mods(st)
    h.steps.remove(index)
    h.active = min(h.active, len(h.steps) - 1)
    H.replay(obj, check_manual=False)
    H.reconcile_mods(obj, dropped=names)
    drop_empty_history(obj)


def drop_empty_history(obj):
    """A cancelled first step: the History has nothing left, so its base / result copies go too (the part is as it
    was before the tool)."""
    from . import history as H
    h = obj.modpro_hist
    if len(h.steps):
        return
    if hasattr(H, "_drop_new_history"):          # History's own cleanup for a step that gave up
        H._drop_new_history(obj, True)
        return
    meshes = [m for m in (h.base_mesh, h.result_mesh) if m is not None]
    h.base_mesh = None
    h.result_mesh = None
    h.active = -1
    h.base_shift = (0, 0, 0)
    h.result_sig = ""
    for me in meshes:
        if me.users == 0:
            bpy.data.meshes.remove(me)
    try:
        H.clear_cache(obj)
    except Exception:
        pass


def register():
    from . import history as H
    _install_patches()
    for k, prop in _FIELDS.items():
        H.STEP_FIELDS[k] = prop
        setattr(H.ModProStep, k, prop)


def unregister():
    from . import history as H
    for k in _FIELDS:
        H.STEP_FIELDS.pop(k, None)
        try:
            delattr(H.ModProStep, k)
        except (AttributeError, RuntimeError):
            pass
