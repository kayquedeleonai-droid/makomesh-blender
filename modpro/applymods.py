# Mako Mesh — Apply Modifiers that always works (bevel, cuts, mirror, smooth preview, finish)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Apply modifiers that always works: bevel, seam bevel, cuts, mirror, smooth preview, finish...

Before applying it makes the part safe to apply: Object Mode, curve -> mesh, its own copy of a shared mesh, shape
keys mixed in, history baked (so a rebuild can't bring the old mesh back), procedural/pipe turned off. Applying a
modifier applies everything above it too, in order (that is what you see). If Blender still refuses one, the visible
stack is applied in one go as a fallback. Leftovers (unused cutters, seam node groups) are cleaned and crease sets
come back."""

import bpy

from .hs_tools import CUTTER_TAG, cut_mods


def _ctx(obj):
    return bpy.context.temp_override(object=obj, active_object=obj, selected_objects=[obj],
                                     selected_editable_objects=[obj])


def prepare(context, obj, notes):
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    if obj.type == 'CURVE':
        with _ctx(obj):
            bpy.ops.object.convert(target='MESH')       # curve modifiers and the tube become mesh
        notes.append("curve converted to mesh")
        return False                                     # nothing left to apply
    if obj.type != 'MESH':
        return False
    if obj.data.users > 1:
        obj.data = obj.data.copy()
        notes.append("own copy of a shared mesh")
    if obj.data.shape_keys is not None:
        with _ctx(obj):
            bpy.ops.object.shape_key_remove(all=True, apply_mix=True)
        notes.append("shape keys mixed in")
    hist = getattr(obj, "modpro_hist", None)
    if hist is not None and (len(hist.steps) or hist.base_mesh is not None):
        from . import history
        history.bake(obj)
        notes.append("history baked")
    s = getattr(obj, "modpro", None)
    if s is not None and s.live:
        s.live = False
    pp = getattr(obj, "modpro_pipe", None)
    if pp is not None and pp.is_pipe:
        pp.is_pipe = False
    return True


def _cleanup(context, obj, cutters, groups):
    for g in groups:
        if g is not None and g.name in bpy.data.node_groups and g.users == 0:
            bpy.data.node_groups.remove(g)
    used = {c for o in bpy.data.objects for _m, c, _op in cut_mods(o)}
    for c in cutters:
        if c is not None and c.name in bpy.data.objects and c not in used and c.get(CUTTER_TAG) is not None:
            for ch in list(c.children):
                if ch.get("modpro_gap") is not None:
                    bpy.data.objects.remove(ch)
            bpy.data.objects.remove(c)
    if "modpro_seam" in obj and not obj.modifiers.get("Seam Bevel"):
        del obj["modpro_seam"]
    from . import crease
    crease.reapply(obj)


def apply_upto(context, obj, name=None, apply_hidden_target=True):
    """Apply the stack down to `name` (None = the whole stack). Hidden modifiers are kept, except the target.
    Returns (applied names, kept hidden names, notes)."""
    notes = []
    if not prepare(context, obj, notes):
        return [], [], notes
    from . import cutpass
    cutpass.loosen(obj)
    mods = list(obj.modifiers)
    if name is not None:
        idx = next((i for i, m in enumerate(mods) if m.name == name), None)
        if idx is None:
            return [], [], notes
        mods = mods[:idx + 1]
    cuts = {m.name: c for m, c, _o in cut_mods(obj)}
    cutters = [cuts[m.name] for m in mods if m.name in cuts]
    groups = [m.node_group for m in mods if m.type == 'NODES']
    applied, kept, failed = [], [], []
    for m in mods:
        mname = m.name
        mm = obj.modifiers.get(mname)
        if mm is None:
            continue
        if not mm.show_viewport:
            if apply_hidden_target and mname == name:
                mm.show_viewport = True
            else:
                kept.append(mname)
                continue
        if mm.type == 'NODES':
            from . import nature
            nature.prepare_apply(mm)
        try:
            with _ctx(obj):
                res = bpy.ops.object.modifier_apply(modifier=mname)
            if res == {'FINISHED'} and obj.modifiers.get(mname) is None:
                applied.append(mname)
            else:
                failed.append(mname)
        except RuntimeError:
            failed.append(mname)
    if failed:
        # fallback: bake what is visible in one go (hide what must stay, convert, then restore)
        hidden = [m for m in obj.modifiers if m.name not in failed and m.show_viewport]
        later = [m.name for m in hidden]
        for m in hidden:
            m.show_viewport = False
        with _ctx(obj):
            bpy.ops.object.convert(target='MESH')
        applied += failed
        notes.append(f"{len(failed)} applied by baking the result")
        for n in later:
            m = obj.modifiers.get(n)
            if m is not None:
                m.show_viewport = True
    _cleanup(context, obj, cutters, groups)
    if "Crease Softness" in applied:
        from . import crease
        crease.spent(obj)
    return applied, kept, notes


LIVE_ONLY = {'ARMATURE', 'CLOTH', 'SOFT_BODY', 'FLUID', 'PARTICLE_SYSTEM', 'PARTICLE_INSTANCE', 'COLLISION', 'DYNAMIC_PAINT', 'EXPLODE'}


def bake_history(context, obj):
    """Delete History: what is seen becomes the mesh (steps, cuts, stencils, modifiers) and nothing is left to edit.
    Hidden modifiers, rigs and simulations stay. (applied, kept)."""
    from . import cutsteps, history
    cutsteps.flush()
    if obj.type != 'MESH' or not any(m.show_viewport and m.type not in LIVE_ONLY for m in obj.modifiers):
        history.bake(obj)
        return [], [m.name for m in obj.modifiers]
    mode = context.mode
    from . import panellines
    lines = [o for o in bpy.data.objects if o.type == 'CURVE' and o.modpro_pline.target is obj]
    held = [m.name for m in obj.modifiers if m.type in LIVE_ONLY and m.show_viewport]
    for n in held:
        obj.modifiers[n].show_viewport = False
    try:
        ev = obj.evaluated_get(context.evaluated_depsgraph_get())
        if not len(ev.data.polygons) and len(obj.data.polygons):
            return None, []                             # a broken cut: never bake an empty part
        mine = cut_mods(obj)
        cutters, groups = [c for _m, c, _o in mine], [m.node_group for m in obj.modifiers if m.type == 'NODES']
        me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=context.evaluated_depsgraph_get())
        prepare(context, obj, [])                       # in one go: applying one after the other makes all the rest again each time
        old, obj.data = obj.data, me
        if old.users == 0:
            name = old.name
            bpy.data.meshes.remove(old)
            me.name = name
        applied = [m.name for m in obj.modifiers if m.show_viewport]
        for n in applied:
            obj.modifiers.remove(obj.modifiers[n])
        _cleanup(context, obj, cutters, groups)
        if "Crease Softness" in applied:
            from . import crease
            crease.spent(obj)
        kept = [m.name for m in obj.modifiers]
    finally:
        for n in held:
            if obj.modifiers.get(n) is not None:
                obj.modifiers[n].show_viewport = True
    for c in lines:                                     # their grooves are in the mesh now: the lines would cut them again
        panellines.let_go(c)
    if mode == 'EDIT_MESH':
        with _ctx(obj):
            bpy.ops.object.mode_set(mode='EDIT')
    return applied, kept


class MODPRO_OT_apply_all(bpy.types.Operator):
    """Apply every visible modifier of the selected parts (hidden ones are kept). Always works: history, shared meshes, curves, shape keys are handled"""
    bl_idname = "modpro.apply_all"
    bl_label = "Apply All"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(o.type in {'MESH', 'CURVE'} for o in context.selected_objects) or (
            context.active_object is not None and context.active_object.type in {'MESH', 'CURVE'})

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type in {'MESH', 'CURVE'} and o.get(CUTTER_TAG) is None]
        act = context.active_object
        if not objs and act is not None:
            objs = [act]
        n_app = n_kept = 0
        notes = set()
        for o in objs:
            a, k, nt = apply_upto(context, o)
            n_app += len(a)
            n_kept += len(k)
            notes.update(nt)
        msg = f"Applied {n_app} modifier(s) on {len(objs)} part(s)"
        if n_kept:
            msg += f", kept {n_kept} hidden"
        if notes:
            msg += " (" + ", ".join(sorted(notes)) + ")"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


classes = (MODPRO_OT_apply_all,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
