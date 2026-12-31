# Mako Mesh — Maya-style right-click marking menu
# Copyright (C) 2026 Kayque Deleon
# SPDX-License-Identifier: GPL-3.0-or-later
# Part of the Mako Suite. Stable release; the version is set in blender_manifest.toml.
"""Maya-style right-click menu (marking menu).

Right-click: a ring with the modes (Vertex, Edge, Face, Object...). In Edit Mode a short row under it offers the
tools you'd use next on what is selected (faces: Extrude, Inset...; a hole's border: Grid Fill, Fill; two loops:
Bridge; vertices: Merge at Center...), the panel's own tools with their labels and icons.
Shift + right-click: tools for the current context.
Hold, drag towards the item and release; or click and release to keep the menu
open, then click the item.
"""

from math import atan2, cos, sin, radians, pi, hypot

import bpy
import gpu
from bpy.props import BoolProperty, EnumProperty, FloatProperty, StringProperty
from bpy_extras.view3d_utils import region_2d_to_origin_3d, region_2d_to_vector_3d
from gpu_extras.batch import batch_for_shader

from .icons import SECTIONS
from . import hud

DIRS = {'E': 0, 'NE': 45, 'N': 90, 'NW': 135, 'W': 180, 'SW': 225, 'S': 270, 'SE': 315}
COL = {k: v[2] for k, v in SECTIONS.items()}
WHITE = (1, 1, 1, 1)
addon_keymaps = []


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------

def _focus(context, obj):
    if obj is None:
        return
    if context.active_object is not obj or not obj.select_get():
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj


def act_mode(comp):
    def run(context, target, hit):
        _focus(context, target)
        if comp == 'OBJECT':
            if context.mode != 'OBJECT':
                bpy.ops.object.mode_set(mode='OBJECT')
            return
        if comp == 'SCULPT':
            bpy.ops.modpro.sculpt_mode() if context.mode != 'SCULPT' else None
            return
        if context.mode not in {'EDIT_MESH', 'EDIT_CURVE'}:
            bpy.ops.object.mode_set(mode='EDIT')
        if target.type != 'MESH':
            return
        if comp == 'MULTI':
            context.tool_settings.mesh_select_mode = (True, True, True)
        else:
            bpy.ops.mesh.select_mode(type=comp, use_extend=False, use_expand=False)
    return run


INVOKE_OPS = {"wm.call_menu", "modpro.multicut", "modpro.pipe_draw", "modpro.quad_draw", "modpro.smart_inset"}


def act_op(idname, **props):
    def run(context, target, hit):
        mod, name = idname.split(".")
        getattr(getattr(bpy.ops, mod), name)('INVOKE_DEFAULT', **props) if idname in INVOKE_OPS else \
            getattr(getattr(bpy.ops, mod), name)(**props)
    return run


def act_menu(name):
    def run(context, target, hit):
        bpy.ops.wm.call_menu(name=name)
    return run


def act_cursor(context, target, hit):
    if hit is not None:
        context.scene.cursor.location = hit


def act_focus(context, target, hit):
    bpy.ops.view3d.view_selected()


# ---------------------------------------------------------------------------
# Contents of each menu: {direction: (text, colour, action)}
# ---------------------------------------------------------------------------

def modes_menu(context, target):
    if target is None:
        return None
    m = {
        'W': ("Vertex", COL["editar"], act_mode('VERT')),
        'NE': ("Object", COL["criar"], act_mode('OBJECT')),
        'SW': ("Frame", COL["visual"], act_focus),
    }
    if target.type == 'MESH':
        m.update({
            'N': ("Edge", COL["editar"], act_mode('EDGE')),
            'S': ("Face", COL["editar"], act_mode('FACE')),
            'NW': ("Multi (V+E+F)", COL["editar"], act_mode('MULTI')),
            'E': ("Sculpt", COL["sculpt"], act_mode('SCULPT')),
        })
    menu = 'VIEW3D_MT_edit_mesh_context_menu' if context.mode == 'EDIT_MESH' else 'VIEW3D_MT_object_context_menu'
    m['SE'] = ("Blender Menu", COL["visual"], act_menu(menu))
    return m


def tools_menu(context, target):
    C = COL
    if context.mode == 'EDIT_MESH' and target is not None:
        vm = tuple(context.tool_settings.mesh_select_mode)
        if vm[2]:  # face
            return {
                'N': ("Extrude", C["editar"], act_op("modpro.extrude")),
                'NE': ("Inset", C["editar"], act_op("modpro.smart_inset")),
                'E': ("Round Hole", C["editar"], act_op("modpro.hole")),
                'SE': ("Circularize", C["editar"], act_op("modpro.circularize")),
                'S': ("Cut Here", C["cortes"], act_op("modpro.add_cutter", kind='CYLINDER')),
                'SW': ("Cylinder on Face", C["criar"], act_op("modpro.add", kind='CYLINDER')),
                'W': ("Multi-Cut", C["editar"], act_op("modpro.multicut")),
                'NW': ("Origin Here", C["origem"], act_op("modpro.origin", mode='SELECTION')),
            }
        if vm[1]:  # edge
            return {
                'N': ("Bevel", C["editar"], act_op("modpro.bevel")),
                'NE': ("Panel Line", C["editar"], act_op("modpro.panel_line")),
                'E': ("Bridge", C["editar"], act_op("modpro.step", op='BRIDGE')),
                'SE': ("Extrude", C["editar"], act_op("modpro.extrude")),
                'S': ("Sharp Edge", C["editar"], act_op("modpro.step", op='MARK', mark_kind='SHARP')),
                'SW': ("Crease", C["editar"], act_op("modpro.step", op='MARK', mark_kind='CREASE')),
                'W': ("Grid Fill", C["editar"], act_op("modpro.step", op='GRID_FILL')),
                'NW': ("Multi-Cut", C["editar"], act_op("modpro.multicut")),
            }
        return {  # vertex
            'N': ("Merge at Center", C["editar"], act_op("modpro.step", op='MERGE')),
            'NE': ("Flatten", C["editar"], act_op("modpro.flatten")),
            'E': ("Circle", C["editar"], act_op("modpro.circle")),
            'SE': ("Relax", C["editar"], act_op("modpro.relax")),
            'S': ("Vertex Bevel", C["editar"], act_op("modpro.bevel", vertices=True)),
            'SW': ("Straighten", C["editar"], act_op("modpro.straighten")),
            'W': ("Multi-Cut", C["editar"], act_op("modpro.multicut")),
            'NW': ("Extrude", C["editar"], act_op("modpro.extrude")),
        }
    if target is None:
        return {
            'N': ("Cube", C["criar"], act_op("modpro.add", kind='CUBE')),
            'NE': ("Cylinder", C["criar"], act_op("modpro.add", kind='CYLINDER')),
            'E': ("Sphere", C["criar"], act_op("modpro.add", kind='SPHERE')),
            'SE': ("Torus", C["criar"], act_op("modpro.add", kind='TORUS')),
            'S': ("Plane", C["criar"], act_op("modpro.add", kind='PLANE')),
            'SW': ("Spring", C["criar"], act_op("modpro.add", kind='SPRING')),
            'W': ("Cursor Here", C["origem"], act_cursor),
            'NW': ("Rectangle", C["curvas"], act_op("modpro.add", kind='C_RECT')),
        }
    return {
        'N': ("Finish", C["acabamento"], act_op("modpro.finish")),
        'NE': ("Origin to Base", C["origem"], act_op("modpro.origin", mode='BASE')),
        'E': ("Mirror X", C["simetria"], act_op("modpro.mirror", axis='X')),
        'SE': ("Radial Array", C["deformar"], act_op("modpro.radial_array")),
        'S': ("Cube Cutter", C["cortes"], act_op("modpro.add_cutter", kind='CUBE')),
        'SW': ("Cylinder Cutter", C["cortes"], act_op("modpro.add_cutter", kind='CYLINDER')),
        'W': ("Cursor Here", C["origem"], act_cursor),
        'NW': ("Drop to Floor", C["origem"], act_op("modpro.align", action='DROP')),
    }


