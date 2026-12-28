"""Sculpt brush icon concepts: every icon is a cross-section of the surface showing what the brush does to it.
Style A: line (like the rest of Mako's icons). Style B: duotone (the material under the surface is filled).
Writes 128 px PNGs and a preview sheet."""
import os as _os
_ROOT = _os.environ.get("MAKO_ROOT", _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..")))   # the folder with modpro/
import math, os, sys
import cairocffi as cairo

OR = (0xfb / 255, 0x92 / 255, 0x3c / 255)
S = 128
BASE = 84


def surf_path(cr, f, x0=14, x1=114, step=1.0):
    x = x0
    cr.move_to(x, BASE - f(x))
    while x <= x1:
        cr.line_to(x, BASE - f(x))
        x += step


def bump(c, w, h):
    return lambda x: h * math.exp(-((x - c) / w) ** 2)


def arrow(cr, x0, y0, x1, y1, head=9):
    cr.move_to(x0, y0)
    cr.line_to(x1, y1)
    a = math.atan2(y1 - y0, x1 - x0)
    for s in (-1, 1):
        cr.move_to(x1, y1)
        cr.line_to(x1 - head * math.cos(a + s * 0.55), y1 - head * math.sin(a + s * 0.55))


STROKE_SCALE = 1.4      # bolder than the concept sheet, so they read at the panel's 24 px


def stroke(cr, col, w=6.0, alpha=1.0, dash=None):
    cr.set_source_rgba(*col, alpha)
    cr.set_line_width(w * STROKE_SCALE)
    cr.set_line_cap(cairo.LINE_CAP_ROUND)
    cr.set_line_join(cairo.LINE_JOIN_ROUND)
    cr.set_dash(dash or [])
    cr.stroke()
    cr.set_dash([])


def fill_under(cr, f, style, x0=14, x1=114):
    if style != "B":
        return
    surf_path(cr, f, x0, x1)
    cr.line_to(x1, 118)
    cr.line_to(x0, 118)
    cr.close_path()
    g = cairo.LinearGradient(0, 30, 0, 118)
    g.add_color_stop_rgba(0, *OR, 0.55)
    g.add_color_stop_rgba(1, *OR, 0.0)
    cr.set_source(g)
    cr.fill()


def icon(name, style):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, S, S)
    cr = cairo.Context(surf)
    L = (min(1, OR[0] * 1.15), min(1, OR[1] * 1.15), min(1, OR[2] * 1.2))
    if name == "sculpt_mode":
        f = lambda x: 6 * math.sin(x / 9) + bump(64, 18, 14)(x)
        fill_under(cr, f, style)
        surf_path(cr, f)
        stroke(cr, OR)
        cr.arc(64, 44, 22, 0, 2 * math.pi)
        stroke(cr, L, 4, 0.9, [6, 6])
        cr.arc(64, 44, 4.5, 0, 2 * math.pi)
        cr.set_source_rgba(*L, 1)
        cr.fill()
    elif name == "b_grab":
        f = bump(64, 20, 34)
        fill_under(cr, f, style)
        surf_path(cr, f)
        stroke(cr, OR)
        arrow(cr, 64, 40, 64, 14)
        stroke(cr, L, 5)
    elif name == "b_elastic":
        f = bump(64, 34, 26)
        fill_under(cr, f, style)
        cr.arc(64, 56, 40, math.pi * 1.05, math.pi * 1.95)
        stroke(cr, L, 3.5, 0.6, [2, 7])
        surf_path(cr, f)
        stroke(cr, OR)
        arrow(cr, 64, 48, 64, 22)
        stroke(cr, L, 5)
    elif name == "b_smooth":
        def f(x):
            if x < 64:
                return 11 * (1 if int((x - 14) / 8) % 2 else -1) * (1 - (x - 14) / 50) * 0.9
            return 6 * math.sin((x - 64) / 9) * math.exp(-(x - 64) / 40)
        def fz(x):     # zigzag drawn with straight segments
            return f(x)
        fill_under(cr, f, style)
        pts = [(14 + i * 8, (12 if i % 2 else -12) * (1 - i / 7)) for i in range(7)]
        cr.move_to(pts[0][0], BASE - 30 - pts[0][1])
        for x, y in pts[1:]:
            cr.line_to(x, BASE - 30 - y)
        stroke(cr, OR, 6, 0.45)
        sm = lambda x: 9 * math.sin((x - 14) / 13)
        surf_path(cr, lambda x: sm(x) + 0, 14, 114)
        stroke(cr, OR)
        cr.move_to(66, 30); cr.line_to(78, 30)
        stroke(cr, L, 4, 0.0)
    elif name == "b_inflate":
        f = lambda x: 30 * max(0.0, 1 - ((x - 64) / 36) ** 2) ** 0.5 if abs(x - 64) < 36 else 0
        fill_under(cr, f, style)
        surf_path(cr, f, step=0.5)
        stroke(cr, OR)
        for a in (-55, 0, 55):
            r = math.radians(a - 90)
            arrow(cr, 64 + 30 * math.cos(r), BASE - 4 + 38 * math.sin(r) * 0.9,
                  64 + 46 * math.cos(r), BASE - 4 + 56 * math.sin(r) * 0.9, 7)
        stroke(cr, L, 4.2)
    elif name == "b_flatten":
        b = bump(64, 22, 36)
        f = lambda x: min(b(x), 16)
        fill_under(cr, f, style)
        surf_path(cr, b, 34, 94)
        stroke(cr, OR, 4, 0.35, [5, 6])
        surf_path(cr, f)
        stroke(cr, OR)
        cr.move_to(30, BASE - 16 - 12); cr.line_to(98, BASE - 16 - 12)
        stroke(cr, L, 3.5, 0.8)
    elif name == "b_trim":
        f = lambda x: 44 if 26 <= x <= 102 else (44 * (x - 14) / 12 if x < 26 else 44 * (114 - x) / 12)
        cut = lambda x: min(f(x), 22 + (x - 26) * 0.42)
        if style == "B":
            fill_under(cr, cut, style)
        surf_path(cr, f, step=0.5)
        stroke(cr, OR, 4, 0.3, [5, 6])
        surf_path(cr, cut, step=0.5)
        stroke(cr, OR)
        cr.move_to(18, BASE - 22 + 8 * 0.42 * 1); cr.line_to(112, BASE - 22 - 86 * 0.42)
        stroke(cr, L, 3.5, 0.9, [8, 6])
    elif name == "b_quina":
        cr.move_to(20, 104); cr.line_to(20, 64); cr.curve_to(20, 40, 30, 30, 54, 30); cr.line_to(108, 30)
        stroke(cr, OR, 4, 0.35, [5, 6])
        if style == "B":
            cr.move_to(20, 108); cr.line_to(20, 30); cr.line_to(108, 30); cr.line_to(108, 108); cr.close_path()
            g = cairo.LinearGradient(0, 30, 0, 110); g.add_color_stop_rgba(0, *OR, 0.5); g.add_color_stop_rgba(1, *OR, 0)
            cr.set_source(g); cr.fill()
        cr.move_to(20, 104); cr.line_to(20, 30); cr.line_to(108, 30)
        stroke(cr, OR)
        cr.arc(20, 30, 6, 0, 2 * math.pi)
        cr.set_source_rgba(*L, 1); cr.fill()
    elif name == "b_crease":
        f = lambda x: -26 * max(0, 1 - abs(x - 64) / 14)
        fill_under(cr, f, style)
        surf_path(cr, f, step=0.5)
        stroke(cr, OR)
        arrow(cr, 34, 34, 54, 54, 8); arrow(cr, 94, 34, 74, 54, 8)
        stroke(cr, L, 4.2)
    elif name == "b_clay":
        f = lambda x: 0
        fill_under(cr, f, style)
        surf_path(cr, f)
        stroke(cr, OR)
        for k, (x0, x1, y) in enumerate(((22, 106, BASE - 14), (34, 94, BASE - 28), (46, 82, BASE - 42))):
            cr.move_to(x0, y); cr.line_to(x1, y)
            stroke(cr, OR if k == 0 else L, 9, 1.0 if k == 0 else 0.75 - k * 0.15)
    elif name == "b_draw":
        f = lambda x: 40 * max(0, 1 - abs(x - 64) / 9) ** 1.4
        fill_under(cr, f, style)
        surf_path(cr, f, step=0.3)
        stroke(cr, OR)
        cr.arc(64, BASE - 54, 5, 0, 2 * math.pi)
        cr.set_source_rgba(*L, 1); cr.fill()
    elif name == "b_pinch":
        f = bump(64, 12, 26)
        fill_under(cr, f, style)
        surf_path(cr, f)
        stroke(cr, OR)
        arrow(cr, 18, 40, 44, 40, 8); arrow(cr, 110, 40, 84, 40, 8)
        stroke(cr, L, 4.2)
    elif name == "b_snake":
        f = lambda x: 0
        fill_under(cr, f, style)
        cr.move_to(14, BASE); cr.line_to(46, BASE)
        cr.curve_to(60, BASE, 58, 50, 72, 38)
        cr.curve_to(84, 28, 96, 30, 106, 22)
        stroke(cr, OR)
        cr.move_to(76, BASE); cr.line_to(114, BASE)
        stroke(cr, OR)
        arrow(cr, 96, 30, 110, 20, 9)
        stroke(cr, L, 4.2)
    return surf


