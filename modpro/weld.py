# Mako Mesh — Procedural weld beads where the selected parts meet
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Weld: a procedural weld bead along every seam where the selected parts meet, with heat marks around it.

Live: move a part and the weld follows. Every intersection is welded (not just one), and a Square style gives a
plain base for baking normal maps."""

import bpy
from bpy.props import EnumProperty

from .nature import S, _math, _new_group, get_input, set_input, enabled_sockets

GROUP = "Mako Weld"
GROUP_V = GROUP + " v3"        # v2: parts that only touch get a seam too; v3: Square bead shaded sharp
                               # (files with an older one keep theirs)
SLOTS = 4
WELD_KEY = "modpro_weld"
STYLES = [('BEADS', "Beads", "Stacked ripples, like a TIG/MIG weld"), ('SMOOTH', "Smooth", "A smooth round bead"),
          ('SQUARE', "Square", "A plain square bead (a base for baking normal maps)")]


def weld_material():
    m = bpy.data.materials.get("MP Weld")
    if m is not None:
        return m
    m = bpy.data.materials.new("MP Weld")
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (0.32, 0.31, 0.3, 1)
    b.inputs["Metallic"].default_value = 1.0
    b.inputs["Roughness"].default_value = 0.45
    m.diffuse_color = (0.32, 0.31, 0.3, 1)
    m.metallic = 1.0
    return m


def heat_material():
    """Heat tint (straw → bronze → blue) fading out with the 'modpro_heat' attribute."""
    m = bpy.data.materials.get("MP Weld Heat")
    if m is not None:
        return m
    m = bpy.data.materials.new("MP Weld Heat")
    m.use_nodes = True
    nt = m.node_tree
    N, L = nt.nodes, nt.links
    b = N.get("Principled BSDF")
    out = N.get("Material Output")
    attr = N.new('ShaderNodeAttribute')
    attr.attribute_name = "modpro_heat"
    ramp = N.new('ShaderNodeValToRGB')
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.0, (0.12, 0.18, 0.55, 1)
    els[1].position, els[1].color = 0.55, (0.55, 0.32, 0.12, 1)
    e = els.new(0.85)
    e.color = (0.85, 0.65, 0.3, 1)
    L.new(attr.outputs["Fac"], ramp.inputs["Fac"])
    L.new(ramp.outputs["Color"], b.inputs["Base Color"])
    b.inputs["Metallic"].default_value = 1.0
    b.inputs["Roughness"].default_value = 0.35
    tr = N.new('ShaderNodeBsdfTransparent')
    mix = N.new('ShaderNodeMixShader')
    curve = N.new('ShaderNodeMath')
    curve.operation = 'POWER'
    curve.inputs[1].default_value = 0.6
    L.new(attr.outputs["Fac"], curve.inputs[0])
    L.new(curve.outputs[0], mix.inputs["Fac"])
    L.new(tr.outputs[0], mix.inputs[1])
    L.new(b.outputs[0], mix.inputs[2])
    L.new(mix.outputs[0], out.inputs["Surface"])
    m.diffuse_color = (0.55, 0.32, 0.12, 0.6)
    return m


def weld_group():
    g = bpy.data.node_groups.get(GROUP_V)
    if g is not None:
        return g
    ins = [(f"Part {i}", 'NodeSocketObject', None, None, None, "") for i in range(1, SLOTS + 1)]
    ins += [
        ("Bead Size", 'NodeSocketFloat', 0.02, 0.0, None, "Radius of the weld bead"),
        ("Style", 'NodeSocketInt', 0, 0, 2, "0 Beads · 1 Smooth · 2 Square"),
        ("Ripple", 'NodeSocketFloat', 0.8, 0.05, None, "Spacing of the ripples (times the bead size)"),
        ("Ripple Depth", 'NodeSocketFloat', 0.3, 0.0, 1.0, "How strong the ripples are"),
        ("Heat Marks", 'NodeSocketBool', True, None, None, "Tint the parts around the weld"),
        ("Heat Width", 'NodeSocketFloat', 4.0, 0.0, None, "Width of the heat marks (times the bead size)"),
        ("Detail", 'NodeSocketInt', 12, 3, 64, "Sides of the bead"),
    ]
    g = _new_group(GROUP_V, ins)
    for s in list(g.interface.items_tree):   # snapshot: changing items while iterating crashes 4.4
        if s.name == "Bead Size" and hasattr(s, "subtype"):
            s.subtype = 'DISTANCE'
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    bead = S(gi.outputs, "Bead Size")
    join = N.new('GeometryNodeJoinGeometry')
    boo = N.new('GeometryNodeMeshBoolean')
    boo.operation = 'UNION'
    try:
        boo.solver = 'EXACT'
    except (AttributeError, TypeError):
        pass
    for i in range(1, SLOTS + 1):
        oi = N.new('GeometryNodeObjectInfo')
        oi.transform_space = 'RELATIVE'
        L.new(S(gi.outputs, f"Part {i}"), oi.inputs["Object"])
        real = N.new('GeometryNodeRealizeInstances')
        L.new(S(oi.outputs, "Geometry"), real.inputs[0])
        out = real.outputs[0]
        if i > 1:
            # parts that only touch (a turret standing on a plate) share faces but don't cross, so the boolean
            # finds no seam: push these parts out a hair (a tenth of the bead) so the contact becomes a seam
            nrm = N.new('GeometryNodeInputNormal')
            off = N.new('ShaderNodeVectorMath')
            off.operation = 'SCALE'
            L.new(nrm.outputs[0], off.inputs[0])
            L.new(_math(g, 'MULTIPLY', bead, 0.1), off.inputs["Scale"])
            sp = N.new('GeometryNodeSetPosition')
            L.new(out, sp.inputs["Geometry"])
            L.new(off.outputs["Vector"], sp.inputs["Offset"])
            out = sp.outputs[0]
        L.new(out, boo.inputs["Mesh 2"])
        L.new(real.outputs[0], join.inputs[0])
    seams = N.new('GeometryNodeMeshToCurve')
    L.new(boo.outputs["Mesh"], seams.inputs["Mesh"])
    L.new(boo.outputs["Intersecting Edges"], seams.inputs["Selection"])
    res = N.new('GeometryNodeResampleCurve')
    L.new(seams.outputs[0], res.inputs["Curve"])
    try:
        res.inputs["Mode"].default_value = 'Length'
    except (TypeError, KeyError, AttributeError):
        res.mode = 'LENGTH'
    L.new(_math(g, 'MULTIPLY', bead, 0.3), res.inputs["Length"])
    # ripples: sawtooth along the seam (stacked coins)
    par = N.new('GeometryNodeSplineParameter')
    pitch = _math(g, 'MULTIPLY', bead, S(gi.outputs, "Ripple"))
    t = _math(g, 'DIVIDE', S(par.outputs, "Length"), pitch)
    fr = _math(g, 'FRACT', t)
    saw = _math(g, 'SUBTRACT', 1.0, fr)
    rip = _math(g, 'MULTIPLY', saw, S(gi.outputs, "Ripple Depth"))
    base = _math(g, 'SUBTRACT', 1.0, _math(g, 'MULTIPLY', S(gi.outputs, "Ripple Depth"), 0.5))
    scale_beads = _math(g, 'ADD', base, rip)
    is_beads = N.new('FunctionNodeCompare')
    is_beads.data_type = 'INT'
    is_beads.operation = 'EQUAL'
    ca, cb = enabled_sockets(is_beads.inputs)[:2]
    L.new(S(gi.outputs, "Style"), ca)
    cb.default_value = 0
    sw_scale = N.new('GeometryNodeSwitch')
    sw_scale.input_type = 'FLOAT'
    L.new(is_beads.outputs[0], sw_scale.inputs["Switch"])
    sw_scale.inputs["False"].default_value = 1.0
    L.new(scale_beads, sw_scale.inputs["True"])
    radius = _math(g, 'MULTIPLY', sw_scale.outputs[0], bead)
    # profiles
    circ = N.new('GeometryNodeCurvePrimitiveCircle')
    L.new(S(gi.outputs, "Detail"), circ.inputs["Resolution"])
    circ.inputs["Radius"].default_value = 1.0
    quad = N.new('GeometryNodeCurvePrimitiveQuadrilateral')
    quad.inputs["Width"].default_value = 2.0
    quad.inputs["Height"].default_value = 2.0
    is_sq = N.new('FunctionNodeCompare')
    is_sq.data_type = 'INT'
    is_sq.operation = 'EQUAL'
    ca, cb = enabled_sockets(is_sq.inputs)[:2]
    L.new(S(gi.outputs, "Style"), ca)
    cb.default_value = 2
    sw_prof = N.new('GeometryNodeSwitch')
    sw_prof.input_type = 'GEOMETRY'
    L.new(is_sq.outputs[0], sw_prof.inputs["Switch"])
    L.new(circ.outputs["Curve"], sw_prof.inputs["False"])
    L.new(quad.outputs["Curve"], sw_prof.inputs["True"])
    c2m = N.new('GeometryNodeCurveToMesh')
    L.new(res.outputs[0], c2m.inputs["Curve"])
    L.new(sw_prof.outputs[0], c2m.inputs["Profile Curve"])
    if S(c2m.inputs, "Scale") is not None:          # Curve to Mesh "Scale": Blender 4.5+
        L.new(radius, S(c2m.inputs, "Scale"))
    c2m.inputs["Fill Caps"].default_value = True
    smat = N.new('GeometryNodeSetMaterial')
    L.new(c2m.outputs[0], smat.inputs["Geometry"])
    smat.inputs["Material"].default_value = weld_material()
    shade = N.new('GeometryNodeSetShadeSmooth')
    L.new(smat.outputs[0], shade.inputs["Geometry"])
    if S(shade.inputs, "Shade Smooth") is not None:
        S(shade.inputs, "Shade Smooth").default_value = True
    shade_out = shade.outputs[0]
    # Square: smooth by angle, so its four long corners (and the caps) read sharp, unlike the round Smooth bead.
    # The edges of a Square bead that turn more than ~35° get flat shading; the bead still curves smoothly
    # along a curved seam. (No Compare node here: a math Greater Than, so every Compare stays an INT one.)
    try:
        sharp = N.new('GeometryNodeSetShadeSmooth')
        sharp.domain = 'EDGE'
        ang = N.new('GeometryNodeInputMeshEdgeAngle')
        steep = _math(g, 'GREATER_THAN', S(ang.outputs, "Unsigned Angle"), 0.6)
        both = N.new('FunctionNodeBooleanMath')
        both.operation = 'AND'
        L.new(is_sq.outputs[0], both.inputs[0])
        L.new(steep, both.inputs[1])
        L.new(shade_out, sharp.inputs["Geometry"])
        L.new(both.outputs[0], S(sharp.inputs, "Selection"))
        S(sharp.inputs, "Shade Smooth").default_value = False
        shade_out = sharp.outputs[0]
    except (AttributeError, TypeError, KeyError):
        # older Blender without the Edge domain: flat faces for the Square bead
        flat = _math(g, 'SUBTRACT', 1.0, is_sq.outputs[0])
        if S(shade.inputs, "Shade Smooth") is not None:
            L.new(flat, S(shade.inputs, "Shade Smooth"))
    # heat marks: two ribbons across the seam (along its normal and binormal), pressed onto the parts'
    # surfaces and tinted by the distance to the seam
    seam_pts = N.new('GeometryNodeCurveToPoints')
    L.new(res.outputs[0], seam_pts.inputs["Curve"])
    try:
        seam_pts.mode = 'EVALUATED'
    except (AttributeError, TypeError):
        pass
    hw = _math(g, 'MULTIPLY', bead, S(gi.outputs, "Heat Width"))
    ribbons = N.new('GeometryNodeJoinGeometry')
    for ax in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0)):
        line = N.new('GeometryNodeCurvePrimitiveLine')
        line.inputs["Start"].default_value = tuple(-c for c in ax)
        line.inputs["End"].default_value = ax
        rs = N.new('GeometryNodeResampleCurve')
        L.new(line.outputs[0], rs.inputs["Curve"])
        rs.inputs["Count"].default_value = 13
        rib = N.new('GeometryNodeCurveToMesh')
        L.new(res.outputs[0], rib.inputs["Curve"])
        L.new(rs.outputs[0], rib.inputs["Profile Curve"])
        if S(rib.inputs, "Scale") is not None:
            L.new(hw, S(rib.inputs, "Scale"))
        L.new(rib.outputs[0], ribbons.inputs[0])
    near = N.new('GeometryNodeSampleNearestSurface')
    try:
        near.data_type = 'FLOAT_VECTOR'
    except (AttributeError, TypeError):
        pass
    L.new(join.outputs[0], near.inputs["Mesh"])
    pos = N.new('GeometryNodeInputPosition')
    L.new(pos.outputs[0], S(near.inputs, "Value"))
    nearn = N.new('GeometryNodeSampleNearestSurface')
    try:
        nearn.data_type = 'FLOAT_VECTOR'
    except (AttributeError, TypeError):
        pass
    L.new(join.outputs[0], nearn.inputs["Mesh"])
    nrm = N.new('GeometryNodeInputNormal')
    L.new(nrm.outputs[0], S(nearn.inputs, "Value"))
    lift = N.new('ShaderNodeVectorMath')
    lift.operation = 'SCALE'
    L.new(S(nearn.outputs, "Value"), lift.inputs[0])
    L.new(_math(g, 'MULTIPLY', bead, 0.03), lift.inputs["Scale"])
    onsurf = N.new('ShaderNodeVectorMath')
    onsurf.operation = 'ADD'
    L.new(S(near.outputs, "Value"), onsurf.inputs[0])
    L.new(lift.outputs[0], onsurf.inputs[1])
    setp = N.new('GeometryNodeSetPosition')
    L.new(ribbons.outputs[0], setp.inputs["Geometry"])
    L.new(onsurf.outputs[0], setp.inputs["Position"])
    prox = N.new('GeometryNodeProximity')
    try:
        prox.target_element = 'POINTS'
    except (AttributeError, TypeError):
        pass
    L.new(S(seam_pts.outputs, "Points"), prox.inputs["Geometry"])
    ratio = _math(g, 'DIVIDE', S(prox.outputs, "Distance"), hw)
    heat = _math(g, 'MAXIMUM', _math(g, 'SUBTRACT', 1.0, ratio), 0.0)
    store = N.new('GeometryNodeStoreNamedAttribute')
    store.data_type = 'FLOAT'
    store.domain = 'POINT'
    store.inputs["Name"].default_value = "modpro_heat"
    L.new(setp.outputs[0], store.inputs["Geometry"])
    L.new(heat, S(store.inputs, "Value"))
    hmat = N.new('GeometryNodeSetMaterial')
    L.new(store.outputs[0], hmat.inputs["Geometry"])
    hmat.inputs["Material"].default_value = heat_material()
    sw_heat = N.new('GeometryNodeSwitch')
    sw_heat.input_type = 'GEOMETRY'
    L.new(S(gi.outputs, "Heat Marks"), sw_heat.inputs["Switch"])
    L.new(hmat.outputs[0], sw_heat.inputs["True"])
    out = N.new('GeometryNodeJoinGeometry')
    L.new(shade_out, out.inputs[0])
    L.new(sw_heat.outputs[0], out.inputs[0])
    L.new(out.outputs[0], go.inputs[0])
    return g


def weld_mod(obj):
    if obj is None:
        return None
    return next((m for m in obj.modifiers if m.type == 'NODES' and m.node_group is not None
                 and m.node_group.name.startswith(GROUP)), None)


def default_bead(context, parts):
    from .measure import real_unit
    if real_unit(context.scene) is not None:
        return 0.003
    dims = [min(o.dimensions) for o in parts if min(o.dimensions) > 0]
    return max(min(dims) * 0.03, 0.002) if dims else 0.02


def make_weld(context, parts, style='BEADS'):
    me = bpy.data.meshes.new("Weld")
    obj = bpy.data.objects.new("Weld", me)
    parts[0].users_collection[0].objects.link(obj)
    for mat in (weld_material(), heat_material()):
        me.materials.append(mat)
    m = obj.modifiers.new(GROUP, 'NODES')
    m.node_group = weld_group()
    for i, p in enumerate(parts[:SLOTS], start=1):
        set_input(m, f"Part {i}", p)
    set_input(m, "Bead Size", default_bead(context, parts))
    set_input(m, "Style", [k for k, _n, _d in STYLES].index(style))
    obj[WELD_KEY] = 1
    # follow the first part
    obj.parent = parts[0]
    obj.matrix_parent_inverse = parts[0].matrix_world.inverted()
    return obj


class MODPRO_OT_weld(bpy.types.Operator):
    """Weld the selected parts (2 to 4): a bead along every seam where they meet, with heat marks.
