"""First-run tour and "What's new".

Right after Mako is installed, four cards are laid over the 3D view, once: the panel, favorites & keys, Quad Draw,
Sheet Rig. Next / Back / Skip (Enter, ← →, Esc). After an update, one card lists the top lines of the new version's
changelog instead. Both can be opened again any time (modpro.tour, mode TOUR or WHATS_NEW).

The flags live in the onboarding store (gxui: a small JSON file next to the Mako settings), so they survive Blender
restarts and add-on updates: "tour_done" (the version the tour was finished or skipped in) and "seen_version" (the
last version whose What's new was shown)."""

import os
import time

import bpy
from bpy.props import EnumProperty

from . import gxui as U

CARDS = (
    dict(key="panel", kicker="1 · The panel", title="Everything sits in one card",
         body="The Mako panel lives in the 3D view. Pivot on top, then your favorites and six tabs in the order of "
              "the job: Create, Curves, Cuts, Finish, Retopo, Measure. Hover any tool: the line under the grid says "
              "what it does.",
         keys=(("Ctrl+Shift+Alt+Space", "show / hide"), ("N", "sidebar settings"))),
    dict(key="favs", kicker="2 · Favorites & keys", title="Your 8 tools, on 1–8",
         body="Drag any tool onto the favorites row, or press Ctrl+1–8 on it in the command palette. Keys 1–8 run "
              "them over any 3D view. Alt+Space searches every tool; hold ? to see every shortcut.",
         keys=(("Alt+Space", "palette"), ("1–8", "favorites"), ("?", "all keys"))),
    dict(key="quad", kicker="3 · Quad Draw", title="Retopology that feels like drawing",
         body="Retopo › Quad Draw over a high-poly part: click dots, Shift+click to fill quads, Shift+drag to relax, "
              "Ctrl+click for a loop, F to patch a hole. X mirrors as you go. Esc when you're done.",
         keys=(("LMB", "dot"), ("Shift+LMB", "quad"), ("F", "patch"))),
    dict(key="cuts", kicker="4 · Cuts & finish", title="Cut, sharpen, change your mind",
         body="Cuts › Draw Cutter: draw a box, circle or polygon on the surface and pull its depth; the cut stays live. "
              "Finish › Sharpen adds the bevel, smoothing and weighted normals in one step you can edit later.",
         keys=(("M", "cut mode"), ("T", "through all"), ("Shift+Q", "smart menu"))),
)

