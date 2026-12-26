"""Place parts on a surface (ModIt / Kitops style).

A ghost of the part follows the mouse over any surface, standing on the normal. Wheel = size, Ctrl+wheel = spin
around the normal, click = stamp a copy, Shift+click = stamp a row of copies from the last one to here (spaced by
the part's footprint), right click / Esc = done. The part is the active object, or a Library part (key).
"""

from math import radians

import bpy
from bpy.props import BoolProperty, FloatProperty, StringProperty
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from .placement import _frame


def _footprint(src):
    """Size of the part across its local X/Y (world scale)."""
    bb = [Vector(c) for c in src.bound_box]
    sx = (max(c.x for c in bb) - min(c.x for c in bb)) * abs(src.scale.x)
    sy = (max(c.y for c in bb) - min(c.y for c in bb)) * abs(src.scale.y)
    return max(sx, sy, 1e-4)


def _base_z(src):
    return min(Vector(c).z for c in src.bound_box)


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


def stamp(context, src, matrix, linked=True):
    """A copy of src at matrix (linked = shares the mesh: light, edit one edits all)."""
    new = src.copy()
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
              include_start=False):
    """Copies from a to b (world points on surface), one every footprint*spacing, each standing on the surface."""
    step = _footprint(src) * scale * max(spacing, 0.05)
    d = Vector(b) - Vector(a)
    n = int(d.length / step + 1e-6)
    out = []
    start = 0 if include_start else 1
    along = d.normalized() if d.length > 1e-9 else x_hint
    for k in range(start, n + 1):
        p = Vector(a) + d * (k * step / d.length if d.length > 1e-9 else 0)
        hit = surface_point(surface, p)
        if hit is None:
            continue
        out.append(stamp(context, src, place_matrix(src, hit[0], hit[1], scale, spin, along), linked))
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

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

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
        self.src_display = src.display_type
        src["modpro_place_display"] = src.display_type
        # the ghost: a linked copy drawn as wire that follows the mouse
        ghost = src.copy()
        ghost.parent = None
        for coll in src.users_collection:
            coll.objects.link(ghost)
        ghost.display_type = 'WIRE'
        ghost.show_in_front = True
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
                f"= row · wheel = size · Ctrl+wheel = spin · Esc / right click = done")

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
            if event.shift and self.last is not None and self.last[1] == surf.name:
                new = stamp_row(context, src, surf, self.last[0], loc, self.scale, self.spin, self.x_hint,
                                self.spacing, self.linked)
            else:
                new = [stamp(context, src, place_matrix(src, loc, nor, self.scale, self.spin, self.x_hint),
                             self.linked)]
            self.placed += [n.name for n in new]
            self.last = (loc.copy(), surf.name)
            self._header(context)
            return {'RUNNING_MODAL'}
        if event.type in {'RIGHTMOUSE', 'ESC', 'RET'} and event.value == 'PRESS':
            self._end(context)
            return {'FINISHED'} if self.placed else {'CANCELLED'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_place_parts,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
