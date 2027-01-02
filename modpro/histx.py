# Mako Mesh — History tools: multi-step edits, copy / paste between parts, linked steps, recipes
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""History 2: several steps at once, copy / paste them between parts, shared (linked) steps, recipes, and the
rollback while a value is dragged on a heavy part.

- Picking: click a step = that step; Ctrl+click adds / removes one; Shift+click picks a run. The picked steps are
  what Copy Steps and Save as Recipe use (none picked: the active step).
- Copy / Paste: the picked steps go to a clipboard (values, on / off, where they were applied: found on the other
  part by the place relative to its box, like Copy to Selected). Paste puts them at the end of every selected part's
  History. A step whose place isn't on that part is skipped (or kept red, to fix: the operator's redo panel).
- Shared steps: Paste Linked (and Apply Recipe › Linked) give the copies one link id. Their values and on / off are
  shared: change one on any part and all change (history.REPLAY_HOOKS). Each part keeps its own selection. Unlink
  makes a step its own again. A group of one is a plain step.
- Recipes: named lists of steps, saved beside the add-on's settings file (mako_recipes.json, not inside the add-on:
  an update doesn't touch them). Apply puts them on the selected parts (optionally fitted to the part's size,
  optionally linked). Import / Export: .json files.
- Rollback: dragging a value in the balloon of an early step of a heavy part (the full rebuild took more than
  ROLL_MS) shows the part only up to that step while the mouse moves, then rebuilds the rest once on release.
"""

import json
import os
import time
import uuid

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty

from . import history as H
from . import geomops as G

LOCAL_FIELDS = {"vb_uid"}          # per-part ids: never copied as a value, never shared
NOT_COPIED = {'MOVE', 'CHECKPOINT', 'CUT', 'STENCIL', 'GRID', 'PLATE'}  # hand edits and cuts belong to their part
ROLL_MS = 120.0                    # a rebuild slower than this: drag with the rollback


# ---------------------------------------------------------------------------
# Picking several steps
# ---------------------------------------------------------------------------

_pick = {}          # part name -> {"n": steps when picked, "set": {indices}, "anchor": index}


def _pk(obj):
    h = obj.modpro_hist
    p = _pick.get(obj.name)
    if p is None or p["n"] != len(h.steps) or p.get("ptr") != obj.as_pointer():
        return None
    return p


def pick(obj, idx, mode='SET'):
    """mode: SET (only idx), TOGGLE (Ctrl+click), RANGE (Shift+click, from the last plain click)."""
    h = obj.modpro_hist
    n = len(h.steps)
    if not 0 <= idx < n:
        _pick.pop(obj.name, None)
        return
    p = _pk(obj)
    if mode == 'SET' or p is None:
        cur = {h.active} if (p is None and mode != 'SET' and 0 <= h.active < n) else set()
        p = {"n": n, "set": cur, "anchor": h.active if cur else idx}
        if mode == 'SET':
            p["set"], p["anchor"], p["ptr"] = {idx}, idx, obj.as_pointer()
            _pick[obj.name] = p
            return
    if mode == 'TOGGLE':
        p["set"] ^= {idx}
        if not p["set"]:
            p["set"] = {idx}
    elif mode == 'RANGE':
        a = p["anchor"] if 0 <= p["anchor"] < n else idx
        p["set"] = set(range(min(a, idx), max(a, idx) + 1))
    p["n"] = n
    p["ptr"] = obj.as_pointer()
    _pick[obj.name] = p


def picked(obj):
    """The picked steps, in order (none picked: the active step)."""
    h = obj.modpro_hist
    p = _pk(obj)
    if p is not None and len(p["set"]) > 1:
        return sorted(i for i in p["set"] if 0 <= i < len(h.steps))
    return [h.active] if 0 <= h.active < len(h.steps) else []


def multi(obj):
    """The picked steps when more than one is picked (the card marks them), else an empty set."""
    p = _pk(obj)
    return set(p["set"]) if p is not None and len(p["set"]) > 1 else set()


# ---------------------------------------------------------------------------
# A step as a plain record (clipboard, recipes)
# ---------------------------------------------------------------------------

def _value(v):
    if isinstance(v, (str, int, float, bool)):
        return v
    try:
        return [float(x) for x in v]
    except TypeError:
        return str(v)


def shared_fields():
    return [k for k in H.STEP_FIELDS if k not in LOCAL_FIELDS]


def record(st):
    return {"op": st.op, "name": st.name, "enabled": bool(st.enabled), "sel": st.sel, "data": st.data,
            "v": {k: _value(getattr(st, k)) for k in shared_fields()}}


def _write(st, rec, scale=1.0):
    """Fill step st from a record (no rebuild: the caller rebuilds once)."""
    prev = H._guard
    H._guard = True
    try:
        st.op = rec["op"]
        st.name = rec.get("name") or G.TITLES.get(rec["op"], rec["op"])
        st.enabled = bool(rec.get("enabled", True))
        st.sel = rec.get("sel", "")
        st.data = rec.get("data", "")
        for k, v in rec.get("v", {}).items():
            prop = H.STEP_FIELDS.get(k)
            if prop is None:
                continue                # a field of a kind this version doesn't have
            kw = getattr(prop, "keywords", {})
            if scale != 1.0 and kw.get("subtype") == 'DISTANCE' and isinstance(v, float) and k != "clean_dist":
                v = v * scale
            try:
                setattr(st, k, v)
            except (TypeError, ValueError, AttributeError):
                pass
    finally:
        H._guard = prev


def part_size(obj):
    """The diagonal of the part's own box (mesh space): recipes are fitted by it."""
    me = obj.data
    if me is None or not len(me.vertices):
        return 1.0
    import numpy as np
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    return max(float(np.linalg.norm(co.max(0) - co.min(0))), 1e-6)


