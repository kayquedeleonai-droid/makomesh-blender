"""Renders the onboarding overlays offscreen to /tmp/gx/shots (QA_ROOT=/tmp/gx python3 gx_render.py)."""
import os as _os
_ROOT = _os.environ.get("MAKO_ROOT", _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "../../../..")))   # the folder with modpro/
import os, sys, time, types
ROOT = os.environ.get("QA_ROOT", _ROOT)
sys.path.insert(0, ROOT)
import bpy, gpu
gpu.init()
import numpy as np
from PIL import Image
from mathutils import Matrix, Vector
import modpro
modpro.register()
from modpro import gxui as U, palette as PL, shortcuts_overlay as SO, tour as T, histpreview as HP, library as L
from modpro import panel_a2 as A2
OUT = os.environ.get("SHOT_OUT", "/tmp/mako-shots/ui")
os.makedirs(OUT, exist_ok=True)
U.STORE_PATH = "/tmp/gx_render_store.json"
if os.path.exists(U.STORE_PATH):
    os.remove(U.STORE_PATH)
U.forget_cache()
C = bpy.context
_PREFS = types.SimpleNamespace(favorites="", fav_keys='VIEWPORT', fav_take_123=False)
L.prefs = lambda context=None: _PREFS
SCALE = float(os.environ.get("UISCALE", "1.0"))


class Reg:
    def __init__(s, w, h):
        s.width, s.height, s.x, s.y = w, h, 0, 0

    def as_pointer(s):
        return 4242

    def tag_redraw(s):
        pass


