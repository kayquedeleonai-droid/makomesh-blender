# Mako Mesh — Viewport look presets: Clay with cavity, Glossy, Curvature
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Look presets for the viewport (ViewportIt-like): Clay with cavity, Glossy, Curvature.

One operator cycles Your shading → Clay → Glossy → Curvature → back to your shading. Your own shading is saved on the
scene the first time you leave it, so "back" always returns exactly what you had.
"""

import json

import bpy
from bpy.props import EnumProperty

PROPS = ("type", "light", "studio_light", "color_type", "single_color", "show_cavity", "cavity_type",
         "cavity_ridge_factor", "cavity_valley_factor", "curvature_ridge_factor", "curvature_valley_factor",
         "show_specular_highlight", "show_object_outline", "show_xray", "show_shadows", "background_type")

LOOKS = {
    'CLAY': {"type": 'SOLID', "light": 'MATCAP', "studio_light": "clay_studio.exr", "show_cavity": True,
             "cavity_type": 'BOTH', "cavity_ridge_factor": 1.0, "cavity_valley_factor": 1.5,
             "curvature_ridge_factor": 0.6, "curvature_valley_factor": 0.8, "show_xray": False,
             "show_object_outline": True},
    'GLOSSY': {"type": 'SOLID', "light": 'MATCAP', "studio_light": "metal_carpaint.exr", "show_cavity": False,
               "show_xray": False, "show_object_outline": True},
    'CURVATURE': {"type": 'SOLID', "light": 'STUDIO', "color_type": 'SINGLE', "single_color": (0.55, 0.55, 0.55),
                  "show_cavity": True, "cavity_type": 'SCREEN', "curvature_ridge_factor": 2.0,
                  "curvature_valley_factor": 2.0, "show_specular_highlight": False, "show_xray": False,
                  "show_object_outline": True},
}
ORDER = ['USER', 'CLAY', 'GLOSSY', 'CURVATURE']
NAMES = {'USER': "Your shading", 'CLAY': "Clay + cavity", 'GLOSSY': "Glossy", 'CURVATURE': "Curvature"}


def shadings(context):
    """Every 3D view shading of the current screen (or the scene's, with no screen: background / scripts)."""
    out = []
    scr = getattr(context, "screen", None)
    if scr is not None:
        for a in scr.areas:
            if a.type == 'VIEW_3D':
                for sp in a.spaces:
                    if sp.type == 'VIEW_3D':
                        out.append(sp.shading)
    if not out:
        out.append(context.scene.display.shading)
    return out


def _get(sh):
    d = {}
    for p in PROPS:
        try:
            v = getattr(sh, p)
        except AttributeError:
            continue
        d[p] = list(v) if hasattr(v, "__len__") and not isinstance(v, str) else v
    return d


def _set(sh, values):
    for p in PROPS:                     # light before studio_light: the matcap list depends on it
        if p not in values:
            continue
        try:
            setattr(sh, p, values[p])
        except (TypeError, ValueError, AttributeError):
            pass


def current(context):
    return context.scene.get("modpro_look", 'USER')


def set_look(context, look):
    scn = context.scene
    shs = shadings(context)
    if look == current(context):
        return look
    if current(context) == 'USER':
        scn["modpro_look_prev"] = json.dumps([_get(sh) for sh in shs])
    if look == 'USER':
        try:
            prev = json.loads(scn.get("modpro_look_prev", "[]"))
        except ValueError:
            prev = []
        for i, sh in enumerate(shs):
            if prev:
                _set(sh, prev[min(i, len(prev) - 1)])
        scn["modpro_look"] = 'USER'
        return look
    for sh in shs:
        _set(sh, LOOKS[look])
    scn["modpro_look"] = look
    return look


class MODPRO_OT_look_cycle(bpy.types.Operator):
    """Cycle the viewport look: Clay with cavity → Glossy → Curvature → back to your own shading"""
    bl_idname = "modpro.look_cycle"
    bl_label = "Look"
    bl_options = {'REGISTER'}

    look: EnumProperty(name="Look", default='NEXT', items=[
        ('NEXT', "Next", "The next look in the cycle"), ('USER', "Your Shading", "Back to the shading you had"),
        ('CLAY', "Clay", "Clay MatCap with cavity: makes the forms easy to read"),
        ('GLOSSY', "Glossy", "Glossy MatCap: shows surface flow and pinching"),
        ('CURVATURE', "Curvature", "Gray with strong curvature: shows edges and bevels")])

    @classmethod
    def description(cls, context, props):
        return {'NEXT': cls.__doc__, 'USER': "Back to the shading you had before the looks"}.get(
            props.look, f"Viewport look: {NAMES.get(props.look, '')}")

    def execute(self, context):
        look = self.look
        if look == 'NEXT':
            i = ORDER.index(current(context)) if current(context) in ORDER else 0
            look = ORDER[(i + 1) % len(ORDER)]
        set_look(context, look)
        self.report({'INFO'}, f"Look: {NAMES[look]}")
        return {'FINISHED'}


classes = (MODPRO_OT_look_cycle,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
