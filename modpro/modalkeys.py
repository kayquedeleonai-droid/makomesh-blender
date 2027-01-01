# Mako Mesh — Shared keys and HUD card for the hard-surface modal tools
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""One set of keys and one HUD card for every hard-surface modal (Draw Cutter, Bevel Width, Strip Width, To Fillet,
Variable / Vertex Bevel).

KEYS is the contract other tools can reuse: the same key does the same kind of thing everywhere.
- Typed: numbers typed while a modal runs (digits, '.', '-', Backspace, Tab = next field, Enter = apply).
- is_nav(event): events that belong to the view (Alt + mouse, middle mouse, trackpad, NDOF, numpad views).
- unit(value): a length in the scene's units (metric / imperial, unit scale), rounded for reading.
- draw_card(...): the HUD card (A2 panel tokens via gxui): bold title, a stage chip, label / value rows, and a key
  legend that wraps onto as many lines as it needs (never cut with "…"). H hides the legend.
"""

import bpy

KEYS = {
    # role: (keys, what it does) — shown in the HUD legends and the docs
    "count": ("Wheel", "segments / count"),
    "size": ("Ctrl+Wheel", "width / size"),
    "drag": ("Move", "the main value"),
    "fine": ("Shift", "fine (x0.1)"),
    "snap": ("Ctrl", "snap / round"),
    "type": ("0-9 . -", "type an exact value"),
    "next": ("Tab", "next typed field"),
    "erase": ("Backspace", "delete a typed digit"),
    "apply": ("Enter", "apply the typed value / done"),
    "done": ("LMB / Space", "done"),
    "help": ("H", "hide / show this help"),
    "nav": ("Alt+mouse / MMB", "navigate the view"),
    "back": ("RMB", "one step back"),
    "cancel": ("Esc", "cancel: nothing is left behind"),
}

DIGITS = {'ZERO': "0", 'ONE': "1", 'TWO': "2", 'THREE': "3", 'FOUR': "4", 'FIVE': "5", 'SIX': "6",
          'SEVEN': "7", 'EIGHT': "8", 'NINE': "9", 'PERIOD': ".", 'NUMPAD_0': "0", 'NUMPAD_1': "1",
          'NUMPAD_2': "2", 'NUMPAD_3': "3", 'NUMPAD_4': "4", 'NUMPAD_5': "5", 'NUMPAD_6': "6", 'NUMPAD_7': "7",
          'NUMPAD_8': "8", 'NUMPAD_9': "9", 'NUMPAD_PERIOD': "."}

NAV_TYPES = {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE', 'MOUSESMARTZOOM'}


# pure view gestures: no Mako tool gives them a meaning of its own, so every Mako modal lets them reach the view
# (trackpad pan / pinch / rotate / smart zoom, 3D mouse). The few modals that use them themselves opt out.
VIEW_ONLY = {'TRACKPADPAN', 'TRACKPADZOOM', 'MOUSEROTATE', 'MOUSESMARTZOOM'}
OWN_VIEW_EVENTS = {"modpro.panel_modal", "modpro.hud_modal", "modpro.shortcut_sheet", "modpro.sheet_edit"}


def view_only(event):
    t = event.type
    return t in VIEW_ONLY or t.startswith('NDOF_')


def pass_view_events(cls):
    """Wraps cls.modal so the pure view gestures go to the view first (applied when Mako registers its operators:
    Draw Cutter, Smart Inset, Quad Draw, Bevel Width… all navigate the same way while they run)."""
    m = getattr(cls, "modal", None)
    if m is None or getattr(m, "_mako_view_pass", False) or getattr(cls, "bl_idname", "") in OWN_VIEW_EVENTS:
        return cls

    def modal(self, context, event):
        _live[id(self)] = self                  # running: stop_running() can end it if the add-on goes away
        if view_only(event):
            return {'PASS_THROUGH'}
        try:
            r = m(self, context, event)
        except Exception:
            _live.pop(id(self), None)           # Blender ends it after an error
            raise
        if r and ('FINISHED' in r or 'CANCELLED' in r):
            _live.pop(id(self), None)
        return r
    modal._mako_view_pass = True
    modal.__doc__ = m.__doc__
    cls.modal = modal
    return cls


def legend(*roles, extra=()):
    """[(keys, label)] for the given roles, then any extra (keys, label) pairs."""
    return [KEYS[r] for r in roles if r in KEYS] + list(extra)


def is_nav(event, digits_typed=False):
    t = event.type
    if t in NAV_TYPES or t.startswith('NDOF'):
        return True
    if t.startswith('NUMPAD_') and t not in {'NUMPAD_ENTER', 'NUMPAD_PLUS', 'NUMPAD_MINUS'}:
        return not (digits_typed and t in DIGITS)
    if getattr(event, "alt", False) and t not in {'TIMER', 'ESC'} and not t.startswith('TIMER'):
        return True
    return False


class Typed:
    """Typed numbers for one or more fields. feed(event) -> True when the event was a typing key it used."""

    def __init__(self, fields=1):
        self.fields = max(1, fields)
        self.buf = ""
        self.field = 0
        self.values = {}

    def active(self):
        return bool(self.buf)

    def feed(self, event):
        if event.value != 'PRESS':
            return False
        t = event.type
        if t in DIGITS and not getattr(event, "ctrl", False):
            ch = DIGITS[t]
            if ch == "." and "." in self.buf:
                return True
            self.buf += ch
            return True
        if t in {'MINUS', 'NUMPAD_MINUS'} and (self.buf == "" or self.buf == "-"):
            self.buf = "" if self.buf == "-" else "-"
            return True
        if t == 'BACK_SPACE' and self.buf:
            self.buf = self.buf[:-1]
            return True
        if t == 'TAB' and self.fields > 1:
            self.commit()
            self.field = (self.field + 1) % self.fields
            return True
        return False

    def commit(self):
        """Store the buffer as the current field's value. Returns the value or None."""
        try:
            v = float(self.buf)
        except ValueError:
            self.buf = ""
            return None
        self.buf = ""
        self.values[self.field] = v
        return v

    def text(self):
        return self.buf + "_" if self.buf else ""


