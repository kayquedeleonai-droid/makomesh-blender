# Mako Mesh — Place parts on a surface
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Place parts on a surface (ModIt / Kitops style).

A ghost of the part follows the mouse over any surface, standing on the normal. Wheel = size, Ctrl+wheel = spin
around the normal, click = stamp a copy, Shift+click = stamp a row of copies from the last one to here (spaced by
the part's footprint), right-click / Esc = done. The part is the active object, or a Library part (key).
"""

from math import radians

import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       StringProperty)
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from .placement import _frame


ARRAY_TYPES = {'ARRAY'}


def _base_points(src):
    """Local points of the part itself: the base mesh, not the evaluated result (an Array modifier would make the
    footprint as long as the whole array)."""
    if src.type == 'MESH' and len(src.data.vertices):
        return [v.co for v in src.data.vertices]
    return [Vector(c) for c in src.bound_box]


def _footprint(src):
    """Size of the part across its local X/Y (world scale)."""
    bb = _base_points(src)
    sx = (max(c.x for c in bb) - min(c.x for c in bb)) * abs(src.scale.x)
    sy = (max(c.y for c in bb) - min(c.y for c in bb)) * abs(src.scale.y)
    return max(sx, sy, 1e-4)


def _base_z(src):
    return min(c.z for c in _base_points(src))


def _drop_arrays(obj):
    """Remove the Array modifiers a stamp inherited from its source (each stamp is one part, not a row)."""
    for m in [m for m in obj.modifiers if m.type in ARRAY_TYPES]:
        obj.modifiers.remove(m)


def place_matrix(src, loc, normal, scale=1.0, spin=0.0, x_hint=None):
    """World matrix that stands src on loc, local Z along the normal, its base on the surface."""
    _l, _r, sc = src.matrix_world.decompose()
    x_hint = Vector(x_hint) if x_hint is not None else Vector((1, 0, 0))
    n = Vector(normal).normalized()
    rot = Matrix.Rotation(spin, 3, n) @ _frame(n, x_hint)
    s = Vector(sc) * scale
    lift = -_base_z(src) * s.z
    m = Matrix.Translation(Vector(loc) + n * lift) @ rot.to_4x4() @ Matrix.Diagonal(s).to_4x4()
    return m


def stamp(context, src, matrix, linked=True, keep_arrays=False):
    """A copy of src at matrix (linked = shares the mesh: light, edit one edits all). The source's Array modifiers
    are not copied unless keep_arrays."""
    new = src.copy()
    if not keep_arrays:
        _drop_arrays(new)
    if not linked and src.data is not None:
        new.data = src.data.copy()
    new.parent = None
    for coll in (src.users_collection or [context.collection]):
        coll.objects.link(new)
    new.matrix_world = matrix
    new.display_type = src.get("modpro_place_display", src.display_type)
    new.hide_set(False)
    if "modpro_place_ghost" in new:
        del new["modpro_place_ghost"]
    new["modpro_placed"] = True
    return new


def surface_point(obj, co_world):
    """Closest point and normal on obj's evaluated surface (world)."""
    mi = obj.matrix_world.inverted_safe()
    ok, loc, nor, _i = obj.closest_point_on_mesh(mi @ Vector(co_world))
    if not ok:
        return None
    nw = (obj.matrix_world.to_3x3().inverted_safe().transposed() @ nor).normalized()
    return obj.matrix_world @ loc, nw


def stamp_row(context, src, surface, a, b, scale=1.0, spin=0.0, x_hint=None, spacing=1.0, linked=True,
              include_start=False, keep_arrays=False):
    """Copies from a to b (world points on surface), one every footprint*spacing, each standing on the surface.
    At least one copy (at b) when b is closer than one step."""
    step = _footprint(src) * scale * max(spacing, 0.05)
    d = Vector(b) - Vector(a)
    n = int(d.length / step + 1e-6)
    if n == 0 and d.length > 1e-9:
        hit = surface_point(surface, b)
        if hit is None:
            return []
        return [stamp(context, src, place_matrix(src, hit[0], hit[1], scale, spin, d.normalized()), linked,
                      keep_arrays)]
    out = []
    start = 0 if include_start else 1
    along = d.normalized() if d.length > 1e-9 else x_hint
    for k in range(start, n + 1):
        p = Vector(a) + d * (k * step / d.length if d.length > 1e-9 else 0)
        hit = surface_point(surface, p)
        if hit is None:
            continue
        out.append(stamp(context, src, place_matrix(src, hit[0], hit[1], scale, spin, along), linked, keep_arrays))
    return out


def ray_surface(context, origin, direction, skip):
    """First hit of a ray on a visible mesh that is not in skip: (location, normal, object)."""
    dg = context.evaluated_depsgraph_get()
    best = None
    for o in context.visible_objects:
        if o.type != 'MESH' or o in skip or o.get("modpro_place_ghost") or o.display_type in {'WIRE', 'BOUNDS'}:
            continue
        ev = o.evaluated_get(dg)
        mi = o.matrix_world.inverted_safe()
        lo = mi @ origin
        ld = (mi.to_3x3() @ direction).normalized()
        ok, loc, nor, _i = ev.ray_cast(lo, ld)
        if not ok:
            continue
        w = o.matrix_world @ loc
        dist = (w - origin).length
        if best is None or dist < best[0]:
            nw = (o.matrix_world.to_3x3().inverted_safe().transposed() @ nor).normalized()
            best = (dist, w, nw, o)
    return None if best is None else best[1:]


class MODPRO_PG_place_stamp(bpy.types.PropertyGroup):
    """One click of Place on Surface, kept so F9 / redo can place everything again."""
    kind: EnumProperty(items=[('ONE', "One", ""), ('ROW', "Row", "")])
    a: FloatVectorProperty(size=3)
    b: FloatVectorProperty(size=3)
    normal: FloatVectorProperty(size=3, default=(0, 0, 1))
    x_hint: FloatVectorProperty(size=3, default=(1, 0, 0))
    scale: FloatProperty(default=1.0)
    spin: FloatProperty(default=0.0)
    surface: StringProperty()


class MODPRO_OT_place_parts(bpy.types.Operator):
    """Place the active part (or a Library part) on any surface under the mouse: it stands on the normal.
Wheel = size, Ctrl+wheel = spin, click = stamp a copy, Shift+click = a row of copies from the last one, Esc = done"""
    bl_idname = "modpro.place_parts"
    bl_label = "Place on Surface"
    bl_options = {'REGISTER', 'UNDO'}

    part: StringProperty(name="Library Part", default="",
                         description="Key of a Library part (empty = the active object)")
    linked: BoolProperty(name="Linked Copies", default=True,
                         description="Copies share the mesh (light; editing one edits all)")
    spacing: FloatProperty(name="Row Spacing", default=1.5, min=0.1, max=20.0,
                           description="Shift+click rows: distance between copies, in part sizes")
    keep_arrays: BoolProperty(name="Keep Arrays", default=False,
                              description="Copy the part's Array modifiers into each stamp (off: one part per stamp)")
    size: FloatProperty(name="Size", default=1.0, min=0.01, max=100.0,
                        description="Redo: scale every placed copy (on top of the wheel size)")
    spin_offset: FloatProperty(name="Spin", default=0.0, subtype='ANGLE',
                               description="Redo: turn every placed copy around its normal")
    source: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    stamps: CollectionProperty(type=MODPRO_PG_place_stamp, options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        for p in ("size", "spin_offset", "spacing", "linked", "keep_arrays"):
            lay.prop(self, p)

    def execute(self, context):
        """Place the stored stamps again (F9 / redo panel, scripts)."""
        if not len(self.stamps):
            self.report({'WARNING'}, "Place on Surface: nothing to place (click on a surface, or pass stamps)")
            return {'CANCELLED'}
        made = False
        if self.part:
            from . import library
            if self.part not in library.PARTS:
                self.report({'WARNING'}, f"Unknown Library part: {self.part}")
                return {'CANCELLED'}
            bpy.ops.modpro.lib_part(key=self.part)
            src, made = context.active_object, True
        else:
            src = bpy.data.objects.get(self.source) or context.active_object
        if src is None:
            self.report({'WARNING'}, "Place on Surface: the part to place is gone")
            return {'CANCELLED'}
        n = 0
        for st in self.stamps:
            sc = st.scale * self.size
            sp = st.spin + self.spin_offset
            if st.kind == 'ROW':
                surf = bpy.data.objects.get(st.surface)
                if surf is None:
                    continue
                n += len(stamp_row(context, src, surf, Vector(st.a), Vector(st.b), sc, sp, Vector(st.x_hint),
                                   self.spacing, self.linked, keep_arrays=self.keep_arrays))
            else:
                stamp(context, src, place_matrix(src, Vector(st.a), Vector(st.normal), sc, sp, Vector(st.x_hint)),
                      self.linked, self.keep_arrays)
                n += 1
        if made:
            bpy.data.objects.remove(src)
        self.report({'INFO'}, f"Placed {n} cop{'y' if n == 1 else 'ies'}")
        return {'FINISHED'} if n else {'CANCELLED'}

    def invoke(self, context, event):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.made_src = False
        if self.part:
            from . import library
            if self.part not in library.PARTS:
                self.report({'WARNING'}, f"Unknown Library part: {self.part}")
                return {'CANCELLED'}
            bpy.ops.modpro.lib_part(key=self.part)
            self.made_src = True
        src = context.active_object
        if src is None or src.type not in {'MESH', 'CURVE', 'FONT', 'EMPTY'}:
            self.report({'WARNING'}, "Select the part to place (or pick a Library part)")
            return {'CANCELLED'}
        self.src_name = src.name
        self.source = src.name if not self.made_src else ""
        self.stamps.clear()
        self.size, self.spin_offset = 1.0, 0.0
        self.src_display = src.display_type
        src["modpro_place_display"] = src.display_type
        # the ghost: a linked copy drawn as wire that follows the mouse
        ghost = src.copy()
        ghost.parent = None
        for coll in src.users_collection:
            coll.objects.link(ghost)
        ghost.display_type = 'WIRE'
        ghost.show_in_front = True
        if not self.keep_arrays:
            _drop_arrays(ghost)
        ghost["modpro_place_ghost"] = True
        self.ghost_name = ghost.name
        if self.made_src:
            src.hide_set(True)
        self.scale = 1.0
        self.spin = 0.0
        self.last = None             # (location, surface object) of the last stamp
        self.hit = None
        self.placed = []
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        self._header(context)
        return {'RUNNING_MODAL'}

    def _header(self, context):
        if context.area is not None:
            context.area.header_text_set(
                f"Place on Surface: {len(self.placed)} placed · size {self.scale:.2f}  |  click = stamp · Shift+click "
                f"= row · wheel = size · Ctrl+wheel = spin · Esc / right-click = done")

    def _objs(self):
        return bpy.data.objects.get(self.src_name), bpy.data.objects.get(self.ghost_name)

    def _update(self, context, event):
        src, ghost = self._objs()
        if src is None or ghost is None:
            return
        region, rv3d = context.region, context.region_data
        xy = (event.mouse_region_x, event.mouse_region_y)
        o = view3d_utils.region_2d_to_origin_3d(region, rv3d, xy)
        d = view3d_utils.region_2d_to_vector_3d(region, rv3d, xy)
        skip = {src, ghost} | {p for p in (bpy.data.objects.get(n) for n in self.placed) if p is not None}
        hit = ray_surface(context, o, d, skip)
        self.hit = hit
        if hit is None:
            ghost.hide_set(True)
            return
        ghost.hide_set(False)
        self.x_hint = rv3d.view_rotation @ Vector((1, 0, 0))
        ghost.matrix_world = place_matrix(src, hit[0], hit[1], self.scale, self.spin, self.x_hint)

    def _end(self, context):
        src, ghost = self._objs()
        if ghost is not None:
            bpy.data.objects.remove(ghost)
        if src is not None:
            if "modpro_place_display" in src:
                del src["modpro_place_display"]
            if self.made_src and self.placed:
                bpy.data.objects.remove(src)
            elif self.made_src:
                src.hide_set(False)
        context.window.cursor_modal_restore()
        if context.area is not None:
            context.area.header_text_set(None)

    def modal(self, context, event):
        if event.type in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'} or (event.alt and 'MOUSE' in event.type
                                                                              and event.type != 'MOUSEMOVE'):
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            self._update(context, event)
            return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.value == 'PRESS':
            up = event.type == 'WHEELUPMOUSE'
            if event.ctrl:
                self.spin += radians(15) * (1 if up else -1)
            else:
                self.scale = max(0.01, self.scale * (1.1 if up else 1 / 1.1))
            self._update(context, event)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            src, _g = self._objs()
            if src is None or self.hit is None:
                return {'RUNNING_MODAL'}
            loc, nor, surf = self.hit
            st = self.stamps.add()
            st.scale, st.spin, st.x_hint, st.surface = self.scale, self.spin, self.x_hint, surf.name
            if event.shift and self.last is not None and self.last[1] == surf.name:
                st.kind, st.a, st.b = 'ROW', self.last[0], loc
                new = stamp_row(context, src, surf, self.last[0], loc, self.scale, self.spin, self.x_hint,
                                self.spacing, self.linked, keep_arrays=self.keep_arrays)
            else:
                st.kind, st.a, st.normal = 'ONE', loc, nor
                new = [stamp(context, src, place_matrix(src, loc, nor, self.scale, self.spin, self.x_hint),
                             self.linked, self.keep_arrays)]
            self.placed += [n.name for n in new]
            self.last = (loc.copy(), surf.name)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type in {'RIGHTMOUSE', 'ESC', 'RET'} and event.value == 'PRESS':
            self._end(context)
            return {'FINISHED'} if self.placed else {'CANCELLED'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_PG_place_stamp, MODPRO_OT_place_parts)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
