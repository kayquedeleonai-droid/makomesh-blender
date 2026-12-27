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
        if view_only(event):
            return {'PASS_THROUGH'}
        return m(self, context, event)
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


def register():
    pass


def unregister():
    pass
