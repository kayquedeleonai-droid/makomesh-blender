# Mako Mesh — Hover-driven edge tools: Modal Seam, Bend Face and Edge Cutter
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Hover-driven edge tools: Modal Seam, Bend Face and Edge Cutter.

All three pick under the mouse the way SORT-style modals do: a ray finds the face under the cursor, the nearest of
its edges is the hovered edge, and a mode turns that edge into a set (loop, border of the flat area, path, single
edge). Values are written next to the cursor while the tool runs."""

import heapq
import json
from math import cos, degrees, radians, sin

import blf
import bmesh
import bpy
import gpu
from bpy.props import EnumProperty, FloatProperty, IntProperty, PointerProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

SEAM_COLORS = {'SEAM': (1.0, 0.35, 0.25, 1), 'SHARP': (0.3, 0.85, 1.0, 1), 'CREASE': (0.95, 0.35, 0.95, 1),
               'BEVEL': (0.35, 0.55, 1.0, 1)}
CUT_COLOR = (1.0, 0.8, 0.2, 1)


# ---------------------------------------------------------------------------
# picking
# ---------------------------------------------------------------------------

class Picker:
    """Face + nearest edge under the mouse, on a bmesh (edit mesh or a copy of the object's mesh)."""

    def __init__(self, obj, bm):
        self.obj, self.bm = obj, bm
        self.mw = obj.matrix_world.copy()
        self.imw = self.mw.inverted()
        bm.faces.ensure_lookup_table()
        bm.edges.ensure_lookup_table()
        bm.verts.ensure_lookup_table()
        self.bvh = BVHTree.FromBMesh(bm)

    def to2d(self, region, rv3d, co):
        return view3d_utils.location_3d_to_region_2d(region, rv3d, self.mw @ co)

    def pick(self, context, mx, my, edges_only=None):
        """-> (face, edge, hit point local) or (None, None, None)."""
        region, rv3d = context.region, context.region_data
        if region is None or rv3d is None:
            return None, None, None
        o = view3d_utils.region_2d_to_origin_3d(region, rv3d, (mx, my))
        d = view3d_utils.region_2d_to_vector_3d(region, rv3d, (mx, my))
        lo = self.imw @ o
        ld = (self.imw.to_3x3() @ d).normalized()
        loc, _n, idx, _dist = self.bvh.ray_cast(lo, ld)
        if idx is None or idx >= len(self.bm.faces):
            return None, None, None
        face = self.bm.faces[idx]
        cands = [e for e in face.edges if edges_only is None or e in edges_only] or list(face.edges)
        best, bd = None, 1e30
        m = Vector((mx, my))
        for e in cands:
            a, b = self.to2d(region, rv3d, e.verts[0].co), self.to2d(region, rv3d, e.verts[1].co)
            if a is None or b is None:
                continue
            dd = _seg_dist(m, a, b)
            if dd < bd:
                best, bd = e, dd
        return face, best, loc


def _seg_dist(p, a, b):
    ab = b - a
    t = 0.0 if ab.length_squared < 1e-12 else max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
    return (p - (a + ab * t)).length


# ---------------------------------------------------------------------------
# edge sets
# ---------------------------------------------------------------------------

def edge_loop(e0):
    """Edge loop through e0 (quads: across 4-valence vertices; borders: along the border)."""
    out, seen = [e0], {e0}
    for v0 in e0.verts:
        cur, v = e0, v0
        while True:
            if cur.is_boundary:
                nxt = [x for x in v.link_edges if x is not cur and x.is_boundary]
            else:
                if len(v.link_edges) != 4:
                    break
                cf = set(cur.link_faces)
                nxt = [x for x in v.link_edges if x is not cur and not (set(x.link_faces) & cf)]
            if len(nxt) != 1 or nxt[0] in seen:
                break
            cur = nxt[0]
            seen.add(cur)
            out.append(cur)
            v = cur.other_vert(v)
    return out


def flat_region(face, angle=radians(5)):
    """Faces connected to `face` whose normal stays within `angle` of it."""
    n0 = face.normal
    region, stack = {face}, [face]
    cos_a = cos(angle)
    while stack:
        f = stack.pop()
        for e in f.edges:
            for g in e.link_faces:
                if g not in region and g.normal.dot(n0) >= cos_a:
                    region.add(g)
                    stack.append(g)
    return region


def region_border(region):
    return [e for f in region for e in f.edges if sum(1 for g in e.link_faces if g in region) == 1]


def shortest_path(bm, v_from, v_to, limit=200000):
    """Edges of the shortest vertex path (edge lengths)."""
    if v_from is v_to:
        return []
    dist, prev = {v_from: 0.0}, {}
    heap = [(0.0, v_from.index, v_from)]
    n = 0
    while heap:
        d, _i, v = heapq.heappop(heap)
        if v is v_to:
            break
        n += 1
        if n > limit:
            return []
        if d > dist.get(v, 1e30):
            continue
        for e in v.link_edges:
            w = e.other_vert(v)
            nd = d + e.calc_length()
            if nd < dist.get(w, 1e30):
                dist[w], prev[w] = nd, (v, e)
                heapq.heappush(heap, (nd, w.index, w))
    if v_to not in prev:
        return []
    out, v = [], v_to
    while v is not v_from:
        pv, e = prev[v]
        out.append(e)
        v = pv
    return out[::-1]


# ---------------------------------------------------------------------------
# drawing: highlighted edges + text next to the cursor
# ---------------------------------------------------------------------------

_draw3d = None
_draw2d = None
_overlay = {"lines": [], "color": (1, 1, 1, 1), "text": [], "pos": (0, 0), "width": 3.0}


def _draw_lines():
    lines = _overlay["lines"]
    if not lines:
        return
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    vp = gpu.state.viewport_get()
    sh.bind()
    sh.uniform_float("viewportSize", (vp[2], vp[3]))
    sh.uniform_float("lineWidth", _overlay["width"])
    sh.uniform_float("color", _overlay["color"])
    batch_for_shader(sh, 'LINES', {"pos": lines}).draw(sh)
    gpu.state.depth_test_set('NONE')


def _draw_text():
    lines = _overlay["text"]
    if not lines:
        return
    from .panel import scale
    s = scale()
    x, y = _overlay["pos"]
    x += 18 * s
    y -= 6 * s
    for i, (txt, col, size) in enumerate(lines):
        blf.size(0, size * s)
        blf.color(0, 0, 0, 0, 0.6)
        blf.position(0, x + 1, y - i * 15 * s - 1, 0)
        blf.draw(0, txt)
        blf.color(0, *col)
        blf.position(0, x, y - i * 15 * s, 0)
        blf.draw(0, txt)


def overlay_on():
    global _draw3d, _draw2d
    if _draw3d is None:
        _draw3d = bpy.types.SpaceView3D.draw_handler_add(_draw_lines, (), 'WINDOW', 'POST_VIEW')
        _draw2d = bpy.types.SpaceView3D.draw_handler_add(_draw_text, (), 'WINDOW', 'POST_PIXEL')


def overlay_off():
    global _draw3d, _draw2d
    _overlay["lines"], _overlay["text"] = [], []
    if _draw3d is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw3d, 'WINDOW')
        bpy.types.SpaceView3D.draw_handler_remove(_draw2d, 'WINDOW')
        _draw3d = _draw2d = None


