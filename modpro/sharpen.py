# Mako Mesh — Sharpen: one click from a blocked-out part to a finished hard-surface look
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Sharpen: one click from a blocked-out part to a finished hard-surface look.

Sharpen marks every edge sharper than the angle as sharp and gives it bevel weight 1 (Blender's own
``bevel_weight_edge``, so other tools read it too), shades the part smooth, and adds / refreshes three modifiers after
the cuts: "Sharpen Bevel" (by weight; while boolean cuts are still live it bevels by angle, which also catches the cut
seams), "Sharpen Smooth" (auto smooth by angle, after the bevel) and "Sharpen Normals" (Weighted Normal, keep sharp).
Soft / Medium / Hard presets set angle, width and segments; everything is in the redo panel and in the History step.

Step: apply everything up to the bevel (the cuts too) and Sharpen again with a smaller bevel (bevel on bevel). The
next width is kept under half the narrowest bevel face, and the applied mesh is cleaned of the slivers the bevel
leaves, so the second pass never makes zero-area faces.

Cuts made after Sharpen get the bevel too: a new cut on a sharpened part switches an Auto bevel to bevel by angle
(the cut seams carry no weight). The part's shading then comes from the Sharpen modifiers alone, so the shading
capture / restore pair the cuts add on curved parts is not stacked on top (one Geometry Nodes modifier, not three).
Clear Sharp: clear sharp / bevel weight (crease, seam optional) and take the Sharpen modifiers off — a History step.

