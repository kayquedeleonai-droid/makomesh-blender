# Mako Mesh — Small utilities: Curve Array, Split Loose Parts, Copy Into, Surface from Edges
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Small utilities: Curve Array, Split Loose Parts, Copy Into, Surface from Edges."""
import bpy
from .editcheck import guard_poll
import bmesh
from bpy.props import EnumProperty, FloatProperty, IntProperty, BoolProperty, PointerProperty

ARR_NAME = "MP Curve Array"
ALT_NAME = "MP Curve Alternate"
ALT_GROUP = "Mako Alternate Pair"
CRV_NAME = "MP Curve Follow"
AXES = [('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")]


# ------------------------------------------------------------------ Curve Array
def carray_mods(obj):
    if obj is None or obj.type != 'MESH':
        return None, None
    return obj.modifiers.get(ARR_NAME), obj.modifiers.get(CRV_NAME)


def _alt_group():
    """Geometry -> the geometry plus a copy turned by Angle around Axis, placed right after it (a chain pair)."""
    g = bpy.data.node_groups.get(ALT_GROUP)
    if g is not None:
        return g
    g = bpy.data.node_groups.new(ALT_GROUP, 'GeometryNodeTree')
    it = g.interface
    it.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    it.new_socket("Axis", in_out='INPUT', socket_type='NodeSocketVector')
    it.new_socket("Angle", in_out='INPUT', socket_type='NodeSocketFloat')
    it.new_socket("Gap", in_out='INPUT', socket_type='NodeSocketFloat')
    it.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    bb = N.new('GeometryNodeBoundBox')
    L.new(gi.outputs["Geometry"], bb.inputs[0])
    size = N.new('ShaderNodeVectorMath'); size.operation = 'SUBTRACT'
    L.new(bb.outputs["Max"], size.inputs[0]); L.new(bb.outputs["Min"], size.inputs[1])
    along = N.new('ShaderNodeVectorMath'); along.operation = 'DOT_PRODUCT'
    L.new(size.outputs["Vector"], along.inputs[0]); L.new(gi.outputs["Axis"], along.inputs[1])
    step = N.new('ShaderNodeMath'); step.operation = 'ADD'
    L.new(along.outputs["Value"], step.inputs[0]); L.new(gi.outputs["Gap"], step.inputs[1])
    move = N.new('ShaderNodeVectorMath'); move.operation = 'SCALE'
    L.new(gi.outputs["Axis"], move.inputs[0]); L.new(step.outputs[0], move.inputs["Scale"])
    rot = N.new('ShaderNodeVectorMath'); rot.operation = 'SCALE'
    L.new(gi.outputs["Axis"], rot.inputs[0]); L.new(gi.outputs["Angle"], rot.inputs["Scale"])
    tr = N.new('GeometryNodeTransform')
    L.new(gi.outputs["Geometry"], tr.inputs["Geometry"])
    L.new(move.outputs["Vector"], tr.inputs["Translation"])
    try:
        e2r = N.new('FunctionNodeEulerToRotation')
        L.new(rot.outputs["Vector"], e2r.inputs[0])
        L.new(e2r.outputs[0], tr.inputs["Rotation"])
    except RuntimeError:
        L.new(rot.outputs["Vector"], tr.inputs["Rotation"])
    join = N.new('GeometryNodeJoinGeometry')
    L.new(gi.outputs["Geometry"], join.inputs[0])
    L.new(tr.outputs["Geometry"], join.inputs[0])
    L.new(join.outputs[0], go.inputs[0])
    return g


def _alt_input(mod, name, value):
    from .nature import set_input
    set_input(mod, name, value)


def carray_refresh(obj):
    arr, crv = carray_mods(obj)
    if arr is None:
        return
    s = obj.modpro_carray
    i = "XYZ".index(s.axis)
    # Alternate Twist: every other copy turned around the curve (chains): array pairs instead of single parts
    alt = obj.modifiers.get(ALT_NAME)
    if abs(s.alternate) > 1e-6:
        if alt is None:
            alt = obj.modifiers.new(ALT_NAME, 'NODES')
            alt.node_group = _alt_group()
            obj.modifiers.move(obj.modifiers.find(ALT_NAME), obj.modifiers.find(ARR_NAME))   # before the Array
        axis = [0.0, 0.0, 0.0]
        axis[i] = 1.0
        _alt_input(alt, "Axis", axis)
        _alt_input(alt, "Angle", s.alternate)
        _alt_input(alt, "Gap", s.gap)
        alt.show_viewport = alt.show_render = True
    elif alt is not None:
        obj.modifiers.remove(alt)
    arr.use_relative_offset = True
    rel = [0.0, 0.0, 0.0]
    rel[i] = 1.0
    arr.relative_offset_displace = rel
    arr.use_constant_offset = True
    con = [0.0, 0.0, 0.0]
    con[i] = s.gap
    arr.constant_offset_displace = con
    arr.use_merge_vertices = s.merge
    if s.fit == 'CURVE':
        arr.fit_type = 'FIT_CURVE'
        arr.curve = crv.object if crv else None
    else:
        arr.fit_type = 'FIXED_COUNT'
        arr.count = s.count
    if crv is not None:
        crv.deform_axis = {'X': 'POS_X', 'Y': 'POS_Y', 'Z': 'POS_Z'}[s.axis]
    obj.update_tag()


def _carray_upd(self, context):
    if isinstance(self.id_data, bpy.types.Object):
        carray_refresh(self.id_data)


class ModProCurveArray(bpy.types.PropertyGroup):
    axis: EnumProperty(name="Along", items=AXES, default='X', update=_carray_upd,
                       description="The part's own axis that runs along the curve")
    gap: FloatProperty(name="Gap", default=0.0, soft_min=-1.0, soft_max=1.0, subtype='DISTANCE', update=_carray_upd,
                       description="Space between copies (negative = overlap)")
    fit: EnumProperty(name="Fill", items=[('CURVE', "Whole Curve", "As many copies as fit the curve"),
                                          ('COUNT', "Count", "A fixed number of copies")],
                      default='CURVE', update=_carray_upd)
    count: IntProperty(name="Count", default=8, min=1, max=1000, update=_carray_upd)
    merge: BoolProperty(name="Merge", default=False, update=_carray_upd,
                        description="Weld copies that touch into one mesh (chains, rails)")
    alternate: FloatProperty(name="Alternate Twist", default=0.0, subtype='ANGLE', update=_carray_upd,
                             description="Turn every other copy around the curve: 90° makes interlocking chain "
                                         "links. 0 = all copies the same")


class MODPRO_OT_curve_array(bpy.types.Operator):
    """Repeat the part along a curve and bend it to follow (chains, rails, cable ties, studs).
