# Mako Mesh — Procedural properties stored on every object Mako creates
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Procedural properties stored on every object Mako creates."""

import bpy
import bmesh
from bpy.props import (StringProperty, BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty,
                       IntProperty, PointerProperty)

from . import geometry as geo

MESH_KINDS = {'CUBE', 'PLANE', 'CYLINDER', 'SPHERE', 'TORUS', 'SPRING',
              'SLOT', 'BOLT', 'NUT', 'RIVET', 'VENT', 'MONKEY'}
CURVE_KINDS = {'C_RECT', 'C_CIRCLE', 'C_POLY', 'C_LINE'}

KIND_ITEMS = [
    ('NONE', "None", "", 'BLANK1', 0),
    ('CUBE', "Cube", "", 'MESH_CUBE', 1),
    ('PLANE', "Plane", "", 'MESH_PLANE', 2),
    ('CYLINDER', "Cylinder / Cone", "", 'MESH_CYLINDER', 3),
    ('SPHERE', "Sphere", "", 'MESH_UVSPHERE', 4),
    ('TORUS', "Torus", "", 'MESH_TORUS', 5),
    ('SPRING', "Spring", "", 'FORCE_HARMONIC', 6),
    ('SLOT', "Slot", "", 'MESH_CAPSULE', 7),
    ('MONKEY', "Suzanne", "", 'MESH_MONKEY', 9),
    ('BOLT', "Bolt", "", 'MOD_SCREW', 20),
    ('NUT', "Nut", "", 'SNAP_FACE_CENTER', 21),
    ('RIVET', "Rivet", "", 'LIGHT_HEMI', 22),
    ('VENT', "Vent", "", 'GRID', 23),
    ('C_RECT', "Rectangle", "", 'MESH_PLANE', 10),
    ('C_CIRCLE', "Circle", "", 'CURVE_BEZCIRCLE', 11),
    ('C_POLY', "Polygon", "", 'MESH_CIRCLE', 12),
    ('C_LINE', "Line", "", 'CURVE_PATH', 13),
]


ANCHOR_INDEX = {'MIN': 0, 'CENTER': 1, 'MAX': 2}


def origin_shift(s, verts):
    """Point of the generated geometry that becomes the origin (fixed anchor or offset)."""
    if s.anchor_on and verts:
        shift = []
        for axis, mode in enumerate((s.anchor_x, s.anchor_y, s.anchor_z)):
            lo = min(v[axis] for v in verts)
            hi = max(v[axis] for v in verts)
            shift.append((lo, (lo + hi) / 2, hi)[ANCHOR_INDEX[mode]])
        return tuple(shift)
    return tuple(s.origin_offset)


def _shifted(verts, shift):
    if not any(abs(c) > 0 for c in shift):
        return verts
    sx, sy, sz = shift
    return [(v[0] - sx, v[1] - sy, v[2] - sz) for v in verts]


def fill_bm(bm, data, smooth):
    verts, faces, sharp = data[:3]
    mats = data[3] if len(data) > 3 else None      # optional material index per face (e.g. the Mako's eyes)
    bverts = [bm.verts.new(v) for v in verts]
    bm.verts.ensure_lookup_table()
    for i, f in enumerate(faces):
        try:
            nf = bm.faces.new([bverts[j] for j in f])
        except ValueError:
            continue  # duplicate face (degenerate cases)
        if mats is not None:
            nf.material_index = mats[i]
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        f.smooth = smooth
    if smooth:
        for a, b in sharp:
            e = bm.edges.get((bverts[a], bverts[b]))
            if e:
                e.smooth = False
    bm.normal_update()


def _apply_mesh(obj, data, smooth):
    bm = bmesh.new()
    fill_bm(bm, data, smooth)
    if len(obj.modpro_creases.sets):
        from . import crease
        crease.reapply_bm(obj, bm)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def _apply_curve(obj, pts, closed, smooth):
    cu = obj.data
    cu.splines.clear()
    sp = cu.splines.new('POLY')
    sp.points.add(len(pts) - 1)
    pts3 = _shifted([(x, y, 0.0) for x, y in pts], origin_shift(obj.modpro, [(x, y, 0.0) for x, y in pts]))
    for p, (x, y, z) in zip(sp.points, pts3):
        p.co = (x, y, z, 1.0)
    sp.use_cyclic_u = closed
    sp.use_smooth = smooth
    cu.update_tag()


def mesh_data(obj):
    """Geometry of the procedural base (origin already applied)."""
    s = obj.modpro
    k = s.kind
    if k == 'CUBE':
        data = geo.box(s.size_x, s.size_y, s.size_z, s.seg_x, s.seg_y, s.seg_z, s.base_origin)
    elif k == 'PLANE':
        data = geo.plane(s.size_x, s.size_y, s.seg_x, s.seg_y)
    elif k == 'CYLINDER':
        data = geo.cylinder(s.radius, s.radius_top, s.height, s.segments, s.seg_height,
                            s.cap_fill, s.base_origin)
    elif k == 'SPHERE':
        data = geo.uv_sphere(s.radius, s.segments, s.rings, s.base_origin)
    elif k == 'TORUS':
        data = geo.torus(s.radius, s.minor_radius, s.segments, s.minor_segments, s.base_origin)
    elif k == 'SLOT':
        data = geo.slot(s.size_x, s.size_y, s.height, s.segments, s.base_origin)
    elif k == 'BOLT':
        data = geo.bolt(s.radius, s.height, s.head_type, s.shaft_length, s.minor_radius, s.segments)
    elif k == 'NUT':
        data = geo.nut(s.radius, s.minor_radius, s.height, s.per_side)
    elif k == 'RIVET':
        data = geo.rivet(s.radius, s.height, s.segments, s.rings)
    elif k == 'VENT':
        data = geo.vent(s.size_x, s.size_y, s.height, s.bars, s.frame)
    elif k == 'MONKEY':
        data = geo.monkey(s.size_x, s.base_origin)
    elif k == 'SPRING':
        data = geo.spring(s.radius, s.minor_radius, s.turns, s.height, s.segments,
                          s.minor_segments, s.caps, s.base_origin)
    else:
        return None
    verts, faces, sharp = data[:3]
    return (_shifted(verts, origin_shift(s, verts)), faces, sharp) + tuple(data[3:])


def still_generated(obj):
    """False when the mesh of a live part was changed by hand since Mako made it (other vertex or face counts)."""
    me = obj.data
    was = me.get("_mk_made") if obj.type == 'MESH' else None
    return was is None or was == f"{len(me.vertices)},{len(me.polygons)}"


def rebuild(obj):
    s = obj.modpro
    if not s.live or s.kind == 'NONE' or obj.mode != 'OBJECT':
        return
    k = s.kind
    if k in MESH_KINDS and obj.type == 'MESH':
        h = getattr(obj, "modpro_hist", None)
        if h is not None and len(h.steps) and h.base_mesh is None:
            from . import history
            history.replay(obj)  # new base + every step on top
            return
        data = mesh_data(obj)
        me = obj.data
        if not still_generated(obj):
            s.live = False                   # keep the work: the part is a plain mesh from here on
            try:
                from . import panel
                panel.toast("This part was edited by hand: it keeps your edit, its base sizes are now fixed")
            except Exception:
                pass
            return
        _apply_mesh(obj, data, s.smooth)
        me["_mk_made"] = f"{len(me.vertices)},{len(me.polygons)}"
    elif k in CURVE_KINDS and obj.type == 'CURVE':
        if k == 'C_RECT':
            pts, closed = geo.rectangle(s.size_x, s.size_y, s.corner_radius, s.corner_segments, s.side_divisions,
                                        blend=s.corner_blend,
                                        which=(s.round_bl, s.round_br, s.round_tr, s.round_tl))
        elif k == 'C_POLY':
            pts, closed = geo.polygon(s.sides, s.radius, s.corner_radius, s.corner_segments, s.side_divisions)
        elif k == 'C_CIRCLE':
            pts, closed = geo.circle(s.radius, s.segments)
        else:
            pts, closed = geo.line(s.size_x, s.side_divisions)
        _apply_curve(obj, pts, closed, s.smooth)


PANEL_SHRINK = {'CUBE': ("size_x", "size_y"), 'SLOT': ("size_x", "size_y"),
                'CYLINDER': ("radius", "radius_top"), 'SPHERE': ("radius",)}


def _shrink_walls(src, dst, gap):
    """dst becomes src (an outline pushed along Z) with its side walls moved inwards by gap."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(src)
    bm.normal_update()
    to = {}
    for v in bm.verts:
        ns = []
        for f in v.link_faces:
            if abs(f.normal.z) < 0.5:
                n = f.normal.copy()
                n.z = 0.0
                n.normalize()
                if all(n.dot(o) < 0.9999 for o in ns):
                    ns.append(n)
        if ns:
            m = sum(ns[1:], ns[0].copy())
            k = m.dot(ns[0])
            to[v] = v.co - (m * (gap / k) if k > 0.1 else ns[0] * gap)
    for v, co in to.items():
        v.co = co
    bm.to_mesh(dst)
    bm.free()
    dst.update()


