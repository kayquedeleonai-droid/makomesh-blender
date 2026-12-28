"""Snapshot of what the Mako add-on really contains, read from Blender itself (needs the `bpy` module, e.g. Blender
5.3.1 as a Python module, or run with `blender -b --python tools/addon_snapshot.py -- ...`).

    python3 manual/src/tools/addon_snapshot.py --addon /path/to/modpro --out manual/src/_data/addon.json

Writes: the A2 panel as people see it ("panel": every tab's families and tiles, Object and Edit Mode, with the
names the panel shows; "tabs_all": both rows of tabs; "hidden": tools hidden from the panel and the search),
operators (bl_label, description), the panel's tiles per section as the panel records them (Object and Edit
Mode, with each tile's vector icon path and its section colour), keymap items, NEW_TOOLS, add-on preferences,
manifest version and Blender version. The manual build and tools/manual_sync.py read this file."""
import sys, os, json, argparse
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
ap = argparse.ArgumentParser()
ap.add_argument("--addon", required=True)
ap.add_argument("--out", required=True)
a = ap.parse_args(argv)
addon = os.path.abspath(a.addon)
sys.path.insert(0, os.path.dirname(addon))
pkg = os.path.basename(addon)
import importlib
import bpy
try:
    import gpu
    gpu.init()
except Exception:
    pass
M = importlib.import_module(pkg)
M.register()
P = importlib.import_module(pkg + ".panel")
A2 = importlib.import_module(pkg + ".panel_a2")
VI = importlib.import_module(pkg + ".vicons")
ICONS = importlib.import_module(pkg + ".icons")
C = bpy.context
out = {"blender": bpy.app.version_string}
try:
    import tomllib
    out["manifest"] = tomllib.load(open(os.path.join(addon, "blender_manifest.toml"), "rb"))
except Exception as e:
    out["manifest"] = {"error": str(e)}

bpy.ops.mesh.primitive_cube_add()


def tiles(mode):
    res = {}
    for sec, (_n, title, _c) in ICONS.SECTIONS.items():
        try:
            r = P.record(C, sec)
        except Exception as e:
            res[sec] = {"error": str(e)}
            continue
        hexc = "#" + A2.sec_hex(sec)
        groups = []
        for g in r["groups"]:
            ts = []
            for t in g[2]:
                name = VI.for_tile(t.get("icon"), t["text"]) or A2.sec_icon(sec)
                ts.append({"text": t["text"], "idname": t["idname"], "props": {k: str(v) for k, v in t["props"].items()},
                           "icon": str(t.get("icon")), "icon_name": name, "icon_path": VI.path_of(name) if name else None,
                           "desc": t.get("desc") or ""})
            groups.append({"title": g[0], "tiles": ts})
        res[sec] = {"title": title, "color": hexc, "ready": r["ready"],
                    "notes": [str(n[0]) if isinstance(n, (tuple, list)) else str(n) for n in r["notes"]], "groups": groups}
    return res


out["sections_order"] = list(ICONS.SECTIONS)
out["tabs"] = [{"key": k, "section": s, "name": n} for k, s, n in A2.CATS]
out["tabs_all"] = [{"key": k, "section": s, "name": n, "row": 1 if (k, s, n) in A2.CATS else 2} for k, s, n in A2.ALL_CATS]


def panel(mode):
    """{section: [[family, [tile]]]}: the A2 grid of every tab, all families (Extras too), as the panel names them."""
    res = {}
    P._rec_cache.clear()
    for _k, sec, _n in A2.ALL_CATS:
        fams = []
        for _s, t, fam in A2._tiles(C, [sec], extras=True):
            if t.get("lib") == "kit":          # the user's own kits: not part of the add-on
                continue
            try:
                name = A2._tile_glyph(sec, t)
            except Exception:
                name = None
            name = name or VI.for_tile(t.get("icon"), t.get("orig", t["text"])) or A2.sec_icon(sec)
            d = {"text": t["text"], "orig": t.get("orig", t["text"]), "idname": t["idname"],
                 "props": {k: str(v) for k, v in (t.get("props") or {}).items()}, "icon": str(t.get("icon")),
                 "icon_name": name, "icon_path": VI.path_of(name) if name else None,
                 "desc": t.get("tip") or t.get("desc") or ""}
            if not fams or fams[-1][0] != fam:
                fams.append([fam, []])
            fams[-1][1].append(d)
        res[sec] = fams
    return res