NAMES = [("sculpt_mode", "Enter Sculpt"), ("b_grab", "Grab"), ("b_elastic", "Soft Grab"), ("b_smooth", "Smooth"),
         ("b_inflate", "Inflate"), ("b_flatten", "Flatten"), ("b_trim", "Trim Plane"), ("b_quina", "Crisp Edge"),
         ("b_crease", "Crease"), ("b_clay", "Clay"), ("b_draw", "Draw Sharp"), ("b_pinch", "Pinch"),
         ("b_snake", "Stretch")]


def sheet(out, current_dir=(_ROOT + "/modpro/icons")):
    cols = len(NAMES)
    cw = 112
    W = 48 + cols * cw
    H = 760
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    cr = cairo.Context(s)
    cr.set_source_rgb(0.04, 0.04, 0.045); cr.paint()

    def t(x, y, txt_, size, col, bold=False, center=False):
        cr.select_font_face("Inter", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(size)
        w = cr.text_extents(txt_)[4]
        cr.move_to(x - (w / 2 if center else 0), y); cr.set_source_rgba(*col); cr.show_text(txt_)

    t(24, 50, "Sculpt icons · concepts", 26, (0.95, 0.95, 0.95, 1), True)
    t(24, 78, "Each icon is a cut through the surface: you see what the brush does to it.", 13, (0.6, 0.6, 0.62, 1))
    rows = [("Today", None, 108), ("A · Line", "A", 280), ("B · Duotone", "B", 452)]
    for label, style, y in rows:
        t(24, y - 10, label, 14, (0.85, 0.85, 0.87, 1), True)
        for i, (key, nm) in enumerate(NAMES):
            x = 24 + i * cw
            cr.save()
            cr.rectangle(x, y, cw - 10, 132); cr.clip()
            g = cairo.LinearGradient(0, y, 0, y + 132)
            cr.set_source_rgba(0.075, 0.075, 0.08, 1); cr.paint()
            cr.restore()
            if style is None:
                p = os.path.join(current_dir, key + ".png")
                if os.path.exists(p):
                    im = cairo.ImageSurface.create_from_png(p)
                    cr.save(); cr.translate(x + 13, y + 6); cr.scale(76 / im.get_width(), 76 / im.get_height())
                    cr.set_source_surface(im, 0, 0); cr.paint(); cr.restore()
            else:
                im = icon(key, style)
                cr.save(); cr.translate(x + 13, y + 6); cr.scale(76 / S, 76 / S)
                cr.set_source_surface(im, 0, 0); cr.paint(); cr.restore()
            t(x + (cw - 10) / 2, y + 104, nm, 11, (0.75, 0.75, 0.77, 1), False, True)
    # actual size in the panel (24 px) on tiles
    y = 620
    t(24, y - 14, "At the panel's size (24 px), on its tiles", 14, (0.85, 0.85, 0.87, 1), True)
    for r, style in enumerate((None, "A", "B")):
        t(24, y + 22 + r * 40, ["Today", "A", "B"][r], 12, (0.6, 0.6, 0.62, 1))
        for i, (key, nm) in enumerate(NAMES):
            x = 110 + i * 46
            cr.new_sub_path()
            rr = 8; bx, by, bw = x, y + r * 40, 36
            cr.arc(bx + bw - rr, by + rr, rr, -math.pi / 2, 0); cr.arc(bx + bw - rr, by + bw - rr, rr, 0, math.pi / 2)
            cr.arc(bx + rr, by + bw - rr, rr, math.pi / 2, math.pi); cr.arc(bx + rr, by + rr, rr, math.pi, 1.5 * math.pi)
            cr.close_path(); cr.set_source_rgba(0.08, 0.08, 0.085, 1); cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.08); cr.set_line_width(1); cr.stroke()
            if style is None:
                p = os.path.join(current_dir, key + ".png")
                if not os.path.exists(p):
                    continue
                im = cairo.ImageSurface.create_from_png(p)
            else:
                im = icon(key, style)
            cr.save(); cr.translate(bx + 6, by + 6); cr.scale(24 / im.get_width(), 24 / im.get_height())
            cr.set_source_surface(im, 0, 0); cr.get_source().set_filter(cairo.FILTER_BEST); cr.paint(); cr.restore()
    s.write_to_png(out)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "write":
        style = sys.argv[2]
        for key, _n in NAMES:
            icon(key, style).write_to_png(f"{_ROOT}/modpro/icons/{key}.png")
    else:
        sheet((_ROOT + "/out/Mako-Sculpt-Icons-Preview.png"))