def set_lines(mw, edges, color):
    pts = []
    for e in edges:
        pts.append(mw @ e.verts[0].co)
        pts.append(mw @ e.verts[1].co)
    _overlay["lines"] = pts
    _overlay["color"] = color


def hud(event, lines):
    _overlay["pos"] = (event.mouse_region_x, event.mouse_region_y)
    _overlay["text"] = lines


WHITE, GREY, GOLD = (0.95, 0.96, 0.97, 1), (0.62, 0.65, 0.7, 1), (1.0, 0.8, 0.25, 1)


def _redraw(context):
    if context.area is not None:
        context.area.tag_redraw()


# ---------------------------------------------------------------------------
# Modal Seam
# ---------------------------------------------------------------------------

MARK_KINDS = ['SEAM', 'SHARP', 'CREASE', 'BEVEL']
MARK_LABEL = {'SEAM': "Seam", 'SHARP': "Sharp", 'CREASE': "Crease", 'BEVEL': "Bevel Weight"}
SEL_MODES = ['LOOP', 'FLAT', 'PATH', 'EDGE']
MODE_LABEL = {'LOOP': "Loop", 'FLAT': "Flat border", 'PATH': "Path", 'EDGE': "Edge"}


def mark_edges(bm, edges, kind, clear=False, value=1.0):
    if kind == 'SEAM':
        for e in edges:
            e.seam = not clear
    elif kind == 'SHARP':
        for e in edges:
            e.smooth = clear
    if kind in {'SEAM', 'SHARP'}:
        return edges
    else:
        name = "crease_edge" if kind == 'CREASE' else "bevel_weight_edge"
        lay = bm.edges.layers.float.get(name)
        if lay is None:
            # a new layer re-allocates the edges: find them again by index
            idx = [e.index for e in edges]
            lay = bm.edges.layers.float.new(name)
            bm.edges.ensure_lookup_table()
            edges = [bm.edges[i] for i in idx]
        for e in edges:
            e[lay] = 0.0 if clear else value
    return edges


def is_marked(bm, e, kind):
    if kind == 'SEAM':
        return e.seam
    if kind == 'SHARP':
        return not e.smooth
    lay = bm.edges.layers.float.get("crease_edge" if kind == 'CREASE' else "bevel_weight_edge")
    return lay is not None and e[lay] > 0.0


