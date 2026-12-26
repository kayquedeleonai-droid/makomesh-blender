"""Shortcut sheet: hold ? (Shift+/) or F1 over a 3D view to see every Mako key on one clean sheet laid over the
viewport, grouped (Panel & favorites, Modeling, Quad Draw, Sheet Rig, In-tool keys, Maya keys), with the keys of the
mode you are in highlighted. Release to hide; a quick tap pins it (any key or click closes it).

The keys come from what Mako actually registered where that is known (the favourite-key mode, Maya keys on or off,
History keys, smooth-preview style), so the sheet never lists a key that isn't live: keys that are off are shown
dimmed with where to turn them on.

Why these keys: Shift+/ is free in Blender 5.3's 3D View (/ alone is Local View, Alt+/ removes from Local View).
F1 is Blender's "manual for the button under the mouse" in the Window keymap; over the viewport (no button) it did
nothing, and the 3D View keymap is asked first, so F1 over the viewport shows this sheet and F1 over any button
still opens the manual."""

import time

import bpy

from . import gxui as U


def _prefs():
    try:
        return bpy.context.preferences.addons[__package__].preferences
    except (KeyError, AttributeError):
        return None


def _maya_on():
    try:
        from . import keymap_maya
        return keymap_maya.is_active()
    except Exception:
        return False


def _mode(context):
    m = getattr(context, "mode", "OBJECT") or "OBJECT"
    return 'EDIT' if m.startswith('EDIT') else 'OBJECT'


def _sheet_editor_on():
    try:
        from . import sheet_editor
        return sheet_editor.active_area[0] is not None
    except Exception:
        return False


def _has_sheet(context):
    try:
        from . import sheet
        return bool(sheet.has_sheet(context.scene))
    except Exception:
        return False


