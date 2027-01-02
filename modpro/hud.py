# Mako Mesh — The adjust balloon: live parameters floating next to the geometry
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Adjust balloon: a floating box next to the geometry with the parameters that
can still change (a recent Edit Mode action, a procedural part, modifiers).

Drag values sideways (Shift = fine), click the boxes to turn things
on/off, use the wheel over a value, drag the title to move it and
use the "-" button to collapse it.
"""

import time
from math import radians, degrees

import blf
import bmesh
import bpy
import gpu
from bpy_extras.view3d_utils import location_3d_to_region_2d
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

from . import tweak as tw
from .icons import SECTIONS

_running = False
_start_pending = False
_draw_handle = None
_layout = {}  # region pointer -> dict of rectangles (window coordinates)

KIND_TITLES = {
    'CUBE': "Cube", 'PLANE': "Plane", 'CYLINDER': "Cylinder", 'SPHERE': "Sphere", 'TORUS': "Torus",
    'SPRING': "Spring", 'MONKEY': "Suzanne", 'SLOT': "Slot", 'BOLT': "Bolt", 'NUT': "Nut", 'RIVET': "Rivet", 'VENT': "Vent",
    'C_RECT': "Rectangle", 'C_CIRCLE': "Circle", 'C_POLY': "Polygon", 'C_LINE': "Line",
}
PROC_FIELDS = {
    'CUBE': [("size_x", "X"), ("size_y", "Y"), ("size_z", "Z"), ("seg_x", "Segs X"), ("seg_y", "Segs Y"),
             ("seg_z", "Segs Z")],
    'PLANE': [("size_x", "X"), ("size_y", "Y"), ("seg_x", "Segs X"), ("seg_y", "Segs Y")],
    'CYLINDER': [("radius", "Radius"), ("radius_top", "Top Radius"), ("height", "Height"),
                 ("segments", "Segments"), ("seg_height", "Height Segs")],
    'SPHERE': [("radius", "Radius"), ("segments", "Segments"), ("rings", "Rings")],
    'TORUS': [("radius", "Radius"), ("minor_radius", "Thickness"), ("segments", "Segments"),
              ("minor_segments", "Section")],
    'MONKEY': [("size_x", "Width")],
    'SPRING': [("radius", "Radius"), ("minor_radius", "Wire"), ("turns", "Turns"), ("height", "Height"),
               ("segments", "Segs/Turn")],
    'SLOT': [("size_x", "Length"), ("size_y", "Width"), ("height", "Height"), ("segments", "Segments")],
    'BOLT': [("head_type", "Head"), ("radius", "Radius"), ("height", "Height"), ("shaft_length", "Shaft")],
    'NUT': [("radius", "Radius"), ("minor_radius", "Hole"), ("height", "Height")],
    'RIVET': [("radius", "Radius"), ("height", "Height"), ("segments", "Segments"), ("rings", "Rings")],
    'VENT': [("size_x", "Width"), ("size_y", "Depth"), ("height", "Height"), ("bars", "Bars"),
             ("frame", "Frame")],
    'C_RECT': [("size_x", "Width"), ("size_y", "Height"), ("corner_radius", "Corner Radius"),
               ("corner_blend", "Blend"), ("corner_segments", "Corner Segs"),
               ("round_tl", "↖ Corner"), ("round_tr", "↗ Corner"), ("round_bl", "↙ Corner"), ("round_br", "↘ Corner")],
    'C_POLY': [("sides", "Sides"), ("radius", "Radius"), ("corner_radius", "Corners")],
    'C_CIRCLE': [("radius", "Radius"), ("segments", "Segments")],
    'C_LINE': [("size_x", "Length"), ("side_divisions", "Divisions")],
}
# drawn shapes (Create › Draw a shape): their size, resolution and solid settings, editable later
_SOLID = [("depth", "Height"), ("height_cuts", "Height Cuts"), ("subdiv", "Subdivision"), ("caps", "Caps")]
SHAPE_FIELDS = {
    'POLY': [("edge_cuts", "Side Points"), ("corner", "Round Corners")],
    'RECT': [("width", "Width"), ("height", "Length"), ("corner", "Round Corners"), ("edge_cuts", "Side Points")],
    'CIRCLE': [("radius", "Radius"), ("sides", "Segments")],
    'NGON': [("sides", "Sides"), ("radius", "Radius"), ("corner", "Round Corners"), ("edge_cuts", "Side Points")],
    'ELLIPSE': [("width", "Width"), ("height", "Length"), ("sides", "Segments")],
    'STAR': [("sides", "Points"), ("radius", "Radius"), ("inner", "Inner Radius")],
    'DONUT': [("radius", "Radius"), ("inner", "Hole"), ("sides", "Segments")],
    'EGG': [("radius", "Radius"), ("inner", "Pointed"), ("sides", "Segments")],
    'FREEHAND': [("resample", "Points")],
    'ARC': [("radius", "Radius"), ("sides", "Segments"), ("closed", "Closed"), ("sweep", "Sweep")],
    'LINE': [("edge_cuts", "Side Points"), ("closed", "Closed")],
    'HELIX': [("radius", "Radius"), ("turns", "Turns"), ("helix_height", "Height"), ("sides", "Points/Turn")],
    'TEXT': [("radius", "Size")],
}


def shape_rows(obj):
    """(title, rows) of a drawn shape's balloon, or (None, [])."""
    sh = getattr(obj, "modpro_shape", None)
    if sh is None or not sh.is_shape:
        return None, []
    rows = [(sh, p, l) for p, l in SHAPE_FIELDS.get(sh.kind, [])
            if not (p == "sweep" and sh.closed)]
    if obj.type == 'MESH':
        rows += [(sh, p, l) for p, l in _SOLID]
    title = {'NGON': "N-gon"}.get(sh.kind, sh.kind.title())
    return title, rows


MOD_FIELDS = {
    'BEVEL': [("width", "Bevel"), ("segments", "Bevel Segs")],
    'ARRAY': [("count", "Copies")],
    'SIMPLE_DEFORM': [("angle", "Angle")],
    'SOLIDIFY': [("thickness", "Thickness")],
    'SUBSURF': [("levels", "Subdivision")],
    'DECIMATE': [("ratio", "Ratio")],
}
MOD_FIELDS.update({
    'MIRROR': [("use_bisect_axis", "Bisect")],
    'SMOOTH': [("factor", "Factor"), ("iterations", "Repeat")],
    'CORRECTIVE_SMOOTH': [("factor", "Factor"), ("iterations", "Repeat")],
    'LAPLACIANSMOOTH': [("lambda_factor", "Factor"), ("iterations", "Repeat")],
    'DISPLACE': [("strength", "Strength")],
    'WELD': [("merge_threshold", "Distance")],
    'REMESH': [("voxel_size", "Voxel Size")],
    'MULTIRES': [("levels", "Viewport Levels")],
    'WEIGHTED_NORMAL': [("weight", "Weight")],
    'CAST': [("factor", "Factor")],
    'SHRINKWRAP': [("offset", "Offset")],
    'WIREFRAME': [("thickness", "Thickness")],
    'SCREW': [("angle", "Angle"), ("steps", "Steps")],
    'SKIN': [("branch_smoothing", "Smooth")],
    'TRIANGULATE': [("min_vertices", "Min Vertices")],
})
MAX_ROWS = 10
selected_mod = {}          # object name -> modifier picked in the History (its values go in the balloon)
selected_feat = {}         # curve name -> 'BASE' / 'TUBE' / 'RIBBON' picked in a curve's History

CURVE_FEAT_ROWS = {
    'TUBE': [("bevel_depth", "Tube Radius"), ("bevel_resolution", "Divisions Around"),
             ("use_fill_caps", "Cap Ends"), ("resolution_u", "Divisions Along")],
    'RIBBON': [("extrude", "Height"), ("offset", "Offset"), ("resolution_u", "Divisions Along")],
}


# ---------------------------------------------------------------------------
# Conteudo
# ---------------------------------------------------------------------------


_timers = []        # every timer this module registered: unregister() removes the ones still pending


def _timer_add(fn, **kw):
    """bpy.app.timers.register that remembers fn, so disabling the add-on leaves no timer behind."""
    _timers[:] = [f for f in _timers if bpy.app.timers.is_registered(f)]
    _timers.append(fn)
    return bpy.app.timers.register(fn, **kw)


