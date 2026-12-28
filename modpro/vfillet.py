# Mako Mesh — Variable Fillet: a bevel whose radius changes along a chain of edges
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Variable Fillet: a bevel whose radius changes along a chain of edges.

The chain's edges keep their position along the chain (0..1) in the edge attribute ``modpro_vfillet_t``.
A Bevel modifier ("MP Variable Fillet", limited by weight) reads its own weight attribute
``modpro_vfillet_w``, which is rewritten from the start / end radius and the profile whenever they change.
The user's own bevel weights are not touched.
"""
import math
import bpy
import bmesh
from bpy.props import FloatProperty, IntProperty, EnumProperty, BoolProperty, PointerProperty

T_ATTR = "modpro_vfillet_t"
W_ATTR = "modpro_vfillet_w"
MOD_NAME = "MP Variable Fillet"
# shading before the first fillet (1 = flat / sharp, 2 = smooth; 0 = made later): Clear gives it back
FS_ATTR = "modpro_vfillet_fsmooth"
ES_ATTR = "modpro_vfillet_esmooth"
HARD_ANGLE = 0.52        # ~30°: a corner this sharp or sharper is a hard edge

PROFILES = [
    ('LINEAR', "Linear", "Straight change from start to end"),
    ('SMOOTH', "Smooth", "Eases in and out"),
    ('MIDDLE', "Middle", "Start radius at both ends, end radius in the middle"),
    ('EASE_IN', "Ease In", "Stays near the start radius, then grows fast"),
]


def fillet_mod(obj):
    if obj is None or obj.type != 'MESH':
        return None
    return obj.modifiers.get(MOD_NAME)


def radius_at(s, t):
    a, b = s.radius_start, s.radius_end
    p = s.profile
    if p == 'SMOOTH':
        t = t * t * (3 - 2 * t)
    elif p == 'MIDDLE':
        t = math.sin(math.pi * t)
    elif p == 'EASE_IN':
        t = t * t
    return a + (b - a) * t


def refresh(obj):
    """Rewrite the weights and the modifier from the settings."""
    m = fillet_mod(obj)
    if m is None:
        return
    s = obj.modpro_vfillet
    rmax = max(abs(s.radius_start), abs(s.radius_end), 1e-6)
    if s.profile == 'MIDDLE':
        rmax = max(rmax, abs(s.radius_end))
    m.width = rmax
    m.segments = s.segments
    m.profile = s.shape
    m.limit_method = 'WEIGHT'
    m.edge_weight = W_ATTR
    m.harden_normals = s.harden
    m.mark_sharp = True
    flip = s.flip

    def w_of(t):
        if t < 0:
            return 0.0
        tt = 1.0 - t if flip else t
        return max(0.0, min(1.0, radius_at(s, tt) / rmax))

    if obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(obj.data)
        lt = bm.edges.layers.float.get(T_ATTR)
        lw = bm.edges.layers.float.get(W_ATTR)
        if lt is None:
            return
        if lw is None:
            lw = bm.edges.layers.float.new(W_ATTR)
            lt = bm.edges.layers.float.get(T_ATTR)
        for e in bm.edges:
            e[lw] = w_of(e[lt])
        bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    else:
        me = obj.data
        at = me.attributes.get(T_ATTR)
        if at is None:
            return
        aw = me.attributes.get(W_ATTR) or me.attributes.new(W_ATTR, 'FLOAT', 'EDGE')
        at = me.attributes.get(T_ATTR)
        ts = [0.0] * len(me.edges)
        at.data.foreach_get("value", ts)
        aw.data.foreach_set("value", [w_of(t) for t in ts])
        me.update()
    obj.update_tag()


def _upd(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object):
        refresh(obj)


class ModProVFillet(bpy.types.PropertyGroup):
    radius_start: FloatProperty(name="Start Radius", default=0.02, min=0.0, soft_max=1.0, subtype='DISTANCE',
                                precision=4, update=_upd)
    radius_end: FloatProperty(name="End Radius", default=0.15, min=0.0, soft_max=1.0, subtype='DISTANCE',
                              precision=4, update=_upd)
    profile: EnumProperty(name="Change", items=PROFILES, default='LINEAR', update=_upd)
    segments: IntProperty(name="Segments", default=6, min=1, max=32, update=_upd)
    shape: FloatProperty(name="Shape", default=0.5, min=0.0, max=1.0, update=_upd,
                         description="0.5 = round, lower = concave, 1 = square")
    flip: BoolProperty(name="Flip Direction", default=False, update=_upd)
    harden: BoolProperty(name="Harden Normals", default=True, update=_upd)


# ------------------------------------------------------------------ chains
def _chains(edges):
    """Split the selected edges into ordered chains: [(verts[], edges[], closed)]."""
    left = set(edges)
    out = []
    adj = {}
    for e in edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    while left:
        start_e = next(iter(left))
        # walk to one end
        v = start_e.verts[0]
        e = start_e
        seen = {e}
        while True:
            nxt = [x for x in adj[v] if x is not e and x in left]
            if len(adj[v]) != 2 or not nxt or nxt[0] in seen:
                break
            e = nxt[0]
            seen.add(e)
            v = e.other_vert(v)
        # walk from that end
        chain_v = [v]
        chain_e = []
        cur = v
        prev = None
        while True:
            nxt = [x for x in adj[cur] if x is not prev and x in left and x not in chain_e]
            if not nxt:
                break
            e = nxt[0]
            chain_e.append(e)
            cur = e.other_vert(cur)
            chain_v.append(cur)
            prev = e
            if cur is chain_v[0]:
                break
        closed = len(chain_v) > 2 and chain_v[-1] is chain_v[0]
        for e in chain_e:
            left.discard(e)
        if not chain_e:
            left.discard(start_e)
            chain_e = [start_e]
            chain_v = list(start_e.verts)
        out.append((chain_v, chain_e, closed))
    return out


def mark_chain(bm, edges, resolution=24):
    """Subdivide the chain so it has ~resolution edges, then store each edge's position along it."""
    # adding layers reallocates the elements: create them first, then (re)collect the edges
    new_t = bm.edges.layers.float.get(T_ATTR) is None
    if new_t:
        bm.edges.layers.float.new(T_ATTR)
    if bm.edges.layers.float.get(W_ATTR) is None:
        bm.edges.layers.float.new(W_ATTR)
    lt = bm.edges.layers.float.get(T_ATTR)
    if new_t:
        for e in bm.edges:
            e[lt] = -1.0
    edges = [e for e in bm.edges if e.select]
    chains = _chains(edges)
    total = sum(len(ce) for _cv, ce, _c in chains)
    if total and total < resolution:
        cuts_by_edge = {}
        for _cv, ce, _c in chains:
            length = sum(e.calc_length() for e in ce) or 1.0
            for e in ce:
                cuts_by_edge[e] = max(0, round(resolution * e.calc_length() / length) - 1)
        by_cuts = {}
        keep = []
        for e, c in cuts_by_edge.items():
            if c > 0:
                by_cuts.setdefault(c, []).append(e)
            else:
                keep.append(e)
        for c, es in by_cuts.items():
            res = bmesh.ops.subdivide_edges(bm, edges=es, cuts=c, use_grid_fill=False)
            keep += [g for g in res["geom_split"] if isinstance(g, bmesh.types.BMEdge)]
        for e in keep:
            e.select = True
            for v in e.verts:
                v.select = True
        edges = keep
        chains = _chains(edges)
    lt = bm.edges.layers.float.get(T_ATTR)
    act = bm.select_history.active
    act_v = act if isinstance(act, bmesh.types.BMVert) else None
    n = 0
    for cv, ce, closed in chains:
        # start = the clicked (active) vertex, else the lowest end (then -X, -Y): predictable, Flip swaps it
        if not closed and len(cv) > 1:
            if act_v is not None and act_v is cv[-1]:
                flip_it = True
            elif act_v is not None and act_v is cv[0]:
                flip_it = False
            else:
                key = lambda v: (round(v.co.z, 5), round(v.co.x, 5), round(v.co.y, 5))
                flip_it = key(cv[-1]) < key(cv[0])
            if flip_it:
                cv, ce = cv[::-1], ce[::-1]
        lens = [e.calc_length() for e in ce]
        L = sum(lens) or 1.0
        acc = 0.0
        for e, l in zip(ce, lens):
            e[lt] = (acc + l / 2) / L
            acc += l
            n += 1
    return n