Fully live: move a part and the weld follows"""
    bl_idname = "modpro.weld"
    bl_label = "Weld"
    bl_options = {'REGISTER', 'UNDO'}

    style: EnumProperty(name="Style", items=STYLES, default='BEADS')

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and sum(1 for o in context.selected_objects if o.type == 'MESH'
                                                and not o.get(WELD_KEY)) >= 2

    def execute(self, context):
        act = context.active_object
        parts = [o for o in context.selected_objects if o.type == 'MESH' and not o.get(WELD_KEY)]
        if act in parts:
            parts.remove(act)
            parts.insert(0, act)
        if len(parts) > SLOTS:
            self.report({'WARNING'}, f"Only {SLOTS} parts per weld")
        w = make_weld(context, parts, self.style)
        dg = context.evaluated_depsgraph_get()
        ev = w.evaluated_get(dg)
        if len(ev.data.polygons) == 0:
            self.report({'WARNING'}, "The parts don't touch: move them so they overlap a little")
        for o in context.selected_objects:
            o.select_set(False)
        w.select_set(True)
        context.view_layer.objects.active = w
        return {'FINISHED'}


def draw_settings(layout, obj):
    m = weld_mod(obj)
    if m is None:
        return False
    from .nature import input_ref
    box = layout.box()
    box.label(text="Weld", icon='MOD_SCREW')
    col = box.column(align=True)
    for name in ("Bead Size", "Style", "Ripple", "Ripple Depth", "Detail", "Heat Marks", "Heat Width"):
        data, prop = input_ref(m, name)
        if data is not None:
            col.prop(data, prop, text=name if name != "Style" else "Style (0 Beads · 1 Smooth · 2 Square)")
    return True


classes = (MODPRO_OT_weld,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
