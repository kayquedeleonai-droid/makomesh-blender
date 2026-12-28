# Mako Mesh — Fast modal edit tools: Resample, Quick Loops, Slide Merge, Smart Slide, Attach
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Fast modal edit tools, after SORT Toolkit: Resample, Quick Loops, Slide Merge, Smart Slide, Attach.

The geometry lives in plain functions (resample_band, quick_loops, slide_merge, place_on_surface) so it can be
tested without a screen; the operators add the mouse, the wheel and the text next to the cursor.
"""
import math
import bpy
import bmesh
from mathutils import Vector, Matrix
from bpy_extras import view3d_utils
from bpy.props import IntProperty, FloatProperty

from .edgetools import Picker, overlay_on, overlay_off, set_lines, hud, _redraw, WHITE, GREY, GOLD

LOOP_COLOR = (1.0, 0.82, 0.2, 1.0)
MERGE_COLOR = (0.35, 0.85, 1.0, 1.0)


# =============================================================================
# Resample: change the number of segments of a rounded band, keeping its shape
# =============================================================================

def _edge_classes(faces):
    """Split the edges of a quad region into two directions (0/1) by walking across the quads."""
    cls = {}
    fset = set(faces)
    for seed in faces:
        if seed.edges[0] in cls:
            continue
        e = list(seed.edges)
        cls[e[0]] = cls[e[2]] = 0
        cls[e[1]] = cls[e[3]] = 1
        stack = [seed]
        seen = {seed}
        while stack:
            f = stack.pop()
            fe = list(f.edges)
            for i, ed in enumerate(fe):
                for g in ed.link_faces:
                    if g is f or g not in fset or g in seen or len(g.verts) != 4:
                        continue
                    ge = list(g.edges)
                    j = ge.index(ed)
                    c = cls[ed]
                    for k in range(4):
                        cls.setdefault(ge[k], c if (k - j) % 2 == 0 else 1 - c)
                    seen.add(g)
                    stack.append(g)
    return cls


def _curve_points(pts, n):
    """n+1 points at equal arc length along a centripetal Catmull-Rom curve through pts (ends kept)."""
    if len(pts) < 2:
        return list(pts)
    P = [pts[0] * 2 - pts[1]] + list(pts) + [pts[-1] * 2 - pts[-2]]

    def seg(p0, p1, p2, p3, t):
        def tj(ti, a, b):
            return ti + max((b - a).length, 1e-9) ** 0.5
        t0 = 0.0
        t1 = tj(t0, p0, p1)
        t2 = tj(t1, p1, p2)
        t3 = tj(t2, p2, p3)
        u = t1 + (t2 - t1) * t
        a1 = p0 * ((t1 - u) / (t1 - t0)) + p1 * ((u - t0) / (t1 - t0))
        a2 = p1 * ((t2 - u) / (t2 - t1)) + p2 * ((u - t1) / (t2 - t1))
        a3 = p2 * ((t3 - u) / (t3 - t2)) + p3 * ((u - t2) / (t3 - t2))
        b1 = a1 * ((t2 - u) / (t2 - t0)) + a2 * ((u - t0) / (t2 - t0))
        b2 = a2 * ((t3 - u) / (t3 - t1)) + a3 * ((u - t1) / (t3 - t1))
        return b1 * ((t2 - u) / (t2 - t1)) + b2 * ((u - t1) / (t2 - t1))

    dense = [pts[0].copy()]
    STEPS = 48
    for i in range(1, len(P) - 2):
        for k in range(1, STEPS + 1):
            dense.append(seg(P[i - 1], P[i], P[i + 1], P[i + 2], k / STEPS))
    acc = [0.0]
    for i in range(1, len(dense)):
        acc.append(acc[-1] + (dense[i] - dense[i - 1]).length)
    L = acc[-1] or 1.0
    out = [pts[0].copy()]
    j = 0
    for k in range(1, n):
        target = L * k / n
        while j < len(acc) - 2 and acc[j + 1] < target:
            j += 1
        f = (target - acc[j]) / max(acc[j + 1] - acc[j], 1e-12)
        out.append(dense[j].lerp(dense[j + 1], f))
    out.append(pts[-1].copy())
    return out


def band_info(faces):
    """-> (polylines [[verts]], cyclic) for a band of quads, or raises ValueError with a reason."""
    faces = list(faces)
    if not faces:
        raise ValueError("Select the faces of a rounded edge (a bevel or fillet band)")
    if any(len(f.verts) != 4 for f in faces):
        raise ValueError("The band must be made of quads")
    cls = _edge_classes(faces)
    fset = set(faces)
    ang = {0: [], 1: []}
    for e, c in cls.items():
        lf = [f for f in e.link_faces if f in fset]
        if len(lf) == 2:
            ang[c].append(lf[0].normal.angle(lf[1].normal, 0.0))
    avg = {c: (sum(v) / len(v) if v else 0.0) for c, v in ang.items()}
    if abs(avg[0] - avg[1]) < math.radians(0.5):
        raise ValueError("Can't tell which way the band is rounded (is it flat?)")
    rail = 0 if avg[0] > avg[1] else 1          # edges along the chain: the normal turns across them
    prof = 1 - rail                             # edges along the profile
    # profile polylines = chains of profile edges
    padj = {}
    for e, c in cls.items():
        if c == prof:
            a, b = e.verts
            padj.setdefault(a, []).append(b)
            padj.setdefault(b, []).append(a)
    lines, seen = [], set()
    for v in padj:
        if v in seen or len(padj[v]) != 1:
            continue
        line = [v]
        seen.add(v)
        prev, cur = None, v
        while True:
            nxt = [w for w in padj[cur] if w is not prev and w not in seen]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            line.append(cur)
            seen.add(cur)
        lines.append(line)
    if not lines:
        raise ValueError("The band closes on itself across the profile: select an open rounded band")
    nseg = len(lines[0]) - 1
    if any(len(l) - 1 != nseg for l in lines):
        raise ValueError("The band's profiles have different segment counts")
    # order the profiles along the chain via rail edges (j-th vertex to j-th vertex)
    vline = {}
    for i, l in enumerate(lines):
        for j, v in enumerate(l):
            vline[v] = (i, j)
    nb = {i: set() for i in range(len(lines))}
    for e, c in cls.items():
        if c == rail:
            a, b = e.verts
            if a in vline and b in vline and vline[a][0] != vline[b][0]:
                nb[vline[a][0]].add(vline[b][0])
    ends = [i for i, s in nb.items() if len(s) == 1]
    start = ends[0] if ends else 0
    order, seenl, cur = [start], {start}, start
    while True:
        nxt = [k for k in nb[cur] if k not in seenl]
        if not nxt:
            break
        cur = nxt[0]
        order.append(cur)
        seenl.add(cur)
    cyclic = not ends and len(order) > 2
    out = [lines[order[0]]]
    for k in order[1:]:
        l = lines[k]
        prev = out[-1]
        # same direction as the previous profile: its first vertex is linked by a rail edge to prev's first
        linked = any(e.other_vert(prev[0]) is l[0] for e in prev[0].link_edges)
        if not linked:
            l = l[::-1]
        out.append(l)
    return out, cyclic


def current_segments(faces):
    lines, _c = band_info(faces)
    return len(lines[0]) - 1


def resample_band(bm, faces, n):
    """Rebuild a rounded band (fillet / bevel) with n segments across, same shape. Returns new faces."""
    n = max(1, int(n))
    lines, cyclic = band_info(faces)
    fset = set(faces)
    tmpl = next(iter(fset))
    ref_n = {f: f.normal.copy() for f in fset}
    # new points per profile
    newv = []
    interior_old = set()
    for l in lines:
        pts = _curve_points([v.co.copy() for v in l], n)
        row = [l[0]] + [bm.verts.new(p) for p in pts[1:-1]] + [l[-1]]
        newv.append(row)
        interior_old.update(l[1:-1])
    # faces outside the band that use a profile's inner vertices (e.g. the end caps): splice the new run in
    outside = set()
    for v in interior_old:
        for f in v.link_faces:
            if f not in fset:
                outside.add(f)
    line_of = {}
    for k, l in enumerate(lines):
        for v in l[1:-1]:
            line_of[v] = k
    replaced = []
    for f in outside:
        vs = list(f.verts)
        ks = {line_of[v] for v in vs if v in line_of}
        if len(ks) != 1:
            continue
        k = ks.pop()
        old = lines[k]
        new = newv[k]
        m = len(vs)
        try:
            i0 = vs.index(old[0])
        except ValueError:
            continue
        fwd = vs[(i0 + 1) % m] is old[1] if len(old) > 1 else True
        run = new if fwd else new[::-1]
        start = old[0] if fwd else old[-1]
        i_s = vs.index(start)
        rot = vs[i_s:] + vs[:i_s]                     # starts at the run's first vertex
        rest = rot[len(old):]
        nf_verts = run + rest
        try:
            nf = bm.faces.new(nf_verts)
            _copy_attrs(nf, f)
            replaced.append(f)
        except ValueError:
            pass
    # the band itself
    pairs = list(range(len(newv) - 1)) + ([len(newv) - 1] if cyclic else [])
    made = []
    for k in pairs:
        A, B = newv[k], newv[(k + 1) % len(newv)]
        # the old face between these two profiles gives the orientation
        ref = None
        for f in fset:
            fv = set(f.verts)
            if lines[k][0] in fv or lines[k][1] in fv:
                if any(v in fv for v in lines[(k + 1) % len(lines)]):
                    ref = f
                    break
        for j in range(n):
            quad = (A[j], A[j + 1], B[j + 1], B[j])
            try:
                f = bm.faces.new(quad)
            except ValueError:
                continue
            _copy_attrs(f, ref or tmpl)
            f.normal_update()
            if ref is not None and f.normal.dot(ref_n[ref]) < 0:
                f.normal_flip()
            made.append(f)
    bmesh.ops.delete(bm, geom=list(fset) + replaced, context='FACES_ONLY')
    loose = [v for v in interior_old if v.is_valid and not v.link_faces]
    if loose:
        bmesh.ops.delete(bm, geom=loose, context='VERTS')
    for e in list(bm.edges):
        if e.is_valid and not e.link_faces and all(v in interior_old for v in e.verts if v.is_valid):
            bm.edges.remove(e)
    return made


def _copy_attrs(dst, src):
    """Material and shading of src on dst (BMFace.copy_from needs equal vertex counts)."""
    dst.material_index = src.material_index
    dst.smooth = src.smooth


class _Snapshot:
    """Restore the edit mesh between live previews."""

    def __init__(self, obj):
        self.obj = obj
        bm = bmesh.from_edit_mesh(obj.data)
        self.copy = bm.copy()

    def restore(self):
        me = self.obj.data
        bm = bmesh.from_edit_mesh(me)
        bm.clear()
        tmp = bpy.data.meshes.new("_mp_snap")
        self.copy.to_mesh(tmp)
        bm.from_mesh(tmp)
        bpy.data.meshes.remove(tmp)
        bmesh.update_edit_mesh(me)
        return bm

    def free(self):
        self.copy.free()


class MODPRO_OT_resample(bpy.types.Operator):
    """Change how many segments a rounded edge has, keeping its shape: select the faces of a bevel or fillet band,
