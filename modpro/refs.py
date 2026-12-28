# Mako Mesh — Photo references and blueprints placed in their views at real scale
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Photo references / blueprints: drop images, they land in the right view (front, side, top...) behind your model,
at real scale (click two points of a known length), with opacity, lock and only-in-its-view."""

import os
from math import radians

import bpy
import gpu
from bpy.props import CollectionProperty, EnumProperty, FloatProperty, StringProperty
from bpy_extras import view3d_utils
from bpy_extras.io_utils import ImportHelper
from gpu_extras.batch import batch_for_shader
from mathutils import Euler, Vector
from mathutils.geometry import intersect_line_plane

REF_KEY = "modpro_ref"

VIEWS = {
    # rotation of the image empty (its +Z faces the viewer of that view)
    'FRONT': (90, 0, 0), 'BACK': (90, 0, 180), 'RIGHT': (90, 0, 90), 'LEFT': (90, 0, -90),
    'TOP': (0, 0, 0), 'BOTTOM': (180, 0, 0),
}
VIEW_ITEMS = [('FRONT', "Front", ""), ('BACK', "Back", ""), ('RIGHT', "Right / Side", ""), ('LEFT', "Left", ""),
              ('TOP', "Top", ""), ('BOTTOM', "Bottom", "")]
WORDS = [
    ('FRONT', ("front", "frente", "frontal", "fwd")),
    ('BACK', ("back", "rear", "tras", "traseira", "costas")),
    ('LEFT', ("left", "esquerda", "esq")),
    ('RIGHT', ("right", "direita", "dir", "side", "lado", "lateral", "profile", "perfil")),
    ('TOP', ("top", "cima", "topo", "planta", "plan")),
    ('BOTTOM', ("bottom", "baixo", "under", "embaixo")),
]
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".exr", ".hdr", ".tga"}


def guess_view(filename, default='FRONT'):
    base = os.path.splitext(os.path.basename(filename))[0].lower().replace("-", "_").replace(" ", "_")
    tokens = set(base.split("_"))
    for view, words in WORDS:
        if any(w in tokens for w in words):
            return view
    for view, words in WORDS:                   # looser: inside a longer word ("carfront")
        if any(len(w) > 3 and w in base for w in words):
            return view
    return default


def references():
    return [o for o in bpy.data.objects if o.get(REF_KEY)]


def add_reference(context, image, view='FRONT', width=None, opacity=0.5):
    if width is None:
        from .measure import real_unit
        width = 4.0 if real_unit(context.scene) is None else 1.0
    name = f"Ref {view.title()} · {image.name}"
    e = bpy.data.objects.new(name, None)
    coll = bpy.data.collections.get("Mako References")
    if coll is None:
        coll = bpy.data.collections.new("Mako References")
        context.scene.collection.children.link(coll)
    coll.objects.link(e)
    e.empty_display_type = 'IMAGE'
    e.data = image
    e.empty_display_size = width
    e.empty_image_offset = (-0.5, -0.5)
    e.empty_image_depth = 'BACK'
    e.use_empty_image_alpha = True
    e.color = (1, 1, 1, opacity)
    e.show_empty_image_only_axis_aligned = view in VIEWS
    e.show_empty_image_perspective = True
    e.show_empty_image_orthographic = True
    e.rotation_euler = Euler([radians(a) for a in VIEWS.get(view, (90, 0, 0))])
    e.hide_select = True
    e.hide_render = True
    e[REF_KEY] = view
    return e


def plane_point(ref, origin, direction):
    """Where a ray hits the reference image plane (world)."""
    mw = ref.matrix_world
    n = (mw.to_3x3() @ Vector((0, 0, 1))).normalized()
    return intersect_line_plane(origin, origin + direction, mw.translation, n)


def scale_reference(ref, p1, p2, length):
    """Scale so the distance p1-p2 becomes `length`, keeping p1 where it is."""
    d = (Vector(p2) - Vector(p1)).length
    if d < 1e-9 or length <= 0:
        return False
    f = length / d
    ref.empty_display_size *= f
    p1 = Vector(p1)
    ref.location = p1 + (ref.location - p1) * f
    return True


def move_point_to(ref, p, target):
    ref.location = ref.location + (Vector(target) - Vector(p))


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class MODPRO_OT_ref_add(bpy.types.Operator, ImportHelper):
    """Add photo references / blueprints. Pick one or more images: names with front, side, top… go to that view"""
    bl_idname = "modpro.ref_add"
    bl_label = "Add References"
    bl_options = {'REGISTER', 'UNDO'}

    filter_glob: StringProperty(default="*.png;*.jpg;*.jpeg;*.tif;*.tiff;*.bmp;*.webp;*.tga;*.exr;*.hdr",
                                options={'HIDDEN'})
    files: CollectionProperty(type=bpy.types.OperatorFileListElement, options={'HIDDEN', 'SKIP_SAVE'})
    directory: StringProperty(subtype='DIR_PATH', options={'HIDDEN', 'SKIP_SAVE'})
    view: EnumProperty(name="View", items=[('AUTO', "From File Name", "front/side/top in the name")] + VIEW_ITEMS,
                       default='AUTO')
    opacity: FloatProperty(name="Opacity", default=0.5, min=0.05, max=1.0, subtype='FACTOR')

    def execute(self, context):
        paths = [os.path.join(self.directory, f.name) for f in self.files if f.name] if self.files else []
        if not paths and self.filepath:
            paths = [self.filepath]
        paths = [p for p in paths if os.path.splitext(p)[1].lower() in IMAGE_EXT and os.path.isfile(p)]
        if not paths:
            self.report({'WARNING'}, "Pick image files")
            return {'CANCELLED'}
        made = []
        for p in paths:
            img = bpy.data.images.load(p, check_existing=True)
            view = guess_view(p) if self.view == 'AUTO' else self.view
            made.append(add_reference(context, img, view, opacity=self.opacity))
        self.report({'INFO'}, ", ".join(f"{m[REF_KEY].title()}: {m.data.name}" for m in made))
        return {'FINISHED'}


def _draw_pick(op, context):
    pts = list(op.points) + ([op.hover] if op.hover is not None else [])
    if not pts:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    if len(pts) > 1:
        gpu.state.line_width_set(2.5)
        b = batch_for_shader(shader, 'LINES', {"pos": pts[:2]})
        shader.uniform_float("color", (1.0, 0.82, 0.25, 1))
        b.draw(shader)
    gpu.state.point_size_set(10)
    b = batch_for_shader(shader, 'POINTS', {"pos": pts})
    shader.uniform_float("color", (1, 1, 1, 1))
    b.draw(shader)
    gpu.state.point_size_set(1)
    gpu.state.line_width_set(1)
    gpu.state.blend_set('NONE')


class MODPRO_OT_ref_pick(bpy.types.Operator):
    """Click on the reference: two points of a known length to set the real scale, or one point to move to the origin"""
    bl_idname = "modpro.ref_pick"
    bl_label = "Pick on Reference"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=[('SCALE', "Scale by 2 Points", ""), ('ORIGIN', "Point to Origin", "")])
    ref: StringProperty(name="Reference", )

    @classmethod
    def description(cls, context, props):
        if props.mode == 'ORIGIN':
            return "Click a point of the reference (e.g. a wheel center): the image moves so it sits at the world origin"
        return "Click the two ends of something you know the size of, then type its real length: the image is scaled to match"

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and bool(references())

    def invoke(self, context, event):
        r = bpy.data.objects.get(self.ref) if self.ref else None
        if r is None:
            r = _visible_ref(context)
        if r is None:
            self.report({'WARNING'}, "Add a reference first")
            return {'CANCELLED'}
        self.ref = r.name
        self.points, self.hover = [], None
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_pick, (self, context), 'WINDOW', 'POST_VIEW')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(
            "Click 2 points of a known length · Esc cancels" if self.mode == 'SCALE' else
            "Click the point that should go to the origin · Esc cancels")
        return {'RUNNING_MODAL'}

    def _hit(self, context, event):
        r = bpy.data.objects.get(self.ref)
        mouse = (event.mouse_region_x, event.mouse_region_y)
        o = view3d_utils.region_2d_to_origin_3d(context.region, context.region_data, mouse)
        d = view3d_utils.region_2d_to_vector_3d(context.region, context.region_data, mouse)
        return plane_point(r, o, d)

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        context.workspace.status_text_set(None)
        context.area.tag_redraw()

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            self.hover = self._hit(context, event)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            p = self._hit(context, event)
            if p is None:
                return {'RUNNING_MODAL'}
            self.points.append(p)
            r = bpy.data.objects.get(self.ref)
            if self.mode == 'ORIGIN':
                self._end(context)
                move_point_to(r, p, (0, 0, 0))
                return {'FINISHED'}
            if len(self.points) == 2:
                self._end(context)
                ui = context.window_manager.modpro_ui
                ui.ref_p1, ui.ref_p2 = self.points[0], self.points[1]
                bpy.ops.modpro.ref_scale('INVOKE_DEFAULT', ref=self.ref)
                return {'FINISHED'}
            context.area.tag_redraw()
        return {'RUNNING_MODAL'}


def _visible_ref(context):
    act = context.active_object
    if act is not None and act.get(REF_KEY):
        return act
    rv = context.region_data
    refs = [r for r in references() if not r.hide_get() and not r.hide_viewport]
    if rv is not None and refs:
        view_dir = (rv.view_rotation @ Vector((0, 0, -1))).normalized()
        return max(refs, key=lambda r: -(r.matrix_world.to_3x3() @ Vector((0, 0, 1))).normalized().dot(view_dir))
    return refs[0] if refs else None


class MODPRO_OT_ref_scale(bpy.types.Operator):
    """Type the real length between the two points you clicked"""
    bl_idname = "modpro.ref_scale"
    bl_label = "Real Length"
    bl_options = {'REGISTER', 'UNDO'}

    ref: StringProperty(name="Reference", )
    length: FloatProperty(name="Real Length", default=1.0, min=1e-5, subtype='DISTANCE', unit='LENGTH', precision=4)

    def invoke(self, context, event):
        ui = context.window_manager.modpro_ui
        self.length = (Vector(ui.ref_p2) - Vector(ui.ref_p1)).length or 1.0
        return context.window_manager.invoke_props_dialog(self, width=260)

    def execute(self, context):
        r = bpy.data.objects.get(self.ref)
        ui = context.window_manager.modpro_ui
        if r is None or not scale_reference(r, ui.ref_p1, ui.ref_p2, self.length):
            return {'CANCELLED'}
        from .measure import fmt
        self.report({'INFO'}, f"{r.name}: scaled to {fmt(context.scene, self.length)}")
        return {'FINISHED'}


class MODPRO_OT_ref_action(bpy.types.Operator):
    """Reference actions"""
    bl_idname = "modpro.ref_action"
    bl_label = "Reference"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name="Name", default="")
    action: EnumProperty(name="Action", items=[('REMOVE', "Remove", ""), ('FLIP', "Flip", ""), ('SELECT', "Select to Move", ""),
                                ('HIDE_ALL', "Hide All", ""), ('SHOW_ALL', "Show All", ""), ('LOCK_ALL', "Lock All", "")])

    @classmethod
    def description(cls, context, props):
        return {'REMOVE': "Remove this reference", 'FLIP': "Mirror the image left/right",
                'SELECT': "Unlock and select it to move/rotate (G, R)", 'HIDE_ALL': "Hide every reference",
                'SHOW_ALL': "Show every reference", 'LOCK_ALL': "Lock every reference (can't be clicked by accident)"
                }[props.action]

    def execute(self, context):
        r = bpy.data.objects.get(self.name) if self.name else None
        if self.action == 'REMOVE' and r is not None:
            img = r.data
            bpy.data.objects.remove(r)
            if img is not None and img.users == 0:
                bpy.data.images.remove(img)
        elif self.action == 'FLIP' and r is not None:
            r.scale.x = -r.scale.x
        elif self.action == 'SELECT' and r is not None:
            if context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
            r.hide_select = False
            for o in context.selected_objects:
                o.select_set(False)
            r.hide_set(False)
            r.select_set(True)
            context.view_layer.objects.active = r
        elif self.action in {'HIDE_ALL', 'SHOW_ALL'}:
            for x in references():
                x.hide_set(self.action == 'HIDE_ALL')
        elif self.action == 'LOCK_ALL':
            for x in references():
                x.hide_select = True
                x.select_set(False)
        return {'FINISHED'}


classes = (MODPRO_OT_ref_add, MODPRO_OT_ref_pick, MODPRO_OT_ref_scale, MODPRO_OT_ref_action)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
