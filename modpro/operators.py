# Mako Mesh — Core operators (procedural parts, safe edit tools)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako operators."""

import bpy
from .editcheck import guard_poll
from bpy.props import BoolProperty, EnumProperty, StringProperty, FloatProperty

from .placement import selection_frame

from .props import KIND_ITEMS, CURVE_KINDS, rebuild

NICE_NAMES = {k[0]: k[1] for k in KIND_ITEMS}

# Starting values of each primitive (meant for a size of ~2 units)
DEFAULTS = {
    'CUBE': dict(size_x=2, size_y=2, size_z=2, seg_x=1, seg_y=1, seg_z=1, smooth=False),
    'PLANE': dict(size_x=2, size_y=2, seg_x=1, seg_y=1, smooth=False),
    'CYLINDER': dict(radius=1, radius_top=1, height=2, segments=32, seg_height=1, smooth=True),
    'SPHERE': dict(radius=1, segments=32, rings=16, smooth=True),
    'TORUS': dict(radius=1, minor_radius=0.25, segments=48, minor_segments=12, smooth=True),
    'SPRING': dict(radius=0.6, minor_radius=0.08, turns=5, height=2, segments=24,
                   minor_segments=10, smooth=True),
    'SLOT': dict(size_x=2, size_y=0.7, height=0.4, segments=12, smooth=False),
    'MONKEY': dict(size_x=2, smooth=True),
    'BOLT': dict(radius=0.5, height=0.3, head_type='HEX', shaft_length=0.0, minor_radius=0.28,
                 segments=24, smooth=True),
    'NUT': dict(radius=0.6, minor_radius=0.32, height=0.4, per_side=4, smooth=True),
    'RIVET': dict(radius=0.4, height=0.22, segments=24, rings=6, smooth=True),
    'VENT': dict(size_x=2, size_y=1.4, height=0.25, bars=5, frame=0.15, smooth=True),
    'C_RECT': dict(size_x=2, size_y=1, corner_radius=0.0, corner_segments=6, side_divisions=0, smooth=True),
    'C_CIRCLE': dict(radius=1, segments=32, smooth=True),
    'C_POLY': dict(sides=6, radius=1, corner_radius=0.0, corner_segments=6, side_divisions=0, smooth=True),
    'C_LINE': dict(size_x=2, side_divisions=0, smooth=True),
}
DIST_PROPS = ('size_x', 'size_y', 'size_z', 'radius', 'radius_top', 'minor_radius', 'height',
              'corner_radius', 'shaft_length', 'frame')
FOOTPRINT_KINDS = {'CUBE', 'PLANE', 'VENT', 'SLOT', 'C_RECT'}


def _object_mode(context):
    if context.mode != 'OBJECT' and context.active_object:
        bpy.ops.object.mode_set(mode='OBJECT')


def create_primitive(context, kind, matrix=None, w=None, d=None, fit=0.5, on_surface=True, name=None):
    """Create the procedural part. With matrix/w/d, fit it to the selection."""
    name = name or NICE_NAMES[kind]
    if kind in CURVE_KINDS:
        data = bpy.data.curves.new(name, 'CURVE')
        data.dimensions = '3D'
        data.use_fill_caps = True
        data.bevel_resolution = 4
    else:
        data = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, data)
    context.collection.objects.link(obj)

    s = obj.modpro
    s.live = False  # avoids a rebuild for every value set
    s.kind = kind
    defaults = DEFAULTS[kind]
    if matrix is None:
        from .measure import real_sizes
        defaults = real_sizes(context.scene, kind, DEFAULTS[kind], DIST_PROPS) or defaults
    for k, v in defaults.items():
        setattr(s, k, v)

    if matrix is not None:
        size = min(w, d) * fit
        scale = size / 2.0
        for p in DIST_PROPS:
            if p in DEFAULTS[kind]:
                setattr(s, p, DEFAULTS[kind][p] * scale)
        if kind in FOOTPRINT_KINDS:
            s.size_x = w * fit
            s.size_y = min(d * fit, s.size_x) if kind == 'SLOT' else d * fit
            if kind == 'CUBE':
                s.size_z = size
        s.base_origin = on_surface
        m = matrix.copy()
        if kind == 'PLANE' or kind in CURVE_KINDS:
            m.translation += matrix.col[2].xyz * size * 0.002  # keeps it off the face
        obj.matrix_world = m
    else:
        # like Blender's Add (Align: World): at the 3D cursor, upright; the cursor's rotation (often left tilted or
        # upside down by surface snapping) is not used, so asymmetric parts like Suzanne never come in flipped
        from mathutils import Matrix
        obj.matrix_world = Matrix.Translation(context.scene.cursor.location)
    s.live = True
    rebuild(obj)

    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


