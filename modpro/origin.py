# Mako Mesh — Exact origin and alignment
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Exact origin and alignment.

On procedural parts the origin is pinned to a point of the part's box (anchor)
or to a fixed offset, so it stays right when the parameters change.
"""

import bmesh
import bpy
from bpy.props import EnumProperty
from mathutils import Matrix, Vector

from .placement import selection_frame
from .props import rebuild, ANCHOR_INDEX

BOX_KINDS = {'CUBE', 'PLANE', 'VENT', 'SLOT', 'C_RECT'}
UNIFORM_PROPS = ('radius', 'radius_top', 'minor_radius', 'height', 'corner_radius', 'shaft_length', 'frame')


# ---------------------------------------------------------------------------
# Reading the geometry in local coordinates
# ---------------------------------------------------------------------------

def local_points(obj):
    if obj.type == 'MESH':
        if obj.mode == 'EDIT':
            return [v.co.copy() for v in bmesh.from_edit_mesh(obj.data).verts]
        return [v.co.copy() for v in obj.data.vertices]
    if obj.type == 'CURVE':
        pts = []
        for sp in obj.data.splines:
            if sp.type == 'BEZIER':
                pts += [p.co.copy() for p in sp.bezier_points]
            else:
                pts += [p.co.xyz.copy() for p in sp.points]
        return pts
    return [Vector(c) for c in obj.bound_box]


def bounds(pts):
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def world_anchor(obj, anchor):
    """Base/Top mean the world's bottom/top: on a part turned upside down (local Z pointing down) the local MIN/MAX
    on Z are swapped, so "Top" never lands on the bottom."""
    ax, ay, az = anchor
    try:
        zw = (obj.matrix_world.to_3x3() @ Vector((0.0, 0.0, 1.0))).z
    except (AttributeError, TypeError):
        return anchor
    if zw < 0 and az in {'MIN', 'MAX'}:
        az = 'MAX' if az == 'MIN' else 'MIN'
    return (ax, ay, az)


def anchor_point(pts, ax, ay, az):
    lo, hi = bounds(pts)
    out = Vector()
    for i, mode in enumerate((ax, ay, az)):
        out[i] = (lo[i], (lo[i] + hi[i]) / 2, hi[i])[ANCHOR_INDEX[mode]]
    return out


# ---------------------------------------------------------------------------
# Moving the origin without moving the part in the world
# ---------------------------------------------------------------------------

def _compensate(obj, local_matrix):
    """Change the object's matrix by M (in local space) keeping the children still in the world."""
    obj.matrix_world = obj.matrix_world @ local_matrix
    inv = local_matrix.inverted()
    for c in obj.children:
        c.matrix_parent_inverse = inv @ c.matrix_parent_inverse


def data_users(obj):
    """Every object using obj's mesh/curve (Alt+D linked duplicates share it). [obj] when it isn't shared."""
    d = getattr(obj, "data", None)
    if d is None or d.users <= 1:
        return [obj]
    us = [o for o in bpy.data.objects if o.data is not None and o.data == d]
    if obj not in us:
        us.append(obj)
    return us


def _compensate_users(obj, local_matrix):
    """_compensate for every object sharing obj's data: they all see the moved data, so they all keep still."""
    for u in data_users(obj):
        _compensate(u, local_matrix)


SHARED_MSG = ("{name}: its mesh is shared with {n} other part(s) (linked duplicates) that have a different "
              "{what}: make it single-user first (Object > Relations > Make Single User)")


def _same(m1, m2, tol=1e-6):
    return all(abs(m1[i][j] - m2[i][j]) <= tol * max(1.0, abs(m2[i][j])) for i in range(4) for j in range(4))


def _transform_data(obj, m):
    if obj.type == 'MESH' and obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(obj.data)
        bmesh.ops.transform(bm, matrix=m, verts=bm.verts)
        bmesh.update_edit_mesh(obj.data)
    else:
        obj.data.transform(m)
        if hasattr(obj.data, "update"):         # meshes; curves / lattices have no update()
            obj.data.update()
        else:
            obj.data.update_tag()