def _timers_clear():
    for f in _timers:
        try:
            if bpy.app.timers.is_registered(f):
                bpy.app.timers.unregister(f)
        except (ValueError, RuntimeError):
            pass
    _timers.clear()

def _edit_points(obj):
    bm = bmesh.from_edit_mesh(obj.data)
    sel = [v.co for v in bm.verts if v.select] or [v.co for v in bm.verts]
    mw = obj.matrix_world
    return [mw @ c for c in sel[:4000]]


def _bbox_corners(pts):
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return [Vector((x, y, z)) for x in (lo.x, hi.x) for y in (lo.y, hi.y) for z in (lo.z, hi.z)], (hi - lo).length


_dismissed = set()        # parts whose balloon was confirmed (✓ or a click away)


FADE_OUT = 0.18          # seconds: the balloon fades, settles a little smaller and drifts down after ✓
_fading = {}             # object name -> (t0, {region key: box centre in region coordinates})


def dismiss(obj):
    if obj is not None:
        if obj.name not in _dismissed:
            centres = {}
            for key, lays in _layout.items():
                for lay in lays:
                    if lay.get("kind") == 'BASE' and lay.get("box") and lay.get("region"):
                        bx, by, bw, bh = lay["box"]
                        centres[key] = (bx - lay["region"][0] + bw / 2, by - lay["region"][1] + bh / 2)
            if centres:
                _fading[obj.name] = (time.time(), centres)
                for k_ in range(1, 20):
                    _timer_add(lambda: (tag_redraw(), None)[1], first_interval=k_ * FADE_OUT / 16)
        _dismissed.add(obj.name)
        tag_redraw()


def undismiss(obj):
    if obj is not None:
        _fading.pop(obj.name, None)
    if obj is not None and obj.name in _dismissed:
        _dismissed.discard(obj.name)
        tag_redraw()


def _step_rows(st, fields):
    if st.op == 'MOVE' and st.name.startswith("Apply "):
        return []                                     # location, rotation or scale applied: nothing to set
    if st.op == 'MARK':                               # only what this kind of mark uses
        off = set() if st.mark_kind in {'CREASE', 'BEVEL_WEIGHT'} and not st.mark_clear else {"mark_value"}
        if st.mark_kind != 'CREASE' or st.mark_clear:
            off.add("mark_soft")
        elif st.mark_soft > 0:
            off.add("mark_value")                     # the rounding holds it now
        fields = [f for f in fields if f[0] not in off]
    held = st.op == 'BEVEL' and st.bev_held > 0       # an edge shorter than the bevel stops it: say so, with the size it has
    return [(st, p, f"Size · held at {st.bev_held:.3g}" if held and p == "width" else l) for p, l in fields]


def content(context, include_step=True):
    """(title, colour, lines, world_points, ref_size) or None."""
    obj = context.active_object
    if obj is None or obj.type not in {'MESH', 'CURVE'}:
        return None
    st = tw.active(context) if obj.type == 'MESH' and include_step else None
    mname = selected_mod.get(obj.name)
    m_ = obj.modifiers.get(mname) if mname else None
    if m_ is not None and context.mode == 'OBJECT' and include_step and obj.name not in _dismissed:
        # a modifier picked in the History: its own values
        rows = []
        for p, l in MOD_FIELDS.get(m_.type, []):
            if m_.type == 'SIMPLE_DEFORM' and m_.deform_method in {'TAPER', 'STRETCH'}:
                p, l = "factor", "Strength"
            if p == "use_bisect_axis":
                continue                      # an array of three: not a single value
            if hasattr(m_, p):
                rows.append((m_, p, l))
        if rows:
            corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
            return f"M. {m_.name}", (0.65, 0.55, 0.98, 1.0), rows, corners, max(max(obj.dimensions), 1e-3)
        return None                           # it has no values here: never those of another step
    if context.mode == 'EDIT_MESH':
        if not include_step or st is None or not tw.TWEAK_FIELDS.get(st.op):
            return None
        h = obj.modpro_hist
        rows = _step_rows(st, tw.TWEAK_FIELDS[st.op])
        pts = _edit_points(obj)
        if not pts:
            return None
        corners, ref = _bbox_corners(pts)
        return f"{h.active + 1}. {st.name}", SECTIONS["editar"][2], rows, corners, ref
    if context.mode == 'OBJECT' and st is not None and tw.TWEAK_FIELDS.get(st.op):
        h = obj.modpro_hist
        rows = _step_rows(st, tw.TWEAK_FIELDS[st.op])
        corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        return f"{h.active + 1}. {st.name}", SECTIONS["editar"][2], rows, corners, max(max(obj.dimensions), 1e-3)

    if context.mode != 'OBJECT':
        return None
    if obj.name in _dismissed:                     # confirmed with ✓ or a click away: back when the part is clicked
        return None
    rows, title, color = [], None, SECTIONS["acabamento"][2]
    s = obj.modpro
    feat = selected_feat.get(obj.name) if obj.type == 'CURVE' else None
    if feat in CURVE_FEAT_ROWS:                    # a feature picked in the curve's History: only its values
        rows = [(obj.data, p, l) for p, l in CURVE_FEAT_ROWS[feat]]
        corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        return {"TUBE": "Tube", "RIBBON": "Ribbon"}[feat], SECTIONS["curvas"][2], rows, corners, \
            max(max(obj.dimensions), 1e-3)
    has_steps = obj.type == 'MESH' and len(obj.modpro_hist.steps) > 0
    if s.live and s.kind in PROC_FIELDS and not has_steps:   # size / segments only until the first History step
        rows += [(s, p, l) for p, l in PROC_FIELDS[s.kind]]
        title = KIND_TITLES.get(s.kind, "Part")
        color = SECTIONS["curvas" if s.kind.startswith("C_") else "criar"][2]
    elif s.kind == 'NONE':
        st_, srows = shape_rows(obj)          # a drawn shape: the base of its History, steps rebuild on top
        if srows:
            rows += srows
            title = st_
            color = SECTIONS["criar"][2]
    pl = obj.modpro_pline if obj.type == 'CURVE' else None
    if pl is not None and pl.target is not None:   # a panel line: its groove, corners and edges
        hatch = pl.hatch and pl.closed
        rows = [(pl, "width", "Width"), (pl, "hatch_depth" if hatch else "depth", "Depth"), (pl, "corner", "Corners"), (pl, "edge", "Edge")]
        if not hatch:
            rows.append((pl, "profile", "Shape"))
        if not pl.groove_on:
            rows = [(pl, "corner", "Corners")]
        if pl.rivets:
            rows += [(pl, "rivet_size", "Rivets"), (pl, "rivet_spacing", "Spacing")]
        corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
        return "Hatch" if hatch else "Panel Line" if pl.groove_on else "Rivet Line", SECTIONS["acabamento"][2], rows, corners, \
            max(max(obj.dimensions), 1e-3)
    if obj.type == 'CURVE' and obj.data.bevel_depth > 0 and feat != 'BASE':
        rows += [(obj.data, "bevel_depth", "Tube Radius"), (obj.data, "bevel_resolution", "Tube Divisions")]
        title = title or "Tube"
    from . import hinge
    turns = hinge.of(obj)
    if turns is not None:
        rows += [(turns.modpro_hinge, "open", "Open"), (turns.modpro_hinge, "low", "Closed At"), (turns.modpro_hinge, "high", "Open At")]
        title = title or "Hinge"
    from . import pivotarray
    if pivotarray.find(obj) is not None:
        rows += [(obj.modpro_ring, "copies", "Copies"), (obj.modpro_ring, "angle", "Angle"), (obj.modpro_ring, "axis", "Axis"), (obj.modpro_ring, "rise", "Rise")]
        title = title or "Radial Array"
    for m in obj.modifiers:
        if len(rows) >= MAX_ROWS:
            break
        if m.name in {"Crease Softness", "Crease Hold"}:
            continue                                  # its values are the crease's
        for p, l in MOD_FIELDS.get(m.type, []):
            if m.type == 'SIMPLE_DEFORM' and m.deform_method in {'TAPER', 'STRETCH'}:
                p, l = "factor", "Strength"
            if m.type == 'ARRAY' and not m.use_object_offset:
                continue
            rows.append((m, p, l))
    if not rows:
        return None
    rows = rows[:MAX_ROWS]
    title = title or "Modifiers"
    corners = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    ref = max(max(obj.dimensions), 1e-3)
    return title, color, rows, corners, ref


