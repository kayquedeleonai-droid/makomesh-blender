"""A2 · Graphite: the compact Mako panel (the approved design).

A small charcoal box (264 px at UI scale 1) whose height hugs its content instead of running to the bottom of
the viewport. Top to bottom: header (logo, name, Search / Update / Settings / Dock / Collapse), the Pivot box with
two rows of icon buttons (Origin, Cursor, Mirror X Y Z, Apply L R S · Wire, Solid, X-Ray, Flatten, Local, Gizmo,
Align, History) whose options open in a drawer under them, the favourites 1-8, six category tabs (Create, Curves,
Deform, Cuts, Measure, Retopo) plus More for every other section, a grid of 6 × at most 2 tool tiles (the rest
behind "+N"), and a one-line History bar.

Everything clicks through the same actions as the classic panel (panel.do_action), so behaviour is shared; this
module only lays the panel out and draws it. Drawn with vector icons (vicons) where the design has one."""

import math
import time
from contextlib import contextmanager

import bpy
import gpu

from . import hud
from . import vicons as VI
from .icons import SECTIONS

W = 264                 # box width (design px)
M = 8                   # inner margin of the blocks
GAP = 8                 # space between blocks
HEAD = 26
PV_BTN = 28             # pivot button height
PV_PAD = 7
PV_GAP = 4
DR_ROW = 26             # drawer row height (the classic rows)
DR_LAB = 44             # drawer row label column
FAV_H = 30
TAB_H = 42
MORE_TAB_W = 30
COLS = 6
CELL = 34               # tool tile icon box
LABEL_H = 20             # up to two lines of name under the icon
TILE_H = CELL + 3 + LABEL_H  # icon box, gap, label
ROW_GAP = 8
LIMIT = 12              # tiles shown before "+N"
CHIP_H = 22
HIST_H = 28

# the six category tabs: (design key, section, name)
CATS = (("create", "criar", "Create"), ("curves", "curvas", "Curves"), ("deform", "deformar", "Deform"),
        ("cuts", "cortes", "Cuts"), ("measure", "medida", "Measure"), ("retopo", "retopo", "Retopo"))
CAT_OF_SEC = {sec: key for key, sec, _n in CATS}
CAT_NAME = {sec: name for _k, sec, name in CATS}
DEFAULT_SEC = "criar"

# graphite palette (A2-grafite.dc.html)
GRAPHITE = {"top": "26272b", "bot": "1e1f22", "border": "3a3c41", "inset": "2a2c30", "btn": "303237", "btn_line": "43464c",
     "btn_hi": "3a3c42", "btn_line_hi": "5a5e66", "txt": "ececee", "muted": "9ea4ad", "tab": "8a909a",
     "label": "a4aab3", "dim": "8d939d", "off": "6b7079", "more_line": "4a4e56", "dot": "4b5059", "amber": "f5a524",
     "logo": "3b82f6", "chip": "3d4046"}
# black: the same layout in near-black, like the classic panel (the default)
BLACK = dict(GRAPHITE, dim="80868f", top="0e0f11", bot="08090a", border="212328", inset="111214", btn="16171a", btn_line="25272c",
             btn_hi="1f2125", btn_line_hi="40444b", more_line="34373e", chip="1f2125")
G = dict(BLACK)


def _tone():
    """Points G at the tone picked in Display (Black or Graphite)."""
    try:
        t = bpy.context.window_manager.modpro_ui.panel_tone
    except Exception:
        t = 'BLACK'
    G.update(GRAPHITE if t == 'GRAPHITE' else BLACK)

# pivot buttons: (icon, tooltip, accent hex, letter)
AXIS_HEX = {"X": "f05252", "Y": "7bc043", "Z": "4f8ff7"}
VIEW_HEX = "22d3ee"
TOOL_HEX = "f5a524"

# a drawer under the Pivot rows: which classic rows it shows (Edit Mode variants where they differ)
DRAWERS = {
    "origin": ("ORIGIN",), "cursor": ("CURSOR",), "mirror": ("MIRROR", "AROUND"), "apply": ("APPLY",),
    "view": ("A2VIEW", "SELECT"), "flatten": ("FLATTEN",), "local": ("LOCAL",), "gizmo": ("GIZMO",),
    "align": ("ALIGN", "SPREAD"),
}
DRAWERS_EDIT = {"align": ("FLATTEN", "LOCAL")}
EDIT_ONLY = {"flatten", "local"}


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


@contextmanager
def graphite():
    """The classic drawing helpers read the panel's palette globals: while A2 draws, they are graphite."""
    p = P()
    _tone()
    names = ("PANEL", "CARD", "CARD2", "LINE", "TXT", "MUTED", "DIM", "HOVER", "CARD_HI", "LINE_HI", "CHIP")
    saved = {n: getattr(p, n) for n in names}
    h = p.hexc
    p.PANEL, p.CARD, p.CARD2, p.LINE = h(G["top"], 0.97), h(G["btn"]), h(G["inset"]), h(G["btn_line"])
    p.TXT, p.MUTED, p.DIM = h(G["txt"]), h(G["muted"]), h(G["dim"])
    p.HOVER, p.CARD_HI, p.LINE_HI, p.CHIP = h(G["btn_hi"]), h(G["btn_hi"]), h(G["btn_line_hi"]), h(G["chip"])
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

def _akey(area):
    return P()._akey(area)


def drawer(area):
    return P().state.setdefault("a2_drawer", {}).get(_akey(area))


def set_drawer(area, name):
    d = P().state.setdefault("a2_drawer", {})
    k = _akey(area)
    d[k] = None if d.get(k) == name else name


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
    d = st.setdefault("a2_more", {})
    k = _akey(area)
    d[k] = not d.get(k)
    away = lambda sec: sec in st["float"] or sec in st["edge"]       # floating / on an edge: not in the grid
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
    """A tab or chip was clicked: categories close More, More sections keep it open (and are remembered)."""
    st = P().state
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
    """What the A2 state adds to the panel's redraw signature."""
    return (drawer(area), expanded(area), more_open(area), hist_open())


def more_sections():
    """Every section the six tabs don't cover, in the user's section order: they live behind More."""
    return [k for k, _v in P().section_order() if k not in CAT_OF_SEC]


def tab_sections():
    """All sections reachable from A2 (the six tabs + More): every visible section exactly once."""
    return [sec for _k, sec, _n in CATS] + more_sections()


def shown_sections(context, area):
    """The sections whose tools fill the grid in this viewport (Create when none is picked)."""
    p = P()
    opn = p._open_set(context, area=area)
    shown = [k for k, _v in p.section_order() if k in opn and k not in p.state["float"] and k not in p.state["edge"]]
    if not shown and not opn:
        shown = [DEFAULT_SEC] if DEFAULT_SEC not in p.state["float"] and DEFAULT_SEC not in p.state["edge"] else []
    return shown


