"""3D sculpt icon concepts rendered in Blender: each brush's effect on a clay slab (C) and on a clay sphere (E)."""
import bpy, bmesh, math, os, sys
import numpy as np
from mathutils import Vector

OUT = "/tmp/sc3d"
os.makedirs(OUT, exist_ok=True)
ORANGE = (0.96, 0.42, 0.13, 1)

NAMES = ["sculpt_mode", "b_grab", "b_elastic", "b_smooth", "b_inflate", "b_flatten", "b_trim", "b_quina",
         "b_crease", "b_clay", "b_draw", "b_pinch", "b_snake"]


def g(r, w):
    return np.exp(-(r / w) ** 2)


def noise(u, v):
    return (np.sin(u * 23 + 1.3) * np.cos(v * 19 - 0.7) + np.sin(u * 37 - v * 29) * 0.6) * 0.5


def field(name, u, v):
    """Height of the surface over (u, v) in [-1, 1]² (0 = the flat surface), plus a sideways shift (for Stretch)."""
    r = np.sqrt(u * u + v * v)
    dx = np.zeros_like(u)
    if name == "sculpt_mode":
        h = 0.03 * noise(u * 0.5, v * 0.5) + 0.30 * g(r, 0.42)
    elif name == "b_grab":
        h = 0.95 * g(r, 0.34)
    elif name == "b_elastic":
        h = 0.55 * g(r, 0.7)
    elif name == "b_smooth":
        t = np.clip((u + 0.15) / 0.5, 0, 1)
        h = 0.14 * noise(u, v) * (1 - t) + 0.08 * np.sin(u * 4) * t
    elif name == "b_inflate":
        h = 0.62 * np.sqrt(np.clip(1 - (r / 0.62) ** 2, 0, 1))
    elif name == "b_flatten":
        h = np.minimum(0.9 * g(r, 0.5), 0.38)
    elif name == "b_trim":
        h = np.minimum(0.85 * g(r, 0.55), np.clip(0.18 + 0.3 * u, 0.0, None))
    elif name == "b_quina":
        h = np.where(u < 0.1, 0.5, 0.5 - 0.7 * (u - 0.1))
        h = np.clip(h, 0, None)
    elif name == "b_crease":
        h = -0.38 * np.clip(1 - np.abs(u - 0.15 * v) / 0.16, 0, 1) ** 1.4
    elif name == "b_clay":
        def strip(c, half, len_):
            a = np.clip(1 - np.abs(v - c) / half, 0, 1) ** 0.35
            b = np.clip(1 - np.maximum(np.abs(u) - len_, 0) / 0.12, 0, 1)
            return a * b
        h = 0.13 * strip(-0.3, 0.17, 0.62) + 0.13 * strip(0.05, 0.17, 0.5) + 0.13 * strip(0.4, 0.15, 0.36)
    elif name == "b_draw":
        path = 0.35 * np.sin(u * 2.4)
        h = 0.42 * np.clip(1 - np.abs(v - path) / 0.11, 0, 1) ** 1.6 * (np.abs(u) < 0.85)
    elif name == "b_pinch":
        h = 0.55 * np.clip(1 - np.abs(u) / 0.22, 0, 1) ** 2.2 * np.clip(1 - np.abs(v) / 0.85, 0, 1) ** 0.5
    elif name == "b_snake":
        h = 1.05 * g(r, 0.24)
        dx = 0.55 * (h / 1.05) ** 1.5
    else:
        h = np.zeros_like(u)
    return h, dx


def slab(name, n=170, tint=False):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=n, y_segments=n, size=1.0)
    co = np.array([v.co[:] for v in bm.verts])
    h, dx = field(name, co[:, 0], co[:, 1])
    co[:, 2] = h
    co[:, 0] += dx
    for v, c in zip(bm.verts, co):
        v.co = c
    # give it a thickness so it reads as a slab of clay
    edges = [e for e in bm.edges if e.is_boundary]
    ext = bmesh.ops.extrude_edge_only(bm, edges=edges)
    for v in [x for x in ext["geom"] if isinstance(x, bmesh.types.BMVert)]:
        v.co.z = -0.35
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    if tint:
        u, v = co[:, 0] - dx, co[:, 1]
        wgt = np.clip(np.abs(h) / 0.08, 0, 1)
        if name == "b_smooth":
            wgt = np.clip((0.25 - u) / 0.5, 0, 1) * 0 + np.clip(1 - np.abs(u - 0.1) / 0.6, 0, 1)
        if name in ("b_trim", "b_quina"):
            wgt = np.clip((0.85 * np.exp(-((u ** 2 + v ** 2) / 0.55 ** 2)) - h) / 0.05, 0, 1) if name == "b_trim" else np.clip((0.45 - h) / 0.06, 0, 1) * (h > -0.01)
        ca = me.color_attributes.new("c", 'FLOAT_COLOR', 'POINT')
        grey = np.array([0.20, 0.20, 0.21, 1.0]); org = np.array(ORANGE)
        cols = np.zeros((len(me.vertices), 4))
        k = len(wgt)
        cols[:k] = grey + (org - grey) * wgt[:, None]
        cols[k:] = grey
        ca.data.foreach_set("color", cols.ravel())
    return me


