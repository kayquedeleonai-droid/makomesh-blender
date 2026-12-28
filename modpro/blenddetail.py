# Mako Mesh — Blend Detail: a separate part that grows out of a surface with no visible seam
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Blend Detail: a part that grows out of a surface with no visible seam, and stays a separate, movable part.

How it works (the technique from the "non-destructive details" tip, made automatic):
- the base of the part (its lowest band along its own Z, the way Attach stands it on a surface) gets weights:
  1 at the very bottom, easing to 0 at "Blend Height";
- a Shrinkwrap (nearest surface point) pulls the weighted base onto the surface below, so it follows any curvature;
- a Data Transfer copies the surface's normals onto the same band, so the shading flows across with no seam;
- optional Skirt: a flared fillet (quarter circle) added around the base when the part has none, which is what
  makes the transition look moulded.
Nothing of the surface below is changed: both meshes keep their own clean topology. The blend is in the shading,
so for one watertight solid (3D print) use SDF Blend instead.
"""
import math
import bpy
import bmesh
from mathutils import Vector, Matrix
from bpy.props import FloatProperty, BoolProperty, PointerProperty

VG = "MP Blend Base"
WRAP = "MP Blend Wrap"
NORM = "MP Blend Normals"


def blend_mods(obj):
    if obj is None or obj.type != 'MESH':
        return None, None
    return obj.modifiers.get(WRAP), obj.modifiers.get(NORM)


def is_blended(obj):
    return blend_mods(obj)[0] is not None


def _smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def write_weights(obj):
    """Weights of the base band from the settings (local Z, measured from the lowest point)."""
    s = obj.modpro_blend
    me = obj.data
    if not me.vertices:
        return
    zmin = min(v.co.z for v in me.vertices)
    h = max(s.height, 1e-6)
    vg = obj.vertex_groups.get(VG) or obj.vertex_groups.new(name=VG)
    full, part = [], {}
    for v in me.vertices:
        w = (1.0 - _smooth((v.co.z - zmin) / h)) * s.strength
        if w > 1e-4:
            part.setdefault(round(w, 4), []).append(v.index)
    vg.remove([v.index for v in me.vertices])
    for w, idx in part.items():
        vg.add(idx, w, 'REPLACE')
    obj.update_tag()


def refresh(obj):
    wrap, norm = blend_mods(obj)
    if wrap is None:
        return
    s = obj.modpro_blend
    write_weights(obj)
    wrap.vertex_group = VG
    wrap.offset = s.offset
    wrap.show_viewport = wrap.show_render = s.stick
    if norm is not None:
        norm.vertex_group = VG
        norm.mix_factor = s.normals
        norm.show_viewport = norm.show_render = s.normals > 0.0
    tgt = s.target
    wrap.target = tgt
    if norm is not None:
        norm.object = tgt
    obj.update_tag()


def _upd(self, context):
    if isinstance(self.id_data, bpy.types.Object):
        refresh(self.id_data)


def _poll_target(self, obj):
    return obj.type == 'MESH' and obj is not self.id_data


class ModProBlend(bpy.types.PropertyGroup):
    target: PointerProperty(name="Surface", type=bpy.types.Object, poll=_poll_target, update=_upd,
                            description="The surface the part grows out of")
    height: FloatProperty(name="Blend Height", default=0.05, min=0.0, soft_max=1.0, subtype='DISTANCE', update=_upd,
                          description="How far up from the base the part melts into the surface")
    strength: FloatProperty(name="Stick", default=1.0, min=0.0, max=1.0, update=_upd,
                            description="How strongly the base is pulled onto the surface")
    normals: FloatProperty(name="Smooth Shading", default=1.0, min=0.0, max=1.0, update=_upd,
                           description="How much of the surface's shading flows onto the base (hides the seam)")
    offset: FloatProperty(name="Offset", default=0.0, soft_min=-0.01, soft_max=0.01, subtype='DISTANCE', update=_upd,
                          description="Lift the base off the surface (avoids flicker where they overlap)")
    stick: BoolProperty(name="Follow Surface", default=True, update=_upd)
    skirt: FloatProperty(name="Skirt", default=0.0, min=0.0, subtype='DISTANCE',
                         description="Width of the skirt that was added (0 = none)")


# ------------------------------------------------------------------ skirt
def _bottom_loop(bm, tol):
    """The outer boundary loop at the bottom of the part (opening the bottom cap if needed). -> [verts] or None"""
    zmin = min(v.co.z for v in bm.verts)
    caps = [f for f in bm.faces if f.normal.z < -0.9 and all(abs(v.co.z - zmin) < tol for v in f.verts)]
    if caps:
        bmesh.ops.delete(bm, geom=caps, context='FACES_ONLY')
    edges = [e for e in bm.edges if e.is_boundary and all(abs(v.co.z - zmin) < tol for v in e.verts)]
    if not edges:
        return None
    adj = {}
    for e in edges:
        a, b = e.verts
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    loops, seen = [], set()
    for v0 in adj:
        if v0 in seen:
            continue
        loop, prev, cur = [v0], None, v0
        seen.add(v0)
        while True:
            nxt = [w for w in adj[cur] if w is not prev and w not in seen]
            if not nxt:
                break
            prev, cur = cur, nxt[0]
            loop.append(cur)
            seen.add(cur)
        if len(loop) >= 3:
            loops.append(loop)
    if not loops:
        return None

    def radius(l):
        c = sum((v.co for v in l), Vector()) / len(l)
        return sum((Vector((v.co.x - c.x, v.co.y - c.y)).length for v in l)) / len(l)
    return max(loops, key=radius)


def add_skirt(obj, width, rings=6):
    """A flared fillet (quarter circle, concave) around the bottom: vertical where it meets the part, flat where it
    meets the surface. The part is lifted by the same amount so it still stands on the same spot. -> bool"""
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    dims = Vector((max(v.co.x for v in bm.verts) - min(v.co.x for v in bm.verts),
                   max(v.co.y for v in bm.verts) - min(v.co.y for v in bm.verts)))
    tol = max(min(dims) * 0.01, 1e-5)
    loop = _bottom_loop(bm, tol)
    if loop is None:
        bm.free()
        return False
    c = sum((v.co for v in loop), Vector()) / len(loop)
    z0 = sum(v.co.z for v in loop) / len(loop)
    rows = [loop]
    for k in range(1, rings + 1):
        a = (math.pi / 2) * k / rings
        out_d = width * (1 - math.cos(a))
        down = width * math.sin(a)
        row = []
        for v in loop:
            d = Vector((v.co.x - c.x, v.co.y - c.y, 0.0))
            d = d.normalized() if d.length > 1e-9 else Vector((1, 0, 0))
            row.append(bm.verts.new((v.co.x + d.x * out_d, v.co.y + d.y * out_d, z0 - down)))
        rows.append(row)
    n = len(loop)
    made = []
    for k in range(rings):
        A, B = rows[k], rows[k + 1]
        for i in range(n):
            j = (i + 1) % n
            try:
                made.append(bm.faces.new((A[i], A[j], B[j], B[i])))
            except ValueError:
                pass
    # face the skirt outwards / upwards
    for f in made:
        f.normal_update()
        cen = f.calc_center_median()
        out = Vector((cen.x - c.x, cen.y - c.y, 0.0)).normalized() + Vector((0, 0, 0.5))
        if f.normal.dot(out) < 0:
            f.normal_flip()
        f.smooth = True
    bm.to_mesh(me)
    bm.free()
    me.update()
    # the new bottom is `width` lower: lift the part so it still stands where it stood
    obj.matrix_world = obj.matrix_world @ Matrix.Translation((0, 0, width))
    obj.modpro_blend.skirt = width
    return True


def find_surface(context, obj):
    """The mesh right under the part's base (along its own -Z), or None."""
    dg = context.evaluated_depsgraph_get()
    mw = obj.matrix_world
    bb = [Vector(c) for c in obj.bound_box]
    base = Vector(((min(c.x for c in bb) + max(c.x for c in bb)) / 2,
                   (min(c.y for c in bb) + max(c.y for c in bb)) / 2, min(c.z for c in bb)))
    down = (mw.to_3x3() @ Vector((0, 0, -1))).normalized()
    size = max(obj.dimensions) or 1.0
    origin = mw @ base - down * size * 0.5          # start a bit inside the part: the base may sit in the surface
    o = origin
    for _i in range(10):
        ok, loc, _n, _idx, hit, _m = context.scene.ray_cast(dg, o, down)
        if not ok:
            return None
        hit = hit.original if hit is not None else None
        if hit is not None and hit is not obj and hit.type == 'MESH' and hit.visible_get():
            return hit
        o = loc + down * 1e-4
    return None


