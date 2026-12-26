"""Mako Sheet Rig: one model sheet, cut into views, lined up by landmarks, at real scale, drawn only in its
matching ortho view and never selectable.

Data: Scene.mako_sheet (image, views with their crop / guides / scale / offset, look, depth mode) and a plain
"Mako Sheet" anchor empty that carries the transform (G/S/R, undo, parenting of the meshes built on the sheet).

Placement of a view (all in the anchor's space):
    plane (a, b) = px_size * ( ±scale * (x - pivot.x) + offset.x ,  scale * (y - pivot.y) + offset.y )
    local point  = frame_scale * (a * U + b * V + depth * N) + frame_offset
x, y are image pixels (origin bottom-left). U / V / N are the view's right / up / towards-the-viewer axes.
The frame (frame_scale, frame_offset) is the "Sheet only" scale; the anchor's own scale is "Sheet + Model".
"""


import bpy
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, PointerProperty)
from mathutils import Matrix, Vector

ANCHOR_NAME = "Mako Sheet"
BUILT_KEY = "mako_on_sheet"

VIEW_ITEMS = [('FRONT', "Front", "Seen from −Y (numpad 1)"), ('BACK', "Back", "Seen from +Y (Ctrl numpad 1)"),
              ('RIGHT', "Right", "Seen from +X (numpad 3)"), ('LEFT', "Left", "Seen from −X (Ctrl numpad 3)"),
              ('TOP', "Top", "Seen from +Z (numpad 7)"), ('BOTTOM', "Bottom", "Seen from −Z (Ctrl numpad 7)"),
              ('NONE', "Unused", "Not drawn")]
VIEW_KEYS = [v[0] for v in VIEW_ITEMS if v[0] != 'NONE']
Z_VIEWS = {'FRONT', 'BACK', 'RIGHT', 'LEFT'}          # share Z: lined up by the Top/Bottom bars

# right (U), up (V), towards the viewer (N), in the anchor's space (Blender's numpad views)
BASIS = {
    'FRONT': (Vector((1, 0, 0)), Vector((0, 0, 1)), Vector((0, -1, 0))),
    'BACK': (Vector((-1, 0, 0)), Vector((0, 0, 1)), Vector((0, 1, 0))),
    'RIGHT': (Vector((0, 1, 0)), Vector((0, 0, 1)), Vector((1, 0, 0))),
    'LEFT': (Vector((0, -1, 0)), Vector((0, 0, 1)), Vector((-1, 0, 0))),
    'TOP': (Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))),
    'BOTTOM': (Vector((1, 0, 0)), Vector((0, -1, 0)), Vector((0, 0, -1))),
}
VIEW_COLORS = {'FRONT': (0.62, 0.86, 0.30), 'RIGHT': (0.30, 0.78, 0.92), 'LEFT': (0.30, 0.78, 0.92),
               'BACK': (0.70, 0.52, 0.95), 'TOP': (0.98, 0.62, 0.25), 'BOTTOM': (0.95, 0.45, 0.62),
               'NONE': (0.55, 0.57, 0.60)}
DEPTH_ITEMS = [('BEHIND', "Behind", "Drawn behind everything: never hides your model"),
               ('DEPTH', "Depth", "Hides what is behind its plane, like a real card"),
               ('OVER', "Over", "On top of the model, see-through (x-ray)")]
SCALE_ITEMS = [('SHEET_MODEL', "Sheet + Model", "Scaling the sheet scales the meshes built on it too (S)"),
               ('SHEET_ONLY', "Sheet only", "Scale only the picture around a landmark; meshes stay (Alt+S)")]

# per-viewport hide: area pointers where the sheet is hidden (runtime, like Mako's per-area N state)
hidden_areas = set()
collapsed_areas = set()


def _redraw(self=None, context=None):
    try:
        for win in bpy.context.window_manager.windows:
            for area in win.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()
    except (AttributeError, ReferenceError):
        pass