def sphere(name, n=128):
    me = bpy.data.meshes.new(name + "_s")
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=n * 2, v_segments=n, radius=1.0)
    co = np.array([v.co[:] for v in bm.verts])
    # local coordinates around the point facing the camera (front-top)
    front = np.array([-0.25, -0.30, 0.92]); front /= np.linalg.norm(front)
    t1 = np.cross([0, 0, 1], front); t1 /= np.linalg.norm(t1)
    t2 = np.cross(front, t1)
    d = co @ front
    u, v = co @ t1, co @ t2
    scale = 1.25
    h, dx = field(name, u * scale, v * scale)
    w = np.clip((d - 0.15) / 0.5, 0, 1)                    # only on the front half
    if name in ("b_trim", "b_quina"):
        if name == "b_trim":
            k = co @ front - 0.55
            co = co - np.outer(np.clip(k, 0, None), front)
        else:
            co = np.sign(co) * np.abs(co) ** 0.55          # a rounded box…
            sel = (co[:, 0] > 0.0) & (co[:, 2] > 0.0)
            co[sel, 0] = np.minimum(co[sel, 0], 0.98); co[sel, 2] = np.minimum(co[sel, 2], 0.98)
    else:
        if name == "b_smooth":
            h = 0.12 * noise(u * 1.5, v * 1.5) * (u < 0.05) * (d > -0.2)
            w = np.ones_like(d)
        co = co + (h * w)[:, None] * co / np.linalg.norm(co, axis=1)[:, None]
        co = co + (dx * w)[:, None] * t1
    for vv, c in zip(bm.verts, co):
        vv.co = c
    bm.to_mesh(me)
    bm.free()
    for p in me.polygons:
        p.use_smooth = True
    return me


def setup():
    for o in list(bpy.data.objects):
        bpy.data.objects.remove(o)
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_WORKBENCH'
    sc.render.resolution_x = sc.render.resolution_y = 256
    sc.render.film_transparent = True
    sh = sc.display.shading
    sh.light = 'STUDIO'
    sh.color_type = 'SINGLE'
    sh.single_color = ORANGE[:3]
    sh.show_specular_highlight = True
    sh.show_cavity = True
    sh.cavity_type = 'BOTH'
    sh.cavity_ridge_factor = 1.4
    sh.cavity_valley_factor = 1.6
    sh.curvature_ridge_factor = 1.6
    sh.curvature_valley_factor = 1.4
    sc.display.render_aa = '32'
    sc.view_settings.view_transform = 'Standard'
    cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam.data.type = 'ORTHO'
    return sc, cam


def render(sc, cam, me, path, ortho, loc, target=(0, 0, 0)):
    ob = bpy.data.objects.new("o", me)
    sc.collection.objects.link(ob)
    cam.location = loc
    cam.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    cam.data.ortho_scale = ortho
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    bpy.data.objects.remove(ob)


sc, cam = setup()
for nm in NAMES:
    sc.display.shading.color_type = 'SINGLE'
    render(sc, cam, slab(nm), f"{OUT}/C_{nm}.png", 2.9, (3.2, -4.0, 3.6), (0, 0, 0.05))
    sc.display.shading.color_type = 'VERTEX'
    render(sc, cam, slab(nm, tint=True), f"{OUT}/F_{nm}.png", 2.9, (3.2, -4.0, 3.6), (0, 0, 0.05))
    sc.display.shading.color_type = 'SINGLE'
    render(sc, cam, sphere(nm), f"{OUT}/E_{nm}.png", 2.75, (3.4, -4.4, 3.2))
os._exit(0)