def store_shading(bm):
    """Keep the faces' smooth flags and the edges' sharp marks as they were before the first fillet (a later fillet
    on the same part keeps the first record)."""
    if bm.faces.layers.int.get(FS_ATTR) is None:
        lf = bm.faces.layers.int.new(FS_ATTR)
        for f in bm.faces:
            f[lf] = 2 if f.smooth else 1
    if bm.edges.layers.int.get(ES_ATTR) is None:
        le = bm.edges.layers.int.new(ES_ATTR)
        for e in bm.edges:
            e[le] = 2 if e.smooth else 1


def _hard(e):
    return len(e.link_faces) == 2 and e.calc_face_angle(0.0) > HARD_ANGLE


def clear_chain(bm, edges):
    """Take the fillet off these edges and give the shading back. When no fillet is left on the part, faces and
    edges get exactly the shading they had before it; while other chains still have one (their faces must stay
    smooth), the cleared edges that are hard corners are marked sharp so they don't shade round."""
    lt = bm.edges.layers.float.get(T_ATTR)
    if lt is None:
        return 0
    n = 0
    for e in edges:
        if e[lt] >= 0.0:
            n += 1
        e[lt] = -1.0
    left = any(e[lt] >= 0.0 for e in bm.edges)
    lf = bm.faces.layers.int.get(FS_ATTR)
    le = bm.edges.layers.int.get(ES_ATTR)
    if not left and lf is not None and le is not None:
        for f in bm.faces:
            if f[lf]:
                f.smooth = f[lf] == 2
        for e in bm.edges:
            if e[le]:
                e.smooth = e[le] == 2
            elif _hard(e):           # made after the record (the chain's subdivision): sharp if it is a corner
                e.smooth = False
        bm.faces.layers.int.remove(lf)
        bm.edges.layers.int.remove(bm.edges.layers.int.get(ES_ATTR))
    else:
        for e in edges:
            if _hard(e):
                e.smooth = False
    return n


