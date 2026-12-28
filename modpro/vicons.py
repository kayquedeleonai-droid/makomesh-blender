# Mako Mesh — Vector icon renderer (SVG paths to antialiased strokes)
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Vector icons for the Mako panel: SVG path data (icon_paths.py) parsed once into polylines and drawn as
antialiased strokes, so an icon stays crisp at any size and takes any colour (the A2 · Graphite look).

parse_path() understands the SVG path commands M L H V C S Q T A Z, absolute and relative. The polylines are in
the 24×24 design grid with y pointing down (like SVG); draw() flips them into the panel's y-up space and caches one
GPU batch per icon and size."""

import math

from .icon_paths import CATEGORIES, TOOLS, EXTRA, KEYS

GRID = 24.0
STROKE = 1.75           # design stroke, in grid units

# PNG icon key (what the sidebar buttons name) -> vector icon name
ALIASES = {
    "cube": "Cube", "cylinder": "Cylinder", "sphere": "Sphere", "plane": "Plane", "torus": "Torus",
    "bolt": "Bolt", "nut": "Nut", "vent": "Vent", "draw_shape": "Polygon", "shape_circle": "Circle",
    "shape_star": "Star", "shape_free": "Freehand", "shape_text": "Text", "shape_line": "Line",
    "shape_arc": "Arc", "shape_helix": "Helix", "shape_rect": "Rect", "shape_ellipse": "Ellipse",
    "c_rect": "Rect", "c_circle": "Circle", "c_poly": "Polygon", "c_line": "Line Curve", "sweep_tube": "Tube",
    "bend": "Bend", "twist": "Twist", "taper": "Taper", "lattice": "Lattice", "b_smooth": "Smooth",
    "cut_box": "Boolean", "mod_boolean": "Boolean", "panel_line": "Panel Line", "bevel": "Bevel",
    "mod_bevel": "Bevel", "inset": "Inset", "hole": "Hole", "multicut": "Multi-Cut", "edge_cutter": "Knife",
    "section": "Slice", "ruler": "Ruler", "set_size": "Size", "human": "Scale Ref", "unit_m": "Units",
    "unit_cm": "Units", "unit_mm": "Units", "magnet": "Make Live", "quad_draw": "Quad Draw", "relax": "Relax",
    "stick": "Stick", "retopo": "Smart Retopo", "flatten": "Flatten", "mod_array": "Grid",
    "search": "Search", "update": "Update", "eye": "X-Ray",
    # PNG keys that share a design glyph
    "mirror_x": "Mirror X", "mirror_y": "Mirror Y", "mirror_z": "Mirror Z", "mod_mirror": "Mirror X",
    "o_cursor": "Cursor", "circle": "Circle", "apply_rot": "Apply Rotation", "apply_scale": "Apply Scale",
}

_parsed = {}            # name -> [(points, closed)] in grid units, y down
_batches = {}           # (name, size, width) -> GPU batch (positions in pixels, origin at the icon's bottom-left)


def path_of(name):
    if name in TOOLS:
        return TOOLS[name]
    if name in EXTRA:
        return EXTRA[name]
    if name in KEYS:
        return KEYS[name]
    if name in CATEGORIES:
        return CATEGORIES[name][1]
    return None


def has(name):
    return bool(name) and path_of(name) is not None


SATURATION = 1.3     # the menus' colors a step richer than the design file (the user asked for more saturated)


def saturate(hex_, k=SATURATION):
    """'#rrggbb' with its saturation multiplied by k (lightness kept, so contrast stays)."""
    import colorsys
    h = hex_.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hh, ll, ss = colorsys.rgb_to_hls(r, g, b)
    r, g, b = colorsys.hls_to_rgb(hh, ll, min(1.0, ss * k))
    return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))


def cat_color(cat):
    return saturate(CATEGORIES[cat][0]) if cat in CATEGORIES else None


# tools whose PNG key is shared with a different tool: their own glyph, by name
TEXT_ICONS = {"Edit Edge Flow": "edge_flow", "Mirror (keep IDs)": "mirror_topology", "NGon": "shape_ngon"}


def for_tile(png_key, text=""):
    """The vector icon for a tool tile (by its exact name when it has its own glyph, else by its PNG icon key,
    else by its name), or None."""
    if text in TEXT_ICONS:
        return TEXT_ICONS[text]
    if png_key and png_key in ALIASES:
        return ALIASES[png_key]
    if png_key and png_key in KEYS:
        return png_key
    if text in TOOLS:
        return text
    return None


# ---------------------------------------------------------------------------
# SVG path parsing
# ---------------------------------------------------------------------------

def _tokens(d):
    """Commands and numbers of a path string ('M3.5-2.1.5' style numbers included)."""
    out, i, n = [], 0, len(d)
    while i < n:
        ch = d[i]
        if ch.isalpha() and ch not in "eE":
            out.append(ch)
            i += 1
        elif ch in "+-.0123456789":
            j = i
            if d[j] in "+-":
                j += 1
            dot = False
            while j < n and (d[j].isdigit() or (d[j] == "." and not dot)):
                dot = dot or d[j] == "."
                j += 1
            if j < n and d[j] in "eE":
                j += 1
                if j < n and d[j] in "+-":
                    j += 1
                while j < n and d[j].isdigit():
                    j += 1
            out.append(float(d[i:j]))
            i = j
        else:
            i += 1          # spaces and commas
    return out


ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _cubic(p0, p1, p2, p3, n):
    out = []
    for k in range(1, n + 1):
        t = k / n
        u = 1 - t
        out.append((u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return out


def _quad(p0, p1, p2, n):
    out = []
    for k in range(1, n + 1):
        t = k / n
        u = 1 - t
        out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return out


def _arc(p0, rx, ry, phi_deg, large, sweep, p1):
    """Endpoint arc -> points (SVG implementation notes F.6.5), without the start point."""
    x1, y1 = p0
    x2, y2 = p1
    if (x1, y1) == (x2, y2):
        return []
    rx, ry = abs(rx), abs(ry)
    if rx < 1e-9 or ry < 1e-9:
        return [p1]
    phi = math.radians(phi_deg)
    cp, sp = math.cos(phi), math.sin(phi)
    dx, dy = (x1 - x2) / 2, (y1 - y2) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        k = math.sqrt(lam)
        rx, ry = rx * k, ry * k
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if bool(large) == bool(sweep):
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (x1 + x2) / 2
    cy = sp * cxp + cp * cyp + (y1 + y2) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(4, int(abs(dt) / math.radians(10)) + 1)
    out = []
    for k in range(1, n + 1):
        t = t1 + dt * k / n
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        out.append((cp * ex - sp * ey + cx, sp * ex + cp * ey + cy))
    out[-1] = (x2, y2)
    return out


def parse_path(d, seg=10):
    """SVG path data -> [(points, closed)] polylines (grid units, y down)."""
    toks = _tokens(d)
    subs, cur = [], None
    x = y = sx = sy = 0.0
    last_c = last_q = None          # reflected control points for S / T
    cmd = None
    i = 0

    def start(px, py):
        nonlocal cur
        if cur is not None and len(cur[0]) > 1:
            subs.append(cur)
        cur = [[(px, py)], False]

    while i < len(toks):
        t = toks[i]
        if isinstance(t, str):
            cmd = t
            i += 1
            if cmd in "Zz":
                if cur is not None:
                    cur[1] = True
                    subs.append(cur)
                    cur = None
                x, y = sx, sy
                last_c = last_q = None
                continue
        elif cmd is None:
            raise ValueError("path data must start with a command")
        up = cmd.upper()
        rel = cmd.islower()
        k = ARGS[up]
        a = toks[i:i + k]
        if len(a) < k or any(isinstance(v, str) for v in a):
            break                   # malformed tail: keep what was parsed
        i += k
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if up == "M":
            x, y = a[0] + ox, a[1] + oy
            sx, sy = x, y
            start(x, y)
            cmd = "l" if rel else "L"           # further pairs are line-tos
            last_c = last_q = None
            continue
        if cur is None:
            start(x, y)
        pts = cur[0]
        if up == "L":
            x, y = a[0] + ox, a[1] + oy
            pts.append((x, y))
            last_c = last_q = None
        elif up == "H":
            x = a[0] + (x if rel else 0.0)
            pts.append((x, y))
            last_c = last_q = None
        elif up == "V":
            y = a[0] + (y if rel else 0.0)
            pts.append((x, y))
            last_c = last_q = None
        elif up == "C":
            c1, c2, e = (a[0] + ox, a[1] + oy), (a[2] + ox, a[3] + oy), (a[4] + ox, a[5] + oy)
            pts += _cubic((x, y), c1, c2, e, seg)
            last_c, last_q = c2, None
            x, y = e
        elif up == "S":
            c1 = (2 * x - last_c[0], 2 * y - last_c[1]) if last_c else (x, y)
            c2, e = (a[0] + ox, a[1] + oy), (a[2] + ox, a[3] + oy)
            pts += _cubic((x, y), c1, c2, e, seg)
            last_c, last_q = c2, None
            x, y = e
        elif up == "Q":
            c1, e = (a[0] + ox, a[1] + oy), (a[2] + ox, a[3] + oy)
            pts += _quad((x, y), c1, e, seg)
            last_q, last_c = c1, None
            x, y = e
        elif up == "T":
            c1 = (2 * x - last_q[0], 2 * y - last_q[1]) if last_q else (x, y)
            e = (a[0] + ox, a[1] + oy)
            pts += _quad((x, y), c1, e, seg)
            last_q, last_c = c1, None
            x, y = e
        elif up == "A":
            e = (a[5] + ox, a[6] + oy)
            pts += _arc((x, y), a[0], a[1], a[2], a[3], a[4], e)
            last_c = last_q = None
            x, y = e
    if cur is not None and len(cur[0]) > 1:
        subs.append(cur)
    out = []
    for pts, closed in subs:
        clean = [pts[0]]
        for p in pts[1:]:
            if abs(p[0] - clean[-1][0]) > 1e-6 or abs(p[1] - clean[-1][1]) > 1e-6:
                clean.append(p)
        if closed and len(clean) > 2 and abs(clean[0][0] - clean[-1][0]) < 1e-6 and abs(clean[0][1] - clean[-1][1]) < 1e-6:
            clean.pop()
        if len(clean) > 1 or closed:
            out.append((clean, closed))
    return out


def polylines(name):
    """Parsed once per icon."""
    p = _parsed.get(name)
    if p is None:
        d = path_of(name)
        p = _parsed[name] = parse_path(d) if d else []
    return p


def _segments(name, size):
    """Line segments in pixels (origin bottom-left, y up) for an icon drawn size × size."""
    k = size / GRID
    segs = []
    for pts, closed in polylines(name):
        q = [(px * k, (GRID - py) * k) for px, py in pts]
        if len(q) == 1:                         # a dot
            q = [q[0], (q[0][0] + 0.01, q[0][1])]
        for i in range(len(q) - 1):
            segs += [q[i], q[i + 1]]
        if closed and len(q) > 2:
            segs += [q[-1], q[0]]
    return segs


_sh = None
_img = None
_tex = {}               # (name, px, stroke) -> GPU texture (white, coverage in alpha): drawn tinted, pixel for pixel
SS = 4                  # supersampling of the icon rasterizer (per axis): 16 coverage samples per pixel
TEX_OK = [True]         # False once the texture path failed on this GPU: the old line drawing takes over


def stroke_px(px):
    """Stroke width in pixels for an icon px wide: the design's 1.75/24, but never under 1.5 px (thinner strokes
    lose contrast and look grey at 12-16 px)."""
    return max(1.5, STROKE * px / GRID)


def _inside(name, px, P):
    """Even-odd inside test of the icon's closed sub-paths for sample points P (pixels, y up)."""
    import numpy as np
    k = px / GRID
    inside = np.zeros(P.shape[0], dtype=bool)
    for pts, closed in polylines(name):
        if not closed or len(pts) < 3:
            continue
        q = np.array([(x * k, (GRID - y) * k) for x, y in pts], dtype=np.float32)
        a, b = q, np.roll(q, -1, axis=0)
        for (ax, ay), (bx, by) in zip(a, b):
            if ay == by:
                continue
            m = ((ay > P[:, 1]) != (by > P[:, 1]))
            xc = ax + (P[:, 1] - ay) * (bx - ax) / (by - ay)
            inside ^= m & (P[:, 0] < xc)
    return inside