_anchor_cache = {}


def step_anchor(obj, st):
    """Where the step acts (centre of the selection it was made on), in world space."""
    key = (obj.name, st.sel)
    a = _anchor_cache.get(key, False)
    if a is False:
        from .history import _unpack
        d = _unpack(st.sel) or {}
        pts = [Vector(r[:3]) for k in ("f", "e", "v") for r in d.get(k, [])]
        a = (sum(pts, Vector()) / len(pts)) if pts else None
        if len(_anchor_cache) > 2000:
            _anchor_cache.clear()
        _anchor_cache[key] = a
    if a is None:
        return obj.matrix_world.translation.copy()
    return obj.matrix_world @ a


def step_balloons(context):
    """One balloon per History step of the active part."""
    obj = context.active_object
    if obj is None or obj.type != 'MESH' or context.mode not in {'OBJECT', 'EDIT_MESH'}:
        return []
    h = obj.modpro_hist
    if context.mode == 'OBJECT' and obj.modifiers.get(selected_mod.get(obj.name, "")) is not None:
        return []                                     # a modifier is picked in the History: its balloon instead
    out = []
    only_active = getattr(context.window_manager.modpro_ui, "hud_steps", 'ACTIVE') == 'ACTIVE'
    for i, st in enumerate(h.steps):
        if only_active and i != h.active:
            continue                                  # clean screen: just the step selected in the History
        fields = tw.TWEAK_FIELDS.get(st.op)
        if fields is None:
            continue
        if st.op == 'MOVE' and st.name == "Manual edit (marks)":
            fields = []                               # only seams / sharp / creases: Influence moves nothing
        rows = _step_rows(st, fields)
        out.append(dict(kind='STEP', index=i, step=st, title=f"{i + 1}. {st.name}", rows=rows,
                        anchor=step_anchor(obj, st), open=st.ui_open and bool(rows), active=i == h.active,
                        enabled=st.enabled, broken=st.broken))
    return out


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

_shader = None


def _sh():
    global _shader
    if _shader is None:
        _shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    return _shader


_corner_cache = {}


_rrect_batches = {}


_ALPHA = 1.0           # multiplies every colour drawn (the balloon fading out after ✓)


def rrect(x, y, w, h, r, color):
    """Rounded rectangle with continuous (G2) corners, the Apple-style squircle corner: each corner is a
    superellipse that starts 1.6 r from the corner, so the curve eases out of the straight side instead of
    switching on at once like a circular arc. Antialiased. The shape is built once per size and colour and
    reused (moved into place), so a panel full of cards costs little to draw."""
    global _shader_sm
    if w <= 0 or h <= 0:
        return
    if _ALPHA < 1.0:
        color = (*color[:3], (color[3] if len(color) > 3 else 1.0) * _ALPHA)
    k = (round(w, 1), round(h, 1), round(r, 1), tuple(round(c, 3) for c in color))
    b = _rrect_batches.get(k)
    if b is None:
        if len(_rrect_batches) > 6000:
            _rrect_batches.clear()
        b = _rrect_batches[k] = _fill_aa(_g2_outline(0.0, 0.0, k[0], k[1], k[2]), color, build_only=True)
    if b is None:
        return
    if _shader_sm is None:
        _shader_sm = gpu.shader.from_builtin('SMOOTH_COLOR')
    gpu.state.blend_set('ALPHA')  # blf turns blending off after drawing text
    gpu.matrix.push()
    gpu.matrix.translate((x, y))
    _shader_sm.bind()
    b.draw(_shader_sm)
    gpu.matrix.pop()


def _g2_outline(x, y, w, h, r):
    from .corners import corner_point, G2_EXPONENT
    e = max(0.0, min(r * 1.6, w / 2, h / 2))
    if e <= 0.0:
        return [(x + w, y), (x + w, y + h), (x, y + h), (x, y)]
    q = _corner_cache.get(round(G2_EXPONENT, 3))
    if q is None:
        q = _corner_cache[round(G2_EXPONENT, 3)] = [corner_point(k / 10, G2_EXPONENT) for k in range(11)]
    pts = []
    # (corner K, b = start side, a = end side), counter-clockwise from the bottom-right corner's right side
    for kx, ky, bx, by, ax, ay in ((x + w, y + h, 0, -e, -e, 0), (x, y + h, e, 0, 0, -e),
                                   (x, y, 0, e, e, 0), (x + w, y, -e, 0, 0, e)):
        for cx_, cy_ in q:
            pts.append((kx + ax * (1 - cx_) + bx * (1 - cy_), ky + ay * (1 - cx_) + by * (1 - cy_)))
    return pts


_shader_sm = None


def _fill_aa(pts, color, feather=1.0, build_only=False):
    """Fill a convex counter-clockwise outline with antialiased edges: the solid part is inset half a pixel and a
    one-pixel fringe fades from the colour to transparent, so curves and corners don't show stair steps."""
    global _shader_sm
    import math
    n = len(pts)
    if n < 3:
        return
    h = feather * 0.5
    inner, outer = [], []
    for i in range(n):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        # outward normals of the two edges (CCW: (dy, -dx)), averaged
        ax, ay = y1 - y0, -(x1 - x0)
        bx, by = y2 - y1, -(x2 - x1)
        la, lb = math.hypot(ax, ay) or 1.0, math.hypot(bx, by) or 1.0
        nx, ny = ax / la + bx / lb, ay / la + by / lb
        ln = math.hypot(nx, ny) or 1.0
        nx, ny = nx / ln, ny / ln
        inner.append((x1 - nx * h, y1 - ny * h))
        outer.append((x1 + nx * h, y1 + ny * h))
    cx = sum(p[0] for p in inner) / n
    cy = sum(p[1] for p in inner) / n
    pos, col = [], []
    solid = tuple(color)
    clear = (color[0], color[1], color[2], 0.0)
    for i in range(n):
        j = (i + 1) % n
        pos += [(cx, cy), inner[i], inner[j]]
        col += [solid, solid, solid]
        pos += [inner[i], outer[i], outer[j], inner[i], outer[j], inner[j]]
        col += [solid, clear, clear, solid, clear, solid]
    if _shader_sm is None:
        _shader_sm = gpu.shader.from_builtin('SMOOTH_COLOR')
    batch = batch_for_shader(_shader_sm, 'TRIS', {"pos": pos, "color": col})
    if build_only:
        return batch
    gpu.state.blend_set('ALPHA')  # blf turns blending off after drawing text
    _shader_sm.bind()
    batch.draw(_shader_sm)


def text(x, y, s, size, color, right=False):
    blf.size(0, size)
    if right:
        x -= blf.dimensions(0, s)[0]
    blf.position(0, x, y, 0)
    if _ALPHA < 1.0:
        color = (*color[:3], (color[3] if len(color) > 3 else 1.0) * _ALPHA)
    blf.color(0, *color)
    blf.draw(0, s)


def fmt(data, prop):
    rna = data.bl_rna.properties[prop]
    v = getattr(data, prop)
    if rna.type == 'BOOLEAN':
        return "Yes" if v else "No"
    if rna.type == 'ENUM':
        return rna.enum_items[v].name if v in rna.enum_items else str(v)
    if rna.type == 'INT':
        return str(v)
    if rna.subtype == 'ANGLE':
        return f"{degrees(v):.1f}°"
    if rna.subtype in {'FACTOR', 'PERCENTAGE'}:
        return f"{v:.2f}"
    return f"{v:.3f}"


def _fraction(data, prop):
    rna = data.bl_rna.properties[prop]
    if rna.type not in {'FLOAT', 'INT'}:
        return None
    lo, hi = rna.soft_min, rna.soft_max
    if hi - lo <= 0 or hi > 1e5:
        return None
    return max(0.0, min(1.0, (getattr(data, prop) - lo) / (hi - lo)))


# ---------------------------------------------------------------------------
# Docked column and smooth gliding
# ---------------------------------------------------------------------------

GLIDE_TIME = 0.16         # seconds: how soft the follow is (critically damped spring)
GLIDE_MAX_SPEED = 1400.0  # pixels per second: a balloon never crosses the screen in a blink
_anim = {}                 # key -> [x, y, t, dx, dy]
_anim_timer = False
_dock = {}                 # region pointer -> y of the next free slot (top-down) for this frame