Select the part, then the curve (active). Gap, count and axis stay editable"""
    bl_idname = "modpro.curve_array"
    bl_label = "Curve Array"
    bl_options = {'REGISTER', 'UNDO'}

    remove: BoolProperty(name="Remove", default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def execute(self, context):
        if self.remove:
            o = context.active_object
            arr, crv = carray_mods(o)
            for m in (arr, crv):
                if m is not None:
                    o.modifiers.remove(m)
            return {'FINISHED'}
        curve = context.active_object if context.active_object and context.active_object.type == 'CURVE' else None
        parts = [o for o in context.selected_objects if o.type == 'MESH']
        if curve is None:
            curve = next((o for o in context.selected_objects if o.type == 'CURVE'), None)
        if curve is None or not parts:
            self.report({'WARNING'}, "Select the part, then the curve")
            return {'CANCELLED'}
        # the curve bends the part around its origin: put the origin at the part's center first
        for o in context.selected_objects:
            o.select_set(o in parts)
        context.view_layer.objects.active = parts[0]
        bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center='BOUNDS')
        curve.select_set(True)
        for part in parts:
            arr, crv = carray_mods(part)
            if arr is None:
                arr = part.modifiers.new(ARR_NAME, 'ARRAY')
            if crv is None:
                crv = part.modifiers.new(CRV_NAME, 'CURVE')
            crv.object = curve
            # the curve modifier works in the curve's space: the part sits at the curve's start
            sc = part.scale.copy()
            part.matrix_world = curve.matrix_world.normalized()
            part.scale = sc
            part.modpro_carray.fit = 'CURVE'
            carray_refresh(part)
        curve.data.use_stretch = False
        curve.data.use_deform_bounds = True
        for o in context.selected_objects:
            o.select_set(False)
        parts[0].select_set(True)
        context.view_layer.objects.active = parts[0]
        self.report({'INFO'}, f"Curve array on {len(parts)} part(s) · adjust in the Settings card")
        return {'FINISHED'}


def draw_carray(layout, obj):
    arr, _crv = carray_mods(obj)
    if arr is None:
        return False
    s = obj.modpro_carray
    box = layout.box()
    box.label(text="Curve Array", icon='MOD_ARRAY')
    col = box.column(align=True)
    col.row(align=True).prop(s, "axis", expand=True)
    col.row(align=True).prop(s, "fit", expand=True)
    if s.fit == 'COUNT':
        col.prop(s, "count")
    col.prop(s, "gap")
    col.prop(s, "merge")
    col.prop(s, "alternate")
    box.operator("modpro.curve_array", text="Remove", icon='X').remove = True
    return True


# ------------------------------------------------------------------ Split Loose Parts
@guard_poll
class MODPRO_OT_split_loose(bpy.types.Operator):
    """Make a separate part of every loose piece, each with its own origin at its center.
