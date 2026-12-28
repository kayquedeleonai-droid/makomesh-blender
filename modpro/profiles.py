# Mako Mesh — Workspace profiles: one click sets Mako up for a kind of work
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Workspace profiles: one click sets up Mako for a kind of work.

A profile holds: which favorite set it uses (favsets.py: the profile points at a set by name, it doesn't keep a
copy of the 8), the section (tab) order, the panel tone and Darkness, where the panel docks, and
whether Maya-style keys are on. Two come built in (Hard-surface, Retopo); "Save current as…" makes your
own; Export / Import writes them to a .json file so a team can share one set-up.

Profiles are kept in the onboarding store (gxui). The active profile's look (tone, Darkness, dock) is put back
when Blender starts, since those panel settings otherwise last one session."""

import copy
import json

import bpy
from bpy.props import EnumProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from . import gxui as U

FORMAT = "mako_profiles"
FIELDS = ("favorite_set", "section_order", "panel_tone", "panel_darkness", "panel_dock", "maya_keys")
TONES = {'BLACK', 'GRAPHITE', 'ABYSS'}
DOCKS = {'RIGHT', 'LEFT', 'FLOAT'}


BUILTIN = {
    "Hard-surface": dict(
        favorite_set="Hard-surface",            # the built-in set of the same name (favsets.BUILTIN)
        section_order="criar,cortes,editar,acabamento,deformar,curvas,origem,simetria,medida,retopo,visual,"
                      "biblioteca",
        panel_tone='BLACK', panel_darkness=0.0, panel_dock='RIGHT', maya_keys=False),
    "Retopo": dict(
        favorite_set="Retopo",
        section_order="retopo,editar,deformar,criar,cortes,medida,curvas,origem,simetria,acabamento,visual,"
                      "biblioteca",
        panel_tone='GRAPHITE', panel_darkness=0.0, panel_dock='LEFT', maya_keys=True),
}


# ---------------------------------------------------------------------------
# reading and writing the live settings
# ---------------------------------------------------------------------------

def _prefs():
    try:
        return bpy.context.preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        return None


def _ui(context=None):
    try:
        return (context or bpy.context).window_manager.modpro_ui
    except AttributeError:
        return None


def capture(context=None):
    """The current set-up as a profile dict. The favorites are the active set's name when 1–8 are that set as
    saved; otherwise (changed, or no set) the 8 slots themselves, which save_profile() turns into a set."""
    from . import library as L, favsets as FS
    context = context or bpy.context
    ui = _ui(context)
    p = _prefs()
    try:
        from . import keymap_maya
        maya = keymap_maya.is_active()
    except Exception:
        maya = False
    try:
        from . import panel
        order = ",".join(k for k, _v in panel.section_order())
    except Exception:
        order = getattr(p, "section_order", "") if p else ""
    a = FS.active()
    favs = dict(favorite_set=a) if a and not FS.dirty(context) else dict(favorites=copy.deepcopy(L._fav_raw(context)))
    return dict(
        **favs,
        section_order=order,
        panel_tone=getattr(ui, "panel_tone", 'BLACK') if ui else 'BLACK',
        panel_darkness=round(float(getattr(ui, "panel_darkness", 0.0)), 3) if ui else 0.0,
        panel_dock=getattr(ui, "panel_dock", 'RIGHT') if ui else 'RIGHT',
        maya_keys=bool(maya),
    )


def clean(prof):
    """A profile from a file, made safe: known fields only, values of the right kind."""
    out = {}
    if not isinstance(prof, dict):
        return out
    if isinstance(prof.get("favorite_set"), str) and prof["favorite_set"].strip():
        out["favorite_set"] = prof["favorite_set"].strip()[:40]
    favs = prof.get("favorites")                # an older profile: its own copy of the 8 (None: an empty slot)
    if isinstance(favs, list):
        out["favorites"] = [f for f in favs if f is None or isinstance(f, str) or (isinstance(f, dict) and
                                                                                  isinstance(f.get("idname"), str))][:8]
    if isinstance(prof.get("section_order"), str):
        out["section_order"] = prof["section_order"]
    if prof.get("panel_tone") in TONES:
        out["panel_tone"] = prof["panel_tone"]
    try:
        if "panel_darkness" in prof:
            out["panel_darkness"] = max(0.0, min(1.0, float(prof["panel_darkness"])))
    except (TypeError, ValueError):
        pass
    if prof.get("panel_dock") in DOCKS:
        out["panel_dock"] = prof["panel_dock"]
    if isinstance(prof.get("maya_keys"), bool):
        out["maya_keys"] = prof["maya_keys"]
    return out


def _op_ok(idname):
    try:
        mod, fn = idname.split(".")
        getattr(getattr(bpy.ops, mod), fn).get_rna_type()
        return True
    except (ValueError, KeyError, AttributeError):
        return False


def apply(context, prof, look_only=False, name=None):
    """Puts a profile in place. Returns a list of short notes of what changed (and favorites skipped). An older
    profile with its own list of favorites: the list becomes (or updates) the set named after the profile."""
    context = context or bpy.context
    prof = clean(prof)
    notes = []
    ui = _ui(context)
    if ui is not None:
        for f in ("panel_tone", "panel_darkness", "panel_dock"):
            if f in prof and getattr(ui, f) != prof[f]:
                try:
                    setattr(ui, f, prof[f])
                    notes.append(f)
                except (TypeError, AttributeError):
                    pass
    if look_only:
        return notes
    from . import favsets as FS, library as L
    fs = prof.get("favorite_set")
    if fs and FS.get(fs) is None and "favorites" not in prof:
        notes.append(f"favorite set {fs} not found")
    elif fs and FS.get(fs) is not None:
        FS.load_set(context, fs)
        slots = FS.get(fs)
        notes.append(_fav_note(fs, slots))
    elif "favorites" in prof:
        slots = L.norm_slots(prof["favorites"])
        if name:
            FS.put(name, slots)
            FS.load_set(context, name)
        else:
            FS.remember_undo(context)
            L.save_slots(context, slots)
        notes.append(_fav_note(name, slots))
    if "section_order" in prof:
        try:
            from . import panel
            from .icons import SECTIONS
            names = [n for n in prof["section_order"].split(",") if n in SECTIONS]
            panel.save_section_order(names)
            notes.append("tab order")
        except Exception:
            pass
    if "maya_keys" in prof:
        try:
            from . import keymap_maya
            if prof["maya_keys"] != keymap_maya.is_active():
                (keymap_maya.apply if prof["maya_keys"] else keymap_maya.revert)(context)
                notes.append("Maya keys " + ("on" if prof["maya_keys"] else "off"))
        except Exception as e:
            print("Mako profiles: Maya keys", e)
    U.redraw_views(context)
    return notes


# ---------------------------------------------------------------------------
# the store: user profiles + which one is active
# ---------------------------------------------------------------------------

def user_profiles():
    d = U.get("profiles", {})
    return {k: clean(v) for k, v in d.items() if isinstance(k, str) and isinstance(v, dict)}


def all_profiles():
    out = {k: copy.deepcopy(v) for k, v in BUILTIN.items()}
    out.update(user_profiles())
    return out


def active():
    return U.get("active_profile", "")


def save_profile(name, prof=None, context=None):
    name = (name or "").strip()[:40]
    if not name:
        return None
    prof = clean(prof if prof is not None else capture(context))
    if "favorites" in prof:                      # 1–8 not saved as a set yet: they become the set of this name
        from . import favsets as FS
        FS.put(name, prof.pop("favorites"), make_active=True)
        prof["favorite_set"] = name
    d = U.load()
    profs = d.setdefault("profiles", {})
    profs[name] = prof
    d["active_profile"] = name
    U.save(d)
    return name


def delete_profile(name):
    d = U.load()
    profs = d.get("profiles", {})
    if name in profs:
        del profs[name]
        if d.get("active_profile") == name:
            d["active_profile"] = ""
        U.save(d)
        return True
    return False


def _fav_note(name, slots):
    """'8 favorites (Retopo)' + how many slots point at tools this version doesn't have (they stay as ghosts)."""
    n = sum(1 for i in slots if i is not None)
    gone = sum(1 for it in slots if it is not None and not _op_ok((it if isinstance(it, str) else it["idname"]).split("|")[0]))
    return f"{n} favorites" + (f" · {name}" if name else "") + (f" ({gone} not in this version)" if gone else "")