What was already in Mako: Clean + Bevel (bevels.py, SMART_CLEAN) also cleans, marks and bevels; it writes its own
weight attribute and dissolves flat faces. Sharpen is the non-destructive flow: it never changes the topology
(unless you ask it to apply the cuts) and keeps the marks you made by hand (Additive).
"""

from math import radians

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty

from . import hsteps

BEV, SMOOTH, WN = "Sharpen Bevel", "Sharpen Smooth", "Sharpen Normals"
WELD = "Sharpen Weld"     # collapses the zero-size faces the Bevel modifier leaves where bevels meet
GROUP = "Mako Auto Smooth"
BW = "bevel_weight_edge"


def _upd(self, context):
    from . import history
    history._step_upd(self, context)


PRESETS = {
    # angle, width (fraction of the part's size), segments, profile
    'SOFT': (radians(40), 0.03, 4, 0.5),
    'MEDIUM': (radians(30), 0.015, 3, 0.5),
    'HARD': (radians(20), 0.006, 2, 0.5),
}

hsteps.fields({
    "sh_limit": EnumProperty(name="Bevel By", default='AUTO', update=_upd, items=[
        ('AUTO', "Auto", "By weight; by angle while boolean cuts are still live (their seams have no weight)"),
        ('WEIGHT', "Weight", "Only the edges this step (or you) gave bevel weight"),
        ('ANGLE', "Angle", "Every edge sharper than the angle, decided by the modifier")]),
    "sh_smooth": BoolProperty(name="Auto Smooth", default=True, update=_upd,
                              description="Smooth shading split at the angle after the bevel (Smooth by Angle)"),
    "sh_additive": BoolProperty(name="Additive", default=True, update=_upd,
                                description="Keep the sharp edges and bevel weights already on the part"),
    "sh_clear_sharp": BoolProperty(name="Sharp", default=True, update=_upd),
    "sh_clear_weight": BoolProperty(name="Bevel Weight", default=True, update=_upd),
    "sh_clear_crease": BoolProperty(name="Crease", default=False, update=_upd),
    "sh_clear_seam": BoolProperty(name="Seam", default=False, update=_upd),
    "sh_clear_mods": BoolProperty(name="Remove Modifiers", default=True, update=_upd,
                                  description="Take the Sharpen Bevel / Smooth / Normals modifiers off"),
})


# ---------------------------------------------------------------------------
# modifiers
# ---------------------------------------------------------------------------

def smooth_group():
    g = bpy.data.node_groups.get(GROUP)
    if g is not None and g.get("mako_auto_smooth"):
        return g
    g = bpy.data.node_groups.new(GROUP, 'GeometryNodeTree')
    g["mako_auto_smooth"] = 1
    g.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    a = g.interface.new_socket("Angle", in_out='INPUT', socket_type='NodeSocketFloat')
    a.subtype = 'ANGLE'
    a.default_value = radians(30)
    a.min_value = 0.0
    a.max_value = radians(180)
    g.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    N, L = g.nodes, g.links
    gi, go = N.new('NodeGroupInput'), N.new('NodeGroupOutput')
    ang = N.new('GeometryNodeInputMeshEdgeAngle')
    cmp = N.new('FunctionNodeCompare')
    cmp.data_type = 'FLOAT'
    cmp.operation = 'LESS_EQUAL'
    L.new(ang.outputs["Unsigned Angle"], cmp.inputs[0])
    L.new(gi.outputs[1], cmp.inputs[1])
    was = N.new('GeometryNodeInputEdgeSmooth')
    both = N.new('FunctionNodeBooleanMath')
    both.operation = 'AND'
    L.new(cmp.outputs[0], both.inputs[0])
    L.new(was.outputs[0], both.inputs[1])
    se = N.new('GeometryNodeSetShadeSmooth')
    se.domain = 'EDGE'
    L.new(gi.outputs[0], se.inputs["Geometry"])
    L.new(both.outputs[0], se.inputs["Shade Smooth"])
    sf = N.new('GeometryNodeSetShadeSmooth')
    sf.domain = 'FACE'
    sf.inputs["Shade Smooth"].default_value = True
    L.new(se.outputs[0], sf.inputs["Geometry"])
    L.new(sf.outputs[0], go.inputs[0])
    return g


def _angle_socket(g):
    for it in g.interface.items_tree:
        if getattr(it, "in_out", None) == 'INPUT' and it.name == "Angle":
            return it.identifier
    return None


def set_input(mod, ident, value):
    """A Geometry Nodes modifier input (Blender 5: modifier.properties.inputs.<id>.value; older: mod[id])."""
    if ident is None:
        return
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props, "inputs"):
        s = getattr(props.inputs, ident, None)
        if s is not None:
            if abs(s.value - value) > 1e-7:
                s.value = value
            return
    try:
        mod[ident] = value
    except (TypeError, KeyError):
        pass


def get_input(mod, ident):
    props = getattr(mod, "properties", None)
    if props is not None and hasattr(props, "inputs"):
        s = getattr(props.inputs, ident, None)
        if s is not None:
            return s.value
    try:
        return mod[ident]
    except (TypeError, KeyError):
        return None


def live_cuts(obj, before=None):
    """Boolean / seam cuts (and any boolean) in the stack before the given modifier."""
    from .hs_tools import seam_info
    out = []
    for m in obj.modifiers:
        if before is not None and m.name == before:
            break
        if m.type == 'BOOLEAN' or seam_info(m) is not None:
            out.append(m)
    return out


def _move_after(obj, name, after):
    i = obj.modifiers.find(name)
    j = obj.modifiers.find(after)
    if i < 0 or j < 0:
        return
    want = j + 1 if i > j else j
    if i != want:
        obj.modifiers.move(i, want)


def _place_bevel(obj, m):
    """After the cuts / mirror / arrays, before subdivision / weighted normals / triangulate / shade restore."""
    mods = list(obj.modifiers)
    idx = mods.index(m)
    stop = {'SUBSURF', 'WEIGHTED_NORMAL', 'TRIANGULATE', 'MULTIRES'}
    first = next((k for k, mm in enumerate(mods) if mm != m and (mm.type in stop or mm.name in {SMOOTH, WN}
                                                                   or mm.name == "MP Shade Restore")), None)
    if first is not None and first < idx:
        obj.modifiers.move(idx, first)


def sync_mods(obj, p, width):
    if p.sh_smooth or p.sc_harden:
        drop_shading_pair(obj)
    bev = obj.modifiers.get(BEV)
    if width > 0:
        if bev is None or bev.type != 'BEVEL':
            bev = obj.modifiers.new(BEV, 'BEVEL')
        _place_bevel(obj, bev)
        bev.width = width
        bev.segments = p.sc_segments
        bev.profile = p.profile
        bev.offset_type = 'OFFSET'
        bev.use_clamp_overlap = True
        bev.miter_outer = 'MITER_ARC'
        bev.harden_normals = False
        bev.angle_limit = p.sc_sharp_angle
        lim = p.sh_limit
        if lim == 'AUTO':
            lim = 'ANGLE' if live_cuts(obj, BEV) else 'WEIGHT'
        bev.limit_method = lim
        if lim == 'WEIGHT' and hasattr(bev, "edge_weight"):     # 4.2 reads bevel_weight_edge (= BW) itself
            bev.edge_weight = BW
    elif bev is not None:
        obj.modifiers.remove(bev)
        bev = None
    we = obj.modifiers.get(WELD)
    if bev is not None:
        if we is None or we.type != 'WELD':
            we = obj.modifiers.new(WELD, 'WELD')
            we.show_expanded = False
        we.mode = 'CONNECTED'
        we.merge_threshold = max(width * 0.01, 1e-7)    # points a clamped bevel stacks up
        _move_after(obj, WELD, BEV)
    elif we is not None:
        obj.modifiers.remove(we)
        we = None
    sm = obj.modifiers.get(SMOOTH)
    if p.sh_smooth:
        if sm is None or sm.type != 'NODES':
            sm = obj.modifiers.new(SMOOTH, 'NODES')
            sm.show_expanded = False
        g = smooth_group()
        if sm.node_group is not g:
            sm.node_group = g
        set_input(sm, _angle_socket(g), float(p.sc_sharp_angle))
        if bev is not None:
            _move_after(obj, SMOOTH, WELD if we is not None else BEV)
        else:
            _place_bevel(obj, sm)
    elif sm is not None:
        obj.modifiers.remove(sm)
        sm = None
    wn = obj.modifiers.get(WN)
    if p.sc_harden:
        if wn is None or wn.type != 'WEIGHTED_NORMAL':
            wn = obj.modifiers.new(WN, 'WEIGHTED_NORMAL')
        wn.keep_sharp = True
        wn.mode = 'FACE_AREA'
        wn.weight = 50
        after = SMOOTH if sm is not None else (WELD if we is not None else None)
        if after is not None:
            _move_after(obj, WN, after)
        else:
            _place_bevel(obj, wn)
    elif wn is not None:
        obj.modifiers.remove(wn)


# ---------------------------------------------------------------------------
# the step functions
# ---------------------------------------------------------------------------

def _layers(bm, p):
    if bm.edges.layers.float.get(BW) is None:
        bm.edges.layers.float.new(BW)
        return True
    return False


def hard_edges(bm, angle):
    out = []
    for e in bm.edges:
        if not e.is_manifold:
            continue
        a = e.calc_face_angle(0.0)
        if a > angle and a > 1e-4:
            out.append(e)
    return out


def sharpen(bm, p):
    if not len(bm.faces):
        return False
    _layers(bm, p)
    bw = bm.edges.layers.float.get(BW)
    hard = set(hard_edges(bm, p.sc_sharp_angle))
    for e in bm.edges:
        h = e in hard
        if p.sh_additive:
            if h:
                e.smooth = False
                e[bw] = 1.0
        else:
            e.smooth = not h
            e[bw] = 1.0 if h else 0.0
    for f in bm.faces:
        f.smooth = True
    obj = getattr(p, "id_data", None)
    if obj is not None and getattr(obj, "type", None) == 'MESH':
        sync_mods(obj, p, p.sc_width)
    sharpen.last = len(hard)
    return True


sharpen.last = 0


def clear_sharp(bm, p):
    cl = bm.edges.layers.float.get("crease_edge")
    bw = bm.edges.layers.float.get(BW)
    n = 0
    for e in bm.edges:
        hit = False
        if p.sh_clear_sharp and not e.smooth:
            e.smooth = True
            hit = True
        if p.sh_clear_weight and bw is not None and e[bw] > 0:
            e[bw] = 0.0
            hit = True
        if p.sh_clear_crease and cl is not None and e[cl] > 0:
            e[cl] = 0.0
            hit = True
        if p.sh_clear_seam and e.seam:
            e.seam = False
            hit = True
        n += hit
    obj = getattr(p, "id_data", None)
    if obj is not None and getattr(obj, "type", None) == 'MESH' and p.sh_clear_mods:
        for name in (BEV, WELD, SMOOTH, WN):
            m = obj.modifiers.get(name)
            if m is not None:
                obj.modifiers.remove(m)
    clear_sharp.last = n
    return True


clear_sharp.last = 0


def _mods(st):
    return {BEV, WELD, SMOOTH, WN}


def _claimed(st):
    return ({BEV, WELD} if st.sc_width > 0 else set()) | ({SMOOTH} if st.sh_smooth else set()) | \
        ({WN} if st.sc_harden else set())


hsteps.kind('SHARPEN', sharpen, "Sharpen", "bevel",
            [("sc_sharp_angle", "Angle"), ("sc_width", "Bevel Width"), ("sc_segments", "Segments"),
             ("profile", "Profile"), ("sh_limit", "Bevel By"), ("sh_smooth", "Auto Smooth"),
             ("sc_harden", "Weighted Normals"), ("sh_additive", "Additive")],
            needs=None, mods=_mods, claimed=_claimed, layers=_layers)
hsteps.kind('SHARP_CLEAR', clear_sharp, "Clear Sharp", "cleanup",
            [("sh_clear_sharp", "Sharp"), ("sh_clear_weight", "Bevel Weight"), ("sh_clear_crease", "Crease"),
             ("sh_clear_seam", "Seam"), ("sh_clear_mods", "Remove Modifiers")], needs=None)


# ---------------------------------------------------------------------------
# operators
# ---------------------------------------------------------------------------

def _part(context):
    o = context.active_object
    from .hs_tools import CUTTER_TAG
    if o is not None and o.get(CUTTER_TAG) is not None and o.parent is not None:
        o = o.parent
    return o if o is not None and o.type == 'MESH' else None


def size_of(obj):
    """The part's size in its own (mesh) units: the bevel width lives on the mesh, before the object scale."""
    d = obj.dimensions
    s = max(abs(x) for x in obj.scale) or 1.0
    return max(max(d) / s, 1e-4)


