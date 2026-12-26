"""Instant Cut (SpeedCut-like): draw a rectangle, a circle or a freehand shape over a part and it is cut right away.

The shape is pushed through the part along the view (the cutter is a prism that follows the view's perspective) and
becomes a regular Mako cutter: it uses the Cuts settings (Cut / Union / Intersect / Slice / Panel, seam bevel), can be
moved later, and Apply Cuts bakes it. R / C / F (or Tab) switch rectangle / circle / freehand while drawing, Ctrl
snaps the rectangle to a square, Esc / right click cancels.
"""

from math import cos, pi, sin

import bmesh
import bpy
from bpy.props import EnumProperty, IntProperty
from bpy_extras import view3d_utils
from mathutils import Vector

SHAPES = [('RECT', "Rectangle", "Drag a rectangle"), ('CIRCLE', "Circle", "Drag from the center out"),
          ('FREE', "Freehand", "Draw a closed shape")]


def outline_2d(shape, a, b, segments=32, square=False):
    """Screen outline of a rectangle (corner a to b) or circle (center a, radius |b-a|)."""
    a, b = Vector(a), Vector(b)
    if shape == 'CIRCLE':
        r = (b - a).length
        return [a + Vector((cos(2 * pi * k / segments), sin(2 * pi * k / segments))) * r for k in range(segments)]
    if square:
        d = b - a
        s = max(abs(d.x), abs(d.y))
        b = a + Vector((s if d.x >= 0 else -s, s if d.y >= 0 else -s))
    return [Vector((a.x, a.y)), Vector((b.x, a.y)), Vector((b.x, b.y)), Vector((a.x, b.y))]


def simplify(pts, min_dist=6.0):
    out = []
    for p in pts:
        if not out or (Vector(p) - out[-1]).length >= min_dist:
            out.append(Vector(p))
    if len(out) > 2 and (out[0] - out[-1]).length < min_dist:
        out.pop()
    return out


def depth_range(target, origin, direction, margin=0.1):
    """Distances along a ray that cover the part's box, with a margin."""
    bb = [target.matrix_world @ Vector(c) for c in target.bound_box]
    ts = [(p - origin).dot(direction) for p in bb]
    span = max(max(ts) - min(ts), 1e-4)
    return min(ts) - span * margin, max(ts) + span * margin


def build_cutter(context, target, rays, name="Instant Cutter"):
    """rays: [(origin, direction)] around the shape (world). Makes a closed prism mesh through the part."""
    if len(rays) < 3:
        return None
    o0 = sum((Vector(o) for o, _d in rays), Vector()) / len(rays)
    d0 = sum((Vector(d).normalized() for _o, d in rays), Vector()).normalized()
    t0, t1 = depth_range(target, o0, d0)
    if max((Vector(o) - o0).length for o, _d in rays) < 1e-6:     # perspective: never start behind the eye
        t0 = max(t0, 1e-3)

    def at(o, d, t):            # the point of ray (o, d) at depth t along the view axis d0 (from o0)
        d = Vector(d).normalized()
        return Vector(o) + d * ((t - (Vector(o) - o0).dot(d0)) / max(d.dot(d0), 1e-3))
    near = [at(o, d, t0) for o, d in rays]
    far = [at(o, d, t1) for o, d in rays]
    n = len(rays)
    center = sum(near + far, Vector()) / (2 * n)
    verts = [p - center for p in near + far]
    faces = [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
    faces.append(tuple(reversed(range(n))))
    faces.append(tuple(range(n, 2 * n)))
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(v) for v in verts], [], faces)
    me.validate()
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    me.update()
    cutter = bpy.data.objects.new(name, me)
    for coll in (target.users_collection or [context.collection]):
        coll.objects.link(cutter)
    cutter.location = center
    return cutter


def cut_with_rays(context, target, rays):
    """Build the cutter and cut the part with the current Cuts settings. Returns the cutter."""
    from .hs_tools import _style_cutter, apply_cut_mode
    cutter = build_cutter(context, target, rays)
    if cutter is None:
        return None
    context.view_layer.update()
    _style_cutter(cutter, target)
    ui = context.window_manager.modpro_ui
    apply_cut_mode(context, target, cutter, ui.cut_operation, ui.cut_gap)
    return cutter