def unit(value, precision=3):
    """A length as the scene shows it (units, unit scale), rounded for reading."""
    try:
        us = bpy.context.scene.unit_settings
        if us.system == 'NONE':
            return f"{value:.{precision}g}"
        return bpy.utils.units.to_string(us.system, 'LENGTH', value * us.scale_length, precision=precision,
                                         split_unit=us.use_separate, compatible_unit=False)
    except Exception:
        return f"{value:.{precision}g}"


def wrap_legend(items, size, room):
    """Key legend lines: 'Keys label' chunks joined by ' · ', wrapped to fit room pixels. Never truncates."""
    from . import gxui as U
    chunks = [f"{k} {lbl}" for k, lbl in items]
    lines, cur = [], ""
    for c in chunks:
        trial = c if not cur else cur + "  ·  " + c
        if cur and U.tw(trial, size) > room:
            lines.append(cur)
            cur = c
        else:
            cur = trial
    if cur:
        lines.append(cur)
    out = []
    for ln in lines:                         # a chunk longer than the card: break it at spaces
        while U.tw(ln, size) > room and " " in ln:
            words = ln.split(" ")
            head = words[0]
            for w in words[1:]:
                if U.tw(head + " " + w, size) > room:
                    break
                head += " " + w
            out.append(head)
            ln = ln[len(head):].lstrip()
        out.append(ln)
    return out


def card_size(rows, items, show_help, s, w=None):
    from . import gxui as U
    w = w or U.S(280, s)
    pad = U.S(8, s)
    fs = U.S(U.FS_SM, s)
    lines = wrap_legend(items, fs, w - 2 * pad) if show_help else ["H  show keys"]
    h = pad * 2 + U.S(20, s) + U.S(16, s) * len(rows) + U.S(4, s) + U.S(13, s) * len(lines)
    return w, h, lines