# ---------------------------------------------------------------------------
# Clipboard + paste
# ---------------------------------------------------------------------------

clip = {"steps": [], "src": "", "idx": [], "left_out": 0}


def copy_steps(obj, indices=None):
    """Copies the picked (or given) steps. Returns (copied, left out: hand edits)."""
    h = obj.modpro_hist
    idx = picked(obj) if indices is None else [i for i in indices if 0 <= i < len(h.steps)]
    ok = [i for i in idx if h.steps[i].op not in NOT_COPIED]
    clip["steps"] = [record(h.steps[i]) for i in ok]
    clip["src"] = obj.name
    clip["idx"] = ok
    clip["left_out"] = len(idx) - len(ok)
    return len(ok), len(idx) - len(ok)


def _new_link():
    return "L" + uuid.uuid4().hex[:12]


def paste(targets, recs, linked=False, missing='SKIP', scale_to=None, src=None):
    """Puts the records at the end of each target's History (one rebuild per part). linked: the new steps share
    their values with each other (and with the source steps, src = (part name, [indices]) when they still exist).
    missing: 'SKIP' drops a step whose place isn't on that part, 'KEEP' leaves it red. scale_to: recipe size (fit
    the distances to each part's size). Returns {part name: (pasted, [names that didn't fit])} and a list of
    parts that can't take steps."""
    out, refused = {}, []
    recs = [r for r in recs if r.get("op") not in NOT_COPIED and r.get("op") in G.TITLES]
    if not recs:
        return out, refused
    links = [None] * len(recs)
    if linked:
        so = bpy.data.objects.get(src[0]) if src else None
        for k, r in enumerate(recs):
            lid = None
            if so is not None and k < len(src[1]) and src[1][k] < len(so.modpro_hist.steps):
                sst = so.modpro_hist.steps[src[1][k]]
                if sst.op == r["op"]:
                    lid = sst.link or _new_link()
                    sst.link = lid           # the source joins the group
            links[k] = lid or _new_link()
    seen = set()
    for o in targets:
        if o is None or o.type != 'MESH' or o.data in seen:
            continue
        seen.add(o.data)                    # linked duplicates (Alt+D) share one History: once is enough
        if H.not_editable(o):
            refused.append(o.name)
            continue
        h = o.modpro_hist
        bm, owned = H.current_bm(o)
        started = not len(h.steps) and h.base_mesh is None and not h.result_sig
        if not len(h.steps) and h.base_mesh is None:
            H.start_history(o, bm)
        if owned:
            bm.free()
        H.record_manual(o)
        n0 = len(h.steps)
        scale = (part_size(o) / scale_to) if scale_to else 1.0
        for r, lid in zip(recs, links):
            st = h.steps.add()
            _write(st, r, scale)
            prev = H._guard
            H._guard = True
            try:
                st.ui_open = False
                if st.op == 'VBEVEL':
                    st.vb_uid = H.next_vb_uid(o)
                st.link = lid or ""
            finally:
                H._guard = prev
        H.replay(o, check_manual=False)
        bad = [i for i in range(n0, len(h.steps)) if h.steps[i].broken and h.steps[i].enabled]
        names = [h.steps[i].name for i in bad]
        if bad and missing == 'SKIP':
            dropped = set()
            prev = H._guard
            H._guard = True
            try:
                for i in reversed(bad):
                    dropped |= H._step_mods(h.steps[i])
                    h.steps.remove(i)
            finally:
                H._guard = prev
            H.replay(o, check_manual=False)
            H.reconcile_mods(o, dropped)
        got = len(h.steps) - n0
        if got <= 0:
            H._drop_new_history(o, started)
        else:
            h.active = len(h.steps) - 1
            H.settle_cuts(h)
        out[o.name] = (got if missing == 'SKIP' else got - len(bad), names)
    return out, refused