def rays_from_screen(region, rv3d, pts):
    return [(view3d_utils.region_2d_to_origin_3d(region, rv3d, p), view3d_utils.region_2d_to_vector_3d(region, rv3d, p))
            for p in pts]


class MODPRO_OT_instant_cut(bpy.types.Operator):
    """Instant Cut: draw a rectangle, circle or freehand shape over the part and it is cut through right away (a
regular Mako cutter, movable later). R / C / F switch shapes, Ctrl = square, Esc = cancel"""
    bl_idname = "modpro.instant_cut"
    bl_label = "Instant Cut"
    bl_options = {'REGISTER', 'UNDO'}

    shape: EnumProperty(name="Shape", items=SHAPES, default='RECT')
    segments: IntProperty(name="Circle Sides", default=32, min=3, max=256)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        target = context.active_object
        from .hs_tools import CUTTER_TAG
        if target.get(CUTTER_TAG) is not None:
            self.report({'WARNING'}, "Select the part to cut, not a cutter")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.target_name = target.name
        self.a = None
        self.pts = []
        self.mouse = Vector((event.mouse_region_x, event.mouse_region_y))
        self.square = False
        self._handle = None
        try:
            self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        except Exception:
            pass
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _header(self, context):
        if context.area is not None:
            names = {'RECT': "Rectangle", 'CIRCLE': "Circle", 'FREE': "Freehand"}
            context.area.header_text_set(f"Instant Cut: {names[self.shape]}  |  drag to draw · R / C / F or Tab = "
                                         f"shape · Ctrl = square · Esc = cancel")
        if context.area is not None:
            context.area.tag_redraw()

    def _outline(self):
        if self.shape == 'FREE':
            return simplify(self.pts)
        if self.a is None:
            return []
        return outline_2d(self.shape, self.a, self.mouse, self.segments, self.square)

    def _draw(self):
        pts = self._outline()
        if len(pts) < 2:
            return
        try:
            import gpu
            from gpu_extras.batch import batch_for_shader
            sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            gpu.state.blend_set('ALPHA')
            sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
            sh.uniform_float("lineWidth", 2.0)
            sh.uniform_float("color", (0.94, 0.27, 0.27, 0.95))
            loop = [(p.x, p.y, 0) for p in pts]
            lines = []
            for i in range(len(loop)):
                lines += [loop[i], loop[(i + 1) % len(loop)]]
            batch_for_shader(sh, 'LINES', {"pos": lines}).draw(sh)
            gpu.state.blend_set('NONE')
        except Exception:
            pass

    def _end(self, context):
        if self._handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        context.window.cursor_modal_restore()
        if context.area is not None:
            context.area.header_text_set(None)
            context.area.tag_redraw()

    def modal(self, context, event):
        self.square = event.ctrl
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or \
                (event.alt and 'MOUSE' in event.type and event.type != 'MOUSEMOVE'):
            return {'PASS_THROUGH'}
        if event.value == 'PRESS' and event.type in {'R', 'C', 'F', 'TAB'}:
            order = ['RECT', 'CIRCLE', 'FREE']
            self.shape = {'R': 'RECT', 'C': 'CIRCLE', 'F': 'FREE'}.get(
                event.type, order[(order.index(self.shape) + 1) % 3])
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE':
            self.mouse = Vector((event.mouse_region_x, event.mouse_region_y))
            if self.a is not None and self.shape == 'FREE':
                self.pts.append(self.mouse.copy())
            if context.area is not None:
                context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self.a = Vector((event.mouse_region_x, event.mouse_region_y))
            self.pts = [self.a.copy()]
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.a is not None:
            pts = self._outline()
            target = bpy.data.objects.get(self.target_name)
            big = len(pts) >= 3 and max((p - pts[0]).length for p in pts) > 6
            self._end(context)
            if target is None or not big:
                return {'CANCELLED'}
            cutter = cut_with_rays(context, target, rays_from_screen(context.region, context.region_data, pts))
            if cutter is None:
                return {'CANCELLED'}
            for o in context.selected_objects:
                o.select_set(False)
            target.select_set(True)
            context.view_layer.objects.active = target
            return {'FINISHED'}
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_instant_cut,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
