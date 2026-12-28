# Mako Mesh — Target Weld: merge a vertex or edge exactly onto the target
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Target Weld (Maya): merge a vertex onto another one, or an edge onto another edge, exactly at the target.

Vertex mode: click a vertex then the target (or drag from one onto the other). Edge mode: the same with edges;
each end goes to the nearest end of the target edge. The target stays where it is.
"""

import bmesh
import bpy
from bpy.props import IntProperty, EnumProperty
from bpy_extras import view3d_utils
from mathutils import Vector


def weld_verts(bm, src, dst):
    """Merge src into dst (dst keeps its position). Returns True if something was welded."""
    if src is dst or not src.is_valid or not dst.is_valid:
        return False
    bmesh.ops.weld_verts(bm, targetmap={src: dst})
    return True


def weld_edges(bm, ea, eb):
    """Merge edge ea onto edge eb: each end of ea goes to the closest end of eb (no crossing)."""
    if ea is eb or not ea.is_valid or not eb.is_valid:
        return False
    a0, a1 = ea.verts
    b0, b1 = eb.verts
    shared = {a0, a1} & {b0, b1}
    tmap = {}
    if shared:
        s = shared.pop()
        oa = a1 if a0 is s else a0
        ob = b1 if b0 is s else b0
        tmap[oa] = ob
    else:
        straight = (a0.co - b0.co).length + (a1.co - b1.co).length
        crossed = (a0.co - b1.co).length + (a1.co - b0.co).length
        if straight <= crossed:
            tmap = {a0: b0, a1: b1}
        else:
            tmap = {a0: b1, a1: b0}
    tmap = {k: v for k, v in tmap.items() if k is not v}
    if not tmap:
        return False
    bmesh.ops.weld_verts(bm, targetmap=tmap)
    return True


def _project(region, rv3d, mw, co):
    return view3d_utils.location_3d_to_region_2d(region, rv3d, mw @ co)


def pick(context, obj, bm, mouse, kind, radius=30):
    """Index of the vertex / edge under the mouse (screen distance), or -1."""
    region, rv3d = context.region, context.region_data
    mw = obj.matrix_world
    m = Vector(mouse)
    best, bd = -1, radius
    if kind == 'VERT':
        for v in bm.verts:
            if v.hide:
                continue
            p = _project(region, rv3d, mw, v.co)
            if p is not None and (p - m).length < bd:
                best, bd = v.index, (p - m).length
    else:
        for e in bm.edges:
            if e.hide:
                continue
            a = _project(region, rv3d, mw, e.verts[0].co)
            b = _project(region, rv3d, mw, e.verts[1].co)
            if a is None or b is None:
                continue
            ab = b - a
            t = 0.0 if ab.length_squared < 1e-9 else max(0.0, min(1.0, (m - a).dot(ab) / ab.length_squared))
            d = (a + ab * t - m).length
            if d < bd:
                best, bd = e.index, d
    return best


class MODPRO_OT_target_weld(bpy.types.Operator):
    """Target Weld: click a vertex (or edge) and then the target, or drag one onto the other: it merges exactly at
the target. Right-click / Esc = done"""
    bl_idname = "modpro.target_weld"
    bl_label = "Target Weld"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Elements", default='AUTO', items=[
        ('AUTO', "Auto", "Follow the mesh select mode (edge mode = edges, otherwise vertices)"),
        ('VERT', "Vertices", ""), ('EDGE', "Edges", "")])
    source: IntProperty(name="Source", default=-1, min=-1, options={'SKIP_SAVE'})
    target: IntProperty(name="Target", default=-1, min=-1, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def _kind(self, context):
        if self.kind != 'AUTO':
            return self.kind
        sm = tuple(context.tool_settings.mesh_select_mode)
        return 'EDGE' if sm[1] and not sm[0] else 'VERT'

    def weld(self, context, src, dst):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        kind = self._kind(context)
        seq = bm.verts if kind == 'VERT' else bm.edges
        seq.ensure_lookup_table()
        if not (0 <= src < len(seq) and 0 <= dst < len(seq)):
            return False
        ok = weld_verts(bm, seq[src], seq[dst]) if kind == 'VERT' else weld_edges(bm, seq[src], seq[dst])
        if ok:
            bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        return ok

    def execute(self, context):
        if self.source < 0 or self.target < 0:
            self.report({'WARNING'}, "Target Weld: pick a source and a target")
            return {'CANCELLED'}
        if not self.weld(context, self.source, self.target):
            self.report({'WARNING'}, "Nothing welded")
            return {'CANCELLED'}
        return {'FINISHED'}

    # ---------------------------------------------------------------- modal
    def invoke(self, context, event):
        if self.source >= 0 and self.target >= 0:
            return self.execute(context)
        self.src = -1
        self.welded = 0
        self.press_xy = None
        self.mouse = (event.mouse_region_x, event.mouse_region_y)
        self._handle = None
        try:
            self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (context,), 'WINDOW', 'POST_PIXEL')
        except Exception:
            self._handle = None
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _header(self, context):
        if context.area is not None:
            what = "edge" if self._kind(context) == 'EDGE' else "vertex"
            step = f"pick the {what} to move" if self.src < 0 else "pick the target"
            context.area.header_text_set(f"Target Weld: {step} (click, or drag onto the target) · {self.welded} "
                                         f"welded  |  Right-click / Esc = done")

    def _src_point(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        kind = self._kind(context)
        seq = bm.verts if kind == 'VERT' else bm.edges
        seq.ensure_lookup_table()
        if not 0 <= self.src < len(seq):
            return None
        el = seq[self.src]
        co = el.co if kind == 'VERT' else (el.verts[0].co + el.verts[1].co) / 2
        return _project(context.region, context.region_data, obj.matrix_world, co)

    def _draw(self, context):
        if self.src < 0:
            return
        try:
            import gpu
            from gpu_extras.batch import batch_for_shader
            a = self._src_point(context)
            if a is None:
                return
            sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            gpu.state.blend_set('ALPHA')
            sh.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
            sh.uniform_float("lineWidth", 2.0)
            sh.uniform_float("color", (1.0, 0.75, 0.2, 0.95))
            batch_for_shader(sh, 'LINES', {"pos": [(a.x, a.y, 0), (self.mouse[0], self.mouse[1], 0)]}).draw(sh)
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

    def _try(self, context, xy):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        kind = self._kind(context)
        (bm.verts if kind == 'VERT' else bm.edges).index_update()
        i = pick(context, obj, bm, xy, kind)
        if i < 0:
            return
        if self.src < 0:
            self.src = i
        elif i != self.src:
            if self.weld(context, self.src, i):
                self.welded += 1
            self.src = -1

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or \
                (event.alt and 'MOUSE' in event.type and event.type != 'MOUSEMOVE'):
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            self.mouse = (event.mouse_region_x, event.mouse_region_y)
            if context.area is not None:
                context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE':
            xy = (event.mouse_region_x, event.mouse_region_y)
            if event.value == 'PRESS':
                self.press_xy = xy
                self._try(context, xy)
            elif event.value == 'RELEASE' and self.press_xy is not None and self.src >= 0 and \
                    (Vector(xy) - Vector(self.press_xy)).length > 8:
                self._try(context, xy)          # dragged onto the target
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type in {'RIGHTMOUSE', 'ESC', 'RET'} and event.value == 'PRESS':
            self._end(context)
            return {'FINISHED'} if self.welded else {'CANCELLED'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_target_weld,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