class MakoSheetView(bpy.types.PropertyGroup):
    view: EnumProperty(name="View", items=VIEW_ITEMS, default='FRONT', update=_redraw)
    image: PointerProperty(name="Image", type=bpy.types.Image,
                           description="This view's own picture (empty: the sheet's picture)", update=_redraw)
    crop: FloatVectorProperty(name="Crop", size=4, default=(0, 0, 1, 1),
                              description="x0, y0, x1, y1 in image pixels (origin bottom-left)", update=_redraw)
    bar_top: FloatProperty(name="Top Bar", default=1.0, description="Top landmark (image px)")
    bar_bottom: FloatProperty(name="Bottom Bar", default=0.0, description="Bottom landmark (image px)")
    center: FloatProperty(name="Center", default=0.5, description="Mirror axis (image px)")
    scale: FloatProperty(name="Scale", default=1.0, min=1e-6, update=_redraw)
    pivot: FloatVectorProperty(name="Pivot", size=2, default=(0, 0), update=_redraw)
    offset: FloatVectorProperty(name="Offset", size=2, default=(0, 0), update=_redraw)
    depth: FloatProperty(name="Depth", default=0.0, subtype='DISTANCE', update=_redraw,
                         description="Distance of this view's plane from the rig origin, towards its viewer")
    flip: BoolProperty(name="Flip", default=False, update=_redraw, description="Mirror left/right")
    show: BoolProperty(name="Show", default=True, update=_redraw)


class MakoSheet(bpy.types.PropertyGroup):
    image: PointerProperty(name="Sheet", type=bpy.types.Image, update=_redraw)
    views: CollectionProperty(type=MakoSheetView)
    anchor: PointerProperty(name="Anchor", type=bpy.types.Object)
    px_size: FloatProperty(name="Pixel Size", default=0.0, min=0.0, precision=6, update=_redraw,
                           description="World length of one aligned pixel (0: not placed yet)")
    frame_scale: FloatProperty(name="Frame Scale", default=1.0, min=1e-6, update=_redraw)
    frame_offset: FloatVectorProperty(name="Frame Offset", size=3, default=(0, 0, 0), update=_redraw)
    scaled: BoolProperty(name="Real Scale", default=False, description="Two points and a real length were given")
    residual: FloatProperty(name="Residual", default=0.0, description="Worst landmark mismatch, % of the height")
    opacity: FloatProperty(name="Opacity", default=0.6, min=0.0, max=1.0, subtype='FACTOR', update=_redraw)
    brightness: FloatProperty(name="Brightness", default=0.0, min=-1.0, max=1.0, update=_redraw)
    contrast: FloatProperty(name="Contrast", default=0.0, min=-1.0, max=1.0, update=_redraw)
    invert: BoolProperty(name="Invert", default=False, update=_redraw)
    depth_mode: EnumProperty(name="Depth", items=DEPTH_ITEMS, default='BEHIND', update=_redraw)
    scale_mode: EnumProperty(name="Scale Mode", items=SCALE_ITEMS, default='SHEET_MODEL', update=_redraw)
    show: BoolProperty(name="Show Sheet", default=True, update=_redraw)
    pack: BoolProperty(name="Pack Images", default=True,
                       description="Keep the pictures inside the .blend (no missing paths)")
    edits: IntProperty(default=0)


def sheet_of(scene):
    return getattr(scene, "mako_sheet", None)


def has_sheet(scene):
    s = sheet_of(scene)
    return s is not None and len(s.views) > 0 and any(v.view != 'NONE' for v in s.views)


def view_image(sheet, item):
    return item.image if item.image is not None else sheet.image


# ---------------------------------------------------------------------------
# Anchor
# ---------------------------------------------------------------------------