then turn the mouse wheel (or + / −). Enter applies, Esc cancels"""
    bl_idname = "modpro.resample"
    bl_label = "Resample"
    bl_options = {'REGISTER', 'UNDO'}

    segments: IntProperty(name="Segments", default=0, min=0, max=128, description="0 = keep the current count")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def _apply(self, context, n):
        bm = self.snap.restore()
        faces = [f for f in bm.faces if f.select]
        try:
            made = resample_band(bm, faces, n)
        except ValueError as ex:
            return str(ex)
        for f in made:
            f.select = True
        bmesh.update_edit_mesh(self.obj.data)
        return None

    def execute(self, context):
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        faces = [f for f in bm.faces if f.select]
        try:
            n = self.segments or current_segments(faces)
            made = resample_band(bm, faces, n)
        except ValueError as ex:
            self.report({'WARNING'}, str(ex))
            return {'CANCELLED'}
        for f in made:
            f.select = True
        bmesh.update_edit_mesh(obj.data)
        return {'FINISHED'}

    def invoke(self, context, event):
        self.obj = context.active_object
        bm = bmesh.from_edit_mesh(self.obj.data)
        faces = [f for f in bm.faces if f.select]
        try:
            self.n0 = current_segments(faces)
        except ValueError as ex:
            self.report({'WARNING'}, str(ex))
            return {'CANCELLED'}
        self.n = self.n0
        self.snap = _Snapshot(self.obj)
        overlay_on()
        self._hud(context, event, None)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _hud(self, context, event, err):
        lines = [("RESAMPLE", WHITE, 12), (f"Segments  {self.n}   (was {self.n0})", GOLD, 11),
                 ("Wheel / + − change · Enter apply · Esc cancel", GREY, 9.5)]
        if err:
            lines.append((err, (1, 0.45, 0.45, 1), 9.5))
        hud(event, lines)
        _redraw(context)

    def modal(self, context, event):
        if event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS', 'EQUAL', 'UP_ARROW'} and event.value == 'PRESS':
            self.n = min(128, self.n + 1)
            self._hud(context, event, self._apply(context, self.n))
        elif event.type in {'WHEELDOWNMOUSE', 'NUMPAD_MINUS', 'MINUS', 'DOWN_ARROW'} and event.value == 'PRESS':
            self.n = max(1, self.n - 1)
            self._hud(context, event, self._apply(context, self.n))
        elif event.type == 'MOUSEMOVE':
            self._hud(context, event, None)
        elif event.type in {'RET', 'NUMPAD_ENTER', 'LEFTMOUSE', 'SPACE'} and event.value == 'PRESS':
            self.snap.free()
            overlay_off()
            self.segments = self.n
            _redraw(context)
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self.snap.restore()
            self.snap.free()
            overlay_off()
            _redraw(context)
            return {'CANCELLED'}
        elif event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


# =============================================================================
# Quick Loops: several edge loops at once, count on the wheel, spread with the mouse
# =============================================================================

def edge_ring(e0):
    """Edges parallel to e0 across quads (both directions)."""
    ring, seen = [e0], {e0}
    for f0 in list(e0.link_faces):
        e, f = e0, f0
        while f is not None and len(f.verts) == 4:
            opp = next(x for x in f.edges if not (set(x.verts) & set(e.verts)))
            if opp in seen:
                break
            ring.append(opp)
            seen.add(opp)
            nxt = [g for g in opp.link_faces if g is not f]
            e, f = opp, (nxt[0] if nxt else None)
    return ring


def quick_loops(bm, e0, count, spread=1.0):
    """count new loops across the ring of e0, spread around the middle (1 = even, 0.2 = tight). -> new verts"""
    count = max(1, int(count))
    ring = edge_ring(e0)
    segs = [(e.verts[0].co.copy(), e.verts[1].co.copy()) for e in ring]
    key = lambda co: (round(co.x, 6), round(co.y, 6), round(co.z, 6))
    before = {key(v.co) for v in bm.verts}          # the op may reallocate the vertices: compare positions
    bmesh.ops.subdivide_edges(bm, edges=ring, cuts=count, use_grid_fill=True)
    new = [v for v in bm.verts if key(v.co) not in before]
    ts = [(i + 1) / (count + 1) for i in range(count)]
    ts = [0.5 + (t - 0.5) * spread for t in ts]
    groups = {}
    for v in new:
        best, bd, bt = None, 1e30, 0.0
        for k, (a, b) in enumerate(segs):
            ab = b - a
            L2 = ab.length_squared
            if L2 < 1e-18:
                continue
            t = (v.co - a).dot(ab) / L2
            if t < -1e-4 or t > 1 + 1e-4:
                continue
            d = (a + ab * t - v.co).length
            if d < bd:
                best, bd, bt = k, d, t
        if best is not None and bd < 1e-4 * max((segs[best][1] - segs[best][0]).length, 1e-6) + 1e-7:
            groups.setdefault(best, []).append((bt, v))
    for k, lst in groups.items():
        a, b = segs[k]
        lst.sort(key=lambda x: x[0])
        for (_t, v), t in zip(lst, ts):
            v.co = a.lerp(b, t)
    return new


class MODPRO_OT_quick_loops(bpy.types.Operator):
    """Add several edge loops at once: hover an edge, turn the wheel for how many, move the mouse sideways to