def docked(context):
    return getattr(context.window_manager.modpro_ui, "hud_place", 'DOCK') == 'DOCK'


def _dock_top(context, region):
    s = context.preferences.system.ui_scale
    space = getattr(context, "space_data", None)
    nav = getattr(space, "show_gizmo_navigate", True) and getattr(space, "show_gizmo", True)
    return region.height - ((200 if nav else 44) * s)


def dock_reset(context, region):
    _dock[region.as_pointer() if hasattr(region, "as_pointer") else id(region)] = _dock_top(context, region)


def dock_slot(context, region, w, h):
    """Next spot in the right-hand column (stacked top-down, right-aligned)."""
    s = context.preferences.system.ui_scale
    key = region.as_pointer() if hasattr(region, "as_pointer") else id(region)
    _min_x, max_x = _bounds_x(context, region)
    top = _dock.get(key, _dock_top(context, region))
    y = max(8 * s, top - h)
    _dock[key] = y - 8 * s
    return max_x - w, y


def pinned_pos(context, region, w, h, px, py):
    """Docked balloon the user moved: kept at the same distance from the view's right and top edges."""
    s = context.preferences.system.ui_scale
    min_x, max_x = _bounds_x(context, region)
    x = region.width - px * s - w
    y = region.height - py * s - h
    return max(min_x, min(x, max_x - w)), max(8 * s, min(y, region.height - h - 8 * s))


def pin_from_box(context, region_w, region_h, x, y, w, h):
    s = context.preferences.system.ui_scale
    return (region_w - x - w) / s, (region_h - y - h) / s


def _anim_tick():
    global _anim_timer
    _anim_timer = False
    tag_redraw()
    return None


def _damp(cur, target, vel, dt):
    """Critically damped spring towards target with a speed limit (like Unity's SmoothDamp)."""
    omega = 2.0 / GLIDE_TIME
    xk = omega * dt
    e = 1.0 / (1.0 + xk + 0.48 * xk * xk + 0.235 * xk * xk * xk)
    change = cur - target
    lim = GLIDE_MAX_SPEED * GLIDE_TIME
    change = max(-lim, min(lim, change))
    goal = cur - change
    temp = (vel + omega * change) * dt
    vel = (vel - omega * temp) * e
    out = goal + (change + temp) * e
    if (target - cur > 0) == (out > target):      # don't overshoot
        out, vel = target, 0.0
    return out, vel


def glide(key, tx, ty, dx=0.0, dy=0.0):
    """Ease the balloon towards its spot so it never jumps. A user drag (dx, dy changed) moves it at once."""
    global _anim_timer
    now = time.perf_counter()
    a = _anim.get(key)
    if a is None or now - a[2] > 0.5 or a[3] != dx or a[4] != dy:
        _anim[key] = [tx, ty, now, dx, dy, 0.0, 0.0]
        return tx, ty
    dt = min(max(now - a[2], 0.0), 0.1)
    a[0], a[5] = _damp(a[0], tx, a[5], dt)
    a[1], a[6] = _damp(a[1], ty, a[6], dt)
    a[2] = now
    if abs(tx - a[0]) > 0.4 or abs(ty - a[1]) > 0.4:
        if not _anim_timer:
            _anim_timer = True
            try:
                _timer_add(_anim_tick, first_interval=1 / 60)
            except (ValueError, RuntimeError):
                _anim_timer = False
    else:
        a[0], a[1], a[5], a[6] = tx, ty, 0.0, 0.0
    return a[0], a[1]


def last_pos(key):
    a = _anim.get(key)
    return (a[0], a[1]) if a is not None else None


def _place(context, region, corners, w, h, ui):
    if docked(context):
        if ui.hud_pin:
            return pinned_pos(context, region, w, h, ui.hud_px, ui.hud_py)
        return dock_slot(context, region, w, h)
    key = ((region.as_pointer() if hasattr(region, "as_pointer") else id(region)), "base")
    x, y = _place_float(context, region, corners, w, h, ui, last_pos(key))
    return glide(key, x, y, ui.hud_dx, ui.hud_dy)


def _place_float(context, region, corners, w, h, ui, prev=None):
    rv3d = context.region_data
    s = context.preferences.system.ui_scale
    xs, ys = [], []
    for c in corners:
        p = location_3d_to_region_2d(region, rv3d, c)
        if p is not None:
            xs.append(p.x)
            ys.append(p.y)
    ui_w = tools_w = 0
    if context.preferences.system.use_region_overlap and context.area:
        for r in context.area.regions:
            if r.type == 'UI' and r.width > 1:
                ui_w = r.width
            if r.type == 'TOOLS' and r.width > 1:
                tools_w = r.width
    min_x, max_x = tools_w + 8 * s, region.width - ui_w - 8 * s
    if xs:
        gap = 28 * s
        right = max(xs) + gap
        left = min(xs) - gap - w
        x = right
        # stay on the side it was on while that side still has room (no flip-flop at the edge)
        was_left = prev is not None and prev[0] + w / 2 < (max(xs) + min(xs)) / 2
        if (was_left and left >= min_x) or right + w > max_x:
            x = left
        y_top = (max(ys) + min(ys)) / 2 + h / 2
    else:
        x, y_top = max_x - w, region.height / 2 + h / 2
    x += ui.hud_dx * s
    y_top += ui.hud_dy * s
    x = max(min_x, min(x, max_x - w))
    y_top = max(h + 8 * s, min(y_top, region.height - 40 * s))
    return x, y_top - h


def draw_callback():
    context = bpy.context
    region = context.region
    if region is None or region.type != 'WINDOW':
        return
    key = region.as_pointer()
    try:
        ui = context.window_manager.modpro_ui
        if not ui.hud_enabled:
            _layout.pop(key, None)
            return
        lays = []
        dock_reset(context, region)
        steps = step_balloons(context)
        c = content(context, include_step=not steps)
        if c is not None and docked(context):       # docked: the part's balloon on top of the column
            title, color, rows, corners, ref = c
            lays.append(_draw_box(context, region, key, title, color, rows, corners, ref, ui))
            c = None
        if steps:
            lays += _draw_steps(context, region, steps, ui)
        if c is not None:
            title, color, rows, corners, ref = c
            lays.append(_draw_box(context, region, key, title, color, rows, corners, ref, ui))
        _draw_fading(context, region, key, ui)
        if lays:
            for lay in lays:
                lay["region"] = (region.x, region.y, region.width, region.height)
            ensure_running()
            _layout[key] = lays
        else:
            _layout.pop(key, None)
    except Exception as e:      # never let one bad balloon hide all of them silently: log it for Report a Bug
        _layout.pop(key, None)
        print("Mako balloon:", e)
        try:
            from . import support
            support.log_error("balloon", e)
        except Exception:
            pass


def _draw_fading(context, region, key, ui):
    """After ✓: the balloon goes on being drawn for a moment, fading out as it eases a touch smaller and lower."""
    obj = context.active_object
    if obj is None or obj.name not in _fading:
        return
    t0, centres = _fading[obj.name]
    t = (time.time() - t0) / FADE_OUT
    if t >= 1.0 or key not in centres or obj.name not in _dismissed:
        if t >= 1.0:
            _fading.pop(obj.name, None)
        return
    e = 1 - (1 - t) ** 3                                  # ease-out: quick at first, then it melts away
    s = context.preferences.system.ui_scale
    _dismissed.discard(obj.name)
    try:
        c = content(context, include_step=True)
    finally:
        _dismissed.add(obj.name)
    if c is None:
        return
    title, color, rows, corners, ref = c
    cx, cy = centres[key]
    sc = 1.0 - 0.05 * e
    # drawn straight to the screen, only fainter: making an image in the middle of a frame made the panel blink
    global _ALPHA
    _ALPHA = 1.0 - e
    try:
        with gpu.matrix.push_pop():
            gpu.matrix.translate((cx - cx * sc, (cy - 7 * s * e) - cy * sc))
            gpu.matrix.scale((sc, sc))
            _draw_box(context, region, key, title, color, rows, corners, ref, ui)
    finally:
        _ALPHA = 1.0
        gpu.state.blend_set('NONE')


def _sizes(context, title, rows, open_):
    s = context.preferences.system.ui_scale
    if not open_:
        blf.size(0, 11 * s)
        return blf.dimensions(0, title)[0] + 34 * s, 24 * s
    return 236 * s, 26 * s + 8 * s + len(rows) * 24 * s + 4 * s + 18 * s


