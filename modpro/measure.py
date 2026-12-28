# Mako Mesh — Measure & Scale: real-world units, real-size parts, live dimensions
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Measure & Scale: real-world units, parts born at real size, live dimensions in the viewport,
set an exact real size, a scale check, and a 1.75 m human for reference."""


import bpy
import blf
import bmesh
import gpu
from bpy.props import EnumProperty, FloatProperty, StringProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix, Vector

UNITS = {
    # length_unit, factor to meters, suffix, clip start, clip end, view distance, generic part scale
    'M': ('METERS', 1.0, "m", 0.01, 1000.0, 12.0, 0.5),
    'CM': ('CENTIMETERS', 0.01, "cm", 0.001, 100.0, 1.2, 0.05),
    'MM': ('MILLIMETERS', 0.001, "mm", 0.0001, 10.0, 0.12, 0.005),
}
UNIT_ITEMS = [('M', "Meters", "Architecture, furniture, vehicles"),
              ('CM', "Centimeters", "Props, products, everyday objects"),
              ('MM', "Millimeters", "Small parts, jewelry, 3D printing")]

# Real sizes (meters) for hardware: an M8 bolt, its nut, a 4 mm rivet, a 20 cm vent...
REAL_HARDWARE = {
    'BOLT': dict(radius=0.0075, height=0.0053, minor_radius=0.004, shaft_length=0.03),
    'NUT': dict(radius=0.0075, minor_radius=0.004, height=0.0065),
    'RIVET': dict(radius=0.004, height=0.0022),
    'VENT': dict(size_x=0.2, size_y=0.14, height=0.02, frame=0.015),
    'MONKEY': dict(size_x=0.15),
    'SPRING': dict(radius=0.012, minor_radius=0.0015, height=0.05),
}


def real_unit(scene):
    u = scene.get("modpro_real_unit")
    return u if u in UNITS else None


def set_real_scale(context, unit):
    scene = context.scene
    length_unit, _f, _suf, clip_s, clip_e, dist, _g = UNITS[unit]
    us = scene.unit_settings
    us.system = 'METRIC'
    us.scale_length = 1.0
    us.length_unit = length_unit
    us.mass_unit = 'KILOGRAMS'
    us.system_rotation = 'DEGREES'
    scene.gravity = (0.0, 0.0, -9.81)
    scene["modpro_real_unit"] = unit
    for win in context.window_manager.windows:
        for area in win.screen.areas:
            if area.type != 'VIEW_3D':
                continue
            for space in area.spaces:
                if space.type == 'VIEW_3D':
                    space.clip_start = clip_s
                    space.clip_end = clip_e
                    space.overlay.grid_scale = 1.0
                    if space.region_3d is not None:
                        space.region_3d.view_distance = dist
    if scene.camera is not None and scene.camera.type == 'CAMERA':
        scene.camera.data.clip_start = clip_s
        scene.camera.data.clip_end = clip_e


def part_factor(obj):
    """How big the part is compared with Mako's classic 2 m cube (1.0 = same size)."""
    if obj is None:
        return 1.0
    d = max(obj.dimensions) if obj.dimensions.length > 0 else 2.0
    return max(d / 2.0, 1e-5)


def real_sizes(scene, kind, defaults, dist_props):
    """Defaults for a part spawned at the 3D cursor when the scene is in real scale (or None)."""
    unit = real_unit(scene)
    if unit is None:
        return None
    out = dict(defaults)
    if kind in REAL_HARDWARE:
        out.update(REAL_HARDWARE[kind])
        return out
    g = UNITS[unit][6]
    for p in dist_props:
        if p in out:
            out[p] = out[p] * g
    return out


