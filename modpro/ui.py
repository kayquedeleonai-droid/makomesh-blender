# Mako Mesh — Sidebar panels (N > Mako tab)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako interface (sidebar N > Mako tab).

Sections numbered in build order, each with its colour:
1 Create  2 Curves  3 Origin  4 Edit  5 Symmetry  6 Cuts  7 Deform
8 Finish  9 Sculpt  10 Display
"""

import bpy

from . import sim_fire

from .props import MESH_KINDS
from .hs_tools import CUTTERS, DEFORMS, find_mirror, cutters_of, CUTTER_TAG
from .sculpt import BRUSHES, paint_settings
from .icons import icon
from . import tweak as tw

CATEGORY = "Mako"

MESH_BUTTONS = [('CUBE', "Cube", "cube"), ('CYLINDER', "Cylinder", "cylinder"), ('SPHERE', "Sphere", "sphere"),
                ('PLANE', "Plane", "plane"), ('TORUS', "Torus", "torus"), ('SPRING', "Spring", "spring")]
DETAIL_BUTTONS = [('BOLT', "Bolt", "bolt"), ('NUT', "Nut", "nut"), ('RIVET', "Rivet", "rivet"),
                  ('VENT', "Vent", "vent"), ('SLOT', "Slot", "slot")]
CURVE_BUTTONS = [('C_RECT', "Rectangle", "c_rect"), ('C_CIRCLE', "Circle", "c_circle"),
                 ('C_POLY', "Polygon", "c_poly"), ('C_LINE', "Line", "c_line")]
EDIT_TOOLS = [
    ("modpro.extrude", "Extrude", "extrude", {}),
    ("modpro.inset", "Inset", "inset", {}),
    ("modpro.bevel", "Bevel", "bevel", {}),
    ("modpro.bridge", "Bridge", "bridge", {}),             # one Bridge (a History step), Quick Bridge included
    ("modpro.step", "Grid Fill", "gridfill", {"op": 'GRID_FILL'}),
    ("modpro.step", "Fill", "fill", {"op": 'FILL'}),
    ("modpro.step", "Subdivide", "subdivide", {"op": 'SUBDIVIDE'}),
    ("modpro.step", "Smooth Subdivide", "sm_smooth", {"op": 'SMOOTH_SUB'}),
    ("modpro.step", "Merge at Center", "merge", {"op": 'MERGE'}),
    ("modpro.spin", "Spin", "spin", {}),
    ("modpro.bend_face", "Bend Face", "bend_face", {}),
    ("modpro.modal_seam", "Modal Seam", "modal_seam", {}),
    ("modpro.edge_cutter", "Edge Cutter", "edge_cutter", {}),
]
CUTTER_ICONS = {'CUBE': "cut_box", 'CYLINDER': "cut_cyl", 'SLOT': "cut_slot", 'SPHERE': "cut_sphere"}
DEFORM_ICONS = {'BEND': "bend", 'TAPER': "taper", 'TWIST': "twist", 'STRETCH': "stretch"}
MOD_ICONS = {'BEVEL': "mod_bevel", 'SUBSURF': "mod_subsurf", 'SOLIDIFY': "mod_solidify", 'MIRROR': "mod_mirror",
             'ARRAY': "mod_array", 'BOOLEAN': "mod_boolean", 'WEIGHTED_NORMAL': "mod_normals"}
BRUSH_ICONS = {"Grab": "b_grab", "Elastic Grab": "b_elastic", "Smooth": "b_smooth", "Inflate/Deflate": "b_inflate",
               "Flatten/Contrast": "b_flatten", "Trim": "b_trim", "Scrape Multiplane": "b_quina",
               "Crease Sharp": "b_crease", "Clay Strips": "b_clay", "Draw Sharp": "b_draw",
               "Pinch/Magnify": "b_pinch", "Snake Hook": "b_snake"}


def big_grid(layout, columns=3, scale=1.5):
    g = layout.grid_flow(row_major=True, columns=columns, even_columns=True, even_rows=True, align=True)
    g.scale_y = scale
    return g


def op(layout, idname, text, ic, **props):
    b = layout.operator(idname, text=text, icon_value=icon(ic))
    for k, v in props.items():
        setattr(b, k, v)
    return b


def subtitle(layout, text, ic):
    row = layout.row()
    row.label(text=text, icon_value=icon(ic))
    return row


def _mesh_obj(context):
    o = context.active_object
    return o is not None and o.type == 'MESH'


class ModProPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_parent_id = "VIEW3D_PT_modpro"
    bl_options = {'DEFAULT_CLOSED'}   # everything starts compact: open what you need
    section = ""

    def draw_header(self, context):
        self.layout.label(text="", icon_value=icon("sec_" + self.section))


class VIEW3D_PT_modpro(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CATEGORY
    bl_label = "Mako"
    bl_idname = "VIEW3D_PT_modpro"

    def draw_header(self, context):
        self.layout.label(icon='TOOL_SETTINGS')

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.modpro_ui
        from .icons import SECTIONS
        if ui.focus in SECTIONS and ui.panel_show:
            # "More settings ›" from a card of the Mako panel: that section's settings live here
            row = layout.row(align=True)
            row.label(text=f"{SECTIONS[ui.focus][1]} settings", icon_value=icon("sec_" + ui.focus))
            row.operator("modpro.focus_section", text="", icon='X').section = ui.focus
            layout.label(text="Close the sidebar (N) to go back to the Mako panel", icon='INFO')
            return
        if ui.use_classic_sidebar:
            self._classic(context, layout, ui)
            return
        # clicking the Mako tab goes straight to the Mako panel (no menu in between)
        from . import panel as P
        P.jump_from_sidebar()
        layout.label(text="Opening the Mako panel…", icon='WINDOW')

    def _classic(self, context, layout, ui):
        obj = context.active_object
        col = layout.column(align=True)
        if obj is None:
            col.label(text="No active object", icon='INFO')
        else:
            row = col.row(align=True)
            row.label(text=obj.name, icon='OUTLINER_OB_CURVE' if obj.type == 'CURVE' else 'OUTLINER_OB_MESH')
            if obj.get(CUTTER_TAG) is not None:
                row.label(text="Cutter", icon_value=icon("cut_box"))
            elif obj.modpro.kind != 'NONE':
                row.label(text="Procedural" if obj.modpro.live else "Finalized",
                          icon_value=icon("proc" if obj.modpro.live else "finalize"))
        # section tabs: click = show only that section, click again = all
        from .icons import SECTIONS
        from . import library as LIB
        from .panel import section_order
        order = section_order()
        tabs = layout.column(align=True)
        tabs.scale_y = 1.35
        for start in range(0, len(order), 8):
            row = tabs.row(align=True)
            for key, (_n, title, _c) in order[start:start + 8]:
                row.operator("modpro.focus_section", text="", icon_value=icon("sec_" + key),
                             depress=ui.focus == key, emboss=True).section = key
            for _pad in range(8 - len(order[start:start + 8])):
                row.label(text="")
        if ui.focus:
            row = layout.row(align=True)
            row.label(text=SECTIONS[ui.focus][1], icon_value=icon("sec_" + ui.focus))
            row.operator("modpro.focus_section", text="Show All", icon='HIDE_OFF').section = ui.focus
        # search + balloon toggle on one line
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator("modpro.tool_search", text="Search tools", icon_value=icon("search")).mode = 'RUN'
        row.prop(ui, "hud_enabled", text="", toggle=True, icon='WINDOW')
        row.operator("modpro.hud_reset", text="", icon='PIVOT_BOUNDBOX')
        # favourites: up to 8 icons, "+" adds through the search, Ctrl+click removes
        favs = LIB.favourites(context)
        row = layout.row(align=True)
        row.scale_y = 1.3
        for i, e in enumerate(favs):
            if e is None:
                row.label(text="", icon='BLANK1')         # an empty slot keeps its place (key i + 1)
                continue
            sub = row.row(align=True)
            sub.active = not LIB.is_ghost(e)              # a tool not in this version: dimmed, in its slot
            sub.operator("modpro.fav_run", text="", icon_value=icon(e[3]) or icon("fav_add")).index = i
        if len(favs) < 8 or None in favs:
            row.operator("modpro.tool_search", text="" if favs else "Favorites  +",
                         icon_value=icon("fav_add")).mode = 'FAV'


# 1 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_create(ModProPanel, bpy.types.Panel):
    bl_label = "Create"
    section = "criar"

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.modpro_ui
        if context.mode == 'EDIT_MESH':
            box = layout.box()
            box.label(text="Spawns on the selection, facing out", icon='SNAP_FACE_CENTER')
            box.prop(ui, "fit", slider=True)
        from . import library as LIB
        g = big_grid(layout, 3)
        for kind, text, ic in MESH_BUTTONS:
            if kind != 'SPRING':                # Spring is one of the Parts
                op(g, "modpro.add", text, ic, kind=kind)
        # Parts: one home, with the Library's M sizes and bolt
        # variations (right-click a part in the A2 panel, or Adjust Last Operation)
        subtitle(layout, "Parts", "bolt")
        g = big_grid(layout, 3, 1.3)
        for key, text, ic in LIB.CREATE_PARTS:
            op(g, "modpro.lib_part", text, ic, **LIB.create_part_props(key))
        row = layout.row(align=True)
        row.prop(ui, "lib_m_size", text="")
        row.prop(ui, "lib_bolt_head", text="")
        row.prop(ui, "lib_bolt_shaft", toggle=True)
        subtitle(layout, "Draw Shape (on a surface or the ground)", "draw_shape")
        g = big_grid(layout, 4, 1.3)
        for kind, text, ic in (('POLY', "Polygon", "draw_shape"), ('RECT', "Rectangle", "shape_rect"),
                               ('CIRCLE', "Circle", "shape_circle"), ('NGON', "NGon", "shape_ngon"),
                               ('ELLIPSE', "Ellipse", "shape_ellipse"), ('STAR', "Star", "shape_star"),
                               ('FREEHAND', "Freehand", "shape_free"), ('TEXT', "Text", "shape_text")):
            op(g, "modpro.draw_shape", text, ic, mode=kind, action='SOLID', output='MESH')
        # Donut, Egg and Draw Cut left the panel (Cuts › Draw Cutter cuts; old favorites still run them)
        subtitle(layout, "Model like clay (SDF)", "sdf_blend")
        g = big_grid(layout, 3, 1.3)
        op(g, "modpro.sdf_blend", "SDF Blend", "sdf_blend")
        op(g, "modpro.sdf_part", "Carve Part", "sdf_sub", action='SUBTRACT')
        op(g, "modpro.sdf_apply", "Apply Blend", "sdf_apply")
        op(g, "modpro.sdf_bake", "Bake to Quads", "quads")
        from . import sdf as SDF
        if not SDF.draw_settings(layout, context.active_object):
            layout.label(text="Select parts and SDF Blend: they melt into one form", icon='INFO')
        subtitle(layout, "Splines (editable curves)", "spline_edit")
        g = big_grid(layout, 4, 1.3)
        for kind, text, ic in (('LINE', "Line", "shape_line"), ('ARC', "Arc", "shape_arc"),
                               ('HELIX', "Helix", "shape_helix"), ('RECT', "Rectangle", "shape_rect"),
                               ('CIRCLE', "Circle", "shape_circle"), ('ELLIPSE', "Ellipse", "shape_ellipse"),
                               ('STAR', "Star", "shape_star"), ('FREEHAND', "Freehand", "shape_free")):
            op(g, "modpro.draw_shape", text, ic, mode=kind, action='SOLID', output='CURVE')
        if context.mode == 'EDIT_CURVE':
            row = layout.row(align=True)
            for vt, text in (('CORNER', "Corner"), ('SMOOTH', "Smooth"), ('BEZIER', "Bezier"),
                             ('BEZIER_CORNER', "Bez. Corner")):
                row.operator("modpro.spline_vertex", text=text).vtype = vt
        obj = context.active_object
        if obj is not None and obj.type in {'MESH', 'CURVE', 'FONT'} and obj.modpro_shape.is_shape:
            sh = obj.modpro_shape
            col = layout.box().column(align=True)
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(sh, "kind")
            k = sh.kind
            if k in {'RECT', 'ELLIPSE'}:
                col.prop(sh, "width")
                col.prop(sh, "height")
            if k in {'CIRCLE', 'NGON', 'STAR', 'DONUT', 'EGG', 'ARC', 'HELIX', 'TEXT'}:
                col.prop(sh, "radius", text="Size" if k == 'TEXT' else "Radius")
            if k in {'CIRCLE', 'NGON', 'ELLIPSE', 'DONUT', 'EGG', 'ARC', 'HELIX'}:
                col.prop(sh, "sides", text={"HELIX": "Points per Turn", "NGON": "Sides"}.get(k, "Segments"))
            if k in {'POLY', 'RECT', 'NGON', 'STAR', 'LINE'}:
                col.prop(sh, "edge_cuts")
            if k == 'FREEHAND':
                col.prop(sh, "resample")
            if k in {'ARC', 'LINE'}:
                col.prop(sh, "closed")
            if k == 'STAR':
                col.prop(sh, "sides", text="Points")
            if k in {'STAR', 'DONUT', 'EGG'}:
                col.prop(sh, "inner", text={"STAR": "Inner Radius", "DONUT": "Hole", "EGG": "Pointed"}[k])
            if k == 'ARC' and not sh.closed:
                col.prop(sh, "angle_from")
                col.prop(sh, "sweep")
            if k == 'HELIX':
                col.prop(sh, "turns")
                col.prop(sh, "helix_height")
            if k == 'TEXT':
                col.prop(sh, "text")
            if obj.type == 'MESH' or (obj.type == 'FONT' and not obj.get("modpro_text_curve")):
                col.separator()
                col.prop(sh, "depth")
                if obj.type == 'MESH':
                    col.prop(sh, "direction")
                    col.prop(sh, "offset")
                    col.prop(sh, "height_cuts")
                    col.prop(sh, "subdiv")
                    col.prop(sh, "caps")
            if k in {'POLY', 'RECT', 'NGON', 'STAR'}:
                col.separator()
                col.prop(sh, "corner", text="Round All Corners")
                sub = col.column(align=True)
                sub.prop(sh, "corner_segments")
                sub.prop(sh, "corner_g2")
                if k == 'POLY' and len(sh.points) <= 24:
                    box = layout.box()
                    box.label(text="Each Corner", icon_value=icon("shape_ngon"))
                    g = box.grid_flow(columns=2, even_columns=True, align=True)
                    for i, pt in enumerate(sh.points):
                        g.prop(pt, "radius", text=f"{i + 1}")
            if k in {'POLY', 'LINE', 'FREEHAND', 'RECT', 'NGON', 'STAR'}:
                layout.operator("modpro.shape_edit", icon_value=icon("draw_shape")).index = -1
            if obj.type == 'CURVE':
                layout.operator("modpro.edit_spline", icon_value=icon("spline_edit"))
            # Finalize Shape left the panel: History › Delete History / Bake up to Here makes it a plain mesh


class VIEW3D_PT_modpro_params(ModProPanel, bpy.types.Panel):
    bl_label = "Part Parameters"
    section = "criar"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.modpro.kind != 'NONE' and o.get(CUTTER_TAG) is None or (
            o and o.get(CUTTER_TAG) is not None and o.modpro.kind != 'NONE')

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        s = obj.modpro
        k = s.kind
        if not s.live:
            box = layout.box()
            box.label(text="Finalized part (editable by hand)", icon_value=icon("finalize"))
            box.prop(s, "live", text="Make Procedural Again", toggle=True, icon_value=icon("proc"))
            box.label(text="This rebuilds the shape and erases manual edits", icon='ERROR')
            return
        if obj.mode != 'OBJECT':
            layout.label(text="Leave Edit Mode to adjust", icon='INFO')
            return
        layout.use_property_split = True
        layout.use_property_decorate = False

        def section(text, ic):
            b = layout.box()
            b.label(text=text, icon_value=icon(ic))
            return b.column(align=True)

        P = lambda c, *names: [c.prop(s, n) for n in names]
        if k == 'CUBE':
            c = section("Size", "cube")
            c.prop(s, "size_x", text="X"); c.prop(s, "size_y", text="Y"); c.prop(s, "size_z", text="Z")
            c = section("Segments", "subdivide")
            c.prop(s, "seg_x", text="X"); c.prop(s, "seg_y", text="Y"); c.prop(s, "seg_z", text="Z")
        elif k == 'PLANE':
            c = section("Size", "plane")
            c.prop(s, "size_x", text="X"); c.prop(s, "size_y", text="Y")
            c = section("Segments", "subdivide")
            c.prop(s, "seg_x", text="X"); c.prop(s, "seg_y", text="Y")
        elif k == 'CYLINDER':
            c = section("Shape", "cylinder")
            c.prop(s, "radius", text="Base Radius"); P(c, "radius_top", "height")
            c = section("Segments", "subdivide")
            c.prop(s, "segments", text="Around"); c.prop(s, "seg_height", text="Along Height"); P(c, "cap_fill")
        elif k == 'SPHERE':
            c = section("Shape", "sphere"); P(c, "radius")
            c = section("Segments", "subdivide")
            c.prop(s, "segments", text="Around"); P(c, "rings")
        elif k == 'TORUS':
            c = section("Shape", "torus")
            c.prop(s, "radius", text="Major Radius"); c.prop(s, "minor_radius", text="Thickness")
            c = section("Segments", "subdivide")
            c.prop(s, "segments", text="Ring"); c.prop(s, "minor_segments", text="Section")
        elif k == 'MONKEY':
            c = section("Shape", "monkey")
            c.prop(s, "size_x", text="Width")
        elif k == 'SPRING':
            c = section("Shape", "spring")
            c.prop(s, "radius", text="Coil Radius"); c.prop(s, "minor_radius", text="Wire Thickness")
            P(c, "turns", "height")
            c = section("Segments", "subdivide")
            c.prop(s, "segments", text="Per Turn"); c.prop(s, "minor_segments", text="Wire"); P(c, "caps")
        elif k == 'SLOT':
            c = section("Shape", "slot")
            c.prop(s, "size_x", text="Length"); c.prop(s, "size_y", text="Width"); P(c, "height")
            c.prop(s, "segments", text="End Segments")
        elif k == 'BOLT':
            c = section("Head", "bolt")
            P(c, "head_type"); c.prop(s, "radius", text="Radius"); P(c, "height")
            c = section("Shaft", "cylinder")
            c.prop(s, "shaft_length", text="Length"); c.prop(s, "minor_radius", text="Radius"); P(c, "segments")
        elif k == 'NUT':
            c = section("Shape", "nut")
            c.prop(s, "radius", text="Outer Radius"); c.prop(s, "minor_radius", text="Hole Radius")
            P(c, "height", "per_side")
        elif k == 'RIVET':
            c = section("Shape", "rivet")
            P(c, "radius", "height"); c.prop(s, "segments", text="Around"); P(c, "rings")
        elif k == 'VENT':
            c = section("Shape", "vent")
            c.prop(s, "size_x", text="Width"); c.prop(s, "size_y", text="Depth")
            P(c, "height", "bars", "frame")
        elif k in {'C_RECT', 'C_POLY'}:
            c = section("Shape", "c_rect" if k == 'C_RECT' else "c_poly")
            if k == 'C_RECT':
                c.prop(s, "size_x", text="Width"); c.prop(s, "size_y", text="Height")
            else:
                P(c, "sides", "radius")
            c = section("Corners", "bevel")
            c.prop(s, "corner_radius", text="Radius"); c.prop(s, "corner_segments", text="Segments")
            if k == 'C_RECT':
                c.row(align=True).prop(s, "corner_blend", expand=True)
                g = c.grid_flow(columns=2, align=True)
                g.prop(s, "round_tl", text="↖", toggle=True); g.prop(s, "round_tr", text="↗", toggle=True)
                g.prop(s, "round_bl", text="↙", toggle=True); g.prop(s, "round_br", text="↘", toggle=True)
            P(c, "side_divisions")
        elif k == 'C_CIRCLE':
            c = section("Shape", "c_circle"); P(c, "radius", "segments")
        elif k == 'C_LINE':
            c = section("Shape", "c_line")
            c.prop(s, "size_x", text="Length"); c.prop(s, "side_divisions", text="Divisions")

        c = section("Options", "proc")
        if k in MESH_KINDS and k not in {'PLANE', 'BOLT', 'NUT', 'RIVET', 'VENT'}:
            P(c, "base_origin")
        P(c, "smooth")
        row = layout.row()
        row.scale_y = 1.3
        row.operator("modpro.finalize", text="Finalize Part", icon_value=icon("finalize"))


class MODPRO_UL_steps(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon_, active_data, active_propname, index):
        from . import geomops as G
        from . import history
        row = layout.row(align=True)
        locked = history.is_locked(data, index)
        row.active = item.enabled and not locked
        row.label(text=f"{index + 1}. {item.name}", icon_value=icon(G.ICONS.get(item.op, "proc")))
        if item.broken and item.enabled:
            row.label(text="", icon='ERROR')
        if locked:
            row.label(text="", icon='LOCKED')
        row.prop(item, "enabled", text="", emboss=False, icon='HIDE_OFF' if item.enabled else 'HIDE_ON')


class VIEW3D_PT_modpro_library(ModProPanel, bpy.types.Panel):
    bl_label = "Library"
    section = "biblioteca"

    def draw(self, context):
        from . import library as LIB
        layout = self.layout
        ui = context.window_manager.modpro_ui
        layout.row(align=True).prop(ui, "lib_tab", expand=True)
        if ui.lib_tab == 'MATERIALS':           # (the parts live in Create › Parts)
            layout.row(align=True).prop(ui, "lib_mat_group", expand=True)
            items = [(k, v) for k, v in LIB.MATERIALS.items() if ui.lib_mat_group in {'ALL', v[1]}]
            g = layout.grid_flow(row_major=True, columns=4, even_columns=True, even_rows=False, align=False)
            for k, v in items:
                col = g.column(align=True)
                col.template_icon(icon_value=LIB.thumb("mat_" + k), scale=3.2)
                col.operator("modpro.lib_material", text=v[0]).key = k
            mat = context.active_object.active_material if context.active_object else None
            if LIB.library_material(mat):
                box = layout.box()
                box.label(text=mat.name, icon_value=icon("lib_wear"))
                nt = mat.node_tree
                col = box.column(align=True)
                col.prop(nt.nodes[LIB.WEAR_NODE].outputs[0], "default_value", text="Edge Wear", slider=True)
                col.prop(nt.nodes[LIB.DIRT_NODE].outputs[0], "default_value", text="Dirt in Corners", slider=True)
                box.label(text="Wear and dirt show in Cycles renders", icon='INFO')
            layout.label(text="Click: whole part · Ctrl / Edit Mode: selected faces", icon='INFO')
        else:
            row = layout.row(align=True)
            row.scale_y = 1.3
            row.operator("modpro.kit_save", icon_value=icon("lib_save"))
            row.operator("modpro.kit_folder", text="", icon='FILE_FOLDER')
            kits = LIB.list_kits()
            if not kits:
                layout.label(text="Select parts and Save as Kit to start", icon='INFO')
            g = layout.grid_flow(row_major=True, columns=3, even_columns=True, even_rows=False, align=False)
            for name in kits:
                col = g.column(align=True)
                tv = LIB.kit_thumb(name)
                if tv:
                    col.template_icon(icon_value=tv, scale=4.0)
                row = col.row(align=True)
                row.operator("modpro.kit_add", text=name).name = name
                row.operator("modpro.kit_remove", text="", icon='X').name = name


class VIEW3D_PT_modpro_history(ModProPanel, bpy.types.Panel):
    bl_label = "History"
    section = "editar"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def draw(self, context):
        from . import geomops as G
        from . import history
        layout = self.layout
        obj = context.active_object
        h = obj.modpro_hist
        s = obj.modpro
        if not len(h.steps):
            layout.label(text="Every edit action becomes a step here,", icon='INFO')
            layout.label(text="and you can change any of them later.")
            return
        base = f"Base: {s.kind.title()}" if h.base_mesh is None and s.kind != 'NONE' else "Base: original mesh"
        row = layout.row()
        row.operator("modpro.hist", text=base, icon_value=icon("proc"), depress=h.active == -1).action = 'BASE'
        row = layout.row()
        row.template_list("MODPRO_UL_steps", "", h, "steps", h, "active", rows=5)
        col = row.column(align=True)
        col.operator("modpro.hist", text="", icon='TRIA_UP').action = 'UP'
        col.operator("modpro.hist", text="", icon='TRIA_DOWN').action = 'DOWN'
        col.separator()
        col.operator("modpro.hist", text="", icon='DUPLICATE').action = 'DUPLICATE'
        col.operator("modpro.hist", text="", icon='TRASH').action = 'DELETE'

        st = history.active_step(context)
        if st is not None:
            box = layout.box()
            box.label(text=f"{h.active + 1}. {st.name}", icon_value=icon(G.ICONS.get(st.op, "proc")))
            if history.is_locked(h, h.active):
                box.label(text="Locked: a Blender (non-Mako) topology edit came after it", icon='LOCKED')
                b = box.operator("modpro.hist", text="Unlock (drop that manual edit)", icon='UNLOCKED')
                b.action = 'UNLOCK'
            elif st.broken:
                box.label(text="Couldn't find where to apply this step", icon='ERROR')
            col = box.column(align=True)
            col.use_property_split = True
            col.use_property_decorate = False
            for p_, label in G.FIELDS.get(st.op, []):
                col.prop(st, p_, text=label)
            if st.op == 'SPIN':
                col.prop(st, "spin_center", text="Center")
            if st.op == 'CHECKPOINT':
                box.label(text="Delete this step to unlock the earlier ones", icon='INFO')
        elif h.active == -1 and s.kind != 'NONE' and h.base_mesh is None:
            layout.label(text="Change the base in 'Part Parameters' (Object Mode)", icon='INFO')
        row = layout.row(align=True)
        row.operator("modpro.hist", text="Record Manual Edit", icon='REC').action = 'RECORD'
        row.operator("modpro.hist", text="Bake", icon_value=icon("finalize")).action = 'BAKE'


# 2 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_curves(ModProPanel, bpy.types.Panel):
    bl_label = "Curves"
    section = "curvas"

    def draw(self, context):
        layout = self.layout
        g = big_grid(layout, 2)
        for kind, text, ic in CURVE_BUTTONS:
            op(g, "modpro.add", text, ic, kind=kind)
        obj = context.active_object

        subtitle(layout, "Lathe & Loft", "lathe")
        g = big_grid(layout, 2, 1.4)
        op(g, "modpro.lathe", "Lathe", "lathe")
        op(g, "modpro.loft", "Loft", "loft")
        from . import loft as LF
        lm = LF.lathe_mod(obj)
        if lm is not None:
            col = layout.box().column(align=True)
            col.use_property_split = True
            col.use_property_decorate = False
            col.label(text="Lathe", icon_value=icon("lathe"))
            col.prop(lm, "axis", expand=True)
            col.prop(lm, "angle")
            col.prop(lm, "steps", text="Steps")
            col.prop(lm, "screw_offset", text="Screw (rise per turn)")
            col.prop(lm, "use_merge_vertices", text="Weld on Axis")
            col.prop(lm, "use_normal_flip", text="Flip Normals")
            col.prop(lm, "show_viewport", text="Show")
        if obj is not None and LF.loft_info(obj) is not None:
            info = LF.loft_info(obj)
            box = layout.box()
            box.label(text=f"Loft through {len(info['sources'])} profiles", icon_value=icon("loft"))
            row = box.row(align=True)
            row.operator("modpro.loft_update", icon_value=icon("loft_update"))
            row.operator("modpro.loft_profiles", icon='RESTRICT_SELECT_OFF')
        elif context.mode == 'OBJECT':
            layout.label(text="Loft: select 2+ curves / edge loops", icon='INFO')

        subtitle(layout, "Sweep (profile along a curve)", "sweep_beam")
        g = big_grid(layout, 4, 1.4)
        for kind, text, ic in (('I_BEAM', "I-Beam", "sweep_beam"), ('L_ANGLE', "L Angle", "sweep_l"),
                               ('U_CHANNEL', "U Channel", "sweep_u"), ('ROUND_TUBE', "Tube", "sweep_tube"),
                               ('RAIL', "Rail", "sweep_rail"), ('MOLDING', "Molding", "sweep_molding"),
                               ('SEAL', "Rubber Seal", "sweep_seal"), ('SELECTED', "My Profile", "sweep_custom")):
            op(g, "modpro.sweep", text, ic, profile=kind, mode='ADD')
        g = big_grid(layout, 2, 1.3)
        op(g, "modpro.sweep", "Groove V", "groove", profile='V_GROOVE', mode='CUT')
        op(g, "modpro.sweep", "Groove U", "groove", profile='U_GROOVE', mode='CUT')
        from . import sweep as SWP
        if not SWP.draw_settings(layout, obj):
            layout.label(text="Select a curve (or edges). Groove: the part, then the curve", icon='INFO')

        subtitle(layout, "Curve Array (the part, then the curve)", "curve_array")
        row = layout.row()
        row.scale_y = 1.4
        op(row, "modpro.curve_array", "Curve Array", "curve_array")
        from . import extras as EXT
        EXT.draw_carray(layout, obj)

        subtitle(layout, "Cables", "cable_draw")
        g = big_grid(layout, 2, 1.4)
        op(g, "modpro.cable_draw", "Draw Cable", "cable_draw")
        op(g, "modpro.cable_add", "Edge Cable", "cable_sel")
        from . import cable as CB
        cobj = CB.cable_of(obj)
        if cobj is not None:
            cab = cobj.modpro_cable
            col = layout.box().column(align=True)
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(cab, "radius")
            col.prop(cab, "slack", slider=True)
            col.prop(cab, "stiff", slider=True)
            col.prop(cab, "connector")
            col.separator()
            col.prop(cab, "count")
            sub = col.column(align=True)
            sub.active = cab.count > 1
            sub.prop(cab, "spread")
            sub.prop(cab, "vary", slider=True)
            col.separator()
            col.prop(cab, "avoid")
            col.prop(cab, "avoid_all")
            col.prop(cab, "floor")
            col.prop(cab, "segments")
            col.prop(cab, "sides")
            row = layout.row(align=True)
            row.operator("modpro.cable_action", text="Move Ends", icon_value=icon("cable_ends")).action = 'ENDS'
            row.operator("modpro.cable_action", text="Shuffle", icon_value=icon("reseed")).action = 'RESEED'
            row = layout.row(align=True)
            row.operator("modpro.cable_action", text="Freeze", icon_value=icon("to_mesh")).action = 'FREEZE'
            row.operator("modpro.cable_action", text="Remove", icon='X').action = 'REMOVE'

        subtitle(layout, "Pipes", "pipe")
        g = big_grid(layout, 2, 1.4)
        op(g, "modpro.pipe_draw", "Draw Pipe", "pipe_draw")
        op(g, "modpro.pipe", "Edge Pipe", "pipe")
        if obj is not None and obj.type == 'MESH' and obj.modpro_pipe.is_pipe:
            pp = obj.modpro_pipe
            col = layout.box().column(align=True)
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(pp, "radius")
            col.prop(pp, "wall")
            col.prop(pp, "bend")
            col.prop(pp, "segments")
            col.prop(pp, "bend_segments")
            col.separator()
            col.prop(pp, "flanges")
            sub = col.column(align=True)
            sub.active = pp.flanges != 'NONE'
            sub.prop(pp, "flange_scale")
            sub.prop(pp, "bolts")
            layout.operator("modpro.pipe_finalize", icon_value=icon("to_mesh"))
        if obj is None or obj.type != 'CURVE':
            return
        cu = obj.data
        is_tube = cu.bevel_depth > 0
        subtitle(layout, "Tube", "tube")
        row = layout.row()
        row.scale_y = 1.4
        row.operator("modpro.make_tube", text="Remove Tube" if is_tube else "Make Tube",
                     icon_value=icon("clear" if is_tube else "tube"), depress=is_tube)
        if is_tube:
            col = layout.box().column(align=True)
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(cu, "bevel_depth", text="Tube Radius")
            col.prop(cu, "bevel_resolution", text="Divisions Around")
            col.prop(cu, "use_fill_caps", text="Cap Ends")
            col.prop(cu, "extrude", text="Flatten / Stretch")
        row = layout.row()
        row.scale_y = 1.2
        row.operator("modpro.curve_to_mesh", icon_value=icon("to_mesh"))


# 3 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_origin(ModProPanel, bpy.types.Panel):
    bl_label = "Origin"
    section = "origem"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type in {'MESH', 'CURVE'}

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.modpro_ui
        obj = context.active_object
        s = obj.modpro
        subtitle(layout, "Origin", "o_center")
        g = big_grid(layout, 3, 1.4)
        op(g, "modpro.origin", "Center", "o_center", mode='CENTER')
        op(g, "modpro.origin", "Base", "o_base", mode='BASE')
        op(g, "modpro.origin", "Top", "o_top", mode='TOP')
        op(g, "modpro.origin", "Cursor", "o_cursor", mode='CURSOR')
        sub = g.row(align=True)
        sub.enabled = context.mode == 'EDIT_MESH'
        op(sub, "modpro.origin", "Selection", "o_sel", mode='SELECTION')
        op(g, "modpro.origin", "World", "o_world", mode='WORLD')

        box = layout.box()
        box.label(text="Exact bounding-box point", icon_value=icon("o_point"))
        col = box.column(align=True)
        for p_ in ("origin_x", "origin_y", "origin_z"):
            row = col.row(align=True)
            row.prop(ui, p_, expand=True)
        row = box.row(align=True)
        row.scale_y = 1.3
        op(row, "modpro.origin", "Apply Point", "o_point", mode='POINT')
        if s.live and s.kind != 'NONE':
            box.prop(ui, "origin_keep", text="Keep Pinned When Parameters Change")
            if s.anchor_on:
                names = {'MIN': "min", 'CENTER': "centro", 'MAX': "max"}
                zn = {'MIN': "base", 'CENTER': "meio", 'MAX': "topo"}
                box.label(text=f"Pinned at X {names[s.anchor_x]}, Y {names[s.anchor_y]}, Z {zn[s.anchor_z]}",
                          icon='PINNED')

        # placing and turning parts: the Align tab; Apply Scale / Rotation: the Pivot card's Apply L · R · S
        if any(abs(c - 1) > 1e-6 for c in obj.scale):
            layout.label(text="Scale isn't 1: apply it so the bevel looks right", icon='ERROR')

        subtitle(layout, "3D Cursor", "o_cursor")
        g = big_grid(layout, 3, 1.3)
        op(g, "modpro.cursor", "Center", "o_center", mode='CENTER')
        op(g, "modpro.cursor", "Base", "o_base", mode='BASE')
        op(g, "modpro.cursor", "Top", "o_top", mode='TOP')
        op(g, "modpro.cursor", "Origin", "o_cursor", mode='ORIGIN')
        sub = g.row(align=True)
        sub.enabled = context.mode == 'EDIT_MESH'
        op(sub, "modpro.cursor", "Selection", "o_sel", mode='SELECTION')
        op(g, "modpro.cursor", "World", "o_world", mode='WORLD')
        box = layout.box()
        col = box.column(align=True)
        for p_ in ("cursor_x", "cursor_y", "cursor_z"):
            row = col.row(align=True)
            row.prop(ui, p_, expand=True)
        row = box.row(align=True)
        row.scale_y = 1.2
        op(row, "modpro.cursor", "Cursor to Point", "o_point", mode='POINT')
        box.prop(ui, "cursor_align")



class VIEW3D_PT_modpro_scatter(ModProPanel, bpy.types.Panel):
    """Scatter: rocks, grass, debris, bolts spread over the active part. Each
    scatter is a History step of the part (scatter.py)."""
    bl_label = "Scatter"
    section = "espalhar"

    def draw(self, context):
        from . import scatter as SC
        from . import geomops as G
        layout = self.layout
        subtitle(layout, "Scatter on the active part", "sc_fill")
        g = big_grid(layout, 3, 1.35)
        op(g, "modpro.scatter_add", "Fill", "sc_fill", where='FILL')
        op(g, "modpro.scatter_paint", "Paint", "sc_paint", kind='ADD')
        op(g, "modpro.scatter_paint", "Erase", "sc_erase", kind='ERASE')
        op(g, "modpro.scatter_add", "Along Edges", "sc_edges", where='EDGES')
        op(g, "modpro.scatter_add", "On Points", "sc_points", where='POINTS')
        op(g, "modpro.scatter_add", "Face Centers", "sc_centers", where='CENTERS')
        op(g, "modpro.scatter_add", "Vertex Group", "sc_vgroup", where='VGROUP')
        subtitle(layout, "Looks", "sc_rocks")
        g = big_grid(layout, 4, 1.35)
        for key, text, ic in (('ROCKS', "Rocks", "sc_rocks"), ('GRASS', "Grass", "sc_grass"),
                              ('DEBRIS', "Debris", "sc_debris"), ('BOLTS', "Bolts", "sc_bolts")):
            op(g, "modpro.scatter_preset", text, ic, preset=key)
        subtitle(layout, "What is scattered", "sc_selected")
        g = big_grid(layout, 3, 1.3)
        op(g, "modpro.scatter_sources", "Use Selected", "sc_selected", action='SELECTED')
        op(g, "modpro.scatter_drawer", "Mix", "sc_mix", which='look')
        op(g, "modpro.scatter_sources", "Avoid Selected", "sc_avoid", action='AVOID')
        subtitle(layout, "Rules & brush", "sc_rules")
        g = big_grid(layout, 3, 1.3)
        op(g, "modpro.scatter_drawer", "Rules", "sc_rules", which='rules')
        op(g, "modpro.scatter_paint", "Bigger", "sc_grow", kind='GROW')
        op(g, "modpro.scatter_paint", "Smaller", "sc_shrink", kind='SHRINK')
        subtitle(layout, "Make real", "sc_realize")
        g = big_grid(layout, 2, 1.3)
        op(g, "modpro.scatter_realize", "Realize", "sc_realize", mode='OBJECTS')
        op(g, "modpro.scatter_realize", "Realize Mesh", "sc_realize_mesh", mode='MESH')
        surf, i = SC.active_step(context)
        if surf is not None and i >= 0:
            st = surf.modpro_hist.steps[i]
            box = layout.box()
            box.label(text=f"{i + 1}. {st.name}", icon_value=icon("sc_fill"))
            col = box.column(align=True)
            for k, lab in G.FIELDS.get(st.op, []):
                col.prop(st, k, text=lab)
            for k, (x, _w, nm) in enumerate(SC.sources(st)):
                col.prop(st, f"sc_w{k}", text=nm, slider=True)


class VIEW3D_PT_modpro_live(ModProPanel, bpy.types.Panel):
    bl_label = "Live & Snap"
    section = "origem"

    def draw(self, context):
        from . import live as L
        layout = self.layout
        ui = context.window_manager.modpro_ui
        obj = context.active_object
        lv = L.live_object(context)
        box = layout.box()
        row = box.row()
        row.scale_y = 1.5
        if lv is None:
            row.operator("modpro.make_live", text="Make Live", icon_value=icon("magnet"))
            box.label(text="Things you move or create stick to it", icon='INFO')
        else:
            row.operator("modpro.live_off", text=f"Live: {lv.name}  (turn off)", icon_value=icon("magnet"),
                         depress=True)
            row = box.row(align=True)
            row.prop(ui, "live_kind", text="")
            row.prop(ui, "live_scale", slider=True)
            row = box.row(align=True)
            row.scale_y = 1.3
            b = row.operator("modpro.place_on_live", text="Place on Live", icon_value=icon("place"))
            b.kind = ui.live_kind
            row.operator("modpro.stick_to_live", text="Stick Selected", icon_value=icon("stick"))
            row = box.row()
            row.scale_y = 1.3
            row.operator("modpro.quad_draw", icon_value=icon("quad_draw"))

        # Align to Active, Distribute and Face to Face are in the Align tab (alignment.py)


# 4 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_edit(ModProPanel, bpy.types.Panel):
    bl_label = "Edit"
    section = "editar"

    @classmethod
    def poll(cls, context):
        return _mesh_obj(context)

    def draw(self, context):
        layout = self.layout
        if context.mode != 'EDIT_MESH':
            row = layout.row()
            row.scale_y = 1.5
            row.operator("modpro.edit_mesh", icon_value=icon("edit_mode"))
            op(layout, "modpro.split_loose", "Split Loose", "split_loose")
            return

        g = big_grid(layout, 2, 1.5)
        for idname, text, ic, props in EDIT_TOOLS:
            op(g, idname, text, ic, **props)

        row = layout.row(align=True)
        row.scale_y = 1.5
        op(row, "modpro.multicut", "Multi-Cut", "multicut")
        row.prop(context.window_manager.modpro_ui, "multicut_snap", text="Snap")
        subtitle(layout, "Topology", "circle")
        g = big_grid(layout, 3, 1.35)
        op(g, "modpro.circularize", "Circularize", "circularize")
        op(g, "modpro.circle", "Circle", "circle")
        op(g, "modpro.hole", "Hole", "hole")
        op(g, "modpro.flatten", "Flatten", "flatten")
        op(g, "modpro.straighten", "Straighten", "straighten")
        op(g, "modpro.relax", "Relax", "relax")
        subtitle(layout, "Fast Tools", "resample")
        g = big_grid(layout, 2, 1.35)
        op(g, "modpro.resample", "Resample", "resample")
        op(g, "modpro.quick_loops", "Quick Loops", "quick_loops")
        op(g, "modpro.slide_merge", "Slide Merge", "slide_merge")
        op(g, "modpro.smart_slide", "Smart Slide", "smart_slide")
        subtitle(layout, "Geometry", "surface_edges")
        g = big_grid(layout, 2, 1.35)
        op(g, "modpro.surface_edges", "Edge Surface", "surface_edges")
        op(g, "modpro.copy_into", "Copy Into", "copy_into", move=False)
        op(g, "modpro.copy_into", "Move Into", "copy_into", move=True)
        op(g, "modpro.split_loose", "Split Loose", "split_loose")
        op(g, "modpro.step", "Planar Dissolve", "dissolve", op='DISSOLVE')
        op(g, "modpro.step", "Tris to Quads", "quads", op='QUADS')
        op(g, "modpro.bevel_weight", "Bevel Weight", "bevel_weight")
        op(g, "modpro.bevel_weight", "Clear Weight", "clear", clear=True)

        subtitle(layout, "Hard-surface", "panel_line")
        g = big_grid(layout, 2, 1.3)
        op(g, "modpro.panel_line", "Panel Line", "panel_line")
        op(g, "modpro.select_sharp", "Sharp by Angle", "sharp_angle")

        subtitle(layout, "Edges", "mark_sharp")
        g = big_grid(layout, 3, 1.2)
        for kind, text, ic in (('SHARP', "Sharp", "mark_sharp"), ('CREASE', "Crease", "mark_crease"),
                               ('SEAM', "Seam", "mark_seam")):
            op(g, "modpro.mark_edges", text, ic, kind=kind)
        for kind in ('SHARP', 'CREASE', 'SEAM'):
            op(g, "modpro.mark_edges", "Clear", "clear", kind=kind, clear=True)

        subtitle(layout, "Symmetrize (copy one side)", "sym_x")
        g = big_grid(layout, 3, 1.2)
        for a in "XYZ":
            op(g, "modpro.symmetrize", f"+{a} > -{a}", f"sym_{a.lower()}", axis=a, positive=True)
        for a in "XYZ":
            op(g, "modpro.symmetrize", f"-{a} > +{a}", f"sym_{a.lower()}", axis=a, positive=False)

        row = layout.row()
        row.scale_y = 1.3
        row.operator("modpro.cleanup", icon_value=icon("cleanup"))


# 5 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_symmetry(ModProPanel, bpy.types.Panel):
    bl_label = "Symmetry"
    section = "simetria"

    @classmethod
    def poll(cls, context):
        return _mesh_obj(context)

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.modpro_ui
        row = layout.row(align=True)
        row.prop(ui, "mirror_pivot", expand=True)
        m = find_mirror(context.active_object)
        row = layout.row(align=True)
        row.scale_y = 1.7
        for i, a in enumerate("XYZ"):
            b = row.operator("modpro.mirror", text=a, icon_value=icon(f"mirror_{a.lower()}"),
                             depress=bool(m and m.use_axis[i]))
            b.axis = a
        layout.prop(ui, "mirror_bisect")
        if m:
            layout.prop(m, "use_bisect_flip_axis", text="Flip Side", toggle=True)
        if ui.mirror_pivot == 'ACTIVE':
            layout.label(text="Select the parts, then the center last", icon='INFO')


# 5 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_cutters(ModProPanel, bpy.types.Panel):
    bl_label = "Cuts"
    section = "cortes"

    @classmethod
    def poll(cls, context):
        return _mesh_obj(context)

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.modpro_ui
        g = big_grid(layout, 3, 1.1)
        g.prop(ui, "cut_operation", expand=True)
        if ui.cut_operation == 'PANEL':
            layout.prop(ui, "cut_gap")
        if context.mode == 'EDIT_MESH':
            layout.label(text="The cutter spawns on the selection", icon='SNAP_FACE_CENTER')
        g = big_grid(layout, 2, 1.5)
        for kind, text, _i in CUTTERS:
            op(g, "modpro.add_cutter", text, CUTTER_ICONS[kind], kind=kind)
        col = layout.column(align=True)
        col.scale_y = 1.25
        col.operator("modpro.selected_to_cutters", text="Make Cutters", icon_value=icon("sel_to_cut"))
        col.operator("modpro.edge_cutter", icon_value=icon("edge_cutter"))
        subtitle(layout, "Panel Lines (draw on the part's surface)", "panel_line")
        g = big_grid(layout, 3, 1.35)
        op(g, "modpro.panel_line_draw", "Panel Line", "panel_line")
        op(g, "modpro.panel_line_draw", "Line + Rivets", "panel_rivets", rivets=True)
        op(g, "modpro.panel_line_draw", "Hatch", "panel_hatch", hatch=True)
        op(g, "modpro.panel_line_from_curve", "From Curve", "panel_from_curve")
        from . import panellines as PL
        PL.draw_settings(layout, context.active_object)
        ec = context.active_object
        if ec is not None and ec.get("modpro_edgecut_data"):
            box = layout.box()
            box.label(text="Edge Cut", icon_value=icon("edge_cutter"))
            s = ec.modpro_edgecut
            box.row().prop(s, "mode", expand=True)
            box.prop(s, "width")
            box.prop(s, "segments")
            box.operator("modpro.edgecut_match", icon_value=icon("mod_bevel"))
        obj = context.active_object
        target = obj.parent if obj.get(CUTTER_TAG) is not None and obj.parent else obj
        n = len(cutters_of(target))
        row = col.row(align=True)
        row.operator("modpro.toggle_cutters", text=f"Cutters ({n})", icon_value=icon("eye")).everything = False
        row.operator("modpro.toggle_cutters", text="All Cutters", icon_value=icon("eye")).everything = True
        row.operator("modpro.apply_cutters", text="Apply", icon_value=icon("apply"))
        if target is not None and target.type == 'MESH':
            on = bool(target.get("modpro_seam"))
            row = layout.row()
            row.scale_y = 1.4
            row.operator("modpro.seam_bevel", text="Seam Bevel: On" if on else "Seam Bevel",
                         icon_value=icon("seam_bevel"), depress=on)
            bev = target.modifiers.get("Seam Bevel") if on else None
            if bev is not None:
                col = layout.box().column(align=True)
                col.use_property_split = True
                col.use_property_decorate = False
                row = col.row(align=True)
                for st, text in (('ROUND', "Fillet"), ('CHAMFER', "Chamfer"), ('SHARP', "Sharp"),
                                 ('MATCH', "Part's Bevel")):
                    row.operator("modpro.seam_style", text=text).style = st
                col.prop(bev, "width", text="Round Size")
                col.prop(bev, "segments", text="Smoothness")
                col.prop(bev, "profile", text="Shape", slider=True)
                col.prop(bev, "show_viewport", text="Show")
        if obj.get(CUTTER_TAG) is not None:
            subtitle(layout, "Repeat this cutter", "cut_row")
            row = layout.row(align=True)
            op(row, "modpro.cutter_array", "Row", "cut_row", kind='LINEAR')
            op(row, "modpro.cutter_array", "Ring", "cut_ring", kind='RADIAL')
        row = layout.row()
        row.operator("modpro.curve_cutter", icon_value=icon("curve_cut"))
        draw_emboss(layout, context, target)


def draw_emboss(layout, context, target):
    from . import emboss as EM
    from .nature import input_ref
    ui = context.window_manager.modpro_ui
    subtitle(layout, "Text & Logo", "emboss")
    g = big_grid(layout, 3, 1.3)
    op(g, "modpro.emboss", "Emboss", "emboss", mode='RAISE', source='TEXT')
    op(g, "modpro.emboss", "Engrave", "engrave", mode='ENGRAVE', source='TEXT')
    op(g, "modpro.emboss", "Logo", "emboss_logo", mode='RAISE', source='LOGO')
    if target is None or target.type != 'MESH':
        return
    for m in EM.emboss_mods(target):
        box = layout.box()
        row = box.row(align=True)
        open_ = ui.emboss_active == m.name
        b = row.operator("modpro.emboss_edit", text="", emboss=False,
                         icon='DOWNARROW_HLT' if open_ else 'RIGHTARROW')
        b.name, b.action = m.name, 'OPEN'
        txt = EM.get_input(m, "Text") or "Logo"
        row.label(text=f"{m.name}: {txt}", icon_value=icon("engrave" if EM.get_input(m, "Engrave") else "emboss"))
        row.prop(m, "show_viewport", text="", emboss=False)
        b = row.operator("modpro.emboss_edit", text="", icon='OBJECT_ORIGIN')
        b.name, b.action = m.name, 'HANDLE'
        b = row.operator("modpro.emboss_edit", text="", icon='X')
        b.name, b.action = m.name, 'REMOVE'
        if not open_:
            continue
        col = box.column(align=True)
        for n in ("Text", "Size", "Spacing", "Height", "Anchor", "Follow Surface", "Wrap Detail", "Reach",
                  "Clean Join", "Logo", "Font"):
            data, prop = input_ref(m, n)
            if data is None:
                continue
            if prop == "value":
                col.prop(data, "value", text=n)
            else:
                col.prop(m, prop, text=n)
        row = box.row(align=True)
        b = row.operator("modpro.emboss_font", text="Load Font", icon='FILE_FONT')
        b.name = m.name
        b = row.operator("modpro.emboss_edit", text="Raise / Engrave", icon='ARROW_LEFTRIGHT')
        b.name, b.action = m.name, 'FLIP'
        box.label(text="Move / turn / scale the handle to place it", icon='INFO')


# 6 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_deform(ModProPanel, bpy.types.Panel):
    bl_label = "Deform"
    section = "deformar"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type in {'MESH', 'CURVE'}

    def draw(self, context):
        layout = self.layout
        g = big_grid(layout, 2, 1.4)
        for ident, text, _d, _ic, _n in DEFORMS:
            op(g, "modpro.deform", text, DEFORM_ICONS[ident], method=ident)
        subtitle(layout, "Conform (press onto a surface)", "conform")
        g = big_grid(layout, 1, 1.3)
        op(g, "modpro.conform", "Conform to Active", "conform")
        from . import section as SEC
        SEC.draw_settings(layout, context.active_object)
        row = layout.row()
        row.scale_y = 1.4
        row.operator("modpro.lattice", text="Cage (Lattice)", icon_value=icon("lattice"))

        if context.active_object.type != 'MESH':
            return
        ui = context.window_manager.modpro_ui
        subtitle(layout, "Radial Array", "radial")
        col = layout.column(align=True)
        col.prop(ui, "radial_count")
        row = col.row(align=True)
        row.prop(ui, "radial_axis", expand=True)
        row = layout.row(align=True)
        row.prop(ui, "radial_pivot", expand=True)
        row = layout.row()
        row.scale_y = 1.4
        row.operator("modpro.radial_array", icon_value=icon("radial"))
        layout.label(text="Tip: Shift+S › Cursor to Selected", icon='INFO')


# 7 ---------------------------------------------------------------------------
def draw_modifier(layout, obj, m, idx, total):
    box = layout.box()
    row = box.row(align=True)
    row.prop(m, "show_expanded", text="", emboss=False,
             icon='TRIA_DOWN' if m.show_expanded else 'TRIA_RIGHT')
    ic = MOD_ICONS.get(m.type)
    if ic:
        row.label(text="", icon_value=icon(ic))
    else:
        row.label(icon=m.bl_rna.properties['type'].enum_items[m.type].icon)
    row.prop(m, "name", text="")
    row.prop(m, "show_viewport", text="", emboss=False, icon='HIDE_OFF' if m.show_viewport else 'HIDE_ON')
    sub = row.row(align=True)
    sub.enabled = idx > 0
    b = sub.operator("modpro.modifier_action", text="", icon='TRIA_UP', emboss=False)
    b.name, b.action = m.name, 'UP'
    sub = row.row(align=True)
    sub.enabled = idx < total - 1
    b = sub.operator("modpro.modifier_action", text="", icon='TRIA_DOWN', emboss=False)
    b.name, b.action = m.name, 'DOWN'
    b = row.operator("modpro.modifier_action", text="", icon='CHECKMARK', emboss=False)
    b.name, b.action = m.name, 'APPLY'
    b = row.operator("modpro.modifier_action", text="", icon='X', emboss=False)
    b.name, b.action = m.name, 'REMOVE'
    if not m.show_expanded:
        return
    col = box.column(align=True)
    col.use_property_split = True
    col.use_property_decorate = False
    t = m.type
    if t == 'BEVEL':
        col.prop(m, "width", text="Size"); col.prop(m, "segments", text="Segments")
        col.prop(m, "profile", text="Profile", slider=True)
        col.separator()
        col.prop(m, "affect", text="Affect"); col.prop(m, "limit_method", text="Limit")
        if m.limit_method == 'ANGLE':
            col.prop(m, "angle_limit", text="Angle")
        col.prop(m, "use_clamp_overlap", text="Clamp Overlap")
        col.prop(m, "harden_normals", text="Harden Normals")
    elif t == 'SUBSURF':
        col.prop(m, "levels", text="Viewport"); col.prop(m, "render_levels", text="Render")
    elif t == 'SOLIDIFY':
        col.prop(m, "thickness", text="Thickness"); col.prop(m, "offset", text="Offset", slider=True)
        col.prop(m, "use_even_offset", text="Even Thickness")
    elif t == 'MIRROR':
        r = col.row(align=True, heading="Axes"); r.prop(m, "use_axis", text="", toggle=True)
        r = col.row(align=True, heading="Cut"); r.prop(m, "use_bisect_axis", text="", toggle=True)
        r = col.row(align=True, heading="Flip"); r.prop(m, "use_bisect_flip_axis", text="", toggle=True)
        col.prop(m, "use_clip", text="Clip at Center"); col.prop(m, "mirror_object", text="Relative to")
    elif t == 'ARRAY':
        col.prop(m, "count", text="Count")
        if m.use_object_offset and m.offset_object:
            col.label(text="Radial: the angle adjusts itself", icon='DRIVER')
        else:
            col.prop(m, "use_relative_offset", text="Relative Offset")
            if m.use_relative_offset:
                col.prop(m, "relative_offset_displace", text="Distance")
        col.prop(m, "use_merge_vertices", text="Merge Vertices")
    elif t == 'BOOLEAN':
        col.prop(m, "operation", text="Operation"); col.prop(m, "object", text="Object")
        col.prop(m, "solver", text="Solver")
    elif t == 'WEIGHTED_NORMAL':
        col.prop(m, "weight", text="Weight"); col.prop(m, "keep_sharp", text="Keep Sharp")
    elif t == 'SIMPLE_DEFORM':
        col.prop(m, "deform_method", text="Type")
        col.prop(m, "angle" if m.deform_method in {'BEND', 'TWIST'} else "factor",
                 text="Angle" if m.deform_method in {'BEND', 'TWIST'} else "Strength")
        col.prop(m, "deform_axis", text="Axis"); col.prop(m, "origin", text="Center")
        col.prop(m, "limits", text="Limits", slider=True)
    elif t == 'LATTICE':
        col.prop(m, "object", text="Cage"); col.prop(m, "strength", text="Strength", slider=True)
    elif t == 'DECIMATE':
        col.prop(m, "ratio", text="Ratio", slider=True)
        col.label(text=f"Faces: {m.face_count}", icon='MESH_DATA')
    else:
        col.label(text="Adjust in the Modifiers tab (blue wrench)", icon='MODIFIER')


class VIEW3D_PT_modpro_finish(ModProPanel, bpy.types.Panel):
    bl_label = "Finish"
    section = "acabamento"

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o and o.type in {'MESH', 'CURVE'}

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        subtitle(layout, "Weld (select 2–4 parts that touch)", "weld")
        g = big_grid(layout, 3, 1.3)
        op(g, "modpro.weld", "Weld Beads", "weld", style='BEADS')
        op(g, "modpro.weld", "Smooth", "weld_smooth", style='SMOOTH')
        op(g, "modpro.weld", "Square", "weld_square", style='SQUARE')
        from . import weld as WLD
        WLD.draw_settings(layout, obj)
        subtitle(layout, "Variable Fillet (Edit Mode: select an edge chain)", "vfillet")
        row = layout.row(align=True)
        row.scale_y = 1.4
        op(row, "modpro.variable_fillet", "Variable Fillet", "vfillet")
        if context.mode == 'EDIT_MESH':
            op(row, "modpro.variable_fillet", "Clear", "vfillet", clear=True)
        from . import vfillet as VF
        VF.draw_settings(layout, obj)
        subtitle(layout, "UV & Bake (Bake: select the high parts, then the low part)", "auto_uv")
        g = big_grid(layout, 3, 1.35)
        op(g, "modpro.auto_uv", "Auto UV", "auto_uv", method='AUTO')
        op(g, "modpro.auto_uv", "Smart UV", "auto_uv", method='SMART')
        op(g, "modpro.auto_uv", "Box UV", "auto_uv", method='BOX')
        op(g, "modpro.uv_checker", "UV Checker", "uv_checker")
        op(g, "modpro.bake", "Bake to Low", "bake")
        op(g, "modpro.studio", "Studio Light", "studio")
        subtitle(layout, "Export Ready", "export_glb")
        g = big_grid(layout, 3, 1.35)
        for k, text, ic in (('GLB', "GLB Web/Godot", "export_glb"), ('FBX_UNITY', "FBX Unity", "export_fbx"),
                            ('FBX_UNREAL', "FBX Unreal", "export_fbx"), ('STL', "STL 3D Print", "export_stl"),
                            ('OBJ', "OBJ", "export_obj")):
            op(g, "modpro.export", text, ic, preset=k)
        from .operators import MOD_ITEMS
        if obj.type == 'MESH':
            subtitle(layout, "Shading", "finish")
            row = layout.row()
            row.scale_y = 1.6
            row.operator("modpro.finish", icon_value=icon("finish"))
            g = big_grid(layout, 3, 1.2)
            op(g, "modpro.shade", "Flat", "flat", mode='FLAT')
            op(g, "modpro.shade", "Smooth", "smooth", mode='SMOOTH')
            op(g, "modpro.shade", "Auto", "auto", mode='AUTO')
            if any(m.type == 'BEVEL' for m in obj.modifiers):
                bev = next(m for m in obj.modifiers if m.type == 'BEVEL')
                row = layout.row(align=True)
                b = row.operator("modpro.bevel_limit", text="By Angle", icon_value=icon("limit_angle"),
                                 depress=bev.limit_method == 'ANGLE')
                b.mode = 'ANGLE'
                b = row.operator("modpro.bevel_limit", text="By Weight", icon_value=icon("limit_weight"),
                                 depress=bev.limit_method == 'WEIGHT')
                b.mode = 'WEIGHT'
            from .smooth import preview_state, smooth_mod
            subtitle(layout, "SubD (Smooth Preview)", "sm_smooth")
            state = preview_state(obj)
            g = big_grid(layout, 3, 1.4)
            for mode, label, ic in (('1', "1 Cage", "sm_cage"), ('2', "2 Both", "sm_both"), ('3', "3 Smooth", "sm_smooth")):
                b = g.operator("modpro.smooth_preview", text=label, icon_value=icon(ic), depress=state == mode)
                b.mode = mode
            sm = smooth_mod(obj)
            if sm is not None and state != '1':
                row = layout.row(align=True)
                b = row.operator("modpro.smooth_preview", text="", icon='REMOVE')
                b.level = -1
                row.label(text=f"Level {sm.levels}")
                b = row.operator("modpro.smooth_preview", text="", icon='ADD')
                b.level = 1
            row = layout.row(align=True)
            row.scale_y = 1.3
            op(row, "modpro.support_loops", "Support Loops", "support_loops")   # Smooth Subdivide: Edit tab
            subtitle(layout, "Crease Sets (saved in the part)", "mark_crease")
            cs = obj.modpro_creases
            row = layout.row()
            row.template_list("MODPRO_UL_crease_sets", "", cs, "sets", cs, "active", rows=3)
            col = row.column(align=True)
            b = col.operator("modpro.crease_set_new", text="", icon='ADD')
            b.source = 'SELECTED'
            b = col.operator("modpro.crease_set_new", text="", icon_value=icon("sharp_angle"))
            b.source = 'HARD'
            b = col.operator("modpro.crease_set_edit", text="", icon='REMOVE')
            b.action = 'DELETE'
            if len(cs.sets):
                g = big_grid(layout, 4, 1.1)
                for act, label in (('ADD', "Add"), ('REMOVE', "Remove"), ('SELECT', "Select"), ('REFIND', "Find")):
                    b = g.operator("modpro.crease_set_edit", text=label)
                    b.action = act
            elif context.mode == 'EDIT_MESH':
                layout.label(text="Select edges and press + (or the sharp icon for all hard edges)", icon='INFO')
        if context.mode == 'OBJECT':
            subtitle(layout, "Clean Topology", "retopo")
            draw_smart_retopo(layout, context)
        row = subtitle(layout, "Modifiers", "mod_bevel")
        if len(obj.modifiers) or obj.type == 'CURVE':
            row.operator("modpro.apply_all", text="Apply All", icon_value=icon("apply"))
        g = big_grid(layout, 3, 1.3)
        for ident, text, _desc, _ic, _n in MOD_ITEMS:
            op(g, "modpro.add_modifier", text, MOD_ICONS[ident], type=ident)
        total = len(obj.modifiers)
        for i, m in enumerate(obj.modifiers):
            draw_modifier(layout, obj, m, i, total)


# 8b --------------------------------------------------------------------------
class VIEW3D_PT_modpro_retopo(ModProPanel, bpy.types.Panel):
    """Retopology: a clean, light mesh drawn over a sculpt, a scan or a messy part."""
    bl_label = "Retopo"
    section = "retopo"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        from . import live as L
        layout = self.layout
        lv = L.live_object(context)
        subtitle(layout, "1 · The surface to draw on", "magnet")
        row = layout.row()
        row.scale_y = 1.5
        if lv is None:
            row.operator("modpro.make_live", text="Make Live", icon_value=icon("magnet"))
            layout.label(text="Select the sculpt (or scan) and make it Live · or skip it: Quad Draw then "
                              "draws on a plane facing the view, "
                              "through the 3D cursor", icon='INFO')
        else:
            row.operator("modpro.live_off", text=f"Live: {lv.name}  (turn off)", icon_value=icon("magnet"),
                         depress=True)
        subtitle(layout, "2 · Draw quads by hand", "quad_draw")
        row = layout.row(align=True)
        row.scale_y = 1.5
        row.operator("modpro.quad_draw", icon_value=icon("quad_draw"))
        row.operator("modpro.retopo_relax", icon_value=icon("relax"))
        row = layout.row(align=True)
        row.operator("modpro.stick_to_live", text="Stick to Surface", icon_value=icon("stick"))
        col = layout.column(align=True)
        for t in ("Click: dot · drag a vertex onto another: they weld",
                  "Shift: quad from the nearest points · by an open corner: completes it",
                  "Ctrl by an inner edge: edge loop · by the border: extend",
                  "Tab+drag: strip · Shift+drag: relax · X: symmetry"):
            col.label(text=t)
        subtitle(layout, "3 · Or let Mako do it", "retopo")
        draw_smart_retopo(layout, context)


# 8 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_sculpt(ModProPanel, bpy.types.Panel):
    bl_label = "Sculpt"
    section = "sculpt"
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return _mesh_obj(context)

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        ui = context.window_manager.modpro_ui
        in_sculpt = context.mode == 'SCULPT'
        row = layout.row()
        row.scale_y = 1.5
        row.operator("modpro.sculpt_mode", text="Leave Sculpt" if in_sculpt else "Enter Sculpt",
                     icon_value=icon("sculpt_mode"), depress=in_sculpt)
        g = big_grid(layout, 3, 1.4)
        for name, text, _ic, _tip in BRUSHES:
            op(g, "modpro.sculpt_brush", text, BRUSH_ICONS[name], brush=name)
        if in_sculpt:
            sc, ups = paint_settings(context)
            brush = sc.brush
            col = layout.box().column(align=True)
            if ups is not None and ups.use_unified_size:
                col.prop(ups, "size", text="Radius", slider=True)
            elif brush:
                col.prop(brush, "size", text="Radius", slider=True)
            if ups is not None and ups.use_unified_strength:
                col.prop(ups, "strength", text="Strength", slider=True)
            elif brush:
                col.prop(brush, "strength", text="Strength", slider=True)
        subtitle(layout, "Sculpt Symmetry (part axes)", "mirror_x")
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.prop(obj.data, "use_mirror_x", text="X", toggle=True)
        row.prop(obj.data, "use_mirror_y", text="Y", toggle=True)
        row.prop(obj.data, "use_mirror_z", text="Z", toggle=True)
        subtitle(layout, "Mesh for Sculpting", "remesh")
        layout.prop(ui, "remesh_size")
        row = layout.row(align=True)
        row.scale_y = 1.3
        row.operator("modpro.remesh", icon_value=icon("remesh"))
        row.operator("modpro.simplify", icon_value=icon("simplify"))


def draw_smart_retopo(layout, context):
    from . import retopo as RT
    ui = context.window_manager.modpro_ui
    obj = context.active_object
    box = layout.box()
    box.label(text="Smart Retopo · design first, topology later", icon_value=icon("retopo"))
    row = box.row(align=True)
    row.prop(ui, "retopo_density", expand=True)
    if ui.retopo_density == 'CUSTOM':
        box.prop(ui, "retopo_edge")
    elif obj is not None and obj.type in {'MESH', 'CURVE'}:
        src = RT.source_of(obj) or obj
        from .measure import fmt
        box.label(text=f"Quads about {fmt(context.scene, RT.edge_length_for(src, ui.retopo_density))} wide")
    row = box.row(align=True)
    row.prop(ui, "retopo_sharp", toggle=True)
    row.label(text="Symmetry")
    row.prop(ui, "retopo_symmetry", expand=True)
    box.prop(ui, "retopo_relax", slider=True)
    src = RT.source_of(obj)
    row = box.row(align=True)
    row.scale_y = 1.5
    row.operator("modpro.smart_retopo", text="Redo Retopo" if src else "Smart Retopo", icon_value=icon("retopo"))
    if src is not None:
        r = box.column(align=True)
        q = obj.get("modpro_retopo_quads", 0.0)
        r.label(text=f"{obj.get('modpro_retopo_faces', 0)} faces · {q:.0f}% quads · {obj.get('modpro_retopo_poles', 0)} poles",
                icon='CHECKMARK' if q > 99 else 'INFO')
        r.label(text=f"Off the design: {obj.get('modpro_retopo_dev_pct', 0.0):.2f}% max", icon='DRIVER_DISTANCE')
        row = box.row(align=True)
        row.operator("modpro.retopo_compare", text="Compare", icon='HIDE_OFF')
        row.operator("modpro.retopo_back", text="Back to Design", icon='LOOP_BACK')


# 11 --------------------------------------------------------------------------
def _sim_settings(layout, title, data, props):
    box = layout.box()
    box.label(text=title, icon='PROPERTIES')
    col = box.column(align=True)
    col.use_property_split = True
    col.use_property_decorate = False
    for p_, label in props:
        if p_ in data.bl_rna.properties:
            col.prop(data, p_, text=label)


class VIEW3D_PT_modpro_sim(ModProPanel, bpy.types.Panel):
    bl_label = "Simulation"
    section = "sim"
    bl_options = {'DEFAULT_CLOSED'}

    @staticmethod
    def _settings(layout, title, data, props):
        box = layout.box()
        box.label(text=title, icon='PROPERTIES')
        col = box.column(align=True)
        col.use_property_split = True
        col.use_property_decorate = False
        for p_, label in props:
            if p_ in data.bl_rna.properties:
                col.prop(data, p_, text=label)

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.modpro_ui
        obj = context.active_object
        scene = context.scene

        subtitle(layout, "Rigid Body", "rb_fall")
        g = big_grid(layout, 2, 1.3)
        op(g, "modpro.sim_rigid", "Falls", "rb_fall", preset='ACTIVE')
        op(g, "modpro.sim_rigid", "Ground", "rb_static", preset='PASSIVE')
        op(g, "modpro.sim_rigid", "Bouncy", "rb_bouncy", preset='BOUNCY')
        op(g, "modpro.sim_rigid", "Heavy", "rb_heavy", preset='HEAVY')
        row = layout.row(align=True)
        row.label(text="", icon_value=icon("shape_auto"))
        row.prop(ui, "sim_shape", expand=True)
        row = layout.row()
        row.scale_y = 1.4
        row.operator("modpro.sim_settle", icon_value=icon("settle"))

        box = layout.box()
        box.label(text="Hard-Surface", icon_value=icon("fracture"))
        row = box.row(align=True)
        row.scale_y = 1.3
        op(row, "modpro.sim_fill", "Fill Container", "fill_box")
        row.prop(ui, "sim_count", text="")
        g = big_grid(box, 3, 1.3)
        op(g, "modpro.sim_fracture", "Split", "fracture", action='SPLIT')
        op(g, "modpro.sim_fracture", "Crumble", "crumble", action='CRUMBLE')
        op(g, "modpro.sim_fracture", "Blast", "blast", action='BLAST')
        row = box.row(align=True)
        row.prop(ui, "sim_pieces")
        row.prop(ui, "sim_from_cursor", text="", icon='PIVOT_CURSOR')
        g = big_grid(box, 2, 1.3)
        op(g, "modpro.sim_chain", "Chain", "chain", kind='CHAIN')
        op(g, "modpro.sim_chain", "Cable", "cable", kind='ROPE')
        row = box.row(align=True)
        row.prop(ui, "sim_slack")
        row.prop(ui, "sim_thickness")
        if obj is not None and obj.rigid_body is not None:
            _sim_settings(layout, "Rigid Body", obj.rigid_body,
                           [("type", "Type"), ("collision_shape", "Shape"), ("mass", "Mass"),
                            ("friction", "Friction"), ("restitution", "Bounciness")])

        subtitle(layout, "Soft Body & Cloth", "flag")
        g = big_grid(layout, 3, 1.3)
        op(g, "modpro.sim_soft", "Jelly", "soft_jelly", preset='JELLY')
        op(g, "modpro.sim_soft", "Rubber", "soft_jelly", preset='RUBBER')
        op(g, "modpro.sim_soft", "Dough", "soft_jelly", preset='DOUGH')
        op(g, "modpro.sim_cloth", "Flag", "flag", kind='FLAG')
        op(g, "modpro.sim_cloth", "Drape", "drape", kind='DRAPE')
        op(g, "modpro.sim_cloth", "Inflate", "inflate", kind='INFLATE')
        row = layout.row(align=True)
        row.prop(ui, "sim_fabric", text="Fabric")
        row.operator("modpro.sim_collider", text="Collider", icon_value=icon("collider"))
        if obj is not None and obj.type == 'MESH':
            cl = next((m for m in obj.modifiers if m.type == 'CLOTH'), None)
            if cl is not None:
                props = [("quality", "Quality"), ("mass", "Weight"), ("tension_stiffness", "Stiffness"),
                         ("bending_stiffness", "Bending"), ("air_damping", "Air")]
                if cl.settings.use_pressure:
                    props.append(("uniform_pressure_force", "Pressure"))
                _sim_settings(layout, "Cloth", cl.settings, props)
            if any(m.type == 'SOFT_BODY' for m in obj.modifiers):
                _sim_settings(layout, "Soft Body", obj.soft_body,
                               [("pull", "Stretch"), ("push", "Squash"), ("bend", "Bending"), ("damping", "Damping"),
                                ("mass", "Mass")])

        subtitle(layout, "Forces", "wind")
        g = big_grid(layout, 3, 1.25)
        op(g, "modpro.sim_force", "Wind", "wind", kind='WIND')
        op(g, "modpro.sim_force", "Turbulence", "turbulence", kind='TURBULENCE')
        op(g, "modpro.sim_force", "Vortex", "vortex", kind='VORTEX')
        op(g, "modpro.sim_force", "Explode", "blast", kind='FORCE')
        op(g, "modpro.sim_force", "Air Drag", "air_drag", kind='DRAG')
        if obj is not None and obj.field is not None and obj.field.type != 'NONE':
            _sim_settings(layout, f"{obj.field.type.title()} force", obj.field,
                           [("strength", "Strength"), ("flow", "Flow"), ("noise", "Noise"), ("size", "Size")])

        subtitle(layout, "Particles", "sparks")
        g = big_grid(layout, 3, 1.25)
        op(g, "modpro.sim_particles", "Sparks", "sparks", preset='SPARKS')
        op(g, "modpro.sim_particles", "Dust", "dust", preset='DUST')
        op(g, "modpro.sim_particles", "Rain", "rain", preset='RAIN')
        op(g, "modpro.sim_particles", "Debris", "debris", preset='DEBRIS')
        op(g, "modpro.sim_particles", "Scatter", "scatter", preset='SCATTER')
        if obj is not None and obj.type == 'MESH' and obj.particle_systems:
            ps = obj.particle_systems.active.settings
            _sim_settings(layout, ps.name, ps, [("count", "Count"), ("lifetime", "Lifetime"),
                                                 ("normal_factor", "Speed"), ("factor_random", "Random"),
                                                 ("particle_size", "Size"), ("size_random", "Size Random")])

        if sim_fire.fire_available():
            subtitle(layout, "Fire & Smoke", "fire")
            g = big_grid(layout, 3, 1.3)
            op(g, "modpro.sim_fire_preset", "Candle", "candle", preset='CANDLE')
            op(g, "modpro.sim_fire_preset", "Torch", "torch", preset='TORCH')
            op(g, "modpro.sim_fire_preset", "Campfire", "campfire", preset='CAMPFIRE')
            op(g, "modpro.sim_fire_preset", "Explosion", "explosion", preset='EXPLOSION')
            op(g, "modpro.sim_fire_preset", "Chimney", "chimney", preset='CHIMNEY')
            op(g, "modpro.sim_fire", "Plain Fire", "fire", style='FIRE')
            row = layout.row(align=True)
            row.scale_y = 1.2
            for q, label in (('DRAFT', "Draft"), ('PREVIEW', "Preview"), ('FINAL', "Final")):
                b = row.operator("modpro.sim_fire_quality", text=label, icon_value=icon("q_" + q.lower()),
                                 depress=ui.sim_quality == q)
                b.quality = q
        dom = sim_fire.domain_of(context) if sim_fire.fire_available() else None
        if dom is not None:
            ds = dom.modifiers["Fluid"].domain_settings
            box = layout.box()
            text, ic = sim_fire.weight_label(dom)
            box.label(text=f"{dom.name}: {text}", icon=ic)
            _sim_settings(box, "Look", ds,
                          [("resolution_max", "Detail"), ("vorticity", "Swirls"), ("alpha", "Smoke Rise"),
                           ("beta", "Heat Rise"), ("flame_vorticity", "Flame Swirls"), ("dissolve_speed", "Fade")])
            if ds.cache_type == 'REPLAY':
                box.label(text="Plays live: press Play to watch it", icon='PLAY')
            if sim_fire.baking():
                box.label(text="Baking… progress shows in the status bar (Esc stops)", icon='SORTTIME')
            row = box.row(align=True)
            row.scale_y = 1.3
            op(row, "modpro.sim_fire_bake", "Bake in Background", "bake", free='BAKE')
            op(row, "modpro.sim_fire_bake", "", "clear", free='FREE')
            path, saved = sim_fire.cache_dir(dom)
            row = box.row()
            row.label(text=("Cache: " + path) if saved else "Save the .blend to keep the cache with it",
                      icon_value=icon("cache"))
            g = big_grid(box, 2, 1.2)
            op(g, "modpro.sim_smoke_mesh", "Smoke to Mesh", "smoke_mesh", source='DENSITY')
            op(g, "modpro.sim_smoke_mesh", "Fire to Mesh", "smoke_mesh", source='FLAME')

        subtitle(layout, "Play & Freeze", "play")
        row = layout.row(align=True)
        row.scale_y = 1.5
        op(row, "modpro.sim_reset", "", "reset")
        op(row, "modpro.sim_play", "Play / Pause", "play")
        row = layout.row(align=True)
        row.prop(scene, "frame_current", text="Frame")
        row.prop(scene, "frame_end", text="End")
        g = big_grid(layout, 2, 1.3)
        op(g, "modpro.sim_bake", "Bake", "bake")
        op(g, "modpro.sim_bake", "Clear Bake", "clear", clear=True)
        op(g, "modpro.sim_freeze", "Freeze to Mesh", "freeze")
        op(g, "modpro.sim_clear", "Clear Physics", "clear")
        box = layout.box()
        box.label(text="Reset Geometry", icon_value=icon("reset_geo"))
        g = big_grid(box, 3, 1.4)
        op(g, "modpro.sim_reset_geo", "Selected", "reset_geo", scope='SELECTED')
        op(g, "modpro.sim_reset_geo", "All", "reset_geo", scope='ALL')
        op(g, "modpro.sim_keep", "Keep", "keep")
        row = layout.row(align=True)
        row.prop(scene, "use_gravity", text="", icon_value=icon("gravity"))
        sub = row.row(align=True)
        sub.active = scene.use_gravity
        sub.prop(scene, "gravity", index=2, text="Gravity")


# 9 ---------------------------------------------------------------------------
class VIEW3D_PT_modpro_rig(ModProPanel, bpy.types.Panel):
    bl_label = "Rig"
    section = "rig"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        from . import rig as RG
        layout = self.layout
        ui = context.window_manager.modpro_ui
        subtitle(layout, "Make it move", "hinge")
        g = big_grid(layout, 2, 1.45)
        op(g, "modpro.rig_hinge", "Hinge", "hinge", kind='HINGE')
        op(g, "modpro.rig_hinge", "Slide", "slide", kind='SLIDE')
        op(g, "modpro.rig_piston", "Piston", "piston")
        op(g, "modpro.rig_car", "Car Rig", "car")
        if context.mode == 'EDIT_MESH':
            layout.label(text="Hinge: select the hinge edge (or 2 vertices)", icon='INFO')
        else:
            layout.label(text="Object Mode: hinge turns around the 3D cursor", icon='PIVOT_CURSOR')
        col = layout.column(align=True)
        row = col.row(align=True)
        row.prop(ui, "rig_axis", expand=True)
        row = col.row(align=True)
        row.prop(ui, "rig_angle")
        row.prop(ui, "rig_distance")
        row = col.row(align=True)
        row.prop(ui, "rig_group", text="", icon='LINKED')
        row.prop(ui, "rig_factor")

        mechs = RG.mechanisms()
        ctrl = RG.controls(context, create=False)
        if not mechs:
            return
        subtitle(layout, "Controls", "rig_key")
        if ctrl is not None:
            groups = [k for k in ctrl.keys() if isinstance(ctrl[k], float)]
            if groups:
                box = layout.box()
                box.label(text="Groups", icon='LINKED')
                for k in groups:
                    box.prop(ctrl, f'["{k}"]', text=k, slider=True)
        for m in mechs:
            box = layout.box()
            row = box.row(align=True)
            kind = m[RG.RIG_KEY]
            ic = {"HINGE": "hinge", "SLIDE": "slide", "CAR": "car"}[kind]
            row.label(text=m.name, icon_value=icon(ic))
            b = row.operator("modpro.select_named", text="", icon='RESTRICT_SELECT_OFF')
            b.name = m.name
            b = row.operator("modpro.rig_remove", text="", icon='X')
            b.name = m.name
            if kind == "CAR":
                col = box.column(align=True)
                col.prop(m, '["drive"]', text="Drive")
                col.prop(m, '["steer"]', text="Steer", slider=True)
                row = box.row(align=True)
                row.prop(m, '["max_steer"]', text="Max Steer")
                row.prop(m, '["auto_roll"]', text="Roll When Moved", slider=True)
                continue
            col = box.column(align=True)
            if m.get("group"):
                col.label(text=f"Follows group '{m['group']}' × {m.get('factor', 1.0):.1f}", icon='LINKED')
            else:
                col.prop(m, '["open"]', text="Open", slider=True)
            col.prop(m, '["amount"]', text="Angle" if kind == "HINGE" else "Distance")
        g = big_grid(layout, 3, 1.3)
        op(g, "modpro.rig_reset", "Close All", "rig_close", open_all=False)
        op(g, "modpro.rig_reset", "Open All", "rig_open", open_all=True)
        op(g, "modpro.rig_keyframe", "Keyframe", "rig_key")


_NAT_SCATTER_MAIN = ("Density", "Spacing", "Size Min", "Size Max")
_NAT_SCATTER_MORE = ("Follow Surface", "Random Turn", "Random Tilt", "Max Slope", "Min Height", "Max Height", "Wind", "Viewport %")
_NAT_FUR_MAIN = ("Density", "Length", "Thickness", "Gravity", "Frizz")
_NAT_FUR_MORE = ("Length Random", "Steps", "Viewport %", "Material")


def _nat_in(layout, mod, name):
    from . import nature as NT
    data, prop = NT.input_ref(mod, name)
    if data is None:
        return
    if prop == "value":
        layout.prop(data, "value", text=name)
    else:
        layout.prop(mod, prop, text=name)


class VIEW3D_PT_modpro_nature(ModProPanel, bpy.types.Panel):
    bl_label = "Nature"
    section = "natureza"
    bl_options = {'DEFAULT_CLOSED'}


    def draw(self, context):
        from . import nature as NT
        layout = self.layout
        ui = context.window_manager.modpro_ui
        obj = context.active_object
        from . import landscape as LS
        subtitle(layout, "Landscape", "mountains")
        g = big_grid(layout, 4, 1.3)
        op(g, "modpro.terrain", "Hills", "hills", preset='HILLS')
        op(g, "modpro.terrain", "Mountains", "mountains", preset='MOUNTAINS')
        op(g, "modpro.terrain", "Alps", "alps", preset='ALPS')
        op(g, "modpro.terrain", "Island", "island", preset='ISLAND')
        g = big_grid(layout, 4, 1.3)
        op(g, "modpro.ocean", "Calm Sea", "ocean_calm", preset='CALM')
        op(g, "modpro.ocean", "Ocean", "ocean", preset='OCEAN')
        op(g, "modpro.ocean", "Storm", "ocean_storm", preset='STORM')
        op(g, "modpro.grass_field", "Grass Field", "grass_field")
        act = context.active_object
        if LS.is_terrain(act):
            tm = LS.terrain_mod(act)
            box = layout.box()
            box.label(text="Landscape", icon_value=icon("mountains"))
            col = box.column(align=True)
            for n in ("Size", "Height", "Feature Size", "Detail", "Roughness", "Ridges", "Sharpness", "Island", "Edge Fade",
                      "Sea Level", "Snow Line", "Rock Slope", "Resolution", "Render Resolution", "Seed"):
                _nat_in(col, tm, n)
        elif LS.is_ocean(act):
            om = LS.ocean_mod(act)
            box = layout.box()
            box.label(text="Ocean (press Play to see the waves)", icon_value=icon("ocean"))
            col = box.column(align=True)
            col.prop(om, "wave_scale", text="Wave Height")
            col.prop(om, "wind_velocity", text="Wind")
            col.prop(om, "choppiness", text="Choppy")
            col.prop(om, "wave_alignment", text="Waves Aligned")
            col.prop(om, "wave_direction", text="Direction")
            col.prop(om, "foam_coverage", text="Foam (−3 none … 0 lots)")
            col.prop(act, f'["{LS.SPEED}"]', text="Speed")
            row = col.row(align=True)
            row.prop(om, "repeat_x", text="Tiles X")
            row.prop(om, "repeat_y", text="Y")
            col.prop(om, "viewport_resolution", text="Viewport Detail")
            col.prop(om, "resolution", text="Render Detail")
            col.prop(om, "random_seed", text="Seed")

        subtitle(layout, "Scatter on the active surface", "rocks")
        g = big_grid(layout, 4, 1.35)
        op(g, "modpro.scatter", "Rocks", "rocks", kind='ROCKS')
        op(g, "modpro.scatter", "Pebbles", "pebbles", kind='PEBBLES')
        op(g, "modpro.scatter", "Grass", "grass", kind='GRASS')
        op(g, "modpro.scatter", "My Parts", "my_parts", kind='CUSTOM')
        subtitle(layout, "Hair & Fur", "fur")
        g = big_grid(layout, 3, 1.35)
        op(g, "modpro.fur", "Fur", "fur", preset='FUR')
        op(g, "modpro.fur", "Long Hair", "hair", preset='HAIR')
        op(g, "modpro.fur", "Grass Strands", "grass_hair", preset='GRASS_HAIR')
        mods = NT.nature_mods(obj)
        if obj is None or (obj.type != 'MESH' and not mods):
            layout.label(text="Select the ground / body (a mesh)", icon='INFO')
            return
        if not mods:
            layout.label(text="My Parts: select the parts, then the surface", icon='INFO')
            return
        for owner, m in mods:
            is_fur = NT.is_fur(m)
            key = owner.name + "/" + m.name
            box = layout.box()
            row = box.row(align=True)
            open_ = ui.nature_active == key
            row.operator("modpro.nature_open", text="", emboss=False,
                         icon='DOWNARROW_HLT' if open_ else 'RIGHTARROW').name = key
            row.label(text=m.name, icon_value=icon("fur" if is_fur else "rocks"))
            row.prop(m, "show_viewport", text="", emboss=False)
            b = row.operator("modpro.nature_edit", text="", icon_value=icon("reseed"))
            b.name, b.owner, b.action = m.name, owner.name, 'RESEED'
            b = row.operator("modpro.nature_edit", text="", icon='X')
            b.name, b.owner, b.action = m.name, owner.name, 'REMOVE'
            if not open_:
                continue
            col = box.column(align=True)
            for n in (_NAT_FUR_MAIN if is_fur else _NAT_SCATTER_MAIN):
                _nat_in(col, m, n)
            col = box.column(align=True)
            for n in (_NAT_FUR_MORE if is_fur else _NAT_SCATTER_MORE):
                _nat_in(col, m, n)
            if not is_fur:
                _nat_in(box, m, "Collection")
                coll = NT.get_input(m, "Collection")
                if coll is not None and coll.name.split(".")[0] == "Mako Rocks":
                    b = box.operator("modpro.nature_edit", text="New Rock Shapes", icon_value=icon("new_rocks"))
                    b.name, b.owner, b.action = m.name, owner.name, 'NEW_ROCKS'
        layout.label(text="Values in meters · viewport shows fewer, render shows all", icon='INFO')


class VIEW3D_PT_modpro_measure(ModProPanel, bpy.types.Panel):
    bl_label = "Measure, Scale & References"
    section = "medida"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        from . import measure
        layout = self.layout
        ui = context.window_manager.modpro_ui
        scene = context.scene
        subtitle(layout, "Section View (live cut)", "section")
        g = big_grid(layout, 3, 1.3)
        op(g, "modpro.section", "Cut X", "section", axis='X', action='ADD')
        op(g, "modpro.section", "Cut Y", "section", axis='Y', action='ADD')
        op(g, "modpro.section", "Cut Z", "section", axis='Z', action='ADD')
        op(g, "modpro.section", "Flip Side", "section_flip", action='FLIP')
        op(g, "modpro.section", "Show / Hide", "eye", action='TOGGLE')
        op(g, "modpro.section_outline", "Cut Outline", "section_outline")
        layout.operator("modpro.section", text="Remove Cut", icon='X').action = 'REMOVE'
        obj = context.active_object
        cur = measure.real_unit(scene)

        subtitle(layout, "Real Scale", "real_scale")
        g = big_grid(layout, 3, 1.4)
        for u in ('M', 'CM', 'MM'):
            b = g.operator("modpro.real_scale", text=u.lower(), icon_value=icon("unit_" + u.lower()), depress=cur == u)
            b.unit = u
        box = layout.box()
        if cur:
            row = box.row()
            row.label(text=f"1 unit = 1 m · shown in {measure.UNITS[cur][2]} · new parts at real size", icon='CHECKMARK')
            row.operator("modpro.real_scale", text="", icon='X').off = True
        else:
            box.label(text="Off: parts use Mako's classic sizes", icon='INFO')

        subtitle(layout, "Measure", "dims")
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.prop(ui, "measure_show", text="Show Dimensions", icon_value=icon("dims"), toggle=True)
        op(row, "modpro.ruler", "Ruler", "ruler")
        if obj is not None and obj.type in {'MESH', 'CURVE'} and context.mode == 'OBJECT':
            d = obj.dimensions
            box = layout.box()
            col = box.column(align=True)
            col.label(text=obj.name, icon='OBJECT_DATA')
            col.label(text=f"W {measure.fmt(scene, d.x)}  ×  D {measure.fmt(scene, d.y)}  ×  H {measure.fmt(scene, d.z)}")
        row = layout.row(align=True)
        row.scale_y = 1.4
        op(row, "modpro.set_real_size", "Exact Size", "set_size")
        has_ref = any(o.get("modpro_reference") for o in scene.objects)
        b = row.operator("modpro.size_reference", text="1.75 m", icon_value=icon("human"), depress=has_ref)

        subtitle(layout, "Check", "scale_check")
        row = layout.row()
        row.scale_y = 1.3
        op(row, "modpro.scale_check", "Scale Check", "scale_check")
        if ui.scale_checked:
            box = layout.box()
            if not measure.CHECK:
                box.label(text="Every part has a clean scale (1, 1, 1)", icon='CHECKMARK')
            else:
                for name, problem, _fix in measure.CHECK[:12]:
                    row = box.row(align=True)
                    if name:
                        row.operator("modpro.select_named", text="", icon='RESTRICT_SELECT_OFF').name = name
                        row.label(text=f"{name}: {problem}")
                    else:
                        row.label(text=problem, icon='ERROR')
                if len(measure.CHECK) > 12:
                    box.label(text=f"… and {len(measure.CHECK) - 12} more")
                if any(f for _n, _p, f in measure.CHECK):
                    op(box, "modpro.scale_check", "Apply Scale on Listed Parts", "set_size", fix=True)


class VIEW3D_PT_modpro_view(ModProPanel, bpy.types.Panel):
    bl_label = "Display"
    section = "visual"

    def draw(self, context):
        layout = self.layout
        ui = context.window_manager.modpro_ui
        box = layout.box()
        box.label(text="Adjust Balloon", icon='WINDOW')
        row = box.row(align=True)
        row.prop(ui, "hud_enabled", text="Show (H)", toggle=True)
        row.prop(ui, "hud_collapsed", text="Collapsed", toggle=True)
        box.row().prop(ui, "hud_place", expand=True)
        box.row().prop(ui, "hud_steps", expand=True)
        box.operator("modpro.hud_reset", icon='PIVOT_BOUNDBOX')
        box = layout.box()
        box.label(text="Mako Panel", icon='WINDOW')
        box.prop(ui, "panel_show", text="Show in Viewport", toggle=True)
        box.row().prop(ui, "panel_tone", expand=True)       # one panel style (A2); Classic stays in code only
        box.prop(ui, "panel_darkness", slider=True)
        box.prop(ui, "pivot_bar")
        box.prop(ui, "use_classic_sidebar")
        box.operator("modpro.reset_panel_layout", text="Reset Layout", icon='LOOP_BACK')
        box.operator("modpro.reset_section_order", text="Reset Order", icon='LOOP_BACK')
        box.row().prop(ui, "panel_dock", expand=True)
        subtitle(layout, "Blender Theme (dark, monochrome)", "sec_visual")
        from . import themes as TH
        cur = TH.saved_theme(context)
        g = layout.grid_flow(columns=4, even_columns=True, align=True)
        for k in TH.ORDER + ("DEFAULT",):
            name = TH.THEMES[k]["name"] if k in TH.THEMES else "Blender"
            g.operator("modpro.mako_theme", text=name, icon_value=icon("theme_" + k.lower()),
                       depress=(cur == k) or (k == "DEFAULT" and not cur)).theme = k
        subtitle(layout, "Studio Light (product-photo lighting)", "studio")
        row = layout.row(align=True)
        for k, t in (('GREY', "Studio Gray"), ('DARK', "Studio Dark"), ('WHITE', "Studio White")):
            row.operator("modpro.studio", text=t, icon_value=icon("studio")).look = k
        if bpy.data.collections.get("Mako Studio") is not None:
            layout.operator("modpro.studio", text="Remove Studio", icon='X').remove = True
        subtitle(layout, "Help & Updates", "bug_report")
        g = layout.grid_flow(columns=3, even_columns=True, align=True)
        g.operator("modpro.shortcuts", icon_value=icon("shortcuts"))
        g.operator("modpro.bug_report", icon_value=icon("bug_report"))
        g.operator("modpro.feedback", text="Send Feedback", icon_value=icon("feedback"))
        g.operator("modpro.check_update", text="Updates", icon_value=icon("update"))
        g.operator("modpro.shortcut_sheet", text="Shortcut Sheet", icon_value=icon("shortcuts"))
        g.operator("modpro.tour", text="Tour", icon_value=icon("play"))
        g.operator("wm.call_menu", text="Profiles", icon_value=icon("Settings")).name = "MODPRO_MT_profiles"
        from .marking import get_prefs
        prefs = get_prefs(context)
        if prefs is not None:
            box = layout.box()
            box.label(text="Shortcuts", icon='MOUSE_MMB')
            box.prop(prefs, "maya_nav", toggle=True)
            sub = box.column()
            sub.active = prefs.maya_nav
            sub.prop(prefs, "maya_frame")
            sub.prop(prefs, "maya_zoom_speed", slider=True)
            sub.prop(prefs, "maya_zoom_invert")
            sub.prop(context.preferences.inputs, "use_rotate_around_active", text="Orbit around selection")
            box.prop(prefs, "rmb_menu")
            box.prop(prefs, "smooth_keys", text="Smooth 1/2/3")
            box.prop(prefs, "history_keys")
            box.prop(prefs, "balloon_h")
        box = layout.box()
        box.label(text="Viewport Handles", icon='EMPTY_SINGLE_ARROW')
        row = box.row(align=True)
        row.prop(ui, "handles", text="Show", toggle=True)
        row.prop(ui, "handle_size", text="Size", slider=True)
        sub = box.row()
        sub.active = ui.handles
        sub.prop(ui, "part_handles")

        ov = getattr(context.space_data, "overlay", None)
        if ov is None:
            return
        row = layout.row()
        row.scale_y = 1.4
        row.prop(ov, "show_wireframes", text="Wireframe Over Solid (all)", toggle=True,
                 icon_value=icon("wire"))
        col = layout.column(align=True)
        col.active = ov.show_wireframes
        col.prop(ov, "wireframe_opacity", text="Opacity", slider=True)
        col.prop(ov, "wireframe_threshold", text="Visible Edges", slider=True)
        obj = context.active_object
        if obj and obj.type in {'MESH', 'CURVE'}:
            box = layout.box()
            box.label(text="This part only", icon_value=icon("wire_obj"))
            row = box.row(align=True)
            row.prop(obj, "show_wire", text="Wireframe", toggle=True)
            row.prop(obj, "show_all_edges", text="All Edges", toggle=True)


class MODPRO_OT_tweak_done(bpy.types.Operator):
    """Finish adjusting: the action stays as it is and the balloon closes"""
    bl_idname = "modpro.tweak_done"
    bl_label = "Finish Adjusting"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        tw.finish(context)
        for area in context.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
        return {'FINISHED'}


classes = (
    MODPRO_OT_tweak_done,
    VIEW3D_PT_modpro,
    VIEW3D_PT_modpro_create,
    VIEW3D_PT_modpro_params,
    VIEW3D_PT_modpro_library,
    MODPRO_UL_steps,
    VIEW3D_PT_modpro_history,
    VIEW3D_PT_modpro_curves,
    VIEW3D_PT_modpro_origin,
    VIEW3D_PT_modpro_scatter,
    VIEW3D_PT_modpro_live,
    VIEW3D_PT_modpro_edit,
    VIEW3D_PT_modpro_symmetry,
    VIEW3D_PT_modpro_cutters,
    VIEW3D_PT_modpro_deform,
    VIEW3D_PT_modpro_finish,
    VIEW3D_PT_modpro_sculpt, VIEW3D_PT_modpro_retopo,
    VIEW3D_PT_modpro_sim,
    VIEW3D_PT_modpro_rig,
    VIEW3D_PT_modpro_nature,
    VIEW3D_PT_modpro_measure,
    VIEW3D_PT_modpro_view,
)


def _is_focus_poll(p):
    return getattr(getattr(p, "__func__", None), "_mp_focus", False)


def _with_focus(cls):
    """Section panels hide while another section is focused (tabs at the top). Idempotent: the add-on turned off
    and on again in one session (the same classes) wraps the real poll once, never its own wrapper."""
    if _is_focus_poll(cls.__dict__.get("poll")):
        return
    orig = cls.__dict__.get("poll")
    cls._mp_orig_poll = orig            # the Mako panel in the viewport asks the real poll

    def poll(c, context):
        ui = context.window_manager.modpro_ui
        f = ui.focus
        if (ui.panel_show or not ui.use_classic_sidebar) and not f:
            return False        # the Mako panel in the viewport has the tools: no second copy here
        if f and getattr(c, "section", "") and c.section != f:
            return False
        return orig.__func__(c, context) if orig is not None else True
    poll._mp_focus = True
    cls.poll = classmethod(poll)


def _without_focus(cls):
    """Undo _with_focus: the class gets its own poll back (or none, as it was)."""
    if not _is_focus_poll(cls.__dict__.get("poll")):
        return
    orig = cls.__dict__.get("_mp_orig_poll")
    if orig is not None:
        cls.poll = orig
    else:
        delattr(cls, "poll")
    if "_mp_orig_poll" in cls.__dict__:
        delattr(cls, "_mp_orig_poll")


def register():
    for c in classes:
        if isinstance(c, type) and issubclass(c, ModProPanel):
            _with_focus(c)
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
        if isinstance(c, type) and issubclass(c, ModProPanel):
            _without_focus(c)
