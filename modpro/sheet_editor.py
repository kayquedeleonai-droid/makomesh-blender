# Mako Mesh — Sheet Rig: the split editor overlay
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Mako Sheet Rig: the split editor, a full-viewport 2D overlay over the 3D view.

Shows the sheet dimmed, every detected drawing in a coloured box with its view chip, the Top/Bottom bars that line
the views up (shared Z across Front / Side / Back) and the Center guide (the mirror axis).

Mouse: drag a corner = resize · drag inside a box = move · drag on the sheet = new box · drag a bar / the centre
line = move it · click a chip = next view (Shift: previous) · wheel = zoom · MMB drag = pan.
Keys: Tab = next view for the box under the mouse (or the selected one) · F = flip · X / Delete = remove box ·
A = auto-detect again · Enter = apply · Esc = cancel.
"""

import math

import bpy
import blf
import time
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix

from . import sheet as S

active_area = [None]          # pointer of the area the editor covers (the HUD steps aside there)

CYCLE = ['FRONT', 'RIGHT', 'BACK', 'LEFT', 'TOP', 'BOTTOM', 'NONE']
SHORT = {'FRONT': "Front", 'RIGHT': "Right", 'LEFT': "Left", 'BACK': "Back", 'TOP': "Top", 'BOTTOM': "Bottom",
         'NONE': "Unused"}


class EditorState:
    """Everything the editor does, without Blender events (so it can be tested)."""

    def __init__(self, sheet, w, h, s=1.0):
        self.sheet = sheet
        self.image = sheet.image
        self.w, self.h, self.s = w, h, s
        self.boxes = []
        self.sel = None
        self.hover = None
        self.drag = None
        self.msg = ""
        self.undo_stack, self.redo_stack = [], []
        self._esc_t = 0.0
        if self.image is None and len(sheet.views):
            self.image = S.view_image(sheet, sheet.views[0])
        # several images (separate photos, converted references): edit the views of this image, keep the others
        mine = [it for it in sheet.views if S.view_image(sheet, it) is self.image]
        self.others = [dict(view=it.view, image=it.image, crop=list(it.crop), flip=it.flip, top=it.bar_top,
                            bottom=it.bar_bottom, center=it.center, depth=it.depth, scale=it.scale,
                            pivot=list(it.pivot), offset=list(it.offset), show=it.show)
                       for it in sheet.views if S.view_image(sheet, it) is not self.image]
        if mine:
            for it in mine:
                self.boxes.append(dict(crop=list(it.crop), view=it.view, flip=it.flip, top=it.bar_top,
                                       bottom=it.bar_bottom, center=it.center, manual=True))
        elif not self.others:
            self.auto()
        self.fit()

    # -- layout ---------------------------------------------------------------
    @property
    def iw(self):
        return max(self.image.size[0], 1) if self.image is not None else 1

    @property
    def ih(self):
        return max(self.image.size[1], 1) if self.image is not None else 1

    def fit(self):
        s = self.s
        top, bottom, side = 64 * s, 56 * s, 32 * s
        aw, ah = max(self.w - 2 * side, 10), max(self.h - top - bottom, 10)
        self.zoom = min(aw / self.iw, ah / self.ih)
        self.ox = (self.w - self.iw * self.zoom) / 2
        self.oy = bottom + (ah - self.ih * self.zoom) / 2

    def to_screen(self, x, y):
        return self.ox + x * self.zoom, self.oy + y * self.zoom

    def to_image(self, sx, sy):
        return (sx - self.ox) / self.zoom, (sy - self.oy) / self.zoom

    # -- undo inside the editor (Ctrl+Z / Ctrl+Shift+Z) ---------------------------
    def _snap(self):
        import copy
        return (copy.deepcopy(self.boxes), self.sel)

    def push(self):
        """Remember the boxes before a change (a drag, a new box, Tab, F, X, Auto)."""
        self.undo_stack.append(self._snap())
        del self.undo_stack[:-64]
        self.redo_stack.clear()

    def undo(self):
        if not self.undo_stack:
            self.msg = "Nothing to undo"
            return False
        self.redo_stack.append(self._snap())
        self.boxes, self.sel = self.undo_stack.pop()
        self.hover = None
        self.msg = "Undone"
        return True

    def redo(self):
        if not self.redo_stack:
            self.msg = "Nothing to redo"
            return False
        self.undo_stack.append(self._snap())
        self.boxes, self.sel = self.redo_stack.pop()
        self.hover = None
        self.msg = "Redone"
        return True

    @property
    def dirty(self):
        return bool(self.undo_stack)

    def cancel_current(self):
        """Right-click: drops only what is being done now (the drag in progress goes back), never the session."""
        if self.drag is not None:
            kind = self.drag.get('kind')
            self.drag = None
            if kind != 'PAN' and self.undo_stack:
                self.boxes, self.sel = self.undo_stack.pop()
            self.msg = "Canceled that change"
            return True
        return False

    def auto(self):
        """Finds the drawings. Boxes the user drew or adjusted stay as they are: only drawings none of them
        covers are added."""
        if self.image is None:
            return
        from . import sheet_detect as D
        boxes = D.detect_boxes(D.image_array(self.image))
        if not boxes:
            boxes = [(0, 0, self.iw, self.ih)]
        names = D.guess_views(boxes, self.image.filepath or self.image.name)
        keep = [b for b in self.boxes if b.get('manual')]

        def overlaps(c, k):
            ix = max(0.0, min(c[2], k[2]) - max(c[0], k[0]))
            iy = max(0.0, min(c[3], k[3]) - max(c[1], k[1]))
            a = max((c[2] - c[0]) * (c[3] - c[1]), 1e-6)
            return ix * iy / a > 0.3
        found = []
        for b, n in zip(boxes, names):
            crop = list(S.pad_box(b, self.iw, self.ih))
            if any(overlaps(crop, k['crop']) for k in keep):
                continue
            used = {k['view'] for k in keep + found}
            found.append(dict(crop=crop, view=n if n not in used or n == 'NONE' else
                              next((v for v in CYCLE if v not in used), 'NONE'), flip=False,
                              top=float(b[3]), bottom=float(b[1]), center=(b[0] + b[2]) / 2.0))
        self.boxes = keep + found
        self.sel = 0 if self.boxes else None
        self.msg = (f"Found {len(found)} drawing{'s' if len(found) != 1 else ''}"
                    + (f" · kept your {len(keep)} box{'es' if len(keep) != 1 else ''}" if keep else ""))

    def residual(self):
        sol, res = S.lsq_bars([(b['view'], b['top'], b['bottom']) for b in self.boxes])
        return res

    def toolbar(self):
        """[(name, x, y, w, h, label)] of the toolbar buttons (top centre)."""
        s = self.s
        h = 28 * s
        labels = [("AUTO", "Auto"), ("RESET", "Reset"), ("CANCEL", "Cancel"), ("APPLY", "Apply")]
        blf.size(0, 12 * s)
        title_w = blf.dimensions(0, "Model Sheet")[0] + 28 * s
        ws = [blf.dimensions(0, l)[0] + 26 * s for _n, l in labels]
        total = title_w + sum(ws) + 6 * s * len(ws) + 8 * s
        x = (self.w - total) / 2
        y = self.h - 16 * s - h
        out = [("TITLE", x, y, total, h, "Model Sheet")]
        bx = x + title_w
        for (n, l), w in zip(labels, ws):
            out.append((n, bx, y + 3 * s, w, h - 6 * s, l))
            bx += w + 6 * s
        return out

    def chip_rect(self, i):
        b = self.boxes[i]
        s = self.s
        x0, y0 = self.to_screen(b['crop'][0], b['crop'][3])
        blf.size(0, 11 * s)
        lab = SHORT[b['view']] + ("  ⇋" if b['flip'] else "")
        w = blf.dimensions(0, lab)[0] + 26 * s
        return x0, y0 + 5 * s, w, 20 * s, lab

    # -- hit testing ----------------------------------------------------------
    def hit(self, mx, my):
        s = self.s
        for n, x, y, w, h, _l in self.toolbar()[1:]:
            if x <= mx <= x + w and y <= my <= y + h:
                return ("BUTTON", n)
        for i in range(len(self.boxes)):
            x, y, w, h, _l = self.chip_rect(i)
            if x <= mx <= x + w and y <= my <= y + h:
                return ("CHIP", i)
        r = 8 * s
        order = ([self.sel] if self.sel is not None else []) + [i for i in range(len(self.boxes)) if i != self.sel]
        for i in order:
            c = self.boxes[i]['crop']
            for ci, (cx, cy) in enumerate(((c[0], c[1]), (c[2], c[1]), (c[2], c[3]), (c[0], c[3]))):
                sx, sy = self.to_screen(cx, cy)
                if abs(mx - sx) <= r and abs(my - sy) <= r:
                    return ("CORNER", i, ci)
        for i in order:
            b = self.boxes[i]
            c = b['crop']
            x0, y0 = self.to_screen(c[0], c[1])
            x1, y1 = self.to_screen(c[2], c[3])
            if b['view'] in S.Z_VIEWS:
                for key in ('top', 'bottom'):
                    _sx, sy = self.to_screen(0, b[key])
                    if x0 - 14 * s <= mx <= x1 + 14 * s and abs(my - sy) <= 5 * s:
                        return ("BAR", i, key)
            if b['view'] != 'NONE':
                sx, _sy = self.to_screen(b['center'], 0)
                if abs(mx - sx) <= 5 * s and y0 <= my <= y1:
                    return ("CENTER", i)
            if x0 <= mx <= x1 and y0 <= my <= y1:
                return ("BOX", i)
        ix, iy = self.to_image(mx, my)
        if 0 <= ix <= self.iw and 0 <= iy <= self.ih:
            return ("SHEET",)
        return None

    # -- events -----------------------------------------------------------------
    def move(self, mx, my):
        d = self.drag
        if d is None:
            self.hover = self.hit(mx, my)
            return
        if d['kind'] == 'PAN':
            self.ox = d['ox'] + (mx - d['mx'])
            self.oy = d['oy'] + (my - d['my'])
            return
        ix, iy = self.to_image(mx, my)
        ix = min(max(ix, 0.0), float(self.iw))
        iy = min(max(iy, 0.0), float(self.ih))
        if d['kind'] == 'NEW':
            x0, y0 = d['start']
            self.boxes[d['i']]['crop'] = [min(x0, ix), min(y0, iy), max(x0, ix), max(y0, iy)]
            b = self.boxes[d['i']]
            b['bottom'], b['top'] = b['crop'][1], b['crop'][3]
            b['center'] = (b['crop'][0] + b['crop'][2]) / 2
            return
        b = self.boxes[d['i']]
        if d['kind'] == 'CORNER':
            c = b['crop']
            ci = d['corner']
            if ci in (0, 3):
                c[0] = min(ix, c[2] - 2)
            else:
                c[2] = max(ix, c[0] + 2)
            if ci in (0, 1):
                c[1] = min(iy, c[3] - 2)
            else:
                c[3] = max(iy, c[1] + 2)
        elif d['kind'] == 'BOX':
            dx, dy = ix - d['start'][0], iy - d['start'][1]
            c0 = d['crop0']
            w, h = c0[2] - c0[0], c0[3] - c0[1]
            nx = min(max(c0[0] + dx, 0.0), self.iw - w)
            ny = min(max(c0[1] + dy, 0.0), self.ih - h)
            ddx, ddy = nx - c0[0], ny - c0[1]
            b['crop'] = [nx, ny, nx + w, ny + h]
            b['top'], b['bottom'] = d['top0'] + ddy, d['bottom0'] + ddy
            b['center'] = d['center0'] + ddx
        elif d['kind'] == 'BAR':
            if d['key'] == 'top':
                b['top'] = max(iy, b['bottom'] + 1)
            else:
                b['bottom'] = min(iy, b['top'] - 1)
        elif d['kind'] == 'CENTER':
            b['center'] = min(max(ix, b['crop'][0]), b['crop'][2])

    def press(self, mx, my, shift=False):
        """Left press. Returns 'APPLY' / 'CANCEL' / None."""
        h = self.hit(mx, my)
        if h is None:
            return None
        k = h[0]
        if k == "BUTTON":
            n = h[1]
            if n == "AUTO":
                self.push()
                self.auto()
            elif n == "RESET":
                self.fit()
            elif n in ("APPLY", "CANCEL"):
                return n
            return None
        if k == "CHIP":
            self.push()
            self.sel = h[1]
            self.cycle(h[1], -1 if shift else 1)
            return None
        ix, iy = self.to_image(mx, my)
        if k in ("CORNER", "BOX", "BAR", "CENTER", "SHEET"):
            self.push()
            if k != "SHEET":
                self.boxes[h[1]]['manual'] = True
        if k == "CORNER":
            self.sel = h[1]
            self.drag = dict(kind='CORNER', i=h[1], corner=h[2])
        elif k == "BOX":
            self.sel = h[1]
            b = self.boxes[h[1]]
            self.drag = dict(kind='BOX', i=h[1], start=(ix, iy), crop0=list(b['crop']), top0=b['top'],
                             bottom0=b['bottom'], center0=b['center'])
        elif k == "BAR":
            self.sel = h[1]
            self.drag = dict(kind='BAR', i=h[1], key=h[2])
        elif k == "CENTER":
            self.sel = h[1]
            self.drag = dict(kind='CENTER', i=h[1])
        elif k == "SHEET":
            used = {b['view'] for b in self.boxes}
            view = next((v for v in CYCLE if v not in used), 'NONE')
            self.boxes.append(dict(crop=[ix, iy, ix, iy], view=view, flip=False, top=iy, bottom=iy, center=ix,
                                   manual=True))
            self.sel = len(self.boxes) - 1
            self.drag = dict(kind='NEW', i=self.sel, start=(ix, iy))
        return None

    def release(self, mx, my):
        d = self.drag
        self.drag = None
        if d is not None and d['kind'] == 'NEW':
            c = self.boxes[d['i']]['crop']
            if (c[2] - c[0]) * self.zoom < 6 or (c[3] - c[1]) * self.zoom < 6:
                del self.boxes[d['i']]              # a click, not a box
                self.sel = None
                if self.undo_stack:
                    self.undo_stack.pop()           # (nothing changed: nothing to undo)
        self.hover = self.hit(mx, my)

    def pan_start(self, mx, my):
        self.drag = dict(kind='PAN', mx=mx, my=my, ox=self.ox, oy=self.oy)

    def wheel(self, mx, my, direction):
        f = 1.15 if direction > 0 else 1 / 1.15
        ix, iy = self.to_image(mx, my)
        self.zoom *= f
        self.ox = mx - ix * self.zoom
        self.oy = my - iy * self.zoom

    def target(self):
        h = self.hover
        if h is not None and h[0] in ("BOX", "CHIP", "CORNER", "BAR", "CENTER"):
            return h[1]
        return self.sel

    def cycle(self, i, step=1):
        b = self.boxes[i]
        b['view'] = CYCLE[(CYCLE.index(b['view']) + step) % len(CYCLE)]

    def key(self, k, shift=False, ctrl=False, alt=False):
        """A key press. Returns 'APPLY', 'CANCEL', 'PASS' (not the editor's: Blender gets it) or None."""
        if ctrl and k == 'Z':
            self.redo() if shift else self.undo()
            return None
        if ctrl and k == 'Y':
            self.redo()
            return None
        if ctrl or alt:
            return 'PASS'                           # Ctrl+S and the like: Blender's
        if k in {'RET', 'NUMPAD_ENTER'}:
            return 'APPLY'
        if k == 'ESC':
            if self.drag is not None:
                self.cancel_current()
                return None
            if self.dirty and time.time() - self._esc_t > 2.5:
                self._esc_t = time.time()           # work would be lost: one more Esc to be sure
                self.msg = "Esc again to discard your changes · Enter applies · Ctrl+Z undoes"
                return None
            return 'CANCEL'
        i = self.target()
        if k in {'TAB', 'F', 'X', 'DEL', 'A'} and (i is not None or k == 'A'):
            self.push()
        if k == 'TAB' and i is not None:
            self.cycle(i, -1 if shift else 1)
        elif k == 'F' and i is not None:
            self.boxes[i]['flip'] = not self.boxes[i]['flip']
        elif k in {'X', 'DEL'} and i is not None:
            del self.boxes[i]
            self.sel = None
            self.hover = None
        elif k == 'A':
            self.auto()
        elif k == 'HOME':
            self.fit()
        return None

    def apply(self, context=None):
        sh = self.sheet
        old = {it.view: (it.depth,) for it in sh.views}
        sh.views.clear()
        for o in getattr(self, "others", []):           # views from other images: back exactly as they were
            it = sh.views.add()
            it.view, it.image, it.crop, it.flip = o['view'], o['image'], o['crop'], o['flip']
            it.bar_top, it.bar_bottom, it.center, it.depth = o['top'], o['bottom'], o['center'], o['depth']
            it.scale, it.pivot, it.offset, it.show = o['scale'], o['pivot'], o['offset'], o['show']
        for b in self.boxes:
            it = sh.views.add()
            if self.image is not None and self.image is not sh.image:
                it.image = self.image
            it.view = b['view']
            it.crop = b['crop']
            it.flip = b['flip']
            it.bar_top, it.bar_bottom, it.center = b['top'], b['bottom'], b['center']
            if b['view'] in old:
                it.depth = old[b['view']][0]
        if not sh.scaled:
            sh.px_size = 0.0
        S.solve_alignment(sh)
        sh.edits += 1
        return sh.residual


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _rect(x, y, w, h, col):
    sh = gpu.shader.from_builtin('UNIFORM_COLOR')
    b = batch_for_shader(sh, 'TRIS', {"pos": [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]},
                         indices=((0, 1, 2), (0, 2, 3)))
    sh.bind()
    sh.uniform_float("color", col)
    b.draw(sh)


def _line(pts, col, width=1.0):
    """Antialiased polyline of thin quads (each segment its own feathered quad)."""
    from .hud import _fill_aa
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy)
        if ln < 1e-6:
            continue
        nx, ny = -dy / ln * width / 2, dx / ln * width / 2
        _fill_aa([(x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny), (x0 + nx, y0 + ny)], col)