def apply_mods_upto(context, obj, last_name, include=True):
    """Apply the modifiers from the top of the stack down to last_name (cuts through apply_cutters, so the cutters
    go away too). Returns (ok, message)."""
    if obj.data.shape_keys is not None:
        return False, "the part has shape keys: modifiers can't be applied (Blender)"
    from .hs_tools import CUTTER_TAG, cut_mods
    with context.temp_override(object=obj, active_object=obj, selected_objects=[obj]):
        if any(c is not None and c.get(CUTTER_TAG) is not None for _m, c, _o in cut_mods(obj)):
            bpy.ops.modpro.apply_cutters()
        names = []
        for m in obj.modifiers:
            if m.name == last_name and not include:
                break
            names.append(m.name)
            if m.name == last_name:
                break
        for n in names:
            if obj.modifiers.get(n) is None:
                continue
            try:
                bpy.ops.object.modifier_apply(modifier=n)
            except RuntimeError as e:
                return False, f"'{n}' could not be applied ({e})"
    return True, ""


def clean_applied(obj, width):
    """After the bevel is applied: weld the points the clamped bevel stacked on each other and drop the zero-area
    faces it left, so the next pass starts from a clean mesh. Returns how many points went."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    try:
        n = len(bm.verts)
        bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=max(width * 0.01, 1e-7))
        bmesh.ops.dissolve_degenerate(bm, edges=bm.edges[:], dist=max(width * 0.01, 1e-7))
        n -= len(bm.verts)
        if n:
            bm.to_mesh(obj.data)
            obj.data.update()
        return n
    finally:
        bm.free()


def narrowest(obj, angle, q=0.1):
    """How narrow the faces next to the edges the next pass will bevel are (their height over that edge, in mesh
    units): the q-quantile, so one sliver doesn't shrink the whole pass (the weld takes care of slivers)."""
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    try:
        hs = []
        for e in hard_edges(bm, angle):
            L = e.calc_length()
            if L < 1e-12:
                continue
            for f in e.link_faces:
                h = f.calc_area() / L * (2.0 if len(f.verts) == 3 else 1.0)
                if h > 1e-9:
                    hs.append(h)
        if not hs:
            return 0.0
        hs.sort()
        return hs[min(int(len(hs) * q), len(hs) - 1)]
    finally:
        bm.free()