def draw_card(region, mouse, title, stage, rows, items, show_help=True, note="", w=None):
    """The HUD card next to the mouse (kept inside the region)."""
    from . import gxui as U
    U.tone()
    s = U.scale()
    w, h, lines = card_size(rows, items, show_help, s, w)
    pad = U.S(8, s)
    fs, fsm = U.S(U.FS_MD, s), U.S(U.FS_SM, s)
    x = int(mouse[0]) + U.S(24, s)
    y = int(mouse[1]) - h - U.S(16, s)
    rw, rh = region.width, region.height
    x = max(U.S(8, s), min(x, rw - w - U.S(8, s)))
    y = max(U.S(8, s), min(y, rh - h - U.S(8, s)))
    U.panel_card(x, y, w, h, s, U.S(U.R_LG, s))
    ty = y + h - pad - U.S(14, s)
    U.text(x + pad, ty, title, U.S(U.FS_LG, s), U.col("txt"))
    U.text(x + pad + 0.6, ty, title, U.S(U.FS_LG, s), U.col("txt"))      # faux bold (panel headers are bold)
    if stage:
        sw = U.tw(stage, fsm) + U.S(12, s)
        U.rr(x + w - pad - sw, ty - U.S(4, s), sw, U.S(16, s), U.S(8, s), U.hx(U.BRAND, 0.22))
        U.text(x + w - pad - sw + U.S(6, s), ty, stage, fsm, U.hx(U.BRAND))
    ty -= U.S(20, s)
    for k, v in rows:
        U.text(x + pad, ty, k, fs, U.col("muted"))
        U.text(x + w - pad, ty, U.cut(v, fs, w * 0.62), fs, U.col("txt"), 'R')
        ty -= U.S(16, s)
    ty -= U.S(2, s)
    for ln in lines:
        U.text(x + pad, ty, ln, fsm, U.col("muted"))
        ty -= U.S(13, s)
    if note:
        U.text(x + pad, y + h + U.S(4, s), note, fsm, U.hx("ffb340"))
    return (x, y, w, h)


class HudHandle:
    """Add / remove the POST_PIXEL handler of a modal in one place (so every exit removes it)."""

    def __init__(self):
        self.h = None

    def add(self, fn):
        self.remove()
        try:
            self.h = bpy.types.SpaceView3D.draw_handler_add(fn, (), 'WINDOW', 'POST_PIXEL')
        except Exception:
            self.h = None

    def remove(self):
        if self.h is not None:
            try:
                bpy.types.SpaceView3D.draw_handler_remove(self.h, 'WINDOW')
            except Exception:
                pass
        self.h = None


# ---------------------------------------------------------------------------
# a tool still running when the add-on is disabled or updated (the in-app update installs while you work)
# ---------------------------------------------------------------------------
# Blender frees a running modal when its class is unregistered WITHOUT calling cancel ("whoever unregisters the
# operator will clean up"): its draw handlers, timers, modal cursor and header text would stay until a restart,
# drawing the half-finished tool (or raising "StructRNA ... has been removed" on every redraw). So before Mako's
# classes go, every Mako modal still running gets an Esc (the tool's own cancel: nothing is left behind), then
# any draw handler it still holds is removed, and the cursor / header / status text are given back.

_live = {}                                      # id -> running Mako modal (filled by the modal wrapper above)
SKIP_STOP = {"MODPRO_OT_panel_modal", "MODPRO_OT_hud_modal", "MODPRO_OT_sheet_hud_click"}   # the panel's own


def busy():
    """Is a Mako tool really running? One that ended without saying so (an error, its viewport closed) is forgotten: it would
    keep the History waiting for the rest of the session."""
    if not _live:
        return False
    try:
        wins = list(bpy.context.window_manager.windows)
        on = {type(op).__name__ for w in wins for op in w.modal_operators} if wins and hasattr(wins[0], "modal_operators") else None
    except (AttributeError, ReferenceError, TypeError):
        on = None
    for k, op in list(_live.items()):
        try:
            name = type(op).__name__
            op.bl_idname
        except ReferenceError:
            _live.pop(k, None)
            continue
        if on is not None and name not in on:
            _live.pop(k, None)
    return any(type(op).__name__ not in SKIP_STOP for op in _live.values())


def over_ui(context, event):
    """Is the mouse on the Mako panel, a balloon, or another region over the view? A click there is not for the tool."""
    x, y = event.mouse_x, event.mouse_y
    try:
        from . import hud, panel
        if panel._find(x, y, context)[1] is not None or hud._hit(context, x, y) is not None:
            return True
    except Exception:
        pass
    area = context.area
    if area is None:
        return False
    return any(r.type != 'WINDOW' and r.width > 1 and r.height > 1 and r.x <= x < r.x + r.width and r.y <= y < r.y + r.height for r in area.regions)


