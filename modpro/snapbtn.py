# Mako Mesh — The Pivot card's Snap button (Blender's own snapping settings)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""The Pivot's Snap button: reads and writes Blender's own snapping (scene.tool_settings), never a state of its
own. Shift Tab or Blender's header change it too, and the button follows on the next redraw.

The targets come from the snap_elements enum at runtime (bl_rna), so only what this Blender has is shown
(4.5 and later: snap_elements_base + snap_elements_individual; snap_elements is their union)."""

import bpy

ORDER = ("VERTEX", "EDGE", "FACE", "EDGE_MIDPOINT", "EDGE_PERPENDICULAR", "VOLUME", "INCREMENT", "GRID",
         "FACE_NEAREST")
CYCLE = ("VERTEX", "EDGE", "FACE", "INCREMENT")     # Alt+click on the target
SHORT = {"EDGE_PERPENDICULAR": "Perpendicular"}
GLYPH = {"VERTEX": "Vertex", "EDGE": "Edge", "FACE": "Face", "EDGE_MIDPOINT": "Edge Center",
         "EDGE_PERPENDICULAR": "Perpendicular", "VOLUME": "Volume", "INCREMENT": "Increment", "GRID": "Grid",
         "FACE_NEAREST": "Face Nearest", "FACE_PROJECT": "Face Project", "FACE_MIDPOINT": "Face",
         "ORIGIN": "Vertex"}
BASES = ("CLOSEST", "CENTER", "MEDIAN", "ACTIVE")
_avail = []


def _enum(prop):
    try:
        p = bpy.types.ToolSettings.bl_rna.properties[prop]
        return [(i.identifier, i.name) for i in p.enum_items]
    except (KeyError, AttributeError):
        return []


def available():
    """[(identifier, label)] of the targets the drawer offers, in the panel's order, only those this Blender has."""
    if not _avail:
        have = dict(_enum("snap_elements") or (_enum("snap_elements_base") + _enum("snap_elements_individual")))
        _avail.extend((k, SHORT.get(k, have[k])) for k in ORDER if k in have)
    return list(_avail)


def label(ident):
    return dict(available()).get(ident) or SHORT.get(ident) or ident.replace("_", " ").title()


def _ts(context):
    try:
        return (context or bpy.context).scene.tool_settings
    except AttributeError:
        return None


def elements(ts):
    if ts is None:
        return set()
    try:
        return set(ts.snap_elements)
    except (AttributeError, TypeError):
        return set(getattr(ts, "snap_elements_base", set())) | set(getattr(ts, "snap_elements_individual", set()))


def _set_elements(ts, els):
    try:
        ts.snap_elements = set(els)
    except (AttributeError, TypeError):
        base = {e for e in els if e not in {"FACE_PROJECT", "FACE_NEAREST"}}
        ts.snap_elements_base = base or {"INCREMENT"}
        ts.snap_elements_individual = set(els) - base


def live_on(context):
    try:
        from .live import live_object
        return live_object(context) is not None
    except Exception:
        return False


def mode_ok(context):
    m = getattr(context, "mode", "OBJECT")
    return m == "OBJECT" or m.startswith("EDIT") or m == "POSE"


def state(context):
    """dict(on, els (in panel order), target, align, backface, live, ok): what the button and drawer show."""
    ts = _ts(context)
    els = elements(ts)
    order = [k for k, _l in available()] + ["FACE_PROJECT", "ORIGIN", "FACE_MIDPOINT"]
    return dict(on=bool(getattr(ts, "use_snap", False)), els=[k for k in order if k in els] or sorted(els),
                target=getattr(ts, "snap_target", "CLOSEST"), align=bool(getattr(ts, "use_snap_align_rotation", False)),
                backface=bool(getattr(ts, "use_snap_backface_culling", False)), live=live_on(context),
                ok=mode_ok(context))


def sig(context):
    st = state(context)
    return (st["on"], tuple(st["els"]), st["target"], st["align"], st["backface"], st["live"], st["ok"])


def summary(context):
    """'on · Vertex + Edge Center' — the row caption while the button is hovered."""
    st = state(context)
    if not st["ok"]:
        return "Snap works in Object and Edit Mode"
    if st["live"]:
        return "held by Live · Face Project"
    names = " + ".join(label(e) for e in st["els"][:2]) + (f" +{len(st['els']) - 2}" if len(st["els"]) > 2 else "")
    return ("on" if st["on"] else "off") + (f" · {names}" if names else "")


def toggle(context):
    ts = _ts(context)
    if ts is None:
        return None
    ts.use_snap = not ts.use_snap
    return ts.use_snap


def pick(context, ident, add=False):
    """Click: only this target. Shift+click (add): add or take it away (one target always stays)."""
    ts = _ts(context)
    if ts is None or live_on(context):
        return None
    els = elements(ts)
    if add:
        els = (els - {ident}) if ident in els and len(els) > 1 else (els | {ident})
    else:
        els = {ident}
    _set_elements(ts, els)
    return els


def cycle(context):
    """Alt+click: Vertex › Edge › Face › Increment (from anything else: Vertex)."""
    ts = _ts(context)
    if ts is None or live_on(context):
        return None
    cyc = [k for k in CYCLE if k in dict(available())] or ["INCREMENT"]
    els = elements(ts)
    cur = next(iter(els)) if len(els) == 1 else None
    nxt = cyc[(cyc.index(cur) + 1) % len(cyc)] if cur in cyc else cyc[0]
    _set_elements(ts, {nxt})
    return nxt


def set_base(context, v):
    ts = _ts(context)
    if ts is None or live_on(context) or v not in BASES:
        return None
    ts.snap_target = v
    return v


def toggle_opt(context, which):
    ts = _ts(context)
    prop = {"align": "use_snap_align_rotation", "backface": "use_snap_backface_culling"}.get(which)
    if ts is None or prop is None or live_on(context):
        return None
    setattr(ts, prop, not getattr(ts, prop))
    return getattr(ts, prop)

