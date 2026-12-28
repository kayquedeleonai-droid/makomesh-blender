"""Compact 'updating' concepts that live in the panel header instead of a big card."""
import os as _os
_ROOT = _os.environ.get("MAKO_ROOT", _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "..")))   # the folder with modpro/
import math, os, sys
import cairocffi as cairo
from PIL import Image

S = 2
W, H = 390, 64
FPS, SECS = 30, 3.0
N = int(FPS * SECS)
CYAN = (0.31, 0.85, 1.0)
OUT = (_ROOT + "/out/update_compact")
os.makedirs(OUT, exist_ok=True)


def rr(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0); cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi); cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def fin(cr, x, y, h, tilt=0.0):
    """The Mako Bézier fin, base at (x, y), height h (y down), leaning by tilt."""
    cr.save(); cr.translate(x + 0.46 * h, y); cr.rotate(tilt); cr.translate(-(x + 0.46 * h), -y)
    tipx, tipy = x + 0.62 * h, y - h
    cr.move_to(x, y)
    cr.curve_to(x + 0.10 * h, y - 0.45 * h, x + 0.30 * h, y - 0.85 * h, tipx, tipy)
    cr.curve_to(x + 0.58 * h, y - 0.65 * h, x + 0.66 * h, y - 0.25 * h, x + 0.92 * h, y)
    cr.close_path()
    cr.restore()


def txt(cr, x, y, s, size, col, bold=False):
    cr.select_font_face("Inter", 0, 1 if bold else 0); cr.set_font_size(size * S)
    cr.move_to(x * S, y * S); cr.set_source_rgba(*col); cr.show_text(s)
    return cr.text_extents(s)[4] / S


def header(cr, sub, logo_extra=None, btn_extra=None, line=None):
    cr.set_source_rgb(0.047, 0.047, 0.05); cr.paint()
    # logo tile
    rr(cr, 12 * S, 12 * S, 38 * S, 38 * S, 11 * S)
    g = cairo.LinearGradient(0, 12 * S, 0, 50 * S)
    g.add_color_stop_rgba(0, 0.07, 0.11, 0.2, 1); g.add_color_stop_rgba(1, 0.03, 0.05, 0.1, 1)
    cr.set_source(g); cr.fill()
    if logo_extra:
        logo_extra(cr)
    else:
        fin(cr, 21 * S, 42 * S, 24 * S)
        cr.set_source_rgba(0.35, 0.75, 1, 1); cr.fill()
    txt(cr, 60, 29, "Mako Mesh", 14, (0.94, 0.95, 0.96, 1), True)
    sub(cr)
    # header buttons: update, dock, min, gear
    for i in range(4):
        bx = (W - 12 - 26 - i * 32) * S
        rr(cr, bx, 18 * S, 26 * S, 26 * S, 7 * S)
        cr.set_source_rgba(0.1, 0.1, 0.11, 1); cr.fill_preserve(); cr.set_source_rgba(1, 1, 1, 0.08); cr.set_line_width(1 * S); cr.stroke()
        if i == 3 and btn_extra:
            btn_extra(cr, bx + 13 * S, 31 * S)
    cr.set_source_rgba(1, 1, 1, 0.07); cr.rectangle(0, (H - 1) * S, W * S, 1 * S); cr.fill()
    if line:
        line(cr)


def sub_static(text_):
    def f(cr):
        txt(cr, 60, 45, text_, 9.5, (0.6, 0.62, 0.66, 1))
    return f


# A · the logo becomes the loader: a thin ring fills around the tile, the fin inside sways like it's swimming
def frame_A(t, p):
    def logo(cr):
        sway = 0.12 * math.sin(t * 2 * math.pi * 1.6)
        fin(cr, 21 * S, 42 * S, 24 * S, sway)
        cr.set_source_rgba(0.35, 0.75, 1, 1); cr.fill()
        for k in range(3):                          # three short speed lines behind the fin
            ph = (t * 1.8 + k / 3) % 1.0
            y = (28 + k * 5) * S
            x1 = (20 - ph * 6) * S
            cr.move_to(x1, y); cr.line_to(x1 - 5 * S, y)
            cr.set_source_rgba(*CYAN, 0.7 * (1 - ph)); cr.set_line_width(1.2 * S); cr.set_line_cap(1); cr.stroke()
        rr(cr, 10 * S, 10 * S, 42 * S, 42 * S, 13 * S)          # track
        cr.set_source_rgba(1, 1, 1, 0.08); cr.set_line_width(1.6 * S); cr.stroke()
        # progress along the squircle outline (approx: dash on the path)
        rr(cr, 10 * S, 10 * S, 42 * S, 42 * S, 13 * S)
        L = 4 * 42 * S - (8 - 2 * math.pi) * 13 * S
        cr.set_dash([L * p, L]); cr.set_source_rgba(*CYAN, 1); cr.set_line_width(1.8 * S); cr.set_line_cap(1); cr.stroke(); cr.set_dash([])

    def sub(cr):
        w = txt(cr, 60, 45, "Updating to 0.42.0", 9.5, (0.6, 0.62, 0.66, 1))
        txt(cr, 60 + w + 6, 45, f"{int(p * 100)}%", 9.5, CYAN, True)
    return header_frame(sub, logo_extra=logo)


