# Mako Mesh — Interface themes for Blender and the Mako panel
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako themes: dark, monochrome looks for the whole Blender interface (and the Mako panel).

Every theme is built the same way:
1. start from Blender's default theme (so nothing from an earlier theme is left over);
2. every colour in every editor is turned into a grey of the theme's range, keeping how light or dark it was
   (so all of Blender, even editors we never touch by hand, comes out monochrome and consistent);
3. the parts that set the look are then set by hand: backgrounds, buttons, panels, the 3D view, selection.
Only a few colours keep a trace of colour on purpose, because they carry meaning: the X / Y / Z axes and the
edge marks (seam, sharp, crease, bevel), desaturated so they stay quiet.
"""

import bpy
from bpy.props import StringProperty

# all colours in sRGB hex (Blender's theme colours are sRGB)
THEMES = {
    "MONO": dict(
        name="Mako Mono", blurb="Neutral black, white for what's selected. The main Mako look.",
        bg="0b0b0b", panel="121212", card="1b1b1b", hover="242424", line="2a2a2a", text="ededed", muted="9a9a9a",
        dim="5e5e5e", accent="f2f2f2", sel="3c3c3c", sel_text="ffffff", vp_hi="1d1d1d", vp_lo="0a0a0a",
        grid="262626", tint=None, invert=False, lo=0.03, hi=0.92),
    "MIDNIGHT": dict(
        name="Midnight", blurb="Near-black interface with a soft glow in the middle of the 3D view. Elegant, calm.",
        bg="030303", panel="080808", card="121212", hover="1b1b1b", line="1e1e1e", text="e8e8e8", muted="939393",
        dim="575757", accent="ffffff", sel="333333", sel_text="ffffff", vp_hi="1a1a1a", vp_lo="050505",
        grid="1b1b1b", tint=None, invert=False, lo=0.0, hi=0.9),
    "OBSIDIAN": dict(
        name="Obsidian", blurb="Pure black for OLED screens and night work, hairline borders.",
        bg="000000", panel="070707", card="111111", hover="1a1a1a", line="1f1f1f", text="e6e6e6", muted="8c8c8c",
        dim="4f4f4f", accent="ffffff", sel="2e2e2e", sel_text="ffffff", vp_hi="111111", vp_lo="000000",
        grid="1c1c1c", tint=None, invert=False, lo=0.0, hi=0.9),
    "GRAPHITE": dict(
        name="Graphite", blurb="A softer charcoal, easier on the eyes in long sessions.",
        bg="161616", panel="1d1d1d", card="272727", hover="303030", line="353535", text="e4e4e4", muted="9d9d9d",
        dim="686868", accent="ffffff", sel="4a4a4a", sel_text="ffffff", vp_hi="2b2b2b", vp_lo="141414",
        grid="343434", tint=None, invert=False, lo=0.08, hi=0.9),
    "SMOKE": dict(
        name="Smoke", blurb="Black with a hint of warmth, like smoked glass.",
        bg="0e0d0c", panel="151413", card="1f1d1b", hover="292623", line="2f2c29", text="ece7e1", muted="9e978f",
        dim="635d57", accent="f4efe8", sel="433e39", sel_text="ffffff", vp_hi="221f1c", vp_lo="0c0b0a",
        grid="2a2724", tint="c8b8a6", invert=False, lo=0.03, hi=0.91),
    "STEEL": dict(
        name="Steel", blurb="Black with a hint of cold metal. Still gray, never blue.",
        bg="0b0c0d", panel="121314", card="1b1c1e", hover="242628", line="2a2c2f", text="e7e9eb", muted="989da2",
        dim="5d6166", accent="f0f2f4", sel="3d4044", sel_text="ffffff", vp_hi="1d1f21", vp_lo="0a0b0c",
        grid="27292b", tint="a9b0b6", invert=False, lo=0.03, hi=0.91),
    "INK": dict(
        name="Ink", blurb="Highest contrast: selected buttons turn white with black text, like printed ink.",
        bg="000000", panel="050505", card="0f0f0f", hover="1a1a1a", line="333333", text="ffffff", muted="b4b4b4",
        dim="6a6a6a", accent="ffffff", sel="f2f2f2", sel_text="000000", vp_hi="141414", vp_lo="000000",
        grid="1f1f1f", tint=None, invert=True, lo=0.0, hi=1.0),
}
ORDER = ("MONO", "MIDNIGHT", "OBSIDIAN", "GRAPHITE", "SMOKE", "STEEL", "INK")

# colours that keep a little of their colour because they mean something (factor of saturation kept)
KEEP_SAT = {"axis_x": 0.55, "axis_y": 0.55, "axis_z": 0.55, "seam": 0.5, "sharp": 0.45, "crease": 0.45,
            "bevel": 0.45, "freestyle": 0.4, "gizmo_a": 0.0, "gizmo_b": 0.0}
SKIP = {"bone_color_sets", "collection_color", "strip_color", "rna_type"}


def hx(h, a=None):
    h = h.lstrip("#")
    c = tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return c if a is None else (*c, a)


def _lum(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def _mix(a, b, f):
    return tuple(a[i] + (b[i] - a[i]) * f for i in range(3))


def _grey(pal, rgb, keep=0.0):
    """rgb → the theme's grey of the same lightness (with `keep` of its colour)."""
    lo, hi = pal["lo"], pal["hi"]
    L = max(0.0, min(1.0, _lum(rgb)))
    g = lo + (hi - lo) * L ** 1.2
    out = (g, g, g)
    if pal.get("tint"):
        t = hx(pal["tint"])
        tl = max(_lum(t), 1e-4)
        out = _mix(out, tuple(min(1.0, g * t[i] / tl) for i in range(3)), 0.25)
    if keep > 0:
        out = _mix(out, rgb, keep)
    return out