spread them, click to apply"""
    bl_idname = "modpro.quick_loops"
    bl_label = "Quick Loops"
    bl_options = {'REGISTER', 'UNDO'}

    count: IntProperty(name="Loops", default=2, min=1, max=64)
    spread: FloatProperty(name="Spread", default=1.0, min=0.02, max=1.0)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def invoke(self, context, event):
        self.obj = context.active_object
        self.snap = _Snapshot(self.obj)
        self.bm = bmesh.from_edit_mesh(self.obj.data)
        self.pk = Picker(self.obj, self.bm)
        self.edge_i = None
        self.x0 = event.mouse_x
        self.spread0 = self.spread
        overlay_on()
        self._hover(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _preview(self, context):
        if self.edge_i is None:
            return
        bm = self.snap.restore()
        bm.edges.ensure_lookup_table()
        e = bm.edges[self.edge_i]
        new = quick_loops(bm, e, self.count, self.spread)
        bmesh.update_edit_mesh(self.obj.data)
        lines = []
        nset = set(new)
        for ed in bm.edges:
            if ed.verts[0] in nset and ed.verts[1] in nset:
                lines.append(ed)
        set_lines(self.obj.matrix_world, lines, LOOP_COLOR)

    def _hover(self, context, event):
        bm = self.snap.restore()
        self.pk = Picker(self.obj, bm)
        _f, e, _l = self.pk.pick(context, event.mouse_region_x, event.mouse_region_y)
        self.edge_i = e.index if e is not None else None
        self._preview(context)
        self._text(context, event)

    def _text(self, context, event):
        hud(event, [("QUICK LOOPS", WHITE, 12), (f"{self.count} loop{'s' if self.count > 1 else ''} · spread "
                                                 f"{self.spread:.2f}", GOLD, 11),
                    ("Wheel = how many · Ctrl+move = spread · click apply · Esc cancel", GREY, 9.5)])
        _redraw(context)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            if event.ctrl:
                self.spread = max(0.02, min(1.0, self.spread0 + (event.mouse_x - self.x0) / 300.0))
                self._preview(context)
                self._text(context, event)
            else:
                self.x0, self.spread0 = event.mouse_x, self.spread
                self._hover(context, event)
        elif event.type in {'WHEELUPMOUSE', 'NUMPAD_PLUS', 'EQUAL'} and event.value == 'PRESS':
            self.count = min(64, self.count + 1)
            self._preview(context)
            self._text(context, event)
        elif event.type in {'WHEELDOWNMOUSE', 'NUMPAD_MINUS', 'MINUS'} and event.value == 'PRESS':
            self.count = max(1, self.count - 1)
            self._preview(context)
            self._text(context, event)
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            if self.edge_i is None:
                return {'RUNNING_MODAL'}
            self.snap.free()
            overlay_off()
            _redraw(context)
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self.snap.restore()
            self.snap.free()
            overlay_off()
            _redraw(context)
            return {'CANCELLED'}
        elif event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


# =============================================================================
# Slide Merge: drag a vertex onto another, release merges and cleans up
# =============================================================================

def slide_merge(bm, v_from, v_to):
    """Merge v_from into v_to and remove the faces/edges that collapse. -> the kept vertex"""
    co = v_to.co.copy()
    bmesh.ops.pointmerge(bm, verts=[v_from, v_to], merge_co=co)
    bmesh.ops.dissolve_degenerate(bm, dist=1e-7, edges=list(bm.edges))
    # the kept vertex is the one now at co
    best = min(bm.verts, key=lambda v: (v.co - co).length_squared)
    return best


class MODPRO_OT_slide_merge(bpy.types.Operator):
    """Merge by dragging: press on a vertex, drag it onto another one, release. Neighbors along an edge are