def _snap(segs, width):
    """Pixel alignment at small sizes: the coordinate of every horizontal / vertical stroke moves (by at most half
    a pixel) so the stroke covers whole pixels (an odd-ish width centred on a pixel's middle, an even one on a
    pixel edge), and every point on that line moves with it. Curves keep their shape; straight edges stop
    smearing over two half-lit pixel rows."""
    if not segs:
        return segs
    centre = 0.5 if math.floor(width) % 2 == 1 else 0.0
    xs, ys = set(), set()
    for i in range(0, len(segs), 2):
        (ax, ay), (bx, by) = segs[i], segs[i + 1]
        if abs(ax - bx) < 1e-4 and abs(ay - by) > 0.5:
            xs.add(round(ax, 4))
        elif abs(ay - by) < 1e-4 and abs(ax - bx) > 0.5:
            ys.add(round(ay, 4))
    def plan(vals):
        m = {v: math.floor(v - centre + 0.5) + centre for v in vals}
        # lines packed closer than 2.5 px (a dense grid) keep their exact places: snapping would merge them
        srt = sorted(vals)
        if any(0.05 < b - a < 2.5 for a, b in zip(srt, srt[1:])):
            return {}
        return m
    fx, fy = plan(xs), plan(ys)
    out = []
    for x, y in segs:
        out.append((fx.get(round(x, 4), x), fy.get(round(y, 4), y)))
    return out


