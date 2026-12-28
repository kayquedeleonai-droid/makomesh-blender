# Mako Mesh — Multi-Cut: cut across faces, insert edge loops, snap and slide
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Multi-Cut like Maya: click on edges to cut across faces, Ctrl to insert an edge loop (previewed), Shift to snap
the cut to 10 % steps along the edge (with a readout), click a vertex to connect to it, middle-drag to slide the new
edge loop (or the last cut point) along its edges. Enter / Space / right-click to finish."""

import bpy
import blf
import bmesh
import gpu
from bpy.props import IntProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.geometry import intersect_line_line

VERT_SNAP_PX = 12
EDGE_PICK_PX = 28
SHIFT_STEP = 10          # Shift snaps the cut to 10 % steps (Maya's Snap Step); the panel's default too


# ---------------------------------------------------------------------------
# Geometry (pure bmesh: tested without a viewport)
# ---------------------------------------------------------------------------

def snap_t(t, step_pct):
    if step_pct <= 0:
        return t
    s = step_pct / 100.0
    return min(1.0, max(0.0, round(t / s) * s))


def _walk(start, e, flip, f, seen):
    out, cyclic = [], False
    while f is not None and len(f.verts) == 4:
        loop = next(l for l in f.loops if l.edge == e)
        opp_loop = loop.link_loop_next.link_loop_next
        opp = opp_loop.edge
        if opp in seen:
            cyclic = opp is start
            break
        first = e.verts[1] if flip else e.verts[0]
        # quad v0 v1 v2 v3 (loop starts at v0 along e): v0 faces v3, v1 faces v2
        across = {loop.vert: opp_loop.link_loop_next.vert, loop.link_loop_next.vert: opp_loop.vert}
        oflip = opp.verts[0] != across[first]
        out.append((opp, oflip))
        seen.add(opp)
        nf = [x for x in opp.link_faces if x != f]
        e, flip, f = opp, oflip, (nf[0] if nf else None)
    return out, cyclic


def edge_ring(bm, edge):
    """Edges across the quads from this one: ([(edge, flipped)], cyclic). flipped = its verts run the other way."""
    seen = {edge}
    faces = list(edge.link_faces)
    if not faces:
        return [(edge, False)], False
    fwd, cyclic = _walk(edge, edge, False, faces[0], seen)
    if cyclic:
        return [(edge, False)] + fwd, True
    back = []
    if len(faces) > 1:
        back, _c = _walk(edge, edge, False, faces[1], seen)
    return list(reversed(back)) + [(edge, False)] + fwd, False


def split_at(edge, t):
    """Split the edge at t (0 = edge.verts[0]); returns the new vertex."""
    t = min(max(t, 1e-4), 1 - 1e-4)
    v0 = edge.verts[0]
    _ne, nv = bmesh.utils.edge_split(edge, v0, t)
    return nv


def loop_cut(bm, edge, t):
    """Insert an edge loop through the ring of this edge at t. Returns the new edges."""
    return loop_cut_ex(bm, edge, t)[0]


def loop_cut_ex(bm, edge, t):
    """loop_cut that also returns how to slide the new loop: [(new vert, end at t=0, end at t=1)]."""
    ring, cyclic = edge_ring(bm, edge)
    slide = []
    pairs = []
    for e, flip in ring:
        a, b = (e.verts[1], e.verts[0]) if flip else (e.verts[0], e.verts[1])
        nv = split_at(e, (1 - t) if flip else t)
        pairs.append(nv)
        slide.append((nv, a, b))
    created = []
    links = list(zip(pairs, pairs[1:])) + ([(pairs[-1], pairs[0])] if cyclic and len(pairs) > 2 else [])
    for va, vb in links:
        if va is vb:
            continue
        shared = set(va.link_faces) & set(vb.link_faces)
        for f in shared:
            if bm.edges.get((va, vb)) is not None:
                break
            res = bmesh.utils.face_split(f, va, vb)
            if res and res[1] is not None:
                created.append(res[1].edge)  # face_split gives (face, loop): keep the new edge
            break
    return created, slide


def slide_to(slide, t):
    """Move a new loop (from loop_cut_ex) to t along its edges (0..1, kept off the ends)."""
    t = min(max(t, 0.01), 0.99)
    n = 0
    for nv, a, b in slide:
        if nv.is_valid and a.is_valid and b.is_valid:
            nv.co = a.co.lerp(b.co, t)
            n += 1
    return n


def t_on_segment(a2, b2, mouse):
    """Where the mouse falls along a screen segment a2 → b2 (0..1)."""
    ab = b2 - a2
    if ab.length_squared < 1e-9:
        return 0.5
    return max(0.0, min(1.0, (Vector(mouse) - a2).dot(ab) / ab.length_squared))


def readout(t, length=None, step=0):
    """The text next to the cursor: percentage along the edge, distances to both ends, the snap step."""
    txt = f"{t * 100:.0f}%"
    if length:
        txt += f"  {length * t:.3g} | {length * (1 - t):.3g}"
    if step:
        txt += f"  · snap {step}%"
    return txt


def apply_points(bm, points):
    """points: [('EDGE', (i0, i1), t) | ('VERT', i)] on the original indices. Cuts and connects them in order.
    Returns the new edges."""
    bm.verts.ensure_lookup_table()
    orig = list(bm.verts)
    splits = {}   # (i0, i1) -> [(t, vert)] sorted
    verts = []
    for p in points:
        if p[0] == 'VERT':
            verts.append(orig[p[1]])
            continue
        _k, (i0, i1), t = p
        a, b = orig[i0], orig[i1]
        lst = splits.setdefault((i0, i1), [(0.0, a), (1.0, b)])
        # find sub-edge that contains t
        for (t0, va), (t1, vb) in zip(lst, lst[1:]):
            if t0 <= t <= t1:
                if abs(t - t0) < 1e-5:
                    verts.append(va)
                    break
                if abs(t - t1) < 1e-5:
                    verts.append(vb)
                    break
                e = bm.edges.get((va, vb))
                if e is None:
                    break
                local = (t - t0) / (t1 - t0)
                if e.verts[0] != va:
                    local = 1 - local
                nv = split_at(e, local)
                lst.append((t, nv))
                lst.sort(key=lambda x: x[0])
                verts.append(nv)
                break
    created = []
    for va, vb in zip(verts, verts[1:]):
        if va is vb or bm.edges.get((va, vb)) is not None:
            continue
        shared = set(va.link_faces) & set(vb.link_faces)
        if shared:
            f = next(iter(shared))
            res = bmesh.utils.face_split(f, va, vb)
            if res and res[1] is not None:
                created.append(res[1].edge)  # face_split gives (face, loop): keep the new edge
            continue
        try:
            res = bmesh.ops.connect_vert_pair(bm, verts=[va, vb])
            created += res.get("edges", [])
        except (RuntimeError, ValueError):
            pass
    return created


# ---------------------------------------------------------------------------
# Picking
# ---------------------------------------------------------------------------

def pick(bm, mw, region, rv3d, mouse, snap_pct=0, bvh=None):
    """What is under the mouse: ('VERT', index, world) or ('EDGE', (i0, i1), t, world) or None."""
    mouse = Vector(mouse)
    origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, mouse)
    direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, mouse)
    inv = mw.inverted()
    o_l = inv @ origin
    d_l = (inv.to_3x3() @ direction).normalized()
    if bvh is None:
        bvh = BVHTree.FromBMesh(bm)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    hit = bvh.ray_cast(o_l, d_l)
    if hit[2] is not None:
        candidates = list(bm.faces[hit[2]].edges)
    else:
        candidates = list(bm.edges)[:20000]

    def to2d(co):
        return view3d_utils.location_3d_to_region_2d(region, rv3d, mw @ co)

    best = None
    for e in candidates:
        a2, b2 = to2d(e.verts[0].co), to2d(e.verts[1].co)
        if a2 is None or b2 is None:
            continue
        for v, p2 in ((e.verts[0], a2), (e.verts[1], b2)):
            d = (p2 - mouse).length
            if d < VERT_SNAP_PX and (best is None or best[0] > d - 100):
                return ('VERT', v.index, mw @ v.co)
        ab = b2 - a2
        if ab.length_squared < 1e-6:
            continue
        s = max(0.0, min(1.0, (mouse - a2).dot(ab) / ab.length_squared))
        d = (a2 + ab * s - mouse).length
        if best is None or d < best[0]:
            best = (d, e)
    if best is None or (hit[2] is None and best[0] > EDGE_PICK_PX):
        return None
    e = best[1]
    a, b = e.verts[0].co, e.verts[1].co
    r = intersect_line_line(o_l, o_l + d_l, a, b)
    if r is None:
        t = 0.5
    else:
        p = r[1]
        ab = b - a
        t = max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    t = snap_t(t, snap_pct)
    return ('EDGE', (e.verts[0].index, e.verts[1].index), t, mw @ a.lerp(b, t))


# ---------------------------------------------------------------------------
# Modal tool
# ---------------------------------------------------------------------------

def _draw_3d(op, context):
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    pts = [p[-1] for p in op.points]
    hover = op.hover
    if pts:
        seq = pts + ([hover[-1]] if hover is not None and not op.ctrl else [])
        if len(seq) > 1:
            gpu.state.line_width_set(2.5)
            batch = batch_for_shader(shader, 'LINE_STRIP', {"pos": seq})
            shader.uniform_float("color", (1.0, 0.82, 0.25, 0.95))
            batch.draw(shader)
    if op.loop_preview:
        gpu.state.line_width_set(2.0)
        batch = batch_for_shader(shader, 'LINES', {"pos": op.loop_preview})
        shader.uniform_float("color", (0.35, 0.85, 1.0, 0.95))
        batch.draw(shader)
    gpu.state.point_size_set(9.0)
    if pts:
        batch = batch_for_shader(shader, 'POINTS', {"pos": pts})
        shader.uniform_float("color", (1.0, 0.82, 0.25, 1))
        batch.draw(shader)
    if hover is not None:
        batch = batch_for_shader(shader, 'POINTS', {"pos": [hover[-1]]})
        shader.uniform_float("color", (1, 1, 1, 1) if hover[0] == 'VERT' else (0.35, 0.85, 1.0, 1))
        batch.draw(shader)
    gpu.state.point_size_set(1.0)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


def _draw_2d(op, context):
    txt, at = None, None
    if op.sliding is not None:
        txt, at = op.sliding_text, op.sliding_at
    elif op.hover is not None and op.hover[0] == 'EDGE':
        txt, at = op.hover_text, op.hover[-1]
    if txt is None or at is None:
        return
    xy = view3d_utils.location_3d_to_region_2d(context.region, context.region_data, at)
    if xy is None:
        return
    s = context.preferences.system.ui_scale
    blf.size(0, int(12 * s))
    w, h = blf.dimensions(0, txt)
    x, y = xy.x + 14 * s, xy.y + 10 * s
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    pad = 4 * s
    quad = [(x - pad, y - pad), (x + w + pad, y - pad), (x + w + pad, y + h + pad), (x - pad, y + h + pad)]
    sh.uniform_float("color", (0.06, 0.07, 0.09, 0.78))
    batch_for_shader(sh, 'TRI_FAN', {"pos": quad}).draw(sh)
    gpu.state.blend_set('NONE')
    blf.color(0, 1, 1, 1, 1)
    blf.position(0, x, y, 0)
    blf.draw(0, txt)


class MODPRO_OT_multicut(bpy.types.Operator):
    """Multi-Cut: click edges to cut across faces · Ctrl+click inserts an edge loop (previewed) · Shift snaps to 10% steps · middle-drag slides the new loop / last point · Enter/Space/right-click finishes"""
    bl_idname = "modpro.multicut"
    bl_label = "Multi-Cut"
    bl_options = {'REGISTER', 'UNDO'}

    snap: IntProperty(name="Snap Step %", default=SHIFT_STEP, min=1, max=50)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if context.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        self.obj = context.active_object
        self.points = []
        self.hover = None
        self.loop_preview = []
        self.ctrl = False
        # the panel's Snap Step is used exactly as shown
        self.snap = getattr(getattr(context.window_manager, "modpro_ui", None), "multicut_snap", SHIFT_STEP)
        self.slide = []              # the last edge loop: middle-drag slides it
        self.sliding = None          # (kind, data) while the middle button drags
        self.sliding_text = None
        self.sliding_at = None
        self.hover_text = None
        self._bvh = None
        self._h3 = bpy.types.SpaceView3D.draw_handler_add(_draw_3d, (self, context), 'WINDOW', 'POST_VIEW')
        self._h2 = bpy.types.SpaceView3D.draw_handler_add(_draw_2d, (self, context), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(
            f"Multi-Cut · Click: cut point · Ctrl+Click: edge loop · Ctrl+Middle: loop at 50% · "
            f"Shift: snap {self.snap}% · Middle-drag: slide the new loop / last point · Backspace: undo point · "
            f"Enter/Space/Right-click: finish · Esc: cancel")
        self._update(context, event)
        return {'RUNNING_MODAL'}

    def _bm(self):
        return bmesh.from_edit_mesh(self.obj.data)

    def _update(self, context, event):
        bm = self._bm()
        if self._bvh is None:
            self._bvh = BVHTree.FromBMesh(bm)
        self.ctrl = event.ctrl
        snap = self.snap if event.shift else 0
        self.hover = pick(bm, self.obj.matrix_world, context.region, context.region_data,
                          (event.mouse_region_x, event.mouse_region_y), snap, self._bvh)
        self.loop_preview = []
        self.hover_text = None
        if self.hover is not None and self.hover[0] == 'EDGE':
            bm.verts.ensure_lookup_table()
            i0, i1 = self.hover[1]
            if i0 < len(bm.verts) and i1 < len(bm.verts):
                mw = self.obj.matrix_world
                ln = (mw @ bm.verts[i0].co - mw @ bm.verts[i1].co).length
                self.hover_text = readout(self.hover[2], ln, snap)
        if self.ctrl and self.hover is not None and self.hover[0] == 'EDGE':
            bm.verts.ensure_lookup_table()
            e = bm.edges.get((bm.verts[self.hover[1][0]], bm.verts[self.hover[1][1]]))
            if e is not None:
                ring, cyclic = edge_ring(bm, e)
                mw = self.obj.matrix_world
                t = self.hover[2]
                pts = [mw @ x.verts[0].co.lerp(x.verts[1].co, (1 - t) if fl else t) for x, fl in ring]
                segs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if cyclic and len(pts) > 2 else [])
                self.loop_preview = [p for s in segs for p in s]
        context.area.tag_redraw()

    def _finish(self, context, cancel=False):
        bpy.types.SpaceView3D.draw_handler_remove(self._h3, 'WINDOW')
        bpy.types.SpaceView3D.draw_handler_remove(self._h2, 'WINDOW')
        context.workspace.status_text_set(None)
        context.area.tag_redraw()
        if cancel:
            return {'CANCELLED'}
        if len(self.points) >= 2 or (len(self.points) == 1 and self.points[0][0] == 'VERT'):
            bm = self._bm()
            new = apply_points(bm, [p[:-1] for p in self.points])
            for x in bm.verts:
                x.select = False
            for x in bm.edges:
                x.select = False
            for x in bm.faces:
                x.select = False
            for e in new:
                if e.is_valid:
                    e.select = True
            bm.select_flush_mode()
            bmesh.update_edit_mesh(self.obj.data)
        return {'FINISHED'}

    def _slide_target(self):
        """What a middle-drag slides: the last loop, else the last cut point. (a, b, apply(t), at(t))"""
        if self.slide and all(nv.is_valid for nv, _a, _b in self.slide):
            nv, a, b = self.slide[0]
            mw = self.obj.matrix_world
            return ('LOOP', mw @ a.co, mw @ b.co)
        if self.points and self.points[-1][0] == 'EDGE':
            bm = self._bm()
            bm.verts.ensure_lookup_table()
            i0, i1 = self.points[-1][1]
            mw = self.obj.matrix_world
            return ('POINT', mw @ bm.verts[i0].co, mw @ bm.verts[i1].co)
        return None

    def _slide_move(self, context, event):
        kind, a, b = self.sliding
        rg, rv = context.region, context.region_data
        a2 = view3d_utils.location_3d_to_region_2d(rg, rv, a)
        b2 = view3d_utils.location_3d_to_region_2d(rg, rv, b)
        if a2 is None or b2 is None:
            return
        t = t_on_segment(a2, b2, (event.mouse_region_x, event.mouse_region_y))
        step = self.snap if event.shift else 0
        t = snap_t(t, step)
        if kind == 'LOOP':
            slide_to(self.slide, t)
            bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=False)
            self._bvh = None
        else:
            k, ids, _t, _w = self.points[-1]
            self.points[-1] = (k, ids, t, a.lerp(b, t))
        self.sliding_text = readout(t, (b - a).length, step)
        self.sliding_at = a.lerp(b, t)
        context.area.tag_redraw()

    def modal(self, context, event):
        if self.sliding is not None:
            if event.type == 'MIDDLEMOUSE' and event.value == 'RELEASE':
                self.sliding = None
                self._update(context, event)
                return {'RUNNING_MODAL'}
            if event.type in {'MOUSEMOVE', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
                self._slide_move(context, event)
            return {'RUNNING_MODAL'}
        if event.type == 'MIDDLEMOUSE' and event.value == 'PRESS' and not event.ctrl and not event.alt:
            tgt = self._slide_target()
            if tgt is not None:
                self.sliding = tgt
                self._slide_move(context, event)
                return {'RUNNING_MODAL'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not event.ctrl:
            self._bvh = None
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE' or event.type in {'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self._update(context, event)
            return {'RUNNING_MODAL'}
        if event.type == 'ESC' and event.value == 'PRESS':
            return self._finish(context, cancel=True)
        if event.type in {'RET', 'NUMPAD_ENTER', 'SPACE', 'RIGHTMOUSE'} and event.value == 'PRESS':
            return self._finish(context)
        if event.type == 'BACK_SPACE' and event.value == 'PRESS':
            if self.points:
                self.points.pop()
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        loop_mid = event.type == 'MIDDLEMOUSE' and event.ctrl and event.value == 'PRESS'
        if (event.type == 'LEFTMOUSE' and event.value == 'PRESS') or loop_mid:
            self._update(context, event)
            h = self.hover
            if h is None:
                return {'RUNNING_MODAL'}
            if (event.ctrl or loop_mid) and h[0] == 'EDGE':
                bm = self._bm()
                bm.verts.ensure_lookup_table()
                e = bm.edges.get((bm.verts[h[1][0]], bm.verts[h[1][1]]))
                if e is not None:
                    new, self.slide = loop_cut_ex(bm, e, 0.5 if loop_mid else h[2])
                    self._keep = bm          # the BMesh wrapper must outlive the slide's vertex references
                    for x in bm.edges:
                        x.select = False
                    for x in new:
                        x.select = True
                    bmesh.update_edit_mesh(self.obj.data)
                self.points = []
                self._bvh = None
                self._update(context, event)
                return {'RUNNING_MODAL'}
            self.points.append(h)
            self.slide = []                          # middle-drag now slides this point
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_multicut,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
