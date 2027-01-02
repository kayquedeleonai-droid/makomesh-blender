# Mako Mesh — Hard-surface tools: symmetry, cuts, deformers, grooves, radial array, finish
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Hard-surface tools: symmetry, cuts, deformers, panel grooves, radial array, finish."""

from math import radians

import bmesh
import bpy
from .editcheck import guard_poll
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Vector

from .operators import create_primitive, _object_mode
from .placement import selection_frame

AXES = [('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")]
AXIS_INDEX = {'X': 0, 'Y': 1, 'Z': 2}
MIRROR_NAME = "Mirror"
CUTTER_TAG = "modpro_cutter"


def _meshes(context):
    return [o for o in context.selected_objects if o.type == 'MESH'] or (
        [context.active_object] if context.active_object and context.active_object.type == 'MESH' else [])


def _need_mesh(context):
    o = context.active_object
    return o is not None and o.type == 'MESH'


def _need_object_mesh(context):
    return _need_mesh(context) and context.mode == 'OBJECT'


def _parent_keep(child, parent):
    mw = child.matrix_world.copy()
    child.parent = parent
    child.matrix_parent_inverse = parent.matrix_world.inverted()
    child.matrix_world = mw


# ---------------------------------------------------------------------------
# Symmetry
# ---------------------------------------------------------------------------

def find_mirror(obj):
    m = obj.modifiers.get(MIRROR_NAME)
    return m if m and m.type == 'MIRROR' else None


class MODPRO_OT_mirror(bpy.types.Operator):
    """Toggle symmetry on this axis (live, non-destructive mirror)"""
    bl_idname = "modpro.mirror"
    bl_label = "Symmetry"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Axis", items=AXES)

    @classmethod
    def poll(cls, context):
        return _need_mesh(context)

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        i = AXIS_INDEX[self.axis]
        active = context.active_object
        if ui.mirror_pivot == 'ACTIVE':
            targets = [o for o in _meshes(context) if o != active]
            if not targets:
                self.report({'WARNING'}, "Select the parts, then the center object last")
                return {'CANCELLED'}
            center = active
        else:
            targets = _meshes(context)
            center = None
            if ui.mirror_pivot == 'WORLD':
                center = world_mirror_center(context)
            if ui.mirror_pivot == 'CURSOR':
                center = bpy.data.objects.new("Mirror Center", None)
                center.empty_display_type = 'ARROWS'
                center.empty_display_size = 0.5
                context.collection.objects.link(center)
                center.matrix_world = context.scene.cursor.matrix

        for o in targets:
            m = find_mirror(o)
            if m is None:
                m = o.modifiers.new(MIRROR_NAME, 'MIRROR')
                m.use_axis[0] = False
                m.use_clip = True
                m.use_mirror_merge = True
                # mirror comes before bevel / subdivision so the finish stays continuous
                idx = len(o.modifiers) - 1
                first_finish = next((k for k, mm in enumerate(o.modifiers)
                                     if mm.type in {'BEVEL', 'SUBSURF', 'WEIGHTED_NORMAL'}), idx)
                if first_finish < idx:
                    o.modifiers.move(idx, first_finish)
            turn_on = not m.use_axis[i] or (center is not None and m.mirror_object != center)
            if center is not None:
                m.mirror_object = center
            m.use_axis[i] = turn_on
            m.use_bisect_axis[i] = turn_on and ui.mirror_bisect
            if turn_on and ui.mirror_bisect:
                # keep the side where the part is (most of it), so its shape is copied to the OTHER side —
                # never cut away the side you just modeled and copy the empty one
                m.use_bisect_flip_axis[i] = _mostly_negative(o, i, center)
            if not any(m.use_axis):
                o.modifiers.remove(m)
        return {'FINISHED'}


def _mostly_negative(o, axis, center=None):
    """True when the part's mesh lies mostly on the negative side of the mirror plane (its own origin, or the
    center object's axis): then the bisect must keep the negative side."""
    try:
        mw = o.matrix_world
        if center is not None:
            to_c = center.matrix_world.inverted() @ mw
        else:
            to_c = None
        neg = pos = 0.0
        for v in o.data.vertices:
            co = (to_c @ v.co) if to_c is not None else v.co
            d = co[axis]
            if d < 0:
                neg -= d
            else:
                pos += d
        return neg > pos * 1.0001
    except (AttributeError, ReferenceError, ValueError):
        return False


WORLD_CENTER = "Mako Mirror World"


def world_mirror_center(context):
    """One shared empty at the world origin, on the world axes (Mirror: World)."""
    c = bpy.data.objects.get(WORLD_CENTER)
    if c is None or c.type != 'EMPTY':
        c = bpy.data.objects.new(WORLD_CENTER, None)
        c.empty_display_type = 'ARROWS'
        c.empty_display_size = 0.5
        c.hide_render = True
    if context.scene not in c.users_scene:
        context.scene.collection.objects.link(c)
    c.parent = None
    c.matrix_world.identity()
    c.hide_set(True)
    return c


@guard_poll
class MODPRO_OT_symmetrize(bpy.types.Operator):
    """Copy one side of the mesh to the other"""
    bl_idname = "modpro.symmetrize"
    bl_label = "Symmetrize"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Axis", items=AXES)
    positive: BoolProperty(name="From + to -", default=True)

    @classmethod
    def description(cls, context, props):
        a = props.axis
        return f"Copy side {'+' if props.positive else '-'}{a} to side {'-' if props.positive else '+'}{a}"

    @classmethod
    def poll(cls, context):
        return _need_mesh(context)

    def execute(self, context):
        from . import history
        st = history.add_step(context, 'SYMMETRIZE', sym_axis=self.axis, sym_positive=self.positive)
        return {'FINISHED'} if st else {'CANCELLED'}


# ---------------------------------------------------------------------------
# Deformers
# ---------------------------------------------------------------------------

DEFORMS = [
    ('BEND', "Bend", "Bends the part (needs segments along its length)", 'MOD_SIMPLEDEFORM', 0),
    ('TAPER', "Taper", "Tapers one end of the part", 'MESH_CONE', 1),
    ('TWIST', "Twist", "Twists the part around the axis", 'FORCE_VORTEX', 2),
    ('STRETCH', "Stretch", "Stretches or squashes while keeping volume", 'EMPTY_SINGLE_ARROW', 3),
]


class MODPRO_OT_deform(bpy.types.Operator):
    """Add a simple deformer"""
    bl_idname = "modpro.deform"
    bl_label = "Deform"
    bl_options = {'REGISTER', 'UNDO'}

    method: EnumProperty(name="Method", items=DEFORMS)

    @classmethod
    def description(cls, context, props):
        return next(d[2] for d in DEFORMS if d[0] == props.method)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type in {'MESH', 'CURVE'}

    def execute(self, context):
        obj = context.active_object
        name = next(d[1] for d in DEFORMS if d[0] == self.method)
        m = obj.modifiers.new(name, 'SIMPLE_DEFORM')
        m.deform_method = self.method
        m.deform_axis = 'Z'
        if self.method in {'BEND', 'TWIST'}:
            m.angle = radians(45)
        else:
            m.factor = 0.5 if self.method == 'TAPER' else 0.2
        if self.method in {'BEND', 'TWIST'} and obj.type == 'MESH' and len(obj.data.vertices) < 64:
            self.report({'INFO'}, "Tip: add more segments to the part for a smooth bend")
        return {'FINISHED'}


class MODPRO_OT_lattice(bpy.types.Operator):
    """Create a cage (lattice) around the part: move its points to deform"""
    bl_idname = "modpro.lattice"
    bl_label = "Cage"
    bl_options = {'REGISTER', 'UNDO'}

    resolution: IntProperty(name="Points", default=3, min=2, max=16)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type in {'MESH', 'CURVE'} and context.mode == 'OBJECT'

    def execute(self, context):
        obj = context.active_object
        bb = [Vector(c) for c in obj.bound_box]
        lo = Vector((min(v.x for v in bb), min(v.y for v in bb), min(v.z for v in bb)))
        hi = Vector((max(v.x for v in bb), max(v.y for v in bb), max(v.z for v in bb)))
        size = hi - lo
        biggest = max(size) or 1.0
        size = Vector([max(c, biggest * 0.02) * 1.02 for c in size])
        center = (lo + hi) / 2

        lat = bpy.data.lattices.new("Cage")
        lat.points_u = lat.points_v = lat.points_w = self.resolution
        lat.interpolation_type_u = lat.interpolation_type_v = lat.interpolation_type_w = 'KEY_BSPLINE'
        lob = bpy.data.objects.new(f"Cage {obj.name}", lat)
        context.collection.objects.link(lob)
        lob.matrix_world = obj.matrix_world @ Matrix.Translation(center) @ Matrix.Diagonal(size).to_4x4()
        _parent_keep(lob, obj)

        m = obj.modifiers.new("Cage", 'LATTICE')
        m.object = lob

        for o in context.selected_objects:
            o.select_set(False)
        lob.select_set(True)
        context.view_layer.objects.active = lob
        bpy.ops.object.mode_set(mode='EDIT')
        self.report({'INFO'}, "Move the cage points · Tab to exit")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Boolean cuts
