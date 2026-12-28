# Mako Mesh — The Align tab: line parts up, centre on the world, stack, match rotation
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""The Align tab: line parts up, centre them on the world, stack them, match their rotation.

One operator, modpro.align_axis, does every tile of the tab's Align and World families:
  axis   X / Y / Z, or ALL (the three at once)
  side   MIN / CENTER / MAX lines the sides (or the middles) up; BEFORE / AFTER puts the parts against the target
         (touching, plus Gap), one after the other — a stack
  target AUTO (the active part when two or more are selected, else the world), ACTIVE, SELECTION (the box around
         them all), CURSOR, WORLD
  by     BOUNDS (what you see: the part's real extents, modifiers included) or ORIGIN (its origin point)

Object Mode moves objects (Blender's undo). Edit Mode works on the selected points of the active mesh and leaves a
History step: lining up on the selection (Auto / Active / Selection) is the editable Flatten step (Plane + Level);
moving the selection to the world or the 3D cursor is a position step named after the tile.
modpro.match_rotation turns the selected parts to the active part's rotation (each keeps its place and size).

The tab's sidebar panel (VIEW3D_PT_modpro_align) is also what the Mako panel's grid records its tiles from."""

import bpy
import bmesh
import numpy as np
from bpy.props import EnumProperty, FloatProperty
from mathutils import Matrix, Vector

SEC = "alinhar"
AXES = [('X', "X", "Left – right"), ('Y', "Y", "Front – back"), ('Z', "Z", "Bottom – top"),
        ('ALL', "XYZ", "All three axes")]
SIDES = [('MIN', "Min", "The − sides (left, front, bottom)"), ('CENTER', "Mid", "The middles"),
         ('MAX', "Max", "The + sides (right, back, top)"),
         ('BEFORE', "Next to −", "Against the target's − side, touching (a stack going −)"),
         ('AFTER', "Next to +", "Against the target's + side, touching (a stack going +; on Z: on top)")]
TARGETS = [('AUTO', "Auto", "The active part when two or more are selected; the world when only one is"),
           ('ACTIVE', "Active Part", "The last part you selected (it stays put)"),
           ('SELECTION', "Selection", "The box around every selected part"),
           ('CURSOR', "3D Cursor", "The 3D cursor"), ('WORLD', "World", "The world origin (0, 0, 0)")]
BYS = [('BOUNDS', "Bounds", "The part's real extents (modifiers included): what you see"),
       ('ORIGIN', "Origin", "The part's origin point")]
AXIS_I = {'X': (0,), 'Y': (1,), 'Z': (2,), 'ALL': (0, 1, 2)}
SIDE_WORD = {'MIN': "min", 'CENTER': "mid", 'MAX': "max", 'BEFORE': "next to −", 'AFTER': "next to +"}
TARGET_WORD = {'ACTIVE': "the active part", 'SELECTION': "the selection", 'CURSOR': "the 3D cursor",
               'WORLD': "the world"}
_SKIP = {'SKIP_SAVE'}       # a tile always does what it shows: nothing carries over from the last use


# ---------------------------------------------------------------------------
# where things are
# ---------------------------------------------------------------------------

def world_bounds(o, depsgraph=None):
    """(lo, hi) of a part in world space, exact: its evaluated vertices (modifiers included) for meshes, the
    turned bounding box for curves / text / volumes, the point for empties and lights. A turned part's box is
    measured on its real points, not on the corners of its local box (which would make it look bigger)."""
    m = o.matrix_world
    pts = None
    if o.type == 'MESH':
        me = o.data
        if depsgraph is not None and o.mode != 'EDIT':
            try:
                me = o.evaluated_get(depsgraph).data
            except Exception:
                me = o.data
        n = len(me.vertices)
        if n:
            co = np.empty(n * 3, np.float64)
            me.vertices.foreach_get("co", co)
            co = co.reshape(-1, 3)
            r = np.array(m.to_3x3())
            t = np.array(m.translation)
            w = co @ r.T + t
            return Vector(w.min(axis=0)), Vector(w.max(axis=0))
    if o.type in {'EMPTY', 'LIGHT', 'CAMERA', 'SPEAKER', 'LIGHT_PROBE'}:
        p = m.translation.copy()
        return p, p.copy()
    src = o
    if depsgraph is not None:
        try:
            src = o.evaluated_get(depsgraph)
        except Exception:
            src = o
    pts = [m @ Vector(c) for c in src.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def _ref(o, by, dg):
    if by == 'ORIGIN':
        p = o.matrix_world.translation.copy()
        return p, p.copy()
    return world_bounds(o, dg)


def _pick(lo, hi, i, side):
    return lo[i] if side == 'MIN' else hi[i] if side == 'MAX' else (lo[i] + hi[i]) / 2


def _union(boxes):
    lo = Vector((min(b[0].x for b in boxes), min(b[0].y for b in boxes), min(b[0].z for b in boxes)))
    hi = Vector((max(b[1].x for b in boxes), max(b[1].y for b in boxes), max(b[1].z for b in boxes)))
    return lo, hi


def _ancestors(o):
    p = o.parent
    while p is not None:
        yield p
        p = p.parent


def movable(context):
    """The selected parts that move by themselves: a child whose parent (or grand-parent) is selected too follows
    it, so it is left out (else it would move twice)."""
    sel = list(context.selected_objects)
    names = {o.name for o in sel}
    return [o for o in sel if not any(a.name in names for a in _ancestors(o))]


def resolve_target(context, target):
    """AUTO -> ACTIVE with two or more selected parts (and an active one among them), else WORLD."""
    if target != 'AUTO':
        return target
    a = context.active_object
    sel = context.selected_objects
    return 'ACTIVE' if a is not None and a in sel and len(sel) >= 2 else 'WORLD'


def plan_moves(context, axis, side, target, by, gap=0.0):
    """{object: world offset} for an Align / World tile in Object Mode, or a message (str) saying why not."""
    dg = context.evaluated_depsgraph_get()
    tgt = resolve_target(context, target)
    active = context.active_object
    movers = movable(context)
    if tgt == 'ACTIVE':
        if active is None or not active.select_get():
            return "Select the parts to move, then the target part last (it becomes the active one)"
        movers = [o for o in movers if o is not active and o not in _ancestors(active)]
        if not movers:
            return "Select the parts to move, then the target part last"
        tbox = _ref(active, by, dg)
    elif tgt == 'SELECTION':
        if not movers:
            return "Select the parts to line up"
        tbox = _union([_ref(o, by, dg) for o in context.selected_objects])
    elif tgt == 'CURSOR':
        c = context.scene.cursor.location.copy()
        tbox = (c, c.copy())
    else:
        tbox = (Vector(), Vector())
    if not movers:
        return "Select a part"
    boxes = {o: _ref(o, by, dg) for o in movers}
    out = {o: Vector() for o in movers}
    if side in {'BEFORE', 'AFTER'}:
        i = AXIS_I['Z' if axis == 'ALL' else axis][0]
        sign = 1.0 if side == 'AFTER' else -1.0
        # one after the other, in the order they already stand in along the axis: a stack, not a pile
        order = sorted(movers, key=lambda o: sign * (boxes[o][0][i] + boxes[o][1][i]))
        edge = tbox[1][i] if side == 'AFTER' else tbox[0][i]
        for o in order:
            lo, hi = boxes[o]
            if side == 'AFTER':
                out[o][i] = edge + gap - lo[i]
                edge = edge + gap + (hi[i] - lo[i])
            else:
                out[o][i] = edge - gap - hi[i]
                edge = edge - gap - (hi[i] - lo[i])
        return out
    for i in AXIS_I[axis]:
        t = _pick(*tbox, i, side)
        for o in movers:
            out[o][i] = t - _pick(*boxes[o], i, side)
    return out


# ---------------------------------------------------------------------------
# Edit Mode
# ---------------------------------------------------------------------------

def _hist_begin(obj):
    """The History knows the mesh as it is now (started if needed, hand edits made before taken in)."""
    from . import history
    if history.not_editable(obj):
        return False
    h = history.hist(obj)
    if not len(h.steps) and h.base_mesh is None:
        bm, owned = history.current_bm(obj)
        history.start_history(obj, bm)
        if owned:
            bm.free()
    history.record_manual(obj)
    return True


def edit_align(op, context):
    """Edit Mode: line the selected points up (Flatten step) or move them as a block (to the world / the cursor)."""
    from . import history, tweak
    obj = context.edit_object
    if obj is None or obj.type != 'MESH':
        op.report({'WARNING'}, "Edit Mode: select points of a mesh")
        return {'CANCELLED'}
    tgt = op.target if op.target != 'AUTO' else 'SELECTION'
    if op.side in {'BEFORE', 'AFTER'}:
        op.report({'WARNING'}, "Next to / Stack works on whole parts: Object Mode (Tab)")
        return {'CANCELLED'}
    bm = bmesh.from_edit_mesh(obj.data)
    sel = [v for v in bm.verts if v.select]
    if not sel:
        op.report({'WARNING'}, "Select the points to align")
        return {'CANCELLED'}
    name = op.step_name()
    if tgt in {'ACTIVE', 'SELECTION'}:
        if op.axis == 'ALL':
            op.report({'WARNING'}, "Pick one axis: lining points up on all three would pile them on one spot")
            return {'CANCELLED'}
        if len(sel) < 2:
            op.report({'WARNING'}, "Select two or more points to line up")
            return {'CANCELLED'}
        st = tweak.start(context, 'FLATTEN', influence=1.0, flat_plane=op.axis, flat_to=op.side)
        if st is None:
            op.report({'WARNING'}, history.last_error[0] or "The current selection doesn't work for this action")
            return {'CANCELLED'}
        st.name = name
        return {'FINISHED'}
    # to the world / the 3D cursor: the selection moves as one block
    if not _hist_begin(obj):
        op.report({'WARNING'}, history.not_editable(obj))
        return {'CANCELLED'}
    bm = bmesh.from_edit_mesh(obj.data)
    sel = [v for v in bm.verts if v.select]
    mw = obj.matrix_world
    pts = [mw @ v.co for v in sel]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    goal = context.scene.cursor.location.copy() if tgt == 'CURSOR' else Vector()
    d = Vector()
    for i in AXIS_I[op.axis]:
        d[i] = goal[i] - _pick(lo, hi, i, op.side)
    if d.length < 1e-9:
        op.report({'INFO'}, "Already there")
        return {'FINISHED'}
    inv = mw.inverted_safe()
    for v in sel:
        v.co = inv @ (mw @ v.co + d)
    bm.normal_update()
    bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=False)
    st = history.record_manual(obj)
    if st is not None:
        st.name = name
    return {'FINISHED'}


# ---------------------------------------------------------------------------
# operators
# ---------------------------------------------------------------------------

class MODPRO_OT_align_axis(bpy.types.Operator):
    """Line the selected parts up on an axis: on the active part, the selection, the 3D cursor or the world"""
    bl_idname = "modpro.align_axis"
    bl_label = "Align & Center"
    bl_options = {'REGISTER', 'UNDO'}

    axis: EnumProperty(name="Axis", items=AXES, default='X', options=_SKIP,
                        description="The axis the parts line up on (XYZ: all three at once)")
    side: EnumProperty(name="Side", items=SIDES, default='CENTER', options=_SKIP,
                        description="Which sides line up: min, middle, max, or next to the target (touching)")
    target: EnumProperty(name="To", items=TARGETS, default='AUTO', options=_SKIP,
                          description="What the parts line up on")
    by: EnumProperty(name="By", items=BYS, default='BOUNDS', options=_SKIP,
                      description="Measure each part by what you see (its bounds) or by its origin point")
    gap: FloatProperty(name="Gap", default=0.0, subtype='DISTANCE', options=_SKIP,
                       description="Space left between parts that go next to each other (Next to / Stack)")

    @classmethod
    def description(cls, context, props):
        from . import newtools as NT
        for k, (_nm, tip) in NT.TIPS.items():
            if k.startswith("modpro.align_axis|") and _same_props(k, props):
                return tip
        ax = {'ALL': "on X, Y and Z"}.get(props.axis, "on " + props.axis)
        return f"Line the parts up {ax} ({SIDE_WORD[props.side]}) — {TARGET_WORD.get(props.target, 'the active part')}"

    @classmethod
    def poll(cls, context):
        if context.mode == 'EDIT_MESH':
            return context.edit_object is not None
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    def step_name(self):
        ax = "XYZ" if self.axis == 'ALL' else self.axis
        if self.target == 'WORLD' and self.side == 'CENTER':
            return f"Center {ax} on World" if self.by == 'BOUNDS' or self.axis != 'ALL' else "To World Origin"
        if self.target == 'WORLD' and self.axis == 'Z' and self.side == 'MIN':
            return "Drop to Floor"
        return f"Align {ax} {SIDE_WORD[self.side].title()}"

    def draw(self, context):
        lay = self.layout
        lay.use_property_split = True
        lay.use_property_decorate = False
        lay.row().prop(self, "axis", expand=True)
        lay.row().prop(self, "side", expand=False)
        lay.prop(self, "target")
        if context.mode == 'OBJECT':
            lay.row().prop(self, "by", expand=True)
        if self.side in {'BEFORE', 'AFTER'}:
            lay.prop(self, "gap")

    def execute(self, context):
        if context.mode == 'EDIT_MESH':
            return edit_align(self, context)
        plan = plan_moves(context, self.axis, self.side, self.target, self.by, self.gap)
        if isinstance(plan, str):
            self.report({'WARNING'}, plan)
            return {'CANCELLED'}
        for o, d in plan.items():
            if d.length > 0.0:
                o.matrix_world = Matrix.Translation(d) @ o.matrix_world
        context.view_layer.update()
        tgt = resolve_target(context, self.target)
        if self.target == 'AUTO' and tgt == 'WORLD' and self.side not in {'BEFORE', 'AFTER'}:
            self.report({'INFO'}, "One part selected: lined up on the world (select a second part to align to it)")
        return {'FINISHED'}


def _same_props(key, props):
    """A catalog key 'modpro.align_axis|axis=X,side=MIN' matches these operator settings (unnamed = default)."""
    want = dict(kv.split("=", 1) for kv in key.split("|", 1)[1].split(","))
    dflt = {"axis": 'X', "side": 'CENTER', "target": 'AUTO', "by": 'BOUNDS'}
    return all(str(getattr(props, k)) == want.get(k, dflt[k]) for k in dflt)


class MODPRO_OT_match_rotation(bpy.types.Operator):
    """Turn the selected parts to the active part's rotation: each keeps its place and its size"""
    bl_idname = "modpro.match_rotation"
    bl_label = "Match Rotation"
    bl_options = {'REGISTER', 'UNDO'}

    axes: EnumProperty(name="Match", default='ALL', options=_SKIP,
                        description="The whole rotation, or only the turn around Z", items=[
        ('ALL', "Full Rotation", "The same rotation as the active part"),
        ('Z', "Heading Only", "Only the turn around Z (the parts stay upright, like furniture on a floor)")])

    @classmethod
    def poll(cls, context):
        a = context.active_object
        return context.mode == 'OBJECT' and a is not None and len(context.selected_objects) >= 2

    def execute(self, context):
        active = context.active_object
        _al, arot, _as = active.matrix_world.decompose()
        movers = [o for o in movable(context) if o is not active and o not in _ancestors(active)]
        if not movers:
            self.report({'WARNING'}, "Select the parts to turn, then the target part last")
            return {'CANCELLED'}
        for o in movers:
            loc, rot, sc = o.matrix_world.decompose()
            if self.axes == 'Z':
                yaw_a = arot.to_euler('XYZ').z
                e = rot.to_euler('XYZ')
                e.z = yaw_a
                new = e.to_quaternion()
            else:
                new = arot
            o.matrix_world = Matrix.LocRotScale(loc, new, sc)
        context.view_layer.update()
        return {'FINISHED'}


# ---------------------------------------------------------------------------
# the tab's tools (sidebar panel; the Mako panel records its grid from it)
# ---------------------------------------------------------------------------

def _tiles(layout, context):
    from . import ui as UI
    edit = context.mode == 'EDIT_MESH'
    UI.subtitle(layout, "Align (to the active part; Edit Mode: the points line up)", "al_x_mid")
    g = UI.big_grid(layout, 3, 1.3)
    for ax in "XYZ":
        for side, nm in (('MIN', "Min"), ('CENTER', "Mid"), ('MAX', "Max")):
            UI.op(g, "modpro.align_axis", f"{ax} {nm}", f"al_{ax.lower()}_{nm.lower()}", axis=ax, side=side)
    sub = g.row(align=True)
    sub.enabled = not edit
    UI.op(sub, "modpro.align_axis", "Stack", "al_stack", axis='Z', side='AFTER')
    sub = g.row(align=True)
    sub.enabled = not edit
    UI.op(sub, "modpro.match_rotation", "Match Rotation", "al_match_rot")
    UI.op(g, "modpro.face_to_face", "Face to Face", "face_to_face")
    UI.subtitle(layout, "World", "al_world")
    g = UI.big_grid(layout, 3, 1.3)
    for ax in "XYZ":
        UI.op(g, "modpro.align_axis", f"Center {ax}", f"al_world_{ax.lower()}", axis=ax, side='CENTER',
              target='WORLD')
    UI.op(g, "modpro.align_axis", "Center", "al_world", axis='ALL', side='CENTER', target='WORLD')
    UI.op(g, "modpro.align_axis", "To World Origin", "al_to_origin", axis='ALL', side='CENTER', target='WORLD',
          by='ORIGIN')
    UI.op(g, "modpro.align_axis", "Drop to Floor", "drop", axis='Z', side='MIN', target='WORLD')
    UI.subtitle(layout, "Distribute (3 or more parts)", "distribute")
    row = layout.row(align=True)
    row.enabled = not edit
    for ax, ic in (("X", "distribute"), ("Y", "al_distribute_y"), ("Z", "al_distribute_z")):
        UI.op(row, "modpro.distribute", f"Distribute {ax}", ic, axis=ax)
    UI.subtitle(layout, "Place", "attach")
    g = layout.grid_flow(columns=3, align=True)
    g.enabled = not edit
    UI.op(g, "modpro.attach", "Attach", "attach")
    UI.op(g, "modpro.blend_detail", "Blend Detail", "blend_detail", skirt=False)
    UI.op(g, "modpro.blend_detail", "Blend + Skirt", "blend_skirt", skirt=True)
    UI.op(g, "modpro.align", "Part to Cursor", "to_cursor", action='TO_CURSOR')
    UI.op(g, "modpro.align", "Straighten Up", "reset_rot", action='RESET_ROT')
    sub = g.row(align=True)
    sub.enabled = edit                         # Orient to Face turns the part to the selected face (Edit Mode)
    UI.op(sub, "modpro.align", "Orient to Face", "orient", action='ORIENT')


def _panel_class():
    from . import ui as UI

    class VIEW3D_PT_modpro_align(UI.ModProPanel, bpy.types.Panel):
        bl_label = "Align"
        section = SEC

        @classmethod
        def poll(cls, context):
            return context.mode in {'OBJECT', 'EDIT_MESH'} and (context.active_object is not None
                                                               or bool(context.selected_objects))

        def draw(self, context):
            _tiles(self.layout, context)

    return VIEW3D_PT_modpro_align


_panel = []
classes = (MODPRO_OT_align_axis, MODPRO_OT_match_rotation)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    from . import ui as UI
    pc = _panel_class()
    UI._with_focus(pc)                        # hides while another section is focused, like the other sections
    bpy.utils.register_class(pc)
    UI.classes = tuple(UI.classes) + (pc,)   # the panel's grid reads its sections from ui.classes
    _panel[:] = [pc]
    globals()[pc.__name__] = pc              # findable by name, like the other panels


def unregister():
    from . import ui as UI
    for pc in _panel:
        UI.classes = tuple(c for c in UI.classes if c is not pc)
        try:
            bpy.utils.unregister_class(pc)
        except RuntimeError:
            pass
        if hasattr(UI, "_without_focus"):
            UI._without_focus(pc)
    _panel.clear()
    for c in reversed(classes):
        try:
            bpy.utils.unregister_class(c)
        except RuntimeError:
            pass