def setup(context, obj, target, height=None, skirt=0.0):
    """Make obj blend into target. -> message"""
    s = obj.modpro_blend
    size = min(d for d in obj.dimensions if d > 1e-6) if any(obj.dimensions) else 0.1
    note = ""
    if skirt > 0 and s.skirt == 0.0:
        if not add_skirt(obj, skirt):
            note = "no open or flat bottom to grow a skirt from: blended without one"
    s["height"] = height if height is not None else max(s.skirt * 1.05, size * 0.15)
    # smooth shading with real hard edges kept, so the transferred normals blend only where asked
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    for f in bm.faces:
        f.smooth = True
    for e in bm.edges:
        if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > math.radians(45):
            e.smooth = False
    bm.to_mesh(me)
    bm.free()
    if obj.vertex_groups.get(VG) is None:
        obj.vertex_groups.new(name=VG)        # must exist before a modifier can name it
    wrap, norm = blend_mods(obj)
    if wrap is None:
        wrap = obj.modifiers.new(WRAP, 'SHRINKWRAP')
        wrap.wrap_method = 'NEAREST_SURFACEPOINT'
        wrap.wrap_mode = 'ON_SURFACE'
        wrap.vertex_group = VG
    if norm is None:
        norm = obj.modifiers.new(NORM, 'DATA_TRANSFER')
        norm.use_loop_data = True
        norm.data_types_loops = {'CUSTOM_NORMAL'}
        norm.loop_mapping = 'POLYINTERP_NEAREST'
        norm.mix_mode = 'REPLACE'
        norm.vertex_group = VG
        norm.use_object_transform = True
    s["target"] = target
    refresh(obj)
    return note


