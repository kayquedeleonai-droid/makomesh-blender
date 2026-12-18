"""Quad Draw: retopology drawn on the live surface (like Maya's Quad Draw).

Click          : drop a dot on the live surface (or drag an existing vertex over it)
Shift + click  : fill a quad from the 4 nearest open points (3 makes a triangle)
Ctrl + click   : extend the nearest border edge toward the mouse (draws strips fast)
Ctrl+Shift+click: delete the face (or loose dot) under the mouse
R              : relax the retopo over the surface
Right click / Esc / Enter: done
"""

import bmesh
import bpy
from bpy_extras.view3d_utils import location_3d_to_region_2d
from mathutils import Vector

from . import live as L
from . import hud
from .marking import line, ring

OFFSET = 1e-3   # fica um tiquinho acima da superficie para nao piscar


def _world(obj, co):
    return obj.matrix_world @ co


def _local(obj, p):
    return obj.matrix_world.inverted() @ p


def open_verts(bm):
    """Dots and border vertices (where new quads can attach)."""
    return [v for v in bm.verts if not v.link_faces or any(e.is_boundary or e.is_wire for e in v.link_edges)]


def nearest(items, to2d, mouse, key, n=4, maxdist=1e9):
    scored = []
    for it in items:
        p = to2d(key(it))
        if p is None:
            continue
        d = (Vector(p) - Vector(mouse)).length
        if d <= maxdist:
            scored.append((d, it))
    scored.sort(key=lambda t: t[0])
    return [it for _d, it in scored[:n]]


def add_dot(obj, bm, hit_w, normal_w):
    v = bm.verts.new(_local(obj, hit_w + normal_w * OFFSET * _scale(obj)))
    for x in bm.verts:
        x.select = False
    v.select = True
    return v


def _scale(_obj=None):
    """Offset scale: relative to the live part's size."""
    live = L.live_object(bpy.context)
    return max(max(live.dimensions), 1e-3) if live is not None else 1.0


def _orient(context, obj, face):
    """Face normal follows the live surface (points outward)."""
    face.normal_update()
    c = _world(obj, face.calc_center_median())
    hit = L.closest_live(context, c)
    if hit is None:
        return
    n_w = (obj.matrix_world.to_3x3() @ face.normal)
    if n_w.dot(hit[1]) < 0:
        face.normal_flip()


def fill(context, obj, bm, verts, to2d):
    """Make a face from 3 or 4 points, ordered around their screen center."""
    if len(verts) < 3:
        return None
    pts = [Vector(to2d(_world(obj, v.co))) for v in verts]
    c = sum(pts, Vector((0, 0))) / len(pts)
    from math import atan2
    order = sorted(range(len(verts)), key=lambda i: atan2(pts[i].y - c.y, pts[i].x - c.x))
    vs = [verts[i] for i in order]
    if bm.faces.get(vs):
        return None
    try:
        f = bm.faces.new(vs)
    except ValueError:
        return None
    _orient(context, obj, f)
    for x in bm.verts:
        x.select = False
    f.select = True
    return f


def border_edges(bm):
    return [e for e in bm.edges if e.is_boundary or e.is_wire]


def extend(context, obj, bm, edge, target_w):
    """New quad from a border edge toward a point on the surface."""
    a, b = edge.verts
    mid = (_world(obj, a.co) + _world(obj, b.co)) / 2
    d = target_w - mid
    new = []
    for v in (a, b):
        p = _world(obj, v.co) + d
        hit = L.closest_live(context, p)
        if hit is not None:
            p = hit[0] + hit[1] * OFFSET * _scale(obj)
        new.append(bm.verts.new(_local(obj, p)))
    try:
        f = bm.faces.new((a, b, new[1], new[0]))
    except ValueError:
        return None
    _orient(context, obj, f)
    for x in bm.verts:
        x.select = False
    for v in new:
        v.select = True
    return f


