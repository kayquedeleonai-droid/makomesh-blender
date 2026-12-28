# Mako Mesh — Maya-style keys: set up in one click, undone in one click
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Use Maya-style keys: one click to set up the keys a Maya modeler expects, and one click to go back.

What it changes (MAYA_CHANGES, shown in the operator's report and tooltip):
- Q / W / E / R: Select / Move / Rotate / Scale tools (3D View, Object and Edit Mode)
- 1 / 2 / 3: smooth preview off / cage + smooth / smooth (Mako preference "Smooth Preview keys")
- Alt + Left / Middle / Right mouse: orbit / pan / zoom (Mako preference "Maya navigation")
- F: frame selected, A: frame all (Mako preference "F = frame selected")
Revert restores the three Mako preferences to what they were and removes the Q/W/E/R keys. The previous values are
kept in a small file next to the Mako settings, so revert works after restarting Blender too.
"""

import json
import os
import tempfile
from types import SimpleNamespace

import bpy
from bpy.props import EnumProperty

MAYA_CHANGES = [
    "Q / W / E / R = Select / Move / Rotate / Scale tools",
    "1 / 2 / 3 = smooth preview (off / cage / smooth)",
    "Alt + mouse = orbit (left), pan (middle), zoom (right)",
    "F = frame selected, A = frame all",
]
TOOL_KEYS = (('Q', "builtin.select_box"), ('W', "builtin.move"), ('E', "builtin.rotate"), ('R', "builtin.scale"))
KEYMAPS = ("Object Mode", "Mesh")
PREF_KEYS = {"maya_nav": True, "maya_frame": True, "smooth_keys": 'MAYA'}
_kmis = []
_fallback = []        # keys added without the add-on preferences (scripts / background)


def _state_path():
    try:
        folder = bpy.utils.extension_path_user(__package__, path="", create=True)
    except Exception:
        folder = os.path.join(tempfile.gettempdir(), "mako")
        os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "maya_keys.json")


def load_state():
    try:
        with open(_state_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(d):
    try:
        with open(_state_path(), "w") as f:
            json.dump(d, f)
    except OSError:
        pass


def is_active():
    return bool(load_state().get("active"))


def _prefs():
    from .marking import get_prefs
    return get_prefs()


def _extrude_ctrl(on):
    """Maya: E = Rotate tool, so Mako's extrude step (E) moves to Ctrl+E while the Maya keys are on."""
    try:
        from . import interactive
        for _km, kmi in interactive.addon_keymaps:
            if kmi.idname == "modpro.step_drag" and kmi.type == 'E':
                kmi.ctrl = on
    except (ReferenceError, RuntimeError, ImportError):
        pass


def add_tool_keys():
    remove_tool_keys()
    _extrude_ctrl(True)
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return 0
    for name in KEYMAPS:
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        for key, tool in TOOL_KEYS:
            kmi = km.keymap_items.new("wm.tool_set_by_id", key, 'PRESS')
            kmi.properties.name = tool
            _kmis.append((km, kmi))
    return len(_kmis)


def remove_tool_keys():
    if _kmis:
        _extrude_ctrl(False)
    for km, kmi in _kmis:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _kmis.clear()


def apply(context=None):
    """Turn the Maya keys on. Returns the list of changes."""
    st = load_state()
    prefs = _prefs()
    if not st.get("active"):
        prev = {k: getattr(prefs, k) for k in PREF_KEYS} if prefs is not None else {}
        st = {"active": True, "prev": prev}
    else:
        st["active"] = True
    _save_state(st)
    if prefs is not None:
        for k, v in PREF_KEYS.items():
            if getattr(prefs, k) != v:
                setattr(prefs, k, v)          # their update rebuilds Mako's keys
    else:
        from . import smooth, marking
        smooth.add_keymaps('MAYA')
        kc = bpy.context.window_manager.keyconfigs.addon
        if kc:
            n0 = len(marking.addon_keymaps)
            marking.add_nav_keymaps(kc, SimpleNamespace(maya_frame=True))
            _fallback.extend(marking.addon_keymaps[n0:])
            _tools_ring_ctrl(True)            # Alt+Right drag is the zoom now: Tools ring on Ctrl+Alt+RMB
    add_tool_keys()
    try:                                      # B = soft selection, as in Maya
        bpy.context.scene.modpro_soft_bkey = True
    except AttributeError:
        pass
    _sync_b()
    return MAYA_CHANGES


def revert(context=None):
    st = load_state()
    prefs = _prefs()
    prev = st.get("prev", {})
    if prefs is not None:
        for k in PREF_KEYS:
            if k in prev and getattr(prefs, k) != prev[k]:
                setattr(prefs, k, prev[k])
    else:
        from . import smooth
        smooth.add_keymaps('ALT')
        for km, kmi in _fallback:
            try:
                km.keymap_items.remove(kmi)
            except (ReferenceError, RuntimeError):
                pass
        _fallback.clear()
        _tools_ring_ctrl(False)
    remove_tool_keys()
    _save_state({"active": False, "prev": prev})
    try:
        bpy.context.scene.modpro_soft_bkey = False     # B back to Blender's box select
    except AttributeError:
        pass
    _sync_b()


def _sync_b():
    try:
        from . import softsel
        softsel.sync_bkey()
    except Exception:
        pass


def _tools_ring_ctrl(on):
    """Without add-on preferences (scripts): move the Alt+RMB Tools ring off Maya's Alt+RMB zoom."""
    try:
        from . import marking
        for _km, kmi in marking.addon_keymaps:
            if kmi.idname == "modpro.marking_menu" and kmi.type == 'RIGHTMOUSE' and kmi.alt:
                kmi.ctrl = on
    except (ReferenceError, RuntimeError, ImportError):
        pass


class MODPRO_OT_maya_keys(bpy.types.Operator):
    """Use Maya-style keys: Q/W/E/R tools, 1/2/3 smooth preview, Alt + mouse navigation, F frame selected.
Revert puts your previous keys back"""
    bl_idname = "modpro.maya_keys"
    bl_label = "Use Maya-Style Keys"
    bl_options = {'REGISTER'}

    action: EnumProperty(name="Action", default='TOGGLE', items=[
        ('TOGGLE', "Toggle", "Turn the Maya keys on, or back off"),
        ('APPLY', "Use Maya Keys", "Q/W/E/R tools, 1/2/3 smooth preview, Alt navigation, F frame"),
        ('REVERT', "Revert", "Put the previous keys back")])

    @classmethod
    def description(cls, context, props):
        on = is_active()
        if props.action == 'REVERT' or (props.action == 'TOGGLE' and on):
            return "Maya keys are on: click to put your previous keys back"
        return "Use Maya-style keys:\n• " + "\n• ".join(MAYA_CHANGES) + "\nClick again to revert"

    def execute(self, context):
        a = self.action
        if a == 'TOGGLE':
            a = 'REVERT' if is_active() else 'APPLY'
        if a == 'APPLY':
            apply(context)
            self.report({'INFO'}, "Maya keys on: " + " · ".join(MAYA_CHANGES))
        else:
            revert(context)
            self.report({'INFO'}, "Maya keys off: your previous keys are back")
        return {'FINISHED'}


classes = (MODPRO_OT_maya_keys,)


def _restore_on_start():
    try:
        if is_active():
            add_tool_keys()
        _sync_b()
    except Exception:
        pass
    return None


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if not bpy.app.background:
        bpy.app.timers.register(_restore_on_start, first_interval=0.5)


def unregister():
    if bpy.app.timers.is_registered(_restore_on_start):
        bpy.app.timers.unregister(_restore_on_start)
    remove_tool_keys()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
