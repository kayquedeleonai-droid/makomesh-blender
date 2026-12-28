# Mako Mesh — Section View (live cut with caps) and Conform
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Section View (a live cut through the parts, with coloured caps and outline extraction) and Conform
(press a part or decal onto another surface, keeping its thickness)."""

import bmesh
import bpy
from bpy.props import EnumProperty
from mathutils import Vector

from .nature import S, _math, _new_group, get_input, set_input

SEC_GROUP = "Mako Section"
SEC_MOD = "Mako Section"
PLANE_NAME = "Section Plane"
CONF_GROUP = "Mako Conform"
CONF_MOD = "Mako Conform"


def cap_material():
    m = bpy.data.materials.get("MP Section Cap")
    if m is not None:
        return m
    m = bpy.data.materials.new("MP Section Cap")
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    # diagonal hatching, like a technical drawing
    tc = nt.nodes.new('ShaderNodeTexCoord')
    sep = nt.nodes.new('ShaderNodeSeparateXYZ')
    nt.links.new(tc.outputs["Object"], sep.inputs[0])
    add = nt.nodes.new('ShaderNodeMath')
    add.operation = 'ADD'
    nt.links.new(sep.outputs[0], add.inputs[0])
    nt.links.new(sep.outputs[1], add.inputs[1])
    mul = nt.nodes.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    mul.inputs[1].default_value = 25.0
    nt.links.new(add.outputs[0], mul.inputs[0])
    wave = nt.nodes.new('ShaderNodeMath')
    wave.operation = 'PINGPONG'
    wave.inputs[1].default_value = 1.0
    nt.links.new(mul.outputs[0], wave.inputs[0])
    step = nt.nodes.new('ShaderNodeMath')
    step.operation = 'GREATER_THAN'
    step.inputs[1].default_value = 0.75
    nt.links.new(wave.outputs[0], step.inputs[0])
    mix = nt.nodes.new('ShaderNodeMix')
    mix.data_type = 'RGBA'
    nt.links.new(step.outputs[0], mix.inputs["Factor"])
    mix.inputs[6].default_value = (0.85, 0.12, 0.1, 1)
    mix.inputs[7].default_value = (0.25, 0.02, 0.02, 1)
    nt.links.new(mix.outputs[2], b.inputs["Base Color"])
    b.inputs["Roughness"].default_value = 0.8
    m.diffuse_color = (0.85, 0.12, 0.1, 1)
    return m


def section_group():
    g = bpy.data.node_groups.get(SEC_GROUP)
    if g is not None:
        return g
    g = _new_group(SEC_GROUP, [
        ("Plane", 'NodeSocketObject', None, None, None, "The section plane (an empty)"),
        ("Flip", 'NodeSocketBool', False, None, None, "Keep the other side"),
    ])
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    oi = N.new('GeometryNodeObjectInfo')
    oi.transform_space = 'RELATIVE'
    L.new(S(gi.outputs, "Plane"), oi.inputs["Object"])
    big = 1000.0
    cube = N.new('GeometryNodeMeshCube')
    cube.inputs["Size"].default_value = (big, big, big)
    up = N.new('GeometryNodeTransform')
    L.new(cube.outputs["Mesh"], up.inputs["Geometry"])
    # flip: the half-space goes below the plane instead
    zoff = N.new('GeometryNodeSwitch')
    zoff.input_type = 'VECTOR'
    L.new(S(gi.outputs, "Flip"), zoff.inputs["Switch"])
    zoff.inputs["False"].default_value = (0, 0, big / 2)
    zoff.inputs["True"].default_value = (0, 0, -big / 2)
    L.new(zoff.outputs[0], S(up.inputs, "Translation"))
    place = N.new('GeometryNodeTransform')
    try:
        place.inputs["Mode"].default_value = 'Matrix'
    except (TypeError, KeyError):
        if hasattr(place, "mode"):          # before Blender 5.0 the mode is a node property
            place.mode = 'MATRIX'
    L.new(up.outputs[0], place.inputs["Geometry"])
    L.new(S(oi.outputs, "Transform"), S(place.inputs, "Transform"))
    boo = N.new('GeometryNodeMeshBoolean')
    boo.operation = 'DIFFERENCE'
    L.new(S(gi.outputs, "Geometry"), boo.inputs["Mesh 1"])
    L.new(place.outputs[0], boo.inputs["Mesh 2"])
    # caps: faces lying on the plane
    nrm_plane = N.new('FunctionNodeRotateVector')
    nrm_plane.inputs["Vector"].default_value = (0, 0, 1)
    L.new(S(oi.outputs, "Rotation"), nrm_plane.inputs["Rotation"])
    pos = N.new('GeometryNodeInputPosition')
    rel = N.new('ShaderNodeVectorMath')
    rel.operation = 'SUBTRACT'
    L.new(pos.outputs[0], rel.inputs[0])
    L.new(S(oi.outputs, "Location"), rel.inputs[1])
    dist = N.new('ShaderNodeVectorMath')
    dist.operation = 'DOT_PRODUCT'
    L.new(rel.outputs[0], dist.inputs[0])
    L.new(nrm_plane.outputs[0], dist.inputs[1])
    absd = _math(g, 'ABSOLUTE', S(dist.outputs, "Value"))
    near = N.new('FunctionNodeCompare')
    near.data_type = 'FLOAT'
    near.operation = 'LESS_THAN'
    L.new(absd, near.inputs[0])
    near.inputs[1].default_value = 1e-4
    face_near = N.new('GeometryNodeFieldOnDomain')
    face_near.domain = 'FACE'
    face_near.data_type = 'BOOLEAN'
    L.new(near.outputs[0], face_near.inputs[0])
    setm = N.new('GeometryNodeSetMaterial')
    L.new(boo.outputs["Mesh"], setm.inputs["Geometry"])
    L.new(face_near.outputs[0], setm.inputs["Selection"])
    setm.inputs["Material"].default_value = cap_material()
    L.new(setm.outputs[0], go.inputs[0])
    return g


PLANE_TAG = "modpro_section_plane"


def section_plane(scene=None):
    """This scene's Section Plane: the empty Mako made (tagged), never just any object with that name.
    Files from before the tag: the empty the scene's section modifiers point at (it gets the tag)."""
    if scene is None:
        scene = bpy.context.scene
    if scene is None:
        return None
    for o in scene.objects:
        if o.get(PLANE_TAG):
            return o
    for o in scene.objects:
        m = section_mod(o)
        if m is None:
            continue
        p = get_input(m, "Plane")
        if p is not None and getattr(p, "type", None) == 'EMPTY' and p.name in scene.objects:
            p[PLANE_TAG] = 1
            return p
    return None