# ---------------------------------------------------------------------------

CUTTERS = [
    ('CUBE', "Box", 'MESH_CUBE'),
    ('CYLINDER', "Cylinder", 'MESH_CYLINDER'),
    ('SLOT', "Slot", 'MESH_CAPSULE'),
    ('SPHERE', "Sphere", 'MESH_UVSPHERE'),
]


SEAM_PREFIX = "Seam · "
SEAM_BEVEL = "Seam Bevel"
SEAM_ATTR = "modpro_seam"


def seam_info(m):
    """(cutter, operation) of a seam cut modifier, else None."""
    if m.type != 'NODES' or m.node_group is None or not m.node_group.get("modpro_seam"):
        return None
    info = m.node_group.nodes.get("Cutter")
    boo = m.node_group.nodes.get("Boolean")
    if info is None or boo is None:
        return None
    c = info.inputs["Object"].default_value
    if c is not None and c.get("mk_twin"):              # a settled cut reads a stand-in (cutpass.py): the cutter itself is noted
        c = m.node_group.get("mk_cutter")
    return c, boo.operation


def cut_mods(target):
    """[(modifier, cutter, operation)] for plain boolean cuts and seam cuts."""
    out = []
    for m in target.modifiers:
        if m.type == 'BOOLEAN' and m.operand_type == 'OBJECT' and m.object is not None:
            out.append((m, m.object, m.operation))
        else:
            si = seam_info(m)
            if si is not None and si[0] is not None:
                out.append((m, si[0], si[1]))
    return out


def _seam_group(cutter, operation):
    g = bpy.data.node_groups.new(f"Mako Seam {cutter.name if cutter else ''}", 'GeometryNodeTree')
    g["modpro_seam"] = True
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    n = g.nodes
    gi = n.new('NodeGroupInput')
    go = n.new('NodeGroupOutput')
    info = n.new('GeometryNodeObjectInfo')
    info.name = "Cutter"
    info.transform_space = 'RELATIVE'
    info.inputs["Object"].default_value = cutter
    boo = n.new('GeometryNodeMeshBoolean')
    boo.name = "Boolean"
    boo.operation = operation
    boo.solver = 'EXACT'
    old = n.new('GeometryNodeInputNamedAttribute')
    old.data_type = 'FLOAT'
    old.inputs["Name"].default_value = SEAM_ATTR
    mx = n.new('ShaderNodeMath')
    mx.operation = 'MAXIMUM'
    store = n.new('GeometryNodeStoreNamedAttribute')
    store.data_type = 'FLOAT'
    store.domain = 'EDGE'
    store.inputs["Name"].default_value = SEAM_ATTR
    L = g.links.new
    # part and cutter mirrored one against the other: the cutter arrives inside out, and the cut would do nothing
    det = n.new('FunctionNodeMatrixDeterminant')
    neg = n.new('FunctionNodeCompare')
    neg.data_type, neg.operation = 'FLOAT', 'LESS_THAN'
    flip = n.new('GeometryNodeFlipFaces')
    L(info.outputs["Transform"], det.inputs[0])
    L(det.outputs[0], neg.inputs[0])
    flip.name = "Placed"
    neg.name = "Mirrored"
    L(info.outputs["Geometry"], flip.inputs["Mesh"])
    L(neg.outputs[0], flip.inputs["Selection"])
    if operation == 'DIFFERENCE':
        L(gi.outputs[0], boo.inputs[0])                 # Mesh 1
        L(flip.outputs[0], boo.inputs[1])               # Mesh 2
    else:                                               # union / intersect: one multi-input socket
        L(gi.outputs[0], boo.inputs[1])
        L(flip.outputs[0], boo.inputs[1])
    L(boo.outputs["Mesh"], store.inputs["Geometry"])
    L(old.outputs["Attribute"], mx.inputs[0])
    L(boo.outputs["Intersecting Edges"], mx.inputs[1])
    L(mx.outputs[0], store.inputs["Value"])
    L(store.outputs[0], go.inputs[0])
    return g


def is_round(m):
    """The Bevel that rounds the rim of the cut just before it (cutsteps.set_round)."""
    return m.type == 'BEVEL' and m.edge_weight == "mk_round"


def cut_operation(m):
    return m.operation if m.type == 'BOOLEAN' else seam_info(m)[1]


def mark_rim(g, name):
    """The node cut also writes the edges where it meets the part into an attribute of its own."""
    g["modpro_round"] = True
    n, L = g.nodes, g.links.new
    out = next(x for x in n if x.bl_idname == 'NodeGroupOutput')
    st = n.new('GeometryNodeStoreNamedAttribute')
    st.data_type, st.domain = 'FLOAT', 'EDGE'
    st.inputs["Name"].default_value = name
    L(out.inputs[0].links[0].from_socket, st.inputs["Geometry"])
    L(n["Boolean"].outputs["Intersecting Edges"], next(s for s in st.inputs if s.name == "Value" and s.enabled))
    L(st.outputs[0], out.inputs[0])


def to_node_cut(target, m, cutter):
    """A plain Boolean cut as its node version: same name, place, solver and switches."""
    idx = list(target.modifiers).index(m)
    keep = (m.name, m.show_viewport, m.show_render)
    op, solver = m.operation, m.solver
    target.modifiers.remove(m)
    m = _seam_mod(target, cutter, op, keep[0])
    m.show_viewport, m.show_render = keep[1:]
    boo = m.node_group.nodes["Boolean"]
    if solver in {i.identifier for i in boo.bl_rna.properties["solver"].enum_items}:
        boo.solver = solver
    set_boolean_flags(m, target, cutter)
    mats = target.data.materials
    if len(mats) and mats[0] is not None and cutter.type == 'MESH' and not any(cutter.data.materials):
        cutter.data.materials.clear()
        cutter.data.materials.append(mats[0])     # the walls keep the part's material (nodes join the slots of both)
    target.modifiers.move(len(target.modifiers) - 1, idx)
    return m


def _place_cut(target, m):
    """Cuts go first in the stack, in the order they were made (before the Seam Bevel and the rest)."""
    idx = list(target.modifiers).index(m)
    cuts = {x for x, _c, _o in cut_mods(target)} | {x for x in target.modifiers if is_round(x) or
                                                    x.type == 'NODES' and x.node_group is not None and x.node_group.get("mk_pass")}
    first = next((k for k, mm in enumerate(target.modifiers) if mm not in cuts and mm.name != SHADE_CAP), idx)
    if first < idx:
        target.modifiers.move(idx, first)


def ensure_seam_bevel(target, context=None):
    bev = target.modifiers.get(SEAM_BEVEL)
    if bev is None:
        bev = target.modifiers.new(SEAM_BEVEL, 'BEVEL')
        from .measure import real_unit, part_factor
        ctx = context or bpy.context
        k = part_factor(target) if real_unit(ctx.scene) else max(min(target.dimensions) / 2, 0.05)
        bev.width = 0.06 * k
        bev.segments = 6
        bev.limit_method = 'WEIGHT'
        bev.edge_weight = SEAM_ATTR
        bev.use_clamp_overlap = True
        from .corners import setup_bevel
        setup_bevel(bev)
        bev.harden_normals = False
    # right after the last cut
    cuts = [x for x, _c, _o in cut_mods(target)]
    idx = list(target.modifiers).index(bev)
    last = max((list(target.modifiers).index(x) for x in cuts), default=-1)
    want = last + 1 if last < idx else last
    if want != idx:
        target.modifiers.move(idx, want)
    return bev


def _seam_mod(target, cutter, operation, name=None):
    m = target.modifiers.new(name or f"{SEAM_PREFIX}{cutter.name}", 'NODES')
    m.node_group = _seam_group(cutter, operation)
    return m


def _is_closed(obj):
    """Every edge has exactly two faces: the mesh is a closed solid (what the Manifold solver needs)."""
    if obj is None or obj.type != 'MESH' or not len(obj.data.polygons):
        return False
    me = obj.data
    import numpy as np
    loops = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("edge_index", loops)
    per_edge = np.bincount(loops, minlength=len(me.edges))
    return bool(len(per_edge)) and bool((per_edge == 2).all())


_GENERATIVE = {'ARRAY', 'MIRROR', 'SCREW', 'SOLIDIFY', 'BOOLEAN', 'NODES', 'WELD', 'SKIN', 'REMESH', 'MULTIRES',
               'SUBSURF', 'BEVEL', 'DECIMATE', 'EDGE_SPLIT', 'TRIANGULATE', 'WIREFRAME', 'MASK', 'BUILD'}


