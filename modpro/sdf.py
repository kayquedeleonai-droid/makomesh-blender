# Mako Mesh — SDF Blend: model like clay with signed distance fields
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""SDF Blend: model like clay. Parts are turned into signed distance fields, added or subtracted, blended with
smooth fillets and meshed again — live: move a part and the blend follows. Materials follow the nearest part.

Built on Blender's own SDF grid nodes (Mesh to SDF Grid, SDF Grid Boolean, Fillet, Mean, Grid to Mesh)."""

import bpy
from bpy.props import EnumProperty
from mathutils import Vector

from .nature import S, _math, _new_group, get_input, set_input

GROUP = "Mako SDF Blend"
SLOTS = 8
HOLDER_KEY = "modpro_sdf"


def sdf_group():
    g = bpy.data.node_groups.get(GROUP)
    if g is not None:
        return g
    ins = []
    for i in range(1, SLOTS + 1):
        ins.append((f"Part {i}", 'NodeSocketObject', None, None, None, ""))
        ins.append((f"Subtract {i}", 'NodeSocketBool', False, None, None, "Carve this part out"))
    ins += [
        ("Voxel Size", 'NodeSocketFloat', 0.02, 0.0005, None, "Detail: smaller = finer and slower"),
        ("Blend", 'NodeSocketFloat', 0.05, 0.0, None, "Radius of the rounded joins between parts"),
        ("Fillet Passes", 'NodeSocketInt', 2, 0, 64, "Extra rounding of inner corners (in voxels)"),
        ("Smooth", 'NodeSocketInt', 0, 0, 32, "Soften everything, edges too"),
        ("Grow", 'NodeSocketFloat', 0.0, None, None, "Make the result thicker (+) or thinner (−)"),
        ("Adaptivity", 'NodeSocketFloat', 0.0, 0.0, 1.0, "Fewer faces on flat areas"),
    ]
    g = _new_group(GROUP, ins)
    for s in list(g.interface.items_tree):   # snapshot: changing items while iterating crashes 4.4
        if s.name in {"Voxel Size", "Grow", "Blend"} and hasattr(s, "subtype"):
            s.subtype = 'DISTANCE'
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    # Blender's Mesh to SDF Grid comes back empty for voxels under ~0.03: work in a scaled-up space
    k = _math(g, 'MAXIMUM', _math(g, 'DIVIDE', 0.06, S(gi.outputs, "Voxel Size")), 1.0)
    vox_k = _math(g, 'MULTIPLY', S(gi.outputs, "Voxel Size"), k)
    kvec = N.new('ShaderNodeCombineXYZ')
    for i in range(3):
        L.new(k, kvec.inputs[i])
    inv_k = _math(g, 'DIVIDE', 1.0, k)
    ivec = N.new('ShaderNodeCombineXYZ')
    for i in range(3):
        L.new(inv_k, ivec.inputs[i])
    reach = _math(g, 'MAXIMUM', S(gi.outputs, "Blend"), _math(g, 'ABSOLUTE', S(gi.outputs, "Grow")))
    band_f = _math(g, 'ADD', _math(g, 'CEIL', _math(g, 'DIVIDE', reach, S(gi.outputs, "Voxel Size"))), 3.0)
    band = N.new('FunctionNodeFloatToInt')
    band.rounding_mode = 'CEILING'
    L.new(_math(g, 'MINIMUM', band_f, 64.0), band.inputs[0])
    union = N.new('GeometryNodeSDFGridBoolean')
    union.operation = 'UNION'
    subs = N.new('GeometryNodeSDFGridBoolean')
    subs.operation = 'UNION'
    parts_join = N.new('GeometryNodeJoinGeometry')
    for i in range(1, SLOTS + 1):
        oi = N.new('GeometryNodeObjectInfo')
        oi.transform_space = 'RELATIVE'
        L.new(S(gi.outputs, f"Part {i}"), oi.inputs["Object"])
        real = N.new('GeometryNodeRealizeInstances')
        L.new(S(oi.outputs, "Geometry"), real.inputs[0])
        L.new(real.outputs[0], parts_join.inputs[0])
        for want_sub, target in ((False, union), (True, subs)):
            sw = N.new('GeometryNodeSwitch')
            sw.input_type = 'GEOMETRY'
            flag = S(gi.outputs, f"Subtract {i}")
            if want_sub:
                L.new(flag, sw.inputs["Switch"])
                L.new(real.outputs[0], sw.inputs["True"])
            else:
                L.new(flag, sw.inputs["Switch"])
                L.new(real.outputs[0], sw.inputs["False"])
            up = N.new('GeometryNodeTransform')
            L.new(sw.outputs[0], up.inputs["Geometry"])
            L.new(kvec.outputs[0], S(up.inputs, "Scale"))
            m2s = N.new('GeometryNodeMeshToSDFGrid')
            L.new(up.outputs[0], m2s.inputs["Mesh"])
            L.new(vox_k, m2s.inputs["Voxel Size"])
            L.new(band.outputs[0], m2s.inputs["Band Width"])
            L.new(m2s.outputs[0], target.inputs["Grid 2"])
    diff = N.new('GeometryNodeSDFGridBoolean')
    diff.operation = 'DIFFERENCE'
    L.new(union.outputs[0], diff.inputs["Grid 1"])
    L.new(subs.outputs[0], diff.inputs["Grid 2"])
    # blend: grow then shrink by the radius (an SDF "closing"): inner corners between parts get rounded
    rk = _math(g, 'MULTIPLY', S(gi.outputs, "Blend"), k)
    grow1 = N.new('GeometryNodeSDFGridOffset')
    L.new(diff.outputs[0], grow1.inputs["Grid"])
    L.new(rk, grow1.inputs["Distance"])
    shrink1 = N.new('GeometryNodeSDFGridOffset')
    L.new(grow1.outputs[0], shrink1.inputs["Grid"])
    L.new(_math(g, 'MULTIPLY', rk, -1.0), shrink1.inputs["Distance"])
    fil = N.new('GeometryNodeSDFGridFillet')
    L.new(shrink1.outputs[0], fil.inputs["Grid"])
    L.new(S(gi.outputs, "Fillet Passes"), fil.inputs["Iterations"])
    mean = N.new('GeometryNodeSDFGridMean')
    L.new(fil.outputs[0], mean.inputs["Grid"])
    mean.inputs["Width"].default_value = 1
    L.new(S(gi.outputs, "Smooth"), mean.inputs["Iterations"])
    off = N.new('GeometryNodeSDFGridOffset')
    L.new(mean.outputs[0], off.inputs["Grid"])
    L.new(_math(g, 'MULTIPLY', S(gi.outputs, "Grow"), k), off.inputs["Distance"])
    g2m = N.new('GeometryNodeGridToMesh')
    L.new(off.outputs[0], g2m.inputs["Grid"])
    L.new(S(gi.outputs, "Adaptivity"), g2m.inputs["Adaptivity"])
    g2m.inputs["Threshold"].default_value = 0.0          # the surface itself (the default 0.1 inflates it)
    down = N.new('GeometryNodeTransform')
    L.new(g2m.outputs[0], down.inputs["Geometry"])
    L.new(ivec.outputs[0], S(down.inputs, "Scale"))
    # materials: the nearest part's material; the part meshes are joined only to carry their material slots
    mark = N.new('GeometryNodeStoreNamedAttribute')
    mark.data_type = 'BOOLEAN'
    mark.domain = 'FACE'
    mark.inputs["Name"].default_value = "modpro_sdf_result"
    L.new(down.outputs[0], mark.inputs["Geometry"])
    S(mark.inputs, "Value").default_value = True
    mi = N.new('GeometryNodeInputMaterialIndex')
    near = N.new('GeometryNodeSampleNearestSurface')
    try:
        near.data_type = 'INT'
    except (AttributeError, TypeError):
        pass
    L.new(parts_join.outputs[0], near.inputs["Mesh"])
    L.new(mi.outputs[0], S(near.inputs, "Value"))
    joined = N.new('GeometryNodeJoinGeometry')
    L.new(mark.outputs[0], joined.inputs[0])
    L.new(parts_join.outputs[0], joined.inputs[0])
    smi = N.new('GeometryNodeSetMaterialIndex')
    L.new(joined.outputs[0], smi.inputs["Geometry"])
    L.new(S(near.outputs, "Value"), smi.inputs["Material Index"])
    flag = N.new('GeometryNodeInputNamedAttribute')
    flag.data_type = 'BOOLEAN'
    flag.inputs["Name"].default_value = "modpro_sdf_result"
    inv = N.new('FunctionNodeBooleanMath')
    inv.operation = 'NOT'
    L.new(S(flag.outputs, "Attribute"), inv.inputs[0])
    dele = N.new('GeometryNodeDeleteGeometry')
    dele.domain = 'FACE'
    L.new(smi.outputs[0], dele.inputs["Geometry"])
    L.new(inv.outputs[0], dele.inputs["Selection"])
    rem = N.new('GeometryNodeRemoveAttribute')
    L.new(dele.outputs[0], rem.inputs["Geometry"])
    S(rem.inputs, "Name").default_value = "modpro_sdf_result"
    smooth = N.new('GeometryNodeSetShadeSmooth')
    L.new(rem.outputs[0], smooth.inputs["Geometry"])
    L.new(smooth.outputs[0], go.inputs[0])
    return g