# ---------------------------------------------------------------------------
# Next steps: a short row of the tools you'd use next on what is selected (Edit Mode)
# ---------------------------------------------------------------------------

class NextTool:
    """One button of the row: its panel label, its panel icon (vicons), what it runs, whether that run is kept as a
    History step."""
    __slots__ = ("label", "icon", "run", "history", "idname")

    def __init__(self, label, icon, run, history=True, idname=""):
        self.label, self.icon, self.run, self.history, self.idname = label, icon, run, history, idname

    def __repr__(self):
        return f"NextTool({self.label!r})"


TOPO_LIMIT = 20_000        # selected edges / faces read for loops and regions (right-click stays instant)
MESH_LIMIT = 600_000       # a mesh bigger than this: counts only, no topology reading


def _interactive(context):
    """A real 3D viewport with a window: the drag tools can start (headless / scripts: the one-click panel tool)."""
    try:
        return context.window is not None and context.area is not None and context.area.type == 'VIEW_3D'
    except (AttributeError, ReferenceError):
        return False


def _call(idname, mode, **props):
    mod, name = idname.split(".")
    fn = getattr(getattr(bpy.ops, mod), name)
    return fn(mode, **props) if mode else fn(**props)


def _poll(idname):
    try:
        mod, name = idname.split(".")
        return bool(getattr(getattr(bpy.ops, mod), name).poll())
    except Exception:
        return False


def nt_drag(op, panel_idname, **panel_props):
    """Extrude / Inset / Bevel as you'd do with E / I / Ctrl+B: drag the mouse to set it, a History step.
    Without a viewport (scripts) the panel's one-click tool runs instead."""
    def run(context, target=None, hit=None):
        if _interactive(context):
            return _call("modpro.step_drag", 'INVOKE_DEFAULT', op=op)
        return _call(panel_idname, None, **panel_props)
    return run


def nt_modal(idname, **props):
    """A Mako tool that follows the mouse (Vertex Bevel): INVOKE in a viewport, EXEC otherwise."""
    def run(context, target=None, hit=None):
        return _call(idname, 'INVOKE_DEFAULT' if _interactive(context) else None, **props)
    return run


def nt_exec(idname, **props):
    def run(context, target=None, hit=None):
        return _call(idname, None, **props)
    return run


def _t(label, icon, run, history=True, idname=""):
    return NextTool(label, icon, run, history, idname)


# label and icon exactly as the panel tiles (ui.EDIT_TOOLS, newtools.NEW_TOOLS); the icon is the vicons name
def T_EXTRUDE():
    return _t("Extrude", "extrude", nt_drag('EXTRUDE', "modpro.extrude"), idname="modpro.extrude")


def T_INSET():
    return _t("Inset", "Inset", nt_drag('INSET', "modpro.inset"), idname="modpro.inset")


def T_BEVEL():
    return _t("Bevel", "Bevel", nt_drag('BEVEL', "modpro.bevel"), idname="modpro.bevel")


def T_BRIDGE():
    return _t("Bridge", "bridge", nt_exec("modpro.bridge"), idname="modpro.bridge")


def T_STEP(op, label, icon):
    return _t(label, icon, nt_exec("modpro.step", op=op), idname="modpro.step")


def T_VBEVEL():
    return _t("Vertex Bevel", "Bevel", nt_modal("modpro.vertex_bevel"), idname="modpro.vertex_bevel")


def T_CONNECT():   # Blender's J (no Mako tile): a plain edit, not a History step
    return _t("Connect", "Line", nt_exec("mesh.vert_connect_path"), history=False, idname="mesh.vert_connect_path")


def _face_regions(faces):
    faces = set(faces)
    n = 0
    while faces:
        n += 1
        stack = [faces.pop()]
        while stack:
            f = stack.pop()
            for e in f.edges:
                for g in e.link_faces:
                    if g in faces:
                        faces.discard(g)
                        stack.append(g)
    return n


def _closed(group):
    deg = {}
    for e in group:
        for v in e.verts:
            deg[v] = deg.get(v, 0) + 1
    return bool(deg) and all(d == 2 for d in deg.values())


def _ordered(group):
    """A closed edge group -> its vertices in order (None if it branches)."""
    adj = {}
    for e in group:
        a, b = e.verts
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    if any(len(n) != 2 for n in adj.values()):
        return None
    start = next(iter(adj))
    out, prev, cur = [start], None, start
    while True:
        nxt = adj[cur][0] if adj[cur][0] is not prev else adj[cur][1]
        if nxt is start:
            break
        out.append(nxt)
        prev, cur = cur, nxt
        if len(out) > len(adj):
            return None
    return out if len(out) == len(adj) else None


