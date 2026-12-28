# Mako Mesh — Favorite sets: named sets of the 8 favorites
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Favorite sets: named sets of the 8 favorites (Hard-surface, Retopo, Kitbash…).

The panel shows the active set's name as a small pill when the mouse is over the favorites row; the pill opens
the "Favorite sets" drawer (load a set, Update, Save as new…, Import…, Export…, Undo load; right-click a set:
rename · delete · Edit Mode tag). A set tagged for Edit Mode loads by itself on entering Edit Mode and the
previous favorites come back on leaving it (changes made meanwhile are kept as that set's working copy, never
thrown away).

The sets live in Mako's settings file (support.py, the one an update never overwrites), under "favorite_sets":
updating Mako with Blender open keeps them, and the drawer reads the file again after the reload. A set is
8 fixed slots (None: empty); a slot whose tool is not in this version shows as a ghost and keeps its key."""

import copy
import json
import os

import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

KEY = "favorite_sets"
FORMAT = "mako_favorites"
NAME_MAX = 32


def _fav(idname, **props):
    return {"idname": idname, "props": props} if props else idname


BUILTIN = {
    "Hard-surface": [_fav("modpro.smart_inset"), _fav("modpro.variable_bevel"), _fav("modpro.instant_cut"),
                     _fav("modpro.multicut"), _fav("modpro.panel_line"), _fav("modpro.support_loops"),
                     _fav("modpro.weld"), _fav("modpro.check_mesh")],
    "Retopo": [_fav("modpro.quad_draw"), _fav("modpro.retopo_relax"), _fav("modpro.smart_retopo"),
               _fav("modpro.make_live"), _fav("modpro.stick_to_live"), _fav("modpro.auto_symmetry"),
               _fav("modpro.topo_guide"), _fav("modpro.check_mesh")],
}

_cache = {}


def _L():
    from . import library as L
    return L


# ---------------------------------------------------------------------------
# the store (one key of the settings file)
# ---------------------------------------------------------------------------

def _clean_store(d):
    d = d if isinstance(d, dict) else {}
    L = _L()
    sets = d.get("sets") if isinstance(d.get("sets"), dict) else {}
    out = {"sets": {}, "order": [], "active": "", "edit": "", "undo": None, "work": {}, "back": None}
    for n, v in sets.items():
        if isinstance(n, str) and n.strip() and isinstance(v, list):
            out["sets"][n.strip()[:NAME_MAX]] = L.norm_slots(v)
    order = d.get("order") if isinstance(d.get("order"), list) else []
    out["order"] = [n for n in order if n in out["sets"]] + [n for n in out["sets"] if n not in order]
    for k in ("active", "edit"):
        if isinstance(d.get(k), str):
            out[k] = d[k]
    u = d.get("undo")
    if isinstance(u, dict) and isinstance(u.get("slots"), list):
        out["undo"] = {"slots": L.norm_slots(u["slots"]), "active": u.get("active") if isinstance(u.get("active"), str) else ""}
    if isinstance(d.get("work"), dict):
        out["work"] = {n: L.norm_slots(v) for n, v in d["work"].items() if isinstance(n, str) and isinstance(v, list)}
    b = d.get("back")
    if isinstance(b, dict) and isinstance(b.get("slots"), list):
        out["back"] = {"slots": L.norm_slots(b["slots"]), "active": b.get("active") if isinstance(b.get("active"), str) else "",
                       "set": b.get("set") if isinstance(b.get("set"), str) else ""}
    return out


def load():
    """The store, read from the settings file once and kept until we write it (or forget())."""
    if "data" in _cache:                 # (drawn every frame: no file system call once read)
        return _cache["data"]
    from . import support as SUP
    paths = tuple(SUP._settings_paths())
    try:
        raw = SUP.settings_get(KEY, {})
    except Exception:
        raw = {}
    data = _clean_store(raw)
    _cache.update(paths=paths, data=data)
    return data


def save(data):
    from . import support as SUP
    data = _clean_store(data)
    try:
        SUP.settings_put(KEY, data)
    except Exception as e:
        print("Mako favorite sets: could not save", e)
    _cache.update(paths=tuple(SUP._settings_paths()), data=data)
    _redraw()


def forget():
    _cache.clear()


def _redraw():
    try:
        from . import panel as P
        P.invalidate()
        P.hud.tag_redraw()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# reading sets
# ---------------------------------------------------------------------------

def is_builtin(name):
    return name in BUILTIN


def is_changed_builtin(name):
    return name in BUILTIN and name in load()["sets"]


def names():
    """Built-in sets first (in their order), then yours in the order you made them."""
    d = load()
    return list(BUILTIN) + [n for n in d["order"] if n not in BUILTIN]


def get(name):
    """The set's 8 slots, or None."""
    d = load()
    L = _L()
    if name in d["sets"]:
        return list(d["sets"][name])
    if name in BUILTIN:
        return L.norm_slots(copy.deepcopy(BUILTIN[name]))
    return None