class MODPRO_OT_variable_fillet(bpy.types.Operator):
    """Round the selected edge chain with a radius that changes from one end to the other.
Select a chain of edges in Edit Mode (e.g. one edge of a box, or a loop). The radius, the way it changes and the direction stay editable"""
    bl_idname = "modpro.variable_fillet"
    bl_label = "Variable Fillet"
    bl_options = {'REGISTER', 'UNDO'}

    resolution: IntProperty(name="Smoothness", default=24, min=2, max=200,
                            description="The chain is split into about this many edges so the radius changes smoothly")
    clear: BoolProperty(name="Clear", default=False, options={'SKIP_SAVE'},
                        description="Remove the variable fillet from the selected edges")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        sel = [e for e in bm.edges if e.select]
        if self.clear:
            n = clear_chain(bm, sel)
            bmesh.update_edit_mesh(obj.data)
            refresh(obj)
            if n:
                self.report({'INFO'}, f"Variable fillet cleared from {n} edges")
            return {'FINISHED'}
        if not sel:
            self.report({'WARNING'}, "Select a chain of edges first")
            return {'CANCELLED'}
        chain_ids = {e.index for e in sel}
        # smooth fillet, flat faces: hard edges (not the chain) are marked sharp, faces smooth
        sharp = [e.index for e in bm.edges if e.index not in chain_ids and len(e.link_faces) == 2
                 and e.calc_face_angle(0.0) > HARD_ANGLE]
        n = mark_chain(bm, sel, self.resolution)
        store_shading(bm)
        bm.edges.ensure_lookup_table()
        for i in sharp:
            if i < len(bm.edges):
                bm.edges[i].smooth = False
        for f in bm.faces:
            f.smooth = True
        bmesh.update_edit_mesh(obj.data)
        m = fillet_mod(obj)
        if m is None:
            m = obj.modifiers.new(MOD_NAME, 'BEVEL')
            from .corners import setup_bevel
            setup_bevel(m)
            m.use_clamp_overlap = False   # the chain is split in short edges: clamping would shrink the radius
            # keep it before Sub-D / weighted normal
            idx = next((i for i, x in enumerate(obj.modifiers) if x.type in {'SUBSURF', 'WEIGHTED_NORMAL'}), None)
            if idx is not None:
                with context.temp_override(object=obj):
                    bpy.ops.object.modifier_move_to_index(modifier=m.name, index=idx)
            s = obj.modpro_vfillet
            size = max(obj.dimensions) / max(max(obj.scale), 1e-6) if max(obj.dimensions) else 1.0
            s["radius_start"] = round(size * 0.01, 4)
            s["radius_end"] = round(size * 0.08, 4)
            s["shape"] = m.profile
        refresh(obj)
        self.report({'INFO'}, f"Variable fillet on {n} edges · adjust in the Settings card")
        return {'FINISHED'}


def draw_settings(layout, obj):
    if fillet_mod(obj) is None:
        return False
    s = obj.modpro_vfillet
    box = layout.box()
    box.label(text="Variable Fillet", icon='MOD_BEVEL')
    col = box.column(align=True)
    col.prop(s, "radius_start")
    col.prop(s, "radius_end")
    col.prop(s, "profile")
    col.prop(s, "segments")
    col.prop(s, "shape")
    row = box.row(align=True)
    row.prop(s, "flip", toggle=True)
    row.prop(s, "harden", toggle=True)
    return True


classes = (ModProVFillet, MODPRO_OT_variable_fillet)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_vfillet = PointerProperty(type=ModProVFillet)


def unregister():
    del bpy.types.Object.modpro_vfillet
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