def section_mod(obj):
    return obj.modifiers.get(SEC_MOD) if obj is not None and obj.type == 'MESH' else None


def sectioned(scene):
    return [o for o in scene.objects if section_mod(o) is not None]


class MODPRO_OT_section(bpy.types.Operator):
    """Section View: a live cut through the selected parts (all visible parts when none is selected).
Move or turn the Section Plane to slide the cut; the cut faces are hatched red"""
    bl_idname = "modpro.section"
    bl_label = "Section View"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Axis", default='X', items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    action: EnumProperty(name="Action", default='ADD', items=[
        ('ADD', "Section", "Cut through the parts"), ('FLIP', "Flip Side", "Keep the other side"),
        ('TOGGLE', "Show / Hide", "Turn the section on or off"), ('REMOVE', "Remove", "Remove the section")])

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        scn = context.scene
        plane = section_plane(scn)
        if self.action == 'REMOVE':
            for o in sectioned(scn):
                o.modifiers.remove(section_mod(o))
            if plane is not None and plane.get(PLANE_TAG):
                bpy.data.objects.remove(plane)
            return {'FINISHED'}
        if self.action in {'FLIP', 'TOGGLE'}:
            for o in sectioned(scn):
                m = section_mod(o)
                if self.action == 'FLIP':
                    set_input(m, "Flip", not get_input(m, "Flip"))
                    o.update_tag()
                else:
                    m.show_viewport = not m.show_viewport
                    m.show_render = m.show_viewport
            return {'FINISHED'}
        parts = [o for o in context.selected_objects if o.type == 'MESH' and o is not plane] or \
            [o for o in context.visible_objects if o.type == 'MESH']
        from .editcheck import editable_reason
        linked = [o for o in parts if editable_reason(o, data=False)]
        parts = [o for o in parts if o not in linked]
        if not parts:
            self.report({'WARNING'}, "These parts are linked from another file: make them local (or a library "
                                     "override) to cut a section through them")
            return {'CANCELLED'}
        if plane is None:
            plane = bpy.data.objects.new(PLANE_NAME, None)
            plane.empty_display_type = 'SINGLE_ARROW'
            plane[PLANE_TAG] = 1
            scn.collection.objects.link(plane)
        parts = [o for o in parts if o is not plane]
        pts = [o.matrix_world @ Vector(c) for o in parts for c in o.bound_box] or [scn.cursor.location.copy()]
        lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        plane.location = (lo + hi) / 2
        plane.rotation_euler = {'X': (0, 1.5707963, 0), 'Y': (-1.5707963, 0, 0), 'Z': (0, 0, 0)}[self.axis]
        plane.empty_display_size = max((hi - lo).length * 0.35, 0.05)
        for o in parts:
            m = section_mod(o) or o.modifiers.new(SEC_MOD, 'NODES')
            m.node_group = section_group()
            set_input(m, "Plane", plane)
            if len(o.data.materials) == 0 and not editable_reason(o):
                o.data.materials.append(None)    # keeps the part's faces off the cap material's slot
        for o in context.selected_objects:
            o.select_set(False)
        if plane.name in context.view_layer.objects:
            plane.select_set(True)
            context.view_layer.objects.active = plane
        return {'FINISHED'}