def ensure_anchor(context, location=None):
    sh = sheet_of(context.scene)
    a = sh.anchor
    if a is not None and a.name not in context.scene.objects:
        try:
            context.scene.collection.objects.link(a)
        except RuntimeError:
            pass
    if a is None or a.name not in bpy.data.objects:
        a = bpy.data.objects.get(ANCHOR_NAME)
        if a is None or a.type != 'EMPTY':
            a = bpy.data.objects.new(ANCHOR_NAME, None)
            a.empty_display_type = 'PLAIN_AXES'
            a.empty_display_size = 0.25
            a.hide_render = True
            context.scene.collection.objects.link(a)
            a.location = location if location is not None else context.scene.cursor.location
        a["mako_sheet_anchor"] = True
        sh.anchor = a
    return a


def anchor_matrix(scene):
    """World matrix of the rig (identity without an anchor)."""
    sh = sheet_of(scene)
    a = sh.anchor if sh is not None else None
    if a is None:
        return Matrix.Identity(4)
    try:
        return a.matrix_world.copy()
    except ReferenceError:
        return Matrix.Identity(4)


def rig_frame(scene):
    """The rig's location + rotation, without scale (mirror centre, plane origin)."""
    m = anchor_matrix(scene)
    loc, rot, _s = m.decompose()
    return Matrix.Translation(loc) @ rot.to_matrix().to_4x4()


def rig_origin(scene):
    """The rig origin in world space, or None when there's no sheet (Quad Draw's default depth)."""
    if not has_sheet(scene):
        return None
    return anchor_matrix(scene).translation.copy()


def built_on_sheet(scene):
    sh = sheet_of(scene)
    a = sh.anchor if sh is not None else None
    return [o for o in scene.objects if o.get(BUILT_KEY) and o.parent is a and a is not None]


def set_built_on_sheet(obj, anchor, on=True):
    mw = obj.matrix_world.copy()
    if on:
        obj.parent = anchor
        obj.matrix_parent_inverse = anchor.matrix_world.inverted()
        obj[BUILT_KEY] = True
    else:
        obj.parent = None
        if BUILT_KEY in obj:
            del obj[BUILT_KEY]
    obj.matrix_world = mw


# ---------------------------------------------------------------------------
# Placement
# ---------------------------------------------------------------------------

def plane_ab(sheet, item, x, y):
    s = item.scale
    sx = -s if item.flip else s
    return (sheet.px_size * (sx * (x - item.pivot[0]) + item.offset[0]),
            sheet.px_size * (s * (y - item.pivot[1]) + item.offset[1]))


def ab_to_px(sheet, item, a, b):
    """Inverse of plane_ab."""
    s = item.scale
    sx = -s if item.flip else s
    u = sheet.px_size or 1.0
    return (a / u - item.offset[0]) / sx + item.pivot[0], (b / u - item.offset[1]) / s + item.pivot[1]


def frame_apply(sheet, p):
    return p * sheet.frame_scale + Vector(sheet.frame_offset)


def frame_inverse(sheet, p):
    return (Vector(p) - Vector(sheet.frame_offset)) / sheet.frame_scale


def local_point(sheet, item, x, y):
    U, V, N = BASIS[item.view]
    a, b = plane_ab(sheet, item, x, y)
    return frame_apply(sheet, U * a + V * b + N * item.depth)