class MODPRO_OT_add(bpy.types.Operator):
    """Create a procedural part. In Edit Mode it spawns on the selected vertex/edge/face, facing out"""
    bl_idname = "modpro.add"
    bl_label = "Add"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(items=KIND_ITEMS[1:], name="Type")
    fit: FloatProperty(name="Size on Selection", default=0.5, min=0.05, max=3.0, subtype='FACTOR')
    into_mesh: BoolProperty(name="Into the Edited Mesh", default=False, options={'SKIP_SAVE'},
                            description="In Edit Mode: add the primitive into the mesh being edited (like Shift+A) "
                                        "instead of a new procedural part on the selection. On by default when "
                                        "clicked in Edit Mode")

    @classmethod
    def description(cls, context, props):
        n = NICE_NAMES.get(props.kind, '')
        return (f"Create a procedural {n} at the 3D cursor. In Edit Mode it is added into the edited mesh, on the "
                f"selection, aligned to its normal")

    def invoke(self, context, event):
        self.fit = context.window_manager.modpro_ui.fit
        if context.mode == 'EDIT_MESH' and not self.properties.is_property_set("into_mesh"):
            self.into_mesh = True              # a click in Edit Mode adds into the mesh, as Blender's Shift+A
        return self.execute(context)

    def execute(self, context):
        frame = None
        src = context.active_object
        if context.mode == 'EDIT_MESH' and src and src.type == 'MESH':
            if self.into_mesh:
                return self._into_mesh(context, src)
            frame = selection_frame(src)
        _object_mode(context)
        if frame:
            m, w, d = frame
            create_primitive(context, self.kind, m, w, d, self.fit)
        else:
            create_primitive(context, self.kind)
        return {'FINISHED'}

    def _into_mesh(self, context, src):
        """Edit Mode, like Blender's Shift+A: the primitive is added INTO the edited mesh (on the selection, facing
        out, or at the 3D cursor when nothing is selected); you stay in Edit Mode with the new part selected."""
        if self.kind in CURVE_KINDS:
            self.report({'WARNING'}, "Curves are separate objects: Tab to Object Mode to add one")
            return {'CANCELLED'}
        frame = selection_frame(src)
        bpy.ops.object.mode_set(mode='OBJECT')
        try:
            if frame:
                m, w, d = frame
                tmp = create_primitive(context, self.kind, m, w, d, self.fit)
            else:
                tmp = create_primitive(context, self.kind)
            dg = context.evaluated_depsgraph_get()
            me = bpy.data.meshes.new_from_object(tmp.evaluated_get(dg), depsgraph=dg)
            me.transform(src.matrix_world.inverted() @ tmp.matrix_world)
            data = tmp.data
            bpy.data.objects.remove(tmp)
            if data is not None and data.users == 0 and isinstance(data, bpy.types.Mesh):
                bpy.data.meshes.remove(data)
        finally:
            for o in context.selected_objects:
                o.select_set(False)
            src.select_set(True)
            context.view_layer.objects.active = src
            bpy.ops.object.mode_set(mode='EDIT')
        import bmesh
        bm = bmesh.from_edit_mesh(src.data)
        for el in (bm.verts, bm.edges, bm.faces):
            for x in el:
                x.select = False
        old = set(bm.verts)
        bm.from_mesh(me)                       # appends
        bpy.data.meshes.remove(me)
        for v in bm.verts:
            if v not in old:
                v.select = True
        bm.select_flush(True)
        bmesh.update_edit_mesh(src.data)
        self.report({'INFO'}, f"{NICE_NAMES.get(self.kind, 'Part')} added to {src.name} (still in Edit Mode)")
        return {'FINISHED'}


