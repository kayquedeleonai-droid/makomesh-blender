# Mako Mesh — Tones, Edge Kit and Auto Panels
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Hard S helpers around the stencils.

- Tone: three neutral paints (light, mid, dark) that separate the plates of a part; on the selected faces, the whole
  part, or the inside of the picked stencils.
- Edge Kit (test): a row of any stencil along the selected edges, evenly spaced, on the face next to them.
- Auto Panels (test): the selected faces divided into panels with fine joints, screws and a few sunken plates.
Rows and panels are ordinary live stencils: one cut, one History step."""
import math
import random

import bmesh
import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty
from mathutils import Vector

from . import detailshapes as DS
from . import hs_tools as HS
from . import patternfill as PF

TONES = {'LIGHT': ("Mako Light", 0.46, 0.42), 'MID': ("Mako Mid", 0.17, 0.46), 'DARK': ("Mako Dark", 0.035, 0.5)}


def tone_material(kind):
    name, v, rough = TONES[kind]
    m = bpy.data.materials.get(name)
    if m is not None:
        return m
    m = bpy.data.materials.new(name)
    if not m.node_tree:
        m.use_nodes = True
    b = next((n for n in m.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    col = (v, v * 1.005, v * 1.02, 1.0)
    if b is not None:
        b.inputs["Base Color"].default_value = col
        b.inputs["Roughness"].default_value = rough
        b.inputs["Metallic"].default_value = 0.35
    m.diffuse_color = col
    m.roughness = rough
    return m


def paint_cutter(target, cutter, kind):
    """The inside of a cut in a tone ('PART': the part's own material)."""
    mats = target.data.materials
    me = cutter.data
    me.materials.clear()
    if kind != 'PART':
        if not len(mats):                     # an empty first slot keeps the part itself unpainted
            mats.append(None)
        me.materials.append(tone_material(kind))
    elif len(mats) and mats[0] is not None:
        me.materials.append(mats[0])
    cutter["modpro_tone"] = kind


class MODPRO_OT_tone(bpy.types.Operator):
    """Three neutral paints that tell the plates of a part apart: on the selected faces (Edit Mode), the picked stencil of
    the History or the selected cutters, else the whole part"""
    bl_idname = "modpro.tone"
    bl_label = "Tone"
    bl_options = {'REGISTER', 'UNDO'}

    kind: EnumProperty(name="Tone", items=[('LIGHT', "Light", "Light grey paint"), ('MID', "Mid", "Mid grey paint"),
                                           ('DARK', "Dark", "Near-black paint")], default='MID')

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        o = context.active_object
        if context.mode == 'OBJECT':
            sel = [c for c in context.selected_objects if c.get(HS.CUTTER_TAG) is not None and c.parent is not None]
            if sel:
                for c in sel:
                    paint_cutter(c.parent, c, self.kind)
                return {'FINISHED'}
            for p in [p for p in context.selected_objects if p.type == 'MESH'] or [o]:
                mats = p.data.materials
                if len(mats):
                    mats[0] = tone_material(self.kind)
                else:
                    mats.append(tone_material(self.kind))
                p.data.update()
            return {'FINISHED'}
        bm = bmesh.from_edit_mesh(o.data)
        faces = [f for f in bm.faces if f.select]
        if not faces:
            self.report({'WARNING'}, "Select the faces to paint")
            return {'CANCELLED'}
        mats = o.data.materials
        if not len(mats):
            mats.append(None)
        mat = tone_material(self.kind)
        i = next((k for k, m in enumerate(mats) if m == mat), None)
        if i is None:
            mats.append(mat)
            i = len(mats) - 1
        for f in faces:
            f.material_index = i
        bmesh.update_edit_mesh(o.data, loop_triangles=False, destructive=False)
        return {'FINISHED'}


# ---------------------------------------------------------------- edge kit
def edge_rows(bm, edges, count, inset, size, side, turn, spread):
    """One region per face plane: {"c", "n", "u", "spots", "cell", ...} with the places of the details on it."""
    groups = {}
    for e in edges:
        if not e.link_faces:
            continue
        fs = sorted(e.link_faces, key=lambda f: (-f.calc_area(), f.index))
        f = fs[side % len(fs)]
        a, b = (lp.vert.co for lp in next((lp, lp.link_loop_next) for lp in f.loops if lp.edge == e))
        n, d = f.normal.copy(), (b - a)
        ln = d.length
        if ln < 1e-9 or n.length < 0.5:
            continue
        d.normalize()
        k = max(1, count if count else round(ln / (size * 2.2 * spread)))
        end = min(inset, ln * 0.3) if k > 1 else ln / 2
        inward = n.cross(d)
        pts = [a + d * (end + (ln - 2 * end) * (i / (k - 1) if k > 1 else 0.0)) + inward * inset for i in range(k)]
        key = (tuple(round(x, 3) for x in n), round(a.dot(n), 4))
        row = groups.setdefault(key, (n, d, []))[2]
        for p in pts:                                     # two edges that meet share the detail in their corner
            if all((p - q).length > size * 1.05 for q, _d in row):
                row.append((p, d))
    out = []
    for n, d, pts in groups.values():
        c = sum((p for p, _d in pts), Vector()) / len(pts)
        u, v = d, n.cross(d)
        low = min((w.co - c).dot(n) for w in bm.verts)
        spots = [[(p - c).dot(u), (p - c).dot(v), math.atan2(q.dot(v), q.dot(u)) + turn] for p, q in pts]
        h = size / 2
        sq = [c + u * x * h + v * y * h for x, y in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        out.append({"c": list(c), "n": list(n), "u": list(u), "hi": 0.0, "lo": 0.0, "low": low, "spots": spots, "cell": size,
                    "tris": [[list(sq[0]), list(sq[1]), list(sq[2])], [list(sq[0]), list(sq[2]), list(sq[3])]]})
    return out


def _leave_edit(o):
    if o.mode == 'EDIT':
        bpy.ops.object.mode_set(mode='OBJECT')


class MODPRO_OT_edge_kit(bpy.types.Operator):
    """A row of details along the selected edges, evenly spaced on the face next to them: screws, pins, slots, or any
    stencil. One live cut for each face"""
    bl_idname = "modpro.edge_kit"
    bl_label = "Edge Kit"
    bl_options = {'REGISTER', 'UNDO'}

    kit: EnumProperty(name="Detail", default='SCREWS', items=[
        ('SCREWS', "Screws", "Hex socket screws"), ('PINS', "Pins", "Small round holes"),
        ('SLOTS', "Slots", "Short slots that run along the edge"), ('DASHES', "Dashes", "Short slots that point at the edge"),
        ('ANY', "Any Stencil", "The shape picked below")])
    pattern: EnumProperty(name="Shape", items=PF.pattern_items)
    size: FloatProperty(name="Size", default=0.0, min=0.0, subtype='DISTANCE', precision=4, description="0: from the part")
    inset: FloatProperty(name="From Edge", default=0.0, min=0.0, subtype='DISTANCE', precision=4, description="0: from the size")
    count: IntProperty(name="Per Edge", default=0, min=0, max=200, description="0: as many as the spacing gives")
    spacing: FloatProperty(name="Spacing", default=6.0, min=0.5, max=20.0)
    side: EnumProperty(name="Face", items=[('0', "Larger", "On the larger of the two faces"), ('1', "Smaller", "On the other one")])
    turn: FloatProperty(name="Turn", default=0.0, subtype='ANGLE')

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and context.mode == 'EDIT_MESH'

    def execute(self, context):
        o = context.active_object
        bm = bmesh.from_edit_mesh(o.data)
        bm.normal_update()
        edges = [e for e in bm.edges if e.select]
        if not edges:
            self.report({'WARNING'}, "Select the edges the details run along")
            return {'CANCELLED'}
        pat, turn, big = {'SCREWS': ('SOCKET', 0.0, 1.0), 'PINS': ('DOT', 0.0, 0.4), 'SLOTS': ('SLOT', 0.0, 1.0),
                          'DASHES': ('SLOT', math.pi / 2, 0.7), 'ANY': (self.pattern, 0.0, 1.6)}[self.kit]
        size = self.size or max(max(o.dimensions), 1e-4) * 0.035 * big
        regs = edge_rows(bm, edges, self.count, self.inset or size * 1.1, size, int(self.side), turn + self.turn, self.spacing / 2.2)
        _leave_edit(o)
        made, msg = 0, ""
        for reg in regs:
            c, msg = PF.apply_pattern(o, reg, {"pattern": pat, "mode": 'RECESS', "gap": 0.1 if pat == 'DOT' else 0.4})
            if c is not None:
                c.name = "Edge Kit"
                c.hide_set(True)
                made += len(reg["spots"])
        if not made:
            self.report({'WARNING'}, "Edge Kit · " + (msg or "no face next to these edges"))
            return {'CANCELLED'}
        self.report({'INFO'}, f"Edge Kit: {made} along {len(edges)} edge{'s' if len(edges) != 1 else ''}")
        return {'FINISHED'}


# ---------------------------------------------------------------- auto panels
def split_panels(w, h, count, rnd, least):
    """A rectangle cut again and again into panels: [(x, y, w, h)]. The biggest piece is cut first, off the middle."""
    parts = [(0.0, 0.0, w, h)]
    for _ in range(count * 3):
        if len(parts) >= count:
            break
        parts.sort(key=lambda r: -r[2] * r[3])
        for i, (x, y, a, b) in enumerate(parts):
            k = rnd.choice((0.38, 0.5, 0.62))
            if a >= b and a * min(k, 1 - k) > least:
                parts[i:i + 1] = [(x, y, a * k, b), (x + a * k, y, a * (1 - k), b)]
                break
            if b > a and b * min(k, 1 - k) > least:
                parts[i:i + 1] = [(x, y, a, b * k), (x, y + b * k, a, b * (1 - k))]
                break
        else:
            break
    return parts


def panel_pieces(spec):
    """Pieces (cell size 1 = the region's short side) of an Auto Panels region, from its stored settings."""
    rnd = random.Random(spec["seed"])
    w, h, t = spec["w"], spec["h"], spec["joint"]
    parts = split_panels(w, h, spec["count"], rnd, spec["least"])
    out = []

    def ring(make, k=1.0):
        return make, k
    for n, (x, y, a, b) in enumerate(parts):
        cx, cy = x + a / 2 - w / 2, y + b / 2 - h / 2
        a, b = a - t * 1.6, b - t * 1.6                       # neighbours share the land between two joints
        small = min(a, b)
        ck = small * rnd.choice((0.0, 0.12, 0.2)) if small > t * 10 else 0.0
        corners = rnd.choice(("1111", "0101", "1010", "0100"))

        def shape(g, a=a, b=b, ck=ck, corners=corners, cx=cx, cy=cy):
            r = DS.chamfered(a, b, ck, (cx, cy), corners) if ck > 0 else DS.rect(a, b, (cx, cy))
            return DS.round_ring(DS.offset_ring(r, g), small * 0.03, 4, grow=g, least=t * 0.2)
        out.append((shape, 1.0, lambda g, s=shape: s(-t - g)))
        if small < t * 9:
            continue
        roll = rnd.random()
        if roll < spec["screws"]:
            q, r = small * 0.13 + t, max(t * 0.9, small * 0.022)
            for sx in (-1, 1):
                for sy in (-1, 1):
                    p = (cx + sx * (a / 2 - q), cy + sy * (b / 2 - q))
                    out.append(ring(lambda g, p=p, r=r: DS.ngon(24, r + g, 0, p), 1.3))
        elif roll < spec["screws"] + spec["plates"] and small > t * 14:
            m = small * 0.16 + t
            out.append(ring(lambda g, a=a - 2 * m, b=b - 2 * m, c=(cx, cy), s=small: DS.round_ring(
                DS.offset_ring(DS.rect(a, b, c), g), s * 0.06, 5, grow=g, least=t * 0.2), 1.6))
    return out, t * 0.9, t * 0.6


class MODPRO_OT_auto_panels(bpy.types.Operator):
    """Divides the selected faces into panels with fine joints, screws and a few sunken plates. Seed gives another
    layout. One live cut, one History step"""
    bl_idname = "modpro.auto_panels"
    bl_label = "Auto Panels"
    bl_options = {'REGISTER', 'UNDO'}

    count: IntProperty(name="Panels", default=7, min=1, max=60)
    seed: IntProperty(name="Seed", default=3, min=0)
    joint: FloatProperty(name="Joint", default=0.008, min=0.002, max=0.05, precision=4, description="Width of the joints, as a share of the short side")
    depth: FloatProperty(name="Depth", default=0.0, min=0.0, subtype='DISTANCE', precision=4, description="0: from the joint")
    margin: FloatProperty(name="Margin", default=0.04, min=0.0, max=0.4, subtype='FACTOR')
    screws: FloatProperty(name="Screws", default=0.3, min=0.0, max=1.0, subtype='FACTOR', description="Share of panels with screws in the corners")
    plates: FloatProperty(name="Sunken Plates", default=0.25, min=0.0, max=1.0, subtype='FACTOR')

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and o.library is None and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        o = context.active_object
        reg = PF.read_region(o)
        if reg is None:
            self.report({'WARNING'}, "Select the faces to divide")
            return {'CANCELLED'}
        c, n, u = Vector(reg["c"]), Vector(reg["n"]), Vector(reg["u"])
        v = n.cross(u)
        xs = [(Vector(p) - c).dot(u) for t in reg["tris"] for p in t]
        ys = [(Vector(p) - c).dot(v) for t in reg["tris"] for p in t]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        short = min(w, h)
        if short < 1e-9:
            return {'CANCELLED'}
        k = 1 - 2 * self.margin
        reg["panels"] = {"w": w / short - 2 * self.margin, "h": h / short - 2 * self.margin, "joint": self.joint, "seed": self.seed,
                         "count": self.count, "least": max(self.joint * 8, 0.1 * k), "screws": self.screws, "plates": self.plates}
        reg["cell"] = short
        reg["spots"] = [[(max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2, 0.0]]
        curved = PF.is_curved(reg)
        _leave_edit(o)
        cut, msg = PF.apply_pattern(o, reg, {"pattern": 'XPANEL', "mode": 'RECESS', "depth": self.depth or short * self.joint * 1.4,
                                             "edge_size": 0.35, "conform": curved})
        if cut is None:
            self.report({'WARNING'}, "Auto Panels · " + msg)
            return {'CANCELLED'}
        cut.name = "Auto Panels"
        cut.hide_set(True)
        self.report({'INFO'}, f"Auto Panels: {self.count} panels")
        return {'FINISHED'}


_classes = (MODPRO_OT_tone, MODPRO_OT_edge_kit, MODPRO_OT_auto_panels)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
