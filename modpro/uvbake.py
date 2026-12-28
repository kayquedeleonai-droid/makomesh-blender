# Mako Mesh — Auto UV, UV checker, Bake High to Low, Studio Light
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Auto UV, UV checker, Bake High → Low, Studio Light."""
import math
import os
import bpy
from .editcheck import guard_poll
import bmesh
from mathutils import Vector
from bpy.props import EnumProperty, FloatProperty, IntProperty, BoolProperty

# ------------------------------------------------------------------ Auto UV
UV_METHODS = [
    ('AUTO', "Auto", "Your seams if the part has them; otherwise seams on the hard edges, then unwrap"),
    ('SMART', "Smart", "Smart UV Project: islands by angle, good for hard-surface parts"),
    ('BOX', "Box", "Box projection in real size: tiling textures (wood, metal, concrete) line up across parts"),
]


def texel_scale(obj, uv_layer, density, tex_size):
    """Scale the UVs so that 1 m of surface = density px of a tex_size texture (whole object)."""
    me = obj.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.transform(obj.matrix_world)          # real size, scale included
    uv = bm.loops.layers.uv.get(uv_layer.name)
    a3, a2 = 0.0, 0.0
    for f in bm.faces:
        a3 += f.calc_area()
        pts = [l[uv].uv for l in f.loops]
        s = 0.0
        for i in range(len(pts)):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % len(pts)]
            s += x1 * y2 - x2 * y1
        a2 += abs(s) / 2
    bm.free()
    if a2 <= 1e-12 or a3 <= 1e-12:
        return 1.0
    current = math.sqrt(a2 / a3) * tex_size           # px per meter now
    k = density / current
    for d in uv_layer.data:
        d.uv = d.uv * k
    return k


def texel_scale_edit(obj, density, tex_size, box_scale=None):
    """texel_scale for a mesh in Edit Mode (no mode switch: each switch re-evaluates the part's live cuts)."""
    me = obj.data
    bm = bmesh.from_edit_mesh(me)
    uv = bm.loops.layers.uv.active
    if uv is None:
        return 1.0
    if box_scale is not None:
        k = box_scale
    else:
        mw = obj.matrix_world
        a3, a2 = 0.0, 0.0
        for f in bm.faces:
            co = [mw @ l.vert.co for l in f.loops]
            if len(co) >= 3:
                n = sum(((co[i] - co[0]).cross(co[i + 1] - co[0]) for i in range(1, len(co) - 1)),
                        co[0] * 0.0)
                a3 += n.length / 2
            pts = [l[uv].uv for l in f.loops]
            s_ = 0.0
            for i in range(len(pts)):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % len(pts)]
                s_ += x1 * y2 - x2 * y1
            a2 += abs(s_) / 2
        if a2 <= 1e-12 or a3 <= 1e-12:
            return 1.0
        k = density / (math.sqrt(a2 / a3) * tex_size)
    for f in bm.faces:
        for l in f.loops:
            l[uv].uv = l[uv].uv * k
    bmesh.update_edit_mesh(me, loop_triangles=False, destructive=False)
    return k


def mark_hard_seams(bm, angle):
    """Seams on hard edges and open borders (when the part has no seams yet)."""
    n = 0
    for e in bm.edges:
        if len(e.link_faces) == 2 and e.calc_face_angle(0.0) > angle:
            e.seam = True
            n += 1
    return n