class MODPRO_OT_blend_detail(bpy.types.Operator):
    """Make the selected parts grow out of the surface under them with no seam: the base follows the surface's
curve and takes its shading. They stay separate parts you can move and duplicate.
Select the parts, then the surface (active) — or just the parts: the surface under each one is found"""
    bl_idname = "modpro.blend_detail"
    bl_label = "Blend Detail"
    bl_options = {'REGISTER', 'UNDO'}

    skirt: BoolProperty(name="Add Skirt", default=False,
                        description="Grow a flared fillet around the base first (for parts with a plain bottom)")
    skirt_width: FloatProperty(name="Skirt Width", default=0.0, min=0.0, subtype='DISTANCE',
                               description="0 = a quarter of the part's width")

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        act = context.active_object
        sel = [o for o in context.selected_objects if o.type == 'MESH']
        # each part looks for the surface under it; the active part is "the surface" only when others stand on it
        found = {}
        for o in sel:
            t = o.get("modpro_attach_target") and bpy.data.objects.get(o["modpro_attach_target"])
            found[o] = t if (t is not None and t is not o) else find_surface(context, o)
        surfaces = {t for t in found.values() if t is not None}
        parts = [o for o in sel if o not in surfaces or found[o] is not None and found[o] not in sel]
        if act in surfaces or (act is not None and act.type == 'MESH' and len(sel) > 1 and found.get(act) is None):
            parts = [o for o in parts if o is not act]
            for o in parts:
                if found[o] is None:
                    found[o] = act
        done, notes = 0, []
        for o in parts:
            t = found.get(o)
            if t is None or t is o:
                notes.append(f"{o.name}: no surface under it")
                continue
            sw = 0.0
            if self.skirt:
                w = min(d for d in o.dimensions[:2] if d > 1e-6) if any(o.dimensions[:2]) else 0.1
                sw = self.skirt_width or w * 0.25
                sw /= max(o.matrix_world.to_scale().z, 1e-6)
            msg = setup(context, o, t, skirt=sw)
            if msg:
                notes.append(f"{o.name}: {msg}")
            done += 1
        if not done:
            self.report({'WARNING'}, "; ".join(notes) or "Select the parts (and the surface last)")
            return {'CANCELLED'}
        self.report({'INFO'} if not notes else {'WARNING'},
                    f"{done} part{'s' if done > 1 else ''} blended · adjust in the Settings card"
                    + (" · " + "; ".join(notes) if notes else ""))
        return {'FINISHED'}


class MODPRO_OT_blend_apply(bpy.types.Operator):
    """Bake the blend into the part's mesh (for export to engines that don't read custom normals), or remove it"""
    bl_idname = "modpro.blend_apply"
    bl_label = "Apply Blend"
    bl_options = {'REGISTER', 'UNDO'}

    remove: BoolProperty(name="Remove", default=False, options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(is_blended(o) for o in context.selected_objects)

    def execute(self, context):
        n = 0
        for o in [o for o in context.selected_objects if is_blended(o)]:
            wrap, norm = blend_mods(o)
            if self.remove:
                for m in (wrap, norm):
                    if m is not None:
                        o.modifiers.remove(m)
                vg = o.vertex_groups.get(VG)
                if vg is not None:
                    o.vertex_groups.remove(vg)
            else:
                with context.temp_override(object=o, active_object=o):
                    for m in (wrap, norm):
                        if m is not None:
                            bpy.ops.object.modifier_apply(modifier=m.name)
            n += 1
        self.report({'INFO'}, f"{'Removed' if self.remove else 'Applied'} the blend on {n} part(s)")
        return {'FINISHED'}


def retarget_after_attach(obj, target):
    """Attach moved a blended part onto another surface: follow it."""
    obj["modpro_attach_target"] = target.name
    if is_blended(obj) and target is not obj and target.type == 'MESH':
        obj.modpro_blend["target"] = target
        refresh(obj)


def draw_settings(layout, obj):
    if not is_blended(obj):
        return False
    s = obj.modpro_blend
    box = layout.box()
    box.label(text="Blend Detail", icon='MOD_SHRINKWRAP')
    col = box.column(align=True)
    col.prop(s, "target")
    col.prop(s, "height")
    col.prop(s, "strength")
    col.prop(s, "normals")
    col.prop(s, "offset")
    row = box.row(align=True)
    row.operator("modpro.blend_apply", text="Apply").remove = False
    row.operator("modpro.blend_apply", text="Remove").remove = True
    return True


classes = (ModProBlend, MODPRO_OT_blend_detail, MODPRO_OT_blend_apply)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.modpro_blend = PointerProperty(type=ModProBlend)


def unregister():
    del bpy.types.Object.modpro_blend
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