def build_sections(context):
    """[dict(key, title, icon, items=[(combo, label, hi, off)], note, focus)] — what the sheet shows, in order.
    hi: the key works in the current mode. off: the key exists but is turned off (dimmed)."""
    p = _prefs()
    mode = _mode(context)
    maya = _maya_on()
    edit_ = mode == 'EDIT'
    get = (lambda n, d: getattr(p, n, d)) if p is not None else (lambda n, d: d)

    fav_mode = get("fav_keys", 'VIEWPORT')
    fav_combo = {"VIEWPORT": "1–8", "ALT": "Alt+1–8", "PANEL": "1–8"}.get(fav_mode, "1–8")
    fav_label = {"VIEWPORT": "Run favorite 1–8 (over any 3D view)",
                 "ALT": "Run favorite 1–8",
                 "PANEL": "Run favorite 1–8 (mouse over the panel)"}.get(fav_mode, "Run favorite")
    if fav_mode == 'VIEWPORT' and edit_ and not get("fav_take_123", False):
        fav_label = "Favorites 4–8 (1/2/3 stay vertex / edge / face)"
    tools_mod = get("tools_modifier", 'SHIFT')
    rmb = get("rmb_menu", True)
    out = []

    out.append(dict(key="panel", title="Panel & favorites", icon="Settings", focus=True, note="", items=[
        ("Alt+Space", "Command palette: search and run any tool", True, False),
        (fav_combo, fav_label, True, False),
        ("Ctrl+1–8", "In the palette: make the tool favorite N", True, False),
        ("Ctrl+Shift+Space", "Search popup (classic)", True, False),
        ("Ctrl+Shift+Alt+Space", "Show / hide the Mako panel", True, False),
        ("Shift+Alt+A", "Mako pie menu", True, False),
        ("Shift+Q", "Smart Menu: the first items follow the selection", True, False),
        ("RMB", "Marking menu: modes", True, not rmb),
        (("Shift+RMB" if tools_mod == 'SHIFT' else "Alt+RMB"), "Marking menu: tools", True, not rmb),
        ("Ctrl+Wheel", "Over the panel: darker / lighter", True, False),
        ("? / F1", "Hold: this sheet · tap: pin it", True, False),
    ]))

    hist = get("history_keys", True)
    smooth = get("smooth_keys", 'ALT')
    sm_combo = {"ALT": "Alt+1 / 2 / 3", "MAYA": "1 / 2 / 3"}.get(smooth, "Alt+1 / 2 / 3")
    out.append(dict(key="model", title="Modeling", icon="Cube", focus=True, note="", items=[
        (("Ctrl+E" if maya else "E"), "Extrude as a History step", edit_, not hist),
        ("I", "Smart Inset as a History step", edit_, not hist),
        ("Ctrl+B", "Bevel as a History step", edit_, not hist),
        (sm_combo, "Smooth Preview: Cage / Cage + Smooth / Smooth", True, smooth == 'OFF'),
        ("PgUp / PgDn", "Smooth preview: more / fewer levels", True, smooth == 'OFF'),
        ("Y", "Back into the last drawing tool", True, not get("maya_nav", False)),
        ("H", "Hide / show the History balloons", True, not get("balloon_h", False)),
    ]))

    out.append(dict(key="quad", title="Quad Draw (while drawing)", icon="Quad Draw", focus=edit_, note="", items=[
        ("LMB", "Place a dot · drag a vertex", edit_, False),
        ("Shift+LMB", "Fill a quad", edit_, False),
        ("Shift+Drag", "Relax under the brush (M: mode)", edit_, False),
        ("Ctrl+LMB", "Insert an edge loop", edit_, False),
        ("Tab+Drag", "Draw a strip of quads", edit_, False),
        ("Ctrl+Shift+LMB", "Delete", edit_, False),
        ("Ctrl+Shift+MMB", "Slide an edge loop", edit_, False),
        ("X / Shift+X", "Symmetry · its axis", edit_, False),
        ("F", "Patch a hole (Wheel turns the grid)", edit_, False),
        ("C", "Contours: rings around a limb", edit_, False),
        ("[ / ]", "Brush size", edit_, False),
        ("R R", "Relax everything", edit_, False),
        ("P / D", "Live surface ↔ plane · depth lock", edit_, False),
        ("Enter / Esc", "Finish", edit_, False),
    ]))

    sheet_on = _has_sheet(context) or _sheet_editor_on()
    ed = _sheet_editor_on()
    out.append(dict(key="sheet", title="Sheet Rig", icon="Scale Ref", focus=sheet_on, note="", items=[
        ("'", "Hide / show the sheet in this view", sheet_on, False),
        ("Shift+'", "Depth: behind / depth / over", sheet_on, False),
        ("Ctrl+'", "Split editor: corners, views, lines", sheet_on, False),
        ("Tab", "Editor: next view", ed, False),
        ("F / X", "Editor: flip · remove view", ed, False),
        ("Wheel / MMB", "Editor: zoom · pan", ed, False),
        ("M / C", "Scaling: mode · pivot", sheet_on, False),
        ("Enter / Esc", "Apply · cancel", sheet_on, False),
    ]))

    out.append(dict(key="tools", title="Inside tools", icon="Inset", focus=edit_, note="", items=[
        ("B / I", "Smart Inset: region ↔ individual (Spread is the default)", edit_, False),
        ("O / E / C", "Smart Inset: outset · even · collapse / clamp", edit_, False),
        ("Ctrl / Shift", "Smart Inset: depth · precise", edit_, False),
        ("R / C / F", "Instant Cut: rectangle · circle · freehand", True, False),
        ("Ctrl", "Instant Cut: square / round", True, False),
        ("Ctrl+LMB", "Multi-Cut: a whole edge loop", edit_, False),
        ("Wheel / C", "Edge Cutter: segments · round / chamfer", edit_, False),
        ("O / X / M", "Draw Shape: curve · cut · mirror", True, False),
    ]))

    out.append(dict(key="maya", title="Maya keys", icon="Settings", focus=maya,
                    note="" if maya else "off · Preferences › Keys", items=[
        ("Q / W / E / R", "Select · move · rotate · scale", maya, not maya),
        ("1 / 2 / 3", "Smooth Preview: Cage / Cage + Smooth / Smooth", maya, not maya),
        ("Alt+LMB", "Orbit", maya, not (maya or get("maya_nav", False))),
        ("Alt+MMB", "Pan", maya, not (maya or get("maya_nav", False))),
        ("Alt+RMB", "Zoom", maya, not (maya or get("maya_nav", False))),
        ("F / A", "Frame selected · frame all", maya, not (maya or get("maya_frame", False))),
    ]))
    return out


