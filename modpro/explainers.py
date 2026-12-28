# Mako Mesh — Animated explainers for the panel's tooltips
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Animated explainers for the Mako panel's tooltips (optional, easy to remove).

Each explainer is a horizontal strip of frames (PNG) in the add-on's `explainers` folder, named after the tool
(see key()). To remove them all: turn off Preferences → Mako → Animated tooltips, or delete the folder."""

import os

DIR = os.path.join(os.path.dirname(__file__), "explainers")
FPS = 8.0


def key(idname, props=None):
    """File name (without .png) for a tool and its settings."""
    parts = [idname]
    for k in sorted(props or {}):
        v = props[k]
        if isinstance(v, (str, int, bool)) or v is None:
            parts.append(f"{k}-{v}")
    return "-".join(parts).replace(".", "_").replace(" ", "")


# Tools that show no clip, on purpose (the art director's rule: a clip only when the tool changes the model you
# see; panel / app / file / report tools and pure settings don't get one, a still wouldn't say more than the text).
# tools/make_explainers.py makes a clip for every other visible tile; tests/test_v88_tooltips.py checks both lists.
NO_CLIP = {
    "UI": ("modpro.tour", "modpro.shortcut_sheet", "modpro.shortcuts", "modpro.bug_report", "modpro.feedback",
           "modpro.check_update", "modpro.smart_menu", "modpro.maya_keys", "wm.call_menu", "modpro.mako_theme",
           "modpro.reset_panel_layout", "modpro.reset_section_order", "modpro.edit_mesh", "modpro.soft_select",
           "modpro.live_all_tools", "modpro.scatter_drawer", "modpro.draw_cutter_adjust", "modpro.kit_save", "modpro.kit_add",
           "modpro.look_cycle"),
    "files": ("modpro.export", "modpro.export_usd_cage", "modpro.export_abc_cage", "modpro.bake",
              "modpro.bake_from_live"),
    "reports": ("modpro.check_mesh", "modpro.topo_guide", "modpro.topo_guide_report", "modpro.qc_run",
                "modpro.topo_lock", "modpro.ruler", "modpro.scale_check", "modpro.make_live"),
    "no visible change": ("modpro.cleanup", "modpro.apply_cutters", "modpro.scatter_realize", "modpro.crease_set_edit",
                          "modpro.sdf_apply"),
    "picture tip": ("modpro.lib_material",),          # the Library's swatches show their own preview
    # (the user's own kits, modpro.kit_add, show their thumbnails: listed under UI)
}


# single tiles still without a clip (a known gap, not a rule): the generator can't show them yet
PENDING = {"modpro_emboss-mode-RAISE-source-LOGO": "the raised logo doesn't show in the headless Workbench render",
           "modpro_variable_fillet-clear-True": "headless, Clear doesn't take the fillet off the demo part yet",
           "modpro_sweep-mode-ADD-profile-SELECTED": "headless, the sweep with your own profile renders empty"}


def wants_clip(idname, props=None):
    """False for the tools of NO_CLIP (by operator) and the PENDING tiles."""
    if props is not None and key(idname, props) in PENDING:
        return False
    return not any(idname in v for v in NO_CLIP.values())


def find(idname, props=None):
    """The explainer image key for this tool (exact settings first, then the tool alone), or None."""
    if not os.path.isdir(DIR):
        return None
    for k in (key(idname, props), key(idname)):
        if os.path.isfile(os.path.join(DIR, k + ".png")):
            return k
    return None


def enabled(context):
    a = context.preferences.addons.get(__package__)
    p = a.preferences if a is not None else None
    return getattr(p, "explainers", True) if p is not None else True