def _is_colour(p):
    return p.type == 'FLOAT' and p.subtype in {'COLOR', 'COLOR_GAMMA'} and p.array_length in (3, 4)


def _walk(pal, struct, depth=0):
    if struct is None or depth > 4:
        return
    for p in struct.bl_rna.properties:
        n = p.identifier
        if n in SKIP:
            continue
        if _is_colour(p):
            try:
                cur = tuple(getattr(struct, n))
            except AttributeError:
                continue
            g = _grey(pal, cur[:3], KEEP_SAT.get(n, 0.0))
            try:
                setattr(struct, n, g if len(cur) == 3 else (*g, cur[3]))
            except (AttributeError, TypeError, ValueError):
                pass
        elif p.type == 'POINTER':
            try:
                _walk(pal, getattr(struct, n), depth + 1)
            except AttributeError:
                pass


def _set(obj, name, col):
    if obj is None or not hasattr(obj, name):
        return
    cur = getattr(obj, name)
    try:
        if isinstance(col, (int, float)):
            setattr(obj, name, col)
        elif len(cur) == 3:
            setattr(obj, name, tuple(col)[:3])
        else:
            setattr(obj, name, tuple(col) if len(col) == 4 else (*col, 1.0))
    except (TypeError, ValueError, AttributeError):
        pass


