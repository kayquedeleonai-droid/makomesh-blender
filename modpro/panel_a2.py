# Mako Mesh — The compact A2 panel design system (tokens, tabs, tiles, drawers)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""A2: the compact Mako panel (the approved design), on a strict design system.

A charcoal card, 268 px wide at UI scale 1, whose height hugs its content. Top to bottom: header (fin logo,
WORDMARK (MAKO), Search / Update / Settings / Dock / Collapse), the Pivot card (Origin · Cursor | Mirror X Y Z |
Apply L R S ; Shading | Flatten | Gizmo | Align, with a one-line caption), the favourites 1-8, six category tabs
plus More, a fixed-height grid of tool tiles with a one-line tip, and a one-line History bar. Pivot options open in
a drawer laid OVER the panel (nothing below moves).

Design tokens: font sizes 10 / 11 / 13 for everything people read (9 px only inside badges: key numbers, step
dots), spacing on a 4 px grid, radii 4 / 6 / 10 / 12 (+ pills), and every x / y / w / h is a whole pixel (sizes are
scaled by the UI scale and then rounded once, never accumulated).

One state language: brand blue = selected / primary, a category colour = identity only (the tool's icon, the
tab's icon), amber / red = warnings only. Tiles are flat at rest (fill only), the category fill shows on hover.

Everything clicks through the same actions as the classic panel (panel.do_action); this module lays the panel out
and draws it."""

import math
import time
from contextlib import contextmanager

import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from . import hud
from . import vicons as VI
from .icons import SECTIONS

# ---------------------------------------------------------------------------
# design tokens (px at UI scale 1)
# ---------------------------------------------------------------------------
FS_XS, FS_SM, FS_MD, FS_LG = 9, 10, 11, 13          # the only font sizes (FS_XS: badges only)
FONT_SIZES = (FS_XS, FS_SM, FS_MD, FS_LG)
R_SM, R_MD, R_LG, R_XL = 4, 6, 10, 12               # the only radii (+ pills: half the height)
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
PV_TOOL_W = 32          # Flatten / Gizmo / Align (row 2 also holds the Snap button)
PV_SNAP_W = 46          # Snap: [magnet | target] split button
PV_SNAP_L = 26          # its magnet half
PV_GAP2 = 6             # between the clusters of row 2 (View 70 · Snap 46 · 3 x 32 · gaps 6 = 236)
SEG_ICON = 22           # the options cell at the head of a segmented control
CAPTION_H = 14          # the caption line under each row of Pivot buttons (fixed: never wraps)
FAV = 28                # favourite slot (28 x 28)
TAB_H = 44
COLS = 6
COL_W = 42
CELL = 32               # tile icon box
LABEL_H = 26            # two lines of 10 px names (12 px apart)
LINE_H = 12             # a tile name's line pitch
TILE_H = CELL + 4 + LABEL_H
ROW_GAP = 6             # two-line names never touch the next row's icons
GROUP_H = 16            # a group's micro-label row in the expanded grid ("Shapes", "Splines"...)
LIMIT = 12              # tiles shown before "+N" (two rows)
FIXED_H = 2 * TILE_H + ROW_GAP      # the tool area keeps this height (two rows) so nothing below jumps
NOTE_H = 16             # the tip line: the hovered tool (name · what it does · key), else the tab's note
CHIP_H = 24
HIST_H = 32
STEPS_H = 32            # Retopo first-run strip
DR_ROW = 28             # drawer row
DR_LAB = 52             # drawer row label column
DR_HEAD = 16
ICON = 16               # icon sizes
ICON_SM = 14            # header buttons
ICON_PV = 16            # Pivot buttons and segments
ICON_TAB = 16
TAB_ANIM = 0.16         # seconds: the tab underline glides


# the wordmark, in one place: the bold caps word and an optional lighter second word (the owner is choosing between
# "MAKO" and "MAKO Mesh": set WORDMARK_SUB = "Mesh" for the second). PRODUCT names it in tooltips.
WORDMARK = "MAKO"
WORDMARK_SUB = "Mesh"            # "MAKO Mesh" (one product of the Mako Suite)
PRODUCT = "Mako Mesh"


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


# the six category tabs, in the order of the job: block out › profiles › cut › finish › retopo, and Measure (set
# up / check size). Deform, Edit, Scatter, Display and Library sit behind More. (design key, section, name)
CATS = (("create", "criar", "Create"), ("editar", "editar", "Edit"), ("finish", "acabamento", "Hard S"),
        ("cuts", "cortes", "Cuts"), ("curves", "curvas", "Curves"), ("retopo", "retopo", "Retopo"))
# Create, then Edit next to it (you make a part, then you edit it); the second row is the rest of the job.
# Scatter sits where Origin was (Origin and the 3D cursor are in the Pivot card); Align closes the row (6 under 6).
CATS2 = (("measure", "medida", "Measure"), ("scatter", "espalhar", "Scatter"), ("deform", "deformar", "Deform"),
         ("visual", "visual", "Display"), ("biblioteca", "biblioteca", "Library"), ("align", "alinhar", "Align"))
ALL_CATS = CATS + CATS2
CAT_GLYPH = {"finish": "sec_acabamento", "editar": "sec_editar",
             **{k: "sec_" + sec for k, sec, _n in CATS2 if k not in ("deform", "measure")}}
CAT_OF_SEC = {sec: key for key, sec, _n in ALL_CATS}
CAT_NAME = {sec: name for _k, sec, name in ALL_CATS}
SEC_OF_CAT = {key: sec for key, sec, _n in ALL_CATS}
DEFAULT_SEC = "criar"
OFF_TINT = 0.55          # how much of the tab's colour an unavailable tool's icon keeps

# ---------------------------------------------------------------------------
# colour
# ---------------------------------------------------------------------------
BRAND, BRAND2 = "3d7bff", "4fb3ff"          # "Mako Electric": logo, focus, selection, toasts, updates
AXIS_HEX = {"X": "ff3352", "Y": "8bdc00", "Z": "2890ff"}
# Surfaces: a button / tile reads >= 1.35:1 against the panel, every border >= 1.8:1 (against the panel and the
# inset card), disabled icons >= 4.5:1 against their button, on all three tones.
NEUTRAL = {"panel": "0e0f11", "panel_top": "131417", "inset": "131417", "btn": "292b2f", "border": "44474d",
           "hover": "313337", "hover_line": "5a5e66", "active": "3a3d42", "pop": "17181b",
           "txt": "ececee", "label": "acb2bb", "muted": "979da7", "off": "979ca6", "off_icon": "979ca6",
           "dot": "44474d", "more_line": "5a5e66", "brand": BRAND, "brand2": BRAND2, "shadow": "000000",
           "danger": "f0525a", "warn": "f5a524"}
GRAPHITE = dict(NEUTRAL, panel="1b1c1f", panel_top="212226", inset="202125", btn="323338", border="4c4e54",
                hover="3a3b40", hover_line="62656c", active="44464c", pop="232428", dot="4c4e54", more_line="62656c",
                off="a1a6b0", off_icon="a1a6b0", muted="a0a6b0", label="b4bac3")


def _aliases(d):
    """Names the classic helpers still read (panel.py)."""
    d = dict(d)
    d.update(top=d["panel"], bot=d["panel"], btn_hi=d["hover"], btn_line=d["border"], btn_line_hi=d["hover_line"],
             amber=BRAND, logo=BRAND, chip=d["active"], dim=d["muted"], tab=d["muted"])
    return d


ABYSS = dict(NEUTRAL, panel="07080a", panel_top="0b0c0e", inset="0b0c0e", btn="27282b", border="414449",
             hover="2f3033", hover_line="575a61", active="38393d", pop="0f1012", dot="414449", more_line="575a61",
             off="9398a2", off_icon="9398a2", muted="9399a3")
BLACK = _aliases(NEUTRAL)
GRAPHITE = _aliases(GRAPHITE)
ABYSS = _aliases(ABYSS)
_NEUTRAL_KEYS = ("panel", "panel_top", "inset", "btn", "border", "hover", "hover_line", "active", "pop", "dot",
                 "more_line", "top", "bot", "btn_hi", "btn_line", "btn_line_hi", "chip")
G = dict(BLACK)
TOOL_HEX = "ececee"       # classic Pivot buttons drawn while A2 is on: neutral, never a category colour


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

DRAWER_NAMES = ("origin", "cursor", "mirror", "apply", "view", "snap", "flatten", "gizmo", "align")   # (+ "favsets": the favorites row's pill)
DRAWER_ALIAS = {"local": "flatten"}          # Local lives inside the Flatten drawer
EDIT_ONLY = {"flatten", "local"}
DRAWER_TITLE = {"origin": "Origin to", "cursor": "3D cursor to", "mirror": "Mirror options",
                "apply": "Apply transforms", "view": "View & selection", "flatten": "Flatten points",
                "gizmo": "Gizmo axes", "align": "Align & spread", "snap": "Snap", "favsets": "Favorite sets"}
DRAWER_KEY = {"snap": "Shift Tab", "favsets": "keys 1–8"}       # a hint beside the drawer's close button
DRAWER_ANCHOR = {"favsets": "favs"}          # the block a drawer opens under (the others: the Pivot card)


def _akey(area):
    return P()._akey(area)


def drawer(area):
    return P().state.setdefault("a2_drawer", {}).get(_akey(area))


def set_drawer(area, name):
    """Opens (or, the same again, closes) this viewport's drawer. One layer at a time in the whole window: a
    drawer or card open in another viewport closes."""
    name = DRAWER_ALIAS.get(name, name)
    st = P().state
    d = st.setdefault("a2_drawer", {})
    k = _akey(area)
    d[k] = None if d.get(k) == name else name
    if d[k]:
        st.setdefault("a2_card", {})[k] = None
        _close_others(k)


def _close_others(k):
    """Every drawer / card that is not viewport k's closes (only one layer is ever open)."""
    st = P().state
    for store in (st.setdefault("a2_drawer", {}), st.setdefault("a2_card", {})):
        for k2 in list(store):
            if k2 != k:
                store[k2] = None


def open_key():
    """The viewport (area pointer) whose drawer or card is open, else None."""
    st = P().state
    for store in (st.get("a2_drawer") or {}, st.get("a2_card") or {}):
        for k2, v in store.items():
            if v:
                return k2
    return None


def close_all():
    """Shut every drawer and card in every viewport. True if one was open."""
    st = P().state
    was = False
    for store in (st.setdefault("a2_drawer", {}), st.setdefault("a2_card", {})):
        for k2, v in store.items():
            if v:
                was = True
            store[k2] = None
    return was


def close_drawer(area):
    """Shut this viewport's drawer and its card (About, update, what's new): a click outside it, or Esc. True if
    one was open."""
    st = P().state
    d = st.setdefault("a2_drawer", {})
    k = _akey(area)
    was = d.get(k) is not None
    d[k] = None
    cards = st.setdefault("a2_card", {})
    if cards.get(k):
        cards[k] = None
        was = True
    return was


def card(area):
    return P().state.setdefault("a2_card", {}).get(_akey(area))


def set_card(area, kind):
    """Opens (or, the same again, closes) a card laid over the panel: 'about', 'update' or 'whatsnew'. 'extras' is
    no card: it shows / hides the Extras family of the expanded grid (the panel routes it here as a card action)."""
    if kind == "extras":
        P().state["a2_extras"] = not P().state.get("a2_extras", False)
        return
    st = P().state
    cards = st.setdefault("a2_card", {})
    k = _akey(area)
    cards[k] = None if cards.get(k) == kind else kind
    if cards[k]:
        st.setdefault("a2_drawer", {})[k] = None          # one layer at a time
        _close_others(k)


WHATS_NEW = (("Hover any tool", "the tip line says what it does + its key"),
             ("History", "drag steps to reorder · Delete asks twice"),
             ("Measure", "Real scale strip, a Sheet group; cuts in Cuts"),
             ("Look", "flat tiles, one blue, crisper icons, 10 px text"))


def _whats_new(ver):
    """(title, [line]): the release's notes from tour.py (CHANGELOG.md when shipped), else WHATS_NEW."""
    try:
        from . import tour as T
        title, lines = T.whats_new()
        out = [str(ln).strip().lstrip("-*• ").strip() for ln in lines if str(ln).strip()][:5]
        if out:
            return title or f"What's new in {ver}", out
    except Exception:
        pass
    return f"What's new in {ver}", [f"{h}: {ln}" for h, ln in WHATS_NEW]


def _card_h(kind, s):
    if kind == "about":
        return S(224, s)
    if kind == "update":
        return S(150, s)
    fs = S(FS_SM, s)
    room = S(W, s) - 2 * S(M, s) - 2 * S(12, s) - S(12, s)
    rows = sum(max(len(_wn_rows(ln, fs, room, s)[1]), 1) for ln in _whats_new("")[1])
    n = len(_whats_new("")[1])
    return S(104, s) + rows * S(14, s) + n * S(18, s)


def _wn_rows(line, fs, room, s):
    """A What's New bullet -> (bold headline or "", [lines]): greedy whole-word wrap (breaks at spaces only, so a
    hyphenated word stays whole); the first line leaves room for the headline."""
    p = P()
    head, sep, rest = line.partition(": ")
    if not sep or p.tw(head, fs, bold=True) > room * 0.6:
        head, rest = "", line
    hw_ = int(math.ceil(p.tw(head + ": ", fs, bold=True))) if head else 0
    rows, cur = [], ""
    for wd in rest.split():
        lim = room - (hw_ if not rows else 0)
        if cur and p.tw(cur + " " + wd, fs) > lim:
            rows.append(cur)
            cur = wd
        else:
            cur = (cur + " " + wd).strip()
    if cur:
        rows.append(cur)
    return head, rows


def _card_rect(context, area, bl, x0, top, iw, s):
    kind = card(area)
    if not kind:
        return None
    yy = top - bl[0][1]                     # under the header
    h = _card_h(kind, s)
    return (x0, max(yy - S(4, s) - h, S(8, s)), iw, h, kind)


def _card_need(context, area, bl, s):
    kind = card(area)
    if not kind:
        return 0
    return bl[0][1] + S(4, s) + _card_h(kind, s) + S(M, s)


def _card_btn(c, x, y, w, h, label, act, s, primary=False, hint=None):
    p = P()
    hov = c.hit(x, y, w, h, act, clipped=False)
    if primary:
        f = hx(BRAND) if not hov else p._mix(hx(BRAND), (1, 1, 1, 1), 0.88)
        _card(x, y, w, h, S(R_MD, s), f, f)
        tc = (1, 1, 1, 1)
    else:
        _btn(x, y, w, h, S(R_MD, s), hov, s=s)
        tc = col("txt") if hov else col("label")
    fs = S(FS_SM, s)
    p.text(x + w // 2, base(y, h, fs), _cut(label, fs, w - S(8, s)), fs, tc, 'C', bold=primary)
    if hov and hint:
        _tip(label, hint, x, y)
    return hov


def _draw_card(context, c, area, rect, s):
    """About (fin + wordmark, version, credits, links), the branded update card (the release's headline) and the
    first-run "what's new" card: one popover style, laid over the panel under its header."""
    p = P()
    from . import support as SUP
    x, y, w, h, kind = rect
    r = S(R_XL, s)
    elevation(x, y, w, h, r, s, 0.75)
    _card(x, y, w, h, r, col("pop"), col("hover_line"))
    relief(x, y, w, h, r, s, 0.75)
    p.rr(x + r, y + h - 2, w - 2 * r, 1, 0, (1, 1, 1, 0.06))
    c.hit(x, y, w, h, ("a2_nop",), clipped=False)
    pad = S(12, s)
    xs = S(16, s)
    cx_, cy_ = x + w - S(8, s) - xs, y + h - S(8, s) - xs
    xh = c.hit(cx_, cy_, xs, xs, ("a2_card", kind), clipped=False)
    if xh:
        p.rr(cx_, cy_, xs, xs, S(R_SM, s), col("hover"))
        _tip("Close", "Or click anywhere outside it · Esc", cx_, cy_)
    p._xmark(cx_ + xs / 2, cy_ + xs / 2, 3 * s, col("txt") if xh else col("label"), 1.0 * s)
    ver = "v" + p._version()
    fs, fm, fl = S(FS_SM, s), S(FS_MD, s), S(FS_LG, s)
    top = y + h - pad
    if kind == "about":
        lg = S(36, s)
        _draw_logo(x + pad, top - lg, lg, False)
        tx = x + pad + lg + S(10, s)
        sp_ = S(2, s) or 1
        p.text(tx, top - S(16, s), WORDMARK, fl, col("txt"), bold=True, spacing=sp_)
        mw = sum(p.tw(ch, fl, bold=True) for ch in WORDMARK) + sp_ * (len(WORDMARK) - 1)
        if WORDMARK_SUB:
            p.text(tx + int(math.ceil(mw)) + S(5, s), top - S(16, s), WORDMARK_SUB, fl, col("label"))
        p.text(tx, top - S(32, s), f"{ver} · for Blender {bpy.app.version_string.split()[0]}", fs, col("muted"))
        yy = top - lg - S(14, s)
        p.text(x + pad, yy, "Cut. Bevel. Change your mind.", fs, col("label"))
        p.text(x + pad, yy - S(14, s), "Design & code: the Mako team", fs, col("muted"))
        bw = (w - 2 * pad - S(6, s)) // 2
        bh = S(26, s)
        by = yy - S(24, s) - bh
        _card_btn(c, x + pad, by, bw, bh, "What's New", ("a2_card", "whatsnew"), s, hint=f"The highlights of {ver}")
        _card_btn(c, x + pad + bw + S(6, s), by, bw, bh, "Shortcut Sheet",
                  ("op", "modpro.shortcut_sheet", {}, True, "Shortcut Sheet", "shortcuts", "visual"), s,
                  hint="Every Mako key on one sheet")
        by -= bh + S(6, s)
        _card_btn(c, x + pad, by, bw, bh, "Take the Tour", ("op", "modpro.tour", {}, True, "Take the Tour", "play", "visual"), s,
                  hint="A one-minute walk through the panel")
        _card_btn(c, x + pad + bw + S(6, s), by, bw, bh, "Profiles", ("a2_profiles",), s,
                  hint="Save or load a setup (keys, panel, theme)")
        by -= bh + S(6, s)
        _card_btn(c, x + pad, by, bw, bh, "Check for Updates", ("upd_btn",), s, hint="Looks for a newer Mako")
        _card_btn(c, x + pad + bw + S(6, s), by, bw, bh, "Report a Bug", ("op", "modpro.bug_report", {}, True,
                                                                         "Report a Bug", "bug_report", "visual"), s,
                  hint="Opens a report with your system details")
        by -= bh + S(6, s)
        _card_btn(c, x + pad, by, 2 * bw + S(6, s), bh, "Send Feedback",
                  ("op", "modpro.feedback", {}, True, "Send Feedback", "feedback", "visual"), s,
                  hint="A bug, an idea or praise. You see everything before it's sent")
    elif kind == "update":
        band = S(44, s)
        p.rr(x + 1, y + h - band - 1, w - 2, band, r - 1, p._mix(hx(BRAND), col("pop"), 0.20))
        p.rr(x + 1, y + h - band - 1, w - 2, r, 0, p._mix(hx(BRAND), col("pop"), 0.20))
        lg = S(24, s)
        _draw_logo(x + pad, y + h - band + (band - lg) // 2 - 1, lg, False)
        nv = SUP.update.get("version", "")
        p.text(x + pad + lg + S(8, s), y + h - band // 2 - S(4, s), f"Mako v{nv} is ready", fm, col("txt"), bold=True)
        notes = (SUP.update.get("notes") or "Faster, steadier, nicer: see the changelog").strip()
        lines = p.wrap(notes, fs, w - 2 * pad, 2)
        yy = y + h - band - S(18, s)
        for i, ln in enumerate(lines):
            p.text(x + pad, yy - i * S(14, s), ln, fs, col("label"))
        p.text(x + pad, yy - 2 * S(14, s) - S(2, s), f"You have {ver} · your settings are kept", fs, col("muted"))
        bh = S(26, s)
        bw = (w - 2 * pad - S(6, s)) // 2
        by = y + pad
        _card_btn(c, x + pad, by, bw, bh, "Later", ("a2_card", kind), s)
        _card_btn(c, x + pad + bw + S(6, s), by, bw, bh, "Update Now", ("a2_upd_install",), s, primary=True,
                  hint="Downloads and installs it · keep Blender open")
    else:
        title, items = _whats_new(ver)
        p.text(x + pad, top - S(12, s), f"What's new in {ver}", fm, col("txt"), bold=True)
        p.text(x + pad, top - S(28, s), _cut(title, fs, w - 2 * pad), fs, col("muted"))
        yy = top - S(48, s)
        tx_ = x + pad + S(12, s)
        room = w - 2 * pad - S(12, s)
        for line in items:                       # "Headline: the line": the headline set in bold
            head, rows = _wn_rows(line, fs, room, s)
            p.rr(x + pad, yy - S(1, s), S(6, s), S(6, s), S(3, s), hx(BRAND2))
            hw_ = 0
            if head:
                p.text(tx_, yy - S(2, s), head + ":", fs, col("txt"), bold=True)
                hw_ = int(math.ceil(p.tw(head + ": ", fs, bold=True)))
            for i, ln in enumerate(rows):        # whole words, never cut: the card grows instead
                p.text(tx_ + (hw_ if i == 0 else 0), yy - S(2, s) - i * S(14, s), ln, fs, col("label"))
            yy -= S(14, s) * max(len(rows), 1) + S(18, s)
        bh = S(26, s)
        _card_btn(c, x + pad, y + pad, S(84, s), bh, "See All", ("op", "modpro.tour", {"mode": 'WHATS_NEW'}, True,
                  "What's New", "play", "visual"), s, hint="The whole release on one card")
        _card_btn(c, x + w - pad - S(84, s), y + pad, S(84, s), bh, "Got It", ("a2_card", kind), s, primary=True)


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
    d[k] = (not d.get(k)) and bool(more_sections())   # every section has a tab; More stays shut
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
    st = P().state
    return (drawer(area), expanded(area), more_open(area), hist_open(), steps_on(),
            time.time() - st.get("hist_confirm", 0.0) < 3.0, st.get("hist_drag"), st.get("a2_card"),
            st.get("a2_extras", False), _live_sig())


def _live_sig():
    """What the panel shows from outside its own state: Blender's snapping (Shift Tab, the header) and the
    favorite sets (pill name, blue dot): a change redraws the cached panel image."""
    try:
        from . import snapbtn as SB, favsets as FS
        return (SB.sig(bpy.context), FS.state(bpy.context))
    except Exception:
        return None


def more_sections():
    return [k for k, _v in P().section_order() if k not in CAT_OF_SEC]


def tab_sections():
    return [sec for _k, sec, _n in ALL_CATS] + more_sections()


def shown_sections(context, area):
    p = P()
    opn = p._open_set(context, area=area)
    order = [k for k, _v in p.section_order()]
    shown = [k for k in order if k in opn and k not in p.state["float"] and k not in p.state["edge"]]
    if not shown and not opn:
        shown = [DEFAULT_SEC] if DEFAULT_SEC not in p.state["float"] and DEFAULT_SEC not in p.state["edge"] else []
    return shown


def sec_icon(sec):
    cat = CAT_OF_SEC.get(sec)
    return CAT_GLYPH.get(cat, cat) if cat else "sec_" + sec


def cat_hex(cat):
    """A tab's colour: the design category's, else its section's (saturated the same way)."""
    c_ = VI.cat_color(cat)
    if c_:
        return c_.lstrip("#")
    return VI.saturate(P().SEC_HEX.get(SEC_OF_CAT.get(cat, ""), "9ea4ad")).lstrip("#")


def sec_hex(sec):
    cat = CAT_OF_SEC.get(sec)
    if cat:
        return cat_hex(cat)
    return VI.saturate(P().SEC_HEX.get(sec, "9ea4ad")).lstrip("#")


def fav_hex(sec_title):
    t = (sec_title or "").split("·")[0].strip().lower()
    for _k, sec, name in ALL_CATS:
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

def _pivot_h(context, area, s, nocaps=None):
    if nocaps is None:
        nocaps = "nocaps" in flags(area)
    if nocaps:                               # a short view: the buttons only (their names stay in the tooltips)
        return 2 * S(PV_PAD, s) + 2 * S(PV_BTN, s) + S(PV_ROWGAP, s)
    return (S(PV_PAD, s) + 2 * S(PV_BTN, s) + 2 * (S(2, s) + S(CAPTION_H, s)) + S(PV_ROWGAP, s) + S(2, s))


def _tiles(context, shown, extras=True):
    """[(sec, tile, family)] of the shown sections, as the A2 grid shows them. Each tab's tools come in labelled
    families in workflow order (newtools.LAYOUT), with the names, tips and homes of the panel catalog; Measure
    without its units (they are the settings strip) and its section cut (it is in Cuts). The Library's tiles are its
    material families and kits (_lib_tiles). extras=False leaves the "Extras" family out (hidden until the
    user opens it)."""
    out = []
    for sec in shown:
        if sec == LIB_SEC:
            out += _lib_tiles(context)
            continue
        rows = _rec_tiles(context, sec)
        if rows is None:
            continue
        if sec == "medida":
            rows = [r for r in rows if r[1]["idname"] not in SECTION_IDS and r[1].get("icon") not in UNIT_TILES]
        elif sec == "cortes" and "medida" not in shown:
            more = _rec_tiles(context, "medida") or []
            rows = rows + [("cortes", t, "Section view") for _s, t, _g in more if t["idname"] in SECTION_IDS]
        out += _arrange(context, sec, rows, extras)
    return out


# ---------------------------------------------------------------------------
# the panel catalog (newtools.py): names, families, tips, homes
# ---------------------------------------------------------------------------

def _cat():
    try:
        from . import newtools as NT
        return NT
    except Exception:
        return None


def tile_keys(t):
    """The catalog keys of a tile, most specific first (see newtools.py)."""
    idn = t["idname"]
    txt = t.get("orig", t.get("text", ""))
    pr = ",".join(f"{k}={v}" for k, v in sorted((t.get("props") or {}).items()))
    out = [f"{idn}#{txt}"]
    if t.get("icon"):
        out.append(f"{idn}@{t['icon']}")
    if pr:
        out.append(f"{idn}|{pr}")
    out.append(idn)
    return out


def tile_info(t):
    """(catalog key, name or None, tip or None) of a tile; (None, None, None) when the catalog doesn't know it."""
    NT = _cat()
    tips = getattr(NT, "TIPS", {}) if NT else {}
    for k in tile_keys(t):
        if k in tips:
            nm, tip = tips[k]
            return k, nm, tip
    return None, None, None


def _layout_index(sec):
    """{key: (family index, index in family, family)} of a section, and the family names in order."""
    NT = _cat()
    fams = (getattr(NT, "LAYOUT", {}) if NT else {}).get(sec, [])
    idx = {}
    for fi, (fam, keys) in enumerate(fams):
        for ki, k in enumerate(keys):
            idx.setdefault(k, (fi, ki, fam))
    return idx, [f for f, _k in fams]


def _home_ok(t, sec, NT):
    home = getattr(NT, "HOME", {}) if NT else {}
    h = home.get(t["idname"])
    return h is None or h == sec


def _arrange(context, sec, rows, extras=True):
    """One section's rows -> [(sec, tile, family)] in the catalog's order, renamed, with each tile's tip and the
    hint of the group it came from (shown while it can't run). Tools that live in another tab (HOME) are left out,
    tools PLACEd here from another tab come in."""
    NT = _cat()
    place = getattr(NT, "PLACE", {}) if NT else {}
    skip = getattr(NT, "SKIP", set()) if NT else set()
    keep = [(t, g) for _s, t, g in rows if _home_ok(t, sec, NT) and place.get(t["idname"], sec) == sec
            and not any(k in skip for k in tile_keys(t))]
    for idn, to in place.items():           # tools moved here from their sidebar section
        if to != sec:
            continue
        for osec in SECTIONS:
            if osec == sec or osec == "biblioteca":
                continue
            rec = P()._cache_rec(context, osec)
            if not rec["ready"]:
                continue
            for title, _ic, tiles in rec["groups"]:
                keep += [(t, "") for t in tiles if t["idname"] == idn and all(t is not k[0] for k in keep)]
    idx, fams = _layout_index(sec)
    nf = len(fams)
    xi = fams.index("Extras") if "Extras" in fams else None
    out, seen = [], set()
    for i, (t, g) in enumerate(keep):
        key, nm, tip = tile_info(t)
        fi, ki, fam = next((idx[k] for k in tile_keys(t) if k in idx), (None, None, None))
        if fi is None:                       # not in the layout: "More", after the families, before Extras
            fi, ki, fam = (xi if xi is not None else nf) - 0.5, i, "More"
        if fam == "Extras" and not extras:
            continue
        nt = dict(t)
        nt["orig"] = t.get("orig", t["text"])
        if nm:
            nt["text"] = nm
        if tip:
            nt["tip"] = tip
        _head, hint = P().split_title(g) if g else ("", "")
        if hint:
            nt["hint"] = hint
        nt["ckey"] = key
        sig = (nt["idname"], tuple(sorted((a, str(b)) for a, b in nt["props"].items())))
        if sig in seen:
            continue
        seen.add(sig)
        out.append(((fi, ki, i), (sec, nt, fam)))
    out.sort(key=lambda r: r[0])
    return [r[1] for r in out]


def is_extra(row):
    return row[2] == "Extras"


def pin_rank(row):
    """Where a tile sits in the two-row grid: its place in PINNED, else after the pinned ones."""
    NT = _cat()
    pins = (getattr(NT, "PINNED", {}) if NT else {}).get(row[0], [])
    for k in tile_keys(row[1]):
        if k in pins:
            return pins.index(k)
    return len(pins) + 1


def tab_purpose(sec):
    if sec == LIB_SEC:
        return lib_purpose(bpy.context)
    NT = _cat()
    return (getattr(NT, "TAB_PURPOSE", {}) if NT else {}).get(sec, "")


def extras_open():
    return bool(P().state.get("a2_extras", False))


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


def _items_tools(item):
    if item[0] == "xtra":                   # the Extras toggle: no tool of its own
        return []
    return list(item[2]) if item[0] == "units" else [item[2]]


def _tools_in(item):
    if item[0] == "xtra":
        return 0
    return len(item[2]) if item[0] == "units" else 1


def _flow(items, max_rows=None, reserve_last=False, grouped=False):
    """Places items on the 6-column grid: [(item, col, row)], and {row: group title} of the rows that start a new
    group (grouped: every group after the first starts on a new row under its micro-label). With max_rows, stops
    so that the last cell of the last row stays free (for "+N")."""
    out, heads, col_, row = [], {}, 0, 0
    last_g = None
    for it in items:
        span = it[4]
        g = it[3]
        if grouped and last_g is None and g and not out:      # the first family is labelled too
            heads[0] = g
        if grouped and last_g is not None and g != last_g:
            if col_ > 0:
                col_, row = 0, row + 1
            heads[row] = g
        last_g = g
        if col_ + span > COLS:
            col_, row = 0, row + 1
        if max_rows is not None:
            if row >= max_rows:
                break
            if reserve_last and row == max_rows - 1 and col_ + span > COLS - 1:
                break
        out.append((it, col_, row))
        col_ += span
    return (out, heads) if grouped else out


def _grid_model(context, area, s):
    """What the tool area shows and how tall it is: dict(items placed, group heads, more cell, rows, strip...)."""
    p = P()
    shown = shown_sections(context, area)
    every_tile = _tiles(context, shown)
    core = [r for r in every_tile if not is_extra(r)]
    extra = [r for r in every_tile if is_extra(r)]
    exp = expanded(area)
    if exp:                                 # every tool, in its labelled family; Extras only once opened
        tiles = core + (extra if extras_open() else [])
    else:                                   # two rows: each tab's essentials first (newtools.PINNED)
        order = {sec: i for i, sec in enumerate(shown)}
        tiles = [r for _k, r in sorted(((order.get(r[0], 0), pin_rank(r), i), r) for i, r in enumerate(core))]
    items = _items(tiles)
    if exp and extra:                       # the Extras toggle closes the expanded grid
        items.append(("xtra", extra[0][0], len(extra), "Extras", 1))
    n_tools = len(core)
    units = _unit_tiles(context, shown)
    strip = "units" if units and shown == ["medida"] else \
        ("steps" if shown == ["retopo"] and steps_on() and not exp else None)
    max_rows = 1 if strip else 2
    plain = _flow(items)
    overflow = ((plain[-1][2] + 1) if plain else 0) > max_rows
    every, heads_all = _flow(items, grouped=True)
    more_cell = None
    heads = {}
    if overflow and not exp:
        placed = _flow(items, max_rows, reserve_last=True)
        hidden = n_tools - sum(_tools_in(it) for it, _c, _r in placed)
        more_cell = (COLS - 1, max_rows - 1, f"+{hidden}", "More")
    else:
        placed, heads = every, heads_all
        if not overflow:
            heads = {}
            placed = plain
        else:                              # expanded: "Less" after the last one
            last = placed[-1]
            c_, r_ = last[1] + last[0][4], last[2]
            if c_ >= COLS:
                c_, r_ = 0, r_ + 1
            more_cell = (c_, r_, "\u2212", "Less")
    rows = max([r for _i, _c, r in placed] + ([more_cell[1]] if more_cell else []) + [-1]) + 1
    strip_h = S(STEPS_H + 8, s) if strip else 0
    area_h = S(FIXED_H, s)          # the Library too (its tiles, no classic block under the grid)
    if exp and rows:
        area_h = max(area_h, strip_h + _rows_h(rows, heads, s))
    h = area_h + S(4, s) + S(NOTE_H, s)
    return {"shown": shown, "tiles": tiles, "core": core, "extra": extra, "placed": placed, "more": more_cell, "rows": rows, "strip": strip,
            "heads": heads, "units": units, "height": h, "only_lib": False, "lib": False,
            "area_h": area_h, "strip_h": strip_h}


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


_avail = {}             # area -> the height the panel may take in its view (panel.py sets it before measuring)
_flags = {}             # area -> what the panel folds to give the tools a row: nofavs, nocaps, tabs, nohist
_CUR = set()            # the flags of the viewport being drawn
TAB_H_COMPACT = 30      # the tab row without its labels (a short view)
SQUEEZE = ("nofavs_empty", "nocaps", "tabs", "nohist", "nofavs", "nopivot")   # (favorites also run on 1–8;
#                                                         the last resort, a very short view: the Pivot card gives way)


def set_avail(area, h):
    _avail[_akey(area)] = h


def flags(area):
    return _flags.get(_akey(area), set())


def _tab_h(s):
    return S(TAB_H_COMPACT if "tabs" in _CUR else TAB_H, s)


def tab_rows(s, compact=False):
    """Height of the tab block: two rows, plus any More cell left over."""
    return 2 * S(TAB_H_COMPACT if compact else TAB_H, s)


def blocks(context, area, s, avail=None):
    """The panel's blocks top to bottom: [(name, height)], whole pixels. In a view too short for them all, the
    chrome folds (an empty favorites row goes, the Pivot captions, the tab labels, the History bar) until the
    tools get at least one row: the grid is what the panel is for."""
    p = P()
    av = avail if avail is not None else _avail.get(_akey(area))
    fl = set()
    out = _blocks(context, area, s, fl)
    if av and not p._minimised(area) and any(n == "grid" for n, _h in out):
        from . import library as L
        try:
            no_favs = not any(e is not None for e in L.favourites(context))
        except Exception:
            no_favs = False
        row = S(TILE_H + 8, s)

        def need(bl):
            g = sum(h for n, h in bl if n != "grid")
            gh = next(h for n, h in bl if n == "grid")
            return g + min(gh, row) + S(GAP, s) * (len(bl) - 1) + S(M, s)
        for step in SQUEEZE:
            if need(out) <= av:
                break
            if step == "nofavs_empty":
                if not no_favs:
                    continue
                step = "nofavs"
            fl.add(step)
            out = _blocks(context, area, s, fl)
    _flags[_akey(area)] = fl
    return out


def _blocks(context, area, s, fl):
    p = P()
    ui = context.window_manager.modpro_ui
    iw = panel_width(area, s) - 2 * S(M, s)
    out = [("head", S(HEAD_TOP + HEAD, s) + (S(STATUS_H, s) if status_line() else 0))]
    if ui.pivot_bar and "nopivot" not in fl:
        out.append(("pivot", _pivot_h(context, area, s, "nocaps" in fl)))
    if p._minimised(area):
        return out
    if context.active_object is not None and not ui.hud_enabled:
        out.append(("hud_off", S(28, s)))
    if "nofavs" not in fl:
        out.append(("favs", S(FAV, s)))
    out.append(("tabs", tab_rows(s, "tabs" in fl)))
    _c, ch = _chips(context, area, iw, s)
    if ch:
        out.append(("chips", ch))
    out.append(("grid", _grid_model(context, area, s)["height"]))
    if p.live_settings(context.active_object) is not None:
        out.append(("live", int(math.ceil(p._live_height(context, s)))))
    if "nohist" not in fl:
        out.append(("hist", _hist_h(context, iw, s)))
    return out


STATUS_H = 16          # the "up to date" line under the header (a few seconds after Check for updates)
STATUS_S = 4.0


def status_line():
    """("ok" | "info", text) while the header's status line shows, else None."""
    st = P().state.get("a2_status")
    if st and time.time() - st[0] < STATUS_S:
        return st[1], st[2]
    return None


def set_status(kind, text):
    p = P()
    p.state["a2_status"] = (time.time(), kind, text)
    try:
        p._anim_redraw(STATUS_S + 0.1)
    except Exception:
        pass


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
    o = p._hist_obj(context)
    if not hist_open() or o is None:
        return S(HIST_H, s)
    if o.type == 'CURVE':
        return _curve_card_h(context, o, s)
    return _hist_card_h(context, o, s)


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
    if is_lib_drawer(d):                # the Materials drawer fits inside the box by itself (_lib_drawer_rect)
        return 0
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
    return max(h, _drawer_need(context, area, bl, s), _card_need(context, area, bl, s))


def min_height(context, area, s):
    context = _full(context)
    bl = [b for b in blocks(context, area, s) if b[0] in ("head", "pivot")]
    h = sum(h for _n, h in bl) + S(GAP, s) * (len(bl) - 1) + S(M, s)
    return max(h, _drawer_need(context, area, bl, s), _card_need(context, area, bl, s))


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


_dash_batches = {}


def _dash_segs(w, h, r, s):
    pts = hud._g2_outline(0.0, 0.0, w, h, r)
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
                segs += [(ax + (bx - ax) * t / L, ay + (by - ay) * t / L),
                         (ax + (bx - ax) * (t + step) / L, ay + (by - ay) * (t + step) / L)]
            t += step
            left -= step
            if left <= 1e-6:
                on_ = not on_
                left = dash if on_ else gap_
    return segs


def _dashed(x, y, w, h, r, c, s):
    """A dashed rounded outline (an empty favorite slot): every dash in one batch, built once per size and moved
    into place (it was one batch per dash, ~300 a frame)."""
    k = (round(w, 1), round(h, 1), round(r, 1), round(s, 3))
    b = _dash_batches.get(k)
    sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    if b is None:
        if len(_dash_batches) > 256:
            _dash_batches.clear()
        b = _dash_batches[k] = batch_for_shader(sh, 'LINES', {"pos": _dash_segs(k[0], k[1], k[2], s)})
    vp = gpu.state.viewport_get()
    gpu.state.blend_set('ALPHA')
    with gpu.matrix.push_pop():
        gpu.matrix.translate((x, y))
        sh.bind()
        sh.uniform_float("viewportSize", (vp[2], vp[3]))
        sh.uniform_float("lineWidth", 1.0)
        sh.uniform_float("color", c)
        b.draw(sh)


SHADOW_N = 8


def elevation(x, y, w, h, r, s, level=1.0, alpha=1.0):
    """The soft outer drop shadow of a raised card: SHADOW_N widening rounded rects, packed toward the card so the
    falloff is close to a blur (~14 px at 1x for the panel, level scales it down for drawers / cards), 3 px down,
    ~30 % black next to the card. Drawn into the panel's cached image (no cost per frame, slides with it)."""
    p = P()
    blur, dy = 14.0 * s * level, 3.0 * s * level
    peak = 0.30 * alpha
    n = max(SHADOW_N, int(blur / 1.4))              # layers ~1.5 px apart at the soft end: no rings at 2x
    a = 1.0 - (1.0 - peak) ** (1.0 / n)             # every layer the same: n of them make the peak
    for i in range(n, 0, -1):
        g = blur * (i / n) ** 1.6                   # more layers close to the card: a soft, blur-like edge
        p.rr(x - g, y - g - dy, w + 2 * g, h + 2 * g, r + g, (0, 0, 0, a))


def relief(x, y, w, h, r, s, level=1.0):
    """The inner light of a raised card (inside its 1 px border): a faint shade along the bottom edge, so it reads
    lit from above (the 1 px top highlight is drawn by each card)."""
    hh = max(4, S(14 * level, s))
    if h > 2 * hh and w > 2 * r:
        _rr_grad(x + 1, y + 1, w - 2, hh, max(r - 1, 0), (0, 0, 0, 0.0), (0, 0, 0, 0.10))


def _card(x, y, w, h, r, fill, line=None):
    """A card with a 1 px border (or none)."""
    p = P()
    if line is None:
        p.rr(x, y, w, h, r, fill)
    else:
        p.rr(x, y, w, h, r, line)
        p.rr(x + 1, y + 1, w - 2, h - 2, max(r - 1, 0), fill)


HOVER_FADE = 0.09        # seconds: a hovered button eases into its brand-tinted hover look


def _hover_k():
    """0..1: how far the hovered control has faded into its hover look (panel.py sets it per draw)."""
    return P().state.get("a2_hover_k", 1.0)


def _hover_fill(under=None):
    """Hover: a soft brand tint over the button (~14 %), its edge a little toward the brand."""
    p = P()
    k = _hover_k()
    under = under or col("hover")
    return p._mix(hx(BRAND), under, 0.14 * k), p._mix(hx(BRAND), col("hover_line"), 0.40 * k)


def _hover_card(x, y, w, h, r):
    f, e = _hover_fill()
    _card(x, y, w, h, r, f, e)


def _btn(x, y, w, h, r, hov, on_=False, accent=None, s=1.0, ok=True):
    """A neutral button: visible edge at rest, brand-tinted on hover, neutral-bright when on."""
    if on_:
        _card(x, y, w, h, r, col("active"), col("hover_line"))
    elif hov and ok:
        _hover_card(x, y, w, h, r)
    else:
        _card(x, y, w, h, r, col("btn"), col("border"))
    if not on_:                             # machined: a 1 px highlight along the top edge
        P().rr(x + r, y + h - 2, w - 2 * r, 1, 0, (1, 1, 1, 0.05))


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


_cut_cache = {}


def _cut(txt, size, room, bold=False):
    """txt, or as much of it as fits room followed by "…" (cached: labels are cut every frame)."""
    k = (txt, size, int(room), bold)
    got = _cut_cache.get(k)
    if got is not None:
        return got
    p = P()
    out = txt
    if p.tw(txt, size, bold=bold) > room:
        while out and p.tw(out.rstrip() + "…", size, bold=bold) > room:
            out = out[:-1]
        out = out.rstrip() + "…"
    if len(_cut_cache) > 4096:
        _cut_cache.clear()
    _cut_cache[k] = out
    return out


_lines_cache = {}


def _label_lines(txt, room, s, hard=None):
    """Cached _label_lines_ (the names are measured once per text, room and scale, not every frame)."""
    k = (txt, room, s, hard)
    got = _lines_cache.get(k)
    if got is None:
        got = _label_lines_(txt, room, s, hard)
        if len(_lines_cache) > 4096:
            _lines_cache.clear()
        _lines_cache[k] = got
    return got


def _label_lines_(txt, room, s, hard=None):
    """A tile's name: 10 px, at most two lines (the most even break that fits, also after a hyphen or a slash).
    A line wider than room is set a touch tighter (see _fit_spacing) up to hard, then cut with "…".
    Returns ([(line, tracking)], size)."""
    import re
    p = P()
    size = S(FS_SM, s)
    hard = room if hard is None else hard
    if p.tw(txt, size) <= room:
        return [(txt, 0.0)], size
    single = " " not in txt and "-" not in txt and "/" not in txt
    if single:
        sp = _fit_spacing(txt, size, hard, s)
        if sp is not None:
            return [(txt, sp)], size
        # one long word (Circularize): break it on two lines with a hyphen, between syllables when it can
        vow = set("aeiouyAEIOUY")
        best = None
        for k in range(3, len(txt) - 2):
            l1, l2 = txt[:k] + "-", txt[k:]
            s1, s2 = _fit_spacing(l1, size, hard, s), _fit_spacing(l2, size, hard, s)
            if s1 is None or s2 is None:
                continue
            syl = txt[k - 1] in vow and txt[k] not in vow         # Circu-larize, not Circul-arize
            cost = max(p.tw(l1, size), p.tw(l2, size)) - 6 * syl
            if best is None or cost < best[0]:
                best = (cost, [(l1, s1), (l2, s2)])
        if best:
            return best[1], size
        return [(_cut(txt, size, hard), 0.0)], size
    toks = [t for t in re.split(r"(?<=[ /\-])", txt) if t]       # break after spaces, hyphens and slashes
    best = None
    for k in range(1, len(toks)):
        l1, l2 = "".join(toks[:k]).rstrip(), "".join(toks[k:]).strip()
        s1, s2 = _fit_spacing(l1, size, hard, s), _fit_spacing(l2, size, hard, s)
        if s1 is None or s2 is None:
            continue
        cost = max(p.tw(l1, size), p.tw(l2, size)) + 40 * (s1 < 0) + 40 * (s2 < 0)   # prefer no tightening
        if best is None or cost < best[0]:
            best = (cost, [(l1, s1), (l2, s2)])
    if best:
        return best[1], size
    lines = p.wrap(txt, size, room, 2)
    return [(_cut(ln, size, hard), 0.0) for ln in lines], size


# short names for the tiles of a group whose title already says it (the tooltip keeps the full name)
SHORT_NAMES = {
    # names say what they act on ("Add Sheet", not "Add"): a short verb alone reads as a bug
    "medida": {"Show/Hide": "Show Sheet", "Sheet Real Scale": "Real Scale", "Built on Sheet": "Build On",
               "Bake Sheet Scale": "Bake Scale"},
    "retopo": {"Relax on Surface": "Relax", "Stick to Surface": "Stick", "Mirror (keep IDs)": "Mirror IDs",
               "Edit Edge Flow": "Edge Flow"},
    "section": {"Flip Side": "Flip", "Show / Hide": "Show", "Cut Outline": "Outline", "Remove Cut": "Remove"},
    "criar": {"Spline Rectangle": "Rectangle", "Spline Circle": "Circle", "Spline Ellipse": "Ellipse",
              "Spline Star": "Star", "Spline Freehand": "Freehand"},
}


def _fit_spacing(txt, size, room, s):
    """The tracking that brings txt into room: 0 when it fits, a small negative one (at most 0.6 px a gap at
    UI scale 1, so the word stays easy to read) when that is enough, else None."""
    w = P().tw(txt, size)
    if w <= room:
        return 0.0
    sp = (room - w) / max(len(txt) - 1, 1)
    return sp if sp >= -0.6 * s else None


def _tile_name(sec, t, group=""):
    if t.get("orig") is not None and t["text"] != t["orig"]:      # the catalog's name (newtools.TIPS)
        return t["text"]
    nm = t.get("orig", t["text"])
    if group == "Section view":
        return SHORT_NAMES["section"].get(nm, nm)
    return SHORT_NAMES.get(sec, {}).get(nm, nm)


def _tile_glyph(sec, t):
    """The vector icon of a tile: its own glyph (newtools.GLYPHS by catalog key, then by its sidebar name), else
    the section's glyph."""
    NT = _cat()
    gl = getattr(NT, "GLYPHS", {}) if NT else {}
    for k in tile_keys(t):
        if k in gl and VI.has(gl[k]):
            return gl[k]
    return VI.for_tile(t.get("icon"), t.get("orig", t["text"])) or (sec_icon(sec) if VI.has(sec_icon(sec)) else None)


def _is_spline(t):
    return t["text"].startswith("Spline ")


def _tool_icon(name, cx, cy, size, c, bg, spline=False, s=1.0):
    """A tool's vector icon; spline variants carry a small curve badge on their top-right corner (knocked out of
    the tile so it never touches the glyph's strokes)."""
    if not _icon(name, cx, cy, size, c):
        return False
    if spline and VI.has("badge_spline"):
        d = S(11, s)
        bx = int(round(cx + size / 2 - d / 2 + S(2, s)))
        by = int(round(cy + size / 2 - d / 2 + S(2, s)))
        P().rr(bx - S(1, s), by - S(1, s), d + S(2, s), d + S(2, s), (d + S(2, s)) / 2, bg)
        VI.draw("badge_spline", bx, by, d, c, width=max(1.25, 1.25 * s))
    return True


_key_cache = {"t": 0.0, "map": {}}


def key_for(idname, props=None):
    """The keyboard shortcut of a tool in the 3D view (user keymap first), "" when it has none. Cached 2 s."""
    now = time.time()
    if now - _key_cache["t"] > 2.0:
        m = {}
        try:
            kcs = bpy.context.window_manager.keyconfigs
            for kc in (kcs.addon, kcs.user):
                if kc is None:
                    continue
                for km_name in ("3D View", "Mesh", "Object Mode", "3D View Generic"):
                    km = kc.keymaps.get(km_name)
                    if km is None:
                        continue
                    for kmi in km.keymap_items:
                        if kmi.active and kmi.idname and kmi.type not in {'NONE', 'MOUSEMOVE'}:
                            try:
                                m.setdefault(kmi.idname, kmi.to_string())
                            except Exception:
                                pass
        except Exception:
            pass
        _key_cache.update(t=now, map=m)
    return _key_cache["map"].get(idname, "")


def _first_sentence(desc):
    d = (desc or "").split("\n")[0].strip()
    for sep in (". ", " · ", ": "):
        if sep in d and d.index(sep) > 12:
            d = d[:d.index(sep)]
            break
    return d.rstrip(".")


def _hover_tool(title, job, key="", warn=False):
    """What the tip line under the grid shows while a tool is hovered (set while drawing, read right after)."""
    P().state["a2_hov_tool"] = (title, job, key, warn)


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
    # shadow (soft, lighter when docked to an edge), body, edge, inner relief, the 1 px highlight along the top
    r = S(R_XL, s)
    elevation(x, y, w, h, r, s, 1.0, 0.65 if p._dock_of(area) in {'LEFT', 'RIGHT'} else 1.0)
    p.rr(x, y, w, h, r, col("border"))
    _rr_grad(x + 1, y + 1, w - 2, h - 2, r - 1, col("panel_top", 0.985), col("panel", 0.985))
    relief(x, y, w, h, r, s)
    p.rr(x + r, top - 2, w - 2 * r, 1, 0, (1, 1, 1, 0.05))

    p.state["a2_hov_tool"] = None          # set by whatever is hovered while drawing (read by the tip line)
    bl = blocks(context, area, s)
    _CUR.clear()
    _CUR.update(flags(area))
    total = sum(hh for _n, hh in bl) + S(GAP, s) * (len(bl) - 1) + S(M, s)
    over = max(0, total - h)
    spill = over - sum(hh for n_, hh in bl if n_ == "grid") > 0
    x0, iw = x + S(M, s), w - 2 * S(M, s)
    yy = top
    scroll_info = None
    n_hits0 = len(c.hits)
    # an open drawer has the focus: nothing else in the panel lights up under the mouse
    dr_rect = _drawer_rect(context, area, bl, x0, top, iw, s)
    c.occ = (x, y, w, h) if dr_rect is not None else None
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
    n_layer = len(c.hits)                    # hits from here on belong to the popover (drawer / card) layer
    if dr_rect is not None:
        # focus: the whole panel dims, only its trigger (lit, selected) and the drawer stay bright
        lib_dr = is_lib_drawer(dr_rect[4])      # the Library's Materials drawer lies over the grid, no flyout
        trig = None if lib_dr else _trigger_rect(c.hits[n_hits0:n_layer], dr_rect[4])
        dr_rect, side = (dr_rect, 'B') if lib_dr else _flyout(context, region, area, (x, y, w, h), trig, dr_rect, s)
        p.rr(x + 1, y + 1, w - 2, h - 2, S(R_XL, s) - 1, col("panel", 0.62))
        if trig is not None and DRAWER_ANCHOR.get(dr_rect[4]) is None:     # a Pivot trigger: drawn lit again
            _relight(context, area, trig, x0, top, iw, bl, s)
        c.top = True
        (_draw_lib_drawer if lib_dr else _draw_drawer)(context, c, area, dr_rect, s)
        _notch(dr_rect, side, trig, s)
        c.top = False
    if p.state.pop("a2_whatsnew_pending", False) and not card(area):
        set_card(area, "whatsnew")
    cd_rect = _card_rect(context, area, bl, x0, top, iw, s)
    if cd_rect is not None:
        n_c = n_layer = len(c.hits)
        p.rr(x + 1, y + 1, w - 2, cd_rect[1] + cd_rect[3] - y, S(R_XL, s) - 1, col("panel", 0.6))
        c.hits[n_hits0:n_c] = [hh_ for hh_ in c.hits[n_hits0:n_c] if hh_[1] + hh_[3] > cd_rect[1] + cd_rect[3] + S(4, s)]
        c.top = True
        _draw_card(context, c, area, cd_rect, s)
        c.top = False
        dr_rect = cd_rect[:4] + (cd_rect[4], [])
    if spill or (dr_rect is not None and dr_rect[1] < y):
        kept = []
        for hx_, hy, hw, hh_, act in c.hits[n_hits0:n_layer]:     # the panel's own: inside its edge
            x1, y1 = max(hx_, x), max(hy, y)
            x2, y2 = min(hx_ + hw, x + w), min(hy + hh_, y + h)
            if x2 > x1 and y2 > y1:
                kept.append((x1, y1, x2 - x1, y2 - y1, act))
        c.hits[n_hits0:n_layer] = kept     # a drawer / card hanging past the panel's edge keeps all of its clicks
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
    """The fin glyph in the brand gradient (no tile behind it); the badge when the glyph is missing."""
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
        _tip(f"{PRODUCT} {ver}", "Click: keep only the header and the Pivot buttons" if not p._minimised(area)
             else "Click: bring the tools back", x0, by)
    # wordmark: WORDMARK in tracked caps (+ WORDMARK_SUB lighter, when set)
    fs = S(FS_MD, s)
    wx = x0 + hb + S(4, s)
    bl_ = base(by, hb, fs)
    # a narrow panel (small view) keeps its five buttons whole: the second word, then the wordmark, give way first
    room = (x + w - S(M, s) - 5 * hb - 4 * S(4, s)) - S(6, s) - wx
    sp_ = S(1.5, s) or 1
    wm = sum(p.tw(ch, fs, bold=True) for ch in WORDMARK) + sp_ * (len(WORDMARK) - 1)
    wm_w = int(math.ceil(wm)) + (S(4, s) + int(math.ceil(p.tw(WORDMARK_SUB, fs))) if WORDMARK_SUB else 0)
    if wm_w <= room:
        p.text(wx, bl_, WORDMARK, fs, col("txt"), bold=True, spacing=sp_)
        if WORDMARK_SUB:
            p.text(wx + int(math.ceil(wm)) + S(4, s), bl_, WORDMARK_SUB, fs, col("label"))
    elif wm <= room:
        p.text(wx, bl_, WORDMARK, fs, col("txt"), bold=True, spacing=sp_)
        wm_w = int(math.ceil(wm))
    else:
        wm_w = 0
    if wm_w and c.hit(wx, by, wm_w, hb, ("a2_card", "about"), clipped=False):
        _tip(f"{PRODUCT} {ver}", "Click: About · what's new, shortcuts, updates", wx, by)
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
                                    "Command palette: any tool by name · Alt Space (classic search: Ctrl Shift Space)")):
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
        if SUP.update["state"] == "available" and SUP.is_newer(SUP.update.get("version", "")):
            set_card(area, "update")                  # the branded card (headline from the release notes)
        else:
            set_status("ok", f"Mako is up to date · {ver}")
    st_ = status_line()
    if st_ is not None:                               # a 10 px line under the header, never cut by the panel's edge
        fs_ = S(FS_SM, s)
        ly_ = by - S(STATUS_H, s)
        cc_ = hx("3ecf8e") if st_[0] == "ok" else hx(BRAND2)
        p.rr(x0 + S(4, s), ly_ + S(STATUS_H, s) // 2 - S(3, s), S(6, s), S(6, s), S(3, s), cc_)
        p.text(x0 + S(14, s), base(ly_, S(STATUS_H, s), fs_), _cut(st_[1], fs_, w - 2 * S(M, s) - S(14, s)), fs_,
               col("label"))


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
    avail = st == "available" and SUP.is_newer(SUP.update.get("version", ""))   # never an older release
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
       "Snap": ("magnet: on / off · target: what it snaps to", "Shift Tab"),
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
            _snap_spec(context, dr),
            ("Flatten", None, None, "flatten", dr == "flatten" and edit, edit, "Flatten",
             "Press the selected points flat: Auto, View, a world or a local axis" if edit
             else "Flattens points: Edit Mode only (Tab)"),
            ("Gizmo", None, None, "gizmo", dr == "gizmo", True, "Gizmo axes",
             "Fit, Normal, Local or Global axes for the move / scale gizmo"),
            ("Align", None, None, "align", dr == "align" or (not edit and (ui.align_x or ui.align_y or ui.align_z)),
             True, "Align & Spread" if not edit else "Flatten & Level",
             "Line the selected parts up or lay them in a row, live · one-click tools: the Align tab" if not edit else
             "In Edit Mode, aligning points flattens them: world or local axes, Min / Mid / Max")]
    return row1, row2


def _snap_spec(context, dr):
    from . import snapbtn as SB
    st = SB.state(context)
    if not st["ok"]:
        desc = "Snap works in Object and Edit Mode"
    elif st["live"]:
        desc = "Live holds the snap (Face Project) · stop Live to change the target"
    else:
        desc = "Magnet: on / off (Shift Tab) · target: what it snaps to · Alt+click: next target"
    return ("Snap", None, ("snap_toggle",), "snap", st["on"], st["ok"], "Snap", desc)


def _snap_glyph(kind, cx, cy, size, c, s=1.0):
    """Small drawn glyphs for the snap targets (like Blender's: a dot on a corner, an edge, a face…)."""
    p = P()
    h = size / 2
    lw = max(1.2, size / 8)
    dim = (c[0], c[1], c[2], c[3] * 0.45)

    def dot(x_, y_, r_):
        r_ = max(1.5, r_)
        p.rr(int(round(x_ - r_)), int(round(y_ - r_)), int(round(2 * r_)), int(round(2 * r_)), r_, c)

    if kind == "Vertex":
        p._aa_line([(cx - h, cy - h), (cx - h, cy + h), (cx + h, cy + h)], dim, lw, closed=False)
        dot(cx - h, cy + h, lw * 1.3)
    elif kind == "Edge":
        p._aa_line([(cx - h, cy - h), (cx + h, cy + h)], c, lw * 1.2, closed=False)
    elif kind == "Edge Center":
        p._aa_line([(cx - h, cy - h), (cx + h, cy + h)], dim, lw, closed=False)
        dot(cx, cy, lw * 1.5)
    elif kind == "Perpendicular":
        p._aa_line([(cx - h, cy - h), (cx + h, cy - h)], dim, lw, closed=False)
        p._aa_line([(cx, cy - h), (cx, cy + h)], c, lw, closed=False)
    elif kind == "Face":
        p.rr(int(cx - h), int(cy - h), int(2 * h), int(2 * h), 1, (c[0], c[1], c[2], c[3] * 0.3))
        p._aa_line([(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)], c, lw)
    elif kind in ("Face Project", "Face Nearest"):
        p._aa_line([(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h * 0.2), (cx - h, cy + h * 0.2)], c, lw)
        if kind == "Face Project":
            p._aa_line([(cx, cy + h * 0.2), (cx, cy + h)], c, lw, closed=False)
        else:
            dot(cx, cy + h * 0.7, lw * 1.2)
    elif kind in ("Increment", "Grid"):
        for i in (-1, 1):
            p._aa_line([(cx + i * h / 2, cy - h), (cx + i * h / 2, cy + h)], c, lw * 0.85, closed=False)
            p._aa_line([(cx - h, cy + i * h / 2), (cx + h, cy + i * h / 2)], c, lw * 0.85, closed=False)
        if kind == "Grid":
            dot(cx + h / 2, cy + h / 2, lw * 1.2)
    elif kind == "Volume":
        _ring(cx, cy, h, 0, 2 * math.pi, c, lw)
        dot(cx, cy, lw * 1.1)


def _draw_snap(context, c, area, geo, s, b):
    """[magnet | target]: the magnet turns snapping on / off (brand when on, amber while Live holds it); the
    target shows what it snaps to (+N for more) and opens the Snap drawer; Alt+click there: next target."""
    p = P()
    from . import snapbtn as SB
    st = SB.state(context)
    ok, on_ = st["ok"], st["on"]
    live = st["live"] and on_
    bx, by, bw, bh = geo["snap"]
    lx, _y, lw_, _h = geo["snap_l"]
    rx, _y, rw, _h = geo["snap_r"]
    c.hit(bx, by, bw, bh, ("a2_drawer", "snap"), clipped=False)        # right-click anywhere on it: the drawer
    hl = c.hit(lx, by, lw_, bh, ("snap_toggle",), clipped=False)
    hr = c.hit(rx, by, rw, bh, ("a2_drawer", "snap"), clipped=False)
    open_ = drawer(area) == "snap"
    r = S(R_MD, s)
    ins = S(2, s)
    _card(bx, by, bw, bh, r, col("btn"), col("border"))
    if live:
        _card(lx + ins, by + ins, lw_ - 2 * ins, bh - 2 * ins, S(R_SM, s), p._mix(hx(G["warn"]), col("btn"), 0.18),
              hx(G["warn"], 0.9))
    elif on_ and ok:
        _sel_card(lx + ins, by + ins, lw_ - 2 * ins, bh - 2 * ins, S(R_SM, s))
    elif hl and ok:
        p.rr(lx + ins, by + ins, lw_ - 2 * ins, bh - 2 * ins, S(R_SM, s), _hover_fill()[0])
    if open_:
        _sel_card(rx + 1, by + ins, rw - ins - 1, bh - 2 * ins, S(R_SM, s))
    elif hr and ok:
        p.rr(rx + 1, by + ins, rw - ins - 1, bh - 2 * ins, S(R_SM, s), _hover_fill()[0])
    else:
        p.rr(rx, by + S(7, s), 1, bh - 2 * S(7, s), 0, col("border"))
    mc = col("off_icon") if not ok else (col("txt") if (on_ or hl) else col("label"))
    _icon("Snap", lx + lw_ / 2, by + bh / 2, S(ICON_PV, s), mc)
    els = st["els"] or ["INCREMENT"]
    kind = "Face Project" if live else SB.GLYPH.get(els[0], "Vertex")
    if not ok:
        tc = col("off_icon", 0.7)
    elif live:
        tc = hx(G["warn"])
    else:
        tc = hx(BRAND2) if on_ else col("muted")
    gs = S(10, s)
    more = len(els) - 1 if not live else 0
    gx_ = rx + rw / 2 - (S(2, s) if more else 0)
    _snap_glyph(kind, gx_, by + bh / 2 + (S(1, s) if more else 0), gs, tc, s)
    if more:
        p.text(rx + rw - S(3, s), by + S(4, s), f"+{more}", S(FS_XS, s), tc, 'R', bold=True)
    _corner_mark(bx, by, bw, s, col("muted", 0.8) if ok else col("off_icon", 0.6))
    if hl:
        _tip("Snap " + ("on" if on_ else "off"), (b[7] if not ok or live else
                                                  "Click: snapping on / off · Shift Tab · right-click: options"), lx, by)
    elif hr:
        names = " + ".join(SB.label(e) for e in els)
        _tip("Snap to: " + ("Face Project (Live)" if live else names),
             b[7] if not ok or live else "Click: choose targets · Alt+click: Vertex › Edge › Face › Increment", rx, by)
    return hl or hr


def _pivot_geom(x, top, w, s, nocaps=False):
    """Whole-pixel rects of the Pivot clusters and of the caption line under each row."""
    pad = S(PV_PAD, s)
    ix, iw = x + pad, w - 2 * pad
    bh = S(PV_BTN, s)
    ch = 0 if nocaps else S(CAPTION_H, s)
    cg_ = 0 if nocaps else S(2, s)
    r1y = top - pad - bh
    c1y = r1y - cg_ - ch
    r2y = c1y - S(PV_ROWGAP, s) - bh
    c2y = r2y - cg_ - ch
    bw, g, cg = S(PV_W, s), S(PV_GAP, s), S(PV_CLUSTER, s)
    full = S(W - 2 * M - 2 * PV_PAD, s)
    if iw < full:
        # a narrower panel (small view): the gaps and the fixed buttons give way before the segmented groups
        # are crushed, so no icon ever sits on top of another
        f = iw / full
        cg = max(S(4, s), int(round(cg * f)))
        bw = max(S(22, s), int(round(bw * f)))
    aw = 2 * bw + g
    rest = iw - aw - 2 * cg
    m_w = rest // 2
    a_w = rest - m_w
    geo = {"origin": (ix, r1y, bw, bh), "cursor": (ix + bw + g, r1y, bw, bh),
           "mirror": (ix + aw + cg, r1y, m_w, bh), "apply": (ix + aw + cg + m_w + cg, r1y, a_w, bh)}
    # row 2: View · Snap · Flatten · Gizmo · Align (a narrower panel: gaps and buttons give way by the same
    # factor, Snap never under 40 px, View takes what is left)
    g2, snw, tw2 = S(PV_GAP2, s), S(PV_SNAP_W, s), S(PV_TOOL_W, s)
    if iw < full:
        f = iw / full
        g2 = max(S(3, s), int(round(g2 * f)))
        snw = max(S(40, s), int(round(snw * f)))
        tw2 = max(S(24, s), int(round(tw2 * f)))
    sw = iw - snw - 3 * tw2 - 4 * g2
    while sw < S(54, s) and (tw2 > S(20, s) or g2 > S(2, s)):    # very narrow: View keeps 3 x 18 px cells
        if tw2 > S(20, s):
            tw2 -= 1
            sw += 3
        else:
            g2 -= 1
            sw += 4
    geo["shade"] = (ix, r2y, sw, bh)
    tx = ix + sw + g2
    sl = int(round(snw * PV_SNAP_L / PV_SNAP_W))
    geo["snap"] = (tx, r2y, snw, bh)
    geo["snap_l"] = (tx, r2y, sl, bh)
    geo["snap_r"] = (tx + sl, r2y, snw - sl, bh)
    tx += snw + g2
    for k in ("flatten", "gizmo", "align"):
        geo[k] = (tx, r2y, tw2, bh)
        tx += tw2 + g2
    geo["pivot"] = (ix, r1y, aw, bh)
    geo["caption1"] = (ix, c1y, iw, ch)
    geo["caption"] = (ix, c2y, iw, ch)
    return geo


ROW1_CAPS = (("Pivot", "pivot"), ("Mirror", "mirror"), ("Apply", "apply"))
ROW2_CAPS = (("View", "shade"), ("Snap", "snap"), ("Flatten", "flatten"), ("Gizmo", "gizmo"), ("Align", "align"))
ROW1_NAMES = {"Origin", "Cursor", "Mirror", "Mirror X", "Mirror Y", "Mirror Z", "Apply", "Apply Location",
              "Apply Rotation", "Apply Scale"}


def _draw_pivot(context, c, area, x, top, w, s):
    p = P()
    h = _pivot_h(context, area, s)
    _inset_card(x, top - h, w, h, S(R_LG, s))
    nocaps = "nocaps" in flags(area)
    geo = _pivot_geom(x, top, w, s, nocaps)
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
        if b[4]:
            _sel_card(bx, by, bw, bh, S(R_MD, s))
        else:
            _btn(bx, by, bw, bh, S(R_MD, s), hov, False, s=s, ok=b[5])
        cc = col("txt") if (b[4] or (hov and b[5])) else (col("label") if b[5] else col("off_icon"))
        _icon(name, bx + bw / 2, by + bh / 2, S(ICON_PV, s), cc)
        _corner_mark(bx, by, bw, s, col("muted", 0.8) if b[5] else col("off_icon", 0.6))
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
    # Snap [magnet | target]
    if _draw_snap(context, c, area, geo, s, spec["Snap"]):
        hover(spec["Snap"])
    # the captions: the cluster names under each row; the hovered row's line says what the control does
    b = hovered[-1] if hovered else None
    for caps, gk_line, row_names in (() if nocaps else ((ROW1_CAPS, "caption1", ROW1_NAMES), (ROW2_CAPS, "caption", None))):
        cx0, cy0, cw, chh = geo[gk_line]
        fs = S(FS_SM, s)
        bl_ = base(cy0, chh, fs)
        in_row = b is not None and ((b[0] in ROW1_NAMES) == (row_names is not None))
        if in_row:
            job, key = JOB.get(b[0], (b[7].split(" · ")[0], ""))
            if b[0] == "Flatten" and not b[5]:
                job = "Edit Mode only (Tab)"
            if b[0] == "Snap":                      # the state, read from Blender: "on · Vertex + Edge Center"
                from . import snapbtn as SB
                job = SB.summary(context)
            t_ = b[6].rstrip("…")
            tw_ = int(math.ceil(p.tw(t_, fs, bold=True)))
            p.text(cx0, bl_, t_, fs, col("txt"), bold=True)
            rest = cw - tw_ - S(8, s)
            tail = job + (f" · {key}" if key else "")
            if rest > S(24, s):
                p.text(cx0 + tw_ + S(8, s), bl_, _cut(tail, fs, rest), fs, col("label"))
        else:
            for name, gk in caps:
                gx, _gy, gw, _gh = geo[gk]
                _micro(gx + gw // 2, bl_, name, align='C', s=s)


def _segmented(c, x, y, w, h, cells, s, head_icon=None):
    """A segmented control. cells: Pivot specs; with head_icon the first cell is an options cell (opens the
    drawer) drawn as that icon. Letters are 11 px, X / Y / Z in their axis colours. The chosen cell wears the one
    selected style (brand). Returns the hovered spec."""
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
            p.rr(widths[i][0], y + S(7, s), 1, h - 2 * S(7, s), 0, col("border"))
    ins = S(2, s)
    for i, (b, (cx, cw)) in enumerate(zip(cells, widths)):
        name, letter, act, dr, on_, ok = b[:6]
        hov_ok, _o = states[i]
        if on_:
            _sel_card(cx + ins, y + ins, cw - 2 * ins, h - 2 * ins, S(R_SM, s))
        elif hov_ok:
            p.rr(cx + ins, y + ins, cw - 2 * ins, h - 2 * ins, S(R_SM, s), col("hover"))
        mid_x, mid_y = cx + cw / 2, y + h / 2
        if i == 0 and head_icon:
            cc = col("txt") if (on_ or hov_ok) else col("label")
            _icon(head_icon, mid_x, mid_y, S(ICON_PV, s), cc)
            _corner_mark(cx, y, cw, s, col("muted", 0.8))
        elif letter:
            fs = S(FS_MD, s)
            if not ok:
                cc = col("off")
            elif letter in AXIS_HEX:
                cc = hx(AXIS_HEX[letter])
            else:
                cc = col("txt") if (hov_ok or on_) else col("label")
            p.text(int(round(mid_x)), base(y, h, fs), letter, fs, cc, 'C', bold=True)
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
    if d.startswith(PART_DRAWER):           # Create › Parts (right-click a bolt, nut or rivet)
        return _part_drawer_spec(context, d)
    if d.startswith(KIT_DRAWER):            # Library › My Kits (right-click a kit)
        return _kit_drawer_spec(context, d)
    if d.startswith(SCAT_DRAWER):           # Scatter › Mix / Rules (the picked scatter)
        from . import scatter as SC
        return SC.drawer_rows(context, d)
    if d == "align" and edit:
        d = "flatten"
    if d in EDIT_ONLY and not edit:
        return []
    if d == "origin":
        it = _op_items(context, 0)
        return [("", "buttons", it[:3]), ("", "buttons", it[3:]),
                ("", "foot", [dict(label="Exact point, keep pinned", right="More ›", act=("settings", "origem"),
                                   title="More origin tools", desc="The Origin settings in the sidebar: an exact "
                                                                   "bounding-box point, keep pinned")])]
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
        def _fclip(items):            # the tooltip's clip: the Flatten tool on that plane
            for it in items:
                if it["act"][1] != "VIEW":          # View depends on your view: no clip
                    it["clip"] = ("modpro.flatten", {"plane": it["act"][1]})
            return items
        return [("WORLD", "buttons", _fclip([dict(label="Auto", act=("flat", "AUTO"), title="Flatten: Auto",
                                           desc="Onto the plane the points lie closest to: no axis needed"),
                                      dict(label="View", act=("flat", "VIEW"), title="Flatten: View",
                                           desc="Flat in depth, as you see them now")] +
                 _axis_items([(a, ("flat", a)) for a in "XYZ"], lambda a: False, title=lambda a: f"Flatten on world {a}",
                             desc=lambda a: f"The points all get the same world {a}: like scaling to 0 on {a}"))),
                ("LOCAL", "buttons", _fclip(_axis_items([(a, ("flat", "L" + a)) for a in "XYZ"], lambda a: False,
                                                        title=lambda a: f"Flatten on local {a}",
                                                        desc=lambda a: f"Flat across the part's own {a} axis"))),
                ("LEVEL", "seg", lvl)]
    if d == "gizmo":
        slot = context.scene.transform_orientation_slots[0]
        curg = "FIT" if slot.type not in {'GLOBAL', 'LOCAL', 'NORMAL'} else slot.type
        return [("", "seg", [dict(label=n, act=("gizmo", v), on=curg == v, title=f"Gizmo: {n}", desc=ds)
                             for v, n, ds in p.GIZMO_BTNS])]
    if d == "snap":
        return _snap_rows(context)
    if d == "favsets":
        return _favset_rows(context)
    if d == "align":
        ok = p._arrange_ok(context)
        why = "Select two or more parts in Object Mode"
        rows = [("ALIGN", "toggles", _axis_items([(a, ("align_axis", a)) for a in "XYZ"],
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
        for it in rows[0][2]:          # the tooltip's clip: aligning on that axis by the BY side picked below
            it["clip"] = ("modpro.align_axis", {"axis": it["label"], "side": ui.align_anchor})
        for it in rows[2][2]:
            it["clip"] = ("mako.spread", {"axis": it["label"]})
        return rows
    return []


def _snap_rows(context):
    """The Snap drawer: targets (click: only this one, Shift+click: add / take away), Base, two options, More."""
    from . import snapbtn as SB
    st = SB.state(context)
    ok = st["ok"] and not st["live"]
    why = ("Snap works in Object and Edit Mode" if not st["ok"] else
           "Live holds the snap: stop Live (Make Live) to change it")
    items = [dict(label=lab, glyph=SB.GLYPH.get(k, "Vertex"), act=("snap_el", k), on=k in st["els"], ok=ok,
                  title=f"Snap to {lab}", desc="Click: only this · Shift+click: add or take away" if ok else why)
             for k, lab in SB.available()]
    rows = [("", "head", [dict(label="Snap to", right="Shift-click: more than one")])]
    rows += [("", "toggles", items[i:i + 3]) for i in range(0, len(items), 3)]
    names = {"CLOSEST": "Closest", "CENTER": "Center", "MEDIAN": "Median", "ACTIVE": "Active"}
    descs = {"CLOSEST": "The point of the selection nearest the target", "CENTER": "The middle of the selection",
             "MEDIAN": "The average of the selected points", "ACTIVE": "The active part or point"}
    rows.append(("", "head", [dict(label="Base · the point of the selection that snaps")]))
    rows.append(("", "seg", [dict(label=names[v], act=("snap_base", v) if ok else None, on=st["target"] == v,
                                  title=f"Base: {names[v]}", desc=descs[v] if ok else why) for v in SB.BASES]))
    rows.append(("", "toggles", [dict(label="Align Rotation", act=("snap_opt", "align"), on=st["align"], ok=ok,
                                      title="Align Rotation", desc="Turn what you move to the target's surface"
                                      if ok else why),
                                 dict(label="Backface Culling", act=("snap_opt", "backface"), on=st["backface"], ok=ok,
                                      title="Backface Culling", desc="Ignore faces that look away from you"
                                      if ok else why)]))
    rows.append(("", "foot", [dict(label="Ctrl while moving: invert", right="More ›", act=("snap_more",),
                                   title="More snapping", desc="Blender's snapping options: Affect, Exclude…")]))
    return rows


def _favset_rows(context):
    """The Favorite sets drawer: one row per set (its 8 icons), Update / Save as new…, Import… / Export… / Undo."""
    from . import favsets as FS
    a, dirty, undo, tag, names = FS.state(context)
    rows = [("", "set", [dict(name=n, on=n == a, dirty=dirty and n == a, tag="Edit" if n == tag else "",
                              act=("fset_load", n), slots=FS.get(n))]) for n in names]
    upd = f"Update “{a}”" if a else "Update"
    rows.append(("", "buttons", [dict(label=upd, act=("fset_update",), ok=bool(a), color=BRAND2 if dirty else None,
                                      title=upd, desc="Save 1–8 into the active set" if a else "Load or save a set first"),
                                 dict(label="Save as new…", act=("fset_save",), title="Save as new",
                                      desc="1–8 as a new set with a name")]))
    rows.append(("", "buttons", [dict(label="Import…", act=("fset_import",), title="Import sets",
                                      desc="Sets from a .json file (a name you have gets (2))"),
                                 dict(label="Export…", act=("fset_export",), title="Export sets",
                                      desc="Your sets to a .json file: another computer, or your team"),
                                 dict(label="Undo load", act=("fset_undo",), ok=undo, title="Undo load",
                                      desc="The favorites you had before the last load" if undo else "Nothing to undo")]))
    rows.append(("", "foot", [dict(label="Right-click a set: rename · delete · Edit Mode")]))
    return rows


def _row_h(kind, s):
    return S(14, s) if kind in ("head", "foot") else S(DR_ROW, s)


def _drawer_h(rows, s):
    n = len(rows)
    return 2 * S(8, s) + S(DR_HEAD, s) + S(8, s) + sum(_row_h(r[1], s) for r in rows) + max(n - 1, 0) * S(4, s)


def _drawer_rect(context, area, bl, x0, top, iw, s):
    """Where the open drawer goes if it can't fly out beside the panel: right under the Pivot card."""
    d = drawer(area)
    if is_lib_drawer(d):                # the Library's Materials drawer: over the grid
        return _lib_drawer_rect(context, area, bl, x0, top, iw, s)
    if _stale_tab_drawer(context, area, d):
        return None
    anchor = DRAWER_ANCHOR.get(d, "pivot")
    if not d or not any(n == anchor for n, _h in bl):
        return None
    rows = _drawer_spec(context, d)
    if not rows:
        return None
    yy = top
    for i, (n, h) in enumerate(bl):
        yy -= (S(GAP, s) if i else 0) + h
        if n == anchor:
            break
    h = _drawer_h(rows, s)
    dy = max(yy - S(4, s) - h, S(8, s))     # a short view: it rises (over the Pivot card) rather than leave the view
    return (x0, dy, iw, h, d, rows)


def _trigger_rect(hits, d):
    """The box of the control that opened drawer d (all its cells: Mirror's options + X / Y / Z…), or None."""
    hs = [(hx_, hy, hw, hh) for hx_, hy, hw, hh, a in hits
          if a and a[0] == "a2_drawer" and DRAWER_ALIAS.get(a[1], a[1]) == d]
    if not hs:
        return None
    x0, y0 = min(h_[0] for h_ in hs), min(h_[1] for h_ in hs)
    return (x0, y0, max(h_[0] + h_[2] for h_ in hs) - x0, max(h_[1] + h_[3] for h_ in hs) - y0)


def _flyout(context, region, area, box, trig, below, s):
    """The drawer as a flyout submenu beside the panel, level with its trigger: to the left of a panel on the
    right (docked right / floating on the right half), to the right of one on the left. No room on either side
    (a narrow view): under the Pivot card (below). Returns (rect, side) with side 'L', 'R' or 'B'."""
    x, y, w, h = box
    bx, by, bw, bh, d, rows = below
    gap = S(10, s)
    lo = ro = 0
    try:
        if context.preferences.system.use_region_overlap and area is not None:
            for r in area.regions:
                if r.type == 'TOOLS' and r.width > 1:
                    lo += r.width
                elif r.type == 'UI' and r.width > 1:
                    ro += r.width
    except (AttributeError, ReferenceError):
        pass
    head = int(P().state.get("_head_off", 0.0))
    dock = P()._dock_of(area)
    right = dock == 'RIGHT' or (dock != 'LEFT' and x + w / 2 > region.width / 2)
    for side in (('L', 'R') if right else ('R', 'L')):
        fx = x - gap - bw if side == 'L' else x + w + gap
        if fx < lo + S(4, s) or fx + bw > region.width - ro - S(4, s):
            continue
        ttop = trig[1] + trig[3] if trig is not None else by + bh
        dtop = min(ttop + S(DR_HEAD, s) // 2 + S(8, s), region.height - head - S(6, s))
        dy = max(S(6, s), dtop - bh)
        return (int(fx), int(dy), bw, bh, d, rows), side
    return below, 'B'


def split_w(x, w, weights, gap=0):
    """Like split(), but each cell's share follows its weight (its label's width): no crowded long words."""
    n = len(weights)
    if n <= 0:
        return []
    room = int(w) - gap * (n - 1)
    tot = float(sum(weights)) or 1.0
    ws = [int(room * k / tot) for k in weights]
    for i in range(room - sum(ws)):
        ws[i % n] += 1
    out, cx = [], int(x)
    for cw in ws:
        out.append((cx, cw))
        cx += cw + gap
    return out


def _relight(context, area, trig, x0, top, iw, bl, s):
    """Draws the Pivot card again only inside the trigger's box, over the focus dim: the trigger stays lit."""
    p = P()
    yy = top
    for i, (n, h) in enumerate(bl):
        if i:
            yy -= S(GAP, s)
        if n == "pivot":
            break
        yy -= h
    tx, ty, tw_, th = trig
    tip = p.state.get("tip"), p.state.get("tip_fast")
    gpu.state.scissor_test_set(True)
    gpu.state.scissor_set(int(tx) - 1, int(ty) - 1, int(tw_) + 2, int(th) + 2)
    try:
        _draw_pivot(context, p.Ctx(s, None, None), area, x0, yy, iw, s)
    finally:
        gpu.state.scissor_test_set(False)
        p.state["tip"], p.state["tip_fast"] = tip


def _notch(rect, side, trig, s):
    """A small wedge on the drawer's edge pointing at its trigger (the drawer belongs to that button)."""
    if trig is None:
        return
    x, y, w, h = rect[:4]
    k = S(6, s)
    tx, ty, tw_, th = trig
    if side in ('L', 'R'):
        cy = max(y + S(R_LG, s) + k, min(ty + th / 2, y + h - S(R_LG, s) - k))
        ex = x + w if side == 'L' else x
        o = k if side == 'L' else -k
        pts = [(ex - (1 if side == 'L' else -1), cy - k), (ex + o, cy), (ex - (1 if side == 'L' else -1), cy + k)]
        line_pts = [(ex, cy - k), (ex + o, cy), (ex, cy + k)]
    else:
        cx = max(x + S(R_LG, s) + k, min(tx + tw_ / 2, x + w - S(R_LG, s) - k))
        ey = y + h
        pts = [(cx - k, ey - 1), (cx, ey + k), (cx + k, ey - 1)]
        line_pts = [(cx - k, ey), (cx, ey + k), (cx + k, ey)]
    hud._fill_aa(pts if _ccw(pts) else pts[::-1], col("pop"))
    P()._aa_line(line_pts, col("hover_line"), 1.0 * s, closed=False)


def _ccw(pts):
    (x1, y1), (x2, y2), (x3, y3) = pts
    return (x2 - x1) * (y3 - y1) - (y2 - y1) * (x3 - x1) > 0


def _draw_drawer(context, c, area, rect, s):
    p = P()
    x, y, w, h, d, rows = rect
    # soft shadow, then the card (machined: 1 px highlight along its top)
    elevation(x, y, w, h, S(R_LG, s), s, 0.7)
    _card(x, y, w, h, S(R_LG, s), col("pop"), col("hover_line"))
    relief(x, y, w, h, S(R_LG, s), s, 0.7)
    p.rr(x + S(R_LG, s), y + h - 2, w - 2 * S(R_LG, s), 1, 0, (1, 1, 1, 0.06))
    c.hit(x, y, w, h, ("a2_nop",), clipped=False)          # clicks in its gaps don't reach the tiles below
    pad = S(8, s)
    top = y + h - pad
    fs = S(FS_MD, s)
    hd = S(DR_HEAD, s)
    p.text(x + pad + S(2, s), base(top - hd, hd, fs), DRAWER_TITLE.get(DRAWER_ALIAS.get(d, d), d.title()), fs,
           col("txt"), bold=True)
    # close
    xs = S(16, s)
    cx_, cy_ = x + w - pad - xs, top - hd
    xh = c.hit(cx_, cy_, xs, xs, ("a2_drawer", d), clipped=False)
    if xh:
        p.rr(cx_, cy_, xs, xs, S(R_SM, s), col("hover"))
        _tip("Close", "Or click anywhere outside it · Esc", cx_, cy_)
    p._xmark(cx_ + xs / 2, cy_ + xs / 2, 3 * s, col("txt") if xh else col("label"), 1.0 * s)
    hint = DRAWER_KEY.get(DRAWER_ALIAS.get(d, d))
    if hint:
        p.text(cx_ - S(6, s), base(top - hd, hd, S(FS_SM, s)), hint, S(FS_SM, s), col("muted"), 'R')
    ry = top - hd - S(8, s)
    has_lab = any(lab for lab, _k, _i in rows)
    lab_w = S(DR_LAB, s) if has_lab else 0
    for lab, kind, items in rows:
        rh = _row_h(kind, s)
        ry -= rh
        if lab:
            _micro(x + pad + S(2, s), base(ry, rh, S(FS_SM, s)), lab.capitalize(), s=s)
        bx, bw = x + pad + lab_w, w - 2 * pad - lab_w
        if kind == "gap":
            _gap_row(context, c, bx, ry, bw, rh, s)
        elif kind == "seg":
            _text_seg(c, bx, ry, bw, rh, items, s)
        elif kind in ("head", "foot"):
            _head_row(c, bx, ry, bw, rh, items[0], s)
        elif kind == "set":
            _set_row(context, c, bx, ry, bw, rh, items[0], s)
        elif kind == "slider":
            _value_slider(c, bx, ry, bw, rh, items[0], s)
        else:
            _text_buttons(c, bx, ry, bw, rh, items, s, toggles=kind == "toggles")
        ry -= S(4, s)


def _value_slider(c, x, y, w, h, it, s):
    """A labelled slider row (the Scatter drawers): name, a track with a knob (drag), the value as text."""
    p = P()
    fs = S(FS_SM, s)
    act = it.get("act")
    ok = act is not None
    lab_w = S(84, s)
    vw = S(46, s)
    lx, bw = x + lab_w, w - lab_w - vw - S(6, s)
    p.text(x + S(2, s), base(y, h, fs), _cut(it["label"], fs, lab_w - S(6, s)), fs, col("label") if ok else col("off"))
    full = ("slider", act[1], lx, bw) if ok else None
    hov = c.hit(lx - S(6, s), y, bw + S(12, s), h, full, clipped=False) if ok else c.over(lx, y, bw, h)
    cy = y + h // 2
    p.rr(lx, cy - S(2, s), bw, S(4, s), S(2, s), col("border"))
    v = max(0.0, min(float(it.get("value") or 0.0), 1.0))
    if ok:
        p.rr(lx, cy - S(2, s), max(S(4, s), int(bw * v)), S(4, s), S(2, s), hx(BRAND))
        k = S(12, s)
        kx = int(lx + bw * v - k / 2)
        p.rr(kx, cy - k // 2, k, k, k / 2, col("txt") if hov else hx("dfe3ea"))
    p.text(x + w, base(y, h, fs), _cut(it.get("text", ""), fs, vw), fs, col("txt") if ok else col("off"), 'R')
    if hov:
        _tip(it.get("title", it["label"]), it.get("desc", "") if ok else "Add a scatter first", lx, y)


def _head_row(c, x, y, w, h, it, s):
    """A micro label line inside a drawer ("Snap to"), with a hint or a link on the right ("More ›")."""
    p = P()
    fs = S(FS_SM, s)
    bl_ = base(y, h, fs)
    right = it.get("right")
    rw = int(math.ceil(p.tw(right, fs))) if right else 0
    _micro(x + S(2, s), bl_, _cut(it["label"], fs, w - rw - S(10, s)), s=s)
    if right:
        act = it.get("act")
        hov = c.hit(x + w - rw - S(4, s), y, rw + S(4, s), h, act, clipped=False) if act else False
        p.text(x + w, bl_, right, fs, hx(BRAND2) if act else col("muted"), 'R')
        if act and hov:
            p.rr(x + w - rw, y + S(1, s), rw, 1, 0, hx(BRAND2, 0.8))
            _tip(it.get("title", right), it.get("desc", ""), x + w - rw, y)


def _set_row(context, c, x, y, w, h, it, s):
    """One favorite set: its name (blue dot: 1–8 changed since saved; "Edit": loads in Edit Mode) and its 8
    icons, so you know it by its tools. Click: load it · right-click: rename · delete · Edit Mode."""
    p = P()
    from . import library as L
    act = it["act"]
    hov = c.hit(x, y, w, h, act, clipped=False)
    if it.get("on"):
        _sel_card(x, y, w, h, S(R_MD, s), col("pop"))
    elif hov:
        _hover_card(x, y, w, h, S(R_MD, s))
    else:
        _card(x, y, w, h, S(R_MD, s), col("btn"), col("border"))
    fs = S(FS_SM, s)
    isz, pitch = S(12, s), S(14, s)
    icons_w = 8 * pitch
    ix0 = x + w - S(6, s) - icons_w
    by_ = {e[0]: e for e in L._reg()}
    for i, item in enumerate(it.get("slots") or []):
        cx_, cy_ = ix0 + i * pitch + pitch / 2, y + h / 2
        if item is None:
            p.rr(int(cx_ - S(1, s)), int(cy_ - S(1, s)), S(2, s), S(2, s), S(1, s), col("dot"))
            continue
        e = L._entry_of(item, by_)
        if e is None or L.is_ghost(e):
            _dashed(cx_ - isz / 2, cy_ - isz / 2, isz, isz, S(2, s), hx(G["warn"], 0.8), s)
            continue
        name = _fav_glyph(e, context)
        if not (name and _icon(name, cx_, cy_, isz, hx(fav_hex(e[2])))):
            p.rr(int(cx_ - S(2, s)), int(cy_ - S(2, s)), S(4, s), S(4, s), S(2, s), hx(fav_hex(e[2])))
    tx = x + S(8, s)
    room = ix0 - tx - S(6, s)
    tag = it.get("tag")
    tag_w = int(math.ceil(p.tw(tag, S(FS_XS, s)))) + S(8, s) if tag else 0
    dot_w = S(8, s) if it.get("dirty") else 0
    nm = _cut(it["name"], fs, room - tag_w - dot_w)
    p.text(tx, base(y, h, fs), nm, fs, col("txt") if (it.get("on") or hov) else col("label"), bold=bool(it.get("on")))
    ex = tx + int(math.ceil(p.tw(nm, fs, bold=bool(it.get("on")))))
    if dot_w:
        p.rr(ex + S(3, s), y + h // 2 - S(2, s), S(4, s), S(4, s), S(2, s), hx(BRAND2))
        ex += dot_w
    if tag:
        th = S(13, s)
        _card(ex + S(4, s), y + (h - th) // 2, tag_w, th, th // 2, col("inset"), col("border"))
        p.text(ex + S(4, s) + tag_w // 2, base(y + (h - th) // 2, th, S(FS_XS, s)), tag, S(FS_XS, s), col("label"), 'C')
    if hov:
        n = sum(1 for i_ in (it.get("slots") or []) if i_ is not None)
        _tip(it["name"], f"Click: load its {n} favorites (Undo load puts yours back) · right-click: rename · delete · "
                         "Edit Mode" + (" · 1–8 changed since saved" if it.get("dirty") else ""), x, y)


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
    glyphs = any(it.get("glyph") for it in items)
    cells = (split_w(x, w, [p.tw(it["label"], fs) + S(18, s) for it in items], S(4, s)) if glyphs
             else split(x, w, len(items), S(4, s)))
    for it, (bx, bw) in zip(items, cells):
        ok = it.get("ok", True)
        on_ = bool(it.get("on"))
        act = it.get("act")
        hov = c.hit(bx, y, bw, h, act, clipped=False) if act is not None else c.over(bx, y, bw, h)
        if on_:
            _sel_card(bx, y, bw, h, S(R_MD, s), col("pop"))
        elif hov and ok:
            _hover_card(bx, y, bw, h, S(R_MD, s))
        else:
            _card(bx, y, bw, h, S(R_MD, s), col("btn"), col("border"))
        tc = col("txt") if on_ and not it.get("color") else _item_text_col(it, hov and ok, on_)
        if it.get("glyph"):                    # a snap target: its glyph, then the name
            gs = S(10, s)
            lab = _cut(it["label"], fs, bw - gs - S(9, s))
            tot = gs + S(5, s) + int(math.ceil(p.tw(lab, fs)))
            gx0 = bx + (bw - tot) / 2
            _snap_glyph(it["glyph"], gx0 + gs / 2, y + h / 2, gs, hx(BRAND2) if on_ and ok else tc, s)
            p.text(int(gx0 + gs + S(5, s)), base(y, h, fs), lab, fs, tc)
        else:
            p.text(bx + bw // 2, base(y, h, fs), _cut(it["label"], fs, bw - S(6, s)), fs, tc, 'C',
                   bold=bool(it.get("color")))
        if hov:
            extra = it.get("clip") or ((act[1], act[2]) if act is not None and act[0] == "op" else None)
            _tip(it.get("title", it["label"]), it.get("desc", ""), bx, y, extra)


def _text_seg(c, x, y, w, h, items, s):
    """One of several: a segmented control; the chosen cell wears the one selected style. Cells take room by
    their label's width (Material / Render no longer crowd their cells)."""
    p = P()
    fs = S(FS_SM, s)
    _card(x, y, w, h, S(R_MD, s), col("btn"), col("border"))
    cells = split_w(x, w, [p.tw(it["label"], fs) + S(14, s) for it in items])
    ins = S(2, s)
    hovs = []
    for it, (bx, bw) in zip(items, cells):
        act = it.get("act")
        hovs.append(c.hit(bx, y, bw, h, act, clipped=False) if act is not None else False)
    for i in range(1, len(cells)):
        if not (items[i - 1].get("on") or items[i].get("on") or hovs[i - 1] or hovs[i]):
            p.rr(cells[i][0], y + S(7, s), 1, h - 2 * S(7, s), 0, col("border"))
    for it, (bx, bw), hov in zip(items, cells, hovs):
        on_ = bool(it.get("on"))
        if on_:
            _sel_card(bx + ins, y + ins, bw - 2 * ins, h - 2 * ins, S(R_SM, s))
        elif hov:
            p.rr(bx + ins, y + ins, bw - 2 * ins, h - 2 * ins, S(R_SM, s), _hover_fill()[0])
        p.text(bx + bw // 2, base(y, h, fs), _cut(it["label"], fs, bw - S(6, s)), fs,
               col("txt") if (on_ or hov) else col("label"), 'C')
        if hov:
            _tip(it.get("title", it["label"]), it.get("desc", ""), bx, y, it.get("clip"))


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

_FAV_GLYPHS = {}         # fav key / idname -> the glyph its tile shows in the grid (built once per load)


def _fav_glyph_map(context):
    if context is None:
        context = bpy.context                 # the sets drawer asks without one: the grid's glyphs still apply
    if not _FAV_GLYPHS and context is not None:
        from . import library as L
        try:
            for sec in tab_sections():
                for _s, t, _g in (_rec_tiles(context, sec) or []):
                    gl = _tile_glyph(sec, t)
                    if gl and gl != sec_icon(sec):
                        _FAV_GLYPHS.setdefault(L.fav_key(t["idname"], t.get("props") or {}), gl)
                        _FAV_GLYPHS.setdefault(t["idname"], gl)
        except Exception:
            pass
        _FAV_GLYPHS.setdefault("", None)
    return _FAV_GLYPHS


def _fav_glyph(e, context=None):
    """A favorite's vector icon: the glyph its tile shows in the grid, else the catalog's, else by icon / name.
    (Tools the search lists by operator only had the magnifier.)"""
    m = _fav_glyph_map(context)
    g = m.get(e[0]) or m.get(e[4])
    if g and VI.has(g):
        return g
    NT = _cat()
    gl = getattr(NT, "GLYPHS", {}) if NT else {}
    t = {"idname": e[4], "props": e[5], "text": e[1], "icon": e[3] if e[3] != "search" else ""}
    for k in tile_keys(t):
        if k in gl and VI.has(gl[k]):
            return gl[k]
    return VI.for_tile(e[3] if e[3] != "search" else "", e[1]) or VI.for_tile(e[3], e[1])


def _fav_set_pill(context, c, x_right, top, s, show):
    """The active favorite set's name as a small pill over the row's top-right corner (blue dot: 1–8 changed
    since it was saved). Click: the Favorite sets drawer. Returns its rect (also when not shown)."""
    p = P()
    from . import favsets as FS
    a, dirty, _u, _t, _n = FS.state(context)
    lab = a or "Sets"
    fs = S(FS_XS, s)
    ph = S(14, s)
    dot = S(7, s) if dirty else 0
    wd = int(math.ceil(p.tw(lab, fs))) + S(22, s) + dot
    rect = (int(x_right - wd), int(top - S(2, s)), wd, ph)
    if not show:
        return rect
    px, py = rect[:2]
    hov = c.hit(px, py, wd, ph, ("a2_drawer", "favsets"), clipped=False)
    open_ = drawer(p._drawing_area) == "favsets" if getattr(p, "_drawing_area", None) is not None else False
    if open_:
        _sel_card(px, py, wd, ph, ph // 2, col("inset"))
    else:
        _card(px, py, wd, ph, ph // 2, col("hover") if hov else col("inset"), col("hover_line") if hov else col("border"))
    tx = px + S(8, s)
    p.text(tx, base(py, ph, fs), lab, fs, col("txt") if (hov or open_) else col("label"))
    ex = tx + int(math.ceil(p.tw(lab, fs)))
    if dirty:
        p.rr(ex + S(3, s), py + ph // 2 - S(2, s), S(4, s), S(4, s), S(2, s), hx(BRAND2))
        ex += dot
    k = S(2, s) + 0.5
    ccx, ccy = ex + S(7, s), py + ph / 2
    p._aa_line([(ccx - k, ccy + k / 2), (ccx, ccy - k / 2), (ccx + k, ccy + k / 2)],
               col("txt") if hov else col("muted"), 1.1 * s, closed=False)
    if hov:
        _tip("Favorite sets", (f"{a} is active" + (" · 1–8 changed since saved" if dirty else "") if a
                               else "Save 1–8 as a set, load another") + " · click: sets", px, py)
    return rect


def _draw_favs(context, c, x, top, w, s):
    p = P()
    from . import library as L
    favs = L.favourites(context)
    has = any(e is not None for e in favs)
    p.state["_has_favs"] = has
    fh = S(FAV, s)
    fy = top - fh
    dragging = bool(p.state.get("drag_tool"))
    if dragging:
        p._drop_glow(x, fy, w, fh, s)
    pill = _fav_set_pill(context, c, x + w, top, s, False)
    try:
        dr_open = drawer(p._drawing_area) == "favsets"
    except Exception:
        dr_open = False
    row_hov = c.over(x, fy, w, fh + S(GAP, s)) or c.over(*pill)
    show_pill = (row_hov or dr_open) and not dragging
    r = S(R_MD, s)
    if not has and not dragging:                  # empty: one quiet slot, not eight loud ones
        hov = c.hit(x, fy, w, fh, ("favadd", 0), clipped=False)
        _dashed(x + 0.5, fy + 0.5, w - 1, fh - 1, r, col("label") if hov else col("more_line"), s)
        fs = S(FS_SM, s)
        msg = "+  Add favorites · they run on keys 1–8"
        p.text(x + w // 2, base(fy, fh, fs), _cut(msg, fs, w - S(16, s)), fs, col("txt") if hov else col("muted"), 'C')
        if hov:
            _tip("Add a favorite", "Click: pick a tool · or drag any tool here · it runs on its key (1–8)", x, fy)
            _hover_tool("Favorites", "click or drag a tool here · keys 1–8")
        if show_pill:
            _fav_set_pill(context, c, x + w, top, s, True)
        return
    for i, (fx, t) in enumerate(split(x, w, 8, S(4, s))):
        e = favs[i] if i < len(favs) else None
        if e is not None and L.is_ghost(e):       # a tool not in this version: its slot stays, its key is empty
            hov = c.hit(fx, fy, t, fh, ("fav", i), clipped=False)
            if hov and dragging:
                _card(fx, fy, t, fh, r, hx(BRAND, 0.3), hx(BRAND, 0.9))
            else:
                _dashed(fx + 0.5, fy + 0.5, t - 1, fh - 1, r, hx(G["warn"], 0.9 if hov else 0.6), s)
            name = _fav_glyph(e, context)
            if not (name and _icon(name, fx + t / 2, fy + fh / 2, S(ICON, s), col("off_icon", 0.45))):
                p.rr(int(fx + t / 2 - S(5, s)), int(fy + fh / 2 - S(5, s)), S(10, s), S(10, s), S(2, s), col("off_icon", 0.3))
            p.rr(int(fx + S(3, s)), int(fy + fh - S(7, s)), S(4, s), S(4, s), S(2, s), hx(G["warn"]))
            if hov and not dragging:
                _tip(f"Missing tool · key {i + 1}", f"“{e[1]}” is not in this version. The key stays empty, the others "
                     "don't move. Drop a tool here to replace it · right-click: clear", fx, fy)
                _hover_tool(e[1], "not in this version · right-click: clear", str(i + 1), warn=True)
        elif e is not None:
            hov = c.hit(fx, fy, t, fh, ("fav", i), clipped=False)
            _btn(fx, fy, t, fh, r, hov, s=s)
            name = _fav_glyph(e, context)
            hxc = fav_hex(e[2])
            if not (name and _icon(name, fx + t / 2, fy + fh / 2, S(ICON, s), hx(hxc))):
                if not (e[3] and p.image(e[3], fx + t // 2 - S(8, s), fy + fh // 2 - S(8, s), S(16, s), S(16, s))):
                    p.text(fx + t // 2, base(fy, fh, S(FS_XS, s)), e[1].split()[-1][:4], S(FS_XS, s), col("txt"), 'C',
                           bold=True)
            if dragging and hov:
                p.rr(fx, fy, t, fh, r, hx(BRAND, 0.35))
            if hov and not dragging:
                from . import favsets as FS
                a = FS.active()
                _tip(e[1], (f"{a} · " if a else "") + f"{e[2]} · key {i + 1} (pointer over the panel) · "
                     "right-click: remove · drag to reorder", fx, fy, (e[4], e[5]))
                _hover_tool(e[1], f"favorite · {e[2]}", str(i + 1))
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
        if not dragging:                          # the key number, always shown: you see which key runs each tool
            p.text(fx + t - S(3, s), fy + S(3, s), str(i + 1), S(FS_XS, s),
                   col("label") if row_hov else col("muted"), 'R')
    if show_pill:
        _fav_set_pill(context, c, x + w, top, s, True)


# ----- tabs ----------------------------------------------------------------

def _tab_cells(x, w):
    return split(x, w, len(CATS) + (1 if more_sections() else 0))


def _tab_cells2(x, w):
    """The second row sits on the first row's columns (icons line up), the last column left free."""
    return _tab_cells(x, w)[:len(CATS2)]


def _draw_tabs(context, c, area, x, top, w, s):
    """Two rows of tabs: Create · Curves · Cuts · Finish · Retopo · Measure, then Origin · Edit · Deform ·
    Display · Library (no More drawer, every section one click away)."""
    p = P()
    shown = shown_sections(context, area)
    more = more_sections()
    th = _tab_h(s)
    ty = top - th
    ty2 = ty - th
    cells = _tab_cells(x, w)
    cells2 = _tab_cells2(x, w)
    p.rr(x, ty2, w, 1, 0, col("border"))
    active = None
    global _TAB_NAMES_ALL
    _TAB_NAMES_ALL = _tab_names_fit(min(cells[0][1], cells2[0][1]), s) and drawer(area) is None
    for i, (cat, sec, name) in enumerate(CATS):
        tx, tw_ = cells[i]
        if _tab(context, c, cat, sec, name, tx, ty, tw_, sec in shown, s):
            active = (tx, tw_, sec_hex(sec), ty)
    for i, (cat, sec, name) in enumerate(CATS2):
        tx, tw_ = cells2[i]
        if _tab(context, c, cat, sec, name, tx, ty2, tw_, sec in shown, s):
            active = (tx, tw_, sec_hex(sec), ty2)
    if more:                                      # a section added later (none today) still has a home
        tx, tw_ = cells[-1]
        any_more = any(k in shown for k in more)
        act_sec = next((k for k in shown if k in more), None)
        hov = c.hit(tx, ty, tw_, th, ("a2_more",), clipped=False)
        cc = hx(sec_hex(act_sec)) if any_more else (col("txt") if hov or more_open(area) else col("muted"))
        _icon("More", tx + tw_ / 2, ty + th - S(8, s) - S(ICON_TAB, s) / 2, S(ICON_TAB, s), cc)
        if any_more:
            active = (tx, tw_, sec_hex(act_sec), ty)
        if hov:
            _tip("More sections", ", ".join(p.TAB_NAMES.get(k, SECTIONS[k][1]) for k in more), tx, ty)
    if active:
        _underline(area, active[:3], active[3], s, (x, active[3], w))   # a jump between rows, a glide within one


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
    p.rr(int(round(pos[0])), ty, int(round(pos[1])), S(2, s), 1, hx(BRAND))      # selected = brand (identity: the icon)


def _tab(context, c, cat, sec, name, tx, ty, tw_, active, s):
    p = P()
    th = _tab_h(s)
    compact = "tabs" in _CUR                      # a short view: icons only (the name is in the tooltip)
    hov = c.hit(tx, ty, tw_, th, ("tab", sec), clipped=False)
    away = sec in p.state["float"] or sec in p.state["edge"]
    cc = hx(cat_hex(cat))
    ic = cc if active or away or hov else hx(cat_hex(cat), 0.62)   # every tab in its colour, the open one full
    _icon(CAT_GLYPH.get(cat, cat), tx + tw_ / 2, ty + th - S(8, s) - S(ICON_TAB, s) / 2, S(ICON_TAB, s), ic)
    fs = S(FS_SM, s)
    if active and compact:
        pass
    elif active:                                  # every tab is named (a newcomer reads where things are)
        p.text(tx + tw_ // 2, ty + S(7, s), name, S(FS_XS, s), col("txt"), 'C',    # same size as the others:
               spacing=_tab_spacing(name, tw_, s, S(FS_XS, s)))                  # one baseline per row
        url = p.tutorial_url(sec)
        if url:
            bx, by = tx + tw_ - S(10, s), ty + th - S(12, s)
            tsz = S(8, s)
            th_ = c.hit(bx - S(2, s), by - S(2, s), tsz + S(4, s), tsz + S(4, s), ("tutorial", url), clipped=False)
            hud._fill_aa([(bx, by), (bx + tsz, by + tsz / 2), (bx, by + tsz)], hx("f87171", 1.0 if th_ else 0.7))
            if th_:
                _tip("Tutorial", url, bx, by)
    elif not compact and (_TAB_NAMES_ALL or hov):  # the others named too, a step smaller and quieter
        fx = S(FS_XS, s)
        p.text(tx + tw_ // 2, ty + S(7, s), name, fx, col("label") if hov else col("muted"), 'C',
               spacing=_tab_spacing(name, tw_, s, fx))
    if away and not active:
        d = S(4, s)
        p.rr(tx + (tw_ - d) // 2, ty + S(2, s), d, d, d / 2, cc)
    if hov:
        _tip(SECTIONS[sec][1], (tab_purpose(sec) + " · " if tab_purpose(sec) else "")
             + "Shift+click: add / remove · drag out: float it", tx, ty)
        _hover_tool(name, tab_purpose(sec).lower()[:1] + tab_purpose(sec)[1:] if tab_purpose(sec) else
                    "click: its tools · Shift+click: add · drag out: float")
    return active


_TAB_NAMES_ALL = True


def _tab_names_fit(cell_w, s):
    """Every tab can show its name: the names (a step smaller, at the tightest tracking) keep 4 px apart. When they
    can't (a narrow panel) or a drawer lies over the tab row, only the picked tab (and the hovered one) is named."""
    p = P()
    fx = S(FS_XS, s)
    ws = []
    ok_ = True
    for row in (CATS, CATS2):
        ws = []
        for nm in [n for _k, _s, n in row]:
            wn = p.tw(nm, fx)
            ws.append(min(wn, max(wn - 0.6 * s * (len(nm) - 1), 0)) if wn > cell_w - S(2, s) else wn)
        ok_ = ok_ and all(ws[i] / 2 + ws[i + 1] / 2 <= cell_w - S(4, s) for i in range(len(ws) - 1))
    return ok_


def _tab_spacing(name, tw_, s, size=None):
    """Tracking that keeps a tab's name inside its cell (a hair tighter for the longest, e.g. Measure); when even
    that can't, the tightest allowed (the neighbours' names are a step smaller and leave the room)."""
    size = size or S(FS_SM, s)
    sp = _fit_spacing(name, size, tw_ - S(2, s), s)
    return sp if sp is not None else -0.6 * s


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
            _sel_card(bx, by, cw, chh, chh // 2, col("panel"))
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
    th, rg, gh = S(TILE_H, s), S(ROW_GAP, s), S(GROUP_H, s)
    area_h = gm["area_h"]
    if not gm["only_lib"]:
        gy = top
        if gm["strip"] == "steps":
            _draw_steps(context, c, x, top, w, s)
        elif gm["strip"] == "units":
            _units_strip(context, c, "medida", gm["units"], x, top, w, s)
        gy = top - gm["strip_h"]
        heads = gm["heads"]

        def cell_y(row):
            nh = sum(1 for r in heads if r <= row)
            return gy - (row + 1) * th - row * rg - nh * gh

        parts_rows = {r_ for it_, _c, r_ in gm["placed"] if it_[0] == "tile" and _part_key(it_[2])}
        for row, title in heads.items():
            hy = cell_y(row) + th
            if clip is None or clip[1] <= hy <= clip[1] + clip[3] + gh:
                _micro(x + S(4, s), hy + S(4, s), title, s=s)
                tw_ = int(math.ceil(p.tw(title, S(FS_SM, s))))
                p.rr(x + S(4, s) + tw_ + S(8, s), hy + S(8, s), w - tw_ - S(16, s), 1, 0, col("border", 0.7))
                if row in parts_rows:                # Create › Parts: the M size chip (Real scale on)
                    _parts_chip(context, c, x + S(4, s) + tw_ + S(6, s), hy, s)
        rooms = _label_rooms(gm["placed"], cols, s)
        for it, ci, row in gm["placed"]:
            ty = cell_y(row)
            if clip is not None and (ty > clip[1] + clip[3] or ty + th < clip[1]):
                continue
            tx = cols[ci][0]
            if it[0] == "units":
                tw_ = cols[ci + it[4] - 1][0] + cols[ci + it[4] - 1][1] - tx
                _units_tile(context, c, it[1], it[2], it[3], tx, ty, tw_, s)
            elif it[0] == "xtra":
                _extras_tile(c, tx, ty, cols[ci][1], it[2], s)
            else:
                _tile(context, c, it[1], it[2], it[3], tx, ty, cols[ci][1], s, it[3], rooms.get((row, ci)))
        if gm["more"] is not None:
            ci, row, big, small = gm["more"]
            ty = cell_y(row)
            if clip is None or not (ty > clip[1] + clip[3] or ty + th < clip[1]):
                _more_tile(c, cols[ci][0], ty, cols[ci][1], big, small, len(gm["core"]), area, s)
        if not gm["tiles"]:
            _empty_state(context, c, x, top - area_h, w, area_h, shown, s)
        # the tip line: the hovered tool (name · what it does · its key), else the tab's note
        ny = top - area_h - S(4, s) - S(NOTE_H, s)
        used = gm["strip_h"] + _rows_h(gm["rows"], gm["heads"], s)
        spare = area_h - used                 # empty room above the line (a one-row tab): a long note wraps up
        _tip_line(context, c, gm, x, ny, w, spare, s)


def _empty_state(context, c, x, y, w, h, shown, s):
    p = P()
    fs = S(FS_SM, s)
    if not shown:
        t1, t2, ic = "Pick a tab above", "Shift+click a tab to show more than one", "More"
    else:
        sec = shown[0]
        t1 = "Select a part to use the " + SECTIONS[sec][1].split(",")[0] + " tools"
        t2 = "Click a part in the view · Alt+Space finds any tool"
        ic = sec_icon(sec)
    cy = y + h // 2
    _icon(ic, x + w / 2, cy + S(14, s), S(24, s), col("off_icon"))
    p.text(x + w // 2, cy - S(8, s), t1, fs, col("label"), 'C')
    p.text(x + w // 2, cy - S(22, s), _cut(t2, S(FS_XS, s), w - S(8, s)), S(FS_XS, s), col("muted"), 'C')


def _more_tile(c, tx, ty, cw, big, small, n, area, s, act=None, tip=None):
    p = P()
    cs = S(CELL, s)
    bx, by = tx + (cw - cs) // 2, ty + S(TILE_H, s) - cs
    hov = c.hit(tx, ty, cw, S(TILE_H, s), act or ("a2_expand",))
    if hov:
        p.rr(bx, by, cs, cs, S(R_LG, s), col("hover"))
    _dashed(bx + 0.5, by + 0.5, cs - 1, cs - 1, S(R_LG, s), col("label") if hov else col("more_line"), s)
    fs = S(FS_MD, s)
    p.text(bx + cs // 2, base(by, cs, fs), big, fs, col("txt") if hov else col("label"), 'C', bold=True)
    p.text(tx + cw // 2, ty + S(LABEL_H - 11 - LINE_H // 2, s), small, S(FS_SM, s), col("txt") if hov else col("label"), "C")
    if hov and tip:
        _hover_tool(tip[0], tip[1].lower()[:1] + tip[1][1:])
        _tip(tip[0], tip[1], tx, ty)
    elif hov:
        _hover_tool(f"All {n} tools" if small == "More" else "Fewer tools",
                    "show every tool of this tab" if small == "More" else "back to two rows")
        _tip(f"All {n} tools" if small == "More" else "Fewer tools",
             "Show every tool of this tab" if small == "More" else "Back to two rows", tx, ty)


def _extras_tile(c, tx, ty, cw, n, s):
    """The Extras toggle at the end of the expanded grid: "+n Show" while the extras are hidden, "− Hide" after.
    (It rides on the card action: set_card("extras") flips it, see set_card.)"""
    opn = extras_open()
    _more_tile(c, tx, ty, cw, "\u2212" if opn else f"+{n}", "Hide" if opn else "Show", n, None, s,
               act=("a2_card", "extras"),
               tip=("Hide the extras", "Back to the hard-surface tools") if opn else
               (f"{n} extras", "Rarely used and non-hard-surface tools of this tab"))


ALWAYS_OK = {"modpro.quad_draw"}       # runs in the 3D view anyway (plane mode without Live)


def _label_rooms(placed, cols, s):
    """{(row, col): (name, hard room)}: how wide each tile's name may run. A long word may borrow from its
    neighbours' empty margins, keeping 4 px clear of their names; when even that and the tighter tracking can't
    fit it, its short form (FALLBACK_NAMES) is used."""
    p = P()
    size = S(FS_SM, s)
    nat = {}
    for it, ci, row in placed:
        if it[0] != "tile":
            continue
        nm = _tile_name(it[1], it[2], it[3])
        lines, _fs = _label_lines(nm, cols[ci][1] - S(2, s), s, cols[ci][1] + S(2, s))
        nat[(row, ci)] = (nm, max(p.tw(ln, size) + sp * max(len(ln) - 1, 0) for ln, sp in lines))
    out = {}
    for (row, ci), (nm, wn) in nat.items():
        colw = cols[ci][1]
        sl = [max(0.0, (cols[cj][1] - nat[(row, cj)][1]) / 2) if (row, cj) in nat else colw / 2
              for cj in (ci - 1, ci + 1) if 0 <= cj < len(cols)] or [colw / 2]
        hard = max(colw - S(2, s), int(colw + 2 * min(sl) - S(8, s)))     # 4 px clear of each neighbour
        if " " not in nm and _fit_spacing(nm, size, hard, s) is None and nm in FALLBACK_NAMES:
            nm = FALLBACK_NAMES[nm]
        out[(row, ci)] = (nm, hard)
    return out


FALLBACK_NAMES = {"Rectangle": "Rect", "Freehand": "Free", "Suzanne": "Monkey", "Cylinder": "Cyl."}


def _tile(context, c, sec, t, title, tx, ty, colw, s, group="", room=None):
    p = P()
    ok = t["enabled"] and (t["idname"] in ALWAYS_OK or p._poll(t["idname"]))
    th = S(TILE_H, s)
    rclick = t.get("rclick") or (PART_DRAWER + _part_key(t) if _part_key(t) else None)
    if sec == "espalhar":            # Scatter: right-click a tool = the picked scatter's options (Mix / Rules)
        from . import scatter as SC
        rclick = rclick or SC.tile_rclick(t)
    if rclick:                       # right-click: its options (the click itself stays the tool's)
        c.hit(tx, ty, colw, th, ("a2_drawer", rclick))
    act = t["act"] if (t.get("act") and ok) else ("op", t["idname"], t["props"], ok, t["text"], t.get("icon"), sec)
    hov = c.hit(tx, ty, colw, th, act)
    hxs = sec_hex(sec)
    cs = S(CELL, s)
    bx, by = tx + (colw - cs) // 2, ty + th - cs
    r = S(R_LG, s)
    on_ = bool(t.get("depress"))
    if t.get("lib") == "save":      # Library › Save as Kit: a dashed "+" tile (an empty place for a kit)
        bg = col("hover") if hov else col("panel")
        if hov:
            p.rr(bx, by, cs, cs, r, bg)
        _dashed(bx + 0.5, by + 0.5, cs - 1, cs - 1, r, col("label") if hov else col("more_line"), s)
    elif on_:                       # a tool that is on (a toggle): selected = brand
        bg = p._mix(hx(BRAND), col("btn"), 0.20)
        _card(bx, by, cs, cs, r, bg, hx(BRAND, 0.95))
    elif hov and ok:                # hover: the category fill and a 1 px category stroke
        bg = p._mix(hx(hxs), col("btn"), 0.16)
        _card(bx, by, cs, cs, r, bg, hx(hxs, 0.9))
    else:                           # at rest: truly flat, the fill only
        bg = col("btn")
        p.rr(bx, by, cs, cs, r, bg)
    name = t.get("glyph") or _tile_glyph(sec, t)
    # a tool that can't run now keeps its tab's colour, dimmed: plain grey read as "this icon is missing"
    cc = hx(hxs) if ok else p._mix(hx(hxs), bg, OFF_TINT)
    if t.get("lib") and _lib_tile_icon(t, bx, by, cs, ok, hov, s, cc):
        pass
    elif not (name and _tool_icon(name, bx + cs / 2, by + cs / 2, S(ICON, s), cc, bg, _is_spline(t), s)):
        isz = S(18, s)
        p.image(t["icon"] or ("sec_" + sec), bx + (cs - isz) // 2, by + (cs - isz) // 2, isz, isz, 1.0 if ok else 0.45)
    # names keep 1 px from the column's edges; a line may be set a touch tighter to use the whole column
    nm, hard = room if room else (_tile_name(sec, t, group), colw + S(2, s))
    lines, fs = _label_lines(nm, colw - S(2, s), s, hard)
    lc = (col("txt") if hov else col("label")) if ok else col("off")
    y1 = ty + S(LABEL_H - 11, s)
    if len(lines) == 1:
        y1 -= S(LINE_H // 2, s)
    for i, (ln, sp) in enumerate(lines):
        p.text(tx + colw // 2, y1 - i * S(LINE_H, s), ln, fs, lc, 'C', spacing=sp)
    if hov:
        hint_all = t.get("hint") or p.split_title(title)[1]
        desc = t.get("tip") or p._op_desc(t["idname"]) or t.get("desc") or ""
        why = hint_all or p._why_not(context, t["idname"])
        if not ok:
            p.state["a2_why"] = (t["idname"], why)        # a click on it toasts this same reason
        key = key_for(t["idname"], t["props"]) if not t.get("lib") else ""
        job = (_part_job(context, t) or _first_sentence(desc)) if ok else "needs: " + why
        _hover_tool(t["text"], job, key, warn=not ok)
        _tip(t["text"], (desc if ok else "Not available now: " + why) + (f" · {key}" if key and ok else ""),
             tx, ty, (t["idname"], t["props"]))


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
    """A view too short for the whole panel: the tools scroll by whole rows inside their box, the clipped edge
    fades out, and a thumb on a faint track shows where you are."""
    p = P()
    clip = (x - S(2, s), top - view_h, w + S(4, s), view_h)
    max_scroll = max(0, full_h - view_h)
    step = S(TILE_H, s) + S(ROW_GAP, s)
    scroll = int(round(min(p.state["scroll"].get(key, 0.0), max_scroll)))
    p.state["scroll"][key] = scroll
    p.state.setdefault("_scroll_step", {})[key] = step
    if view_h <= 1:
        return (clip, max_scroll)
    keep = c.clip
    c.clip = clip
    gpu.state.scissor_test_set(True)
    gpu.state.scissor_set(int(clip[0]), int(clip[1]), max(1, int(clip[2])), max(1, int(clip[3])))
    try:
        _draw_grid(context, c, area, x, top + scroll, w, s, clip=clip)
        fade = min(S(20, s), view_h // 3)
        pc = col("panel")
        if scroll < max_scroll:          # more below: fade the bottom edge
            _vgrad(clip[0], clip[1], clip[2], fade, (*pc[:3], 1.0), (*pc[:3], 0.0))
        if scroll > 0:                   # more above: fade the top edge
            _vgrad(clip[0], clip[1] + view_h - fade, clip[2], fade, (*pc[:3], 0.0), (*pc[:3], 1.0))
    finally:
        gpu.state.scissor_test_set(False)
        c.clip = keep
    if max_scroll > 0:
        tx_ = x + w + S(2, s)
        p.rr(tx_, int(clip[1]), S(3, s), int(view_h), S(3, s) / 2, (1, 1, 1, 0.06))
        bh = max(S(24, s), int(view_h * view_h / full_h))
        pos = min(scroll / max_scroll, 1.0)
        p.rr(tx_, int(clip[1] + (view_h - bh) * (1 - pos)), S(3, s), bh, S(3, s) / 2, col("label", 0.75))
    return (clip, max_scroll)


# ----- the rest ------------------------------------------------------------


SECTION_IDS = {"modpro.section", "modpro.section_outline"}       # the live section cut: it's a cut, it goes to Cuts
LIVE_IDS = {"modpro.retopo_relax", "modpro.stick_to_live", "modpro.edit_edge_flow"}


def _rec_tiles(context, sec):
    rec = P()._cache_rec(context, sec)
    if not rec["ready"]:
        return None
    return [(sec, t, title) for title, _ic, tiles in rec["groups"] for t in tiles]


def _unit_tiles(context, shown):
    """The m / cm / mm tiles of Measure (the settings strip on top of the tab), or []."""
    if "medida" not in shown:
        return []
    rows = _rec_tiles(context, "medida") or []
    return [t for _s, t, _g in rows if t.get("icon") in UNIT_TILES]


def _rows_h(rows, heads, s):
    return rows * S(TILE_H, s) + max(rows - 1, 0) * S(ROW_GAP, s) + len(heads) * S(GROUP_H, s)


def _micro(x, y, txt, c=None, align='L', s=1.0):
    """The one micro-label style: 10 px, muted, sentence case (row captions, group labels, drawer rows)."""
    return P().text(int(round(x)), int(round(y)), txt, S(FS_SM, s), c or col("muted"), align)


def _sel_card(x, y, w, h, r, under=None):
    """The one selected style (segments, toggles, chips, tiles that are on): a brand-tinted fill, brand edge."""
    p = P()
    _card(x, y, w, h, r, p._mix(hx(BRAND), under or col("btn"), 0.22), hx(BRAND, 0.95))


def _tip_line(context, c, gm, x, ny, w, spare, s):
    p = P()
    fs = S(FS_SM, s)
    nh = S(NOTE_H, s)
    bl_ = base(ny, nh, fs)
    hv = p.state.get("a2_hov_tool")
    if hv:
        title, job, key, warn = hv
        room = w - S(8, s)
        kw = 0
        if key:
            kw = int(math.ceil(p.tw(key, S(FS_XS, s)))) + S(10, s)
            kx = x + w - S(4, s) - kw
            _card(kx, ny + S(1, s), kw, nh - S(2, s), S(R_SM, s), col("btn"), col("border"))
            p.text(kx + kw // 2, base(ny + S(1, s), nh - S(2, s), S(FS_XS, s)), key, S(FS_XS, s), col("label"), 'C')
            room -= kw + S(6, s)
        t_ = _cut(title, fs, room, bold=True)
        tw_ = int(math.ceil(p.tw(t_, fs, bold=True)))
        p.text(x + S(4, s), bl_, t_, fs, col("txt"), bold=True)
        rest = room - tw_ - S(6, s)
        if job and rest > S(30, s):
            p.text(x + S(4, s) + tw_ + S(6, s), bl_, _cut(job, fs, rest), fs, hx(G["warn"]) if warn else col("label"))
        return
    notes = _notes(context, gm["shown"])
    # a note about a tool that isn't on screen (behind "+N") would read as unrelated: notes of the visible tools first
    seen = set()
    for it, _c, _r in gm["placed"]:
        for t_ in _items_tools(it):
            seen.add(t_["text"])
    hidden = {t["text"] for _sec, t, _g in gm["tiles"]} - seen
    if hidden:
        notes = [nt for nt in notes if not any(nm in nt[0] for nm in hidden if len(nm) > 3)] or notes[:0]
    if gm["strip"] == "units":              # the strip already says it
        notes = [nt for nt in notes if "classic sizes" not in nt[0]]
    live_off = [t["text"] for _sec, t, _g in gm["tiles"] if t["idname"] in LIVE_IDS and not p._poll(t["idname"])]
    if live_off and not _live_now(context):
        notes = [("Relax and Stick need a Live surface: Make Live first (or select the retopo part)", False)] + notes
    tour_w = 0
    if first_run() and not any(e for _n, e in notes):   # where do I start: the job in three tabs, the tour a click away
        notes = [("Start: Create › Edit › Hard S", False)] + notes
        tour_w = _tour_chip(c, x, ny, w, s)
    if not notes:                          # what this tab is for, then how to learn the rest
        pur = " · ".join(tab_purpose(sec) for sec in gm["shown"] if tab_purpose(sec))
        notes = [(pur or "Hover a tool: what it does and its key", False)]
    w = w - tour_w
    n, err = notes[0]
    colr = hx(G["danger"]) if err else col("muted")
    if p.tw(n, fs) > w - S(8, s) and spare >= S(LINE_H, s):
        lines = p.wrap(n, fs, w - S(8, s), 2)
        for i, ln in enumerate(lines):
            p.text(x + S(4, s), bl_ + (len(lines) - 1 - i) * S(LINE_H + 1, s), ln, fs, colr)
        line = " ".join(lines)
    else:
        sp = _fit_spacing(n, fs, w - S(8, s), s * 0.5)      # a hair tighter (at most 0.3 px) before cutting
        line = n if sp is not None else _cut(n, fs, w - S(8, s))
        p.text_condensed(x + S(4, s), bl_, line, fs, colr, spacing=sp or 0.0)
    more_n = " ".join(t for t, _e in notes[1:])
    if (line.rstrip("…") != n or more_n) and c.over(x, ny, w, S(NOTE_H, s)):
        _tip("Note", n + ((" · " + more_n) if more_n else ""), x, ny)


def first_run():
    """True until the tour was taken or skipped (or What's new seen): the panel shows its "Start" line then."""
    try:
        from . import gxui as U_
        return not U_.load().get("tour_done")
    except Exception:
        return False


def _tour_chip(c, x, ny, w, s):
    """A small "▶ Tour" button at the right end of the tip line (first run). Returns the width it takes."""
    p = P()
    fs = S(FS_XS, s)
    nh = S(NOTE_H, s)
    lab = "Take the tour"
    cw = int(math.ceil(p.tw(lab, fs))) + S(18, s)
    cx = x + w - S(2, s) - cw
    hov = c.hit(cx, ny + S(1, s), cw, nh - S(2, s), ("op", "modpro.tour", {}, True, "Take the Tour", "play", "visual"),
                clipped=False)
    _card(cx, ny + S(1, s), cw, nh - S(2, s), S(R_SM, s), p._mix(hx(BRAND), col("btn"), 0.30 if hov else 0.18),
          hx(BRAND, 0.95 if hov else 0.6))
    d = S(5, s)
    ty_ = ny + nh // 2
    hud._fill_aa([(cx + S(6, s), ty_ - d / 2 - 0.5), (cx + S(6, s) + d * 0.9, ty_), (cx + S(6, s), ty_ + d / 2 + 0.5)],
                 col("txt"))
    p.text(cx + S(13, s), base(ny + S(1, s), nh - S(2, s), fs), lab, fs, col("txt"))
    if hov:
        _tip("Take the tour", "A short walk through the panel: Pivot, favorites, every tab, the History", cx, ny)
        _hover_tool("Take the tour", "a short walk through the panel and every tab")
    return cw + S(6, s)


def _live_now(context):
    try:
        from . import live as LV
        return LV.live_object(context) is not None
    except Exception:
        return False


def _units_strip(context, c, sec, tiles, x, top, w, s):
    """Measure's settings strip: "Real scale" and m / cm / mm (one of, or none: Mako's classic sizes)."""
    p = P()
    h = S(STEPS_H, s)
    y = top - h
    _inset_card(x, y, w, h, S(R_LG, s))
    fs = S(FS_SM, s)
    on = next((t for t in tiles if t.get("depress")), None)
    p.text(x + S(10, s), base(y, h, fs), "Real scale", fs, col("txt"), bold=True)
    sub = "classic sizes" if on is None else "1 unit = 1 " + UNIT_TILES.get(on.get("icon"), "")
    p.text(x + S(10, s) + int(math.ceil(p.tw("Real scale", fs, bold=True))) + S(6, s), base(y, h, fs), sub, fs, col("muted"))
    sw = S(102, s)
    sx, sy, sh_ = x + w - S(4, s) - sw, y + S(4, s), h - S(8, s)
    _card(sx, sy, sw, sh_, S(R_MD, s), col("btn"), col("border"))
    cells = split(sx, sw, len(tiles))
    ins = S(2, s)
    for t, (bx, bw) in zip(tiles, cells):
        ok = t["enabled"] and p._poll(t["idname"])
        act = ("op", t["idname"], t["props"], ok, t["text"], t.get("icon"), sec)
        hov = c.hit(bx, sy, bw, sh_, act)
        on_ = bool(t.get("depress"))
        if on_:
            _sel_card(bx + ins, sy + ins, bw - 2 * ins, sh_ - 2 * ins, S(R_SM, s))
        elif hov and ok:
            p.rr(bx + ins, sy + ins, bw - 2 * ins, sh_ - 2 * ins, S(R_SM, s), col("hover"))
        lab = UNIT_TILES.get(t.get("icon"), t["text"])
        p.text(bx + bw // 2, base(sy, sh_, fs), lab, fs, col("txt") if (on_ or hov) else col("label"), 'C', bold=on_)
        if hov:
            desc = p._op_desc(t["idname"]) or "Work in real units"
            _hover_tool(f"Real scale: {lab}", _first_sentence(desc) + (" · click again: off" if on_ else ""))
            _tip(f"Real scale: {lab}", desc, bx, sy, (t["idname"], t["props"]))


def _inset_card(x, y, w, h, r):
    """An inset well (machined: a 1 px inner shadow along its top edge)."""
    p = P()
    _card(x, y, w, h, r, col("inset"), col("border"))
    p.rr(x + r, y + h - 2, w - 2 * r, 1, 0, (0, 0, 0, 0.35))


def _vgrad(x, y, w, h, c_bot, c_top):
    from gpu_extras.batch import batch_for_shader
    sh = gpu.shader.from_builtin('SMOOTH_COLOR')
    b = batch_for_shader(sh, 'TRI_FAN', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
                                         "color": [c_bot, c_bot, c_top, c_top]})
    gpu.state.blend_set('ALPHA')
    sh.bind()
    b.draw(sh)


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


def _hist_rows(o):
    """Rows of a mesh's History: (index or ("m", name), name, icon key, enabled, locked, broken, tag)."""
    p = P()
    from . import geomops as GO
    from . import history
    h = o.modpro_hist
    shp = history._is_shape(o) and h.base_mesh is None           # a drawn shape: its outline is the base
    rows = [(-1, "Base: " + (o.modpro.kind.title() if h.base_mesh is None and o.modpro.kind != 'NONE'
                             else (o.modpro_shape.kind.title() + " shape" if shp else "original mesh")),
             "proc", True, False, False, "")]
    for i, st in enumerate(h.steps):
        locked = history.is_locked(h, i)
        tag = "locked" if locked else (history.broken_word(h, i) if st.broken and st.enabled else "")
        if not tag and st.op == 'MOVE':
            tag = p._move_kind(st)
        if not tag and st.op in history.CUT_OPS:
            tag = "in mesh" if st.cut_in else ({"STENCIL": "stencil", "GRID": "grid", "PLATE": "panels"}.get(st.op, "live cut"))
        rows.append((i, st.name, GO.ICONS.get(st.op, "proc"), st.enabled, locked, st.broken, tag))
    for m in p._hist_mods(o):
        rows.append((("m", m.name), m.name, p.MOD_ICONS.get(m.type, "proc"), m.show_viewport, False, False, "live"))
    return rows


HIST_HUE = {'CUT': "ff6b57", 'STENCIL': "4ade80", 'GRID': "3d7bff", 'PLATE': "ffb020"}        # a step's kind by its color: cuts red, stencils green, mesh steps blue
HROW_A2 = 26            # a History row
HTOOL = 24              # the History toolbar's buttons (icon buttons 24 x 24)
CONFIRM_S = 5.0         # seconds "Delete History" waits for its confirming second click


def _hist_card_h(context, o, s):
    p = P()
    h = o.modpro_hist
    n, nm = len(h.steps), len(p._hist_mods(o))
    head = S(HIST_H, s)
    from . import history
    if n == 0 and nm == 0 and not history._is_shape(o):      # a drawn shape shows its base (right-click: Edit)
        return head
    total = n + 1 + nm
    k = min(total, p.HIST_MAX_ROWS)
    body = S(4, s) + k * S(HROW_A2, s) + (S(16, s) if total > p.HIST_MAX_ROWS else 0)
    from . import history
    if 0 <= h.active < n and p._sel_mod(o) is None and (history.is_locked(h, h.active) or
                                                        (h.steps[h.active].broken and h.steps[h.active].enabled)):
        body += S(30, s)
    elif _hist_shared(o):
        body += S(30, s)
    body += S(8, s) + S(HTOOL, s) + S(6, s) + S(14, s) + S(8, s)
    return head + body


FILM_H = 14             # the History timeline strip: the card's last row (2+ steps), where its hint line was


def _hist_shared(o):
    """The other parts sharing the picked step (History 2 shared steps), or []."""
    p = P()
    h = o.modpro_hist
    if not 0 <= h.active < len(h.steps) or p._sel_mod(o) is not None:
        return []
    try:
        from . import histx
        return histx.shared_parts(h.steps[h.active])
    except (ImportError, AttributeError):
        return []


def _draw_hist_film(context, c, o, x, top, w, s):
    """The timeline strip: ▶ plays the film of the part being built; drag on it to scrub (Object Mode)."""
    p = P()
    from . import histfilm as F
    h = o.modpro_hist
    n = len(h.steps)
    y = top - S(FILM_H, s)
    fs = S(FS_SM, s)
    edit = o.mode != 'OBJECT'
    k_now = F.current(o)
    b, _n = (H_FILM_SPAN(o) if not edit else (0, n))
    bx, bw = x + S(8, s), S(20, s)
    ph = c.hit(bx, y, bw, S(FILM_H, s), ("hist_blocked", "Tab to Object Mode to play the timeline") if edit
               else ("hfilm_play",), clipped=False)
    playing = F.playing() and k_now is not None
    if ph and not edit:
        p.rr(bx, y + S(1, s), bw, S(FILM_H - 2, s), S(R_SM, s), col("hover"))
    _icon("play" if not playing else "close", bx + bw / 2, y + S(FILM_H, s) / 2, S(10, s),
          col("off") if edit else (hx(BRAND2) if ph or playing else col("label")))
    if ph:
        _tip("Play the History" if not playing else "Stop",
             "Object Mode to play the timeline" if edit else
             "The film of this part being built, step by step · drag on the strip to scrub · right-click: "
             "Export Timelapse", bx, y)
    tx, tw_ = bx + bw + S(6, s), x + w - S(12, s) - (bx + bw + S(6, s))
    cy = y + S(FILM_H, s) / 2
    th = S(4, s)
    p.rr(tx, cy - th / 2, tw_, th, th / 2, col("inset") if edit else col("border"))
    total = max(n - b, 1)
    got, want = F.ready(o) if not edit else (0, 1)
    if 0 < got < want:                                   # the states being made: a soft fill
        p.rr(tx, cy - th / 2, tw_ * got / want, th, th / 2, hx(BRAND2, 0.25))
    for i in range(1, total):                            # a notch per step
        nx_ = int(tx + tw_ * i / total)
        p.rr(nx_, cy - S(3, s), 1, S(6, s), 0, col("dot") if not edit else col("inset"))
    k = k_now if k_now is not None else n
    hx_ = tx + tw_ * (k - b) / total
    if k_now is not None:
        p.rr(tx, cy - th / 2, max(hx_ - tx, th), th, th / 2, hx(BRAND2, 0.8))
    d = S(10, s)
    p.rr(int(hx_ - d / 2), int(cy - d / 2), d, d, d / 2, col("off") if edit else
         (hx(BRAND2) if k_now is not None else col("label")))
    hv = c.hit(tx - S(4, s), y, tw_ + S(8, s), S(FILM_H, s), ("hist_blocked", "Tab to Object Mode to play the "
               "timeline") if edit else ("slider", "hfilm", tx, tw_), clipped=False)
    if hv and not ph:
        _tip("Timeline", "Object Mode to play the timeline" if edit else
             "Drag: the part as it was after each step (it comes back when you let go) · ▶ plays it · "
             "right-click: Export Timelapse (MP4)", tx, y)
    return y


def H_FILM_SPAN(o):
    from . import history
    ck = history.last_checkpoint(o.modpro_hist)
    return (ck + 1 if ck >= 0 else 0), len(o.modpro_hist.steps)


def _ibtn(c, x, y, w, h, icon, act, title, desc, s, off=False, danger=False):
    """A compact icon button of the History toolbar (the action's name in the tooltip and the tip line)."""
    p = P()
    hov = c.hit(x, y, w, h, act, clipped=False)
    if danger and hov:
        _card(x, y, w, h, S(R_MD, s), p._mix(hx(G["danger"]), col("btn"), 0.2), hx(G["danger"]))
    elif hov and not off:
        _card(x, y, w, h, S(R_MD, s), col("hover"), col("hover_line"))
    else:
        _card(x, y, w, h, S(R_MD, s), col("btn"), col("border"))
    cc = col("off") if off else (hx(G["danger"]) if danger else (col("txt") if hov else col("label")))
    _icon(icon, x + w / 2, y + h / 2, S(ICON_SM, s), cc)
    if hov:
        _tip(title, desc, x, y)
    return hov


def _draw_hist_card(context, c, o, x, top, w, s):
    """The open History of a mesh, on the panel's parts: a header like the History bar, the steps (drag one to
    reorder it), the modifiers after them, a row of compact icon buttons and Delete History (red, it asks
    again before it clears anything)."""
    p = P()
    from . import history
    h = o.modpro_hist
    n = len(h.steps)
    mods = p._hist_mods(o)
    nm = len(mods)
    H = _hist_card_h(context, o, s)
    y = top - H
    _inset_card(x, y, w, H, S(R_LG, s))
    hh = S(HIST_H, s)
    hov = c.hit(x, top - hh, w, hh, ("a2_hist",), clipped=False)
    if hov:
        p.rr(x + 1, top - hh + 1, w - 2, hh - 2, S(R_LG, s) - 1, col("hover", 0.6))
    _icon("History", x + S(16, s), top - hh / 2, S(ICON_SM, s), hx(BRAND2))
    fs, fm = S(FS_SM, s), S(FS_MD, s)
    p.text(x + S(30, s), base(top - hh, hh, fm), "History", fm, col("txt"), bold=True)
    cnt = (f"{n} step{'s' if n != 1 else ''}" if n else "") + \
          ((" · " if n else "") + f"{nm} modifier{'s' if nm != 1 else ''}" if nm else "")
    cnt = cnt or "no steps yet"
    try:                        # History 2: several steps picked (Ctrl / Shift+click): say how many
        from . import histx as _HX
        k_ = len(_HX.multi(o)) if p._sel_mod(o) is None else 0
    except ImportError:
        k_ = 0
    if k_:
        cnt = f"{k_} of {n} picked"
    rx_ = x + w - S(26, s)
    p.text(rx_, base(top - hh, hh, fs), cnt, fs, col("muted"), 'R')
    nx = x + S(30, s) + int(math.ceil(p.tw("History", fm, bold=True))) + S(8, s)
    room = rx_ - int(math.ceil(p.tw(cnt, fs))) - S(8, s) - nx
    if room > S(24, s):
        p.text(nx, base(top - hh, hh, fs), _cut(o.name, fs, room), fs, col("muted"))
    p.chevron(x + w - S(14, s), top - hh / 2, 3.5 * s, col("label"), True)
    if hov:
        _tip("History", "Click: fold the steps away · every Mako edit on this part becomes a step here", x, top - hh)
    if n == 0 and nm == 0 and not history._is_shape(o):
        return
    rows = _hist_rows(o)
    selm = p._sel_mod(o)
    first, k = p._hist_window(h, nm)
    above, below = first, len(rows) - first - k
    yy = top - hh - S(4, s)
    try:
        from . import histx as HX
        picked_ = HX.multi(o) if selm is None else set()
    except ImportError:
        HX, picked_ = None, set()
    rh = S(HROW_A2, s)
    c.hit(x, yy - k * rh, w, k * rh, ("hist_rows",), clipped=False)        # the wheel scrolls the rows
    drag = p.state.get("hist_drag")                                        # (step index, mouse y) while dragging
    row_rects = []
    for idx, name, ic, enabled, locked, broken, tag in rows[first:first + k]:
        yy -= rh
        rx, rw = x + S(6, s), w - S(12, s)
        is_mod = isinstance(idx, tuple)
        if is_mod:
            sel = selm is not None and selm.name == idx[1]
            act = ("hmod", idx[1])
            if idx[1] == mods[0].name:            # a hairline where the steps end and the modifiers start
                p.rr(rx + S(6, s), yy + rh - 1, rw - S(12, s), 1, 0, col("border"))
        else:
            sel = h.active == idx and selm is None
            act = ("hstep", idx)
            if idx >= 0:
                row_rects.append((idx, yy, rh))
        dragging_me = drag is not None and not is_mod and drag[0] == idx and drag[2]
        hv = c.hit(rx, yy + S(1, s), rw - (S(26, s) if idx != -1 else 0), rh - S(2, s), act)
        if sel or dragging_me:
            _sel_card(rx, yy + S(1, s), rw, rh - S(2, s), S(R_MD, s), col("inset"))
        elif hv:
            p.rr(rx, yy + S(1, s), rw, rh - S(2, s), S(R_MD, s), col("hover"))
        if not is_mod and idx in picked_:          # picked with Ctrl / Shift+click (Copy Steps, Save as Recipe)
            if not sel:
                p.rr(rx, yy + S(1, s), rw, rh - S(2, s), S(R_MD, s), hx(BRAND2, 0.10))
            p.rr(rx + S(1, s), yy + S(5, s), S(3, s), rh - S(10, s), S(1, s), hx(BRAND2))
        a = 1.0 if enabled and not locked else 0.45
        dim = col("off") if a < 1 else None
        if not is_mod and idx >= 0 and (hv or sel):          # the grip: drag the step up or down
            _icon("grip", rx + S(8, s), yy + rh / 2, S(12, s), col("muted"))
        elif is_mod:
            p.text(rx + S(8, s), base(yy, rh, fs), "M", fs, hx("b69cff", a), 'C', bold=True)
        elif idx >= 0:
            p.text(rx + S(8, s), base(yy, rh, fs), str(idx + 1), fs, col("muted"), 'C')
        if not is_mod and idx >= 0 and h.steps[idx].op == 'CHECKPOINT':
            p._lock_icon(rx + S(26, s), yy + rh / 2, S(14, s), col("txt", a) if sel else col("label", a))
        else:
            p._row_icon(ic, name, rx + S(18, s), int(yy + (rh - S(16, s)) / 2), S(16, s), a,
                        "b69cff" if is_mod else HIST_HUE.get(h.steps[idx].op, BRAND2) if idx >= 0 else BRAND2)
        right = rx + rw - S(26, s)
        show_x = not is_mod and idx >= 0 and (hv or sel)
        if show_x:
            right -= S(22, s)
        n_sh = len(HX.shared_parts(h.steps[idx])) if HX is not None and not is_mod and idx >= 0 else 0
        if n_sh:                                    # a shared step: the chain and how many parts share it
            lab_ = str(n_sh + 1)
            lw_ = int(math.ceil(p.tw(lab_, fs)))
            cx_ = right - lw_ - S(4, s)
            _icon("chain", cx_ - S(8, s), yy + rh / 2, S(12, s), hx(BRAND2, a))
            p.text(cx_, base(yy, rh, fs), lab_, fs, hx(BRAND2, a))
            right = cx_ - S(18, s)
        if tag:
            tc = hx(G["danger"]) if broken else col("muted")
            tw_ = int(math.ceil(p.tw(tag, fs)))
            tx_ = right - tw_ - S(12, s)
            _card(tx_, yy + (rh - S(16, s)) // 2, tw_ + S(10, s), S(16, s), S(8, s), col("btn"),
                  hx(G["danger"], 0.6) if broken else col("border"))
            p.text(tx_ + S(5, s), base(yy + (rh - S(16, s)) // 2, S(16, s), fs), tag, fs, tc)
            right = tx_ - S(4, s)
        nm_room = right - (rx + S(40, s))
        p.text(rx + S(40, s), base(yy, rh, fs), _cut(name, fs, nm_room), fs,
               dim or (col("txt") if sel else col("label")))
        dh = False
        if show_x:                              # × deletes this step (also: Del over it, or its right-click menu)
            dx_ = rx + rw - S(48, s)
            dh = c.hit(dx_, yy + S(2, s), S(22, s), rh - S(4, s), ("hdel", idx))
            if dh:
                p.rr(dx_, yy + S(3, s), S(22, s), rh - S(6, s), S(R_SM, s), p._mix(hx(G["danger"]), col("btn"), 0.25))
                _tip("Delete step", "Remove this step and rebuild the part · also: Del with the mouse over it, "
                     "or right-click > Delete Step", dx_, yy)
            _icon("close", dx_ + S(11, s), yy + rh / 2, S(12, s), hx(G["danger"]) if dh else col("muted"))
        if idx != -1:
            ex = rx + rw - S(24, s)
            eact = ("hmod_eye", idx[1]) if is_mod else ("heye", idx)
            eh = c.hit(ex, yy, S(22, s), rh, eact)
            p._eye(ex + S(11, s), yy + rh / 2, 6 * s, (col("txt") if eh else col("label")) if enabled else col("off"),
                   enabled)
        if hv and is_mod:
            _tip(name, "Modifier · works on the result of the steps above, live. Up / Down / Copy / Delete act "
                       "on it; Apply makes it part of the mesh", rx, yy)
        elif hv and idx == -1:
            _tip(name, "Where the History starts: everything below is rebuilt from it", rx, yy)
        elif hv and idx >= 0 and not dh:
            st_ = h.steps[idx]
            word, why_ = history.status(h, idx)
            bits = [b_ for b_ in (why_ or history.step_summary(st_, 3),) if b_]
            if n_sh:
                bits.append(f"Shared by {n_sh + 1} parts: change it on any of them and all change")
            bits.append("Right-click: rename, copy, recipe, bake up to here…")
            _tip(f"{idx + 1}. {name}", " · ".join(bits), rx, yy)
    p._layout_hist_rows = row_rects
    if drag is not None and drag[2] and row_rects:              # where the dragged step would land
        ly = drag[1]
        tgt = None
        for idx, ry, rh_ in row_rects:
            if ly >= ry + rh_ / 2:
                tgt = ry + rh_
                break
        tgt = tgt if tgt is not None else row_rects[-1][1]
        p.rr(x + S(10, s), int(tgt) - 1, w - S(20, s), S(2, s), 1, hx(BRAND))
    if above or below:
        yy -= S(16, s)
        hint = "  ·  ".join(t_ for t_ in (f"\u2191 {above} more" if above else "",
                                         f"\u2193 {below} more" if below else "") if t_)
        _micro(x + w // 2, base(yy, S(16, s), fs), hint + " · wheel", align='C', s=s)
    if 0 <= h.active < n and selm is None:
        if history.is_locked(h, h.active):
            yy -= S(30, s)
            ck_ = history.last_checkpoint(h) + 1
            lab_ = f"Locked by hand edit {ck_} · Unlock"
            if p.tw(lab_, fs) > w - S(28, s):
                lab_ = "Locked · Unlock"
            if p._chip(c, x + S(8, s), yy + S(2, s), w - S(16, s), S(26, s), lab_, ("hist", 'UNLOCK'), s,
                       hx(G["warn"])):
                _tip("Locked", history.lock_reason(h, h.active) + " (right-click the step)", x + S(8, s), yy)
        elif h.steps[h.active].broken and h.steps[h.active].enabled:
            yy -= S(30, s)
            msg_ = ("Didn't work after an earlier change · skipped" if history.failed_there(h, h.active) else
                    "Not found after an earlier change · skipped")
            p.text(x + w // 2, base(yy, S(30, s), fs), _cut(msg_, fs, w - S(16, s)), fs, hx(G["danger"]), 'C')
            if c.hit(x, yy, w, S(30, s), ("hist_blocked", history.status(h, h.active)[1]), clipped=False):
                _tip("Step skipped", history.status(h, h.active)[1], x, yy)
        else:
            others_sh = _hist_shared(o)
            if others_sh:                       # a shared step: say so, and how to make it this part's own
                yy -= S(30, s)
                lab_ = f"Shared by {len(others_sh) + 1} parts · Unlink"
                if p.tw(lab_, fs) > w - S(44, s):
                    lab_ = "Shared · Unlink"
                if p._chip(c, x + S(8, s), yy + S(2, s), w - S(16, s), S(26, s), lab_, ("hx_unlink", h.active), s,
                           hx(BRAND2)):
                    names_ = ", ".join(x_.name for x_ in others_sh[:3]) + ("…" if len(others_sh) > 3 else "")
                    _tip("Shared step", f"Shared with {names_}: change its values (or turn it off) on any of them "
                         f"and all change. Each part keeps its own selection. Unlink makes it this part's own",
                         x + S(8, s), yy)
    # toolbar: compact icon buttons for the picked step, then Delete History (red, asks again)
    yy -= S(8, s) + S(HTOOL, s)
    bx = x + S(8, s)
    bs, gap = S(HTOOL, s), S(4, s)
    others = p._hist_others(context) if selm is None and 0 <= h.active < n else []
    what = "modifier" if selm is not None else "step"
    btns = [("up", 'UP', "Move up", f"The picked {what} acts earlier"),
            ("down", 'DOWN', "Move down", f"The picked {what} acts later"),
            ("copy", 'DUPLICATE', "Copy", f"Repeat the picked {what}"),
            ("trash", 'DELETE', "Delete", f"Remove the picked {what}"),
            ("record", 'RECORD', "Record", "Turn what you did by hand into a step")]
    if others:
        btns.append(("to_sel", 'COPY_TO', "Copy to selected",
                     f"Add this step to the {len(others)} other selected part{'s' if len(others) != 1 else ''}"))
    for icon, a_, title, desc in btns:
        why = p._hist_blocked(h, h.active, a_) if a_ in ('UP', 'DOWN') and selm is None else ""
        if why:
            hv = _ibtn(c, bx, yy, bs, bs, icon, ("hist_blocked", why), title, why, s, off=True)
        else:
            hv = _ibtn(c, bx, yy, bs, bs, icon, ("hist", a_), title, desc, s)
        if hv:
            _hover_tool(title, why or desc)
        bx += bs + gap
    rest_x = bx + S(4, s)
    rw_ = x + w - S(8, s) - rest_x
    if selm is not None:
        label, act_, danger = "Apply", ("hist", 'BAKE'), False
        tip_ = ("Apply modifier", "Make the selected modifier part of the mesh")
    else:
        armed = time.time() - p.state.get("hist_confirm", 0.0) < CONFIRM_S
        label = "Sure? Click again" if armed else ("Delete History" if rw_ >= p.tw("Delete History", fs) + S(16, s)
                                                     else "Delete all")
        act_, danger = ("a2_hist_clear",), True
        tip_ = ("Delete History", "Bake what you see into the mesh (steps, cuts, stencils, modifiers) and clear the list · asks once more")
    hv = c.hit(rest_x, yy, rw_, bs, act_, clipped=False)
    armed = danger and time.time() - p.state.get("hist_confirm", 0.0) < CONFIRM_S
    if armed:
        _card(rest_x, yy, rw_, bs, S(R_MD, s), hx(G["danger"]), hx(G["danger"]))
        tc = (1, 1, 1, 1)
    elif danger:
        _card(rest_x, yy, rw_, bs, S(R_MD, s), p._mix(hx(G["danger"]), col("btn"), 0.22 if hv else 0.10),
              hx(G["danger"], 0.95 if hv else 0.7))
        tc = hx("ff8a90") if not hv else (1, 1, 1, 1)
    else:
        _btn(rest_x, yy, rw_, bs, S(R_MD, s), hv, s=s)
        tc = col("txt") if hv else col("label")
    p.text(rest_x + rw_ // 2, base(yy, bs, fs), _cut(label, fs, rw_ - S(8, s)), fs, tc, 'C', bold=danger)
    if hv:
        _tip(*tip_, rest_x, yy)
        _hover_tool(tip_[0], tip_[1])
    yy -= S(6, s) + S(14, s)
    if n >= 2:                  # the last row: the History's timeline (▶ / drag to scrub)
        _draw_hist_film(context, c, o, x, yy + S(FILM_H, s), w, s)
        return
    foot = ("Drag a step to reorder it · its values: balloon" if n > 1 and selm is None else
            f"The picked {what}'s values are in its balloon")
    _micro(x + w // 2, base(yy, S(14, s), fs), _cut(foot, fs, w - S(16, s)), align='C', s=s)


def _curve_card_h(context, o, s):
    p = P()
    rows = p._curve_rows(o)
    k = min(len(rows), p.HIST_MAX_ROWS)
    adds = [1 for k_, _n, _i in p.CURVE_FEATS if not p._curve_feat_present(o, k_)]
    body = S(4, s) + k * S(HROW_A2, s) + S(8, s) + S(HTOOL, s) + S(6, s) + S(14, s) + S(8, s)
    if adds:
        body += S(8, s) + S(HTOOL, s)
    return S(HIST_H, s) + body


def _draw_curve_card(context, c, o, x, top, w, s):
    """The open History of a curve, on the same parts and type scale as the mesh card: the shape it starts
    from, Tube / Ribbon, its modifiers; + Tube / + Ribbon; Up, Down and To Mesh."""
    p = P()
    rows = p._curve_rows(o)
    feat = p.hud.selected_feat.get(o.name)
    selm = p._sel_mod(o)
    H = _curve_card_h(context, o, s)
    y = top - H
    _inset_card(x, y, w, H, S(R_LG, s))
    hh = S(HIST_H, s)
    hov = c.hit(x, top - hh, w, hh, ("a2_hist",), clipped=False)
    if hov:
        p.rr(x + 1, top - hh + 1, w - 2, hh - 2, S(R_LG, s) - 1, col("hover", 0.6))
        _tip("History", "Click: fold the steps away · the curve's shape, what makes it solid, its modifiers",
             x, top - hh)
    _icon("History", x + S(16, s), top - hh / 2, S(ICON_SM, s), hx(BRAND2))
    fs, fm = S(FS_SM, s), S(FS_MD, s)
    p.text(x + S(30, s), base(top - hh, hh, fm), "History", fm, col("txt"), bold=True)
    n_ = len(rows) - 1
    cnt = f"{n_} step{'s' if n_ != 1 else ''}" if n_ else "shape only"
    rx_ = x + w - S(26, s)
    p.text(rx_, base(top - hh, hh, fs), cnt, fs, col("muted"), 'R')
    nx = x + S(30, s) + int(math.ceil(p.tw("History", fm, bold=True))) + S(8, s)
    room = rx_ - int(math.ceil(p.tw(cnt, fs))) - S(8, s) - nx
    if room > S(24, s):
        p.text(nx, base(top - hh, hh, fs), _cut(o.name, fs, room), fs, col("muted"))
    p.chevron(x + w - S(14, s), top - hh / 2, 3.5 * s, col("label"), True)
    yy = top - hh - S(4, s)
    rh = S(HROW_A2, s)
    for key, name, ic, enabled in rows[:p.HIST_MAX_ROWS]:
        yy -= rh
        rx, rw = x + S(6, s), w - S(12, s)
        is_mod = isinstance(key, tuple)
        sel = (selm is not None and is_mod and selm.name == key[1]) or (not is_mod and selm is None and feat == key)
        act = ("hmod", key[1]) if is_mod else ("cfeat", key)
        hv = c.hit(rx, yy + S(1, s), rw - (S(50, s) if key != "BASE" else 0), rh - S(2, s), act)
        if sel:
            _sel_card(rx, yy + S(1, s), rw, rh - S(2, s), S(R_MD, s), col("inset"))
        elif hv:
            p.rr(rx, yy + S(1, s), rw, rh - S(2, s), S(R_MD, s), col("hover"))
        a = 1.0 if enabled else 0.45
        if is_mod:
            p.text(rx + S(8, s), base(yy, rh, fs), "M", fs, hx("b69cff", a), 'C', bold=True)
        p._row_icon(ic, name, rx + S(18, s), int(yy + (rh - S(16, s)) / 2), S(16, s), a,
                    "b69cff" if is_mod else sec_hex("curvas"))
        right = rx + rw - (S(52, s) if key != "BASE" else S(8, s))
        p.text(rx + S(40, s), base(yy, rh, fs), _cut(name, fs, right - (rx + S(40, s))), fs,
               (col("txt") if sel else col("label")) if a == 1.0 else col("off"))
        if key == "BASE":
            continue
        dx_ = rx + rw - S(48, s)                        # ×: remove it
        dh = c.hit(dx_, yy + S(2, s), S(22, s), rh - S(4, s), ("cfeat_del", key))
        if dh:
            p.rr(dx_, yy + S(3, s), S(22, s), rh - S(6, s), S(R_SM, s), p._mix(hx(G["danger"]), col("btn"), 0.25))
            _tip("Remove", "Take it off the curve", dx_, yy)
        if hv or dh or sel:
            _icon("close", dx_ + S(11, s), yy + rh / 2, S(12, s), hx(G["danger"]) if dh else col("muted"))
        ex = rx + rw - S(24, s)
        eh = c.hit(ex, yy, S(22, s), rh, ("cfeat_eye", key))
        p._eye(ex + S(11, s), yy + rh / 2, 6 * s, (col("txt") if eh else col("label")) if enabled else col("off"),
               enabled)
    adds = [(k_, nm) for k_, nm, _ic in p.CURVE_FEATS if not p._curve_feat_present(o, k_)]
    bs, gap = S(HTOOL, s), S(4, s)
    if adds:
        yy -= S(8, s) + bs
        bw = (w - S(16, s) - gap * (len(adds) - 1)) // len(adds)
        for i, (k_, nm) in enumerate(adds):
            _card_btn(c, x + S(8, s) + i * (bw + gap), yy, bw, bs, "+ " + nm, ("cfeat_add", k_), s,
                      hint=f"Make the curve solid as a {nm.lower()}")
    yy -= S(8, s) + bs
    bx = x + S(8, s)
    for icon, a_, title, desc in (("up", 'UP', "Move up", "The picked modifier acts earlier"),
                                  ("down", 'DOWN', "Move down", "The picked modifier acts later")):
        if _ibtn(c, bx, yy, bs, bs, icon, ("chist", a_), title, desc, s, off=selm is None):
            _hover_tool(title, desc if selm is not None else "pick a modifier first")
        bx += bs + gap
    rest_x = bx + S(4, s)
    _card_btn(c, rest_x, yy, x + w - S(8, s) - rest_x, bs, "To Mesh", ("chist", 'BAKE'), s,
              hint="Turn the curve (and what makes it solid) into a mesh")
    yy -= S(6, s) + S(14, s)
    _micro(x + w // 2, base(yy, S(14, s), fs), _cut("Pick a step: its values are in its balloon", fs, w - S(16, s)),
           align='C', s=s)


def _draw_hist(context, c, x, top, w, s):
    p = P()
    o = p._hist_obj(context)
    if hist_open() and o is not None:
        if o.type != 'CURVE':
            _draw_hist_card(context, c, o, x, top, w, s)
        else:
            _draw_curve_card(context, c, o, x, top, w, s)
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


# ---------------------------------------------------------------------------
# Library: the same tiles, two-row grid, fonts and drawers as the other tabs. Row 1, Materials: one tile per
# family (Simple · Plastic · Metal · Glass) + Wear & Dirt; a click opens the Materials drawer over the panel (23 px
# swatches, the name and a big preview only on hover). Then My Kits: Place · Save as Kit · your kits · +N.
# Library › Parts is gone: the parts live in Create › Parts (M size chip, right-click: size / head / shaft).
# ---------------------------------------------------------------------------
LIB_SEC = "biblioteca"
LIB_DRAWER = "lib:"             # "lib:SIMPLE" … "lib:GLASS", "lib:WEAR": the Materials drawer on that family
PART_DRAWER = "part:"           # "part:bolt_hex" / "part:nut" / "part:rivet": Create › Parts options
KIT_DRAWER = "kit:"             # "kit:<name>": Delete / Rename / Open kits folder
SCAT_DRAWER = "scat:"           # "scat:look" / "scat:rules": the picked scatter (scatter.py)
DRAWER_TITLE.update({"scat:look": "Scatter · look & mix", "scat:rules": "Scatter · rules & display"})
SWATCH = 23                     # a swatch in the drawer
SWATCH_PITCH = 29               # 8 a row in the 252 px panel
SW_ROWS = 2                     # the drawer keeps room for two rows (Plastic has 10): switching never jumps
SLIDER_H = 22
TILE_SWATCH = 20                # the sphere inside a family tile
PAINTABLE = {'MESH', 'CURVE', 'SURFACE', 'META', 'FONT'}     # what modpro.lib_material can paint (library.assign)
PART_SIZED = {"bolt_hex": "Bolt", "nut": "Nut", "rivet": "Rivet"}
DRAWER_TITLE.update({PART_DRAWER + k: v for k, v in PART_SIZED.items()})


def _L():
    from . import library as L
    return L


def is_lib_drawer(d):
    return bool(d) and d.startswith(LIB_DRAWER)


def _lib_paint_ok(context):
    """'' when the Library can paint the selection, else why not (the family tiles grey out and say it)."""
    objs = list(getattr(context, "selected_objects", None) or ())
    ob = getattr(context, "active_object", None)
    if ob is not None and ob not in objs:
        objs.append(ob)
    if not objs:
        return "select a part"
    if not any(o.type in PAINTABLE and o.data is not None for o in objs):
        return "a mesh part (this one can't take a material)"
    return ""


def _lib_active(context):
    """(material, library key) of the active part's material, (None, None) when it isn't one of the Library's."""
    ob = getattr(context, "active_object", None)
    m = getattr(ob, "active_material", None) if ob is not None else None
    k = _L().material_key(m)
    return (m, k) if k else (None, None)


def _lib_users(context, mat):
    try:
        return sum(1 for o in context.scene.objects if o.type in PAINTABLE and
                   any(sl.material == mat for sl in o.material_slots))
    except (AttributeError, ReferenceError):
        return 0


def _fam_name(fam):
    return next((n for f, n, _k in _L().MAT_FAMILIES if f == fam), fam.title())


def _fam_keys(fam):
    return [k for k, v in _L().MATERIALS.items() if v[1] == fam]


def _mat_label(k):
    return _L().MATERIALS[k][0]


def _lib_wear_ok(context):
    m, k = _lib_active(context)
    if m is None:
        return None, "a Library material on the active part"
    if not _L().library_material(m):
        return None, "a material with wear (glass has none)"
    return m, ""


def _lib_tiles(context):
    """The Library tab as A2 tiles: [(sec, tile, family)] ("Materials", then "My Kits"), in the grid's order."""
    L = _L()
    why = _lib_paint_ok(context)
    m, cur = _lib_active(context)
    out = []
    for fam, name, rep in L.MAT_FAMILIES:
        keys = _fam_keys(fam)
        on_ = cur is not None and L.MATERIALS[cur][1] == fam
        if on_:
            n = _lib_users(context, m)
            tip = f"{_mat_label(cur)} on {n} part{'s' if n != 1 else ''} · click: the {name.lower()} swatches"
        else:
            tip = f"{len(keys)} {name.lower()} materials: " + ", ".join(_mat_label(k) for k in keys[:4]) + \
                  ("…" if len(keys) > 4 else "") + " · click: the swatches"
        out.append((LIB_SEC, dict(idname="modpro.lib_material", props={"key": cur if on_ else rep}, text=name,
                                  orig=name, icon="lib_materials", enabled=not why, depress=on_, tip=tip,
                                  hint=why, ckey="lib@" + fam, lib="family", swatch=cur if on_ else rep,
                                  act=("a2_drawer", LIB_DRAWER + fam)), "Materials"))
    wm, wwhy = _lib_wear_ok(context)
    out.append((LIB_SEC, dict(idname="modpro.lib_material", props={}, text="Wear & Dirt", orig="Wear & Dirt",
                              icon="lib_wear", glyph="dust", enabled=wm is not None, depress=False, hint=wwhy,
                              ckey="lib@WEAR",
                              tip="Edge wear and dirt in corners of the active part's Library material "
                                  "(they show in Cycles renders)", lib="wear", act=("a2_drawer", LIB_DRAWER + "WEAR")),
                "Materials"))
    NT = _cat()
    place_tip = next((e[4] for e in getattr(NT, "NEW_TOOLS", ()) if e[2] == "modpro.place_parts"),
                     "Drag a part over any surface: it stands on the normal")
    out.append((LIB_SEC, dict(idname="modpro.place_parts", props={}, text="Place", orig="Place on Surface",
                              icon="Stick", glyph="place", enabled=True, depress=False, tip=place_tip,
                              ckey="modpro.place_parts",
                              lib="place"), "My Kits"))
    out.append((LIB_SEC, dict(idname="modpro.kit_save", props={}, text="Save as Kit", orig="Save as Kit",
                              icon="lib_save", enabled=True, depress=False, ckey="modpro.kit_save", lib="save",
                              tip="Save the selected parts as a kit: it shows here in every project"), "My Kits"))
    try:
        kits = L.list_kits()
    except OSError:
        kits = []
    for nm in kits:
        out.append((LIB_SEC, dict(idname="modpro.kit_add", props={"name": nm}, text=nm, orig=nm, icon="lib_kits",
                                  enabled=True, depress=False, ckey="modpro.kit_add", lib="kit", kit=nm,
                                  rclick=KIT_DRAWER + nm,
                                  tip="Add this kit at the 3D cursor · right-click: delete, rename, kits folder"),
                    "My Kits"))
    try:                                    # History recipes (saved from the History card's step menu)
        from . import histx
        recipes = histx.load_recipes()
    except Exception:
        recipes = []
    for r in recipes:
        out.append((LIB_SEC, dict(idname="modpro.recipe_apply", props={"recipe": r["name"]}, text=r["name"],
                                  orig=r["name"], icon="History", enabled=True, depress=False,
                                  ckey="modpro.recipe_apply", lib="recipe",
                                  tip="History recipe · " + histx.recipe_summary(r) + " · click: put it on the "
                                      "selected parts"), "My Kits"))
    return out


def _lib_tile_icon(t, bx, by, cs, ok, hov, s, cc=None):
    """The picture of a Library tile inside its 32 px box. True when drawn (else the tile draws its glyph)."""
    p = P()
    kind = t.get("lib")
    a = 1.0 if ok else 0.4
    if kind == "family":
        z = S(TILE_SWATCH, s)
        return p.image("mat_" + t["swatch"], bx + (cs - z) // 2, by + (cs - z) // 2, z, z, a)
    if kind == "kit":
        z = cs - S(4, s)
        if p.image("kit:" + t["kit"], bx + S(2, s), by + S(2, s), z, z, a):
            return True
        return _icon("my_parts", bx + cs / 2, by + cs / 2, S(ICON, s), cc or col("label"))   # no thumbnail yet
    if kind == "recipe":
        return _icon("History", bx + cs / 2, by + cs / 2, S(ICON, s), cc or hx(BRAND2, a))
    if kind == "save":
        fs = S(FS_LG, s)
        p.text(bx + cs // 2, base(by, cs, fs), "+", fs, col("txt") if hov else col("label"), 'C')
        return True
    return False


def lib_purpose(context):
    try:
        kits = _L().list_kits()
    except OSError:
        kits = []
    return "Materials and your kits · parts are in Create" if kits else "Your kits appear here, in every project"


# ----- the Materials drawer ----------------------------------------------------

def _lib_drawer_fam(context, d):
    fam = d[len(LIB_DRAWER):]
    if fam not in {f for f, _n, _k in _L().MAT_FAMILIES}:
        _m, k = _lib_active(context)
        fam = _L().MATERIALS[k][1] if k else 'SIMPLE'
    return fam


def _lib_drawer_h(s):
    return (2 * S(8, s) + S(DR_HEAD, s) + S(8, s) + S(DR_ROW, s) + S(8, s) + SW_ROWS * S(SWATCH_PITCH, s) +
            S(6, s) + 2 * S(SLIDER_H, s) + S(NOTE_H, s))


def _stale_tab_drawer(context, area, d):
    """A tab's drawer (Create › Parts options, a kit's menu, the Materials drawer) whose tab is no longer shown:
    it shuts (else an unseen drawer would swallow the next click). True when it did."""
    need = _drawer_tab(d)
    if need is None or need in shown_sections(context, area):
        return False
    P().state.setdefault("a2_drawer", {})[_akey(area)] = None
    return True


def _drawer_tab(d):
    if not d:
        return None
    if d.startswith(PART_DRAWER):
        return "criar"
    if d.startswith((LIB_DRAWER, KIT_DRAWER)):
        return LIB_SEC
    if d.startswith(SCAT_DRAWER):
        return "espalhar"
    return None


def _lib_drawer_rect(context, area, bl, x0, top, iw, s):
    """The Materials drawer: over the panel from the top of the grid (the tabs stay in view); a short panel: it
    rises rather than run past the panel's bottom edge."""
    d = drawer(area)
    if _stale_tab_drawer(context, area, d):
        return None
    yy, gtop = top, None
    for i, (n, h) in enumerate(bl):
        yy -= S(GAP, s) if i else 0
        if n == "grid":
            gtop = yy
            break
        yy -= h
    if gtop is None:
        return None
    total = sum(h for _n, h in bl) + S(GAP, s) * (len(bl) - 1)
    h = _lib_drawer_h(s)
    dy = max(gtop - h, top - total)
    return (x0, int(dy), iw, h, d, [])


def _lib_seg(c, x, y, w, h, d, fam, s):
    """Simple | Plastic | Metal | Glass, each with its swatch dot: switch family without closing the drawer."""
    p = P()
    fs = S(FS_SM, s)
    L = _L()
    _card(x, y, w, h, S(R_MD, s), col("btn"), col("border"))
    fams = L.MAT_FAMILIES
    cells = split_w(x, w, [p.tw(n, fs) + S(26, s) for _f, n, _k in fams])
    ins = S(2, s)
    for i, ((f, n, rep), (bx, bw)) in enumerate(zip(fams, cells)):
        on_ = f == fam
        hov = c.hit(bx, y, bw, h, ("a2_drawer", LIB_DRAWER + f), clipped=False)
        if on_:
            _sel_card(bx + ins, y + ins, bw - 2 * ins, h - 2 * ins, S(R_SM, s))
        elif hov:
            p.rr(bx + ins, y + ins, bw - 2 * ins, h - 2 * ins, S(R_SM, s), _hover_fill()[0])
        elif i and fams[i - 1][0] != fam:
            p.rr(bx, y + S(7, s), 1, h - 2 * S(7, s), 0, col("border"))
        z = S(10, s)
        tw_ = int(math.ceil(p.tw(n, fs)))
        gx = bx + (bw - (z + S(5, s) + tw_)) // 2
        p.image("mat_" + rep, gx, y + (h - z) // 2, z, z)
        p.text(gx + z + S(5, s), base(y, h, fs), n, fs, col("txt") if (on_ or hov) else col("label"))
        if hov:
            _tip(f"{n} materials", ", ".join(_mat_label(k) for k in _fam_keys(f)), bx, y)


def _lib_slider(c, x, y, w, label, value, act, s, why=""):
    p = P()
    fs = S(FS_SM, s)
    h = S(SLIDER_H, s)
    ok = act is not None
    lab_w = S(92, s)
    p.text(x, base(y, h, fs), label, fs, col("label") if ok else col("off"))
    vw = S(30, s)
    lx, bw = x + lab_w, w - lab_w - vw - S(8, s)
    cy = y + h // 2
    hov = c.hit(lx - S(6, s), y, bw + S(12, s), h, act, clipped=False) if ok else c.over(lx, y, bw, h)
    p.rr(lx, cy - S(2, s), bw, S(4, s), S(2, s), col("border"))
    v = max(0.0, min(float(value or 0.0), 1.0))
    if ok:
        p.rr(lx, cy - S(2, s), max(S(4, s), int(bw * v)), S(4, s), S(2, s), hx(BRAND))
        k = S(12, s)
        kx = int(lx + bw * v - k / 2)
        p.rr(kx, cy - k // 2, k, k, k / 2, col("txt") if hov else hx("dfe3ea"))
    p.text(x + w, base(y, h, fs), f"{v:.2f}" if ok else "\u2013", fs, col("txt") if ok else col("off"), 'R')
    if hov:
        _tip(label, ("Drag: 0 = off · shows in Cycles renders" if ok else "Needs: " + why), lx, y)


def _draw_lib_drawer(context, c, area, rect, s):
    """The Materials drawer (laid over the panel like the Pivot drawers): the family selector, the swatches (click:
    apply, Ctrl / Edit Mode: the selected faces; hover: a big preview beside the panel), Edge wear and Dirt."""
    p = P()
    L = _L()
    x, y, w, h, d, _rows = rect
    fam = _lib_drawer_fam(context, d)
    elevation(x, y, w, h, S(R_LG, s), s, 0.7)
    _card(x, y, w, h, S(R_LG, s), col("pop"), col("hover_line"))
    relief(x, y, w, h, S(R_LG, s), s, 0.7)
    p.rr(x + S(R_LG, s), y + h - 2, w - 2 * S(R_LG, s), 1, 0, (1, 1, 1, 0.06))
    c.hit(x, y, w, h, ("a2_nop",), clipped=False)
    pad = S(8, s)
    top = y + h - pad
    hd = S(DR_HEAD, s)
    fs, fsm = S(FS_MD, s), S(FS_SM, s)
    p.text(x + pad + S(2, s), base(top - hd, hd, fs), "Materials", fs, col("txt"), bold=True)
    xs = S(16, s)
    cx_, cy_ = x + w - pad - xs, top - hd
    xh = c.hit(cx_, cy_, xs, xs, ("a2_drawer", d), clipped=False)
    if xh:
        p.rr(cx_, cy_, xs, xs, S(R_SM, s), col("hover"))
        _tip("Close", "Or click anywhere outside it · Esc", cx_, cy_)
    p._xmark(cx_ + xs / 2, cy_ + xs / 2, 3 * s, col("txt") if xh else col("label"), 1.0 * s)
    m, cur = _lib_active(context)
    if cur is not None:
        n = _lib_users(context, m)
        on = f"on: {_mat_label(cur)} · {n} part{'s' if n != 1 else ''}"
        room = w - 2 * pad - xs - S(8, s) - int(p.tw("Materials", fs, bold=True)) - S(12, s)
        p.text(cx_ - S(8, s), base(top - hd, hd, fsm), _cut(on, fsm, room), fsm, col("muted"), 'R')
    ry = top - hd - S(8, s) - S(DR_ROW, s)
    _lib_seg(c, x + pad, ry, w - 2 * pad, S(DR_ROW, s), d, fam, s)
    # the swatches: 23 px, 8 a row; the applied one wears a brand ring
    why = _lib_paint_ok(context)
    keys = _fam_keys(fam)
    pitch, z = S(SWATCH_PITCH, s), S(SWATCH, s)
    per = max(1, (w - 2 * pad) // pitch)
    gx0 = x + pad + ((w - 2 * pad) - per * pitch) // 2
    sy0 = ry - S(8, s)
    for i, k in enumerate(keys):
        col_, row_ = i % per, i // per
        cx0 = gx0 + col_ * pitch
        cy0 = sy0 - (row_ + 1) * pitch
        sx, sy = cx0 + (pitch - z) // 2, cy0 + (pitch - z) // 2
        label = _mat_label(k)
        hov = c.hit(cx0, cy0, pitch, pitch, ("op", "modpro.lib_material", {"key": k}, not why, label,
                                              "lib_materials", LIB_SEC), clipped=False)
        ring = S(3, s)
        if k == cur:
            p.rr(sx - ring, sy - ring, z + 2 * ring, z + 2 * ring, (z + 2 * ring) / 2, hx(BRAND))
            p.rr(sx - ring + S(2, s), sy - ring + S(2, s), z + 2 * ring - S(4, s), z + 2 * ring - S(4, s),
                 (z + 2 * ring - S(4, s)) / 2, col("pop"))
        elif hov and not why:
            p.rr(sx - ring, sy - ring, z + 2 * ring, z + 2 * ring, (z + 2 * ring) / 2, col("hover_line"))
            p.rr(sx - ring + 1, sy - ring + 1, z + 2 * ring - 2, z + 2 * ring - 2, (z + 2 * ring - 2) / 2, col("pop"))
        p.image("mat_" + k, sx - S(1, s), sy - S(1, s), z + S(2, s), z + S(2, s), 1.0 if not why else 0.45)
        if hov:
            v = L.MATERIALS[k]
            lines = [f"{_fam_name(v[1])} · rough {v[4]:.2f}" + (" · metal" if v[3] else ""),
                     "click: apply · Ctrl: selected faces" if not why else "needs: " + why]
            p.state["tip"] = (label, lines[0], cx0, cy0, None, ("mat_" + k, lines))
            p.state["tip_fast"] = True
    # Edge wear and Dirt in corners (brand, not orange): the active part's Library material
    wm, wwhy = _lib_wear_ok(context)
    yy = sy0 - SW_ROWS * pitch - S(6, s)
    for label, which, node in (("Edge wear", "wear", L.WEAR_NODE), ("Dirt in corners", "dirt", L.DIRT_NODE)):
        yy -= S(SLIDER_H, s)
        val = wm.node_tree.nodes[node].outputs[0].default_value if wm is not None else 0.0
        lab_w = S(92, s)
        bw = w - 2 * pad - S(4, s) - lab_w - S(30, s) - S(8, s)
        act = ("slider", which, x + pad + S(2, s) + lab_w, bw) if wm is not None else None
        _lib_slider(c, x + pad + S(2, s), yy, w - 2 * pad - S(4, s), label, val, act, s, wwhy)
    yy -= S(NOTE_H, s)
    note = ("Click: apply · Ctrl-click: only the selected faces" if not why else "Needs: " + why) \
        if wm is not None or why else "Wear & dirt need " + wwhy
    p.text(x + pad + S(2, s), base(yy, S(NOTE_H, s), fsm), _cut(note, fsm, w - 2 * pad), fsm, col("muted"))


# ----- Create › Parts: the M size chip and the right-click drawer; the kit menu --------------------------------

def _part_key(t):
    if t.get("idname") != "modpro.lib_part":
        return None
    k = (t.get("props") or {}).get("key")
    return k if k in PART_SIZED else None


def _real_on(context):
    try:
        from .measure import real_unit
        return bool(real_unit(context.scene))
    except Exception:
        return False


def _part_job(context, t):
    """The tip line of a Create part: its size and variation (what a click makes) · right-click: the options."""
    k = _part_key(t)
    if k is None:
        return None
    ui = context.window_manager.modpro_ui
    bits = [ui.lib_m_size if _real_on(context) else "size: the part under it"]
    if k == "bolt_hex":
        bits.append(("hex" if ui.lib_bolt_head == 'HEX' else "round") + " head")
        if ui.lib_bolt_shaft:
            bits.append("shaft")
    return " · ".join(bits) + " · right-click: " + ("size, head" if k == "bolt_hex" else "size")


def _part_drawer_spec(context, d):
    k = d[len(PART_DRAWER):]
    if k not in PART_SIZED:
        return []
    ui = context.window_manager.modpro_ui
    real = _real_on(context)
    DRAWER_TITLE[d] = PART_SIZED[k] + ("" if real else " · Real scale off")
    sdesc = "Its metric size" if real else "Real scale is off: the size follows the part under it (kept for later)"
    rows = [("", "seg", [dict(label=m_, act=("lib_set", "lib_m_size", m_), on=ui.lib_m_size == m_,
                              title=f"Size {m_}", desc=sdesc) for m_, _n, _d in _L().M_SIZES])]
    if k == "bolt_hex":
        rows.append(("", "seg", [dict(label="Hex head", act=("lib_set", "lib_bolt_head", 'HEX'),
                                      on=ui.lib_bolt_head == 'HEX', title="Hex head", desc="A hex head, for a wrench",
                                      clip=("modpro.lib_part", {"key": "bolt_hex", "head": 'HEX', "shaft": 'OFF'})),
                                 dict(label="Round head", act=("lib_set", "lib_bolt_head", 'ROUND'),
                                      on=ui.lib_bolt_head == 'ROUND', title="Round head",
                                      desc="A round (button) head",
                                      clip=("modpro.lib_part", {"key": "bolt_hex", "head": 'ROUND', "shaft": 'OFF'}))]))
        rows.append(("", "toggles", [dict(label="Shaft", act=("lib_set", "lib_bolt_shaft", not ui.lib_bolt_shaft),
                                          on=bool(ui.lib_bolt_shaft), title="Shaft",
                                          desc="A threaded shaft, 2.5 × the M size long",
                                          clip=("modpro.lib_part", {"key": "bolt_hex", "head": 'HEX', "shaft": 'ON'}))]))
    return rows


def _kit_drawer_spec(context, d):
    nm = d[len(KIT_DRAWER):]
    DRAWER_TITLE[d] = _cut(nm, S(FS_MD, 1.0), 160)
    return [("", "buttons", [dict(label="Rename", act=("op", "modpro.kit_rename", {"name": nm}, True, "Rename kit"),
                                  title="Rename kit", desc="Give this kit another name (its file and thumbnail)"),
                             dict(label="Delete", act=("kitdel", nm), title="Delete kit",
                                  desc="Delete this kit from your library (asks first)"),
                             dict(label="Folder", act=("kitfolder",), title="Open kits folder",
                                  desc="The folder with your kits (.blend + thumbnail)")])]


def _parts_chip(context, c, x, hy, s):
    """ "M8 ▾" after the Parts label of the expanded Create grid (Real scale on): opens the size drawer."""
    if not _real_on(context):
        return
    p = P()
    ui = context.window_manager.modpro_ui
    fs = S(FS_SM, s)
    lab = ui.lib_m_size + " \u25be"
    w = int(math.ceil(p.tw(lab, fs))) + S(12, s)
    h = S(14, s)
    y = hy + S(1, s)
    hov = c.hit(x, y, w, h, ("a2_drawer", PART_DRAWER + "bolt_hex"))
    _card(x, y, w, h, h / 2, col("hover") if hov else col("btn"), col("hover_line") if hov else col("border"))
    p.text(x + w // 2, base(y, h, fs), lab, fs, col("txt"), 'C')
    if hov:
        _tip("Part size", "The M size of bolts, nuts and rivets (Real scale) · also: right-click a part", x, y)
