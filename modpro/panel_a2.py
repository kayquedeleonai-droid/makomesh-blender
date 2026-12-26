"""A2: the compact Mako panel (the approved design), on a strict design system.

A charcoal card, 268 px wide at UI scale 1, whose height hugs its content. Top to bottom: header (fin logo,
MAKO Mod wordmark, Search / Update / Settings / Dock / Collapse), the Pivot card (Origin · Cursor | Mirror X Y Z |
Apply L R S ; Shading | Flatten | Gizmo | Align, with a one-line caption), the favourites 1-8, six category tabs
plus More, a fixed-height grid of tool tiles with a one-line tip, and a one-line History bar. Pivot options open in
a drawer laid OVER the panel (nothing below moves).

Design tokens: font sizes 9 / 10 / 11 / 13, spacing on a 4 px grid, radii 4 / 6 / 8 / 12 (+ pills), and every
x / y / w / h is a whole pixel (sizes are scaled by the UI scale and then rounded once, never accumulated).

Everything clicks through the same actions as the classic panel (panel.do_action); this module lays the panel out
and draws it."""

import math
import time
from contextlib import contextmanager

import bpy
import gpu

from . import hud
from . import vicons as VI
from .icons import SECTIONS

# ---------------------------------------------------------------------------
# design tokens (px at UI scale 1)
# ---------------------------------------------------------------------------
FS_XS, FS_SM, FS_MD, FS_LG = 9, 10, 11, 13          # the only font sizes
FONT_SIZES = (FS_XS, FS_SM, FS_MD, FS_LG)
SPACING = (2, 4, 8, 12, 16, 24)                     # the 4 px grid
R_SM, R_MD, R_LG, R_XL = 4, 6, 8, 12                # the only radii (+ pills: half the height)
RADII = (R_SM, R_MD, R_LG, R_XL)

W = 268                 # panel width; inner 252
M = 8                   # panel margin
GAP = 8                 # between blocks
HEAD_TOP = 8
HEAD = 24               # header row (its buttons are 24 x 24)
PV_PAD = 8              # Pivot card padding
PV_BTN = 28             # Pivot button height
PV_W = 26               # Origin / Cursor button width
PV_GAP = 4              # inside a cluster
PV_CLUSTER = 8          # between clusters
PV_ROWGAP = 4
PV_TOOL_W = 40          # Flatten / Gizmo / Align
SEG_ICON = 22           # the options cell at the head of a segmented control
CAPTION_H = 16          # the caption line under the Pivot buttons (fixed: never wraps)
FAV = 28                # favourite slot (28 x 28)
TAB_H = 44
MORE_TAB_W = 36
COLS = 6
COL_W = 42
CELL = 32               # tile icon box
LABEL_H = 24            # two lines of 9 px names
TILE_H = CELL + 4 + LABEL_H
ROW_GAP = 4
LIMIT = 12              # tiles shown before "+N" (two rows)
FIXED_H = 2 * TILE_H + ROW_GAP      # the tool area keeps this height (two rows) so nothing below jumps
NOTE_H = 16             # the tip line (fixed: one line, the full text in its tooltip)
CHIP_H = 24
HIST_H = 32
STEPS_H = 32            # Retopo first-run strip
DR_ROW = 28             # drawer row
DR_LAB = 56             # drawer row label column
DR_HEAD = 16
ICON = 16               # icon sizes
ICON_SM = 14            # header buttons
ICON_PV = 16            # Pivot buttons and segments
ICON_TAB = 16
TAB_ANIM = 0.16         # seconds: the tab underline glides


def S(v, s):
    """A design size scaled by the UI scale, rounded to whole pixels."""
    return int(round(v * s))


def split(x, w, n, gap=0):
    """n cells over [x, x + w) with gap between: whole-pixel positions, the remainder spread over the first cells."""
    if n <= 0:
        return []
    room = int(w) - gap * (n - 1)
    base, extra = divmod(room, n)
    out, cx = [], int(x)
    for i in range(n):
        cw = base + (1 if i < extra else 0)
        out.append((cx, cw))
        cx += cw + gap
    return out


def base(y, h, size):
    """The text baseline that centres a line of size px in [y, y + h)."""
    return int(round(y + (h - 0.7 * size) / 2))


# the six category tabs: (design key, section, name)
CATS = (("create", "criar", "Create"), ("curves", "curvas", "Curves"), ("deform", "deformar", "Deform"),
        ("cuts", "cortes", "Cuts"), ("measure", "medida", "Measure"), ("retopo", "retopo", "Retopo"))
CAT_OF_SEC = {sec: key for key, sec, _n in CATS}
CAT_NAME = {sec: name for _k, sec, name in CATS}
SEC_OF_CAT = {key: sec for key, sec, _n in CATS}
DEFAULT_SEC = "criar"

# ---------------------------------------------------------------------------
# colour
# ---------------------------------------------------------------------------
BRAND, BRAND2 = "3d7bff", "4fb3ff"          # "Mako Electric": logo, focus, selection, toasts, updates
AXIS_HEX = {"X": "ff3352", "Y": "8bdc00", "Z": "2890ff"}
NEUTRAL = {"panel": "0e0f11", "panel_top": "121316", "inset": "131417", "btn": "1a1c20", "border": "2c2f35",
           "hover": "23262b", "hover_line": "3d4148", "active": "2a2d33", "pop": "16181b",
           "txt": "ececee", "label": "a4aab3", "muted": "8a909a", "off": "7a7f89", "off_icon": "737882",
           "dot": "3d4148", "more_line": "3d4148", "brand": BRAND, "brand2": BRAND2}
GRAPHITE = dict(NEUTRAL, panel="1b1c1f", panel_top="222327", inset="202125", btn="28292e", border="3a3c42",
                hover="303237", hover_line="4a4e56", active="383b41", pop="232428", dot="4a4e56", more_line="4a4e56")


def _aliases(d):
    """Names the classic helpers still read (panel.py)."""
    d = dict(d)
    d.update(top=d["panel"], bot=d["panel"], btn_hi=d["hover"], btn_line=d["border"], btn_line_hi=d["hover_line"],
             amber=BRAND, logo=BRAND, chip=d["active"], dim=d["muted"], tab=d["muted"])
    return d


ABYSS = dict(NEUTRAL, panel="07080a", panel_top="0a0b0d", inset="0b0c0e", btn="111215", border="23262b",
             hover="1a1c20", hover_line="34373d", active="202328", pop="0d0e10", dot="34373d", more_line="34373d")
BLACK = _aliases(NEUTRAL)
GRAPHITE = _aliases(GRAPHITE)
ABYSS = _aliases(ABYSS)
_NEUTRAL_KEYS = ("panel", "panel_top", "inset", "btn", "border", "hover", "hover_line", "active", "pop", "dot",
                 "more_line", "top", "bot", "btn_hi", "btn_line", "btn_line_hi", "chip")
G = dict(BLACK)
TOOL_HEX = "ececee"       # classic Pivot buttons drawn while A2 is on: neutral, never a category colour
VIEW_HEX = BRAND


def _darken(hex_, k):
    """hex_ moved k (0..1) of the way to black: the Darkness slider (text and category colours are left alone)."""
    r, g, b = (int(hex_[i:i + 2], 16) for i in (0, 2, 4))
    return "%02x%02x%02x" % tuple(round(c * (1 - k)) for c in (r, g, b))


def _tone():
    """Points G at the tone picked in Display (Black, Graphite or Abyss), then the Darkness slider on top."""
    try:
        ui = bpy.context.window_manager.modpro_ui
        t, dk = ui.panel_tone, float(getattr(ui, "panel_darkness", 0.0))
    except Exception:
        t, dk = 'BLACK', 0.0
    G.update({'GRAPHITE': GRAPHITE, 'ABYSS': ABYSS}.get(t, BLACK))
    if dk > 0:
        for k in _NEUTRAL_KEYS:
            if k in G:
                G[k] = _darken(G[k], dk * 0.85)


def P():
    from . import panel
    return panel


def on():
    try:
        return bpy.context.window_manager.modpro_ui.panel_style == 'A2'
    except Exception:
        return False


def col(key, a=1.0):
    return P().hexc(G[key], a)


def hx(h, a=1.0):
    return P().hexc(h, a)


@contextmanager
def graphite():
    """The classic drawing helpers read the panel's palette globals: while A2 draws, they are A2's neutrals."""
    p = P()
    _tone()
    names = ("PANEL", "CARD", "CARD2", "LINE", "TXT", "MUTED", "DIM", "HOVER", "CARD_HI", "LINE_HI", "CHIP", "ACC")
    saved = {n: getattr(p, n) for n in names}
    h = p.hexc
    p.PANEL, p.CARD, p.CARD2, p.LINE = h(G["panel"], 0.98), h(G["btn"]), h(G["inset"]), h(G["border"])
    p.TXT, p.MUTED, p.DIM = h(G["txt"]), h(G["label"]), h(G["muted"])
    p.HOVER, p.CARD_HI, p.LINE_HI, p.CHIP = h(G["hover"]), h(G["hover"]), h(G["hover_line"]), h(G["active"])
    p.ACC = h(BRAND)
    card0 = p.card

    def card(x, y, w, h_, r, fill, border, b=1.0):
        """Tinted (see-through) cards are laid over the inset colour first, so the border under them doesn't
        show through as a solid block."""
        if len(fill) > 3 and fill[3] < 0.999:
            under = col("inset")
            fill = p._mix(fill, under, fill[3])
            if len(border) > 3 and border[3] < 0.999:
                border = p._mix(border, under, border[3])
        card0(x, y, w, h_, r, fill, border, b)
    p.card = card
    try:
        yield
    finally:
        for n, v in saved.items():
            setattr(p, n, v)
        p.card = card0


# ---------------------------------------------------------------------------
# per-viewport A2 state (kept in panel.state, keyed by the area)
# ---------------------------------------------------------------------------

DRAWER_NAMES = ("origin", "cursor", "mirror", "apply", "view", "flatten", "gizmo", "align")
DRAWER_ALIAS = {"local": "flatten"}          # Local lives inside the Flatten drawer
EDIT_ONLY = {"flatten", "local"}
DRAWER_TITLE = {"origin": "Origin to", "cursor": "3D cursor to", "mirror": "Mirror options",
                "apply": "Apply transforms", "view": "View & selection", "flatten": "Flatten points",
                "gizmo": "Gizmo axes", "align": "Align & spread"}


def _akey(area):
    return P()._akey(area)


def drawer(area):
    return P().state.setdefault("a2_drawer", {}).get(_akey(area))


def set_drawer(area, name):
    name = DRAWER_ALIAS.get(name, name)
    d = P().state.setdefault("a2_drawer", {})
    k = _akey(area)
    d[k] = None if d.get(k) == name else name


def close_drawer(area):
    """Shut this viewport's drawer (a click outside it, or Esc). True if one was open."""
    d = P().state.setdefault("a2_drawer", {})
    k = _akey(area)
    was = d.get(k) is not None
    d[k] = None
    return was


def expanded(area):
    return bool(P().state.setdefault("a2_expand", {}).get(_akey(area)))


def set_expanded(area, v):
    P().state.setdefault("a2_expand", {})[_akey(area)] = bool(v)


def more_open(area):
    return bool(P().state.setdefault("a2_more", {}).get(_akey(area)))


def toggle_more(area):
    """Opens More (its last section, else the first) or closes it (back to the last category). Returns the
    section the grid should show."""
    st = P().state
    st["a2_ul_glide"] = time.time()
    d = st.setdefault("a2_more", {})
    k = _akey(area)
    d[k] = not d.get(k)
    away = lambda sec: sec in st["float"] or sec in st["edge"]
    if d[k]:
        secs = more_sections()
        last = st.setdefault("a2_more_last", {}).get(k)
        if last in secs and not away(last):
            return last
        return next((sec for sec in secs if not away(sec)), secs[0] if secs else None)
    last = st.setdefault("a2_cat_last", {}).get(k, DEFAULT_SEC)
    if away(last):
        last = next((sec for _k, sec, _n in CATS if not away(sec)), last)
    return last


def picked(area, sec):
    st = P().state
    st["a2_ul_glide"] = time.time()
    k = _akey(area)
    if sec in CAT_OF_SEC:
        st.setdefault("a2_more", {})[k] = False
        st.setdefault("a2_cat_last", {})[k] = sec
    else:
        st.setdefault("a2_more", {})[k] = True
        st.setdefault("a2_more_last", {})[k] = sec