@guard_poll
class MODPRO_OT_auto_uv(bpy.types.Operator):
    """Unwrap the selected parts in one click: seams, unwrap, equal texel density in real size, pack.
All selected parts share one layout, so a 1 m wall and a 10 cm bolt get the same texture detail"""
    bl_idname = "modpro.auto_uv"
    bl_label = "Auto UV"
    bl_options = {'REGISTER', 'UNDO'}

    method: EnumProperty(name="Method", items=UV_METHODS, default='AUTO')
    angle: FloatProperty(name="Seam Angle", default=math.radians(50), min=math.radians(5), max=math.radians(120),
                         subtype='ANGLE', description="Edges sharper than this become seams (Auto) or split islands (Smart)")
    tex_size: IntProperty(name="Texture Size", default=2048, min=64, max=16384)
    density: FloatProperty(name="Texel Density", default=1024.0, min=1.0, soft_max=8192.0,
                           description="Pixels per meter of surface")
    pack: BoolProperty(name="Pack Islands", default=True,
                       description="Fit all islands into the 0–1 square (off = keep real-size tiling)")
    margin: FloatProperty(name="Margin", default=0.005, min=0.0, max=0.1)
    pack_quality: EnumProperty(name="Pack", default='FAST', items=[
        ('FAST', "Fast", "Pack the islands' bounding boxes: instant, a little more empty space"),
        ('TIGHT', "Tight", "Pack the islands' real shapes: less empty space, but Blender can take several "
                           "seconds (measured 2–9 s even on a single box)")])

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        # parts with no faces (an empty weld, a helper) have nothing to unwrap and make Blender's unwrap fail
        objs = [o for o in context.selected_objects if o.type == 'MESH' and len(o.data.polygons)]
        if not objs:
            self.report({'WARNING'}, "No faces to unwrap in the selection")
            return {'CANCELLED'}
        mode = context.mode
        act = context.view_layer.objects.active
        if mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.selected_objects:
            if o not in objs:
                o.select_set(False)
        if act not in objs:
            context.view_layer.objects.active = objs[0]
        seams_made = 0
        for o in objs:
            me = o.data
            if not me.uv_layers:
                me.uv_layers.new(name="UVMap")
            if self.method == 'AUTO':
                bm = bmesh.new()
                bm.from_mesh(me)
                if not any(e.seam for e in bm.edges):
                    seams_made += mark_hard_seams(bm, self.angle)
                    bm.to_mesh(me)
                bm.free()
        bpy.ops.object.mode_set(mode='EDIT')
        bpy.ops.mesh.reveal()
        bpy.ops.mesh.select_all(action='SELECT')
        if self.method == 'AUTO':
            bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=self.margin)
        elif self.method == 'SMART':
            bpy.ops.uv.smart_project(angle_limit=self.angle, island_margin=self.margin, scale_to_bounds=False)
        else:
            bpy.ops.uv.cube_project(cube_size=1.0, scale_to_bounds=False, correct_aspect=True)
        # same texel density on every part, in real size; then pack, all in this one Edit Mode session
        # (every switch between Object and Edit Mode re-evaluates the parts' live cuts: 4 switches cost seconds)
        for o in objs:
            texel_scale_edit(o, self.density, self.tex_size,
                             box_scale=(self.density / self.tex_size) if self.method == 'BOX' else None)
        if self.pack:
            bpy.ops.mesh.select_all(action='SELECT')
            bpy.ops.uv.select_all(action='SELECT')
            try:
                bpy.ops.uv.pack_islands(udim_source='CLOSEST_UDIM', rotate=True, scale=True, margin=self.margin,
                                        shape_method='AABB' if self.pack_quality == 'FAST' else 'CONCAVE')
            except TypeError:
                bpy.ops.uv.pack_islands(rotate=True, margin=self.margin)
        bpy.ops.object.mode_set(mode='OBJECT')
        if mode == 'EDIT_MESH':
            bpy.ops.object.mode_set(mode='EDIT')
        msg = f"UVs on {len(objs)} part{'s' if len(objs) > 1 else ''}"
        if seams_made:
            msg += f" · {seams_made} seams on hard edges"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


# ------------------------------------------------------------------ UV checker
CHECKER_MAT = "MP UV Checker"