def apply_theme(key, theme=None):
    pal = THEMES[key]
    theme = theme or bpy.context.preferences.themes[0]
    try:
        bpy.ops.preferences.reset_default_theme()
    except RuntimeError:
        pass
    _walk(pal, theme)

    BG, PANEL, CARD, HOVER, LINE = (hx(pal[k]) for k in ("bg", "panel", "card", "hover", "line"))
    TXT, MUTED, DIM, ACC, SEL, SELT = (hx(pal[k]) for k in ("text", "muted", "dim", "accent", "sel", "sel_text"))

    # interface
    ui = theme.user_interface
    for n, c in (("panel_back", PANEL), ("panel_sub_back", CARD), ("panel_header", PANEL), ("panel_outline", LINE),
                 ("panel_title", TXT), ("panel_text", TXT), ("panel_active", MUTED), ("editor_border", BG),
                 ("editor_outline", LINE), ("editor_outline_active", DIM), ("widget_text_cursor", ACC),
                 ("link", MUTED), ("gizmo_hi", ACC), ("gizmo_primary", TXT), ("gizmo_secondary", MUTED),
                 ("gizmo_view_align", TXT), ("transparent_checker_primary", CARD),
                 ("transparent_checker_secondary", HOVER)):
        _set(ui, n, c)
    _set(ui, "icon_saturation", 0.0)          # Blender's own icons in grey too
    _set(ui, "menu_shadow_fac", 0.6)
    _set(ui, "menu_shadow_width", 14)
    _set(ui, "widget_emboss", (0, 0, 0, 0))
    _set(ui, "panel_roundness", 0.45)
    for n in [p.identifier for p in ui.bl_rna.properties if p.identifier.startswith("wcol_")]:
        w = getattr(ui, n)
        inner = CARD
        if n in {"wcol_box", "wcol_menu_back", "wcol_tooltip", "wcol_pie_menu", "wcol_list_item"}:
            inner = PANEL
        elif n in {"wcol_text", "wcol_num", "wcol_numslider"}:
            inner = _mix(CARD, BG, 0.45)      # fields sit a little deeper than buttons
        elif n == "wcol_tab":
            inner = BG
        _set(w, "inner", (*inner, 1.0))
        _set(w, "inner_sel", (*(PANEL if n == "wcol_tab" else SEL), 1.0))
        _set(w, "outline", (*LINE, 1.0))
        _set(w, "outline_sel", (*(ACC if pal["invert"] else DIM), 1.0))
        _set(w, "text", TXT if n != "wcol_box" else MUTED)
        _set(w, "text_sel", TXT if n == "wcol_tab" else SELT)
        if n in {"wcol_numslider", "wcol_progress"}:
            _set(w, "item", (*(_mix(SEL, ACC, 0.15) if not pal["invert"] else MUTED), 1.0))
        elif n in {"wcol_option", "wcol_toggle"}:
            _set(w, "item", (*(BG if pal["invert"] else ACC), 1.0))
        elif n in {"wcol_menu_item", "wcol_list_item"}:
            _set(w, "item", (*MUTED, 1.0))
        if n == "wcol_option":
            _set(w, "inner_sel", (*(ACC if pal["invert"] else SEL), 1.0))
        if n == "wcol_tooltip":
            _set(w, "text", MUTED)
            _set(w, "text_sel", TXT)
        if hasattr(w, "show_shaded"):
            w.show_shaded = False
        _set(w, "roundness", 0.35)

    # every editor: background, header, text
    for p in theme.bl_rna.properties:
        sec = getattr(theme, p.identifier, None) if p.type == 'POINTER' else None
        sp = getattr(sec, "space", None)
        if sp is None:
            continue
        _set(sp, "back", BG)
        _set(sp, "header", BG)
        _set(sp, "text", MUTED)
        _set(sp, "text_hi", TXT)
        _set(sp, "button", PANEL)
        _set(sp, "button_text", TXT)
        _set(sp, "button_text_hi", ACC)
        _set(sp, "navigation_bar", BG)
        _set(sp, "execution_buts", BG)
        _set(sp, "tab_active", PANEL)
        _set(sp, "tab_inactive", BG)
        _set(sp, "tab_back", BG)
        _set(sp, "tab_outline", LINE)
        sl = getattr(sec, "space_list", None)
        if sl is not None:
            _set(sl, "list", PANEL)
            _set(sl, "list_title", TXT)
            _set(sl, "list_text", MUTED)
            _set(sl, "list_text_hi", TXT)
    regs = getattr(theme, "regions", None)
    if regs is not None:
        _set(getattr(regs, "sidebars", None), "back", (*PANEL, 0.96))
        _set(getattr(regs, "sidebars", None), "tab_back", BG)
        _set(getattr(regs, "channels", None), "back", PANEL)
        _set(getattr(regs, "scrubbing", None), "back", BG)
        _set(getattr(regs, "asset_shelf", None), "back", (*PANEL, 0.96))
        _set(getattr(regs, "asset_shelf", None), "header_back", BG)

    # the 3D view: a soft radial vignette, quiet grid, white selection
    v = theme.view_3d
    g = v.space.gradients
    try:
        g.background_type = 'RADIAL'
    except (TypeError, AttributeError):
        pass
    _set(g, "high_gradient", hx(pal["vp_hi"]))
    _set(g, "gradient", hx(pal["vp_lo"]))
    gr = hx(pal["grid"])
    for n, c in (("grid", (*gr, 0.55)), ("grid_major", (*_mix(gr, TXT, 0.08), 0.7)),
                 ("wire", _mix(DIM, MUTED, 0.3)), ("wire_edit", DIM), ("object_selected", _mix(MUTED, TXT, 0.55)),
                 ("object_active", ACC), ("camera", MUTED), ("empty", MUTED), ("light", (*MUTED, 0.3)),
                 ("speaker", MUTED), ("vertex", _mix(DIM, MUTED, 0.5)), ("vertex_select", ACC),
                 ("edge_select", _mix(TXT, ACC, 0.5)), ("edge_mode_select", (*ACC, 1.0)),
                 ("face", (*TXT, 0.035)), ("face_select", (*ACC, 0.16)), ("face_mode_select", (*ACC, 0.22)),
                 ("editmesh_active", (*ACC, 0.6)), ("face_back", (*hx("8a8a8a"), 0.4)),
                 ("face_front", (*hx("d0d0d0"), 0.0)), ("transform", ACC), ("view_overlay", TXT),
                 ("clipping_border_3d", (*CARD, 1.0)), ("bone_pose", MUTED), ("bone_pose_active", ACC),
                 ("bone_solid", _mix(DIM, MUTED, 0.5)), ("nurb_sel_uline", ACC), ("nurb_sel_vline", TXT),
                 ("nurb_uline", DIM), ("nurb_vline", MUTED), ("camera_path", DIM), ("text_grease_pencil", MUTED),
                 ("gp_vertex_select", ACC)):
        _set(v, n, c)
    _set(v, "grid_axis_brightness", 0.5) if hasattr(v, "grid_axis_brightness") else None

    # outliner, nodes, properties
    o = theme.outliner
    for n, c in (("selected_highlight", HOVER), ("active", SEL if not pal["invert"] else hx("3a3a3a")),
                 ("selected_object", MUTED), ("active_object", ACC), ("edited_object", TXT),
                 ("row_alternate", (*TXT, 0.018)), ("match", ACC)):
        _set(o, n, c)
    nd = theme.node_editor
    for n, c in (("node_selected", MUTED), ("node_active", ACC), ("wire", DIM), ("wire_select", ACC),
                 ("wire_inner", MUTED), ("grid", LINE), ("node_backdrop", (*CARD, 1.0)), ("node_outline", LINE),
                 ("frame_node", (*PANEL, 0.6))):
        _set(nd, n, c)
    _set(theme.properties, "match", ACC)

    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            a.tag_redraw()
    return pal