def paste_message(out, refused, total):
    parts = len(out)
    full = sum(1 for got, bad in out.values() if not bad)
    pasted = sum(got for got, _b in out.values())
    if not parts:
        return "Nothing pasted" + (f" · {refused[0]} can't take steps" if refused else "")
    msg = (f"Pasted {total} step{'s' if total != 1 else ''} on {parts} part{'s' if parts != 1 else ''}"
           if full == parts else f"Pasted {pasted} of {total * parts} steps on {parts} part{'s' if parts != 1 else ''}")
    misses = [(n, bad) for n, (_g, bad) in out.items() if bad]
    if misses:
        n, bad = misses[0]
        msg += f" · {bad[0]} didn't fit on {n}" + (f" (+{len(misses) - 1} more)" if len(misses) > 1 else "")
    if refused:
        msg += f" · {refused[0]} can't take steps"
    return msg


# ---------------------------------------------------------------------------
# Shared (linked) steps
# ---------------------------------------------------------------------------

_known = {}         # link id -> the values last shared (which member changed is the one that differs)
_busy = [False]


def values(st):
    vals = [bool(st.enabled)]
    for k in shared_fields():
        v = getattr(st, k)
        vals.append(v if isinstance(v, (str, int, float, bool)) else tuple(v))
    return tuple(vals)


def _set_values(st, vals):
    prev = H._guard
    H._guard = True
    try:
        if st.enabled != vals[0]:
            st.enabled = vals[0]
        for k, v in zip(shared_fields(), vals[1:]):
            cur = getattr(st, k)
            if (cur if isinstance(cur, (str, int, float, bool)) else tuple(cur)) != v:
                setattr(st, k, v)
    finally:
        H._guard = prev


def members(link):
    """[(part, step index)] of every step that has this link id (all parts in the file)."""
    out = []
    if not link:
        return out
    for o in bpy.data.objects:
        if o.type != 'MESH':
            continue
        try:
            steps = o.modpro_hist.steps
        except AttributeError:
            continue
        for j, s in enumerate(steps):
            if s.link == link:
                out.append((o, j))
    return out


def shared_parts(st):
    """The other parts that share step st (a group of one is a plain step)."""
    if not st.link:
        return []
    me = st.id_data
    seen, out = set(), []
    for o, _j in members(st.link):
        if o is me or o.data is me.data or o.name in seen:
            continue
        seen.add(o.name)
        out.append(o)
    return out


def after_replay(obj):
    """history.REPLAY_HOOKS: a part was rebuilt; its shared steps' values go to every step they're shared with."""
    if _busy[0] or obj.as_pointer() in H.rollback:
        return
    h = obj.modpro_hist
    mine = {}
    for i, st in enumerate(h.steps):
        if st.link:
            mine.setdefault(st.link, []).append(i)
    if not mine:
        return
    _busy[0] = True
    dirty = []
    try:
        for link, idx in mine.items():
            known = _known.get(link)
            src = next((i for i in idx if values(h.steps[i]) != known), idx[0])
            vals = values(h.steps[src])
            _known[link] = vals
            for o, j in members(link):
                if o is obj and j == src:
                    continue
                st = o.modpro_hist.steps[j]
                if values(st) != vals:
                    _set_values(st, vals)
                    if o not in dirty:
                        dirty.append(o)
        for o in dirty:
            if o is not obj and o.data is obj.data:
                continue                    # Alt+D: the same History, already written
            H.replay(o, check_manual=False)
    finally:
        _busy[0] = False