def _shell_count(me, cap=60000):
    """Connected pieces of a mesh (vertex islands); cap+1 = too big to count cheaply."""
    nv = len(me.vertices)
    if nv > cap:
        return cap + 1
    parent = list(range(nv))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for e in me.edges:
        a, b = find(e.vertices[0]), find(e.vertices[1])
        if a != b:
            parent[a] = b
    return len({find(i) for i in range(nv)})


def needs_self(cutter):
    """The cutter can overlap itself: Exact must run with Self Intersection, or it erases the whole part (found in the
    boolean torture test: a mirrored cutter, an array of cuts closer than their size, two joined cutters → 0 faces).
    True when the cutter has a modifier that makes copies / new geometry, or its mesh has several pieces or isn't a
    closed solid."""
    if cutter is None or cutter.type != 'MESH':
        return False
    if any(m.type in _GENERATIVE and m.show_viewport for m in cutter.modifiers):
        return True
    me = cutter.data
    if not len(me.polygons):
        return False
    return _shell_count(me) > 1 or not _is_closed(cutter)


def set_boolean_flags(m, target, cutter):
    """Self Intersection when the cutter can overlap itself, Hole Tolerant when the part is open (Exact only)."""
    me_self = needs_self(cutter)
    hole = target is not None and target.type == 'MESH' and len(target.data.polygons) and not _is_closed(target)
    if m.type == 'BOOLEAN':
        if me_self and m.solver == 'MANIFOLD':
            m.solver = 'EXACT'
        if hasattr(m, "use_self") and m.use_self != me_self:
            m.use_self = me_self
        if hasattr(m, "use_hole_tolerant") and m.use_hole_tolerant != bool(hole):
            m.use_hole_tolerant = bool(hole)
        return
    g = m.node_group if m.type == 'NODES' else None
    boo = g.nodes.get("Boolean") if g is not None else None
    if boo is not None:
        for name, val in (("Self Intersection", me_self), ("Hole Tolerant", bool(hole))):
            sock = boo.inputs.get(name)
            if sock is not None and sock.default_value != val:
                sock.default_value = val


def refresh_flags_of(cutter):
    """After a tool gives a cutter copies (array / mirror / radial): update every cut that uses it."""
    for o in bpy.data.objects:
        if o.type != 'MESH' or o is cutter:
            continue
        for m, c, _op in cut_mods(o):
            if c is cutter:
                set_boolean_flags(m, o, cutter)


def best_solver(target, cutter):
    """'EXACT' by default. Preferences → Fast booleans uses 'MANIFOLD' when Blender has it and both meshes are
    closed: 2-8x faster in the robot-arm stress test, but on curved parts (a hatch on a cylinder) it left long
    sliver faces that Exact doesn't, so it is opt-in."""
    try:
        fast = bpy.context.preferences.addons[__package__].preferences.fast_booleans
    except (KeyError, AttributeError):
        fast = False
    items = {i.identifier for i in bpy.types.BooleanModifier.bl_rna.properties["solver"].enum_items}
    if fast and "MANIFOLD" in items and _is_closed(target) and _is_closed(cutter) and not needs_self(cutter):
        return 'MANIFOLD'
    return 'EXACT'


# ---------------------------------------------------------------------------- clean shading
# Cuts on a curved, smooth-shaded part leave long thin faces, and smooth shading turns them into dark shards (found
# in the robot-arm stress test: a hatch on a cylinder). The fix pros use: shade the cut surface with the normals
# the part had before the cut. "MP Shade Capture" (first in the stack) stores those normals per face corner; the
# cuts carry them onto the faces they make from the part; "MP Shade Restore" (last) sets them as custom normals.
# Faces that come from a cutter (the walls of a hole) have none stored and keep their own normals.
SHADE_ATTR = "mp_srf_n"
SHADE_AT = "mk_shade_at"
SHADE_CAP, SHADE_RES = "MP Shade Capture", "MP Shade Restore"


def _shade_groups():
    def old(name):
        """The group of that name, empty and ready to be built (again, when an older version made it)."""
        g = bpy.data.node_groups.get(name)
        if g is not None and g.get("mako_v") == 4:
            return g, False
        if g is None:
            g = bpy.data.node_groups.new(name, 'GeometryNodeTree')
            g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
            g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
        g.nodes.clear()
        g["mako_v"] = 4
        return g, True
    cap, todo = old(SHADE_CAP)
    if todo:
        N, L = cap.nodes, cap.links
        gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
        st = N.new('GeometryNodeStoreNamedAttribute')
        st.data_type = 'FLOAT_VECTOR'
        st.domain = 'CORNER'
        st.inputs["Name"].default_value = SHADE_ATTR
        nrm = N.new('GeometryNodeInputNormal')
        L.new(gi.outputs[0], st.inputs["Geometry"])
        L.new(nrm.outputs[0], st.inputs["Value"])
        at = N.new('GeometryNodeStoreNamedAttribute')       # and where it was: Symmetry moves the copy, not this
        at.data_type, at.domain = 'FLOAT_VECTOR', 'CORNER'
        at.inputs["Name"].default_value = SHADE_AT
        L.new(st.outputs[0], at.inputs["Geometry"])
        L.new(N.new('GeometryNodeInputPosition').outputs[0], at.inputs["Value"])
        L.new(at.outputs[0], go.inputs[0])
    res, todo = old(SHADE_RES)
    if todo:
        N, L = res.nodes, res.links
        gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
        att = N.new('GeometryNodeInputNamedAttribute')
        att.data_type = 'FLOAT_VECTOR'
        att.inputs["Name"].default_value = SHADE_ATTR
        ln = N.new('ShaderNodeVectorMath'); ln.operation = 'LENGTH'
        L.new(att.outputs["Attribute"], ln.inputs[0])
        has = N.new('ShaderNodeMath'); has.operation = 'GREATER_THAN'
        L.new(ln.outputs["Value"], has.inputs[0]); has.inputs[1].default_value = 0.5
        nrm = N.new('GeometryNodeInputNormal')
        unit = N.new('ShaderNodeVectorMath'); unit.operation = 'NORMALIZE'
        L.new(att.outputs["Attribute"], unit.inputs[0])
        sw = N.new('GeometryNodeSwitch'); sw.input_type = 'VECTOR'
        L.new(has.outputs[0], sw.inputs["Switch"])
        L.new(nrm.outputs[0], sw.inputs["False"])

        # a face that Symmetry copied has the normals of its twin: they are mirrored along the way it was moved
        def vec(op, a, b=None, **val):
            m = N.new('ShaderNodeVectorMath'); m.operation = op
            L.new(a, m.inputs[0])
            if b is not None:
                L.new(b, m.inputs[1])
            return m
        was = N.new('GeometryNodeInputNamedAttribute'); was.data_type = 'FLOAT_VECTOR'
        was.inputs["Name"].default_value = SHADE_AT
        gone = vec('SUBTRACT', N.new('GeometryNodeInputPosition').outputs[0], was.outputs["Attribute"])
        turned = vec('REFLECT', unit.outputs["Vector"], vec('NORMALIZE', gone.outputs[0]).outputs[0])
        flat = N.new('GeometryNodeFieldOnDomain')
        flat.data_type, flat.domain = 'FLOAT_VECTOR', 'FACE'
        L.new(nrm.outputs[0], next(x for x in flat.inputs if x.enabled))
        true = next(x for x in flat.outputs if x.enabled)
        gain = N.new('ShaderNodeMath'); gain.operation = 'SUBTRACT'
        L.new(vec('DOT_PRODUCT', turned.outputs[0], true).outputs["Value"], gain.inputs[0])
        L.new(vec('DOT_PRODUCT', unit.outputs["Vector"], true).outputs["Value"], gain.inputs[1])
        fits = N.new('ShaderNodeMath'); fits.operation = 'GREATER_THAN'
        L.new(gain.outputs[0], fits.inputs[0]); fits.inputs[1].default_value = -0.02
        moved = N.new('ShaderNodeMath'); moved.operation = 'GREATER_THAN'
        L.new(vec('LENGTH', gone.outputs[0]).outputs["Value"], moved.inputs[0]); moved.inputs[1].default_value = 2e-5
        both = N.new('ShaderNodeMath'); both.operation = 'MULTIPLY'
        L.new(fits.outputs[0], both.inputs[0]); L.new(moved.outputs[0], both.inputs[1])
        side = N.new('GeometryNodeSwitch'); side.input_type = 'VECTOR'
        L.new(both.outputs[0], side.inputs["Switch"])
        L.new(unit.outputs["Vector"], side.inputs["False"])
        L.new(turned.outputs[0], side.inputs["True"])
        L.new(side.outputs[0], sw.inputs["True"])
        sm = N.new('GeometryNodeSetMeshNormal')
        sm.mode = 'FREE'
        sm.domain = 'CORNER'
        L.new(gi.outputs[0], sm.inputs["Mesh"])
        L.new(sw.outputs[0], sm.inputs["Custom Normal"])
        L.new(sm.outputs[0], go.inputs[0])
    return cap, res