def sec_icon(sec):
    """The vector glyph of a section (its tab's category icon, else its 'sec_' glyph)."""
    return CAT_OF_SEC.get(sec) or "sec_" + sec


def sec_hex(sec):
    cat = CAT_OF_SEC.get(sec)
    if cat:
        return VI.cat_color(cat).lstrip("#")
    return VI.saturate(P().SEC_HEX.get(sec, "9ea4ad")).lstrip("#")


def fav_hex(sec_title):
    """A favourite's colour, from the section name the search registry gives it."""
    t = (sec_title or "").split("·")[0].strip().lower()
    for _k, sec, name in CATS:
        if t == name.lower():
            return sec_hex(sec)
    for sec, (_n, title, _c) in SECTIONS.items():
        if t == title.lower() or (t and title.lower().startswith(t)):
            return sec_hex(sec)
    return G["muted"]


# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------

def _drawer_rows(context, area):
    d = drawer(area)
    if not d:
        return ()
    edit = context.mode == 'EDIT_MESH'
    if edit and d in DRAWERS_EDIT:
        return DRAWERS_EDIT[d]
    if d in EDIT_ONLY and not edit:
        return ()
    return DRAWERS.get(d, ())


CAPTION_H = 13              # the line under the Pivot buttons: group names, or what the hovered one does
CAPTION_IDLE = "Point at a button: its name and job show here"
JOB = {"Origin": "move the origin · center, base, selection…", "Cursor": "move the 3D cursor · center, selection…",
       "Mirror X": "mirror across X · right-click: options", "Mirror Y": "mirror across Y · right-click: options",
       "Mirror Z": "mirror across Z · right-click: options", "Apply Location": "bake the position in",
       "Apply Rotation": "bake the rotation in", "Apply Scale": "bake the scale in (1, 1, 1)",
       "Wire": "wireframe view", "Solid": "solid view", "X-Ray": "see and select through (Alt+Z)",
       "Flatten": "press points flat · Edit Mode", "Local": "flatten on the part's own axes · Edit Mode",
       "Gizmo": "gizmo axes · fit, normal, local, global", "Align": "line parts up or space them evenly",
       "History": "every edit on this part, editable later"}


def _pivot_h(context, area, s):
    h = 2 * PV_PAD + 2 * PV_BTN + 5 + CAPTION_H
    n = len(_drawer_rows(context, area))
    if n:
        h += 7 + n * DR_ROW + (n - 1) * 4
    return (h + 2) * s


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


def _notes(context, shown):
    p = P()
    out = []
    for sec in shown:
        if sec == "biblioteca":
            continue
        rec = p._cache_rec(context, sec)
        if not rec["ready"]:
            out.append(("Select a part to use the " + SECTIONS[sec][1] + " tools", False))
        else:
            out += rec["notes"]
    return out


def _note_lines(notes, iw, s):
    """One line per note (the whole text shows as a tooltip): the box stays compact."""
    p = P()
    return [(p.wrap(n, 8.5 * s, iw - 8 * s, 1)[0], err, n) for n, err in notes]


def _grid_rows(n_tiles, area):
    if n_tiles == 0:
        return 0
    if n_tiles > LIMIT and not expanded(area):
        return 2
    return (n_tiles + (1 if n_tiles > LIMIT else 0) + COLS - 1) // COLS


def _chips(context, area, iw, s):
    """[(sec, x, y, w)] of the More chips, relative to the chips block's top-left; and the block height."""
    p = P()
    secs = more_sections()
    shown = shown_sections(context, area)
    if not more_open(area) and not any(k in secs for k in shown):
        return [], 0
    if any(k in CAT_OF_SEC for k in shown) and not any(k in secs for k in shown):
        return [], 0                                 # a category is picked: no chips under the tabs
    out, cx, cy = [], 0.0, 0.0
    for sec in secs:
        name = p.TAB_NAMES.get(sec, SECTIONS[sec][1])
        w = 6 * s + 12 * s + 5 * s + p.tw(name, 8.5 * s) + 8 * s
        if cx > 0 and cx + w > iw:
            cx, cy = 0.0, cy + CHIP_H * s + 4 * s
        out.append((sec, name, cx, cy, w))
        cx += w + 4 * s
    return out, cy + CHIP_H * s


def blocks(context, area, s, avail=None):
    """The panel's blocks top to bottom: [(name, height)], heights in pixels. The grid may be squeezed (it scrolls)
    when the region is too short for everything."""
    p = P()
    ui = context.window_manager.modpro_ui
    iw = (W - 2 * M) * s
    out = [("head", (10 + HEAD) * s)]
    if ui.pivot_bar:
        out.append(("pivot", _pivot_h(context, area, s)))
    if p._minimised(area):
        return out
    if context.active_object is not None and not ui.hud_enabled:
        out.append(("hud_off", 26 * s))
    out.append(("favs", FAV_H * s))
    out.append(("tabs", (TAB_H + 1) * s))
    _c, ch = _chips(context, area, iw, s)
    if ch:
        out.append(("chips", ch))
    shown = shown_sections(context, area)
    grid = 0.0
    rows = _grid_rows(len(_tiles(context, shown)), area)
    if rows:
        grid += rows * TILE_H * s + (rows - 1) * ROW_GAP * s
    nl = _note_lines(_notes(context, shown), iw, s)
    if nl:
        grid += (6 * s if rows else 0) + len(nl) * 13 * s
    if "biblioteca" in shown:
        grid += (8 * s if grid else 0) + p._library_height(context, iw, s)
    if not shown:
        grid += 34 * s
    out.append(("grid", grid))
    if p.live_settings(context.active_object) is not None:
        out.append(("live", p._live_height(context, s)))
    out.append(("hist", _hist_h(context, iw, s)))
    return out


def _hist_h(context, iw, s):
    p = P()
    if not hist_open() or p._hist_obj(context) is None:
        return HIST_H * s
    keep = p.state.get("hist_open", True)
    p.state["hist_open"] = True
    try:
        return 40 * s + p._history_height(context, iw, s)
    finally:
        p.state["hist_open"] = keep


class _Ctx:
    """A context that may be partial (the placement code is also asked with just the window and the area): what it
    lacks comes from bpy.context."""

    def __init__(self, c):
        object.__setattr__(self, "_c", c)

    def __getattr__(self, k):
        try:
            return getattr(self._c, k)
        except AttributeError:
            return getattr(bpy.context, k)


def _full(context):
    return context if hasattr(context, "mode") and hasattr(context, "active_object") else _Ctx(context)


def content_height(context, area, s):
    bl = blocks(_full(context), area, s)
    return sum(h for _n, h in bl) + GAP * s * (len(bl) - 1) + M * s


def min_height(context, area, s):
    """Header and Pivot only (Minimise)."""
    bl = [b for b in blocks(_full(context), area, s) if b[0] in ("head", "pivot")]
    return sum(h for _n, h in bl) + GAP * s * (len(bl) - 1) + M * s