Modifiers and materials are kept"""
    bl_idname = "modpro.split_loose"
    bl_label = "Split Loose Parts"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects) and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        was_edit = context.mode == 'EDIT_MESH'
        if was_edit:
            bpy.ops.object.mode_set(mode='OBJECT')
        meshes = [o for o in context.selected_objects if o.type == 'MESH']
        before = set(bpy.data.objects)
        for o in context.selected_objects:
            o.select_set(o in meshes)
        context.view_layer.objects.active = meshes[0]
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.select_all(action='SELECT')
        bpy.ops.mesh.separate(type='LOOSE')
        bpy.ops.object.mode_set(mode='OBJECT')
        new = [o for o in bpy.data.objects if o not in before]
        result = meshes + new
        for o in context.selected_objects:
            o.select_set(False)
        for o in result:
            o.select_set(True)
        bpy.ops.object.origin_set(type='ORIGIN_GEOMETRY', center='BOUNDS')
        context.view_layer.objects.active = result[0]
        self.report({'INFO'}, f"{len(result)} parts")
        return {'FINISHED'}


# ------------------------------------------------------------------ Copy Into
class MODPRO_OT_copy_into(bpy.types.Operator):
    """Copy the selected geometry into another part, exactly where it is, with its materials.
Select the target part, then the source part (active), go to Edit Mode and select the faces.
Move takes the faces out of the source"""
    bl_idname = "modpro.copy_into"
    bl_label = "Copy Into"
    bl_options = {'REGISTER', 'UNDO'}

    move: BoolProperty(name="Move", default=False, description="Remove the geometry from the source")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def execute(self, context):
        src = context.active_object
        targets = [o for o in context.selected_objects if o is not src and o.type == 'MESH']
        if not targets:
            targets = [o for o in context.objects_in_mode if o is not src and o.type == 'MESH']
        if not targets:
            self.report({'WARNING'}, "Also select the target part (in Object Mode, select target, then source)")
            return {'CANCELLED'}
        tgt = targets[0]
        bm = bmesh.from_edit_mesh(src.data)
        sel_faces = [f for f in bm.faces if f.select]
        sel_edges = [e for e in bm.edges if e.select]
        if not sel_faces and not sel_edges:
            self.report({'WARNING'}, "Select the faces to copy")
            return {'CANCELLED'}
        # selected geometry -> temporary mesh
        tmp_bm = bm.copy()
        kill = [v for v in tmp_bm.verts if not v.select]
        bmesh.ops.delete(tmp_bm, geom=kill, context='VERTS')
        if sel_faces:
            kill_e = [e for e in tmp_bm.edges if not e.link_faces and not e.select]
            if kill_e:
                bmesh.ops.delete(tmp_bm, geom=kill_e, context='EDGES')
        tmp_bm.transform(tgt.matrix_world.inverted() @ src.matrix_world)
        # materials: same material -> same slot in the target, new ones appended
        remap = {}
        for i, slot in enumerate(src.material_slots):
            mat = slot.material
            j = next((k for k, s2 in enumerate(tgt.material_slots) if s2.material == mat), None)
            if j is None and mat is not None:
                tgt.data.materials.append(mat)
                j = len(tgt.material_slots) - 1
            remap[i] = j if j is not None else 0
        for f in tmp_bm.faces:
            f.material_index = remap.get(f.material_index, 0)
        n = len(tmp_bm.faces) or len(tmp_bm.edges)
        tmp = bpy.data.meshes.new("_mp_copy")
        tmp_bm.to_mesh(tmp)
        tmp_bm.free()
        if tgt.mode == 'EDIT':
            tbm = bmesh.from_edit_mesh(tgt.data)
            tbm.from_mesh(tmp)
            bmesh.update_edit_mesh(tgt.data)
        else:
            tbm = bmesh.new()
            tbm.from_mesh(tgt.data)
            tbm.from_mesh(tmp)
            tbm.to_mesh(tgt.data)
            tbm.free()
            tgt.data.update()
        bpy.data.meshes.remove(tmp)
        if self.move:
            if sel_faces:
                bmesh.ops.delete(bm, geom=sel_faces, context='FACES')
            else:
                bmesh.ops.delete(bm, geom=sel_edges, context='EDGES')
            bmesh.update_edit_mesh(src.data)
        self.report({'INFO'}, f"{'Moved' if self.move else 'Copied'} {n} {'faces' if sel_faces else 'edges'} into {tgt.name}")
        return {'FINISHED'}


# ------------------------------------------------------------------ Surface from Edges
class MODPRO_OT_surface_edges(bpy.types.Operator):
    """Make a surface from the selected edges: two open edge chains are bridged into a sheet,
