# Mako Mesh — Simple mechanical rigs for parts: hinges, slides, pistons, cars
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Rig: simple mechanical rigs for parts (no armatures): hinges, slides, pistons, cars, and one control panel.

Every mechanism is an axis empty (where and which way) with a child empty that turns or slides; the parts are
parented to the child. A driver moves the child from the mechanism's own values (Open 0-1, Angle / Distance), or
from a shared group control (e.g. one "Aileron" slider for both wings, factor +1 / -1)."""

from math import radians

import bpy
import bmesh
from bpy.props import BoolProperty, EnumProperty, FloatProperty, StringProperty
from mathutils import Matrix, Vector

RIG_KEY = "modpro_rig"
CONTROLS = "Mako Rig Controls"
COLL = "Mako Rig"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _coll(context):
    c = bpy.data.collections.get(COLL)
    if c is None:
        c = bpy.data.collections.new(COLL)
        context.scene.collection.children.link(c)
    return c


def _empty(context, name, matrix, display='SINGLE_ARROW', size=0.3):
    e = bpy.data.objects.new(name, None)
    _coll(context).objects.link(e)
    e.empty_display_type = display
    e.empty_display_size = size
    e.matrix_world = matrix
    return e


def _prop(o, name, value, **ui):
    o[name] = value
    try:
        o.id_properties_ui(name).update(**ui)
    except (TypeError, AttributeError):
        pass


def _parent_keep(child, parent):
    mw = child.matrix_world.copy()
    child.parent = parent
    child.matrix_parent_inverse = parent.matrix_world.inverted()
    child.matrix_world = mw


def _frame(origin, axis, up_hint=None):
    """Matrix with Z along axis at origin."""
    z = axis.normalized()
    ref = up_hint if up_hint is not None and abs(up_hint.normalized().dot(z)) < 0.95 else (
        Vector((0, 0, 1)) if abs(z.z) < 0.95 else Vector((1, 0, 0)))
    x = ref.cross(z).normalized()
    y = z.cross(x)
    m = Matrix((x, y, z)).transposed().to_4x4()
    m.translation = origin
    return m


def controls(context, create=True):
    c = bpy.data.objects.get(CONTROLS)
    if c is None and create:
        c = _empty(context, CONTROLS, Matrix.Identity(4), 'PLAIN_AXES', 0.01)
        c.hide_set(True)
        c.hide_render = True
        c[RIG_KEY] = "CONTROLS"
    return c


def _var(drv, name, target, path, kind='SINGLE_PROP'):
    v = drv.variables.new()
    v.name = name
    v.type = kind
    if kind == 'SINGLE_PROP':
        v.targets[0].id = target
        v.targets[0].data_path = path
    return v


def _drive(owner, path, index, expr, vars_):
    fc = owner.driver_add(path, index)
    drv = fc.driver
    drv.type = 'SCRIPTED'
    for v in list(drv.variables):
        drv.variables.remove(v)
    for name, target, p in vars_:
        _var(drv, name, target, p)
    drv.expression = expr
    return fc


def wire(context, axis):
    """(Re)build the driver of a hinge/slide from its axis empty's values."""
    mover = next((c for c in axis.children if c.get(RIG_KEY) == "MOVER"), None)
    if mover is None:
        return
    kind = axis[RIG_KEY]
    path = "rotation_euler" if kind == 'HINGE' else "location"
    for i in range(3):
        mover.driver_remove(path, i)
    group = axis.get("group", "")
    vars_ = [("a", axis, '["amount"]')]
    if group:
        ctrl = controls(context)
        if group not in ctrl:
            _prop(ctrl, group, 0.0, min=-1.0, max=1.0, soft_min=-1.0, soft_max=1.0, subtype='FACTOR',
                  description=f"Group control: {group}")
        vars_ += [("g", ctrl, f'["{group}"]'), ("f", axis, '["factor"]')]
        expr = "a * g * f"
    else:
        vars_.append(("v", axis, '["open"]'))
        expr = "a * v"
    _drive(mover, path, 2, expr, vars_)