def set_origin(obj, p=None, anchor=None, keep=True):
    """p: local point (current coordinates) that becomes the origin.
    anchor: (x, y, z) in MIN/CENTER/MAX; with keep on a procedural part, it stays pinned."""
    _plain_if_edited(obj)
    pts = local_points(obj)
    if not pts:
        return False
    if anchor is not None and p is None:
        p = anchor_point(pts, *anchor)
    s = obj.modpro
    live = s.live and s.kind != 'NONE' and obj.mode == 'OBJECT'
    h = getattr(obj, "modpro_hist", None) if obj.type == 'MESH' else None

    if h is not None and len(h.steps) and (not live or obj.mode == 'EDIT'):
        # part with History: shift the base and the topology edits, then rebuild
        from . import history
        history.record_manual(obj)
        m = Matrix.Translation(-p)
        h.base_shift = Vector(h.base_shift) - p
        for st in h.steps:
            if st.mesh is not None:
                st.mesh.transform(m)
        history.replay(obj, check_manual=False)
        _compensate_users(obj, Matrix.Translation(p))
        return True

    if not live:
        if obj.type in {'MESH', 'CURVE'}:
            _transform_data(obj, Matrix.Translation(-p))
            _compensate_users(obj, Matrix.Translation(p))
            return True
        return False

    lo_before, _ = bounds(pts)
    if anchor is not None and keep:
        s.origin_offset = (0, 0, 0)
        s.anchor_x, s.anchor_y, s.anchor_z = anchor
        s.anchor_on = True
    else:
        # back to the "raw" geometry: measure how far it was shifted and store the new offset
        s.anchor_on = False
        s.origin_offset = (0, 0, 0)
        rebuild(obj)
        lo_gen, _ = bounds(local_points(obj))
        shift_old = lo_gen - lo_before
        s.origin_offset = shift_old + p
    rebuild(obj)
    lo_after, _ = bounds(local_points(obj))
    _compensate_users(obj, Matrix.Translation(lo_before - lo_after))
    return True


ORIGIN_MODES = [
    ('CENTER', "Center", "Center of the part's bounding box"),
    ('BASE', "Base", "Center of the base (bottom)"),
    ('TOP', "Top", "Center of the top"),
    ('POINT', "Chosen Point", "Use the X/Y/Z point chosen in the panel"),
    ('CURSOR', "Cursor 3D", "Origin exactly at the 3D cursor"),
    ('SELECTION', "Selection", "Center of the selection (Edit Mode)"),
    ('WORLD', "World Origin", "Origin at point 0,0,0"),
]


class MODPRO_OT_origin(bpy.types.Operator):
    """Place the origin at an exact point without moving the part"""
    bl_idname = "modpro.origin"
    bl_label = "Origin"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=ORIGIN_MODES)

    @classmethod
    def description(cls, context, props):
        return next(m[2] for m in ORIGIN_MODES if m[0] == props.mode)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'MESH', 'CURVE'}

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        active = context.active_object
        if self.mode == 'SELECTION':
            if context.mode != 'EDIT_MESH':
                self.report({'WARNING'}, "Enter Edit Mode and select where the origin goes")
                return {'CANCELLED'}
            bm = bmesh.from_edit_mesh(active.data)
            sel = [v.co.copy() for v in bm.verts if v.select]
            if not sel:
                self.report({'WARNING'}, "Nothing selected")
                return {'CANCELLED'}
            if not len(active.modpro_hist.steps):
                active.modpro.live = False
            lo, hi = bounds(sel)
            set_origin(active, p=(lo + hi) / 2)
            return {'FINISHED'}

        objs = [o for o in context.selected_objects if o.type in {'MESH', 'CURVE'}] or [active]
        if active in objs:                       # the active part first: it decides for its shared data
            objs.remove(active)
            objs.insert(0, active)
        done_data = set()
        for o in objs:
            if o.get("modpro_cutter") is not None and o != active:
                continue
            if o.data is not None:
                if o.data.as_pointer() in done_data:
                    continue                     # shared mesh: moved once, every user already kept still
                done_data.add(o.data.as_pointer())
            mw_inv = o.matrix_world.inverted()
            if self.mode == 'CENTER':
                set_origin(o, anchor=('CENTER', 'CENTER', 'CENTER'), keep=ui.origin_keep)
            elif self.mode == 'BASE':
                set_origin(o, anchor=world_anchor(o, ('CENTER', 'CENTER', 'MIN')), keep=ui.origin_keep)
            elif self.mode == 'TOP':
                set_origin(o, anchor=world_anchor(o, ('CENTER', 'CENTER', 'MAX')), keep=ui.origin_keep)
            elif self.mode == 'POINT':
                set_origin(o, anchor=(ui.origin_x, ui.origin_y, ui.origin_z), keep=ui.origin_keep)
            elif self.mode == 'CURSOR':
                set_origin(o, p=mw_inv @ context.scene.cursor.location)
            elif self.mode == 'WORLD':
                set_origin(o, p=mw_inv @ Vector((0, 0, 0)))
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Align
# ---------------------------------------------------------------------------