# used when the changelog file isn't shipped next to the add-on
WHATS_NEW = {          # baked from CHANGELOG.md (not shipped): "Headline: one line" each, newest version first
    "0.79.1": ("Tabs in colour, lined up", [
        "Tabs: every tab shows its colour; the second row sits on the first row's columns.",
        "Folded panel: its tab shows the same MAKO fin as the header.",
    ]),
    "0.79.0": ("A Library that fits", [
        "Library: the same tile grid as every tab: material families open small swatches, preview on hover.",
        "My Kits: Save as Kit, your kits with thumbnails, right-click to rename, delete or open the folder.",
        "Parts live in Create now: right-click Bolt, Nut or Rivet for size M3-M16, head and shaft.",
    ]),
    "0.78.0": ("Snap, favorite sets, four fixes", [
        "Snap: a split button in the Pivot card: the magnet toggles snapping, the other half picks targets.",
        "Favorites: 8 fixed slots; a missing tool keeps its place as a ghost, so the other keys don't move.",
        "Favorite sets: name, switch, import and export your 1-8; a set can load by itself in Edit Mode.",
        "Fixes: Edge Cutter closes the part, Bridge is a History step, Face to Face works in Object Mode.",
        "Mirror by ID accepts loose symmetric islands; Smart Retopo no longer shows a false warning.",
    ]),
    "0.77.1": ("Updates without a restart", [
        "Update: a Mako tool left open is closed cleanly, and its overlay, cursor and header go away.",
        "Update: old timers stop, the panel stays clickable, and your settings backup is saved first.",
        "Update: a refused zip shows an error instead of Installed; the updated card shows once, also via Blender.",
    ]),
    "0.77.0": ("A History you can trust", [
        "History: Round Hole, Extrude and Boolean Cleanup rebuild the same every time; bevels keep all their edges.",
        "Support Loops: no more collapsed loops, stray points or zero-area faces at tight corners.",
        "Edit Mode: changing a step keeps your own selection; a step that broke says failed, with the reason.",
        "Clear Sharp: hovering it no longer removes Sharpen's modifiers; Unlock keeps the picked step.",
    ]),
    "0.76.0": ("Every tab one click away", [
        "Tabs: two rows, no More: Origin, Edit, Deform, Display and Library sit under the first six.",
        "Header: the wordmark reads MAKO Mesh, the first tool of the Mako Suite.",
        "Measure: Photo References left the panel; Measure is real size, ruler and scale check.",
    ]),
    "0.75.0": ("Less to learn, more to use", [
        "Focus: Suzanne and the Model Sheet left the panel; the ' keys are Blender's again.",
        "Cable: draws in empty space too (on the ground or at the 3D cursor's depth), no error.",
        "Mirror: keeps the side your part is on; Origin Top/Base follow the world.",
        "Blend Union: a round fillet where parts meet; Boolean fixes for touching and self-overlapping cutters.",
        "Panel: drawer focus mode, smooth fold, blue dock preview, soft shadow, key numbers always visible.",
    ]),
    "0.72.0": ("A panel you can read at a glance", [
        "Tabs in job order: Create, Curves, Cuts, Finish, Retopo, Measure; labelled families; Extras hidden.",
        "Quad Draw: Shift fills the right quad under the cursor, never overlapping; Shift+Wheel tries the next one.",
        "Hard-surface: Smart Menu (Shift+Q), Repeat Cut, Bevel Width, Strip Width, Draw Cutter Make/Intersect.",
        "History: right-click menu, Bake up to Here, deterministic rebuilds, faster drags, safe Delete History.",
        "Retopo: Quad Cage after Sharpen grades A, Auto Quads on open meshes, tighter UVs; Contact Us in About.",
    ]),
    "0.71.0": ("Cleaner quads, Maya-friendly keys", [
        "Quad Cage: field-aligned layout with half the poles; Keep topology cleans light meshes.",
        "Auto Quads: guide strokes steer the flow; non-closed meshes are repaired or the reason is shown.",
        "Smart Inset: Alt keeps navigation, outset is O, type values, Ctrl+Z cancels; inner vertices follow the rim.",
        "Edit Mode: Create tiles add into the mesh you're editing; Maya keys: E rotates, Ctrl+E extrudes.",
        "Quad Draw: smooth hover on 2M-triangle meshes; Export runs Studio QC first with Export Anyway.",
    ]),
    "0.70.0": ("Every overlay closes like it should", [
        "N key: Blender's sidebar again; turn the panel on N back on in Preferences.",
        "One layer at a time: a drawer, card or menu closes on a click anywhere outside it, in any view, or Esc.",
        "Keys: 1–8 follow one rule over the panel and the view; Edit Mode 1/2/3 stay vertex / edge / face.",
        "Small views: the panel folds its chrome so the tools always keep a row; overlays fit at 2x.",
        "Sheet editor: Ctrl+Z inside, right click cancels only the drag, Auto keeps your boxes.",
        "Settings kept: tone, darkness, place and Pivot bar survive File › New and a restart.",
    ]),
    "0.69.0": ("Hard-surface pack", [
        "Draw Cutter: draw box, circle, polygon or lasso cutters on the surface, with a live result.",
        "Sharpen: one click sets sharp edges, bevel weights, Bevel, Weld and Weighted Normal.",
        "To Fillet / To Chamfer / Unchamfer: convert bevel strips or remove them back to a sharp corner.",
        "Boolean Cleanup: welds seams, removes slivers, dissolves coplanar splits and fixes normals.",
    ]),
    "0.68.0": ("Panel polish", [
        "Contrast: text at least 4.5:1 on Black, Graphite and Abyss; 10 px minimum.",
        "Tip line: hover a tool for its name, what it does and its key.",
        "History: drag a step to reorder it; Delete History asks twice.",
        "About: the wordmark opens What's new, Shortcut sheet, Tour, Profiles and updates.",
        "Ghost preview: hover a History step to see the part at that step.",
    ]),
    "0.67.0": ("Retopo in one click", [
        "Smart Inset Spread: dense round corners inset with no merges or crossings.",
        "Auto Quads: one-click quad retopology with guides, symmetry and density.",
        "Patch Patterns: grid or 1/2/3-pole fills; the wheel cycles them.",
        "Bake from Live: normal and AO maps onto the retopo, UVs made if missing.",
        "Autosave: recovery copies every 3 minutes without touching your file.",
    ]),
    "0.66.0": ("From boolean to SubD cage", [
        "Quad Cage: a boolean result becomes an all-quad, manifold SubD cage.",
        "Clean to Quads: a light in-place cleanup, optional all-quads split.",
        "Topology Guide: grades the mesh A–F and marks problems with short tips.",
    ]),
    "0.65.1": ("Find anything, learn everything", [
        "Command palette: Alt+Space searches every tool; Ctrl+1–8 makes a favorite.",
        "Shortcut sheet: hold ? or F1 for the keys of your mode; tap to pin.",
        "Profiles: Hard-surface, Retopo and Sheet layouts; share yours as JSON.",
        "Tour and What's new: four short cards, and this card after each update.",
    ]),
    "0.65.0": ("Find anything, learn everything", [
        "Command palette: Alt+Space over the 3D view searches every tool; Ctrl+1–8 makes the highlighted one a "
        "favorite.",
        "Hold ? (or F1) for every Mako shortcut on one sheet, with the keys of your mode highlighted.",
        "Workspace profiles: Hard-surface, Retopo, Sheet, or your own; export them for your team.",
        "History preview: hover a step to see the part as it was right after it.",
    ]),
    "0.64.1": ("Favorite keys everywhere; a darker panel on demand", [
        "Keys 1–8 run your favorites anywhere over a 3D view, not only over the panel.",
        "In Edit Mode, 1/2/3 stay vertex / edge / face; 4–8 run favorites (an option gives 1/2/3 to favorites).",
        "Darker panel: a new Abyss tone and a Darkness slider (Display), or Ctrl+wheel over the panel.",
    ]),
    "0.64.0": ("Model Sheet Rig, Smart Inset, multi-viewport fixes", [
        "Mako Sheet Rig: one model sheet, views found and split, each on its own axis plane.",
        "Smart Inset never folds over itself: short edges merge, crowded vertices stop before crossing.",
        "Edge bars and floating windows behave with split viewports and second windows.",
        "Clean + Bevel repairs broken boolean results; Instant Cut handles self-crossing strokes.",
    ]),
}