def _curved(obj):
    """Smooth-shaded faces that aren't all flat: the case where cuts spoil the shading."""
    me = obj.data
    if not any(p.use_smooth for p in me.polygons):
        return False
    n0 = None
    for p in me.polygons:
        if n0 is None:
            n0 = p.normal.copy()
        elif abs(p.normal.dot(n0)) < 0.999 and p.use_smooth:
            return True
    return False


def ensure_clean_shading(target):
    """Keep the part's surface shading clean around its cuts (curved parts only). Idempotent: keeps the capture
    first and the restore last in the modifier stack."""
    if target is None or target.type != 'MESH':
        return
    try:
        if not _curved(target):
            return
        cap_g, res_g = _shade_groups()
    except (RuntimeError, KeyError, AttributeError, TypeError):
        return            # an older Blender without free custom normals in nodes: leave the part as it is
    cap = target.modifiers.get(SHADE_CAP)
    if cap is None:
        cap = target.modifiers.new(SHADE_CAP, 'NODES')
        cap.node_group = cap_g
        cap.show_expanded = False
    if target.modifiers.find(SHADE_CAP) != 0:
        target.modifiers.move(target.modifiers.find(SHADE_CAP), 0)
    res = target.modifiers.get(SHADE_RES)
    if res is None:
        res = target.modifiers.new(SHADE_RES, 'NODES')
        res.node_group = res_g
        res.show_expanded = False
    last = len(target.modifiers) - 1
    if target.modifiers.find(SHADE_RES) != last:
        target.modifiers.move(target.modifiers.find(SHADE_RES), last)


def refresh_solver(target, cutter):
    """Pick the solver again once the cutter has its geometry (tools that fill the cutter after adding the cut)."""
    for m in target.modifiers:
        if m.type == 'BOOLEAN' and m.object is cutter:
            want = best_solver(target, cutter)
            if m.solver != want:
                m.solver = want
            set_boolean_flags(m, target, cutter)
        elif m.type == 'NODES' and (seam_info(m) or (None,))[0] is cutter:
            set_boolean_flags(m, target, cutter)


_cut_warnings = []


def _closed_mesh(me):
    import numpy as np
    if not len(me.polygons):
        return False
    loops = np.empty(len(me.loops), dtype=np.int32)
    me.loops.foreach_get("edge_index", loops)
    per_edge = np.bincount(loops, minlength=len(me.edges))
    return bool((per_edge == 2).all())


def cut_result_ok(target):
    """(ok, message) for the evaluated result of a part's cuts: empty, or open / non-manifold while the base is
    closed, means the boolean went wrong."""
    try:
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        oe = target.evaluated_get(dg)
        me = oe.to_mesh()
    except (RuntimeError, ReferenceError):
        return True, ""
    try:
        if not len(me.polygons):
            return False, f"the cut erased '{target.name}' completely"
        if _is_closed(target) and not _closed_mesh(me):
            return False, f"the cut left '{target.name}' open / non-manifold (cutter touching a face or an edge?)"
        return True, ""
    finally:
        oe.to_mesh_clear()


def _manifold_rescue(target):
    """The newest Exact cut left a closed part non-manifold (a cutter tangent to a face, an edge exactly on an edge:
    Exact keeps the touching parts joined by an edge with 4 faces). The Manifold solver splits them: try it on that
    cut, keep it if the result is closed, else put Exact back. True when it helped."""
    items = {i.identifier for i in bpy.types.BooleanModifier.bl_rna.properties["solver"].enum_items}
    cuts = [(m, c) for m, c, _o in cut_mods(target) if m.type == 'BOOLEAN']
    if "MANIFOLD" not in items or not cuts:
        return False
    m, c = cuts[-1]
    if m.solver != 'EXACT' or not _is_closed(target) or not _is_closed(c) or needs_self(c):
        return False
    m.solver = 'MANIFOLD'
    ok, _why = cut_result_ok(target)
    if not ok:
        m.solver = 'EXACT'
    return ok


def flush_cut_warnings(op, target=None):
    """Report what the boolean guards found, before (non-manifold part) and after (bad result). Returns the
    messages."""
    msgs = list(dict.fromkeys(_cut_warnings))
    _cut_warnings.clear()
    if target is not None and target.type == 'MESH':
        ok, why = cut_result_ok(target)
        if not ok and "open" in why and _manifold_rescue(target):
            ok, why = True, ""
            if op is not None:
                op.report({'INFO'}, "Boolean: the cutter touches the part along an edge or a face, so this cut uses "
                                    "the Manifold solver (Exact left the result non-manifold there)")
        if not ok:
            msgs.append(why)
    if msgs and op is not None:
        op.report({'WARNING'}, "Boolean: " + "; ".join(msgs))
    return msgs


def _add_boolean(target, cutter, operation):
    if target.type == 'MESH' and len(target.data.polygons) and not _is_closed(target):
        _cut_warnings.append(f"'{target.name}' is not a closed solid (open or non-manifold edges): the cut may "
                             f"fail or erase parts. Run Check Mesh first")
    if target.get("modpro_seam"):
        m = _seam_mod(target, cutter, operation)
        set_boolean_flags(m, target, cutter)
        _place_cut(target, m)
        ensure_seam_bevel(target)
        ensure_clean_shading(target)
        return m
    m = target.modifiers.new(f"Cut {cutter.name}", 'BOOLEAN')
    m.object = cutter
    m.operation = operation
    m.solver = best_solver(target, cutter)
    set_boolean_flags(m, target, cutter)
    _place_cut(target, m)
    ensure_clean_shading(target)
    return m


def set_seam(target, on):
    """Turn every cut of the part into a seam cut (rounded seam) or back to a plain boolean."""
    if on:
        target["modpro_seam"] = True
        for m, cutter, op in list(cut_mods(target)):
            if m.type != 'BOOLEAN':
                continue
            idx = list(target.modifiers).index(m)
            show = (m.show_viewport, m.show_render)
            name = m.name
            target.modifiers.remove(m)
            sm = _seam_mod(target, cutter, op, f"{SEAM_PREFIX}{cutter.name}")
            set_boolean_flags(sm, target, cutter)
            sm.show_viewport, sm.show_render = show
            target.modifiers.move(len(target.modifiers) - 1, idx)
        ensure_seam_bevel(target)
        return
    if "modpro_seam" in target:
        del target["modpro_seam"]
    for m, cutter, op in list(cut_mods(target)):
        if m.type != 'NODES' or m.node_group.get("modpro_stencil") or m.node_group.get("modpro_round"):
            continue
        idx = list(target.modifiers).index(m)
        show = (m.show_viewport, m.show_render)
        group = m.node_group
        target.modifiers.remove(m)
        if group is not None and group.users == 0:
            bpy.data.node_groups.remove(group)
        b = target.modifiers.new(f"Cut {cutter.name}", 'BOOLEAN')
        b.object = cutter
        b.operation = op
        b.solver = best_solver(target, cutter)
        set_boolean_flags(b, target, cutter)
        b.show_viewport, b.show_render = show
        target.modifiers.move(len(target.modifiers) - 1, idx)
    bev = target.modifiers.get(SEAM_BEVEL)
    if bev is not None:
        target.modifiers.remove(bev)


# ---------------------------------------------------------------------------- cuts in Edit Mode
# Blender does not run a Boolean modifier in Edit Mode: the part looks whole there, and what you model in the area a
# cut removes vanishes when you leave Edit Mode. Geometry nodes do run there, so while a part is being edited each live
# cut gets a temporary node twin right after it. The cuts themselves are never touched, and the twins go away when Edit
# Mode ends, before a save, and after undo or load.
EDIT_KEY = "modpro_cuts_edit"     # on the part: 1 always, 0 never, missing = when it is light enough
EDIT_TWIN = "Mako Edit Cut"
EDIT_COST = 6000                  # faces x cuts: past this every move of a vertex starts to lag


def _twin(m):
    return m.type == 'NODES' and m.node_group is not None and bool(m.node_group.get("modpro_edit_twin"))


def drop_edit_cuts(obj):
    """Remove the temporary twins of a part (and their node groups)."""
    for m in [m for m in obj.modifiers if _twin(m)]:
        g = m.node_group
        obj.modifiers.remove(m)
        if g.users == 0:
            bpy.data.node_groups.remove(g)


def _hidden_cuts(obj):
    return [m for m in obj.modifiers if m.type == 'BOOLEAN' and m.operand_type == 'OBJECT' and m.object is not None
            and m.object.type == 'MESH' and m.show_viewport]


