"""Shared bits for the onboarding / discoverability overlays (palette, shortcut sheet, tour, profiles, History
preview): a small JSON store next to the Mako settings, and drawing helpers that use the A2 panel's design tokens
(panel_a2: colours from col(), font sizes FS_*, radii R_*, whole-pixel sizes S()), so every overlay looks like part
of the panel.

Nothing here edits the panel: overlays draw with their own POST_PIXEL handlers."""

import json
import os
import tempfile

import bpy

from . import panel_a2 as A2

# ---------------------------------------------------------------------------
# store (first-run flags, recent tools, user profiles): a small JSON file in the extension's user folder
# ---------------------------------------------------------------------------

STORE_NAME = "mako_onboarding.json"
STORE_PATH = None          # tests point this somewhere else
_cache = {}


def store_path():
    if STORE_PATH:
        return STORE_PATH
    try:
        folder = bpy.utils.extension_path_user(__package__, path="", create=True)
    except Exception:
        folder = os.path.join(tempfile.gettempdir(), "mako")
        os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, STORE_NAME)


def load():
    p = store_path()
    if _cache.get("path") == p and "data" in _cache:
        return _cache["data"]
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    _cache.update(path=p, data=data)
    return data


def save(data=None):
    data = load() if data is None else data
    p = store_path()
    try:
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, p)
    except OSError as e:
        print("Mako onboarding: could not save", e)
    _cache.update(path=p, data=data)


def get(key, default=None):
    return load().get(key, default)


def put(key, value):
    d = load()
    d[key] = value
    save(d)


def forget_cache():
    _cache.clear()


# ---------------------------------------------------------------------------
# context helpers
# ---------------------------------------------------------------------------

def version():
    try:
        from . import panel
        return panel._version() or "0"
    except Exception:
        return "0"


def vtuple(v):
    out = []
    for part in str(v).split("."):
        try:
            out.append(int("".join(ch for ch in part if ch.isdigit()) or 0))
        except ValueError:
            out.append(0)
    return tuple(out)


def scale():
    try:
        s = bpy.context.preferences.system.ui_scale
        return s if s > 0.1 else 1.0
    except Exception:
        return 1.0


def view_under(context, mx, my):
    """(area, WINDOW region) of the 3D view under the window coordinates, else (None, None)."""
    scr = getattr(context, "screen", None) or getattr(getattr(context, "window", None), "screen", None)
    for area in getattr(scr, "areas", ()) or ():
        if area.type != 'VIEW_3D':
            continue
        if not (area.x <= mx < area.x + area.width and area.y <= my < area.y + area.height):
            continue
        for r in area.regions:
            if r.type == 'WINDOW' and r.x <= mx < r.x + r.width and r.y <= my < r.y + r.height:
                return area, r
        return area, None
    return None, None


def redraw_views(context=None):
    context = context or bpy.context
    try:
        for win in context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# drawing (A2 tokens)
# ---------------------------------------------------------------------------

S = A2.S
FS_XS, FS_SM, FS_MD, FS_LG = A2.FS_XS, A2.FS_SM, A2.FS_MD, A2.FS_LG
R_SM, R_MD, R_LG, R_XL = A2.R_SM, A2.R_MD, A2.R_LG, A2.R_XL
BRAND = A2.BRAND
BRAND2 = A2.BRAND2


def P():
    from . import panel
    return panel


def tone():
    """Follows the panel's tone (Black / Graphite / Abyss) and Darkness."""
    A2._tone()


def col(key, a=1.0):
    c = A2.col(key)
    return (c[0], c[1], c[2], c[3] * a)


def hx(h, a=1.0):
    return A2.hx(h.lstrip("#"), a)


def rr(x, y, w, h, r, c):
    P().rr(int(round(x)), int(round(y)), int(round(w)), int(round(h)), r, c)


def card(x, y, w, h, r, fill, line=None):
    x, y, w, h = int(round(x)), int(round(y)), int(round(w)), int(round(h))
    if line is None:
        rr(x, y, w, h, r, fill)
    else:
        rr(x, y, w, h, r, line)
        rr(x + 1, y + 1, w - 2, h - 2, max(r - 1, 0), fill)


def shadow(x, y, w, h, r, s, strength=1.0):
    """A soft drop shadow: a few widening rounded rects, darker toward the card (offset down 2 px)."""
    steps = 6
    for i in range(steps, 0, -1):
        g = S(2 * i, s)
        a = 0.055 * strength * (1.0 - (i - 1) / steps)
        rr(x - g, y - g - S(2, s), w + 2 * g, h + 2 * g, r + g, (0, 0, 0, a))