# ---------------------------------------------------------------------------
# flags
# ---------------------------------------------------------------------------

def should_show(store, version, prior=None):
    """'TOUR' on the first run, 'WHATS_NEW' when the version is newer than the last one seen, else None.
    prior: the version an older Mako left in its settings backup — someone who used Mako before this tour existed
    gets What's new (they know the panel), not the beginner tour."""
    if not store.get("tour_done"):
        if prior and U.vtuple(prior) < U.vtuple(version):
            return 'WHATS_NEW'
        return 'TOUR'
    seen = store.get("seen_version") or store.get("tour_done")
    if U.vtuple(version) > U.vtuple(seen):
        return 'WHATS_NEW'
    return None


def mark_tour_done(version=None):
    v = version or U.version()
    d = U.load()
    d["tour_done"] = v
    d["seen_version"] = v if U.vtuple(v) > U.vtuple(d.get("seen_version", "0")) else d.get("seen_version", v)
    U.save(d)


def mark_seen(version=None):
    """What's new was shown. Someone who got What's new instead of the tour knows the panel: the tour counts as
    done too (it stays one click away: Take the tour, or the palette)."""
    v = version or U.version()
    d = U.load()
    d["seen_version"] = v
    d.setdefault("tour_done", v)
    U.save(d)


def reset_flags():
    d = U.load()
    d.pop("tour_done", None)
    d.pop("seen_version", None)
    U.save(d)


# ---------------------------------------------------------------------------
# What's new: the newest section of CHANGELOG.md
# ---------------------------------------------------------------------------

def _changelog_path():
    here = os.path.dirname(__file__)
    for p in (os.path.join(here, "CHANGELOG.md"), os.path.join(os.path.dirname(here), "CHANGELOG.md")):
        if os.path.isfile(p):
            return p
    return None