# ---------------------------------------------------------------------------
# primitives
# ---------------------------------------------------------------------------

_grad_cache = {}


def _rr_grad(x, y, w, h, r, c_top, c_bot):
    """Antialiased rounded rectangle with a vertical gradient (the box's charcoal relief)."""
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
    """A dashed rounded outline (the "+N" tile)."""
    pts = hud._g2_outline(x, y, w, h, r)
    pts = pts + [pts[0]]
    dash, gap_ = 3 * s, 2.5 * s
    segs, on_, left = [], True, dash
    for i in range(len(pts) - 1):
        (ax, ay), (bx, by) = pts[i], pts[i + 1]
        L = math.hypot(bx - ax, by - ay)
        t = 0.0
        while L > 1e-6 and t < L:
            step = min(left, L - t)
            if on_:
                segs.append(((ax + (bx - ax) * t / L, ay + (by - ay) * t / L),
                             (ax + (bx - ax) * (t + step) / L, ay + (by - ay) * (t + step) / L)))
            t += step
            left -= step
            if left <= 1e-6:
                on_ = not on_
                left = dash if on_ else gap_
    if segs:
        P()._lines(segs, c, max(1.0, s))


def _btn(x, y, w, h, r, hov, on_=False, accent=None, s=1.0):
    p = P()
    if on_ and accent:            # the design's c+2e fill and c+b3 border, over the inset (opaque: no see-through)
        a, under = p.hexc(accent), col("inset")
        p.card(x, y, w, h, r, p._mix(a, under, 0.18), p._mix(a, under, 0.70), max(1.0, s))
        return
    p.card(x, y, w, h, r, col("btn_hi") if hov else col("btn"), col("btn_line_hi") if hov else col("btn_line"),
           max(1.0, s))


def _icon(name, cx, cy, size, c):
    """A vector icon centred on (cx, cy)."""
    return VI.draw(name, cx - size / 2, cy - size / 2, size, c)


def _tip(title, desc, x, y, extra=None):
    st = P().state
    st["tip"] = (title, desc, x, y) + ((extra,) if extra is not None else ())
    st["tip_fast"] = True


# ---------------------------------------------------------------------------
# draw
# ---------------------------------------------------------------------------

def draw(context, region, area, c, box, key, s, tip=True):
    with graphite():
        return _draw(context, region, area, c, box, key, s, tip)


def _draw(context, region, area, c, box, key, s, tip):
    p = P()
    x, y, w, h = box
    top = y + h
    # shadow, body (charcoal gradient), border, soft highlight along the top
    for i in range(7):
        k = i + 1
        p.rr(x - k * 1.2 * s, y - (3 + k * 1.6) * s, w + k * 2.4 * s, h + k * 1.6 * s, (12 + k * 1.5) * s,
             (0, 0, 0, 0.075 * (1 - i / 7)))
    p.rr(x, y, w, h, 12 * s, col("border"))
    _rr_grad(x + 1, y + 1, w - 2, h - 2, 11 * s, col("top", 0.97), col("bot", 0.97))
    p.rr(x + 12 * s, top - 2.2 * s, w - 24 * s, 1.0 * s, 0.5 * s, (1, 1, 1, 0.07))

    bl = blocks(context, area, s)
    total = sum(hh for _n, hh in bl) + GAP * s * (len(bl) - 1) + M * s
    over = max(0.0, total - h)              # the region is too short: the grid gives up its height and scrolls
    # still too tall once the grid is gone (an open History card, a drawer, a tiny view): what is left is cut at
    # the box's edge instead of spilling out under it
    spill = over - sum(hh for n_, hh in bl if n_ == "grid") > 0.5
    x0, iw = x + M * s, w - 2 * M * s
    yy = top
    scroll_info = None
    n_hits0 = len(c.hits)
    for i, (name, bh) in enumerate(bl):
        if i:
            yy -= GAP * s
        if name == "grid" and over > 0:
            view = max(0.0, bh - over)
            scroll_info = _draw_grid_scrolled(context, c, area, region, key, x0, yy, iw, bh, view, s)
            yy -= view
            continue
        if spill:
            if yy <= y:                     # wholly below the box: not drawn, nothing to click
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
    if spill:                               # click targets end at the box too
        kept = []
        for hx, hy, hw, hh_, act in c.hits[n_hits0:]:
            x1, y1 = max(hx, x), max(hy, y)
            x2, y2 = min(hx + hw, x + w), min(hy + hh_, y + h)
            if x2 > x1 and y2 > y1:
                kept.append((x1, y1, x2 - x1, y2 - y1, act))
        c.hits[n_hits0:] = kept
    # toast, in the viewport where it happened
    msg = p._toast_for(p._drawing_area)
    if msg:
        tw_ = min(p.tw(msg, 9.5 * s) + 24 * s, w - 2 * M * s)
        msg = _cut(msg, 9.5 * s, tw_ - 16 * s)
        tx_ = x + (w - tw_) / 2
        if y - 30 * s > 4 * s:                       # under the box
            ty_ = y - 30 * s
        else:                                        # the box reaches the bottom: beside it, at its bottom, so it
            ty_ = y + 8 * s                          # never covers the History bar or runs into the view's header
            tx_ = x - tw_ - 8 * s if x - tw_ - 8 * s > 4 * s or x + w + 8 * s + tw_ > region.width else x + w + 8 * s
            tx_ = max(4 * s, tx_)
        p.card(tx_, ty_, tw_, 24 * s, 8 * s, p.hexc("0b1f25", 0.97), p.hexc("4fd8ff", 0.85))
        p.text(tx_ + tw_ / 2, ty_ + 8 * s, msg, 9.5 * s, p.TXT, 'C')
    floats = p._draw_detached(context, c, region, s, box)
    p._layout_store(key, region, box, c, scroll_info)
    p._layout[key]["floats"] = floats
    if tip:
        p._draw_tip(c, x, s)
        p._draw_ghost(s)
    return p._layout.get(key)


