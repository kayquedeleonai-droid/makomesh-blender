"""Ferramentas de topologia para hard-surface (modo Edit)."""

from math import atan2, cos, sin, pi, radians

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty
from mathutils import Vector

E, U = 'EXEC_DEFAULT', False  # executa sem criar passo de undo (o ajuste ao vivo cuida disso)


# ---------------------------------------------------------------------------
# Selecao -> loops ordenados
# ---------------------------------------------------------------------------

def selection_loops(bm):
    """Lista de (vertices em ordem, fechado?) a partir das arestas selecionadas,
    ou da borda das faces selecionadas."""
    faces = [f for f in bm.faces if f.select]
    if faces:
        fs = set(faces)
        edges = [e for e in bm.edges if sum(1 for f in e.link_faces if f in fs) == 1]
    else:
        edges = [e for e in bm.edges if e.select]
    adj = {}
    for e in edges:
        for v in e.verts:
            adj.setdefault(v, []).append(e)
    seen, loops = set(), []
    for e0 in edges:
        if e0 in seen:
            continue
        comp, stack = set(), [e0]
        while stack:
            e = stack.pop()
            if e in comp:
                continue
            comp.add(e)
            for v in e.verts:
                stack.extend(x for x in adj[v] if x not in comp)
        seen |= comp
        verts = {v for e in comp for v in e.verts}
        deg = {v: sum(1 for e in adj[v] if e in comp) for v in verts}
        if any(d > 2 for d in deg.values()):
            continue  # ramificado: nao e um loop simples
        ends = [v for v, d in deg.items() if d == 1]
        closed = not ends
        start = ends[0] if ends else next(iter(verts))
        order, prev, cur = [start], None, start
        while True:
            nxt = None
            for e in adj[cur]:
                if e in comp:
                    o = e.other_vert(cur)
                    if o is not prev and o not in order:
                        nxt = o
                        break
            if nxt is None:
                break
            order.append(nxt)
            prev, cur = cur, nxt
        loops.append((order, closed))
    return loops


def _newell(pts, c):
    n = Vector()
    for i in range(len(pts)):
        a, b = pts[i] - c, pts[(i + 1) % len(pts)] - c
        n += a.cross(b)
    return n


# ---------------------------------------------------------------------------
# Operacoes de geometria (usadas pelos operadores e pelo ajuste ao vivo)
# ---------------------------------------------------------------------------

def split_edges(edges, cuts):
    """Divide cada aresta em partes iguais so acrescentando vertices (as faces viram n-gons,
    nenhuma face nova e criada)."""
    for e in list(edges):
        start = e.verts[0]
        remaining = e
        for i in range(cuts):
            fac = 1.0 / (cuts + 1 - i)
            ne, nv = bmesh.utils.edge_split(remaining, start, fac)
            nv.select = True
            ne.select = True
            remaining = next(x for x in nv.link_edges if start not in x.verts and x in (remaining, ne))
            start = nv


def _subdivide_loops(bm, cuts):
    edges = []
    for verts, closed in selection_loops(bm):
        if not closed:
            continue
        for i in range(len(verts)):
            e = bm.edges.get((verts[i], verts[(i + 1) % len(verts)]))
            if e:
                edges.append(e)
    split_edges(edges, cuts)


def do_circle(obj, influence=1.0, uniform=True, cuts=0, inscribed=False):
    bm = bmesh.from_edit_mesh(obj.data)
    if cuts > 0:
        _subdivide_loops(bm, cuts)
    done = 0
    for verts, closed in selection_loops(bm):
        if not closed or len(verts) < 3:
            continue
        pts = [v.co.copy() for v in verts]
        c = sum(pts, Vector()) / len(pts)
        n = _newell(pts, c)
        if n.length < 1e-12:
            continue
        n.normalize()
        q = [p - n * (p - c).dot(n) for p in pts]
        dists = [(x - c).length for x in q]
        r = min(dists) if inscribed else sum(dists) / len(dists)
        u = (q[0] - c)
        if u.length < 1e-12:
            continue
        u.normalize()
        w = n.cross(u)
        for i, v in enumerate(verts):
            if uniform:
                a = 2 * pi * i / len(verts)
            else:
                d = q[i] - c
                a = atan2(d.dot(w), d.dot(u))
            target = c + (u * cos(a) + w * sin(a)) * r
            v.co = v.co.lerp(target, influence)
        done += 1
    bmesh.update_edit_mesh(obj.data)
    return done