def panel_card(x, y, w, h, s, r=None):
    """The A2 card: shadow, 1 px border, panel fill, a 1 px highlight along the top."""
    r = S(R_XL, s) if r is None else r
    shadow(x, y, w, h, r, s)
    card(x, y, w, h, r, col("panel"), col("border"))
    rr(x + r, y + h - 2, w - 2 * r, 1, 0, (1, 1, 1, 12 / 255))


def scrim(region, a=0.32):
    rr(0, 0, region.width, region.height, 0, (0, 0, 0, a))


def text(x, y, s_, size, c, align='L'):
    return P().text(int(round(x)), int(round(y)), s_, size, c, align)


def tw(s_, size):
    return P().tw(s_, size)


def cut(s_, size, room):
    return A2._cut(s_, size, room)


def base(y, h, size):
    return A2.base(y, h, size)


def icon(name, cx, cy, size, c):
    try:
        return A2._icon(name, cx, cy, size, c)
    except Exception:
        return False


KEY_GLYPHS = {"Ctrl": "Ctrl", "Shift": "Shift", "Alt": "Alt", "Enter": "Enter", "Esc": "Esc", "Tab": "Tab",
              "Space": "Space"}


def keycap(x, y, label, s, hi=False, h=None, dim=False):
    """A key chip: [Ctrl] — rounded 4 px, 1 px border, a 1 px darker base so it reads as a key. Returns its width.
    hi: brand-tinted (the key that matters now); dim: quieter (a key for another mode)."""
    h = S(18, s) if h is None else h
    fs = S(FS_SM, s)
    w = max(h, int(round(tw(label, fs))) + S(10, s))
    if hi:
        fill, line, tc = A2.P()._mix(hx(BRAND), col("panel"), 0.22), hx(BRAND, 0.9), hx("ffffff")
    elif dim:
        fill, line, tc = col("inset"), col("border"), col("muted")
    else:
        fill, line, tc = col("btn"), col("hover_line"), col("txt")
    card(x, y, w, h, S(R_SM, s), fill, line)
    rr(x + S(R_SM, s), y + 1, w - 2 * S(R_SM, s), 1, 0, (0, 0, 0, 0.35))
    text(x + w / 2, base(y + 1, h, fs), label, fs, tc, 'C')
    return w


def keycaps_width(combo, s, h=None):
    parts = split_combo(combo)
    h = S(18, s) if h is None else h
    fs = S(FS_SM, s)
    w = 0
    for i, p in enumerate(parts):
        if p in ("/", "·", "or", "+", "…", "–"):
            w += int(round(tw(p, fs))) + S(6, s)
        else:
            w += max(h, int(round(tw(p, fs))) + S(10, s)) + S(3, s)
    return w


def split_combo(combo):
    """'Ctrl+Shift+Space' -> ['Ctrl', 'Shift', 'Space']; 'Q / W / E / R' -> ['Q', '/', 'W', ...]."""
    out = []
    for tok in combo.replace(" / ", " \x00/\x00 ").split():
        tok = tok.strip("\x00")
        if tok == "/":
            out.append("/")
            continue
        if "+" in tok and len(tok) > 1:
            bits = [b for b in tok.split("+") if b]
            out.extend(bits)
        else:
            out.append(tok)
    return out


def draw_keycaps(x, y, combo, s, hi=False, h=None, dim=False):
    """Draws a combo as key chips left to right from (x, y); returns the width used."""
    h = S(18, s) if h is None else h
    fs = S(FS_SM, s)
    cx = x
    for p in split_combo(combo):
        if p in ("/", "·", "or", "…", "–"):
            text(cx + S(1, s), base(y, h, fs), p, fs, col("muted"))
            cx += int(round(tw(p, fs))) + S(6, s)
            continue
        cx += keycap(cx, y, p, s, hi, h, dim) + S(3, s)
    return cx - x


def button(c_hits, x, y, w, h, label, s, primary=False, hov=False, key=None):
    """A pill-ish text button (R_MD). Primary: brand fill. Registers its rect in c_hits[key]."""
    r = S(R_MD, s)
    if primary:
        card(x, y, w, h, r, hx("4a86ff" if hov else BRAND), hx("6f9dff" if hov else "5a8eff"))
        tc = hx("ffffff")
    else:
        card(x, y, w, h, r, col("hover" if hov else "btn"), col("hover_line" if hov else "border"))
        tc = col("txt") if hov else col("label")
    fs = S(FS_MD, s)
    text(x + w / 2, base(y, h, fs), label, fs, tc, 'C')
    if key is not None and c_hits is not None:
        c_hits[key] = (x, y, w, h)


def inside(rect, mx, my):
    if not rect:
        return False
    x, y, w, h = rect
    return x <= mx < x + w and y <= my < y + h


def wrap(s_, size, width, lines=3):
    return P().wrap(s_, size, width, lines)
