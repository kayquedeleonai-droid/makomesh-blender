"""Mako transform gizmo for Edit Mode (vertex / edge / face), Maya style.

Clean, big handles at the selection: move arrows, plane squares, free-move centre, rotation rings and scale
boxes, colored X red / Y green / Z blue. Oriented to the component (normal and edge direction, like Maya's
"Component" axis), the part (Local) or the World. Each handle drives Blender's transform, so snapping, typed
values and the History (moves are recorded as editable steps) all keep working."""

from math import pi

import bpy
import bmesh
from bpy.props import EnumProperty
from mathutils import Matrix, Vector

AXIS_COLORS = ((0.95, 0.3, 0.32), (0.45, 0.85, 0.3), (0.3, 0.55, 1.0))
HIGHLIGHT = (1.0, 0.85, 0.2)
MAX_VERTS = 400_000


def selection_frame(obj, orient='NORMAL'):
    """(world matrix of the gizmo, number of selected verts) for the Edit Mode selection, or (None, 0)."""
    bm = bmesh.from_edit_mesh(obj.data)
    if len(bm.verts) > MAX_VERTS:
        return None, 0
    verts = [v for v in bm.verts if v.select]
    if not verts:
        return None, 0
    mw = obj.matrix_world
    centre = mw @ (sum((v.co for v in verts), Vector()) / len(verts))
    if orient == 'GLOBAL':
        rot = Matrix.Identity(3)
    elif orient == 'LOCAL':
        rot = mw.to_3x3().normalized()
    else:
        rot = component_axes(bm, mw, verts)
    m = rot.to_4x4()
    m.translation = centre
    return m, len(verts)


def component_axes(bm, mw, verts):
    """Maya-like component axes: Z = average normal, X = the main edge direction of the selection."""
    m3 = mw.to_3x3()
    n3 = m3.inverted_safe().transposed()
    faces = [f for f in bm.faces if f.select]
    edges = [e for e in bm.edges if e.select]
    if faces:
        n = sum((f.normal * f.calc_area() for f in faces), Vector())
    else:
        n = sum((v.normal for v in verts), Vector())
    n = (n3 @ n)
    if n.length < 1e-9:
        n = Vector((0, 0, 1))
    z = n.normalized()
    x = None
    if edges:
        best = max(edges, key=lambda e: e.calc_length())
        x = m3 @ (best.verts[1].co - best.verts[0].co)
    elif faces:
        f = max(faces, key=lambda f: f.calc_area())
        e = max(f.edges, key=lambda e: e.calc_length())
        x = m3 @ (e.verts[1].co - e.verts[0].co)
    if x is None or x.length < 1e-9 or abs(x.normalized().dot(z)) > 0.99:
        ref = Vector((0, 0, 1)) if abs(z.z) < 0.9 else Vector((1, 0, 0))
        x = ref.cross(z)
    x = (x - z * x.dot(z)).normalized()
    y = z.cross(x)
    return Matrix((x, y, z)).transposed()


def _orient_type(orient):
    return {'NORMAL': 'NORMAL', 'LOCAL': 'LOCAL', 'GLOBAL': 'GLOBAL'}[orient]