def do_flatten(obj, influence=1.0):
    bm = bmesh.from_edit_mesh(obj.data)
    verts = [v for v in bm.verts if v.select]
    if len(verts) < 3:
        return 0
    c = sum((v.co for v in verts), Vector()) / len(verts)
    faces = [f for f in bm.faces if f.select]
    n = sum((f.normal * f.calc_area() for f in faces), Vector()) if faces else Vector()
    if n.length < 1e-12:
        import numpy as np
        a = np.array([tuple(v.co - c) for v in verts])
        w, vec = np.linalg.eigh(a.T @ a)
        n = Vector(vec[:, 0])
    n.normalize()
    for v in verts:
        v.co = v.co.lerp(v.co - n * (v.co - c).dot(n), influence)
    bmesh.update_edit_mesh(obj.data)
    return len(verts)


def do_straighten(obj, uniform=True):
    bm = bmesh.from_edit_mesh(obj.data)
    done = 0
    for verts, closed in selection_loops(bm):
        if closed or len(verts) < 3:
            continue
        a, b = verts[0].co.copy(), verts[-1].co.copy()
        ab = b - a
        L2 = ab.length_squared
        if L2 < 1e-12:
            continue
        for i, v in enumerate(verts):
            t = i / (len(verts) - 1) if uniform else max(0.0, min(1.0, (v.co - a).dot(ab) / L2))
            v.co = a + ab * t
        done += 1
    bmesh.update_edit_mesh(obj.data)
    return done