def make_mechanism(context, parts, kind, origin, axis, amount, name=None, group="", factor=1.0, up=None):
    """Hinge (amount = angle) or slide (amount = distance) along/around axis through origin."""
    parent = parts[0].parent
    m = _frame(origin, axis, up)
    label = name or f"{'Hinge' if kind == 'HINGE' else 'Slide'} · {parts[0].name}"
    ax = _empty(context, label, m, 'SINGLE_ARROW', max(axis.length, 0.1) * 0.0 + _size(parts) * 0.35)
    ax[RIG_KEY] = kind
    if parent is not None:
        _parent_keep(ax, parent)
    mover = _empty(context, f"{label} (move)", m, 'CIRCLE' if kind == 'HINGE' else 'CUBE', _size(parts) * 0.12)
    mover[RIG_KEY] = "MOVER"
    mover.parent = ax
    mover.matrix_parent_inverse = Matrix.Identity(4)
    mover.matrix_basis = Matrix.Identity(4)
    if kind == 'HINGE':
        _prop(ax, "amount", amount, subtype='ANGLE', soft_min=-radians(180), soft_max=radians(180),
              description="How far it turns when fully open")
    else:
        _prop(ax, "amount", amount, subtype='DISTANCE', description="How far it slides when fully open")
    _prop(ax, "open", 0.0, min=0.0, max=1.0, soft_min=0.0, soft_max=1.0, subtype='FACTOR',
          description="0 = closed, 1 = open")
    _prop(ax, "factor", factor, min=-2.0, max=2.0, description="How this part follows its group (−1 = opposite)")
    ax["group"] = group
    context.view_layer.update()
    for p in parts:
        p["modpro_rig_parent"] = p.parent.name if p.parent else ""
        _parent_keep(p, mover)
    wire(context, ax)
    return ax


def _size(parts):
    d = max((max(p.dimensions) for p in parts if p.type in {'MESH', 'CURVE'}), default=1.0)
    return d or 1.0


def _edge_axis(context):
    """Axis from the selected vertices/edges in Edit Mode: (origin, direction) in world space."""
    pts = []
    for o in context.objects_in_mode:
        if o.type != 'MESH':
            continue
        bm = bmesh.from_edit_mesh(o.data)
        pts += [o.matrix_world @ v.co for v in bm.verts if v.select]
    if len(pts) < 2:
        return None
    a = pts[0]
    b = max(pts, key=lambda p: (p - a).length)
    if (b - a).length < 1e-6:
        return None
    return (a + b) / 2, (b - a).normalized()


# ---------------------------------------------------------------------------
# Piston and car
# ---------------------------------------------------------------------------

def _tube(name, radius, length, seg=20):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=radius, radius2=radius, depth=length,
                          matrix=Matrix.Translation((0, 0, length / 2)))
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = len(p.vertices) == 4
    return me


def _world_box(o):
    pts = [o.matrix_world @ Vector(c) for c in o.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def piston_pins(base_obj, end_obj):
    """Default attach points: on the outside of both parts, on the side where they are thinnest, so the piston
    is visible right away (pins at the parts' origins put it inside them, found in the robot-arm stress test)."""
    la, ha = _world_box(base_obj)
    lb, hb = _world_box(end_obj)
    ca, cb = (la + ha) / 2, (lb + hb) / 2
    line = cb - ca
    best = None
    for n in (Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 1, 0)), Vector((0, -1, 0)),
              Vector((0, 0, 1)), Vector((0, 0, -1))):
        if line.length > 1e-9 and abs(n.dot(line.normalized())) > 0.7:
            continue                               # along the line: the pins would sit on the parts' ends
        ea = abs(((ha - la) / 2).dot(n))
        eb = abs(((hb - lb) / 2).dot(n))
        cost = ea + eb
        if best is None or cost < best[0]:
            best = (cost, n, ea, eb)
    if best is None:
        return ca, cb
    _c, n, ea, eb = best
    gap = 0.06 * max(line.length, 1e-3)
    # a little in from each part's middle toward the other part, just outside its surface
    a = ca + line * 0.15 + n * (ea + gap)
    b = cb - line * 0.15 + n * (eb + gap)
    return a, b