class _SharpenProps:
    preset: EnumProperty(name="Preset", default='MEDIUM', items=[
        ('SOFT', "Soft", "Wide, round bevels on the main edges (40°)"),
        ('MEDIUM', "Medium", "The usual hard-surface bevel (30°)"),
        ('HARD', "Hard", "Tight bevels on more edges (20°)"),
        ('CUSTOM', "Custom", "Your own values below")])
    booleans: EnumProperty(name="Booleans", default='KEEP', items=[
        ('KEEP', "Keep Live", "Leave the cuts live (the bevel goes by angle, so the cut seams are bevelled too)"),
        ('APPLY', "Apply", "Apply the cuts first (the cutters are deleted), then mark the real edges"),
        ('APPLY_CLEAN', "Apply + Clean", "Apply the cuts, then Boolean Cleanup, then mark")])
    angle: FloatProperty(name="Angle", default=radians(30), min=radians(1), max=radians(179), subtype='ANGLE')
    width: FloatProperty(name="Bevel Width", default=0.0, min=0.0, subtype='DISTANCE', precision=4,
                         description="0 = from the preset (a fraction of the part's size)")
    segments: IntProperty(name="Segments", default=3, min=1, max=64)
    profile: FloatProperty(name="Profile", default=0.5, min=0.0, max=1.0, subtype='FACTOR')
    limit: EnumProperty(name="Bevel By", default='AUTO', items=[
        ('AUTO', "Auto", "Weight, or angle while cuts are live"), ('WEIGHT', "Weight", ""), ('ANGLE', "Angle", "")])
    auto_smooth: BoolProperty(name="Auto Smooth", default=True)
    weighted: BoolProperty(name="Weighted Normals", default=True)
    additive: BoolProperty(name="Additive", default=True,
                           description="Keep the sharp edges and bevel weights already on the part")

    def _values(self, obj):
        if self.preset != 'CUSTOM':
            a, wf, seg, prof = PRESETS[self.preset]
            return a, (self.width or wf * size_of(obj)), seg, prof
        return self.angle, (self.width or 0.015 * size_of(obj)), self.segments, self.profile

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.row().prop(self, "preset", expand=True)
        lay.prop(self, "booleans")
        if self.preset == 'CUSTOM':
            lay.prop(self, "angle")
            lay.prop(self, "segments")
            lay.prop(self, "profile")
        lay.prop(self, "width")
        lay.prop(self, "limit")
        lay.prop(self, "auto_smooth")
        lay.prop(self, "weighted")
        lay.prop(self, "additive")

    def _sharpen(self, context, obj):
        angle, width, seg, prof = self._values(obj)
        if self.booleans != 'KEEP':
            ok, why = self._apply_cuts(context, obj)
            if not ok:
                self.report({'WARNING'}, f"Sharpen: {why}; the cuts stay live")
            elif self.booleans == 'APPLY_CLEAN':
                bpy.ops.modpro.boolean_cleanup()
        st, ok = hsteps.run(context, 'SHARPEN', sc_sharp_angle=angle, sc_width=width, sc_segments=seg,
                            profile=prof, sh_limit=self.limit, sh_smooth=self.auto_smooth, sc_harden=self.weighted,
                            sh_additive=self.additive)
        return st, ok

    def _apply_cuts(self, context, obj):
        if obj.data.shape_keys is not None:
            return False, "the part has shape keys (Blender can't apply cuts on it)"
        from .hs_tools import CUTTER_TAG, cut_mods
        if not any(c is not None and c.get(CUTTER_TAG) is not None for _m, c, _o in cut_mods(obj)):
            return True, ""
        with context.temp_override(object=obj, active_object=obj, selected_objects=[obj]):
            r = bpy.ops.modpro.apply_cutters()
        return (r == {'FINISHED'}), "the cuts could not be applied"


