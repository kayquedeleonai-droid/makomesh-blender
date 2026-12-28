# Mako Mesh — History timeline: the strip in the History card that replays the part step by step
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""History timeline: a thin strip in the History card plays the film of the part being built, step by step.

- Drag on the strip: the part is shown as it was after that step (a clay look in the brand colour, its edges dark);
  the real part is hidden in the view while the mouse is held and comes back on release. ▶ plays the whole film
  once and comes back to now.
- Fluid: each state comes from the History's per-step cache (history._prefix) the first time, then it is a ready
  set of triangles on the GPU: nothing is rebuilt per frame. The states are made ahead in a timer, one per tick,
  so the interface never stops (prepare()).
- Safe: the film never writes into the mesh. It draws over the view and hides the part with hide_set (no undo
  step); saving, loading or an edit of the part ends it.
- Export Timelapse: the same drawing done offscreen (the current view, or a 3/4 view), saved as PNG frames and
  joined into an MP4 with Blender's own FFmpeg (a temporary scene with the frames as an image strip). No render
  engine runs, so it is quick and works without a window.
"""

import math
import os
import shutil
import tempfile
import time

import bpy
from mathutils import Matrix, Vector

from . import history as H

MAX_TRIS = 600000           # heavier states keep their edges only
STEP_S = 0.28               # play: seconds per step
PLAY_MAX_S = 7.0            # play: the whole film at most
_frames = {}                # part pointer -> {"sig", "begin", "n", "f": {k: frame}}
_film = {"obj": None, "k": -1, "play": None, "hid": False}
_handles = []
_batches = {}


# ---------------------------------------------------------------------------
# The states (frames)
# ---------------------------------------------------------------------------

def _sig(obj):
    h = obj.modpro_hist
    ck = H.last_checkpoint(h)
    return hash((H._start_key(obj, h, ck), ck, tuple(H._step_key(st) for st in h.steps)))


def _entry(obj):
    h = obj.modpro_hist
    s = _sig(obj)
    e = _frames.get(obj.as_pointer())
    if e is None or e["sig"] != s:
        ck = H.last_checkpoint(h)
        e = {"sig": s, "begin": ck + 1 if ck >= 0 else 0, "n": len(h.steps), "f": {}}
        _frames[obj.as_pointer()] = e
        for k in [k for k in _batches if k[0] == obj.as_pointer()]:
            _batches.pop(k, None)
    return e


def span(obj):
    """(first, last) frame numbers: frame k = the part after k steps (the steps before a hand edit that changed the
    topology can't be rebuilt: the film starts at it)."""
    e = _entry(obj)
    return e["begin"], e["n"]


_LIGHT = Vector((0.35, -0.55, 0.76)).normalized()
_FILL = Vector((-0.6, 0.3, 0.2)).normalized()


def _arrays(obj, bm):
    import numpy as np
    me = bpy.data.meshes.get("Mako_film_tmp") or bpy.data.meshes.new("Mako_film_tmp")
    bm.to_mesh(me)
    try:
        nv = len(me.vertices)
        co = np.empty(nv * 3, np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        ne = len(me.edges)
        ev = np.empty(ne * 2, np.int32)
        me.edges.foreach_get("vertices", ev)
        edges = co[ev] if ne else np.zeros((0, 3), np.float32)
        me.calc_loop_triangles()
        nt = len(me.loop_triangles)
        tris = cols = None
        if 0 < nt <= MAX_TRIS:
            tv = np.empty(nt * 3, np.int32)
            me.loop_triangles.foreach_get("vertices", tv)
            tn = np.empty(nt * 3, np.float32)
            me.loop_triangles.foreach_get("normal", tn)
            tn = tn.reshape(-1, 3)
            m3 = obj.matrix_world.to_3x3().inverted_safe().transposed()
            wn = tn @ np.array(m3, np.float32).T
            wn /= np.maximum(np.linalg.norm(wn, axis=1), 1e-12)[:, None]
            key = np.clip(wn @ np.array(_LIGHT, np.float32), 0, 1)
            fill = np.clip(wn @ np.array(_FILL, np.float32), 0, 1)
            up = wn[:, 2] * 0.5 + 0.5
            base = np.array((0.72, 0.74, 0.78), np.float32)
            tint = np.array((0.36, 0.62, 1.0), np.float32)
            lum = (0.16 + 0.74 * key + 0.14 * fill)[:, None]
            c = base * lum + tint * (0.10 * up)[:, None]
            c = np.clip(c, 0, 1)
            cols = np.repeat(np.hstack((c, np.ones((nt, 1), np.float32))), 3, axis=0)
            tris = co[tv]
        return dict(tris=tris, cols=cols, edges=edges, faces=len(me.polygons), verts=nv)
    finally:
        me.clear_geometry()


def frame(obj, k):
    """The part after k steps, as drawable arrays (built once, then kept until the History changes)."""
    e = _entry(obj)
    k = max(e["begin"], min(e["n"], k))
    f = e["f"].get(k)
    if f is not None:
        return f
    h = obj.modpro_hist
    broken = [st.broken for st in h.steps]
    mods = H.mods_snapshot(obj)
    prev = H._guard
    H._guard = True
    t = time.perf_counter()
    try:
        bm = H.replay_to_bm(obj, upto=k)
    finally:
        H._guard = prev
        try:                                # the film leaves no marks: skipped flags and modifiers back
            for st, b in zip(h.steps, broken):
                if st.broken != b:
                    st.broken = b
            H.mods_restore(obj, mods)
        except AttributeError:
            pass
    if bm is None:
        return None
    try:
        f = _arrays(obj, bm)
    finally:
        bm.free()
    f["k"] = k
    f["ms"] = (time.perf_counter() - t) * 1000.0
    f["name"] = h.steps[k - 1].name if k > 0 else "Base"
    e["f"][k] = f
    return f


def ready(obj):
    """How many states are made (for the strip's loading fill) and how many there are (cheap: what is known)."""
    e = _frames.get(obj.as_pointer()) if obj is not None else None
    if e is None:
        return 0, 1
    return len(e["f"]), e["n"] - e["begin"] + 1


# ---------------------------------------------------------------------------
# Making the states ahead (one per timer tick)
# ---------------------------------------------------------------------------

_prep = {"obj": None}


def prepare(obj):
    """Make the film's states in the background (one per tick); the strip fills as they come."""
    if obj is None or obj.type != 'MESH' or len(obj.modpro_hist.steps) < 1:
        return
    _prep["obj"] = obj.name
    if not bpy.app.timers.is_registered(_prep_tick):
        bpy.app.timers.register(_prep_tick, first_interval=0.0)


def _prep_tick():
    obj = bpy.data.objects.get(_prep["obj"] or "")
    if obj is None or obj.type != 'MESH':
        _prep["obj"] = None
        return None
    e = _entry(obj)
    t0 = time.perf_counter()
    for k in range(e["begin"], e["n"] + 1):
        if k not in e["f"]:
            try:
                frame(obj, k)
            except Exception as ex:
                print("Mako timeline:", ex)
                _prep["obj"] = None
                return None
            _redraw_panel()
            if time.perf_counter() - t0 > 0.03:
                return 0.0
    _prep["obj"] = None
    return None


def _redraw_panel():
    try:
        from . import hud
        hud.tag_redraw()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Showing it: scrub, play, end
# ---------------------------------------------------------------------------

def active():
    return _film["obj"] is not None


def current(obj):
    """The frame shown now on this part, or None (not filming it)."""
    if obj is not None and _film["obj"] == obj.name:
        return _film["k"]
    return None


def _hide(obj, on):
    try:
        if on and obj.visible_get():
            obj.hide_set(True)
            _film["hid"] = True
        elif not on and _film["hid"]:
            obj.hide_set(False)
            _film["hid"] = False
    except RuntimeError:
        pass


def show(obj, k):
    """Show the part after k steps (starts the film on this part)."""
    if obj is None or obj.type != 'MESH':
        return False
    if obj.mode != 'OBJECT':
        return False
    if _film["obj"] not in (None, obj.name):
        end()
    f = frame(obj, k)
    if f is None:
        return False
    if _film["obj"] is None:
        _film["obj"] = obj.name
        _hide(obj, True)
        _ensure_handlers()
    _film["k"] = f["k"]
    _redraw_views()
    return True


def scrub(obj, fraction):
    b, n = span(obj)
    return show(obj, b + int(round(max(0.0, min(1.0, fraction)) * (n - b))))


def end():
    """Back to the real part."""
    if _film["play"] is not None and bpy.app.timers.is_registered(_play_tick):
        bpy.app.timers.unregister(_play_tick)
    _film["play"] = None
    obj = bpy.data.objects.get(_film["obj"] or "")
    if obj is not None:
        _hide(obj, False)
    _film.update(obj=None, k=-1, hid=False)
    _remove_handlers()
    _redraw_views()


def play(obj):
    """Play the whole film once (about STEP_S a step, PLAY_MAX_S at most), then back to now."""
    if obj is None or obj.type != 'MESH' or obj.mode != 'OBJECT':
        return False
    b, n = span(obj)
    if n - b < 1:
        return False
    if not show(obj, b):
        return False
    per = min(STEP_S, PLAY_MAX_S / max(n - b, 1))
    _film["play"] = (obj.name, time.time(), per, b, n)
    if not bpy.app.timers.is_registered(_play_tick):
        bpy.app.timers.register(_play_tick, first_interval=0.0)
    return True


def _play_tick():
    p = _film.get("play")
    if p is None:
        return None
    name, t0, per, b, n = p
    obj = bpy.data.objects.get(name)
    if obj is None or _film["obj"] != name:
        end()
        return None
    k = b + int((time.time() - t0) / per)
    if k > n + 2:                       # a short hold on the finished part, then back to now
        end()
        return None
    show(obj, min(k, n))
    return 1 / 30


def playing():
    return _film["play"] is not None


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _redraw_views():
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type == 'VIEW_3D':
                    a.tag_redraw()
    except Exception:
        pass


def _ensure_handlers():
    if not _handles:
        _handles.append((bpy.types.SpaceView3D.draw_handler_add(_draw_view, (), 'WINDOW', 'POST_VIEW'), 'WINDOW'))
        _handles.append((bpy.types.SpaceView3D.draw_handler_add(_draw_pixel, (), 'WINDOW', 'POST_PIXEL'), 'WINDOW'))


def _remove_handlers():
    while _handles:
        hd, kind = _handles.pop()
        try:
            bpy.types.SpaceView3D.draw_handler_remove(hd, kind)
        except (ValueError, RuntimeError):
            pass


def _batch(key, kind, shader, attrs):
    from gpu_extras.batch import batch_for_shader
    b = _batches.get(key)
    if b is None:
        b = batch_for_shader(shader, kind, attrs)
        _batches[key] = b
        if len(_batches) > 256:
            _batches.pop(next(iter(_batches)))
    return b


def draw_frame(obj, f, matrix=None, line_w=1.0, viewport=None):
    """Draw one state with the current view: clay faces, dark edges (also used offscreen by the export)."""
    import gpu
    key = (obj.as_pointer(), f["k"], id(f))
    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.depth_mask_set(True)
    gpu.state.face_culling_set('NONE')
    gpu.matrix.push()
    try:
        gpu.matrix.multiply_matrix(obj.matrix_world if matrix is None else matrix)
        if f["tris"] is not None:
            sh = gpu.shader.from_builtin('SMOOTH_COLOR')
            sh.bind()
            _batch(key + ("t",), 'TRIS', sh, {"pos": f["tris"], "color": f["cols"]}).draw(sh)
        if len(f["edges"]):
            gpu.state.blend_set('ALPHA')
            sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            sh.bind()
            vp = viewport or gpu.state.viewport_get()
            sh.uniform_float("viewportSize", (vp[2], vp[3]))
            sh.uniform_float("lineWidth", line_w)
            sh.uniform_float("color", (0.08, 0.09, 0.11, 0.55) if f["tris"] is not None else (0.62, 0.78, 1.0, 0.9))
            _batch(key + ("e",), 'LINES', sh, {"pos": f["edges"]}).draw(sh)
    finally:
        gpu.matrix.pop()
        gpu.state.blend_set('NONE')
        gpu.state.depth_mask_set(False)
        gpu.state.depth_test_set('NONE')


def _draw_view():
    obj = bpy.data.objects.get(_film["obj"] or "")
    if obj is None or _film["k"] < 0:
        return
    f = _entry(obj)["f"].get(_film["k"])
    if f is None:
        return
    try:
        draw_frame(obj, f)
    except Exception as e:
        print("Mako timeline draw:", e)


def label(obj, k):
    b, n = span(obj)
    f = _entry(obj)["f"].get(k)
    name = f["name"] if f else ""
    if k <= b:
        return "Start · " + ("the base" if b == 0 else "after the hand edit") + (f" · {f['faces']:,} faces" if f else "")
    return f"Step {k} of {n} · {name}" + (f" · {f['faces']:,} faces" if f else "")


def pill(region, s, txt, icon="History"):
    """A label pill at the bottom of the view (the History preview's look)."""
    from . import gxui as U
    U.tone()
    fs = U.S(U.FS_SM, s)
    h = U.S(28, s)
    w = int(U.tw(txt, fs)) + U.S(40, s)
    x = (region.width - w) // 2
    y = U.S(24, s)
    U.shadow(x, y, w, h, h // 2, s, 0.8)
    U.card(x, y, w, h, h // 2, U.col("panel"), U.hx(U.BRAND, 0.85))
    U.icon(icon, x + U.S(16, s), y + h / 2, U.S(12, s), U.hx(U.BRAND))
    U.text(x + U.S(28, s), U.base(y, h, fs), txt, fs, U.col("txt"))


def _draw_pixel():
    obj = bpy.data.objects.get(_film["obj"] or "")
    region = bpy.context.region
    if obj is None or region is None:
        return
    try:
        from . import gxui as U
        pill(region, U.scale(), label(obj, _film["k"]), "play" if playing() else "History")
    except Exception as e:
        print("Mako timeline label:", e)


# ---------------------------------------------------------------------------
# Export (MP4 / PNG frames), offscreen
# ---------------------------------------------------------------------------

def _auto_view(obj, frames_, aspect):
    """A 3/4 view that frames the finished part: (view matrix, projection matrix)."""
    import numpy as np
    pts = []
    for f in frames_:
        src = f["tris"] if f["tris"] is not None else f["edges"]
        if src is not None and len(src):
            pts.append(np.asarray(src))
    mw = obj.matrix_world
    if pts:
        P = np.vstack(pts)
        lo, hi = P.min(0), P.max(0)
        corners = [mw @ Vector((x, y, z)) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    else:
        corners = [mw.translation.copy()]
    c = sum(corners, Vector()) / len(corners)
    r = max(max((p - c).length for p in corners), 1e-3)
    d = Vector((1.0, -1.25, 0.85)).normalized()
    fov = math.radians(32)
    dist = r / math.sin(fov / 2) * 1.08
    eye = c + d * dist
    fwd = (c - eye).normalized()
    side = fwd.cross(Vector((0, 0, 1))).normalized()
    up = side.cross(fwd)
    view = Matrix((side.to_4d(), up.to_4d(), (-fwd).to_4d(), (0, 0, 0, 1)))
    view[0][3], view[1][3], view[2][3] = -side.dot(eye), -up.dot(eye), fwd.dot(eye)
    near, far = dist * 0.05, dist * 4
    t = 1 / math.tan(fov / 2)
    proj = Matrix(((t / aspect, 0, 0, 0), (0, t, 0, 0), (0, 0, (far + near) / (near - far), 2 * far * near / (near - far)),
                   (0, 0, -1, 0)))
    return view, proj


def render_frames(obj, folder, size=(1280, 720), view=None, hold_s=0.35, end_s=1.5, fps=30, label_on=True):
    """Draw every state offscreen and save them as PNGs (each state held hold_s, the finished part end_s).
    view: (view matrix, projection matrix) or None (3/4 view). Returns the list of PNG paths, one per video frame."""
    import gpu
    import numpy as np
    W, Hh = size
    b, n = span(obj)
    states = [frame(obj, k) for k in range(b, n + 1)]
    states = [f for f in states if f is not None]
    if not states:
        return []
    vm, pm = view if view is not None else _auto_view(obj, states[-1:], W / Hh)
    os.makedirs(folder, exist_ok=True)
    img = bpy.data.images.new("Mako_timelapse_tmp", W, Hh, alpha=False)
    off = gpu.types.GPUOffScreen(W, Hh, format='RGBA8')
    out = []
    try:
        for si, f in enumerate(states):
            with off.bind():
                fb = gpu.state.active_framebuffer_get()
                fb.clear(color=(0.105, 0.11, 0.125, 1.0), depth=1.0)
                with gpu.matrix.push_pop():
                    gpu.matrix.load_matrix(vm)
                    gpu.matrix.load_projection_matrix(pm)
                    draw_frame(obj, f, line_w=1.25, viewport=(0, 0, W, Hh))
                if label_on:
                    _draw_label_offscreen(W, Hh, label(obj, f["k"]))
                px = np.array(fb.read_color(0, 0, W, Hh, 4, 0, 'FLOAT').to_list(), np.float32).reshape(-1)
            img.pixels.foreach_set(px)
            path = os.path.join(folder, f"state_{si:04d}.png")
            img.filepath_raw = path
            img.file_format = 'PNG'
            img.save()
            reps = max(1, int(round((end_s if si == len(states) - 1 else hold_s) * fps)))
            for _r in range(reps):
                p2 = os.path.join(folder, f"frame_{len(out):05d}.png")
                shutil.copyfile(path, p2)
                out.append(p2)
    finally:
        off.free()
        bpy.data.images.remove(img)
        for k in [k for k in _batches if k[0] == obj.as_pointer()]:
            _batches.pop(k, None)           # batches made in this offscreen context: made again for the view
    return out


def _draw_label_offscreen(W, Hh, txt):
    import blf
    import gpu
    with gpu.matrix.push_pop():
        gpu.matrix.load_matrix(Matrix.Identity(4))
        gpu.matrix.load_projection_matrix(Matrix(((2 / W, 0, 0, -1), (0, 2 / Hh, 0, -1), (0, 0, 1, 0), (0, 0, 0, 1))))
        size = max(12, Hh // 40)
        blf.size(0, size)
        blf.color(0, 0.9, 0.93, 1.0, 0.95)
        blf.position(0, size * 1.5, size * 1.5, 0)
        blf.draw(0, txt)


def encode_mp4(frames_, path, size=(1280, 720), fps=30):
    """Join PNG frames into an MP4 (H.264) with Blender's FFmpeg: a temporary scene with them as an image strip."""
    if not frames_:
        return False
    sc = bpy.data.scenes.new("Mako Timelapse")
    try:
        r = sc.render
        r.resolution_x, r.resolution_y = size
        r.resolution_percentage = 100
        r.fps = fps
        ims = r.image_settings
        if hasattr(ims, "media_type"):
            ims.media_type = 'VIDEO'
        ims.file_format = 'FFMPEG'
        r.ffmpeg.format = 'MPEG4'
        r.ffmpeg.codec = 'H264'
        try:
            r.ffmpeg.constant_rate_factor = 'HIGH'
        except (TypeError, AttributeError):
            pass
        r.use_sequencer = True
        r.filepath = path
        ed = sc.sequence_editor_create()
        strips = ed.strips if hasattr(ed, "strips") else ed.sequences
        st = strips.new_image("frames", frames_[0], 1, 1)
        for p in frames_[1:]:
            st.elements.append(os.path.basename(p))
        sc.frame_start = 1
        sc.frame_end = len(frames_)
        with bpy.context.temp_override(scene=sc):
            bpy.ops.render.render(animation=True, scene=sc.name)
        return os.path.exists(path) and os.path.getsize(path) > 0
    finally:
        bpy.data.scenes.remove(sc)


def export(obj, path, size=(1280, 720), fps=30, keep_png=False, view=None):
    """Timelapse of obj's History to path (.mp4, or a folder of PNGs when path has no .mp4). Returns (ok, message)."""
    tmp = tempfile.mkdtemp(prefix="mako_timelapse_")
    try:
        frames_ = render_frames(obj, tmp, size, view, fps=fps)
        if not frames_:
            return False, "No states to show"
        if not path.lower().endswith(".mp4"):
            os.makedirs(path, exist_ok=True)
            for p in sorted(x for x in os.listdir(tmp) if x.startswith("state_")):
                shutil.copyfile(os.path.join(tmp, p), os.path.join(path, p))
            return True, f"PNG frames saved to {path}"
        ok = encode_mp4(frames_, path, size, fps)
        if keep_png:
            folder = os.path.splitext(path)[0] + "_frames"
            os.makedirs(folder, exist_ok=True)
            for p in sorted(x for x in os.listdir(tmp) if x.startswith("state_")):
                shutil.copyfile(os.path.join(tmp, p), os.path.join(folder, p))
        return ok, (f"Timelapse saved: {os.path.basename(path)} ({len(frames_) / fps:.1f} s)" if ok else
                    "Couldn't write the video (FFmpeg)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _region_view(context):
    rv = getattr(context, "region_data", None)
    if rv is None:
        for a in getattr(context.screen, "areas", []):
            if a.type == 'VIEW_3D':
                rv = a.spaces.active.region_3d
                break
    return rv


class MODPRO_OT_hist_timelapse(bpy.types.Operator):
    """Save the film of the part being built, step by step, as an MP4 video (from the current view)"""
    bl_idname = "modpro.hist_timelapse"
    bl_label = "Export Timelapse"
    bl_options = {'REGISTER'}

    filepath: bpy.props.StringProperty(subtype='FILE_PATH')
    filter_glob: bpy.props.StringProperty(default="*.mp4", options={'HIDDEN'})
    use_view: bpy.props.BoolProperty(name="From the Current View", default=True,
                                     description="Off: a 3/4 view that frames the part")
    keep_png: bpy.props.BoolProperty(name="Keep PNG Frames", default=False,
                                     description="Also save one PNG per step, next to the video")
    resolution: bpy.props.EnumProperty(name="Size", default='720', items=[
        ('720', "1280 × 720", ""), ('1080', "1920 × 1080", ""), ('SQUARE', "1080 × 1080", "For social posts")])

    @classmethod
    def poll(cls, context):
        o = context.active_object
        if o is None or o.type != 'MESH' or len(o.modpro_hist.steps) < 1:
            cls.poll_message_set("Select a part with History steps")
            return False
        return True

    def invoke(self, context, event):
        self.filepath = bpy.path.clean_name(context.active_object.name) + "_timelapse.mp4"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        o = context.active_object
        size = {'720': (1280, 720), '1080': (1920, 1080), 'SQUARE': (1080, 1080)}[self.resolution]
        view = None
        rv = _region_view(context) if self.use_view else None
        if rv is not None:
            view = (rv.view_matrix.copy(), rv.window_matrix.copy())
            # the window matrix has the viewport's aspect: fit it to the video's
            a = size[0] / size[1]
            pm = view[1].copy()
            pm[0][0] = pm[1][1] / a if rv.is_perspective else pm[0][0]
            view = (view[0], pm)
        end()
        path = bpy.path.abspath(self.filepath)
        if not path.lower().endswith(".mp4"):
            path += ".mp4"
        ok, msg = export(o, path, size, keep_png=self.keep_png, view=view)
        self.report({'INFO'} if ok else {'WARNING'}, msg)
        return {'FINISHED'} if ok else {'CANCELLED'}


class MODPRO_OT_hist_play(bpy.types.Operator):
    """Play the film of the part being built, step by step (click again or Esc to stop)"""
    bl_idname = "modpro.hist_play"
    bl_label = "Play History"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and len(o.modpro_hist.steps) > 0 and context.mode == 'OBJECT'

    def execute(self, context):
        if playing():
            end()
            return {'FINISHED'}
        return {'FINISHED'} if play(context.active_object) else {'CANCELLED'}


class MODPRO_MT_hist_film(bpy.types.Menu):
    """Right-click the History timeline"""
    bl_idname = "MODPRO_MT_hist_film"
    bl_label = "Timeline"

    def draw(self, context):
        lay = self.layout
        lay.operator("modpro.hist_play", text="Stop" if playing() else "Play", icon='PLAY')
        lay.operator("modpro.hist_timelapse", text="Export Timelapse (MP4)…", icon='FILE_MOVIE')


classes = (MODPRO_OT_hist_timelapse, MODPRO_OT_hist_play, MODPRO_MT_hist_film)


@bpy.app.handlers.persistent
def _on_load(_d):
    _film.update(obj=None, k=-1, hid=False, play=None)
    _remove_handlers()
    _frames.clear()
    _batches.clear()
    _prep["obj"] = None


@bpy.app.handlers.persistent
def _on_save(_d):
    if active():
        end()                               # never save the part hidden


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph):
    if not active():
        return
    obj = bpy.data.objects.get(_film["obj"] or "")
    e = _frames.get(obj.as_pointer()) if obj is not None else None
    try:                                    # a step of the part changed (an edit, undo): the film is over
        if obj is None or e is None or e["sig"] != _sig(obj):
            end()
    except (AttributeError, ReferenceError):
        end()


def register():
    for c in classes:
        bpy.utils.register_class(c)
    for lst, fn in ((bpy.app.handlers.load_post, _on_load), (bpy.app.handlers.save_pre, _on_save),
                    (bpy.app.handlers.depsgraph_update_post, _on_depsgraph)):
        if fn not in lst:
            lst.append(fn)


def unregister():
    end()
    for t in (_prep_tick, _play_tick):
        if bpy.app.timers.is_registered(t):
            bpy.app.timers.unregister(t)
    for lst, fn in ((bpy.app.handlers.load_post, _on_load), (bpy.app.handlers.save_pre, _on_save),
                    (bpy.app.handlers.depsgraph_update_post, _on_depsgraph)):
        if fn in lst:
            lst.remove(fn)
    _on_load(None)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