def make_piston(context, base_obj, end_obj, a, b, radius=None):
    d = (b - a).length
    if d < 1e-6:
        return None
    parts = [o for o in (base_obj, end_obj) if o is not None and o.type in {'MESH', 'CURVE'}]
    thin = min((min(o.dimensions) for o in parts), default=d * 0.2) or d * 0.2
    radius = radius or max(d * 0.05, thin * 0.22)
    coll = _coll(context)
    base = _empty(context, "Piston Base", Matrix.Translation(a), 'SPHERE', radius * 1.6)
    end = _empty(context, "Piston End", Matrix.Translation(b), 'SPHERE', radius * 1.6)
    for e in (base, end):
        e[RIG_KEY] = "PISTON_PIN"
    if base_obj is not None:
        _parent_keep(base, base_obj)
    if end_obj is not None:
        _parent_keep(end, end_obj)
    barrel = bpy.data.objects.new("Piston Barrel", _tube("Piston Barrel", radius, d * 0.62))
    rod = bpy.data.objects.new("Piston Rod", _tube("Piston Rod", radius * 0.55, d * 0.62))
    for ob, pin, target in ((barrel, base, end), (rod, end, base)):
        coll.objects.link(ob)
        ob.parent = pin
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.location = (0, 0, 0)
        c = ob.constraints.new('DAMPED_TRACK')
        c.target = target
        c.track_axis = 'TRACK_Z'
        ob[RIG_KEY] = "PISTON"
        # barrel and rod are each 60% of the pin distance: they always overlap, at any opening
        ob["len0"] = d * 0.62
        fc = ob.driver_add("scale", 2)
        drv = fc.driver
        drv.type = 'SCRIPTED'
        v = drv.variables.new()
        v.name = "d"
        v.type = 'LOC_DIFF'
        v.targets[0].id = base
        v.targets[1].id = end
        _var(drv, "l", ob, '["len0"]')
        drv.expression = "d * 0.6 / l"
    return base, end, barrel, rod