class MODPRO_OT_sharpen(_SharpenProps, bpy.types.Operator):
    """Mark hard edges by angle and add a live bevel, smooth shading and weighted normals in one editable step"""
    bl_idname = "modpro.sharpen"
    bl_label = "Sharpen"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _part(context) is not None and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        obj = _part(context)
        if context.active_object is not obj:
            for o in context.selected_objects:
                o.select_set(False)
            obj.select_set(True)
            context.view_layer.objects.active = obj
        if not len(obj.data.polygons):
            self.report({'WARNING'}, "Sharpen: the part has no faces")
            return {'CANCELLED'}
        st, ok = self._sharpen(context, obj)
        if not ok:
            self.report({'WARNING'}, "Sharpen failed on this mesh")
            return {'CANCELLED'}
        msg = f"Sharpen: {sharpen.last} sharp edges"
        if st is None:
            msg += " (shape keys: applied to the mesh, not a History step)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class MODPRO_OT_sharpen_step(_SharpenProps, bpy.types.Operator):
    """Apply the bevel and everything before it, then Sharpen again with a finer bevel (bevel on bevel)"""
    bl_idname = "modpro.sharpen_step"
    bl_label = "Sharpen Step"
    bl_options = {'REGISTER', 'UNDO'}

    factor: FloatProperty(name="Next Width", default=0.5, min=0.05, max=2.0, subtype='FACTOR',
                          description="The next bevel's width, as a fraction of the one applied")

    @classmethod
    def poll(cls, context):
        o = _part(context)
        return o is not None and context.mode == 'OBJECT'

    def draw(self, context):
        self.layout.use_property_split = True
        self.layout.prop(self, "factor")
        _SharpenProps.draw(self, context)

    def execute(self, context):
        obj = _part(context)
        bev = obj.modifiers.get(BEV) or next((m for m in obj.modifiers if m.type == 'BEVEL'), None)
        if bev is None:
            self.report({'WARNING'}, "Sharpen Step: Sharpen the part first (no bevel to apply)")
            return {'CANCELLED'}
        width0 = bev.width
        name = bev.name
        if obj.data.shape_keys is not None:
            self.report({'WARNING'}, "Sharpen Step: the part has shape keys, so its modifiers can't be applied")
            return {'CANCELLED'}
        for n in (SMOOTH, WN):              # they come back after the new bevel
            m = obj.modifiers.get(n)
            if m is not None:
                obj.modifiers.remove(m)
        if name == BEV and obj.modifiers.get(WELD) is not None:
            name = WELD                     # apply the weld too: no zero-size faces in the mesh
        ok, why = apply_mods_upto(context, obj, name)
        if not ok:
            self.report({'WARNING'}, f"Sharpen Step: {why}")
            return {'CANCELLED'}
        clean_applied(obj, width0)
        self.booleans = 'KEEP'
        saved = self.width
        angle = self._values(obj)[0]
        room = narrowest(obj, angle)
        self.width = saved or min(width0 * self.factor, 0.45 * room if room > 0 else width0 * self.factor)
        try:
            st, ok = self._sharpen(context, obj)
        finally:
            self.width = saved
        if not ok:
            self.report({'WARNING'}, "Sharpen Step failed on this mesh")
            return {'CANCELLED'}
        msg = f"Sharpen Step: bevel applied, {sharpen.last} edges sharpened for the next pass"
        if not saved and room > 0 and 0.45 * room < width0 * self.factor:
            msg += f" (width kept to {self.width:.3g} so it fits the narrowest bevel faces)"
        self.report({'INFO'}, msg)
        return {'FINISHED'}


