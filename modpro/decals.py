# Mako Mesh — Decals: click a face to place a decal on it
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Decals: click a face to put a decal on it.

The decal is a small grid that hugs the surface (Shrinkwrap, projected along its normal, a hair above the surface),
parented to the part so it follows it. While placing: wheel = size, Ctrl+wheel = spin, click again = another one,
right-click / Esc = done. Three procedural presets drawn with shader nodes (no image files): Panel Line, Vent
Grille, Warning Stripe. Or use your own image (Image preset).
"""

import math

import bmesh
import bpy
from bpy.props import EnumProperty, FloatProperty, StringProperty
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector

from .placement import _frame

PRESETS = [('PANEL_LINE', "Panel Line", "A recessed seam around a panel"),
           ('VENT_GRILLE', "Vent Grille", "A grille of slots in a frame"),
           ('WARNING_STRIPE', "Warning Stripe", "Yellow and black hazard stripes"),
           ('IMAGE', "Image", "Your own image (with alpha)")]
TAG = "modpro_decal"
GRID = 10                   # grid resolution: enough to hug curved surfaces
OFFSET = 0.002              # x size: how far above the surface


# ---------------------------------------------------------------------------
# Procedural materials
# ---------------------------------------------------------------------------

def _math(nt, op, a=None, b=None, loc=(0, 0), clamp=False):
    n = nt.nodes.new("ShaderNodeMath")
    n.operation = op
    n.location = loc
    n.use_clamp = clamp
    for i, v in enumerate((a, b)):
        if v is None:
            continue
        if isinstance(v, (int, float)):
            n.inputs[i].default_value = v
        else:
            nt.links.new(v, n.inputs[i])
    return n.outputs[0]


def _box(nt, u, v, half_u, half_v, x=0):
    """1 inside the centered box (half sizes in UV), else 0."""
    du = _math(nt, 'ABSOLUTE', _math(nt, 'SUBTRACT', u, 0.5, (x, 0)), loc=(x + 150, 0))
    dv = _math(nt, 'ABSOLUTE', _math(nt, 'SUBTRACT', v, 0.5, (x, -150)), loc=(x + 150, -150))
    iu = _math(nt, 'LESS_THAN', du, half_u, (x + 300, 0))
    iv = _math(nt, 'LESS_THAN', dv, half_v, (x + 300, -150))
    return _math(nt, 'MULTIPLY', iu, iv, (x + 450, -75))


def decal_material(preset, image_path=""):
    """A material for the preset (reused when it exists). Returns the material."""
    name = f"Mako Decal · {dict((k, n) for k, n, _d in PRESETS)[preset]}"
    if preset != 'IMAGE':
        mat = bpy.data.materials.get(name)
        if mat is not None and mat.get(TAG) == preset:
            return mat
    mat = bpy.data.materials.new(name)
    mat[TAG] = preset
    mat.use_nodes = True
    for attr, val in (("surface_render_method", 'DITHERED'), ("blend_method", 'HASHED')):
        try:
            setattr(mat, attr, val)
            break
        except (AttributeError, TypeError, ValueError):
            continue
    try:
        mat.use_backface_culling = True
    except AttributeError:
        pass
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (1400, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (1100, 0)
    nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    tc = nt.nodes.new("ShaderNodeTexCoord")
    tc.location = (-600, 0)
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    sep.location = (-400, 0)
    nt.links.new(tc.outputs["UV"], sep.inputs[0])
    u, v = sep.outputs[0], sep.outputs[1]
    bump = nt.nodes.new("ShaderNodeBump")
    bump.location = (850, -300)
    if "Distance" in bump.inputs:
        bump.inputs["Distance"].default_value = 0.002
    nt.links.new(bump.outputs[0], bsdf.inputs["Normal"])

    def color_mix(fac, a, b, loc):
        m = nt.nodes.new("ShaderNodeMix")
        m.data_type = 'RGBA'
        m.location = loc
        nt.links.new(fac, m.inputs[0])
        m.inputs[6].default_value = a
        m.inputs[7].default_value = b
        return m.outputs[2]

    if preset == 'PANEL_LINE':
        # a thin square ring: |max(|u-.5|,|v-.5|) - 0.42| < 0.02
        du = _math(nt, 'ABSOLUTE', _math(nt, 'SUBTRACT', u, 0.5))
        dv = _math(nt, 'ABSOLUTE', _math(nt, 'SUBTRACT', v, 0.5))
        m = _math(nt, 'MAXIMUM', du, dv, (0, -300))
        ring = _math(nt, 'LESS_THAN', _math(nt, 'ABSOLUTE', _math(nt, 'SUBTRACT', m, 0.42, (150, -300)),
                                            loc=(300, -300)), 0.02, (450, -300))
        bsdf.inputs["Base Color"].default_value = (0.015, 0.015, 0.018, 1)
        bsdf.inputs["Roughness"].default_value = 0.85
        nt.links.new(ring, bsdf.inputs["Alpha"])
        nt.links.new(_math(nt, 'SUBTRACT', 1.0, ring, (650, -300)), bump.inputs["Height"])
    elif preset == 'VENT_GRILLE':
        frame = _box(nt, u, v, 0.46, 0.46)
        rows = _math(nt, 'FRACT', _math(nt, 'MULTIPLY', v, 7.0, (0, -400)), loc=(150, -400))
        slot_v = _math(nt, 'LESS_THAN', _math(nt, 'ABSOLUTE', _math(nt, 'SUBTRACT', rows, 0.5, (300, -400)),
                                              loc=(450, -400)), 0.28, (600, -400))
        inner = _box(nt, u, v, 0.38, 0.40, x=0)
        slots = _math(nt, 'MULTIPLY', slot_v, inner, (750, -400))
        bsdf.inputs["Metallic"].default_value = 0.9
        bsdf.inputs["Roughness"].default_value = 0.45
        nt.links.new(color_mix(slots, (0.32, 0.33, 0.35, 1), (0.01, 0.01, 0.012, 1), (850, 100)),
                     bsdf.inputs["Base Color"])
        nt.links.new(frame, bsdf.inputs["Alpha"])
        nt.links.new(_math(nt, 'SUBTRACT', 1.0, slots, (900, -500)), bump.inputs["Height"])
    elif preset == 'WARNING_STRIPE':
        band = _box(nt, u, v, 0.5, 0.18)
        diag = _math(nt, 'FRACT', _math(nt, 'MULTIPLY', _math(nt, 'ADD', u, v, (0, -500)), 6.0, (150, -500)),
                     loc=(300, -500))
        stripe = _math(nt, 'LESS_THAN', diag, 0.5, (450, -500))
        bsdf.inputs["Roughness"].default_value = 0.55
        nt.links.new(color_mix(stripe, (0.012, 0.012, 0.012, 1), (0.95, 0.62, 0.02, 1), (850, 100)),
                     bsdf.inputs["Base Color"])
        nt.links.new(band, bsdf.inputs["Alpha"])
        bump.inputs["Strength"].default_value = 0.0
    else:   # IMAGE
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.location = (-200, 300)
        tex.extension = 'CLIP'
        nt.links.new(tc.outputs["UV"], tex.inputs[0])
        if image_path:
            try:
                tex.image = bpy.data.images.load(image_path, check_existing=True)
            except RuntimeError:
                pass
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
        bump.inputs["Strength"].default_value = 0.0
    return mat


# ---------------------------------------------------------------------------
# Decal objects
# ---------------------------------------------------------------------------

def _grid_mesh(name):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=GRID, y_segments=GRID, size=0.5, calc_uvs=True)
    bm.to_mesh(me)
    bm.free()
    if not me.uv_layers:
        me.uv_layers.new(name="UVMap")
    return me


def make_decal(context, target, loc, normal, preset='PANEL_LINE', size=0.2, angle=0.0, x_hint=None,
               image_path=""):
    """A decal of `size` (world) centered on loc, facing normal, hugging target. Returns the object."""
    me = _grid_mesh(f"Decal_{preset.title()}")
    me.materials.append(decal_material(preset, image_path))
    ob = bpy.data.objects.new(f"Decal_{preset.title().replace('_', '')}", me)
    context.collection.objects.link(ob)
    x_hint = x_hint if x_hint is not None else Vector((1, 0, 0))
    r = _frame(Vector(normal), Vector(x_hint)).to_4x4() @ Matrix.Rotation(angle, 4, 'Z')
    ob.matrix_world = Matrix.Translation(Vector(loc)) @ r @ Matrix.Diagonal((size, size, size, 1.0))
    ob[TAG] = preset
    ob.display_type = 'TEXTURED'
    ob.visible_shadow = False
    try:
        ob.hide_probe_volume = True
    except AttributeError:
        pass
    sw = ob.modifiers.new("Decal Conform", 'SHRINKWRAP')
    sw.target = target
    sw.wrap_method = 'PROJECT'
    sw.use_project_z = True
    sw.use_negative_direction = True
    sw.use_positive_direction = True
    sw.wrap_mode = 'ABOVE_SURFACE'
    sw.offset = OFFSET
    if target is not None:
        ob.parent = target
        ob.matrix_parent_inverse = target.matrix_world.inverted()
    return ob


def resize(ob, factor):
    ob.scale = ob.scale * factor
    return ob.scale.x


def spin(ob, angle):
    ob.matrix_basis = ob.matrix_basis @ Matrix.Rotation(angle, 4, 'Z')   # around its own normal


def ray_scene(context, origin, direction):
    """First non-decal mesh hit: (object, location, normal) or None."""
    dg = context.evaluated_depsgraph_get()
    o = origin
    for _ in range(16):
        ok, loc, nor, _i, ob, _m = context.scene.ray_cast(dg, o, direction)
        if not ok:
            return None
        if ob is not None and TAG not in ob and ob.type == 'MESH':
            return ob, loc, nor
        o = loc + direction * 1e-4
    return None


class MODPRO_OT_decal_place(bpy.types.Operator):
    """Decals: click a face to put a decal on it · wheel = size · Ctrl+wheel = spin · right-click / Esc = done"""
    bl_idname = "modpro.decal_place"
    bl_label = "Place Decal"
    bl_options = {'REGISTER', 'UNDO'}

    preset: EnumProperty(name="Decal", items=PRESETS, default='PANEL_LINE')
    size: FloatProperty(name="Size", default=0.0, min=0.0, subtype='DISTANCE',
                        description="0 = automatic (a fifth of the part)")
    image_path: StringProperty(name="Image", subtype='FILE_PATH', default="")

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        self.current = None
        self.placed = 0
        self.angle = 0.0
        self.scale = 1.0
        context.window.cursor_modal_set('CROSSHAIR')
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(f"Decal ({self.preset.replace('_', ' ').title()}) · click a face · "
                                          "wheel: size · Ctrl+wheel: spin · right-click / Esc: done")
        return {'RUNNING_MODAL'}

    def _end(self, context):
        context.window.cursor_modal_restore()
        context.workspace.status_text_set(None)

    def modal(self, context, event):
        if event.type in {'RIGHTMOUSE', 'ESC'} and event.value == 'PRESS':
            self._end(context)
            return {'FINISHED'} if self.placed else {'CANCELLED'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and self.current is not None:
            up = event.type == 'WHEELUPMOUSE'
            if event.ctrl:
                a = math.radians(15 if up else -15)
                spin(self.current, a)
                self.angle += a
            else:
                f = 1.1 if up else 1 / 1.1
                resize(self.current, f)
                self.scale *= f
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            rg, rv = context.region, context.region_data
            mouse = (event.mouse_region_x, event.mouse_region_y)
            o = view3d_utils.region_2d_to_origin_3d(rg, rv, mouse)
            d = view3d_utils.region_2d_to_vector_3d(rg, rv, mouse)
            hit = ray_scene(context, o, d)
            if hit is None:
                return {'RUNNING_MODAL'}
            ob, loc, nor = hit
            size = self.size or max(max(ob.dimensions), 1e-3) * 0.2
            x_hint = rv.view_rotation @ Vector((1, 0, 0))
            self.current = make_decal(context, ob, loc, nor, self.preset, size * self.scale, self.angle, x_hint,
                                      bpy.path.abspath(self.image_path) if self.image_path else "")
            self.placed += 1
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}


classes = (MODPRO_OT_decal_place,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
