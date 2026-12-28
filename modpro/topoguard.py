# Mako Mesh — Topology Guard and Transfer by component ID
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Topology guard (blend-shape safe) and Transfer by component ID.

Lock Topology stores the vertex count and order of a part. After that, any operation that changes the count (or the
order, checked in Object Mode) warns you right away: blend shapes, skin weights and caches made on this mesh
would break. Unlock to change the topology on purpose.

Transfer by ID copies vertex positions from another mesh with the same vertex count and order (a sculpt round trip,
a corrective shape from ZBrush/Maya): straight onto the mesh, or as a new shape key.
"""

import json
import zlib

import bmesh
import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

LOCK = "modpro_topo_lock"
WARN = "modpro_topo_changed"
_flags = {"pending": False}


def signature(me):
    """(verts, edges, faces, checksum of the face and edge vertex order)."""
    fv = [0] * len(me.loops)
    if fv:
        me.loops.foreach_get("vertex_index", fv)
    ev = [0] * (2 * len(me.edges))
    if ev:
        me.edges.foreach_get("vertices", ev)
    crc = zlib.crc32(bytes(str(fv), "ascii"))
    crc = zlib.crc32(bytes(str(ev), "ascii"), crc)
    return {"verts": len(me.vertices), "edges": len(me.edges), "faces": len(me.polygons), "sig": crc}


def lock(obj):
    if obj.mode == 'EDIT':
        obj.update_from_editmode()
    obj[LOCK] = json.dumps(signature(obj.data))
    if WARN in obj:
        del obj[WARN]
    _lock_changed()


def unlock(obj):
    for k in (LOCK, WARN):
        if k in obj:
            del obj[k]
    _lock_changed()


def locked(obj):
    raw = obj.get(LOCK)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def check(obj):
    """None when fine (or not locked), else what changed."""
    ref = locked(obj)
    if ref is None or obj.type != 'MESH':
        return None
    if obj.mode == 'EDIT':
        bm = bmesh.from_edit_mesh(obj.data)
        cur = {"verts": len(bm.verts), "edges": len(bm.edges), "faces": len(bm.faces)}
    else:
        cur = signature(obj.data)
    diffs = [f"{k} {ref[k]} → {cur[k]}" for k in ("verts", "edges", "faces") if ref.get(k) != cur.get(k)]
    if not diffs and "sig" in cur and cur["sig"] != ref.get("sig"):
        diffs.append("vertex order changed")
    return ", ".join(diffs) or None


def _warn(obj, msg):
    if obj.get(WARN) == msg:
        return
    obj[WARN] = msg
    print(f"Mako topology guard: {obj.name}: {msg}")
    wm = bpy.context.window_manager
    if bpy.app.background or not wm.windows:
        return

    def draw(self, _c):
        self.layout.label(text=f"{obj.name}: {msg}")
        self.layout.label(text="Blend shapes / skin weights made on the locked topology will break.")
        self.layout.label(text="Ctrl+Z to undo, or Unlock Topology to keep it.")
    try:
        wm.popup_menu(draw, title="Topology changed (locked)", icon='ERROR')
    except (RuntimeError, AttributeError):
        pass


def scan(context):
    """Check every locked part in the scene; returns {name: message} of the changed ones."""
    out = {}
    for o in context.view_layer.objects:
        if o.type != 'MESH' or LOCK not in o:
            continue
        msg = check(o)
        if msg:
            out[o.name] = msg
            _warn(o, msg)
        elif WARN in o:
            del o[WARN]
    return out


def _tick():
    ctx = bpy.context
    from .live import _busy
    try:
        if _busy(ctx):
            return 0.15
    except (AttributeError, ReferenceError):
        pass
    _flags["pending"] = False
    try:
        scan(ctx)
    except (ReferenceError, RuntimeError, AttributeError):
        pass
    return None


_lock_cache = {"key": None, "any": False}


def _any_lock(scene):
    """Is any object of the scene locked? Scanned again only when the scene's object count changes, after
    load / undo, or when a lock is set or cleared (this runs on every depsgraph update)."""
    key = (scene.as_pointer(), len(scene.objects))
    if _lock_cache["key"] != key:
        _lock_cache["any"] = any(LOCK in o for o in scene.objects)
        _lock_cache["key"] = key
    return _lock_cache["any"]


def _lock_changed(*_args):
    _lock_cache["key"] = None


@bpy.app.handlers.persistent
def _on_reload(*_args):
    _lock_changed()


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    if _flags["pending"]:
        return
    geo = [u for u in depsgraph.updates if u.is_updated_geometry]
    if not geo or not _any_lock(scene):
        return                                   # moving / selecting parts: nothing to check
    for u in geo:
        idb = u.id
        if isinstance(idb, bpy.types.Object) and LOCK in idb or isinstance(idb, bpy.types.Mesh):
            _flags["pending"] = True
            bpy.app.timers.register(_tick, first_interval=0.1)
            return


def transfer_positions(src, dst, as_shape_key=False, name="Transfer", space='LOCAL'):
    """Copy vertex positions from src to dst by vertex ID. Same count required (ValueError otherwise)."""
    a, b = src.data, dst.data
    if len(a.vertices) != len(b.vertices):
        raise ValueError(f"Vertex counts differ: {src.name} {len(a.vertices)} / {dst.name} {len(b.vertices)}")
    co = [0.0] * (3 * len(a.vertices))
    a.vertices.foreach_get("co", co)
    if space == 'WORLD':
        from mathutils import Vector
        m = dst.matrix_world.inverted() @ src.matrix_world
        pts = [m @ Vector(co[i:i + 3]) for i in range(0, len(co), 3)]
        co = [c for p in pts for c in p]
    if as_shape_key:
        if b.shape_keys is None:
            dst.shape_key_add(name="Basis", from_mix=False)
        sk = dst.shape_key_add(name=name, from_mix=False)
        sk.data.foreach_set("co", co)
        sk.value = 1.0
        b.update()
        return sk
    b.vertices.foreach_set("co", co)
    b.update()
    return None


class MODPRO_OT_topo_lock(bpy.types.Operator):
    """Lock Topology: warn when an operation changes this part's vertex count or order (blend-shape safe). Click