one closed border is filled with a clean quad grid"""
    bl_idname = "modpro.surface_edges"
    bl_label = "Surface from Edges"
    bl_options = {'REGISTER', 'UNDO'}

    cuts: IntProperty(name="Cuts", default=4, min=0, max=200, description="Rows of faces across a bridged sheet")
    smoothness: FloatProperty(name="Smoothness", default=1.0, min=0.0, max=2.0,
                              description="0 = straight between the chains, 1 = follows the surfaces around them")
    span: IntProperty(name="Span", default=0, min=0, max=200, description="Grid fill: 0 = automatic")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        edges = [e for e in bm.edges if e.select]
        if not edges:
            self.report({'WARNING'}, "Select two edge chains, or one closed border")
            return {'CANCELLED'}
        from .vfillet import _chains
        chains = _chains(edges)
        closed = [c for c in chains if c[2]]
        if len(chains) == 1 and closed:
            n = len(chains[0][1])
            span = self.span or max(1, n // 4)
            try:
                if n % 2:
                    raise RuntimeError("odd")
                bpy.ops.mesh.fill_grid(span=span, use_interp_simple=False)
            except RuntimeError:
                bpy.ops.mesh.fill(use_beauty=True)
                self.report({'INFO'}, "Odd number of edges: filled with triangles")
            return {'FINISHED'}
        if len(chains) == 2:
            try:
                bpy.ops.mesh.bridge_edge_loops(number_cuts=self.cuts, interpolation='SURFACE',
                                               smoothness=self.smoothness)
            except RuntimeError as ex:
                self.report({'WARNING'}, f"Could not bridge: {ex}")
                return {'CANCELLED'}
            return {'FINISHED'}
        self.report({'WARNING'}, f"Found {len(chains)} chains: select two edge chains, or one closed border")
        return {'CANCELLED'}


classes = (ModProCurveArray, MODPRO_OT_curve_array, MODPRO_OT_split_loose, MODPRO_OT_copy_into,
           MODPRO_OT_surface_edges)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_carray = PointerProperty(type=ModProCurveArray)


def unregister():
    del bpy.types.Object.modpro_carray
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
