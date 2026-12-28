"""Five concepts for the 'Updating Mako' card, drawn with cairo from the same kind of vector geometry the panel
can draw on the GPU. Writes one GIF per concept and a sheet with all of them."""
import os as _os
_ROOT = _os.environ.get("MAKO_ROOT", _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..")))   # the folder with modpro/
import math, sys, os
sys.path.insert(0, (_ROOT + "/modpro"))
import sharkanim as SA
import cairocffi as cairo
from PIL import Image

OUT = (_ROOT + "/out/shark_anims")
os.makedirs(OUT, exist_ok=True)
S = 2                       # supersample
CW, CH = 300, 92            # card size (panel px)
FPS, SECS = 30, 2.4
N = int(FPS * SECS)
CYAN = (0.31, 0.85, 1.0)
ICE = (0.90, 0.95, 0.98)
FIN = (0.84, 0.91, 0.96)


def card(cr, title="Updating Mako", sub="0.40.1", prog=0.5, text_x=168, bar=True):
    r = 12 * S
    W, H = CW * S, CH * S
    cr.new_sub_path()
    cr.arc(W - r - 1, r + 1, r, -math.pi / 2, 0); cr.arc(W - r - 1, H - r - 1, r, 0, math.pi / 2)
    cr.arc(r + 1, H - r - 1, r, math.pi / 2, math.pi); cr.arc(r + 1, r + 1, r, math.pi, 1.5 * math.pi)
    cr.close_path()
    g = cairo.LinearGradient(0, 0, W, 0)
    g.add_color_stop_rgba(0, 0.03, 0.09, 0.11, 1); g.add_color_stop_rgba(1, 0.055, 0.058, 0.064, 1)
    cr.set_source(g); cr.fill_preserve()
    cr.set_source_rgba(*CYAN, 0.5); cr.set_line_width(1 * S); cr.stroke()
    if title:
        cr.select_font_face("Inter", 0, 1); cr.set_font_size(12 * S)
        cr.move_to(text_x * S, 40 * S); cr.set_source_rgba(0.93, 0.95, 0.96, 1); cr.show_text(title)
        cr.select_font_face("Inter", 0, 0); cr.set_font_size(9.5 * S)
        cr.move_to(text_x * S, 56 * S); cr.set_source_rgba(0.6, 0.64, 0.68, 1)
        cr.show_text(f"{sub} · {int(prog * 100)} %")
        if bar:
            bw = (CW - text_x - 16) * S
            cr.rectangle(text_x * S, 64 * S, bw, 3 * S); cr.set_source_rgba(1, 1, 1, 0.08); cr.fill()
            cr.rectangle(text_x * S, 64 * S, bw * prog, 3 * S); cr.set_source_rgba(*CYAN, 1); cr.fill()


def poly(cr, pts, col, alpha=1.0):
    cr.move_to(*pts[0])
    for p in pts[1:]:
        cr.line_to(*p)
    cr.close_path()
    cr.set_source_rgba(*col, alpha)
    cr.fill()


def fit(pts, cx, cy, sc):
    return [(cx + x * sc, cy - y * sc) for x, y in pts]


def draw_side_shark(cr, t, cx, cy, sc, mapping=None, alpha=1.0):
    sh = SA.shark(t)
    f = mapping or (lambda pts: fit(pts, cx, cy, sc))
    for k, col in (("tail", FIN), ("pectoral", (0.78, 0.86, 0.92)), ("second", FIN), ("anal", FIN),
                   ("body", ICE), ("belly", (1, 1, 1)), ("dorsal", FIN)):
        poly(cr, f(sh[k]), col, alpha)
    cr.set_line_width(0.9 * S)
    for gl in sh["gills"]:
        p = f(gl)
        cr.move_to(*p[0]); cr.line_to(*p[1]); cr.set_source_rgba(0.55, 0.62, 0.68, alpha); cr.stroke()
    ex, ey, er = sh["eye"]
    p = f([(ex, ey)])[0]
    cr.arc(p[0], p[1], er * sc, 0, 2 * math.pi); cr.set_source_rgba(0.06, 0.07, 0.08, alpha); cr.fill()


def streak(cr, x0, x1, y, a, w):
    lg = cairo.LinearGradient(x1, 0, x0, 0)
    lg.add_color_stop_rgba(0, *CYAN, 0); lg.add_color_stop_rgba(1, *CYAN, a)
    cr.set_source(lg); cr.set_line_width(max(0.8, w)); cr.set_line_cap(1)
    cr.move_to(x1, y); cr.line_to(x0, y); cr.stroke()


def clip_left(cr, w=160):
    cr.save(); cr.rectangle(2, 2, w * S, CH * S - 4); cr.clip()


# ------------------------------------------------------------------ A · Swim (refined)
def anim_swim(cr, t, prog):
    card(cr, prog=prog)
    clip_left(cr)
    cx, cy, sc = 84 * S, 46 * S, 30 * S
    for x0, x1, y, a, th in SA.streaks(t, width=6.0):
        streak(cr, cx + x0 * sc, cx + x1 * sc, cy - y * sc, a, th * sc)
    for i in range(6):                                  # bubbles drifting back and up
        ph = (t * 0.9 + i / 6) % 1.0
        bx = cx + (0.9 - ph * 3.2) * sc
        by = cy - (0.05 + 0.35 * math.sin(i * 2.1) + ph * 0.25) * sc
        cr.arc(bx, by, (1.2 + (i % 3) * 0.6) * S, 0, 2 * math.pi)
        cr.set_source_rgba(*CYAN, 0.35 * (1 - ph)); cr.set_line_width(0.7 * S); cr.stroke()
    for ghost, ga in ((0.22, 0.10), (0.11, 0.18)):
        sh = SA.shark(t - 0.04)
        for k in ("body", "tail", "dorsal", "pectoral"):
            poly(cr, fit(sh[k], cx - ghost * sc, cy, sc), CYAN, ga)
    draw_side_shark(cr, t, cx, cy, sc)
    cr.restore()


# ------------------------------------------------------------------ B · Fin Wake (the logo's fin cutting the water)
def fin_path(cr, x, y, h, lean=0.0):
    """The Mako Bézier fin: base (x, y) → (x + 0.9h, y), tip up and back."""
    tipx, tipy = x + 0.62 * h + lean * h, y - 1.0 * h
    cr.move_to(x, y)
    cr.curve_to(x + 0.10 * h, y - 0.45 * h, x + 0.30 * h, y - 0.85 * h, tipx, tipy)
    cr.curve_to(x + 0.58 * h + lean * h, y - 0.65 * h, x + 0.66 * h, y - 0.25 * h, x + 0.92 * h, y)
    cr.close_path()


def anim_finwake(cr, t, prog):
    card(cr, prog=prog)
    clip_left(cr)
    wy = 56 * S
    fx = 92 * S
    bob = math.sin(2 * math.pi * t / SECS * 2) * 1.6 * S
    # water line: gentle waves moving left, brighter near the fin
    for layer, (amp, alpha, off) in enumerate(((1.6, 0.55, 0), (1.0, 0.18, 6), (0.7, 0.10, 12))):
        cr.move_to(0, wy + off * S)
        for xi in range(0, 162 * S, 3):
            d = abs(xi - fx) / (60 * S)
            yy = wy + off * S + amp * S * math.sin(xi / (9 * S) + t * 7 + layer) * (0.4 + 0.6 * math.exp(-d))
            cr.line_to(xi, yy)
        cr.set_source_rgba(*CYAN, alpha); cr.set_line_width(1.1 * S); cr.stroke()
    # V wake: two arms opening behind the fin, with small crests sliding along them
    for arm in (-0.10, 0.22):
        x1, y1 = fx - 120 * S, wy + arm * 120 * S
        lg = cairo.LinearGradient(fx, 0, x1, 0)
        lg.add_color_stop_rgba(0, *CYAN, 0.75); lg.add_color_stop_rgba(1, *CYAN, 0.0)
        cr.move_to(fx - 6 * S, wy + 1 * S); cr.line_to(x1, y1)
        cr.set_source(lg); cr.set_line_width(1.3 * S); cr.set_line_cap(1); cr.stroke()
        for k in range(6):
            ph = (t * 1.1 + k / 6) % 1.0
            px_ = fx - 6 * S + (x1 - fx + 6 * S) * ph
            py_ = wy + 1 * S + (y1 - wy - 1 * S) * ph
            cr.arc(px_, py_, (1.0 + ph * 2.5) * S, math.pi * (1.1 if arm > 0 else 0.1), math.pi * (1.9 if arm > 0 else 0.9))
            cr.set_source_rgba(*CYAN, 0.6 * (1 - ph)); cr.set_line_width(0.9 * S); cr.stroke()
    # spray at the leading edge
    for i in range(5):
        ph = (t * 2.2 + i / 5) % 1.0
        sx = fx + 4 * S - ph * 18 * S
        sy = wy - 2 * S - math.sin(ph * math.pi) * (5 + i) * S
        cr.arc(sx, sy, 1.0 * S, 0, 2 * math.pi); cr.set_source_rgba(1, 1, 1, 0.6 * (1 - ph)); cr.fill()
    # the fin (and its dark reflection below the line)
    h = 34 * S
    cr.save()
    cr.rectangle(0, 0, 170 * S, wy + 0.5 * S); cr.clip()
    fin_path(cr, fx - 0.46 * h, wy + 3 * S + bob, h)
    g = cairo.LinearGradient(0, wy - h, 0, wy)
    g.add_color_stop_rgba(0, 0.95, 0.98, 1, 1); g.add_color_stop_rgba(1, 0.70, 0.80, 0.88, 1)
    cr.set_source(g); cr.fill()
    cr.restore()
    cr.save(); cr.rectangle(0, wy + 0.5 * S, 170 * S, 40 * S); cr.clip()
    cr.translate(0, 2 * (wy + 3 * S + bob)); cr.scale(1, -1)
    fin_path(cr, fx - 0.46 * h, wy + 3 * S + bob, h)
    cr.set_source_rgba(*CYAN, 0.12); cr.fill()
    cr.restore()
    cr.restore()


# ------------------------------------------------------------------ C · Orbit (circles a progress ring)
def anim_orbit(cr, t, prog):
    card(cr, prog=prog, bar=False)
    clip_left(cr)
    cx, cy, R = 80 * S, 46 * S, 21 * S
    cr.new_path(); cr.arc(cx, cy, R, 0, 2 * math.pi); cr.set_source_rgba(1, 1, 1, 0.07); cr.set_line_width(3 * S); cr.stroke()
    cr.new_path(); cr.arc(cx, cy, R, -math.pi / 2, -math.pi / 2 + 2 * math.pi * prog)
    cr.set_source_rgba(*CYAN, 1); cr.set_line_width(3 * S); cr.set_line_cap(1); cr.stroke()
    cr.select_font_face("Inter", 0, 1); cr.set_font_size(11 * S)
    s_ = f"{int(prog * 100)}%"
    w = cr.text_extents(s_)[4]
    cr.move_to(cx - w / 2, cy + 4 * S); cr.set_source_rgba(0.93, 0.95, 0.96, 1); cr.show_text(s_); cr.new_path()
    cr.new_path()
    ang = 2 * math.pi * t / SECS - math.pi / 2          # clockwise on screen, one lap per loop
    sc = 14 * S
    Rs = R + 11 * S

    def bend(pts, dang=0.0, scale=1.0):
        out = []
        for x, y in pts:
            a = ang + dang + x * sc / Rs                  # head leads, clockwise
            r = Rs - y * sc * scale                       # its back faces the ring
            out.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        return out
    for k in range(12):                                   # a fading wake along its path
        a1 = ang - 1.0 * sc / Rs - k * 0.11
        cr.new_path()
        cr.arc(cx, cy, Rs + ((k % 3) - 1) * 3 * S, a1 - 0.09, a1)
        cr.set_source_rgba(*CYAN, 0.45 * (1 - k / 12)); cr.set_line_width(1.1 * S); cr.set_line_cap(1); cr.stroke()
    draw_side_shark(cr, t, 0, 0, sc, mapping=lambda pts: bend(pts))
    cr.restore()


# ------------------------------------------------------------------ D · Top view with a ribbon wake
def top_outline(t):
    """A mako seen from above: outline points (x, y) with head at +x, swaying sideways."""
    pts_l, pts_r = [], []
    n = 40
    for i in range(n + 1):
        x = -1 + 2 * i / n
        w = SA._h(x) * 0.80 * (1.15 if x > 0.2 else 1.0)
        s = SA._sway(x, t) * 2.2
        pts_l.append((x, s + w)); pts_r.append((x, s - w))
    body = pts_l + list(reversed(pts_r))
    xp = 0.30
    s = SA._sway(xp, t) * 2.2
    w = SA._h(xp) * 0.80
    finl = [(xp + 0.06, s + w * 0.9), (xp - 0.30, s + w + 0.30), (xp - 0.18, s + w * 0.8)]
    finr = [(xp + 0.06, s - w * 0.9), (xp - 0.30, s - w - 0.30), (xp - 0.18, s - w * 0.8)]
    xt = -0.98
    st = SA._sway(xt, t) * 2.2
    a = 0.6 * math.cos(2 * math.pi * SA.SWIM_HZ * t - 5.2 + 0.6)
    tail = [(xt + 0.02, st), (xt - 0.10 * math.cos(a) - 0.30 * math.sin(a), st + 0.30 * math.cos(a) - 0.1 * math.sin(a)),
            (xt - 0.16, st), (xt - 0.10 * math.cos(a) + 0.30 * math.sin(a), st - 0.30 * math.cos(a) - 0.1 * math.sin(a))]
    return body, finl, finr, tail, (xt - 0.1, st)


def anim_top(cr, t, prog):
    card(cr, prog=prog)
    clip_left(cr)
    cx, cy, sc = 104 * S, 46 * S, 26 * S
    # ribbon: where the tail was, carried back by the water
    hist = []
    for k in range(40):
        tk = t - k * 0.02
        _b, _l, _r, _t, tip = top_outline(tk)
        hist.append((cx + (tip[0] - k * 0.11) * sc, cy - tip[1] * sc))
    for side in (-1, 1):
        cr.move_to(*hist[0])
        for i, (x, y) in enumerate(hist[1:], 1):
            cr.line_to(x, y + side * i * 0.35 * S)
        cr.set_source_rgba(*CYAN, 0.45); cr.set_line_width(1.0 * S); cr.stroke()
    for i in range(0, 40, 4):                              # rings fading behind
        x, y = hist[i]
        cr.arc(x, y, (2 + i * 0.4) * S, 0, 2 * math.pi)
        cr.set_source_rgba(*CYAN, 0.22 * (1 - i / 40)); cr.set_line_width(0.8 * S); cr.stroke()
    body, finl, finr, tail, _tip = top_outline(t)
    for part, col in ((tail, FIN), (finl, FIN), (finr, FIN), (body, ICE)):
        poly(cr, fit(part, cx, cy, sc), col)
    # spine highlight + eyes
    cr.move_to(*fit([(0.9, SA._sway(0.9, t) * 2.2)], cx, cy, sc)[0])
    for i in range(1, 12):
        x = 0.9 - i * 0.15
        cr.line_to(*fit([(x, SA._sway(x, t) * 2.2)], cx, cy, sc)[0])
    cr.set_source_rgba(0.6, 0.68, 0.75, 0.7); cr.set_line_width(1.0 * S); cr.stroke()
    for side in (1, -1):
        x = 0.72
        p = fit([(x, SA._sway(x, t) * 2.2 + side * SA._h(x) * 0.5)], cx, cy, sc)[0]
        cr.arc(p[0], p[1], 1.3 * S, 0, 2 * math.pi); cr.set_source_rgba(0.06, 0.07, 0.08, 1); cr.fill()
    cr.restore()


# ------------------------------------------------------------------ E · The Bézier fin draws itself
def anim_bezier(cr, t, prog):
    card(cr, prog=prog)
    clip_left(cr)
    u = (t / SECS) % 1.0
    x0, y0, h = 52 * S, 70 * S, 56 * S
    tip = (x0 + 0.62 * h, y0 - h)
    segs = [((x0, y0), (x0 + 0.10 * h, y0 - 0.45 * h), (x0 + 0.30 * h, y0 - 0.85 * h), tip),
            (tip, (x0 + 0.58 * h, y0 - 0.65 * h), (x0 + 0.66 * h, y0 - 0.25 * h), (x0 + 0.92 * h, y0))]

    def bez(p0, p1, p2, p3, s):
        a = (1 - s) ** 3; b = 3 * (1 - s) ** 2 * s; c = 3 * (1 - s) * s * s; d = s ** 3
        return (a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1])
    draw = min(1.0, u / 0.45)                          # 0..0.45: the pen draws the outline
    fill_a = max(0.0, min(1.0, (u - 0.45) / 0.15))     # then it fills
    fade = 1.0 if u < 0.85 else max(0.0, 1 - (u - 0.85) / 0.15)
    # handles and anchors (like the vector editor)
    for (p0, p1, p2, p3), on in ((segs[0], draw > 0.05), (segs[1], draw > 0.5)):
        if not on:
            continue
        cr.set_source_rgba(1, 1, 1, 0.35 * fade); cr.set_line_width(0.9 * S)
        cr.move_to(*p0); cr.line_to(*p1); cr.stroke()
        cr.move_to(*p3); cr.line_to(*p2); cr.stroke()
        for q in (p1, p2):
            cr.arc(q[0], q[1], 2.2 * S, 0, 2 * math.pi); cr.set_source_rgba(*CYAN, 0.9 * fade); cr.fill()
    if fill_a > 0:
        fin_path(cr, x0, y0, h)
        g = cairo.LinearGradient(0, y0 - h, 0, y0)
        g.add_color_stop_rgba(0, 0.35, 0.80, 1.0, fill_a * fade); g.add_color_stop_rgba(1, 0.12, 0.32, 0.85, fill_a * fade)
        cr.set_source(g); cr.fill()
    pts = []
    total = 60
    for i in range(int(total * draw) + 1):
        s = i / total * 2
        seg = segs[0] if s <= 1 else segs[1]
        pts.append(bez(*seg, s if s <= 1 else s - 1))
    if len(pts) > 1:
        cr.move_to(*pts[0]); [cr.line_to(*p) for p in pts[1:]]
        cr.set_source_rgba(1, 1, 1, fade); cr.set_line_width(2.0 * S); cr.set_line_cap(1); cr.stroke()
        pen = pts[-1]
        if draw < 1:
            cr.arc(pen[0], pen[1], 3.2 * S, 0, 2 * math.pi); cr.set_source_rgba(*CYAN, 1); cr.fill()
    for q in (segs[0][0], tip, segs[1][3]):
        cr.rectangle(q[0] - 2.6 * S, q[1] - 2.6 * S, 5.2 * S, 5.2 * S)
        cr.set_source_rgba(1, 1, 1, fade * (1 if draw > 0 else 0)); cr.fill()
    # once filled: speed lines leave from the fin
    if fill_a > 0.5:
        for k in range(5):
            ph = ((u - 0.55) * 3 + k / 5) % 1.0
            y = y0 - (0.15 + k * 0.17) * h
            x1 = x0 - 6 * S - ph * 50 * S
            streak(cr, x1 + 26 * S, x1, y, 0.5 * (1 - ph) * fade, 1.0 * S)
    cr.restore()