class MODPRO_OT_modal_seam(bpy.types.Operator):
    """Mark seams, sharps, creases or bevel weights by hovering. Click marks, Shift+click clears, drag paints.
Modes: Loop, Flat border, Path, Edge (1–4 or Tab). Kind: S seam, H sharp, C crease, B bevel weight"""
    bl_idname = "modpro.modal_seam"
    bl_label = "Modal Seam"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Mark", default='SEAM', items=[(k, MARK_LABEL[k], "") for k in MARK_KINDS])
    mode: EnumProperty(name="Mode", default='LOOP', items=[(k, MODE_LABEL[k], "") for k in SEL_MODES])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if context.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        self.obj = context.active_object
        self.bm = bmesh.from_edit_mesh(self.obj.data)
        self.pk = Picker(self.obj, self.bm)
        self.angle = radians(5)
        self.anchor = None
        self.preview = []
        self.painting = None
        self.count = 0
        overlay_on()
        self._update(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _set(self, face, edge):
        if edge is None:
            return []
        if self.mode == 'LOOP':
            return edge_loop(edge)
        if self.mode == 'FLAT':
            return region_border(flat_region(face, self.angle))
        if self.mode == 'PATH' and self.anchor is not None and self.anchor.is_valid:
            a = self.anchor
            tgt = min(edge.verts, key=lambda v: (v.co - a.co).length)
            far = edge.other_vert(tgt)
            path = shortest_path(self.bm, a, tgt)
            return path + [edge] if far is not a else path
        return [edge]

    def _update(self, context, event):
        face, edge, _loc = self.pk.pick(context, event.mouse_region_x, event.mouse_region_y)
        self.hover = (face, edge)
        self.preview = self._set(face, edge)
        set_lines(self.obj.matrix_world, self.preview, SEAM_COLORS[self.kind])
        lines = [(f"MODAL SEAM · {MARK_LABEL[self.kind]}", WHITE, 12),
                 (f"{MODE_LABEL[self.kind if False else self.mode]}  ·  {len(self.preview)} edges"
                  + (f"  ·  {degrees(self.angle):.0f}°" if self.mode == 'FLAT' else ""), GOLD, 11),
                 ("Click mark · Shift clear · 1–4 / Tab mode · S H C B kind · Enter done", GREY, 9.5)]
        if self.mode == 'PATH':
            lines.insert(2, ("Path from the last click" if self.anchor else "Click: start of the path", GREY, 10))
        if self.mode == 'FLAT':
            lines.insert(2, ("Ctrl+wheel: flatness angle", GREY, 10))
        hud(event, lines)
        _redraw(context)

    def _apply(self, clear):
        if not self.preview:
            return
        hov = self.hover[1].index if self.hover[1] is not None else None
        anc = self.anchor.index if self.anchor is not None and self.anchor.is_valid else None
        n_layers = len(self.bm.edges.layers.float)
        mark_edges(self.bm, self.preview, self.kind, clear)
        if len(self.bm.edges.layers.float) != n_layers:      # elements re-allocated: refresh what we hold
            self.pk = Picker(self.obj, self.bm)
            self.anchor = self.bm.verts[anc] if anc is not None else None
            self.hover = (None, self.bm.edges[hov] if hov is not None else None)
            self.preview = []
        self.count += len(self.preview) or 1
        if self.mode == 'PATH' and self.hover[1] is not None:
            e = self.hover[1]
            self.anchor = e.verts[1] if self.anchor is None or (e.verts[1].co - self.anchor.co).length > \
                (e.verts[0].co - self.anchor.co).length else e.verts[0]
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=False, destructive=False)

    def modal(self, context, event):
        if context.area is None:
            return self._end(context, {'CANCELLED'})
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} \
                and not event.ctrl:
            return {'PASS_THROUGH'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.ctrl:
            self.angle = max(radians(0.5), min(radians(60), self.angle + radians(1 if event.type == 'WHEELUPMOUSE' else -1)))
            self._update(context, event)
            return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE':
            self._update(context, event)
            if self.painting is not None and self.mode in {'LOOP', 'EDGE'}:
                self._apply(self.painting)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE':
            if event.value == 'PRESS':
                self.painting = event.shift
                self._apply(event.shift)
                self._update(context, event)
            elif event.value == 'RELEASE':
                self.painting = None
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS':
            keys = {'ONE': 'LOOP', 'TWO': 'FLAT', 'THREE': 'PATH', 'FOUR': 'EDGE'}
            kinds = {'S': 'SEAM', 'H': 'SHARP', 'C': 'CREASE', 'B': 'BEVEL'}
            if event.type in keys:
                self.mode = keys[event.type]
            elif event.type == 'TAB':
                self.mode = SEL_MODES[(SEL_MODES.index(self.mode) + 1) % len(SEL_MODES)]
            elif event.type in kinds:
                self.kind = kinds[event.type]
            elif event.type in {'RET', 'NUMPAD_ENTER', 'RIGHTMOUSE', 'ESC', 'SPACE'}:
                return self._end(context, {'FINISHED'})
            else:
                return {'RUNNING_MODAL'}
            self.anchor = None if event.type != 'TAB' or self.mode != 'PATH' else self.anchor
            self._update(context, event)
        return {'RUNNING_MODAL'}

    def _end(self, context, result):
        overlay_off()
        if context.area is not None:
            context.area.tag_redraw()
        if self.count:
            self.report({'INFO'}, f"{MARK_LABEL[self.kind]}: {self.count} edges marked")
        return result


# ---------------------------------------------------------------------------
# Bend Face
# ---------------------------------------------------------------------------

class MODPRO_OT_bend_face(bpy.types.Operator):
    """Fold faces around an edge: click the edge, drag to set the angle, release to finish (Ctrl: 15° steps,
Shift: fine). Bends the selected faces, or the flat area under the mouse. A History step: change the angle later"""
    bl_idname = "modpro.bend_face"
    bl_label = "Bend Face"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if context.mode != 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        self.obj = context.active_object
        self._pick_setup()
        self.phase = 'PICK'
        self.step_index = None
        overlay_on()
        self._hover(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _pick_setup(self):
        self.bm = bmesh.from_edit_mesh(self.obj.data)
        self.pk = Picker(self.obj, self.bm)
        self.sel = {f for f in self.bm.faces if f.select}
        self.border = set(region_border(self.sel)) if self.sel else None

    def _faces_for(self, face, edge):
        if self.sel:
            return self.sel
        return flat_region(face) if face is not None else set()

    def _hover(self, context, event):
        face, edge, _loc = self.pk.pick(context, event.mouse_region_x, event.mouse_region_y, self.border)
        self.hover = (face, edge)
        set_lines(self.obj.matrix_world, [edge] if edge else [], CUT_COLOR)
        _overlay["width"] = 4.0
        hud(event, [("BEND FACE", WHITE, 12),
                     ("Selected faces" if self.sel else "Flat area under the mouse", GOLD, 11),
                     ("Click an edge, then drag the angle · Esc cancel", GREY, 9.5)])
        _redraw(context)

    def _start_bend(self, context, event):
        from . import tweak
        face, edge = self.hover
        if edge is None:
            return False
        faces = self._faces_for(face, edge)
        if not faces:
            return False
        a, b = edge.verts[0].co.copy(), edge.verts[1].co.copy()
        # orient the axis so that a positive angle lifts the faces along their normal
        cen = sum((f.calc_center_median() for f in faces), Vector()) / len(faces)
        nrm = sum((f.normal for f in faces), Vector()).normalized()
        ax = (b - a).normalized()
        test = (Matrix.Translation(a) @ Matrix.Rotation(0.1, 4, ax) @ Matrix.Translation(-a)) @ cen
        if (test - cen).dot(nrm) < 0:
            a, b = b, a
        for f in self.bm.faces:
            f.select_set(f in faces)
        self.bm.select_flush_mode()
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=False, destructive=False)
        st = tweak.start(context, 'BEND', bend_a=a, bend_b=b, bend_angle=0.0)
        if st is None:
            return False
        h = self.obj.modpro_hist
        self.step_index = len(h.steps) - 1
        self.x0 = event.mouse_region_x
        self.edge_pts = (self.obj.matrix_world @ a, self.obj.matrix_world @ b)
        return True

    def _drag(self, context, event):
        h = self.obj.modpro_hist
        if self.step_index is None or self.step_index >= len(h.steps):
            return
        from .panel import scale
        dx = (event.mouse_region_x - self.x0) / scale()
        ang = radians(dx * (0.05 if event.shift else 0.5))
        if event.ctrl:
            ang = round(ang / radians(15)) * radians(15)
        st = h.steps[self.step_index]
        if abs(st.bend_angle - ang) > 1e-6:
            st.bend_angle = ang
        _overlay["lines"] = list(self.edge_pts)
        hud(event, [("BEND FACE", WHITE, 12), (f"{degrees(ang):.1f}°", GOLD, 13),
                    ("Ctrl 15° steps · Shift fine · release to finish · Esc cancel", GREY, 9.5)])
        _redraw(context)

    def modal(self, context, event):
        if context.area is None:
            return self._end(context, {'CANCELLED'})
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        if self.phase == 'PICK':
            if event.type == 'MOUSEMOVE':
                self._hover(context, event)
            elif event.type == 'LEFTMOUSE' and event.value == 'PRESS':
                if self._start_bend(context, event):
                    self.phase = 'DRAG'
                else:
                    self.report({'WARNING'}, "Point at an edge of the faces to bend")
            elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
                return self._end(context, {'CANCELLED'})
            return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE' or event.type in {'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            self._drag(context, event)
        elif event.type == 'LEFTMOUSE' and event.value in {'RELEASE', 'PRESS'}:
            return self._end(context, {'FINISHED'})
        elif event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            return self._end(context, {'FINISHED'})
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self._remove_step(context)
            return self._end(context, {'CANCELLED'})
        return {'RUNNING_MODAL'}

    def _remove_step(self, context):
        h = self.obj.modpro_hist
        if self.step_index is not None and self.step_index < len(h.steps):
            h.active = self.step_index
            try:
                bpy.ops.modpro.hist(action='DELETE')
            except RuntimeError:
                pass

    def _end(self, context, result):
        overlay_off()
        _overlay["width"] = 3.0
        if context.area is not None:
            context.area.tag_redraw()
        return result


# ---------------------------------------------------------------------------
# Edge Cutter: a clean bevel made with a boolean cut
# ---------------------------------------------------------------------------

EC_KEY = "modpro_edgecut_data"
EC_LIFT, EC_STEP = 2e-3, 2e-2      # (x width) the section's ends off the faces / corner sections off the vertex


def _chain_data(bm, edges):
    """Ordered chains with, per edge, the two faces' inward tangents and normals (part space).
    -> (chains, skipped) ; chain = {"pts": [...], "closed": bool, "edges": [[tA, nA, tB, nB], ...]}"""
    from .geomops import _chains
    out, skipped = [], 0
    edges = [e for e in edges if len(e.link_faces) == 2]
    chains = _chains(edges) or []
    for order, closed, _comp in chains:
        n = len(order)
        if n < 2:
            continue
        segs = []
        ok = True
        m = n if closed else n - 1
        for i in range(m):
            v1, v2 = order[i], order[(i + 1) % n]
            e = next((x for x in v1.link_edges if x.other_vert(v1) is v2), None)
            if e is None:
                ok = False
                break
            d = (v2.co - v1.co).normalized()
            fa = fb = None
            for lp in e.link_loops:
                if lp.vert is v1:
                    fa = lp.face
                else:
                    fb = lp.face
            if fa is None or fb is None:
                ok = False
                break
            na, nb = fa.normal.copy(), fb.normal.copy()
            ta, tb = na.cross(d).normalized(), nb.cross(-d).normalized()
            if ta.dot(nb) > -1e-4:                 # not an outer (convex) edge
                ok = False
                break
            segs.append([list(ta), list(na), list(tb), list(nb)])
        if not ok:
            skipped += 1
            continue
        out.append({"pts": [list(v.co) for v in order], "closed": closed, "edges": segs})
    return out, skipped


def _profile(ta, na, tb, nb, w, mode, segments):
    """Offset vectors (perpendicular to the edge) of the cut's cross-section: out beyond the edge, then the
    rounded / flat side from face B (pb) to face A (pa)."""
    pa, pb = ta * w, tb * w
    out_dir = (na + nb).normalized()
    o = out_dir * w * 1.2
    ext = (pa - pb).normalized() * w * 0.04
    head = [pa + ext, o, pb - ext]
    if mode == 'CHAMFER':
        # pb and pa as real points of the section: without them the cut line was where the cutter's long faces
        # crossed the part, and on curved loops (a cylinder rim) it left pairs of points 1e-6 apart at every corner
        side = [pb, pa]
    elif mode == 'CONTINUOUS':
        # superellipse corner (G2): K + pa*(1-x) + pb*(1-y), K = the edge itself (origin here). pb -> pa, the same
        # way round as the arc: the other way the section crossed itself (a bow tie) and the boolean left the part
        # open (8 open edges on a cube)
        from .corners import corner_point, G2_EXPONENT
        side = []
        for k in range(segments + 1):
            x, y = corner_point(k / segments, G2_EXPONENT)
            side.append(pa * (1 - x) + pb * (1 - y))
    else:
        # round: arc tangent to both faces
        dn = nb - na
        s = (pb - pa).dot(dn) / max(dn.length_squared, 1e-12)
        c = pa - na * s
        ra, rb = pa - c, pb - c
        phi = ra.angle(rb, 0.0)
        if phi < 1e-6:
            return head
        side = []
        for k in range(segments, -1, -1):
            t = k / segments
            side.append(c + ra * (sin((1 - t) * phi) / sin(phi)) + rb * (sin(t * phi) / sin(phi)))
    # the two ends sit a hair off their faces (outside): a section that only touches a face along a line left
    # slivers and doubled points on tilted faces (bevelled blockouts); crossing it cleanly leaves none. 1e-3 of the
    # width (plus a float step) is far below anything you can see
    lift = w * EC_LIFT + 1e-6
    side[0] = side[0] + nb * lift
    side[-1] = side[-1] + na * lift
    return head + side


def _miter(u1, d1, u2, d2):
    """Point offset x from the vertex whose projections across both edges are u1 and u2."""
    if abs(d1.dot(d2)) > 0.9999:
        return (u1 + u2) * 0.5
    # x = u1 + a*d1 = u2 + b*d2  -> solve a, b (least squares)
    r = u2 - u1
    m11, m12, m22 = d1.dot(d1), -d1.dot(d2), d2.dot(d2)
    r1, r2 = d1.dot(r), -d2.dot(r)
    det = m11 * m22 - m12 * m12
    if abs(det) < 1e-12:
        return (u1 + u2) * 0.5
    a = (r1 * m22 - m12 * r2) / det
    return u1 + d1 * a


def build_cutter_mesh(me, data, width, segments, mode):
    bm = bmesh.new()
    for ch in data:
        pts = [Vector(p) for p in ch["pts"]]
        closed = ch["closed"]
        segs = [[Vector(x) for x in s] for s in ch["edges"]]
        n, m = len(pts), len(segs)
        dirs = [(pts[(i + 1) % n] - pts[i]).normalized() for i in range(m)]
        profs = [_profile(*segs[i], width, mode, segments) for i in range(m)]
        rings = []
        for j in range(n):
            if closed:
                i0, i1 = (j - 1) % m, j % m
            else:
                i0, i1 = max(j - 1, 0), min(j, m - 1)
            base = pts[j]
            if i0 == i1:
                off = profs[i0]
                ring = [base + u for u in off]
                if not closed and j in (0, n - 1):           # a little past the ends: clean boolean
                    push = dirs[i0] * (width * 0.02) * (-1 if j == 0 else 1)
                    ring = [p + push for p in ring]
            else:
                ring = [base + _miter(profs[i0][k], dirs[i0], profs[i1][k], dirs[i1]) for k in range(len(profs[i0]))]
                # the corner's section a hair along the chain, off the part's vertex: in the miter plane it ran
                # along the part's own edges there (a cylinder's or a box's side edges) and the cut left pairs of
                # points 1e-8 apart; off it, those edges cross the cutter cleanly. Far below anything you can see
                bis = dirs[i0] + dirs[i1]
                if bis.length > 1e-6:
                    step = bis.normalized() * (width * EC_STEP + 2e-6)
                    ring = [p + step for p in ring]
            rings.append([bm.verts.new(p) for p in ring])
        k = len(rings[0])
        pairs = [(rings[j], rings[j + 1]) for j in range(n - 1)]
        if closed:
            pairs.append((rings[-1], rings[0]))
        for r1, r2 in pairs:
            for q in range(k):
                q2 = (q + 1) % k
                try:
                    bm.faces.new((r1[q], r1[q2], r2[q2], r2[q]))
                except ValueError:
                    pass
        if not closed:
            for r in (rings[0], rings[-1]):
                try:
                    bm.faces.new(r)
                except ValueError:
                    pass
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-7)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    me.update()