def _draw_head(context, c, area, x, top, w, s):
    p = P()
    from . import support as SUP
    by = top - 10 * s - HEAD * s
    c.hit(x, by - 4 * s, w, top - (by - 4 * s), ("panel_head",), clipped=False)     # drag the panel by its header
    lx, ly = x + 10 * s, by + 2 * s
    hov = c.hit(lx, ly, 22 * s, 22 * s, ("min",), clipped=False)
    if not p.image("mako_badge", lx - 2 * s, ly - 2 * s, 26 * s, 26 * s, 0.85 if hov else 1.0):   # the shark logo
        p.rr(lx, ly, 22 * s, 22 * s, 6 * s, p.hexc("5b9bff") if hov else col("logo"))
        p.text(lx + 11 * s, ly + 7 * s, "M", 12 * s, (1, 1, 1, 1), 'C', bold=True)
    if hov:
        _tip("Minimise" if not p._minimised(area) else "Show everything",
             "Keep only the header and the Pivot buttons" if not p._minimised(area) else "Bring the tools back", lx, ly)
    upd_state = p._update_card_state()
    # buttons, right to left: Collapse, Dock, Settings, Update, Search
    bw, gap = 24 * s, 4 * s
    bx = x + w - 10 * s - bw
    dock_ = p._dock_of(area)
    docked = dock_ in {'RIGHT', 'LEFT'}
    from . import support as SUP_
    upd_name = ("Update to " + SUP_.update.get("version", "")) if SUP_.update.get("state") == "available" else \
        ("Updating…" if SUP_.busy() else "Check updates")
    hov_name = None
    for act, icon, title, desc, short in ((("collapse",), "Collapse", "Tuck the panel away",
                                           "A small tab stays on the edge · sections you took out stay", "Tuck away"),
                                          (("dock",), "Float" if docked else "Dock",
                                           "Float" if docked else "Dock right",
                                           "Let the panel float where you drag it" if docked else
                                           "Fix the panel to the top right corner", "Float" if docked else "Dock right"),
                                          (("gear",), "Settings", "Preferences", "Mako add-on preferences", "Preferences"),
                                          (("upd_btn",), "Update", None, None, upd_name),
                                          (("search",), "Search", "Search tools",
                                           "Find any Mako tool by name (Ctrl Shift Space)", "Search tools")):
        hov = c.hit(bx, by + 1 * s, bw, bw, act, clipped=False)
        if hov:
            hov_name = short
        if act[0] == "upd_btn":
            _draw_update_btn(c, bx, by + 1 * s, bw, hov, s)
        else:
            _btn(bx, by + 1 * s, bw, bw, 7 * s, hov, s=s)
            ic_c = col("txt") if hov else col("muted")
            if act[0] == "collapse":        # chevrons pointing at the edge the panel tucks into
                _chevrons(bx + bw / 2, by + 1 * s + bw / 2, 3.2 * s, ic_c, -1 if dock_ == 'LEFT' else 1, s)
            else:
                _icon(icon, bx + bw / 2, by + 1 * s + bw / 2, 13 * s, ic_c)
            if hov:
                _tip(title, desc, bx, by)
        bx -= bw + gap
    # the title spot: the hovered button's name (the header buttons say what they do), else the name / update
    tx_, room = lx + 30 * s, (bx + bw + gap) - (lx + 30 * s) - 6 * s
    if hov_name:
        p.text(tx_, by + 9 * s, _cut(hov_name, 10.5 * s, room), 10.5 * s, col("txt"), bold=True)
    elif upd_state is None:
        p.text(tx_, by + 9 * s, _cut("Mako Mod", 13 * s, room), 13 * s, col("txt"), bold=True)
    else:
        _update_text(tx_, by + 9 * s, room, s, upd_state)
    if upd_state is not None:
        p._draw_fin_line(x + 12 * s, x + w - 12 * s, by - 4 * s, s, upd_state, fin_h=6 * s)
    if SUP.update.pop("announce", False):       # the user asked: say what the check found
        p.toast(f"Mako {SUP.update['version']} is available" if SUP.update["state"] == "available"
                else f"Mako is up to date ({p._version()})")


def _update_text(tx, ty, room, s, st):
    """The update state in the title spot, short enough to never run under the header buttons (the version and the
    details are in the Update button's tooltip)."""
    p = P()
    from . import support as SUP
    cyan = p.hexc("4fd8ff")
    if st == "done":
        lab, val = "Updated", "\u2713"
    elif st == "installing":
        lab, val = "Installing…", ""
    else:
        lab, val = "Updating", f"{int(SUP.update.get('progress', 0) * 100)}%"
    size = 10.5 * s
    while size > 8.5 * s and p.tw(lab, size) + (p.tw(val, size) + 4 * s if val else 0) > room:
        size -= 0.5 * s
    lw = p.tw(lab, size)
    vw = p.tw(val, size) + 4 * s if val else 0
    p.text(tx, ty, _cut(lab, size, room - vw), size, col("txt"), bold=True)
    if val and lw + vw <= room:
        p.text(tx + lw + 4 * s, ty, val, size, cyan, bold=True)


def _chevrons(cx, cy, d, c_, dirx, s):
    """Two small chevrons pointing along dirx (+1 right, -1 left)."""
    p = P()
    for off in (-2.6 * s, 2.6 * s):
        x0 = cx + off
        p._aa_line([(x0 - dirx * d * 0.55, cy + d), (x0 + dirx * d * 0.55, cy), (x0 - dirx * d * 0.55, cy - d)],
                   c_, 1.5 * s, closed=False)


def _draw_update_btn(c, bx, by, bw, hov, s):
    p = P()
    from . import support as SUP
    st = SUP.update.get("state")
    avail = st == "available"
    busy = SUP.busy()
    cyan = p.hexc("4fd8ff")
    if avail:
        p.card(bx, by, bw, bw, 7 * s, p.hexc("12323b") if hov else p.hexc("0c2228"), (*cyan[:3], 0.9), 1.2 * s)
    else:
        _btn(bx, by, bw, bw, 7 * s, hov, s=s)
    cc = cyan if (avail or busy) else (col("txt") if hov else col("muted"))
    if busy:
        a0 = (time.time() * 5.0) % (2 * math.pi)
        cx_, cy_ = bx + bw / 2, by + bw / 2
        pts = [(cx_ + 6 * s * math.cos(a0 + k * 0.2), cy_ + 6 * s * math.sin(a0 + k * 0.2)) for k in range(22)]
        p._aa_line(pts, cc, 1.6 * s, closed=False)
    else:
        _icon("Update", bx + bw / 2, by + bw / 2, 13 * s, cc)
    if avail:
        p.rr(bx + bw - 7 * s, by + bw - 7 * s, 6 * s, 6 * s, 3 * s, cyan)
    if hov:
        if avail:
            _tip(f"Update to Mako {SUP.update['version']}",
                 (SUP.update.get("notes") or "Download and install it") + " · your settings are kept", bx, by)
        elif busy:
            _tip("Updating Mako…", f"{int(SUP.update.get('progress', 0) * 100)} %", bx, by)
        elif st == "latest":
            _tip("Mako is up to date", f"{p._version()} · click to check again", bx, by)
        else:
            _tip("Check for updates", "Looks for a newer Mako on GitHub", bx, by)


# ----- Pivot ---------------------------------------------------------------

def _vs(context):
    """(shading, edges overlay, x-ray) of the viewport; Solid when it can't be read."""
    try:
        return P()._view_state(context) or ("SOLID", False, False)
    except AttributeError:
        return ("SOLID", False, False)