preferred, so the topology stays clean"""
    bl_idname = "modpro.slide_merge"
    bl_label = "Slide Merge"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def invoke(self, context, event):
        self.obj = context.active_object
        self.bm = bmesh.from_edit_mesh(self.obj.data)
        self.pk = Picker(self.obj, self.bm)
        self.src = None
        self.dst = None
        self.drag = False
        overlay_on()
        self._update(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _nearest_vert(self, context, mx, my, cands, limit=40):
        best, bd = None, limit
        for v in cands:
            p = self.pk.to2d(context.region, context.region_data, v.co)
            if p is None:
                continue
            d = (Vector((mx, my)) - p).length
            if d < bd:
                best, bd = v, d
        return best

    def _update(self, context, event):
        mx, my = event.mouse_region_x, event.mouse_region_y
        if not self.drag:
            f, _e, _l = self.pk.pick(context, mx, my)
            self.src = self._nearest_vert(context, mx, my, f.verts) if f is not None else None
            pts = []
            if self.src is not None:
                set_lines(self.obj.matrix_world, list(self.src.link_edges), MERGE_COLOR)
            else:
                set_lines(self.obj.matrix_world, [], MERGE_COLOR)
            hud(event, [("SLIDE MERGE", WHITE, 12), ("Press on a vertex and drag it onto another", GOLD, 11),
                        ("Release merges · Esc / right-click ends", GREY, 9.5)])
        else:
            nbrs = [e.other_vert(self.src) for e in self.src.link_edges]
            self.dst = self._nearest_vert(context, mx, my, nbrs, 60)
            if self.dst is None:
                f, _e, _l = self.pk.pick(context, mx, my)
                if f is not None:
                    self.dst = self._nearest_vert(context, mx, my, [v for v in f.verts if v is not self.src], 30)
            set_lines(self.obj.matrix_world, [e for e in self.src.link_edges
                                              if self.dst is not None and e.other_vert(self.src) is self.dst],
                      MERGE_COLOR)
            hud(event, [("SLIDE MERGE", WHITE, 12),
                        ("Release to merge" if self.dst is not None else "Drag onto a vertex", GOLD, 11)])
        _redraw(context)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self._update(context, event)
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS' and self.src is not None:
            self.drag = True
            self._update(context, event)
        elif event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and self.drag:
            if self.dst is not None and self.dst is not self.src:
                slide_merge(self.bm, self.src, self.dst)
                bmesh.update_edit_mesh(self.obj.data)
                self.bm = bmesh.from_edit_mesh(self.obj.data)
                self.pk = Picker(self.obj, self.bm)
            self.drag, self.src, self.dst = False, None, None
            self._update(context, event)
        elif event.type in {'ESC', 'RIGHTMOUSE', 'RET'} and event.value == 'PRESS':
            overlay_off()
            _redraw(context)
            return {'FINISHED'}
        elif event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


# =============================================================================
# Smart Slide: hover an edge, drag to make a new parallel loop (Ctrl: just slide it)
# =============================================================================

class MODPRO_OT_smart_slide(bpy.types.Operator):
    """Hover an edge and click: a new loop is offset from it, following the surface, as you drag.