def unlink(obj, index):
    h = obj.modpro_hist
    if 0 <= index < len(h.steps) and h.steps[index].link:
        h.steps[index].link = ""
        H.sync_linked(obj)
        return True
    return False


# ---------------------------------------------------------------------------
# Recipes
# ---------------------------------------------------------------------------

RECIPES_FILE = "mako_recipes.json"
RECIPES_PATHS = None        # tests point this somewhere else


def _paths():
    if RECIPES_PATHS:
        return list(RECIPES_PATHS)
    from . import support
    return [os.path.join(os.path.dirname(p), RECIPES_FILE) for p in support._settings_paths()]


_rcache = {"key": None, "data": []}


def load_recipes():
    """The saved recipes (read again only when the file changed: the Library draws them)."""
    for p in _paths():
        try:
            st = os.stat(p)
        except OSError:
            continue
        key = (p, st.st_mtime_ns, st.st_size)
        if _rcache["key"] == key:
            return [dict(r) for r in _rcache["data"]]
        try:
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("recipes"), list):
                data = [r for r in d["recipes"] if isinstance(r, dict) and r.get("name") and r.get("steps")]
                _rcache.update(key=key, data=data)
                return [dict(r) for r in data]
        except (OSError, ValueError):
            continue
    return []


def save_recipes(recipes):
    data = {"mako_recipes": 1, "recipes": recipes}
    ok = False
    for p in _paths():
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
            os.replace(tmp, p)
            ok = True
        except OSError:
            pass
    _rcache["key"] = None
    return ok


def make_recipe(obj, name, indices=None):
    h = obj.modpro_hist
    idx = picked(obj) if indices is None else indices
    steps = [record(h.steps[i]) for i in idx if 0 <= i < len(h.steps) and h.steps[i].op not in NOT_COPIED]
    if not steps:
        return None
    from . import support
    return {"name": name.strip()[:64], "version": support.version_str(), "made": time.strftime("%Y-%m-%d"),
            "size": part_size(obj), "steps": steps}


def add_recipe(rec):
    rs = [r for r in load_recipes() if r["name"] != rec["name"]]
    rs.append(rec)
    return save_recipes(rs)


def delete_recipe(name):
    rs = load_recipes()
    keep = [r for r in rs if r["name"] != name]
    return len(keep) != len(rs) and save_recipes(keep)


def recipe_summary(rec):
    names = [s.get("name") or G.TITLES.get(s.get("op"), "?") for s in rec.get("steps", [])]
    head = " → ".join(names[:4]) + (" …" if len(names) > 4 else "")
    return f"{len(names)} step{'s' if len(names) != 1 else ''}: {head}"


_enum_keep = []


def _recipe_items(self, context):
    _enum_keep[:] = [(r["name"], r["name"], recipe_summary(r)) for r in load_recipes()] or \
                    [("", "(no recipes yet)", "Save one: pick steps, right-click › Save as Recipe")]
    return _enum_keep


# ---------------------------------------------------------------------------
# Rollback while a value is dragged (balloons)
# ---------------------------------------------------------------------------

_roll = {"obj": None, "idx": -1, "ghost": None, "handles": [], "rest": 0}


def drag_value(d, setter, value):
    """The balloon sets a dragged value: on a heavy part, the first change is a full rebuild that is timed; if it
    was slow and the step has steps after it, the rest of the drag shows the part only up to that step."""
    data = d["data"]
    if not isinstance(data, H.ModProStep) or d.get("roll") is False:
        setter(data, d["prop"], value)
        return
    obj = data.id_data
    if d.get("roll") is None:
        h = obj.modpro_hist
        idx = next((i for i, s in enumerate(h.steps) if s == data), -1)
        rest = sum(1 for s in list(h.steps)[idx + 1:] if s.enabled and s.op != 'CHECKPOINT') if idx >= 0 else 0
        t = time.perf_counter()
        setter(data, d["prop"], value)
        ms = (time.perf_counter() - t) * 1000.0
        if rest and ms > ROLL_MS and obj.mode == 'OBJECT':
            d["roll"] = (obj.name, idx)
            _start_roll(obj, idx, rest)
        else:
            d["roll"] = False
        return
    H.rollback[obj.as_pointer()] = (d["roll"][1], time.time())
    setter(data, d["prop"], value)


