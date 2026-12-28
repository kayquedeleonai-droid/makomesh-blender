# Mako Mesh — History preview: a ghost of the part as it was after the hovered step
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""History preview: hover a History step and see the part as it was right after that step, as a ghost over the
viewport (blue see-through faces and edges), with a small label: step, name, face count.

API for the panel (call from its hover code):
    histpreview.show(obj, step_index)   # start / move the preview (cheap when the step is cached)
    histpreview.hide()                  # stop it

The state is rebuilt with history.replay_to_bm(obj, upto=step_index + 1) on a throw-away bmesh — the part itself is
never touched — and cached per step, keyed by everything that made it (the steps' values up to that step), so
moving the mouse along the list is instant after the first pass. Steps before a manual topology edit (a lock) can't
be rebuilt; they show "locked" instead of a wrong mesh."""

import time

import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from . import gxui as U

MAX_TRIS = 400000          # a heavier state shows its edges only
CACHE_MAX = 48

_cache = {}                # (obj ptr, step, signature) -> data
_order = []
_st = {"obj": None, "obj_ptr": 0, "step": -1, "data": None, "pending": None, "t": 0.0}
_handles = {"view": None, "pixel": None}
_batches = {}


def _signature(obj, i):
    from . import history as H
    h = H.hist(obj)
    keys = [H._step_key(h.steps[j]) for j in range(min(i + 1, len(h.steps)))]
    ck = H.last_checkpoint(h)
    # the start of the History too (a procedural part's settings, the base mesh) and the part's rotation / scale
    return hash((H._start_key(obj, h, ck), tuple(keys), ck))


def compute(obj, i):
    """dict(tris, edges, verts, faces, name, locked) of the part right after step i (0-based), or None."""
    from . import history as H
    h = H.hist(obj)
    n = len(h.steps)
    if not (0 <= i < n):
        return None
    ck = H.last_checkpoint(h)
    name = h.steps[i].name
    if 0 <= ck and i < ck:
        return dict(tris=[], edges=[], verts=0, faces=0, name=name, locked=True, step=i, total=n)
    broken = [st.broken for st in h.steps]
    mods = H.mods_snapshot(obj)            # steps that drive modifiers (Sharpen, Variable Bevel...) set them
    prev = H._guard
    H._guard = True
    skipped = False
    try:
        bm = H.replay_to_bm(obj, upto=i + 1)
        skipped = h.steps[i].enabled and h.steps[i].broken
    finally:
        H._guard = prev
        try:                               # a preview must not leave marks: broken flags and modifiers back
            for st, b in zip(h.steps, broken):
                if st.broken != b:
                    st.broken = b
            H.mods_restore(obj, mods)
        except AttributeError:
            pass
    if bm is None:
        return None
    try:
        tris = []
        loops = bm.calc_loop_triangles()
        if len(loops) <= MAX_TRIS:
            tris = [tuple(l.vert.co) for tri in loops for l in tri]
        edges = [tuple(v.co) for e in bm.edges for v in e.verts]
        data = dict(tris=tris, edges=edges, verts=len(bm.verts), faces=len(bm.faces), name=name, locked=False,
                    step=i, total=n, off=not h.steps[i].enabled, skipped=skipped)
    finally:
        bm.free()
    return data


def preview_data(obj, i):
    """Cached compute()."""
    if obj is None or obj.type != 'MESH':
        return None
    k = (obj.as_pointer(), i, _signature(obj, i))
    d = _cache.get(k)
    if d is None:
        d = compute(obj, i)
        if d is None:
            return None
        _cache[k] = d
        _order.append(k)
        while len(_order) > CACHE_MAX:
            old = _order.pop(0)
            _cache.pop(old, None)
            _batches.pop(old, None)
    return d, k


def clear_cache():
    _cache.clear()
    _order.clear()
    _batches.clear()


def _ensure_handlers():
    if _handles["view"] is None:
        _handles["view"] = bpy.types.SpaceView3D.draw_handler_add(_draw_view, (), 'WINDOW', 'POST_VIEW')
    if _handles["pixel"] is None:
        _handles["pixel"] = bpy.types.SpaceView3D.draw_handler_add(_draw_pixel, (), 'WINDOW', 'POST_PIXEL')


def _remove_handlers():
    for k, kind in (("view", 'WINDOW'), ("pixel", 'WINDOW')):
        if _handles[k] is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(_handles[k], kind)
            except (ValueError, RuntimeError):
                pass
            _handles[k] = None


def _compute_later():
    p = _st.get("pending")
    _st["pending"] = None
    if p is None:
        return None
    obj_name, i = p
    obj = bpy.data.objects.get(obj_name)
    if obj is not None and _st["obj"] == obj_name and _st["step"] == i:
        try:
            got = preview_data(obj, i)
            _st["data"] = got
        except Exception as e:
            print("Mako History preview:", e)
            _st["data"] = None
        U.redraw_views()
    return None


def show(obj, step_index):
    """Ghost of obj as it was right after History step step_index. Safe to call on every mouse move."""
    if obj is None or obj.type != 'MESH':
        hide()
        return False
    if _st["obj"] == obj.name and _st["step"] == step_index and _st["data"] is not None:
        return True
    _st.update(obj=obj.name, obj_ptr=obj.as_pointer(), step=step_index, t=time.time())
    _ensure_handlers()
    try:
        _st["data"] = preview_data(obj, step_index)
    except AttributeError:          # called while Blender draws (no writes allowed): build it right after
        _st["data"] = None
        _st["pending"] = (obj.name, step_index)
        if not bpy.app.timers.is_registered(_compute_later):
            bpy.app.timers.register(_compute_later, first_interval=0.0)
    except Exception as e:
        print("Mako History preview:", e)
        _st["data"] = None
    U.redraw_views()
    return _st["data"] is not None


def hide():
    was = _st["obj"] is not None
    _st.update(obj=None, obj_ptr=0, step=-1, data=None, pending=None)
    _remove_handlers()
    if was:
        U.redraw_views()


def is_shown():
    return _st["obj"] is not None


_sh = {}


def _shader(name):
    s = _sh.get(name)
    if s is None:
        s = _sh[name] = gpu.shader.from_builtin(name)
    return s


def _batch(key, kind, coords):
    b = _batches.get((key, kind))
    if b is None:
        sh = _shader('UNIFORM_COLOR') if kind == 'TRIS' else _shader('POLYLINE_UNIFORM_COLOR')
        b = _batches[(key, kind)] = batch_for_shader(sh, kind, {"pos": coords})
    return b


def _draw_view():
    got = _st.get("data")
    if not got or _st["obj"] is None:
        return
    data, key = got
    if data.get("locked"):
        return
    obj = bpy.data.objects.get(_st["obj"])
    if obj is None:
        return
    try:
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        gpu.state.depth_mask_set(False)
        gpu.matrix.push()
        gpu.matrix.multiply_matrix(obj.matrix_world)
        br = U.hx(U.BRAND)
        if data["tris"]:
            sh = _shader('UNIFORM_COLOR')
            sh.bind()
            sh.uniform_float("color", (br[0], br[1], br[2], 0.10))
            _batch(key, 'TRIS', data["tris"]).draw(sh)
        if data["edges"]:
            sh = _shader('POLYLINE_UNIFORM_COLOR')
            sh.bind()
            vp = gpu.state.viewport_get()
            sh.uniform_float("viewportSize", (vp[2], vp[3]))
            sh.uniform_float("lineWidth", 1.25)
            sh.uniform_float("color", (0.62, 0.78, 1.0, 0.75))
            _batch(key, 'LINES', data["edges"]).draw(sh)
        gpu.matrix.pop()
    except Exception as e:
        print("Mako History preview draw:", e)
    finally:
        gpu.state.depth_test_set('NONE')
        gpu.state.blend_set('NONE')


def label_text(data):
    if data is None:
        return "History preview"
    head = f"Step {data['step'] + 1} of {data['total']} · {data['name']}"
    if data.get("locked"):
        return head + " · locked (before a hand edit): no preview"
    if data.get("off"):                     # the ghost is the part without it: say so
        head += " · off (shown without it)"
    elif data.get("skipped"):
        head += " · skipped (shown without it)"
    return head + f" · {data['faces']:,} faces"


def _draw_pixel():
    if _st["obj"] is None:
        return
    region = bpy.context.region
    if region is None:
        return
    try:
        draw_label(region, U.scale(), (_st.get("data") or (None, None))[0])
    except Exception as e:
        print("Mako History preview label:", e)


def draw_label(region, s, data):
    U.tone()
    txt = label_text(data) if data is not None else ("Building preview…" if _st.get("pending") else
                                                     "History preview")
    fs = U.S(U.FS_SM, s)
    h = U.S(28, s)
    w = int(U.tw(txt, fs)) + U.S(40, s)
    x = (region.width - w) // 2
    y = U.S(24, s)
    U.shadow(x, y, w, h, h // 2, s, 0.8)
    U.card(x, y, w, h, h // 2, U.col("panel"), U.hx(U.BRAND, 0.85))
    U.icon("History", x + U.S(16, s), y + h / 2, U.S(12, s), U.hx(U.BRAND))
    U.text(x + U.S(28, s), U.base(y, h, fs), txt, fs, U.col("txt"))


class MODPRO_OT_history_preview(bpy.types.Operator):
    """Preview the active part as it was right after a History step (a ghost over the viewport)"""
    bl_idname = "modpro.history_preview"
    bl_label = "History Preview"
    bl_options = {'INTERNAL'}

    step: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        o = context.active_object
        if self.step < 0 or o is None:
            hide()
            return {'FINISHED'}
        if not show(o, self.step):
            self.report({'WARNING'}, "No preview for this step")
        return {'FINISHED'}


@bpy.app.handlers.persistent
def _on_load(_d):
    hide()
    clear_cache()
    try:
        from . import history as H
        H.clear_cache()             # the in-memory rebuild cache belongs to the file that was open
    except Exception:
        pass
classes = (MODPRO_OT_history_preview,)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    if bpy.app.timers.is_registered(_compute_later):     # a pending ghost build must not run on a disabled add-on
        bpy.app.timers.unregister(_compute_later)
    hide()
    clear_cache()
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