def scale_step_params(obj, params, fields):
    """With real scale on, edit actions left at their default distances follow the size of the part."""
    if obj is None or real_unit(bpy.context.scene) is None:
        return params
    f = part_factor(obj)
    if abs(f - 1.0) < 1e-6:
        return params
    out = dict(params)
    for k, v in params.items():
        prop = fields.get(k)
        kw = getattr(prop, "keywords", {}) if prop is not None else {}
        if kw.get("subtype") == 'DISTANCE' and k != "clean_dist" and isinstance(v, float):
            if abs(v - kw.get("default", v + 1)) < 1e-9:
                out[k] = v * f
    return out


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def fmt(scene, meters):
    us = scene.unit_settings
    meters = meters * (us.scale_length or 1.0)
    unit = real_unit(scene)
    if unit is None and us.system == 'IMPERIAL':
        try:                                    # feet and inches, as Blender shows them
            return bpy.utils.units.to_string('IMPERIAL', 'LENGTH', meters, precision=3,
                                             split_unit=bool(us.use_separate))
        except Exception:
            pass
    if unit is None:
        lu = us.length_unit if us.system == 'METRIC' else 'ADAPTIVE'
        unit = {'METERS': 'M', 'CENTIMETERS': 'CM', 'MILLIMETERS': 'MM'}.get(lu)
        if us.system == 'NONE':
            return _num(meters / (us.scale_length or 1.0))
        if unit is None:
            unit = 'M' if meters >= 1.0 else ('CM' if meters >= 0.01 else 'MM')
    f, suf = UNITS[unit][1], UNITS[unit][2]
    return f"{_num(meters / f)} {suf}"


def _num(v):
    a = abs(v)
    if a >= 100:
        s = f"{v:.0f}"
    elif a >= 10:
        s = f"{v:.1f}"
    else:
        s = f"{v:.2f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


# ---------------------------------------------------------------------------
# What to draw (pure: tested without a viewport)
# ---------------------------------------------------------------------------

AXIS_COLORS = ((0.96, 0.36, 0.38, 1), (0.55, 0.86, 0.32, 1), (0.35, 0.6, 0.98, 1))
EDGE_COLOR = (1.0, 0.82, 0.3, 1)


# Edit Mode selection, found once and reused by both draw callbacks and the next redraws: the mesh is walked again
# only when the selection changes (a select tool), the counts change, or (after edits) at most every SEL_REFRESH s.
# Positions are always read fresh from the cached elements, so moving the selection shows live values.
_sel_cache = {}           # mesh pointer -> [key, edges, verts, time found, dirty]
SEL_REFRESH = 0.3


def _selected(me, bm, max_edges):
    import time
    from itertools import islice
    key = (me.total_vert_sel, me.total_edge_sel, len(bm.verts), len(bm.edges), max_edges)
    c = _sel_cache.get(me.as_pointer())
    now = time.perf_counter()
    if c is not None and c[0] == key and (not c[4] or now - c[3] < SEL_REFRESH):
        if all(e.is_valid for e in c[1]) and all(v.is_valid for v in c[2]):
            return c[1], c[2]
    # the counts say how many there are: stop walking as soon as they are all found
    edges = (list(islice((e for e in bm.edges if e.select), min(max_edges, me.total_edge_sel)))
             if me.total_edge_sel else [])
    vs = list(islice((v for v in bm.verts if v.select), 2)) if (me.total_edge_sel == 0 and me.total_vert_sel == 2) else []
    _sel_cache[me.as_pointer()] = [key, edges, vs, now, False]
    return edges, vs


@bpy.app.handlers.persistent
def _sel_changed(scene, depsgraph):
    """Selection changes reach the depsgraph as shading updates of the mesh: forget that mesh's selection.
    Geometry updates (moving, editing) only mark it to be re-read within SEL_REFRESH."""
    if not _sel_cache:
        return
    for u in depsgraph.updates:
        idb = u.id
        if not isinstance(idb, bpy.types.Mesh):
            continue
        key = idb.original.as_pointer() if getattr(idb, "original", None) is not None else idb.as_pointer()
        c = _sel_cache.get(key)
        if c is None:
            continue
        if u.is_updated_shading:
            _sel_cache.pop(key, None)
        elif u.is_updated_geometry:
            c[4] = True