class MODPRO_OT_finalize(bpy.types.Operator):
    """Turn off procedural mode so you can edit the mesh freely"""
    bl_idname = "modpro.finalize"
    bl_label = "Finalize"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.modpro.live

    def execute(self, context):
        from . import history
        for o in context.selected_objects or [context.active_object]:
            if o.type == 'MESH' and len(o.modpro_hist.steps):
                history.record_manual(o)
                history.bake(o)
            o.modpro.live = False
        return {'FINISHED'}


@guard_poll
class MODPRO_OT_edit_mesh(bpy.types.Operator):
    """Enter Edit Mode. Meshes keep actions in the history (the base stays editable)"""
    bl_idname = "modpro.edit_mesh"
    bl_label = "Edit Mesh"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type in {'MESH', 'CURVE'}

    def execute(self, context):
        obj = context.active_object
        if obj.type != 'MESH':
            obj.modpro.live = False
        bpy.ops.object.mode_set(mode='EDIT')
        return {'FINISHED'}


MOD_ITEMS = [
    ('BEVEL', "Bevel", "Chamfers/rounds the corners", 'MOD_BEVEL', 0),
    ('SUBSURF', "Subdivision", "Smooths by subdividing the mesh", 'MOD_SUBSURF', 1),
    ('SOLIDIFY', "Thickness", "Gives surfaces thickness", 'MOD_SOLIDIFY', 2),
    ('MIRROR', "Mirror", "Mirrors the part on the X axis", 'MOD_MIRROR', 3),
    ('ARRAY', "Array", "Repeats the part in a row", 'MOD_ARRAY', 4),
    ('BOOLEAN', "Boolean", "Cut or join with another object", 'MOD_BOOLEAN', 5),
    ('WEIGHTED_NORMAL', "Normals", "Weighted normals: clean hard-surface shading", 'MOD_NORMALEDIT', 6),
]


class MODPRO_OT_add_modifier(bpy.types.Operator):
    """Add a modifier with values tuned for modeling"""
    bl_idname = "modpro.add_modifier"
    bl_label = "Add Modifier"
    bl_options = {'REGISTER', 'UNDO'}

    type: EnumProperty(name="Type", items=MOD_ITEMS)

    @classmethod
    def description(cls, context, props):
        for it in MOD_ITEMS:
            if it[0] == props.type:
                return it[2]
        return ""

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type in {'MESH', 'CURVE'}

    def execute(self, context):
        obj = context.active_object
        if obj.type == 'CURVE' and self.type in {'BOOLEAN', 'WEIGHTED_NORMAL'}:
            self.report({'WARNING'}, "This modifier only works on meshes. Convert the curve first")
            return {'CANCELLED'}
        name = next(i[1] for i in MOD_ITEMS if i[0] == self.type)
        m = obj.modifiers.new(name, self.type)
        from .measure import real_unit, part_factor
        k = part_factor(obj) if real_unit(context.scene) else 1.0
        if self.type == 'BEVEL':
            m.width = 0.05 * k
            m.segments = 3
            m.limit_method = 'ANGLE'
            m.use_clamp_overlap = True
            m.harden_normals = obj.type == 'MESH'
        elif self.type == 'SUBSURF':
            m.levels = 2
            m.render_levels = 2
        elif self.type == 'SOLIDIFY':
            m.thickness = 0.05 * k
            m.use_even_offset = True
        elif self.type == 'MIRROR':
            m.use_clip = True
        elif self.type == 'ARRAY':
            m.count = 3
        elif self.type == 'BOOLEAN':
            m.operation = 'DIFFERENCE'
            others = [o for o in context.selected_objects if o != obj and o.type == 'MESH']
            if others:
                m.object = others[0]
                others[0].display_type = 'WIRE'
                others[0].hide_render = True
        elif self.type == 'WEIGHTED_NORMAL':
            m.keep_sharp = True
        return {'FINISHED'}