class _Esc:
    """A plain Esc press (what a tool gets when it must stop now)."""
    type = 'ESC'
    value = 'PRESS'
    type_prev = value_prev = 'NONE'
    direction = 'ANY'
    unicode = ascii = ""
    shift = ctrl = alt = oskey = is_repeat = is_tablet = is_mouse_absolute = False
    pressure = 1.0
    tilt = (0.0, 0.0)

    def __getattr__(self, k):                   # mouse_x, mouse_region_y, mouse_prev_x... : 0
        return 0


def _ours(op):
    t = type(op)
    return (t.__name__.startswith("MODPRO_OT_") and (t.__module__ or "").startswith(__package__ or "modpro")
            and t.__name__ not in SKIP_STOP)


def _held(op):
    """Draw handles kept in the operator's own attributes (read without RNA: it may be freed). Event timers are
    left alone: one the tool already removed can't be told from a live one, and removing it twice isn't safe."""
    import gc
    out = []

    def walk(v, depth):
        if type(v).__name__ == "PyCapsule":
            out.append(v)
        elif depth and isinstance(v, dict):
            for x in list(v.values()):
                walk(x, depth - 1)
        elif depth and isinstance(v, (list, tuple, set)):
            for x in list(v):
                walk(x, depth - 1)
    for v in gc.get_referents(op):          # its __dict__ (or, inline, the attribute values themselves)
        walk(v, 3)
    return out


def _release(op):
    n = 0
    for h in _held(op):
        try:
            bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')   # (one removed already: ValueError)
            n += 1
        except (ValueError, TypeError, RuntimeError, ReferenceError, AttributeError):
            pass                                # already removed by the tool itself
    return n


def running():
    """[(window or None, op)] Mako modals still running."""
    out, seen = [], set()
    try:
        wins = list(bpy.context.window_manager.windows)
    except (AttributeError, ReferenceError):
        wins = []
    for win in wins:
        try:
            ops = list(getattr(win, "modal_operators", ()))
        except (ReferenceError, RuntimeError, TypeError):
            continue
        for op in ops:
            if _ours(op) and id(op) not in seen:
                seen.add(id(op))
                out.append((win, op))
    for op in list(_live.values()):
        if id(op) not in seen and _ours(op):
            seen.add(id(op))
            out.append((None, op))
    return out


def _view_of(win):
    try:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                return area, next((r for r in area.regions if r.type == 'WINDOW'), None)
    except (AttributeError, ReferenceError):
        pass
    return None, None


def stop_running():
    """Ends every Mako tool still running (called first thing when Mako is disabled / updated). Returns how many."""
    n = 0
    try:
        wins = list(bpy.context.window_manager.windows)
    except (AttributeError, ReferenceError):
        wins = []
    for win, op in running():
        n += 1
        win = win or (wins[0] if wins else None)
        area, region = _view_of(win) if win is not None else (None, None)
        try:
            kw = {k: v for k, v in (("window", win), ("area", area), ("region", region)) if v is not None}
            with bpy.context.temp_override(**kw):
                op.modal(bpy.context, _Esc())      # the tool's own Esc: its preview / temp objects go
        except Exception:
            pass                                # freed already, or its Esc failed: what it holds still goes
        _release(op)
    _live.clear()
    if n:
        for win in wins:
            try:
                win.cursor_modal_restore()
            except (AttributeError, ReferenceError, RuntimeError):
                pass
            try:
                for area in win.screen.areas:
                    if area.type == 'VIEW_3D':
                        area.header_text_set(None)
                        area.tag_redraw()
                win.workspace.status_text_set(None)
            except (AttributeError, ReferenceError, RuntimeError, TypeError):
                pass
    return n


def sweep_orphans():
    """Draw handles left by a Mako tool that was running when an OLDER version was disabled or updated
    (versions before this one didn't stop their tools): the freed tool still draws until a restart. Found by its
    class name among live objects; only tools whose operator is gone (RNA freed) are touched. Returns how many."""
    import gc
    n = 0
    for o in gc.get_objects():
        t = type(o)
        if not t.__name__.startswith("MODPRO_OT_") or not _ours(o):
            continue
        try:
            o.bl_idname                         # a live operator: not ours to touch
            continue
        except ReferenceError:
            pass
        except Exception:
            continue
        n += _release(o)
    return n


def register():
    try:
        sweep_orphans()
    except Exception as e:
        print("Mako: cleanup of an older version's tool:", e)


def unregister():
    _live.clear()