def make_car(context, body, wheels, forward='Y', max_steer=radians(35)):
    mw = body.matrix_world
    rot = mw.to_quaternion().to_matrix().to_4x4()
    fwd_local = {'Y': Vector((0, 1, 0)), '-Y': Vector((0, -1, 0)),
                 'X': Vector((1, 0, 0)), '-X': Vector((-1, 0, 0))}[forward]
    fi = 0 if 'X' in forward else 1                      # the rig axis that points forward
    fwd = (rot.to_3x3() @ fwd_local).normalized()
    bb = [mw @ Vector(c) for c in body.bound_box]
    centre = sum(bb, Vector()) / 8
    low = min(p.z for p in bb + [w.matrix_world @ Vector(c) for w in wheels for c in w.bound_box])
    root_m = rot.copy()
    root_m.translation = Vector((centre.x, centre.y, low))
    root = _empty(context, f"Car Rig · {body.name}", root_m, 'ARROWS', _size([body]) * 0.6)
    root[RIG_KEY] = "CAR"
    _prop(root, "drive", 0.0, subtype='DISTANCE', description="Distance driven: the wheels roll")
    _prop(root, "steer", 0.0, min=-1.0, max=1.0, subtype='FACTOR', description="−1 left · 1 right")
    _prop(root, "max_steer", max_steer, subtype='ANGLE', description="Steering angle at full lock")
    _prop(root, "auto_roll", 1.0, min=0.0, max=1.0, description="1 = wheels also roll when you move the rig")
    root["forward"] = forward
    if body.parent is not None:
        _parent_keep(root, body.parent)
    body["modpro_rig_parent"] = body.parent.name if body.parent else ""
    _parent_keep(body, root)
    context.view_layer.update()
    inv = root.matrix_world.inverted()
    sign = -1.0 if forward.startswith('-') else 1.0
    made = []
    # front wheels = ahead of the middle between the front-most and rear-most wheel (not the body's centre:
    # a tricycle plane has its main wheels ahead of the fuselage's middle)
    w_along = [(inv @ (sum((w.matrix_world @ Vector(c) for c in w.bound_box), Vector()) / 8))[fi] * sign
               for w in wheels]
    mid = (max(w_along) + min(w_along)) / 2 if w_along else 0.0
    for w in wheels:
        wb = [w.matrix_world @ Vector(c) for c in w.bound_box]
        wc = sum(wb, Vector()) / 8
        local = inv @ wc
        # axle = the thinnest side of the wheel, in the rig's axes
        ext = [max((inv @ p)[i] for p in wb) - min((inv @ p)[i] for p in wb) for i in range(3)]
        axle = min(range(3), key=lambda i: ext[i])
        radius = max(e for i, e in enumerate(ext) if i != axle) / 2 or 0.1
        front = local[fi] * sign > mid + 1e-6
        sm = root.matrix_world.copy()
        sm.translation = wc
        steer = _empty(context, f"Steer · {w.name}", sm, 'CIRCLE', radius * 1.2)
        steer[RIG_KEY] = "STEER"
        _parent_keep(steer, root)
        spin = _empty(context, f"Spin · {w.name}", sm, 'PLAIN_AXES', radius * 0.4)
        spin[RIG_KEY] = "SPIN"
        spin.parent = steer
        spin.matrix_parent_inverse = Matrix.Identity(4)
        spin.matrix_basis = Matrix.Identity(4)
        spin["radius"] = radius
        if front:
            _drive(steer, "rotation_euler", 2, "-s * m", [("s", root, '["steer"]'), ("m", root, '["max_steer"]')])
        # rolling forward turns the wheel about its axle; distance = drive + movement of the rig
        dv = [("d", root, '["drive"]'), ("r", spin, '["radius"]'), ("k", root, '["auto_roll"]')]
        fc = _drive(spin, "rotation_euler", axle, "", dv)
        y = fc.driver.variables.new()
        y.name = "y"
        y.type = 'TRANSFORMS'
        y.targets[0].id = root
        y.targets[0].transform_type = 'LOC_X' if fi == 0 else 'LOC_Y'
        y.targets[0].transform_space = 'TRANSFORM_SPACE'
        # positive spin about the axle moves the contact point along -(axle x Z); rolling forward moves it back
        a_vec = Vector([1.0 if i == axle else 0.0 for i in range(3)])
        contact = -(a_vec.cross(Vector((0, 0, 1))))
        k_roll = -contact.dot(fwd_local)
        k_roll = 1.0 if k_roll >= 0 else -1.0
        fc.driver.expression = f"{k_roll} * (d + k * y * {sign}) / r"
        w["modpro_rig_parent"] = w.parent.name if w.parent else ""
        _parent_keep(w, spin)
        made.append((w, front, radius, axle))
    return root, made


# ---------------------------------------------------------------------------
# list / remove
# ---------------------------------------------------------------------------

def mechanisms():
    return [o for o in bpy.data.objects if o.get(RIG_KEY) in {"HINGE", "SLIDE", "CAR"}]


def owner_of(o):
    """The mechanism that moves this object (or the object itself if it is one)."""
    seen = 0
    while o is not None and seen < 20:
        if o.get(RIG_KEY) in {"HINGE", "SLIDE", "CAR"}:
            return o
        if o.get(RIG_KEY) == "MOVER":
            return o.parent
        o = o.parent
        seen += 1
    return None


