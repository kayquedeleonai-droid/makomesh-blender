# Mako Mesh — Timelapse: a picture after every action, and a video of them
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Timelapse of the modeling.

Nothing is filmed while the artist works. When an action ends and the scene has been quiet for a moment (no tool running),
the viewport is drawn once more, off screen, from a camera of its own, and the picture is written by a thread. The artist's
view, the undo stack and the file are not touched. Actions that are undone leave the video too.

Pictures live in the extension's own folder, one folder for each recording, with a line of log.jsonl for each picture.
Make Video hands them to a second Blender in the background (timelapse_render.py), so the scene stays free."""
import json
import math
import os
import queue
import shutil
import struct
import subprocess
import sys
import threading
import time
import zlib

import bpy
import numpy as np
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty
from mathutils import Matrix, Vector

QUIET, QUIET_TOOL, TICK = 0.6, 2.0, 0.25              # seconds without a change: normally, and while a tool is open
SIZES = {'720': (1280, 720), '1080': (1920, 1080)}
TAG = "mako_timelapse"                                  # on the scene: the recording this file goes on with
GEO = {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META'}
LENS = 0.30                                             # half the picture's width at distance 1

_st = {"on": False, "dirty": 0.0, "own": False, "job": None, "said": "", "error": "", "undo": False, "always": set()}
_rec = {}                                               # the recording that is open
_changed = set()
_queue = queue.Queue(maxsize=8)
_thread = [None]
_handle = [None]


# ---------------------------------------------------------------- where the pictures are
def root():
    try:
        return bpy.utils.extension_path_user(__package__, path="timelapse", create=True)
    except (ValueError, OSError):
        p = os.path.join(bpy.utils.user_resource('DATAFILES', path="mako_timelapse", create=True))
        return p


def folder(scene=None):
    name = (scene or bpy.context.scene).get(TAG)
    return os.path.join(root(), name) if isinstance(name, str) and name and os.sep not in name and "/" not in name else None


def read_log(path):
    out = []
    try:
        with open(os.path.join(path, "log.jsonl"), encoding="utf-8") as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except ValueError:                      # the last line of a crash
                    continue
    except (OSError, TypeError):
        pass
    return out


def kept(log):
    """The pictures of the video: the ones that were undone are left out."""
    out = []
    for r in log:
        if "back" in r:
            out = [x for x in out if x["i"] <= r["back"]]
        else:
            out.append(r)
    return out


# ---------------------------------------------------------------- png in a thread
def png(a, level=3):
    """An (h, w, 3) uint8 picture as PNG bytes."""
    h, w = a.shape[:2]
    up = a.copy()
    up[1:] -= a[:-1]                                    # filter 2: what changed from the row above
    raw = np.empty((h, 1 + w * 3), np.uint8)
    raw[:, 0] = 2
    raw[:, 1:] = up.reshape(h, w * 3)
    part = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + part(b"IDAT", zlib.compress(raw.tobytes(), level)) + part(b"IEND", b""))


def _writer():
    while True:
        job = _queue.get()
        try:
            if job is None:
                return
            path, a = job
            with open(path, "wb") as f:
                f.write(png(a))
        except OSError as e:
            _st["error"] = str(e)
        finally:
            _queue.task_done()


def _write(path, a):
    if _thread[0] is None or not _thread[0].is_alive():
        _thread[0] = threading.Thread(target=_writer, daemon=True)
        _thread[0].start()
    _queue.put((path, a))


def _settle():
    """Wait until every picture is on the disk."""
    if _thread[0] is not None and _thread[0].is_alive():
        _queue.join()


# ---------------------------------------------------------------- what is there, and did it change
def shown():
    return [o for o in bpy.context.view_layer.objects
            if o.type in GEO and o.display_type not in {'WIRE', 'BOUNDS'} and o.visible_get()]


def _sig(o, dg):
    """A number for the shape of an object, cheap also for a dense one."""
    if o.type != 'MESH':
        return hash(tuple(round(x, 5) for c in o.evaluated_get(dg).bound_box for x in c))
    if o.mode == 'EDIT':
        import bmesh
        bm = bmesh.from_edit_mesh(o.data)
        if len(bm.verts) > 30000:
            return time.time()
        return hash((len(bm.faces), round(sum(v.co.x * 1.7 + v.co.y * 2.3 + v.co.z * 3.1 + (v.index % 97) * v.co.length for v in bm.verts), 3)))
    me = o.evaluated_get(dg).data
    n = len(me.vertices)
    co = np.empty(n * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    w = (np.arange(n) % 97).astype(np.float32)[:, None]
    return hash((n, len(me.polygons), round(float((co @ np.array([1.7, 2.3, 3.1], np.float32)).sum(dtype=np.float64)), 2),
                 round(float((co * w).sum(dtype=np.float64)), 2)))


def look(force=False):
    """(signature of everything shown, names that changed since the last look)"""
    dg = bpy.context.evaluated_depsgraph_get()
    seen, new, parts = _rec.setdefault("seen", {}), [], []
    objs = shown()
    for o in objs:
        k = o.name
        old = seen.get(k)
        edit = o.mode == 'EDIT'
        if old is None or force or k in _changed or old[0] != edit:
            raw = _sig(o, dg)
            if old is not None and old[0] != edit and (edit or not o.modifiers):
                val = old[2]                            # into Edit Mode, or out of it, is not a change by itself
            else:
                val = old[2] if old is not None and old[1] == raw else raw
                if old is None or val != old[2]:
                    new.append(k)
            seen[k] = (edit, raw, val)
        parts.append((k, seen[k][2], tuple(round(x, 4) for r in o.matrix_world for x in r)))
    _changed.clear()
    for k in set(seen) - {o.name for o in objs}:
        del seen[k]
    return hash(frozenset(parts)), new


def bounds(objs):
    """(middle, size, (how wide it is while it turns, half its height))"""
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for o in objs:
        e = o.evaluated_get(dg)
        bb = [Vector(c) for c in e.bound_box]
        if (bb[6] - bb[0]).length > 1e-9:
            pts += [o.matrix_world @ c for c in bb]
    if not pts:
        return None
    lo, hi = (Vector(f(p[k] for p in pts) for k in range(3)) for f in (min, max))
    at = (lo + hi) / 2
    return at, max((hi - lo).length / 2, 1e-4), (max(math.hypot(p.x - at.x, p.y - at.y) for p in pts), (hi.z - lo.z) / 2)


# ---------------------------------------------------------------- the picture
def view():
    """The largest 3D view: (window, area, region, space)"""
    best = None
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == 'VIEW_3D' and (best is None or a.width * a.height > best[1].width * best[1].height):
                best = (w, a, next(r for r in a.regions if r.type == 'WINDOW'), a.spaces.active)
    return best


def _far(b, size, tilt=math.radians(24)):
    """How far the turntable stands so that the part is in the picture from every side."""
    w, h = max(b[2][0], 1e-4), b[2][1]
    return max(w / LENS, (w * math.sin(tilt) + h * math.cos(tilt)) / (LENS * size[1] / size[0])) * 1.02 + w * 0.2


def _camera(at, d, turn, size, tilt=math.radians(24)):
    way = Vector((math.cos(turn) * math.cos(tilt), math.sin(turn) * math.cos(tilt), math.sin(tilt)))
    eye = at + way * d
    see = (Matrix.Translation(eye) @ way.to_track_quat('Z', 'Y').to_matrix().to_4x4()).inverted()
    return see, _lens(d * 0.02, d * 12, size)


def _lens(n, f, size):
    return Matrix(((1 / LENS, 0, 0, 0), (0, size[0] / size[1] / LENS, 0, 0), (0, 0, -(f + n) / (f - n), -2 * f * n / (f - n)), (0, 0, -1, 0)))


def draw(see, lens, size):
    """The scene from a camera, as an (h, w, 3) picture. None while the view cannot be used."""
    import gpu
    v = view()
    if v is None or v[3].shading.type == 'RENDERED':
        return None
    _w, _a, region, space = v
    off = _rec.get("off")
    if off is None or (off.width, off.height) != size:
        if off is not None:
            off.free()
        off = _rec["off"] = gpu.types.GPUOffScreen(*size)
    ov, kind = space.overlay.show_overlays, space.shading.type
    _st["own"] = True
    try:
        if ov:
            space.overlay.show_overlays = False
        if kind == 'MATERIAL':
            space.shading.type = 'SOLID'
        off.draw_view3d(bpy.context.scene, bpy.context.view_layer, space, region, see, lens, do_color_management=True)
        buf = gpu.types.Buffer('UBYTE', (size[1], size[0], 4))
        with off.bind():
            gpu.state.active_framebuffer_get().read_color(0, 0, size[0], size[1], 4, 0, 'UBYTE', data=buf)
    finally:
        if space.shading.type != kind:
            space.shading.type = kind
        if ov:
            space.overlay.show_overlays = True
        _st["own"] = False
    return np.frombuffer(buf, dtype=np.uint8).reshape(size[1], size[0], 4)[::-1, :, :3].copy()


def _aim(c):
    """The camera of the next picture. The turntable follows the work smoothly and never jumps."""
    s = bpy.context.window_manager.modpro_timelapse
    size = SIZES[s.size]
    if s.camera == 'VIEW':
        v = view()
        if v is not None:
            rv = v[3].region_3d
            d = max(rv.view_distance, 1e-4)
            return rv.view_matrix.copy(), _lens(d * 0.01, d * 100, size), size
    b = bounds(c)
    if b is None:
        return None
    at, d = b[0], _far(b, size)
    if "at" in _rec:
        k = 0.35
        at = _rec["at"].lerp(at, k)
        d = max(_rec["d"] + (d - _rec["d"]) * k, d * 0.8)
        _rec["turn"] += s.turn
    _rec["at"], _rec["d"] = at, d
    return (*_camera(at, d, _rec["turn"], size), size)


def label():
    """What the artist just did, in the words of the panel."""
    o = bpy.context.view_layer.objects.active
    h = getattr(o, "modpro_hist", None)
    n = (o.name, len(h.steps)) if h is not None and len(h.steps) else None
    was, _rec["steps"] = _rec.get("steps"), n
    if n is not None and n != was and (was is None or was[0] != n[0] or n[1] > was[1]):
        return h.steps[-1].name
    ops = bpy.context.window_manager.operators
    return ops[-1].name if len(ops) else ""


def capture():
    """One picture of now. True when there is a new one."""
    objs = shown()
    if not objs:
        return False
    sig, new = look()
    if sig == _rec.get("last"):
        return False
    path, log = _rec["path"], _rec["log"]
    if _st["undo"]:
        _st["undo"] = False
        old = next((r for r in reversed(kept(log)[-64:]) if r.get("sig") == sig), None)
        if old is not None:                             # back to a picture that is there: what came after it leaves
            _note({"back": old["i"]})
            _rec["last"] = sig
            return False
    t0 = time.perf_counter()
    cam = _aim(objs)
    a = draw(*cam) if cam else None
    if a is None:
        return False
    i = _rec["n"] = _rec["n"] + 1
    _write(os.path.join(path, f"{i:05d}.png"), a)
    ms = (time.perf_counter() - t0) * 1000
    b = bounds([o for o in objs if o.name in new])
    _note({"i": i, "sig": sig, "label": label(), "ms": round(ms, 1), "t": round(time.time()),
           "at": [round(x, 5) for x in b[0]] if b else None, "r": round(b[1], 5) if b else None})
    _rec["last"] = sig
    return True


def _note(row):
    _rec["log"].append(row)
    with open(os.path.join(_rec["path"], "log.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


# ---------------------------------------------------------------- start, stop, watch
def start():
    sc = bpy.context.scene
    path = folder(sc)
    if path is None or not os.path.isdir(path):
        base = bpy.path.clean_name(bpy.path.display_name_from_filepath(bpy.data.filepath) or "Untitled")[:40]
        sc[TAG] = f"{base}_{time.strftime('%Y%m%d_%H%M%S')}"
        path = folder(sc)
        os.makedirs(path, exist_ok=True)
    log = read_log(path)
    pics = [r for r in log if "i" in r]
    _rec.clear()
    _rec.update(path=path, log=log, n=pics[-1]["i"] if pics else 0, turn=math.radians(-60))
    v = view()
    if v is not None:
        way = v[3].region_3d.view_rotation @ Vector((0, 0, 1))
        if abs(way.z) < 0.98:
            _rec["turn"] = math.atan2(way.y, way.x)
    _rec["turn"] += len(kept(log)) * bpy.context.window_manager.modpro_timelapse.turn
    _st["always"] = {getattr(op, "bl_idname", "") for w in bpy.context.window_manager.windows for op in getattr(w, "modal_operators", ())}
    _st["always"].discard("MODPRO_OT_timelapse_record")
    _st.update(on=True, dirty=time.monotonic() - QUIET, undo=False, error="")
    if not bpy.app.timers.is_registered(_tick):
        bpy.app.timers.register(_tick, first_interval=0.1, persistent=True)
    _hud(True)


def stop():
    if _st["on"] and _st["dirty"]:
        _try()                                          # the last action
    _st["on"] = False
    _settle()
    off = _rec.pop("off", None)
    if off is not None:
        off.free()
    _hud(_st["job"] is not None)


def _wait():
    """How long the scene has to be quiet. An open tool (Quad Draw can stay open for an hour) gets a longer pause, so that a
    picture does not fall into a drag; the tools that were open when the recording began, the panel first, do not count."""
    now = set()
    for w in bpy.context.window_manager.windows:
        now |= {getattr(op, "bl_idname", "") for op in getattr(w, "modal_operators", ())}
    return QUIET_TOOL if now - _st["always"] else QUIET


def _playing():
    return any(w.screen.is_animation_playing for w in bpy.context.window_manager.windows)


def _try():
    try:
        capture()
        _st["dirty"] = 0.0
    except Exception as e:                              # a picture is never worth an error while somebody works
        _st["error"] = f"{type(e).__name__}: {e}"
        _st["dirty"] = 0.0
        print("Mako timelapse:", _st["error"])


def _tick():
    _job_tick()
    if _st["on"] and _st["dirty"] and time.monotonic() - _st["dirty"] >= _wait() and not _playing() and _queue.qsize() < 6:
        _try()
        _redraw()
    return TICK if _st["on"] or _st["job"] is not None else None


@persistent
def _on_depsgraph(_scene, dg):
    if not _st["on"] or _st["own"]:
        return
    for u in dg.updates:
        if (u.is_updated_geometry or u.is_updated_transform) and isinstance(u.id, (bpy.types.Object, bpy.types.Mesh, bpy.types.Curve)):
            if isinstance(u.id, bpy.types.Object):
                _changed.add(u.id.name)
            elif bpy.context.view_layer.objects.active is not None:
                _changed.add(bpy.context.view_layer.objects.active.name)
            _st["dirty"] = time.monotonic()
        elif isinstance(u.id, (bpy.types.Scene, bpy.types.Collection)):      # something shown, hidden, added or deleted
            _st["dirty"] = time.monotonic()


@persistent
def _on_undo(*_a):
    if _st["on"]:
        _changed.update(o.name for o in bpy.context.view_layer.objects)
        _st["undo"] = True
        _st["dirty"] = time.monotonic()


@persistent
def _on_load(*_a):
    _st["on"] = False
    _st["dirty"] = 0.0
    _rec.pop("off", None)
    _hud(False)


# ---------------------------------------------------------------- what the view says
def _redraw():
    for w in bpy.context.window_manager.windows:
        for a in w.screen.areas:
            if a.type == 'VIEW_3D':
                a.tag_redraw()


def status():
    if _st["job"] is not None:
        return f"Making the video  {int(_st['job']['p'] * 100)}%"
    if _st["on"]:
        v = view()
        if v is not None and v[3].shading.type == 'RENDERED':
            return "Timelapse waits: Rendered view"
        return f"REC  {len(kept(_rec.get('log', [])))}"
    return ""


def _draw():
    import blf
    import gpu
    from gpu_extras.batch import batch_for_shader
    t = status()
    if not t:
        return
    s = bpy.context.preferences.system.ui_scale
    region = bpy.context.region
    left = next((r.width for r in bpy.context.area.regions if r.type == 'TOOLS'), 0)
    blf.size(0, 12 * s)
    w = blf.dimensions(0, t)[0]
    x, y, h = left + 16 * s, 16 * s, 22 * s
    if region.width < w + 60 * s:
        return
    gpu.state.blend_set('ALPHA')
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    x1 = x + w + 32 * s
    sh.uniform_float("color", (0.07, 0.07, 0.08, 0.85))
    batch_for_shader(sh, 'TRI_FAN', {"pos": [(x, y), (x1, y), (x1, y + h), (x, y + h)]}).draw(sh)
    sh.uniform_float("color", (0.93, 0.25, 0.25, 1) if _st["job"] is None else (1, 0.69, 0.13, 1))
    c, r = (x + 12 * s, y + h / 2), 4.5 * s
    batch_for_shader(sh, 'TRI_FAN', {"pos": [(c[0] + r * math.cos(k * math.tau / 20), c[1] + r * math.sin(k * math.tau / 20)) for k in range(20)]}).draw(sh)
    gpu.state.blend_set('NONE')
    blf.color(0, 0.95, 0.95, 0.96, 1)
    blf.position(0, x + 23 * s, y + 6.5 * s, 0)
    blf.draw(0, t)


def _hud(on):
    if on and _handle[0] is None:
        _handle[0] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_PIXEL')
    elif not on and _handle[0] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle[0], 'WINDOW')
        _handle[0] = None
    _redraw()


# ---------------------------------------------------------------- the video
def _spin(path, n=96):
    """Pictures of the finished part, once around. Returns how many."""
    objs = shown()
    b = bounds(objs)
    if b is None:
        return 0
    size = SIZES[bpy.context.window_manager.modpro_timelapse.size]
    turn = _rec.get("turn", math.radians(-60))
    d1 = _far(b, size)
    at, d = _rec.get("at", b[0]), _rec.get("d", d1)
    for k in range(n):
        e = min(k / 12, 1.0)
        a = draw(*_camera(at.lerp(b[0], e), d + (d1 - d) * e, turn + math.tau * k / n, size), size)
        if a is None:
            return 0
        _write(os.path.join(path, f"spin_{k:03d}.png"), a)
    _settle()
    return n


def target_file():
    fp = bpy.data.filepath
    where = os.path.dirname(fp) if fp else os.path.expanduser("~")
    name = (bpy.path.display_name_from_filepath(fp) if fp else "Mako") + " timelapse"
    k, out = 1, os.path.join(where, name + ".mp4")
    while os.path.exists(out):
        k += 1
        out = os.path.join(where, f"{name} {k}.mp4")
    return out


def _job_tick():
    j = _st["job"]
    if j is None:
        return
    try:
        with open(j["say"], encoding="utf-8") as f:
            j["p"] = float(f.read() or 0)
    except (OSError, ValueError):
        pass
    if j["run"].poll() is None:
        _redraw()
        return
    _st["job"] = None
    good = j["run"].returncode == 0 and os.path.isfile(j["out"]) and os.path.getsize(j["out"]) > 0
    _st["said"] = f"Video saved: {j['out']}" if good else f"The video could not be made. Details: {j['err']}"
    print("Mako timelapse:", _st["said"])
    for k in range(200):
        try:
            os.remove(os.path.join(j["path"], f"spin_{k:03d}.png"))
        except OSError:
            break
    _hud(_st["on"])
    if not bpy.app.background:
        said = _st["said"]
        bpy.context.window_manager.popup_menu(lambda s, _c: s.layout.label(text=said), title="Timelapse", icon='CHECKMARK' if good else 'ERROR')


class ModProTimelapse(bpy.types.PropertyGroup):
    camera: EnumProperty(name="Camera", default='TURN', items=[
        ('TURN', "Turntable", "A camera of its own that turns slowly around the part and always shows all of it"),
        ('VIEW', "My View", "The pictures are taken from where you look")])
    turn: FloatProperty(name="Turn", default=math.radians(2), min=0.0, max=math.radians(30), subtype='ANGLE', description="How far the turntable goes for each picture")
    size: EnumProperty(name="Size", default='1080', items=[('720', "720p", "1280 × 720: smaller files"), ('1080', "1080p", "1920 × 1080")])


class MODPRO_OT_timelapse_record(bpy.types.Operator):
    """Record a timelapse: one picture after each action, taken when you pause. Your view and your file are not touched"""
    bl_idname = "modpro.timelapse_record"
    bl_label = "Record Timelapse"

    def execute(self, context):
        if _st["on"]:
            stop()
            n = len(kept(_rec["log"]))
            self.report({'INFO'}, f"Timelapse: {n} picture{'s' if n != 1 else ''}. Make Video turns them into a film")
        else:
            try:
                start()
            except OSError as e:
                self.report({'ERROR'}, f"Timelapse: {e}")
                return {'CANCELLED'}
            self.report({'INFO'}, "Recording: a picture after each action")
        return {'FINISHED'}


class MODPRO_OT_timelapse_video(bpy.types.Operator):
    """Make an MP4 from the pictures of this file. It runs beside Blender, so you can go on working"""
    bl_idname = "modpro.timelapse_video"
    bl_label = "Make Video"

    speed: FloatProperty(name="Pictures per Second", default=6.0, min=1.0, max=24.0)
    names: BoolProperty(name="Tool Names", default=True, description="Write the name of each tool in the corner")
    spin: BoolProperty(name="Final Turn", default=True, description="End with the finished part, once around")

    @classmethod
    def poll(cls, context):
        if _st["job"] is not None:
            cls.poll_message_set("A video is being made")
            return False
        p = folder(context.scene)
        if p is None or not os.path.isdir(p):
            cls.poll_message_set("Nothing recorded in this file yet: start with Record Timelapse")
            return False
        return True

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=280)

    def draw(self, context):
        c = self.layout.column()
        c.use_property_split = True
        c.prop(self, "speed")
        c.prop(self, "names")
        c.prop(self, "spin")
        n = len(kept(read_log(folder(context.scene))))
        c.label(text=f"{n} pictures · about {n / self.speed + (4 if self.spin else 0):.0f} seconds")

    def execute(self, context):
        if _st["on"]:
            stop()
        path = folder(context.scene)
        rows = [r for r in kept(read_log(path)) if os.path.isfile(os.path.join(path, f"{r['i']:05d}.png"))]
        if not rows:
            self.report({'WARNING'}, "Timelapse: no pictures yet")
            return {'CANCELLED'}
        spin = 0
        if self.spin:
            try:
                spin = _spin(path)
            except Exception as e:
                print("Mako timelapse: no final turn:", e)
            off = _rec.pop("off", None)
            if off is not None:
                off.free()
        out = target_file()
        job = {"path": path, "out": out, "speed": self.speed, "names": self.names, "spin": spin,
               "rows": [[r["i"], r.get("label") or ""] for r in rows], "say": os.path.join(path, "progress.txt")}
        with open(os.path.join(path, "job.json"), "w", encoding="utf-8") as f:
            json.dump(job, f)
        try:
            os.remove(job["say"])
        except OSError:
            pass
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "timelapse_render.py")
        exe = bpy.app.binary_path
        cmd = [exe, "--background", "--factory-startup", "--python-exit-code", "1", "--python", script] if exe else [sys.executable, script]
        err = os.path.join(path, "video.log")
        with open(err, "w") as log:
            flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {}
            run = subprocess.Popen(cmd + ["--", os.path.join(path, "job.json")], stdout=log, stderr=log, stdin=subprocess.DEVNULL, **flags)
        _st["job"] = {"run": run, "out": out, "say": job["say"], "p": 0.0, "err": err, "path": path}
        _hud(True)
        if not bpy.app.timers.is_registered(_tick):
            bpy.app.timers.register(_tick, first_interval=TICK, persistent=True)
        self.report({'INFO'}, f"Making the video: {out}")
        return {'FINISHED'}


class MODPRO_OT_timelapse_settings(bpy.types.Operator):
    """Camera and size of the timelapse, how long a picture takes, and the space the pictures use"""
    bl_idname = "modpro.timelapse_settings"
    bl_label = "Timelapse Settings"

    delete: BoolProperty(name="Delete the Pictures of This File", default=False, options={'SKIP_SAVE'},
                         description="The video is not deleted. This cannot be undone")

    def invoke(self, context, event):
        self.delete = False
        p = folder(context.scene)
        self.info = []
        if p and os.path.isdir(p):
            log = [r for r in read_log(p) if "i" in r]
            size = sum(e.stat().st_size for e in os.scandir(p) if e.is_file())
            ms = sorted(r["ms"] for r in log)
            self.info = [f"{len(log)} pictures · {size / 1048576:.0f} MB"]
            if ms:
                self.info.append(f"Time for a picture: {ms[len(ms) // 2]:.0f} ms, at most {ms[-1]:.0f} ms")
        return context.window_manager.invoke_props_dialog(self, width=300)

    def draw(self, context):
        s = context.window_manager.modpro_timelapse
        c = self.layout.column()
        c.use_property_split = True
        c.prop(s, "camera")
        r = c.row()
        r.enabled = s.camera == 'TURN'
        r.prop(s, "turn")
        c.prop(s, "size")
        for t in getattr(self, "info", ()):
            c.label(text=t)
        if getattr(self, "info", None):
            c.prop(self, "delete")

    def execute(self, context):
        if self.delete:
            p = folder(context.scene)
            if _st["job"] is not None:
                self.report({'WARNING'}, "A video is being made from these pictures")
                return {'CANCELLED'}
            if _st["on"]:
                _st["dirty"] = 0.0
                stop()
            if p and os.path.isdir(p) and os.path.dirname(os.path.abspath(p)) == os.path.abspath(root()):
                shutil.rmtree(p, ignore_errors=True)
                del context.scene[TAG]
                self.report({'INFO'}, "Timelapse: pictures deleted")
        return {'FINISHED'}


_classes = (ModProTimelapse, MODPRO_OT_timelapse_record, MODPRO_OT_timelapse_video, MODPRO_OT_timelapse_settings)
_HOOKS = (("depsgraph_update_post", _on_depsgraph), ("undo_post", _on_undo), ("redo_post", _on_undo), ("load_post", _on_load))


def register():
    for c in _classes:
        bpy.utils.register_class(c)
    bpy.types.WindowManager.modpro_timelapse = bpy.props.PointerProperty(type=ModProTimelapse)
    for n, f in _HOOKS:
        h = getattr(bpy.app.handlers, n)
        if f not in h:
            h.append(f)


def unregister():
    _st["on"] = False
    for n, f in _HOOKS:
        h = getattr(bpy.app.handlers, n)
        if f in h:
            h.remove(f)
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _hud(False)
    off = _rec.pop("off", None)
    if off is not None:
        off.free()
    if _thread[0] is not None and _thread[0].is_alive():
        _queue.put(None)
    del bpy.types.WindowManager.modpro_timelapse
    for c in reversed(_classes):
        bpy.utils.unregister_class(c)