def _bounds_x(context, region):
    s = context.preferences.system.ui_scale
    ui_w = tools_w = 0
    if context.preferences.system.use_region_overlap and context.area:
        for r in context.area.regions:
            if r.type == 'UI' and r.width > 1:
                ui_w = r.width
            if r.type == 'TOOLS' and r.width > 1:
                tools_w = r.width
    max_x = region.width - ui_w - 8 * s
    min_x = tools_w + 8 * s
    try:
        from . import panel as _P
        r = _P.panel_rect(region)
        if r is not None:
            if r[0] + r[2] / 2 > region.width / 2:
                max_x = min(max_x, r[0] - 8 * s)       # panel on the right: balloons to its left
            else:
                min_x = max(min_x, r[0] + r[2] + 8 * s)  # panel on the left: balloons to its right
    except Exception:
        pass
    return min_x, max_x


def _object_rect(context, region, obj):
    """The part's box on screen (x0, y0, x1, y1), or None."""
    if obj is None:
        return None
    rv3d = context.region_data
    pts = [location_3d_to_region_2d(region, rv3d, obj.matrix_world @ Vector(c)) for c in obj.bound_box]
    pts = [q for q in pts if q is not None]
    if not pts:
        return None
    return (min(q.x for q in pts), min(q.y for q in pts), max(q.x for q in pts), max(q.y for q in pts))


def place_outside(region, bounds, obj_rect, placed, anchor, w, h, s, prev=None):
    """Spot for a w x h balloon: never over the part, never over other balloons, away from the middle of the
    screen, as close as possible to the anchor. Returns (x, y) (bottom-left, region coordinates)."""
    min_x, bot, max_x, top = bounds
    g = 24 * s
    cx, cy = region.width / 2, region.height / 2
    rects = list(placed)
    if obj_rect is not None:
        ox0, oy0, ox1, oy1 = obj_rect
        rects.append((ox0 - 6 * s, oy0 - 6 * s, ox1 - ox0 + 12 * s, oy1 - oy0 + 12 * s))
    else:
        ox0 = ox1 = anchor.x
        oy0 = oy1 = anchor.y

    def clamp_y(y):
        return max(bot, min(y, top - h))

    def clamp_x(x):
        return max(min_x, min(x, max_x - w))

    def free(x, y):
        return all(not (x < r[0] + r[2] and r[0] < x + w and y < r[1] + r[3] and r[1] < y + h) for r in rects)

    cands = []
    ys = [clamp_y(anchor.y - h / 2)] + [clamp_y(anchor.y - h / 2 + k * (h + 8 * s)) for k in (-1, 1, -2, 2, -3, 3)]
    xs = [clamp_x(anchor.x - w / 2)] + [clamp_x(anchor.x - w / 2 + k * (w * 0.5)) for k in (-1, 1, -2, 2)]
    for y in ys:
        cands.append((ox1 + g, y, 0.0))               # right of the part (preferred)
        cands.append((ox0 - g - w, y, 10 * s))        # left
    for x in xs:
        cands.append((x, oy1 + g, 20 * s))            # above
        cands.append((x, oy0 - g - h, 30 * s))        # below
    if prev is not None:
        cands.append((clamp_x(prev[0]), clamp_y(prev[1]), 0.0))
    best = None
    for x, y, bias in cands:
        if x < min_x - 1 or x + w > max_x + 1 or y < bot - 1 or y + h > top + 1 or not free(x, y):
            continue
        mx, my = x + w / 2, y + h / 2
        near = ((mx - anchor.x) ** 2 + (my - anchor.y) ** 2) ** 0.5
        centre = ((mx - cx) ** 2 + (my - cy) ** 2) ** 0.5
        cost = near - 0.35 * centre + bias
        if prev is not None:            # continuity: strongly prefer the spot it already has
            cost += 1.2 * ((x - prev[0]) ** 2 + (y - prev[1]) ** 2) ** 0.5
        if best is None or cost < best[0]:
            best = (cost, x, y)
    if best is not None:
        return best[1], best[2]
    # the part fills the screen: go to a screen edge (right, then left), stacked under other balloons
    for x in (max_x - w, min_x):
        y = top - h
        while y >= bot:
            if all(not (x < r[0] + r[2] and r[0] < x + w and y < r[1] + r[3] and r[1] < y + h) for r in placed):
                return x, y
            y -= 8 * s
    return max_x - w, top - h


def _draw_steps(context, region, steps, ui):
    """Balloons around the part, one per step, stacked so they never overlap."""
    s = context.preferences.system.ui_scale
    rv3d = context.region_data
    min_x, max_x = _bounds_x(context, region)
    placed = []
    items = []
    for b in steps:
        p = location_3d_to_region_2d(region, rv3d, b["anchor"])
        if p is None:
            continue
        w, h = _sizes(context, b["title"], b["rows"], b["open"])
        st = b["step"]
        x = p.x + 46 * s + st.ui_dx * s
        y = p.y - h / 2 + st.ui_dy * s
        items.append([b, p, x, y, w, h])
    items.sort(key=lambda it: -(it[3] + it[5]))
    top_lim = region.height - 40 * s
    bot_lim = 8 * s
    obj_rect = _object_rect(context, region, context.active_object)
    dock = docked(context)
    if dock:
        items.sort(key=lambda it: it[0]["index"])
    rkey = region.as_pointer() if hasattr(region, "as_pointer") else id(region)
    for it in items:
        b, p, x0, y0, w, h = it
        st = b["step"]
        if dock and st.ui_pin:
            x, y = pinned_pos(context, region, w, h, st.ui_px, st.ui_py)
        elif dock:
            x, y = dock_slot(context, region, w, h)
        else:
            key = (rkey, "step", b["index"])
            prev = last_pos(key)
            if prev is not None:        # compare without the user's offset
                prev = (prev[0] - st.ui_dx * s, prev[1] - st.ui_dy * s)
            x, y = place_outside(region, (min_x, bot_lim, max_x, top_lim), obj_rect, placed, p, w, h, s, prev)
            placed.append((x, y, w, h))
            x = max(min_x, min(x + st.ui_dx * s, max_x - w))       # the user's own drag still applies
            y = max(bot_lim, min(y + st.ui_dy * s, top_lim - h))
            x, y = glide(key, x, y, st.ui_dx, st.ui_dy)
        it[2], it[3] = x, y
    # no leader lines (they only added clutter); a small dot marks where the selected step acts
    gpu.state.blend_set('ALPHA')
    for b, p, x, y, w, h in items:
        if b["active"] and b["enabled"]:
            rrect(p.x - 3 * s, p.y - 3 * s, 6 * s, 6 * s, 3 * s, (1, 1, 1, 0.75))
    lays = []
    ref = max(max(context.active_object.dimensions), 1e-3)
    for b, p, x, y, w, h in items:
        color = SECTIONS["editar"][2]
        if b["broken"]:
            color = (0.86, 0.25, 0.25, 1)
        if not b["enabled"]:
            color = (0.35, 0.36, 0.4, 1)
        lay = _draw_balloon(context, region, x, y, w, h, b["title"], color, b["rows"], ref, b["open"],
                            highlight=b["active"])
        lay.update(kind='STEP', step=b["step"], index=b["index"])
        lays.append(lay)
    gpu.state.blend_set('NONE')
    return lays