def rebuild(cutter):
    data = cutter.get(EC_KEY)
    if not data:
        return
    s = cutter.modpro_edgecut
    build_cutter_mesh(cutter.data, json.loads(data), s.width, s.segments, s.mode)


def _ec_update(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object) and obj.get(EC_KEY):
        rebuild(obj)


class ModProEdgeCut(bpy.types.PropertyGroup):
    width: FloatProperty(name="Width", default=0.1, min=0.0001, soft_max=10.0, subtype='DISTANCE', precision=4,
                         update=_ec_update, description="How far the bevel reaches into each face")
    segments: IntProperty(name="Segments", default=6, min=1, max=64, update=_ec_update)
    mode: EnumProperty(name="Shape", default='ROUND', update=_ec_update, items=[
        ('ROUND', "Round", "A circular fillet (G1)"), ('CHAMFER', "Chamfer", "A flat bevel"),
        ('CONTINUOUS', "Continuous", "Curvature-continuous corner (G2): reflections flow over the edge")])


EC_WELD = "Edge Cut Weld"          # the modifier (Geometry Nodes) right after the part's cuts
EC_WELD_GROUP = "Mako Edge Cut Weld"
EC_WELD_REL = 1e-5                 # (x the part's size) seam points closer than this along an edge are one point
_EC_LOOSE = "_mako_ecw_loose"


