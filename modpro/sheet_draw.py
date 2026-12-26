"""Mako Sheet Rig: GPU drawing of the sheet views (POST_VIEW) and the small per-viewport Sheet HUD (POST_PIXEL).

Depth modes (all drawn in POST_VIEW, against the scene's depth buffer):
- Behind: the quad is pushed onto the far plane and depth-tested LESS_EQUAL, so it only shows where nothing was
  drawn (an emulation of PRE_VIEW that doesn't depend on how the draw engine treats PRE_VIEW callbacks);
- Depth: depth-tested at its real plane (hides what is behind it, like a card);
- Over: no depth test, alpha on top (x-ray-like).
"""

import math

import bpy
import blf
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix

from . import sheet as S

MAX_TEX = 4096
OVER_FACTOR = 0.6        # Over is see-through: the model under it must stay readable at any opacity
_handles = []
_tex_cache = {}          # image pointer -> (signature, GPUTexture)
_shader = [None]
_fallback = [None]

VERT = """
void main()
{
    uvInterp = texCoord;
    vec4 p = viewProjectionMatrix * vec4(pos, 1.0);
    if (farPlane > 0.5) {
        p.z = p.w * 0.999999;
    }
    gl_Position = p;
}
"""

FRAG = """
void main()
{
    vec4 c = texture(image, uvInterp);
    vec3 rgb = c.rgb;
    if (invert > 0.5) {
        rgb = vec3(1.0) - rgb;
    }
    rgb = (rgb - 0.5) * (1.0 + contrast) + 0.5 + brightness * 0.5;
    FragColor = vec4(clamp(rgb, 0.0, 1.0), c.a * opacity);
}
"""


def shader():
    if _shader[0] is None:
        try:
            iface = gpu.types.GPUStageInterfaceInfo("mako_sheet_iface")
            iface.smooth('VEC2', "uvInterp")
            info = gpu.types.GPUShaderCreateInfo()
            info.push_constant('MAT4', "viewProjectionMatrix")
            info.push_constant('FLOAT', "opacity")
            info.push_constant('FLOAT', "brightness")
            info.push_constant('FLOAT', "contrast")
            info.push_constant('FLOAT', "invert")
            info.push_constant('FLOAT', "farPlane")
            info.sampler(0, 'FLOAT_2D', "image")
            info.vertex_in(0, 'VEC3', "pos")
            info.vertex_in(1, 'VEC2', "texCoord")
            info.vertex_out(iface)
            info.fragment_out(0, 'VEC4', "FragColor")
            info.vertex_source(VERT)
            info.fragment_source(FRAG)
            _shader[0] = gpu.shader.create_from_info(info)
        except Exception as e:          # never break the viewport: fall back to the built-in image shader
            print("Mako Sheet: custom shader failed, using IMAGE_COLOR:", e)
            _shader[0] = False
    return _shader[0]


def texture(image):
    """GPU texture of an image, downscaled to at most MAX_TEX px (cached)."""
    if image is None:
        return None
    try:
        key = image.as_pointer()
        w, h = image.size
    except ReferenceError:
        return None
    if w == 0 or h == 0:
        return None
    sig = (image.name, w, h, image.filepath_raw, bool(image.packed_file), image.is_dirty)
    hit = _tex_cache.get(key)
    if hit is not None and hit[0] == sig:
        return hit[1]
    tex = None
    try:
        if max(w, h) <= MAX_TEX:
            tex = gpu.texture.from_image(image)
        else:
            tex = _downscaled(image, w, h)
    except Exception as e:
        print("Mako Sheet: texture failed:", e)
        tex = None
    if len(_tex_cache) > 16:
        _tex_cache.clear()
    _tex_cache[key] = (sig, tex)
    return tex


def _downscaled(image, w, h):
    import numpy as np
    f = int(math.ceil(max(w, h) / MAX_TEX))
    a = np.empty(w * h * 4, dtype=np.float32)
    image.pixels.foreach_get(a)
    a = a.reshape(h, w, 4)
    hh, ww = h // f, w // f
    a = a[:hh * f, :ww * f].reshape(hh, f, ww, f, 4).mean(axis=(1, 3))
    if not image.is_float and image.colorspace_settings.name in {'sRGB', 'Filmic sRGB', 'AgX Base sRGB'}:
        rgb = a[:, :, :3]
        a[:, :, :3] = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    buf = gpu.types.Buffer('FLOAT', ww * hh * 4, a.astype(np.float32).ravel())
    return gpu.types.GPUTexture((ww, hh), format='RGBA16F', data=buf)


def clear_cache():
    _tex_cache.clear()