def _start_roll(obj, idx, rest):
    _roll.update(obj=obj.name, idx=idx, rest=rest, ghost=_ghost_lines(obj))
    H.rollback[obj.as_pointer()] = (idx, time.time())
    _handlers(True)


def drag_end(d):
    """Release / Esc: the whole part is rebuilt once."""
    from . import cutsteps
    cutsteps.flush()
    r = d.get("roll")
    if not r:
        return
    obj = bpy.data.objects.get(r[0])
    _roll.update(obj=None, idx=-1, ghost=None)
    _handlers(False)
    if obj is None:
        H.rollback.clear()
        return
    H.rollback.pop(obj.as_pointer(), None)
    H.replay(obj, check_manual=False)
    d["roll"] = None


def rolled_back(obj):
    return obj is not None and obj.as_pointer() in H.rollback


def _ghost_lines(obj):
    me = obj.data
    import numpy as np
    n = len(me.edges)
    if not n or n > 300000:
        return None
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    ev = np.empty(n * 2, np.int32)
    me.edges.foreach_get("vertices", ev)
    return co.reshape(-1, 3)[ev]


def _handlers(on):
    for hd, kind in _roll["handles"]:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(hd, kind)
        except (ValueError, RuntimeError):
            pass
    _roll["handles"] = []
    if on:
        _roll["handles"] = [
            (bpy.types.SpaceView3D.draw_handler_add(_draw_ghost, (), 'WINDOW', 'POST_VIEW'), 'WINDOW'),
            (bpy.types.SpaceView3D.draw_handler_add(_draw_hint, (), 'WINDOW', 'POST_PIXEL'), 'WINDOW')]


def _draw_ghost():
    import gpu
    from gpu_extras.batch import batch_for_shader
    obj = bpy.data.objects.get(_roll["obj"] or "")
    g = _roll.get("ghost")
    if obj is None or g is None:
        return
    try:
        sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('NONE')
        gpu.matrix.push()
        gpu.matrix.multiply_matrix(obj.matrix_world)
        sh.bind()
        vp = gpu.state.viewport_get()
        sh.uniform_float("viewportSize", (vp[2], vp[3]))
        sh.uniform_float("lineWidth", 1.0)
        sh.uniform_float("color", (0.62, 0.78, 1.0, 0.28))
        batch_for_shader(sh, 'LINES', {"pos": g}).draw(sh)
        gpu.matrix.pop()
    except Exception as e:
        print("Mako rollback ghost:", e)
    finally:
        gpu.state.blend_set('NONE')


def hint_text():
    return (f"Showing up to step {_roll['idx'] + 1} · release to rebuild the {_roll['rest']} "
            f"step{'s' if _roll['rest'] != 1 else ''} after it")


def _draw_hint():
    if _roll["obj"] is None:
        return
    try:
        from . import gxui as U
        from . import histfilm
        region = bpy.context.region
        if region is not None:
            histfilm.pill(region, U.scale(), hint_text())
    except Exception as e:
        print("Mako rollback hint:", e)


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

def _poll(cls, context):
    why = H.not_editable(context.active_object)
    if why:
        cls.poll_message_set(why)
    return not why


class MODPRO_OT_hist_copy_steps(bpy.types.Operator):
    """Copy the picked History steps (Ctrl+click picks several): paste them on other parts"""
    bl_idname = "modpro.hist_copy_steps"
    bl_label = "Copy Steps"
    bl_options = {'REGISTER'}

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and len(o.modpro_hist.steps) > 0

    def execute(self, context):
        n, left = copy_steps(context.active_object)
        if not n:
            self.report({'WARNING'}, "Hand edits belong to their part: nothing to copy")
            return {'CANCELLED'}
        msg = f"{n} step{'s' if n != 1 else ''} copied"
        if left:
            msg += f" · {left} hand edit{'s' if left != 1 else ''} left out"
        self.report({'INFO'}, msg + " · select parts, then Paste Steps")
        return {'FINISHED'}


