# Mako Mesh — Colour icons and section colours
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako colour icons (one colour set per section)."""

import os
import bpy
import bpy.utils.previews

_pcoll = None
ICON_DIR = os.path.join(os.path.dirname(__file__), "icons")

# section -> (number, title, RGBA colour for the balloon / drawings)
SECTIONS = {
    "criar": (1, "Create", (0.24, 0.55, 0.99, 1)),
    "curvas": (2, "Curves", (0.02, 0.71, 0.83, 1)),
    "origem": (3, "Origin", (0.98, 0.80, 0.08, 1)),
    "espalhar": (3.2, "Scatter", (0.20, 0.85, 0.65, 1)),
    "alinhar": (3.5, "Align", (0.38, 0.65, 0.98, 1)),
    "editar": (4, "Edit", (0.96, 0.62, 0.04, 1)),
    "simetria": (5, "Symmetry", (0.55, 0.36, 0.96, 1)),
    "cortes": (6, "Cuts", (0.94, 0.27, 0.27, 1)),
    "deformar": (7, "Deform", (0.08, 0.72, 0.65, 1)),
    "acabamento": (8, "Hard S", (0.13, 0.77, 0.37, 1)),
    "sculpt": (9, "Sculpt", (0.93, 0.28, 0.60, 1)),
    "retopo": (9.5, "Retopo", (0.38, 0.65, 0.98, 1)),
    "sim": (10, "Simulation", (0.64, 0.90, 0.21, 1)),
    "rig": (11, "Rig", (0.31, 0.27, 0.90, 1)),
    "natureza": (12, "Nature", (0.63, 0.38, 0.03, 1)),
    "medida": (13, "Measure, Scale & References", (0.80, 0.84, 0.88, 1)),
    "visual": (14, "Display", (0.39, 0.45, 0.55, 1)),
    "biblioteca": (15, "Library", (0.91, 0.47, 0.98, 1)),
}


def icon(name):
    """icon_value of the icon; 0 if it does not exist (Blender then shows no icon)."""
    if _pcoll is None:
        return 0
    item = _pcoll.get(name)
    return item.icon_id if item else 0


def register():
    global _pcoll
    _pcoll = bpy.utils.previews.new()
    if os.path.isdir(ICON_DIR):
        for f in sorted(os.listdir(ICON_DIR)):
            if f.endswith(".png"):
                _pcoll.load(f[:-4], os.path.join(ICON_DIR, f), 'IMAGE')


def unregister():
    global _pcoll
    if _pcoll is not None:
        bpy.utils.previews.remove(_pcoll)
        _pcoll = None
