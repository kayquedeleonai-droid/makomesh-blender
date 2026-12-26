"""Snap & align between parts."""

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from mathutils import Matrix, Vector

from .placement import _frame

AXES = [('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")]
AX = {'X': 0, 'Y': 1, 'Z': 2}


def world_bounds(obj):
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _move_world(obj, delta):
    obj.matrix_world = Matrix.Translation(delta) @ obj.matrix_world


ALIGN_MODES = [
    ('MIN', "Min", "Line up the minimum sides"),
    ('CENTER', "Center", "Line up the centers"),
    ('MAX', "Max", "Line up the maximum sides"),
    ('ON_MAX', "Next to +", "Place against the + side of the target (touching)"),
    ('ON_MIN', "Next to −", "Place against the − side of the target (touching)"),
]


class MODPRO_OT_align_to(bpy.types.Operator):
    """Align the selected parts to the active part (or to the 3D cursor) on one axis"""
    bl_idname = "modpro.align_to"
    bl_label = "Align to Active"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Axis", items=AXES, default='X')
    mode: EnumProperty(name="Mode", items=ALIGN_MODES, default='CENTER')
    gap: FloatProperty(name="Gap", default=0.0, subtype='DISTANCE', description="Space left when placing next to")
    to_cursor: BoolProperty(name="To 3D Cursor", default=False)

    @classmethod
    def description(cls, context, props):
        return f"{next(m[2] for m in ALIGN_MODES if m[0] == props.mode)} on {props.axis}"

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.active_object is not None

    def execute(self, context):
        i = AX[self.axis]
        active = context.active_object
        if self.to_cursor:
            c = context.scene.cursor.location
            tlo, thi = c.copy(), c.copy()
            movers = list(context.selected_objects)
        else:
            tlo, thi = world_bounds(active)
            movers = [o for o in context.selected_objects if o != active]
        if not movers:
            self.report({'WARNING'}, "Select the parts to move, then the target last")
            return {'CANCELLED'}
        for o in movers:
            lo, hi = world_bounds(o)
            if self.mode == 'MIN':
                d = tlo[i] - lo[i]
            elif self.mode == 'MAX':
                d = thi[i] - hi[i]
            elif self.mode == 'CENTER':
                d = (tlo[i] + thi[i]) / 2 - (lo[i] + hi[i]) / 2
            elif self.mode == 'ON_MAX':
                d = thi[i] + self.gap - lo[i]
            else:
                d = tlo[i] - self.gap - hi[i]
            delta = Vector()
            delta[i] = d
            _move_world(o, delta)
        return {'FINISHED'}


class MODPRO_OT_distribute(bpy.types.Operator):
    """Space the selected parts evenly along an axis (the two ends stay put)"""
    bl_idname = "modpro.distribute"
    bl_label = "Distribute"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Axis", items=AXES, default='X')
    by: EnumProperty(name="By", default='GAPS', items=[
        ('GAPS', "Equal Gaps", "Same empty space between parts"),
        ('CENTERS', "Equal Centers", "Same distance between centers")])

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and len(context.selected_objects) >= 3

    def execute(self, context):
        i = AX[self.axis]
        objs = []
        for o in context.selected_objects:
            lo, hi = world_bounds(o)
            objs.append((o, lo[i], hi[i]))
        objs.sort(key=lambda t: (t[1] + t[2]) / 2)
        n = len(objs)
        if self.by == 'CENTERS':
            c0 = (objs[0][1] + objs[0][2]) / 2
            c1 = (objs[-1][1] + objs[-1][2]) / 2
            for k, (o, lo, hi) in enumerate(objs[1:-1], 1):
                target = c0 + (c1 - c0) * k / (n - 1)
                d = Vector()
                d[i] = target - (lo + hi) / 2
                _move_world(o, d)
        else:
            total = objs[-1][2] - objs[0][1]
            widths = sum(hi - lo for _o, lo, hi in objs)
            gap = (total - widths) / (n - 1)
            cursor = objs[0][2] + gap
            for o, lo, hi in objs[1:-1]:
                d = Vector()
                d[i] = cursor - lo
                _move_world(o, d)
                cursor += (hi - lo) + gap
        return {'FINISHED'}


def _face_frame(obj):
    """World frame (center, normal, tangent) of the selected faces of an object in Edit Mode."""
    bm = bmesh.from_edit_mesh(obj.data)
    faces = [f for f in bm.faces if f.select]
    if not faces:
        verts = [v for v in bm.verts if v.select]
        if not verts:
            return None
        mw = obj.matrix_world
        c = sum((mw @ v.co for v in verts), Vector()) / len(verts)
        n = sum((v.normal for v in verts), Vector())
        n = (mw.to_3x3().inverted_safe().transposed() @ n).normalized()
        return c, n, None
    mw = obj.matrix_world
    nm = mw.to_3x3().inverted_safe().transposed()
    tot = sum(f.calc_area() for f in faces) or 1.0
    c = sum((mw @ f.calc_center_median() * f.calc_area() for f in faces), Vector()) / tot
    n = (nm @ sum((f.normal * f.calc_area() for f in faces), Vector())).normalized()
    big = max(faces, key=lambda f: f.calc_area())
    e = max(big.edges, key=lambda e: e.calc_length())
    t = (mw @ e.verts[1].co) - (mw @ e.verts[0].co)
    return c, n, t


class MODPRO_OT_face_to_face(bpy.types.Operator):
    """Snap a part onto another face to face. In Edit Mode with both parts: select a face on the part to move
    and a face on the target (target = active)"""
    bl_idname = "modpro.face_to_face"
    bl_label = "Face to Face"
    bl_options = {'REGISTER', 'UNDO'}

    rotate: BoolProperty(name="Align Rotation", default=True)
    flip: BoolProperty(name="Face to Face", default=True, description="Faces touch each other (normals opposite)")
    gap: FloatProperty(name="Gap", default=0.0, subtype='DISTANCE')
    spin: FloatProperty(name="Spin", default=0.0, subtype='ANGLE', description="Rotate around the contact normal")

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and len(context.objects_in_mode) >= 2

    def execute(self, context):
        target = context.active_object
        movers = [o for o in context.objects_in_mode if o != target]
        ft = _face_frame(target)
        if ft is None:
            self.report({'WARNING'}, "Select a face on the target (active) part")
            return {'CANCELLED'}
        ct, nt, tt = ft
        done = 0
        for o in movers:
            fs = _face_frame(o)
            if fs is None:
                continue
            cs, ns, ts = fs
            want_n = -nt if self.flip else nt
            if self.rotate:
                rs = _frame(ns, ts if ts is not None else Vector((1, 0, 0)))
                rt = _frame(want_n, tt if tt is not None else Vector((1, 0, 0)))
                spin = Matrix.Rotation(self.spin, 3, 'Z')
                r = (rt @ spin @ rs.transposed()).to_4x4()
            else:
                r = Matrix.Identity(4)
            dest = ct + nt * self.gap
            m = Matrix.Translation(dest) @ r @ Matrix.Translation(-cs)
            o.matrix_world = m @ o.matrix_world
            done += 1
        if not done:
            self.report({'WARNING'}, "Select a face on the part to move too")
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (MODPRO_OT_align_to, MODPRO_OT_distribute, MODPRO_OT_face_to_face)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
