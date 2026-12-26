"""Workspace profiles: one click sets up Mako for a kind of work.

A profile holds: the 8 favorites, the section (tab) order, the panel tone and Darkness, where the panel docks, and
whether Maya-style keys are on. Three come built in (Hard-surface, Retopo, Sheet); "Save current as…" makes your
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
FIELDS = ("favorites", "section_order", "panel_tone", "panel_darkness", "panel_dock", "maya_keys")
TONES = {'BLACK', 'GRAPHITE', 'ABYSS'}
DOCKS = {'RIGHT', 'LEFT', 'FLOAT'}


def _fav(idname, **props):
    return {"idname": idname, "props": props} if props else idname


BUILTIN = {
    "Hard-surface": dict(
        favorites=[_fav("modpro.smart_inset"), _fav("modpro.variable_bevel"), _fav("modpro.instant_cut"),
                   _fav("modpro.multicut"), _fav("modpro.panel_line"), _fav("modpro.support_loops"),
                   _fav("modpro.weld"), _fav("modpro.check_mesh")],
        section_order="criar,cortes,editar,acabamento,deformar,curvas,origem,simetria,medida,retopo,visual,"
                      "biblioteca",
        panel_tone='BLACK', panel_darkness=0.0, panel_dock='RIGHT', maya_keys=False),
    "Retopo": dict(
        favorites=[_fav("modpro.quad_draw"), _fav("modpro.retopo_relax"), _fav("modpro.smart_retopo"),
                   _fav("modpro.make_live"), _fav("modpro.stick_to_live"), _fav("modpro.symmetrize"),
                   _fav("modpro.retopo_compare"), _fav("modpro.check_mesh")],
        section_order="retopo,editar,deformar,criar,cortes,medida,curvas,origem,simetria,acabamento,visual,"
                      "biblioteca",
        panel_tone='GRAPHITE', panel_darkness=0.0, panel_dock='LEFT', maya_keys=True),
    "Sheet": dict(
        favorites=[_fav("modpro.sheet_add"), _fav("modpro.sheet_edit"), _fav("modpro.sheet_real_scale"),
                   _fav("modpro.sheet_scale"), _fav("modpro.quad_draw"), _fav("modpro.add", kind='CUBE'),
                   _fav("modpro.ruler"), _fav("modpro.symmetrize")],
        section_order="medida,criar,retopo,editar,cortes,deformar,curvas,origem,simetria,acabamento,visual,"
                      "biblioteca",
        panel_tone='ABYSS', panel_darkness=0.25, panel_dock='RIGHT', maya_keys=False),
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
    """The current set-up as a profile dict."""
    from . import library as L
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
    return dict(
        favorites=copy.deepcopy(L._fav_raw(context)),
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
    favs = prof.get("favorites")
    if isinstance(favs, list):
        out["favorites"] = [f for f in favs if isinstance(f, str) or (isinstance(f, dict) and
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


def apply(context, prof, look_only=False):
    """Puts a profile in place. Returns a list of short notes of what changed (and favorites skipped)."""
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
    p = _prefs()
    if "favorites" in prof:
        keep, skipped = [], 0
        for it in prof["favorites"]:
            idn = it if isinstance(it, str) else it["idname"]
            if _op_ok(idn.split("|")[0]):
                keep.append(it)
            else:
                skipped += 1
        if p is not None:
            p.favorites = json.dumps(keep[:8])
            try:
                from . import panel
                panel.invalidate()
            except Exception:
                pass
        notes.append(f"{len(keep)} favorites" + (f" ({skipped} not in this version)" if skipped else ""))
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
    d = U.load()
    profs = d.setdefault("profiles", {})
    profs[name] = clean(prof if prof is not None else capture(context))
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


def switch(context, name):
    prof = all_profiles().get(name)
    if prof is None:
        return None
    notes = apply(context, prof)
    U.put("active_profile", name)
    return notes


def export_json(path, names=None):
    profs = all_profiles()
    names = names or list(user_profiles()) or list(profs)
    data = {FORMAT: 1, "mako_version": U.version(), "profiles": {n: profs[n] for n in names if n in profs}}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    return list(data["profiles"])


def import_json(path):
    """Adds the file's profiles to yours (same name: replaced). Returns their names."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("profiles"), dict):
        raise ValueError("not a Mako profiles file")
    d = U.load()
    profs = d.setdefault("profiles", {})
    names = []
    for n, v in data["profiles"].items():
        if isinstance(n, str) and n.strip() and isinstance(v, dict):
            profs[n.strip()[:40]] = clean(v)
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
        bits = [f"{len(p.get('favorites', []))} favorites", p.get("panel_tone", "").title() + " panel",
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