def active():
    a = load()["active"]
    return a if get(a) is not None else ""


def edit_tag():
    e = load()["edit"]
    return e if get(e) is not None else ""


def _canon(it):
    if it is None:
        return None
    if isinstance(it, str):
        return it
    return _L().fav_key(it.get("idname", ""), it.get("props") or {})


def same(a, b):
    L = _L()
    return [_canon(i) for i in L.norm_slots(a)] == [_canon(i) for i in L.norm_slots(b)]


def current(context=None):
    L = _L()
    return L.norm_slots(L._fav_raw(context or bpy.context))


def dirty(context=None):
    """True when 1–8 changed since the active set was saved (the blue dot)."""
    a = active()
    return bool(a) and not same(current(context), get(a))


def state(context=None):
    """(active name, dirty, undo available): what the pill and the drawer show (also in the panel signature)."""
    try:
        return (active(), dirty(context), load()["undo"] is not None, edit_tag(), tuple(names()))
    except Exception:
        return ("", False, False, "", ())


def unique(name):
    name = (name or "").strip()[:NAME_MAX] or "My set"
    if get(name) is None:
        return name
    i = 2
    while get(f"{name} ({i})") is not None:
        i += 1
    return f"{name} ({i})"


# ---------------------------------------------------------------------------
# changing sets
# ---------------------------------------------------------------------------

def put(name, slots, make_active=False):
    """Saves slots as set `name` (new or updated). A built-in set updated becomes your version of it."""
    name = (name or "").strip()[:NAME_MAX]
    if not name:
        return None
    d = copy.deepcopy(load())
    d["sets"][name] = _L().norm_slots(slots)
    if name not in d["order"]:
        d["order"].append(name)
    d["work"].pop(name, None)
    if make_active:
        d["active"] = name
    save(d)
    return name


def update_active(context=None):
    a = active()
    if not a:
        return None
    return put(a, current(context), make_active=True)


def save_new(context, name):
    return put(unique(name), current(context), make_active=True)


def remember_undo(context=None):
    """Keeps the 8 favorites as they are now: the next load can be undone (one level; the preferences are not in
    Blender's Ctrl+Z)."""
    d = copy.deepcopy(load())
    d["undo"] = {"slots": current(context), "active": d["active"]}
    save(d)


def _apply(context, slots):
    _L().save_slots(context, slots)


def _ghosts(slots):
    L = _L()
    by = {e[0]: e for e in L._reg()}
    return sum(1 for it in slots if it is not None and L.is_ghost(L._entry_of(it, by)))


def load_set(context, name, undo=True, work=False):
    """Puts set `name` into 1–8. Returns a short message, or None when there is no such set."""
    slots = get(name)
    if slots is None:
        return None
    if work and name in load()["work"]:
        slots = list(load()["work"][name])
    if undo:
        remember_undo(context)
    _apply(context, slots)
    d = copy.deepcopy(load())
    d["active"] = name
    save(d)
    n = sum(1 for i in slots if i is not None)
    g = _ghosts(slots)
    return f"{name} loaded · {n} favorites" + (f" · {g} not in this version" if g else "")