def remove_mechanism(context, mech):
    """Put the parts back where they are now, without the rig."""
    kids = [c for c in mech.children_recursive]
    parts = [c for c in kids if c.get(RIG_KEY) is None]
    for p in parts:
        mw = p.matrix_world.copy()
        par = bpy.data.objects.get(p.get("modpro_rig_parent", "")) if p.get("modpro_rig_parent") else None
        p.parent = par
        if par is not None:
            p.matrix_parent_inverse = par.matrix_world.inverted()
        p.matrix_world = mw
        if "modpro_rig_parent" in p:
            del p["modpro_rig_parent"]
    for c in [mech] + kids:
        if c.get(RIG_KEY) is not None and c.name in bpy.data.objects:
            if c.animation_data:
                c.animation_data_clear()
            data = c.data
            bpy.data.objects.remove(c)
            if data is not None and data.users == 0:
                bpy.data.meshes.remove(data)
    return len(parts)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class MODPRO_OT_rig_hinge(bpy.types.Operator):
    """Hinge: the selected parts turn around an axis. In Edit Mode, select the hinge edge (or 2 vertices); in Object Mode it turns around the 3D cursor"""
    bl_idname = "modpro.rig_hinge"
    bl_label = "Hinge"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Kind", items=[('HINGE', "Hinge", ""), ('SLIDE', "Slide", "")], default='HINGE')
    axis: EnumProperty(name="Axis", default='X', items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")],
                       description="Part axis to turn around / slide along (Object Mode)")
    angle: FloatProperty(name="Angle", default=radians(90), subtype='ANGLE')
    distance: FloatProperty(name="Distance", default=0.0, subtype='DISTANCE',
                            description="How far it slides (0 = the part's own length)")
    group: StringProperty(name="Group", default="", description="Share one slider with other parts (e.g. Aileron)")
    factor: FloatProperty(name="Factor", default=1.0, min=-2.0, max=2.0)

    @classmethod
    def description(cls, context, props):
        if props.kind == 'SLIDE':
            return ("Slide: the selected parts slide along an axis (drawers, canopies). In Edit Mode, select an edge "
                    "for the direction; in Object Mode it uses the part's axis")
        return ("Hinge: the selected parts turn around an axis (doors, flaps, landing gear). In Edit Mode, select the "
                "hinge edge or 2 vertices; in Object Mode it turns around the 3D cursor")

    @classmethod
    def poll(cls, context):
        return context.active_object is not None and context.mode in {'OBJECT', 'EDIT_MESH'}

    def invoke(self, context, event):
        ui = context.window_manager.modpro_ui
        self.axis = ui.rig_axis
        self.angle = ui.rig_angle
        self.distance = ui.rig_distance
        self.group = ui.rig_group
        self.factor = ui.rig_factor
        return self.execute(context)

    def execute(self, context):
        edge = None
        if context.mode == 'EDIT_MESH':
            edge = _edge_axis(context)
            bpy.ops.object.mode_set(mode='OBJECT')
            if edge is None:
                self.report({'WARNING'}, "Select the hinge edge (or 2 vertices)")
                return {'CANCELLED'}
        parts = [o for o in context.selected_objects if o.get(RIG_KEY) is None] or [context.active_object]
        act = context.active_object
        if edge is not None:
            origin, axis = edge
        else:
            i = "XYZ".index(self.axis)
            axis = (act.matrix_world.to_3x3() @ Vector([1.0 if k == i else 0.0 for k in range(3)])).normalized()
            if self.kind == 'HINGE':
                origin = context.scene.cursor.location.copy()
            else:
                origin = act.matrix_world.translation.copy()
        if self.kind == 'HINGE':
            amount = self.angle
        else:
            amount = self.distance or max(act.dimensions)
        mech = make_mechanism(context, parts, self.kind, origin, axis, amount, group=self.group.strip(),
                              factor=self.factor)
        for o in context.selected_objects:
            o.select_set(False)
        act.select_set(True)
        context.view_layer.objects.active = act
        context.window_manager.modpro_ui.rig_active = mech.name
        return {'FINISHED'}


class MODPRO_OT_rig_piston(bpy.types.Operator):
    """Piston between two parts: the barrel and the rod follow both ends (select the fixed part, then the moving part). Move the two yellow pins to the attach points"""
    bl_idname = "modpro.rig_piston"
    bl_label = "Piston"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and len(context.selected_objects) == 2 and context.active_object is not None

    def execute(self, context):
        end_obj = context.active_object
        base_obj = next(o for o in context.selected_objects if o != end_obj)
        a, b = piston_pins(base_obj, end_obj)
        r = make_piston(context, base_obj, end_obj, a, b)
        if r is None:
            self.report({'WARNING'}, "The two parts are in the same place")
            return {'CANCELLED'}
        for o in context.selected_objects:
            o.select_set(False)
        r[0].select_set(True)
        r[1].select_set(True)
        context.view_layer.objects.active = r[1]
        return {'FINISHED'}