Ctrl+click slides the loop instead. Selected edges are used when you click one of them"""
    bl_idname = "modpro.smart_slide"
    bl_label = "Smart Slide"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'

    def invoke(self, context, event):
        from .edgetools import edge_loop
        self.edge_loop = edge_loop
        self.obj = context.active_object
        self.bm = bmesh.from_edit_mesh(self.obj.data)
        self.pk = Picker(self.obj, self.bm)
        self.sel = [e for e in self.bm.edges if e.select]
        self.loop = []
        overlay_on()
        self._hover(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _hover(self, context, event):
        _f, e, _l = self.pk.pick(context, event.mouse_region_x, event.mouse_region_y)
        if e is None:
            self.loop = []
        elif e in self.sel:
            self.loop = self.sel
        else:
            self.loop = self.edge_loop(e)
        set_lines(self.obj.matrix_world, self.loop, LOOP_COLOR)
        hud(event, [("SMART SLIDE", WHITE, 12), ("Click and drag: new parallel loop", GOLD, 11),
                    ("Ctrl+click: slide the loop · Esc cancel", GREY, 9.5)])
        _redraw(context)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self._hover(context, event)
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS' and self.loop:
            for v in self.bm.verts:
                v.select = False
            for e in self.bm.edges:
                e.select = False
            for f in self.bm.faces:
                f.select = False
            for e in self.loop:
                e.select = True
            self.bm.select_flush_mode()
            bmesh.update_edit_mesh(self.obj.data)
            overlay_off()
            _redraw(context)
            if event.ctrl:
                bpy.ops.transform.edge_slide('INVOKE_DEFAULT')
            else:
                bpy.ops.mesh.offset_edge_loops_slide('INVOKE_DEFAULT')
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            overlay_off()
            _redraw(context)
            return {'CANCELLED'}
        elif event.type in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


# =============================================================================
# Attach: place a part on another part's surface, standing on its normal
# =============================================================================

def place_matrix(obj, hit, normal, angle=0.0, base='BOTTOM'):
    """World matrix that puts obj's base (bottom centre of its local bounds) on hit, local +Z along normal."""
    bb = [Vector(c) for c in obj.bound_box]
    lo = Vector((min(c.x for c in bb), min(c.y for c in bb), min(c.z for c in bb)))
    hi = Vector((max(c.x for c in bb), max(c.y for c in bb), max(c.z for c in bb)))
    pivot = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z if base == 'BOTTOM' else (lo.z + hi.z) / 2))
    rot = Vector((0, 0, 1)).rotation_difference(normal.normalized()).to_matrix().to_4x4()
    sc = Matrix.Diagonal(obj.matrix_world.to_scale().to_4d())
    return Matrix.Translation(hit) @ rot @ Matrix.Rotation(angle, 4, 'Z') @ sc @ Matrix.Translation(-pivot)