def view_quad(sheet, item, matrix=None):
    """World corners (bl, br, tr, tl) and UVs of a view's crop. UVs are in the view's image (0..1)."""
    img = view_image(sheet, item)
    w, h = (img.size[0], img.size[1]) if img is not None else (1, 1)
    w, h = max(w, 1), max(h, 1)
    x0, y0, x1, y1 = item.crop
    m = matrix if matrix is not None else Matrix.Identity(4)
    pts = [m @ local_point(sheet, item, x, y) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    uvs = [(x / w, y / h) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]
    return pts, uvs


def view_plane(sheet, item, matrix=None):
    """(point, normal) of a view's plane in world space."""
    m = matrix if matrix is not None else Matrix.Identity(4)
    U, V, N = BASIS[item.view]
    p = m @ frame_apply(sheet, N * item.depth)
    n = (m.to_3x3() @ N).normalized()
    return p, n


def world_to_px(sheet, item, p, matrix=None):
    m = matrix if matrix is not None else Matrix.Identity(4)
    loc = frame_inverse(sheet, m.inverted() @ Vector(p))
    U, V, N = BASIS[item.view]
    return ab_to_px(sheet, item, loc.dot(U), loc.dot(V))


# ---------------------------------------------------------------------------
# Visibility
# ---------------------------------------------------------------------------

VIEW_TOL = 0.9998           # cos of ~1.1°: aligned with an axis


def view_key_for(view_rotation, is_ortho, anchor_rot=None, tol=VIEW_TOL):
    """Which sheet view a viewport shows: its looking direction against the views' normals (in the rig's
    frame). Only orthographic views count; None for perspective or an orbited view."""
    if not is_ortho:
        return None
    d = view_rotation @ Vector((0.0, 0.0, -1.0))      # looking direction
    if anchor_rot is not None:
        d = anchor_rot.to_matrix().inverted() @ d
    d.normalize()
    for k, (U, V, N) in BASIS.items():
        if (-N).dot(d) >= tol:
            return k
    return None


def rv3d_view_key(scene, rv3d):
    if rv3d is None:
        return None
    is_ortho = rv3d.view_perspective == 'ORTHO' or not rv3d.is_perspective
    if rv3d.view_perspective == 'CAMERA':
        is_ortho = False
    rot = anchor_matrix(scene).to_quaternion()
    return view_key_for(rv3d.view_rotation, is_ortho, rot)


def visible_items(scene, rv3d, area=None):
    sh = sheet_of(scene)
    if sh is None or not sh.show or not len(sh.views):
        return []
    if area is not None and area.as_pointer() in hidden_areas:
        return []
    k = rv3d_view_key(scene, rv3d)
    if k is None:
        return []
    return [it for it in sh.views if it.view == k and it.show and view_image(sh, it) is not None]


# ---------------------------------------------------------------------------
# Alignment: Top/Bottom bars (shared Z across Front/Side/Back) -> per-view uniform scale + offset
# ---------------------------------------------------------------------------

def lsq_bars(entries, guides=None):
    """entries: [(view, top_px, bottom_px)]. Least squares: every z-view v maps a guide's pixel height y to
    z = s_v * y + t_v, and a guide has one z in all views. The reference (the first Front, else the first z-view)
    keeps s = 1 with its Bottom bar at z = 0. Returns ({index: (s, t)}, worst residual in % of the reference
    height). guides: {name: {index: y}} (default: the Top and Bottom bars)."""
    import numpy as np
    zs = [i for i, (v, t, b) in enumerate(entries) if v in Z_VIEWS and t - b > 1e-6]
    if not zs:
        return {}, 0.0
    if guides is None:
        guides = {"Top": {i: entries[i][1] for i in zs}, "Bottom": {i: entries[i][2] for i in zs}}
    ref = next((i for i in zs if entries[i][0] == 'FRONT'), zs[0])
    y0 = entries[ref][2]
    H = max(entries[ref][1] - y0, 1e-6)
    others = [i for i in zs if i != ref]
    names = list(guides.keys())
    nu = 2 * len(others) + len(names)
    rows, rhs = [], []
    for gi, g in enumerate(names):
        for vi, y in guides[g].items():
            if vi not in zs:
                continue
            r = [0.0] * nu
            r[2 * len(others) + gi] = -1.0
            if vi == ref:
                rows.append(r); rhs.append(-(y - y0))
            else:
                k = others.index(vi)
                r[2 * k] = y; r[2 * k + 1] = 1.0
                rows.append(r); rhs.append(0.0)
    A = np.array(rows, dtype=float)
    b = np.array(rhs, dtype=float)
    x, *_ = np.linalg.lstsq(A, b, rcond=None)
    err = A @ x - b
    res = float(np.abs(err).max() / H * 100.0) if len(err) else 0.0
    sol = {ref: (1.0, -y0)}
    for k, vi in enumerate(others):
        s = float(x[2 * k])
        sol[vi] = (s, float(x[2 * k + 1])) if s > 1e-9 else (1.0, -entries[vi][2])
    return sol, res


def solve_alignment(sheet, guides=None):
    """Line the views up from their bars (see lsq_bars) and place them; returns the worst residual (%)."""
    entries = [(it.view, it.bar_top, it.bar_bottom) for it in sheet.views]
    sol, res = lsq_bars(entries, guides)
    ref = next((i for i in sol if sol[i] == (1.0, -entries[i][2]) and entries[i][0] == 'FRONT'), None)
    if ref is None and sol:
        ref = min(sol, key=lambda i: abs(sol[i][0] - 1.0))
    for i, it in enumerate(sheet.views):
        if i in sol:
            s, t = sol[i]
            it.scale = s
            it.pivot = (it.center, it.bar_bottom)
            it.offset = (0.0, s * it.bar_bottom + t)
        elif it.view != 'NONE':
            x0, y0_, x1, y1 = it.crop
            it.scale = 1.0
            it.pivot = (it.center, (y0_ + y1) / 2)
            it.offset = (0.0, 0.0)
    if sheet.px_size <= 0.0:
        if ref is not None:
            H = max(sheet.views[ref].bar_top - sheet.views[ref].bar_bottom, 1.0)
        else:
            items = [it for it in sheet.views if it.view != 'NONE']
            H = max([it.crop[3] - it.crop[1] for it in items] + [1.0])
        sheet.px_size = default_height(bpy.context.scene) / H
    sheet.residual = res
    _redraw()
    return res


def default_height(scene):
    """How tall the sheet lands before a real length is given: 2 units (Mako's classic size), 1.75 m in
    real-scale scenes (a person)."""
    try:
        from .measure import real_unit
        return 1.75 if real_unit(scene) is not None else 2.0
    except Exception:
        return 2.0


# ---------------------------------------------------------------------------
# Scale
# ---------------------------------------------------------------------------

def scale_frame(sheet, k, pivot_local):
    """Sheet only: scale the picture by k around a point (anchor space); meshes don't move."""
    q = Vector(pivot_local)
    sheet.frame_scale = sheet.frame_scale * k
    sheet.frame_offset = Vector(sheet.frame_offset) * k + q * (1.0 - k)


def scale_anchor(anchor, k, pivot_world, base=None):
    """Sheet + Model: scale the rig anchor by k around a world point; the meshes built on the sheet follow."""
    loc0, sc0 = base if base is not None else (anchor.location.copy(), anchor.scale.copy())
    p = Vector(pivot_world)
    if anchor.parent is not None:
        p = anchor.parent.matrix_world.inverted() @ p
    anchor.scale = sc0 * k
    anchor.location = p + (loc0 - p) * k


def real_scale(context, p1, p2, length):
    """Two picked points (world) and their real length: scale so they are `length` apart, p1 fixed. With meshes
    built on the sheet and Sheet + Model, the anchor scales (they follow); otherwise only the picture."""
    sh = sheet_of(context.scene)
    d = (Vector(p2) - Vector(p1)).length
    if d < 1e-12 or length <= 0:
        return False
    k = length / d
    if sh.scale_mode == 'SHEET_MODEL' and built_on_sheet(context.scene) and sh.anchor is not None:
        scale_anchor(sh.anchor, k, p1)
    else:
        m = anchor_matrix(context.scene)
        scale_frame(sh, k, m.inverted() @ Vector(p1))
    sh.scaled = True
    _redraw()
    return True


def bake_scale(context):
    """Apply the anchor's scale: the meshes built on the sheet get it in their data (History bases, step
    distances and Bevel widths too), the anchor goes back to 1 and the picture keeps its size."""
    sh = sheet_of(context.scene)
    a = sh.anchor
    if a is None:
        return 0.0
    s = a.scale
    k = (abs(s.x) * abs(s.y) * abs(s.z)) ** (1.0 / 3.0)
    if abs(k - 1.0) < 1e-9:
        return 1.0
    kids = built_on_sheet(context.scene)
    world = {o.name: o.matrix_world.copy() for o in kids}
    a.scale = (1.0, 1.0, 1.0)
    sh.frame_scale *= k
    sh.frame_offset = Vector(sh.frame_offset) * k
    context.view_layer.update()
    S = Matrix.Scale(k, 4)
    done = set()
    kid_names = {o.name for o in kids}
    for o in kids:
        if o.type != 'MESH':
            o.matrix_world = world[o.name]          # only meshes can take the scale into their data
            continue
        users = [u for u in bpy.data.objects if u.data is o.data]
        if any(u.name not in kid_names for u in users):
            o.data = o.data.copy()                  # a linked duplicate off the sheet keeps its own size
        _bake_object(o, k, S, done)
        o.matrix_world = world[o.name] @ Matrix.Scale(1.0 / k, 4)
        # keep the parenting relation: re-derive the parent inverse for the new world matrix
    context.view_layer.update()
    _redraw()
    return k


def _bake_object(o, k, S, done):
    from . import history as H
    if o.type == 'MESH' and o.data.name not in done:
        done.add(o.data.name)
        hist = getattr(o, "modpro_hist", None)
        has_hist = hist is not None and (hist.base_mesh is not None or len(hist.steps))
        if has_hist:
            prev = H._guard
            H._guard = True
            try:
                for st in hist.steps:
                    for name, prop in H.STEP_FIELDS.items():
                        kw = getattr(prop, "keywords", {})
                        if kw.get("subtype") == 'DISTANCE':
                            try:
                                setattr(st, name, getattr(st, name) * k)
                            except (AttributeError, TypeError):
                                pass
                H.transform_bases(o, S)
                H.clear_cache(o)
            finally:
                H._guard = prev
        o.data.transform(S)
        o.data.update()
    for m in o.modifiers:
        if m.type == 'BEVEL' and m.offset_type != 'PERCENT':
            m.width *= k
        elif m.type == 'SOLIDIFY':
            m.thickness *= k
        elif m.type == 'WELD':
            m.merge_threshold *= k


# ---------------------------------------------------------------------------
# Building a sheet
# ---------------------------------------------------------------------------

def pad_box(box, w, h, pad=None):
    x0, y0, x1, y1 = box
    p = pad if pad is not None else max(4.0, 0.04 * max(x1 - x0, y1 - y0))
    return (max(0.0, x0 - p), max(0.0, y0 - p), min(float(w), x1 + p), min(float(h), y1 + p))


def set_views(sheet, boxes, names, image=None):
    """Replace the views with these tight boxes: crop padded, bars on the drawing's top/bottom, centre in the
    middle."""
    img = image or sheet.image
    w, h = (img.size[0], img.size[1]) if img is not None else (1, 1)
    sheet.views.clear()
    for box, name in zip(boxes, names):
        it = sheet.views.add()
        it.view = name
        it.crop = pad_box(box, w, h)
        it.bar_bottom, it.bar_top = float(box[1]), float(box[3])
        it.center = (box[0] + box[2]) / 2.0
        if image is not None and image is not sheet.image:
            it.image = image


def detect(sheet, image=None):
    from . import sheet_detect as D
    img = image or sheet.image
    arr = D.image_array(img)
    boxes = D.detect_boxes(arr)
    if not boxes and img is not None:
        boxes = [(0, 0, img.size[0], img.size[1])]
    names = D.guess_views(boxes, img.filepath or img.name if img is not None else "")
    return boxes, names


def new_sheet(context, image, location=None, detect_views=True):
    """Start a sheet from an image: anchor at the 3D cursor, views auto-detected and aligned."""
    sh = sheet_of(context.scene)
    sh.image = image
    if sh.pack and image is not None and image.packed_file is None and image.source == 'FILE':
        try:
            image.pack()
        except RuntimeError:
            pass
    if image is not None:
        image.use_fake_user = False
    sh.px_size = 0.0
    sh.frame_scale = 1.0
    sh.frame_offset = (0, 0, 0)
    sh.scaled = False
    ensure_anchor(context, location)
    if detect_views:
        boxes, names = detect(sh, image)
        set_views(sh, boxes, names)
    solve_alignment(sh)
    sh.edits += 1
    return sh


# ---------------------------------------------------------------------------
# Migration of the old references (refs.py image empties)
# ---------------------------------------------------------------------------

def migrate_refs(context, remove=True):
    """Turn the old reference empties into sheet views that land exactly where the empties were."""
    from .refs import REF_KEY
    refs_ = [o for o in bpy.data.objects if o.get(REF_KEY) and o.type == 'EMPTY' and o.data is not None]
    if not refs_:
        return 0
    sh = sheet_of(context.scene)
    a = ensure_anchor(context, location=Vector((0, 0, 0)))
    if not len(sh.views):
        sh.image = refs_[0].data
        sh.px_size = 0.0
    am = a.matrix_world
    made = 0
    unit = None
    for r in refs_:
        view = r[REF_KEY] if r[REF_KEY] in BASIS else 'FRONT'
        img = r.data
        w, h = max(img.size[0], 1), max(img.size[1], 1)
        mw = r.matrix_world
        sz = r.empty_display_size
        nx, ny = (1.0, h / w) if w >= h else (w / h, 1.0)
        ox, oy = r.empty_image_offset

        def corner(px, py):
            lx = (ox + px / w) * nx * sz
            ly = (oy + py / h) * ny * sz
            return frame_inverse(sh, am.inverted() @ (mw @ Vector((lx, ly, 0.0))))

        c00, c10, c01 = corner(0, 0), corner(w, 0), corner(0, h)
        U, V, N = BASIS[view]
        it = sh.views.add()
        it.view = view
        if img is not sh.image:
            it.image = img
        it.crop = (0, 0, w, h)
        it.bar_bottom, it.bar_top, it.center = 0.0, float(h), w / 2.0
        world_per_px = (c01 - c00).length / h
        if unit is None:
            unit = sh.px_size if sh.px_size > 0 else world_per_px
            sh.px_size = unit
        it.scale = world_per_px / unit
        it.flip = (c10 - c00).dot(U) < 0
        it.pivot = (0.0, 0.0)
        it.offset = (c00.dot(U) / unit, c00.dot(V) / unit)
        it.depth = c00.dot(N)
        img_name = img.name
        if sh.pack and img.packed_file is None and img.source == 'FILE':
            try:
                img.pack()
            except RuntimeError:
                pass
        if remove:
            bpy.data.objects.remove(r)
            img = bpy.data.images.get(img_name)
        made += 1
    sh.scaled = True          # the old references were already placed at their size
    sh.edits += 1
    _redraw()
    return made


# ---------------------------------------------------------------------------
# Image helpers
# ---------------------------------------------------------------------------

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".exr", ".hdr", ".tga"}


def load_image(path):
    img = bpy.data.images.load(path, check_existing=True)
    return img


def register():
    bpy.utils.register_class(MakoSheetView)
    bpy.utils.register_class(MakoSheet)
    bpy.types.Scene.mako_sheet = PointerProperty(type=MakoSheet)


def unregister():
    try:
        del bpy.types.Scene.mako_sheet
    except AttributeError:
        pass
    for c in (MakoSheet, MakoSheetView):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
