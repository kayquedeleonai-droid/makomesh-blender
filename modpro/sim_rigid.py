# Mako Mesh — Rigid body tools: fill a container, fracture, chains and cables
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Rigid body tools for hard-surface: fill a container, fracture/blast, chains and cables."""

import random
from math import ceil, cos, pi, sin, sqrt

import bpy
import bmesh
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Matrix, Quaternion, Vector
from mathutils.bvhtree import BVHTree

from . import sim
from .sim import _bounds, _meshes, _select_only, _with, mark_made, settle, tracked


# ---------------------------------------------------------------------------
# Fill container
# ---------------------------------------------------------------------------

def _radius(o):
    d = o.dimensions
    return max(d.x, d.y, d.z) * 0.5 or 0.1


def fill_container(context, items, container, count=30, frames=160, seed=1):
    rnd = random.Random(seed)
    lo, hi = _bounds([container])
    r = max(_radius(o) for o in items)
    pitch = r * 2.15
    x0, x1 = lo.x + r * 1.1, hi.x - r * 1.1
    y0, y1 = lo.y + r * 1.1, hi.y - r * 1.1
    if x1 < x0:
        x0 = x1 = (lo.x + hi.x) / 2
    if y1 < y0:
        y0 = y1 = (lo.y + hi.y) / 2
    nx = max(1, int((x1 - x0) / pitch) + 1)
    ny = max(1, int((y1 - y0) / pitch) + 1)
    coll = container.users_collection[0] if container.users_collection else context.collection
    copies = []
    for i in range(count):
        layer, k = divmod(i, nx * ny)
        ix, iy = divmod(k, ny)
        px = x0 + (ix + 0.5) * (x1 - x0) / nx if nx > 1 else x0
        py = y0 + (iy + 0.5) * (y1 - y0) / ny if ny > 1 else y0
        px += rnd.uniform(-0.15, 0.15) * r
        py += rnd.uniform(-0.15, 0.15) * r
        pz = hi.z + r * 1.3 + layer * pitch
        src = items[i % len(items)]
        c = src.copy()
        coll.objects.link(c)
        q = Quaternion((rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1), rnd.uniform(-1, 1))).normalized()
        c.matrix_world = Matrix.Translation((px, py, pz)) @ q.to_matrix().to_4x4() @ \
            Matrix.Diagonal(src.matrix_world.to_scale()).to_4x4()
        c.name = f"{src.name} Fill"
        mark_made(c, container.name)
        copies.append(c)
    context.view_layer.update()
    # parts poured into a container shouldn't bounce out
    sim.add_rigid(context, copies, 'HEAVY')
    for c in copies:
        rb = c.rigid_body
        rb.mass = 1.0
        rb.restitution = 0.0
        rb.friction = 0.8
        rb.linear_damping = 0.35
        rb.angular_damping = 0.5
    settle(context, copies, frames, floor=True, others=[container], precise=True)
    return copies


class MODPRO_OT_sim_fill(bpy.types.Operator):
    """Fill the active part (a box, bin, bowl…) with copies of the other selected parts, dropped and settled"""
    bl_idname = "modpro.sim_fill"
    bl_label = "Fill Container"
    bl_options = {'REGISTER', 'UNDO'}

    count: IntProperty(name="Count", default=30, min=1, max=500)
    frames: IntProperty(name="Frames", default=160, min=20, max=1000)
    seed: IntProperty(name="Seed", default=1)

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return context.mode == 'OBJECT' and a is not None and a.type == 'MESH' and len(_meshes(context)) >= 2

    def invoke(self, context, event):
        self.count = context.window_manager.modpro_ui.sim_count
        return self.execute(context)

    def execute(self, context):
        container = context.active_object
        items = [o for o in _meshes(context) if o != container]
        copies = fill_container(context, items, container, self.count, self.frames, self.seed)
        _select_only(context, copies, None)
        context.view_layer.objects.active = container
        self.report({'INFO'}, f"{len(copies)} part(s) dropped into {container.name}")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Fracture
# ---------------------------------------------------------------------------

def _inner_material():
    m = bpy.data.materials.get("Mako Inner")
    if m is None:
        m = bpy.data.materials.new("Mako Inner")
        m.diffuse_color = (0.12, 0.12, 0.13, 1)
        m.use_nodes = True
        b = m.node_tree.nodes.get("Principled BSDF")
        if b:
            b.inputs["Base Color"].default_value = (0.12, 0.12, 0.13, 1)
            b.inputs["Roughness"].default_value = 0.85
    return m


def _world_bm(context, o):
    dg = context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    me = ev.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(me)
    ev.to_mesh_clear()
    bm.transform(o.matrix_world)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 4])
    return bm


def fracture_points(bm, n, seed=1, focus=None, focus_share=0.6):
    rnd = random.Random(seed)
    bvh = BVHTree.FromBMesh(bm)
    lo = Vector((min(v.co.x for v in bm.verts), min(v.co.y for v in bm.verts), min(v.co.z for v in bm.verts)))
    hi = Vector((max(v.co.x for v in bm.verts), max(v.co.y for v in bm.verts), max(v.co.z for v in bm.verts)))
    size = (hi - lo).length
    pts, tries = [], 0
    while len(pts) < n and tries < n * 400:
        tries += 1
        if focus is not None and rnd.random() < focus_share:
            p = focus + Vector((rnd.gauss(0, 1), rnd.gauss(0, 1), rnd.gauss(0, 1))) * size * 0.18
        else:
            p = Vector((rnd.uniform(lo.x, hi.x), rnd.uniform(lo.y, hi.y), rnd.uniform(lo.z, hi.z)))
        hit = bvh.find_nearest(p)
        if hit[0] is None or (p - hit[0]).dot(hit[1]) >= 0:
            continue
        if any((p - q).length < size * 0.02 for q in pts):
            continue
        pts.append(p)
    return pts


def _cell(bm_src, pts, i, inner_index):
    bm = bm_src.copy()
    pi_ = pts[i]
    order = sorted((j for j in range(len(pts)) if j != i), key=lambda j: (pts[j] - pi_).length)
    for j in order:
        if not bm.verts:
            break
        co = (pi_ + pts[j]) / 2
        no = (pts[j] - pi_).normalized()
        d = [(v.co - co).dot(no) for v in bm.verts]
        if max(d) <= 1e-6:
            continue
        if min(d) >= -1e-6:
            bm.clear()
            break
        res = bmesh.ops.bisect_plane(bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
                                     plane_co=co, plane_no=no, clear_outer=True, dist=1e-6)
        cut = [e for e in res["geom_cut"] if isinstance(e, bmesh.types.BMEdge)]
        if not bm.verts:
            break
        if cut:
            new = bmesh.ops.holes_fill(bm, edges=cut, sides=0)["faces"]
            for f in new:
                f.material_index = inner_index
                f.smooth = False
    if bm.verts:
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def fracture(context, o, pieces=12, seed=1, focus=None, gap=0.0):
    bm = _world_bm(context, o)
    src_mats = [s.material for s in o.material_slots]
    inner = _inner_material()
    inner_index = len(src_mats)
    for f in bm.faces:
        f.material_index = min(f.material_index, max(inner_index - 1, 0))
    pts = fracture_points(bm, pieces, seed, focus)
    coll = o.users_collection[0] if o.users_collection else context.collection
    made = []
    for i in range(len(pts)):
        cell = _cell(bm, pts, i, inner_index)
        if len(cell.faces) < 4:
            cell.free()
            continue
        c = sum((v.co for v in cell.verts), Vector()) / len(cell.verts)
        k = 1.0 - gap
        for v in cell.verts:
            v.co = (v.co - c) * k
        me = bpy.data.meshes.new(f"{o.name} Piece")
        cell.to_mesh(me)
        cell.free()
        for m in src_mats:
            me.materials.append(m)
        me.materials.append(inner)
        ob = bpy.data.objects.new(f"{o.name} Piece", me)
        coll.objects.link(ob)
        ob.matrix_world = Matrix.Translation(c)
        mark_made(ob, o.name)
        made.append(ob)
    bm.free()
    o.hide_set(True)
    o.hide_render = True
    return made


class MODPRO_OT_sim_fracture(bpy.types.Operator):
    """Break the selected part into pieces (inner faces get a dark material). Blast pushes them apart and lets them land"""
    bl_idname = "modpro.sim_fracture"
    bl_label = "Fracture"
    bl_options = {'REGISTER', 'UNDO'}

    pieces: IntProperty(name="Pieces", default=12, min=2, max=200)
    seed: IntProperty(name="Seed", default=1)
    from_cursor: BoolProperty(name="Smaller Near Cursor", default=False,
                              description="Put more, smaller pieces around the 3D cursor (the impact point)")
    gap: FloatProperty(name="Gap", default=0.0, min=0.0, max=0.3, subtype='FACTOR',
                       description="Shrink each piece a little so the cracks show")
    action: EnumProperty(name="Then", default='SPLIT', items=[
        ('SPLIT', "Just Split", "Only cut the pieces, they stay in place"),
        ('CRUMBLE', "Crumble", "The pieces fall and pile up"),
        ('BLAST', "Blast", "The pieces get blown out from the impact point and land")])
    power: FloatProperty(name="Blast Power", default=1.0, min=0.1, max=10.0)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and len(_meshes(context)) >= 1

    def invoke(self, context, event):
        ui = context.window_manager.modpro_ui
        self.pieces = ui.sim_pieces
        self.from_cursor = ui.sim_from_cursor
        return self.execute(context)

    def execute(self, context):
        all_pieces = []
        cursor = context.scene.cursor.location.copy()
        for o in _meshes(context):
            lo, hi = _bounds([o])
            near = all(lo[i] - 0.5 <= cursor[i] <= hi[i] + 0.5 for i in range(3))
            focus = cursor if (self.from_cursor and near) else None
            pieces = fracture(context, o, self.pieces, self.seed, focus, self.gap * 0.2)
            if not pieces:
                self.report({'WARNING'}, f"{o.name}: could not fracture (is it a closed mesh?)")
                continue
            context.view_layer.update()
            if self.action != 'SPLIT':
                center = focus if focus is not None else (lo + hi) / 2
                size = (hi - lo).length
                blast = (center, 420.0 * self.power * size) if self.action == 'BLAST' else None
                if self.action == 'CRUMBLE':
                    for p in pieces:
                        p.location += (p.location - center).normalized() * size * 0.01
                    context.view_layer.update()
                settle(context, pieces, 150, floor=True, others=[], blast=blast, precise=True)
            all_pieces += pieces
        if all_pieces:
            _select_only(context, all_pieces)
            self.report({'INFO'}, f"{len(all_pieces)} piece(s)")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# Chain & cable
# ---------------------------------------------------------------------------

def _sag_path(a, b, length, n):
    """n points spaced evenly along a parabola-like sag from a to b with the given arc length."""
    span = b - a
    def curve(h, t):
        return a + span * t - Vector((0, 0, 4 * h * t * (1 - t)))
    def arc(h, steps=200):
        tot, prev = 0.0, curve(h, 0)
        for k in range(1, steps + 1):
            p = curve(h, k / steps)
            tot += (p - prev).length
            prev = p
        return tot
    lo_h, hi_h = 0.0, max(length, 1e-3)
    if length > span.length:
        for _ in range(40):
            mid = (lo_h + hi_h) / 2
            if arc(mid) < length:
                lo_h = mid
            else:
                hi_h = mid
    h = lo_h
    dense = [curve(h, k / 400) for k in range(401)]
    acc = [0.0]
    for k in range(1, len(dense)):
        acc.append(acc[-1] + (dense[k] - dense[k - 1]).length)
    total = acc[-1]
    out = []
    for i in range(n):
        s = (i + 0.5) / n * total
        k = next(k for k in range(1, len(acc)) if acc[k] >= s)
        f = (s - acc[k - 1]) / max(acc[k] - acc[k - 1], 1e-9)
        p = dense[k - 1].lerp(dense[k], f)
        t = (dense[k] - dense[k - 1]).normalized()
        out.append((p, t))
    return out


def _link_mesh(thickness):
    """One oval chain link along local X."""
    me = bpy.data.meshes.get(f"Mako Chain Link {thickness:.4f}")
    if me is not None:
        return me
    bm = bmesh.new()
    wire = thickness / 2
    rx, ry = thickness * 2.0, thickness * 1.25
    seg, ring = 24, 8
    rows = []
    for i in range(seg):
        a = 2 * pi * i / seg
        # stadium centre line
        cx, cy = cos(a) * rx, sin(a) * ry
        tx, ty = -sin(a) * rx, cos(a) * ry
        tl = sqrt(tx * tx + ty * ty)
        nx, ny = ty / tl, -tx / tl
        row = []
        for j in range(ring):
            b = 2 * pi * j / ring
            row.append(bm.verts.new((cx + nx * cos(b) * wire, cy + ny * cos(b) * wire, sin(b) * wire)))
        rows.append(row)
    for i in range(seg):
        for j in range(ring):
            bm.faces.new((rows[i][j], rows[(i + 1) % seg][j], rows[(i + 1) % seg][(j + 1) % ring], rows[i][(j + 1) % ring]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    me = bpy.data.meshes.new(f"Mako Chain Link {thickness:.4f}")
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    return me


def _seg_mesh(thickness, length):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=thickness / 2, radius2=thickness / 2, depth=length,
                          matrix=Matrix.Rotation(pi / 2, 4, 'Y'))
    me = bpy.data.meshes.new("Mako Cable Segment")
    bm.to_mesh(me)
    bm.free()
    return me


def _constraint(context, coll, a, b, pivot):
    e = bpy.data.objects.new("Mako Temp Joint", None)
    coll.objects.link(e)
    e.location = pivot
    with context.temp_override(object=e, active_object=e, selected_objects=[e], selected_editable_objects=[e]):
        bpy.ops.rigidbody.constraint_add(type='POINT')
    if e.rigid_body_constraint is None and bpy.app.version >= (4, 3, 0):   # 4.3-5.1 read the active object
        vl = context.view_layer
        prev = vl.objects.active
        vl.objects.active = e
        try:
            bpy.ops.rigidbody.constraint_add(type='POINT')
        finally:
            vl.objects.active = prev
    c = e.rigid_body_constraint
    c.object1, c.object2 = a, b
    c.disable_collisions = True
    return e


MAX_LINKS = 80           # links/segments simulated (the cost grows ~n²: 80 stays within a few seconds)


def _pitch(kind, thickness):
    return thickness * 2.0 * 2 - thickness * 1.0 if kind == 'CHAIN' else thickness * 3.0


def chain_count(a, b, kind, slack, thickness):
    dist = (b - a).length
    length = max(dist * slack, dist * 1.001)
    return max(3, int(ceil(length / _pitch(kind, thickness))))


def fit_thickness(a, b, kind, slack, thickness, max_links=MAX_LINKS):
    """The thickness to use so the chain has at most max_links links (thicker links on very long chains)."""
    n = chain_count(a, b, kind, slack, thickness)
    if n <= max_links:
        return thickness
    dist = (b - a).length
    length = max(dist * slack, dist * 1.001)
    t = length / (max_links * _pitch(kind, 1.0)) * 1.0001
    while chain_count(a, b, kind, slack, t) > max_links:
        t *= 1.01
    return t


def make_chain(context, a, b, kind='CHAIN', slack=1.25, thickness=0.04, frames=150, collide=False, owner=""):
    scene = context.scene
    frame0 = scene.frame_current
    rbw = sim._ensure_world(scene)
    old_q = (rbw.substeps_per_frame, rbw.solver_iterations)
    rbw.substeps_per_frame = max(rbw.substeps_per_frame, 30)
    rbw.solver_iterations = max(rbw.solver_iterations, 40)
    coll = context.collection
    dist = (b - a).length
    length = max(dist * slack, dist * 1.001)
    if kind == 'CHAIN':
        pitch = thickness * 2.0 * 2 - thickness * 1.0   # inner length of a link
        me = _link_mesh(thickness)
    else:
        pitch = thickness * 3.0
        me = _seg_mesh(thickness, pitch * 0.98)
    n = max(3, int(ceil(length / pitch)))
    path = _sag_path(a, b, n * pitch, n)
    temp, links = [], []
    for i, (p, t) in enumerate(path):
        ob = bpy.data.objects.new("Chain Link" if kind == 'CHAIN' else "Cable Segment", me)
        coll.objects.link(ob)
        rot = Vector((1, 0, 0)).rotation_difference(t)
        if kind == 'CHAIN' and i % 2:
            rot = rot @ Quaternion((1, 0, 0), pi / 2)
        ob.matrix_world = Matrix.Translation(p) @ rot.to_matrix().to_4x4()
        links.append(ob)
    context.view_layer.update()
    sim.add_rigid(context, links, 'ACTIVE', shape='CONVEX_HULL' if kind == 'CHAIN' else 'CAPSULE')
    for ob in links:
        ob.rigid_body.mass = 0.2
        ob.rigid_body.linear_damping = 0.3
        ob.rigid_body.angular_damping = 0.3
        ob.rigid_body.collision_margin = 0.0005
    anchors = []
    for pos in (a, b):
        an = sim._ico("Mako Temp Anchor", thickness * 0.3)
        an.hide_set(False)
        sim.mark_made(an, owner)
        an.location = pos
        for c_ in list(an.users_collection):
            c_.objects.unlink(an)
        coll.objects.link(an)
        anchors.append(an)
    context.view_layer.update()
    sim.add_rigid(context, anchors, 'PASSIVE', shape='SPHERE')
    for an in anchors:
        an.rigid_body.collision_collections[0] = False
        an.rigid_body.collision_collections[19] = True
    temp += anchors
    joints = [_constraint(context, coll, anchors[0], links[0], a)]
    for i in range(n - 1):
        joints.append(_constraint(context, coll, links[i], links[i + 1], (path[i][0] + path[i + 1][0]) / 2))
    joints.append(_constraint(context, coll, links[-1], anchors[1], b))
    temp += joints
    obstacles = []
    if collide:
        obstacles = [o for o in scene.objects if o.type == 'MESH' and o.visible_get() and o.rigid_body is None
                     and o not in links and o not in anchors and o.get("modpro_cutter") is None
                     and min((o.matrix_world.translation - a).length, (o.matrix_world.translation - b).length) > thickness * 4]
        sim.add_rigid(context, obstacles, 'PASSIVE')
    start = scene.frame_start
    rbw.point_cache.frame_start = start
    rbw.point_cache.frame_end = max(rbw.point_cache.frame_end, start + frames)
    for f in range(start, start + frames + 1):
        scene.frame_set(f)
    finals = [ob.matrix_world.copy() for ob in links]
    for ob in joints:
        bpy.data.objects.remove(ob)
    for ob in links + anchors + obstacles:
        if ob.rigid_body is not None:
            _with(ob, lambda: bpy.ops.rigidbody.object_remove())
    scene.frame_set(start)
    for ob, mw in zip(links, finals):
        ob.matrix_world = mw
    for an in anchors:
        bpy.data.objects.remove(an)
    rbw.substeps_per_frame, rbw.solver_iterations = old_q
    if kind == 'CHAIN':
        bm = bmesh.new()
        for ob in links:
            tmp = ob.data.copy()
            tmp.transform(ob.matrix_world)
            bm.from_mesh(tmp)
            bpy.data.meshes.remove(tmp)
        out_me = bpy.data.meshes.new("Chain")
        bm.to_mesh(out_me)
        bm.free()
        for p in out_me.polygons:
            p.use_smooth = True
        out = bpy.data.objects.new("Chain", out_me)
    else:
        pts = [a] + [ob.matrix_world.translation.copy() for ob in links] + [b]
        cu = bpy.data.curves.new("Cable", 'CURVE')
        cu.dimensions = '3D'
        cu.bevel_depth = thickness / 2
        cu.bevel_resolution = 3
        cu.use_fill_caps = True
        sp = cu.splines.new('BEZIER')
        sp.bezier_points.add(len(pts) - 1)
        for bp, p in zip(sp.bezier_points, pts):
            bp.co = p
            bp.handle_left_type = bp.handle_right_type = 'AUTO'
        out = bpy.data.objects.new("Cable", cu)
    coll.objects.link(out)
    for ob in links:
        bpy.data.objects.remove(ob)
    if kind == 'CHAIN' and me.users == 0:
        bpy.data.meshes.remove(me)
    if kind != 'CHAIN' and me.users == 0:
        bpy.data.meshes.remove(me)
    mark_made(out, owner)
    if scene.frame_current != frame0:
        scene.frame_set(frame0)               # back on the frame the user was on
    return out


def _endpoints(context):
    """Two selected vertices (Edit Mode), two selected parts, or one part and the 3D cursor."""
    if context.mode == 'EDIT_MESH':
        pts = []
        for o in context.objects_in_mode:
            bm = bmesh.from_edit_mesh(o.data)
            pts += [o.matrix_world @ v.co for v in bm.verts if v.select]
        bpy.ops.object.mode_set(mode='OBJECT')
        if len(pts) == 2:
            return pts[0], pts[1], context.active_object
        return None
    sel = [o for o in context.selected_objects]
    act = context.active_object
    if len(sel) == 2:
        other = sel[0] if sel[1] == act else sel[1]
        first = act if act in sel else sel[0]
        return first.matrix_world.translation.copy(), other.matrix_world.translation.copy(), first
    if len(sel) == 1:
        return sel[0].matrix_world.translation.copy(), context.scene.cursor.location.copy(), sel[0]
    return None


class MODPRO_OT_sim_chain(bpy.types.Operator):
    """Hang a chain or a cable between two selected vertices, two selected parts, or a part and the 3D cursor"""
    bl_idname = "modpro.sim_chain"
    bl_label = "Chain / Cable"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Kind", items=[('CHAIN', "Chain", "Real interlocked links"),
                              ('ROPE', "Cable", "A smooth hanging cable/hose (curve you can still edit)")])
    slack: FloatProperty(name="Slack", default=1.25, min=1.0, max=3.0,
                         description="How much longer than the straight distance (more = hangs lower)")
    thickness: FloatProperty(name="Thickness", default=0.04, min=0.002, max=1.0, subtype='DISTANCE')
    collide: BoolProperty(name="Collide With Parts", default=False,
                          description="The chain/cable rests on the parts in the way (slower)")

    @classmethod
    def description(cls, context, props):
        if props.kind == 'CHAIN':
            return "Hang a chain of real links between two selected vertices, two parts, or a part and the 3D cursor"
        return "Hang a cable/hose between two selected vertices, two parts, or a part and the 3D cursor"

    @classmethod
    def poll(cls, context):
        return context.mode in {'OBJECT', 'EDIT_MESH'} and bool(context.selected_objects)

    def invoke(self, context, event):
        ui = context.window_manager.modpro_ui
        self.slack = ui.sim_slack
        self.thickness = ui.sim_thickness
        return self.execute(context)

    def execute(self, context):
        ends = _endpoints(context)
        if ends is None:
            self.report({'WARNING'}, "Select 2 vertices, 2 parts, or 1 part (+ 3D cursor)")
            return {'CANCELLED'}
        a, b, owner = ends
        if (a - b).length < self.thickness * 3:
            self.report({'WARNING'}, "The two ends are too close")
            return {'CANCELLED'}
        th = fit_thickness(a, b, self.kind, self.slack, self.thickness)
        out = make_chain(context, a, b, self.kind, self.slack, th, collide=self.collide,
                         owner=owner.name if owner else "")
        _select_only(context, [out])
        if th > self.thickness * 1.0001:
            from .measure import fmt
            self.report({'WARNING'}, f"Long {('chain' if self.kind == 'CHAIN' else 'cable')}: thickness raised to "
                                     f"{fmt(context.scene, th)} to stay within {MAX_LINKS} links")
        return {'FINISHED'}


classes = (MODPRO_OT_sim_fill, MODPRO_OT_sim_fracture, MODPRO_OT_sim_chain)
for _c in classes:
    if not getattr(_c.execute, "_modpro_tracked", False):
        _c.execute = tracked(_c.execute)
        _c.execute._modpro_tracked = True


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