def undo_load(context):
    d = copy.deepcopy(load())
    u = d.get("undo")
    if not u:
        return None
    _apply(context, u["slots"])
    d["active"] = u.get("active", "")
    d["undo"] = None
    save(d)
    return "Favorites put back"


def rename(old, new):
    new = (new or "").strip()[:NAME_MAX]
    d = copy.deepcopy(load())
    if not new or old not in d["sets"] or is_builtin(old) or get(new) is not None:
        return None
    d["sets"] = {(new if k == old else k): v for k, v in d["sets"].items()}
    d["order"] = [new if k == old else k for k in d["order"]]
    for k in ("active", "edit"):
        if d[k] == old:
            d[k] = new
    if old in d["work"]:
        d["work"][new] = d["work"].pop(old)
    save(d)
    try:                                            # profiles pointing at it follow the new name
        from . import gxui as U
        st = U.load()
        ch = False
        for p in (st.get("profiles") or {}).values():
            if isinstance(p, dict) and p.get("favorite_set") == old:
                p["favorite_set"] = new
                ch = True
        if ch:
            U.save(st)
    except Exception:
        pass
    return new


def delete(name):
    """Deletes your set; on a built-in you changed, your version goes (Reset to built-in). False otherwise."""
    d = copy.deepcopy(load())
    if name not in d["sets"]:
        return False
    del d["sets"][name]
    d["order"] = [n for n in d["order"] if n != name]
    d["work"].pop(name, None)
    if not is_builtin(name):
        for k in ("active", "edit"):
            if d[k] == name:
                d[k] = ""
    save(d)
    return True


def toggle_edit_tag(name):
    """Tags set `name` to load by itself in Edit Mode (one set at a time); again: untagged. Returns the tag."""
    if get(name) is None:
        return None
    d = copy.deepcopy(load())
    d["edit"] = "" if d["edit"] == name else name
    save(d)
    return d["edit"]


# ---------------------------------------------------------------------------
# the Edit Mode tag: switch on entering / leaving Edit Mode
# ---------------------------------------------------------------------------

def on_mode(context, old, new):
    """Called when the mode changes. Returns a short message when the favorites switched, else None."""
    tag = edit_tag()
    was_edit, is_edit = str(old).startswith("EDIT"), str(new).startswith("EDIT")
    if not tag or was_edit == is_edit:
        return None
    d = copy.deepcopy(load())
    if is_edit:
        if d["active"] == tag and not d["back"]:
            return None
        d["back"] = {"slots": current(context), "active": d["active"], "set": tag}
        save(d)
        msg = load_set(context, tag, undo=False, work=True)
        return msg and f"Edit Mode: {msg}"
    back = d.get("back")
    if not back:
        return None
    t = back.get("set") or tag
    cur = current(context)
    if get(t) is not None and not same(cur, get(t)):
        d["work"][t] = cur                          # changed in Edit Mode: kept as the set's working copy
    elif t in d["work"]:
        d["work"].pop(t, None)
    d["back"] = None
    d["active"] = back.get("active", "")
    save(d)
    _apply(context, back["slots"])
    name = back.get("active") or "your favorites"
    return f"{name} back"


_mode = {"last": None}


def _mode_tick():
    try:
        ctx = bpy.context
        m = ctx.mode
    except Exception:
        return 0.3
    last = _mode["last"]
    _mode["last"] = m
    if last is not None and last != m:
        try:
            msg = on_mode(ctx, last, m)
            if msg:
                from . import panel as P
                P.toast(msg, area=None)
        except Exception as e:
            print("Mako favorite sets:", e)
    return 0.3


# ---------------------------------------------------------------------------
# files: {"mako_favorites": 2, "sets": {name: [8 slots]}}; the v1 file ({"items": [...]}) is read too
# ---------------------------------------------------------------------------

def export_json(path, which=None):
    which = which or names()
    data = {FORMAT: 2, "sets": {n: get(n) for n in which if get(n) is not None}}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return list(data["sets"])


