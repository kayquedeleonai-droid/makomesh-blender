# Mako Mesh — Recovery saves during long modal sessions
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Recovery saves during long modal sessions.

Blender's own autosave skips every time a modal operator is running (it retries 10 ms later, forever), so an hour of
Quad Draw is never autosaved. While a Mako modal tool says it is running (session_begin / session_end), a light
timer writes a recovery copy every N minutes with save_as_mainfile(copy=True): the open file, its name and its
"unsaved" state stay as they are. Copies go to <temp>/mako_recovery/<file>_recovery_<k>.blend (two, rotating).

Ctrl+S inside a modal: handle_save_key(op, context, event) saves the file safely (edit-mode data flushed first; an
unsaved file gets a recovery copy instead of a file browser opening under the tool) and returns True when it took
the key, so the tool stays running.

Integration in a modal tool (Quad Draw: see the report):
    invoke:  autosave.session_begin("quad_draw")
    modal:   if autosave.handle_save_key(self, context, event): return {'RUNNING_MODAL'}
    finish:  autosave.session_end("quad_draw")
"""
import os
import tempfile
import time

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, IntProperty

SETTINGS = {"enabled": True, "minutes": 3.0, "copies": 2, "check_s": 15.0}
_sessions = {}          # name -> start time
_state = {"last": 0.0, "k": 0, "saves": 0, "last_path": "", "last_error": ""}


def session_begin(name="modal"):
    """A modal tool started: recovery saves run while any session is open."""
    if not _sessions:
        _state["last"] = time.time()           # first copy N minutes after the start, not right away
    _sessions[name] = time.time()
    _ensure_timer()


def session_end(name="modal"):
    _sessions.pop(name, None)


def active():
    return bool(_sessions)


def _recovery_root():
    """Blender's Temporary Files folder when the user set one (Preferences > File Paths), else Mako's own user
    folder (it survives a reboot, unlike /tmp on Linux), else the system temp folder."""
    try:
        t = bpy.context.preferences.filepaths.temporary_directory
        if t:
            t = bpy.path.abspath(t)
            if os.path.isdir(t):
                return t
    except Exception:
        pass
    try:
        return bpy.utils.extension_path_user(__package__, path="", create=True)
    except Exception:
        return tempfile.gettempdir()


def recovery_dir():
    d = os.path.join(_recovery_root(), "mako_recovery")
    try:
        os.makedirs(d, exist_ok=True)
    except OSError:
        d = os.path.join(tempfile.gettempdir(), "mako_recovery")
        os.makedirs(d, exist_ok=True)
    return d


def recovery_path(k=None):
    """<file>_<tag>_recovery_<k>.blend. The tag tells files apart: a hash of the file's full path (two
    'model.blend' in different folders don't share copies) or, for a file never saved, this Blender's process
    (two Blenders with unsaved work don't overwrite each other)."""
    import hashlib
    if bpy.data.filepath:
        base = os.path.splitext(os.path.basename(bpy.data.filepath))[0]
        tag = hashlib.sha1(os.path.abspath(bpy.data.filepath).encode("utf-8", "replace")).hexdigest()[:8]
    else:
        base, tag = "untitled", f"pid{os.getpid()}"
    k = _state["k"] if k is None else k
    return os.path.join(recovery_dir(), f"{base}_{tag}_recovery_{k % max(1, SETTINGS['copies'])}.blend")


def _flush_edit(context=None):
    """Edit-mode meshes into their data (what's drawn so far goes into the copy; the edit session goes on)."""
    ctx = context or bpy.context
    for o in getattr(ctx, "objects_in_mode", None) or []:
        try:
            o.update_from_editmode()
        except Exception as ex:                 # the copy would miss this Edit Mode work: keep a trace
            try:
                from .support import log_error
                log_error(f"recovery copy: Edit Mode data of {o.name}", ex)
            except Exception:
                pass


def _override():
    wm = bpy.context.window_manager
    win = wm.windows[0] if wm and len(wm.windows) else None
    return {"window": win} if win is not None else {}


def save_recovery(context=None):
    """Write a recovery copy now. Returns its path (or '' if it failed)."""
    _flush_edit(context)
    path = ""
    for k in range(_state["k"], _state["k"] + max(2, SETTINGS["copies"]) + 1):
        p = recovery_path(k)
        try:
            with bpy.context.temp_override(**_override()):
                r = bpy.ops.wm.save_as_mainfile(filepath=p, copy=True, check_existing=False, compress=True)
        except Exception as ex:                 # never break the tool that is running (a path in use: the next)
            _state["last_error"] = str(ex)
            continue
        if 'FINISHED' in r:
            path = p
            _state["k"] = k
            break
    if not path:
        return ""
    _state["k"] += 1
    _state["saves"] += 1
    _state["last_path"] = path
    _state["last"] = time.time()
    return path


def tick(now=None):
    """Timer body: save when a session is running and the interval is up. Returns the next call delay."""
    now = time.time() if now is None else now
    if not _sessions:
        return None                             # no tool running: the timer stops (session_begin restarts it)
    if not SETTINGS["enabled"]:
        return SETTINGS["check_s"]
    if now - _state["last"] >= SETTINGS["minutes"] * 60.0:
        save_recovery()
    return SETTINGS["check_s"]


def _timer():
    try:
        return tick()
    except Exception:
        return SETTINGS["check_s"] if _sessions else None


def _ensure_timer():
    try:
        if not bpy.app.timers.is_registered(_timer):
            bpy.app.timers.register(_timer, first_interval=SETTINGS["check_s"], persistent=True)
    except Exception:
        pass


def handle_save_key(op, context, event):
    """Ctrl+S (Cmd+S) inside a modal tool: save without leaving it. True = the key was used."""
    if event.type != 'S' or event.value != 'PRESS' or not (event.ctrl or getattr(event, "oskey", False)) \
            or event.alt:
        return False
    if event.shift:                             # Save As needs the file browser: not under a running tool
        _report(op, {'WARNING'}, "Save As: finish the tool first (a recovery copy was written)")
        save_recovery(context)
        return True
    _flush_edit(context)
    if bpy.data.is_saved and bpy.data.filepath:
        try:
            with context.temp_override(**_override()):
                bpy.ops.wm.save_mainfile(filepath=bpy.data.filepath, check_existing=False)
            _report(op, {'INFO'}, f"Saved {os.path.basename(bpy.data.filepath)}")
        except Exception as ex:
            p = save_recovery(context)
            _report(op, {'WARNING'}, f"Couldn't save ({ex}); recovery copy: {p}")
    else:
        p = save_recovery(context)
        _report(op, {'WARNING'}, f"File never saved: recovery copy at {p} (Ctrl+S again after the tool to pick a "
                                 "name)")
    return True


def _report(op, kind, msg):
    try:
        op.report(kind, msg)
    except Exception:
        print("Mako:", msg)


@persistent
def _on_load(_dummy=None):
    _sessions.clear()                          # a new file: no tool is running in it


def _upd(self, context):
    SETTINGS["enabled"] = bool(self.modpro_autosave)
    SETTINGS["minutes"] = float(self.modpro_autosave_minutes)


def register():
    bpy.types.WindowManager.modpro_autosave = BoolProperty(
        name="Recovery Saves", default=True, update=_upd,
        description="While Quad Draw or another Mako tool runs, save a recovery copy every few minutes "
                    "(Blender's own autosave waits until the tool ends)")
    bpy.types.WindowManager.modpro_autosave_minutes = IntProperty(
        name="Every (min)", default=3, min=1, max=60, update=_upd)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    try:
        if bpy.app.timers.is_registered(_timer):
            bpy.app.timers.unregister(_timer)
    except Exception:
        pass
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for p in ("modpro_autosave", "modpro_autosave_minutes"):
        if hasattr(bpy.types.WindowManager, p):
            delattr(bpy.types.WindowManager, p)