def measure_items(context, max_objects=8, max_edges=200):
    """Lines (pairs of points, color) and labels (point, text, color) for the selection."""
    scene = context.scene
    lines, labels = [], []
    obj = context.active_object
    if context.mode == 'EDIT_MESH' and obj is not None:
        for o in context.objects_in_mode:
            if o.type != 'MESH':
                continue
            me = o.data
            if me.total_vert_sel == 0:
                continue                        # nothing selected: no walk over the mesh at all
            bm = bmesh.from_edit_mesh(me)
            mw = o.matrix_world
            edges, vs = _selected(me, bm, max_edges)
            for e in edges:
                a, b = mw @ e.verts[0].co, mw @ e.verts[1].co
                lines.append((a, b, EDGE_COLOR))
                labels.append(((a + b) / 2, fmt(scene, (b - a).length), EDGE_COLOR))
            if len(vs) == 2 and me.total_edge_sel == 0:
                a, b = mw @ vs[0].co, mw @ vs[1].co
                lines.append((a, b, (1, 1, 1, 1)))
                labels.append(((a + b) / 2, fmt(scene, (b - a).length), (1, 1, 1, 1)))
        return lines, labels
    objs = [o for o in context.selected_objects if o.type in {'MESH', 'CURVE', 'FONT'}][:max_objects]
    for o in objs:
        lo, hi = Vector(o.bound_box[0]), Vector(o.bound_box[6])
        mw = o.matrix_world
        m3 = mw.to_3x3()
        ax = [(m3 @ Vector(v)).normalized() for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
        off = max(max(o.dimensions) * 0.12, 1e-4)

        def P(x, y, z):
            return mw @ Vector((x, y, z))

        dims = (
            # (axis, start corner, end corner, offset direction)
            (0, P(lo.x, lo.y, lo.z), P(hi.x, lo.y, lo.z), -ax[1]),          # width along the front
            (1, P(hi.x, lo.y, lo.z), P(hi.x, hi.y, lo.z), ax[0]),           # depth along the right side
            (2, P(lo.x, lo.y, lo.z), P(lo.x, lo.y, hi.z), (-ax[0] - ax[1]).normalized()),  # height at the front-left
        )
        for i, a0, b0, d in dims:
            ln = (b0 - a0).length
            if ln < 1e-9:
                continue
            col = AXIS_COLORS[i]
            faint = (col[0], col[1], col[2], 0.45)
            a, b = a0 + d * off, b0 + d * off
            lines.append((a0, a + d * off * 0.25, faint))
            lines.append((b0, b + d * off * 0.25, faint))
            lines.append((a, b, col))
            labels.append(((a + b) / 2 + d * off * 0.35, fmt(scene, ln), col))
    return lines, labels


# ---------------------------------------------------------------------------
# Viewport drawing
# ---------------------------------------------------------------------------

_handles = []


def _show(context):
    wm = context.window_manager
    return getattr(wm, "modpro_ui", None) is not None and wm.modpro_ui.measure_show


def _draw_lines(ctx=None):
    context = ctx or bpy.context
    if not _show(context):
        return
    lines, _labels = measure_items(bpy.context)
    if not lines:
        return
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.line_width_set(2.0)
    gpu.state.depth_test_set('NONE')
    for a, b, col in lines:
        batch = batch_for_shader(shader, 'LINES', {"pos": [a, b]})
        shader.uniform_float("color", col)
        batch.draw(shader)
    gpu.state.line_width_set(1.0)
    gpu.state.blend_set('NONE')


def _draw_labels(ctx=None):
    context = ctx or bpy.context
    if not _show(context):
        return
    region, rv3d = context.region, context.region_data
    if region is None or rv3d is None:
        return
    _lines, labels = measure_items(bpy.context)
    if not labels:
        return
    font = 0
    size = int(13 * context.preferences.system.ui_scale)
    blf.size(font, size)
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    for p, text, col in labels:
        xy = view3d_utils.location_3d_to_region_2d(region, rv3d, p)
        if xy is None:
            continue
        w, h = blf.dimensions(font, text)
        x, y = xy.x - w / 2, xy.y - h / 2
        pad = 4
        quad = [(x - pad, y - pad), (x + w + pad, y - pad), (x + w + pad, y + h + pad), (x - pad, y + h + pad)]
        batch = batch_for_shader(shader, 'TRI_FAN', {"pos": quad})
        shader.uniform_float("color", (0.08, 0.09, 0.1, 0.8))
        batch.draw(shader)
        blf.position(font, x, y, 0)
        blf.color(font, *col)
        blf.draw(font, text)
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# Scale check
# ---------------------------------------------------------------------------

CHECK = []   # (object name, problem, fixable)


def _scale_fixable(o):
    """Fix (apply scale) is safe: the data isn't shared, or every object sharing it has the same scale."""
    from .origin import data_users
    us = data_users(o)
    if len(us) <= 1:
        return True
    if o.modpro.live and o.modpro.kind != 'NONE':
        return False
    return all(all(abs(a - b) <= 1e-6 * max(1.0, abs(b)) for a, b in zip(u.scale, o.scale)) for u in us)


def scale_problems(context):
    out = []
    scene = context.scene
    if real_unit(scene) is None:
        out.append(("", "Scene is not set to real units (press Real Scale)", False))
    elif abs(scene.unit_settings.scale_length - 1.0) > 1e-6:
        out.append(("", "Unit scale is not 1.0: sizes are not in real meters", False))
    for o in scene.objects:
        if o.type not in {'MESH', 'CURVE'} or o.get("modpro_cutter") is not None or o.get("modpro_sim_backup"):
            continue
        if not o.visible_get():
            continue
        sc = o.scale
        fixable = _scale_fixable(o)
        shared = "" if fixable else " (mesh shared with linked duplicates: make it single-user to fix)"
        if any(c < 0 for c in sc):
            out.append((o.name, "Negative (mirrored) scale: normals and bevels can break" + shared, fixable))
        elif any(abs(c - 1.0) > 1e-4 for c in sc):
            out.append((o.name, f"Unapplied scale {_num(sc.x)} × {_num(sc.y)} × {_num(sc.z)}" + shared, fixable))
        dmax = max(o.dimensions)
        if 0 < dmax < 0.001:
            out.append((o.name, f"Tiny: {fmt(scene, dmax)} (smaller than 1 mm)", False))
        elif dmax > 500:
            out.append((o.name, f"Huge: {fmt(scene, dmax)} (bigger than 500 m)", False))
        dmin = min(d for d in o.dimensions if d > 1e-9) if any(d > 1e-9 for d in o.dimensions) else 0
        for m in getattr(o, "modifiers", ()):
            if m.type == 'BEVEL' and m.show_viewport and m.offset_type == 'OFFSET' and dmin and m.width > dmin * 0.5:
                out.append((o.name, f"Bevel ({fmt(scene, m.width)}) is bigger than half the part", False))
            if m.type == 'SOLIDIFY' and m.show_viewport and dmin and abs(m.thickness) > dmin * 2:
                out.append((o.name, f"Solidify ({fmt(scene, abs(m.thickness))}) is thicker than the part", False))
    return out


# ---------------------------------------------------------------------------
# Human reference
# ---------------------------------------------------------------------------

REF_NAME = "Size Reference 1.75 m"


def make_human(context, height=1.75):
    """A simple standing mannequin, feet at the 3D cursor, facing -Y."""
    k = height / 1.75
    bm = bmesh.new()

    def capsule(p0, p1, r, seg=12):
        p0, p1 = Vector(p0) * k, Vector(p1) * k
        axis = p1 - p0
        ln = axis.length
        rot = Vector((0, 0, 1)).rotation_difference(axis.normalized()).to_matrix().to_4x4()
        m = Matrix.Translation((p0 + p1) / 2) @ rot
        bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r * k, radius2=r * k, depth=ln, matrix=m)
        for end in (p0, p1):
            bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=8, radius=r * k, matrix=Matrix.Translation(end))

    for sx in (-1, 1):
        capsule((0.1 * sx, 0, 0.06), (0.1 * sx, 0, 0.48), 0.06)           # shin
        capsule((0.1 * sx, 0, 0.5), (0.1 * sx, 0, 0.9), 0.075)            # thigh
        capsule((0.22 * sx, 0, 1.42), (0.26 * sx, 0, 1.12), 0.045)        # upper arm
        capsule((0.26 * sx, 0, 1.1), (0.28 * sx, 0, 0.84), 0.04)          # forearm
        bmesh.ops.create_cube(bm, size=1, matrix=Matrix.Translation(Vector((0.1 * sx, -0.05, 0.03)) * k)
                              @ Matrix.Diagonal((0.1 * k, 0.24 * k, 0.06 * k, 1)))
    capsule((0, 0, 0.95), (0, 0, 1.42), 0.17, seg=16)                       # torso
    capsule((0, 0, 1.44), (0, 0, 1.52), 0.05)                               # neck
    bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=10, radius=0.11 * k,
                              matrix=Matrix.Translation(Vector((0, 0, 1.64)) * k))
    zmin = min(v.co.z for v in bm.verts)
    zmax = max(v.co.z for v in bm.verts)
    for v in bm.verts:
        v.co.z = (v.co.z - zmin) * (height / (zmax - zmin))
    me = bpy.data.meshes.new(REF_NAME)
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    ob = bpy.data.objects.new(REF_NAME, me)
    context.scene.collection.objects.link(ob)
    ob.location = context.scene.cursor.location
    ob.color = (0.55, 0.75, 0.95, 0.6)
    ob.show_wire = True
    ob.hide_render = True
    ob.hide_select = True
    ob["modpro_reference"] = True
    return ob