def add_edit_cuts(obj):
    """Give every live Boolean cut of the part its twin. Returns how many were made."""
    drop_edit_cuts(obj)
    cuts = _hidden_cuts(obj)
    active = obj.modifiers.active
    for m in cuts:
        t = obj.modifiers.new(EDIT_TWIN, 'NODES')
        g = t.node_group = _seam_group(m.object, m.operation)
        del g["modpro_seam"]                     # not one of the part's cuts: every tool must pass it by
        g["modpro_edit_twin"] = True
        boo = g.nodes["Boolean"]
        if m.solver in {i.identifier for i in boo.bl_rna.properties["solver"].enum_items}:
            boo.solver = m.solver
        for name, val in (("Self Intersection", m.use_self), ("Hole Tolerant", m.use_hole_tolerant)):
            if boo.inputs.get(name) is not None:
                boo.inputs[name].default_value = val
        t.show_render = False
        t.show_in_editmode = True
        t.show_on_cage = False
        t.show_expanded = False
        obj.modifiers.move(len(obj.modifiers) - 1, list(obj.modifiers).index(m) + 1)
    if active is not None:
        obj.modifiers.active = active
    return len(cuts)


def _wants_edit_cuts(obj):
    cuts = _hidden_cuts(obj)
    how = obj.get(EDIT_KEY)
    return bool(cuts) and obj.library is None and (how == 1 or (how is None and len(obj.data.polygons) * len(cuts) <= EDIT_COST))


_twinned = set()          # names of the parts that have twins now


def _edit_cuts_sync():
    editing = {o.name for o in getattr(bpy.context, "objects_in_mode", None) or () if o.type == 'MESH' and o.mode == 'EDIT'}
    for n in list(_twinned - editing):
        o = bpy.data.objects.get(n)
        if o is not None:
            drop_edit_cuts(o)
        _twinned.discard(n)
    for n in editing:
        o = bpy.data.objects[n]
        have = sum(_twin(m) for m in o.modifiers)
        want = len(_hidden_cuts(o)) if _wants_edit_cuts(o) else 0
        if have != want:
            add_edit_cuts(o) if want else drop_edit_cuts(o)
        if want:
            _twinned.add(n)
    return None


@bpy.app.handlers.persistent
def _on_depsgraph_cuts(scene, depsgraph=None):
    if bpy.app.timers.is_registered(_edit_cuts_sync):
        return
    o = getattr(bpy.context, "edit_object", None)
    if _twinned and (o is None or o.name not in _twinned) or o is not None and o.type == 'MESH' and \
            o.name not in _twinned and any(_wants_edit_cuts(x) for x in bpy.context.objects_in_mode if x.type == 'MESH'):
        bpy.app.timers.register(_edit_cuts_sync, first_interval=0.0)


@bpy.app.handlers.persistent
def _drop_all_edit_cuts(*_args):
    """Before a save, and after undo / redo / load (those states can hold twins)."""
    for o in bpy.data.objects:
        if o.type == 'MESH' and any(_twin(m) for m in o.modifiers):
            drop_edit_cuts(o)
    _twinned.clear()


class MODPRO_OT_cuts_in_edit(bpy.types.Operator):
    """Show the live cuts of this part in Edit Mode too, so you see what they remove while you model. On by itself for
    light parts; turn it off when editing gets slow, or on for a heavy part"""
    bl_idname = "modpro.cuts_in_edit"
    bl_label = "Cuts in Edit"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None

    def execute(self, context):
        t = context.active_object
        if t.get(CUTTER_TAG) is not None and t.parent:
            t = t.parent
        if not _hidden_cuts(t):
            self.report({'INFO'}, "This part has no live cuts that Edit Mode hides")
            return {'CANCELLED'}
        on = not _wants_edit_cuts(t)
        t[EDIT_KEY] = int(on)
        _edit_cuts_sync()
        self.report({'INFO'}, "Cuts show in Edit Mode" if on else "Cuts are hidden in Edit Mode")
        return {'FINISHED'}


def _style_cutter(cutter, target):
    cutter.display_type = 'WIRE'
    cutter.hide_render = True
    cutter.visible_shadow = False
    cutter[CUTTER_TAG] = target.name
    _parent_keep(cutter, target)


def cutters_of(target):
    return [c for _m, c, _o in cut_mods(target) if c.get(CUTTER_TAG) is not None]


def _duplicate_part(context, target, suffix):
    dup = target.copy()
    dup.data = target.data.copy()
    dup.name = f"{target.name} {suffix}"
    for coll in target.users_collection:
        coll.objects.link(dup)
    # the piece does not inherit the "outside" cuts: it keeps only what matters
    for m, _c, _o in cut_mods(dup):
        dup.modifiers.remove(m)
    bev = dup.modifiers.get(SEAM_BEVEL)
    if bev is not None:
        dup.modifiers.remove(bev)
    if "modpro_seam" in dup:
        del dup["modpro_seam"]
    return dup


def apply_cut_mode(context, target, cutter, mode, gap=0.02):
    """Cut / Union / Intersect, or Slice (two parts) or Panel (hole + panel with a gap)."""
    _cut_warnings.clear()
    from . import pivotarray
    pivotarray.mend(cutter, target)           # a ring around the part it is about to cut
    if mode in {'DIFFERENCE', 'UNION', 'INTERSECT'}:
        _add_boolean(target, cutter, mode)
        return None
    _add_boolean(target, cutter, 'DIFFERENCE')
    if mode == 'SLICE':
        piece = _duplicate_part(context, target, "Slice")
        _add_boolean(piece, cutter, 'INTERSECT')
        return piece
    # PANEL: a second cutter, smaller by the gap, parented to the main one
    from .props import sync_panel_cutters
    inner = bpy.data.objects.new(f"{cutter.name} Panel", bpy.data.meshes.new(f"{cutter.name} Panel"))
    for coll in cutter.users_collection:
        coll.objects.link(inner)
    inner.parent = cutter
    inner.matrix_parent_inverse = Matrix.Identity(4)
    inner["modpro_gap"] = gap
    inner.display_type = 'WIRE'
    inner.hide_render = True
    inner.hide_set(True)
    sync_panel_cutters(cutter)
    piece = _duplicate_part(context, target, "Panel")
    _add_boolean(piece, inner, 'INTERSECT')
    return piece


class MODPRO_OT_cutter_array(bpy.types.Operator):
    """Repeat the active cutter: a row of cuts (linear) or a ring of cuts (radial, around the 3D cursor)"""
    bl_idname = "modpro.cutter_array"
    bl_label = "Array Cuts"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Kind", items=[('LINEAR', "Row", ""), ('RADIAL', "Ring", "")])
    count: IntProperty(name="Count", default=4, min=2, max=256)
    spacing: FloatProperty(name="Spacing", default=1.5, min=0.0, description="Relative distance between cuts")
    axis: EnumProperty(name="Axis", items=AXES, default='X')

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.get(CUTTER_TAG) is not None and context.mode == 'OBJECT'

    def execute(self, context):
        cutter = context.active_object
        if self.kind == 'LINEAR':
            m = cutter.modifiers.get("Cut Row") or cutter.modifiers.new("Cut Row", 'ARRAY')
            m.count = self.count
            m.use_relative_offset = True
            m.relative_offset_displace = [self.spacing if i == AXIS_INDEX[self.axis] else 0 for i in range(3)]
            # copies that overlap share their floor plane, and Exact leaves the part open there (34 open edges in
            # the torture test, even with Self Intersection): each copy goes 0.2% deeper than the one before
            overlap = self.spacing < 1.0 and AXIS_INDEX[self.axis] != 2
            m.use_constant_offset = overlap
            depth = max(cutter.dimensions.z / max(abs(cutter.scale.z), 1e-9), 1e-6)
            m.constant_offset_displace = (0.0, 0.0, -depth * 2e-3 if overlap else 0.0)
            refresh_flags_of(cutter)
            return {'FINISHED'}
        r = bpy.ops.modpro.radial_array(count=self.count, axis=self.axis, pivot='CURSOR')
        refresh_flags_of(cutter)
        return r