def panel_palette(key):
    """Colours for the Mako panel itself, so it matches the theme."""
    pal = THEMES.get(key)
    if pal is None:
        return None
    return {k: pal[k] for k in ("bg", "panel", "card", "hover", "line", "text", "muted", "dim", "accent", "sel")}


def saved_theme(context=None):
    context = context or bpy.context
    try:
        return context.preferences.addons[__package__].preferences.mako_theme
    except (KeyError, AttributeError):
        return ""


class MODPRO_OT_mako_theme(bpy.types.Operator):
    """Give Blender's whole interface a dark monochrome Mako theme (Default: back to Blender's own theme)"""
    bl_idname = "modpro.mako_theme"
    bl_label = "Mako Theme"

    theme: StringProperty(name="Theme", default="MONO")

    @classmethod
    def description(cls, context, props):
        if props.theme == "DEFAULT":
            return "Back to Blender's own theme (also undoes theme changes you made by hand)"
        t = THEMES.get(props.theme)
        return f"{t['name']}: {t['blurb']}" if t else "Mako theme"

    def execute(self, context):
        from . import panel as P
        if self.theme == "DEFAULT":
            bpy.ops.preferences.reset_default_theme()
            key = ""
        elif self.theme in THEMES:
            apply_theme(self.theme, context.preferences.themes[0])
            key = self.theme
        else:
            return {'CANCELLED'}
        try:
            context.preferences.addons[__package__].preferences.mako_theme = key
        except (KeyError, AttributeError):
            pass
        P.set_palette(panel_palette(key))
        self.report({'INFO'}, f"Theme: {THEMES[key]['name']}" if key else "Theme: Blender default")
        return {'FINISHED'}


classes = (MODPRO_OT_mako_theme,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
