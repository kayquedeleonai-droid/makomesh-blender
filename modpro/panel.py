# Mako Mesh — The Mako panel drawn in the 3D view (layout, input, floating and docked windows)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako Panel: the add-on's own panel, drawn in the 3D view exactly like the interface design
(black cards, section tabs, search, favourites 1-8, tool tiles with the icon above the name, Library).

The tools come from the Blender sidebar sections themselves: each section's draw() is run on a recording
layout, so every button that exists there shows up here as a tile (nothing to keep in sync by hand)."""

import inspect
import os
import math
import time
import types

import blf
import bpy
import gpu
from mathutils import Matrix
from gpu_extras.batch import batch_for_shader

from . import hud
from . import panel_a2 as A2
from .icons import SECTIONS

PW = 352            # panel width (design px, times the UI scale): room for the tab names
RAIL = 62           # the column of section tabs on the panel's edge (Section Tabs on the Side)
PW_RAIL = 390       # panel width with the column: the sections keep about the old width
PAD = 12

SEC_HEX = {"criar": "4fd8ff", "curvas": "2dd4bf", "origem": "94a3b8", "editar": "fbbf24", "simetria": "a78bfa",
           "cortes": "f87171", "deformar": "f472b6", "acabamento": "4ade80", "sculpt": "fb923c", "retopo": "60a5fa", "sim": "a3e635",
           "rig": "818cf8", "natureza": "d4a24c", "medida": "cbd5e1", "visual": "22d3ee", "biblioteca": "e879f9",
           "alinhar": "60a5fa",
           "espalhar": "34d9a5"}


def hexc(h, a=1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


PANEL, CARD, CARD2, LINE = hexc("0d0e10", 0.97), hexc("141518"), hexc("101114"), hexc("22252a")
TXT, MUTED, DIM, ACC = hexc("ececee"), hexc("9ea4ad"), hexc("62676f"), hexc("3b82f6")
HOVER, CARD_HI, LINE_HI, CHIP = hexc("1c1e22"), hexc("1a1c20"), hexc("3a3e45"), hexc("2a2d33")
_DEFAULT_PAL = (PANEL, CARD, CARD2, LINE, TXT, MUTED, DIM, ACC, HOVER, CARD_HI, LINE_HI, CHIP)


def set_palette(pal):
    """The panel's neutral colours follow the Mako theme (None: the original look). Section colours stay."""
    global PANEL, CARD, CARD2, LINE, TXT, MUTED, DIM, ACC, HOVER, CARD_HI, LINE_HI, CHIP
    if not pal:
        (PANEL, CARD, CARD2, LINE, TXT, MUTED, DIM, ACC, HOVER, CARD_HI, LINE_HI, CHIP) = _DEFAULT_PAL
    else:
        PANEL, CARD, CARD2 = hexc(pal["panel"], 0.97), hexc(pal["card"]), hexc(pal["bg"])
        LINE, TXT, MUTED, DIM = hexc(pal["line"]), hexc(pal["text"]), hexc(pal["muted"]), hexc(pal["dim"])
        ACC, HOVER, CARD_HI = hexc(pal["accent"]), hexc(pal["hover"]), hexc(pal["hover"])
        LINE_HI, CHIP = _mix(hexc(pal["muted"]), hexc(pal["line"]), 0.25), hexc(pal["sel"])
    invalidate()
ORANGE = hexc("f97316")
AMBER = hexc("fbbf24", 0.9)

LIB_DIR = os.path.join(os.path.dirname(__file__), "library")
ICON_DIR = os.path.join(os.path.dirname(__file__), "icons")

# what the user did with the panel (kept while Blender runs)
state = {"edge": {}, "open": set(), "active": "", "scroll": {}, "mouse": {}, "hover": None, "hover_t": 0.0,
         "toast": ("", 0.0), "chip": 'ALL', "min": False,
         "collapsed": set(),     # shown sections folded to their title
         "float": {}}            # section -> (x, top) of its floating window, in region coordinates
_layout = {}        # region pointer -> {"rect", "hits", "clip", "win"}
_draw_handle = None
_retired = False
_ticks = set()                             # pending panel timers (closures), removed on unregister
_token = None
_running = False
_running_wins = set()      # windows whose panel modal runs: one per window (modal handlers live in a window)
_start_pending = False


# ---------------------------------------------------------------------------
# textures (icons and library thumbnails)
# ---------------------------------------------------------------------------

_tex = {}
_load_pending = False


def _img_name(key):
    return ".MP " + key


def _path_of(key):
    if key.startswith("kit:"):
        from . import library
        return os.path.join(library.kit_dir(), key[4:] + ".png")
    if key.startswith(("mat_", "part_")):
        return os.path.join(LIB_DIR, key + ".png")
    if key.startswith("exp:"):
        from . import explainers as EX
        return os.path.join(EX.DIR, key[4:] + ".png")
    return os.path.join(ICON_DIR, key + ".png")


def _load_images(keys):
    """Image datablocks can't be made while drawing: a timer makes them, the next redraw uses them."""
    global _load_pending
    _load_pending = False
    for key in keys:
        name = _img_name(key)
        if bpy.data.images.get(name) is not None:
            continue
        path = _path_of(key)
        if not os.path.isfile(path):
            continue
        try:
            img = bpy.data.images.load(path)
            img.name = name
            img.alpha_mode = 'STRAIGHT'
        except RuntimeError:
            continue
    invalidate()
    hud.tag_redraw()
    return None


_wanted = set()
_preload_queue = []


def _preload_step():
    """Load the icons in the background right after start, a few per tick, so opening a section never waits
    for its pictures (before, each icon loaded the first time it was shown and appeared a frame late)."""
    if not _preload_queue:
        return None
    batch = [_preload_queue.pop() for _ in range(min(24, len(_preload_queue)))]
    try:
        _load_images(batch)
    except Exception:
        _preload_queue.clear()
        return None
    return 0.02 if _preload_queue else None


def preload_icons():
    try:
        names = [f[:-4] for f in os.listdir(ICON_DIR) if f.endswith(".png")]
    except OSError:
        return
    first = [n for n in names if n.startswith("sec_") or n == "mako_badge"]
    _preload_queue[:] = [n for n in names if n not in first] + first     # popped from the end: tabs first
    if not bpy.app.timers.is_registered(_preload_step):
        bpy.app.timers.register(_preload_step, first_interval=0.3)


def tex(key):
    img = bpy.data.images.get(_img_name(key))
    if img is None:
        global _load_pending
        _wanted.add(key)
        if not _load_pending:
            _load_pending = True
            keys = list(_wanted)
            _t = lambda: _load_images(keys)     # noqa: E731 (kept in _ticks: unregister removes it)
            _ticks.add(_t)
            bpy.app.timers.register(_t, first_interval=0.01)
        return None
    c = _tex.get(key)
    if c is not None and c[0] == img.as_pointer():
        return c[1]
    try:
        t = gpu.texture.from_image(img)
    except Exception:
        return None
    _tex[key] = (img.as_pointer(), t)
    return t


def forget_texture(key):
    _tex.pop(key, None)
    img = bpy.data.images.get(_img_name(key))
    if img is not None:
        bpy.data.images.remove(img)


# ---------------------------------------------------------------------------
# drawing primitives
# ---------------------------------------------------------------------------

_img_sh = None


def rr(x, y, w, h, r, col):
    if w > 0 and h > 0:
        hud.rrect(x, y, w, h, r, col)


def card(x, y, w, h, r, fill, border, b=1.0):
    rr(x, y, w, h, r, border)
    rr(x + b, y + b, w - 2 * b, h - 2 * b, max(r - b, 0), fill)


def _aa_shader():
    """Image shader with real antialiasing: each screen pixel averages a 4x4 grid of texture samples over its own
    footprint (premultiplied, so edges don't get dark fringes). Blender's IMAGE_COLOR takes one sample, so an icon
    drawn smaller than its PNG gets stair-stepped edges."""
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4', "ModelViewProjectionMatrix")
    info.push_constant('VEC4', "color")
    info.sampler(0, 'FLOAT_2D', "image")
    iface = gpu.types.GPUStageInterfaceInfo("mako_aa_iface")
    iface.smooth('VEC2', "uvInterp")
    info.vertex_in(0, 'VEC2', "pos")
    info.vertex_in(1, 'VEC2', "texCoord")
    info.vertex_out(iface)
    info.fragment_out(0, 'VEC4', "fragColor")
    info.vertex_source(
        "void main() { uvInterp = texCoord; gl_Position = ModelViewProjectionMatrix * vec4(pos, 0.0, 1.0); }")
    info.fragment_source("""
void main() {
    vec2 dx = dFdx(uvInterp);
    vec2 dy = dFdy(uvInterp);
    vec3 rgb = vec3(0.0);
    float a = 0.0;
    for (int i = 0; i < 4; i++) {
        for (int j = 0; j < 4; j++) {
            vec2 o = dx * ((float(i) + 0.5) / 4.0 - 0.5) + dy * ((float(j) + 0.5) / 4.0 - 0.5);
            vec4 c = texture(image, uvInterp + o);
            rgb += c.rgb * c.a;
            a += c.a;
        }
    }
    vec3 col = a > 1e-5 ? rgb / a : vec3(0.0);
    a /= 16.0;
    // thin strokes lose coverage when averaged: a gentle curve keeps them as bright as the PNG
    a = clamp(a * 1.25, 0.0, 1.0);
    fragColor = vec4(col, a) * color;
}
""")
    return gpu.shader.create_from_info(info)


def image(key, x, y, w, h, alpha=1.0, uv=(0.0, 1.0)):
    global _img_sh
    if not key:                     # a tool without an icon: the caller draws its letters instead
        return False
    t = tex(key)
    if t is None:
        return False
    if _img_sh is None:
        try:
            _img_sh = _aa_shader()
        except Exception as e:          # an old GPU backend: fall back to Blender's own (1 sample)
            print("Mako icons: antialiased shader unavailable,", e)
            _img_sh = gpu.shader.from_builtin('IMAGE_COLOR')
    gpu.state.blend_set('ALPHA')
    u0, u1 = uv
    b = batch_for_shader(_img_sh, 'TRI_FAN', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
                                              "texCoord": [(u0, 0), (u1, 0), (u1, 1), (u0, 1)]})
    _img_sh.bind()
    _img_sh.uniform_sampler("image", t)
    _img_sh.uniform_float("color", (1, 1, 1, alpha))
    b.draw(_img_sh)
    return True


_bold_fid = [None]


def bold_font():
    """blf id of the real bold face (font_bold.py: Inter SemiBold), or -1: then bold is the regular face drawn
    twice, 0.45 px apart (faux bold)."""
    if _bold_fid[0] is None:
        try:
            from . import font_bold
            _bold_fid[0] = font_bold.font_id()
        except Exception:
            _bold_fid[0] = -1
    return _bold_fid[0]


def tw(s, size, bold=False):
    f = bold_font() if bold else 0
    f = f if f >= 0 else 0
    blf.size(f, size)
    return blf.dimensions(f, s)[0]


_track_cache = {}      # (text, size, spacing, font) -> per-character x offsets and the width (positive tracking)
_fit_cache = {}        # (text, size, spacing) -> the size that sets it that much narrower in one draw


def _tracked(f, s, size, spacing):
    k = (s, size, spacing, f)
    got = _track_cache.get(k)
    if got is None:
        blf.size(f, size)
        xs, cx = [], 0.0
        for ch in s:
            xs.append(cx)
            cx += blf.dimensions(f, ch)[0] + spacing
        got = (xs, cx - spacing if s else 0.0)
        if len(_track_cache) > 2048:
            _track_cache.clear()
        _track_cache[k] = got
    return got


def _condensed(s, size, spacing):
    """Negative tracking (a name set a touch tighter to fit its room): one draw at a hair smaller size with the
    same width, instead of one draw per letter. Cached per (text, size, tracking)."""
    k = (s, size, spacing)
    got = _fit_cache.get(k)
    if got is None:
        blf.size(0, size)
        w0 = blf.dimensions(0, s)[0]
        want = w0 + spacing * (len(s) - 1)
        got = (size * want / w0 if w0 > 0 else size, want)
        if len(_fit_cache) > 2048:
            _fit_cache.clear()
        _fit_cache[k] = got
    return got


def text_condensed(x, y, s, size, col, spacing=0.0):
    """A line set a hair tighter (spacing < 0, the tip line) in one draw at a hair smaller size."""
    return _text(x, y, s, size, col, 'L', False, spacing, True)


def text(x, y, s, size, col, align='L', bold=False, spacing=0.0):
    return _text(x, y, s, size, col, align, bold, spacing, False)


def _text(x, y, s, size, col, align='L', bold=False, spacing=0.0, condense=False):
    """spacing: tracking in px (positive: tracked caps; negative: a name set a touch tighter to fit). Its letter
    offsets are measured once and cached. condense: a tiny tightening (the tip line) is drawn in one call at a hair
    smaller size instead of letter by letter."""
    f = bold_font() if bold else 0
    faux = bold and f < 0
    f = f if f >= 0 else 0
    if spacing < 0 and condense and not bold:
        size, w = _condensed(s, size, spacing)
        spacing = 0.0
        blf.size(0, size)
    elif spacing:
        xs, w = _tracked(f, s, size, spacing)
    else:
        blf.size(f, size)
        w = blf.dimensions(f, s)[0]
    if align == 'C':
        x -= w / 2
    elif align == 'R':
        x -= w
    if not spacing:
        x, y = round(x), round(y)          # whole pixels: crisp glyphs (no half-pixel blur)
    blf.color(f, *col)
    if spacing:
        blf.size(f, size)
        for ch, ox in zip(s, xs):
            blf.position(f, x + ox, y, 0)
            blf.draw(f, ch)
            if faux:
                blf.position(f, x + ox + 0.45, y, 0)
                blf.draw(f, ch)
        return w
    blf.position(f, x, y, 0)
    blf.draw(f, s)
    if faux:
        blf.position(f, x + 0.45, y, 0)
        blf.draw(f, s)
    return w


def wrap(s, size, width, lines=2):
    words, out, cur = s.split(), [], ""
    for wd in words:
        t = (cur + " " + wd).strip()
        if tw(t, size) <= width or not cur:
            cur = t
        else:
            out.append(cur)
            cur = wd
    if cur:
        out.append(cur)
    if len(out) > lines:
        out = out[:lines]
        while out[-1] and tw(out[-1] + "…", size) > width:
            out[-1] = out[-1][:-1]
        out[-1] += "…"
    return out


def _lines(segs, col, width=1.5):
    sh = hud._sh()
    gpu.state.blend_set('ALPHA')
    gpu.state.line_width_set(width)
    b = batch_for_shader(sh, 'LINES', {"pos": [p for seg in segs for p in seg]})
    sh.bind()
    sh.uniform_float("color", col)
    b.draw(sh)
    gpu.state.line_width_set(1.0)


def _xmark(cx, cy, d, col, wd):
    """A clean, antialiased ×: each stroke is a thin quad with a one-pixel soft edge."""
    import math
    for sx in (1, -1):
        ax, ay, bx, by = cx - d * sx, cy - d, cx + d * sx, cy + d
        L = math.hypot(bx - ax, by - ay)
        nx, ny = -(by - ay) / L, (bx - ax) / L
        for half, alpha in ((wd / 2, col[3]), (wd / 2 + 0.9, col[3] * 0.35)):
            pts = [(ax + nx * half, ay + ny * half), (bx + nx * half, by + ny * half),
                   (bx - nx * half, by - ny * half), (ax - nx * half, ay - ny * half)]
            _poly(pts, (*col[:3], alpha))


def _poly(pts, col):
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    b = batch_for_shader(sh, 'TRI_FAN', {"pos": pts})
    sh.bind()
    sh.uniform_float("color", col)
    b.draw(sh)


def _box_outline(x, y, w, h, col):
    _lines([((x, y), (x + w, y)), ((x + w, y), (x + w, y + h)), ((x + w, y + h), (x, y + h)), ((x, y + h), (x, y))],
           col, 1.3)


def chevron(x, y, size, col, down):
    sh = hud._sh()
    s = size
    pts = [(x - s, y + s / 2), (x, y - s / 2), (x + s, y + s / 2)] if down else \
        [(x - s / 2, y + s), (x + s / 2, y), (x - s / 2, y - s)]
    gpu.state.blend_set('ALPHA')
    gpu.state.line_width_set(1.5)
    b = batch_for_shader(sh, 'LINE_STRIP', {"pos": pts})
    sh.bind()
    sh.uniform_float("color", col)
    b.draw(sh)
    gpu.state.line_width_set(1.0)


def hline(x0, x1, y, col):
    rr(x0, y, x1 - x0, 1, 0, col)


# ---------------------------------------------------------------------------
# recording the sidebar sections
# ---------------------------------------------------------------------------

class _Props:
    def __init__(self):
        object.__setattr__(self, "_d", {})

    def __setattr__(self, k, v):
        self._d[k] = v

    def __getattr__(self, k):
        return self._d.get(k)


class _Sink:
    def __init__(self):
        self.groups = [["", None, []]]
        self.notes = []
        self.nprop = 0
        self.seen = set()

    def label(self, text, icon, icon_value):
        if isinstance(icon_value, str) and text:
            self.groups.append([text, icon_value[1:], []])
        elif text and icon in {'INFO', 'ERROR'}:
            self.notes.append((text, icon == 'ERROR'))

    def op(self, idname, text, icon_value, props, enabled, depress=False):
        self.groups[-1][2].append({"idname": idname, "text": text, "icon": icon_value[1:] if isinstance(icon_value, str) else None,
                                   "props": props._d, "enabled": enabled, "depress": bool(depress)})


class _Rec:
    def __init__(self, sink, parent=None):
        object.__setattr__(self, "_sink", sink)
        object.__setattr__(self, "_parent", parent)
        object.__setattr__(self, "_on", True)

    def __setattr__(self, k, v):
        if k in {"enabled", "active"} and not v:
            object.__setattr__(self, "_on", False)

    def _eff(self):
        return self._on and (self._parent is None or self._parent._eff())

    def _child(self, *a, **kw):
        return _Rec(self._sink, self)

    row = column = box = split = grid_flow = column_flow = _child

    def __getattr__(self, k):
        return self._child

    def label(self, text="", icon='NONE', icon_value=0, **kw):
        self._sink.label(text, icon, icon_value)

    def operator(self, idname, text=None, icon='NONE', icon_value=0, **kw):
        p = _Props()
        self._sink.op(idname, text, icon_value, p, self._eff(), kw.get("depress", False))
        return p

    def prop(self, *a, **kw):
        self._sink.nprop += 1

    def panel(self, *a, **kw):
        return _Rec(self._sink, self), _Rec(self._sink, self)

    panel_prop = panel

    def template_list(self, *a, **kw):
        return None

    def template_icon(self, *a, **kw):
        return None

    def separator(self, *a, **kw):
        return None


class _Proxy:
    def __init__(self, cls, layout):
        object.__setattr__(self, "_cls", cls)
        object.__setattr__(self, "layout", layout)

    def __getattr__(self, k):
        v = getattr(self._cls, k)
        return types.MethodType(v, self) if inspect.isfunction(v) else v

    def __setattr__(self, k, v):
        object.__setattr__(self, k, v)


SKIP_PANELS = {"VIEW3D_PT_modpro_history", "VIEW3D_PT_modpro_params", "VIEW3D_PT_modpro_library"}
SKIP_OPS = {"modpro.focus_section", "modpro.tool_search", "modpro.fav_run", "modpro.hud_reset",
            "modpro.panel_toggle"}


def section_panels(sec):
    from . import ui as UI
    return [c for c in UI.classes if isinstance(c, type) and issubclass(c, UI.ModProPanel)
            and getattr(c, "section", "") == sec and c.__name__ not in SKIP_PANELS]


def _panel_poll(cls, context):
    orig = cls.__dict__.get("_mp_orig_poll")
    if orig is None:
        return True
    try:
        return bool(orig.__func__(cls, context))
    except Exception:
        return False


def _op_label(idname):
    mod, fn = idname.split(".")
    try:
        return getattr(getattr(bpy.ops, mod), fn).get_rna_type().name
    except (AttributeError, KeyError):
        return fn.replace("_", " ").title()


def record(context, sec):
    """{'groups': [(title, icon, [tile])], 'notes': [...], 'settings': n, 'ready': bool}"""
    from . import ui as UI
    sink = _Sink()
    ready = False
    real_icon = UI.icon
    UI.icon = lambda n: "@" + n         # tokens instead of icon ids, so a tile knows its icon by name
    try:
        for cls in section_panels(sec):
            if not _panel_poll(cls, context):
                continue
            ready = True
            sink.groups.append([cls.bl_label, None, []]) if len(section_panels(sec)) > 1 else None
            try:
                cls.draw(_Proxy(cls, _Rec(sink)), context)
            except Exception as e:      # one broken section must not break the panel
                print("Mako panel:", cls.__name__, e)
                _log(cls.__name__, e)
    finally:
        UI.icon = real_icon
    groups, seen = [], set()
    for title, ic, tiles in sink.groups:
        keep = []
        for t in tiles:
            if t["idname"] in SKIP_OPS:
                continue
            k = (t["idname"], tuple(sorted((a, str(b)) for a, b in t["props"].items())))
            if k in seen:
                continue
            seen.add(k)
            if not t["text"]:
                t["text"] = _op_label(t["idname"])
            keep.append(t)
        if keep:
            groups.append((title, ic, keep))
        elif groups and title == "" and not tiles:
            pass
    extra = _new_tools(sec, seen) if ready else []
    if extra:
        groups.append(("New tools", None, extra))
    if sec in FLAT_SECTIONS and len(groups) > 1:
        groups = _flatten(groups)
    return {"groups": groups, "notes": sink.notes, "settings": sink.nprop, "ready": ready}


def _new_tools(sec, seen=()):
    """Tiles from modpro/newtools.py (NEW_TOOLS = [(section_key, label, operator_idname, icon_key, tooltip)]),
    when that module exists: appended to their section. Section keys may be the section ("criar") or the design
    category ("create"). Anything malformed is skipped; a missing module is no error."""
    try:
        from . import newtools as NT
    except Exception:
        return []
    cat2sec = {"create": "criar", "curves": "curvas", "deform": "deformar", "cuts": "cortes", "measure": "medida",
               "retopo": "retopo"}
    have = {k[0] for k in seen}
    out = []
    for e in getattr(NT, "NEW_TOOLS", ()) or ():
        try:
            sk, label, idn, ic, tip = e
        except (TypeError, ValueError):
            continue
        props = {}
        if isinstance(idn, str) and "|" in idn:             # the same tool with a set value: "modpro.tone|kind=DARK"
            idn, pr = idn.split("|", 1)
            props = {k: {"True": True, "False": False}.get(v, v) for k, v in (kv.split("=", 1) for kv in pr.split(","))}
        if cat2sec.get(sk, sk) != sec or not isinstance(idn, str) or "." not in idn or (idn in have and not props):
            continue
        if not props:
            have.add(idn)
        out.append({"idname": idn, "text": label or _op_label(idn), "icon": ic, "props": props, "enabled": True,
                    "depress": False, "desc": tip or ""})
    return out


FLAT_SECTIONS = {"criar"}      # one continuous grid, no group titles: no half-empty rows


def _flatten(groups):
    """All the groups' tools in one grid. A tool whose name repeats in another group gets its group's word in
    front (Spline Circle next to Circle), and a group's hint moves into its tools' tips."""
    names = {}
    for title, _ic, tiles in groups:
        for t in tiles:
            names[t["text"]] = names.get(t["text"], 0) + 1
    out = []
    for title, _ic, tiles in groups:
        head, hint = split_title(title) if title else ("", "")
        word = head.split()[-1].rstrip("s") if head else ""
        for t in tiles:
            t = dict(t)
            if names.get(t["text"], 0) > 1 and word and head.lower() not in {"draw shape", "basic", "primitives"} \
                    and not t["text"].lower().startswith(word.lower()):
                t["text"] = f"{word.title()} {t['text']}"
            if hint:
                t["desc"] = ((t.get("desc") or "") + ("\n" if t.get("desc") else "") + hint).strip()
            out.append(t)
    return [("", None, out)]


def count_tools(sec, context):
    if sec == "biblioteca":
        from . import library as L
        return f"{len(L.MATERIALS) + len(L.list_kits())} items"
    if sec == "editar" and context.mode != 'EDIT_MESH':
        n = state.get("edit_count")       # the real number, remembered from the last time in Edit Mode
        return (f"{n} tools · " if n else "") + "Edit Mode (Tab)"
    r = _cache_rec(context, sec)
    n = sum(len(g[2]) for g in r["groups"])
    if sec == "editar":
        state["edit_count"] = n
    return f"{n} tool{'s' if n != 1 else ''}" if r["ready"] else "select a part"


def split_title(title):
    """'Weld (select 2-4 parts that touch)' -> ('Weld', 'select 2-4 parts that touch')"""
    t = title or ""
    if t.endswith(")") and " (" in t:
        head, hint = t[:-1].split(" (", 1)
        return head, hint[:1].upper() + hint[1:]
    return t, ""


def _group_hint(title, tiles):
    """The group's hint, shown only while one of its tools can't run."""
    _head, hint = split_title(title)
    if not hint:
        return ""
    return hint if any(not (t["enabled"] and _poll(t["idname"])) for t in tiles) else ""


_rec_cache = {}


def _cache_rec(context, sec):
    """Recorded once per redraw cycle (several sections may ask)."""
    stamp = _frame_stamp
    c = _rec_cache.get(sec)
    if c is None or c[0] != stamp:
        c = (stamp, record(context, sec))
        _rec_cache[sec] = c
    return c[1]


_frame_stamp = 0


# ---------------------------------------------------------------------------
# geometry of the panel in a 3D view
# ---------------------------------------------------------------------------

def scale():
    s = bpy.context.preferences.system.ui_scale
    return s if s > 0.1 else 1.0        # 0 when Blender runs without a window


_focus_clear_pending = False
_jump_pending = False


def _jump_now():
    """Go to the Mako panel: turn it on, leave any sidebar that shows the Mako tab (on Item) and close it."""
    global _jump_pending
    _jump_pending = False
    wm = bpy.context.window_manager
    ui = wm.modpro_ui
    ui.panel_show = True
    ui.focus = ""
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            for r in area.regions:
                if r.type == 'UI' and r.width > 1 and getattr(r, "active_panel_category", "") == "Mako":
                    state.setdefault("hidden_areas", set()).discard(area.as_pointer())   # this viewport only
                    for cat in ("Item", "Tool", "View"):
                        try:
                            r.active_panel_category = cat
                            break
                        except (AttributeError, TypeError, ValueError):
                            continue
                    area.spaces.active.show_region_ui = False
                    area.tag_redraw()
    request_sync(close_sidebar=True)      # only viewports docked right close their sidebar (see _sync_nav)
    hud.tag_redraw()
    return None


def _collapsed(area):
    """Tucked away in this viewport (the arrow): each viewport has its own, the others aren't touched."""
    ca = state.setdefault("collapsed_areas", {})
    try:
        k = area.as_pointer() if area is not None else None
    except (ReferenceError, AttributeError):
        k = None
    if k is not None and k in ca:
        return ca[k]
    try:
        return bpy.context.window_manager.modpro_ui.panel_collapsed
    except Exception:
        return False


def _set_collapsed(context, key, on):
    area, _r = _area_region(context, key)
    area = area or context.area
    if area is None:
        context.window_manager.modpro_ui.panel_collapsed = on
        return
    state.setdefault("collapsed_areas", {})[area.as_pointer()] = on
    invalidate()
    area.tag_redraw()


def _akey(area):
    try:
        return area.as_pointer() if area is not None else None
    except (ReferenceError, AttributeError):
        return None


def _key_area(context, key):
    """The 3D view whose drawing region is `key` (or the context's area, or None)."""
    area = None
    if key is not None and context is not None:
        try:
            area, _r = _area_region(context, key)
        except (AttributeError, ReferenceError, TypeError):
            area = None
    if area is None and context is not None:
        area = getattr(context, "area", None)
    return area


# ----- where the panel sits (dock side, floating position), per viewport ------------------------------------
# The window-manager props are the default for viewports that have no place of their own; dragging / docking
# in one viewport stores that viewport's own place (state["place_areas"][area pointer]) and leaves the others.
_PLACE_DEFAULTS = {"panel_dock": 'RIGHT', "panel_fx": -1.0, "panel_fy": 0.0, "panel_fh": 0.0, "panel_dy": 0.0}


def _pl(area, name):
    """This viewport's panel_dock / panel_fx / panel_fy / panel_fh."""
    k = _akey(area)
    if k is not None:
        o = (state.get("place_areas") or {}).get(k)
        if o is not None and name in o:
            return o[name]
    try:
        return getattr(bpy.context.window_manager.modpro_ui, name)
    except AttributeError:
        return _PLACE_DEFAULTS[name]


def _dock_of(area):
    return _pl(area, "panel_dock")


def _set_place(context, area, **kw):
    """Change the panel's place in this viewport only (no viewport known: the default for all)."""
    k = _akey(area)
    if k is None:
        ui = context.window_manager.modpro_ui
        for n, v in kw.items():
            if getattr(ui, n) != v:
                setattr(ui, n, v)
        return
    state.setdefault("place_areas", {}).setdefault(k, {}).update(kw)
    invalidate()


def clear_place_overrides(names=None):
    """Forget the viewports' own places (all of them, or only the given props): they follow the default again."""
    pa = state.get("place_areas")
    if not pa:
        return
    if names is None:
        pa.clear()
    else:
        for o in pa.values():
            for n in names:
                o.pop(n, None)
    invalidate()


# ----- folded section cards, per viewport -------------------------------------------------------------------
_drawing_fold = None
_drawing_area = None      # the 3D view being drawn (draw_panel)


def _fold_set(context=None, key=None, area=None):
    """The section cards folded to their title in this viewport (state["collapsed"] is what a viewport starts
    with, and the set used when there's no viewport to tell)."""
    if area is None:
        area = _key_area(context, key)
    k = _akey(area)
    if k is None:
        return state["collapsed"]
    fa = state.setdefault("fold_areas", {})
    if k not in fa:
        fa[k] = set(state["collapsed"])
    return fa[k]


def _fold_now():
    """The folded cards of the viewport being drawn."""
    return _drawing_fold if _drawing_fold is not None else state["collapsed"]


def _fold_discard_all(sec):
    state["collapsed"].discard(sec)
    for s_ in (state.get("fold_areas") or {}).values():
        s_.discard(sec)


_drawing_open = None


def _open_set(context=None, key=None, area=None):
    """The sections shown in this viewport's panel: each viewport has its own (state["open"] is what a new viewport
    starts with, and the set used when there's no viewport to tell)."""
    if area is None and key is not None and context is not None:
        try:
            area, _r = _area_region(context, key)
        except (AttributeError, ReferenceError):
            area = None
    if area is None and context is not None:
        area = getattr(context, "area", None)
    try:
        k = area.as_pointer() if area is not None else None
    except (ReferenceError, AttributeError):
        k = None
    if k is None:
        return state["open"]
    oa = state.setdefault("open_areas", {})
    if k not in oa:
        oa[k] = set(state["open"])
    return oa[k]


def _open_now():
    """The open sections of the viewport being drawn."""
    return _drawing_open if _drawing_open is not None else state["open"]


def _open_discard_all(sec):
    state["open"].discard(sec)
    for s_ in (state.get("open_areas") or {}).values():
        s_.discard(sec)


def _minimised(area):
    """Minimised (only the top of the panel) in this viewport: each viewport has its own."""
    ma = state.get("min_areas") or {}
    try:
        k = area.as_pointer() if area is not None else None
    except (ReferenceError, AttributeError):
        k = None
    if k is not None and k in ma:
        return ma[k]
    return state["min"]


def area_hidden(area):
    """The Mako panel is switched off in this viewport only (N over it)."""
    return area is not None and area.as_pointer() in state.setdefault("hidden_areas", set())


def toggle_area(area):
    """N over a viewport: the Mako panel goes away there (or comes back), the other viewports keep theirs."""
    hid = state.setdefault("hidden_areas", set())
    k = area.as_pointer()
    if k in hid:
        hid.discard(k)
    else:
        hid.add(k)
    for r in area.regions:
        if r.type == 'WINDOW':
            _layout.pop(r.as_pointer(), None)
    invalidate()
    area.tag_redraw()
    request_sync()          # its navigation gizmo comes back while the panel is off there (docked right)
    return k not in hid


def _area_under(context, mx, my):
    win = context.window
    if win is None:
        return None, None
    for area in win.screen.areas:
        if area.type != 'VIEW_3D':
            continue
        if area.x <= mx < area.x + area.width and area.y <= my < area.y + area.height:
            for r in area.regions:
                if r.type == 'WINDOW' and r.x <= mx < r.x + r.width and r.y <= my < r.y + r.height:
                    return area, r
            return area, None
    return None, None


def jump_from_sidebar():
    """The user clicked the Mako tab of the sidebar (N): go straight to the Mako panel. The sidebar closes and
    is left on the Item tab, so the next N shows Blender's tabs instead of bouncing back here.
    (Called from the sidebar panel's draw, where nothing may change: a timer does it right after.)"""
    global _jump_pending
    if _jump_pending:
        return
    _jump_pending = True
    bpy.app.timers.register(_jump_now, first_interval=0.01)


def _clear_focus_later():
    """The sidebar's "More settings" view ends once the panel is back; props can't change while drawing."""
    global _focus_clear_pending
    if _focus_clear_pending:
        return

    def _do():
        global _focus_clear_pending
        _focus_clear_pending = False
        try:
            bpy.context.window_manager.modpro_ui.focus = ""
        except Exception:
            pass
        return None
    _focus_clear_pending = True
    _ticks.add(_do)
    bpy.app.timers.register(_do, first_interval=0.05)


DOCK_ANIM = 0.22          # seconds: docking / undocking glides instead of jumping
_dock_anim = {}           # region key -> (from_rect, t0)
_dock_last = {}           # region key -> (panel_dock, rect)
_anim_end = {}            # region key -> when its slide ends (wall clock)
_anim_rest = {}           # region key -> the box covering where it slides from and to (what others avoid)
ANIM_GRACE = 0.15         # seconds after a slide with no hover, tips or clicks on the panel
_box_override = None      # while the sliding panel is drawn once into its cached image: its resting box


def _anim_start(key, from_rect, target, dur, now):
    _anim_end.pop(key, None)
    _anim_rest[key] = (min(from_rect[0], target[0]), min(from_rect[1], target[1]),
                       max(from_rect[0] + from_rect[2], target[0] + target[2]) - min(from_rect[0], target[0]),
                       max(from_rect[1] + from_rect[3], target[1] + target[3]) - min(from_rect[1], target[1]))
    if not bpy.app.timers.is_registered(_dock_anim_tick):
        bpy.app.timers.register(_dock_anim_tick, first_interval=0.0)


def _animating(key, grace=ANIM_GRACE):
    """This viewport's panel is sliding (tuck / dock / pushed aside), or did a moment ago."""
    return key in _dock_anim or time.time() < _anim_end.get(key, -1e9) + grace


def _anim_finish(key):
    """The slide reached its end: the short hover-free grace starts now."""
    if _dock_anim.pop(key, None) is not None:
        _anim_end[key] = time.time()


_AREA_STATE = ("place_areas", "collapsed_areas", "open_areas", "fold_areas", "min_areas", "a2_expand", "a2_more")


def _adopt_area(area, region):
    """Ctrl+Space (maximize) and Ctrl+Alt+Space (fullscreen) hand the view's regions to a new area, and back to the
    old one when restored: the panel's per-viewport state (dock side, floating spot, folded, open sections…) goes
    with its drawing region, so the panel does not jump back to the defaults in the maximized view."""
    ak, rk = _akey(area), _akey(region)
    if ak is None or rk is None:
        return
    ra = state.setdefault("region_area", {})
    old = ra.get(rk)
    ra[rk] = ak
    if old is None or old == ak:
        return
    for n in _AREA_STATE:
        d = state.get(n)
        if not d:
            continue
        if old in d:
            v = d[old]
            d[ak] = set(v) if isinstance(v, set) else (dict(v) if isinstance(v, dict) else v)
        else:
            d.pop(ak, None)
    hid = state.setdefault("hidden_areas", set())
    if old in hid:
        hid.add(ak)
    else:
        hid.discard(ak)


def panel_box(context, region, area=None):
    """(x, y, w, h) of the panel in region coordinates, or None when hidden. When the dock side changes, the
    panel glides from where it was to its new place (ease-out) instead of jumping."""
    try:
        _adopt_area(area or context.area, region)
    except (AttributeError, ReferenceError):
        pass
    if _box_override is not None:
        return _box_override
    target = _panel_box(context, region, area)
    if target is None or region is None:
        return target
    try:
        key = region.as_pointer()
    except Exception:
        return target
    dock = (_dock_of(area or context.area), _collapsed(area or context.area))
    last = _dock_last.get(key)
    _dock_last[key] = (dock, target)
    now = time.time()
    if last is not None and last[0] != dock and not state.get("panel_dragging"):
        if last[0][0] == dock[0]:
            # tucked away or brought back: the panel slides out to its edge whole, then the tab slips in
            _dock_anim[key] = (("tuck", dock[1]), now)
            _anim_start(key, last[1], target, (TUCK_OUT + TUCK_TAB) if dock[1] else TUCK_IN, now)
        else:
            _dock_anim[key] = (last[1], now)
            _anim_start(key, last[1], target, DOCK_ANIM, now)
    elif last is not None and key not in _dock_anim and not state.get("panel_dragging") and \
            abs(last[1][0] - target[0]) > 40 * scale() and abs(last[1][2] - target[2]) < 1 and \
            abs(last[1][3] - target[3]) < 1:
        # the same place, pushed sideways at once (the sidebar / toolbar opened over the view): it glides there
        _dock_anim[key] = (last[1], now)
        _anim_start(key, last[1], target, DOCK_ANIM, now)
    a = _dock_anim.get(key)
    if a is None:
        return target
    if a[0][0] == "tuck":
        return _tuck_box(context, region, area, target, a[0][1], now - a[1], key)
    t = (now - a[1]) / DOCK_ANIM
    if t >= 1.0:
        _anim_finish(key)
        return target
    k = 1 - (1 - t) ** 3                                    # ease-out cubic
    return tuple(f + (g - f) * k for f, g in zip(a[0], target))


TUCK_OUT, TUCK_TAB, TUCK_IN = 0.30, 0.20, 0.30     # seconds: slide out, tab slips in; slide back in


def _tuck_box(context, region, area, target, collapsing, dt, key):
    """The panel's box while it tucks away or comes back: it keeps its size and slides past its edge (no squeeze,
    nothing shrinking inside it); the small tab then slides in from the same edge."""
    full = _panel_box_full(context, region, area)
    if full is None:
        _dock_anim.pop(key, None)
        return target
    x, y, w, h = full
    s = scale()
    dock_ = _dock_of(area or context.area)
    left = dock_ == 'LEFT' or (dock_ != 'RIGHT' and x + w / 2 < region.width / 2)    # the side its tab is on
    away = (w + 24 * s) * (-1 if left else 1)
    if collapsing:
        if dt < TUCK_OUT:
            t = dt / TUCK_OUT
            k = t * t * (3 - 2 * t)                         # smoothstep: eases in and out
            return (x + away * k, y, w, h)
        t = (dt - TUCK_OUT) / TUCK_TAB
        if t >= 1.0:
            _anim_finish(key)
            return target
        k = 1 - (1 - t) ** 3
        tx, ty, tw, th = target
        return (tx + (tw + 6 * s) * (1 - k) * (-1 if left else 1), ty, tw, th)
    t = dt / TUCK_IN
    if t >= 1.0:
        _anim_finish(key)
        return target
    k = 1 - (1 - t) ** 3                                    # comes in fast, settles softly
    return (x + away * (1 - k), y, w, h)


def _tag_region_keys(keys):
    """Redraw only the 3D views whose drawing region is one of keys."""
    try:
        for win in bpy.context.window_manager.windows:
            for a in win.screen.areas:
                if a.type == 'VIEW_3D' and any(r.as_pointer() in keys for r in a.regions if r.type == 'WINDOW'):
                    a.tag_redraw()
    except (AttributeError, ReferenceError):
        pass


def _dock_anim_tick():
    """One timer at display rate for every sliding panel: it only redraws the views that slide (no
    invalidate(): the slide moves the panel's cached image, it doesn't draw the panel again), until the slide and
    its short hover-free grace are over, then once more so hover and tips come back."""
    if _retired:
        return None
    now = time.time()
    for k in [k for k, (_r, t0) in _dock_anim.items() if now - t0 > max(DOCK_ANIM, TUCK_OUT + TUCK_TAB, TUCK_IN) + 0.05]:
        _anim_finish(k)                         # (a view that stopped drawing: its slide is over anyway)
    keys = {k for k, e in _anim_end.items() if now < e + ANIM_GRACE + 0.03} | set(_dock_anim)
    _tag_region_keys(keys | set(_anim_end))     # (+ once more when the grace is over: hover and tips come back)
    if not keys:
        for k in list(_anim_end):
            _anim_end.pop(k, None)
            _anim_rest.pop(k, None)
        return None
    return 1 / 60


def _too_narrow(region, s=None):
    """A view narrower than the smallest A2 panel (a thin side view): it shows the panel's tab instead of a panel
    cut off at its edge, with its buttons out of reach."""
    if region is None or not A2.on():
        return False
    s = scale() if s is None else s
    try:
        return region.width < A2.S(200, s) + 2 * A2.S(4, s)
    except (AttributeError, ReferenceError, TypeError):
        return False


def _tab_only(area, region):
    return _collapsed(area) or _too_narrow(region)


def _panel_box(context, region, area=None):
    """(x, y, w, h) of the panel's resting place in region coordinates, or None when hidden. Collapsed (or a view
    too narrow for the panel): the tab."""
    full = _panel_box_full(context, region, area)
    if full is None or not _tab_only(area or context.area, region):
        return full
    s = scale()
    tw_, th_ = 18 * s, 72 * s
    x, y, w, h = full
    ar = area or context.area
    dock_ = _dock_of(ar)
    on_left = dock_ == 'LEFT' or (dock_ != 'RIGHT' and x + w / 2 < region.width / 2)
    # folded away: the tab hugs the edge of the view (docked: its own side; floating: the nearest side), right
    # beside the toolbar / sidebar when they overlap the view, never loose in the view
    lo = ro = 0.0
    try:
        if context.preferences.system.use_region_overlap and ar is not None:
            for r in ar.regions:
                if r.type == 'UI' and r.width > 1:
                    ro += r.width
                elif r.type == 'TOOLS' and r.width > 1:
                    lo += r.width
    except (AttributeError, ReferenceError):
        pass
    tx = lo if on_left else region.width - ro - tw_
    top = y + h - 70 * s
    th_ = max(24 * s, min(th_, region.height - 8 * s))     # a short view: a shorter tab, never off its edges
    ty = max(min(top - th_, region.height - 4 * s - th_), min(4 * s, max(0.0, region.height - th_)))
    return (tx, ty, tw_, th_)


def _panel_box_full(context, region, area=None):
    """(x, y, w, h) of the open panel's place in region coordinates, or None when hidden."""
    ui = context.window_manager.modpro_ui
    if not ui.panel_show or region is None:
        return None
    s = scale()
    area = area or context.area
    dock_ = _dock_of(area)
    docked = dock_ == 'RIGHT'
    if docked and area is not None and any(r.type == 'UI' and r.width > 1 for r in area.regions):
        return None     # docked, the panel takes the sidebar's place: open sidebar (N) = panel hidden
    if ui.focus and docked:
        _clear_focus_later()   # the sidebar is closed and the panel shows again: "More settings" is over
    m = 0.0 if docked else 8 * s
    top_off, right_off = m, m
    foot = 0.0
    if area is not None:
        for r in area.regions:
            if r.type in {'HEADER', 'TOOL_HEADER'} and r.height > 1 and region.y <= r.y < region.y + region.height:
                if r.y + r.height / 2 < region.y + region.height / 2:
                    foot += r.height        # a header flipped to the bottom, over the view (region overlap)
                else:
                    top_off += r.height
            if r.type == 'UI' and r.width > 1 and context.preferences.system.use_region_overlap:
                right_off += r.width
        space = area.spaces.active
        if not docked and getattr(space, "show_gizmo", True) and getattr(space, "show_gizmo_navigate", True) and \
                context.preferences.view.mini_axis_type == 'GIZMO':
            right_off += 74 * s         # floating: keep the navigation gizmo and its buttons free
    w = _panel_w(s)
    state["_head_off"] = top_off - m        # the header regions above the view
    state["_foot_off"] = foot               # … and below it
    if A2.on():
        return _panel_box_a2(context, region, area, dock_, top_off, right_off, m, w, s)
    if dock_ == 'LEFT':
        left_off = 0.0
        if area is not None and context.preferences.system.use_region_overlap:
            for r in area.regions:
                if r.type == 'TOOLS' and r.width > 1:
                    left_off += r.width
        x = left_off
        h = region.height - (top_off - m)
        if _minimised(area):
            h = min(h, _fixed_height(s))
        return (x, region.height - (top_off - m) - h, w, h)
    fx_ = _pl(area, "panel_fx")
    if not docked and fx_ >= 0:                    # floating where the user dropped it: same size anywhere
        x = max(0.0, min(fx_, region.width - w))
        head = top_off - m
        avail = region.height - head
        fh_ = _pl(area, "panel_fh")
        h = fh_ if fh_ > 0 else avail * 0.78
        h = max(160 * s, min(h, avail - 2 * m))
        if _minimised(area):
            h = min(h, _fixed_height(s))
        top = head + max(m, min(_pl(area, "panel_fy"), avail - h - m))   # kept inside the view, never squeezed
        x = _float_x(context, region, area, fx_, w, top - head, s)
        return (x, region.height - top - h, w, h)
    x = region.width - right_off - w
    if x < 8 * s:
        return None
    h = region.height - top_off - m
    if _minimised(area):
        h = min(h, _fixed_height(s))
    return (x, region.height - top_off - h, w, h)


def _panel_box_a2(context, region, area, dock_, top_off, right_off, m, w, s):
    """A2: a card whose height hugs its content (never stretched to the bottom). Docked right / left it sits in
    that top corner; floating, where the user dropped it."""
    head = int(round(top_off - m))
    foot = int(round(state.get("_foot_off", 0.0)))
    gap = A2.S(16, s)
    w = A2.panel_width(area, s, region)
    if region.width - w < 2 * gap:                  # a narrow view: the margins shrink before the panel does
        gap = max(A2.S(4, s), (region.width - w) // 2)
    avail = int(region.height) - head - foot
    A2.set_avail(area, avail - 2 * gap)            # a short view folds the chrome so the tools keep a row
    hug = A2.min_height(context, area, s) if _minimised(area) else A2.content_height(context, area, s)
    h = int(max(min(hug, avail - 2 * gap), min(hug, A2.S(60, s))))
    if dock_ == 'LEFT':
        left_off = 0.0
        if area is not None and context.preferences.system.use_region_overlap:
            for r in area.regions:
                if r.type == 'TOOLS' and r.width > 1:
                    left_off += r.width
        return (int(round(left_off)) + gap, int(region.height) - head - gap - _dock_dy(area, avail, gap, h) - h, w, h)
    fx_ = _pl(area, "panel_fx")
    if dock_ != 'RIGHT' and fx_ >= 0:
        top = head + int(round(max(m, min(_pl(area, "panel_fy"), avail - h - m))))
        x = _float_x(context, region, area, fx_, w, top - head, s)
        return (x, int(region.height) - top - h, w, h)
    x = int(round(region.width - (right_off - m))) - w - gap
    if x < A2.S(4, s):                              # no room beside the gizmo: over it, never off-screen
        x = max(0, int(region.width) - w - gap)
    return (x, int(region.height) - head - gap - _dock_dy(area, avail, gap, h) - h, w, h)


def _dock_dy(area, avail, gap, h):
    """Docked left / right, the panel sits at the height it was dropped at (0 = the top corner), never past the
    bottom of the view."""
    try:
        dy = float(_pl(area, "panel_dy") or 0.0)
    except (TypeError, ValueError):
        dy = 0.0
    return int(round(max(0.0, min(dy, avail - 2 * gap - h))))


def _float_x(context, region, area, fx_, w, below_head, s):
    """x of the floating panel: where the user dropped it, but never under the toolbar (T) or the sidebar (N)
    when they overlap the view (they draw over the panel while it would still take their clicks), nor under the
    navigation gizmo and its buttons in the top-right corner (below_head: how far its top is under the header)."""
    lo = ro = 0.0
    try:
        if context.preferences.system.use_region_overlap and area is not None:
            for r in area.regions:
                if r.type == 'TOOLS' and r.width > 1:
                    lo += r.width
                elif r.type == 'UI' and r.width > 1:
                    ro += r.width
        sp = area.spaces.active if area is not None else None
        if sp is not None and getattr(sp, "show_gizmo", True) and getattr(sp, "show_gizmo_navigate", True) and \
                context.preferences.view.mini_axis_type == 'GIZMO':
            gz = getattr(context.preferences.view, "gizmo_size_navigate_v3d", 80)
            if below_head < (gz + 140) * s:         # level with the gizmo's axes or its button column
                ro += (gz * 0.75 + 14) * s
    except (AttributeError, ReferenceError, TypeError):
        pass
    hi = region.width - ro - w
    if hi < lo:                                     # no room between them: as far from both as it can
        hi = lo = max(0.0, min(lo, region.width - w))
    return int(round(max(0.0, min(max(lo, min(fx_, hi)), region.width - w))))


# docked on the right edge, the panel takes the place of the navigation gizmo: it is hidden while docked
# (and given back when the panel is hidden or floats). The flag lives on the window manager, saved in the file.
_sync_pending = False


_close_sidebar = False


def request_sync(close_sidebar=False):
    """close_sidebar: the panel was just turned on / docked, so it takes the sidebar's place."""
    global _sync_pending, _close_sidebar
    _close_sidebar = _close_sidebar or close_sidebar
    if not _sync_pending:
        _sync_pending = True
        bpy.app.timers.register(_sync_nav, first_interval=0.01)


def _restore_blender_gizmo():
    """Give Blender's tool gizmo back once per file: a file saved while Mako's own Edit Mode gizmo (no longer
    offered) had it hidden would otherwise keep it hidden."""
    try:
        wm = bpy.context.window_manager
        if wm.get("mako_gizmo_restored"):
            return None
        for win in wm.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    for sp in area.spaces:
                        if sp.type == 'VIEW_3D':
                            sp.show_gizmo_tool = True
        wm["mako_gizmo_restored"] = 1
        wm.modpro_ui.gizmo_on = False
    except (AttributeError, ReferenceError, RuntimeError):
        pass
    return None


def _sync_nav():
    global _sync_pending, _close_sidebar
    _sync_pending = False
    close, _close_sidebar = _close_sidebar, False
    wm = bpy.context.window_manager
    ui = getattr(wm, "modpro_ui", None)
    if _retired or ui is None:                  # the add-on was disabled while this was pending
        return None
    any_hide = False
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            hide = ui.panel_show and _dock_of(area) == 'RIGHT'      # each viewport by its own dock side
            any_hide = any_hide or hide
            sp = area.spaces.active
            if hide and area_hidden(area):
                # the panel is off in this viewport (N, e.g. a reference view): its sidebar and gizmo are its own
                if wm.get("modpro_nav_hidden") and not sp.show_gizmo_navigate:
                    sp.show_gizmo_navigate = True
                continue
            if hide and close and sp.show_region_ui:
                sp.show_region_ui = False
            if hide and sp.show_gizmo_navigate:
                sp.show_gizmo_navigate = False
                wm["modpro_nav_hidden"] = 1
            elif not hide and wm.get("modpro_nav_hidden") and not sp.show_gizmo_navigate:
                sp.show_gizmo_navigate = True
    if not any_hide and "modpro_nav_hidden" in wm:
        del wm["modpro_nav_hidden"]
    hud.tag_redraw()
    return None


def _rail_on():
    try:
        return bpy.context.window_manager.modpro_ui.tab_rail
    except Exception:
        return False


def _panel_w(s):
    if A2.on():
        return A2.S(A2.W, s)
    return (PW_RAIL if _rail_on() else PW) * s


def _content_w(s):
    """Width of the part of the panel the sections are drawn in."""
    return (PW_RAIL - RAIL if _rail_on() else PW) * s


def _fixed_height(s):
    if _rail_on():
        return (PAD + 30 + 12) * s + 1
    t = _tab_size(s)
    return (PAD + 30 + 12) * s + 1 + (10 * s + 2 * t + 5 * s) + 10 * s


TAB_NAMES = {"sim": "Sim", "medida": "Measure", "acabamento": "Hard S", "biblioteca": "Library"}


def _tab_size(s):
    return (PW * s - 2 * PAD * s - 7 * 5 * s) / 8


# ---------------------------------------------------------------------------
# draw
# ---------------------------------------------------------------------------

class Ctx:
    """What a draw pass needs: hit boxes, mouse, clip, scale."""

    def __init__(self, s, mouse, clip):
        self.s, self.mouse, self.clip, self.hits = s, mouse, clip, []
        self.occ = None         # a rect laid over the panel (an open A2 drawer): what is under it doesn't light up
        self.top = False        # drawing that overlay itself

    def hit(self, x, y, w, h, action, clipped=True):
        if clipped and self.clip is not None:
            cx, cy, cw, ch = self.clip
            x0, y0, x1, y1 = max(x, cx), max(y, cy), min(x + w, cx + cw), min(y + h, cy + ch)
            if x1 <= x0 or y1 <= y0:
                return False
            self.hits.append((x0, y0, x1 - x0, y1 - y0, action))
        else:
            self.hits.append((x, y, w, h, action))
        return self.over(x, y, w, h)

    def over(self, x, y, w, h):
        m = self.mouse
        if m is None:
            return False
        if self.clip is not None:
            cx, cy, cw, ch = self.clip
            if not (cx <= m[0] <= cx + cw and cy <= m[1] <= cy + ch):
                return False
        occ = getattr(self, "occ", None)
        if occ is not None and not getattr(self, "top", False) and occ[0] <= m[0] <= occ[0] + occ[2] \
                and occ[1] <= m[1] <= occ[1] + occ[3]:
            return False
        return x <= m[0] <= x + w and y <= m[1] <= y + h


def _draw_tab_rows(c, order, x, yy, s):
    """The section tabs as two rows of 8 under the header (Section Tabs on the Side off)."""
    t = _tab_size(s)
    lab_h = 13 * s
    yy -= 10 * s
    for i, (sec, (_n, title, _c)) in enumerate(order):

        col, row = i % 8, i // 8
        tx = x + PAD * s + col * (t + 5 * s)
        ty = yy - (row + 1) * t - row * (5 * s + lab_h)
        on = sec in _open_now() or sec in state["float"] or sec in state["edge"]
        hov = c.hit(tx, ty - lab_h, t, t + lab_h, ("tab", sec), clipped=False)
        hx = SEC_HEX[sec]
        if on:
            card(tx, ty, t, t, 8 * s, _mix(hexc(hx, 1), CARD, 0.18), hexc(hx, 0.9), 1.3 * s)
        else:
            card(tx, ty, t, t, 8 * s, CARD_HI if hov else CARD, hexc(hx, 0.5) if hov else LINE)
        image("sec_" + sec, tx + t * 0.24, ty + t * 0.24, t * 0.52, t * 0.52)
        name = TAB_NAMES.get(sec, title)
        size = 7.2 * s
        while tw(name, size) > t + 4 * s and size > 5.5 * s:
            size -= 0.3 * s
        text(tx + t / 2, ty - lab_h + 3 * s, name, size, hexc(hx) if on else (TXT if hov else MUTED), 'C')
        if hov:
            state["tip"] = (title, "Click: show only this · Shift+click: add / remove", tx, ty)
            state["tip_fast"] = True
    return yy - (2 * t + 5 * s + 2 * lab_h)


def _draw_tab(c, sec, title, tx, ty, t, lab_h, s, label=True):
    on = sec in _open_now() or sec in state["float"] or sec in state["edge"]
    hov = c.hit(tx - 3 * s, ty - lab_h, t + 6 * s, t + lab_h, ("tab", sec), clipped=False)
    hx = SEC_HEX[sec]
    if on:
        card(tx, ty, t, t, 8 * s, _mix(hexc(hx, 1), CARD, 0.18), hexc(hx, 0.9), 1.3 * s)
    else:
        card(tx, ty, t, t, 8 * s, CARD_HI if hov else CARD, hexc(hx, 0.5) if hov else LINE)
    image("sec_" + sec, tx + t * 0.24, ty + t * 0.24, t * 0.52, t * 0.52)
    if label:
        name = TAB_NAMES.get(sec, title)
        size = 7.2 * s
        while tw(name, size) > t + 10 * s and size > 5.5 * s:
            size -= 0.3 * s
        text(tx + t / 2, ty - lab_h + 3 * s, name, size, hexc(hx) if on else (TXT if hov else MUTED), 'C')
    if hov:
        state["tip"] = (title, "Click: show only this · Shift+click: add / remove", tx, ty)
        state["tip_fast"] = True
    return on


def _draw_rail(c, order, rx, y, rw, top, s):
    """The section tabs in a column on the panel's right edge, one below the other."""
    rr(rx, y, rw, top - y, 0, CARD2)
    rr(rx, y, 1, top - y, 0, LINE)
    avail = top - y - 14 * s
    n = len(order)
    step = min(54 * s, avail / max(n, 1))
    label = step >= 44 * s
    lab_h = 13 * s if label else 0
    t = min(36 * s, step - lab_h - 5 * s)
    yy = top - 8 * s
    for sec, (_n, title, _c) in order:
        tx = rx + (rw - t) / 2
        ty = yy - t
        on = _draw_tab(c, sec, title, tx, ty, t, lab_h, s, label)
        if on:          # a bar on the inner edge marks the sections shown
            rr(rx + 1, ty + 4 * s, 2.5 * s, t - 8 * s, 1.2 * s, hexc(SEC_HEX[sec]))
        yy -= step


def draw_panel(context, region, area=None, mouse=None, tip=True):
    """Draws the whole panel; returns its layout (rect + hit boxes) or None."""
    global _frame_stamp
    box = panel_box(context, region, area)
    if box is None:
        return None
    _frame_stamp += 1
    s = scale()
    ui = context.window_manager.modpro_ui
    persist_watch(ui)
    x, y, w, h = box
    key = region.as_pointer() if hasattr(region, "as_pointer") else 0
    if _animating(key):
        mouse, tip = None, False            # sliding: no hover, no tooltip on a moving panel
    state["a2_hover_k"] = _hover_fade(key, mouse) if mouse is not None else 1.0
    global _drawing_open, _drawing_fold, _drawing_area
    _drawing_area = area or context.area
    _drawing_open = _open_set(context, area=area or context.area)
    _drawing_fold = _fold_set(context, area=area or context.area)
    c = Ctx(s, mouse, None)
    state["_draw_region"] = types.SimpleNamespace(width=region.width, height=region.height)
    gpu.state.blend_set('ALPHA')
    _draw_dock_preview(s)                   # dragging the panel to an edge: where it will dock (under the panel)
    if _tab_only(area or context.area, region) and w < 60 * s:   # tucked away: only the tab (and what was taken out)
        _draw_collapsed_tab(c, x, y, w, h, s, region)
        floats = _draw_detached(context, c, region, s, None, tab_rect=(x, y, w, h))
        _layout_store(key, region, box, c, None)
        _layout[key]["floats"] = floats
        if tip:
            _draw_tip(c, x, s)
            _draw_ghost(s)
        return _layout.get(key)
    if A2.on():
        return A2.draw(context, region, area or context.area, c, box, key, s, tip)
    docked = _dock_of(area or context.area) in {'RIGHT', 'LEFT'}
    if docked:
        rr(x, y, w, h, 0, (*PANEL[:3], 1.0))        # flush with the right edge, like a sidebar
        rr(x, y, 1, h, 0, LINE)
        if _minimised(area or context.area):
            rr(x, y, w, 1, 0, LINE)
    else:
        card(x, y, w, h, 12 * s, PANEL, LINE)
    top = y + h

    # header: badge, name, version, minimise, settings
    bx, by = x + PAD * s, top - PAD * s - 30 * s
    c.hit(x, by - 8 * s, w, top - (by - 8 * s), ("panel_head",), clipped=False)   # drag the panel by its header
    if not image("mako_badge", bx, by, 30 * s, 30 * s):     # the shark logo; a plain badge until it loads
        rr(bx, by, 30 * s, 30 * s, 8 * s, hexc("1fa2e8"))
        text(bx + 15 * s, by + 10.5 * s, "M", 11 * s, (1, 1, 1, 1), 'C', bold=True)
    text(bx + 40 * s, by + 16 * s, "Mako Mesh", 13.5 * s, TXT, bold=True)
    from . import support as SUP
    upd_state = _update_card_state()
    if upd_state is None:
        text(bx + 40 * s, by + 3 * s, f"v{_version()} · hard surface & organic", 9 * s, MUTED)
    else:
        _header_update_text(bx + 40 * s, by + 3 * s, s, upd_state)
    gx = x + w - PAD * s - 26 * s
    _header_update_button(c, gx - 3 * 32 * s, by + 2 * s, s)
    _header_reset_button(c, gx - 4 * 32 * s, by + 2 * s, s)
    for i, (act, glyph) in enumerate(((("gear",), "gear"), (("min",), "min"), (("dock",), "dock"))):
        ax = gx - i * 32 * s
        hov = c.hit(ax, by + 2 * s, 26 * s, 26 * s, act, clipped=False)
        card(ax, by + 2 * s, 26 * s, 26 * s, 7 * s, HOVER if hov else CARD, LINE)
        if hov:
            state["tip"] = {"gear": ("Preferences", "Mako add-on preferences"),
                            "min": ("Minimise", "Keep only the top of the panel"),
                            "dock": ("Float" if docked else "Dock right",
                                     "Let the panel float next to the navigation gizmo" if docked else
                                     "Fix the panel to the right edge, full height")}[glyph] + (ax, by)
        if glyph == "dock":
            col = TXT if hov else MUTED
            ox, oy = ax + 7 * s, by + 9 * s
            card(ox, oy, 12 * s, 12 * s, 2 * s, CARD if not hov else HOVER, col, 1.2 * s)
            rr(ox + 7 * s, oy, 5 * s, 12 * s, 2 * s, col if docked else hexc("ffffff", 0.0))
            if not docked:
                rr(ox + 7 * s, oy + 1.2 * s, 1.2 * s, 9.6 * s, 0, col)
            continue
        if glyph == "gear":
            _gear(ax + 13 * s, by + 15 * s, 6 * s, MUTED if not hov else TXT)
        else:
            col = MUTED if not hov else TXT
            if _minimised(area or context.area):
                chevron(ax + 13 * s, by + 15 * s, 4 * s, col, True)
            else:
                rr(ax + 8 * s, by + 14.5 * s, 10 * s, 1.5 * s, 0, col)
    yy = by - 12 * s
    hline(x + 1, x + w - 1, yy, LINE)
    if upd_state is not None:
        _draw_fin_line(x + 12 * s, x + w - 12 * s, yy, s, upd_state)
    if SUP.update.pop("announce", False):       # the user asked: say what the check found
        toast(f"Mako {SUP.update['version']} is available" if SUP.update["state"] == "available"
              else f"Mako is up to date ({_version()})")
    if upd_state is None and SUP.update["state"] in {"available"} and not state.get("upd_hide"):
        bh_ = 30 * s
        yy -= 8 * s + bh_
        inst = SUP.update["state"] == "installed"
        card(x + PAD * s, yy, w - 2 * PAD * s, bh_, 8 * s, hexc("10241a"), hexc("34d399", 0.7))
        text(x + PAD * s + 12 * s, yy + 11 * s,
             "Restart Blender to finish the update" if inst else f"Mako {SUP.update['version']} is available",
             9.5 * s, TXT, bold=True)
        if not inst:
            ux = x + w - PAD * s - 92 * s
            uh = c.hit(ux, yy + 5 * s, 64 * s, 20 * s, ("update",), clipped=False)
            card(ux, yy + 5 * s, 64 * s, 20 * s, 6 * s, hexc("34d399") if uh else hexc("1f6b4a"), hexc("34d399"))
            text(ux + 32 * s, yy + 11 * s, "Update", 9 * s, (1, 1, 1, 1), 'C', bold=True)
            if uh:
                state["tip"] = ("Update Mako", SUP.update.get("notes") or "Download and install the new version",
                                ux, yy)
        xh = c.hit(x + w - PAD * s - 22 * s, yy + 7 * s, 16 * s, 16 * s, ("update_hide",), clipped=False)
        text(x + w - PAD * s - 14 * s, yy + 10 * s, "×", 11 * s, TXT if xh else MUTED, 'C')
        yy -= 2 * s

    # section tabs, with their names: click shows that section below, Shift+click adds or removes one
    order = section_order()
    if ui.tab_rail:
        if _minimised(area or context.area):
            _layout_store(key, region, box, c, None)
            if tip:
                _draw_tip(c, x, s)
            return _layout.get(key)
        _draw_rail(c, order, x + w - RAIL * s, y, RAIL * s, yy, s)
        w = w - RAIL * s
        t = (w - 2 * PAD * s - 7 * 5 * s) / 8      # favourite slots
    else:
        yy = _draw_tab_rows(c, order, x, yy, s)
        t = _tab_size(s)
    if _minimised(area or context.area):
        _layout_store(key, region, box, c, None)
        if tip:
            _draw_tip(c, x, s)
        return _layout.get(key)

    # search
    yy -= 10 * s
    sh_ = 32 * s
    hov = c.hit(x + PAD * s, yy - sh_, w - 2 * PAD * s, sh_, ("search",), clipped=False)
    card(x + PAD * s, yy - sh_, w - 2 * PAD * s, sh_, 8 * s, CARD_HI if hov else CARD, LINE_HI if hov else LINE)
    image("search", x + PAD * s + 10 * s, yy - sh_ + 9 * s, 14 * s, 14 * s, 0.8)
    text(x + PAD * s + 32 * s, yy - sh_ + 11 * s, "Search tools…", 10.5 * s, MUTED)
    kx = x + w - PAD * s - 8 * s
    kw_ = tw("Ctrl+Shift+Space", 8 * s) + 12 * s
    card(kx - kw_, yy - sh_ + 8 * s, kw_, 16 * s, 4 * s, PANEL, LINE)
    text(kx - kw_ / 2, yy - sh_ + 12.5 * s, "Ctrl+Shift+Space", 8 * s, DIM, 'C')
    yy -= sh_ + 14 * s

    # favourites
    from . import library as L
    favs = L.favourites(context)
    if not any(e is not None for e in favs):
        fh = 26 * s
        state["_has_favs"] = False
        dragging = bool(state.get("drag_tool"))
        lw_ = tw("Load…", 8 * s) + 14 * s
        if dragging:
            _drop_glow(x + PAD * s, yy - fh, w - 2 * PAD * s, fh, s)
        hov = _dashed_button(c, x + PAD * s, yy - fh, w - 2 * PAD * s - (0 if dragging else lw_), fh, "", ("favadd",), s)
        text(x + PAD * s + (w - 2 * PAD * s - (0 if dragging else lw_)) / 2, yy - fh + 9 * s,
             "Drop it here to make it a favorite" if dragging else "+  Add favorites · or drag a tool here", 9 * s,
             TXT if hov or dragging else DIM, 'C')
        if not dragging:
            _fav_file_buttons(c, x + w - PAD * s + 2 * s, yy - fh + 9 * s, s)
        yy -= fh + 12 * s
        favs = None
    if favs is not None:
        yy = _draw_favs(c, favs, x, yy, w, t, s)
    hline(x + 1, x + w - 1, yy, LINE)

    # scrolling sections
    return _draw_scroll(context, c, region, box, key, x, y, w, yy, order, s, tip)


def _drop_index(places, sec, y):
    """Where a dragged section lands: the number of other sections whose middle is above the mouse."""
    return sum(1 for k, top, bot in places if k != sec and (top + bot) / 2 > y)


def _fav_file_buttons(c, x_right, y, s, size=None, pill=False):
    """Small Save… / Load… links, right-aligned at x_right."""
    fs = size or 8 * s
    for name, act, tipt in (("Load…", ("fav_load",), ("Load Favorites", "Favorites from a file saved with Save…")),
                            ("Save…", ("fav_save",), ("Save Favorites", "Your favorites to a file: another computer, or sets per job"))):
        if name == "Save…" and not state.get("_has_favs"):
            continue
        wd = tw(name, fs) + 8 * s
        hov = c.hit(x_right - wd, y - 3 * s, wd, 13 * s, act, clipped=False)
        if pill:          # a small tab over the gap: reads as a button, not as stray text against the Pivot box
            card(x_right - wd, y - 3.5 * s, wd, 13 * s, 6.5 * s, HOVER if hov else CARD2, LINE_HI if hov else LINE)
            text(x_right - wd / 2, y, name, fs, TXT if hov else MUTED, 'C')
        else:
            text(x_right - 4 * s, y, name, fs, TXT if hov else MUTED, 'R')
        if hov:
            state["tip"] = tipt + (x_right - wd, y - 3 * s)
            state["tip_fast"] = True
        x_right -= wd + 2 * s


def _drop_glow(x, y, w, h, s):
    """Dashed-looking highlight of where a dragged tool can be dropped."""
    rr(x - 3 * s, y - 3 * s, w + 6 * s, h + 6 * s, 10 * s, (*ACC[:3], 0.10))
    _box_outline(x - 3 * s, y - 3 * s, w + 6 * s, h + 6 * s, (*ACC[:3], 0.9))


def _draw_favs(c, favs, x, yy, w, t, s):
    state["_has_favs"] = True
    text(x + PAD * s, yy, "FAVORITES · KEYS 1–8", 8 * s, DIM, spacing=1.2 * s)
    _fav_file_buttons(c, x + w - PAD * s, yy, s)
    yy -= 8 * s
    if state.get("drag_tool"):
        _drop_glow(x + PAD * s, yy - t, 8 * t + 35 * s, t, s)
    for i in range(8):
        fx = x + PAD * s + i * (t + 5 * s)
        fy = yy - t
        if i < len(favs) and favs[i] is not None:
            e = favs[i]
            hov = c.hit(fx, fy, t, t, ("fav", i), clipped=False)
            card(fx, fy, t, t, 8 * s, CARD_HI if hov else CARD, LINE_HI if hov else LINE)
            if not (e[3] and image(e[3], fx + t * 0.24, fy + t * 0.26, t * 0.52, t * 0.52)):
                word = e[1].split()[-1][:5]      # a tool with no icon (Apply Scale…): its word
                text(fx + t / 2, fy + t / 2 - 3 * s, word, 7.5 * s, TXT, 'C', bold=True)
            if state.get("drag_tool") and hov:
                rr(fx, fy, t, t, 8 * s, (*ACC[:3], 0.35))
            if hov and not state.get("drag_tool"):
                state["tip"] = (e[1], f"{e[2]} · key {i + 1} · × or right-click: remove · drag to reorder",
                                fx, fy, (e[4], e[5]))
                xr = 6.5 * s                     # the remove button, on the top right corner (away from the middle)
                xcx, xcy = fx + t - 2 * s, fy + t - 2 * s
                xh = c.hit(xcx - xr, xcy - xr, 2 * xr, 2 * xr, ("fav_del", i), clipped=False)
                card(xcx - xr, xcy - xr, 2 * xr, 2 * xr, xr, hexc("e5484d") if xh else CARD2,
                     hexc("e5484d") if xh else LINE, 1.0 * s)
                _xmark(xcx, xcy, 2.4 * s, (1, 1, 1, 1) if xh else MUTED, 1.25 * s)
                if xh:
                    state["tip"] = ("Remove from favorites", e[1], fx, fy)
        else:
            hov = c.hit(fx, fy, t, t, ("favadd", i), clipped=False)
            card(fx, fy, t, t, 8 * s, (*ACC[:3], 0.3) if hov and state.get("drag_tool") else PANEL,
                 LINE_HI if hov else LINE)
            text(fx + t / 2, fy + t / 2 - 5 * s, "+", 13 * s, MUTED if hov else DIM, 'C')
        text(fx + t - 4 * s, fy + 3 * s, str(i + 1), 7 * s, DIM, 'R')
    return yy - t - 12 * s


# ---------------------------------------------------------------------------
# Pivot: origin, 3D cursor and mirror together, always at hand (they are used together: set the origin,
# then mirror around it)
# ---------------------------------------------------------------------------
PIVOT_ROWS = (
    ("ORIGIN", [("origem", "modpro.origin", m) for m in ("CENTER", "BASE", "TOP", "CURSOR", "SELECTION", "WORLD")]),
    ("CURSOR", [("origem", "modpro.cursor", m) for m in ("CENTER", "ORIGIN", "SELECTION", "WORLD")]),
)
PIVOT_MIRROR = [("simetria", "modpro.mirror", a) for a in ("X", "Y", "Z")]


def _pivot_on(context):
    ui = context.window_manager.modpro_ui
    return getattr(ui, "pivot_bar", True) and context.active_object is not None


MIRROR_SPACES = (("SELF", "Local", "Mirror around the part's own origin and axes"),
                 ("WORLD", "World", "Mirror around the world origin, on the world axes"),
                 ("CURSOR", "Cursor", "Mirror around the 3D cursor"),
                 ("ACTIVE", "Active", "Mirror the selected parts around the active one (select it last)"))


APPLY_BTNS = (("Loc", "Apply Location", "Origin goes to the world origin; the part stays where it is", dict(location=True, rotation=False, scale=False)),
              ("Rot", "Apply Rotation", "Rotation becomes 0; the part keeps its look", dict(location=False, rotation=True, scale=False)),
              ("Scale", "Apply Scale", "Scale becomes 1 (bevels and modifiers then behave evenly)", dict(location=False, rotation=False, scale=True)),
              ("All", "Apply All Transforms", "Location, rotation and scale at once", dict(location=True, rotation=True, scale=True)))
SHADE_BTNS = (("WIREFRAME", "Wire", "Wireframe shading"), ("SOLID", "Solid", "Solid shading"),
              ("MATERIAL", "Mat", "Material preview"), ("RENDERED", "Render", "Rendered shading"))


def _view_space(context, key=None):
    area = None
    if key is not None:
        area, _r = _area_region(context, key)
    if area is None:
        area = context.area
    if area is None or area.type != 'VIEW_3D':
        return None
    return area.spaces.active


def _view_state(context):
    sp = _view_space(context)
    if sp is None:
        return None
    return sp.shading.type, sp.overlay.show_wireframes, _xray_on(sp)


def _xray_on(sp):
    """X-ray as it really acts now: Wireframe shading has its own switch (on by default in Blender, which is
    why clicks there pick faces at the back)."""
    sh = sp.shading
    return sh.show_xray_wireframe if sh.type == 'WIREFRAME' else sh.show_xray


def _set_xray(sp, on):
    sh = sp.shading
    if sh.type == 'WIREFRAME':
        sh.show_xray_wireframe = on
    else:
        sh.show_xray = on


SELECT_BTNS = (("VISIBLE", "Visible only", "Clicks and box select pick only what you see: the faces at the back "
                "are left alone (X-Ray off, in Solid and in Wire)"),
               ("THROUGH", "Through", "Clicks and box select go through the part and pick the back too (X-Ray on)"))


def _pivot_height(s):
    edit = getattr(bpy.context, "mode", "") == 'EDIT_MESH'
    return (10 if edit else 9) * 30 * s + 14 * s


GIZMO_BTNS = (("FIT", "Fit", "Rebuild the gizmo from the selected points: X along them, Z across their plane. "
               "Then S and an axis twice scales on it (0 = flat)"),
              ("NORMAL", "Normal", "Blender's Normal axes"),
              ("LOCAL", "Local", "The part's own axes"),
              ("GLOBAL", "Global", "The world axes"))


ALIGN_ANCHORS = (("MIN", "Min", "Line up their low sides (left, front, bottom)"),
                 ("CENTER", "Mid", "Line up their centers"),
                 ("MAX", "Max", "Line up their high sides (right, back, top)"))
AXIS_WORDS = {"X": "side to side", "Y": "front to back (depth)", "Z": "up and down"}


def _pivot_tile(context, sec, idname, val):
    rec = _cache_rec(context, sec)
    if not rec or not rec.get("ready"):
        return None
    for g in rec["groups"]:
        for t in g[-1]:
            p = t.get("props", {})
            if t.get("idname") == idname and val in (p.get("mode"), p.get("axis")):
                return t
    return None


def _draw_pivot(context, c, x, top, w, s):
    h = _pivot_height(s)
    y = top - h
    card(x, y, w, h, 10 * s, CARD2, LINE)
    bw, gap, lab = 26 * s, 4 * s, 52 * s
    ry = top - 8 * s - bw
    edit = context.mode == 'EDIT_MESH'
    rows = PIVOT_CLASSIC_EDIT if edit else PIVOT_CLASSIC
    for r, name in enumerate(rows):
        PIVOT_ROW[name](context, c, x, ry - r * (bw + 4 * s), w, bw, gap, lab, s)
    return y


# the classic Pivot card's rows, top to bottom (Edit Mode swaps Align / Spread for Flatten / Local / Gizmo)
PIVOT_CLASSIC = ("ORIGIN", "CURSOR", "MIRROR", "AROUND", "APPLY", "VIEW", "SELECT", "ALIGN", "SPREAD")
PIVOT_CLASSIC_EDIT = ("ORIGIN", "CURSOR", "MIRROR", "AROUND", "APPLY", "VIEW", "SELECT", "FLATTEN", "LOCAL", "GIZMO")


def _row_label(c, x, rowy, label, s):
    text(x + 10 * s, rowy + 9 * s, label, 7.5 * s, MUTED, spacing=0.8 * s)


def _pv_row_origin(context, c, x, rowy, w, bw, gap, lab, s, which=0):
    label, items = PIVOT_ROWS[which]
    _row_label(c, x, rowy, label, s)
    bx = x + 10 * s + lab
    for sec_, idn, v in items:
        bx = _pivot_button(c, _pivot_tile(context, sec_, idn, v), bx, rowy, bw, s) + gap


def _pv_row_cursor(context, c, x, rowy, w, bw, gap, lab, s):
    _pv_row_origin(context, c, x, rowy, w, bw, gap, lab, s, which=1)


def _pv_row_mirror(context, c, x, rowy, w, bw, gap, lab, s):
    """Mirror X Y Z, then Bisect / Flip Side as on/off chips."""
    _row_label(c, x, rowy, "MIRROR", s)
    bx = x + 10 * s + lab
    from .hs_tools import find_mirror
    ob = context.active_object
    mm = find_mirror(ob) if ob is not None else None
    for i_, (sec_, idn, v) in enumerate(PIVOT_MIRROR):
        on_ = bool(mm and mm.use_axis[i_])
        if on_:
            card(bx, rowy, bw, bw, 6 * s, hexc(SEC_HEX["simetria"], 0.22), hexc(SEC_HEX["simetria"], 0.9), 1.3 * s)
        bx = _pivot_button(c, _pivot_tile(context, sec_, idn, v), bx, rowy, bw, s, letter=v, on=on_) + gap
    ui = context.window_manager.modpro_ui
    bx += 6 * s
    tw2 = (x + w - 10 * s - bx - gap) / 2
    for name_, key_, on_, desc_ in (("Bisect", "bisect", ui.mirror_bisect, "Cut away what crosses the mirror plane"),
                                    ("Flip", "flip", bool(mm and any(mm.use_bisect_flip_axis)),
                                     "Keep the other side of the part (the mirror copies it instead)")):
        hov = c.hit(bx, rowy, tw2, bw, ("mirror_opt", key_))
        col_ = hexc(SEC_HEX["simetria"])
        card(bx, rowy, tw2, bw, 6 * s, (*col_[:3], 0.22) if on_ else (HOVER if hov else CARD),
             (*col_[:3], 0.8) if on_ else LINE)
        text(bx + tw2 / 2, rowy + bw / 2 - 3.5 * s, name_, 8.5 * s, (1, 1, 1, 1) if on_ else (TXT if hov else MUTED), 'C', bold=on_)
        if hov:
            state["tip"] = (name_ + (" (on)" if on_ else " (off)"), desc_, bx, rowy)
            state["tip_fast"] = True
        bx += tw2 + gap


def _segments_row(c, sx, rowy, sw, bw, items, cur, act, col, tipf, s):
    """A segmented control: one of items (value, name, desc) is on."""
    card(sx, rowy, sw, bw, 6 * s, CARD, LINE)
    seg = sw / len(items)
    for k, (val, name, desc) in enumerate(items):
        gx = sx + k * seg
        hov = c.hit(gx, rowy, seg, bw, (act, val))
        on = cur == val
        if on:
            card(gx + 2 * s, rowy + 2 * s, seg - 4 * s, bw - 4 * s, 5 * s, (*col[:3], 0.22), (*col[:3], 0.8))
        elif hov:
            card(gx + 2 * s, rowy + 2 * s, seg - 4 * s, bw - 4 * s, 5 * s, HOVER, LINE)
        text(gx + seg / 2, rowy + bw / 2 - 3.5 * s, name, 8.5 * s, (1, 1, 1, 1) if on else (TXT if hov else MUTED), "C", bold=on)
        if hov:
            state["tip"] = tipf(name, desc) + (gx, rowy)
            state["tip_fast"] = True


def _pv_row_around(context, c, x, rowy, w, bw, gap, lab, s):
    _row_label(c, x, rowy, "AROUND", s)
    ui = context.window_manager.modpro_ui
    sx = x + 10 * s + lab
    col = hexc(SEC_HEX["simetria"])
    col = (*col[:3], 1.0)
    card(sx, rowy, x + w - 10 * s - sx, bw, 6 * s, CARD, LINE)
    seg = (x + w - 10 * s - sx) / len(MIRROR_SPACES)
    for k, (val, name, desc) in enumerate(MIRROR_SPACES):
        gx = sx + k * seg
        hov = c.hit(gx, rowy, seg, bw, ("mirror_space", val))
        on = ui.mirror_pivot == val
        if on:
            card(gx + 2 * s, rowy + 2 * s, seg - 4 * s, bw - 4 * s, 5 * s, hexc(SEC_HEX["simetria"], 0.22), hexc(SEC_HEX["simetria"], 0.7))
        elif hov:
            card(gx + 2 * s, rowy + 2 * s, seg - 4 * s, bw - 4 * s, 5 * s, HOVER, LINE)
        text(gx + seg / 2, rowy + bw / 2 - 3.5 * s, name, 8.5 * s, (1, 1, 1, 1) if on else (TXT if hov else MUTED), "C", bold=on)
        if hov:
            state["tip"] = (f"Mirror: {name}", desc, gx, rowy)
            state["tip_fast"] = True


def _pv_row_apply(context, c, x, rowy, w, bw, gap, lab, s):
    _row_label(c, x, rowy, "APPLY", s)
    bx = x + 10 * s + lab
    aw = (x + w - 10 * s - bx - 3 * gap) / len(APPLY_BTNS)
    ok = context.mode == 'OBJECT'
    for lab_, title, desc, props in APPLY_BTNS:
        hov = c.hit(bx, rowy, aw, bw, ("op", "object.transform_apply", props, ok, title))
        card(bx, rowy, aw, bw, 6 * s, HOVER if hov and ok else CARD, hexc(SEC_HEX["origem"], 0.6) if hov and ok else LINE)
        text(bx + aw / 2, rowy + bw / 2 - 3.5 * s, lab_, 9 * s, (TXT if hov else MUTED) if ok else DIM, 'C', bold=lab_ == "All")
        if hov:
            state["tip"] = (title, desc if ok else "Object Mode only", bx, rowy)
            state["tip_fast"] = True
        bx += aw + gap


def _pv_row_view(context, c, x, rowy, w, bw, gap, lab, s):
    """How the viewport shows the geometry: shading, wireframe overlay, X-ray."""
    _row_label(c, x, rowy, "VIEW", s)
    vs = _view_state(context) or ("SOLID", False, False)
    bx = x + 10 * s + lab
    tgw = 46 * s
    sw = x + w - 10 * s - bx - 2 * (tgw + gap)
    vcol = hexc(SEC_HEX["visual"])
    card(bx, rowy, sw, bw, 6 * s, CARD, LINE)
    seg = sw / len(SHADE_BTNS)
    for k, (val, name, desc) in enumerate(SHADE_BTNS):
        gx = bx + k * seg
        hov = c.hit(gx, rowy, seg, bw, ("shade", val))
        on = vs[0] == val
        if on:
            card(gx + 2 * s, rowy + 2 * s, seg - 4 * s, bw - 4 * s, 5 * s, (*vcol[:3], 0.25), (*vcol[:3], 0.8))
        elif hov:
            card(gx + 2 * s, rowy + 2 * s, seg - 4 * s, bw - 4 * s, 5 * s, HOVER, LINE)
        text(gx + seg / 2, rowy + bw / 2 - 3.5 * s, name, 8.5 * s, (1, 1, 1, 1) if on else (TXT if hov else MUTED), 'C', bold=on)
        if hov:
            state["tip"] = (desc, "Z also switches it", gx, rowy)
            state["tip_fast"] = True
    bx += sw + gap
    _view_toggles(c, bx, rowy, tgw, bw, gap, vs, s)


def _view_toggles(c, bx, rowy, tgw, bw, gap, vs, s, which=("wire", "xray")):
    vcol = hexc(SEC_HEX["visual"])
    for flag, name, title, desc, on in (("wire", "Edges", "Wireframe Overlay", "Shows the edges of every part on top of the shading", vs[1]),
                                         ("xray", "X-Ray", "X-Ray", "See and select through the parts (Alt+Z)", vs[2])):
        if flag not in which:
            continue
        hov = c.hit(bx, rowy, tgw, bw, ("view_toggle", flag))
        card(bx, rowy, tgw, bw, 6 * s, (*vcol[:3], 0.25) if on else (HOVER if hov else CARD),
             (*vcol[:3], 0.8) if on else LINE)
        text(bx + tgw / 2, rowy + bw / 2 - 3.5 * s, name, 8.5 * s, (1, 1, 1, 1) if on else (TXT if hov else MUTED), 'C', bold=on)
        if hov:
            state["tip"] = (title, desc, bx, rowy)
            state["tip_fast"] = True
        bx += tgw + gap
    return bx


def _pv_row_select(context, c, x, rowy, w, bw, gap, lab, s):
    """What a click or a box selects: only the visible side, or through the part."""
    _row_label(c, x, rowy, "SELECT", s)
    vs = _view_state(context) or ("SOLID", False, False)
    bx = x + 10 * s + lab
    _segments_row(c, bx, rowy, x + w - 10 * s - bx, bw, SELECT_BTNS, "THROUGH" if vs[2] else "VISIBLE", "select_mode",
                  hexc(SEC_HEX["editar"]), lambda n, d: (f"Select: {n}", d), s)


def _arrange_ok(context):
    edit = context.mode == 'EDIT_MESH'
    return edit or (context.mode == 'OBJECT' and len([o for o in context.selected_objects]) >= 2)


def _axis_btn(context, c, bx, rowy, bw, gap, ax, on, act, title, desc, s):
    ok = _arrange_ok(context)
    hov = c.hit(bx, rowy, bw, bw, act)
    col_ = {"X": (0.95, 0.33, 0.38, 1), "Y": (0.55, 0.83, 0.25, 1), "Z": (0.33, 0.55, 0.98, 1)}[ax]
    if on:
        card(bx, rowy, bw, bw, 6 * s, (*col_[:3], 0.25), (*col_[:3], 0.9), 1.3 * s)
    else:
        card(bx, rowy, bw, bw, 6 * s, HOVER if hov and ok else CARD, (*col_[:3], 0.6) if hov and ok else LINE)
    text(bx + bw / 2, rowy + bw / 2 - 3.5 * s, ax, 9 * s, (1, 1, 1, 1) if on else (col_ if ok else DIM), 'C', bold=True)
    if hov:
        state["tip"] = (title, desc if ok else "Select two or more parts in Object Mode", bx, rowy)
        state["tip_fast"] = True
    return bx + bw + gap


def _anchor_row(context, c, bx, rowy, sw, bw, s, tipf):
    ui = context.window_manager.modpro_ui
    _segments_row(c, bx, rowy, sw, bw, ALIGN_ANCHORS, ui.align_anchor, "align_anchor", hexc(SEC_HEX["origem"]), tipf, s)


def _pv_row_align(context, c, x, rowy, w, bw, gap, lab, s):
    """ALIGN: line the selected parts up on X / Y / Z (low sides, centres, high sides) on the active one."""
    ui = context.window_manager.modpro_ui
    _row_label(c, x, rowy, "ALIGN", s)
    bx = x + 10 * s + lab
    for ax, on in (("X", ui.align_x), ("Y", ui.align_y), ("Z", ui.align_z)):
        bx = _axis_btn(context, c, bx, rowy, bw, gap, ax, on, ("align_axis", ax), f"Align {ax}",
                       f"Line the selected parts up {AXIS_WORDS[ax]}, on the active one (click again: back)", s)
    bx += 6 * s
    _anchor_row(context, c, bx, rowy, x + w - 10 * s - bx, bw, s, lambda n, d: (f"Align by: {n}", d))


def _pv_row_spread(context, c, x, rowy, w, bw, gap, lab, s):
    """SPREAD: lay them in a row along an axis with a gap you drag; ↺ puts them back where they started."""
    ui = context.window_manager.modpro_ui
    acol = hexc(SEC_HEX["origem"])
    _row_label(c, x, rowy, "SPREAD", s)
    bx = x + 10 * s + lab
    for ax in ("X", "Y", "Z"):
        bx = _axis_btn(context, c, bx, rowy, bw, gap, ax, ui.spread_axis == ax, ("spread_axis", ax), f"Spread along {ax}",
                       f"Lay the selected parts in a row {AXIS_WORDS[ax]}, the gap between them set on the right "
                       "(click again: back)", s)
    bx += 6 * s
    rw_ = bw
    gw = x + w - 10 * s - bx - rw_ - gap
    hov = c.hit(bx, rowy, gw, bw, ("gap_drag",))
    dragging = state.get("gap_dragging")
    card(bx, rowy, gw, bw, 6 * s, HOVER if (hov or dragging) else CARD, (*acol[:3], 0.8) if dragging else LINE)
    # the value, with small arrows that say "drag me"
    unit = context.scene.unit_settings
    val = bpy.utils.units.to_string(unit.system, 'LENGTH', ui.spread_gap * unit.scale_length, precision=3) \
        if unit.system != 'NONE' else f"{ui.spread_gap:.3f}"
    text(bx + 8 * s, rowy + bw / 2 - 3.5 * s, "Gap", 8 * s, MUTED)
    text(bx + gw / 2 + 8 * s, rowy + bw / 2 - 3.5 * s, val, 9 * s, TXT, 'C', bold=True)
    text(bx + gw - 9 * s, rowy + bw / 2 - 3.5 * s, "‹›", 9 * s, DIM if not hov else TXT, 'C')
    if hov and not dragging:
        state["tip"] = ("Gap", "Drag left / right to change the space between the parts (Ctrl: fine, "
                        "Shift: steps) · double-click: 0", bx, rowy)
        state["tip_fast"] = True
    bx += gw + gap
    hov = c.hit(bx, rowy, rw_, bw, ("arrange_reset",))
    card(bx, rowy, rw_, bw, 6 * s, HOVER if hov else CARD, LINE)
    cx_, cy_, rad = bx + rw_ / 2, rowy + bw / 2, 5 * s
    arc = [(cx_ + rad * math.cos(t_), cy_ + rad * math.sin(t_)) for t_ in [math.radians(70 + i * 16) for i in range(18)]]
    _aa_line(arc, TXT if hov else MUTED, 1.5 * s, closed=False)
    ex_, ey_ = arc[0]
    _aa_line([(ex_ - 3 * s, ey_ + 1.5 * s), (ex_, ey_), (ex_ - 1.1 * s, ey_ - 3 * s)], TXT if hov else MUTED, 1.5 * s, closed=False)
    if hov:
        state["tip"] = ("Put back", "The parts go back where they were before you aligned or spread them", bx, rowy)
        state["tip_fast"] = True


def _pv_row_flatten(context, c, x, rowy, w, bw, gap, lab, s):
    """Edit Mode: press the selected points flat onto one plane, like scaling them to 0 on one axis (Maya's
    trick), without needing the right axis set up. Each one is a History step."""
    acol = hexc(SEC_HEX["origem"])
    _row_label(c, x, rowy, "FLATTEN", s)
    bx = x + 10 * s + lab
    # Auto / View are two buttons wide when there is room (narrow panels: what is left after X Y Z)
    wide = min(bw * 2 + gap, (x + w - 10 * s - bx - 6 * s - 3 * (bw + gap)) / 2 - gap)
    for val, name, desc in (("AUTO", "Auto", "Onto the plane the points lie closest to: no axis needed (for a row "
                             "across a part, its ups and downs are flattened)"),
                            ("VIEW", "View", "Flat in depth, as you see them now: like scaling to 0 on the depth "
                             "axis")):
        hov = c.hit(bx, rowy, wide, bw, ("flat", val))
        card(bx, rowy, wide, bw, 6 * s, HOVER if hov else CARD, (*acol[:3], 0.8) if hov else LINE)
        text(bx + wide / 2, rowy + bw / 2 - 3.5 * s, name, 8.5 * s, TXT if hov else MUTED, 'C', bold=hov)
        if hov:
            state["tip"] = (f"Flatten: {name}", desc, bx, rowy)
            state["tip_fast"] = True
        bx += wide + gap
    bx += 6 * s
    for ax in ("X", "Y", "Z"):
        bx = _axis_btn(context, c, bx, rowy, bw, gap, ax, False, ("flat", ax), f"Flatten on world {ax}",
                       f"The selected points all get the same {ax} (world): like scaling to 0 on {ax}. "
                       "Min / Mid / Max below: at which level", s)


def _pv_row_local(context, c, x, rowy, w, bw, gap, lab, s):
    """LOCAL: the part's own axes, + the level."""
    _row_label(c, x, rowy, "LOCAL", s)
    bx = x + 10 * s + lab
    for ax in ("X", "Y", "Z"):
        bx = _axis_btn(context, c, bx, rowy, bw, gap, ax, False, ("flat", "L" + ax), f"Flatten on local {ax}",
                       f"Flat across the part's own {ax} axis (it turns with the part)", s)
    bx += 6 * s
    _anchor_row(context, c, bx, rowy, x + w - 10 * s - bx, bw, s,
                lambda n, d: (f"Level: {n}", "Where the flattened points end up: at the lowest point, the "
                              "middle or the highest"))


def _pv_row_gizmo(context, c, x, rowy, w, bw, gap, lab, s):
    """GIZMO: the axes the move / scale gizmo uses; Fit rebuilds them from the selected points."""
    _row_label(c, x, rowy, "GIZMO", s)
    slot = context.scene.transform_orientation_slots[0]
    curg = "FIT" if slot.type not in {'GLOBAL', 'LOCAL', 'NORMAL'} else slot.type
    sx = x + 10 * s + lab
    _segments_row(c, sx, rowy, x + w - 10 * s - sx, bw, GIZMO_BTNS, curg, "gizmo", hexc(SEC_HEX["editar"]),
                  lambda n, d: (f"Gizmo: {n}", d), s)


PIVOT_ROW = {"ORIGIN": _pv_row_origin, "CURSOR": _pv_row_cursor, "MIRROR": _pv_row_mirror, "AROUND": _pv_row_around,
             "APPLY": _pv_row_apply, "VIEW": _pv_row_view, "SELECT": _pv_row_select, "ALIGN": _pv_row_align,
             "SPREAD": _pv_row_spread, "FLATTEN": _pv_row_flatten, "LOCAL": _pv_row_local, "GIZMO": _pv_row_gizmo}


def _pivot_button(c, t, bx, by, bw, s, letter=None, on=False):
    if t is None:
        return bx + bw
    ok = t.get("enabled", True)
    hov = c.hit(bx, by, bw, bw, ("op", t["idname"], t["props"], ok,
                                 t["text"] if not letter else f"Mirror {letter}", t.get("icon"), "simetria" if letter else "origem"))
    sec_col = SEC_HEX["simetria"]
    vn = None
    if A2.on():           # the A2 panel: the Pivot buttons' colours (amber tools, red / green / blue axes), vector icons
        from . import vicons as VI
        sec_col = A2.AXIS_HEX.get(letter, sec_col) if letter else A2.TOOL_HEX
        vn = None if letter else VI.for_tile(t.get("icon"), t["text"])
    if not on:
        card(bx, by, bw, bw, 6 * s, HOVER if hov and ok else CARD, hexc(sec_col, 0.6) if hov and ok else LINE)
    a = 1.0 if ok else 0.4
    if letter:
        text(bx + bw / 2, by + bw / 2 - 4 * s, letter, 10 * s, (*hexc(sec_col)[:3], a), 'C', bold=True)
    elif not (vn and A2._icon(vn, bx + bw / 2, by + bw / 2, 14 * s, hexc(sec_col, a))):
        image(t["icon"], bx + 5 * s, by + 5 * s, bw - 10 * s, bw - 10 * s, a)
    if hov:
        name = t["text"] if not letter else f"Mirror {letter}"
        group = "Origin to" if t["idname"] == "modpro.origin" else ("3D Cursor to" if t["idname"] == "modpro.cursor" else "")
        state["tip"] = (f"{group} {name}".strip(), "" if ok else "Not available now (needs a selection in Edit Mode)",
                        bx, by, (t["idname"], t["props"]))
        state["tip_fast"] = True
    return bx + bw


def _draw_scroll(context, c, region, box, key, x, y, w, yy, order, s, tip=True):
    # pinned: the part you're editing (its Settings and History) stays at the top; only the tools below scroll
    has_live = live_settings(context.active_object) is not None
    has_hist = _hist_obj(context) is not None
    has_pivot = _pivot_on(context)
    live_h = (_live_height(context, s) + 8 * s) if has_live else 0
    hist_h = (40 * s + _history_height(context, w - 2 * PAD * s, s) + 8 * s) if has_hist else 0
    piv_h = (_pivot_height(s) + 8 * s) if has_pivot else 0
    hud_off = context.active_object is not None and not context.window_manager.modpro_ui.hud_enabled
    piv_h += (26 * s + 6 * s) if hud_off else 0
    avail = yy - y
    pin_live = has_live and live_h + hist_h + piv_h <= avail * 0.6     # a tall Settings card scrolls instead
    if pin_live or has_hist or has_pivot or hud_off:
        c.clip = None
        py = yy - 10 * s
        if hud_off:     # balloons hidden: say so, one click brings them back
            bx_, bw_ = x + PAD * s, w - 2 * PAD * s
            hov = c.hit(bx_, py - 26 * s, bw_, 26 * s, ("hud_on",))
            amber = hexc("f5a524")
            card(bx_, py - 26 * s, bw_, 26 * s, 8 * s, hexc("f5a524", 0.16) if hov else hexc("f5a524", 0.08), hexc("f5a524", 0.5))
            text(bx_ + 12 * s, py - 17 * s, "Balloons are hidden", 9 * s, amber, bold=True)
            text(bx_ + bw_ - 12 * s, py - 17 * s, "Show them", 9 * s, TXT if hov else amber, 'R')
            if hov:
                state["tip"] = ("Show the balloons", "The boxes with the parameters (size, segments…) of what you just made", bx_, py - 26 * s)
                state["tip_fast"] = True
            py -= 26 * s + 6 * s
        if has_pivot:
            py = _draw_pivot(context, c, x + PAD * s, py, w - 2 * PAD * s, s) - 8 * s
        if pin_live:
            py = _draw_live(context, c, x + PAD * s, py, w - 2 * PAD * s, s) - 8 * s
        if has_hist:
            py = _draw_history(context, c, x + PAD * s, py, w - 2 * PAD * s, s) - 8 * s
        yy = py + 2 * s
        hline(x + 1, x + w - 1, yy, LINE)
    clip = (x + 1, y + 1, w - 2, yy - y - 2)
    c.clip = clip
    gpu.state.scissor_test_set(True)
    gpu.state.scissor_set(int(region.x * 0 + clip[0]), int(clip[1]), int(clip[2]), int(clip[3]))
    scroll = state["scroll"].get(key, 0.0)
    cy = yy - 10 * s + scroll
    start = cy
    if has_live and not pin_live:
        cy = _draw_live(context, c, x + PAD * s, cy, w - 2 * PAD * s, s) - 8 * s
    _pinned_shadow = (pin_live or has_hist or has_pivot or hud_off) and scroll > 0.5
    tops, places = {}, []
    drag = state.get("drag_sec")
    shown = [(k, v) for k, v in order if k in _open_now() and k not in state["float"] and k not in state["edge"]]
    if not shown:
        text(x + w / 2, cy - 22 * s, "Pick a section on the right" if context.window_manager.modpro_ui.tab_rail
             else "Pick a section above", 9.5 * s, MUTED, 'C')
        text(x + w / 2, cy - 38 * s, "Shift+click to show more than one", 8 * s, DIM, 'C')
        cy -= 56 * s
    for sec, (_n, title, _c) in shown:
        tops[sec] = start - cy
        top_y = cy
        cy = _draw_section(context, c, sec, title, x + PAD * s, cy, w - 2 * PAD * s, s) - 8 * s
        places.append((sec, top_y, cy + 8 * s))
        if drag and drag[0] == sec:       # the card being moved: dimmed in place
            rr(x + PAD * s, cy + 8 * s, w - 2 * PAD * s, top_y - cy - 8 * s, 10 * s, (0.04, 0.045, 0.05, 0.55))
    state.setdefault("sec_tops", {})[key] = tops
    state.setdefault("sec_places", {})[key] = places
    if drag:
        idx = _drop_index(places, drag[0], drag[1])
        others = [p for p in places if p[0] != drag[0]]
        ly_ = others[idx][1] + 4 * s if idx < len(others) else (others[-1][2] - 4 * s if others else yy)
        hx_ = SEC_HEX[drag[0]]
        rr(x + PAD * s, ly_ - 1.5 * s, w - 2 * PAD * s, 3 * s, 1.5 * s, hexc(hx_))
        rr(x + PAD * s - 3 * s, ly_ - 4 * s, 8 * s, 8 * s, 4 * s, hexc(hx_))
    if _pinned_shadow:
        # the tools slide under the pinned part: a soft shadow under the line says so
        for i in range(8):
            rr(x + 1, yy - 2 - (i + 1) * 1.5 * s, w - 2, 1.5 * s, 0, (0.0, 0.0, 0.0, 0.22 * (1 - i / 8) ** 2))
    content_h = start - cy
    view_h = clip[3]
    max_scroll = max(0.0, content_h - view_h + 10 * s)
    if scroll > max_scroll:
        state["scroll"][key] = max_scroll
    pend = state.get("scroll_to_sec")
    if isinstance(pend, tuple):                       # (viewport, section): only that viewport scrolls
        pend = pend[1] if pend[0] == key else None
    if pend is not None:
        state.pop("scroll_to_sec", None)
    if pend in tops:
        state["scroll"][key] = min(tops[pend], max_scroll)
        invalidate()
        hud.tag_redraw()
    # toast
    msg = _toast_for(_drawing_area)                  # only in the viewport where it happened
    if msg:
        tw_ = min(tw(msg, 9.5 * s) + 24 * s, w - 2 * PAD * s)
        card(x + (w - tw_) / 2, y + 10 * s, tw_, 24 * s, 8 * s, hexc("0b1f25", 0.97), hexc("4fd8ff", 0.85))
        text(x + w / 2, y + 18 * s, msg, 9.5 * s, TXT, 'C')
    gpu.state.scissor_test_set(False)
    # scroll bar
    if max_scroll > 0:
        frac = view_h / (content_h + 10 * s)
        bh = max(30 * s, view_h * frac)
        pos = min(scroll / max_scroll, 1.0)
        rr(x + w - 5 * s, clip[1] + (view_h - bh) * (1 - pos), 3 * s, bh, 1.5 * s, hexc("ffffff", 0.12))
    floats = _draw_detached(context, c, region, s, box)
    _layout_store(key, region, box, c, (clip, max_scroll))
    _layout[key]["floats"] = floats
    if tip:
        _draw_tip(c, x, s)
        _draw_ghost(s)
    return _layout.get(key)


# ---------------------------------------------------------------------------
# sections out of the panel: floating windows, bars on the view's edges, and the collapse tab
# ---------------------------------------------------------------------------
EDGE_T = 34          # tile size on an edge bar (design px)


ORDER_V = 1          # bump to put every user's section order back to the default once
FLOAT_V = 1          # floating windows are kept in window coordinates (they cross split viewports)


def _first_view_offset():
    """(x, y) of the first 3D view's drawing area in the window (where old floating windows were measured)."""
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    for r in area.regions:
                        if r.type == 'WINDOW':
                            return float(r.x), float(r.y)
    except (AttributeError, ReferenceError):
        pass
    return 0.0, 0.0


def _views_bounds(context, region):
    """(x0, y0, x1, y1) in window coordinates of all the 3D views' drawing areas of this window: a floating
    window may go anywhere over them, across split viewports."""
    xs = []
    try:
        win = context.window
        for area in (win.screen.areas if win else []):
            if area.type != 'VIEW_3D':
                continue
            for r in area.regions:
                if r.type == 'WINDOW' and r.width > 1 and r.height > 1:
                    xs.append((r.x, r.y, r.x + r.width, r.y + r.height))
    except (AttributeError, ReferenceError):
        xs = []
    if not xs:
        rx, ry = getattr(region, "x", 0), getattr(region, "y", 0)
        return (rx, ry, rx + region.width, ry + region.height)
    return (min(b[0] for b in xs), min(b[1] for b in xs), max(b[2] for b in xs), max(b[3] for b in xs))


def save_section_layout():
    import json
    try:
        p = bpy.context.preferences.addons[__package__].preferences
        p.section_layout = json.dumps({"float": {k: list(v) for k, v in state["float"].items()},
                                       "edge": dict(state["edge"]), "order_v": ORDER_V, "float_v": FLOAT_V})
    except (KeyError, AttributeError):
        pass


def load_section_layout():
    import json
    try:
        raw = bpy.context.preferences.addons[__package__].preferences.section_layout
        data = json.loads(raw) if raw else {}
    except (KeyError, AttributeError, ValueError):
        data = {}
    try:
        keep = bpy.context.preferences.addons[__package__].preferences.keep_layout
    except (KeyError, AttributeError):
        keep = False
    if not keep and not state.get("_layout_loaded"):
        # Blender opens with the panel as it comes: no floating windows or edge bars left from last time
        data = dict(data, float={}, edge={})
    state["_layout_loaded"] = True
    state["float"] = {k: tuple(v) for k, v in data.get("float", {}).items() if k in SECTIONS}
    if state["float"] and data.get("float_v", 0) < FLOAT_V:
        # floating windows are placed in the whole window's coordinates; a layout saved in the first 3D view's
        # coordinates (float_v below FLOAT_V) is shifted so each window keeps its spot on screen
        ox, oy = _first_view_offset()
        state["float"] = {k: (v[0] + ox, v[1] + oy) for k, v in state["float"].items()}
        save_section_layout()
    state["edge"] = {k: v for k, v in data.get("edge", {}).items()
                     if k in SECTIONS and v in {"LEFT", "RIGHT", "TOP", "BOTTOM"}}
    if data.get("order_v", 0) < ORDER_V:
        # a layout saved before ORDER_V may have tabs reordered by an accidental drag: put the order back once
        save_section_order([k for k, _v in sorted(SECTIONS.items(), key=lambda kv: kv[1][0])])
        save_section_layout()
    invalidate()
    return None


def _view_margins(context, region):
    """(left, right, top) space taken by the toolbar, the sidebar and the headers over the view."""
    l_ = r_ = t_ = 0.0
    area = context.area
    if area is None:
        return l_, r_, t_
    overlap = context.preferences.system.use_region_overlap
    for r in area.regions:
        if r.type == 'TOOLS' and r.width > 1 and overlap:
            l_ += r.width
        if r.type == 'UI' and r.width > 1 and overlap:
            r_ += r.width
        if r.type in {'HEADER', 'TOOL_HEADER'} and r.height > 1 and region.y <= r.y < region.y + region.height:
            t_ += r.height
    return l_, r_, t_


def _draw_detached(context, c, region, s, panel_rect, tab_rect=None):
    """Floating section windows, edge bars and the collapse arrow; returns their rects (for hit tests)."""
    state["panel_rect_now"] = panel_rect
    state["view_margins"] = _view_margins(context, region)
    # per viewport too: a window carried over one view docks by that view's toolbar / header, not the last drawn's
    vm = state.setdefault("view_margins_at", {})
    if len(vm) > 64:
        vm.clear()
    vm[(getattr(region, "x", 0), getattr(region, "y", 0), region.width, region.height)] = state["view_margins"]
    _draw_tear_ghost(s)
    rects = _draw_floats(context, c, region, s)
    rects += _draw_edges(context, c, region, s, panel_rect or tab_rect)
    state["detached_rects"] = list(rects)
    _draw_peel(s)
    if panel_rect is not None and not A2.on():
        rects.append(_draw_collapse_arrow(c, region, panel_rect, s))
    return rects


def _draw_collapse_arrow(c, region, rect, s):
    """A slim tab on the panel's inner edge: tucks the panel away (sections taken out stay)."""
    x, y, w, h = rect
    on_left = x + w / 2 < region.width / 2
    tw_, th_ = 14 * s, 52 * s
    ax = x + w if on_left else x - tw_
    ay = y + h - 70 * s - th_
    hov = c.hit(ax, ay, tw_, th_, ("collapse",), clipped=False)
    rr(ax, ay, tw_, th_, 6 * s, (*(HOVER if hov else PANEL)[:3], 0.96))
    _box_outline(ax, ay, tw_, th_, LINE)
    cx, cy = ax + tw_ / 2, ay + th_ / 2
    d = 3.2 * s
    dirx = -1 if on_left else 1                         # points the way the panel goes
    _aa_line([(cx - dirx * d * 0.6, cy + d), (cx + dirx * d * 0.6, cy), (cx - dirx * d * 0.6, cy - d)],
             TXT if hov else MUTED, 1.6 * s, closed=False)
    if hov:
        state["tip"] = ("Tuck the panel away", "Sections you took out (floating or on an edge) stay", ax, ay)
        state["tip_fast"] = True
    return (ax, ay, tw_, th_)


def _draw_collapsed_tab(c, x, y, w, h, s, region):
    """The collapsed panel: a tab with the logo fin and an arrow; click to bring the panel back."""
    on_left = x + w / 2 < region.width / 2
    hov = c.hit(x, y, w, h, ("expand",), clipped=False)
    if A2.on():           # rounded like the A2 box, with its border (no square outline over round corners)
        with A2.graphite():
            card(x, y, w, h, 7 * s, (*(A2.col("btn_hi") if hov else A2.col("top"))[:3], 0.97),
                 A2.col("btn_line_hi") if hov else A2.col("border"), max(1.0, s))
    else:
        rr(x, y, w, h, 7 * s, (*(HOVER if hov else PANEL)[:3], 0.97))
        _box_outline(x, y, w, h, (*ACC[:3], 0.55) if hov else LINE)
    if h >= 56 * s:                                     # a short tab (a short view) keeps only the arrow
        lg = round(18 * s)                              # the header's own logo (same glyph, same gradient)
        try:
            A2._draw_logo(round(x + (w - lg) / 2), round(y + h - 12 * s - lg), lg, hov)
        except Exception:
            _draw_fin(x + w / 2, y + h - 22 * s, 11 * s, (0.35, 0.75, 1.0, 1.0))
    cx, cy = x + w / 2, (y + 18 * s if h >= 56 * s else y + h / 2)
    d = 3.2 * s
    dirx = 1 if on_left else -1                         # points to where the panel comes from
    _aa_line([(cx - dirx * d * 0.6, cy + d), (cx + dirx * d * 0.6, cy), (cx - dirx * d * 0.6, cy - d)],
             TXT if hov else MUTED, 1.6 * s, closed=False)
    if hov:
        if _too_narrow(region, s):
            state["tip"] = ("Mako panel", "This view is too narrow for the panel · widen it to open it here", x, y)
        else:
            state["tip"] = ("Mako panel", "Click to bring it back", x, y)
        state["tip_fast"] = True


TEAR_POP, TEAR_GHOST = 0.34, 0.42      # seconds: the window springs to size; the slot it left fades


def _anim_redraw(dur):
    """Keep redrawing for dur seconds (for the small tear-off animations)."""
    end = time.time() + dur
    state["anim_until"] = max(state.get("anim_until", 0.0), end)
    if state.get("anim_tick_on"):
        return
    state["anim_tick_on"] = True

    def tick():
        if _retired:                        # add-on disabled: stop
            return None
        invalidate()
        hud.tag_redraw()
        if time.time() > state.get("anim_until", 0.0):
            state["anim_tick_on"] = False
            invalidate()
            hud.tag_redraw()
            return None
        return 1 / 60
    _ticks.add(tick)
    bpy.app.timers.register(tick, first_interval=0.0)


def _tear(sec, src_rect):
    """A section comes off (the panel or an edge): the window springs out, lifted, and the place it left
    glows for a moment and closes up, so it reads as being pulled loose."""
    now = time.time()
    state.setdefault("pop", {})[sec] = now
    state["tear_ghost"] = (tuple(src_rect), sec, now)
    state["lifted"] = sec
    _anim_redraw(max(TEAR_POP, TEAR_GHOST) + 0.05)


def _ease_back(t, k=1.9):
    """Springs past 1 once (decorative animations on); otherwise a plain ease-out with no overshoot."""
    if not pref("decor_anim"):
        return 1 - (1 - t) ** 3
    t -= 1.0
    return 1 + (k + 1) * t * t * t + k * t * t


def _draw_tear_ghost(s):
    g = state.get("tear_ghost")
    if not g:
        return
    (gx, gy, gw, gh), sec, t0 = g
    t = (time.time() - t0) / TEAR_GHOST
    if t >= 1.0:
        state.pop("tear_ghost", None)
        return
    e = 1 - (1 - t) ** 2
    col = hexc(SEC_HEX[sec])
    sh = 0.82 + 0.18 * (1 - e)                       # the slot closes up a little as it fades
    cw, ch = gw * sh, gh * sh
    cx_, cy_ = gx + gw / 2, gy + gh / 2
    a = 0.55 * (1 - e)
    rr(cx_ - cw / 2 - 3 * s, cy_ - ch / 2 - 3 * s, cw + 6 * s, ch + 6 * s, 10 * s, (*col[:3], a * 0.35))
    rr(cx_ - cw / 2, cy_ - ch / 2, cw, ch, 8 * s, (*col[:3], a * 0.5))


def _draw_peel(s):
    """The little card that stretches after the mouse while a section is being pulled out (before it lets go)."""
    pl = state.get("peel")
    if not pl:
        return
    sec, mx_, my_, k, t0 = pl
    if time.time() - t0 > 0.25:                      # the drag stopped or ended
        state.pop("peel", None)
        return
    col = hexc(SEC_HEX[sec])
    w_, h_ = (70 + 90 * k) * s, (26 + 4 * k) * s
    x_, y_ = mx_ - 30 * s, my_ - h_ / 2
    for i in range(3, 0, -1):
        g = i * 2 * s
        rr(x_ - g, y_ - g - 2 * s, w_ + 2 * g, h_ + 2 * g, 9 * s + g, (0, 0, 0, 0.08 * k))
    card(x_, y_, w_, h_, 8 * s, (*_mix(col, PANEL, 0.18)[:3], 1.0), (*col[:3], 0.4 + 0.5 * k))
    image("sec_" + sec, x_ + 6 * s, y_ + h_ / 2 - 8 * s, 16 * s, 16 * s, 0.4 + 0.6 * k)
    if k > 0.35:
        text(x_ + 28 * s, y_ + h_ / 2 - 4 * s, wrap(SECTIONS[sec][1], 9.5 * s, w_ - 36 * s, 1)[0], 9.5 * s,
             (*TXT[:3], min(1.0, (k - 0.35) * 2.5)))


FLASH_T = 0.9


def _flash(sec):
    """Make a floating window or an edge bar pulse for a moment, so the eye finds it."""
    state["flash"] = (sec, time.time())

    def tick():
        if _retired:                        # add-on disabled: stop
            return None
        invalidate()
        hud.tag_redraw()
        f = state.get("flash")
        if f is None or time.time() - f[1] > FLASH_T:
            state.pop("flash", None)
            invalidate()
            hud.tag_redraw()
            return None
        return 1 / 30
    _ticks.add(tick)
    bpy.app.timers.register(tick, first_interval=0.01)


def _flash_amount(sec):
    f = state.get("flash")
    if not f or f[0] != sec:
        return 0.0
    t = (time.time() - f[1]) / FLASH_T
    if t >= 1.0:
        return 0.0
    return math.sin(t * math.pi * 2) ** 2 * (1 - t)      # two soft pulses that die away


def _edge_tiles(context, sec):
    rec = _cache_rec(context, sec)
    out = []
    if not rec or not rec.get("ready"):
        return out
    for g in rec["groups"]:
        out += list(g[-1])
    return out


def _view_areas_everywhere(context):
    """Pointers of the 3D views shown now in every window (None when that can't be told)."""
    try:
        wins = list(context.window_manager.windows)
    except (AttributeError, ReferenceError):
        return None
    try:
        return {a.as_pointer() for w_ in wins for a in w_.screen.areas if a.type == 'VIEW_3D'}
    except (AttributeError, ReferenceError):
        return None


def _heir_area(context):
    """The one viewport of this screen that takes in what belongs to no viewport on screen (an edge bar whose
    viewport was closed or sits in another workspace, or one loaded from the preferences): the biggest 3D view,
    so it never shows in every split at once nor in a thin side view."""
    best, best_a = None, -1
    try:
        for a in context.window.screen.areas:
            if a.type != 'VIEW_3D':
                continue
            r = next((r_ for r_ in a.regions if r_.type == 'WINDOW'), None)
            ar = (r.width * r.height) if r is not None else 0
            if ar > best_a:
                best, best_a = a.as_pointer(), ar
    except (AttributeError, ReferenceError):
        return None
    return best


def _edges_here(context):
    """The edge bars this viewport shows: a bar lives on the viewport it was docked in (the others, e.g. side
    views with references, stay clear). One whose viewport isn't on screen (closed, joined, another workspace) or
    that was loaded from the preferences shows in one viewport only: the biggest one of this screen."""
    edges = state["edge"]
    if not edges:
        return edges
    owners = state.get("edge_area") or {}
    try:
        here = context.area.as_pointer() if context.area is not None else None
        alive = {a.as_pointer() for a in context.window.screen.areas if a.type == 'VIEW_3D'}
    except (AttributeError, ReferenceError):
        return edges
    if here is None:
        return edges                                     # no viewport to tell (drawn without one): all of them
    shown = _view_areas_everywhere(context) or set()
    heir = None
    out = {}
    for k, v in edges.items():
        o = owners.get(k)
        if o == here:
            out[k] = v
        elif o in alive or (o is not None and o in shown):
            continue                                     # its viewport is on screen (here or in another window)
        else:
            if heir is None:
                heir = _heir_area(context)
            if heir is None or heir == here:
                out[k] = v
    return out


def _draw_edges(context, c, region, s, panel_rect):
    """Sections docked to an edge of the view: compact bars of icon tiles (like Blender's toolbar)."""
    edges = _edges_here(context)
    if not edges:
        return []
    rects = []
    l_, r_, t_ = _view_margins(context, region)
    T = EDGE_T * s
    pad, gap = 5 * s, 3 * s
    l0_, r0_ = l_, r_                                  # the view's own margins (toolbar, sidebar)
    panel_low = None
    if panel_rect is not None:                          # stay clear of the panel on its side of the view
        px, py, pw, ph = panel_rect                     # (or the small tab of the tucked-away panel); the A2
        if px + pw / 2 < region.width / 2:              # card sits a gap away from the edge, so go by its side
            l_ = max(l_, px + pw)
        else:
            r_ = max(r_, region.width - px)
        panel_low = py

    def lr(side):
        """left / right margins for a bar on this side: a bottom bar keeps the whole width when it passes under
        the panel (the A2 card hugs its content and rarely reaches down that far)."""
        if side == "BOTTOM" and panel_low is not None and panel_low > thick.get("BOTTOM", T + 2 * pad) + 12 * s:
            return l0_, r0_
        return l_, r_
    order = [k for k, _v in section_order()] + [k for k in edges if k in HIDDEN_SECTIONS]
    step = T + gap
    per_side = {}
    for side in ("LEFT", "RIGHT", "TOP", "BOTTOM"):
        secs = [k for k in order if edges.get(k) == side]
        if secs:
            per_side[side] = [(k, _edge_tiles(context, k)) for k in secs]

    def flow(groups, avail):
        """Lay the heads and tiles in lines no longer than avail: each section starts its own line and a full
        line wraps to the next one, so a long section (or several on one edge) is never cut off."""
        lines, cur, used_ = [[]], 0.0, 0.0
        room = max(avail - 2 * pad, step)
        for gi, (k, tiles) in enumerate(groups):
            seq = [("head", k, None)] + [("tile", k, t) for t in tiles]
            if gi > 0 and lines[-1]:
                lines.append([])                         # each section starts its own line: they read apart
                cur = 0.0
            for j, it in enumerate(seq):
                need = step * (2 if it[0] == "head" and tiles else 1)
                if cur + need - gap > room and lines[-1]:
                    lines.append([])
                    cur = 0.0
                lines[-1].append((it, cur))
                cur += step
            used_ = max(used_, cur)
        longest = max((ln[-1][1] + T for ln in lines if ln), default=T)
        return lines, longest + 2 * pad

    thick = {sd: T + 2 * pad for sd in per_side}         # bar thickness per edge: grows when it wraps
    layout = {}
    for _it in range(2):                                 # the side bars and the top/bottom bars make room for each other
        for side, groups in per_side.items():
            vertical = side in {"LEFT", "RIGHT"}
            if vertical:
                avail = region.height - t_ - 16 * s - (thick.get("TOP", -6 * s) + 6 * s) - (thick.get("BOTTOM", -6 * s) + 6 * s)
            else:
                hl_, hr_ = lr(side)
                avail = region.width - hl_ - hr_ - 16 * s - (thick.get("LEFT", -6 * s) + 6 * s) - (thick.get("RIGHT", -6 * s) + 6 * s)
            lines, length = flow(groups, avail)
            layout[side] = (lines, length)
            thick[side] = len(lines) * step - gap + 2 * pad
    for side, (lines, length) in layout.items():
        vertical = side in {"LEFT", "RIGHT"}
        bt = thick[side]
        if vertical:
            top_gap = thick["TOP"] + 6 * s if "TOP" in thick else 0.0
            bw, bh = bt, length
            bx = l_ + 6 * s if side == "LEFT" else region.width - r_ - 6 * s - bw
            by = region.height - t_ - 8 * s - top_gap - bh
        else:
            lg = thick["LEFT"] + 6 * s if "LEFT" in thick else 0.0
            bw, bh = length, bt
            bx = lr(side)[0] + 8 * s + lg
            by = region.height - t_ - 6 * s - bh if side == "TOP" else 6 * s
        card(bx, by, bw, bh, 10 * s, (*PANEL[:3], 0.96), LINE)
        rects.append((bx, by, bw, bh))
        first_sec = lines[0][0][0][1] if lines and lines[0] else None
        if first_sec:
            c.hit(bx, by, bw, bh, ("edge_head", first_sec), clipped=False)   # grab the bar anywhere to pull it off
        for li, ln in enumerate(lines):
            for (kind_, sec, t), pos in ln:
                if vertical:      # lines are columns; the first column hugs the edge
                    col_i = li if side == "LEFT" else len(lines) - 1 - li
                    tx, ty = bx + pad + col_i * step, by + bh - pad - T - pos
                else:             # lines are rows; the first row hugs the edge
                    row_i = li if side == "BOTTOM" else len(lines) - 1 - li
                    tx, ty = bx + pad + pos, by + pad + row_i * step
                col = hexc(_shex(sec).lstrip("#"))
                if kind_ == "head":
                    hov = c.hit(tx, ty, T, T, ("edge_head", sec), clipped=False)
                    fa = _flash_amount(sec)
                    if fa > 0:
                        rr(tx - 4 * s, ty - 4 * s, T + 8 * s, T + 8 * s, 11 * s, (*col[:3], 0.55 * fa))
                    card(tx, ty, T, T, 8 * s, (*col[:3], 0.16), (*col[:3], 0.8 if hov else 0.5), 1.2 * s)
                    if not _vicon("sec_" + sec, "", sec, tx + T * 0.22, ty + T * 0.22, T * 0.56):
                        image("sec_" + sec, tx + T * 0.2, ty + T * 0.2, T * 0.6, T * 0.6)
                    if hov:
                        state["tip"] = (SECTIONS[sec][1], "Drag the bar away to float it · double-click to put it "
                                        "back in the panel", tx, ty)
                        state["tip_fast"] = True
                else:
                    ok = t.get("enabled", True)
                    hov = c.hit(tx, ty, T, T, ("op", t["idname"], t["props"], ok, t["text"], t.get("icon"), sec),
                                clipped=False)
                    card(tx, ty, T, T, 7 * s, HOVER if hov and ok else CARD, (*col[:3], 0.6) if hov and ok else LINE)
                    if not (_vicon(t.get("icon"), t["text"], sec, tx + T * 0.24, ty + T * 0.24, T * 0.52, 1.0 if ok else 0.35)
                            or image(t.get("icon"), tx + T * 0.18, ty + T * 0.18, T * 0.64, T * 0.64, 1.0 if ok else 0.35)):
                        text(tx + T / 2, ty + T / 2 - 3 * s, t["text"][:2], 8 * s, TXT if ok else DIM, 'C')
                    if hov:
                        state["tip"] = (t["text"], t.get("desc") or SECTIONS[sec][1], tx, ty, (t["idname"], t["props"]))
    return rects


def _edge_for_mouse(region, mx, my, s):
    """Which edge the mouse is dragging a window onto (or None): it has to come close to that edge, so a tall window
    dropped low on the screen doesn't stick to the bottom by itself. The edges are the view's visible edges: past
    the toolbar on the left, the sidebar on the right and the header on top."""
    l_, r_, t_ = (state.get("view_margins_at") or {}).get(tuple(region)) or state.get("view_margins", (0.0, 0.0, 0.0))
    e = 40 * s
    if mx < l_ + e:
        return "LEFT"
    if mx > region[2] - r_ - e:
        return "RIGHT"
    if my > region[3] - t_ - e:
        return "TOP"
    if my < e:
        return "BOTTOM"
    return None


def _draw_edge_hint(s):
    h_ = state.get("edge_hint")
    if not h_:
        return
    if h_[0] == "PANEL":                                 # back into the panel: the panel lights up
        x, y, w, h = h_[1]
        rr(x, y, w, h, 0, (*ACC[:3], 0.10))
        _box_outline(x, y, w, h, (*ACC[:3], 0.8))
        return
    side, rw, rh = h_
    t = 5 * s
    col = (*ACC[:3], 0.6)
    if side == "LEFT":
        rr(0, 0, t, rh, 0, col)
    elif side == "RIGHT":
        rr(rw - t, 0, t, rh, 0, col)
    elif side == "TOP":
        rr(0, rh - t, rw, t, 0, col)
    else:
        rr(0, 0, rw, t, 0, col)


def _section_height(context, sec, w, s):
    """Height of a section's card (title + body), as _draw_section draws it."""
    hh = 40 * s
    if sec in _fold_now():
        return hh
    if sec == "biblioteca":
        return hh + _library_height(context, w, s)
    return hh + _body_height(_cache_rec(context, sec), w, s)


def _float_own(sec, key):
    """The floating window belongs to the Blender window whose viewport it was taken out / moved in: its window
    coordinates mean nothing in another window (a second main window must not show a copy of it)."""
    w_ = (_layout.get(key) or {}).get("win")
    if w_ is not None:
        state.setdefault("float_win", {})[sec] = w_


def _float_window_ok(context, sec):
    """Does this Blender window draw the floating window? Its own window does; one whose window was closed (or
    never known) is taken in by the first window that draws it."""
    fw = state.setdefault("float_win", {})
    try:
        here = context.window.as_pointer() if context.window is not None else None
    except (AttributeError, ReferenceError):
        here = None
    if here is None:
        return True
    o = fw.get(sec)
    if o == here:
        return True
    if o is not None:
        try:
            if o in {w_.as_pointer() for w_ in context.window_manager.windows}:
                return False
        except (AttributeError, ReferenceError, TypeError):
            return False
    fw[sec] = here
    return True


def _views_rects(context):
    """Window-coordinate rects of this window's 3D view drawing areas."""
    out = []
    try:
        for area in context.window.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            for r in area.regions:
                if r.type == 'WINDOW' and r.width > 1 and r.height > 1:
                    out.append((r.x, r.y, r.width, r.height))
    except (AttributeError, ReferenceError):
        pass
    return out


def _float_reachable(wx, wtop, w, hh, s, rects):
    """(wx, wtop) moved, if need be, so that the window's title shows in a 3D view - enough of it to grab - and
    isn't lost over another editor, under a header or between viewports (after a split, a join, a closed area or
    a drop on a border). Unchanged when it already is."""
    if not rects:
        return wx, wtop
    need_w, need_h = 60 * s, min(hh, 18 * s)
    for rx, ry, rw, rh in rects:
        iw = min(wx + w, rx + rw) - max(wx, rx)
        ih = min(wtop, ry + rh) - max(wtop - hh, ry)
        if iw >= need_w and ih >= need_h:
            return wx, wtop
    # into the nearest view: the title's middle to the closest point of each view
    cx, cy = wx + w / 2, wtop - hh / 2
    def dist(r):
        rx, ry, rw, rh = r
        dx = max(rx - cx, 0, cx - (rx + rw))
        dy = max(ry - cy, 0, cy - (ry + rh))
        return dx * dx + dy * dy
    rx, ry, rw, rh = min(rects, key=dist)
    wx = max(rx - w + 70 * s, min(wx, rx + rw - 70 * s))
    if rw < 70 * s:
        wx = rx
    wtop = max(ry + min(hh, rh), min(wtop, ry + rh))
    return wx, wtop


def _draw_floats(context, c, region, s):
    """Sections popped out of the panel: windows anywhere in the viewport (drag the title, dock to return).
    A window always stays whole on screen and clear of the docked panel; one taller than the view keeps its
    title in place and scrolls its tools with the wheel."""
    rects = []
    c.clip = None
    w = _content_w(s) - 2 * PAD * s
    hh = 40 * s
    lay_rect = None
    ui = context.window_manager.modpro_ui
    # floating windows live in WINDOW coordinates, over all the 3D views: each viewport draws its part, so
    # one can be dragged across split viewports and parked in any corner of the window
    bx0, by0, bx1, by1 = _views_bounds(context, region)
    ox_, oy_ = getattr(region, "x", 0), getattr(region, "y", 0)
    state.setdefault("float_scroll", {})
    vrects = _views_rects(context)
    for sec, (wx, wtop) in list(state["float"].items()):
        if sec not in SECTIONS:
            state["float"].pop(sec, None)
            continue
        if not _float_window_ok(context, sec):
            continue                                  # it lives in another Blender window
        full_h = _section_height(context, sec, w, s)
        max_h = (by1 - by0) - 16 * s
        view_h = min(full_h, max_h)
        # free to go partly off the screen; a strip of its title stays reachable so it can be taken back
        wx = max(bx0 - w + 70 * s, min(wx, bx1 - 70 * s))
        wtop = max(by0 + 30 * s, min(wtop, by1 - 4 * s))
        if sec not in (state.get("lifted"), state.get("carrying")):    # (not while carried: it follows the mouse)
            wx, wtop = _float_reachable(wx, wtop, w, hh, s, vrects)
        if state["float"][sec] != (wx, wtop):
            state["float"][sec] = (wx, wtop)
        fx, ftop = wx - ox_, wtop - oy_               # in this viewport
        bottom = ftop - view_h
        if fx > region.width or fx + w < 0 or bottom > region.height or ftop < 0:
            continue                                  # not over this viewport
        fa = _flash_amount(sec)
        if fa > 0:                                          # a glow behind the window: here it is
            col = hexc(SEC_HEX[sec])
            for i in range(3, 0, -1):
                g = i * 3 * s
                rr(fx - g, bottom - g, w + 2 * g, view_h + 2 * g, 10 * s + g, (*col[:3], 0.22 * fa))
        if full_h <= max_h:
            state["float_scroll"].pop(sec, None)
            if state.get("lifted") == sec:              # being carried: a deeper, softer shadow under it
                for i in range(5, 0, -1):
                    g = i * 4 * s
                    rr(fx - g, ftop - full_h - g - 10 * s, w + 2 * g, full_h + 2 * g, 10 * s + g, (0, 0, 0, 0.05))
            t0p = state.get("pop", {}).get(sec)
            tp = (time.time() - t0p) / TEAR_POP if t0p else 1.0
            if tp < 1.0:                                # springs from a little smaller to its size, overshooting once
                sc = 0.86 + 0.14 * _ease_back(max(tp, 0.0))
                cx_, cy_ = fx + 40 * s, ftop - 14 * s   # around the point you're holding
                with gpu.matrix.push_pop():
                    gpu.matrix.translate((cx_, cy_))
                    gpu.matrix.scale((sc, sc))
                    gpu.matrix.translate((-cx_, -cy_))
                    bottom = _draw_section(context, c, sec, SECTIONS[sec][1], fx, ftop, w, s, floating=True)
            else:
                state.get("pop", {}).pop(sec, None)
                bottom = _draw_section(context, c, sec, SECTIONS[sec][1], fx, ftop, w, s, floating=True)
        else:
            sc = max(0.0, min(state["float_scroll"].get(sec, 0.0), full_h - view_h))
            state["float_scroll"][sec] = sc
            for i in range(6):                              # the window's shadow, outside the clip
                rr(fx - i * 1.5 * s, bottom - i * 2 * s, w + i * 3 * s, view_h + i * 2 * s, (10 + i * 2) * s,
                   (0, 0, 0, 0.07 * (1 - i / 6)))
            card(fx, bottom, w, view_h, 10 * s, PANEL, hexc(SEC_HEX[sec], 0.55))
            body = (fx + 1, bottom + 1, w - 2, view_h - hh - 1)
            c.clip = body                                   # the tools, scrolled
            gpu.state.scissor_test_set(True)
            gpu.state.scissor_set(int(body[0]), int(body[1]), int(body[2]), int(body[3]))
            _draw_section(context, c, sec, SECTIONS[sec][1], fx, ftop + sc, w, s, floating=True)
            head = (fx, ftop - hh, w, hh)                   # the title, fixed
            c.clip = head
            gpu.state.scissor_set(int(head[0]), int(head[1]), int(head[2]), int(head[3]))
            _draw_section(context, c, sec, SECTIONS[sec][1], fx, ftop, w, s, floating=True)
            gpu.state.scissor_test_set(False)
            c.clip = None
            # a slim scroll bar shows where you are
            track = view_h - hh - 12 * s
            bar_h = max(24 * s, track * view_h / full_h)
            bar_y = bottom + 6 * s + (track - bar_h) * (1 - sc / max(full_h - view_h, 1))
            rr(fx + w - 6 * s, bar_y, 3 * s, bar_h, 1.5 * s, hexc("ffffff", 0.22))
            c.hit(fx, bottom, w, view_h - hh, ("float_body", sec), clipped=False)
        rects.append((fx, bottom, w, ftop - bottom))
        state.setdefault("float_rects", {})[sec] = (fx, bottom, w, ftop - bottom)
    return rects


_tutorials = None


def tutorial_url(sec):
    """A tutorial link for the section (tutorials.json next to the add-on; empty = no button)."""
    global _tutorials
    if _tutorials is None:
        import json
        try:
            with open(os.path.join(os.path.dirname(__file__), "tutorials.json"), encoding="utf-8") as f:
                _tutorials = json.load(f)
        except (OSError, ValueError):
            _tutorials = {}
    return (_tutorials.get(sec) or "").strip()


def _version():
    try:
        import tomllib
        with open(os.path.join(os.path.dirname(__file__), "blender_manifest.toml"), "rb") as f:
            return tomllib.load(f).get("version", "")
    except Exception:
        return ""


def _mix(a, b, f):
    return tuple(a[i] * f + b[i] * (1 - f) for i in range(3)) + (1.0,)


def _gear(cx, cy, r, col):
    import math
    sh = hud._sh()
    pts = []
    for k in range(48):
        a = 2 * math.pi * k / 48
        rad = r if (k // 3) % 2 == 0 else r * 0.75
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    pts.append(pts[0])
    gpu.state.line_width_set(1.4)
    b = batch_for_shader(sh, 'LINE_STRIP', {"pos": pts})
    sh.bind()
    sh.uniform_float("color", col)
    b.draw(sh)
    circ = [(cx + r * 0.33 * math.cos(2 * math.pi * k / 20), cy + r * 0.33 * math.sin(2 * math.pi * k / 20)) for k in range(21)]
    b = batch_for_shader(sh, 'LINE_STRIP', {"pos": circ})
    b.draw(sh)
    gpu.state.line_width_set(1.0)


def _layout_store(key, region, box, c, scroll_info):
    _layout[key] = {"rect": box, "hits": c.hits, "region": (region.x, region.y, region.width, region.height),
                    "scroll": scroll_info}


TIP_DELAY = 0.45          # seconds the mouse rests on a button before its tooltip shows


def _tip_kick(dt):
    """Redraw only the viewport being drawn (where the tooltip is), once, dt seconds from now. Replaces the
    old 8 Hz timer that redrew every 3D view for as long as the mouse rested on a button."""
    try:
        reg = bpy.context.region
        k = reg.as_pointer() if reg is not None else None
    except (AttributeError, ReferenceError):
        k = None
    state["tip_region"] = k
    try:
        if not bpy.app.timers.is_registered(_tip_tick):
            bpy.app.timers.register(_tip_tick, first_interval=max(0.01, dt))
    except (AttributeError, ValueError):
        pass


def _region_by_ptr(k):
    try:
        for win in bpy.context.window_manager.windows:
            for a in win.screen.areas:
                if a.type != 'VIEW_3D':
                    continue
                for r in a.regions:
                    if r.as_pointer() == k:
                        return a, r
    except (AttributeError, ReferenceError):
        pass
    return None, None


def _tip_tick():
    if state.get("hover") is None:
        return None
    k = state.get("tip_region")
    a, r = _region_by_ptr(k) if k is not None else (None, None)
    if r is not None:
        try:
            r.tag_redraw()
        except AttributeError:
            a.tag_redraw()
    elif a is not None:
        a.tag_redraw()
    return None


def _draw_preview_tip(panel_x, title, preview, tx, ty, s):
    """A picture tip beside the panel, level with what is hovered: a 52 px preview, the name (11 px, bold) and up to
    three 10 px lines (the A2 Library's swatches: family · roughness, what a click does)."""
    img, lines = preview
    fs_t, fs_d = round(11 * s), round(10 * s)
    pv, pad = round(52 * s), round(10 * s)
    tw_ = max([tw(title, fs_t, bold=True)] + [tw(l, fs_d) for l in lines])
    w = round(pad + pv + pad + tw_ + pad + 4 * s)
    h = round(pv + 2 * pad)
    reg_ = bpy.context.region or state.get("_draw_region")
    rw_ = reg_.width if reg_ else 10000
    pr = state.get("panel_rect_now")
    x = panel_x - w - 8 * s
    if x < 4 * s and pr is not None:
        x = pr[0] + pr[2] + 8 * s if pr[0] + pr[2] + 8 * s + w <= rw_ - 4 * s else tx
    x = round(max(4 * s, min(x, rw_ - w - 4 * s)))
    top_free = (reg_.height - state.get("_head_off", 0.0)) if reg_ else None
    y = round(ty - h / 2 + 12 * s)
    y = round(max(4 * s, min(y, top_free - h - 4 * s) if reg_ else y))
    rr(x - 1, y - 3 * s, w + 2, h + 2, 9 * s, (0, 0, 0, 0.25))
    card(x, y, w, h, round(10 * s), hexc("17181b", 0.98), hexc("5a5e66"))
    image(img, x + pad, y + pad, pv, pv)
    lx = round(x + pad + pv + pad)
    n = len(lines)
    ty0 = round(y + h / 2 + (14 * s * n) / 2 - 8 * s)
    text(lx, ty0, title, fs_t, hexc("ececee"), bold=True)
    for i, l in enumerate(lines):
        text(lx, round(ty0 - 16 * s - 14 * s * i), l, fs_d, hexc("acb2bb") if i < n - 1 else hexc("979da7"))


def _draw_tip(c, panel_x, s):
    tip = state.pop("tip", None)
    if tip is None or c.mouse is None:
        if c.mouse is None and state.get("mouse"):
            return          # the mouse is over another viewport's panel: leave its hover (tooltip timing) alone
        state["hover"] = None
        return
    title, desc, tx, ty = tip[:4]
    tool = tip[4] if len(tip) > 4 else None
    preview = tip[5] if len(tip) > 5 else None          # (image key, [lines]): a picture tip (Library swatches)
    fast = state.pop("tip_fast", False)
    if state.get("hover") != title:
        state["hover"], state["hover_t"] = title, time.time()
        if not fast:
            _tip_kick(TIP_DELAY + 0.01)          # one redraw of this viewport when the tip is due
            return
    if not fast and time.time() - state["hover_t"] < TIP_DELAY:
        _tip_kick(TIP_DELAY - (time.time() - state["hover_t"]) + 0.01)
        return
    anim = None
    if tool is not None:
        from . import explainers as EX
        if EX.enabled(bpy.context):
            k = EX.find(tool[0], tool[1])
            if k is not None and tex("exp:" + k) is not None:
                anim = "exp:" + k
    if anim:
        _tip_kick(1 / 8)                         # the explainer plays at 8 frames a second: this viewport only
    if preview is not None:
        _draw_preview_tip(panel_x, title, preview, tx, ty, s)
        return
    desc = (desc or "").split("\n")[0]
    fs_t, fs_d = round(11 * s), round(10 * s)       # the type tokens: 11 title, 10 body
    reg0_ = bpy.context.region or state.get("_draw_region")
    wrap_w = max(120 * s, min(224 * s, (reg0_.width if reg0_ else 10000) - 32 * s))   # a small view: narrower
    if anim and wrap_w < 224 * s:
        anim = None                                  # no room for the explainer clip in this small view
    lines = wrap(desc, fs_d, wrap_w, 3) if desc else []
    aw, ah = (224 * s, 140 * s) if anim else (0, 0)
    w = round(max([tw(title, fs_t), aw] + [tw(l, fs_d) for l in lines]) + 24 * s)
    h = round(24 * s + 14 * s * len(lines) + (ah + 8 * s if anim else 0))
    x = panel_x - w - 8 * s
    y = ty
    pr = state.get("panel_rect_now")
    reg_ = bpy.context.region or state.get("_draw_region")      # the region being drawn (also off-screen)
    rw_ = reg_.width if reg_ else 10000
    if pr is None or not (pr[0] - 2 <= tx <= pr[0] + pr[2] + 2):
        # from a floating window or an edge bar: the tip goes next to the thing under the mouse, not by the panel
        box_ = next((r for r in reversed(state.get("detached_rects", []))
                     if r[0] - 1 <= tx <= r[0] + r[2] + 1 and r[1] - 1 <= ty <= r[1] + r[3] + 1), None)
        bx0, by0, bw0, bh0 = box_ if box_ else (tx, ty, 40 * s, 40 * s)
        if bw0 > bh0 * 1.5 and bh0 < 200 * s:           # a bar along the bottom / top: above / below it
            x = tx
            low = by0 < (reg_.height / 2 if reg_ else 500)
            y = by0 + bh0 + 6 * s if low else by0 - h - 6 * s
        else:                                           # a side bar or a window: beside it
            x = bx0 + bw0 + 8 * s
            if x + w > rw_ - 4 * s:
                x = bx0 - w - 8 * s
    elif x < 4 * s:
        # no room left of the panel (docked left, or a narrow view): to its right, else under the hovered thing,
        # never over what the tip explains
        if pr[0] + pr[2] + 8 * s + w <= rw_ - 4 * s:
            x = pr[0] + pr[2] + 8 * s
        else:
            x, y = tx, ty - h - 6 * s
    x = round(max(4 * s, min(x, rw_ - w - 4 * s)))
    top_free = (reg_.height - state.get("_head_off", 0.0)) if reg_ else None     # below the view's header
    y = round(max(4 * s, min(y, top_free - h - 4 * s) if reg_ else y))
    rr(x - 1, y - 3 * s, w + 2, h + 2, 9 * s, (0, 0, 0, 0.25))                     # a soft drop shadow
    card(x, y, w, h, round(8 * s), hexc("16181b", 0.98), hexc("3d4148"))
    if anim:
        t = tex(anim)
        n = max(int(round(t.width / (t.height * 1.6))), 1) if t is not None else 1
        frame = int((time.time() - state["hover_t"]) * 8.0) % n
        ax, ay = x + (w - aw) / 2, y + h - 10 * s - ah
        rr(ax - 1, ay - 1, aw + 2, ah + 2, 6 * s, LINE_HI)
        image(anim, ax, ay, aw, ah, 1.0, (frame / n, (frame + 1) / n))
        top = ay - 6 * s
    else:
        top = y + h - 6 * s
    text(round(x + 12 * s), round(top - 12 * s), title, fs_t, hexc("ececee"), bold=True)
    for i, l in enumerate(lines):
        text(round(x + 12 * s), round(top - 27 * s - 14 * s * i), l, fs_d, hexc("a4aab3"))


# ----- History (the active part's construction steps) -------------------------

def _sel_mod(o):
    """The modifier selected in the History of this object (or None)."""
    if o is None:
        return None
    name = hud.selected_mod.get(o.name)
    m = o.modifiers.get(name) if name else None
    if name and m is None:
        hud.selected_mod.pop(o.name, None)
    return m


def _hist_obj(context):
    o = context.active_object
    if o is not None and o.type == 'CURVE':
        return o              # a curve's History: its shape, its tube / ribbon, its modifiers
    if o is None or o.type != 'MESH' or not hasattr(o, "modpro_hist"):
        return None
    if any(k in o for k in ("modpro_weld", "modpro_sdf", "modpro_sweep", "modpro_edgecut_data")):
        return None          # generated objects have no construction history
    return o


HROW = 26
HIST_BTNS = (('UP', "Up"), ('DOWN', "Down"), ('DUPLICATE', "Copy"), ('DELETE', "Delete"),
             ('RECORD', "Record"))
HIST_BTN_ROW2 = 28        # the second row of History buttons: Delete History (and To Sel. with several parts)


def _hist_others(context):
    """The other selected mesh parts a step can be copied to."""
    o = context.active_object
    try:
        return [x for x in context.selected_objects if x is not o and x.type == 'MESH']
    except (AttributeError, ReferenceError):
        return []


def _move_kind(st):
    """A MOVE step's tag: "marks" (only sharp / seam / crease marks changed) or "position" (points moved)."""
    from . import history
    try:
        d = history._unpack(st.data) if st.data else {}
    except Exception:
        return ""
    return "position" if d.get("m") else ("marks" if (d.get("k") or d.get("s")) else "")


def _hist_blocked(h, i, a):
    """Why Up / Down can't move step i (a CHECKPOINT keeps its place: nothing moves across it), or ""."""
    j = i - 1 if a == 'UP' else i + 1
    if not 0 <= i < len(h.steps):
        return ""
    if not 0 <= j < len(h.steps):
        return "Already the first step" if a == 'UP' else "Already the last step"
    for k in (i, j):
        st = h.steps[k]
        if st.enabled and st.op == 'CHECKPOINT':
            return "A manual topology edit keeps its place: steps can't move across it"
    return ""


def _lock_icon(cx, cy, size, col):
    """A small padlock (CHECKPOINT rows): a rounded body and its shackle."""
    bw, bh = size * 0.72, size * 0.5
    bx, by = cx - bw / 2, cy - size * 0.45
    rr(round(bx), round(by), round(bw), round(bh), max(1.0, size * 0.1), col)
    r_ = size * 0.24
    pts = [(cx + r_ * math.cos(math.pi * t / 12), by + bh + size * 0.08 + r_ * math.sin(math.pi * t / 12))
           for t in range(0, 13)]
    pts = [(cx + r_, by + bh)] + pts + [(cx - r_, by + bh)]
    _aa_line(pts, col, max(1.2, size * 0.11), closed=False)


HIST_MAX_ROWS = 5      # pinned History shows this many rows; the wheel over them scrolls the rest


MOD_ICONS = {'BEVEL': "mod_bevel", 'ARRAY': "mod_array", 'BOOLEAN': "mod_boolean", 'MIRROR': "mod_mirror",
             'WEIGHTED_NORMAL': "mod_normals", 'SOLIDIFY': "mod_solidify", 'SUBSURF': "mod_subsurf",
             'MULTIRES': "mod_subsurf"}


_INTERNAL = {"MP Stencil Normals", "MP Cuts", "MP Shade Capture", "MP Shade Restore"}        # shading helpers, not work of the user


def _hist_mods(o):
    """The object's modifiers as History rows (they act after every step, live)."""
    from .hs_tools import _twin
    if o is None:
        return []
    from .cutsteps import OPS, _mods
    h = getattr(o, "modpro_hist", None)
    mine = {n for st in h.steps if st.op in OPS for n in _mods(st)} if h is not None else set()     # shown as steps
    return [m for m in o.modifiers if not _twin(m) and m.name not in mine and m.name not in _INTERNAL and not m.name.startswith("MP Cuts")]


def _hist_window(h, extra=0):
    """(first row, rows shown) of the History list (row 0 = Base, row i+1 = step i, then the modifiers). Keeps
    the selected step in view when the selection changes, otherwise keeps the user's wheel position."""
    total = len(h.steps) + 1 + extra
    k = min(total, HIST_MAX_ROWS)
    start = state.get("hist_scroll", 0)
    act_row = h.active + 1 if 0 <= h.active < len(h.steps) else None
    if act_row is not None and state.get("hist_last_active") != (h.id_data.name, h.active):
        state["hist_last_active"] = (h.id_data.name, h.active)
        if act_row < start:
            start = act_row
        elif act_row >= start + k:
            start = act_row - k + 1
    start = max(0, min(start, total - k))
    state["hist_scroll"] = start
    return start, k


def _history_height(context, w, s):
    o = _hist_obj(context)
    if o is None or not state.get("hist_open", True):
        return 0
    if o.type == 'CURVE':
        k = min(len(_curve_rows(o)), HIST_MAX_ROWS)
        return 6 * s + k * HROW * s + 8 * s + 30 * s + 30 * s + 22 * s + 6 * s
    h = o.modpro_hist
    n = len(h.steps)
    nm = len(_hist_mods(o))
    if n == 0 and nm == 0:
        return 0        # header only: "no steps yet"
    from . import history
    extra = 0
    if 0 <= h.active < n and _sel_mod(o) is None and (history.is_locked(h, h.active) or
                                                      (h.steps[h.active].broken and h.steps[h.active].enabled)):
        extra = 30 * s
    total = n + 1 + nm
    k = min(total, HIST_MAX_ROWS)
    more = 14 * s if total > HIST_MAX_ROWS else 0
    return 6 * s + k * HROW * s + more + 8 * s + extra + 30 * s + HIST_BTN_ROW2 * s + 22 * s + 6 * s


CURVE_FEATS = (("TUBE", "Tube", "tube"), ("RIBBON", "Ribbon", "c_line"))


def _curve_feat_on(o, key):
    cu = o.data
    if key == "TUBE":
        return cu.bevel_depth > 0
    return cu.extrude > 0


def _curve_feat_present(o, key):
    """On, or switched off with its eye (its value kept, to come back with the same size)."""
    return _curve_feat_on(o, key) or ("mk_off_" + key.lower()) in o.keys()


def _curve_rows(o):
    """Rows of a curve's History: (key, name, icon, enabled)."""
    s = o.modpro
    base = "Base: " + (KIND_NAMES.get(s.kind, s.kind.title()) if s.live and s.kind != 'NONE' else "Curve")
    rows = [("BASE", base, "proc", True)]
    for key, name, ic in CURVE_FEATS:
        if _curve_feat_present(o, key):
            rows.append((key, name, ic, _curve_feat_on(o, key)))
    for m in o.modifiers:
        rows.append((("m", m.name), m.name, MOD_ICONS.get(m.type, "proc"), m.show_viewport))
    return rows


KIND_NAMES = {'C_RECT': "Rectangle", 'C_CIRCLE': "Circle", 'C_POLY': "Polygon", 'C_LINE': "Line"}


def _draw_curve_history(context, c, o, x, y, top, w, hh, s, open_):
    """History of a curve: the shape it starts from, then what turns it into a solid (Tube, Ribbon), then
    its modifiers. Pick one to edit it in the balloon; the eye turns it off, × removes it."""
    rows = _curve_rows(o)
    feat = hud.selected_feat.get(o.name)
    selm = _sel_mod(o)
    n = len(rows) - 1
    if not open_:
        return y
    hx = SEC_HEX["curvas"]
    yy = top - hh - 6 * s
    for key, name, ic, enabled in rows[:HIST_MAX_ROWS]:
        yy -= HROW * s
        rx, rw = x + 8 * s, w - 16 * s
        is_mod = isinstance(key, tuple)
        sel = (selm is not None and is_mod and selm.name == key[1]) or (not is_mod and selm is None and feat == key)
        act = ("hmod", key[1]) if is_mod else ("cfeat", key)
        hov = c.hit(rx, yy, rw - (50 * s if key != "BASE" else 0), HROW * s - 2 * s, act)
        if sel:
            card(rx, yy, rw, HROW * s - 2 * s, 6 * s, _mix(hexc(hx), CARD2, 0.14), hexc(hx, 0.7))
        elif hov:
            rr(rx, yy, rw, HROW * s - 2 * s, 6 * s, hexc("ffffff", 0.04))
        a = 1.0 if enabled else 0.35
        if is_mod:
            text(rx + 8 * s, yy + 8 * s, "M", 8 * s, hexc("a78bfa", 0.8))
        _row_icon(ic, name, rx + 24 * s, yy + 4 * s, 16 * s, a, "a78bfa" if is_mod else A2.sec_hex("curvas"))
        text(rx + 46 * s, yy + 8 * s, wrap(name, 9.5 * s, rw - 110 * s, 1)[0], 9.5 * s,
             (TXT if sel else MUTED) if a == 1.0 else DIM)
        if key == "BASE":
            continue
        dx_ = rx + rw - 48 * s                       # ×: remove it
        dh = c.hit(dx_, yy, 22 * s, HROW * s - 2 * s, ("cfeat_del", key))
        if dh:
            rr(dx_ + 2 * s, yy + 2 * s, 18 * s, HROW * s - 6 * s, 5 * s, hexc("f87171", 0.18))
        if hov or dh or sel:
            xc, yc, k_ = dx_ + 11 * s, yy + 11 * s, 3.6 * s
            colx = hexc("f87171") if dh else MUTED
            _aa_line([(xc - k_, yc - k_), (xc + k_, yc + k_)], colx, 1.5 * s, closed=False)
            _aa_line([(xc - k_, yc + k_), (xc + k_, yc - k_)], colx, 1.5 * s, closed=False)
        ex = rx + rw - 24 * s
        eh = c.hit(ex, yy, 22 * s, HROW * s - 2 * s, ("cfeat_eye", key))
        _eye(ex + 11 * s, yy + 12 * s, 6 * s, (TXT if eh else MUTED) if enabled else DIM, enabled)
    yy -= 8 * s
    # add what isn't there yet
    yy -= 26 * s
    adds = [(k_, nm) for k_, nm, _ic in CURVE_FEATS if not _curve_feat_present(o, k_)]
    bw = (w - 20 * s - 4 * s) / 2
    for i, (k_, nm) in enumerate(adds[:2]):
        _chip(c, x + 10 * s + i * (bw + 4 * s), yy, bw, 24 * s, "+ " + nm, ("cfeat_add", k_), s)
    if not adds:
        text(x + w / 2, yy + 8 * s, "Tube and Ribbon are on", 8 * s, DIM, 'C')
    yy -= 30 * s
    bw = (w - 20 * s - 4 * 4 * s) / 3
    for i, (a_, lab) in enumerate((('UP', "Up"), ('DOWN', "Down"), ('BAKE', "To Mesh"))):
        _chip(c, x + 10 * s + i * (bw + 4 * s), yy, bw, 24 * s, lab, ("chist", a_), s)
    yy -= 22 * s
    text(x + w / 2, yy + 7 * s, "Pick a step: its values are in its balloon", 8 * s, DIM, 'C')
    return y


def _curve_action(context, act):
    o = _hist_obj(context)
    if o is None or o.type != 'CURVE':
        return
    cu = o.data
    kind, key = act[0], act[1] if len(act) > 1 else None
    if kind == "cfeat":
        hud.selected_mod.pop(o.name, None)
        hud.selected_feat[o.name] = key
        hud.undismiss(o)
    elif kind in ("cfeat_eye", "cfeat_del", "cfeat_add") and isinstance(key, tuple):
        m = o.modifiers.get(key[1])
        if m is not None:
            if kind == "cfeat_eye":
                m.show_viewport = not m.show_viewport
            else:
                o.modifiers.remove(m)
                hud.selected_mod.pop(o.name, None)
    elif kind == "cfeat_add":
        if key == "TUBE":
            cu.bevel_mode = 'ROUND'
            cu.bevel_depth = o.get("mk_off_tube", 0.05) or 0.05
            cu.bevel_resolution = max(cu.bevel_resolution, 4)
            cu.use_fill_caps = True
        else:
            cu.extrude = o.get("mk_off_ribbon", 0.25) or 0.25
        o.pop("mk_off_" + key.lower(), None)
        hud.selected_mod.pop(o.name, None)
        hud.selected_feat[o.name] = key
        hud.undismiss(o)
        toast(f"{'Tube' if key == 'TUBE' else 'Ribbon'} added · its values are in the balloon")
    elif kind == "cfeat_eye":
        prop = "bevel_depth" if key == "TUBE" else "extrude"
        k_ = "mk_off_" + key.lower()
        if getattr(cu, prop) > 0:
            o[k_] = getattr(cu, prop)
            setattr(cu, prop, 0.0)
        else:
            setattr(cu, prop, o.get(k_, 0.05 if key == "TUBE" else 0.25))
            o.pop(k_, None)
    elif kind == "cfeat_del":
        prop = "bevel_depth" if key == "TUBE" else "extrude"
        setattr(cu, prop, 0.0)
        o.pop("mk_off_" + key.lower(), None)
        if hud.selected_feat.get(o.name) == key:
            hud.selected_feat.pop(o.name, None)
        toast(f"{'Tube' if key == 'TUBE' else 'Ribbon'} removed")
    elif kind == "chist":
        m = _sel_mod(o)
        if key == 'BAKE':
            if context.mode != 'OBJECT':
                toast("Convert in Object Mode")
                return
            bpy.ops.modpro.curve_to_mesh()
            return
        if m is not None:
            mods = o.modifiers
            i = list(mods).index(m)
            j = i - 1 if key == 'UP' else i + 1
            if 0 <= j < len(mods):
                mods.move(i, j)
        else:
            toast("Up / Down move a modifier: pick one first")
    bpy.ops.ed.undo_push(message="Curve History")
    invalidate()
    hud.tag_redraw()


def _row_icon(ic, name, x, y, size, a, hex_):
    """A History row's icon: the vector glyph in the A2 panel (tinted like its kind), else the PNG."""
    if A2.on():
        from . import vicons as VI
        vn = VI.for_tile(ic if ic != "proc" else None, name.split(": ")[-1]) or ("edit_mode" if ic == "proc" else None)
        if vn and VI.draw(vn, x, y, size, hexc(hex_.lstrip("#"), a)):
            return
    image(ic, x, y, size, size, a)


def _hist_head(o, x, top, w, hh, s, sec, label):
    """The History card's title row: icon, title, the part's name and, on the right, how many steps it has. The
    name gets what room the count leaves (cut with "…"), so the two never run into each other."""
    ix, iy = x + 10 * s, top - hh / 2 - 12 * s
    if A2.on():                   # the same clock icon and title as the one-line History bar
        A2._icon("History", ix + 7 * s, top - hh / 2, 14 * s, hexc(A2.BRAND2))
        text(ix + 20 * s, top - hh / 2 - 4 * s, "History", 11 * s, TXT, bold=True)
        nx = ix + 20 * s + tw("History", 11 * s) + 8 * s
    else:
        hx = SEC_HEX[sec]
        card(ix, iy, 24 * s, 24 * s, 6 * s, _mix(hexc(hx), CARD2, 0.16), hexc(hx, 0.35))
        image("sec_" + sec, ix + 4 * s, iy + 4 * s, 16 * s, 16 * s)
        text(ix + 34 * s, top - hh / 2 - 4 * s, "HISTORY", 10 * s, TXT, bold=True, spacing=0.6 * s)
        nx = ix + 34 * s + tw("HISTORY", 10 * s) + 18 * s
    lx = x + w - 26 * s
    lab_w = tw(label, 8 * s)
    room = lx - lab_w - 8 * s - nx
    if room < 24 * s:             # too little room for both: the count wins, the name shows in full when open
        label = wrap(label, 8 * s, max(lx - nx - 30 * s, 20 * s), 1)[0]
        room = lx - tw(label, 8 * s) - 8 * s - nx
    text(lx, top - hh / 2 - 3.5 * s, label, 8 * s, DIM, 'R')
    if room >= 18 * s:
        text(nx, top - hh / 2 - 4 * s, A2._cut(o.name, 9 * s, room), 9 * s, DIM)


def _draw_history(context, c, x, top, w, s):
    from . import geomops as G
    from . import history
    o = _hist_obj(context)
    if o.type == 'CURVE':
        open_ = state.get("hist_open", True)
        hh = 40 * s
        body = _history_height(context, w, s)
        y = top - hh - body
        card(x, y, w, hh + body, 10 * s, CARD2, LINE)
        hov = c.hit(x, top - hh, w, hh, ("hist_toggle",))
        if hov:
            rr(x + 1, top - hh + 1, w - 2, hh - 2, 9 * s, hexc("ffffff", 0.025))
        n_ = len(_curve_rows(o)) - 1
        _hist_head(o, x, top, w, hh, s, "curvas", f"{n_} step{'s' if n_ != 1 else ''}" if n_ else "shape only")
        chevron(x + w - 14 * s, top - hh / 2, 3.5 * s, MUTED, open_)
        return _draw_curve_history(context, c, o, x, y, top, w, hh, s, open_)
    h = o.modpro_hist
    n = len(h.steps)
    open_ = state.get("hist_open", True)
    hh = 40 * s
    body = _history_height(context, w, s)
    y = top - hh - body
    hx = A2.BRAND if A2.on() else SEC_HEX["editar"]     # A2: the selected step is a selection: brand
    card(x, y, w, hh + body, 10 * s, CARD2, LINE)
    hov = c.hit(x, top - hh, w, hh, ("hist_toggle",))
    if hov:
        rr(x + 1, top - hh + 1, w - 2, hh - 2, 9 * s, hexc("ffffff", 0.025))
    chevron(x + w - 14 * s, top - hh / 2, 3.5 * s, MUTED, open_)
    mods = _hist_mods(o)
    nm = len(mods)
    label = f"{n} step{'s' if n != 1 else ''}" if n else ("" if nm else "no steps yet")
    if nm:
        label = (label + " · " if label else "") + f"{nm} modifier{'s' if nm != 1 else ''}"
    selm = _sel_mod(o)
    if not open_ and selm is not None:
        label += " · " + wrap(selm.name, 8 * s, 90 * s, 1)[0]
    elif not open_ and 0 <= h.active < n:
        label += " · " + wrap(h.steps[h.active].name, 8 * s, 90 * s, 1)[0]      # collapsed: which step is active
    _hist_head(o, x, top, w, hh, s, "editar", label)
    if hov and n == 0:
        state["tip"] = ("History", "Every Mako edit on this part becomes a step here, editable later", x, top - hh)
    if not open_:
        return y
    yy = top - hh - 6 * s
    if n == 0 and nm == 0:
        return y
    rows = [(-1, "Base: " + (o.modpro.kind.title() if h.base_mesh is None and o.modpro.kind != 'NONE' else "original mesh"),
             "proc", True, False, False)]
    ops_ = {}
    for i, st in enumerate(h.steps):
        rows.append((i, st.name, G.ICONS.get(st.op, "proc"), st.enabled, history.is_locked(h, i), st.broken))
        ops_[i] = st.op
    for m in mods:      # modifiers come after the steps: they work on the result, live
        rows.append((("m", m.name), m.name, MOD_ICONS.get(m.type, "proc"), m.show_viewport, False, False))
    first, k = _hist_window(h, nm)
    above, below = first, len(rows) - first - k
    # the wheel over the rows scrolls the History alone (registered first, so the rows' own clicks win)
    c.hit(x, yy - k * HROW * s - (14 * s if len(rows) > HIST_MAX_ROWS else 0), w, k * HROW * s + 6 * s, ("hist_rows",))
    rows = rows[first:first + k]
    for idx, name, ic, enabled, locked, broken in rows:
        yy -= HROW * s
        rx, rw = x + 8 * s, w - 16 * s
        is_mod = isinstance(idx, tuple)
        if is_mod:
            sel = selm is not None and selm.name == idx[1]
            hov = c.hit(rx, yy, rw - 26 * s, HROW * s - 2 * s, ("hmod", idx[1]))
            if idx[1] == mods[0].name and n + 1 > 0:        # a thin line where the steps end and the modifiers start
                rr(rx + 6 * s, yy + HROW * s - 1.5 * s, rw - 12 * s, 1, 0, LINE)
            if sel:
                card(rx, yy, rw, HROW * s - 2 * s, 6 * s, _mix(hexc(hx), CARD2, 0.14), hexc(hx, 0.7))
            elif hov:
                rr(rx, yy, rw, HROW * s - 2 * s, 6 * s, hexc("ffffff", 0.04))
            a = 1.0 if enabled else 0.35
            text(rx + 8 * s, yy + 8 * s, "M", 8 * s, hexc("a78bfa", 0.8))
            _row_icon(ic, name, rx + 24 * s, yy + 4 * s, 16 * s, a, "a78bfa")
            text(rx + 46 * s, yy + 8 * s, wrap(name, 9.5 * s, rw - 110 * s, 1)[0], 9.5 * s,
                 (TXT if sel else MUTED) if a == 1.0 else DIM)
            text(rx + rw - 32 * s, yy + 8.5 * s, "live", 7.5 * s, DIM, 'R')
            ex = rx + rw - 24 * s
            eh = c.hit(ex, yy, 22 * s, HROW * s - 2 * s, ("hmod_eye", idx[1]))
            _eye(ex + 11 * s, yy + 12 * s, 6 * s, (TXT if eh else MUTED) if enabled else DIM, enabled)
            if hov:
                state["tip"] = (name, "Modifier · works on the result of the steps above, live. "
                                "Up / Down / Copy / Delete act on it; Bake applies it", rx, yy)
            continue
        sel = h.active == idx and selm is None
        op_ = ops_.get(idx)
        if op_ == 'CHECKPOINT' and idx > 0:      # a line above it: the steps before it are locked behind it
            rr(rx + 6 * s, yy + HROW * s - 1.5 * s, rw - 12 * s, 1, 0, LINE_HI)
        hov = c.hit(rx, yy, rw - (26 * s if idx >= 0 else 0), HROW * s - 2 * s, ("hstep", idx))
        if sel:
            card(rx, yy, rw, HROW * s - 2 * s, 6 * s, _mix(hexc(hx), CARD2, 0.14), hexc(hx, 0.7))
        elif hov:
            rr(rx, yy, rw, HROW * s - 2 * s, 6 * s, hexc("ffffff", 0.04))
        a = 1.0 if enabled and not locked else 0.35
        if idx >= 0:
            text(rx + 8 * s, yy + 8 * s, f"{idx + 1}", 8.5 * s, DIM)
        if op_ == 'CHECKPOINT':
            _lock_icon(rx + 32 * s, yy + 12 * s, 14 * s, (*(TXT if sel else MUTED)[:3], a))
        else:
            _row_icon(ic, name, rx + 24 * s, yy + 4 * s, 16 * s, a, A2.BRAND2)
        col = TXT if sel else MUTED
        text(rx + 46 * s, yy + 8 * s, wrap(name, 9.5 * s, rw - 110 * s, 1)[0], 9.5 * s,
             col if a == 1.0 else DIM)
        tag = "locked" if locked else (history.broken_word(h, idx) if broken and enabled else "")
        if not tag and op_ == 'MOVE':
            tag = _move_kind(h.steps[idx])
        show_x = idx >= 0 and (hov or sel)
        if tag:
            text(rx + rw - (54 if show_x else 32) * s, yy + 8.5 * s, tag, 7.5 * s, hexc("f87171") if broken else DIM, 'R')
        if show_x:                      # delete this step (also: right-click the row, or Del over it)
            dx_ = rx + rw - 48 * s
            dh = c.hit(dx_, yy, 22 * s, HROW * s - 2 * s, ("hdel", idx))
            if dh:
                rr(dx_ + 2 * s, yy + 2 * s, 18 * s, HROW * s - 6 * s, 5 * s, hexc("f87171", 0.18))
            xc, yc, k_ = dx_ + 11 * s, yy + 11 * s, 3.6 * s
            colx = hexc("f87171") if dh else MUTED
            _aa_line([(xc - k_, yc - k_), (xc + k_, yc + k_)], colx, 1.5 * s, closed=False)
            _aa_line([(xc - k_, yc + k_), (xc + k_, yc - k_)], colx, 1.5 * s, closed=False)
            if dh:
                state["tip"] = ("Delete step", "Remove this step and rebuild the part · also: Del with the mouse "
                                "over it, or right-click > Delete Step", dx_, yy)
                state["tip_fast"] = True
        if hov and idx >= 0 and not (show_x and state.get("tip", (None,))[0] == "Delete step"):
            word_, why_ = history.status(h, idx)
            bits_ = [b_ for b_ in (why_ or history.step_summary(h.steps[idx], 3),) if b_]
            bits_.append("Right-click: rename, turn off, bake up to here…")
            state["tip"] = (f"{idx + 1}. {name}", " · ".join(bits_), rx, yy)
        if idx >= 0:
            ex = rx + rw - 24 * s
            eh = c.hit(ex, yy, 22 * s, HROW * s - 2 * s, ("heye", idx))
            _eye(ex + 11 * s, yy + 12 * s, 6 * s, (TXT if eh else MUTED) if enabled else DIM, enabled)
    if above or below:
        yy -= 14 * s
        hint = "  ·  ".join(t_ for t_ in (f"↑ {above} more" if above else "", f"↓ {below} more" if below else "") if t_)
        text(x + w / 2, yy + 3 * s, hint + "  (wheel here)", 7.5 * s, DIM, 'C')
    yy -= 8 * s
    if 0 <= h.active < n and selm is None:
        if history.is_locked(h, h.active):
            yy -= 26 * s
            if _chip(c, x + 10 * s, yy, w - 20 * s, 24 * s,
                     f"Locked by hand edit {history.last_checkpoint(h) + 1} · Unlock (drop that edit)",
                     ("hist", 'UNLOCK'), s, hexc("f87171")):
                state["tip"] = ("Locked", history.lock_reason(h, h.active) + " (right-click the step)", x, yy)
            yy -= 4 * s
        elif h.steps[h.active].broken and h.steps[h.active].enabled:
            yy -= 26 * s
            text(x + w / 2, yy + 8 * s, "Didn't work after an earlier change · skipped" if history.failed_there(
                h, h.active) else "Not found after an earlier change · skipped", 9 * s, hexc("f87171"), 'C')
            yy -= 4 * s
    # buttons: the step's actions, then (a row of its own) the part's whole history
    yy -= 26 * s
    nb = len(HIST_BTNS)
    bw = (w - 20 * s - (nb - 1) * 4 * s) / nb
    for i, (act, label) in enumerate(HIST_BTNS):
        bx = x + 10 * s + i * (bw + 4 * s)
        why = _hist_blocked(h, h.active, act) if act in ('UP', 'DOWN') and selm is None else ""
        if why:
            _chip(c, bx, yy, bw, 24 * s, label, ("hist_blocked", why), s, off=True)
        else:
            _chip(c, bx, yy, bw, 24 * s, label, ("hist", act), s)
    yy -= HIST_BTN_ROW2 * s
    others = _hist_others(context) if selm is None and 0 <= h.active < n else []
    row2 = [('BAKE', "Apply" if selm is not None else "Delete History")]
    if others:
        row2.append(('COPY_TO', "To Sel."))
    bw2 = (w - 20 * s - (len(row2) - 1) * 4 * s) / len(row2)
    for i, (act, label) in enumerate(row2):
        bx = x + 10 * s + i * (bw2 + 4 * s)
        if _chip(c, bx, yy, bw2, 24 * s, label, ("hist", act), s):
            state["tip"] = {
                'BAKE': ("Apply modifier", "Make the selected modifier part of the mesh") if selm is not None else
                ("Delete History", "Bake what you see into the mesh (steps, cuts, stencils, modifiers) and clear the list"),
                'COPY_TO': ("Copy to selected", f"Add this step to the {len(others)} other selected "
                            f"part{'s' if len(others) != 1 else ''} too (found there by its place on the part)")}[act] \
                + (bx, yy)
    yy -= 22 * s
    text(x + w / 2, yy + 7 * s, "The selected " + ("modifier" if selm is not None else "step") + "'s values are in its balloon",
         8 * s, DIM, 'C')
    return y


def _arrange_action(context, act):
    from . import arrange as AR
    ui = context.window_manager.modpro_ui
    kind = act[0]
    if kind == "arrange_reset":
        if AR.restore(context):
            ui.align_x = ui.align_y = ui.align_z = False
            ui.spread_axis = 'NONE'
            bpy.ops.ed.undo_push(message="Put back")
            toast("Back where they were")
        invalidate()
        return
    if context.mode == 'EDIT_MESH':
        # points: ALIGN X / Y / Z flattens them on that world axis (a History step, adjustable in its balloon)
        if kind == "align_axis":
            try:
                r = bpy.ops.modpro.flatten(plane=act[1], level=ui.align_anchor)
            except RuntimeError as e:
                r = {'CANCELLED'}
            toast(f"Points flattened on {act[1]}" if 'FINISHED' in r else "Select two or more points")
        elif kind == "align_anchor":
            AR._busy[0] = True
            try:
                ui.align_anchor = act[1]
            finally:
                AR._busy[0] = False
        else:
            toast("Spread works on parts, in Object Mode")
        invalidate()
        return
    objs = AR._parts(context)
    if context.mode != 'OBJECT' or len(objs) < 2:
        toast("Select two or more parts (Object Mode)")
        return
    context.view_layer.update()
    if AR._fresh(objs):                 # a new selection, or parts moved by hand: start clean from here
        ui.align_x = ui.align_y = ui.align_z = False
        ui.spread_axis = 'NONE'
        AR.reset_session()
    if kind == "align_axis":
        prop = "align_" + act[1].lower()
        setattr(ui, prop, not getattr(ui, prop))
        if getattr(ui, prop) and ui.spread_axis == act[1]:
            ui.spread_axis = 'NONE'
    elif kind == "spread_axis":
        ui.spread_axis = 'NONE' if ui.spread_axis == act[1] else act[1]
        if ui.spread_axis != 'NONE':
            setattr(ui, "align_" + act[1].lower(), False)
    elif kind == "align_anchor":
        AR._busy[0] = True
        try:
            ui.align_anchor = act[1]
        finally:
            AR._busy[0] = False
    msg = AR.apply(context)
    if msg:
        toast(msg)
    else:
        bpy.ops.ed.undo_push(message="Align")
    invalidate()


def _hist_mod_action(context, key, what):
    """History buttons while a modifier is selected: move, copy, delete or bake (apply) it."""
    o = _hist_obj(context)
    m = _sel_mod(o)
    if m is None:
        return
    mods = o.modifiers
    i = list(mods).index(m)
    if what in {'UP', 'DOWN'}:
        j = i - 1 if what == 'UP' else i + 1
        if 0 <= j < len(mods):
            mods.move(i, j)
    elif what == 'DUPLICATE':
        with context.temp_override(object=o, active_object=o):
            bpy.ops.object.modifier_copy(modifier=m.name)
        hud.selected_mod[o.name] = mods[i + 1].name
    elif what == 'DELETE':
        name = m.name
        from . import cutsteps
        c = next((c for x, c in cutsteps.cuts(o) if x == m), None)
        if c is not None:
            cutsteps.drop_cut(o, m, c)          # a cut goes with its cutter
        else:
            mods.remove(m)
        hud.selected_mod.pop(o.name, None)
        toast(f"{name} removed")
    elif what == 'BAKE':
        name = m.name
        if context.mode != 'OBJECT':
            toast("Bake a modifier in Object Mode")
            return
        from . import cutpass
        cutpass.loosen(o)
        with context.temp_override(object=o, active_object=o):
            bpy.ops.object.modifier_apply(modifier=name)
        hud.selected_mod.pop(o.name, None)
        try:
            from . import history
            history.record_manual(o)        # its result becomes a step, so the History stays true to the mesh
        except Exception as e:
            print("Mako: bake modifier:", e)
        toast(f"{name} baked into the mesh")
    else:
        toast("Select a step to use this")
        return
    o.update_tag()
    invalidate()
    hud.tag_redraw()


def _chip(c, x, y, w, h, label, action, s, col=None, off=False):
    """A small button; off: greyed (it can't act now · a click says why). Returns hovered."""
    hov = c.hit(x, y, w, h, action)
    if off:
        card(x, y, w, h, 6 * s, CARD, LINE)
    else:
        card(x, y, w, h, 6 * s, HOVER if hov else CARD, (col or LINE_HI) if hov else LINE)
    size = 8.5 * s
    while tw(label, size) > w - 6 * s and size > 6 * s:
        size -= 0.5 * s
    text(x + w / 2, y + h / 2 - 3 * s, label, size, DIM if off else ((col or TXT) if hov else MUTED), 'C')
    return hov


def _eye(cx, cy, r, col, open_):
    import math
    sh = hud._sh()
    top = [(cx + r * math.cos(a), cy + r * 0.62 * math.sin(a)) for a in [math.pi * k / 10 for k in range(11)]]
    bot = [(cx + r * math.cos(a), cy - r * 0.62 * math.sin(a)) for a in [math.pi * k / 10 for k in range(11)]]
    gpu.state.line_width_set(1.3)
    sh.bind()
    sh.uniform_float("color", col)
    batch_for_shader(sh, 'LINE_STRIP', {"pos": top}).draw(sh)
    batch_for_shader(sh, 'LINE_STRIP', {"pos": bot}).draw(sh)
    if open_:
        rr(cx - r * 0.3, cy - r * 0.3, r * 0.6, r * 0.6, r * 0.3, col)
    else:
        batch_for_shader(sh, 'LINES', {"pos": [(cx - r, cy - r * 0.8), (cx + r, cy + r * 0.8)]}).draw(sh)
    gpu.state.line_width_set(1.0)


# ----- Settings card: live features of the active object (Weld, Sweep, SDF, Conform, Edge Cut) ----------

def _gn_row(m, name, label=None, kind=None, items=None):
    from .nature import input_ref
    data, prop = input_ref(m, name)
    if data is None:
        return None
    if kind is None:
        v = getattr(data, prop)
        kind = 'BOOL' if isinstance(v, bool) else ('INT' if isinstance(v, int) else 'FLOAT')
    return (label or name, data, prop, kind, items)


def live_settings(obj):
    """-> (title, icon, rows, owner) for the active object's live feature, or None.
    row = (label, data, prop, kind FLOAT/DIST/ANGLE/INT/BOOL/ENUM, items)"""
    if obj is None:
        return None
    from . import weld as WL, sweep as SW, sdf as SD, section as SC
    # weld: the weld itself, or a part that is welded
    w = obj if WL.weld_mod(obj) is not None else None
    if w is None and obj.type == 'MESH':
        for o in bpy.data.objects:
            m = WL.weld_mod(o)
            if m is not None and any(WL.get_input(m, f"Part {i}") is obj for i in range(1, WL.SLOTS + 1)):
                w = o
                break
    if w is not None:
        m = WL.weld_mod(w)
        rows = [_gn_row(m, "Bead Size", "Bead Size", 'DIST'),
                _gn_row(m, "Style", "Style", 'ENUM', ["Beads", "Smooth", "Square"]),
                _gn_row(m, "Ripple", "Ripple Spacing"), _gn_row(m, "Ripple Depth"),
                _gn_row(m, "Detail", "Bead Sides"), _gn_row(m, "Heat Marks"),
                _gn_row(m, "Heat Width", "Heat Width")]
        return ("Weld", "weld", [r for r in rows if r], w)
    h = SW.holder_of(obj) if obj.type in {'CURVE', 'MESH'} else None
    if h is not None and SW.sweep_mod(h) is not None:
        m = SW.sweep_mod(h)
        rows = [_gn_row(m, "Size", kind='DIST'), _gn_row(m, "Width Scale"), _gn_row(m, "Rotation", kind='ANGLE'),
                _gn_row(m, "Twist", kind='ANGLE'), _gn_row(m, "Taper End"), _gn_row(m, "Offset X", kind='DIST'),
                _gn_row(m, "Offset Y", kind='DIST'), _gn_row(m, "Corner Radius", kind='DIST'),
                _gn_row(m, "Corner Segments"), _gn_row(m, "Fill Caps")]
        return ("Sweep", "sweep_beam", [r for r in rows if r], h)
    h = SD.holder_of(obj)
    if h is not None:
        m = SD.sdf_mod(h)
        rows = [_gn_row(m, "Blend", kind='DIST'), _gn_row(m, "Voxel Size", "Detail (voxel)", 'DIST'),
                _gn_row(m, "Fillet Passes"), _gn_row(m, "Smooth"), _gn_row(m, "Grow", kind='DIST'),
                _gn_row(m, "Adaptivity")]
        sc = bpy.context.scene
        if hasattr(sc, "modpro_sdf_preview"):
            rows.append(("Preview while moving", sc, "modpro_sdf_preview", 'BOOL', None))
            if sc.modpro_sdf_preview:
                rows.append(("Preview Detail", sc, "modpro_sdf_preview_detail", 'ENUM_STR',
                             [("LOW", "Low"), ("MEDIUM", "Medium")]))
        return ("SDF Blend", "sdf_blend", [r for r in rows if r], h)
    m = SC.conform_mod(obj)
    if m is not None:
        rows = [_gn_row(m, "Offset", kind='DIST'), _gn_row(m, "Subdivide"), _gn_row(m, "Keep Thickness"),
                _gn_row(m, "Reach", kind='DIST')]
        return ("Conform", "conform", [r for r in rows if r], obj)
    from . import vfillet as VF, extras as EX, blenddetail as BD, panellines as PL
    pc = PL.owner_of(obj)
    if pc is not None:
        p = pc.modpro_pline
        rows = []
        if p.closed:
            rows.append(("Hatch", p, "hatch", 'BOOL', None))
        if not (p.hatch and p.closed):
            rows.append(("Groove", p, "groove_on", 'BOOL', None))
        if p.groove_on or p.hatch and p.closed:
            rows.append(("Width", p, "width", 'DIST', None))
        rows.append(("Corner Radius (G2)", p, "corner", 'DIST', None))
        if p.hatch and p.closed:
            rows.append(("Gap Depth", p, "hatch_depth", 'DIST', None))
        elif p.groove_on:
            rows += [("Depth", p, "depth", 'DIST', None),
                     ("Profile", p, "profile", 'ENUM_STR', [("U", "Round"), ("V", "V"), ("SQUARE", "Square")])]
        rows.append(("Rivets", p, "rivets", 'BOOL', None))
        if p.rivets:
            rows += [("Rivet Size", p, "rivet_size", 'DIST', None), ("Spacing", p, "rivet_spacing", 'DIST', None),
                     ("Distance", p, "rivet_offset", 'DIST', None),
                     ("Sides", p, "rivet_sides", 'ENUM_STR', [("BOTH", "Both"), ("LEFT", "Left"), ("RIGHT", "Right"),
                                                             ("NONE", "Centre")]),
                     ("Style", p, "rivet_style", 'ENUM_STR', [("DOME", "Dome"), ("FLAT", "Flat"), ("FLUSH", "Flush")])]
        return ("Panel Line", "panel_line", rows, pc)
    if BD.is_blended(obj):
        b = obj.modpro_blend
        return ("Blend Detail", "blend_detail", [
            ("Blend Height", b, "height", 'DIST', None), ("Stick", b, "strength", 'FLOAT', None),
            ("Smooth Shading", b, "normals", 'FLOAT', None), ("Offset", b, "offset", 'DIST', None),
            ("Follow Surface", b, "stick", 'BOOL', None)], obj)
    if VF.fillet_mod(obj) is not None:
        v = obj.modpro_vfillet
        return ("Variable Fillet", "vfillet", [
            ("Start Radius", v, "radius_start", 'DIST', None), ("End Radius", v, "radius_end", 'DIST', None),
            ("Change", v, "profile", 'ENUM_STR', [("LINEAR", "Linear"), ("SMOOTH", "Smooth"), ("MIDDLE", "Middle")]),
            ("Segments", v, "segments", 'INT', None), ("Shape", v, "shape", 'FLOAT', None),
            ("Flip", v, "flip", 'BOOL', None), ("Harden Normals", v, "harden", 'BOOL', None)], obj)
    if EX.carray_mods(obj)[0] is not None:
        c = obj.modpro_carray
        rows = [("Along", c, "axis", 'ENUM_STR', [("X", "X"), ("Y", "Y"), ("Z", "Z")]),
                ("Fill", c, "fit", 'ENUM_STR', [("CURVE", "Whole Curve"), ("COUNT", "Count")])]
        if c.fit == 'COUNT':
            rows.append(("Count", c, "count", 'INT', None))
        rows += [("Gap", c, "gap", 'DIST', None), ("Merge", c, "merge", 'BOOL', None),
                 ("Alternate Twist", c, "alternate", 'ANGLE', None)]
        return ("Curve Array", "curve_array", rows, obj)
    if obj.get("modpro_edgecut_data"):
        e = obj.modpro_edgecut
        return ("Edge Cut", "edge_cutter", [("Shape", e, "mode", 'ENUM_STR', [("CONTINUOUS", "G2"), ("ROUND", "Round"), ("CHAMFER", "Chamfer")]),
                                            ("Width", e, "width", 'DIST', None),
                                            ("Segments", e, "segments", 'INT', None)], obj)
    return None


LROW = 26


def _live_height(context, s):
    ls = live_settings(context.active_object)
    if ls is None:
        return None
    return 40 * s + (len(ls[2]) * LROW + 10) * s if state.get("live_open", True) else 40 * s


def _fmt_val(context, v, kind):
    from math import degrees
    if kind == 'DIST':
        a = abs(v)
        if a < 0.1:
            return f"{v * 1000:.1f} mm"
        if a < 1.0:
            return f"{v * 100:.1f} cm"
        return f"{v:.3f} m"
    if kind == 'ANGLE':
        return f"{degrees(v):.1f}°"
    if kind == 'INT':
        return str(int(v))
    return f"{v:.3g}"


def _draw_live(context, c, x, top, w, s):
    ls = live_settings(context.active_object)
    title, ic, rows, owner = ls
    hh = 40 * s
    h = _live_height(context, s)
    y = top - h
    hx = "e879f9"
    card(x, y, w, h, 10 * s, CARD2, hexc(hx, 0.45))
    hov = c.hit(x, top - hh, w, hh, ("live_toggle",))
    if hov:
        rr(x + 1, top - hh + 1, w - 2, hh - 2, 9 * s, hexc("ffffff", 0.025))
    ix, iy = x + 10 * s, top - hh / 2 - 12 * s
    card(ix, iy, 24 * s, 24 * s, 6 * s, _mix(hexc(hx), CARD2, 0.16), hexc(hx, 0.35))
    image(ic, ix + 4 * s, iy + 4 * s, 16 * s, 16 * s)
    text(ix + 34 * s, top - hh / 2 - 4 * s, f"{title.upper()} SETTINGS", 10 * s, TXT, bold=True, spacing=0.6 * s)
    text(x + w - 26 * s, top - hh / 2 - 3.5 * s, owner.name[:18], 8 * s, DIM, 'R')
    chevron(x + w - 14 * s, top - hh / 2, 3.5 * s, MUTED, state.get("live_open", True))
    if not state.get("live_open", True):
        return y
    yy = top - hh - 4 * s
    lw = 104 * s
    for i, (label, data, prop, kind, items) in enumerate(rows):
        ry = yy - (i + 1) * LROW * s
        text(x + 12 * s, ry + 8 * s, label, 9 * s, MUTED)
        fx, fw = x + 12 * s + lw, w - 24 * s - lw
        v = getattr(data, prop)
        if kind in {'ENUM', 'ENUM_STR'}:
            n = len(items)
            sw = fw / n
            for j, it in enumerate(items):
                val = it[0] if kind == 'ENUM_STR' else j
                lab = it[1] if kind == 'ENUM_STR' else it
                bx = fx + j * sw
                on = v == val
                bh = c.hit(bx, ry + 2 * s, sw - 2 * s, 20 * s, ("live_set", i, val))
                card(bx, ry + 2 * s, sw - 2 * s, 20 * s, 5 * s, ACC if on else (HOVER if bh else CARD),
                     ACC if on else LINE)
                text(bx + (sw - 2 * s) / 2, ry + 8.5 * s, lab, 8.5 * s, (1, 1, 1, 1) if on else MUTED, 'C')
            continue
        if kind == 'BOOL':
            bh = c.hit(fx, ry + 2 * s, 40 * s, 20 * s, ("live_set", i, not v))
            card(fx, ry + 4 * s, 34 * s, 16 * s, 8 * s, ACC if v else CHIP, ACC if v else LINE)
            rr(fx + (20 * s if v else 3 * s), ry + 7 * s, 11 * s, 10 * s, 5 * s, (1, 1, 1, 1))
            continue
        bh = c.hit(fx, ry + 2 * s, fw, 20 * s, ("live_num", i))
        card(fx, ry + 2 * s, fw, 20 * s, 5 * s, HOVER if bh else CARD, LINE_HI if bh else LINE)
        text(fx + 8 * s, ry + 8.5 * s, "‹", 9 * s, DIM)
        text(fx + fw - 8 * s, ry + 8.5 * s, "›", 9 * s, DIM, 'R')
        text(fx + fw / 2, ry + 8 * s, _fmt_val(context, v, kind), 9.5 * s, TXT, 'C')
        if bh:
            state["tip"] = (label, "Drag left/right to change · Shift: fine · Ctrl: steps", fx, ry)
    return y


# ----- one section card -----------------------------------------------------

def _shex(sec):
    """A section's colour: the A2 panel's (saturated category colours) while it is on, else the classic one."""
    return A2.sec_hex(sec) if A2.on() else SEC_HEX[sec]


def _vicon(png_key, txt, sec, x, y, size, a=1.0):
    """In the A2 panel, the vector glyph of a tool / section (tinted with its section colour) instead of the
    PNG; True when drawn (False: draw the PNG)."""
    if not A2.on():
        return False
    from . import vicons as VI
    vn = VI.for_tile(png_key, txt or "")
    if not vn and png_key and png_key.startswith("sec_"):
        vn = A2.sec_icon(png_key[4:]) if VI.has(A2.sec_icon(png_key[4:])) else None
    if not vn:
        return False
    try:
        return bool(VI.draw(vn, x, y, size, hexc(_shex(sec).lstrip("#"), a)))
    except SystemError:           # no GPU (a background run): nothing is drawn either way
        return False


def _draw_section(context, c, sec, title, x, top, w, s, floating=False):
    hx = _shex(sec)
    open_ = sec not in _fold_now()
    hh = 40 * s
    if sec == "biblioteca":
        body_h = _library_height(context, w, s) if open_ else 0
    else:
        rec = _cache_rec(context, sec) if open_ else None
        body_h = _body_height(rec, w, s) if open_ else 0
    h = hh + body_h
    y = top - h
    visible = c.clip is None or (y < c.clip[1] + c.clip[3] and top > c.clip[1])
    if visible:
        if floating:        # a soft shadow lifts the window off the viewport
            for i in range(6):
                rr(x - i * 1.5 * s, y - i * 2 * s, w + i * 3 * s, h + i * 2 * s, (10 + i * 2) * s,
                   (0, 0, 0, 0.07 * (1 - i / 6)))
        card(x, y, w, h, 10 * s, CARD2 if not floating else PANEL, LINE if not floating else hexc(hx, 0.55))
        hov = c.hit(x, top - hh, w - 54 * s, hh, ("float_head" if floating else "toggle", sec))
        # right side: pop out / dock, and close
        bx = x + w - 50 * s
        for j, name_ in enumerate(("sec_dock" if floating else "sec_float", "sec_close")):
            gx = bx + j * 24 * s
            gh = c.hit(gx, top - hh / 2 - 10 * s, 20 * s, 20 * s, (name_, sec))
            if gh:
                rr(gx, top - hh / 2 - 10 * s, 20 * s, 20 * s, 5 * s, hexc("ffffff", 0.06))
                state["tip"] = ({"sec_float": "Float", "sec_dock": "Dock", "sec_close": "Close"}[name_],
                                {"sec_float": "Pop this section out into its own window",
                                 "sec_dock": "Put it back into the Mako panel",
                                 "sec_close": "Hide this section"}[name_], gx, top - hh)
                state["tip_fast"] = True
            gc = TXT if gh else DIM
            cx_, cy_ = gx + 10 * s, top - hh / 2
            if name_ == "sec_close":          # ×
                d = 4 * s
                _lines([((cx_ - d, cy_ - d), (cx_ + d, cy_ + d)), ((cx_ - d, cy_ + d), (cx_ + d, cy_ - d))], gc)
            elif name_ == "sec_float":        # pop out: a window with an arrow leaving it
                _box_outline(cx_ - 6 * s, cy_ - 5 * s, 9 * s, 9 * s, gc)
                _lines([((cx_ - 1 * s, cy_ + 0 * s), (cx_ + 6 * s, cy_ + 7 * s)),
                        ((cx_ + 2 * s, cy_ + 7 * s), (cx_ + 6 * s, cy_ + 7 * s)),
                        ((cx_ + 6 * s, cy_ + 3 * s), (cx_ + 6 * s, cy_ + 7 * s))], gc)
            else:                               # dock: a window with its right side filled (the panel)
                _box_outline(cx_ - 6 * s, cy_ - 5 * s, 12 * s, 10 * s, gc)
                rr(cx_ + 2 * s, cy_ - 5 * s, 4 * s, 10 * s, 0, gc)
        ix, iy = x + 10 * s, top - hh / 2 - 12 * s
        card(ix, iy, 24 * s, 24 * s, 6 * s, _mix(hexc(hx), CARD2, 0.16), hexc(hx, 0.35))
        if not _vicon("sec_" + sec, "", sec, ix + 4 * s, iy + 4 * s, 16 * s):
            image("sec_" + sec, ix + 4 * s, iy + 4 * s, 16 * s, 16 * s)
        cnt = count_tools(sec, context)
        # the title keeps clear of the tool count (and the tutorial button): a long name ends in "…"
        room = (x + w - 76 * s - tw(cnt, 8 * s) - 8 * s - (38 * s if tutorial_url(sec) else 0)) - (ix + 34 * s)
        t_up = title.upper()
        sp_ = 0.6 * s

        def _tw_sp(t_):
            return sum(tw(ch, 10 * s) for ch in t_) + sp_ * max(len(t_) - 1, 0)
        if _tw_sp(t_up) > room:
            while t_up and _tw_sp(t_up.rstrip(" ,&") + "…") > room:
                t_up = t_up[:-1]
            t_up = t_up.rstrip(" ,&") + "…"
            if hov:
                state["tip"] = (title, "Drag the title to move the window" if floating else
                                "Click: open or close · drag it out to float it", x, top - hh)
        text(ix + 34 * s, top - hh / 2 - 4 * s, t_up, 10 * s, TXT, bold=True, spacing=sp_)
        chevron(x + w - 64 * s, top - hh / 2, 3.5 * s, MUTED, open_)
        text(x + w - 76 * s, top - hh / 2 - 3.5 * s, cnt, 8 * s, DIM, 'R')
        url = tutorial_url(sec)
        if url:
            bx = x + w - 84 * s - tw(cnt, 8 * s) - 20 * s
            th = c.hit(bx, top - hh / 2 - 9 * s, 18 * s, 18 * s, ("tutorial", url))
            card(bx, top - hh / 2 - 9 * s, 18 * s, 18 * s, 5 * s, hexc("2a1416") if th else CARD,
                 hexc("f87171", 0.8 if th else 0.45))
            sh = hud._sh()
            tri = [(bx + 6.5 * s, top - hh / 2 - 4.5 * s), (bx + 6.5 * s, top - hh / 2 + 4.5 * s),
                   (bx + 13 * s, top - hh / 2)]
            sh.bind()
            sh.uniform_float("color", hexc("f87171"))
            batch_for_shader(sh, 'TRIS', {"pos": tri}).draw(sh)
            if th:
                state["tip"] = ("Tutorial", url, bx, top - hh)
    if open_:
        if sec == "biblioteca":
            _draw_library(context, c, x, top - hh, w, s)
        else:
            _draw_body(context, c, sec, rec, x, top - hh, w, s)
    return y


COLS = 6


def _tile_geom(w, s):
    tw_ = (w - 2 * 10 * s - (COLS - 1) * 4 * s) / COLS
    return tw_, 34 * s, 62 * s


def _body_height(rec, w, s):
    if rec is None:
        return 0
    h = 6 * s
    if not rec["ready"]:
        return 40 * s
    _tw, _ib, th = _tile_geom(w, s)
    for title, ic, tiles in rec["groups"]:
        if title:
            h += 22 * s
            if _group_hint(title, tiles):
                h += 13 * s
        rows = (len(tiles) + COLS - 1) // COLS
        h += rows * th + 4 * s
    h += 16 * s * sum(len(wrap(n, 9 * s, w - 40 * s, 3)) for n, _e in rec["notes"])
    return h + 8 * s


def _poll(idname):
    mod, fn = idname.split(".")
    try:
        return getattr(getattr(bpy.ops, mod), fn).poll()
    except Exception:
        return False


def _why_not(context, idname):
    """A best guess at why a tool can't run, from its description and the current state."""
    d = _op_desc(idname).lower()
    o = context.active_object
    if idname in ("modpro.retopo_relax", "modpro.stick_to_live", "modpro.edit_edge_flow"):
        try:
            from . import live as LV
            if LV.live_object(context) is None:
                return "needs a Live surface (Make Live first)"
        except Exception:
            pass
        if o is None or o.type != 'MESH':
            return "select the retopo part"
    if "edit mode" in d and context.mode != 'EDIT_MESH':
        return "go to Edit Mode (Tab)"
    if "object mode" in d and context.mode != 'OBJECT':
        return "go back to Object Mode (Tab)"
    if o is None:
        return "select a part"
    n = len(context.selected_objects)
    if ("then" in d or "two" in d or "2" in d) and n < 2:
        return "select two parts (the active one last)"
    return "check the selection or the mode"


def _op_desc(idname):
    mod, fn = idname.split(".")
    try:
        return getattr(getattr(bpy.ops, mod), fn).get_rna_type().description
    except Exception:
        return ""


def _draw_body(context, c, sec, rec, x, top, w, s):
    yy = top - 6 * s
    if not rec["ready"]:
        text(x + w / 2, yy - 22 * s, "Select a part to use these tools", 9.5 * s, DIM, 'C')
        return
    tw_, ib, th = _tile_geom(w, s)
    hx = _shex(sec)
    for gi, (title, ic, tiles) in enumerate(rec["groups"]):
        head, hint_all = split_title(title)
        hint = _group_hint(title, tiles) if title else ""
        if title:
            yy -= 22 * s
            lw = text(x + w / 2, yy + 7 * s, head.upper(), 7.5 * s, DIM, 'C', spacing=1.3 * s)
            hline(x + 14 * s, x + w / 2 - lw / 2 - 8 * s, yy + 10 * s, LINE)
            hline(x + w / 2 + lw / 2 + 8 * s, x + w - 14 * s, yy + 10 * s, LINE)
            if hint:
                yy -= 13 * s
                text(x + w / 2, yy + 8 * s, "› " + hint, 8 * s, AMBER, 'C')
        for i, t in enumerate(tiles):
            col, row = i % COLS, i // COLS
            tx = x + 10 * s + col * (tw_ + 4 * s)
            ty = yy - (row + 1) * th
            if c.clip is not None and (ty > c.clip[1] + c.clip[3] or ty + th < c.clip[1]):
                continue
            ok = t["enabled"] and _poll(t["idname"])
            hov = c.hit(tx, ty, tw_, th, ("op", t["idname"], t["props"], ok, t["text"], t.get("icon"), sec))
            bx = tx + (tw_ - ib) / 2
            by = ty + th - ib - 2 * s
            if hov and ok:
                card(bx, by, ib, ib, 8 * s, _mix(hexc(hx), CARD, 0.14), hexc(hx, 0.75))
            else:
                card(bx, by, ib, ib, 8 * s, CARD, LINE)
            if not _vicon(t["icon"], t["text"], sec, bx + ib * 0.26, by + ib * 0.26, ib * 0.48, 1.0 if ok else 0.35):
                image(t["icon"] or ("sec_" + sec), bx + ib * 0.22, by + ib * 0.22, ib * 0.56, ib * 0.56,
                      1.0 if ok else 0.3)
            for li, line in enumerate(wrap(t["text"], 8 * s, tw_ + 2 * s, 2)):
                text(tx + tw_ / 2, by - 11 * s - li * 10 * s, line, 8 * s, MUTED if ok else DIM, 'C')
            if hov:
                why = hint_all or _why_not(context, t["idname"])
                state["tip"] = (t["text"], _op_desc(t["idname"]) if ok else "Not available now: " + why, tx, ty,
                                (t["idname"], t["props"]))
        rows = (len(tiles) + COLS - 1) // COLS
        yy -= rows * th + 4 * s
    for n, err in rec["notes"]:
        for line in wrap(n, 9 * s, w - 40 * s, 3):
            yy -= 16 * s
            text(x + 14 * s, yy + 4 * s, line, 9 * s, hexc("f87171") if err else DIM)


# ----- Library -------------------------------------------------------------

LIB_GROUPS = (('SIMPLE', "Simple"), ('PLASTIC', "Plastic"), ('METAL', "Metal"), ('GLASS', "Glass"))
# (the parts live in Create › Parts, with the M sizes and bolt variations)


def _mat_rows(ui, L):
    groups = []
    for g, title in LIB_GROUPS:
        if ui.lib_mat_group not in {'ALL', g}:
            continue
        items = [k for k, v in L.MATERIALS.items() if v[1] == g]
        if items:
            groups.append((title, items))
    return groups


def _active_libmat(context):
    from . import library as L
    o = context.active_object
    m = o.active_material if o is not None else None
    return m if L.library_material(m) else None


def _library_height(context, w, s):
    from . import library as L
    ui = context.window_manager.modpro_ui
    h = 10 * s + 30 * s + 10 * s
    if ui.lib_tab == 'MATERIALS':
        h += 28 * s + 6 * s
        for _t, items in _mat_rows(ui, L):
            h += 22 * s + ((len(items) + 4) // 5) * 66 * s
        if _active_libmat(context) is not None:
            h += 92 * s
    else:
        n = len(L.list_kits())
        h += 46 * s + ((n + 2) // 3) * 104 * s + (30 * s if n == 0 else 0) + 24 * s
    return h + 8 * s


def _segmented(c, x, y, w, h, items, current, action, s):
    card(x, y, w, h, 9 * s, CARD, LINE)
    sw = (w - 8 * s) / len(items)
    for i, (k, label) in enumerate(items):
        sx = x + 4 * s + i * sw
        hov = c.hit(sx, y + 4 * s, sw, h - 8 * s, (action, k))
        if k == current:
            rr(sx, y + 4 * s, sw, h - 8 * s, 6 * s, ACC)
        elif hov:
            rr(sx, y + 4 * s, sw, h - 8 * s, 6 * s, hexc("ffffff", 0.05))
        text(sx + sw / 2, y + h / 2 - 3.5 * s, label, 9.5 * s, (1, 1, 1, 1) if k == current else MUTED, 'C',
             bold=k == current)


def _slider(c, x, y, w, label, value, action, s, col=ORANGE, show=None):
    text(x, y + 1 * s, label, 9 * s, MUTED)
    lx = x + 92 * s
    bw = w - 92 * s - 44 * s
    c.hit(lx - 4 * s, y - 6 * s, bw + 8 * s, 18 * s, ("slider", action, lx, bw))
    rr(lx, y + 3 * s, bw, 4 * s, 2 * s, CHIP)
    rr(lx, y + 3 * s, bw * max(0.0, min(value, 1.0)), 4 * s, 2 * s, col)
    text(x + w, y + 1 * s, show if show is not None else f"{value:.2f}", 9 * s, TXT, 'R')


def _draw_library(context, c, x, top, w, s):
    from . import library as L
    ui = context.window_manager.modpro_ui
    yy = top - 10 * s
    _segmented(c, x + 10 * s, yy - 30 * s, w - 20 * s, 30 * s,
               [('MATERIALS', "Materials"), ('KITS', "My Kits")], ui.lib_tab, "libtab", s)
    yy -= 40 * s
    if ui.lib_tab == 'MATERIALS':
        cx = x + 10 * s
        for k, label in (('ALL', "All"), ('SIMPLE', "Simple"), ('PLASTIC', "Plastic"), ('METAL', "Metal"), ('GLASS', "Glass")):
            cw = tw(label, 9 * s) + 18 * s
            hov = c.hit(cx, yy - 24 * s, cw, 24 * s, ("chip", k))
            on = ui.lib_mat_group == k
            card(cx, yy - 24 * s, cw, 24 * s, 12 * s, hexc("102040") if on else CARD,
                 ACC if on else (LINE_HI if hov else LINE))
            text(cx + cw / 2, yy - 16 * s, label, 9 * s, TXT if on else MUTED, 'C')
            cx += cw + 5 * s
        yy -= 34 * s
        cur = _active_libmat(context)
        cell = (w - 20 * s) / 5
        for title, items in _mat_rows(ui, L):
            yy -= 22 * s
            lw = text(x + w / 2, yy + 7 * s, title.upper(), 7.5 * s, DIM, 'C', spacing=1.3 * s)
            hline(x + 14 * s, x + w / 2 - lw / 2 - 8 * s, yy + 10 * s, LINE)
            hline(x + w / 2 + lw / 2 + 8 * s, x + w - 14 * s, yy + 10 * s, LINE)
            for i, k in enumerate(items):
                col, row = i % 5, i // 5
                cxx = x + 10 * s + col * cell
                cyy = yy - (row + 1) * 66 * s
                label = L.MATERIALS[k][0].replace(" Glass", "").replace("Light Gray", "Light")
                hov = c.hit(cxx, cyy, cell, 66 * s, ("mat", k))
                sz = 44 * s
                sx, sy = cxx + (cell - sz) / 2, cyy + 20 * s
                if cur is not None and cur.name == "MP " + L.MATERIALS[k][0]:
                    card(sx - 4 * s, sy - 4 * s, sz + 8 * s, sz + 8 * s, (sz + 8 * s) / 2, CARD2, ACC, 1.6 * s)
                elif hov:
                    card(sx - 4 * s, sy - 4 * s, sz + 8 * s, sz + 8 * s, (sz + 8 * s) / 2, CARD2, LINE_HI, 1.2 * s)
                image("mat_" + k, sx - 4 * s, sy - 4 * s, sz + 8 * s, sz + 8 * s)
                text(cxx + cell / 2, cyy + 6 * s, label, 8 * s, TXT if hov else MUTED, 'C')
                if hov:
                    state["tip"] = (L.MATERIALS[k][0], "Click: apply to the selected parts · Ctrl: new slot / selected faces", cxx, cyy)
            yy -= ((len(items) + 4) // 5) * 66 * s
        if cur is not None:
            yy -= 8 * s
            card(x + 10 * s, yy - 80 * s, w - 20 * s, 80 * s, 9 * s, CARD, LINE)
            bc = cur.diffuse_color
            rr(x + 22 * s, yy - 30 * s, 16 * s, 16 * s, 8 * s, (bc[0] ** (1 / 2.2), bc[1] ** (1 / 2.2), bc[2] ** (1 / 2.2), 1))
            text(x + 46 * s, yy - 26 * s, cur.name[3:], 10.5 * s, TXT, bold=True)
            n = sum(1 for o in context.scene.objects if o.type == 'MESH' and any(sl.material == cur for sl in o.material_slots))
            text(x + w - 22 * s, yy - 26 * s, f"on {n} part{'s' if n != 1 else ''}", 8.5 * s, DIM, 'R')
            nt = cur.node_tree
            _slider(c, x + 22 * s, yy - 52 * s, w - 44 * s, "Edge wear",
                    nt.nodes[L.WEAR_NODE].outputs[0].default_value, "wear", s)
            _slider(c, x + 22 * s, yy - 70 * s, w - 44 * s, "Dirt in corners",
                    nt.nodes[L.DIRT_NODE].outputs[0].default_value, "dirt", s)
    else:
        kits = L.list_kits()
        _dashed_button(c, x + 10 * s, yy - 36 * s, w - 20 * s, 34 * s, "+   Save selected as a kit", ("kitsave",), s)
        yy -= 46 * s
        if not kits:
            text(x + w / 2, yy - 16 * s, "Your kits appear here, in every project", 9 * s, DIM, 'C')
            yy -= 30 * s
        cell = (w - 20 * s - 2 * 5 * s) / 3
        for i, name in enumerate(kits):
            col, row = i % 3, i // 3
            kx = x + 10 * s + col * (cell + 5 * s)
            ky = yy - (row + 1) * 104 * s + 6 * s
            hov = c.hit(kx, ky, cell, 98 * s, ("kit", name))
            card(kx, ky, cell, 98 * s, 9 * s, CARD_HI if hov else CARD, ACC if hov else LINE)
            if not image("kit:" + name, kx + (cell - 66 * s) / 2, ky + 26 * s, 66 * s, 66 * s):
                image("lib_kits", kx + (cell - 30 * s) / 2, ky + 44 * s, 30 * s, 30 * s, 0.6)
            text(kx + cell / 2, ky + 10 * s, wrap(name, 8.5 * s, cell - 8 * s, 1)[0], 8.5 * s, TXT, 'C')
            if hov:
                dx = kx + cell - 20 * s
                dh = c.hit(dx, ky + 98 * s - 20 * s, 16 * s, 16 * s, ("kitdel", name))
                card(dx, ky + 98 * s - 20 * s, 16 * s, 16 * s, 8 * s, hexc("3a1416") if dh else CARD2, hexc("f87171", 0.7))
                text(dx + 8 * s, ky + 98 * s - 16 * s, "×", 10 * s, TXT, 'C')
                state["tip"] = (name, "Click: add at the 3D cursor · × deletes the kit", kx, ky)
        yy -= ((len(kits) + 2) // 3) * 104 * s
        lbl = "Open kits folder  ›"
        lw = tw(lbl, 8.5 * s)
        hov = c.hit(x + w / 2 - lw / 2, yy - 18 * s, lw, 16 * s, ("kitfolder",))
        text(x + w / 2, yy - 14 * s, lbl, 8.5 * s, TXT if hov else hexc("8ab4ff"), 'C')


def _dashed_button(c, x, y, w, h, label, action, s):
    hov = c.hit(x, y, w, h, action)
    rr(x, y, w, h, 9 * s, LINE_HI if hov else LINE)
    rr(x + 1, y + 1, w - 2, h - 2, 8 * s, hexc("101216") if hov else CARD2)
    # dashes over the border
    step = 9 * s
    k = x + 10 * s
    while k < x + w - 10 * s:
        rr(k + 4 * s, y, 5 * s, 1.2, 0, CARD2)
        rr(k + 4 * s, y + h - 1.2, 5 * s, 1.2, 0, CARD2)
        k += step
    if label:
        text(x + w / 2, y + h / 2 - 3.5 * s, label, 9.5 * s, TXT if hov else MUTED, 'C')
    return hov


# ---------------------------------------------------------------------------
# draw handler
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# frame cache: the panel is drawn once into an offscreen image and only copied to the screen on later frames.
# It is drawn again only when something it shows changes (see _signature). A full draw costs tens of ms in
# Python; the copy costs well under one. Tooltips are drawn live on top, so their animations keep playing.
# ---------------------------------------------------------------------------

_epoch = 0
_frames = {}            # region pointer -> {"off", "size", "sig", "t", "tip", "fast"}
_cache_ok = True        # False while the offscreen path is off after an error (see _cache_off_until)
_cache_off_until = 0.0  # time.time() until which the panel draws straight to the screen; then it tries again
CACHE_RETRY = 3.0       # seconds before the offscreen cache is tried again after it failed
_blit_sh = None


def invalidate(*_args):
    """Something the panel shows has changed: draw it again on the next frame."""
    global _epoch
    _epoch += 1


_scene_sig_last = None
_geo_t = 0.0            # last depsgraph update that changed nothing the panel shows (geometry, transforms)
GEO_SETTLE = 0.35       # seconds after the last such update before the panel is refreshed once


def _scene_sig():
    """What the panel shows of the scene: active object, mode, selection, objects, the active one's modifiers."""
    C = bpy.context
    try:
        vl = C.view_layer
        ob = vl.objects.active
        sel = tuple(sorted(o.name for o in vl.objects if o.select_get()))
        scene = C.scene
        mods = ()
        hist = 0
        mat = ""
        if ob is not None:
            mods = tuple((m.name, m.type, m.show_viewport, m.show_render) for m in getattr(ob, "modifiers", ()))
            h_ = getattr(ob, "modpro_hist", None)
            hist = (len(h_.steps), h_.active) if h_ is not None else 0
            am = getattr(ob, "active_material", None)
            mat = am.name if am is not None else ""
        return (ob.name if ob is not None else "", ob.type if ob is not None else "", C.mode, sel,
                len(scene.objects) if scene is not None else 0, len(bpy.data.objects), mods, hist, mat)
    except (AttributeError, ReferenceError, RuntimeError, TypeError):
        return None


def _geo_settle_tick():
    """Geometry / transforms changed (a vertex drag, a move): refresh the panel once it has settled."""
    if _retired:
        return None
    left = GEO_SETTLE - (time.time() - _geo_t)
    if left > 0.01:
        return left
    invalidate()
    try:
        hud.tag_redraw()
    except Exception:
        pass
    return None


@bpy.app.handlers.persistent
def _on_depsgraph(_scene, _depsgraph=None):
    """Redraw the panel's cached image only when something it shows changed. Pure geometry / transform
    updates (every frame of a vertex drag or a move) don't rebuild it in every viewport; they refresh it
    once, a moment after they stop."""
    global _scene_sig_last, _geo_t
    sig = _scene_sig()
    if sig is None or sig != _scene_sig_last:
        _scene_sig_last = sig
        invalidate()
        return
    _geo_t = time.time()
    try:
        if not bpy.app.timers.is_registered(_geo_settle_tick):
            bpy.app.timers.register(_geo_settle_tick, first_interval=GEO_SETTLE)
    except (AttributeError, ValueError):
        invalidate()


def _hovered(lay, mouse):
    if lay is None or mouse is None:
        return None
    mx, my = mouse
    for i, (hx, hy, hw, hh, act) in enumerate(reversed(lay["hits"])):
        if hx <= mx <= hx + hw and hy <= my <= hy + hh:
            return (i, repr(act))
    return None


_hover_t = {}       # region key -> (hovered control, when the mouse came onto it)


def _hover_fade(key, mouse):
    """0..1: the hovered control's fade into its hover look (A2.HOVER_FADE, ease-out). While it runs, only this
    viewport redraws, a few frames."""
    hv = _hovered(_layout.get(key), mouse)
    now = time.time()
    old = _hover_t.get(key)
    if old is None or old[0] != hv:
        _hover_t[key] = old = (hv, now if hv is not None else 0.0)
    t = 1.0 if hv is None else min(1.0, (now - old[1]) / A2.HOVER_FADE)
    k = 1 - (1 - t) ** 2
    if t < 1.0:
        _fade_kick(key)
    return k


def _fade_kick(key):
    if _fade_kick.keys:
        _fade_kick.keys.add(key)
        return
    _fade_kick.keys = {key}

    def tick():
        keys, _fade_kick.keys = _fade_kick.keys, set()
        if not _retired:
            _tag_region_keys(keys)
        return None
    _ticks.add(tick)
    bpy.app.timers.register(tick, first_interval=1 / 60)


_fade_kick.keys = set()


def _signature(context, region, box, mouse, key):
    from . import support as SUP
    ui = context.window_manager.modpro_ui
    uiv = []
    for p in ui.bl_rna.properties:
        if p.identifier != "rna_type" and p.type not in {'POINTER', 'COLLECTION'}:
            v = getattr(ui, p.identifier, None)
            uiv.append(tuple(v) if hasattr(v, "__len__") and not isinstance(v, str) else v)
    ob = context.active_object
    return (tuple(round(v, 1) for v in box), region.width, region.height, round(scale(), 3),
            _hovered(_layout.get(key), mouse), round(_hover_fade(key, mouse) * 6), tuple(uiv), _epoch,
            frozenset(_open_set(context, key)), state.get("active"), tuple(sorted(state["scroll"].items())),
            state.get("chip"), _minimised(context.area), state.get("upd_hide"), _toast_for(context.area),
            ob.name if ob is not None else "", context.mode, len(context.selected_objects),
            SUP.update.get("state"), len(_tex), tuple(sorted(state["float"].items())),
            tuple(sorted(state["edge"].items())), state.get("edge_hint"),
            frozenset(_fold_set(context, key)), state.get("drag_sec"), _view_state(context),
            bool(state.get("drag_tool")), _anim_sig(), A2.sig(context.area), _hist_sig(context))


def _hist_sig(context):
    """What the History bar/card shows: a new or deleted step redraws the panel at once (otherwise the cached
    panel image would keep saying "no steps yet" until something else changed)."""
    o = _hist_obj(context)
    if o is None:
        return None
    try:
        if o.type == 'CURVE':
            return ("C", len(_curve_rows(o)))
        h = o.modpro_hist
        steps = tuple((s.name, s.enabled if hasattr(s, "enabled") else True, getattr(s, "broken", False))
                      for s in h.steps)
        from . import history as _H
        failed = tuple(i for i in range(len(h.steps)) if h.steps[i].broken and _H.failed_there(h, i))
        try:                                    # History 2: picked steps, shared steps, the timeline
            from . import histx as _X, histfilm as _F
            extra = (tuple(sorted(_X.multi(o))), tuple(bool(s.link) for s in h.steps),
                     _F.current(o), _F.ready(o) if len(h.steps) >= 2 else None, _F.playing(), o.mode)
        except Exception:
            extra = None
        return (o.name, steps, failed, h.active, _H.last_checkpoint(h), extra,
                tuple((m.name, m.show_viewport) for m in _hist_mods(o)),
                getattr(_sel_mod(o), "name", ""), o.modpro.kind if hasattr(o, "modpro") else "")
    except (AttributeError, ReferenceError):
        return None


# ---------------------------------------------------------------------------
# updates: the small button in the header, and the card with the swimming mako while it updates
# ---------------------------------------------------------------------------
_anim_t0 = time.time()


def start_anim(seconds=None):
    """Redraw the panel ~30 times a second while the update card is shown."""
    if seconds:
        state["updated_until"] = time.time() + seconds
    if not bpy.app.timers.is_registered(_anim_tick):
        bpy.app.timers.register(_anim_tick, first_interval=0.03)


def _anim_tick():
    from . import support as SUP
    if _update_card_state() is None and not SUP.busy():
        invalidate()
        hud.tag_redraw()
        return None
    invalidate()
    hud.tag_redraw()
    return 1 / 30


def _update_card_state():
    from . import support as SUP
    st = SUP.update.get("state")
    if st in {"downloading", "installing"}:
        return st
    if state.get("updated") and time.time() < state.get("updated_until", 0):
        return "done"
    return None


def _check_updated_flag():
    """Right after an update, the new version shows the card once: 'Mako updated · settings kept'."""
    try:
        from . import support as SUP
        got = SUP.take_updated_flag()
    except Exception:
        SUP = None
        got = None
    if SUP is not None:
        # the update finished and reloaded Mako: whatever download / install / checking the previous module
        # was animating when the swap happened cannot still be running now, so clear that leftover indicator
        # (a full progress hairline, a spinning dial) and let the header fall back to idle
        SUP.reset_progress()
    if got:
        state["updated"] = got
        # the big What's new card (tour.py) comes by itself after an update: no second, smaller card in the panel
        start_anim(4.5)
    invalidate()                 # redraw now, so a stale "installing" frame left on screen is replaced at once
    _kick_panel()
    return None


def _kick_panel(tries=[0]):
    """Make sure the panel is up and drawn (after an update the old version's pieces may still be in the way):
    restart its event handler if it isn't running, and redraw every 3D view, for a few seconds."""
    tries[0] = 0

    def tick():
        if _retired:                        # add-on disabled: stop
            return None
        tries[0] += 1
        try:
            wm = bpy.context.window_manager
            invalidate()
            for win in wm.windows:
                for area in win.screen.areas:
                    if area.type == 'VIEW_3D':
                        area.tag_redraw()
            ensure_running()
        except Exception as e:
            print("Mako panel start:", e)
        return 0.5 if tries[0] < 10 else None
    _ticks.add(tick)
    bpy.app.timers.register(tick, first_interval=0.1)


_pl_sh = None


def _aa_line(pts, col, width=1.0, closed=True, cols=None):
    """Antialiased polyline (Blender's smooth polyline shader); cols: a colour per point (gradients)."""
    if len(pts) < 2:
        return
    try:
        if closed:
            pts = list(pts) + [pts[0]]
        vp = gpu.state.viewport_get()
        if cols is not None:
            sh = gpu.shader.from_builtin('POLYLINE_SMOOTH_COLOR')
            b = batch_for_shader(sh, 'LINE_STRIP', {"pos": pts, "color": cols + ([cols[0]] if closed else [])})
        else:
            sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            b = batch_for_shader(sh, 'LINE_STRIP', {"pos": pts})
        sh.bind()
        sh.uniform_float("viewportSize", (vp[2], vp[3]))
        sh.uniform_float("lineWidth", width)
        if cols is None:
            sh.uniform_float("color", col)
        b.draw(sh)
    except Exception:
        _lines([(pts[i], pts[i + 1]) for i in range(len(pts) - 1)], col, width)


# the Mako fin (logo), facing right: base (0, 0) → (0.92, 0), tip leaning back to the left
_FIN = None


def _fin_pts():
    global _FIN
    if _FIN is None:
        def bez(p0, p1, p2, p3, n=14):
            out = []
            for i in range(n + 1):
                t = i / n
                a, b, c_, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t ** 3
                out.append((a * p0[0] + b * p1[0] + c_ * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c_ * p2[1] + d * p3[1]))
            return out
        front = bez((0.92, 0.0), (0.82, 0.45), (0.62, 0.85), (0.30, 1.0))
        back = bez((0.30, 1.0), (0.34, 0.65), (0.26, 0.25), (0.0, 0.0))
        _FIN = front + back[1:]
    return _FIN


def _draw_fin(x, y, h, col, tilt=0.0):
    """The logo's fin with its base centre at (x, y), height h, facing right."""
    c_, s_ = math.cos(tilt), math.sin(tilt)
    pts = []
    for fx, fy in _fin_pts():
        dx, dy = (fx - 0.46) * h, fy * h
        pts.append((x + dx * c_ - dy * s_, y + dx * s_ + dy * c_))
    _poly([(x, y + 0.2 * h)] + pts + [pts[0]], col)
    _aa_line(pts, col, 1.0)


def _header_update_text(tx, ty, s, st):
    from . import support as SUP
    cyan = hexc("4fd8ff")
    ver = SUP.update.get("version", "")
    if st == "done":
        frm, to = state.get("updated") or ("", _version())
        w_ = text(tx, ty, f"Updated to {to}", 9 * s, MUTED)
        text(tx + tw(f"Updated to {to}", 9 * s) + 5 * s, ty, "✓ settings kept", 9 * s, cyan, bold=True)
    elif st == "installing":
        text(tx, ty, f"Installing {ver}…", 9 * s, MUTED)
    else:
        lab = f"Updating to {ver}"
        text(tx, ty, lab, 9 * s, MUTED)
        text(tx + tw(lab, 9 * s) + 5 * s, ty, f"{int(SUP.update.get('progress', 0) * 100)}%", 9 * s, cyan, bold=True)


def _draw_fin_line(x0, x1, y, s, st, fin_h=None):
    """Update concept B: a hairline under the header fills up while the logo's fin skims along it."""
    from . import support as SUP
    cyan = hexc("4fd8ff")
    t = time.time() - _anim_t0
    if st == "installing":
        prog = 1.0
    elif st == "done":
        prog = 1.0
    else:
        prog = max(0.02, SUP.update.get("progress", 0.0))
    rr(x0, y - 0.75 * s, x1 - x0, 1.5 * s, 0, (1, 1, 1, 0.06))
    head = x0 + (x1 - x0) * prog
    if st == "installing":                         # the fin keeps swimming back and forth along a full line
        head = x0 + (x1 - x0) * (0.5 + 0.45 * math.sin(t * 1.4))
    n = 24                                          # the filled part fades in from the left
    seg = (min(head, x1) - x0) / n
    for i in range(n):
        rr(x0 + i * seg, y - 0.75 * s, seg + 0.5, 1.5 * s, 0, (*cyan[:3], 0.15 + 0.85 * (i + 1) / n))
    if st == "done":
        return
    for k in range(4):                              # little ripples left behind it
        ph = (t * 2.2 + k / 4) % 1.0
        rx = head - 8 * s - ph * 30 * s
        d_ = (1.2 + ph * 2.0) * s
        rr(rx - d_ / 2, y - d_ / 2, d_, d_, d_ / 2, (*cyan[:3], 0.6 * (1 - ph)))
    bob = 0.6 * s * math.sin(t * 9)
    _draw_fin(head - 2 * s, y + bob, fin_h or 12 * s, (0.92, 0.97, 1.0, 1.0), 0.06 * math.sin(t * 7))


def _header_reset_button(c, ax, ay, s):
    """Small circular-arrow button: puts the panel back to its clean default layout."""
    hov = c.hit(ax, ay, 26 * s, 26 * s, ("reset_layout",), clipped=False)
    card(ax, ay, 26 * s, 26 * s, 7 * s, HOVER if hov else CARD, LINE)
    col = TXT if hov else MUTED
    cx_, cy_, rad = ax + 13 * s, ay + 13 * s, 5.5 * s
    arc = [(cx_ + rad * math.cos(t_), cy_ + rad * math.sin(t_)) for t_ in [math.radians(70 + i * 16) for i in range(18)]]
    _aa_line(arc, col, 1.6 * s, closed=False)
    ex_, ey_ = arc[0]                               # the arrow head where the arc starts, pointing round
    _aa_line([(ex_ - 3.2 * s, ey_ + 1.6 * s), (ex_, ey_), (ex_ - 1.2 * s, ey_ - 3.2 * s)], col, 1.6 * s, closed=False)
    if hov:
        state["tip"] = ("Reset Panel Layout", "Back to the clean panel: favorites, pivot rows and History; "
                        "Create on top, nothing floating or on an edge", ax, ay)
        state["tip_fast"] = True


def _header_update_button(c, ax, ay, s):
    """Small cloud-arrow button: lights up when a new Mako is out; a click checks or updates."""
    from . import support as SUP
    st = SUP.update.get("state")
    avail = st == "available"
    busy = SUP.busy()
    hov = c.hit(ax, ay, 26 * s, 26 * s, ("upd_btn",), clipped=False)
    cyan = hexc("4fd8ff")
    if avail:
        card(ax, ay, 26 * s, 26 * s, 7 * s, hexc("12323b") if hov else hexc("0c2228"), (*cyan[:3], 0.9), 1.2 * s)
    else:
        card(ax, ay, 26 * s, 26 * s, 7 * s, HOVER if hov else CARD, LINE)
    col = cyan if (avail or busy) else (TXT if hov else MUTED)
    cx_, cy_ = ax + 13 * s, ay + 13 * s
    if busy:                                   # a spinning arc
        a0 = (time.time() * 5.0) % (2 * math.pi)
        pts = [(cx_ + 6 * s * math.cos(a0 + k * 0.2), cy_ + 6 * s * math.sin(a0 + k * 0.2)) for k in range(22)]
        _aa_line(pts, col, 1.6 * s, closed=False)
    else:                                       # an arrow down into a tray
        _aa_line([(cx_, cy_ + 6 * s), (cx_, cy_ - 2.5 * s)], col, 1.6 * s, closed=False)
        _aa_line([(cx_ - 3.5 * s, cy_ + 0.5 * s), (cx_, cy_ - 3 * s), (cx_ + 3.5 * s, cy_ + 0.5 * s)], col, 1.6 * s,
                 closed=False)
        _aa_line([(cx_ - 6 * s, cy_ - 2 * s), (cx_ - 6 * s, cy_ - 6 * s), (cx_ + 6 * s, cy_ - 6 * s),
                  (cx_ + 6 * s, cy_ - 2 * s)], col, 1.6 * s, closed=False)
    if avail:                                   # a pulsing dot
        rr(ax + 19 * s, ay + 18 * s, 7 * s, 7 * s, 3.5 * s, cyan)
    if hov:
        if avail:
            state["tip"] = (f"Update to Mako {SUP.update['version']}",
                            (SUP.update.get("notes") or "Download and install it") + " · your settings are kept",
                            ax, ay)
        elif busy:
            state["tip"] = ("Updating Mako…", f"{int(SUP.update.get('progress', 0) * 100)} %", ax, ay)
        elif st == "latest":
            state["tip"] = ("Mako is up to date", f"{_version()} · click to check again", ax, ay)
        else:
            state["tip"] = ("Check for updates", "Looks for a newer Mako on GitHub", ax, ay)
        state["tip_fast"] = True


def _draw_dock_hint(s):
    _draw_edge_hint(s)
    _draw_dock_preview(s, over=True)


# ----- dock preview: dragging the floating panel to the left / right edge ----------------------------------------
# A see-through brand-blue ghost of the panel's docked place on that side (rounded like the panel, a thin outline,
# a soft line on the edge it docks to and a small muted "Dock right / left" label). It eases in when the drag
# enters the zone and out when it leaves, is dropped or cancelled. Drawn only in the viewport being dragged in,
# under the panel. Fixed brand blue (never the theme accent, which can be near white).
DOCK_FADE = 0.12
DOCK_BLUE = "3d7bff"


def _dock_fx_set(side, akey=None, ghost=None, rw=0, rh=0):
    """The drag entered (side) or left (None) a dock zone: start the fade from wherever the preview is now."""
    now = time.time()
    a0 = _dock_fx_alpha(now)
    fx = state.get("dock_fx")
    if side:
        state["dock_fx"] = {"side": side, "akey": akey, "ghost": ghost, "rw": rw, "rh": rh, "t": now, "dir": 1,
                            "a0": a0 if fx and fx.get("side") == side else 0.0}
    elif fx is not None and fx["dir"] > 0:
        fx.update(t=now, dir=-1, a0=a0)
    _anim_redraw(DOCK_FADE + 0.05)


def _dock_fx_alpha(now=None):
    """0..1: how far the preview has faded in (0 and forgotten once it has faded out)."""
    fx = state.get("dock_fx")
    if not fx:
        return 0.0
    now = time.time() if now is None else now
    t = max(0.0, min(1.0, (now - fx["t"]) / DOCK_FADE))
    k = 1 - (1 - t) ** 3                                    # ease-out
    a = fx["a0"] + ((1.0 if fx["dir"] > 0 else 0.0) - fx["a0"]) * k
    if fx["dir"] < 0 and t >= 1.0:
        state.pop("dock_fx", None)
        return 0.0
    return a


def _docked_rect(context, area, region, side, dy=None):
    """Where the panel would sit docked on side in this viewport (region coordinates), or None. dy: at that
    distance under the top corner (the height it is being dragged at)."""
    k = _akey(area)
    if k is None or region is None:
        return None
    pa = state.setdefault("place_areas", {})
    had = k in pa
    old = dict(pa.get(k, {}))
    pa.setdefault(k, {})["panel_dock"] = side
    if dy is not None:
        pa[k]["panel_dy"] = dy
    try:
        return _panel_box_full(context, region, area)
    except Exception:
        return None
    finally:
        if had:
            pa[k] = old
        else:
            pa.pop(k, None)


def _dock_fx_ghost():
    """The preview's ghost rect (region coords): the EXACT box the panel will occupy once docked on this side at
    the current drop height -- recomputed on every mouse move (in `_paneldrag_event`) straight from `_docked_rect`,
    the same function the real dock uses. No tween / glide / time-based advance: the stored rect IS the target, so
    the fill (under the panel) and the outline (over it) are two passes of one frame that read the very same rect,
    the outline never drifts off, and nothing moves while the mouse is still. Returns the ghost, or None."""
    fx = state.get("dock_fx")
    return fx.get("ghost") if fx else None


def _draw_dock_preview(s, over=False):
    """under the panel: the see-through fill; over it (over=True): the outline, the edge line and the label, so
    they read even where the dragged panel covers the place."""
    fx = state.get("dock_fx")
    if not fx or fx.get("akey") != _akey(_drawing_area):
        return
    a = _dock_fx_alpha()
    if a <= 0.0:
        return
    side = fx["side"]
    left = side == 'LEFT'
    blue = hexc(DOCK_BLUE)[:3]
    g = _dock_fx_ghost()                                    # the exact docked box; fill and outline read the same
    if g is None:                                           # no docked box to preview (e.g. the N sidebar is open):
        return                                              # draw nothing rather than a wrong, over-sized guess
    x, y, w, h = g                                          # drawn verbatim -- no slide / tween, so it cannot drift
    r = 12 * s
    if not over:
        rr(x, y, w, h, r, (*blue, 0.17 * a))
        return
    try:
        pts = hud._g2_outline(0.0, 0.0, w, h, r)
        _aa_line([(px + x, py + y) for px, py in pts], (*blue, 0.75 * a), 1.5 * s)
    except Exception:
        _box_outline(x, y, w, h, (*blue, 0.75 * a))
    ex = x if left else x + w - 2 * s                       # a soft line on the ghost's own docking edge
    for i, al in ((0, 0.8), (1, 0.32), (2, 0.12)):
        rr(ex + (i * 2 * s if left else -i * 2 * s), y, 2 * s, h, 0, (*blue, al * a))
    lab = "Dock left" if left else "Dock right"
    fs = 9.5 * s
    lw = tw(lab, fs) + 22 * s
    lh = 20 * s
    lx, ly = x + (w - lw) / 2, y + h - lh / 2                # a small pill on the ghost's top edge
    card(lx, ly, lw, lh, lh / 2, (*hexc("0e0f11")[:3], 0.92 * a), (*blue, 0.75 * a), 1.0 * s)
    text(lx + lw / 2, ly + 6 * s, lab, fs, (*hexc("acb2bb")[:3], a), 'C')


def _draw_ghost(s):
    """The tool being dragged toward the favourites, under the mouse."""
    _draw_dock_hint(s)
    g = state.get("drag_tool")
    if not g or g.get("pos") is None:
        return
    gx, gy = g["pos"]
    sz = 34 * s
    x, y = gx + 10 * s, gy - sz - 6 * s
    card(x, y, sz, sz, 8 * s, (*CARD_HI[:3], 0.95), (*ACC[:3], 0.9), 1.3 * s)
    if not (g.get("icon") and image(g["icon"], x + sz * 0.22, y + sz * 0.22, sz * 0.56, sz * 0.56)):
        text(x + sz / 2, y + sz / 2 - 4 * s, (g.get("label") or "?")[:2], 10 * s, TXT, 'C', bold=True)
    lab = g.get("label") or ""
    lw = tw(lab, 8.5 * s) + 12 * s
    card(x + sz + 4 * s, y + sz / 2 - 9 * s, lw, 18 * s, 6 * s, (*CARD_HI[:3], 0.95), LINE)
    text(x + sz + 10 * s, y + sz / 2 - 3.5 * s, lab, 8.5 * s, TXT)


def _anim_sig():
    """While the update card or a busy button animates, every frame is new."""
    from . import support as SUP
    if _box_override is not None or _sliding_sig[0]:
        return 0            # a slide moves one still image of the panel: the small animations wait for its end
    if _update_card_state() is not None or SUP.busy():
        return round(time.time() * 30)
    if time.time() < state.get("anim_until", 0.0) or state.get("peel") or state.get("lifted"):
        return round(time.time() * 60)
    return 0


def _blit(tex, box, rw, rh, shift=(0.0, 0.0)):
    global _blit_sh
    if _blit_sh is None:
        _blit_sh = gpu.shader.from_builtin('IMAGE_COLOR')
    x, y, w, h = box
    u0, v0, u1, v1 = x / rw, y / rh, (x + w) / rw, (y + h) / rh
    x, y = x + shift[0], y + shift[1]       # (a slide: the same part of the image, drawn moved)
    b = batch_for_shader(_blit_sh, 'TRI_FAN', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)],
                                               "texCoord": [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]})
    gpu.state.blend_set('ALPHA_PREMULT')     # the offscreen holds premultiplied colour
    _blit_sh.bind()
    _blit_sh.uniform_sampler("image", tex)
    _blit_sh.uniform_float("color", (1, 1, 1, 1))
    b.draw(_blit_sh)
    gpu.state.blend_set('ALPHA')


def _cache_fail(e):
    """The offscreen path failed: draw straight to the screen for CACHE_RETRY seconds, then try it again
    (a passing GPU hiccup no longer turns the cache off for the whole session)."""
    global _cache_ok, _cache_off_until
    if _cache_ok:
        print("Mako panel: frame cache off for a moment,", e)
    _cache_ok = False
    _cache_off_until = time.time() + CACHE_RETRY
    free_frames()
    _redraw_later(CACHE_RETRY + 0.05)


def _live_regions():
    """Pointers of every 3D view's drawing region in every window, or None when there's no window to tell."""
    try:
        wins = list(bpy.context.window_manager.windows)
    except (AttributeError, ReferenceError):
        return None
    if not wins:
        return None
    keys = set()
    for win in wins:
        try:
            for a in win.screen.areas:
                if a.type != 'VIEW_3D':
                    continue
                for r in a.regions:
                    if r.type == 'WINDOW':
                        keys.add(r.as_pointer())
        except (AttributeError, ReferenceError):
            return None
    return keys


_prune_t = 0.0
PRUNE_EVERY = 2.0


def prune_frames(force=False):
    """Free the cached images (and forget the layouts) of viewports that were closed or joined."""
    global _prune_t
    now = time.time()
    if not force and now - _prune_t < PRUNE_EVERY:
        return 0
    _prune_t = now
    live = _live_regions()
    if live is None:
        return 0
    gone = [k for k in _frames if k not in live]
    for k in gone:
        try:
            _frames[k]["off"].free()
        except Exception:
            pass
        _frames.pop(k, None)
    for d in (_layout, _resize, _dock_last, _dock_anim, state.get("mouse") or {}, state.get("scroll") or {}):
        for k in [k for k in d if isinstance(k, int) and k not in live]:
            d.pop(k, None)
    areas = _live_areas()
    if areas is not None:
        prune_areas(areas)
    return len(gone)


AREA_STATE = ("collapsed_areas", "place_areas", "fold_areas", "open_areas", "min_areas", "hidden_areas",
              "a2_drawer", "a2_expand", "a2_more", "a2_more_last", "a2_cat_last", "a2_ul")


def _live_areas():
    """Pointers of every 3D view area in every window, or None when there's no window to tell."""
    try:
        wins = list(bpy.context.window_manager.windows)
        if not wins:
            return None
        return {a.as_pointer() for win in wins for a in win.screen.areas if a.type == 'VIEW_3D'}
    except (AttributeError, ReferenceError):
        return None


def prune_areas(live):
    """Forget the per-viewport panel state (hidden with N, minimised, tucked, place, open tabs, drawers…) of
    viewports that were closed: Blender reuses freed memory, so a viewport split off later at the same address
    would otherwise open with the old one's state."""
    for name in AREA_STATE:
        d = state.get(name)
        if not d:
            continue
        for k in [k for k in d if isinstance(k, int) and k not in live]:
            d.discard(k) if isinstance(d, set) else d.pop(k, None)


def draw_cached(context, region, area, mouse):
    """draw_panel through the frame cache. Returns the layout like draw_panel."""
    global _cache_ok
    try:
        fast = context.preferences.addons[__package__].preferences.fast_panel
    except (KeyError, AttributeError):
        fast = True
    if not _cache_ok:
        if time.time() < _cache_off_until:
            return draw_panel(context, region, area, mouse)
        _cache_ok = True                                  # try the offscreen path again
    if not fast:
        return draw_panel(context, region, area, mouse)
    box = panel_box(context, region, area)
    if box is None:
        return None
    key = region.as_pointer()
    rw, rh = int(region.width), int(region.height)
    fr = _frames.get(key)
    now = time.time()
    if _animating(key):
        mouse = None                        # no hover while it slides (nor for a moment after)
    slide = _slide_ref(context, region, area, key, box)
    if slide is not None and fr is not None and fr["size"] == (rw, rh):
        r_ = _draw_sliding(context, region, area, key, fr, box, slide, rw, rh)
        if r_ is not False:
            return r_
    lay0 = _layout.get(key)
    if lay0 is not None:
        lay0.pop("anim_rect", None)
    sig = _signature(context, region, box, mouse, key)
    if fr is None or fr["size"] != (rw, rh):
        # the view is being resized: draw straight to the screen (a new image each frame would flicker),
        # and make the cached image again once the size has settled
        st_ = _resize.get(key)
        if st_ is None or st_[0] != (rw, rh):
            _resize[key] = ((rw, rh), now)
            _redraw_later(0.3)
            return draw_panel(context, region, area, mouse)
        if now - st_[1] < 0.25:
            _redraw_later(0.3)
            return draw_panel(context, region, area, mouse)
        try:
            if fr is not None:
                fr["off"].free()
            fr = _frames[key] = {"off": gpu.types.GPUOffScreen(rw, rh), "size": (rw, rh), "sig": None, "t": 0.0}
        except Exception as e:
            _cache_fail(e)
            return draw_panel(context, region, area, mouse)
        _resize.pop(key, None)
        _redraw_later(0.02)                     # use the new image from the next frame on
        return draw_panel(context, region, area, mouse)
    try:
        if fr["sig"] != sig or now - fr["t"] > 5.0:
            off = fr["off"]
            with off.bind():
                fb = gpu.state.active_framebuffer_get()
                fb.clear(color=(0.0, 0.0, 0.0, 0.0))
                with gpu.matrix.push_pop():
                    gpu.matrix.load_matrix(Matrix.Identity(4))
                    gpu.matrix.load_projection_matrix(Matrix(((2 / rw, 0, 0, -1), (0, 2 / rh, 0, -1),
                                                              (0, 0, 1, 0), (0, 0, 0, 1))))
                    lay = draw_panel(context, region, area, mouse, tip=False)
                gpu.state.scissor_test_set(False)
            fr["tip"], fr["fast"] = state.pop("tip", None), state.pop("tip_fast", False)
            # what the live tooltip is placed by: this viewport's panel and windows, not the last one drawn
            fr["pr"], fr["dr"], fr["ho"] = state.get("panel_rect_now"), state.get("detached_rects"), \
                state.get("_head_off", 0.0)
            # drawing may itself change what it shows (a loaded record, a clamped scroll): sign the result
            fr["sig"], fr["t"] = _signature(context, region, box, mouse, key), now
        else:
            lay = _layout.get(key)
        # a toast sits under (or beside) the panel, outside the strip below: show the whole image while it's up
        whole = state["float"] or state["edge"] or _collapsed(area) or _toast_for(area) or \
            (lay is not None and lay.get("drawer_rect") is not None)     # (a drawer flies out beside the panel)
        if not whole:          # the panel plus a strip on each side: the tuck arrow sits just outside it
            m_ = 20 * scale()
            bx0, bx1 = max(0.0, box[0] - m_), min(float(rw), box[0] + box[2] + m_)
            if A2.on():        # the A2 card's drop shadow falls below it
                by0, by1 = max(0.0, box[1] - m_), min(float(rh), box[1] + box[3] + m_)
                box = (bx0, by0, bx1 - bx0, by1 - by0)
            else:
                box = (bx0, box[1], bx1 - bx0, box[3])
        _blit(fr["off"].texture_color, (0, 0, rw, rh) if whole else box, rw, rh)
    except Exception as e:      # offscreen drawing refused: draw directly for a few seconds, then try again
        _cache_fail(e)
        return draw_panel(context, region, area, mouse)
    # tooltip, live on top
    if fr.get("tip") is not None:
        state["tip"], state["tip_fast"] = fr["tip"], fr["fast"]
        if "pr" in fr:
            state["panel_rect_now"], state["detached_rects"], state["_head_off"] = fr["pr"], fr["dr"], fr["ho"]
    _draw_tip(Ctx(scale(), mouse, None), box[0], scale())
    _draw_ghost(scale())
    return lay


def _slide_ref(context, region, area, key, box):
    """While the panel slides with its shape unchanged (tuck, dock, pushed aside): the box it has at rest, which
    its cached image is drawn at once and then only moved. None when it isn't sliding."""
    if key not in _dock_anim:
        return None
    for ref in (_panel_box(context, region, area), _panel_box_full(context, region, area)):
        if ref is not None and abs(ref[2] - box[2]) < 0.5 and abs(ref[3] - box[3]) < 0.5:
            return tuple(ref)
    return None


SLIDE_REBUILDS = [0]        # how many times a slide drew the panel again (tests: once per shape)
_sliding_sig = [False]


def _draw_sliding(context, region, area, key, fr, box, ref, rw, rh):
    """One frame of a slide: the panel is drawn at rest into the cached image only when that image is not of this
    shape yet, then every frame just moves the image (a textured quad): no layout, no hover, no tooltip."""
    global _box_override
    _sliding_sig[0] = True
    try:
        sig = ("slide", _signature(context, region, ref, None, key))
    finally:
        _sliding_sig[0] = False
    try:
        if fr["sig"] != sig:
            off = fr["off"]
            _box_override = ref
            try:
                with off.bind():
                    fb = gpu.state.active_framebuffer_get()
                    fb.clear(color=(0.0, 0.0, 0.0, 0.0))
                    with gpu.matrix.push_pop():
                        gpu.matrix.load_matrix(Matrix.Identity(4))
                        gpu.matrix.load_projection_matrix(Matrix(((2 / rw, 0, 0, -1), (0, 2 / rh, 0, -1),
                                                                  (0, 0, 1, 0), (0, 0, 0, 1))))
                        draw_panel(context, region, area, None, tip=False)
                    gpu.state.scissor_test_set(False)
            finally:
                _box_override = None
            state.pop("tip", None)
            state.pop("tip_fast", False)
            fr["tip"], fr["fast"] = None, False
            fr["sig"], fr["t"] = sig, time.time()
            SLIDE_REBUILDS[0] += 1
        dx, dy = box[0] - ref[0], box[1] - ref[1]
        m_ = 20 * scale()
        src = (max(0.0, ref[0] - m_), max(0.0, ref[1] - m_), 0, 0)
        src = (src[0], src[1], min(float(rw), ref[0] + ref[2] + m_) - src[0], min(float(rh), ref[1] + ref[3] + m_) - src[1])
        tex = fr["off"].texture_color
        if state["float"] or state["edge"] or _toast_for(area) or (_layout.get(key) or {}).get("drawer_rect"):
            # what is drawn beside the panel (windows taken out of it, a toast) stays put: the image around it
            x0, y0, x1, y1 = src[0], src[1], src[0] + src[2], src[1] + src[3]
            for q in ((0, 0, rw, y0), (0, y1, rw, rh - y1), (0, y0, x0, y1 - y0), (x1, y0, rw - x1, y1 - y0)):
                if q[2] > 0 and q[3] > 0:
                    _blit(tex, q, rw, rh)
        _blit(tex, src, rw, rh, (dx, dy))
    except Exception as e:
        _cache_fail(e)
        return False
    lay = _layout.get(key)
    if lay is not None:
        lay["anim_rect"] = tuple(box)       # clicks land where it is seen (and do nothing while it moves)
    _draw_ghost(scale())
    return lay


_resize = {}


def _redraw_later(dt):
    """Redraw the 3D views a moment from now (once), e.g. when a resize has settled."""
    if _redraw_later.pending:
        return
    _redraw_later.pending = True

    def tick():
        if _retired:                        # add-on disabled: stop
            return None
        _redraw_later.pending = False
        try:
            hud.tag_redraw()
        except Exception:
            pass
        return None
    _ticks.add(tick)
    bpy.app.timers.register(tick, first_interval=dt)


_redraw_later.pending = False


def free_frames():
    for f in _frames.values():
        try:
            f["off"].free()
        except Exception:
            pass
    _frames.clear()


def draw_callback():
    context = bpy.context
    region = context.region
    if region is None or region.type != 'WINDOW':
        return
    key = region.as_pointer()
    try:
        ui = context.window_manager.modpro_ui
        if not ui.panel_show:
            _layout.pop(key, None)
            return
        _adopt_area(context.area, region)    # (maximized / restored: the view keeps its own panel state)
        if area_hidden(context.area):        # switched off in this viewport (N): the others keep theirs
            _layout.pop(key, None)
            ensure_running()
            return
        prune_frames()                       # closed viewports give their cached images back
        sp = context.space_data
        if _dock_of(context.area) == 'RIGHT' and getattr(sp, "show_gizmo_navigate", False):
            request_sync()
        lay = draw_cached(context, region, context.area, state["mouse"].get(key))
        if lay is None:
            _layout.pop(key, None)
            return
        if key in _layout and context.window is not None:
            _layout[key]["win"] = context.window.as_pointer()     # whose screen it belongs to (see _prune_layouts)
        ensure_running()
    except Exception as e:
        _layout.pop(key, None)
        if state.get("_last_err") != repr(e):
            state["_last_err"] = repr(e)
            import traceback
            print("Mako panel:", e)
            traceback.print_exc()
        # drop the short-lived extras (update card, little animations): if one of them broke the drawing,
        # the panel comes back on the next frame instead of staying gone
        for k_ in ("updated", "pop", "peel", "tear_ghost", "lifted", "flash", "edge_hint", "tip"):
            state.pop(k_, None)
        try:
            from . import support as SUP
            SUP.update["state"] = "idle" if SUP.update.get("state") == "installed" else SUP.update.get("state")
        except Exception:
            pass
        invalidate()
    finally:
        gpu.state.scissor_test_set(False)


def panel_rect(region):
    k = region.as_pointer() if hasattr(region, "as_pointer") else 0
    lay = _layout.get(k)
    if lay is None or not bpy.context.window_manager.modpro_ui.panel_show:
        return None
    if k in _anim_rest and _animating(k):
        return _anim_rest[k]        # sliding: one steady box (balloons placed around it don't jump every frame)
    return lay["rect"]


# ---------------------------------------------------------------------------
# interaction
# ---------------------------------------------------------------------------

def _live_view_regions(context):
    """(window pointer, pointers of its 3D views' drawing regions that exist now), or None."""
    try:
        win = context.window if context is not None else bpy.context.window
        if win is None:
            return None
        return win.as_pointer(), {r.as_pointer() for a in win.screen.areas if a.type == 'VIEW_3D'
                                  for r in a.regions if r.type == 'WINDOW'}
    except (AttributeError, ReferenceError):
        return None


def _prune_layouts(context):
    """Forget the panels of viewports of this window that were closed or joined: their old rects would go on
    swallowing clicks over the viewport that took their place."""
    live = _live_view_regions(context)
    if live is None:
        return
    wp, keys = live
    for k_ in [k for k, lay in _layout.items() if lay.get("win") == wp and k not in keys]:
        _layout.pop(k_, None)


def _find(mx, my, context=None):
    _prune_layouts(context)
    try:
        wp = context.window.as_pointer() if context is not None and context.window is not None else None
    except (AttributeError, ReferenceError):
        wp = None
    for key, lay in _layout.items():
        if wp is not None and lay.get("win") not in (None, wp):
            continue            # another Blender window's viewport: its coordinates aren't this window's
        rx, ry, rw, rh = lay["region"]
        if not (rx <= mx < rx + rw and ry <= my < ry + rh):
            continue
        x, y, w, h = lay.get("anim_rect") or lay["rect"]      # (sliding: where it is seen now)
        lx, ly = mx - rx, my - ry
        if x <= lx <= x + w and y <= ly <= y + h:
            return key, lay, lx, ly
        for fx, fy, fw, fh in lay.get("floats", ()):
            if fx <= lx <= fx + fw and fy <= ly <= fy + fh:
                return key, lay, lx, ly
        dr = lay.get("drawer_rect")
        if dr is not None and dr[0] <= lx <= dr[0] + dr[2] and dr[1] <= ly <= dr[1] + dr[3]:
            return key, lay, lx, ly          # an A2 drawer / card hanging past the panel's edge is the panel
        return key, None, lx, ly
    return None, None, 0, 0


def _nearest_layout(mx, my, context=None):
    """The viewport (layout key) of this window whose region is closest to the mouse, or None."""
    try:
        wp = context.window.as_pointer() if context is not None and context.window is not None else None
    except (AttributeError, ReferenceError):
        wp = None
    best, bd = None, None
    for key, lay in _layout.items():
        if wp is not None and lay.get("win") not in (None, wp):
            continue
        rx, ry, rw, rh = lay["region"]
        dx = max(rx - mx, 0, mx - (rx + rw))
        dy = max(ry - my, 0, my - (ry + rh))
        d = dx * dx + dy * dy
        if bd is None or d < bd:
            best, bd = key, d
    return best


def _area_region(context, key):
    for area in context.window.screen.areas:
        if area.type != 'VIEW_3D':
            continue
        for r in area.regions:
            if r.as_pointer() == key:
                return area, r
    return None, None


def _log(where, e=None):
    try:
        from . import support
        support.log_error(where, e)
    except Exception:
        pass


TOAST_S = 2.5             # seconds a toast stays (it rises in and fades over 160 ms at each end)
_AUTO = object()
_event_area = None        # pointer of the viewport the user last acted in (panel action / mouse event)


def _note_event_area(area):
    global _event_area
    k = _akey(area)
    if k is not None:
        _event_area = k


def _tag_area_ptr(k):
    """Redraw the 3D view with this pointer (None: every 3D view)."""
    if k is None:
        hud.tag_redraw()
        return
    try:
        for win in bpy.context.window_manager.windows:
            for a in win.screen.areas:
                if a.as_pointer() == k:
                    a.tag_redraw()
                    return
    except (AttributeError, ReferenceError):
        pass


def toast(msg, area=_AUTO):
    """A short message at the bottom of the panel, shown only in the viewport where the action happened
    (area: a 3D view, its pointer, or None for every viewport; default: the viewport last acted in)."""
    if area is _AUTO:
        k = _event_area
    elif isinstance(area, int):
        k = area
    else:
        k = _akey(area)
    state["toast"] = (msg, time.time())
    state["toast_area"] = k
    _log("toast: " + str(msg))
    invalidate()
    _tag_area_ptr(k)
    if not pref("reduce_motion"):
        try:
            _anim_redraw(0.2)                 # the rise / fade in
            _t = lambda: _anim_redraw(0.2)      # noqa: E731 (kept in _ticks: unregister removes it)
            _ticks.add(_t)
            bpy.app.timers.register(_t, first_interval=max(0.0, TOAST_S - 0.18))
        except (AttributeError, ValueError):
            pass
    try:                                   # it goes away by itself: one redraw when it expires, no polling
        if bpy.app.timers.is_registered(_toast_end):
            bpy.app.timers.unregister(_toast_end)
        bpy.app.timers.register(_toast_end, first_interval=TOAST_S + 0.05)
    except (AttributeError, ValueError):
        pass


def _toast_end():
    msg, t0 = state["toast"]
    if msg and time.time() - t0 < TOAST_S:
        return TOAST_S - (time.time() - t0) + 0.05
    invalidate()
    _tag_area_ptr(state.get("toast_area"))
    return None


def _toast_for(area):
    """The toast this viewport shows now ("" for none)."""
    msg, t0 = state["toast"]
    if not msg or time.time() - t0 >= TOAST_S:
        return ""
    k = state.get("toast_area")
    ak = _akey(area)
    if k is not None and ak is not None and ak != k:
        return ""
    return msg


REFUSAL = {      # what a tool that gives up says when it doesn't say it itself (the toast goes where you clicked)
    "modpro.toggle_cutters": "this part has no cutters yet (add one from Cuts)",
    "modpro.sweep": "select a chain of edges (a profile curve too: the path last)",
    "modpro.smart_retopo": "this shape can't be rebuilt: try another density",
}


def run_op(context, key, idname, props, label=""):
    """Runs a tool for the panel. When it gives up (CANCELLED), a toast by the panel says why (its known reason,
    else the best guess), not only the status bar far from where the user clicked. (Python can't read the report
    an operator made, so the reasons of the tools that give up are listed in REFUSAL.)"""
    area, region = _area_region(context, key)
    mod, fn = idname.split(".")
    op = getattr(getattr(bpy.ops, mod), fn)
    try:
        if area is not None:
            with context.temp_override(area=area, region=region):
                res = op('INVOKE_DEFAULT', **props)
        else:
            res = op('INVOKE_DEFAULT', **props)
    except AttributeError:                 # a favorite kept from an older Mako whose tool is gone
        toast(f"{label or idname}: not in this version of Mako")
        return {'CANCELLED'}
    except (RuntimeError, TypeError) as e:
        toast(f"{label or idname}: {str(e).splitlines()[-1].replace('Error: ', '')[:60]}")
        return {'CANCELLED'}
    if res == {'CANCELLED'} and idname not in QUIET_CANCEL:
        why = REFUSAL.get(idname) or _why_not(context, idname)
        toast(f"{label or idname}: {why[:80]}")
    return res


QUIET_CANCEL = {"modpro.update_install"}       # these say it themselves (their own card / toast)


def _hist_reason(context, o, a):
    """Why modpro.hist would give up on this action (the panel has no status bar under the mouse: say it in a
    toast instead of failing silently), or ""."""
    if o is None or o.type != 'MESH':
        return ""
    h = o.modpro_hist
    i = h.active
    if a == 'UNLOCK':
        from . import history
        return "" if history.last_checkpoint(h) >= 0 else "Nothing is locked"
    if a in ('DELETE', 'UP', 'DOWN', 'DUPLICATE', 'COPY_TO') and not 0 <= i < len(h.steps):
        return "Pick a step in the list first"
    if a in ('UP', 'DOWN'):
        return _hist_blocked(h, i, a)
    if a == 'DUPLICATE' and h.steps[i].op == 'CHECKPOINT':
        return "A manual topology edit can't be repeated"
    if a == 'COPY_TO':
        if not _hist_others(context):
            return "Select the other parts too (the one with the step last)"
        if h.steps[i].op in {'CHECKPOINT', 'MOVE'}:
            return "Manual edits belong to their part: they can't be copied"
    return ""


def do_action(context, key, act, event=None):
    from . import library as L
    ui = context.window_manager.modpro_ui
    _note_event_area(_key_area(context, key))        # its toasts show in this viewport
    kind = act[0]
    if kind == "tab":
        sec = act[1]
        opn = _open_set(context, key)                 # this viewport's sections: the others keep theirs
        if sec in state["edge"]:                      # on an edge bar: point at it (double-click it to bring it back)
            toast(f"{SECTIONS[sec][1]} is on the {state['edge'][sec].lower()} edge · double-click its bar to bring it back")
            _flash(sec)
            return None
        if sec in state["float"]:                     # it's floating: bring its window to attention, no change
            _fold_set(context, key).discard(sec)
            _flash(sec)
        elif event is not None and event.shift:       # Shift+click: add or remove this one
            if sec in opn:
                opn.discard(sec)
            else:
                opn.add(sec)
                _fold_set(context, key).discard(sec)
                state["scroll_to_sec"] = (key, sec)   # scrolled to once it has been drawn in its place
        elif opn == {sec} and A2.on():                # A2: a tab stays picked (the grid is never empty)
            pass
        elif opn == {sec}:                            # click the only one shown: hide it
            opn.clear()
        else:                                         # click: show only this one
            opn.clear()
            opn.add(sec)
            _fold_set(context, key).discard(sec)
            state["scroll"][key] = 0.0
        if opn is not state["open"]:
            state["open"] = set(opn)                  # what a new viewport starts with
        state["active"] = sec
        A2.set_expanded(_key_area(context, key), False)
        if A2.on():                                   # A2: a category tab closes More; a More chip keeps it open
            A2.picked(_key_area(context, key), sec)
    elif kind == "a2_drawer":                         # A2 Pivot: open / close the options under the buttons
        area_ = _key_area(context, key)
        if act[1] == "snap" and event is not None and getattr(event, "alt", False) \
                and getattr(event, "type", 'LEFTMOUSE') == 'LEFTMOUSE':
            from . import snapbtn as SB               # Alt+click the target: next one, nothing opens
            if SB.live_on(context):
                toast("Live holds the snap · stop Live to change it")
            else:
                nxt = SB.cycle(context)
                if nxt:
                    toast(f"Snap to {SB.label(nxt)}")
            invalidate()
        elif act[1] in A2.EDIT_ONLY and context.mode != 'EDIT_MESH':
            toast("Flatten tools work on points: Edit Mode (Tab)")
        elif act[1]:
            A2.set_drawer(area_, act[1])
    elif kind == "a2_more":                           # A2: the More tab is a tab: its chips and their tools
        area_ = _key_area(context, key)
        sec = A2.toggle_more(area_)
        opn = _open_set(context, key)
        opn.clear()
        if sec:
            opn.add(sec)
            _fold_set(context, key).discard(sec)
        state["scroll"][key] = 0.0
        A2.set_expanded(area_, False)
    elif kind == "a2_expand":                         # A2: "+N" shows every tool of the tab, "Less" two rows again
        area_ = _key_area(context, key)
        A2.set_expanded(area_, not A2.expanded(area_))
        state["scroll"][key] = 0.0
    elif kind == "a2_nop":                            # A2: the drawer's own background (clicks stop there)
        return None
    elif kind == "a2_steps_off":                      # A2: hide the Retopo first-run steps
        state["a2_steps_off"] = True
    elif kind == "a2_hist":                           # A2: the History bar opens into the steps and back
        state["a2_hist_open"] = not state.get("a2_hist_open", False)
    elif kind == "toggle":                            # a shown card's title: fold / unfold (this viewport only)
        sec = act[1]
        fold = _fold_set(context, key)
        if sec in fold:
            fold.discard(sec)
        else:
            fold.add(sec)
        invalidate()
    elif kind in ("shade", "view_toggle"):
        sp = _view_space(context, key)
        if sp is not None:
            if kind == "shade":
                sp.shading.type = act[1]
            elif act[1] == "wire":
                sp.overlay.show_wireframes = not sp.overlay.show_wireframes
            else:
                _set_xray(sp, not _xray_on(sp))
        invalidate()
    elif kind == "gizmo":
        try:
            r = bpy.ops.modpro.gizmo_fit(mode=act[1])
        except RuntimeError:
            r = {'CANCELLED'}
        if act[1] == 'FIT':
            toast("Gizmo fitted to the selection · S, then an axis twice" if 'FINISHED' in r
                  else "Select two or more points (Edit Mode)")
        invalidate()
    elif kind == "flat":
        try:
            r = bpy.ops.modpro.flatten(plane=act[1], level=context.window_manager.modpro_ui.align_anchor)
        except RuntimeError:
            r = {'CANCELLED'}
        names = {"AUTO": "onto their plane", "VIEW": "in depth (view)", "LX": "on local X", "LY": "on local Y",
                 "LZ": "on local Z"}
        toast(f"Points flattened {names.get(act[1], 'on ' + act[1])}" if 'FINISHED' in r
              else "Select points to flatten (Edit Mode)")
        invalidate()
    elif kind in ("align_axis", "spread_axis", "align_anchor", "arrange_reset"):
        _arrange_action(context, act)
    elif kind == "select_mode":
        sp = _view_space(context, key)
        if sp is not None:
            on = act[1] == "THROUGH"
            sp.shading.show_xray = on                  # both shadings, so switching Solid/Wire keeps the choice
            sp.shading.show_xray_wireframe = on
            toast("Selecting through the part" if on else "Selecting only what you see")
        invalidate()
    elif kind == "hud_on":
        context.window_manager.modpro_ui.hud_enabled = True
        toast("Balloons shown")
        invalidate()
    elif kind == "upd_btn":
        from . import support as SUP
        if SUP.busy():
            pass
        elif SUP.update.get("state") == "available" and SUP.is_newer(SUP.update.get("version", "")):
            if A2.on():
                A2.set_card(_key_area(context, key), "update")     # the update card says what's in it first
            else:
                run_op(context, key, "modpro.update_install", {"confirm": False}, "Update")   # no second question
        else:
            if not SUP.online_ok():
                toast("Turn on Allow Online Access (Preferences → System → Network)")
            else:
                SUP.update["asked"] = True
                SUP.check(context, force=True)
                toast("Checking for updates…")
    elif kind == "mirror_opt":
        from .hs_tools import find_mirror
        ob = context.active_object
        mm = find_mirror(ob) if ob is not None else None
        if act[1] == "bisect":
            ui.mirror_bisect = not ui.mirror_bisect
            if mm is not None:
                mm.use_bisect_axis = tuple(ui.mirror_bisect and a for a in mm.use_axis)
            toast("Bisect " + ("on" if ui.mirror_bisect else "off"))
        elif mm is not None:
            flip = not any(mm.use_bisect_flip_axis)
            mm.use_bisect_flip_axis = tuple(flip and a for a in mm.use_axis)
            toast("Flip Side " + ("on" if flip else "off"))
        else:
            toast("Mirror an axis first")
        invalidate()
    elif kind in ("snap_toggle", "snap_el", "snap_base", "snap_opt", "snap_more"):
        _snap_action(context, key, act, event)
    elif kind in ("fset_load", "fset_update", "fset_save", "fset_import", "fset_export", "fset_undo"):
        _fset_action(context, key, act)
    elif kind == "mirror_space":
        context.window_manager.modpro_ui.mirror_pivot = act[1]
        toast(f"Mirror: {dict((v, n) for v, n, _d in MIRROR_SPACES)[act[1]]}")
        invalidate()
    elif kind == "sec_close":
        _open_set(context, key).discard(act[1])
        state["float"].pop(act[1], None)
    elif kind == "reset_layout":
        run_op(context, key, "modpro.reset_panel_layout", {}, "Reset")
    elif kind == "collapse":
        _set_collapsed(context, key, True)
        toast("Panel tucked away · click the tab to bring it back")
    elif kind == "expand":
        _set_collapsed(context, key, False)
        try:
            _a, reg_ = _area_region(context, key)
        except (AttributeError, ReferenceError):
            reg_ = None
        if _too_narrow(reg_):
            toast("This view is too narrow for the panel · widen it to open it here")
    elif kind == "edge_dock_back":
        state["edge"].pop(act[1], None)
        _open_set(context, key).add(act[1])
        save_section_layout()
    elif kind == "sec_float":                         # pop the section out into its own window
        sec = act[1]
        lay = _layout.get(key)
        rx = lay["rect"][0] if lay else 400
        n = len(state["float"])
        state["edge"].pop(sec, None)
        fx_ = max(10.0, rx - _panel_w(scale()) - 16 * scale() - n * 24 * scale())
        ft_ = (lay["rect"][1] + lay["rect"][3] - 40 * scale() - n * 24 * scale()) if lay else 600.0
        try:                                          # opened from its button: the whole window on screen
            fh_ = _section_height(context, sec, _content_w(scale()) - 2 * PAD * scale(), scale())
            ft_ = max(ft_, min(fh_ + 8 * scale(), (lay["region"][3] if lay else 900) - 8 * scale()))
        except Exception:
            pass
        if lay and lay["rect"][0] + lay["rect"][2] / 2 < lay["region"][2] / 2:
            # the panel sits on the left: the window opens to its right, not over it
            fx_ = lay["rect"][0] + lay["rect"][2] + 16 * scale() + n * 24 * scale()
        rg_ = lay["region"] if lay else (0, 0, 0, 0)
        state["float"][sec] = (fx_ + rg_[0], ft_ + rg_[1])     # kept in window coordinates
        _float_own(sec, key)
        _open_discard_all(sec)
        _fold_discard_all(sec)
        save_section_layout()
    elif kind == "sec_dock":                          # back into the panel
        sec = act[1]
        state["float"].pop(sec, None)
        state["edge"].pop(sec, None)
        _open_set(context, key).add(sec)
        save_section_layout()
    elif kind == "search":                            # the command palette (the old popup: Ctrl Shift Space)
        if hasattr(bpy.types, "MODPRO_OT_palette") or "palette" in dir(bpy.ops.modpro):
            run_op(context, key, "modpro.palette", {}, "Search")
        else:
            run_op(context, key, "modpro.tool_search", {"mode": 'RUN'}, "Search")
    elif kind == "favadd":
        run_op(context, key, "modpro.tool_search", {"mode": 'FAV'}, "Favorite")
    elif kind == "fav_del":                           # the slot empties: the keys after it don't move
        e = L.clear_favourite(context, act[1])
        if e is not None:
            toast(f"{e[1]} cleared from key {act[1] + 1}" if L.is_ghost(e) else f"{e[1]} removed from favorites")
    elif kind == "fav_save":
        run_op(context, key, "modpro.fav_save", {}, "Save Favorites")
    elif kind == "fav_load":
        run_op(context, key, "modpro.fav_load", {}, "Load Favorites")
    elif kind == "fav":
        favs = L.favourites(context)
        i = act[1]
        if i < len(favs) and favs[i] is not None:
            if event is not None and event.ctrl:
                return do_action(context, key, ("fav_del", i), None)
            elif L.is_ghost(favs[i]):
                toast(f"{favs[i][1]} is not in this version · right-click: clear")
            else:
                e = favs[i]
                run_op(context, key, e[4], e[5], e[1])
    elif kind == "op":
        _k, idname, props, ok, label = act[:5]
        if not ok:
            w_ = state.get("a2_why")
            why = w_[1] if w_ and w_[0] == idname else _why_not(context, idname)
            toast(f"{label}: {why}")                    # the same reason its tooltip gives
        else:
            run_op(context, key, idname, props, label)
    elif kind == "gear":
        try:
            bpy.ops.preferences.addon_show(module=__package__)
        except RuntimeError:
            pass
    elif kind == "update":
        run_op(context, key, "modpro.update_install", {})
    elif kind == "update_hide":
        state["upd_hide"] = True
    elif kind == "live_toggle":
        state["live_open"] = not state.get("live_open", True)
    elif kind == "live_set":
        ls = live_settings(context.active_object)
        if ls is not None and act[1] < len(ls[2]):
            _l, data, prop, _k, _it = ls[2][act[1]]
            setattr(data, prop, act[2])
            ls[3].update_tag()
    elif kind == "live_num":
        return "drag_num"
    elif kind == "hist_toggle":
        state["hist_open"] = not state.get("hist_open", True)
    elif kind == "hstep":
        o = _hist_obj(context)
        if o is not None:
            hud.selected_mod.pop(o.name, None)
            if o.type == 'MESH' and act[1] >= 0:       # History 2: Ctrl+click adds a step, Shift+click a run
                from . import histx
                histx.pick(o, act[1], 'TOGGLE' if getattr(event, "ctrl", False) else
                           ('RANGE' if getattr(event, "shift", False) else 'SET'))
            o.modpro_hist.active = act[1]
    elif kind == "hx_unlink":
        run_op(context, key, "modpro.hist_unlink", {"index": act[1]}, "History")
    elif kind == "hfilm_play":
        from . import histfilm
        o = _hist_obj(context)
        if histfilm.playing():
            histfilm.end()
        elif o is not None and not histfilm.play(o):
            toast("Object Mode to play the timeline")
    elif kind == "hmod":
        o = _hist_obj(context)
        if o is not None and o.modifiers.get(act[1]) is not None:
            hud.selected_feat.pop(o.name, None)
            hud.selected_mod[o.name] = act[1]
            o.modifiers.active = o.modifiers[act[1]]
            hud.undismiss(o)
    elif kind == "hmod_eye":
        o = _hist_obj(context)
        m = o.modifiers.get(act[1]) if o is not None else None
        if m is not None:
            m.show_viewport = not m.show_viewport
    elif kind == "hist" and _sel_mod(_hist_obj(context)) is not None:
        _hist_mod_action(context, key, act[1])
    elif kind in ("cfeat", "cfeat_eye", "cfeat_del", "cfeat_add", "chist"):
        _curve_action(context, act)
    elif kind == "hdel":
        o = _hist_obj(context)
        if o is not None and 0 <= act[1] < len(o.modpro_hist.steps):
            hud.selected_mod.pop(o.name, None)
            name = o.modpro_hist.steps[act[1]].name
            o.modpro_hist.active = act[1]
            run_op(context, key, "modpro.hist", {"action": 'DELETE'}, "History")
            toast(f"Step deleted: {name}")
    elif kind == "heye":
        o = _hist_obj(context)
        if o is not None and act[1] < len(o.modpro_hist.steps):
            st = o.modpro_hist.steps[act[1]]
            st.enabled = not st.enabled
    elif kind == "hist_blocked":
        toast(act[1])
    elif kind == "a2_card":                           # A2: About / update / what's new cards
        A2.set_card(_key_area(context, key), act[1])
    elif kind == "a2_profiles":
        A2.close_drawer(_key_area(context, key))
        try:
            bpy.ops.wm.call_menu(name="MODPRO_MT_profiles")
        except RuntimeError as e:
            toast(f"Profiles: {str(e).splitlines()[-1][:60]}")
    elif kind == "a2_upd_install":
        A2.close_drawer(_key_area(context, key))
        run_op(context, key, "modpro.update_install", {"confirm": False}, "Update")   # no second question
    elif kind == "a2_hist_clear":                     # A2: Delete History asks once more (a second click within 3 s)
        if time.time() - state.get("hist_confirm", 0.0) < A2.CONFIRM_S:
            state["hist_confirm"] = 0.0
            return do_action(context, key, ("hist", 'BAKE'), event)
        state["hist_confirm"] = time.time()
        _anim_redraw(A2.CONFIRM_S + 0.05)
    elif kind == "hist":
        o = _hist_obj(context)
        why = _hist_reason(context, o, act[1])
        if why:
            toast(why)
            return None
        n_before = sum(len(x.modpro_hist.steps) for x in _hist_others(context)) if act[1] == 'COPY_TO' else 0
        res = run_op(context, key, "modpro.hist", {"action": act[1]}, "History")
        if act[1] == 'COPY_TO':
            got = sum(len(x.modpro_hist.steps) for x in _hist_others(context)) - n_before
            toast(f"Copied to {got} part{'s' if got != 1 else ''}" if got else
                  "The step didn't fit on the other parts")
        elif act[1] == 'BAKE' and 'FINISHED' in res:
            toast("Baked into the mesh")
        elif 'CANCELLED' in res:
            toast(f"{dict(HIST_BTNS).get(act[1], 'History')}: nothing to do here")
    elif kind == "tutorial":
        try:
            bpy.ops.wm.url_open(url=act[1])
        except RuntimeError:
            toast("Couldn't open the tutorial link")
    elif kind == "min":                               # this viewport only (like the tuck arrow)
        try:
            area_, _r = _area_region(context, key)
        except AttributeError:
            area_ = None
        area_ = area_ or getattr(context, "area", None)
        if area_ is None:
            state["min"] = not state["min"]
        else:
            state.setdefault("min_areas", {})[area_.as_pointer()] = not _minimised(area_)
            invalidate()
    elif kind == "dock":                              # this viewport only
        area_ = _key_area(context, key)
        _set_place(context, area_, panel_dock='FLOAT' if _dock_of(area_) in {'RIGHT', 'LEFT'} else 'RIGHT')
        state["scroll"].clear()
        request_sync(close_sidebar=True)
    elif kind == "settings":
        ui.focus = act[1]
        area, _r = _area_region(context, key)
        if area is not None:
            area.spaces.active.show_region_ui = True
            for r in area.regions:
                if r.type == 'UI':
                    try:
                        r.active_panel_category = "Mako"
                    except (AttributeError, TypeError):
                        pass
    elif kind == "lib_set":                           # A2 Library / Create › Parts drawers: a panel setting
        if act[1] in LIB_SETTINGS:
            setattr(ui, act[1], act[2])
    elif kind == "libtab":
        if act[1] in {'MATERIALS', 'KITS'}:          # (there is no Parts tab: a saved action for it is ignored)
            ui.lib_tab = act[1]
    elif kind == "chip":
        ui.lib_mat_group = act[1]
    elif kind == "mat":
        run_op(context, key, "modpro.lib_material", {"key": act[1]}, "Material")
    elif kind == "part":
        run_op(context, key, "modpro.lib_part", {"key": act[1]}, "Part")
    elif kind == "kitsave":
        run_op(context, key, "modpro.kit_save", {}, "Save Kit")
    elif kind == "kit":
        run_op(context, key, "modpro.kit_add", {"name": act[1]}, "Kit")
    elif kind == "kitdel":
        forget_texture("kit:" + act[1])
        run_op(context, key, "modpro.kit_remove", {"name": act[1]}, "Kit")
    elif kind == "kitfolder":
        run_op(context, key, "modpro.kit_folder", {}, "Kits")
    elif kind == "slider":
        return "drag"
    hud.tag_redraw()
    return None


LIB_SETTINGS = {"lib_m_size", "lib_bolt_head", "lib_bolt_shaft"}     # what a "lib_set" action may change


def set_slider(context, act, lx):
    from . import library as L
    _k, which, x0, w = act
    f = max(0.0, min(1.0, (lx - x0) / max(w, 1)))
    if which == "hfilm":                            # the History timeline: the part after that step
        from . import histfilm
        o = _hist_obj(context)
        if o is not None and o.type == 'MESH':
            histfilm.scrub(o, f)
        return
    ui = context.window_manager.modpro_ui
    if isinstance(which, str) and which.startswith("sc:"):      # the Scatter drawers: a value of the picked scatter
        from . import scatter
        scatter.set_slider(context, which, f)
        return
    if which == "msize":
        sizes = [i[0] for i in L.M_SIZES]
        ui.lib_m_size = sizes[round(f * (len(sizes) - 1))]
        return
    m = _active_libmat(context)
    if m is not None:
        m.node_tree.nodes[L.WEAR_NODE if which == "wear" else L.DIRT_NODE].outputs[0].default_value = round(f, 2)


_NAME_OF = {"Ripple Spacing": "Ripple", "Bead Sides": "Detail", "Detail (voxel)": "Voxel Size"}


def _limits(owner, label, data, prop):
    """Min/max of a value: the node group socket's limits, else the RNA property's."""
    name = _NAME_OF.get(label, label)
    for m in getattr(owner, "modifiers", []):
        ng = getattr(m, "node_group", None)
        if m.type != 'NODES' or ng is None:
            continue
        for it in ng.interface.items_tree:
            if getattr(it, "in_out", "") == 'INPUT' and it.name == name and hasattr(it, "min_value"):
                return it.min_value, it.max_value
    try:
        rna = data.bl_rna.properties[prop]
        return getattr(rna, "hard_min", None), getattr(rna, "hard_max", None)
    except (KeyError, AttributeError):
        return None, None


def _sdf_hold(on):
    """A Settings value is being dragged (on) or was let go: SDF Blend keeps its quick preview meanwhile."""
    try:
        from . import sdf
        sdf.hold() if on else sdf.release()
    except Exception:
        pass


def live_drag(context, i, v0, dx, event):
    """Drag a Settings value: dx pixels from where the press started."""
    ls = live_settings(context.active_object)
    if ls is None or i >= len(ls[2]):
        return
    _l, data, prop, kind, _it = ls[2][i]
    sc = scale()
    px = dx / sc
    if kind == 'INT':
        step = 0.05 if event.shift else 0.12
        val = int(round(v0 + px * step))
    else:
        from math import radians
        if kind == 'ANGLE':
            val = v0 + radians(px * (0.1 if event.shift else 0.5))
            if event.ctrl:
                val = round(val / radians(5)) * radians(5)
        else:
            obj = ls[3]
            ref = max(abs(v0), max(obj.dimensions) * 0.002 if hasattr(obj, "dimensions") else 0.01, 1e-4)
            val = v0 + px * ref * (0.001 if event.shift else 0.008)
            if event.ctrl:
                stp = 10 ** round(__import__("math").log10(max(ref, 1e-6)) - 1)
                val = round(val / stp) * stp
    lo, hi = _limits(ls[3], _l, data, prop)
    if lo is not None:
        val = max(lo, val)
    if hi is not None:
        val = min(hi, val)
    try:
        setattr(data, prop, val)
    except (TypeError, ValueError):
        return
    ls[3].update_tag()


HIDDEN_SECTIONS = {"simetria", "origem"}   # Symmetry lives in the Pivot bar (Mirror X/Y/Z, Bisect, Flip, Around);
# 0.80 Scatter: Origin / 3D Cursor live in the Pivot card too (its tab became Scatter; the operators stay registered)
EXTRA_SECTIONS = {"natureza", "sim", "rig", "sculpt"}   # "Extra modules" (Preferences, off by default)
PREF_DEFAULTS = {"extra_modules": False, "decor_anim": False, "reduce_motion": False}


def pref(name):
    """An add-on preference (its default when the add-on's preferences aren't there, e.g. in tests: then
    state['pref_<name>'] can set it)."""
    try:
        return getattr(bpy.context.preferences.addons[__package__].preferences, name)
    except (KeyError, AttributeError):
        return state.get("pref_" + name, PREF_DEFAULTS[name])


def hidden_sections():
    return HIDDEN_SECTIONS if pref("extra_modules") else HIDDEN_SECTIONS | EXTRA_SECTIONS


def section_order():
    """Sections in the user's order (Preferences → section order; drag a card's title to change it). Sections the
    list doesn't name (new in an update) go at the end."""
    default = [k for k, _v in sorted(SECTIONS.items(), key=lambda kv: kv[1][0])]
    try:
        saved = bpy.context.preferences.addons[__package__].preferences.section_order
    except (KeyError, AttributeError):
        saved = state.get("section_order", "")
    names = [n for n in saved.split(",") if n in SECTIONS] if saved else []
    names = list(dict.fromkeys(names))
    for k in default:                                     # sections new in an update: next to their neighbour
        if k not in names:
            i = default.index(k)
            prev = next((d for d in reversed(default[:i]) if d in names), None)
            names.insert(names.index(prev) + 1 if prev else 0, k)
    hide = hidden_sections()
    return [(k, SECTIONS[k]) for k in names if k not in hide]


def save_section_order(names):
    txt = ",".join(names)
    state["section_order"] = txt
    try:
        bpy.context.preferences.addons[__package__].preferences.section_order = txt
    except (KeyError, AttributeError):
        pass
    invalidate()


def _modal_timer_sync(op, context):
    """The panel modal's event timer exists only while a section window is being carried."""
    want = getattr(op, "floatdrag", None) is not None
    tm = getattr(op, "timer", None)
    try:
        if want and tm is None:
            op.timer = context.window_manager.event_timer_add(0.1, window=context.window)
        elif not want and tm is not None:
            context.window_manager.event_timer_remove(tm)
            op.timer = None
    except Exception:
        pass


KEYS = {'ONE': 0, 'TWO': 1, 'THREE': 2, 'FOUR': 3, 'FIVE': 4, 'SIX': 5, 'SEVEN': 6, 'EIGHT': 7}


def _fav_mode():
    try:
        return bpy.context.preferences.addons[__package__].preferences.fav_keys
    except (KeyError, AttributeError):
        return 'VIEWPORT'


def _sheet_hud_hover(context, mx, my):
    try:
        from . import sheet as SH, sheet_draw as SD
        if not SD._open and not SH.has_sheet(context.scene):
            return
        area, reg = _area_under(context, mx, my)
        if SD.hover_update(context, area, reg, mx - reg.x if reg is not None else 0,
                           my - reg.y if reg is not None else 0):
            for a in context.window.screen.areas:
                if a.type == 'VIEW_3D':
                    a.tag_redraw()
    except (AttributeError, ReferenceError, TypeError):
        pass


def _modal_overlay_on():
    """One of Mako's modal overlays has the keyboard (command palette, tour, shortcut sheet, sheet editor): their
    own modals see events first, and what they pass on must not run the panel's keys."""
    try:
        from . import palette as PL, tour as T, shortcuts_overlay as SO, sheet_editor as SE
        return bool(PL._st.get("on") or T._st.get("on") or SO._st.get("on") or SE.active_area[0])
    except Exception:
        return False


def close_overlays():
    """Shut the panel's popovers in every viewport (A2 drawers and cards, the armed Delete History). Called on
    Esc, by a click elsewhere and when a modal overlay (palette, tour, shortcut sheet, sheet editor) opens.
    True if one was open."""
    was = False
    try:
        was = A2.close_all()
    except Exception:
        pass
    if time.time() - state.get("hist_confirm", 0.0) < 3.5:
        was = True
    state["hist_confirm"] = 0.0
    if was:
        invalidate()
        try:
            hud.tag_redraw()
        except Exception:
            pass
    return was


def _snap_action(context, key, act, event):
    """The Pivot's Snap button and its drawer: Blender's own tool settings, nothing kept by Mako."""
    from . import snapbtn as SB
    kind = act[0]
    if not SB.mode_ok(context) and kind != "snap_more":
        toast("Snap works in Object and Edit Mode")
    elif kind == "snap_toggle":
        on = SB.toggle(context)
        if on is not None:
            toast("Snap " + ("on · " + SB.summary(context).split(" · ", 1)[-1] if on else "off") + " · Shift Tab")
    elif kind == "snap_more":
        A2.close_all()
        area, region = _area_region(context, key)
        try:
            if area is not None:
                with context.temp_override(area=area, region=region):
                    bpy.ops.wm.call_panel(name="VIEW3D_PT_snapping", keep_open=True)
            else:
                bpy.ops.wm.call_panel(name="VIEW3D_PT_snapping", keep_open=True)
        except (RuntimeError, TypeError) as e:
            toast(f"Snapping: {str(e).splitlines()[-1].replace('Error: ', '')[:60]}")
    elif SB.live_on(context):
        toast("Live holds the snap · stop Live to change it")
    elif kind == "snap_el":
        els = SB.pick(context, act[1], add=bool(event is not None and getattr(event, "shift", False)))
        if els:
            toast("Snap to " + " + ".join(SB.label(e) for e in SB.state(context)["els"]))
    elif kind == "snap_base":
        if SB.set_base(context, act[1]):
            toast(f"Snap base: {act[1].title()}")
    elif kind == "snap_opt":
        v = SB.toggle_opt(context, act[1])
        if v is not None:
            toast(("Align Rotation" if act[1] == "align" else "Backface Culling") + (" on" if v else " off"))
    invalidate()


def _fset_action(context, key, act):
    """The Favorite sets drawer (favsets.py)."""
    from . import favsets as FS
    kind = act[0]
    if kind == "fset_load":
        msg = FS.load_set(context, act[1])
        A2.close_all()
        if msg:
            toast(msg + " · Undo in the sets")
    elif kind == "fset_update":
        n = FS.update_active(context)
        toast(f"{n} updated" if n else "No set is active: Save as new")
    elif kind == "fset_undo":
        toast(FS.undo_load(context) or "Nothing to undo")
    else:
        A2.close_all()
        op = {"fset_save": "modpro.fav_set_save", "fset_import": "modpro.fav_set_import",
              "fset_export": "modpro.fav_set_export"}[kind]
        run_op(context, key, op, {}, {"fset_save": "Save as new", "fset_import": "Import sets",
                                      "fset_export": "Export sets"}[kind])
    invalidate()


def _fset_menu(context, key, name):
    """Right-click a set in the drawer: Rename, Delete (Reset to built-in), Use in Edit Mode."""
    from . import favsets as FS
    FS.open_menu(name)
    area, region = _area_region(context, key)
    try:
        if area is not None and region is not None:
            with context.temp_override(area=area, region=region):
                bpy.ops.wm.call_menu(name="MODPRO_MT_fav_set")
        else:
            bpy.ops.wm.call_menu(name="MODPRO_MT_fav_set")
    except (RuntimeError, TypeError) as e:
        toast(f"Sets: {str(e).splitlines()[-1].replace('Error: ', '')[:60]}")


def _fav_key_slot(context, event, over_panel=False):
    """The favorite (index) a number key runs here, or None when the key keeps its Blender meaning. One policy
    over the panel and over the view: 'VIEWPORT' (default): 1–8 over a 3D view (in Edit Mode 1/2/3 stay Blender's
    vertex/edge/face keys unless 'Favorites take 1/2/3' is on); 'ALT': Alt+1–8; 'PANEL': only over the panel. An
    empty slot never takes the key."""
    mode = _fav_mode()
    if event.ctrl or event.shift or event.oskey or getattr(event, "is_repeat", False):
        return None                         # held key: run once (Blender's keymaps ignore auto-repeat too)
    if mode == 'PANEL' and (not over_panel or event.alt):
        return None
    if mode != 'PANEL' and (mode == 'ALT') != bool(event.alt):
        return None
    if context.mode == "EDIT_TEXT" or getattr(getattr(context, "space_data", None), "type", "") == "TEXT_EDITOR":
        return None                         # typing digits into a 3D text
    try:
        from .marking import get_prefs
        smooth = getattr(get_prefs(), "smooth_keys", 'ALT')
    except Exception:
        smooth = 'ALT'
    if KEYS[event.type] < 3 and ((smooth == 'MAYA' and not event.alt and not context.mode.startswith('EDIT'))
                                 or (smooth == 'ALT' and event.alt)):
        return None                         # 1/2/3 belong to the smooth-preview keys the user picked
    if not over_panel:
        area, reg = _area_under(context, event.mouse_x, event.mouse_y)
        if area is None or area.type != 'VIEW_3D' or reg is None or reg.type != 'WINDOW':
            return None
    i = KEYS[event.type]
    if context.mode.startswith('EDIT') and i < 3 and mode != 'ALT':
        try:
            take = bpy.context.preferences.addons[__package__].preferences.fav_take_123
        except (KeyError, AttributeError):
            take = False
        if not take:
            return None                     # Blender's 1/2/3 select modes win in Edit Mode
    from . import library as L
    favs = L.favourites(context)
    if i >= len(favs) or favs[i] is None or L.is_ghost(favs[i]):
        return None                         # empty slot (or a tool not in this version): the key stays Blender's
    return i


def _fav_key_here(context, event):
    """Favorite keys away from the panel (the policy: _fav_key_slot). Runs it; True when it took the key."""
    i = _fav_key_slot(context, event)
    if i is None:
        return False
    area, reg = _area_under(context, event.mouse_x, event.mouse_y)
    from . import library as L
    favs = L.favourites(context)
    e = favs[i]
    mod, fn = e[4].split(".")
    try:
        with context.temp_override(area=area, region=reg):
            getattr(getattr(bpy.ops, mod), fn)('INVOKE_DEFAULT', **e[5])
    except AttributeError:                  # a favorite kept from an older Mako whose tool is gone
        toast(f"{e[1]}: not in this version of Mako", area=area)
    except (RuntimeError, TypeError) as ex:
        toast(f"{e[1]}: {str(ex).splitlines()[-1].replace('Error: ', '')[:60]}", area=area)
    hud.tag_redraw()
    return True


class MODPRO_OT_panel_modal(bpy.types.Operator):
    """Keeps the Mako panel clickable"""
    bl_idname = "modpro.panel_modal"
    bl_label = "Mako Panel"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        global _running, _start_pending
        _start_pending = False
        try:
            wp = context.window.as_pointer()
        except (AttributeError, ReferenceError):
            wp = None
        if wp in _running_wins:
            return {'CANCELLED'}
        _running_wins.add(wp)
        self._win = wp
        _running = True
        self._token = _token        # which registration started it (see modal)
        self.drag = None
        self.secdrag = None
        self.tooldrag = None
        self.paneldrag = None
        self.edgedrag = None
        self.tabdrag = None
        self.floatdrag = None
        state.pop("carrying", None)
        self.gapdrag = None
        self.timer = None       # no polling: a timer runs only while a section window is carried (edge dwell)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _stop(self, context):
        global _running
        _running_wins.discard(getattr(self, "_win", None))
        _running = bool(_running_wins)
        if getattr(self, "timer", None) is not None:
            try:
                context.window_manager.event_timer_remove(self.timer)
            except Exception:
                pass
            self.timer = None

    def _pulled_out(self, dkey, sec, mx, my):
        """A section (title or tab) dragged out of the panel: it becomes a floating window under the mouse and the
        drag goes on as a window drag. True when that happened."""
        lay = _layout.get(dkey) or {}
        reg = lay.get("region", (0, 0, 0, 0))
        rect = lay.get("rect")
        if not rect:
            return False
        rlx, rly = mx - reg[0], my - reg[1]
        x, y, w, h = rect
        out = 48 * scale()
        dx_ = max(x - rlx, rlx - (x + w), 0.0)
        dy_ = max(y - rly, rly - (y + h), 0.0)
        d_ = max(dx_, dy_)
        if d_ < out:
            if d_ > 0:          # on its way out: a small card of the section stretches after the mouse
                state["peel"] = (sec, rlx, rly, d_ / out, time.time())
                _anim_redraw(0.2)
            else:
                state.pop("peel", None)
            return False
        state.pop("peel", None)
        # where it came from: the title row it was pulled by (or its tab), as a fading slot
        src = next(((hx, hy, hw, hh) for hx, hy, hw, hh, act in lay.get("hits", [])
                    if act in (("toggle", sec), ("tab", sec))), None)
        _tear(sec, src or (x, y + h - 60 * scale(), w, 40 * scale()))
        state["float"][sec] = (mx - 40 * scale(), my + 14 * scale())     # window coordinates
        _float_own(sec, dkey)
        _open_discard_all(sec)
        _fold_discard_all(sec)
        state.pop("drag_sec", None)
        self.secdrag = None
        self.floatdrag = (dkey, sec, 40 * scale(), -14 * scale(), True)
        state["mouse"] = {}
        invalidate()
        hud.tag_redraw()
        return True

    def _paneldrag_event(self, context, event, mx, my):
        """Drag the whole panel by its header: it floats where you let go, or docks on the edge you drop it at."""
        dkey, x0, y0, bx0, btop0, moved = self.paneldrag[:6]
        click_act = self.paneldrag[6] if len(self.paneldrag) > 6 else None
        lay = _layout.get(dkey) or {}
        reg = lay.get("region", (0, 0, 0, 0))
        rlx, rly = mx - reg[0], my - reg[1]
        ui = context.window_manager.modpro_ui
        s = scale()
        if event.type == 'MOUSEMOVE':
            if not moved and (abs(rlx - x0) > 6 * s or abs(rly - y0) > 6 * s):
                moved = True
            if moved:
                state["panel_dragging"] = True
                _dock_last.pop(dkey, None)            # it follows the mouse: no glide while dragging
                nx = bx0 + (rlx - x0)
                ntop = btop0 + (rly - y0)                  # the panel's top edge, region coordinates
                _set_place(context, _key_area(context, dkey), panel_dock='FLOAT', panel_fx=max(0.0, nx),
                           panel_fy=max(0.0, reg[3] - ntop - state.get("_head_off", 0.0)))   # this viewport only
                edge = 28 * s
                # the same rule on both sides: the panel's edge reaches the view's edge, or the mouse does
                pw_ = (lay.get("rect") or (0, 0, _panel_w(s), 0))[2]
                hint = 'LEFT' if nx < edge or rlx < edge else (
                    'RIGHT' if nx + pw_ > reg[2] - edge or rlx > reg[2] - edge else None)
                old_ = state.get("dock_hint")
                dy = max(0.0, (reg[3] - ntop) - state.get("_head_off", 0.0) - 16 * s)   # under the top corner
                if (old_ or (None,))[0] != hint:
                    if hint:
                        area_, reg_ = _area_region(context, dkey)
                        _dock_fx_set(hint, _akey(area_), _docked_rect(context, area_, reg_, hint, dy), reg[2], reg[3])
                    else:
                        _dock_fx_set(None)
                elif hint:                                  # still in the zone: snap the ghost to the new height
                    area_, reg_ = _area_region(context, dkey)
                    fx_ = state.get("dock_fx")
                    g_ = _docked_rect(context, area_, reg_, hint, dy)
                    if fx_ is not None and g_ is not None:
                        fx_["ghost"] = g_                   # exact docked box, no tween: it cannot drift off
                state["dock_hint"] = (hint, reg[2], reg[3], dy) if hint else None
                state["mouse"] = {}          # no hover while the panel moves under the mouse
                state["tip"] = None
                invalidate()
                hud.tag_redraw()
            self.paneldrag = (dkey, x0, y0, bx0, btop0, moved, click_act)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.paneldrag = None
            state.pop("panel_dragging", None)
            hint = state.pop("dock_hint", None)
            _dock_fx_set(None)                      # the preview fades out as the panel glides into its place
            if moved and hint:
                if lay.get("rect"):
                    _dock_anim[dkey] = (tuple(lay["rect"]), time.time())     # glide from where it was dropped
                    if not bpy.app.timers.is_registered(_dock_anim_tick):
                        bpy.app.timers.register(_dock_anim_tick, first_interval=0.01)
                _dock_last.pop(dkey, None)
                _set_place(context, _key_area(context, dkey), panel_dock=hint[0],
                           panel_dy=float(hint[3]) if len(hint) > 3 else 0.0)
                state["scroll"].clear()
                request_sync(close_sidebar=hint[0] == 'RIGHT')
                toast("Panel docked " + ("left" if hint[0] == 'LEFT' else "right"))
            elif not moved and click_act is not None:
                do_action(context, dkey, click_act, event)     # a plain click on the fin / wordmark: About
            invalidate()
            hud.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self.paneldrag = None
            state.pop("panel_dragging", None)
            state.pop("dock_hint", None)
            _dock_fx_set(None)
            invalidate()
            return {'RUNNING_MODAL'}
        return None

    EDGE_DWELL = 0.35        # seconds the mouse rests by an edge before the window docks there

    def _float_edge_hint(self, reg, rlx, rly):
        """While a window is carried: dock only when the mouse rests by an edge for a moment, so a window can
        be moved anywhere (even mostly off the screen) without snapping onto the edge it passes."""
        side = _edge_for_mouse(reg, rlx, rly, scale())   # the mouse, not the window, picks the edge
        uf = getattr(self, "_undock_from", None)
        if uf and math.hypot(rlx + reg[0] - uf[1], rly + reg[1] - uf[2]) < 140 * scale():
            side = None                         # just pulled off an edge: no docking until it's well away
        w_ = getattr(self, "_edge_wait", None)
        now = time.time()
        if side is None:
            self._edge_wait = None
            new = None
        elif w_ is None or w_[0] != side or math.hypot(rlx - w_[2], rly - w_[3]) > 30 * scale():
            self._edge_wait = (side, now, rlx, rly)      # (re)start the wait where the mouse is now
            new = None
        else:
            new = (side, reg[2], reg[3]) if now - w_[1] >= self.EDGE_DWELL else None
        if new != state.get("edge_hint"):
            state["edge_hint"] = new
            invalidate()
            hud.tag_redraw()

    def _undock(self, dkey, sec, rlx, rly):
        """Take a section off its edge bar: it floats under the mouse and the drag goes on. The edge it came from
        doesn't take it back until the mouse has gone well away (else a short pull would dock it again)."""
        side = state["edge"].pop(sec, None)
        s = scale()
        reg = _layout.get(dkey, {}).get("region", (0, 0, 0, 0))
        top = rly + 14 * s
        if side == "BOTTOM":
            top = max(top, min(reg[3] - 40 * s, rly + 260 * s))    # hang it above the mouse, off the bottom edge
        head_ = next(((hx, hy, hw, hh) for hx, hy, hw, hh, act in
                      _layout.get(dkey, {}).get("hits", []) if act == ("edge_head", sec) and hw < 80 * s), None)
        _tear(sec, head_ or (rlx - 18 * s, rly - 18 * s, 36 * s, 36 * s))
        state["float"][sec] = (rlx - 40 * s + reg[0], top + reg[1])     # window coordinates
        _float_own(sec, dkey)
        self._undock_from = (side, rlx + reg[0], rly + reg[1])          # window coordinates
        self.floatdrag = (dkey, sec, 40 * s, rly - top, True)
        state["mouse"] = {}
        save_section_layout()
        invalidate()
        hud.tag_redraw()

    def _tooldrag_event(self, context, event, mx, my):
        from . import library as L
        dkey, act, x0, y0, moved, ctrl = self.tooldrag
        reg = _layout.get(dkey, {}).get("region", (0, 0, 0, 0))
        rlx, rly = mx - reg[0], my - reg[1]
        if event.type == 'MOUSEMOVE':
            if not moved and (abs(rlx - x0) > 6 * scale() or abs(rly - y0) > 6 * scale()):
                moved = True
            if moved and act[0] == "op" and len(act) > 6 and act[6] in state["edge"]:
                self.tooldrag = None                    # a tile of an edge bar: the drag pulls its section off
                self._undock(dkey, act[6], rlx, rly)
                return {'RUNNING_MODAL'}
            if moved:
                if act[0] == "op":
                    icon, label = (act[5] if len(act) > 5 else None), act[4]
                else:
                    favs = L.favourites(context)
                    e = favs[act[1]] if act[1] < len(favs) else None     # (None: an empty slot)
                    icon, label = (e[3], e[1]) if e else (None, "")
                state["drag_tool"] = {"icon": icon, "label": label, "pos": (rlx, rly)}
                state["mouse"] = {dkey: (rlx, rly)}
                invalidate()
                hud.tag_redraw()
            self.tooldrag = (dkey, act, x0, y0, moved, ctrl)
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.tooldrag = None
            state.pop("drag_tool", None)
            if not moved:
                do_action(context, dkey, act, event)
            else:
                target = None
                key2, lay2, lx2, ly2 = _find(mx, my, context)
                if lay2 is not None:
                    for hx, hy, hw, hh, a in reversed(lay2["hits"]):
                        if hx <= lx2 <= hx + hw and hy <= ly2 <= hy + hh and a[0] in ("fav", "favadd"):
                            target = a
                            break
                if target is None and act[0] == "fav":
                    do_action(context, dkey, ("fav_del", act[1]), None)     # dragged off the row: removed
                elif target is None:
                    toast("Drop it on the favorites row to keep it")
                else:
                    idx = target[1] if len(target) > 1 else None
                    if act[0] == "op":
                        sec = act[6] if len(act) > 6 else ""
                        msg = L.add_favourite(context, act[1], act[2], act[4], (act[5] if len(act) > 5 else "") or "",
                                              SECTIONS[sec][1] if sec in SECTIONS else "Mako", idx)
                    else:                                       # slots are fixed: a move swaps two of them
                        msg = L.move_favourite(context, act[1], act[1] if idx is None else idx)
                    if msg:
                        toast(msg)
            invalidate()
            hud.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
            self.tooldrag = None
            state.pop("drag_tool", None)
            invalidate()
            hud.tag_redraw()
            return {'RUNNING_MODAL'}
        return None

    def modal(self, context, event):
        if _retired or getattr(self, "_token", _token) is not _token:
            return {'CANCELLED'}     # this version was unloaded (an update / re-enabled): the new one has the events
        try:
            return self._modal(context, event)
        except ReferenceError:
            self.drag = None
            _sdf_hold(False)
            return {'PASS_THROUGH'}
        except Exception as e:      # never lock the interface
            print("Mako panel:", e)
            self.drag = None
            _sdf_hold(False)
            return {'PASS_THROUGH'}

    def _modal(self, context, event):
        r = MODPRO_OT_panel_modal._modal_body(self, context, event)
        if event.type == 'LEFTMOUSE' and event.value in {'PRESS', 'DOUBLE_CLICK'}:
            # who took the press gets its release: the panel's press (a button, the fold arrow, a click that closed
            # a drawer…) keeps its release even when the panel has moved away; a press Blender had keeps its own
            self._own_lmb = 'PASS_THROUGH' not in r
        return r

    def _modal_body(self, context, event):
        ui = context.window_manager.modpro_ui
        if not ui.panel_show:
            self._stop(context)
            state["mouse"].clear()
            hud.tag_redraw()
            return {'FINISHED'}
        if event.type == 'N' and event.value == 'PRESS' and n_key_on() and not (event.ctrl or event.alt or
                                                                                event.shift or event.oskey):
            area, reg_ = _area_under(context, event.mouse_x, event.mouse_y)
            if area is not None and reg_ is not None:
                shown = toggle_area(area)
                sp = area.spaces.active
                if shown and sp.show_region_ui and _dock_of(area) == 'RIGHT':
                    sp.show_region_ui = False          # the panel takes the sidebar's place again
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
        _modal_timer_sync(self, context)
        if event.type == 'TIMER':
            # only while a section window is carried: arm the edge it rests by. Tooltips and toasts don't poll
            # (they schedule their own one-shot redraws of their viewport: _tip_kick, _toast_end).
            if getattr(self, "floatdrag", None) is not None and self.floatdrag[4]:
                dkey, _sec, _ox, _oy, _mv = self.floatdrag
                lm = getattr(self, "_last_mouse", None)
                hk_ = (_find(lm[0], lm[1], context)[0] or _nearest_layout(lm[0], lm[1], context)) if lm else None
                reg = _layout.get(hk_, {}).get("region", (0, 0, 0, 0))
                if lm and hk_ is not None and (state.get("edge_hint") or (None,))[0] != "PANEL":
                    self._float_edge_hint(reg, lm[0] - reg[0], lm[1] - reg[1])   # resting by an edge: arm it
            return {'PASS_THROUGH'}
        mx, my = event.mouse_x, event.mouse_y
        self._last_mouse = (mx, my)
        if event.type == 'MOUSEMOVE':
            _sheet_hud_hover(context, mx, my)       # the Sheet HUD opens up while the mouse is on it
        if event.type != 'MOUSEMOVE' or getattr(self, "_ev_area_xy", None) is None or \
                abs(mx - self._ev_area_xy[0]) + abs(my - self._ev_area_xy[1]) > 24:
            try:
                self._ev_area_xy = (mx, my)
                _note_event_area(_area_under(context, mx, my)[0])     # toasts go to the viewport in use
            except (AttributeError, ReferenceError, TypeError):
                pass
        if getattr(self, "gapdrag", None) is not None:
            x0, v0 = self.gapdrag
            ui_ = context.window_manager.modpro_ui
            if event.type == 'MOUSEMOVE':
                k = 0.004 * (0.1 if event.ctrl else 1.0) / scale()
                v = v0 + (mx - x0) * k
                if event.shift:
                    v = round(v / 0.05) * 0.05
                ui_.spread_gap = v                      # the parts follow live (its update arranges them)
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.gapdrag = None
                state.pop("gap_dragging", None)
                bpy.ops.ed.undo_push(message="Gap")
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type in {'RIGHTMOUSE', 'ESC'}:
                ui_.spread_gap = v0
                self.gapdrag = None
                state.pop("gap_dragging", None)
                invalidate()
                return {'RUNNING_MODAL'}
        key, lay, lx, ly = _find(mx, my, context)
        if getattr(self, "floatdrag", None) is not None:
            dkey, sec, ox, oy, moved = self.floatdrag
            # the viewport under the mouse now; over a header / border / past the window's edge: the nearest one
            # (not the one it came from, which would read the mouse in its own coordinates)
            hkey = key if key is not None else (_nearest_layout(mx, my, context) or dkey)
            reg = _layout.get(hkey, {}).get("region", (0, 0, 0, 0))
            rlx, rly = mx - reg[0], my - reg[1]
            if event.type == 'MOUSEMOVE':
                if moved or abs(mx - ox - state["float"].get(sec, (0, 0))[0]) > 4 or \
                        abs(my - oy - state["float"].get(sec, (0, 0))[1]) > 4:
                    moved = True
                    state["float"][sec] = (mx - ox, my - oy)        # window coordinates: crosses viewports
                    _float_own(sec, hkey)
                    state["carrying"] = sec
                    fr_ = state.get("float_rects", {}).get(sec)
                    prect = (_layout.get(hkey) or {}).get("rect")
                    if prect and prect[0] <= rlx <= prect[0] + prect[2] and prect[1] <= rly <= prect[1] + prect[3] \
                            and prect[2] > 60 * scale():
                        state["edge_hint"] = ("PANEL", prect, None)          # over the panel: it goes back in
                    elif fr_ is not None:
                        self._float_edge_hint(reg, rlx, rly)
                    elif (state.get("edge_hint") or (None,))[0] == "PANEL":
                        state.pop("edge_hint", None)    # off the panel again (before the window was first drawn)
                    state["mouse"] = {}
                    invalidate()
                    hud.tag_redraw()
                self.floatdrag = (dkey, sec, ox, oy, moved)
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.floatdrag = None
                state.pop("carrying", None)
                self._undock_from = None
                self._edge_wait = None
                if state.pop("lifted", None) is not None:
                    _anim_redraw(0.05)
                hint = state.pop("edge_hint", None)
                if moved and hint and hint[0] == "PANEL":
                    state["float"].pop(sec, None)
                    _open_set(context, hkey).add(sec)
                    toast(f"{SECTIONS[sec][1]} is back in the panel")
                elif moved and hint:
                    state["float"].pop(sec, None)
                    state["edge"][sec] = hint[0]
                    try:                                    # the bar belongs to the viewport it was dropped in
                        area_, _r = _area_region(context, hkey)
                    except AttributeError:
                        area_ = None
                    if area_ is not None:
                        state.setdefault("edge_area", {})[sec] = area_.as_pointer()
                    else:
                        state.get("edge_area", {}).pop(sec, None)
                    toast(f"{SECTIONS[sec][1]} docked to the {hint[0].lower()} edge")
                if not moved:
                    do_action(context, dkey, ("toggle", sec), event)
                save_section_layout()
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
        if getattr(self, "tabdrag", None) is not None:
            dkey, act, x0, y0, shift = self.tabdrag
            if event.type == 'MOUSEMOVE':
                if self._pulled_out(dkey, act[1], mx, my):
                    self.tabdrag = None
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.tabdrag = None
                ev_ = types.SimpleNamespace(shift=shift, ctrl=False, alt=False)
                do_action(context, dkey, act, ev_)
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
        if getattr(self, "edgedrag", None) is not None:
            dkey, sec, x0, y0 = self.edgedrag
            reg = _layout.get(dkey, {}).get("region", (0, 0, 0, 0))
            rlx, rly = mx - reg[0], my - reg[1]
            if event.type == 'MOUSEMOVE' and (abs(rlx - x0) > 6 * scale() or abs(rly - y0) > 6 * scale()):
                self.edgedrag = None                    # pulled off its edge: a floating window under the mouse
                self._undock(dkey, sec, rlx, rly)
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.edgedrag = None
                return {'RUNNING_MODAL'}
            if event.type == 'MOUSEMOVE':
                return {'RUNNING_MODAL'}
        if getattr(self, "paneldrag", None) is not None:
            r = self._paneldrag_event(context, event, mx, my)
            if r is not None:
                return r
        if getattr(self, "tooldrag", None) is not None:
            r = self._tooldrag_event(context, event, mx, my)
            if r is not None:
                return r
        if getattr(self, "secdrag", None) is not None:
            dkey, sec, y0, moved = self.secdrag
            if event.type == 'MOUSEMOVE' and self._pulled_out(dkey, sec, mx, my):
                return {'RUNNING_MODAL'}
            if event.type == 'MOUSEMOVE':
                rly = my - _layout.get(dkey, {}).get("region", (0, 0, 0, 0))[1]
                rlx_ = mx - _layout.get(dkey, {}).get("region", (0, 0, 0, 0))[0]
                if not moved and abs(rly - y0) > 18 * scale() and abs(rly - y0) > abs(rlx_ - self._sec_x0) * 1.5:
                    moved = True                       # clearly up or down: reorder (sideways = pull it out)
                if moved:
                    state["drag_sec"] = (sec, rly)
                    info = (_layout.get(dkey) or {}).get("scroll")
                    if info is not None:             # near the edges: scroll so any place can be reached
                        clip, mx_scroll = info
                        edge = 28 * scale()
                        v = state["scroll"].get(dkey, 0.0)
                        if rly < clip[1] + edge:
                            v += 14 * scale()
                        elif rly > clip[1] + clip[3] - edge:
                            v -= 14 * scale()
                        state["scroll"][dkey] = max(0.0, min(mx_scroll, v))
                    invalidate()
                    hud.tag_redraw()
                self.secdrag = (dkey, sec, y0, moved)
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                self.secdrag = None
                drag = state.pop("drag_sec", None)
                if moved and drag is not None:
                    places = state.get("sec_places", {}).get(dkey, [])
                    names = [k for k, _v in section_order()]
                    others = [k for k, _t, _b in places if k != sec]
                    idx = _drop_index(places, sec, drag[1])
                    new = [k for k in names if k != sec]
                    anchor = others[idx] if idx < len(others) else None
                    if anchor in new:
                        new.insert(new.index(anchor), sec)
                    elif others:
                        new.insert(new.index(others[-1]) + 1, sec)
                    else:
                        new.append(sec)
                    if new != names:
                        save_section_order(new)
                        toast(f"{SECTIONS[sec][1]} moved")
                else:
                    do_action(context, dkey, ("toggle", sec), event)
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
                self.secdrag = None
                state.pop("drag_sec", None)
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
        if self.drag is not None:
            dkey, act = self.drag
            if event.type in {'MOUSEMOVE', 'LEFT_SHIFT', 'RIGHT_SHIFT', 'LEFT_CTRL', 'RIGHT_CTRL'}:
                invalidate()
                if act[0] == "num":
                    live_drag(context, act[1], act[3], mx - act[2], event)
                else:
                    rx = _layout.get(dkey, {}).get("region", (0, 0, 0, 0))[0]
                    set_slider(context, act, mx - rx)
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
            if (event.type == 'LEFTMOUSE' and event.value == 'RELEASE') or event.type in {'ESC', 'RIGHTMOUSE'}:
                self.drag = None
                if act[0] == "num":
                    _sdf_hold(False)                         # let go: SDF Blend computes its real result
                if act[0] == "slider" and act[1] == "hfilm":     # the timeline let go: back to the real part
                    from . import histfilm
                    histfilm.end()
                return {'RUNNING_MODAL'}
        if getattr(self, "histdrag", None) is not None:     # A2 History: a step dragged up or down
            hkey, hidx, hy0, hmoved = self.histdrag
            hreg = _layout.get(hkey, {}).get("region", (0, 0, 0, 0))
            hly = my - hreg[1]
            if event.type == 'MOUSEMOVE':
                if not hmoved and abs(hly - hy0) > 6 * scale():
                    hmoved = True
                self.histdrag = (hkey, hidx, hy0, hmoved)
                state["hist_drag"] = (hidx, hly, hmoved)
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
            if (event.type == 'LEFTMOUSE' and event.value == 'RELEASE') or event.type in {'ESC', 'RIGHTMOUSE'}:
                self.histdrag = None
                state.pop("hist_drag", None)
                if hmoved and event.type == 'LEFTMOUSE':
                    _hist_drop(context, hkey, hidx, hly)
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE':                   # History: hovering a step previews the part at that step
            _hist_preview_hover(context, lay, lx if lay is not None else 0, ly if lay is not None else 0)
        if lay is not None and _animating(key):
            # the panel is sliding (or just stopped): no hover, no tooltip; a click on it does nothing (its buttons
            # are moving under the mouse), anything else goes on as usual
            if state["mouse"]:
                state["mouse"] = {}
            if event.value in {'PRESS', 'DOUBLE_CLICK'} and event.type in {
                    'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
                if event.type == 'LEFTMOUSE':
                    self._own_lmb = True
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and getattr(self, "_own_lmb", False):
                self._own_lmb = False
                return {'RUNNING_MODAL'}
            return {'PASS_THROUGH'}
        # hover
        new_mouse = {key: (lx, ly)} if lay is not None else {}
        if new_mouse != state["mouse"]:
            state["mouse"] = new_mouse
            hud.tag_redraw()
        # popovers (an A2 drawer or card, the armed Delete History): one at a time in the whole window. A press
        # anywhere else closes it (in a panel the click does nothing more; out in a view, any editor, it goes on to
        # Blender), Esc closes it wherever the mouse is.
        if event.value == 'PRESS' and event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'ESC'}:
            ok_ = A2.open_key() if A2.on() else None
            armed = time.time() - state.get("hist_confirm", 0.0) < A2.CONFIRM_S
            if not armed and state.get("hist_confirm", 0.0):
                state["hist_confirm"] = 0.0             # Delete History's confirm ran out: it is plainly disarmed
            if ok_ is not None or armed:
                if event.type == 'ESC':
                    close_overlays()
                    return {'RUNNING_MODAL'}
                own = False
                if lay is not None:
                    under = [a_ for hx, hy, hw, hh, a_ in reversed(lay["hits"])
                             if hx <= lx <= hx + hw and hy <= ly <= hy + hh]
                    if ok_ is not None and _akey(_key_area(context, key)) == ok_:
                        dr_ = lay.get("drawer_rect")
                        own = dr_ is not None and dr_[0] <= lx <= dr_[0] + dr_[2] and dr_[1] <= ly <= dr_[1] + dr_[3]
                    if ok_ is not None and not own and any(a_[0] == "a2_drawer" for a_ in under):
                        own = True                     # a Pivot button (this view's or another's): switches to its drawer
                    elif ok_ is None and event.type == 'LEFTMOUSE' and under and under[0] == ("a2_hist_clear",):
                        own = True                                             # the confirming second click
                if not own:
                    if ok_ is not None:
                        A2.close_all()
                    state["hist_confirm"] = 0.0
                    invalidate()
                    hud.tag_redraw()
                    if ok_ is not None and lay is not None:
                        return {'RUNNING_MODAL'}
        if event.value == 'PRESS' and ((A2.on() and A2.open_key() is not None) or _modal_overlay_on()):
            if event.type in KEYS or (lay is not None and (event.type in {'DEL', 'X'} or (
                    event.ctrl and event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}))):
                return {'RUNNING_MODAL'} if lay is not None else {'PASS_THROUGH'}   # no panel keys under a popover
        if lay is None:
            if A2.on() and event.value == 'PRESS' and event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'ESC'}:
                area_, _r = _area_under(context, mx, my)
                if area_ is not None and A2.close_drawer(area_):   # a click away from the panel shuts its drawer
                    invalidate()
                    hud.tag_redraw()
                    if event.type == 'ESC':
                        return {'RUNNING_MODAL'}
            if event.type in KEYS and event.value == 'PRESS' and _fav_key_here(context, event):
                return {'RUNNING_MODAL'}        # favorites 1–8 from anywhere in the 3D view
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE' and getattr(self, "_own_lmb", False):
                self._own_lmb = False           # the release of a press the panel took (e.g. the fold arrow, the
                return {'RUNNING_MODAL'}        # panel then slid away): not a stray click for the viewport
            return {'PASS_THROUGH'}
        if event.type == 'MOUSEMOVE':
            return {'PASS_THROUGH'}
        invalidate()        # a click, wheel or key over the panel: it will look different
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.ctrl and not (event.shift or event.alt):
            try:                             # Ctrl+wheel over the panel: darker / lighter
                ui_ = context.window_manager.modpro_ui
                ui_.panel_darkness = max(0.0, min(1.0, ui_.panel_darkness + (0.1 if event.type == 'WHEELDOWNMOUSE' else -0.1)))
                toast(f"Panel darkness {round(ui_.panel_darkness * 100)}%  ·  Ctrl+wheel", area=_key_area(context, key))
            except (AttributeError, TypeError):
                pass
            invalidate()
            hud.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            fb_ = next((act for hx, hy, hw, hh, act in reversed(lay["hits"])
                        if act[0] == "float_body" and hx <= lx <= hx + hw and hy <= ly <= hy + hh), None)
            if fb_ is not None:              # a tall floating window: the wheel scrolls its tools
                d_ = 48 * scale() * (1 if event.type == 'WHEELDOWNMOUSE' else -1)
                state.setdefault("float_scroll", {})[fb_[1]] = max(0.0, state["float_scroll"].get(fb_[1], 0.0) + d_)
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and any(
                act == ("hist_rows",) and hx <= lx <= hx + hw and hy <= ly <= hy + hh
                for hx, hy, hw, hh, act in lay["hits"]):
            state["hist_scroll"] = max(0, state.get("hist_scroll", 0) + (1 if event.type == 'WHEELDOWNMOUSE' else -1))
            hud.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN'}:
            info = lay.get("scroll")
            if info is not None:
                _clip, mx_scroll = info
                d = 48 * scale()
                if event.type == 'TRACKPADPAN':
                    dy = event.mouse_y - event.mouse_prev_y
                    v = state["scroll"].get(key, 0.0) - dy
                else:
                    v = state["scroll"].get(key, 0.0) + (d if event.type == 'WHEELDOWNMOUSE' else -d)
                    step = state.get("_scroll_step", {}).get(key) if A2.on() else None
                    if step:                         # A2: the tools scroll by whole rows (the last stop: the end)
                        cur = state["scroll"].get(key, 0.0)
                        stops = sorted({min(k * step, mx_scroll) for k in range(int(mx_scroll // step) + 2)})
                        if event.type == 'WHEELDOWNMOUSE':
                            v = next((t for t in stops if t > cur + 0.5), mx_scroll)
                        else:
                            v = next((t for t in reversed(stops) if t < cur - 0.5), 0.0)
                state["scroll"][key] = max(0.0, min(mx_scroll, v))
                hud.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE':
            if event.value == 'RELEASE':
                own = getattr(self, "_own_lmb", False)
                self._own_lmb = False
                if not own:
                    return {'PASS_THROUGH'}     # pressed out in the view, let go over the panel: Blender's click
                return {'RUNNING_MODAL'}
            if event.value in {'PRESS', 'DOUBLE_CLICK'}:
                self._own_lmb = True
                for hx, hy, hw, hh, act in reversed(lay["hits"]):
                    if hx <= lx <= hx + hw and hy <= ly <= hy + hh:
                        if act[0] == "gap_drag" and event.value == 'PRESS':
                            self.gapdrag = (mx, context.window_manager.modpro_ui.spread_gap)
                            state["gap_dragging"] = True
                            break
                        if act[0] == "gap_drag" and event.value == 'DOUBLE_CLICK':
                            context.window_manager.modpro_ui.spread_gap = 0.0
                            bpy.ops.ed.undo_push(message="Gap")
                            invalidate()
                            break
                        if act[0] == "tab" and event.value == 'PRESS':
                            # a section tab: a click picks it (on release), a drag out of the panel pops it out
                            self.tabdrag = (key, act, lx, ly, event.shift)
                            break
                        if act[0] == "toggle":
                            # a section title: a click opens/closes it, a drag moves it (decided on release)
                            self.secdrag = (key, act[1], ly, False)
                            self._sec_x0 = lx
                            break
                        if act[0] in ("op", "fav"):
                            # a tool or favourite: a click runs it, a drag takes it to the favourites (on release)
                            self.tooldrag = (key, act, lx, ly, False, event.ctrl)
                            break
                        if act[0] == "edge_head":
                            if event.value == 'DOUBLE_CLICK':
                                do_action(context, key, ("edge_dock_back", act[1]), event)
                                invalidate()
                                break
                            self.edgedrag = (key, act[1], lx, ly)
                            break
                        if act[0] == "panel_head" or (act == ("a2_card", "about") and event.value == 'PRESS'):
                            # the header drags the panel; on the fin / wordmark a click (no drag) opens About
                            bx_, by_, bw_, bh_ = lay["rect"]
                            self.paneldrag = (key, lx, ly, bx_, by_ + bh_, False,
                                              act if act[0] != "panel_head" else None)
                            break
                        if act[0] == "float_head":
                            fx, ftop = state["float"].get(act[1], (mx, my))     # window coordinates
                            self.floatdrag = (key, act[1], mx - fx, my - ftop, False)
                            state["lifted"] = act[1]
                            break
                        if act[0] == "hstep" and act[1] >= 0 and event.value == 'PRESS' and A2.on():
                            self.histdrag = (key, act[1], ly, False)     # a click picks it, a drag reorders it
                        res = do_action(context, key, act, event)
                        if res == "drag":
                            self.drag = (key, act)
                            set_slider(context, act, lx)
                            hud.tag_redraw()
                        elif res == "drag_num":
                            ls = live_settings(context.active_object)
                            if ls is not None:
                                _l, data, prop, _k, _it = ls[2][act[1]]
                                self.drag = (key, ("num", act[1], event.mouse_x, getattr(data, prop)))
                                _sdf_hold(True)
                        break
            return {'RUNNING_MODAL'}
        if event.type in {'C', 'V'} and event.value == 'PRESS' and event.ctrl and not event.alt:
            over = next((act for hx, hy, hw, hh, act in reversed(lay["hits"])
                         if hx <= lx <= hx + hw and hy <= ly <= hy + hh), None)
            if over is not None and over[0] in ("hstep", "hdel", "hist_rows", "a2_hist", "heye"):
                if event.type == 'C':                   # History 2: Ctrl+C / Ctrl+V (Shift: linked) over the card
                    run_op(context, key, "modpro.hist_copy_steps", {}, "History")
                else:
                    run_op(context, key, "modpro.hist_paste_steps", {"linked": bool(event.shift)}, "History")
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
        if event.type in {'DEL', 'X'} and event.value == 'PRESS' and not (event.ctrl or event.alt or event.shift):
            for hx, hy, hw, hh, act in reversed(lay["hits"]):
                if hx <= lx <= hx + hw and hy <= ly <= hy + hh:
                    if act[0] in ("hstep", "hdel") and act[1] >= 0:
                        do_action(context, key, ("hdel", act[1]), event)
                        invalidate()
                        hud.tag_redraw()
                        return {'RUNNING_MODAL'}
                    break
        if event.type in KEYS and event.value == 'PRESS':
            i_ = _fav_key_slot(context, event, over_panel=True)        # the same policy as over the view
            if i_ is None:
                return {'PASS_THROUGH'}             # Edit Mode 1/2/3, an empty slot…: the key stays Blender's
            do_action(context, key, ("fav", i_), types.SimpleNamespace(ctrl=False, alt=False, shift=False))
            return {'RUNNING_MODAL'}
        if event.type == 'RIGHTMOUSE' and event.value == 'PRESS':
            top_ = next((act for hx, hy, hw, hh, act in reversed(lay["hits"])
                         if hx <= lx <= hx + hw and hy <= ly <= hy + hh), None)
            if top_ is not None and top_[0] == "fset_load":     # a favorite set: its menu
                _fset_menu(context, key, top_[1])
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
            dr_ = next((act for hx, hy, hw, hh, act in reversed(lay["hits"])
                        if act[0] == "a2_drawer" and hx <= lx <= hx + hw and hy <= ly <= hy + hh), None)
            if dr_ is not None:              # A2 Pivot: right-click a button opens its options
                do_action(context, key, dr_, event)
                invalidate()
                hud.tag_redraw()
                return {'RUNNING_MODAL'}
            for hx, hy, hw, hh, act in reversed(lay["hits"]):
                if hx <= lx <= hx + hw and hy <= ly <= hy + hh:
                    if act[0] in ("fav", "fav_del"):
                        do_action(context, key, ("fav_del", act[1]), event)
                        hud.tag_redraw()
                    elif act[0] in ("hstep", "hdel") and act[1] >= 0:
                        _hist_menu(context, key, act[1])        # a menu (Rename, Bake up to here…), not a delete
                        invalidate()
                        hud.tag_redraw()
                    elif act[0] == "hfilm_play" or (act[0] == "slider" and act[1] == "hfilm"):
                        _call_menu(context, key, "MODPRO_MT_hist_film")     # Play · Export Timelapse
                    break
            return {'RUNNING_MODAL'}
        if event.type == 'MIDDLEMOUSE' and event.value == 'PRESS':
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}


def _hist_preview_hover(context, lay, lx, ly):
    """Shows histpreview for the ("hstep", i) row under the mouse, hides it anywhere else (also off the panel)."""
    try:
        from . import histpreview as HPV
    except Exception:
        return
    step = None
    if lay is not None and not state.get("hist_drag"):
        step = next((act[1] for hx, hy, hw, hh, act in reversed(lay["hits"])
                     if act[0] == "hstep" and act[1] >= 0 and hx <= lx <= hx + hw and hy <= ly <= hy + hh), None)
        if any(act[:2] == ("slider", "hfilm") or act[0] == "hfilm_play" for hx, hy, hw, hh, act in lay["hits"]
               if hx <= lx <= hx + hw and hy <= ly <= hy + hh):
            try:                                # over the timeline: its states are made ahead (one per tick)
                from . import histfilm
                histfilm.prepare(_hist_obj(context))
            except Exception as e:
                _log("timeline", e)
    try:
        if step is not None:
            o = _hist_obj(context)
            if o is not None and o.type == 'MESH':
                HPV.show(o, step)
                return
        if HPV.is_shown():
            HPV.hide()
    except Exception as e:
        _log("hist preview", e)


def _call_menu(context, key, name):
    try:
        area, region = _area_region(context, key)
    except Exception:
        area = region = None
    try:
        if area is not None and region is not None:
            with context.temp_override(area=area, region=region):
                bpy.ops.wm.call_menu(name=name)
        else:
            bpy.ops.wm.call_menu(name=name)
    except (RuntimeError, TypeError) as e:
        toast(f"History: {str(e).splitlines()[-1].replace('Error: ', '')[:60]}")


def _hist_menu(context, key, idx):
    """Right-click a History step: pick it and open its menu (Rename, Duplicate, Turn Off, Bake up to Here, Copy to
    Selected, Delete)."""
    o = _hist_obj(context)
    if o is None or o.type != 'MESH' or not 0 <= idx < len(o.modpro_hist.steps):
        return
    hud.selected_mod.pop(o.name, None)
    o.modpro_hist.active = idx
    try:
        area, region = _area_region(context, key)
    except Exception:
        area = region = None
    try:
        if area is not None and region is not None:
            with context.temp_override(area=area, region=region):
                bpy.ops.wm.call_menu(name="MODPRO_MT_history_step")
        else:
            bpy.ops.wm.call_menu(name="MODPRO_MT_history_step")
    except (RuntimeError, TypeError) as e:
        toast(f"History: {str(e).splitlines()[-1].replace('Error: ', '')[:60]}")


def _hist_drop(context, key, idx, ly):
    """A History step dragged to the place under ly: moved there with Up / Down, one place at a time (it stops at
    a manual topology edit, which keeps its place). The whole drag is ONE undo step."""
    o = _hist_obj(context)
    rows = getattr(A2.P(), "_layout_hist_rows", None) or []
    if o is None or o.type != 'MESH' or not rows:
        return
    h = o.modpro_hist
    order = [i for i, _y, _h in rows]
    tgt = None
    for i, ry, rh in rows:              # rows top to bottom: the first whose middle is under the mouse
        if ly >= ry + rh / 2:
            tgt = i
            break
    if tgt is None:
        tgt = order[-1] + 1
    dest = tgt - 1 if tgt > idx else tgt
    dest = max(0, min(len(h.steps) - 1, dest))
    if dest == idx:
        return
    h.active = idx
    a = 'UP' if dest < idx else 'DOWN'
    area, region = _area_region(context, key)
    moved = 0
    for _k in range(abs(dest - idx)):
        why = _hist_reason(context, o, a)
        if why:
            toast(why)
            break
        try:                                    # undo=False: no undo step per place moved...
            if area is not None:
                with context.temp_override(area=area, region=region):
                    res = bpy.ops.modpro.hist('EXEC_DEFAULT', False, action=a)
            else:
                res = bpy.ops.modpro.hist('EXEC_DEFAULT', False, action=a)
        except (RuntimeError, TypeError) as e:
            toast(f"History: {str(e).splitlines()[-1].replace('Error: ', '')[:60]}")
            break
        if 'CANCELLED' in res:
            break
        moved += 1
    if moved:
        try:                                    # ...one for the whole drag
            bpy.ops.ed.undo_push(message=f"Move History step to {h.active + 1}")
        except RuntimeError:
            pass
        toast(f"Step moved to {h.active + 1}")  # (not when nothing moved: the reason's toast stays)


def _windows_missing():
    """Windows with a 3D view whose panel modal isn't running (a second main window, a new one, one just
    opened…): the panel would show there but take no clicks. Forgets closed windows."""
    try:
        wins = list(bpy.context.window_manager.windows)
    except (AttributeError, ReferenceError):
        return []
    live = {w.as_pointer() for w in wins}
    _running_wins.intersection_update(live)
    return [w for w in wins if w.as_pointer() not in _running_wins
            and any(a.type == 'VIEW_3D' for a in w.screen.areas)]


_start_failed = [0.0]


def ensure_running():
    global _start_pending
    if _start_pending or _retired or time.time() - _start_failed[0] < 2.0 or not _windows_missing():
        return
    _start_pending = True

    def _start():
        global _start_pending
        _start_pending = False
        if _retired:                            # the add-on was disabled / updated meanwhile
            return None
        for win in _windows_missing():          # one modal in every window that has a 3D view
            for area in win.screen.areas:
                if area.type != 'VIEW_3D':
                    continue
                region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                if region is None:
                    continue
                try:
                    with bpy.context.temp_override(window=win, area=area, region=region):
                        bpy.ops.modpro.panel_modal('INVOKE_DEFAULT')
                    break
                except (RuntimeError, AttributeError) as e:
                    _start_failed[0] = time.time()     # (no retry storm: again in a moment)
                    print("Mako panel:", e)
        if _windows_missing():
            _start_failed[0] = time.time()
        return None

    _ticks.add(_start)
    bpy.app.timers.register(_start, first_interval=0.05)


class MODPRO_OT_panel_toggle(bpy.types.Operator):
    """Show or hide the Mako panel in the 3D view (Ctrl Shift Alt Space)"""
    bl_idname = "modpro.panel_toggle"
    bl_label = "Mako Panel"

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        ui.panel_show = not ui.panel_show
        request_sync(close_sidebar=True)
        hud.tag_redraw()
        return {'FINISHED'}


class MODPRO_OT_reset_section_order(bpy.types.Operator):
    """Put the Mako panel's sections back in their original order"""
    bl_idname = "modpro.reset_section_order"
    bl_label = "Reset Section Order"

    def execute(self, context):
        save_section_order([k for k, _v in sorted(SECTIONS.items(), key=lambda kv: kv[1][0])])
        hud.tag_redraw()
        return {'FINISHED'}


class MODPRO_OT_reset_panel_layout(bpy.types.Operator):
    """Put the Mako panel back as it came: docked right, sections in their order, none floating or on an edge"""
    bl_idname = "modpro.reset_panel_layout"
    bl_label = "Reset Panel Layout"

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        save_section_order([k for k, _v in sorted(SECTIONS.items(), key=lambda kv: kv[1][0])])
        state["float"].clear()
        state["edge"].clear()
        state.pop("float_rects", None)
        state["open"] = set()
        state.pop("open_areas", None)
        state["collapsed"] = set()
        state.pop("fold_areas", None)
        state["scroll"].clear()
        state["active"] = ""
        state["min"] = False
        state.pop("min_areas", None)
        state["hist_open"] = True                       # clean panel: favorites, pivot rows, history; no section open
        for k_ in ("a2_drawer", "a2_expand", "a2_more", "a2_hist_open"):    # A2: drawers shut, two rows, More closed
            state.pop(k_, None)
        ui.pivot_bar = True
        ui.tab_rail = True
        ui.panel_show = True
        ui.panel_collapsed = False
        state.setdefault("collapsed_areas", {}).clear()
        ui.panel_fx, ui.panel_fy, ui.panel_fh = -1.0, 0.0, 0.0
        ui.panel_dock = 'RIGHT'
        clear_place_overrides()                         # every viewport's own place too
        save_section_layout()
        request_sync(close_sidebar=True)
        invalidate()
        hud.tag_redraw()
        self.report({'INFO'}, "Mako panel back to its default layout")
        return {'FINISHED'}


class MODPRO_OT_panel_open(bpy.types.Operator):
    """Close this sidebar and go to the Mako panel (turns it on if it was off)"""
    bl_idname = "modpro.panel_open"
    bl_label = "Open Mako Panel"

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        ui.panel_show = True
        ui.focus = ""
        request_sync(close_sidebar=True)
        hud.tag_redraw()
        return {'FINISHED'}


_keymaps = []

# ---- settings that outlive the session --------------------------------------------------------------------------
# The panel's look and place live on the window manager (props.py), which File > New and a restart reset. They are
# kept in Mako's settings store (gxui) and put back on load / start; a change is written a moment after it is made.
PERSIST = ("panel_tone", "panel_darkness", "pivot_bar", "panel_dock", "retopo_density")
_persist_last = [None]
_persist_busy = [False]
PERSIST_ON = [not bpy.app.background]       # (a background Blender, e.g. the tests: off unless asked)


def _persist_snapshot(ui):
    out = {}
    for k in PERSIST:
        try:
            v = getattr(ui, k)
        except AttributeError:
            continue
        out[k] = round(v, 4) if isinstance(v, float) else v
    return out


def persist_restore(*_a):
    """Puts the kept panel settings back on the window manager (start, File > New, File > Open)."""
    if not PERSIST_ON[0]:
        return None
    try:
        from . import gxui as U
        kept = U.get("panel_settings") or {}
        ui = bpy.context.window_manager.modpro_ui
    except Exception:
        return None
    _persist_busy[0] = True
    try:
        for k, v in kept.items():
            if k in PERSIST and getattr(ui, k, None) != v:
                try:
                    setattr(ui, k, v)
                except (TypeError, ValueError, AttributeError):
                    pass
    finally:
        _persist_busy[0] = False
    _persist_last[0] = _persist_snapshot(ui)
    invalidate()
    return None


def _persist_save():
    try:
        from . import gxui as U
        snap = _persist_snapshot(bpy.context.window_manager.modpro_ui)
        U.put("panel_settings", snap)
        _persist_last[0] = snap
    except Exception:
        pass
    return None


def persist_watch(ui):
    """Called while drawing (cheap): a changed setting is saved half a second later (one write per drag)."""
    if _persist_busy[0] or not PERSIST_ON[0]:
        return
    snap = _persist_snapshot(ui)
    if _persist_last[0] is None:
        _persist_last[0] = snap
        return
    if snap != _persist_last[0]:
        _persist_last[0] = snap
        if not bpy.app.timers.is_registered(_persist_save):
            bpy.app.timers.register(_persist_save, first_interval=0.5)


def n_key_on():
    """N toggles the Mako panel only when asked (Panel on N key): by default N is Blender's sidebar. The panel's
    own key is Ctrl+Alt+Shift+Space (modpro.panel_toggle)."""
    try:
        from . import gxui as U
        return bool(U.get("n_toggles_panel", False))
    except Exception:
        return False


class MODPRO_OT_panel_n_key(bpy.types.Operator):
    """N key: Blender's sidebar (default) or the Mako panel. The panel always has Ctrl+Alt+Shift+Space"""
    bl_idname = "modpro.panel_n_key"
    bl_label = "Panel on N Key"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        from . import gxui as U
        on = not n_key_on()
        U.put("n_toggles_panel", on)
        toast("N now shows / hides the Mako panel" if on else "N is Blender's sidebar again · panel: Ctrl Alt Shift Space")
        return {'FINISHED'}


def _palette_from_prefs():
    try:
        from . import themes as TH
        set_palette(TH.panel_palette(TH.saved_theme()))
    except Exception:
        pass
    return None


def register():
    global _draw_handle, _retired, _token, _start_pending, _load_pending, _jump_pending, _focus_clear_pending
    _retired = False                        # enabled again without a reload (same module): events are ours again
    # timers that were pending when it was disabled were removed: their "pending" flags must not stay set, or the
    # panel never starts / loads its images / animates again until File > New (disable + enable, same module)
    _start_pending = _load_pending = _jump_pending = _focus_clear_pending = False
    state["anim_tick_on"] = False
    _token = object()                       # ...but a modal left from before stops (no two panels handling clicks)
    bpy.app.timers.register(_palette_from_prefs, first_interval=0.3)
    bpy.app.timers.register(_check_updated_flag, first_interval=0.8)
    bpy.app.timers.register(load_section_layout, first_interval=0.8)   # after the settings backup is restored (0.5 s)
    bpy.app.timers.register(migrate_names, first_interval=0.4)
    for c in (MODPRO_OT_panel_modal, MODPRO_OT_panel_toggle, MODPRO_OT_panel_open, MODPRO_OT_reset_section_order,
              MODPRO_OT_reset_panel_layout, MODPRO_OT_panel_n_key):
        bpy.utils.register_class(c)
    bpy.app.timers.register(persist_restore, first_interval=0.6)
    _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_callback, (), 'WINDOW', 'POST_PIXEL')
    bpy.app.handlers.load_post.append(_on_load)
    for hl in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        hl.append(_on_depsgraph)
    request_sync(close_sidebar=True)
    preload_icons()
    bpy.app.timers.register(_restore_blender_gizmo, first_interval=0.2)
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is not None:
        km = kc.keymaps.new(name="3D View", space_type='VIEW_3D')
        kmi = km.keymap_items.new("modpro.tool_search", 'SPACE', 'PRESS', ctrl=True, shift=True)
        kmi.properties.mode = 'RUN'
        _keymaps.append((km, kmi))
        kmi = km.keymap_items.new("modpro.panel_toggle", 'SPACE', 'PRESS', ctrl=True, shift=True, alt=True)
        _keymaps.append((km, kmi))


_ID_COLLECTIONS = ("objects", "collections", "meshes", "materials", "node_groups", "images", "textures", "curves",
                   "cameras", "lights", "worlds", "particles", "actions", "texts", "fonts", "lattices", "grease_pencils",
                   "hair_curves", "pointclouds", "volumes", "scenes")


def migrate_names():
    """Files from early releases name their data blocks, modifiers and constraints with an old prefix (matched
    below). They are renamed "Mako …", so everything carries Mako's name and keeps working."""
    n = 0
    for attr in _ID_COLLECTIONS:
        coll = getattr(bpy.data, attr, None)
        if coll is None:
            continue
        for idb in list(coll):
            try:
                if idb.name.startswith("ModPro") and not getattr(idb, "library", None):
                    idb.name = "Mako" + idb.name[6:]
                    n += 1
            except (AttributeError, RuntimeError):
                pass
    for o in bpy.data.objects:
        if getattr(o, "library", None):
            continue
        for m in getattr(o, "modifiers", []):
            if m.name.startswith("ModPro"):
                m.name = "Mako" + m.name[6:]
                n += 1
        for c in getattr(o, "constraints", []):
            if c.name.startswith("ModPro"):
                c.name = "Mako" + c.name[6:]
                n += 1
    if n:
        print(f"Mako: {n} names from an older file renamed to Mako")
    return None


@bpy.app.handlers.persistent
def _on_load(_dummy):
    bpy.app.timers.register(migrate_names, first_interval=0.1)
    global _running, _start_pending
    _running = False
    _running_wins.clear()
    _start_pending = False
    request_sync(close_sidebar=True)
    _tex.clear()
    _layout.clear()
    free_frames()
    invalidate()
    preload_icons()
    bpy.app.timers.register(_restore_blender_gizmo, first_interval=0.2)
    _persist_last[0] = None
    bpy.app.timers.register(persist_restore, first_interval=0.05)


def unregister():
    global _draw_handle, _running, _retired
    _retired = True
    try:                                    # give the navigation gizmo back
        wm = bpy.context.window_manager
        if wm.get("modpro_nav_hidden"):
            for win in wm.windows:
                for area in win.screen.areas:
                    if area.type == 'VIEW_3D':
                        area.spaces.active.show_gizmo_navigate = True
            del wm["modpro_nav_hidden"]
    except (AttributeError, ReferenceError, RuntimeError):
        pass
    for km, kmi in _keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    _keymaps.clear()
    for _t in (_sync_nav, _preload_step, _geo_settle_tick, _anim_tick, _dock_anim_tick, _tip_tick, _toast_end,
               _jump_now, _palette_from_prefs, _check_updated_flag, load_section_layout, migrate_names,
               persist_restore, _restore_blender_gizmo,
               *list(_ticks)):   # timers still pending must not fire after disable (nor after an update)
        try:
            if bpy.app.timers.is_registered(_t):
                bpy.app.timers.unregister(_t)
        except (ValueError, RuntimeError):
            pass
    _ticks.clear()
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for hl in (bpy.app.handlers.depsgraph_update_post, bpy.app.handlers.undo_post, bpy.app.handlers.redo_post):
        if _on_depsgraph in hl:
            hl.remove(_on_depsgraph)
    free_frames()
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None
    _layout.clear()
    _tex.clear()
    _running = False
    _running_wins.clear()
    try:
        from . import font_bold
        font_bold.unload()
    except Exception:
        pass
    _bold_fid[0] = None
    _track_cache.clear()
    _fit_cache.clear()
    for name in [i.name for i in bpy.data.images if i.name.startswith(".MP ")]:
        bpy.data.images.remove(bpy.data.images[name])
    for c in (MODPRO_OT_panel_n_key, MODPRO_OT_reset_section_order, MODPRO_OT_reset_panel_layout,
              MODPRO_OT_panel_open, MODPRO_OT_panel_toggle, MODPRO_OT_panel_modal):
        bpy.utils.unregister_class(c)
    if bpy.app.timers.is_registered(_persist_save):
        bpy.app.timers.unregister(_persist_save)
        _persist_save()
