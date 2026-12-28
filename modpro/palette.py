# Mako Mesh — Command palette: every tool one keystroke away
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Command palette: every Mako tool, one keystroke away.

Alt+Space over a 3D view opens a search box laid over the viewport (Blender 5.3's default keymap leaves Alt+Space
free in the 3D View, Window and Screen keymaps: Space plays, Shift+Space is the toolbar, Ctrl+Space and
Ctrl+Alt+Space maximise the area, and Ctrl+Shift+Space is Mako's older search popup, which keeps working).

Type to filter (fuzzy: "bvl" finds Bevel, "qd" Quad Draw, "inset" Smart Inset); tools you ran recently come first.
↑ ↓ / Tab / the wheel move, Enter or a click runs, Ctrl+1…8 makes the highlighted tool favorite N (library.py's
favourites), Esc or a click outside closes.

The search itself (entries(), search()) is plain Python so it can be tested without a window."""

import time

import bpy
from bpy.props import StringProperty

from . import gxui as U

RECENT_MAX = 12
RECENT_KEY = "palette_recent"

# operator module -> the group the palette (and the manual) files it under
MODULE_GROUP = {
    "operators": "Create", "shape": "Create", "props": "Create", "nature": "Nature", "landscape": "Nature",
    "loft": "Curves", "sweep": "Curves", "pipe": "Curves", "cable": "Curves",
    "tweak": "Deform", "smooth": "Deform", "sculpt": "Sculpt", "interactive": "History",
    "hs_tools": "Cuts", "multicut": "Cuts", "instantcut": "Cuts", "panellines": "Cuts", "section": "Cuts",
    "emboss": "Cuts", "edgetools": "Cuts", "sdf": "Cuts", "smart_inset": "Smart Inset",
    "bevels": "Bevels", "vfillet": "Bevels", "crease": "Bevels",
    "measure": "Measure", "refs": "Measure",
    "retopo": "Retopo", "quaddraw": "Retopo", "topology": "Retopo", "live": "Retopo", "autosym": "Retopo",
    "sheet": "Sheet Rig", "sheet_ops": "Sheet Rig", "sheet_editor": "Sheet Rig", "sheet_draw": "Sheet Rig",
    "history": "History", "applymods": "History", "origin": "Pivot", "snapalign": "Pivot", "arrange": "Pivot", "alignment": "Align",
    "export": "Export", "validate": "Check Mesh", "library": "Library", "looks": "Library",
    "sim": "Simulation", "sim_rigid": "Simulation", "sim_fire": "Simulation", "rig": "Rig",
    "weld": "Cuts", "weldtools": "Cuts", "duplicate": "Create", "place": "Create", "uvbake": "Export",
    "sorttools": "Create", "blenddetail": "Cuts", "extras": "Create", "support": "Mako", "themes": "Display",
    "keymap_maya": "Keymaps", "marking": "Keymaps", "panel": "Panel", "pie": "Panel", "hud": "Panel",
    "palette": "Panel", "shortcuts_overlay": "Panel", "tour": "Panel", "profiles": "Panel",
    "scatter": "Scatter",
}

# words people type that the tool names don't contain (hard-surface / Maya vocabulary)
KEYWORDS = {
    "smart_inset": "inset faces offset border thickness overlap",
    "inset": "inset faces offset",
    "quad_draw": "retopology retopo topology quads draw maya",
    "instant_cut": "boolean cutter cut hole difference",
    "boolean": "cut difference union intersect",
    "bevel": "chamfer fillet round edges",
    "multicut": "knife multi cut edge loop maya",
    "sheet": "model sheet reference blueprint image front side top back orthographic",
    "export": "fbx obj glb gltf stl usd game engine",
    "validate": "check mesh clean errors non-manifold ngons poles",
    "check": "check mesh clean errors non-manifold ngons poles",
    "measure": "ruler dimension size units scale",
    "mirror": "symmetry symmetrize",
    "history": "undo steps procedural non destructive stack",
    "maya_keys": "keymap hotkeys shortcuts qwer",
    "loft": "loft surface rails",
    "retopo": "retopology remesh quads",
    "origin": "pivot center",
    "panel_line": "panel lines groove seam",
    "tour": "help welcome tutorial onboarding what's new",
    "shortcut": "keys hotkeys keymap cheat sheet help",
    "profile": "workspace preset setup team layout",
}

# helpers the panel or other tools call: not tools a person runs from a list
HIDDEN = {"modpro.sheet_add", "modpro.sheet_open", "modpro.sheet_edit", "modpro.sheet_scale", "modpro.sheet_toggle",
          "modpro.sheet_pick", "modpro.sheet_build_on", "modpro.sheet_bake_scale", "modpro.sheet_depth",
          "modpro.sheet_migrate", "modpro.sheet_remove", "modpro.sheet_real_scale", "modpro.sheet_hud_click", "modpro.panel_modal", "modpro.step_drag", "modpro.palette",
          "modpro.history_preview", "modpro.profile_pick", "modpro.reenter_tool",
          "modpro.maya_zoom", "modpro.marking_menu", "modpro.select_named", "modpro.ref_action",
          "modpro.ref_add", "modpro.ref_pick", "modpro.ref_scale",
          "modpro.shape_finalize"}      # History › Delete History / Bake up to Here does it for drawn shapes

# the tools people reach for most: a small lift when several names match equally
BOOST = {"modpro.smart_inset": 14, "modpro.quad_draw": 14, "modpro.sheet_add": 16, "modpro.instant_cut": 12,
         "modpro.check_mesh": 10, "modpro.multicut": 10, "modpro.export": 8, "modpro.variable_bevel": 6,
         "modpro.smart_retopo": 6, "modpro.sheet_edit": 6, "modpro.ruler": 4}

_ENTRIES = {"t": 0.0, "list": []}


# ---------------------------------------------------------------------------
# entries + search
# ---------------------------------------------------------------------------

def _op_info(idname):
    mod, fn = idname.split(".")
    try:
        rna = getattr(getattr(bpy.ops, mod), fn).get_rna_type()
        desc = rna.description or ""
    except (AttributeError, KeyError):
        desc = ""
    cls = getattr(bpy.types, mod.upper() + "_OT_" + fn, None)
    module = (getattr(cls, "__module__", "") or "").rsplit(".", 1)[-1]
    return desc, module


def _panel_sections(context):
    """{fav key: (tab name, tip, tile name, icon)} from the panel's tabs as the A2 grid shows them: the catalog's
    names and tips (newtools.py), each tool under the one tab it lives in (Extras included: search finds them)."""
    out = {}
    try:
        from .icons import SECTIONS
        from . import library as L
        A2 = U.A2
        for sec in SECTIONS:
            if sec == "biblioteca":
                continue
            try:
                rows = A2._tiles(context, [sec])
            except Exception:
                continue
            name = A2.CAT_NAME.get(sec) or panel_tab_name(sec)
            for _s, t, _fam in rows:
                k = L.fav_key(t["idname"], t["props"])
                out.setdefault(k, (name, t.get("tip") or t.get("desc") or "", t["text"], t.get("icon") or ""))
    except Exception as e:
        print("Mako palette:", e)
    return out


def panel_tab_name(sec):
    try:
        from . import panel
        from .icons import SECTIONS
        return panel.TAB_NAMES.get(sec, SECTIONS[sec][1].split(",")[0])
    except Exception:
        return sec


_LT = {}


def _layout_tab(idname, props):
    """(tab name, catalog name, tip) of a tool the catalog places in a tab (newtools.LAYOUT), else None."""
    pr = ",".join(f"{k}={v}" for k, v in sorted((props or {}).items()))
    k = (idname, pr)
    if k in _LT:
        return _LT[k]
    got = None
    try:
        from . import newtools as NT
        keys = ([f"{idname}|{pr}"] if pr else []) + [idname]
        for sec, fams in NT.LAYOUT.items():
            for _fam, ks in fams:
                if any(x in ks for x in keys):
                    hit = next(x for x in keys if x in ks)
                    nm, tip = NT.TIPS.get(hit, (None, None))
                    got = (U.A2.CAT_NAME.get(sec) or panel_tab_name(sec), nm, tip)
                    break
            if got:
                break
        if got and not got[1]:
            got = None
    except Exception:
        got = None
    _LT[k] = got
    return got


def synonyms(idname):
    """Purpose words and other apps' terms for a tool (newtools.SYNONYMS): search only, never shown."""
    try:
        from . import newtools as NT
        return getattr(NT, "SYNONYMS", {}).get(idname, "")
    except Exception:
        return ""


def entries(context=None, refresh=False):
    """[dict(key, label, section, icon, idname, props, desc, words)] for every tool the palette can run."""
    now = time.time()
    if _ENTRIES["list"] and not refresh and now - _ENTRIES["t"] < 30.0:
        return _ENTRIES["list"]
    from . import library as L
    context = context or bpy.context
    tiles = _panel_sections(context)
    out = []
    reg = L._reg()
    hidden_keys = getattr(L, "SEARCH_HIDDEN", set())     # keys kept so saved favorites still resolve
    for key, label, sec, ic, idname, props in reg:
        if idname in HIDDEN or key in hidden_keys:
            continue
        desc, module = _op_info(idname)
        t = tiles.get(key)
        section = sec
        if t is not None:
            section = t[0]
            desc = t[1] or desc
            label = t[2] or label               # the name the panel shows
            ic = ic if ic and ic != "search" else t[3]
        elif _layout_tab(idname, props):        # not on screen now (another mode): the tab the catalog files it in
            section, label, d_ = _layout_tab(idname, props)
            desc = d_ or desc
        elif sec in ("Mako", "Edit"):
            section = MODULE_GROUP.get(module, "Mako" if sec == "Mako" else sec)
        fn = idname.split(".")[-1]
        extra = " ".join(v for k, v in KEYWORDS.items() if k in fn or k in label.lower().replace(" ", "_"))
        words = " ".join((label, section, desc, fn.replace("_", " "), module.replace("_", " "), extra,
                          synonyms(idname))).lower()
        out.append(dict(key=key, label=label, section=section, icon=ic, idname=idname, props=props, desc=desc,
                        words=words))
    _ENTRIES.update(t=now, list=out)
    return out


def _initials(label):
    return "".join(w[0] for w in label.replace("-", " ").replace("·", " ").split() if w).lower()


def _subseq(q, s):
    """Fuzzy: every char of q in order in s. Returns a score (fewer gaps, earlier start = higher) or None."""
    pos, last, gaps, first = 0, -1, 0, None
    for ch in q:
        i = s.find(ch, pos)
        if i < 0:
            return None
        if first is None:
            first = i
        if last >= 0 and i > last + 1:
            gaps += i - last - 1
        last, pos = i, i + 1
    return max(1.0, 40.0 - 2.0 * gaps - 0.5 * first)


def score_token(tok, e):
    lab = e["label"].lower()
    if lab == tok:
        return 140.0
    if lab.startswith(tok):
        return 100.0 + 10.0 * len(tok) / max(len(lab), 1)
    words = lab.replace("-", " ").replace(":", " ").replace("(", " ").split()
    if any(w.startswith(tok) for w in words):
        return 90.0
    if len(tok) >= 2 and _initials(e["label"]).startswith(tok):
        return 75.0
    if tok in lab:
        return 60.0
    if e["section"].lower().startswith(tok):
        return 35.0
    if len(tok) >= 3 and tok in e["words"]:
        return 25.0
    f = _subseq(tok, lab) if len(tok) >= 2 else None
    if f is not None:
        return f
    return None


def search(query, items=None, recent=None, favs=None, limit=None):
    """The ranked list for a query. Empty query: recent first, then favourites, then everything by group."""
    items = entries() if items is None else items
    recent = list(recent if recent is not None else recent_keys())
    favs = list(favs if favs is not None else fav_keys())
    rrank = {k: i for i, k in enumerate(recent)}
    q = " ".join(query.lower().split())
    if not q:
        rec = [e for k in recent for e in items if e["key"] == k]
        fv = [e for k in favs for e in items if e["key"] == k and k not in rrank]
        seen = {e["key"] for e in rec + fv}
        rest = sorted((e for e in items if e["key"] not in seen), key=lambda e: (_sec_rank(e["section"]), e["section"], e["label"]))
        out = rec + fv + rest
        return out[:limit] if limit else out
    toks = q.split()
    scored = []
    for e in items:
        tot = 0.0
        for t in toks:
            sc = score_token(t, e)
            if sc is None:
                tot = None
                break
            tot += sc
        if tot is None:
            continue
        if e["key"] in rrank:
            tot += 30.0 - 2.0 * rrank[e["key"]]
        if e["key"] in favs:
            tot += 8.0
        tot += BOOST.get(e["idname"], 0) if not e["props"] else 0
        if e["section"].startswith("Library"):
            tot -= 12.0                    # 30 materials named like tools mustn't crowd the tools out
        tot -= 0.05 * len(e["label"])
        scored.append((-tot, e["label"], e))
    scored.sort(key=lambda t: (t[0], t[1]))
    out = [t[2] for t in scored]
    return out[:limit] if limit else out


# ---------------------------------------------------------------------------
# recent + favourites
# ---------------------------------------------------------------------------

def recent_keys():
    r = U.get(RECENT_KEY, [])
    return [k for k in r if isinstance(k, str)][:RECENT_MAX]


def note_recent(key):
    r = [k for k in recent_keys() if k != key]
    r.insert(0, key)
    U.put(RECENT_KEY, r[:RECENT_MAX])


def fav_keys(context=None):
    try:
        from . import library as L
        return [e[0] if e is not None else None for e in L.favourites(context or bpy.context)]   # by slot
    except Exception:
        return []


def assign_favourite(context, e, n):
    """Makes e favourite n (1..8): the slot is taken (or the tool moves there)."""
    from . import library as L
    return L.add_favourite(context, e["idname"], e["props"], e["label"], e["icon"] or "", e["section"], index=n - 1)


def run(context, e, area=None, region=None):
    from . import library as L
    note_recent(e["key"])
    entry = (e["key"], e["label"], e["section"], e["icon"], e["idname"], e["props"])
    try:
        if area is not None and region is not None:
            with context.temp_override(area=area, region=region):
                return L.run_entry(entry)
        return L.run_entry(entry)
    except Exception as ex:          # a stale area: run where we are
        return str(ex).splitlines()[-1] if str(ex) else "could not run"


# ---------------------------------------------------------------------------
# the overlay
# ---------------------------------------------------------------------------

ROWS = 8
W_ = 520
INPUT_H = 44
ROW_H = 36
FOOT_H = 52

_st = {"on": False, "region": None, "query": "", "sel": 0, "top": 0, "list": [], "hits": {}, "hover": None,
       "msg": ("", 0.0), "t0": 0.0}
_handle = [None]


def _card_h(s, n_rows):
    return U.S(INPUT_H, s) + max(1, n_rows) * U.S(ROW_H, s) + U.S(FOOT_H, s) + U.S(8, s)


def fit(region, s, n):
    """(scale, rows) that keep the whole card inside the view: fewer rows first (never under 3), then a smaller
    scale (never under 60 % of the UI scale)."""
    s2 = s
    need_w = U.S(W_ + 32, s)
    if region.width < need_w:
        s2 = max(s * 0.6, s * region.width / need_w)
    rows = max(1, n)
    room = region.height - 2 * U.S(8, s2)
    while rows > 3 and _card_h(s2, rows) > room:
        rows -= 1
    while _card_h(s2, rows) > region.height - 2 * U.S(8, s2) and s2 > s * 0.6:
        s2 = max(s * 0.6, s2 * 0.92)
    return s2, rows


def layout(region, s, n_rows):
    w = min(U.S(W_, s), region.width - U.S(16, s))
    h = _card_h(s, n_rows)
    x = (region.width - w) // 2
    top = region.height - max(U.S(56, s), int(region.height * 0.16))
    y = max(U.S(8, s), top - h)
    if y + h > region.height - U.S(8, s):           # a short view: the card moves down to stay whole
        y = max(U.S(4, s), region.height - U.S(8, s) - h)
    return x, y, w, h


def _draw():
    st = _st
    if not st["on"]:
        return
    region = bpy.context.region
    if region is None or region.as_pointer() != st["region"]:
        return
    try:
        draw_overlay(region, U.scale())
    except Exception as e:
        print("Mako palette draw:", e)


def draw_overlay(region, s):
    st = _st
    U.tone()
    hits = st["hits"] = {}
    lst = st["list"]
    s, vis = fit(region, s, ROWS)
    st["vis"] = vis                                 # rows shown (the keys page by these)
    n_rows = min(vis, max(len(lst), 1))
    x, y, w, h = layout(region, s, n_rows)
    hits["card"] = (x, y, w, h)
    U.scrim(region, 0.28)
    U.panel_card(x, y, w, h, s)
    pad = U.S(12, s)
    # input
    ih = U.S(INPUT_H, s)
    iy = y + h - ih
    fs = U.S(U.FS_LG, s)
    U.icon("Search", x + pad + U.S(8, s), iy + ih / 2, U.S(16, s), U.hx(U.BRAND))
    tx = x + pad + U.S(24, s)
    if st["query"]:
        tw_ = U.text(tx, U.base(iy, ih, fs), U.cut(st["query"], fs, w - 2 * pad - U.S(120, s)), fs, U.col("txt"))
    else:
        U.text(tx, U.base(iy, ih, fs), "Search Mako tools…", fs, U.col("muted"))
        tw_ = 0
    if int(time.time() * 2) % 2 == 0 or not st["query"]:             # caret
        U.rr(tx + tw_ + 1, iy + U.S(13, s), max(1, U.S(1.5, s)), ih - U.S(26, s), 0, U.hx(U.BRAND))
    cnt = f"{len(lst)} tool{'s' if len(lst) != 1 else ''}"
    U.text(x + w - pad, U.base(iy, ih, U.S(U.FS_SM, s)), cnt, U.S(U.FS_SM, s), U.col("muted"), 'R')
    U.rr(x + 1, iy, w - 2, 1, 0, U.col("border"))
    # rows
    rh = U.S(ROW_H, s)
    favs = fav_keys()
    rec = set(recent_keys())
    ry = iy - U.S(4, s)
    if not lst:
        U.text(x + w / 2, U.base(ry - rh, rh, U.S(U.FS_MD, s)), f"No tool matches “{st['query']}”",
               U.S(U.FS_MD, s), U.col("muted"), 'C')
    if st["sel"] >= st["top"] + vis:
        st["top"] = max(0, st["sel"] - vis + 1)
    for i in range(st["top"], min(len(lst), st["top"] + vis)):
        e = lst[i]
        ry -= rh
        sel = i == st["sel"]
        hits[("row", i)] = (x + U.S(4, s), ry, w - U.S(8, s), rh)
        if sel:
            U.card(x + U.S(6, s), ry + 1, w - U.S(12, s), rh - 2, U.S(U.R_LG, s), U.col("hover"), U.col("hover_line"))
            U.rr(x + U.S(6, s), ry + U.S(9, s), U.S(2, s), rh - U.S(18, s), 0, U.hx(U.BRAND))
        elif st["hover"] == i:
            U.rr(x + U.S(6, s), ry + 1, w - U.S(12, s), rh - 2, U.S(U.R_LG, s), U.col("btn"))
        sec_hex = _sec_hex(e["section"])
        bx = x + pad + U.S(2, s)
        cs = U.S(24, s)
        U.rr(bx, ry + (rh - cs) // 2, cs, cs, U.S(U.R_MD, s), U.col("btn"))
        _entry_icon(e, bx + cs / 2, ry + rh / 2, U.S(16, s), U.hx(sec_hex))
        lf = U.S(U.FS_MD, s)
        lx = bx + cs + U.S(10, s)
        right = x + w - pad
        # right side: favourite slot / recent mark + group
        badge = None
        if e["key"] in favs:
            badge = str(favs.index(e["key"]) + 1)
        gw = 0
        if badge:
            gw = U.keycap(right - U.S(18, s), ry + (rh - U.S(18, s)) // 2, badge, s, hi=sel) + U.S(6, s)
        gtxt = e["section"]
        gf = U.S(U.FS_SM, s)
        U.text(right - gw, U.base(ry, rh, gf), gtxt, gf, U.hx(sec_hex, 0.9) if sel else U.col("muted"), 'R')
        room = right - gw - U.tw(gtxt, gf) - U.S(16, s) - lx
        U.text(lx, U.base(ry, rh, lf), U.cut(e["label"], lf, room), lf, U.col("txt") if sel else U.col("label"))
        if e["key"] in rec and not st["query"] and not badge:
            U.rr(lx - U.S(6, s), ry + rh // 2 - 1, U.S(3, s), U.S(3, s), 1, U.hx(U.BRAND, 0.8))
    # scrollbar
    if len(lst) > vis:
        track_h = vis * rh
        ty0 = iy - U.S(4, s) - track_h
        th = max(U.S(16, s), int(track_h * vis / len(lst)))
        tyy = ty0 + int((track_h - th) * (1 - st["top"] / max(1, len(lst) - vis)))
        U.rr(x + w - U.S(5, s), tyy, U.S(3, s), th, 1, U.col("hover_line"))
    # footer: the selected tool's description + keys
    fy = y + U.S(4, s)
    fh = U.S(FOOT_H, s)
    U.rr(x + 1, fy + fh, w - 2, 1, 0, U.col("border"))
    msg, mt = st["msg"]
    df = U.S(U.FS_SM, s)
    if msg and time.time() - mt < 2.0:
        U.text(x + pad, fy + fh - U.S(18, s), msg, df, U.hx(U.BRAND2))
    elif lst and 0 <= st["sel"] < len(lst):
        d = (lst[st["sel"]]["desc"] or "").split("\n")[0]
        U.text(x + pad, fy + fh - U.S(18, s), U.cut(d or lst[st["sel"]]["label"], df, w - 2 * pad), df,
               U.col("label"))
    kx = x + pad
    ky = fy + U.S(6, s)
    kh = U.S(16, s)
    for combo, what in (("↑ ↓", "move"), ("Enter", "run"), ("Ctrl+1–8", "favorite"), ("Esc", "close")):
        if kx + U.keycaps_width(combo, s, kh) + U.tw(what, U.S(U.FS_XS, s)) + U.S(2, s) > x + w - pad:
            break                                   # a narrow card: the hints that fit, whole
        kx += U.draw_keycaps(kx, ky, combo, s, h=kh)
        kx += U.text(kx + U.S(2, s), U.base(ky, kh, U.S(U.FS_XS, s)), what, U.S(U.FS_XS, s), U.col("muted")) + U.S(14, s)


def _sec_hex(section):
    t = section.split("·")[0].strip().lower()
    for key, sec, name in U.A2.CATS:
        if t == name.lower():
            return U.A2.sec_hex(sec)
    other = {"retopo": "retopo", "sheet rig": "medida", "measure": "medida", "history": None, "pivot": None,
             "smart inset": "editar", "bevels": "acabamento", "cuts": "cortes", "export": "acabamento", "check mesh": None,
             "library": "biblioteca", "edit": "editar", "keymaps": None, "panel": None}
    sec = other.get(t, "")
    if sec:
        try:
            return U.A2.sec_hex(sec)
        except Exception:
            pass
    return U.BRAND


SECTION_ICON = {"Create": "create", "Curves": "curves", "Deform": "deform", "Cuts": "cuts", "Measure": "measure",
                "Retopo": "retopo", "History": "History", "Pivot": "Origin", "Sheet Rig": "Scale Ref",
                "Bevels": "Bevel", "Smart Inset": "Inset", "Check Mesh": "cleanup", "Export": "export_fbx",
                "Panel": "Settings", "Keymaps": "shortcuts", "Library": "sec_biblioteca",
                "Library · Materials": "sec_biblioteca", "Finish": "sec_acabamento",
                "Edit": "sec_editar", "Sculpt": "sec_sculpt", "Simulation": "sec_sim", "Rig": "sec_rig",
                "Nature": "sec_natureza", "Display": "sec_visual", "Origin": "Origin", "Symmetry": "Mirror X",
                "Scatter": "sec_espalhar",
                "Mako": "logo_fin"}
SECTION_ORDER = ("Create", "Curves", "Deform", "Cuts", "Smart Inset", "Bevels", "Measure", "Sheet Rig", "Retopo",
                 "History", "Pivot", "Scatter", "Edit", "Finish", "Check Mesh", "Export", "Library", "Panel", "Keymaps")


def _sec_rank(section):
    t = section.split("·")[0].strip()
    return SECTION_ORDER.index(t) if t in SECTION_ORDER else len(SECTION_ORDER)


def _entry_icon(e, cx, cy, size, c):
    """The tool's own glyph when it has one, else its group's — never the generic magnifier."""
    from . import vicons as VI
    ic = e["icon"] if e["icon"] not in ("search", "") else None
    name = VI.for_tile(ic, e["label"]) if ic or e["label"] else None
    if not name or (name == "Search" and "search" not in e["label"].lower()):
        name = SECTION_ICON.get(e["section"]) or SECTION_ICON.get(e["section"].split("·")[0].strip())
    if name and VI.has(name) and U.icon(name, cx, cy, size, c):
        return
    if ic:
        try:
            if U.P().image(ic, int(cx - size / 2), int(cy - size / 2), size, size, 1.0):
                return
        except Exception:
            pass
    U.rr(cx - 3, cy - 3, 6, 6, 3, c)


def refilter():
    st = _st
    st["list"] = search(st["query"])
    st["sel"] = 0 if st["list"] else -1
    st["top"] = 0


def _move(d):
    st = _st
    n = len(st["list"])
    if not n:
        return
    st["sel"] = (st["sel"] + d) % n
    if st["sel"] < st["top"]:
        st["top"] = st["sel"]
    elif st["sel"] >= st["top"] + st.get("vis", ROWS):
        st["top"] = st["sel"] - st.get("vis", ROWS) + 1


def open_overlay(context, region):
    st = _st
    try:                                     # one layer at a time: the panel's drawers / cards close
        from . import panel as _P
        _P.close_overlays()
    except Exception:
        pass
    st.update(on=True, region=region.as_pointer(), query="", sel=0, top=0, hover=None, msg=("", 0.0),
              t0=time.time())
    entries(context, refresh=True)
    refilter()
    if _handle[0] is None:
        _handle[0] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_PIXEL')


def close_overlay():
    _st["on"] = False
    if _handle[0] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_handle[0], 'WINDOW')
        except (ValueError, RuntimeError):
            pass
        _handle[0] = None


DIGITS = {'ONE': 1, 'TWO': 2, 'THREE': 3, 'FOUR': 4, 'FIVE': 5, 'SIX': 6, 'SEVEN': 7, 'EIGHT': 8,
          'NUMPAD_1': 1, 'NUMPAD_2': 2, 'NUMPAD_3': 3, 'NUMPAD_4': 4, 'NUMPAD_5': 5, 'NUMPAD_6': 6,
          'NUMPAD_7': 7, 'NUMPAD_8': 8}


def handle_key(context, ev_type, value, unicode="", ctrl=False, shift=False):
    """Keyboard for the open palette. Returns 'RUN', 'CLOSE' or None (stay open). Split out for the tests."""
    st = _st
    if value != 'PRESS':
        return None
    if ev_type == 'ESC':
        return 'CLOSE'
    if ev_type in {'RET', 'NUMPAD_ENTER'}:
        return 'RUN' if st["list"] else None
    if ev_type in {'UP_ARROW'} or (ev_type == 'TAB' and shift):
        _move(-1)
        return None
    if ev_type in {'DOWN_ARROW', 'TAB'}:
        _move(1)
        return None
    if ev_type in {'PAGE_DOWN'}:
        _move(ROWS)
        return None
    if ev_type in {'PAGE_UP'}:
        _move(-ROWS)
        return None
    if ctrl and ev_type in DIGITS:
        if 0 <= st["sel"] < len(st["list"]):
            msg = assign_favourite(context, st["list"][st["sel"]], DIGITS[ev_type])
            st["msg"] = (msg, time.time())
        return None
    if ev_type == 'BACK_SPACE':
        if ctrl:
            q = st["query"].rstrip()
            st["query"] = q[:q.rfind(" ") + 1] if " " in q else ""
        else:
            st["query"] = st["query"][:-1]
        refilter()
        return None
    if unicode and unicode.isprintable() and not ctrl:
        st["query"] += unicode
        refilter()
    return None


class MODPRO_OT_palette(bpy.types.Operator):
    """Search every Mako tool and run it (Alt+Space over the 3D view). Ctrl+1-8 in the list makes the tool a
favorite"""
    bl_idname = "modpro.palette"
    bl_label = "Mako Command Palette"
    bl_options = {'INTERNAL'}

    query: StringProperty(default="", options={'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        region = context.region
        if region is None or region.type != 'WINDOW':
            region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        self.area, self.region = context.area, region
        open_overlay(context, region)
        if self.query:
            _st["query"] = self.query
            refilter()
        context.window_manager.modal_handler_add(self)
        self.timer = context.window_manager.event_timer_add(0.5, window=context.window)   # caret blink
        region.tag_redraw()
        return {'RUNNING_MODAL'}

    def _end(self, context):
        close_overlay()
        try:
            context.window_manager.event_timer_remove(self.timer)
        except Exception:
            pass
        try:
            self.region.tag_redraw()
        except ReferenceError:
            pass

    def modal(self, context, event):
        st = _st
        try:
            self.region.tag_redraw()
        except ReferenceError:
            self._end(context)
            return {'CANCELLED'}
        if not st["on"]:
            self._end(context)
            return {'CANCELLED'}
        t = event.type
        mx, my = event.mouse_x - self.region.x, event.mouse_y - self.region.y
        if t == 'TIMER':
            return {'RUNNING_MODAL'}
        if t == 'MOUSEMOVE':
            st["hover"] = next((k[1] for k, r in st["hits"].items() if isinstance(k, tuple) and U.inside(r, mx, my)),
                               None)
            return {'RUNNING_MODAL'}
        if t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            _move(-1 if t == 'WHEELUPMOUSE' else 1)
            return {'RUNNING_MODAL'}
        if t in {'LEFTMOUSE', 'RIGHTMOUSE'} and event.value == 'PRESS':
            if t == 'RIGHTMOUSE' or not U.inside(st["hits"].get("card"), mx, my):
                self._end(context)
                return {'CANCELLED'}
            hit = next((k[1] for k, r in st["hits"].items() if isinstance(k, tuple) and U.inside(r, mx, my)), None)
            if hit is not None:
                st["sel"] = hit
                return self._run(context)
            return {'RUNNING_MODAL'}
        if t in {'MIDDLEMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'RUNNING_MODAL'}
        r = handle_key(context, t, event.value, event.unicode, event.ctrl or event.oskey, event.shift)
        if r == 'CLOSE':
            self._end(context)
            return {'CANCELLED'}
        if r == 'RUN':
            return self._run(context)
        return {'RUNNING_MODAL'}

    def _run(self, context):
        st = _st
        e = st["list"][st["sel"]] if 0 <= st["sel"] < len(st["list"]) else None
        self._end(context)
        if e is None:
            return {'CANCELLED'}
        res = run(context, e, self.area, self.region)
        if isinstance(res, str):
            self.report({'WARNING'}, f"{e['label']}: {res}")
        return {'FINISHED'}


classes = (MODPRO_OT_palette,)
_keymaps = []
KEY = ('SPACE', dict(alt=True))


def register():
    for c in classes:
        bpy.utils.register_class(c)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is not None:
        km = kc.keymaps.new(name="3D View", space_type='VIEW_3D')
        _keymaps.append((km, km.keymap_items.new(MODPRO_OT_palette.bl_idname, KEY[0], 'PRESS', **KEY[1])))


def unregister():
    close_overlay()
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _keymaps.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