def _weld_group():
    """Merge by Distance (Connected: only along edges shorter than EC_WELD_REL x the diagonal of the part's box,
    worked out live, so a resized part keeps the same weld), then delete the edges the merge left without faces
    (it can, where a collapsed tiny edge took a sliver triangle with it). Edges that had no faces before (wires
    of your own) are kept."""
    g = bpy.data.node_groups.get(EC_WELD_GROUP)
    if g is not None and g.bl_idname == 'GeometryNodeTree' and g.get("mako_ecw") == 1:
        return g
    g = bpy.data.node_groups.new(EC_WELD_GROUP, 'GeometryNodeTree')
    g["mako_ecw"] = 1
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = g.nodes, g.links
    gi = N.new('NodeGroupInput')
    box = N.new('GeometryNodeBoundBox')
    L.new(gi.outputs[0], box.inputs[0])
    diag = N.new('ShaderNodeVectorMath')
    diag.operation = 'DISTANCE'
    L.new(box.outputs["Min"], diag.inputs[0])
    L.new(box.outputs["Max"], diag.inputs[1])
    dist = N.new('ShaderNodeMath')
    dist.operation = 'MULTIPLY'
    dist.inputs[1].default_value = EC_WELD_REL
    L.new(diag.outputs["Value"], dist.inputs[0])
    go = N.new('NodeGroupOutput')
    nb0 = N.new('GeometryNodeInputMeshEdgeNeighbors')
    was = N.new('FunctionNodeBooleanMath')
    was.operation = 'NOT'
    L.new(nb0.outputs["Face Count"], was.inputs[0])            # (int -> bool: has faces)
    store = N.new('GeometryNodeStoreNamedAttribute')
    store.data_type, store.domain = 'BOOLEAN', 'EDGE'
    store.inputs["Name"].default_value = _EC_LOOSE
    L.new(gi.outputs[0], store.inputs["Geometry"])
    L.new(was.outputs[0], store.inputs["Value"])
    merge = N.new('GeometryNodeMergeByDistance')
    if hasattr(merge, "mode"):                                  # (older Blender: a node property)
        merge.mode = 'CONNECTED'
    else:                                                       # (newer: a menu input)
        merge.inputs["Mode"].default_value = 'Connected'
    L.new(store.outputs[0], merge.inputs["Geometry"])
    L.new(dist.outputs[0], merge.inputs["Distance"])
    nb1 = N.new('GeometryNodeInputMeshEdgeNeighbors')
    old = N.new('GeometryNodeInputNamedAttribute')
    old.data_type = 'BOOLEAN'
    old.inputs["Name"].default_value = _EC_LOOSE
    nor = N.new('FunctionNodeBooleanMath')
    nor.operation = 'NOR'                                       # no faces now and had faces before
    L.new(nb1.outputs["Face Count"], nor.inputs[0])
    L.new(old.outputs["Attribute"], nor.inputs[1])
    dele = N.new('GeometryNodeDeleteGeometry')
    dele.domain, dele.mode = 'EDGE', 'EDGE_FACE'
    L.new(merge.outputs[0], dele.inputs["Geometry"])
    L.new(nor.outputs[0], dele.inputs["Selection"])
    rem = N.new('GeometryNodeRemoveAttribute')
    rem.inputs["Name"].default_value = _EC_LOOSE
    L.new(dele.outputs[0], rem.inputs["Geometry"])
    L.new(rem.outputs[0], go.inputs[0])
    for k, n in enumerate((gi, box, diag, dist, nb0, was, store, merge, nb1, old, nor, dele, rem, go)):
        n.location = (k * 180, 0)
    return g