class MODPRO_OT_modifier_action(bpy.types.Operator):
    """Quick modifier actions"""
    bl_idname = "modpro.modifier_action"
    bl_label = "Modifier"
    bl_options = {'REGISTER', 'UNDO', 'INTERNAL'}

    name: StringProperty()
    action: EnumProperty(items=[
        ('APPLY', "Apply", "Apply the modifier to the mesh"),
        ('REMOVE', "Remove", "Remove the modifier"),
        ('UP', "Move Up", "Move up the stack"),
        ('DOWN', "Move Down", "Move down the stack"),
    ])

    @classmethod
    def description(cls, context, props):
        return {'APPLY': "Apply this modifier (and the ones above it, in order) to the mesh. Always works: history, "
                         "shared meshes, curves and shape keys are handled",
                'REMOVE': "Remove the modifier",
                'UP': "Move up the stack",
                'DOWN': "Move down the stack"}.get(props.action, "")

    def execute(self, context):
        obj = context.active_object
        m = obj.modifiers.get(self.name) if obj is not None and hasattr(obj, "modifiers") else None
        if not m:
            self.report({'WARNING'}, f"No modifier '{self.name}' on the active part" if obj is not None
                        else "Select a part first")
            return {'CANCELLED'}
        if self.action == 'REMOVE':
            obj.modifiers.remove(m)
        elif self.action == 'APPLY':
            from .applymods import apply_upto
            applied, _kept, notes = apply_upto(context, obj, m.name)
            msg = f"Applied {', '.join(applied)}" if applied else "Nothing applied"
            if notes:
                msg += " (" + ", ".join(notes) + ")"
            self.report({'INFO'}, msg)
        else:
            i = list(obj.modifiers).index(m)
            j = i - 1 if self.action == 'UP' else i + 1
            if 0 <= j < len(obj.modifiers):
                obj.modifiers.move(i, j)
        return {'FINISHED'}


class MODPRO_OT_make_tube(bpy.types.Operator):
    """Turn the curve into a tube (or turn the tube off)"""
    bl_idname = "modpro.make_tube"
    bl_label = "Tube"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'CURVE'

    def execute(self, context):
        from .shape import tube_guard
        obj = context.active_object
        cu = obj.data
        if cu.bevel_depth > 0:
            cu.bevel_depth = 0.0
        else:
            cu.bevel_mode = 'ROUND'
            cu.bevel_depth = default_tube_radius(obj)
            cu.bevel_resolution = max(cu.bevel_resolution, 4)
            cu.use_fill_caps = True
        msg = tube_guard(obj)
        if msg:
            self.report({'WARNING'}, msg)
        return {'FINISHED'}


def default_tube_radius(obj):
    """5 cm, but never more than 2% of the curve's size (a small curve got a fat sausage) nor less than 2 mm."""
    size = max(obj.dimensions) if obj.dimensions.length > 0 else 1.0
    return max(min(0.05, size * 0.02), 0.002)


class MODPRO_OT_curve_to_mesh(bpy.types.Operator):
    """Convert the curve (or tube) into an editable mesh"""
    bl_idname = "modpro.curve_to_mesh"
    bl_label = "Convert to Mesh"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'CURVE' and context.mode == 'OBJECT'

    def execute(self, context):
        obj = context.active_object
        obj.modpro.live = False
        obj.modpro.kind = 'NONE'
        bpy.ops.object.convert(target='MESH')
        return {'FINISHED'}


@guard_poll
class MODPRO_OT_shade(bpy.types.Operator):
    """Change the shading of the selected parts"""
    bl_idname = "modpro.shade"
    bl_label = "Shading"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=[('FLAT', "Flat", ""), ('SMOOTH', "Smooth", ""), ('AUTO', "Auto", "")])

    @classmethod
    def description(cls, context, props):
        return {'FLAT': "Flat shading (faceted)",
                'SMOOTH': "Smooth shading",
                'AUTO': "Smooth, but keeps corners sharp above 30°"}[props.mode]

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH' and context.mode == 'OBJECT'

    def execute(self, context):
        for o in context.selected_objects:
            if o.modpro.live:
                o.modpro.smooth = self.mode != 'FLAT'
        if self.mode == 'FLAT':
            bpy.ops.object.shade_flat()
        elif self.mode == 'SMOOTH':
            bpy.ops.object.shade_smooth()
        else:
            bpy.ops.object.shade_smooth_by_angle(angle=0.523599)
        return {'FINISHED'}