def sdf_mod(obj):
    if obj is None:
        return None
    return next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None
                 and m.node_group.name.startswith(GROUP)), None)


def holder_of(obj):
    """The SDF blend object that obj belongs to (or obj itself)."""
    if obj is None:
        return None
    if sdf_mod(obj) is not None:
        return obj
    if obj.parent is not None and sdf_mod(obj.parent) is not None:
        return obj.parent
    return None


def parts_of(holder):
    m = sdf_mod(holder)
    out = []
    for i in range(1, SLOTS + 1):
        o = get_input(m, f"Part {i}")
        if o is not None:
            out.append((i, o, bool(get_input(m, f"Subtract {i}"))))
    return out


def _free_slot(m):
    for i in range(1, SLOTS + 1):
        if get_input(m, f"Part {i}") is None:
            return i
    return None


def _style_part(part, holder, subtract):
    if part.parent is not holder:
        mw = part.matrix_world.copy()
        part.parent = holder
        part.matrix_world = mw
    part.display_type = 'WIRE'
    _ray_visible(part, False)          # stays in the render (the blend reads it) but is never seen
    part.color = (1.0, 0.35, 0.3, 1.0) if subtract else (0.35, 0.75, 1.0, 1.0)
    part[HOLDER_KEY + "_part"] = 1