again to unlock"""
    bl_idname = "modpro.topo_lock"
    bl_label = "Lock Topology"
    bl_options = {'REGISTER', 'UNDO'}

    action: EnumProperty(name="Action", items=[('TOGGLE', "Toggle", ""), ('LOCK', "Lock", ""), ('UNLOCK', "Unlock", "")],
                         default='TOGGLE')

    def execute(self, context):
        objs = [o for o in context.selected_objects if o.type == 'MESH'] or (
            [context.active_object] if context.active_object and context.active_object.type == 'MESH' else [])
        if not objs:
            self.report({'WARNING'}, "Select a mesh")
            return {'CANCELLED'}
        do_lock = self.action == 'LOCK' or (self.action == 'TOGGLE' and locked(objs[0]) is None)
        for o in objs:
            lock(o) if do_lock else unlock(o)
        self.report({'INFO'}, ("Topology locked: " if do_lock else "Topology unlocked: ") +
                    ", ".join(o.name for o in objs[:4]))
        return {'FINISHED'}


class MODPRO_OT_topo_check(bpy.types.Operator):
    """Compare the locked parts with their stored topology"""
    bl_idname = "modpro.topo_check"
    bl_label = "Check Topology"

    def execute(self, context):
        bad = scan(context)
        if bad:
            self.report({'WARNING'}, "Topology changed: " + "; ".join(f"{k}: {v}" for k, v in bad.items()))
        else:
            self.report({'INFO'}, "Locked topology intact ✓")
        return {'FINISHED'}


class MODPRO_OT_transfer_by_id(bpy.types.Operator):
    """Transfer by component ID: copy vertex positions from the other selected mesh (same vertex count and order)
onto the active one, directly or as a shape key"""
    bl_idname = "modpro.transfer_by_id"
    bl_label = "Transfer by ID"
    bl_options = {'REGISTER', 'UNDO'}

    as_shape_key: BoolProperty(name="As Shape Key", default=True)
    name: StringProperty(name="Shape Name", default="Transfer")
    space: EnumProperty(name="Space", default='LOCAL', items=[
        ('LOCAL', "Local", "Same local coordinates (the usual round trip)"),
        ('WORLD', "World", "Keep where the source is in the scene")])

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return a is not None and a.type == 'MESH' and context.mode == 'OBJECT' and len(
            [o for o in context.selected_objects if o.type == 'MESH']) == 2

    def execute(self, context):
        dst = context.active_object
        src = next(o for o in context.selected_objects if o.type == 'MESH' and o != dst)
        try:
            transfer_positions(src, dst, self.as_shape_key, self.name or src.name, self.space)
        except ValueError as e:
            self.report({'WARNING'}, str(e))
            return {'CANCELLED'}
        self.report({'INFO'}, f"{len(dst.data.vertices)} positions from {src.name} → {dst.name}" +
                    (" (shape key)" if self.as_shape_key else ""))
        return {'FINISHED'}


classes = (MODPRO_OT_topo_lock, MODPRO_OT_topo_check, MODPRO_OT_transfer_by_id)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)
    for hl in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_reload not in hl:
            hl.append(_on_reload)


def unregister():
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    for hl in (bpy.app.handlers.load_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_reload in hl:
            hl.remove(_on_reload)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _flags["pending"] = False
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
