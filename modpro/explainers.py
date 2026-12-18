"""Animated explainers for the Mako panel's tooltips (optional, easy to remove).

Each explainer is a horizontal strip of frames (PNG) in the add-on's `explainers` folder, named after the tool
(see key()). To remove them all: turn off Preferences → Mako → Animated tooltips, or delete the folder."""

import os

DIR = os.path.join(os.path.dirname(__file__), "explainers")
FRAME_ASPECT = 1.6          # frame width / height
FPS = 8.0


def key(idname, props=None):
    """File name (without .png) for a tool and its settings."""
    parts = [idname]
    for k in sorted(props or {}):
        v = props[k]
        if isinstance(v, (str, int, bool)) or v is None:
            parts.append(f"{k}-{v}")
    return "-".join(parts).replace(".", "_").replace(" ", "")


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