class MODPRO_OT_rig_car(bpy.types.Operator):
    """Car rig: select the wheels, then the body (active). Wheels roll with Drive (and when the rig moves), front wheels steer"""
    bl_idname = "modpro.rig_car"
    bl_label = "Car Rig"
    bl_options = {'REGISTER', 'UNDO'}

    forward: EnumProperty(name="Forward", items=[('Y', "+Y", ""), ('-Y', "-Y", ""), ('X', "+X", ""), ('-X', "-X", "")],
                          default='Y', description="Where the vehicle's nose points, in the body's own axes")
    steer_angle: FloatProperty(name="Max Steer", default=radians(35), subtype='ANGLE')

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.active_object is not None and len(context.selected_objects) >= 2

    def execute(self, context):
        body = context.active_object
        wheels = [o for o in context.selected_objects if o != body and o.type in {'MESH', 'CURVE'}]
        root, made = make_car(context, body, wheels, self.forward, self.steer_angle)
        context.window_manager.modpro_ui.rig_active = root.name
        self.report({'INFO'}, f"{len(made)} wheels, {sum(1 for m in made if m[1])} steering")
        return {'FINISHED'}


class MODPRO_OT_rig_keyframe(bpy.types.Operator):
    """Keyframe every rig control at this frame (animate opening, steering, driving)"""
    bl_idname = "modpro.rig_keyframe"
    bl_label = "Keyframe Controls"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = 0
        for m in mechanisms():
            keys = ["open"] if m[RIG_KEY] in {"HINGE", "SLIDE"} else ["drive", "steer"]
            for k in keys:
                m.keyframe_insert(f'["{k}"]')
                n += 1
        ctrl = controls(context, create=False)
        if ctrl is not None:
            for k in ctrl.keys():
                if isinstance(ctrl[k], float):
                    ctrl.keyframe_insert(f'["{k}"]')
                    n += 1
        self.report({'INFO'}, f"{n} keys at frame {context.scene.frame_current}")
        return {'FINISHED'}


class MODPRO_OT_rig_reset(bpy.types.Operator):
    """Close everything: all Open values, groups, drive and steer back to 0"""
    bl_idname = "modpro.rig_reset"
    bl_label = "Close All"
    bl_options = {'REGISTER', 'UNDO'}

    open_all: BoolProperty(name="Open All", default=False, options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        return "Open everything (all Open values to 1)" if props.open_all else \
            "Close everything: Open values, groups, drive and steer back to 0"

    def execute(self, context):
        v = 1.0 if self.open_all else 0.0
        for m in mechanisms():
            if m[RIG_KEY] in {"HINGE", "SLIDE"}:
                m["open"] = v
            elif not self.open_all:
                m["drive"] = 0.0
                m["steer"] = 0.0
        ctrl = controls(context, create=False)
        if ctrl is not None and not self.open_all:
            for k in ctrl.keys():
                if isinstance(ctrl[k], float):
                    ctrl[k] = 0.0
        for o in bpy.data.objects:
            o.update_tag()
        context.view_layer.update()
        return {'FINISHED'}


class MODPRO_OT_rig_remove(bpy.types.Operator):
    """Remove the mechanism of the active part (or the active mechanism): parts stay where they are, without the rig"""
    bl_idname = "modpro.rig_remove"
    bl_label = "Remove Rig"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name="Name", default="", options={'SKIP_SAVE'})

    def execute(self, context):
        mech = bpy.data.objects.get(self.name) if self.name else owner_of(context.active_object)
        if mech is None:
            self.report({'WARNING'}, "This part has no rig")
            return {'CANCELLED'}
        n = remove_mechanism(context, mech)
        self.report({'INFO'}, f"Rig removed ({n} part(s) kept in place)")
        return {'FINISHED'}


class MODPRO_OT_rig_rewire(bpy.types.Operator):
    """Apply the group / factor change of this mechanism"""
    bl_idname = "modpro.rig_rewire"
    bl_label = "Apply Group"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name="Name", )

    def execute(self, context):
        m = bpy.data.objects.get(self.name)
        if m is None:
            return {'CANCELLED'}
        wire(context, m)
        return {'FINISHED'}


classes = (MODPRO_OT_rig_hinge, MODPRO_OT_rig_piston, MODPRO_OT_rig_car, MODPRO_OT_rig_keyframe,
           MODPRO_OT_rig_reset, MODPRO_OT_rig_remove, MODPRO_OT_rig_rewire)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