def _bake_if_history(obj):
    if obj.type == 'MESH' and len(obj.modpro_hist.steps):
        from . import history
        history.record_manual(obj)
        history.bake(obj)


def _plain_if_edited(obj):
    """A live part edited by hand is a plain mesh from here on: its sizes no longer describe it."""
    from .props import still_generated
    if obj.type == 'MESH' and obj.modpro.live and not len(obj.modpro_hist.steps) and not still_generated(obj):
        obj.modpro.live = False


def _apply_scale(obj):
    """Apply the object's scale to its data. Returns a message (str) when it can't be done (shared data whose
    users have different scales, or a procedural part sharing its mesh); else None / True."""
    sc = obj.scale.copy()
    if all(abs(c - 1) < 1e-9 for c in sc):
        return
    _plain_if_edited(obj)
    users = data_users(obj)
    if len(users) > 1:
        s0 = obj.modpro
        if s0.live and s0.kind != 'NONE':
            return SHARED_MSG.format(name=obj.name, n=len(users) - 1, what="set of parameters")
        if any(any(abs(a - b) > 1e-6 * max(1.0, abs(b)) for a, b in zip(u.scale, sc)) for u in users):
            return SHARED_MSG.format(name=obj.name, n=len(users) - 1, what="scale")
        # every user has the same scale: apply it once to the shared data, reset it on all of them
        _bake_if_history(obj)
        obj.modpro.live = False
        m = Matrix.Diagonal(sc).to_4x4()
        _transform_data(obj, m)
        for u in users:
            u.modpro.live = False
            loc, rot, _ = u.matrix_world.decompose()
            u.matrix_world = Matrix.Translation(loc) @ rot.to_matrix().to_4x4()
            for c in u.children:
                c.matrix_parent_inverse = m @ c.matrix_parent_inverse
        return None
    if obj.type == 'MESH' and len(obj.modpro_hist.steps):       # the History stays: the scale is its next step
        from . import history
        history.record_manual(obj)
        m = Matrix.Diagonal(sc).to_4x4()
        _transform_data(obj, m)
        if m.determinant() < 0:
            obj.data.flip_normals()
        loc, rot, _ = obj.matrix_world.decompose()
        obj.matrix_world = Matrix.Translation(loc) @ rot.to_matrix().to_4x4()
        for c in obj.children:
            c.matrix_parent_inverse = m @ c.matrix_parent_inverse
        history.record_manual(obj)
        return None
    _bake_if_history(obj)
    s = obj.modpro
    uniform = abs(sc.x - sc.y) < 1e-6 and abs(sc.y - sc.z) < 1e-6
    if s.live and s.kind != 'NONE' and (s.kind in BOX_KINDS or uniform):
        live_ok = True
        if s.kind in BOX_KINDS:
            s.size_x *= sc.x
            s.size_y *= sc.y
            if s.kind == 'CUBE':
                s.size_z *= sc.z
            else:
                s.height *= sc.z
                if s.kind in {'VENT'}:
                    s.frame *= min(sc.x, sc.y)
                if s.kind == 'C_RECT':
                    s.corner_radius *= min(sc.x, sc.y)
        else:
            for prop in UNIFORM_PROPS:
                setattr(s, prop, getattr(s, prop) * sc.x)
            if s.kind.startswith('C_') and obj.type == 'CURVE':
                obj.data.bevel_depth *= sc.x
        s.origin_offset = Vector(s.origin_offset) * sc.x if uniform else Vector(
            (s.origin_offset[0] * sc.x, s.origin_offset[1] * sc.y, s.origin_offset[2] * sc.z))
        m = Matrix.Diagonal(sc).to_4x4()
        mw = obj.matrix_world.copy()
        loc, rot, _ = mw.decompose()
        obj.matrix_world = Matrix.Translation(loc) @ rot.to_matrix().to_4x4()
        for c in obj.children:
            c.matrix_parent_inverse = m @ c.matrix_parent_inverse
        rebuild(obj)
        return live_ok
    s.live = False
    m = Matrix.Diagonal(sc).to_4x4()
    _transform_data(obj, m)
    loc, rot, _ = obj.matrix_world.decompose()
    obj.matrix_world = Matrix.Translation(loc) @ rot.to_matrix().to_4x4()
    for c in obj.children:
        c.matrix_parent_inverse = m @ c.matrix_parent_inverse