def import_json(path):
    """Adds the file's sets (a name you already have gets " (2)": nothing is overwritten; the very same set is
    skipped). Returns the names added."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    found = {}
    if isinstance(data, dict) and isinstance(data.get("sets"), dict):
        found = {n: v for n, v in data["sets"].items() if isinstance(n, str) and n.strip() and isinstance(v, list)}
    elif isinstance(data, dict) and isinstance(data.get("items"), list):
        found = {os.path.splitext(os.path.basename(path))[0] or "Imported": data["items"]}
    elif isinstance(data, list):
        found = {os.path.splitext(os.path.basename(path))[0] or "Imported": data}
    if not found:
        raise ValueError("not a Mako favorites file")
    got = []
    for n, v in found.items():
        cur = get(n.strip()[:NAME_MAX])
        if cur is not None and same(cur, v):
            continue                            # the very same set: nothing to add
        nn = unique(n)
        put(nn, v)
        got.append(nn)
    return got


# ---------------------------------------------------------------------------
# operators
# ---------------------------------------------------------------------------

def _toast(msg):
    try:
        from . import panel as P
        P.toast(msg)
    except Exception:
        pass


class MODPRO_OT_fav_set_load(bpy.types.Operator):
    """Put this set in your favorites 1–8 (Undo load brings the previous ones back)"""
    bl_idname = "modpro.fav_set_load"
    bl_label = "Load Favorite Set"
    bl_options = {'INTERNAL'}

    name: StringProperty(name="Set", description="The favorite set to load")

    def execute(self, context):
        msg = load_set(context, self.name)
        if msg is None:
            self.report({'WARNING'}, "No such set")
            return {'CANCELLED'}
        _toast(msg + " · Undo in the sets")
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class MODPRO_OT_fav_set_update(bpy.types.Operator):
    """Save your favorites 1–8 into the active set"""
    bl_idname = "modpro.fav_set_update"
    bl_label = "Update Favorite Set"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        n = update_active(context)
        if not n:
            self.report({'WARNING'}, "No set is active: use Save as new")
            return {'CANCELLED'}
        _toast(f"{n} updated")
        return {'FINISHED'}


class MODPRO_OT_fav_set_save(bpy.types.Operator):
    """Save your favorites 1–8 as a new set"""
    bl_idname = "modpro.fav_set_save"
    bl_label = "Save as New Set"
    bl_options = {'INTERNAL'}

    name: StringProperty(name="Name", description="The new set's name", default="My set")

    def invoke(self, context, event):
        self.name = unique(self.name)
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        n = save_new(context, self.name)
        if not n:
            return {'CANCELLED'}
        _toast(f"Saved as {n}")
        return {'FINISHED'}


class MODPRO_OT_fav_set_rename(bpy.types.Operator):
    """Rename this set"""
    bl_idname = "modpro.fav_set_rename"
    bl_label = "Rename Set"
    bl_options = {'INTERNAL'}

    name: StringProperty(options={'HIDDEN'})
    new_name: StringProperty(name="Name", description="The set's new name")

    def invoke(self, context, event):
        if is_builtin(self.name):
            self.report({'WARNING'}, "Built-in sets keep their name: Save as new to copy it")
            return {'CANCELLED'}
        self.new_name = self.name
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        n = rename(self.name, self.new_name)
        if not n:
            self.report({'WARNING'}, "That name is taken (or the set is built in)")
            return {'CANCELLED'}
        return {'FINISHED'}


class MODPRO_OT_fav_set_delete(bpy.types.Operator):
    """Delete this set (on a built-in set you changed: back to the built-in one)"""
    bl_idname = "modpro.fav_set_delete"
    bl_label = "Delete Set"
    bl_options = {'INTERNAL'}

    name: StringProperty(name="Set", description="The favorite set to delete")

    def execute(self, context):
        was = is_changed_builtin(self.name)
        if not delete(self.name):
            self.report({'WARNING'}, "Built-in sets can't be deleted")
            return {'CANCELLED'}
        _toast(f"{self.name} reset to built-in" if was else f"{self.name} deleted")
        return {'FINISHED'}


class MODPRO_OT_fav_set_edit_tag(bpy.types.Operator):
    """Load this set by itself in Edit Mode; leaving Edit Mode brings the previous favorites back"""
    bl_idname = "modpro.fav_set_edit_tag"
    bl_label = "Use in Edit Mode"
    bl_options = {'INTERNAL'}

    name: StringProperty(name="Set", description="The favorite set that loads in Edit Mode")

    def execute(self, context):
        t = toggle_edit_tag(self.name)
        if t is None:
            return {'CANCELLED'}
        _toast(f"{self.name} loads in Edit Mode" if t else f"{self.name}: Edit Mode tag off")
        return {'FINISHED'}


class MODPRO_OT_fav_set_undo(bpy.types.Operator):
    """Put back the favorites you had before the last load"""
    bl_idname = "modpro.fav_set_undo"
    bl_label = "Undo Load"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        msg = undo_load(context)
        if not msg:
            self.report({'WARNING'}, "Nothing to undo")
            return {'CANCELLED'}
        _toast(msg)
        return {'FINISHED'}


class MODPRO_OT_fav_set_export(bpy.types.Operator, ExportHelper):
    """Write your favorite sets to a file (another computer, or your team)"""
    bl_idname = "modpro.fav_set_export"
    bl_label = "Export Favorite Sets"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = "Mako Favorite Sets.json"
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        try:
            got = export_json(self.filepath)
        except OSError as e:
            self.report({'ERROR'}, f"Could not write the file: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"{len(got)} sets exported")
        return {'FINISHED'}


class MODPRO_OT_fav_set_import(bpy.types.Operator, ImportHelper):
    """Add favorite sets from a file (a name you have gets (2): nothing is overwritten)"""
    bl_idname = "modpro.fav_set_import"
    bl_label = "Import Favorite Sets"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def execute(self, context):
        try:
            got = import_json(self.filepath)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"Could not read the file: {e}")
            return {'CANCELLED'}
        _toast(f"{len(got)} sets imported")
        self.report({'INFO'}, f"{len(got)} sets imported: " + ", ".join(got))
        return {'FINISHED'}


_menu = {"name": ""}


def open_menu(name):
    _menu["name"] = name


class MODPRO_MT_fav_set(bpy.types.Menu):
    bl_idname = "MODPRO_MT_fav_set"
    bl_label = "Favorite Set"

    def draw(self, context):
        n = _menu["name"]
        lay = self.layout
        if get(n) is None:
            lay.label(text="No such set")
            return
        r = lay.row()
        r.enabled = not is_builtin(n)
        r.operator(MODPRO_OT_fav_set_rename.bl_idname, text="Rename…", icon='GREASEPENCIL').name = n
        r = lay.row()
        r.enabled = not is_builtin(n) or is_changed_builtin(n)
        r.operator(MODPRO_OT_fav_set_delete.bl_idname, text="Reset to built-in" if is_builtin(n) else "Delete",
                   icon='LOOP_BACK' if is_builtin(n) else 'TRASH').name = n
        lay.separator()
        lay.operator(MODPRO_OT_fav_set_edit_tag.bl_idname, text="Use in Edit Mode",
                     icon='CHECKBOX_HLT' if edit_tag() == n else 'CHECKBOX_DEHLT').name = n


classes = (MODPRO_OT_fav_set_load, MODPRO_OT_fav_set_update, MODPRO_OT_fav_set_save, MODPRO_OT_fav_set_rename,
           MODPRO_OT_fav_set_delete, MODPRO_OT_fav_set_edit_tag, MODPRO_OT_fav_set_undo, MODPRO_OT_fav_set_export,
           MODPRO_OT_fav_set_import, MODPRO_MT_fav_set)


def register():
    forget()                                    # an update with Blender open: read the file again
    for c in classes:
        bpy.utils.register_class(c)
    try:
        _mode["last"] = bpy.context.mode
    except Exception:
        _mode["last"] = None
    if not bpy.app.timers.is_registered(_mode_tick):
        bpy.app.timers.register(_mode_tick, first_interval=0.5, persistent=True)


def unregister():
    if bpy.app.timers.is_registered(_mode_tick):
        bpy.app.timers.unregister(_mode_tick)
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
    forget()