def delete_at(bm, to2d, mouse, obj):
    faces = nearest(bm.faces, to2d, mouse, lambda f: _world(obj, f.calc_center_median()), n=1, maxdist=60)
    if faces:
        bmesh.ops.delete(bm, geom=faces, context='FACES_ONLY')
        loose = [v for v in bm.verts if not v.link_edges]
        if loose:
            bmesh.ops.delete(bm, geom=loose, context='VERTS')
        return True
    dots = nearest([v for v in bm.verts if not v.link_edges], to2d, mouse, lambda v: _world(obj, v.co), 1, 30)
    if dots:
        bmesh.ops.delete(bm, geom=dots, context='VERTS')
        return True
    return False


def relax(context, obj, bm, iterations=3):
    """Even out the retopo and stick it back onto the surface."""
    inner = [v for v in bm.verts if v.link_faces and not any(e.is_boundary for e in v.link_edges)]
    for _ in range(iterations):
        if inner:
            bmesh.ops.smooth_vert(bm, verts=inner, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
        for v in bm.verts:
            hit = L.closest_live(context, _world(obj, v.co))
            if hit is not None:
                v.co = _local(obj, hit[0] + hit[1] * OFFSET * _scale(obj))
    bm.normal_update()


def ensure_retopo(context):
    """Use the active mesh (not the live one) or create a new 'Retopo' object."""
    live = L.live_object(context)
    obj = context.active_object
    if obj is None or obj.type != 'MESH' or obj == live:
        me = bpy.data.meshes.new("Retopo")
        obj = bpy.data.objects.new("Retopo", me)
        context.collection.objects.link(obj)
        obj.show_in_front = True
        obj.show_wire = True
        obj.color = (0.2, 0.6, 1.0, 1.0)
        sw = obj.modifiers.new("Stick to Live", 'SHRINKWRAP')
        sw.target = live
        sw.wrap_method = 'NEAREST_SURFACEPOINT'
        sw.offset = 0.0
        sw.show_on_cage = True
        sw.show_in_editmode = True
    if context.mode != 'OBJECT' and context.active_object != obj:
        bpy.ops.object.mode_set(mode='OBJECT')
    for o in context.selected_objects:
        o.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    if context.mode != 'EDIT_MESH':
        bpy.ops.object.mode_set(mode='EDIT')
    return obj


class MODPRO_OT_quad_draw(bpy.types.Operator):
    """Draw retopology on the live surface: click dots, Shift+click to make quads, Ctrl+click to extend"""
    bl_idname = "modpro.quad_draw"
    bl_label = "Quad Draw"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return L.live_object(context) is not None and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        self.obj = ensure_retopo(context)
        self.region = context.region
        self.rv3d = context.region_data
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        self.drag = None
        self.shift = self.ctrl = False
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(
            "Quad Draw:  Click dot / drag vertex  |  Shift+Click quad  |  Ctrl+Click extend  |  "
            "Ctrl+Shift+Click delete  |  R relax  |  Right click / Esc done")
        return {'RUNNING_MODAL'}

    def to2d(self, p):
        r = location_3d_to_region_2d(self.region, self.rv3d, p)
        return (r.x, r.y) if r is not None else None

    def _hit(self, context):
        o, d = L.mouse_ray(context, self.region, self.rv3d, *self.mouse)
        return L.ray_live(context, o, d)

    def _bm(self):
        return bmesh.from_edit_mesh(self.obj.data)

    def _update(self):
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=True)

    def _finish(self, context):
        if self._handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        context.workspace.status_text_set(None)
        self.region.tag_redraw()

    def modal(self, context, event):
        self.mouse = (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
        self.shift, self.ctrl = event.shift, event.ctrl
        if event.type in {'RIGHTMOUSE', 'ESC', 'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            self._finish(context)
            return {'FINISHED'}
        if event.type == 'MOUSEMOVE':
            if self.drag is not None:
                hit = self._hit(context)
                if hit is not None and self.drag.is_valid:
                    self.drag.co = _local(self.obj, hit[0] + hit[1] * OFFSET * _scale(self.obj))
                    self._update()
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.drag is not None:
            self.drag = None
            bpy.ops.ed.undo_push(message="Quad Draw")
            return {'RUNNING_MODAL'}
        if event.type == 'R' and event.value == 'PRESS':
            relax(context, self.obj, self._bm())
            self._update()
            bpy.ops.ed.undo_push(message="Quad Draw relax")
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            bm = self._bm()
            obj = self.obj
            if event.ctrl and event.shift:
                delete_at(bm, self.to2d, self.mouse, obj)
            elif event.shift:
                vs = nearest(open_verts(bm), self.to2d, self.mouse, lambda v: _world(obj, v.co), 4, 400)
                fill(context, obj, bm, vs, self.to2d)
            elif event.ctrl:
                hit = self._hit(context)
                es = nearest(border_edges(bm), self.to2d, self.mouse,
                             lambda e: _world(obj, (e.verts[0].co + e.verts[1].co) / 2), 1, 400)
                if hit is not None and es:
                    extend(context, obj, bm, es[0], hit[0])
            else:
                near = nearest(list(bm.verts), self.to2d, self.mouse, lambda v: _world(obj, v.co), 1, 12)
                if near:
                    self.drag = near[0]
                    for x in bm.verts:
                        x.select = False
                    self.drag.select = True
                else:
                    hit = self._hit(context)
                    if hit is not None:
                        add_dot(obj, bm, hit[0], hit[1])
            self._update()
            if self.drag is None:
                bpy.ops.ed.undo_push(message="Quad Draw")
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}

    def _draw(self):
        if bpy.context.region != self.region:
            return
        try:
            s = bpy.context.preferences.system.ui_scale
            mx, my = self.mouse
            bm = self._bm()
            obj = self.obj
            col = (0.24, 0.55, 0.99, 1)
            if self.shift and not self.ctrl:
                vs = nearest(open_verts(bm), self.to2d, self.mouse, lambda v: _world(obj, v.co), 4, 400)
                pts = [self.to2d(_world(obj, v.co)) for v in vs]
                pts = [p for p in pts if p is not None]
                if len(pts) >= 3:
                    from math import atan2
                    c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
                    pts.sort(key=lambda p: atan2(p[1] - c[1], p[0] - c[0]))
                    for i in range(len(pts)):
                        line(*pts[i], *pts[(i + 1) % len(pts)], 2.5 * s, (1, 0.8, 0.2, 0.95))
            elif self.ctrl and not self.shift:
                es = nearest(border_edges(bm), self.to2d, self.mouse,
                             lambda e: _world(obj, (e.verts[0].co + e.verts[1].co) / 2), 1, 400)
                if es:
                    a = self.to2d(_world(obj, es[0].verts[0].co))
                    b = self.to2d(_world(obj, es[0].verts[1].co))
                    if a and b:
                        line(*a, *b, 4 * s, (1, 0.8, 0.2, 0.95))
                        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                        line(*mid, mx, my, 1.5 * s, (1, 0.8, 0.2, 0.7))
            ring(mx, my, 7 * s, 1.8 * s, col)
            for v in bm.verts:
                if not v.link_edges:
                    p = self.to2d(_world(obj, v.co))
                    if p:
                        hud.rrect(p[0] - 4 * s, p[1] - 4 * s, 8 * s, 8 * s, 4 * s, (0.24, 0.55, 0.99, 0.95))
        except Exception as e:
            print("Mako quad draw:", e)


class MODPRO_OT_retopo_relax(bpy.types.Operator):
    """Even out the retopology and stick it back onto the live surface"""
    bl_idname = "modpro.retopo_relax"
    bl_label = "Relax on Surface"
    bl_options = {'REGISTER', 'UNDO'}

    iterations: bpy.props.IntProperty(name="Iterations", default=3, min=1, max=50)

    @classmethod
    def poll(cls, context):
        return L.live_object(context) is not None and context.mode == 'EDIT_MESH'

    def execute(self, context):
        obj = context.active_object
        relax(context, obj, bmesh.from_edit_mesh(obj.data), self.iterations)
        bmesh.update_edit_mesh(obj.data)
        return {'FINISHED'}


classes = (MODPRO_OT_quad_draw, MODPRO_OT_retopo_relax)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