def _draw_balloon(context, region, x, y, w, h, title, color, rows, ref, open_, highlight=False):
    s = context.preferences.system.ui_scale
    pad, row_h, head_h = 8 * s, 24 * s, 26 * s
    fs = 11 * s
    ox, oy = region.x, region.y
    gpu.state.blend_set('ALPHA')
    if highlight:
        rrect(x - 2 * s, y - 2 * s, w + 4 * s, h + 4 * s, 13 * s, (1, 1, 1, 0.85))
    if not open_:
        rrect(x, y, w, h, 12 * s, color)
        text(x + 10 * s, y + 7.5 * s, "+", fs + 2 * s, (1, 1, 1, 1))
        text(x + 24 * s, y + 7.5 * s, title, fs, (1, 1, 1, 1))
        gpu.state.blend_set('NONE')
        return dict(box=(x + ox, y + oy, w, h), header=(x + ox, y + oy, w, h), btn=None, rows=[],
                    collapsed=True, ref=ref)
    rrect(x + 2 * s, y - 3 * s, w, h, 10 * s, (0, 0, 0, 0.25))
    rrect(x, y, w, h, 10 * s, (0.11, 0.115, 0.125, 0.94))
    rrect(x, y + h - head_h, w, head_h, 10 * s, color)
    rrect(x, y + h - head_h, w, head_h / 2, 0, color)
    text(x + pad + 2 * s, y + h - head_h + 8.5 * s, title, fs + 1 * s, (1, 1, 1, 1))
    bx, by, bs = x + w - pad - 18 * s, y + h - head_h + 4 * s, 18 * s
    rrect(bx, by, bs, bs, 5 * s, (1, 1, 1, 0.18))
    rrect(bx + 4 * s, by + bs / 2 - 1 * s, bs - 8 * s, 2 * s, 0, (1, 1, 1, 1))
    recs = []
    ry = y + h - head_h - pad
    vx = x + w * 0.47
    vw = x + w - pad - vx
    for data, prop, label in rows:
        ry -= row_h
        cy = ry + 3 * s
        text(x + pad + 2 * s, cy + 6 * s, label, fs, (0.78, 0.8, 0.84, 1))
        rna = data.bl_rna.properties[prop]
        if rna.type == 'BOOLEAN':
            on = getattr(data, prop)
            cb = row_h - 8 * s
            rrect(vx, cy + 1 * s, cb, cb, 4 * s, color if on else (0.25, 0.26, 0.28, 1))
            if on:
                rrect(vx + cb * 0.3, cy + 1 * s + cb * 0.3, cb * 0.4, cb * 0.4, 2 * s, (1, 1, 1, 1))
            text(vx + cb + 6 * s, cy + 6 * s, "Yes" if on else "No", fs, (0.9, 0.9, 0.92, 1))
        else:
            rrect(vx, cy, vw, row_h - 6 * s, 5 * s, (0.2, 0.21, 0.23, 1))
            frac = _fraction(data, prop)
            if frac:
                rrect(vx, cy, max(vw * frac, 6 * s), row_h - 6 * s, 5 * s, (color[0], color[1], color[2], 0.45))
            if rna.type == 'ENUM':
                text(vx + 7 * s, cy + 5.5 * s, "<", fs, (0.7, 0.7, 0.75, 1))
                text(vx + vw - 7 * s, cy + 5.5 * s, ">", fs, (0.7, 0.7, 0.75, 1), right=True)
                blf.size(0, fs)
                tw_ = blf.dimensions(0, fmt(data, prop))[0]
                text(vx + vw / 2 - tw_ / 2, cy + 5.5 * s, fmt(data, prop), fs, (1, 1, 1, 1))
            else:
                text(vx + vw - 7 * s, cy + 5.5 * s, fmt(data, prop), fs, (1, 1, 1, 1), right=True)
        recs.append(((vx - (w * 0.47 - pad) + ox, ry + oy, w - 2 * pad, row_h), data, prop))
    text(x + pad + 2 * s, y + 6 * s, "Drag title to move  |  Double-click = back", 8.5 * s, (0.5, 0.52, 0.56, 1))
    gpu.state.blend_set('NONE')
    return dict(box=(x + ox, y + oy, w, h), header=(x + ox, y + h - head_h + oy, w, head_h),
                btn=(bx + ox, by + oy, bs, bs), rows=recs, collapsed=False, ref=ref)


def _draw_box(context, region, key, title, color, rows, corners, ref, ui):
    s = context.preferences.system.ui_scale
    pad, row_h, head_h = 8 * s, 24 * s, 26 * s
    fs = 11 * s
    gpu.state.blend_set('ALPHA')
    ox, oy = region.x, region.y
    if ui.hud_collapsed:
        blf.size(0, fs)
        w = blf.dimensions(0, title)[0] + 34 * s
        h = 24 * s
        x, y = _place(context, region, corners, w, h, ui)
        rrect(x, y, w, h, 12 * s, color)
        text(x + 10 * s, y + 7.5 * s, "+", fs + 2 * s, (1, 1, 1, 1))
        text(x + 24 * s, y + 7.5 * s, title, fs, (1, 1, 1, 1))
        gpu.state.blend_set('NONE')
        return dict(box=(x + ox, y + oy, w, h), header=(x + ox, y + oy, w, h), btn=None, rows=[],
                    collapsed=True, ref=ref, kind='BASE')

    w = 236 * s
    foot_h = 18 * s
    h = head_h + pad + len(rows) * row_h + pad / 2 + foot_h
    x, y = _place(context, region, corners, w, h, ui)
    # shadow, background, header
    rrect(x + 2 * s, y - 3 * s, w, h, 10 * s, (0, 0, 0, 0.25))
    rrect(x, y, w, h, 10 * s, (0.11, 0.115, 0.125, 0.94))
    rrect(x, y + h - head_h, w, head_h, 10 * s, color)
    rrect(x, y + h - head_h, w, head_h / 2, 0, color)
    text(x + pad + 2 * s, y + h - head_h + 8.5 * s, title, fs + 1 * s, (1, 1, 1, 1))
    bx, by, bs = x + w - pad - 18 * s, y + h - head_h + 4 * s, 18 * s
    rrect(bx, by, bs, bs, 5 * s, (1, 1, 1, 0.18))
    rrect(bx + 4 * s, by + bs / 2 - 1 * s, bs - 8 * s, 2 * s, 0, (1, 1, 1, 1))
    okx = bx - bs - 4 * s                           # ✓ = done with these settings (a click away does the same)
    rrect(okx, by, bs, bs, 5 * s, (1, 1, 1, 0.92))
    _check_mark(okx + bs / 2, by + bs / 2, 4.2 * s, color, 1.8 * s)

    recs = []
    ry = y + h - head_h - pad
    vx = x + w * 0.47
    vw = x + w - pad - vx
    for data, prop, label in rows:
        ry -= row_h
        cy = ry + 3 * s
        text(x + pad + 2 * s, cy + 6 * s, label, fs, (0.78, 0.8, 0.84, 1))
        rna = data.bl_rna.properties[prop]
        if rna.type == 'BOOLEAN':
            on = getattr(data, prop)
            cb = row_h - 8 * s
            rrect(vx, cy + 1 * s, cb, cb, 4 * s, color if on else (0.25, 0.26, 0.28, 1))
            if on:
                rrect(vx + cb * 0.3, cy + 1 * s + cb * 0.3, cb * 0.4, cb * 0.4, 2 * s, (1, 1, 1, 1))
            text(vx + cb + 6 * s, cy + 6 * s, "Yes" if on else "No", fs, (0.9, 0.9, 0.92, 1))
        else:
            rrect(vx, cy, vw, row_h - 6 * s, 5 * s, (0.2, 0.21, 0.23, 1))
            frac = _fraction(data, prop)
            if frac:
                rrect(vx, cy, max(vw * frac, 6 * s), row_h - 6 * s, 5 * s, (color[0], color[1], color[2], 0.45))
            if rna.type == 'ENUM':
                text(vx + 7 * s, cy + 5.5 * s, "<", fs, (0.7, 0.7, 0.75, 1))
                text(vx + vw - 7 * s, cy + 5.5 * s, ">", fs, (0.7, 0.7, 0.75, 1), right=True)
                blf.size(0, fs)
                tw_ = blf.dimensions(0, fmt(data, prop))[0]
                text(vx + vw / 2 - tw_ / 2, cy + 5.5 * s, fmt(data, prop), fs, (1, 1, 1, 1))
            else:
                text(vx + vw - 7 * s, cy + 5.5 * s, fmt(data, prop), fs, (1, 1, 1, 1), right=True)
        recs.append(((vx - (w * 0.47 - pad) + ox, ry + oy, w - 2 * pad, row_h), data, prop))
    text(x + pad + 2 * s, y + 6 * s, "✓ or a click away = done  |  Drag title to move", 8.5 * s, (0.5, 0.52, 0.56, 1))
    gpu.state.blend_set('NONE')
    return dict(box=(x + ox, y + oy, w, h), header=(x + ox, y + h - head_h + oy, w, head_h),
                btn=(bx + ox, by + oy, bs, bs), ok=(okx + ox, by + oy, bs, bs), rows=recs, collapsed=False, ref=ref,
                kind='BASE')