def draw_item(sh, item, matrix, vp, mode):
    """Draw one view's crop. vp: the view-projection matrix."""
    tex = texture(S.view_image(sh, item))
    if tex is None:
        return False
    pts, uvs = S.view_quad(sh, item, matrix)
    sd = shader()
    gpu.state.blend_set('ALPHA')
    gpu.state.depth_mask_set(False)
    gpu.state.face_culling_set('NONE')
    if mode == 'OVER':
        gpu.state.depth_test_set('NONE')
    else:
        gpu.state.depth_test_set('LESS_EQUAL')
    idx = ((0, 1, 2), (0, 2, 3))
    if sd:
        batch = batch_for_shader(sd, 'TRIS', {"pos": pts, "texCoord": uvs}, indices=idx)
        sd.bind()
        sd.uniform_float("viewProjectionMatrix", vp)
        sd.uniform_float("opacity", sh.opacity * (OVER_FACTOR if mode == 'OVER' else 1.0))
        sd.uniform_float("brightness", sh.brightness)
        sd.uniform_float("contrast", sh.contrast)
        sd.uniform_float("invert", 1.0 if sh.invert else 0.0)
        sd.uniform_float("farPlane", 1.0 if mode == 'BEHIND' else 0.0)
        sd.uniform_sampler("image", tex)
        batch.draw(sd)
    else:
        if _fallback[0] is None:
            _fallback[0] = gpu.shader.from_builtin('IMAGE_COLOR')
        fs = _fallback[0]
        batch = batch_for_shader(fs, 'TRIS', {"pos": pts, "texCoord": uvs}, indices=idx)
        fs.bind()
        fs.uniform_float("color", (1, 1, 1, sh.opacity))
        fs.uniform_sampler("image", tex)
        with gpu.matrix.push_pop():
            gpu.matrix.load_matrix(Matrix.Identity(4))
            gpu.matrix.load_projection_matrix(vp)
            batch.draw(fs)
    gpu.state.depth_test_set('NONE')
    gpu.state.depth_mask_set(True)
    gpu.state.blend_set('NONE')
    return True


def draw_views(scene, rv3d, area=None, vp=None):
    """Every view that belongs to this viewport. Returns how many were drawn."""
    sh = S.sheet_of(scene)
    items = S.visible_items(scene, rv3d, area)
    if not items:
        return 0
    m = S.anchor_matrix(scene)
    vp = vp if vp is not None else rv3d.perspective_matrix
    n = 0
    for it in items:
        if draw_item(sh, it, m, vp, sh.depth_mode):
            n += 1
    return n


def _draw_view_cb():
    try:
        ctx = bpy.context
        if not S.has_sheet(ctx.scene):
            return
        draw_views(ctx.scene, ctx.region_data, ctx.area)
    except Exception as e:  # never break the viewport
        print("Mako Sheet draw:", e)


# ---------------------------------------------------------------------------
# Sheet HUD (top-left pill, one per viewport)
# ---------------------------------------------------------------------------

BG = (0.085, 0.09, 0.10, 0.90)
SEG = (0.17, 0.18, 0.20, 1.0)
SEG_ON = (0.32, 0.34, 0.38, 1.0)
TXT = (0.93, 0.94, 0.96, 1.0)
MUTED = (0.60, 0.62, 0.66, 1.0)
AMBER = (0.98, 0.70, 0.25, 1.0)
GREEN = (0.45, 0.85, 0.45, 1.0)
DEPTH_SHORT = {'BEHIND': "Behind", 'DEPTH': "Depth", 'OVER': "Over"}


def ui_scale():
    """Interface scale (system.ui_scale is 0 without a window: fall back to the preference)."""
    try:
        p = bpy.context.preferences
        return p.system.ui_scale or p.view.ui_scale or 1.0
    except AttributeError:
        return 1.0


def _tw(s, size):
    blf.size(0, size)
    return blf.dimensions(0, s)[0]


def _left_inset(area, region):
    """Width taken by the toolbar when it overlaps the viewport."""
    try:
        if not bpy.context.preferences.system.use_region_overlap:
            return 0.0
        for r in area.regions:
            if r.type == 'TOOLS' and r.width > 1 and r.x <= region.x + 2:
                return float(r.width)
    except (AttributeError, ReferenceError):
        pass
    return 0.0


def hud_layout(region_w, region_h, s, view_key, hidden, collapsed, sh, left=0.0, top_gap=None):
    """[(kind, x, y, w, h, label)] of the HUD pieces, pill box first. kind: PILL, CHIP, EYE, OPACITY, DEPTH_<M>,
    SCALE, EDIT, UNSCALED, RESIDUAL. Collapsed (chip + eye) when asked, in a view that shows no sheet view
    (perspective, orbited) and when the full pill doesn't fit the viewport."""
    if not collapsed and view_key is not None:
        full = _hud_layout(region_w, region_h, s, view_key, False, sh, left, top_gap)
        if full[0][1] + full[0][3] <= region_w - 8 * s:
            return full
    return _hud_layout(region_w, region_h, s, view_key, True, sh, left, top_gap)


