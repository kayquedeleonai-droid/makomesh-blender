# Mako Mesh — Bake Final: everything that is live becomes one clean, closed mesh, beside the originals
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Bake Final: the selected parts, with their cuts, stencils, modifiers and History, as one new mesh.

Parts that go into each other are joined into one surface, and the edge where they meet can be rounded (Contact). The
originals are not touched: they are only hidden. What comes out is the finished shape for a retopology, a sculpt or a
render, so its topology is whatever the cuts left."""
import time

import bmesh
import bpy
import numpy as np
from bpy.props import BoolProperty, FloatProperty, IntProperty
from mathutils import Matrix

from . import blendunion as BU
from . import hs_tools as HS

SHELL, SLOT = "mako_shell", "mako_shell_mat"


def shells(bm):
    """The loose pieces, as lists of faces."""
    left, out = set(bm.faces), []
    for f0 in bm.faces:
        if f0 not in left:
            continue
        left.discard(f0)
        stack, mine = [f0], []
        while stack:
            f = stack.pop()
            mine.append(f)
            for e in f.edges:
                for g in e.link_faces:
                    if g in left:
                        left.discard(g)
                        stack.append(g)
        out.append(mine)
    return out


def _volume(faces):
    return sum(f.verts[0].co.dot((f.verts[i].co).cross(f.verts[i + 1].co)) for f in faces for i in range(1, len(f.verts) - 1)) / 6


def _box(faces):
    co = np.array([v.co[:] for f in faces for v in f.verts])
    return co.min(0), co.max(0)


def _group(n):
    """n operands, by the face attribute SHELL, joined with the fast solver. The edges where they meet are marked."""
    g = bpy.data.node_groups.new("MP Union Fast", 'GeometryNodeTree')
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = g.nodes, g.links.new
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    boo = N.new('GeometryNodeMeshBoolean')
    boo.operation, boo.solver = 'UNION', 'MANIFOLD'
    from .stencil import _ab
    at = N.new('GeometryNodeInputNamedAttribute')
    at.data_type = 'INT'
    at.inputs["Name"].default_value = SHELL
    for k in range(n):
        eq = N.new('FunctionNodeCompare')
        eq.data_type, eq.operation = 'INT', 'EQUAL'
        a, b = _ab(eq)
        L(next(x for x in at.outputs if x.enabled), a)
        b.default_value = k
        sep = N.new('GeometryNodeSeparateGeometry')
        sep.domain = 'FACE'
        L(gi.outputs[0], sep.inputs["Geometry"])
        L(eq.outputs[0], sep.inputs["Selection"])
        L(sep.outputs["Selection"], boo.inputs[1])
    st = N.new('GeometryNodeStoreNamedAttribute')
    st.data_type, st.domain = 'FLOAT', 'EDGE'
    st.inputs["Name"].default_value = BU.SEAM
    L(boo.outputs["Mesh"], st.inputs["Geometry"])
    L(boo.outputs["Intersecting Edges"], next(x for x in st.inputs if x.name == "Value" and x.enabled))
    L(st.outputs[0], go.inputs[0])
    return g


def union(bm):
    """The closed pieces of bm as one surface: a new bmesh with the SEAM edge layer, or None when the fast solver can't
    (open pieces, or a result that lost something)."""
    if 'MANIFOLD' not in bpy.types.GeometryNodeMeshBoolean.bl_rna.properties["solver"].enum_items:
        return None
    if any(len(e.link_faces) != 2 for e in bm.edges):
        return None
    lay = bm.faces.layers.int.get(SHELL) or bm.faces.layers.int.new(SHELL)        # first: a new layer drops the faces in hand
    mat = bm.faces.layers.int.get(SLOT) or bm.faces.layers.int.new(SLOT)         # the solver sorts the slots its own way
    lay = bm.faces.layers.int[SHELL]
    for f in bm.faces:
        f[mat] = f.material_index
    parts = shells(bm)
    vol, box = [_volume(p) for p in parts], [_box(p) for p in parts]
    solid = [i for i, v in enumerate(vol) if v > 0]
    if not solid:
        return None
    slot = {}
    for i in sorted(solid, key=lambda i: -vol[i]):       # pieces that can't touch share an operand
        used = {slot[j] for j in slot if (box[i][0] <= box[j][1] + 1e-6).all() and (box[j][0] <= box[i][1] + 1e-6).all()}
        slot[i] = next(k for k in range(len(slot) + 1) if k not in used)
    for i, v in enumerate(vol):                          # a hollow belongs to the smallest piece around it
        if v <= 0:
            around = [j for j in solid if (box[j][0] <= box[i][0] + 1e-6).all() and (box[i][1] <= box[j][1] + 1e-6).all()]
            if not around:
                return None
            slot[i] = slot[min(around, key=lambda j: vol[j])]
    for i, p in enumerate(parts):
        for f in p:
            f[lay] = slot[i]
    me = bpy.data.meshes.new(BU.TMP)
    bm.to_mesh(me)
    bm.faces.layers.int.remove(bm.faces.layers.int[SHELL])
    bm.faces.layers.int.remove(bm.faces.layers.int[SLOT])
    ob = bpy.data.objects.new(BU.TMP, me)
    bpy.context.scene.collection.objects.link(ob)
    g, res = _group(max(slot.values()) + 1), None
    try:
        ob.modifiers.new("Union", 'NODES').node_group = g
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        res = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        out = bmesh.new()
        out.from_mesh(res)
        lay = out.faces.layers.int.get(SHELL)
        if lay is not None:
            out.faces.layers.int.remove(lay)
        mat = out.faces.layers.int.get(SLOT)
        if mat is not None:
            for f in out.faces:
                f.material_index = f[mat]
            out.faces.layers.int.remove(mat)
        lo, hi = max(vol), sum(v for v in vol if v > 0)
        got = out.calc_volume(signed=True) if len(out.faces) else 0.0
        if any(len(e.link_faces) != 2 for e in out.edges) or not lo * 0.99 + sum(v for v in vol if v < 0) <= got <= hi * 1.01:
            out.free()
            return None
        return out
    finally:
        bpy.data.objects.remove(ob)
        bpy.data.meshes.remove(me)
        bpy.data.node_groups.remove(g)
        if res is not None:
            bpy.data.meshes.remove(res)


# ---------------------------------------------------------------- everything into one mesh
def sources(context):
    """The selected parts and the visible pieces that belong to them (rivets, parts of their own), without cutters."""
    out, seen = [], set()

    def add(o):
        if o.name in seen:
            return
        seen.add(o.name)
        if o.type == 'MESH' and o.data is not None and not o.get(HS.CUTTER_TAG) and o.get("modpro_preview") is None and \
                o.display_type not in {'WIRE', 'BOUNDS'} and o.visible_get():
            out.append(o)
        for c in o.children:
            add(c)
    act = context.active_object
    for o in sorted(context.selected_objects, key=lambda o: o is not act):
        add(o)
    return out


def _gather(objs, mats):
    """The parts as they are seen, in world space: (bmesh of the closed ones, bmesh of the open ones, names of the open ones)."""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    good, rest, names = bmesh.new(), bmesh.new(), []
    for o in objs:
        me = bpy.data.meshes.new_from_object(o.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
        try:
            slots = [s.material for s in o.material_slots] or [None]
            to = []
            for m in slots:
                if m not in mats:
                    mats.append(m)
                to.append(mats.index(m))
            for p in me.polygons:
                p.material_index = to[min(p.material_index, len(to) - 1)]
            me.transform(o.matrix_world)
            if o.matrix_world.determinant() < 0:
                me.flip_normals()
            use = np.zeros(len(me.edges), np.int32)
            e = np.empty(len(me.loops), np.int32)
            me.loops.foreach_get("edge_index", e)
            np.add.at(use, e, 1)
            if (use == 2).all() and len(use):
                good.from_mesh(me)
            elif len(me.polygons):
                rest.from_mesh(me)
                names.append(o.name)
        finally:
            bpy.data.meshes.remove(me)
    return good, rest, names


class _Contact:
    """What blend_union reads from a step."""

    def __init__(self, ob, r, smooth, res):
        self.id_data, self.bu_radius, self.bu_smooth, self.bu_res = ob, r, smooth, res
        self.bu_quads, self.bu_hole = True, False


def bake(context, objs, contact=0.0, smooth=0.5, res=10, name=None):
    """(new object, report dict). The originals stay as they are."""
    t0, mats = time.perf_counter(), []
    good, rest, names = _gather(objs, mats)
    me = bpy.data.meshes.new(name or "Final")
    ob = bpy.data.objects.new(name or "Final", me)
    info = {"parts": len(objs), "open": names, "left_sharp": 0, "round": False}
    try:
        for cause in (good, rest):
            for key in [k for k in cause.verts.layers.deform.keys()]:
                cause.verts.layers.deform.remove(cause.verts.layers.deform[key])
        n = len(shells(good)) if len(good.faces) else 0
        if n > 1:
            done = False
            if contact > 0:
                done = BU.blend_union(good, _Contact(ob, contact, smooth, res))
                info["round"] = done and bool(BU.LAST.get("sections"))
                info["left_sharp"] = BU.LAST.get("skipped", 0)
            if not done:
                u = BU.union_bm(good)
                if u is not None and len(u.faces):
                    lay = u.edges.layers.float.get(BU.SEAM)
                    for e in u.edges:
                        if lay is not None and e[lay] > 0.5 and len(e.link_faces) == 2 and e.calc_face_angle(0.0) > 0.2:
                            e.smooth = False
                    good.free()
                    good = u
                    if lay is not None:
                        u.edges.layers.float.remove(lay)
        info["loose"] = len(shells(good)) if len(good.faces) else 0
        info["holes"] = sum(len(e.link_faces) != 2 for e in good.edges)
        if len(rest.faces):
            tmp = bpy.data.meshes.new(BU.TMP)
            rest.to_mesh(tmp)
            good.from_mesh(tmp)
            bpy.data.meshes.remove(tmp)
        good.to_mesh(me)
        for m in mats:
            me.materials.append(m)
        for key in (HS.SEAM_ATTR, "mk_part", "mk_deep", "mk_slot", "custom_normal"):
            a = me.attributes.get(key)
            if a is not None:
                me.attributes.remove(a)
    finally:
        good.free()
        rest.free()
    src = objs[0]
    for col in (src.users_collection or [context.scene.collection])[:1]:
        col.objects.link(ob)
    mid = src.matrix_world.translation.copy()            # the origin of the main part, no scale and no rotation
    me.transform(Matrix.Translation(-mid))
    ob.location = mid
    # flat faces read flat, as they do on the live part
    w = ob.modifiers.new("N", 'WEIGHTED_NORMAL')
    w.keep_sharp = True
    dg = context.evaluated_depsgraph_get()
    dg.update()
    new = bpy.data.meshes.new_from_object(ob.evaluated_get(dg), preserve_all_data_layers=True, depsgraph=dg)
    ob.modifiers.clear()
    ob.data = new
    bpy.data.meshes.remove(me)
    new.name = ob.name
    info.update(faces=len(new.polygons), seconds=time.perf_counter() - t0)
    return ob, info


class MODPRO_OT_bake_final(bpy.types.Operator):
    """One clean mesh out of everything: the selected parts with their cuts, stencils and modifiers, joined where they go
    into each other. The originals are kept, hidden. Contact rounds the edge where the parts meet"""
    bl_idname = "modpro.bake_final"
    bl_label = "Bake Final"
    bl_options = {'REGISTER', 'UNDO'}

    contact: FloatProperty(name="Contact", default=0.0, min=0.0, subtype='DISTANCE', precision=4, step=1,
                           description="Radius of the round edge where parts meet (0: a sharp edge)")
    smooth: FloatProperty(name="Softness", default=0.5, min=0.0, max=1.0, subtype='FACTOR',
                          description="0: an exact round edge. Higher: it eases into both parts")
    segments: IntProperty(name="Segments", default=10, min=2, max=48, description="Detail of the round edge")
    hide: BoolProperty(name="Hide Originals", default=True, description="They stay in the file, live and editable")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, title="Bake Final")

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.prop(self, "contact")
        row = lay.column()
        row.active = self.contact > 0
        row.prop(self, "smooth")
        row.prop(self, "segments")
        lay.prop(self, "hide")

    def execute(self, context):
        objs = sources(context)
        if not objs:
            self.report({'WARNING'}, "Bake Final: select the parts first")
            return {'CANCELLED'}
        base = objs[0].name
        ob, info = bake(context, objs, self.contact, self.smooth, self.segments, f"{base} Final")
        if not info["faces"]:
            bpy.data.objects.remove(ob)
            self.report({'WARNING'}, "Bake Final: nothing was left of these parts, the originals are unchanged")
            return {'CANCELLED'}
        for o in context.selected_objects:
            o.select_set(False)
        if self.hide:
            for o in objs:
                o.hide_set(True)
                o.hide_render = True
        ob.select_set(True)
        context.view_layer.objects.active = ob
        msg = f"{ob.name}: {info['faces']:,} faces, {info['parts']} part{'s' if info['parts'] != 1 else ''}"
        warn = False
        if info["holes"]:
            msg, warn = msg + f", {info['holes']} open edges: check it before you send it on", True
        else:
            msg += ", closed" if not info["open"] else ""
        if info["loose"] > 1:
            msg += f", {info['loose']} pieces that don't touch"
        if info["open"]:
            msg, warn = msg + f". Not joined, they are open surfaces: {', '.join(info['open'][:3])}", True
        if self.contact > 0 and info["loose"] and not info["round"]:
            msg += ". No contact was found to round"
        elif info["left_sharp"]:
            msg += f". {info['left_sharp']} spots stayed sharp: try a smaller Contact"
        self.report({'WARNING' if warn else 'INFO'}, msg)
        return {'FINISHED'}


def register():
    bpy.utils.register_class(MODPRO_OT_bake_final)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_bake_final)