# ---------------------------------------------------------------------------
# Operators
# ---------------------------------------------------------------------------

class MODPRO_OT_real_scale(bpy.types.Operator):
    """Put the scene in real-world units: 1 unit = 1 meter, shown in the unit you choose. New parts are born at real size"""
    bl_idname = "modpro.real_scale"
    bl_label = "Real Scale"
    bl_options = {'REGISTER', 'UNDO'}

    unit: EnumProperty(name="Unit", items=UNIT_ITEMS, default='CM')
    off: bpy.props.BoolProperty(name="Off", default=False, options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        if props.off:
            return "Turn real scale off (parts are born at Mako's classic sizes again)"
        return {'M': "Real scale in meters: architecture, furniture, vehicles",
                'CM': "Real scale in centimeters: props, products, everyday objects",
                'MM': "Real scale in millimeters: small parts, jewelry, 3D printing"}[props.unit]

    def execute(self, context):
        if self.off:
            if "modpro_real_unit" in context.scene:
                del context.scene["modpro_real_unit"]
            self.report({'INFO'}, "Real scale off")
            return {'FINISHED'}
        set_real_scale(context, self.unit)
        context.window_manager.modpro_ui.real_unit = self.unit
        self.report({'INFO'}, f"Real scale: 1 unit = 1 m, shown in {UNITS[self.unit][2]}")
        return {'FINISHED'}


class MODPRO_OT_set_real_size(bpy.types.Operator):
    """Type the real size of the part and it is scaled to match exactly (scale applied, bevels stay correct)"""
    bl_idname = "modpro.set_real_size"
    bl_label = "Set Real Size"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Measure", default='LONGEST', items=[
        ('LONGEST', "Longest Side", ""), ('X', "Width (X)", ""), ('Y', "Depth (Y)", ""), ('Z', "Height (Z)", "")])
    size: FloatProperty(name="Real Size", default=1.0, min=1e-6, subtype='DISTANCE', unit='LENGTH', precision=4)

    @classmethod
    def poll(cls, context):
        o = context.active_object
        return context.mode == 'OBJECT' and o is not None and o.type in {'MESH', 'CURVE'}

    def _current(self, o):
        d = o.dimensions
        return max(d) if self.axis == 'LONGEST' else d["XYZ".index(self.axis)]

    def invoke(self, context, event):
        self.size = self._current(context.active_object) or 1.0
        return context.window_manager.invoke_props_dialog(self, width=280)

    def execute(self, context):
        from .origin import _apply_scale
        done = 0
        warn = []
        for o in [o for o in context.selected_objects if o.type in {'MESH', 'CURVE'}]:
            cur = self._current(o)
            if cur <= 1e-9:
                continue
            f = self.size / cur
            o.scale = o.scale * f
            context.view_layer.update()
            why = _apply_scale(o)
            if isinstance(why, str):
                warn.append(why.split(":")[0] + ": size set, scale left unapplied (its mesh is shared)")
            done += 1
        context.view_layer.update()
        if warn:
            self.report({'WARNING'}, f"{done} part(s) set to {fmt(context.scene, self.size)}. " + "; ".join(warn[:3]))
            return {'FINISHED'}
        self.report({'INFO'}, f"{done} part(s) set to {fmt(context.scene, self.size)}")
        return {'FINISHED'}