out["tiles_object"] = tiles("OBJECT")
pan = {}
for sec, fams in panel("OBJECT").items():
    pan.setdefault(sec, {})["object"] = fams
bpy.ops.object.mode_set(mode='EDIT')
out["tiles_edit"] = tiles("EDIT")
for sec, fams in panel("EDIT").items():
    pan.setdefault(sec, {})["edit"] = fams
bpy.ops.object.mode_set(mode='OBJECT')
out["panel"] = pan
try:
    PL = importlib.import_module(pkg + ".palette")
    out["hidden"] = sorted(PL.HIDDEN)
except Exception:
    out["hidden"] = []
ops = {}
for name in dir(getattr(bpy.ops, pkg)):
    try:
        rna = getattr(getattr(bpy.ops, pkg), name).get_rna_type()
        ops[f"{pkg}.{name}"] = {"label": rna.name, "desc": rna.description}
    except Exception:
        pass
out["operators"] = ops
kms = []
for km in C.window_manager.keyconfigs.addon.keymaps:
    for kmi in km.keymap_items:
        if not kmi.idname.startswith(pkg + ".") and "modpro" not in str(getattr(kmi.properties, "name", "")):
            continue
        props = {}
        try:
            for p in kmi.properties.bl_rna.properties:
                if p.identifier != "rna_type":
                    props[p.identifier] = str(getattr(kmi.properties, p.identifier))
        except Exception:
            pass
        kms.append({"keymap": km.name, "idname": kmi.idname, "type": kmi.type, "value": kmi.value,
                    "ctrl": bool(kmi.ctrl), "shift": bool(kmi.shift), "alt": bool(kmi.alt), "oskey": bool(kmi.oskey),
                    "active": bool(kmi.active), "props": props, "string": kmi.to_string()})
out["keymaps"] = kms
try:
    NT = importlib.import_module(pkg + ".newtools")
    out["new_tools"] = [list(e) for e in NT.NEW_TOOLS]
except Exception:
    out["new_tools"] = []
try:
    prefs_cls = None
    for mn, mod in list(sys.modules.items()):
        if mn.startswith(pkg + ".") and mod is not None:
            for v in vars(mod).values():
                if isinstance(v, type) and issubclass(v, bpy.types.AddonPreferences) and v is not bpy.types.AddonPreferences:
                    prefs_cls = v
    if prefs_cls is None:
        raise RuntimeError("no AddonPreferences class")
    pl = []
    for p in prefs_cls.bl_rna.properties:
        if p.identifier in ("rna_type", "bl_idname") or getattr(p, "is_hidden", False):
            continue
        d = {"id": p.identifier, "name": p.name, "desc": p.description, "type": p.type}
        if p.type == 'ENUM':
            d["items"] = [(i.identifier, i.name, i.description) for i in p.enum_items]
            d["default"] = p.default
        elif p.type in ('BOOLEAN', 'INT', 'FLOAT', 'STRING'):
            try:
                d["default"] = p.default
            except Exception:
                pass
        pl.append(d)
    out["preferences"] = pl
except Exception as e:
    out["preferences"] = {"error": str(e)}
os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
json.dump(out, open(a.out, "w"), indent=1, default=str)
print(f"snapshot: {len(ops)} operators, {len(kms)} keymap items, {len(out['new_tools'])} NEW_TOOLS -> {a.out}")
sys.stdout.flush()
os._exit(0)
