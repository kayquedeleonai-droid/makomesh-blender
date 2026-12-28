# Mako Mesh — Snap and align between parts
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Snap & align between parts."""

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from mathutils import Matrix, Vector

from .placement import _frame

AXES = [('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")]
AX = {'X': 0, 'Y': 1, 'Z': 2}


def world_bounds(obj):
    """Exact world box, measured on the real points as the Align tab does (a turned part's local box corners
    would make it look bigger)."""
    from .alignment import world_bounds as exact
    return exact(obj, bpy.context.evaluated_depsgraph_get())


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


def _eval_mesh(obj, dg):
    """The part as you see it (with its modifiers): (evaluated object, mesh) — free with oe.to_mesh_clear()."""
    oe = obj.evaluated_get(dg)
    return oe, oe.to_mesh()


def _poly_frame(obj, dg, index):
    """World frame (center, normal, tangent) of one face of the part as you see it (Object Mode), or None."""
    oe, me = _eval_mesh(obj, dg)
    try:
        if me is None or not (0 <= index < len(me.polygons)):
            return None
        mw = obj.matrix_world
        nm = mw.to_3x3().inverted_safe().transposed()
        p = me.polygons[index]
        c = mw @ p.center
        n = (nm @ p.normal).normalized()
        vs = [mw @ me.vertices[i].co for i in p.vertices]
        k = max(range(len(vs)), key=lambda i: (vs[(i + 1) % len(vs)] - vs[i]).length)
        return c, n, vs[(k + 1) % len(vs)] - vs[k]
    finally:
        oe.to_mesh_clear()


def _facing_poly(obj, dg, toward):
    """The face of `obj` that looks most toward the world point `toward` (then the biggest): Face to Face with no
    face picked (run from a script, or Repeat Last)."""
    oe, me = _eval_mesh(obj, dg)
    try:
        if me is None or not len(me.polygons):
            return -1
        mw = obj.matrix_world
        nm = mw.to_3x3().inverted_safe().transposed()
        best, key = -1, None
        for p in me.polygons:
            c = mw @ p.center
            d = toward - c
            if d.length < 1e-9:
                continue
            k = (round((nm @ p.normal).normalized().dot(d.normalized()), 3), p.area)
            if key is None or k > key:
                best, key = p.index, k
        return best
    finally:
        oe.to_mesh_clear()


def _poly_outline(obj, dg, index):
    oe, me = _eval_mesh(obj, dg)
    try:
        if me is None or not (0 <= index < len(me.polygons)):
            return []
        mw = obj.matrix_world
        vs = [mw @ me.vertices[i].co for i in me.polygons[index].vertices]
        out = []
        for i in range(len(vs)):
            out += [vs[i], vs[(i + 1) % len(vs)]]
        return out
    finally:
        oe.to_mesh_clear()


def _mesh_parts(context):
    return [o for o in context.selected_objects if o.type == 'MESH']


class MODPRO_OT_face_to_face(bpy.types.Operator):
    """Snap a part onto another, face to face. Object Mode (select both parts): click a face on the part to move,