def sync_panel_cutters(obj):
    """Panel cutters (children) copy the main cutter's shape, smaller by the gap."""
    for ch in obj.children:
        gap = ch.get("modpro_gap")
        if gap is None or ch.type != 'MESH':
            continue
        if getattr(obj, "modpro_shape", None) is not None and obj.modpro_shape.is_shape:
            _shrink_walls(obj.data, ch.data, gap)        # a drawn outline: its own mesh, the walls moved in
            continue
        cs, s = ch.modpro, obj.modpro
        cs.live = False
        for k in ("kind", "size_x", "size_y", "size_z", "radius", "radius_top", "height", "segments",
                  "seg_height", "rings", "base_origin", "smooth"):
            setattr(cs, k, getattr(s, k))
        for k in PANEL_SHRINK.get(s.kind, ()):
            full = 2 * gap if k.startswith("size") else gap
            setattr(cs, k, max(getattr(s, k) - full, 1e-4))
        cs.live = True
        rebuild(ch)


def _upd(self, context):
    obj = self.id_data
    if isinstance(obj, bpy.types.Object):
        rebuild(obj)
        if obj.children:
            sync_panel_cutters(obj)


def _upd_radius(self, context):
    """A straight cylinder stays straight: when Top Radius matched the old Radius, it follows the new one
    (otherwise changing Radius on a cylinder silently turned it into a cone)."""
    obj = self.id_data
    prev = obj.get("_mk_rprev") if isinstance(obj, bpy.types.Object) else None
    if self.kind == 'CYLINDER' and prev is not None and abs(self.radius_top - prev) < 1e-6 \
            and abs(self.radius_top - self.radius) > 1e-9:
        obj["_mk_rprev"] = self.radius
        self.radius_top = self.radius          # its own update rebuilds the part
        return
    if isinstance(obj, bpy.types.Object):
        obj["_mk_rprev"] = self.radius
    _upd(self, context)