def hist_open():
    return bool(P().state.get("a2_hist_open", False))


def sig(area):
    return (drawer(area), expanded(area), more_open(area), hist_open(), steps_on())


def more_sections():
    return [k for k, _v in P().section_order() if k not in CAT_OF_SEC]


def tab_sections():
    return [sec for _k, sec, _n in CATS] + more_sections()


def shown_sections(context, area):
    p = P()
    opn = p._open_set(context, area=area)
    order = [k for k, _v in p.section_order()]
    shown = [k for k in order if k in opn and k not in p.state["float"] and k not in p.state["edge"]]
    if not shown and not opn:
        shown = [DEFAULT_SEC] if DEFAULT_SEC not in p.state["float"] and DEFAULT_SEC not in p.state["edge"] else []
    return shown


def sec_icon(sec):
    return CAT_OF_SEC.get(sec) or "sec_" + sec


def sec_hex(sec):
    cat = CAT_OF_SEC.get(sec)
    if cat:
        return VI.cat_color(cat).lstrip("#")
    return VI.saturate(P().SEC_HEX.get(sec, "9ea4ad")).lstrip("#")


def fav_hex(sec_title):
    t = (sec_title or "").split("·")[0].strip().lower()
    for _k, sec, name in CATS:
        if t == name.lower():
            return sec_hex(sec)
    for sec, (_n, title, _c) in SECTIONS.items():
        if t == title.lower() or (t and title.lower().startswith(t)):
            return sec_hex(sec)
    return G["label"]


def steps_on():
    return not P().state.get("a2_steps_off", False)


def _reduced_motion():
    try:
        return bool(P().pref("reduce_motion"))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------

def _pivot_h(context, area, s):
    return S(PV_PAD, s) + 2 * S(PV_BTN, s) + S(PV_ROWGAP, s) + S(4, s) + S(CAPTION_H, s) + S(4, s)


def _tiles(context, shown):
    """[(sec, tile, group title)] of the shown sections (Library and not-ready ones are drawn apart)."""
    p = P()
    out = []
    for sec in shown:
        if sec == "biblioteca":
            continue
        rec = p._cache_rec(context, sec)
        if not rec["ready"]:
            continue
        for title, _ic, tiles in rec["groups"]:
            for t in tiles:
                out.append((sec, t, title))
    return out


UNIT_TILES = {"unit_m": "m", "unit_cm": "cm", "unit_mm": "mm"}


def _items(tiles):
    """Tiles -> grid items: the m / cm / mm tiles of a section become ONE segmented item three columns wide."""
    out, i = [], 0
    while i < len(tiles):
        sec, t, title = tiles[i]
        if t.get("icon") in UNIT_TILES:
            grp = [tiles[j] for j in range(i, len(tiles)) if tiles[j][0] == sec and tiles[j][1].get("icon") in UNIT_TILES]
            if len(grp) >= 2:
                out.append(("units", sec, [g[1] for g in grp], title, 3))
                i += len(grp)
                continue
        out.append(("tile", sec, t, title, 1))
        i += 1
    return out


def _tools_in(item):
    return len(item[2]) if item[0] == "units" else 1


def _flow(items, max_rows=None, reserve_last=False):
    """Places items on the 6-column grid: [(item, col, row)]; with max_rows, stops so that the last cell of the
    last row stays free (for "+N")."""
    out, col_, row = [], 0, 0
    for it in items:
        span = it[4]
        if col_ + span > COLS:
            col_, row = 0, row + 1
        if max_rows is not None:
            if row >= max_rows:
                break
            if reserve_last and row == max_rows - 1 and col_ + span > COLS - 1:
                break
        out.append((it, col_, row))
        col_ += span
    return out


def _grid_model(context, area, s):
    """What the tool area shows and how tall it is: dict(items placed, more cell, rows, strip, height...)."""
    p = P()
    shown = shown_sections(context, area)
    tiles = _tiles(context, shown)
    items = _items(tiles)
    n_tools = len(tiles)
    strip = shown == ["retopo"] and steps_on()
    exp = expanded(area)
    max_rows = 1 if strip else 2
    every = _flow(items)
    rows_all = (every[-1][2] + 1) if every else 0
    overflow = rows_all > max_rows
    more_cell = None
    if overflow and not exp:
        placed = _flow(items, max_rows, reserve_last=True)
        hidden = n_tools - sum(_tools_in(it) for it, _c, _r in placed)
        more_cell = (COLS - 1, max_rows - 1, f"+{hidden}", "More")
    else:
        placed = every
        if overflow:                       # expanded: "Less" after the last one
            last = placed[-1]
            c_, r_ = last[1] + last[0][4], last[2]
            if c_ >= COLS:
                c_, r_ = 0, r_ + 1
            more_cell = (c_, r_, "\u2212", "Less")
    rows = max([r for _i, _c, r in placed] + ([more_cell[1]] if more_cell else []) + [-1]) + 1
    lib = "biblioteca" in shown
    only_lib = lib and not tiles and all(k == "biblioteca" for k in shown)
    iw = panel_width(area, s) - 2 * S(M, s)
    h = area_h = 0
    if not only_lib:
        area_h = S(FIXED_H, s)
        if exp and rows:
            area_h = max(area_h, (S(STEPS_H + 8, s) if strip else 0) + rows * S(TILE_H, s) + (rows - 1) * S(ROW_GAP, s))
        h = area_h + S(4, s) + S(NOTE_H, s)
    if lib:
        h += (S(8, s) if h else 0) + int(math.ceil(p._library_height(context, iw, s)))
    return {"shown": shown, "tiles": tiles, "placed": placed, "more": more_cell, "rows": rows, "strip": strip,
            "height": h, "only_lib": only_lib, "lib": lib, "area_h": 0 if only_lib else area_h}


def _notes(context, shown):
    p = P()
    out = []
    for sec in shown:
        if sec == "biblioteca":
            continue
        rec = p._cache_rec(context, sec)
        if rec["ready"]:
            out += rec["notes"]
    return out


def _chips(context, area, iw, s):
    """[(sec, name, x, y, w)] of the More chips, relative to the chips block's top-left; and the block height."""
    p = P()
    secs = more_sections()
    shown = shown_sections(context, area)
    if not more_open(area) and not any(k in secs for k in shown):
        return [], 0
    if any(k in CAT_OF_SEC for k in shown) and not any(k in secs for k in shown):
        return [], 0
    out, cx, cy = [], 0, 0
    for sec in secs:
        name = p.TAB_NAMES.get(sec, SECTIONS[sec][1])
        w = S(8, s) + S(12, s) + S(4, s) + int(math.ceil(p.tw(name, S(FS_SM, s)))) + S(10, s)
        if cx > 0 and cx + w > iw:
            cx, cy = 0, cy + S(CHIP_H, s) + S(4, s)
        out.append((sec, name, cx, cy, w))
        cx += w + S(4, s)
    return out, cy + S(CHIP_H, s)


def blocks(context, area, s, avail=None):
    """The panel's blocks top to bottom: [(name, height)], whole pixels."""
    p = P()
    ui = context.window_manager.modpro_ui
    iw = panel_width(area, s) - 2 * S(M, s)
    out = [("head", S(HEAD_TOP + HEAD, s))]
    if ui.pivot_bar:
        out.append(("pivot", _pivot_h(context, area, s)))
    if p._minimised(area):
        return out
    if context.active_object is not None and not ui.hud_enabled:
        out.append(("hud_off", S(28, s)))
    out.append(("favs", S(FAV, s)))
    out.append(("tabs", S(TAB_H, s)))
    _c, ch = _chips(context, area, iw, s)
    if ch:
        out.append(("chips", ch))
    out.append(("grid", _grid_model(context, area, s)["height"]))
    if p.live_settings(context.active_object) is not None:
        out.append(("live", int(math.ceil(p._live_height(context, s)))))
    out.append(("hist", _hist_h(context, iw, s)))
    return out


def panel_width(area, s, region=None):
    """The panel's width: 268 px scaled, narrower only when the view itself is too narrow (never under 200)."""
    w = S(W, s)
    if region is None and area is not None:
        region = next((r for r in getattr(area, "regions", ()) if getattr(r, "type", "") == 'WINDOW'), None)
    rw = int(getattr(region, "width", 0) or 0)
    if rw and rw - 2 * S(4, s) < w:
        w = max(S(200, s), rw - 2 * S(4, s))
    return w


def _hist_h(context, iw, s):
    p = P()
    if not hist_open() or p._hist_obj(context) is None:
        return S(HIST_H, s)
    keep = p.state.get("hist_open", True)
    p.state["hist_open"] = True
    try:
        return S(40, s) + int(math.ceil(p._history_height(context, iw, s)))
    finally:
        p.state["hist_open"] = keep


class _Ctx:
    """A context that may be partial: what it lacks comes from bpy.context."""

    def __init__(self, c):
        object.__setattr__(self, "_c", c)

    def __getattr__(self, k):
        try:
            return getattr(self._c, k)
        except AttributeError:
            return getattr(bpy.context, k)


def _full(context):
    return context if hasattr(context, "mode") and hasattr(context, "active_object") else _Ctx(context)


def _drawer_need(context, area, bl, s):
    """How tall the box must be so an open drawer (laid over the panel under the Pivot card) fits inside it."""
    d = drawer(area)
    if not d or not any(n == "pivot" for n, _h in bl):
        return 0
    rows = _drawer_spec(context, d)
    if not rows:
        return 0
    top = 0
    for i, (n, h) in enumerate(bl):
        top += (S(GAP, s) if i else 0) + h
        if n == "pivot":
            break
    return top + S(4, s) + _drawer_h(rows, s) + S(M, s)


def content_height(context, area, s):
    context = _full(context)
    bl = blocks(context, area, s)
    h = sum(h for _n, h in bl) + S(GAP, s) * (len(bl) - 1) + S(M, s)
    return max(h, _drawer_need(context, area, bl, s))


def min_height(context, area, s):
    context = _full(context)
    bl = [b for b in blocks(context, area, s) if b[0] in ("head", "pivot")]
    h = sum(h for _n, h in bl) + S(GAP, s) * (len(bl) - 1) + S(M, s)
    return max(h, _drawer_need(context, area, bl, s))


# ---------------------------------------------------------------------------
# primitives
# ---------------------------------------------------------------------------

_grad_cache = {}


def _rr_grad(x, y, w, h, r, c_top, c_bot):
    """Antialiased rounded rectangle with a vertical gradient (the card's faint relief)."""
    from gpu_extras.batch import batch_for_shader
    k = (round(w, 1), round(h, 1), round(r, 1), tuple(round(v, 3) for v in c_top), tuple(round(v, 3) for v in c_bot))
    b = _grad_cache.get(k)
    sh = gpu.shader.from_builtin('SMOOTH_COLOR')
    if b is None:
        if len(_grad_cache) > 200:
            _grad_cache.clear()
        pts = hud._g2_outline(0.0, 0.0, k[0], k[1], k[2])
        n = len(pts)
        hh = 0.5
        inner, outer = [], []
        for i in range(n):
            x0, y0 = pts[i - 1]
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            ax, ay = y1 - y0, -(x1 - x0)
            bx, by = y2 - y1, -(x2 - x1)
            la, lb = math.hypot(ax, ay) or 1.0, math.hypot(bx, by) or 1.0
            nx, ny = ax / la + bx / lb, ay / la + by / lb
            ln = math.hypot(nx, ny) or 1.0
            nx, ny = nx / ln, ny / ln
            inner.append((x1 - nx * hh, y1 - ny * hh))
            outer.append((x1 + nx * hh, y1 + ny * hh))

        def cy(py):
            f = max(0.0, min(1.0, py / max(k[1], 1.0)))
            return tuple(c_bot[i] + (c_top[i] - c_bot[i]) * f for i in range(4))

        cx_, cy_ = k[0] / 2, k[1] / 2
        pos, cols = [], []
        for i in range(n):
            j = (i + 1) % n
            pos += [(cx_, cy_), inner[i], inner[j]]
            cols += [cy(cy_), cy(inner[i][1]), cy(inner[j][1])]
            ci, cj = cy(inner[i][1]), cy(inner[j][1])
            oi, oj = (*ci[:3], 0.0), (*cj[:3], 0.0)
            pos += [inner[i], outer[i], outer[j], inner[i], outer[j], inner[j]]
            cols += [ci, oi, oj, ci, oj, cj]
        b = _grad_cache[k] = batch_for_shader(sh, 'TRIS', {"pos": pos, "color": cols})
    gpu.state.blend_set('ALPHA')
    gpu.matrix.push()
    gpu.matrix.translate((x, y))
    sh.bind()
    b.draw(sh)
    gpu.matrix.pop()