class MODPRO_OT_sharpen_clear(bpy.types.Operator):
    """Clear sharp edges and bevel weights and take the Sharpen modifiers off, as one editable step"""
    bl_idname = "modpro.sharpen_clear"
    bl_label = "Clear Sharp"
    bl_options = {'REGISTER', 'UNDO'}

    sharp: BoolProperty(name="Sharp", default=True)
    weight: BoolProperty(name="Bevel Weight", default=True)
    crease: BoolProperty(name="Crease", default=False)
    seam: BoolProperty(name="Seam", default=False)
    mods: BoolProperty(name="Remove Modifiers", default=True)

    @classmethod
    def poll(cls, context):
        return _part(context) is not None and context.mode in {'OBJECT', 'EDIT_MESH'}

    def execute(self, context):
        obj = _part(context)
        context.view_layer.objects.active = obj
        st, ok = hsteps.run(context, 'SHARP_CLEAR', sh_clear_sharp=self.sharp, sh_clear_weight=self.weight,
                            sh_clear_crease=self.crease, sh_clear_seam=self.seam, sh_clear_mods=self.mods)
        if not ok:
            self.report({'WARNING'}, "Clear Sharp failed")
            return {'CANCELLED'}
        self.report({'INFO'}, f"Clear Sharp: {clear_sharp.last} edges cleared")
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# cuts made after Sharpen
# ---------------------------------------------------------------------------