class MODPRO_OT_section_outline(bpy.types.Operator):
    """Turn the section's cut outline into curves (for drawings, profiles or a new Sweep)"""
    bl_idname = "modpro.section_outline"
    bl_label = "Extract Outline"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(sectioned(context.scene))

    def execute(self, context):
        dg = context.evaluated_depsgraph_get()
        cap = cap_material()
        bm_out = bmesh.new()
        for o in sectioned(context.scene):
            ev = o.evaluated_get(dg)
            me = ev.to_mesh()
            mats = [m.name if m else None for m in me.materials]
            if cap.name not in mats:
                ev.to_mesh_clear()
                continue
            ci = mats.index(cap.name)
            bm = bmesh.new()
            bm.from_mesh(me)
            ev.to_mesh_clear()
            bm.transform(o.matrix_world)
            cap_faces = {f for f in bm.faces if f.material_index == ci}
            vmap = {}
            for e in bm.edges:
                if sum(1 for f in e.link_faces if f in cap_faces) == 1:
                    vs = []
                    for v in e.verts:
                        if v not in vmap:
                            vmap[v] = bm_out.verts.new(v.co)
                        vs.append(vmap[v])
                    try:
                        bm_out.edges.new(vs)
                    except ValueError:
                        pass
            bm.free()
        if not bm_out.edges:
            bm_out.free()
            self.report({'WARNING'}, "No cut faces found")
            return {'CANCELLED'}
        bmesh.ops.remove_doubles(bm_out, verts=bm_out.verts, dist=1e-6)
        me = bpy.data.meshes.new("Section Outline")
        bm_out.to_mesh(me)
        bm_out.free()
        obj = bpy.data.objects.new("Section Outline", me)
        context.scene.collection.objects.link(obj)
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
        bpy.ops.object.convert(target='CURVE')
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Conform
# ---------------------------------------------------------------------------