def _pivot_specs(context, area):
    """Both rows of Pivot buttons: (icon, letter, action or None, drawer or None, on, accent, title, desc)."""
    p = P()
    from .hs_tools import find_mirror
    ob = context.active_object
    mm = find_mirror(ob) if ob is not None else None
    ui = context.window_manager.modpro_ui
    dr = drawer(area)
    edit = context.mode == 'EDIT_MESH'
    vs = _vs(context)
    row1 = [("Origin", None, None, "origin", dr == "origin", TOOL_HEX, "Origin to…",
             "Center, base, top, cursor, selection or world: the choices open below"),
            ("Cursor", None, None, "cursor", dr == "cursor", TOOL_HEX, "3D Cursor to…",
             "Center, origin, selection or world: the choices open below")]
    for i, (sec_, idn, v) in enumerate(p.PIVOT_MIRROR):
        t = p._pivot_tile(context, sec_, idn, v)
        act = None
        if t is not None:
            act = ("op", t["idname"], t["props"], t.get("enabled", True), f"Mirror {v}", t.get("icon"), "simetria")
        row1.append(("Mirror " + v, v, act, "mirror", bool(mm and mm.use_axis[i]),
                     AXIS_HEX[v], f"Mirror {v}", "Right-click: Bisect, Flip and what it mirrors around"))
    ok = context.mode == 'OBJECT' and ob is not None
    for (lab_, title, desc, props), icon, letter in zip(p.APPLY_BTNS[:3], ("Apply Location", "Apply Rotation", "Apply Scale"),
                                                       ("L", "R", "S")):
        row1.append((icon, letter, ("op", "object.transform_apply", props, ok, title), "apply", dr == "apply", TOOL_HEX,
                     title, (desc if ok else "Object Mode only") + " · Right-click: Apply All"))
    row2 = [("Wire", None, ("shade", "WIREFRAME"), "view", vs[0] == 'WIREFRAME', VIEW_HEX, "Wireframe shading",
             "Right-click: Material, Rendered, edges overlay and what a click selects"),
            ("Solid", None, ("shade", "SOLID"), "view", vs[0] == 'SOLID', VIEW_HEX, "Solid shading",
             "Right-click: Material, Rendered, edges overlay and what a click selects"),
            ("X-Ray", None, ("view_toggle", "xray"), "view", bool(vs[2]), VIEW_HEX, "X-Ray",
             "See and select through the parts (Alt+Z) · Right-click: more view options"),
            ("Flatten", None, None, "flatten", dr == "flatten" and edit, TOOL_HEX, "Flatten",
             "Press the selected points flat: Auto, View or a world axis" if edit else "Edit Mode only (Tab)"),
            ("Local", None, None, "local", dr == "local" and edit, TOOL_HEX, "Flatten on local axes",
             "Flat across the part's own axes, at Min / Mid / Max" if edit else "Edit Mode only (Tab)"),
            ("Gizmo", None, None, "gizmo", dr == "gizmo", TOOL_HEX, "Gizmo axes",
             "Fit, Normal, Local or Global axes for the move / scale gizmo"),
            ("Align", None, None, "align", dr == "align" or (not edit and (ui.align_x or ui.align_y or ui.align_z)),
             TOOL_HEX, "Align & Spread" if not edit else "Flatten & Local",
             "Line the selected parts up or lay them in a row" if not edit else
             "Flatten on world or local axes, at Min / Mid / Max"),
            ("History", None, ("a2_hist",), None, hist_open(), TOOL_HEX, "History",
             "Every Mako edit on this part, editable later")]
    return row1, row2


def _draw_pivot(context, c, area, x, top, w, s):
    p = P()
    h = _pivot_h(context, area, s)
    p.card(x, top - h, w, h, 10 * s, col("inset"), col("border"), max(1.0, s))
    bw = (w - 2 * PV_PAD * s - 7 * PV_GAP * s) / 8
    row1, row2 = _pivot_specs(context, area)
    edit = context.mode == 'EDIT_MESH'
    hovered = None
    for r, row in enumerate((row1, row2)):
        by = top - 1 * s - PV_PAD * s - (r + 1) * PV_BTN * s - r * 5 * s
        for i, (icon, letter, act, dr, on_, accent, title, desc) in enumerate(row):
            bx = x + PV_PAD * s + i * (bw + PV_GAP * s)
            dim = (dr in EDIT_ONLY and not edit) or (act is not None and act[0] == "op" and not act[3])
            missing = act is None and dr is None
            if dr is not None and act is not None:          # right-click opens its drawer (registered under the click)
                c.hit(bx, by, bw, PV_BTN * s, ("a2_drawer", dr), clipped=False)
            hov = c.hit(bx, by, bw, PV_BTN * s, act if act is not None else ("a2_drawer", dr or ""), clipped=False) \
                if not missing else c.over(bx, by, bw, PV_BTN * s)
            _btn(bx, by, bw, PV_BTN * s, 7 * s, hov and not dim, on_ and not dim, accent, s)
            cc = (1, 1, 1, 1) if on_ and not dim else (col("txt") if hov and not dim else col("muted"))
            if dim:
                cc = (*cc[:3], 0.35)
            if letter:
                _icon(icon, bx + bw / 2 - 3.5 * s, by + PV_BTN * s / 2, 12 * s, cc)
                p.text(bx + bw / 2 + 7 * s, by + PV_BTN * s / 2 - 3 * s, letter, 7.5 * s, cc, 'C', bold=True)
            else:
                _icon(icon, bx + bw / 2, by + PV_BTN * s / 2, 13 * s, cc)
            if hov:
                hovered = (title, JOB.get(icon, desc))
                _tip(title, desc, bx, by, (act[1], act[2]) if act is not None and act[0] == "op" else None)
    # the caption: what the hovered button does, else the names of the button groups
    cy = top - 1 * s - PV_PAD * s - 2 * PV_BTN * s - 5 * s - CAPTION_H * s + 3 * s
    cx0, cw = x + PV_PAD * s + 2 * s, w - 2 * PV_PAD * s - 4 * s
    if hovered:
        t_, d_ = hovered
        p.text(cx0, cy, t_, 8.5 * s, col("txt"), bold=True)
        rest = cw - p.tw(t_, 8.5 * s) - 6 * s
        if rest > 20 * s:
            p.text(cx0 + p.tw(t_, 8.5 * s) + 6 * s, cy, _cut(d_.split(" · ")[0], 8 * s, rest), 8 * s, col("muted"))
    else:
        p.text(cx0 + cw / 2, cy, _cut(CAPTION_IDLE, 8 * s, cw), 8 * s, col("dim"), "C")
    rows = _drawer_rows(context, area)
    if rows:
        ry = top - 1 * s - PV_PAD * s - 2 * PV_BTN * s - 5 * s - CAPTION_H * s - 4 * s
        p.rr(x + 8 * s, ry, w - 16 * s, 1, 0, col("border"))
        ry -= 3 * s
        for i, name in enumerate(rows):
            rowy = ry - (i + 1) * DR_ROW * s - i * 4 * s
            if name == "A2VIEW":
                _row_view(context, c, x - 2 * s, rowy, w + 4 * s, s)
            else:
                p.PIVOT_ROW[name](context, c, x - 2 * s, rowy, w + 4 * s, DR_ROW * s, 4 * s, DR_LAB * s, s)


