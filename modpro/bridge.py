# Mako Mesh — Bridge and Append to Polygon
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Bridge and Append to Polygon (Maya).

Bridge: select two border edge loops (or open border chains) → faces between them, with segments, twist and
smoothness. One editable step (F9 / Adjust Last Operation).

Append to Polygon: click a border edge, then click points (in empty space, or on border vertices to reuse them):
Enter / right-click builds the face, which continues the surface (its normal agrees with the face it grows from).
Backspace removes the last point, Esc cancels.
"""

import bmesh
import bpy
import gpu
from bpy.props import FloatProperty, IntProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.geometry import intersect_line_plane


# ---------------------------------------------------------------------------
# Bridge (bmesh, tested headless)
# ---------------------------------------------------------------------------

def edge_groups(edges):
    """Split edges into connected chains."""
    edges = set(edges)
    groups = []
    while edges:
        e0 = edges.pop()
        grp = {e0}
        stack = [e0]
        while stack:
            e = stack.pop()
            for v in e.verts:
                for x in v.link_edges:
                    if x in edges:
                        edges.discard(x)
                        grp.add(x)
                        stack.append(x)
        groups.append(grp)
    return groups


def bridge(bm, edges, segments=1, twist=0, smooth=0.0):
    """Bridge two edge loops/chains with `segments` rows of faces. Returns the new faces (or raises ValueError)."""
    edges = [e for e in edges if e.is_valid]
    groups = edge_groups(edges)
    if len(groups) != 2:
        raise ValueError(f"Select two border loops (found {len(groups)} group(s))")
    ga, gb = groups
    if abs(len(ga) - len(gb)) > 0 and min(len(ga), len(gb)) < 1:
        raise ValueError("Each loop needs at least one edge")
    va = {v for e in ga for v in e.verts}
    vb = {v for e in gb for v in e.verts}
    old_edges = set(bm.edges)
    old_faces = set(bm.faces)
    try:
        res = bmesh.ops.bridge_loops(bm, edges=list(ga | gb), use_pairs=False, use_cyclic=False, use_merge=False,
                                     merge_factor=0.5, twist_offset=int(twist))
    except (RuntimeError, ValueError) as e:
        raise ValueError(f"Can't bridge these loops: {e}")
    faces = list(res.get("faces", []))
    if not faces:
        raise ValueError("Nothing to bridge")
    rungs = [e for e in res.get("edges", []) if e not in old_edges and
             ((e.verts[0] in va and e.verts[1] in vb) or (e.verts[0] in vb and e.verts[1] in va))]
    if segments > 1 and rungs:
        bmesh.ops.subdivide_edges(bm, edges=rungs, cuts=segments - 1, use_grid_fill=True,
                                  smooth=float(smooth), use_smooth_even=True)
        faces = [f for f in bm.faces if f not in old_faces]
    bmesh.ops.recalc_face_normals(bm, faces=[f for f in faces if f.is_valid])
    return [f for f in faces if f.is_valid]


class MODPRO_OT_bridge(bpy.types.Operator):
    """Bridge: faces between two selected border loops (or around selected faces), with segments, twist and
