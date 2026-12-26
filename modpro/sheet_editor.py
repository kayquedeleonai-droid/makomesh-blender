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
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix

from . import sheet as S

active_area = [None]          # pointer of the area the editor covers (the HUD steps aside there)

CYCLE = ['FRONT', 'RIGHT', 'BACK', 'LEFT', 'TOP', 'BOTTOM', 'NONE']
SHORT = {'FRONT': "Front", 'RIGHT': "Right", 'LEFT': "Left", 'BACK': "Back", 'TOP': "Top", 'BOTTOM': "Bottom",
         'NONE': "Unused"}
BAR_COL = (0.72, 0.92, 0.28)
CENTER_COL = (0.35, 0.85, 1.0)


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
                                       bottom=it.bar_bottom, center=it.center))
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

    def auto(self):
        if self.image is None:
            return
        from . import sheet_detect as D
        boxes = D.detect_boxes(D.image_array(self.image))
        if not boxes:
            boxes = [(0, 0, self.iw, self.ih)]
        names = D.guess_views(boxes, self.image.filepath or self.image.name)
        self.boxes = []
        for b, n in zip(boxes, names):
            self.boxes.append(dict(crop=list(S.pad_box(b, self.iw, self.ih)), view=n, flip=False,
                                   top=float(b[3]), bottom=float(b[1]), center=(b[0] + b[2]) / 2.0))
        self.sel = 0 if self.boxes else None
        self.msg = f"Found {len(self.boxes)} drawing{'s' if len(self.boxes) != 1 else ''}"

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
                self.auto()
            elif n == "RESET":
                self.fit()
            elif n in ("APPLY", "CANCEL"):
                return n
            return None
        if k == "CHIP":
            self.sel = h[1]
            self.cycle(h[1], -1 if shift else 1)
            return None
        ix, iy = self.to_image(mx, my)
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
            self.boxes.append(dict(crop=[ix, iy, ix, iy], view=view, flip=False, top=iy, bottom=iy, center=ix))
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

    def key(self, k, shift=False):
        if k in {'RET', 'NUMPAD_ENTER'}:
            return 'APPLY'
        if k == 'ESC':
            return 'CANCEL'
        i = self.target()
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
    hh = blf.dimensions(0, "Hg")[1]
    if center:
        x -= w / 2
    elif right:
        x -= w
    blf.position(0, round(x), round(y - hh * 0.32), 0)
    blf.color(0, *col)
    blf.draw(0, s_)
    gpu.state.blend_set('ALPHA')
    return w