def ensure_cut_weld(obj):
    """The Edge Cut Weld right after the part's cuts. The Exact boolean works in floats: where a cutter's face
    crosses the part right next to one of its edges (tilted, scaled or curved parts), it can leave a seam point and
    a twin ~1e-7 away, joined by a tiny edge. Merging along edges shorter than 1e-6 of the part's size collapses
    just those tiny seam edges (nothing you model is that short), and the edges a collapse leaves without faces
    go too: the result stays closed, with no doubled points. Owned by no History step (the History never adds,
    hides or removes it); the cutters stay live. Returns the modifier (None without cuts)."""
    from .hs_tools import cut_mods
    cuts = [m for m, _c, _o in cut_mods(obj)]
    if not cuts:
        return None
    m = obj.modifiers.get(EC_WELD)
    if m is not None and m.type != 'NODES':
        obj.modifiers.remove(m)
        m = None
    g = _weld_group()
    if m is None:
        m = obj.modifiers.new(EC_WELD, 'NODES')
        m.show_expanded = False
    if m.node_group is not g:
        m.node_group = g
    mods = list(obj.modifiers)
    last = max(mods.index(c) for c in cuts)
    i = mods.index(m)
    want = last + 1 if i > last else last
    if i != want:
        obj.modifiers.move(i, want)
    return m