def raster(name, px, width, fill=False):
    """The icon as a px x px coverage map (numpy float32, row 0 = bottom): each pixel is the mean of SS x SS
    samples, each sample covered by the analytic distance to the nearest stroke (round caps and joins, one union:
    no double-dark joints). None when the icon is unknown."""
    import numpy as np
    segs = _segments(name, float(px))
    if not segs:
        return None
    if px <= 24 and not fill:
        segs = _snap(segs, width)
    a = np.array(segs[0::2], dtype=np.float32)
    b = np.array(segs[1::2], dtype=np.float32)
    n = px * SS
    c = (np.arange(n, dtype=np.float32) + 0.5) / SS
    gx, gy = np.meshgrid(c, c)                      # gy: row = y (bottom up)
    P = np.stack([gx.ravel(), gy.ravel()], 1)
    half = width / 2.0
    best = np.full(P.shape[0], 1e9, dtype=np.float32)
    ab = b - a
    ll = np.maximum((ab * ab).sum(1), 1e-12)
    for i in range(0, len(a), 48):
        A, AB, L = a[i:i + 48], ab[i:i + 48], ll[i:i + 48]
        lo = np.minimum(A, A + AB).min(0) - half - 1      # only samples near this chunk can change
        hi = np.maximum(A, A + AB).max(0) + half + 1
        m = (P[:, 0] >= lo[0]) & (P[:, 0] <= hi[0]) & (P[:, 1] >= lo[1]) & (P[:, 1] <= hi[1])
        if not m.any():
            continue
        Q = P[m]
        ap = Q[:, None, :] - A[None, :, :]
        t = np.clip((ap * AB[None]).sum(2) / L[None], 0.0, 1.0)
        d = ap - t[..., None] * AB[None]
        dd = np.sqrt((d * d).sum(2)).min(1)
        best[m] = np.minimum(best[m], dd)
    cov = np.clip((half - best) * SS + 0.5, 0.0, 1.0)
    if fill:                                    # closed sub-paths filled (the logo)
        cov = np.maximum(cov, _inside(name, px, P).astype(np.float32))
    cov = cov.reshape(n, n)
    return cov.reshape(px, SS, px, SS).mean(axis=(1, 3))