def sharpened(obj):
    return obj is not None and obj.type == 'MESH' and (obj.modifiers.get(BEV) is not None or
                                                         obj.modifiers.get(SMOOTH) is not None)


def _auto(obj):
    """Is the part's Sharpen set to Bevel By = Auto (the last Sharpen step; no step = a direct run = Auto)?"""
    try:
        steps = [st for st in obj.modpro_hist.steps if st.op == 'SHARPEN']
    except AttributeError:
        steps = []
    return not steps or steps[-1].sh_limit == 'AUTO'


def drop_shading_pair(obj):
    """A sharpened part gets its shading from Sharpen Smooth + Weighted Normal: the cut shading capture / restore
    pair would override the bevel's normals (and stacks two more Geometry Nodes modifiers)."""
    from . import hs_tools as HS
    for n in (HS.SHADE_CAP, HS.SHADE_RES):
        m = obj.modifiers.get(n)
        if m is not None:
            obj.modifiers.remove(m)


def on_cut(obj):
    """A new cut on a sharpened part: an Auto bevel now goes by angle (so the cut's edges are bevelled too)."""
    if not sharpened(obj):
        return
    drop_shading_pair(obj)
    bev = obj.modifiers.get(BEV)
    if bev is not None and bev.type == 'BEVEL' and bev.limit_method == 'WEIGHT' and _auto(obj):
        bev.limit_method = 'ANGLE'
        _place_bevel(obj, bev)


_orig = {}


def _patch():
    from . import hs_tools as HS
    if getattr(HS, "_mako_sharpen_patch", False):
        return
    HS._mako_sharpen_patch = True
    _orig["add"], _orig["shade"] = HS._add_boolean, HS.ensure_clean_shading

    def add_boolean(target, cutter, operation, _o=_orig["add"]):
        m = _o(target, cutter, operation)
        try:
            on_cut(target)
        except Exception:
            pass
        return m

    def ensure_clean_shading(target, _o=_orig["shade"]):
        if sharpened(target):
            drop_shading_pair(target)
            return
        return _o(target)
    HS._add_boolean = add_boolean
    HS.ensure_clean_shading = ensure_clean_shading


def _unpatch():
    from . import hs_tools as HS
    if getattr(HS, "_mako_sharpen_patch", False) and _orig:
        HS._add_boolean, HS.ensure_clean_shading = _orig["add"], _orig["shade"]
        HS._mako_sharpen_patch = False


classes = (MODPRO_OT_sharpen, MODPRO_OT_sharpen_step, MODPRO_OT_sharpen_clear)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    _patch()


def unregister():
    _unpatch()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