def make_edge_cutter(context, obj, data, width, segments, mode):
    from .hs_tools import _add_boolean, _style_cutter
    me = bpy.data.meshes.new(f"{obj.name} Edge Cut")
    cutter = bpy.data.objects.new(f"{obj.name} Edge Cut", me)
    for coll in obj.users_collection:
        coll.objects.link(cutter)
    cutter.matrix_world = obj.matrix_world.copy()
    cutter[EC_KEY] = json.dumps(data)
    s = cutter.modpro_edgecut
    s["width"], s["segments"], s["mode"] = width, segments, {'ROUND': 0, 'CHAMFER': 1, 'CONTINUOUS': 2}.get(mode, 0)
    rebuild(cutter)
    _style_cutter(cutter, obj)
    m = _add_boolean(obj, cutter, 'DIFFERENCE')
    try:
        m.show_in_editmode = True
    except AttributeError:
        pass
    w = ensure_cut_weld(obj)
    if w is not None:
        try:
            w.show_in_editmode = True
        except AttributeError:
            pass
    return cutter


def _world_per_px(context, co):
    region, rv3d = context.region, context.region_data
    a = view3d_utils.location_3d_to_region_2d(region, rv3d, co)
    if a is None:
        return 0.01
    b = view3d_utils.region_2d_to_location_3d(region, rv3d, a + Vector((100, 0)), co)
    return (b - co).length / 100.0


EC_MODES = ['FLAT', 'LOOP', 'EDGE']
EC_LABEL = {'FLAT': "Face border", 'LOOP': "Edge loop", 'EDGE': "Single edge"}