def conform_group():
    g = bpy.data.node_groups.get(CONF_GROUP)
    if g is not None:
        return g
    g = _new_group(CONF_GROUP, [
        ("Target", 'NodeSocketObject', None, None, None, "The surface to press onto"),
        ("Offset", 'NodeSocketFloat', 0.0005, None, None, "Gap above the surface"),
        ("Subdivide", 'NodeSocketInt', 2, 0, 6, "More faces so it follows curves"),
        ("Keep Thickness", 'NodeSocketBool', True, None, None, "Off: flatten everything onto the surface"),
        ("Reach", 'NodeSocketFloat', 10.0, 0.0, None, "How far to look for the surface"),
    ])
    for s in list(g.interface.items_tree):   # snapshot: changing items while iterating crashes 4.4
        if s.name in {"Offset", "Reach"} and hasattr(s, "subtype"):
            s.subtype = 'DISTANCE'
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    sub = N.new('GeometryNodeSubdivideMesh')
    L.new(S(gi.outputs, "Geometry"), sub.inputs["Mesh"])
    L.new(S(gi.outputs, "Subdivide"), sub.inputs["Level"])
    oi = N.new('GeometryNodeObjectInfo')
    oi.transform_space = 'RELATIVE'
    L.new(S(gi.outputs, "Target"), oi.inputs["Object"])
    pos = N.new('GeometryNodeInputPosition')
    sep = N.new('ShaderNodeSeparateXYZ')
    L.new(pos.outputs[0], sep.inputs[0])
    st = N.new('GeometryNodeAttributeStatistic')
    L.new(sub.outputs[0], st.inputs["Geometry"])
    L.new(sep.outputs[2], st.inputs["Attribute"])
    top = _math(g, 'ADD', S(st.outputs, "Max"), S(gi.outputs, "Reach"))
    src = N.new('ShaderNodeCombineXYZ')
    L.new(sep.outputs[0], src.inputs[0])
    L.new(sep.outputs[1], src.inputs[1])
    L.new(top, src.inputs[2])
    rc = N.new('GeometryNodeRaycast')
    L.new(S(oi.outputs, "Geometry"), rc.inputs["Target Geometry"])
    L.new(src.outputs[0], rc.inputs["Source Position"])
    rc.inputs["Ray Direction"].default_value = (0, 0, -1)
    L.new(_math(g, 'MULTIPLY', S(gi.outputs, "Reach"), 2.0), rc.inputs["Ray Length"])
    # off the edge (the ray misses): the nearest point of the surface instead, so nothing is left floating
    near = N.new('GeometryNodeSampleNearestSurface')
    try:
        near.data_type = 'FLOAT_VECTOR'
    except (AttributeError, TypeError):
        pass
    L.new(S(oi.outputs, "Geometry"), near.inputs["Mesh"])
    tpos = N.new('GeometryNodeInputPosition')
    L.new(tpos.outputs[0], S(near.inputs, "Value"))
    L.new(src.outputs[0], S(near.inputs, "Sample Position"))
    pick = N.new('GeometryNodeSwitch')
    pick.input_type = 'VECTOR'
    L.new(rc.outputs["Is Hit"], pick.inputs["Switch"])
    L.new(S(near.outputs, "Value"), pick.inputs["False"])
    L.new(rc.outputs["Hit Position"], pick.inputs["True"])
    hit_sep = N.new('ShaderNodeSeparateXYZ')
    L.new(pick.outputs[0], hit_sep.inputs[0])
    keep = N.new('GeometryNodeSwitch')
    keep.input_type = 'FLOAT'
    L.new(S(gi.outputs, "Keep Thickness"), keep.inputs["Switch"])
    keep.inputs["False"].default_value = 0.0
    L.new(_math(g, 'SUBTRACT', sep.outputs[2], S(st.outputs, "Min")), keep.inputs["True"])
    newz = _math(g, 'ADD', _math(g, 'ADD', hit_sep.outputs[2], keep.outputs[0]), S(gi.outputs, "Offset"))
    out = N.new('ShaderNodeCombineXYZ')
    xs = N.new('GeometryNodeSwitch')
    xs.input_type = 'FLOAT'
    L.new(rc.outputs["Is Hit"], xs.inputs["Switch"])
    L.new(hit_sep.outputs[0], xs.inputs["False"])
    L.new(sep.outputs[0], xs.inputs["True"])
    ys = N.new('GeometryNodeSwitch')
    ys.input_type = 'FLOAT'
    L.new(rc.outputs["Is Hit"], ys.inputs["Switch"])
    L.new(hit_sep.outputs[1], ys.inputs["False"])
    L.new(sep.outputs[1], ys.inputs["True"])
    L.new(xs.outputs[0], out.inputs[0])
    L.new(ys.outputs[0], out.inputs[1])
    L.new(newz, out.inputs[2])
    setp = N.new('GeometryNodeSetPosition')
    L.new(sub.outputs[0], setp.inputs["Geometry"])
    L.new(out.outputs[0], setp.inputs["Position"])
    L.new(setp.outputs[0], go.inputs[0])
    return g


def conform_mod(obj):
    return obj.modifiers.get(CONF_MOD) if obj is not None and obj.type == 'MESH' else None


class MODPRO_OT_conform(bpy.types.Operator):
    """Conform: press the selected parts or decals onto the active part's surface, along their own -Z
(like a sticker). Keeps their thickness; stays live"""
    bl_idname = "modpro.conform"
    bl_label = "Conform"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return context.mode == 'OBJECT' and a is not None and a.type == 'MESH' and \
            any(o is not a and o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        target = context.active_object
        n = 0
        for o in context.selected_objects:
            if o is target or o.type != 'MESH':
                continue
            m = conform_mod(o) or o.modifiers.new(CONF_MOD, 'NODES')
            m.node_group = conform_group()
            set_input(m, "Target", target)
            dims = max(o.dimensions)
            set_input(m, "Reach", max(dims * 2.0, 0.05))
            set_input(m, "Offset", max(dims * 0.0005, 1e-5))
            n += 1
        self.report({'INFO'}, f"{n} part(s) conformed to {target.name}")
        return {'FINISHED'}


def draw_settings(layout, obj):
    shown = False
    from .nature import input_ref
    m = conform_mod(obj)
    if m is not None:
        box = layout.box()
        box.label(text="Conform", icon='MOD_SHRINKWRAP')
        for name in ("Target", "Offset", "Subdivide", "Keep Thickness", "Reach"):
            data, prop = input_ref(m, name)
            if data is not None:
                box.prop(data, prop, text=name)
        box.operator("modpro.conform_remove", icon='X')
        shown = True
    return shown


class MODPRO_OT_conform_remove(bpy.types.Operator):
    """Stop conforming this part"""
    bl_idname = "modpro.conform_remove"
    bl_label = "Remove Conform"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        for o in context.selected_objects:
            m = conform_mod(o)
            if m is not None:
                o.modifiers.remove(m)
        return {'FINISHED'}


classes = (MODPRO_OT_section, MODPRO_OT_section_outline, MODPRO_OT_conform, MODPRO_OT_conform_remove)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