def F(name, default, mn=0.0, mx=None, unit='LENGTH', desc="", update=None):
    kw = dict(name=name, default=default, min=mn, update=update or _upd, description=desc, step=10, precision=3)
    if unit:
        kw['subtype'] = 'DISTANCE'
    if mx is not None:
        kw['max'] = mx
    return FloatProperty(**kw)


def I(name, default, mn=1, mx=512, desc=""):
    return IntProperty(name=name, default=default, min=mn, max=mx, soft_max=min(mx, 128),
                       update=_upd, description=desc)


def _panel_redraw():
    try:
        from . import panel, hud
        panel.invalidate()
        hud.tag_redraw()
    except Exception:
        pass


class ModProSettings(bpy.types.PropertyGroup):
    kind: EnumProperty(name="Type", items=KIND_ITEMS, default='NONE')
    live: BoolProperty(name="Procedural", default=False, update=_upd,
                       description="While on, the shape is rebuilt whenever a parameter changes")

    size_x: F("Width (X)", 2.0, 0.0001)
    size_y: F("Depth (Y)", 2.0, 0.0001)
    size_z: F("Height (Z)", 2.0, 0.0001)
    seg_x: I("Segments X", 1)
    seg_y: I("Segments Y", 1)
    seg_z: I("Segments Z", 1)

    radius: F("Radius", 1.0, 0.0001, update=_upd_radius)
    radius_top: F("Top Radius", 1.0, 0.0, desc="Use 0 for a pointed cone")
    minor_radius: F("Minor Radius", 0.25, 0.0001)
    height: F("Height", 2.0, 0.0001)
    segments: I("Segments", 32, 3)
    seg_height: I("Height Segments", 1)
    rings: I("Rings", 16, 2)
    minor_segments: I("Minor Segments", 12, 3)
    cap_fill: EnumProperty(name="Cap", update=_upd, default='NGON', items=[
        ('NGON', "N-gon", "A single face on the cap"),
        ('TRIFAN', "Triangles", "Triangle fan to the center"),
        ('NONE', "Open", "No cap"),
    ])

    turns: FloatProperty(name="Turns", default=5.0, min=0.05, soft_max=50, update=_upd)
    caps: BoolProperty(name="Cap Ends", default=True, update=_upd)

    corner_radius: F("Corner Radius", 0.0, 0.0)
    corner_segments: I("Corner Segments", 6, 1, 64)
    corner_blend: EnumProperty(name="Corner Blend", update=_upd, default='G1', items=[
        ('G1', "G1 · Round", "A circular arc: the classic round corner"),
        ('G2', "G2 · Smooth", "Curvature-continuous: the corner flows out of the sides with no visible seam "
                              "(the soft corner of product design)"),
    ])
    round_bl: BoolProperty(name="↙ Bottom Left", default=True, update=_upd, description="Round this corner")
    round_br: BoolProperty(name="↘ Bottom Right", default=True, update=_upd, description="Round this corner")
    round_tr: BoolProperty(name="↗ Top Right", default=True, update=_upd, description="Round this corner")
    round_tl: BoolProperty(name="↖ Top Left", default=True, update=_upd, description="Round this corner")
    side_divisions: I("Side Divisions", 0, 0, 256)
    sides: I("Sides", 6, 3, 128)

    head_type: EnumProperty(name="Head", update=_upd, default='HEX', items=[
        ('HEX', "Hex", ""), ('ROUND', "Round", "")])
    shaft_length: F("Shaft Length", 0.0, 0.0, desc="Part that goes into the surface (0 = head only)")
    per_side: I("Segments per Side", 4, 1, 32)
    bars: I("Bars", 5, 1, 64)
    frame: F("Frame", 0.15, 0.001)

    anchor_on: BoolProperty(name="Pinned Origin", default=False, update=_upd,
                            description="The origin stays pinned to this point when parameters change")
    anchor_x: EnumProperty(name="X", default='CENTER', update=_upd, items=[
        ('MIN', "Min", ""), ('CENTER', "Center", ""), ('MAX', "Max", "")])
    anchor_y: EnumProperty(name="Y", default='CENTER', update=_upd, items=[
        ('MIN', "Min", ""), ('CENTER', "Center", ""), ('MAX', "Max", "")])
    anchor_z: EnumProperty(name="Z", default='CENTER', update=_upd, items=[
        ('MIN', "Base", ""), ('CENTER', "Middle", ""), ('MAX', "Top", "")])
    origin_offset: FloatVectorProperty(name="Origin Offset", size=3, default=(0, 0, 0),
                                       subtype='TRANSLATION', update=_upd)

    base_origin: BoolProperty(name="Origin to Base", default=False, update=_upd,
                              description="Puts the origin at the bottom of the part, resting on the ground")
    smooth: BoolProperty(name="Smooth", default=False, update=_upd,
                         description="Smooth shading")