smoothness. Kept as a History step, editable later"""
    bl_idname = "modpro.bridge"
    bl_label = "Bridge"
    bl_options = {'REGISTER', 'UNDO'}

    segments: IntProperty(name="Segments", default=1, min=1, max=33)
    twist: IntProperty(name="Twist", default=0, min=-64, max=64)
    smooth: FloatProperty(name="Smoothness", default=0.0, min=0.0, max=3.0)

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def execute(self, context):
        obj = context.edit_object
        from . import history as H
        if not H.not_editable(obj):
            bm = bmesh.from_edit_mesh(obj.data)
            if not any(f.select for f in bm.faces):
                n = len(edge_groups([e for e in bm.edges if e.select]))
                if n != 2:                     # the step would bridge nothing: say why, record nothing
                    self.report({'WARNING'}, f"Select two border loops (found {n} group(s))")
                    return {'CANCELLED'}
            # one operation with Quick Bridge (modpro.step op=BRIDGE): a History step with Cuts/Smooth/Twist, so
            # it can be edited and replayed like Extrude or Bevel
            st = H.add_step(context, 'BRIDGE', bridge_cuts=max(0, min(32, self.segments - 1)),
                            bridge_twist=max(-64, min(64, self.twist)), bridge_smooth=max(0.0, min(3.0, self.smooth)))
            if st is None:
                self.report({'WARNING'}, H.last_error[0] or "Bridge: select two border loops (or faces)")
                return {'CANCELLED'}
            n = sum(1 for f in bmesh.from_edit_mesh(obj.data).faces if f.select)
            self.report({'INFO'}, f"Bridge: {n} faces (History step)")
            return {'FINISHED'}
        # a part whose History can't change (linked from a library): plain bridge, no step
        bm = bmesh.from_edit_mesh(obj.data)
        sel = [e for e in bm.edges if e.select]
        try:
            faces = bridge(bm, sel, self.segments, self.twist, self.smooth)
        except ValueError as e:
            self.report({'WARNING'}, str(e))
            return {'CANCELLED'}
        for f in faces:
            f.select_set(True)
        bm.select_flush_mode()
        bmesh.update_edit_mesh(obj.data)
        self.report({'INFO'}, f"Bridge: {len(faces)} faces")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Append to Polygon
# ---------------------------------------------------------------------------

def append_polygon(bm, edge, points, merge_dist=1e-6):
    """New face from a border edge and points (local coordinates or existing BMVerts). The face runs against the
    edge's direction in its old face, so the normals agree. Returns the face (raises ValueError)."""
    if len(edge.link_faces) != 1:
        raise ValueError("Pick a border edge (an edge with a single face)")
    f0 = edge.link_faces[0]
    lp = next(l for l in f0.loops if l.edge is edge)
    a, b = lp.vert, lp.link_loop_next.vert          # in the old face: a → b
    pts = []
    for p in points:
        if isinstance(p, bmesh.types.BMVert):
            pts.append(p)
        else:
            pts.append(next((x for x in bm.verts if (x.co - Vector(p)).length <= merge_dist), None) or Vector(p))
    pts = [p for k, p in enumerate(pts) if not any(p is q for q in pts[:k]) and p is not a and p is not b]
    if not pts:
        raise ValueError("Click at least one point")

    def co(p):
        return p.co if isinstance(p, bmesh.types.BMVert) else p

    def area(seq):                                 # Newell normal along the old face's normal
        n = Vector()
        cs = [co(x) for x in seq]
        for i in range(len(cs)):
            p, q = cs[i], cs[(i + 1) % len(cs)]
            n += Vector(((p.y - q.y) * (p.z + q.z), (p.z - q.z) * (p.x + q.x), (p.x - q.x) * (p.y + q.y)))
        return n.dot(f0.normal)
    # the new face walks b → a, then the points: in click order or reversed, whichever doesn't fold over itself
    seq = max(([b, a] + pts, [b, a] + pts[::-1]), key=area)
    verts = [x if isinstance(x, bmesh.types.BMVert) else bm.verts.new(x) for x in seq]
    if bm.faces.get(verts) is not None:
        raise ValueError("That face already exists")
    try:
        f = bm.faces.new(verts)
    except ValueError as e:
        raise ValueError(f"Can't build that face: {e}")
    f.smooth = f0.smooth
    f.material_index = f0.material_index
    f.normal_update()
    return f


def append_plane(edge, mw, view_dir):
    """Where clicked points go: the plane of the face the edge borders (continuing the surface), or the view plane
    when that face is seen edge-on. (point, normal) in world space."""
    f0 = edge.link_faces[0]
    p = mw @ ((edge.verts[0].co + edge.verts[1].co) * 0.5)
    n = (mw.inverted().to_3x3().transposed() @ f0.normal).normalized()
    if n.length < 0.5 or abs(n.dot(view_dir.normalized())) < 0.15:
        n = view_dir.normalized()
    return p, n


def _draw_append(op, context):
    if op.edge_pts is None:
        return
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    seq = [op.edge_pts[1], op.edge_pts[0]] + list(op.pts_w) + ([op.hover_w] if op.hover_w is not None else [])
    gpu.state.line_width_set(2.5)
    sh.uniform_float("color", (0.35, 0.85, 1.0, 0.95))
    batch_for_shader(sh, 'LINE_LOOP', {"pos": seq}).draw(sh)
    gpu.state.point_size_set(8.0)
    sh.uniform_float("color", (1.0, 0.82, 0.25, 1.0))
    batch_for_shader(sh, 'POINTS', {"pos": seq}).draw(sh)
    gpu.state.point_size_set(1.0)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