def _rebase(obj, new_mw, new_for=None):
    """Change the object's matrix keeping the geometry and the children still in the world.
    Shared data: new_for(user) gives each user's new matrix; it is done once only when every user needs the same
    change of its data. Returns a message (str) when it can't be done."""
    delta = new_mw.inverted() @ obj.matrix_world
    users = data_users(obj)
    plan = [(obj, new_mw)]
    if len(users) > 1:
        if new_for is None:
            return SHARED_MSG.format(name=obj.name, n=len(users) - 1, what="placement")
        for u in users:
            if u == obj:
                continue
            nm = new_for(u)
            if not _same(nm.inverted() @ u.matrix_world, delta):
                return SHARED_MSG.format(name=obj.name, n=len(users) - 1, what="rotation or scale")
            plan.append((u, nm))
    _bake_if_history(obj)
    _transform_data(obj, delta)
    for u, nm in plan:
        u.matrix_world = nm
        for c in u.children:
            c.matrix_parent_inverse = delta @ c.matrix_parent_inverse
    return None


ALIGN_ACTIONS = [
    ('TO_CURSOR', "Part to Cursor", "Move the part (by its origin) to the 3D cursor"),
    ('DROP', "Drop to Floor", "Rest the lowest point of the part on the ground (Z = 0)"),
    ('ORIENT', "Orient to Selection", "Rotate the part's axes to follow the selected face (Z = normal)"),
    ('APPLY_SCALE', "Apply Scale", "Reset scale without changing size (bevel and thickness stay correct)"),
    ('APPLY_ROT', "Apply Rotation", "Reset rotation without rotating the part"),
    ('RESET_ROT', "Straighten Up", "Reset object rotation (the part rotates with it)"),
]