# B · the fin skims along a hairline progress line under the header
def frame_B(t, p):
    def line(cr):
        y = (H - 1) * S
        x = (12 + (W - 24) * p) * S
        cr.rectangle(12 * S, y - 0.5 * S, (W - 24) * S, 1.5 * S); cr.set_source_rgba(1, 1, 1, 0.06); cr.fill()
        g = cairo.LinearGradient(12 * S, 0, x, 0)
        g.add_color_stop_rgba(0, *CYAN, 0.0); g.add_color_stop_rgba(1, *CYAN, 1.0)
        cr.rectangle(12 * S, y - 0.5 * S, x - 12 * S, 1.5 * S); cr.set_source(g); cr.fill()
        bob = 0.6 * S * math.sin(t * 9)
        fin(cr, x - 6 * S, y + bob, 9 * S, 0.06 * math.sin(t * 7))
        cr.set_source_rgba(0.92, 0.97, 1, 1); cr.fill()
        for k in range(4):                          # wake ripples behind it
            ph = (t * 2.2 + k / 4) % 1.0
            rx = x - 8 * S - ph * 30 * S
            cr.arc(rx, y, (0.8 + ph * 2.2) * S, math.pi, 2 * math.pi)
            cr.set_source_rgba(*CYAN, 0.6 * (1 - ph)); cr.set_line_width(0.8 * S); cr.stroke()

    def sub(cr):
        w = txt(cr, 60, 45, "Updating to 0.42.0", 9.5, (0.6, 0.62, 0.66, 1))
        txt(cr, 60 + w + 6, 45, f"{int(p * 100)}%", 9.5, CYAN, True)
    return header_frame(sub, line=line)


# C · the update button itself becomes a tiny ring with a dot-shark circling it
def frame_C(t, p):
    def btn(cr, cx, cy):
        cr.new_path(); cr.arc(cx, cy, 8 * S, 0, 2 * math.pi); cr.set_source_rgba(1, 1, 1, 0.1); cr.set_line_width(1.6 * S); cr.stroke()
        cr.new_path(); cr.arc(cx, cy, 8 * S, -math.pi / 2, -math.pi / 2 + 2 * math.pi * p)
        cr.set_source_rgba(*CYAN, 1); cr.set_line_width(1.8 * S); cr.set_line_cap(1); cr.stroke()
        a = t * 2 * math.pi / 1.2 - math.pi / 2
        for k in range(6):                         # the tiny shark: a fin-dot with a fading tail of dots
            ak = a - k * 0.22
            cr.arc(cx + 12 * S * math.cos(ak), cy + 12 * S * math.sin(ak), (1.8 - k * 0.25) * S, 0, 2 * math.pi)
            cr.set_source_rgba(*(CYAN if k else (0.95, 0.98, 1)), 1 - k * 0.16); cr.fill()

    def sub(cr):
        w = txt(cr, 60, 45, "Updating to 0.42.0", 9.5, (0.6, 0.62, 0.66, 1))
        txt(cr, 60 + w + 6, 45, f"{int(p * 100)}%", 9.5, CYAN, True)
    return header_frame(sub, btn_extra=btn)


_cur = {}


def header_frame(sub, **kw):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * S, H * S)
    cr = cairo.Context(surf)
    header(cr, sub, **kw)
    return Image.frombuffer("RGBA", (W * S, H * S), bytes(surf.get_data()), "raw", "BGRA", 0, 1).convert("RGB")


OPTS = [("A", "Logo ring", "The logo is the loader: a thin ring fills around it and the fin sways.", frame_A),
        ("B", "Fin on the line", "A hairline under the header fills up; the logo's fin skims along it.", frame_B),
        ("C", "Button orbit", "The update button turns into a tiny ring with a dot-shark circling it.", frame_C)]


def main():
    from PIL import ImageDraw, ImageFont
    fb = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Bold.otf", 22)
    fr = ImageFont.truetype("/usr/share/fonts/opentype/inter/Inter-Regular.otf", 16)
    all_frames = {}
    for letter, name, blurb, fn in OPTS:
        frames = []
        for f in range(N):
            t = f / FPS
            p = min(1.0, 0.05 + 0.95 * f / (N - 1))
            frames.append(fn(t, p))
        frames[0].save(f"{OUT}/Mako-Update-Header-{letter}.gif", save_all=True, append_images=frames[1:],
                       duration=int(1000 / FPS), loop=0)
        all_frames[letter] = frames
    SW, SH = W * S + 48, 70 + len(OPTS) * (H * S + 70)
    sheet = []
    for f in range(N):
        im = Image.new("RGB", (SW, SH), (10, 10, 12))
        d = ImageDraw.Draw(im)
        d.text((24, 20), "Updating, compact: in the header", font=fb, fill=(240, 240, 242))
        for i, (letter, name, blurb, _fn) in enumerate(OPTS):
            y = 70 + i * (H * S + 70)
            d.text((24, y), f"{letter} · {name}", font=fb, fill=(235, 235, 238))
            d.text((24, y + 28), blurb, font=fr, fill=(150, 152, 158))
            im.paste(all_frames[letter][f], (24, y + 56))
        sheet.append(im.resize((SW * 2 // 3, SH * 2 // 3), Image.LANCZOS))
    sheet[0].save((_ROOT + "/out/Mako-Update-Compact.gif"), save_all=True, append_images=sheet[1:],
                  duration=int(1000 / FPS), loop=0)
    sheet[N // 2].save("/tmp/compact_still.png")


if __name__ == "__main__":
    main()
