# Mako Mesh — Studio QC: Check Mesh with profiles (rig-ready, game, film)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Studio QC: Check Mesh with profiles (rig-ready, game, film).

A profile is JSON: which checks run, whether each one fails or only warns, and the studio's rules (naming regex,
triangle budget, the deforming vertex group, the holes whose loops are counted...). Three built-ins:
"Game prop", "Film hero subD", "Creature rig-ready". Your own profiles are saved as .json in Blender's config folder
(mako_qc) and can be loaded from any file (share them with the team).

Run it from the panel (Studio QC) or on every save (QC on Save). The report lists pass / warn / fail with a Select
button for every check that points at elements.
"""

import json
import os
import re

import bmesh
import bpy
from .editcheck import guard_poll
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, StringProperty

from . import validate as V

CHECKS = [   # key, label, element kind to select (None = object-level)
    ('NGONS', "N-gons", 'FACE'),
    ('NGON_DEFORM', "N-gons in deforming areas", 'FACE'),
    ('TRIS', "Triangles", 'FACE'),
    ('POLES', "Poles > 5", 'VERT'),
    ('NON_MANIFOLD', "Non-manifold", 'EDGE'),
    ('BORDERS', "Open borders", 'EDGE'),
    ('LAMINA', "Lamina faces", 'FACE'),
    ('ZERO_AREA', "Zero area", 'FACE'),
    ('FLIPPED', "Flipped normals", 'FACE'),
    ('LOOSE', "Loose geometry", 'VERT'),
    ('DOUBLES', "Doubled vertices", 'VERT'),
    ('SELF_X', "Self-intersections", 'FACE'),
    ('SYMMETRY', "Not symmetric (X)", 'VERT'),
    ('HOLE_LOOPS', "Loops around eyes / mouth", 'VERT'),
    ('UV_MISSING', "No UVs", None),
    ('UV_OVERLAP', "UV overlaps", 'FACE'),
    ('UV_FLIPPED', "Flipped UVs", 'FACE'),
    ('NAMING', "Naming", None),
    ('FROZEN', "Transforms frozen", None),
    ('HISTORY', "History baked", None),
    ('BUDGET', "Poly budget (tris)", None),
]
LABEL = {k: n for k, n, _e in CHECKS}
ELEM = {k: e for k, _n, e in CHECKS}
LEVELS = ('FAIL', 'WARN', 'OFF')

DEFAULT_PARAMS = {"name_regex": "", "deform_group": "", "hole_group": "QC_holes", "loops_min": 3,
                  "tri_budget": 0, "allowed_modifiers": [], "frozen_location": False}

BUILTINS = {
    "Game prop": {
        "name": "Game prop",
        "checks": {"NGONS": 'FAIL', "NON_MANIFOLD": 'FAIL', "LAMINA": 'FAIL', "ZERO_AREA": 'FAIL',
                   "FLIPPED": 'FAIL', "LOOSE": 'FAIL', "DOUBLES": 'FAIL', "UV_MISSING": 'FAIL',
                   "UV_OVERLAP": 'WARN', "UV_FLIPPED": 'WARN', "NAMING": 'FAIL', "FROZEN": 'FAIL',
                   "HISTORY": 'FAIL', "BUDGET": 'FAIL', "SELF_X": 'WARN'},
        "params": {"name_regex": r"SM_[A-Za-z0-9]+(_[A-Za-z0-9]+)*", "tri_budget": 10000,
                   "allowed_modifiers": ["WEIGHTED_NORMAL", "TRIANGULATE"]},
    },
    "Film hero subD": {
        "name": "Film hero subD",
        "checks": {"NGONS": 'FAIL', "TRIS": 'WARN', "POLES": 'WARN', "NON_MANIFOLD": 'FAIL', "LAMINA": 'FAIL',
                   "ZERO_AREA": 'FAIL', "FLIPPED": 'FAIL', "LOOSE": 'FAIL', "DOUBLES": 'FAIL', "SELF_X": 'WARN',
                   "UV_MISSING": 'FAIL', "UV_OVERLAP": 'FAIL', "UV_FLIPPED": 'FAIL', "NAMING": 'WARN',
                   "FROZEN": 'FAIL', "HISTORY": 'FAIL'},
        "params": {"name_regex": r"[a-z][A-Za-z0-9]*(_[A-Za-z0-9]+)*_(geo|GEO)", "allowed_modifiers": ["SUBSURF"]},
    },
    "Creature rig-ready": {
        "name": "Creature rig-ready",
        "checks": {"NGONS": 'WARN', "NGON_DEFORM": 'FAIL', "TRIS": 'WARN', "POLES": 'FAIL', "NON_MANIFOLD": 'FAIL',
                   "LAMINA": 'FAIL', "ZERO_AREA": 'FAIL', "FLIPPED": 'FAIL', "LOOSE": 'FAIL', "DOUBLES": 'FAIL',
                   "SELF_X": 'FAIL', "SYMMETRY": 'FAIL', "HOLE_LOOPS": 'FAIL', "UV_MISSING": 'FAIL',
                   "UV_OVERLAP": 'FAIL', "UV_FLIPPED": 'FAIL', "NAMING": 'FAIL', "FROZEN": 'FAIL',
                   "HISTORY": 'FAIL'},
        "params": {"name_regex": r"[a-z][A-Za-z0-9]*(_[LRC])?_geo", "deform_group": "deform",
                   "hole_group": "QC_holes", "loops_min": 3, "allowed_modifiers": ["SUBSURF"],
                   "frozen_location": True},
    },
}

PROFILE_DIR = None              # tests point this somewhere else


def profile_dir():
    d = PROFILE_DIR or bpy.utils.user_resource('CONFIG', path="mako_qc", create=True)
    os.makedirs(d, exist_ok=True)
    return d


def normalize(prof):
    """A clean profile from any dict (unknown checks dropped, levels checked, params filled)."""
    if not isinstance(prof, dict):
        raise ValueError("A QC profile is a JSON object")
    name = str(prof.get("name") or "Custom").strip()[:64] or "Custom"
    checks = {}
    for k, lv in dict(prof.get("checks", {})).items():
        k = str(k).upper()
        lv = str(lv).upper()
        if k in LABEL and lv in LEVELS:
            checks[k] = lv
    params = dict(DEFAULT_PARAMS)
    for k, v in dict(prof.get("params", {})).items():
        if k in DEFAULT_PARAMS:
            params[k] = v
    try:
        re.compile(params["name_regex"] or "")
    except re.error as e:
        raise ValueError(f"Naming regex: {e}")
    params["loops_min"] = int(params["loops_min"])
    params["tri_budget"] = int(params["tri_budget"])
    params["allowed_modifiers"] = [str(x).upper() for x in params["allowed_modifiers"]]
    return {"name": name, "checks": checks, "params": params}


def _fname(name):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "profile"


def user_profiles():
    out = {}
    d = profile_dir()
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json"):
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as fh:
                    p = normalize(json.load(fh))
                out[p["name"]] = p
            except (OSError, ValueError, TypeError):
                continue
    return out


def all_profiles():
    out = {k: normalize(v) for k, v in BUILTINS.items()}
    out.update(user_profiles())
    return out


def get_profile(name):
    return all_profiles().get(name) or normalize(BUILTINS["Film hero subD"])


def save_profile(prof, path=None):
    prof = normalize(prof)
    path = path or os.path.join(profile_dir(), _fname(prof["name"]) + ".json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(prof, fh, indent=2)
    return path


def load_profile(path, install=True):
    with open(path, encoding="utf-8") as fh:
        prof = normalize(json.load(fh))
    if install:
        save_profile(prof)
    return prof


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def collect(obj, bm, prof):
    """{check: (elements or None, count, detail)} for the checks the profile runs."""
    checks = prof["checks"]
    P = prof["params"]
    out = {}
    want = {k for k, lv in checks.items() if lv != 'OFF'}
    base = {'NGONS', 'TRIS', 'POLES', 'NON_MANIFOLD', 'BORDERS', 'LAMINA', 'ZERO_AREA', 'FLIPPED', 'LOOSE',
            'DOUBLES', 'SELF_X', 'SYMMETRY'}
    if want & base:
        res = V.analyze(obj, bm)
        for k in want & base:
            items = res.get(k, [])
            out[k] = (items, len(items), "")
    if 'NGON_DEFORM' in want:
        g = P.get("deform_group", "")
        items = V.ngons_in_mask(obj, bm, g)
        has_g = bool(g) and obj.vertex_groups.get(g) is not None
        out['NGON_DEFORM'] = (items, len(items), f"group '{g}'" if has_g else "whole mesh (no deform group)")
    if 'HOLE_LOOPS' in want:
        rep = V.hole_loop_report(obj, bm, P.get("hole_group", ""))
        need = P.get("loops_min", 3)
        if not rep:
            out['HOLE_LOOPS'] = (None, -1, f"mark the eye / mouth holes: select them or vertex group "
                                           f"'{P.get('hole_group', '')}'")
        else:
            bad = [h for h, n in rep if n < need]
            counts = ", ".join(str(n) for _h, n in rep)
            out['HOLE_LOOPS'] = ([v for h in bad for v in h], len(bad),
                                 f"loops per hole: {counts} (need {need})")
    uvl = bm.loops.layers.uv.active
    if 'UV_MISSING' in want:
        out['UV_MISSING'] = (None, 0 if uvl is not None else 1, "" if uvl is not None else "no UV map")
    if 'UV_OVERLAP' in want:
        items = V.uv_overlaps(bm) if uvl is not None else []
        out['UV_OVERLAP'] = (items, len(items), "" if uvl is not None else "no UV map")
    if 'UV_FLIPPED' in want:
        items = V.uv_flipped(bm) if uvl is not None else []
        out['UV_FLIPPED'] = (items, len(items), "")
    if 'NAMING' in want:
        rx = P.get("name_regex", "")
        ok = V.name_ok(obj.name, rx)
        out['NAMING'] = (None, 0 if ok else 1, "" if ok else f"'{obj.name}' doesn't match {rx}")
    if 'FROZEN' in want:
        ok = V.transforms_frozen(obj, location=P.get("frozen_location", False))
        out['FROZEN'] = (None, 0 if ok else 1, "" if ok else "apply rotation / scale" +
                         (" / location" if P.get("frozen_location") else ""))
    if 'HISTORY' in want:
        left = V.history_left(obj, P.get("allowed_modifiers", ()))
        out['HISTORY'] = (None, len(left), ", ".join(left))
    if 'BUDGET' in want:
        b = P.get("tri_budget", 0)
        n = V.tri_count(obj, evaluated=True)
        over = b > 0 and n > b
        out['BUDGET'] = (None, 1 if over else 0, f"{n:,} / {b:,} tris" if b > 0 else f"{n:,} tris (no budget)")
    return out


def _bm_for(obj):
    if obj.mode == 'EDIT':
        return bmesh.from_edit_mesh(obj.data), False
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    return bm, True


def run(obj, prof):
    """[{key, label, status PASS/WARN/FAIL/SKIP, count, detail}], passed (no FAIL). Stored on the object."""
    prof = normalize(prof)
    bm, own = _bm_for(obj)
    try:
        data = collect(obj, bm, prof)
    finally:
        if own:
            bm.free()
    results = []
    for k, label, _e in CHECKS:
        if k not in data:
            continue
        _items, n, detail = data[k]
        lv = prof["checks"][k]
        st = 'SKIP' if n < 0 else ('PASS' if n == 0 else lv)
        results.append({"key": k, "label": label, "status": st, "count": max(n, 0), "detail": detail})
    passed = not any(r["status"] == 'FAIL' for r in results)
    obj["modpro_qc"] = json.dumps({"profile": prof["name"], "passed": passed, "results": results})
    return results, passed


def select(obj, key, prof):
    """Select the elements of one check (Edit Mode). Returns how many."""
    if ELEM.get(key) is None:
        return 0
    if bpy.context.mode != 'EDIT_MESH':
        bpy.ops.object.mode_set(mode='EDIT')
    bm = bmesh.from_edit_mesh(obj.data)
    data = collect(obj, bm, normalize(prof))
    items = (data.get(key) or (None, 0, ""))[0] or []
    for seq in (bm.verts, bm.edges, bm.faces):
        for x in seq:
            x.select = False
    for x in items:
        x.select_set(True)
    kind = ELEM[key]
    bpy.context.tool_settings.mesh_select_mode = (kind == 'VERT', kind == 'EDGE', kind == 'FACE')
    bm.select_mode = {kind}
    bm.select_flush_mode()
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    return len(items)


def run_scene(scene, prof=None):
    """QC every mesh of the scene: {object name: passed}."""
    prof = prof or get_profile(scene.modpro_qc_profile)
    out = {}
    for o in scene.objects:
        if o.type == 'MESH':
            try:
                out[o.name] = run(o, prof)[1]
            except (RuntimeError, ReferenceError, ValueError):
                continue
    return out


def check_before_export(objects, prof=None):
    """For exporters: QC these objects with the scene profile. Returns (passed, {name: passed})."""
    sc = bpy.context.scene
    prof = prof or get_profile(sc.modpro_qc_profile)
    res = {o.name: run(o, prof)[1] for o in objects if o.type == 'MESH'}
    return all(res.values()), res


_last_save = {"failed": []}


@persistent
def _on_save(*_a):
    sc = bpy.context.scene
    if sc is None or not getattr(sc, "modpro_qc_on_save", False):
        return
    res = run_scene(sc)
    bad = [k for k, ok in res.items() if not ok]
    _last_save["failed"] = bad
    if bad:
        print(f"Mako QC ({sc.modpro_qc_profile}): {len(bad)} part(s) fail: " + ", ".join(bad[:10]))


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

_items_ref = []


def _profile_items(self, context):
    _items_ref[:] = [(n, n, "Built-in" if n in BUILTINS else "Your profile") for n in all_profiles()]
    return _items_ref


def _mesh(context):
    o = context.active_object
    return o if o is not None and o.type == 'MESH' else None


STATUS_ICON = {'PASS': 'CHECKBOX_HLT', 'WARN': 'ERROR', 'FAIL': 'CANCEL', 'SKIP': 'RADIOBUT_OFF'}


class MODPRO_OT_qc_run(bpy.types.Operator):
    """Studio QC: check the part with a studio profile (Game prop, Film hero subD, Creature rig-ready or yours):