class MODPRO_OT_scale_check(bpy.types.Operator):
    """Look for parts with unapplied or mirrored scale, absurd sizes, and bevels bigger than the part"""
    bl_idname = "modpro.scale_check"
    bl_label = "Scale Check"
    bl_options = {'REGISTER', 'UNDO'}

    fix: bpy.props.BoolProperty(name="Fix", default=False, options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, props):
        if props.fix:
            return "Apply the scale of every part listed (size stays the same, bevels stay correct)"
        return "Look for parts with unapplied or mirrored scale, absurd sizes, and bevels bigger than the part"

    def execute(self, context):
        if self.fix:
            from .origin import _apply_scale
            if context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
            for name, _p, fixable in list(CHECK):
                o = bpy.data.objects.get(name)
                if fixable and o is not None:
                    _apply_scale(o)          # shared data with different scales isn't listed as fixable
            context.view_layer.update()
        CHECK[:] = scale_problems(context)
        context.window_manager.modpro_ui.scale_checked = True
        n = len(CHECK)
        self.report({'INFO'} if n == 0 else {'WARNING'}, "Scale OK" if n == 0 else f"{n} problem(s) found")
        return {'FINISHED'}


class MODPRO_OT_select_named(bpy.types.Operator):
    """Select this part"""
    bl_idname = "modpro.select_named"
    bl_label = "Select"
    bl_options = {'REGISTER', 'UNDO'}

    name: StringProperty(name="Part", description="The part to select")

    def execute(self, context):
        o = bpy.data.objects.get(self.name)
        if o is None:
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for x in context.selected_objects:
            x.select_set(False)
        o.select_set(True)
        context.view_layer.objects.active = o
        return {'FINISHED'}


