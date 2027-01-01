# Mako Mesh — Stencil Library: every stencil with its picture, by family; a click puts it under the mouse
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Stencil Library (Hard S): a popup with the pictures of one family at a time. Picking a stencil starts Detail Stamp
with it, or changes the shape of the Detail Stamp that is already running (Tab opens the library from there)."""
import bpy
from bpy.props import EnumProperty, StringProperty

from . import detailstamp as DT
from . import patternfill as PF

COLUMNS = 7
_fams = []


def families():
    """[(family, its shapes)] in catalog order."""
    out = {}
    for k in PF.KEYS_:
        out.setdefault(PF.CATALOG[k][2], []).append(k)
    return list(out.items())


def _family_items(self, context):
    if not _fams:
        _fams[:] = [(f.upper(), f"{f}  {len(ks)}", f"{len(ks)} shapes", i) for i, (f, ks) in enumerate(families())]
    return _fams


class MODPRO_OT_stencil_pick(bpy.types.Operator):
    """Put this stencil under the mouse"""
    bl_idname = "modpro.stencil_pick"
    bl_label = "Use Stencil"
    bl_options = {'INTERNAL'}

    key: StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        c = PF.CATALOG.get(props.key)
        return c[1] if c else "Put this stencil under the mouse"

    def execute(self, context):
        if self.key not in PF.CATALOG:
            return {'CANCELLED'}
        if DT.running():
            DT.change_to(self.key)
            return {'FINISHED'}
        win, area = context.window, context.area
        region = next((r for r in area.regions if r.type == 'WINDOW'), None) if area and area.type == 'VIEW_3D' else None
        if region is None:
            return {'CANCELLED'}
        key = self.key

        def start():            # after the popup is gone, so that the tool belongs to the viewport
            try:
                with bpy.context.temp_override(window=win, area=area, region=region):
                    if bpy.ops.modpro.detail_stamp.poll():
                        bpy.ops.modpro.detail_stamp('INVOKE_DEFAULT', pattern=key)
            except (ReferenceError, RuntimeError, TypeError) as e:
                print("Mako Mesh: Stencil Library:", e)
        bpy.app.timers.register(start, first_interval=0.01)
        return {'FINISHED'}


class MODPRO_OT_stencil_library(bpy.types.Operator):
    """All the stencils with their pictures: click one and place it on the part"""
    bl_idname = "modpro.stencil_library"
    bl_label = "Stencil Library"
    bl_options = {'INTERNAL'}

    family: EnumProperty(name="Family", items=_family_items)

    @classmethod
    def poll(cls, context):
        return DT.MODPRO_OT_detail_stamp.poll(context)

    def invoke(self, context, event):
        now = DT.shape_now()
        if now in PF.CATALOG:
            self.family = PF.CATALOG[now][2].upper()
        return context.window_manager.invoke_popup(self, width=COLUMNS * 104)

    def execute(self, context):
        return {'FINISHED'}

    def draw(self, context):
        from .icons import icon
        lay = self.layout
        lay.label(text=f"Stencil Library  ·  {len(PF.KEYS_)} shapes")
        tabs = lay.grid_flow(row_major=True, columns=COLUMNS, even_columns=True, align=True)
        for f, _name, _tip, _i in _family_items(self, context):
            tabs.prop_enum(self, "family", f)
        lay.separator()
        grid = lay.grid_flow(row_major=True, columns=COLUMNS, even_columns=True, even_rows=True)
        for f, ks in families():
            if f.upper() == self.family:
                for k in ks:
                    col = grid.column(align=True)
                    col.template_icon(icon_value=icon("pat_" + k.lower()), scale=4.2)
                    col.operator("modpro.stencil_pick", text=PF.CATALOG[k][0]).key = k


_classes = (MODPRO_OT_stencil_pick, MODPRO_OT_stencil_library)


def register():
    for c in _classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