ANIMS = [("A", "Swim", "The mako swims in place; speed lines, bubbles and a soft trail rush past.", anim_swim),
         ("B", "Fin Wake", "Only the logo's fin cuts the water line, leaving a V wake and spray. Minimal.", anim_finwake),
         ("C", "Orbit", "The mako circles a progress ring that fills up; the percentage sits in the middle.", anim_orbit),
         ("D", "Top View", "Seen from above, the mako sways and leaves a ribbon of wake behind it.", anim_top),
         ("E", "Bézier Fin", "The logo's fin is drawn like a vector: pen, handles, anchors, then it fills.", anim_bezier)]


def render():
    sheets = []
    for letter, name, blurb, fn in ANIMS:
        frames = []
        for f in range(N):
            t = f / FPS
            prog = 0.08 + 0.84 * (f / (N - 1))
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, CW * S, CH * S)
            cr = cairo.Context(surf)
            cr.set_source_rgb(0.07, 0.07, 0.075); cr.paint()
            fn(cr, t, prog)
            im = Image.frombuffer("RGBA", (CW * S, CH * S), bytes(surf.get_data()), "raw", "BGRA", 0, 1).convert("RGB")
            frames.append(im)
        frames[0].save(f"{OUT}/Mako-Update-{letter}-{name.replace(' ', '')}.gif", save_all=True,
                       append_images=frames[1:], duration=int(1000 / FPS), loop=0)
        sheets.append((letter, name, blurb, frames))
    # all of them stacked, labelled
    lw, lh = CW * S, CH * S + 44
    W, H = lw + 48, 80 + len(sheets) * (lh + 18)
    out = []
    from PIL import ImageDraw, ImageFont
    fb = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Bold.otf", 26)
    fr = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Regular.otf", 17)
    for f in range(N):
        im = Image.new("RGB", (W, H), (10, 10, 12))
        d = ImageDraw.Draw(im)
        d.text((24, 22), "Mako · update animations", font=fb, fill=(240, 240, 242))
        for i, (letter, name, blurb, frames) in enumerate(sheets):
            y = 80 + i * (lh + 18)
            d.text((24, y), f"{letter} · {name}", font=fb, fill=(235, 235, 238))
            d.text((24 + 220, y + 6), blurb[:70], font=fr, fill=(150, 152, 158))
            im.paste(frames[f], (24, y + 40))
        out.append(im.resize((W * 2 // 3, H * 2 // 3), Image.LANCZOS))
    out[0].save((_ROOT + "/out/Mako-Update-Animations.gif"), save_all=True, append_images=out[1:],
                duration=int(1000 / FPS), loop=0)
    # one still of each for a quick look
    still = Image.new("RGB", (W, H), (10, 10, 12))
    return [s[3][N // 3] for s in sheets]


if __name__ == "__main__":
    stills = render()
    for i, im in enumerate(stills):
        im.save(f"/tmp/still_{i}.png")