def _row_view(context, c, x, rowy, w, s):
    """The view options the Wire / Solid / X-Ray buttons don't cover: Material, Rendered and the edges overlay."""
    p = P()
    p._row_label(c, x, rowy, "VIEW", s)
    vs = _vs(context)
    bx = x + 10 * s + DR_LAB * s
    gap = 4 * s
    bw_ = (x + w - 10 * s - bx - 2 * gap) / 3
    vcol = p.hexc(p.SEC_HEX["visual"])
    for val, name, desc in (("MATERIAL", "Material", "Material preview"), ("RENDERED", "Render", "Rendered shading")):
        hov = c.hit(bx, rowy, bw_, DR_ROW * s, ("shade", val))
        on_ = vs[0] == val
        p.card(bx, rowy, bw_, DR_ROW * s, 6 * s, (*vcol[:3], 0.25) if on_ else (p.HOVER if hov else p.CARD),
               (*vcol[:3], 0.8) if on_ else p.LINE)
        p.text(bx + bw_ / 2, rowy + DR_ROW * s / 2 - 3.5 * s, name, 8.5 * s,
               (1, 1, 1, 1) if on_ else (p.TXT if hov else p.MUTED), 'C', bold=on_)
        if hov:
            _tip(desc, "Z also switches it", bx, rowy)
        bx += bw_ + gap
    p._view_toggles(c, bx, rowy, bw_, DR_ROW * s, gap, vs, s, which=("wire",))


# ----- favourites ----------------------------------------------------------

def _draw_favs(context, c, x, top, w, s):
    p = P()
    from . import library as L
    favs = L.favourites(context)
    p.state["_has_favs"] = bool(favs)
    t = (w - 7 * 4 * s) / 8
    fy = top - FAV_H * s
    dragging = bool(p.state.get("drag_tool"))
    if dragging:
        p._drop_glow(x, fy, w, FAV_H * s, s)
    row_hov = c.over(x, fy, w, FAV_H * s + GAP * s)
    for i in range(8):
        fx = x + i * (t + 4 * s)
        if i < len(favs):
            e = favs[i]
            hov = c.hit(fx, fy, t, FAV_H * s, ("fav", i), clipped=False)
            _btn(fx, fy, t, FAV_H * s, 7 * s, hov, s=s)
            name = VI.for_tile(e[3], e[1])
            hx = fav_hex(e[2])
            if not (name and _icon(name, fx + t / 2, fy + FAV_H * s / 2 + 1 * s, 15 * s, p.hexc(hx))):
                if not (e[3] and p.image(e[3], fx + t / 2 - 8 * s, fy + FAV_H * s / 2 - 7 * s, 16 * s, 16 * s)):
                    p.text(fx + t / 2, fy + FAV_H * s / 2 - 3 * s, e[1].split()[-1][:5], 7 * s, col("txt"), 'C', bold=True)
            if dragging and hov:
                p.rr(fx, fy, t, FAV_H * s, 7 * s, (*p.ACC[:3], 0.35))
            if hov and not dragging:
                _tip(e[1], f"{e[2]} · key {i + 1} · × or right-click: remove · drag to reorder", fx, fy, (e[4], e[5]))
                xr = 5.5 * s
                xcx, xcy = fx + t - 1 * s, fy + FAV_H * s - 1 * s
                xh = c.hit(xcx - xr, xcy - xr, 2 * xr, 2 * xr, ("fav_del", i), clipped=False)
                p.card(xcx - xr, xcy - xr, 2 * xr, 2 * xr, xr, p.hexc("e5484d") if xh else col("inset"),
                       p.hexc("e5484d") if xh else col("btn_line"), 1.0 * s)
                p._xmark(xcx, xcy, 2.0 * s, (1, 1, 1, 1) if xh else col("muted"), 1.1 * s)
                if xh:
                    _tip("Remove from favorites", e[1], fx, fy)
        else:
            hov = c.hit(fx, fy, t, FAV_H * s, ("favadd", i), clipped=False)
            if hov and dragging:
                p.card(fx, fy, t, FAV_H * s, 7 * s, (*p.ACC[:3], 0.3), col("btn_line_hi"))
            else:
                _dashed(fx + 0.5, fy + 0.5, t - 1, FAV_H * s - 1, 7 * s, col("more_line") if not hov else col("muted"), s)
            p.text(fx + t / 2, fy + FAV_H * s / 2 - 4.5 * s, "+", 12 * s, col("muted") if hov else col("dim"), 'C')
            if hov and not dragging:
                _tip("Add a favorite", f"Key {i + 1} · or drag any tool here", fx, fy)
        p.text(fx + t - 4 * s, fy + 3.5 * s, str(i + 1), 7 * s, col("tab"), 'R')   # inside the tile, clear of its border
    if row_hov and not dragging:
        # Save… / Load… show over the row's top edge while the mouse is on the favourites
        p._fav_file_buttons(c, x + w, top + 1.5 * s, s, size=7.5 * s, pill=True)


# ----- tabs ----------------------------------------------------------------

def _draw_tabs(context, c, area, x, top, w, s):
    p = P()
    shown = shown_sections(context, area)
    more = more_sections()
    tw_ = (w - MORE_TAB_W * s) / 6
    ty = top - TAB_H * s
    p.rr(x, ty - 1 * s, w, 1 * s, 0, col("border"))
    for i, (cat, sec, name) in enumerate(CATS):
        tx = x + i * tw_
        _tab(context, c, cat, sec, name, tx, ty, tw_, sec in shown, s)
    # More: every other section
    tx = x + 6 * tw_
    any_more = any(k in shown for k in more)
    act_sec = next((k for k in shown if k in more), None)
    hov = c.hit(tx, ty, MORE_TAB_W * s, TAB_H * s, ("a2_more",), clipped=False)
    cc = p.hexc(sec_hex(act_sec)) if any_more else (col("txt") if hov or more_open(area) else col("tab"))
    _icon("More", tx + MORE_TAB_W * s / 2, ty + TAB_H * s - 15 * s, 16 * s, cc)
    p.text(tx + MORE_TAB_W * s / 2, ty + 7 * s, "More", _tab_font(tw_, s), col("txt") if any_more or hov else col("tab"), 'C')
    if any_more:
        p.rr(tx + 2 * s, ty - 1 * s, MORE_TAB_W * s - 4 * s, 2 * s, 1 * s, cc)
    if hov:
        _tip("More sections", ", ".join(p.TAB_NAMES.get(k, SECTIONS[k][1]) for k in more), tx, ty)


