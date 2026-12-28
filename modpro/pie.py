# Mako Mesh — Pie menu (Shift+Alt+A)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako pie menu: Shift + Alt + A in the 3D viewport."""

import bpy

from .icons import icon

addon_keymaps = []


class VIEW3D_MT_modpro_pie(bpy.types.Menu):
    bl_label = "Mako"
    bl_idname = "VIEW3D_MT_modpro_pie"

    def draw(self, context):
        pie = self.layout.menu_pie()
        # pie order: left, right, bottom, top, top-left, top-right, bottom-left, bottom-right
        pie.operator("modpro.add", text="Cube", icon_value=icon("cube")).kind = 'CUBE'
        pie.operator("modpro.add", text="Cylinder", icon_value=icon("cylinder")).kind = 'CYLINDER'

        col = pie.column(align=True)
        col.scale_y = 1.2
        col.label(text="Cut", icon_value=icon("sec_cortes"))
        for kind, text, ic in (('CUBE', "Box", "cut_box"), ('CYLINDER', "Cylinder", "cut_cyl"),
                               ('SLOT', "Slot", "cut_slot")):
            col.operator("modpro.add_cutter", text=text, icon_value=icon(ic)).kind = kind

        pie.operator("modpro.add", text="Sphere", icon_value=icon("sphere")).kind = 'SPHERE'
        pie.operator("modpro.add", text="Torus", icon_value=icon("torus")).kind = 'TORUS'
        pie.operator("modpro.add", text="Spring", icon_value=icon("spring")).kind = 'SPRING'

        col = pie.column(align=True)
        col.scale_y = 1.2
        col.label(text="Details", icon_value=icon("sec_criar"))
        for kind, text, ic in (('BOLT', "Bolt", "bolt"), ('NUT', "Nut", "nut"),
                               ('RIVET', "Rivet", "rivet"), ('VENT', "Vent", "vent"), ('SLOT', "Slot", "slot")):
            col.operator("modpro.add", text=text, icon_value=icon(ic)).kind = kind

        col = pie.column(align=True)
        col.scale_y = 1.2
        col.label(text="Finish", icon_value=icon("sec_acabamento"))
        col.operator("modpro.finish", text="Hard-Surface", icon_value=icon("finish"))
        row = col.row(align=True)
        for a in "XYZ":
            row.operator("modpro.mirror", text=a, icon_value=icon(f"mirror_{a.lower()}")).axis = a


def register():
    bpy.utils.register_class(VIEW3D_MT_modpro_pie)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type='VIEW_3D')
        kmi = km.keymap_items.new("wm.call_menu_pie", 'A', 'PRESS', shift=True, alt=True)
        kmi.properties.name = VIEW3D_MT_modpro_pie.bl_idname
        addon_keymaps.append((km, kmi))


def unregister():
    for km, kmi in addon_keymaps:
        km.keymap_items.remove(kmi)
    addon_keymaps.clear()
    bpy.utils.unregister_class(VIEW3D_MT_modpro_pie)