class MODPRO_OT_hist_paste_steps(bpy.types.Operator):
    """Put the copied History steps at the end of every selected part's History"""
    bl_idname = "modpro.hist_paste_steps"
    bl_label = "Paste Steps"
    bl_options = {'REGISTER', 'UNDO'}

    linked: BoolProperty(name="Linked", default=False,
                         description="Shared steps: change one on any part and all of them change")
    missing: EnumProperty(name="If a step doesn't fit", default='SKIP', items=[
        ('SKIP', "Skip it", "Leave out a step whose place isn't on that part"),
        ('KEEP', "Keep it (red, to fix)", "Keep it as a skipped step: change its values or delete it later")])

    @classmethod
    def description(cls, context, props):
        return ("Paste the copied steps as shared steps: change one on any part and all of them change"
                if props.linked else "Put the copied History steps at the end of every selected part's History")

    @classmethod
    def poll(cls, context):
        if not clip["steps"]:
            cls.poll_message_set("Copy some steps first")
            return False
        return any(o.type == 'MESH' for o in context.selected_objects)

    def execute(self, context):
        tg = [o for o in context.selected_objects if o.type == 'MESH']
        out, refused = paste(tg, clip["steps"], self.linked, self.missing, src=(clip["src"], clip["idx"]))
        msg = paste_message(out, refused, len(clip["steps"]))
        if self.linked and out:
            msg += " · linked"
        self.report({'INFO'} if out else {'WARNING'}, msg)
        return {'FINISHED'} if out else {'CANCELLED'}


class MODPRO_OT_hist_unlink(bpy.types.Operator):
    """Make this step this part's own: it keeps its values, and changing it no longer changes the other parts"""
    bl_idname = "modpro.hist_unlink"
    bl_label = "Unlink Step"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(default=-1, min=-1)

    poll = classmethod(_poll)

    def execute(self, context):
        o = context.active_object
        h = o.modpro_hist
        i = self.index if self.index >= 0 else h.active
        n = len(shared_parts(h.steps[i])) if 0 <= i < len(h.steps) else 0
        if not unlink(o, i):
            return {'CANCELLED'}
        self.report({'INFO'}, f"Unlinked: {h.steps[i].name} is this part's own now"
                              + (f" ({n} other part{'s' if n != 1 else ''} still share it)" if n > 1 else ""))
        return {'FINISHED'}


class MODPRO_OT_hist_select_shared(bpy.types.Operator):
    """Select the parts that share this step"""
    bl_idname = "modpro.hist_select_shared"
    bl_label = "Select Parts Sharing It"
    bl_options = {'REGISTER', 'UNDO'}

    index: IntProperty(default=-1, min=-1)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and context.mode == 'OBJECT'

    def execute(self, context):
        o = context.active_object
        h = o.modpro_hist
        i = self.index if self.index >= 0 else h.active
        if not 0 <= i < len(h.steps):
            return {'CANCELLED'}
        for x in shared_parts(h.steps[i]):
            try:
                x.select_set(True)
            except RuntimeError:
                pass
        return {'FINISHED'}


class MODPRO_OT_recipe_save(bpy.types.Operator):
    """Save the picked History steps as a recipe: apply it to other parts later, in any file"""
    bl_idname = "modpro.recipe_save"
    bl_label = "Save as Recipe"
    bl_options = {'REGISTER'}

    name: StringProperty(name="Name", default="My Recipe")

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return o is not None and o.type == 'MESH' and len(o.modpro_hist.steps) > 0

    def invoke(self, context, event):
        o = context.active_object
        idx = picked(o)
        h = o.modpro_hist
        if idx:
            first = h.steps[idx[0]].name
            self.name = first if len(idx) == 1 else f"{first} + {len(idx) - 1}"
        return context.window_manager.invoke_props_dialog(self, width=300, title="Save as Recipe")

    def draw(self, context):
        o = context.active_object
        idx = picked(o)
        h = o.modpro_hist
        lay = self.layout
        lay.prop(self, "name")
        names = [h.steps[i].name for i in idx if h.steps[i].op not in NOT_COPIED]
        lay.label(text=f"{len(names)} step{'s' if len(names) != 1 else ''}: " + " → ".join(names[:4])
                  + (" …" if len(names) > 4 else ""))

    def execute(self, context):
        if not self.name.strip():
            return {'CANCELLED'}
        rec = make_recipe(context.active_object, self.name)
        if rec is None:
            self.report({'WARNING'}, "Hand edits belong to their part: nothing to save")
            return {'CANCELLED'}
        if not add_recipe(rec):
            self.report({'ERROR'}, "Couldn't write the recipes file")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Recipe saved: {rec['name']} ({len(rec['steps'])} steps) · Apply Recipe puts it "
                              f"on other parts")
        return {'FINISHED'}