class MODPRO_OT_align(bpy.types.Operator):
    """Align the part"""
    bl_idname = "modpro.align"
    bl_label = "Align"
    bl_options = {'REGISTER', 'UNDO'}

    action: EnumProperty(name="Action", items=ALIGN_ACTIONS)

    @classmethod
    def description(cls, context, props):
        return next(a[2] for a in ALIGN_ACTIONS if a[0] == props.action)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'MESH', 'CURVE'}

    def execute(self, context):
        active = context.active_object
        objs = [o for o in context.selected_objects if o.type in {'MESH', 'CURVE'}] or [active]
        a = self.action
        if a == 'ORIENT':
            if context.mode != 'EDIT_MESH':
                self.report({'WARNING'}, "Enter Edit Mode and select the reference face")
                return {'CANCELLED'}
            fr = selection_frame(active)
            if fr is None:
                self.report({'WARNING'}, "Nothing selected")
                return {'CANCELLED'}
            m, _w, _d = fr
            loc, _rot, sc = active.matrix_world.decompose()
            rot = m.to_3x3().normalized()
            why = _rebase(active, Matrix.Translation(loc) @ rot.to_4x4() @ Matrix.Diagonal(sc).to_4x4())
            if why:
                self.report({'WARNING'}, why)
                return {'CANCELLED'}
            active.modpro.live = False
            return {'FINISHED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        warn = []
        done_data = set()
        for o in objs:
            if a in {'APPLY_SCALE', 'APPLY_ROT'} and o.data is not None:
                if o.data.as_pointer() in done_data:
                    continue                     # shared data already applied once for all its users
                done_data.add(o.data.as_pointer())
            if a == 'TO_CURSOR':
                o.matrix_world.translation = context.scene.cursor.location
            elif a == 'DROP':
                zs = [(o.matrix_world @ Vector(c)).z for c in o.bound_box]
                o.matrix_world.translation.z -= min(zs)
            elif a == 'APPLY_SCALE':
                why = _apply_scale(o)
                if isinstance(why, str):
                    warn.append(why)
            elif a == 'APPLY_ROT':
                def _no_rot(u):
                    loc, _rot, sc = u.matrix_world.decompose()
                    return Matrix.Translation(loc) @ Matrix.Diagonal(sc).to_4x4()
                if len(data_users(o)) > 1 and o.modpro.live and o.modpro.kind != 'NONE':
                    warn.append(SHARED_MSG.format(name=o.name, n=len(data_users(o)) - 1, what="set of parameters"))
                    continue
                why = _rebase(o, _no_rot(o), new_for=_no_rot)
                if why:
                    warn.append(why)
                else:
                    for u in data_users(o):
                        u.modpro.live = False
            elif a == 'RESET_ROT':
                o.rotation_euler = (0, 0, 0)
                o.rotation_quaternion = (1, 0, 0, 0)
        if warn:
            self.report({'WARNING'}, warn[0] + (f" (+{len(warn) - 1} more)" if len(warn) > 1 else ""))
        return {'FINISHED'}


CURSOR_MODES = [
    ('CENTER', "Center", "Center of the part's bounding box"),
    ('BASE', "Base", "Center of the base (bottom)"),
    ('TOP', "Top", "Center of the top"),
    ('POINT', "Chosen Point", "Use the X/Y/Z point chosen in the panel"),
    ('ORIGIN', "Part Origin", "Exactly at the part's origin"),
    ('SELECTION', "Selection", "Center of the selection (Edit Mode); aligns to the face normal"),
    ('WORLD', "World Origin", "Back to 0,0,0"),
]


def _objects_world_bounds(objs):
    pts = []
    for o in objs:
        pts += [o.matrix_world @ p for p in local_points(o)] or [o.matrix_world @ Vector(c) for c in o.bound_box]
    return bounds(pts) if pts else (Vector(), Vector())


class MODPRO_OT_cursor(bpy.types.Operator):
    """Place the 3D cursor at an exact point of the part"""
    bl_idname = "modpro.cursor"
    bl_label = "3D Cursor"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=CURSOR_MODES)
    align: bpy.props.BoolProperty(name="Align Rotation", default=False)

    @classmethod
    def description(cls, context, props):
        return "3D cursor: " + next(m[2] for m in CURSOR_MODES if m[0] == props.mode)

    def invoke(self, context, event):
        self.align = context.window_manager.modpro_ui.cursor_align
        return self.execute(context)

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        cur = context.scene.cursor
        obj = context.active_object
        if self.mode == 'WORLD':
            cur.location = (0, 0, 0)
            if self.align:
                cur.rotation_euler = (0, 0, 0)
            return {'FINISHED'}
        if obj is None:
            self.report({'WARNING'}, "No active object")
            return {'CANCELLED'}
        rot = obj.matrix_world.to_quaternion()
        if self.mode == 'ORIGIN':
            loc = obj.matrix_world.translation.copy()
        elif self.mode == 'SELECTION':
            if context.mode != 'EDIT_MESH':
                self.report({'WARNING'}, "Enter Edit Mode and select where the cursor goes")
                return {'CANCELLED'}
            fr = selection_frame(obj)
            if fr is None:
                self.report({'WARNING'}, "Nothing selected")
                return {'CANCELLED'}
            bm = bmesh.from_edit_mesh(obj.data)
            sel = [v.co.copy() for v in bm.verts if v.select]
            lo, hi = bounds(sel)
            loc = obj.matrix_world @ ((lo + hi) / 2)
            rot = fr[0].to_quaternion()
        else:
            anchor = {'CENTER': ('CENTER', 'CENTER', 'CENTER'), 'BASE': ('CENTER', 'CENTER', 'MIN'),
                      'TOP': ('CENTER', 'CENTER', 'MAX'),
                      'POINT': (ui.cursor_x, ui.cursor_y, ui.cursor_z)}[self.mode]
            others = [o for o in context.selected_objects if o.type in {'MESH', 'CURVE'}]
            if len(others) > 1 and context.mode == 'OBJECT':
                # several parts: use the box of all of them together (world axes)
                lo, hi = _objects_world_bounds(others)
                loc = Vector([(lo[i], (lo[i] + hi[i]) / 2, hi[i])[ANCHOR_INDEX[anchor[i]]] for i in range(3)])
                rot = None
            else:
                pts = local_points(obj)
                if not pts:
                    return {'CANCELLED'}
                loc = obj.matrix_world @ anchor_point(pts, *world_anchor(obj, anchor))
        cur.location = loc
        if self.align and rot is not None:
            mode = cur.rotation_mode
            cur.rotation_mode = 'QUATERNION'
            cur.rotation_quaternion = rot
            cur.rotation_mode = mode
        return {'FINISHED'}


classes = (MODPRO_OT_origin, MODPRO_OT_align, MODPRO_OT_cursor)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