pass / warn / fail per rule, with Select buttons"""
    bl_idname = "modpro.qc_run"
    bl_label = "Studio QC"
    bl_options = {'REGISTER'}

    profile: EnumProperty(name="Profile", items=_profile_items)

    def execute(self, context):
        o = _mesh(context)
        if o is None:
            self.report({'WARNING'}, "Select a mesh")
            return {'CANCELLED'}
        context.scene.modpro_qc_profile = self.profile
        context.scene["modpro_qc_profile_user"] = 1     # the user's choice: exports keep it
        context.scene.modpro_qc_export = True        # working with studio profiles: QC on export
        results, passed = run(o, get_profile(self.profile))
        fails = [r["label"] for r in results if r["status"] == 'FAIL']
        warns = [r["label"] for r in results if r["status"] == 'WARN']
        if passed:
            self.report({'INFO'}, f"QC {self.profile}: pass" + (f" ({len(warns)} warning(s))" if warns else " ✓"))
        else:
            self.report({'WARNING'}, f"QC {self.profile}: fail — " + ", ".join(fails))
        return {'FINISHED'}

    def invoke(self, context, event):
        cur = context.scene.modpro_qc_profile
        if cur in all_profiles():
            self.profile = cur
        r = self.execute(context)
        if r == {'FINISHED'}:
            return context.window_manager.invoke_popup(self, width=380)
        return r

    def draw(self, context):
        o = _mesh(context)
        lay = self.layout
        if o is None:
            return
        try:
            rep = json.loads(o.get("modpro_qc", "{}"))
        except ValueError:
            rep = {}
        lay.prop(self, "profile")
        lay.label(text=("PASS" if rep.get("passed") else "FAIL") + f" · {o.name}",
                  icon='CHECKMARK' if rep.get("passed") else 'CANCEL')
        col = lay.column(align=True)
        for r in rep.get("results", []):
            row = col.row(align=True)
            row.label(text=r["label"], icon=STATUS_ICON.get(r["status"], 'DOT'))
            row.label(text=r["detail"] or (str(r["count"]) if r["count"] else "ok"))
            if r["count"] and ELEM.get(r["key"]):
                op = row.operator("modpro.qc_select", text="Select")
                op.key = r["key"]
            elif r["key"] == 'FROZEN' and r["count"]:
                op = row.operator("object.transform_apply", text="Apply")
                op.rotation = True
                op.scale = True
        lay.separator()
        r = lay.row(align=True)
        r.prop(context.scene, "modpro_qc_on_save", text="QC on Save")
        r.operator("modpro.qc_save_profile", text="Save Profile…", icon='EXPORT')
        r.operator("modpro.qc_load_profile", text="Load…", icon='IMPORT')


@guard_poll
class MODPRO_OT_qc_select(bpy.types.Operator):
    """Select the elements that fail this QC rule (Edit Mode)"""
    bl_idname = "modpro.qc_select"
    bl_label = "Select QC Issue"
    bl_options = {'REGISTER', 'UNDO'}

    key: EnumProperty(name="Issue", items=[(k, n, "") for k, n, _e in CHECKS])

    def execute(self, context):
        o = _mesh(context)
        if o is None:
            return {'CANCELLED'}
        n = select(o, self.key, get_profile(context.scene.modpro_qc_profile))
        self.report({'INFO'}, f"{n} selected ({LABEL[self.key]})")
        return {'FINISHED'}


class MODPRO_OT_qc_select_part(bpy.types.Operator):
    """Make this part active and select the elements that fail the rule (from the export QC report)"""
    bl_idname = "modpro.qc_select_part"
    bl_label = "Select QC Issue on Part"
    bl_options = {'REGISTER', 'UNDO'}

    obj: StringProperty(name="Part", )
    key: EnumProperty(name="Issue", items=[(k, n, "") for k, n, _e in CHECKS])

    def execute(self, context):
        o = bpy.data.objects.get(self.obj)
        if o is None or o.type != 'MESH':
            self.report({'WARNING'}, f"{self.obj} is gone")
            return {'CANCELLED'}
        from .editcheck import editable_reason
        why = editable_reason(o)
        if why:
            self.report({'WARNING'}, why)
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for x in context.selected_objects:
            x.select_set(False)
        o.hide_set(False)
        o.select_set(True)
        context.view_layer.objects.active = o
        n = select(o, self.key, get_profile(context.scene.modpro_qc_profile))
        self.report({'INFO'}, f"{o.name}: {n} selected ({LABEL[self.key]})")
        return {'FINISHED'}


def _profile_picked(self, context):
    """Any change of the scene's QC profile (panel, F9, scripts) is the user's pick: exports keep it."""
    try:
        self["modpro_qc_profile_user"] = 1
    except Exception:
        pass


class MODPRO_OT_qc_save_profile(bpy.types.Operator):
    """Save the current QC profile as JSON (to share it, or to edit its rules in a text editor)"""
    bl_idname = "modpro.qc_save_profile"
    bl_label = "Save QC Profile"

    filepath: StringProperty(subtype='FILE_PATH', default="")
    name: StringProperty(name="Name", default="")
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def execute(self, context):
        prof = dict(get_profile(context.scene.modpro_qc_profile))
        if self.name:
            prof["name"] = self.name
        try:
            path = save_profile(prof, self.filepath or None)
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, str(e))
            return {'CANCELLED'}
        if not self.filepath:
            context.scene.modpro_qc_profile = normalize(prof)["name"]
            context.scene["modpro_qc_profile_user"] = 1
            context.scene.modpro_qc_export = True        # working with studio profiles: QC on export
        self.report({'INFO'}, f"QC profile saved: {path}")
        return {'FINISHED'}

    def invoke(self, context, event):
        self.filepath = os.path.join(profile_dir(), _fname(context.scene.modpro_qc_profile) + ".json")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


class MODPRO_OT_qc_load_profile(bpy.types.Operator):
    """Load a QC profile (.json) and make it the current one"""
    bl_idname = "modpro.qc_load_profile"
    bl_label = "Load QC Profile"

    filepath: StringProperty(subtype='FILE_PATH', default="")
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def execute(self, context):
        try:
            prof = load_profile(self.filepath)
        except (OSError, ValueError, TypeError) as e:
            self.report({'ERROR'}, f"Not a QC profile: {e}")
            return {'CANCELLED'}
        context.scene.modpro_qc_profile = prof["name"]
        context.scene["modpro_qc_profile_user"] = 1
        context.scene.modpro_qc_export = True        # working with studio profiles: QC on export
        self.report({'INFO'}, f"QC profile '{prof['name']}' loaded")
        return {'FINISHED'}

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_qc_run, MODPRO_OT_qc_select, MODPRO_OT_qc_select_part, MODPRO_OT_qc_save_profile,
           MODPRO_OT_qc_load_profile)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.modpro_qc_profile = StringProperty(name="QC Profile", default="Film hero subD",
                                                       update=_profile_picked)
    bpy.types.Scene.modpro_qc_export = BoolProperty(
        name="Studio QC before export", default=False,
        description="Export Ready checks the parts with the QC profile first (turned on when you use Studio QC)")
    bpy.types.Scene.modpro_qc_on_save = BoolProperty(
        name="QC on Save", default=False,
        description="Run the Studio QC profile on every mesh when the file is saved (the report is kept on each part)")
    if _on_save not in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.append(_on_save)


def unregister():
    if _on_save in bpy.app.handlers.save_pre:
        bpy.app.handlers.save_pre.remove(_on_save)
    del bpy.types.Scene.modpro_qc_on_save
    del bpy.types.Scene.modpro_qc_profile
    if hasattr(bpy.types.Scene, "modpro_qc_export"):
        del bpy.types.Scene.modpro_qc_export
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
