"""Menu de botao direito no estilo do Maya (marking menu).

Botao direito: anel com os modos (Vertice, Aresta, Face, Objeto...).
Shift + botao direito: ferramentas conforme o contexto.
Segure e arraste na direcao do item e solte; ou clique e solte para o menu
ficar aberto e depois clique no item.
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
# Acoes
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
# Conteudo de cada menu: {direcao: (texto, cor, acao)}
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
        if vm[1]:  # aresta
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
        return {  # vertice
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


def pick(items, dx, dy, dead):
    """Item na direcao do arraste (o mais proximo em angulo)."""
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


# ---------------------------------------------------------------------------
# Desenho
# ---------------------------------------------------------------------------

def line(x0, y0, x1, y1, w, color):
    dx, dy = x1 - x0, y1 - y0
    L = hypot(dx, dy)
    if L < 1e-3:
        return
    nx, ny = -dy / L * w / 2, dx / L * w / 2
    pts = [(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny),
           (x0 + nx, y0 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)]
    sh = hud._sh()
    gpu.state.blend_set('ALPHA')
    b = batch_for_shader(sh, 'TRIS', {"pos": pts})
    sh.bind()
    sh.uniform_float("color", color)
    b.draw(sh)


def ring(x, y, r, w, color, seg=32):
    for i in range(seg):
        a0, a1 = 2 * pi * i / seg, 2 * pi * (i + 1) / seg
        line(x + r * cos(a0), y + r * sin(a0), x + r * cos(a1), y + r * sin(a1), w, color)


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
R_IN, R_OUT = 48, 112          # the ring (x ui scale)


def _tris(pts, color):
    sh = hud._sh()
    gpu.state.blend_set('ALPHA')
    b = batch_for_shader(sh, 'TRIS', {"pos": pts})
    sh.bind()
    sh.uniform_float("color", color)
    b.draw(sh)


def _sector(ox, oy, r0, r1, a0, a1, color, seg=14):
    """Filled slice of a ring between the angles a0..a1 (radians, counter-clockwise)."""
    pts = []
    for i in range(seg):
        t0 = a0 + (a1 - a0) * i / seg
        t1 = a0 + (a1 - a0) * (i + 1) / seg
        p00 = (ox + r0 * cos(t0), oy + r0 * sin(t0))
        p01 = (ox + r1 * cos(t0), oy + r1 * sin(t0))
        p10 = (ox + r0 * cos(t1), oy + r0 * sin(t1))
        p11 = (ox + r1 * cos(t1), oy + r1 * sin(t1))
        pts += [p00, p01, p11, p00, p11, p10]
    _tris(pts, color)


def _arc(ox, oy, r, a0, a1, w, color, seg=14):
    for i in range(seg):
        t0 = a0 + (a1 - a0) * i / seg
        t1 = a0 + (a1 - a0) * (i + 1) / seg
        line(ox + r * cos(t0), oy + r * sin(t0), ox + r * cos(t1), oy + r * sin(t1), w, color)


def _disc(x, y, r, color, seg=28):
    pts = []
    for i in range(seg):
        t0, t1 = 2 * pi * i / seg, 2 * pi * (i + 1) / seg
        pts += [(x, y), (x + r * cos(t0), y + r * sin(t0)), (x + r * cos(t1), y + r * sin(t1))]
    _tris(pts, color)


def _glyph(kind, cx, cy, k, col, s):
    """Small mode pictures: vertex, edge, face, multi, object, sculpt, frame, menu."""
    lw = 1.5 * s
    dim = (col[0], col[1], col[2], 0.4)

    def box(c_):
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
        hud.rrect(cx - k, cy - k, 2 * k, 2 * k, 1.5 * s, (col[0], col[1], col[2], 0.55))
        box(col)
    elif kind == "multi":
        hud.rrect(cx - k, cy - k, 2 * k, 2 * k, 1.5 * s, (col[0], col[1], col[2], 0.3))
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
        for i in range(10):
            t0, t1 = pi * i / 10, pi * (i + 1) / 10
            line(cx + k * cos(t0), cy - .2 * k + k * sin(t0), cx + k * cos(t1), cy - .2 * k + k * sin(t1), lw, col)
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


def _wrap2(label, size, width):
    """One or two lines that fit the slice."""
    import blf
    blf.size(0, size)
    if blf.dimensions(0, label)[0] <= width or " " not in label:
        return [label]
    words = label.split()
    best = None
    for i in range(1, len(words)):
        a_, b_ = " ".join(words[:i]), " ".join(words[i:])
        w_ = max(blf.dimensions(0, a_)[0], blf.dimensions(0, b_)[0])
        if best is None or w_ < best[0]:
            best = (w_, [a_, b_])
    return best[1]


def _center_text(x, y, s_, size, col):
    import blf
    blf.size(0, size)
    hud.text(x - blf.dimensions(0, s_)[0] / 2, y, s_, size, col)


R_ORBIT = 92          # radius of the circle the buttons sit on (x ui scale)


def _pill(x, y, w, h, color):
    hud.rrect(x, y, w, h, h / 2, color)


def draw_menu(ox, oy, mx, my, items, hot, title, s):
    """Orbit: round buttons evenly on a circle around the click, each with its picture and its name
    underneath; the one you point at grows and fills with its colour."""
    import blf
    gpu.state.blend_set('ALPHA')
    R = R_ORBIT * s
    # a faint dotted track joining the buttons
    n_dash = 48
    for i in range(n_dash):
        if i % 2:
            continue
        t0, t1 = 2 * pi * i / n_dash, 2 * pi * (i + 1) / n_dash
        line(ox + R * cos(t0), oy + R * sin(t0), ox + R * cos(t1), oy + R * sin(t1), 1.2 * s, (1, 1, 1, 0.10))
    # the line from the click to the mouse, and the click point
    if hot is not None:
        a = radians(DIRS[hot])
        line(ox, oy, ox + (R - 22 * s) * cos(a), oy + (R - 22 * s) * sin(a), 1.6 * s, (1, 1, 1, 0.75))
    ring(ox, oy, 6 * s, 1.6 * s, (1, 1, 1, 0.9))
    _disc(ox, oy, 2.2 * s, (1, 1, 1, 0.95))
    for key, (label, color, _act) in items.items():
        a = radians(DIRS[key])
        cx, cy = ox + R * cos(a), oy + R * sin(a)
        is_hot = key == hot
        r = (21 if is_hot else 18) * s
        for i in range(5, 0, -1):                       # soft shadow
            _disc(cx, cy - 2 * s, r + i * 1.4 * s, (0, 0, 0, 0.035))
        if is_hot:
            _disc(cx, cy, r, (*color[:3], 1.0))
        else:
            _disc(cx, cy, r, (0.115, 0.12, 0.135, 0.97))
            ring(cx, cy, r - 0.6 * s, 1.3 * s, (*color[:3], 0.8), seg=40)
        lum = 0.3 * color[0] + 0.59 * color[1] + 0.11 * color[2]
        ink = (0.07, 0.07, 0.09, 1) if (is_hot and lum > 0.45) else ((1, 1, 1, 1) if is_hot else (*color[:3], 1))
        g = GLYPHS.get(label)
        if g:
            _glyph(g, cx, cy, (7.4 if is_hot else 6.6) * s, ink, s)
        else:                                          # a tool: its initials in the button
            ini = "".join(w[0] for w in label.replace("-", " ").split()[:2]).upper()
            _center_text(cx, cy - 4 * s, ini, (11 if is_hot else 10) * s, ink)
        # the name under the button, on a small dark pill
        name = SHORT.get(label, label) if g else label
        size = 10 * s
        blf.size(0, size)
        tw_ = blf.dimensions(0, name)[0]
        ly = cy - r - 17 * s
        _pill(cx - tw_ / 2 - 7 * s, ly - 4 * s, tw_ + 14 * s, 17 * s, (0.06, 0.065, 0.075, 0.82))
        hud.text(cx - tw_ / 2, ly + 1 * s, name, size, (1, 1, 1, 1) if is_hot else (0.88, 0.89, 0.92, 1))
    if title:
        blf.size(0, 9.5 * s)
        _center_text(ox, oy - 24 * s, title, 9.5 * s, (0.78, 0.8, 0.84, 0.9))
    gpu.state.blend_set('NONE')


# ---------------------------------------------------------------------------
# Operador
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
            return {'PASS_THROUGH'}  # sem peca: deixa o menu normal do Blender abrir
        self.items, self.target, self.hit = items, target, hit_loc
        self.ox, self.oy = x, y
        self.mx, self.my = x, y
        self.sticky = False
        self.s = context.preferences.system.ui_scale
        self.title = target.name if target else "Create"
        self.button = event.type
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        self.region.tag_redraw()
        return {'RUNNING_MODAL'}

    def _draw(self):
        if bpy.context.region != self.region:
            return
        hot = pick(self.items, self.mx - self.ox, self.my - self.oy, 18 * self.s)
        try:
            draw_menu(self.ox, self.oy, self.mx, self.my, self.items, hot, self.title, self.s)
        except Exception as e:
            print("Mako menu:", e)

    def _finish(self, context):
        if self._handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, 'WINDOW')
            self._handle = None
        self.region.tag_redraw()

    def _run(self, context, key):
        self._finish(context)
        if key is None:
            return {'CANCELLED'}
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
        hot = pick(self.items, self.mx - self.ox, self.my - self.oy, 18 * self.s)
        if event.type == self.button and event.value == 'RELEASE' and not self.sticky:
            if hot is None:
                self.sticky = True  # clique rapido: o menu fica aberto
                return {'RUNNING_MODAL'}
            return self._run(context, hot)
        if event.type in {'LEFTMOUSE', 'RIGHTMOUSE'} and event.value == 'PRESS':
            return self._run(context, hot)
        if event.type == 'ESC' and event.value == 'PRESS':
            return self._run(context, None)
        return {'RUNNING_MODAL'}


# ---------------------------------------------------------------------------
# Atalhos e preferencias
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