class MODPRO_OT_curve_cutter(bpy.types.Operator):
    """Turn the selected closed curve into a cutter for the other selected part (or the active one)"""
    bl_idname = "modpro.curve_cutter"
    bl_label = "Curve to Cutter"
    bl_options = {'REGISTER', 'UNDO'}

    depth: FloatProperty(name="Depth", default=0.0, min=0.0, subtype='DISTANCE', description="0 = automatic")

    @classmethod
    def poll(cls, context):
        sel = context.selected_objects
        return context.mode == 'OBJECT' and any(o.type == 'CURVE' for o in sel) and any(o.type == 'MESH' for o in sel)

    def execute(self, context):
        from . import geometry as geo
        curve = next((o for o in context.selected_objects if o.type == 'CURVE'), None)
        meshes = [o for o in context.selected_objects if o.type == 'MESH']
        target = context.active_object if context.active_object in meshes else meshes[0]
        pts = []
        for sp in curve.data.splines:
            if sp.type == 'BEZIER':
                pts += [(p.co.x, p.co.y) for p in sp.bezier_points]
            else:
                pts += [(p.co.x, p.co.y) for p in sp.points]
            break
        if len(pts) < 3:
            self.report({'WARNING'}, "The curve needs at least 3 points")
            return {'CANCELLED'}
        area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                   for i in range(len(pts)))
        if area < 0:
            pts.reverse()
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        depth = self.depth or max(max(xs) - min(xs), max(ys) - min(ys)) * 0.6
        verts, faces, _sharp = geo.prism(pts, -depth / 2, depth / 2)
        me = bpy.data.meshes.new(f"{curve.name} Cutter")
        me.from_pydata(verts, [], faces)
        me.validate()
        me.update()
        cutter = bpy.data.objects.new(f"{curve.name} Cutter", me)
        for coll in curve.users_collection:
            coll.objects.link(cutter)
        cutter.matrix_world = curve.matrix_world.copy()
        _style_cutter(cutter, target)
        ui = context.window_manager.modpro_ui
        apply_cut_mode(context, target, cutter, ui.cut_operation, ui.cut_gap)
        flush_cut_warnings(self, target)
        curve.hide_set(True)
        for o in context.selected_objects:
            o.select_set(False)
        cutter.select_set(True)
        context.view_layer.objects.active = cutter
        return {'FINISHED'}


def _world_points(obj):
    if obj is None or obj.type != 'MESH' or not len(obj.data.vertices):
        return []
    mw = obj.matrix_world
    return [mw @ v.co for v in obj.data.vertices]


def stagger_depth(target, cutter, rel=0.02):
    """Two default cutters that overlap get the same depth, so their floors are coplanar and the Exact boolean leaves
    non-manifold slivers there. Push the new cutter a little deeper (2% of its size, along its own -Z) until its
    floor no longer lines up with the floor of any cutter it overlaps. Returns how far it moved."""
    pts = _world_points(cutter)
    if not pts:
        return 0.0
    mw = cutter.matrix_world
    up = mw.col[2].xyz.normalized()
    ax = [mw.col[0].xyz.normalized(), mw.col[1].xyz.normalized()]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    size = max((hi - lo).length, 1e-6)
    tol = size * 2e-3

    def side_range(ps, a):
        return min(p.dot(a) for p in ps), max(p.dot(a) for p in ps)
    mine = [side_range(pts, a) for a in ax]
    others = []
    for c in cutters_of(target):
        if c is cutter:
            continue
        cp = _world_points(c)
        if not cp:
            continue
        clo = Vector([min(p[i] for p in cp) for i in range(3)])
        chi = Vector([max(p[i] for p in cp) for i in range(3)])
        if any(chi[i] < lo[i] - tol or clo[i] > hi[i] + tol for i in range(3)):
            continue                                   # no overlap: nothing can be coplanar inside the part
        theirs = [side_range(cp, a) for a in ax]
        if any(abs(m[0] - t[0]) < tol or abs(m[1] - t[1]) < tol for m, t in zip(mine, theirs)):
            continue       # a shared (or tangent) side wall: a step in the floor there would only add a sliver
        others.append((min(p.dot(up) for p in cp), max(p.dot(up) for p in cp)))
    if not others:
        return 0.0
    floor = min(p.dot(up) for p in pts)
    step = size * rel
    moved = 0.0
    for _i in range(12):
        if not any(abs(floor - moved - f) < tol for f, _t in others):
            break
        moved += step
    if moved:
        m = cutter.matrix_world.copy()
        m.translation -= up * moved
        cutter.matrix_world = m
    return moved


class MODPRO_OT_add_cutter(bpy.types.Operator):
    """Create a cutter. In Edit Mode it spawns centered on the selection, through the surface"""
    bl_idname = "modpro.add_cutter"
    bl_label = "Cutter"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Kind", items=[(k, n, "", i, x) for x, (k, n, i) in enumerate(CUTTERS)])
    fit: FloatProperty(name="Size on Selection", default=0.5, min=0.05, max=3.0, subtype='FACTOR')

    @classmethod
    def poll(cls, context):
        return _need_mesh(context)

    def invoke(self, context, event):
        self.fit = context.window_manager.modpro_ui.fit
        return self.execute(context)

    def execute(self, context):
        target = context.active_object
        if target.get(CUTTER_TAG) is not None:
            self.report({'WARNING'}, "Select the part to be cut, not a cutter")
            return {'CANCELLED'}
        was_edit = context.mode == 'EDIT_MESH'
        frame = selection_frame(target) if was_edit else None
        _object_mode(context)
        if was_edit:      # a cutter is its own object (a live Boolean): say why Edit Mode was left
            self.report({'INFO'}, "Cutters are separate objects (live Boolean), so Mako left Edit Mode and placed the cutter "
                                  "on your selection. Select the part and press Tab to keep editing")
        if frame:
            m, w, d = frame
            cutter = create_primitive(context, self.kind, m, w, d, self.fit, on_surface=False, name="Cutter")
        else:
            # no selection: it starts on top of the part (or at the cursor, if it was moved), half size
            loc, rot, _scale = target.matrix_world.decompose()
            dims = target.dimensions
            m = rot.to_matrix().to_4x4()
            cur = context.scene.cursor.location
            if cur.length > 1e-6:
                m.translation = cur
            else:
                bb = [target.matrix_world @ Vector(c) for c in target.bound_box]
                center = sum(bb, Vector()) / 8
                up = m.col[2].xyz
                m.translation = center + up * dims.z / 2
            side = max(min(d for d in (dims.x, dims.y) if d > 1e-6) if any(d > 1e-6 for d in (dims.x, dims.y)) else 1.0, 1e-3)
            cutter = create_primitive(context, self.kind, m, side, side, self.fit, on_surface=False, name="Cutter")
        stagger_depth(target, cutter)
        _style_cutter(cutter, target)
        ui = context.window_manager.modpro_ui
        apply_cut_mode(context, target, cutter, ui.cut_operation, ui.cut_gap)
        flush_cut_warnings(self, target)
        for o in context.selected_objects:
            o.select_set(False)
        cutter.select_set(True)
        context.view_layer.objects.active = cutter
        return {'FINISHED'}


class MODPRO_OT_selected_to_cutters(bpy.types.Operator):
    """Selected parts become cutters of the active object (select the target last)"""
    bl_idname = "modpro.selected_to_cutters"
    bl_label = "Selected to Cutters"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _need_object_mesh(context) and len(context.selected_objects) > 1

    def execute(self, context):
        target = context.active_object
        ui = context.window_manager.modpro_ui
        for o in context.selected_objects:
            if o != target and o.type == 'MESH':
                _style_cutter(o, target)
                apply_cut_mode(context, target, o, ui.cut_operation, ui.cut_gap)
        flush_cut_warnings(self, target)
        return {'FINISHED'}


class MODPRO_OT_seam_bevel(bpy.types.Operator):
    """Round the seams where the cuts meet the part (live: move a cutter and the rounding follows)"""
    bl_idname = "modpro.seam_bevel"
    bl_label = "Seam Bevel"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _need_mesh(context)

    def execute(self, context):
        target = context.active_object
        if target.get(CUTTER_TAG) is not None and target.parent:
            target = target.parent
        on = not bool(target.get("modpro_seam"))
        if on and not cut_mods(target):
            self.report({'INFO'}, "Seam Bevel is on: the next cuts on this part get rounded seams")
        set_seam(target, on)
        return {'FINISHED'}


class MODPRO_OT_toggle_cutters(bpy.types.Operator):
    """Show/hide the active part's cutters"""
    bl_idname = "modpro.toggle_cutters"
    bl_label = "Show/Hide Cuts"
    bl_options = {'REGISTER', 'UNDO'}

    everything: BoolProperty(name="Every Part", default=False, description="Every cutter in the scene, not only the "
                             "active part's")

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        target = context.active_object
        if not self.everything and (target is None or target.type != 'MESH'):
            self.report({'INFO'}, "Select a part")
            return {'CANCELLED'}
        if target is not None and target.get(CUTTER_TAG) is not None and target.parent:
            target = target.parent
        cs = [c for c in context.view_layer.objects if c.get(CUTTER_TAG) is not None] if self.everything \
            else cutters_of(target)
        if not cs:
            self.report({'INFO'}, "No cutters in the scene" if self.everything else "This part has no cutters")
            return {'CANCELLED'}
        hide = any(not c.hide_get() for c in cs)
        for c in cs:
            if hide and c is context.view_layer.objects.active and target is not None and target is not c:
                context.view_layer.objects.active = target
            c.hide_set(hide)
        return {'FINISHED'}