classes = (
    MODPRO_OT_add,
    MODPRO_OT_finalize,
    MODPRO_OT_edit_mesh,
    MODPRO_OT_add_modifier,
    MODPRO_OT_modifier_action,
    MODPRO_OT_make_tube,
    MODPRO_OT_curve_to_mesh,
    MODPRO_OT_shade,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


# ---------------------------------------------------------------------------
# Safe edit tools (no mouse drag)
# Blender's own buttons, when clicked in the sidebar, start moving with the
# mouse; if you click without moving (or cancel), the new faces end up at
# zero distance, one on top of the other, and the shading turns black.
# Here each tool applies a value right away and you adjust it in the corner panel (F9).
# ---------------------------------------------------------------------------

import bmesh
from bpy.props import FloatProperty, IntProperty, BoolProperty

MIN_AMOUNT = 1e-4


def _has_selection(context, kind):
    bm = bmesh.from_edit_mesh(context.active_object.data)
    if kind == 'FACE':
        return any(f.select for f in bm.faces)
    if kind == 'EDGE':
        return any(e.select for e in bm.edges)
    return any(v.select for v in bm.verts)


class ModProEditOp:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type == 'MESH' and context.mode == 'EDIT_MESH'


class MODPRO_OT_extrude(ModProEditOp, bpy.types.Operator):
    """Extrude what's selected: faces out from the surface, edges and vertices straight up (Z).
    The select mode decides: in Edge mode the edges are extruded, in Vertex mode the vertices"""
    bl_idname = "modpro.extrude"
    bl_label = "Extrude"

    amount: FloatProperty(name="Distance", default=0.25, subtype='DISTANCE', step=1, precision=3,
                          description="Positive pulls out, negative pushes in")
    individual: BoolProperty(name="Individual Faces", default=False,
                             description="Each face moves along its own normal")
    direction: EnumProperty(name="Direction", default='AUTO', items=[
        ('AUTO', "Auto", "Faces: out from the surface. Edges: straight up (Z), or out from the surface "
                         "when the edges stand upright"),
        ('NORMAL', "Normal", "Out from the surface"), ('X', "X", "World X"), ('Y', "Y", "World Y"),
        ('Z', "Z", "World Z")])

    @staticmethod
    def _element(context):
        """Faces, edges or vertices, from the select mode (and what is really selected)."""
        import bmesh
        o = context.active_object
        bm = bmesh.from_edit_mesh(o.data)
        vm, em, fm = context.tool_settings.mesh_select_mode
        has_f = any(f.select for f in bm.faces)
        has_e = any(e.select for e in bm.edges)
        if fm and not (vm or em):
            return 'FACE' if has_f else 'AUTO'
        if em and not (vm or fm):
            return 'EDGE' if has_e else 'AUTO'
        if vm and not (em or fm):
            # Vertex mode is Blender's default: a face (or edge) whose corners are all selected must extrude as
            # that face / edge, like Blender's and Maya's extrude, not as loose vertices with wire spikes.
            return 'AUTO' if (has_f or has_e) else 'VERT'
        return 'AUTO'                  # several modes on: faces first, then edges, then vertices

    def _auto_dir(self, context, elem):
        import bmesh
        o = context.active_object
        bm = bmesh.from_edit_mesh(o.data)
        if elem == 'FACE' or (elem == 'AUTO' and any(f.select for f in bm.faces)):
            return 'NORMAL'
        if elem == 'VERT':
            return 'Z'
        edges = [e for e in bm.edges if e.select]
        if not edges:
            return 'Z'
        mw = o.matrix_world.to_3x3()
        upright = 0
        for e in edges:
            d = mw @ (e.verts[1].co - e.verts[0].co)
            if d.length > 1e-9 and abs(d.normalized().z) > 0.7:
                upright += 1
        return 'NORMAL' if upright > len(edges) / 2 else 'Z'

    def execute(self, context):
        elem = self._element(context)
        d = self.direction if self.direction != 'AUTO' else self._auto_dir(context, elem)
        if abs(self.amount) < MIN_AMOUNT:
            self.report({'WARNING'}, "Zero distance would create overlapping faces; nothing was done")
            return {'CANCELLED'}
        if not _has_selection(context, 'VERT'):
            self.report({'WARNING'}, "Select something to extrude")
            return {'CANCELLED'}
        from . import tweak
        st = tweak.start(context, 'EXTRUDE', amount=self.amount, individual=self.individual, ext_dir=d,
                         ext_elem=elem)
        if st is not None and elem in {'EDGE', 'VERT'}:
            try:
                st.name = "Extrude " + ("Edges" if elem == 'EDGE' else "Vertices")
            except (AttributeError, TypeError):
                pass
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_inset(ModProEditOp, bpy.types.Operator):
    """Inset the selected faces. Negative depth pushes them in"""
    bl_idname = "modpro.inset"
    bl_label = "Inset"

    thickness: FloatProperty(name="Thickness", default=0.1, min=MIN_AMOUNT, subtype='DISTANCE',
                             step=1, precision=3)
    depth: FloatProperty(name="Depth", default=0.0, subtype='DISTANCE', step=1, precision=3,
                         description="Negative sinks the middle, positive raises it")
    individual: BoolProperty(name="Individual Faces", default=False)
    outset: BoolProperty(name="Outset", default=False)
    engine: EnumProperty(name="Engine", default='SMART', items=[
        ('SMART', "Smart Inset", "Never folds: every vertex keeps its own inner vertex, rounded corners stay "
                                 "rounded in proportion"),
        ('BLENDER', "Blender Inset", "Blender's own Inset (can overlap on dense or concave faces)")])

    def execute(self, context):
        if not _has_selection(context, 'FACE'):
            self.report({'WARNING'}, "Select faces to inset")
            return {'CANCELLED'}
        from . import tweak
        from . import smart_inset
        # the step stores its engine/mode: Spread for Smart (a step without data keeps Collapse), or Blender's
        st = tweak.start(context, 'INSET', thickness=self.thickness, depth=self.depth,
                         inset_individual=self.individual, outset=self.outset,
                         data=smart_inset.pack_options("blender" if self.engine == 'BLENDER' else "smart"))
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_bevel(ModProEditOp, bpy.types.Operator):
    """Chamfer/round the selected edges (or vertices)"""
    bl_idname = "modpro.bevel"
    bl_label = "Bevel"

    width: FloatProperty(name="Size", default=0.05, min=MIN_AMOUNT, subtype='DISTANCE',
                         step=1, precision=3)
    segments: IntProperty(name="Segments", default=3, min=1, max=100)
    profile: FloatProperty(name="Profile", default=0.5, min=0.0, max=1.0, subtype='FACTOR')
    vertices: BoolProperty(name="Vertices Only", default=False)

    def execute(self, context):
        if not self.properties.is_property_set("profile"):
            from .corners import bevel_profile
            self.profile = bevel_profile()
        if not _has_selection(context, 'EDGE' if not self.vertices else 'VERT'):
            self.report({'WARNING'}, "Select edges to bevel")
            return {'CANCELLED'}
        from . import tweak
        st = tweak.start(context, 'BEVEL', width=self.width, segments=self.segments, profile=self.profile,
                    vertices=self.vertices, bev_limit='SHAPE')
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_cleanup(ModProEditOp, bpy.types.Operator):
    """Fix overlapping/black faces: merge stacked vertices, delete zero-area faces and fix normals"""
    bl_idname = "modpro.cleanup"
    bl_label = "Clean Up Mesh"

    distance: FloatProperty(name="Merge Distance", default=1e-4, min=0.0, subtype='DISTANCE',
                            precision=5)

    def execute(self, context):
        from . import history
        before = len(context.active_object.data.vertices)
        st = history.add_step(context, 'CLEANUP', clean_dist=self.distance)
        return {'FINISHED'} if st else {'CANCELLED'}


edit_classes = (MODPRO_OT_extrude, MODPRO_OT_inset, MODPRO_OT_bevel, MODPRO_OT_cleanup)
classes = classes + edit_classes