def _ray_visible(obj, on):
    for k in ("visible_camera", "visible_diffuse", "visible_glossy", "visible_transmission",
              "visible_volume_scatter", "visible_shadow"):
        if hasattr(obj, k):
            setattr(obj, k, on)


def auto_voxel(parts):
    pts = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box]
    if not pts:
        return 0.02
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return max((hi - lo).length / 110.0, 1e-4)


def make_blend(context, parts, subtract=()):
    me = bpy.data.meshes.new("SDF Blend")
    holder = bpy.data.objects.new("SDF Blend", me)
    (parts[0].users_collection[0] if parts else context.collection).objects.link(holder)
    m = holder.modifiers.new(GROUP, 'NODES')
    m.node_group = sdf_group()
    vox = auto_voxel(parts)
    set_input(m, "Voxel Size", vox)
    set_input(m, "Blend", vox * 6)
    holder[HOLDER_KEY] = 1
    for o in parts[:SLOTS]:
        add_part(holder, o, o in subtract)
    return holder


def add_part(holder, obj, subtract=False):
    m = sdf_mod(holder)
    i = _free_slot(m)
    if i is None:
        return False
    set_input(m, f"Part {i}", obj)
    set_input(m, f"Subtract {i}", subtract)
    for ms in obj.material_slots:
        if ms.material is not None and ms.material.name not in holder.data.materials:
            holder.data.materials.append(ms.material)
    _style_part(obj, holder, subtract)
    holder.update_tag()
    return True


def remove_part(holder, obj):
    m = sdf_mod(holder)
    for i, o, _s in parts_of(holder):
        if o is obj:
            set_input(m, f"Part {i}", None)
            set_input(m, f"Subtract {i}", False)
    mw = obj.matrix_world.copy()
    obj.parent = None
    obj.matrix_world = mw
    obj.display_type = 'TEXTURED'
    _ray_visible(obj, True)
    if HOLDER_KEY + "_part" in obj:
        del obj[HOLDER_KEY + "_part"]
    holder.update_tag()