def surface_hit(context, origin, direction, skip):
    dg = context.evaluated_depsgraph_get()
    o = origin.copy()
    for _i in range(8):
        ok, loc, nrm, _idx, ob, _m = context.scene.ray_cast(dg, o, direction)
        if not ok:
            return None
        if ob is not None and (ob.original in skip or ob.name in {s.name for s in skip}):
            o = loc + direction * 1e-4
            continue
        return loc, nrm, ob
    return None


class MODPRO_OT_attach(bpy.types.Operator):
    """Place the selected part on another surface: it follows the mouse standing on the surface's normal.
Click places it · wheel turns it (Ctrl: 5° steps) · Shift+click places a copy and keeps going · Esc cancels"""
    bl_idname = "modpro.attach"
    bl_label = "Attach"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and context.mode == 'OBJECT'

    def invoke(self, context, event):
        self.obj = context.active_object
        self.m0 = self.obj.matrix_world.copy()
        self.angle = 0.0
        self.placed = 0
        self.skip = {self.obj} | set(self.obj.children_recursive)
        self.hit_obj = None
        from . import blenddetail as BD
        self.blend = BD.is_blended(self.obj)
        overlay_on()
        self._move(context, event)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _move(self, context, event):
        region, rv3d = context.region, context.region_data
        if region is None or rv3d is None:
            return
        co = (event.mouse_region_x, event.mouse_region_y)
        o = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
        d = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
        hit = surface_hit(context, o, d, self.skip)
        on = hit is not None
        if on:
            loc, nrm, ob = hit
            self.hit_obj = ob.original if ob is not None else None
            self.obj.matrix_world = place_matrix(self.obj, loc, nrm, self.angle)
        hud(event, [("ATTACH", WHITE, 12),
                     (f"on {hit[2].name}" if on else "Move over a surface", GOLD, 11),
                     (f"turn {math.degrees(self.angle):.0f}° · wheel turns · click place · Shift+click copy · Esc cancel",
                      GREY, 9.5),
                     (f"B  blend into the surface: {'ON' if self.blend else 'off'}", GOLD if self.blend else GREY, 9.5)])
        _redraw(context)

    def _settle(self, context):
        """Placed: remember the surface; blend into it (B), or follow it if already blended."""
        from . import blenddetail as BD
        t = self.hit_obj
        if t is None or t.type != 'MESH':
            return
        if self.blend and not BD.is_blended(self.obj):
            BD.setup(context, self.obj, t)
        BD.retarget_after_attach(self.obj, t)

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            self._move(context, event)
        elif event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS':
            step = math.radians(5 if event.ctrl else 15)
            self.angle += step if event.type == 'WHEELUPMOUSE' else -step
            self._move(context, event)
        elif event.type == 'B' and event.value == 'PRESS':
            self.blend = not self.blend
            self._move(context, event)
        elif event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            self._settle(context)
            if event.shift:
                cp = self.obj.copy()
                for c in self.obj.users_collection:
                    c.objects.link(cp)
                cp.matrix_world = self.obj.matrix_world.copy()
                self.placed += 1
                return {'RUNNING_MODAL'}
            overlay_off()
            _redraw(context)
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self.obj.matrix_world = self.m0
            overlay_off()
            _redraw(context)
            return {'FINISHED'} if self.placed else {'CANCELLED'}
        elif event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_resample, MODPRO_OT_quick_loops, MODPRO_OT_slide_merge, MODPRO_OT_smart_slide,
           MODPRO_OT_attach)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