def checker_material():
    mat = bpy.data.materials.get(CHECKER_MAT)
    if mat is not None:
        return mat
    img = bpy.data.images.get("MP UV Grid") or bpy.data.images.new("MP UV Grid", 1024, 1024)
    img.generated_type = 'COLOR_GRID'
    mat = bpy.data.materials.new(CHECKER_MAT)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    t = nt.nodes.new("ShaderNodeTexImage")
    t.image = img
    t.location = (-400, 200)
    nt.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.8
    return mat


def checker_on(o):
    return o.get("modpro_uvcheck") is not None


class MODPRO_OT_uv_checker(bpy.types.Operator):
    """Show a checker grid on the selected parts to see stretching and texel density. Click again to restore
their materials"""
    bl_idname = "modpro.uv_checker"
    bl_label = "UV Checker"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH']
        turn_off = all(checker_on(o) for o in objs)
        mat = checker_material()
        for o in objs:
            if turn_off or checker_on(o):
                names = list(o["modpro_uvcheck"])
                me = o.data
                me.materials.clear()
                for n in names:
                    me.materials.append(bpy.data.materials.get(n) if n else None)
                del o["modpro_uvcheck"]
                continue
            if turn_off:
                continue
            o["modpro_uvcheck"] = [s.material.name if s.material else "" for s in o.material_slots]
            for i, s in enumerate(o.material_slots):
                if s.link == 'OBJECT':
                    s.link = 'DATA'
            me = o.data
            if not me.materials:
                me.materials.append(mat)
            for i in range(len(me.materials)):
                me.materials[i] = mat
        if context.space_data and getattr(context.space_data, "type", "") == 'VIEW_3D':
            sh = context.space_data.shading
            if not turn_off and sh.type == 'SOLID':
                sh.color_type = 'TEXTURE'
        self.report({'INFO'}, "Checker off" if turn_off else "Checker on (click again to restore)")
        return {'FINISHED'}


# ------------------------------------------------------------------ Bake High → Low
BAKE_MAPS = [('NORMAL', "Normal", ""), ('AO', "Ambient Occlusion", ""), ('COLOR', "Base Color", ""),
             ('ROUGHNESS', "Roughness", "")]


def _bbox_diag(objs):
    pts = []
    for o in objs:
        pts += [o.matrix_world @ Vector(c) for c in o.bound_box]
    if not pts:
        return 1.0
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return (hi - lo).length


def bake_material(low):
    """The low part's bake material (made once): Principled with the baked maps plugged in."""
    name = f"{low.name} Baked"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
    return mat