def _redraw_views(context):
    for win in context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
    if context.window_manager.modpro_ui.hud_enabled:
        from . import hud
        hud.ensure_running()


def _gizmo_upd(self, context):
    for win in context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                for sp in area.spaces:
                    if sp.type == 'VIEW_3D':
                        sp.show_gizmo_tool = not self.gizmo_on
                area.tag_redraw()


def _panel_changed(self, context):
    if self.focus:
        self.focus = ""
    from . import panel
    panel.request_sync(close_sidebar=True)


def _dock_changed(self, context):
    """Panel Place set for everyone (sidebar / preferences): viewports drop their own dock side."""
    _panel_changed(self, context)
    from . import panel
    panel.clear_place_overrides(("panel_dock",))


def _arrange_update(self, context):
    from . import arrange
    arrange.on_change(self, context)


class ModProUI(bpy.types.PropertyGroup):
    # ALIGN / SPREAD rows of the panel (arrange.py)
    align_x: BoolProperty(name="Align X", default=False)
    align_y: BoolProperty(name="Align Y", default=False)
    align_z: BoolProperty(name="Align Z", default=False)
    align_anchor: EnumProperty(name="Line Up", default='CENTER', update=lambda s, c: _arrange_update(s, c), items=[
        ('MIN', "Min", "Line up their low sides"), ('CENTER', "Center", "Line up their centers"),
        ('MAX', "Max", "Line up their high sides")])
    spread_axis: EnumProperty(name="Spread", default='NONE', items=[
        ('NONE', "None", ""), ('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    spread_gap: FloatProperty(name="Gap", default=0.2, min=-100.0, soft_min=0.0, soft_max=10.0, subtype='DISTANCE',
                              update=lambda s, c: _arrange_update(s, c),
                              description="Space between the parts laid in a row")
    """Interface options (for the whole session)."""
    fit: FloatProperty(name="Size on Selection", default=0.5, min=0.05, max=3.0, subtype='FACTOR',
                       description="Size of the new part relative to the selected face/edge")
    mirror_pivot: EnumProperty(name="Center", default='SELF', items=[
        ('SELF', "Part", "Mirror around the part's own origin", 'ORIENTATION_LOCAL', 0),
        ('CURSOR', "Cursor", "Mirror around the 3D cursor", 'PIVOT_CURSOR', 1),
        ('ACTIVE', "Active", "Mirror the selected parts around the active object", 'PIVOT_ACTIVE', 2),
        ('WORLD', "World", "Mirror around the world origin, on the world axes", 'ORIENTATION_GLOBAL', 3),
    ])
    mirror_bisect: BoolProperty(name="Bisect", default=True,
                                description="Cuts away whatever crosses the axis before mirroring")
    cut_operation: EnumProperty(name="Operation", default='DIFFERENCE', items=[
        ('DIFFERENCE', "Cut", "Removes the cutter's volume", 'SELECT_SUBTRACT', 0),
        ('UNION', "Union", "Adds the volume", 'SELECT_EXTEND', 1),
        ('INTERSECT', "Intersect", "Keeps only what is inside both", 'SELECT_INTERSECT', 2),
        ('SLICE', "Slice", "Splits the part in two: the cut piece becomes its own part", 'MOD_EDGESPLIT', 3),
        ('PANEL', "Panel", "Cuts a hole and leaves a panel inside it with a gap (like a hatch)", 'MESH_PLANE', 4),
    ])
    cut_gap: FloatProperty(name="Gap", default=0.02, min=0.0, subtype='DISTANCE', precision=3,
                           description="Space between the panel and the hole")
    live_kind: EnumProperty(name="Part", default='RIVET', items=[
        ('CUBE', "Cube", ""), ('CYLINDER', "Cylinder", ""), ('SPHERE', "Sphere", ""), ('TORUS', "Torus", ""),
        ('BOLT', "Bolt", ""), ('NUT', "Nut", ""), ('RIVET', "Rivet", ""), ('VENT', "Vent", ""),
        ('SLOT', "Slot", ""), ('SPRING', "Spring", "")])
    live_scale: FloatProperty(name="Size", default=1.0, min=0.05, max=5.0,
                              description="Size of placed parts, relative to the live part")
    radial_count: IntProperty(name="Copies", default=6, min=2, max=256)
    radial_axis: EnumProperty(name="Axis", default='Z', items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    radial_pivot: EnumProperty(name="Center", default='CURSOR', items=[
        ('CURSOR', "Cursor 3D", "Rotate around the 3D cursor", 'PIVOT_CURSOR', 0),
        ('ORIGIN', "Origin", "Rotate around the part's origin", 'ORIENTATION_LOCAL', 1),
    ])
    hud_enabled: BoolProperty(name="Adjust Balloon", default=True,
                              description="Show the floating box with parameters next to the geometry",
                              update=lambda self, ctx: _redraw_views(ctx))
    hud_collapsed: BoolProperty(name="Collapsed", default=False, update=lambda self, ctx: _redraw_views(ctx))
    hud_dx: FloatProperty(default=0.0)
    hud_dy: FloatProperty(default=0.0)
    hud_pin: BoolProperty(default=False)
    hud_px: FloatProperty(default=0.0)
    hud_py: FloatProperty(default=0.0)
    origin_x: EnumProperty(name="X", default='CENTER', items=[
        ('MIN', "Min", "−X side"), ('CENTER', "Center", ""), ('MAX', "Max", "+X side")])
    origin_y: EnumProperty(name="Y", default='CENTER', items=[
        ('MIN', "Min", "−Y side"), ('CENTER', "Center", ""), ('MAX', "Max", "+Y side")])
    origin_z: EnumProperty(name="Z", default='MIN', items=[
        ('MIN', "Base", "Bottom"), ('CENTER', "Middle", ""), ('MAX', "Top", "Top")])
    cursor_x: EnumProperty(name="X", default='CENTER', items=[
        ('MIN', "Min", "-X side"), ('CENTER', "Center", ""), ('MAX', "Max", "+X side")])
    cursor_y: EnumProperty(name="Y", default='CENTER', items=[
        ('MIN', "Min", "-Y side"), ('CENTER', "Center", ""), ('MAX', "Max", "+Y side")])
    cursor_z: EnumProperty(name="Z", default='MAX', items=[
        ('MIN', "Bottom", ""), ('CENTER', "Middle", ""), ('MAX', "Top", "")])
    cursor_align: BoolProperty(name="Align Rotation", default=False,
                               description="Also rotate the 3D cursor to match the part (or the selected face)")
    handles: BoolProperty(name="Viewport Handles", default=True,
                          description="Show arrows on the part to drag its parameters directly in the viewport",
                          update=lambda self, ctx: _redraw_views(ctx))
    part_handles: BoolProperty(name="Size Handles on Parts", default=False,
                               description="Arrows on a new part to drag its size (X red, Y green, Z blue). Off: "
                                           "Blender's move gizmo only; sizes are in the part's balloon",
                               update=lambda self, ctx: _redraw_views(ctx))
    handle_size: FloatProperty(name="Handle Size", default=1.0, min=0.3, max=3.0,
                               update=lambda self, ctx: _redraw_views(ctx))
    sim_fabric: EnumProperty(name="Fabric", default='COTTON', items=[
        ('SILK', "Silk", "Light and flowy"), ('COTTON', "Cotton", "Everyday fabric"),
        ('LEATHER', "Leather", "Thick and stiff"), ('RUBBER', "Rubber", "Stretchy, good for inflating")])
    hud_place: EnumProperty(name="Balloon Position", default='DOCK', update=lambda self, ctx: _redraw_views(ctx), items=[
        ('DOCK', "Docked", "Balloons sit in a column on the right side of the view: they never move"),
        ('FLOAT', "Floating", "Balloons follow the part and glide smoothly when the view turns")])
    hud_steps: EnumProperty(name="Balloons", default='ACTIVE', items=[
        ('ACTIVE', "Selected Step", "Only the balloon of the step selected in the History (clean screen)"),
        ('ALL', "All Steps", "A balloon for every History step")])
    gizmo_on: BoolProperty(name="Mako Gizmo", default=False, update=_gizmo_upd,   # kept for saved files; Blender's gizmo is used
                           description="Mako's own move/rotate/scale gizmo on the selection in Edit Mode "
                                       "(Blender's tool gizmo is hidden while it is on)")
    gizmo_orient: EnumProperty(name="Axes", default='NORMAL', items=[
        ('NORMAL', "Component", "Follow the selection: Z = normal, X = along the edge"),
        ('LOCAL', "Local", "The part's axes"), ('GLOBAL', "World", "World axes")])
    gizmo_size: FloatProperty(name="Gizmo Size", default=1.0, min=0.3, max=3.0)
    ref_p1: FloatVectorProperty(size=3, subtype='XYZ')
    ref_p2: FloatVectorProperty(size=3, subtype='XYZ')
    rig_axis: EnumProperty(name="Axis", default='X', items=[('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")],
                           description="Part axis to turn around / slide along (Object Mode)")
    rig_angle: FloatProperty(name="Angle", default=1.5707963, subtype='ANGLE', description="How far a hinge turns")
    rig_distance: FloatProperty(name="Distance", default=0.0, subtype='DISTANCE',
                                description="How far a slide moves (0 = the part's own length)")
    rig_group: StringProperty(name="Group", default="", description="Share one slider (e.g. Aileron, Flaps, Doors)")
    rig_factor: FloatProperty(name="Factor", default=1.0, min=-2.0, max=2.0,
                              description="How the part follows its group: −1 = opposite (other wing)")
    rig_active: StringProperty(default="")
    nature_active: StringProperty(default="")
    emboss_active: StringProperty(default="")
    focus: StringProperty(default="", description="Section shown alone (empty = all)")
    tab_rail: BoolProperty(name="Section Tabs on the Side", default=True,
                           description="Section tabs in a column on the panel's edge, one below the other, so the "
                                       "sections get the whole height (off: two rows at the top)")
    panel_style: EnumProperty(name="Panel Style", default='A2', items=[
        ('A2', "A2 · Graphite", "The compact charcoal panel: Pivot buttons, favorites, six category tabs and a "
                               "tool grid; the box is only as tall as what it shows"),
        ('CLASSIC', "Classic", "The original full-height panel with every section as a card")],
        description="How the Mako panel in the 3D view looks")
    panel_tone: EnumProperty(name="Panel Tone", default='BLACK', items=[
        ('BLACK', "Black", "Near-black panel, like the classic one"),
        ('GRAPHITE', "Graphite", "Charcoal gray with a soft gradient"),
        ('ABYSS', "Abyss", "Deepest black: for dark rooms and dark viewports")],
        update=lambda self, context: _panel_redraw(),
        description="The color of the A2 panel")
    panel_darkness: FloatProperty(name="Darkness", default=0.0, min=0.0, max=1.0, subtype='FACTOR',
                                  update=lambda self, context: _panel_redraw(),
                                  description="Make the panel darker still (text and category colors stay the same)")
    pivot_bar: BoolProperty(name="Pivot Bar", default=True,
                            description="Origin, 3D cursor and mirror buttons always at the top of the Mako panel")
    use_classic_sidebar: BoolProperty(name="Classic Sidebar Menu", default=False,
                                      description="The Mako tab of the sidebar (N) shows the old list menu instead of "
                                                  "opening the Mako panel")
    panel_collapsed: BoolProperty(name="Panel Collapsed", default=False, options={'HIDDEN'},
                                  description="The panel is tucked away to a small tab; sections taken out of it stay")
    panel_show: BoolProperty(name="Mako Panel", default=True,
                             description="The Mako panel in the 3D view (Ctrl+Alt+Shift+Space). "
                                         "While it is on, the sidebar only shows the settings it opens",
                             update=lambda self, ctx: _panel_changed(self, ctx))
    panel_dock: EnumProperty(name="Panel Position", default='RIGHT', items=[
        ('RIGHT', "Docked Right", "Fixed to the right edge, full height, like a sidebar "
                                  "(the navigation gizmo is hidden while it is there)"),
        ('LEFT', "Docked Left", "Fixed to the left edge, next to the toolbar, full height"),
        ('FLOAT', "Floating", "A card you move by dragging its header (drop it on an edge to dock it)")],
        update=lambda self, ctx: _dock_changed(self, ctx))
    panel_fx: FloatProperty(default=-1.0, options={'HIDDEN'})      # floating: left edge (region px); -1 = by the gizmo
    panel_fy: FloatProperty(default=0.0, options={'HIDDEN'})       # floating: distance from the top (region px)
    panel_fh: FloatProperty(default=0.0, options={'HIDDEN'})       # floating height (0 = 78 % of the view)
    lib_tab: EnumProperty(name="Library", default='MATERIALS', items=[      # the parts live in Create › Parts
        ('MATERIALS', "Materials", "Ready materials with edge wear and dirt"),
        ('KITS', "My Kits", "Your own saved parts, in every project")])
    lib_mat_group: EnumProperty(name="Group", default='ALL', items=[
        ('ALL', "All", ""), ('SIMPLE', "Simple", ""), ('PLASTIC', "Plastic", ""), ('METAL', "Metal", ""),
        ('GLASS', "Glass", "")])
    lib_m_size: EnumProperty(name="Metric Size", default='M8', items=[
        ('M3', "M3", ""), ('M4', "M4", ""), ('M5', "M5", ""), ('M6', "M6", ""), ('M8', "M8", ""),
        ('M10', "M10", ""), ('M12', "M12", ""), ('M16', "M16", "")])
    lib_bolt_head: EnumProperty(name="Bolt Head", default='HEX', items=[
        ('HEX', "Hex", "A hex head, for a wrench"), ('ROUND', "Round", "A round (button) head")],
        description="The head of the bolts Create › Parts adds (right-click Bolt)")
    lib_bolt_shaft: BoolProperty(name="Shaft", default=False,
                                 description="Bolts from Create › Parts get a threaded shaft (2.5 × the M size)")
    cable_active: StringProperty(default="")
    retopo_density: EnumProperty(name="Density", default='MEDIUM', items=[
        ('LOW', "Low", "Few big quads"), ('MEDIUM', "Medium", "Balanced"), ('HIGH', "High", "More detail"),
        ('ULTRA', "Ultra", "Close-ups"), ('CUSTOM', "Custom", "Choose the edge length")])
    retopo_edge: FloatProperty(name="Edge Length", default=0.1, min=1e-4, subtype='DISTANCE', precision=4)
    retopo_sharp: BoolProperty(name="Keep Sharp", default=True, description="Try to keep hard corners crisp")
    retopo_symmetry: EnumProperty(name="Symmetry", default='NONE', items=[
        ('NONE', "Off", ""), ('X', "X", ""), ('Y', "Y", ""), ('Z', "Z", "")])
    retopo_relax: IntProperty(name="Relax", default=6, min=0, max=50, description="Even out the quads")
    multicut_snap: IntProperty(name="Snap Step", default=10, min=1, max=50, subtype='PERCENTAGE',
                               description="With Shift, Multi-Cut points jump in steps of this % of the edge")
    measure_show: BoolProperty(name="Show Dimensions", default=False,
                               description="Show the size of the selected parts (and selected edges in Edit Mode) in the viewport")
    real_unit: EnumProperty(name="Unit", default='CM', items=[
        ('M', "m", "Meters: architecture, furniture, vehicles"),
        ('CM', "cm", "Centimeters: props, products, everyday objects"),
        ('MM', "mm", "Millimeters: small parts, jewelry, 3D printing")])
    scale_checked: BoolProperty(default=False)
    sim_shape: EnumProperty(name="Collision", default='AUTO', items=[
        ('AUTO', "Auto", "Box/sphere/cylinder for those parts, hull for convex parts, real mesh for hollow ones"),
        ('CONVEX_HULL', "Hull", "Shrink-wrapped outer shape: fast and stable"),
        ('MESH', "Mesh", "Exact shape with holes and cavities: slower")])
    sim_count: IntProperty(name="Count", default=30, min=1, max=500, description="How many copies to drop in")
    sim_pieces: IntProperty(name="Pieces", default=12, min=2, max=200, description="How many pieces to break into")
    sim_from_cursor: BoolProperty(name="Impact at Cursor", default=False,
                                  description="Smaller pieces around the 3D cursor, and the blast starts there")
    sim_slack: FloatProperty(name="Slack", default=1.25, min=1.0, max=3.0,
                             description="How much longer than the straight distance (more = hangs lower)")
    sim_thickness: FloatProperty(name="Thickness", default=0.04, min=0.002, max=1.0, subtype='DISTANCE')
    sim_quality: EnumProperty(name="Quality", default='PREVIEW', items=[
        ('DRAFT', "Draft", "Fast and blocky, plays live while you adjust"),
        ('PREVIEW', "Preview", "Good to judge the look, still plays live"),
        ('FINAL', "Final", "Fine detail and extra noise, needs a bake")])
    sim_resolution: IntProperty(name="Detail", default=64, min=16, max=512,
                                description="Fire/smoke resolution: higher = more detail, slower")
    origin_keep: BoolProperty(name="Keep Pinned", default=True,
                              description="On procedural parts the origin stays at this point when you change parameters")
    remesh_size: FloatProperty(name="Detail", default=0.03, min=0.001, soft_max=0.5, subtype='DISTANCE',
                               precision=3, description="Voxel size: smaller = more detail")


def register():
    bpy.utils.register_class(ModProSettings)
    bpy.utils.register_class(ModProUI)
    bpy.types.Object.modpro = PointerProperty(type=ModProSettings)
    bpy.types.WindowManager.modpro_ui = PointerProperty(type=ModProUI)


def unregister():
    del bpy.types.WindowManager.modpro_ui
    del bpy.types.Object.modpro
    bpy.utils.unregister_class(ModProUI)
    bpy.utils.unregister_class(ModProSettings)
