"""Crease Sets: named groups of creased edges saved inside each part, with a live strength slider.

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
_busy = False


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


def _bounds(bm):
    if not bm.verts:
        return Vector(), Vector((1, 1, 1))
    lo = Vector((min(v.co.x for v in bm.verts), min(v.co.y for v in bm.verts), min(v.co.z for v in bm.verts)))
    hi = Vector((max(v.co.x for v in bm.verts), max(v.co.y for v in bm.verts), max(v.co.z for v in bm.verts)))
    return lo, hi - lo


def capture(bm, edges):
    lo, size = _bounds(bm)
    return _pack({"lo": list(lo), "size": list(size),
                  "seg": [list(e.verts[0].co) + list(e.verts[1].co) for e in edges]})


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
    lay, cl = _layers(bm)
    counts = {}
    for st in cs.sets:
        bit = 1 << st.uid
        tagged = {e for e in bm.edges if e[lay] & bit}
        # union with the saved positions: a mesh that comes back with only part of the tags never loses the rest
        found = set(match(bm, st.data)) if st.data else set()
        owned = list(tagged | found)
        for e in found - tagged:
            e[lay] |= bit
        if owned and refresh:
            st["data"] = capture(bm, owned)      # follow the part as it changes (no update callback)
        counts[st.uid] = len(owned)
    strength = {st.uid: (st.strength if st.enabled else 0.0) for st in cs.sets}
    for e in bm.edges:
        bits = e[lay]
        if bits:
            e[cl] = max((v for uid, v in strength.items() if bits & (1 << uid)), default=0.0)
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
        return _with_bm(obj, lambda bm: reapply_bm(obj, bm))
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
        n["enabled"] = st.enabled
        n["data"] = st.data
    if not len(dcs.sets):
        return {}

    def run(bm):
        lay, _cl = _layers(bm)
        for e in bm.edges:
            e[lay] = 0
        for st in dcs.sets:
            for e in match(bm, st.data, matrix):
                e[lay] |= 1 << st.uid
        return reapply_bm(dst, bm)
    return _with_bm(dst, run)


def _new_uid(cs):
    used = {s.uid for s in cs.sets}
    for i in range(31):
        if i not in used:
            return i
    return None


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

def _edit_obj(context):
    o = context.active_object
    return o if o is not None and o.type == 'MESH' else None


class MODPRO_OT_crease_set_new(bpy.types.Operator):
    """New crease set from the selected edges (or from every hard edge of the part)"""
    bl_idname = "modpro.crease_set_new"
    bl_label = "New Crease Set"
    bl_options = {'REGISTER', 'UNDO'}

    source: bpy.props.EnumProperty(items=[('SELECTED', "Selected Edges", ""), ('HARD', "Hard Edges", "")])
    angle: FloatProperty(name="Angle", default=0.5236, min=0.0175, max=3.1416, subtype='ANGLE')
    strength: FloatProperty(name="Crease", default=1.0, min=0.0, max=1.0, subtype='FACTOR')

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

        def run(bm):
            lay, _cl = _layers(bm)          # create the layers first: it invalidates element references
            if self.source == 'SELECTED':
                edges = [e for e in bm.edges if e.select]
            else:
                edges = [e for e in bm.edges if e.is_manifold and e.calc_face_angle(0.0) > self.angle]
            if not edges:
                return None
            for e in edges:
                e[lay] |= 1 << uid
            return capture(bm, edges)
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

    action: bpy.props.EnumProperty(items=[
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

        def run(bm):
            lay, cl = _layers(bm)
            if self.action == 'ADD':
                for e in bm.edges:
                    if e.select:
                        e[lay] |= bit
            elif self.action == 'REMOVE':
                for e in bm.edges:
                    if e.select and e[lay] & bit:
                        e[lay] &= ~bit
                        if not e[lay]:
                            e[cl] = 0.0
            elif self.action == 'SELECT':
                for e in bm.edges:
                    e.select = bool(e[lay] & bit)
                bm.select_flush_mode()
            elif self.action == 'DELETE':
                for e in bm.edges:
                    if e[lay] & bit:
                        e[lay] &= ~bit
                        if not e[lay]:
                            e[cl] = 0.0
            if self.action in {'ADD', 'REMOVE'}:
                st["data"] = capture(bm, [e for e in bm.edges if e[lay] & bit])   # your choice becomes the backup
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
        return {'FINISHED'}


class MODPRO_UL_crease_sets(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="", icon='CHECKBOX_HLT' if item.enabled else 'CHECKBOX_DEHLT', emboss=False)
        row.prop(item, "name", text="", emboss=False)
        row.prop(item, "strength", text="", slider=True)


classes = (ModProCreaseSet, ModProCreases, MODPRO_OT_crease_set_new, MODPRO_OT_crease_set_edit, MODPRO_UL_crease_sets)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_creases = bpy.props.PointerProperty(type=ModProCreases)


def unregister():
    del bpy.types.Object.modpro_creases
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
