# Mako Mesh — Pattern Fill: fill a selected face region with a repeated pattern of holes/recesses/relief,
# as a live boolean cutter (so it stays editable, works with Apply Cuts, Toggle Cutters and Seam Bevel).
#
# Design-first detailing: the pattern adds geometry only in the region (a boolean), it does not run loops
# across the model. Patterns: DOT, HEX, SQUARE, SLOT, HONEYCOMB. Modes: THROUGH, RECESS, RELIEF.
# Projection on a curved region: PLANAR (straight cut) or CONFORM (follow the surface).
import math
import bmesh
import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty, BoolProperty
from mathutils import Vector

from . import hs_tools as HS

PATTERNS = [
    ('DOT', "Dots", "Round holes"),
    ('HEX', "Hex", "Hexagonal holes"),
    ('SQUARE', "Square", "Square holes"),
    ('SLOT', "Slots", "Rounded slots"),
    ('HONEYCOMB', "Honeycomb", "Tight staggered hexagons"),
]
MODES = [
    ('THROUGH', "Through", "Cut all the way through"),
    ('RECESS', "Recess", "A shallow recess / marking (not a hole)"),
    ('RELIEF', "Relief", "Raised relief (added, not cut)"),
]


# ---------------------------------------------------------------- cell shapes (2D rings in the face plane)
def _ngon(n, r, rot=0.0):
    return [(math.cos(rot + 2 * math.pi * k / n) * r, math.sin(rot + 2 * math.pi * k / n) * r) for k in range(n)]


def _slot(length, width, seg=6):
    r = width / 2.0
    half = max(length / 2.0 - r, 1e-4)
    pts = []
    for k in range(seg + 1):
        a = -math.pi / 2 + math.pi * k / seg
        pts.append((half + math.cos(a) * r, math.sin(a) * r))
    for k in range(seg + 1):
        a = math.pi / 2 + math.pi * k / seg
        pts.append((-half + math.cos(a) * r, math.sin(a) * r))
    return pts


def _cell_ring(pattern, cell, slot_len):
    if pattern == 'DOT':
        return _ngon(20, cell / 2.0)
    if pattern in ('HEX', 'HONEYCOMB'):
        return _ngon(6, cell / 2.0, rot=math.pi / 6)
    if pattern == 'SQUARE':
        return _ngon(4, cell / 2.0 * math.sqrt(2), rot=math.pi / 4)
    if pattern == 'SLOT':
        return _slot(slot_len, cell)
    return _ngon(28, cell / 2.0)


def _grid(u_size, v_size, cell, gap, pattern, margin, rotation, slot_len):
    pitch_u = (slot_len if pattern == 'SLOT' else cell) + gap
    pitch_v = cell + gap
    stagger = pattern in ('HEX', 'HONEYCOMB')
    row_pitch = pitch_v * 0.866 if pattern == 'HONEYCOMB' else pitch_v
    umax = u_size / 2 - margin
    vmax = v_size / 2 - margin
    pts = []
    j = 0
    v = -vmax
    while v <= vmax + 1e-6:
        off = pitch_u / 2 if (stagger and j % 2) else 0.0
        u = -umax + off
        while u <= umax + 1e-6:
            pts.append((u, v))
            u += pitch_u
        v += row_pitch
        j += 1
    if abs(rotation) > 1e-6:
        c, s = math.cos(rotation), math.sin(rotation)
        pts = [(a * c - b * s, a * s + b * c) for (a, b) in pts
               if abs(a * c - b * s) <= umax + 1e-6 and abs(a * s + b * c) <= vmax + 1e-6]
    return pts


def _prism(bm, ring, uax, vax, center, up, top, bottom):
    loop_t, loop_b = [], []
    for (a, b) in ring:
        p = center + uax * a + vax * b
        loop_t.append(bm.verts.new(p + up * top))
        loop_b.append(bm.verts.new(p + up * bottom))
    n = len(ring)
    for k in range(n):
        k2 = (k + 1) % n
        bm.faces.new((loop_b[k], loop_b[k2], loop_t[k2], loop_t[k]))
    bm.faces.new(loop_t[::-1])
    bm.faces.new(loop_b)


# ---------------------------------------------------------------- region of the target
def _region(obj):
    """(faces, center, normal, u, v, u_size, v_size, thickness) in local space, from the selected faces
    (Edit Mode) or the top-facing faces (Object Mode)."""
    me = obj.data
    if obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(me)
        faces = [f for f in bm.faces if f.select]
    else:
        bm = bmesh.new()
        bm.from_mesh(me)
        if not bm.faces:
            bm.free()
            return None
        nz = max(f.normal.z for f in bm.faces)
        faces = [f for f in bm.faces if f.normal.z > nz - 1e-3]
    if not faces:
        if obj.mode != 'EDIT':
            bm.free()
        return None
    nrm = Vector((0, 0, 0))
    for f in faces:
        nrm += f.normal * f.calc_area()
    nrm = nrm.normalized() if nrm.length > 1e-9 else Vector((0, 0, 1))
    vs = {v for f in faces for v in f.verts}
    ctr = sum((v.co for v in vs), Vector()) / len(vs)
    ref = Vector((1, 0, 0)) if abs(nrm.x) < 0.9 else Vector((0, 1, 0))
    uax = (ref - nrm * ref.dot(nrm)).normalized()
    vax = nrm.cross(uax).normalized()
    us = [(v.co - ctr).dot(uax) for v in vs]
    vsax = [(v.co - ctr).dot(vax) for v in vs]
    u_size = max(us) - min(us)
    v_size = max(vsax) - min(vsax)
    ctr = ctr + uax * ((max(us) + min(us)) / 2) + vax * ((max(vsax) + min(vsax)) / 2)
    allco = [v.co for v in bm.verts]
    thick = max((c - ctr).dot(nrm) for c in allco) - min((c - ctr).dot(nrm) for c in allco)
    out = (faces, ctr, nrm, uax, vax, u_size, v_size, max(thick, 1e-3))
    if obj.mode != 'EDIT':
        bm.free()
    return out