class MODPRO_OT_append_polygon(bpy.types.Operator):
    """Append to Polygon: click a border edge, then click points; Enter builds the face"""
    bl_idname = "modpro.append_polygon"
    bl_label = "Append to Polygon"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if context.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        self.obj = context.active_object
        self.edge_ids = None
        self.edge_pts = None
        self.pts = []              # local Vector or vertex index (int)
        self.pts_w = []
        self.hover_w = None
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_append, (self, context), 'WINDOW', 'POST_VIEW')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Append to Polygon · click a border edge, then points (on a border "
                                          "vertex: reuse it) · Backspace: undo point · Enter / right-click: build · "
                                          "Esc: cancel")
        return {'RUNNING_MODAL'}

    def _end(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        context.workspace.status_text_set(None)
        context.area.tag_redraw()

    def _mouse_point(self, context, event, bm):
        """(local point or vertex index, world point) under the mouse."""
        from .multicut import pick
        rg, rv = context.region, context.region_data
        mw = self.obj.matrix_world
        mouse = (event.mouse_region_x, event.mouse_region_y)
        h = pick(bm, mw, rg, rv, mouse)
        if h is not None and h[0] == 'VERT':
            bm.verts.ensure_lookup_table()
            v = bm.verts[h[1]]
            if v.is_boundary:
                return h[1], mw @ v.co
        bm.verts.ensure_lookup_table()
        e = bm.edges.get((bm.verts[self.edge_ids[0]], bm.verts[self.edge_ids[1]]))
        if e is None or not e.link_faces:
            return None, None
        o = view3d_utils.region_2d_to_origin_3d(rg, rv, mouse)
        d = view3d_utils.region_2d_to_vector_3d(rg, rv, mouse)
        p, n = append_plane(e, mw, d)
        hit = intersect_line_plane(o, o + d, p, n)
        if hit is None:
            return None, None
        return mw.inverted() @ hit, hit

    def modal(self, context, event):
        bm = bmesh.from_edit_mesh(self.obj.data)
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            return {'PASS_THROUGH'}
        if event.type == 'ESC' and event.value == 'PRESS':
            self._end(context)
            return {'CANCELLED'}
        if event.type == 'MOUSEMOVE':
            if self.edge_ids is not None:
                _p, self.hover_w = self._mouse_point(context, event, bm)
                context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'BACK_SPACE' and event.value == 'PRESS':
            if self.pts:
                self.pts.pop()
                self.pts_w.pop()
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._end(context)
            if self.edge_ids is None or not self.pts:
                return {'CANCELLED'}
            bm.verts.ensure_lookup_table()
            e = bm.edges.get((bm.verts[self.edge_ids[0]], bm.verts[self.edge_ids[1]]))
            pts = [bm.verts[p] if isinstance(p, int) else p for p in self.pts]
            try:
                f = append_polygon(bm, e, pts)
            except (ValueError, TypeError, AttributeError) as err:
                self.report({'WARNING'}, str(err))
                return {'CANCELLED'}
            for x in bm.faces:
                x.select = False
            f.select_set(True)
            bmesh.update_edit_mesh(self.obj.data)
            return {'FINISHED'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            from .multicut import pick
            if self.edge_ids is None:
                h = pick(bm, self.obj.matrix_world, context.region, context.region_data,
                         (event.mouse_region_x, event.mouse_region_y))
                if h is not None and h[0] == 'EDGE':
                    bm.verts.ensure_lookup_table()
                    e = bm.edges.get((bm.verts[h[1][0]], bm.verts[h[1][1]]))
                    if e is not None and len(e.link_faces) == 1:
                        mw = self.obj.matrix_world
                        self.edge_ids = h[1]
                        self.edge_pts = (mw @ e.verts[0].co, mw @ e.verts[1].co)
                        lp = next(l for l in e.link_faces[0].loops if l.edge is e)
                        self.edge_pts = (mw @ lp.vert.co, mw @ lp.link_loop_next.vert.co)
                    else:
                        self.report({'INFO'}, "Click a border edge")
                context.area.tag_redraw()
                return {'RUNNING_MODAL'}
            p, w = self._mouse_point(context, event, bm)
            if p is not None:
                self.pts.append(p)
                self.pts_w.append(w)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_bridge, MODPRO_OT_append_polygon)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