def parse_changelog(text, version, n=5):
    """(title, [lines]) of '## <version>: title' — the top n bullets, each cut to its first sentence."""
    title, lines, inside = None, [], False
    for raw in text.splitlines():
        ln = raw.strip()
        if ln.startswith("## "):
            if inside:
                break
            head = ln[3:]
            v, _, t = head.partition(":")
            if v.strip() == version:
                inside, title = True, t.strip()
            continue
        if inside and ln.startswith("- "):
            item = ln[2:].strip()
            cut = item.find(". ")
            if 0 < cut < 150:
                item = item[:cut + 1]
            elif len(item) > 150:
                item = item[:147].rsplit(" ", 1)[0] + "…"
            lines.append(item)
            if len(lines) >= n:
                break
    return (title, lines) if title is not None else None


def whats_new(version=None, n=5):
    version = version or U.version()
    p = _changelog_path()
    if p:
        try:
            with open(p, encoding="utf-8") as f:
                got = parse_changelog(f.read(), version, n)
            if got:
                return got
        except OSError:
            pass
    if version in WHATS_NEW:
        t, lines = WHATS_NEW[version]
        return t, lines[:n]
    older = [v for v in WHATS_NEW if U.vtuple(v) <= U.vtuple(version)       # a fix release (0.69.1): the notes
             and U.vtuple(v)[:2] == U.vtuple(version)[:2]]                    # of its line (0.69.0)
    if older:
        t, lines = WHATS_NEW[max(older, key=U.vtuple)]
        return t, lines[:n]
    return ("Mako was updated", ["Your settings, favorites and kits were kept."])


# ---------------------------------------------------------------------------
# drawing
# ---------------------------------------------------------------------------

CARD_W = 520
ILLU_H = 148

_st = {"on": False, "region": None, "mode": 'TOUR', "i": 0, "hits": {}, "hover": None, "t0": 0.0}
_handle = [None]