def _dashed(x, y, w, h, r, c, s):
    pts = hud._g2_outline(x, y, w, h, r)
    pts = pts + [pts[0]]
    dash, gap_ = 3 * s, 3 * s
    segs, on_, left = [], True, dash
    for i in range(len(pts) - 1):
        (ax, ay), (bx, by) = pts[i], pts[i + 1]
        L = math.hypot(bx - ax, by - ay)
        t = 0.0
        while L > 1e-6 and t < L:
            step = min(left, L - t)
            if on_:
                segs.append([(ax + (bx - ax) * t / L, ay + (by - ay) * t / L),
                             (ax + (bx - ax) * (t + step) / L, ay + (by - ay) * (t + step) / L)])
            t += step
            left -= step
            if left <= 1e-6:
                on_ = not on_
                left = dash if on_ else gap_
    for seg in segs:
        P()._aa_line(seg, c, 1.0, closed=False)


def _card(x, y, w, h, r, fill, line=None):
    """A card with a 1 px border (or none)."""
    p = P()
    if line is None:
        p.rr(x, y, w, h, r, fill)
    else:
        p.rr(x, y, w, h, r, line)
        p.rr(x + 1, y + 1, w - 2, h - 2, max(r - 1, 0), fill)


def _btn(x, y, w, h, r, hov, on_=False, accent=None, s=1.0, ok=True):
    """A neutral button: visible edge at rest, brighter on hover, neutral-bright when on."""
    if on_:
        _card(x, y, w, h, r, col("active"), col("hover_line"))
    elif hov and ok:
        _card(x, y, w, h, r, col("hover"), col("hover_line"))
    else:
        _card(x, y, w, h, r, col("btn"), col("border"))


def _icon(name, cx, cy, size, c):
    """A vector icon centred on (cx, cy), snapped to whole pixels."""
    size = int(round(size))
    return VI.draw(name, int(round(cx - size / 2)), int(round(cy - size / 2)), size, c)


def _corner_mark(x, y, w, s, c):
    """The tiny wedge in a button's bottom-right corner: it has options (a drawer)."""
    k = S(3, s) + 1
    i = S(3, s)
    hud._fill_aa([(x + w - i, y + i), (x + w - i, y + i + k), (x + w - i - k, y + i)], c)


def _tip(title, desc, x, y, extra=None):
    st = P().state
    st["tip"] = (title, desc, x, y) + ((extra,) if extra is not None else ())
    st["tip_fast"] = True


def _cut(txt, size, room):
    p = P()
    if p.tw(txt, size) <= room:
        return txt
    while txt and p.tw(txt.rstrip() + "…", size) > room:
        txt = txt[:-1]
    return txt.rstrip() + "…"


def _label_lines(txt, room, s, hard=None):
    """A tile's name: 9 px, at most two lines (the most even break that fits, also after a hyphen or a slash),
    then "…" (no auto-shrink). Lines keep to room; only a single word that can't break may use up to hard."""
    p = P()
    size = S(FS_XS, s)
    hard = room if hard is None else hard
    if p.tw(txt, size) <= room or (" " not in txt and "-" not in txt and "/" not in txt and p.tw(txt, size) <= hard):
        return [txt], size
    import re
    toks = [t for t in re.split(r"(?<=[ /\-])", txt) if t]       # break after spaces, hyphens and slashes
    best = None
    for lim in (room, hard):
        for k in range(1, len(toks)):
            l1, l2 = "".join(toks[:k]).rstrip(), "".join(toks[k:]).strip()
            w1, w2 = p.tw(l1, size), p.tw(l2, size)
            ok1 = w1 <= room or (" " not in l1 and w1 <= lim)
            ok2 = w2 <= room or (" " not in l2 and w2 <= lim)
            if ok1 and ok2 and (best is None or max(w1, w2) < best[0]):
                best = (max(w1, w2), [l1, l2])
        if best:
            return best[1], size
    lines = p.wrap(txt, size, room, 2)
    return [_cut(ln, size, hard) for ln in lines], size


def _tab_font(tw_, s):
    """The tabs' one label size (10 px)."""
    return S(FS_SM, s)


# ---------------------------------------------------------------------------
# draw
# ---------------------------------------------------------------------------

def draw(context, region, area, c, box, key, s, tip=True):
    with graphite():
        return _draw(context, region, area, c, box, key, s, tip)


def _draw(context, region, area, c, box, key, s, tip):
    p = P()
    x, y, w, h = (int(round(v)) for v in box)
    top = y + h
    # shadow (deep and soft), body, edge, the 1 px highlight along the top
    for i in range(12):
        k = i + 1
        p.rr(x - k * s, y - (5 + k) * s, w + 2 * k * s, h + (k * 1.2) * s, (R_XL + k) * s,
             (0, 0, 0, 0.045 * (1 - i / 12)))
    r = S(R_XL, s)
    p.rr(x, y, w, h, r, col("border"))
    _rr_grad(x + 1, y + 1, w - 2, h - 2, r - 1, col("panel_top", 0.985), col("panel", 0.985))
    p.rr(x + r, top - 2, w - 2 * r, 1, 0, (1, 1, 1, 10 / 255))

    bl = blocks(context, area, s)
    total = sum(hh for _n, hh in bl) + S(GAP, s) * (len(bl) - 1) + S(M, s)
    over = max(0, total - h)
    spill = over - sum(hh for n_, hh in bl if n_ == "grid") > 0
    x0, iw = x + S(M, s), w - 2 * S(M, s)
    yy = top
    scroll_info = None
    n_hits0 = len(c.hits)
    # the open drawer lies over what is under the Pivot card: those controls don't light up under it
    dr_rect = _drawer_rect(context, area, bl, x0, top, iw, s)
    c.occ = dr_rect
    c.top = False
    for i, (name, bh) in enumerate(bl):
        if i:
            yy -= S(GAP, s)
        if name == "grid" and over > 0:
            view = max(0, bh - over)
            scroll_info = _draw_grid_scrolled(context, c, area, region, key, x0, yy, iw, bh, view, s)
            yy -= view
            continue
        if spill:
            if yy <= y:
                continue
            gpu.state.scissor_test_set(True)
            gpu.state.scissor_set(int(x), int(y), max(1, int(w)), max(1, int(h)))
        if name == "head":
            _draw_head(context, c, area, x, yy, w, s)
        elif name == "pivot":
            _draw_pivot(context, c, area, x0, yy, iw, s)
        elif name == "hud_off":
            _draw_hud_off(c, x0, yy, iw, s)
        elif name == "favs":
            _draw_favs(context, c, x0, yy, iw, s)
        elif name == "tabs":
            _draw_tabs(context, c, area, x0, yy, iw, s)
        elif name == "chips":
            _draw_chips(context, c, area, x0, yy, iw, s)
        elif name == "grid":
            _draw_grid(context, c, area, x0, yy, iw, s)
        elif name == "live":
            p._draw_live(context, c, x0, yy, iw, s)
        elif name == "hist":
            _draw_hist(context, c, x0, yy, iw, s)
        if spill:
            gpu.state.scissor_test_set(False)
        yy -= bh
    c.occ = None
    if dr_rect is not None:
        # a scrim over what lies under the drawer, so it reads as one layer above the panel
        pv_bottom = dr_rect[1] + dr_rect[3] + S(4, s)
        p.rr(x + 1, y + 1, w - 2, pv_bottom - y - 1, S(R_XL, s) - 1, col("panel", 0.55))
        c.top = True
        _draw_drawer(context, c, area, dr_rect, s)
        c.top = False
    if spill or (dr_rect is not None and dr_rect[1] < y):
        kept = []
        for hx_, hy, hw, hh_, act in c.hits[n_hits0:]:
            x1, y1 = max(hx_, x), max(hy, y)
            x2, y2 = min(hx_ + hw, x + w), min(hy + hh_, y + h)
            if x2 > x1 and y2 > y1:
                kept.append((x1, y1, x2 - x1, y2 - y1, act))
        c.hits[n_hits0:] = kept
    _draw_toast(c, region, x, y, w, h, s)
    floats = p._draw_detached(context, c, region, s, box)
    p._layout_store(key, region, box, c, scroll_info)
    p._layout[key]["floats"] = floats
    p._layout[key]["drawer_rect"] = dr_rect      # a click outside it closes the drawer (panel.py modal)
    if tip:
        p._draw_tip(c, x, s)
        p._draw_ghost(s)
    return p._layout.get(key)