def _check_mark(cx, cy, d, col, wd):
    """A ✓ as two thick strokes (quads), drawn in the balloon's colour."""
    import math
    pts = [(cx - d, cy), (cx - d * 0.3, cy - d * 0.7), (cx + d, cy + d * 0.75)]
    sh = _sh()
    for (ax, ay), (bx_, by_) in zip(pts, pts[1:]):
        L = math.hypot(bx_ - ax, by_ - ay) or 1
        nx, ny = -(by_ - ay) / L * wd / 2, (bx_ - ax) / L * wd / 2
        quad = [(ax + nx, ay + ny), (bx_ + nx, by_ + ny), (bx_ - nx, by_ - ny), (ax - nx, ay - ny)]
        b = batch_for_shader(sh, 'TRI_FAN', {"pos": quad})
        sh.bind()
        sh.uniform_float("color", (*col[:3], _ALPHA))
        b.draw(sh)


def tag_redraw():
    wm = bpy.context.window_manager
    for win in wm.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


# ---------------------------------------------------------------------------
# Interaction
# ---------------------------------------------------------------------------

def _inside(r, x, y):
    return r is not None and r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]


def _hit(context, mx, my):
    for area in context.window.screen.areas:
        if area.type != 'VIEW_3D':
            continue
        for region in area.regions:
            if region.type != 'WINDOW':
                continue
            for lay in reversed(_layout.get(region.as_pointer(), [])):
                if _inside(lay["box"], mx, my):
                    return lay
    return None


def _sens(data, prop, ref):
    rna = data.bl_rna.properties[prop]
    if rna.type == 'INT':
        return 1 / 10.0
    if rna.subtype == 'ANGLE':
        return radians(0.5)
    if rna.subtype in {'FACTOR', 'PERCENTAGE'}:
        span = rna.soft_max - rna.soft_min
        return span / 250 if 0 < span < 1e5 else 0.005
    # DISTANCE / default: step is proportional to the CURRENT value, so fine control
    # stays the same whatever the part's overall size. A small feature on a big object
    # (e.g. a small bevel after many extrudes) no longer loses sensitivity because the
    # step followed the whole object's bbox. A tiny part-scaled floor lets a value that
    # sits at ~0 still grow.
    cur = abs(getattr(data, prop, 0.0) or 0.0)
    floor = 1e-2 if prop == "mark_soft" else 1e-4     # Softness starts at 0: it has to answer from the first pixels
    return max(cur, max(ref, 1e-3) * floor) * 0.02


def _set(data, prop, value):
    rna = data.bl_rna.properties[prop]
    if rna.type == 'INT':
        value = int(round(value))
    value = max(rna.hard_min, min(rna.hard_max, value))
    if getattr(data, prop) != value:
        setattr(data, prop, value)


class MODPRO_OT_hud_modal(bpy.types.Operator):
    """Keeps the adjust balloon interactive"""
    bl_idname = "modpro.hud_modal"
    bl_label = "Adjust Balloon"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        global _running, _start_pending
        _start_pending = False
        if _running:
            return {'CANCELLED'}
        _running = True
        self.drag = None
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _stop(self, context):
        global _running
        _running = False
        try:
            context.window.cursor_modal_restore()
        except Exception:
            pass

    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except ReferenceError:
            self.drag = None
            return {'PASS_THROUGH'}
        except Exception as e:  # never freeze the interface
            print("Mako balloon:", e)
            self.drag = None
            return {'PASS_THROUGH'}

    def _modal(self, context, event):
        ui = context.window_manager.modpro_ui
        if not ui.hud_enabled:
            self._stop(context)
            tag_redraw()
            return {'FINISHED'}
        mx, my = event.mouse_x, event.mouse_y
        s = context.preferences.system.ui_scale
        d = self.drag

        if d is not None:
            if event.type == 'MOUSEMOVE':
                fine = 0.1 if event.shift else 1.0
                dx = (mx - d["x"]) * fine
                if d["kind"] == 'MOVE':
                    tgt, px, py = d["target"]
                    if abs(mx - d["x"]) + abs(my - d["y"]) > 3:
                        d["moved"] = True
                    if d.get("pin"):
                        if d.get("moved"):          # docked: dragging puts the balloon where you drop it
                            pt, pin, ppx, ppy = d["pin"]
                            setattr(pt, pin, True)
                            setattr(pt, ppx, d["px0"] - (mx - d["x"]) / s)
                            setattr(pt, ppy, d["py0"] - (my - d["y"]) / s)
                    else:
                        setattr(tgt, px, d["dx0"] + (mx - d["x"]) / s)
                        setattr(tgt, py, d["dy0"] + (my - d["y"]) / s)
                else:
                    from . import histx         # a heavy part: the drag shows it up to this step (rollback)
                    histx.drag_value(d, _set, d["v0"] + dx * d["sens"])
                tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type == 'LEFTMOUSE' and event.value == 'RELEASE':
                if d["kind"] == 'VALUE':
                    from . import histx
                    histx.drag_end(d)           # the steps after it, rebuilt once
                    bpy.ops.ed.undo_push(message="Mako: adjust")
                elif not d.get("moved") and d.get("expand"):
                    _set_open(ui, d["lay"], True)          # a click on a collapsed balloon opens it
                    if d["lay"].get("kind") == 'STEP':
                        _select_step(context, d["lay"])
                elif not d.get("moved") and d.get("lay", {}).get("kind") == 'STEP':
                    _select_step(context, d["lay"])        # a click on a step's title selects that step
                self.drag = None
                context.window.cursor_modal_restore()
                tag_redraw()
                return {'RUNNING_MODAL'}
            if event.type in {'ESC', 'RIGHTMOUSE'} and event.value == 'PRESS':
                if d["kind"] == 'VALUE':
                    _set(d["data"], d["prop"], d["v0"])
                    from . import histx
                    histx.drag_end(d)
                self.drag = None
                context.window.cursor_modal_restore()
                tag_redraw()
                return {'RUNNING_MODAL'}
            return {'RUNNING_MODAL'}

        lay = _hit(context, mx, my)
        if lay is None:
            if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
                _click_away(context, mx, my)
            return {'PASS_THROUGH'}

        if event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}:
            for rect, data, prop in lay["rows"]:
                if _inside(rect, mx, my):
                    rna = data.bl_rna.properties[prop]
                    if rna.type in {'FLOAT', 'INT'}:
                        sign = 1 if event.type == 'WHEELUPMOUSE' else -1
                        step = 1 if rna.type == 'INT' else _sens(data, prop, lay["ref"]) * 10
                        _set(data, prop, getattr(data, prop) + sign * step)
                        tag_redraw()
                        return {'RUNNING_MODAL'}
            return {'RUNNING_MODAL'}

        if event.type == 'LEFTMOUSE' and event.value == 'DOUBLE_CLICK' and _inside(lay["header"], mx, my):
            _unpin(ui, lay)                         # double click on the title: back to its place
            tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == 'LEFTMOUSE' and event.value == 'PRESS':
            target = (lay["step"], "ui_dx", "ui_dy") if lay.get("kind") == 'STEP' else (ui, "hud_dx", "hud_dy")
            if lay["collapsed"]:
                # press + drag moves it, a click (no drag) opens it: decided on release
                self.drag = dict(kind='MOVE', x=mx, y=my, target=target, lay=lay, expand=True,
                                 dx0=getattr(target[0], target[1]), dy0=getattr(target[0], target[2]),
                                 **_pin_info(context, ui, lay))
                return {'RUNNING_MODAL'}
            if _inside(lay.get("ok"), mx, my):
                o = context.active_object
                if o is not None:
                    selected_mod.pop(o.name, None)
                    if o.type == 'MESH' and o.modpro_hist.active >= 0:
                        o.modpro_hist.active = -1       # the step is let go: its balloon closes too
                dismiss(o)
                return {'RUNNING_MODAL'}
            if _inside(lay["btn"], mx, my):
                _set_open(ui, lay, False)
                tag_redraw()
                return {'RUNNING_MODAL'}
            if _inside(lay["header"], mx, my):
                self.drag = dict(kind='MOVE', x=mx, y=my, target=target, lay=lay,
                                 dx0=getattr(target[0], target[1]), dy0=getattr(target[0], target[2]),
                                     **_pin_info(context, ui, lay))
                context.window.cursor_modal_set('SCROLL_XY')
                return {'RUNNING_MODAL'}
            for rect, data, prop in lay["rows"]:
                if _inside(rect, mx, my):
                    rna = data.bl_rna.properties[prop]
                    if rna.type == 'BOOLEAN':
                        setattr(data, prop, not getattr(data, prop))
                        bpy.ops.ed.undo_push(message="Mako: adjust")
                    elif rna.type == 'ENUM':
                        keys = [i.identifier for i in rna.enum_items]
                        i = keys.index(getattr(data, prop))
                        setattr(data, prop, keys[(i + (-1 if event.shift else 1)) % len(keys)])
                        bpy.ops.ed.undo_push(message="Mako: adjust")
                    else:
                        self.drag = dict(kind='VALUE', x=mx, data=data, prop=prop, v0=getattr(data, prop),
                                         sens=_sens(data, prop, lay["ref"]))
                        context.window.cursor_modal_set('SCROLL_X')
                    tag_redraw()
                    return {'RUNNING_MODAL'}
            return {'RUNNING_MODAL'}

        if event.type in {'LEFTMOUSE', 'RIGHTMOUSE', 'MIDDLEMOUSE'}:
            return {'RUNNING_MODAL'}  # a click inside the balloon selects nothing behind it
        return {'PASS_THROUGH'}