def _dashed(x0, y0, x1, y1, col, width=1.0, dash=6.0, gap=4.0):
    ln = math.hypot(x1 - x0, y1 - y0)
    if ln < 1e-6:
        return
    ux, uy = (x1 - x0) / ln, (y1 - y0) / ln
    t = 0.0
    while t < ln:
        e = min(t + dash, ln)
        _line([(x0 + ux * t, y0 + uy * t), (x0 + ux * e, y0 + uy * e)], col, width)
        t = e + gap


def _image_quad(tex, x0, y0, x1, y1, u0, v0, u1, v1, w, h, opacity=1.0, brightness=0.0):
    from . import sheet_draw as SD
    sd = SD.shader()
    vp = Matrix(((2 / w, 0, 0, -1), (0, 2 / h, 0, -1), (0, 0, 1, 0), (0, 0, 0, 1)))
    pts = [(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)]
    uvs = [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]
    gpu.state.blend_set('ALPHA')
    if sd:
        b = batch_for_shader(sd, 'TRIS', {"pos": pts, "texCoord": uvs}, indices=((0, 1, 2), (0, 2, 3)))
        sd.bind()
        sd.uniform_float("viewProjectionMatrix", vp)
        sd.uniform_float("opacity", opacity)
        sd.uniform_float("brightness", brightness)
        sd.uniform_float("contrast", 0.0)
        sd.uniform_float("invert", 0.0)
        sd.uniform_float("farPlane", 0.0)
        sd.uniform_sampler("image", tex)
        b.draw(sd)


