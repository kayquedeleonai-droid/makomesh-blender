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


# Every tile of the panel shows a clip: what the tool does to a part, or a small drawing for the ones that open, save
# or set something. The exception are the Library's materials, whose swatches show their own preview.
# tools/make_explainers.py makes them; tests/test_v88_tooltips.py checks that none is missing.
NO_CLIP = {
    "picture tip": ("modpro.lib_material",),
    "the user's own": ("modpro.kit_add",),            # a kit shows its thumbnail
}


# single tiles still without a clip (a known gap, not a rule): the generator can't show them yet.
# key -> why. Empty since 0.82: Emboss Logo, Clear Fillet and Sweep › My Profile got their clips.
PENDING = {}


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
