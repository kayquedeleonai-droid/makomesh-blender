"""Manual screenshots of the Mako panel (real draw code, offscreen).
    QA_ROOT=<folder with modpro/> MAKO_TESTS=<add-on tests folder> python3 panel_shots.py OUT [name]
Uses the add-on test harness (tests/mv_common.py, tests/gx_hist.py)."""
import os as _os
_ROOT = _os.environ.get("MAKO_ROOT", _os.path.abspath(_os.path.join(_os.path.dirname(__file__), "../../../..")))   # the folder with modpro/
import sys, os, time
sys.path.insert(0, os.environ.get("MAKO_TESTS", (_ROOT + "/tests")))
from mv_common import *
OUT = sys.argv[1]; FLT = sys.argv[2] if len(sys.argv) > 2 else ""
os.makedirs(OUT, exist_ok=True)
import gx_hist as HC
HC.step = HC.hstep
bpy.ops.modpro.add(kind='CUBE')
o = C.active_object
o.name = "Housing"
top = lambda f: f.normal.z > 0.5
HC.step(o, 'EXTRUDE', pf=top, amount=0.6)
HC.step(o, 'INSET', pf=top, thickness=0.18)
HC.step(o, 'EXTRUDE', pf=lambda f: f.normal.z > 0.5 and f.calc_area() < 1.0, amount=-0.4)
bpy.ops.object.mode_set(mode='OBJECT')
try:
    bpy.ops.modpro.support_loops(width=0.05)
except Exception as e:
    print("support loops", e)
preload()


def one(name, vw, vh, scale=2.0, tone='BLACK', setup=None, mouse=None, crop=True, edit=False):
    if FLT and FLT != name:
        return
    reset_state()
    SC[0] = scale
    P.state["a2_card"] = {}
    ui.panel_tone = tone
    a = Area(0, 0, vw, vh + HDR, "")
    win = Win([a], vw, vh + HDR)
    WINS[:] = [win]
    draw_screen(win)
    if setup:
        setup(win, a)
    lays, im = draw_screen(win)
    lays, im = draw_screen(win)
    if mouse:
        m = mouse(win, a, lays[a])
        if m:
            P.state["mouse"][a.win.as_pointer()] = m
            draw_screen(win, (m[0] + a.win.x, m[1] + a.win.y))
            time.sleep(P.TIP_DELAY + 0.05)
            lays, im = draw_screen(win, (m[0] + a.win.x, m[1] + a.win.y))
    lay = lays[a]
    if crop and lay:
        x, y, w, h = lay["rect"]
        H = a.win.height
        pad = int(20 * scale)
        box = (max(0, int(x - pad - (360 * scale if mouse else 0))), max(0, int(H - (y + h) - pad + HDR)),
               min(vw, int(x + w + pad)), min(vh + HDR, int(H - y + pad + HDR)))
        im = im.crop(box)
    im.save(os.path.join(OUT, name + ".png"))
    print("shot", name)


def tab(sec):
    def f(win, a):
        P.do_action(Ctx(win, a), a.win.as_pointer(), ("tab", sec), None)
    return f


def chain(*fs):
    def f(win, a):
        for g in fs:
            g(win, a)
    return f


def expand(win, a):
    A2.set_expanded(a, True)


def drawer(n):
    return lambda win, a: A2.set_drawer(a, n)


def card(k):
    return lambda win, a: A2.set_card(a, k)


def hist(win, a):
    P.state["a2_hist_open"] = True


def tile_mouse(idn):
    def f(win, a, lay):
        t = next((h for h in lay["hits"] if h[4][0] == "op" and h[4][1] == idn), None)
        return (t[0] + t[2] / 2, t[1] + t[3] - 8) if t else None
    return f


W, H = 760, 1000
one("panel_black", W, H)
one("panel_graphite", W, H, tone='GRAPHITE')
one("panel_abyss", W, H, tone='ABYSS')
one("panel_1x", 800, 900, scale=1.0)
for sec in ("criar", "curvas", "deformar", "cortes", "medida", "retopo", "acabamento", "origem", "visual", "editar",
            "biblioteca", "alinhar"):
    one(f"tab_{sec}", W, H, setup=tab(sec))
    one(f"tab_{sec}_all", W, 1900, setup=chain(tab(sec), expand))
one("history_card", W, 1900, setup=hist)
one("about_card", W, H, setup=card("about"))
for d in ("origin", "cursor", "mirror", "apply", "view", "gizmo", "align", "snap", "favsets", "lib:METAL", "part:bolt_hex"):
    one("drawer_" + d.replace(":", "_").lower(), W, H, setup=chain(tab("biblioteca"), drawer(d)) if d.startswith("lib:") else drawer(d))
one("tip_drawcutter", 1400, H, setup=tab("cortes"), mouse=tile_mouse("modpro.draw_cutter"))
one("tip_cube", 1400, H, mouse=tile_mouse("modpro.add"))
bpy.ops.object.mode_set(mode='EDIT')
one("tab_editar_all", W, 1900, setup=chain(tab("editar"), expand))
one("drawer_flatten", W, H, setup=drawer("flatten"))
bpy.ops.object.mode_set(mode='OBJECT')
os._exit(0)