def _is_hole(group):
    """A closed border loop around an empty opening (True), or the outline of a sheet (False: filling it would
    stack a face on the sheet). The faces next to the loop vote: lying inside the loop = a sheet; outside it or
    standing up from it (walls) = a hole."""
    vs = _ordered(group)
    if vs is None or len(vs) < 3:
        return False
    from mathutils import Vector
    n = Vector()
    for k in range(len(vs)):
        p, q = vs[k].co, vs[(k + 1) % len(vs)].co
        n += Vector(((p.y - q.y) * (p.z + q.z), (p.z - q.z) * (p.x + q.x), (p.x - q.x) * (p.y + q.y)))
    if n.length < 1e-12:
        return True
    n.normalize()
    hole = sheet = 0
    step = max(1, len(vs) // 8)
    for k in range(0, len(vs), step):
        a, b = vs[k], vs[(k + 1) % len(vs)]
        e = next((x for x in a.link_edges if b in x.verts), None)
        if e is None or len(e.link_faces) != 1:
            continue
        m = (a.co + b.co) * 0.5
        d = e.link_faces[0].calc_center_median() - m
        dp = d - n * d.dot(n)
        if dp.length < 0.25 * max(d.length, 1e-12):
            hole += 1                      # a wall standing up from the loop
            continue
        inward = n.cross(b.co - a.co)
        if dp.dot(inward) > 0:
            sheet += 1
        else:
            hole += 1
    return hole > sheet


def selection_kind(obj, select_mode=None):
    """What is selected in Edit Mode, for the row of next steps: (kind, caption, details).
    kind: 'FACES' 'TWO_LOOPS' 'HOLE' 'BORDER' 'EDGES' 'VERTS' or 'NONE'. The select mode says which element you
    work on (as in Maya): in Vertex mode two corners of an edge are still vertices, in Edge mode four edges around
    a face are still edges; with several modes on, faces come first, then edges."""
    import bmesh
    me = obj.data
    nv, ne, nf = me.total_vert_sel, me.total_edge_sel, me.total_face_sel
    if not nv:
        return 'NONE', "", {}
    try:
        bm = bmesh.from_edit_mesh(me)
    except (RuntimeError, ReferenceError, ValueError):
        return 'NONE', "", {}
    vm, em, fm = select_mode if select_mode is not None else (True, True, True)
    if vm and not em and not fm:
        elem = 'VERT'
    elif em and not vm and not fm:
        elem = 'EDGE' if ne else 'VERT'
    elif fm and not vm and not em:
        elem = 'FACE'
    else:
        elem = 'FACE' if nf else ('EDGE' if ne else 'VERT')
    big = len(bm.edges) > MESH_LIMIT
    if elem == 'FACE':
        if not nf:
            return 'NONE', "", {}
        regions = 0
        if not big and nf <= TOPO_LIMIT:
            regions = _face_regions([f for f in bm.faces if f.select])
        return 'FACES', f"{nf} Face{'s' if nf != 1 else ''}", {"regions": regions}
    if elem == 'EDGE':
        if big or ne > TOPO_LIMIT:
            return 'EDGES', f"{ne} Edges", {}
        from .bridge import edge_groups
        sel = [e for e in bm.edges if e.select]
        groups = edge_groups(sel)
        boundary = all(e.is_boundary for e in sel)
        if len(groups) == 2 and boundary:         # two border loops (two openings, two open ends): Bridge
            return 'TWO_LOOPS', "2 Loops", {"holes": all(_closed(g) and _is_hole(g) for g in groups)}
        if boundary and len(groups) == 1 and _closed(groups[0]) and _is_hole(groups[0]):
            return 'HOLE', "Hole Border", {"n": len(sel)}
        if boundary:
            return 'BORDER', "Border Edges", {}
        return 'EDGES', f"{ne} Edge{'s' if ne != 1 else ''}", {}
    det = {}
    if nv == 2 and not big:
        a, b = [v for v in bm.verts if v.select][:2]
        det["pair_face"] = bool(set(a.link_faces) & set(b.link_faces)) and not any(
            b in e.verts for e in a.link_edges)
    return 'VERTS', f"{nv} Vert{'ices' if nv != 1 else 'ex'}", det


def next_tools(context, target):
    """The 2–4 tools you'd use next on the Edit Mode selection (empty outside Edit Mode or with nothing selected).
    Only tools that can run on this selection are listed."""
    if context.mode != 'EDIT_MESH' or target is None or target.type != 'MESH':
        return []
    try:
        sm = tuple(context.tool_settings.mesh_select_mode)
    except AttributeError:
        sm = None
    kind, caption, d = selection_kind(target, sm)
    if kind == 'FACES':
        out = [T_EXTRUDE(), T_INSET()]
        if d.get("regions") == 2:
            out.append(T_BRIDGE())
        if d.get("regions") == 1:
            out.append(_t("Hole", "Hole", nt_exec("modpro.hole"), idname="modpro.hole"))
    elif kind == 'TWO_LOOPS':
        out = [T_BRIDGE()]
        if d.get("holes"):
            out.append(T_STEP('FILL', "Fill", "fill"))
        out.append(T_EXTRUDE())
    elif kind == 'HOLE':
        out = []
        if d.get("n", 0) >= 4 and d["n"] % 2 == 0:
            out.append(T_STEP('GRID_FILL', "Grid Fill", "gridfill"))
        out += [T_STEP('FILL', "Fill", "fill"), T_EXTRUDE()]
    elif kind == 'BORDER':            # the open edge of a sheet: grow it (Bevel can't round a one-face edge)
        out = [T_EXTRUDE(), T_STEP('SUBDIVIDE', "Subdivide", "subdivide")]
    elif kind == 'EDGES':
        out = [T_BEVEL(), T_EXTRUDE(), T_STEP('SUBDIVIDE', "Subdivide", "subdivide")]
    elif kind == 'VERTS':
        n = target.data.total_vert_sel
        if n == 1:
            out = [T_VBEVEL(), T_EXTRUDE()]
        else:
            out = [T_STEP('MERGE', "Merge at Center", "merge")]
            if d.get("pair_face"):
                out.append(T_CONNECT())
            out.append(T_VBEVEL())
    else:
        out = []
    out = [t for t in out if _poll(t.idname)][:5]
    return _Row(out, caption)


class _Row(list):
    """The list of next tools, with the selection's caption ("3 Faces", "Hole Border")."""

    def __init__(self, items, caption=""):
        super().__init__(items)
        self.caption = caption


# ---------------------------------------------------------------------------
# Picking (ring direction, or a button of the row)
# ---------------------------------------------------------------------------

def pick(items, dx, dy, dead):
    """Item in the drag direction (the closest in angle)."""
    if hypot(dx, dy) < dead or not items:
        return None
    ang = atan2(dy, dx)
    best, bd = None, 9.0
    for key in items:
        a = radians(DIRS[key])
        d = abs((ang - a + pi) % (2 * pi) - pi)
        if d < bd:
            best, bd = key, d
    return best


R_ORBIT = 92          # radius of the circle the buttons sit on (x ui scale)
ROW_H = 26            # height of a next-step button (x ui scale)
ROW_GAP = 6
ROW_PAD = 10          # icon + label padding in a button


def _row_size(t, s):
    import blf
    blf.size(0, 11 * s)
    return round(blf.dimensions(0, t.label)[0] + (ROW_PAD * 2 + 18) * s), round(ROW_H * s)


def layout(ox, oy, items, tray, s, region_h=None, region_w=None):
    """Where the row of next steps goes: centred under the ring (above it when the ring is near the bottom of the
    view). {'rects': [(x, y, w, h)], 'band': (x, y, w, h), 'above': bool}"""
    if not tray:
        return {"rects": [], "band": None, "above": False}
    sizes = [_row_size(t, s) for t in tray]
    gap = round(ROW_GAP * s)
    total = sum(w for w, _h in sizes) + gap * (len(sizes) - 1)
    h = sizes[0][1]
    below = oy - round(148 * s) - h        # under the Face button's name
    above = oy + round(124 * s)            # over the Edge button
    up = below < 6 * s and (region_h is None or above + h < region_h - 6 * s)
    y = above if up else below
    x = round(ox - total / 2)
    if region_w is not None:
        x = max(round(6 * s), min(x, round(region_w - total - 6 * s)))
    rects = []
    for w, hh in sizes:
        rects.append((x, y, w, hh))
        x += w + gap
    r0, r1 = rects[0], rects[-1]
    return {"rects": rects, "band": (r0[0], y, r1[0] + r1[2] - r0[0], h), "above": up}


def hit(lay, mx, my, s, items=None, ox=None, oy=None):
    """The hot item: ('ROW', i) over (or right next to) a button of the row, else the ring item in the drag
    direction. With only lay given, the row only (None outside it)."""
    band = lay.get("band") if lay else None
    if band is not None:
        bx, by, bw, bh = band
        mxp, myp = 10 * s, 9 * s
        if bx - mxp <= mx <= bx + bw + mxp and by - myp <= my <= by + bh + myp:
            best, bd = None, 1e9
            for i, (x, y, w, h) in enumerate(lay["rects"]):
                d = 0.0 if x <= mx <= x + w else min(abs(mx - x), abs(mx - x - w))
                if d < bd:
                    best, bd = i, d
            return ('ROW', best)
    if items is None or ox is None:
        return None
    return pick(items, mx - ox, my - oy, 18 * s)


# ---------------------------------------------------------------------------
# Drawing: antialiased shapes (signed distance in a fragment shader)
# ---------------------------------------------------------------------------
# Every circle, ring, dashed track, line and pill is a quad whose fragment shader measures the distance to the exact
# shape and covers the edge pixel by pixel, so curves are smooth at any UI scale. Shapes are queued and drawn in one
# batch; text and icons flush the queue first so the stacking stays as written. If the GPU backend refuses the
# shader, the old triangle shapes draw (AA_OK[0] is False).

K_DISC, K_RING, K_SEG, K_DASH, K_BOX, K_BOXLINE = 0, 1, 2, 3, 4, 5
AA_OK = [True]
_sdf = None
_Q = []                     # pending vertices: (pos, col, ab, prm) x 6 per shape
STATS = {"sdf_shapes": 0, "sdf_batches": 0, "fallback_shapes": 0}

_FRAG = """
float sd_seg(vec2 q, vec2 a, vec2 b) {
  vec2 pa = q - a, ba = b - a;
  float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-6), 0.0, 1.0);
  return length(pa - ba * h);
}
void main() {
  int k = int(s_prm.w + 0.5);
  float r = s_prm.x, hw = s_prm.y, aa = max(s_prm.z, 0.001);
  vec2 v = p - s_ab.xy;
  float d;
  if (k == 0) {
    d = length(v) - r;
  } else if (k == 1) {
    d = abs(length(v) - r) - hw;
  } else if (k == 2) {
    d = sd_seg(p, s_ab.xy, s_ab.zw) - hw;
  } else if (k == 3) {
    float ang = atan(v.y, v.x);
    float per = 6.2831853 * r / max(s_ab.z, 1.0);
    float sl = mod(ang * r + 0.25 * per, per) - 0.5 * per;
    float half_len = max(0.5 * per * s_ab.w - hw, 0.0);
    d = length(vec2(max(abs(sl) - half_len, 0.0), length(v) - r)) - hw;
  } else {
    vec2 q = abs(v) - s_ab.zw + vec2(r);
    d = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
    if (k == 5) d = abs(d) - hw;
  }
  float cov = aa <= 1.5 ? clamp(0.5 - d / aa, 0.0, 1.0) : 1.0 - smoothstep(-0.5 * aa, 0.5 * aa, d);
  fragColor = vec4(c.rgb, c.a * cov);
}
"""


def _shader():
    global _sdf
    if _sdf is None:
        info = gpu.types.GPUShaderCreateInfo()
        info.push_constant('MAT4', "ModelViewProjectionMatrix")
        iface = gpu.types.GPUStageInterfaceInfo("mako_ring_sdf_iface")
        iface.smooth('VEC2', "p")
        iface.flat('VEC4', "c")
        iface.flat('VEC4', "s_ab")
        iface.flat('VEC4', "s_prm")
        info.vertex_in(0, 'VEC2', "pos")
        info.vertex_in(1, 'VEC4', "col")
        info.vertex_in(2, 'VEC4', "ab")
        info.vertex_in(3, 'VEC4', "prm")
        info.vertex_out(iface)
        info.fragment_out(0, 'VEC4', "fragColor")
        info.vertex_source("void main() { p = pos; c = col; s_ab = ab; s_prm = prm;"
                           " gl_Position = ModelViewProjectionMatrix * vec4(pos, 0.0, 1.0); }")
        info.fragment_source(_FRAG)
        _sdf = gpu.shader.create_from_info(info)
    return _sdf


def aa_ready():
    """The antialiased path is available (the shader compiles here)."""
    if not AA_OK[0]:
        return False
    try:
        _shader()
        return True
    except Exception as e:
        print("Mako menu: antialiased shapes unavailable,", e)
        AA_OK[0] = False
        return False


def _shape(kind, a, b, r, hw, aa, color, box):
    """Queue one shape. box = (x0, y0, x1, y1) it can cover (already including the soft edge)."""
    if hud._ALPHA < 1.0:
        color = (*color[:3], (color[3] if len(color) > 3 else 1.0) * hud._ALPHA)
    col = tuple(color) if len(color) == 4 else (*color[:3], 1.0)
    ab = (a[0], a[1], b[0], b[1])
    prm = (r, hw, aa, float(kind))
    x0, y0, x1, y1 = box
    for q in ((x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)):
        _Q.append((q, col, ab, prm))
    STATS["sdf_shapes"] += 1


def flush():
    """Draw the queued shapes (one batch)."""
    if not _Q:
        return
    sh = _shader()
    pos = [q[0] for q in _Q]
    batch = batch_for_shader(sh, 'TRIS', {"pos": pos, "col": [q[1] for q in _Q], "ab": [q[2] for q in _Q],
                                         "prm": [q[3] for q in _Q]})
    _Q.clear()
    gpu.state.blend_set('ALPHA')
    sh.bind()
    batch.draw(sh)
    STATS["sdf_batches"] += 1


def line(x0, y0, x1, y1, w, color):
    """A line w px wide with round ends."""
    if AA_OK[0]:
        hw = w / 2
        e = hw + 1.5
        _shape(K_SEG, (x0, y0), (x1, y1), 0.0, hw, 1.0, color,
               (min(x0, x1) - e, min(y0, y1) - e, max(x0, x1) + e, max(y0, y1) + e))
        return
    _line_tris(x0, y0, x1, y1, w, color)


def ring(x, y, r, w, color, seg=32):
    """A circle outline w px wide."""
    if AA_OK[0]:
        e = r + w / 2 + 1.5
        _shape(K_RING, (x, y), (0, 0), r, w / 2, 1.0, color, (x - e, y - e, x + e, y + e))
        return
    for i in range(seg):
        a0, a1 = 2 * pi * i / seg, 2 * pi * (i + 1) / seg
        _line_tris(x + r * cos(a0), y + r * sin(a0), x + r * cos(a1), y + r * sin(a1), w, color)


def _disc(x, y, r, color, seg=28, soft=1.0):
    """A filled circle; soft > 1 blurs the edge over that many px (shadows)."""
    if AA_OK[0]:
        e = r + soft / 2 + 1.5
        _shape(K_DISC, (x, y), (0, 0), r, 0.0, soft, color, (x - e, y - e, x + e, y + e))
        return
    pts = []
    for i in range(seg):
        t0, t1 = 2 * pi * i / seg, 2 * pi * (i + 1) / seg
        pts += [(x, y), (x + r * cos(t0), y + r * sin(t0)), (x + r * cos(t1), y + r * sin(t1))]
    _tris(pts, color)


def _dashes(x, y, r, n, duty, w, color):
    """A dotted circle: n dashes, duty = the part of each period drawn."""
    if AA_OK[0]:
        e = r + w / 2 + 1.5
        _shape(K_DASH, (x, y), (n, duty), r, w / 2, 1.0, color, (x - e, y - e, x + e, y + e))
        return
    for i in range(n):
        t0 = 2 * pi * i / n
        t1 = t0 + 2 * pi * duty / n
        _line_tris(x + r * cos(t0), y + r * sin(t0), x + r * cos(t1), y + r * sin(t1), w, color)


def _pill(x, y, w, h, color, r=None, soft=1.0):
    """A rounded box (r = h/2: a pill)."""
    r = h / 2 if r is None else min(r, h / 2, w / 2)
    if AA_OK[0]:
        e = soft / 2 + 1.5
        _shape(K_BOX, (x + w / 2, y + h / 2), (w / 2, h / 2), r, 0.0, soft, color,
               (x - e, y - e, x + w + e, y + h + e))
        return
    hud.rrect(x, y, w, h, r, color)


def _box_outline(x, y, w, h, r, lw, color):
    """The outline of a rounded box, lw px wide, centred on its edge (one shape: no seams, no double alpha)."""
    r = min(r, h / 2, w / 2)
    if AA_OK[0]:
        e = lw / 2 + 1.5
        _shape(K_BOXLINE, (x + w / 2, y + h / 2), (w / 2, h / 2), r, lw / 2, 1.0, color,
               (x - e, y - e, x + w + e, y + h + e))
        return
    for (x0, y0), (x1, y1) in (((x, y), (x + w, y)), ((x + w, y), (x + w, y + h)), ((x + w, y + h), (x, y + h)),
                               ((x, y + h), (x, y))):
        _line_tris(x0, y0, x1, y1, lw, color)


def _pill_outline(x, y, w, h, lw, color):
    """The outline of a pill, inside its edge."""
    _box_outline(x + lw / 2, y + lw / 2, w - lw, h - lw, (h - lw) / 2, lw, color)


def _line_tris(x0, y0, x1, y1, w, color):
    dx, dy = x1 - x0, y1 - y0
    L = hypot(dx, dy)
    if L < 1e-3:
        return
    nx, ny = -dy / L * w / 2, dx / L * w / 2
    pts = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny),
           (x0 + nx, y0 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
    _tris(pts, color)


def _tris(pts, color):
    STATS["fallback_shapes"] += 1
    sh = hud._sh()
    gpu.state.blend_set('ALPHA')
    b = batch_for_shader(sh, 'TRIS', {"pos": pts})
    sh.bind()
    sh.uniform_float("color", color)
    b.draw(sh)


def _arc(ox, oy, r, a0, a1, w, color, seg=14):
    for i in range(seg):
        t0 = a0 + (a1 - a0) * i / seg
        t1 = a0 + (a1 - a0) * (i + 1) / seg
        line(ox + r * cos(t0), oy + r * sin(t0), ox + r * cos(t1), oy + r * sin(t1), w, color)


def _text(x, y, s_, size, col):
    """Text on whole pixels (blf at a fraction of a pixel blurs), after the queued shapes."""
    flush() if AA_OK[0] else None
    hud.text(round(x), round(y), s_, size, col)


def _icon(name, x, y, size, col):
    """A panel icon (vicons: pre-rasterised, pixel-snapped), after the queued shapes. False if there is none."""
    try:
        from . import vicons
    except Exception:
        return False
    if not vicons.has(name):
        return False
    flush() if AA_OK[0] else None
    return vicons.draw(name, x, y, size, col)


def chip_rect(key, label, ox, oy, s):
    import blf
    fs = 11.5 * s
    blf.size(0, fs)
    tw = blf.dimensions(0, label)[0]
    w, h = tw + 26 * s, 27 * s
    R = 108 * s
    a = radians(DIRS[key])
    cx, cy = ox + R * cos(a), oy + R * sin(a)
    if key in {'E', 'NE', 'SE'}:
        x = cx - 14 * s
    elif key in {'W', 'NW', 'SW'}:
        x = cx - w + 14 * s
    else:
        x = cx - w / 2
    return x, cy - h / 2, w, h


SHORT = {"Multi (V+E+F)": "Multi", "Blender Menu": "Menu"}
GLYPHS = {"Vertex": "vertex", "Edge": "edge", "Face": "face", "Multi (V+E+F)": "multi", "Object": "object",
          "Sculpt": "sculpt", "Frame": "frame", "Blender Menu": "menu"}
# tools of the Alt+right-click ring: the panel's icon (vicons name); the rest show their initials
TOOL_ICONS = {"Extrude": "extrude", "Inset": "Inset", "Round Hole": "Hole", "Circularize": "circularize",
              "Cut Here": "Boolean", "Cylinder on Face": "Cylinder", "Multi-Cut": "Multi-Cut",
              "Origin Here": "o_sel", "Bevel": "Bevel", "Panel Line": "Panel Line", "Bridge": "bridge",
              "Sharp Edge": "mark_sharp", "Crease": "mark_crease", "Grid Fill": "gridfill",
              "Merge at Center": "merge", "Flatten": "Flatten", "Circle": "Circle", "Relax": "Relax",
              "Vertex Bevel": "Bevel", "Straighten": "straighten", "Cube": "Cube", "Cylinder": "Cylinder",
              "Sphere": "Sphere", "Torus": "Torus", "Plane": "Plane", "Spring": "spring", "Cursor Here": "Cursor",
              "Rectangle": "Rect", "Finish": "finish", "Origin to Base": "o_base", "Mirror X": "Mirror X",
              "Radial Array": "radial", "Cube Cutter": "Boolean", "Cylinder Cutter": "Boolean",
              "Drop to Floor": "drop"}
R_IN, R_OUT = 48, 112          # the ring (x ui scale)


def _glyph(kind, cx, cy, k, col, s):
    """Small mode pictures: vertex, edge, face, multi, object, sculpt, frame, menu."""
    lw = 1.5 * s
    dim = (col[0], col[1], col[2], 0.4)

    def box(c_):
        if AA_OK[0]:                      # one outline: no darker overlap at the corners
            _box_outline(cx - k, cy - k, 2 * k, 2 * k, 0.6 * s, lw, c_)
            return
        for (x0, y0), (x1, y1) in (((-1, -1), (1, -1)), ((1, -1), (1, 1)), ((1, 1), (-1, 1)), ((-1, 1), (-1, -1))):
            line(cx + x0 * k, cy + y0 * k, cx + x1 * k, cy + y1 * k, lw, c_)
    if kind == "vertex":
        box(dim)
        for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            _disc(cx + dx * k, cy + dy * k, 2.2 * s, col)
    elif kind == "edge":
        box(dim)
        line(cx - k, cy + k, cx + k, cy + k, 2.6 * s, col)
    elif kind == "face":
        _pill(cx - k, cy - k, 2 * k, 2 * k, (col[0], col[1], col[2], 0.55), r=1.5 * s)
        box(col)
    elif kind == "multi":
        _pill(cx - k, cy - k, 2 * k, 2 * k, (col[0], col[1], col[2], 0.3), r=1.5 * s)
        box(col)
        _disc(cx - k, cy + k, 2.2 * s, col)
    elif kind == "object":
        pts = [(0, 1), (.87, .5), (.87, -.5), (0, -1), (-.87, -.5), (-.87, .5)]
        for i in range(6):
            a_, b_ = pts[i], pts[(i + 1) % 6]
            line(cx + a_[0] * k * 1.15, cy + a_[1] * k * 1.15, cx + b_[0] * k * 1.15, cy + b_[1] * k * 1.15, lw, col)
        for q in ((-.87, .5), (.87, .5), (0, -1)):
            line(cx, cy, cx + q[0] * k * 1.15, cy + q[1] * k * 1.15, lw, col)
    elif kind == "sculpt":
        _arc(cx, cy - .2 * k, k, 0, pi, lw, col, seg=10)
        _disc(cx, cy + .45 * k, 2.4 * s, col)
        line(cx - 1.1 * k, cy - .65 * k, cx + 1.1 * k, cy - .65 * k, lw, col)
    elif kind == "frame":
        a_, b_ = k, k * .45
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            line(cx + sx * a_, cy + sy * (a_ - b_), cx + sx * a_, cy + sy * a_, lw, col)
            line(cx + sx * a_, cy + sy * a_, cx + sx * (a_ - b_), cy + sy * a_, lw, col)
        _disc(cx, cy, 1.8 * s, col)
    elif kind == "menu":
        for dy in (-.6, 0, .6):
            line(cx - k, cy + dy * k, cx + k, cy + dy * k, lw, col)


def _center_text(x, y, s_, size, col):
    import blf
    blf.size(0, size)
    _text(x - blf.dimensions(0, s_)[0] / 2, y, s_, size, col)


BTN_FILL = (0.115, 0.12, 0.135, 0.97)
NAME_FILL = (0.06, 0.065, 0.075, 0.86)


def _shadow_disc(cx, cy, r, s, a=0.34):
    """The panel's soft drop shadow (A2.elevation: blur, a little down), for a round button."""
    _disc(cx, cy - 2 * s, r + 1.0 * s, (0, 0, 0, a), soft=9 * s)


def _ink(color, is_hot):
    lum = 0.3 * color[0] + 0.59 * color[1] + 0.11 * color[2]
    return (0.07, 0.07, 0.09, 1) if (is_hot and lum > 0.45) else ((1, 1, 1, 1) if is_hot else (*color[:3], 1))


def _draw_row(tray, lay, hot, s):
    """The next-step buttons: a pill each, the panel's icon and label; the hot one fills with the Edit colour."""
    import blf
    color = COL["editar"]
    size = 11 * s
    for i, (t, (x, y, w, h)) in enumerate(zip(tray, lay["rects"])):
        is_hot = hot == ('ROW', i)
        _pill(x, y - 2 * s, w, h, (0, 0, 0, 0.30), soft=8 * s)                    # shadow
        if is_hot:
            _pill(x, y, w, h, (*color[:3], 1.0))
        else:
            _pill(x, y, w, h, BTN_FILL)
            _pill_outline(x, y, w, h, 1.2 * s, (*color[:3], 0.75))
        ink = _ink(color, is_hot)
        isz = round(16 * s)
        ix = x + round(ROW_PAD * s * 0.9)
        if not _icon(t.icon, ix, round(y + (h - isz) / 2), isz, ink):
            _disc(ix + isz / 2, y + h / 2, 3 * s, ink)
        blf.size(0, size)
        _text(ix + isz + round(6 * s), y + (h - size * 0.72) / 2, t.label, size,
              (0.07, 0.07, 0.09, 1) if is_hot and ink[0] < 0.5 else ((1, 1, 1, 1) if is_hot else (0.9, 0.91, 0.94, 1)))


def draw_menu(ox, oy, mx, my, items, hot, title, s, tray=None, lay=None):
    """Orbit: round buttons evenly on a circle around the click, each with its picture and its name
    underneath; the one you point at grows and fills with its colour. In Edit Mode a short row of next steps
    (tray) sits under the ring. Everything is antialiased (signed-distance shapes)."""
    import blf
    aa_ready()
    gpu.state.blend_set('ALPHA')
    R = R_ORBIT * s
    # a faint dotted track joining the buttons
    _dashes(ox, oy, R, 24, 0.5, 1.2 * s, (1, 1, 1, 0.10))
    # the line from the click to the mouse, and the click point
    if hot is not None and not isinstance(hot, tuple):
        a = radians(DIRS[hot])
        line(ox, oy, ox + (R - 22 * s) * cos(a), oy + (R - 22 * s) * sin(a), 1.6 * s, (1, 1, 1, 0.75))
    ring(ox, oy, 6 * s, 1.6 * s, (1, 1, 1, 0.9))
    _disc(ox, oy, 2.2 * s, (1, 1, 1, 0.95))
    for key, (_label, _color, _act) in items.items():      # shadows first: no shadow falls on a neighbour
        a = radians(DIRS[key])
        _shadow_disc(ox + R * cos(a), oy + R * sin(a), (21 if key == hot else 18) * s, s)
    for key, (label, color, _act) in items.items():
        a = radians(DIRS[key])
        cx, cy = ox + R * cos(a), oy + R * sin(a)
        is_hot = key == hot
        r = (21 if is_hot else 18) * s
        if is_hot:
            _disc(cx, cy, r, (*color[:3], 1.0))
        else:
            _disc(cx, cy, r, BTN_FILL)
            ring(cx, cy, r - 0.65 * s, 1.3 * s, (*color[:3], 0.8))
        ink = _ink(color, is_hot)
        g = GLYPHS.get(label)
        if g:
            _glyph(g, cx, cy, (7.4 if is_hot else 6.6) * s, ink, s)
        else:                                          # a tool: the panel's icon, else its initials
            isz = round((20 if is_hot else 18) * s)
            if not _icon(TOOL_ICONS.get(label, ""), cx - isz / 2, cy - isz / 2, isz, ink):
                ini = "".join(w[0] for w in label.replace("-", " ").split()[:2]).upper()
                _center_text(cx, cy - 4 * s, ini, (11 if is_hot else 10) * s, ink)
        # the name under the button, on a small dark pill
        name = SHORT.get(label, label) if g else label
        size = 10 * s
        blf.size(0, size)
        tw_ = blf.dimensions(0, name)[0]
        ly = cy - r - 19 * s
        _pill(round(cx - tw_ / 2 - 7 * s), round(ly - 4 * s), round(tw_ + 14 * s), round(17 * s), NAME_FILL)
        _text(cx - tw_ / 2, ly + 1 * s, name, size, (1, 1, 1, 1) if is_hot else (0.88, 0.89, 0.92, 1))
    if tray and lay and lay.get("rects"):
        _draw_row(tray, lay, hot, s)
    if title:
        _center_text(ox, oy - 24 * s, title, 9.5 * s, (0.78, 0.8, 0.84, 0.9))
    flush() if AA_OK[0] else None
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# Operator
# ---------------------------------------------------------------------------

def _raycast(context, region, rv3d, x, y):
    try:
        origin = region_2d_to_origin_3d(region, rv3d, (x, y))
        vec = region_2d_to_vector_3d(region, rv3d, (x, y))
        dg = context.evaluated_depsgraph_get()
        hit, loc, _n, _i, obj, _m = context.scene.ray_cast(dg, origin, vec)
        if hit:
            return (obj.original if obj else None), loc
    except Exception:
        pass
    return None, None


class MODPRO_OT_marking_menu(bpy.types.Operator):
    """Maya-style marking menu"""
    bl_idname = "modpro.marking_menu"
    bl_label = "Mako Menu (right-click)"
    bl_options = {'INTERNAL'}

    kind: EnumProperty(items=[('MODES', "Modes", ""), ('TOOLS', "Tools", "")])

    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D' or context.region.type != 'WINDOW':
            return {'PASS_THROUGH'}
        self.region = context.region
        self.rv3d = context.region_data
        x, y = event.mouse_region_x, event.mouse_region_y
        hit_obj, hit_loc = _raycast(context, self.region, self.rv3d, x, y)
        target = None
        if context.mode in {'EDIT_MESH', 'EDIT_CURVE', 'SCULPT'}:
            target = context.active_object
        elif hit_obj is not None and hit_obj.type in {'MESH', 'CURVE'}:
            target = hit_obj
        elif context.active_object and context.active_object.select_get() and \
                context.active_object.type in {'MESH', 'CURVE'}:
            target = context.active_object
        if self.kind == 'MODES':
            items = modes_menu(context, target)
        else:
            items = tools_menu(context, target)
        if not items:
            return {'PASS_THROUGH'}  # no part: let Blender's normal menu open
        self.items, self.target, self.hit = items, target, hit_loc
        self.ox, self.oy = x, y
        self.mx, self.my = x, y
        self.sticky = False
        self.s = context.preferences.system.ui_scale or 1.0
        if self.s < 0.1:
            self.s = 1.0
        self.title = target.name if target else "Create"
        # Edit Mode: the tools you'd use next on this selection, in a row under the ring
        self.tray = []
        if self.kind == 'MODES':
            try:
                self.tray = next_tools(context, target)
            except Exception as e:
                print("Mako menu: next tools:", e)
                self.tray = []
        if self.tray and getattr(self.tray, "caption", ""):
            self.title = f"{self.title} · {self.tray.caption}"
        self.lay = layout(x, y, self.items, self.tray, self.s, self.region.height, self.region.width)
        self.button = event.type
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        self.region.tag_redraw()
        return {'RUNNING_MODAL'}

    def _draw(self):
        if bpy.context.region != self.region:
            return
        try:
            draw_menu(self.ox, self.oy, self.mx, self.my, self.items, self._hot(), self.title, self.s,
                      tray=self.tray, lay=self.lay)
        except Exception as e:
            _Q.clear()
            print("Mako menu:", e)

    def _hot(self):
        return hit(self.lay, self.mx, self.my, self.s, self.items, self.ox, self.oy)

    def _finish(self, context):
        if self._handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        self.region.tag_redraw()

    def _run(self, context, key):
        self._finish(context)
        if key is None:
            return {'CANCELLED'}
        if isinstance(key, tuple):              # a next-step button of the row
            t = self.tray[key[1]]
            label, action = t.label, t.run
        else:
            label, _c, action = self.items[key]
        try:
            action(context, self.target, self.hit)
        except Exception as e:
            self.report({'WARNING'}, f"{label}: {e}")
        return {'FINISHED'}

    def modal(self, context, event):
        self.mx = event.mouse_x - self.region.x
        self.my = event.mouse_y - self.region.y
        if event.type == 'MOUSEMOVE':
            self.region.tag_redraw()
            return {'RUNNING_MODAL'}
        hot = self._hot()
        if event.type == self.button and event.value == 'RELEASE' and not self.sticky:
            if hot is None:
                self.sticky = True  # quick click: the menu stays open
                return {'RUNNING_MODAL'}
            return self._run(context, hot)
        if event.type in {'LEFTMOUSE', 'RIGHTMOUSE'} and event.value == 'PRESS':
            return self._run(context, hot)
        if event.type == 'ESC' and event.value == 'PRESS':
            return self._run(context, None)
        return {'RUNNING_MODAL'}


# ---------------------------------------------------------------------------
# Shortcuts and preferences
# ---------------------------------------------------------------------------

KEYMAPS = ("Object Mode", "Mesh", "Curve")


def remove_keymaps():
    from . import smooth, interactive
    smooth.remove_keymaps()
    interactive.remove_keymaps()
    from . import hud
    hud.remove_keymaps()
    for km, kmi in addon_keymaps:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    addon_keymaps.clear()


NAV_KEYMAPS = ("3D View", "Object Mode", "Mesh", "Curve", "Sculpt", "Lattice")
ZOOM_SPEED = 0.006


def maya_zoom_distance(start, dx, invert=False, speed=1.0):
    """Maya dolly: drag right = zoom in, drag left = zoom out (horizontal only)."""
    from math import exp
    if invert:
        dx = -dx
    return max(start * exp(-dx * ZOOM_SPEED * speed), 1e-4)


class MODPRO_OT_maya_zoom(bpy.types.Operator):
    """Maya-style zoom: hold Alt + right mouse and drag right to zoom in, left to zoom out"""
    bl_idname = "modpro.maya_zoom"
    bl_label = "Maya Zoom"
    bl_options = {'INTERNAL', 'GRAB_CURSOR', 'BLOCKING'}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == 'VIEW_3D' and context.region_data is not None

    def invoke(self, context, event):
        self.rv3d = context.region_data
        self.x0 = event.mouse_x
        self.button = event.type
        self.camera = self.rv3d.view_perspective == 'CAMERA'
        self.start = self.rv3d.view_camera_zoom if self.camera else self.rv3d.view_distance
        prefs = get_prefs(context)
        self.invert = bool(prefs and prefs.maya_zoom_invert)
        self.speed = prefs.maya_zoom_speed if prefs else 1.0
        self.scale = context.preferences.system.ui_scale or 1.0
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            dx = (event.mouse_x - self.x0) / self.scale
            if self.camera:
                d = -dx if self.invert else dx
                self.rv3d.view_camera_zoom = max(-30.0, min(600.0, self.start + d * 0.25 * self.speed))
            else:
                self.rv3d.view_distance = maya_zoom_distance(self.start, dx, self.invert, self.speed)
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        if event.type == self.button and event.value == 'RELEASE':
            return {'FINISHED'}
        if event.type == 'ESC' and event.value == 'PRESS':
            if self.camera:
                self.rv3d.view_camera_zoom = self.start
            else:
                self.rv3d.view_distance = self.start
            context.area.tag_redraw()
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


def add_nav_keymaps(kc, prefs):
    """Maya navigation: Alt+LMB orbit, Alt+MMB pan, Alt+RMB zoom (and optional F = frame)."""
    for name in NAV_KEYMAPS:
        space = 'VIEW_3D' if name == "3D View" else 'EMPTY'
        km = kc.keymaps.new(name=name, space_type=space)
        for op, key in (("view3d.rotate", 'LEFTMOUSE'), ("view3d.move", 'MIDDLEMOUSE'),
                        ("modpro.maya_zoom", 'RIGHTMOUSE')):
            addon_keymaps.append((km, km.keymap_items.new(op, key, 'PRESS', alt=True)))
        if prefs is not None and prefs.maya_frame:
            kmi = km.keymap_items.new("view3d.view_selected", 'F', 'PRESS')
            addon_keymaps.append((km, kmi))
            kmi = km.keymap_items.new("view3d.view_all", 'A', 'PRESS')
            addon_keymaps.append((km, kmi))


def rmb_selects():
    """Blender's keymap is set to select with the right mouse button (Preferences › Keymap › Select with)."""
    try:
        return bpy.context.window_manager.keyconfigs.active.preferences.select_mouse == 'RIGHT'
    except (AttributeError, ReferenceError):
        return False


def add_keymaps(prefs=None):
    remove_keymaps()
    from . import smooth, interactive
    smooth.add_keymaps(getattr(prefs, "smooth_keys", 'ALT') if prefs is not None else 'ALT')
    interactive.add_keymaps(getattr(prefs, "history_keys", True) if prefs is not None else True)
    from . import hud
    hud.add_keymaps(getattr(prefs, "balloon_h", False) if prefs is not None else False)
    kc = bpy.context.window_manager.keyconfigs.addon
    if not kc:
        return
    if prefs is not None and prefs.maya_nav:
        add_nav_keymaps(kc, prefs)
    enabled = True if prefs is None else prefs.rmb_menu
    tools_mod = 'ALT' if prefs is None else prefs.tools_modifier
    if not enabled or rmb_selects():
        return      # right-click select: right click (and Shift / Alt / Ctrl+Alt + it) select, never the ring
    # Maya navigation owns Alt+Right drag (zoom): the Tools ring moves to Ctrl+Alt+Right Click then
    ctrl_alt = tools_mod == 'ALT' and prefs is not None and prefs.maya_nav
    for name in KEYMAPS:
        km = kc.keymaps.new(name=name, space_type='EMPTY')
        kmi = km.keymap_items.new(MODPRO_OT_marking_menu.bl_idname, 'RIGHTMOUSE', 'PRESS')
        kmi.properties.kind = 'MODES'
        addon_keymaps.append((km, kmi))
        kmi = km.keymap_items.new(MODPRO_OT_marking_menu.bl_idname, 'RIGHTMOUSE', 'PRESS',
                                  shift=tools_mod == 'SHIFT', alt=tools_mod == 'ALT', ctrl=ctrl_alt)
        kmi.properties.kind = 'TOOLS'
        addon_keymaps.append((km, kmi))


def _prefs_update(self, context):
    add_keymaps(self)


def _panel_pref_update(self, context):
    try:
        from . import panel
        panel._cache_clear() if hasattr(panel, "_cache_clear") else None
        panel.invalidate()
        panel.hud.tag_redraw()
    except Exception:
        pass


class ModProPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    favorites: StringProperty(default="", options={'HIDDEN'},
                              description="Your favorite Mako tools (top of the panel)")
    settings_stamp: StringProperty(default="", options={'HIDDEN'})
    section_layout: StringProperty(default="", options={'HIDDEN'},
                                   description="Sections taken out of the panel: floating windows and edge bars")
    mako_theme: StringProperty(name="Mako Theme", default="", options={'HIDDEN'},
                               description="The Mako theme in use (the panel follows it)")
    section_order: StringProperty(name="Section Order", default="",
                                  description="Order of the Mako panel's sections (drag a section's title to change it)")
    fast_booleans: BoolProperty(name="Fast Booleans (Manifold)", default=False,
                                description="New cuts use Blender's Manifold solver when the meshes are closed: "
                                            "2–8× faster, but on curved parts it can leave thin sliver faces. "
                                            "Off: the Exact solver (reliable)")
    fav_keys: EnumProperty(name="Favorite Keys", default='VIEWPORT', items=[
        ('VIEWPORT', "1–8 in the 3D View", "Keys 1–8 run your favorites anywhere over a 3D view (in Edit Mode, "
                                           "1/2/3 stay vertex/edge/face unless the option below is on)"),
        ('ALT', "Alt+1–8", "Alt+1–8 run your favorites anywhere; plain 1–8 keep Blender's meaning"),
        ('PANEL', "Only Over the Panel", "1–8 run favorites only with the mouse over the Mako panel")],
        description="Where the number keys run your favorites")
    fav_take_123: BoolProperty(name="Favorites Take 1/2/3 in Edit Mode", default=False,
                               description="In Edit Mode, 1/2/3 run favorites instead of switching vertex/edge/face")
    keep_layout: BoolProperty(name="Keep Floating Windows Between Sessions", default=False,
                              description="Off: Blender opens with the Mako panel as it comes (Create tab, nothing "
                                          "floating or on the edges). On: sections you pulled out stay where you left them")
    fast_panel: BoolProperty(name="Fast Panel Drawing", default=True,
                             description="Draw the Mako panel once and reuse the picture until something changes "
                                         "(about 100× faster per frame). Turn off only if the panel looks wrong "
                                         "on your graphics card")
    corner_style: EnumProperty(name="Rounded Corners", default='CONTINUOUS', items=[
        ('CONTINUOUS', "Continuous (G2)", "Curvature-continuous corners: the curvature grows smoothly out of the flat face, "
                                          "so reflections flow over the edge (Bevel Shape 0.65)"),
        ('CIRCULAR', "Circular (G1)", "A plain circular arc, Blender's default (Bevel Shape 0.5)")],
        description="Shape of the rounded corners Mako makes: bevels, fillets, Edge Cutter, Seam Bevel")
    extra_modules: BoolProperty(name="Extra Modules", default=False, update=_panel_pref_update,
                                description="Show the Nature, Simulation (fire included), Rig and Sculpt sections in "
                                            "the Mako panel. Off: they are hidden everywhere in the panel (the tools "
                                            "stay installed)")
    enable_fire: BoolProperty(name="Fire & Smoke (needs working fluid simulation)", default=False,
                              update=_panel_pref_update,
                              description="Show the Fire & Smoke tiles in the Simulation section. Off by default: "
                                          "fire and smoke rely on Blender's fluid (mantaflow) baking, which does not "
                                          "work on every build. Turn this on once you have confirmed a bake actually "
                                          "produces fire on your machine")
    decor_anim: BoolProperty(name="Decorative Animations", default=False, update=_panel_pref_update,
                             description="The swimming fin while Mako updates and the springy pop of windows you "
                                         "pull out of the panel. Off: plain, short transitions")
    reduce_motion: BoolProperty(name="Reduce Motion", default=False, update=_panel_pref_update,
                                description="No gliding tab underline and no toast slide: everything changes at once")
    explainers: BoolProperty(name="Animated Tooltips", default=True,
                             description="Show a short animation of the tool when you hover a tile in the Mako "
                                         "panel (the animations live in the add-on's 'explainers' folder)")
    rmb_menu: BoolProperty(name="Maya-Style Right-Click Menu", default=True, update=_prefs_update,
                           description="Right-click in the viewport opens the Mako ring instead of Blender's menu")
    tools_modifier: EnumProperty(name="Tool Ring Key", default='ALT', update=_prefs_update, items=[
        ('SHIFT', "Shift+Right-Click", "Replaces Blender's Shift+Right-Click (3D cursor)"),
        ('ALT', "Alt+Right-Click", "Keeps Blender's Shift+Right Click for the 3D cursor. With Maya navigation "
                                     "(Alt+Right drag zooms) the Tools ring is on Ctrl+Alt+Right Click"),
    ])

    maya_nav: BoolProperty(name="Maya-Style Navigation (Alt+Mouse)", default=False, update=_prefs_update,
                           description="Alt+Left orbit, Alt+Middle pan, Alt+Right drag zoom")
    maya_zoom_speed: FloatProperty(name="Zoom Sensitivity", default=1.0, min=0.1, max=5.0, soft_max=3.0,
                                   description="How fast Alt+right-drag zooms (1 = normal)")
    maya_zoom_invert: BoolProperty(name="Invert Zoom Direction", default=False,
                                   description="Drag left to zoom in instead of right")
    maya_frame: BoolProperty(name="F = frame selected, A = frame all", default=False, update=_prefs_update,
                             description="Replaces Blender's F (make face) and A (select all)")
    balloon_h: BoolProperty(name="H Toggles Balloons", default=False, update=_prefs_update,
                            description="H toggles the floating balloons (replaces Blender's H = hide selected; "
                                        "Alt+H still unhides). Off by default, so H keeps hiding the selection"
                                        "")
    history_keys: BoolProperty(name="E / I / Ctrl+B Make History Steps", default=True, update=_prefs_update,
                               description="Blender's Extrude, Inset and Bevel keys make editable History steps on any "
                                           "mesh (Blender's tool runs when the selection doesn't fit)")
    smooth_keys: EnumProperty(name="Smooth Preview Keys", default='ALT', update=_prefs_update, items=[
        ('MAYA', "1 / 2 / 3", "Replaces Blender's 1/2/3 (vertex/edge/face mode and collections). "
                                          "The right-click ring still switches modes"),
        ('ALT', "Alt+1 / 2 / 3", "Keeps Blender's 1/2/3"),
        ('OFF', "Off", "Only the buttons in the Finish section"),
    ])

    prefs_tab: EnumProperty(name="Tab", default='GENERAL', items=[
        ('GENERAL', "General", ""), ('KEYS', "Shortcuts", ""), ('SUPPORT', "Updates & Help", "")])
    check_updates: BoolProperty(name="Check for Updates at Startup", default=True,
                                description="Needs Blender's Allow Online Access. Only reads one small file")
    update_url: StringProperty(name="Update URL", default="",
                               description="Address of the Mako update file (index.json of the extension "
                                           "repository, or a small version file)")
    support_email: StringProperty(name="Support Email", default="",
                                  description="Where Report a Bug sends the report (empty = open the report's folder)")

    def draw(self, context):
        self.layout.row().prop(self, "prefs_tab", expand=True)
        if self.prefs_tab == 'KEYS':
            from . import support
            support.draw_shortcuts(self.layout, context)
            return
        if self.prefs_tab == 'SUPPORT':
            from . import support
            support.draw_support(self.layout, self, context)
            return
        col = self.layout.column()
        col.prop(self, "corner_style")
        col.prop(self, "fast_panel")
        col.prop(self, "keep_layout")
        col.prop(self, "fav_keys")
        sub = col.row()
        sub.active = self.fav_keys == 'VIEWPORT'
        sub.prop(self, "fav_take_123")
        col.prop(self, "fast_booleans")
        try:
            from .panel import n_key_on
            _non = n_key_on()
        except Exception:
            _non = False
        col.operator("modpro.panel_n_key", icon='CHECKBOX_HLT' if _non else 'CHECKBOX_DEHLT',
                     text="N key shows / hides the Mako panel" + ("" if _non else " (off: N is Blender's sidebar)"))
        col.operator("modpro.reset_panel_layout", icon='LOOP_BACK')
        col.operator("modpro.reset_section_order", icon='LOOP_BACK')
        col.prop(self, "explainers")
        col.separator()
        col.label(text="Mako Panel")
        col.prop(self, "extra_modules")
        col.prop(self, "enable_fire")
        col.prop(self, "decor_anim")
        col.prop(self, "reduce_motion")
        col.separator()
        col.prop(self, "rmb_menu")
        col.prop(self, "tools_modifier")
        col.separator()
        col.prop(self, "maya_nav")
        sub = col.column()
        sub.active = self.maya_nav
        sub.prop(self, "maya_frame")
        sub.prop(self, "maya_zoom_speed", slider=True)
        sub.prop(self, "maya_zoom_invert")
        sub.prop(context.preferences.inputs, "use_rotate_around_active", text="Orbit Around Selection")
        col.separator()
        col.prop(self, "smooth_keys")
        col.prop(self, "history_keys")
        col.prop(self, "balloon_h")
        col.label(text="The ring has a 'Blender Menu' item to open the regular menu when needed.", icon='INFO')


def get_prefs(context=None):
    addons = (context or bpy.context).preferences.addons
    a = addons.get(__package__)
    return a.preferences if a else None


classes = (MODPRO_OT_marking_menu, MODPRO_OT_maya_zoom, ModProPreferences)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    add_keymaps(get_prefs())


def unregister():
    remove_keymaps()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
