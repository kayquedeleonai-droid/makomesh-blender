# Mako Mesh — Crease Sets: named groups of creased edges with a live strength slider
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Crease Sets: named groups of creased edges (and vertices) saved inside each part, with a live strength slider.

Vertex creases: in vertex select mode a new set (or Add Selected) takes the selected vertices ('crease_vert', the
corner sharpness subdivision and the USD / Alembic cage export use); in edge / face mode it takes edges, as before.

They never get lost: the edges are tagged on the mesh (an edge attribute that follows edits) and their positions are
also saved on the part, so when the history, a procedural rebuild, applied cuts or Smart Retopo regenerate the mesh,
the edges are found again and the crease comes back."""

import base64
import json
import zlib

import bpy
import bmesh
from bpy.props import BoolProperty, CollectionProperty, FloatProperty, IntProperty, StringProperty
from mathutils import Vector
from mathutils.geometry import intersect_point_line
from mathutils.kdtree import KDTree

SET_ATTR = "modpro_crease_set"
CREASE_ATTR = "crease_edge"
VSET_ATTR = "modpro_crease_vset"     # vertex creases: the same sets, tagged on vertices
VCREASE_ATTR = "crease_vert"
SOFT_ATTR = "mako_crease_soft"       # Softness: the radius each creased edge is rounded to (0 = the crease alone)
NEAR_ATTR = "mako_crease_near"       # points of soft edges: the live rounding copies it to every point it makes
FREE_ATTR = "mako_crease_free"       # edges that are not soft: they round with the subdivision as always
SOFT_MOD = "Crease Softness"
HOLD_MOD = "Crease Hold"
HOLD_GROUP = "Mako Crease Hold"
_busy = False


def has_soft(data):
    """data: a mesh or a bmesh. Some crease has Softness."""
    if isinstance(data, bmesh.types.BMesh):
        lay = data.edges.layers.float.get(SOFT_ATTR)
        return lay is not None and any(e[lay] > 0 for e in data.edges)
    at = data.attributes.get(SOFT_ATTR)
    return at is not None and at.domain == 'EDGE' and any(x.value > 0 for x in at.data)


def hold(bm):
    """Write what the live rounding reads. Call it last: it makes and removes layers."""
    if bm.edges.layers.float.get(SOFT_ATTR) is None:
        return False
    some = has_soft(bm)
    for layers, n in ((bm.verts.layers.float, NEAR_ATTR), (bm.edges.layers.float, FREE_ATTR)):
        lay = layers.get(n)
        if some and lay is None:
            layers.new(n)
        elif not some and lay is not None:
            layers.remove(lay)
    if some:
        soft, free, near = bm.edges.layers.float.get(SOFT_ATTR), bm.edges.layers.float.get(FREE_ATTR), bm.verts.layers.float.get(NEAR_ATTR)
        for v in bm.verts:
            v[near] = 1.0 if any(e[soft] > 0 for e in v.link_edges) else 0.0
        for e in bm.edges:
            e[free] = 0.0 if e[soft] > 0 else 1.0
    return some


def hold_group():
    """After the rounding: crease what it made and the flat faces beside it, so a subdivision on top keeps the radius
    exact and the flat faces flat. Edges and points that are not part of a soft edge are left alone."""
    g = bpy.data.node_groups.get(HOLD_GROUP)
    if g is not None:
        return g
    g = bpy.data.node_groups.new(HOLD_GROUP, 'GeometryNodeTree')
    g.is_modifier = True
    for way in ('INPUT', 'OUTPUT'):
        g.interface.new_socket("Geometry", in_out=way, socket_type='NodeSocketGeometry')
    new, link = g.nodes.new, g.links.new
    first, last = new('NodeGroupInput'), new('NodeGroupOutput')

    def named(n):
        a = new('GeometryNodeInputNamedAttribute')
        a.data_type = 'FLOAT'
        a.inputs["Name"].default_value = n
        return a.outputs[0]

    def compare(a, how, b):
        c = new('FunctionNodeCompare')
        c.operation = how
        link(a, c.inputs[0])
        c.inputs[1].default_value = b
        return c.outputs[0]

    def both(a, how, b):
        m = new('FunctionNodeBooleanMath')
        m.operation = how
        link(a, m.inputs[0])
        link(b, m.inputs[1])
        return m.outputs[0]

    near = named(NEAR_ATTR)
    ends = new('GeometryNodeFieldOnDomain')
    ends.data_type, ends.domain = 'FLOAT', 'EDGE'
    link(near, ends.inputs[0])
    flat = compare(new('GeometryNodeInputMeshEdgeAngle').outputs["Unsigned Angle"], 'LESS_THAN', 0.002)
    edges = both(compare(ends.outputs[0], 'GREATER_THAN', 0.999), 'AND', both(compare(named(FREE_ATTR), 'LESS_THAN', 0.5), 'OR', flat))
    geo = first.outputs[0]
    for name, domain, pick in ((CREASE_ATTR, 'EDGE', edges), (VCREASE_ATTR, 'POINT', compare(near, 'GREATER_THAN', 0.999))):
        st = new('GeometryNodeStoreNamedAttribute')
        st.data_type, st.domain = 'FLOAT', domain
        st.inputs["Name"].default_value = name
        link(pick, st.inputs["Selection"])
        next(x for x in st.inputs if x.name == "Value" and x.enabled).default_value = 1.0
        link(geo, st.inputs["Geometry"])
        geo = st.outputs[0]
    link(geo, last.inputs[0])
    for k, n in enumerate(g.nodes):
        n.location = (k * 190, -(k % 3) * 170)
    return g


def spent(obj):
    """The live rounding was applied: its edges are real now and must not be rounded a second time."""
    for st in obj.modpro_creases.sets:
        st["soft"] = 0.0
    at = obj.data.attributes.get(SOFT_ATTR)
    if at is not None:
        obj.data.attributes.remove(at)


def refresh_soft(obj, some=None):
    """Keep the live rounding of a part in step with its Softness: made when needed, gone when not."""
    if obj is None or obj.type != 'MESH':
        return
    m, h = obj.modifiers.get(SOFT_MOD), obj.modifiers.get(HOLD_MOD)
    if some is None:
        some = has_soft(bmesh.from_edit_mesh(obj.data) if obj.mode == 'EDIT' else obj.data)
    if not some:
        if m is not None:
            obj.modifiers.remove(m)
        if h is not None and (obj.mode == 'EDIT' or obj.data.attributes.get(NEAR_ATTR) is None):
            obj.modifiers.remove(h)               # with the points still there, the rounding was applied: keep holding it
        return
    from . import stepkinds
    if m is None or m.type != 'BEVEL':
        m = stepkinds._bevel_mod(obj, SOFT_MOD)
        for k, v in (("limit_method", 'WEIGHT'), ("edge_weight", SOFT_ATTR), ("offset_type", 'OFFSET'),
                     ("width", 1.0),               # the radius is on each edge
                     ("use_clamp_overlap", True), ("segments", 8), ("profile", 0.5), ("harden_normals", True)):
            setattr(m, k, v)
    if h is None or h.type != 'NODES':
        h = obj.modifiers.new(HOLD_MOD, 'NODES')
        h.node_group = hold_group()
        names = [x.name for x in obj.modifiers]
        obj.modifiers.move(names.index(HOLD_MOD), names.index(SOFT_MOD) + 1)


def _pack(obj):
    return base64.b64encode(zlib.compress(json.dumps(obj).encode())).decode()


def _unpack(s):
    if not s:
        return None
    try:
        return json.loads(zlib.decompress(base64.b64decode(s)).decode())
    except (ValueError, zlib.error):
        return None


def _upd(self, context):
    o = self.id_data
    if isinstance(o, bpy.types.Object):
        reapply(o)


class ModProCreaseSet(bpy.types.PropertyGroup):
    uid: IntProperty(default=0)
    strength: FloatProperty(name="Crease", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=_upd,
                            description="How sharp these edges stay when the part is subdivided")
    soft: FloatProperty(name="Softness", default=0.0, min=0.0, soft_max=1.0, subtype='DISTANCE', precision=4, update=_upd,
                        description="Round the held edges to this radius, live. 0 = as hard as the crease")
    enabled: BoolProperty(name="On", default=True, update=_upd)
    data: StringProperty(default="")      # saved edge positions (local), the backup


class ModProCreases(bpy.types.PropertyGroup):
    sets: CollectionProperty(type=ModProCreaseSet)
    active: IntProperty(default=0)


# ---------------------------------------------------------------------------
# bmesh helpers
# ---------------------------------------------------------------------------

def _layers(bm, create=True):
    lay = bm.edges.layers.int.get(SET_ATTR)
    if lay is None and create:
        lay = bm.edges.layers.int.new(SET_ATTR)
    cl = bm.edges.layers.float.get(CREASE_ATTR)
    if cl is None and create:
        cl = bm.edges.layers.float.new(CREASE_ATTR)
    return lay, cl


def _vlayers(bm, create=True):
    lay = bm.verts.layers.int.get(VSET_ATTR)
    if lay is None and create:
        lay = bm.verts.layers.int.new(VSET_ATTR)
    cl = bm.verts.layers.float.get(VCREASE_ATTR)
    if cl is None and create:
        cl = bm.verts.layers.float.new(VCREASE_ATTR)
    return lay, cl


def _has_verts(data):
    d = _unpack(data)
    return bool(d and d.get("vpt"))


def _bounds(bm):
    if not bm.verts:
        return Vector(), Vector((1, 1, 1))
    lo = Vector((min(v.co.x for v in bm.verts), min(v.co.y for v in bm.verts), min(v.co.z for v in bm.verts)))
    hi = Vector((max(v.co.x for v in bm.verts), max(v.co.y for v in bm.verts), max(v.co.z for v in bm.verts)))
    return lo, hi - lo


def capture(bm, edges, verts=()):
    lo, size = _bounds(bm)
    d = {"lo": list(lo), "size": list(size), "seg": [list(e.verts[0].co) + list(e.verts[1].co) for e in edges]}
    if verts:
        d["vpt"] = [list(v.co) for v in verts]
    return _pack(d)


def match_verts(bm, data, transform=None):
    """Vertices of bm on the saved vertex-crease points (exact place first, then relative to the part's size)."""
    d = _unpack(data)
    if not d or not d.get("vpt") or not bm.verts:
        return []
    pts = [Vector(p) for p in d["vpt"]]
    if transform is not None:
        pts = [transform @ p for p in pts]
    kd = KDTree(len(bm.verts))
    for i, v in enumerate(bm.verts):
        kd.insert(v.co, i)
    kd.balance()
    bm.verts.ensure_lookup_table()
    _lo, size = _bounds(bm)
    tol = (max(size) or 1.0) * 1e-3

    def find(points):
        out = []
        for p in points:
            _co, i, dist = kd.find(p)
            if i is None or dist > tol:
                return None
            out.append(bm.verts[i])
        return out
    found = find(pts)
    if found is None and transform is None:
        lo0, size0 = Vector(d["lo"]), Vector(d["size"])
        lo1, size1 = _bounds(bm)
        found = find([Vector(tuple(lo1[i] + (p[i] - lo0[i]) / size0[i] * size1[i] if size0[i] > 1e-9 else lo1[i]
                                   for i in range(3))) for p in pts])
    return found or []


def match(bm, data, transform=None):
    """Edges of bm that lie on the saved crease segments (exact place first, then relative to the part's size)."""
    d = _unpack(data)
    if not d or not d.get("seg"):
        return []
    segs = [(Vector(s[:3]), Vector(s[3:])) for s in d["seg"]]
    if transform is not None:
        segs = [(transform @ a, transform @ b) for a, b in segs]
    found = _match_segments(bm, segs)
    if found:
        return found
    # the part changed size (procedural values, Set Real Size...): map the old box onto the new one
    lo0, size0 = Vector(d["lo"]), Vector(d["size"])
    lo1, size1 = _bounds(bm)

    def remap(p):
        return Vector(tuple(lo1[i] + (p[i] - lo0[i]) / size0[i] * size1[i] if size0[i] > 1e-9 else lo1[i]
                            for i in range(3)))
    if transform is None:
        return _match_segments(bm, [(remap(a), remap(b)) for a, b in segs])
    return []


def _match_segments(bm, segs):
    if not segs or not bm.edges:
        return []
    _lo, size = _bounds(bm)
    big = max(size) or 1.0
    tol = big * 1e-3
    step = big / 200.0
    samples = []
    for i, (a, b) in enumerate(segs):
        n = max(1, int((b - a).length / step))
        for k in range(n + 1):
            samples.append((a.lerp(b, k / n), i))
    kd = KDTree(len(samples))
    for j, (p, _i) in enumerate(samples):
        kd.insert(p, j)
    kd.balance()
    radius = max(step * 0.75, tol * 2)

    def on_line(p, d):
        """p lies on some saved segment parallel to d."""
        for _co, j, _dd in kd.find_range(p, radius):
            s0, s1 = segs[samples[j][1]]
            sd = s1 - s0
            if sd.length < 1e-12 or abs(d.dot(sd.normalized())) < 0.995:
                continue
            q, t = intersect_point_line(p, s0, s1)
            if -1e-3 <= t <= 1 + 1e-3 and (p - q).length <= tol:
                return True
        return False

    out = []
    for e in bm.edges:
        a, b = e.verts[0].co, e.verts[1].co
        ln = (b - a).length
        if ln < 1e-12:
            continue
        d = (b - a) / ln
        # both ends and a few points between must sit on saved, parallel segments
        # (an edge may span several saved pieces, e.g. after a segment count change)
        n = max(2, int(ln / step))
        if all(on_line(a.lerp(b, k / n), d) for k in range(n + 1)):
            out.append(e)
    return out


def reapply_bm(obj, bm, refresh=True):
    """Find each set's edges and write the crease values. Returns {uid: edge count}."""
    cs = obj.modpro_creases
    if not len(cs.sets):
        return {}
    use_v = bm.verts.layers.int.get(VSET_ATTR) is not None or any(_has_verts(st.data) for st in cs.sets)
    vlay = vcl = None
    if use_v:
        vlay, vcl = _vlayers(bm)       # before the edge layers' element lookups (a new layer invalidates them)
    had_soft = bm.edges.layers.float.get(SOFT_ATTR) is not None
    if not had_soft and any(st.soft > 0 for st in cs.sets):
        bm.edges.layers.float.new(SOFT_ATTR)
        had_soft = True
    lay, cl = _layers(bm)
    sl = bm.edges.layers.float.get(SOFT_ATTR) if had_soft else None
    counts = {}
    for st in cs.sets:
        bit = 1 << st.uid
        tagged = {e for e in bm.edges if e[lay] & bit}
        # union with the saved positions: a mesh that comes back with only part of the tags never loses the rest
        found = set(match(bm, st.data)) if st.data else set()
        owned = list(tagged | found)
        for e in found - tagged:
            e[lay] |= bit
        vowned = []
        if use_v:
            vtagged = {v for v in bm.verts if v[vlay] & bit}
            vfound = set(match_verts(bm, st.data)) if st.data else set()
            vowned = list(vtagged | vfound)
            for v in vfound - vtagged:
                v[vlay] |= bit
        if (owned or vowned) and refresh:
            st["data"] = capture(bm, owned, vowned)      # follow the part as it changes (no update callback)
        counts[st.uid] = len(owned) + len(vowned)
    strength = {st.uid: (st.strength if st.enabled else 0.0) for st in cs.sets}
    soft = {st.uid: (st.soft if st.enabled else 0.0) for st in cs.sets}
    for e in bm.edges:
        bits = e[lay]
        if bits:
            e[cl] = max((v for uid, v in strength.items() if bits & (1 << uid)), default=0.0)
            if sl is not None:
                e[sl] = max((v for uid, v in soft.items() if bits & (1 << uid)), default=0.0)
    if use_v:
        for v in bm.verts:
            bits = v[vlay]
            if bits:
                v[vcl] = max((x for uid, x in strength.items() if bits & (1 << uid)), default=0.0)
    return counts


def _with_bm(obj, fn):
    if obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(obj.data)
        r = fn(bm)
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        return r
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    r = fn(bm)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return r


def reapply(obj):
    global _busy
    if _busy or obj is None or obj.type != 'MESH' or not len(obj.modpro_creases.sets):
        return {}
    _busy = True
    try:
        def run(bm):
            r = reapply_bm(obj, bm)
            hold(bm)
            return r
        r = _with_bm(obj, run)
        refresh_soft(obj)
        return r
    finally:
        _busy = False


def transfer(src, dst, matrix=None):
    """Copy the crease sets from src to dst and find their edges on dst's mesh (Smart Retopo, duplicates)."""
    dcs = dst.modpro_creases
    dcs.sets.clear()
    for st in src.modpro_creases.sets:
        n = dcs.sets.add()
        n.name = st.name
        n["uid"] = st.uid
        n["strength"] = st.strength
        n["soft"] = st.soft
        n["enabled"] = st.enabled
        n["data"] = st.data
    if not len(dcs.sets):
        return {}

    def run(bm):
        use_v = any(_has_verts(st.data) for st in dcs.sets)
        if use_v:
            vlay, _vcl = _vlayers(bm)
        lay, _cl = _layers(bm)
        for e in bm.edges:
            e[lay] = 0
        if use_v:
            for v in bm.verts:
                v[vlay] = 0
        for st in dcs.sets:
            for e in match(bm, st.data, matrix):
                e[lay] |= 1 << st.uid
            if use_v:
                for v in match_verts(bm, st.data, matrix):
                    v[vlay] |= 1 << st.uid
        r = reapply_bm(dst, bm)
        hold(bm)
        return r
    r = _with_bm(dst, run)
    refresh_soft(dst)
    return r


def _new_uid(cs):
    used = {s.uid for s in cs.sets}
    for i in range(31):
        if i not in used:
            return i
    return None


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

def _elements(context, mode):
    """(edges?, vertices?) for a crease action: Auto follows the mesh select mode (vertex mode = vertex creases)."""
    if mode == 'EDGES':
        return True, False
    if mode == 'VERTS':
        return False, True
    if mode == 'BOTH':
        return True, True
    sm = tuple(context.tool_settings.mesh_select_mode)
    return (False, True) if (sm[0] and not sm[1] and not sm[2]) else (True, False)


def _edit_obj(context):
    o = context.active_object
    return o if o is not None and o.type == 'MESH' else None


class MODPRO_OT_crease_set_new(bpy.types.Operator):
    """New crease set from the selected edges (or from every hard edge of the part)"""
    bl_idname = "modpro.crease_set_new"
    bl_label = "New Crease Set"
    bl_options = {'REGISTER', 'UNDO'}

    source: bpy.props.EnumProperty(name="Source", items=[('SELECTED', "Selected Edges", ""), ('HARD', "Hard Edges", "")])
    angle: FloatProperty(name="Angle", default=0.5236, min=0.0175, max=3.1416, subtype='ANGLE')
    strength: FloatProperty(name="Crease", default=1.0, min=0.0, max=1.0, subtype='FACTOR')
    elements: bpy.props.EnumProperty(name="Elements", default='AUTO', items=[
        ('AUTO', "Auto", "Vertex select mode: vertex creases; edge or face mode: edge creases"),
        ('EDGES', "Edges", "Crease the selected edges"),
        ('VERTS', "Vertices", "Crease the selected vertices (corner points stay sharp when subdivided)"),
        ('BOTH', "Both", "Crease the selected edges and vertices")])

    @classmethod
    def description(cls, context, props):
        if props.source == 'HARD':
            return "New crease set with every hard edge of the part (sharper than the angle)"
        return "New crease set with the selected edges (Edit Mode)"

    @classmethod
    def poll(cls, context):
        return _edit_obj(context) is not None

    def execute(self, context):
        o = _edit_obj(context)
        cs = o.modpro_creases
        uid = _new_uid(cs)
        if uid is None:
            self.report({'WARNING'}, "A part can have up to 31 crease sets")
            return {'CANCELLED'}
        if self.source == 'SELECTED' and o.mode != 'EDIT':
            self.report({'WARNING'}, "Enter Edit Mode and select edges")
            return {'CANCELLED'}

        want_e, want_v = _elements(context, self.elements) if self.source == 'SELECTED' else (True, False)

        def run(bm):
            if want_v:
                vlay, _vcl = _vlayers(bm)
            lay, _cl = _layers(bm)          # create the layers first: it invalidates element references
            verts = []
            if self.source == 'SELECTED':
                edges = [e for e in bm.edges if e.select] if want_e else []
                verts = [v for v in bm.verts if v.select] if want_v else []
            else:
                edges = [e for e in bm.edges if e.is_manifold and e.calc_face_angle(0.0) > self.angle]
            if not edges and not verts:
                return None
            for e in edges:
                e[lay] |= 1 << uid
            for v in verts:
                v[vlay] |= 1 << uid
            return capture(bm, edges, verts)
        data = _with_bm(o, run)
        if data is None:
            self.report({'WARNING'}, "No edges: select edges first" if self.source == 'SELECTED' else "No hard edges")
            return {'CANCELLED'}
        st = cs.sets.add()
        st.name = f"Crease {len(cs.sets)}" if self.source == 'SELECTED' else "Hard Edges"
        st["uid"] = uid
        st["data"] = data
        st["strength"] = self.strength
        cs.active = len(cs.sets) - 1
        reapply(o)
        return {'FINISHED'}


class MODPRO_OT_crease_set_edit(bpy.types.Operator):
    """Crease set actions"""
    bl_idname = "modpro.crease_set_edit"
    bl_label = "Crease Set"
    bl_options = {'REGISTER', 'UNDO'}

    action: bpy.props.EnumProperty(name="Action", items=[
        ('ADD', "Add Selected", "Add the selected edges to this set"),
        ('REMOVE', "Remove Selected", "Take the selected edges out of this set"),
        ('SELECT', "Select", "Select the edges of this set"),
        ('DELETE', "Delete Set", "Delete the set (its edges lose this crease)"),
        ('REFIND', "Find Again", "Look for the edges again by their saved position")])

    @classmethod
    def description(cls, context, props):
        return {'ADD': "Add the selected edges to this set", 'REMOVE': "Take the selected edges out of this set",
                'SELECT': "Select the edges of this set (Edit Mode)",
                'DELETE': "Delete the set: its edges lose this crease",
                'REFIND': "Look for the set's edges again by their saved position"}[props.action]

    @classmethod
    def poll(cls, context):
        o = _edit_obj(context)
        return o is not None and len(o.modpro_creases.sets) > 0

    def execute(self, context):
        o = _edit_obj(context)
        cs = o.modpro_creases
        cs.active = min(max(cs.active, 0), len(cs.sets) - 1)
        st = cs.sets[cs.active]
        bit = 1 << st.uid
        if self.action in {'ADD', 'REMOVE', 'SELECT'} and o.mode != 'EDIT':
            bpy.ops.object.mode_set(mode='EDIT')

        want_e, want_v = _elements(context, 'AUTO')
        has_v = _has_verts(st.data) or want_v and self.action == 'ADD'

        def run(bm):
            use_v = has_v or bm.verts.layers.int.get(VSET_ATTR) is not None
            if use_v:
                vlay, vcl = _vlayers(bm)
            lay, cl = _layers(bm)
            sl = bm.edges.layers.float.get(SOFT_ATTR)
            if use_v:
                for v in bm.verts:
                    if self.action == 'ADD' and want_v and v.select:
                        v[vlay] |= bit
                    elif self.action == 'REMOVE' and want_v and v.select and v[vlay] & bit:
                        v[vlay] &= ~bit
                        if not v[vlay]:
                            v[vcl] = 0.0
                    elif self.action == 'DELETE' and v[vlay] & bit:
                        v[vlay] &= ~bit
                        if not v[vlay]:
                            v[vcl] = 0.0
                    elif self.action == 'REFIND':
                        v[vlay] &= ~bit
                if self.action == 'REFIND':
                    for v in match_verts(bm, st.data):
                        v[vlay] |= bit
            if self.action == 'ADD' and want_e:
                for e in bm.edges:
                    if e.select:
                        e[lay] |= bit
            elif self.action == 'REMOVE' and want_e:
                for e in bm.edges:
                    if e.select and e[lay] & bit:
                        e[lay] &= ~bit
                        if not e[lay]:
                            e[cl] = 0.0
                            if sl is not None:
                                e[sl] = 0.0
            elif self.action == 'SELECT':
                for e in bm.edges:
                    e.select = bool(e[lay] & bit)
                if use_v:
                    for v in bm.verts:
                        if v[vlay] & bit:
                            v.select = True
                bm.select_flush_mode()
            elif self.action == 'DELETE':
                for e in bm.edges:
                    if e[lay] & bit:
                        e[lay] &= ~bit
                        if not e[lay]:
                            e[cl] = 0.0
                            if sl is not None:
                                e[sl] = 0.0
            if self.action in {'ADD', 'REMOVE'}:
                st["data"] = capture(bm, [e for e in bm.edges if e[lay] & bit],    # your choice becomes the backup
                                     [v for v in bm.verts if v[vlay] & bit] if use_v else ())
            if self.action == 'REFIND':
                for e in bm.edges:
                    e[lay] &= ~bit
                for e in match(bm, st.data):
                    e[lay] |= bit
            return True
        _with_bm(o, run)
        if self.action == 'DELETE':
            cs.sets.remove(cs.active)
            cs.active = max(0, cs.active - 1)
        reapply(o)
        if not len(cs.sets):                     # the last set is gone: so is its rounding
            _with_bm(o, hold)
            refresh_soft(o)
        return {'FINISHED'}


class MODPRO_UL_crease_sets(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="", icon='CHECKBOX_HLT' if item.enabled else 'CHECKBOX_DEHLT', emboss=False)
        row.prop(item, "name", text="", emboss=False)
        row.prop(item, "strength", text="", slider=True)
        row.prop(item, "soft", text="")


classes = (ModProCreaseSet, ModProCreases, MODPRO_OT_crease_set_new, MODPRO_OT_crease_set_edit, MODPRO_UL_crease_sets)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_creases = bpy.props.PointerProperty(type=ModProCreases)


def unregister():
    del bpy.types.Object.modpro_creases
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