class MODPRO_GGT_transform(bpy.types.GizmoGroup):
    bl_idname = "MODPRO_GGT_transform"
    bl_label = "Mako Transform Gizmo"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'WINDOW'
    bl_options = {'3D', 'PERSISTENT', 'SHOW_MODAL_ALL'}

    @classmethod
    def poll(cls, context):
        ui = getattr(context.window_manager, "modpro_ui", None)
        if ui is None or not ui.gizmo_on or context.mode != 'EDIT_MESH':
            return False
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def _op(self, gz, idname, **props):
        try:
            op = gz.target_set_operator(idname)
        except Exception as e:      # never break the whole gizmo
            print("Mako gizmo:", e)
            return None
        for k, v in props.items():
            try:
                setattr(op, k, v)
            except Exception as e:
                print("Mako gizmo:", k, e)
        return op

    def _new(self, kind, fallback=None, **attrs):
        try:
            gz = self.gizmos.new(kind)
        except Exception:
            gz = self.gizmos.new(fallback)
        for k, v in attrs.items():
            try:
                setattr(gz, k, v)
            except Exception as e:
                print("Mako gizmo:", kind, k, e)
        return gz

    def setup(self, context):
        ui = context.window_manager.modpro_ui
        orient = _orient_type(ui.gizmo_orient)
        self.move, self.plane, self.rot, self.scale = [], [], [], []
        for i in range(3):
            col = AXIS_COLORS[i]
            # move arrow
            gz = self._new("GIZMO_GT_arrow_3d", color=col, color_highlight=HIGHLIGHT, alpha=0.95,
                           alpha_highlight=1.0, line_width=3.0, scale_basis=1.15)
            self.move.append(gz)
            # plane square: moves on the two other axes
            gz = self._new("GIZMO_GT_primitive_3d", "GIZMO_GT_dial_3d", draw_style='PLANE', color=col,
                           color_highlight=HIGHLIGHT, alpha=0.5, alpha_highlight=0.9, scale_basis=0.1)
            self.plane.append(gz)
            # rotation ring
            gz = self._new("GIZMO_GT_dial_3d", draw_options={'CLIP'}, color=col, color_highlight=HIGHLIGHT,
                           alpha=0.85, alpha_highlight=1.0, line_width=3.0, scale_basis=0.95)
            self.rot.append(gz)
            # scale box at the end of a short stem
            gz = self._new("GIZMO_GT_arrow_3d", draw_style='BOX', color=col, color_highlight=HIGHLIGHT,
                           alpha=0.95, alpha_highlight=1.0, length=0.0, scale_basis=0.62)
            self.scale.append(gz)
        # centre: free move in the view plane
        self.centre = self._new("GIZMO_GT_move_3d", draw_options={'FILL_SELECT', 'ALIGN_VIEW'},
                                color=(0.9, 0.9, 0.92), color_highlight=HIGHLIGHT, alpha=0.6,
                                alpha_highlight=1.0, scale_basis=0.16)
        self._op(self.centre, "transform.translate", release_confirm=True)
        # uniform scale ring around the centre
        self.uniform = self._new("GIZMO_GT_dial_3d", draw_options={'ANGLE_START_Y'}, color=(0.85, 0.85, 0.88),
                                 color_highlight=HIGHLIGHT, alpha=0.5, alpha_highlight=1.0, scale_basis=0.3)
        self._op(self.uniform, "transform.resize", release_confirm=True)
        self._rebind(orient)
        self._orient = ui.gizmo_orient

    def refresh(self, context):
        ui = context.window_manager.modpro_ui
        if ui.gizmo_orient != self._orient:          # orientation changed: rebind the operators
            self._rebind(_orient_type(ui.gizmo_orient))
            self._orient = ui.gizmo_orient

    def _rebind(self, orient):
        for i in range(3):
            axes = tuple(k == i for k in range(3))
            plane = tuple(k != i for k in range(3))
            self._op(self.move[i], "transform.translate", constraint_axis=axes, orient_type=orient,
                     release_confirm=True)
            self._op(self.plane[i], "transform.translate", constraint_axis=plane, orient_type=orient,
                     release_confirm=True)
            self._op(self.rot[i], "transform.rotate", orient_axis="XYZ"[i], constraint_axis=axes,
                     orient_type=orient, release_confirm=True)
            self._op(self.scale[i], "transform.resize", constraint_axis=axes, orient_type=orient,
                     release_confirm=True)

    def draw_prepare(self, context):
        ui = context.window_manager.modpro_ui
        o = context.active_object
        m, n = selection_frame(o, ui.gizmo_orient) if o is not None else (None, 0)
        show = m is not None
        mode = ui.gizmo_mode
        size = ui.gizmo_size
        axis_rot = (Matrix.Rotation(pi / 2, 4, 'Y'), Matrix.Rotation(-pi / 2, 4, 'X'), Matrix.Identity(4))
        for i in range(3):
            # arrows point along +Z of their matrix: turn Z onto X / Y / Z
            mi = m @ axis_rot[i] if show else None
            for gz, on in ((self.move[i], mode in {'ALL', 'MOVE'}), (self.rot[i], mode in {'ALL', 'ROTATE'}),
                           (self.scale[i], mode in {'ALL', 'SCALE'})):
                gz.hide = not (show and on)
                if not gz.hide:
                    gz.matrix_basis = mi
                    gz.scale_basis = {id(self.move[i]): 1.15, id(self.rot[i]): 0.95,
                                      id(self.scale[i]): 0.62}[id(gz)] * size
            # plane square sits between the two other axes
            pg = self.plane[i]
            pg.hide = not (show and mode in {'ALL', 'MOVE'})
            if not pg.hide:
                pm = mi.copy()
                pm.translation = m.translation
                pg.matrix_basis = pm
                pg.matrix_offset = Matrix.Translation(_plane_offset(i, size))
                pg.scale_basis = 0.1 * size
        for gz, on in ((self.centre, mode in {'ALL', 'MOVE'}), (self.uniform, mode in {'ALL', 'SCALE'})):
            gz.hide = not (show and on)
            if not gz.hide:
                gz.matrix_basis = Matrix.Translation(m.translation)
        self.centre.scale_basis = 0.16 * size
        self.uniform.scale_basis = 0.3 * size


def _plane_offset(i, size):
    """Offset of a plane square inside its own (rotated) frame: half-way along its two in-plane axes."""
    d = 0.32 * size
    return Vector((d, d, 0.0)) if i == 2 else (Vector((-d, d, 0.0)) if i == 0 else Vector((d, -d, 0.0)))


class MODPRO_OT_gizmo_mode(bpy.types.Operator):
    """Mako gizmo: move, rotate, scale or all in one"""
    bl_idname = "modpro.gizmo_mode"
    bl_label = "Gizmo Mode"

    mode: EnumProperty(items=[('ALL', "All", ""), ('MOVE', "Move", ""), ('ROTATE', "Rotate", ""),
                              ('SCALE', "Scale", "")])

    def execute(self, context):
        context.window_manager.modpro_ui.gizmo_mode = self.mode
        for win in context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
        return {'FINISHED'}


classes = (MODPRO_GGT_transform, MODPRO_OT_gizmo_mode)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