class MODPRO_OT_recipe_apply(bpy.types.Operator):
    """Put a saved recipe's steps on the selected parts: each one is a normal step you can change later"""
    bl_idname = "modpro.recipe_apply"
    bl_label = "Apply Recipe"
    bl_options = {'REGISTER', 'UNDO'}

    recipe: EnumProperty(name="Recipe", items=_recipe_items)
    fit: BoolProperty(name="Fit to Part Size", default=True,
                      description="Scale the distances (width, depth…) by the part's size against the part the "
                                  "recipe was saved from")
    linked: BoolProperty(name="Linked", default=False,
                         description="Shared steps: change one on any part and all of them change")
    missing: EnumProperty(name="If a step doesn't fit", default='SKIP', items=[
        ('SKIP', "Skip it", "Leave out a step whose place isn't on that part"),
        ('KEEP', "Keep it (red)", "Keep it as a skipped step to fix later")])

    @classmethod
    def poll(cls, context):
        return any(o.type == 'MESH' for o in context.selected_objects)

    def invoke(self, context, event):
        if not load_recipes():
            self.report({'WARNING'}, "No recipes yet: pick steps, right-click › Save as Recipe")
            return {'CANCELLED'}
        return context.window_manager.invoke_props_dialog(self, width=320, title="Apply Recipe")

    def execute(self, context):
        rec = next((r for r in load_recipes() if r["name"] == self.recipe), None)
        if rec is None:
            self.report({'WARNING'}, "Recipe not found")
            return {'CANCELLED'}
        tg = [o for o in context.selected_objects if o.type == 'MESH']
        out, refused = paste(tg, rec["steps"], self.linked, self.missing,
                             scale_to=rec.get("size") if self.fit else None)
        msg = paste_message(out, refused, len(rec["steps"]))
        self.report({'INFO'} if out else {'WARNING'}, f"{rec['name']}: " + msg)
        return {'FINISHED'} if out else {'CANCELLED'}


class MODPRO_OT_recipe_delete(bpy.types.Operator):
    """Delete a saved recipe"""
    bl_idname = "modpro.recipe_delete"
    bl_label = "Delete Recipe"
    bl_options = {'REGISTER'}

    recipe: EnumProperty(name="Recipe", items=_recipe_items)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        if not delete_recipe(self.recipe):
            return {'CANCELLED'}
        self.report({'INFO'}, f"Recipe deleted: {self.recipe}")
        return {'FINISHED'}


class MODPRO_OT_recipe_export(bpy.types.Operator):
    """Write a recipe to a file to share it"""
    bl_idname = "modpro.recipe_export"
    bl_label = "Export Recipe"
    bl_options = {'REGISTER'}

    recipe: EnumProperty(name="Recipe", items=_recipe_items)
    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        if not load_recipes():
            self.report({'WARNING'}, "No recipes yet")
            return {'CANCELLED'}
        self.filepath = bpy.path.clean_name(self.recipe or "recipe") + ".makorecipe.json"
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        rec = next((r for r in load_recipes() if r["name"] == self.recipe), None)
        if rec is None or not self.filepath:
            return {'CANCELLED'}
        try:
            with open(bpy.path.abspath(self.filepath), "w", encoding="utf-8") as f:
                json.dump({"mako_recipe": 1, "recipe": rec}, f, indent=1)
        except OSError as e:
            self.report({'ERROR'}, f"Couldn't write: {e}")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Recipe exported: {os.path.basename(self.filepath)}")
        return {'FINISHED'}