def do_hole(obj, margin, segments, rim, depth):
    """Furo redondo: margem para dentro -> mais vertices -> circulo inscrito -> borda -> afunda.
    A margem garante que o circulo nunca puxa a quina da peca."""
    bm = bmesh.from_edit_mesh(obj.data)
    sel = [f for f in bm.faces if f.select]
    if not sel:
        return False
    bpy.ops.mesh.select_mode(E, U, type='FACE')
    if len(sel) > 1:
        bpy.ops.mesh.dissolve_faces(E, U)
    if margin > 0:
        bpy.ops.mesh.inset(E, U, thickness=margin, depth=0, use_even_offset=True, use_boundary=True)
    bm = bmesh.from_edit_mesh(obj.data)
    faces = [f for f in bm.faces if f.select]
    if len(faces) != 1:
        return False
    f = faces[0]
    n = len(f.verts)
    if n < segments:
        cuts = -(-segments // n) - 1
        split_edges(list(f.edges), cuts)
        bmesh.update_edit_mesh(obj.data)
    do_circle(obj, 1.0, True, 0, inscribed=True)
    if rim > 0:
        bpy.ops.mesh.inset(E, U, thickness=rim, depth=0, use_even_offset=True, use_boundary=True)
    if depth > 0:
        bpy.ops.mesh.extrude_region_shrink_fatten(E, U, TRANSFORM_OT_shrink_fatten={"value": -depth})
    return True


def selection_radius(obj):
    bm = bmesh.from_edit_mesh(obj.data)
    loops = [l for l in selection_loops(bm) if l[1]]
    if not loops:
        return 0.0, 0
    verts = max(loops, key=lambda l: len(l[0]))[0]
    c = sum((v.co for v in verts), Vector()) / len(verts)
    return min((v.co - c).length for v in verts), len(verts)


# ---------------------------------------------------------------------------
# Operadores
# ---------------------------------------------------------------------------

class _EditOp:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'EDIT_MESH'


class MODPRO_OT_circularize(_EditOp, bpy.types.Operator):
    """Turn the selected faces (e.g. 4 or 9 in a square) into a perfect circle with straight wireframe. Twist turns it"""
    bl_idname = "modpro.circularize"
    bl_label = "Circularize"

    twist: FloatProperty(name="Twist", default=0.0, subtype='ANGLE', min=-3.1416, max=3.1416)
    size: FloatProperty(name="Size", default=1.0, min=0.05, max=2.0, subtype='FACTOR')
    ring: BoolProperty(name="Ring Around", default=True,
                       description="Add a ring of quads around the circle (clean topology for subdivision)")
    ring_size: FloatProperty(name="Ring Size", default=0.3, min=0.01, max=0.9, subtype='FACTOR')
    flatten: FloatProperty(name="Flatten", default=1.0, min=0.0, max=1.0, subtype='FACTOR')

    def execute(self, context):
        from . import tweak
        bm = bmesh.from_edit_mesh(context.active_object.data)
        if not any(f.select for f in bm.faces):
            self.report({'WARNING'}, "Select faces (for example 4 or 9 in a square)")
            return {'CANCELLED'}
        st = tweak.start(context, 'CIRCULARIZE', circ_twist=self.twist, circ_size=self.size, circ_ring=self.ring,
                         circ_ring_size=self.ring_size, circ_flatten=self.flatten)
        if st is None:
            self.report({'WARNING'}, "The selection must be one patch of faces with a single border")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_spin(_EditOp, bpy.types.Operator):
    """Spin / Lathe the selected profile (edges, vertices or faces) around an axis. A History step: change angle, steps and axis later"""
    bl_idname = "modpro.spin"
    bl_label = "Spin"

    axis: EnumProperty(name="Axis", default='Z', items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    pivot: EnumProperty(name="Center", default='CURSOR', items=[
        ('CURSOR', "3D Cursor", "The axis goes through the 3D cursor"),
        ('ORIGIN', "Part Origin", "The axis goes through the part's origin")])
    angle: FloatProperty(name="Angle", default=6.283185307, min=-6.283185307, max=6.283185307, subtype='ANGLE')
    steps: IntProperty(name="Steps", default=16, min=1, max=512)

    def execute(self, context):
        from . import tweak
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        if not any(v.select for v in bm.verts):
            self.report({'WARNING'}, "Select a profile (edges or vertices) to spin")
            return {'CANCELLED'}
        center = Vector()
        if self.pivot == 'CURSOR':
            center = obj.matrix_world.inverted() @ context.scene.cursor.location
        st = tweak.start(context, 'SPIN', spin_axis=self.axis, spin_center=center, spin_angle=self.angle,
                         spin_steps=self.steps)
        if st is None:
            self.report({'WARNING'}, "Could not spin this selection")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_circle(_EditOp, bpy.types.Operator):
    """Turn the selected loop (or the border of the selected faces) into a perfect circle"""
    bl_idname = "modpro.circle"
    bl_label = "Circle"

    influence: FloatProperty(name="Influence", default=1.0, min=0.0, max=1.0, subtype='FACTOR')
    uniform: BoolProperty(name="Even Spacing", default=True)
    cuts: IntProperty(name="Extra Divisions", default=0, min=0, max=16,
                      description="Adds vertices to each loop edge for a rounder result")

    def execute(self, context):
        from . import tweak
        bm = bmesh.from_edit_mesh(context.active_object.data)
        if not any(l[1] for l in selection_loops(bm)):
            self.report({'WARNING'}, "Select a closed loop or a group of faces")
            return {'CANCELLED'}
        st = tweak.start(context, 'CIRCLE', influence=self.influence, uniform=self.uniform, circle_cuts=self.cuts)
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_hole(_EditOp, bpy.types.Operator):
    """Round hole in the selected faces: margin, circle, rim and depth (all adjustable)"""
    bl_idname = "modpro.hole"
    bl_label = "Round Hole"

    margin: FloatProperty(name="Margin", default=0.0, min=0.0, subtype='DISTANCE', precision=3,
                          description="Distance from the hole to the face border (0 = automatic)")
    segments: IntProperty(name="Sides", default=24, min=6, max=128)
    rim: FloatProperty(name="Rim", default=0.0, min=0.0, subtype='DISTANCE', precision=3,
                       description="0 = automatic")
    depth: FloatProperty(name="Depth", default=0.0, min=0.0, subtype='DISTANCE', precision=3,
                         description="0 = automatic")

    def execute(self, context):
        from . import tweak
        obj = context.active_object
        bm = bmesh.from_edit_mesh(obj.data)
        if not any(f.select for f in bm.faces):
            self.report({'WARNING'}, "Select the faces for the hole")
            return {'CANCELLED'}
        r, _n = selection_radius(obj)
        r = max(r, 1e-4)
        st = tweak.start(context, 'HOLE', hole_margin=self.margin or r * 0.25, hole_segments=self.segments,
                    hole_thickness=self.rim or r * 0.12, hole_depth=self.depth or r * 0.5)
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_flatten(_EditOp, bpy.types.Operator):
    """Put the selected points on one plane: the plane they lie closest to, or the same X, Y or Z for all
    (no local axis needed). Change it in the balloon"""
    bl_idname = "modpro.flatten"
    bl_label = "Flatten"

    influence: FloatProperty(name="Influence", default=1.0, min=0.0, max=1.0, subtype='FACTOR')
    plane: EnumProperty(name="Plane", default='AUTO', items=[
        ('AUTO', "Auto", "The plane the points lie closest to"), ('NORMAL', "Normal", "Square to the normal"),
        ('X', "X", "Same world X"), ('Y', "Y", "Same world Y"), ('Z', "Z", "Same world Z"),
        ('LX', "Local X", ""), ('LY', "Local Y", ""), ('LZ', "Local Z", ""),
        ('VIEW', "View", "Flat in depth as seen from the view (scale to 0 on the depth axis)")])
    level: EnumProperty(name="Level", default='CENTER', items=[
        ('CENTER', "Mid", ""), ('MIN', "Min", ""), ('MAX', "Max", "")])

    def execute(self, context):
        from . import tweak
        kw = {}
        if self.plane == 'VIEW':
            rv = context.region_data
            if rv is None:                       # run from the panel: use the 3D view under it
                for area in context.window.screen.areas if context.window else []:
                    if area.type == 'VIEW_3D':
                        rv = area.spaces.active.region_3d
                        break
            from mathutils import Vector
            d = (rv.view_rotation @ Vector((0.0, 0.0, 1.0))) if rv is not None else Vector((0.0, 0.0, 1.0))
            n = context.active_object.matrix_world.to_3x3().transposed() @ d     # the view's depth, in the part
            kw["flat_view"] = tuple(n.normalized())
        st = tweak.start(context, 'FLATTEN', influence=self.influence, flat_plane=self.plane, flat_to=self.level,
                         **kw)
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_straighten(_EditOp, bpy.types.Operator):
    """Put the selected edge path on a straight line"""
    bl_idname = "modpro.straighten"
    bl_label = "Straighten"

    uniform: BoolProperty(name="Even Spacing", default=True)

    def execute(self, context):
        from . import tweak
        bm = bmesh.from_edit_mesh(context.active_object.data)
        if not any(not l[1] for l in selection_loops(bm)):
            self.report({'WARNING'}, "Select an open edge path")
            return {'CANCELLED'}
        st = tweak.start(context, 'STRAIGHTEN', uniform=self.uniform)
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_relax(_EditOp, bpy.types.Operator):
    """Relax/smooth the position of the selected vertices"""
    bl_idname = "modpro.relax"
    bl_label = "Relax"

    factor: FloatProperty(name="Strength", default=0.5, min=0.0, max=1.0, subtype='FACTOR')
    repeat: IntProperty(name="Iterations", default=3, min=1, max=50)

    def execute(self, context):
        from . import tweak
        st = tweak.start(context, 'RELAX', relax_factor=self.factor, relax_repeat=self.repeat)
        if st is None:
            self.report({'WARNING'}, "The current selection doesn't work for this action")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_bevel_weight(_EditOp, bpy.types.Operator):
    """Give bevel weight to the selected edges (a 'by weight' bevel rounds only these)"""
    bl_idname = "modpro.bevel_weight"
    bl_label = "Bevel Weight"

    value: FloatProperty(name="Weight", default=1.0, min=0.0, max=1.0, subtype='FACTOR')
    clear: BoolProperty(name="Clear", default=False)

    def execute(self, context):
        from . import history
        obj = context.active_object
        st = history.add_step(context, 'MARK', mark_kind='BEVEL_WEIGHT', mark_clear=self.clear,
                              mark_value=self.value)
        if st is None:
            self.report({'WARNING'}, "Select edges")
            return {'CANCELLED'}
        if not self.clear:
            for m in obj.modifiers:
                if m.type == 'BEVEL':
                    m.limit_method = 'WEIGHT'
        return {'FINISHED'}


class MODPRO_OT_bevel_limit(bpy.types.Operator):
    """Choose where the finish bevel acts"""
    bl_idname = "modpro.bevel_limit"
    bl_label = "Bevel Limit"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Mode", items=[('ANGLE', "By Angle", "Rounds every corner above the angle"),
                              ('WEIGHT', "By Weight", "Only edges marked with bevel weight")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and any(m.type == 'BEVEL' for m in o.modifiers)

    def execute(self, context):
        for m in context.active_object.modifiers:
            if m.type == 'BEVEL':
                m.limit_method = self.mode
        return {'FINISHED'}


classes = (MODPRO_OT_circularize, MODPRO_OT_spin, MODPRO_OT_circle, MODPRO_OT_hole, MODPRO_OT_flatten, MODPRO_OT_straighten, MODPRO_OT_relax,
           MODPRO_OT_bevel_weight, MODPRO_OT_bevel_limit)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)


FIT_NAME = "Mako Fit"


def fit_frame(points, normals=None):
    """Axes that follow a group of points: X along their longest spread, Z across their plane (the way the
    surface faces), Y the third. Returns a 3x3 matrix (columns = axes) or None."""
    import numpy as np
    from mathutils import Matrix, Vector
    if len(points) < 2:
        return None
    c = sum(points, Vector()) / len(points)
    a = np.array([tuple(p - c) for p in points])
    w, vec = np.linalg.eigh(a.T @ a)
    x = Vector(vec[:, 2]).normalized()
    z = Vector(vec[:, 0]).normalized()
    nsum = sum(normals, Vector()) if normals else Vector()
    if len(points) == 2 or w[1] < 0.04 * max(w[2], 1e-12):
        # a row or two points: the plane is the one that holds the row and faces like the surface
        if nsum.length > 1e-9:
            m = nsum - x * nsum.dot(x)
            if m.length > 1e-9:
                z = m.normalized()
    if nsum.length > 1e-9 and z.dot(nsum) < 0:
        z = -z
    y = z.cross(x).normalized()
    x = y.cross(z).normalized()
    return Matrix((x, y, z)).transposed()


class MODPRO_OT_gizmo_fit(bpy.types.Operator):
    """Rebuild a local gizmo from the selected points: its axes follow them (X along the group, Z across
    its plane), the pivot goes to their middle and the Scale tool is picked, so you can scale them to 0 on
    an axis (S, then the axis twice) even when the part has lost its local axis"""
    bl_idname = "modpro.gizmo_fit"
    bl_label = "Fit Gizmo to Selection"
    bl_options = {'REGISTER', 'UNDO'}

    mode: EnumProperty(name="Gizmo", default='FIT', items=[
        ('FIT', "Fit", "Axes from the selected points"), ('NORMAL', "Normal", "Blender's Normal axes"),
        ('LOCAL', "Local", "The part's own axes"), ('GLOBAL', "Global", "The world axes")])

    def execute(self, context):
        import bmesh
        scn = context.scene
        slot = scn.transform_orientation_slots[0]
        if self.mode != 'FIT':
            slot.type = self.mode
            return {'FINISHED'}
        pts, nrm = [], []
        for o in context.objects_in_mode or [context.active_object]:
            if o is None or o.type != 'MESH' or o.mode != 'EDIT':
                continue
            bm = bmesh.from_edit_mesh(o.data)
            mw = o.matrix_world
            n3 = mw.to_3x3().inverted_safe().transposed()
            for v in bm.verts:
                if v.select:
                    pts.append(mw @ v.co)
                    nrm.append((n3 @ v.normal).normalized())
        m = fit_frame(pts, nrm)
        if m is None:
            self.report({'WARNING'}, "Select two or more points")
            return {'CANCELLED'}
        area = context.area if context.area and context.area.type == 'VIEW_3D' else next(
            (a for a in context.window.screen.areas if a.type == 'VIEW_3D'), None)
        region = next((r for r in area.regions if r.type == 'WINDOW'), None) if area else None
        with context.temp_override(area=area, region=region):
            try:
                bpy.ops.transform.create_orientation(name=FIT_NAME, use=True, overwrite=True)
            except RuntimeError:
                pass
            slot = scn.transform_orientation_slots[0]
            if slot.custom_orientation is not None:
                slot.custom_orientation.matrix = m
            scn.tool_settings.transform_pivot_point = 'MEDIAN_POINT'
            try:
                bpy.ops.wm.tool_set_by_id(name="builtin.scale")
            except (RuntimeError, TypeError):
                pass
        self.report({'INFO'}, "Gizmo fitted to the selection · S then X, Y or Z twice scales on its axes")
        return {'FINISHED'}

classes = classes + (MODPRO_OT_gizmo_fit,)