def draw_editor(st):
    from .hud import rrect
    from . import sheet_draw as SD
    s = st.s
    w, h = st.w, st.h
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_test_set('NONE')
    _rect(0, 0, w, h, (0.055, 0.058, 0.064, 0.985))
    tex = SD.texture(st.image)
    x0, y0 = st.to_screen(0, 0)
    x1, y1 = st.to_screen(st.iw, st.ih)
    if tex is not None:
        _image_quad(tex, x0, y0, x1, y1, 0, 0, 1, 1, w, h, opacity=0.32, brightness=-0.15)
        for b in st.boxes:
            c = b['crop']
            bx0, by0 = st.to_screen(c[0], c[1])
            bx1, by1 = st.to_screen(c[2], c[3])
            _image_quad(tex, bx0, by0, bx1, by1, c[0] / st.iw, c[1] / st.ih, c[2] / st.iw, c[3] / st.ih, w, h)
    _line([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], (1, 1, 1, 0.10), 1.0)
    # reference bars of the Front view, faint, across the whole sheet
    ref = next((b for b in st.boxes if b['view'] == 'FRONT'), None)
    if ref is not None:
        for key in ('top', 'bottom'):
            _sx, sy = st.to_screen(0, ref[key])
            _dashed(x0, sy, x1, sy, (*BAR_COL, 0.28), 1.0 * s, 5 * s, 5 * s)
    for i, b in enumerate(st.boxes):
        col = S.VIEW_COLORS.get(b['view'], S.VIEW_COLORS['NONE'])
        c = b['crop']
        bx0, by0 = st.to_screen(c[0], c[1])
        bx1, by1 = st.to_screen(c[2], c[3])
        selected = i == st.sel
        hov = st.hover is not None and len(st.hover) > 1 and st.hover[1] == i
        lw = (2.2 if selected else 1.5) * s
        _line([(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1), (bx0, by0)], (*col, 1.0 if selected or hov else 0.8), lw)
        hs = (4.5 if selected else 3.5) * s
        for cx, cy in ((bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)):
            hot = st.hover is not None and st.hover[0] == "CORNER" and st.hover[1] == i
            rrect(cx - hs, cy - hs, 2 * hs, 2 * hs, 1.5 * s, (*col, 1.0) if hot or selected else (0.92, 0.93, 0.95, 0.9))
        if b['view'] in S.Z_VIEWS:
            for key, lab in (('top', "Top"), ('bottom', "Bottom")):
                _sx, sy = st.to_screen(0, b[key])
                hot = st.hover is not None and st.hover[0] == "BAR" and st.hover[1] == i and st.hover[2] == key
                _line([(bx0 - 10 * s, sy), (bx1 + 10 * s, sy)], (*BAR_COL, 1.0 if hot else 0.85), (2.4 if hot else 1.6) * s)
                tw = _tw(lab, 10 * s)
                rrect(bx0 - 14 * s - tw - 12 * s, sy - 8 * s, tw + 12 * s, 16 * s, 8 * s, (0.10, 0.12, 0.06, 0.92))
                _text(bx0 - 14 * s - tw - 6 * s, sy, lab, 10 * s, (*BAR_COL, 1.0))
        if b['view'] != 'NONE':
            sx, _sy = st.to_screen(b['center'], 0)
            hot = st.hover is not None and st.hover[0] == "CENTER" and st.hover[1] == i
            _dashed(sx, by0, sx, by1, (*CENTER_COL, 1.0 if hot else 0.7), (2.0 if hot else 1.2) * s, 6 * s, 4 * s)
        x, y, cw, ch, lab = st.chip_rect(i)
        hot = st.hover is not None and st.hover[0] == "CHIP" and st.hover[1] == i
        k = 0.42 if hot else 0.30
        rrect(x, y, cw, ch, ch / 2, (col[0] * k, col[1] * k, col[2] * k, 0.96))
        from .sheet_draw import _circle
        _circle(x + 10 * s, y + ch / 2, 3.2 * s, (*col, 1.0))
        _text(x + 18 * s, y + ch / 2, lab, 11 * s, (0.95, 0.96, 0.97, 1.0))
    # toolbar
    tb = st.toolbar()
    _n, tx, ty, tw_, th, title = tb[0]
    rrect(tx, ty, tw_, th, th / 2, (0.10, 0.105, 0.115, 0.96))
    _text(tx + 14 * s, ty + th / 2, title, 12 * s, (0.95, 0.96, 0.97, 1.0))
    for n, bx, by, bw, bh, lab in tb[1:]:
        hot = st.hover == ("BUTTON", n)
        if n == "APPLY":
            colb = (0.40, 0.62, 0.22, 1.0) if not hot else (0.48, 0.72, 0.27, 1.0)
        else:
            colb = (0.20, 0.21, 0.235, 1.0) if not hot else (0.29, 0.30, 0.34, 1.0)
        rrect(bx, by, bw, bh, bh / 2, colb)
        _text(bx + bw / 2, by + bh / 2, lab, 12 * s, (0.95, 0.96, 0.97, 1.0), center=True)
    # footer
    n = len([b for b in st.boxes if b['view'] != 'NONE'])
    res = st.residual()
    good = res < 0.5
    stat = f"{n} view{'s' if n != 1 else ''}"
    rtxt = f"{res:.1f} %"
    hint = "Drag corners · Tab view · F flip · X remove · drag empty = new box · Enter apply · Esc cancel"
    fs = 11 * s
    wstat = _tw(stat, fs)
    wres = _tw(rtxt, fs)
    whint = _tw(hint, fs)
    total = wstat + wres + whint + 72 * s
    fx = (w - total) / 2
    fy = 14 * s
    fh = 28 * s
    rrect(fx, fy, total, fh, fh / 2, (0.10, 0.105, 0.115, 0.96))
    x = fx + 14 * s
    _text(x, fy + fh / 2, stat, fs, (0.95, 0.96, 0.97, 1.0))
    x += wstat + 12 * s
    rc = (0.45, 0.85, 0.45) if good else (0.98, 0.70, 0.25)
    rrect(x, fy + 5 * s, wres + 16 * s, fh - 10 * s, (fh - 10 * s) / 2, (rc[0] * 0.25, rc[1] * 0.25, rc[2] * 0.25, 1.0))
    _text(x + 8 * s, fy + fh / 2, rtxt, fs, (*rc, 1.0))
    x += wres + 16 * s + 14 * s
    _text(x, fy + fh / 2, hint, fs, (0.62, 0.64, 0.68, 1.0))
    if st.msg:
        _text(w / 2, fy + fh + 14 * s, st.msg, fs, (0.75, 0.77, 0.80, 1.0), center=True)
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
        self.state = EditorState(sh, region.width, region.height, ui_scale())
        self._area_ptr = context.area.as_pointer()
        self._region_ptr = region.as_pointer()
        self._region = region
        self._h = bpy.types.SpaceView3D.draw_handler_add(_draw_cb, (self,), 'WINDOW', 'POST_PIXEL')
        active_area[0] = self._area_ptr
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set("Model Sheet: drag corners · Tab view · F flip · X remove · "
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
            res = 'CANCEL'
        elif v == 'PRESS':
            res = st.key(t, event.shift)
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