def _tab(context, c, cat, sec, name, tx, ty, tw_, active, s):
    p = P()
    hov = c.hit(tx, ty, tw_, TAB_H * s, ("tab", sec), clipped=False)
    away = sec in p.state["float"] or sec in p.state["edge"]
    cc = p.hexc(VI.cat_color(cat).lstrip("#"))
    ic = cc if active or away else (col("txt") if hov else col("tab"))
    _icon(cat, tx + tw_ / 2, ty + TAB_H * s - 15 * s, 16 * s, ic)
    size = _tab_font(tw_, s)                # one size for every tab, so the row reads evenly
    p.text(tx + tw_ / 2, ty + 7 * s, _cut(name, size, tw_ - 3 * s), size, col("txt") if active or hov else col("tab"), 'C')
    if active:
        p.rr(tx + 1 * s, ty - 1 * s, tw_ - 2 * s, 2 * s, 1 * s, cc)
        url = p.tutorial_url(sec)
        if url:                     # a small ▶ in the corner: the section's tutorial
            bx, by = tx + tw_ - 12 * s, ty + TAB_H * s - 13 * s
            th = c.hit(bx - 1 * s, by - 1 * s, 12 * s, 12 * s, ("tutorial", url), clipped=False)
            p._poly([(bx + 3 * s, by + 2 * s), (bx + 3 * s, by + 8 * s), (bx + 8.5 * s, by + 5 * s)],
                    p.hexc("f87171", 1.0 if th else 0.6))
            if th:
                _tip("Tutorial", url, bx, by)
    elif away:
        p.rr(tx + tw_ / 2 - 2 * s, ty + 1.5 * s, 4 * s, 4 * s, 2 * s, cc)
    if hov:
        _tip(SECTIONS[sec][1], "Click: its tools below · Shift+click: add / remove · drag out: float it", tx, ty)


def _draw_chips(context, c, area, x, top, w, s):
    p = P()
    chips, _h = _chips(context, area, w, s)
    shown = shown_sections(context, area)
    for sec, name, cx, cy, cw in chips:
        bx, by = x + cx, top - cy - CHIP_H * s
        hov = c.hit(bx, by, cw, CHIP_H * s, ("tab", sec), clipped=False)
        hx = sec_hex(sec)
        on_ = sec in shown
        away = sec in p.state["float"] or sec in p.state["edge"]
        if on_:
            p.card(bx, by, cw, CHIP_H * s, 11 * s, p._mix(p.hexc(hx), col("inset"), 0.18),
                   p._mix(p.hexc(hx), col("inset"), 0.75), max(1.0, s))
        else:
            p.card(bx, by, cw, CHIP_H * s, 11 * s, col("btn_hi") if hov else col("btn"),
                   p.hexc(hx, 0.6) if hov or away else col("btn_line"), max(1.0, s))
        if not _icon(sec_icon(sec), bx + 12 * s, by + 11 * s, 12 * s, p.hexc(hx, 1.0 if on_ or hov else 0.8)):
            p.image("sec_" + sec, bx + 6 * s, by + 5 * s, 12 * s, 12 * s, 1.0 if on_ or hov else 0.75)
        p.text(bx + 23 * s, by + 7.5 * s, name, 8.5 * s, col("txt") if on_ or hov else col("label"))
        if hov:
            _tip(SECTIONS[sec][1], "Click: its tools below · Shift+click: add / remove · drag out: float it", bx, by)


# ----- tool grid -----------------------------------------------------------

def _draw_grid(context, c, area, x, top, w, s, clip=None):
    p = P()
    shown = shown_sections(context, area)
    tiles = _tiles(context, shown)
    n = len(tiles)
    colw = (w - (COLS - 1) * 4 * s) / COLS
    limit = n if (n <= LIMIT or expanded(area)) else LIMIT - 1
    yy = top
    for i, (sec, t, title) in enumerate(tiles[:limit]):
        col_, row = i % COLS, i // COLS
        tx = x + col_ * (colw + 4 * s)
        ty = top - (row + 1) * TILE_H * s - row * ROW_GAP * s
        if clip is not None and (ty > clip[1] + clip[3] or ty + TILE_H * s < clip[1]):
            continue
        _tile(context, c, sec, t, title, tx, ty, colw, s)
    if n > LIMIT:                                   # the "+N" / "Less" tile
        i = limit
        col_, row = i % COLS, i // COLS
        tx = x + col_ * (colw + 4 * s)
        ty = top - (row + 1) * TILE_H * s - row * ROW_GAP * s
        if clip is None or not (ty > clip[1] + clip[3] or ty + TILE_H * s < clip[1]):
            bx, by = tx + (colw - CELL * s) / 2, ty + TILE_H * s - CELL * s
            hov = c.hit(tx, ty, colw, TILE_H * s, ("a2_expand",))
            if hov:
                p.rr(bx, by, CELL * s, CELL * s, 9 * s, col("btn", 0.6))
            _dashed(bx + 0.5, by + 0.5, CELL * s - 1, CELL * s - 1, 9 * s, col("muted") if hov else col("more_line"), s)
            label = f"+{n - limit}" if not expanded(area) else "−"
            p.text(bx + CELL * s / 2, by + CELL * s / 2 - 4 * s, label, 11 * s, col("txt") if hov else p.hexc("c3c8cf"),
                   'C', bold=True)
            p.text(tx + colw / 2, ty + LABEL_H * s - 10 * s + 1.5 * s, "More" if not expanded(area) else "Less", 8.5 * s, col("label"), "C")
            if hov:
                _tip(f"All {n} tools" if not expanded(area) else "Fewer tools",
                     "Show every tool of this tab" if not expanded(area) else "Back to two rows", tx, ty)
    rows = _grid_rows(n, area)
    yy = top - (rows * TILE_H * s + max(rows - 1, 0) * ROW_GAP * s)
    lines = _note_lines(_notes(context, shown), w, s)
    if lines:
        yy -= 6 * s if rows else 0
        for line, err, full in lines:
            yy -= 13 * s
            p.text(x + 4 * s, yy + 3 * s, line, 8.5 * s, p.hexc("f87171") if err else col("dim"))
            if line != full and c.over(x, yy, w, 13 * s):
                _tip("Note", full, x, yy)
    if "biblioteca" in shown:
        yy -= 8 * s if yy < top else 0
        if clip is None or yy > clip[1]:
            p._draw_library(context, c, x, yy, w, s)
        yy -= p._library_height(context, w, s)
    if not shown:
        p.text(x + w / 2, yy - 15 * s, "Pick a tab above", 9.5 * s, col("muted"), 'C')
        p.text(x + w / 2, yy - 28 * s, "Shift+click to show more than one", 8 * s, col("dim"), 'C')


UNIT_TILES = {"unit_m": "m", "unit_cm": "cm", "unit_mm": "mm"}