class MODPRO_OT_edge_cutter(bpy.types.Operator):
    """A clean bevel made with a boolean cut, in Edit or Object Mode: point at an edge, press and drag for the
width, wheel for segments, C flat/round, Tab what to cut (face border, loop, edge). Uses the selected edges
when there are any. The cut stays editable (select the cutter: Width, Segments, Shape)"""
    bl_idname = "modpro.edge_cutter"
    bl_label = "Edge Cutter"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        self.obj = context.active_object
        self.edit = context.mode == 'EDIT_MESH'
        if self.edit:
            self.bm = bmesh.from_edit_mesh(self.obj.data)
            self.owned = False
        else:
            self.bm = bmesh.new()
            self.bm.from_mesh(self.obj.data)
            self.owned = True
        self.bm.normal_update()
        self.pk = Picker(self.obj, self.bm)
        self.mode = 'FLAT'
        from .corners import continuous
        self.shape = 'CONTINUOUS' if continuous() else 'ROUND'
        self.segments = 6
        self.cutter = None
        self.preview = []
        overlay_on()
        sel = [e for e in self.bm.edges if e.select] if self.edit else []
        if sel:
            self.preview = sel
            if not self._begin(context, event):
                return self._end(context, {'CANCELLED'})
        else:
            self._hover(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _set(self, face, edge):
        if edge is None:
            return []
        if self.mode == 'LOOP':
            return edge_loop(edge)
        if self.mode == 'FLAT':
            return region_border(flat_region(face))
        return [edge]

    def _hover(self, context, event):
        face, edge, _loc = self.pk.pick(context, event.mouse_region_x, event.mouse_region_y)
        self.preview = self._set(face, edge)
        set_lines(self.obj.matrix_world, self.preview, CUT_COLOR)
        hud(event, [("EDGE CUTTER", WHITE, 12), (f"{EC_LABEL[self.mode]}  ·  {self.shape.title()}", GOLD, 11),
                    ("Press and drag: width · Tab what to cut · C round/flat · Esc cancel", GREY, 9.5)])
        _redraw(context)

    def _begin(self, context, event):
        data, skipped = _chain_data(self.bm, self.preview)
        if not data:
            self.report({'WARNING'}, "Edge Cutter needs outer (convex) edges between two faces")
            return False
        if skipped:
            self.report({'INFO'}, f"{skipped} chain(s) skipped: inner or open edges")
        self.data = data
        pts = [self.obj.matrix_world @ Vector(p) for ch in data for p in ch["pts"]]
        self.center = sum(pts, Vector()) / len(pts)
        self.wpp = _world_per_px(context, self.center)
        scale = self.obj.matrix_world.to_scale()
        self.local = 1.0 / max(sum(abs(c) for c in scale) / 3.0, 1e-9)
        self.x0 = event.mouse_region_x
        lens = [(Vector(ch["pts"][i + 1]) - Vector(ch["pts"][i])).length
                for ch in data for i in range(len(ch["pts"]) - 1)]
        self.max_w = (min(lens) * 0.49) if lens else 1.0
        w0 = min(self.max_w * 0.25, 30 * self.wpp * self.local)
        self.cutter = make_edge_cutter(context, self.obj, data, w0, self.segments, self.shape)
        self.cutter.select_set(False)
        _overlay["lines"] = []
        self.phase_drag = True
        return True

    def _drag(self, context, event):
        if self.cutter is None:
            return
        dx = max(0.0, event.mouse_region_x - self.x0 + 30)
        w = max(1e-4, min(self.max_w, dx * self.wpp * self.local * (0.2 if event.shift else 1.0)))
        s = self.cutter.modpro_edgecut
        s.width = w
        from .measure import fmt
        try:
            txt = fmt(context.scene, w / self.local)
        except Exception:
            txt = f"{w / self.local:.4f}"
        hud(event, [("EDGE CUTTER", WHITE, 12), (f"{s.mode.title()} · width {txt} · {s.segments} seg", GOLD, 11),
                    ("Drag width · wheel segments · C round/flat · Shift fine · release done · Esc cancel", GREY, 9.5)])
        _redraw(context)

    def modal(self, context, event):
        if context.area is None:
            return self._end(context, {'CANCELLED'})
        dragging = self.cutter is not None
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and dragging:
            s = self.cutter.modpro_edgecut
            s.segments = max(1, min(64, s.segments + (1 if event.type == 'WHEELUPMOUSE' else -1)))
            self.segments = s.segments
            self._drag(context, event)
            return {'RUNNING_MODAL'}
        if event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            if dragging:
                self._drag(context, event)
            else:
                self._hover(context, event)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type == 'C':
            self.shape = {'CONTINUOUS': 'ROUND', 'ROUND': 'CHAMFER', 'CHAMFER': 'CONTINUOUS'}[self.shape]
            if dragging:
                self.cutter.modpro_edgecut.mode = self.shape
                self._drag(context, event)
            else:
                self._hover(context, event)
            return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and event.type == 'TAB' and not dragging:
            self.mode = EC_MODES[(EC_MODES.index(self.mode) + 1) % len(EC_MODES)]
            self._hover(context, event)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE':
            if event.value == 'PRESS' and not dragging:
                if self.preview and self._begin(context, event):
                    self._drag(context, event)
                return {'RUNNING_MODAL'}
            if event.value == 'RELEASE' and dragging:
                return self._end(context, {'FINISHED'})
            return {'RUNNING_MODAL'}
        if event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS' and dragging:
            return self._end(context, {'FINISHED'})
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            if dragging:
                self._remove(context)
            return self._end(context, {'CANCELLED'})
        return {'RUNNING_MODAL'}

    def _remove(self, context):
        c = self.cutter
        if c is None:
            return
        for m in list(self.obj.modifiers):
            if (getattr(m, "object", None) is c) or (m.type == 'NODES' and c.name in m.name):
                self.obj.modifiers.remove(m)
        me = c.data
        bpy.data.objects.remove(c)
        if me.users == 0:
            bpy.data.meshes.remove(me)
        self.cutter = None

    def _end(self, context, result):
        overlay_off()
        if getattr(self, "owned", False):
            self.bm.free()
        if context.area is not None:
            context.area.tag_redraw()
        return result


def part_bevel(obj):
    """The part's own Bevel modifier (not the Seam Bevel)."""
    if obj is None:
        return None
    return next((m for m in obj.modifiers if m.type == 'BEVEL' and m.name != "Seam Bevel"), None)


class MODPRO_OT_seam_style(bpy.types.Operator):
    """How the cut edges look: Round (fillet), Chamfer (flat), Sharp (no bevel), or the same as the part's own
Bevel modifier"""
    bl_idname = "modpro.seam_style"
    bl_label = "Cut Edges"
    bl_options = {'REGISTER', 'UNDO'}

    style: EnumProperty(name="Style", items=[('ROUND', "Fillet", ""), ('CHAMFER', "Chamfer", ""), ('SHARP', "Sharp", ""),
                               ('MATCH', "Use Part's Bevel", "")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        t = o.parent if o is not None and o.get("modpro_cutter") is not None and o.parent else o
        return t is not None and t.type == 'MESH' and t.modifiers.get("Seam Bevel") is not None

    def execute(self, context):
        o = context.active_object
        t = o.parent if o.get("modpro_cutter") is not None and o.parent else o
        bev = t.modifiers.get("Seam Bevel")
        bev.show_viewport = bev.show_render = self.style != 'SHARP'
        if self.style == 'ROUND':
            bev.segments = max(bev.segments, 6) if bev.segments > 1 else 6
            from .corners import setup_bevel
            setup_bevel(bev)
        elif self.style == 'CHAMFER':
            bev.segments = 1
        elif self.style == 'MATCH':
            pb = part_bevel(t)
            if pb is None:
                self.report({'WARNING'}, "This part has no Bevel modifier of its own")
                return {'CANCELLED'}
            bev.width, bev.segments, bev.profile = pb.width, pb.segments, pb.profile
            bev.offset_type = pb.offset_type
        return {'FINISHED'}


class MODPRO_OT_edgecut_match(bpy.types.Operator):
    """Give this Edge Cut the same width and segments as the part's own Bevel modifier"""
    bl_idname = "modpro.edgecut_match"
    bl_label = "Use Part's Bevel"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.get(EC_KEY) and o.parent is not None

    def execute(self, context):
        o = context.active_object
        pb = part_bevel(o.parent)
        if pb is None:
            self.report({'WARNING'}, "This part has no Bevel modifier of its own")
            return {'CANCELLED'}
        s = o.modpro_edgecut
        s.segments = max(pb.segments, 1)
        s.mode = 'CHAMFER' if pb.segments <= 1 else 'ROUND'
        s.width = pb.width
        return {'FINISHED'}


classes = (ModProEdgeCut, MODPRO_OT_modal_seam, MODPRO_OT_bend_face, MODPRO_OT_edge_cutter, MODPRO_OT_seam_style,
           MODPRO_OT_edgecut_match)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_edgecut = PointerProperty(type=ModProEdgeCut)


def unregister():
    overlay_off()
    del bpy.types.Object.modpro_edgecut
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