def texture(name, px, width=None, fill=False):
    """The cached GPU texture of an icon at px pixels (built once per icon, size and stroke)."""
    import gpu
    import numpy as np
    w = stroke_px(px) if width is None else width
    key = (name, int(px), round(w * 4) / 4) + (("fill",) if fill else ())
    t = _tex.get(key)
    if t is None:
        if len(_tex) > 1500:
            _tex.clear()
        cov = raster(name, int(px), w, fill)
        if cov is None:
            return None
        rgba = np.ones((int(px), int(px), 4), dtype=np.float32)
        rgba[..., 3] = cov
        buf = gpu.types.Buffer('FLOAT', (rgba.size,), rgba.ravel())
        t = _tex[key] = gpu.types.GPUTexture((int(px), int(px)), format='RGBA8', data=buf)
    return t


def draw(name, x, y, size, col, width=None):
    """Draws icon name in a size x size box whose bottom-left is (x, y). False when there is no such icon.

    The box is snapped to whole pixels and the icon is a pre-rasterised, supersampled texture of exactly that many
    pixels, so every texel lands on one screen pixel: smooth edges, no stair-steps and no resampling blur."""
    global _img
    import gpu
    from gpu_extras.batch import batch_for_shader
    if not has(name) or size <= 0:
        return False
    if TEX_OK[0]:
        try:
            px = max(4, int(round(size)))
            xi, yi = round(x + (size - px) / 2), round(y + (size - px) / 2)
            t = texture(name, px, width)
            if t is None:
                return False
            if _img is None:
                _img = gpu.shader.from_builtin('IMAGE_COLOR')
            gpu.state.blend_set('ALPHA')
            b = batch_for_shader(_img, 'TRI_FAN', {"pos": [(xi, yi), (xi + px, yi), (xi + px, yi + px), (xi, yi + px)],
                                                   "texCoord": [(0, 0), (1, 0), (1, 1), (0, 1)]})
            _img.bind()
            _img.uniform_sampler("image", t)
            _img.uniform_float("color", col)
            b.draw(_img)
            return True
        except Exception as e:          # an old GPU backend: the antialiased lines below
            print("Mako icons: texture path unavailable,", e)
            TEX_OK[0] = False
    return _draw_lines(name, x, y, size, col, width)