def _tile(context, c, sec, t, title, tx, ty, colw, s):
    p = P()
    ok = t["enabled"] and p._poll(t["idname"])
    hov = c.hit(tx, ty, colw, TILE_H * s, ("op", t["idname"], t["props"], ok, t["text"], t.get("icon"), sec))
    hx = sec_hex(sec)
    bx, by = tx + (colw - CELL * s) / 2, ty + TILE_H * s - CELL * s
    if hov and ok:
        p.card(bx, by, CELL * s, CELL * s, 9 * s, p._mix(p.hexc(hx), col("btn"), 0.14), p.hexc(hx, 0.75), max(1.0, s))
    else:
        _btn(bx, by, CELL * s, CELL * s, 9 * s, hov, s=s)
    name = VI.for_tile(t.get("icon"), t["text"]) or (sec_icon(sec) if VI.has(sec_icon(sec)) else None)
    cc = p.hexc(hx, 1.0 if ok else 0.35)
    unit = UNIT_TILES.get(t.get("icon"))
    if unit:                                # m / cm / mm: the unit itself reads better than one shared glyph
        p.text(bx + CELL * s / 2, by + CELL * s / 2 - 4 * s, unit, 11 * s, cc, 'C', bold=True)
    elif not (name and _icon(name, bx + CELL * s / 2, by + CELL * s / 2, 16 * s, cc)):
        p.image(t["icon"] or ("sec_" + sec), bx + CELL * s * 0.22, by + CELL * s * 0.22, CELL * s * 0.56,
                CELL * s * 0.56, 1.0 if ok else 0.3)
    room = colw - 4 * s                     # a margin on both sides: names never touch their neighbours
    lines, fs = _label_lines(t["text"], room, s)   # a long name takes two lines, a long word a smaller size
    lc = (col("txt") if hov else col("label")) if ok else col("off")
    for i, ln in enumerate(lines):
        p.text(tx + colw / 2, ty + LABEL_H * s - (i + 1) * 10 * s + 1.5 * s, ln, fs, lc, 'C')
    if hov:
        _head, hint_all = p.split_title(title)
        why = hint_all or p._why_not(context, t["idname"])
        _tip(t["text"], p._op_desc(t["idname"]) if ok else "Not available now: " + why, tx, ty, (t["idname"], t["props"]))


def _label_lines(txt, room, s):
    """A tile's name in at most two lines: 8.5 px, or down to 7.5 px when a word (or the second line) would
    otherwise be cut; only then is it cut with "…"."""
    p = P()
    size = 8.5 * s
    while True:
        lines = p.wrap(txt, size, room, 2)
        fits = all(p.tw(ln, size) <= room and not ln.endswith("…") for ln in lines)
        if fits or size <= 7.5 * s + 1e-6:
            break
        size -= 0.5 * s
    if not fits and "/" in txt:             # "Show/Hide …": may break after the slash
        lines2 = p.wrap(txt.replace("/", "/ "), size, room, 2)
        if all(p.tw(ln, size) <= room and not ln.endswith("…") for ln in lines2):
            lines = [ln.replace("/ ", "/") for ln in lines2]
    return [_cut(ln, size, room) for ln in lines], size


def _tab_font(tw_, s):
    """The largest size at which the longest tab name still has a margin in its tab."""
    p = P()
    size = 9 * s
    names = [n for _k, _s, n in CATS] + ["More"]
    while size > 7 * s and max(p.tw(n, size) for n in names) > tw_ - 5 * s:
        size -= 0.25 * s
    return size


def _cut(txt, size, room):
    """txt, cut with "…" so it fits room (measured, not guessed)."""
    p = P()
    if p.tw(txt, size) <= room:
        return txt
    while txt and p.tw(txt.rstrip() + "…", size) > room:
        txt = txt[:-1]
    return txt.rstrip() + "…"


def _draw_grid_scrolled(context, c, area, region, key, x, top, w, full_h, view_h, s):
    """The grid in a window of view_h (the region is too short for all of it): clipped, the wheel scrolls it."""
    p = P()
    clip = (x - 2 * s, top - view_h, w + 4 * s, view_h)
    max_scroll = max(0.0, full_h - view_h)
    scroll = min(p.state["scroll"].get(key, 0.0), max_scroll)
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
        bh = max(20 * s, view_h * frac)
        pos = min(scroll / max_scroll, 1.0) if max_scroll else 0.0
        p.rr(x + w + 3 * s, clip[1] + (view_h - bh) * (1 - pos), 2.5 * s, bh, 1.2 * s, p.hexc("ffffff", 0.16))
    return (clip, max_scroll)


# ----- the rest ------------------------------------------------------------

def _draw_hud_off(c, x, top, w, s):
    p = P()
    hov = c.hit(x, top - 26 * s, w, 26 * s, ("hud_on",), clipped=False)
    amber = p.hexc("f5a524")
    p.card(x, top - 26 * s, w, 26 * s, 8 * s, p.hexc("f5a524", 0.16) if hov else p.hexc("f5a524", 0.08), p.hexc("f5a524", 0.5))
    p.text(x + 10 * s, top - 17 * s, "Balloons are hidden", 9 * s, amber, bold=True)
    p.text(x + w - 10 * s, top - 17 * s, "Show them", 9 * s, col("txt") if hov else amber, 'R')
    if hov:
        _tip("Show the balloons", "The boxes with the parameters (size, segments…) of what you just made", x, top - 26 * s)


def _hist_summary(context):
    """(dots: [is_active], right-hand label) for the one-line History bar."""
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
        for i in range(n0, len(c.hits)):          # its title folds it back into the one-line bar
            hx, hy, hw, hh, act = c.hits[i]
            if act == ("hist_toggle",):
                c.hits[i] = (hx, hy, hw, hh, ("a2_hist",))
        return
    by = top - HIST_H * s
    hov = c.hit(x, by, w, HIST_H * s, ("a2_hist",), clipped=False)
    p.card(x, by, w, HIST_H * s, 9 * s, col("btn_hi") if hov else col("inset"), col("btn_line"), max(1.0, s))
    _icon("History", x + 17 * s, by + HIST_H * s / 2, 13 * s, col("amber"))
    p.text(x + 30 * s, by + HIST_H * s / 2 - 4 * s, "History", 11 * s, col("txt"), bold=True)
    dots, label = _hist_summary(context)
    s_label = p.wrap(label, 10 * s, 96 * s, 1)[0]
    lx = x + w - 10 * s
    p.text(lx, by + HIST_H * s / 2 - 3.5 * s, s_label, 10 * s, col("muted"), 'R')
    dx = lx - p.tw(s_label, 10 * s) - 8 * s
    for active in reversed(dots):
        d = (9 if active else 7) * s
        p.rr(dx - d, by + (HIST_H * s - d) / 2, d, d, d / 2, col("amber") if active else col("dot"))
        dx -= d + 4 * s
    if hov:
        _tip("History", "Click: open the steps of this part · every Mako edit becomes a step you can change later"
             if o is not None else "Select a part to see its steps", x, by)