def bg(W, H):
    """A Blender-like viewport: grey gradient + a faint grid + a box, so the overlays are judged in place."""
    from modpro import hud
    for i in range(24):
        c = 0.20 + 0.05 * i / 23
        hud.rrect(0, int(H * i / 24), W, int(H / 24) + 1, 0, (c, c, c * 1.04, 1))
    for gx in range(0, W, 40):
        hud.rrect(gx, 0, 1, H, 0, (1, 1, 1, 0.035))
    for gy in range(0, H, 40):
        hud.rrect(0, gy, W, 1, 0, (1, 1, 1, 0.035))
    hud.rrect(W // 2 - 110, H // 2 - 90, 220, 180, 6, (0.55, 0.55, 0.57, 1))
    hud.rrect(W // 2 - 110, H // 2 + 50, 220, 40, 6, (0.66, 0.66, 0.68, 1))


def shot(name, W, H, fn, view=None):
    off = gpu.types.GPUOffScreen(W, H)
    with off.bind():
        fb = gpu.state.active_framebuffer_get()
        fb.clear(color=(0.22, 0.22, 0.23, 1.0), depth=1.0)
        with gpu.matrix.push_pop():
            gpu.matrix.load_matrix(Matrix.Identity(4))
            gpu.matrix.load_projection_matrix(Matrix(((2 / W, 0, 0, -1), (0, 2 / H, 0, -1), (0, 0, -1, 0), (0, 0, 0, 1))))
            bg(W, H)
            if view is not None:
                with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                    gpu.matrix.load_matrix(view[0])
                    gpu.matrix.load_projection_matrix(view[1])
                    view[2]()
            fn(Reg(W, H))
        buf = fb.read_color(0, 0, W, H, 4, 0, 'FLOAT')
    off.free()
    arr = np.array(buf.to_list(), dtype=np.float32).reshape(H, W, 4)[::-1]
    img = (np.clip(arr[:, :, :3], 0, 1) ** (1 / 1.0) * 255).astype(np.uint8)
    p = os.path.join(OUT, name)
    Image.fromarray(img).save(p)
    print("shot", p)
    return p


def run():
    s = SCALE
    # favourites + recents so the palette shows its badges
    L.add_favourite(C, "modpro.smart_inset", {}, "Smart Inset")
    L.add_favourite(C, "modpro.quad_draw", {}, "Quad Draw")
    L.add_favourite(C, "modpro.instant_cut", {}, "Instant Cut")
    for k in ("modpro.check_mesh", "modpro.variable_bevel"):
        PL.note_recent(k)
    PL.entries(C, refresh=True)
    PL._st.update(on=True, query="", sel=0, top=0, hover=None, msg=("", 0.0))
    PL.refilter()
    shot("palette_empty.png", 1200, 760, lambda r: PL.draw_overlay(r, s))
    PL._st["query"] = "bev"
    PL.refilter()
    PL._st["sel"] = 1
    shot("palette_bev.png", 1200, 760, lambda r: PL.draw_overlay(r, s))
    PL._st["query"] = "zzzq"
    PL.refilter()
    shot("palette_none.png", 900, 600, lambda r: PL.draw_overlay(r, s))
    PL._st["query"] = "inset"
    PL.refilter()
    PL._st["msg"] = ("Smart Inset is favorite 3", time.time())
    shot("palette_small.png", 560, 420, lambda r: PL.draw_overlay(r, s))
    PL._st["on"] = False
    # shortcut sheet
    secs = SO.build_sections(C)
    SO._st["pinned"] = False
    shot("sheet_object.png", 1440, 900, lambda r: SO.draw_sheet(r, s, secs, 'OBJECT'))
    shot("sheet_small.png", 900, 620, lambda r: SO.draw_sheet(r, s, secs, 'OBJECT'))
    bpy.ops.mesh.primitive_cube_add()
    bpy.ops.object.mode_set(mode='EDIT')
    secs_e = SO.build_sections(C)
    bpy.ops.object.mode_set(mode='OBJECT')
    SO._st["pinned"] = True
    shot("sheet_edit.png", 1440, 900, lambda r: SO.draw_sheet(r, s, secs_e, 'EDIT'))
    # tour
    for i in range(len(T.CARDS)):
        T._st.update(on=True, mode='TOUR', i=i, hover="next" if i == 1 else None)
        shot(f"tour_{i + 1}.png", 1200, 760, lambda r: T.draw_card(r, s))
    T._st.update(mode='WHATS_NEW', i=0, hover=None)
    shot("whats_new.png", 1200, 760, lambda r: T.draw_card(r, s))
    T._st["on"] = False


def run_hist():
    """History preview: a part with steps, the ghost of an early step over it."""
    import bmesh
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    bpy.ops.modpro.add(kind='CUBE')
    o = C.active_object
    from modpro import history as H
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.environ.get("MAKO_TESTS", (_ROOT + "/tests"))); import gx_hist as HC
    HC.step = HC.hstep
    top = lambda f: f.normal.z > 0.5
    HC.step(o, 'EXTRUDE', pf=top, amount=0.6)
    HC.step(o, 'INSET', pf=top, thickness=0.18)
    HC.step(o, 'EXTRUDE', pf=lambda f: f.normal.z > 0.5 and f.calc_area() < 1.0, amount=-0.4)
    bpy.ops.object.mode_set(mode='OBJECT')
    n = len(H.hist(o).steps)
    print("steps", n, [st.name for st in H.hist(o).steps])
    W, H_ = 1000, 640
    eye = Vector((4.0, -5.0, 3.2))
    target = Vector((0, 0, 0.3))
    fwd = (target - eye).normalized()
    right = fwd.cross(Vector((0, 0, 1))).normalized()
    up = right.cross(fwd)
    R = Matrix((right, up, -fwd)).to_4x4()
    view = R @ Matrix.Translation(-eye)
    import math
    f = 1 / math.tan(math.radians(22))
    a = W / H_
    n_, f_ = 0.1, 100
    proj = Matrix(((f / a, 0, 0, 0), (0, f, 0, 0), (0, 0, (f_ + n_) / (n_ - f_), 2 * f_ * n_ / (n_ - f_)), (0, 0, -1, 0)))
    ok = HP.show(o, 1)
    print("preview shown", ok, HP.label_text(HP._st["data"][0]) if HP._st["data"] else None)

    def scene3d():
        # the real part, flat grey, then the ghost
        from gpu_extras.batch import batch_for_shader
        me = o.data
        me.calc_loop_triangles()
        co = [tuple(o.matrix_world @ me.vertices[i].co) for t in me.loop_triangles for i in t.vertices]
        sh = gpu.shader.from_builtin('UNIFORM_COLOR')
        gpu.state.depth_test_set('LESS_EQUAL')
        sh.bind()
        sh.uniform_float("color", (0.5, 0.5, 0.52, 1))
        batch_for_shader(sh, 'TRIS', {"pos": co}).draw(sh)
        gpu.state.depth_test_set('NONE')
        HP._draw_view()

    shot("histpreview.png", W, H_, lambda r: HP.draw_label(r, SCALE, HP._st["data"][0] if HP._st["data"] else None),
         view=(view, proj, scene3d))
    HP.hide()


if __name__ == "__main__":
    run()
    run_hist()
    os._exit(0)