def _draw_lines(name, x, y, size, col, width=None):
    global _sh
    import gpu
    from gpu_extras.batch import batch_for_shader
    if width is None:
        width = max(1.2, STROKE * size / GRID)
    key = (name, round(size, 1))
    b = _batches.get(key)
    if b is None:
        if len(_batches) > 4000:
            _batches.clear()
        if _sh is None:
            _sh = gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
        segs = _segments(name, round(size, 1))
        if not segs:
            return False
        b = _batches[key] = batch_for_shader(_sh, 'LINES', {"pos": segs})
    vp = gpu.state.viewport_get()
    gpu.state.blend_set('ALPHA')
    gpu.matrix.push()
    gpu.matrix.translate((x, y))
    _sh.bind()
    _sh.uniform_float("viewportSize", (vp[2], vp[3]))
    _sh.uniform_float("lineWidth", width)
    _sh.uniform_float("color", col)
    b.draw(_sh)
    gpu.matrix.pop()
    return True


_grad_sh = None


def _gradient_shader():
    import gpu
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4', "ModelViewProjectionMatrix")
    info.push_constant('VEC4', "col0")
    info.push_constant('VEC4', "col1")
    info.sampler(0, 'FLOAT_2D', "image")
    iface = gpu.types.GPUStageInterfaceInfo("mako_vgrad_iface")
    iface.smooth('VEC2', "uvInterp")
    info.vertex_in(0, 'VEC2', "pos")
    info.vertex_in(1, 'VEC2', "texCoord")
    info.vertex_out(iface)
    info.fragment_out(0, 'VEC4', "fragColor")
    info.vertex_source("void main() { uvInterp = texCoord; gl_Position = ModelViewProjectionMatrix * vec4(pos, 0.0, 1.0); }")
    info.fragment_source("void main() { float a = texture(image, uvInterp).a; vec4 c = mix(col0, col1, uvInterp.y);"
                         " fragColor = vec4(c.rgb, c.a * a); }")
    return gpu.shader.create_from_info(info)


def draw_gradient(name, x, y, size, c_bottom, c_top, fill=False):
    """An icon in a vertical gradient (the logo), pixel-snapped like draw(). False when it can't be drawn."""
    global _grad_sh
    import gpu
    from gpu_extras.batch import batch_for_shader
    if not has(name) or size <= 0 or not TEX_OK[0]:
        return False
    try:
        px = max(4, int(round(size)))
        xi, yi = round(x + (size - px) / 2), round(y + (size - px) / 2)
        t = texture(name, px, None, fill)
        if t is None:
            return False
        if _grad_sh is None:
            _grad_sh = _gradient_shader()
        gpu.state.blend_set('ALPHA')
        b = batch_for_shader(_grad_sh, 'TRI_FAN', {"pos": [(xi, yi), (xi + px, yi), (xi + px, yi + px), (xi, yi + px)],
                                                   "texCoord": [(0, 0), (1, 0), (1, 1), (0, 1)]})
        _grad_sh.bind()
        _grad_sh.uniform_sampler("image", t)
        _grad_sh.uniform_float("col0", c_bottom)
        _grad_sh.uniform_float("col1", c_top)
        b.draw(_grad_sh)
        return True
    except Exception as e:
        print("Mako icons: gradient icon unavailable,", e)
        return False