class MODPRO_OT_sdf_blend(bpy.types.Operator):
    """SDF Blend: melt the selected parts into one smooth form, like clay (up to 8 parts). The parts stay live:
move or scale one and the blend follows. Shift+click: the active part is carved out instead"""
    bl_idname = "modpro.sdf_blend"
    bl_label = "SDF Blend"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        from .nature import needs_blender
        why = needs_blender(5, 3)            # SDF grid nodes came in 5.0; unions with empty grids work from 5.3
        if why:
            cls.poll_message_set(why)
            return False
        return context.mode == 'OBJECT' and sum(1 for o in context.selected_objects if o.type == 'MESH') >= 1

    def invoke(self, context, event):
        self.carve = event.shift
        return self.execute(context)

    def execute(self, context):
        # SDF grid nodes exist from 5.0, but before 5.3 a union with an empty grid (an unused part slot) is empty
        if bpy.app.version < (5, 3, 0) or not hasattr(bpy.types, "GeometryNodeSDFGridOffset"):
            self.report({'WARNING'}, "SDF Blend needs Blender 5.3 or later")
            return {'CANCELLED'}
        parts = [o for o in context.selected_objects if o.type == 'MESH' and sdf_mod(o) is None]
        holder = next((holder_of(o) for o in context.selected_objects if holder_of(o) is not None), None)
        act = context.active_object
        sub = {act} if getattr(self, "carve", False) and act in parts else set()
        if holder is not None:                     # add the selected parts to an existing blend
            n = 0
            for o in parts:
                if o.parent is holder:
                    continue
                n += add_part(holder, o, o in sub)
            self.report({'INFO'}, f"{n} part(s) added to {holder.name}")
        else:
            if len(parts) > SLOTS:
                self.report({'WARNING'}, f"Only the first {SLOTS} parts are blended")
            holder = make_blend(context, parts, sub)
        for o in context.selected_objects:
            o.select_set(False)
        holder.select_set(True)
        context.view_layer.objects.active = holder
        return {'FINISHED'}


class MODPRO_OT_sdf_part(bpy.types.Operator):
    """Change the selected SDF parts: Add (fill), Subtract (carve) or take them out of the blend"""
    bl_idname = "modpro.sdf_part"
    bl_label = "SDF Part"
    bl_options = {'REGISTER', 'UNDO'}

    action: EnumProperty(name="Action", items=[('ADD', "Add", ""), ('SUBTRACT', "Subtract", ""), ('REMOVE', "Remove", "")])

    @classmethod
    def poll(cls, context):
        return any(holder_of(o) is not None and sdf_mod(o) is None for o in context.selected_objects)

    def execute(self, context):
        for o in context.selected_objects:
            h = holder_of(o)
            if h is None or o is h:
                continue
            if self.action == 'REMOVE':
                remove_part(h, o)
                continue
            m = sdf_mod(h)
            for i, p, _s in parts_of(h):
                if p is o:
                    set_input(m, f"Subtract {i}", self.action == 'SUBTRACT')
            _style_part(o, h, self.action == 'SUBTRACT')
            h.update_tag()
        return {'FINISHED'}


class MODPRO_OT_sdf_apply(bpy.types.Operator):
    """Turn the blend into a plain mesh and delete its parts"""
    bl_idname = "modpro.sdf_apply"
    bl_label = "Apply SDF Blend"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and holder_of(context.active_object) is not None

    def execute(self, context):
        h = holder_of(context.active_object)
        parts = [p for _i, p, _s in parts_of(h)]
        dg = context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(h.evaluated_get(dg))
        old = h.data
        h.modifiers.remove(sdf_mod(h))
        h.data = me
        if old.users == 0:
            bpy.data.meshes.remove(old)
        for p in parts:
            pm = p.data if p.type == 'MESH' else None
            bpy.data.objects.remove(p)
            if pm is not None and pm.users == 0:
                bpy.data.meshes.remove(pm)
        if HOLDER_KEY in h:
            del h[HOLDER_KEY]
        return {'FINISHED'}


def draw_settings(layout, obj):
    h = holder_of(obj)
    if h is None:
        return False
    from .nature import input_ref
    m = sdf_mod(h)
    box = layout.box()
    box.label(text=f"{h.name} · {len(parts_of(h))}/{SLOTS} parts", icon='META_BALL')
    col = box.column(align=True)
    for name in ("Blend", "Voxel Size", "Fillet Passes", "Smooth", "Grow", "Adaptivity"):
        data, prop = input_ref(m, name)
        if data is not None:
            col.prop(data, prop, text=name)
    row = box.row(align=True)
    row.operator("modpro.sdf_part", text="Add").action = 'ADD'
    row.operator("modpro.sdf_part", text="Subtract").action = 'SUBTRACT'
    row.operator("modpro.sdf_part", text="Remove").action = 'REMOVE'
    box.operator("modpro.sdf_apply", icon='CHECKMARK')
    return True


classes = (MODPRO_OT_sdf_blend, MODPRO_OT_sdf_part, MODPRO_OT_sdf_apply)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
