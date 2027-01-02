# Mako Mesh — Own stencils: a Face Grid drawing kept as a stencil, in the library and in every file
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Save as Stencil: the drawing of a Grid Cut becomes a stencil of the family "Mine", beside the ones that come with Mako.

The shapes are kept in one small file in Mako's own folder, so they are there in every scene and after an update. A stencil
that was placed also carries its shape along: a file opened on another computer still has it."""
import copy
import json
import math
import os

import bpy
from bpy.props import StringProperty
from mathutils import Vector

from . import patternfill as PF

FAMILY, MARK, FILE = "Mine", "OWN_", "stencils.json"
FOLDER = None                                           # tests put their own here
SHAPES = {}                                             # key -> {"id", "name", "pieces": [[outline, holes...]], "depth"}


def path():
    folder = FOLDER
    if folder is None:
        try:
            folder = bpy.utils.extension_path_user(__package__, path="", create=True)
        except (ValueError, AttributeError):
            folder = bpy.utils.user_resource('CONFIG', path="mako", create=True)
    return os.path.join(folder, FILE)


def is_own(key):
    return key.startswith(MARK)


def put(d, kept=True):
    """Into the catalog. kept: it belongs to the user's file (else it only came with a scene)."""
    key = MARK + d["id"]
    d = {**d, "kept": kept or SHAPES.get(key, {}).get("kept", False)}
    SHAPES[key] = d
    PF.CATALOG[key] = (d["name"], "Your own drawing", FAMILY, 'SQUARE', 3, True)
    PF.STENCILS[key] = PF.CATALOG[key]
    if key not in PF.KEYS_:
        PF.KEYS_.append(key)
    PF._items.clear()
    PF._gapped[key] = False
    import sys
    DT = sys.modules.get(__package__ + ".detailstamp")
    if DT is not None:
        DT._rings.pop(key, None)
    return key


def take_out(key):
    """Out of the user's file and the window. What was placed with it keeps its shape."""
    d = SHAPES.get(key)
    if d is None:
        return False
    d["kept"] = False
    if key in PF.KEYS_:
        PF.KEYS_.remove(key)
    PF._items.clear()
    return write()