def _illustration(key, x, y, w, h, s):
    """A small drawing per card, in the panel's own shapes and colours."""
    U.rr(x, y, w, h, U.S(U.R_LG, s), U.col("inset"))
    cx, cy = x + w / 2, y + h / 2
    A2 = U.A2
    if key == "panel":
        pw, ph = U.S(136, s), h - U.S(20, s)
        px, py = int(cx - pw / 2), int(cy - ph / 2)
        m, cw, g = U.S(8, s), U.S(16, s), U.S(4, s)
        U.card(px, py, pw, ph, U.S(U.R_LG, s), U.col("panel"), U.col("border"))
        t = py + ph
        U.rr(px + m, t - U.S(16, s), U.S(10, s), U.S(8, s), 2, U.hx(U.BRAND))                 # logo + wordmark
        U.rr(px + m + U.S(14, s), t - U.S(14, s), U.S(34, s), U.S(4, s), 2, U.col("label"))
        U.rr(px + m, t - U.S(38, s), pw - 2 * m, U.S(16, s), U.S(4, s), U.col("btn"))          # pivot card
        for i in range(3):
            U.rr(px + m + U.S(4 + i * 14, s), t - U.S(34, s), U.S(10, s), U.S(8, s), 2,
                 U.hx(("ff3352", "8bdc00", "2890ff")[i], 0.85))
        for i in range(6):                                                                     # favourites
            U.rr(px + m + i * (cw + g + U.S(1, s)), t - U.S(58, s), cw, U.S(14, s), U.S(3, s), U.col("btn"))
        for i, (_k, sec, _n) in enumerate(A2.CATS):                                           # tabs
            U.rr(px + m + i * (cw + g + U.S(1, s)), t - U.S(66, s), cw, U.S(2, s), 1,
                 U.hx(A2.sec_hex(sec)) if i == 0 else U.col("hover_line"))
        for r_ in range(2):                                                                    # tool tiles
            for c_ in range(6):
                bx = px + m + c_ * (cw + g + U.S(1, s))
                by = t - U.S(88 + r_ * 20, s)
                U.rr(bx, by, cw, cw, U.S(4, s), U.col("btn"))
                U.rr(bx + U.S(5, s), by + U.S(5, s), U.S(6, s), U.S(6, s), U.S(2, s),
                     U.hx(A2.sec_hex(A2.CATS[0][1]), 0.9))
        U.rr(px + m, py + U.S(6, s), pw - 2 * m, U.S(8, s), U.S(3, s), U.col("btn"))          # History bar
        U.rr(px + m, py + U.S(6, s), U.S(44, s), U.S(8, s), U.S(3, s), U.hx(U.BRAND, 0.85))
    elif key == "favs":
        n, sz, g = 8, U.S(36, s), U.S(8, s)
        tw_ = n * sz + (n - 1) * g
        x0, y0 = int(cx - tw_ / 2), int(cy - sz / 2 + U.S(10, s))
        names = ("Bevel", "Inset", "Boolean", "Quad Draw", "Multi-Cut", "Mirror X", "Ruler", "Tube")
        for i in range(n):
            bx = x0 + i * (sz + g)
            hi = i == 2
            U.card(bx, y0, sz, sz, U.S(U.R_LG, s), U.col("hover" if hi else "btn"),
                   U.hx(U.BRAND) if hi else U.col("border"))
            sec = A2.CATS[i % 6][1]
            U.icon(names[i], bx + sz / 2, y0 + sz / 2, U.S(18, s), U.hx(A2.sec_hex(sec)))
            U.keycap(bx + (sz - U.S(18, s)) // 2, y0 - U.S(26, s), str(i + 1), s, hi=hi)
    elif key == "quad":
        # a grid of quads being drawn over a soft surface, with dots
        cols, rows, q = 6, 3, U.S(26, s)
        x0, y0 = int(cx - cols * q / 2), int(cy - rows * q / 2)
        U.rr(x0 - U.S(18, s), y0 - U.S(14, s), cols * q + U.S(36, s), rows * q + U.S(28, s), U.S(40, s),
             U.col("btn"))
        line = U.hx(A2.sec_hex("retopo"), 0.9)
        for r_ in range(rows + 1):
            U.rr(x0, y0 + r_ * q, (cols - (1 if r_ == rows else 0)) * q, 1, 0, line)
        for c_ in range(cols + 1):
            U.rr(x0 + c_ * q, y0, 1, rows * q if c_ < cols else (rows - 1) * q, 0, line)
        U.rr(x0 + (cols - 1) * q + 1, y0 + (rows - 1) * q + 1, q - 1, q - 1, 0,
             U.P()._mix(U.hx(U.BRAND), U.col("btn"), 0.35))
        for r_ in range(rows + 1):
            for c_ in range(cols + 1):
                if r_ == rows and c_ == cols:
                    continue
                U.rr(x0 + c_ * q - U.S(2, s), y0 + r_ * q - U.S(2, s), U.S(5, s), U.S(5, s), U.S(3, s), U.hx("ececee"))
        dx, dy = x0 + cols * q + U.S(14, s), y0 + rows * q + U.S(10, s)
        U.rr(dx - U.S(4, s), dy - U.S(4, s), U.S(9, s), U.S(9, s), U.S(5, s), U.hx(U.BRAND))
    elif key == "sheet":
        names = ("Front", "Side", "Top", "Back")
        fw, fh, g = U.S(92, s), h - U.S(40, s), U.S(12, s)
        x0 = int(cx - (4 * fw + 3 * g) / 2)
        y0 = int(y + U.S(14, s))
        for i, nm in enumerate(names):
            bx = x0 + i * (fw + g)
            U.card(bx, y0, fw, fh, U.S(U.R_MD, s), U.col("panel"), U.col("hover_line"))
            mid = bx + fw / 2
            c_ = U.hx("8a909a")
            if nm in ("Front", "Back"):
                U.rr(mid - U.S(14, s), y0 + U.S(28, s), U.S(28, s), U.S(40, s), U.S(8, s), c_)
                U.rr(mid - U.S(9, s), y0 + U.S(70, s), U.S(18, s), U.S(18, s), U.S(9, s), c_)
            elif nm == "Side":
                U.rr(mid - U.S(9, s), y0 + U.S(28, s), U.S(18, s), U.S(40, s), U.S(7, s), c_)
                U.rr(mid - U.S(9, s), y0 + U.S(70, s), U.S(18, s), U.S(18, s), U.S(9, s), c_)
            else:
                U.rr(mid - U.S(20, s), y0 + U.S(36, s), U.S(40, s), U.S(30, s), U.S(14, s), c_)
            U.rr(bx + U.S(6, s), y0 + U.S(24, s), fw - U.S(12, s), 1, 0, U.hx(U.BRAND, 0.85))
            U.rr(bx + U.S(6, s), y0 + U.S(90, s), fw - U.S(12, s), 1, 0, U.hx(U.BRAND, 0.85))
            ff = U.S(U.FS_XS, s)
            U.text(mid, y0 + U.S(8, s), nm, ff, U.col("label"), 'C')
    elif key == "new":
        U.icon("Update", cx, cy + U.S(6, s), U.S(40, s), U.hx(U.BRAND))
        U.text(cx, cy - U.S(36, s), "v" + U.version(), U.S(U.FS_LG, s), U.col("txt"), 'C')


def card_rect(region, s, h):
    w = min(U.S(CARD_W, s), region.width - U.S(32, s))
    x = (region.width - w) // 2
    y = max(U.S(16, s), (region.height - h) // 2)
    return x, y, w, h


def _draw():
    st = _st
    if not st["on"]:
        return
    region = bpy.context.region
    if region is None or region.as_pointer() != st["region"]:
        return
    try:
        draw_card(region, U.scale())
    except Exception as e:
        print("Mako tour draw:", e)


def _content(region, s, lean=False):
    """lean: a view too short even at the smallest scale: no key row, no illustration."""
    st = _st
    pad = U.S(24, s)
    tf, bf = U.S(U.FS_LG, s), U.S(U.FS_MD, s)
    w0 = min(U.S(CARD_W, s), region.width - U.S(32, s))
    tour = st["mode"] == 'TOUR'
    if tour:
        cd = CARDS[st["i"]]
        kicker, title, body, keys, ill = cd["kicker"], cd["title"], cd["body"], cd["keys"], cd["key"]
        blines = U.wrap(body, bf, w0 - 2 * pad, 6)
        items = []
    else:
        ttl, items = whats_new()
        kicker, title, keys, ill = "What's new · " + U.version(), ttl, (), "new"
        blines = []
    illu_h = U.S(ILLU_H if tour else 96, s)
    if lean:
        keys, illu_h = (), U.S(4, s)
    lh = U.S(18, s)
    item_lines = [U.wrap(it, bf, w0 - 2 * pad - U.S(14, s), 2) for it in items]
    h = (pad // 2 + illu_h + U.S(20, s) + U.S(18, s) + U.S(24, s) + len(blines) * lh
         + sum(len(L) * lh + U.S(6, s) for L in item_lines)
         + (U.S(36, s) if keys else 0) + U.S(20, s) + U.S(32, s) + pad)
    return h, (pad, tf, bf, tour, kicker, title, keys, ill, blines, illu_h, lh, item_lines)


def fit_scale(region, s):
    """The card's scale: the UI scale, or smaller (down to 60 %) so the whole card fits the view."""
    s0 = s
    if region.width - U.S(32, s0) < U.S(CARD_W, s):      # a narrow view: the card's scale, not its layout, gives
        s = max(min(1.0, s0), s0 * 0.6, (region.width - U.S(32, s0)) / CARD_W)
    for _ in range(6):
        h, _d = _content(region, s)
        avail = region.height - U.S(32, s0)
        lo = min(s, max(min(1.0, s0), s0 * 0.6))
        if h <= avail or s <= lo + 1e-6:
            break
        s = max(lo, s * max(0.8, avail / h))
    return s


def _fits(region, s, lean):
    return _content(region, s, lean)[0] <= region.height - U.S(16, s)


def draw_card(region, s):
    st = _st
    U.tone()
    hits = st["hits"] = {}
    s = fit_scale(region, s)
    lean = not _fits(region, s, False)
    h, (pad, tf, bf, tour, kicker, title, keys, ill, blines, illu_h, lh, item_lines) = _content(region, s, lean)
    h = min(h, region.height - U.S(16, s))
    x, y, w, h = card_rect(region, s, h)
    hits["card"] = (x, y, w, h)
    U.scrim(region, 0.45)
    U.panel_card(x, y, w, h, s)
    top = y + h - pad // 2
    if not lean:                               # (a very short view: the words, no picture)
        _illustration(ill, x + pad // 2, top - illu_h, w - pad, illu_h, s)
    cy = top - illu_h - U.S(20, s)
    kf = U.S(U.FS_SM, s)
    U.text(x + pad, cy - U.S(4, s), kicker.upper(), kf, U.hx(U.BRAND2))
    cy -= U.S(18, s)
    U.text(x + pad, cy - U.S(14, s), title, tf, U.col("txt"))
    cy -= U.S(24, s)
    for ln in blines:
        cy -= lh
        U.text(x + pad, cy + U.S(4, s), ln, bf, U.col("label"))
    for L in item_lines:
        for j, ln in enumerate(L):
            cy -= lh
            if j == 0:
                U.rr(x + pad, cy + U.S(8, s), U.S(5, s), U.S(5, s), U.S(3, s), U.hx(U.BRAND))
            U.text(x + pad + U.S(14, s), cy + U.S(4, s), ln, bf, U.col("label"))
        cy -= U.S(6, s)
    if keys:
        cy -= U.S(36, s)
        kx = x + pad
        for combo, what in keys:
            kx += U.draw_keycaps(kx, cy + U.S(8, s), combo, s)
            kx += U.text(kx + U.S(3, s), U.base(cy + U.S(8, s), U.S(18, s), U.S(U.FS_SM, s)), what,
                         U.S(U.FS_SM, s), U.col("muted")) + U.S(18, s)
    # footer: dots · Skip / Back · Next
    by = y + pad - U.S(4, s)
    bh = U.S(32, s)
    hov = st.get("hover")
    if tour:
        n = len(CARDS)
        for i in range(n):
            on = i == st["i"]
            dw = U.S(18 if on else 6, s)
            dx = x + pad + sum(U.S(18 if j == st["i"] else 6, s) + U.S(6, s) for j in range(i))
            U.rr(dx, by + bh // 2 - U.S(3, s), dw, U.S(6, s), U.S(3, s), U.hx(U.BRAND) if on else U.col("hover_line"))
        last = st["i"] == n - 1
        nw = U.S(112, s)
        U.button(hits, x + w - pad - nw, by, nw, bh, "Start modeling" if last else "Next", s, primary=True,
                 hov=hov == "next", key="next")
        sw = U.S(72, s)
        if st["i"] > 0:
            U.button(hits, x + w - pad - nw - U.S(8, s) - sw, by, sw, bh, "Back", s, hov=hov == "back", key="back")
        if not last:
            sk = U.S(U.FS_MD, s)
            sx = x + w - pad - nw - U.S(8, s) - (sw + U.S(8, s) if st["i"] > 0 else 0) - U.S(64, s)
            hits["skip"] = (sx, by, U.S(64, s), bh)
            U.text(sx + U.S(32, s), U.base(by, bh, sk), "Skip tour", sk,
                   U.col("txt") if hov == "skip" else U.col("muted"), 'C')
    else:
        nw = U.S(96, s)
        U.button(hits, x + w - pad - nw, by, nw, bh, "Got it", s, primary=True, hov=hov == "next", key="next")
        tw2 = U.S(120, s)
        U.button(hits, x + w - pad - nw - U.S(8, s) - tw2, by, tw2, bh, "Take the tour", s, hov=hov == "tour",
                 key="tour")


def show(context, region, mode='TOUR'):
    try:                                     # one layer at a time: the panel's drawers / cards close
        from . import panel as _P
        _P.close_overlays()
    except Exception:
        pass
    _st.update(on=True, region=region.as_pointer(), mode=mode, i=0, hover=None, t0=time.time())
    if _handle[0] is None:
        _handle[0] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_PIXEL')
    region.tag_redraw()


def hide():
    _st["on"] = False
    if _handle[0] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_handle[0], 'WINDOW')
        except (ValueError, RuntimeError):
            pass
        _handle[0] = None


def act(what):
    """Next / Back / Skip / Tour. Returns True when the overlay closes."""
    st = _st
    if what == "next":
        if st["mode"] == 'TOUR' and st["i"] < len(CARDS) - 1:
            st["i"] += 1
            return False
        if st["mode"] == 'TOUR':
            mark_tour_done()
        else:
            mark_seen()
        hide()
        return True
    if what == "back":
        st["i"] = max(0, st["i"] - 1)
        return False
    if what == "skip":
        if st["mode"] == 'TOUR':
            mark_tour_done()
        else:
            mark_seen()
        hide()
        return True
    if what == "tour":
        mark_seen()
        st.update(mode='TOUR', i=0)
        return False
    return False


class MODPRO_OT_tour(bpy.types.Operator):
    """Show the Mako tour (four cards) or what's new in this version"""
    bl_idname = "modpro.tour"
    bl_label = "Mako Tour"

    mode: EnumProperty(name="Mode", items=[('TOUR', "Tour", "The four-card tour"),
                              ('WHATS_NEW', "What's New", "What this version added")], default='TOUR')

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        self.region = region
        show(context, region, self.mode)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        return self.invoke(context, None)

    def _redraw(self):
        try:
            self.region.tag_redraw()
        except ReferenceError:
            pass

    def modal(self, context, event):
        st = _st
        if not st["on"]:
            self._redraw()
            return {'FINISHED'}
        try:
            mx, my = event.mouse_x - self.region.x, event.mouse_y - self.region.y
        except ReferenceError:
            hide()
            return {'CANCELLED'}
        t, v = event.type, event.value
        if t == 'MOUSEMOVE':
            h = next((k for k, r in st["hits"].items() if k != "card" and U.inside(r, mx, my)), None)
            if h != st.get("hover"):
                st["hover"] = h
                self._redraw()
            return {'RUNNING_MODAL'}
        if v != 'PRESS':
            return {'RUNNING_MODAL'} if t not in {'TIMER', 'INBETWEEN_MOUSEMOVE'} else {'PASS_THROUGH'}
        what = None
        if t in {'LEFTMOUSE', 'RIGHTMOUSE'}:
            card_ = (st.get("hits") or {}).get("card")
            if card_ and not U.inside(card_, mx, my):
                what = "skip"                   # a click away from the card closes it (Esc does the same)
            elif t == 'LEFTMOUSE':
                what = next((k for k, r in st["hits"].items() if k != "card" and U.inside(r, mx, my)), None)
            if what is None:
                return {'RUNNING_MODAL'}
        elif t in {'RET', 'NUMPAD_ENTER', 'RIGHT_ARROW', 'SPACE'}:
            what = "next"
        elif t == 'LEFT_ARROW':
            what = "back"
        elif t == 'ESC':
            what = "skip"
        elif t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'MIDDLEMOUSE'}:
            return {'PASS_THROUGH'}
        if what is None:
            return {'RUNNING_MODAL'}
        closed = act(what)
        self._redraw()
        return {'FINISHED'} if closed else {'RUNNING_MODAL'}


classes = (MODPRO_OT_tour,)


def _first_view():
    wm = bpy.context.window_manager
    for win in getattr(wm, "windows", ()):
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                reg = next((r for r in area.regions if r.type == 'WINDOW'), None)
                if reg is not None and reg.width > 300 and reg.height > 300:
                    return win, area, reg
    return None


def _prior_version():
    """The version in Mako's settings backup (written by every Mako since 0.37), if it is older than this one."""
    try:
        from . import support
        data = support.load_settings_file() or {}
        return data.get("updated_from") or data.get("version") or None
    except Exception:
        return None


def _auto(tries=[0]):
    """After install (or an update): the tour or What's new, once, in the first big 3D view."""
    try:
        mode = should_show(U.load(), U.version(), _prior_version())
    except Exception:
        return None
    if mode is None:
        return None
    got = _first_view()
    if got is None:
        tries[0] += 1
        return 2.0 if tries[0] < 15 else None
    win, area, reg = got
    try:
        with bpy.context.temp_override(window=win, area=area, region=reg):
            bpy.ops.modpro.tour('INVOKE_DEFAULT', mode=mode)
    except Exception as e:
        print("Mako tour:", e)
    return None


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if not bpy.app.background:
        bpy.app.timers.register(_auto, first_interval=2.5)


def unregister():
    hide()
    if bpy.app.timers.is_registered(_auto):
        bpy.app.timers.unregister(_auto)
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