def apply_block(context, target, names):
    """Apply the cuts in one evaluation instead of one modifier_apply per cut: each modifier_apply re-evaluates every
    cut still in the stack, so 30 cuts took ~9 s (O(n²)); this is one boolean pass. Only for the plain layout (the
    named modifiers in one block, all on, nothing but the shading capture before them); else False and the caller
    applies them one by one as before."""
    mods = list(target.modifiers)
    try:
        block = [target.modifiers[n] for n in names]
    except KeyError:
        return False
    idx = sorted(mods.index(m) for m in block)
    if not idx or idx != list(range(idx[0], idx[-1] + 1)) or not all(m.show_viewport for m in block):
        return False
    if any(m.show_viewport and m.name != SHADE_CAP for m in mods[:idx[0]]):
        return False
    others = [m for m in mods if m not in block]
    saved = [(m, m.show_viewport) for m in others]
    me = None
    try:
        for m in others:
            m.show_viewport = False
        dg = context.evaluated_depsgraph_get()
        dg.update()
        ev = target.evaluated_get(dg)
        me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
    except RuntimeError:
        me = None
    finally:
        for m, v in saved:
            m.show_viewport = v
    if me is None:
        return False
    try:
        old = [m for m in target.data.materials]
        new = [m for m in me.materials]
        if new[:len(old)] != old:
            return False
        bm = bmesh.new()
        bm.from_mesh(me)
        bm.to_mesh(target.data)
        bm.free()
        for m in new[len(old):]:
            target.data.materials.append(m)
    finally:
        bpy.data.meshes.remove(me)
    for m in block:
        target.modifiers.remove(m)
    target.data.update()
    return True


def tidy_applied(me):
    """After Apply Cuts: weld the doubles stacked cuts leave and merge zero-area leftovers into a neighbour. The weld
    distance follows the part's size (a fixed 0.01 mm welded real detail on tiny parts) and nothing is deleted (deleting
    zero-area faces opened holes in a closed part)."""
    from .boolclean import fix_slivers, split_pinches, weld_doubles, _size
    bm = bmesh.new()
    bm.from_mesh(me)
    size = _size(bm)
    dist = min(1e-5, size * 1e-5)
    weld_doubles(bm, bm.verts[:], dist)
    bmesh.ops.dissolve_degenerate(bm, edges=bm.edges, dist=dist)
    fix_slivers(bm, size * size * 1e-12, 0.0)
    split_pinches(bm)                # the weld must not join parts that only touch (a Manifold cut keeps them apart)
    bm.to_mesh(me)
    bm.free()
    me.update()


class MODPRO_OT_apply_cutters(bpy.types.Operator):
    """Apply all cuts to the mesh and delete the cutters"""
    bl_idname = "modpro.apply_cutters"
    bl_label = "Apply Cuts"
    bl_options = {'REGISTER', 'UNDO'}

    clean: BoolProperty(name="Clean up topology", default=True,
                        description="Tidy the baked mesh: merge the coplanar splits the boolean leaves (so flat "
                                    "faces become clean n-gons, not shards), weld seams, fix slivers and normals. "
                                    "It's design-first, not production topology. Off keeps the raw boolean result")

    @classmethod
    def poll(cls, context):
        return _need_object_mesh(context)

    def execute(self, context):
        target = context.active_object
        cuts = [(m, c) for m, c, _o in cut_mods(target) if c.get(CUTTER_TAG) is not None]
        if not cuts:
            self.report({'INFO'}, "No cuts to apply")
            return {'CANCELLED'}
        # check everything first: a refusal halfway would leave the part half applied and no longer procedural
        from .editcheck import editable_reason
        why = editable_reason(target)
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        twins = [o for o in bpy.data.objects if o is not target and o.data is not None and o.data == target.data]
        if twins:
            self.report({'WARNING'}, f"This mesh is shared with {len(twins)} other part(s) (linked duplicates): "
                                     "make it single-user first (Object > Relations > Make Single User)")
            return {'CANCELLED'}
        if target.data.shape_keys is not None:
            self.report({'WARNING'}, "Apply Cuts: the part has shape keys. A cut changes the topology, so Blender "
                                     "can't keep them: apply or remove the shape keys first (the cuts stay live)")
            return {'CANCELLED'}
        ok, why = cut_result_ok(target)
        if not ok and "erased" in why:
            # the live result is empty (a self-overlapping cutter, a cutter swallowing the part): applying would
            # leave a part with no faces
            self.report({'WARNING'}, f"Apply Cuts: {why}. Nothing was applied")
            return {'CANCELLED'}
        was_live = target.modpro.live
        target.modpro.live = False
        cutters = [c for _m, c in cuts]
        names = [m.name for m, _c in cuts]
        mine = set(names)
        names = [m.name for m in target.modifiers if m.name in mine or is_round(m)]     # each with its round edge
        seam = target.modifiers.get(SEAM_BEVEL)
        if seam is not None:
            names.append(seam.name)
        groups = [m.node_group for m, _c in cuts if m.type == 'NODES']
        from . import cutpass
        cutpass.loosen(target)
        applied = 0
        if apply_block(context, target, names):
            names, applied = [], len(names)
        for name in names:
            try:
                with context.temp_override(object=target, active_object=target):
                    bpy.ops.object.modifier_apply(modifier=name)
                applied += 1
            except RuntimeError as e:
                if applied == 0:
                    target.modpro.live = was_live          # nothing changed: the part stays as it was
                msg = str(e).replace("Error: ", "").strip().splitlines()[0] if str(e) else "error"
                self.report({'WARNING'}, f"Couldn't apply '{name}': {msg}")
                return {'CANCELLED'} if applied == 0 else {'FINISHED'}
        for g in groups:
            if g is not None and g.users == 0:
                bpy.data.node_groups.remove(g)
        if "modpro_seam" in target:
            del target["modpro_seam"]
        for key in (SEAM_ATTR, "mk_round"):      # node cuts leave their marks: nothing uses them once applied
            at = target.data.attributes.get(key)
            if at is not None:
                target.data.attributes.remove(at)
        if self.clean:
            # full design-first cleanup: also dissolves the coplanar splits the boolean leaves
            from .boolclean import boolean_cleanup
            from types import SimpleNamespace
            bm = bmesh.new()
            bm.from_mesh(target.data)
            boolean_cleanup(bm, SimpleNamespace(clean_dist=1e-5, bc_seam=0.0, bc_short=1e-4,
                                                dissolve_angle=radians(1), bc_quads=False, bc_normals=True))
            bm.to_mesh(target.data)
            bm.free()
            target.data.update()
        else:
            tidy_applied(target.data)
        from . import crease
        crease.reapply(target)
        for c in cutters:
            if c.users_collection and not any(cc == c for o in bpy.data.objects for _m, cc, _o in cut_mods(o)):
                bpy.data.objects.remove(c)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Editing: panel grooves and edges
# ---------------------------------------------------------------------------

class MODPRO_OT_panel_line(bpy.types.Operator):
    """Create a panel line (recessed groove) along the selected edges"""
    bl_idname = "modpro.panel_line"
    bl_label = "Panel Line"
    bl_options = {'REGISTER', 'UNDO'}

    width: FloatProperty(name="Width", default=0.03, min=1e-4, subtype='DISTANCE', precision=3, step=0.1)
    depth: FloatProperty(name="Depth", default=0.03, min=1e-4, subtype='DISTANCE', precision=3, step=0.1)

    @classmethod
    def poll(cls, context):
        return _need_mesh(context) and context.mode == 'EDIT_MESH'

    def execute(self, context):
        bm = bmesh.from_edit_mesh(context.active_object.data)
        if not any(e.select for e in bm.edges):
            self.report({'WARNING'}, "Select the edges for the panel line")
            return {'CANCELLED'}
        from . import tweak
        st = tweak.start(context, 'PANEL_LINE', pl_width=self.width, pl_depth=self.depth)
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_mark_edges(bpy.types.Operator):
    """Mark/clear the selected edges"""
    bl_idname = "modpro.mark_edges"
    bl_label = "Mark Edges"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Kind", items=[
        ('SHARP', "Sharp", "Corner with hard shading"),
        ('CREASE', "Crease", "Subdivision won't round this edge"),
        ('SEAM', "Seam", "UV seam"),
    ])
    clear: BoolProperty(name="Clear", default=False)
    value: FloatProperty(name="Crease Strength", default=1.0, min=0.0, max=1.0, subtype='FACTOR')
    soft: FloatProperty(name="Softness", default=0.0, min=0.0, soft_max=1.0, subtype='DISTANCE',
                        description="Crease: round the held edge to this radius, live")

    @classmethod
    def description(cls, context, props):
        n = {'SHARP': "sharp edge", 'CREASE': "crease (subdivision won't round it)", 'SEAM': "UV seam"}
        return ("Clear " if props.clear else "Mark ") + n[props.kind]

    @classmethod
    def poll(cls, context):
        return _need_mesh(context) and context.mode == 'EDIT_MESH'

    def execute(self, context):
        from . import history
        st = history.add_step(context, 'MARK', mark_kind=self.kind, mark_clear=self.clear, mark_value=self.value, mark_soft=self.soft)
        if st is None:
            self.report({'WARNING'}, "Select edges")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_select_sharp(bpy.types.Operator):
    """Select corners sharper than the angle and mark them sharp"""
    bl_idname = "modpro.select_sharp"
    bl_label = "Sharp by Angle"
    bl_options = {'REGISTER', 'UNDO'}

    angle: FloatProperty(name="Angle", default=radians(30), min=radians(1), max=radians(180), subtype='ANGLE')
    mark: BoolProperty(name="Mark as Sharp", default=True)

    @classmethod
    def poll(cls, context):
        return _need_mesh(context) and context.mode == 'EDIT_MESH'

    def execute(self, context):
        bpy.ops.mesh.select_mode(type='EDGE')
        bpy.ops.mesh.select_all(action='DESELECT')
        bpy.ops.mesh.edges_select_sharp(sharpness=self.angle)
        if self.mark:
            from . import history
            history.add_step(context, 'MARK', mark_kind='SHARP', mark_clear=False)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Array radial