def read_recipe_file(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    rec = d.get("recipe") if isinstance(d, dict) else None
    if not isinstance(rec, dict) or not rec.get("name") or not isinstance(rec.get("steps"), list):
        raise ValueError("not a Mako recipe file")
    rec["steps"] = [s for s in rec["steps"] if isinstance(s, dict) and isinstance(s.get("op"), str)]
    return rec


class MODPRO_OT_recipe_import(bpy.types.Operator):
    """Add a recipe from a file (made with Export Recipe)"""
    bl_idname = "modpro.recipe_import"
    bl_label = "Import Recipe"
    bl_options = {'REGISTER'}

    filepath: StringProperty(subtype='FILE_PATH')
    filter_glob: StringProperty(default="*.json", options={'HIDDEN'})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        try:
            rec = read_recipe_file(bpy.path.abspath(self.filepath))
        except (OSError, ValueError) as e:
            self.report({'ERROR'}, f"Couldn't read it: {e}")
            return {'CANCELLED'}
        unknown = sorted({s["op"] for s in rec["steps"] if s["op"] not in G.TITLES})
        add_recipe(rec)
        msg = f"Recipe added: {rec['name']} ({len(rec['steps'])} steps)"
        if unknown:
            msg += f" · {len(unknown)} kind{'s' if len(unknown) != 1 else ''} this version doesn't have: skipped"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# The step menu (right-click a step): History 2's items
# ---------------------------------------------------------------------------

def draw_menu(lay, context, o, i):
    h = o.modpro_hist
    st = h.steps[i]
    idx = picked(o)
    n = len(idx)
    sfx = f" ({n})" if n > 1 else ""
    lay.separator()
    lay.operator("modpro.hist_copy_steps", text="Copy Steps" + sfx, icon='COPYDOWN')
    k = len(clip["steps"])
    if k:
        sk = f" ({k})" if k > 1 else ""
        lay.operator("modpro.hist_paste_steps", text="Paste Steps" + sk, icon='PASTEDOWN').linked = False
        lay.operator("modpro.hist_paste_steps", text="Paste Linked" + sk, icon='LINKED').linked = True
    lay.operator("modpro.recipe_save", text="Save as Recipe…" + sfx, icon='PRESET_NEW')
    lay.operator("modpro.recipe_apply", text="Apply Recipe…", icon='PRESET')
    if hasattr(lay, "menu"):
        lay.menu("MODPRO_MT_hist_recipes", text="Recipes", icon='FILE_FOLDER')
    others = shared_parts(st)
    if others:
        lay.operator("modpro.hist_unlink", text=f"Unlink (shared by {len(others) + 1} parts)",
                     icon='UNLINKED').index = i
        lay.operator("modpro.hist_select_shared", text="Select Parts Sharing It", icon='RESTRICT_SELECT_OFF').index = i


class MODPRO_MT_hist_recipes(bpy.types.Menu):
    """Your History recipes: import, export, delete"""
    bl_idname = "MODPRO_MT_hist_recipes"
    bl_label = "Recipes"

    def draw(self, context):
        lay = self.layout
        rs = load_recipes()
        lay.operator("modpro.recipe_import", text="Import Recipe…", icon='IMPORT')
        if rs:
            lay.operator("modpro.recipe_export", text="Export Recipe…", icon='EXPORT')
            lay.operator("modpro.recipe_delete", text="Delete Recipe…", icon='TRASH')
        else:
            lay.label(text="No recipes yet: pick steps › Save as Recipe")


classes = (MODPRO_MT_hist_recipes, MODPRO_OT_hist_copy_steps, MODPRO_OT_hist_paste_steps, MODPRO_OT_hist_unlink,
           MODPRO_OT_hist_select_shared, MODPRO_OT_recipe_save, MODPRO_OT_recipe_apply, MODPRO_OT_recipe_delete,
           MODPRO_OT_recipe_export, MODPRO_OT_recipe_import)


@bpy.app.handlers.persistent
def _on_load(_d):
    _pick.clear()
    _known.clear()
    _roll.update(obj=None, idx=-1, ghost=None)
    _handlers(False)
    H.rollback.clear()


def register():
    for c in classes:
        bpy.utils.register_class(c)
    H.ModProStep.link = StringProperty(
        name="Shared", description="Steps with the same id share their values across parts (empty: this part's own)")
    for lst, fn in ((H.REPLAY_HOOKS, after_replay), (H.MENU_HOOKS, draw_menu)):
        if fn not in lst:
            lst.append(fn)
    if "link" not in H.SYNC_EXTRA:
        H.SYNC_EXTRA.append("link")
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    _on_load(None)
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for lst, fn in ((H.REPLAY_HOOKS, after_replay), (H.MENU_HOOKS, draw_menu)):
        if fn in lst:
            lst.remove(fn)
    if "link" in H.SYNC_EXTRA:
        H.SYNC_EXTRA.remove("link")
    try:
        del H.ModProStep.link
    except (AttributeError, RuntimeError):
        pass
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