class MODPRO_OT_size_reference(bpy.types.Operator):
    """Show/hide a 1.75 m person at the 3D cursor to compare sizes (not rendered, not selectable)"""
    bl_idname = "modpro.size_reference"
    bl_label = "Size Reference"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        refs = [o for o in bpy.data.objects if o.get("modpro_reference")]
        if refs:
            for o in refs:
                me = o.data
                bpy.data.objects.remove(o)
                if me.users == 0:
                    bpy.data.meshes.remove(me)
            return {'FINISHED'}
        us = context.scene.unit_settings
        k = us.scale_length if (us.system != 'NONE' and us.scale_length and us.scale_length > 0) else 1.0
        make_human(context, height=1.75 / k)        # 1.75 real meters, whatever the Unit Scale
        return {'FINISHED'}


class MODPRO_OT_ruler(bpy.types.Operator):
    """Blender's ruler: drag to measure distances and angles anywhere"""
    bl_idname = "modpro.ruler"
    bl_label = "Ruler"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        if context.mode not in {'OBJECT', 'EDIT_MESH'}:
            bpy.ops.object.mode_set(mode='OBJECT')
        try:
            bpy.ops.wm.tool_set_by_id(name="builtin.measure")
        except RuntimeError:
            self.report({'WARNING'}, "Open a 3D viewport to use the ruler")
            return {'CANCELLED'}
        return {'FINISHED'}


classes = (MODPRO_OT_real_scale, MODPRO_OT_set_real_size, MODPRO_OT_scale_check, MODPRO_OT_select_named,
           MODPRO_OT_size_reference, MODPRO_OT_ruler)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    if _sel_changed not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_sel_changed)
    if not bpy.app.background:
        _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw_lines, (), 'WINDOW', 'POST_VIEW'))
        _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw_labels, (), 'WINDOW', 'POST_PIXEL'))


def unregister():
    if _sel_changed in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_sel_changed)
    _sel_cache.clear()
    for h, kind in zip(_handles, ('POST_VIEW', 'POST_PIXEL')):
        try:
            bpy.types.SpaceView3D.draw_handler_remove(h, 'WINDOW')
        except (ValueError, RuntimeError):
            pass
    _handles.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