# ---------------------------------------------------------------------------

RADIAL_NAME = "Radial Array"


class MODPRO_OT_radial_array(bpy.types.Operator):
    """Repeat the part in a circle (e.g. bolts around a wheel)"""
    bl_idname = "modpro.radial_array"
    bl_label = "Radial Array"
    bl_options = {'REGISTER', 'UNDO'}

    count: IntProperty(name="Copies", default=6, min=2, max=256)
    axis: EnumProperty(name="Axis", items=AXES, default='Z')
    pivot: EnumProperty(name="Center", default='CURSOR', items=[
        ('CURSOR', "Cursor 3D", ""), ('ORIGIN', "Origin", "")])

    @classmethod
    def poll(cls, context):
        return _need_object_mesh(context)

    def invoke(self, context, event):
        ui = context.window_manager.modpro_ui
        self.count, self.axis, self.pivot = ui.radial_count, ui.radial_axis, ui.radial_pivot
        return self.execute(context)

    def execute(self, context):
        obj = context.active_object
        if obj.modifiers.get(RADIAL_NAME):
            self.report({'WARNING'}, "This part already has a radial array: adjust the copies in the modifier")
            return {'CANCELLED'}
        # around the 3D cursor without moving the part's origin (moving it would turn procedural mode off): the
        # offset empty gets T(c) R T(-c), with drivers so the turn stays right when the count changes
        c = Vector((0, 0, 0))
        if self.pivot == 'CURSOR':
            c = obj.matrix_world.inverted_safe() @ context.scene.cursor.location
            if c.length < 1e-6:
                c = Vector((0, 0, 0))

        empty = bpy.data.objects.new(f"Radial Center {obj.name}", None)
        empty.empty_display_type = 'SPHERE'
        empty.empty_display_size = 0.2
        context.collection.objects.link(empty)
        empty.parent = obj
        empty.matrix_parent_inverse = Matrix.Identity(4)
        empty.location = (0, 0, 0)
        empty.hide_render = True

        m = obj.modifiers.new(RADIAL_NAME, 'ARRAY')
        m.count = self.count
        m.use_relative_offset = False
        m.use_object_offset = True
        m.offset_object = empty

        fc = empty.driver_add("rotation_euler", AXIS_INDEX[self.axis])
        drv = fc.driver
        drv.type = 'SCRIPTED'
        var = drv.variables.new()
        var.name = "c"
        var.type = 'SINGLE_PROP'
        var.targets[0].id_type = 'OBJECT'
        var.targets[0].id = obj
        var.targets[0].data_path = f'modifiers["{RADIAL_NAME}"].count'
        drv.expression = "2*pi/c"
        k = AXIS_INDEX[self.axis]
        i, j = (k + 1) % 3, (k + 2) % 3
        ci, cj = round(c[i], 6), round(c[j], 6)
        if ci or cj:
            a = "(2*pi/c)"
            for idx, expr in ((i, f"{ci} - (cos{a}*{ci} - sin{a}*{cj})"), (j, f"{cj} - (sin{a}*{ci} + cos{a}*{cj})")):
                fl = empty.driver_add("location", idx).driver
                fl.type = 'SCRIPTED'
                v = fl.variables.new()
                v.name = "c"
                v.type = 'SINGLE_PROP'
                v.targets[0].id_type = 'OBJECT'
                v.targets[0].id = obj
                v.targets[0].data_path = f'modifiers["{RADIAL_NAME}"].count'
                fl.expression = expr
            import math
            ang = 2 * math.pi / m.count
            loc = [0.0, 0.0, 0.0]
            loc[i] = ci - (math.cos(ang) * ci - math.sin(ang) * cj)
            loc[j] = cj - (math.sin(ang) * ci + math.cos(ang) * cj)
            empty.location = loc
            rot = [0.0, 0.0, 0.0]
            rot[k] = ang
            empty.rotation_euler = rot
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Finish
# ---------------------------------------------------------------------------

class MODPRO_OT_finish(bpy.types.Operator):
    """One-click hard-surface finish: angle bevel + weighted normals + smooth shading"""
    bl_idname = "modpro.finish"
    bl_label = "Hard-Surface Finish"
    bl_options = {'REGISTER', 'UNDO'}

    width: FloatProperty(name="Bevel size (% of the part)", default=2.0, min=0.01, max=25, subtype='PERCENTAGE')
    segments: IntProperty(name="Segments", default=3, min=1, max=12)
    angle: FloatProperty(name="Angle", default=radians(30), min=radians(1), max=radians(180), subtype='ANGLE')

    @classmethod
    def poll(cls, context):
        return _need_object_mesh(context)

    def execute(self, context):
        for obj in _meshes(context):
            if obj.get(CUTTER_TAG) is not None:
                continue
            dims = [d for d in obj.dimensions if d > 1e-6] or [1.0]
            w_local = min(dims) * self.width / 100 / max(max(obj.scale), 1e-6)
            bev = obj.modifiers.get("Finish")
            if bev is None or bev.type != 'BEVEL':
                bev = obj.modifiers.new("Finish", 'BEVEL')
            bev.width = w_local
            bev.segments = self.segments
            bev.limit_method = 'ANGLE'
            bev.angle_limit = self.angle
            bev.use_clamp_overlap = True
            bev.harden_normals = True
            from .corners import setup_bevel
            setup_bevel(bev)
            wn = obj.modifiers.get("Normals")
            if wn is None or wn.type != 'WEIGHTED_NORMAL':
                wn = obj.modifiers.new("Normals", 'WEIGHTED_NORMAL')
            wn.keep_sharp = True
            # normals always last (only the clean-shading restore goes after them)
            obj.modifiers.move(list(obj.modifiers).index(wn), len(obj.modifiers) - 1)
            if obj.modifiers.get(SHADE_CAP) is not None:
                ensure_clean_shading(obj)
            if obj.modpro.live:
                obj.modpro.smooth = True
            for p in obj.data.polygons:
                p.use_smooth = True
            obj.data.update()
        return {'FINISHED'}


classes = (MODPRO_OT_seam_bevel, MODPRO_OT_cuts_in_edit, 
    MODPRO_OT_mirror, MODPRO_OT_symmetrize,
    MODPRO_OT_deform, MODPRO_OT_lattice,
    MODPRO_OT_add_cutter, MODPRO_OT_cutter_array, MODPRO_OT_curve_cutter, MODPRO_OT_selected_to_cutters, MODPRO_OT_toggle_cutters, MODPRO_OT_apply_cutters,
    MODPRO_OT_panel_line, MODPRO_OT_mark_edges, MODPRO_OT_select_sharp,
    MODPRO_OT_radial_array, MODPRO_OT_finish,
)


def _cut_handlers():
    h = bpy.app.handlers
    return ((h.depsgraph_update_post, _on_depsgraph_cuts), (h.save_pre, _drop_all_edit_cuts),
            (h.undo_post, _drop_all_edit_cuts), (h.redo_post, _drop_all_edit_cuts), (h.load_post, _drop_all_edit_cuts))


def register():
    for c in classes:
        bpy.utils.register_class(c)
    for where, fn in _cut_handlers():
        if fn not in where:
            where.append(fn)


def unregister():
    for where, fn in _cut_handlers():
        if fn in where:
            where.remove(fn)
    _drop_all_edit_cuts()
    if bpy.app.timers.is_registered(_edit_cuts_sync):
        bpy.app.timers.unregister(_edit_cuts_sync)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