def write():
    d = {"version": 1, "shapes": [{k: v for k, v in s.items() if k != "kept"} for s in SHAPES.values() if s["kept"]]}
    p = path()
    try:
        with open(p + ".new", "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(p + ".new", p)                       # never a half written file
        return True
    except OSError as e:
        print("Mako stencils:", e)
        return False


def read():
    try:
        with open(path(), encoding="utf-8") as f:
            got = json.load(f)["shapes"]
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    n = 0
    for s in got:
        try:
            if s["id"] and s["pieces"] and all(len(r) > 2 for p in s["pieces"] for r in p):
                put(s)
                n += 1
        except (KeyError, TypeError):
            continue
    return n


def shape_of(pieces, name, depth=0.0):
    """Outlines with holes, as Face Grid gives them, as a shape in a cell of size 1."""
    import uuid
    pts = [q for o, _h in pieces for q in o]
    lo = Vector((min(q.x for q in pts), min(q.y for q in pts)))
    hi = Vector((max(q.x for q in pts), max(q.y for q in pts)))
    size = max(hi.x - lo.x, hi.y - lo.y)
    if size < 1e-9:
        return None
    mid, k = (lo + hi) / 2, 0.92 / size
    two = lambda r: [[round((q.x - mid.x) * k, 6), round((q.y - mid.y) * k, 6)] for q in r]         # noqa: E731
    return {"id": uuid.uuid4().hex[:10], "name": name, "pieces": [[two(o), *(two(h) for h in hs)] for o, hs in pieces],
            "depth": round(min(max(depth * k, 0.0), 1.0), 5)}


def build(key):
    """What patternfill.build_shape gives for any stencil."""
    from .facegrid import grown
    d = SHAPES[key]
    thin, out = 0.3, []
    for p in d["pieces"]:
        rings = [[Vector(q) for q in r] for r in p]
        for r in rings:
            for c in (0, 1):
                thin = min(thin, max(q[c] for q in r) - min(q[c] for q in r))
        make = lambda r: lambda g=0.0: grown(r, g)      # noqa: E731
        out.append((make(rings[0]), 1.0, None, {"holes": [make(r) for r in rings[1:]]} if len(rings) > 1 else {}))
    return [out], max(thin, 0.01), max(thin * 0.6, 0.01)


def depth(key):
    return SHAPES[key].get("depth", 0.0) if key in SHAPES else 0.0


def triangles(key):
    """The shape as flat triangles, for its picture."""
    from .facegrid import cap
    out = []
    for p in SHAPES[key]["pieces"]:
        rings = [[Vector(q) for q in r] for r in p]
        pts = [q for r in rings for q in r]
        out += [(pts[i].x, pts[i].y) for t in cap(rings) for i in t]
    return out


def from_cut(cutter, name=""):
    """Keep the drawing of a Grid Cut. (key, message)."""
    from . import facegrid as FG
    d = FG.unpack(cutter)
    if d is None:
        return None, "this is not a Grid Cut"
    return from_drawing(d, name)


def from_drawing(draw, name=""):
    from . import facegrid as FG
    d = copy.deepcopy(draw)
    if d["axes"].get("wrap"):                           # around a part: the drawing once, a stencil repeats by itself
        d["spin"] = 1
    pieces, window = FG.region(d)
    if window is not None:
        return None, "a belt that goes all the way round can't be a stencil"
    pieces = FG.outlines(d)
    if not pieces:
        return None, "nothing to keep: draw something blue"
    n = 1 + sum(s["kept"] for s in SHAPES.values())
    s = shape_of(pieces, name.strip() or f"My Stencil {n}", d.get("depth", 0.0) if d.get("mode") != 'THROUGH' else 0.0)
    if s is None:
        return None, "the drawing has no size"
    key = put(s)
    if not write():
        return key, f"{s['name']} is ready, but it could not be written to disk: it lasts until Blender closes"
    return key, f"{s['name']} is in Stencils, under Mine"


class MODPRO_OT_save_stencil(bpy.types.Operator):
    """Keep the drawing of the picked Grid Cut as a stencil of your own: it is in Stencils, under Mine, in every file"""
    bl_idname = "modpro.save_stencil"
    bl_label = "Save as Stencil"
    bl_options = {'REGISTER'}

    name: StringProperty(name="Name", default="", options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH'

    def invoke(self, context, event):
        if self._cut(context) is None:
            self.report({'WARNING'}, "Draw something with Face Grid first")
            return {'CANCELLED'}
        self.name = f"My Stencil {1 + sum(s['kept'] for s in SHAPES.values())}"
        return context.window_manager.invoke_props_dialog(self, title="Save as Stencil")

    def draw(self, context):
        self.layout.prop(self, "name")

    @staticmethod
    def _cut(context):
        from .facegrid import KEY, MODPRO_OT_face_grid
        _o, c = MODPRO_OT_face_grid.picked(context)
        return c if c is not None and c.get(KEY) else None

    def execute(self, context):
        c = self._cut(context)
        if c is None:
            self.report({'WARNING'}, "Draw something with Face Grid first")
            return {'CANCELLED'}
        key, msg = from_cut(c, self.name)
        self.report({'INFO'} if key else {'WARNING'}, msg)
        if key:
            from . import detailstamp as DT
            DT.remember(pattern=key)
        return {'FINISHED'} if key else {'CANCELLED'}


def register():
    bpy.utils.register_class(MODPRO_OT_save_stencil)
    try:
        read()
    except Exception as e:                              # a broken file must not stop Mako
        print("Mako stencils:", e)


def unregister():
    bpy.utils.unregister_class(MODPRO_OT_save_stencil)