def _text(x, y, s_, size, col, center=False, right=False):
    blf.size(0, size)
    w = blf.dimensions(0, s_)[0]
    if center:
        x -= w / 2
    elif right:
        x -= w
    blf.position(0, round(x), round(y - size * 0.36), 0)
    blf.color(0, *col)
    blf.draw(0, s_)
    gpu.state.blend_set('ALPHA')
    return w


def gaps(st):
    """Per Front / Back / Right / Left view: how far its Top and Bottom bars sit from the reference view's, in %
    of the reference's height, and the scale the alignment gives it. {index: (top %, bottom %, scale)}; the
    reference itself is (0, 0, 1). (The solver's residual is always 0 with two bars a view: two guides, two
    unknowns per view - these numbers are what it corrects.)"""
    zs = [i for i, b in enumerate(st.boxes) if b['view'] in S.Z_VIEWS and b['top'] - b['bottom'] > 1e-6]
    if not zs:
        return {}
    ref = next((i for i in zs if st.boxes[i]['view'] == 'FRONT'), zs[0])
    rb = st.boxes[ref]
    H = max(rb['top'] - rb['bottom'], 1e-6)
    out = {}
    for i in zs:
        b = st.boxes[i]
        out[i] = ((b['top'] - rb['top']) / H * 100.0, (b['bottom'] - rb['bottom']) / H * 100.0,
                  (b['top'] - b['bottom']) / H if i != ref else 1.0)
    return out, ref