def build(obj, pattern='DOT', cell=0.14, gap=0.06, depth=0.08, mode='THROUGH',
          margin=0.12, rotation=0.0, slot_len=0.34, conform=False):
    reg = _region(obj)
    if reg is None:
        return None
    _faces, ctr, nrm, uax, vax, u_size, v_size, thick = reg
    pts = _grid(u_size, v_size, cell, gap, pattern, margin, rotation, slot_len)
    if not pts:
        return None
    if mode == 'THROUGH':
        t_top, t_bot = 0.05 * thick + 0.02, -(thick + 0.05 * thick + 0.02)
    elif mode == 'RECESS':
        t_top, t_bot = 0.02, -depth
    else:  # RELIEF
        t_top, t_bot = depth, -0.02
    ring = _cell_ring(pattern, cell, slot_len)
    bm = bmesh.new()
    # for CONFORM, press each cell onto the real surface
    surf = None
    if conform:
        try:
            from .panellines import Surface
            surf = Surface(bpy.context, obj)
        except Exception:
            surf = None
    for (cu, cv) in pts:
        c = ctr + uax * cu + vax * cv
        up = nrm
        if surf is not None:
            loc, n = surf.nearest(c)
            c = loc + n * 1e-4
            up = n
            # local in-plane axes around this normal
            r2 = Vector((1, 0, 0)) if abs(up.x) < 0.9 else Vector((0, 1, 0))
            lu = (r2 - up * r2.dot(up)).normalized()
            lv = up.cross(lu).normalized()
            _prism(bm, ring, lu, lv, c, up, t_top, t_bot)
        else:
            _prism(bm, ring, uax, vax, c, up, t_top, t_bot)
    cm = bpy.data.meshes.new(f"PatternFill {pattern}")
    bm.to_mesh(cm)
    bm.free()
    cutter = bpy.data.objects.new(f"PatternFill {pattern}", cm)
    obj.users_collection[0].objects.link(cutter) if obj.users_collection else bpy.context.scene.collection.objects.link(cutter)
    cutter.matrix_world = obj.matrix_world.copy()
    HS._style_cutter(cutter, obj)
    op = 'UNION' if mode == 'RELIEF' else 'DIFFERENCE'
    HS._add_boolean(obj, cutter, op)
    return cutter


class MODPRO_OT_pattern_fill(bpy.types.Operator):
    """Fill the selected face(s) with a pattern of holes, recesses or relief — a live cut, editable like any Mako cut"""
    bl_idname = "modpro.pattern_fill"
    bl_label = "Pattern Fill"
    bl_options = {'REGISTER', 'UNDO'}

    pattern: EnumProperty(name="Pattern", items=PATTERNS, default='DOT')
    mode: EnumProperty(name="Mode", items=MODES, default='THROUGH')
    cell: FloatProperty(name="Cell Size", default=0.12, min=1e-4, subtype='DISTANCE', precision=4)
    gap: FloatProperty(name="Gap", default=0.07, min=0.0, subtype='DISTANCE', precision=4)
    depth: FloatProperty(name="Depth", default=0.06, min=1e-4, subtype='DISTANCE', precision=4,
                         description="Recess / relief depth (ignored for Through)")
    margin: FloatProperty(name="Margin", default=0.1, min=0.0, subtype='DISTANCE', precision=4,
                          description="Keep this clear of the region's border")
    rotation: FloatProperty(name="Rotation", default=0.0, subtype='ANGLE')
    slot_len: FloatProperty(name="Slot Length", default=0.3, min=1e-3, subtype='DISTANCE', precision=4)
    conform: BoolProperty(name="Conform to surface", default=False,
                          description="On a curved region, press the pattern onto the surface instead of a flat cut")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def execute(self, context):
        obj = context.active_object
        in_edit = obj.mode == 'EDIT'
        try:
            cutter = build(obj, pattern=self.pattern, cell=self.cell, gap=self.gap, depth=self.depth,
                           mode=self.mode, margin=self.margin, rotation=self.rotation,
                           slot_len=self.slot_len, conform=self.conform)
        except Exception as e:
            self.report({'WARNING'}, f"Pattern Fill failed: {repr(e)[:80]}")
            return {'CANCELLED'}
        if cutter is None:
            self.report({'WARNING'}, "Select a face (or faces) to pattern first")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Pattern Fill: {self.pattern.title()} ({self.mode.title()})")
        return {'FINISHED'}


_classes = (MODPRO_OT_pattern_fill,)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        try:
            bpy.utils.unregister_class(c)
        except Exception:
            pass