class MODPRO_OT_bake(bpy.types.Operator):
    """Bake the detail of the selected high parts onto the active low part: normal map, AO, color, roughness.
Select the high-detail parts, then the low part (active). The low part needs UVs (Auto UV is run if it has none).
The cage distance is worked out from the size of the parts"""
    bl_idname = "modpro.bake"
    bl_label = "Bake High → Low"
    bl_options = {'REGISTER', 'UNDO'}

    size: EnumProperty(name="Size", default='2048', items=[(s, s, "") for s in ("512", "1024", "2048", "4096")])
    maps: EnumProperty(name="Maps", options={'ENUM_FLAG'}, items=BAKE_MAPS, default={'NORMAL', 'AO'})
    extrusion: FloatProperty(name="Cage (% of size)", default=1.5, min=0.0, max=20.0, subtype='PERCENTAGE',
                             description="How far out the rays start, as a share of the parts' size")
    samples: IntProperty(name="Samples", default=32, min=1, max=1024)
    margin: IntProperty(name="Margin (px)", default=8, min=0, max=64)
    save: BoolProperty(name="Save PNG next to the .blend", default=True)

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return (context.mode == 'OBJECT' and a is not None and a.type == 'MESH'
                and any(o is not a for o in context.selected_objects))

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        low = context.active_object
        highs = [o for o in context.selected_objects if o is not low]
        if not low.data.uv_layers:
            for o in highs:
                o.select_set(False)
            bpy.ops.modpro.auto_uv(method='SMART')
            for o in highs:
                o.select_set(True)
            context.view_layer.objects.active = low
        sc = context.scene
        prev = (sc.render.engine, sc.cycles.samples if hasattr(sc, "cycles") else None)
        sc.render.engine = 'CYCLES'
        sc.cycles.samples = self.samples
        try:
            sc.cycles.device = 'GPU' if context.preferences.addons.get("cycles") and \
                context.preferences.addons["cycles"].preferences.has_active_device() else 'CPU'
        except Exception:
            sc.cycles.device = 'CPU'
        res = int(self.size)
        diag = _bbox_diag([low] + highs)
        ext = diag * self.extrusion / 100.0
        mat = bake_material(low)
        if not low.material_slots or low.material_slots[0].material is not mat:
            low.data.materials.clear()
            low.data.materials.append(mat)
        nt = mat.node_tree
        bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is None:
            bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        done = []
        folder = bpy.path.abspath("//bake") if bpy.data.filepath else ""
        order = [m for m, _n, _d in BAKE_MAPS if m in self.maps]
        for kind in order:
            iname = f"{low.name}_{kind.lower()}"
            img = bpy.data.images.get(iname)
            if img is None or img.size[0] != res:
                if img is not None:
                    bpy.data.images.remove(img)
                img = bpy.data.images.new(iname, res, res, alpha=False, float_buffer=(kind == 'NORMAL' and res <= 2048))
            img.colorspace_settings.name = 'sRGB' if kind == 'COLOR' else 'Non-Color'
            tnode = nt.nodes.get("MP Bake " + kind) or nt.nodes.new("ShaderNodeTexImage")
            tnode.name = "MP Bake " + kind
            tnode.label = kind.title()
            tnode.image = img
            tnode.location = (-700, 300 - 300 * order.index(kind))
            for n in nt.nodes:
                n.select = False
            tnode.select = True
            nt.nodes.active = tnode
            btype = {'NORMAL': 'NORMAL', 'AO': 'AO', 'COLOR': 'DIFFUSE', 'ROUGHNESS': 'ROUGHNESS'}[kind]
            kw = dict(type=btype, use_selected_to_active=True, cage_extrusion=ext, max_ray_distance=ext * 2,
                      margin=self.margin, use_clear=True, normal_space='TANGENT')
            if kind == 'COLOR':
                kw.update(pass_filter={'COLOR'})
            # the low part's own links must not feed the bake while baking
            links = [l for l in nt.links if l.to_node == bsdf]
            saved = [(l.from_socket, l.to_socket) for l in links]
            for l in links:
                nt.links.remove(l)
            try:
                bpy.ops.object.bake(**kw)
            except RuntimeError as ex:
                for a, b in saved:
                    nt.links.new(a, b)
                self.report({'ERROR'}, f"Bake {kind.title()} failed: {ex}")
                return {'CANCELLED'}
            for a, b in saved:
                nt.links.new(a, b)
            if self.save and folder:
                os.makedirs(folder, exist_ok=True)
                img.filepath_raw = os.path.join(folder, iname + ".png")
                img.file_format = 'PNG'
                try:
                    img.save()
                except RuntimeError:
                    pass
            else:
                img.pack()
            done.append(kind)
            # wire it into the material
            if kind == 'NORMAL':
                nm = nt.nodes.get("MP Bake NormalMap") or nt.nodes.new("ShaderNodeNormalMap")
                nm.name = "MP Bake NormalMap"
                nm.location = (-350, 300)
                nt.links.new(tnode.outputs["Color"], nm.inputs["Color"])
                nt.links.new(nm.outputs["Normal"], bsdf.inputs["Normal"])
            elif kind == 'COLOR':
                nt.links.new(tnode.outputs["Color"], bsdf.inputs["Base Color"])
            elif kind == 'ROUGHNESS':
                nt.links.new(tnode.outputs["Color"], bsdf.inputs["Roughness"])
            elif kind == 'AO':
                if 'COLOR' not in self.maps:
                    mix = nt.nodes.get("MP Bake AO Mix") or nt.nodes.new("ShaderNodeMix")
                    mix.name = "MP Bake AO Mix"
                    mix.data_type = 'RGBA'
                    mix.blend_type = 'MULTIPLY'
                    mix.inputs[0].default_value = 1.0
                    mix.inputs[6].default_value = (0.8, 0.8, 0.8, 1.0)
                    mix.location = (-350, 0)
                    nt.links.new(tnode.outputs["Color"], mix.inputs[7])
                    nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
        for o in highs:
            o.hide_set(True)
        sc.render.engine = prev[0]
        if prev[1] is not None:
            sc.cycles.samples = prev[1]
        self.report({'INFO'}, f"Baked {', '.join(k.title() for k in done)} at {res}px · cage {ext:.4f} m · "
                              "high parts hidden")
        return {'FINISHED'}