def _draw_toast(c, region, x, y, w, h, s):
    """The toast rises 8 px and fades in over 160 ms, stays, fades out; under the panel with a margin, or beside
    it when the panel reaches the bottom (never over the History bar or the view's header)."""
    p = P()
    msg = p._toast_for(p._drawing_area)
    if not msg:
        return
    t0 = p.state["toast"][1]
    age, life = time.time() - t0, p.TOAST_S
    k = 1.0
    if not _reduced_motion():
        k = max(0.0, min(1.0, age / TAB_ANIM, (life - age) / TAB_ANIM))
        k = 1 - (1 - k) ** 3
    fs = S(FS_SM, s)
    th = S(28, s)
    tw_ = min(int(math.ceil(p.tw(msg, fs))) + S(36, s), w)
    msg = _cut(msg, fs, tw_ - S(36, s))
    tx_ = x + (w - tw_) // 2
    margin = S(8, s)
    if y - margin - th > S(4, s):
        ty_ = y - margin - th
    else:
        ty_ = y + S(8, s)
        room_left = x - tw_ - margin > S(4, s)
        tx_ = x - tw_ - margin if room_left or x + w + margin + tw_ > region.width else x + w + margin
        tx_ = max(S(4, s), tx_)
    ty_ = int(round(ty_ - (1 - k) * S(8, s)))
    a = k
    _card(tx_, ty_, tw_, th, S(R_LG, s), hx(G["pop"], 0.98 * a), hx(BRAND, 0.9 * a))
    p.rr(tx_ + S(12, s), ty_ + th // 2 - S(3, s), S(6, s), S(6, s), S(3, s), hx(BRAND2, a))
    p.text(tx_ + S(24, s), base(ty_, th, fs), msg, fs, col("txt", a))


# ----- header --------------------------------------------------------------

def _draw_logo(x, y, size, hov):
    """The fin glyph in the brand gradient (no tile behind it); the old badge until the glyph exists."""
    p = P()
    if VI.has("logo_fin"):
        c0, c1 = hx(BRAND), hx(BRAND2)
        if hov:
            c0, c1 = p._mix(c0, (1, 1, 1, 1), 0.85), p._mix(c1, (1, 1, 1, 1), 0.85)
        if not VI.draw_gradient("logo_fin", x, y, size, c0, c1, fill=True):
            VI.draw("logo_fin", x, y, size, c1)
        return
    if not p.image("mako_badge", x - 2, y - 2, size + 4, size + 4, 0.85 if hov else 1.0):
        p.rr(x, y, size, size, size // 4, hx(BRAND))
        p.text(x + size // 2, y + size // 3, "M", size // 2, (1, 1, 1, 1), 'C', bold=True)


def _draw_head(context, c, area, x, top, w, s):
    p = P()
    from . import support as SUP
    hb = S(HEAD, s)
    by = top - S(HEAD_TOP, s) - hb
    x0 = x + S(M, s)
    c.hit(x, by - S(4, s), w, top - (by - S(4, s)), ("panel_head",), clipped=False)
    # logo: the fin; a click minimises
    hov = c.hit(x0, by, hb, hb, ("min",), clipped=False)
    lg = S(20, s)
    _draw_logo(x0 + (hb - lg) // 2, by + (hb - lg) // 2, lg, hov)
    ver = "v" + p._version()
    if hov:
        _tip(f"Mako Mod {ver}", "Click: keep only the header and the Pivot buttons" if not p._minimised(area)
             else "Click: bring the tools back", x0, by)
    # wordmark: MAKO in tracked caps + Mod lighter
    fs = S(FS_MD, s)
    wx = x0 + hb + S(4, s)
    bl_ = base(by, hb, fs)
    # a narrow panel (small view) keeps its five buttons whole: "Mod", then the wordmark, give way first
    room = (x + w - S(M, s) - 5 * hb - 4 * S(4, s)) - S(6, s) - wx
    sp_ = S(1.5, s) or 1
    wm = sum(p.tw(ch, fs) for ch in "MAKO") + sp_ * 3
    wm_w = int(math.ceil(wm)) + S(4, s) + int(math.ceil(p.tw("Mod", fs)))
    if wm_w <= room:
        p.text(wx, bl_, "MAKO", fs, col("txt"), bold=True, spacing=sp_)
        p.text(wx + int(math.ceil(wm)) + S(4, s), bl_, "Mod", fs, col("label"))
    elif wm <= room:
        p.text(wx, bl_, "MAKO", fs, col("txt"), bold=True, spacing=sp_)
        wm_w = int(math.ceil(wm))
    else:
        wm_w = 0
    if wm_w and c.over(wx, by, wm_w, hb):
        _tip(f"Mako Mod {ver}", "Hard-surface and organic modelling for Blender", wx, by)
    upd_state = p._update_card_state()
    bw, gap = hb, S(4, s)
    bx = x + w - S(M, s) - bw
    dock_ = p._dock_of(area)
    docked = dock_ in {'RIGHT', 'LEFT'}
    for act, icon, title, desc in ((("collapse",), "Collapse", "Tuck the panel away",
                                    "A small tab stays on the edge · sections you took out stay"),
                                   (("dock",), "Float" if docked else "Dock",
                                    "Float" if docked else "Dock right",
                                    "Let the panel float where you drag it" if docked else
                                    "Fix the panel to the top right corner"),
                                   (("gear",), "Settings", "Preferences", "Mako add-on preferences"),
                                   (("upd_btn",), "Update", None, None),
                                   (("search",), "Search", "Search tools",
                                    "Find any Mako tool by name · Ctrl Shift Space")):
        hov = c.hit(bx, by, bw, bw, act, clipped=False)
        if act[0] == "upd_btn":
            _draw_update_btn(c, bx, by, bw, hov, s)
        else:
            if hov:                                   # ghost buttons: quiet at rest, a filled square on hover
                _card(bx, by, bw, bw, S(R_MD, s), col("hover"), col("hover_line"))
            ic_c = col("txt") if hov else col("label")
            if act[0] == "collapse":
                _chevrons(bx + bw / 2, by + bw / 2, 3 * s, ic_c, -1 if dock_ == 'LEFT' else 1, s)
            else:
                _icon(icon, bx + bw / 2, by + bw / 2, S(ICON_SM, s), ic_c)
            if hov:
                _tip(title, desc, bx, by)
        bx -= bw + gap
    if upd_state is not None:
        _progress_line(x + S(12, s), x + w - S(12, s), by - S(4, s), s, upd_state)
    if SUP.update.pop("announce", False):
        p.toast(f"Mako v{SUP.update['version']} is available" if SUP.update["state"] == "available"
                else f"Mako is up to date ({ver})")


def _progress_line(x0, x1, y, s, st):
    """The update's progress: a brand hairline under the header that fills up (the swimming fin only with
    decorative animations on)."""
    p = P()
    from . import support as SUP
    try:
        decor = p.pref("decor_anim")
    except Exception:
        decor = False
    if decor:
        p._draw_fin_line(x0, x1, y, s, st, fin_h=6 * s)
        return
    prog = 1.0 if st in ("installing", "done") else max(0.02, SUP.update.get("progress", 0.0))
    y = int(y)
    p.rr(x0, y - 1, x1 - x0, 2, 1, (1, 1, 1, 0.06))
    p.rr(x0, y - 1, int((x1 - x0) * prog), 2, 1, hx(BRAND2))


def _chevrons(cx, cy, d, c_, dirx, s):
    p = P()
    cx, cy = round(cx) + 0.5 * (S(1, s) % 2), round(cy)
    for off in (-2.5 * s, 2.5 * s):
        x0 = cx + off
        p._aa_line([(x0 - dirx * d * 0.6, cy + d), (x0 + dirx * d * 0.6, cy), (x0 - dirx * d * 0.6, cy - d)],
                   c_, 1.5 * s, closed=False)


def _ring(cx, cy, r, a0, a1, c_, wd):
    pts = []
    n = max(4, int(abs(a1 - a0) / (math.pi / 24)) + 1)
    for k in range(n + 1):
        a = a0 + (a1 - a0) * k / n
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    P()._aa_line(pts, c_, wd, closed=False)


def _draw_update_btn(c, bx, by, bw, hov, s):
    p = P()
    from . import support as SUP
    st = SUP.update.get("state")
    avail = st == "available"
    busy = SUP.busy()
    done = p._update_card_state() == "done"
    ver = SUP.update.get("version", "")
    if avail:
        _card(bx, by, bw, bw, S(R_MD, s), col("hover") if hov else col("btn"), hx(BRAND, 0.9))
    elif hov:
        _card(bx, by, bw, bw, S(R_MD, s), col("hover"), col("hover_line"))
    cc = hx(BRAND2) if (avail or busy or done) else (col("txt") if hov else col("label"))
    cx_, cy_ = bx + bw / 2, by + bw / 2
    if busy:                                   # determinate: the ring fills with the download (no spinning)
        prog = 1.0 if st == "installing" else max(0.03, SUP.update.get("progress", 0.0))
        _ring(cx_, cy_, 7 * s, 0, 2 * math.pi, col("border"), 1.5 * s)
        _ring(cx_, cy_, 7 * s, math.pi / 2, math.pi / 2 - 2 * math.pi * prog, cc, 1.5 * s)
    else:
        _icon("Update", cx_, cy_, S(ICON_SM, s), cc)
    if avail:                                  # 6 px dot with a 2 px ring, 2 px in from the corner
        d, ring = S(6, s), S(2, s)
        ox, oy = bx + bw - S(2, s) - d - 2 * ring, by + bw - S(2, s) - d - 2 * ring
        p.rr(ox, oy, d + 2 * ring, d + 2 * ring, (d + 2 * ring) / 2, col("panel"))
        p.rr(ox + ring, oy + ring, d, d, d / 2, hx(BRAND2))
    if hov:
        if avail:
            _tip(f"Update to Mako v{ver}",
                 (SUP.update.get("notes") or "Download and install it") + " · your settings are kept", bx, by)
        elif busy:
            _tip(f"Updating to Mako v{ver}…", f"{int(SUP.update.get('progress', 0) * 100)} % · keep Blender open", bx, by)
        elif done:
            frm, to = p.state.get("updated") or ("", p._version())
            _tip(f"Updated to Mako v{to}", "Your settings were kept", bx, by)
        elif st == "latest":
            _tip("Mako is up to date", f"v{p._version()} · click to check again", bx, by)
        else:
            _tip("Check for updates", f"You have v{p._version()} · looks for a newer Mako", bx, by)


# ----- Pivot ---------------------------------------------------------------

JOB = {"Origin": ("move the origin · center, base, top, cursor…", ""),
       "Cursor": ("move the 3D cursor · center, origin, selection…", ""),
       "Mirror": ("bisect, flip and what it mirrors around", ""),
       "Mirror X": ("mirror across X · right-click: options", ""),
       "Mirror Y": ("mirror across Y · right-click: options", ""),
       "Mirror Z": ("mirror across Z · right-click: options", ""),
       "Apply": ("location, rotation, scale or all at once", ""),
       "Apply Location": ("bake the position in · right-click: options", ""),
       "Apply Rotation": ("bake the rotation in · right-click: options", ""),
       "Apply Scale": ("bake the scale in (1, 1, 1) · right-click: options", ""),
       "Wire": ("wireframe shading · right-click: options", "Z"),
       "Solid": ("solid shading · right-click: options", "Z"),
       "X-Ray": ("see and select through", "Alt Z"),
       "Flatten": ("press points flat · Edit Mode", ""),
       "Gizmo": ("pick the move / scale gizmo's axes", ""),
       "Align": ("line parts up or space them evenly", "")}


def _vs(context):
    try:
        return P()._view_state(context) or ("SOLID", False, False)
    except AttributeError:
        return ("SOLID", False, False)


def _pivot_specs(context, area):
    """Both rows of Pivot controls: (name, letter, action or None, drawer, on, ok, title, desc)."""
    p = P()
    from .hs_tools import find_mirror
    ob = context.active_object
    mm = find_mirror(ob) if ob is not None else None
    ui = context.window_manager.modpro_ui
    dr = drawer(area)
    edit = context.mode == 'EDIT_MESH'
    vs = _vs(context)
    row1 = [("Origin", None, None, "origin", dr == "origin", True, "Origin to…",
             "Center, base, top, cursor, selection or world: the choices open below"),
            ("Cursor", None, None, "cursor", dr == "cursor", True, "3D Cursor to…",
             "Center, origin, selection or world: the choices open below"),
            ("Mirror", None, None, "mirror", dr == "mirror", True, "Mirror options",
             "Bisect, Flip and what it mirrors around (Local, World, Cursor, Active)")]
    for i, (sec_, idn, v) in enumerate(p.PIVOT_MIRROR):
        t = p._pivot_tile(context, sec_, idn, v)
        act = None
        if t is not None:
            act = ("op", t["idname"], t["props"], t.get("enabled", True), f"Mirror {v}", t.get("icon"), "simetria")
        row1.append(("Mirror " + v, v, act, "mirror", bool(mm and mm.use_axis[i]), act is not None,
                     f"Mirror {v}", "Mirror the part across its " + v + " axis · right-click: Bisect, Flip, Around"))
    ok = context.mode == 'OBJECT' and ob is not None
    row1.append(("Apply", None, None, "apply", dr == "apply", True, "Apply transforms",
                 "Location, rotation, scale or all of them: the choices open below"))
    for (lab_, title, desc, props), icon, letter in zip(p.APPLY_BTNS[:3], ("Apply Location", "Apply Rotation", "Apply Scale"),
                                                       ("L", "R", "S")):
        row1.append((icon, letter, ("op", "object.transform_apply", props, ok, title), "apply", False, ok,
                     title, (desc if ok else "Object Mode only (Tab)") + " · right-click: Apply All"))
    row2 = [("Wire", None, ("shade", "WIREFRAME"), "view", vs[0] == 'WIREFRAME', True, "Wireframe shading",
             "See the edges only · Z: shading pie · right-click: Material, Rendered, select through"),
            ("Solid", None, ("shade", "SOLID"), "view", vs[0] == 'SOLID', True, "Solid shading",
             "Plain shaded parts · Z: shading pie · right-click: more view options"),
            ("X-Ray", None, ("view_toggle", "xray"), "view", bool(vs[2]), True, "X-Ray",
             "See and select through the parts · Alt Z · right-click: more view options"),
            ("Flatten", None, None, "flatten", dr == "flatten" and edit, edit, "Flatten",
             "Press the selected points flat: Auto, View, a world or a local axis" if edit
             else "Flattens points: Edit Mode only (Tab)"),
            ("Gizmo", None, None, "gizmo", dr == "gizmo", True, "Gizmo axes",
             "Fit, Normal, Local or Global axes for the move / scale gizmo"),
            ("Align", None, None, "align", dr == "align" or (not edit and (ui.align_x or ui.align_y or ui.align_z)),
             True, "Align & Spread" if not edit else "Flatten & Level",
             "Line the selected parts up or lay them in a row" if not edit else
             "In Edit Mode, aligning points flattens them: world or local axes, Min / Mid / Max")]
    return row1, row2


def _pivot_geom(x, top, w, s):
    """Whole-pixel rects of the Pivot clusters."""
    pad = S(PV_PAD, s)
    ix, iw = x + pad, w - 2 * pad
    bh = S(PV_BTN, s)
    r1y = top - pad - bh
    r2y = r1y - S(PV_ROWGAP, s) - bh
    bw, g, cg = S(PV_W, s), S(PV_GAP, s), S(PV_CLUSTER, s)
    tw_ = S(PV_TOOL_W, s)
    full = S(W - 2 * M - 2 * PV_PAD, s)
    if iw < full:
        # a narrower panel (small view): the gaps and the fixed buttons give way before the segmented groups
        # are crushed, so no icon ever sits on top of another
        f = iw / full
        cg = max(S(4, s), int(round(cg * f)))
        bw = max(S(22, s), int(round(bw * f)))
        tw_ = max(S(26, s), int(round(tw_ * f)))
    aw = 2 * bw + g
    rest = iw - aw - 2 * cg
    m_w = rest // 2
    a_w = rest - m_w
    geo = {"origin": (ix, r1y, bw, bh), "cursor": (ix + bw + g, r1y, bw, bh),
           "mirror": (ix + aw + cg, r1y, m_w, bh), "apply": (ix + aw + cg + m_w + cg, r1y, a_w, bh)}
    sw = iw - 3 * tw_ - 3 * cg
    geo["shade"] = (ix, r2y, sw, bh)
    tx = ix + sw + cg
    for k in ("flatten", "gizmo", "align"):
        geo[k] = (tx, r2y, tw_, bh)
        tx += tw_ + cg
    geo["caption"] = (ix, r2y - S(4, s) - S(CAPTION_H, s), iw, S(CAPTION_H, s))
    return geo


def _draw_pivot(context, c, area, x, top, w, s):
    p = P()
    h = _pivot_h(context, area, s)
    _card(x, top - h, w, h, S(R_LG, s), col("inset"), col("border"))
    geo = _pivot_geom(x, top, w, s)
    row1, row2 = _pivot_specs(context, area)
    spec = {b[0]: b for b in row1 + row2}
    hovered = []

    def hover(b):
        hovered.append(b)

    # Origin, Cursor, Flatten, Gizmo, Align: one button each (they open their drawer)
    for name, gk in (("Origin", "origin"), ("Cursor", "cursor"), ("Flatten", "flatten"), ("Gizmo", "gizmo"),
                     ("Align", "align")):
        b = spec[name]
        bx, by, bw, bh = geo[gk]
        hov = c.hit(bx, by, bw, bh, ("a2_drawer", b[3]), clipped=False)
        _btn(bx, by, bw, bh, S(R_MD, s), hov, b[4], s=s, ok=b[5])
        cc = col("txt") if (b[4] or (hov and b[5])) else (col("label") if b[5] else col("off_icon"))
        _icon(name, bx + bw / 2, by + bh / 2, S(ICON_PV, s), cc)
        _corner_mark(bx, by, bw, s, col("muted", 0.6) if b[5] else col("off_icon", 0.45))
        if hov:
            hover(b)
            _tip(b[6], b[7], bx, by)
    # Mirror [options | X | Y | Z] and Apply [options | L | R | S]
    for gk, head, letters in (("mirror", "Mirror", ("Mirror X", "Mirror Y", "Mirror Z")),
                              ("apply", "Apply", ("Apply Location", "Apply Rotation", "Apply Scale"))):
        bx, by, bw, bh = geo[gk]
        cells = [spec[head]] + [spec[n] for n in letters]
        r_ = _segmented(c, bx, by, bw, bh, cells, s, head_icon="Mirror X" if gk == "mirror" else "apply")
        if r_:
            hover(r_)
    # Shading [Wire | Solid | X-Ray]
    bx, by, bw, bh = geo["shade"]
    r_ = _segmented(c, bx, by, bw, bh, [spec["Wire"], spec["Solid"], spec["X-Ray"]], s)
    if r_:
        hover(r_)
    # the caption: what the hovered control does (and its shortcut), else the cluster names
    cx0, cy0, cw, chh = geo["caption"]
    fs = S(FS_SM, s)
    bl_ = base(cy0, chh, fs)
    if hovered:
        b = hovered[-1]
        job, key = JOB.get(b[0], (b[7].split(" · ")[0], ""))
        if b[0] == "Flatten" and not b[5]:
            job = "Edit Mode only (Tab)"
        t_ = b[6].rstrip("…")
        tw_ = int(math.ceil(p.tw(t_, fs)))
        p.text(cx0, bl_, t_, fs, col("txt"), bold=True)
        rest = cw - tw_ - S(8, s)
        tail = job + (f" · {key}" if key else "")
        if rest > S(24, s):
            p.text(cx0 + tw_ + S(8, s), bl_, _cut(tail, fs, rest), fs, col("label"))
    else:
        fs9 = S(FS_XS, s)
        for name, gk in (("View", "shade"), ("Flatten", "flatten"), ("Gizmo", "gizmo"), ("Align", "align")):
            gx, _gy, gw, _gh = geo[gk]
            p.text(gx + gw // 2, base(cy0, chh, fs9), name, fs9, col("muted"), 'C')


def _segmented(c, x, y, w, h, cells, s, head_icon=None):
    """A segmented control. cells: Pivot specs; with head_icon the first cell is an options cell (opens the
    drawer) drawn as that icon. Letters are 11 px, X / Y / Z in their axis colours. Returns the hovered spec."""
    p = P()
    r = S(R_MD, s)
    _card(x, y, w, h, r, col("btn"), col("border"))
    if head_icon:
        widths = [(x, S(SEG_ICON, s))] + split(x + S(SEG_ICON, s), w - S(SEG_ICON, s), len(cells) - 1)
    else:
        widths = split(x, w, len(cells))
    hovered = None
    states = []
    for i, (b, (cx, cw)) in enumerate(zip(cells, widths)):
        name, letter, act, dr, on_, ok = b[:6]
        if i == 0 and head_icon:
            hov = c.hit(cx, y, cw, h, ("a2_drawer", dr), clipped=False)
        else:
            if dr:
                c.hit(cx, y, cw, h, ("a2_drawer", dr), clipped=False)   # right-click: options
            hov = c.hit(cx, y, cw, h, act, clipped=False) if act is not None else c.over(cx, y, cw, h)
        states.append((hov and ok, on_))
        if hov:
            hovered = b
            extra = (act[1], act[2]) if act is not None and act[0] == "op" else None
            _tip(b[6], b[7], cx, y, extra)
    # dividers between cells that are both at rest
    for i in range(1, len(widths)):
        if not any(states[i - 1]) and not any(states[i]):
            p.rr(widths[i][0], y + S(6, s), 1, h - 2 * S(6, s), 0, col("border"))
    ins = S(2, s)
    for i, (b, (cx, cw)) in enumerate(zip(cells, widths)):
        name, letter, act, dr, on_, ok = b[:6]
        hov_ok, _o = states[i]
        if on_:
            p.rr(cx + ins, y + ins, cw - 2 * ins, h - 2 * ins, S(R_SM, s), col("active"))
        elif hov_ok:
            p.rr(cx + ins, y + ins, cw - 2 * ins, h - 2 * ins, S(R_SM, s), col("hover"))
        mid_x, mid_y = cx + cw / 2, y + h / 2
        if i == 0 and head_icon:
            cc = col("txt") if (on_ or hov_ok) else col("label")
            _icon(head_icon, mid_x, mid_y, S(ICON_PV, s), cc)
            _corner_mark(cx, y, cw, s, col("muted", 0.6))
        elif letter:
            fs = S(FS_MD, s)
            if not ok:
                cc = col("muted")
            elif letter in AXIS_HEX:
                cc = hx(AXIS_HEX[letter])
            else:
                cc = col("txt") if (hov_ok or on_) else col("label")
            p.text(int(round(mid_x)), base(y, h, fs), letter, fs, cc, 'C', bold=True)
            if on_ and letter in AXIS_HEX:          # on: a short bar in the axis colour under the letter
                bw_ = S(8, s)
                p.rr(int(round(mid_x - bw_ / 2)), y + ins + S(2, s), bw_, S(2, s), 1, hx(AXIS_HEX[letter]))
        else:
            cc = col("txt") if (on_ or hov_ok) else col("label")
            _icon(name, mid_x, mid_y, S(ICON_PV, s), cc)
    return hovered


# ----- the drawer (laid over the panel) ------------------------------------

def _tile_of(context, sec, idn, v):
    return P()._pivot_tile(context, sec, idn, v)


ORIGIN_NAMES = {"CENTER": "Center", "BASE": "Base", "TOP": "Top", "CURSOR": "Cursor", "SELECTION": "Selection",
                "WORLD": "World", "ORIGIN": "Origin"}
ORIGIN_DESC = {"CENTER": "the middle of its bounding box", "BASE": "the middle of its bottom face",
               "TOP": "the middle of its top face", "CURSOR": "the 3D cursor", "SELECTION": "the selected points",
               "WORLD": "the world origin (0, 0, 0)", "ORIGIN": "the part's origin"}


def _op_items(context, which):
    p = P()
    label, items = p.PIVOT_ROWS[which]
    out = []
    for sec_, idn, v in items:
        t = _tile_of(context, sec_, idn, v)
        nm = ORIGIN_NAMES.get(v, v.title())
        what = "Origin" if which == 0 else "3D cursor"
        if t is None:
            out.append(dict(label=nm, act=None, ok=False, title=f"{what} to {nm}", desc="Select a part first"))
        else:
            ok = t.get("enabled", True)
            out.append(dict(label=nm, act=("op", t["idname"], t["props"], ok, f"{what} to {nm}", t.get("icon"), "origem"),
                            ok=ok, title=f"{what} to {nm}",
                            desc=(f"Moves the {what.lower()} to {ORIGIN_DESC.get(v, nm)}" if ok
                                  else "Not available now (needs a selection in Edit Mode)")))
    return out


def _axis_items(acts, on_of, ok=True, title=None, desc=None):
    return [dict(label=ax, act=act, on=on_of(ax), ok=ok, color=AXIS_HEX[ax], title=title(ax) if title else ax,
                 desc=desc(ax) if desc else "") for ax, act in acts]


def _drawer_spec(context, d):
    """[(row label, kind, items)] of a drawer. kind: 'buttons' (actions), 'toggles' (on / off), 'seg' (one of),
    'gap' (the Spread gap). Items: dict(label, act, on, ok, title, desc, color)."""
    p = P()
    ui = context.window_manager.modpro_ui
    edit = context.mode == 'EDIT_MESH'
    d = DRAWER_ALIAS.get(d, d)
    if d == "align" and edit:
        d = "flatten"
    if d in EDIT_ONLY and not edit:
        return []
    if d == "origin":
        it = _op_items(context, 0)
        return [("", "buttons", it[:3]), ("", "buttons", it[3:])]
    if d == "cursor":
        return [("", "buttons", _op_items(context, 1))]
    if d == "mirror":
        from .hs_tools import find_mirror
        ob = context.active_object
        mm = find_mirror(ob) if ob is not None else None
        return [("CUT", "toggles", [dict(label="Bisect", act=("mirror_opt", "bisect"), on=bool(ui.mirror_bisect),
                                         title="Bisect", desc="Cut away what crosses the mirror plane"),
                                    dict(label="Flip side", act=("mirror_opt", "flip"),
                                         on=bool(mm and any(mm.use_bisect_flip_axis)), title="Flip side",
                                         desc="Keep the other side of the part (the mirror copies it instead)")]),
                ("AROUND", "seg", [dict(label=n, act=("mirror_space", v), on=ui.mirror_pivot == v, title=f"Mirror around: {n}",
                                        desc=ds) for v, n, ds in p.MIRROR_SPACES])]
    if d == "apply":
        ok = context.mode == 'OBJECT' and context.active_object is not None
        names = {"Apply Location": "Location", "Apply Rotation": "Rotation", "Apply Scale": "Scale",
                 "Apply All Transforms": "All"}
        return [("", "buttons", [dict(label=names[title], act=("op", "object.transform_apply", props, ok, title), ok=ok,
                                      title=title, desc=desc if ok else "Object Mode only (Tab)")
                                 for _l, title, desc, props in p.APPLY_BTNS])]
    if d == "view":
        vs = _vs(context)
        return [("SHADING", "seg", [dict(label=n, act=("shade", v), on=vs[0] == v, title=ds, desc="Z: the shading pie")
                                    for v, n, ds in (("WIREFRAME", "Wire", "Wireframe shading"),
                                                     ("SOLID", "Solid", "Solid shading"),
                                                     ("MATERIAL", "Material", "Material preview"),
                                                     ("RENDERED", "Render", "Rendered shading"))]),
                ("OVERLAY", "toggles", [dict(label="Edges", act=("view_toggle", "wire"), on=bool(vs[1]),
                                             title="Wireframe overlay", desc="The edges of every part over the shading"),
                                        dict(label="X-Ray", act=("view_toggle", "xray"), on=bool(vs[2]), title="X-Ray",
                                             desc="See and select through the parts · Alt Z")]),
                ("SELECT", "seg", [dict(label="Visible only", act=("select_mode", "VISIBLE"), on=not vs[2],
                                        title="Select: visible only", desc=p.SELECT_BTNS[0][2]),
                                   dict(label="Through", act=("select_mode", "THROUGH"), on=bool(vs[2]),
                                        title="Select: through", desc=p.SELECT_BTNS[1][2])])]
    if d == "flatten":
        lvl = [dict(label=n, act=("align_anchor", v), on=ui.align_anchor == v, title=f"Level: {n}",
                    desc="Where the flattened points end up: " + ds.lower()) for v, n, ds in p.ALIGN_ANCHORS]
        return [("WORLD", "buttons", [dict(label="Auto", act=("flat", "AUTO"), title="Flatten: Auto",
                                           desc="Onto the plane the points lie closest to: no axis needed"),
                                      dict(label="View", act=("flat", "VIEW"), title="Flatten: View",
                                           desc="Flat in depth, as you see them now")] +
                 _axis_items([(a, ("flat", a)) for a in "XYZ"], lambda a: False, title=lambda a: f"Flatten on world {a}",
                             desc=lambda a: f"The points all get the same world {a}: like scaling to 0 on {a}")),
                ("LOCAL", "buttons", _axis_items([(a, ("flat", "L" + a)) for a in "XYZ"], lambda a: False,
                                                 title=lambda a: f"Flatten on local {a}",
                                                 desc=lambda a: f"Flat across the part's own {a} axis")),
                ("LEVEL", "seg", lvl)]
    if d == "gizmo":
        slot = context.scene.transform_orientation_slots[0]
        curg = "FIT" if slot.type not in {'GLOBAL', 'LOCAL', 'NORMAL'} else slot.type
        return [("", "seg", [dict(label=n, act=("gizmo", v), on=curg == v, title=f"Gizmo: {n}", desc=ds)
                             for v, n, ds in p.GIZMO_BTNS])]
    if d == "align":
        ok = p._arrange_ok(context)
        why = "Select two or more parts in Object Mode"
        return [("ALIGN", "toggles", _axis_items([(a, ("align_axis", a)) for a in "XYZ"],
                                                 lambda a: bool(getattr(ui, "align_" + a.lower())), ok,
                                                 title=lambda a: f"Align {a}",
                                                 desc=lambda a: (f"Line the parts up {p.AXIS_WORDS[a]}, on the active one"
                                                                 if ok else why))),
                ("BY", "seg", [dict(label=n, act=("align_anchor", v), on=ui.align_anchor == v, title=f"Align by: {n}",
                                    desc=ds) for v, n, ds in p.ALIGN_ANCHORS]),
                ("SPREAD", "toggles", _axis_items([(a, ("spread_axis", a)) for a in "XYZ"],
                                                  lambda a: ui.spread_axis == a, ok, title=lambda a: f"Spread along {a}",
                                                  desc=lambda a: (f"Lay the parts in a row {p.AXIS_WORDS[a]}"
                                                                  if ok else why))),
                ("GAP", "gap", [])]
    return []


def _drawer_h(rows, s):
    n = len(rows)
    return 2 * S(8, s) + S(DR_HEAD, s) + S(8, s) + n * S(DR_ROW, s) + max(n - 1, 0) * S(4, s)


def _drawer_rect(context, area, bl, x0, top, iw, s):
    d = drawer(area)
    if not d or not any(n == "pivot" for n, _h in bl):
        return None
    rows = _drawer_spec(context, d)
    if not rows:
        return None
    yy = top
    for i, (n, h) in enumerate(bl):
        yy -= (S(GAP, s) if i else 0) + h
        if n == "pivot":
            break
    h = _drawer_h(rows, s)
    dy = yy - S(4, s) - h
    return (x0, dy, iw, h, d, rows)


def _draw_drawer(context, c, area, rect, s):
    p = P()
    x, y, w, h, d, rows = rect
    # soft shadow, then the card
    for i in range(6):
        k = i + 1
        p.rr(x - k * s, y - (2 + k) * s, w + 2 * k * s, h + k * s, (R_LG + k) * s, (0, 0, 0, 0.09 * (1 - i / 6)))
    _card(x, y, w, h, S(R_LG, s), col("pop"), col("hover_line"))
    c.hit(x, y, w, h, ("a2_nop",), clipped=False)          # clicks in its gaps don't reach the tiles below
    pad = S(8, s)
    top = y + h - pad
    fs = S(FS_SM, s)
    hd = S(DR_HEAD, s)
    p.text(x + pad + S(2, s), base(top - hd, hd, fs), DRAWER_TITLE.get(DRAWER_ALIAS.get(d, d), d.title()), fs,
           col("txt"), bold=True)
    # close
    xs = S(16, s)
    cx_, cy_ = x + w - pad - xs, top - hd
    xh = c.hit(cx_, cy_, xs, xs, ("a2_drawer", d), clipped=False)
    if xh:
        p.rr(cx_, cy_, xs, xs, S(R_SM, s), col("hover"))
        _tip("Close", "Or click its button again", cx_, cy_)
    p._xmark(cx_ + xs / 2, cy_ + xs / 2, 3 * s, col("txt") if xh else col("label"), 1.0 * s)
    ry = top - hd - S(8, s)
    has_lab = any(lab for lab, _k, _i in rows)
    lab_w = S(DR_LAB, s) if has_lab else 0
    rh = S(DR_ROW, s)
    for lab, kind, items in rows:
        ry -= rh
        if lab:
            p.text(x + pad + S(2, s), base(ry, rh, S(FS_XS, s)), lab, S(FS_XS, s), col("muted"), spacing=S(1, s) or 1)
        bx, bw = x + pad + lab_w, w - 2 * pad - lab_w
        if kind == "gap":
            _gap_row(context, c, bx, ry, bw, rh, s)
        elif kind == "seg":
            _text_seg(c, bx, ry, bw, rh, items, s)
        else:
            _text_buttons(c, bx, ry, bw, rh, items, s, toggles=kind == "toggles")
        ry -= S(4, s)


def _item_text_col(it, hov, on_):
    ok = it.get("ok", True)
    if not ok:
        return col("muted")
    if it.get("color"):
        return hx(it["color"])
    return col("txt") if (hov or on_) else col("label")


def _text_buttons(c, x, y, w, h, items, s, toggles=False):
    p = P()
    fs = S(FS_SM, s)
    for it, (bx, bw) in zip(items, split(x, w, len(items), S(4, s))):
        ok = it.get("ok", True)
        on_ = bool(it.get("on"))
        act = it.get("act")
        hov = c.hit(bx, y, bw, h, act, clipped=False) if act is not None else c.over(bx, y, bw, h)
        if on_:                                   # selected: brand
            _card(bx, y, bw, h, S(R_MD, s), p._mix(hx(BRAND), col("pop"), 0.18), hx(BRAND, 0.9))
        elif hov and ok:
            _card(bx, y, bw, h, S(R_MD, s), col("hover"), col("hover_line"))
        else:
            _card(bx, y, bw, h, S(R_MD, s), col("btn"), col("border"))
        tc = col("txt") if on_ and not it.get("color") else _item_text_col(it, hov and ok, on_)
        p.text(bx + bw // 2, base(y, h, fs), _cut(it["label"], fs, bw - S(6, s)), fs, tc, 'C', bold=bool(it.get("color")))
        if hov:
            extra = (act[1], act[2]) if act is not None and act[0] == "op" else None
            _tip(it.get("title", it["label"]), it.get("desc", ""), bx, y, extra)


def _text_seg(c, x, y, w, h, items, s):
    """One of several: a segmented control with a brand pill on the chosen one."""
    p = P()
    fs = S(FS_SM, s)
    _card(x, y, w, h, S(R_MD, s), col("btn"), col("border"))
    cells = split(x, w, len(items))
    ins = S(2, s)
    hovs = []
    for it, (bx, bw) in zip(items, cells):
        act = it.get("act")
        hovs.append(c.hit(bx, y, bw, h, act, clipped=False) if act is not None else False)
    for i in range(1, len(cells)):
        if not (items[i - 1].get("on") or items[i].get("on") or hovs[i - 1] or hovs[i]):
            p.rr(cells[i][0], y + S(6, s), 1, h - 2 * S(6, s), 0, col("border"))
    for it, (bx, bw), hov in zip(items, cells, hovs):
        on_ = bool(it.get("on"))
        if on_:
            _card(bx + ins, y + ins, bw - 2 * ins, h - 2 * ins, S(R_SM, s), p._mix(hx(BRAND), col("btn"), 0.22),
                  hx(BRAND, 0.85))
        elif hov:
            p.rr(bx + ins, y + ins, bw - 2 * ins, h - 2 * ins, S(R_SM, s), col("hover"))
        p.text(bx + bw // 2, base(y, h, fs), _cut(it["label"], fs, bw - S(6, s)), fs,
               col("txt") if (on_ or hov) else col("label"), 'C')
        if hov:
            _tip(it.get("title", it["label"]), it.get("desc", ""), bx, y)


def _gap_row(context, c, x, y, w, h, s):
    """Spread: the gap (drag it) and Put back."""
    p = P()
    ui = context.window_manager.modpro_ui
    fs = S(FS_SM, s)
    rw_ = h
    gw = w - rw_ - S(4, s)
    hov = c.hit(x, y, gw, h, ("gap_drag",), clipped=False)
    dragging = p.state.get("gap_dragging")
    _card(x, y, gw, h, S(R_MD, s), col("hover") if (hov or dragging) else col("btn"),
          hx(BRAND, 0.9) if dragging else (col("hover_line") if hov else col("border")))
    unit = context.scene.unit_settings
    val = bpy.utils.units.to_string(unit.system, 'LENGTH', ui.spread_gap * unit.scale_length, precision=3) \
        if unit.system != 'NONE' else f"{ui.spread_gap:.3f}"
    p.text(x + gw // 2, base(y, h, fs), val, fs, col("txt"), 'C', bold=True)
    p.text(x + S(10, s), base(y, h, fs), "\u2039", fs, col("txt") if hov else col("muted"), 'C')
    p.text(x + gw - S(10, s), base(y, h, fs), "\u203a", fs, col("txt") if hov else col("muted"), 'C')
    if hov and not dragging:
        _tip("Gap", "Drag left / right: the space between the parts (Ctrl: fine, Shift: steps) · double-click: 0", x, y)
    bx = x + gw + S(4, s)
    hov = c.hit(bx, y, rw_, h, ("arrange_reset",), clipped=False)
    _btn(bx, y, rw_, h, S(R_MD, s), hov, s=s)
    cc = col("txt") if hov else col("label")
    cx_, cy_, rad = bx + rw_ / 2, y + h / 2, 5 * s
    arc = [(cx_ + rad * math.cos(t_), cy_ + rad * math.sin(t_)) for t_ in [math.radians(70 + i * 16) for i in range(18)]]
    p._aa_line(arc, cc, 1.5 * s, closed=False)
    ex_, ey_ = arc[0]
    p._aa_line([(ex_ - 3 * s, ey_ + 1.5 * s), (ex_, ey_), (ex_ - 1.1 * s, ey_ - 3 * s)], cc, 1.5 * s, closed=False)
    if hov:
        _tip("Put back", "The parts go back where they were before you aligned or spread them", bx, y)


# ----- favourites ----------------------------------------------------------

def _draw_favs(context, c, x, top, w, s):
    p = P()
    from . import library as L
    favs = L.favourites(context)
    p.state["_has_favs"] = bool(favs)
    fh = S(FAV, s)
    fy = top - fh
    dragging = bool(p.state.get("drag_tool"))
    if dragging:
        p._drop_glow(x, fy, w, fh, s)
    row_hov = c.over(x, fy, w, fh + S(GAP, s))
    r = S(R_MD, s)
    for i, (fx, t) in enumerate(split(x, w, 8, S(4, s))):
        if i < len(favs):
            e = favs[i]
            hov = c.hit(fx, fy, t, fh, ("fav", i), clipped=False)
            _btn(fx, fy, t, fh, r, hov, s=s)
            name = VI.for_tile(e[3], e[1])
            hxc = fav_hex(e[2])
            if not (name and _icon(name, fx + t / 2, fy + fh / 2, S(ICON, s), hx(hxc))):
                if not (e[3] and p.image(e[3], fx + t // 2 - S(8, s), fy + fh // 2 - S(8, s), S(16, s), S(16, s))):
                    p.text(fx + t // 2, base(fy, fh, S(FS_XS, s)), e[1].split()[-1][:4], S(FS_XS, s), col("txt"), 'C',
                           bold=True)
            if dragging and hov:
                p.rr(fx, fy, t, fh, r, hx(BRAND, 0.35))
            if hov and not dragging:
                _tip(e[1], f"{e[2]} · key {i + 1} (pointer over the panel) · right-click: remove · drag to reorder",
                     fx, fy, (e[4], e[5]))
                xr = S(6, s)
                xcx, xcy = fx + t - S(2, s), fy + fh - S(2, s)
                xh = c.hit(xcx - xr, xcy - xr, 2 * xr, 2 * xr, ("fav_del", i), clipped=False)
                _card(xcx - xr, xcy - xr, 2 * xr, 2 * xr, xr, hx("e5484d") if xh else col("inset"),
                      hx("e5484d") if xh else col("hover_line"))
                p._xmark(xcx, xcy, 2.0 * s, (1, 1, 1, 1) if xh else col("label"), 1.1 * s)
                if xh:
                    _tip("Remove from favorites", e[1], fx, fy)
        else:
            hov = c.hit(fx, fy, t, fh, ("favadd", i), clipped=False)
            if hov and dragging:
                _card(fx, fy, t, fh, r, hx(BRAND, 0.3), hx(BRAND, 0.9))
            else:
                _dashed(fx + 0.5, fy + 0.5, t - 1, fh - 1, r, col("label") if hov else col("more_line"), s)
            fs = S(FS_LG, s)
            p.text(fx + t // 2, base(fy, fh, fs), "+", fs, col("txt") if hov else col("muted"), 'C')
            if hov and not dragging:
                _tip("Add a favorite", f"Key {i + 1} · or drag any tool here", fx, fy)
        if row_hov and not dragging:              # the key numbers, only while the pointer is on the row
            p.text(fx + t - S(3, s), fy + S(3, s), str(i + 1), S(FS_XS, s), col("muted"), 'R')
    if row_hov and not dragging:
        p._fav_file_buttons(c, x + w, top + S(2, s), s, size=S(FS_XS, s), pill=True)


# ----- tabs ----------------------------------------------------------------

def _tab_cells(x, w):
    return split(x, w, len(CATS) + 1)


def _draw_tabs(context, c, area, x, top, w, s):
    p = P()
    shown = shown_sections(context, area)
    more = more_sections()
    th = S(TAB_H, s)
    ty = top - th
    cells = _tab_cells(x, w)
    p.rr(x, ty, w, 1, 0, col("border"))
    active = None
    for i, (cat, sec, name) in enumerate(CATS):
        tx, tw_ = cells[i]
        if _tab(context, c, cat, sec, name, tx, ty, tw_, sec in shown, s):
            active = (tx, tw_, sec_hex(sec))
    tx, tw_ = cells[-1]
    any_more = any(k in shown for k in more)
    act_sec = next((k for k in shown if k in more), None)
    hov = c.hit(tx, ty, tw_, th, ("a2_more",), clipped=False)
    cc = hx(sec_hex(act_sec)) if any_more else (col("txt") if hov or more_open(area) else col("muted"))
    _icon("More", tx + tw_ / 2, ty + th - S(8, s) - S(ICON_TAB, s) / 2, S(ICON_TAB, s), cc)
    fs = S(FS_SM, s)
    if any_more or hov:
        p.text(tx + tw_ // 2, ty + S(7, s), "More", fs, col("txt") if any_more else col("muted"), 'C')
    if any_more:
        active = (tx, tw_, sec_hex(act_sec))
    if hov:
        _tip("More sections", ", ".join(p.TAB_NAMES.get(k, SECTIONS[k][1]) for k in more), tx, ty)
    if active:
        _underline(area, active, ty, s, (x, ty, w))


def _underline(area, active, ty, s, row=None):
    """The active tab's 2 px underline; it glides to a newly picked tab over 160 ms (reduced motion: jumps).
    When the tab row itself moved or changed size (dock, scale), it jumps instead of gliding across."""
    p = P()
    tx, tw_, hexv = active
    ins = S(6, s)
    tgt = (tx + ins, tw_ - 2 * ins)
    st = p.state.setdefault("a2_ul", {})
    k = _akey(area)
    cur = st.get(k)
    now = time.time()
    clicked = now - p.state.get("a2_ul_glide", 0.0) < 0.3     # only a tab the user just picked glides
    if cur is None or _reduced_motion() or cur[3] != row or (cur[1] != tgt and not clicked):
        st[k] = (tgt, tgt, now, row)
        pos = tgt
    else:
        frm, to, t0, _r = cur
        if to != tgt:
            f = min(1.0, (now - t0) / TAB_ANIM)
            e = 1 - (1 - f) ** 3
            here = (frm[0] + (to[0] - frm[0]) * e, frm[1] + (to[1] - frm[1]) * e)
            st[k] = (here, tgt, now, row)
            frm, to, t0, _r = st[k]
            try:
                p._anim_redraw(TAB_ANIM + 0.03)
            except Exception:
                pass
        f = min(1.0, (now - t0) / TAB_ANIM)
        e = 1 - (1 - f) ** 3
        pos = (frm[0] + (to[0] - frm[0]) * e, frm[1] + (to[1] - frm[1]) * e)
    p.rr(int(round(pos[0])), ty, int(round(pos[1])), S(2, s), 1, hx(hexv))


def _tab(context, c, cat, sec, name, tx, ty, tw_, active, s):
    p = P()
    th = S(TAB_H, s)
    hov = c.hit(tx, ty, tw_, th, ("tab", sec), clipped=False)
    away = sec in p.state["float"] or sec in p.state["edge"]
    cc = hx(VI.cat_color(cat).lstrip("#"))
    ic = cc if active or away else (col("txt") if hov else col("muted"))
    _icon(cat, tx + tw_ / 2, ty + th - S(8, s) - S(ICON_TAB, s) / 2, S(ICON_TAB, s), ic)
    fs = S(FS_SM, s)
    if active:                                    # the label only under the picked tab (and the hovered one)
        p.text(tx + tw_ // 2, ty + S(7, s), name, fs, col("txt"), 'C')
        url = p.tutorial_url(sec)
        if url:
            bx, by = tx + tw_ - S(10, s), ty + th - S(12, s)
            tsz = S(8, s)
            th_ = c.hit(bx - S(2, s), by - S(2, s), tsz + S(4, s), tsz + S(4, s), ("tutorial", url), clipped=False)
            hud._fill_aa([(bx, by), (bx + tsz, by + tsz / 2), (bx, by + tsz)], hx("f87171", 1.0 if th_ else 0.7))
            if th_:
                _tip("Tutorial", url, bx, by)
    elif hov:
        p.text(tx + tw_ // 2, ty + S(7, s), name, fs, col("muted"), 'C')
    if away and not active:
        d = S(4, s)
        p.rr(tx + (tw_ - d) // 2, ty + S(2, s), d, d, d / 2, cc)
    if hov:
        _tip(SECTIONS[sec][1], "Click: its tools below · Shift+click: add / remove · drag out: float it", tx, ty)
    return active


def _draw_chips(context, c, area, x, top, w, s):
    p = P()
    chips, _h = _chips(context, area, w, s)
    shown = shown_sections(context, area)
    chh = S(CHIP_H, s)
    for sec, name, cx, cy, cw in chips:
        bx, by = x + cx, top - cy - chh
        hov = c.hit(bx, by, cw, chh, ("tab", sec), clipped=False)
        hxs = sec_hex(sec)
        on_ = sec in shown
        if on_:
            _card(bx, by, cw, chh, chh // 2, p._mix(hx(hxs), col("panel"), 0.14), hx(hxs, 0.9))
        else:
            _card(bx, by, cw, chh, chh // 2, col("hover") if hov else col("btn"),
                  col("hover_line") if hov else col("border"))
        isz = S(12, s)
        if not _icon(sec_icon(sec), bx + S(8, s) + isz / 2, by + chh / 2, isz, hx(hxs)):
            p.image("sec_" + sec, bx + S(8, s), by + (chh - isz) // 2, isz, isz, 1.0)
        fs = S(FS_SM, s)
        p.text(bx + S(8, s) + isz + S(4, s), base(by, chh, fs), name, fs, col("txt") if on_ or hov else col("label"))
        if hov:
            _tip(SECTIONS[sec][1], "Click: its tools below · Shift+click: add / remove · drag out: float it", bx, by)


# ----- tool grid -----------------------------------------------------------

def _cols(x, w):
    return split(x, w, COLS)


def _draw_grid(context, c, area, x, top, w, s, clip=None):
    p = P()
    gm = _grid_model(context, area, s)
    shown = gm["shown"]
    cols = _cols(x, w)
    th, rg = S(TILE_H, s), S(ROW_GAP, s)
    yy = top
    area_h = gm["area_h"]
    if not gm["only_lib"]:
        gy = top
        if gm["strip"]:
            _draw_steps(context, c, x, top, w, s)
            gy = top - S(STEPS_H, s) - S(8, s)

        def cell_y(row):
            return gy - (row + 1) * th - row * rg

        for it, ci, row in gm["placed"]:
            ty = cell_y(row)
            if clip is not None and (ty > clip[1] + clip[3] or ty + th < clip[1]):
                continue
            tx = cols[ci][0]
            if it[0] == "units":
                tw_ = cols[ci + it[4] - 1][0] + cols[ci + it[4] - 1][1] - tx
                _units_tile(context, c, it[1], it[2], it[3], tx, ty, tw_, s)
            else:
                _tile(context, c, it[1], it[2], it[3], tx, ty, cols[ci][1], s)
        if gm["more"] is not None:
            ci, row, big, small = gm["more"]
            ty = cell_y(row)
            if clip is None or not (ty > clip[1] + clip[3] or ty + th < clip[1]):
                _more_tile(c, cols[ci][0], ty, cols[ci][1], big, small, len(gm["tiles"]), area, s)
        if not gm["tiles"]:
            _empty_state(context, c, x, top - area_h, w, area_h, shown, s)
        # the tip line: fixed height, one line, the full text in its tooltip
        ny = top - area_h - S(4, s) - S(NOTE_H, s)
        notes = _notes(context, shown)
        if notes:
            n, err = notes[0]
            fs = S(FS_XS, s)
            line = _cut(n, fs, w - S(8, s))
            p.text(x + S(4, s), base(ny, S(NOTE_H, s), fs), line, fs, hx("ff6b6b") if err else col("muted"))
            more_n = " ".join(t for t, _e in notes[1:])
            if (line != n or more_n) and c.over(x, ny, w, S(NOTE_H, s)):
                _tip("Note", n + ((" · " + more_n) if more_n else ""), x, ny)
        yy = ny
    if gm["lib"]:
        yy -= S(8, s) if yy < top else 0
        if clip is None or yy > clip[1]:
            p._draw_library(context, c, x, yy, w, s)


def _empty_state(context, c, x, y, w, h, shown, s):
    p = P()
    fs = S(FS_SM, s)
    if not shown:
        t1, t2, ic = "Pick a tab above", "Shift+click a tab to show more than one", "More"
    else:
        sec = shown[0]
        t1 = "Select a part to use the " + SECTIONS[sec][1].split(",")[0] + " tools"
        t2 = "Click a part in the view (or Ctrl Shift Space to search)"
        ic = sec_icon(sec)
    cy = y + h // 2
    _icon(ic, x + w / 2, cy + S(14, s), S(24, s), col("off_icon"))
    p.text(x + w // 2, cy - S(8, s), t1, fs, col("label"), 'C')
    p.text(x + w // 2, cy - S(22, s), _cut(t2, S(FS_XS, s), w - S(8, s)), S(FS_XS, s), col("muted"), 'C')


def _more_tile(c, tx, ty, cw, big, small, n, area, s):
    p = P()
    cs = S(CELL, s)
    bx, by = tx + (cw - cs) // 2, ty + S(TILE_H, s) - cs
    hov = c.hit(tx, ty, cw, S(TILE_H, s), ("a2_expand",))
    if hov:
        p.rr(bx, by, cs, cs, S(R_LG, s), col("hover"))
    _dashed(bx + 0.5, by + 0.5, cs - 1, cs - 1, S(R_LG, s), col("label") if hov else col("more_line"), s)
    fs = S(FS_MD, s)
    p.text(bx + cs // 2, base(by, cs, fs), big, fs, col("txt") if hov else col("label"), 'C', bold=True)
    fs9 = S(FS_XS, s)
    p.text(tx + cw // 2, ty + S(13, s), small, fs9, col("txt") if hov else col("label"), "C")
    if hov:
        _tip(f"All {n} tools" if small == "More" else "Fewer tools",
             "Show every tool of this tab" if small == "More" else "Back to two rows", tx, ty)


ALWAYS_OK = {"modpro.quad_draw"}       # runs in the 3D view anyway (plane mode without Live)


def _tile(context, c, sec, t, title, tx, ty, colw, s):
    p = P()
    ok = t["enabled"] and (t["idname"] in ALWAYS_OK or p._poll(t["idname"]))
    th = S(TILE_H, s)
    hov = c.hit(tx, ty, colw, th, ("op", t["idname"], t["props"], ok, t["text"], t.get("icon"), sec))
    hxs = sec_hex(sec)
    cs = S(CELL, s)
    bx, by = tx + (colw - cs) // 2, ty + th - cs
    r = S(R_LG, s)
    if hov and ok:                 # hover: 14 % category fill + 1 px category stroke
        _card(bx, by, cs, cs, r, p._mix(hx(hxs), col("panel"), 0.14), hx(hxs, 0.95))
    else:                          # at rest: flat, no border, a 1 px top highlight
        p.rr(bx, by, cs, cs, r, col("btn"))
        p.rr(bx + r, by + cs - 1, cs - 2 * r, 1, 0, (1, 1, 1, 10 / 255))
    name = VI.for_tile(t.get("icon"), t["text"]) or (sec_icon(sec) if VI.has(sec_icon(sec)) else None)
    cc = hx(hxs) if ok else col("off_icon")
    if not (name and _icon(name, bx + cs / 2, by + cs / 2, S(ICON, s), cc)):
        isz = S(18, s)
        p.image(t["icon"] or ("sec_" + sec), bx + (cs - isz) // 2, by + (cs - isz) // 2, isz, isz, 1.0 if ok else 0.45)
    # names keep 1 px from the column's edges; one unbreakable word may use the whole column (+1 px each side)
    lines, fs = _label_lines(t["text"], colw - S(2, s), s, colw + S(2, s))
    lc = (col("txt") if hov else col("label")) if ok else col("off")
    for i, ln in enumerate(lines):
        p.text(tx + colw // 2, ty + S(13, s) - i * S(11, s), ln, fs, lc, 'C')
    if hov:
        _head, hint_all = p.split_title(title)
        desc = p._op_desc(t["idname"]) or t.get("desc") or ""
        why = hint_all or p._why_not(context, t["idname"])
        _tip(t["text"], desc if ok else "Not available now: " + why, tx, ty, (t["idname"], t["props"]))


def _units_tile(context, c, sec, tiles, title, tx, ty, w, s):
    """m / cm / mm as one segmented control (three columns wide)."""
    p = P()
    cs = S(CELL, s)
    th = S(TILE_H, s)
    ins = S(5, s)
    x0, w0 = tx + ins, w - 2 * ins
    by = ty + th - cs
    _card(x0, by, w0, cs, S(R_LG, s), col("btn"), col("border"))
    cells = split(x0, w0, len(tiles))
    hxs = sec_hex(sec)
    fs = S(FS_MD, s)
    i2 = S(3, s)
    for t, (bx, bw) in zip(tiles, cells):
        ok = t["enabled"] and p._poll(t["idname"])
        hov = c.hit(bx, by, bw, cs, ("op", t["idname"], t["props"], ok, t["text"], t.get("icon"), sec))
        on_ = bool(t.get("depress"))
        if on_:
            _card(bx + i2, by + i2, bw - 2 * i2, cs - 2 * i2, S(R_MD, s), p._mix(hx(hxs), col("btn"), 0.18), hx(hxs, 0.9))
        elif hov and ok:
            p.rr(bx + i2, by + i2, bw - 2 * i2, cs - 2 * i2, S(R_MD, s), col("hover"))
        lab = UNIT_TILES.get(t.get("icon"), t["text"])
        p.text(bx + bw // 2, base(by, cs, fs), lab, fs, col("txt") if (on_ or hov) else col("label"), 'C', bold=on_)
        if hov:
            _tip(f"Real scale: {lab}", p._op_desc(t["idname"]) or "Work in real units", bx, by, (t["idname"], t["props"]))
    p.text(tx + w // 2, ty + S(13, s), "Real scale", S(FS_XS, s), col("label"), 'C')


def _draw_steps(context, c, x, top, w, s):
    """Retopo, first run: 1 Select the sculpt › 2 Make Live (optional, dashed) › 3 Quad Draw. Steps 2 and 3 run
    their tool; done steps get a brand check."""
    p = P()
    h = S(STEPS_H, s)
    y = top - h
    _card(x, y, w, h, S(R_LG, s), col("inset"), col("border"))
    ob = context.active_object
    try:
        from . import live as LV
        lv = LV.live_object(context)
    except Exception:
        lv = None
    done = [ob is not None and ob.type == 'MESH', lv is not None, False]
    steps = (("Select", None, "Select the sculpt", "Click the sculpt or scan you want to retopologise"),
             ("Make Live", ("op", "modpro.make_live", {}, True, "Make Live", "magnet", "steps"), "Make Live (optional)",
              "New quads stick to the sculpt · skip it: Quad Draw draws on a plane through the 3D cursor"),
             ("Quad Draw", ("op", "modpro.quad_draw", {}, True, "Quad Draw", "quad_draw", "steps"), "Quad Draw",
              "Click dots, Shift: quads · Tab+drag: strip · works with or without Live"))
    cur = 0 if not done[0] else 2
    fs, d = S(FS_SM, s), S(16, s)
    sep = S(16, s)
    widths = [d + S(4, s) + int(math.ceil(p.tw(t[0], fs))) for t in steps]
    room = w - S(8, s) - S(28, s)
    gapw = max(S(4, s), (room - sum(widths)) // 2)
    cx = x + S(8, s)
    for i, ((lab, act, title, desc), sw) in enumerate(zip(steps, widths)):
        hov = c.hit(cx - S(4, s), y + S(4, s), sw + S(8, s), h - S(8, s), act, clipped=False) if act else False
        if hov:
            p.rr(cx - S(4, s), y + S(4, s), sw + S(8, s), h - S(8, s), S(R_MD, s), col("hover"))
        dy = y + (h - d) // 2
        if done[i]:
            p.rr(cx, dy, d, d, d / 2, hx(BRAND))
            p.text(cx + d // 2, base(dy, d, S(FS_XS, s)), "\u2713", S(FS_XS, s), (1, 1, 1, 1), 'C', bold=True)
        elif i == 1:                                  # optional: a dashed ring
            _dashed(cx + 0.5, dy + 0.5, d - 1, d - 1, d / 2, col("label"), s * 0.8)
            p.text(cx + d // 2, base(dy, d, S(FS_XS, s)), "2", S(FS_XS, s), col("label"), 'C', bold=True)
        else:
            on_ = i == cur
            _card(cx, dy, d, d, d // 2, p._mix(hx(BRAND), col("inset"), 0.25) if on_ else col("btn"),
                  hx(BRAND) if on_ else col("hover_line"))
            p.text(cx + d // 2, base(dy, d, S(FS_XS, s)), str(i + 1), S(FS_XS, s), col("txt") if on_ else col("muted"),
                   'C', bold=True)
        p.text(cx + d + S(4, s), base(y, h, fs), lab, fs, col("txt") if (hov or i == cur) else col("label"))
        if hov or (not act and c.over(cx, y, sw, h)):
            _tip(title, desc, cx, y, (act[1], act[2]) if act else None)
        cx += sw
        if i < 2:
            p.text(cx + gapw // 2, base(y, h, fs), "\u203a", fs, col("muted"), 'C')
            cx += gapw
    xs2 = S(16, s)
    xx, xy = x + w - S(6, s) - xs2, y + (h - xs2) // 2
    xh = c.hit(xx, xy, xs2, xs2, ("a2_steps_off",), clipped=False)
    if xh:
        p.rr(xx, xy, xs2, xs2, S(R_SM, s), col("hover"))
        _tip("Hide the steps", "The Retopo tools stay below", xx, xy)
    p._xmark(xx + xs2 / 2, xy + xs2 / 2, 3 * s, col("txt") if xh else col("muted"), 1.0 * s)


def _draw_grid_scrolled(context, c, area, region, key, x, top, w, full_h, view_h, s):
    p = P()
    clip = (x - S(2, s), top - view_h, w + S(4, s), view_h)
    max_scroll = max(0, full_h - view_h)
    scroll = int(round(min(p.state["scroll"].get(key, 0.0), max_scroll)))
    p.state["scroll"][key] = scroll
    if view_h <= 1:
        return (clip, max_scroll)
    keep = c.clip
    c.clip = clip
    gpu.state.scissor_test_set(True)
    gpu.state.scissor_set(int(clip[0]), int(clip[1]), max(1, int(clip[2])), max(1, int(clip[3])))
    try:
        _draw_grid(context, c, area, x, top + scroll, w, s, clip=clip)
    finally:
        gpu.state.scissor_test_set(False)
        c.clip = keep
    if max_scroll > 0:
        frac = view_h / full_h
        bh = max(S(20, s), int(view_h * frac))
        pos = min(scroll / max_scroll, 1.0) if max_scroll else 0.0
        p.rr(x + w + S(2, s), int(clip[1] + (view_h - bh) * (1 - pos)), S(3, s), bh, 1.5 * s, (1, 1, 1, 0.18))
    return (clip, max_scroll)


# ----- the rest ------------------------------------------------------------

def _draw_hud_off(c, x, top, w, s):
    p = P()
    h = S(28, s)
    hov = c.hit(x, top - h, w, h, ("hud_on",), clipped=False)
    _card(x, top - h, w, h, S(R_LG, s), p._mix(hx(BRAND), col("panel"), 0.16 if hov else 0.10), hx(BRAND, 0.6))
    fs = S(FS_SM, s)
    p.text(x + S(12, s), base(top - h, h, fs), "Balloons are hidden", fs, col("txt"), bold=True)
    p.text(x + w - S(12, s), base(top - h, h, fs), "Show them", fs, col("txt") if hov else hx(BRAND2), 'R')
    if hov:
        _tip("Show the balloons", "The boxes with the parameters (size, segments…) of what you just made", x, top - h)


def _hist_summary(context):
    p = P()
    o = p._hist_obj(context)
    if o is None:
        return [], "select a part"
    if o.type == 'CURVE':
        rows = p._curve_rows(o)
        return [False] * min(len(rows), 3) + ([True] if rows else []), o.name
    h = o.modpro_hist
    n = len(h.steps)
    mods = p._hist_mods(o)
    selm = p._sel_mod(o)
    if selm is not None:
        label = selm.name
    elif 0 <= h.active < n:
        label = h.steps[h.active].name
    elif n:                                  # steps but none picked (after undo, copy or a rebuild)
        label = h.steps[n - 1].name if n == 1 else f"{n} steps · {h.steps[n - 1].name}"
    elif mods:
        label = mods[-1].name
    else:
        label = "no steps yet"
    total = n + len(mods)
    dots = [False] * min(max(total - 1, 0), 3) + ([True] if total else [])
    return dots, label


def _draw_hist(context, c, x, top, w, s):
    p = P()
    o = p._hist_obj(context)
    if hist_open() and o is not None:
        n0 = len(c.hits)
        keep = p.state.get("hist_open", True)
        p.state["hist_open"] = True
        try:
            p._draw_history(context, c, x, top, w, s)
        finally:
            p.state["hist_open"] = keep
        for i in range(n0, len(c.hits)):
            hx_, hy, hw, hh, act = c.hits[i]
            if act == ("hist_toggle",):
                c.hits[i] = (hx_, hy, hw, hh, ("a2_hist",))
        return
    hh = S(HIST_H, s)
    by = top - hh
    hov = c.hit(x, by, w, hh, ("a2_hist",), clipped=False)
    _card(x, by, w, hh, S(R_LG, s), col("hover") if hov else col("inset"), col("hover_line") if hov else col("border"))
    _icon("History", x + S(16, s), by + hh / 2, S(ICON_SM, s), hx(BRAND2))
    fs = S(FS_MD, s)
    p.text(x + S(30, s), base(by, hh, fs), "History", fs, col("txt"), bold=True)
    dots, label = _hist_summary(context)
    fs10 = S(FS_SM, s)
    s_label = _cut(label, fs10, S(100, s))
    lx = x + w - S(12, s)
    p.text(lx, base(by, hh, fs10), s_label, fs10, col("label"), 'R')
    dx = lx - int(math.ceil(p.tw(s_label, fs10))) - S(8, s)
    for active in reversed(dots):
        d = S(8 if active else 6, s)
        p.rr(dx - d, by + (hh - d) // 2, d, d, d / 2, hx(BRAND2) if active else col("dot"))
        dx -= d + S(4, s)
    if hov:
        _tip("History", "Click: open the steps of this part · every Mako edit becomes a step you can change later"
             if o is not None else "Select a part to see its steps", x, by)