def switch(context, name):
    prof = all_profiles().get(name)
    if prof is None:
        return None
    notes = apply(context, prof, name=name)
    U.put("active_profile", name)
    return notes


def export_json(path, names=None):
    profs = all_profiles()
    names = names or list(user_profiles()) or list(profs)
    from . import favsets as FS
    data = {FORMAT: 1, "mako_version": U.version(), "profiles": {n: profs[n] for n in names if n in profs}}
    used = {p.get("favorite_set") for p in data["profiles"].values()}
    data["favorite_sets"] = {n: FS.get(n) for n in used if n and FS.get(n) is not None}   # the team gets the sets too
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return list(data["profiles"])


def import_json(path):
    """Adds the file's profiles to yours (same name: replaced). Returns their names."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("profiles"), dict):
        raise ValueError("not a Mako profiles file")
    from . import favsets as FS
    renamed = {}
    sets = data.get("favorite_sets") if isinstance(data.get("favorite_sets"), dict) else {}
    for sn, slots in sets.items():
        if not (isinstance(sn, str) and sn.strip() and isinstance(slots, list)):
            continue
        cur = FS.get(sn)
        if cur is not None and FS.same(cur, slots):
            continue                             # the same set: nothing to add
        renamed[sn] = FS.put(FS.unique(sn) if cur is not None else sn, slots)
    d = U.load()
    profs = d.setdefault("profiles", {})
    names = []
    for n, v in data["profiles"].items():
        if isinstance(n, str) and n.strip() and isinstance(v, dict):
            pc = clean(v)
            if pc.get("favorite_set") in renamed:
                pc["favorite_set"] = renamed[pc["favorite_set"]]
            profs[n.strip()[:40]] = pc
            names.append(n.strip()[:40])
    U.save(d)
    return names


# ---------------------------------------------------------------------------
# operators + a menu the panel can open
# ---------------------------------------------------------------------------

_ITEMS = []


def _items(self, context):
    global _ITEMS
    cur = active()
    _ITEMS = [(n, n, ("Active · " if n == cur else "") + ("Built-in" if n in BUILTIN and n not in user_profiles()
                                                         else "Yours")) for n in all_profiles()]
    return _ITEMS or [("NONE", "None", "")]


class MODPRO_OT_profile_switch(bpy.types.Operator):
    """Switch to a workspace profile: favorites, tab order, panel tone and dock, Maya keys"""
    bl_idname = "modpro.profile_switch"
    bl_label = "Switch Profile"
    bl_property = "name"

    name: EnumProperty(name="Profile", items=_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        notes = switch(context, self.name)
        if notes is None:
            self.report({'WARNING'}, "No such profile")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Profile {self.name}: " + (", ".join(notes) or "nothing to change"))
        return {'FINISHED'}


class MODPRO_OT_profile_save(bpy.types.Operator):
    """Save your current favorites, tab order, panel look and keys as a profile"""
    bl_idname = "modpro.profile_save"
    bl_label = "Save Current as Profile"

    name: StringProperty(name="Name", default="My profile")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        n = save_profile(self.name, context=context)
        if not n:
            self.report({'WARNING'}, "Give the profile a name")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Profile saved: {n}")
        return {'FINISHED'}


class MODPRO_OT_profile_delete(bpy.types.Operator):
    """Delete one of your profiles (built-in ones come back)"""
    bl_idname = "modpro.profile_delete"
    bl_label = "Delete Profile"
    bl_property = "name"

    name: EnumProperty(name="Profile", items=_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        if not delete_profile(self.name):
            self.report({'WARNING'}, "Only your own profiles can be deleted")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Deleted {self.name}")
        return {'FINISHED'}


class MODPRO_OT_profile_export(bpy.types.Operator, ExportHelper):
    """Write your profiles to a file to share with your team"""
    bl_idname = "modpro.profile_export"
    bl_label = "Export Profiles"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        if not self.filepath:
            self.filepath = "Mako Profiles.json"
        return ExportHelper.invoke(self, context, event)

    def execute(self, context):
        try:
            names = export_json(self.filepath)
        except OSError as e:
            self.report({'ERROR'}, f"Could not write the file: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"{len(names)} profiles exported")
        return {'FINISHED'}


class MODPRO_OT_profile_import(bpy.types.Operator, ImportHelper):
    """Add profiles from a file exported with Export Profiles"""
    bl_idname = "modpro.profile_import"
    bl_label = "Import Profiles"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def execute(self, context):
        try:
            names = import_json(self.filepath)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"Could not read the file: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"{len(names)} profiles imported: " + ", ".join(names))
        return {'FINISHED'}


class MODPRO_OT_profile_pick(bpy.types.Operator):
    """Switch to this profile"""
    bl_idname = "modpro.profile_pick"
    bl_label = "Profile"
    bl_options = {'INTERNAL'}

    name: StringProperty()

    @classmethod
    def description(cls, context, props):
        p = all_profiles().get(props.name, {})
        fav = (f"favorites: {p['favorite_set']}" if p.get("favorite_set")
               else f"{sum(1 for f in p.get('favorites', []) if f)} favorites")
        bits = [fav, p.get("panel_tone", "").title() + " panel",
                "docked " + p.get("panel_dock", "").lower(), "Maya keys " + ("on" if p.get("maya_keys") else "off")]
        return f"{props.name}: " + " · ".join(b for b in bits if b.strip())

    def execute(self, context):
        notes = switch(context, self.name)
        if notes is None:
            return {'CANCELLED'}
        self.report({'INFO'}, f"Profile {self.name}")
        return {'FINISHED'}


class MODPRO_MT_profiles(bpy.types.Menu):
    bl_idname = "MODPRO_MT_profiles"
    bl_label = "Workspace Profiles"

    def draw(self, context):
        lay = self.layout
        cur = active()
        for n in all_profiles():
            lay.operator(MODPRO_OT_profile_pick.bl_idname, text=n,
                         icon='CHECKMARK' if n == cur else 'BLANK1').name = n
        lay.separator()
        lay.operator(MODPRO_OT_profile_save.bl_idname, text="Save Current as…", icon='ADD')
        lay.operator(MODPRO_OT_profile_delete.bl_idname, text="Delete…", icon='TRASH')
        lay.separator()
        lay.operator(MODPRO_OT_profile_import.bl_idname, text="Import…", icon='IMPORT')
        lay.operator(MODPRO_OT_profile_export.bl_idname, text="Export…", icon='EXPORT')


classes = (MODPRO_OT_profile_switch, MODPRO_OT_profile_save, MODPRO_OT_profile_delete, MODPRO_OT_profile_export,
           MODPRO_OT_profile_import, MODPRO_OT_profile_pick, MODPRO_MT_profiles)


def _restore_look():
    """The active profile's tone, Darkness and dock come back with Blender (they last a session otherwise)."""
    name = active()
    prof = all_profiles().get(name) if name else None
    if prof:
        try:
            apply(bpy.context, prof, look_only=True)
        except Exception as e:
            print("Mako profiles:", e)
    return None


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if not bpy.app.background:
        bpy.app.timers.register(_restore_look, first_interval=1.0)


def unregister():
    if bpy.app.timers.is_registered(_restore_look):
        bpy.app.timers.unregister(_restore_look)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