def _hud_layout(region_w, region_h, s, view_key, collapsed, sh, left, top_gap):
    fs = 11 * s
    h = 24 * s
    pad = 4 * s
    gap = 3 * s
    top_gap = top_gap if top_gap is not None else 58 * s       # below the view name / Blender's text info
    x0 = left + 10 * s
    y = region_h - top_gap - h
    items = []
    x = x0 + pad
    ih = h - 2 * pad
    iy = y + pad
    label = view_key.title() if view_key else "Sheet · ortho views"
    cw = _tw(label, fs) + 26 * s
    items.append(("CHIP", x, iy, cw, ih, label))
    x += cw + gap
    items.append(("EYE", x, iy, ih + 6 * s, ih, ""))
    x += ih + 6 * s + gap
    if not collapsed:
        ow = 74 * s
        items.append(("OPACITY", x, iy, ow, ih, f"{round(sh.opacity * 100)}%"))
        x += ow + gap * 2
        for m in ('BEHIND', 'DEPTH', 'OVER'):
            w = _tw(DEPTH_SHORT[m], fs) + 14 * s
            items.append(("DEPTH_" + m, x, iy, w, ih, DEPTH_SHORT[m]))
            x += w
        x += gap * 2
        lab = "Sheet + Model" if sh.scale_mode == 'SHEET_MODEL' else "Sheet only"
        w = _tw(lab, fs) + 16 * s
        items.append(("SCALE", x, iy, w, ih, lab))
        x += w + gap
        w = _tw("Edit", fs) + 18 * s
        items.append(("EDIT", x, iy, w, ih, "Edit"))
        x += w + gap
        if not sh.scaled:
            w = _tw("Unscaled", fs) + 16 * s
            items.append(("UNSCALED", x, iy, w, ih, "Unscaled"))
            x += w + gap
        if sh.residual > 0.5:
            lab = f"{sh.residual:.1f} %"
            w = _tw(lab, fs) + 16 * s
            items.append(("RESIDUAL", x, iy, w, ih, lab))
            x += w + gap
    x += pad - gap
    pill = ("PILL", x0, y, x - x0, h, "")
    return [pill] + items


def hud_state(context, area, region, rv3d):
    sh = S.sheet_of(context.scene)
    key = S.rv3d_view_key(context.scene, rv3d)
    hidden = (area is not None and area.as_pointer() in S.hidden_areas) or not sh.show
    collapsed = area is not None and area.as_pointer() in S.collapsed_areas
    return sh, key, hidden, collapsed


def hud_items(context, area, region, rv3d):
    sh, key, hidden, collapsed = hud_state(context, area, region, rv3d)
    return hud_layout(region.width, region.height, ui_scale(), key, hidden, collapsed, sh,
                      _left_inset(area, region) if area is not None else 0.0)


def hud_hit(items, mx, my):
    for it in items[1:]:
        k, x, y, w, h, _l = it
        if x <= mx <= x + w and y <= my <= y + h:
            return it
    k, x, y, w, h, _l = items[0]
    if x <= mx <= x + w and y <= my <= y + h:
        return items[0]
    return None


def _aa_line(x0, y0, x1, y1, wd, col):
    from .hud import _fill_aa
    dx, dy = x1 - x0, y1 - y0
    ln = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / ln * wd / 2, dx / ln * wd / 2          # left normal: the quad below is counter-clockwise
    _fill_aa([(x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny), (x0 + nx, y0 + ny)], col)


def _circle(cx, cy, r, col, n=24):
    from .hud import _fill_aa
    _fill_aa([(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n)], col)


def _eye(cx, cy, w, col, shut, bg):
    """An eye: almond outline + pupil; struck through when hidden."""
    from .hud import _fill_aa
    hw, hh = w / 2, w * 0.30
    n = 14
    # counter-clockwise: bottom arc left->right then top arc right->left
    ccw = [(cx - hw + 2 * hw * i / n, cy - hh * math.sin(math.pi * i / n)) for i in range(n + 1)] + \
          [(cx + hw - 2 * hw * i / n, cy + hh * math.sin(math.pi * i / n)) for i in range(1, n)]
    _fill_aa(ccw, col)
    inner = [(cx + (x - cx) * 0.78, cy + (y - cy) * 0.62) for x, y in ccw]
    _fill_aa(inner, bg)
    _circle(cx, cy, hh * 0.62, col)
    if shut:
        _aa_line(cx - hw * 0.95, cy - hh * 1.35, cx + hw * 0.95, cy + hh * 1.35, max(1.6, w * 0.14), bg)
        _aa_line(cx - hw * 0.85, cy - hh * 1.2, cx + hw * 0.85, cy + hh * 1.2, max(1.2, w * 0.09), col)