# ------------------------------------------------------------------ Studio Light
STUDIO = "Mako Studio"


def studio_coll(scene, create=True):
    c = bpy.data.collections.get(STUDIO)
    if c is None and create:
        c = bpy.data.collections.new(STUDIO)
    if c is not None and c.name not in scene.collection.children:
        if create:
            scene.collection.children.link(c)
    return c


def _sel_bounds(objs):
    pts = []
    for o in objs:
        if o.type in {'MESH', 'CURVE', 'FONT'}:
            pts += [o.matrix_world @ Vector(c) for c in o.bound_box]
    if not pts:
        return Vector((0, 0, 0)), 1.0, 0.0
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return (lo + hi) / 2, max((hi - lo).length, 1e-3), lo.z


class MODPRO_OT_studio(bpy.types.Operator):
    """Light the selected parts like a product photo: 3 soft lights, a seamless backdrop and a camera.
Click again to remove the studio"""
    bl_idname = "modpro.studio"
    bl_label = "Studio Light"
    bl_options = {'REGISTER', 'UNDO'}

    look: EnumProperty(name="Look", default='GREY', items=[
        ('GREY', "Gray", "Neutral gray backdrop"), ('DARK', "Dark", "Dark backdrop, strong rim light"),
        ('WHITE', "White", "Bright white backdrop")])
    camera: BoolProperty(name="Camera", default=True)
    backdrop: BoolProperty(name="Backdrop", default=True)
    remove: BoolProperty(name="Remove", default=False, options={'SKIP_SAVE'})

    def execute(self, context):
        sc = context.scene
        old = bpy.data.collections.get(STUDIO)
        if old is not None:
            for o in list(old.objects):
                data = o.data
                bpy.data.objects.remove(o)
                if data is not None and data.users == 0:
                    if isinstance(data, bpy.types.Light):
                        bpy.data.lights.remove(data)
                    elif isinstance(data, bpy.types.Camera):
                        bpy.data.cameras.remove(data)
                    elif isinstance(data, bpy.types.Mesh):
                        bpy.data.meshes.remove(data)
            bpy.data.collections.remove(old)
            if self.remove:
                if sc.get("modpro_studio_cam_prev") and sc["modpro_studio_cam_prev"] in bpy.data.objects:
                    sc.camera = bpy.data.objects[sc["modpro_studio_cam_prev"]]
                self.report({'INFO'}, "Studio removed")
                return {'FINISHED'}
        objs = [o for o in context.selected_objects] or [o for o in sc.objects if o.visible_get()]
        center, size, floor_z = _sel_bounds(objs)
        coll = studio_coll(sc)
        bg = {'GREY': (0.22, 0.23, 0.25), 'DARK': (0.03, 0.03, 0.035), 'WHITE': (0.85, 0.85, 0.86)}[self.look]
        # world
        w = bpy.data.worlds.get("MP Studio World") or bpy.data.worlds.new("MP Studio World")
        w.use_nodes = True
        b = w.node_tree.nodes.get("Background")
        b.inputs[0].default_value = (*[c * 0.9 for c in bg], 1)
        b.inputs[1].default_value = 0.6
        sc.world = w
        # lights: key, fill, rim around the parts; power grows with the area they cover
        k = size * size
        rim = 1.6 if self.look == 'DARK' else 1.0
        for name, d, lsize, power in (("Key", Vector((-1.2, -1.0, 1.3)), 0.9, 120),
                                      ("Fill", Vector((1.4, -1.0, 0.6)), 1.4, 45),
                                      ("Rim", Vector((0.3, 1.4, 1.1)), 0.7, 90 * rim)):
            ld = bpy.data.lights.new("MP " + name, 'AREA')
            ld.size = lsize * size
            ld.energy = power * k
            lo = bpy.data.objects.new("MP " + name, ld)
            coll.objects.link(lo)
            lo.location = center + d.normalized() * size * 1.8
            lo.rotation_euler = (center - lo.location).to_track_quat('-Z', 'Y').to_euler()
        if self.backdrop:
            me = bpy.data.meshes.new("MP Backdrop")
            bm = bmesh.new()
            r = size * 0.6
            W, D, H = size * 4, size * 3, size * 2.5
            prof = [(-D / 2, 0.0)]
            for i in range(1, 9):
                a = (math.pi / 2) * i / 8
                prof.append((D / 2 - r + math.sin(a) * r, r - math.cos(a) * r))
            prof.append((D / 2, H))
            rows = []
            for x in (-W / 2, W / 2):
                rows.append([bm.verts.new((x, y, z)) for y, z in prof])
            for i in range(len(prof) - 1):
                bm.faces.new((rows[0][i], rows[1][i], rows[1][i + 1], rows[0][i + 1]))
            for f in bm.faces:
                f.smooth = True
            bm.to_mesh(me)
            bm.free()
            bo = bpy.data.objects.new("MP Backdrop", me)
            coll.objects.link(bo)
            bo.location = (center.x, center.y + size * 0.4, floor_z - 0.0005 * size)
            m = bpy.data.materials.get("MP Backdrop " + self.look) or bpy.data.materials.new("MP Backdrop " + self.look)
            m.use_nodes = True
            pb = m.node_tree.nodes.get("Principled BSDF")
            pb.inputs["Base Color"].default_value = (*bg, 1)
            pb.inputs["Roughness"].default_value = 0.65
            me.materials.append(m)
        if self.camera:
            cd = bpy.data.cameras.new("MP Studio Camera")
            cd.lens = 70
            co = bpy.data.objects.new("MP Studio Camera", cd)
            coll.objects.link(co)
            co.location = center + Vector((1.0, -1.6, 0.75)).normalized() * size * 2.4
            co.rotation_euler = (center - co.location).to_track_quat('-Z', 'Y').to_euler()
            if sc.camera is not None:
                sc["modpro_studio_cam_prev"] = sc.camera.name
            sc.camera = co
            cd.dof.use_dof = True
            cd.dof.focus_distance = (center - co.location).length
            cd.dof.aperture_fstop = 8.0
        sc.view_settings.view_transform = 'AgX'
        if sc.render.engine == 'BLENDER_WORKBENCH':
            engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items]
            # EEVEE is BLENDER_EEVEE_NEXT in 4.2-4.5 and BLENDER_EEVEE again from 5.0
            sc.render.engine = next((e for e in ('BLENDER_EEVEE_NEXT', 'BLENDER_EEVEE') if e in engines), 'CYCLES')
        if context.space_data and getattr(context.space_data, "type", "") == 'VIEW_3D':
            context.space_data.shading.type = 'MATERIAL'
        self.report({'INFO'}, "Studio ready · F12 renders · click Studio Light › Remove to take it away")
        return {'FINISHED'}


classes = (MODPRO_OT_auto_uv, MODPRO_OT_uv_checker, MODPRO_OT_bake, MODPRO_OT_studio)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
