"""Preview sheet of the Mako themes: a stylized Blender screen per theme (cairo)."""
import os as _os
_ROOT = _os.environ.get("MAKO_ROOT", _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..")))   # the folder with modpro/
import math, sys, importlib.util
import cairocffi as cairo

spec = importlib.util.spec_from_file_location("th", (_ROOT + "/modpro/themes.py"))
src = open((_ROOT + "/modpro/themes.py")).read().split("class MODPRO_OT_mako_theme")[0].replace("import bpy\nfrom bpy.props import StringProperty\n", "")
ns = {}
exec(src, ns)
THEMES, ORDER = ns["THEMES"], ns["ORDER"]

FONT = "Inter"
SECT = ["4fd8ff", "2dd4bf", "94a3b8", "fbbf24", "a78bfa", "f87171", "f472b6", "4ade80", "fb923c", "a3e635"]


def rgb(h, a=1.0):
    h = h.lstrip("#")
    return (int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255, a)


def mix(a, b, f):
    A, B = rgb(a), rgb(b)
    return tuple(A[i] + (B[i] - A[i]) * f for i in range(3)) + (1.0,)


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def fill(cr, col):
    cr.set_source_rgba(*col)
    cr.fill()


def box(cr, x, y, w, h, r, f, o=None, lw=1.0):
    rrect(cr, x, y, w, h, r)
    cr.set_source_rgba(*f)
    if o:
        cr.fill_preserve()
        cr.set_source_rgba(*o)
        cr.set_line_width(lw)
        cr.stroke()
    else:
        cr.fill()


def txt(cr, x, y, s, size, col, bold=False, align="L"):
    cr.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(size)
    w = cr.text_extents(s)[4]
    if align == "C":
        x -= w / 2
    elif align == "R":
        x -= w
    cr.move_to(x, y)
    cr.set_source_rgba(*col)
    cr.show_text(s)
    return w


def sphere_edges(cx, cy, R, rot=-0.45, tilt=0.35, nu=16, nv=10):
    pts = {}
    for i in range(nu):
        for j in range(nv + 1):
            u, v = 2 * math.pi * i / nu + rot, math.pi * j / nv
            x, y, z = math.sin(v) * math.cos(u), math.cos(v), math.sin(v) * math.sin(u)
            y, z = y * math.cos(tilt) - z * math.sin(tilt), y * math.sin(tilt) + z * math.cos(tilt)
            k = 3.2 / (3.2 - z * 0.6)
            pts[(i, j)] = (cx + x * R * k, cy - y * R * k, z)
    return pts


def draw_screen(cr, X, Y, W, H, p):
    bg, panel, card, hover, line = (p[k] for k in ("bg", "panel", "card", "hover", "line"))
    T, M, D, A, S, ST = (p[k] for k in ("text", "muted", "dim", "accent", "sel", "sel_text"))
    cr.save()
    rrect(cr, X, Y, W, H, 14)
    cr.clip()
    box(cr, X, Y, W, H, 0, rgb(bg))
    # top bar
    th = 26
    box(cr, X, Y, W, th, 0, rgb(bg))
    cx = X + 14
    box(cr, cx, Y + 7, 12, 12, 3, rgb(M))
    cx += 24
    for m in ("File", "Edit", "Render", "Window", "Help"):
        cx += txt(cr, cx, Y + 17, m, 10, rgb(M)) + 14
    tabs = ["Layout", "Modeling", "Sculpting", "Shading"]
    tx = X + W * 0.36
    for i, tb in enumerate(tabs):
        w = 64
        if i == 1:
            box(cr, tx, Y + 4, w, 18, 6, rgb(panel), rgb(line))
        txt(cr, tx + w / 2, Y + 17, tb, 9.5, rgb(T if i == 1 else M), i == 1, "C")
        tx += w + 4
    # areas
    side_w = 210
    vx, vy, vw, vh = X + 1, Y + th, W - side_w - 3, H - th - 20
    # viewport radial gradient
    g = cairo.RadialGradient(vx + vw * 0.48, vy + vh * 0.45, 10, vx + vw * 0.48, vy + vh * 0.45, max(vw, vh) * 0.75)
    g.add_color_stop_rgba(0, *rgb(p["vp_hi"]))
    g.add_color_stop_rgba(1, *rgb(p["vp_lo"]))
    cr.rectangle(vx, vy, vw, vh)
    cr.set_source(g)
    cr.fill()
    # grid
    cr.save()
    cr.rectangle(vx, vy, vw, vh)
    cr.clip()
    hz = vy + vh * 0.42
    gcol = rgb(p["grid"], 0.9)
    cr.set_line_width(1)
    for i in range(-14, 15):
        cr.move_to(vx + vw * 0.48 + i * 18, hz)
        cr.line_to(vx + vw * 0.48 + i * 140, vy + vh + 40)
    for j in range(1, 14):
        yy = hz + (vh - (hz - vy)) * (j / 13) ** 1.9
        cr.move_to(vx, yy)
        cr.line_to(vx + vw, yy)
    cr.set_source_rgba(*gcol)
    cr.stroke()
    # axes, desaturated
    for col, (a, b) in (((0.75, 0.42, 0.42), ((vx, hz + 70), (vx + vw, hz + 140))),
                        ((0.55, 0.68, 0.42), ((vx + vw * 0.48 - 3, hz), (vx + vw * 0.46, vy + vh)))):
        mono = 0.6
        c = tuple(col[i] * (1 - mono) + (sum(col) / 3) * mono for i in range(3))
        cr.move_to(*a)
        cr.line_to(*b)
        cr.set_source_rgba(*c, 0.65)
        cr.set_line_width(1.2)
        cr.stroke()
    # sphere in edit mode, a patch of faces selected
    cxs, cys, R = vx + vw * 0.47, vy + vh * 0.5, vh * 0.27
    P_ = sphere_edges(cxs, cys, R)
    nu, nv = 16, 10
    # body
    cr.arc(cxs, cys, R * 1.02, 0, 2 * math.pi)
    sh = cairo.RadialGradient(cxs - R * 0.35, cys - R * 0.4, R * 0.1, cxs, cys, R * 1.1)
    sh.add_color_stop_rgba(0, *mix(p["text"], p["card"], 0.55)[:3], 1)
    sh.add_color_stop_rgba(1, *mix(p["card"], p["bg"], 0.2)[:3], 1)
    cr.set_source(sh)
    cr.fill()
    sel = {(i, j) for i in range(3, 7) for j in range(3, 6)}
    for (i, j) in sel:
        q = [P_[(i % nu, j)], P_[((i + 1) % nu, j)], P_[((i + 1) % nu, j + 1)], P_[(i % nu, j + 1)]]
        if min(v[2] for v in q) < -0.05:
            continue
        cr.move_to(*q[0][:2])
        for v in q[1:]:
            cr.line_to(*v[:2])
        cr.close_path()
        cr.set_source_rgba(*rgb(A, 0.22))
        cr.fill()
    for i in range(nu):
        for j in range(nv):
            for a, b in (((i, j), ((i + 1) % nu, j)), ((i, j), (i, j + 1))):
                pa, pb = P_[a], P_[b]
                if pa[2] < 0 and pb[2] < 0:
                    continue
                on = ((a[0] in range(3, 8)) and (a[1] in range(3, 7)) and (b[0] in range(3, 8)) and (b[1] in range(3, 7)))
                cr.move_to(*pa[:2])
                cr.line_to(*pb[:2])
                cr.set_source_rgba(*(rgb(A) if on else rgb(D, 0.9)))
                cr.set_line_width(1.4 if on else 0.9)
                cr.stroke()
    for (i, j), v in P_.items():
        if v[2] < 0 or j in (0, nv):
            continue
        on = i in range(3, 8) and j in range(3, 7)
        cr.arc(v[0], v[1], 1.8 if on else 1.2, 0, 2 * math.pi)
        cr.set_source_rgba(*(rgb(A) if on else rgb(M, 0.8)))
        cr.fill()
    cr.restore()
    # viewport header
    box(cr, vx + 8, vy + 8, 92, 20, 6, rgb(card), rgb(line))
    txt(cr, vx + 18, vy + 22, "Edit Mode", 9.5, rgb(T))
    for k in range(3):
        on = k == 2
        box(cr, vx + 108 + k * 24, vy + 8, 22, 20, 5, rgb(S if on else card), rgb(line))
        box(cr, vx + 114 + k * 24, vy + 14, 10, 8, 2, rgb(ST if on else M, 0.9))
    # toolbar
    for k in range(7):
        on = k == 1
        box(cr, vx + 8, vy + 40 + k * 30, 24, 26, 6, rgb(S if on else card), rgb(line))
        box(cr, vx + 15, vy + 48 + k * 30, 10, 10, 2.5, rgb(ST if on else M, 0.85))
    # mako panel strip (keeps its vivid icons)
    mpx = vx + vw - 56
    box(cr, mpx, vy + 8, 48, vh - 16, 10, rgb(panel, 0.97), rgb(line))
    for k, c in enumerate(SECT[:8]):
        on = k == 4
        box(cr, mpx + 9, vy + 18 + k * 38, 30, 30, 8, rgb(c, 0.16) if on else rgb(card), rgb(c, 0.9) if on else rgb(line))
        cr.arc(mpx + 24, vy + 33 + k * 38, 6, 0, 2 * math.pi)
        cr.set_source_rgba(*rgb(c))
        cr.set_line_width(2)
        cr.stroke()
    # right side: outliner + properties
    sx = X + W - side_w
    box(cr, sx - 2, Y + th, 2, H, 0, rgb(bg))
    oy = Y + th
    box(cr, sx, oy, side_w, 150, 0, rgb(panel))
    txt(cr, sx + 12, oy + 18, "Scene Collection", 9.5, rgb(M))
    rows = [("Camera", 0), ("Light", 0), ("Sphere", 2), ("Cube", 1), ("Bolt M8", 0), ("Panel Lines", 0)]
    for k, (n, st) in enumerate(rows):
        ry = oy + 26 + k * 19
        if k % 2:
            box(cr, sx, ry, side_w, 19, 0, rgb(T, 0.018))
        if st:
            box(cr, sx + 4, ry + 1, side_w - 8, 17, 4, rgb(S if st == 2 else hover))
        box(cr, sx + 22, ry + 5, 9, 9, 2, rgb(ST if st == 2 else M, 0.85))
        txt(cr, sx + 38, ry + 13.5, n, 9.5, rgb(ST if st == 2 else (T if st else M)))
    py = oy + 152
    box(cr, sx, py, side_w, H - (py - Y), 0, rgb(panel))
    # properties tabs column
    for k in range(9):
        on = k == 3
        box(cr, sx + 4, py + 8 + k * 24, 20, 20, 5, rgb(panel if on else bg), rgb(line) if on else None)
        cr.arc(sx + 14, py + 18 + k * 24, 4, 0, 2 * math.pi)
        cr.set_source_rgba(*rgb(T if on else D))
        cr.fill()
    px, pw = sx + 32, side_w - 40
    box(cr, px, py + 8, pw, 22, 6, rgb(card))
    cr.move_to(px + 9, py + 16); cr.line_to(px + 13, py + 20); cr.line_to(px + 17, py + 16)
    cr.set_source_rgba(*rgb(M)); cr.set_line_width(1.5); cr.stroke()
    txt(cr, px + 24, py + 23, "Subdivision", 9.5, rgb(T), True)
    yy = py + 38
    # slider
    txt(cr, px, yy + 12, "Levels", 9, rgb(M))
    box(cr, px + 50, yy, pw - 50, 18, 5, mix(card, bg, 0.45), rgb(line))
    box(cr, px + 50, yy, (pw - 50) * 0.45, 18, 5, mix(S, A, 0.15) if not p["invert"] else rgb(M))
    txt(cr, px + 50 + (pw - 50) / 2, yy + 13, "2", 9.5, rgb(T), False, "C")
    yy += 26
    txt(cr, px, yy + 12, "Render", 9, rgb(M))
    box(cr, px + 50, yy, pw - 50, 18, 5, mix(card, bg, 0.45), rgb(line))
    txt(cr, px + 50 + (pw - 50) / 2, yy + 13, "3", 9.5, rgb(T), False, "C")
    yy += 28
    # checkboxes
    for k, (n, on) in enumerate((("Optimal Display", True), ("Use Limit Surface", False))):
        box(cr, px, yy, 14, 14, 3.5, rgb(A if p["invert"] or on else card) if on else rgb(card), rgb(line))
        if on:
            cr.move_to(px + 3.5, yy + 7.5)
            cr.line_to(px + 6, yy + 10.5)
            cr.line_to(px + 11, yy + 4)
            cr.set_source_rgba(*rgb(bg if (p["invert"] or on) else A))
            cr.set_line_width(1.8)
            cr.stroke()
        txt(cr, px + 22, yy + 11, n, 9.5, rgb(T))
        yy += 22
    # segmented buttons
    yy += 4
    segs = ["Catmull-Clark", "Simple"]
    sw = pw / 2
    for k, n in enumerate(segs):
        on = k == 0
        box(cr, px + k * sw, yy, sw - 2, 20, 5, rgb(S if on else card), rgb(line))
        txt(cr, px + k * sw + sw / 2 - 1, yy + 14, n, 9, rgb(ST if on else T), on, "C")
    yy += 30
    box(cr, px, yy, pw, 22, 6, rgb(card), rgb(line))
    txt(cr, px + pw / 2, yy + 15, "Apply", 9.5, rgb(T), False, "C")
    yy += 32
    # menu (popup)
    mx_, my_ = X + 52, Y + H - 158
    box(cr, mx_ + 3, my_ + 5, 150, 112, 9, (0, 0, 0, 0.45))
    box(cr, mx_, my_, 150, 112, 9, rgb(panel), rgb(line))
    items = ["Subdivide", "Un-Subdivide", "Bevel Edges", "Loop Cut", "Knife"]
    for k, n in enumerate(items):
        iy = my_ + 8 + k * 20
        if k == 0:
            box(cr, mx_ + 5, iy, 140, 19, 5, rgb(S))
        txt(cr, mx_ + 16, iy + 13.5, n, 9.5, rgb(ST if k == 0 else T))
        txt(cr, mx_ + 140, iy + 13.5, ["", "", "Ctrl B", "Ctrl R", "K"][k], 8.5, rgb(D), False, "R")
    # status bar
    box(cr, X, Y + H - 20, W, 20, 0, rgb(bg))
    txt(cr, X + 12, Y + H - 6, "Select   ◦   Box Select   ◦   Rotate View", 8.5, rgb(D))
    txt(cr, X + W - 12, Y + H - 6, "Verts 18/162  ·  Faces 12/160", 8.5, rgb(M), False, "R")
    cr.restore()
    rrect(cr, X + 0.5, Y + 0.5, W - 1, H - 1, 14)
    cr.set_source_rgba(1, 1, 1, 0.08)
    cr.set_line_width(1)
    cr.stroke()


def main(out):
    CW, CH, G = 780, 470, 36
    cols, rows = 2, 3
    Wt = cols * CW + (cols + 1) * G
    Ht = 150 + rows * (CH + 92) + G
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, Wt, Ht)
    cr = cairo.Context(surf)
    cr.set_source_rgb(0.035, 0.035, 0.038)
    cr.paint()
    txt(cr, G, 62, "Mako Themes", 30, (0.95, 0.95, 0.95, 1), True)
    txt(cr, G, 94, "Dark and monochrome for the whole of Blender. The light is what's selected; colour stays only in the Mako icons", 13.5, (0.6, 0.6, 0.62, 1))
    txt(cr, G, 114, "and, faintly, in the X / Y / Z axes.", 13.5, (0.6, 0.6, 0.62, 1))
    for k, key in enumerate(ORDER):
        p = THEMES[key]
        c, r = k % cols, k // cols
        X = G + c * (CW + G)
        Y = 150 + r * (CH + 92)
        draw_screen(cr, X, Y, CW, CH, p)
        txt(cr, X + 2, Y + CH + 30, f"{chr(65 + k)} · {p['name']}", 16, (0.95, 0.95, 0.95, 1), True)
        txt(cr, X + 2, Y + CH + 52, p["blurb"], 12, (0.62, 0.62, 0.64, 1))
        sx = X + CW - 7 * 26
        for i, kk in enumerate(("bg", "panel", "card", "line", "sel", "muted", "text")):
            box(cr, sx + i * 26, Y + CH + 18, 22, 22, 6, rgb(p[kk]), (1, 1, 1, 0.12))
    surf.write_to_png(out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else (_ROOT + "/out/Mako-Themes-Preview.png"))