def draw_hud_into(context, area, region, rv3d, hover=None):
    from .hud import rrect
    sh, key, hidden, collapsed = hud_state(context, area, region, rv3d)
    s = ui_scale()
    items = hud_layout(region.width, region.height, s, key, hidden, collapsed, sh,
                       _left_inset(area, region) if area is not None else 0.0)
    fs = 11 * s
    gpu.state.blend_set('ALPHA')
    _k, px, py, pw, ph, _l = items[0]
    rrect(px, py, pw, ph, ph / 2, BG)
    depth_items = [it for it in items if it[0].startswith("DEPTH_")]
    if depth_items:
        d0, d1 = depth_items[0], depth_items[-1]
        rrect(d0[1], d0[2], d1[1] + d1[3] - d0[1], d0[4], d0[4] / 2, SEG)
    for kind, x, y, w, h, label in items[1:]:
        hov = hover == kind
        if kind == "CHIP":
            col = S.VIEW_COLORS.get(key or 'NONE')
            rrect(x, y, w, h, h / 2, (col[0] * 0.28, col[1] * 0.28, col[2] * 0.28, 1.0) if key else SEG)
            _circle(x + 9 * s, y + h / 2, 3.2 * s, (*col, 1.0) if key else MUTED)
            _text(x + 17 * s, y + h / 2, label, fs, TXT if key else MUTED)
        elif kind == "EYE":
            if hov:
                rrect(x, y, w, h, h / 2, SEG_ON)
            _eye(x + w / 2, y + h / 2, h * 0.78, TXT if not hidden else MUTED, hidden, BG if not hov else SEG_ON)
        elif kind == "OPACITY":
            rrect(x, y, w, h, h / 2, SEG)
            fw = max(h, w * sh.opacity)
            rrect(x, y, fw, h, h / 2, (0.36, 0.40, 0.46, 1.0) if not hov else (0.44, 0.48, 0.55, 1.0))
            _text(x + w / 2, y + h / 2, label, fs, TXT, center=True)
        elif kind.startswith("DEPTH_"):
            on = sh.depth_mode == kind[6:]
            if on:
                rrect(x + 1 * s, y + 1 * s, w - 2 * s, h - 2 * s, (h - 2 * s) / 2, SEG_ON)
            elif hov:
                rrect(x + 1 * s, y + 1 * s, w - 2 * s, h - 2 * s, (h - 2 * s) / 2, (0.24, 0.25, 0.28, 1.0))
            _text(x + w / 2, y + h / 2, label, fs, TXT if on else MUTED, center=True)
        elif kind in {"SCALE", "EDIT"}:
            rrect(x, y, w, h, h / 2, SEG_ON if hov else SEG)
            _text(x + w / 2, y + h / 2, label, fs, TXT, center=True)
        elif kind in {"UNSCALED", "RESIDUAL"}:
            rrect(x, y, w, h, h / 2, (AMBER[0] * 0.30, AMBER[1] * 0.30, AMBER[2] * 0.22, 1.0) if not hov
                  else (AMBER[0] * 0.42, AMBER[1] * 0.42, AMBER[2] * 0.30, 1.0))
            _text(x + w / 2, y + h / 2, label, fs, AMBER, center=True)
    gpu.state.blend_set('NONE')
    return items


def _text(x, y, s_, size, col, center=False):
    blf.size(0, size)
    w, _h = blf.dimensions(0, s_)
    hh = blf.dimensions(0, "Hg")[1]
    if center:
        x -= w / 2
    blf.position(0, round(x), round(y - hh * 0.32), 0)
    blf.color(0, *col)
    blf.draw(0, s_)
    gpu.state.blend_set('ALPHA')


_hover = {}


def _draw_hud_cb():
    try:
        ctx = bpy.context
        if not S.has_sheet(ctx.scene) or ctx.region_data is None:
            return
        area, region = ctx.area, ctx.region
        if region.width < 220 or region.height < 120:
            return
        from . import sheet_editor as E
        if E.active_area[0] == area.as_pointer():
            return                       # the split editor covers this viewport
        draw_hud_into(ctx, area, region, ctx.region_data, _hover.get(region.as_pointer()))
    except Exception as e:
        print("Mako Sheet HUD:", e)


def register():
    _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw_view_cb, (), 'WINDOW', 'POST_VIEW'))
    _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw_hud_cb, (), 'WINDOW', 'POST_PIXEL'))


def unregister():
    for h in _handles:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
        except (ValueError, RuntimeError):
            pass
    _handles.clear()
    _tex_cache.clear()
    _shader[0] = None
