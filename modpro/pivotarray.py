# Mako Mesh — Radial Array around an object: pick the part, click what it goes around
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Radial Array (Hard S): blades around a hub, bolts around a flange, petals around a nozzle.

Select the part, run the tool, click the object in the middle. The copies go around the origin of that object and around one of
its axes, however the part itself is turned. It stays live: move or turn the middle and the ring follows."""
import math

import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty, StringProperty
from mathutils import Vector

from .nature import get_input, set_input

GROUP, MOD = "MP Radial Array", "Mako Radial"
AXES = {'X': (1, 0, 0), 'Y': (0, 1, 0), 'Z': (0, 0, 1)}


def group():
    g = bpy.data.node_groups.get(GROUP)
    if g is not None and g.get("mako_v") == 1:
        return g
    if g is not None:
        g.name = GROUP + " old"
    g = bpy.data.node_groups.new(GROUP, 'GeometryNodeTree')
    g["mako_v"] = 1
    new = g.interface.new_socket
    new("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    new("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    for name, kind, val, lo, hi in (("Center", 'NodeSocketObject', None, None, None), ("Copies", 'NodeSocketInt', 8, 1, 1000),
                                    ("Angle", 'NodeSocketFloat', math.tau, -math.tau, math.tau), ("Axis", 'NodeSocketVector', (0, 0, 1), None, None),
                                    ("Rise", 'NodeSocketFloat', 0.0, None, None)):
        s = new(name, in_out='INPUT', socket_type=kind)
        if val is not None:
            s.default_value = val
        if lo is not None:
            s.min_value, s.max_value = lo, hi
        if name == "Angle":
            s.subtype = 'ANGLE'
        if name == "Rise":
            s.subtype = 'DISTANCE'
    n, L = g.nodes, g.links.new
    gi, go = n.new('NodeGroupInput'), n.new('NodeGroupOutput')
    i = {o.name: o for o in gi.outputs}

    def math_(op, a, b):
        m = n.new('ShaderNodeMath')
        m.operation = op
        for s, v in zip(m.inputs, (a, b)):
            if isinstance(v, (int, float)):
                s.default_value = v
            else:
                L(v, s)
        return m.outputs[0]
    info = n.new('GeometryNodeObjectInfo')
    info.transform_space = 'RELATIVE'
    L(i["Center"], info.inputs["Object"])
    sep = n.new('FunctionNodeSeparateTransform')
    L(info.outputs["Transform"], sep.inputs[0])
    turn = n.new('FunctionNodeRotateVector')
    L(i["Axis"], turn.inputs["Vector"])
    L(sep.outputs["Rotation"], turn.inputs["Rotation"])
    # a whole turn: the last copy stops one step before the first; a part of a turn ends on its angle
    whole = math_('GREATER_THAN', math_('ABSOLUTE', i["Angle"], 0), math.tau - 1e-4)
    gaps = math_('MAXIMUM', math_('SUBTRACT', i["Copies"], math_('SUBTRACT', 1.0, whole)), 1.0)
    idx = n.new('GeometryNodeInputIndex').outputs[0]
    ang = math_('MULTIPLY', math_('DIVIDE', i["Angle"], gaps), idx)
    rot = n.new('FunctionNodeAxisAngleToRotation')
    L(turn.outputs[0], rot.inputs["Axis"])
    L(ang, rot.inputs["Angle"])
    line = n.new('GeometryNodeMeshLine')
    L(i["Copies"], line.inputs["Count"])
    line.inputs["Offset"].default_value = (0, 0, 0)
    one = n.new('GeometryNodeGeometryToInstance')
    L(i["Geometry"], one.inputs[0])
    put = n.new('GeometryNodeInstanceOnPoints')
    L(line.outputs[0], put.inputs["Points"])
    L(one.outputs[0], put.inputs["Instance"])
    go_round = n.new('GeometryNodeRotateInstances')
    go_round.inputs["Local Space"].default_value = False
    L(put.outputs[0], go_round.inputs["Instances"])
    L(rot.outputs[0], go_round.inputs["Rotation"])
    L(sep.outputs["Translation"], go_round.inputs["Pivot Point"])
    up = n.new('GeometryNodeTranslateInstances')
    up.inputs["Local Space"].default_value = False
    far = n.new('ShaderNodeVectorMath')
    far.operation = 'SCALE'
    L(turn.outputs[0], far.inputs[0])
    L(math_('MULTIPLY', i["Rise"], idx), far.inputs["Scale"])
    L(go_round.outputs[0], up.inputs["Instances"])
    L(far.outputs[0], up.inputs["Translation"])
    real = n.new('GeometryNodeRealizeInstances')
    L(up.outputs[0], real.inputs[0])
    L(real.outputs[0], go.inputs[0])
    return g


def find(ob):
    return next((m for m in ob.modifiers if m.type == 'NODES' and m.node_group is not None and m.node_group.name.startswith(GROUP)), None)


def values(ob):
    m = find(ob)
    if m is None:
        return None
    return {name: get_input(m, name) for name in ("Center", "Copies", "Angle", "Axis", "Rise")}


def best_axis(ob, center):
    """The axis of the middle that makes a ring: the one the part lies farthest beside (a hub's own long axis wins a tie)."""
    turned = next((m.axis for m in center.modifiers if m.type == 'SCREW' and abs(m.angle) > 6.28), None)
    if turned is not None:                              # made with Lathe: it says itself what it turns around
        return turned
    d = center.matrix_world.inverted_safe() @ (ob.matrix_world @ (sum((Vector(c) for c in ob.bound_box), Vector()) / 8))
    dims = center.dimensions
    flat = [abs(a - b) / max(a, b, 1e-9) for a, b in ((dims.y, dims.z), (dims.x, dims.z), (dims.x, dims.y))]

    def score(k):
        off = math.hypot(d[(k + 1) % 3], d[(k + 2) % 3]) / max(d.length, 1e-9)
        return off * 0.5 - flat[k] * 3.0                # round when seen along it comes first
    return 'XYZ'[max(range(3), key=score)]


def _leans_on(ob, part, seen=None):
    """ob is made with part (a cut, a boolean of a boolean, any modifier that reads it)."""
    seen = set() if seen is None else seen
    if ob in seen:
        return False
    seen.add(ob)
    used = []
    for m in ob.modifiers:
        used += [v for p in m.bl_rna.properties if p.type == 'POINTER' for v in (getattr(m, p.identifier, None),)]
        if m.type == 'NODES' and m.node_group is not None:
            used += [get_input(m, s.name) for s in m.node_group.interface.items_tree
                     if s.item_type == 'SOCKET' and s.in_out == 'INPUT' and s.socket_type in {'NodeSocketObject', 'NodeSocketCollection'}]
            used += [s.default_value for n in m.node_group.nodes for s in n.inputs if s.type in {'OBJECT', 'COLLECTION'}]
    parts = [x for v in used for x in ((v,) if isinstance(v, bpy.types.Object) else v.all_objects if isinstance(v, bpy.types.Collection) else ())]
    return any(x is not None and (x == part or _leans_on(x, part, seen)) for x in parts)


def middle_for(ob, center, target=None):
    """What the ring of ob goes around. A cutter around the part it cuts would be a circle (each needs the other first, and
    Blender then shows no cut), so it goes around a hidden point that sits on the origin of that part and follows it."""
    if center.get("mako_middle") or not (_leans_on(center, ob) or target is not None and (center == target or _leans_on(center, target))):
        return center
    e = next((c for c in center.children if c.get("mako_middle")), None)
    if e is None:
        e = bpy.data.objects.new(f"{center.name} Middle", None)
        e["mako_middle"] = 1
        for c in center.users_collection or (bpy.context.scene.collection,):
            c.objects.link(e)
        e.parent = center
        e.empty_display_size = max(max(center.dimensions), 1e-3) * 0.05
        e.hide_select = e.hide_render = True
        try:
            e.hide_set(True)
        except RuntimeError:
            pass
    return e


def mend(ob, target=None):
    """A part with a ring is (or, with target, is about to be) a cutter of what it goes around."""
    v = values(ob)
    if v and v["Center"] is not None:
        c = middle_for(ob, v["Center"], target)
        if c is not v["Center"]:
            set_input(find(ob), "Center", c)
            ob.update_tag()


def ring(ob, center, copies=8, angle=math.tau, axis='Z', rise=0.0):
    center = middle_for(ob, center)
    m = find(ob) or ob.modifiers.new(MOD, 'NODES')
    if m.node_group is None or not m.node_group.name.startswith(GROUP):
        m.node_group = group()
    for name, v in (("Center", center), ("Copies", int(copies)), ("Angle", float(angle)), ("Axis", tuple(float(v) for v in AXES[axis])), ("Rise", float(rise))):
        set_input(m, name, v)
    m.show_expanded = False
    ob.update_tag()
    return m


def _get(name, other):
    def get(self):
        v = values(self.id_data)
        return other if v is None or v[name] is None else v[name]
    return get


def _set(name):
    def put(self, v):
        m = find(self.id_data)
        if m is not None:
            set_input(m, name, v)
            self.id_data.update_tag()
    return put


def _axis_get(self):
    v = values(self.id_data)
    return 2 if v is None else max(range(3), key=lambda k: abs(v["Axis"][k]))


def _axis_set(self, i):
    m = find(self.id_data)
    if m is not None:
        set_input(m, "Axis", tuple(float(v) for v in AXES['XYZ'[i]]))
        self.id_data.update_tag()


class ModProRing(bpy.types.PropertyGroup):
    """The values of a Radial Array, for its balloon: kept in the modifier itself."""
    copies: IntProperty(name="Copies", min=1, max=1000, soft_max=64, get=_get("Copies", 8), set=_set("Copies"))
    angle: FloatProperty(name="Angle", min=-math.tau, max=math.tau, subtype='ANGLE', get=_get("Angle", math.tau), set=_set("Angle"))
    axis: EnumProperty(name="Axis", items=[('X', "X", "The X axis of the middle"), ('Y', "Y", "The Y axis of the middle"), ('Z', "Z", "The Z axis of the middle")],
                       get=_axis_get, set=_axis_set)
    rise: FloatProperty(name="Rise", subtype='DISTANCE', get=_get("Rise", 0.0), set=_set("Rise"))


class MODPRO_OT_radial_around(bpy.types.Operator):
    """Repeat the part around another object: run it, then click what is in the middle (a hub, an axle, a flange). The copies go
    around the origin of that object and follow it when it moves or turns"""
    bl_idname = "modpro.radial_around"
    bl_label = "Radial Array"
    bl_options = {'REGISTER', 'UNDO'}

    center: StringProperty(name="Center", default="", options={'SKIP_SAVE'}, description="The object in the middle")
    copies: IntProperty(name="Copies", default=8, min=1, soft_max=64, max=1000)
    angle: FloatProperty(name="Angle", default=math.tau, min=-math.tau, max=math.tau, subtype='ANGLE')
    axis: EnumProperty(name="Axis", default='AUTO', items=[('AUTO', "Auto", "The axis that makes a ring"), ('X', "X", "The X axis of the middle"),
                                                          ('Y', "Y", "The Y axis of the middle"), ('Z', "Z", "The Z axis of the middle")])
    rise: FloatProperty(name="Rise", default=0.0, subtype='DISTANCE', description="Every copy a little further along the axis: a spiral")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and context.mode == 'OBJECT' and o.type in {'MESH', 'CURVE', 'FONT', 'SURFACE'}

    def _parts(self, context):
        return [o for o in context.selected_objects if o.type in {'MESH', 'CURVE', 'FONT', 'SURFACE'} and o.name != self.center]

    def execute(self, context):
        c = bpy.data.objects.get(self.center)
        parts = self._parts(context)
        if c is None or not parts:
            self.report({'WARNING'}, "Radial Array: pick the part first, then click the object in the middle")
            return {'CANCELLED'}
        for o in parts:
            p = c.parent
            while p is not None and p is not o:
                p = p.parent
            if p is o:
                self.report({'WARNING'}, f"{c.name} belongs to {o.name}: it can't be its own middle")
                return {'CANCELLED'}
        for o in parts:
            ring(o, c, self.copies, self.angle, best_axis(o, c) if self.axis == 'AUTO' else self.axis, self.rise)
        self.report({'INFO'}, f"Radial Array: {self.copies} copies around {c.name}")
        return {'FINISHED'}

    def invoke(self, context, event):
        now = values(context.active_object)
        if now:                                         # it has a ring already: its values, to change them
            self.copies, self.angle, self.rise = now["Copies"], now["Angle"], now["Rise"]
            self.axis = next((k for k, v in AXES.items() if all(abs(a - b) < 1e-4 for a, b in zip(v, now["Axis"]))), 'AUTO')
            if now["Center"] is not None and not self.center:
                c = now["Center"]
                self.center = (c.parent if c.get("mako_middle") and c.parent is not None else c).name
                return self.execute(context)
        if self.center or context.region_data is None:
            return self.execute(context)
        self._say(context, None)
        context.window.cursor_modal_set('EYEDROPPER')
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _say(self, context, name):
        context.area.header_text_set(f"Radial Array: click the object in the middle{' · ' + name if name else ''}  |  wheel = copies ({self.copies}) · Esc = cancel")

    def _under(self, context, event):
        from bpy_extras import view3d_utils as U
        at = (event.mouse_region_x, event.mouse_region_y)
        o, d = U.region_2d_to_origin_3d(context.region, context.region_data, at), U.region_2d_to_vector_3d(context.region, context.region_data, at)
        mine = self._parts(context)
        for _ in range(12):                             # through the part itself
            ok, loc, _n, _i, ob, _m = context.scene.ray_cast(context.evaluated_depsgraph_get(), o, d)
            if not ok:
                break
            ob = ob.original
            if ob not in mine:
                return ob
            o = loc + d * 1e-4
        near, best = None, 24.0                         # empties and curves: by their origin on the screen
        for ob in context.visible_objects:
            if ob in mine:
                continue
            q = U.location_3d_to_region_2d(context.region, context.region_data, ob.matrix_world.translation)
            if q is not None and (q - Vector(at)).length < best:
                near, best = ob, (q - Vector(at)).length
        return near

    def _stop(self, context):
        context.window.cursor_modal_restore()
        context.area.header_text_set(None)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            ob = self._under(context, event)
            self._say(context, ob.name if ob else None)
        elif event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not event.ctrl:
            self.copies = max(2, self.copies + (1 if event.type == 'WHEELUPMOUSE' else -1))
            self._say(context, None)
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            ob = self._under(context, event)
            if ob is None:
                return {'RUNNING_MODAL'}
            self._stop(context)
            self.center = ob.name
            return self.execute(context)
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._stop(context)
            return {'CANCELLED'}
        elif event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM', 'NDOF_MOTION'} or event.alt:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


def register():
    bpy.utils.register_class(ModProRing)
    bpy.types.Object.modpro_ring = bpy.props.PointerProperty(type=ModProRing)
    bpy.utils.register_class(MODPRO_OT_radial_around)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_radial_around)
    del bpy.types.Object.modpro_ring
    bpy.utils.unregister_class(ModProRing)