def _click_away(context, mx, my):
    """A click in the 3D view outside every balloon confirms: the selected History step is let go (its balloon
    closes) and the part's balloon hides. Clicking a part brings its balloon back (until it has History steps)."""
    try:
        from . import panel as P
        if P._find(mx, my, context)[1] is not None:           # on the Mako panel: that's the panel's business
            return
    except Exception:
        pass
    area = region = None
    for a in context.window.screen.areas:
        if a.type != 'VIEW_3D':
            continue
        for r in a.regions:
            if r.type == 'WINDOW' and r.x <= mx < r.x + r.width and r.y <= my < r.y + r.height:
                area, region = a, r
    if region is None:
        return
    for r in area.regions:       # the toolbar, sidebar or header drawn over the view: their click, not the scene's
        if r.type != 'WINDOW' and r.width > 1 and r.height > 1 and \
                r.x <= mx < r.x + r.width and r.y <= my < r.y + r.height:
            return
    try:                         # on a History step's arrow (Mako handle): that's a drag, not a click away
        from . import handles as HD
        if HD.over_handle(context, region, area.spaces.active.region_3d, (mx - region.x, my - region.y)):
            return
    except Exception:
        pass
    hit = None
    try:
        from bpy_extras import view3d_utils
        rv3d = area.spaces.active.region_3d
        co = (mx - region.x, my - region.y)
        origin = view3d_utils.region_2d_to_origin_3d(region, rv3d, co)
        direction = view3d_utils.region_2d_to_vector_3d(region, rv3d, co)
        ok, _loc, _n, _i, hit, _m = context.scene.ray_cast(context.evaluated_depsgraph_get(), origin, direction)
        hit = hit.original if (ok and hit is not None) else None
    except Exception:
        hit = None
    obj = context.active_object
    if obj is not None and obj.type == 'MESH' and obj.modpro_hist.active >= 0:
        obj.modpro_hist.active = -1                   # confirm the step: its balloon closes
    if hit is not None:
        undismiss(hit)
    elif obj is not None:
        dismiss(obj)
    tag_redraw()


def _pin_info(context, ui, lay):
    """Docked mode: a drag moves the balloon's pinned spot (starting from where it is drawn now)."""
    if not docked(context) or "region" not in lay:
        return {}
    rx, ry, rw, rh = lay["region"]
    bx, by, w, h = lay["box"]
    px0, py0 = pin_from_box(context, rw, rh, bx - rx, by - ry, w, h)
    if lay.get("kind") == 'STEP':
        pin = (lay["step"], "ui_pin", "ui_px", "ui_py")
    else:
        pin = (ui, "hud_pin", "hud_px", "hud_py")
    return dict(pin=pin, px0=px0, py0=py0)


def _unpin(ui, lay):
    if lay.get("kind") == 'STEP':
        st = lay["step"]
        st.ui_pin = False
        st.ui_dx = st.ui_dy = 0.0
    else:
        ui.hud_pin = False
        ui.hud_dx = ui.hud_dy = 0.0
        ui.hud_pin = False


def _set_open(ui, lay, value):
    if lay.get("kind") == 'STEP':
        lay["step"].ui_open = value
    else:
        ui.hud_collapsed = not value


def _select_step(context, lay):
    obj = context.active_object
    if obj is not None and obj.type == 'MESH' and lay.get("index") is not None:
        obj.modpro_hist.active = lay["index"]


class MODPRO_OT_hud_toggle(bpy.types.Operator):
    """Hide / show all the floating balloons (H)"""
    bl_idname = "modpro.hud_toggle"
    bl_label = "Hide/Show Balloons"

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        ui.hud_enabled = not ui.hud_enabled
        self.report({'INFO'}, "Balloons shown" if ui.hud_enabled else "Balloons hidden (H or the Mako panel brings them back)")
        tag_redraw()
        return {'FINISHED'}


addon_keymaps = []


def add_keymaps(on=True):
    remove_keymaps()
    if not on:
        return
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    for name in ("Object Mode", "Mesh"):
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        addon_keymaps.append((km, km.keymap_items.new(MODPRO_OT_hud_toggle.bl_idname, 'H', 'PRESS')))


def remove_keymaps():
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except (ReferenceError, RuntimeError):
            pass
    addon_keymaps.clear()


def ensure_running():
    """Turn on the balloon's interactive mode (needs a window)."""
    global _start_pending
    if _running or _start_pending:
        return
    _start_pending = True

    def _start():
        global _start_pending
        wm = bpy.context.window_manager
        for win in wm.windows:
            for area in win.screen.areas:
                if area.type != 'VIEW_3D':
                    continue
                region = next((r for r in area.regions if r.type == 'WINDOW'), None)
                if region is None:
                    continue
                try:
                    with bpy.context.temp_override(window=win, area=area, region=region):
                        bpy.ops.modpro.hud_modal('INVOKE_DEFAULT')
                    return None
                except RuntimeError as e:
                    print("Mako balloon:", e)
        _start_pending = False
        return None

    _timer_add(_start, first_interval=0.05)


class MODPRO_OT_hud_reset(bpy.types.Operator):
    """Put every balloon back in its place (the docked column, or next to the geometry)"""
    bl_idname = "modpro.hud_reset"
    bl_label = "Reset Balloon Position"

    def execute(self, context):
        ui = context.window_manager.modpro_ui
        ui.hud_dx = ui.hud_dy = 0.0
        ui.hud_pin = False
        ui.hud_collapsed = False
        o = context.active_object
        if o is not None and o.type == 'MESH':
            for st in o.modpro_hist.steps:
                st.ui_dx = st.ui_dy = 0.0
                st.ui_pin = False
        tag_redraw()
        return {'FINISHED'}


@bpy.app.handlers.persistent
def _on_load(_dummy):
    global _running, _start_pending
    _running = False
    _start_pending = False
    _turn_back_on_once()


def _turn_back_on_once():
    """H does not hide the balloons by default. Files where H turned them off (often by accident, pressing H to
    hide a part) get them back once."""
    try:
        wm = bpy.context.window_manager
        ui = wm.modpro_ui
        if not wm.get("mako_balloons_033"):
            wm["mako_balloons_033"] = 1
            ui.hud_enabled = True
    except Exception:
        pass


def register():
    global _draw_handle
    bpy.utils.register_class(MODPRO_OT_hud_modal)
    bpy.utils.register_class(MODPRO_OT_hud_reset)
    bpy.utils.register_class(MODPRO_OT_hud_toggle)
    _draw_handle = bpy.types.SpaceView3D.draw_handler_add(draw_callback, (), 'WINDOW', 'POST_PIXEL')
    bpy.app.handlers.load_post.append(_on_load)
    _timer_add(lambda: (_turn_back_on_once(), None)[1], first_interval=0.5)


def unregister():
    _timers_clear()
    global _draw_handle, _running
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    if _draw_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_draw_handle, 'WINDOW')
        _draw_handle = None
    _layout.clear()
    _running = False
    remove_keymaps()
    bpy.utils.unregister_class(MODPRO_OT_hud_toggle)
    bpy.utils.unregister_class(MODPRO_OT_hud_reset)
    bpy.utils.unregister_class(MODPRO_OT_hud_modal)
