# Mako Mesh — Instant Cut: draw a rectangle, circle or freehand shape and it is cut right away
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Instant Cut (SpeedCut-like): draw a rectangle, a circle or a freehand shape over a part and it is cut right away.

The shape is pushed through the part along the view (the cutter is a prism that follows the view's perspective) and
becomes a regular Mako cutter: it uses the Cuts settings (Cut / Union / Intersect / Slice / Panel, seam bevel), can be
moved later, and Apply Cuts bakes it. R / C / F (or Tab) switch rectangle / circle / freehand while drawing, Ctrl
snaps the rectangle to a square, Esc / right-click cancels.
"""

from math import cos, pi, sin

import bmesh
import bpy
from bpy.props import CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty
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


def _seg_hit(p1, p2, p3, p4):
    """Proper crossing of segments p1-p2 and p3-p4: (t, point) or None."""
    d1 = p2 - p1
    d2 = p4 - p3
    den = d1.x * d2.y - d1.y * d2.x
    if abs(den) < 1e-12:
        return None
    w = p3 - p1
    t = (w.x * d2.y - w.y * d2.x) / den
    u = (w.x * d1.y - w.y * d1.x) / den
    if 1e-9 < t < 1 - 1e-9 and 1e-9 < u < 1 - 1e-9:
        return t, p1 + d1 * t
    return None


def area_2d(pts):
    return 0.5 * sum(pts[i].x * pts[(i + 1) % len(pts)].y - pts[(i + 1) % len(pts)].x * pts[i].y
                     for i in range(len(pts)))


def first_crossing(pts):
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue                                    # neighbours through the closing edge
            h = _seg_hit(a, b, pts[j], pts[(j + 1) % n])
            if h is not None:
                return i, j, h[1]
    return None


def untangle(pts, depth=0):
    """Split a self-crossing closed outline at its crossings into simple loops (a figure 8 becomes two loops)."""
    pts = [Vector(p) for p in pts]
    if len(pts) < 3:
        return []
    if depth >= 64:
        return [pts]
    span = max(max(abs(p.x - pts[0].x) + abs(p.y - pts[0].y) for p in pts), 1e-12)
    n = len(pts)
    for i in range(n):                       # the stroke passes twice through the same point: split there
        for j in range(i + 2, n):
            if (i == 0 and j == n - 1) or abs(pts[i].x - pts[j].x) + abs(pts[i].y - pts[j].y) > span * 1e-7:
                continue
            return untangle(pts[i:j], depth + 1) + untangle(pts[j:] + pts[:i], depth + 1)
    hit = first_crossing(pts)
    if hit is None:
        return [pts]
    i, j, x = hit
    a = [x] + pts[i + 1:j + 1]
    b = [x] + pts[j + 1:] + pts[:i + 1]
    return untangle(a, depth + 1) + untangle(b, depth + 1)


def clean_outline(pts, min_area=40.0):
    """(outline, note): the largest simple loop of a freehand stroke, or ([], reason) when nothing usable is left.
    A self-crossing stroke would make a twisted, zero-volume cutter."""
    pts = [Vector(p) for p in pts]
    if len(pts) < 3:
        return [], "draw a bigger shape"
    loops = [l for l in untangle(pts) if len(l) >= 3]
    if not loops:
        return [], "the shape has no area"
    best = max(loops, key=lambda l: abs(area_2d(l)))
    if abs(area_2d(best)) < min_area:
        return [], "the shape is too thin (no area)"
    note = ""
    if len(loops) > 1:
        note = f"the stroke crossed itself: kept the largest of {len(loops)} loops"
    return best, note


def depth_range(target, origin, direction, margin=0.1):
    """Distances along a ray that cover the part's box, with a margin."""
    bb = [target.matrix_world @ Vector(c) for c in target.bound_box]
    ts = [(p - origin).dot(direction) for p in bb]
    span = max(max(ts) - min(ts), 1e-4)
    return min(ts) - span * margin, max(ts) + span * margin


last_note = ""


def untangle_rays(rays, o0, d0, t):
    """Keep the rays of the largest simple loop of the outline (seen along the view axis d0): a self-crossing
    outline would make a twisted cutter with no volume. Sets last_note when it changed something."""
    global last_note
    last_note = ""
    u = d0.orthogonal().normalized()
    v = d0.cross(u)
    packed = []
    for o, d in rays:
        o, d = Vector(o), Vector(d).normalized()
        p = o + d * ((t - (o - o0).dot(d0)) / max(d.dot(d0), 1e-3))
        packed.append(Vector(((p - o0).dot(u), (p - o0).dot(v), *o, *d)))
    loops0 = untangle(packed)
    if len(loops0) == 1 and len(loops0[0]) == len(packed):
        return rays
    loops = [l for l in untangle(packed) if len(l) >= 3]
    if not loops:
        last_note = "the shape has no area"
        return []
    best = max(loops, key=lambda l: abs(area_2d(l)))
    span = max(max(Vector((a.x - packed[0].x, a.y - packed[0].y)).length for a in packed), 1e-9)
    if abs(area_2d(best)) < span * span * 1e-3:
        last_note = "the shape has no area"
        return []
    last_note = f"the outline crossed itself: kept the largest of {len(loops)} loops"
    return [(Vector(q[2:5]), Vector(q[5:8])) for q in best]


def build_cutter(context, target, rays, name="Instant Cutter", margin=0.1):
    """rays: [(origin, direction)] around the shape (world). Makes a closed prism mesh through the part."""
    if len(rays) < 3:
        return None
    o0 = sum((Vector(o) for o, _d in rays), Vector()) / len(rays)
    d0 = sum((Vector(d).normalized() for _o, d in rays), Vector()).normalized()
    t0, t1 = depth_range(target, o0, d0, margin)
    if max((Vector(o) - o0).length for o, _d in rays) < 1e-6:     # perspective: never start behind the eye
        t0 = max(t0, 1e-3)
    rays = untangle_rays(rays, o0, d0, t0)
    if len(rays) < 3:
        return None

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


def cut_with_rays(context, target, rays, margin=0.1, op=None):
    """Build the cutter and cut the part with the current Cuts settings. Returns the cutter."""
    from .hs_tools import _style_cutter, apply_cut_mode, flush_cut_warnings
    cutter = build_cutter(context, target, rays, margin=margin)
    if cutter is None:
        if op is not None:
            op.report({'WARNING'}, f"Instant Cut: {last_note or 'the shape has no area'}")
        return None
    if last_note and op is not None:
        op.report({'INFO'}, f"Instant Cut: {last_note}")
    context.view_layer.update()
    _style_cutter(cutter, target)
    ui = context.window_manager.modpro_ui
    apply_cut_mode(context, target, cutter, ui.cut_operation, ui.cut_gap)
    flush_cut_warnings(op, target)
    return cutter


def _view(context):
    """(WINDOW region, RegionView3D) of the current 3D view, also when run from the redo panel or a script."""
    reg = context.region
    if reg is not None and reg.type == 'WINDOW' and context.region_data is not None:
        return reg, context.region_data
    area = context.area
    if area is None or area.type != 'VIEW_3D':
        area = next((a for a in context.screen.areas if a.type == 'VIEW_3D'), None) if context.screen else None
    if area is None:
        return None, None
    reg = next((r for r in area.regions if r.type == 'WINDOW'), None)
    return reg, area.spaces.active.region_3d


class MODPRO_PG_cut_point(bpy.types.PropertyGroup):
    co: FloatVectorProperty(size=2)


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
    segments: IntProperty(name="Circle Sides", default=32, min=3, max=256,
                          description="Sides of a circle cut (redo: the circle is rebuilt with this many sides)")
    margin: FloatProperty(name="Depth Margin", default=0.1, min=0.0, max=2.0, subtype='FACTOR',
                          description="How far the cutter reaches past the part's box, front and back")
    smooth: FloatProperty(name="Freehand Smoothing", default=6.0, min=1.0, max=60.0, subtype='PIXEL',
                          description="Freehand points closer than this (pixels) are merged")
    # the drawn shape, in region pixels: lets F9 / redo and scripts run the cut again (execute)
    points: CollectionProperty(type=MODPRO_PG_cut_point, options={'HIDDEN', 'SKIP_SAVE'})
    corner_a: FloatVectorProperty(size=2, options={'HIDDEN', 'SKIP_SAVE'})
    corner_b: FloatVectorProperty(size=2, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.area is not None and context.area.type == 'VIEW_3D'

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.prop(self, "shape")
        if self.shape == 'CIRCLE':
            lay.prop(self, "segments")
        if self.shape == 'FREE':
            lay.prop(self, "smooth")
        lay.prop(self, "margin")

    def _shape_points(self):
        """The outline to cut (region pixels) from the stored properties."""
        if self.shape in {'RECT', 'CIRCLE'} and Vector(self.corner_a) != Vector(self.corner_b):
            return outline_2d(self.shape, self.corner_a, self.corner_b, self.segments), ""
        pts = [Vector(p.co) for p in self.points]
        if self.shape == 'FREE':
            return clean_outline(simplify(pts, self.smooth))
        return pts, ""

    def execute(self, context):
        target = context.active_object
        from .hs_tools import CUTTER_TAG
        if target is None or target.type != 'MESH' or target.get(CUTTER_TAG) is not None:
            self.report({'WARNING'}, "Select the part to cut, not a cutter")
            return {'CANCELLED'}
        pts, note = self._shape_points()
        if not pts and not note and not len(self.points):
            note = "no shape: draw one (or pass corner_a / corner_b, or points, when scripting)"
        if len(pts) < 3 or max((p - pts[0]).length for p in pts) <= 6:
            self.report({'WARNING'}, f"Instant Cut: {note or 'draw a bigger shape'}")
            return {'CANCELLED'}
        region, rv3d = _view(context)
        if region is None or rv3d is None:
            self.report({'WARNING'}, "Instant Cut needs a 3D view")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        cutter = cut_with_rays(context, target, rays_from_screen(region, rv3d, pts), self.margin, op=self)
        if cutter is None:
            return {'CANCELLED'}
        if note:
            self.report({'INFO'}, f"Instant Cut: {note}")
        for o in context.selected_objects:
            o.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target
        return {'FINISHED'}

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
            return simplify(self.pts, self.smooth)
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
            target = bpy.data.objects.get(self.target_name)
            self._end(context)
            if target is None:
                return {'CANCELLED'}
            self.points.clear()
            if self.shape == 'FREE':
                for p in self.pts:
                    self.points.add().co = p
                self.corner_a = self.corner_b = (0.0, 0.0)
            else:
                self.corner_a = self.a
                b = self.mouse
                if self.square and self.shape == 'RECT':
                    b = outline_2d('RECT', self.a, self.mouse, square=True)[2]
                self.corner_b = b
            context.view_layer.objects.active = target
            return self.execute(context)
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_PG_cut_point, MODPRO_OT_instant_cut)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