# ---------------------------------------------------------------------------
# drawing
# ---------------------------------------------------------------------------

COL_W = 330
ROW = 24
HEAD = 30
GAP = 16

_st = {"on": False, "region": None, "pinned": False, "t0": 0.0, "secs": [], "mode": 'OBJECT', "scroll": 0}
_handle = [None]


def _measure(secs, s):
    return [U.S(HEAD, s) + len(sec["items"]) * U.S(ROW, s) + U.S(10, s) for sec in secs]


def _columns(secs, n, s):
    """Masonry: each section into the shortest column so far. [[sec index]]"""
    hs = _measure(secs, s)
    cols, heights = [[] for _ in range(n)], [0] * n
    for i, h in enumerate(hs):
        j = heights.index(min(heights))
        cols[j].append(i)
        heights[j] += h + U.S(GAP, s)
    return cols, max(heights) if heights else 0


MIN_SCALE = 0.85          # never smaller than this (9 px text stays readable)


def _try_fit(region, secs, s0):
    s = s0
    # a view too narrow for one column at this scale: a smaller scale (never under 1.0: 10 px text stays)
    s_w = (region.width - 2 * U.S(8, s0)) / (COL_W + 48)
    if s_w < s:
        s = max(min(1.0, s0), s_w)
    while True:
        pad = U.S(24, s)
        n = max(1, min(3, (region.width - 2 * U.S(24, s0) - 2 * pad + U.S(GAP, s)) // (U.S(COL_W, s) + U.S(GAP, s))))
        _cols, ch = _columns(secs, n, s)
        h = U.S(64, s) + ch + U.S(36, s)
        w = n * U.S(COL_W, s) + (n - 1) * U.S(GAP, s) + 2 * pad
        if h <= region.height - 2 * U.S(16, s0) and w <= region.width:
            x = (region.width - w) // 2
            y = max(U.S(16, s0), (region.height - h) // 2)
            return s, n, (x, y, w, h)
        lo = min(s0 * MIN_SCALE, s)
        if s <= lo + 1e-6:
            return None
        s = max(lo, s * 0.94)


def fit(region, secs, s0):
    """(scale, n columns, card rect, sections shown). Smaller first (down to 85 %), then the groups that don't
    matter in this mode are left out (the footer says how many)."""
    order = sorted(range(len(secs)), key=lambda i: (bool(secs[i].get("focus")), -i))   # least relevant first
    shown = list(range(len(secs)))
    dropped = []
    for drop in [None] + order:
        if drop is not None:
            if len(shown) <= 1:
                break
            shown.remove(drop)
            dropped.append(drop)
        if _try_fit(region, [secs[i] for i in shown], s0) is not None:
            for back in reversed(dropped):          # put back whatever still fits, most relevant first
                trial = sorted(shown + [back])
                if _try_fit(region, [secs[i] for i in trial], s0) is not None:
                    shown = trial
            sub = [secs[i] for i in shown]
            return _try_fit(region, sub, s0) + (sub,)
    # not even the most relevant group fits: it keeps the rows that fit (the footer says the view is too small)
    sec = dict(secs[shown[-1]] if shown else secs[0])
    items = list(sec.get("items", []))
    while len(items) > 1:
        sec["items"] = items
        r = _try_fit(region, [sec], s0)
        if r is not None:
            return r + ([sec],)
        items = items[:-1]
    sec["items"] = items
    s = s0 * MIN_SCALE
    return s, 1, (U.S(16, s0), U.S(16, s0), region.width - 2 * U.S(16, s0), region.height - 2 * U.S(16, s0)), [sec]


def _draw():
    st = _st
    if not st["on"]:
        return
    region = bpy.context.region
    if region is None or region.as_pointer() != st["region"]:
        return
    try:
        draw_sheet(region, U.scale(), st["secs"], st["mode"])
    except Exception as e:
        print("Mako shortcuts draw:", e)


def draw_sheet(region, s0, secs, mode):
    U.tone()
    s, n, (x, y, w, h), secs_all = fit(region, secs, s0)
    _st["rect"] = (x, y, w, h)               # a click inside the pinned sheet keeps it (modal reads this)
    hidden = len(secs) - len(secs_all)
    secs = secs_all
    U.scrim(region, 0.42)
    U.panel_card(x, y, w, h, s)
    pad = U.S(24, s)
    top = y + h
    # title
    tf = U.S(U.FS_LG, s)
    U.icon("shortcuts", x + pad + U.S(7, s), top - U.S(28, s), U.S(14, s), U.hx(U.BRAND))
    U.text(x + pad + U.S(22, s), U.base(top - U.S(40, s), U.S(24, s), tf), "Mako shortcuts", tf, U.col("txt"))
    chip = "Edit Mode" if mode == 'EDIT' else "Object Mode"
    cf = U.S(U.FS_SM, s)
    cw = int(U.tw(chip, cf)) + U.S(20, s)
    cx_ = x + pad + U.S(22, s) + int(U.tw("Mako shortcuts", tf)) + U.S(12, s)
    U.card(cx_, top - U.S(38, s), cw, U.S(20, s), U.S(10, s), U.P()._mix(U.hx(U.BRAND), U.col("panel"), 0.18),
           U.hx(U.BRAND, 0.8))
    U.text(cx_ + cw / 2, U.base(top - U.S(38, s), U.S(20, s), cf), chip, cf, U.hx("dfe8ff"), 'C')
    legend = "Bright: works now · dim: other mode · plain: off"
    if cx_ + cw + U.S(16, s) + U.tw(legend, cf) <= x + w - pad:     # (a narrow card: the legend gives way)
        U.text(x + w - pad, U.base(top - U.S(40, s), U.S(24, s), cf), legend, cf, U.col("muted"), 'R')
    U.rr(x + pad, top - U.S(52, s), w - 2 * pad, 1, 0, U.col("border"))
    # columns
    cols, _ch = _columns(secs, n, s)
    colw = U.S(COL_W, s)
    for ci, idxs in enumerate(cols):
        cx = x + pad + ci * (colw + U.S(GAP, s))
        cy = top - U.S(64, s)
        for i in idxs:
            cy = _draw_section(secs[i], cx, cy, colw, s) - U.S(GAP, s)
    # footer
    ff = U.S(U.FS_XS, s)
    msg = "Release to hide" if not _st.get("pinned") else "Pinned · Esc, any key or a click outside closes"
    if hidden:
        msg += f"  ·  {hidden} more group{'s' if hidden > 1 else ''} in a bigger view"
    msg += "  ·  the full list: docs › Keymaps"
    U.text(x + w / 2, y + U.S(12, s), U.cut(msg, ff, w - 2 * pad), ff, U.col("muted"), 'C')


def _draw_section(sec, x, top, w, s):
    """Title, then one row per key: what it does on the left, the keys right-aligned (like a menu)."""
    hf = U.S(U.FS_MD, s)
    hh = U.S(HEAD, s)
    focus = sec.get("focus")
    U.icon(sec["icon"], x + U.S(7, s), top - hh / 2, U.S(14, s), U.hx(U.BRAND) if focus else U.col("muted"))
    U.text(x + U.S(22, s), U.base(top - hh, hh, hf), sec["title"], hf, U.col("txt") if focus else U.col("label"))
    nf = U.S(U.FS_XS, s)
    if sec.get("note"):
        room = w - U.S(30, s) - U.tw(sec["title"], hf)
        U.text(x + w, U.base(top - hh, hh, nf), U.cut(sec["note"], nf, room), nf, U.col("muted"), 'R')
    U.rr(x, top - hh + U.S(2, s), w, 1, 0, U.col("border"))
    y = top - hh - U.S(4, s)
    rh = U.S(ROW, s)
    kh = U.S(18, s)
    lf = U.S(U.FS_SM, s)
    for combo, label, hi, off in sec["items"]:
        y -= rh
        ky = y + (rh - kh) // 2
        if off:
            kw = int(U.tw(combo, lf))
            U.text(x + w, U.base(ky, kh, lf), combo, lf, U.col("off"), 'R')
        else:
            kw = U.keycaps_width(combo, s, kh) - U.S(3, s)
            U.draw_keycaps(x + w - kw, ky, combo, s, dim=not hi, h=kh)
        lc = U.col("off") if off else (U.col("txt") if hi else U.col("muted"))
        U.text(x, U.base(y, rh, lf), U.cut(label, lf, w - kw - U.S(12, s)), lf, lc)
    return y - U.S(10, s)


def show(context, region, pinned=False):
    st = _st
    try:                                     # one layer at a time: the panel's drawers / cards close
        from . import panel as _P
        _P.close_overlays()
    except Exception:
        pass
    st.update(on=True, region=region.as_pointer(), pinned=pinned, t0=time.time(), secs=build_sections(context),
              mode=_mode(context))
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


TAP = 0.3       # seconds: a press shorter than this pins the sheet


class MODPRO_OT_shortcuts(bpy.types.Operator):
    """Every Mako shortcut on one sheet (hold ? or F1 over the 3D view; a quick tap pins it)"""
    bl_idname = "modpro.shortcut_sheet"
    bl_label = "Shortcut Sheet"

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D'

    def invoke(self, context, event):
        region = context.region if context.region and context.region.type == 'WINDOW' else \
            next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        self.region = region
        self.key = event.type if event.type not in {'NONE', 'LEFTMOUSE'} else None
        show(context, region, pinned=self.key is None)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _end(self):
        hide()
        try:
            self.region.tag_redraw()
        except ReferenceError:
            pass
        return {'FINISHED'}

    def modal(self, context, event):
        st = _st
        if not st["on"]:
            return self._end()
        if event.type == self.key and event.value == 'RELEASE' and not st["pinned"]:
            if time.time() - st["t0"] < TAP:
                st["pinned"] = True
                self.region.tag_redraw()
                return {'RUNNING_MODAL'}
            return self._end()
        if st["pinned"] and event.value == 'PRESS' and event.type not in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE',
                                                                           'LEFT_SHIFT', 'RIGHT_SHIFT', 'TIMER'}:
            if event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE'}:
                r = st.get("rect")
                try:
                    mx, my = event.mouse_x - self.region.x, event.mouse_y - self.region.y
                except ReferenceError:
                    return self._end()
                if r and r[0] <= mx <= r[0] + r[2] and r[1] <= my <= r[1] + r[3]:
                    return {'RUNNING_MODAL'}       # reading the sheet: a click on it keeps it
            elif event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN'}:
                return {'RUNNING_MODAL'}
            return self._end()
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER'}:
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_shortcuts,)
_keymaps = []
KEYS = (('SLASH', dict(shift=True)), ('F1', {}))


def register():
    for c in classes:
        bpy.utils.register_class(c)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is not None:
        km = kc.keymaps.new(name="3D View", space_type='VIEW_3D')
        for key, mods in KEYS:
            _keymaps.append((km, km.keymap_items.new(MODPRO_OT_shortcuts.bl_idname, key, 'PRESS', **mods)))


def unregister():
    hide()
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _keymaps.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