def draw_editor(st):
    """The split editor on the panel's parts (A2 tokens): neutral view chips with their letter, brand bars and
    a brand Apply, per-view gaps by each Top / Bottom bar, a readable status line."""
    from .hud import rrect
    from . import sheet_draw as SD
    A2 = SD._tok()
    col, hx = A2.col, A2.hx
    s = st.s
    S_ = lambda v: int(round(v * s))
    w, h = st.w, st.h
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    _rect(0, 0, w, h, (*col("panel")[:3], 0.985))
    tex = SD.texture(st.image)
    x0, y0 = st.to_screen(0, 0)
    x1, y1 = st.to_screen(st.iw, st.ih)
    if tex is not None:
        _image_quad(tex, x0, y0, x1, y1, 0, 0, 1, 1, w, h, opacity=0.30, brightness=-0.15)
        for b in st.boxes:
            c = b['crop']
            bx0, by0 = st.to_screen(c[0], c[1])
            bx1, by1 = st.to_screen(c[2], c[3])
            _image_quad(tex, bx0, by0, bx1, by1, c[0] / st.iw, c[1] / st.ih, c[2] / st.iw, c[3] / st.ih, w, h)
    _line([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], (*col("border")[:3], 1.0), 1.0)
    brand, brand2 = hx(A2.BRAND), hx(A2.BRAND2)
    fs, fm = S_(A2.FS_SM), S_(A2.FS_MD)
    g = gaps(st)
    gmap, ref_i = g if g else ({}, None)
    ref = st.boxes[ref_i] if ref_i is not None else None
    if ref is not None:                                   # the reference bars, faint, across the whole sheet
        for key in ('top', 'bottom'):
            _sx, sy = st.to_screen(0, ref[key])
            _dashed(x0, sy, x1, sy, (*brand2[:3], 0.35), 1.0 * s, 5 * s, 5 * s)
    for i, b in enumerate(st.boxes):
        c = b['crop']
        bx0, by0 = st.to_screen(c[0], c[1])
        bx1, by1 = st.to_screen(c[2], c[3])
        selected = i == st.sel
        hov = st.hover is not None and len(st.hover) > 1 and st.hover[1] == i
        oc = brand if selected else ((*col("txt")[:3], 0.9) if hov else (*col("label")[:3], 0.75))
        _line([(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1), (bx0, by0)], oc, (2.0 if selected else 1.25) * s)
        hs = S_(4 if selected else 3)
        for cx, cy in ((bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)):
            hot = st.hover is not None and st.hover[0] == "CORNER" and st.hover[1] == i
            rrect(round(cx) - hs, round(cy) - hs, 2 * hs, 2 * hs, S_(2), brand if hot or selected else col("txt"))
        if b['view'] in S.Z_VIEWS:
            gp = gmap.get(i)
            for key, lab, k_ in (('top', "Top", 0), ('bottom', "Bottom", 1)):
                _sx, sy = st.to_screen(0, b[key])
                sy = round(sy)
                hot = st.hover is not None and st.hover[0] == "BAR" and st.hover[1] == i and st.hover[2] == key
                _line([(bx0 - S_(10), sy), (bx1 + S_(10), sy)], (*brand2[:3], 1.0 if hot else 0.9),
                      (2.4 if hot else 1.6) * s)
                if gp is None or i == ref_i:
                    txt = lab + (" · ref" if i == ref_i else "")
                else:
                    txt = f"{lab}  {gp[k_]:+.1f} %"      # how far from the reference's bar (the solve fixes it)
                warn = False
                tw = _tw(txt, fs)
                pw, ph = int(tw) + S_(14), S_(18)
                lx = round(bx0 - S_(14) - pw)
                if lx < S_(4):                            # no room on the left: by the bar's right end
                    lx = round(bx1 + S_(14))
                A2._card(lx, sy - ph // 2, pw, ph, S_(A2.R_SM) + 2, col("pop", 0.96), col("hover_line") if hot else col("border"))
                _text(lx + S_(7), sy, txt, fs, col("txt") if not warn else hx(A2.G["warn"]))
        if b['view'] != 'NONE':
            sx, _sy = st.to_screen(b['center'], 0)
            hot = st.hover is not None and st.hover[0] == "CENTER" and st.hover[1] == i
            _dashed(round(sx) + 0.5, by0, round(sx) + 0.5, by1, (*col("txt")[:3], 0.9 if hot else 0.45),
                    (1.6 if hot else 1.0) * s, 6 * s, 4 * s)
        x, y, cw, ch, lab = st.chip_rect(i)
        hot = st.hover is not None and st.hover[0] == "CHIP" and st.hover[1] == i
        x, y = round(x), round(y)
        if selected:
            A2._sel_card(x, y, cw, ch, S_(A2.R_MD), col("pop"))
        else:
            A2._card(x, y, cw, ch, S_(A2.R_MD), col("hover") if hot else col("pop", 0.96),
                     col("hover_line") if hot else col("border"))
        lw = ch - S_(6)
        A2._card(x + S_(3), y + S_(3), lw, lw, S_(A2.R_SM), col("btn"), col("border"))
        from .sheet_draw import VIEW_LETTER
        _text(x + S_(3) + lw / 2, y + ch / 2, VIEW_LETTER.get(b['view'], "?"), fs, col("txt"), center=True)
        _text(x + S_(3) + lw + S_(6), y + ch / 2, lab, fm, col("txt"))
    # toolbar
    tb = st.toolbar()
    _n, tx, ty, tw_, th, title = tb[0]
    tx, ty = round(tx), round(ty)
    A2._card(tx, ty, round(tw_), round(th), S_(A2.R_LG), col("pop", 0.97), col("border"))
    _text(tx + S_(14), ty + th / 2, title, fm, col("txt"))
    for n, bx, by, bw, bh, lab in tb[1:]:
        hot = st.hover == ("BUTTON", n)
        bx, by, bw, bh = round(bx), round(by), round(bw), round(bh)
        if n == "APPLY":                                  # the primary: brand blue
            f = brand if not hot else A2.P()._mix(brand, (1, 1, 1, 1), 0.88)
            rrect(bx, by, bw, bh, S_(A2.R_MD), f)
            _text(bx + bw / 2, by + bh / 2, lab, fm, (1, 1, 1, 1), center=True)
        else:
            A2._card(bx, by, bw, bh, S_(A2.R_MD), col("hover") if hot else col("btn"),
                     col("hover_line") if hot else col("border"))
            _text(bx + bw / 2, by + bh / 2, lab, fm, col("txt") if hot else col("label"), center=True)
    # status line
    n = len([b for b in st.boxes if b['view'] != 'NONE'])
    res = st.residual()
    stat = f"{n} view{'s' if n != 1 else ''}"
    if res < 0.5:
        rtxt, rc = "Lined up exactly", hx("3ecf8e")
    else:
        rtxt, rc = f"Off by {res:.1f} %", hx(A2.G["warn"])
    scl = [f"{SHORT[st.boxes[i]['view']]} {gp[2] * 100:.0f} %" for i, gp in gmap.items() if i != ref_i]
    hint = "Drag corners · Tab view · F flip · X remove · drag on the sheet: new box · Enter apply · Esc cancel"
    parts = [stat, rtxt] + (["scaled " + ", ".join(scl)] if scl else [])
    wstat = sum(_tw(p_, fm) for p_ in parts) + S_(20) * len(parts)
    whint = _tw(hint, fs)
    total = int(wstat + whint + S_(28))
    fh = S_(30)
    fx, fy = round((w - total) / 2), S_(14)
    A2._card(fx, fy, total, fh, S_(A2.R_LG), col("pop", 0.97), col("border"))
    x = fx + S_(14)
    for j, p_ in enumerate(parts):
        if j == 1:
            rrect(x, fy + fh // 2 - S_(3), S_(6), S_(6), S_(3), rc)
            x += S_(10)
        _text(x, fy + fh / 2, p_, fm, col("txt") if j != 1 else rc)
        x += _tw(p_, fm) + S_(20) - (S_(10) if j == 1 else 0)
    _text(x, fy + fh / 2, hint, fs, col("label"))
    if st.msg:
        _text(w / 2, fy + fh + S_(14), st.msg, fm, col("label"), center=True)
    gpu.state.blend_set('NONE')


def _tw(s_, size):
    blf.size(0, size)
    return blf.dimensions(0, s_)[0]


# ---------------------------------------------------------------------------
# Operator
# ---------------------------------------------------------------------------

def _draw_cb(op):
    try:
        ctx = bpy.context
        if ctx.area is None or ctx.area.as_pointer() != op._area_ptr or ctx.region.as_pointer() != op._region_ptr:
            return
        st = op.state
        st.w, st.h = ctx.region.width, ctx.region.height
        draw_editor(st)
    except Exception as e:
        print("Mako Sheet editor:", e)


class MODPRO_OT_sheet_edit(bpy.types.Operator):
    """Split the model sheet into views: drawings found automatically, drag corners, pick the view of each box, line
    them up with the Top/Bottom bars. Enter applies, Esc cancels (Ctrl+')"""
    bl_idname = "modpro.sheet_edit"
    bl_label = "Edit Sheet"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        sh = S.sheet_of(context.scene)
        return context.area is not None and context.area.type == 'VIEW_3D' and sh is not None and sh.image is not None

    def invoke(self, context, event):
        region = context.region
        if region is None or region.type != 'WINDOW':
            region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if region is None:
            return {'CANCELLED'}
        sh = S.sheet_of(context.scene)
        from .sheet_draw import ui_scale
        try:                                     # one layer at a time: the panel's drawers / cards close
            from . import panel as _P
            _P.close_overlays()
        except Exception:
            pass
        self.state = EditorState(sh, region.width, region.height, ui_scale())
        self._area_ptr = context.area.as_pointer()
        self._region_ptr = region.as_pointer()
        self._region = region
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_cb, (self,), 'WINDOW', 'POST_PIXEL')
        active_area[0] = self._area_ptr
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Model Sheet: drag corners · Tab view · F flip · X remove · Ctrl+Z undo · "
                                          "Wheel zoom · MMB pan · Enter apply · Esc cancel")
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _end(self, context):
        try:
            bpy.types.SpaceView3D.draw_handler_remove(self._h, 'WINDOW')
        except (ValueError, RuntimeError):
            pass
        active_area[0] = None
        context.workspace.status_text_set(None)
        if context.area is not None:
            context.area.tag_redraw()
        S._redraw()

    def modal(self, context, event):
        st = self.state
        r = self._region
        mx, my = event.mouse_x - r.x, event.mouse_y - r.y
        st.w, st.h = r.width, r.height
        res = None
        t, v = event.type, event.value
        if st.drag is None and not (0 <= mx < r.width and 0 <= my < r.height) and t in {
                'MOUSEMOVE', 'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE',
                'TRACKPADPAN', 'TRACKPADZOOM'}:
            return {'PASS_THROUGH'}          # another editor / view: the split stays as it is, Blender gets the click
        if t == 'MOUSEMOVE':
            st.move(mx, my)
        elif t == 'LEFTMOUSE' and v == 'PRESS':
            res = st.press(mx, my, event.shift)
        elif t == 'LEFTMOUSE' and v == 'RELEASE':
            st.release(mx, my)
        elif t == 'MIDDLEMOUSE' and v == 'PRESS':
            st.pan_start(mx, my)
        elif t == 'MIDDLEMOUSE' and v == 'RELEASE':
            st.drag = None
        elif t in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            st.wheel(mx, my, 1 if t == 'WHEELUPMOUSE' else -1)
        elif t == 'RIGHTMOUSE' and v == 'PRESS':
            st.cancel_current()                      # only the change in progress, never the whole session
        elif v == 'PRESS':
            res = st.key(t, event.shift, event.ctrl or event.oskey, event.alt)
            if res == 'PASS':
                return {'PASS_THROUGH'}
        if context.area is not None:
            context.area.tag_redraw()
        if res == 'APPLY':
            n = st.apply(context)
            self._end(context)
            self.report({'INFO'}, f"Model Sheet: {len(st.boxes)} views · residual {n:.1f} %")
            return {'FINISHED'}
        if res == 'CANCEL':
            self._end(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


classes = (MODPRO_OT_sheet_edit,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    active_area[0] = None
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