then a face on the target. Edit Mode with both parts: select a face on each (target = active) and run it"""
    bl_idname = "modpro.face_to_face"
    bl_label = "Face to Face"
    bl_options = {'REGISTER', 'UNDO'}

    rotate: BoolProperty(name="Align Rotation", default=True)
    flip: BoolProperty(name="Face to Face", default=True, description="Faces touch each other (normals opposite)")
    gap: FloatProperty(name="Gap", default=0.0, subtype='DISTANCE')
    spin: FloatProperty(name="Spin", default=0.0, subtype='ANGLE', description="Rotate around the contact normal")
    # Object Mode: the two faces you clicked (face index of the part as you see it). Empty = the faces that look at
    # each other (the mover = the selected part that isn't active, the target = the active one)
    mover: StringProperty(name="Part to Move", default="", options={'HIDDEN'})
    mover_face: IntProperty(name="Face", default=-1, options={'HIDDEN'})
    target: StringProperty(name="Target", default="", options={'HIDDEN'})
    target_face: IntProperty(name="Target Face", default=-1, options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        if context.mode == 'EDIT_MESH':
            if len(context.objects_in_mode) >= 2:
                return True
            cls.poll_message_set("Edit both parts (select them, then Tab) and pick a face on each, or use it in "
                                 "Object Mode")
            return False
        if context.mode == 'OBJECT':
            if len(_mesh_parts(context)) >= 2:
                return True
            cls.poll_message_set("Select two parts: the one to move and the target")
            return False
        cls.poll_message_set("Face to Face works in Object Mode or Edit Mode")
        return False

    def _move(self, o, fs, ft):
        cs, ns, ts = fs
        ct, nt, tt = ft
        want_n = -nt if self.flip else nt
        if self.rotate:
            rs = _frame(ns, ts if ts is not None else Vector((1, 0, 0)))
            rt = _frame(want_n, tt if tt is not None else Vector((1, 0, 0)))
            spin = Matrix.Rotation(self.spin, 3, 'Z')
            r = (rt @ spin @ rs.transposed()).to_4x4()
        else:
            r = Matrix.Identity(4)
        dest = ct + nt * self.gap
        o.matrix_world = Matrix.Translation(dest) @ r @ Matrix.Translation(-cs) @ o.matrix_world

    def execute(self, context):
        if context.mode == 'EDIT_MESH':
            return self._execute_edit(context)
        return self._execute_object(context)

    def _execute_object(self, context):
        parts = _mesh_parts(context)
        target = bpy.data.objects.get(self.target) if self.target else None
        if target is None or target not in parts:
            target = context.active_object if context.active_object in parts else (parts[-1] if parts else None)
        mover = bpy.data.objects.get(self.mover) if self.mover else None
        movers = [mover] if mover is not None and mover in parts and mover is not target else \
            [o for o in parts if o is not target]
        if target is None or not movers:
            self.report({'WARNING'}, "Select two parts: the one to move and the target")
            return {'CANCELLED'}
        dg = context.evaluated_depsgraph_get()
        tcen = sum((o.matrix_world.translation for o in movers), Vector()) / len(movers)
        ti = self.target_face if (self.target_face >= 0 and target.name == self.target) else \
            _facing_poly(target, dg, tcen)
        ft = _poly_frame(target, dg, ti)
        if ft is None:
            self.report({'WARNING'}, f"{target.name} has no face to snap onto")
            return {'CANCELLED'}
        done = 0
        for o in movers:
            fi = self.mover_face if (self.mover_face >= 0 and o.name == self.mover) else _facing_poly(o, dg, ft[0])
            fs = _poly_frame(o, dg, fi)
            if fs is None:
                continue
            self._move(o, fs, ft)
            done += 1
        if not done:
            self.report({'WARNING'}, "The part to move has no face")
            return {'CANCELLED'}
        return {'FINISHED'}

    def _execute_edit(self, context):
        target = context.active_object
        movers = [o for o in context.objects_in_mode if o != target]
        ft = _face_frame(target)
        if ft is None:
            self.report({'WARNING'}, "Select a face on the target (active) part")
            return {'CANCELLED'}
        done = 0
        for o in movers:
            fs = _face_frame(o)
            if fs is None:
                continue
            self._move(o, fs, ft)
            done += 1
        if not done:
            self.report({'WARNING'}, "Select a face on the part to move too")
            return {'CANCELLED'}
        return {'FINISHED'}

    # ---- Object Mode: click a face on the part to move, then on the target ------------------------------------
    def invoke(self, context, event):
        if context.mode == 'EDIT_MESH' or context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        from .edgetools import overlay_on
        self.parts = _mesh_parts(context)
        self.mover, self.mover_face, self.target, self.target_face = "", -1, "", -1
        overlay_on()
        self._hover(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _pick(self, context, event):
        """(part, face index) under the mouse, among the selected parts."""
        from bpy_extras import view3d_utils as VU
        region, rv3d = context.region, context.region_data
        if region is None or rv3d is None:
            return None, -1
        co = (event.mouse_region_x, event.mouse_region_y)
        o = VU.region_2d_to_origin_3d(region, rv3d, co)
        d = VU.region_2d_to_vector_3d(region, rv3d, co).normalized()
        dg = context.evaluated_depsgraph_get()
        names = {p.name for p in self.parts}
        for _i in range(32):                                  # look through parts that aren't selected
            hit, loc, _n, idx, ob, _m = context.scene.ray_cast(dg, o, d)
            if not hit:
                return None, -1
            if ob is not None and ob.original.name in names:
                return ob.original, idx
            o = loc + d * 1e-4
        return None, -1

    def _hover(self, context, event):
        from .edgetools import _overlay, hud, WHITE, GREY, GOLD
        ob, idx = self._pick(context, event)
        first = not self.mover
        if ob is not None and not first and ob.name == self.mover:
            ob = None
        dg = context.evaluated_depsgraph_get()
        lines = []
        if self.mover:
            lines += _poly_outline(bpy.data.objects[self.mover], dg, self.mover_face)
        if ob is not None:
            lines += _poly_outline(ob, dg, idx)
        _overlay["lines"], _overlay["color"] = lines, (0.35, 0.85, 1.0, 1.0)
        step = "Click a face on the part to MOVE" if first else f"Click a face on the TARGET ({self.mover} moves)"
        hud(event, [("FACE TO FACE", WHITE, 12), (step, GOLD, 11),
                    ("Esc / right-click cancel · then Gap and Spin in Adjust Last Operation", GREY, 9.5)])
        if context.area is not None:
            context.area.header_text_set(f"Face to Face: {step.lower()} · Esc cancel")
            context.area.tag_redraw()

    def _finish(self, context):
        from .edgetools import overlay_off
        overlay_off()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        if context.area is None:
            self._finish(context)
            return {'CANCELLED'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            self._hover(context, event)
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._finish(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            ob, idx = self._pick(context, event)
            if ob is None or idx < 0:
                self.report({'INFO'}, "Click a face of one of the selected parts")
                return {'RUNNING_MODAL'}
            if not self.mover:
                self.mover, self.mover_face = ob.name, idx
                self._hover(context, event)
                return {'RUNNING_MODAL'}
            if ob.name == self.mover:
                self.report({'INFO'}, "Now click a face on the other part (the target)")
                return {'RUNNING_MODAL'}
            self.target, self.target_face = ob.name, idx
            self._finish(context)
            return self.execute(context)
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_align_to, MODPRO_OT_distribute, MODPRO_OT_face_to_face)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
